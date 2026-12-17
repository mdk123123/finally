"""Fixtures for API/service tests: an isolated app with a deterministic price source."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.market import MarketDataSource, PriceCache

PRICES = {"AAPL": 100.0, "GOOGL": 200.0, "MSFT": 300.0, "AMZN": 50.0, "TSLA": 250.0,
          "NVDA": 120.0, "META": 400.0, "JPM": 150.0, "V": 270.0, "NFLX": 600.0, "PYPL": 60.0}


class FakeSource(MarketDataSource):
    """Static-price source; only tickers in PRICES are 'known'."""

    def __init__(self, cache: PriceCache) -> None:
        self.cache = cache
        self.tickers: list[str] = []

    async def start(self, tickers):
        for t in tickers:
            await self.add_ticker(t)

    async def stop(self):
        pass

    async def add_ticker(self, ticker):
        if ticker not in self.tickers:
            self.tickers.append(ticker)
        if ticker in PRICES:
            self.cache.update(ticker, PRICES[ticker])

    async def remove_ticker(self, ticker):
        if ticker in self.tickers:
            self.tickers.remove(ticker)
        self.cache.remove(ticker)

    def get_tickers(self):
        return list(self.tickers)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_MOCK", "true")
    app = create_app(db_path=tmp_path / "t.db", source_factory=FakeSource, static_path=tmp_path / "none")
    with TestClient(app) as c:
        c.state = app.state.app_state
        yield c
