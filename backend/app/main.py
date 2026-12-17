"""FastAPI application: REST API, SSE stream and static frontend."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path

import numpy as np
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import config
from .db import init_db
from .errors import AppError
from .market import MarketDataSource, PriceCache, create_market_data_source, create_stream_router
from .services import chat, portfolio, watchlist
from .state import AppState

logger = logging.getLogger("finally")

SNAPSHOT_INTERVAL = 30.0


class TradeRequest(BaseModel):
    ticker: str
    quantity: float
    side: str


class WatchlistRequest(BaseModel):
    ticker: str


class ChatRequest(BaseModel):
    message: str


async def _snapshot_loop(state: AppState, interval: float) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            async with state.trade_lock:
                portfolio.record_snapshot(state)
        except Exception:
            logger.exception("Snapshot failed")


def error_response(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": code, "message": message})


def create_app(
    db_path: Path | str | None = None,
    source_factory: Callable[[PriceCache], MarketDataSource] | None = None,
    snapshot_interval: float = SNAPSHOT_INTERVAL,
    static_path: Path | str | None = None,
) -> FastAPI:
    cache = PriceCache()
    path = Path(db_path) if db_path else config.db_path()
    factory = source_factory or create_market_data_source
    holder: dict[str, AppState] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        seed = config.sim_seed()
        if seed is not None:
            random.seed(seed)
            np.random.seed(seed)
        init_db(path)
        state = AppState(path, cache, factory(cache))
        holder["state"] = state
        app.state.app_state = state
        await state.source.start(sorted(state.tracked_tickers()))
        task = asyncio.create_task(_snapshot_loop(state, snapshot_interval))
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            await state.source.stop()

    app = FastAPI(title="FinAlly", lifespan=lifespan)

    def st() -> AppState:
        return holder["state"]

    # --- error shapes ---
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError):
        return error_response(exc.status_code, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        detail = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'][1:])}: {e['msg']}" for e in exc.errors()
        )
        return error_response(400, "validation_error", detail or "Invalid request")

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException):
        code = "not_found" if exc.status_code == 404 else "http_error"
        return error_response(exc.status_code, code, str(exc.detail))

    # --- routes ---
    @app.get("/api/health")
    async def health():
        return {"status": "ok"}

    @app.get("/api/portfolio")
    async def get_portfolio():
        return portfolio.build_portfolio(st())

    @app.post("/api/portfolio/trade")
    async def trade(req: TradeRequest):
        return await portfolio.execute_trade(st(), req.ticker, req.quantity, req.side)

    @app.get("/api/portfolio/history")
    async def history():
        return portfolio.get_history(st())

    @app.get("/api/watchlist")
    async def get_watchlist():
        return watchlist.list_watchlist(st())

    @app.post("/api/watchlist")
    async def add_watchlist(req: WatchlistRequest):
        return await watchlist.add_ticker(st(), req.ticker)

    @app.delete("/api/watchlist/{ticker}")
    async def remove_watchlist(ticker: str):
        return await watchlist.remove_ticker(st(), ticker)

    @app.post("/api/chat")
    async def post_chat(req: ChatRequest):
        return await chat.handle_chat(st(), req.message)

    @app.get("/api/chat/history")
    async def chat_history():
        return chat.get_history(st())

    app.include_router(create_stream_router(cache))

    # --- static frontend (must be last) ---
    sdir = Path(static_path) if static_path else config.static_dir()
    if sdir.is_dir():
        app.mount("/", StaticFiles(directory=sdir, html=True), name="static")
    else:
        logger.warning("Static dir %s not found; frontend not served", sdir)

    return app


app = create_app()
