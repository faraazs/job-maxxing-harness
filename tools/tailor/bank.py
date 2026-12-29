"""Bullet bank for the draft engine: every bullet already approved in a résumé, traced to the master.

Sources: profile/extra-bullets.yaml (reviewed bullets, each with its lanes), resumes/base/*.yaml and the dated
applications/<date>-*/resume.yaml (folders starting with "_" are skipped). Each bullet is checked against profile/master-resume.md the way check.py checks a résumé: its role
(company, title, dates) must be a master role, and every number must appear in the master's fact lines. A
bullet that no longer traces is dropped and counted, never used. The bank is invalid (`problems`) only when a
master role has no entry left.

profile/facts.yaml (schema 1, from the résumé board), when given and current with the master, adds the user's
lanes and keep flags to linked entries, and short Tsenta sentences as extra candidates. It is never written.
"""
import hashlib
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "render"))
import check  # noqa: E402
import keywords  # noqa: E402

YEARS = re.compile(r"\b\d+\+?\s*(?:years|yrs)\b", re.I)
MAX_FACT_WORDS = 30


@dataclass(frozen=True)
class Entry:
    id: str
    role: tuple
    text: str
    lanes: frozenset
    keywords: frozenset
    numbers: tuple
    uses: int
    keep: bool
    source: str


@dataclass
class Bank:
    entries: list = field(default_factory=list)
    dropped: list = field(default_factory=list)
    problems: list = field(default_factory=list)
    role_order: list = field(default_factory=list)
    role_lines: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)
    master_text: str = ""  # the whole master résumé


def norm(text):
    return re.sub(r"\s+", " ", text.lower()).strip().rstrip(".")


def entry_id(text):
    return "b" + hashlib.sha1(norm(text).encode()).hexdigest()[:10]


def _tokens(text):
    return {t for t in re.findall(r"[a-z0-9]+", text.lower()) if len(t) >= 3}


STOP = {"the", "and", "for", "with", "from", "that", "this", "into", "their", "over", "were", "have", "been", "when",
        "which", "while", "using", "used", "across", "new", "our", "its", "each", "every", "all"}
MIN_TRACE = 0.35  # real bank 2026-11-22: lowest share 0.44, 10th percentile 0.67


def trace_share(text, lines):
    """Share of a bullet's content words that its role's master lines also use."""
    words = {t for t in _tokens(text) if t not in STOP and not t.isdigit()}
    return len(words & _tokens(lines)) / len(words) if words else 1.0


def _jaccard(a, b):
    a, b = _tokens(a), _tokens(b)
    return len(a & b) / len(a | b) if a | b else 0.0


def _start(dates):
    m = re.search(r"([A-Z][a-z]{2})\w*\s+(\d{4})", dates) or re.search(r"(\d{4})", dates)
    if not m:
        return datetime.min
    if len(m.groups()) == 2:
        try:
            return datetime.strptime(f"{m.group(1)} {m.group(2)}", "%b %Y")
        except ValueError:
            return datetime(int(m.group(2)), 1, 1)
    return datetime(int(m.group(1)), 1, 1)


def _role_lines(text):
    out, cur, buf = {}, None, []
    exp = text[text.index("## Experience"):] if "## Experience" in text else text
    for line in exp.splitlines():
        m = re.match(r"^### (.+?) · (.+?) · (.+?)\s*$", line)
        if m or (line.startswith("## ") and cur):
            if cur:
                out[cur] = "\n".join(buf)
            cur, buf = ((m.group(1).strip(), m.group(2).strip()) if m else None), []
            continue
        if cur:
            buf.append(line)
    if cur:
        out[cur] = "\n".join(buf)
    return out


def _blob_sha(path):
    data = Path(path).read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _sources(root, exclude=()):
    extra = root / "profile" / "extra-bullets.yaml"  # reviewed bullets for master facts no résumé has used yet
    if extra.exists():
        yield "base:extra", extra
    for p in sorted((root / "resumes" / "base").glob("*.yaml")):
        yield f"base:{p.stem}", p
    for p in sorted((root / "applications").glob("[0-9]*/resume.yaml")):
        if p.parent.name not in exclude:
            yield f"app:{p.parent.name}", p


def load_retired(root):
    """Compiled patterns from profile/retired-wordings.yaml: bullet wordings the person no longer wants on a résumé."""
    path = Path(root) / "profile" / "retired-wordings.yaml"
    if not path.exists():
        return []
    return [re.compile(p, re.I) for p in (yaml.safe_load(path.read_text()) or {}).get("patterns") or []]


