"""Phone alerts for job mail that needs the user, read from the Tsenta inbox (which syncs the Gmail that Tsenta applies
with). Interviews, offers, assessments and a recruiter's own messages alert, and so does any other mail Tsenta marks
needsReply, except rejections, receipts, job alerts and sign-in codes.

A push names only the kind of mail, the company (Tsenta's matched application, else the sender's domain) and the role
when matched. The subject, snippet, addresses and the sender's name never reach a push, a log line or the status page:
they carry the user's name and contact details and other people's.

The scheduler calls tick every loop; it polls at most every 15 minutes and never raises. A message is recorded as
alerted only once its push went through, so a failed push (the ntfy quota) is tried again on a later poll.
"""
import json
import logging
import math
from datetime import timedelta

from watcher import db, rejections, tsenta_auth
from watcher.tsenta import TsentaError

log = logging.getLogger("watcher.inbox_alerts")

KINDS = {"INTERVIEW": "Interview", "OFFER": "Offer", "ASSESSMENT": "Assessment", "RECRUITER_MESSAGE": "Recruiter message"}
NEVER = {"REJECTION", "ACKNOWLEDGMENT", "JOB_ALERT", "VERIFICATION"}
EVERY = timedelta(minutes=15)
OVERLAP = timedelta(hours=3)  # mail can land in the inbox a while after it was received
FIRST_WINDOW = timedelta(days=3)
MAX_PAGES, PAGE = 5, 20
MAX_PUSHES = 5  # per poll; the rest wait for the next one
POLL_KEY, MARK_KEY, STATUS_KEY = "inbox_poll_at", "inbox_watermark", "inbox_status"

SCHEMA = "CREATE TABLE IF NOT EXISTS inbox_alerts (id TEXT PRIMARY KEY, received_at TEXT, category TEXT, alerted_at TEXT)"


def worth(m):
    """(title label, priority) for mail that needs the user, else None."""
    if m.get("direction", "INBOUND") != "INBOUND":
        return None
    cat = m.get("category") or ""
    if cat in KINDS:
        return KINDS[cat], "high"
    if m.get("needsReply") and cat not in NEVER:
        return "Needs a reply", "default"
    return None


def describe(m, label):
    app = m.get("application") or {}
    company = app.get("companyName")
    if not company:
        sender = m.get("from") or ""
        company = sender.rsplit("@", 1)[1].strip(" >").lower() if "@" in sender else "unknown sender"
    role = (app.get("trackedApplication") or {}).get("positionTitle") or "Email in the Tsenta inbox"
    return f"{label}: {company}", role + (" · needs a reply" if m.get("needsReply") else "")


def fetch(client, args):
    try:
        res = client.call("list-inbox-messages", args)
    except TsentaError as e:
        if e.status != 404:
            raise
        res = client.call_mcp("list-inbox-messages", args)
    if isinstance(res, dict) and "messages" not in res and isinstance(res.get("result"), dict):
        res = res["result"]
    if not isinstance(res, dict) or not isinstance(res.get("messages"), list):
        raise ValueError("list-inbox-messages: no messages list")
    return res


def _read(client, since, now):
    """Messages received since `since`, newest first, reading pages until one reaches older mail."""
    days = max(1, min(365, math.ceil((now - since).total_seconds() / 86400)))
    out = []
    for page in range(1, MAX_PAGES + 1):
        res = fetch(client, {"limit": PAGE, "page": page, "sinceDays": days})
        rows = res["messages"]
        out += [m for m in rows if m.get("receivedAt") and db.parse(m["receivedAt"]) >= since]
        total = (res.get("pagination") or {}).get("totalPages") or 0
        if not rows or page >= total or db.parse(rows[-1].get("receivedAt") or db.iso(now)) < since:
            break
    return out


def tick(conn, now, client_factory, push, env):
    """One poll, when due. push(title, body, priority) returns True once the alert went out."""
    try:
        if env.get("INBOX_ALERTS") == "0" or tsenta_auth.paused(conn, now) == "signin":
            return
        last = db.kv_get(conn, POLL_KEY)
        if last and now - db.parse(last) < EVERY:
            return
        client = client_factory()
        if client is None:
            return
        db.kv_set(conn, POLL_KEY, db.iso(now))
        conn.execute(SCHEMA)
        mark = db.kv_get(conn, MARK_KEY)
        since = db.parse(mark) - OVERLAP if mark else now - FIRST_WINDOW
        try:
            rows = _read(client, since, now)
        except TsentaError as e:
            return _record(conn, now, False, f"Tsenta HTTP {e.status}", 0, 0)
        except (ValueError, KeyError, TypeError, OSError) as e:
            return _record(conn, now, False, f"{type(e).__name__}: {e}"[:120], 0, 0)
        for m in rows:
            rejections.record(conn, m, now)
        try:
            rejections.backfill(conn, client, fetch, now)
        except Exception as e:  # tried again on the next poll
            log.warning("rejections backfill failed (%s)", type(e).__name__)
        conn.commit()
        seen = {r[0] for r in conn.execute("SELECT id FROM inbox_alerts")}
        sent, held = 0, []
        for m in sorted(rows, key=lambda m: db.parse(m["receivedAt"])):  # oldest first, so the newest shows on top
            w = worth(m)
            if not w or m.get("id") in seen:
                continue
            title, body = describe(m, w[0])
            if sent < MAX_PUSHES and push(title, body, w[1]):
                conn.execute("INSERT OR IGNORE INTO inbox_alerts (id, received_at, category, alerted_at) VALUES (?, ?, ?, ?)",
                             (m["id"], m["receivedAt"], m.get("category"), db.iso(now)))
                seen.add(m["id"])
                sent += 1
                log.info("inbox alert sent: %s", title)
            else:
                held.append(m["receivedAt"])
        if held:  # the next poll reads back to the oldest alert that didn't go out
            nxt = min(db.parse(t) for t in held) + OVERLAP
        else:
            nxt = max([db.parse(m["receivedAt"]) for m in rows] + ([db.parse(mark)] if mark else []), default=None)
        if nxt:
            db.kv_set(conn, MARK_KEY, db.iso(nxt))
        _record(conn, now, True, None, len(rows), sent)
    except Exception:
        log.exception("inbox alerts: poll failed")


def _record(conn, now, ok, error, seen, alerts):
    db.kv_set(conn, STATUS_KEY, json.dumps({"at": db.iso(now), "ok": ok, "error": error, "seen": seen, "alerts": alerts}))
    conn.commit()
    if not ok:
        log.warning("inbox alerts: poll failed (%s)", error)


def status(conn, now):
    """The last poll (time, ok, error, mail seen, alerts sent) and alerts sent in the last 24 hours. No mail content."""
    conn.execute(SCHEMA)
    st = json.loads(db.kv_get(conn, STATUS_KEY) or "{}")
    st["alerts_24h"] = conn.execute("SELECT COUNT(*) FROM inbox_alerts WHERE alerted_at >= ?",
                                    (db.iso(now - timedelta(hours=24)),)).fetchone()[0]
    return st
