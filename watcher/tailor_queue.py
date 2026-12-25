"""Tailor queue: kept jobs -> batches -> one API fire of the cloud task per batch.

Rules: off unless TAILOR_ENABLED=1;
1 batch in flight; at most batch_max jobs, in rank order; at least batch_min_gap_s between fires; a daily cap;
reach boards never queued; jobs past the cap wait for a later day; backlog jobs only once the poll loop has released
them, and at most backlog_daily_cap a day; at most company_max jobs per company sent in cooldown_days or in flight
(the next waits until one is turned down or fails, or a send ages out of the window); a fired (or stuck created) batch with
unfinished jobs expires after batch_expire_s and those jobs requeue once, then fail. A failed fire requeues its jobs and waits 30 min, doubling to 4 h; two failures in a row alert once.
Logs carry the batch id and status code only, never the fire URL or token.
"""
import json
import logging
import secrets
import urllib.request
from collections import Counter
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from watcher import db, intro, rules
from watcher.fit import WOULD_APPLY
from watcher.keys import key_slug
from watcher.text import company_id, norm

log = logging.getLogger(__name__)
FINAL = ("done", "stopped", "failed_check", "failed")
BACKOFF_BASE_S, BACKOFF_MAX_S = 1800, 4 * 3600
BETA = "experimental-cc-routine-2026-04-01"


def _http_post(url, data, headers):
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def _daily_cap(cfg, env):
    try:
        return int(env.get("TAILOR_DAILY_CAP") or cfg.tailor_daily_cap)
    except ValueError:
        return cfg.tailor_daily_cap


def _backlog_cap(cfg, env):
    try:
        return int(env.get("BACKLOG_DAILY_CAP") or cfg.backlog_daily_cap)
    except ValueError:
        return cfg.backlog_daily_cap


SETTLING = ("submitting", "retry", "unknown")  # the submitter's in-flight states


def company_load(conn, now, cfg):
    """Jobs per company (text.company_id) that take one of its company_max slots: sent in the cooldown window (not failed), or in flight
    (queued, in a batch, tailored and still sendable: open and inside the posting age, or a send still settling within
    the cooldown window, as the gate counts it). A send still settling counts once."""
    keys = {}
    cooldown = db.iso(now - timedelta(days=cfg.cooldown_days))
    in_flight = conn.execute(
        "SELECT j.key, p.company_key FROM tailor_jobs j JOIN postings p ON p.key = j.key "
        "LEFT JOIN submissions s ON s.key = j.key WHERE j.state IN ('queued', 'in_batch') "
        f"OR (j.state = 'done' AND s.key IS NULL AND p.closed_at IS NULL AND {db.fresh_sql()}) "
        f"OR (j.state = 'done' AND s.state IN ({', '.join('?' * len(SETTLING))}) AND s.decided_at >= ?)",
        (*db.fresh_cfg(now, cfg), *SETTLING, cooldown)).fetchall()
    sent = conn.execute("SELECT key, company_key FROM applications WHERE submitted_at >= ? "
                        "AND COALESCE(status, '') != 'failed'", (cooldown,)).fetchall()
    for key, company in [*in_flight, *sent]:
        keys.setdefault(company_id(company), set()).add(key)
    return Counter({company: len(k) for company, k in keys.items()})


def _day_start(now, cfg):
    local = now.astimezone(ZoneInfo(cfg.tz))
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


# The UTC hour of posting (ISO text): within one hour, rank or fit decides, not minutes.
HOUR = "substr(COALESCE(p.published, p.first_seen), 1, 13)"

def _eligible(conn, now, cfg, write=False):
    """Kept, open jobs posted within apply_max_age_days, with stored text and no tailor row (backlog only once
    released), not on a reach board or at a company whose company_max slots are taken by jobs sent or in flight.
    Fresh jobs come first, then the newest hour of posting, then rank order."""
    reach = {(r["ats"], r["slug"]) for r in cfg.reach}
    rows = conn.execute(
        "SELECT p.key, p.ats, p.board, p.company, p.company_key, p.backlog, p.title, p.location, p.workplace, t.text, "
        "d.loc_key FROM decisions d JOIN postings p ON p.key = d.key "
        "JOIN posting_text t ON t.key = d.key LEFT JOIN tailor_jobs j ON j.key = d.key "
        "LEFT JOIN released r ON r.key = d.key "
        "WHERE d.keep = 1 AND d.alert = 0 AND (p.backlog = 0 OR r.key IS NOT NULL) AND p.closed_at IS NULL "
        f"AND j.key IS NULL AND {db.fresh_sql()} AND {intro.held_sql(cfg)} "
        f"ORDER BY p.backlog, {HOUR} DESC, d.rank DESC, COALESCE(p.published, p.first_seen) DESC, d.decided_at",
        db.fresh_cfg(now, cfg)).fetchall()
    rows = _recheck(conn, rows, cfg, write)
    load = company_load(conn, now, cfg)
    return [r for r in rows if (r["ats"], r["board"]) not in reach and load[company_id(r["company_key"])] < cfg.company_max
            and not db.role_sent_elsewhere(conn, r["key"], now, cfg.cooldown_days)]


