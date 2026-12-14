"""Core room service managing telemetry, device state, automation rules, and voice actions."""

from __future__ import annotations

import asyncio
import logging
import uuid
from pathlib import Path
from typing import Any, Optional

from fastapi import WebSocket

from app.config import Settings
from app.database import Database
from app.firebase_sync import FirebaseSync
from app.mqtt_client import BackendMQTTClient
from app.schemas import (
    AutomationRules,
    BenchmarkRecord,
    CommandAckPayload,
    CommandEnvelope,
    ControlCommandRequest,
    DeviceStatusPayload,
    ParsedIntent,
    TelemetryPayload,
    VoiceCommandResponse,
    utc_now_iso,
)
from app.voice.pipeline import VoicePipeline

logger = logging.getLogger(__name__)


class WebSocketHub:
    """Tracks connected WebSocket clients and broadcasts JSON events."""

    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    async def broadcast(self, event_type: str, data: dict[str, Any]) -> None:
        dead: list[WebSocket] = []
        message = {"event": event_type, "data": data}
        for ws in list(self._clients):
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)

    def broadcast_threadsafe(self, event_type: str, data: dict[str, Any]) -> None:
        if self._loop is None or not self._clients:
            return
        asyncio.run_coroutine_threadsafe(self.broadcast(event_type, data), self._loop)


