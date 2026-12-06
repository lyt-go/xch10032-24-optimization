"""库容核对一致性接口：案例重开、更正与两端确认、编制消费回执、核对任务办理、追溯。

路由统一前缀 ``/api/reconcile``，并在路由汇总中先于通用 ``/api/{module}`` 注册，
避免 ``reconcile`` 被动态模块路由当成 entry_id。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.reconcile_seed import WALKTHROUGH_STEPS
from app.services.capacity_reconcile import ReconcileError, reconcile_service

router = APIRouter(prefix="/api/reconcile", tags=["库容核对一致性"])


class CorrectionPayload(BaseModel):
    to_value: float | str | None = Field(default=None, description="更正后库容（万m³），缺省取复核结果 102")
    reason: str | None = None
    handler: str | None = None
    source: str | None = None


class ConfirmPayload(BaseModel):
    operator: str | None = None
    remark: str | None = None


class CompletePayload(BaseModel):
    remark: str | None = None
    actor: str | None = None


class HandleTaskPayload(BaseModel):
    conclusion: str | None = None
    confirmed_value: float | str | None = None
    handler: str | None = None


def _serve(fn, *args, **kwargs) -> dict[str, Any]:
    """把领域规则错误转成 HTTP 错误；成功直接返回服务层信封。"""
    try:
        return fn(*args, **kwargs)
    except ReconcileError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("")
def reconcile_index() -> dict[str, Any]:
    """能力索引与 100→102 演示剧本，方便编排核对与人工探索。"""
    return {
        "ok": True,
        "domain": "库容核对一致性",
        "endpoints": [
            "GET /api/reconcile/overview",
            "GET /api/reconcile/cases",
            "GET /api/reconcile/cases/{case_id}",
            "POST /api/reconcile/cases/{case_id}/corrections",
            "POST /api/reconcile/cases/{case_id}/complete",
            "POST /api/reconcile/corrections/{correction_id}/confirm-operation",
            "POST /api/reconcile/corrections/{correction_id}/confirm-bulletin",
            "POST /api/reconcile/corrections/{correction_id}/confirm-both",
            "GET /api/reconcile/receipts",
            "GET /api/reconcile/receipts/{receipt_id}",
            "GET /api/reconcile/bulletins/{bulletin_id}/receipt",
            "GET /api/reconcile/check-tasks",
            "POST /api/reconcile/check-tasks/{task_id}/handle",
            "GET /api/reconcile/operation-records/{operation_id}/capacity-trace",
            "POST /api/reconcile/reset-demo",
        ],
        "walkthrough": WALKTHROUGH_STEPS,
    }


@router.get("/overview")
def reconcile_overview() -> dict[str, Any]:
    return reconcile_service.overview()


@router.get("/cases")
def list_cases() -> dict[str, Any]:
    return {"ok": True, "items": reconcile_service.list_cases()}


@router.get("/cases/{case_id}")
def get_case(case_id: str) -> dict[str, Any]:
    return _serve(reconcile_service.get_case, case_id)


@router.post("/cases/{case_id}/corrections")
def submit_correction(case_id: str, payload: CorrectionPayload | None = None) -> dict[str, Any]:
    body = payload.model_dump(exclude_none=True) if payload is not None else {}
    return _serve(reconcile_service.submit_correction, case_id, body)


@router.post("/cases/{case_id}/complete")
def complete_case(case_id: str, payload: CompletePayload | None = None) -> dict[str, Any]:
    body = payload or CompletePayload()
    return _serve(
        reconcile_service.complete_case,
        case_id,
        body.remark,
        body.actor,
    )


@router.post("/corrections/{correction_id}/confirm-operation")
def confirm_operation(correction_id: str, payload: ConfirmPayload | None = None) -> dict[str, Any]:
    body = payload or ConfirmPayload()
    return _serve(
        reconcile_service.confirm_correction,
        correction_id,
        "operation",
        body.model_dump(exclude_none=True),
    )


@router.post("/corrections/{correction_id}/confirm-bulletin")
def confirm_bulletin(correction_id: str, payload: ConfirmPayload | None = None) -> dict[str, Any]:
    body = payload or ConfirmPayload()
    return _serve(
        reconcile_service.confirm_correction,
        correction_id,
        "bulletin",
        body.model_dump(exclude_none=True),
    )


@router.post("/corrections/{correction_id}/confirm-both")
def confirm_both(correction_id: str, payload: ConfirmPayload | None = None) -> dict[str, Any]:
    body = payload or ConfirmPayload()
    return _serve(
        reconcile_service.confirm_correction,
        correction_id,
        "both",
        body.model_dump(exclude_none=True),
    )


@router.get("/receipts")
def list_receipts() -> dict[str, Any]:
    return {"ok": True, "items": reconcile_service.list_receipts()}


@router.get("/receipts/{receipt_id}")
def get_receipt(receipt_id: str) -> dict[str, Any]:
    return _serve(reconcile_service.get_receipt, receipt_id)


@router.get("/bulletins/{bulletin_id}/receipt")
def receipt_by_bulletin(bulletin_id: int) -> dict[str, Any]:
    receipt = reconcile_service.receipt_by_bulletin(bulletin_id)
    if receipt is None:
        raise HTTPException(status_code=404, detail=f"公报 {bulletin_id} 尚无编制回执")
    return {"ok": True, "receipt": receipt}


@router.get("/check-tasks")
def list_check_tasks(status: str | None = None, case_id: str | None = None) -> dict[str, Any]:
    return {"ok": True, "items": reconcile_service.list_check_tasks(status=status, case_id=case_id)}


@router.post("/check-tasks/{task_id}/handle")
def handle_check_task(task_id: str, payload: HandleTaskPayload | None = None) -> dict[str, Any]:
    body = payload.model_dump(exclude_none=True) if payload is not None else {}
    return _serve(reconcile_service.handle_task, task_id, body)


@router.get("/operation-records/{operation_id}/capacity-trace")
def capacity_trace(operation_id: int) -> dict[str, Any]:
    return _serve(reconcile_service.capacity_trace, operation_id)


@router.post("/reset-demo")
def reset_demo() -> dict[str, Any]:
    return reconcile_service.reset_demo()
