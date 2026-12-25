"""Boards found by the discovery skill or routine (tools/cloud/discovery-prompt.md), kept apart from the pool files.

Once the pool has been swept, new companies are what limits volume. The routine searches the web, startup lists and funding news for companies on
Greenhouse, Ashby, Lever and Workable and PUTs their boards to /v1/boards/discovered. Each one joins the sweep pool:
the sweep promotes it only if a posting passes precheck (lane, level, location), so the watcher's rules still decide
and the routine never queues a job. A size the routine knows (small, mid, large) feeds the rank boost and the
small-company freshness window (watcher/size.py), so a small company's first read takes postings up to 7 days old.
"""
import re
from datetime import timedelta

from watcher import db, size
from watcher.models import Board

ATS = ("greenhouse", "ashby", "lever", "workable")
SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
MAX_PER_CALL = 500
PENDING_KEY = "discovered:pending"  # set when new boards arrive; the scheduler refills the sweep queue and clears it


def _clean(v, n):
    return v.strip()[:n] if isinstance(v, str) else ""


def validate(payload):
    """(rows, invalid, why): rows are (Board, company, source, size); why is set when the body is unusable."""
    boards = payload.get("boards") if isinstance(payload, dict) else None
    if not isinstance(boards, list):
        return None, 0, "body must be {\"boards\": [...]}"
    if len(boards) > MAX_PER_CALL:
        return None, 0, f"at most {MAX_PER_CALL} boards per call"
    rows, invalid, seen = [], 0, set()
    for b in boards:
        ats = (b.get("ats") or "").strip().lower() if isinstance(b, dict) else ""
        slug = (b.get("slug") or "").strip() if isinstance(b, dict) else ""
        if ats not in ATS or not SLUG.match(slug):
            invalid += 1
            continue
        if ats in ("greenhouse", "lever", "workable"):
            slug = slug.lower()
        board = Board(ats, slug)
        if (ats, slug.lower()) in seen:
            continue
        seen.add((ats, slug.lower()))
        sz = _clean(b.get("size"), 10).lower()
        rows.append((board, _clean(b.get("company"), 120), _clean(b.get("source"), 60), sz if sz in size.CLASSES else ""))
    return rows, invalid, None


def ingest(conn, now, rows, pool_boards):
    """Store new boards. Returns counts: added, already_active, already_in_pool, already_discovered."""
    pool = {(b.ats, b.slug.lower()) for b in pool_boards}
    active = {(r[0], r[1].lower()) for r in conn.execute("SELECT ats, slug FROM boards WHERE active = 1")}
    known = {(r[0], r[1].lower()) for r in conn.execute("SELECT ats, slug FROM discovered")}
    out = {"added": 0, "already_active": 0, "already_in_pool": 0, "already_discovered": 0, "sizes_set": 0}
    for board, company, source, sz in rows:
        k = (board.ats, board.slug.lower())
        if sz:
            cur = conn.execute("UPDATE discovered SET size = ? WHERE ats = ? AND lower(slug) = ? AND COALESCE(size, '') = ''",
                               (sz, board.ats, k[1]))
            out["sizes_set"] += cur.rowcount
        if k in known:
            out["already_discovered"] += 1
            continue
        if k in active:
            out["already_active"] += 1
        elif k in pool:
            out["already_in_pool"] += 1
        # stored even when known elsewhere, so the size and source are kept and the routine needn't send it again
        conn.execute("INSERT OR IGNORE INTO discovered (ats, slug, company, source, size, added_at) VALUES (?,?,?,?,?,?)",
                     (board.ats, board.slug, company, source, sz or None, db.iso(now)))
        known.add(k)
        if k not in active and k not in pool:
            out["added"] += 1
    if out["added"]:
        db.kv_set(conn, PENDING_KEY, "1")
    conn.commit()
    load_sizes(conn)
    return out


def boards(conn):
    """Discovered boards for the sweep pool, newest first."""
    return [Board(r[0], r[1]) for r in conn.execute("SELECT ats, slug FROM discovered ORDER BY added_at DESC")]


def load_sizes(conn):
    size.set_discovered({(r[0], r[1].lower()): r[2] for r in conn.execute(
        "SELECT ats, slug, size FROM discovered WHERE size IS NOT NULL AND size != ''")})


def take_pending(conn):
    """True once after new boards arrived (and clears the flag)."""
    if db.kv_get(conn, PENDING_KEY) != "1":
        return False
    db.kv_set(conn, PENDING_KEY, "0")
    return True


