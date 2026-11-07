#!/usr/bin/env bash
# Start the Civic Sentinel API detached from the calling shell (survives agent/session exit; see docs/RUNBOOK.md).
# Structured logs go to var/api.log (rotated by the application); var/api.out only catches what happens before logging starts.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p var
if [ -f var/api.pid ] && kill -0 "$(cat var/api.pid)" 2>/dev/null; then echo "already running (pid $(cat var/api.pid))"; exit 0; fi
setsid nohup .venv/bin/python -m civic serve >> var/api.out 2>&1 < /dev/null &
echo $! > var/api.pid
for _ in $(seq 1 30); do
  sleep 1
  if curl -sf -m 3 "http://127.0.0.1:${CIVIC_API_PORT:-8900}/api/health" > /dev/null; then echo "started pid $(cat var/api.pid); log var/api.log"; exit 0; fi
done
echo "the API did not answer within 30 seconds; see var/api.out" >&2
exit 1
