"""Which boards to poll and when: a seeded active list, a capped priority tier, failure backoff, and an incremental sweep."""
import csv
import os
import logging
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path

from watcher.db import iso, parse
from watcher.models import Board
from watcher.rules import precheck

log = logging.getLogger("watcher.watchlist")
ROOT = Path(__file__).resolve().parents[1]
BOARDS = Path(os.environ.get("BOARDS_DIR") or ROOT / "data" / "boards")
# The sweep's pool: every "ats,slug" CSV in data/boards, in name order (pool.csv first). Boards the discovery skill
# finds, the Tsenta feed and the remote feeds add more at run time. The setup skill can fill data/boards/ with a large
# public list of board slugs (see .claude/skills/setup/reference/boards.md).
POOL = BOARDS / "pool.csv"
POOL_FILES = tuple(sorted(BOARDS.glob("*.csv"), key=lambda p: (p.name != "pool.csv", p.name))) if BOARDS.is_dir() else ()
ATS = ("greenhouse", "ashby", "lever", "workable")
ACTIVE_SEED = Path(os.environ.get("ACTIVE_BOARDS_PATH") or BOARDS / "active.csv")  # optional: boards to poll from the first start, before the sweep finds them
PRIORITY_WINDOW = timedelta(days=30)
STALE_AFTER = timedelta(days=30)
BACKOFF = timedelta(days=1)
FRESH_START = timedelta(hours=48)
SWEEP_EVERY = timedelta(hours=20)  # a pool board is swept about once a night, not again the same day
GONE = (404, 410)
GONE_FOR = timedelta(days=30)  # a board that answered 404 or 410 is left out of the sweep this long, then tried again
POLL_SHARE = 0.8  # polls keep to 80% of a host's one request a second; detail fetches and the sweep use the rest
REST_FLOOR = 0.1  # requests a second rest boards always get, even when pinned boards push priority past the cap


EMPTY = -4  # a 200 with no jobs from a board that has open postings (see suspect_empty)


def is_board_failure(status):
    """Failures that are this board's fault (gone, bad data, a suspect empty listing); these count toward the
    3-strike backoff."""
    return status in (-2, -3, EMPTY) or (400 <= status < 500 and status not in (403, 429))


def is_host_failure(status):
    """Failures that hit the whole host (network, rate limit, outage); the worker pauses instead."""
    return status == -1 or status in (403, 429) or status >= 500

_ACTIVE_SQL = """
SELECT b.ats, b.slug, b.seed_last_match, b.last_polled, b.fail_count,
  (SELECT MAX(COALESCE(p.published, p.first_seen)) FROM postings p JOIN decisions d ON d.key = p.key
    WHERE p.ats = b.ats AND p.board = b.slug AND d.lane IS NOT NULL AND d.loc_key IS NOT NULL) AS match_seen
FROM boards b WHERE b.active = 1"""


def _day(s):
    if not s:
        return None
    d = parse(s) if "T" in s else datetime.fromisoformat(s).replace(tzinfo=timezone.utc)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def load_pool(paths=POOL_FILES, conn=None):
    """Every board the sweep can try, each once: boards the discovery routine sent (newest first, when conn is given),
    then the files in order (the seed pool first). Header rows are skipped."""
    seen, out = set(), []
    if conn is not None:
        from watcher import discovered
        for b in discovered.boards(conn):
            if b not in seen:
                seen.add(b)
                out.append(b)
    for path in paths:
        with open(path, newline="") as f:
            for row in csv.reader(f):
                b = Board(row[0], row[1].strip()) if len(row) >= 2 and row[0] in ATS else None
                if b and b.slug and b not in seen:
                    seen.add(b)
                    out.append(b)
    return out


def seed_active(conn, path=ACTIVE_SEED, now=None):
    if conn.execute("SELECT 1 FROM boards WHERE active = 1 LIMIT 1").fetchone():
        return 0
    if not Path(path).exists():
        return 0
    now = now or datetime.now(timezone.utc)
    n = 0
    for r in csv.DictReader(open(path)):
        cur = conn.execute("INSERT OR IGNORE INTO boards (ats, slug, active, seed_last_match, added_at) VALUES (?,?,1,?,?)",
                           (r["ats"], r["slug"], r.get("last_match_published") or None, iso(now)))
        n += cur.rowcount
    conn.commit()
    return n


def _last_match(row):
    vals = [d for d in (_day(row["seed_last_match"]), parse(row["match_seen"])) if d]
    return max(vals) if vals else None


def tiers(conn, now, cap_per_host=150, pinned=()):
    rows = conn.execute(_ACTIVE_SQL).fetchall()
    pinned = set(pinned)
    scored = sorted(((_last_match(r), r) for r in rows), key=lambda x: (x[0] or datetime.min.replace(tzinfo=timezone.utc)),
                    reverse=True)
    pri, rest, per_host = [], [], {}
    for lm, r in scored:
        b = Board(r["ats"], r["slug"])
        if b in pinned:
            pri.insert(0, b)  # reach boards: always priority, outside the cap
        elif lm and now - lm <= PRIORITY_WINDOW and per_host.get(b.ats, 0) < cap_per_host:
            pri.append(b)
            per_host[b.ats] = per_host.get(b.ats, 0) + 1
        else:
            rest.append(b)
    return pri, rest