def status(conn, now):
    """Totals, the last day's arrivals, and what the sweep made of them."""
    since = db.iso(now - timedelta(hours=24))
    row = conn.execute(
        "SELECT COUNT(*) AS n, SUM(d.added_at >= ?) AS day, SUM(b.active = 1) AS active, "
        "SUM(s.at IS NOT NULL) AS swept, SUM(s.status IN (404, 410)) AS gone FROM discovered d "
        "LEFT JOIN boards b ON b.ats = d.ats AND lower(b.slug) = lower(d.slug) "
        "LEFT JOIN sweeps s ON s.ats = d.ats AND lower(s.slug) = lower(d.slug)", (since,)).fetchone()
    kept = conn.execute(
        "SELECT COUNT(*) FROM postings p JOIN decisions x ON x.key = p.key JOIN discovered d "
        "ON d.ats = p.ats AND lower(d.slug) = lower(p.board) WHERE x.keep = 1").fetchone()[0]
    by_source = dict(conn.execute("SELECT COALESCE(NULLIF(source, ''), '?'), COUNT(*) FROM discovered GROUP BY 1").fetchall())
    return {"total": row["n"] or 0, "added_24h": row["day"] or 0, "active": row["active"] or 0, "swept": row["swept"] or 0,
            "gone": row["gone"] or 0, "kept_postings": kept, "by_source": by_source,
            "pending_sweep": db.kv_get(conn, PENDING_KEY) == "1"}


def known_list(conn):
    """Every discovered board as 'ats/slug' (lowercase), for the routine to skip what it already sent."""
    return sorted(f"{r[0]}/{r[1].lower()}" for r in conn.execute("SELECT ats, slug FROM discovered"))


def why(conn, company, now, cfg, limit=40):
    """Every posting the watcher holds for a company (name or board slug, any case), with what became of it: the
    rule decision, freshness, tailoring, the fit verdict and the send. For "why wasn't this job applied to"."""
    from watcher.text import norm
    from urllib.parse import quote
    c = norm(company)
    slug = (company or "").strip().lower()
    enc = quote(slug).lower()  # a board named with a space is stored as "acme%20ai"
    rows = conn.execute(
        f"SELECT p.key, p.ats, p.board, p.title, p.location, p.workplace, p.published, p.first_seen, p.closed_at, "
        f"p.backlog, d.keep, d.reason, d.lane, d.loc_key, d.decided_at, {db.fresh_sql()} AS fresh, "
        "t.state AS tailor, t.fit, t.verdict, s.state AS send, s.status AS send_status, s.reason AS send_reason, "
        "b.active AS board_active, b.last_polled AS board_polled "
        "FROM postings p LEFT JOIN decisions d ON d.key = p.key LEFT JOIN tailor_jobs t ON t.key = p.key "
        "LEFT JOIN submissions s ON s.key = p.key LEFT JOIN boards b ON b.ats = p.ats AND b.slug = p.board "
        "WHERE p.company_key = ? OR lower(p.board) IN (?, ?) ORDER BY COALESCE(p.published, p.first_seen) DESC LIMIT ?",
        db.fresh_cfg(now, cfg) + (c, slug, enc, limit)).fetchall()
    boards = [dict(r) for r in conn.execute(
        "SELECT ats, slug, active, last_polled, fail_count, last_status FROM boards WHERE lower(slug) IN (?, ?, ?)",
        (slug, enc, c.replace(" ", "")))]
    return {"company": company, "postings": [dict(r) for r in rows], "boards": boards,
            "in_cooldown": db.in_cooldown(conn, company or "", now, cfg.cooldown_days, cfg.company_max)}


def near_titles(conn, now, cfg, days=7, limit=300):
    """No-lane titles from the last `days` that sit near a lane (api.NEAR_TITLE) and whose place passes the location
    rule, counted by normalized title, most common first. For choosing adjacent titles to add to lanes.yaml."""
    from collections import Counter
    from watcher.api import NEAR_TITLE
    from watcher.geo import best_key
    from watcher.level import title_level
    since = db.iso(now - timedelta(days=days))
    c = Counter()
    for r in conn.execute("SELECT p.norm_title, p.location, p.workplace FROM decisions d JOIN postings p ON p.key = d.key "
                          "WHERE d.reason = 'no_lane' AND d.decided_at >= ?", (since,)):
        t = r["norm_title"] or ""
        if NEAR_TITLE.search(t) and title_level(t) != "staff+" and best_key(r["location"], r["workplace"], cfg.enabled_locations):
            c[t] += 1
    return {"days": days, "titles": c.most_common(limit)}
