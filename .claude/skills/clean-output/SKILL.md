---
name: clean-output
description: Use before any text written in the person's voice leaves the machine (cover letter, application answer, email draft, résumé text), and when text pasted from a chat still has "Here's a draft" lines, "Generated with Claude" or Co-Authored-By lines, hidden Unicode characters or curly quotes.
---

# Clean output

Text copied out of a chat window carries leftovers a person typing it would never produce: a "Here's the revised letter:" line on top, a "Let me know if you'd like a different tone" line at the bottom, a "Generated with Claude" footer, a zero-width space or a non-breaking space in the middle, curly quotes in a web form. A recruiter spots the first three at a glance; the rest shows up the moment the text is pasted somewhere that renders it differently. This skill strips them mechanically. It never rewrites a sentence.

Style is a separate job: word choice, rhythm, em dashes and the other prose tells belong to `.claude/skills/writing-rules/SKILL.md`. Run this skill first, then that lint.

## What it removes

| Kind | Examples | What happens |
|---|---|---|
| Chat lines on top | "Sure! Here's a tightened version:", "Below is the draft", "I've revised the letter to…", a markdown heading or bold title, a code fence, a `---` rule | Removed, only from the top of the text |
| Chat lines at the bottom | "Let me know if you'd like changes", "I hope this helps", "Feel free to tweak", "Want me to shorten it?", "Word count: 312" | Removed, only from the bottom. A person's own line ("Let me know if Tuesday works") stays |
| Attribution lines | "🤖 Generated with Claude Code", "Co-Authored-By: Claude …", "Claude-Session: …", "_Drafted with Claude_", "(Written with the help of ChatGPT)" | Removed wherever they sit, when the line is only the attribution. A sentence about the person's own work with an AI tool stays |
| Invisible characters | zero-width space, zero-width joiner, byte-order mark, soft hyphen, word joiner, bidi marks, tag characters, variation selectors | Removed |
| Look-alike spaces and hyphens | non-breaking space, narrow no-break space, thin space, non-breaking hyphen, minus sign | Replaced with a plain space or `-` |
| Typographic quotes | ‘ ’ “ ” and the … character | Replaced with `'`, `"` and `...` (skip with `--keep-quotes`) |

En dashes stay (date ranges use them). Em dashes are reported, not swapped: each needs a rewrite, and the writing-rules lint fails them.

## How to run it

- A file: `python3 .claude/skills/clean-output/clean.py <file> --write` cleans it in place and lists each change. Without `--write` it only reports and exits 1 if anything needs cleaning.
- Text that isn't a file yet, like an email body: `python3 .claude/skills/clean-output/clean.py - <<'EOF'` … `EOF` prints the cleaned text on stdout and the changes on stderr. Use the printed text.
- `tools/render/check.py` runs it on every application folder: the cover letter must be clean, and the résumé text must have no invisible or odd characters (fix those in the YAML).

Read each `CLEAN` line it prints. If it removed a line you meant to keep, put the line back in other words and run it again.

## Attribution in commits and pull requests

Claude Code adds a `Co-Authored-By` trailer to commits and a "Generated with Claude Code" line to pull requests by default. In the person's own copy of this repo they can turn that off in `.claude/settings.local.json` (just them) or `.claude/settings.json` (everyone on the repo):

```json
{ "attribution": { "commit": "", "pr": "", "sessionUrl": false } }
```

Claude Code v2.1.281 and later also take `"attribution": false`. Ask the person before you change their settings.

## What this skill doesn't do

Since August 2026, Claude's text also carries a statistical watermark: a pattern in word choice that only Anthropic's key can read ([Anthropic's explainer](https://www.anthropic.com/news/claude-text-watermark)). Nothing in this skill touches it, and no step here should try to. The way to make application text the person's own is the one the writing rules already ask for: their facts, in their words, checked by them.
