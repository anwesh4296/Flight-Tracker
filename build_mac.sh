#!/bin/bash
# Builds "Flight Tracker.app" into the dist folder.
# In Terminal:  cd to this folder, then run:  bash build_mac.sh
set -e
cd "$(dirname "$0")"

# Find Python 3.10 or newer (macOS's built-in python3 is often too old).
PY=""
for c in python3.12 python3.13 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1 && \
     "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  echo "Python 3.10 or newer wasn't found."
  echo "Install Python 3.12 from https://www.python.org/downloads/macos/ and run this again."
  exit 1
fi
echo "Using $($PY --version)"

if pgrep -f "Flight Tracker.app/Contents/MacOS" >/dev/null 2>&1; then
  echo "Flight Tracker is still running, so it can't be replaced."
  echo "Click its icon in the menu bar, choose Quit, then run this again."
  exit 1
fi

if [ ! -d .venv ]; then
  echo "Creating a private Python environment..."
  "$PY" -m venv .venv
fi
source .venv/bin/activate

echo "Installing libraries..."
python -m pip install --no-cache-dir --upgrade pip >/dev/null
python -m pip install --no-cache-dir -r requirements.txt pyinstaller

echo "Building the app..."
pyinstaller --noconfirm --clean --windowed \
  --name "Flight Tracker" \
  --icon assets/icon.icns \
  --osx-bundle-identifier app.flighttracker \
  --add-data "ui:ui" \
  --add-data "assets:assets" \
  --collect-all fast_flights \
  --collect-submodules google.protobuf \
  --hidden-import pystray._darwin \
  app.py

echo
echo "Done. Your app is at:  dist/Flight Tracker.app"
echo "Drag it into your Applications folder, then open it from there."
