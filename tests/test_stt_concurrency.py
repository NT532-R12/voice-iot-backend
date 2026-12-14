import sys
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from app.config import Settings
from app.voice.stt import SpeechToTextEngine


def test_concurrent_requests_load_one_server_model(monkeypatch):
    created = []

    def load(*args, **kwargs):
        time.sleep(0.05)
        model = object()
        created.append(model)
        return model

    monkeypatch.setitem(sys.modules, 'faster_whisper', SimpleNamespace(WhisperModel=load))
    engine = SpeechToTextEngine(Settings())
    with ThreadPoolExecutor(max_workers=8) as pool:
        models = list(pool.map(lambda _: engine._ensure_model(), range(8)))
    assert len(created) == 1
    assert all(model is created[0] for model in models)


def test_whisper_model_cache_and_validation(monkeypatch):
    created = []

    def load(size, **kwargs):
        model = (size, object())
        created.append(size)
        return model

    monkeypatch.setitem(sys.modules, 'faster_whisper', SimpleNamespace(WhisperModel=load))
    engine = SpeechToTextEngine(Settings())
    tiny_1 = engine._ensure_model('tiny')
    tiny_2 = engine._ensure_model('tiny')
    base_1 = engine._ensure_model('base')
    assert tiny_1 is tiny_2
    assert tiny_1 is not base_1
    assert created == ['tiny', 'base']

    try:
        engine._ensure_model('large-v3')
        assert False, 'Expected ValueError for unsupported whisper model'
    except ValueError as exc:
        assert 'Unsupported whisper_model' in str(exc)
