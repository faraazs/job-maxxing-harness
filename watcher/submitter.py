"""The submitter: gate each tailored job, then submit it
through Tsenta with watcher/submit.py. Off unless SUBMIT_ENABLED=1 (live) or SUBMIT_DRY_RUN=1 (upload and check,
never apply); with both set, dry run wins. Never logs a token, a signed URL or a salary figure.
"""
import json
import logging
import re
from types import SimpleNamespace
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from watcher import db, followups, intro, rules, tsenta_auth
from watcher.submit import SubmitResult, submit_application
from watcher.fit import WOULD_APPLY, no_verdict, would_apply
from watcher.text import norm

log = logging.getLogger(__name__)
DEFAULT_ENGINES = ("skill", "draft", "draft_to_skill")  # engines whose results may be sent
PROFILE_KEYS = ("personalInformation", "workExperience", "workPreferences")


def _letter_required(conn, key, cfg):
    """Only a letter field someone saw holds a job here. For a form nobody read, the batch asks for the letter and its
    check fails without one, so a job tailored before that rule still goes out."""
    from watcher.api import letter_for
    policy = "any_field" if cfg.cover_letter == "any_or_unknown" else cfg.cover_letter
    row = conn.execute("SELECT questions FROM posting_text WHERE key = ?", (key,)).fetchone()
    try:
        questions = json.loads(row["questions"]) if row and row["questions"] else []
    except ValueError:
        questions = []
    return letter_for(questions, policy)


