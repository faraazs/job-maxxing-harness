#!/usr/bin/env python3
"""Driver for one tailor batch (on a claude.ai routine or a pull-mode worker).

Usage:
  python3 tools/tailor/run_batch.py prepare <batch-id>
  python3 tools/tailor/run_batch.py finish <batch-id> [--restore-tree <repo>]

prepare fetches the batch and writes applications/_batch-<id>/<slug>/ per job: posting.md (the skill's format),
job.json, and a notes.md skeleton.
prepare prints `SKILL <folder>` or `PATCH <folder>` (a draft batch's code-built draft) per job, or `STOPPED <folder>`.

finish checks each folder that isn't final yet (build.py, then check.py; for PATCH folders, apply_patch), posts the
final ones (done, stopped, or failed_check after 2 fix rounds), and prints `FIX <folder>` with the failing lines
for the rest, or `SKILL <folder>` when a patch falls back. A failed post prints `POST FAILED` and retries on the
next finish (3 tries); a 404 (the batch closed) prints `POST REJECTED` and is final. It then reports what the run
changed in the repo since prepare, edits, staged files and commits (`CHANGED:`, `COMMITTED:`); only with
--restore-tree, which the tailor prompt passes, does it undo them (`REVERTED:`, `REVERTED COMMIT:`). Exit 0 when
every job is final; it then prints `SUMMARY`, a table built from the files (result, check, fit verdict, coverage, work
mode, fix rounds per job, and no location line or salary), and a `TOTAL` line.

TAILOR_ROOT overrides the folder root; TAILOR_FAKE_CHECK=pass|fail stubs build/check (tests only).
"""
import base64
import json
import os
import re
import subprocess
import sys
import urllib.error
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "render"))
import check  # noqa: E402
import client  # noqa: E402
import keywords  # noqa: E402
from watcher import places  # noqa: E402
from watcher.followups import STEPS  # noqa: E402
from watcher.interview import interview_signal  # noqa: E402
from watcher.keys import SLUG_RE  # noqa: E402
from watcher.fit import verdict_line  # noqa: E402
from watcher.level import min_years  # noqa: E402
from watcher.salary import bonus_included, range_for, salary_answer  # noqa: E402
from watcher.pay_estimate import upper_point  # noqa: E402

BATCH_RE = re.compile(r"^b\d{14}[0-9a-f]{4}$")
FILES = ("resume.pdf", "resume.yaml", "profile.json", "notes.md", "cover-letter.txt", "intro-message.txt", "check.txt")
MAX_CHECKS = 3  # the first check plus 2 fix rounds
CITY = places.LINES


def location_line(loc_key, workplace):
    """(work_mode, location line) from the table in reference/location-salary.md, or None to stop."""
    if loc_key == "remote":
        return "remote", places.HOME_LINE
    if loc_key in CITY:
        return ("hybrid" if "hybrid" in (workplace or "").lower() else "onsite"), CITY[loc_key]
    return None


def _money(n):
    return f"${n // 1000}K" if n % 1000 == 0 else f"${n:,}"


def _published(job):
    try:
        return datetime.fromisoformat(job["published"])
    except (TypeError, ValueError):
        return None


def pay_range(job):
    """The posted range for where the user applies from: the home city's zone for a remote role, the city's zone
    for a city role, else the posted range (watcher.salary.range_for)."""
    return range_for(SimpleNamespace(comp=job.get("comp"), text=job.get("text")), job.get("loc_key"))


def _pay(rng):
    return _money(rng.lo) + " – " + _money(rng.hi) + (f" ({rng.label})" if rng.label else "")


def draft_questions(questions):
    from draft import written_questions
    return written_questions(questions)


def _asks(folder):
    """The extra steps the tailor left for the user: `asks` in patch.yaml, or asks.txt, one kind a line. Unknown
    words are dropped, so a slip here never costs the application."""
    import yaml
    found = []
    try:
        found += (yaml.safe_load((folder / "patch.yaml").read_text()) or {}).get("asks") or []
    except (OSError, yaml.YAMLError, AttributeError):
        pass
    if (folder / "asks.txt").exists():
        found += (folder / "asks.txt").read_text().split()
    return [a for a in dict.fromkeys(str(a) for a in found) if a in STEPS]


