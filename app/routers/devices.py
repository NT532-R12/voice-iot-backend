"""Device status, manual control, automation rules, and command history endpoints."""

from typing import Optional
from fastapi import APIRouter, HTTPException, Query, Request

from app.schemas import AutomationRules, ControlCommandRequest, DeviceStatusPayload

router = APIRouter(prefix="/api", tags=["devices"])


@router.get("/devices/status")
def get_device_status(
    request: Request,
    device_id: Optional[str] = Query(default=None),
) -> dict:
    service = request.app.state.room_service
    dev = device_id or service.settings.default_device_id
    status = service.db.get_device_status(dev)
    if not status:
        return DeviceStatusPayload(device_id=dev, online=False, source="default").model_dump()
    return status


@router.post("/devices/status")
def update_device_status_http(payload: DeviceStatusPayload, request: Request) -> dict:
    """HTTP fallback for edge devices to report current actuator state."""
    service = request.app.state.room_service
    return service.record_status(payload)


@router.post("/devices/control")
def control_device(req: ControlCommandRequest, request: Request) -> dict:
    service = request.app.state.room_service
    try:
        return service.send_command(req)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/rules")
def get_automation_rules(
    request: Request,
    device_id: Optional[str] = Query(default=None),
) -> AutomationRules:
    service = request.app.state.room_service
    dev = device_id or service.settings.default_device_id
    return service.get_rules(dev)


@router.put("/rules")
def update_automation_rules(rules: AutomationRules, request: Request) -> AutomationRules:
    if rules.temp_low_c >= rules.temp_high_c:
        raise HTTPException(status_code=400, detail="temp_low_c must be lower than temp_high_c")
    if rules.light_low_lux >= rules.light_high_lux:
        raise HTTPException(status_code=400, detail="light_low_lux must be lower than light_high_lux")
    service = request.app.state.room_service
    return service.update_rules(rules)


@router.get("/commands/history")
def get_command_history(
    request: Request,
    device_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
) -> dict:
    service = request.app.state.room_service
    dev = device_id or service.settings.default_device_id
    return {
        "device_id": dev,
        "items": service.db.get_command_history(dev, limit=limit),
    }
