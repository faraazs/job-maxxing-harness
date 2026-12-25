#!/usr/bin/env python3
"""Check an application folder (or a base résumé YAML) against the hard rules. Run it last.

Usage:
  python3 tools/render/check.py <application-folder> [--expect-location "New York, NY (relocating)"] [--skip-letter]
  python3 tools/render/check.py resumes/base/A-implementation.yaml          # base mode

Checks: one page; font >= 10.5pt; every master-résumé role present with exact employer, title and
dates; degree exact; every number traces to the master résumé's fact lines; no unapproved tool
names; no bullet-examples.md text (shingle overlap, never printed); location line; profile.json
(same keys and ids as the Tsenta base, salary = posting max, bullets = résumé bullets); cover letter
lint; notes.md sections. Exit 1 on any FAIL.
"""
import json, os, re, subprocess, sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent.parent
MASTER = PROJECT / "profile" / "master-resume.md"
# Read only to detect copying; never printed. CHECK_EXAMPLES_PATH points tests at a fixture.
EXAMPLES = Path(os.environ.get("CHECK_EXAMPLES_PATH") or PROJECT / "profile" / "bullet-examples.md")
BASE_PROFILE = PROJECT / "resumes" / "base" / "tsenta-profile.json"
sys.path.insert(0, str(PROJECT / ".claude" / "skills" / "writing-rules"))
from lint import lint  # noqa: E402
sys.path.insert(0, str(PROJECT))
from watcher.salary import salary_answer  # noqa: E402

from watcher import places  # noqa: E402

CITY_LINES = {k: v for k, v in places.LINES.items() if k != places.HOME}
CITY_PATTERNS = [(k, places.CITIES[k]) for k in CITY_LINES]
# Tools on the Tsenta profile that the master's roles don't back, and claims the user hasn't confirmed: a
# résumé that names one fails the check. Fill these in for your own master; empty means no such list.
TSENTA_ONLY_TOOLS = []
DIRECT_CLAIMS_UNCONFIRMED = []
POSTING_TOOLS = ["S3", "Salesforce", "HubSpot", "Clay", "Snowflake", "BigQuery", "Looker", "LookML", "Tableau", "dbt",
                 "Fivetran", "Airbyte", "Kubernetes", "Terraform", "AWS", "GCP", "Azure", "Spark", "Databricks",
                 "Kafka", "Jira", "Gong", "Outreach", "Segment", "LangChain", "LangGraph", "RAG", "pgvector",
                 "Java", "Ruby", "Golang", "C#", "React", "Vue", "Okta", "Zapier", "n8n", "Workato", "REST",
                 "webhooks", "Postman", "JSON", "GraphQL", "Retool", "Marketo", "Census", "Hightouch", "Redshift"]

results = []


def report(status, name, detail=""):
    results.append(status)
    print(f"{status:4} {name}" + (f": {detail}" if detail else ""))


def norm(s):
    return re.sub(r"\s+", " ", s.replace("–", "-").replace("—", "-")).strip()


def education_lines(text):
    """The lines of the master's ## Education section that name a school: "School · Degree · Dates"."""
    m = re.search(r"^## Education\s*$(.*?)(?=^## |\Z)", text, re.M | re.S)
    return [l.strip() for l in (m.group(1) if m else "").splitlines() if l.count(" · ") >= 2 and not l.startswith("-")]


