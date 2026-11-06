#!/usr/bin/env bash
# Stop the API by its recorded pid (never by pattern-matching process names).
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f var/api.pid ] || { echo "no pidfile"; exit 0; }
PID=$(cat var/api.pid)
if kill -0 "$PID" 2>/dev/null; then kill "$PID"; for i in 1 2 3 4 5 6 7 8 9 10; do kill -0 "$PID" 2>/dev/null || break; sleep 1; done; fi
kill -0 "$PID" 2>/dev/null && kill -9 "$PID" || true
rm -f var/api.pid; echo "stopped"
