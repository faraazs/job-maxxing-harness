#!/usr/bin/env python3
"""Render a résumé YAML to HTML and a one-page PDF, and (job mode) write the Tsenta profile.json.

Usage:
  python3 tools/render/build.py <application-folder>      # reads <folder>/resume.yaml
  python3 tools/render/build.py <path/to/A-implementation.yaml>   # base mode: writes .html/.pdf next to it

What it does, in order:
  1. Renders with Arial at 11pt / 0.6in margins, then steps down to 10.5pt / 0.5in if needed.
  2. If still over one page, trims the lowest-value bullet (last non-`keep` bullet of the role with the
     most bullets; ties go to the older role), never a role's last bullet, and re-renders.
     Trimmed bullets are removed from the YAML file too, so the YAML always matches the PDF.
     Each PDF's file details name the candidate as author and leave out Chrome's Creator label.
  3. Exits 1 unless `pdfinfo` reports exactly one page.
  4. Job mode only: writes profile.json from resumes/base/tsenta-profile.json + the YAML
     (same keys and ids as the base; never adds keys).

Needs: python3 with jinja2 + pyyaml, Chrome or Chromium (CHROME_BIN overrides), pdfinfo. Runs unattended.
"""
import copy, json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent.parent
sys.path.insert(0, str(PROJECT))
from watcher import places  # noqa: E402

BASE_PROFILE = PROJECT / "resumes" / "base" / "tsenta-profile.json"
ROLE_BULLETS = PROJECT / "profile" / "role-bullets.yaml"
MAC_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
LINUX_CHROMES = ["chromium", "chromium-browser", "google-chrome", "google-chrome-stable"]


def find_chrome():
    """CHROME_BIN wins, then CHROME_PATH (set by Claude's cloud image), then the macOS app,
    then the first Chromium/Chrome on PATH."""
    for var in ("CHROME_BIN", "CHROME_PATH"):
        env = os.environ.get(var)
        if env and Path(env).exists():
            return env
    if Path(MAC_CHROME).exists():
        return MAC_CHROME
    for name in LINUX_CHROMES:
        hit = shutil.which(name)
        if hit:
            return hit
    die("no Chrome or Chromium found (set CHROME_BIN)")


def chrome_flags():
    flags = ["--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
             "--no-pdf-header-footer"]
    if os.geteuid() == 0:  # cloud containers run as root; Chrome refuses to start sandboxed as root
        flags.append("--no-sandbox")
    return flags
STEPS = [(11.0, 0.6), (11.0, 0.5), (10.75, 0.5), (10.5, 0.5)]  # never below 10.5pt
CITY_LINES = places.IN_PERSON_LINES  # location lines where the in-person answer is yes


def die(msg):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def bullet_text(b):
    return b["text"] if isinstance(b, dict) else str(b)


def fmt_phone(p):
    d = re.sub(r"\D", "", p or "")
    if len(d) == 11 and d.startswith("1"):
        d = d[1:]
    return f"({d[:3]}) {d[3:6]}-{d[6:]}" if len(d) == 10 else (p or "")


def contact_line(pi, location_line, work_auth=None):
    parts = [location_line, fmt_phone(pi.get("phone")), pi.get("email")]
    for k in ("linkedinUrl", "githubUrl", "website"):
        v = (pi.get(k) or "").strip()
        if v:
            parts.append(re.sub(r"^https?://(www\.)?", "", v).rstrip("/"))
    # Recruiters often ask about work authorization, so a US citizen's contact line says so.
    if (work_auth or {}).get("visaType") == "US Citizen":
        parts.append("U.S. citizen")
    return [p for p in parts if p]


def repair_bullets(doc):
    """A bullet with an unquoted ': ' parses as a one-key mapping. Turn it back into its text and say so."""
    msgs = []
    for r in doc.get("experience") or []:
        for field in ("bullets", "candidates"):
            items = r.get(field) or []
            for i, b in enumerate(items):
                if isinstance(b, dict) and len(b) == 1 and "text" not in b:
                    (k, v), = b.items()
                    if isinstance(k, str) and isinstance(v, str):
                        items[i] = f"{k}: {v}"
                        msgs.append(f"REPAIRED: an unquoted ': ' in a {r.get('company')} {field[:-1]}; quote bullets that contain a colon")
    return msgs


