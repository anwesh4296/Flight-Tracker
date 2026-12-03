"""One round-trip price search, via faster-flights (Google Flights).

search_cell() returns a plain dict so the rest of the app never touches
the scraper library directly. If Google changes and the library breaks,
this is the only file that needs fixing.

Set FLIGHT_TRACKER_MOCK=1 to use made-up prices (for UI work and testing).
"""

import hashlib
import os
import random
from datetime import date, datetime, timedelta

from .db import now_iso

MOCK = os.environ.get("FLIGHT_TRACKER_MOCK") == "1"


class Blocked(Exception):
    """Google refused the request. Caller should back off."""


CABINS = ("economy", "premium-economy", "business", "first")


def _google_url(origin, dest, dep, ret, adults=1, children=0, cabin="economy"):
    try:
        q = _build_query(origin, dest, dep, ret, adults, children, cabin)
        return q.url()
    except Exception:
        return (f"https://www.google.com/travel/flights?q=Flights%20from%20{origin}"
                f"%20to%20{dest}%20on%20{dep}%20through%20{ret}")


def _build_query(origin, dest, dep, ret, adults=1, children=0, cabin="economy"):
    from fast_flights import FlightQuery, Passengers, create_query
    return create_query(
        flights=[
            FlightQuery(date=dep, from_airport=origin, to_airport=dest),
            FlightQuery(date=ret, from_airport=dest, to_airport=origin),
        ],
        trip="round-trip",
        seat=cabin,
        passengers=Passengers(adults=adults, children=children),
        language="en-US",
        currency="USD",
    )


def search_cell(origin: str, dest: str, dep: str, nights: int, proxy: str | None = None,
                adults: int = 1, children: int = 0, cabin: str = "economy") -> dict:
    """Price one round trip for one airport pair. Prices are what Google shows
    for the whole party of travelers."""
    ret = (date.fromisoformat(dep) + timedelta(days=nights)).isoformat()
    if MOCK:
        return _mock(origin, dest, dep, nights, ret, adults, children, cabin)

    q = _build_query(origin, dest, dep, ret, adults, children, cabin)
    results, google_cheapest = _fetch_all_offers(q, proxy)

    offers = [f for f in results if getattr(f, "price", 0) and f.price > 0]
    base = {"checked_at": now_iso(), "search_url": q.url(), "offers": len(offers)}
    if not offers:
        if google_cheapest:
            return {**base, "status": "ok", "cheapest": int(google_cheapest),
                    "cheapest_airlines": "See Google Flights", "cheapest_stops": None,
                    "nonstop": None, "nonstop_airlines": None}
        return {**base, "status": "empty"}

    cheapest = min(offers, key=lambda f: f.price)
    nonstops = [f for f in offers if len(f.flights) == 1]
    ns = min(nonstops, key=lambda f: f.price) if nonstops else None
    out = {
        **base,
        "status": "ok",
        "cheapest": int(cheapest.price),
        "cheapest_airlines": ", ".join(cheapest.airlines),
        "cheapest_stops": max(len(cheapest.flights) - 1, 0),
        "nonstop": int(ns.price) if ns else None,
        "nonstop_airlines": ", ".join(ns.airlines) if ns else None,
    }
    # Google states its own lowest fare for the search. If it's lower than any
    # itinerary we could read, trust Google's number for the cheapest price.
    if google_cheapest and int(google_cheapest) < out["cheapest"]:
        out.update(cheapest=int(google_cheapest),
                   cheapest_airlines="See Google Flights", cheapest_stops=None)
    return out


