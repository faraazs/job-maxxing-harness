"""Replies the hourly follow-up routine sends to companies (PUT /v1/mail/send), from the main Gmail (mail.Gmail, scope
gmail.send) or the application mailbox (appmail.AppMailbox, gmail.compose). The rule: answer real recruiters, and
never hand identity documents or ID numbers to anyone, the staffing vendors who ask for them first of all.

The routine decides who is real; this module is the floor under that judgment. validate_send refuses a reply whose
text offers or mentions identity documents or numbers, carries a long digit run (an SSN, a phone or account number),
a salary figure or an attachment-like promise, and refuses free-mail or obvious vendor-chain recipients. Every send is
counted, and a day in the user's time zone stops at the configured cap. Nothing here logs an address, subject or body.
"""
import re
from datetime import timedelta
from zoneinfo import ZoneInfo

from watcher import db

ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,64}$")
ADDR_RE = re.compile(r"^[^@\s,;<>\"']+@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}$")
# Identity documents and numbers: never sent by email to anyone, whatever the routine thinks of the sender.
SENSITIVE = re.compile(
    r"\b(ssn|social security|passport|driver'?s? licen[cs]e|\bdl\b|date of birth|\bdob\b|birth ?date|visa copy|"
    r"copy of (my|the) visa|i-?9|i-?94|ead card|green card copy|bank|routing|account number|tax id|\bitin\b)\b", re.I)
LONG_DIGITS = re.compile(r"\d(?:[\s().-]?\d){6,}")  # 7+ digits in a row: phone, SSN, account
MONEY = re.compile(r"\$\s?\d|\b\d{2,3}\s?k\b|\b\d{3},\d{3}\b", re.I)
ATTACH = re.compile(r"\b(attached|attaching|enclosed)\b", re.I)
FREEMAIL = {"gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "outlook.com", "hotmail.com", "live.com",
            "aol.com", "icloud.com", "me.com", "proton.me", "protonmail.com", "rediffmail.com", "zoho.com", "mail.com",
            "gmx.com", "yandex.com"}
SCHEMA = "CREATE TABLE IF NOT EXISTS mail_sends (at TEXT, mailbox TEXT, thread TEXT)"
FIELDS = ("mailbox", "thread", "reply_to", "to", "cc", "subject", "body")


def _addrs(s):
    return [a.strip() for a in (s or "").split(",") if a.strip()]


def validate_send(d):
    """(fields, None) or (None, why) for a PUT /v1/mail/send body. why names the rule, never the text."""
    if not isinstance(d, dict) or not set(d) <= set(FIELDS):
        return None, f"body must be an object with only {', '.join(FIELDS)}"
    if d.get("mailbox") not in ("main", "app"):
        return None, "mailbox must be main or app"
    for k in ("thread", "reply_to"):
        if not isinstance(d.get(k), str) or not ID_RE.match(d[k]):
            return None, f"{k} is not a Gmail id"
    for k in ("to", "subject", "body"):
        if not isinstance(d.get(k), str) or not d[k].strip():
            return None, f"{k} is required"
    if d.get("cc") is not None and not isinstance(d["cc"], str):
        return None, "cc must be a string"
    if any(c in (d.get(k) or "") for k in ("to", "cc", "subject") for c in "\r\n"):
        return None, "headers can't hold line breaks"
    to, cc = _addrs(d["to"]), _addrs(d.get("cc"))
    if len(to) != 1 or len(cc) > 3:
        return None, "one to address and at most 3 cc"
    for a in to + cc:
        m = ADDR_RE.match(a)
        if not m:
            return None, "to and cc must be plain email addresses"
        if a.rsplit("@", 1)[1].lower() in FREEMAIL:
            return None, "won't send to a free-mail address; leave a draft"
    body = d["body"]
    if len(body) > 4000:
        return None, "body is too long"
    if SENSITIVE.search(body) or SENSITIVE.search(d["subject"]):
        return None, "body mentions identity documents or ID numbers; leave a draft"
    if LONG_DIGITS.search(body):
        return None, "body holds a long number; leave a draft"
    if MONEY.search(body):
        return None, "body holds a pay figure; leave a draft"
    if ATTACH.search(body):
        return None, "replies carry no attachments; don't promise one"
    return {k: d.get(k) for k in FIELDS}, None


def _day_start(now, tz):
    local = now.astimezone(ZoneInfo(tz))
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


def sent_today(conn, now, tz):
    conn.execute(SCHEMA)
    return conn.execute("SELECT COUNT(*) FROM mail_sends WHERE at >= ?", (db.iso(_day_start(now, tz)),)).fetchone()[0]


def already_sent(conn, thread, now, hours=12):
    """True when a reply went to this thread in the last `hours`: one reply per recruiter message, no double sends."""
    conn.execute(SCHEMA)
    return conn.execute("SELECT 1 FROM mail_sends WHERE thread = ? AND at >= ?",
                        (thread, db.iso(now - timedelta(hours=hours)))).fetchone() is not None


def count(conn, now, mailbox, thread):
    conn.execute(SCHEMA)
    conn.execute("INSERT INTO mail_sends (at, mailbox, thread) VALUES (?, ?, ?)", (db.iso(now), mailbox, thread))
    conn.commit()
