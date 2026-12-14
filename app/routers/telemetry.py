"""Telemetry ingestion and history query endpoints."""

from typing import Optional
from fastapi import APIRouter, HTTPException, Query, Request

from app.schemas import TelemetryPayload

router = APIRouter(prefix="/api/telemetry", tags=["telemetry"])


@router.get("/latest")
def get_latest_telemetry(
    request: Request,
    device_id: Optional[str] = Query(default=None),
) -> dict:
    service = request.app.state.room_service
    dev = device_id or service.settings.default_device_id
    latest = service.db.get_latest_telemetry(dev)
    if not latest:
        raise HTTPException(status_code=404, detail=f"No telemetry found for device '{dev}'")
    return latest


@router.get("/history")
def get_telemetry_history(
    request: Request,
    device_id: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=2000),
) -> dict:
    service = request.app.state.room_service
    dev = device_id or service.settings.default_device_id
    return {
        "device_id": dev,
        "items": service.db.get_telemetry_history(dev, limit=limit),
    }


@router.post("")
def ingest_telemetry_http(payload: TelemetryPayload, request: Request) -> dict:
    """HTTP fallback endpoint for pushing sensor telemetry."""
    service = request.app.state.room_service
    saved = service.record_telemetry(payload)
    return {"status": "recorded", "telemetry": saved}
