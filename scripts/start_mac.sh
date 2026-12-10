#!/usr/bin/env bash
# Start FinAlly in Docker (idempotent). Flags: --build, --no-open
set -euo pipefail
cd "$(dirname "$0")/.."
IMAGE=finally; NAME=finally; VOLUME=finally-data; URL=http://localhost:8000
BUILD=0; OPEN=1
for a in "$@"; do
  case "$a" in --build) BUILD=1;; --no-open) OPEN=0;; *) echo "Unknown arg: $a" >&2; exit 2;; esac
done
if [ ! -f .env ]; then
  if [ -f .env.example ]; then cp .env.example .env; echo "Created .env from .env.example"; else touch .env; fi
fi
if [ "$BUILD" = 1 ] || ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
  docker build -t "$IMAGE" .
fi
docker rm -f "$NAME" >/dev/null 2>&1 || true
docker run -d --name "$NAME" -v "$VOLUME":/app/db -p 8000:8000 --env-file .env "$IMAGE" >/dev/null
printf 'Waiting for %s/api/health ' "$URL"
for _ in $(seq 1 60); do
  if curl -fs "$URL/api/health" >/dev/null 2>&1; then
    echo; echo "FinAlly is running at $URL"
    if [ "$OPEN" = 1 ]; then
      (open "$URL" || xdg-open "$URL") >/dev/null 2>&1 || true
    fi
    exit 0
  fi
  printf '.'; sleep 1
done
echo; echo "Timed out waiting for health check. Logs:" >&2
docker logs --tail 50 "$NAME" >&2 || true
exit 1
