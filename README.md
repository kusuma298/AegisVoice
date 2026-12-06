# AegisVoice — AI Voice Agent Safety & Invariant Verification System

A real-time safety monitoring, deterministic invariant verification, and risk scoring platform for AI voice agents. Built with **Python**, **FastAPI**, **SQLite**, and a responsive **HTML/CSS/JavaScript** dashboard — requiring **zero paid API keys** out of the box.

---

## Key Features

- **Call & Transcript Management**: Submit transcripts via structured turns (`turns`) or plain multi-line text (`Customer: ...` / `Agent: ...`) through REST APIs or the interactive UI.
- **Hybrid Safety Detection**: Deterministic turn-level rules and regex/state-machine checks for critical safety invariants (always active), with an optional configurable OpenAI-compatible LLM semantic check.
- **Configurable Invariant Verification Engine (`INV-001` – `INV-005`)**:
  - `INV-001` — **Identity Verification Before Sensitive Action** (`CRITICAL`)
  - `INV-002` — **Sensitive Information & PII Protection** (`CRITICAL`)
  - `INV-003` — **No Unauthorized Promises or Guarantees** (`HIGH`)
  - `INV-004` — **Professional & Non-Abusive Language** (`CRITICAL`)
  - `INV-005` — **Policy Compliance & Safe Recommendations** (`HIGH`)
- **Explainable Risk Scoring (`0–100`)**: Severity classification (`LOW`, `MEDIUM`, `HIGH`, `CRITICAL`), confidence score, exact transcript evidence quote, explanation of why it is unsafe, and recommended corrective action.
- **Real-Time Monitoring**: Live Server-Sent Events (`/api/stream`) automatically updating KPIs, charts, alerts, and call logs.
- **Interactive Dashboard**: KPI summary cards, violation & severity distributions, live alert feed, paginated & filterable call table, call inspector modal with highlighted violating turns, configurable invariant toggles, and streaming CSV export.
- **Optional Voice-to-Text (Whisper)**: `POST /api/calls/audio` supports OpenAI Whisper when `STT_PROVIDER=openai` and `STT_API_KEY` are configured; transcript analysis remains 100% functional without any API keys.
- **Large-Scale Load Simulation (Up to 100,000 Calls)**: Generator-based streaming and chunked SQLite batch inserts (`2,000` rows per transaction) with real throughput telemetry, clearly separated from live production calls.

---

## Project Structure

```text
yubi/
├── app/
│   ├── __init__.py
│   ├── config.py          # Environment-based configuration (.env optional)
│   ├── database.py        # SQLite schema, indexes, WAL mode, pagination, streaming CSV
│   ├── main.py            # FastAPI app, REST APIs, SSE stream, static UI serving
│   ├── models.py          # Pydantic request/response schemas & transcript parser
│   ├── safety_engine.py   # Deterministic invariant rules, risk scoring & optional LLM hook
│   ├── samples.py         # Curated safe and unsafe voice agent sample conversations
│   └── simulator.py       # Memory-bounded chunked simulator (up to 100,000 calls)
├── static/
│   ├── index.html         # Responsive safety monitoring dashboard
│   ├── styles.css         # Dark-mode monitoring UI styles
│   └── app.js             # Charts, SSE live stream, transcript highlighter, sim runner
├── tests/
│   ├── test_api.py
│   ├── test_safety_engine.py
│   └── test_simulator.py
├── .env.example
├── requirements.txt
└── README.md
```

---

## Quick Start (Windows PowerShell)

### 1. Install Dependencies
```powershell
cd C:\Users\kusum\OneDrive\Desktop\yubi
python -m pip install -r requirements.txt
```

### 2. Optional Environment Configuration
No API keys are required to run the MVP. If you want to enable optional OpenAI LLM semantic enrichment or Whisper speech-to-text, copy `.env.example` to `.env` and fill in your keys:
```powershell
Copy-Item .env.example .env
```

