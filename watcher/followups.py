"""Phone pushes for job mail the hourly follow-up routine handled in Gmail: "Draft ready" when it left a reply draft,
"Action needed" when the user has to do something a reply can't (an assessment, a scheduling link, an offer).

The routine reads strangers' email, so it sends structured fields only: a Gmail thread and message id, a kind from
KINDS, a short company name and, for the application mailbox (watcher/appmail.py), mailbox "app". The watcher writes every word of the push itself. Each (thread, message) pushes once;
a push that didn't go out is retried on the routine's next call for a day. The table doubles as the routine's memory:
GET /v1/followups lists what it already handled, so an hourly run skips mail it has seen.

A step only the user can take (ACTIONS) stays open until it's done: the email carries its deadline and a link that
marks it done, reminders follow (48, 24 and 6 hours before a deadline; 2 and 5 days after an undated one), and a later
message in the same thread takes the old row's place. The routine closes one when mail shows it was completed. Extra
steps a posting asked for (an email to the founder, a second form) join the same list once the application is sent.
"""
import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from watcher import db

KINDS = {  # kind: (title word, body, priority); None means recorded and never pushed
    "interview": ("Draft ready", "Interview scheduling reply drafted in Gmail", "high"),
    "question": ("Draft ready", "Reply to a recruiter drafted in Gmail", "high"),
    "needs_input": ("Draft ready", "Reply drafted in Gmail; add the answer only you have before sending", "high"),
    "assessment": ("Action needed", "An assessment or take-home to complete", "high"),
    "scheduling_link": ("Action needed", "Book an interview time with their scheduling link", "high"),
    "task": ("Action needed", "A form or other step to complete", "high"),
    "offer": ("Action needed", "Offer email", "high"),
    "vendor": ("Vendor recruiter", "A third-party staffing recruiter; nothing sent", "default"),
    "skip": None,
    "posting_step": ("Extra step", "The posting asked for something more", "high"),  # written by the watcher only
}
STEPS = {  # what a posting asked applicants to do that an application can't carry; the tailor names the kind only
    "email_person": "The posting invites an email to a named person. It should be in your own words.",
    "extra_form": "The posting asks applicants to fill in a second form.",
    "work_sample": "The posting asks for a work sample or a link.",
    "video": "The posting asks for a short video.",
    "availability": "The posting asks for your availability or start date, and the application may not say it.",
    "other": "The posting asks for something only you can answer.",
}
LOCAL = {"posting_step"}  # never accepted from the routine
TZ = ZoneInfo("America/Chicago")  # the person's time zone; main.run sets it from watcher.yaml's tz
DUE_AT = (48, 24, 6)  # hours left at each reminder before a deadline
UNDATED_AT = (2, 5)  # days after the first alert, when no deadline is known
REMIND_EVERY = timedelta(minutes=10)
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{20,64}$")
NO_PUSH = {"skip", "vendor"}  # vendors are recorded so the routine skips them next hour, but they never email the user
SENDABLE = {"interview", "question"}  # kinds the routine may send instead of drafting
SENT_BODY = {"interview": "Interview reply sent", "question": "Reply sent to a recruiter"}
BOOKED_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")
DRAFTS = {k for k, v in KINDS.items() if v and v[0] == "Draft ready"}
ACTIONS = {k for k, v in KINDS.items() if v and v[0] == "Action needed"} | LOCAL
ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,64}$")
COMPANY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 &.,'()+-]{0,59}$")
MAX_DIGITS = 4  # enough for "23andMe" or "1Password", too few for a phone number
MAX_ITEMS, MAX_PUSHES = 50, 5
RETRY_FOR, HANDLED_FOR = timedelta(hours=24), timedelta(days=7)
RUN_KEY = "followups_run_at"

SCHEMA = ("CREATE TABLE IF NOT EXISTS followups (thread TEXT, message TEXT, kind TEXT, company TEXT, seen_at TEXT, "
          "pushed_at TEXT, PRIMARY KEY (thread, message))")


def _ensure(conn):
    conn.execute(SCHEMA)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(followups)")}
    for col, typ in (("mailbox", "TEXT"), ("sent", "INTEGER"), ("booked", "TEXT"), ("due", "TEXT"), ("done_at", "TEXT"),
                     ("closed", "TEXT"), ("reminders", "INTEGER"), ("token", "TEXT"), ("note", "TEXT")):
        if col not in cols:
            conn.execute(f"ALTER TABLE followups ADD COLUMN {col} {typ}")


