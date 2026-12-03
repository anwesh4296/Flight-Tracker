"""Desktop notifications, with a quiet fallback.

Windows uses a toast via plyer; macOS uses the built-in `osascript`
notification. Every alert is also stored in the database, so the app shows it
in its own Alerts panel even if the system notification fails.

Phone alerts go through ntfy (https://ntfy.sh): install the ntfy app, subscribe
to a topic, and put the same topic name in Settings."""

import logging
import re
import subprocess
import sys
import urllib.request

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


NTFY_SERVER = "https://ntfy.sh/"
TOPIC = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def ntfy_url(topic: str) -> str | None:
    """A topic name ("my-flights-x7k2") or a full https URL for a self-hosted
    server. Returns None if it is neither."""
    topic = (topic or "").strip()
    if TOPIC.match(topic):
        return NTFY_SERVER + topic
    if topic.startswith("https://") and TOPIC.match(topic.rstrip("/").rsplit("/", 1)[-1]):
        return topic.rstrip("/")
    return None


def _header(s: str) -> str:
    # HTTP headers must be Latin-1; ntfy reads the body as UTF-8.
    return s.encode("latin-1", "replace").decode("latin-1")


def phone_notify(topic: str, title: str, message: str, click_url: str | None = None) -> None:
    """Send a push to the ntfy topic. Raises on failure."""
    url = ntfy_url(topic)
    if not url:
        raise ValueError("That isn't a valid ntfy topic name.")
    headers = {"Title": _header(title), "Tags": "airplane"}
    if click_url:
        headers["Click"] = click_url
    req = urllib.request.Request(url, data=message.encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        r.read()
