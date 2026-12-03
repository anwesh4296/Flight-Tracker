"""Desktop notifications, with a quiet fallback.

Windows uses a toast via plyer; macOS uses the built-in `osascript`
notification. Every alert is also stored in the database, so the app shows it
in its own Alerts panel even if the system notification fails."""

import logging
import subprocess
import sys

log = logging.getLogger(__name__)


def _osa_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def desktop_notify(title: str, message: str) -> bool:
    try:
        if sys.platform == "darwin":
            subprocess.run(
                ["osascript", "-e",
                 f'display notification "{_osa_escape(message[:250])}" '
                 f'with title "{_osa_escape(title)}"'],
                check=True, timeout=10, capture_output=True)
            return True
        from plyer import notification
        notification.notify(title=title, message=message[:250],
                            app_name="Flight Tracker", timeout=10)
        return True
    except Exception as e:  # missing backend, no desktop session, etc.
        log.info("Desktop notification unavailable: %s", e)
        return False
