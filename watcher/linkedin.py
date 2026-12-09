"""LinkedIn's public (signed-out) job search as a feed: the lane titles, newest first, across the US.

Two pages are read per title and work mode, slowly (one request every few seconds to the host). Only cards whose title
and location pass the board rules' precheck get a second request, for the job page: its description and the link
behind "Apply". Easy Apply jobs have no such link and are skipped (Tsenta can't send them). A job page is read once
(claims kind 'linkedin'). A 429, 999 or 403 backs the source off for an hour. See watcher/feeds.py for the routing.
"""
import html
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone

from watcher import db, feeds
from watcher.http import HostLimiter
from watcher.models import Posting
from watcher.text import strip_html

log = logging.getLogger("watcher.linkedin")
SEARCH = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
# The full public job page, not the guest API fragment (jobs-guest/jobs/api/jobPosting/): only the full page carries
# <code id="applyUrl">, the external apply link. With the fragment every job looked like Easy Apply (111 of 111 on
# 2026-11-28), so LinkedIn added nothing.
JOB = "https://www.linkedin.com/jobs/view/"
UA = "Mozilla/5.0 (compatible; personal-job-watcher/1.0)"
US_GEO = "103644278"
BLOCKED = (403, 429, 999)
BACKOFF = timedelta(hours=1)
LIMITER = HostLimiter(4.0)

_CARD = re.compile(r'data-entity-urn="urn:li:jobPosting:(\d+)"(.*?)(?=data-entity-urn="urn:li:jobPosting:|\Z)', re.S)
_TITLE = re.compile(r'class="base-search-card__title"[^>]*>(.*?)</h3>', re.S)
_COMPANY = re.compile(r'class="base-search-card__subtitle"[^>]*>(.*?)</h4>', re.S)
_LOC = re.compile(r'class="job-search-card__location"[^>]*>(.*?)</span>', re.S)
_TIME = re.compile(r'<time[^>]*datetime="([\d-]+)"', re.S)
_DESC = re.compile(r'class="show-more-less-html__markup[^"]*"[^>]*>(.*?)</div>', re.S)
_APPLY = re.compile(r'<code id="applyUrl"[^>]*>\s*<!--\s*"(.*?)"\s*-->', re.S)


class Blocked(Exception):
    def __init__(self, status):
        super().__init__(f"LinkedIn answered {status}")
        self.status = status


def get_text(url, limiter=LIMITER, timeout=30):
    """(status, body or None). Network trouble is -1."""
    limiter.wait(urllib.parse.urlsplit(url).netloc)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html", "Accept-Language": "en-US"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, None
    except OSError:
        return -1, None


def _clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def parse_search(body):
    """Cards on one search page: [{id, title, company, location, date}]."""
    out = []
    for m in _CARD.finditer(body or ""):
        chunk = m.group(2)
        t, c, l, d = (rx.search(chunk) for rx in (_TITLE, _COMPANY, _LOC, _TIME))
        if not t:
            continue
        out.append({"id": m.group(1), "title": _clean(t.group(1)), "company": _clean(c.group(1)) if c else "",
                    "location": _clean(l.group(1)) if l else "", "date": d.group(1) if d else None})
    return out


def parse_job(body):
    """(description text, external apply link or None) from a job page."""
    d = _DESC.search(body or "")
    a = _APPLY.search(body or "")
    link = None
    if a:
        raw = html.unescape(a.group(1))
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(raw).query)
        link = (q.get("url") or [raw])[0]
    return (strip_html(d.group(1)) if d else ""), link


def card_posting(card, remote):
    published = None
    if card.get("date"):
        try:
            published = datetime.fromisoformat(card["date"]).replace(tzinfo=timezone.utc)
        except ValueError:
            published = None
    return Posting(ats="linkedin", board="search", job_id=card["id"], title=card["title"],
                   url=f"https://www.linkedin.com/jobs/view/{card['id']}", location=card["location"],
                   workplace="Remote" if remote else "", published=published, comp=[], text=None,
                   company=card["company"])


def search_url(query, remote, start, window_s):
    q = {"keywords": query, "location": "United States", "geoId": US_GEO, "f_TPR": f"r{window_s}", "sortBy": "DD",
         "start": str(start)}
    if remote:
        q["f_WT"] = "2"
    return SEARCH + "?" + urllib.parse.urlencode(q)


def _get(get, url):
    status, body = get(url)
    if status in BLOCKED:
        raise Blocked(status)
    return status, body


def tick(conn, now, cfg, flags, feed_cfg, get=get_text, stats=None):
    stats = Counter() if stats is None else stats
    window = int(feed_cfg.get("linkedin_window_s", 86400))
    pages = int(feed_cfg.get("linkedin_pages", 2))
    for query in feed_cfg.get("linkedin_queries") or []:
        for remote in (True, False):
            for page in range(pages):
                status, body = _get(get, search_url(query, remote, page * 10, window))
                stats["searches"] += 1
                if status != 200 or not body:
                    stats[f"search_status:{status}"] += 1
                    break
                cards = parse_search(body)
                stats["read"] += len(cards)
                for card in cards:
                    _one(conn, card_posting(card, remote), cfg, flags, now, stats, get)
                if len(cards) < 10:
                    break
        log.info("linkedin feed: %r done, %s", query, dict(stats))
    return stats


