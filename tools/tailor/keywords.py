"""Posting keywords against a canonical vocabulary (tools/tailor/vocab.yaml), and keyword coverage.

Matching: case-insensitive on word boundaries, with an optional plain plural; terms listed under
`_case_sensitive`, and any of 2 letters or fewer, match only as written. Where matches overlap, the longest
wins, so "Claude Code" doesn't also count as "Claude". Each canonical term counts once, in first-seen order.
`unknown` holds CamelCase and letter-plus-digit tokens outside the vocabulary (tool-like names to review);
plain capitalized words are left out because places and names look the same.
"""
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

DEFAULT = Path(__file__).resolve().parent / "vocab.yaml"
EDGE = r"A-Za-z0-9"
TOOLISH = re.compile(r"(?<![\w.])(?:[a-z]+[A-Z][A-Za-z]*|[A-Z][a-z]+[A-Z][A-Za-z]*|[A-Za-z]+\d+[A-Za-z0-9]*)(?![\w])")


@dataclass
class Keywords:
    terms: list = field(default_factory=list)
    unknown: list = field(default_factory=list)


def load_vocab(path=DEFAULT):
    return yaml.safe_load(Path(path).read_text())


def _pattern(term, case_sensitive):
    body = re.escape(term).replace(r"\ ", r"[\s-]+")
    plural = "(?:s|es)?" if len(term) >= 4 and term[-1].isalpha() and term[-1] not in "sS" else ""
    flags = 0 if case_sensitive else re.I
    return re.compile(rf"(?<![{EDGE}]){body}{plural}(?![{EDGE}])", flags)


@lru_cache(maxsize=8)
def _compiled(frozen):
    vocab = dict(frozen)
    cs = set(vocab.get("_case_sensitive") or [])
    out = []
    for canon, syns in vocab.items():
        if canon.startswith("_"):
            continue
        for t in [canon] + list(syns or []):
            out.append((canon, t, _pattern(t, t in cs or canon in cs or len(t) <= 2)))
    return out


def _freeze(vocab):
    return tuple((k, tuple(v) if isinstance(v, list) else v) for k, v in vocab.items())


def extract(text, vocab, exclude=()):
    """exclude: names (such as the posting's own company) never reported as unknown."""
    text = text or ""
    hits = []
    for canon, term, rx in _compiled(_freeze(vocab)):
        for m in rx.finditer(text):
            hits.append((m.start(), m.end(), canon))
    hits.sort(key=lambda h: (-(h[1] - h[0]), h[0]))
    taken, kept = [], []
    for s, e, canon in hits:
        if any(s < te and ts < e for ts, te in taken):
            continue
        taken.append((s, e))
        kept.append((s, canon))
    terms = []
    for _, canon in sorted(kept):
        if canon not in terms:
            terms.append(canon)
    known = {t.lower() for c, t, _ in _compiled(_freeze(vocab))}
    known |= {x.lower() for x in (vocab.get("_not_tools") or [])}
    known |= {w.lower() for name in exclude for w in re.findall(r"[A-Za-z0-9]+", name or "")}
    known |= {(name or "").replace(" ", "").lower() for name in exclude}
    covered = [range(s, e) for s, e in taken]
    unknown = []
    for m in TOOLISH.finditer(text):
        tok = m.group(0)
        if tok.lower() in known or any(m.start() in r for r in covered) or tok in unknown:
            continue
        unknown.append(tok)
    return Keywords(terms, unknown)


def coverage(posting_kw, resume_text, vocab):
    """(matched, total): posting terms the résumé also has, over posting terms plus unknown tool-like tokens."""
    have = set(extract(resume_text, vocab).terms)
    return sum(t in have for t in posting_kw.terms), len(posting_kw.terms) + len(posting_kw.unknown)
