#!/usr/bin/env python3
"""Sync profile/master-resume.md with the Master résumé board (a claude.ai artifact with a database).

The markdown file stays the source of truth. The board is a richer editing view of it:
Claude seeds the board from the file, the user edits and answers on the board, and Claude
folds those changes back into the file as a diff the user reviews before it is committed.

  python3 tools/board/master_board.py check
      Parse the file, prove every editable line renders back byte for byte, run the privacy scan.
  python3 tools/board/master_board.py seed [--out .board/seed] [--prev .board/export --versions V --report R]
      Write one JSON file per board document plus plan.json (ArtifactData batch writes, 50 a chunk).
      With --prev (a full out_dir export of the board) it is a refresh: only documents that differ
      are written, pinned to the versions in V, stale ones are deleted, and it refuses while unfolded
      edits exist (unless the fold report R lists them as folded).
  python3 tools/board/master_board.py fold --export .board/export [--report .board/fold-report.json] [--dry-run] [--drop ID,ID]
      Apply edited items and answered questions to the file, print the diff, write the report.
      --drop leaves out edits that conflict (tell the user first); a refresh then resets them, and a
      dropped answer goes back to open with its text kept as a draft.

Rules the board keeps (see .claude/skills/master-board/SKILL.md):
- No contact details, salary figures or self-ID answers on the board. The Salary floor line and the
  two lines that give the home city are never items, any line holding the home city is refused,
  and question text is scanned for pay figures.
- profile/bullet-examples.md is never read.
- Fact lines come from profile/facts.yaml (tools/board/facts.py): one board item per fact, so a Tsenta
  paragraph is one item per sentence. Lanes, keywords, keep and alt live only in facts.yaml: fold writes
  them there and leaves the master alone. Seed and fold refuse while facts.yaml is out of date.
- Status comes from the file: blank (no text), needs detail (a `_(confirm)_` note), confirmed.
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent.parent
MASTER = PROJECT / "profile" / "master-resume.md"
QUESTIONS = HERE / "questions.json"

LANES = {"A": "PS / Implementation", "B": "Solutions Engineer", "C": "GTM", "D": "AI builder",
         "E": "Analytics", "F": "TPM"}
GROUPS = {  # heading prefix -> (group id, title)
    "Tailoring rules": ("rules", "Tailoring rules"),
    "Targets": ("targets", "Targets"),
    "Adjacent tools": ("tools", "Adjacent tools"),
    "Experience": ("experience", "Experience"),
    "Answers to open questions": ("answers", "Answers to open questions"),
    "Skills": ("skills", "Skills"),
    "Education": ("education", "Education"),
    "Projects": ("projects", "Projects and side work"),
    "Stories": ("stories", "Stories for cover letters"),
}
GROUP_TITLES = {g: t for g, t in GROUPS.values()} | {"claims": "Probably direct claims"}
POLICY_GROUPS = {"rules", "targets", "claims"}
# Labels kept off the board entirely: the pay floor, and the two Targets lines that give the home city.
NEVER_ITEMS = ("Salary floor", "Current location", "Remote roles")
SINGLE_LINE_LABELS = ("Sales and SME work", "Salary floor")  # the watcher reads the first match only
ANSWERS_HEADING = "## Answers to open questions"
ANSWERS_INTRO = "Answers given on the résumé board. Each line is a fact the tailor may use."
MORE_FACTS_HEADER = "**More facts (facts the tailor may use):**"

# Extra prompts for important blanks, shown on the board's Questions view.
ASK = {  # fact id -> {"priority", "context", "unlocks"}: extra prompts for blanks that matter most
}

ROLE_RE = re.compile(r"^### (.+?) · (.+?) · (.+?)\s*$")
TSENTA_RE = re.compile(r"^\*\*Tsenta bullet:\*\* (.*)$")
FIELD_RE = re.compile(r"^(\s*)- \*\*(.+?):\*\*(.*)$")
PFIELD_RE = re.compile(r"^(\s+)- ([^:*_(\n]{1,60}): (.*)$")
PLAIN_RE = re.compile(r"^(\s*)- (.+)$")
STORY_RE = re.compile(r"^(\d+)\.(?: (.*))?$")
HOME_RE = re.compile(r"^\s*- Current location: (.+?)\s*$", re.M)
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PHONE_RE = re.compile(r"\(?\b\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b")
PAY_RE = re.compile(r"\$\s?\d|\b\d+(?:\.\d+)?\s?[kK]\b|\bsalary\b|\bcompensation\b|\bOTE\b|\bpay\b", re.I)
SELF_ID_RE = re.compile(r"\b(gender|race|ethnicity|hispanic|latino|veteran|disability|pronouns?)\b", re.I)


class FoldError(Exception):
    pass


# ---------- parsing and rendering ----------

def slug(s, n=48):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-z0-9]+", "-", s.lower().replace("&", " and ").replace("@", " ")).strip("-")
    return s[:n].rstrip("-") or "x"


def split_hint(body):
    m = re.match(r"^(.*?)\s*_\((.*)\)_\s*$", body)
    return (m.group(1).strip(), m.group(2)) if m else (body.strip(), "")


def join_body(text, hint):
    return " ".join(p for p in (text, f"_({hint})_" if hint else "") if p)


def role_id(company):
    return slug(" ".join(re.split(r"[\s@]+", company)[:2]))


def block_title(header):
    inner = header.strip().strip("*").rstrip(":")
    return re.split(r",| \(", inner, maxsplit=1)[0].strip()


def render_main(it):
    k, ind = it["kind"], it.get("indent", "")
    body = join_body(it["text"], it["hint"])
    if k == "tsenta":
        return f"**Tsenta bullet:** {body}"
    if k == "field":
        return f"{ind}- **{it['label']}:**" + (f" {body}" if body else "")
    if k == "pfield":
        return f"{ind}- {it['label']}: {body}"
    if k in ("fact", "line"):
        return f"{ind}- {body}"
    if k == "story":
        return f"{it['label'].split()[-1]}." + (f" {body}" if body else "")
    if k == "tool":
        raw = it.get("okRaw", "")
        ok_cell = raw if ("yes" in raw.lower()) == bool(it["ok"]) else ("yes" if it["ok"] else "")
        cells = [it["used"], it["claim"], it["strength"], it["why"], ok_cell]
        return "|" + "".join(f" {c.replace('|', '/')} |" if c else " |" for c in cells)
    raise ValueError(k)


def render_lines(it):
    return [render_main(it)]


def status_of(it):
    if it["group"] in POLICY_GROUPS or it["kind"] == "tool":
        return None
    if not it["text"]:
        return "blank"
    return "needs" if it["hint"].lower().startswith("confirm") else "confirmed"


def parse(text):
    """Return (items in file order, roles, line list). Each item knows its line index and span."""
    lines = text.split("\n")
    items, roles = [], []
    group = role = block = parent = None
    in_claims = False
    ids = set()

    def add(it, i):
        base, n = it["id"], 2
        while it["id"] in ids:
            it["id"], n = f"{base}-{n}", n + 1
        ids.add(it["id"])
        it.update(ln=i, span=1, line=lines[i], order=i, lanes=[], group=it.get("group", group), role=it.get("role", role))
        it.setdefault("hint", "")
        it.setdefault("indent", "")
        it["locked"] = render_main(it) != lines[i]  # never rewrite a line we can't reproduce exactly
        items.append(it)

    for i, l in enumerate(lines):
        if l.startswith("## "):
            title = l[3:].strip()
            group = next((g for p, (g, _) in GROUPS.items() if title.startswith(p)), None)
            role = block = parent = None
            in_claims = False
            continue
        if group is None:
            continue
        if not l.strip():
            if group == "experience":
                block = None
            continue
        if group == "experience" or group == "education":
            m = ROLE_RE.match(l)
            if m:
                role, block = role_id(m.group(1)), None
                roles.append({"id": role, "company": m.group(1), "title": m.group(2), "dates": m.group(3), "blocks": []})
                continue
            if group == "education" and role is None and not l.startswith("-"):
                role = "education"
                parts = l.split(" · ") + ["", ""]
                roles.append({"id": "education", "company": parts[0], "title": parts[1], "dates": parts[2],
                              "blocks": [], "education": True})
                continue
            m = TSENTA_RE.match(l)
            if m:
                t, h = split_hint(m.group(1))
                add({"id": f"{role}-tsenta", "kind": "tsenta", "label": "Tsenta bullet", "text": t, "hint": h}, i)
                continue
            if l.startswith("**") and "facts the tailor may use" in l:
                block = block_title(l)
                roles[-1]["blocks"].append({"title": block, "header": l})
                continue
        if group == "tools":
            if l.startswith("|"):
                cells = [c.strip() for c in l.strip().strip("|").split("|")]
                if l.startswith("|---") or cells[0] == "You used" or len(cells) != 5:
                    continue
                ok_raw = cells[4]
                add({"id": f"tool-{slug(cells[0], 28)}-{slug(cells[1].split()[0], 12)}", "kind": "tool",
                     "label": cells[0], "text": cells[1], "used": cells[0], "claim": cells[1], "strength": cells[2],
                     "why": cells[3], "ok": "yes" in ok_raw.lower(), "okRaw": ok_raw}, i)
                continue
            if l.startswith("**Probably direct claims"):
                in_claims = True
                continue
            if in_claims and (m := PLAIN_RE.match(l)):
                t, h = split_hint(m.group(2))
                add({"id": f"claim-{slug(t, 30)}", "group": "claims", "kind": "fact", "label": "", "text": t, "hint": h,
                     "indent": m.group(1)}, i)
            continue
        if group == "stories":
            m = STORY_RE.match(l)
            if m:
                t, h = split_hint(m.group(2) or "")
                add({"id": f"story-{m.group(1)}", "kind": "story", "label": f"Story {m.group(1)}", "text": t, "hint": h}, i)
            continue
        m = FIELD_RE.match(l)
        if m:
            ind, label, rest = m.group(1), m.group(2), m.group(3)
            if any(label.startswith(x) for x in NEVER_ITEMS):
                continue
            t, h = split_hint(rest)
            if not ind:
                parent = slug(label, 40)
            if group in ("experience", "education"):
                iid = f"{role}-{slug(label, 40)}"
            elif ind and parent:
                iid = f"{group}-{parent}-{slug(label, 40)}"
            else:
                iid = f"{group}-{slug(label, 40)}"
            add({"id": iid, "kind": "field", "label": label, "text": t, "hint": h, "indent": ind}, i)
            continue
        if group == "targets" and (m := PFIELD_RE.match(l)):
            if any(m.group(2).startswith(x) for x in NEVER_ITEMS):
                continue
            t, h = split_hint(m.group(3))
            add({"id": f"targets-{parent}-{slug(m.group(2), 40)}", "kind": "pfield", "label": m.group(2), "text": t,
                 "hint": h, "indent": m.group(1)}, i)
            continue
        m = PLAIN_RE.match(l)
        if m:
            t, h = split_hint(m.group(2))
            kind = "line" if group in POLICY_GROUPS else "fact"
            scope = role if group == "experience" else (f"{group}-{parent}" if m.group(1) and parent else group)
            words = slug(" ".join((t or h).split()[:5]), 32)
            add({"id": f"{scope}-{words}", "kind": kind, "label": "", "text": t, "hint": h, "indent": m.group(1),
                 "block": block if group == "experience" else None}, i)
            continue
    for n, it in enumerate(items):
        it["status"] = status_of(it)
        it["blank"] = not it["text"]
        after = it["ln"] + it["span"]  # the file's next line, which may be one kept off the board
        nested = after < len(lines) and re.match(r"^\s+- ", lines[after])
        if (it["group"] in POLICY_GROUPS and it["kind"] == "field" and not it["indent"] and not it["text"]
                and not it["hint"] and nested):
            it["heading"] = True  # a label that only introduces the nested lines under it
            it["blank"] = False
        it["mode"] = ("readonly" if it["locked"] or it.get("heading") else "tool" if it["kind"] == "tool"
                      else "policy" if it["group"] in POLICY_GROUPS else "fact")
        it.setdefault("block", None)
        if it["id"] in ASK:
            it["ask"] = {k: v for k, v in ASK[it["id"]].items() if k != "unlocks"}
            if "unlocks" in ASK[it["id"]]:
                it["unlocks"] = ASK[it["id"]]["unlocks"]
        elif it["blank"] and it["kind"] != "tool":
            it["ask"] = {"priority": 2}
    return items, roles, lines


# ---------- where each fact is used ----------

STOP = set("the and for with from into that this have has was were are you your our their them its into across "
           "using used use over about after before than then also each every more most".split())


def _stem(w):
    for suf in ("ing", "ed", "es", "s"):
        if len(w) > 4 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def toks(s):
    return {_stem(w) for w in re.findall(r"[a-z0-9]+", s.lower().replace("-", " ")) if len(w) >= 3 and w not in STOP}


def numbers(s):
    out = set()
    for n in re.findall(r"\d+(?:\.\d+)?", s.replace(",", "")):
        v = float(n)
        if v >= 10 and not (1900 <= v <= 2100):
            out.add(n)
    return out


def resume_docs():
    docs = []
    for p in sorted((PROJECT / "resumes" / "base").glob("*.yaml")):
        d = yaml.safe_load(p.read_text()) or {}
        docs.append((f"{(d.get('meta') or {}).get('lane', '?')} base", p, d))
    for p in sorted((PROJECT / "applications").glob("*/resume.yaml")):
        d = yaml.safe_load(p.read_text()) or {}
        m = d.get("meta") or {}
        dup = " (2)" if re.search(r"-2$", p.parent.name) else ""
        docs.append((f"{m.get('company', p.parent.name)} · {m.get('lane', '?')} · {p.parent.name[5:10]}{dup}", p, d))
    return docs


def bullet_text(b):
    return b.get("text", "") if isinstance(b, dict) else str(b)


def matches(fact, bullet):
    a, b = toks(fact), toks(bullet)
    inter = a & b
    if not inter:
        return False
    if numbers(fact) & numbers(bullet) and len(inter) >= 2:
        return True
    return len(inter) >= 3 and len(inter) / min(len(a), len(b)) >= 0.45


def norm_skill(s):
    return re.sub(r"\s*\([^)]*\)", "", s).strip().lower()


def attach_usage(items):
    docs = resume_docs()
    for it in items:
        it["usedIn"], it["usedCount"] = [], 0
        if it["blank"] or it["mode"] in ("tool", "policy"):
            continue
        hits = []
        for name, _, d in docs:
            if it["group"] == "skills":
                mine = [norm_skill(x) for x in it["text"].split(",") if x.strip()]
                theirs = [str(x) for g in (d.get("skills") or []) for x in (g.get("items") or [])]
                found = [t for t in theirs if any(m and (m == t.lower() or re.search(rf"\b{re.escape(m)}\b", t.lower()))
                                                  for m in mine)]
                if found:
                    hits.append({"doc": name, "text": ", ".join(found)[:160], "kind": "skills"})
                continue
            for e in d.get("experience") or []:
                if it["role"] and role_id(str(e.get("company", ""))) != it["role"]:
                    continue
                if not it["role"]:
                    continue
                for b in e.get("bullets") or []:
                    bt = bullet_text(b)
                    if matches(it["text"], bt):
                        hits.append({"doc": name, "text": bt[:160], "kind": "bullet"})
        it["usedIn"] = hits[:24]
        it["usedCount"] = len({h["doc"] for h in hits})


# ---------- privacy ----------

def private_values(text):
    """Values from the file that must never reach the board, wherever they appear (today: the home city)."""
    return [v for v in (m.group(1).strip() for m in HOME_RE.finditer(text)) if v and not v.startswith("_(")]


def _strings(obj):
    """Every string inside obj, keys excluded: what a document shows or carries."""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _strings(v)


def privacy_problems(items, questions, private=()):
    probs = []
    for it in items:
        blob = " ".join(_strings(it))  # every field, usedIn and seed included
        if EMAIL_RE.search(blob) or PHONE_RE.search(blob) or any(v in blob for v in private):
            probs.append(f"{it['id']}: looks like contact details")
        if SELF_ID_RE.search(blob):
            probs.append(f"{it['id']}: looks like a self-ID answer")
        if any(it.get("label", "").startswith(x) for x in NEVER_ITEMS):
            probs.append(f"{it['id']}: {it['label']} must stay off the board")
    for q in questions:
        blob = " ".join(_strings(q))
        if any(v in blob for v in private):
            probs.append(f"{q['id']}: looks like contact details")
        for rx, why in ((EMAIL_RE, "contact details"), (PHONE_RE, "contact details"), (PAY_RE, "pay figures"),
                        (SELF_ID_RE, "a self-ID question")):
            if rx.search(blob):
                probs.append(f"{q['id']}: looks like {why}")
        if any(q.get("label", "").startswith(x) for x in SINGLE_LINE_LABELS):
            probs.append(f"{q['id']}: label {q['label']!r} would add a second line the watcher reads")
    return probs


# ---------- facts.yaml ----------

def load_facts(text):
    """facts.yaml, after checking it is exactly what extract would write for this master text."""
    import facts as fx
    if not fx.in_sync(text):
        raise FoldError("profile/facts.yaml is out of date with the master: run python3 tools/board/facts.py extract")
    return fx.load()


def fact_source(it):
    """(scope, from) of the facts.yaml group a parsed line feeds, or None when the line isn't a fact."""
    if not it["text"]:
        return None
    if it["group"] == "experience" and it["kind"] == "tsenta":
        return it["role"], "tsenta"
    if it["group"] == "experience" and it["kind"] == "fact":
        return it["role"], "bullet"
    if it["group"] == "projects":
        return "projects", "project"
    if it["group"] == "stories" and it["kind"] == "story":
        return "stories", "story"
    return None


