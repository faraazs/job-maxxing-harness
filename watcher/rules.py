"""Fixed rules from the design (Rules filter) in a fixed order, plus the rank score for kept postings."""
import re
from dataclasses import dataclass
from datetime import datetime

from watcher.db import Seen
from watcher.geo import all_keys, best_key, effective_workplace
from watcher.ghost import GhostFeatures, ghost_score, hard_drop
from watcher.interview import interview_signal
from watcher.lanes import lane_of
from watcher.level import min_years, title_level
from watcher.master import MasterFlags
from watcher.models import Decision
from watcher.regions import US_RE
from watcher.salary import other_pay_posted, posted_range
from watcher.text import norm, norm_title

TRANSPARENT_KEYS = {"remote", "nyc", "la", "san_diego", "sf", "chicago"}  # NY, CA, IL; TX and FL aren't
# "Senior" in a title never drops a job by itself, in any lane (titles are inflated). The
# years rule applies to every title alike. "Staff" doesn't drop a job by its title either; principal, director and above
# stay out. Up to MAX_YEARS asked passes: startups are flexible, and the tailor's verdict holds a job whose work doesn't
# match.
MAX_YEARS = 8
CODING_LANES = {"C", "D"}
_SA = re.compile(r"solutions? architect", re.I)


@dataclass
class RuleContext:
    cfg: object
    flags: MasterFlags
    now: datetime
    seen: Seen
    in_cooldown: bool
    identical_reqs: int
    size: str | None = None  # small | mid | large (watcher/size.py), or None when unknown


def _reach_entry(p, cfg):
    for r in cfg.reach:
        if r["ats"] == p.ats and r["slug"] == p.board:
            return r
    return None


def _us(location, workplace):
    loc = location or ""
    return "remote" in all_keys(loc, workplace) or bool(US_RE.search(loc))


def _blocked(p, cfg):
    names = norm(p.company) + " " + norm(p.board)
    return any(b in names for b in cfg.blocklist)


def _applied_by_hand(p, cfg):
    return any(norm(j["company"]) == norm(p.company) and norm_title(j["title"]) == norm_title(p.title)
               for j in cfg.applied_by_hand)


def precheck(title, location, workplace, cfg, flags):
    lane = lane_of(title)
    if lane is None or title_level(title) == "staff+":
        return False
    if best_key(location, workplace, cfg.enabled_locations) is None:
        return False
    if lane == "B" and not flags.lane_b_ready and not _SA.search(norm(title)):
        return False
    return True


SIZE_POINTS = {"small": 15, "mid": 5}  # rank points for company size; large companies get none


def rank(p, lane, loc_key, ghost, interview, now, cfg, size=None):
    hours = max(0.0, (now - p.published).total_seconds() / 3600) if p.published else 24.0
    score = 100 * 0.5 ** (hours / 24)
    order = list(cfg.enabled_locations)
    score += (len(order) - order.index(loc_key)) * 5 if loc_key in order else 0
    score -= 0.5 * ghost
    score += 5 if posted_range(p) else 0
    score += 5 if lane in ("A", "B", "C") else 0
    score += 5 if interview == "practical" else 0
    score += SIZE_POINTS.get(size, 0)
    return round(score, 3)


def _posting_rules(title, location, workplace, text, cfg, lane):
    """Level, years and location: the rules that read only the posting. Returns (reason or None, loc_key)."""
    level = title_level(title)
    if level == "staff+":
        return "level", None
    years = min_years(text)
    if years is not None and years > MAX_YEARS:
        return "years", None
    wp = effective_workplace(text, workplace)
    if wp is None:
        return "location_conflict", None
    loc = best_key(location, wp, cfg.enabled_locations)
    return ("location", None) if loc is None else (None, loc)


def recheck(title, location, workplace, text, cfg):
    """The posting-only rules again, for a job kept under older rules. Returns (reason or None, loc_key)."""
    lane = lane_of(title, text)
    if lane is None:
        return "no_lane", None
    return _posting_rules(title, location, workplace, text, cfg, lane)


def _drop(reason, lane=None, loc=None, ghost=0, alert=False):
    return Decision(False, reason, lane, loc, ghost, 0.0, alert)


def evaluate(p, ctx):
    cfg, flags, now = ctx.cfg, ctx.flags, ctx.now
    reach = _reach_entry(p, cfg)
    if reach:
        t = norm(p.title)
        if re.search(reach["watch"], t, re.I) and not re.search(reach["skip"], t, re.I) and _us(p.location, p.workplace):
            return _drop("reach_alert", alert=True)
        return _drop("reach_skip")
    lane = lane_of(p.title, p.text)
    if lane is None:
        return _drop("no_lane")
    if _blocked(p, cfg):
        return _drop("blocklist", lane)
    if _applied_by_hand(p, cfg):
        return _drop("applied_by_hand", lane)
    reason, loc = _posting_rules(p.title, p.location, p.workplace, p.text, cfg, lane)
    if reason:
        return _drop(reason, lane)
    if lane == "B" and not flags.lane_b_ready:
        return _drop("lane_b_held", lane, loc)
    if ctx.in_cooldown:
        return _drop("cooldown", lane, loc)
    has_salary = posted_range(p) is not None
    if flags.salary_floor is None and not has_salary:
        return _drop("no_salary", lane, loc)
    if not has_salary and other_pay_posted(p):  # the floor covers no pay posted, not pay the answer can't use
        return _drop("pay_not_annual_usd", lane, loc)
    interview = interview_signal(p.text)
    if lane in CODING_LANES and interview == "leetcode":
        return _drop("leetcode", lane, loc)
    seen = ctx.seen
    age = now - (p.published or seen.first_seen)
    f = GhostFeatures(age_days=age.total_seconds() / 86400, first_seen_days=(now - seen.first_seen).total_seconds() / 86400,
                      repost_count=seen.repost_count, n_locations=p.n_locations, has_salary=has_salary,
                      transparency_or_remote=loc in TRANSPARENT_KEYS, identical_open_reqs=ctx.identical_reqs)
    hard = hard_drop(p.title, p.text, f)
    if hard:
        return _drop(f"ghost_hard:{hard}", lane, loc)
    if seen.duplicate_of:
        return _drop("duplicate", lane, loc)
    g = ghost_score(f)
    if g >= cfg.ghost_skip:
        return _drop("ghost_score", lane, loc, g)
    return Decision(True, "", lane, loc, g, rank(p, lane, loc, g, interview, now, cfg, ctx.size), False)
