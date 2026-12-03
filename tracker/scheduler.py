"""Background refresh: works through route grids slowly, one search at a time.

Rules that keep Google from blocking us:
  * one search at a time, with a randomized pause between searches
  * if Google refuses a request, stop everything for a while (backoff)
  * each route refreshes only every N hours unless the user asks
"""

import logging
import random
import threading
from collections import deque
from datetime import date, datetime, timedelta

from . import airports
from .db import DB, cells_for_route, now_iso, route_pairs
from .notify import desktop_notify, phone_notify
from .search import Blocked, combine_results, search_cell

log = logging.getLogger(__name__)

MAX_CONSECUTIVE_ERRORS = 4


def _parse(ts):
    return datetime.fromisoformat(ts) if ts else None


class Refresher:
    def __init__(self, db: DB):
        self.db = db
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._lock = threading.Lock()
        self._manual = deque()
        self.paused = False
        self.blocked_until: datetime | None = None
        self.current = None          # {"route_id", "label", "done", "total", "cell"}
        self.last_message = "Idle"
        self._thread = threading.Thread(target=self._run, name="refresher", daemon=True)

    # ------------------------------------------------------------ control
    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._wake.set()

    def refresh_now(self, route_id: int):
        with self._lock:
            if route_id not in self._manual:
                self._manual.append(route_id)
        self._wake.set()

    def set_paused(self, paused: bool):
        self.paused = bool(paused)
        self.last_message = "Paused" if paused else "Resumed"
        self._wake.set()

    def clear_block(self):
        self.blocked_until = None
        self._wake.set()

    def status(self) -> dict:
        cur = dict(self.current) if self.current else None
        with self._lock:
            queued = list(self._manual)
        return {
            "paused": self.paused,
            "blocked_until": self.blocked_until.isoformat(sep=" ", timespec="minutes")
            if self.blocked_until and self.blocked_until > datetime.now() else None,
            "current": cur,
            "queued": queued,
            "message": self.last_message,
        }

    # ------------------------------------------------------------ internals
    def _sleep(self, seconds: float) -> bool:
        """Interruptible sleep. Returns False if the app is stopping."""
        self._wake.clear()
        self._wake.wait(timeout=seconds)
        return not self._stop.is_set()

    def _next_route(self):
        with self._lock:
            while self._manual:
                rid = self._manual.popleft()
                r = self.db.get_route(rid)
                if r:
                    return r, True
        now = datetime.now()
        due = []
        for r in self.db.list_routes():
            if not r["active"]:
                continue
            if date.fromisoformat(r["last_dep"]) < date.today():
                continue
            last = _parse(r["last_refresh_at"])
            if last is None or now - last >= timedelta(hours=float(r["refresh_hours"])):
                due.append((last or datetime.min, r))
        if due:
            due.sort(key=lambda x: x[0])
            return due[0][1], False
        return None, False

    def _run(self):
        while not self._stop.is_set():
            try:
                if self.paused:
                    self._sleep(5)
                    continue
                if self.blocked_until and datetime.now() < self.blocked_until:
                    self._sleep(min(30, (self.blocked_until - datetime.now()).total_seconds()))
                    continue
                self.blocked_until = None
                route, manual = self._next_route()
                if not route:
                    self.current = None
                    if self.last_message.startswith(("Refreshing", "Resumed")):
                        self.last_message = "Up to date"
                    self._sleep(30)
                    continue
                self._refresh_route(route, manual)
            except Exception as e:  # never let the worker die
                log.exception("Refresher error")
                self.last_message = f"Unexpected error: {e}"
                self._sleep(30)

    def _refresh_route(self, route, manual=False):
        rid = route["id"]
        label = route_label(route)
        cells = cells_for_route(route)
        if not manual:
            # Resume an interrupted pass: skip cells checked recently.
            fresh_after = datetime.now() - timedelta(hours=float(route["refresh_hours"]) / 2)
            last = self.db.last_status_per_cell(rid)
            cells = [c for c in cells
                     if not (c in last and last[c]["status"] == "ok"
                             and _parse(last[c]["checked_at"]) >= fresh_after)]
        settings = self.db.get_settings()
        delay = float(settings.get("delay_seconds", 10))
        backoff = float(settings.get("block_backoff_minutes", 45))
        proxy = settings.get("proxy") or None
        pairs = route_pairs(route)
        opts = {"adults": int(route.get("adults") or 1),
                "children": int(route.get("children") or 0),
                "cabin": route.get("cabin") or "economy"}
        pause = lambda: self._sleep(max(2.0, random.uniform(0.6, 1.4) * delay))

        self.current = {"route_id": rid, "label": label, "done": 0, "total": len(cells), "cell": None}
        self.last_message = f"Refreshing {label}"
        errors_in_a_row = 0

        for i, (dep, nights) in enumerate(cells):
            if self._stop.is_set() or self.paused:
                break
            if not self.db.get_route(rid):        # deleted mid-refresh
                break
            self.current["cell"] = f"{dep} +{nights}n"
            found, error = [], None
            for j, (o, d) in enumerate(pairs):
                if j and not pause():
                    return
                try:
                    found.append(((o, d), search_cell(o, d, dep, nights, proxy=proxy, **opts)))
                except Blocked as e:
                    self.db.add_check(rid, dep, nights, {"status": "blocked"})
                    self.blocked_until = datetime.now() + timedelta(minutes=backoff)
                    msg = (f"Google is limiting requests. Pausing searches until "
                           f"{self.blocked_until:%I:%M %p}.")
                    self.last_message = msg
                    self.db.add_notification(rid, msg)
                    log.warning("Blocked: %s", e)
                    self.current = None
                    return
                except Exception as e:
                    error = e
                    log.warning("Search error %s-%s %s+%s: %s", o, d, dep, nights, e)

            result = combine_results(found) if found else None
            if result:
                errors_in_a_row = 0
            else:
                errors_in_a_row += 1
                self.db.add_check(rid, dep, nights, {"status": "error"})
                if errors_in_a_row >= MAX_CONSECUTIVE_ERRORS:
                    msg = (f"Searches for {label} keep failing ({type(error).__name__}). "
                           "Google may have changed its site; try updating faster-flights.")
                    self.last_message = msg
                    self.db.add_notification(rid, msg)
                    self.db.update_route(rid, last_refresh_at=now_iso())
                    self.current = None
                    return

            if result:
                self.db.add_check(rid, dep, nights, result)
                if result["status"] == "ok":
                    self._maybe_alert(rid, dep, nights, result)

            self.current["done"] = i + 1
            if i < len(cells) - 1:
                if not pause():
                    return

        else:
            self.db.update_route(rid, last_refresh_at=now_iso())
            self.last_message = f"Finished {label} at {datetime.now():%I:%M %p}"
        self.current = None

    def _maybe_alert(self, rid, dep, nights, result):
        route = self.db.get_route(rid)
        if not route or not route["target_price"]:
            return
        price = result["nonstop"] if route["alert_nonstop"] else result["cheapest"]
        if price is None or price > route["target_price"]:
            return
        last = self.db.last_alert(rid, dep, nights)
        if last and price >= last["price"]:
            return       # already told the user about this price or a lower one
        d = date.fromisoformat(dep)
        ns = bool(route["alert_nonstop"])
        airlines = result["nonstop_airlines"] if ns else result["cheapest_airlines"]
        pair = result.get("nonstop_route" if ns else "cheapest_route")
        via = f", {pair.replace('-', ' to ')}" if pair else ""
        kind = "nonstop round trip" if ns else "round trip"
        msg = (f"{route_label(route)}: ${price} {kind}, "
               f"leaving {d:%a %b} {d.day}, {nights} nights ({airlines}{via}). "
               f"Your target is ${route['target_price']}.")
        self.db.record_alert(rid, dep, nights, price)
        self.db.add_notification(rid, msg)
        settings = self.db.get_settings()
        if settings.get("desktop_notifications", "1") == "1":
            desktop_notify("Flight price drop", msg)
        if settings.get("ntfy_topic"):
            try:
                phone_notify(settings["ntfy_topic"], "Flight price drop", msg,
                             result.get("search_url"))
            except Exception as e:
                log.warning("Phone alert failed: %s", e)


def route_label(route) -> str:
    """"AUS to MCO", or "New York area to MCO" for a metro route."""
    def side(codes):
        codes = codes.split(",")
        return codes[0] if len(codes) == 1 else airports.place(codes)
    return f"{side(route['origin'])} to {side(route['dest'])}"
