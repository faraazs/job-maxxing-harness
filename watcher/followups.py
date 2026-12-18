"""Phone pushes for job mail the hourly follow-up routine handled in Gmail: "Draft ready" when it left a reply draft,
"Action needed" when the user has to do something a reply can't (an assessment, a scheduling link, an offer).

The routine reads strangers' email, so it sends structured fields only: a Gmail thread and message id, a kind from
KINDS, a short company name and, for the application mailbox (watcher/appmail.py), mailbox "app". The watcher writes every word of the push itself. Each (thread, message) pushes once;
a push that didn't go out is retried on the routine's next call for a day. The table doubles as the routine's memory:
GET /v1/followups lists what it already handled, so an hourly run skips mail it has seen.
"""
import re
from datetime import datetime, timedelta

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
}
NO_PUSH = {"skip", "vendor"}  # vendors are recorded so the routine skips them next hour, but they never email the user
SENDABLE = {"interview", "question"}  # kinds the routine may send instead of drafting
SENT_BODY = {"interview": "Interview reply sent", "question": "Reply sent to a recruiter"}
BOOKED_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")
DRAFTS = {k for k, v in KINDS.items() if v and v[0] == "Draft ready"}
ACTIONS = {k for k, v in KINDS.items() if v and v[0] == "Action needed"}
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
    for col, typ in (("mailbox", "TEXT"), ("sent", "INTEGER"), ("booked", "TEXT")):
        if col not in cols:
            conn.execute(f"ALTER TABLE followups ADD COLUMN {col} {typ}")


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
                                                                                         "mailbox", "sent", "booked"}:
            return None, f"{where} must have thread, message, kind and optionally company, mailbox, sent and booked"
        if it.get("mailbox", "main") not in ("main", "app"):
            return None, f"{where}.mailbox must be main or app"
        for f in ("thread", "message"):
            if not isinstance(it[f], str) or not ID_RE.match(it[f]):
                return None, f"{where}.{f} is not a Gmail id"
        if it["kind"] not in KINDS:
            return None, f"{where}.kind must be one of {', '.join(KINDS)}"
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
        out.append({"thread": it["thread"], "message": it["message"], "kind": it["kind"], "company": company,
                    "mailbox": it.get("mailbox", "main"), "sent": sent, "booked": booked})
    return out, None


def record(conn, now, items, push):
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
    db.kv_set(conn, RUN_KEY, at)
    due = conn.execute("SELECT thread, message, kind, company, mailbox, sent, booked FROM followups WHERE pushed_at IS NULL "
                       f"AND kind NOT IN ({','.join('?' * len(NO_PUSH))}) AND seen_at >= ? ORDER BY seen_at, thread, message",
                       (*sorted(NO_PUSH), db.iso(now - RETRY_FOR))).fetchall()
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
        if push(f"{word}: {r['company']}", body, priority):
            conn.execute("UPDATE followups SET pushed_at = ? WHERE thread = ? AND message = ?", (at, r["thread"], r["message"]))
            sent += 1
    conn.commit()
    return {"recorded": new, "pushed": sent, "pending": len(due) - sent}


def handled(conn, now):
    """Thread id to the message ids the routine already handled in the last week. Ids only, no mail content."""
    conn.execute(SCHEMA)
    out = {}
    for r in conn.execute("SELECT thread, message FROM followups WHERE seen_at >= ? ORDER BY thread, message",
                          (db.iso(now - HANDLED_FOR),)):
        out.setdefault(r["thread"], []).append(r["message"])
    return {"handled": out}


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
            "pushed_24h": conn.execute("SELECT COUNT(*) FROM followups WHERE pushed_at >= ?", (since,)).fetchone()[0],
            "pending": sum(r["kind"] not in NO_PUSH and r["pushed_at"] is None for r in rows)}
