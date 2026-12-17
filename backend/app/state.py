"""Shared application state: DB path, price cache, market data source, trade lock."""

from __future__ import annotations

import asyncio
import re
import sqlite3
from pathlib import Path

from .db import USER_ID, connect
from .errors import UnknownTicker, ValidationError
from .market import MarketDataSource, PriceCache

TICKER_RE = re.compile(r"^[A-Z][A-Z.]{0,4}$")
MAX_WATCHLIST = 50


def normalize_ticker(raw: object) -> str:
    """Trim, uppercase and validate a ticker symbol."""
    if not isinstance(raw, str):
        raise ValidationError("ticker must be a string")
    ticker = raw.strip().upper()
    if not TICKER_RE.match(ticker):
        raise ValidationError(f"Invalid ticker '{raw}': must match ^[A-Z][A-Z.]{{0,4}}$")
    return ticker


class AppState:
    def __init__(self, db_path: Path, cache: PriceCache, source: MarketDataSource) -> None:
        self.db_path = Path(db_path)
        self.cache = cache
        self.source = source
        self.trade_lock = asyncio.Lock()

    def conn(self) -> sqlite3.Connection:
        return connect(self.db_path)

    def tracked_tickers(self) -> set[str]:
        """Union of watchlist and open positions."""
        conn = self.conn()
        try:
            rows = conn.execute(
                "SELECT ticker FROM watchlist WHERE user_id=? "
                "UNION SELECT ticker FROM positions WHERE user_id=?",
                (USER_ID, USER_ID),
            ).fetchall()
        finally:
            conn.close()
        return {r["ticker"] for r in rows}

    async def ensure_priced(self, ticker: str) -> None:
        """Make sure a ticker is tracked and has a cached price, else raise UnknownTicker."""
        if self.cache.get_price(ticker) is not None:
            return
        await self.source.add_ticker(ticker)
        fetch_one = getattr(self.source, "fetch_one", None)
        if self.cache.get_price(ticker) is None and fetch_one is not None:
            await fetch_one(ticker)
        if self.cache.get_price(ticker) is None:
            if ticker not in self.tracked_tickers():
                await self.source.remove_ticker(ticker)
            raise UnknownTicker(f"Unknown ticker '{ticker}': no price available")
