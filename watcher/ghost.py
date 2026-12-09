"""Ghost-job rules: signs a posting is stale, evergreen or a talent pool rather than an open role."""
import re
from dataclasses import dataclass

PAY_TRANSPARENCY_STATES = {"CO", "CA", "WA", "NY", "IL", "MN", "MA", "NJ", "VT", "MD", "HI", "DC", "VA", "ME"}
TALENT_POOL = re.compile(r"(general application|talent (community|pool|network)|future opportunit|evergreen|pipeline|"
                         r"expression of interest|open application|join our network)", re.I)
NOT_OPEN = re.compile(r"not currently open|future needs|to be considered for upcoming roles", re.I)


@dataclass
class GhostFeatures:
    age_days: float
    first_seen_days: float
    repost_count: int
    n_locations: int
    has_salary: bool
    transparency_or_remote: bool
    identical_open_reqs: int


def hard_drop(title, text, f):
    if TALENT_POOL.search(title or ""):
        return "talent_pool"
    if NOT_OPEN.search(text or ""):
        return "not_open"
    if f.age_days > 60 and not (f.first_seen_days <= 7 and f.repost_count == 0):
        return "too_old"
    return None


def ghost_score(f):
    s = 0
    if f.age_days > 30:
        s += 25
    elif f.age_days >= 14:
        s += 10
    if f.repost_count >= 1:
        s += 25 + 15 * (f.repost_count - 1)
    if f.n_locations >= 10:
        s += 20
    if not f.has_salary and f.transparency_or_remote:
        s += 15
    if f.identical_open_reqs > 3:
        s += 10
    return s