def _recheck(conn, rows, cfg, write):
    """Decisions are made once per posting, so a job kept under older rules meets the current posting rules here.
    With write (enqueue only), a drop sets keep = 0 with reason recheck:<rule> and is logged, and a changed location
    key is saved; without it (counts), dropped jobs are just left out."""
    out, changed = [], False
    for r in rows:
        reason, loc = rules.recheck(r["title"], r["location"], r["workplace"], r["text"], cfg)
        if reason:
            if write:
                conn.execute("UPDATE decisions SET keep = 0, reason = ? WHERE key = ?", (f"recheck:{reason}", r["key"]))
                log.info("recheck dropped %s: %s", r["key"], reason)
                changed = True
            continue
        if write and loc != r["loc_key"]:
            conn.execute("UPDATE decisions SET loc_key = ? WHERE key = ?", (loc, r["key"]))
            changed = True
        out.append(r)
    if changed:
        conn.commit()
    return out


def _used_today(conn, now, cfg):
    return conn.execute("SELECT COUNT(*) FROM tailor_jobs WHERE queued_at >= ?",
                        (db.iso(_day_start(now, cfg)),)).fetchone()[0]


def _backlog_today(conn, now, cfg):
    return conn.execute("SELECT COUNT(*) FROM tailor_jobs j JOIN postings p ON p.key = j.key "
                        "WHERE j.queued_at >= ? AND p.backlog = 1", (db.iso(_day_start(now, cfg)),)).fetchone()[0]


def enqueue_kept(conn, now, cfg, env=None):
    """Queue eligible jobs up to the daily cap, backlog jobs up to their own cap, and no company past company_max.
    Jobs left out get no row, so a later step reconsiders them (still open, the company still has a slot) with a fresh
    queued_at. Returns the number queued."""
    env = env or {}
    room = max(0, _daily_cap(cfg, env) - _used_today(conn, now, cfg))
    backlog_room = max(0, _backlog_cap(cfg, env) - _backlog_today(conn, now, cfg))
    rows, load = [], company_load(conn, now, cfg)
    for r in _eligible(conn, now, cfg, write=True):
        if len(rows) >= room:
            break
        if load[company_id(r["company_key"])] >= cfg.company_max or (r["backlog"] and backlog_room <= 0):
            continue
        backlog_room -= r["backlog"]
        load[company_id(r["company_key"])] += 1
        rows.append(r)
    for r in rows:
        conn.execute("INSERT INTO tailor_jobs (key, slug, state, engine, attempts, queued_at, updated_at) "
                     "VALUES (?, ?, 'queued', 'skill', 0, ?, ?)", (r["key"], key_slug(r["key"]), db.iso(now), db.iso(now)))
    conn.commit()
    return len(rows)


def queue_status(conn, now, cfg, env):
    """Today's tailor cap (from the variable when set), what it has used since local midnight, the room left, and
    the eligible jobs still waiting; the same for the backlog's own cap."""
    cap, used = _daily_cap(cfg, env), _used_today(conn, now, cfg)
    return {"cap": cap, "queued_today": used, "room": max(0, cap - used), "waiting": waiting(conn, now, cfg),
            "backlog_cap": _backlog_cap(cfg, env), "backlog_queued_today": _backlog_today(conn, now, cfg)}


def waiting(conn, now, cfg):
    """Eligible jobs not queued yet: past today's cap, they wait for a later day."""
    return len(_eligible(conn, now, cfg))


def _recent_batches(conn):
    return conn.execute("SELECT * FROM batches ORDER BY created_at DESC, rowid DESC").fetchall()


def _fail_streak(conn):
    n = 0
    for b in _recent_batches(conn):
        if b["state"] != "fire_failed":
            break
        n += 1
    return n


ENGINES = ("skill", "draft")


def choose_engine(conn, env):
    """TAILOR_ENGINE: skill (default), draft, or ab (each batch takes the engine the last fired one didn't)."""
    e = (env or {}).get("TAILOR_ENGINE") or "skill"
    if e in ENGINES:
        return e
    if e == "ab":
        last = conn.execute("SELECT engine FROM batches WHERE state != 'fire_failed' AND engine IS NOT NULL "
                            "ORDER BY created_at DESC, rowid DESC LIMIT 1").fetchone()
        return "draft" if last and last["engine"] == "skill" else "skill"
    return "skill"


