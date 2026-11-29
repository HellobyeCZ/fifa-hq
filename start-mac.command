#!/usr/bin/env bash
# Starts FIFA HQ on a Mac. Keeps the Mac awake while it runs. Stop with Ctrl+C.
set -e
cd "$(dirname "$0")"

PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  echo "FIFA HQ needs Python 3.10 or newer."
  echo "Install it from https://www.python.org/downloads/ (or: brew install python@3.12), then run this again."
  exit 1
fi

if [ ! -x .venv/bin/python ]; then
  echo "First run: setting up (takes a minute)..."
  "$PY" -m venv .venv
fi
./.venv/bin/python -m pip install -q --disable-pip-version-check -r requirements.txt

if command -v caffeinate >/dev/null 2>&1; then
  exec caffeinate -dims ./.venv/bin/python -m app.main
else
  exec ./.venv/bin/python -m app.main
fi