def posting_md(job):
    rng = pay_range(job)
    pub = _published(job)
    return "\n".join([
        f"# {job['title']}", "",
        f"- **Company:** {job['company']}",
        f"- **URL:** {job['url']}",
        f"- **Pay range:** {_pay(rng) if rng else 'not posted'}",
        f"- **Location:** {job.get('location') or 'not stated'}",
        f"- **Workplace type:** {job.get('workplace') or 'not stated'}",
        f"- **Published:** {pub.date().isoformat() if pub else 'not shown'}",
        f"- **Structured comp:** {json.dumps(job['comp']) if job.get('comp') else 'none'}",
        *(["", "## Application questions", "", *(f"- {q}" for q in draft_questions(job.get("questions")))]
          if draft_questions(job.get("questions")) else []),
        "", "## Posting text", "", job.get("text") or "", ""])


VERDICT_PLACEHOLDER = "- (apply, stretch or skip, then the reason)"


def estimate_line(job, est):
    """The notes' salary line for a job with no pay posted, from the watcher's estimate (watcher/pay_estimate.py):
    where the guess came from, its range, and whether the answer was raised to the master's salary floor."""
    if est["basis"] == "floor" or est.get("lo") is None:
        return f"{est['answer']} (no range posted and no similar postings with pay; the salary floor)"
    n = est["n"]
    src = {"company": f"{n} posting{'s' if n != 1 else ''} with pay for this kind of role at {job['company']}",
           "market": f"{n} companies' postings with pay for lane {job.get('lane')} at this level",
           "lane": f"{n} companies' postings with pay for lane {job.get('lane')} at any level"}[est["basis"]]
    lo, hi = est["lo"], est["hi"]
    raised = est["answer"] > upper_point(lo, hi)
    return (f"{est['answer']} (no range posted; estimated from {src}, {_money(lo)} – {_money(hi)}, three-quarters up"
            f"{', raised to the salary floor' if raised else ''})")


def notes_skeleton(job, loc, rng, now):
    pub = _published(job)
    age = f"{(now - pub).days} days (published {pub.date().isoformat()})" if pub else "unknown (no publish date)"
    years = min_years(job.get("text"))
    signal = interview_signal(job.get("text")) or "none stated"
    est = job.get("pay_estimate") if rng is None else None
    if rng is None:
        salary = estimate_line(job, est) if est else "none posted"
    else:
        where = f" for {rng.label}, the range for where you apply from" if rng.label else ""
        total = ", total pay with bonus; the top less an assumed 10% bonus" if bonus_included(job.get("text")) else ""
        salary = (f"{salary_answer(rng.hi, job.get('text'))} (posted {_money(rng.lo)} – {_money(rng.hi)}"
                  f"{where}{total})")
    several = (rng is not None and rng.choices > 1 and not rng.label)
    return "\n".join([
        f"# Notes: {job['company']}, {job['title']}", "",
        "## Fit verdict", VERDICT_PLACEHOLDER, "",
        "## Choices",
        f"- Lane: {job.get('lane')} (from the watcher's title map)",
        f"- Work mode and location line: {loc[0]} → {loc[1]} (posting: {job.get('location')}; {job.get('workplace') or 'not stated'})",
        f"- Salary max: {salary}",
        f"- Cover letter: {'yes, the form has a letter field or could not be read' if job.get('letter') else 'no (no letter field seen on the form)'}",
        *(["- Intro message: yes, the form asks what interests you about the company"] if job.get("intro") else []),
        "", "## Keywords matched", "", "## Keywords missed", "", "## Tool swaps", "", "## Numbers used", "",
        "## Trimmed by build.py", "",
        "## Check before sending",
        f"- Posting age: {age}{' (over 60 days; it may be closed)' if pub and (now - pub).days > 60 else ''}",
        f"- Years asked: {years if years is not None else 'not stated'}",
        f"- Interview signal: {signal}",
        *([f"- Salary: the posting lists {rng.choices} pay ranges and none names where you apply from; job.json uses "
           "the first. Confirm the number before sending."] if several else []), ""])


SKELETON = "notes.skeleton.md"


