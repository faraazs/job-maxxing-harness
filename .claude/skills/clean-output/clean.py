#!/usr/bin/env python3
"""Strip the mechanical leftovers that mark text as pasted out of a chat window: chat lines around the
text ("Here's a draft:", "Let me know if you'd like changes"), AI attribution lines ("Generated with
Claude", "Co-Authored-By: Claude"), invisible and unusual Unicode characters, and typographic quotes and
ellipses that a person typing into a web form wouldn't produce.

It never rewrites a sentence. Style tells (word choice, rhythm, em dashes) belong to the writing-rules
skill and its lint; this script only reports the em dashes it sees.

Usage:
  python3 .claude/skills/clean-output/clean.py <file>            # report; exit 1 if anything needs cleaning
  python3 .claude/skills/clean-output/clean.py <file> --write    # clean the file in place; exit 0
  python3 .claude/skills/clean-output/clean.py - < draft.txt     # print the cleaned text; report on stderr
  add --keep-quotes to leave curly quotes, apostrophes and the ellipsis character alone
"""
import argparse
import re
import sys
import unicodedata
from pathlib import Path

# Characters that render as nothing. Removed outright.
INVISIBLE = (
    {0x00AD, 0x034F, 0x061C, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x180E, 0x200B, 0x200C, 0x200D, 0x200E, 0x200F,
     0x2060, 0x2061, 0x2062, 0x2063, 0x2064, 0x206A, 0x206B, 0x206C, 0x206D, 0x206E, 0x206F, 0x3164, 0xFEFF,
     0xFFA0}
    | set(range(0x202A, 0x202F))   # bidi embeddings and overrides
    | set(range(0x2066, 0x206A))   # bidi isolates
    | set(range(0xFE00, 0xFE10))   # variation selectors
    | set(range(0xE0000, 0xE0080))  # tag characters
    | set(range(0xE0100, 0xE01F0))  # variation selectors supplement
)
# Spaces that look like a space but aren't one.
ODD_SPACES = {0x00A0, 0x1680, 0x2000, 0x2001, 0x2002, 0x2003, 0x2004, 0x2005, 0x2006, 0x2007, 0x2008, 0x2009,
              0x200A, 0x202F, 0x205F, 0x3000}
LINE_BREAKS = {0x2028: "\n", 0x2029: "\n\n", 0x0085: "\n", 0x000B: "\n", 0x000C: "\n"}
# Hyphens and minus signs that look like "-". En and em dashes are left alone: dates use the en dash, and
# an em dash needs a rewrite, not a swap (the writing-rules lint fails it).
HYPHENS = {0x2010: "-", 0x2011: "-", 0x2012: "-", 0x2043: "-", 0x2212: "-", 0xFE63: "-", 0xFF0D: "-"}
QUOTES = {0x2018: "'", 0x2019: "'", 0x201A: "'", 0x201B: "'", 0x2032: "'", 0x02BC: "'",
          0x201C: '"', 0x201D: '"', 0x201E: '"', 0x201F: '"', 0x2033: '"', 0x00AB: '"', 0x00BB: '"',
          0x2026: "..."}

DRAFT_NOUN = (r"(?:draft|version|letter|cover letter|answer|response|reply|email|e-mail|message|rewrite|revision|"
              r"option|bullet|bullets|summary|text)s?")
# Lines that open a chat reply rather than the text itself. Only removed from the top of the text.
OPENERS = [
    rf"(?:sure|certainly|absolutely|of course|great|okay|ok|happy to help)\b[!,.]?\s*(?:here|below|i've|i have)\b.*",
    rf"(?:sure|certainly|absolutely|of course)[!.]?",
    rf"here(?:'s| is| are)\b(?=.*\b{DRAFT_NOUN}\b).{{0,120}}",
    rf"below (?:is|are)\b(?=.*\b{DRAFT_NOUN}\b).{{0,120}}",
    rf"i(?:'ve| have) (?:written|drafted|revised|updated|rewritten|tightened|put together)\b.{{0,120}}",
    r"#{1,6}\s+\S.*",                 # a markdown heading
    r"\*\*[^*\n]{1,80}\*\*:?",         # a bold-only title line
    r"(?:```|~~~)\s*\w*",             # a code fence
    r"(?:-{3,}|\*{3,}|_{3,})",        # a horizontal rule
]
# Lines that close a chat reply. Only removed from the bottom. Kept narrow on purpose: "Let me know if
# Tuesday works" is a person's line and stays.
CLOSERS = [
    r"(?:let me know|tell me) if (?:you(?:'d| would) like|you want|you need)\b.*\b(?:me to|change|changes|edit|edits|"
    r"tweak|tweaks|adjust|adjustments|different|another|version|shorter|longer|revis\w*|tone)\b.*",
    r"(?:i hope|hope) (?:this|that) helps\b.*",
    r"feel free to (?:adjust|edit|tweak|modify|change|personali[sz]e|customi[sz]e)\b.*",
    r"would you like (?:me to|a|any)\b.*",
    r"(?:if you(?:'d| would) like|if you want|if needed),? i (?:can|could)\b.*",
    r"(?:want|shall) i\b.*\?",
    r"want me to\b.*",
    r"(?:happy|glad) to (?:adjust|revise|tweak|shorten|lengthen|edit|make (?:any )?changes|help)\b.*",
    r"\(?(?:word count|words|character count|note|notes)\s*[:=(].{0,120}",
    r"(?:```|~~~)",
    r"(?:-{3,}|\*{3,}|_{3,})",
]
# Attribution lines, removed wherever they appear. A line must be only the attribution (short), so a
# sentence about building something with Claude's API is never touched.
ATTRIBUTION = [
    r"(?:🤖\s*)?generated (?:with|by|using|via) \[?(?:claude|anthropic|chatgpt|openai|gpt-?\d|gemini|copilot)\b.{0,60}",
    r"co-authored-by:\s*.{0,40}\b(?:claude|anthropic|chatgpt|openai|copilot|gemini)\b.*",
    r"claude-session:\s*\S+",
    r"\S*claude\.ai/code/session_\S*",
    r"(?:written|drafted|created|made|composed|edited|polished) (?:with|by|using) (?:the help of |help from )?"
    r"(?:claude|anthropic|chatgpt|openai|gemini|copilot|an ai\b|ai\b).{0,30}",
    r"sent (?:from|with|via) (?:claude|chatgpt|gemini|copilot)\b.{0,30}",
    r"this (?:text|letter|email|message|draft|answer) was (?:generated|written|drafted) (?:with|by|using)\b.{0,60}",
]
WRAP = r"^\s*[\[(_*>]*\s*(?:{})\s*[\])_*.]*\s*$"