def build_bank(root, vocab, facts_path=None, exclude=()):
    """exclude: application folder names to leave out (leave-one-out tests)."""
    root = Path(root)
    master = root / "profile" / "master-resume.md"
    mtext, roles, fact_lines, *_ = check.master_facts(master)
    allowed = check.numbers_in("\n".join(fact_lines))
    patterns = load_retired(root)
    retired = lambda text: any(p.search(text) for p in patterns)
    master_roles = {(c, t): d for c, t, d in roles}
    bank = Bank(role_order=[(c, t) for c, t, d in sorted(roles, key=lambda r: _start(r[2]), reverse=True)],
                role_lines=_role_lines(mtext), master_text=mtext)
    acc = {}  # norm text -> dict
    for source, path in _sources(root, exclude):
        d = yaml.safe_load(path.read_text()) or {}
        lane = (d.get("meta") or {}).get("lane")
        for r in d.get("experience") or []:
            role = (str(r.get("company", "")).strip(), str(r.get("title", "")).strip())
            role_ok = master_roles.get(role) == str(r.get("dates", "")).strip()
            for b in r.get("bullets") or []:
                text = (b.get("text") if isinstance(b, dict) else str(b)).strip()
                keep = source.startswith("base:") and bool(isinstance(b, dict) and b.get("keep"))  # spec: base résumés only
                if not role_ok:
                    bank.dropped.append(f"{role[0]} · {role[1]}: role not in master ({source})")
                    continue
                bad = sorted(check.numbers_in(text) - allowed)
                low = trace_share(text, bank.role_lines.get(role, "")) < MIN_TRACE
                if bad or YEARS.search(text) or low:
                    why = f"number {bad[0]} not in master" if bad else "years claim" if YEARS.search(text) \
                        else "wording no longer in the master's lines for that role"
                    bank.dropped.append(f"{entry_id(text)}: {why} ({source})")
                    continue
                if retired(text):
                    bank.dropped.append(f"{entry_id(text)}: retired wording ({source})")
                    continue
                k = norm(text)
                e = acc.setdefault(k, {"text": text, "role": role, "lanes": set(), "uses": 0, "keep": False, "source": source})
                e["uses"] += 1
                e["keep"] |= keep
                if source.startswith("base:") and isinstance(b, dict) and b.get("lanes"):
                    e["lanes"] |= set(b["lanes"])
                elif lane:
                    e["lanes"].add(lane)
    if facts_path and Path(facts_path).exists():
        facts = yaml.safe_load(Path(facts_path).read_text()) or {}
        if (facts.get("source") or {}).get("sha") != _blob_sha(master):
            bank.notes.append("facts_stale")
        else:
            for fr in facts.get("roles") or []:
                role = (fr.get("company"), fr.get("title"))
                for f in fr.get("facts") or []:
                    fnums = set(f.get("numbers") or [])
                    for e in acc.values():
                        if e["role"] == role and ((fnums and fnums & check.numbers_in(e["text"]))
                                                  or _jaccard(e["text"], f["text"]) >= 0.5):
                            e["lanes"] |= set(f.get("lanes") or [])
                            e["keep"] |= bool(f.get("keep"))
                    text = f["text"].strip()
                    if (f.get("from") == "tsenta" and not retired(text) and len(text.split()) <= MAX_FACT_WORDS
                            and norm(text) not in acc
                            and role in master_roles and not (check.numbers_in(text) - allowed)):
                        acc[norm(text)] = {"text": text, "role": role, "lanes": set(f.get("lanes") or []), "uses": 0,
                                           "keep": bool(f.get("keep")), "source": f"fact:{f['id']}"}
    for e in acc.values():
        bank.entries.append(Entry(id=entry_id(e["text"]), role=e["role"], text=e["text"], lanes=frozenset(e["lanes"]),
                                  keywords=frozenset(keywords.extract(e["text"], vocab).terms),
                                  numbers=tuple(sorted(check.numbers_in(e["text"]))), uses=e["uses"], keep=e["keep"],
                                  source=e["source"]))
    have = {e.role for e in bank.entries}
    bank.problems = [f"role {c} · {t}: no bank entry left" for c, t in bank.role_order if (c, t) not in have]
    return bank
