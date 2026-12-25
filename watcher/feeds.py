"""Job feeds beyond the polled boards: Tsenta's own job feed and LinkedIn's public job search (watcher/linkedin.py).

The boards the watcher polls only cover companies in its pool. A feed job is routed one of three ways:
- its link is on a board the watcher can poll (Greenhouse, Ashby, Lever, Workable): that board joins the active list
  (priority tier), and the poller judges the job like any other, with its full listing;
- its link is on another ATS Tsenta applies to (Workday, iCIMS, Rippling, ...): it becomes a posting of its own
  (ats "tsenta" or "linkedin") and goes through the same rules, tailor queue and submitter;
- otherwise (Easy Apply, an ATS Tsenta can't use, a reach-list company, a duplicate) it is counted and left alone.
"""
import json
import logging
import re
import time
import urllib.parse
from collections import Counter
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from watcher import db
from watcher.models import Board, Posting
from watcher.rules import RuleContext, evaluate, precheck
from watcher.text import company_id, norm, norm_title, strip_html

log = logging.getLogger("watcher.feeds")

_BOARD_URLS = (
    ("greenhouse", re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?!embed\b)([\w.-]+)/jobs/(\d+)", re.I)),
    ("greenhouse", re.compile(r"greenhouse\.io/embed/job_app\?(?:.*&)?for=([\w.-]+)", re.I)),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([^/?#]+)/[0-9a-f-]{36}", re.I)),
    ("lever", re.compile(r"(?<!eu\.)jobs\.lever\.co/([^/?#]+)/[0-9a-f-]{36}", re.I)),
    ("workable", re.compile(r"apply\.workable\.com/(?!j/)([^/?#]+)/j/[0-9a-z]+", re.I)),
)
_GH_JID = re.compile(r"[?&]gh_jid=(\d+)")
# Hosts Tsenta applied to or listed as supported in its own feed (2026-11-27): only these are taken from LinkedIn,
# whose links can point anywhere. Tsenta's own feed says per job (isSupportedAts).
APPLY_HOSTS = re.compile(
    r"(?:^|\.)(myworkdayjobs\.com|myworkdaysite\.com|icims\.com|smartrecruiters\.com|jobvite\.com|rippling\.com|"
    r"breezy\.hr|gem\.com|workable\.com|bamboohr\.com|applytojob\.com|recruitee\.com|pinpointhq\.com|teamtailor\.com|"
    r"dover\.com|careers-page\.com|eightfold\.ai|successfactors\.com|successfactors\.eu|oraclecloud\.com|taleo\.net|"
    r"ultipro\.com|paylocity\.com|jazzhr\.com|amazon\.jobs|wellfound\.com)$", re.I)
WORKPLACE = {"REMOTE": "Remote", "HYBRID": "Hybrid", "ONSITE": "OnSite"}


def board_from_url(url):
    """The pollable board a job link sits on, or None."""
    for ats, rx in _BOARD_URLS:
        m = rx.search(url or "")
        if m and m.group(1).lower() not in ("embed", "j", "jobs"):
            slug = m.group(1)
            return Board(ats, slug.lower() if ats in ("greenhouse", "lever", "workable") else slug)
    return None


def apply_host_ok(url):
    host = urllib.parse.urlsplit(url or "").netloc.lower().split(":")[0]
    return bool(host and APPLY_HOSTS.search(host))


def discover_board(conn, board, now):
    """Put a board on the active list in the priority tier. Returns 1 when it wasn't active before (new or revived),
    else 0. A known slug is matched without regard to case, so the pool's spelling stays."""
    row = conn.execute("SELECT slug, active FROM boards WHERE ats = ? AND lower(slug) = lower(?)",
                       (board.ats, board.slug)).fetchone()
    if row and row["active"]:
        return 0
    slug = row["slug"] if row else board.slug
    conn.execute("INSERT OR IGNORE INTO boards (ats, slug, active, added_at) VALUES (?,?,1,?)", (board.ats, slug, db.iso(now)))
    # added_at moves too, so the nightly stale check doesn't drop a revived board before its first poll
    conn.execute("UPDATE boards SET active = 1, seed_last_match = ?, added_at = ?, fail_count = 0 WHERE ats = ? AND slug = ?",
                 (db.iso(now), db.iso(now), board.ats, slug))
    conn.commit()
    log.info("feed added board %s/%s", board.ats, slug)
    return 1


def _reach_company(company, cfg):
    c = norm(company)
    return any(norm(r.get("name") or r["slug"]) in c for r in cfg.reach)


def is_duplicate(conn, p):
    """Already in the watcher another way: the same Greenhouse job (gh_jid on a company's own careers page), or an
    open posting at the same company with the same title (another board or the other feed)."""
    m = _GH_JID.search(p.url or "")
    if m and conn.execute("SELECT 1 FROM postings WHERE ats = 'greenhouse' AND job_id = ? LIMIT 1", (m.group(1),)).fetchone():
        return True
    return conn.execute("SELECT 1 FROM postings WHERE norm_title = ? AND closed_at IS NULL AND company_id(company_key) = ? "
                        "LIMIT 1", (norm_title(p.title), company_id(p.company))).fetchone() is not None


def route(conn, p, cfg, flags, now, stats):
    """Before any detail fetch: 'board' (its board was put on the active list), 'skip' or 'judge' (wants its text,
    then judge())."""
    if _reach_company(p.company, cfg):
        stats["reach_company"] += 1
        return "skip"
    b = board_from_url(p.url)
    if b:
        stats["on_board"] += 1
        stats["boards_added"] += discover_board(conn, b, now)
        return "board"
    again = db.years_drop_to_judge_again(conn, p.key)
    if db.is_known(conn, p.key) and not again:
        stats["known"] += 1
        return "skip"
    if not precheck(p.title, p.location, p.workplace, cfg, flags):
        stats["filtered"] += 1
        return "skip"
    if not again and is_duplicate(conn, p):
        stats["duplicate"] += 1
        return "skip"
    return "judge"


def judge(conn, p, cfg, flags, now, stats):
    """Store a feed posting (its text fetched) and judge it with the board rules; a kept one is queued for tailoring
    like any new board posting."""
    seen = db.upsert_posting(conn, p, now, False)
    ctx = RuleContext(cfg, flags, now, seen, db.in_cooldown(conn, p.company, now, cfg.cooldown_days, cfg.company_max),
                      db.identical_open_reqs(conn, p.company, norm_title(p.title)), None)
    d = evaluate(p, ctx)
    db.save_decision(conn, p, d, now)
    stats["judged"] += 1
    if d.keep:
        db.store_text(conn, p.key, p.text, p.questions, now)
        stats["kept"] += 1
    else:
        stats["drop:" + (d.reason or "?")] += 1
    return d


# ---- status, kept in kv per source


def record(conn, source, now, stats, ok=True, error=None, tz="America/Chicago"):
    """Save a run's counts as the source's last run, and add them to today's (local time, cfg.tz) totals."""
    day = now.astimezone(ZoneInfo(tz)).date().isoformat()
    old = json.loads(db.kv_get(conn, f"feed:{source}") or "{}")
    today = Counter(old.get("today") or {}) if old.get("day") == day else Counter()
    today.update(stats)
    db.kv_set(conn, f"feed:{source}", json.dumps({
        "last_run_at": db.iso(now), "ok": ok, "error": (error or "")[:300] or None, "last_run": dict(stats),
        "day": day, "today": dict(today), "backoff_until": old.get("backoff_until")}))


def set_backoff(conn, source, until):
    old = json.loads(db.kv_get(conn, f"feed:{source}") or "{}")
    old["backoff_until"] = db.iso(until) if until else None
    db.kv_set(conn, f"feed:{source}", json.dumps(old))


def backoff_until(conn, source):
    v = json.loads(db.kv_get(conn, f"feed:{source}") or "{}").get("backoff_until")
    return db.parse(v) if v else None


def last_run(conn, source):
    v = json.loads(db.kv_get(conn, f"feed:{source}") or "{}").get("last_run_at")
    return db.parse(v) if v else None


def status(conn):
    out = {}
    for source in ("tsenta", "linkedin", "remote", "wellfound", "wellfound_mac"):
        v = json.loads(db.kv_get(conn, f"feed:{source}") or "null")
        out[source] = v
    out["open_kept"] = {r["ats"]: r["n"] for r in conn.execute(
        "SELECT p.ats, COUNT(*) AS n FROM postings p JOIN decisions d ON d.key = p.key WHERE p.ats IN ('tsenta', 'linkedin') "
        "AND d.keep = 1 AND p.closed_at IS NULL GROUP BY p.ats")}
    out["open_kept_untailored"] = _untailored_why(conn)
    return out


def _untailored_why(conn, now=None):
    """Kept, open feed postings with no tailor row, by what holds each back: past the freshness window (by days
    since posting), recheck drop, or none of those (company slots or waiting for the queue)."""
    from watcher.config import load_config
    from watcher.tailor_queue import company_load
    cfg = load_config(env={})
    now = now or datetime.now(timezone.utc)
    load = company_load(conn, now, cfg)
    why = Counter()
    for r in conn.execute(
            f"SELECT p.ats, p.company_key, p.published, {db.fresh_sql()} AS fresh FROM postings p "
            "JOIN decisions d ON d.key = p.key LEFT JOIN tailor_jobs j ON j.key = p.key "
            "WHERE p.ats IN ('tsenta', 'linkedin') AND d.keep = 1 AND p.closed_at IS NULL AND j.key IS NULL",
            db.fresh_cfg(now, cfg)):
        if not r["fresh"]:
            age = (now - db.parse(r["published"])).days if r["published"] else None
            why[f"stale:{age}d" if age is not None else "stale:undated"] += 1
        elif load[company_id(r["company_key"])] >= cfg.company_max:
            why["company_slots"] += 1
        else:
            why["eligible"] += 1
    return dict(sorted(why.items()))


# ---- Tsenta's job feed


def _call(client, tool, args):
    from watcher.tsenta import TsentaError
    try:
        res = client.call(tool, args)
    except TsentaError as e:
        if e.status != 404:
            raise
        res = client.call_mcp(tool, args)
    if isinstance(res, dict) and isinstance(res.get("result"), dict) and "jobs" not in res:
        res = res["result"]
    return res or {}


def _money(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def tsenta_posting(j):
    """A Tsenta feed job as a Posting (text None until get-jobs-by-ids)."""
    lo, hi = _money(j.get("salaryMin")), _money(j.get("salaryMax"))
    comp = []
    if lo and hi:
        comp = [{"min": lo, "max": hi, "currency": j.get("salaryCurrency") or "USD",
                 "interval": "per hour" if (j.get("salaryPeriod") or "") == "hourly" else (j.get("salaryPeriod") or "yearly")}]
    locs = [x for x in (j.get("locations") or []) if x]
    published = None
    if j.get("datePosted"):
        try:
            published = datetime.fromisoformat(str(j["datePosted"]).replace("Z", "+00:00"))
        except ValueError:
            published = None
    return Posting(ats="tsenta", board="feed", job_id=str(j["id"]), title=j.get("title") or "", url=j.get("url") or "",
                   location=" | ".join(locs), workplace=WORKPLACE.get(str(j.get("workplaceType") or "").upper(), ""),
                   published=published, comp=comp, text=None, company=j.get("companyName") or "",
                   n_locations=max(1, int(j.get("locationCount") or len(locs) or 1)))


def search_terms(feed_cfg):
    """The feed is read one title at a time: a single search joining every title returns one ranked list of about
    450 jobs, so reading its first pages showed the same few hundred jobs every run and most titles never surfaced.
    tsenta_split: false keeps the joined search (one query)."""
    joined = feed_cfg["tsenta_search"]
    if not feed_cfg.get("tsenta_split", True):
        return [joined]
    terms = [t.strip() for t in joined.split("|") if t.strip()]
    return list(dict.fromkeys(terms)) or [joined]


def feed_passes(feed_cfg):
    """The filters each title is searched with: none, then (tsenta_startup_types) only companies Tsenta types as
    startups. Startups and boards like Wellfound come first; in the open search big companies and
    reposts fill the pages read, so a startup's job could sit past them."""
    types = feed_cfg.get("tsenta_startup_types") or []
    return [{}] + ([{"companyTypes": list(types)}] if types else [])


def tsenta_tick(conn, now, cfg, flags, client, feed_cfg, sleep=None):
    """One read of Tsenta's feed for the lane titles: route every job, fetch descriptions for the ones worth
    judging (a few per call, so the call's shared character limit doesn't cut them), and judge them."""
    stats = Counter()
    want, seen = [], set()
    gap = float(feed_cfg.get("tsenta_gap_s", 2))
    for term, extra in [(t, x) for x in feed_passes(feed_cfg) for t in search_terms(feed_cfg)]:
        for page in range(1, int(feed_cfg.get("tsenta_pages", 2)) + 1):
            if sleep and gap > 0 and stats["searches"]:
                sleep(gap)
            res = _call(client, "get-job-recommendations", {
                "search": term, "locations": ["country:US"], "datePosted": feed_cfg.get("tsenta_date", "7d"),
                "limit": 50, "page": page, "autoApplyOnly": True, **extra})
            stats["searches"] += 1
            stats["startup_searches"] += bool(extra)
            jobs = res.get("jobs") or []
            stats["read"] += len(jobs)
            for j in jobs:
                if j.get("id") in seen:
                    stats["seen_this_run"] += 1
                    continue
                seen.add(j.get("id"))
                stats["startup_new"] += bool(extra)  # jobs only the startup pass showed this run
                if not j.get("id") or j.get("isSupportedAts") is False:
                    stats["unsupported"] += 1
                    continue
                if (j.get("source") or "") == "indeed":
                    stats["indeed"] += 1
                p = tsenta_posting(j)
                if route(conn, p, cfg, flags, now, stats) == "judge":
                    want.append(p)
            if not res.get("hasMore"):
                break
    for i in range(0, len(want), 4):
        chunk = want[i:i + 4]
        res = _call(client, "get-jobs-by-ids", {"jobIds": [p.job_id for p in chunk], "descriptionMaxChars": 12000})
        text = {str(j.get("id")): strip_html(j.get("description") or "") for j in res.get("jobs") or []}
        for p in chunk:
            if not text.get(p.job_id):
                stats["no_text"] += 1
                continue
            p.text = text[p.job_id]
            judge(conn, p, cfg, flags, now, stats)
    return stats


def due(conn, source, now, every_s):
    until = backoff_until(conn, source)
    if until and now < until:
        return False
    last = last_run(conn, source)
    return last is None or now - last >= timedelta(seconds=every_s)


def run_tsenta(conn, now, cfg, flags, client_factory, feed_cfg):
    """Never raises. Records its counts or its error."""
    if not feed_cfg.get("tsenta_enabled", True) or not due(conn, "tsenta", now, int(feed_cfg.get("tsenta_every_s", 1800))):
        return None
    client = client_factory()
    if client is None:
        return None
    try:
        stats = tsenta_tick(conn, now, cfg, flags, client, feed_cfg, sleep=time.sleep)
        record(conn, "tsenta", now, stats, tz=cfg.tz)
        log.info("tsenta feed: %s", dict(stats))
        return stats
    except Exception as e:  # the feed is extra supply; a failure must not stop the thread
        db_rollback(conn)
        log.exception("tsenta feed failed")
        record(conn, "tsenta", now, Counter(), ok=False, error=f"{type(e).__name__}: {e}", tz=cfg.tz)
        return None


def db_rollback(conn):
    try:
        conn.rollback()
    except Exception:
        pass


def feeds_loop(cfg, client_factory, stop, linkedin_get=None):
    """The feeds: Tsenta's feed here, LinkedIn's search on a thread of its own, since a LinkedIn run is slow (one
    request every few seconds) and must not hold up the Tsenta feed."""
    import threading
    threading.Thread(target=_loop, args=(cfg, stop, "linkedin", None, linkedin_get), daemon=True, name="linkedin").start()
    threading.Thread(target=_loop, args=(cfg, stop, "remote", None, None), daemon=True, name="remote").start()
    _loop(cfg, stop, "tsenta", client_factory, None)


def _loop(cfg, stop, source, client_factory, linkedin_get):
    from watcher import linkedin
    from watcher.master import master_flags
    conn = db.connect(cfg.db_path)
    while not stop.is_set():
        now = datetime.now(timezone.utc)
        feed_cfg = cfg.feeds or {}
        try:
            flags = master_flags(cfg.master_path)
            if source == "tsenta":
                run_tsenta(conn, now, cfg, flags, client_factory, feed_cfg)
                from watcher import wellfound
                wellfound.run(conn, now, cfg, flags, client_factory, feed_cfg)
            elif source == "remote":
                from watcher import remote_boards
                remote_boards.run(conn, now, cfg, flags, feed_cfg)
            else:
                linkedin.run(conn, now, cfg, flags, feed_cfg, get=linkedin_get)
        except Exception:
            db_rollback(conn)
            log.exception("%s feed step failed", source)
        stop.wait(60)
