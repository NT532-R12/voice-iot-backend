"""Voice inference (server mode), text intent parsing, and benchmark endpoints."""

import tempfile
from pathlib import Path
from typing import Optional
from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from starlette.concurrency import run_in_threadpool

from app.schemas import BenchmarkRecord, VoiceCommandResponse, VoiceTextRequest

router = APIRouter(prefix="/api", tags=["voice"])


@router.post("/voice/command", response_model=VoiceCommandResponse)
async def process_voice_audio(
    request: Request,
    file: UploadFile = File(...),
    device_id: Optional[str] = Form(default=None),
    language_hint: Optional[str] = Form(default=None),
    whisper_model: Optional[str] = Form(default=None),
    execute: bool = Form(default=True),
    source: str = Form(default="voice_server"),
) -> VoiceCommandResponse:
    service = request.app.state.room_service
    dev = device_id or service.settings.default_device_id
    suffix = Path(file.filename or "audio.wav").suffix or ".wav"

    tmp = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
    try:
        with tmp:
            content = await file.read()
            if not content:
                raise HTTPException(status_code=400, detail="Uploaded audio file is empty")
            tmp.write(content)
        try:
            return await run_in_threadpool(
                service.handle_voice_audio,
                device_id=dev,
                audio_path=Path(tmp.name),
                language_hint=language_hint,
                execute=execute,
                source=source,
                whisper_model=whisper_model,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        Path(tmp.name).unlink(missing_ok=True)


@router.post('/voice/results', response_model=VoiceCommandResponse)
def ingest_edge_voice_result(payload: VoiceCommandResponse, request: Request) -> VoiceCommandResponse:
    """Publish a result already inferred and executed on the edge; never execute it again."""
    request.app.state.room_service._log_voice_response(payload, inference_mode='edge')
    return payload


@router.post("/voice/text", response_model=VoiceCommandResponse)
def process_voice_text(payload: VoiceTextRequest, request: Request) -> VoiceCommandResponse:
    service = request.app.state.room_service
    return service.handle_voice_text(
        device_id=payload.device_id,
        text=payload.text,
        language=payload.language,
        execute=payload.execute,
        source=payload.source,
    )


@router.get("/voice/logs")
def get_voice_logs(
    request: Request,
    device_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
) -> dict:
    service = request.app.state.room_service
    dev = device_id or service.settings.default_device_id
    return {
        "device_id": dev,
        "items": service.db.get_voice_logs(dev, limit=limit),
    }


@router.post("/benchmarks")
def record_benchmark(record: BenchmarkRecord, request: Request) -> dict:
    service = request.app.state.room_service
    row_id = service.record_benchmark(record)
    return {"id": row_id, "status": "recorded"}


@router.get("/benchmarks")
def get_benchmarks(
    request: Request,
    device_id: Optional[str] = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
) -> dict:
    service = request.app.state.room_service
    return {"items": service.db.get_benchmarks(device_id=device_id, limit=limit)}
