"""Tells the user when a newer release is on GitHub.

The release workflow writes tracker/_build.py with the repository name
("owner/repo"). Builds made without it (running from source, or the local
build scripts) skip the check, unless FLIGHT_TRACKER_REPO is set.

The only request is a GET to GitHub's public releases API: no data about the
user or their routes is sent."""

import json
import logging
import os
import re
import threading
import time
import urllib.request

from . import __version__

log = logging.getLogger(__name__)

try:
    from ._build import REPO
except ImportError:
    REPO = ""
REPO = os.environ.get("FLIGHT_TRACKER_REPO", REPO)

CHECK_EVERY = 12 * 3600
_lock = threading.Lock()
_state = {"checked": 0.0, "latest": None, "url": None}


def _parse(v: str):
    nums = re.findall(r"\d+", v or "")
    return tuple(int(n) for n in nums[:3]) if nums else (0,)


def is_newer(latest: str, current: str = __version__) -> bool:
    return _parse(latest) > _parse(current)


def releases_url() -> str | None:
    return f"https://github.com/{REPO}/releases" if REPO else None


def _fetch():
    req = urllib.request.Request(
        f"https://api.github.com/repos/{REPO}/releases/latest",
        headers={"Accept": "application/vnd.github+json",
                 "User-Agent": f"FlightTracker/{__version__}"})
    with urllib.request.urlopen(req, timeout=8) as r:
        data = json.loads(r.read())
    return data.get("tag_name", ""), data.get("html_url")


def _check():
    try:
        tag, url = _fetch()
        with _lock:
            _state.update(latest=tag.lstrip("vV") or None, url=url)
    except Exception as e:      # offline, rate-limited, no releases yet
        log.info("Update check failed: %s", e)


def status(enabled: bool = True) -> dict:
    """Current version and, if known, a newer one. Starts a background check
    when the last one is stale, so the answer arrives on a later call."""
    out = {"version": __version__, "update": None, "url": None}
    if not REPO or not enabled:
        return out
    with _lock:
        stale = time.time() - _state["checked"] > CHECK_EVERY
        if stale:
            _state["checked"] = time.time()
        latest, url = _state["latest"], _state["url"]
    if stale:
        threading.Thread(target=_check, name="update-check", daemon=True).start()
    if latest and is_newer(latest):
        out.update(update=latest, url=url or releases_url())
    return out
