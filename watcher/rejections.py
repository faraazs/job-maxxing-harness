"""Rejection log: every rejection Tsenta files in its inbox (which syncs the Gmail Tsenta applies with), recorded with the
company, role, résumé lane, company size and ATS, so the digest can show which kinds of applications get turned down.

A row holds only the company, the role title, ids and dates. The subject, snippet, addresses and a person's name never
reach the table, a log line or an email: a sender name is used for the company only when it reads like a team
("Openly Hiring Team") or is an ATS mailer's employer name, and otherwise the company comes from Tsenta's matched application or the sender's domain.

inbox_alerts.tick hands every message it reads to record(); backfill() reads the last 90 days of rejections once.
"""
import logging
import re
from collections import Counter
from datetime import timedelta
from zoneinfo import ZoneInfo

from watcher import db
from watcher.lanes import lane_of
from watcher.text import norm

log = logging.getLogger("watcher.rejections")

SCHEMA = ("CREATE TABLE IF NOT EXISTS rejections (id TEXT PRIMARY KEY, received_at TEXT, company TEXT, company_key TEXT, "
          "title TEXT, app_id TEXT, key TEXT, lane TEXT, ats TEXT, size TEXT, submitted_at TEXT, recorded_at TEXT)")
TEAM = re.compile(r"^(.+?)\s+(?:hiring|recruiting|talent|careers|people|recruitment)(?:\s+team)?$|^team\s+(.+)$"
                  r"|^(?:talent|careers)\s+(?:at\s+)?(.+)$", re.I)
ATS_DOMAINS = {"ashbyhq.com": "ashby", "lever.co": "lever", "greenhouse.io": "greenhouse", "myworkday.com": "workday",
               "workablemail.com": "workable", "workable.com": "workable", "smartrecruiters.com": "smartrecruiters",
               "icims.com": "icims", "bamboohr.com": "bamboohr", "jobvite.com": "jobvite", "rippling.com": "rippling"}
RELAY_DOMAINS = {"myprivatemail.io", "gmail.com", "tsenta.com"}  # never a company
LANE_NAMES = {"A": "Prof services / impl", "B": "Solutions", "C": "GTM / RevOps", "D": "AI builder", "E": "Analytics",
              "F": "Product / PM"}
BACKFILL_DAYS, BACKFILL_PAGES = 90, 50


def _ats_of_sender(sender):
    dom = sender.rsplit("@", 1)[1].strip(" >").lower() if "@" in sender else ""
    for d, ats in ATS_DOMAINS.items():
        if dom == d or dom.endswith("." + d):
            return ats, dom
    return None, dom


def company_of(m):
    """The company named by Tsenta's matched application, else a team-style sender name, else the sender's domain."""
    app = m.get("application") or {}
    if app.get("companyName"):
        return app["companyName"]
    t = TEAM.match((m.get("fromName") or "").strip())
    if t:
        return next(g for g in t.groups() if g).strip(" ,.-")
    ats, dom = _ats_of_sender(m.get("from") or "")
    name = (m.get("fromName") or "").strip()
    if ats and name and "," not in name and not re.search(r"no-?reply|notification", name, re.I):
        return name  # an ATS mailer writes as the employer ("vivenu GmbH"); a recruiter's "Last, First" is left out
    if dom and not ats and dom not in RELAY_DOMAINS:
        return dom.split(".")[-2] if dom.count(".") >= 1 else dom
    return "unknown"


def _match(conn, app_id, ckey):
    """Our posting for this rejection: the submission Tsenta's application id names, else our latest live send to the
    same company. None when we never sent there (an application made outside the watcher)."""
    row = None
    if app_id:
        row = conn.execute("SELECT s.key, s.submitted_at FROM submissions s WHERE s.app_id = ?", (app_id,)).fetchone()
    if row is None and ckey:
        row = conn.execute("SELECT s.key, s.submitted_at FROM submissions s JOIN postings p ON p.key = s.key "
                           "WHERE p.company_key = ? AND s.mode = 'live' AND s.state IN ('submitted', 'already') "
                           "ORDER BY s.submitted_at DESC LIMIT 1", (ckey,)).fetchone()
    return (row["key"], row["submitted_at"]) if row else (None, None)