def rest_interval(n_priority, n_rest, cfg):
    """Seconds between polls of a rest board on one host: the configured cadence, stretched when the host has more
    boards than fit, so its polls stay at 80% of one request a second and the sweep keeps a share."""
    spare = max(POLL_SHARE - n_priority / cfg.poll_priority_s, REST_FLOOR)
    return max(cfg.poll_rest_s, n_rest / spare)


def _is_due(last_polled, fail_count, tier, now, cfg, rest_s=None):
    if not last_polled:
        return True
    age = now - parse(last_polled)
    if (fail_count or 0) >= 3:
        return age >= BACKOFF
    return age >= timedelta(seconds=cfg.poll_priority_s if tier == "priority" else rest_s or cfg.poll_rest_s)


def due(conn, board, tier, now, cfg):
    r = conn.execute("SELECT last_polled, fail_count FROM boards WHERE ats=? AND slug=?", (board.ats, board.slug)).fetchone()
    return True if r is None else _is_due(r["last_polled"], r["fail_count"], tier, now, cfg)


def record_poll(conn, board, status, now):
    conn.execute("INSERT OR IGNORE INTO boards (ats, slug, active, added_at) VALUES (?,?,0,?)", (board.ats, board.slug, iso(now)))
    before = conn.execute("SELECT fail_count FROM boards WHERE ats=? AND slug=?", (board.ats, board.slug)).fetchone()[0] or 0
    after = 0 if status == 200 else before + 1 if is_board_failure(status) else before
    conn.execute("UPDATE boards SET last_polled=?, last_status=?, polls=polls+1, fail_count=? WHERE ats=? AND slug=?",
                 (iso(now), status, after, board.ats, board.slug))
    conn.commit()
    if after == 3 and before == 2:
        log.warning("board %s/%s backed off to daily after 3 failures (last status %s)", board.ats, board.slug, status)


def suspect_empty(conn, board):
    """An empty listing from a board with open postings is far more often a hiccup than every job closing at once, so
    it closes nothing. The third one in a row is believed, so a board that took every job down still closes them."""
    if not conn.execute("SELECT 1 FROM postings WHERE ats=? AND board=? AND closed_at IS NULL LIMIT 1",
                        (board.ats, board.slug)).fetchone():
        return False
    r = conn.execute("SELECT fail_count, last_status FROM boards WHERE ats=? AND slug=?", (board.ats, board.slug)).fetchone()
    return not (r and r["last_status"] == EMPTY and (r["fail_count"] or 0) >= 2)


def mark_ok(conn, board, now, open_jobs=None):
    """A poll fully succeeded; open_jobs is how many jobs the board listed (the size fallback in watcher/size.py)."""
    conn.execute("UPDATE boards SET last_ok_at=?, open_jobs=COALESCE(?, open_jobs) WHERE ats=? AND slug=?",
                 (iso(now), open_jobs, board.ats, board.slug))
    conn.commit()


def is_first_poll(conn, board, now):
    """True until a poll of this board has fully succeeded within the last 48 hours."""
    r = conn.execute("SELECT last_ok_at FROM boards WHERE ats=? AND slug=?", (board.ats, board.slug)).fetchone()
    return r is None or not r["last_ok_at"] or now - parse(r["last_ok_at"]) > FRESH_START


def ensure_reach(conn, cfg, now):
    for r in cfg.reach:
        conn.execute("INSERT OR IGNORE INTO boards (ats, slug, active, added_at) VALUES (?,?,1,?)", (r["ats"], r["slug"], iso(now)))
        conn.execute("UPDATE boards SET active=1 WHERE ats=? AND slug=?", (r["ats"], r["slug"]))
    conn.commit()


def pinned_boards(cfg):
    return {Board(r["ats"], r["slug"]) for r in cfg.reach}


def record_sweep(conn, board, status, now, promoted=False):
    """Remember what a pool board answered. A host failure isn't the board's fault, so it isn't recorded and the board
    leads the next queue as never swept."""
    if is_host_failure(status):
        return
    conn.execute("INSERT INTO sweeps (ats, slug, at, status, promoted) VALUES (?,?,?,?,?) ON CONFLICT(ats, slug) DO UPDATE "
                 "SET at = excluded.at, status = excluded.status, promoted = excluded.promoted",
                 (board.ats, board.slug, iso(now), status, int(bool(promoted))))
    conn.commit()


def _sweep_state(conn):
    active = {Board(r[0], r[1]) for r in conn.execute("SELECT ats, slug FROM boards WHERE active = 1")}
    last = {Board(r["ats"], r["slug"]): r for r in conn.execute("SELECT ats, slug, at, status, promoted FROM sweeps")}
    return active, last


def _gone(r, now):
    return r["status"] in GONE and now - parse(r["at"]) < GONE_FOR


