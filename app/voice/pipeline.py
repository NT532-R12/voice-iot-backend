"""Unified Server Voice Inference Pipeline."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

import psutil

from app.config import Settings
from app.schemas import ParsedIntent
from app.voice.audio_utils import ensure_wav_16k_mono
from app.voice.intent_parser import parse_intent_with_optional_gemini
from app.voice.language_id import LanguageIdentifier
from app.voice.stt import SpeechToTextEngine


class VoicePipeline:
    """Runs audio preprocessing -> language ID -> STT -> intent validation."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.lang_id = LanguageIdentifier(settings.cnn_model_path)
        self.stt = SpeechToTextEngine(settings)
        self._proc = psutil.Process()

    def process_audio_file(
        self,
        audio_path: Path,
        language_hint: Optional[str] = None,
        whisper_model: Optional[str] = None,
    ) -> dict:
        t0 = time.perf_counter()
        wav_path, is_tmp = ensure_wav_16k_mono(audio_path)
        try:
            cnn_lang, cnn_conf = self.lang_id.predict(wav_path)
            # Run Whisper independently unless caller explicitly specified language_hint;
            # forcing CNN's prediction into Whisper prevents Whisper from correcting CNN mistakes.
            stt_res = self.stt.transcribe(wav_path, language_hint=language_hint, model_size=whisper_model)

            # Match Group 10 strategy: prefer Whisper when CNN and Whisper disagree
            if cnn_lang and cnn_lang == stt_res.language:
                final_lang = cnn_lang
                lang_source = "cnn+whisper"
                lang_conf = max(cnn_conf, stt_res.language_probability)
            elif stt_res.language != "unknown":
                final_lang = stt_res.language
                lang_source = "whisper"
                lang_conf = stt_res.language_probability
            elif cnn_lang:
                final_lang = cnn_lang
                lang_source = "cnn"
                lang_conf = cnn_conf
            else:
                final_lang = "unknown"
                lang_source = "none"
                lang_conf = 0.0

            parsed = parse_intent_with_optional_gemini(
                stt_res.text,
                language_hint=final_lang,
                gemini_enabled=self.settings.gemini_enabled,
                gemini_api_key=self.settings.gemini_api_key,
                gemini_model=self.settings.gemini_model,
            )
            if parsed.valid and lang_conf > 0:
                parsed.confidence = round((parsed.confidence + lang_conf) / 2.0, 3)

            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            cpu_pct = psutil.cpu_percent(interval=None)
            mem_mb = round(self._proc.memory_info().rss / (1024 * 1024), 2)

            return {
                "transcript": stt_res.text,
                "detected_language": final_lang,
                "language_source": lang_source,
                "language_confidence": round(lang_conf, 3),
                "parsed_intent": parsed,
                "inference_latency_ms": latency_ms,
                "cpu_percent": cpu_pct,
                "memory_mb": mem_mb,
            }
        finally:
            if is_tmp and wav_path.exists():
                wav_path.unlink(missing_ok=True)

    def process_text(self, text: str, language_hint: Optional[str] = None) -> ParsedIntent:
        return parse_intent_with_optional_gemini(
            text,
            language_hint=language_hint,
            gemini_enabled=self.settings.gemini_enabled,
            gemini_api_key=self.settings.gemini_api_key,
            gemini_model=self.settings.gemini_model,
        )