def record(conn, m, now):
    """Record one Tsenta inbox message if it is a rejection not yet logged. Returns True when a row was added."""
    if m.get("category") != "REJECTION" or m.get("direction", "INBOUND") != "INBOUND" or not m.get("id"):
        return False
    conn.execute(SCHEMA)
    if conn.execute("SELECT 1 FROM rejections WHERE id = ?", (m["id"],)).fetchone():
        return False
    app = m.get("application") or {}
    company = company_of(m)
    ckey = norm(company) if company != "unknown" else None
    title = (app.get("trackedApplication") or {}).get("positionTitle")
    app_id = m.get("applicationId") or app.get("id")
    key, submitted = _match(conn, app_id, ckey)
    lane = ats = size = None
    if key:
        p = conn.execute("SELECT p.ats, p.board, p.title, d.lane FROM postings p LEFT JOIN decisions d ON d.key = p.key "
                         "WHERE p.key = ?", (key,)).fetchone()
        if p:
            ats, title = p["ats"], title or p["title"]
            lane = p["lane"] or lane_of(p["title"])
            size = "small" if db.board_is_small(conn, p["ats"], p["board"]) else "larger"
    if not lane and title:
        lane = lane_of(title)
    ats = ats or _ats_of_sender(m.get("from") or "")[0]
    conn.execute("INSERT OR IGNORE INTO rejections (id, received_at, company, company_key, title, app_id, key, lane, ats, "
                 "size, submitted_at, recorded_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                 (m["id"], m.get("receivedAt"), company, ckey, title, app_id, key, lane, ats, size, submitted, db.iso(now)))
    log.info("rejection logged: %s (lane %s, %s, %s)", company, lane or "-", size or "size unknown", ats or "ats unknown")
    return True


def backfill(conn, client, fetch, now):
    """Once: read the last BACKFILL_DAYS of rejections. fetch(client, args) is inbox_alerts.fetch."""
    if conn.execute("SELECT 1 FROM claims WHERE kind = 'rejections_backfill' AND key = 'v2'").fetchone():
        return 0
    n = 0
    for page in range(1, BACKFILL_PAGES + 1):
        res = fetch(client, {"category": "REJECTION", "sinceDays": BACKFILL_DAYS, "limit": 20, "page": page})
        n += sum(record(conn, m, now) for m in res["messages"])
        if page >= ((res.get("pagination") or {}).get("totalPages") or 0):
            break
    db.claim_once(conn, "rejections_backfill", "v2", now)
    conn.commit()
    log.info("rejections backfill: %d logged", n)
    return n


def _rows(conn, start, end):
    conn.execute(SCHEMA)
    return conn.execute("SELECT * FROM rejections WHERE received_at >= ? AND received_at < ? ORDER BY received_at",
                        (db.iso(start), db.iso(end))).fetchall()


def _sent(conn, start, end):
    """Live sends in the window with their lane, ATS and company size, for the rate next to each rejection count."""
    rows = conn.execute("SELECT p.ats, p.board, d.lane FROM submissions s JOIN postings p ON p.key = s.key "
                        "LEFT JOIN decisions d ON d.key = s.key WHERE s.mode = 'live' AND s.state = 'submitted' "
                        "AND s.submitted_at >= ? AND s.submitted_at < ?", (db.iso(start), db.iso(end))).fetchall()
    return [{"lane": r["lane"], "ats": r["ats"],
             "size": "small" if db.board_is_small(conn, r["ats"], r["board"]) else "larger"} for r in rows]


def _days(r):
    if not r["submitted_at"] or not r["received_at"]:
        return None
    return max(0, (db.parse(r["received_at"]) - db.parse(r["submitted_at"])).total_seconds() / 86400)


def _by(rows, sent, field, names=None):
    rej, out = Counter(r[field] or "unknown" for r in rows), Counter(s[field] or "unknown" for s in sent)
    label = lambda k: (f"{k} {names[k]}" if names and k in names else k)
    return ", ".join(f"{label(k)} {v}" + (f" of {out[k]} sent" if out.get(k) else "") for k, v in rej.most_common())


def section(conn, start, end, cfg, weekly=False):
    """The digest's rejection block: the day's rejections, a one-line 7-day count, and on weekly days the full
    7-day breakdown by lane, company size, ATS and days to reply, with the companies. '' when there is nothing."""
    today = _rows(conn, start, end)
    week_start = end - timedelta(days=7)
    week = _rows(conn, week_start, end)
    if not today and not week:
        return ""
    who = lambda r: r["company"] + (f" — {r['title']}" if r["title"] else "")
    lines = [f"Rejections today: {len(today)}"] + [f"- {who(r)}" for r in today[:15]]
    if len(today) > 15:
        lines.append(f"…and {len(today) - 15} more")
    lines.append(f"Last 7 days: {len(week)} rejections" + (f" (by lane: {_by(week, [], 'lane')})" if week else ""))
    if weekly and week:
        sent = _sent(conn, week_start, end)
        days = sorted(d for d in map(_days, week) if d is not None)
        lines += ["", f"Weekly rejection breakdown ({week_start.astimezone(ZoneInfo(cfg.tz)).date()} to "
                      f"{end.astimezone(ZoneInfo(cfg.tz)).date()}; 'of N sent' counts sends in the same 7 days):",
                  "By lane: " + _by(week, sent, "lane", LANE_NAMES),
                  "By company size: " + _by(week, sent, "size"),
                  "By ATS: " + _by(week, sent, "ats")]
        if days:
            lines.append(f"Days from send to rejection: median {days[len(days) // 2]:.1f}, fastest {days[0]:.1f}, "
                         f"slowest {days[-1]:.1f} ({len(days)} matched to our sends)")
        outside = sum(1 for r in week if not r["key"])
        if outside:
            lines.append(f"Not matched to a watcher send: {outside} (sent by hand or before the watcher)")
        twice = [f"{c} {n}" for c, n in Counter(r["company"] for r in week).most_common() if n > 1]
        if twice:
            lines.append("More than one rejection: " + ", ".join(twice))
        lines.append("Companies: " + "; ".join(who(r) for r in week[:40]) + (f"; …and {len(week) - 40} more"
                                                                             if len(week) > 40 else ""))
    return "\n".join(lines)


def status(conn, now):
    """Counts only, for /v1/status."""
    conn.execute(SCHEMA)
    one = lambda q, *a: conn.execute(q, a).fetchone()[0]
    week = _rows(conn, now - timedelta(days=7), now + timedelta(seconds=1))
    return {"total": one("SELECT COUNT(*) FROM rejections"), "last_7d": len(week),
            "last_7d_by_lane": dict(Counter(r["lane"] or "unknown" for r in week).most_common()),
            "last_7d_by_size": dict(Counter(r["size"] or "unknown" for r in week).most_common()),
            "last_7d_by_ats": dict(Counter(r["ats"] or "unknown" for r in week).most_common())}
