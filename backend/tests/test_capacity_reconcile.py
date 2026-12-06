"""库容核对一致性的领域层单元测试（标准库 unittest，无需 pytest）。

直接在临时 SQLite 上驱动服务，重点覆盖：
- 100→102 完整核对闭环与回执不变量；
- 通用「水资源公报 / 完成编制」动作对核对消费的分派；
- 8 线程并发完成同一次编制时，凭证只被消费一次、回执只有一份。

运行：
    cd backend && .venv/bin/python tests/test_capacity_reconcile.py
或：
    cd backend && .venv/bin/python -m unittest discover -s tests -v
"""
from __future__ import annotations

import os
import pathlib
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor

_TMP_DIR = tempfile.mkdtemp(prefix="rc-unittest-")
os.environ.setdefault("WORKBENCH_DB", os.path.join(_TMP_DIR, "workbench.sqlite3"))

import unittest  # noqa: E402
import sqlite3  # noqa: E402

import sys  # noqa: E402

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.services import service_for  # noqa: E402
from app.services.capacity_reconcile import ReconcileError, reconcile_service as svc  # noqa: E402
from app.store import store  # noqa: E402

LIVE = "RC-QLAN-20261120"
V1 = "CAPV-QLAN-20261120-V1"


class CapacityReconcileTests(unittest.TestCase):
    def setUp(self) -> None:
        svc.reset_demo()

    def test_full_narrative_100_adopted_102_followup(self) -> None:
        case = svc.get_case(LIVE)
        lines = {ln["kind"]: ln for ln in case["capacity_lines"]}
        self.assertEqual(lines["adopted"]["value"], 100.0)
        self.assertEqual(lines["adopted"]["voucher_id"], V1)
        self.assertEqual(lines["adopted"]["confirmation"]["by"], "林调度")
        self.assertTrue(any(ln["value"] == 101.0 and ln["state"] == "verifying"
                            for ln in case["capacity_lines"]))

        submitted = svc.submit_correction(LIVE, {"to_value": 102})
        corr_id = submitted["correction"]["correction_id"]
        task_id = submitted["task"]["task_id"]
        self.assertEqual(submitted["task"]["status"], "pending")

        # 重复提交幂等。
        again = svc.submit_correction(LIVE, {"to_value": 102})
        self.assertTrue(again["already_exists"])
        self.assertEqual(again["correction"]["correction_id"], corr_id)

        confirmed = svc.confirm_correction(corr_id, "both")
        self.assertEqual(confirmed["correction"]["status"], "both_confirmed")
        self.assertTrue(confirmed["correction"]["operation_confirmation"]["at"])
        self.assertTrue(confirmed["correction"]["bulletin_confirmation"]["at"])

        done = svc.complete_case(LIVE)
        receipt = done["receipt"]
        self.assertEqual(receipt["adopted_value"], 100.0)
        self.assertEqual(receipt["consumed_voucher_count"], 1)
        self.assertEqual([v["voucher_id"] for v in receipt["consumed_vouchers"]], [V1])
        scope = {item["task_id"]: item for item in receipt["remaining_scope"]}
        self.assertIn(task_id, scope)
        self.assertEqual(scope[task_id]["value"], 102.0)
        self.assertIn("CHK-QLAN-20261125", scope)
        self.assertEqual(receipt["operation_basis"]["original_text"], "100万m³")

        # 幂等重完成：同一回执、不新增消费。
        redo = svc.complete_case(LIVE)
        self.assertEqual(redo["receipt"]["receipt_id"], receipt["receipt_id"])

        after = svc.get_case(LIVE)
        v1 = next(v for v in after["vouchers"] if v["voucher_id"] == V1)
        self.assertEqual(v1["state"], "consumed")
        tasks = {t["task_id"]: t for t in after["check_tasks"]}
        self.assertEqual(tasks[task_id]["status"], "pending")
        self.assertEqual(tasks["CHK-QLAN-20261125"]["status"], "pending")

        # 办理 102 后续核对 → 下一轮 102 生效凭证；本轮回执不变。
        handled = svc.handle_task(task_id, {"confirmed_value": 102, "conclusion": "确认"})
        self.assertEqual(handled["task"]["status"], "handled")
        self.assertEqual(handled["voucher"]["value"], 102.0)
        self.assertEqual(handled["voucher"]["state"], "effective")
        self.assertIsNone(handled["voucher"]["consumed_by_receipt"])
        self.assertEqual(svc.receipt_by_bulletin(9)["adopted_value"], 100.0)

    def test_generic_water_resource_action_consumes_voucher(self) -> None:
        wr = service_for("water_resource")
        entry, message = wr.run_action(9, "完成编制", "工作台动作")
        self.assertIsNotNone(entry, message)
        self.assertIn("RCPT-QLAN-20261120", message)
        self.assertEqual(entry["reconcile_receipt"]["adopted_value"], 100.0)
        self.assertEqual(entry["status"], "已审核")

        # 再次走通用动作：幂等返回同一回执。
        entry2, _ = wr.run_action(9, "完成编制")
        self.assertEqual(entry2["reconcile_receipt"]["receipt_id"], "RCPT-QLAN-20261120")

    def test_issued_bulletin_traceability(self) -> None:
        trace = svc.capacity_trace(10)
        self.assertEqual(trace["operation_original_capacity"], "95万m³")
        self.assertTrue(any(r["receipt_id"] == "RCPT-2025-BSX-0001" for r in trace["receipts"]))
        receipt = svc.get_receipt("RCPT-2025-BSX-0001")
        self.assertEqual(receipt["adopted_value"], 95.0)
        self.assertEqual(receipt["consumed_voucher_count"], 1)

    def test_invalid_correction_value_rejected(self) -> None:
        with self.assertRaises(ReconcileError):
            svc.submit_correction(LIVE, {"to_value": "不是数值"})
        with self.assertRaises(ReconcileError):
            svc.submit_correction(LIVE, {"to_value": 100})  # 与拟稿值相同

    def test_concurrent_completion_single_consumption(self) -> None:
        barrier = threading.Barrier(8)

        def complete(_idx: int) -> dict:
            barrier.wait()
            return svc.complete_case(LIVE)

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(complete, range(8)))

        receipt_ids = {r["receipt"]["receipt_id"] for r in results}
        self.assertEqual(receipt_ids, {"RCPT-QLAN-20261120"})
        self.assertTrue(all(r["ok"] for r in results))

        with sqlite3.connect(store.path) as db:
            consumption = db.execute(
                "SELECT COUNT(*) FROM reconcile_consumption WHERE voucher_id = ?", (V1,)
            ).fetchone()[0]
            bulletin_receipts = db.execute(
                "SELECT COUNT(*) FROM reconcile_bulletin_receipt WHERE bulletin_id = 9"
            ).fetchone()[0]
            all_consumption = db.execute("SELECT COUNT(*) FROM reconcile_consumption").fetchone()[0]
        self.assertEqual(consumption, 1)
        self.assertEqual(bulletin_receipts, 1)
        # 种子里白石溪案例 1 条消费 + 本案例 1 条。
        self.assertEqual(all_consumption, 2)

        receipts = svc.list_receipts()
        qlan = [r for r in receipts if r["case_id"] == LIVE]
        self.assertEqual(len(qlan), 1)
        voucher = next(v for v in svc._collection("vouchers") if v["voucher_id"] == V1)
        self.assertEqual(voucher["state"], "consumed")
        self.assertEqual(voucher["consumed_by_receipt"], "RCPT-QLAN-20261120")


if __name__ == "__main__":
    unittest.main(verbosity=2)