def start_sweep(conn, pool, now):
    """One queue per host: pool boards never swept first, in pool order, then the longest since their last sweep. Active
    boards, boards swept in the last 20 hours and boards gone in the last 30 days are left out. Built from what was
    stored, so a restart picks up where the sweep left off."""
    active, last = _sweep_state(conn)
    never, swept = [], []
    for b in pool:
        r = last.get(b)
        if b in active:
            continue
        if r is None:
            never.append(b)
        elif now - parse(r["at"]) >= SWEEP_EVERY and not _gone(r, now):
            swept.append((parse(r["at"]), b))
    q = {}
    for b in never + [b for _, b in sorted(swept, key=lambda x: x[0])]:
        q.setdefault(b.ats, deque()).append(b)
    return q


def sweep_status(conn, now, pool):
    """Per host: pool size, pool boards never swept (active ones left out), swept and promoted in the last 24 hours,
    and boards skipped as gone."""
    active, last = _sweep_state(conn)
    out = {a: {"pool": 0, "never_swept": 0, "swept_24h": 0, "promoted_24h": 0, "gone": 0} for a in ATS}
    for b in pool:
        s, r = out[b.ats], last.get(b)
        s["pool"] += 1
        if r is None:
            s["never_swept"] += b not in active
            continue
        if now - parse(r["at"]) < timedelta(hours=24):
            s["swept_24h"] += 1
            s["promoted_24h"] += bool(r["promoted"])
        s["gone"] += _gone(r, now)
    return out


class TierCache:
    """One worker's tiers, recomputed at most once a minute: the tiers query reads every matched posting, and which
    boards are priority changes slowly."""

    def __init__(self, ttl_s=60):
        self.ttl, self.at, self.value = timedelta(seconds=ttl_s), None, None

    def get(self, conn, now, cfg):
        if self.at is None or not timedelta(0) <= now - self.at < self.ttl:
            self.value, self.at = tiers(conn, now, cfg.priority_cap_per_host, pinned_boards(cfg)), now
        return self.value


def next_work(conn, ats, now, cfg, queue, cache=None):
    """The next request for one host: a due priority board, then the due rest board that has waited longest, then one
    sweep board. Rest boards are due on a cadence stretched to fit the host (rest_interval)."""
    pri, rest = cache.get(conn, now, cfg) if cache else tiers(conn, now, cfg.priority_cap_per_host, pinned_boards(cfg))
    active = set(pri + rest)
    pri, rest = [b for b in pri if b.ats == ats], [b for b in rest if b.ats == ats]
    rest_s = rest_interval(len(pri), len(rest), cfg)
    state = {(r["ats"], r["slug"]): r for r in conn.execute("SELECT ats, slug, last_polled, fail_count FROM boards WHERE ats=?", (ats,))}

    def is_due(b, tier):
        r = state.get((b.ats, b.slug))
        return r is None or _is_due(r["last_polled"], r["fail_count"], tier, now, cfg, rest_s)

    for b in pri:
        if is_due(b, "priority"):
            return "poll", b
    waiting = [b for b in rest if is_due(b, "rest")]
    if waiting:
        last = lambda b: (state.get((b.ats, b.slug)) or {"last_polled": None})["last_polled"]
        return "poll", min(waiting, key=lambda b: (last(b) is not None, parse(last(b)) if last(b) else now))
    dq = queue.get(ats)
    while dq:
        b = dq.popleft()
        if b not in active:
            return "sweep", b
    return None


def sweep_board(conn, board, posts, now, cfg, flags):
    """Promote a pool board to the active list if any posting could pass the rules. Doesn't count as a poll."""
    matches = [p for p in posts if precheck(p.title, p.location, p.workplace, cfg, flags)]
    if not matches:
        return False
    dated = [p.published for p in matches if p.published]
    newest = max(dated) if dated else now
    conn.execute("INSERT OR IGNORE INTO boards (ats, slug, active, added_at) VALUES (?,?,1,?)", (board.ats, board.slug, iso(now)))
    conn.execute("UPDATE boards SET active=1, seed_last_match=? WHERE ats=? AND slug=?", (iso(newest), board.ats, board.slug))
    conn.commit()
    return True


def demote_stale(conn, now, keep=()):
    """Deactivate boards with no matching posting seen open (or seeded) in the last 30 days."""
    rows = conn.execute("""
      SELECT b.ats, b.slug, b.added_at,
        (SELECT MAX(p.last_seen) FROM postings p JOIN decisions d ON d.key = p.key
          WHERE p.ats = b.ats AND p.board = b.slug AND d.lane IS NOT NULL AND d.loc_key IS NOT NULL) AS seen
      FROM boards b WHERE b.active = 1""").fetchall()
    stale = []
    for r in rows:
        vals = [d for d in (parse(r["added_at"]), parse(r["seen"])) if d]
        if Board(r["ats"], r["slug"]) in set(keep):
            continue
        if not vals or now - max(vals) > STALE_AFTER:
            stale.append((r["ats"], r["slug"]))
    conn.executemany("UPDATE boards SET active=0 WHERE ats=? AND slug=?", stale)
    conn.commit()
    return len(stale)
