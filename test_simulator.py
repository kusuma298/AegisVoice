"""Tests for chunked batch simulation and cleanup."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.database import clear_simulated_calls, init_db
from app.main import app
from app.simulator import run_simulation


def test_batch_simulation_direct(tmp_path):
    db_file = str(tmp_path / "sim.db")
    init_db(db_file)
    res = run_simulation(count=500, violation_rate=0.4, db_path=db_file)
    assert res.simulated_count == 500
    assert res.safe_count + res.unsafe_count == 500
    assert res.unsafe_count > 0
    assert res.throughput_calls_per_sec > 0
    assert res.mode == "SIMULATED_LOAD_TEST"

    deleted = clear_simulated_calls(db_path=db_file)
    assert deleted == 500


def test_simulation_api_and_clear(tmp_path, monkeypatch):
    db_file = str(tmp_path / "sim_api.db")
    monkeypatch.setenv("DATABASE_PATH", db_file)
    monkeypatch.setenv("AUTO_SEED", "0")
    init_db(db_file)

    with TestClient(app) as client:
        resp = client.post("/api/simulate", json={"count": 200, "violation_rate": 0.35})
        assert resp.status_code == 200
        body = resp.json()
        assert body["simulated_count"] == 200

        stats = client.get("/api/stats").json()
        assert stats["total_calls"] == 200
        assert stats["simulated_calls"] == 200

        cleared = client.delete("/api/simulated")
        assert cleared.status_code == 200
        assert cleared.json()["deleted"] == 200
