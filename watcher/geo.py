"""Location strings -> location keys: remote (US), the cities in watcher/config/places.yaml, and home."""
import re

from watcher import places
from watcher.regions import NONUS_RE, REMOTE_RE, US_RE

ORDER = places.ORDER
CITIES = places.CITIES
CITY_RE = {k: re.compile(v, re.I) for k, v in CITIES.items()}
SPLIT = re.compile(r"\s*(?:\||;|•|/| or |\n)\s*")
STATES = {
    "alabama", "alaska", "arizona", "arkansas", "california", "colorado", "connecticut", "delaware", "florida", "georgia",
    "hawaii", "idaho", "illinois", "indiana", "iowa", "kansas", "kentucky", "louisiana", "maine", "maryland",
    "massachusetts", "michigan", "minnesota", "mississippi", "missouri", "montana", "nebraska", "nevada", "new hampshire",
    "new jersey", "new mexico", "new york", "north carolina", "north dakota", "ohio", "oklahoma", "oregon", "pennsylvania",
    "rhode island", "south carolina", "south dakota", "tennessee", "texas", "utah", "vermont", "virginia", "washington",
    "west virginia", "wisconsin", "wyoming", "district of columbia", "washington dc", "washington d.c.", "dc", "d.c."}
HOME_STATE = places.HOME_STATE


def _remote_us(part, whole_is_remote):
    us, nonus = bool(US_RE.search(part)), bool(NONUS_RE.search(part))
    if nonus and not us:
        return False
    if REMOTE_RE.search(part):
        return True
    return whole_is_remote and us


def _state_list(part):
    """The states of a part made only of two or more full state names ("Texas, Illinois, New York"), else None."""
    one_place = re.sub(r"\bwashington,\s*(d\.?c\.?)(?=,|$)", r"\1", part.strip().lower())  # the city, not two states
    names = [x.strip() for x in one_place.split(",")]
    if len(names) < 2 or not all(n in STATES for n in names):
        return None
    dc = {"district of columbia", "washington dc", "washington d.c.", "dc", "d.c."}
    found = {"dc" if n in dc else n for n in names}
    return found if len(found) >= 2 else None


def all_keys(location, workplace):
    loc = location or ""
    is_remote = (workplace or "").lower() == "remote"
    keys = set()
    parts = [p for p in SPLIT.split(loc) if p.strip()] or [""]
    for part in parts:
        states = _state_list(part)
        if states:  # remote for residents of the listed states; New York here is the state, not the city
            if HOME_STATE in states:
                keys.add("remote")
            continue
        if _remote_us(part, is_remote) or (is_remote and not part.strip()):
            keys.add("remote")
        for k, rx in CITY_RE.items():
            if rx.search(part):
                keys.add(k)
    return [k for k in ORDER if k in keys]


def best_key(location, workplace, enabled):
    keys = all_keys(location, workplace)
    for k in enabled:  # home counts only when enabled, like any other city
        if k in keys:
            return k
    return None


# What the posting text says about where the work happens. Only plain statements count: a line that starts
# "On-site in New York", "This role is fully remote", "in the office 4 days per week". Conditional boilerplate
# ("If this role is remote, ...") and tags ("#BI-Remote") don't.
_ONSITE = re.compile(r"^[\s•*-]*(?:on-?site|in-office|in office|in-person|in person)\s+in\b"
                     r"|\b(?:this|the) (?:role|position|job) is (?:fully |100% )?(?:on-?site|in-office|in-person|in person)\b", re.I | re.M)
_REMOTE = re.compile(r"^[\s•*-]*remote[\s,:-]*(?:usa|us|u\.s\.|united states)\b"
                     r"|\b(?:this|the) (?:role|position|job) is (?:fully |100% )?remote\b"
                     r"|\bthis is a (?:fully |100% )?remote (?:role|position|job)\b", re.I | re.M)
_DAYS = r"(\d|one|two|three|four|five)"
_OFFICE_DAYS = re.compile(r"\b(?:in|into|at) (?:the|our) office,? " + _DAYS + r" days? (?:per|a|each) week"
                          r"|\b" + _DAYS + r" days? (?:per|a|each) week (?:in|at) (?:the|our) office", re.I)
_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}


def _plain(rx, text):
    """Matches of rx that aren't inside an 'if ...' clause on the same line."""
    out = []
    for m in rx.finditer(text):
        line_start = text.rfind("\n", 0, m.start()) + 1
        if not re.search(r"\bif\b", text[line_start:m.start()], re.I):
            out.append(m)
    return out


def effective_workplace(text, workplace):
    """The work mode to use: plain statements in the posting text beat the ATS flag. Returns "OnSite", "Hybrid",
    "Remote", the ATS value when the text says nothing, or None when the text says both on-site and remote."""
    t = text or ""
    days = [int(_WORDS.get(x.lower(), x)) for m in _plain(_OFFICE_DAYS, t) for x in m.groups() if x]
    hybrid = any(d < 5 for d in days)
    onsite = bool(_plain(_ONSITE, t)) or any(d >= 5 for d in days)
    remote = bool(_plain(_REMOTE, t))
    if remote and (onsite or hybrid):
        return None
    if hybrid:
        return "Hybrid"
    if onsite:
        return "OnSite"
    if remote:
        return "Remote"
    return workplace
