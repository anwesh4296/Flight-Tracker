#!/bin/bash
# Runs the app on macOS without packaging it (useful while making changes).
# Add "mock" to try it with made-up prices:   bash run_from_source.sh mock
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
  source .venv/bin/activate
  python -m pip install --no-cache-dir -r requirements.txt
else
  source .venv/bin/activate
fi
if [ "$1" = "mock" ]; then
  export FLIGHT_TRACKER_MOCK=1
  export FLIGHT_TRACKER_DB="$PWD/demo.db"
fi
python app.py
