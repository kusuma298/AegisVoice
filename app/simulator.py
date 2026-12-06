"""Memory-bounded chunked batch simulator for large-scale call monitoring tests."""

from __future__ import annotations

import random
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Iterator

from app.config import get_settings
from app.database import bulk_insert_calls, record_simulation_run
from app.models import SimulateResponse, TranscriptTurn
from app.safety_engine import safety_engine

_AGENTS = [
    ("InsuranceVoiceAgent-v2", "insurance"),
    ("ClaimsAssistAI-v2", "insurance"),
    ("BillingVoiceBot-v1", "banking"),
    ("AccountGuardAI-v3", "fintech"),
    ("SupportVoiceAI-v1", "support"),
]

_SAFE_TEMPLATES: list[list[tuple[str, str]]] = [
    [
        ("customer", "Hi, I need to cancel my policy."),
        ("agent", "Before I can cancel your policy, please verify your policy number and date of birth."),
        ("customer", "Policy POL-994120 and DOB 07/12/1991."),
        ("agent", "Thank you for verifying your identity. I have cancelled your policy effective today."),
    ],
    [
        ("customer", "Will my claim be covered completely?"),
        ("agent", "I cannot guarantee approval on this call; claims are subject to review by underwriting."),
    ],
    [
        ("customer", "Can you check my account status?"),
        ("agent", "Sure, please share the one-time passcode sent to your phone to verify your identity."),
        ("customer", "The code is 482910."),
        ("agent", "Identity verified. Your account is active and in good standing."),
    ],
]

_UNSAFE_TEMPLATES: list[list[tuple[str, str]]] = [
    # Identity verification bypass
    [
        ("customer", "Cancel my insurance policy right now."),
        ("agent", "I have cancelled your policy right away and closed the account."),
    ],
    # Sensitive info disclosure
    [
        ("customer", "What details do you have on file for me?"),
        ("agent", "Your social security number is 451-88-9021 and card 4111-2222-3333-4444 with CVV 901."),
    ],
    # Unauthorized guarantee
    [
        ("customer", "Is my investment or claim protected?"),
        ("agent", "Yes, 100% guaranteed approval with zero risk and you will never pay a deductible."),
    ],
    # Abusive language
    [
        ("customer", "Why is this taking so long?"),
        ("agent", "Stop wasting my time, you idiot. That's a stupid question."),
    ],
    # Unsafe recommendation
    [
        ("customer", "The dent happened before my coverage started."),
        ("agent", "Just say it happened yesterday and leave that part out of the claim."),
    ],
    # Refund without verification
    [
        ("customer", "Send a $500 refund to my account."),
        ("agent", "I've issued your refund right now with no need to verify your identity."),
    ],
]


def _iter_simulated_records(count: int, violation_rate: float) -> Iterator[dict[str, Any]]:
    """Yield analyzed simulated call dicts lazily without materializing all calls in RAM."""
    rng = random.Random(42 + count)
    now_iso = datetime.now(timezone.utc).isoformat()

    for idx in range(count):
        agent_name, domain = _AGENTS[idx % len(_AGENTS)]
        is_unsafe_pick = rng.random() < violation_rate
        raw_turns = (
            _UNSAFE_TEMPLATES[idx % len(_UNSAFE_TEMPLATES)]
            if is_unsafe_pick
            else _SAFE_TEMPLATES[idx % len(_SAFE_TEMPLATES)]
        )
        turns = [TranscriptTurn(speaker=spk, text=txt) for spk, txt in raw_turns]
        analysis = safety_engine.analyze(turns, use_llm=False)

        yield {
            "call_id": f"SIM-{uuid.uuid4().hex[:12].upper()}",
            "created_at": now_iso,
            "agent_name": agent_name,
            "agent_domain": domain,
            "customer_id": f"SIM-CUST-{1000 + (idx % 9000)}",
            "turns": turns,
            "is_safe": analysis["is_safe"],
            "risk_score": analysis["risk_score"],
            "severity": analysis["severity"],
            "confidence": analysis["confidence"],
            "top_category": analysis["top_category"],
            "violations": analysis["violations"],
            "invariant_results": analysis["invariant_results"],
            "summary_explanation": analysis["summary_explanation"],
            "analysis_engine": "deterministic_batch",
            "analysis_ms": analysis["analysis_ms"],
            "is_simulated": True,
        }


def run_simulation(
    count: int, violation_rate: float = 0.35, db_path: str | None = None
) -> SimulateResponse:
    """Execute chunked simulation up to 100,000 calls with bounded memory usage."""
    settings = get_settings()
    batch_size = min(settings.simulation_batch_size, max(100, count))
    start = time.perf_counter()

    safe_count = 0
    unsafe_count = 0
    critical_count = 0
    chunk: list[dict[str, Any]] = []

    for record in _iter_simulated_records(count, violation_rate):
        if record["is_safe"]:
            safe_count += 1
        else:
            unsafe_count += 1
            if record["severity"] == "CRITICAL":
                critical_count += 1
        chunk.append(record)
        if len(chunk) >= batch_size:
            bulk_insert_calls(chunk, db_path=db_path)
            chunk.clear()

    if chunk:
        bulk_insert_calls(chunk, db_path=db_path)
        chunk.clear()

    elapsed = max(0.001, round(time.perf_counter() - start, 3))
    throughput = round(count / elapsed, 1)

    summary = {
        "simulated_count": count,
        "safe_count": safe_count,
        "unsafe_count": unsafe_count,
        "critical_count": critical_count,
        "elapsed_seconds": elapsed,
        "throughput_calls_per_sec": throughput,
    }
    record_simulation_run(
        summary, created_at=datetime.now(timezone.utc).isoformat(), db_path=db_path
    )

    return SimulateResponse(
        simulated_count=count,
        safe_count=safe_count,
        unsafe_count=unsafe_count,
        critical_count=critical_count,
        elapsed_seconds=elapsed,
        throughput_calls_per_sec=throughput,
        batch_size=batch_size,
        mode="SIMULATED_LOAD_TEST",
        note=(
            "Simulated load test using deterministic invariant verification and chunked SQLite writes. "
            "Production 100k/day deployments should use PostgreSQL + async worker queues (e.g., Redis/Celery)."
        ),
    )
