"""The watch-only service: one worker per ATS host, a scheduler for the digest and nightly sweep, and the status API."""
import logging
import os
import sqlite3
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from watcher import db, discovered, notify, size as company_size, watchlist
from watcher import followups, inbox_alerts, mail, submitter, tailor_queue, tsenta_auth
from watcher.tsenta import TokenStore, TsentaClient
from watcher.api import make_server
from watcher.config import load_config
from watcher.digest import EMAIL_LIMIT, LIMIT, build_digest
from watcher.http import HostLimiter
from watcher.master import master_flags
from watcher.pollers import DETAIL, job_detail, list_board as _list_board
from watcher.geo import best_key
from watcher.lanes import lane_of
from watcher.models import Decision
from watcher.rules import RuleContext, _reach_entry, evaluate, precheck
from watcher.text import norm_title

log = logging.getLogger("watcher")
ATS = watchlist.ATS
DETAIL_TRIES = 3
DRAIN_DETAILS = 10  # Greenhouse (and Workable) descriptions fetched per poll for backlog being judged again (the others come with the list)


def process_board(conn, board, limiter, cfg, flags, now, topic, list_board=_list_board, detail=job_detail, post=None):
    status, posts = list_board(board, limiter)
    if status == 200 and not posts and watchlist.suspect_empty(conn, board):
        status = watchlist.EMPTY  # a board failure: nothing is closed
    first = watchlist.is_first_poll(conn, board, now)
    watchlist.record_poll(conn, board, status, now)
    out = {"status": status, "listed": len(posts), "new": 0, "kept": 0, "alerts": 0}
    if status != 200:
        return out
    open_ids = set()
    size = company_size.size_class(board.ats, board.slug, len(posts))
    drain = db.drain_candidates(conn, board, now, cfg.apply_max_age_days, no_pay=flags.salary_floor is not None,
                               small_days=cfg.small_max_age_days)
    fetches, host_down = 0, None

    def fetch(job_id):
        """A detail fetch. A host failure (rate limit, outage, network) charges no posting a try, and ends detail
        fetches for this poll: the listing is still worked through, so closing what's missing stays right."""
        nonlocal host_down
        status, full = detail(board, job_id, limiter)
        if full is None and watchlist.is_host_failure(status):
            host_down = status
        return status, full

    for p in posts:
        open_ids.add(p.job_id)
        if db.is_known(conn, p.key):
            seen = db.upsert_posting(conn, p, now, first)
            if p.key in drain and _reach_entry(p, cfg) is None:
                fetches += drain_one(conn, p, seen, cfg, flags, now, fetch, fetches < DRAIN_DETAILS and host_down is None, size)
            continue
        backlog = db.is_backlog(first, p.published, now)
        # Reach rules read only the title and location, so reach postings never need the description.
        wants_text = _reach_entry(p, cfg) is None and precheck(p.title, p.location, p.workplace, cfg, flags)
        gave_up = False
        if p.ats in DETAIL and p.text is None and wants_text and not backlog:
            _, full = (None, None) if host_down is not None else fetch(p.job_id)
            if full:
                p = with_detail(p, full)
            elif host_down is not None or db.bump_detail_failure(conn, p.key) < DETAIL_TRIES:
                continue  # stays unknown, so the next cycle tries the description again
            else:
                gave_up = True
        seen = db.upsert_posting(conn, p, now, first)
        if gave_up:
            db.save_decision(conn, p, Decision(False, "no_detail", lane_of(p.title),
                                               best_key(p.location, p.workplace, cfg.enabled_locations), 0, 0.0, False), now)
            continue
        ctx = RuleContext(cfg, flags, now, seen, db.in_cooldown(conn, p.company, now, cfg.cooldown_days, cfg.company_max),
                          db.identical_open_reqs(conn, p.company, norm_title(p.title)), size)
        d = evaluate(p, ctx)
        db.save_decision(conn, p, d, now)
        if d.keep and not seen.backlog:
            db.store_text(conn, p.key, p.text, p.questions, now)
        out["new"] += int(seen.is_new)
        out["kept"] += int(d.keep)
        if d.alert and not seen.backlog and db.claim_once(conn, "reach", p.key, now):
            notify.reach_alert(p, topic, post=post)  # counted even if the push fails; the claim is made
            out["alerts"] += 1
    db.mark_missing_closed(conn, board, open_ids, now)
    watchlist.mark_ok(conn, board, now, len(posts))
    if host_down is not None:
        out["status"] = host_down  # so the worker pauses the host; the board isn't charged
    return out


