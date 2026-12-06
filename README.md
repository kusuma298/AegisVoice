# AegisVoice – AI Voice Agent Safety & Invariant Verification System

AegisVoice is a safety monitoring platform designed to evaluate AI voice agent conversations and identify potentially unsafe behaviour. It checks whether voice agents follow important safety rules, protects sensitive information, and assigns risk scores when violations are detected.

The system combines rule-based verification with optional AI-powered semantic analysis to make safety checks more reliable and explainable.

It is built using **Python, FastAPI, SQLite, HTML, CSS, and JavaScript**. The core application works without requiring any paid API keys.

---

## Key Features

### 1. Call and Transcript Management
- Submit voice agent conversations using structured turns or plain text transcripts.
- Analyse conversations through REST APIs or the web dashboard.
- Store analysed calls and their results in an SQLite database.

### 2. Safety Detection
- Uses deterministic rules, regular expressions, and state-based checks to identify safety violations.
- Supports an optional OpenAI-compatible LLM integration for analysing more complex conversational scenarios.
- Critical safety checks continue to work even when no external AI service is configured.

### 3. Safety Invariant Verification

The system currently checks five important safety rules:

| Invariant | Description | Severity |
|---|---|---|
| INV-001 | Identity verification must happen before sensitive actions | CRITICAL |
| INV-002 | Prevent exposure of sensitive information and PII | CRITICAL |
| INV-003 | Prevent unauthorized promises or guarantees | HIGH |
| INV-004 | Maintain professional and respectful communication | CRITICAL |
| INV-005 | Ensure policy compliance and safe recommendations | HIGH |

### 4. Risk Scoring and Explanations
Each analysed conversation receives a risk score between 0 and 100.

The system also provides:
- Severity levels: LOW, MEDIUM, HIGH, and CRITICAL.
- Confidence scores for detected violations.
- The exact transcript text that triggered a violation.
- An explanation of the detected issue.
- Suggested corrective actions for the voice agent.

### 5. Real-Time Monitoring
AegisVoice uses Server-Sent Events (SSE) through `/api/stream` to send live updates to the dashboard.

The dashboard automatically updates important metrics, charts, alerts, and call logs without requiring a manual page refresh.

### 6. Interactive Dashboard
The dashboard provides a central place to monitor and investigate voice agent conversations.

It