def _default_bank():
    import bank as bank_mod
    vocab = keywords.load_vocab()
    facts = REPO / "profile" / "facts.yaml"
    return bank_mod.build_bank(REPO, vocab, facts_path=facts if facts.exists() else None), vocab


def _default_draft(folder, bank, vocab):
    import draft as draft_mod
    return draft_mod.draft(folder, bank, vocab)


def _default_apply(folder, patch, bank, vocab):
    import apply_patch as ap
    return ap.apply_patch(folder, patch, bank, vocab)


_bank_fn, _draft_fn, _apply_fn = _default_bank, _default_draft, _default_apply  # tests swap these


def _bdir(root, bid):
    return Path(root) / "applications" / f"_batch-{bid}"


def _check_id(bid):
    if not BATCH_RE.match(bid or ""):
        sys.exit(f"not a batch id: {bid!r}")


def _git(repo, *args):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return r.stdout.rstrip("\n") if r.returncode == 0 else None


def _job_state():
    return {"attempts": 0, "final": False, "mode": "skill", "engine": "skill", "notes": []}


def _draft_job(folder, js, skeleton, holder):
    """Draft one job, or route it to the skill. Errors (a hung Chrome render exits through build.die) cost this
    job its draft, never the batch."""
    if "bank" not in holder:
        try:
            holder["bank"], holder["vocab"] = _bank_fn()
        except (Exception, SystemExit):
            holder["bank"] = None
    bank = holder["bank"]
    if bank is None:
        status = "bank_error"
    elif bank.problems:
        status = "bank_invalid"
    else:
        try:
            status = _draft_fn(folder, bank, holder["vocab"]).status
        except (Exception, SystemExit):
            status = "to_skill:error"
    if status == "drafted":
        js.update(mode="patch", engine="draft")
        return
    js.update(engine="draft_to_skill", notes=[status])
    (folder / "notes.md").write_text(skeleton)  # the skill starts clean
    for n in ("resume.yaml", "resume.pdf", "resume.html", "profile.json", "draft.json", "brief.md", "check.txt"):
        (folder / n).unlink(missing_ok=True)


def prepare(bid, root, base, now=None):
    _check_id(bid)
    now = now or datetime.now(timezone.utc)
    batch = client.get_batch(base, bid)
    bdir = _bdir(root, bid)
    bdir.mkdir(parents=True, exist_ok=True)
    state = {"batch": bid, "engine": batch.get("engine") or "skill", "start": _git(root, "rev-parse", "HEAD"), "jobs": {}}
    holder = {}
    for job in batch["jobs"]:
        slug = job["slug"]
        if not SLUG_RE.match(slug):
            print(f"SKIPPED bad slug {slug[:40]!r}")
            continue
        folder = bdir / slug
        folder.mkdir(exist_ok=True)
        (folder / "posting.md").write_text(posting_md(job))
        loc = location_line(job.get("loc_key"), job.get("workplace"))
        rng = pay_range(job)
        meta = {k: job.get(k) for k in ("key", "slug", "company", "title", "url", "location", "workplace", "published", "lane", "letter", "intro", "questions")}
        meta.update(batch=bid, work_mode=loc[0] if loc else None, location_line=loc[1] if loc else None,
                    salary_max=salary_answer(rng.hi, job.get("text")) if rng else None, no_posted_range=rng is None)
        est = job.get("pay_estimate") if rng is None else None
        if est:
            meta.update(salary_max=est["answer"], salary_estimate=est["basis"])
        (folder / "job.json").write_text(json.dumps(meta, indent=1))
        js = state["jobs"][slug] = _job_state()
        if loc is None:
            (folder / "notes.md").write_text(f"Not built: location outside the user's list ({job.get('location')}; "
                                             f"{job.get('workplace') or 'not stated'})\n")
            print(f"STOPPED {folder}")
        else:
            skeleton = notes_skeleton(job, loc, rng, now)
            (folder / "notes.md").write_text(skeleton)
            if state["engine"] == "draft":
                (folder / SKELETON).write_text(skeleton)  # not posted; a fallback to the skill restores it
                _draft_job(folder, js, skeleton, holder)
            print(f"{'PATCH' if js['mode'] == 'patch' else 'SKILL'} {folder}")
        (bdir / "state.json").write_text(json.dumps(state, indent=1))  # after each job, so a crash loses nothing
    (bdir / "state.json").write_text(json.dumps(state, indent=1))
    return 0


