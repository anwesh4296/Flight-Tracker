"""Builds ui/airports.json, the airport list behind the From/To search boxes.

Data comes from OurAirports (https://ourairports.com/data/, public domain).
Run it again to pick up new airports or code changes:

    python scripts/build_airports.py

It keeps airports that have an IATA code and scheduled passenger service:
every such airport in the US and its territories, and large and medium
airports everywhere else (so international routes still validate).
"""

import csv
import io
import json
import sys
import urllib.request
from datetime import date
from pathlib import Path

BASE = "https://davidmegginson.github.io/ourairports-data/"
OUT = Path(__file__).resolve().parent.parent / "ui" / "airports.json"

US_AREAS = {"US", "PR", "VI", "GU", "AS", "MP"}
SIZE = {"large_airport": 0, "medium_airport": 1, "small_airport": 2}

# Metro areas: picking one tracks every airport in it. Codes are looked up
# against the data (including alternate codes), so a renamed code still works.
METROS = [
    ("New York area", ["JFK", "LGA", "EWR"], ["nyc", "new york city", "manhattan"]),
    ("Washington, DC area", ["DCA", "IAD", "BWI"], ["dc", "was", "baltimore"]),
    ("Chicago area", ["ORD", "MDW"], ["chi"]),
    ("Los Angeles area", ["LAX", "BUR", "LGB", "SNA", "ONT"], ["la", "socal", "orange county"]),
    ("San Francisco Bay Area", ["SFO", "OAK", "SJC"], ["bay area", "sf", "san jose", "oakland"]),
    ("Dallas–Fort Worth area", ["DFW", "DAL"], ["dallas", "fort worth", "dfw"]),
    ("Houston area", ["IAH", "HOU"], ["hou"]),
    ("South Florida", ["MIA", "FLL", "PBI"], ["miami", "fort lauderdale", "palm beach"]),
    ("Orlando area", ["MCO", "SFB"], ["orlando", "disney"]),
    ("Tampa Bay area", ["TPA", "PIE"], ["tampa", "st. petersburg", "clearwater"]),
    ("Phoenix area", ["PHX", "AZA"], ["phoenix", "mesa"]),
    ("Boston area", ["BOS", "PVD", "MHT"], ["boston", "new england"]),
    ("Seattle area", ["SEA", "PAE"], ["seattle", "everett"]),
]


def fetch(name):
    with urllib.request.urlopen(BASE + name, timeout=60) as r:
        return list(csv.DictReader(io.StringIO(r.read().decode("utf-8"))))


def main():
    rows = fetch("airports.csv")
    regions = {r["code"]: r["name"] for r in fetch("regions.csv")}
    countries = {r["code"]: r["name"] for r in fetch("countries.csv")}

    airports, seen = [], set()
    for r in rows:
        code = r["iata_code"].strip().upper()
        if (len(code) != 3 or not code.isalpha() or r["scheduled_service"] != "yes"
                or r["type"] not in SIZE or code in seen):
            continue
        us = r["iso_country"] in US_AREAS
        if not us and r["type"] == "small_airport":
            continue
        seen.add(code)
        # Other 3-letter codes the airport is known by (old or local codes).
        aliases = sorted({k.strip().upper() for k in r["keywords"].split(",")
                          if len(k.strip()) == 3 and k.strip().isalpha()} - {code})
        if r["iso_country"] == "US":
            region = r["iso_region"].split("-", 1)[1]          # state, like "TX"
        else:                                                 # territory or country name
            region = countries.get(r["iso_country"], r["iso_country"])
        airports.append([code, r["name"].strip(), r["municipality"].strip(), region,
                         1 if us else 0, SIZE[r["type"]], aliases])

    # US first, then by size, so plain listings start with the likeliest picks.
    airports.sort(key=lambda a: (-a[4], a[5], a[0]))

    by_code = {a[0]: a[0] for a in airports}
    for a in airports:
        for alias in a[6]:
            by_code.setdefault(alias, a[0])
    metros = []
    for name, codes, aka in METROS:
        resolved = [by_code[c] for c in codes if c in by_code]
        missing = [c for c in codes if c not in by_code]
        if missing:
            print(f"warning: {name}: no airport found for {', '.join(missing)}", file=sys.stderr)
        if len(resolved) >= 2:
            metros.append({"name": name, "codes": resolved, "aka": aka})

    states = {k.split("-", 1)[1]: v for k, v in regions.items() if k.startswith("US-")}
    data = {
        "source": "OurAirports (ourairports.com), public domain",
        "built": date.today().isoformat(),
        "fields": ["code", "name", "city", "region", "us", "size", "aliases"],
        "airports": airports,
        "metros": metros,
        "states": states,
    }
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    us_count = sum(1 for a in airports if a[4])
    print(f"Wrote {OUT} with {len(airports)} airports ({us_count} in the US) "
          f"and {len(metros)} metro areas.")


if __name__ == "__main__":
    main()