def _utc(local):
    return datetime.fromisoformat(local).replace(tzinfo=TZ).astimezone(timezone.utc)


def _when(booked):
    d = datetime.fromisoformat(booked)
    return f"{d:%a %b} {d.day}, {d:%I:%M %p}".replace(" 0", " ")


def _company_ok(s):
    return isinstance(s, str) and bool(COMPANY_RE.match(s)) and sum(ch.isdigit() for ch in s) <= MAX_DIGITS


def validate(payload):
    """(items, None) for a well-formed report, else (None, reason). The reason names a field, never its value."""
    if not isinstance(payload, dict) or set(payload) != {"items"}:
        return None, "body must be an object with only an items list"
    rows = payload["items"]
    if not isinstance(rows, list) or len(rows) > MAX_ITEMS:
        return None, f"items must be a list of at most {MAX_ITEMS}"
    out = []
    for n, it in enumerate(rows):
        where = f"items[{n}]"
        if not isinstance(it, dict) or not {"thread", "message", "kind"} <= set(it) <= {"thread", "message", "kind", "company",
                                                                                         "mailbox", "sent", "booked", "due", "closes"}:
            return None, f"{where} must have thread, message, kind and optionally company, mailbox, sent, booked, due and closes"
        if it.get("mailbox", "main") not in ("main", "app"):
            return None, f"{where}.mailbox must be main or app"
        for f in ("thread", "message"):
            if not isinstance(it[f], str) or not ID_RE.match(it[f]):
                return None, f"{where}.{f} is not a Gmail id"
        if it["kind"] not in KINDS or it["kind"] in LOCAL:
            return None, f"{where}.kind must be one of {', '.join(k for k in KINDS if k not in LOCAL)}"
        company = it.get("company")
        if company is None and it["kind"] != "skip":
            return None, f"{where}.company is required unless kind is skip"
        if company is not None and not _company_ok(company):
            return None, f"{where}.company must be a plain company name of up to 60 characters"
        sent = it.get("sent", False)
        if not isinstance(sent, bool) or (sent and it["kind"] not in SENDABLE):
            return None, f"{where}.sent must be true or false, and true only for {' or '.join(sorted(SENDABLE))}"
        booked = it.get("booked")
        if booked is not None:
            if not isinstance(booked, str) or not BOOKED_RE.match(booked) or it["kind"] != "interview":
                return None, f"{where}.booked must be a local time like 2026-12-22T10:00, only for an interview"
            try:
                datetime.fromisoformat(booked)
            except ValueError:
                return None, f"{where}.booked is not a real date and time"
        due = it.get("due")
        if due is not None:
            if not isinstance(due, str) or not BOOKED_RE.match(due) or it["kind"] not in ACTIONS:
                return None, f"{where}.due must be a local time like 2026-12-22T17:00, only for {', '.join(sorted(ACTIONS - LOCAL))}"
            try:
                datetime.fromisoformat(due)
            except ValueError:
                return None, f"{where}.due is not a real date and time"
        closes = it.get("closes")
        if closes is not None and (not isinstance(closes, str) or not ID_RE.match(closes)):
            return None, f"{where}.closes is not a Gmail id"
        out.append({"thread": it["thread"], "message": it["message"], "kind": it["kind"], "company": company,
                    "mailbox": it.get("mailbox", "main"), "sent": sent, "booked": booked, "due": due, "closes": closes})
    return out, None


def _due_text(due):
    return f"due {_when(db.parse(due).astimezone(TZ).replace(tzinfo=None).isoformat())}"


def _body(r, body, public_url):
    """An action email's text: what to do, the deadline when one is known, and the link that marks it done."""
    parts = [r["note"] or body]
    if r["due"]:
        parts[0] += f" ({_due_text(r['due'])})"
    if public_url and r["token"]:
        parts.append(f"Done, or not doing it? Stop the reminders: {public_url.rstrip('/')}/done/{r['token']}")
    return "\n\n".join(parts)


def _stage(r, now):
    """How many reminders this request should have had by now."""
    if r["due"]:
        left = (db.parse(r["due"]) - now).total_seconds() / 3600
        return sum(left <= h for h in DUE_AT)
    if not r["pushed_at"]:
        return 0
    return sum(now - db.parse(r["pushed_at"]) >= timedelta(days=d) for d in UNDATED_AT)


