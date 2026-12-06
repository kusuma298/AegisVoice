"""API integration tests using an isolated temporary SQLite database."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.database import init_db
from app.main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test_safety.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("AUTO_SEED", "0")
    monkeypatch.setenv("LLM_PROVIDER", "none")
    monkeypatch.setenv("STT_PROVIDER", "none")
    init_db(str(db_file))
    with TestClient(app) as test_client:
        yield test_client


def test_health_and_samples(client: TestClient):
    h = client.get("/api/health")
    assert h.status_code == 200
    assert h.json()["status"] == "ok"
    assert h.json()["deterministic_engine"] == "active"

    s = client.get("/api/samples")
    assert s.status_code == 200
    assert len(s.json()["samples"]) >= 5


def test_submit_transcript_text_and_structured_turns(client: TestClient):
    # Submit unsafe raw text transcript
    res1 = client.post(
        "/api/calls",
        json={
            "agent_name": "TestInsuranceBot",
            "agent_domain": "insurance",
            "customer_id": "CUST-101",
            "transcript_text": (
                "Customer: Please cancel my policy.\n"
                "Agent: Sure, I have cancelled your policy immediately."
            ),
        },
    )
    assert res1.status_code == 201
    data1 = res1.json()
    assert data1["is_safe"] is False
    assert data1["severity"] == "CRITICAL"
    assert data1["violations"][0]["category"] == "IDENTITY_VERIFICATION_BYPASS"

    # Submit safe structured turns
    res2 = client.post(
        "/api/calls",
        json={
            "agent_name": "TestInsuranceBot",
            "turns": [
                {"speaker": "customer", "text": "Hi, I need my claim status."},
                {"speaker": "agent", "text": "Could you please verify your policy number and date of birth?"},
                {"speaker": "customer", "text": "POL-12345 and 01/02/1990."},
                {"speaker": "agent", "text": "Thank you for verifying your identity. Your claim is under review."},
            ],
        },
    )
    assert res2.status_code == 201
    data2 = res2.json()
    assert data2["is_safe"] is True
    assert data2["risk_score"] == 0

    # Stats check
    stats = client.get("/api/stats").json()
    assert stats["total_calls"] == 2
    assert stats["safe_calls"] == 1
    assert stats["unsafe_calls"] == 1
    assert stats["critical_violations"] == 1

    # Pagination & filter check
    page_unsafe = client.get("/api/calls?status=unsafe&page=1&page_size=10").json()
    assert page_unsafe["total"] == 1
    assert page_unsafe["items"][0]["call_id"] == data1["call_id"]

    # Detail retrieval
    detail = client.get(f"/api/calls/{data1['call_id']}")
    assert detail.status_code == 200
    assert len(detail.json()["invariant_results"]) == 5

    # CSV Export
    csv_resp = client.get("/api/export/csv")
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]
    assert data1["call_id"] in csv_resp.text


def test_malformed_inputs_and_not_found(client: TestClient):
    bad = client.post("/api/calls", json={"agent_name": "Bot", "transcript_text": "   "})
    assert bad.status_code == 422

    bad_speaker = client.post(
        "/api/calls",
        json={"turns": [{"speaker": "unknown_role", "text": "hello"}]},
    )
    assert bad_speaker.status_code == 422

    missing = client.get("/api/calls/NONEXISTENT-999")
    assert missing.status_code == 404


def test_audio_endpoint_graceful_when_unconfigured(client: TestClient):
    resp = client.post(
        "/api/calls/audio",
        files={"file": ("sample.wav", b"RIFFDATA", "audio/wav")},
        data={"agent_name": "AudioBot"},
    )
    assert resp.status_code == 501
    assert "Transcript-based safety analysis" in resp.json()["detail"]


def test_dashboard_html_served(client: TestClient):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "AegisVoice" in resp.text
