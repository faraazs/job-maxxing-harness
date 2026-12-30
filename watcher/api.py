"""Tiny status API: GET /health and GET / or /privacy (no auth; the privacy page the Google OAuth consent screen links to),
GET /v1/status (full token), and the batch routes under
/v1/batches/ plus /v1/followups (full token or the batch-scoped token, so a leaked batch token can't read status or
files). /v1/followups takes structured fields only and writes the push text itself (watcher/followups.py)."""
import base64
import binascii
import functools
import hmac
import json
import logging
import os
import re
import secrets
import shutil
import urllib.parse
from types import SimpleNamespace
from collections import Counter
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from watcher import db, pay_estimate, watchlist
from watcher.followups import STEPS
from watcher.fit import counts_as_apply, fit_score, lane_match, parse_verdict, posting_flags
from watcher.geo import best_key, effective_workplace
from watcher.interview import interview_signal
from watcher.intro import wants_intro
from watcher.keys import SLUG_RE
from watcher.level import title_level
from watcher.master import master_flags
from watcher.regions import US_RE
from watcher.salary import other_pay_posted, range_for
from watcher.text import company_id, norm
from watcher.watchlist import tiers

log = logging.getLogger("watcher.api")

FILES = ("resume.pdf", "resume.yaml", "profile.json", "notes.md", "cover-letter.txt", "intro-message.txt", "check.txt")
RESULT_STATES = ("done", "stopped", "failed_check")
RESULT_ENGINES = ("skill", "draft", "draft_patch_failed", "draft_to_skill")
CTYPE = {".pdf": "application/pdf", ".json": "application/json"}
BATCH_RE = re.compile(r"^b\d{14}[0-9a-f]{4}$")
_BATCH_PATH = re.compile(r"^/v1/batches/([^/]+)$")
_RESULT_PATH = re.compile(r"^/v1/batches/([^/]+)/results/([^/]+)$")
_FILE_PATH = re.compile(r"^/v1/applications/([^/]+)/([^/]+)$")
_APPMAIL_THREAD = re.compile(r"^/v1/appmail/threads/([A-Za-z0-9]{6,40})$")


# Forms that rarely take a letter, so an unread one there isn't worth writing a letter for.
NO_LETTER_HOSTS = re.compile(r"(?:^|\.)(?:lever\.co|myworkdayjobs\.com|myworkdaysite\.com)$", re.I)


def letter_for(questions, policy, url=None):
    """Whether to write a cover letter. required_only: a Greenhouse question naming a cover letter is required
    (the poller marks required labels with a trailing ' *'). any_field: any question names one, required or not,
    since Tsenta writes its own letter into an optional field when we send none. any_or_unknown: any_field, plus every
    form whose questions were never read (all but Greenhouse's), since those can hold a letter field nobody saw."""
    if policy == "always":
        return True
    if policy == "never":
        return False
    named = [q for q in questions or [] if re.search(r"cover letter", q, re.I)]
    if policy == "any_or_unknown" and not questions:
        return not NO_LETTER_HOSTS.search(urllib.parse.urlsplit(url or "").hostname or "")
    if policy in ("any_field", "any_or_unknown"):
        return bool(named)
    return any(q.rstrip().endswith("*") for q in named)


def _pay_estimate(conn, job, row, floor):
    """For a job with no pay posted, the estimate the form's salary answer comes from. None when pay is posted,
    posted in a form the answer can't use, or there is no floor."""
    p = SimpleNamespace(comp=job["comp"], text=job["text"])
    if floor is None or range_for(p, job["loc_key"]) is not None or other_pay_posted(p):
        return None
    return pay_estimate.estimate(conn, {"company_key": row["company_key"], "title": job["title"], "lane": job["lane"],
                                        "loc_key": job["loc_key"]}, floor)


