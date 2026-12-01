"""补测单与发掘日志专用接口。

通用资源路由只覆盖登记/查询/简单状态动作，补测业务涉及班组权限、
交接凭据和跨模块核销，单独放在本路由；所有业务判断仍在领域服务内，
路由层只做参数解析与结果包装。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.schemas import ActionResult, PageResult
from app.services import service_for

router = APIRouter(prefix="/api/resurvey", tags=["补测业务"])


class GeneratePayload(BaseModel):
    trench: str
    point_id: str
    actor: str = ""
    remark: str | None = None


class CrewPayload(BaseModel):
    crew: str
    actor: str = ""
    note: str | None = None
    reason: str | None = None


class HandoverPayload(BaseModel):
    from_crew: str
    to_crew: str
    actor: str = ""
    note: str | None = None


class SubmitPayload(BaseModel):
    crew: str
    actor: str = ""
    readings: str
    survey_values: dict[str, Any] = Field(default_factory=dict)


class JournalRevisionPayload(BaseModel):
    actor: str = ""
    values: dict[str, Any] = Field(default_factory=dict)


def _result(entry: dict[str, Any] | None, message: str) -> ActionResult:
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.get("/unmeasured-points")
def unmeasured_points() -> dict[str, Any]:
    """看板：还有哪些未测点可以继续办（含缺测原因与来源日志版本）。"""
    service = service_for("daily_journal")
    return {"items": service.unmeasured_points(), "total": len(service.unmeasured_points())}


@router.get("/orders", response_model=PageResult[dict])
def list_orders(trench: str | None = None, status: str | None = None,
                page: int = 1, size: int = 20) -> PageResult[dict]:
    service = service_for("resurvey_order")
    items, total = service.list_orders(trench=trench, status=status, page=page, size=size)
    return PageResult(items=items, total=total, page=page, size=size)


@router.get("/orders/{order_id}", response_model=dict)
def get_order(order_id: int) -> dict[str, Any]:
    service = service_for("resurvey_order")
    order = service.get_order(order_id)
    if order is None:
        return {"ok": False, "message": f"补测单 {order_id} 不存在"}
    return order


@router.post("/orders/generate", response_model=ActionResult)
def generate_order(payload: GeneratePayload) -> ActionResult:
    service = service_for("resurvey_order")
    order, message = service.generate_order(
        payload.trench.strip(), payload.point_id.strip(),
        actor=payload.actor, remark=payload.remark or "")
    return _result(order, message)


@router.post("/orders/{order_id}/claim", response_model=ActionResult)
def claim_order(order_id: int, payload: CrewPayload) -> ActionResult:
    service = service_for("resurvey_order")
    order, message = service.claim_order(order_id, crew=payload.crew, actor=payload.actor)
    return _result(order, message)


@router.post("/orders/{order_id}/handover", response_model=ActionResult)
def register_handover(order_id: int, payload: HandoverPayload) -> ActionResult:
    service = service_for("resurvey_order")
    order, message = service.register_handover(
        order_id, from_crew=payload.from_crew, to_crew=payload.to_crew,
        actor=payload.actor, note=payload.note or "")
    return _result(order, message)


@router.post("/orders/{order_id}/start", response_model=ActionResult)
def request_start(order_id: int, payload: CrewPayload) -> ActionResult:
    service = service_for("resurvey_order")
    order, message = service.request_start(order_id, crew=payload.crew, actor=payload.actor)
    return _result(order, message)


@router.post("/orders/{order_id}/submit", response_model=ActionResult)
def submit_result(order_id: int, payload: SubmitPayload) -> ActionResult:
    service = service_for("resurvey_order")
    order, message = service.submit_result(
        order_id, crew=payload.crew, actor=payload.actor,
        readings=payload.readings, survey_values=payload.survey_values)
    return _result(order, message)


@router.post("/orders/{order_id}/void", response_model=ActionResult)
def void_order(order_id: int, payload: CrewPayload) -> ActionResult:
    service = service_for("resurvey_order")
    order, message = service.void_order(
        order_id, actor=payload.actor, reason=payload.reason or "未说明")
    return _result(order, message)


@router.post("/journals/{journal_id}/revision", response_model=ActionResult)
def revise_journal(journal_id: int, payload: JournalRevisionPayload) -> ActionResult:
    """修订日志并保留上一版快照（缺测原因可追查）。"""
    service = service_for("daily_journal")
    entry, message = service.revise_entry(journal_id, payload.values, actor=payload.actor)
    return _result(entry, message)