def facts_by_scope(facts):
    out = {}
    for r in facts["roles"]:
        for f in r["facts"]:
            out.setdefault((r["id"], f["from"]), []).append(f)
    for key in ("projects", "stories"):
        for f in facts[key]:
            out.setdefault((key, f["from"]), []).append(f)
    return out


def board_items(items, facts):
    """The parsed lines with each fact line replaced by one item per fact in facts.yaml (a Tsenta
    paragraph gives one item per sentence), carrying the fact's id, lanes, keywords, keep and alt."""
    queues = {k: list(v) for k, v in facts_by_scope(facts).items()}
    skills = {x["id"]: x for x in facts["skills"]}
    out = []
    for it in items:
        src = fact_source(it)
        if src is None:
            out.append({**it, "lanes": list(skills[it["id"]]["lanes"])} if it["id"] in skills else it)
            continue
        q = queues.get(src, [])
        if it["kind"] == "tsenta":
            take, queues[src] = q, []
            ok = " ".join(f["text"] for f in take) == it["text"]
        else:
            take = [q.pop(0)] if q else []
            ok = bool(take) and take[0]["text"] == it["text"]
        if not ok:
            raise FoldError(f"{it['id']}: facts.yaml doesn't match the master; run python3 tools/board/facts.py extract")
        for k, f in enumerate(take):
            out.append({**it, "id": f["id"], "text": f["text"], "fact": True, "from": f["from"],
                        "lanes": list(f["lanes"]), "keywords": list(f["keywords"]), "keep": bool(f["keep"]),
                        "alt": list(f["alt"]), "numbers": [str(n) for n in f["numbers"]],
                        "order": it["order"] + k / 100,
                        **({"sentence": k, "statusLocked": True, "status": "confirmed"}
                           if it["kind"] == "tsenta" else {})})
    return out


