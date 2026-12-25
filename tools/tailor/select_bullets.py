"""Rank bank entries for one posting (named select_bullets so it can't shadow the stdlib `select` module).

Score: per matched posting keyword 1.5 (one of the posting's first 10 terms) or 1.0, +2 when the entry's lanes
include the job's lane, +0.2 x log(1 + uses) (at 0.5, old wordings outranked new facts).
Per role: wordings of the same fact (same_fact) keep the higher
score, and a keep flag on any wording carries to the one kept; keep facts and the top pick are required; at most 6 picks in a role matching the lane (any entry with
that lane, or any entry naming a posting keyword), 2 in others. Roles come back in résumé order.
"""
import math
import re
from dataclasses import dataclass

from bank import STOP, _jaccard, _tokens


CONTAINED = 0.45  # real bank, 2026-11-22: rewordings of one fact 0.45 and up, distinct facts in a role 0.18 at most
RUN = 6  # words in a row two bullets share when one already says the other (ClickUp draft, 2026-11-24)


def _content(text):
    return {t for t in _tokens(text) if t not in STOP and not t.isdigit()}


def same_fact(a, b):
    """Two wordings of one fact: token overlap >= 0.5; >= 0.25 when they share a number; or CONTAINED of the
    shorter one's content words in the other, or RUN words in a row in common (a rewording, or a two-fact bullet
    that already says this one). The bank holds many rewordings of each fact (one per résumé that used it), so the
    looser rules matter."""
    j = _jaccard(a.text, b.text)
    if j >= 0.5 or (bool(set(a.numbers) & set(b.numbers)) and j >= 0.25):
        return True
    ca, cb = _content(a.text), _content(b.text)
    small = min(len(ca), len(cb))
    return (small >= 4 and len(ca & cb) / small >= CONTAINED) or _shared_run(a.text, b.text)


def _shared_run(a, b, n=RUN):
    """True when both texts have the same n words in a row: a two-fact bullet repeating the other one."""
    grams = lambda t: (lambda w: {tuple(w[i:i + n]) for i in range(len(w) - n + 1)})(re.findall(r"[a-z0-9]+", t.lower()))
    return bool(grams(a) & grams(b))


@dataclass
class Pick:
    entry_id: str
    text: str
    score: float
    required: bool
    keep: bool = False  # a keep fact (the entry's own flag, or one a dropped wording of the same fact had)


def score(entry, kw, lane):
    first = set(kw.terms[:10])
    s = sum(1.5 if t in first else 1.0 for t in entry.keywords if t in set(kw.terms))
    return s + (2.0 if lane in entry.lanes else 0.0) + 0.2 * math.log(1 + entry.uses)


def select(entries, role_order, kw, lane, caps=(6, 2)):
    out = []
    for role in role_order:
        es = sorted((e for e in entries if e.role == role), key=lambda e: (-score(e, kw, lane), e.id))
        if not es:
            continue
        kept, keep_ids = [], set()
        for e in es:
            dup = next((k for k in kept if same_fact(e, k)), None)
            if dup is None:
                kept.append(e)
                if e.keep:
                    keep_ids.add(e.id)
            elif e.keep:
                keep_ids.add(dup.id)  # the best wording of a keep fact carries the keep
        terms = set(kw.terms)
        matching = any(lane in e.lanes for e in es) or any(e.keywords & terms for e in es)
        cap = caps[0] if matching else caps[1]
        keep = [e for e in kept if e.id in keep_ids]
        rest = [e for e in kept if e.id not in keep_ids]
        chosen = keep + rest[:max(0, cap - len(keep))]
        chosen.sort(key=lambda e: (-score(e, kw, lane), e.id))
        top = chosen[0].id
        chosen.sort(key=lambda e: e.id not in keep_ids)  # stable: keep facts lead the role, each group by score
        out.append((role, [Pick(e.id, e.text, score(e, kw, lane), e.id in keep_ids or e.id == top, e.id in keep_ids)
                           for e in chosen]))
    return out
