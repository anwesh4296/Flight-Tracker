"""SQLite storage: routes, every price check (history), alerts, settings."""

import sqlite3
import threading
from datetime import date, datetime, timedelta

SCHEMA = """
CREATE TABLE IF NOT EXISTS routes (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    origin          TEXT NOT NULL,          -- "AUS", or "JFK,LGA,EWR" for a metro area
    dest            TEXT NOT NULL,
    first_dep       TEXT NOT NULL,          -- YYYY-MM-DD
    last_dep        TEXT NOT NULL,          -- YYYY-MM-DD
    lengths         TEXT NOT NULL,          -- "3,4,5,7"
    refresh_hours   REAL NOT NULL DEFAULT 6,
    target_price    INTEGER,                -- alert when price <= this
    alert_nonstop   INTEGER NOT NULL DEFAULT 0, -- 1 = alert on nonstop price only
    active          INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT NOT NULL,
    last_refresh_at TEXT,
    adults          INTEGER NOT NULL DEFAULT 1,
    children        INTEGER NOT NULL DEFAULT 0,
    cabin           TEXT NOT NULL DEFAULT 'economy',
    weekdays        TEXT NOT NULL DEFAULT '' -- departure days, "0,4,5" (Mon=0); empty = every day
);

CREATE TABLE IF NOT EXISTS checks (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    route_id         INTEGER NOT NULL REFERENCES routes(id) ON DELETE CASCADE,
    dep              TEXT NOT NULL,
    nights           INTEGER NOT NULL,
    checked_at       TEXT NOT NULL,
    status           TEXT NOT NULL,         -- ok, empty, blocked, error
    cheapest         INTEGER,
    cheapest_airlines TEXT,
    cheapest_stops   INTEGER,
    nonstop          INTEGER,
    nonstop_airlines TEXT,
    offers           INTEGER,
    search_url       TEXT,
    cheapest_route   TEXT,                  -- "LGA-MCO" when the route has several airports
    nonstop_route    TEXT
);
CREATE INDEX IF NOT EXISTS ix_checks_cell ON checks(route_id, dep, nights, checked_at);

CREATE TABLE IF NOT EXISTS alerts_sent (
    route_id   INTEGER NOT NULL REFERENCES routes(id) ON DELETE CASCADE,
    dep        TEXT NOT NULL,
    nights     INTEGER NOT NULL,
    price      INTEGER NOT NULL,
    sent_at    TEXT NOT NULL,
    PRIMARY KEY (route_id, dep, nights)
);

CREATE TABLE IF NOT EXISTS notifications (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    route_id   INTEGER,
    message    TEXT NOT NULL,
    created_at TEXT NOT NULL,
    seen       INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

DEFAULT_SETTINGS = {
    "delay_seconds": "10",      # average pause between searches
    "block_backoff_minutes": "45",
    "desktop_notifications": "1",
    "keep_in_tray": "1",        # closing the window keeps checks running in the tray
    "ntfy_topic": "",           # phone alerts through ntfy.sh; empty = off
    "check_updates": "1",       # look for new releases on GitHub
}

# Columns added after the first release. Older databases get them on startup.
MIGRATIONS = {
    "routes": {
        "adults": "INTEGER NOT NULL DEFAULT 1",
        "children": "INTEGER NOT NULL DEFAULT 0",
        "cabin": "TEXT NOT NULL DEFAULT 'economy'",
        "weekdays": "TEXT NOT NULL DEFAULT ''",
    },
    "checks": {
        "cheapest_route": "TEXT",
        "nonstop_route": "TEXT",
    },
}


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


class DB:
    def __init__(self, path):
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        with self._lock:
            self.conn.execute("PRAGMA foreign_keys = ON")
            self.conn.execute("PRAGMA journal_mode = WAL")
            self.conn.executescript(SCHEMA)
            for table, cols in MIGRATIONS.items():
                have = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
                for col, decl in cols.items():
                    if col not in have:
                        self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
            for k, v in DEFAULT_SETTINGS.items():
                self.conn.execute(
                    "INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (k, v))
            self.conn.commit()

    # ---------- helpers ----------
    def _all(self, sql, args=()):
        with self._lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def _one(self, sql, args=()):
        with self._lock:
            r = self.conn.execute(sql, args).fetchone()
            return dict(r) if r else None

    def _exec(self, sql, args=()):
        with self._lock:
            cur = self.conn.execute(sql, args)
            self.conn.commit()
            return cur.lastrowid

    # ---------- settings ----------
    def get_settings(self) -> dict:
        return {r["key"]: r["value"] for r in self._all("SELECT * FROM settings")}

    def set_setting(self, key, value):
        self._exec("INSERT INTO settings(key, value) VALUES (?, ?) "
                   "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                   (key, str(value)))

    # ---------- routes ----------
    def list_routes(self):
        return self._all("SELECT * FROM routes ORDER BY created_at")

    def get_route(self, route_id):
        return self._one("SELECT * FROM routes WHERE id = ?", (route_id,))

    def add_route(self, origin, dest, first_dep, last_dep, lengths,
                  refresh_hours=6, target_price=None, alert_nonstop=False,
                  adults=1, children=0, cabin="economy", weekdays=""):
        return self._exec(
            "INSERT INTO routes(origin, dest, first_dep, last_dep, lengths, refresh_hours,"
            " target_price, alert_nonstop, created_at, adults, children, cabin, weekdays)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (origin, dest, first_dep, last_dep, lengths, refresh_hours,
             target_price, int(bool(alert_nonstop)), now_iso(),
             adults, children, cabin, weekdays))

    def update_route(self, route_id, **fields):
        allowed = {"first_dep", "last_dep", "lengths", "refresh_hours",
                   "target_price", "alert_nonstop", "active", "last_refresh_at",
                   "weekdays"}
        sets = {k: v for k, v in fields.items() if k in allowed}
        if not sets:
            return
        cols = ", ".join(f"{k} = ?" for k in sets)
        self._exec(f"UPDATE routes SET {cols} WHERE id = ?", (*sets.values(), route_id))

    def delete_route(self, route_id):
        self._exec("DELETE FROM routes WHERE id = ?", (route_id,))

    # ---------- checks ----------
    def add_check(self, route_id, dep, nights, result: dict):
        return self._exec(
            "INSERT INTO checks(route_id, dep, nights, checked_at, status, cheapest,"
            " cheapest_airlines, cheapest_stops, nonstop, nonstop_airlines, offers, search_url,"
            " cheapest_route, nonstop_route)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (route_id, dep, nights, result.get("checked_at") or now_iso(),
             result["status"], result.get("cheapest"), result.get("cheapest_airlines"),
             result.get("cheapest_stops"), result.get("nonstop"),
             result.get("nonstop_airlines"), result.get("offers"),
             result.get("search_url"), result.get("cheapest_route"),
             result.get("nonstop_route")))

    def latest_cells(self, route_id):
        """Latest successful check per cell, plus the one before it (for trend)."""
        rows = self._all(
            """
            SELECT * FROM (
                SELECT c.*, ROW_NUMBER() OVER (
                    PARTITION BY dep, nights ORDER BY checked_at DESC, id DESC) AS rn
                FROM checks c
                WHERE route_id = ? AND status = 'ok'
            ) WHERE rn <= 2
            """, (route_id,))
        cells = {}
        for r in rows:
            key = (r["dep"], r["nights"])
            if r["rn"] == 1:
                cells.setdefault(key, {}).update(latest=r)
            else:
                cells.setdefault(key, {}).update(previous=r)
        return cells

    def last_status_per_cell(self, route_id):
        rows = self._all(
            """SELECT dep, nights, status, checked_at FROM checks c
               WHERE route_id = ? AND id = (
                 SELECT MAX(id) FROM checks c2
                 WHERE c2.route_id = c.route_id AND c2.dep = c.dep AND c2.nights = c.nights)
            """, (route_id,))
        return {(r["dep"], r["nights"]): r for r in rows}

    def cell_history(self, route_id, dep, nights):
        return self._all(
            "SELECT checked_at, cheapest, nonstop, cheapest_airlines, nonstop_airlines"
            " FROM checks WHERE route_id = ? AND dep = ? AND nights = ? AND status = 'ok'"
            " ORDER BY checked_at", (route_id, dep, nights))

    def cell_stats(self, route_id):
        """Lowest and average price ever seen per cell, for deal context."""
        rows = self._all(
            "SELECT dep, nights, COUNT(*) AS n, MIN(cheapest) AS low, AVG(cheapest) AS avg,"
            " MIN(nonstop) AS ns_low, AVG(nonstop) AS ns_avg FROM checks"
            " WHERE route_id = ? AND status = 'ok' GROUP BY dep, nights", (route_id,))
        return {(r["dep"], r["nights"]): r for r in rows}

    def route_daily_low(self, route_id):
        """Lowest price seen across the whole grid, per day, for a route trend line."""
        return self._all(
            "SELECT substr(checked_at, 1, 10) AS day, MIN(cheapest) AS low,"
            " MIN(nonstop) AS nonstop_low FROM checks"
            " WHERE route_id = ? AND status = 'ok' GROUP BY day ORDER BY day", (route_id,))

    # ---------- alerts ----------
    def last_alert(self, route_id, dep, nights):
        return self._one("SELECT * FROM alerts_sent WHERE route_id = ? AND dep = ? AND nights = ?",
                         (route_id, dep, nights))

    def record_alert(self, route_id, dep, nights, price):
        self._exec(
            "INSERT INTO alerts_sent(route_id, dep, nights, price, sent_at) VALUES (?,?,?,?,?)"
            " ON CONFLICT(route_id, dep, nights) DO UPDATE SET price = excluded.price,"
            " sent_at = excluded.sent_at", (route_id, dep, nights, price, now_iso()))

    def clear_alerts(self, route_id):
        self._exec("DELETE FROM alerts_sent WHERE route_id = ?", (route_id,))

    def add_notification(self, route_id, message):
        return self._exec("INSERT INTO notifications(route_id, message, created_at)"
                          " VALUES (?,?,?)", (route_id, message, now_iso()))

    def notifications(self, limit=30):
        return self._all("SELECT * FROM notifications ORDER BY id DESC LIMIT ?", (limit,))

    def mark_notifications_seen(self):
        self._exec("UPDATE notifications SET seen = 1 WHERE seen = 0")


def parse_weekdays(value) -> set:
    """"0,4,5" -> {0, 4, 5} (Mon=0). Empty means every day."""
    return {int(x) for x in str(value or "").split(",") if x.strip()}


def departure_dates(route, today=None):
    """Departure dates in the route's window that fall on its chosen weekdays."""
    first = date.fromisoformat(route["first_dep"])
    if today:
        first = max(first, today)
    last = date.fromisoformat(route["last_dep"])
    days = parse_weekdays(route.get("weekdays"))
    out = []
    d = first
    while d <= last:
        if not days or d.weekday() in days:
            out.append(d)
        d += timedelta(days=1)
    return out


def cells_for_route(route, today=None):
    """All (departure date, nights) cells for a route, skipping past dates."""
    lengths = [int(x) for x in str(route["lengths"]).split(",") if x.strip()]
    return [(d.isoformat(), n)
            for d in departure_dates(route, today or date.today())
            for n in lengths]


def route_pairs(route):
    """Every (origin, destination) airport pair a route searches."""
    return [(o, d) for o in str(route["origin"]).split(",")
            for d in str(route["dest"]).split(",")]
