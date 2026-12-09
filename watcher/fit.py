"""Deterministic fit score for a tailored job.

fit = 70 x keyword coverage (rounded half up) + lane points (20 title match, 10 description only)
      - 10 per posting flag + 5 for a practical interview signal, clamped to 0-100.
"""
import re

from watcher.interview import interview_signal
from watcher.lanes import lane_of

# Calibrated 2026-11-22 on vocabulary coverage of the 10 tailored applications (title match): fits 38–63,
# 10th percentile 38, rounded down to a multiple of 5. tests/watcher/test_fit.py recomputes it.
WOULD_APPLY = 35
FLAGS = ("stale_60d", "algorithm_round")
_COVERAGE = re.compile(r"Coverage:\s*(\d+)\s+of\s+(\d+)")


def posting_flags(title, text, published, now, lane):
    """The scored flags. Coding lanes never get here with a LeetCode signal: the rules drop those."""
    out = []
    if published is not None and (now - published).total_seconds() > 60 * 86400:
        out.append("stale_60d")
    if interview_signal(text) == "leetcode":
        out.append("algorithm_round")
    return out


def lane_match(title, text, lane):
    return "title" if lane_of(title) == lane else "description"


def fit_score(m, t, match, flags, interview):
    cov = int(70 * m / t + 0.5) if t else 0  # half up: Python's round(42.5) gives 42
    score = cov + {"title": 20, "description": 10}.get(match, 0) - 10 * len(flags) + (5 if interview == "practical" else 0)
    return max(0, min(100, score))


def parse_coverage(notes_text):
    m = _COVERAGE.search(notes_text or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


# The tailor's own read of the fit, from the "## Fit verdict" section of notes.md: apply, stretch or skip.
# It can only block: stretch and skip hold a job, and so does a row with no readable verdict (no_verdict).
VERDICTS = ("apply", "stretch", "skip")
_VERDICT = re.compile(r"^##\s*fit verdict\s*\n+[\s>*-]*((apply|stretch|skip)\b.*)$", re.I | re.M)


def verdict_line(notes_text):
    """The verdict's line from its verdict word on ("stretch: no MDM facts in the master."), or None."""
    m = _VERDICT.search(notes_text or "")
    return m.group(1).strip() if m else None


def parse_verdict(notes_text):
    m = _VERDICT.search(notes_text or "")
    return m.group(2).lower() if m else None


def would_apply(fit, verdict):
    return fit is not None and fit >= WOULD_APPLY and verdict not in ("stretch", "skip")


def no_verdict(engine, verdict):
    """A row with no verdict. Both engines write one (the draft since 2026-11-24, from patch.yaml), so only rows from
    before that lack it. The submitter holds these, and the counts follow it. `engine` stays for the callers."""
    return verdict is None


def counts_as_apply(fit, verdict, engine):
    """What the status and the digest count as would-apply: the score and verdict gate, less the no-verdict hold."""
    return would_apply(fit, verdict) and not no_verdict(engine, verdict)
