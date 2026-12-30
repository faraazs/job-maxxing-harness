"""SQLite store for postings, decisions, applications, boards and one-time claims. Times are UTC ISO strings."""
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from watcher.geo import all_keys
from watcher.text import company_id, content_hash, norm, norm_title

SCHEMA = """
CREATE TABLE IF NOT EXISTS postings (
  key TEXT PRIMARY KEY, ats TEXT, board TEXT, job_id TEXT, company TEXT, company_key TEXT,
  title TEXT, norm_title TEXT, loc_key1 TEXT, location TEXT, workplace TEXT, url TEXT,
  published TEXT, first_seen TEXT, last_seen TEXT, closed_at TEXT,
  content_hash TEXT, repost_count INTEGER, duplicate_of TEXT, backlog INTEGER,
  comp TEXT, questions TEXT, n_locations INTEGER);
CREATE INDEX IF NOT EXISTS postings_company ON postings(company_key, norm_title);
CREATE INDEX IF NOT EXISTS postings_title ON postings(norm_title);
CREATE INDEX IF NOT EXISTS postings_board ON postings(ats, board);
CREATE TABLE IF NOT EXISTS decisions (
  key TEXT PRIMARY KEY, decided_at TEXT, keep INTEGER, reason TEXT, lane TEXT, loc_key TEXT,
  ghost INTEGER, rank REAL, alert INTEGER);
CREATE INDEX IF NOT EXISTS decisions_at ON decisions(decided_at);
CREATE TABLE IF NOT EXISTS applications (
  id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT, company_key TEXT, submitted_at TEXT, status TEXT, tracking_url TEXT);
CREATE TABLE IF NOT EXISTS boards (
  ats TEXT, slug TEXT, active INTEGER DEFAULT 1, seed_last_match TEXT, last_polled TEXT,
  fail_count INTEGER DEFAULT 0, last_status INTEGER, polls INTEGER DEFAULT 0, added_at TEXT, last_ok_at TEXT, PRIMARY KEY (ats, slug));
CREATE TABLE IF NOT EXISTS claims (kind TEXT, key TEXT, at TEXT, PRIMARY KEY (kind, key));
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS submissions (
  key TEXT PRIMARY KEY, state TEXT, reason TEXT, detail TEXT, attempts INTEGER DEFAULT 0, app_id TEXT, tracking_url TEXT,
  status TEXT, status_at TEXT, decided_at TEXT, submitted_at TEXT, mode TEXT, terminal INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS requeued (key TEXT PRIMARY KEY, at TEXT);
CREATE TABLE IF NOT EXISTS detail_failures (key TEXT PRIMARY KEY, tries INTEGER);
CREATE TABLE IF NOT EXISTS posting_text (key TEXT PRIMARY KEY, text TEXT, questions TEXT, stored_at TEXT);
CREATE TABLE IF NOT EXISTS tailor_jobs (
  key TEXT PRIMARY KEY, slug TEXT, batch_id TEXT, state TEXT, engine TEXT, attempts INTEGER DEFAULT 0,
  coverage_m INTEGER, coverage_t INTEGER, fit INTEGER, flags TEXT, notes TEXT, queued_at TEXT, updated_at TEXT,
  verdict TEXT);
CREATE INDEX IF NOT EXISTS tailor_jobs_state ON tailor_jobs(state);
CREATE INDEX IF NOT EXISTS tailor_jobs_batch ON tailor_jobs(batch_id);
CREATE TABLE IF NOT EXISTS batches (
  id TEXT PRIMARY KEY, created_at TEXT, fired_at TEXT, state TEXT, engine TEXT, fire_attempts INTEGER DEFAULT 0, size INTEGER);
CREATE TABLE IF NOT EXISTS released (key TEXT PRIMARY KEY, at TEXT, kept INTEGER, reason TEXT);
CREATE TABLE IF NOT EXISTS sweeps (ats TEXT, slug TEXT, at TEXT, status INTEGER, promoted INTEGER, PRIMARY KEY (ats, slug));
CREATE TABLE IF NOT EXISTS discovered (ats TEXT, slug TEXT, company TEXT, source TEXT, size TEXT, added_at TEXT,
  PRIMARY KEY (ats, slug));
CREATE TABLE IF NOT EXISTS pay_estimates (key TEXT PRIMARY KEY, at TEXT, basis TEXT, n INTEGER, lo INTEGER, hi INTEGER,
  answer INTEGER);
CREATE INDEX IF NOT EXISTS postings_published ON postings(published);
CREATE INDEX IF NOT EXISTS postings_first_seen ON postings(first_seen);
CREATE INDEX IF NOT EXISTS decisions_kept ON decisions(key) WHERE keep = 1 AND alert = 0;
CREATE INDEX IF NOT EXISTS applications_company ON applications(company_key, submitted_at);
"""


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat() if dt else None