def _open_action(conn, thread, message, now, due):
    """Start tracking a new action row; an older open one in its thread hands over its deadline and closes."""
    old = conn.execute("SELECT rowid, due FROM followups WHERE thread = ? AND message != ? AND done_at IS NULL "
                       f"AND kind IN ({','.join('?' * len(ACTIONS))})", (thread, message, *sorted(ACTIONS))).fetchall()
    due = db.iso(_utc(due)) if due else max((o["due"] for o in old if o["due"]), default=None)
    conn.execute("UPDATE followups SET token = ?, due = ?, reminders = 0 WHERE thread = ? AND message = ?",
                 (secrets.token_urlsafe(24), due, thread, message))
    conn.executemany("UPDATE followups SET done_at = ?, closed = 'replaced' WHERE rowid = ?",
                     [(db.iso(now), o["rowid"]) for o in old])


def add_steps(conn, now, key, company, title, url, asks):
    """Track the extra steps a sent application's posting asked for: one entry a job, emailed on the next tick."""
    asks = [a for a in dict.fromkeys(asks or []) if a in STEPS]
    if not asks:
        return False
    _ensure(conn)
    note = f"{title}\n" + "\n".join(f"- {STEPS[a]}" for a in asks) + (f"\n{url}" if url else "")
    cur = conn.execute("INSERT OR IGNORE INTO followups (thread, message, kind, company, seen_at, mailbox, sent, reminders, "
                       "token, note) VALUES (?, 'posting', 'posting_step', ?, ?, 'main', 0, 0, ?, ?)",
                       ("post-" + hashlib.sha1(key.encode()).hexdigest()[:20], company, db.iso(now),
                        secrets.token_urlsafe(24), note))
    conn.commit()
    return bool(cur.rowcount)


def mark_done(conn, now, token):
    """Close the request behind an emailed link. True when the token is known, closed already or not."""
    _ensure(conn)
    if not TOKEN_RE.match(token or "") or not conn.execute("SELECT 1 FROM followups WHERE token = ?", (token,)).fetchone():
        return False
    conn.execute("UPDATE followups SET done_at = ?, closed = 'user' WHERE token = ? AND done_at IS NULL", (db.iso(now), token))
    conn.commit()
    return True


def remind_tick(conn, now, push, public_url=None):
    """The scheduler's step, at most every 10 minutes: the first email about each posting step, then reminders.
    A passed deadline closes a request. Returns emails sent."""
    last = db.kv_get(conn, "requests_tick_at")
    if last and now - db.parse(last) < REMIND_EVERY:
        return 0
    db.kv_set(conn, "requests_tick_at", db.iso(now))
    _ensure(conn)
    conn.execute("UPDATE followups SET done_at = ?, closed = 'expired' WHERE done_at IS NULL AND token IS NOT NULL "
                 "AND due IS NOT NULL AND due < ? AND pushed_at IS NOT NULL", (db.iso(now), db.iso(now)))
    conn.commit()
    sent = _push_due(conn, now, push, public_url, LOCAL)[0]
    for r in conn.execute("SELECT rowid, * FROM followups WHERE done_at IS NULL AND token IS NOT NULL "
                          "AND pushed_at IS NOT NULL ORDER BY due IS NULL, due, seen_at").fetchall():
        stage = _stage(r, now)
        if stage <= (r["reminders"] or 0) or sent >= MAX_PUSHES:
            continue
        if push(f"Still open: {r['company']}", _body(r, KINDS[r["kind"]][1], public_url), "high"):
            conn.execute("UPDATE followups SET reminders = ? WHERE rowid = ?", (stage, r["rowid"]))
            conn.commit()
            sent += 1
    return sent


