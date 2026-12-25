"""Saved answers to the questions application forms and recruiters ask (profile/answers.yaml), so the user is asked
once per question and the answer is reused.

  python3 tools/answers.py forms <file>...   triage paused forms. The files hold the reply of Tsenta's list-applications
                                             (filter "needs"), one per page. Prints JSON: each form's missing questions
                                             sorted into saved | pay | user | asked | new, and the new ones by how
                                             many forms ask them
  python3 tools/answers.py find "<question>" the saved answer, or the closest entries to judge ("-": one JSON string on stdin)
  python3 tools/answers.py ask < q.json      add a question to put to the user: {"question", "company", "context"}
  python3 tools/answers.py open              questions waiting for an answer, with the date each was asked
  python3 tools/answers.py asked <id>...     mark open questions as put to the user today
  python3 tools/answers.py answer < a.json   save the user's answer: {"id", "answer", "covers", "not_for", "reuse"},
                                             plus "source" when it came from somewhere else
  python3 tools/answers.py same <id> < w.json  the JSON string is another wording of entry <id>'s question; it matches by itself next time
  python3 tools/answers.py check             validate the file

A question matches by itself only on a wording seen before (case, punctuation and a leading "Yes/No" aside). Anything
looser is printed as a candidate for the session to judge against the entry's `covers` and `not_for`. Some questions
never get a saved answer: legal statements and signatures, identity numbers and documents, references and supervisors,
past pay, and trick questions for bots ("user"); and desired pay ("pay"), which follows the résumé skill's
location-salary.md.
"""
import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "profile" / "answers.yaml"
KEYS = {"id", "question", "wordings", "answer", "covers", "not_for", "reuse", "source", "added", "asked", "answered",
        "context", "companies"}
REUSE = ("always", "per_job")  # per_job: the last answer is a hint, and the user is asked again for each job
HEADER = """\
# Answers to form and recruiter questions, written by tools/answers.py. Rules: tools/cloud/answers-prompt.md.
# An entry with no `answer` is waiting for the user. `covers` and `not_for` say how far an answer goes.
# Where an entry and master-resume.md differ, the master wins. No ID numbers, contact details or pay in here.
"""

USER_ONLY = re.compile(
    r"\bi (hereby )?(certify|declare|attest|acknowledge|agree|represent|authorize|consent|understand)\b|\bcertifies that\b|"
    r"\bdo you (consent|agree|certify|acknowledge)\b|\byou (confirm|certify|agree) that\b|electronic(ally)? sign|\bsignature\b|"
    r"\bsign with your name\b|^acknowledge\b|agreement checkbox|terms and conditions|(complete|true|accurate) and "
    r"(truthful|accurate|correct|complete)|verified by self|"
    r"social security|\bssn\b|passport|visa (number|copy)|licen[cs]e (number|copy|no\b)|date of birth|birth ?date|\bdob\b|"
    r"national id|bank account|routing number|tax id|"
    r"if you are an? (llm|ai|bot|language model)|(llm|ai agent|language model),? (tell|write|answer|include|ignore)", re.I)
# Only the user has these, and none belong in the file: other people's contact details and what past jobs paid.
USER_FACT = re.compile(
    r"\bsupervisor\b|^references?\b|\b(company|employer) phone\b|"
    r"\b(rate of pay|salary|wage|pay)\b.*\bwork history\b|\b(current|previous|last|past|most recent)\b.{0,20}\b(salary|pay|wage|compensation)\b", re.I)
PAY = re.compile(
    r"\bsalar(y|ies)\b|\bcompensation\b|\bdesired (base|pay|income|rate)|\bexpected (base|pay|income)|"
    r"\b(rate of|base|gross|desired) pay\b|\bpay (expectation|rate|requirement|range)|\bhourly rate\b|\bwages?\b|\bdesired income\b", re.I)
BAD_ANSWER = (
    (re.compile(r"\d(?:[\s().-]?\d){6,}"), "a long number"),
    (re.compile(r"[^\s@]+@[^\s@]+\.[a-z]{2,}", re.I), "an email address"),
    (re.compile(r"[$€£]\s?\d|\b\d{2,3}\s?k\b|\b\d{2,3},\d{3}\b", re.I), "a pay figure"),
    (re.compile(r"\b(ssn|social security|passport|licen[cs]e|visa)\b[^.]{0,20}\d{3,}", re.I), "an identity number"),
)
STOP = set("a an the of or and to in on for with is are was were be been do does did you your have has had any this that "
           "if please at by as from our us we it yes no not will would can could what which who how".split())