def batch_json(conn, bid, policy, floor=None, now=None, intro_messages=False):
    b = conn.execute("SELECT engine FROM batches WHERE id = ?", (bid,)).fetchone()
    if not b:
        return None
    now = now or datetime.now(timezone.utc)
    jobs = []
    for r in conn.execute(
            "SELECT j.key, j.slug, p.company, p.company_key, p.title, p.url, p.location, p.workplace, p.published, "
            "p.comp, d.lane, d.loc_key, t.text, t.questions FROM tailor_jobs j JOIN postings p ON p.key = j.key "
            "JOIN decisions d ON d.key = j.key JOIN posting_text t ON t.key = j.key "
            "WHERE j.batch_id = ? AND j.state = 'in_batch' ORDER BY d.rank DESC", (bid,)).fetchall():
        qs = json.loads(r["questions"] or "[]")
        job = {"key": r["key"], "slug": r["slug"], "company": r["company"], "title": r["title"], "url": r["url"],
               "location": r["location"], "workplace": effective_workplace(r["text"], r["workplace"]) or r["workplace"],
               "published": r["published"],
               "comp": json.loads(r["comp"] or "[]"), "lane": r["lane"], "loc_key": r["loc_key"],
               "text": r["text"], "questions": qs, "letter": letter_for(qs, policy, r["url"]),
               "intro": wants_intro(r["url"], intro_messages)}
        est = _pay_estimate(conn, job, r, floor)
        if est:
            job["pay_estimate"] = est._asdict()
        jobs.append(job)
    # Saved by key once every estimate is made, so no write lock is held while a lane is scanned (figures stay in
    # the database; status shows counts only).
    rows = [(j["key"], db.iso(now), e["basis"], e["n"], e["lo"], e["hi"], e["answer"])
            for j in jobs for e in [j.get("pay_estimate")] if e]
    if rows:
        conn.executemany("INSERT OR REPLACE INTO pay_estimates (key, at, basis, n, lo, hi, answer) VALUES (?,?,?,?,?,?,?)",
                         rows)
        conn.commit()
    return {"id": bid, "engine": b["engine"] or "skill", "cover_letter_policy": policy, "jobs": jobs}


def _decode_result(raw):
    """Validate a result body. Returns (result, None) or (None, reason)."""
    try:
        r = json.loads(raw)
    except ValueError:
        return None, "body is not JSON"
    if not isinstance(r, dict) or r.get("state") not in RESULT_STATES:
        return None, "state must be one of " + ", ".join(RESULT_STATES)
    cov = r.get("coverage")
    if cov is not None and not (isinstance(cov, list) and len(cov) == 2 and all(isinstance(x, int) and x >= 0 for x in cov)):
        return None, "coverage must be [matched, total] or null"
    notes = r.get("notes") or []
    if not (isinstance(notes, list) and all(isinstance(n, str) for n in notes)):
        return None, "notes must be a list of strings"
    files = r.get("files") or {}
    if not isinstance(files, dict):
        return None, "files must be an object"
    out = {}
    for name, data in files.items():
        if name not in FILES:
            return None, f"file name not allowed: {name[:40]}"
        try:
            out[name] = base64.b64decode(data, validate=True)
        except (binascii.Error, TypeError, ValueError):
            return None, f"{name} is not base64"
    if r.get("engine") is not None and r["engine"] not in RESULT_ENGINES:
        return None, "engine must be one of " + ", ".join(RESULT_ENGINES)
    asks = r.get("asks") or []
    if not (isinstance(asks, list) and all(isinstance(a, str) and a in STEPS for a in asks)):
        return None, "asks must be a list of " + ", ".join(STEPS)
    return {"asks": asks, "state": r["state"], "coverage": cov, "notes": notes, "files": out, "engine": r.get("engine")}, None


def _write_files(files_dir, slug, files):
    """Replace <files_dir>/<slug>/ with exactly these files: write a temp dir, then swap it in."""
    root = Path(files_dir)
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / f".{slug}.tmp-{secrets.token_hex(4)}"
    tmp.mkdir()
    for name, data in files.items():
        (tmp / name).write_bytes(data)
    dest, old = root / slug, root / f".{slug}.old-{secrets.token_hex(4)}"
    if dest.exists():
        os.rename(dest, old)
    os.rename(tmp, dest)
    shutil.rmtree(old, ignore_errors=True)


def recent_applications(conn, now, hours, files_dir):
    rows = conn.execute("SELECT slug, state, fit, engine, updated_at, batch_id, coverage_m, coverage_t, notes FROM tailor_jobs "
                        "WHERE updated_at >= ? AND state IN "
                        "('done', 'stopped', 'failed_check') ORDER BY updated_at DESC",
                        (db.iso(now - timedelta(hours=hours)),)).fetchall()
    out = []
    for r in rows:
        d = Path(files_dir) / r["slug"]
        row = {k: r[k] for k in ("slug", "state", "fit", "engine", "updated_at", "batch_id")}
        row["coverage"] = [r["coverage_m"], r["coverage_t"]] if r["coverage_m"] is not None else None
        row["tailor_notes"] = json.loads(r["notes"]) if r["notes"] else []
        out.append({**row, "files": sorted(f.name for f in d.iterdir() if f.name in FILES) if d.is_dir() else []})
    return out


