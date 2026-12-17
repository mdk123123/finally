"""Watchlist operations."""

from __future__ import annotations

from ..db import USER_ID, now_iso
from ..errors import UnknownTicker, ValidationError
from ..state import MAX_WATCHLIST, AppState, normalize_ticker


def _entry(state: AppState, ticker: str) -> dict:
    u = state.cache.get(ticker)
    if u is None:
        return {
            "ticker": ticker,
            "price": None,
            "previous_price": None,
            "reference_price": None,
            "change_pct": None,
        }
    return {
        "ticker": ticker,
        "price": u.price,
        "previous_price": u.previous_price,
        "reference_price": u.ref_price,
        "change_pct": u.change_pct,
    }


def list_watchlist(state: AppState) -> dict:
    conn = state.conn()
    try:
        rows = conn.execute(
            "SELECT ticker FROM watchlist WHERE user_id=? ORDER BY added_at, ticker", (USER_ID,)
        ).fetchall()
    finally:
        conn.close()
    return {"watchlist": [_entry(state, r["ticker"]) for r in rows]}


async def add_ticker(state: AppState, raw: object) -> dict:
    ticker = normalize_ticker(raw)
    async with state.trade_lock:  # serializes the 50-cap check and subscription changes
        return await _add_locked(state, ticker)


async def _add_locked(state: AppState, ticker: str) -> dict:
    conn = state.conn()
    try:
        exists = conn.execute(
            "SELECT 1 FROM watchlist WHERE user_id=? AND ticker=?", (USER_ID, ticker)
        ).fetchone()
        count = conn.execute(
            "SELECT COUNT(*) c FROM watchlist WHERE user_id=?", (USER_ID,)
        ).fetchone()["c"]
        if exists:
            return _entry(state, ticker)
        if count >= MAX_WATCHLIST:
            raise ValidationError(f"Watchlist is full (max {MAX_WATCHLIST} tickers)")
        await state.ensure_priced(ticker)
        conn.execute(
            "INSERT OR IGNORE INTO watchlist (user_id, ticker, added_at) VALUES (?,?,?)",
            (USER_ID, ticker, now_iso()),
        )
    finally:
        conn.close()
    return _entry(state, ticker)


async def remove_ticker(state: AppState, raw: object) -> dict:
    ticker = normalize_ticker(raw)
    async with state.trade_lock:  # vs concurrent trades: keep open positions subscribed
        return await _remove_locked(state, ticker)


async def _remove_locked(state: AppState, ticker: str) -> dict:
    conn = state.conn()
    try:
        cur = conn.execute(
            "DELETE FROM watchlist WHERE user_id=? AND ticker=?", (USER_ID, ticker)
        )
        if cur.rowcount == 0:
            raise UnknownTicker(f"{ticker} is not in the watchlist")
        held = conn.execute(
            "SELECT 1 FROM positions WHERE user_id=? AND ticker=?", (USER_ID, ticker)
        ).fetchone()
    finally:
        conn.close()
    if not held:  # keep live prices for open positions
        await state.source.remove_ticker(ticker)
    return {"removed": ticker}
