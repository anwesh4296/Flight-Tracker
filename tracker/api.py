"""The methods the UI calls. Exposed to JavaScript by pywebview
(window.pywebview.api.<method>) or, in browser dev mode, over HTTP."""

import re
import sys
import webbrowser
from datetime import date, datetime, timedelta

from . import airports, startup, updates
from .db import DB, cells_for_route, departure_dates, parse_weekdays, route_pairs
from .notify import ntfy_url, phone_notify
from .scheduler import Refresher
from .search import CABINS

IATA = re.compile(r"^[A-Z]{3}$")
MAX_CELLS = 400          # searches per full refresh (grid squares x airport pairs)
MAX_PER_SIDE = 5
MAX_PAIRS = 6


class ApiError(Exception):
    pass


def _clean_airports(value, side) -> list:
    """"jfk, LGA" -> ["JFK", "LGA"], checked against the airport list."""
    raw = [c.strip().upper() for c in re.split(r"[,\s/]+", str(value or "")) if c.strip()]
    if not raw:
        raise ApiError(f"Pick a {side} airport. Type a city, airport name or code.")
    codes = []
    for c in raw:
        if not IATA.match(c):
            raise ApiError(f"\"{c}\" isn't an airport code. Type a city or airport name "
                           "and pick from the list.")
        known = airports.resolve(c)
        if not known:
            raise ApiError(f"{c} isn't an airport with scheduled flights that the app "
                           "knows. Type a city or airport name and pick from the list.")
        if known not in codes:
            codes.append(known)
    if len(codes) > MAX_PER_SIDE:
        raise ApiError(f"Use at most {MAX_PER_SIDE} {side} airports.")
    return codes


def _clean_route(data: dict, partial=False) -> dict:
    out = {}
    if not partial:
        o = _clean_airports(data.get("origin"), "departure")
        d = _clean_airports(data.get("dest"), "arrival")
        if set(o) & set(d):
            raise ApiError("The same airport is on both sides of the trip.")
        if len(o) * len(d) > MAX_PAIRS:
            raise ApiError(f"That's {len(o) * len(d)} airport pairs to search for every "
                           f"date. Keep it to {MAX_PAIRS} or fewer by removing some airports.")
        try:
            adults = int(data.get("adults") if data.get("adults") not in (None, "") else 1)
            children = int(data.get("children") or 0)
        except (TypeError, ValueError):
            raise ApiError("Enter the number of travelers as whole numbers.")
        if adults < 1 or children < 0 or adults + children > 9:
            raise ApiError("Travelers must be 1 to 9 people, including at least one adult.")
        cabin = str(data.get("cabin") or "economy")
        if cabin not in CABINS:
            raise ApiError("Pick a cabin class from the list.")
        out.update(origin=",".join(o), dest=",".join(d), adults=adults,
                   children=children, cabin=cabin)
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
    wd = data.get("weekdays", "")
    if isinstance(wd, (list, tuple)):
        wd = ",".join(map(str, wd))
    try:
        days = parse_weekdays(wd)
    except ValueError:
        raise ApiError("Pick departure days from the list.")
    if not days <= set(range(7)):
        raise ApiError("Pick departure days from the list.")
    weekdays = "" if len(days) in (0, 7) else ",".join(map(str, sorted(days)))
    out.update(first_dep=first.isoformat(), last_dep=last.isoformat(),
               lengths=",".join(map(str, lengths)), refresh_hours=refresh,
               target_price=target, alert_nonstop=1 if data.get("alert_nonstop") else 0,
               weekdays=weekdays)
    if not departure_dates(out):
        raise ApiError("None of the dates in that window fall on the days you picked.")
    return out