# ---------- seed ----------

def git(*args):
    return subprocess.run(["git", *args], cwd=PROJECT, capture_output=True, text=True).stdout.strip()


def blob_sha(text):
    data = text.encode()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def load_questions():
    return json.loads(QUESTIONS.read_text())


def doc_fields(it):
    keep = ["id", "group", "role", "block", "kind", "label", "text", "hint", "lanes", "status", "blank", "mode", "indent",
            "order", "usedIn", "usedCount", "ask", "unlocks", "used", "claim", "strength", "why", "ok",
            "fact", "from", "sentence", "statusLocked", "keywords", "keep", "alt", "numbers"]
    d = {k: it[k] for k in keep if k in it}
    d["lanesAllowed"] = bool(it.get("fact")) or (it["group"] == "skills" and it["kind"] == "field")
    d["seed"] = {"line": it["line"], "text": it["text"], "hint": it["hint"], "lanes": it["lanes"],
                 "status": it["status"], **({"ok": it["ok"], "claim": it["claim"]} if it["kind"] == "tool" else {}),
                 **({k: it[k] for k in ("keywords", "keep", "alt")} if it.get("fact") else {})}
    d.update(edited=False, removed=False, added=False)
    return d


def load_export(export_dir, collection):
    """Read docs saved by ArtifactData's out_dir. Returns {doc_id: (data, version)}."""
    out = {}
    d = Path(export_dir) / collection
    if not d.is_dir():
        return out
    for p in sorted(d.glob("*.json")):
        raw = json.loads(p.read_text())
        version = raw.get("version") if isinstance(raw, dict) else None
        data = raw.get("data") if isinstance(raw.get("data"), dict) else {
            k: v for k, v in raw.items() if k not in ("version", "doc_id", "_id", "path", "createTime", "updateTime")}
        out[raw.get("doc_id") or raw.get("id") or p.stem] = (data, version)
    return out


