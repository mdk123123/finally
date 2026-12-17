# Review of changes since `f6eed6d`

Reviewed tracked changes and non-ignored untracked files against `f6eed6d` (`Ready for teams`). The review found one P1, ten P2, and eleven P3 issues. Fix the Massive timestamp handling before relying on real quotes, including when adding symbols and placing trades.

## Findings

### [P1] Real market data skips valid Massive snapshots

The locked Massive SDK (2.2.0) maps the stock snapshot's `lastTrade.t` to `last_trade.sip_timestamp`. Both the batch poll and the new single-symbol fetch read `last_trade.timestamp`, so valid quotes are discarded and new symbols can return `unknown_ticker`. The batch mismatch predates HEAD and the new fetch repeats it. Read the SDK field, convert nanoseconds to seconds, and cover both paths with fixtures deserialized through `TickerSnapshot.from_dict`. [Batch poll](../backend/app/market/massive_client.py#L103) · [Single-symbol fetch](../backend/app/market/massive_client.py#L149)

### [P2] A non-finite model quantity can break chat history after committing a trade

The LLM parser accepts a JSON quantity such as `1e999` as infinity. The trade service rejects it, and the chat service persists the original quantity in the failed action. The response serializer rejects that value, and later history requests encounter the same persisted value. A valid action earlier in the same response can already have committed. Validate quantities as finite before executing any action and repair existing malformed action records. [Model schema](../backend/app/services/llm.py#L30) · [Action payload](../backend/app/services/chat.py#L85) · [Persistence](../backend/app/services/chat.py#L38)

### [P2] Chat can report a successful trade after the backend rejects it

The reply keeps the model's pre-execution text and appends a failure note. The live handoff observed a success claim for an unaffordable trade, even though the backend returned `insufficient_cash` and left cash unchanged. The conflicting claim is displayed above the action status and saved in the transcript, where later turns can read it. Generate trade confirmations from the executed, failed, and skipped action results. [Reply and persistence](../backend/app/services/chat.py#L146) · [Chat rendering](../frontend/src/components/ChatPanel.tsx#L45)

### [P2] Both launch scripts expose the shared account on host interfaces

The scripts publish port 8000 without a host address while Compose binds it to loopback. Where inbound connections are permitted, another device can access and modify the shared simulated account. Bind the scripts to loopback as well. [Windows launcher](../scripts/start_windows.ps1#L17) · [macOS launcher](../scripts/start_mac.sh#L17) · [Compose](../docker-compose.yml#L7)

### [P2] Switching launch methods can open a different portfolio database

Compose uses a project-scoped volume, typically `finally_finally-data`. The scripts use the literal name `finally-data`. Switching methods can make portfolio and chat history appear reset. Use one explicit volume name and account for existing data when changing the default. [Compose](../docker-compose.yml#L14) · [Windows launcher](../scripts/start_windows.ps1#L4) · [macOS launcher](../scripts/start_mac.sh#L5)

### [P2] An in-flight price poll can restore a removed quote

A Massive poll can request a ticker before deletion and write its quote after removal clears the cache. A later trade or watchlist addition can reuse that stale quote and skip resubscribing, leaving the ticker without further updates. Check active membership before publishing the poll result and ensure an accepted ticker is subscribed even on a cache hit. [Poll completion](../backend/app/market/massive_client.py#L103) · [Cache shortcut](../backend/app/state.py#L51)

### [P2] Market orders can fill from an indefinitely stale quote

Once a symbol has a cached quote, order execution accepts it without a freshness check. If Massive polls start failing, the cache keeps the last price and orders can continue to fill at that price indefinitely. The UI still shows the SSE connection as connected because that status reflects the browser connection to the backend. Track quote freshness and return a structured error when a market order cannot get a price within the supported delay for that data source. [Poll failure](../backend/app/market/massive_client.py#L125) · [Cache shortcut](../backend/app/state.py#L51) · [Order pricing](../backend/app/services/portfolio.py#L111) · [Connection status](../frontend/src/lib/usePriceStream.ts#L54)

### [P2] Keyboard users cannot select chart symbols from either table

The watchlist and positions table rely on click handlers on rows. Keyboard users have no focusable control for selecting a chart symbol. Put a native selection button in the ticker cell of each table. [Watchlist](../frontend/src/components/Watchlist.tsx#L48) · [Positions table](../frontend/src/components/PositionsTable.tsx#L22)

### [P2] The default layout squeezes the trading controls on tablets

The plan calls for tablet support. At a 768 px viewport, the two fixed 340 px sidebars, horizontal padding, and gaps leave 56 px for the chart, trade form, and three-column portfolio grid. Chat starts expanded, so this affects the initial view. Add a breakpoint that stacks or collapses the sidebars and reflows the portfolio panels. [Layout](../frontend/src/app/page.tsx#L105) · [Tablet requirement](PLAN.md#L39)

### [P2] The browser suite can modify the everyday portfolio

Playwright defaults to the same port as the normal launcher. Its startup check accepts any healthy FinAlly instance, then the suite places trades and changes the watchlist. Running the suite while the normal container owns port 8000 can alter its persistent simulated account before the mock chat tests fail. Give the test service a separate default port and require an explicitly configured test instance before running state-changing tests. [Playwright configuration](../test/playwright.config.ts#L13) · [Startup check](../test/global-setup.ts#L3) · [Trade tests](../test/tests/app.spec.ts#L41) · [Test Compose](../test/docker-compose.test.yml#L7)

### [P2] Concurrent chat requests can pair a reply with the wrong user message

Two browser tabs share the same conversation. Each request reads the history and saves its user message before awaiting the provider. If the second request finishes first, history contains both user messages followed by the replies in completion order. A later turn can interpret a reply or an approval against the wrong request. Serialize each conversation turn from the history read through action execution and response persistence, or persist turn IDs and build context from paired turns. [Chat turn](../backend/app/services/chat.py#L122)


### [P3] Sending chat before history loads can hide the prior transcript

A fast submission adds an optimistic message and makes the history loader discard the saved messages. Wait for history to load before enabling send, or merge the history with optimistic messages. [History load](../frontend/src/app/page.tsx#L55) · [Optimistic message](../frontend/src/app/page.tsx#L88)

### [P3] The chart can stay on a symbol the app has stopped tracking

Select a ticker held only as a position, then sell the entire position. The backend stops tracking the ticker and the frontend prunes its prices and history, but the chart keeps the selected symbol and waits indefinitely for data. Removing the selected, unheld ticker through chat has the same effect. Reconcile the selection against the union of watchlist and positions after updates. [Tracked symbols](../frontend/src/app/page.tsx#L28) · [Selection fallback](../frontend/src/app/page.tsx#L64) · [Trade update](../frontend/src/app/page.tsx#L70) · [Chart rendering](../frontend/src/components/MainChart.tsx#L19)

### [P3] Watchlist prices disappear when the stream is unavailable at startup

The watchlist endpoint returns cached prices and daily change, but the page keeps only the symbols. If the initial SSE connection fails, the watchlist displays placeholders even when REST returned usable prices. Keep the REST quote fields as the initial values and overlay SSE ticks as they arrive. [Watchlist response](../backend/app/services/watchlist.py#L10) · [Initial load](../frontend/src/app/page.tsx#L40) · [Price rendering](../frontend/src/components/Watchlist.tsx#L43)

### [P3] A newly added symbol can miss its first streamed quote

Once the initial portfolio and watchlist load, the client drops ticks for symbols outside its current holdings and watchlist. If an SSE tick arrives and is flushed before the watchlist refresh finishes after an add, the client discards it. The server remembers that it sent the quote and sends it again only after a cache update or reconnect. For Massive, the next poll normally takes up to 15 seconds, and a failed poll extends the wait. Seed the newly tracked symbol from the REST response or retain its latest tick until the refreshed symbol list arrives. [Client filter](../frontend/src/lib/usePriceStream.ts#L93) · [Watchlist refresh](../frontend/src/app/page.tsx#L77) · [Server deduplication](../backend/app/market/stream.py#L83)

### [P3] Large finite quantities return HTTP 500

A finite quantity such as `1e308` overflows when multiplied by ten. Calling `round()` on that intermediate value raises `OverflowError`. Use rounding that avoids the overflowing intermediate value or reject quantities beyond a supported limit with a structured client error. [Quantity rounding](../backend/app/services/portfolio.py#L14)

### [P3] Boolean quantities can execute a one-share trade

Both the REST request and chat action models coerce JSON `true` to `1.0` before the trade service can reject booleans. A buy with a boolean quantity can therefore place an order when cash is available. Reject booleans at both model boundaries and cover both entry points. [Trade request](../backend/app/main.py#L35) · [Chat action](../backend/app/services/llm.py#L35) · [Quantity validation](../backend/app/services/portfolio.py#L14)

### [P3] An out-of-range simulator seed prevents the app from starting

The example environment file describes `SIM_SEED` as an integer. Values such as `-1` pass configuration parsing and reach NumPy, which raises during application startup. Document and validate the supported range of 0 through 4,294,967,295 where the setting is read. [Setting](../.env.example#L10) · [Parsing](../backend/app/config.py#L38) · [Startup](../backend/app/main.py#L74)

### [P3] Impossible sells still wait for a quote

Trade execution requests pricing before checking held shares. With Massive, selling an unheld symbol can trigger a remote request while holding the shared trade lock, delaying unrelated trades and watchlist updates. It may return `unknown_ticker` before the insufficient-shares check. Check holdings under the lock before requesting a quote for a sell. [Quote lookup and trade checks](../backend/app/services/portfolio.py#L111)

### [P3] Mock chat can place an unintended order

The mock uses a case-sensitive, two-character-minimum ticker regex and falls back to AAPL. For example, a buy request for lowercase `msft` or the one-character ticker `F` buys AAPL. The substring check also places an order for informational requests such as “Should I buy MSFT?” Match an explicit order command and ask for clarification when the symbol is missing. [Mock trade parser](../backend/app/services/llm.py#L71)

### [P3] Browser assertions can pass without exercising the stated behaviors

The fresh-start test accepts any positive cash value. The chart selection test checks an always-visible container. The reconnection test can observe the initial `reconnecting` state and remove the route block before it intercepts a request. Assert the seeded balance and selected symbol, and verify an intercepted request or a second connection. [Starting cash](../test/tests/app.spec.ts#L8) · [Chart selection](../test/tests/app.spec.ts#L34) · [Reconnection](../test/tests/app.spec.ts#L163)

### [P3] Visualization checks depend on live ticks and shared history

The heatmap test reads the heatmap and position table separately while prices can change. The P&L test can pass when a periodic snapshot arrives and fails to gain points once the history reaches the endpoint's 1,000-point cap. Use fixed prices for the heatmap check and verify the snapshot associated with a successful trade. [Heatmap check](../test/tests/app.spec.ts#L92) · [P&L check](../test/tests/app.spec.ts#L118) · [History cap](../backend/app/services/portfolio.py#L89)

## Verification

- Jest passed all 23 tests across six suites. TypeScript checking passed.
- `docker compose config --quiet` and `git diff HEAD --check` passed.
- Static inspection of the locally installed Massive SDK confirmed the stock snapshot field mapping. Windows Application Control blocked the Python test invocation, and Docker engine access was denied. The previous draft recorded 139 passing backend tests. The backend suite, browser suite, and live provider integrations remain unverified in this review.
