"""Wellfound jobs from Wellfound's own job-alert emails (founders often reply there).

Wellfound has no public API and guards its pages with DataDome, so the watcher doesn't read wellfound.com. Wellfound
emails the user job picks matched to the preferences on their Wellfound profile ("New jobs: ... and N more jobs", from
team@hi.wellfound.com). Tsenta syncs that Gmail and files these as JOB_ALERT mail, so every few hours this reads the
new ones from the Tsenta inbox, pulls each job out of the email (title, company, pay, location, link), and sends a job
that passes the board precheck through Tsenta's fetch-job-description for its text, then the usual rules. A kept job is
an ats 'tsenta' posting on board 'wellfound'; the submitter applies to its wellfound.com link like any feed job (Tsenta
sent four that way by 2026-11-29).

Mail content never reaches a log line or the status page: only counts do.
"""
import logging
import re
from collections import Counter
from datetime import datetime, timedelta, timezone

from watcher import db, feeds
from watcher.models import Posting

log = logging.getLogger("watcher.wellfound")

SOURCE = "wellfound"
SENDER = "wellfound.com"
JOB_URL = "https://wellfound.com/jobs/{id}-{slug}"
_LINK = re.compile(r"wellfound\.com/jobs(?:/|\?(?:[^\s>]*&)?job_listing_slug=)(\d{4,12})-([\w-]+)", re.I)
# A sponsored job's link hides its id, so it can't be applied to; its lines must not run into the next job's.
_AD_LINK = re.compile(r"wellfound\.com/job_ads/", re.I)
_PAY = re.compile(r"^\$\s*(\d+(?:\.\d+)?)\s*(k?)\s*[–-]\s*\$?\s*(\d+(?:\.\d+)?)\s*(k?)$", re.I)
_SIZE = re.compile(r"^(.+?)\s*/\s*([\d,]+(?:\s*-\s*[\d,]+)?\+?)\s+Employees?$", re.I)
SKIP_LINES = re.compile(r"^(learn more|our take|actively hiring|ready to interview|hi .*|i've found .*)", re.I)


def _money(n, k):
    v = float(n)
    return int(v * 1000) if k or v < 1000 else int(v)


def _detail(line):
    """(location, comp list, workplace) from '$160–220k | Remote, United States | 5 years of exp | Full-time'."""
    parts = [x.strip() for x in line.split("|")]
    comp = []
    m = _PAY.match(parts[0]) if parts else None
    if m:
        comp = [{"min": _money(m.group(1), m.group(2) or m.group(4)), "max": _money(m.group(3), m.group(4)),
                 "currency": "USD", "interval": "yearly"}]
        parts = parts[1:]
    loc = parts[0] if parts else ""
    return loc, comp, ("Remote" if re.search(r"\bremote\b", loc, re.I) else "")


def parse_alert(text):
    """The jobs in one alert email, in order: dicts of id, url, title, company, size, location, workplace, comp.
    A job is the block of lines that ends at its wellfound.com/jobs link."""
    out, seen = [], set()
    lines = [ln.strip() for ln in (text or "").splitlines()]
    block = []
    for ln in lines:
        m = _LINK.search(ln)
        if not m:
            if _AD_LINK.search(ln):
                block = []
            elif ln:
                block.append(ln)
            continue
        jid, slug = m.group(1), m.group(2).lower()
        body = [b for b in block if not SKIP_LINES.match(b) and not b.startswith("<")]
        block = []
        if jid in seen:
            continue
        seen.add(jid)
        size_i = next((i for i, b in enumerate(body) if _SIZE.match(b)), None)
        if size_i is None or size_i == 0:
            continue
        sm = _SIZE.match(body[size_i])
        detail = next((b for b in body[size_i + 1:size_i + 3] if "|" in b), "")
        loc, comp, wp = _detail(detail)
        out.append({"id": jid, "url": JOB_URL.format(id=jid, slug=slug), "title": body[size_i - 1],
                    "company": sm.group(1).strip(), "size": sm.group(2).replace(" ", ""), "location": loc,
                    "workplace": wp, "comp": comp})
    return out


def posting(j, received):
    return Posting(ats="tsenta", board=SOURCE, job_id=j["id"], title=j["title"], url=j["url"], location=j["location"],
                   workplace=j["workplace"], published=received, comp=j["comp"], text=None, company=j["company"])