def _run_check(folder):
    fake = os.environ.get("TAILOR_FAKE_CHECK")
    if fake:
        return (True, "RESULT: PASS (fake)") if fake == "pass" else (False, "FAIL fake check failed\nRESULT: FAIL (fake)")
    b = subprocess.run([sys.executable, str(REPO / "tools" / "render" / "build.py"), str(folder)], capture_output=True, text=True)
    if b.returncode != 0:
        return False, "FAIL build.py: " + (b.stdout + b.stderr).strip()[-1500:]
    c = subprocess.run([sys.executable, str(REPO / "tools" / "render" / "check.py"), str(folder)], capture_output=True, text=True)
    out = check.clean_output(c.stdout)  # salary figures redacted; the line stays so a FAIL shows
    return "RESULT: PASS" in out, out


def _files(folder):
    return {n: base64.b64encode((folder / n).read_bytes()).decode() for n in FILES if (folder / n).is_file()}


def resume_text(doc):
    parts = []
    for r in doc.get("experience") or []:
        parts += [b["text"] if isinstance(b, dict) else str(b) for b in r.get("bullets") or []]
    for s in doc.get("skills") or []:
        parts += [str(i) for i in s.get("items") or []]
    return "\n".join(parts)


def vocab_coverage(folder, vocab=None):
    """One coverage for both engines: posting title and text against the résumé, by the vocabulary."""
    import yaml
    folder = Path(folder)
    if not (folder / "resume.yaml").exists() or not (folder / "posting.md").exists():
        return None
    md = (folder / "posting.md").read_text()
    title = md.splitlines()[0].lstrip("# ").strip()
    company = re.search(r"^- \*\*Company:\*\* (.+)$", md, re.M)
    body = md.split("## Posting text", 1)[-1]
    vocab = vocab or keywords.load_vocab()
    pk = keywords.extract(title + "\n" + body, vocab, exclude=[company.group(1)] if company else [])
    return keywords.coverage(pk, resume_text(yaml.safe_load((folder / "resume.yaml").read_text())), vocab)


MAX_POSTS = 3


def _deliver(base, bid, slug, folder, js, state, engine=None, notes=None):
    """Post a final result. A 404 means the batch closed (the service requeued or failed the job): final, unposted.
    Other errors keep the result pending for the next finish, up to MAX_POSTS tries."""
    if state is not None:
        js["pending"] = {"state": state, "engine": engine or js.get("engine", "skill"),
                         "notes": list(js.get("notes", []) if notes is None else notes)}
    pend = js["pending"]
    js["result"] = pend["state"]
    cov = vocab_coverage(folder) if pend["state"] == "done" else None
    payload = {"state": pend["state"], "coverage": list(cov) if cov else None, "notes": pend["notes"],
               "files": _files(folder), "engine": pend["engine"], "asks": _asks(folder)}
    try:
        client.put_result(base, bid, slug, payload)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            print(f"POST REJECTED {folder}: the batch is closed (404); the service requeues or fails this job")
            js.update(final=True, posted=False)
            return
        err = f"HTTP {e.code}"
    except Exception as e:  # timeout, connection reset, a redeploy
        err = type(e).__name__
    else:
        js.update(final=True, posted=True)
        js.pop("pending", None)
        return
    js["post_tries"] = js.get("post_tries", 0) + 1
    if js["post_tries"] >= MAX_POSTS:
        print(f"POST FAILED {folder}: {err}; giving up after {MAX_POSTS} tries (the batch expiry requeues it)")
        js.update(final=True, posted=False)
    else:
        print(f"POST FAILED {folder}: {err}; run finish again")


