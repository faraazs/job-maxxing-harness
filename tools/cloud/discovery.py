"""Helper for the discovery routine (tools/cloud/discovery-prompt.md).

  python3 tools/cloud/discovery.py targets            the titles, places, reach list, time zone and local time
  python3 tools/cloud/discovery.py known              prints {"total": n, "boards": ["ats/slug", ...]}: boards earlier runs sent
  python3 tools/cloud/discovery.py put < found.json   {"boards": [{"url" or "ats"+"slug", "company", "source", "size"}]}:
                                                      turns job links into boards, PUTs them, prints the watcher's counts
  python3 tools/cloud/discovery.py status             the watcher's discovery counts (no board list)

A "url" is any Greenhouse, Ashby, Lever or Workable job or board link; the board is read from it the way the watcher
reads feed links (watcher/feeds.py), so a slug is never guessed from a company name. Auth: on a claude.ai routine the
environment's network secret adds the batch token for the watcher host; elsewhere set BATCH_API_TOKEN.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from watcher.feeds import board_from_url  # noqa: E402

BASE = os.environ.get("WATCHER_URL", "").rstrip("/")  # your watcher's address, set by the setup skill
# A board's own page, without a job id: jobs.ashbyhq.com/acme, boards.greenhouse.io/acme, jobs.lever.co/acme,
# apply.workable.com/acme
_BOARD_PAGE = (
    ("greenhouse", re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?!embed\b)([\w.-]+)/?(?:[?#]|$)", re.I)),
    ("greenhouse", re.compile(r"boards-api\.greenhouse\.io/v1/boards/([\w.-]+)", re.I)),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([^/?#]+)/?(?:[?#]|$)", re.I)),
    ("lever", re.compile(r"(?<!eu\.)jobs\.lever\.co/([^/?#]+)/?(?:[?#]|$)", re.I)),
    ("workable", re.compile(r"apply\.workable\.com/(?!j/|api/)([^/?#]+)/?(?:[?#]|$)", re.I)),
)


def board_of(item):
    """(ats, slug) for one found item, or None."""
    if isinstance(item.get("ats"), str) and isinstance(item.get("slug"), str):
        return item["ats"].strip().lower(), item["slug"].strip()
    url = item.get("url") if isinstance(item.get("url"), str) else ""
    b = board_from_url(url)
    if b:
        return b.ats, b.slug
    for ats, rx in _BOARD_PAGE:
        m = rx.search(url)
        if m and m.group(1).lower() not in ("embed", "j", "jobs", "api"):
            slug = m.group(1)
            return ats, slug.lower() if ats in ("greenhouse", "lever", "workable") else slug
    return None


def to_boards(payload):
    """(boards for the watcher, items that held no board link)."""
    items = payload.get("boards") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise ValueError('expected {"boards": [...]}')
    out, bad, seen = [], 0, set()
    for it in items:
        b = board_of(it) if isinstance(it, dict) else None
        if not b:
            bad += 1
            continue
        if (b[0], b[1].lower()) in seen:
            continue
        seen.add((b[0], b[1].lower()))
        row = {"ats": b[0], "slug": b[1]}
        for k in ("company", "source", "size"):
            if isinstance(it.get(k), str) and it[k].strip():
                row[k] = it[k].strip()
        out.append(row)
    return out, bad


def call(method, path, body=None, opener=urllib.request.urlopen):
    headers = {"Content-Type": "application/json"} if body is not None else {}
    if os.environ.get("BATCH_API_TOKEN"):  # outside a claude.ai routine, which adds the token itself
        headers["Authorization"] = "Bearer " + os.environ["BATCH_API_TOKEN"]
    req = urllib.request.Request(BASE + path, data=body, method=method, headers=headers)
    with opener(req, timeout=60) as r:
        data = r.read()
    return json.loads(data) if data else None


def _why(e):
    return f"HTTP {e.code}" if isinstance(e, urllib.error.HTTPError) else type(e).__name__


def targets():
    """What the user wants, from the watcher's settings: role titles, places, reach-list names, the time zone
    and the time there now. No personal data: titles and city names only."""
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root))
    from watcher import places
    from watcher.config import load_config
    cfg = load_config(env={})
    titles = [t.strip() for t in (cfg.feeds or {}).get("tsenta_search", "").split("|") if t.strip()]
    where = ["remote in the US" if k == "remote" else places.LINES.get(k, k).replace(" (relocating)", "")
             for k in cfg.enabled_locations]
    return {"titles": titles, "places": where, "reach": [r.get("name") for r in cfg.reach or []], "tz": cfg.tz,
            "now": f"{datetime.now(ZoneInfo(cfg.tz)):%Y-%m-%d %H:%M %Z %A}"}


def main(argv, stdin=sys.stdin, out=sys.stdout, err=sys.stderr, call=call):
    if argv == ["targets"]:
        json.dump(targets(), out)
        out.write("\n")
        return 0
    if argv in (["known"], ["status"]):
        try:
            res = call("GET", "/v1/boards/discovered")
        except (urllib.error.URLError, OSError, ValueError) as e:
            print(f"{argv[0]}: watcher unavailable ({_why(e)})", file=err)
            return 1
        if argv == ["status"]:
            res = {k: v for k, v in res.items() if k != "boards"}
        else:
            res = {"total": len(res.get("boards") or []), "boards": res.get("boards") or []}
        json.dump(res, out)
        out.write("\n")
        return 0
    if argv == ["put"]:
        try:
            boards, bad = to_boards(json.load(stdin))
        except ValueError as e:
            print(f"put: {e}", file=err)
            return 2
        sent = {"added": 0, "already_active": 0, "already_in_pool": 0, "already_discovered": 0, "invalid": 0}
        for i in range(0, len(boards), 400):
            try:
                res = call("PUT", "/v1/boards/discovered", json.dumps({"boards": boards[i:i + 400]}).encode())
            except (urllib.error.URLError, OSError, ValueError) as e:
                print(f"put: watcher unavailable ({_why(e)}) after {i} boards", file=err)
                return 1
            for k in sent:
                sent[k] += int(res.get(k) or 0)
        json.dump(dict(sent, boards=len(boards), no_board_link=bad), out)
        out.write("\n")
        return 0
    print(__doc__, file=err)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