def _messages(client, days):
    out = []
    for page in range(1, 6):
        res = feeds._call(client, "list-inbox-messages", {"category": "JOB_ALERT", "from": SENDER, "sinceDays": days,
                                                          "limit": 20, "page": page})
        rows = res.get("messages") or []
        out += rows
        if not rows or page >= ((res.get("pagination") or {}).get("totalPages") or 0):
            break
    return out


def _text(client, url):
    """The posting text, or (None, status) when Tsenta couldn't read it."""
    res = feeds._call(client, "fetch-job-description", {"url": url})
    return (res.get("jobDescription") or None), (res.get("status") or "?")


def tick(conn, now, cfg, flags, client, feed_cfg, stats=None):
    stats = Counter() if stats is None else stats
    days = int(feed_cfg.get("wellfound_days", 3))
    for m in _messages(client, days):
        if not m.get("id") or conn.execute("SELECT 1 FROM claims WHERE kind = 'wellfound_mail2' AND key = ?", (m["id"],)).fetchone():
            stats["mail_seen"] += 1
            continue
        stats["mail"] += 1
        msg = feeds._call(client, "get-inbox-message", {"messageId": m["id"], "bodyMaxChars": 65536})
        received = None
        try:
            received = datetime.fromisoformat(str(m.get("receivedAt")).replace("Z", "+00:00"))
        except ValueError:
            received = now
        jobs = parse_alert(msg.get("body") or "")
        stats["read"] += len(jobs)
        for j in jobs:
            p = posting(j, received)
            if conn.execute("SELECT 1 FROM claims WHERE kind = 'wellfound' AND key = ?", (p.job_id,)).fetchone():
                stats["seen_before"] += 1
                continue
            if feeds.route(conn, p, cfg, flags, now, stats) != "judge":
                continue
            text, status = _text(client, p.url)
            db.claim_once(conn, SOURCE, p.job_id, now)
            if not text:
                stats[f"text:{status}"] += 1
                continue
            p.text = text
            feeds.judge(conn, p, cfg, flags, now, stats)
        db.claim_once(conn, "wellfound_mail2", m["id"], now)
    return stats


# ---- jobs read on the Mac (tools/watcher/wellfound_mac.py): Wellfound's listing pages, in the user's own Chrome at
# home while the Mac is awake. The Mac sends only what the
# listing shows; the watcher prechecks each job, holds the ones worth judging here, and fetches their text through
# Tsenta on the next loop (the API process has no Tsenta client).

MAC = "wellfound_mac"
MAX_UPLOAD = 300
PENDING = "CREATE TABLE IF NOT EXISTS wellfound_pending (id TEXT PRIMARY KEY, payload TEXT, received_at TEXT)"
_ID = re.compile(r"^\d{4,12}$")
_SLUG = re.compile(r"^[\w-]{1,200}$")


def validate_upload(payload):
    """(jobs, stats, None) or (None, None, why). Each job: id, slug, title, company, location, remote, size, pay, date."""
    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        return None, None, "body must be {jobs: [...], stats: {...}}"
    if len(payload["jobs"]) > MAX_UPLOAD:
        return None, None, f"at most {MAX_UPLOAD} jobs"
    out = []
    for j in payload["jobs"]:
        if not isinstance(j, dict) or not _ID.match(str(j.get("id", ""))) or not isinstance(j.get("title"), str) \
                or not _SLUG.match(str(j.get("slug", ""))):
            return None, None, "each job needs a numeric id, a slug and a title"
        loc = str(j.get("location") or "")[:300]
        comp = []
        m = _PAY.match(str(j.get("pay") or "").strip())
        if m:
            comp = [{"min": _money(m.group(1), m.group(2) or m.group(4)), "max": _money(m.group(3), m.group(4)),
                     "currency": "USD", "interval": "yearly"}]
        out.append({"id": str(j["id"]), "url": JOB_URL.format(id=j["id"], slug=str(j["slug"]).lower()),
                    "title": j["title"][:300], "company": str(j.get("company") or "")[:200], "location": loc,
                    "workplace": "Remote" if j.get("remote") or re.search(r"\bremote\b", loc, re.I) else "",
                    "size": str(j.get("size") or "")[:40], "comp": comp,
                    "date": str(j["date"])[:10] if j.get("date") else None})
    stats = payload.get("stats") if isinstance(payload.get("stats"), dict) else {}
    stats = {str(k)[:60]: int(v) for k, v in stats.items() if isinstance(v, int)}
    return out, stats, None


