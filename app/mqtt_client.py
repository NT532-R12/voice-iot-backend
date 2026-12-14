"""MQTT client wrapper for receiving telemetry/status/ack and publishing commands/rules."""

from __future__ import annotations

import json
import logging
import ssl
from typing import Any, Callable, Optional

import paho.mqtt.client as mqtt

from app.config import Settings

logger = logging.getLogger(__name__)


class BackendMQTTClient:
    """Manages connection to the MQTT broker on behalf of the FastAPI backend."""

    def __init__(
        self,
        settings: Settings,
        on_message_callback: Callable[[str, dict[str, Any]], None],
    ) -> None:
        self.settings = settings
        self.on_message_callback = on_message_callback
        self.connected = False
        self._client: Optional[mqtt.Client] = None

    def start(self) -> None:
        if not self.settings.mqtt_enabled:
            logger.info("MQTT is disabled by configuration.")
            return

        client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"smartroom-backend-{self.settings.default_device_id}",
        )
        if self.settings.mqtt_username:
            client.username_pw_set(self.settings.mqtt_username, self.settings.mqtt_password)
        if self.settings.mqtt_tls:
            client.tls_set(tls_version=ssl.PROTOCOL_TLS)

        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        client.reconnect_delay_set(min_delay=1, max_delay=30)

        try:
            client.connect_async(
                self.settings.mqtt_broker_host,
                self.settings.mqtt_broker_port,
                keepalive=60,
            )
            client.loop_start()
            self._client = client
        except Exception as exc:
            logger.warning("Unable to start MQTT client: %s", exc)

    def stop(self) -> None:
        if self._client is not None:
            self._client.loop_stop()
            self._client.disconnect()
            self._client = None
            self.connected = False

    def publish_command(self, device_id: str, payload: dict[str, Any]) -> bool:
        topic = f"{self.settings.mqtt_topic_prefix}/{device_id}/command"
        return self._publish(topic, payload, qos=1, retain=False)

    def publish_rules(self, device_id: str, payload: dict[str, Any]) -> bool:
        topic = f"{self.settings.mqtt_topic_prefix}/{device_id}/rules"
        return self._publish(topic, payload, qos=1, retain=True)

    def _publish(self, topic: str, payload: dict[str, Any], qos: int = 1, retain: bool = False) -> bool:
        if self._client is None or not self.connected:
            logger.debug("MQTT not connected; skipped publish to %s", topic)
            return False
        info = self._client.publish(topic, json.dumps(payload, ensure_ascii=False), qos=qos, retain=retain)
        return info.rc == mqtt.MQTT_ERR_SUCCESS

    def _on_connect(self, client: mqtt.Client, userdata: Any, flags: Any, reason_code: Any, properties: Any) -> None:
        self.connected = True
        prefix = self.settings.mqtt_topic_prefix
        topics = [
            (f"{prefix}/+/telemetry", 0),
            (f"{prefix}/+/status", 1),
            (f"{prefix}/+/ack", 1),
        ]
        client.subscribe(topics)
        logger.info("Backend connected to MQTT broker %s:%s", self.settings.mqtt_broker_host, self.settings.mqtt_broker_port)

    def _on_disconnect(self, client: mqtt.Client, userdata: Any, disconnect_flags: Any, reason_code: Any, properties: Any) -> None:
        self.connected = False
        logger.warning("Backend disconnected from MQTT broker (rc=%s)", reason_code)

    def _on_message(self, client: mqtt.Client, userdata: Any, msg: mqtt.MQTTMessage) -> None:
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except Exception as exc:
            logger.warning("Invalid JSON payload on topic %s: %s", msg.topic, exc)
            return
        self.on_message_callback(msg.topic, payload)
