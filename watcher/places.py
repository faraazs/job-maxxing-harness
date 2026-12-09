"""Where the user lives and where they'd work in person, from watcher/config/places.yaml.

Location keys: "remote" (US remote), "home" (the home city) and one key per city in the file. PLACES_PATH points the
watcher at another file.
"""
import os
from pathlib import Path

import yaml

DEFAULT = Path(__file__).resolve().parent / "config" / "places.yaml"
HOME = "home"


def load(path=None):
    p = Path(path or os.environ.get("PLACES_PATH") or DEFAULT)
    d = yaml.safe_load(p.read_text()) or {}
    home = d.get("home") or {}
    cities = d.get("cities") or {}
    if HOME in cities or "remote" in cities:
        raise ValueError(f"{p}: 'home' and 'remote' are reserved keys")
    return home, cities


_home, _cities = load()

HOME_LINE = _home.get("line", "")
HOME_STATE = (_home.get("state") or "").lower()
ORDER = ["remote", *_cities, HOME]
CITIES = {**{k: c["pattern"] for k, c in _cities.items()}, HOME: _home.get("pattern") or r"(?!x)x"}
PAY_CITIES = {**CITIES, **{k: c["pay_pattern"] for k, c in _cities.items() if c.get("pay_pattern")}}
STATES = {**{k: (c["state"].lower(), c["abbr"]) for k, c in _cities.items()},
          HOME: (HOME_STATE, _home.get("abbr", ""))}
LINES = {**{k: c["line"] for k, c in _cities.items()}, HOME: HOME_LINE}
IN_PERSON_LINES = set(LINES.values())  # a location line where the in-person answer is yes