def with_detail(p, full):
    """The posting once its description is fetched. A Greenhouse detail is the whole posting (pay ranges, questions,
    offices), so it replaces the listing; a Workable detail adds only the text, and the listing keeps its location."""
    if p.ats == "greenhouse":
        full.published = full.published or p.published
        return full
    p.text, p.published = full.text, p.published or full.published
    return p


def drain_one(conn, p, seen, cfg, flags, now, fetch, may_fetch, size=None):
    """Judge a kept backlog posting again, with its description, and release it to the tailor queue if it is still
    kept. Greenhouse lists (and some Workable ones) carry no description, so those need a fetch (skipped when may_fetch is False; a fetch that
    keeps failing gives up after DETAIL_TRIES, and a host failure isn't counted). `fetch(job_id)` returns
    (status, Posting or None). Returns the number of fetches made."""
    fetched = 0
    if p.ats in DETAIL and p.text is None:
        if not may_fetch:
            return 0
        (status, full), fetched = fetch(p.job_id), 1
        if full:
            p = with_detail(p, full)
        else:
            if not watchlist.is_host_failure(status) and db.bump_detail_failure(conn, p.key) >= DETAIL_TRIES:
                db.release(conn, p.key, Decision(False, "no_detail", lane_of(p.title), None, 0, 0.0, False), now)
            return fetched
    ctx = RuleContext(cfg, flags, now, seen, db.in_cooldown(conn, p.company, now, cfg.cooldown_days, cfg.company_max),
                      db.identical_open_reqs(conn, p.company, norm_title(p.title)), size)
    d = evaluate(p, ctx)
    db.release(conn, p.key, d, now)
    if d.keep:
        db.store_text(conn, p.key, p.text, p.questions, now)
    return fetched


def worker_step(conn, ats, now, cfg, flags, limiter, queue, topic, list_board=_list_board, detail=job_detail, post=None,
                tier_cache=None):
    work = watchlist.next_work(conn, ats, now, cfg, queue, tier_cache)
    if work is None:
        return "idle"
    kind, board = work
    try:
        if kind == "poll":
            status = process_board(conn, board, limiter, cfg, flags, now, topic, list_board, detail, post)["status"]
        else:
            status, posts = list_board(board, limiter)
            promoted = status == 200 and watchlist.sweep_board(conn, board, posts, now, cfg, flags)
            watchlist.record_sweep(conn, board, status, now, promoted)
        return "host_error" if watchlist.is_host_failure(status) else kind
    except Exception as e:
        _rollback(conn)
        if _locked(e):  # another thread held the write lock past the busy timeout: not the board's fault
            log.warning("worker %s: database locked on %s/%s; not charged to the board", ats, board.ats, board.slug)
            return "error"
        log.exception("worker %s failed on %s/%s", ats, board.ats, board.slug)
        try:
            (watchlist.record_poll if kind == "poll" else watchlist.record_sweep)(conn, board, -2, now)
        except sqlite3.Error:
            _rollback(conn)
            log.warning("worker %s couldn't record the failure of %s/%s", ats, board.ats, board.slug, exc_info=True)
        return "error"


def _locked(e):
    return isinstance(e, sqlite3.OperationalError) and any(w in str(e) for w in ("locked", "busy"))


def _rollback(conn):
    """End a transaction a failed write left open, so the next step starts clean."""
    try:
        conn.rollback()
    except sqlite3.Error:
        pass


def queue_sweep(conn, queue, now, pool=None):
    """Refill every host's sweep queue from what is stored; returns how many boards were queued."""
    new = watchlist.start_sweep(conn, watchlist.load_pool(conn=conn) if pool is None else pool, now)
    for ats in ATS:
        queue[ats] = new.get(ats, deque())
    return sum(len(q) for q in new.values())


