"""Portfolio valuation and trade execution."""

from __future__ import annotations

import math

from ..db import STARTING_CASH, USER_ID, now_iso
from ..errors import AppError, InsufficientCash, InsufficientShares, ValidationError
from ..state import AppState, normalize_ticker

EPS = 1e-9


def round_quantity(raw: object) -> float:
    """Validate and round a share quantity to the nearest tenth (0.1)."""
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw):
        raise ValidationError("quantity must be a number")
    if raw <= 0:
        raise ValidationError("quantity must be greater than 0")
    qty = round(raw * 10) / 10
    if qty <= 0:
        raise ValidationError("quantity must be at least 0.1 share (rounded to the nearest 0.1)")
    return qty


def build_portfolio(state: AppState, conn=None) -> dict:
    """Current positions, cash, total value and unrealized P&L (vs the $10,000 start)."""
    own = conn is None
    conn = conn or state.conn()
    try:
        cash = conn.execute(
            "SELECT cash_balance FROM users_profile WHERE id=?", (USER_ID,)
        ).fetchone()["cash_balance"]
        rows = conn.execute(
            "SELECT ticker, quantity, avg_cost FROM positions WHERE user_id=? ORDER BY ticker",
            (USER_ID,),
        ).fetchall()
    finally:
        if own:
            conn.close()

    positions = []
    holdings_value = 0.0
    for r in rows:
        price = state.cache.get_price(r["ticker"])
        if price is None:
            price = r["avg_cost"]
        qty, avg = r["quantity"], r["avg_cost"]
        mv = qty * price
        pnl = mv - qty * avg
        cost = qty * avg
        holdings_value += mv
        positions.append(
            {
                "ticker": r["ticker"],
                "quantity": round(qty, 4),
                "avg_cost": round(avg, 4),
                "current_price": round(price, 2),
                "market_value": round(mv, 2),
                "unrealized_pnl": round(pnl, 2),
                "unrealized_pnl_pct": round(pnl / cost * 100, 2) if cost else 0.0,
            }
        )
    total = cash + holdings_value
    pnl = total - STARTING_CASH
    return {
        "cash_balance": round(cash, 2),
        "total_value": round(total, 2),
        "total_pnl": round(pnl, 2),
        "total_pnl_pct": round(pnl / STARTING_CASH * 100, 2),
        "positions": positions,
    }


def record_snapshot(state: AppState, conn=None) -> None:
    own = conn is None
    conn = conn or state.conn()
    try:
        total = build_portfolio(state, conn)["total_value"]
        conn.execute(
            "INSERT INTO portfolio_snapshots (user_id, total_value, recorded_at) VALUES (?,?,?)",
            (USER_ID, total, now_iso()),
        )
    finally:
        if own:
            conn.close()


def get_history(state: AppState, limit: int = 1000) -> dict:
    conn = state.conn()
    try:
        rows = conn.execute(
            "SELECT total_value, recorded_at FROM ("
            " SELECT id, total_value, recorded_at FROM portfolio_snapshots"
            " WHERE user_id=? ORDER BY id DESC LIMIT ?) ORDER BY id ASC",
            (USER_ID, limit),
        ).fetchall()
    finally:
        conn.close()
    return {"snapshots": [{"total_value": r["total_value"], "recorded_at": r["recorded_at"]} for r in rows]}


async def execute_trade(state: AppState, ticker: object, quantity: object, side: object) -> dict:
    """The single trade-execution path (manual and LLM). Serialized by one asyncio lock
    and wrapped in a SQLite transaction."""
    ticker = normalize_ticker(ticker)
    if side not in ("buy", "sell"):
        raise ValidationError("side must be 'buy' or 'sell'")
    qty = round_quantity(quantity)

    async with state.trade_lock:
        try:
            await state.ensure_priced(ticker)
            price = state.cache.get_price(ticker)
            executed_at = now_iso()
            conn = state.conn()
            try:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    cash = conn.execute(
                        "SELECT cash_balance FROM users_profile WHERE id=?", (USER_ID,)
                    ).fetchone()["cash_balance"]
                    pos = conn.execute(
                        "SELECT quantity, avg_cost FROM positions WHERE user_id=? AND ticker=?",
                        (USER_ID, ticker),
                    ).fetchone()
                    cost = round(qty * price, 2)

                    if side == "buy":
                        if cost > cash + EPS:
                            raise InsufficientCash(
                                f"Insufficient cash: need ${cost:,.2f}, have ${cash:,.2f}"
                            )
                        if pos:
                            new_qty = pos["quantity"] + qty
                            new_avg = (pos["quantity"] * pos["avg_cost"] + qty * price) / new_qty
                            conn.execute(
                                "UPDATE positions SET quantity=?, avg_cost=?, updated_at=? "
                                "WHERE user_id=? AND ticker=?",
                                (new_qty, new_avg, executed_at, USER_ID, ticker),
                            )
                        else:
                            conn.execute(
                                "INSERT INTO positions (user_id, ticker, quantity, avg_cost, updated_at)"
                                " VALUES (?,?,?,?,?)",
                                (USER_ID, ticker, qty, price, executed_at),
                            )
                        new_cash = round(cash - cost, 2)
                    else:
                        held = pos["quantity"] if pos else 0.0
                        if qty > held + EPS:
                            raise InsufficientShares(
                                f"Insufficient shares: trying to sell {qty:g} {ticker}, hold {held:g}"
                            )
                        remaining = held - qty
                        if remaining < 0.05:  # below the 0.1 granularity => fully sold
                            conn.execute(
                                "DELETE FROM positions WHERE user_id=? AND ticker=?", (USER_ID, ticker)
                            )
                        else:
                            conn.execute(
                                "UPDATE positions SET quantity=?, updated_at=? "
                                "WHERE user_id=? AND ticker=?",
                                (round(remaining, 6), executed_at, USER_ID, ticker),
                            )
                        new_cash = round(cash + cost, 2)

                    conn.execute(
                        "UPDATE users_profile SET cash_balance=? WHERE id=?", (new_cash, USER_ID)
                    )
                    conn.execute(
                        "INSERT INTO trades (user_id, ticker, side, quantity, price, executed_at)"
                        " VALUES (?,?,?,?,?,?)",
                        (USER_ID, ticker, side, qty, price, executed_at),
                    )
                    record_snapshot(state, conn)  # same transaction, after the trade
                    conn.execute("COMMIT")
                except BaseException:
                    conn.execute("ROLLBACK")
                    raise
                portfolio = build_portfolio(state, conn)
            finally:
                conn.close()
        except AppError:
            # a rejected trade must not leave a speculative subscription behind
            if ticker not in state.tracked_tickers():
                await state.source.remove_ticker(ticker)
            raise
        if side == "sell" and ticker not in state.tracked_tickers():
            await state.source.remove_ticker(ticker)  # no longer watched or held

    return {
        "trade": {
            "ticker": ticker,
            "side": side,
            "quantity": qty,
            "price": price,
            "executed_at": executed_at,
        },
        "portfolio": portfolio,
    }
