#!/usr/bin/env bash
# Start the Civic Sentinel API detached from the calling shell (survives agent/session exit; see docs/RUNBOOK.md).
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p var
if [ -f var/api.pid ] && kill -0 "$(cat var/api.pid)" 2>/dev/null; then echo "already running (pid $(cat var/api.pid))"; exit 0; fi
setsid nohup .venv/bin/python -m civic serve >> var/api.log 2>&1 < /dev/null &
echo $! > var/api.pid
sleep 2; echo "started pid $(cat var/api.pid); log var/api.log"
