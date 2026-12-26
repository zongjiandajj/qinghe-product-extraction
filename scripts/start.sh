#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
if [ -x .venv/bin/python ]; then export PATH="$PWD/.venv/bin:$PATH"; fi
exec python -m uvicorn app.main:app --host 127.0.0.1 --port "${PORT:-18764}" --workers 1
