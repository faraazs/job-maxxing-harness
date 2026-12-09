"""Posted base-salary range for a posting: structured ATS comp first, then a $ range in the text. range_for picks,
among several ranges by place (pay zones), the one for where the user applies from."""
import re
from typing import NamedTuple, Optional

from watcher import places
from watcher.geo import CITIES

MONEY = re.compile(r"\$\s?(\d{2,3}(?:,\d{3})|\d{2,3}(?:\.\d+)?\s?[kK])\s*(?:USD)?\s*(?:-|–|—|to)\s*\$?\s?(\d{2,3}(?:,\d{3})|\d{2,3}(?:\.\d+)?\s?[kK])")


def _money(s):
    s = s.replace(",", "").replace(" ", "")
    if s[-1] in "kK":
        return int(float(s[:-1]) * 1000)
    v = float(s)
    return int(v * 1000) if v < 1000 else int(v)


def _hourly(c):
    return "hour" in str(c.get("interval", "")).lower()


def _entries(comp):
    """The usable structured ranges, in order: (min, max, title or None). Hourly and non-USD entries don't count."""
    out = []
    for c in comp or []:
        if _hourly(c):
            continue
        cur = c.get("currencyCode") or c.get("currency") or c.get("currency_type") or "USD"
        if cur != "USD":
            continue
        for a, b, div in (("minValue", "maxValue", 1), ("min_cents", "max_cents", 100), ("min", "max", 1)):
            if c.get(a) is not None and c.get(b) is not None:
                out.append((int(c[a]) // div, int(c[b]) // div, c.get("title") or None))
                break
    return out


def posted_range(p):
    e = _entries(p.comp)
    if e:
        return e[0][:2]
    m = MONEY.search(p.text or "")
    if m:
        lo, hi = _money(m.group(1)), _money(m.group(2))
        if 20000 <= lo <= hi <= 2000000:
            return lo, hi
    return None


# Pay posted, but not as an annual USD range: an hourly range, or one in another currency. The currency prefixes are
# case-sensitive, so "a $50" in prose isn't one.
_HOURLY_TEXT = re.compile(r"\$\s?\d{1,3}(?:\.\d{1,2})?\s*(?:-|–|—|to)\s*\$?\s?\d{1,3}(?:\.\d{1,2})?\s*"
                          r"(?:/\s*(?:hr|hour)\b|per\s+hour|an\s+hour|hourly)", re.I)
_FOREIGN_TEXT = re.compile(r"(?:£|€|\b(?:CA|C|AU|A|NZ)\$)\s?\d|\b\d[\d,.]*\s?[kK]?\s?(?:GBP|EUR|CAD|AUD)\b")
_VALUES = ("minValue", "maxValue", "min_cents", "max_cents", "min", "max")


def other_pay_posted(p):
    """Whether the posting gives pay only in a form the annual answer can't use: an hourly range or another currency,
    in the structured comp or the text. Only meaningful when posted_range(p) is None."""
    if any(c.get(a) is not None for c in p.comp or [] for a in _VALUES) and not _entries(p.comp):
        return True
    t = p.text or ""
    return bool(_HOURLY_TEXT.search(t) or _FOREIGN_TEXT.search(t))


class Range(NamedTuple):
    lo: int
    hi: int
    label: Optional[str] = None  # the zone or tier picked, by the place it names; None when nothing was picked
    choices: int = 1  # how many ranges the posting lists


# A remote role is paid by where the user lives (home); a city role by that city.
HOME = places.HOME
_CITY = places.PAY_CITIES
_STATE = places.STATES
# "New York (excluding NYC boroughs)" names the state outside the city: drop what a label excludes before matching.
_EXCLUDED = re.compile(r"\(\s*(?:excluding|excludes|excl\.?|except|not including|outside(?: of)?)\b[^)]*\)"
                       r"|\b(?:excluding|except)\b[^;:()]*", re.I)
_ELSEWHERE = re.compile(r"all other|everywhere else|rest of (?:the )?(?:u\.?s\.?|united states|country)"
                        r"|other (?:u\.?s\.? )?(?:locations|states|cities|areas|markets)", re.I)


def _score(label, place, remote):
    """3 when the label names the city, 2 its state, 1 a catch-all zone (or "remote", for a remote role), else 0.
    Text labels pass remote=False: "remote" in prose ("Staff (remote eligible)") isn't a zone."""
    t = _EXCLUDED.sub(" ", label or "")
    if re.search(_CITY[place], t, re.I):
        return 3
    name, abbr = _STATE[place]
    if re.search(rf"\b{name}\b", t, re.I) or re.search(rf"\b{abbr}\b", t):
        return 2
    return 1 if _ELSEWHERE.search(t) or (remote and re.search(r"\bremote\b", t, re.I)) else 0


# A range labelled as on-target earnings or commission isn't a base range, so it is neither a choice nor a pick.
_NOT_BASE = re.compile(r"\bOTE\b|on[- ]target|commission|variable", re.I)


def _text_ranges(text):
    """Each base $ range in the text, labelled by the sentence before it (since the range before it, on its line):
    (min, max, label). Whitespace is normalised, so a non-breaking space doesn't hide a place name."""
    out, prev = [], 0
    for m in MONEY.finditer(text or ""):
        lo, hi = _money(m.group(1)), _money(m.group(2))
        if 20000 <= lo <= hi <= 2000000:
            before = " ".join(text[max(prev, m.start() - 300):m.start()].split("\n")[-1].split())
            label = re.split(r"(?<=[.!?])\s+", before)[-1].strip(" :-–—(") or None
            if not (label and _NOT_BASE.search(label)):
                out.append((lo, hi, label))
        prev = m.end()
    return out


def _best(cands, place, remote):
    """The candidate whose label best names the place (the first on a tie), as a Range, or None when none does."""
    scores = [_score(lab, place, remote) for _, _, lab in cands]
    if max(scores) < 1:
        return None
    lo, hi, lab = cands[scores.index(max(scores))]
    return Range(lo, hi, " ".join(lab.split()), len(cands))


def range_for(p, loc_key):
    """The posted range for where the user applies from. When the posting lists ranges by place, the one whose label
    best names the place: titled structured ranges (pay zones) when there are two or more, and they are final; else
    labelled ranges in the text. Otherwise posted_range, with how many ranges the posting lists."""
    base = posted_range(p)
    if base is None:
        return None
    remote = loc_key in (None, "remote")
    place = HOME if remote else loc_key
    entries, text = _entries(p.comp), _text_ranges(p.text)
    titled = [e for e in entries if e[2]]
    if place in _STATE:
        if len(titled) >= 2:
            return _best(titled, place, remote) or Range(base[0], base[1], None, len(entries))
        if len(text) >= 2:
            pick = _best(text, place, False)
            if pick:
                return pick
    return Range(base[0], base[1], None, max(len(entries), len(text), 1))


# Total pay: the posting says its range is base plus bonus (total target compensation, TTC) or base plus commission
# (OTE). It counts only when that wording sits next to the figures or in the sentence naming the range. It never counts
# when a base range is stated too, alone or beside an OTE range ("$60K - $70K (OTE $90K - $100K)"), since the pick is
# then the base; nor in a sentence that applies only to some roles ("For sales roles, the range provided is the OTE").
# OTE and TTC are case-sensitive, so "ote" in prose isn't one.
_AMT = r"\$\s?\d[\d,.]*\s?[kK]?"
_RANGE = _AMT + r"\s*(?:USD\s*)?(?:-|–|—|to)\s*\$?\s?\d[\d,.]*\s?[kK]?"
# "including base salary, bonus, equity": the list of what a total-pay figure is made of.
_INC = r"\b(?:includ\w*|inclusive of)\b[^.$]{0,40}?\b(?:bonus\w*|variable|commission\w*|incentive\w*)\b"
_TOTAL = (r"(?:total target (?:cash|compensation|comp|pay)|(?-i:\bTTC\b)"
          r"|on[- ]target (?:earnings|expectations|compensation|comp|pay)|(?-i:\bOTE\b)"
          r"|total (?:compensation|comp|pay|cash)\b(?:(?!\bnot\b|n't\b)[^.$]){0,15}?" + _INC + ")")
_TOTAL_PAY = re.compile(
    r"\b(?:range|ranges|compensation|pay|salary)\b[^.$]{0,60}\b(?:reflects?|represents?|is|are)\b[^.$]{0,30}?" + _TOTAL
    + r"|" + _RANGE + r"[^.$]{0,25}?" + _TOTAL
    + r"|" + _TOTAL + r"[^.$]{0,160}" + _AMT, re.I)
_BASE_STATED = re.compile(
    r"\bbase (?:salary|pay|compensation) range\b"
    r"|\bbase (?:salary|pay|compensation)\b(?:\s*:|[^.$]{0,25}?\b(?:is|of|are|be|from|between|to|ranges?)\b)[^.$]{0,15}?\$"
    r"|" + _AMT + r"\s*base\b"
    r"|" + _RANGE + r"[^.$]{0,40}?(?:" + _TOTAL + r"[^.$]{0,15}?" + _AMT + r"|" + _RANGE + r"[^.$]{0,10}?" + _TOTAL + ")",
    re.I)
_SOME_ROLES = re.compile(r"(?:^|(?<=[.!?] ))(?:for|if|when)\b[^.]{0,40}?\b(?:sales|commission\w*|quota\w*|variable)\b[^.]*\.?",
                         re.I)


def bonus_included(text):
    """Whether the posting says its pay range is total pay (base plus bonus or commission), with no base range given.
    A bonus paid on top of a base range doesn't count: that range is base, so its top stands."""
    t = _SOME_ROLES.sub(" ", " ".join((text or "").split()))
    # "inclusive of base salary and bonus, is $X" lists what the total holds; it doesn't state a base range.
    return bool(_TOTAL_PAY.search(t)) and not _BASE_STATED.search(re.sub(_INC, " ", t, flags=re.I))


def salary_answer(hi, text):
    """The form's desired base salary from the top of the range: as posted for a base range; for total pay, the top
    less an assumed 10% bonus, rounded up to the thousand. None when nothing was posted."""
    if hi is None:
        return None
    return -(-hi * 10 // 11000) * 1000 if bonus_included(text) else hi
