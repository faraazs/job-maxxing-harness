"""Tsenta sign-in on the service: the token file on the volume, the hourly refresh, and the submit pause.

TSENTA_TOKENS holds the token file tools/watcher/tsenta_login.py writes (~/.config/job-watcher/tsenta.json), set on the host,
never printed. It seeds the volume's token file when that file is missing or the variable has changed (a new
sign-in); after that the volume file is the one refreshed. Tsenta doesn't rotate refresh tokens, so
your computer and the service share one. Only an invalid-grant reply pauses submitting for a new sign-in; other refresh
errors retry on the next hour and alert after 6 in a row. Never logs a token value.
"""
import hashlib
import json
import logging
from pathlib import Path

from watcher import db
from watcher.tsenta import TokenStore, TsentaError

log = logging.getLogger(__name__)
PAUSE_KEY, FAIL_KEY = "submit_pause", "tsenta_refresh_failures"
ALERT_AFTER = 6


def bootstrap_tokens(path, env_value):
    """Write the token file from TSENTA_TOKENS. Returns "written", "kept" (same value as last time) or "none"."""
    if not env_value:
        return "none"
    try:
        tokens = json.loads(env_value)
        ok = isinstance(tokens, dict) and all(tokens.get(k) for k in ("refresh_token", "client_id"))
    except ValueError:
        ok = False
    if not ok:
        log.warning("TSENTA_TOKENS isn't a Tsenta token file; ignored")
        return "none"
    sha = hashlib.sha256(env_value.encode()).hexdigest()
    path = Path(path)
    if path.exists():
        try:
            if json.loads(path.read_text()).get("bootstrap_sha") == sha:
                return "kept"
        except ValueError:
            pass
    TokenStore(path).save({"access_token": tokens.get("access_token") or "", "refresh_token": tokens["refresh_token"],
                           "client_id": tokens["client_id"], "expires_at": float(tokens.get("expires_at") or 0),
                           "bootstrap_sha": sha})
    log.info("Tsenta token file written from TSENTA_TOKENS")
    return "written"


def _pause(conn):
    v = db.kv_get(conn, PAUSE_KEY)
    return json.loads(v) if v else None


def set_pause(conn, reason, until=None):
    db.kv_set(conn, PAUSE_KEY, json.dumps({"reason": reason, "until": db.iso(until) if until else None}))


def clear_pause(conn, reason=None):
    cur = _pause(conn)
    if cur and (reason is None or cur.get("reason") == reason):
        db.kv_set(conn, PAUSE_KEY, "")


def paused(conn, now):
    """The reason submitting is paused (signin, quota, errors), or None. A pause with an end time lapses by itself."""
    p = _pause(conn)
    if not p:
        return None
    if p.get("until") and now >= db.parse(p["until"]):
        return None
    return p.get("reason")


def _invalid_grant(e):
    return isinstance(e, TsentaError) and e.status in (400, 401) and "invalid_grant" in (e.body or "")


def refresh(conn, client, now, alert):
    """Refresh the access token (it also keeps the 30-day refresh token alive). Returns True on success."""
    try:
        client._refresh()
    except (TsentaError, OSError, ValueError, KeyError) as e:
        if _invalid_grant(e):
            if paused(conn, now) != "signin":
                set_pause(conn, "signin")
                alert("Tsenta sign-in expired", "Submitting is paused. On your computer, run tools/watcher/tsenta_login.py, "
                                                "then set TSENTA_TOKENS on your host again.")
            log.warning("Tsenta refresh refused: a new sign-in is needed")
            return False
        n = int(db.kv_get(conn, FAIL_KEY) or 0) + 1
        db.kv_set(conn, FAIL_KEY, str(n))
        what = f"HTTP {e.status}" if isinstance(e, TsentaError) else type(e).__name__
        log.warning("Tsenta refresh failed (%s), %d in a row", what, n)
        if n == ALERT_AFTER:
            alert("Tsenta refresh failing", f"The hourly Tsenta token refresh has failed {n} times in a row ({what}). "
                                            "It keeps retrying every hour.")
        return False
    db.kv_set(conn, FAIL_KEY, "0")
    clear_pause(conn, "signin")
    log.info("Tsenta token refreshed")
    return True
