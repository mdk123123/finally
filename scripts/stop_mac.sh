#!/usr/bin/env bash
# Stop and remove the FinAlly container. The data volume is kept.
docker rm -f finally >/dev/null 2>&1 && echo "FinAlly stopped (volume finally-data preserved)." || echo "FinAlly is not running."
exit 0
