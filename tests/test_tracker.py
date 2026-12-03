"""Tests for route checks, the grid, multi-airport results, alerts and the
database migration. Run with:  python -m pytest tests"""

import sqlite3
from datetime import date, timedelta

import pytest

from tracker import airports, notify, scheduler
from tracker.api import Api, ApiError, _clean_route
from tracker.db import DB, cells_for_route, route_pairs
from tracker.search import combine_results

SOON = date.today() + timedelta(days=10)


def route_data(**kw):
    d = {"origin": "AUS", "dest": "MCO", "first_dep": SOON.isoformat(),
         "last_dep": (SOON + timedelta(days=6)).isoformat(), "lengths": "3, 5"}
    d.update(kw)
    return d


@pytest.fixture
def db(tmp_path):
    return DB(tmp_path / "t.db")


# ------------------------------------------------------------ airports
def test_airport_codes_resolve_including_alternate_codes():
    assert airports.available()
    assert airports.resolve("mco") == "MCO"
    assert airports.resolve("PBI") == "DJT"      # Google Flights uses DJT now
    assert airports.resolve("ZZQ") is None


def test_metro_name():
    assert airports.place(["LGA", "JFK", "EWR"]) == "New York area"
    assert airports.place(["AUS"]) == "Austin"


# ------------------------------------------------------------ route checks
def test_clean_route_basic():
    out = _clean_route(route_data(origin="aus", dest="mco"))
    assert out["origin"] == "AUS" and out["dest"] == "MCO"
    assert out["adults"] == 1 and out["cabin"] == "economy" and out["weekdays"] == ""


def test_clean_route_metro_and_alias():
    out = _clean_route(route_data(origin="JFK,LGA,EWR", dest="PBI"))
    assert out["origin"] == "JFK,LGA,EWR" and out["dest"] == "DJT"


def test_unknown_airport_rejected():
    with pytest.raises(ApiError, match="ZZQ"):
        _clean_route(route_data(origin="ZZQ"))


def test_same_airport_both_sides_rejected():
    with pytest.raises(ApiError, match="both sides"):
        _clean_route(route_data(origin="AUS,MCO", dest="MCO"))


def test_too_many_pairs_rejected():
    with pytest.raises(ApiError, match="airport pairs"):
        _clean_route(route_data(origin="JFK,LGA,EWR", dest="MCO,SFB,TPA"))


@pytest.mark.parametrize("adults,children", [(0, 1), (5, 5), ("x", 0)])
def test_bad_travelers_rejected(adults, children):
    with pytest.raises(ApiError):
        _clean_route(route_data(adults=adults, children=children))


def test_weekdays_all_or_none_mean_every_day():
    assert _clean_route(route_data(weekdays=list(range(7))))["weekdays"] == ""
    assert _clean_route(route_data(weekdays=[]))["weekdays"] == ""
    assert _clean_route(route_data(weekdays=[5, 4]))["weekdays"] == "4,5"


def test_weekdays_with_no_matching_date_rejected():
    monday = SOON + timedelta(days=(7 - SOON.weekday()) % 7)
    with pytest.raises(ApiError, match="days you picked"):
        _clean_route(route_data(first_dep=monday.isoformat(), last_dep=monday.isoformat(),
                                weekdays=[4]))


# ------------------------------------------------------------ grid
def test_cells_follow_weekdays():
    r = {"first_dep": SOON.isoformat(), "last_dep": (SOON + timedelta(days=13)).isoformat(),
         "lengths": "3,4", "weekdays": "4,5"}
    cells = cells_for_route(r)
    assert len(cells) == 2 * 2 * 2          # 2 Fridays, 2 Saturdays, 2 lengths
    assert all(date.fromisoformat(d).weekday() in (4, 5) for d, _ in cells)


def test_route_pairs():
    assert route_pairs({"origin": "JFK,LGA", "dest": "MCO,SFB"}) == [
        ("JFK", "MCO"), ("JFK", "SFB"), ("LGA", "MCO"), ("LGA", "SFB")]


def test_size_limit_counts_airport_pairs(db):
    api = Api(db, refresher=type("R", (), {"refresh_now": lambda self, rid: None})())
    res = api.add_route(route_data(origin="JFK,LGA,EWR", dest="MCO,SFB",
                                   last_dep=(SOON + timedelta(days=100)).isoformat(),
                                   lengths="3,4"))
    assert not res["ok"] and "searches" in res["error"]


# ------------------------------------------------------------ multi-airport results
def ok(cheapest, nonstop=None, airline="X"):
    return {"status": "ok", "checked_at": "2026-01-01 10:00:00", "offers": 3,
            "search_url": f"u{cheapest}", "cheapest": cheapest, "cheapest_airlines": airline,
            "cheapest_stops": 1, "nonstop": nonstop, "nonstop_airlines": airline if nonstop else None}


