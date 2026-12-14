"""End-to-end API tests for telemetry, control, rules, voice, and benchmarks."""

import io
import struct
import wave


def _make_wav_bytes(duration_sec: float = 0.5, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    n_samples = int(duration_sec * sample_rate)
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(struct.pack(f"<{n_samples}h", *([0] * n_samples)))
    return buf.getvalue()


def test_health(client):
    res = client.get("/api/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["stt_backend"] == "mock"


def test_telemetry_and_voice_query_flow(client):
    res = client.post(
        "/api/telemetry",
        json={"device_id": "room-01", "temperature": 31.2, "humidity": 64.5, "light_lux": 120.0},
    )
    assert res.status_code == 200

    latest = client.get("/api/telemetry/latest?device_id=room-01")
    assert latest.status_code == 200
    assert latest.json()["temperature"] == 31.2

    voice_q = client.post(
        "/api/voice/text",
        json={"device_id": "room-01", "text": "nhiệt độ bao nhiêu", "execute": True},
    )
    assert voice_q.status_code == 200
    assert "31.2°C" in voice_q.json()["response_text"]


def test_device_control_and_rules(client):
    ctrl = client.post(
        "/api/devices/control",
        json={"device_id": "room-01", "action": "set_device", "target": "fan", "value": True},
    )
    assert ctrl.status_code == 200
    assert "command_id" in ctrl.json()

    hist = client.get("/api/commands/history?device_id=room-01")
    assert hist.status_code == 200
    assert len(hist.json()["items"]) == 1

    rules_res = client.put(
        "/api/rules",
        json={
            "device_id": "room-01",
            "enabled": True,
            "temp_high_c": 29.5,
            "temp_low_c": 26.5,
            "light_low_lux": 100.0,
            "light_high_lux": 220.0,
        },
    )
    assert rules_res.status_code == 200
    assert rules_res.json()["temp_high_c"] == 29.5


def test_voice_audio_upload_and_benchmark(client):
    wav_bytes = _make_wav_bytes()
    res = client.post(
        "/api/voice/command",
        files={"file": ("cmd.wav", wav_bytes, "audio/wav")},
        data={"device_id": "room-01", "execute": "true"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["parsed_intent"]["intent"] == "turn_on_fan"
    assert data["executed"] is True
    logs = client.get('/api/voice/logs?device_id=room-01').json()['items']
    assert logs[0]['result'] == data

    bench = client.post(
        "/api/benchmarks",
        json={
            "device_id": "room-01",
            "inference_mode": "server",
            "language": "vi",
            "transcript": "bật quạt",
            "intent": "turn_on_fan",
            "success": True,
            "inference_latency_ms": 145.2,
            "e2e_latency_ms": 210.5,
            "cpu_percent": 35.0,
            "memory_mb": 420.0,
            "network_bytes": len(wav_bytes),
        },
    )
    assert bench.status_code == 200
    listed = client.get("/api/benchmarks?device_id=room-01")
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 1


def test_edge_result_is_broadcast_and_saved_without_reexecuting(client):
    result = {
        'device_id': 'room-01', 'transcript': 'bật quạt',
        'detected_language': 'vi', 'language_source': 'cnn+whisper',
        'language_confidence': 0.97,
        'parsed_intent': {'intent': 'turn_on_fan', 'language': 'vi',
                          'target': 'fan', 'action_value': True,
                          'confidence': 0.9, 'valid': True},
        'executed': True, 'response_text': 'Đã bật quạt.',
    }
    with client.websocket_connect('/ws/updates') as ws:
        response = client.post('/api/voice/results', json=result)
        event = ws.receive_json()
    assert response.status_code == 200
    assert event['event'] == 'voice'
    assert event['data'] == response.json()
    logs = client.get('/api/voice/logs?device_id=room-01').json()['items']
    assert len(logs) == 1
    assert logs[0]['inference_mode'] == 'edge'
    assert logs[0]['result'] == response.json()
    assert client.get('/api/commands/history?device_id=room-01').json()['items'] == []


def test_empty_voice_upload_is_rejected(client):
    response = client.post('/api/voice/command', files={'file': ('empty.wav', b'', 'audio/wav')})
    assert response.status_code == 400


def test_invalid_voice_upload_is_rejected(client, monkeypatch):
    monkeypatch.setattr('app.voice.audio_utils.shutil.which', lambda _: None)
    response = client.post('/api/voice/command', files={'file': ('bad.wav', b'not audio', 'audio/wav')})
    assert response.status_code == 400
