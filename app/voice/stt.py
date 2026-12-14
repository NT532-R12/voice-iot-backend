"""Speech-to-Text wrapper supporting Faster-Whisper and a deterministic mock mode."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from app.config import Settings

logger = logging.getLogger(__name__)

ALLOWED_WHISPER_MODELS = ("tiny", "base", "small")


@dataclass
class TranscriptionResult:
    text: str
    language: str
    language_probability: float


class SpeechToTextEngine:
    """Lazy-loading Faster-Whisper wrapper with per-model caching and mock mode."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._models: dict[str, object] = {}
        self._model_lock = threading.Lock()

    def _resolve_model_size(self, model_size: Optional[str] = None) -> str:
        size = (model_size or self.settings.whisper_model_size).strip().lower()
        if size not in ALLOWED_WHISPER_MODELS:
            allowed = ", ".join(ALLOWED_WHISPER_MODELS)
            raise ValueError(f"Unsupported whisper_model '{size}'. Allowed: {allowed}")
        return size

    def _ensure_model(self, model_size: Optional[str] = None):
        size = self._resolve_model_size(model_size)
        if size in self._models:
            return self._models[size]
        with self._model_lock:
            if size in self._models:
                return self._models[size]
            from faster_whisper import WhisperModel

            logger.info(
                "Loading Faster-Whisper model=%s device=%s compute=%s",
                size,
                self.settings.whisper_device,
                self.settings.whisper_compute_type,
            )
            self._models[size] = WhisperModel(
                size,
                device=self.settings.whisper_device,
                compute_type=self.settings.whisper_compute_type,
            )
        return self._models[size]

    def transcribe(
        self,
        wav_path: Path,
        language_hint: Optional[str] = None,
        model_size: Optional[str] = None,
    ) -> TranscriptionResult:
        self._resolve_model_size(model_size)
        if self.settings.stt_backend == "mock":
            return TranscriptionResult(
                text="bật quạt",
                language=language_hint or "vi",
                language_probability=0.95,
            )

        model = self._ensure_model(model_size)
        segments, info = model.transcribe(
            str(wav_path),
            language=language_hint if language_hint in {"vi", "en", "ja"} else None,
            beam_size=1,
            vad_filter=True,
        )
        text = " ".join(seg.text.strip() for seg in segments).strip()
        detected_lang = getattr(info, "language", None) or language_hint or "unknown"
        prob = float(getattr(info, "language_probability", 0.0) or 0.0)
        return TranscriptionResult(text=text, language=detected_lang, language_probability=prob)