def _compile(pats):
    return [re.compile(WRAP.format(p), re.I) for p in pats]


OPENER_RE, CLOSER_RE, ATTR_RE = _compile(OPENERS), _compile(CLOSERS), _compile(ATTRIBUTION)


def _name(cp):
    return f"U+{cp:04X} {unicodedata.name(chr(cp), '').lower() or 'unnamed'}"


def _short(line):
    line = line.strip()
    return line if len(line) <= 70 else line[:67] + "..."


def _swap_chars(text, quotes):
    out, counts = [], {}
    for ch in text:
        cp = ord(ch)
        if cp in INVISIBLE:
            rep, kind = "", "invisible"
        elif cp in ODD_SPACES:
            rep, kind = " ", "odd space"
        elif cp in LINE_BREAKS:
            rep, kind = LINE_BREAKS[cp], "odd line break"
        elif cp in HYPHENS:
            rep, kind = HYPHENS[cp], "look-alike hyphen"
        elif quotes and cp in QUOTES:
            rep, kind = QUOTES[cp], "curly quote or ellipsis"
        else:
            out.append(ch)
            continue
        out.append(rep)
        counts.setdefault(kind, {}).setdefault(cp, 0)
        counts[kind][cp] += 1
    changes = []
    for kind, by_cp in counts.items():
        n = sum(by_cp.values())
        detail = ", ".join(f"{_name(cp)} x{c}" for cp, c in sorted(by_cp.items()))
        verb = "removed" if kind == "invisible" else "replaced"
        changes.append(f"{verb} {n} {kind} character(s): {detail}")
    return "".join(out), changes


def _trim_edges(lines, changes):
    def blank(i):
        return not lines[i].strip()

    while lines and blank(0):
        lines.pop(0)
    while lines and blank(-1):
        lines.pop()
    changed = True
    while changed and lines:
        changed = False
        if any(r.match(lines[0]) for r in OPENER_RE):
            changes.append(f"removed opening chat line: {_short(lines.pop(0))!r}")
            changed = True
        elif any(r.match(lines[-1]) for r in CLOSER_RE):
            changes.append(f"removed closing chat line: {_short(lines.pop())!r}")
            changed = True
        while lines and blank(0):
            lines.pop(0)
        while lines and blank(-1):
            lines.pop()
    return lines


def clean(text, quotes=True, edges=True):
    """Return (cleaned text, list of changes, list of notes). Changes don't list whitespace tidying (trailing
    spaces, double spaces, extra blank lines), which the cleaned text still has. Notes need a person: nothing is
    changed for them.

    edges=False leaves the first and last lines alone (for text that isn't a whole document, like one bullet)."""
    changes = []
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text, char_changes = _swap_chars(text, quotes)
    changes += char_changes
    lines = text.split("\n")
    kept = []
    for line in lines:
        if any(r.match(line) for r in ATTR_RE):
            changes.append(f"removed attribution line: {_short(line)!r}")
        else:
            kept.append(line)
    if edges:
        kept = _trim_edges(kept, changes)
    stripped = [l.rstrip() for l in kept]
    out = re.sub(r"\n{3,}", "\n\n", "\n".join(stripped))
    out = re.sub(r"(?<=\S) {2,}(?=\S)", " ", out)
    if edges and out:
        out += "\n"
    notes = []
    if "—" in out:
        notes.append(f"{out.count(chr(0x2014))} em dash(es) left: rewrite each one (writing-rules lint fails them)")
    return out, changes, notes


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("file", help="a text file, or - for stdin")
    ap.add_argument("--write", action="store_true", help="clean the file in place")
    ap.add_argument("--keep-quotes", action="store_true", help="leave curly quotes and the ellipsis character")
    a = ap.parse_args()
    stdin = a.file == "-"
    raw = sys.stdin.read() if stdin else Path(a.file).read_text(encoding="utf-8")
    out, changes, notes = clean(raw, quotes=not a.keep_quotes)
    log = sys.stderr if stdin else sys.stdout
    for c in changes:
        print("CLEAN", c, file=log)
    for n in notes:
        print("NOTE", n, file=log)
    if stdin:
        sys.stdout.write(out)
        sys.exit(0)
    if a.write:
        if out != raw:
            Path(a.file).write_text(out, encoding="utf-8")
        print("clean:", f"WROTE ({len(changes)} change(s))" if out != raw else "already clean", file=log)
        sys.exit(0)
    print("clean:", f"FAIL ({len(changes)} change(s) needed; run with --write)" if changes else "PASS", file=log)
    sys.exit(1 if changes else 0)


if __name__ == "__main__":
    main()
