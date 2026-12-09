"""How big a company is, for the rank's small-company boost (small means Series A to C startups and other companies
under about 150 people; rules.SIZE_POINTS sets the boost, 0 turns it off).

A known size wins: data/company-size.csv (ats, slug, company, size, source; the setup and discovery skills fill it).
Otherwise the board's open-job count stands in: a company under 150 people rarely lists more
than about 20 open jobs, and one listing 150 or more is large."""
import csv
import os
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SIZES = Path(os.environ.get("COMPANY_SIZES_PATH") or ROOT / "data" / "company-size.csv")
SMALL_MAX_OPEN = 20
LARGE_MIN_OPEN = 150
CLASSES = ("small", "mid", "large")


@lru_cache(maxsize=4)
def known_sizes(path=SIZES):
    """(ats, slug) -> small | mid | large, from the size file. Missing file: no known sizes."""
    try:
        with open(path, newline="") as f:
            return {(r["ats"], r["slug"].strip().lower()): r["size"] for r in csv.DictReader(f) if r.get("size") in CLASSES}
    except FileNotFoundError:
        return {}


# Sizes the discovery routine sent with its boards (watcher/discovered.py), (ats, lowercase slug) -> size. The size
# file wins over these.
_DISCOVERED = {}


def set_discovered(sizes):
    global _DISCOVERED
    _DISCOVERED = dict(sizes)


FEED_ATS = ("tsenta", "linkedin")  # feed postings have no board of their own: their size is looked up by company name


@lru_cache(maxsize=4)
def known_by_name(path=SIZES):
    """normalized company name -> size, from the same file (for feed postings)."""
    from watcher.text import norm
    try:
        with open(path, newline="") as f:
            return {norm(r["company"]): r["size"] for r in csv.DictReader(f) if r.get("size") in CLASSES and r.get("company")}
    except FileNotFoundError:
        return {}


def size_class(ats, slug, open_jobs, path=SIZES):
    """small, mid or large, or None when nothing is known (no size row and no listing). For a feed posting (FEED_ATS)
    `slug` is its company_key (the normalized company name)."""
    if ats in FEED_ATS:
        return known_by_name(path).get(slug or "")
    known = known_sizes(path).get((ats, (slug or "").lower())) or _DISCOVERED.get((ats, (slug or "").lower()))
    if known:
        return known
    if open_jobs is None:
        return None
    return "small" if open_jobs <= SMALL_MAX_OPEN else "large" if open_jobs >= LARGE_MIN_OPEN else "mid"
