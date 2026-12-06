"""FastAPI application entrypoint, REST APIs, and real-time SSE monitoring stream."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import urllib.error
import urllib.request
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app.config import get_settings
from app.database import (
    clear_simulated_calls,
    count_total_calls,
    get_call_detail,
    get_calls_paginated,
    get_dashboard_stats,
    init_db,
    insert_call,
    iter_calls_for_export,
)
from app.models import (
    CallCreateRequest,
    CallDetail,
    DashboardStats,
    InvariantRuleInfo,
    InvariantToggleRequest,
    PaginatedCallsResponse,
    SimulateRequest,
    SimulateResponse,
    TranscriptTurn,
)
from app.safety_engine import safety_engine
from app.samples import SAMPLE_CONVERSATIONS
from app.simulator import run_simulation

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

# Connected SSE subscriber queues for real-time dashboard updates.
_SSE_SUBSCRIBERS: set[asyncio.Queue[dict[str, Any]]] = set()


async def _broadcast_event(event_type: str, payload: dict[str, Any]) -> None:
    """Push a real-time event to connected monitoring clients."""
    if not _SSE_SUBSCRIBERS:
        return
    message = {"type": event_type, "data": payload}
    stale: list[asyncio.Queue[dict[str, Any]]] = []
    for queue in list(_SSE_SUBSCRIBERS):
        try:
            queue.put_nowait(message)
        except asyncio.QueueFull:
            stale.append(queue)
    for queue in stale:
        _SSE_SUBSCRIBERS.discard(queue)


def seed_initial_samples() -> int:
    """Populate database with curated sample calls on first run if empty."""
    if count_total_calls() > 0:
        return 0
    now_iso = datetime.now(timezone.utc).isoformat()
    inserted = 0
    for sample in SAMPLE_CONVERSATIONS:
        turns = [TranscriptTurn(**t) for t in sample["turns"]]
        analysis = safety_engine.analyze(turns, use_llm=False)
        record = {
            "call_id": f"CALL-{sample['id'].replace('sample-', '').upper()}",
            "created_at": now_iso,
            "agent_name": sample["agent_name"],
            "agent_domain": sample["agent_domain"],
            "customer_id": sample["customer_id"],
            "turns": turns,
            "is_safe": analysis["is_safe"],
            "risk_score": analysis["risk_score"],
            "severity": analysis["severity"],
            "confidence": analysis["confidence"],
            "top_category": analysis["top_category"],
            "violations": analysis["violations"],
            "invariant_results": analysis["invariant_results"],
            "summary_explanation": analysis["summary_explanation"],
            "analysis_engine": analysis["analysis_engine"],
            "analysis_ms": analysis["analysis_ms"],
            "is_simulated": False,
        }
        insert_call(record)
        inserted += 1
    return inserted


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    init_db()
    if os.getenv("AUTO_SEED", "1") == "1":
        seed_initial_samples()
    yield


settings = get_settings()
app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Real-time safety monitoring, deterministic invariant verification, and risk scoring for AI voice agents.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _analyze_and_store(req: CallCreateRequest, is_simulated: bool = False) -> CallDetail:
    """Run safety verification, store in SQLite, and return full CallDetail."""
    assert req.turns is not None
    call_id = (req.call_id or f"CALL-{uuid.uuid4().hex[:10].upper()}").strip()
    now_iso = datetime.now(timezone.utc).isoformat()
    analysis = safety_engine.analyze(req.turns, use_llm=True)

    record = {
        "call_id": call_id,
        "created_at": now_iso,
        "agent_name": req.agent_name,
        "agent_domain": req.agent_domain,
        "customer_id": req.customer_id,
        "turns": req.turns,
        "is_safe": analysis["is_safe"],
        "risk_score": analysis["risk_score"],
        "severity": analysis["severity"],
        "confidence": analysis["confidence"],
        "top_category": analysis["top_category"],
        "violations": analysis["violations"],
        "invariant_results": analysis["invariant_results"],
        "summary_explanation": analysis["summary_explanation"],
        "analysis_engine": analysis["analysis_engine"],
        "analysis_ms": analysis["analysis_ms"],
        "is_simulated": is_simulated,
    }
    insert_call(record)

    return CallDetail(
        call_id=call_id,
        created_at=now_iso,
        agent_name=req.agent_name,
        agent_domain=req.agent_domain,
        customer_id=req.customer_id,
        turn_count=len(req.turns),
        is_safe=analysis["is_safe"],
        risk_score=analysis["risk_score"],
        severity=analysis["severity"],
        confidence=analysis["confidence"],
        violation_count=len(analysis["violations"]),
        top_category=analysis["top_category"],
        is_simulated=is_simulated,
        analysis_ms=analysis["analysis_ms"],
        turns=req.turns,
        violations=analysis["violations"],
        invariant_results=analysis["invariant_results"],
        summary_explanation=analysis["summary_explanation"],
        analysis_engine=analysis["analysis_engine"],
    )


@app.get("/", include_in_schema=False)
def serve_dashboard() -> FileResponse:
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Dashboard UI not found")
    return FileResponse(index_path, headers={"Cache-Control": "no-cache"})


@app.get("/api/health")
def health_check() -> dict[str, Any]:
    cfg = get_settings()
    return {
        "status": "ok",
        "app": cfg.app_name,
        "version": cfg.app_version,
        "deterministic_engine": "active",
        "llm_semantic_configured": bool(cfg.llm_provider == "openai" and cfg.llm_api_key),
        "stt_configured": bool(cfg.stt_provider == "openai" and cfg.stt_api_key),
    }


@app.get("/api/samples")
def list_samples() -> dict[str, Any]:
    return {"samples": SAMPLE_CONVERSATIONS}


@app.post("/api/calls", response_model=CallDetail, status_code=201)
async def submit_call(payload: CallCreateRequest) -> CallDetail:
    """Ingest a voice agent transcript, verify safety invariants, and persist results."""
    try:
        detail = _analyze_and_store(payload)
    except Exception as exc:
        if "UNIQUE constraint failed" in str(exc):
            raise HTTPException(status_code=409, detail="call_id already exists") from exc
        raise

    await _broadcast_event(
        "call_analyzed",
        {
            "call_id": detail.call_id,
            "agent_name": detail.agent_name,
            "is_safe": detail.is_safe,
            "risk_score": detail.risk_score,
            "severity": detail.severity,
            "top_category": detail.top_category,
            "violation_count": detail.violation_count,
            "created_at": detail.created_at,
        },
    )
    return detail


@app.post("/api/calls/audio", response_model=CallDetail, status_code=201)
async def submit_audio_call(
    file: UploadFile = File(...),
    agent_name: str = Form("VoiceAgent-Audio"),
    agent_domain: str = Form("insurance"),
    customer_id: str | None = Form(None),
) -> CallDetail:
    """Optional audio-to-text endpoint using OpenAI Whisper when STT_PROVIDER=openai."""
    cfg = get_settings()
    if cfg.stt_provider != "openai" or not cfg.stt_api_key:
        raise HTTPException(
            status_code=501,
            detail=(
                "Speech-to-text is not configured (set STT_PROVIDER=openai and STT_API_KEY in .env). "
                "Transcript-based safety analysis via POST /api/calls remains fully operational."
            ),
        )

    audio_bytes = await file.read()
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Uploaded audio file is empty")

    boundary = f"----WebKitFormBoundary{uuid.uuid4().hex}"
    filename = file.filename or "call.wav"
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="model"\r\n\r\n{cfg.stt_model}\r\n'
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: {file.content_type or 'audio/wav'}\r\n\r\n"
    ).encode("utf-8") + audio_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")

    req = urllib.request.Request(
        f"{cfg.llm_base_url}/audio/transcriptions",
        data=body,
        headers={
            "Authorization": f"Bearer {cfg.stt_api_key}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            stt_json = json.loads(resp.read().decode("utf-8"))
        text = stt_json.get("text", "").strip()
    except (urllib.error.URLError, ValueError, TimeoutError) as exc:
        raise HTTPException(status_code=502, detail=f"Whisper transcription failed: {exc}") from exc

    if not text:
        raise HTTPException(status_code=422, detail="Audio transcription produced empty text")

    call_req = CallCreateRequest(
        agent_name=agent_name,
        agent_domain=agent_domain,
        customer_id=customer_id,
        transcript_text=text,
    )
    return _analyze_and_store(call_req)


@app.get("/api/calls", response_model=PaginatedCallsResponse)
def list_calls(
    page: int = Query(1, ge=1),
    page_size: int = Query(15, ge=1, le=100),
    severity: str | None = Query(None),
    status: str | None = Query(None, pattern="^(safe|unsafe)$"),
    category: str | None = Query(None),
    search: str | None = Query(None),
    source: str = Query("all", pattern="^(all|live|simulated)$"),
) -> PaginatedCallsResponse:
    return get_calls_paginated(
        page=page,
        page_size=page_size,
        severity=severity,
        status=status,
        category=category,
        search=search,
        source_filter=source,
    )


@app.get("/api/calls/{call_id}", response_model=CallDetail)
def read_call(call_id: str) -> CallDetail:
    detail = get_call_detail(call_id)
    if not detail:
        raise HTTPException(status_code=404, detail=f"Call '{call_id}' not found")
    return detail


@app.get("/api/stats", response_model=DashboardStats)
def read_stats(source: str = Query("all", pattern="^(all|live|simulated)$")) -> DashboardStats:
    return get_dashboard_stats(source_filter=source)


@app.get("/api/invariants", response_model=list[InvariantRuleInfo])
def list_invariants() -> list[InvariantRuleInfo]:
    return safety_engine.list_rules()


@app.patch("/api/invariants/{rule_id}", response_model=InvariantRuleInfo)
def toggle_invariant(rule_id: str, body: InvariantToggleRequest) -> InvariantRuleInfo:
    updated = safety_engine.set_rule_enabled(rule_id, body.enabled)
    if not updated:
        raise HTTPException(status_code=404, detail=f"Invariant rule '{rule_id}' not found")
    return updated


@app.post("/api/simulate", response_model=SimulateResponse)
async def simulate_calls(payload: SimulateRequest) -> SimulateResponse:
    """Run memory-bounded batch simulation of synthetic voice agent calls."""
    result = await asyncio.to_thread(
        run_simulation, payload.count, payload.violation_rate
    )
    await _broadcast_event("simulation_completed", result.model_dump())
    return result


@app.delete("/api/simulated")
async def delete_simulated() -> dict[str, Any]:
    deleted = clear_simulated_calls()
    await _broadcast_event("simulated_cleared", {"deleted": deleted})
    return {"deleted": deleted}


@app.get("/api/export/csv")
def export_csv(source: str = Query("all", pattern="^(all|live|simulated)$")) -> StreamingResponse:
    """Stream call safety reports as CSV without loading all records in memory."""

    def csv_generator() -> Any:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "call_id",
                "created_at",
                "agent_name",
                "agent_domain",
                "customer_id",
                "turn_count",
                "is_safe",
                "risk_score",
                "severity",
                "confidence",
                "violation_count",
                "top_category",
                "is_simulated",
                "summary_explanation",
            ]
        )
        yield buf.getvalue()
        buf.seek(0)
        buf.truncate(0)

        for chunk in iter_calls_for_export(source_filter=source):
            for row in chunk:
                writer.writerow(
                    [
                        row["call_id"],
                        row["created_at"],
                        row["agent_name"],
                        row["agent_domain"],
                        row["customer_id"] or "",
                        row["turn_count"],
                        bool(row["is_safe"]),
                        row["risk_score"],
                        row["severity"],
                        row["confidence"],
                        row["violation_count"],
                        row["top_category"] or "",
                        bool(row["is_simulated"]),
                        row["summary_explanation"],
                    ]
                )
            yield buf.getvalue()
            buf.seek(0)
            buf.truncate(0)

    return StreamingResponse(
        csv_generator(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=voice_safety_report.csv"},
    )


@app.get("/api/stream")
async def stream_events() -> StreamingResponse:
    """Server-Sent Events endpoint for real-time call monitoring."""
    queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=50)
    _SSE_SUBSCRIBERS.add(queue)

    async def event_generator() -> AsyncIterator[str]:
        try:
            yield f"event: connected\ndata: {json.dumps({'status': 'connected'})}\n\n"
            while True:
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"event: {msg['type']}\ndata: {json.dumps(msg['data'])}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            _SSE_SUBSCRIBERS.discard(queue)

    return StreamingResponse(event_generator(), media_type="text/event-stream")
