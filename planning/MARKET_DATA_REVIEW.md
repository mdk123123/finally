# Market Data Backend — Code Review

**Date:** 2026-11-23
**Scope:** `backend/app/market/` (8 modules), `backend/tests/market/` (6 test files), `pyproject.toml`, checked against `planning/PLAN.md` (§6, §8) and `planning/MARKET_DATA_SUMMARY.md`.
**Docs read:** `PLAN.md`, `MARKET_DATA_SUMMARY.md`, `REVIEW.md`, `archive/MARKET_DATA_REVIEW.md` (the earlier February review), `backend/CLAUDE.md`.

## 1. Test and lint results

| Check | Result |
|---|---|
| `pytest -p no:cov` (via `.venv\Scripts\python.exe -m pytest`) | **73 passed**, 0 failed, 1.3s |
| `ruff check app/ tests/` | All checks passed |
| Coverage (`--cov`) | **Not measured.** Windows Application Control blocks the `_sqlite3` DLL that `coverage` imports. The 84% in the summary is unverified here. |
| `uv run --extra dev pytest` | Fails to spawn: the policy also blocks `pytest.exe`. Use `python -m pytest -p no:cov` on this machine. |

The 5 Massive test failures and the lint warnings from the February review are fixed. All 7 items in `MARKET_DATA_SUMMARY.md` check out against the code, with one exception (see 3.8).

## 2. Verdict

The component is clean, readable and well tested at unit level. As a *library* it is good.

It does **not yet meet the contract in PLAN.md**. The main gaps are the SSE event shape and the missing reference price / daily change %, plus `SIM_SEED` and ticker validation. These are cheap to fix now and expensive once the frontend and portfolio code depend on the current shapes. The summary's "Complete … all issues resolved" is overstated.

## 3. Findings

### High — spec conformance

**3.1 SSE payload does not match PLAN §6/§8.** `stream.py:80-83` emits one event containing a dict of all tickers. The plan specifies one event per ticker update with `{ticker, price, previous_price, reference_price, change_pct, direction, timestamp}`. Differences:
- `reference_price` is missing.
- the field is `change_percent` (previous tick) instead of `change_pct` (versus reference).
- `timestamp` is a float, not an ISO string.
- the data is wrapped in a ticker-keyed map.

The frontend and any E2E tests will be written against PLAN, so either change the code or amend the plan. Do it now.

**3.2 No session reference price, so no daily change %.** `PriceUpdate` and `PriceCache` track only `previous_price` (the last tick). The plan requires:
- the simulator's seed price as the reference;
- Massive's previous-day close as the reference;
- `change_pct = (price - reference) / reference`, computed by the backend.

`PriceUpdate.change_percent` is tick-over-tick, so the watchlist's "daily change %" would be about 0.00x% and meaningless. Add `reference_price` to `PriceUpdate`. The cache should set it on the first update, and the Massive source should pass `snap.prev_day.close`. The snapshot response already contains it, but the code never reads it.

**3.3 `SIM_SEED` is not supported.** The simulator draws from the global `np.random` and `random` (`simulator.py:84,105-107,151`). The plan (§5) requires an integer seed for reproducible paths, and E2E depends on it. Give `GBMSimulator` its own `np.random.default_rng(seed)` and `random.Random(seed)`, and read `SIM_SEED` in the factory. A unit test should show that equal seeds give equal paths.

**3.4 No ticker validation or normalization, and no way to detect unknown tickers.**
- Only `MassiveDataSource` upper-cases and strips. `SimulatorDataSource.add_ticker("aapl")` creates a separate "aapl" series.
- The `^[A-Z][A-Z.]{0,4}$` rule and the 50-ticker cap are not enforced here.
- PLAN requires an invalid ticker on add to fail with 404 `unknown_ticker`. `MarketDataSource.add_ticker` returns `None` and Massive silently ignores symbols missing from the snapshot, so the caller cannot tell. The interface needs a way to report this (a bool return, a raised `UnknownTickerError`, or a `validate_ticker()` method). Massive's `add_ticker` should do an immediate poll so the answer is available straight away.

### Medium — correctness / robustness

**3.5 Massive timestamp unit is probably wrong.** `massive_client.py:103` divides `last_trade.timestamp` by 1000, assuming milliseconds. The Polygon/Massive snapshot `lastTrade.t` is, I believe, in **nanoseconds**, which would give dates around the year 55000. The test fixture mirrors the assumption, so it cannot catch this. Confirm against `planning/archive/MASSIVE_API.md` and a real response. Then convert defensively, or use `time.time()` for the cache timestamp.

**3.6 Shared mutable list across threads in the Massive source.** `_fetch_snapshots` runs in a worker thread and reads `self._tickers`. `add_ticker` mutates that list on the event loop with `append`, so a concurrent poll can see a half-updated list. Pass a copy: `tickers=list(self._tickers)`.

