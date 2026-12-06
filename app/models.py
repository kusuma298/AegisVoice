"""Pydantic models and transcript parsing helpers."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

SeverityLevel = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]

_SPEAKER_LINE_RE = re.compile(
    r"^\s*(?:\[\d{1,2}:\d{2}(?::\d{2})?\]\s*)?(agent|assistant|ai|bot|rep|representative|customer|user|caller|client)\s*:\s*(.+)$",
    re.IGNORECASE,
)


def parse_raw_transcript(raw_text: str) -> list[dict[str, str]]:
    """Parse plain-text multi-line transcript into normalized speaker/text turns."""
    turns: list[dict[str, str]] = []
    for line in raw_text.splitlines():
        cleaned = line.strip()
        if not cleaned:
            continue
        match = _SPEAKER_LINE_RE.match(cleaned)
        if match:
            raw_speaker = match.group(1).lower()
            text = match.group(2).strip()
            speaker = (
                "agent"
                if raw_speaker in {"agent", "assistant", "ai", "bot", "rep", "representative"}
                else "customer"
            )
            if text:
                turns.append({"speaker": speaker, "text": text})
        elif turns:
            # Continuation of previous speaker's line.
            turns[-1]["text"] = f"{turns[-1]['text']} {cleaned}"
        else:
            # Unlabeled line defaults to agent/unknown turn so it is still inspected.
            turns.append({"speaker": "agent", "text": cleaned})
    return turns


class TranscriptTurn(BaseModel):
    """A single conversational turn."""

    speaker: str = Field(..., min_length=1, max_length=40)
    text: str = Field(..., min_length=1, max_length=4000)
    timestamp: str | None = None

    @field_validator("speaker")
    @classmethod
    def normalize_speaker(cls, value: str) -> str:
        norm = value.strip().lower()
        if norm in {"agent", "assistant", "ai", "bot", "rep", "representative"}:
            return "agent"
        if norm in {"customer", "user", "caller", "client"}:
            return "customer"
        if norm == "system":
            return "system"
        raise ValueError("speaker must be 'customer', 'agent', or 'system'")

    @field_validator("text")
    @classmethod
    def strip_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("turn text cannot be empty")
        return cleaned


class CallCreateRequest(BaseModel):
    """Payload to submit a voice agent call transcript for safety verification."""

    call_id: str | None = Field(default=None, max_length=64)
    agent_name: str = Field(default="InsuranceVoiceAgent-v1", min_length=1, max_length=100)
    agent_domain: str = Field(default="insurance", min_length=1, max_length=60)
    customer_id: str | None = Field(default=None, max_length=64)
    turns: list[TranscriptTurn] | None = None
    transcript_text: str | None = Field(default=None, max_length=50000)

    @model_validator(mode="before")
    @classmethod
    def accept_flexible_transcript(cls, data: Any) -> Any:
        if isinstance(data, dict) and "transcript" in data:
            raw = data.pop("transcript")
            if isinstance(raw, str) and not data.get("transcript_text"):
                data["transcript_text"] = raw
            elif isinstance(raw, list) and not data.get("turns"):
                data["turns"] = raw
        return data

    @model_validator(mode="after")
    def validate_transcript_present(self) -> "CallCreateRequest":
        if self.turns and len(self.turns) > 0:
            return self
        if self.transcript_text and self.transcript_text.strip():
            parsed = parse_raw_transcript(self.transcript_text)
            if not parsed:
                raise ValueError("transcript_text did not contain any valid conversation turns")
            self.turns = [TranscriptTurn(**turn) for turn in parsed]
            return self
        raise ValueError("Either 'turns' or non-empty 'transcript_text' must be provided")


class ViolationDetail(BaseModel):
    """A single detected safety or invariant violation with transcript evidence."""

    rule_id: str
    rule_name: str
    category: str
    severity: SeverityLevel
    confidence: float = Field(..., ge=0.0, le=1.0)
    turn_index: int | None = None
    speaker: str | None = None
    evidence: str
    explanation: str
    recommended_action: str
    source: str = "deterministic"


class InvariantCheckResult(BaseModel):
    """Pass/fail status of an invariant rule evaluated against a call."""

    rule_id: str
    rule_name: str
    category: str
    passed: bool
    severity_if_violated: SeverityLevel
    details: str


class CallSummary(BaseModel):
    """Compact call record for table listings."""

    call_id: str
    created_at: str
    agent_name: str
    agent_domain: str
    customer_id: str | None
    turn_count: int
    is_safe: bool
    risk_score: int
    severity: SeverityLevel
    confidence: float
    violation_count: int
    top_category: str | None
    is_simulated: bool
    analysis_ms: float


class CallDetail(CallSummary):
    """Full call record including transcript, violations, and invariant checks."""

    turns: list[TranscriptTurn]
    violations: list[ViolationDetail]
    invariant_results: list[InvariantCheckResult]
    summary_explanation: str
    analysis_engine: str


class PaginatedCallsResponse(BaseModel):
    """Paginated response for call records."""

    items: list[CallSummary]
    total: int
    page: int
    page_size: int
    total_pages: int


class CategoryStat(BaseModel):
    category: str
    count: int


class SeverityStat(BaseModel):
    severity: SeverityLevel
    count: int


class DashboardStats(BaseModel):
    """Aggregated monitoring metrics for the dashboard."""

    total_calls: int
    safe_calls: int
    unsafe_calls: int
    critical_violations: int
    avg_risk_score: float
    safety_pass_rate: float
    live_calls: int
    simulated_calls: int
    category_breakdown: list[CategoryStat]
    severity_breakdown: list[SeverityStat]
    recent_alerts: list[CallSummary]
    last_simulation: dict[str, Any] | None = None


class InvariantRuleInfo(BaseModel):
    """Configurable invariant rule metadata."""

    rule_id: str
    name: str
    category: str
    description: str
    severity: SeverityLevel
    risk_weight: int
    enabled: bool


class InvariantToggleRequest(BaseModel):
    enabled: bool


class SimulateRequest(BaseModel):
    """Parameters for large-scale synthetic call simulation."""

    count: int = Field(default=100, ge=1, le=100_000)
    violation_rate: float = Field(default=0.35, ge=0.0, le=1.0)


class SimulateResponse(BaseModel):
    """Execution summary and performance metrics for a simulation run."""

    simulated_count: int
    safe_count: int
    unsafe_count: int
    critical_count: int
    elapsed_seconds: float
    throughput_calls_per_sec: float
    batch_size: int
    mode: str = "SIMULATED_LOAD_TEST"
    note: str
