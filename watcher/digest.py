"""The daily digest: what the watcher saw, dropped and would tailor, and the rejections Tsenta logged. At most 3,800
bytes for ntfy (its limit is 4,096); an email digest passes a larger limit."""
from collections import Counter
from statistics import median
from zoneinfo import ZoneInfo

from watcher import db, rejections, tailor_queue, tsenta_auth
from watcher.fit import no_verdict, would_apply
from watcher.submitter import span

LIMIT = 3800
EMAIL_LIMIT = 20000
WEEKLY_DAY = 6  # Sunday's digest carries the full weekly rejection breakdown


def build_digest(conn, start, end, cfg, limit=LIMIT):
    rows = db.decisions_between(conn, start, end)
    title = f"Job watcher: {end.astimezone(ZoneInfo(cfg.tz)).date().isoformat()}"
    new = [r for r in rows if not r["backlog"]]
    backlog = [r for r in rows if r["backlog"]]
    drops = Counter(r["reason"] for r in rows if not r["keep"] and r["reason"] not in ("reach_alert",))
    kept_new = [r for r in new if r["keep"]]
    reach_sent = [r for r in new if r["reason"] == "reach_alert"]
    backed_off = conn.execute("SELECT COUNT(*) FROM boards WHERE fail_count >= 3").fetchone()[0]

    head = [f"Seen: {len(rows)} postings ({len(new)} new, {len(backlog)} backlog)",
            "Dropped: " + (", ".join(f"{k} {v}" for k, v in drops.most_common()) or "none")]
    tail = [f"Reach alerts sent: {len(reach_sent)}" + "".join(f"\n- {r['company']} — {r['title']}" for r in reach_sent)]
    if db.claim_once(conn, "reach_open", "1", end):
        open_rows = conn.execute("SELECT p.company, p.title FROM decisions d JOIN postings p ON p.key = d.key "
                                 "WHERE d.reason = 'reach_alert' AND p.backlog = 1 AND p.closed_at IS NULL").fetchall()
        if open_rows:
            tail.append("Reach-list roles already open: " + "; ".join(f"{r['company']} — {r['title']}" for r in open_rows))
    failed = conn.execute("SELECT COUNT(*) FROM tailor_jobs WHERE state = 'failed' AND updated_at >= ? AND updated_at < ?",
                          (db.iso(start), db.iso(end))).fetchone()[0]
    wait = tailor_queue.waiting(conn, end, cfg) if conn.execute("SELECT 1 FROM tailor_jobs LIMIT 1").fetchone() else 0
    gaps = ([f"{failed} failed"] if failed else []) + ([f"{wait} over the daily cap (they wait for tomorrow)"] if wait else [])
    if gaps:
        tail.append("Not tailored: " + "; ".join(gaps))
    subs = conn.execute(
        "SELECT s.state, s.mode, s.status, s.reason, s.submitted_at, j.fit, p.company, p.title, p.published FROM submissions s "
        "JOIN postings p ON p.key = s.key LEFT JOIN tailor_jobs j ON j.key = s.key "
        "WHERE s.decided_at >= ? AND s.decided_at < ? ORDER BY s.rowid", (db.iso(start), db.iso(end))).fetchall()
    who = lambda r: f"{r['company']} — {r['title']}"
    fit = lambda r: f"fit {r['fit'] if r['fit'] is not None else '–'}"
    def speed(r):  # minutes from the posting's own date to our apply; None without both dates
        if r["state"] != "submitted" or not r["published"] or not r["submitted_at"]:
            return None
        return max(0, int((db.parse(r["submitted_at"]) - db.parse(r["published"])).total_seconds() // 60))
    live = [r for r in subs if r["mode"] == "live" and r["state"] in ("submitted", "already")]
    sent = [f"{fit(r)} · {who(r)} · {'already applied' if r['state'] == 'already' else r['status'] or 'sent'}"
            + (f" · {span(speed(r))} after posting" if speed(r) is not None else "") for r in live]
    mins = sorted(m for m in map(speed, live) if m is not None)
    fast = ([f"Speed, posting to send: {span(mins[0])}"] if len(mins) == 1 else
            [f"Speed, posting to send: median {span(median(mins))}, fastest {span(mins[0])}, slowest {span(mins[-1])}"]
            if mins else [])
    dry = [f"{fit(r)} · {who(r)}" for r in subs if r["mode"] == "dry_run" and r["state"] == "dry_run"]
    note = {"unknown": " (check whether it went)", "failed": " (couldn't send)"}
    hand = [who(r) + note.get(r["state"], "") for r in subs
            if r["state"] in ("manual", "unknown") or (r["state"] == "failed" and r["mode"] == "live")]
    skips = Counter(r["reason"] for r in subs if r["state"] == "skipped")
    submit_parts = ([("\n".join([f"Submitted: {len(sent)}"] + fast + sent[:20]))] if sent else []) + \
                   ([("\n".join([f"Would submit (dry run): {len(dry)}"] + dry[:20]))] if dry else [])
    if hand:
        tail.append("Do by hand: " + "; ".join(hand[:10]) + (f"; …and {len(hand) - 10} more" if len(hand) > 10 else ""))
    if skips:
        tail.append("Skipped before submit: " + ", ".join(f"{k} {v}" for k, v in skips.most_common()))
    pause = tsenta_auth.paused(conn, end)
    if pause:
        tail.append("Submitting paused: " + PAUSE_TEXT.get(pause, pause))
    tail.append(f"Boards backed off: {backed_off}")
    weekly = end.astimezone(ZoneInfo(cfg.tz)).weekday() == WEEKLY_DAY
    rej = rejections.section(conn, start, end, cfg, weekly=weekly)
    rej_parts = [rej] if rej else []

    lines = [f"{r['company']} — {r['title']} — {r['loc_key']}" for r in kept_new[:20]]
    tailored = [_tailored_line(r) for r in conn.execute(
        "SELECT p.company, p.title, j.state, j.fit, j.coverage_m, j.coverage_t, j.engine, j.verdict FROM tailor_jobs j "
        "JOIN postings p ON p.key = j.key WHERE j.updated_at >= ? AND j.updated_at < ? "
        "AND j.state IN ('done', 'stopped', 'failed_check') ORDER BY j.fit DESC, j.updated_at",
        (db.iso(start), db.iso(end)))]

    def render(shown, shown_t):
        more = len(kept_new) - shown
        block = [f"Would tailor (top {shown} of {len(kept_new)}):"] + lines[:shown] + ([f"…and {more} more"] if more > 0 else [])
        parts = ["\n".join(head), "\n".join(block)]
        if tailored:
            more_t = len(tailored) - shown_t
            parts.append("\n".join([f"Tailored (shadow): {len(tailored)}"] + tailored[:shown_t]
                                   + ([f"…and {more_t} more"] if more_t > 0 else [])))
        return "\n\n".join(parts + submit_parts + rej_parts + ["\n".join(tail)])

    shown, shown_t = len(lines), min(len(tailored), 40)
    body = render(shown, shown_t)
    while len(body.encode()) > limit and (shown > 0 or shown_t > 0):  # cut lines, never sections
        if shown >= shown_t and shown > 0:
            shown -= 1
        else:
            shown_t -= 1
        body = render(shown, shown_t)
    return title, body.encode()[:limit].decode("utf-8", "ignore")


def _tailored_line(r):
    who = f"{r['company']} — {r['title']}"
    if r["state"] == "stopped":
        return f"{who} · stopped"
    if r["state"] == "failed_check":
        return f"{who} · failed check"
    if not would_apply(r["fit"], r["verdict"]):
        gate = "below gate" + (f" ({r['verdict']})" if r["verdict"] in ("stretch", "skip") else "")
    elif no_verdict(r["engine"], r["verdict"]):
        gate = "held (no verdict)"  # the submitter holds it too
    else:
        gate = "would apply"
    cov = f"{r['coverage_m']}/{r['coverage_t']}" if r["coverage_t"] else "–"
    eng = ENGINE_LETTER.get(r["engine"], "S")
    return f"fit {r['fit'] if r['fit'] is not None else '–'} · {cov} · {eng} · {who} · {gate}"


PAUSE_TEXT = {"signin": "Tsenta sign-in expired (run tools/watcher/tsenta_login.py on your computer)",
              "quota": "out of Tsenta applications until the plan renews",
              "errors": "3 Tsenta errors in a row; retrying after 4 hours"}
ENGINE_LETTER = {"skill": "S", "draft": "D", "draft_patch_failed": "D!", "draft_to_skill": "D→S"}