class RoomService:
    """Coordinates all Smart Room Backend operations."""

    def __init__(self, settings: Settings, db: Optional[Database] = None) -> None:
        self.settings = settings
        self.db = db or Database(settings.database_path, database_url=settings.database_url)
        self.firebase = FirebaseSync(settings)
        self.ws_hub = WebSocketHub()
        self.voice_pipeline = VoicePipeline(settings)
        self.mqtt = BackendMQTTClient(settings, self.handle_mqtt_message)

    def start(self, loop: asyncio.AbstractEventLoop) -> None:
        self.ws_hub.set_loop(loop)
        self.mqtt.start()

    def stop(self) -> None:
        self.mqtt.stop()

    def default_rules(self, device_id: str) -> AutomationRules:
        return AutomationRules(
            device_id=device_id,
            enabled=True,
            temp_high_c=self.settings.default_temp_high_c,
            temp_low_c=self.settings.default_temp_low_c,
            light_low_lux=self.settings.default_light_low_lux,
            light_high_lux=self.settings.default_light_high_lux,
        )

    # --- MQTT Ingestion ---
    def handle_mqtt_message(self, topic: str, payload: dict[str, Any]) -> None:
        parts = topic.split("/")
        if len(parts) < 3:
            return
        device_id = parts[1]
        kind = parts[2]
        payload.setdefault("device_id", device_id)

        try:
            if kind == "telemetry":
                telemetry = TelemetryPayload(**payload)
                self.record_telemetry(telemetry)
            elif kind == "status":
                status = DeviceStatusPayload(**payload)
                self.record_status(status)
            elif kind == "ack":
                ack = CommandAckPayload(**payload)
                self.record_ack(ack)
        except Exception as exc:
            logger.warning("Failed processing MQTT message on %s: %s", topic, exc)

    def record_telemetry(self, telemetry: TelemetryPayload) -> dict[str, Any]:
        self.db.insert_telemetry(telemetry)
        data = telemetry.model_dump()
        self.ws_hub.broadcast_threadsafe("telemetry", data)
        return data

    def record_status(self, status: DeviceStatusPayload) -> dict[str, Any]:
        self.db.upsert_device_status(status)
        data = status.model_dump()
        self.ws_hub.broadcast_threadsafe("status", data)
        return data

    def record_ack(self, ack: CommandAckPayload) -> dict[str, Any]:
        self.db.update_command_status(ack.command_id, ack.status, ack.reason)
        if ack.device_state:
            state = dict(ack.device_state)
            state.setdefault("device_id", ack.device_id)
            self.record_status(DeviceStatusPayload(**state))
        data = ack.model_dump()
        self.ws_hub.broadcast_threadsafe("command_ack", data)
        return data

    # --- Commands & Rules ---
    def send_command(self, req: ControlCommandRequest) -> dict[str, Any]:
        if req.action == "set_device" and req.target is None:
            raise ValueError("target is required when action is 'set_device'")

        command_id = str(uuid.uuid4())
        envelope = CommandEnvelope(
            command_id=command_id,
            device_id=req.device_id,
            action=req.action,
            target=req.target,
            value=req.value,
            source=req.source,
        )

        published = self.mqtt.publish_command(req.device_id, envelope.model_dump())
        initial_status = "sent_mqtt" if published else "queued_offline"
        self.db.insert_command_log(
            command_id=command_id,
            device_id=req.device_id,
            action=req.action,
            target=req.target,
            value=req.value,
            source=req.source,
            status=initial_status,
        )
        return {
            "command_id": command_id,
            "published_via_mqtt": published,
            "status": initial_status,
            "command": envelope.model_dump(),
        }

    def get_rules(self, device_id: str) -> AutomationRules:
        return self.db.get_rules(device_id, self.default_rules(device_id))

    def update_rules(self, rules: AutomationRules) -> AutomationRules:
        rules.updated_at = utc_now_iso()
        self.db.upsert_rules(rules)
        self.mqtt.publish_rules(rules.device_id, rules.model_dump())
        self.ws_hub.broadcast_threadsafe("rules", rules.model_dump())
        return rules

    # --- Voice Execution & Queries ---
    def execute_parsed_intent(
        self,
        device_id: str,
        parsed: ParsedIntent,
        source: str,
    ) -> tuple[bool, Optional[str], str]:
        if not parsed.valid:
            return False, None, _format_unknown_reply(parsed.language)

        if parsed.intent in {"turn_on_fan", "turn_off_fan", "turn_on_led", "turn_off_led"}:
            res = self.send_command(
                ControlCommandRequest(
                    device_id=device_id,
                    action="set_device",
                    target=parsed.target,
                    value=bool(parsed.action_value),
                    source=source,
                )
            )
            reply = _format_action_reply(parsed.language, parsed.intent)
            return True, res["command_id"], reply

        reply = self._build_query_reply(device_id, parsed.intent, parsed.language)
        return True, None, reply

    def _build_query_reply(self, device_id: str, intent: str, lang: str) -> str:
        latest = self.db.get_latest_telemetry(device_id)
        status = self.db.get_device_status(device_id)

        if intent == "query_device_status":
            if not status:
                return _localize(lang, "Chưa có trạng thái thiết bị.", "No device status yet.", "デバイスの状態はまだありません。")
            fan_s = ("BẬT", "ON", "オン")[_lang_idx(lang)] if status["fan"] else ("TẮT", "OFF", "オフ")[_lang_idx(lang)]
            led_s = ("BẬT", "ON", "オン")[_lang_idx(lang)] if status["led"] else ("TẮT", "OFF", "オフ")[_lang_idx(lang)]
            return _localize(
                lang,
                f"Quạt đang {fan_s}, đèn đang {led_s}.",
                f"Fan is {fan_s}, light is {led_s}.",
                f"扇風機は{fan_s}、電気は{led_s}です。",
            )

        if not latest:
            return _localize(lang, "Chưa có dữ liệu cảm biến.", "No sensor data available yet.", "センサーデータはまだありません。")

        temp = latest["temperature"]
        hum = latest["humidity"]
        lux = latest.get("light_lux")
        if intent == "query_temperature":
            return _localize(lang, f"Nhiệt độ hiện tại là {temp:.1f}°C.", f"Current temperature is {temp:.1f}°C.", f"現在の温度は{temp:.1f}°Cです。")
        if intent == "query_humidity":
            return _localize(lang, f"Độ ẩm hiện tại là {hum:.1f}%.", f"Current humidity is {hum:.1f}%.", f"現在の湿度は{hum:.1f}%です。")
        if intent == "query_light":
            if lux is None:
                return _localize(lang, "Chưa có dữ liệu cảm biến ánh sáng.", "No light sensor data.", "照度データがありません。")
            return _localize(lang, f"Cường độ ánh sáng là {lux:.0f} lux.", f"Light level is {lux:.0f} lux.", f"明るさは{lux:.0f}ルクスです。")

        lux_str = f", ánh sáng {lux:.0f} lux" if lux is not None else ""
        lux_en = f", light {lux:.0f} lux" if lux is not None else ""
        lux_ja = f"、明るさ{lux:.0f}ルクス" if lux is not None else ""
        return _localize(
            lang,
            f"Nhiệt độ {temp:.1f}°C, độ ẩm {hum:.1f}%{lux_str}.",
            f"Temperature {temp:.1f}°C, humidity {hum:.1f}%{lux_en}.",
            f"温度{temp:.1f}°C、湿度{hum:.1f}%{lux_ja}です。",
        )

    def handle_voice_text(
        self,
        device_id: str,
        text: str,
        language: Optional[str],
        execute: bool,
        source: str,
    ) -> VoiceCommandResponse:
        parsed = self.voice_pipeline.process_text(text, language_hint=language)
        executed, cmd_id, reply = (
            self.execute_parsed_intent(device_id, parsed, source=source)
            if execute
            else (False, None, "")
        )
        resp = VoiceCommandResponse(
            device_id=device_id,
            transcript=text,
            detected_language=parsed.language,
            language_source="text_input",
            language_confidence=parsed.confidence,
            parsed_intent=parsed,
            executed=executed,
            command_id=cmd_id,
            response_text=reply,
        )
        self._log_voice_response(resp, inference_mode="server")
        return resp

    def handle_voice_audio(
        self,
        device_id: str,
        audio_path,
        language_hint: Optional[str],
        execute: bool,
        source: str,
        whisper_model: Optional[str] = None,
    ) -> VoiceCommandResponse:
        ai_res = self.voice_pipeline.process_audio_file(
            audio_path,
            language_hint=language_hint,
            whisper_model=whisper_model,
        )
        parsed: ParsedIntent = ai_res["parsed_intent"]
        executed, cmd_id, reply = (
            self.execute_parsed_intent(device_id, parsed, source=source)
            if execute
            else (False, None, "")
        )
        resp = VoiceCommandResponse(
            device_id=device_id,
            transcript=ai_res["transcript"],
            detected_language=ai_res["detected_language"],
            language_source=ai_res["language_source"],
            language_confidence=ai_res["language_confidence"],
            parsed_intent=parsed,
            executed=executed,
            command_id=cmd_id,
            response_text=reply,
            inference_latency_ms=ai_res["inference_latency_ms"],
            cpu_percent=ai_res["cpu_percent"],
            memory_mb=ai_res["memory_mb"],
        )
        self._log_voice_response(resp, inference_mode="server", audio_path=audio_path)
        return resp

    def _log_voice_response(
        self,
        resp: VoiceCommandResponse,
        inference_mode: str,
        audio_path: Optional[Path] = None,
    ) -> None:
        self.db.insert_voice_log(
            device_id=resp.device_id,
            transcript=resp.transcript,
            language=resp.detected_language,
            intent=resp.parsed_intent.intent,
            confidence=resp.parsed_intent.confidence,
            executed=resp.executed,
            inference_mode=inference_mode,
            inference_latency_ms=resp.inference_latency_ms,
            response_text=resp.response_text,
            raw_payload=resp.model_dump(),
            timestamp=resp.timestamp,
        )
        self.firebase.push_voice_result(resp.device_id, resp.model_dump(), audio_path=audio_path)
        self.ws_hub.broadcast_threadsafe("voice", resp.model_dump())

    def record_benchmark(self, record: BenchmarkRecord) -> int:
        return self.db.insert_benchmark(record)