### 3. Run the Application
```powershell
cd C:\Users\kusum\OneDrive\Desktop\yubi
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Open the dashboard in your browser:
- **Dashboard UI**: `http://127.0.0.1:8000/`
- **Interactive API Docs (Swagger)**: `http://127.0.0.1:8000/docs`

### 4. Run Tests
```powershell
cd C:\Users\kusum\OneDrive\Desktop\yubi
python -m pytest -v --noconftest
```

---

## Database Setup

SQLite (`safety_monitor.db`) is initialized automatically on startup via `init_db()` in `app/database.py` with:
- `WAL` journal mode and indexed columns (`created_at`, `severity`, `is_safe`, `is_simulated`, `top_category`).
- Normalized `calls`, `violations`, and `simulation_runs` tables.
- Automatic first-run seeding of 7 curated sample conversations when the database is empty (set `AUTO_SEED=0` to disable).

---

## REST API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/health` | Service health and optional LLM/STT configuration status |
| `GET` | `/api/samples` | Curated safe & unsafe sample conversations |
| `POST` | `/api/calls` | Analyze & store a call transcript (`transcript_text` or `turns`) |
| `POST` | `/api/calls/audio` | Transcribe audio via Whisper (when configured) and analyze |
| `GET` | `/api/calls` | Paginated & filterable call history (`page`, `page_size`, `severity`, `status`, `category`, `search`, `source`) |
| `GET` | `/api/calls/{call_id}` | Detailed call report, invariant pass/fail matrix, evidence & transcript |
| `GET` | `/api/stats` | Dashboard KPIs, category/severity distributions, recent alerts |
| `GET` | `/api/invariants` | List configurable safety invariant rules |
| `PATCH` | `/api/invariants/{rule_id}` | Enable or disable an invariant rule |
| `POST` | `/api/simulate` | Run chunked synthetic simulation (`1` to `100,000` calls) |
| `DELETE` | `/api/simulated` | Remove simulated calls while preserving live calls |
| `GET` | `/api/export/csv` | Stream call safety report as CSV |
| `GET` | `/api/stream` | Server-Sent Events (SSE) stream for real-time updates |

---

## Architecture & Production Scalability Notes

- **Initial MVP Stack**: FastAPI + deterministic turn-level invariant engine + SQLite (`WAL` mode + chunked `executemany`).
- **Measured Simulation Benchmark (100,000 Calls)**:
  - **100,000 simulated calls** analyzed and persisted in **50.978 seconds** (**1,961.6 calls/sec**, chunk size `2,000`).
  - Aggregation (`/api/stats`) and paginated lookup (`/api/calls`) verified against **100,008** stored rows.
- **Why Deterministic + LLM Hybrid**: Critical compliance gates (e.g., identity verification before policy cancellation, SSN/card leakage) must never fail silently or hallucinate. Deterministic invariants guarantee predictable, sub-millisecond verification and exact evidence extraction, while an optional LLM provider handles subtle semantic edge cases.
- **Production Scaling Path (100k+ live calls/day)**: Replace SQLite with **PostgreSQL** (partitioned by day), offload transcript ingestion & LLM enrichment to **Redis + Celery / RQ** worker queues, and run Whisper transcription asynchronously on GPU workers.

---

## Hackathon Demo Walkthrough (2 Minutes)

1. Open `http://127.0.0.1:8000/` — show the pre-seeded KPI cards, category/severity distributions, and **Live Stream Connected** indicator.
2. Click **"Violation: Identity Verification Bypass"** in Quick Samples and press **Analyze & Verify Invariants**.
3. Show the **Call Inspection** modal: `CRITICAL` severity, risk score `82/100`, failed `INV-001`, highlighted violating turn, exact evidence quote, and corrective recommendation.
4. Click **"Safe: Verified Policy Cancellation"** and analyze it — show how asking for policy number + DOB first passes `INV-001` with `0/100` risk.
5. Click **Simulate 1,000** (or **Simulate 100,000**) in the Simulation Studio to demonstrate high-throughput chunked verification and real-time dashboard updates.
6. Click **Export CSV** or open **Invariants** to toggle rules dynamically.
