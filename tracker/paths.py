"""Where the app keeps its files.

Data lives in %APPDATA%\\FlightTracker on Windows, in
~/Library/Application Support/FlightTracker on macOS (or ~/.flight_tracker
elsewhere), so it survives app updates and reinstalls.
UI files are found next to the code, or inside the PyInstaller bundle.
"""

import os
import sys
from pathlib import Path


def data_dir() -> Path:
    base = os.environ.get("APPDATA")
    if base:
        d = Path(base) / "FlightTracker"
    elif sys.platform == "darwin":
        d = Path.home() / "Library" / "Application Support" / "FlightTracker"
    else:
        d = Path.home() / ".flight_tracker"
    d.mkdir(parents=True, exist_ok=True)
    return d


def db_path() -> Path:
    override = os.environ.get("FLIGHT_TRACKER_DB")
    return Path(override) if override else data_dir() / "tracker.db"


def _root() -> Path:
    # PyInstaller unpacks bundled data to sys._MEIPASS
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))


def ui_dir() -> Path:
    return _root() / "ui"


def assets_dir() -> Path:
    return _root() / "assets"