def _alnum(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _is_reach(j, cfg):
    """On a reach board, or a board or company carrying a reach name (a reach company's jobs can sit on another
    board under another slug): alert-only, never sent."""
    if (j["ats"], j["board"]) in {(r["ats"], r["slug"]) for r in cfg.reach}:
        return True
    names = {_alnum(n) for r in cfg.reach for n in (r.get("slug"), r.get("name"))} - {""}
    return any(n in _alnum(h) for n in names for h in (j["board"], j["company"]))


IN_FLIGHT = ("submitting", "retry", "unknown")  # live rows that may have gone, or will go again


def _company_full(conn, key, company, now, cfg):
    """Other jobs at this posting's company, sent (not failed) or live and in flight within the cooldown window, take
    all company_max slots. A send still settling counts once."""
    in_flight = {r[0] for r in conn.execute(
        "SELECT s.key FROM submissions s JOIN postings p ON p.key = s.key JOIN postings me ON me.key = ? "
        f"WHERE company_id(p.company_key) = company_id(me.company_key) AND s.key != ? AND s.mode = 'live' AND s.state IN ({', '.join('?' * len(IN_FLIGHT))}) "
        "AND s.decided_at >= ?", (key, key, *IN_FLIGHT, db.iso(now - timedelta(days=cfg.cooldown_days))))}
    others = (db.sent_keys(conn, norm(company), now, cfg.cooldown_days) | in_flight) - {key}
    return len(others) >= cfg.company_max


def _gate_row(conn, key):
    return conn.execute("SELECT j.state, j.engine, j.fit, j.verdict, j.slug, j.updated_at, p.company, p.closed_at, p.ats, "
                        "p.board, p.title, p.location, p.workplace, p.published, p.first_seen, p.backlog, p.url, t.text "
                        "FROM tailor_jobs j JOIN postings p ON p.key = j.key "
                        "LEFT JOIN posting_text t ON t.key = j.key WHERE j.key = ?", (key,)).fetchone()


def gate(conn, key, files_dir, now, cfg, engines=DEFAULT_ENGINES):
    """None when the job may be submitted; otherwise the reason it's skipped."""
    j = _gate_row(conn, key)
    reason = _quick_reason(conn, key, j, now, cfg, engines)
    if reason:
        return reason
    return _file_reason(conn, key, j, files_dir, now, cfg)


def _quick_reason(conn, key, j, now, cfg, engines):
    """The gate's checks that read only the database, cheap enough to run on every waiting job each step."""
    if not j or j["state"] != "done":
        return "not_done"
    if (j["engine"] or "skill") not in engines:
        return "engine"
    if conn.execute("SELECT 1 FROM applications WHERE key = ? AND COALESCE(status, '') != 'failed'", (key,)).fetchone():
        return "already_sent"
    if j["closed_at"]:
        return "closed"
    if _is_reach(j, cfg):
        return "reach"
    days = db.max_age(cfg, (getattr(cfg, "feed_small_window", False) and j["ats"] in ("tsenta", "linkedin"))
                      or db.posting_is_small(conn, j["ats"], j["board"], j["company"]))
    if j["ats"] == "tsenta" and j["board"] == "wellfound":
        days = max(days, cfg.wellfound_max_age_days)
    if not db.within_age(j["published"], j["first_seen"], j["backlog"], now, days):
        return "too_old"
    if db.role_sent_elsewhere(conn, key, now, cfg.cooldown_days):
        return "role_sent"
    if j["fit"] is None or j["fit"] < WOULD_APPLY:
        return "low_fit"
    if not would_apply(j["fit"], j["verdict"]):
        return "fit_verdict"
    if no_verdict(j["engine"], j["verdict"]):
        return "no_verdict"
    reason, _ = rules.recheck(j["title"], j["location"], j["workplace"], j["text"], cfg)
    if reason:
        return f"recheck:{reason}"
    return None


def _file_reason(conn, key, j, files_dir, now, cfg):
    """The gate's checks on the job's stored files, then the company's slots."""
    folder = Path(files_dir) / j["slug"]
    if not (folder / "resume.pdf").is_file() or not (folder / "profile.json").is_file():
        return "missing_files"
    check = (folder / "check.txt").read_text() if (folder / "check.txt").is_file() else ""
    if "RESULT: PASS" not in check:
        return "no_pass"
    try:
        prof = json.loads((folder / "profile.json").read_text())
    except ValueError:
        return "profile_fields"
    if not isinstance(prof, dict) or not all(isinstance(prof.get(k), (dict, list)) for k in PROFILE_KEYS):
        return "profile_fields"
    cover = (folder / "cover-letter.txt").read_text().strip() if (folder / "cover-letter.txt").is_file() else ""
    if not cover and _letter_required(conn, key, cfg):
        return "letter_missing"
    if intro.wants_intro(j["url"], cfg.intro_messages) and not (folder / intro.FILE).is_file():
        return "intro_missing"  # tailored before our answers were on: Tsenta would write the box itself
    if _company_full(conn, key, j["company"], now, cfg):
        return "cooldown"
    return None


COUNTED = ("submitted", "submitting")  # live applies made today, or in flight


def _local_date(dt, cfg):
    return dt.astimezone(ZoneInfo(cfg.tz)).date()


def cap_left(conn, now, cfg):
    """Live applies still allowed today (local time, cfg.tz): submit_cap_start a day for submit_ramp_days days from the first
    live submission, then submit_cap. Dry runs never count and never start the ramp."""
    cap, used = _cap_today(conn, now, cfg)
    return max(0, cap - used)


def _cap_today(conn, now, cfg):
    """(today's cap, live applies counted against it today)."""
    first = conn.execute("SELECT MIN(submitted_at) FROM submissions WHERE mode = 'live' AND submitted_at IS NOT NULL "
                         "AND state IN ('submitted', 'submitting', 'already')").fetchone()[0]
    today = _local_date(now, cfg)
    ramp = first is None or (today - _local_date(db.parse(first), cfg)).days < cfg.submit_ramp_days
    cap = cfg.submit_cap_start if ramp else cfg.submit_cap
    rows = conn.execute("SELECT submitted_at FROM submissions WHERE mode = 'live' AND state IN (?, ?) "
                        "AND submitted_at IS NOT NULL", COUNTED).fetchall()
    used = sum(_local_date(db.parse(r[0]), cfg) == today for r in rows)
    return cap, used


def since_posting(published, at):
    """How long after the posting's own date `at` is: '8 min', '5 h' or '3 days'. None when the date is unknown."""
    if not published:
        return None
    p = db.parse(published) if isinstance(published, str) else published
    return span(max(0, int((at - p).total_seconds() // 60)))


def span(minutes):
    minutes = int(minutes)
    if minutes < 120:
        return f"{minutes} min"
    return f"{minutes // 60} h" if minutes < 48 * 60 else f"{minutes // 1440} days"


def balance_left(client):
    """Applications left on the Tsenta plan: the balance reply's top-level `total` (the real shape, 2026-11-22),
    else the sum of every `remaining`; None when neither is there (logged as key names only)."""
    return balance_info(client)[0]


def balance_info(client):
    """(applications left, when the monthly cycle ends or None), from one balance read."""
    res = client.call("get-application-balance", {})
    return _total(res), _cycle_end(res)


def _cycle_end(res):
    v = (res.get("monthly") or {}).get("cycleEnd") if isinstance(res, dict) and isinstance(res.get("monthly"), dict) else None
    try:
        return db.parse(v.replace("Z", "+00:00")) if isinstance(v, str) and v else None
    except ValueError:
        return None


def _total(res):
    if isinstance(res, dict) and isinstance(res.get("total"), int):
        return res["total"]
    rem = [v["remaining"] for v in (res or {}).values() if isinstance(v, dict) and isinstance(v.get("remaining"), int)] \
        if isinstance(res, dict) else []
    if rem:
        return sum(rem)
    log.warning("balance reply had no total or remaining; keys: %s", sorted(res) if isinstance(res, dict) else type(res).__name__)
    return None


BUDGET_KEY, CYCLE_KEY = "send_budget", "tsenta_cycle_end"
FALLBACK_DAYS = 30  # days left when the cycle end is unknown: the smaller share, so a missing field never drains the month


def start_budget(conn, now, cfg, left, cycle_end):
    """Today's send budget, made at the local day's first balance read: what's left over the days left in the
    cycle, today included. Sends before it don't count, so a deploy or restart mid-day starts from the balance then.
    The cycle end is kept, so a reply without one uses the last known."""
    if cycle_end is not None:
        db.kv_set(conn, CYCLE_KEY, db.iso(cycle_end))
    else:
        known = db.kv_get(conn, CYCLE_KEY)
        cycle_end = db.parse(known) if known else None
    today = _local_date(now, cfg)
    days = (_local_date(cycle_end, cfg) - today).days + 1 if cycle_end is not None and cycle_end > now else FALLBACK_DAYS
    days = max(1, days)
    rec = {"date": today.isoformat(), "start": int(left), "at": db.iso(now), "days_left": days,
           "per_day": -(-int(left) // days)}
    db.kv_set(conn, BUDGET_KEY, json.dumps(rec))
    return rec


def in_send_hours(now, cfg):
    """True from send_hours' start to its end (local time, cfg.tz)."""
    lo, hi = cfg.send_hours
    return lo <= now.astimezone(ZoneInfo(cfg.tz)).hour < hi


def _window_share(now, cfg):
    """How much of today's share has accrued: 0 before send_hours start, 1 after they end (local time, cfg.tz)."""
    local = now.astimezone(ZoneInfo(cfg.tz))
    lo, hi = cfg.send_hours
    h = local.hour + local.minute / 60 + local.second / 3600
    return min(1.0, max(0.0, (h - lo) / (hi - lo)))


def budget_status(conn, now, cfg):
    """Today's budget: per_day, days_left, used (live sends since it was made), allowed_now (the share accrued so
    far), allowed_old (what of it a posting over fresh_minutes old may use: fresh_reserve slots are held for a newer
    one until the window closes) and left_today. None until the day's first balance read."""
    raw = db.kv_get(conn, BUDGET_KEY)
    try:
        rec = json.loads(raw) if raw else None
    except ValueError:
        rec = None
    if not rec or rec.get("date") != _local_date(now, cfg).isoformat():
        return None
    used = conn.execute("SELECT COUNT(*) FROM submissions WHERE mode = 'live' AND state IN (?, ?) AND submitted_at >= ?",
                        (*COUNTED, rec["at"])).fetchone()[0]
    share = _window_share(now, cfg)
    allowed = -(-rec["per_day"] * round(share * 3600) // 3600)  # ceil, in whole seconds
    return {"date": rec["date"], "per_day": rec["per_day"], "days_left": rec["days_left"], "used": used,
            "allowed_now": allowed, "allowed_old": max(0, allowed - (cfg.fresh_reserve if share < 1 else 0)),
            "left_today": max(0, rec["per_day"] - used)}


def _budget_holds(conn, now, cfg):
    b = budget_status(conn, now, cfg) if cfg.send_budget else None
    return b is not None and b["used"] >= b["allowed_now"]


def _reserve_only(conn, now, cfg):
    """While only the held slots are open: the cutoff a posting must be newer than to use one. Else None."""
    b = budget_status(conn, now, cfg) if cfg.send_budget else None
    if b is not None and b["used"] >= b["allowed_old"]:
        return now - timedelta(minutes=cfg.fresh_minutes)
    return None


def _posted_before(conn, key, cutoff):
    p = conn.execute("SELECT COALESCE(published, first_seen) AS at FROM postings WHERE key = ?", (key,)).fetchone()
    return p is None or p["at"] is None or p["at"] < db.iso(cutoff)


STUCK_AFTER = timedelta(minutes=10)
ERROR_PAUSE = timedelta(hours=4)
STREAK_KEY, QUOTA_KEY = "submit_error_streak", "submit_quota_checked_at"
MAX_SKIPS = 50


def submit_mode(env):
    """"dry_run", "live" or None. With both switches set, dry run wins."""
    if (env or {}).get("SUBMIT_DRY_RUN") == "1":
        return "dry_run"
    if (env or {}).get("SUBMIT_ENABLED") == "1":
        return "live"
    return None


def _engines(env):
    v = (env or {}).get("SUBMIT_ENGINES")
    return tuple(x.strip() for x in v.split(",") if x.strip()) if v else DEFAULT_ENGINES


def _since(conn, mode, now):
    """When this mode turned on: only jobs tailored since then are sent, so a shadow backlog never floods out."""
    k = f"submit_{mode}_since"
    v = db.kv_get(conn, k)
    if v:
        return db.parse(v)
    db.kv_set(conn, k, db.iso(now))
    return now


def _norm_url(u):
    """Lowercase, no scheme, www, fragment or trailing slash; the query string stays (gh_jid tells jobs apart)."""
    path, _, query = (u or "").strip().lower().split("#")[0].partition("?")
    return re.sub(r"^https?://(www\.)?", "", path.rstrip("/")) + (f"?{query}" if query else "")


def _phrase(job_id, url):
    """What to search Tsenta's job-link field for: the job id when the URL holds it (every ATS the watcher polls),
    else the URL's last path part."""
    jid = str(job_id or "").strip()
    return (jid if jid and jid in (url or "") else _norm_url(url).split("?")[0].rsplit("/", 1)[-1])[:120]


def find_in_list(client, job_id, url):
    """The Tsenta application sent for this posting, or None. Searches the job-link field for the job id, then
    compares whole URLs: Tsenta keeps the URL the apply was sent with (checked 2026-11-22). A miss proves nothing,
    since a query read is never complete (emails are never searched), so callers never re-apply on a miss."""
    res = client.call("list-applications", {"query": _phrase(job_id, url), "fields": ["job link"], "limit": 25,
                                            "includeCounts": False}) or {}
    want = _norm_url(url)
    return next((a for a in res.get("applications") or [] if want and _norm_url(a.get("url")) == want), None)


def _job(conn, key):
    return conn.execute("SELECT j.key, j.slug, j.fit, p.url, p.job_id, p.company, p.title, p.published FROM tailor_jobs j "
                        "JOIN postings p ON p.key = j.key WHERE j.key = ?", (key,)).fetchone()


def _row(conn, key):
    return conn.execute("SELECT * FROM submissions WHERE key = ?", (key,)).fetchone()


def _save(conn, key, **f):
    cols = list(f)
    conn.execute(f"INSERT INTO submissions (key, {', '.join(cols)}) VALUES (?{', ?' * len(cols)}) "
                 f"ON CONFLICT(key) DO UPDATE SET {', '.join(f'{c} = excluded.{c}' for c in cols)}", (key, *f.values()))
    conn.commit()


def _record(conn, job, now, status, tracking):
    db.record_application(conn, SimpleNamespace(key=job["key"], company=job["company"]), now, status, tracking)


def _who(job):
    return f"{job['company']} — {job['title']}"


def _error(conn, now, alert):
    n = int(db.kv_get(conn, STREAK_KEY) or 0) + 1
    db.kv_set(conn, STREAK_KEY, str(n))
    if n >= 3:
        db.kv_set(conn, STREAK_KEY, "0")
        tsenta_auth.set_pause(conn, "errors", now + ERROR_PAUSE)
        alert("Tsenta submits failing", "3 submit errors in a row. Submitting pauses for 4 hours, then tries again.")


def _quota_recheck(conn, now, client):
    last = db.kv_get(conn, QUOTA_KEY)
    if last and now - db.parse(last) < timedelta(hours=1):
        return
    db.kv_set(conn, QUOTA_KEY, db.iso(now))
    try:
        left = balance_left(client)
    except Exception as e:
        log.warning("quota recheck: balance read failed: %s", type(e).__name__)
        return
    if left is None or left > 0:
        tsenta_auth.clear_pause(conn, "quota")


def _pause_quota(conn, now, cfg, alert):
    """Pause for quota. The pause clears hourly while the balance reads above 0, so the alert goes once a local day,
    not once a pause."""
    tsenta_auth.set_pause(conn, "quota")
    db.kv_set(conn, QUOTA_KEY, db.iso(now))
    if db.claim_once(conn, "submit_alert", f"quota:{_local_date(now, cfg).isoformat()}", now):
        alert("Tsenta: out of applications", "Submitting is paused until the plan has applications again. "
                                             "The watcher checks every hour.")


def _resolve_stuck(conn, now, client, alert):
    """A live row left `submitting` (an apply that raised, timed out or replied unsure). Never applies again: found
    in Tsenta's list it becomes submitted, otherwise it goes on the hand list with one alert. A failed lookup waits
    STUCK_AFTER before the next try and counts as a submit error."""
    r = conn.execute("SELECT key FROM submissions WHERE state = 'submitting' AND mode = 'live' "
                     "AND decided_at < ? ORDER BY decided_at LIMIT 1", (db.iso(now - STUCK_AFTER),)).fetchone()
    if not r:
        return
    job = _job(conn, r["key"])
    try:
        found = find_in_list(client, job["job_id"], job["url"])
    except Exception as e:
        log.warning("submit %s: list lookup failed: %s", job["key"], type(e).__name__)
        _save(conn, job["key"], decided_at=db.iso(now))
        _error(conn, now, alert)
        return
    if found:
        _save(conn, job["key"], state="submitted", app_id=found.get("applicationId"), status=found.get("status"),
              status_at=db.iso(now), detail="found in list-applications after an interrupted apply")
        if not conn.execute("SELECT 1 FROM applications WHERE key = ?", (job["key"],)).fetchone():
            _record(conn, job, now, "submitted", None)
        log.info("submit %s: interrupted apply found in Tsenta's list", job["key"])
        return
    _save(conn, job["key"], state="unknown", detail="interrupted apply; not found in Tsenta's list")
    alert("Check one application by hand", f"{_who(job)}: an apply was interrupted and Tsenta's list doesn't show "
                                           "it. It won't be retried.")


def _window(since, now, mode, cfg):
    """Jobs tailored since `since` are sent. Live mode also takes any job tailored within the posting age, so pausing
    sends (which resets the live window) never strands a fresh job; the age rule and the budget keep a backlog from
    flooding out."""
    return min(since, now - timedelta(days=db.max_age(cfg, True))) if mode == "live" else since


def _settle(conn, since, now, mode, cfg, engines):
    """Record a skip for every waiting job the database checks turn down. _next stops at the first sendable job, so
    without this, jobs below it in the send order (low fit, too old) would never get a row, and would hold their
    company's slots and the tailor pool while the budget holds sends back."""
    keys = [r["key"] for r in conn.execute(
        "SELECT j.key FROM tailor_jobs j LEFT JOIN submissions s ON s.key = j.key WHERE j.state = 'done' AND s.key IS NULL "
        "AND (j.updated_at >= ? OR j.key IN (SELECT key FROM requeued))", (db.iso(since),))]
    for key in keys:
        reason = _quick_reason(conn, key, _gate_row(conn, key), now, cfg, engines)
        if reason:
            _save(conn, key, state="skipped", reason=reason, mode=mode, decided_at=db.iso(now))


def _next(conn, since, now, mode, cfg, files_dir, engines, fresh_after=None):
    """The next job to send, after recording a skip for each job the gate turns down: the newest hour of posting
    first, and within an hour the better fit, then rank. An undated posting goes by when it was first seen. With
    fresh_after, only postings newer than it."""
    at = "COALESCE(p.published, p.first_seen)"
    newer, args = (f"AND {at} >= ? ", (db.iso(fresh_after),)) if fresh_after else ("", ())
    for _ in range(MAX_SKIPS):
        r = conn.execute(
            "SELECT j.key FROM tailor_jobs j JOIN decisions d ON d.key = j.key JOIN postings p ON p.key = j.key "
            "LEFT JOIN submissions s ON s.key = j.key "
            "WHERE j.state = 'done' AND (j.updated_at >= ? OR j.key IN (SELECT key FROM requeued)) "
            f"AND (s.key IS NULL OR (s.state = 'retry' AND s.decided_at < ?)) AND {intro.held_sql(cfg)} {newer}"
            f"ORDER BY substr({at}, 1, 13) DESC, j.fit DESC, {at} DESC, d.rank DESC, j.updated_at LIMIT 1",
            (db.iso(since), db.iso(now - STUCK_AFTER), *args)).fetchone()
        if not r:
            return None
        reason = gate(conn, r["key"], files_dir, now, cfg, engines=engines)
        if reason is None:
            return r["key"]
        _save(conn, r["key"], state="skipped", reason=reason, mode=mode, decided_at=db.iso(now))
    return None


def requeue(conn, key, now):
    """Let a job tailored before live turned on, or held by a dry run or a skip, into the live queue. It still goes
    through the whole gate. A live send, or one in flight, is left alone. Returns "requeued" or why not."""
    j = conn.execute("SELECT state FROM tailor_jobs WHERE key = ?", (key,)).fetchone()
    if not j:
        return "unknown"
    if j["state"] != "done":
        return "not_done"
    s = conn.execute("SELECT state, mode FROM submissions WHERE key = ?", (key,)).fetchone()
    if s and s["mode"] != "dry_run" and s["state"] != "skipped":
        return "already_live"
    conn.execute("DELETE FROM submissions WHERE key = ?", (key,))
    conn.execute("INSERT OR REPLACE INTO requeued (key, at) VALUES (?, ?)", (key, db.iso(now)))
    conn.commit()
    return "requeued"


def step(conn, now, cfg, env, client, alert, files_dir, submit=submit_application, note=None):
    """One submit step: at most one application. Returns the key it acted on, or None. `note(title, body, url)` is
    the quiet push: one per live send, and one a day when the limit holds a job back."""
    mode = submit_mode(env)
    if mode is None:
        return None
    reason = tsenta_auth.paused(conn, now)
    if reason:
        if reason == "quota":
            _quota_recheck(conn, now, client)
        return None
    since = _window(_since(conn, mode, now), now, mode, cfg)
    if mode == "live":
        _resolve_stuck(conn, now, client, alert)
    engines = _engines(env)
    _settle(conn, since, now, mode, cfg, engines)
    if mode == "live" and _budget_holds(conn, now, cfg):  # no Tsenta call while today's share is used
        return None
    held = _reserve_only(conn, now, cfg) if mode == "live" else None
    key = _next(conn, since, now, mode, cfg, files_dir, engines, fresh_after=held)
    if key is None:
        return None
    if mode == "live":
        if cap_left(conn, now, cfg) <= 0:
            if note is not None and db.claim_once(conn, "limit_note", _local_date(now, cfg).isoformat(), now):
                j = _job(conn, key)
                note("Send limit reached", f"All {_cap_today(conn, now, cfg)[0]} of today's sends are used. Next up: "
                     f"{_who(j)} (fit {j['fit']}), after local midnight.", j["url"])
            return None
        try:
            left, cycle_end = balance_info(client)
        except Exception as e:
            log.warning("balance read failed: %s", type(e).__name__)
            _error(conn, now, alert)
            return None
        if left is not None and left <= 0:
            _pause_quota(conn, now, cfg, alert)
            return None
        if cfg.send_budget and left is not None and budget_status(conn, now, cfg) is None:
            start_budget(conn, now, cfg, left, cycle_end)  # the day's first read
            held = _reserve_only(conn, now, cfg)
            if _budget_holds(conn, now, cfg) or (held and _posted_before(conn, key, held)):
                return None
    elif conn.execute("SELECT COUNT(*) FROM submissions WHERE mode = 'dry_run' AND state = 'dry_run' AND decided_at >= ?",
                      (db.iso(now - timedelta(days=1)),)).fetchone()[0] >= cfg.submit_cap:
        return None
    job = _job(conn, key)
    if mode == "live":  # Tsenta's own history holds sends the watcher never saw (Auto Apply, the Mac)
        try:
            prior = find_in_list(client, job["job_id"], job["url"])
        except Exception as e:
            log.warning("submit %s: pre-apply lookup failed: %s", key, type(e).__name__)
            _error(conn, now, alert)
            return None
        if prior:
            _save(conn, key, state="already", mode=mode, decided_at=db.iso(now), app_id=prior.get("applicationId"),
                  status=prior.get("status"), detail="already in Tsenta's list before the apply")
            _record(conn, job, now, "already", None)
            return key
    prev = _row(conn, key)
    attempts = ((prev["attempts"] or 0) if prev else 0) + 1
    _save(conn, key, state="submitting" if mode == "live" else "checking", mode=mode, attempts=attempts,
          decided_at=db.iso(now), submitted_at=db.iso(now) if mode == "live" else None)
    try:
        r = submit(client, Path(files_dir) / job["slug"], job["url"], dry_run=(mode == "dry_run"))
    except (Exception, SystemExit) as e:  # a timeout or reset mid-apply: the row stays `submitting` for the list check
        log.warning("submit %s raised %s", key, type(e).__name__)
        if mode == "dry_run":
            _save(conn, key, state="failed", detail=f"dry run raised {type(e).__name__}")
        _error(conn, now, alert)
        return key
    if mode == "dry_run":  # a dry run never records an application, whatever the submit function says
        _save(conn, key, state="dry_run" if r.status == "dry_run" else "failed", detail=r.detail[:300])
        return key
    _apply_result(conn, now, cfg, client, alert, job, r, attempts)
    if r.status == "submitted" and note is not None:
        ago = since_posting(job["published"], now)
        note(f"Applied: {job['company']}", " · ".join([job["title"], f"fit {job['fit']}"] + ([f"{ago} after posting"] if ago else [])),
             job["url"])
    return key


def _track_asks(conn, now, job):
    """Put the extra steps this posting asked for on the open-requests list. The send went, so nothing here may raise."""
    try:
        r = conn.execute("SELECT asks FROM tailor_jobs WHERE key = ?", (job["key"],)).fetchone()
        followups.add_steps(conn, now, job["key"], job["company"], job["title"], job["url"], json.loads((r and r["asks"]) or "[]"))
    except Exception as e:
        log.warning("submit %s: extra steps not tracked: %s", job["key"], type(e).__name__)


def _apply_result(conn, now, cfg, client, alert, job, r, attempts):
    key = job["key"]
    log.info("submit %s: %s", key, r.status)
    if r.status == "submitted":
        no_id = not r.detail or r.detail.startswith("no applicationId")
        app_id = None if no_id else r.detail
        if no_id:  # the detail holds the reply's key names, never values
            log.warning("submit %s: %s", key, r.detail[:300])
            try:
                app_id = (find_in_list(client, job["job_id"], job["url"]) or {}).get("applicationId")
            except Exception as e:  # the send went; follow_up looks again
                log.warning("submit %s: app id lookup failed: %s", key, type(e).__name__)
        _save(conn, key, state="submitted", app_id=app_id, tracking_url=r.tracking_url, status="SUBMITTED",
              status_at=db.iso(now), **({"detail": r.detail[:300]} if no_id else {}))
        _record(conn, job, now, "submitted", r.tracking_url)
        db.kv_set(conn, STREAK_KEY, "0")
        _track_asks(conn, now, job)
    elif r.status == "already":
        _save(conn, key, state="already", detail=r.detail[:300])
        _record(conn, job, now, "already", None)
    elif r.status == "quota":
        conn.execute("DELETE FROM submissions WHERE key = ?", (key,))
        conn.commit()
        _pause_quota(conn, now, cfg, alert)
    elif r.status == "manual":
        _save(conn, key, state="manual", detail=r.detail[:300])
    elif r.status == "profile_error":
        _save(conn, key, state="failed", reason="profile_error", detail=r.detail[:300])
        alert("Tsenta refused a profile", f"{_who(job)}: Tsenta rejected the application's profile. It won't be retried.")
    elif r.status == "unsure":  # Tsenta may have it: the row stays `submitting` for the list lookup, never a blind retry
        _save(conn, key, detail=r.detail[:300])
        _error(conn, now, alert)
    else:  # "error": failed before the apply, so nothing went
        _save(conn, key, state="retry" if attempts < 2 else "failed", detail=r.detail[:300])
        _error(conn, now, alert)


TERMINAL_FAILED = ("FAILED", "ERROR", "CANCELLED")
FOLLOW_EVERY, FOLLOW_FOR, FOLLOW_MAX = timedelta(minutes=2), timedelta(hours=2), 3
DAILY_DAYS = 14
NO_ID_WINDOW = timedelta(days=1)  # older sends without an id are left alone, so a deploy never alerts on old rows


def _then(detail, more):
    """A row's detail with a later finding added, so the reply's key names stay for whoever checks."""
    return f"{detail} | {more}" if detail else more


def _find_missing_ids(conn, now, client, alert):
    """A send whose reply had no application ID, which Tsenta's list didn't show at the apply: look again every
    2 minutes for 2 hours, at most 3 a step, since the list can lag the apply. Still missing after that, one alert,
    because nothing else can follow it. The row stays submitted (it may have gone, so the cooldown holds)."""
    rows = conn.execute(
        "SELECT key, submitted_at, detail FROM submissions WHERE mode = 'live' AND state = 'submitted' AND app_id IS NULL "
        "AND COALESCE(terminal, 0) = 0 AND submitted_at >= ? AND (status_at IS NULL OR status_at <= ?) "
        "ORDER BY status_at LIMIT ?", (db.iso(now - NO_ID_WINDOW), db.iso(now - FOLLOW_EVERY), FOLLOW_MAX)).fetchall()
    for r in rows:
        job = _job(conn, r["key"])
        try:
            found = find_in_list(client, job["job_id"], job["url"])
        except Exception as e:
            log.warning("submit %s: app id lookup failed: %s", r["key"], type(e).__name__)
            _save(conn, r["key"], status_at=db.iso(now))
            continue
        if found and found.get("applicationId"):
            _save(conn, r["key"], app_id=found["applicationId"], status=found.get("status") or "SUBMITTED",
                  status_at=db.iso(now), detail=_then(r["detail"], "application ID found in Tsenta's list after the apply"))
            log.info("submit %s: application ID found in Tsenta's list", r["key"])
        elif db.parse(r["submitted_at"]) < now - FOLLOW_FOR:
            _save(conn, r["key"], status_at=db.iso(now), terminal=1,
                  detail=_then(r["detail"], "no application ID; not in Tsenta's list 2 hours after the apply"))
            if db.claim_once(conn, "submit_alert", f"{r['key']}:no_id", now):
                alert("Check one application by hand", f"{_who(job)}: Tsenta took the apply but sent back no "
                                                       "application ID, and its list still doesn't show it 2 hours "
                                                       "later. It won't be retried.")
        else:
            _save(conn, r["key"], status_at=db.iso(now))


def follow_up(conn, now, env, client, alert, daily=False):
    """Follow Tsenta's status after a live submit: every 2 minutes for 2 hours until terminal, at most 3 a step;
    daily=True refreshes the last 14 days. A failed send frees the company's cooldown; failed or needs-action alerts
    once. Off unless live submitting is on. Returns the number of applications checked."""
    if submit_mode(env) != "live":
        return 0
    if not daily:
        _find_missing_ids(conn, now, client, alert)
    if daily:
        rows = conn.execute("SELECT key, app_id FROM submissions WHERE mode = 'live' AND state = 'submitted' "
                            "AND app_id IS NOT NULL AND submitted_at >= ?", (db.iso(now - timedelta(days=DAILY_DAYS)),)).fetchall()
    else:
        rows = conn.execute(
            "SELECT key, app_id FROM submissions WHERE mode = 'live' AND state = 'submitted' AND app_id IS NOT NULL "
            "AND submitted_at >= ? AND (status_at IS NULL OR status_at <= ?) AND COALESCE(terminal, 0) = 0 "
            "ORDER BY status_at LIMIT ?", (db.iso(now - FOLLOW_FOR), db.iso(now - FOLLOW_EVERY), FOLLOW_MAX)).fetchall()
    n = 0
    for r in rows:
        try:
            st = client.call("get-application-status", {"applicationId": r["app_id"]}) or {}
        except Exception as e:  # one bad reply doesn't stop the rest
            log.warning("status for %s failed: %s", r["key"], type(e).__name__)
            continue
        n += 1
        status = str(st.get("status") or st.get("jobStatus") or "")
        terminal = bool(st.get("isTerminal"))
        failed = status.upper() in TERMINAL_FAILED or (terminal and bool(st.get("errorCode")))
        terminal = terminal or failed
        _save(conn, r["key"], status=status, status_at=db.iso(now), terminal=int(terminal))
        job = _job(conn, r["key"])
        if failed:
            freed = conn.execute("UPDATE applications SET status = 'failed' WHERE key = ? AND COALESCE(status, '') != 'failed'",
                                 (r["key"],)).rowcount
            if freed:  # the slot this send held is free, once, so jobs it pushed out at its company get another look
                conn.execute(
                    "DELETE FROM submissions WHERE state = 'skipped' AND reason = 'cooldown' AND key IN (SELECT p.key FROM "
                    "postings p JOIN postings me ON me.key = ? WHERE company_id(p.company_key) = company_id(me.company_key))", (r["key"],))
            conn.commit()
            if db.claim_once(conn, "submit_alert", f"{r['key']}:failed", now):
                alert("Tsenta couldn't send an application", f"{_who(job)}: Tsenta reports the send failed. "
                                                             "The company's cooldown is lifted.")
        elif st.get("needsAction") and db.claim_once(conn, "submit_alert", f"{r['key']}:needs", now):
            alert("An application needs you", f"{_who(job)}: Tsenta says it needs action ({status}).")
    return n


REFRESH_KEY = "tsenta_refreshed_at"


SEED_KEY = "cooldowns_seeded_at"


def _applied_at(s):
    try:
        return db.parse(s.replace("Z", "+00:00")) if isinstance(s, str) and s else None
    except ValueError:
        return None


def seed_cooldowns(conn, now, cfg, client, page_size=50, max_pages=20):
    """Once, before the first submit step: each company Tsenta sent an application to in the last cooldown_days goes
    into `applications` (key `tsenta:<company>`, status `tsenta_history`, sent at Tsenta's appliedAt), so a send made
    outside the watcher, such as the end-to-end test of 2026-11-22, cools its company too. Older history is ignored
    (the user's fresh start). Marked done only after a whole read: a failed read raises and runs again next tick.
    Returns how many companies it added."""
    if db.kv_get(conn, SEED_KEY):
        return 0
    cutoff, found = now - timedelta(days=cfg.cooldown_days), {}
    for page in range(1, max_pages + 1):
        res = client.call("list-applications", {"groupBy": "company", "limit": page_size, "page": page}) or {}
        rows = res.get("applications")
        if not isinstance(rows, list):
            raise ValueError(f"list-applications gave no applications list (keys: {sorted(res)})")
        past = False
        for a in rows:  # newest first
            at = _applied_at(a.get("appliedAt"))
            if at is None:
                continue
            if at < cutoff:
                past = True
                break
            name = norm(a.get("companyName"))
            if name:
                found.setdefault(name, at)
        if past or not rows or page >= ((res.get("pagination") or {}).get("totalPages") or page):
            break
    for name, at in found.items():
        key = f"tsenta:{name}"
        conn.execute("INSERT INTO applications (key, company_key, submitted_at, status) SELECT ?, ?, ?, 'tsenta_history' "
                     "WHERE NOT EXISTS (SELECT 1 FROM applications WHERE key = ?)", (key, name, db.iso(at), key))
    db.kv_set(conn, SEED_KEY, db.iso(now))
    conn.commit()
    log.info("cooldown seed: %d companies from Tsenta's history", len(found))
    return len(found)


def submit_tick(conn, now, cfg, env, client_factory, alert, files_dir, step=step, follow=follow_up, seed=seed_cooldowns,
                note=None):
    """The scheduler's submit work for one loop. The token is refreshed hourly whenever a token file exists
    (client_factory returns None when there isn't one); the submit step and status follow-up run only when a switch
    is on, and the 14-day status refresh once a local day. Never raises: a Tsenta failure can't starve the digest,
    the tailor queue or the health ping."""
    try:
        mode = submit_mode(env)
        if mode is None:
            for m in ("live", "dry_run"):
                if db.kv_get(conn, f"submit_{m}_since"):
                    db.kv_set(conn, f"submit_{m}_since", "")  # turning it on again starts a fresh window
        client = client_factory()
        if client is None:
            return
        last = db.kv_get(conn, REFRESH_KEY)
        if not last or now - db.parse(last) >= timedelta(hours=1):
            db.kv_set(conn, REFRESH_KEY, db.iso(now))
            tsenta_auth.refresh(conn, client, now, alert)
        if mode is None:
            return
    except Exception:
        log.exception("submit tick failed")
        return
    try:
        seed(conn, now, cfg, client)
        seeded = True
    except Exception:
        log.exception("submit tick: cooldown seed failed; the submit step waits for it")
        seeded = False
    # each part on its own, so a failing submit step never stops the status follow-up
    steps = (("step", lambda: step(conn, now, cfg, env, client, alert, files_dir, note=note)),) if seeded else ()
    for what, fn in steps + (("follow-up", lambda: follow(conn, now, env, client, alert)),
                     ("daily follow-up", lambda: db.claim_once(conn, "submit_daily", _local_date(now, cfg).isoformat(), now)
                      and follow(conn, now, env, client, alert, daily=True))):
        try:
            fn()
        except Exception:
            log.exception("submit tick: %s failed", what)