def build_seed(text=None):
    text = MASTER.read_text() if text is None else text
    items, roles, _ = parse(text)
    items = board_items(items, load_facts(text))
    attach_usage(items)
    questions = load_questions()
    probs = privacy_problems(items, questions, private_values(text))
    if probs:
        raise FoldError("privacy scan failed:\n  " + "\n  ".join(probs))
    return items, roles, questions, text


def question_doc(q, n):
    return {"id": q["id"], "prompt": q["prompt"], "context": q.get("context", ""), "label": q["label"],
            "goesUnder": q.get("goesUnder"), "sources": q.get("sources", []), "priority": q.get("priority", 1),
            "order": n, "status": "open", "answer": ""}


def seed(out_dir, prev_dir=None, report_path=None, versions_path=None):
    """Write board documents and plan.json. With prev_dir (a full out_dir export of the board), only
    documents that differ are written, each pinned to the version given in versions_path
    ({"items/<id>": n, "questions/<id>": n, "meta/board": n}); the export files carry no versions."""
    items, roles, questions, text = build_seed()
    out = Path(out_dir)
    for sub in ("items", "questions", "meta"):
        (out / sub).mkdir(parents=True, exist_ok=True)
        for old in (out / sub).glob("*.json"):
            old.unlink()
    prev = {c: {k: d for k, (d, _) in load_export(prev_dir, c).items()} if prev_dir else {}
            for c in ("items", "questions", "meta")}
    versions = json.loads(Path(versions_path).read_text()) if versions_path else {}
    report = json.loads(Path(report_path).read_text()) if report_path else {}
    folded_i, folded_q = set(report.get("folded_items", [])), set(report.get("folded_questions", []))
    dropped_q = set(report.get("dropped_questions", []))
    handled_i, handled_q = folded_i | set(report.get("dropped_items", [])), folded_q | dropped_q
    if prev_dir:
        if not prev["meta"]:
            raise FoldError(f"{prev_dir} has no meta/board.json; export the whole board first")
        pending = [i for i, d in prev["items"].items() if d.get("edited") and i not in handled_i]
        pending += [q for q, d in prev["questions"].items() if d.get("status") == "answered" and q not in handled_q]
        if pending:
            raise FoldError("unfolded board edits exist; fold them first (or fold --drop them after telling "
                            "the user): " + ", ".join(pending))

    writes, missing = [], []

    def pin(collection, doc_id):
        v = versions.get(f"{collection}/{doc_id}")
        if v is None:
            missing.append(f"{collection}/{doc_id}")
        return {"if_version": v} if v is not None else {}

    def put(collection, doc_id, data, always=False):
        p = out / collection / f"{doc_id}.json"
        p.write_text(json.dumps(data, ensure_ascii=False, indent=1))
        old = prev[collection].get(doc_id)
        if old is not None and old == data and not always:
            return
        w = {"op": "set", "collection": collection, "doc_id": doc_id, "file_path": str(p)}
        if old is not None:
            w.update(pin(collection, doc_id))
        writes.append(w)

    docs = [doc_fields(it) for it in items]
    if prev["items"]:
        # Keep each existing document's order so unchanged documents stay unchanged after lines move;
        # new ones slot between their neighbours.
        known = [prev["items"][d["id"]].get("order") if d["id"] in prev["items"] else None for d in docs]
        last = -1.0
        for n, d in enumerate(docs):
            if known[n] is not None:
                d["order"] = last = known[n]
            else:
                nxt = next((k for k in known[n + 1:] if k is not None), last + 2)
                d["order"] = last = (last + nxt) / 2
    for d in docs:
        put("items", d["id"], d)
    for n, q in enumerate(questions):
        d = question_doc(q, n)
        old = prev["questions"].get(q["id"])
        if old:
            if q["id"] in dropped_q:
                # Open again, with the dropped answer kept as a draft so the user doesn't retype it.
                d["answer"] = old.get("answer", "")
                if old.get("goesUnder") is not None:
                    d["goesUnder"] = old["goesUnder"]
            elif q["id"] in folded_q or old.get("status") == "folded":
                d.update(status="folded", answer=old.get("answer", ""), goesUnder=old.get("goesUnder", d["goesUnder"]))
                for k in ("answeredAt", "foldedAt"):
                    if k in old:
                        d[k] = old[k]
                d.setdefault("foldedAt", datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
            elif old.get("status") == "skipped":
                d["status"] = "skipped"
        put("questions", q["id"], d)
    new_ids = {it["id"] for it in items}
    for i in prev["items"]:
        if i not in new_ids:
            writes.append({"op": "delete", "collection": "items", "doc_id": i, **pin("items", i)})
    qids = {q["id"] for q in questions}
    for i, d in prev["questions"].items():
        if i not in qids and d.get("status") in ("open", "skipped", None):
            writes.append({"op": "delete", "collection": "questions", "doc_id": i, **pin("questions", i)})
    rel = str(MASTER.relative_to(PROJECT)) if MASTER.is_relative_to(PROJECT) else None
    import facts as fx
    meta = {"title": "Master résumé", "seedSha": blob_sha(text), "factsSha": blob_sha(fx.FACTS.read_text()),
            "seedCommit": git("log", "-1", "--format=%h", "--", rel) if rel else "",
            "seedClean": bool(rel) and not git("status", "--porcelain", "--", rel),
            "seededAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "lanes": LANES, "groups": [{"id": g, "title": t} for g, t in GROUP_TITLES.items()], "roles": roles,
            "itemCount": len(items), "questionCount": len(questions)}
    put("meta", "board", meta, always=True)
    if missing:
        raise FoldError("these documents changed and need their current versions in --versions "
                        "(read them from the export listing): " + ", ".join(missing))
    chunks = [writes[i:i + 50] for i in range(0, len(writes), 50)]
    (out / "plan.json").write_text(json.dumps(chunks, ensure_ascii=False, indent=1))
    return items, questions, chunks


# ---------- fold ----------

def _noop_edit(d):
    """An added line that was removed again or left empty: there is nothing to write."""
    return bool(d.get("added")) and (bool(d.get("removed")) or not _clean(d.get("text")))


def _noop_answer(q):
    return not _clean(q.get("answer"))


def _clean(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def merged(cur, d):
    """The file item `cur` with the board's edits from doc `d` applied."""
    it = dict(cur)
    seed = d.get("seed") or {}
    if cur["kind"] == "tool":
        it["claim"] = _clean(d.get("claim", cur["claim"]))
        it["ok"] = bool(d.get("ok", cur["ok"]))
        return it
    text = _clean(d.get("text", cur["text"]))
    hint = _clean(d.get("hint", seed.get("hint", cur["hint"])))
    if hint == seed.get("hint", cur["hint"]) and not seed.get("text") and text:
        hint = ""  # a filled blank drops its prompt
    st = d.get("status")
    if text and cur["group"] not in POLICY_GROUPS:
        if st == "needs" and not hint.lower().startswith("confirm"):
            hint = f"confirm. {hint}" if hint else "confirm"
        elif st == "confirmed" and hint.lower().startswith("confirm"):
            hint = re.sub(r"^confirm[.;:,]?\s*", "", hint, flags=re.I)
    it.update(text=text, hint=hint)
    return it


def new_item(group, role, kind, label, text, lanes=(), hint="", indent=""):
    return {"group": group, "role": role, "kind": kind, "label": _clean(label), "text": _clean(text), "hint": hint,
            "indent": indent, "lanes": sorted({x for x in lanes if x in LANES})}


def _fold(text, edits, answers, facts):
    """Apply board edits to the master text. Returns (new_text, folded item ids, folded question ids, plan),
    where plan holds what only facts.yaml keeps: which facts were edited, removed and added, and the
    lanes, keywords, keep and alt the board changed."""
    import facts as fx
    items, roles, lines = parse(text)
    by_id = {it["id"]: it for it in items}
    ops, conflicts, done_i, done_q = [], [], [], []
    seq = 0
    scopes = facts_by_scope(facts)
    fact_of = {f["id"]: (scope, f) for (scope, _), fs in scopes.items() for f in fs}
    plan = {"edited": {}, "removed": [], "added": [], "meta": {}, "added_meta": [], "skill_lanes": {}}
    tsenta = {}  # role -> {fact id: new text, or None when removed}
    META = ("lanes", "keywords", "keep", "alt")

    def op(start, end, new):
        nonlocal seq
        seq += 1
        ops.append((start, end, seq, new))

    def end_of(its):
        return max(x["ln"] + x["span"] for x in its)

    touched = set()
    adds = {}  # (group, role, kind) -> list of new items

    for d in edits:
        if d.get("added"):
            if _noop_edit(d):
                continue
            g = d.get("group") or ("experience" if d.get("role") else "answers")
            kind = "field" if _clean(d.get("label")) else "fact"
            it = new_item(g, d.get("role"), kind, d.get("label", ""), d["text"])
            adds.setdefault((g, d.get("role") if g in ("experience", "education") else None, kind), []).append(it)
            if fact_source(it):  # a new fact for facts.yaml: a bullet, or a project line
                plan["added"].append(it["text"])
                plan["added_meta"].append((it["text"], {k: d[k] for k in META if k in d}))
            done_i.append(d["id"])
            continue
        if d["id"] in fact_of:
            scope, f = fact_of[d["id"]]
            seed = d.get("seed") or {}
            if f["text"] != seed.get("text"):
                conflicts.append(f"{d['id']}: the fact changed in the master since the board was seeded\n"
                                 f"    file:  {f['text']}\n    board: {seed.get('text')}")
                continue
            new = _clean(d.get("text", f["text"]))
            gone = bool(d.get("removed")) or not new
            if f["from"] == "tsenta":
                if gone or new != f["text"]:
                    tsenta.setdefault(scope, {})[f["id"]] = None if gone else new
            else:
                cur = next((it for it in items if fact_source(it) == (scope, f["from"]) and it["text"] == f["text"]), None)
                if cur is None:
                    conflicts.append(f"{d['id']}: its line is no longer in the master")
                    continue
                if cur["locked"]:
                    conflicts.append(f"{d['id']}: this line can't be rewritten safely; edit it in the file")
                    continue
                touched.add(cur["id"])
                if gone:
                    op(cur["ln"], cur["ln"] + cur["span"], [])
                else:
                    lines_new = render_lines(merged(cur, d))
                    if lines_new != [cur["line"]]:
                        op(cur["ln"], cur["ln"] + cur["span"], lines_new)
            if gone:
                plan["removed"].append(f["id"])
            else:
                if new != f["text"]:
                    plan["edited"][f["id"]] = new
                ch = {k: d[k] for k in META if k in d and d[k] != seed.get(k, f.get(k))}
                if ch:
                    plan["meta"][f["id"]] = ch
            done_i.append(d["id"])
            continue
        cur = by_id.get(d["id"])
        if cur is None:
            conflicts.append(f"{d['id']}: the line is no longer in the file")
            continue
        if cur["line"] != (d.get("seed") or {}).get("line"):
            conflicts.append(f"{d['id']}: the file line changed since the board was seeded\n    file:  {cur['line']}\n"
                             f"    board: {(d.get('seed') or {}).get('line')}")
            continue
        if cur["locked"]:
            conflicts.append(f"{d['id']}: this line can't be rewritten safely; edit it in the file")
            continue
        touched.add(cur["id"])
        if cur["group"] == "skills" and "lanes" in d and d["lanes"] != (d.get("seed") or {}).get("lanes"):
            plan["skill_lanes"][cur["id"]] = d["lanes"]
        if d.get("removed") or (cur["kind"] == "fact" and not _clean(d.get("text", cur["text"]))):
            op(cur["ln"], cur["ln"] + cur["span"], [])
        else:
            m = merged(cur, d)
            op(cur["ln"], cur["ln"] + cur["span"], render_lines(m))
            if fact_source(cur) is None and fact_source(m):  # a filled blank that is a fact: a story, a project
                plan["added"].append(m["text"])
                plan["added_meta"].append((m["text"], {k: d[k] for k in META if k in d}))
        done_i.append(d["id"])

    for role, ch in tsenta.items():  # one rewrite per Tsenta paragraph, however many sentences changed
        cur = by_id.get(f"{role}-tsenta")
        sents = [f for f in scopes.get((role, "tsenta"), [])]
        if cur is None or " ".join(f["text"] for f in sents) != cur["text"]:
            conflicts.append(f"{role}: its Tsenta paragraph doesn't match facts.yaml")
            continue
        want = [ch.get(f["id"], f["text"]) if f["id"] in ch else f["text"] for f in sents]
        want = [w for w in want if w]
        para = " ".join(want)
        if not want:
            conflicts.append(f"{role}: every Tsenta sentence would be removed; edit the file instead")
        elif fx.split_sentences(para) != want:
            conflicts.append(f"{role}: after these edits the Tsenta paragraph splits into different sentences. "
                             "End each sentence with . ! or ? and start the next with a capital letter:\n    " + para)
        else:
            touched.add(cur["id"])
            op(cur["ln"], cur["ln"] + cur["span"], render_lines({**cur, "text": para}))

    for q in answers:
        if _noop_answer(q):
            continue
        ans = _clean(q.get("answer"))
        label, role = _clean(q.get("label")), q.get("goesUnder")
        if any(label.startswith(x) for x in SINGLE_LINE_LABELS):
            conflicts.append(f"{q['id']}: label {label!r} would add a second line the watcher reads")
            continue
        target = q.get("target") or next((it["id"] for it in items if role and it["role"] == role and
                                          it["kind"] == "field" and it["label"] == label and it["blank"]), None)
        if target:
            cur = by_id.get(target)
            if cur is None or target in touched:
                conflicts.append(f"{q['id']}: its line {target} is missing or also edited on the board")
                continue
            touched.add(target)
            op(cur["ln"], cur["ln"] + cur["span"], render_lines(merged(cur, {"text": ans, "seed": {"text": "", "hint": cur["hint"]}})))
        else:
            g = "experience" if role and role != "education" else ("education" if role == "education" else "answers")
            adds.setdefault((g, role if g != "answers" else None, "field"), []).append(
                new_item(g, role, "field", label, ans, q.get("lanes", [])))
        done_q.append(q["id"])

    for (g, role, kind), news in adds.items():
        rows = [ln for it in news for ln in render_lines(it)]
        scope = [it for it in items if it["group"] == g and (role is None or it["role"] == role)]
        if g == "experience":
            if role not in {r["id"] for r in roles}:
                conflicts.append(f"added item under unknown role {role!r}")
                continue
            if kind == "fact":
                block = [it for it in scope if it["kind"] == "fact"]
                if block:
                    op(end_of(block), end_of(block), rows)
                else:
                    anchor = [it for it in scope if it["kind"] == "tsenta"] or scope
                    op(end_of(anchor), end_of(anchor), ["", MORE_FACTS_HEADER, *rows])
            else:
                fields = [it for it in scope if it["kind"] == "field"] or scope
                op(end_of(fields), end_of(fields), rows)
        elif g == "answers":
            if scope:
                op(end_of(scope), end_of(scope), rows)
            else:
                at = next((i for i, l in enumerate(lines) if l.startswith("## Skills")), None)
                if at is None:
                    conflicts.append("no '## Skills' heading to put the answers section before")
                    continue
                op(at, at, [ANSWERS_HEADING, ANSWERS_INTRO, *rows, ""])
        elif scope:
            op(end_of(scope), end_of(scope), rows)
        else:
            conflicts.append(f"nowhere to add items in group {g!r}")

    if conflicts:
        raise FoldError("nothing written; resolve these first:\n  " + "\n  ".join(conflicts))
    # Bottom-up. At one index, replace the existing line first, then insert (in the order the inserts were made).
    ops.sort(key=lambda o: (o[0], o[1] > o[0], o[2]), reverse=True)
    out = list(lines)
    for start, end, _, new in ops:
        out[start:end] = new
    new_text = "\n".join(out)
    added = [l for l in new_text.split("\n") if l not in set(lines)]
    bad = [l for l in added if EMAIL_RE.search(l) or PHONE_RE.search(l)]
    if bad:
        raise FoldError("nothing written; new lines look like contact details:\n  " + "\n  ".join(bad))
    for lab in SINGLE_LINE_LABELS:
        if len(re.findall(rf"^\s*-\s*\*\*{re.escape(lab)}", new_text, re.M)) > 1:
            raise FoldError(f"nothing written; there would be two '{lab}' lines")
    return new_text, done_i, done_q, plan


def fold_text(text, edits, answers, facts=None):
    """Apply board edits to the master text. Returns (new_text, folded item ids, folded question ids)."""
    if facts is None:
        import facts as fx
        facts = fx.build(text, fx.load())[0]
    return _fold(text, edits, answers, facts)[:3]


def fold_all(text, facts, edits, answers):
    """Fold into both files in memory. Returns (new master text, new facts, folded item ids, folded
    question ids, facts report). Raises FoldError, with nothing written, if either can't be built."""
    import facts as fx
    new_text, done_i, done_q, plan = _fold(text, edits, answers, facts)
    old_ids = {f["id"] for f in fx.all_facts(facts)}
    try:
        new_facts, frep = fx.build(new_text, facts, plan=plan)
        fx.apply_meta(new_facts, new_text, plan["meta"], plan["added_meta"], plan["skill_lanes"], old_ids)
    except fx.ExtractError as e:
        raise FoldError(f"nothing written; {e}")
    return new_text, new_facts, done_i, done_q, frep


def fold(export_dir, report_path, dry_run=False, drop=()):
    """Fold the exported edits and answers into the file. Ids in drop are left out (after telling the user);
    they and no-op edits (an added line removed again, an empty answer) are listed as dropped in the report,
    so a refresh resets them instead of refusing."""
    import facts as fx
    text = MASTER.read_text()
    facts = load_facts(text)
    meta = load_export(export_dir, "meta").get("board", ({}, None))[0]

    def pending(collection, test):
        return [{**d, "id": d.get("id") or k} for k, (d, _) in load_export(export_dir, collection).items() if test(d)]

    all_edits = pending("items", lambda d: d.get("edited"))
    all_answers = pending("questions", lambda d: d.get("status") == "answered")
    drop = set(drop)
    unknown = drop - {d["id"] for d in all_edits + all_answers}
    if unknown:
        raise FoldError("--drop names nothing pending on the board: " + ", ".join(sorted(unknown)))
    edits = [d for d in all_edits if d["id"] not in drop]
    answers = [q for q in all_answers if q["id"] not in drop]
    new_text, new_facts, done_i, done_q, frep = fold_all(text, facts, edits, answers)
    new_yaml = fx.dump(new_facts)
    dropped = {d["id"]: _clean(d.get("text")) for d in all_edits if d["id"] in drop or _noop_edit(d)}
    dropped_q = {q["id"]: _clean(q.get("answer")) for q in all_answers if q["id"] in drop or _noop_answer(q)}
    report = {"folded_items": done_i, "folded_questions": done_q,
              "dropped_items": sorted(dropped), "dropped_questions": sorted(dropped_q),
              "dropped_text": {**dropped, **dropped_q}, "before_sha": blob_sha(text),
              "after_sha": blob_sha(new_text), "seed_sha": meta.get("seedSha"),
              "file_changed_since_seed": bool(meta.get("seedSha")) and meta.get("seedSha") != blob_sha(text),
              "facts_changed": frep["changed"], "facts_new": frep["new"], "facts_retired": frep["retired"],
              "facts_yaml_changed": new_yaml != fx.FACTS.read_text()}
    if not dry_run:
        MASTER.write_text(new_text)
        fx.FACTS.write_text(new_yaml)
        Path(report_path).parent.mkdir(parents=True, exist_ok=True)
        Path(report_path).write_text(json.dumps(report, indent=1))
    return new_text, report


# ---------- cli ----------

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    s = sub.add_parser("seed")
    s.add_argument("--out", default=".board/seed")
    s.add_argument("--prev")
    s.add_argument("--report")
    s.add_argument("--versions")
    f = sub.add_parser("fold")
    f.add_argument("--export", required=True)
    f.add_argument("--report", default=".board/fold-report.json")
    f.add_argument("--dry-run", action="store_true")
    f.add_argument("--drop", default="", help="comma-separated ids of board edits or answers to leave out; "
                                              "tell the user first")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "check":
            items, roles, questions, text = build_seed()
            locked = [it["id"] for it in items if it["locked"]]
            same, _, _ = fold_text(text, [], [])
            print(f"{len(items)} items, {len(roles)} roles, {len(questions)} questions; "
                  f"{sum(it['blank'] for it in items)} blank, {sum(it['status'] == 'needs' for it in items)} need detail")
            print("round trip: " + ("byte-identical" if same == text else "CHANGED"))
            print("locked lines: " + (", ".join(locked) if locked else "none"))
            print("privacy scan: clean")
            print("facts.yaml: in sync with the master")
            return 0 if same == text else 1
        if a.cmd == "seed":
            items, questions, chunks = seed(a.out, a.prev, a.report, a.versions)
            print(f"wrote {len(items)} items, {len(questions)} questions and meta/board to {a.out}; "
                  f"{sum(len(c) for c in chunks)} writes in {len(chunks)} batch(es): {a.out}/plan.json")
            return 0
        if a.cmd == "fold":
            _, report = fold(a.export, a.report, a.dry_run, [x.strip() for x in a.drop.split(",") if x.strip()])
            if report["file_changed_since_seed"]:
                print("note: the file changed since the board was seeded; lines were matched by id and exact text")
            for k, v in report["dropped_text"].items():
                print(f"dropped {k}: {v or '(empty)'}")
            print(f"folded {len(report['folded_items'])} item edits and {len(report['folded_questions'])} answers"
                  + (" (dry run, nothing written)" if a.dry_run else f"; report: {a.report}"))
            if not a.dry_run:
                import facts as fx
                print(subprocess.run(["git", "diff", "--", str(MASTER.relative_to(PROJECT)),
                                      str(fx.FACTS.relative_to(PROJECT))], cwd=PROJECT,
                                     capture_output=True, text=True).stdout or "(no changes)")
            return 0
    except FoldError as e:
        print(f"FAIL {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
