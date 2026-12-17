"""Chat orchestration: context -> LLM -> auto-execute actions -> persist."""

from __future__ import annotations

import json
import logging

from .. import config
from ..db import USER_ID, now_iso
from ..errors import AppError
from ..state import AppState
from . import llm, portfolio, watchlist

logger = logging.getLogger(__name__)

MAX_ACTIONS = 10
HISTORY_LIMIT = 20
NO_KEY_MESSAGE = (
    "No API key configured: set OPENROUTER_API_KEY in your .env file to enable the AI assistant."
)
FAILURE_MESSAGE = "I couldn't process that response, please try again."
UPSTREAM_MESSAGE = "The AI service is currently unavailable, please try again in a moment."


def _load_history(state: AppState) -> list[dict]:
    conn = state.conn()
    try:
        rows = conn.execute(
            "SELECT role, content FROM (SELECT id, role, content FROM chat_messages"
            " WHERE user_id=? ORDER BY id DESC LIMIT ?) ORDER BY id ASC",
            (USER_ID, HISTORY_LIMIT),
        ).fetchall()
    finally:
        conn.close()
    return [{"role": r["role"], "content": r["content"]} for r in rows]


def _save(state: AppState, role: str, content: str, actions: dict | None = None) -> None:
    conn = state.conn()
    try:
        conn.execute(
            "INSERT INTO chat_messages (user_id, role, content, actions, created_at)"
            " VALUES (?,?,?,?,?)",
            (USER_ID, role, content, json.dumps(actions) if actions is not None else None, now_iso()),
        )
    finally:
        conn.close()


def get_history(state: AppState) -> dict:
    conn = state.conn()
    try:
        rows = conn.execute(
            "SELECT role, content, actions, created_at FROM chat_messages"
            " WHERE user_id=? ORDER BY id ASC",
            (USER_ID,),
        ).fetchall()
    finally:
        conn.close()
    return {
        "messages": [
            {
                "role": r["role"],
                "content": r["content"],
                "actions": json.loads(r["actions"]) if r["actions"] else None,
                "created_at": r["created_at"],
            }
            for r in rows
        ]
    }


def _context(state: AppState) -> dict:
    pf = portfolio.build_portfolio(state)
    return {"portfolio": pf, "watchlist": watchlist.list_watchlist(state)["watchlist"]}


async def _execute_actions(state: AppState, resp: llm.LLMResponse) -> tuple[list, list, list[str]]:
    trades_out: list[dict] = []
    wl_out: list[dict] = []
    notes: list[str] = []
    budget = MAX_ACTIONS

    for t in resp.trades:
        entry = {"ticker": t.ticker.strip().upper(), "side": t.side, "quantity": t.quantity}
        if budget <= 0:
            entry["status"] = "skipped"
            trades_out.append(entry)
            notes.append(f"skipped {t.side} {t.quantity:g} {entry['ticker']} (too many actions)")
            continue
        budget -= 1
        try:
            result = await portfolio.execute_trade(state, t.ticker, t.quantity, t.side)
            tr = result["trade"]
            entry.update(status="executed", price=tr["price"], quantity=tr["quantity"])
        except AppError as e:
            entry.update(status="failed", error=e.code)
            notes.append(f"could not {t.side} {t.quantity:g} {entry['ticker']} — {e.code.replace('_', ' ')}")
        trades_out.append(entry)

    for w in resp.watchlist_changes:
        entry = {"ticker": w.ticker.strip().upper(), "action": w.action}
        if budget <= 0:
            entry["status"] = "skipped"
            wl_out.append(entry)
            notes.append(f"skipped {w.action} {entry['ticker']} (too many actions)")
            continue
        budget -= 1
        try:
            if w.action == "add":
                await watchlist.add_ticker(state, w.ticker)
            else:
                await watchlist.remove_ticker(state, w.ticker)
            entry["status"] = "executed"
        except AppError as e:
            entry.update(status="failed", error=e.code)
            notes.append(f"could not {w.action} {entry['ticker']} — {e.code.replace('_', ' ')}")
        wl_out.append(entry)
    return trades_out, wl_out, notes


async def handle_chat(state: AppState, user_message: str) -> dict:
    history = _load_history(state)
    _save(state, "user", user_message)

    resp: llm.LLMResponse | None = None
    err = ""
    if config.llm_mock():
        resp = llm.mock_response(user_message)
    elif not llm.has_api_key():
        message, err = NO_KEY_MESSAGE, "no_api_key"
    else:
        message, err = FAILURE_MESSAGE, "llm_error"
        try:
            msgs = llm.build_messages(_context(state), history, user_message)
            resp = await llm.call_llm(msgs)
        except llm.LLMUpstreamError:
            message = UPSTREAM_MESSAGE
        except llm.LLMFailure:
            pass

    if resp is None:
        _save(state, "assistant", message, {"trades": [], "watchlist_changes": []})
        return {"message": message, "trades": [], "watchlist_changes": [], "error": err}

    trades, wl, notes = await _execute_actions(state, resp)
    message = resp.message
    if notes:
        message += " (Note: " + "; ".join(notes) + ".)"
    _save(state, "assistant", message, {"trades": trades, "watchlist_changes": wl})
    return {"message": message, "trades": trades, "watchlist_changes": wl}
