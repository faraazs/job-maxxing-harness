#!/usr/bin/env python3
"""Copy shadow résumés from the watcher service into applications/watcher/<slug>/ (git-ignored), on the Mac.

Usage: python3 tools/tailor/pull.py <slug> | --today

Reads WATCHER_API_TOKEN from ~/.config/job-watcher/watcher.env and never prints it.
"""
import os
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent.parent))
import client  # noqa: E402
from watcher.keys import SLUG_RE  # noqa: E402

FILES = ("resume.pdf", "resume.yaml", "profile.json", "notes.md", "cover-letter.txt", "intro-message.txt", "check.txt")


def _get(url, token):
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def pull(base, token, dest_root, slugs=None, hours=24):
    """Fetch the files of the given slugs (default: everything finished in the last `hours`). Returns slugs written."""
    import json
    rows = json.loads(_get(f"{base}/v1/applications?hours={hours}", token))
    wanted = [r for r in rows if slugs is None or r["slug"] in slugs]
    done = []
    for r in wanted:
        if not SLUG_RE.match(r["slug"]):
            continue
        d = Path(dest_root) / r["slug"]
        d.mkdir(parents=True, exist_ok=True)
        for name in r["files"]:
            if name in FILES:
                (d / name).write_bytes(_get(f"{base}/v1/applications/{r['slug']}/{name}", token))
        done.append(r["slug"])
    return done


def _token():
    f = Path(os.path.expanduser("~/.config/job-watcher/watcher.env"))
    for line in f.read_text().splitlines():
        if line.startswith("WATCHER_API_TOKEN="):
            return line.split("=", 1)[1].strip().strip("\"'")  # the env file may quote values, as a shell allows
    sys.exit("WATCHER_API_TOKEN not found in ~/.config/job-watcher/watcher.env")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    arg = sys.argv[1]
    got = pull(client.BASE, _token(), HERE.parent.parent / "applications" / "watcher",
               None if arg == "--today" else [arg], hours=24 if arg == "--today" else 24 * 30)
    print("\n".join(got) if got else "nothing to pull")