def _worker(ats, cfg, limiter, queue, heartbeat, stop):
    conn = db.connect(cfg.db_path)
    flags, flags_at = master_flags(cfg.master_path), time.monotonic()
    host_errors, tier_cache = 0, watchlist.TierCache()
    while not stop.is_set():
        try:
            if time.monotonic() - flags_at > 600:
                flags, flags_at = master_flags(cfg.master_path), time.monotonic()
            r = worker_step(conn, ats, datetime.now(timezone.utc), cfg, flags, limiter, queue, cfg.ntfy_topic,
                            tier_cache=tier_cache)
        except Exception:  # next_work's reads sit outside worker_step's try; the thread must outlive any one step
            log.exception("worker %s step failed; trying again in 5 s", ats)
            _rollback(conn)
            stop.wait(5)
            continue  # no heartbeat, so a worker that keeps failing still shows up in the health ping
        heartbeat[ats] = time.monotonic()
        if r == "host_error":
            host_errors += 1
            stop.wait(min(300, 5 * 2 ** host_errors))  # pause the whole host; don't charge its boards
            continue
        host_errors = 0
        if r == "idle":
            stop.wait(5)


def _scheduler(cfg, queue, heartbeat, stop):
    conn = db.connect(cfg.db_path)
    out = _outbox(cfg)
    if out.gmail is not None and db.claim_once(conn, "email_setup", "gmail-v1", datetime.now(timezone.utc)):
        ok = out.now("email alerts are on", "The watcher will email a summary of sends, errors and anything that needs "
                     "you every few hours, the evening digest at 8 PM, and reach-list and interview alerts at once.")
        log.info("setup email %s", "sent" if ok else "failed")
    tz = ZoneInfo(cfg.tz)
    last_ping = 0.0
    while not stop.is_set():
        now = datetime.now(timezone.utc)
        local = now.astimezone(tz)
        day = local.date().isoformat()
        try:
            if local.hour == cfg.digest_hour and db.claim_once(conn, "digest", day, now):
                if out.gmail is None or cfg.email_digest:
                    title, body = build_digest(conn, now - timedelta(hours=24), now, cfg,
                                               limit=EMAIL_LIMIT if out.gmail is not None else LIMIT)
                    out.now(title, body)
            if local.hour == cfg.sweep_hour and db.claim_once(conn, "sweep", day, now):
                demoted = watchlist.demote_stale(conn, now, keep=watchlist.pinned_boards(cfg))
                db.prune_text(conn, now)
                n = queue_sweep(conn, queue, now)
                log.info("nightly sweep queued %d boards; demoted %d stale boards", n, demoted)
            elif discovered.take_pending(conn):  # the discovery routine sent new boards: sweep them now, not at 2 AM
                log.info("discovered boards: sweep queued %d boards", queue_sweep(conn, queue, now))
            tailor_queue.step(conn, now, cfg, os.environ, alert=out.urgent)
        except Exception:
            log.exception("scheduler step failed")
        submitter.submit_tick(conn, now, cfg, os.environ, lambda: _tsenta_client(cfg), out.urgent,
                              os.environ.get("WATCHER_FILES", "/data/applications"),  # never raises
                              note=lambda t, b, u=None: out.note(t, b, u))
        try:  # reminders for employer requests that are still open
            followups.remind_tick(conn, now, lambda t, b, p: out.alert(t, b, priority=p), cfg.public_url)
        except Exception:
            log.exception("request reminders failed")
        try:
            out.flush()
        except Exception:
            log.exception("note flush failed")
        if cfg.ntfy_topic or out.gmail is not None or os.environ.get("ALERT_WEBHOOK_URL"):  # never raises; polls the Tsenta inbox at most every 15 minutes
            inbox_alerts.tick(conn, now, lambda: _tsenta_client(cfg), lambda t, b, p: out.alert(t, b, priority=p),
                              os.environ)
        try:
            alive = all(time.monotonic() - heartbeat.get(a, 0) < 600 for a in ATS)
            if alive and time.monotonic() - last_ping > 300:
                notify.ping(cfg.healthcheck_url)
                last_ping = time.monotonic()
        except Exception:
            log.exception("scheduler step failed")
        stop.wait(30)


