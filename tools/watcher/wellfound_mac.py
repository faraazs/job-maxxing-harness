"""Read Wellfound's remote job listings from the Mac and hand the jobs to the watcher.

Wellfound guards its pages with DataDome, which turns away server addresses and scripted HTTP clients, so this drives
the Mac's own Google Chrome (Playwright, channel "chrome", signed out, a profile of its own) from home. It opens the
listing page of each lane title (feeds.wellfound_roles in the watcher config), takes the jobs the page carries
(id, title, company, size, pay, location, date) and PUTs them to /v1/feeds/wellfound. The watcher prechecks them, reads
each kept job's text through Tsenta and judges it like a feed job (watcher/wellfound.py). It never opens a job page,
never signs in and never applies. One page every 8 to 15 s; a DataDome challenge ends the run and is reported.

Runs while the Mac is awake, every 3 hours (schedule it with launchd or cron).

  set -a && . ~/.config/job-watcher/watcher.env && set +a && python3 tools/watcher/wellfound_mac.py
Needs: python3 -m pip install playwright  (uses the installed Chrome; no browser download).
"""
import json
import os
import random
import re
import sys
import time
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from watcher.config import load_config  # noqa: E402

URL = os.environ.get("WATCHER_URL", "").rstrip("/")  # your watcher's address, set by the setup skill
PROFILE = Path.home() / ".config" / "job-watcher" / "wellfound-chrome"
SITE = "https://wellfound.com"
CHUNK = 300  # the watcher takes at most this many jobs per upload (watcher/wellfound.py MAX_UPLOAD)
_JOB_HREF = re.compile(r"/jobs/(\d{4,12})-([\w-]+)")


def listing_path(role):
    """The page for a feeds.wellfound_roles entry: a remote role page, a role in a city ("ai-engineer/new-york"), or
    the general remote list ("remote")."""
    if role == "remote":
        return "/remote"
    return f"/role/l/{role}" if "/" in role else f"/role/r/{role}"


def _json_val(v):
    if isinstance(v, dict) and v.get("type") == "json":
        return v.get("json")
    return v


def jobs_from_next_data(data):
    """Jobs from a listing page's __NEXT_DATA__ (its Apollo cache): each company entry that lists job refs."""
    cache = None
    stack = [data]
    while stack and cache is None:
        x = stack.pop()
        if isinstance(x, dict):
            if "apolloState" in x and isinstance(x["apolloState"], dict):
                cache = x["apolloState"].get("data") or x["apolloState"]
                break
            stack.extend(x.values())
        elif isinstance(x, list):
            stack.extend(x)
    if not cache:
        return []
    out = []
    for entry in cache.values():
        if not isinstance(entry, dict):
            continue
        refs = entry.get("highlightedJobListings") or entry.get("jobListings")
        if not isinstance(refs, list) or not entry.get("name"):
            continue
        for ref in refs:
            j = cache.get(ref.get("__ref")) if isinstance(ref, dict) and "__ref" in ref else ref
            if not isinstance(j, dict) or not j.get("id") or not j.get("title") or not j.get("slug"):
                continue
            # a remote-only job can leave locationNames empty and name its countries here instead
            locs = _json_val(j.get("locationNames")) or _json_val(j.get("acceptedRemoteLocationNames")) or []
            started = j.get("liveStartAt") or j.get("createdAt")
            date = None
            if isinstance(started, (int, float)):
                date = datetime.fromtimestamp(started, timezone.utc).date().isoformat()
            elif isinstance(started, str):
                date = started[:10]
            out.append({"id": str(j["id"]), "slug": str(j["slug"]), "title": j["title"], "company": entry["name"],
                        "size": str(entry.get("companySize") or ""), "remote": bool(j.get("remote")),
                        "location": ", ".join(locs) if isinstance(locs, list) else str(locs),
                        "pay": str(j.get("compensation") or "").split("•")[0].strip(), "date": date})
    return out


def collect(page, roles, gap=(8, 15)):
    """(jobs, stats, error). Stops at the first challenge page."""
    jobs, stats, error, seen = [], Counter(), None, set()
    for i, role in enumerate(roles):
        if i:
            time.sleep(random.uniform(*gap))
        resp = page.goto(SITE + listing_path(role), wait_until="domcontentloaded", timeout=45000)
        stats["pages"] += 1
        status = resp.status if resp else 0
        html = page.content()
        if status in (403, 429) or "captcha-delivery.com" in html or "geo.captcha" in html:
            error = f"DataDome challenge on {role} (HTTP {status})"
            stats["blocked"] += 1
            break
        if urlsplit(page.url).path.rstrip("/") != listing_path(role):
            # Wellfound sends a role it has no page for to the general remote list
            stats["redirected"] += 1
            stats[f"redirected:{role}"] = 1
            continue
        found = []
        raw = page.evaluate("() => { const e = document.getElementById('__NEXT_DATA__'); return e ? e.textContent : null }")
        if raw:
            try:
                found = jobs_from_next_data(json.loads(raw))
            except ValueError:
                found = []
        if not found:
            stats["no_next_data"] += 1
        for j in found:
            if j["id"] not in seen:
                seen.add(j["id"])
                jobs.append(j)
        stats[f"read:{role}"] = len(found)
    stats["jobs"] = len(jobs)
    return jobs, dict(stats), error


def put(jobs, stats, error, token):
    body = json.dumps({"jobs": jobs, "stats": stats, "error": error}).encode()
    req = urllib.request.Request(URL + "/v1/feeds/wellfound", data=body, method="PUT",
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())


def main():
    from playwright.sync_api import sync_playwright
    token = os.environ["WATCHER_API_TOKEN"]
    roles = (load_config(env={}).feeds or {}).get("wellfound_roles") or []
    PROFILE.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(str(PROFILE), channel="chrome", headless=False,
                                                   viewport={"width": 1280, "height": 900})
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            jobs, stats, error = collect(page, roles)
        finally:
            ctx.close()
    res = [put(jobs[i:i + CHUNK], stats if i == 0 else {}, error, token) for i in range(0, max(len(jobs), 1), CHUNK)]
    print(json.dumps({"sent": len(jobs), "error": error, "watcher": res}))


if __name__ == "__main__":
    main()
