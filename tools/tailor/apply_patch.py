"""Apply Claude's patch.yaml to a draft (design, Phase 2: patch).

Validation rejects outright: unknown fields (a summary among them: résumés have none since 2026-11-26); more than
4 rewordings; a rewording of a bullet that isn't on the page; a number the bullet didn't have; a
named tool (a vocabulary term with a capital letter, or a listed lowercase tool), a tool-like token or another
capitalized word that neither the bullet nor that role's own master lines name; a rewording that keeps under 45%
of the bullet's words; skill labels or items that aren't the candidates'; a fit verdict that
doesn't open with apply, stretch or skip and a reason. Then the page is refilled around
the patched text (a longer rewording can push a candidate off), built and checked. On any failure every draft file
is restored byte for byte.
"""
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent))
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "render"))
import bank as bank_mod  # noqa: E402
import check  # noqa: E402
import draft as draft_mod  # noqa: E402
import fill as fill_mod  # noqa: E402
import keywords  # noqa: E402
from watcher.followups import STEPS  # noqa: E402

FIELDS = {"rewordings", "skills", "notes", "verdict", "asks"}
# The fit verdict, as the skill writes it in notes.md: apply, stretch or skip, a colon, then the reason.
VERDICT = re.compile(r"^(apply|stretch|skip)\s*[:\-–—]\s*\S.{3,}$", re.I)
FILES = ("resume.yaml", "resume.pdf", "resume.html", "profile.json", "notes.md", "draft.json", "brief.md", "check.txt")
MAX_REWORDINGS = 4


@dataclass
class PatchResult:
    ok: bool
    errors: list = field(default_factory=list)


CAP = re.compile(r"(?<![\w'])([A-Z][A-Za-z0-9.+#/-]*[A-Za-z0-9+#])")
MIN_KEPT = 0.45  # real rewordings of one fact keep at least 0.47 of the bullet's words (624 pairs, 2026-11-22)
# The other direction: a rewording can keep every word of the bullet and still add a claim ("…, improving team
# velocity"). At least this share of its content words must come from the bullet or that role's master lines.
# Real rewordings: lowest 0.50, 1st percentile 0.56 (756 bank pairs, 2026-11-27).
MIN_SOURCED = 0.5


def _not_tools(vocab):
    return {x.lower() for x in vocab.get("_not_tools") or []}


def _named(term, vocab):
    """A tool or other proper name: any capital letter (SQL, gRPC, Power BI) or a listed lowercase tool (dbt)."""
    if term.lower() in _not_tools(vocab):
        return False
    return any(c.isupper() for c in term) or term in (vocab.get("_lowercase_tools") or [])


def _caps(text):
    """Capitalized words that don't start a sentence: brand names the vocabulary doesn't know (Pinecone)."""
    out = []
    for sent in re.split(r"(?<=[.!?:;])\s+", (text or "").strip()):
        for m in CAP.finditer(sent):
            if m.start() and m.group(1) not in out:
                out.append(m.group(1))
    return out


def _in(word, text):
    return re.search(rf"(?<![a-z0-9]){re.escape(word.lower())}", text.lower()) is not None


def _names(text, vocab):
    """(named vocabulary terms, other tool-like or capitalized words) in text."""
    k = keywords.extract(text, vocab)
    nt = _not_tools(vocab)
    terms = [t for t in k.terms if _named(t, vocab)]
    words = [w for w in dict.fromkeys(k.unknown + _caps(text)) if w.lower() not in nt
             and not any(w.lower() in t.lower() for t in terms)]
    return terms, words


def rewording_errors(e, text, bank, vocab):
    """Same fact, same scope: no new number; every named tool or capitalized word is in the bullet or that role's
    master lines; the rewording keeps at least MIN_KEPT of the bullet's words; and at least MIN_SOURCED of its own
    words come from the bullet or those lines."""
    errs = [f"{e.id}: number {n} isn't in that bullet" for n in sorted(check.numbers_in(text) - set(e.numbers))]
    lines = bank.role_lines.get(e.role, "")
    role_terms = set(keywords.extract(lines, vocab).terms)
    terms, words = _names(text, vocab)
    for t in terms:
        if t not in e.keywords and t not in role_terms:
            errs.append(f"{e.id}: {t} isn't named by that bullet or {e.role[0]}'s master lines")
    src = e.text + "\n" + lines
    for w in words:
        if not _in(w, src):
            errs.append(f"{e.id}: {w} isn't named by that bullet or {e.role[0]}'s master lines")
    kept = bank_mod.trace_share(e.text, text)
    if kept < MIN_KEPT:
        errs.append(f"{e.id}: the rewording keeps too little of the bullet ({round(100 * kept)}% of its words); "
                    "reword the same fact")
    sourced = bank_mod.trace_share(text, src)
    if sourced < MIN_SOURCED:
        errs.append(f"{e.id}: the rewording adds too much that the bullet and {e.role[0]}'s master lines don't say "
                    f"(only {round(100 * sourced)}% of its words come from them); cut the added claim")
    return errs


