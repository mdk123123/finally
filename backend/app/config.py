"""Runtime configuration (environment-driven)."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent

# Local (non-Docker) development: load .env from the project root. In Docker there
# is no .env file and variables come from `--env-file`; load_dotenv is then a no-op.
load_dotenv(PROJECT_ROOT / ".env", override=False)


def db_path() -> Path:
    """SQLite file location. DB_PATH overrides (Docker: /app/db/finally.db)."""
    return Path(os.environ.get("DB_PATH") or PROJECT_ROOT / "db" / "finally.db")


def static_dir() -> Path:
    """Directory holding the Next.js static export. STATIC_DIR overrides."""
    env = os.environ.get("STATIC_DIR")
    if env:
        return Path(env)
    for candidate in (BACKEND_DIR / "static", PROJECT_ROOT / "frontend" / "out"):
        if candidate.is_dir():
            return candidate
    return BACKEND_DIR / "static"


def llm_mock() -> bool:
    return os.environ.get("LLM_MOCK", "").strip().lower() in ("1", "true", "yes")


def sim_seed() -> int | None:
    raw = os.environ.get("SIM_SEED", "").strip()
    try:
        return int(raw) if raw else None
    except ValueError:
        return None