def master_facts(path=None):
    text = Path(path or MASTER).read_text()
    roles = []
    for m in re.finditer(r"^### (.+?) · (.+?) · (.+?)\s*$", text, re.M):
        roles.append((m.group(1).strip(), m.group(2).strip(), m.group(3).strip()))
    # Facts live from "## Experience" down: role headings, Tsenta bullets, filled-in answers, education, stories.
    exp = text[text.index("## Experience"):] if "## Experience" in text else text
    edu_lines = set(education_lines(text))
    fact_lines = [l for l in exp.splitlines()
                  if l.startswith("### ") or l.startswith("**Tsenta bullet:**") or l in edu_lines
                  or (re.match(r"^\d+\.\s+\S", l))]
    # Rows of the adjacent-tools table: (you_used, claims, ok)
    rows = []
    for l in text.splitlines():
        if l.startswith("|") and not l.startswith("|---") and "You used" not in l:
            cells = [c.strip() for c in l.strip().strip("|").split("|")]
            if len(cells) >= 5:
                rows.append((cells[0], cells[1], cells[4].lower()))
    used = " ".join(r[0] for r in rows)
    approved = " ".join(r[1] for r in rows if "yes" in r[2])
    # Bullet lines filled in by the user under each role (non-italic, non-empty after the label).
    for l in exp.splitlines():
        m = re.match(r"^- \*\*[^*]+:\*\*\s*(.+)$", l)
        if m and not m.group(1).strip().startswith("_("):
            fact_lines.append(m.group(1))
    # Plain bullets in a block whose bold header says "facts the tailor may use" (the AI-work block).
    in_block = False
    for l in exp.splitlines():
        if l.startswith("**") and "facts the tailor may use" in l:
            in_block = True
        elif in_block and not l.strip():
            in_block = False
        elif in_block and l.startswith("- "):
            fact_lines.append(re.sub(r"_\([^)]*\)_", "", l[2:]).strip())
    return text, roles, fact_lines, rows, used, approved


def split_claims(cell):
    cell = re.sub(r"\([^)]*\)", "", cell)
    cell = re.sub(r"^[^:]*:\s*", "", cell) if ":" in cell else cell
    out = []
    for part in re.split(r",|/| or ", cell):
        p = part.strip()
        if p:
            out.append(p)
            first = p.split()[0]
            if first in ("BigQuery", "Snowflake", "DuckDB", "AWS", "Google", "Azure", "Amazon", "Looker"):
                out.append(first)
    return out


def numbers_in(s):
    s = re.sub(r"\b(?:R2|S3|O365|M365|B2B|B2C|P2P)\b", " ", s)  # product names, not numbers
    s = s.replace(",", "")
    return set(re.findall(r"\d+(?:\.\d+)?", s))


def shingles(text, n=6):
    w = re.findall(r"[a-z0-9%$']+", text.lower())
    return {" ".join(w[i:i + n]) for i in range(len(w) - n + 1)}


_TOK = re.compile(r"[a-z0-9%$']+", re.I)


def _cut_from_master(words, master_lines, cut):
    """True when the words appear in order inside one master line with at most `cut` words left out:
    the candidate's own line shortened, not new wording."""
    for line in master_lines:
        for s, w in enumerate(line):
            if w != words[0]:
                continue
            j, k = 1, s + 1  # earliest match from this start, which leaves out the fewest words
            while j < len(words) and k < len(line) and (k - s) - j <= cut:
                j += line[k] == words[j]
                k += 1
            if j == len(words) and (k - s) - j <= cut:
                return True
    return False


def overlap_runs(own_text, examples_text, master_text, n=8):
    """The n-word runs of own_text that also appear in examples_text (and not in the master), quoted from
    own_text only, with overlapping windows merged. Nothing from examples_text is ever returned.
    A run that is a master line with up to n words cut out isn't counted."""
    bad = shingles(examples_text, n) - shingles(master_text, n)
    toks = [(m.group(0).lower(), m.start(), m.end()) for m in _TOK.finditer(own_text)]
    mlines = [w for w in ([t.lower() for t in _TOK.findall(l)] for l in master_text.splitlines()) if len(w) >= n]
    hits = [i for i in range(len(toks) - n + 1)
            if " ".join(t[0] for t in toks[i:i + n]) in bad
            and not _cut_from_master([t[0] for t in toks[i:i + n]], mlines, n)]
    spans = []
    for i in hits:
        if spans and i <= spans[-1][1]:
            spans[-1][1] = i + n - 1
        else:
            spans.append([i, i + n - 1])
    return [own_text[toks[s][1]:toks[e][2]] for s, e in spans]


