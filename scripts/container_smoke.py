"""Smoke-test the built image; /fixture/audio.wav is supplied by a read-only mount."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app


with TestClient(app) as client:
    health = client.get('/api/health')
    health.raise_for_status()
    assert health.json()['cnn_model_loaded'], 'CNN checkpoint did not load'
    audio = Path('/fixture/audio.wav').read_bytes()
    response = client.post(
        '/api/voice/command',
        files={'file': ('audio.wav', audio, 'audio/wav')},
        data={'device_id': 'container-smoke', 'execute': 'false', 'source': 'container-test'},
    )
    response.raise_for_status()
    result = response.json()
    assert result['transcript'], 'STT returned an empty transcript'
    assert result['executed'] is False
    history = client.get('/api/voice/logs', params={'device_id': 'container-smoke'}).json()
    assert history['items'][0]['result']['transcript'] == result['transcript']
    print('health:', health.json())
    print('language:', result['detected_language'], 'source:', result['language_source'])
    print('transcript:', result['transcript'])
