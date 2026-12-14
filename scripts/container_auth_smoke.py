"""Run in an isolated container with a temporary writable /app/data volume."""
import subprocess
import tempfile
import wave
from pathlib import Path
from fastapi.testclient import TestClient
from app.main import app

with TestClient(app) as client:
    assert client.get('/').status_code == 200
    assert client.get('/assets/app.js').status_code == 200
    result = client.post('/api/auth/register', json={
        'username': 'Smoke', 'email': 'smoke@example.com', 'password': 'testpassword123',
    })
    assert result.status_code == 201, result.text
    headers = {'Authorization': 'Bearer ' + result.json()['access_token']}
    assert client.get('/api/auth/me', headers=headers).status_code == 200
    assert client.post('/api/auth/logout', headers=headers).status_code == 200
    assert client.get('/api/auth/me', headers=headers).status_code == 401
    with tempfile.TemporaryDirectory() as directory:
        wav = Path(directory) / 'sample.wav'
        webm = Path(directory) / 'sample.webm'
        with wave.open(str(wav), 'wb') as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(16000)
            output.writeframes(b'\0\0' * 16000)
        subprocess.run(['ffmpeg', '-v', 'error', '-i', str(wav), '-c:a', 'libopus', str(webm)], check=True)
        voice = client.post('/api/voice/command', files={'file': ('sample.webm', webm.read_bytes(), 'audio/webm')}, data={'device_id': 'smoke', 'execute': 'false'})
        assert voice.status_code == 200, voice.text
        assert voice.json()['executed'] is False
    print('web assets, registration, session, logout and WebM upload: OK')
