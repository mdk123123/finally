"""SQLite access: schema, lazy initialisation and seed data."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

USER_ID = "default"
STARTING_CASH = 10000.0
DEFAULT_TICKERS = ["AAPL", "GOOGL", "MSFT", "AMZN", "TSLA", "NVDA", "META", "JPM", "V", "NFLX"]

_SCHEMA = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect(path: str | Path) -> sqlite3.Connection:
    """Open a connection (autocommit off-by-default semantics replaced by explicit txns)."""
    conn = sqlite3.connect(str(path), timeout=10, isolation_level=None)  # we manage BEGIN/COMMIT
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db(path: str | Path) -> None:
    """Create tables and seed default data if missing. Idempotent."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        conn.executescript(_SCHEMA)
        conn.execute("BEGIN")
        ts = now_iso()
        if conn.execute("SELECT 1 FROM users_profile WHERE id=?", (USER_ID,)).fetchone() is None:
            conn.execute(
                "INSERT INTO users_profile (id, cash_balance, created_at) VALUES (?,?,?)",
                (USER_ID, STARTING_CASH, ts),
            )
            conn.executemany(
                "INSERT OR IGNORE INTO watchlist (user_id, ticker, added_at) VALUES (?,?,?)",
                [(USER_ID, t, ts) for t in DEFAULT_TICKERS],
            )
            conn.execute(
                "INSERT INTO portfolio_snapshots (user_id, total_value, recorded_at) VALUES (?,?,?)",
                (USER_ID, STARTING_CASH, ts),
            )
        conn.execute("COMMIT")
    finally:
        conn.close()
