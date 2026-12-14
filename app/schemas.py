"""Pydantic schemas shared across HTTP, MQTT, Voice AI, and storage."""

from datetime import datetime, timezone
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


DeviceTarget = Literal["fan", "led", "all"]
InferenceMode = Literal["edge", "server"]
IntentType = Literal[
    "turn_on_fan",
    "turn_off_fan",
    "turn_on_led",
    "turn_off_led",
    "query_temperature",
    "query_humidity",
    "query_light",
    "query_environment",
    "query_device_status",
    "unknown",
]


class TelemetryPayload(BaseModel):
    """Environmental sensor telemetry published by the Raspberry Pi."""

    device_id: str = "room-01"
    temperature: float = Field(..., ge=-40.0, le=85.0)
    humidity: float = Field(..., ge=0.0, le=100.0)
    light_lux: Optional[float] = Field(default=None, ge=0.0, le=100000.0)
    timestamp: str = Field(default_factory=utc_now_iso)


class DeviceStatusPayload(BaseModel):
    """Current actuator and operational state of an edge device."""

    device_id: str = "room-01"
    fan: bool = False
    led: bool = False
    auto_mode: bool = True
    inference_mode: InferenceMode = "edge"
    online: bool = True
    source: str = "system"
    timestamp: str = Field(default_factory=utc_now_iso)


class ControlCommandRequest(BaseModel):
    """Manual or API command to control actuators or automation mode."""

    device_id: str = "room-01"
    action: Literal["set_device", "set_auto_mode"] = "set_device"
    target: Optional[DeviceTarget] = None
    value: bool
    source: str = "api"


class CommandEnvelope(BaseModel):
    """Canonical MQTT command payload sent from Backend to Edge."""

    command_id: str
    device_id: str
    action: Literal["set_device", "set_auto_mode", "query_status", "query_sensors"]
    target: Optional[DeviceTarget] = None
    value: Optional[bool] = None
    source: str = "api"
    timestamp: str = Field(default_factory=utc_now_iso)


class CommandAckPayload(BaseModel):
    """Acknowledgement returned by Edge after processing a command."""

    command_id: str
    device_id: str
    status: Literal["applied", "rejected"]
    reason: str = ""
    device_state: Optional[dict[str, Any]] = None
    timestamp: str = Field(default_factory=utc_now_iso)


class AutomationRules(BaseModel):
    """Threshold-based automation rules with hysteresis."""

    device_id: str = "room-01"
    enabled: bool = True
    temp_high_c: float = Field(default=30.0, ge=10.0, le=60.0)
    temp_low_c: float = Field(default=27.0, ge=5.0, le=55.0)
    light_low_lux: float = Field(default=150.0, ge=0.0, le=50000.0)
    light_high_lux: float = Field(default=250.0, ge=0.0, le=50000.0)
    updated_at: str = Field(default_factory=utc_now_iso)


class ParsedIntent(BaseModel):
    """Structured intent extracted from recognized speech text."""

    intent: IntentType = "unknown"
    language: str = "unknown"
    target: Optional[DeviceTarget] = None
    action_value: Optional[bool] = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    valid: bool = False
    reason: str = ""
    normalized_text: str = ""


class VoiceTextRequest(BaseModel):
    """Request payload for direct text intent parsing & execution."""

    text: str = Field(..., min_length=1, max_length=500)
    language: Optional[str] = None
    device_id: str = "room-01"
    execute: bool = True
    source: str = "voice_text"


class VoiceCommandResponse(BaseModel):
    """Response returned by server voice inference or text command."""

    device_id: str
    transcript: str
    detected_language: str
    language_source: str
    language_confidence: float
    parsed_intent: ParsedIntent
    executed: bool = False
    command_id: Optional[str] = None
    response_text: str = ""
    inference_latency_ms: float = 0.0
    cpu_percent: float = 0.0
    memory_mb: float = 0.0
    timestamp: str = Field(default_factory=utc_now_iso)


class BenchmarkRecord(BaseModel):
    """Benchmark sample comparing Edge vs Server inference."""

    device_id: str = "room-01"
    inference_mode: InferenceMode
    language: str
    transcript: str = ""
    intent: str = ""
    success: bool = True
    inference_latency_ms: float = Field(..., ge=0.0)
    e2e_latency_ms: float = Field(..., ge=0.0)
    cpu_percent: float = Field(default=0.0, ge=0.0)
    memory_mb: float = Field(default=0.0, ge=0.0)
    network_bytes: int = Field(default=0, ge=0)
    notes: str = ""
    timestamp: str = Field(default_factory=utc_now_iso)
