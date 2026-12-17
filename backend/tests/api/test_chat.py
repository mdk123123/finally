import pytest

from app.services import llm


def chat(client, msg):
    return client.post("/api/chat", json={"message": msg})


def test_mock_default(client):
    r = chat(client, "hello").json()
    assert r == {"message": "Mock: I'm FinAlly, your AI trading assistant.", "trades": [], "watchlist_changes": []}


def test_mock_buy_and_sell(client):
    r = chat(client, "Please BUY something").json()
    assert r["message"] == "Mock: bought 1 AAPL."
    assert r["trades"] == [{"ticker": "AAPL", "side": "buy", "quantity": 1.0, "status": "executed", "price": 100.0}]
    assert client.get("/api/portfolio").json()["positions"][0]["quantity"] == 1.0
    r = chat(client, "sell").json()
    assert r["trades"][0]["status"] == "executed"
    assert client.get("/api/portfolio").json()["positions"] == []


def test_mock_buy_named_ticker(client):
    r = chat(client, "buy MSFT").json()
    assert r["trades"][0]["ticker"] == "MSFT"


def test_mock_failure_reported(client):
    r = chat(client, "sell").json()  # nothing held
    assert r["trades"][0]["status"] == "failed" and r["trades"][0]["error"] == "insufficient_shares"
    assert "could not sell" in r["message"] and "(Note:" in r["message"]


def test_mock_add_ticker(client):
    r = chat(client, "add pypl").json()
    assert r["watchlist_changes"] == [{"ticker": "PYPL", "action": "add", "status": "executed"}]
    assert any(w["ticker"] == "PYPL" for w in client.get("/api/watchlist").json()["watchlist"])


def test_mock_add_unknown_fails(client):
    r = chat(client, "add ZZZZ").json()
    assert r["watchlist_changes"][0]["status"] == "failed"
    assert r["watchlist_changes"][0]["error"] == "unknown_ticker"


def test_history_persisted(client):
    chat(client, "buy")
    msgs = client.get("/api/chat/history").json()["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant"]
    assert msgs[1]["actions"]["trades"][0]["status"] == "executed"


def test_no_api_key(client, monkeypatch):
    monkeypatch.setenv("LLM_MOCK", "false")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    r = chat(client, "hi")
    assert r.status_code == 200 and "API key" in r.json()["message"]


def test_real_llm_path_executes_actions(client, monkeypatch):
    monkeypatch.setenv("LLM_MOCK", "false")
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    seen = {}

    async def fake(messages):
        seen["messages"] = messages
        return llm.LLMResponse(
            message="Done.",
            trades=[{"ticker": "AAPL", "side": "buy", "quantity": 2}, {"ticker": "NFLX", "side": "buy", "quantity": 500}],
            watchlist_changes=[{"ticker": "PYPL", "action": "add"}],
        )

    monkeypatch.setattr(llm, "call_llm", fake)
    r = chat(client, "go").json()
    assert [t["status"] for t in r["trades"]] == ["executed", "failed"]
    assert r["trades"][1]["error"] == "insufficient_cash"
    assert r["watchlist_changes"][0]["status"] == "executed"
    assert r["message"].startswith("Done.") and "NFLX" in r["message"]
    assert seen["messages"][0]["role"] == "system" and seen["messages"][-1]["content"] == "go"


def test_malformed_llm_output(client, monkeypatch):
    monkeypatch.setenv("LLM_MOCK", "false")
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")

    async def bad(messages):
        raise llm.LLMFailure("bad")

    monkeypatch.setattr(llm, "call_llm", bad)
    r = chat(client, "go").json()
    assert "couldn't process" in r["message"] and r["trades"] == []
    assert client.get("/api/portfolio").json()["positions"] == []


def test_upstream_llm_failure_has_distinct_message(client, monkeypatch):
    monkeypatch.setenv("LLM_MOCK", "false")
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")

    async def down(messages):
        raise llm.LLMUpstreamError("Insufficient credits")

    monkeypatch.setattr(llm, "call_llm", down)
    r = chat(client, "go").json()
    assert r["error"] == "llm_error" and "unavailable" in r["message"]
    assert "couldn't process" not in r["message"] and r["trades"] == []
    assert "Insufficient" not in r["message"]  # provider detail is not leaked


def test_action_cap_of_10(client, monkeypatch):
    monkeypatch.setenv("LLM_MOCK", "false")
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")

    async def many(messages):
        return llm.LLMResponse(message="x", trades=[{"ticker": "V", "side": "buy", "quantity": 0.1}] * 12)

    monkeypatch.setattr(llm, "call_llm", many)
    r = chat(client, "go").json()
    statuses = [t["status"] for t in r["trades"]]
    assert statuses.count("executed") == 10 and statuses.count("skipped") == 2


class TestParse:
    def test_valid_full(self):
        r = llm.parse_llm_output('{"message":"hi","trades":[{"ticker":"AAPL","side":"buy","quantity":1}],'
                                 '"watchlist_changes":[{"ticker":"X","action":"add"}]}')
        assert r.trades[0].ticker == "AAPL" and r.watchlist_changes[0].action == "add"

    def test_message_only(self):
        r = llm.parse_llm_output('{"message":"hi"}')
        assert r.trades == [] and r.watchlist_changes == []

    def test_fenced(self):
        assert llm.parse_llm_output('```json\n{"message":"hi"}\n```').message == "hi"

    @pytest.mark.parametrize("raw", [None, "", "not json", "{}", '{"message":"x","trades":[{"ticker":"A","side":"short","quantity":1}]}', '{"message":1}'])
    def test_malformed(self, raw):
        with pytest.raises(llm.LLMFailure):
            llm.parse_llm_output(raw)


@pytest.mark.parametrize("val", ["", "  ", "your-openrouter-api-key-here", "\r", "Your-Key"])
def test_placeholder_key_is_missing(monkeypatch, val):
    monkeypatch.setenv("OPENROUTER_API_KEY", val)
    assert llm.has_api_key() is False


def test_real_key_and_whitespace(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", " sk-or-v1-abc123\r\n")
    assert llm.has_api_key() is True


def test_mock_ignores_single_letter_words(client):
    r = chat(client, "I want to buy").json()
    assert r["trades"][0]["ticker"] == "AAPL"
    r = chat(client, "I would like to sell A bit").json()
    assert r["trades"][0]["ticker"] == "AAPL"


def test_error_codes_in_chat_responses(client, monkeypatch):
    monkeypatch.setenv("LLM_MOCK", "false")
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    r = chat(client, "hi")
    assert r.status_code == 200 and r.json()["error"] == "no_api_key"
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-real")

    async def bad(messages):
        raise llm.LLMFailure("x")

    monkeypatch.setattr(llm, "call_llm", bad)
    r = chat(client, "hi")
    assert r.status_code == 200 and r.json()["error"] == "llm_error"