def save_result(conn, bid, slug, res, now, files_dir):
    """Store one job's result; returns {"fit", "would_apply"}, or None when the slug isn't in the batch."""
    job = conn.execute(
        "SELECT j.key, j.engine, p.title, p.published, d.lane, t.text FROM tailor_jobs j JOIN postings p ON p.key = j.key "
        "JOIN decisions d ON d.key = j.key LEFT JOIN posting_text t ON t.key = j.key "
        "WHERE j.batch_id = ? AND j.slug = ?", (bid, slug)).fetchone()
    if not job:
        return None
    flags = posting_flags(job["title"], job["text"], db.parse(job["published"]), now, job["lane"])
    fit = None
    if res["coverage"]:
        m, t = res["coverage"]
        fit = fit_score(m, t, lane_match(job["title"], job["text"], job["lane"]), flags, interview_signal(job["text"]))
    verdict = parse_verdict(res["files"].get("notes.md", b"").decode("utf-8", "replace"))
    _write_files(files_dir, slug, res["files"])
    m, t = res["coverage"] or (None, None)
    conn.execute("UPDATE tailor_jobs SET state = ?, coverage_m = ?, coverage_t = ?, fit = ?, flags = ?, notes = ?, "
                 "engine = COALESCE(?, engine), verdict = ?, asks = ?, updated_at = ? WHERE key = ?",
                 (res["state"], m, t, fit, json.dumps(flags), json.dumps(res["notes"]), res["engine"], verdict, json.dumps(res.get("asks") or []), db.iso(now),
                  job["key"]))
    if not conn.execute("SELECT 1 FROM tailor_jobs WHERE batch_id = ? AND state = 'in_batch' LIMIT 1", (bid,)).fetchone():
        conn.execute("UPDATE batches SET state = 'complete' WHERE id = ? AND state IN ('fired', 'created')", (bid,))
    conn.commit()
    return {"fit": fit, "would_apply": counts_as_apply(fit, verdict, res["engine"] or job["engine"])}


@functools.lru_cache(maxsize=1)
def _flags(master_path):
    from watcher.master import MasterFlags
    return master_flags(master_path) if master_path else MasterFlags(False, None)


def _cfg():
    from watcher.config import load_config
    return load_config(env={})


@functools.lru_cache(maxsize=1)
def _pool():
    return tuple(watchlist.load_pool())


def _by_host(conn, pri, rest):
    """Per host: active boards, the priority and rest split, and how often a rest board is polled right now."""
    active = dict(conn.execute("SELECT ats, COUNT(*) FROM boards WHERE active = 1 GROUP BY ats").fetchall())
    out = {}
    for ats in watchlist.ATS:
        n_pri, n_rest = sum(b.ats == ats for b in pri), sum(b.ats == ats for b in rest)
        out[ats] = {"active": active.get(ats, 0), "priority": n_pri, "rest": n_rest,
                    "rest_every_s": round(watchlist.rest_interval(n_pri, n_rest, _cfg()))}
    return out


def _feeds(conn):
    from watcher import feeds
    return feeds.status(conn)


def _discovered(conn, now):
    from watcher import discovered
    return discovered.status(conn, now)


def status(conn, now, env=None):
    from watcher import followups, inbox_alerts, rejections, submitter, tailor_queue, tsenta_auth
    env = os.environ if env is None else env
    cfg = _cfg()
    since = db.iso(now - timedelta(hours=24))
    one = lambda sql, *a: conn.execute(sql, a).fetchone()[0]
    pri, rest = tiers(conn, now, _cfg().priority_cap_per_host, watchlist.pinned_boards(_cfg()))
    return {
        "boards_active": one("SELECT COUNT(*) FROM boards WHERE active = 1"),
        "feeds": _feeds(conn),
        "discovered": _discovered(conn, now),
        "boards_priority": len(pri),
        "boards_by_host": _by_host(conn, pri, rest),
        "sweep": watchlist.sweep_status(conn, now, _pool()),
        "boards_backed_off": one("SELECT COUNT(*) FROM boards WHERE fail_count >= 3"),
        "backed_off": [f"{r['ats']}/{r['slug']}" for r in
                       conn.execute("SELECT ats, slug FROM boards WHERE fail_count >= 3 ORDER BY ats, slug LIMIT 50")],
        "postings_today": one("SELECT COUNT(*) FROM postings WHERE first_seen >= ?", since),
        "kept_today": one("SELECT COUNT(*) FROM decisions WHERE keep = 1 AND decided_at >= ?", since),
        "alerts_today": one("SELECT COUNT(*) FROM claims WHERE kind = 'reach' AND at >= ?", since),
        "last_cycle_at": {r["ats"]: r["t"] for r in conn.execute("SELECT ats, MAX(last_polled) AS t FROM boards GROUP BY ats")},
        "tailored_today": one("SELECT COUNT(*) FROM tailor_jobs WHERE state IN ('done', 'stopped', 'failed_check') "
                              "AND updated_at >= ?", since),
        "would_apply_today": sum(counts_as_apply(r["fit"], r["verdict"], r["engine"]) for r in conn.execute(
            "SELECT fit, verdict, engine FROM tailor_jobs WHERE state = 'done' AND updated_at >= ?", (since,))),
        "queue_depth": one("SELECT COUNT(*) FROM tailor_jobs WHERE state = 'queued'"),
        "failed_today": one("SELECT COUNT(*) FROM tailor_jobs WHERE state = 'failed' AND updated_at >= ?", since),
        "submit_mode": submitter.submit_mode(env) or "off",
        "submitted_today": one("SELECT COUNT(*) FROM submissions WHERE mode = 'live' AND state = 'submitted' "
                               "AND submitted_at >= ?", since),
        "dry_run_today": one("SELECT COUNT(*) FROM submissions WHERE mode = 'dry_run' AND state = 'dry_run' "
                             "AND decided_at >= ?", since),
        "submit_failed_today": one("SELECT COUNT(*) FROM submissions WHERE state = 'failed' AND decided_at >= ?", since),
        "submit_skips_today": {r["reason"]: r["n"] for r in conn.execute(
            "SELECT reason, COUNT(*) AS n FROM submissions WHERE state = 'skipped' AND decided_at >= ? "
            "GROUP BY reason ORDER BY reason", (since,))},
        "submit_paused": tsenta_auth.paused(conn, now),
        "send_budget": submitter.budget_status(conn, now, cfg) if cfg.send_budget else None,
        "ready_pool": tailor_queue.ready_pool(conn, now, cfg),
        "tailor_queue": tailor_queue.queue_status(conn, now, cfg, env),
        "inbox_alerts": inbox_alerts.status(conn, now),
        "rejections": rejections.status(conn, now),
        "followups": followups.status(conn, now),
        "batch_in_flight": (conn.execute("SELECT id FROM batches WHERE state IN ('created', 'fired') LIMIT 1").fetchone()
                            or [None])[0],
        "funnel_today": funnel(conn, since, now=now),
        "pay_estimates_24h": {r["basis"]: r["n"] for r in conn.execute(
            "SELECT basis, COUNT(*) AS n FROM pay_estimates WHERE at >= ? GROUP BY basis ORDER BY basis", (since,))},
    }


