"""库容核对一致性场景种子数据。

场景主线（与任务叙述一一对应）：

- 青岚水库 2026-11-20 08:00 时段，运行记录库容先填 100 万m³（reservoir_oper id=9）；
- 青岚河流域 2026 年度公报拟稿（water_resource id=9，状态「编制中」）打开时锁定 100 依据，
  并取得一份生效库容校核凭证 CAPV-QLAN-20261120-V1；
- 运行经办人同时收到复核结果：同一时段确认库容应更正为 102 万m³（inbound_review，尚未提交更正单）；
- 青岚水库下一时段 2026-11-25 08:00 的 101 万m³ 已在核对台账排队（CHK-QLAN-20261125），
  属于「未入本轮值的下一笔核对」；
- 白石溪水库 2025-10-18 时段 95 万m³ 对应一份已签发公报（water_resource id=10），
  凭证已消费、回执 RCPT-2025-BSX-0001 与运行记录原值均快照可查。

运行期产生的更正单、后续核对任务、回执和事件保存在 reconcile_* 表中；
重置演示时用本文件的常量整体恢复。
"""
from __future__ import annotations

import copy
from typing import Any

LIVE_CASE_ID = "RC-QLAN-20261120"
ISSUED_CASE_ID = "RC-BSX-20251018"

LIVE_PERIOD = "2026-11-20 08:00"
LIVE_PERIOD_LABEL = "2026年11月20日08时"
NEXT_PERIOD = "2026-11-25 08:00"
NEXT_PERIOD_LABEL = "2026年11月25日08时"
ISSUED_PERIOD = "2025-10-18 08:00"
ISSUED_PERIOD_LABEL = "2025年10月18日08时"

LIVE_VOUCHER_ID = "CAPV-QLAN-20261120-V1"
ISSUED_VOUCHER_ID = "CAPV-BSX-20251018-V1"
NEXT_TASK_ID = "CHK-QLAN-20261125"
ISSUED_RECEIPT_ID = "RCPT-2025-BSX-0001"

UNIT = "万m³"

ISSUED_LOCKED_ADOPTION: dict[str, Any] = {
    "line_id": "ADOPT-BSX-20251018",
    "value": 95.0,
    "value_text": "95万m³",
    "voucher_id": ISSUED_VOUCHER_ID,
    "operation_id": 10,
    "operation_original_value": 95.0,
    "operation_original_text": "95万m³",
    "locked_at": "2026-03-08 10:00",
    "locked_by": "白编辑",
    "basis": "2025年度白石溪河流域公报编制时采纳白石溪水库运行记录原值95万m³，"
             "凭证 CAPV-BSX-20251018-V1 已在完成编制时被回执消费",
}