def next_batch(conn, now, cfg, env=None, limit=None):
    """Create a batch of up to `limit` jobs (batch_max when None) when the rules allow; returns its id or None.
    Postings under fresh_minutes old go first, then the newest hour of posting, then rank."""
    if conn.execute("SELECT 1 FROM batches WHERE state IN ('created', 'fired') LIMIT 1").fetchone():
        return None
    last = conn.execute("SELECT fired_at FROM batches WHERE fired_at IS NOT NULL ORDER BY fired_at DESC LIMIT 1").fetchone()
    if last:
        streak = _fail_streak(conn)
        wait = min(BACKOFF_BASE_S * 2 ** (streak - 1), BACKOFF_MAX_S) if streak else cfg.batch_min_gap_s
        if now < db.parse(last["fired_at"]) + timedelta(seconds=wait):
            return None
    keys = [r["key"] for r in conn.execute(
        "SELECT j.key FROM tailor_jobs j JOIN decisions d ON d.key = j.key JOIN postings p ON p.key = j.key "
        f"WHERE j.state = 'queued' ORDER BY p.backlog, COALESCE(p.published, p.first_seen) >= ? DESC, {HOUR} DESC, "
        "d.rank DESC, COALESCE(p.published, p.first_seen) DESC, j.queued_at LIMIT ?",
        (db.iso(now - timedelta(minutes=cfg.fresh_minutes)), min(limit or cfg.batch_max, cfg.batch_max)))]
    if not keys:
        return None
    bid = now.strftime("b%Y%m%d%H%M%S") + secrets.token_hex(2)
    engine = choose_engine(conn, env)
    conn.execute("INSERT INTO batches (id, created_at, state, engine, fire_attempts, size) VALUES (?, ?, 'created', ?, 0, ?)",
                 (bid, db.iso(now), engine, len(keys)))
    conn.executemany("UPDATE tailor_jobs SET state = 'in_batch', batch_id = ?, engine = ?, updated_at = ? WHERE key = ?",
                     [(bid, engine, db.iso(now), k) for k in keys])
    conn.commit()
    return bid


def fire(batch_id, env, post=None):
    """Hand a batch to the tailoring runner. TAILOR_MODE=pull: nothing is sent; the batch waits for a worker to take
    it from GET /v1/batches/next (tools/worker/). Otherwise (TAILOR_MODE=routine, the default) POST the batch id to a
    claude.ai routine's fire URL. Returns (ok, status): ok on a 2xx reply or in pull mode; status is the HTTP code,
    "pull", the exception name, or "not configured"."""
    if (env.get("TAILOR_MODE") or "routine") == "pull":
        log.info("batch %s ready for a worker", batch_id)
        return True, "pull"
    url, tok = env.get("ROUTINE_FIRE_URL"), env.get("ROUTINE_TOKEN")
    if not url or not tok:
        log.warning("fire skipped for batch %s: fire URL or token not set", batch_id)
        return False, "not configured"
    headers = {"Authorization": f"Bearer {tok}", "anthropic-beta": BETA, "anthropic-version": "2023-06-01",
               "Content-Type": "application/json"}
    try:
        status = (post or _http_post)(url, json.dumps({"text": batch_id}).encode(), headers)
    except Exception as e:  # never log the exception text: it can carry the URL
        log.warning("fire failed for batch %s: %s", batch_id, type(e).__name__)
        return False, type(e).__name__
    log.info("fired batch %s: status %s", batch_id, status)
    return 200 <= status < 300, status


def next_for_worker(conn):
    """The oldest fired batch that still has jobs in it, for a pull-mode worker, or None."""
    r = conn.execute("SELECT b.id FROM batches b WHERE b.state = 'fired' AND EXISTS (SELECT 1 FROM tailor_jobs j "
                     "WHERE j.batch_id = b.id AND j.state = 'in_batch') ORDER BY b.fired_at, b.id LIMIT 1").fetchone()
    return r["id"] if r else None


def expire_stale(conn, now, cfg):
    """Expire fired (or stuck created) batches past batch_expire_s. Unfinished jobs requeue once, then fail.
    Returns batches expired."""
    cutoff = db.iso(now - timedelta(seconds=cfg.batch_expire_s))
    stale = [r["id"] for r in conn.execute(  # a 'created' batch whose process died before or during the fire too
        "SELECT id FROM batches WHERE (state = 'fired' AND fired_at < ?) OR (state = 'created' AND created_at < ?)",
        (cutoff, cutoff))]
    for bid in stale:
        conn.execute("UPDATE batches SET state = 'expired' WHERE id = ?", (bid,))
        conn.execute("UPDATE tailor_jobs SET state = CASE WHEN attempts >= 1 THEN 'failed' ELSE 'queued' END, "
                     "attempts = attempts + 1, batch_id = CASE WHEN attempts >= 1 THEN batch_id END, updated_at = ? "
                     "WHERE batch_id = ? AND state = 'in_batch'", (db.iso(now), bid))
        log.info("batch %s expired", bid)
    conn.commit()
    return len(stale)


