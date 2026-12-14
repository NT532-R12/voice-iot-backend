"""Opt-in offline smoke test of the real server CNN/Whisper upload pipeline."""
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(os.getenv('RUN_REAL_VOICE_SMOKE') != '1', reason='opt-in real model smoke test')


def test_real_server_wav_without_execution(tmp_path):
    settings = Settings(_env_file=None, mqtt_enabled=False, firebase_enabled=False,
                        stt_backend='faster_whisper', whisper_model_size='small',
                        cnn_model_path=str(ROOT / 'models/language_cnn_model.pt'),
                        database_path=str(tmp_path / 'voice.db'))
    audio = (ROOT.parent / 'voice-iot-edge/test_audio/en_05_query_temp.wav').read_bytes()
    with TestClient(create_app(settings)) as client:
        assert client.get('/api/health').json()['cnn_model_loaded'] is True
        response = client.post('/api/voice/command', files={'file': ('sample.wav', audio, 'audio/wav')},
                               data={'device_id': 'smoke-only', 'execute': 'false'})
        assert response.status_code == 200, response.text
        assert response.json()['transcript']
        assert response.json()['executed'] is False
        assert len(client.get('/api/voice/logs?device_id=smoke-only').json()['items']) == 1
        assert client.get('/api/commands/history?device_id=smoke-only').json()['items'] == []
