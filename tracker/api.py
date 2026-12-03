"""The methods the UI calls. Exposed to JavaScript by pywebview
(window.pywebview.api.<method>) or, in browser dev mode, over HTTP."""

import re
import sys
import webbrowser
from datetime import date, datetime, timedelta

from . import startup
from .db import DB, cells_for_route
from .scheduler import Refresher

IATA = re.compile(r"^[A-Z]{3}$")
MAX_CELLS = 400


class ApiError(Exception):
    pass


def _clean_route(data: dict, partial=False) -> dict:
    out = {}
    if not partial or "origin" in data:
        o = str(data.get("origin", "")).strip().upper()
        d = str(data.get("dest", "")).strip().upper()
        if not IATA.match(o) or not IATA.match(d):
            raise ApiError("Use 3-letter airport codes, like AUS and MCO.")
        if o == d:
            raise ApiError("Origin and destination must be different.")
        out.update(origin=o, dest=d)
    try:
        first = date.fromisoformat(data["first_dep"])
        last = date.fromisoformat(data["last_dep"])
    except (KeyError, ValueError):
        raise ApiError("Pick a first and last departure date.")
    if last < first:
        raise ApiError("The last departure date is before the first one.")
    if last < date.today():
        raise ApiError("Those departure dates are in the past.")
    if (last - first).days > 120:
        raise ApiError("Keep the departure window to 120 days or less.")
    try:
        lengths = sorted({int(x) for x in re.split(r"[,\s]+", str(data["lengths"])) if x})
    except (KeyError, ValueError):
        raise ApiError("Trip lengths should be numbers of nights, like 3, 4, 7.")
    if not lengths or min(lengths) < 1 or max(lengths) > 30:
        raise ApiError("Trip lengths must be between 1 and 30 nights.")
    refresh = float(data.get("refresh_hours") or 6)
    if refresh < 1:
        raise ApiError("Refresh at most once an hour, to avoid being blocked.")
    target = data.get("target_price")
    target = int(float(target)) if target not in (None, "", 0, "0") else None
    out.update(first_dep=first.isoformat(), last_dep=last.isoformat(),
               lengths=",".join(map(str, lengths)), refresh_hours=refresh,
               target_price=target, alert_nonstop=1 if data.get("alert_nonstop") else 0)
    n = len(cells_for_route(out))
    if n > MAX_CELLS:
        raise ApiError(f"That grid has {n} cells. Keep it under {MAX_CELLS} "
                       "(fewer dates or trip lengths) so refreshes stay reasonable.")
    return out


