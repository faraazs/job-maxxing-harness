---
name: resume-tailor
description: Use when making a tailored one-page résumé PDF and Tsenta profile.json for a job posting (job mode), or a base résumé for lane A–F (base mode). Also use when a résumé runs to two pages, a profile.json salary or location answer needs setting, or a posting's keywords need matching against the master résumé.
---

# Résumé tailor

Tailor hard for the posting's keywords, using only facts from `profile/master-resume.md`. The scripts enforce the hard rules; your job is the judgment: which true facts to lead with, and in whose words.

**Never read `profile/bullet-examples.md`.** It is a writing guide full of placeholders, not facts. **Never call a Tsenta tool**; the profile template is cached at `resumes/base/tsenta-profile.json`. Contact details are personal data: previews, screenshots and scratch copies of the résumé or profile stay inside the application folder (or `resumes/`), never in a scratchpad or anywhere else.

## Job mode (one posting)

1. Read `.claude/skills/writing-rules/SKILL.md` and follow it for every line you write.
2. Read `profile/master-resume.md`, the posting, and [reference/facts.md](reference/facts.md). Read it before writing a word: it says what counts as a fact.
3. Create the folder and write `posting.md` first, both exactly as in [reference/posting-md.md](reference/posting-md.md). Then start `notes.md` from [reference/notes-template.md](reference/notes-template.md) and fill it in as you go.
4. Decide lane, location line, work mode and salary max with [reference/location-salary.md](reference/location-salary.md). If it says stop, write the reason in `notes.md` and stop.
5. List the posting's keywords (rule in the notes template). The posting is the only keyword source; `tools/tailor/vocab.yaml` lists the tool names and synonyms the scripts recognize.
6. Write `resume.yaml` in the format in [reference/resume-yaml.md](reference/resume-yaml.md), with bullets shaped per [reference/bullets.md](reference/bullets.md).
7. Run `python3 tools/render/build.py applications/<folder>`. It renders, fits to one page (trimming low-value bullets if needed, never a role, never below 10.5pt), and writes `profile.json`. Never hand-edit `profile.json` or `resume.html`; change the YAML and rebuild. Then fill the page in one pass with ranked `candidates` and `tools/render/fill.py`, per "Fill the page" in [reference/bullets.md](reference/bullets.md). Copy any `TRIMMED:` and `LEFT OUT:` lines from the final run into `notes.md`. If `check.py` reports 8-word runs shared with `bullet-examples.md`, reword the runs it quotes; never open that file, not even from a script.
8. Finish `notes.md`: every keyword matched or missed, every number with its source line, swaps (none unless a row says yes), the questions for the user, and last the fit verdict (rules in the notes template).
9. Run `python3 tools/render/check.py applications/<folder>`. It also runs the writing-rules lint on the résumé text, so don't run `lint.py` on the YAML. Fix every FAIL in the YAML or notes, rebuild, re-check until `RESULT: PASS`. Read each WARN and resolve it or explain it in `notes.md`.

## Base mode (lane letter, no posting)

Same steps, except: skip `posting.md` and the salary; keywords come from three or four real postings for the lane that the person picks or you find with them; write `resumes/base/<letter>-<lane>.yaml` (A-implementation, B-solutions, C-gtm, D-ai-builder, E-analytics, F-tpm), with `meta.mode: base`, `meta.lane`, `meta.work_mode: remote`, and the home line from `watcher/config/places.yaml` as the location line; write `resumes/base/<letter>-<lane>-notes.md` with the same starred headings (no salary line); run `build.py` and `check.py` on the YAML path (no profile.json is made). Lane D gets one YAML per sub-lane if asked (`D-fde`, `D-applied-ai`, `D-harness`). After a base résumé changes, show the user the rebuilt PDF.

## Red flags: stop and fix

| You're about to… | Instead |
|---|---|
| Add a tool, platform or protocol the posting wants (dbt, Salesforce, SAML, REST APIs, Docker, TypeScript) | Only if the master résumé's facts name it, or its Adjacent-tools row says **yes**. Otherwise list it under "Keywords missed" with what would unlock it |
| Write "N+ years", a count of clients or hospitals, or any total you worked out | No. Numbers come only from the master résumé's fact lines |
| Write a summary, profile line or headline ("Solutions Engineer \| …") at the top | None: the page is name row, Experience, Skills, Education. Put the posting's nouns in the bullets; titles held stay exact |
| Drop a role, or the font, to fit one page | Let `build.py` trim bullets; shorten a long bullet |
| Fill a gap with what's "probably true" from the Tsenta summary or general knowledge of the role | Leave it out and ask in `notes.md` |
