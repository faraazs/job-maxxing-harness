"""A best guess at a role's pay when its posting gives none, for the form's desired-salary answer: the likely range
at the company for the role, answered from its upper portion.

The guess comes from postings the watcher has seen with pay posted, in this order:
- company: the same company's postings in the same lane and at the same level (title_level; one is enough);
- market: the same lane and level at other companies, at least MARKET_MIN companies, one vote per company (its median),
  so a company with dozens of reqs doesn't outvote the rest;
- lane: the same lane at any level, the same way;
- floor: nothing comparable, so the master résumé's salary floor.
Each comparable's range is the one for where the user applies from (range_for), and a total-pay range comes off the
same assumed 10% bonus as a posted one. The answer sits UPPER of the way up the median range, rounded up to the
thousand, and never under the floor."""
import json
import time
from statistics import median
from types import SimpleNamespace
from typing import NamedTuple, Optional

from watcher.level import title_level as level
from watcher.salary import bonus_included, range_for

UPPER = 0.75
MARKET_MIN = 5
CACHE_S = 6 * 3600

class Estimate(NamedTuple):
    lo: Optional[int]
    hi: Optional[int]
    answer: int
    basis: str  # company | market | lane | floor
    n: int  # postings (company) or companies (market, lane) the range comes from


def _range(comp, text, loc_key):
    try:
        c = json.loads(comp) if isinstance(comp, str) else (comp or [])
    except ValueError:
        c = []
    r = range_for(SimpleNamespace(comp=c, text=text), loc_key)
    if r is None:
        return None
    if bonus_included(text):
        return round(r.lo / 1.1), round(r.hi / 1.1)
    return r.lo, r.hi


def _rows(conn, lane, company_key=None):
    sql = ("SELECT p.company_key, p.title, p.comp, t.text FROM postings p JOIN decisions d ON d.key = p.key "
           "LEFT JOIN posting_text t ON t.key = p.key "
           "WHERE d.lane = ? AND ((p.comp IS NOT NULL AND p.comp NOT IN ('', '[]')) OR t.text IS NOT NULL)")
    args = [lane]
    if company_key is not None:
        sql += " AND p.company_key = ?"
        args.append(company_key)
    return conn.execute(sql, args).fetchall()


_CACHE = {}


def clear_cache():
    _CACHE.clear()


def _market(conn, lane, loc_key):
    """{level: {company_key: [(lo, hi), ...]}} for the lane, cached for CACHE_S."""
    key = (lane, loc_key)
    hit = _CACHE.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_S:
        return hit[1]
    out = {}
    for r in _rows(conn, lane):
        rng = _range(r["comp"], r["text"], loc_key)
        if rng:
            out.setdefault(level(r["title"]), {}).setdefault(r["company_key"], []).append(rng)
    _CACHE[key] = (time.monotonic(), out)
    return out


def upper_point(lo, hi):
    """UPPER of the way up lo – hi, rounded up to the thousand."""
    return -(-int(lo + UPPER * (hi - lo)) // 1000) * 1000


def _answer(lo, hi, floor):
    return max(floor, upper_point(lo, hi))


def _from(pairs, basis, n, floor):
    lo, hi = int(median(p[0] for p in pairs)), int(median(p[1] for p in pairs))
    return Estimate(lo, hi, _answer(lo, hi, floor), basis, n)


def _by_company(companies):
    return [(median(p[0] for p in v), median(p[1] for p in v)) for v in companies.values()]


def estimate(conn, job, floor):
    """The Estimate for a job with no pay posted: job has company_key, title, lane and loc_key. None without a floor
    (the rules drop postings with no pay until there is one)."""
    if floor is None:
        return None
    lane, loc_key, lvl = job.get("lane"), job.get("loc_key"), level(job.get("title"))
    own = [rng for r in _rows(conn, lane, job.get("company_key")) if level(r["title"]) == lvl
           for rng in [_range(r["comp"], r["text"], loc_key)] if rng]
    if own:
        return _from(own, "company", len(own), floor)
    market = _market(conn, lane, loc_key)
    same = market.get(lvl, {})
    if len(same) >= MARKET_MIN:
        return _from(_by_company(same), "market", len(same), floor)
    lane_all = {}
    for companies in market.values():
        for ck, v in companies.items():
            lane_all.setdefault(ck, []).extend(v)
    if len(lane_all) >= MARKET_MIN:
        return _from(_by_company(lane_all), "lane", len(lane_all), floor)
    return Estimate(None, None, floor, "floor", 0)
