"""Health and system status endpoints."""

from fastapi import APIRouter, Request

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
def health_check(request: Request) -> dict:
    service = request.app.state.room_service
    return {
        "status": "ok",
        "mqtt_connected": service.mqtt.connected,
        "firebase_enabled": service.firebase.enabled,
        "cnn_model_loaded": service.voice_pipeline.lang_id.is_cnn_loaded,
        "stt_backend": service.settings.stt_backend,
    }
