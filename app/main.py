"""FastAPI application entrypoint with WebSocket support."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path

from app.config import Settings, get_settings
from app.routers import auth, devices, health, telemetry, voice
from app.services.room_service import RoomService

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        service = RoomService(cfg)
        app.state.room_service = service
        service.start(asyncio.get_running_loop())
        try:
            yield
        finally:
            service.stop()

    app = FastAPI(title=cfg.app_name, version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(health.router)
    app.include_router(telemetry.router)
    app.include_router(devices.router)
    app.include_router(voice.router)
    app.include_router(auth.router)

    web_root = Path(__file__).resolve().parent / 'web'
    if web_root.exists():
        app.mount('/assets', StaticFiles(directory=web_root), name='assets')

        @app.get('/', include_in_schema=False)
        def web_dashboard():
            return FileResponse(web_root / 'index.html')

    @app.websocket("/ws/updates")
    async def websocket_updates(ws: WebSocket) -> None:
        service: RoomService = app.state.room_service
        await service.ws_hub.connect(ws)
        try:
            while True:
                await ws.receive_text()
        except WebSocketDisconnect:
            service.ws_hub.disconnect(ws)

    return app


app = create_app()
