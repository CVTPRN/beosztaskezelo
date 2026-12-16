#!/usr/bin/env bash
# Local start: creates the venv on first run, migrates + seeds the SQLite DB, serves on BIND_ADDR:PORT.
set -euo pipefail
cd "$(dirname "$0")/.."
BIND_ADDR="${BIND_ADDR:-127.0.0.1}"
PORT="${PORT:-8000}"
case "$BIND_ADDR" in
  127.*|localhost|::1) ;;
  *) if [ "${#DEMO_PASSWORD}" -lt 12 ]; then
       echo "Hálózati elérés ($BIND_ADDR) csak egyedi, legalább 12 karakteres DEMO_PASSWORD mellett engedélyezett." >&2; exit 1
     fi ;;
esac
if [ ! -d .venv ]; then python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt; fi
export BIND_ADDR
exec .venv/bin/python -m uvicorn backend.app:app --host "$BIND_ADDR" --port "$PORT"