class _Alerts:
    """The scheduler's alerts: email through mail.Outbox when Gmail is set up, else ntfy (per-send notes batched an
    hour at a time by notify.Batcher, as before)."""

    def __init__(self, cfg, gmail, every_s):
        self.gmail = gmail
        self.box = mail.Outbox(gmail, every_s=every_s, summary=getattr(cfg, "email_summary", True)) if gmail else None
        self.notes = None if gmail else notify.Batcher(cfg.ntfy_topic)
        self.topic = cfg.ntfy_topic
        self.unsent = []  # urgent alerts the mail service refused, tried again on flush

    def urgent(self, title, body):
        """Something that needs the user or stopped the sends: out at once, whatever the summary settings say. Its
        callers claim an alert once and never repeat it, so one that fails is kept here and tried again."""
        ok = self.alert(title, body, priority="high")
        if not ok:
            self.unsent.append((title, body))
        return ok

    def alert(self, title, body, url=None, priority="default"):
        if self.box:
            return self.box.alert(title, body, url, priority)
        return notify.push(self.topic, title, body, url=url, priority=priority)

    def note(self, title, body, url=None):
        if self.box:
            return self.box.alert(title, body, url)
        self.notes.add(title, body, url)

    def now(self, title, body):
        return self.box.now(title, body) if self.box else notify.push(self.topic, title, body)

    def flush(self):
        while self.unsent and time.monotonic() >= getattr(self, "retry_at", 0):
            if not self.alert(*self.unsent[0], priority="high"):
                self.retry_at = time.monotonic() + 600
                break
            self.unsent.pop(0)
        return self.box.flush() if self.box else self.notes.flush()


def _gmail(env):
    return mail.Gmail(env) if mail.configured(env) else None


def _appmail(env):
    from watcher import appmail
    on = appmail.configured(env)
    log.info("application mailbox %s", "on" if on else "off")
    return appmail.AppMailbox(env) if on else None


def _outbox(cfg):
    return _Alerts(cfg, notify.EMAIL, cfg.email_every_s)


def _tsenta_client(cfg):
    """None when there's no token file yet, so nothing Tsenta-related runs."""
    return TsentaClient(TokenStore(cfg.tsenta_token_path)) if cfg.tsenta_token_path.exists() else None


def run(cfg=None):
    logging.basicConfig(level=os.environ.get("WATCHER_LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
    cfg = cfg or load_config()
    notify.EMAIL = _gmail(os.environ)
    log.info("alerts by %s", "email" if notify.EMAIL else "webhook" if os.environ.get("ALERT_WEBHOOK_URL") else "ntfy" if cfg.ntfy_topic else "nothing (no alert channel set)")
    conn = db.connect(cfg.db_path)
    db.init_schema(conn)
    followups.TZ = ZoneInfo(cfg.tz)
    followups._ensure(conn)  # its new columns exist before the API and the scheduler both use them
    log.info("seeded %d active boards", watchlist.seed_active(conn))
    discovered.load_sizes(conn)
    watchlist.ensure_reach(conn, cfg, datetime.now(timezone.utc))
    log.info("Tsenta token file: %s", tsenta_auth.bootstrap_tokens(cfg.tsenta_token_path, os.environ.get("TSENTA_TOKENS")))
    limiter, queue, heartbeat, stop = HostLimiter(1.0), {}, {}, threading.Event()
    log.info("sweep queued %d boards", queue_sweep(conn, queue, datetime.now(timezone.utc)))  # a redeploy resumes it
    for ats in ATS:
        threading.Thread(target=_worker, args=(ats, cfg, limiter, queue, heartbeat, stop), daemon=True, name=ats).start()
    threading.Thread(target=_scheduler, args=(cfg, queue, heartbeat, stop), daemon=True, name="scheduler").start()
    from watcher import feeds
    threading.Thread(target=feeds.feeds_loop, args=(cfg, lambda: _tsenta_client(cfg), stop), daemon=True, name="feeds").start()
    srv = make_server(str(cfg.db_path), cfg.api_token, int(os.environ.get("PORT", "8080")), batch_token=cfg.batch_token,
                      files_dir=os.environ.get("WATCHER_FILES", "/data/applications"), policy=cfg.cover_letter,
                      intro_messages=cfg.intro_messages, master_path=cfg.master_path, appmail=_appmail(os.environ), mainmail=notify.EMAIL,
                      reply_cap=cfg.reply_daily_cap, tz=cfg.tz, public_url=cfg.public_url,
                      push=lambda t, b, p: (notify.EMAIL.send(t, b) if notify.EMAIL else
                                            notify.push(cfg.ntfy_topic, t, b, priority=p)))
    log.info("status API on :%s", srv.server_address[1])
    try:
        srv.serve_forever()
    finally:
        stop.set()