def _tree(repo, restore, start=None):
    """Report, and with restore undo, what the run changed in the repo: edits, staged files and commits."""
    out = _git(repo, "status", "--porcelain", "--untracked-files=all")
    if out is None:
        return
    changed = [l[3:] for l in out.splitlines() if l.strip()]
    head = _git(repo, "rev-parse", "HEAD")
    commits = []
    if start and head and head != start and _git(repo, "merge-base", "--is-ancestor", start, head) is not None:
        commits = (_git(repo, "log", "--format=%h %s", f"{start}..{head}") or "").splitlines()
    if not restore:
        for c in changed:
            print(f"CHANGED: {c}")
        for c in commits:
            print(f"COMMITTED: {c}")
        return
    _git(repo, "reset", "-q", "--hard", start if commits else "HEAD")
    _git(repo, "clean", "-fdq")
    for c in commits:
        print(f"REVERTED COMMIT: {c}")
    for c in changed:
        print(f"REVERTED: {c}")
    left = _git(repo, "status", "--porcelain", "--untracked-files=all")
    for l in (left or "").splitlines():
        print(f"STILL CHANGED: {l[3:]}")


def _finish_patch(base, bid, slug, folder, js, holder):
    """Apply patch.yaml; after 2 failed fix rounds, or with no patch, fall back (design, Phase 2)."""
    import yaml
    patch_p = folder / "patch.yaml"
    if patch_p.exists():
        try:
            if "bank" not in holder:
                holder["bank"], holder["vocab"] = _bank_fn()
            patch = yaml.safe_load(patch_p.read_text())
            res = _apply_fn(folder, patch, holder["bank"], holder["vocab"])
            ok, errors = res.ok, res.errors
        except yaml.YAMLError as e:
            ok, errors = False, [f"FAIL patch.yaml is not valid YAML: {str(e)[:200]}"]
        except (Exception, SystemExit) as e:  # apply_patch has restored the draft's files
            holder.pop("bank", None)
            ok, errors = False, [f"FAIL patch could not be applied: {type(e).__name__}: {str(e)[:200]}"]
        js["attempts"] += 1
        if ok:
            _deliver(base, bid, slug, folder, js, "done", "draft")
            return
        if js["attempts"] < MAX_CHECKS:
            print(f"FIX {folder}")
            for e in errors:
                print(f"  {e[:300]}")
            return
    dj = json.loads((folder / "draft.json").read_text()) if (folder / "draft.json").exists() else {}
    if dj.get("base_source", dj.get("summary_source")) == "base":
        ok, out = _run_check(folder)
        (folder / "check.txt").write_text(out + "\n")
        _deliver(base, bid, slug, folder, js, "done" if ok else "failed_check", "draft_patch_failed",
                 js.get("notes", []) + ["patch_failed"])
        return
    js.update(mode="skill", engine="draft_to_skill", attempts=0, notes=js.get("notes", []) + ["patch_failed"])
    (folder / "asks.txt").write_text("\n".join(_asks(folder)) + "\n")  # what the patch found outlives it
    for n in ("resume.yaml", "resume.pdf", "resume.html", "profile.json", "draft.json", "brief.md", "patch.yaml"):
        (folder / n).unlink(missing_ok=True)
    if (folder / SKELETON).exists():
        (folder / "notes.md").write_text((folder / SKELETON).read_text())
    print(f"SKILL {folder}")


def _finish_skill(base, bid, slug, folder, js):
    ok, out = _run_check(folder)
    js["attempts"] += 1
    (folder / "check.txt").write_text(out + "\n")
    if ok:
        _deliver(base, bid, slug, folder, js, "done")
    elif js["attempts"] >= MAX_CHECKS:
        print(f"FAILED {folder} (after {MAX_CHECKS} checks; posted with its check output)")
        _deliver(base, bid, slug, folder, js, "failed_check")
    else:
        print(f"FIX {folder}")
        for line in out.splitlines():
            if line.startswith("FAIL"):
                print(f"  {line[:300]}")


RESULTS = {"done": "posted", "failed_check": "failed check", "stopped": "stopped"}


def _cell(v, n=80):
    return " ".join(str(v).replace("|", "/").split())[:n] or "-"


