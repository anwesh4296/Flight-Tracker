"""Airport lookup, backed by ui/airports.json (built by scripts/build_airports.py).

The interface uses the same file for its search box; Python uses it to check
codes and to show airport names in alerts."""

import json
import logging
from functools import lru_cache

from .paths import ui_dir

log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _data():
    try:
        raw = json.loads((ui_dir() / "airports.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        log.warning("Airport list unavailable, accepting any 3-letter code: %s", e)
        return None
    by_code, aliases = {}, {}
    for code, name, city, region, us, size, alias_list in raw["airports"]:
        by_code[code] = {"code": code, "name": name, "city": city, "region": region}
        for a in alias_list:
            aliases.setdefault(a, code)
    return {"by_code": by_code, "aliases": aliases, "metros": raw.get("metros", []), "raw": raw}


def raw_data():
    """The whole list, for the interface's search box."""
    d = _data()
    return d["raw"] if d else None


def available() -> bool:
    return _data() is not None


def resolve(code: str):
    """The airport's code as the list knows it, or None if unknown.
    Accepts alternate codes (an airport's old or local code)."""
    d = _data()
    code = code.strip().upper()
    if d is None:
        return code
    if code in d["by_code"]:
        return code
    return d["aliases"].get(code)


def get(code: str):
    d = _data()
    return d["by_code"].get(code) if d else None


def place(codes) -> str:
    """Readable name for one or more codes: a metro name, or the city."""
    codes = list(codes)
    d = _data()
    if not d:
        return "/".join(codes)
    if len(codes) > 1:
        for m in d["metros"]:
            if set(m["codes"]) == set(codes):
                return m["name"]
    cities = []
    for c in codes:
        a = d["by_code"].get(c)
        city = a["city"] if a and a["city"] else c
        if city not in cities:
            cities.append(city)
    return " / ".join(cities)
