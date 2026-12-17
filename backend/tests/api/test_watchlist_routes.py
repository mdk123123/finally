def test_default_watchlist(client):
    wl = client.get("/api/watchlist").json()["watchlist"]
    assert [w["ticker"] for w in wl] == sorted(
        ["AAPL", "GOOGL", "MSFT", "AMZN", "TSLA", "NVDA", "META", "JPM", "V", "NFLX"],
        key=lambda t: [w["ticker"] for w in wl].index(t),
    )
    assert len(wl) == 10
    aapl = next(w for w in wl if w["ticker"] == "AAPL")
    assert set(aapl) == {"ticker", "price", "previous_price", "reference_price", "change_pct"}
    assert aapl["price"] == 100.0


def test_add_and_remove(client):
    r = client.post("/api/watchlist", json={"ticker": " pypl "})
    assert r.status_code == 200 and r.json()["ticker"] == "PYPL" and r.json()["price"] == 60.0
    assert any(w["ticker"] == "PYPL" for w in client.get("/api/watchlist").json()["watchlist"])
    assert client.delete("/api/watchlist/pypl").json() == {"removed": "PYPL"}
    assert client.state.cache.get("PYPL") is None
    assert client.delete("/api/watchlist/PYPL").status_code == 404


def test_add_idempotent(client):
    client.post("/api/watchlist", json={"ticker": "AAPL"})
    assert len(client.get("/api/watchlist").json()["watchlist"]) == 10


def test_add_invalid_and_unknown(client):
    r = client.post("/api/watchlist", json={"ticker": "TOOLONGX"})
    assert r.status_code == 400 and r.json()["error"] == "validation_error"
    r = client.post("/api/watchlist", json={"ticker": "ZZZZ"})
    assert r.status_code == 404 and r.json()["error"] == "unknown_ticker"
    assert not any(w["ticker"] == "ZZZZ" for w in client.get("/api/watchlist").json()["watchlist"])


def test_watchlist_max_50(client):
    from app.db import USER_ID, now_iso

    conn = client.state.conn()
    for i in range(40):
        conn.execute("INSERT INTO watchlist VALUES (?,?,?)", (USER_ID, f"X{i}", now_iso()))
    conn.close()
    r = client.post("/api/watchlist", json={"ticker": "PYPL"})
    assert r.status_code == 400 and r.json()["error"] == "validation_error"


def test_health_and_404_shape(client):
    assert client.get("/api/health").json() == {"status": "ok"}
    r = client.get("/api/nope")
    assert r.status_code == 404 and set(r.json()) == {"error", "message"}


def test_db_persists_and_seeds_once(tmp_path):
    from app.db import init_db, connect

    p = tmp_path / "x.db"
    init_db(p)
    init_db(p)
    c = connect(p)
    assert c.execute("SELECT COUNT(*) FROM watchlist").fetchone()[0] == 10
    assert c.execute("SELECT COUNT(*) FROM portfolio_snapshots").fetchone()[0] == 1
    assert c.execute("SELECT cash_balance FROM users_profile").fetchone()[0] == 10000.0