def _row(folder, js, vocab):
    """One summary row and its verdict word (None for a job that wasn't tailored), from the folder's files."""
    import yaml
    try:
        job = json.loads((folder / "job.json").read_text())
    except (OSError, ValueError):
        job = {}
    result = js.get("result")
    label = RESULTS.get(result, "posted") if js.get("posted") else "not posted"
    check_txt = folder / "check.txt"
    chk = ("PASS" if "RESULT: PASS" in check_txt.read_text() else "FAIL") if check_txt.is_file() else "-"
    tailored = result in ("done", "failed_check")
    verdict = cov = mode = "-"
    word = None
    if tailored:
        notes = folder / "notes.md"
        verdict = verdict_line(notes.read_text() if notes.is_file() else "") or "none"
        word = verdict.split()[0].rstrip(".,:;").lower() if verdict != "none" else "none"
        c = vocab_coverage(folder, vocab)
        cov = f"{c[0]} of {c[1]}" if c else "-"
        try:
            mode = (yaml.safe_load((folder / "resume.yaml").read_text()).get("meta") or {}).get("work_mode") or "-"
        except Exception:
            mode = "-"
    cells = [job.get("company") or folder.name, job.get("title") or "-", label, chk, verdict, cov, mode,
             max(0, js.get("attempts", 0) - 1)]
    return "| " + " | ".join(_cell(c) for c in cells) + " |", label, word


def summary(bdir, state):
    """The run's closing report, built from the batch's files: a row per job, then a TOTAL line.
    It leaves out location lines and salaries, since the run's report and its phone push may show it."""
    vocab = keywords.load_vocab()
    lines = ["SUMMARY", "| company | title | result | check | fit verdict | coverage | work mode | fix rounds |",
             "|---|---|---|---|---|---|---|---|"]
    results = dict.fromkeys(["posted", "stopped", "failed check", "not posted"], 0)
    verdicts = dict.fromkeys(["apply", "stretch", "skip", "none"], 0)
    for slug, js in state["jobs"].items():
        row, label, word = _row(bdir / slug, js, vocab)
        lines.append(row)
        results[label] += 1
        if word:
            verdicts[word if word in verdicts else "none"] += 1
    lines.append(f"TOTAL {len(state['jobs'])} jobs: " + ", ".join(f"{n} {k}" for k, n in results.items())
                 + "; verdicts: " + ", ".join(f"{n} {k}" for k, n in verdicts.items()))
    return lines


def finish(bid, root, base, restore=None):
    _check_id(bid)
    bdir = _bdir(root, bid)
    state = json.loads((bdir / "state.json").read_text())
    holder = {}
    try:
        for slug, js in state["jobs"].items():
            if js["final"]:
                continue
            folder = bdir / slug
            try:
                if js.get("pending"):  # decided earlier; only the post failed
                    _deliver(base, bid, slug, folder, js, None)
                    continue
                notes = (folder / "notes.md").read_text() if (folder / "notes.md").exists() else ""
                if notes.lstrip("#*- ").lower().startswith("not built:"):
                    _deliver(base, bid, slug, folder, js, "stopped")
                elif js.get("mode") == "patch":
                    _finish_patch(base, bid, slug, folder, js, holder)
                else:
                    _finish_skill(base, bid, slug, folder, js)
            except (Exception, SystemExit) as e:  # one job's error never stops the rest or the tree check
                js["attempts"] += 1
                if js["attempts"] >= MAX_CHECKS:
                    js["final"] = True
                    print(f"FAILED {folder} (finish error {type(e).__name__}; not posted)")
                else:
                    print(f"FIX {folder}")
                    print(f"  FAIL finish error: {type(e).__name__}: {str(e)[:200]}")
            finally:
                (bdir / "state.json").write_text(json.dumps(state, indent=1))
    finally:
        (bdir / "state.json").write_text(json.dumps(state, indent=1))
        _tree(restore or root, restore is not None, state.get("start"))
    if not all(j["final"] for j in state["jobs"].values()):
        return 1
    try:
        print("\n".join(summary(bdir, state)))
    except Exception as e:  # the report never changes the exit code
        print(f"SUMMARY unavailable: {type(e).__name__}")
    return 0


def main(argv):
    if len(argv) < 2 or argv[0] not in ("prepare", "finish"):
        sys.exit(__doc__)
    root = Path(os.environ.get("TAILOR_ROOT") or REPO)
    if argv[0] == "prepare":
        return prepare(argv[1], root, client.BASE)
    restore = None
    if "--restore-tree" in argv:
        restore = Path(argv[argv.index("--restore-tree") + 1]).resolve()
    return finish(argv[1], root, client.BASE, restore)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