def norm(q):
    q = re.sub(r"\(?\byes\s*/\s*no\b\)?|· entry \d+", " ", (q or "").lower())
    return " ".join(re.findall(r"[^\W_]+", q))


def _words(q):
    return {re.sub(r"(ing|ed|s)$", "", w) if len(w) > 4 else w for w in norm(q).split() if w not in STOP}


def similarity(a, b):
    """0 to 1 word overlap. A long question that holds nearly all of a short one counts too."""
    a, b = _words(a), _words(b)
    if not a or not b:
        return 0.0
    n, small = len(a & b), min(len(a), len(b))
    return max(n / len(a | b), 0.7 * n / small if small >= 3 and n / small >= 0.6 else 0.0)


def kind_of(question):
    """"user" for what always goes back to the user, "pay" for the pay rules, else None."""
    return "user" if USER_ONLY.search(question) or USER_FACT.search(question) else "pay" if PAY.search(question) else None


def wordings(e):
    return [e["question"], *(e.get("wordings") or [])]


def exact(entries, question):
    n = norm(question)
    return next((e for e in entries if n and n in map(norm, wordings(e))), None)


def close(entries, question, floor=0.2, limit=3):
    scored = [(max(similarity(question, w) for w in wordings(e)), e) for e in entries]
    return [e for s, e in sorted(scored, key=lambda x: -x[0]) if s >= floor][:limit]


def state(e):
    return ("per_job" if e.get("reuse") == "per_job" else "saved") if "answer" in e else "asked" if e.get("asked") else "new"


def lookup(entries, question):
    kind = kind_of(question)
    if kind:
        return {"state": kind}
    e = exact(entries, question)
    if e:
        return {"state": state(e), "entry": e}
    return {"state": "new", "candidates": close(entries, question)}


def problems(entries):
    out, ids, seen = [], set(), {}
    for i, e in enumerate(entries):
        if not isinstance(e, dict) or not isinstance(e.get("id"), str) or not isinstance(e.get("question"), str):
            out.append(f"entry {i + 1}: id and question must be text")
            continue
        name = e["id"]
        if name in ids:
            out.append(f"{name}: id used twice")
        ids.add(name)
        if set(e) - KEYS:
            out.append(f"{name}: unknown keys {sorted(set(e) - KEYS)}")
        for w in wordings(e):
            if seen.setdefault(norm(w), name) != name:
                out.append(f"{name}: shares a wording with {seen[norm(w)]}")
            if kind_of(w):
                out.append(f"{name}: a {kind_of(w)} question can't be saved")
        if "answer" in e:
            if not isinstance(e["answer"], str) or not e["answer"].strip():
                out.append(f"{name}: answer must be text (quote yes and no)")
                continue
            if e.get("reuse") not in REUSE:
                out.append(f"{name}: reuse must be one of {', '.join(REUSE)}")
            if not e.get("covers"):
                out.append(f"{name}: say what the answer covers")
            for rx, what in BAD_ANSWER:
                if rx.search(e["answer"]):
                    out.append(f"{name}: the answer holds {what}")
    return out


def load(path=None):
    path = path or FILE
    return (yaml.safe_load(path.read_text()) or {}).get("answers") or [] if path.exists() else []


def save(entries, path=None):
    bad = problems(entries)
    if bad:
        raise ValueError("; ".join(bad))
    (path or FILE).write_text(HEADER + yaml.safe_dump({"answers": entries}, sort_keys=False, allow_unicode=True, width=110))


def add(entries, item, today):
    """Add a question for the user, or note one more company on the entry it already matches. Returns (entry, state)."""
    q = " ".join(str(item.get("question") or "").split())
    if not q:
        raise ValueError("question is required")
    if kind_of(q):
        raise ValueError(f"a {kind_of(q)} question is never saved; put it to the user with its form")
    e = exact(entries, q)
    if e is None:
        base = "-".join([w for w in norm(q).split() if w not in STOP][:5])[:48] or "question"
        ids, n, name = {x["id"] for x in entries}, 2, base
        while name in ids:
            name, n = f"{base}-{n}", n + 1
        e = {"id": name, "question": q, "added": today}
        if item.get("context"):
            e["context"] = str(item["context"])
        entries.append(e)
    company = item.get("company")
    if company and company not in e.setdefault("companies", []):
        e["companies"].append(company)
    return e, state(e)


