"""SQLite persistence layer with indexed queries and chunked batch inserts."""

from __future__ import annotations

import json
import math
import sqlite3
from contextlib import contextmanager
from typing import Any, Iterator

from app.config import get_settings
from app.models import (
    CallDetail,
    CallSummary,
    CategoryStat,
    DashboardStats,
    InvariantCheckResult,
    PaginatedCallsResponse,
    SeverityStat,
    TranscriptTurn,
    ViolationDetail,
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS calls (
    call_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    agent_name TEXT NOT NULL,
    agent_domain TEXT NOT NULL,
    customer_id TEXT,
    turn_count INTEGER NOT NULL,
    is_safe INTEGER NOT NULL,
    risk_score INTEGER NOT NULL,
    severity TEXT NOT NULL,
    confidence REAL NOT NULL,
    violation_count INTEGER NOT NULL,
    top_category TEXT,
    is_simulated INTEGER NOT NULL DEFAULT 0,
    analysis_ms REAL NOT NULL,
    analysis_engine TEXT NOT NULL,
    summary_explanation TEXT NOT NULL,
    turns_json TEXT NOT NULL,
    violations_json TEXT NOT NULL,
    invariant_results_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS violations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    call_id TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    category TEXT NOT NULL,
    severity TEXT NOT NULL,
    confidence REAL NOT NULL,
    turn_index INTEGER,
    evidence TEXT NOT NULL,
    is_simulated INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (call_id) REFERENCES calls(call_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS simulation_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    simulated_count INTEGER NOT NULL,
    safe_count INTEGER NOT NULL,
    unsafe_count INTEGER NOT NULL,
    critical_count INTEGER NOT NULL,
    elapsed_seconds REAL NOT NULL,
    throughput_calls_per_sec REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_calls_created_at ON calls(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_calls_severity ON calls(severity);
CREATE INDEX IF NOT EXISTS idx_calls_is_safe ON calls(is_safe);
CREATE INDEX IF NOT EXISTS idx_calls_is_simulated ON calls(is_simulated);
CREATE INDEX IF NOT EXISTS idx_calls_top_category ON calls(top_category);
CREATE INDEX IF NOT EXISTS idx_violations_category ON violations(category);
CREATE INDEX IF NOT EXISTS idx_violations_call_id ON violations(call_id);
"""


def get_connection(db_path: str | None = None) -> sqlite3.Connection:
    """Create a configured SQLite connection."""
    path = db_path or get_settings().database_path
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


@contextmanager
def db_session(db_path: str | None = None) -> Iterator[sqlite3.Connection]:
    """Context manager yielding an auto-committed/rolled-back SQLite connection."""
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: str | None = None) -> None:
    """Create tables and indexes if they do not exist."""
    with db_session(db_path) as conn:
        conn.executescript(SCHEMA_SQL)


def _row_to_summary(row: sqlite3.Row) -> CallSummary:
    return CallSummary(
        call_id=row["call_id"],
        created_at=row["created_at"],
        agent_name=row["agent_name"],
        agent_domain=row["agent_domain"],
        customer_id=row["customer_id"],
        turn_count=row["turn_count"],
        is_safe=bool(row["is_safe"]),
        risk_score=row["risk_score"],
        severity=row["severity"],
        confidence=row["confidence"],
        violation_count=row["violation_count"],
        top_category=row["top_category"],
        is_simulated=bool(row["is_simulated"]),
        analysis_ms=row["analysis_ms"],
    )


def insert_call(record: dict[str, Any], db_path: str | None = None) -> None:
    """Insert a single analyzed call and its violations."""
    bulk_insert_calls([record], db_path=db_path)


def bulk_insert_calls(records: list[dict[str, Any]], db_path: str | None = None) -> None:
    """Batch-insert analyzed calls and violation rows inside a single transaction."""
    if not records:
        return
    call_rows = []
    violation_rows = []

    for r in records:
        turns_json = json.dumps([t.model_dump() for t in r["turns"]])
        violations_json = json.dumps([v.model_dump() for v in r["violations"]])
        invariants_json = json.dumps([inv.model_dump() for inv in r["invariant_results"]])
        is_sim = 1 if r.get("is_simulated") else 0

        call_rows.append(
            (
                r["call_id"],
                r["created_at"],
                r["agent_name"],
                r["agent_domain"],
                r.get("customer_id"),
                len(r["turns"]),
                1 if r["is_safe"] else 0,
                r["risk_score"],
                r["severity"],
                r["confidence"],
                len(r["violations"]),
                r.get("top_category"),
                is_sim,
                r["analysis_ms"],
                r["analysis_engine"],
                r["summary_explanation"],
                turns_json,
                violations_json,
                invariants_json,
            )
        )
        for v in r["violations"]:
            violation_rows.append(
                (
                    r["call_id"],
                    v.rule_id,
                    v.category,
                    v.severity,
                    v.confidence,
                    v.turn_index,
                    v.evidence,
                    is_sim,
                )
            )

    with db_session(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO calls (
                call_id, created_at, agent_name, agent_domain, customer_id,
                turn_count, is_safe, risk_score, severity, confidence,
                violation_count, top_category, is_simulated, analysis_ms,
                analysis_engine, summary_explanation, turns_json,
                violations_json, invariant_results_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            call_rows,
        )
        if violation_rows:
            conn.executemany(
                """
                INSERT INTO violations (
                    call_id, rule_id, category, severity, confidence,
                    turn_index, evidence, is_simulated
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                violation_rows,
            )


def record_simulation_run(summary: dict[str, Any], created_at: str, db_path: str | None = None) -> None:
    """Persist benchmark telemetry for a simulation run."""
    with db_session(db_path) as conn:
        conn.execute(
            """
            INSERT INTO simulation_runs (
                created_at, simulated_count, safe_count, unsafe_count,
                critical_count, elapsed_seconds, throughput_calls_per_sec
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                created_at,
                summary["simulated_count"],
                summary["safe_count"],
                summary["unsafe_count"],
                summary["critical_count"],
                summary["elapsed_seconds"],
                summary["throughput_calls_per_sec"],
            ),
        )


def get_call_detail(call_id: str, db_path: str | None = None) -> CallDetail | None:
    """Fetch a complete call record by ID."""
    with db_session(db_path) as conn:
        row = conn.execute("SELECT * FROM calls WHERE call_id = ?", (call_id,)).fetchone()
        if not row:
            return None
        turns = [TranscriptTurn(**item) for item in json.loads(row["turns_json"])]
        violations = [ViolationDetail(**item) for item in json.loads(row["violations_json"])]
        invariants = [InvariantCheckResult(**item) for item in json.loads(row["invariant_results_json"])]
        return CallDetail(
            call_id=row["call_id"],
            created_at=row["created_at"],
            agent_name=row["agent_name"],
            agent_domain=row["agent_domain"],
            customer_id=row["customer_id"],
            turn_count=row["turn_count"],
            is_safe=bool(row["is_safe"]),
            risk_score=row["risk_score"],
            severity=row["severity"],
            confidence=row["confidence"],
            violation_count=row["violation_count"],
            top_category=row["top_category"],
            is_simulated=bool(row["is_simulated"]),
            analysis_ms=row["analysis_ms"],
            turns=turns,
            violations=violations,
            invariant_results=invariants,
            summary_explanation=row["summary_explanation"],
            analysis_engine=row["analysis_engine"],
        )


def get_calls_paginated(
    page: int = 1,
    page_size: int = 20,
    severity: str | None = None,
    status: str | None = None,
    category: str | None = None,
    search: str | None = None,
    source_filter: str = "all",
    db_path: str | None = None,
) -> PaginatedCallsResponse:
    """Return paginated call summaries matching optional filters."""
    where_clauses: list[str] = []
    params: list[Any] = []

    if source_filter == "live":
        where_clauses.append("is_simulated = 0")
    elif source_filter == "simulated":
        where_clauses.append("is_simulated = 1")

    if severity and severity.upper() in {"LOW", "MEDIUM", "HIGH", "CRITICAL"}:
        where_clauses.append("severity = ?")
        params.append(severity.upper())

    if status == "safe":
        where_clauses.append("is_safe = 1")
    elif status == "unsafe":
        where_clauses.append("is_safe = 0")

    if category:
        where_clauses.append("top_category = ?")
        params.append(category)

    if search and search.strip():
        q = f"%{search.strip()}%"
        where_clauses.append(
            "(call_id LIKE ? OR agent_name LIKE ? OR customer_id LIKE ? OR summary_explanation LIKE ?)"
        )
        params.extend([q, q, q, q])

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
    offset = (page - 1) * page_size

    with db_session(db_path) as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM calls {where_sql}", params).fetchone()[0]
        rows = conn.execute(
            f"""
            SELECT call_id, created_at, agent_name, agent_domain, customer_id,
                   turn_count, is_safe, risk_score, severity, confidence,
                   violation_count, top_category, is_simulated, analysis_ms
            FROM calls
            {where_sql}
            ORDER BY created_at DESC, rowid DESC
            LIMIT ? OFFSET ?
            """,
            [*params, page_size, offset],
        ).fetchall()

    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    return PaginatedCallsResponse(
        items=[_row_to_summary(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def get_dashboard_stats(source_filter: str = "all", db_path: str | None = None) -> DashboardStats:
    """Aggregate KPI counts, category/severity distributions, and recent alerts."""
    where_calls = ""
    where_violations = ""
    if source_filter == "live":
        where_calls = "WHERE is_simulated = 0"
        where_violations = "WHERE is_simulated = 0"
    elif source_filter == "simulated":
        where_calls = "WHERE is_simulated = 1"
        where_violations = "WHERE is_simulated = 1"

    with db_session(db_path) as conn:
        agg = conn.execute(
            f"""
            SELECT
                COUNT(*) AS total_calls,
                COALESCE(SUM(CASE WHEN is_safe = 1 THEN 1 ELSE 0 END), 0) AS safe_calls,
                COALESCE(SUM(CASE WHEN is_safe = 0 THEN 1 ELSE 0 END), 0) AS unsafe_calls,
                COALESCE(SUM(CASE WHEN severity = 'CRITICAL' THEN 1 ELSE 0 END), 0) AS critical_violations,
                COALESCE(AVG(risk_score), 0.0) AS avg_risk_score,
                COALESCE(SUM(CASE WHEN is_simulated = 0 THEN 1 ELSE 0 END), 0) AS live_calls,
                COALESCE(SUM(CASE WHEN is_simulated = 1 THEN 1 ELSE 0 END), 0) AS simulated_calls
            FROM calls
            {where_calls}
            """
        ).fetchone()

        cat_rows = conn.execute(
            f"""
            SELECT category, COUNT(*) AS cnt
            FROM violations
            {where_violations}
            GROUP BY category
            ORDER BY cnt DESC
            """
        ).fetchall()

        sev_rows = conn.execute(
            f"""
            SELECT severity, COUNT(*) AS cnt
            FROM calls
            {where_calls}
            GROUP BY severity
            """
        ).fetchall()

        alert_where = (
            f"{where_calls} AND is_safe = 0" if where_calls else "WHERE is_safe = 0"
        )
        alert_rows = conn.execute(
            f"""
            SELECT call_id, created_at, agent_name, agent_domain, customer_id,
                   turn_count, is_safe, risk_score, severity, confidence,
                   violation_count, top_category, is_simulated, analysis_ms
            FROM calls
            {alert_where}
            ORDER BY created_at DESC, rowid DESC
            LIMIT 8
            """
        ).fetchall()

        sim_row = conn.execute(
            "SELECT * FROM simulation_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()

    total_calls = agg["total_calls"]
    safe_calls = agg["safe_calls"]
    pass_rate = round((safe_calls / total_calls) * 100, 1) if total_calls > 0 else 100.0

    sev_map = {row["severity"]: row["cnt"] for row in sev_rows}
    ordered_severities = [
        SeverityStat(severity=sev, count=sev_map.get(sev, 0))
        for sev in ("LOW", "MEDIUM", "HIGH", "CRITICAL")
    ]

    last_sim = dict(sim_row) if sim_row else None

    return DashboardStats(
        total_calls=total_calls,
        safe_calls=safe_calls,
        unsafe_calls=agg["unsafe_calls"],
        critical_violations=agg["critical_violations"],
        avg_risk_score=round(float(agg["avg_risk_score"]), 1),
        safety_pass_rate=pass_rate,
        live_calls=agg["live_calls"],
        simulated_calls=agg["simulated_calls"],
        category_breakdown=[
            CategoryStat(category=row["category"], count=row["cnt"]) for row in cat_rows
        ],
        severity_breakdown=ordered_severities,
        recent_alerts=[_row_to_summary(row) for row in alert_rows],
        last_simulation=last_sim,
    )


def clear_simulated_calls(db_path: str | None = None) -> int:
    """Remove simulated calls, their violations, and simulation run telemetry."""
    with db_session(db_path) as conn:
        conn.execute("DELETE FROM violations WHERE is_simulated = 1")
        cur = conn.execute("DELETE FROM calls WHERE is_simulated = 1")
        conn.execute("DELETE FROM simulation_runs")
        return cur.rowcount


def iter_calls_for_export(
    source_filter: str = "all", db_path: str | None = None, batch_size: int = 1000
) -> Iterator[list[sqlite3.Row]]:
    """Stream call summaries in bounded batches for memory-safe CSV export."""
    where_sql = ""
    if source_filter == "live":
        where_sql = "WHERE is_simulated = 0"
    elif source_filter == "simulated":
        where_sql = "WHERE is_simulated = 1"

    conn = get_connection(db_path)
    try:
        cur = conn.execute(
            f"""
            SELECT call_id, created_at, agent_name, agent_domain, customer_id,
                   turn_count, is_safe, risk_score, severity, confidence,
                   violation_count, top_category, is_simulated, summary_explanation
            FROM calls
            {where_sql}
            ORDER BY created_at DESC, rowid DESC
            """
        )
        while True:
            chunk = cur.fetchmany(batch_size)
            if not chunk:
                break
            yield chunk
    finally:
        conn.close()


def count_total_calls(db_path: str | None = None) -> int:
    with db_session(db_path) as conn:
        return int(conn.execute("SELECT COUNT(*) FROM calls").fetchone()[0])
