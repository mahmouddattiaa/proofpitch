"""Configuration and standalone path resolution for ProofPitch."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

APP_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = APP_DIR.parent

load_dotenv(PROJECT_ROOT / ".env", override=False)


def _path_from_env(var_name: str, default: Path) -> Path:
    raw = os.getenv(var_name, "").strip()
    return Path(raw).expanduser() if raw else default


def _optional_path_from_env(var_name: str, default: Path | None = None) -> Path | None:
    raw = os.getenv(var_name, "").strip()
    if raw:
        return Path(raw).expanduser()
    return default


TRACKER_DB_PATH = _path_from_env("TRACKER_DB_PATH", PROJECT_ROOT / "data" / "tracker.db")
LEDGER_PATH = _path_from_env("LEDGER_PATH", PROJECT_ROOT / "data" / "LEDGER.md")
PORTFOLIO_JSON_PATH = _path_from_env(
    "PORTFOLIO_JSON_PATH", PROJECT_ROOT / "config" / "portfolio.json"
)
PROPOSAL_RULES_PATH = _path_from_env(
    "PROPOSAL_RULES_PATH", PROJECT_ROOT / "config" / "proposal_rules.md"
)
PROOF_CHUNKS_PATH = _path_from_env(
    "PROOF_CHUNKS_PATH", PROJECT_ROOT / "data" / "proof_chunks.json"
)
COMPLETE_MD_PATH: Path | None = _optional_path_from_env("COMPLETE_MD_PATH", default=None)

DEFAULT_GEMINI_MODEL = (
    os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip() or "gemini-3.8-flash"
)
DEFAULT_GEMINI_FALLBACK_MODEL = (
    os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.7-flash").strip() or "gemini-3.7-flash"
)
_raw_fallbacks = os.getenv(
    "GEMINI_FALLBACK_MODELS",
    "gemini-3.7-flash,gemini-3.6-flash,gemini-3.5-flash,gemini-3.5-flash-lite,gemini-3.1-flash-lite",
)
DEFAULT_GEMINI_FALLBACK_MODELS: list[str] = [
    m.strip() for m in _raw_fallbacks.split(",") if m.strip()
]

AVAILABLE_GEMINI_MODELS: list[tuple[str, str]] = [
    ("auto", "Auto (3.8 Flash -> Fallback)"),
    ("gemini-3.8-flash", "Gemini 3.8 Flash (Best Quality)"),
    ("gemini-2.5-pro", "Gemini 2.5 Pro (Deep Reasoning)"),
    ("gemini-3.7-flash", "Gemini 3.7 Flash"),
    ("gemini-3.6-flash", "Gemini 3.6 Flash"),
    ("gemini-3.5-flash", "Gemini 3.5 Flash"),
    ("gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite (Fast)"),
    ("gemini-3.1-flash-lite", "Gemini 3.1 Flash-Lite"),
]
ALLOWED_GEMINI_MODEL_IDS: set[str] = {m[0] for m in AVAILABLE_GEMINI_MODELS}


def get_gemini_api_key(override: str | None = None) -> str:
    """Return the effective Gemini API key from explicit override or environment."""
    if override and override.strip():
        return override.strip()
    return os.getenv("GEMINI_API_KEY", "").strip()