def _lang_idx(lang: str) -> int:
    return {"vi": 0, "en": 1, "ja": 2}.get(lang, 1)


def _localize(lang: str, vi: str, en: str, ja: str) -> str:
    return (vi, en, ja)[_lang_idx(lang)]


def _format_unknown_reply(lang: str) -> str:
    return _localize(
        lang,
        "Không nhận diện được lệnh hợp lệ cho phòng thông minh.",
        "Could not recognize a valid smart-room command.",
        "有効なスマートルームコマンドを認識できませんでした。",
    )


def _format_action_reply(lang: str, intent: str) -> str:
    replies = {
        "turn_on_fan": ("Đã gửi lệnh bật quạt.", "Turned on the fan.", "扇風機をつけました。"),
        "turn_off_fan": ("Đã gửi lệnh tắt quạt.", "Turned off the fan.", "扇風機を消しました。"),
        "turn_on_led": ("Đã gửi lệnh bật đèn.", "Turned on the light.", "電気をつけました。"),
        "turn_off_led": ("Đã gửi lệnh tắt đèn.", "Turned off the light.", "電気を消しました。"),
    }
    vi, en, ja = replies.get(intent, ("Đã thực hiện lệnh.", "Command sent.", "コマンドを送信しました。"))
    return _localize(lang, vi, en, ja)