def _one(conn, p, cfg, flags, now, stats, get):
    if db.is_known(conn, p.key) or conn.execute("SELECT 1 FROM claims WHERE kind = 'linkedin' AND key = ?",
                                                 (p.job_id,)).fetchone():
        stats["seen_before"] += 1
        return
    if feeds._reach_company(p.company, cfg):
        stats["reach_company"] += 1
        return
    if not feeds.precheck(p.title, p.location, p.workplace, cfg, flags):
        stats["filtered"] += 1
        return
    status, body = _get(get, JOB + p.job_id)
    stats["job_pages"] += 1
    if status != 200 or not body:
        stats[f"job_status:{status}"] += 1
        return
    db.claim_once(conn, "linkedin", p.job_id, now)
    text, link = parse_job(body)
    after_page(conn, p, text, link, cfg, flags, now, stats)


def after_page(conn, p, text, link, cfg, flags, now, stats):
    """Route a LinkedIn job once its page is read: Easy Apply is skipped, a board link adds the board, a link on an
    ATS Tsenta applies to is judged as a posting."""
    if not link or "linkedin.com" in urllib.parse.urlsplit(link).netloc:
        stats["easy_apply"] += 1
        return
    p.url, p.text = link, text
    if feeds.route(conn, p, cfg, flags, now, stats) != "judge":
        return
    if not feeds.apply_host_ok(link):
        stats["unsupported_host"] += 1
        return
    if not text:
        stats["no_text"] += 1
        return
    feeds.judge(conn, p, cfg, flags, now, stats)


def run(conn, now, cfg, flags, feed_cfg, get=None):
    """Never raises. Records its counts, its error, or a backoff after LinkedIn turns it away."""
    if not feed_cfg.get("linkedin_enabled", True) or not feed_cfg.get("linkedin_queries"):
        return None
    if not feeds.due(conn, "linkedin", now, int(feed_cfg.get("linkedin_every_s", 3600))):
        return None
    stats = Counter()
    log.info("linkedin feed: starting %d titles", len(feed_cfg["linkedin_queries"]))
    try:
        stats = tick(conn, now, cfg, flags, feed_cfg, get=get or get_text, stats=stats)
        feeds.record(conn, "linkedin", now, stats, tz=cfg.tz)
        log.info("linkedin feed: %s", dict(stats))
        return stats
    except Blocked as e:
        feeds.record(conn, "linkedin", now, stats, ok=False, error=str(e), tz=cfg.tz)
        feeds.set_backoff(conn, "linkedin", now + BACKOFF)
        log.warning("linkedin feed: %s; backing off an hour", e)
        return stats
    except Exception as e:
        feeds.db_rollback(conn)
        log.exception("linkedin feed failed")
        feeds.record(conn, "linkedin", now, stats, ok=False, error=f"{type(e).__name__}: {e}", tz=cfg.tz)
        return None


# ---- jobs read on a Mac (tools/watcher/linkedin_mac.py): LinkedIn turns most cloud addresses away (429), so the
# Mac reads the searches and job pages from home and PUTs them to /v1/feeds/linkedin.

MAX_UPLOAD = 200
_ID = re.compile(r"^\d{5,15}$")


def validate_upload(payload):
    """(jobs, stats, None) or (None, None, why). Each job: id, title, company, location, remote, date, link, text."""
    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        return None, None, "body must be {jobs: [...], stats: {...}}"
    if len(payload["jobs"]) > MAX_UPLOAD:
        return None, None, f"at most {MAX_UPLOAD} jobs"
    out = []
    for j in payload["jobs"]:
        if not isinstance(j, dict) or not _ID.match(str(j.get("id", ""))) or not isinstance(j.get("title"), str):
            return None, None, "each job needs a numeric id and a title"
        out.append({"id": str(j["id"]), "title": j["title"][:300], "company": str(j.get("company") or "")[:200],
                    "location": str(j.get("location") or "")[:300], "remote": bool(j.get("remote")),
                    "date": str(j["date"])[:10] if j.get("date") else None,
                    "link": str(j.get("link") or "")[:2000] or None, "text": str(j.get("text") or "")[:60000]})
    stats = payload.get("stats") if isinstance(payload.get("stats"), dict) else {}
    stats = {str(k)[:60]: int(v) for k, v in stats.items() if isinstance(v, int)}
    return out, stats, None


def ingest_upload(conn, now, cfg, flags, jobs, mac_stats, error=None):
    """Judge jobs the Mac read; records the Mac's counts and the watcher's under the linkedin feed."""
    stats = Counter({f"mac:{k}": v for k, v in mac_stats.items()})
    stats["uploaded"] += len(jobs)
    for j in jobs:
        p = card_posting(j, j["remote"])
        if db.is_known(conn, p.key):
            stats["seen_before"] += 1
            continue
        if feeds._reach_company(p.company, cfg):
            stats["reach_company"] += 1
            continue
        db.claim_once(conn, "linkedin", p.job_id, now)
        after_page(conn, p, j["text"], j["link"], cfg, flags, now, stats)
    feeds.record(conn, "linkedin", now, stats, ok=error is None, error=error, tz=cfg.tz)
    return dict(stats)
