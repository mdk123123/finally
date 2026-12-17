import asyncio


def trade(client, ticker, qty, side):
    return client.post("/api/portfolio/trade", json={"ticker": ticker, "quantity": qty, "side": side})


def test_fresh_portfolio(client):
    p = client.get("/api/portfolio").json()
    assert p["cash_balance"] == 10000.0 and p["total_value"] == 10000.0
    assert p["positions"] == [] and p["total_pnl"] == 0.0


def test_buy_creates_position_and_reduces_cash(client):
    r = trade(client, "aapl", 10, "buy")
    assert r.status_code == 200
    body = r.json()
    assert body["trade"]["ticker"] == "AAPL" and body["trade"]["price"] == 100.0
    pf = body["portfolio"]
    assert pf["cash_balance"] == 9000.0
    pos = pf["positions"][0]
    assert pos["quantity"] == 10 and pos["avg_cost"] == 100.0 and pos["market_value"] == 1000.0


def test_buy_weighted_average_cost(client):
    trade(client, "AAPL", 10, "buy")
    client.state.cache.update("AAPL", 120.0)
    pf = trade(client, "AAPL", 10, "buy").json()["portfolio"]
    pos = pf["positions"][0]
    assert pos["quantity"] == 20 and pos["avg_cost"] == 110.0


def test_partial_sell_keeps_avg_cost_and_profit(client):
    trade(client, "AAPL", 10, "buy")
    client.state.cache.update("AAPL", 110.0)
    pf = trade(client, "AAPL", 4, "sell").json()["portfolio"]
    pos = pf["positions"][0]
    assert pos["quantity"] == 6 and pos["avg_cost"] == 100.0
    assert pf["cash_balance"] == 9000.0 + 440.0
    assert pos["unrealized_pnl"] == 60.0 and pos["unrealized_pnl_pct"] == 10.0


def test_full_sell_deletes_position(client):
    trade(client, "AAPL", 5, "buy")
    pf = trade(client, "AAPL", 5, "sell").json()["portfolio"]
    assert pf["positions"] == [] and pf["cash_balance"] == 10000.0


def test_sell_at_loss(client):
    trade(client, "AAPL", 10, "buy")
    client.state.cache.update("AAPL", 90.0)
    pf = trade(client, "AAPL", 10, "sell").json()["portfolio"]
    assert pf["cash_balance"] == 9900.0 and pf["total_pnl"] == -100.0 and pf["total_pnl_pct"] == -1.0


def test_insufficient_cash(client):
    r = trade(client, "NFLX", 100, "buy")
    assert r.status_code == 400 and r.json()["error"] == "insufficient_cash"
    assert client.get("/api/portfolio").json()["cash_balance"] == 10000.0


def test_insufficient_shares(client):
    trade(client, "AAPL", 1, "buy")
    r = trade(client, "AAPL", 2, "sell")
    assert r.status_code == 400 and r.json()["error"] == "insufficient_shares"
    r = trade(client, "MSFT", 1, "sell")
    assert r.json()["error"] == "insufficient_shares"


def test_validation(client):
    for payload in (
        {"ticker": "AAPL", "quantity": 0, "side": "buy"},
        {"ticker": "AAPL", "quantity": -1, "side": "buy"},
        {"ticker": "AAPL", "quantity": 0.04, "side": "buy"},
        {"ticker": "AAPL", "quantity": 1, "side": "hold"},
        {"ticker": "A1", "quantity": 1, "side": "buy"},
        {"ticker": "AAPL", "quantity": "x", "side": "buy"},
        {"ticker": "AAPL"},
    ):
        r = client.post("/api/portfolio/trade", json=payload)
        assert r.status_code == 400 and r.json()["error"] == "validation_error", payload


def test_unknown_ticker(client):
    r = trade(client, "ZZZZ", 1, "buy")
    assert r.status_code == 404 and r.json()["error"] == "unknown_ticker"


def test_quantity_rounded_to_tenth(client):
    body = trade(client, "AAPL", 1.26, "buy").json()
    assert body["trade"]["quantity"] == 1.3


def test_fractional_shares(client):
    pf = trade(client, "AAPL", 0.5, "buy").json()["portfolio"]
    assert pf["positions"][0]["quantity"] == 0.5 and pf["cash_balance"] == 9950.0


def test_snapshot_recorded_after_trade(client):
    n = len(client.get("/api/portfolio/history").json()["snapshots"])
    trade(client, "AAPL", 1, "buy")
    snaps = client.get("/api/portfolio/history").json()["snapshots"]
    assert len(snaps) == n + 1 and snaps[0]["total_value"] == 10000.0


def test_concurrent_trades_do_not_overspend(client):
    async def run():
        results = await asyncio.gather(
            *[
                __import__("app.services.portfolio", fromlist=["x"]).execute_trade(
                    client.state, "NFLX", 10, "buy"
                )
                for _ in range(4)
            ],
            return_exceptions=True,
        )
        return results

    # 10 NFLX = $6000: only one of the four can succeed
    loop = asyncio.new_event_loop()
    try:
        client.state.trade_lock = asyncio.Lock()
        results = loop.run_until_complete(run())
    finally:
        loop.close()
    ok = [r for r in results if isinstance(r, dict)]
    assert len(ok) == 1
    assert client.get("/api/portfolio").json()["cash_balance"] == 4000.0


def test_held_ticker_stays_tracked_after_watchlist_removal(client):
    trade(client, "AAPL", 1, "buy")
    assert client.delete("/api/watchlist/AAPL").status_code == 200
    assert client.state.cache.get_price("AAPL") == 100.0
    assert "AAPL" in client.state.tracked_tickers()


def test_history_limit_oldest_first(client):
    for _ in range(3):
        trade(client, "AAPL", 1, "buy")
    snaps = client.get("/api/portfolio/history").json()["snapshots"]
    times = [s["recorded_at"] for s in snaps]
    assert times == sorted(times)


def test_rejected_trade_does_not_leave_subscription(client):
    # PYPL is priceable but not tracked; a too-large buy must not keep it subscribed
    r = trade(client, "PYPL", 1000, "buy")
    assert r.json()["error"] == "insufficient_cash"
    assert client.state.cache.get("PYPL") is None
    assert "PYPL" not in client.state.source.get_tickers()


def test_sell_of_unheld_unwatched_ticker_leaves_no_subscription(client):
    assert trade(client, "PYPL", 1, "sell").json()["error"] == "insufficient_shares"
    assert client.state.cache.get("PYPL") is None


def test_cash_rounded_to_cents(client):
    client.state.cache.update("AAPL", 33.33)
    pf = trade(client, "AAPL", 0.3, "buy").json()["portfolio"]
    assert pf["cash_balance"] == round(10000 - round(0.3 * 33.33, 2), 2)
    conn = client.state.conn()
    cash = conn.execute("SELECT cash_balance FROM users_profile").fetchone()[0]
    conn.close()
    assert cash == round(cash, 2)


def test_watchlist_add_and_remove_serialized_with_trades(client):
    import asyncio

    from app.services import watchlist

    async def run():
        async with client.state.trade_lock:
            t = asyncio.create_task(watchlist.add_ticker(client.state, "PYPL"))
            await asyncio.sleep(0.05)
            assert not t.done()  # blocked while a trade holds the lock
        return await t

    loop = asyncio.new_event_loop()
    try:
        client.state.trade_lock = asyncio.Lock()
        assert loop.run_until_complete(run())["ticker"] == "PYPL"
    finally:
        loop.close()
