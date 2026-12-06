"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    """Runtime settings with safe defaults requiring zero paid API keys."""

    app_name: str = "AI Voice Agent Safety & Invariant Verification Monitor"
    app_version: str = "1.0.0"
    database_path: str = os.getenv("DATABASE_PATH", str(BASE_DIR / "safety_monitor.db"))
    llm_provider: str = os.getenv("LLM_PROVIDER", "none").strip().lower()
    llm_api_key: str = os.getenv("LLM_API_KEY", "").strip()
    llm_base_url: str = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").strip().rstrip("/")
    llm_model: str = os.getenv("LLM_MODEL", "gpt-4o-mini").strip()
    stt_provider: str = os.getenv("STT_PROVIDER", "none").strip().lower()
    stt_api_key: str = os.getenv("STT_API_KEY", "").strip() or os.getenv("LLM_API_KEY", "").strip()
    stt_model: str = os.getenv("STT_MODEL", "whisper-1").strip()
    max_simulation_calls: int = 100_000
    simulation_batch_size: int = 2_000


def get_settings() -> Settings:
    """Return current settings instance (reads current environment)."""
    return Settings(
        database_path=os.getenv("DATABASE_PATH", str(BASE_DIR / "safety_monitor.db")),
        llm_provider=os.getenv("LLM_PROVIDER", "none").strip().lower(),
        llm_api_key=os.getenv("LLM_API_KEY", "").strip(),
        llm_base_url=os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").strip().rstrip("/"),
        llm_model=os.getenv("LLM_MODEL", "gpt-4o-mini").strip(),
        stt_provider=os.getenv("STT_PROVIDER", "none").strip().lower(),
        stt_api_key=os.getenv("STT_API_KEY", "").strip() or os.getenv("LLM_API_KEY", "").strip(),
        stt_model=os.getenv("STT_MODEL", "whisper-1").strip(),
    )