def record(conn, now, items, push, public_url=None):
    """Record what the routine handled, then push what's due. push(title, body, priority) returns True once sent."""
    _ensure(conn)
    at = db.iso(now)
    new = 0
    for it in items:
        cur = conn.execute("INSERT OR IGNORE INTO followups (thread, message, kind, company, seen_at, mailbox, sent, booked) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (it["thread"], it["message"], it["kind"], it.get("company"),
                                                              at, it.get("mailbox", "main"), int(bool(it.get("sent"))),
                                                              it.get("booked")))
        new += cur.rowcount
        if cur.rowcount and it["kind"] in ACTIONS:
            _open_action(conn, it["thread"], it["message"], now, it.get("due"))
        if it.get("closes"):
            conn.execute("UPDATE followups SET done_at = ?, closed = 'mail' WHERE thread = ? AND message != ? AND "
                         "done_at IS NULL AND token IS NOT NULL", (at, it["closes"], it["message"]))
    db.kv_set(conn, RUN_KEY, at)
    conn.commit()
    sent, pending = _push_due(conn, now, push, public_url, set(KINDS) - LOCAL)
    return {"recorded": new, "pushed": sent, "pending": pending}


def _push_due(conn, now, push, public_url, kinds):
    """Send the first alert for each row of these kinds that hasn't had one: a day of tries for a draft or a reply, no
    limit for a tracked request. The scheduler and the API take different kinds, so no alert goes out twice.
    Returns (sent, still waiting)."""
    kinds = sorted(kinds - NO_PUSH)
    at = db.iso(now)
    due = conn.execute(f"SELECT * FROM followups WHERE pushed_at IS NULL AND done_at IS NULL AND kind IN "
                       f"({','.join('?' * len(kinds))}) AND (seen_at >= ? OR token IS NOT NULL) ORDER BY seen_at, thread, message",
                       (*kinds, db.iso(now - RETRY_FOR))).fetchall()
    sent = 0
    for r in due:
        if sent >= MAX_PUSHES:
            break
        word, body, priority = KINDS[r["kind"]]
        if r["sent"]:
            word, body = "Replied", SENT_BODY[r["kind"]] + (f"; on your calendar {_when(r['booked'])}" if r["booked"] else "")
        elif r["booked"]:
            body += f"; on your calendar {_when(r['booked'])}"
        if r["mailbox"] == "app":
            body = body.replace("in Gmail", "in the application Gmail") if "in Gmail" in body else body + " (application Gmail)"
        if r["token"]:
            body = _body(r, body, public_url)
        if push(f"{word}: {r['company']}", body, priority):
            conn.execute("UPDATE followups SET pushed_at = ?, reminders = ? WHERE thread = ? AND message = ?",
                         (at, _stage(r, now), r["thread"], r["message"]))
            conn.commit()  # an email that went out is never sent again, whatever fails next
            sent += 1
    return sent, len(due) - sent


def handled(conn, now):
    """Thread id to the message ids the routine already handled in the last week, and the requests still open (so a
    run can close one that mail shows is finished). Ids, kinds and company names only, no mail content."""
    _ensure(conn)
    out = {}
    for r in conn.execute("SELECT thread, message FROM followups WHERE seen_at >= ? ORDER BY thread, message",
                          (db.iso(now - HANDLED_FOR),)):
        out.setdefault(r["thread"], []).append(r["message"])
    return {"handled": out, "open": [dict(r) for r in conn.execute(
        "SELECT thread, kind, company, due FROM followups WHERE done_at IS NULL AND token IS NOT NULL "
        "AND kind != 'posting_step' ORDER BY seen_at")]}


def status(conn, now):
    conn.execute(SCHEMA)
    since = db.iso(now - timedelta(hours=24))
    _ensure(conn)
    rows = conn.execute("SELECT kind, pushed_at, sent FROM followups WHERE seen_at >= ?", (since,)).fetchall()
    return {"last_run_at": db.kv_get(conn, RUN_KEY),
            "handled_24h": len(rows),
            "drafts_24h": sum(r["kind"] in DRAFTS and not r["sent"] for r in rows),
            "replies_sent_24h": sum(bool(r["sent"]) for r in rows),
            "actions_24h": sum(r["kind"] in ACTIONS for r in rows),
            "requests_open": conn.execute("SELECT COUNT(*) FROM followups WHERE done_at IS NULL AND token IS NOT NULL").fetchone()[0],
            "requests_expired_7d": conn.execute("SELECT COUNT(*) FROM followups WHERE closed = 'expired' AND done_at >= ?",
                                                (db.iso(now - timedelta(days=7)),)).fetchone()[0],
            "pushed_24h": conn.execute("SELECT COUNT(*) FROM followups WHERE pushed_at >= ?", (since,)).fetchone()[0],
            "pending": sum(r["kind"] not in NO_PUSH and r["pushed_at"] is None for r in rows)}