def posting_max(posting_text):
    m = re.search(r'"maxValue":\s*(\d+(?:\.\d+)?)', posting_text)
    if m:
        return int(float(m.group(1)))
    m = re.search(r"\$\s*([\d,.]+)\s*([KkMm])?\s*[–-]\s*\$?\s*([\d,.]+)\s*([KkMm])?", posting_text)
    if m:
        v = float(m.group(3).replace(",", ""))
        unit = (m.group(4) or m.group(2) or "").lower()
        return int(v * (1000 if unit == "k" else 1_000_000 if unit == "m" else 1))
    return None


def batch_job(target):
    """job.json from run_batch prepare, or None for a folder tailored by hand."""
    p = Path(target) / "job.json"
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text())
    except ValueError:
        return None


def expected_salary(target, posting_text):
    """A batch folder's salary is job.json's salary_max (None when no range was posted); else the posting's max,
    less an assumed 10% bonus when the posting says the range is total pay (watcher.salary.salary_answer)."""
    jj = batch_job(target)
    return jj.get("salary_max") if jj is not None else salary_answer(posting_max(posting_text), posting_text)


def salary_label(target):
    """The check's name for the salary line: an estimate when run_batch filled salary_max from the watcher's guess
    for a posting with no range (job.json salary_estimate), else the posting's max."""
    jj = batch_job(target)
    if jj is None:
        return "expectedAnnualSalary = posting max (posting.md)"
    if jj.get("salary_estimate"):
        return f"expectedAnnualSalary = estimate for a posting with no range (job.json salary_max, {jj['salary_estimate']})"
    return "expectedAnnualSalary = posting max (job.json salary_max)"


def expected_location(target):
    """A batch folder's location line is job.json's; else it's read from posting.md's Location and Workplace lines."""
    target = Path(target)
    jj = batch_job(target)
    if jj is not None and jj.get("location_line"):
        return jj["location_line"]
    if not (target / "posting.md").exists():
        return None
    head = "\n".join((target / "posting.md").read_text().splitlines()[:15]).lower()
    lm = re.search(r"location:\**\s*(.+)", head)
    wm = re.search(r"workplace type:\**\s*(.+)", head)
    where_txt = (lm.group(1) if lm else "") + " " + (wm.group(1) if wm else "")
    if "remote" in where_txt:
        return places.HOME_LINE
    for key, pat in CITY_PATTERNS:
        if re.search(pat, where_txt):
            return CITY_LINES[key]
    return None


def intro_missing(target, text):
    jj = batch_job(target)
    return bool(jj and jj.get("intro")) and not (text or "").strip()


def letter_missing(target, cover):
    jj = batch_job(target)
    return bool(jj and jj.get("letter")) and not (cover or "").strip()


GAP_ADMISSION = re.compile(
    r"\bI(?: haven['’]?t| have not| have never|['’]ve never| have yet to|['’]ve yet to)"
    r" (?:(?:yet|directly|personally|really|actually|ever) )?(?:used|worked|run|touched|built)\b"
    r"|\bI(?:['’]m| am) new to\b"
    r"|\bI don['’]?t (?:yet )?have (?:any |much |direct |hands-on |production )*experience\b"
    r"|\b(?:no|limited) (?:direct |hands-on |production )*experience (?:with|in)\b", re.I)


def gap_admissions(cover):
    """Sentences where the letter says what the candidate hasn't done. The letter never volunteers a gap."""
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", cover or "") if GAP_ADMISSION.search(s)]


OWN_WORK = re.compile(r"\bI(?:['’]ve| have)? (?:also |then |first )?(?:built|used|use|ran|run|worked|administered|"
                      r"configured|set up|managed|wrote|implemented|deployed|integrated|migrated|led|created|"
                      r"designed|automated|maintained|supported)\b")