# Titles with no lane that sit near one, so the lane patterns can be checked against what the boards post.
NEAR_TITLE = re.compile(r"solution|implement|onboard|integrat|customer|deploy|analytic|\bdata\b|\bai\b|\bml\b|llm|automation|"
                        r"product manager|program manager|consult|revops|revenue|\bgtm\b|technical account|partner|"
                        r"enablement|operations|harness|\bagent|\bfdes?\b", re.I)


def funnel(conn, since, locations=None, now=None):
    """Where the last 24 hours of postings went. Backlog (open before a board's first poll) is counted apart; drops are
    new postings only, most common first, reach boards left out. location_drops names only the relocation cities in
    the config (other US places, the home city among them, count as other_us). drain is the backlog judged again and
    released to the tailor queue (not_queued_why says what holds back a released job that has no tailor row yet);
    open_backlog_kept is what is still waiting for that. judge_again_pool sizes the
    drops that newer rules might keep: Greenhouse backlog judged without its description, and location drops whose
    place is now enabled."""
    from watcher.config import load_config
    cfg = load_config(env={})
    locations = locations or cfg.all_locations
    rows = conn.execute("SELECT p.backlog, p.title, p.location, p.workplace, d.keep, d.reason, d.lane "
                        "FROM decisions d JOIN postings p ON p.key = d.key WHERE d.decided_at >= ?", (since,)).fetchall()
    new = [r for r in rows if not r["backlog"]]
    drops = Counter(r["reason"] for r in new if not r["keep"] and not (r["reason"] or "").startswith("reach_"))
    where = lambda r: best_key(r["location"], r["workplace"], locations) or (
        "other_us" if US_RE.search(r["location"] or "") else "outside_us")
    by = lambda reason, f: dict(Counter(f(r) for r in new if r["reason"] == reason).most_common())
    near = Counter(norm(r["title"]) for r in new if r["reason"] == "no_lane" and NEAR_TITLE.search(r["title"] or ""))
    waiting = {r["ats"]: r["n"] for r in conn.execute(
        "SELECT p.ats, COUNT(*) AS n FROM decisions d JOIN postings p ON p.key = d.key LEFT JOIN released r "
        "ON r.key = d.key WHERE d.keep = 1 AND p.backlog = 1 AND p.closed_at IS NULL AND r.key IS NULL "
        "GROUP BY p.ats ORDER BY p.ats")}
    return {"new": len(new), "kept_new": sum(r["keep"] for r in new),
            "backlog": len(rows) - len(new), "kept_backlog": sum(r["keep"] for r in rows if r["backlog"]),
            "drops": dict(drops.most_common()),
            "kept_by_lane": dict(sorted(Counter(r["lane"] for r in new if r["keep"]).items())),
            "location_drops": by("location", where),
            "level_drops": dict(sorted(by("level", lambda r: title_level(r["title"])).items())),
            "near_titles": dict(near.most_common(30)),
            "open_backlog_kept": sum(waiting.values()), "open_backlog_kept_by_ats": waiting,
            "drain": _drain_counts(conn, since, now or datetime.now(timezone.utc), cfg), "judge_again_pool": _judge_again_pool(conn, cfg.enabled_locations)}