def answer(entries, item, today):
    e = next((x for x in entries if x["id"] == item.get("id")), None)
    if e is None:
        raise ValueError("no entry with that id")
    for k in ("answer", "covers", "not_for", "reuse"):
        if item.get(k) is not None:
            e[k] = item[k]
    e.setdefault("reuse", "always")
    e.update(source=item.get("source") or "user", answered=today)
    return e


def label(m):
    """A missing field's question, with the job, school or parent question it is about when it means little alone."""
    q, context = " ".join((m.get("label") or "").split()), m.get("context") or ""
    needs = re.match(r"(work history|education|references)\b", context, re.I) or re.match(r"if (yes|so|no)\b", q, re.I)
    return f"{q} ({context})" if needs and context not in q else q


def forms(pages, entries):
    rows, new = {}, Counter()
    for page in pages:
        for a in (page.get("result") or page).get("applications") or []:
            if a.get("status") != "PENDING_SUBMIT_REVIEW":
                continue
            row = {"id": a["applicationId"], "company": a.get("companyName"), "role": a.get("jobTitle"), "fields": []}
            for m in a.get("missingRequired") or []:
                q = label(m)
                r = lookup(entries, q)
                f = {"fieldId": m.get("fieldId"), "question": q, "state": r["state"]}
                if "entry" in r:
                    f["id"] = r["entry"]["id"]
                    if "answer" in r["entry"]:
                        f["answer"] = r["entry"]["answer"]
                elif r.get("candidates"):
                    f["candidates"] = [e["id"] for e in r["candidates"]]
                row["fields"].append(f)
            states = {f["state"] for f in row["fields"]}
            row["ready"] = states <= {"saved", "pay"}
            for q in {f["question"] for f in row["fields"] if f["state"] == "new"}:
                new[q] += 1
            rows[row["id"]] = row
    return {"forms": list(rows.values()), "ready": sum(r["ready"] for r in rows.values()),
            "new_questions": [{"question": q, "forms": n} for q, n in new.most_common()]}


def _today():
    sys.path.insert(0, str(ROOT))
    from watcher.config import load_config
    return datetime.now(ZoneInfo(load_config(env={}).tz)).date().isoformat()


def main(argv, stdin=sys.stdin, out=sys.stdout, err=sys.stderr, path=None, today=None):
    today = today or _today()

    def show(x):
        json.dump(x, out, indent=1, ensure_ascii=False)
        out.write("\n")
    cmd, args = (argv[0], argv[1:]) if argv else ("", [])
    try:
        entries = load(path)
        if cmd == "forms" and args:
            show(forms([json.loads(Path(a).read_text()) for a in args], entries))
        elif cmd == "find" and len(args) == 1:
            show(lookup(entries, json.load(stdin) if args[0] == "-" else args[0]))
        elif cmd == "open" and not args:
            show([e for e in entries if "answer" not in e])
        elif cmd == "check" and not args:
            bad = problems(entries)
            print("\n".join(bad) or f"ok: {len(entries)} entries", file=out)
            return 1 if bad else 0
        elif cmd == "ask" and not args:
            item = json.load(stdin)
            items = item if isinstance(item, list) else [item]
            done = [add(entries, i, today) for i in items]
            save(entries, path)
            show([{"id": e["id"], "state": s} for e, s in done])
        elif cmd == "asked" and args:
            missing = set(args) - {e["id"] for e in entries}
            if missing:
                raise ValueError(f"no entry {', '.join(sorted(missing))}")
            for e in entries:
                if e["id"] in args:
                    e["asked"] = today
            save(entries, path)
        elif cmd == "answer" and not args:
            e = answer(entries, json.load(stdin), today)
            save(entries, path)
            show(e)
        elif cmd == "same" and len(args) == 1:
            e = next((x for x in entries if x["id"] == args[0]), None)
            if e is None:
                raise ValueError("no entry with that id")
            w = " ".join(json.load(stdin).split())
            other = exact(entries, w)
            if other is None:
                e.setdefault("wordings", []).append(w)
            elif other is not e:
                raise ValueError(f"that wording already belongs to {other['id']}")
            save(entries, path)
        else:
            print(__doc__, file=err)
            return 2
    except (ValueError, AttributeError, TypeError, OSError, yaml.YAMLError) as x:
        print(f"{cmd}: {x}", file=err)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