def tool_claims(cover, hits):
    """(tool, clause) for each unapproved tool named in the same clause as the candidate's own work ("I built … in
    Salesforce"). Naming the employer's stack in a clause about them is fine."""
    out = []
    for clause in re.split(r"(?<=[.!?;:])\s+", cover or ""):
        if OWN_WORK.search(clause):
            out += [(d, clause.strip()) for d in sorted({h[0] for h in hits})
                    if re.search(rf"(?<![\w.]){re.escape(d)}(?![\w])", clause)]
    return out


def _squash(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def company_named(cover, company):
    """The letter names the employer it goes to (the whole name, or its first word of three letters or more)."""
    name = re.sub(r"[,.]?\s+(?:inc|llc|ltd|corp|co|gmbh|pbc)\.?$", "", (company or "").strip(), flags=re.I)
    if not _squash(name):
        return True
    first = next((w for w in re.findall(r"[A-Za-z0-9]+", name) if len(w) >= 3), name)
    return re.search(rf"(?<!\w){re.escape(first)}(?!\w)", cover or "", re.I) is not None


def signed(cover, base):
    """The letter's last line is the candidate's first and last name, as the Tsenta base has them."""
    pi = base.get("personalInformation") or {}
    name = " ".join(str(pi.get(k) or "").strip() for k in ("firstName", "lastName")).strip()
    lines = [l.strip() for l in (cover or "").strip().splitlines() if l.strip()]
    return not name or (bool(lines) and lines[-1].lower() == name.lower())


def clean_output(out):
    """check.py output for a cloud run's log: salary figures redacted (the line stays, so a FAIL still shows)."""
    return "\n".join(re.sub(r"\d[\d,.]*", "#", l) if "expectedAnnualSalary" in l else l for l in out.splitlines())


def main():
    args = sys.argv[1:]
    expect_loc = None
    if "--expect-location" in args:
        i = args.index("--expect-location")
        expect_loc = args[i + 1]
        del args[i:i + 2]
    skip_letter = "--skip-letter" in args  # the draft engine checks before Claude writes the letter; finish doesn't skip
    args = [a for a in args if a != "--skip-letter"]
    if len(args) != 1:
        print(__doc__)
        sys.exit(2)
    target = Path(args[0]).resolve()
    job = target.is_dir()
    yml = target / "resume.yaml" if job else target
    pdf = target / "resume.pdf" if job else target.with_suffix(".pdf")
    html = target / "resume.html" if job else target.with_suffix(".html")
    if not yml.exists():
        notes_p = target / "notes.md" if job else None
        if notes_p and notes_p.exists() and any(l.lstrip("#*- ").lower().startswith("not built:") for l in notes_p.read_text().splitlines()[:5]):
            print("STOPPED", notes_p.read_text().strip().splitlines()[0][:160])
            print("\nRESULT: STOPPED (nothing built, by rule)")
            sys.exit(0)
        report("FAIL", "resume.yaml exists", str(yml))
        finish()
    doc = yaml.safe_load(yml.read_text())
    meta = doc.get("meta") or {}
    mtext, roles, fact_lines, rows, used, approved = master_facts()
    facts = "\n".join(fact_lines)

    # 1. One page, font floor
    out = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout if pdf.exists() else ""
    pages = re.search(r"^Pages:\s+(\d+)", out, re.M)
    report("PASS" if pages and pages.group(1) == "1" else "FAIL", "one page", f"pdfinfo Pages={pages.group(1) if pages else 'missing'}")
    fm = re.search(r'font=([\d.]+)pt', html.read_text()) if html.exists() else None
    report("PASS" if fm and float(fm.group(1)) >= 10.5 else "FAIL", "font >= 10.5pt", fm.group(1) + "pt" if fm else "no render meta")

    # 2. Roles and education exact
    got = [(r["company"], r["title"], norm(r["dates"])) for r in doc["experience"]]
    want = [(c, t, norm(d)) for c, t, d in roles]
    missing = [w for w in want if w not in got]
    extra = [g for g in got if g not in want]
    report("PASS" if not missing and not extra else "FAIL", "roles exact (employer, title, dates)",
           f"missing={missing} changed/extra={extra}" if missing or extra else f"{len(got)} roles")
    edu = " ".join(f"{e['school']} {e['degree']} {e['dates']}" for e in doc["education"])
    schools = [l.split(" · ") for l in education_lines(mtext)]
    ok_edu = all(norm(s) in norm(edu) and norm(dg) in norm(edu) and norm(d) in norm(edu) for s, dg, d, *_ in schools)
    report("PASS" if ok_edu else "FAIL", "education exact", edu)

    # 3. Text to audit
    res_parts = [b["text"] if isinstance(b, dict) else str(b)
                 for r in doc["experience"] for b in r["bullets"]] \
        + [it for s in doc["skills"] for it in s["items"]] + [s["label"] for s in doc["skills"]]
    res_text = "\n".join(res_parts)
    cover_p = target / "cover-letter.txt" if job else None
    cover = cover_p.read_text() if cover_p and cover_p.exists() else ""

    # 4. Numbers
    allowed = numbers_in(facts)
    bad = sorted((numbers_in(res_text) | numbers_in(cover)) - allowed)
    years = re.findall(r"\b\d+\+?\s*(?:years|yrs)\b", res_text + "\n" + cover, re.I)
    report("PASS" if not bad and not years else "FAIL", "numbers trace to master résumé",
           f"untraced={bad} year-counts={years}" if bad or years else f"used {sorted(numbers_in(res_text) | numbers_in(cover))}")

    # 5. Tools
    deny = set(TSENTA_ONLY_TOOLS + DIRECT_CLAIMS_UNCONFIRMED + POSTING_TOOLS)
    for _, claims, ok in rows:
        if "yes" not in ok:
            deny.update(split_claims(claims))
    fact_and_used = (facts + "\n" + used).lower()
    def has_word(term, text):
        return re.search(rf"(?<![\w.]){re.escape(term.lower())}(?![\w])", text) is not None
    deny = {d for d in deny if not has_word(d, fact_and_used) and not has_word(d, approved.lower())}
    def hits(text):
        h = []
        for d in sorted(deny):
            for m in re.finditer(rf"(?<![\w.]){re.escape(d)}(?![\w])", text):
                h.append((d, text[max(0, m.start() - 40): m.end() + 30].replace("\n", " ")))
        return h
    rh = hits(res_text)
    report("PASS" if not rh else "FAIL", "no unapproved tools in résumé", "; ".join(f"{d} in {c!r}" for d, c in rh[:8]))
    ch = hits(cover)
    if cover:
        honest = [x for x in ch if re.search(r"haven'?t|have not|not yet|never used|no production", x[1], re.I)]
        other = [x for x in ch if x not in honest]
        report("WARN" if other else "PASS", "tool names in cover letter (claims fail; naming their stack is fine)",
               "; ".join(f"{d} in {c!r}" for d, c in other[:6]))
        claims = tool_claims(cover, ch)
        report("FAIL" if claims else "PASS", "cover letter claims no unapproved tool as the candidate's own work",
               "; ".join(f"{d} in {c[:110]!r}" for d, c in claims[:4]))
    skill_unknown = [it for s in doc["skills"] for it in s["items"]
                     if not any(tok in fact_and_used for tok in re.findall(r"[a-z][a-z0-9.+#-]{2,}", it.lower()))]
    report("WARN" if skill_unknown else "PASS", "skills items found in master résumé", f"check by hand: {skill_unknown}" if skill_unknown else "")

    # 6. bullet-examples.md must not leak (content never printed)
    if EXAMPLES.exists():
        etext = EXAMPLES.read_text()
        runs = [r[:120] for part in res_parts + cover.split("\n\n") for r in overlap_runs(part, etext, mtext)]
        report("PASS" if not runs else "FAIL", "no bullet-examples.md text (8-word runs)",
               f"reword these runs of your own text: {runs[:6]}" if runs else "")
    ph = re.findall(r"\[[^\]]*\]|\{[^}]*\}|\bX%|\bN (?:customers|clients|users)\b", res_text)
    report("PASS" if not ph else "FAIL", "no placeholders in résumé", str(ph))

    # 7. Location line
    loc = doc["location_line"]
    ok = loc in (places.HOME_LINE, *CITY_LINES.values())
    if meta.get("work_mode") == "remote":
        ok = ok and loc == places.HOME_LINE
    if not expect_loc and job:
        expect_loc = expected_location(target)
    if expect_loc:
        ok = ok and loc == expect_loc
    report("PASS" if ok else "FAIL", "location line", f"{loc!r} (work_mode={meta.get('work_mode')}, expected={expect_loc})")

    # 8. Résumé prose lint (tells only; length rules are the cover letter's)
    f, _ = lint(res_text, "resume")
    report("PASS" if not f else "FAIL", "résumé passes writing-rules lint", "; ".join(f[:5]))

    if not job:
        check_notes(target.with_name(target.stem + "-notes.md"), base_mode=True)
        finish()
        return

    # 9. profile.json
    base = json.loads(BASE_PROFILE.read_text())
    pj = target / "profile.json"
    if not pj.exists():
        report("FAIL", "profile.json exists")
    else:
        prof = json.loads(pj.read_text())
        def keys(a, p="$"):
            if isinstance(a, dict):
                return {p} | set().union(*[keys(v, f"{p}.{k}") for k, v in a.items()]) if a else {p}
            if isinstance(a, list) and a and isinstance(a[0], dict):
                return set().union(*[keys(v, f"{p}[]") for v in a])
            return {p}
        kd = keys(base) ^ keys(prof)
        report("PASS" if not kd else "FAIL", "profile.json keys match Tsenta base", str(sorted(kd)[:6]))
        same_roles = [(w["id"], w["role"], w["company"], w["startDate"], w["endDate"]) for w in base["workExperience"]] == \
                     [(w["id"], w["role"], w["company"], w["startDate"], w["endDate"]) for w in prof["workExperience"]]
        report("PASS" if same_roles else "FAIL", "profile.json role ids, titles and dates unchanged")
        bi, pi = base["personalInformation"], prof["personalInformation"]
        same_home = all(bi[k] == pi[k] for k in ("city", "state", "address", "zipCode", "country", "email", "phone"))
        report("PASS" if same_home else "FAIL", "profile.json keeps home contact and address")
        bullets = {r["company"]: [b["text"] if isinstance(b, dict) else str(b) for b in r["bullets"]] for r in doc["experience"]}
        match = all(w["responsibilities"] == bullets.get(w["company"]) for w in prof["workExperience"]) \
            and not pi.get("summary")
        report("PASS" if match else "FAIL", "profile.json bullets = résumé, no summary")
        posting = (target / "posting.md").read_text() if (target / "posting.md").exists() else ""
        pmax = expected_salary(target, posting)
        sal = prof["workPreferences"]["expectedAnnualSalary"]
        src = "job.json salary_max" if batch_job(target) is not None else "posting.md"
        if pmax is None:
            report("WARN", "salary", f"no range posted ({src}); expectedAnnualSalary={sal!r}")
        else:
            report("PASS" if sal == str(pmax) else "FAIL", salary_label(target), f"{sal!r} vs {pmax}")
        report("PASS" if prof["workPreferences"]["canRelocate"] is True else "FAIL", "canRelocate true")

    # 10. Cover letter
    if not skip_letter and letter_missing(target, cover):
        report("FAIL", "cover letter required by the application form (job.json letter: true): write cover-letter.txt")
    if cover:
        f, w = lint(cover, "cover", 150, 400)
        report("PASS" if not f else "FAIL", "cover letter passes writing-rules lint", "; ".join(f[:6]))
        for x in w:
            report("WARN", "cover letter", x)
        if loc in CITY_LINES.values():
            city = loc.split(",")[0]
            report("PASS" if re.search(rf"relocat\w+ to {city}", cover) else "FAIL", "cover letter relocation line")
        if re.search(r"@|\(\d{3}\)|\d{3}-\d{4}", cover):
            report("FAIL", "cover letter has no contact header (Tsenta's form carries contact details)")
        if meta.get("company"):
            report("PASS" if company_named(cover, meta["company"]) else "FAIL", "cover letter names this employer",
                   str(meta["company"]))
        report("PASS" if signed(cover, base) else "FAIL",
               "cover letter ends with the candidate's first and last name (resumes/base/tsenta-profile.json)")
        gaps = gap_admissions(cover)
        report("FAIL" if gaps else "PASS", "cover letter names no gap (cut the sentence; list the gap in notes.md)",
               "; ".join(repr(g[:120]) for g in gaps[:3]))
    else:
        report("INFO", "cover letter", "none in this folder")

    # 10b. Intro message (Wellfound's "What interests you" box)
    intro_p = target / "intro-message.txt"
    intro = intro_p.read_text() if intro_p.exists() else ""
    if not skip_letter and intro_missing(target, intro):
        report("FAIL", "intro message required (job.json intro: true): write intro-message.txt")
    if intro.strip():
        f, w = lint(intro, "intro")
        report("PASS" if not f else "FAIL", "intro message passes writing-rules lint", "; ".join(f[:6]))
        for x in w:
            report("WARN", "intro message", x)
        bad = sorted(numbers_in(intro) - allowed)
        report("FAIL" if bad else "PASS", "intro message numbers trace to master résumé", f"untraced={bad}" if bad else "")
        claims = tool_claims(intro, hits(intro))
        report("FAIL" if claims else "PASS", "intro message claims no unapproved tool as the candidate's own work",
               "; ".join(f"{d} in {c[:110]!r}" for d, c in claims[:4]))
        gaps = gap_admissions(intro)
        report("FAIL" if gaps else "PASS", "intro message names no gap", "; ".join(repr(g[:120]) for g in gaps[:3]))

    # 11. notes.md
    check_notes(target / "notes.md", base_mode=False, has_cover=bool(cover), has_intro=bool(intro.strip()))
    finish()


def check_notes(path, base_mode, has_cover=False, has_intro=False):
    notes = path.read_text().lower() if path.exists() else ""
    need = ["keywords matched", "keywords missed", "numbers used", "tool swaps", "check before sending"]
    if has_cover:
        need.append("## cover letter")
    if has_intro:
        need.append("## intro message")
    miss = [n for n in need if n not in notes]
    report("PASS" if not miss else "FAIL", f"{path.name} sections", f"missing {miss}" if miss else "")
    unfinished = re.findall(r"\((?:in progress|filling[^)]*|filled in[^)]*|to do|todo|tbd)\)|<[a-z][^>]{2,40}>|\btodo\b", notes)
    report("PASS" if not unfinished else "FAIL", f"{path.name} has no unfinished placeholders", str(unfinished[:5]))
    if "coverage:" not in notes:
        report("FAIL", f"{path.name} reports keyword coverage", "add 'Coverage: <matched> of <total> (<pct>%)'")
    if "## fit verdict" in notes:  # the skeleton asks for it; notes without the section aren't checked for it
        ok = re.search(r"^##\s*fit verdict\s*\n+[\s>*-]*(apply|stretch|skip)\b", notes, re.M)
        report("PASS" if ok else "FAIL", f"{path.name} fit verdict",
               "" if ok else "start the line under '## Fit verdict' with apply, stretch or skip, then the reason")


def finish():
    fails = results.count("FAIL")
    print(f"\nRESULT: {'FAIL' if fails else 'PASS'} ({fails} fail, {results.count('WARN')} warn)")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