def validate(patch, dj, bank, vocab):
    errs = []
    if not isinstance(patch, dict):
        return ["patch.yaml must be a mapping"]
    extra = set(patch) - FIELDS
    if "summary" in extra:
        errs.append("summary: résumés have no summary or headline; remove the field (PATCH-RULES.md)")
        extra.discard("summary")
    if extra:
        errs.append(f"unknown fields: {sorted(extra)}")
    by_id = {e.id: e for e in bank.entries}
    on_page = {p["entry_id"] for p in dj["picks"] if p["filled"]}
    rws = patch.get("rewordings") or []
    if len(rws) > MAX_REWORDINGS:
        errs.append(f"{len(rws)} rewordings; at most 4")
    for rw in rws:
        rid, text = str((rw or {}).get("id")), str((rw or {}).get("text") or "")
        if rid not in on_page or rid not in by_id:
            errs.append(f"{rid}: not on the page")
            continue
        errs += rewording_errors(by_id[rid], text, bank, vocab)
    cand = {i for s in dj["candidate_skills"] for i in s["items"]}
    for s in patch.get("skills") or []:
        for item in (s or {}).get("items") or []:
            if item not in cand:
                errs.append(f"skill item {item!r} isn't a candidate skill")
        label = str((s or {}).get("label") or "")
        if label not in {c["label"] for c in dj["candidate_skills"]}:
            errs.append(f"skills label {label!r} isn't one of the candidate labels; keep them as written")
    if not VERDICT.match(_verdict(patch)):
        errs.append("verdict: write one line, apply, stretch or skip, a colon, then the reason (PATCH-RULES.md)")
    notes = patch.get("notes") or []
    if not isinstance(notes, list) or not all(isinstance(x, str) for x in notes):
        errs.append("notes must be a list of strings")
    asks = patch.get("asks") or []
    if not isinstance(asks, list) or not all(isinstance(a, str) and a in STEPS for a in asks):
        errs.append(f"asks must be a list of {', '.join(STEPS)}")
    return errs


def _verdict(patch):
    return " ".join(str(patch.get("verdict") or "").split())


def with_verdict(notes, line):
    """notes.md with a "## Fit verdict" section under its title line, where the service and finish read it."""
    title, _, rest = notes.partition("\n")
    return f"{title}\n\n## Fit verdict\n{line}\n\n{rest.lstrip(chr(10))}"


def _prefill_doc(current, dj, bank, rewordings):
    new_text = {str(r["id"]): str(r["text"]).strip() for r in rewordings}
    exp = []
    for r in current["experience"]:
        role = [r["company"], r["title"]]
        ps = [p for p in dj["picks"] if p["role"] == role]
        bullets = []
        for p in ps:
            if p["required"]:
                t = new_text.get(p["entry_id"], p["text"])
                bullets.append({"text": t, "keep": True} if p.get("keep") else t)
        exp.append({**{k: r[k] for k in ("company", "title", "dates")}, "bullets": bullets or r["bullets"],
                    "candidates": [new_text.get(p["entry_id"], p["text"]) for p in ps if not p["required"]]})
    return {**current, "experience": exp}


def apply_patch(folder, patch, bank, vocab, pages=None, build=None, run_check=None):
    folder = Path(folder)
    dj = json.loads((folder / "draft.json").read_text())
    errs = validate(patch, dj, bank, vocab)
    if errs:
        return PatchResult(False, errs)
    saved = {n: (folder / n).read_bytes() if (folder / n).exists() else None for n in FILES}

    def restore():
        for n, data in saved.items():
            p = folder / n
            if data is None:
                p.unlink(missing_ok=True)
            else:
                p.write_bytes(data)

    try:
        current = yaml.safe_load((folder / "resume.yaml").read_text())
        doc = _prefill_doc(current, dj, bank, patch.get("rewordings") or [])
        if patch.get("skills"):
            doc["skills"] = patch["skills"]
        # The draft's scores, under each bullet's final wording: without them the newest roles fill the page first.
        reworded = {str(r["id"]): str(r["text"]).strip() for r in patch.get("rewordings") or []}
        scores = {reworded.get(p["entry_id"], p["text"]): p["score"] for p in dj["picks"] if "score" in p}
        filled, left = fill_mod.fill(doc, pages or fill_mod.render_pages, scores)
        (folder / "resume.yaml").write_text(yaml.safe_dump(filled, sort_keys=False, allow_unicode=True, width=1000))
        ok, out, trimmed = (build or draft_mod._run_build)(folder)
        if not ok:
            restore()
            return PatchResult(False, ["FAIL build.py: " + out.strip()[-500:]])
        built = yaml.safe_load((folder / "resume.yaml").read_text())
        page_texts = {fill_mod.build.bullet_text(b) for r in built["experience"] for b in r["bullets"]}
        new_text = {str(r["id"]): str(r["text"]).strip() for r in patch.get("rewordings") or []}
        for p in dj["picks"]:
            p["filled"] = new_text.get(p["entry_id"], p["text"]) in page_texts
        lines = ["", "## Patch", f"- Rewordings: {', '.join(new_text) or 'none'}"]
        lines += [f"- LEFT OUT after the patch: {t}" for t in left] + [f"- TRIMMED after the patch: {t}" for t in trimmed]
        lines += [f"- Check: {n}" for n in patch.get("notes") or []]
        lines += [f"- Left for the user: {STEPS[a]}" for a in patch.get("asks") or []]
        notes = with_verdict((folder / "notes.md").read_text(), _verdict(patch))
        (folder / "notes.md").write_text(notes.rstrip("\n") + "\n" + "\n".join(lines) + "\n")
        (folder / "draft.json").write_text(json.dumps(dj, indent=1))
        passed, cout = (run_check or draft_mod._run_check)(folder)
        if not passed:
            restore()
            return PatchResult(False, [l for l in cout.splitlines() if l.startswith("FAIL")] or ["FAIL check.py"])
        (folder / "check.txt").write_text(cout + "\n")
        return PatchResult(True, [])
    except (Exception, SystemExit):  # a hung render (build.die exits) or a bad file leaves the draft as it was
        restore()
        raise
