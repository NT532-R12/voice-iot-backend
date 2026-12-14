"""Pytest fixtures for Smart Room Backend tests."""

from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture()
def client(tmp_path: Path):
    db_file = tmp_path / "test_smartroom.db"
    cfg = Settings(
        mqtt_enabled=False,
        firebase_enabled=False,
        stt_backend="mock",
        database_path=str(db_file),
    )
    app = create_app(cfg)
    with TestClient(app) as c:
        yield c
