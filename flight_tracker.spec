# PyInstaller build recipe for both platforms, used by build_windows.bat,
# build_mac.sh and the GitHub release workflow:
#
#     pyinstaller --noconfirm --clean flight_tracker.spec
#
# Windows output: dist/Flight Tracker/Flight Tracker.exe (keep the folder together)
# macOS output:   dist/Flight Tracker.app

import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH)
NAME = "Flight Tracker"
VERSION = re.search(r'__version__ = "([^"]+)"',
                    (ROOT / "tracker" / "__init__.py").read_text()).group(1)
MAC = sys.platform == "darwin"

datas = [(str(ROOT / "ui"), "ui"), (str(ROOT / "assets"), "assets")]
binaries = []
hiddenimports = collect_submodules("google.protobuf")
d, b, h = collect_all("fast_flights")
datas += d
binaries += b
hiddenimports += h
hiddenimports += ["pystray._darwin"] if MAC else ["pystray._win32", "plyer.platforms.win.notification"]

a = Analysis(
    [str(ROOT / "app.py")],
    pathex=[str(ROOT)],
    datas=datas,
    binaries=binaries,
    hiddenimports=hiddenimports,
    # playwright: optional browser mode of fast_flights, unused here and ~140 MB
    excludes=["pytest", "tkinter", "playwright"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=NAME,
    console=False,
    icon=str(ROOT / "assets" / ("icon.icns" if MAC else "icon.ico")),
)
coll = COLLECT(exe, a.binaries, a.datas, name=NAME)

if MAC:
    app = BUNDLE(
        coll,
        name=f"{NAME}.app",
        icon=str(ROOT / "assets" / "icon.icns"),
        bundle_identifier="app.flighttracker",
        version=VERSION,
        info_plist={
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "12.0",
        },
    )
