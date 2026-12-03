"""Tray icon (next to the Windows clock, or in the macOS menu bar) so the app
can run with no window open. Clicking it opens the window; the menu has
Pause/Resume and Quit.

start() must be called on the main thread BEFORE webview.start(). On macOS the
icon then shares pywebview's Cocoa event loop; on Windows pystray runs its own
loop in a background thread."""

import logging
import sys
import threading
import time

log = logging.getLogger(__name__)
MAC = sys.platform == "darwin"


def _on_main_thread(fn):
    """macOS only allows UI changes on the main thread."""
    if MAC:
        try:
            from PyObjCTools import AppHelper
            AppHelper.callAfter(fn)
            return
        except Exception:
            pass
    fn()


class Tray:
    def __init__(self, refresher, on_open, on_quit, icon_path):
        self.refresher = refresher
        self.on_open = on_open
        self.on_quit = on_quit
        self.icon_path = icon_path
        self.icon = None

    def start(self) -> bool:
        """Show the tray icon. Returns False if the tray isn't available."""
        try:
            import pystray
            from PIL import Image
        except Exception as e:      # missing library, or no desktop at all
            log.warning("Tray unavailable: %s", e)
            return False

        def paused_text(_):
            return "Resume searches" if self.refresher.paused else "Pause searches"

        menu = pystray.Menu(
            pystray.MenuItem("Open Flight Tracker", lambda *_: self.on_open(), default=True),
            pystray.MenuItem(paused_text, lambda *_: self.refresher.set_paused(not self.refresher.paused)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", lambda *_: self.on_quit()),
        )
        try:
            image = Image.open(self.icon_path)
            if MAC:
                image = image.resize((44, 44))  # menu bar size (22pt at 2x)
            self.icon = pystray.Icon("FlightTracker", image, "Flight Tracker", menu)
            if MAC:
                # Don't let pystray show the icon from a background thread.
                self.icon.run_detached(setup=lambda icon: None)
                self.icon.visible = True
            else:
                self.icon.run_detached()
        except Exception as e:
            log.warning("Could not start tray icon: %s", e)
            self.icon = None
            return False
        threading.Thread(target=self._update_tooltip, daemon=True).start()
        return True

    def _update_tooltip(self):
        while self.icon is not None:
            try:
                s = self.refresher.status()
                if s["blocked_until"]:
                    text = f"Flight Tracker: paused by Google until {s['blocked_until'][-5:]}"
                elif s["paused"]:
                    text = "Flight Tracker: searches paused"
                elif s["current"]:
                    c = s["current"]
                    text = f"Flight Tracker: checking {c['label']}, {c['done']} of {c['total']}"
                else:
                    text = f"Flight Tracker: {s['message']}"
                icon = self.icon

                def apply(icon=icon, text=text[:120]):   # Windows tooltip limit is 127
                    if icon is not None:
                        icon.title = text
                        icon.update_menu()
                _on_main_thread(apply)
            except Exception:
                pass
            time.sleep(5)

    def stop(self):
        icon, self.icon = self.icon, None
        if not icon:
            return
        try:
            if MAC:
                # On macOS, icon.stop() would stop the app's whole event loop.
                def hide():
                    icon.visible = False
                _on_main_thread(hide)
            else:
                icon.stop()
        except Exception:
            pass