def _not_queued_why(conn, now, cfg):
    """Released, kept-at-release, open backlog with no tailor row, by the first thing holding it back."""
    from watcher import tailor_queue
    load = tailor_queue.company_load(conn, now, cfg)
    why = Counter()
    for r in conn.execute("SELECT p.company, p.company_key, d.keep, t.key AS text FROM released r "
                          "JOIN postings p ON p.key = r.key JOIN decisions d ON d.key = r.key "
                          "LEFT JOIN posting_text t ON t.key = r.key LEFT JOIN tailor_jobs j ON j.key = r.key "
                          "WHERE r.kept = 1 AND p.closed_at IS NULL AND j.key IS NULL"):
        why["dropped_on_recheck" if not r["keep"] else "no_text" if r["text"] is None
            else "company_cooldown" if db.in_cooldown(conn, r["company"], now, cfg.cooldown_days, cfg.company_max)
            else "same_company_in_flight" if load[company_id(r["company_key"])] >= cfg.company_max else "ready"] += 1
    return dict(why.most_common())


def _drain_counts(conn, since, now, cfg):
    rel = conn.execute("SELECT kept, reason FROM released WHERE at >= ?", (since,)).fetchall()
    one = lambda q, *a: conn.execute(q, a).fetchone()[0]
    return {"released_today": len(rel), "kept_today": sum(r["kept"] for r in rel),
            "dropped_today": dict(Counter(r["reason"] for r in rel if not r["kept"]).most_common()),
            "released_not_queued": one("SELECT COUNT(*) FROM released r JOIN postings p ON p.key = r.key LEFT JOIN "
                                       "tailor_jobs j ON j.key = r.key WHERE r.kept = 1 AND p.closed_at IS NULL "
                                       "AND j.key IS NULL"),
            "not_queued_why": _not_queued_why(conn, now, cfg),
            "backlog_queued_today": one("SELECT COUNT(*) FROM tailor_jobs j JOIN postings p ON p.key = j.key "
                                        "WHERE p.backlog = 1 AND j.queued_at >= ?", since)}


def _judge_again_pool(conn, enabled):
    gh = conn.execute("SELECT COUNT(*) FROM decisions d JOIN postings p ON p.key = d.key WHERE p.ats = 'greenhouse' "
                      "AND p.backlog = 1 AND p.closed_at IS NULL AND d.reason = 'no_salary'").fetchone()[0]
    loc = conn.execute("SELECT p.location, p.workplace FROM decisions d JOIN postings p ON p.key = d.key "
                       "WHERE d.reason = 'location' AND p.closed_at IS NULL").fetchall()
    return {"greenhouse_backlog_no_salary": gh,
            "location_now_enabled": sum(best_key(r["location"], r["workplace"], enabled) is not None for r in loc)}


MAX_BODY = 5 * 1024 * 1024


def _bearer_ok(header, tok):
    return bool(tok) and hmac.compare_digest(header.encode(), f"Bearer {tok}".encode())


_SCHEME = re.compile(r"[A-Za-z]{1,20}")


def auth_shape(headers):
    """Describe the Authorization header for a 401 log line: count, scheme word and credential length, never the value."""
    vals = headers.get_all("Authorization") or []
    if not vals:
        return "auth=absent"
    first, _, rest = vals[0].partition(" ")
    if rest and _SCHEME.fullmatch(first):
        scheme, cred = first, rest
    else:
        scheme, cred = "none", vals[0]
    return f"auth=present count={len(vals)} scheme={scheme} cred_len={len(cred)}"


def _auth(headers, path, token, batch_token):
    """Batch routes, /v1/followups and the application mailbox (/v1/appmail/) take either token; every other /v1/ route
    takes the full token only."""
    h = headers.get("Authorization", "")
    if (path.startswith("/v1/batches/") or path in ("/v1/followups", "/v1/boards/discovered", "/v1/mail/send")
            or path.startswith("/v1/appmail/")) \
            and _bearer_ok(h, batch_token):
        return True
    return _bearer_ok(h, token)