def parse(s):
    return datetime.fromisoformat(s) if s else None


@dataclass
class Seen:
    is_new: bool
    first_seen: datetime
    repost_count: int
    duplicate_of: str | None
    backlog: bool


def connect(path):
    conn = sqlite3.connect(str(path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.create_function("is_small", 3, _is_small, deterministic=True)
    conn.create_function("company_id", 1, company_id, deterministic=True)
    if str(path) != ":memory:":
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")  # safe with WAL: a crash can lose the last commits, never corrupt
    return conn


# Columns added after a table first shipped: CREATE TABLE IF NOT EXISTS leaves an old table as it was.
ADDED_COLUMNS = [("tailor_jobs", "verdict", "TEXT"), ("tailor_jobs", "asks", "TEXT"), ("boards", "open_jobs", "INTEGER")]


def init_schema(conn):
    conn.executescript(SCHEMA)
    for table, col, kind in ADDED_COLUMNS:
        if col not in {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {kind}")
    conn.execute("DELETE FROM tailor_jobs WHERE state = 'skipped_cap'")  # rows from a retired rule wait like the rest
    conn.commit()


def is_known(conn, key):
    return conn.execute("SELECT 1 FROM postings WHERE key=?", (key,)).fetchone() is not None


def _is_small(ats, slug, open_jobs):
    from watcher import size
    return int(size.size_class(ats, slug, open_jobs) == "small")


def posting_is_small(conn, ats, board, company):
    """board_is_small for any posting: a feed posting (Tsenta's feed, LinkedIn) is looked up by its company name."""
    from watcher import size
    if ats in size.FEED_ATS:
        return bool(_is_small(ats, norm(company or ""), None))
    return board_is_small(conn, ats, board)


def board_is_small(conn, ats, slug):
    """A small company's board (watcher/size.py): its postings get small_max_age_days instead of apply_max_age_days."""
    row = conn.execute("SELECT open_jobs FROM boards WHERE ats = ? AND slug = ?", (ats, slug)).fetchone()
    return bool(_is_small(ats, slug, row[0] if row else None))


def max_age(cfg, small):
    """Days a posting stays applyable: small_max_age_days at a small company, else apply_max_age_days."""
    return max(cfg.apply_max_age_days, getattr(cfg, "small_max_age_days", cfg.apply_max_age_days)) if small \
        else cfg.apply_max_age_days


def within_age(published, first_seen, backlog, now, days):
    """Posted in the last `days`: by its own date; an undated posting by when it was first seen, unless it is backlog
    (open before the board's first poll, so its age is unknown). Takes datetimes or stored strings."""
    p = parse(published) if isinstance(published, str) else published
    if p is not None:
        return now - p <= timedelta(days=days)
    seen = parse(first_seen) if isinstance(first_seen, str) else first_seen
    return not backlog and seen is not None and now - seen <= timedelta(days=days)


def fresh_sql(p="p"):
    """within_age as SQL on postings alias `p` (1 or 0, never NULL), with a small company's board getting the longer
    window (and every feed posting too while feed_small is set) and Wellfound's its own; bind fresh_args(now, days, small_days, feed_small)."""
    board = f"(CASE WHEN {p}.ats IN ('tsenta', 'linkedin') THEN {p}.company_key ELSE {p}.board END)"
    cut = (f"(CASE WHEN ({p}.ats IN ('tsenta', 'linkedin') AND ?) OR is_small({p}.ats, {board}, (SELECT b.open_jobs "
           f"FROM boards b WHERE b.ats = {p}.ats AND b.slug = {p}.board)) THEN ? ELSE ? END)")
    return (f"COALESCE(({p}.published >= {cut} OR ({p}.published IS NULL AND COALESCE({p}.backlog, 0) = 0 "
            f"AND {p}.first_seen >= {cut}) OR ({p}.ats = 'tsenta' AND {p}.board = 'wellfound' AND {p}.published >= ?)), 0)")  # never NULL, so NOT works on undated rows


def fresh_args(now, days, small_days=None, feed_small=False, wellfound_days=None):
    cutoff = iso(now - timedelta(days=days))
    small = iso(now - timedelta(days=max(days, small_days or days)))
    wellfound = iso(now - timedelta(days=max(days, wellfound_days or days)))
    return int(bool(feed_small)), small, cutoff, int(bool(feed_small)), small, cutoff, wellfound


def fresh_cfg(now, cfg):
    """fresh_args from the config's windows."""
    return fresh_args(now, cfg.apply_max_age_days, getattr(cfg, "small_max_age_days", None),
                      getattr(cfg, "feed_small_window", False), getattr(cfg, "wellfound_max_age_days", None))


def is_backlog(first_poll_of_board, published, now):
    """On a board's first poll, anything not published in the last 48 hours is backlog, not new."""
    return bool(first_poll_of_board and (published is None or now - published > timedelta(hours=48)))


def upsert_posting(conn, p, now, first_poll_of_board):
    row = conn.execute("SELECT first_seen, repost_count, duplicate_of, backlog, closed_at FROM postings WHERE key=?",
                       (p.key,)).fetchone()
    if row:
        conn.execute("UPDATE postings SET last_seen=?, closed_at=NULL WHERE key=?", (iso(now), p.key))
        if row["closed_at"]:  # listed again, so a send skipped because it had closed may go after all
            conn.execute("DELETE FROM submissions WHERE key=? AND state='skipped' AND reason='closed'", (p.key,))
        conn.commit()
        return Seen(False, parse(row["first_seen"]), row["repost_count"], row["duplicate_of"], bool(row["backlog"]))
    ck, nt = norm(p.company), norm_title(p.title)
    keys = all_keys(p.location, p.workplace)
    loc1 = keys[0] if keys else ""
    h = content_hash(p.text) if p.text else None
    since = iso(now - timedelta(days=90))
    reposts = conn.execute(
        "SELECT COUNT(*) FROM postings WHERE company_key=? AND norm_title=? AND loc_key1=? AND key!=? AND first_seen>=?",
        (ck, nt, loc1, p.key, since)).fetchone()[0]
    dup = None
    if h:
        d = conn.execute("SELECT key FROM postings WHERE company_key=? AND norm_title=? AND content_hash=? AND closed_at IS NULL "
                         "ORDER BY first_seen LIMIT 1", (ck, nt, h)).fetchone()
        dup = d["key"] if d else None
    backlog = is_backlog(first_poll_of_board, p.published, now)
    conn.execute(
        "INSERT INTO postings VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (p.key, p.ats, p.board, p.job_id, p.company, ck, p.title, nt, loc1, p.location, p.workplace, p.url,
         iso(p.published), iso(now), iso(now), None, h, reposts, dup, int(backlog),
         json.dumps(p.comp), json.dumps(p.questions), p.n_locations))
    conn.commit()
    return Seen(not backlog, now, reposts, dup, backlog)


def save_decision(conn, p, d, now):
    conn.execute("INSERT OR REPLACE INTO decisions VALUES (?,?,?,?,?,?,?,?,?)",
                 (p.key, iso(now), int(d.keep), d.reason, d.lane, d.loc_key, d.ghost, d.rank, int(d.alert)))
    conn.commit()


LOOSER_RULES_AT = "2026-12-26"  # years drops decided before this used the old limit of 6 (rules.MAX_YEARS)


NEW_TITLES_AT = "2026-12-30"  # no_lane drops decided before this didn't know the agent, harness and FDE titles added then


def years_drop_to_judge_again(conn, key):
    """Whether a feed posting was dropped under the old years limit. Judging it again gives it a new decided_at, so
    this is true once."""
    return conn.execute("SELECT 1 FROM decisions WHERE key = ? AND keep = 0 AND reason = 'years' AND decided_at < ?",
                        (key, LOOSER_RULES_AT)).fetchone() is not None


def drain_candidates(conn, board, now, days, no_pay=False, small_days=None):
    """Keys of this board's open postings to judge again, once each: backlog postings that were kept, and with no_pay
    (a salary floor is set) postings dropped for posting no pay, which the floor may keep now. Only postings within
    `days` of posting: older ones can't be applied to, so judging (and fetching) them is wasted."""
    from watcher.lanes import lane_of
    from watcher.level import title_level
    # staff titles and 7 or 8 years asked used to be dropped; judge those again, once
    old_years = f"(d.keep = 0 AND d.reason = 'years' AND d.decided_at < '{LOOSER_RULES_AT}')"
    # titles lanes.yaml has learned since they were dropped: judged again, once
    old_titles = f"(d.keep = 0 AND d.reason = 'no_lane' AND d.decided_at < '{NEW_TITLES_AT}')"
    extra = " OR (d.keep = 0 AND d.reason = 'no_salary')" if no_pay else ""
    # postings dropped for level under an older rule are judged again
    rows = conn.execute(
        "SELECT p.key, p.title, d.reason FROM postings p JOIN decisions d ON d.key = p.key LEFT JOIN released r ON r.key = p.key "
        "WHERE p.ats = ? AND p.board = ? AND p.closed_at IS NULL AND r.key IS NULL "
        f"AND ((p.backlog = 1 AND d.keep = 1 AND d.alert = 0) OR (d.keep = 0 AND d.reason = 'level') OR {old_years} OR {old_titles}{extra}) AND {fresh_sql()}",
        (board.ats, board.slug, *fresh_args(now, days, small_days))).fetchall()
    return {r[0] for r in rows if not (r[2] == "level" and title_level(r[1] or "") == "staff+")
            and not (r[2] == "no_lane" and lane_of(r[1] or "") is None)}


def release(conn, key, d, now):
    """Record the second judgment of a backlog posting. decided_at stays as it was, so the day's decision counts
    (digest, funnel) don't take in the drain; the released row says when and how it was judged."""
    conn.execute("UPDATE decisions SET keep=?, reason=?, lane=?, loc_key=?, ghost=?, rank=?, alert=? WHERE key=?",
                 (int(d.keep), d.reason, d.lane, d.loc_key, d.ghost, d.rank, int(d.alert), key))
    conn.execute("INSERT OR REPLACE INTO released (key, at, kept, reason) VALUES (?, ?, ?, ?)",
                 (key, iso(now), int(d.keep), d.reason))
    conn.commit()


def record_application(conn, p, now, status, tracking_url):
    conn.execute("INSERT INTO applications (key, company_key, submitted_at, status, tracking_url) VALUES (?,?,?,?,?)",
                 (p.key, norm(p.company), iso(now), status, tracking_url))
    conn.commit()


def sent_keys(conn, company_key, now, days):
    """Jobs sent to this company in the window, under any spelling of its name. A send Tsenta failed doesn't count."""
    return {r[0] for r in conn.execute("SELECT key FROM applications WHERE submitted_at>=? AND COALESCE(status, '') != 'failed' "
                                       "AND company_id(company_key)=?", (iso(now - timedelta(days=days)), company_id(company_key)))}


def role_sent_elsewhere(conn, key, now, days):
    """The same title at the same company was sent in the window from another source (its own board, or a feed), so
    this posting is that job again. Two openings with one title on the same board are left to the company's slots."""
    return conn.execute(
        "SELECT 1 FROM postings me JOIN postings p ON p.norm_title = me.norm_title AND p.key != me.key "
        "AND (p.ats != me.ats OR p.board != me.board) JOIN applications a ON a.key = p.key "
        "WHERE me.key = ? AND a.submitted_at >= ? AND COALESCE(a.status, '') != 'failed' "
        "AND company_id(p.company_key) = company_id(me.company_key) LIMIT 1",
        (key, iso(now - timedelta(days=days)))).fetchone() is not None


def in_cooldown(conn, company, now, days, limit):
    """The company has had `limit` or more jobs sent to it in the window, so it takes no more until one ages out."""
    return len(sent_keys(conn, norm(company), now, days)) >= limit


def identical_open_reqs(conn, company, norm_title_):
    return conn.execute("SELECT COUNT(*) FROM postings WHERE company_key=? AND norm_title=? AND closed_at IS NULL",
                        (norm(company), norm_title_)).fetchone()[0]


def mark_missing_closed(conn, board, open_ids, now):
    rows = conn.execute("SELECT key, job_id FROM postings WHERE ats=? AND board=? AND closed_at IS NULL",
                        (board.ats, board.slug)).fetchall()
    gone = [r["key"] for r in rows if r["job_id"] not in open_ids]
    conn.executemany("UPDATE postings SET closed_at=? WHERE key=?", [(iso(now), k) for k in gone])
    conn.commit()
    return len(gone)


def decisions_between(conn, start, end):
    return conn.execute("SELECT d.*, p.company, p.title, p.url, p.backlog, p.location FROM decisions d "
                        "JOIN postings p ON p.key=d.key WHERE d.decided_at>=? AND d.decided_at<? ORDER BY d.rank DESC",
                        (iso(start), iso(end))).fetchall()


def bump_detail_failure(conn, key):
    conn.execute("INSERT INTO detail_failures VALUES (?, 1) ON CONFLICT(key) DO UPDATE SET tries = tries + 1", (key,))
    conn.commit()
    return conn.execute("SELECT tries FROM detail_failures WHERE key=?", (key,)).fetchone()[0]


def kv_get(conn, k):
    row = conn.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
    return row[0] if row else None


def kv_set(conn, k, v):
    conn.execute("INSERT INTO kv (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v", (k, v))
    conn.commit()


def claim_once(conn, kind, key, now):
    cur = conn.execute("INSERT OR IGNORE INTO claims VALUES (?,?,?)", (kind, key, iso(now)))
    conn.commit()
    return cur.rowcount == 1


def store_text(conn, key, text, questions, now):
    """Keep the description and form questions of a kept, non-backlog posting for the tailor batch."""
    conn.execute("INSERT OR REPLACE INTO posting_text (key, text, questions, stored_at) VALUES (?, ?, ?, ?)",
                 (key, text, json.dumps(questions or []), iso(now)))
    conn.commit()


def prune_text(conn, now, days=30):
    """Delete stored text for postings closed more than `days` ago. Returns the number deleted."""
    cur = conn.execute("DELETE FROM posting_text WHERE key IN (SELECT key FROM postings WHERE closed_at IS NOT NULL "
                       "AND closed_at < ?)", (iso(now - timedelta(days=days)),))
    conn.commit()
    return cur.rowcount