RECONCILE_COLLECTIONS: dict[str, list[dict[str, Any]]] = {
    # ===== 核对案例：一个案例 = 一个水库 + 一个时段 + 一份公报拟稿的采纳关系 =====
    "cases": [
        {
            "case_id": LIVE_CASE_ID,
            "title": "青岚水库2026-11-20时段库容采纳核对（100→102更正场景）",
            "reservoir_name": "青岚水库",
            "reservoir_oper_id": 9,
            "operation_handler": "林调度",
            "period": LIVE_PERIOD,
            "period_label": LIVE_PERIOD_LABEL,
            "unit": UNIT,
            "bulletin_id": 9,
            "bulletin_year": "2026",
            "bulletin_scope": "青岚河流域",
            "bulletin_editor": "苏编辑",
            "state": "drafting",
            "state_label": "拟稿编制中·已锁定100依据",
            "locked_adoption": {
                "line_id": "ADOPT-QLAN-20261120",
                "value": 100.0,
                "value_text": "100万m³",
                "voucher_id": LIVE_VOUCHER_ID,
                "operation_id": 9,
                "operation_original_value": 100.0,
                "operation_original_text": "100万m³",
                "locked_at": "2026-12-05 16:20",
                "locked_by": "苏编辑",
                "basis": "编制者重新打开拟稿时，按水库运行记录原值100万m³锁定本轮采纳依据，"
                         "并关联运行侧已生效的库容确认凭证 CAPV-QLAN-20261120-V1",
            },
            "inbound_review": {
                "review_id": "REV-QLAN-20261120-01",
                "from_value": 100.0,
                "to_value": 102.0,
                "unit": UNIT,
                "received_at": "2026-12-06 09:05",
                "received_by": "林调度",
                "result": "库容曲线复核结果：同一时段确认库容应由100万m³更正为102万m³",
                "submitted": False,
            },
            "receipt_id": None,
            "issued": False,
            "created_at": "2026-12-05 16:10",
            "updated_at": "2026-12-06 09:05",
        },
        {
            "case_id": ISSUED_CASE_ID,
            "title": "白石溪水库2025-10-18时段库容采纳追溯（已签发公报）",
            "reservoir_name": "白石溪水库",
            "reservoir_oper_id": 10,
            "operation_handler": "白调度",
            "period": ISSUED_PERIOD,
            "period_label": ISSUED_PERIOD_LABEL,
            "unit": UNIT,
            "bulletin_id": 10,
            "bulletin_year": "2025",
            "bulletin_scope": "白石溪河流域",
            "bulletin_editor": "白编辑",
            "state": "issued",
            "state_label": "公报已签发·采纳值与原值可追溯",
            "locked_adoption": ISSUED_LOCKED_ADOPTION,
            "inbound_review": None,
            "receipt_id": ISSUED_RECEIPT_ID,
            "issued": True,
            "created_at": "2026-03-06 09:00",
            "updated_at": "2026-03-18 16:00",
        },
    ],

    # ===== 库容校核凭证（运行确认）：一个时段可有多个版本，同一轮编制只消费一份生效凭证 =====
    "vouchers": [
        {
            "voucher_id": LIVE_VOUCHER_ID,
            "case_id": LIVE_CASE_ID,
            "reservoir_oper_id": 9,
            "reservoir_name": "青岚水库",
            "period": LIVE_PERIOD,
            "period_label": LIVE_PERIOD_LABEL,
            "version": 1,
            "value": 100.0,
            "unit": UNIT,
            "voucher_type": "库容校核凭证",
            "confirmation_label": "运行确认",
            "confirmed_by": "林调度",
            "confirmed_at": "2026-12-05 17:02",
            "source_operation_id": 9,
            "source_operation_original_value": 100.0,
            "source_operation_original_text": "100万m³",
            "state": "effective",
            "state_label": "生效·未消费",
            "consumed_by_receipt": None,
            "consumed_at": None,
            "source_task_id": None,
            "correction_id": None,
            "note": "同一时段库容先填100万m³，运行经办人核对运行记录后出具本生效凭证",
        },
        {
            "voucher_id": ISSUED_VOUCHER_ID,
            "case_id": ISSUED_CASE_ID,
            "reservoir_oper_id": 10,
            "reservoir_name": "白石溪水库",
            "period": ISSUED_PERIOD,
            "period_label": ISSUED_PERIOD_LABEL,
            "version": 1,
            "value": 95.0,
            "unit": UNIT,
            "voucher_type": "库容校核凭证",
            "confirmation_label": "运行确认",
            "confirmed_by": "白调度",
            "confirmed_at": "2026-03-07 11:00",
            "source_operation_id": 10,
            "source_operation_original_value": 95.0,
            "source_operation_original_text": "95万m³",
            "state": "consumed",
            "state_label": f"已消费·{ISSUED_RECEIPT_ID}",
            "consumed_by_receipt": ISSUED_RECEIPT_ID,
            "consumed_at": "2026-03-12 10:00",
            "source_task_id": None,
            "correction_id": None,
            "note": "随2025年度公报完成编制被唯一一份回执消费，签发后仍可查回",
        },
    ],

    # ===== 更正单：运行侧提交 102 更正后产生，需办两端确认，并派生可办理的后续核对任务 =====
    "corrections": [],

    # ===== 核对任务台账：含定期时段校核与更正派生的后续核对 =====
    "check_tasks": [
        {
            "task_id": NEXT_TASK_ID,
            "kind": "period_verification",
            "kind_label": "时段校核",
            "title": "青岚水库2026-11-25 08时时段库容校核",
            "case_id": LIVE_CASE_ID,
            "correction_id": None,
            "reservoir_oper_id": 11,
            "reservoir_name": "青岚水库",
            "period": NEXT_PERIOD,
            "period_label": NEXT_PERIOD_LABEL,
            "value": 101.0,
            "from_value": None,
            "unit": UNIT,
            "status": "pending",
            "status_label": "待办理",
            "assignee": "林调度",
            "created_at": "2026-11-25 09:00",
            "source": "时段校核计划",
            "handle_result": None,
            "action_label": "办理核对",
            "note": "下一时段运行记录库容101万m³，尚未取得生效确认；属于未入本轮（11-20时段）值的下一笔核对",
        },
    ],

    # ===== 编制回执：完成编制时消费凭证后生成，记录实际采用值/时段/仍须补核范围 =====
    "receipts": [
        {
            "receipt_id": ISSUED_RECEIPT_ID,
            "kind": "公报编制完成回执",
            "case_id": ISSUED_CASE_ID,
            "bulletin_id": 10,
            "bulletin_year": "2025",
            "bulletin_scope": "白石溪河流域",
            "reservoir_name": "白石溪水库",
            "period": ISSUED_PERIOD,
            "period_label": ISSUED_PERIOD_LABEL,
            "adopted_value": 95.0,
            "unit": UNIT,
            "adopted_text": "95万m³",
            "consumed_voucher_count": 1,
            "consumed_vouchers": [
                {
                    "voucher_id": ISSUED_VOUCHER_ID,
                    "version": 1,
                    "value": 95.0,
                    "value_text": "95万m³",
                    "confirmed_by": "白调度",
                    "confirmed_at": "2026-03-07 11:00",
                }
            ],
            "operation_basis": {
                "operation_id": 10,
                "reservoir_name": "白石溪水库",
                "record_date": "2025-10-18",
                "recorder": "白调度",
                "original_value": 95.0,
                "original_text": "95万m³",
                "current_record_库容": "95万m³",
            },
            "locked_basis": ISSUED_LOCKED_ADOPTION,
            "remaining_scope": [],
            "remark": "2025年度白石溪河流域公报完成编制，消费1份生效库容确认凭证",
            "issued": True,
            "created_at": "2026-03-12 10:00",
            "created_by": "白编辑",
            "message": f"回执 {ISSUED_RECEIPT_ID}：实际采用 95万m³（{ISSUED_PERIOD_LABEL}），"
                       f"消费凭证 {ISSUED_VOUCHER_ID}；无仍须补核范围",
        },
    ],

    # ===== 审计事件：打开拟稿、锁定依据、凭证确认、复核到达、提交/确认/消费/办理全程留痕 =====
    "events": [
        {"event_id": "EVT-BSX-001", "case_id": ISSUED_CASE_ID, "at": "2026-03-06 09:00",
         "actor": "白编辑", "action": "start_compile", "label": "打开白石溪河流域2025年度公报拟稿，开始编制"},
        {"event_id": "EVT-BSX-002", "case_id": ISSUED_CASE_ID, "at": "2026-03-08 10:00",
         "actor": "白编辑", "action": "lock_adoption", "label": "拟稿锁定白石溪水库2025-10-18时段库容95万m³依据"},
        {"event_id": "EVT-BSX-003", "case_id": ISSUED_CASE_ID, "at": "2026-03-07 11:00",
         "actor": "白调度", "action": "voucher_confirmed", "label": f"运行侧出具生效凭证 {ISSUED_VOUCHER_ID}（95万m³）"},
        {"event_id": "EVT-BSX-004", "case_id": ISSUED_CASE_ID, "at": "2026-03-12 10:00",
         "actor": "白编辑", "action": "complete", "label": f"完成编制，消费唯一凭证 {ISSUED_VOUCHER_ID}，生成回执 {ISSUED_RECEIPT_ID}"},
        {"event_id": "EVT-BSX-005", "case_id": ISSUED_CASE_ID, "at": "2026-03-18 16:00",
         "actor": "白编辑", "action": "issue", "label": "公报审核发布（已签发），采纳库容与运行记录原值归档可查"},
        {"event_id": "EVT-QLAN-001", "case_id": LIVE_CASE_ID, "at": "2026-12-05 16:10",
         "actor": "苏编辑", "action": "start_compile", "label": "青岚河流域2026年度公报开始编制，重新打开青岚水库11-20时段取100的拟稿"},
        {"event_id": "EVT-QLAN-002", "case_id": LIVE_CASE_ID, "at": "2026-12-05 16:20",
         "actor": "苏编辑", "action": "lock_adoption", "label": "拟稿锁定库容100万m³依据（所据运行记录原值100万m³）"},
        {"event_id": "EVT-QLAN-003", "case_id": LIVE_CASE_ID, "at": "2026-12-05 17:02",
         "actor": "林调度", "action": "voucher_confirmed", "label": f"运行经办人出具生效库容校核凭证 {LIVE_VOUCHER_ID}（100万m³）"},
        {"event_id": "EVT-QLAN-004", "case_id": LIVE_CASE_ID, "at": "2026-11-25 09:00",
         "actor": "林调度", "action": "task_created", "label": f"下一时段核对 {NEXT_TASK_ID} 入台账（101万m³，待办理）"},
        {"event_id": "EVT-QLAN-005", "case_id": LIVE_CASE_ID, "at": "2026-12-06 09:05",
         "actor": "林调度", "action": "review_result", "label": "运行经办人收到复核结果 REV-QLAN-20261120-01：同一时段确认库容更正为102万m³，待在打开拟稿时提交更正"},
    ],
}

