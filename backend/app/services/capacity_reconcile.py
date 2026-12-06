"""库容核对一致性领域服务。

把「水库运行记录的库容确认（校核凭证）」与「水资源公报拟稿的采纳记录」对齐，
落实四条一致性控制：

1. 重新打开公报拟稿时，``capacity_lines`` 明确区分「已采用库容」与「仍在校核库容」，
   每条值都带凭证/核对单与对应的运行确认（经办人、时间），并可回链运行记录；
2. 同一时段出现 100→102 更正时，更正不覆盖拟稿已锁定的依据，而是生成更正单和
   可办理的后续核对任务，两端确认全程留痕；
3. 公报完成编制在**一个事务**内消费拟稿锁定的那一份生效凭证，并通过
   ``reconcile_consumption`` / ``reconcile_bulletin_receipt`` 两张守卫表保证
   「同一次编制只取得一份生效确认」「一份凭证至多被一份回执消费」「一份公报至多一份回执」；
   重复完成返回同一份回执（幂等）；
4. 回执快照实际采用值、时段、消费凭证和仍须补核范围；已签发公报的采纳值与
   所据运行记录原值保存在回执与案例快照中，可经案例详情或运行记录追溯接口查回。

存储沿用本项目的 SQLite + JSON 集合风格，新增 ``reconcile_*`` 表，
不影响 18 个通用模块的概览计数。
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime
from typing import Any, Iterator

from app.reconcile_seed import (
    RECONCILE_BULLETIN_RECEIPT_SEED,
    RECONCILE_COLLECTIONS,
    RECONCILE_CONSUMPTION_SEED,
    seed_collections_copy,
)
from app.seed import SEED_ROWS
from app.store import store

COLLECTION_NAMES = ("cases", "vouchers", "corrections", "check_tasks", "receipts", "events")


class ReconcileError(Exception):
    """业务规则错误；``status_code`` 供路由层映射 HTTP 状态。"""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def parse_capacity(value: Any) -> float:
    """把 ``102`` / ``'102'`` / ``'102万m³'`` / ``'100.5 万m3'`` 解析为数值（万立方米）。"""
    if isinstance(value, bool):
        raise ReconcileError(f"库容数值无法识别：{value!r}")
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value or "").strip()
    for token in ("万m³", "万m3", "m³", "m3", "万立方米", "万", " ", ","):
        text = text.replace(token, "")
    if not text:
        raise ReconcileError("库容数值不能为空")
    try:
        return float(text)
    except ValueError as exc:
        raise ReconcileError(f"库容数值无法识别：{value!r}") from exc


def format_value(value: float, unit: str = "万m³") -> str:
    return f"{value:g}{unit}"


# ---- 集合级 JSON 存取（在指定连接/事务上操作） ----

def ensure_reconcile_schema(db: sqlite3.Connection) -> None:
    db.execute(
        "CREATE TABLE IF NOT EXISTS reconcile_collections ("
        "name TEXT PRIMARY KEY, records TEXT NOT NULL)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS reconcile_consumption ("
        "voucher_id TEXT PRIMARY KEY, receipt_id TEXT NOT NULL, "
        "bulletin_id INTEGER NOT NULL, case_id TEXT NOT NULL, consumed_at TEXT NOT NULL)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS reconcile_bulletin_receipt ("
        "bulletin_id INTEGER PRIMARY KEY, receipt_id TEXT NOT NULL)"
    )


def seed_reconcile_tables(db: sqlite3.Connection) -> None:
    """首次建库时写入场景种子；已存在的集合/守卫不覆盖运行期状态。"""
    ensure_reconcile_schema(db)
    for name, rows in RECONCILE_COLLECTIONS.items():
        db.execute(
            "INSERT OR IGNORE INTO reconcile_collections(name, records) VALUES (?, ?)",
            (name, json.dumps(rows, ensure_ascii=False)),
        )
    for row in RECONCILE_CONSUMPTION_SEED:
        db.execute(
            "INSERT OR IGNORE INTO reconcile_consumption VALUES (?, ?, ?, ?, ?)",
            (row["voucher_id"], row["receipt_id"], row["bulletin_id"],
             row["case_id"], row["consumed_at"]),
        )
    for row in RECONCILE_BULLETIN_RECEIPT_SEED:
        db.execute(
            "INSERT OR IGNORE INTO reconcile_bulletin_receipt VALUES (?, ?)",
            (row["bulletin_id"], row["receipt_id"]),
        )


def load_collection(db: sqlite3.Connection, name: str) -> list[dict[str, Any]]:
    row = db.execute(
        "SELECT records FROM reconcile_collections WHERE name = ?", (name,)
    ).fetchone()
    return json.loads(row[0]) if row else []


def save_collection(db: sqlite3.Connection, name: str, rows: list[dict[str, Any]]) -> None:
    db.execute(
        "INSERT INTO reconcile_collections(name, records) VALUES (?, ?) "
        "ON CONFLICT(name) DO UPDATE SET records = excluded.records",
        (name, json.dumps(rows, ensure_ascii=False)),
    )


class CapacityReconcileService:
    """库容核对一致性的全部业务规则都集中在本类，路由层只做参数与响应分派。"""

    def __init__(self) -> None:
        with closing(store.connect()) as db, db:
            seed_reconcile_tables(db)

    # ---- 基础读取 ----

    @contextmanager
    def _write_tx(self) -> Iterator[sqlite3.Connection]:
        """仅操作 reconcile_* 表的写事务（BEGIN IMMEDIATE 串行化并发写）。"""
        with closing(store.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                db.commit()
            except Exception:
                db.rollback()
                raise

    def _collection(self, name: str) -> list[dict[str, Any]]:
        with closing(store.connect()) as db:
            return load_collection(db, name)

    def _find_case_raw(self, case_id: str) -> dict[str, Any]:
        case = next((c for c in self._collection("cases") if c["case_id"] == case_id), None)
        if case is None:
            raise ReconcileError(f"库容核对案例 {case_id} 不存在", 404)
        return case

    def find_case_by_bulletin(self, bulletin_id: int | str) -> dict[str, Any] | None:
        try:
            bid = int(bulletin_id)
        except (TypeError, ValueError):
            return None
        return next((c for c in self._collection("cases") if int(c["bulletin_id"]) == bid), None)

    # ---- 总览与案例 ----

    def overview(self) -> dict[str, Any]:
        cases = self._collection("cases")
        vouchers = self._collection("vouchers")
        corrections = self._collection("corrections")
        tasks = self._collection("check_tasks")
        receipts = self._collection("receipts")
        return {
            "ok": True,
            "stats": [
                {"label": "核对案例", "value": len(cases)},
                {"label": "编制回执", "value": len(receipts)},
                {"label": "生效未消费凭证", "value": sum(1 for v in vouchers if v["state"] == "effective")},
                {"label": "待办后续核对", "value": sum(1 for t in tasks if t["status"] == "pending")},
                {"label": "更正单", "value": len(corrections)},
            ],
            "scenario": {
                "live_case_id": "RC-QLAN-20261120",
                "issued_case_id": "RC-BSX-20251018",
                "reservoir": "青岚水库",
                "period": "2026-11-20 08:00",
                "initial_value": 100.0,
                "corrected_value": 102.0,
                "unit": "万m³",
            },
            "walkthrough": [
                {"step": 1, "key": "reopen", "title": "重新打开取100的拟稿",
                 "detail": "区分已采用的100万m³与仍在校核的102/下一时段101，并联系运行确认"},
                {"step": 2, "key": "submit_correction", "title": "运行侧提交102更正",
                 "detail": "生成更正单与可办理的后续核对任务"},
                {"step": 3, "key": "confirm_both", "title": "同时办两端确认",
                 "detail": "运行端确认更正、公报端确认本轮保留100依据并转后续核对"},
                {"step": 4, "key": "complete", "title": "完成编制消费凭证",
                 "detail": "仅消费锁定的一份100凭证，回执标注采用值、时段与补核范围"},
                {"step": 5, "key": "requery", "title": "重查回执与台账",
                 "detail": "仅一份库容实际采用；旧稿依据与下一笔核对均可找到、可办理"},
            ],
        }

    def list_cases(self) -> list[dict[str, Any]]:
        cases = self._collection("cases")
        vouchers = self._collection("vouchers")
        corrections = self._collection("corrections")
        tasks = self._collection("check_tasks")
        receipts = self._collection("receipts")
        result: list[dict[str, Any]] = []
        for case in cases:
            case_corrections = [c for c in corrections if c["case_id"] == case["case_id"]]
            latest_correction = case_corrections[-1] if case_corrections else None
            case_receipts = [r for r in receipts if r["case_id"] == case["case_id"]]
            locked = case.get("locked_adoption") or {}
            result.append({
                "case_id": case["case_id"],
                "title": case["title"],
                "state": case["state"],
                "state_label": case.get("state_label"),
                "reservoir_name": case["reservoir_name"],
                "reservoir_oper_id": case["reservoir_oper_id"],
                "period": case["period"],
                "period_label": case.get("period_label"),
                "unit": case["unit"],
                "bulletin_id": case["bulletin_id"],
                "bulletin_year": case["bulletin_year"],
                "bulletin_scope": case["bulletin_scope"],
                "bulletin_editor": case.get("bulletin_editor"),
                "operation_handler": case.get("operation_handler"),
                "locked_value": locked.get("value"),
                "locked_text": locked.get("value_text"),
                "locked_voucher_id": locked.get("voucher_id"),
                "receipt_id": case.get("receipt_id") or (case_receipts[-1]["receipt_id"] if case_receipts else None),
                "issued": bool(case.get("issued")),
                "voucher_count": sum(1 for v in vouchers if v["case_id"] == case["case_id"]),
                "open_task_count": sum(
                    1 for t in tasks
                    if t.get("case_id") == case["case_id"] and t["status"] == "pending"
                ),
                "latest_correction": (
                    {
                        "correction_id": latest_correction["correction_id"],
                        "from_value": latest_correction["from_value"],
                        "to_value": latest_correction["to_value"],
                        "status": latest_correction["status"],
                        "status_label": latest_correction.get("status_label"),
                    }
                    if latest_correction else None
                ),
            })
        return result

    def _capacity_lines(
        self,
        case: dict[str, Any],
        vouchers: list[dict[str, Any]],
        corrections: list[dict[str, Any]],
        tasks: list[dict[str, Any]],
        receipts: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """生成「已采用 / 仍在校核」对照行——重开拟稿时的核心视图契约。"""
        unit = case["unit"]
        locked = case["locked_adoption"]
        locked_voucher = next(
            (v for v in vouchers if v["voucher_id"] == locked.get("voucher_id")), None
        )
        consumed_receipt = next(
            (
                r for r in receipts
                if any(v.get("voucher_id") == locked.get("voucher_id") for v in r.get("consumed_vouchers", []))
            ),
            None,
        )
        if consumed_receipt is not None or (locked_voucher and locked_voucher["state"] == "consumed"):
            receipt_id = (
                consumed_receipt["receipt_id"]
                if consumed_receipt
                else (locked_voucher or {}).get("consumed_by_receipt")
            )
            adopted_state = "adopted_consumed"
            adopted_label = f"已实际采用（回执 {receipt_id} 已消费该凭证，仅一份）"
        else:
            adopted_state = "adopted_locked"
            adopted_label = "已采用（拟稿锁定依据，待完成编制时消费凭证）"
        lines: list[dict[str, Any]] = [{
            "line_key": locked["line_id"],
            "period": case["period"],
            "period_label": case.get("period_label"),
            "value": float(locked["value"]),
            "unit": unit,
            "value_text": locked.get("value_text") or format_value(float(locked["value"]), unit),
            "kind": "adopted",
            "state": adopted_state,
            "state_label": adopted_label,
            "voucher_id": locked.get("voucher_id"),
            "voucher_state": locked_voucher["state"] if locked_voucher else None,
            "operation_id": locked.get("operation_id"),
            "operation_original_value": locked.get("operation_original_value"),
            "operation_original_text": locked.get("operation_original_text"),
            "confirmation": {
                "label": "运行确认",
                "by": (locked_voucher or {}).get("confirmed_by") or case.get("operation_handler"),
                "at": (locked_voucher or {}).get("confirmed_at") or locked.get("locked_at"),
            },
            "receipt_id": (consumed_receipt["receipt_id"] if consumed_receipt else case.get("receipt_id")),
            "operation_link": {"module": "reservoir_oper", "id": locked.get("operation_id"),
                               "name": case["reservoir_name"]},
        }]

        for corr in corrections:
            task = next((t for t in tasks if t.get("task_id") == corr.get("check_task_id")), None)
            op_conf = corr.get("operation_confirmation") or {}
            handled = task is not None and task["status"] == "handled"
            lines.append({
                "line_key": f"CORR-LINE-{corr['correction_id']}",
                "period": corr["period"],
                "period_label": corr.get("period_label") or case.get("period_label"),
                "value": float(corr["to_value"]),
                "unit": corr.get("unit", unit),
                "value_text": format_value(float(corr["to_value"]), corr.get("unit", unit)),
                "kind": "correction_followup",
                "state": "verified_handled" if handled else "verifying",
                "state_label": (
                    "更正后续核对已办结（已形成下一轮生效凭证）"
                    if handled
                    else f"仍在校核（{format_value(float(corr['to_value']), corr.get('unit', unit))}更正未入本轮值，已转后续核对）"
                ),
                "correction_id": corr["correction_id"],
                "correction_status": corr["status"],
                "task_id": corr.get("check_task_id"),
                "task_status": task["status"] if task else None,
                "operation_id": corr.get("reservoir_oper_id"),
                "operation_original_value": corr.get("from_value"),
                "operation_original_text": format_value(float(corr["from_value"]), corr.get("unit", unit)),
                "confirmation": {
                    "label": "运行端更正确认",
                    "by": op_conf.get("by"),
                    "at": op_conf.get("at"),
                    "remark": op_conf.get("remark"),
                },
                "receipt_id": None,
                "operation_link": {"module": "reservoir_oper", "id": corr.get("reservoir_oper_id"),
                                   "name": case["reservoir_name"]},
            })

        for task in tasks:
            if task.get("kind") == "correction_followup":
                continue
            handled = task["status"] == "handled"
            lines.append({
                "line_key": f"TASK-LINE-{task['task_id']}",
                "period": task["period"],
                "period_label": task.get("period_label"),
                "value": float(task.get("value") or 0),
                "unit": task.get("unit", unit),
                "value_text": format_value(float(task.get("value") or 0), task.get("unit", unit)),
                "kind": "period_pending",
                "state": "verified_handled" if handled else "verifying",
                "state_label": (
                    "时段校核已办结"
                    if handled
                    else f"仍在校核（{task.get('kind_label') or '时段校核'}·下一笔核对，未入本轮值）"
                ),
                "task_id": task["task_id"],
                "task_status": task["status"],
                "operation_id": task.get("reservoir_oper_id"),
                "operation_original_value": task.get("value"),
                "operation_original_text": format_value(float(task.get("value") or 0), task.get("unit", unit)),
                "confirmation": None,
                "receipt_id": None,
                "operation_link": {"module": "reservoir_oper", "id": task.get("reservoir_oper_id"),
                                   "name": task.get("reservoir_name", case["reservoir_name"])},
            })
        return lines

    def get_case(self, case_id: str) -> dict[str, Any]:
        case = self._find_case_raw(case_id)
        vouchers = sorted(
            (v for v in self._collection("vouchers") if v["case_id"] == case_id),
            key=lambda v: int(v.get("version", 1)),
        )
        corrections = [c for c in self._collection("corrections") if c["case_id"] == case_id]
        tasks = [t for t in self._collection("check_tasks") if t.get("case_id") == case_id]
        receipts = sorted(
            (r for r in self._collection("receipts") if r["case_id"] == case_id),
            key=lambda r: r.get("created_at", ""),
        )
        events = sorted(
            (e for e in self._collection("events") if e.get("case_id") == case_id),
            key=lambda e: e.get("event_id", ""),
        )
        return {
            **case,
            "bulletin": store.find("water_resource", int(case["bulletin_id"])),
            "operation_record": store.find("reservoir_oper", int(case["reservoir_oper_id"])),
            "operation_records": [
                row for row in store.rows("reservoir_oper")
                if row.get("水库名称") == case["reservoir_name"]
            ],
            "vouchers": vouchers,
            "corrections": corrections,
            "check_tasks": tasks,
            "receipts": receipts,
            "events": events,
            "capacity_lines": self._capacity_lines(case, vouchers, corrections, tasks, receipts),
        }

    # ---- 运行侧提交更正 ----

    def submit_correction(
        self, case_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        case = self._find_case_raw(case_id)
        inbound = case.get("inbound_review") or {}
        if payload.get("to_value") is None or payload.get("to_value") == "":
            if inbound.get("to_value") is None:
                raise ReconcileError("缺少更正后的库容值 to_value")
            to_value = float(inbound["to_value"])
        else:
            to_value = parse_capacity(payload.get("to_value"))
        reason = (
            payload.get("reason")
            or inbound.get("result")
            or "运行复核确认库容需要更正"
        )
        handler = payload.get("handler") or case.get("operation_handler") or "运行记录经办人"

        with self._write_tx() as db:
            cases = load_collection(db, "cases")
            corrections = load_collection(db, "corrections")
            tasks = load_collection(db, "check_tasks")
            events = load_collection(db, "events")
            case_row = next(c for c in cases if c["case_id"] == case_id)

            existing = next(
                (
                    c for c in corrections
                    if c["case_id"] == case_id
                    and abs(float(c["to_value"]) - to_value) < 1e-9
                ),
                None,
            )
            if existing is not None:
                task = next((t for t in tasks if t.get("task_id") == existing.get("check_task_id")), None)
                return {
                    "ok": True,
                    "already_exists": True,
                    "message": f"更正单 {existing['correction_id']}（{format_value(existing['from_value'], existing['unit'])}→"
                               f"{format_value(existing['to_value'], existing['unit'])}）已提交，未重复建单",
                    "correction": existing,
                    "task": task,
                }

            locked = case_row["locked_adoption"]
            from_value = float(locked["value"])
            if abs(to_value - from_value) < 1e-9:
                raise ReconcileError(f"更正后库容 {format_value(to_value, case_row['unit'])} 与拟稿采用值相同，无需更正")
            seq = len([c for c in corrections if c["case_id"] == case_id]) + 1
            code = case_id[3:]  # 去掉 "RC-"
            correction_id = f"CORR-{code}-{seq:02d}"
            task_id = f"CHK-{code}-CORR{seq:02d}"
            ts = now_text()

            correction = {
                "correction_id": correction_id,
                "case_id": case_id,
                "reservoir_oper_id": case_row["reservoir_oper_id"],
                "reservoir_name": case_row["reservoir_name"],
                "period": case_row["period"],
                "period_label": case_row.get("period_label"),
                "from_value": from_value,
                "to_value": to_value,
                "unit": case_row["unit"],
                "reason": reason,
                "source": payload.get("source") or "运行复核结果",
                "review_id": inbound.get("review_id"),
                "status": "submitted",
                "status_label": "已提交·待两端确认",
                "submitted_by": handler,
                "submitted_at": ts,
                "operation_confirmation": {"by": None, "at": None, "remark": None},
                "bulletin_confirmation": {"by": None, "at": None, "remark": None},
                "check_task_id": task_id,
                "follow_up_voucher_id": None,
            }
            task = {
                "task_id": task_id,
                "kind": "correction_followup",
                "kind_label": "更正后续核对",
                "title": f"{case_row['reservoir_name']}{case_row.get('period_label')}库容"
                         f"{from_value:g}→{to_value:g}{case_row['unit']}更正后续核对",
                "case_id": case_id,
                "correction_id": correction_id,
                "reservoir_oper_id": case_row["reservoir_oper_id"],
                "reservoir_name": case_row["reservoir_name"],
                "period": case_row["period"],
                "period_label": case_row.get("period_label"),
                "value": to_value,
                "from_value": from_value,
                "unit": case_row["unit"],
                "status": "pending",
                "status_label": "待办理",
                "assignee": handler,
                "created_at": ts,
                "source": "102更正派生",
                "handle_result": None,
                "action_label": "办理核对",
                "note": f"更正单 {correction_id} 派生：{reason}；该值不进入本轮编制采用值，须形成可办理的后续核对",
            }
            corrections.append(correction)
            tasks.append(task)
            if case_row.get("inbound_review"):
                case_row["inbound_review"]["submitted"] = True
                case_row["inbound_review"]["submitted_at"] = ts
                case_row["inbound_review"]["correction_id"] = correction_id
            case_row["updated_at"] = ts
            events.append(self._event(events, case_id, ts, handler, "submit_correction",
                                      f"运行侧提交更正单 {correction_id}：{format_value(from_value, case_row['unit'])}→"
                                      f"{format_value(to_value, case_row['unit'])}，派生后续核对 {task_id}"))
            save_collection(db, "cases", cases)
            save_collection(db, "corrections", corrections)
            save_collection(db, "check_tasks", tasks)
            save_collection(db, "events", events)
            return {
                "ok": True,
                "already_exists": False,
                "message": f"运行侧已提交 {format_value(from_value, case_row['unit'])}→"
                           f"{format_value(to_value, case_row['unit'])} 更正，更正单 {correction_id} 与后续核对 {task_id} 已建立",
                "correction": correction,
                "task": task,
            }

    # ---- 两端确认 ----

    def confirm_correction(
        self, correction_id: str, side: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        payload = payload or {}
        if side not in ("operation", "bulletin", "both"):
            raise ReconcileError(f"未知确认端：{side}")
        with self._write_tx() as db:
            corrections = load_collection(db, "corrections")
            cases = load_collection(db, "cases")
            events = load_collection(db, "events")
            correction = next((c for c in corrections if c["correction_id"] == correction_id), None)
            if correction is None:
                raise ReconcileError(f"更正单 {correction_id} 不存在", 404)
            case_row = next((c for c in cases if c["case_id"] == correction["case_id"]), None) or {}
            ts = now_text()
            messages: list[str] = []
            if side in ("operation", "both"):
                by = payload.get("operator") or case_row.get("operation_handler") or "运行记录经办人"
                remark = payload.get("remark") or (
                    f"运行端确认：复核结果成立，同一时段库容更正为 {format_value(correction['to_value'], correction['unit'])}"
                )
                correction["operation_confirmation"] = {"by": by, "at": ts, "remark": remark}
                messages.append(f"运行端已由 {by} 确认")
            if side in ("bulletin", "both"):
                by = payload.get("operator") or case_row.get("bulletin_editor") or "公报编辑"
                remark = payload.get("remark") or (
                    f"公报端确认：本轮拟稿保留已锁定的 {format_value(correction['from_value'], correction['unit'])} 依据并完成编制，"
                    f"{format_value(correction['to_value'], correction['unit'])} 更正转入后续核对"
                )
                correction["bulletin_confirmation"] = {"by": by, "at": ts, "remark": remark}
                messages.append(f"公报端已由 {by} 确认")

            op_done = bool(correction["operation_confirmation"].get("at"))
            bl_done = bool(correction["bulletin_confirmation"].get("at"))
            if op_done and bl_done:
                correction["status"] = "both_confirmed"
                correction["status_label"] = "两端已确认·转后续核对"
            elif op_done:
                correction["status"] = "operation_confirmed"
                correction["status_label"] = "运行端已确认·待公报端确认"
            else:
                correction["status"] = "bulletin_confirmed"
                correction["status_label"] = "公报端已确认·待运行端确认"
            if case_row:
                case_row["updated_at"] = ts
            label = "；".join(messages) + f"（更正单 {correction_id} 当前状态：{correction['status_label']}）"
            events.append(self._event(events, correction["case_id"], ts,
                                      payload.get("operator") or "两端经办人", "confirm_both" if side == "both" else f"confirm_{side}",
                                      label))
            save_collection(db, "corrections", corrections)
            save_collection(db, "cases", cases)
            save_collection(db, "events", events)
            return {"ok": True, "message": label, "correction": correction}

    # ---- 完成编制：消费唯一凭证 + 回执 ----

    def complete_case(self, case_id: str, remark: str | None = None, actor: str | None = None) -> dict[str, Any]:
        case = self._find_case_raw(case_id)
        bulletin_entry, receipt = self._complete_on_bulletin(case, remark, actor)
        return {
            "ok": True,
            "message": receipt["message"],
            "receipt": receipt,
            "bulletin": bulletin_entry,
        }

    def complete_for_bulletin(
        self, bulletin_id: int | str, remark: str | None = None
    ) -> tuple[dict[str, Any] | None, str, dict[str, Any] | None]:
        """供通用水资源公报动作「完成编制」分派调用；未关联案例时返回 None 让基类处理。"""
        case = self.find_case_by_bulletin(bulletin_id)
        if case is None:
            return None, f"公报 {bulletin_id} 未关联库容核对案例", None
        try:
            entry, receipt = self._complete_on_bulletin(case, remark, case.get("bulletin_editor"))
        except ReconcileError as exc:
            return None, exc.message, None
        return entry, receipt["message"], receipt

    def _complete_on_bulletin(
        self, case: dict[str, Any], remark: str | None, actor: str | None
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        bulletin_id = int(case["bulletin_id"])
        # 与 water_resource 模块的状态写入放在同一个 store.edit 事务里，
        # reconcile_* 守卫表与 modules 行原子提交。
        with store.edit("water_resource"):
            _db, _module, module_records = store.active.get()
            db = _db
            bulletin = next((r for r in module_records if int(r.get("id", 0)) == bulletin_id), None)
            if bulletin is None:
                raise ReconcileError(f"公报档案 {bulletin_id} 不存在或已归档", 404)

            existing_guard = db.execute(
                "SELECT receipt_id FROM reconcile_bulletin_receipt WHERE bulletin_id = ?",
                (bulletin_id,),
            ).fetchone()
            if existing_guard is not None:
                receipt = self.get_receipt(existing_guard[0])
                snapshot = dict(bulletin)
                snapshot["reconcile_receipt"] = receipt
                return snapshot, receipt

            if bulletin.get("status") not in ("编制中", "已编制"):
                raise ReconcileError(
                    f"公报当前状态为「{bulletin.get('status')}」，仅「编制中/已编制」可执行完成编制", 409
                )

            cases = load_collection(db, "cases")
            vouchers = load_collection(db, "vouchers")
            corrections = load_collection(db, "corrections")
            tasks = load_collection(db, "check_tasks")
            receipts = load_collection(db, "receipts")
            events = load_collection(db, "events")
            case_row = next(c for c in cases if c["case_id"] == case["case_id"])

            locked = case_row["locked_adoption"]
            voucher = next((v for v in vouchers if v["voucher_id"] == locked.get("voucher_id")), None)
            if voucher is None:
                raise ReconcileError(f"拟稿锁定的库容确认凭证 {locked.get('voucher_id')} 不存在", 409)
            if voucher["state"] == "consumed" or voucher.get("consumed_by_receipt"):
                raise ReconcileError(
                    f"凭证 {voucher['voucher_id']} 已被回执 {voucher.get('consumed_by_receipt')} 消费；"
                    "同一次编制只能取得一份生效库容确认",
                    409,
                )

            receipt_id = f"RCPT-{case_row['case_id'][3:]}"
            ts = now_text()

            # 回执「仍须补核范围」：本案例/同水库仍待办理的核对任务（含 102 更正派生任务与下一时段任务）。
            remaining_scope: list[dict[str, Any]] = []
            for task in tasks:
                if task.get("status") != "pending":
                    continue
                if task.get("case_id") == case_row["case_id"] or int(task.get("reservoir_oper_id") or 0) == int(
                    case_row.get("reservoir_oper_id") or 0
                ):
                    if task.get("kind") == "correction_followup":
                        reason = (
                            f"更正 {format_value(float(task.get('from_value') or 0), task.get('unit', case_row['unit']))}→"
                            f"{format_value(float(task['value']), task.get('unit', case_row['unit']))} 已经两端确认，"
                            "但不覆盖本轮已锁定依据，作为后续核对办理"
                        )
                    else:
                        reason = "该时段库容尚未取得生效确认，属于本轮之外仍须补核的范围"
                    remaining_scope.append({
                        "task_id": task["task_id"],
                        "title": task["title"],
                        "kind": task.get("kind_label") or task.get("kind"),
                        "period": task["period"],
                        "period_label": task.get("period_label"),
                        "value": task.get("value"),
                        "unit": task.get("unit", case_row["unit"]),
                        "reason": reason,
                        "_created_at": task.get("created_at", ""),
                    })
            # 最新派生的补核项（如 102 更正）排在前面，便于回执突出当前待办。
            remaining_scope.sort(key=lambda item: item.pop("_created_at", ""), reverse=True)

            operation = store.find("reservoir_oper", int(locked.get("operation_id") or case_row["reservoir_oper_id"]))
            adopted_value = float(locked["value"])
            receipt = {
                "receipt_id": receipt_id,
                "kind": "公报编制完成回执",
                "case_id": case_row["case_id"],
                "bulletin_id": bulletin_id,
                "bulletin_year": bulletin.get("公报年份") or case_row["bulletin_year"],
                "bulletin_scope": bulletin.get("公报范围") or case_row["bulletin_scope"],
                "reservoir_name": case_row["reservoir_name"],
                "period": case_row["period"],
                "period_label": case_row.get("period_label"),
                "adopted_value": adopted_value,
                "unit": case_row["unit"],
                "adopted_text": locked.get("value_text") or format_value(adopted_value, case_row["unit"]),
                "consumed_voucher_count": 1,
                "consumed_vouchers": [{
                    "voucher_id": voucher["voucher_id"],
                    "version": int(voucher.get("version", 1)),
                    "value": float(voucher["value"]),
                    "value_text": format_value(float(voucher["value"]), case_row["unit"]),
                    "confirmed_by": voucher.get("confirmed_by"),
                    "confirmed_at": voucher.get("confirmed_at"),
                }],
                "operation_basis": {
                    "operation_id": locked.get("operation_id"),
                    "reservoir_name": case_row["reservoir_name"],
                    "record_date": (operation or {}).get("记录日期"),
                    "recorder": (operation or {}).get("记录人") or case_row.get("operation_handler"),
                    "original_value": locked.get("operation_original_value"),
                    "original_text": locked.get("operation_original_text"),
                    "current_record_库容": (operation or {}).get("库容"),
                },
                "locked_basis": locked,
                "remaining_scope": remaining_scope,
                "remark": remark or "完成编制：消费拟稿锁定的一份生效库容确认凭证，实际采用值以锁定依据为准",
                "issued": False,
                "created_at": ts,
                "created_by": actor or case_row.get("bulletin_editor"),
                "message": (
                    f"回执 {receipt_id}：{bulletin.get('公报范围', case_row['bulletin_scope'])}"
                    f"{bulletin.get('公报年份', case_row['bulletin_year'])}年度公报完成编制，"
                    f"实际采用 {format_value(adopted_value, case_row['unit'])}（{case_row.get('period_label') or case_row['period']}），"
                    f"仅消费凭证 {voucher['voucher_id']} 一份；仍须补核 {len(remaining_scope)} 项"
                ),
            }

            # 硬守卫：并发/重复完成时，凭证主键与公报主键保证只消费一次、只出一份回执。
            try:
                db.execute(
                    "INSERT INTO reconcile_consumption(voucher_id, receipt_id, bulletin_id, case_id, consumed_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (voucher["voucher_id"], receipt_id, bulletin_id, case_row["case_id"], ts),
                )
                db.execute(
                    "INSERT INTO reconcile_bulletin_receipt(bulletin_id, receipt_id) VALUES (?, ?)",
                    (bulletin_id, receipt_id),
                )
            except sqlite3.IntegrityError as exc:
                raise ReconcileError(
                    "库容确认凭证已被消费或该公报已有回执；同一次编制只能取得一份生效确认", 409
                ) from exc

            voucher["state"] = "consumed"
            voucher["state_label"] = f"已消费·{receipt_id}"
            voucher["consumed_by_receipt"] = receipt_id
            voucher["consumed_at"] = ts

            receipts.append(receipt)
            case_row["state"] = "completed"
            case_row["state_label"] = "编制已完成·回执已生成（待审核发布）"
            case_row["receipt_id"] = receipt_id
            case_row["updated_at"] = ts

            bulletin["status"] = "已审核"
            bulletin["pending"] = True
            bulletin["reconcile_receipt_id"] = receipt_id
            bulletin["采纳库容"] = receipt["adopted_text"]
            bulletin["核对回执"] = receipt_id

            events.append(self._event(
                events, case_row["case_id"], ts, receipt["created_by"], "complete",
                f"完成编制并消费凭证 {voucher['voucher_id']}（{receipt['adopted_text']}），"
                f"生成回执 {receipt_id}；仍须补核 {len(remaining_scope)} 项",
            ))

            save_collection(db, "cases", cases)
            save_collection(db, "vouchers", vouchers)
            save_collection(db, "receipts", receipts)
            save_collection(db, "events", events)
            # corrections / tasks 本轮不变更，无需写回。

            snapshot = dict(bulletin)
            snapshot["reconcile_receipt"] = receipt
            return snapshot, receipt

    # ---- 回执查询 ----

    def list_receipts(self) -> list[dict[str, Any]]:
        return sorted(self._collection("receipts"), key=lambda r: r.get("created_at", ""))

    def get_receipt(self, receipt_id: str) -> dict[str, Any]:
        receipt = next((r for r in self._collection("receipts") if r["receipt_id"] == receipt_id), None)
        if receipt is None:
            raise ReconcileError(f"编制回执 {receipt_id} 不存在", 404)
        return receipt

    def receipt_by_bulletin(self, bulletin_id: int | str) -> dict[str, Any] | None:
        try:
            bid = int(bulletin_id)
        except (TypeError, ValueError):
            return None
        guard = None
        with closing(store.connect()) as db:
            row = db.execute(
                "SELECT receipt_id FROM reconcile_bulletin_receipt WHERE bulletin_id = ?", (bid,)
            ).fetchone()
            guard = row[0] if row else None
        if guard:
            return self.get_receipt(guard)
        return next((r for r in self._collection("receipts") if int(r.get("bulletin_id") or 0) == bid), None)

    # ---- 后续核对任务办理 ----

    def list_check_tasks(self, status: str | None = None, case_id: str | None = None) -> list[dict[str, Any]]:
        tasks = self._collection("check_tasks")
        if status:
            tasks = [t for t in tasks if t["status"] == status]
        if case_id:
            tasks = [t for t in tasks if t.get("case_id") == case_id]
        return sorted(tasks, key=lambda t: (t.get("created_at", ""), t["task_id"]))

    def handle_task(self, task_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self._write_tx() as db:
            tasks = load_collection(db, "check_tasks")
            vouchers = load_collection(db, "vouchers")
            corrections = load_collection(db, "corrections")
            events = load_collection(db, "events")
            task = next((t for t in tasks if t["task_id"] == task_id), None)
            if task is None:
                raise ReconcileError(f"核对任务 {task_id} 不存在", 404)
            if task["status"] == "handled":
                return {
                    "ok": True,
                    "already_handled": True,
                    "message": f"核对任务 {task_id} 已办结，未重复办理",
                    "task": task,
                    "voucher": next((v for v in vouchers if v.get("source_task_id") == task_id), None),
                }

            if payload.get("confirmed_value") not in (None, ""):
                confirmed = parse_capacity(payload.get("confirmed_value"))
            else:
                confirmed = float(task.get("value") or 0)
            conclusion = (payload.get("conclusion") or "").strip() or (
                f"核对完成，确认库容 {format_value(confirmed, task.get('unit', '万m³'))}，作为下一轮编制依据"
            )
            handler = payload.get("handler") or task.get("assignee") or "核对经办人"
            ts = now_text()

            task["status"] = "handled"
            task["status_label"] = "已办结"
            task["handle_result"] = {
                "conclusion": conclusion,
                "confirmed_value": confirmed,
                "unit": task.get("unit", "万m³"),
                "handler": handler,
                "handled_at": ts,
            }

            # 办理后形成该时段的下一份（或首份）生效凭证，供下一轮编制消费。
            same_period = [
                v for v in vouchers
                if int(v.get("reservoir_oper_id") or 0) == int(task.get("reservoir_oper_id") or 0)
                and v.get("period") == task.get("period")
            ]
            version = max((int(v.get("version", 1)) for v in same_period), default=0) + 1
            voucher_id = f"CAPV-{task['task_id'][4:]}-V{version}"
            operation = store.find("reservoir_oper", int(task["reservoir_oper_id"]))
            op_capacity_text = (operation or {}).get("库容")
            if op_capacity_text:
                try:
                    op_original_value = parse_capacity(op_capacity_text)
                except ReconcileError:
                    op_original_value = float(task.get("value") or 0)
            else:
                op_original_value = float(task.get("value") or 0)
            voucher = {
                "voucher_id": voucher_id,
                "case_id": task.get("case_id"),
                "reservoir_oper_id": task["reservoir_oper_id"],
                "reservoir_name": task.get("reservoir_name"),
                "period": task["period"],
                "period_label": task.get("period_label"),
                "version": version,
                "value": confirmed,
                "unit": task.get("unit", "万m³"),
                "voucher_type": "库容校核凭证（后续核对办结）",
                "confirmation_label": "运行确认（后续核对）",
                "confirmed_by": handler,
                "confirmed_at": ts,
                "source_operation_id": task["reservoir_oper_id"],
                "source_operation_original_value": op_original_value,
                "source_operation_original_text": op_capacity_text
                or format_value(float(task.get("value") or 0), task.get("unit", "万m³")),
                "state": "effective",
                "state_label": "生效·未消费（下一轮编制可用）",
                "consumed_by_receipt": None,
                "consumed_at": None,
                "source_task_id": task_id,
                "correction_id": task.get("correction_id"),
                "note": conclusion,
            }
            vouchers.append(voucher)

            correction = None
            if task.get("correction_id"):
                correction = next((c for c in corrections if c["correction_id"] == task["correction_id"]), None)
                if correction is not None:
                    correction["follow_up_voucher_id"] = voucher_id
                    correction["follow_up_closed_at"] = ts

            events.append(self._event(
                events, task.get("case_id") or "", ts, handler, "handle_task",
                f"办理核对任务 {task_id}：{conclusion}；形成下一轮生效凭证 {voucher_id}"
                f"（{format_value(confirmed, task.get('unit', '万m³'))}）",
            ))

            save_collection(db, "check_tasks", tasks)
            save_collection(db, "vouchers", vouchers)
            save_collection(db, "corrections", corrections)
            save_collection(db, "events", events)
            return {
                "ok": True,
                "already_handled": False,
                "message": f"后续核对 {task_id} 已办理办结，形成生效凭证 {voucher_id}（{format_value(confirmed, task.get('unit', '万m³'))}）",
                "task": task,
                "voucher": voucher,
                "correction": correction,
            }

    # ---- 运行记录原值追溯 ----

    def capacity_trace(self, operation_id: int | str) -> dict[str, Any]:
        try:
            oid = int(operation_id)
        except (TypeError, ValueError) as exc:
            raise ReconcileError(f"运行记录 id 非法：{operation_id!r}") from exc
        operation = store.find("reservoir_oper", oid)
        if operation is None:
            raise ReconcileError(f"水库运行记录 {oid} 不存在", 404)
        vouchers = [v for v in self._collection("vouchers") if int(v.get("reservoir_oper_id") or 0) == oid]
        corrections = [c for c in self._collection("corrections") if int(c.get("reservoir_oper_id") or 0) == oid]
        receipts = [
            r for r in self._collection("receipts")
            if int((r.get("operation_basis") or {}).get("operation_id") or 0) == oid
        ]
        timeline = [
            {"at": row.get("记录日期"), "type": "运行记录原值", "text": f"运行记录 #{oid} 库容字段原值：{row.get('库容')}",
             "actor": row.get("记录人")}
            for row in [operation]
        ]
        for v in sorted(vouchers, key=lambda x: (x.get("period", ""), int(x.get("version", 1)))):
            timeline.append({"at": v.get("confirmed_at"), "type": "库容确认凭证",
                             "text": f"{v['voucher_id']} V{v.get('version', 1)} 确认 {format_value(float(v['value']), v.get('unit', '万m³'))}，状态 {v['state_label']}",
                             "actor": v.get("confirmed_by")})
        for c in corrections:
            timeline.append({"at": c.get("submitted_at"), "type": "更正单",
                             "text": f"{c['correction_id']}：{format_value(float(c['from_value']), c.get('unit', '万m³'))}→"
                                     f"{format_value(float(c['to_value']), c.get('unit', '万m³'))}，状态 {c.get('status_label')}",
                             "actor": c.get("submitted_by")})
        for r in receipts:
            timeline.append({"at": r.get("created_at"), "type": "编制回执消费",
                             "text": f"{r['receipt_id']} 实际采用 {r.get('adopted_text')}，消费凭证 "
                                      f"{[v['voucher_id'] for v in r.get('consumed_vouchers', [])]}",
                             "actor": r.get("created_by")})
        return {
            "ok": True,
            "operation_record": operation,
            "operation_original_capacity": operation.get("库容"),
            "vouchers": vouchers,
            "corrections": corrections,
            "receipts": receipts,
            "timeline": timeline,
        }

    # ---- 演示重置 ----

    def reset_demo(self) -> dict[str, Any]:
        fresh = seed_collections_copy()
        with self._write_tx() as db:
            ensure_reconcile_schema(db)
            for name in COLLECTION_NAMES:
                save_collection(db, name, fresh[name])
            db.execute("DELETE FROM reconcile_consumption")
            db.execute("DELETE FROM reconcile_bulletin_receipt")
            for row in RECONCILE_CONSUMPTION_SEED:
                db.execute("INSERT INTO reconcile_consumption VALUES (?, ?, ?, ?, ?)",
                           (row["voucher_id"], row["receipt_id"], row["bulletin_id"],
                            row["case_id"], row["consumed_at"]))
            for row in RECONCILE_BULLETIN_RECEIPT_SEED:
                db.execute("INSERT INTO reconcile_bulletin_receipt VALUES (?, ?)",
                           (row["bulletin_id"], row["receipt_id"]))

        # 把两个通用模块里的场景记录恢复为种子原值（保留其它记录与用户新增数据）。
        self._reset_seed_rows("reservoir_oper", {9, 10, 11})
        self._reset_seed_rows("water_resource", {9, 10})
        return {"ok": True, "message": "库容核对演示场景已重置为 100→102 初始状态"}

    @staticmethod
    def _reset_seed_rows(module: str, seed_ids: set[int]) -> None:
        seed_by_id = {int(row["id"]): row for row in SEED_ROWS[module] if int(row["id"]) in seed_ids}
        with store.edit(module):
            records = store.rows(module)
            for index, row in enumerate(records):
                if int(row.get("id", 0)) in seed_by_id:
                    records[index] = dict(seed_by_id[int(row["id"])])
            existing_ids = {int(r.get("id", 0)) for r in records}
            for seed_id, seed_row in seed_by_id.items():
                if seed_id not in existing_ids:
                    records.append(dict(seed_row))

    @staticmethod
    def _event(events: list[dict[str, Any]], case_id: str, at: str, actor: str,
               action: str, label: str) -> dict[str, Any]:
        return {
            "event_id": f"EVT-RUN-{len(events) + 1:04d}",
            "case_id": case_id,
            "at": at,
            "actor": actor,
            "action": action,
            "label": label,
        }


reconcile_service = CapacityReconcileService()