def _check_size(route):
    """Searches per full refresh must stay under MAX_CELLS."""
    cells = len(cells_for_route(route))
    pairs = len(route_pairs(route))
    if cells * pairs > MAX_CELLS:
        what = f"{cells} date and trip-length combinations"
        if pairs > 1:
            what += f" across {pairs} airport pairs ({cells * pairs} searches)"
        raise ApiError(f"That's {what}. Keep it under {MAX_CELLS} searches (fewer dates, "
                       "departure days, trip lengths or airports) so refreshes stay reasonable.")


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
            live_keys = set(cells)
            latest = self._db.latest_cells(r["id"])
            live = {k: v["latest"] for k, v in latest.items()
                    if k in live_keys and "latest" in v}
            best = min((c["cheapest"] for c in live.values() if c["cheapest"]), default=None)
            best_ns = min((c["nonstop"] for c in live.values() if c["nonstop"]), default=None)
            stats = self._db.cell_stats(r["id"])
            best_ever = min((s["low"] for k, s in stats.items()
                             if k in live_keys and s["low"]), default=None)
            searches = len(cells) * len(route_pairs(r))
            out.append({**r, "cells": len(cells), "priced": len(live), "best": best,
                        "best_nonstop": best_ns, "best_ever": best_ever,
                        "origin_name": airports.place(r["origin"].split(",")),
                        "dest_name": airports.place(r["dest"].split(",")),
                        "minutes_per_refresh": round(searches * (delay + 3) / 60),
                        "expired": date.fromisoformat(r["last_dep"]) < date.today()})
        return out

    @_guard
    def add_route(self, data):
        clean = _clean_route(data)
        _check_size(clean)
        rid = self._db.add_route(**clean)
        self._r.refresh_now(rid)
        return rid

    @_guard
    def update_route(self, route_id, data):
        clean = _clean_route(data, partial=True)
        old = self._db.get_route(route_id)
        if not old:
            raise ApiError("That route no longer exists.")
        _check_size({**old, **clean})
        self._db.update_route(route_id, **clean)
        if (old["target_price"] != clean["target_price"]
                or old["alert_nonstop"] != clean["alert_nonstop"]):
            self._db.clear_alerts(route_id)
        if (old["first_dep"], old["last_dep"], old["lengths"], old["weekdays"]) != (
                clean["first_dep"], clean["last_dep"], clean["lengths"], clean["weekdays"]):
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
        dates = [d.isoformat() for d in departure_dates(r)]
        latest = self._db.latest_cells(route_id)
        status = self._db.last_status_per_cell(route_id)
        stats = self._db.cell_stats(route_id)
        today = date.today().isoformat()
        cells = {}
        for dep in dates:
            for n in lengths:
                key = f"{dep}|{n}"
                info = latest.get((dep, n), {})
                cur, prev = info.get("latest"), info.get("previous")
                st = status.get((dep, n))
                hist = stats.get((dep, n)) or {}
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
                    "cheapest_route": cur and cur["cheapest_route"],
                    "nonstop_route": cur and cur["nonstop_route"],
                    # deal context: every successful check of this square
                    "checks": hist.get("n", 0),
                    "low": hist.get("low"),
                    "avg": hist.get("avg") and round(hist["avg"]),
                    "ns_low": hist.get("ns_low"),
                    "ns_avg": hist.get("ns_avg") and round(hist["ns_avg"]),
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
        upd = updates.status(self._db.get_settings().get("check_updates", "1") == "1")
        return {**self._r.status(),
                "update": upd["update"], "update_url": upd["url"],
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
                "version": updates.__version__,
                "updates_supported": bool(updates.REPO),
                "startup_supported": startup.supported(),
                "start_with_windows": startup.is_enabled()}

    @_guard
    def get_airports(self):
        return airports.raw_data()

    @_guard
    def send_test_alert(self, topic):
        if not ntfy_url(topic):
            raise ApiError("Use a topic name of letters, numbers, - or _ (up to 64), "
                           "or a full https:// link to your own ntfy server.")
        try:
            phone_notify(topic, "Flight Tracker", "Test alert: phone alerts are working.")
        except Exception as e:
            raise ApiError(f"Couldn't reach ntfy: {e}")
        return True

    @_guard
    def save_settings(self, data):
        delay = float(data.get("delay_seconds", 10))
        if delay < 4:
            raise ApiError("Use at least 4 seconds between searches.")
        backoff = float(data.get("block_backoff_minutes", 45))
        if backoff < 10:
            raise ApiError("Back off for at least 10 minutes after a block.")
        topic = str(data.get("ntfy_topic") or "").strip()
        if topic and not ntfy_url(topic):
            raise ApiError("Use a phone alert topic of letters, numbers, - or _ (up to 64), "
                           "or a full https:// link to your own ntfy server.")
        self._db.set_setting("delay_seconds", delay)
        self._db.set_setting("block_backoff_minutes", backoff)
        self._db.set_setting("desktop_notifications", "1" if data.get("desktop_notifications") else "0")
        self._db.set_setting("proxy", str(data.get("proxy") or "").strip())
        self._db.set_setting("keep_in_tray", "1" if data.get("keep_in_tray") else "0")
        self._db.set_setting("ntfy_topic", topic)
        self._db.set_setting("check_updates", "1" if data.get("check_updates") else "0")
        want = bool(data.get("start_with_windows"))
        if startup.supported() and want != startup.is_enabled():
            try:
                startup.set_enabled(want)
            except OSError as e:
                raise ApiError(f"Couldn't change the start-at-login setting: {e}")
        return True

    @_guard
    def open_url(self, url):
        url = str(url)
        rel = updates.releases_url()
        if not (url.startswith("https://www.google.com/") or (rel and url.startswith(rel))):
            raise ApiError("Only Google Flights and release links can be opened.")
        webbrowser.open(url)
        return True