# 硬约束守卫表种子：已签发案例的凭证消费与公报-回执一一对应。
RECONCILE_CONSUMPTION_SEED: list[dict[str, Any]] = [
    {
        "voucher_id": ISSUED_VOUCHER_ID,
        "receipt_id": ISSUED_RECEIPT_ID,
        "bulletin_id": 10,
        "case_id": ISSUED_CASE_ID,
        "consumed_at": "2026-03-12 10:00",
    }
]

RECONCILE_BULLETIN_RECEIPT_SEED: list[dict[str, Any]] = [
    {"bulletin_id": 10, "receipt_id": ISSUED_RECEIPT_ID}
]

# 演示引导步骤（供接口索引与前端引导条使用）。
WALKTHROUGH_STEPS: list[dict[str, str]] = [
    {
        "key": "reopen",
        "title": "重新打开取100的拟稿",
        "detail": "案例 RC-QLAN-20261120 区分已采用的100万m³（凭证 CAPV-QLAN-20261120-V1，运行确认人林调度）与仍在校核的102/下一时段101。",
    },
    {
        "key": "submit_correction",
        "title": "运行侧提交102更正",
        "detail": "由运行记录经办人提交 100→102 更正单，同时派生可办理的后续核对任务。",
    },
    {
        "key": "confirm_both",
        "title": "同时办两端确认",
        "detail": "运行端确认更正成立，公报端确认本轮保留100依据、102转后续核对；一次事务完成两端确认。",
    },
    {
        "key": "complete",
        "title": "完成编制并消费凭证",
        "detail": "完成编制时仅消费拟稿锁定的一份生效凭证（100），回执标出实际采用值、时段与仍须补核范围。",
    },
    {
        "key": "requery",
        "title": "重查回执与核对台账",
        "detail": "重查回执确认仅一份库容实际采用；旧稿100依据与102后续核对、下一时段核对均可查、可办理。",
    },
]


def seed_collections_copy() -> dict[str, list[dict[str, Any]]]:
    """返回种子集合的深拷贝，供重置演示使用。"""
    return copy.deepcopy(RECONCILE_COLLECTIONS)