def validate(doc, job_mode):
    for k in ("location_line", "experience", "skills", "education"):
        if not doc.get(k):
            die(f"resume.yaml is missing '{k}'")
    for r in doc["experience"]:
        for k in ("company", "title", "dates"):
            if not r.get(k):
                die(f"an experience entry is missing '{k}': {r}")
        if not r.get("bullets"):
            die(f"role '{r['company']}' has no bullets; every role keeps at least one")
        if r.get("candidates") is not None:
            if not job_mode:
                die(f"role '{r['company']}' has candidates; base résumés list their bullets directly")
            if not isinstance(r["candidates"], list):
                die(f"role '{r['company']}': candidates must be a list")
    if job_mode:
        meta = doc.get("meta") or {}
        if meta.get("salary_max") in (None, "") and not meta.get("no_posted_range"):
            die("job mode needs meta.salary_max (the posting's top number), or meta.no_posted_range: true")
        if meta.get("work_mode") not in ("remote", "hybrid", "onsite"):
            die("meta.work_mode must be remote, hybrid or onsite")


def render_html(doc, pi, font_pt, margin_in, work_auth=None):
    env = Environment(loader=FileSystemLoader(str(HERE)), undefined=StrictUndefined, autoescape=True)
    tpl = env.get_template("template.html.j2")
    exp = [dict(company=r["company"], title=r["title"], dates=r["dates"],
                bullets=[bullet_text(b) for b in r["bullets"]]) for r in doc["experience"]]
    return tpl.render(
        name=f"{pi['firstName']} {pi['lastName']}",
        contact=contact_line(pi, doc["location_line"], work_auth),
        experience=exp, skills=doc["skills"], education=doc["education"],
        font_pt=font_pt, margin_in=margin_in,
    )


CREATOR = re.compile(rb"/Creator \((?:\\.|[^\\()])*\)", re.S)


def clean_pdf_info(pdf_path, author):
    """Drop Chrome's Creator label (its whole user agent, "HeadlessChrome" included) and set the author.
    The author takes the Creator's place, padded to the same length, so no byte offset in the file moves.
    Returns False when there was no Creator to drop."""
    data = pdf_path.read_bytes()
    m = CREATOR.search(data)
    if not m:
        return False
    room = len(m.group(0))
    if author.isascii():
        value = b"(" + re.sub(rb"([\\()])", rb"\\\1", author.encode()) + b")"
    else:
        value = b"<FEFF" + author.encode("utf-16-be").hex().upper().encode() + b">"
    entry = b"/Author " + value
    if len(entry) > room:  # a very long name: a blank Creator matters more than the author
        entry = b""
    pdf_path.write_bytes(data[:m.start()] + entry.ljust(room) + data[m.end():])
    return True


def print_pdf(html_path, pdf_path, author=""):
    with tempfile.TemporaryDirectory() as prof:
        cmd = [find_chrome(), *chrome_flags(), f"--user-data-dir={prof}", f"--print-to-pdf={pdf_path}",
               html_path.resolve().as_uri()]
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90, check=False)
        except subprocess.TimeoutExpired:
            die("Chrome timed out after 90s")
    if not pdf_path.exists():
        die("Chrome did not write the PDF")
    if author and not clean_pdf_info(pdf_path, author):
        print("WARNING: no Creator label found in the PDF; check its file details with pdfinfo", file=sys.stderr)


def page_count(pdf_path):
    if shutil.which("pdfinfo") is None:
        die("pdfinfo not found")
    out = subprocess.run(["pdfinfo", str(pdf_path)], capture_output=True, text=True, timeout=30).stdout
    m = re.search(r"^Pages:\s+(\d+)", out, re.M)
    return int(m.group(1)) if m else -1


def role_bullets(path=None, lane=None):
    """{company: (min, max)} from profile/role-bullets.yaml, in file order; max is None when not set. {} without the file.
    A role's `lanes:` entry for this lane replaces its usual min and max."""
    path = Path(path or ROLE_BULLETS)
    if not path.exists():
        return {}
    rows = (yaml.safe_load(path.read_text()) or {}).get("roles") or []
    out = {}
    for r in rows:
        n = {**r, **((r.get("lanes") or {}).get(lane) or {})}
        out[r["company"]] = (int(n.get("min") or 0), int(n["max"]) if n.get("max") else None)
    return out


def trim_one(doc, limits=None):
    """Remove the lowest-value bullet. Returns its text, or None if nothing can go.
    A role at its min (role_bullets) gives one up only when no other role can."""
    limits = role_bullets(lane=(doc.get("meta") or {}).get("lane")) if limits is None else limits
    return _trim(doc, limits) or (_trim(doc, {}) if limits else None)


