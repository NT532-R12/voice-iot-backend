"""Application settings loaded from environment variables."""

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for the Smart Room IoT Backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Smart Room Voice IoT Backend"
    app_env: str = "development"
    host: str = "0.0.0.0"
    port: int = 8000
    cors_origins: str = "http://localhost:5173,http://localhost:3000,*"

    default_device_id: str = "room-01"

    # MQTT settings
    mqtt_enabled: bool = True
    mqtt_broker_host: str = "localhost"
    mqtt_broker_port: int = 1883
    mqtt_username: str = ""
    mqtt_password: str = ""
    mqtt_topic_prefix: str = "smartroom"
    mqtt_tls: bool = False

    # Database storage (set DATABASE_URL for PostgreSQL; otherwise falls back to SQLite)
    database_path: str = "./data/smartroom.db"
    database_url: str = ""

    # Optional Firebase sync
    firebase_enabled: bool = False
    firebase_credentials_path: str = "./serviceAccountKey.json"
    firebase_database_url: str = ""

    # Voice AI settings (Server Inference)
    stt_backend: str = "faster_whisper"  # faster_whisper | mock
    whisper_model_size: str = "small"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    cnn_model_path: str = "./models/language_cnn_model.pt"
    confidence_threshold: float = 0.55

    # Optional Gemini API helper
    gemini_enabled: bool = False
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    # Default automation rules
    default_temp_high_c: float = 30.0
    default_temp_low_c: float = 27.0
    default_light_low_lux: float = 150.0
    default_light_high_lux: float = 250.0

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
