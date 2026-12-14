"""Optional Firebase Realtime Database & Firestore bridge for voice audio records only."""

from __future__ import annotations

import base64
import logging
from pathlib import Path
from typing import Any, Optional

from app.config import Settings

logger = logging.getLogger(__name__)

# Stay safely under Firestore's 1 MiB document size limit when embedding WAV bytes.
_MAX_FIRESTORE_WAV_BYTES = 600_000


class FirebaseSync:
    """Pushes recognized voice records and WAV audio payloads to Firebase when enabled.

    User accounts, sessions, and room telemetry stay on the backend SQLite database.
    """

    def __init__(self, settings: Settings) -> None:
        self.enabled = False
        self._rtdb = None
        self._firestore = None

        if not settings.firebase_enabled:
            return

        cred_path = Path(settings.firebase_credentials_path)
        if not cred_path.exists():
            logger.warning("FIREBASE_ENABLED=true but credentials file not found: %s", cred_path)
            return

        try:
            import firebase_admin
            from firebase_admin import credentials, db, firestore

            if not firebase_admin._apps:
                options = {}
                if settings.firebase_database_url:
                    options["databaseURL"] = settings.firebase_database_url
                firebase_admin.initialize_app(credentials.Certificate(str(cred_path)), options)

            if settings.firebase_database_url:
                self._rtdb = db
            self._firestore = firestore.client()
            self.enabled = True
            logger.info("Firebase audio sync initialized successfully.")
        except Exception as exc:  # pragma: no cover - optional integration
            logger.warning("Failed to initialize Firebase sync: %s", exc)

    def push_telemetry(self, device_id: str, payload: dict[str, Any]) -> None:
        """Deprecated no-op: Firebase only stores voice audio records."""
        return

    def push_status(self, device_id: str, payload: dict[str, Any]) -> None:
        """Deprecated no-op: Firebase only stores voice audio records."""
        return

    def push_voice_result(
        self,
        device_id: str,
        payload: dict[str, Any],
        audio_path: Optional[Path] = None,
    ) -> None:
        if not self.enabled:
            return
        try:
            if self._rtdb is not None:
                self._rtdb.reference(f"smartroom/{device_id}/voice/latest").set(payload)
            if self._firestore is not None:
                doc = dict(payload)
                if audio_path is not None and audio_path.exists():
                    raw = audio_path.read_bytes()
                    doc["audio_size_bytes"] = len(raw)
                    doc["audio_format"] = audio_path.suffix.lstrip(".").lower() or "wav"
                    if 0 < len(raw) <= _MAX_FIRESTORE_WAV_BYTES:
                        doc["audio_base64"] = base64.b64encode(raw).decode("ascii")
                self._firestore.collection("voice_audio").document(device_id).collection("recordings").add(doc)
        except Exception as exc:  # pragma: no cover
            logger.warning("Firebase voice audio sync failed: %s", exc)
