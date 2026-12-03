"""Start automatically when the user signs in, running in the background.

Windows: a per-user entry under HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run.
macOS:   a LaunchAgent in ~/Library/LaunchAgents.
Both launch the app with --background, need no admin rights, and are removed
by unticking the setting."""

import plistlib
import sys
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE = "FlightTracker"
MAC_LABEL = "app.flighttracker.background"


def supported() -> bool:
    return sys.platform in ("win32", "darwin")


def _program_args() -> list[str]:
    if getattr(sys, "frozen", False):          # packaged app
        return [sys.executable, "--background"]
    exe = Path(sys.executable)
    if sys.platform == "win32":                 # pythonw: no console window
        pythonw = exe.with_name("pythonw.exe")
        exe = pythonw if pythonw.exists() else exe
    app = Path(__file__).resolve().parent.parent / "app.py"
    return [str(exe), str(app), "--background"]


def launch_command() -> str:
    return " ".join(f'"{a}"' if not a.startswith("--") else a for a in _program_args())


def _mac_plist() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{MAC_LABEL}.plist"


def is_enabled() -> bool:
    if sys.platform == "darwin":
        return _mac_plist().exists()
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, VALUE)
            return True
    except OSError:
        return False


def set_enabled(on: bool) -> None:
    if sys.platform == "darwin":
        p = _mac_plist()
        if on:
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "wb") as f:
                plistlib.dump({
                    "Label": MAC_LABEL,
                    "ProgramArguments": _program_args(),
                    "RunAtLoad": True,
                    "ProcessType": "Interactive",
                }, f)
        elif p.exists():
            p.unlink()
        return

    if sys.platform != "win32":
        if on:
            raise RuntimeError("Starting automatically is only available on Windows and macOS.")
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, VALUE, 0, winreg.REG_SZ, launch_command())
        else:
            try:
                winreg.DeleteValue(k, VALUE)
            except FileNotFoundError:
                pass