def _out_of_applications(conn, now):
    """Submitting is paused because Tsenta's applications for the month are used up. Other pauses (sign-in, errors)
    clear in a day or less, so tailoring carries on through them."""
    from watcher import tsenta_auth
    return tsenta_auth.paused(conn, now) == "quota"


def age_out(conn, now, cfg):
    """Queued jobs whose posting is past apply_max_age_days are never tailored: state 'aged', which frees their
    company's slot. Runs after expire_stale, so jobs it requeues are aged out too. Returns how many."""
    n = conn.execute(
        "UPDATE tailor_jobs SET state = 'aged', updated_at = ? WHERE state = 'queued' AND EXISTS "
        f"(SELECT 1 FROM postings p WHERE p.key = tailor_jobs.key AND NOT {db.fresh_sql()})",
        (db.iso(now), *db.fresh_cfg(now, cfg))).rowcount
    conn.commit()
    return n


def ready_pool(conn, now, cfg, newer_than=None):
    """Tailored jobs worth applying to that wait to send: done, no submission row, fit and verdict good, posting open
    and within the age. With newer_than, only postings newer than it."""
    newer, args = ("AND COALESCE(p.published, p.first_seen) >= ?", (db.iso(newer_than),)) if newer_than else ("", ())
    return conn.execute(
        "SELECT COUNT(*) FROM tailor_jobs j JOIN postings p ON p.key = j.key LEFT JOIN submissions s ON s.key = j.key "
        "WHERE j.state = 'done' AND s.key IS NULL AND j.fit >= ? AND COALESCE(j.verdict, '') NOT IN ('stretch', 'skip') "
        f"AND p.closed_at IS NULL AND {db.fresh_sql()} {newer}",
        (WOULD_APPLY, *db.fresh_cfg(now, cfg), *args)).fetchone()[0]


def tailor_room(conn, now, cfg):
    """How many jobs the next batch may take (0: none). Enough to bring the ready pool up to cfg.ready_pool, or to
    what's left of today's send share when that is smaller. Plus, while the send window is open and the share isn't
    used, queued postings under fresh_minutes old, so a new posting is tailored at once for the held slot: only as
    many as fresh_reserve, less those already tailored or tailoring (in the window most new postings are that young,
    so letting them all through would undo the pacing). cfg.ready_pool 0 turns pacing off."""
    if not cfg.ready_pool:
        return cfg.batch_max
    from watcher import submitter
    target = cfg.ready_pool
    b = submitter.budget_status(conn, now, cfg) if cfg.send_budget else None
    if b is not None:
        target = min(target, b["left_today"])
    room = max(0, target - ready_pool(conn, now, cfg))
    if submitter.in_send_hours(now, cfg) and (b is None or b["left_today"] > 0):
        cutoff = now - timedelta(minutes=cfg.fresh_minutes)
        young = "AND COALESCE(p.published, p.first_seen) >= ?"
        queued, tailoring = (conn.execute(
            f"SELECT COUNT(*) FROM tailor_jobs j JOIN postings p ON p.key = j.key WHERE j.state = ? {young}",
            (state, db.iso(cutoff))).fetchone()[0] for state in ("queued", "in_batch"))
        room += min(queued, max(0, cfg.fresh_reserve - tailoring - ready_pool(conn, now, cfg, newer_than=cutoff)))
    return min(room, cfg.batch_max)


def step(conn, now, cfg, env, post=None, alert=None):
    """One scheduler step. Does nothing unless TAILOR_ENABLED=1."""
    if env.get("TAILOR_ENABLED") != "1":
        return
    expire_stale(conn, now, cfg)
    age_out(conn, now, cfg)
    enqueue_kept(conn, now, cfg, env)
    if _out_of_applications(conn, now):
        return  # Tsenta's month is used up: tailored jobs would go stale before the balance resets
    room = tailor_room(conn, now, cfg)
    if room <= 0:
        return  # tailoring more now would only make jobs that age out unsent
    bid = next_batch(conn, now, cfg, env, limit=room)
    if not bid:
        return
    ok, status = fire(bid, env, post)
    conn.execute("UPDATE batches SET state = ?, fired_at = ?, fire_attempts = fire_attempts + 1 WHERE id = ?",
                 ("fired" if ok else "fire_failed", db.iso(now), bid))
    if not ok:
        conn.execute("UPDATE tailor_jobs SET state = 'queued', batch_id = NULL, updated_at = ? WHERE batch_id = ?",
                     (db.iso(now), bid))
    conn.commit()
    if not ok and _fail_streak(conn) == 2 and alert is not None:
        alert("Tailor batches: fire failing", f"The cloud task fire failed twice in a row (last status {status}). "
                                              "Retrying with backoff up to every 4 hours.")