def _trim(doc, limits):
    best = None
    for i, r in enumerate(doc["experience"]):
        removable = [j for j, b in enumerate(r["bullets"]) if not (isinstance(b, dict) and b.get("keep"))]
        if len(r["bullets"]) <= max(1, limits.get(r["company"], (0, None))[0]) or not removable:
            continue
        key = (len(r["bullets"]), i)  # most bullets first, then the older role
        if best is None or key > best[0]:
            best = (key, i, removable[-1])
    if best is None:
        return None
    _, i, j = best
    return bullet_text(doc["experience"][i]["bullets"].pop(j))


def build_profile(doc, base):
    prof = copy.deepcopy(base)
    meta = doc.get("meta") or {}
    prof["personalInformation"]["summary"] = ""  # no summary on the résumé, so none on the Tsenta profile
    by_company = {r["company"]: r for r in doc["experience"]}
    for we in prof["workExperience"]:
        r = by_company.get(we["company"])
        if r is None:
            die(f"profile: role '{we['company']}' from the Tsenta base is missing from resume.yaml")
        we["responsibilities"] = [bullet_text(b) for b in r["bullets"]]
    # Skills: exactly the résumé's skills, filed under the base categories (same ids, names, order).
    items = [it for s in doc["skills"] for it in s["items"]]
    cats = prof["skillCategories"]
    home = {}
    for c in base["skillCategories"]:
        for sk in c["skills"]:
            home.setdefault(sk.lower(), c["id"])
    for c in cats:
        c["skills"] = []
    fallback = next((c for c in cats if c["id"] == "tools-software"), cats[-1])
    for it in items:
        cid = home.get(it.lower())
        tgt = next((c for c in cats if c["id"] == cid), fallback)
        if it not in tgt["skills"]:
            tgt["skills"].append(it)
    wp = prof["workPreferences"]
    sal = meta.get("salary_max")
    wp["expectedAnnualSalary"] = "" if sal in (None, "") else str(int(float(str(sal).replace(",", ""))))
    wp["canRelocate"] = True
    if meta.get("work_mode") in ("hybrid", "onsite") and doc["location_line"] in CITY_LINES:
        wp["canWorkInPerson"] = True
    # Current location stays home on every form; personalInformation address fields are untouched.
    return prof


def same_keys(a, b, path="$"):
    if isinstance(a, dict) != isinstance(b, dict):
        return [path]
    if isinstance(a, dict):
        diffs = [f"{path}.{k}" for k in set(a) ^ set(b)]
        for k in set(a) & set(b):
            diffs += same_keys(a[k], b[k], f"{path}.{k}")
        return diffs
    return []


def main():
    if len(sys.argv) != 2:
        die(__doc__)
    target = Path(sys.argv[1]).resolve()
    if target.is_dir():
        yml, job_mode = target / "resume.yaml", True
        html_path, pdf_path = target / "resume.html", target / "resume.pdf"
    else:
        yml, job_mode = target, False
        html_path, pdf_path = target.with_suffix(".html"), target.with_suffix(".pdf")
    if not yml.exists():
        die(f"{yml} not found")
    doc = yaml.safe_load(yml.read_text())
    repairs = repair_bullets(doc)
    if doc.pop("summary", None) is not None:  # résumés have no summary or headline (2026-11-26)
        repairs.append("REPAIRED: dropped the summary; résumés have none")
    for m in repairs:
        print(m)
    validate(doc, job_mode)
    base = json.loads(BASE_PROFILE.read_text())
    pi = base["personalInformation"]

    trimmed, pages, step = [], -1, 0
    while True:
        font_pt, margin_in = STEPS[min(step, len(STEPS) - 1)]
        html_path.write_text(render_html(doc, pi, font_pt, margin_in, base.get("workAuthorization")))
        if pdf_path.exists():
            pdf_path.unlink()
        print_pdf(html_path, pdf_path, author=f"{pi['firstName']} {pi['lastName']}")
        pages = page_count(pdf_path)
        if pages == 1:
            break
        if step < len(STEPS) - 1:
            step += 1
            continue
        cut = trim_one(doc)
        if cut is None:
            die(f"still {pages} pages at 10.5pt with one bullet per role; shorten bullets by hand")
        trimmed.append(cut)

    if trimmed or repairs:
        yml.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=1000))
    print(f"OK pages=1 font={font_pt}pt margin={margin_in}in -> {pdf_path}")
    for t in trimmed:
        print(f"TRIMMED: {t}")

    if job_mode:
        prof = build_profile(doc, base)
        diffs = same_keys(base, prof)
        if diffs:
            die(f"profile.json keys differ from the Tsenta base: {diffs}")
        (target / "profile.json").write_text(json.dumps(prof, indent=2, ensure_ascii=False))
        print(f"OK profile.json expectedAnnualSalary={prof['workPreferences']['expectedAnnualSalary']!r}")


if __name__ == "__main__":
    main()