**3.7 Massive poll failures are only logged at error level, with no backoff or visibility.** A bad API key (401) logs an error every 15s forever and the UI shows stale prices with no signal. Consider a consecutive-failure counter and exposing a health or last-success time, since PLAN has a connection indicator. Also:
- the free tier is 5 calls/min and the default is 15s, which is right;
- `poll_interval` is not configurable via env, although the plan calls it "configurable".

**3.8 Module-level `router` in `stream.py:17`** (already flagged as item 3.6 in the February review, and not among the 7 listed as fixed in the summary). Calling `create_stream_router()` twice registers `/prices` twice on the same global router. This will bite test suites that build an app per test. Create the `APIRouter` inside the factory.

**3.9 `start()` is not guarded against double-calls.** Calling `SimulatorDataSource.start()` or `MassiveDataSource.start()` twice orphans the first background task, because the reference is overwritten. The ABC says "undefined", but a simple guard is cheap.

**3.10 Held positions vs. `remove_ticker`.** PLAN says the tracked set is the *union* of the watchlist and open positions. `remove_ticker` unconditionally drops the price from the cache. That is fine if the caller never removes a held ticker, but the contract is not documented or enforced here. The portfolio/watchlist layer must handle it. Note it in `backend/CLAUDE.md`.

### Low

- **3.11 Simulator volatility is very low for a demo.** `dt` is scaled to a *trading year* per 500ms tick, giving about 0.006% per tick for AAPL (about 0.07% per minute). Prices will look almost static apart from the rare 2-5% shock events. PLAN wants visible green/red flashes. Because prices are rounded to cents, many ticks will be `flat` for low-priced tickers. Consider a time-compression factor.
- **3.12 `PriceCache.update` uses `timestamp or time.time()`.** A timestamp of `0.0` is falsy. Use `if timestamp is None`.
- **3.13 `PriceCache.version` is read without the lock.** Safe on CPython (the GIL); only a style inconsistency.
- **3.14 SSE has no heartbeat or removed-ticker signal.** A removed ticker silently vanishes from the next payload, so the client has to diff to notice. A periodic `: keepalive` comment would also help proxies.
- **3.15 `GBMSimulator._pairwise_correlation` hard-codes the `"TSLA"` special case.** It is also listed in the tech set, which is confusing. Move TSLA out of the tech group or drive it from data. The matrix is positive-definite for the default tickers; consider a fallback or assertion if arbitrary additions ever break that.
- **3.16 `massive` is imported at module top level in `massive_client.py`, and the factory imports it eagerly.** The simulator-only path therefore requires the package and pays its import cost. It is a declared core dependency, so this is acceptable, but a lazy import in the factory would keep simulator-only deployments lighter.

### Test gaps

- No tests for `stream.py` (the SSE generator, version change detection, disconnect, payload shape). This is the module that most needs one, and it would have caught 3.1 and 3.8 against the plan.
- No `SIM_SEED` determinism test (the feature does not exist yet).
- No thread-safety test for `PriceCache` with concurrent writers/readers.
- No test that the default 10-ticker `GBMSimulator` (Cholesky) works. Check whether `test_simulator.py` covers this.
- The Massive tests never exercise `_fetch_snapshots` or `start()` against a stubbed `RESTClient` call (`get_snapshot_all` arguments), and the timestamp fixture hides 3.5.
- Reported coverage (84%) could not be reproduced here.

## 4. Strengths

- Clean strategy pattern: `MarketDataSource` ABC, two implementations, a factory, and a single `PriceCache` between producers and consumers.
- Correct GBM math with Cholesky-correlated shocks, plus a sensible shock-event model.
- The frozen, slotted `PriceUpdate` dataclass is immutable and cheap.
- Lifecycle handling is good: `stop()` is idempotent, and loops survive exceptions (`_run_loop`, `_poll_once`).
- Blocking Massive I/O is correctly off-loaded with `asyncio.to_thread`, and the cache lock is justified by that.
- The cache is seeded at start, so SSE has data on the first poll.
- The lint-clean, 73-test suite runs in about 1s.

## 5. Recommended actions (priority order)

1. Decide and align the SSE contract (3.1) and add `reference_price` / `change_pct` (3.2) in the model, cache, simulator and Massive source.
2. Implement `SIM_SEED` (3.3) with instance-local RNGs.
3. Add ticker normalization and an unknown-ticker signal to the interface (3.4).
4. Verify the Massive timestamp unit (3.5) and copy the ticker list before threading (3.6).
5. Move the router into the factory (3.8), and add SSE tests (payload shape, change detection, two-app construction).
6. Add start guards, a Massive failure counter and configurable poll interval (3.7, 3.9).
7. Update `MARKET_DATA_SUMMARY.md` ("complete … all resolved") and `backend/CLAUDE.md` (the held-position rule, the Windows test command) once the above is done.

## 6. Housekeeping

- `git status` shows an untracked `backend/planning/` directory (it contains a stray copy of `REVIEW.md`) and `backend/.python-version`. Remove the stray directory or add it to `.gitignore`.
- This review is in the top-level `planning/` folder; the earlier February review remains in `planning/archive/`.
