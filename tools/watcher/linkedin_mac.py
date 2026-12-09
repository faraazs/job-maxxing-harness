"""Read LinkedIn's public job search from the Mac and hand the jobs to the watcher.

LinkedIn turns most cloud hosts away (429), so this runs on a Mac every hour (schedule it with launchd or cron;
setup asks). It searches the lane titles in the watcher config (feeds.linkedin_queries),
remote and all-US, reads the job page of each new card whose title and location pass the watcher's precheck, and PUTs
them to /v1/feeds/linkedin, where the watcher routes and judges them like its own feed (watcher/linkedin.py).
One request every 4 s; a 429, 999 or 403 ends the run and is reported. Job pages already read are remembered in
~/.config/job-watcher/linkedin-seen.json (90 days).

  set -a && . ~/.config/job-watcher/watcher.env && set +a && python3 tools/watcher/linkedin_mac.py
"""
import json
import os
import sys
import time
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from watcher import feeds, linkedin  # noqa: E402
from watcher.config import load_config  # noqa: E402
from watcher.master import master_flags  # noqa: E402

URL = os.environ.get("WATCHER_URL", "").rstrip("/")  # your watcher's address, set by the setup skill
# v2 (2026-11-28): the v1 file holds jobs read from the guest API fragment, which never carried the apply link.
SEEN = Path.home() / ".config" / "job-watcher" / "linkedin-seen-v2.json"
KEEP_DAYS = 90
CHUNK = 25


def load_seen(path=SEEN, now=None):
    now = now or time.time()
    try:
        d = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in d.items() if now - v < KEEP_DAYS * 86400}


def save_seen(seen, path=SEEN):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(seen))
    tmp.replace(path)


def collect(cfg, flags, queries, seen, get=linkedin.get_text, window_s=86400, pages=2, now=None):
    """(jobs, stats, error). Stops at the first refusal and returns what it has."""
    now = now or time.time()
    jobs, stats, error = [], Counter(), None
    try:
        for query in queries:
            for remote in (True, False):
                for page in range(pages):
                    status, body = linkedin._get(get, linkedin.search_url(query, remote, page * 10, window_s))
                    stats["searches"] += 1
                    if status != 200 or not body:
                        stats[f"search_status_{status}"] += 1
                        break
                    cards = linkedin.parse_search(body)
                    stats["read"] += len(cards)
                    for c in cards:
                        if c["id"] in seen:
                            stats["seen_before"] += 1
                            continue
                        p = linkedin.card_posting(c, remote)
                        if feeds._reach_company(p.company, cfg):
                            stats["reach_company"] += 1
                            continue
                        if not feeds.precheck(p.title, p.location, p.workplace, cfg, flags):
                            stats["filtered"] += 1
                            continue
                        st, page_body = linkedin._get(get, linkedin.JOB + c["id"])
                        stats["job_pages"] += 1
                        if st != 200 or not page_body:
                            stats[f"job_status_{st}"] += 1
                            continue
                        seen[c["id"]] = now
                        text, link = linkedin.parse_job(page_body)
                        jobs.append({**c, "remote": remote, "link": link, "text": text})
                    if len(cards) < 10:
                        break
    except linkedin.Blocked as e:
        error = str(e)
    return jobs, stats, error


def put(jobs, stats, error, token, url=URL):
    out = []
    chunks = [jobs[i:i + CHUNK] for i in range(0, len(jobs), CHUNK)] or [[]]
    for i, chunk in enumerate(chunks):
        last = i == len(chunks) - 1
        body = json.dumps({"jobs": chunk, "stats": dict(stats) if last else {}, "error": error if last else None}).encode()
        req = urllib.request.Request(url + "/v1/feeds/linkedin", data=body, method="PUT",
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as r:
            out.append(json.loads(r.read()))
    return out


def main():
    token = os.environ.get("WATCHER_API_TOKEN")
    if not token:
        sys.exit("WATCHER_API_TOKEN is not set (source ~/.config/job-watcher/watcher.env)")
    cfg = load_config(env={})
    fc = cfg.feeds or {}
    flags = master_flags(ROOT / "profile" / "master-resume.md")
    seen = load_seen()
    jobs, stats, error = collect(cfg, flags, fc.get("linkedin_queries") or [], seen,
                                 window_s=int(fc.get("linkedin_window_s", 86400)), pages=int(fc.get("linkedin_pages", 2)))
    save_seen(seen)
    res = put(jobs, stats, error, token)
    print(datetime.now(timezone.utc).isoformat(timespec="seconds"), json.dumps({"mac": dict(stats), "error": error,
                                                                                "watcher": res[-1] if res else None}))


if __name__ == "__main__":
    main()