def combine_results(results):
    """Merge searches for several airport pairs of one grid square.

    results: list of ((origin, dest), result dict). Returns one result dict
    with the cheapest fare and the cheapest nonstop across all pairs, and
    which pair each came from when there is more than one pair."""
    if len(results) == 1:
        return results[0][1]
    ok = [(pair, r) for pair, r in results if r.get("status") == "ok"]
    base = {"checked_at": max(r["checked_at"] for _, r in results),
            "offers": sum(r.get("offers") or 0 for _, r in results)}
    if not ok:
        return {**base, "status": "empty", "search_url": results[0][1].get("search_url")}
    (co, cd), best = min(ok, key=lambda x: x[1]["cheapest"])
    out = {**base, "status": "ok", "search_url": best["search_url"],
           "cheapest": best["cheapest"], "cheapest_airlines": best["cheapest_airlines"],
           "cheapest_stops": best["cheapest_stops"], "cheapest_route": f"{co}-{cd}",
           "nonstop": None, "nonstop_airlines": None, "nonstop_route": None}
    ns = [(pair, r) for pair, r in ok if r.get("nonstop") is not None]
    if ns:
        (no, nd), r = min(ns, key=lambda x: x[1]["nonstop"])
        out.update(nonstop=r["nonstop"], nonstop_airlines=r["nonstop_airlines"],
                   nonstop_route=f"{no}-{nd}")
    return out


BLOCK_MARKERS = ("unusual traffic", "/sorry/", "captcha", "detected unusual")


def _fetch_all_offers(q, proxy):
    """Fetch the Google Flights results page and read BOTH the 'Top departing
    flights' and 'Other departing flights' sections.

    fast_flights' get_flights() only reads the second section on this path,
    which misses the cheapest fare whenever Google puts it in the top section.
    Returns (offers, google_cheapest_price)."""
    import json
    from fast_flights import fetch_flights_html
    from fast_flights.parser import parse_payload
    from selectolax.lexbor import LexborHTMLParser

    try:
        html = fetch_flights_html(q, proxy=proxy)
    except RuntimeError as e:
        msg = str(e)
        if "HTTP 429" in msg or "HTTP 403" in msg or "rate-limited" in msg:
            raise Blocked(msg)
        raise

    script = LexborHTMLParser(html).css_first(r"script.ds\:1")
    if script is None:
        low = html.lower()
        if any(m in low for m in BLOCK_MARKERS):
            raise Blocked("Google showed a verification page")
        raise ValueError("No flight data on the page; Google may have changed its site.")

    js = script.text()
    payload = json.loads(js.split("data:", 1)[1].rsplit(",", 1)[0])
    results = parse_payload(payload, include_top_results=True)
    google_cheapest = None
    try:
        google_cheapest = results.metadata.shopping.cheapest_price
    except AttributeError:
        pass
    return results, google_cheapest


# ---------------------------------------------------------------- mock data
def _mock(origin, dest, dep, nights, ret, adults=1, children=0, cabin="economy"):
    seed = int(hashlib.md5(f"{origin}{dest}{dep}{nights}".encode()).hexdigest()[:8], 16)
    rng = random.Random(seed)
    d = date.fromisoformat(dep)
    weekend = 40 if d.weekday() in (4, 6) else 0
    holiday = 120 if (d.month == 12 and 18 <= d.day <= 31) or (d.month == 11 and 24 <= d.day <= 29) else 0
    base = 210 + weekend + holiday + nights * 6 + rng.randint(0, 60)
    # drift over time so history charts have something to show
    drift = int(25 * random.uniform(-1, 1))
    party = adults + 0.8 * children
    cabin_x = {"premium-economy": 1.6, "business": 3.2, "first": 4.5}.get(cabin, 1)
    cheapest = int(max(99, base + drift) * party * cabin_x)
    nonstop = cheapest + int(rng.choice([0, 45, 80, 120]) * party * cabin_x)
    airlines = rng.choice(["Frontier", "Spirit", "American", "Delta", "Southwest", "United"])
    return {
        "checked_at": now_iso(),
        "status": "ok",
        "search_url": _google_url(origin, dest, dep, ret, adults, children, cabin),
        "offers": rng.randint(6, 14),
        "cheapest": cheapest,
        "cheapest_airlines": airlines,
        "cheapest_stops": 0 if nonstop == cheapest else 1,
        "nonstop": nonstop,
        "nonstop_airlines": airlines if nonstop == cheapest else rng.choice(["Southwest", "American", "Frontier"]),
    }
