# Backend API Notes (deviations / additions to PLAN.md)

The REST/SSE shapes follow PLAN.md section 8 exactly. Additions and clarifications:

- **SSE** `GET /api/stream/prices`: one `data:` event per ticker update, JSON:
  `{ticker, price, previous_price, reference_price, change_pct, direction, timestamp(ISO), change, change_percent}`.
  `change` / `change_percent` are tick-over-tick extras; use `change_pct` (vs reference) for the daily change.
  Stream starts with `retry: 1000`. On connect, every cached ticker is sent immediately.
- **Extra endpoint** `GET /api/chat/history` -> `{"messages": [{role, content, actions, created_at}]}` (optional, for restoring the chat panel).
- `GET /api/watchlist` entries have `price/previous_price/reference_price/change_pct` = `null` if no price is cached yet.
- `POST /api/watchlist` returns 200 with the entry (idempotent: adding an existing ticker returns it). `DELETE` of a ticker not on the watchlist -> 404 `unknown_ticker`.
- Trade `quantity` is rounded to the nearest 0.1; values rounding to 0 -> 400 `validation_error`.
- Trading a ticker with no cached price (not on the watchlist) auto-tracks it if priceable; otherwise 404 `unknown_ticker`.
- Chat `trades[]` entries: `{ticker, side, quantity, status: executed|failed|skipped, price?, error?}`; `watchlist_changes[]`: `{ticker, action, status, error?}`.
- Unknown `/api/*` routes and framework errors also use `{"error","message"}` (`not_found`, `validation_error`).
- Request validation failures (wrong types / missing fields) -> 400 `validation_error`.

## Running

- Module: `app.main:app` (run from `backend/`): `uv run uvicorn app.main:app --host 0.0.0.0 --port 8000`
  (or `uv run python -m app`).
- Env vars: `OPENROUTER_API_KEY`, `MASSIVE_API_KEY`, `LLM_MOCK`, `SIM_SEED` (per PLAN),
  plus `DB_PATH` (default `<project root>/db/finally.db`; Docker: `/app/db/finally.db`),
  `STATIC_DIR` (default `backend/static` if present, else `<root>/frontend/out`; Docker: `/app/static`),
  `PORT` (only for `python -m app`).
- `.env` is loaded from the project root if present (no-op in Docker).
- Tests: `cd backend && uv run pytest`.

## Chat error codes
`POST /api/chat` stays HTTP 200 when the LLM is unavailable or output is malformed, but the body now carries
`"error": "no_api_key"` or `"error": "llm_error"` (plus `message`, empty `trades`/`watchlist_changes`).
Successful responses have no `error` field. An empty or placeholder `OPENROUTER_API_KEY` (e.g. `your-openrouter-api-key-here`) counts as missing.
Watchlist add/remove and trades share one lock, so the 50-ticker cap and subscriptions can't race.
