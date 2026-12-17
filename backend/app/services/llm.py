"""LLM integration: LiteLLM -> OpenRouter (Cerebras), structured outputs, and mock mode."""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Literal

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

MODEL = "openrouter/openai/gpt-oss-120b"
EXTRA_BODY = {"provider": {"order": ["cerebras"]}}

SYSTEM_PROMPT = """You are FinAlly, an AI trading assistant inside a simulated trading workstation \
(fake money, market orders only, instant fills, no fees; fractional shares in 0.1 steps).

You can: analyze portfolio composition, risk concentration and P&L; suggest trades with reasoning; \
execute trades when the user asks or agrees; and manage the watchlist proactively.
Be concise and data-driven. Only include trades when the user asks for or agrees to them.
Always respond with valid JSON matching the required schema: a "message" string, a "trades" array \
of {ticker, side: buy|sell, quantity} and a "watchlist_changes" array of {ticker, action: add|remove}. \
Use empty arrays when there are no actions.
Quote portfolio figures (cash, positions, prices, P&L) only from the context JSON below; never invent \
or recompute them. When the user asks for a trade, include it in "trades" even if it looks unaffordable \
or oversized: the backend validates every action and reports failures."""


class TradeAction(BaseModel):
    ticker: str
    side: Literal["buy", "sell"]
    quantity: float


class WatchlistAction(BaseModel):
    ticker: str
    action: Literal["add", "remove"]


class LLMResponse(BaseModel):
    message: str
    trades: list[TradeAction] = Field(default_factory=list)
    watchlist_changes: list[WatchlistAction] = Field(default_factory=list)


class LLMUnavailable(Exception):
    """No API key configured."""


class LLMFailure(Exception):
    """Call failed or output malformed."""


class LLMUpstreamError(LLMFailure):
    """The provider call itself failed (network, credits, rate limit, timeout)."""


def parse_llm_output(raw: str | None) -> LLMResponse:
    """Parse and validate the model's JSON output. Raises LLMFailure when malformed."""
    if not raw or not raw.strip():
        raise LLMFailure("empty response")
    text = raw.strip()
    # Tolerate ```json fences
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    try:
        return LLMResponse.model_validate_json(text)
    except Exception as e:
        raise LLMFailure(str(e)) from e


# --- Mock ---------------------------------------------------------------------------

_SKIP_WORDS = {"BUY", "SELL", "ADD"}
_TICKER_WORD = re.compile(r"\b[A-Z][A-Z.]{1,4}\b")  # 2+ chars: "I" / "A" never match
_ADD_RE = re.compile(r"\badd\s+([A-Za-z][A-Za-z.]{0,4})\b", re.IGNORECASE)


def mock_response(message: str) -> LLMResponse:
    """Deterministic mock (first matching rule wins, case-insensitive)."""
    lower = message.lower()

    def ticker_in_message() -> str:
        for word in _TICKER_WORD.findall(message):
            if word not in _SKIP_WORDS:
                return word
        return "AAPL"

    if "buy" in lower:
        t = ticker_in_message()
        return LLMResponse(
            message=f"Mock: bought 1 {t}.", trades=[TradeAction(ticker=t, side="buy", quantity=1)]
        )
    if "sell" in lower:
        t = ticker_in_message()
        return LLMResponse(
            message=f"Mock: sold 1 {t}.", trades=[TradeAction(ticker=t, side="sell", quantity=1)]
        )
    m = _ADD_RE.search(message)
    if m:
        t = m.group(1).upper()
        return LLMResponse(
            message=f"Mock: added {t} to the watchlist.",
            watchlist_changes=[WatchlistAction(ticker=t, action="add")],
        )
    return LLMResponse(message="Mock: I'm FinAlly, your AI trading assistant.")


# --- Real call ----------------------------------------------------------------------


def has_api_key() -> bool:
    """True only for a real-looking key (empty / placeholder values count as missing)."""
    key = os.environ.get("OPENROUTER_API_KEY", "").strip().strip("\"'").strip()
    if not key:
        return False
    lowered = key.lower()
    return not (lowered.startswith("your") or lowered.endswith("-here") or "api-key" in lowered)


def build_messages(context: dict, history: list[dict], user_message: str) -> list[dict]:
    system = SYSTEM_PROMPT + "\n\nCurrent portfolio context (JSON):\n" + json.dumps(context)
    msgs = [{"role": "system", "content": system}]
    msgs += [{"role": h["role"], "content": h["content"]} for h in history]
    msgs.append({"role": "user", "content": user_message})
    return msgs


async def call_llm(messages: list[dict]) -> LLMResponse:
    if not has_api_key():
        raise LLMUnavailable()
    try:
        from litellm import acompletion  # imported lazily: heavy import

        response = await acompletion(
            model=MODEL,
            messages=messages,
            response_format=LLMResponse,
            reasoning_effort="low",
            extra_body=EXTRA_BODY,
            timeout=60,
        )
        content = response.choices[0].message.content
    except Exception as e:
        logger.exception("LLM call failed")
        raise LLMUpstreamError(str(e)) from e
    return parse_llm_output(content)