PRIVACY_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>job watcher: privacy</title>
<style>body{font:16px/1.55 system-ui,sans-serif;max-width:40rem;margin:3rem auto;padding:0 1.25rem;color:#222}</style>
</head><body>
<h1>job watcher</h1>
<p>job watcher is a personal tool with one user, its owner. It watches public job boards and emails its owner about new
postings that fit their search.</p>
<h2>Privacy policy</h2>
<p><b>Google account access.</b> The app asks for these Google permissions, and only from its owner's own Gmail
accounts: sending email (Gmail <code>gmail.send</code>), used to send alert emails to the owner and, when the owner's
assistant answers a recruiter, that reply; and, on the mailbox the owner applies to jobs with, reading email
(<code>gmail.readonly</code>) and saving drafts and sending replies (<code>gmail.compose</code>). Those are used only to
read job mail sent to the owner and to answer it, as a draft or, for real hiring companies, as a sent reply. The app
never changes or deletes email, contacts or other Google data.</p>
<p><b>What is stored.</b> OAuth refresh tokens, kept as encrypted environment variables on the app's server, and the
public job postings the app has seen. Email is read when a reply draft is written and is not stored by the app; for
rejections it keeps only the company, the role title and the date. No other personal data is collected.</p>
<p><b>Sharing.</b> Nothing is sold or shared with anyone. Email read for a draft is passed only to the owner's own
assistant session that writes the draft. Google user data is never used for advertising, for training models, or for
anything other than the owner's own alerts and reply drafts. Use of information received from Google APIs follows the
Google API Services User Data Policy, including its Limited Use requirements.</p>
<p><b>Removing access.</b> The owner can revoke access at any time at myaccount.google.com/permissions; the app then
stops sending email and stops reading or drafting.</p>
<p><b>Contact.</b> Use the developer contact shown on the Google consent screen.</p>
</body></html>
"""


_DONE_PATH = re.compile(r"^/done/([A-Za-z0-9_-]{20,64})$")
_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>job watcher</title>
<style>body{font:18px/1.5 system-ui,sans-serif;max-width:30rem;margin:4rem auto;padding:0 1.25rem;color:#222}
button{font:inherit;padding:.75rem 1.25rem;border:0;border-radius:.5rem;background:#1a56db;color:#fff}</style>
</head><body>%s</body></html>
"""
DONE_ASK = _PAGE % "<p>Stop the reminders for this request?</p><form method=\"post\"><button>Mark it done</button></form>"
DONE_OK = _PAGE % "<p>Marked done. You won't get more reminders for it.</p>"


def make_server(db_path, token, port, batch_token=None, files_dir="/data/applications", policy="required_only",
                master_path=None, push=None, appmail=None, mainmail=None, reply_cap=15, tz="America/Chicago",
                intro_messages=False, public_url=None):
    """push(title, body, priority) -> bool sends a phone push; without one, follow-up pushes wait as pending.
    appmail is the application mailbox (watcher/appmail.py), or None when it isn't set up (its routes answer 503).
    mainmail is the main Gmail (mail.Gmail), which PUT /v1/mail/send replies from; reply_cap is its daily brake."""
    if push is None:
        push = lambda title, body, priority: False  # noqa: E731

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code, body="", ctype="text/plain"):
            data = body.encode()
            self.send_response(code)
            if data:
                self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if data:
                self.wfile.write(data)

        def _unauthorized(self, method):
            log.warning("401 %s %s %s", method, self.path.split("?")[0], auth_shape(self.headers))
            return self._send(401, "unauthorized")

        def _json(self, code, obj):
            return self._send(code, json.dumps(obj), "application/json")

        def _appmail(self, fn):
            """Run fn(mailbox) for an /v1/appmail/ route: 503 when the mailbox isn't set up, Gmail's status on a
            Gmail error (the body names the call only)."""
            from watcher.appmail import AppMailError
            if appmail is None:
                return self._send(503, "application mailbox not set up")
            try:
                return self._json(200, fn(appmail))
            except AppMailError as e:
                return self._send(e.status if 400 <= e.status < 600 else 502, str(e))

        def _mail_send(self, body):
            """A reply to a company from either mailbox, after outmail's checks: 400 names the rule a reply broke,
            409 a thread already answered in the last 12 hours, 429 the day's cap, 503 a mailbox that isn't set up."""
            from watcher import outmail
            from watcher.appmail import AppMailError
            try:
                fields, why = outmail.validate_send(json.loads(body))
            except ValueError:
                fields, why = None, "body must be JSON"
            if fields is None:
                return self._send(400, why)
            box = appmail if fields["mailbox"] == "app" else mainmail
            if box is None:
                return self._send(503, f"{fields['mailbox']} mailbox not set up")
            now = datetime.now(timezone.utc)
            conn = db.connect(db_path)
            try:
                if outmail.already_sent(conn, fields["thread"], now):
                    return self._send(409, "a reply already went to this thread in the last 12 hours")
                if outmail.sent_today(conn, now, tz) >= reply_cap:
                    return self._send(429, "today's reply cap is used; leave a draft")
                args = {k: fields[k] for k in ("to", "subject", "body", "cc")}
                if fields["mailbox"] == "app":
                    try:
                        res = appmail.send(fields["reply_to"], **args)
                    except AppMailError as e:
                        return self._send(e.status if 400 <= e.status < 600 else 502, str(e))
                else:
                    if not mainmail.reply(fields["thread"], **args):
                        return self._send(502, "main Gmail refused the reply")
                    res = {"sent": True, "thread": fields["thread"]}
                outmail.count(conn, now, fields["mailbox"], fields["thread"])
                return self._json(200, res)
            finally:
                conn.close()

        def _body(self):
            """Read the request body, or return None after sending 411/413 (never reads an oversized body)."""
            try:
                n = int(self.headers.get("Content-Length", ""))
            except ValueError:
                self._send(411, "length required")
                return None
            if n < 0 or n > MAX_BODY:
                self.close_connection = True
                self._send(413, "too large")
                return None
            return self.rfile.read(n)

        def do_GET(self):
            if self.path == "/health":
                return self._send(200, "ok")
            if self.path.split("?")[0] in ("/", "/privacy"):
                return self._send(200, PRIVACY_HTML, "text/html; charset=utf-8")
            if _DONE_PATH.match(self.path):  # opening the link changes nothing: mail scanners open links too
                return self._send(200, DONE_ASK, "text/html; charset=utf-8")
            if not _auth(self.headers, self.path, token, batch_token):
                return self._unauthorized("GET")
            if self.path == "/v1/status":
                conn = db.connect(db_path)
                try:
                    return self._json(200, status(conn, datetime.now(timezone.utc)))
                finally:
                    conn.close()
            if self.path == "/v1/batches/ping":
                return self._send(204)
            if self.path == "/v1/batches/next":
                from watcher import tailor_queue
                conn = db.connect(db_path)
                try:
                    bid = tailor_queue.next_for_worker(conn)
                finally:
                    conn.close()
                return self._json(200, {"id": bid}) if bid else self._send(204)
            if self.path == "/v1/followups":
                from watcher import followups
                conn = db.connect(db_path)
                try:
                    return self._json(200, followups.handled(conn, datetime.now(timezone.utc)))
                finally:
                    conn.close()
            if self.path.split("?")[0] == "/v1/appmail/threads":
                from watcher.appmail import INBOX_QUERY
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                query, limit = q.get("q", [INBOX_QUERY])[0][:300], q.get("limit", ["50"])[0]
                return self._appmail(lambda mb: mb.threads(query, int(limit) if limit.isdigit() else 50))
            m = _APPMAIL_THREAD.match(self.path)
            if m:
                return self._appmail(lambda mb: mb.thread(m.group(1)))
            if self.path == "/v1/appmail/drafts":
                return self._appmail(lambda mb: mb.drafts())
            m = _BATCH_PATH.match(self.path)
            if m:
                if not BATCH_RE.match(m.group(1)):
                    return self._send(400, "bad batch id")
                conn = db.connect(db_path)
                try:
                    floor = master_flags(master_path).salary_floor if master_path else None
                    b = batch_json(conn, m.group(1), policy, floor, intro_messages=intro_messages)
                finally:
                    conn.close()
                return self._json(200, b) if b else self._send(404, "not found")
            if self.path.split("?")[0] == "/v1/titles/near":
                from watcher import discovered
                conn = db.connect(db_path)
                try:
                    return self._json(200, discovered.near_titles(conn, datetime.now(timezone.utc), _cfg()))
                finally:
                    conn.close()
            if self.path.split("?")[0] == "/v1/postings/why":
                from watcher import discovered
                q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("company", [""])[0][:80]
                if not q.strip():
                    return self._send(400, "company is required")
                conn = db.connect(db_path)
                try:
                    return self._json(200, discovered.why(conn, q, datetime.now(timezone.utc), _cfg()))
                finally:
                    conn.close()
            if self.path == "/v1/boards/discovered":
                from watcher import discovered
                conn = db.connect(db_path)
                try:
                    return self._json(200, dict(discovered.status(conn, datetime.now(timezone.utc)),
                                                boards=discovered.known_list(conn)))
                finally:
                    conn.close()
            if self.path.split("?")[0] == "/v1/applications":
                q = re.search(r"[?&]hours=(\d{1,4})", self.path)
                conn = db.connect(db_path)
                try:
                    return self._json(200, recent_applications(conn, datetime.now(timezone.utc), int(q.group(1)) if q else 24, files_dir))
                finally:
                    conn.close()
            m = _FILE_PATH.match(self.path)
            if m:
                slug, name = m.groups()
                if not SLUG_RE.match(slug) or name not in FILES:
                    return self._send(400, "bad path")
                f = Path(files_dir) / slug / name
                if not f.is_file():
                    return self._send(404, "not found")
                data = f.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", CTYPE.get(f.suffix, "text/plain; charset=utf-8"))
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            return self._send(404, "not found")

        def do_POST(self):
            """The button on a request's done page, the only POST. The random token in the path is its key."""
            from watcher import followups
            self.close_connection = True  # any body is left unread
            m = _DONE_PATH.match(self.path)
            if not m:
                return self._send(404, "not found")
            conn = db.connect(db_path)
            try:
                ok = followups.mark_done(conn, datetime.now(timezone.utc), m.group(1))
            finally:
                conn.close()
            return self._send(200, DONE_OK, "text/html; charset=utf-8") if ok else self._send(404, "not found")

        def do_PUT(self):
            if not _auth(self.headers, self.path, token, batch_token):
                self.close_connection = True
                return self._unauthorized("PUT")
            body = self._body()
            if body is None:
                return
            if self.path == "/v1/batches/ping":
                return self._json(200, {"bytes": len(body)})
            if self.path == "/v1/followups":
                from watcher import followups
                try:
                    payload = json.loads(body)
                except ValueError:
                    return self._send(400, "body must be JSON")
                items, why = followups.validate(payload)
                if items is None:
                    return self._send(400, why)
                conn = db.connect(db_path)
                try:
                    return self._json(200, followups.record(conn, datetime.now(timezone.utc), items, push, public_url))
                finally:
                    conn.close()
            if self.path == "/v1/appmail/drafts":
                from watcher.appmail import validate_draft
                try:
                    fields, why = validate_draft(json.loads(body))
                except ValueError:
                    fields, why = None, "body must be JSON"
                if fields is None:
                    return self._send(400, why)
                return self._appmail(lambda mb: mb.create_draft(**fields))
            if self.path == "/v1/mail/send":
                return self._mail_send(body)
            if self.path == "/v1/boards/discovered":
                from watcher import discovered
                try:
                    payload = json.loads(body)
                except ValueError:
                    return self._send(400, "body must be JSON")
                rows, invalid, why = discovered.validate(payload)
                if rows is None:
                    return self._send(400, why)
                conn = db.connect(db_path)
                try:
                    out = discovered.ingest(conn, datetime.now(timezone.utc), rows, _pool())
                finally:
                    conn.close()
                return self._json(200, dict(out, invalid=invalid, received=len(rows)))
            if self.path == "/v1/feeds/linkedin":
                from watcher import linkedin
                try:
                    payload = json.loads(body)
                except ValueError:
                    return self._send(400, "body must be JSON")
                jobs, stats, why = linkedin.validate_upload(payload)
                if jobs is None:
                    return self._send(400, why)
                err = payload.get("error") if isinstance(payload.get("error"), str) else None
                conn = db.connect(db_path)
                try:
                    return self._json(200, linkedin.ingest_upload(conn, datetime.now(timezone.utc), _cfg(),
                                                                  _flags(master_path), jobs, stats, err and err[:300]))
                finally:
                    conn.close()
            if self.path == "/v1/feeds/wellfound":
                from watcher import wellfound
                try:
                    payload = json.loads(body)
                except ValueError:
                    return self._send(400, "body must be JSON")
                jobs, stats, why = wellfound.validate_upload(payload)
                if jobs is None:
                    return self._send(400, why)
                err = payload.get("error") if isinstance(payload.get("error"), str) else None
                conn = db.connect(db_path)
                try:
                    return self._json(200, wellfound.ingest_upload(conn, datetime.now(timezone.utc), _cfg(),
                                                                   _flags(master_path), jobs, stats, err and err[:300]))
                finally:
                    conn.close()
            if self.path == "/v1/submissions/requeue":
                from watcher import submitter
                try:
                    slugs = json.loads(body)["slugs"]
                except (ValueError, KeyError, TypeError):
                    slugs = None
                if not isinstance(slugs, list) or not all(isinstance(x, str) and SLUG_RE.match(x) for x in slugs):
                    return self._send(400, "slugs must be a list of slugs")
                conn = db.connect(db_path)
                try:
                    now = datetime.now(timezone.utc)
                    out = {}
                    for slug in slugs:
                        r = conn.execute("SELECT key FROM tailor_jobs WHERE slug = ?", (slug,)).fetchone()
                        out[slug] = submitter.requeue(conn, r["key"], now) if r else "unknown"
                finally:
                    conn.close()
                return self._json(200, out)
            m = _RESULT_PATH.match(self.path)
            if m:
                bid, slug = m.groups()
                if not BATCH_RE.match(bid) or not SLUG_RE.match(slug):
                    return self._send(400, "bad batch id or slug")
                res, why = _decode_result(body)
                if res is None:
                    return self._send(400, why)
                conn = db.connect(db_path)
                try:
                    out = save_result(conn, bid, slug, res, datetime.now(timezone.utc), files_dir)
                finally:
                    conn.close()
                return self._json(200, out) if out else self._send(404, "not in this batch")
            return self._send(404, "not found")

        def log_message(self, *a):
            pass

    return ThreadingHTTPServer(("0.0.0.0", port), Handler)
