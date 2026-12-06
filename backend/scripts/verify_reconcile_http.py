#!/usr/bin/env python3
"""库容核对一致性场景的端到端核对脚本（仅用标准库）。

用法：
    python3 scripts/verify_reconcile_http.py [BASE_URL]

默认 BASE_URL=http://127.0.0.1:8000。脚本会先调用 /api/reconcile/reset-demo
把 100→102 场景恢复到初始状态，然后按任务叙述逐步操作并断言：

  1. 重开取 100 的拟稿：已采用 100 与仍在校核项可区分，且联系到运行确认；
  2. 运行侧提交 102 更正，生成可办理的后续核对；
  3. 同时办两端确认；
  4. 完成编制消费凭证，回执标出实际采用值 100、时段、仍须补核范围（含 102 与下一时段）；
  5. 重复完成/重查回执：仅一份库容实际采用、仅消费一份凭证、回执唯一；
  6. 旧稿 100 依据（凭证+运行记录原值）与 102 后续核对均可查；
  7. 已签发公报（白石溪 95）的采纳值与运行记录原值可追溯；
  8. 后续核对任务可办理（办理 102 任务后形成下一轮 102 生效凭证）。
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:8000"

failures: list[str] = []
checks = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global checks
    checks += 1
    mark = "PASS" if condition else "FAIL"
    print(f"[{mark}] {name}" + (f" — {detail}" if detail and not condition else ""))
    if not condition:
        failures.append(f"{name}: {detail}")


def call(method: str, path: str, body: dict | None = None, expect_ok: bool = True):
    url = f"{BASE}{path}"
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            status = resp.status
    except urllib.error.HTTPError as exc:
        payload = json.loads(exc.read().decode("utf-8") or "{}")
        status = exc.code
    if expect_ok and status >= 400:
        raise AssertionError(f"{method} {path} -> HTTP {status}: {payload}")
    return status, payload


def main() -> int:
    print(f"== 库容核对一致性 E2E 核对，目标 {BASE} ==")

    status, health = call("GET", "/api/health")
    check("健康检查", status == 200 and health.get("ok") is True, str(health))

    # 0. 重置演示场景，保证可重复执行。
    _, reset = call("POST", "/api/reconcile/reset-demo", {})
    check("重置演示场景", reset.get("ok") is True, str(reset))

    # 1. 重开取 100 的拟稿。
    _, case = call("GET", "/api/reconcile/cases/RC-QLAN-20261120")
    check("案例存在且为编制中", case.get("state") == "drafting" and case["bulletin"]["status"] == "编制中",
          f"state={case.get('state')}, bulletin={case.get('bulletin', {}).get('status')}")
    lines = {ln["kind"]: ln for ln in case["capacity_lines"]}
    adopted = lines.get("adopted", {})
    check("拟稿已采用库容为 100 万m³", adopted.get("value") == 100.0 and adopted.get("unit") == "万m³",
          str(adopted))
    check("100 依据关联生效凭证 V1", adopted.get("voucher_id") == "CAPV-QLAN-20261120-V1"
          and adopted.get("voucher_state") == "effective", str(adopted))
    check("100 关联运行确认（林调度）", (adopted.get("confirmation") or {}).get("by") == "林调度"
          and bool((adopted.get("confirmation") or {}).get("at")), str(adopted.get("confirmation")))
    check("所据运行记录原值为 100 万m³", adopted.get("operation_original_value") == 100.0
          and adopted.get("operation_original_text") == "100万m³", str(adopted))
    check("运行记录 #9 当前库容字段仍为 100万m³", case["operation_record"]["库容"] == "100万m³",
          str(case["operation_record"].get("库容")))
    pending_kinds = [ln for ln in case["capacity_lines"] if ln.get("state") == "verifying"]
    check("重开时能区分仍在校核库容（至少含下一时段 101）",
          any(ln.get("value") == 101.0 and ln["kind"] == "period_pending" for ln in pending_kinds),
          str([(ln["kind"], ln.get("value")) for ln in case["capacity_lines"]]))
    check("入库复核结果为 102 更正且尚未提交",
          case["inbound_review"]["to_value"] == 102.0 and case["inbound_review"]["submitted"] is False,
          str(case.get("inbound_review")))

    # 已签发公报追溯案例。
    _, issued = call("GET", "/api/reconcile/cases/RC-BSX-20251018")
    check("已签发案例状态", issued.get("issued") is True and issued["bulletin"]["status"] == "已发布",
          f"issued={issued.get('issued')}, status={issued['bulletin'].get('status')}")
    _, trace = call("GET", "/api/reconcile/operation-records/10/capacity-trace")
    check("已签发公报所据运行记录原值可查回（95万m³）",
          trace.get("operation_original_capacity") == "95万m³"
          and any(r["receipt_id"] == "RCPT-2025-BSX-0001" and r["adopted_value"] == 95.0
                  for r in trace.get("receipts", [])),
          str(trace.get("operation_original_capacity")))
    _, issued_receipt = call("GET", "/api/reconcile/receipts/RCPT-2025-BSX-0001")
    check("已签发回执仅消费一份凭证且采纳 95",
          issued_receipt["consumed_voucher_count"] == 1
          and issued_receipt["adopted_value"] == 95.0
          and issued_receipt["consumed_vouchers"][0]["voucher_id"] == "CAPV-BSX-20251018-V1",
          str(issued_receipt))

    # 2. 运行侧提交 102 更正。
    _, corr_resp = call("POST", "/api/reconcile/cases/RC-QLAN-20261120/corrections", {
        "to_value": 102,
        "reason": "库容曲线复核：同一时段确认库容更正为102万m³",
        "handler": "林调度",
    })
    check("提交 102 更正成功", corr_resp.get("ok") is True and corr_resp["correction"]["to_value"] == 102.0,
          str(corr_resp))
    corr_id = corr_resp["correction"]["correction_id"]
    task_id = corr_resp["task"]["task_id"]
    check("102 更正派生可办理后续核对任务",
          corr_resp["task"]["status"] == "pending" and corr_resp["task"]["value"] == 102.0
          and corr_resp["task"]["action_label"] == "办理核对", str(corr_resp.get("task")))

    # 重复提交同一更正应幂等，不产生第二张单/第二任务。
    _, corr_again = call("POST", "/api/reconcile/cases/RC-QLAN-20261120/corrections", {"to_value": 102})
    check("重复提交更正幂等", corr_again.get("already_exists") is True
          and corr_again["correction"]["correction_id"] == corr_id, str(corr_again))

    # 3. 同时办两端确认。
    _, both = call("POST", f"/api/reconcile/corrections/{corr_id}/confirm-both", {})
    check("两端确认完成", both.get("ok") is True
          and both["correction"]["status"] == "both_confirmed"
          and both["correction"]["operation_confirmation"]["by"] == "林调度"
          and both["correction"]["bulletin_confirmation"]["by"] == "苏编辑"
          and bool(both["correction"]["operation_confirmation"]["at"])
          and bool(both["correction"]["bulletin_confirmation"]["at"]), str(both))

    # 4. 完成编制，消费凭证并出回执。
    _, complete = call("POST", "/api/reconcile/cases/RC-QLAN-20261120/complete",
                      {"remark": "E2E 核对：完成2026年度青岚河流域公报编制"})
    check("完成编制成功", complete.get("ok") is True, str(complete))
    receipt = complete["receipt"]
    check("回执实际采用值为 100 万m³（旧稿锁定值）",
          receipt["adopted_value"] == 100.0 and receipt["adopted_text"] == "100万m³", str(receipt.get("adopted")))
    check("回执标出该时段", receipt["period"] == "2026-11-20 08:00"
          and receipt["period_label"] == "2026年11月20日08时", f"{receipt.get('period')} / {receipt.get('period_label')}")
    check("回执仅消费一份库容凭证且就是 100 的 V1",
          receipt["consumed_voucher_count"] == 1
          and [v["voucher_id"] for v in receipt["consumed_vouchers"]] == ["CAPV-QLAN-20261120-V1"]
          and receipt["consumed_vouchers"][0]["value"] == 100.0, str(receipt["consumed_vouchers"]))
    scope_ids = {s["task_id"]: s for s in receipt["remaining_scope"]}
    check("回执仍须补核范围含 102 更正后续核对",
          task_id in scope_ids and scope_ids[task_id]["value"] == 102.0, str(list(scope_ids)))
    check("回执仍须补核范围含下一时段 101 核对",
          "CHK-QLAN-20261125" in scope_ids and scope_ids["CHK-QLAN-20261125"]["value"] == 101.0,
          str(list(scope_ids)))
    check("回执快照保留旧稿运行记录原值 100",
          receipt["operation_basis"]["operation_id"] == 9
          and receipt["operation_basis"]["original_value"] == 100.0
          and receipt["operation_basis"]["original_text"] == "100万m³", str(receipt["operation_basis"]))
    check("公报状态流转为已审核", complete["bulletin"]["status"] == "已审核"
          and complete["bulletin"]["核对回执"] == receipt["receipt_id"], str(complete["bulletin"].get("status")))

    # 5. 幂等：再次完成 / 通用动作 / 按公报重查回执，都只能得到同一份回执、不二次消费。
    _, complete2 = call("POST", "/api/reconcile/cases/RC-QLAN-20261120/complete", {})
    check("重复完成返回同一回执", complete2["receipt"]["receipt_id"] == receipt["receipt_id"],
          f"{complete2['receipt']['receipt_id']} != {receipt['receipt_id']}")
    _, generic_action = call("POST", "/api/water_resource/9/actions", {"action": "完成编制", "remark": "工作台再次点击"})
    check("通用公报动作幂等且带回执", generic_action.get("ok") is True
          and generic_action["entry"]["reconcile_receipt"]["receipt_id"] == receipt["receipt_id"],
          str(generic_action)[:300])
    _, requery = call("GET", "/api/reconcile/bulletins/9/receipt")
    check("重查公报编制回执一致", requery["receipt"]["receipt_id"] == receipt["receipt_id"]
          and requery["receipt"]["adopted_value"] == 100.0, str(requery))
    _, receipts = call("GET", "/api/reconcile/receipts")
    qlan_receipts = [r for r in receipts["items"] if r["case_id"] == "RC-QLAN-20261120"]
    check("该案例只有一份回执（仅一份库容实际采用）", len(qlan_receipts) == 1,
          str([r["receipt_id"] for r in qlan_receipts]))

    # 重查案例：旧稿依据仍在、凭证已消费、102 核对仍待办理且可找到。
    _, case_after = call("GET", "/api/reconcile/cases/RC-QLAN-20261120")
    v1 = next(v for v in case_after["vouchers"] if v["voucher_id"] == "CAPV-QLAN-20261120-V1")
    check("V1 凭证状态为已消费并指向回执", v1["state"] == "consumed"
          and v1["consumed_by_receipt"] == receipt["receipt_id"], str(v1.get("state")))
    locked_after = case_after["locked_adoption"]
    check("旧稿保留的 100 依据完整可查", locked_after["value"] == 100.0
          and locked_after["voucher_id"] == "CAPV-QLAN-20261120-V1"
          and locked_after["operation_original_text"] == "100万m³", str(locked_after))
    tasks_now = {t["task_id"]: t for t in case_after["check_tasks"]}
    check("102 后续核对仍在台账且待办理（未入本轮值）",
          tasks_now.get(task_id, {}).get("status") == "pending"
          and tasks_now[task_id]["value"] == 102.0, str(tasks_now.get(task_id)))
    check("下一笔 101 核对仍可找到", tasks_now.get("CHK-QLAN-20261125", {}).get("status") == "pending",
          str(tasks_now.get("CHK-QLAN-20261125")))
    _, task_list = call("GET", "/api/reconcile/check-tasks?status=pending")
    pending_ids = {t["task_id"] for t in task_list["items"]}
    check("待办台账接口包含两笔核对", {task_id, "CHK-QLAN-20261125"} <= pending_ids, str(pending_ids))

    _, trace9 = call("GET", "/api/reconcile/operation-records/9/capacity-trace")
    check("运行记录 #9 追溯链含 100 凭证/102 更正/回执消费",
          any(v["voucher_id"] == "CAPV-QLAN-20261120-V1" for v in trace9["vouchers"])
          and any(c["correction_id"] == corr_id for c in trace9["corrections"])
          and any(r["receipt_id"] == receipt["receipt_id"] for r in trace9["receipts"]),
          str([e["text"] for e in trace9["timeline"]]))

    # 8. 102 后续核对可办理：办理后形成下一轮 102 生效凭证（不影响本轮回执）。
    _, handled = call("POST", f"/api/reconcile/check-tasks/{task_id}/handle", {
        "conclusion": "复核资料齐全，102万m³确认，纳入下一轮公报",
        "confirmed_value": 102,
        "handler": "林调度",
    })
    check("102 后续核对可办理并办结", handled.get("ok") is True
          and handled["task"]["status"] == "handled", str(handled))
    check("办理后形成下一轮 102 生效凭证（未消费）",
          handled["voucher"]["value"] == 102.0 and handled["voucher"]["state"] == "effective"
          and handled["voucher"]["consumed_by_receipt"] is None, str(handled.get("voucher")))
    _, receipt_still = call("GET", "/api/reconcile/bulletins/9/receipt")
    check("办理后续核对不改变本轮回执的唯一采用值 100",
          receipt_still["receipt"]["adopted_value"] == 100.0
          and receipt_still["receipt"]["consumed_voucher_count"] == 1, str(receipt_still["receipt"]))

    print(f"\n== 共 {checks} 项核对，失败 {len(failures)} 项 ==")
    if failures:
        for item in failures:
            print(" - FAIL:", item)
        return 1
    print("全部断言通过：100 旧稿依据保留、102 形成可办理后续核对、回执仅一份库容实际采用。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