def ingest_upload(conn, now, cfg, flags, jobs, mac_stats, error=None):
    """Precheck the Mac's jobs; the ones worth judging wait in wellfound_pending for their text."""
    import json
    conn.execute(PENDING)
    stats = Counter({f"mac:{k}": v for k, v in mac_stats.items()})
    stats["uploaded"] += len(jobs)
    for j in jobs:
        published = now
        if j.get("date"):
            try:
                published = datetime.fromisoformat(j["date"]).replace(tzinfo=timezone.utc)
            except ValueError:
                pass
        p = posting(j, published)
        if conn.execute("SELECT 1 FROM claims WHERE kind = 'wellfound' AND key = ?", (p.job_id,)).fetchone() or \
                conn.execute("SELECT 1 FROM wellfound_pending WHERE id = ?", (p.job_id,)).fetchone():
            stats["seen_before"] += 1
            continue
        if feeds.route(conn, p, cfg, flags, now, stats) != "judge":
            continue
        conn.execute("INSERT OR IGNORE INTO wellfound_pending VALUES (?, ?, ?)",
                     (p.job_id, json.dumps(dict(j, published=db.iso(published))), db.iso(now)))
        stats["pending"] += 1
    conn.commit()
    feeds.record(conn, MAC, now, stats, ok=error is None, error=error, tz=cfg.tz)
    return dict(stats)


def drain(conn, now, cfg, flags, client, limit=20):
    """Fetch text for jobs the Mac sent and judge them; adds to the feeds.wellfound_mac counts."""
    import json
    conn.execute(PENDING)
    rows = conn.execute("SELECT id, payload FROM wellfound_pending ORDER BY received_at LIMIT ?", (limit,)).fetchall()
    if not rows:
        return None
    stats = Counter()
    for r in rows:
        j = json.loads(r["payload"])
        p = posting(j, db.parse(j["published"]))
        if not db.is_known(conn, p.key):
            text, status = _text(client, p.url)
            if text:
                p.text = text
                feeds.judge(conn, p, cfg, flags, now, stats)
            else:
                stats[f"text:{status}"] += 1
        db.claim_once(conn, SOURCE, p.job_id, now)
        conn.execute("DELETE FROM wellfound_pending WHERE id = ?", (r["id"],))
        conn.commit()
    _add(conn, MAC, stats)
    return stats


def _add(conn, source, stats):
    """Add counts to a source's last run and today's totals, leaving its run time alone."""
    import json
    old = json.loads(db.kv_get(conn, f"feed:{source}") or "{}")
    for k in ("last_run", "today"):
        c = Counter(old.get(k) or {})
        c.update(stats)
        old[k] = dict(c)
    db.kv_set(conn, f"feed:{source}", json.dumps(old))
    conn.commit()


def run(conn, now, cfg, flags, client_factory, feed_cfg):
    """Never raises. Judges what the Mac sent, then reads the alert emails when due (feeds.wellfound)."""
    if not feed_cfg.get("wellfound_enabled", True):
        return None
    client = client_factory()
    if client is None:
        return None
    try:
        drain(conn, now, cfg, flags, client)
    except Exception:
        feeds.db_rollback(conn)
        log.exception("wellfound: judging the Mac's jobs failed")
    if not feeds.due(conn, SOURCE, now, int(feed_cfg.get("wellfound_every_s", 10800))):
        return None
    stats = Counter()
    try:
        tick(conn, now, cfg, flags, client, feed_cfg, stats)
        feeds.record(conn, SOURCE, now, stats, tz=cfg.tz)
        log.info("wellfound alerts: %s", dict(stats))
        return stats
    except Exception as e:
        feeds.db_rollback(conn)
        log.exception("wellfound alerts failed")
        feeds.record(conn, SOURCE, now, stats, ok=False, error=f"{type(e).__name__}: {e}"[:200], tz=cfg.tz)
        return None
