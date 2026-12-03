"""Flight Tracker: desktop entry point.

  python app.py              open the desktop window (normal use)
  python app.py --background start hidden in the system tray (Start with Windows uses this)
  python app.py --browser    run in your web browser instead (handy for development)

Set FLIGHT_TRACKER_MOCK=1 to use made-up prices while trying out the UI.
"""

import argparse
import json
import logging
import socket
import sys
import threading
import zlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler

from tracker.api import Api
from tracker.db import DB
from tracker.paths import assets_dir, data_dir, db_path, ui_dir
from tracker.scheduler import Refresher
from tracker.tray import Tray


def setup_logging():
    handler = RotatingFileHandler(data_dir() / "tracker.log", maxBytes=1_000_000,
                                  backupCount=2, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler],
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def run_browser(api: Api, port: int):
    """Serve the UI plus a tiny JSON API at http://127.0.0.1:<port>."""
    ui = str(ui_dir())

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=ui, **kw)

        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                self.send_response(302)
                self.send_header("Location", "/index.html?mode=http")
                self.end_headers()
                return
            super().do_GET()

        def do_POST(self):
            if not self.path.startswith("/api/"):
                self.send_error(404)
                return
            name = self.path[5:]
            fn = getattr(api, name, None)
            if name.startswith("_") or not callable(fn):
                self.send_error(404)
                return
            length = int(self.headers.get("Content-Length") or 0)
            args = json.loads(self.rfile.read(length) or b"[]")
            body = json.dumps(fn(*args), default=str).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Flight Tracker running at http://127.0.0.1:{port}/  (Ctrl+C to quit)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


class SingleInstance:
    """Only one copy of the app may run (two would search twice as often and
    get blocked sooner). A second launch asks the first to show its window."""

    def __init__(self):
        key = zlib.crc32(str(db_path()).lower().encode()) % 1000
        self.port = 47000 + key
        self.sock = None
        self.on_show = None

    def acquire(self) -> bool:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(("127.0.0.1", self.port))
        except OSError:
            s.close()
            return False
        s.listen(2)
        self.sock = s
        threading.Thread(target=self._listen, daemon=True).start()
        return True

    def _listen(self):
        while True:
            try:
                conn, _ = self.sock.accept()
                with conn:
                    if conn.recv(16).startswith(b"show") and self.on_show:
                        self.on_show()
            except OSError:
                return

    def ask_existing_to_show(self):
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=2) as c:
                c.sendall(b"show")
        except OSError:
            pass


def run_window(api: Api, db: DB, refresher: Refresher, instance: SingleInstance, background: bool):
    import webview

    quitting = threading.Event()
    holder = {}

    def show():
        w = holder.get("window")
        if not w:
            return
        try:
            w.show()
            w.restore()
        except Exception:
            logging.exception("Could not show window")

    def quit_app():
        quitting.set()
        w = holder.get("window")
        if w:
            w.destroy()
        tray.stop()

    # The tray icon must be set up on the main thread before the window's
    # event loop starts (required on macOS, harmless on Windows).
    tray = Tray(refresher, on_open=show, on_quit=quit_app,
                icon_path=str(assets_dir() / "icon.png"))
    tray_ok = tray.start()
    if background and not tray_ok:
        background = False    # no tray available: never leave an invisible app

    window = webview.create_window(
        "Flight Tracker",
        url=str(ui_dir() / "index.html"),
        js_api=api,
        width=1280, height=820, min_size=(900, 600),
        background_color="#ECEEEA",
        hidden=background,
    )
    holder["window"] = window
    instance.on_show = show

    def on_closing():
        keep = db.get_settings().get("keep_in_tray", "1") == "1"
        if not quitting.is_set() and keep and tray.icon is not None:
            window.hide()
            return False      # cancel the close; keep running in the tray
        tray.stop()
        return True

    window.events.closing += on_closing
    webview.start(debug=False)


def self_test() -> int:
    """Used by the release workflow on the packaged app: exit 0 only if every
    bundled piece loads. Starts no window, tray or searches."""
    try:
        import fast_flights  # noqa: F401
        import pystray  # noqa: F401
        import webview  # noqa: F401
        from fast_flights import create_query  # noqa: F401
        from tracker import airports
        assert airports.available() and airports.resolve("MCO") == "MCO"
        assert (ui_dir() / "index.html").is_file() and (assets_dir() / "icon.png").is_file()
    except Exception:
        logging.basicConfig()
        logging.exception("Self-test failed")
        return 1
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--browser", action="store_true", help="Use a web browser instead of a window")
    ap.add_argument("--background", action="store_true",
                    help="Start hidden in the tray or menu bar (used when starting at sign-in)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--self-test", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()
    if args.self_test:
        return self_test()

    setup_logging()
    instance = SingleInstance()
    if not instance.acquire():
        if not args.background:
            instance.ask_existing_to_show()
        return 0

    db = DB(db_path())
    refresher = Refresher(db)
    refresher.start()
    api = Api(db, refresher)
    try:
        if args.browser:
            run_browser(api, args.port)
        else:
            run_window(api, db, refresher, instance, args.background)
    finally:
        refresher.stop()


if __name__ == "__main__":
    sys.exit(main())
