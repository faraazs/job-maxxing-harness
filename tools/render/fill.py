#!/usr/bin/env python3
"""Fill the page in one pass: add as many ranked candidate bullets as keep the résumé to 1 page at the floor.

Usage: python3 tools/render/fill.py <application-folder>

resume.yaml may carry, per role, a `candidates:` list of extra bullets ranked best first (job mode only).
The candidates are merged in role order, then rank order within each role, and the longest prefix that still
fits on 1 page at 10.5pt and 0.5in is appended to the bullets. Every `candidates` key is removed, resume.yaml is
rewritten, build.py runs, and the script prints `ADDED n` and one `LEFT OUT: <text>` line per candidate left
out (copy those into notes.md's trims). If the required bullets alone overflow, nothing is added and build.py's
trim takes over.
"""
import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build  # noqa: E402

FLOOR = build.STEPS[-1]  # (10.5, 0.5)


def _with_prefix(doc, merged, k):
    d = copy.deepcopy(doc)
    for r in d["experience"]:
        r.pop("candidates", None)
    for ri, text in merged[:k]:
        d["experience"][ri]["bullets"].append(text)
    return d


def fill(doc, pages, scores=None):
    """Return (doc with the chosen candidates appended and no `candidates` keys, texts left out).

    scores ({candidate text: score}) merges the best candidates of any role first. Without it the newest role's
    candidates all go in before an older role gets one."""
    merged = [(ri, c) for ri, r in enumerate(doc["experience"]) for c in (r.get("candidates") or [])]
    if scores:
        merged.sort(key=lambda m: -scores.get(build.bullet_text(m[1]), 0))  # stable: ties keep role order
    fits = lambda k: pages(_with_prefix(doc, merged, k)) == 1
    if not merged or not fits(0):
        return _with_prefix(doc, merged, 0), [c for _, c in merged]
    lo, step = 0, 1  # lo always fits
    while True:
        hi = min(lo + step, len(merged))
        if not fits(hi):
            break
        lo = hi
        if lo == len(merged):
            return _with_prefix(doc, merged, lo), []
        step *= 2
    while hi - lo > 1:  # lo fits, hi doesn't
        mid = (lo + hi) // 2
        lo, hi = (mid, hi) if fits(mid) else (lo, mid)
    return _with_prefix(doc, merged, lo), [c for _, c in merged[lo:]]


def render_pages(doc):
    """Pages at the floor (10.5pt, 0.5in), rendered with the real template and Chrome."""
    base = json.loads(build.BASE_PROFILE.read_text())
    pi = base["personalInformation"]
    with tempfile.TemporaryDirectory() as tmp:
        html, pdf = Path(tmp) / "r.html", Path(tmp) / "r.pdf"
        html.write_text(build.render_html(doc, pi, *FLOOR, base.get("workAuthorization")))
        build.print_pdf(html, pdf)
        return build.page_count(pdf)


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    folder = Path(sys.argv[1]).resolve()
    yml = folder / "resume.yaml"
    doc = yaml.safe_load(yml.read_text())
    for m in build.repair_bullets(doc):
        print(m)
    out, left = fill(doc, render_pages)
    yml.write_text(yaml.safe_dump(out, sort_keys=False, allow_unicode=True, width=1000))
    added = sum(len(r.get("candidates") or []) for r in doc["experience"]) - len(left)
    print(f"ADDED {added}")
    for t in left:
        print(f"LEFT OUT: {build.bullet_text(t)}")
    sys.stdout.flush()
    sys.exit(subprocess.run([sys.executable, str(HERE / "build.py"), str(folder)]).returncode)


if __name__ == "__main__":
    main()