class Api:
    def __init__(self, db: DB, refresher: Refresher):
        self._db = db
        self._r = refresher

    # pywebview calls methods directly; wrap results so the UI gets errors cleanly
    def _ok(self, data=None):
        return {"ok": True, "data": data}

    def _guard(fn):
        def wrapper(self, *a, **kw):
            try:
                return self._ok(fn(self, *a, **kw))
            except ApiError as e:
                return {"ok": False, "error": str(e)}
            except Exception as e:
                return {"ok": False, "error": f"Something went wrong: {e}"}
        wrapper.__name__ = fn.__name__
        return wrapper

    # ------------------------------------------------------------ routes
    @_guard
    def list_routes(self):
        delay = float(self._db.get_settings().get("delay_seconds", 10))
        out = []
        for r in self._db.list_routes():
            cells = cells_for_route(r)
            latest = self._db.latest_cells(r["id"])
            live = {k: v["latest"] for k, v in latest.items()
                    if k in set(cells) and "latest" in v}
            best = min((c["cheapest"] for c in live.values() if c["cheapest"]), default=None)
            best_ns = min((c["nonstop"] for c in live.values() if c["nonstop"]), default=None)
            out.append({**r, "cells": len(cells), "priced": len(live), "best": best,
                        "best_nonstop": best_ns,
                        "minutes_per_refresh": round(len(cells) * (delay + 3) / 60),
                        "expired": date.fromisoformat(r["last_dep"]) < date.today()})
        return out

    @_guard
    def add_route(self, data):
        clean = _clean_route(data)
        rid = self._db.add_route(**clean)
        self._r.refresh_now(rid)
        return rid

    @_guard
    def update_route(self, route_id, data):
        clean = _clean_route(data, partial=True)
        old = self._db.get_route(route_id)
        if not old:
            raise ApiError("That route no longer exists.")
        self._db.update_route(route_id, **clean)
        if (old["target_price"] != clean["target_price"]
                or old["alert_nonstop"] != clean["alert_nonstop"]):
            self._db.clear_alerts(route_id)
        if (old["first_dep"], old["last_dep"], old["lengths"]) != (
                clean["first_dep"], clean["last_dep"], clean["lengths"]):
            self._r.refresh_now(route_id)
        return True

    @_guard
    def set_route_active(self, route_id, active):
        self._db.update_route(route_id, active=1 if active else 0)
        return True

    @_guard
    def delete_route(self, route_id):
        self._db.delete_route(route_id)
        return True

    # ------------------------------------------------------------ grid & history
    @_guard
    def get_grid(self, route_id):
        r = self._db.get_route(route_id)
        if not r:
            raise ApiError("That route no longer exists.")
        lengths = [int(x) for x in r["lengths"].split(",")]
        first = date.fromisoformat(r["first_dep"])
        last = date.fromisoformat(r["last_dep"])
        dates = [(first + timedelta(days=i)).isoformat() for i in range((last - first).days + 1)]
        latest = self._db.latest_cells(route_id)
        status = self._db.last_status_per_cell(route_id)
        today = date.today().isoformat()
        cells = {}
        for dep in dates:
            for n in lengths:
                key = f"{dep}|{n}"
                info = latest.get((dep, n), {})
                cur, prev = info.get("latest"), info.get("previous")
                st = status.get((dep, n))
                cells[key] = {
                    "past": dep < today,
                    "status": st["status"] if st else None,
                    "cheapest": cur and cur["cheapest"],
                    "cheapest_airlines": cur and cur["cheapest_airlines"],
                    "cheapest_stops": cur and cur["cheapest_stops"],
                    "nonstop": cur and cur["nonstop"],
                    "nonstop_airlines": cur and cur["nonstop_airlines"],
                    "checked_at": cur and cur["checked_at"],
                    "url": cur and cur["search_url"],
                    "prev_cheapest": prev and prev["cheapest"],
                    "prev_nonstop": prev and prev["nonstop"],
                }
        return {"route": r, "dates": dates, "lengths": lengths, "cells": cells}

    @_guard
    def get_history(self, route_id, dep, nights):
        return self._db.cell_history(route_id, dep, int(nights))

    @_guard
    def get_route_trend(self, route_id):
        return self._db.route_daily_low(route_id)

    # ------------------------------------------------------------ refresh control
    @_guard
    def refresh_now(self, route_id):
        self._r.refresh_now(int(route_id))
        return True

    @_guard
    def set_paused(self, paused):
        self._r.set_paused(bool(paused))
        return True

    @_guard
    def clear_block(self):
        self._r.clear_block()
        return True

    @_guard
    def get_status(self):
        notes = self._db.notifications(30)
        return {**self._r.status(),
                "notifications": notes,
                "unseen": sum(1 for n in notes if not n["seen"]),
                "now": datetime.now().isoformat(sep=" ", timespec="seconds")}

    @_guard
    def mark_seen(self):
        self._db.mark_notifications_seen()
        return True

    # ------------------------------------------------------------ settings & misc
    @_guard
    def get_settings(self):
        return {**self._db.get_settings(),
                "platform": sys.platform,
                "startup_supported": startup.supported(),
                "start_with_windows": startup.is_enabled()}

    @_guard
    def save_settings(self, data):
        delay = float(data.get("delay_seconds", 10))
        if delay < 4:
            raise ApiError("Use at least 4 seconds between searches.")
        backoff = float(data.get("block_backoff_minutes", 45))
        if backoff < 10:
            raise ApiError("Back off for at least 10 minutes after a block.")
        self._db.set_setting("delay_seconds", delay)
        self._db.set_setting("block_backoff_minutes", backoff)
        self._db.set_setting("desktop_notifications", "1" if data.get("desktop_notifications") else "0")
        self._db.set_setting("proxy", str(data.get("proxy") or "").strip())
        self._db.set_setting("keep_in_tray", "1" if data.get("keep_in_tray") else "0")
        want = bool(data.get("start_with_windows"))
        if startup.supported() and want != startup.is_enabled():
            try:
                startup.set_enabled(want)
            except OSError as e:
                raise ApiError(f"Couldn't change the start-at-login setting: {e}")
        return True

    @_guard
    def open_url(self, url):
        if not str(url).startswith("https://www.google.com/"):
            raise ApiError("Only Google Flights links can be opened.")
        webbrowser.open(url)
        return True
