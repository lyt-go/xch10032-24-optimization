"""水资源公报领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

「完成编制」动作若该公报已关联库容核对案例，则改由库容核对领域服务在同一事务内
消费库容校核凭证并生成编制回执（保证一次编制只取得一份生效确认）；未关联时走基类通用流转。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.capacity_reconcile import reconcile_service


class WaterResourceService(BaseModuleService):
    MODULE = "water_resource"
    ENTITY = "公报档案"
    OPERATION_TERM = "开始编制"
    ACTION_HOLD = None
    LIST_FIELDS = ["公报年份", "公报范围", "水资源量", "用水量", "水质状况", "编制人", "编制日期", "备注说明"]
    REQUIRED_FIELDS = ["公报年份", "公报范围", "水资源量"]
    STATUS_ORDER = ["编制中", "已编制", "已审核", "已发布", "已存档"]
    ACTION_RULES = {"开始编制": "已编制", "完成编制": "已审核", "审核发布": "已发布", "存档备案": "已存档"}
    NEGATIVE_ACTIONS = []

    def run_action(
        self, entry_id: int, action: str, remark: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        if action == "完成编制" and reconcile_service.find_case_by_bulletin(entry_id) is not None:
            entry, message, receipt = reconcile_service.complete_for_bulletin(entry_id, remark)
            if entry is not None and receipt is not None:
                entry = dict(entry)
                entry["reconcile_receipt"] = receipt
            return entry, message
        return super().run_action(entry_id, action, remark)