def test_combine_picks_cheapest_and_cheapest_nonstop_separately():
    out = combine_results([(("JFK", "MCO"), ok(300, 320, "Delta")),
                           (("LGA", "MCO"), ok(250, None, "Spirit")),
                           (("EWR", "MCO"), ok(280, 290, "United"))])
    assert (out["cheapest"], out["cheapest_route"], out["search_url"]) == (250, "LGA-MCO", "u250")
    assert (out["nonstop"], out["nonstop_route"], out["nonstop_airlines"]) == (290, "EWR-MCO", "United")
    assert out["offers"] == 9


def test_combine_all_empty():
    empty = {"status": "empty", "checked_at": "2026-01-01 10:00:00", "offers": 0, "search_url": "u"}
    assert combine_results([(("A", "B"), empty), (("C", "B"), empty)])["status"] == "empty"


def test_combine_single_pair_unchanged():
    r = ok(200)
    assert combine_results([(("AUS", "MCO"), r)]) is r


# ------------------------------------------------------------ alerts
def test_alert_sends_phone_push_once_per_lower_price(db, monkeypatch):
    sent = []
    monkeypatch.setattr(scheduler, "desktop_notify", lambda *a: None)
    monkeypatch.setattr(scheduler, "phone_notify", lambda *a: sent.append(a))
    db.set_setting("ntfy_topic", "flights-test")
    rid = db.add_route("JFK,LGA", "MCO", SOON.isoformat(), SOON.isoformat(), "3",
                       target_price=300)
    r = scheduler.Refresher(db)
    dep = SOON.isoformat()
    r._maybe_alert(rid, dep, 3, {**ok(280), "cheapest_route": "LGA-MCO"})
    r._maybe_alert(rid, dep, 3, {**ok(290), "cheapest_route": "LGA-MCO"})   # higher: no alert
    r._maybe_alert(rid, dep, 3, {**ok(260), "cheapest_route": "JFK-MCO"})
    assert len(sent) == 2
    topic, title, msg, url = sent[0]
    assert topic == "flights-test" and url == "u280"
    assert "New York to MCO" in msg and "LGA to MCO" in msg


def test_ntfy_topic_validation():
    assert notify.ntfy_url("flights-abc_1") == "https://ntfy.sh/flights-abc_1"
    assert notify.ntfy_url("https://ntfy.example.com/mine/") == "https://ntfy.example.com/mine"
    assert notify.ntfy_url("bad topic") is None
    assert notify.ntfy_url("http://insecure.example/x") is None


# ------------------------------------------------------------ deal context & migration
def test_cell_stats(db):
    rid = db.add_route("AUS", "MCO", SOON.isoformat(), SOON.isoformat(), "3")
    for p in (300, 250, 350):
        db.add_check(rid, SOON.isoformat(), 3, ok(p))
    s = db.cell_stats(rid)[(SOON.isoformat(), 3)]
    assert (s["n"], s["low"], round(s["avg"])) == (3, 250, 300)


def test_old_database_is_migrated(tmp_path):
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE routes (id INTEGER PRIMARY KEY AUTOINCREMENT, origin TEXT NOT NULL,
            dest TEXT NOT NULL, first_dep TEXT NOT NULL, last_dep TEXT NOT NULL,
            lengths TEXT NOT NULL, refresh_hours REAL NOT NULL DEFAULT 6, target_price INTEGER,
            alert_nonstop INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL, last_refresh_at TEXT);
        CREATE TABLE checks (id INTEGER PRIMARY KEY AUTOINCREMENT, route_id INTEGER NOT NULL,
            dep TEXT NOT NULL, nights INTEGER NOT NULL, checked_at TEXT NOT NULL,
            status TEXT NOT NULL, cheapest INTEGER, cheapest_airlines TEXT, cheapest_stops INTEGER,
            nonstop INTEGER, nonstop_airlines TEXT, offers INTEGER, search_url TEXT);
        INSERT INTO routes(origin, dest, first_dep, last_dep, lengths, created_at)
            VALUES ('AUS', 'MCO', '2027-01-01', '2027-01-05', '3', '2026-01-01');
    """)
    con.commit()
    con.close()
    db = DB(path)
    r = db.list_routes()[0]
    assert (r["adults"], r["children"], r["cabin"], r["weekdays"]) == (1, 0, "economy", "")
    db.add_check(r["id"], "2027-01-01", 3, {**ok(200), "cheapest_route": "AUS-MCO"})


# ------------------------------------------------------------ update check
def test_version_comparison():
    from tracker.updates import is_newer
    assert is_newer("1.2.0", "1.1.0")
    assert is_newer("v1.10.0", "1.9.3")
    assert not is_newer("1.1.0", "1.1.0")
    assert not is_newer("1.0.9", "1.1.0")


def test_update_status_reports_newer_release(monkeypatch):
    from tracker import updates
    monkeypatch.setattr(updates, "REPO", "someone/Flight-Tracker")
    monkeypatch.setattr(updates, "_state", {"checked": 9e18, "latest": "99.0.0", "url": "https://x"})
    assert updates.status()["update"] == "99.0.0"
    assert updates.status(enabled=False)["update"] is None
