# Existing Claude skills and plugins: writing, résumés, cover letters, de-AI rules

Checked 2026-11-19. Metadata (licence, last push, stars) comes from the GitHub API through `gh api`, not from directory sites. Directory sites gave stale or conflicting star counts. Nothing was installed. "Last update" is the repo's last push unless a path-level commit date is given.

**Already installed here:** `superpowers` (including `writing-skills`), `anthropic-skills:docx`, `anthropic-skills:pdf`, `anthropic-skills:skill-creator` and `anthropic-skills:docs`. You need nothing new to build, test or export the two skills.

## Summary table

| Skill | Licence | Last update | Stars | Verdict |
|---|---|---|---|---|
| blader/humanizer | MIT | 2026-11-19 (pin `a32f24407364`) | 71.3k | **Adapt** (main source for the de-AI pass) |
| conorbronsdon/avoid-ai-writing | MIT | 2026-11-18 (pin `a5d6bae7c0d7`) | 5.8k | **Adapt** (source-fidelity contract, word tiers) |
| hardikpandya/stop-slop | MIT | 2026-03-17 | 19.1k | Skip as a dependency; borrow the scoring rubric |
| adewale/anti-slop-writing | MIT | 2026-11-15 | 23 | Skip (only partly reviewed; one useful principle) |
| obra/the-elements-of-style (`writing-clearly-and-concisely`) | Public domain per `package.json`; no LICENSE file | Skill path 2025-10-18; repo 2026-08-12 | 633 | **Adapt** (composition rules only, not the 12k-token reference) |
| anthropics/skills: `docx`, `pdf`, `skill-creator`, `internal-comms` | Apache-2.0 (each has its own LICENSE.txt) | repo 2026-11-16 | 197.7k | **Adopt** as installed (output files and skill building) |
| anthropics/skills: `doc-coauthoring` | No LICENSE file in the skill folder, and no repo-level licence | 2025-12-04 | n/a | Adapt the idea only (reader test) |
| obra/superpowers (`writing-skills`) | MIT | 2026-11-03 | 322k | **Adopt** as installed (process for writing and testing skills) |
| varunr89/resume-tailoring-skill | MIT | 2026-03-01 | 889 | **Adapt** (experience-discovery interview, truth-preserving rule) |
| santifer/career-ops | MIT | 2026-11-19 | 83.8k | **Adapt** ideas; don't install |
| jezweb/claude-skills `resume-cover-letter` | MIT | Skill path 2026-05-13 | 1.1k | **Adapt** (regional format table, section order by seniority) |
| Paramchoudhary/ResumeSkills | MIT | 2026-06-19 | 3.3k | Mostly skip; skim `career-changer-translator` |
| proficientlyjobs/proficiently-claude-skills | MIT per README; no LICENSE file | Skill paths 2026-02-24 | 465 | Skip |
| ComposioHQ/awesome-claude-skills `tailored-resume-generator` | README badge says Apache-2.0; GitHub reports no licence file | Skill path 2026-01-11 | (list: 79.9k) | Skip |
| borghei/Claude-Skills `resume-tailor` | MIT + Commons Clause (not open source; no resale) | repo 2026-11-08 | 1.2k | Skip |

---

## De-AI and style skills

### blader/humanizer
- **URL:** https://github.com/blader/humanizer (SKILL.md v4.0.0+, pushed 2026-11-19, the day of this check)
- **Licence:** MIT
- **What it does:** It rewrites text to remove 26 numbered AI-writing patterns in six groups: staging, rhythm, inflation, formatting, leftovers and wrong reader. Each pattern has watch-for phrases and a before/after pair. The source is Wikipedia's "Signs of AI writing", and the README credits it. It has three modes: pasted text, file and embedded.
- **Quality:** High. It is the most maintained and most specific of the group. It ranks patterns by strength (§1–5 justify an edit on one sighting; "weak alone" patterns need company), and that ranking prevents over-editing. It also has a voice-sample override and a "check you didn't drop facts" step.
- **Risk for résumés:** The 4.0.0 changelog reverses the old no-invention rule. The skill now *adds a specific detail it knows to be true* where text is generic. In a résumé or cover letter that is a fabrication risk, because the model will "know" plausible numbers.
- **Verdict:** **Adapt, don't adopt.**
  - Copy the pattern taxonomy and the strength ranking, rewritten for résumé genre (see `anti-ai-prose-rules.md`).
  - Replace its "add a detail" step with "ask the user or cut".
  - Pin to commit `a32f24407364` if you vendor anything. It changes daily.

### conorbronsdon/avoid-ai-writing
- **URL:** https://github.com/conorbronsdon/avoid-ai-writing (SKILL.md v3.39.0)
- **Licence:** MIT
- **What it does:**
  - It audits and rewrites in three modes: detect, rewrite and edit-in-place.
  - It has voice profiles (casual, professional, technical, warm, blunt) and context profiles (LinkedIn, blog, docs and so on). There is no résumé profile.
  - It ranks findings by severity (P0–P2).
  - It ships a JS detector and an 870-line `references/patterns.md`.
- **Quality:** High rigor, heavy. Two parts are worth taking:
  - **Source-fidelity contract.** Every factual addition must come from the source or the user. Keep quantities, negation and certainty. When a fix needs a fact you lack, flag it or ask.
  - **Tier 1A vs 1B split.** 1A is "AI frequency marker" words. 1B is "clarity edits" (wordiness), which it explicitly says are *not* evidence of AI. It measured 1B against 257 paragraphs of pre-2023 human prose. It also admits its 1A frequency claims are inherited, not measured.
- **Verdict:** **Adapt.** Lift the source-fidelity contract almost verbatim into both skills (MIT, keep the notice). Lift the 1A/1B distinction. Skip the detector and the profile machinery.

### hardikpandya/stop-slop
- **URL:** https://github.com/hardikpandya/stop-slop
- **Licence:** MIT
- **What it does:** A 68-line SKILL.md with eight rules, a quick checklist and a 5-dimension 1–10 scoring rubric (directness, rhythm, trust, authenticity, density; revise if under 35/50). Phrase and structure lists sit in `references/`.
- **Quality:** Medium. It's short and readable, but the rules are absolute: "all adverbs", "no passive constructions", "no em dashes", "two items beat three". Applied to a résumé those absolutes produce their own monotone. For example, Wikipedia now lists comma-and-period-only prose as a new tell (see the rules file).
- **Verdict:** **Skip as a dependency.** The scoring rubric is a good final-pass idea for the cover-letter skill.

### adewale/anti-slop-writing
- **URL:** https://github.com/adewale/anti-slop-writing (`skills/anti-slop-writing/SKILL.md`)
- **Licence:** MIT
- **What it does:** A review, draft and rewrite skill with an eval harness. Its core line is "sharp detail beats inflated significance", with the failure mode "less detail, more importance" and the fix "more detail, earned importance".
- **Quality:** Not fully reviewed. I read the SKILL.md head and the repo tree, not the references. Low adoption (23 stars), but it carries ablation evals, including one for its "do not invent details" rule.
- **Verdict:** **Skip.** Paraphrase its core principle, which is the same idea as Wikipedia's regression-to-the-mean explanation.

### obra/the-elements-of-style (`writing-clearly-and-concisely`)
- **URL:** https://github.com/obra/the-elements-of-style. It is listed in https://github.com/obra/superpowers-marketplace (MIT) as `elements-of-style`.
- **Licence:** Strunk's 1918 text is public domain, and `package.json` says "Public Domain". The repo has no LICENSE file, so treat the packaging as unlicensed but the content as free.
- **What it does:** It lists Strunk's 18 rules at a glance and loads the full 1918 text (about 12,000 tokens) only when writing. Under tight context it hands the draft to a subagent with the reference.
- **Quality:** Good as a compact rule list. Rules 10–13 and 16–18 matter here: active voice, positive form, definite and specific language, omit needless words, keep related words together, put emphatic words at the end. Some 1918 usage rules are dated.
- **Verdict:** **Adapt.** Put the seven composition rules into the skills' style section. Don't load the 12k-token reference for every résumé.

---

## Anthropic and superpowers (process and output)

### anthropics/skills
- **URL:** https://github.com/anthropics/skills
- **Skills present:** academy-guide, algorithmic-art, brand-guidelines, canvas-design, claude-api, discernment-nudge, doc-coauthoring, docx, frontend-design, internal-comms, mcp-builder, pdf, pptx, skill-creator, slack-gif-creator, theme-factory, web-artifacts-builder, webapp-testing, xlsx
- **Licences:** `docx`, `pdf`, `internal-comms` and `skill-creator` each carry an Apache-2.0 LICENSE.txt. `doc-coauthoring` has no licence file, and the repo has no root LICENSE (there is a THIRD_PARTY_NOTICES.md).
- **Relevant pieces:**
  - **`docx` / `pdf`** (installed): use them to render the final résumé and cover letter.
  - **`skill-creator`** (installed): use it to scaffold and eval the two new skills.
  - **`doc-coauthoring`:** its Stage 3, "Reader Testing", has a fresh Claude with no context read the document to catch gaps. That maps onto a "hiring-manager read" check for the cover letter: does a cold reader learn why this person and why this job in 30 seconds? Reuse the idea, not the text, since no licence is stated.
  - **`internal-comms`:** not relevant beyond its pattern of loading one example file per document type. That pattern suits the résumé skill (one reference file per role family).
- **Verdict:** **Adopt** docx, pdf and skill-creator as installed. **Adapt** the reader-test idea.

### obra/superpowers
- **URL:** https://github.com/obra/superpowers (MIT, 322k stars, pushed 2026-11-03). Its marketplace is https://github.com/obra/superpowers-marketplace.
- **Relevant:** `writing-skills` (installed) covers writing and pressure-testing skills. The marketplace's only writing plugin is `elements-of-style`.
- **Verdict:** **Adopt** as installed, for building the skills.

---

## Résumé and career skills

### varunr89/resume-tailoring-skill
- **URL:** https://github.com/varunr89/resume-tailoring-skill (`skills/resume-tailoring/SKILL.md`, 1,319 lines)
- **Licence:** MIT
- **What it does:** A phased pipeline:
  1. library initialization from your existing résumés;
  2. company and role research;
  3. a template;
  4. optional "experience discovery": a branching interview that surfaces work you never wrote down;
  5. assembly with match scoring;
  6. multi-format output and a generation report.
  It also handles several jobs at once.
- **Quality:** Medium-high on principle. Its core is "truth-preserving optimization: never fabricate, reframe and emphasize". It is very long and assumes a library of markdown résumés. The output template leads with a "Professional Summary" and "Key Skills" block, which the strong pre-2022 examples mostly don't use (see `patterns.md`).
- **Verdict:** **Adapt.** Take the experience-discovery interview (with `branching-questions.md`) and the truth-preserving rule. Don't take the template or the length.

### santifer/career-ops
- **URL:** https://github.com/santifer/career-ops
- **Licence:** MIT
- **What it does:** A full job-search agent. It scans job boards, scores jobs 1–5 against your CV, and tailors the CV and cover letter (`modes/cover.md`). It also covers interview prep, tracking, and around 40 modes in many languages. It needs `npx @santifer/career-ops init` and Node, and it runs scripts.
- **Quality:** High engineering. These parts are worth borrowing:
  - **`modes/_writing.md`, accuracy rule:** "Accuracy always wins over style." Never drop, soften or hedge a real metric for rhythm, and never invent detail to sound human.
  - **Two-tier voice rule:** anti-slop rules apply to everything, including the CV. Conversational voice (contractions, "I think") applies only to letters and messages.
  - **Writing-style calibration:** learn tone, sentence length, punctuation habits and preferred verbs from the user's own writing samples. Store only abstract descriptors, never verbatim text.
  - **`modes/cover.md`:** a JD gate (no job description, no letter). It treats the JD as untrusted data, and it never writes a generic or placeholder letter.
- **Verdict:** **Adapt the ideas; don't install.** It is far broader than needed, scans portals, and its plugin install pulls an npm package.

### jezweb/claude-skills, `resume-cover-letter`
- **URL:** https://github.com/jezweb/claude-skills/tree/main/plugins/writing/skills/resume-cover-letter
- **Licence:** MIT
- **What it does:** One skill for résumé, cover letter or both. It collects inputs (target role and JD, mode, region, background, special circumstances such as a career change or gap). It includes a regional format table (AU/NZ, US, UK: length, photo, address, referees) and section order by seniority.
- **Quality:** Medium. It's sensible and compact, but generic on bullet craft.
- **Verdict:** **Adapt** the intake checklist, the regional table and the "special circumstances" prompt.

### Paramchoudhary/ResumeSkills
- **URL:** https://github.com/Paramchoudhary/ResumeSkills (22 skills, including `resume-bullet-writer`, `cover-letter-generator`, `career-changer-translator`, `resume-quantifier`, `tech-resume-optimizer`)
- **Licence:** MIT
- **Quality:** Low-medium. The bullet writer teaches X-Y-Z and STAR, but its examples are invented, round metrics ("increasing revenue by 35%", "100% on-time delivery"). It uses ✅/❌ emoji and buzzword triggers like "results-driven". That nudges the model toward fabricated precision.
- **Verdict:** **Skip.** Read `career-changer-translator` for pivot ideas only.

### proficientlyjobs/proficiently-claude-skills
- **URL:** https://github.com/proficientlyjobs/proficiently-claude-skills (setup, job-search, tailor-resume, cover-letter, apply, network-scan)
- **Licence:** MIT per README; no LICENSE file
- **What it does:**
  - The cover letter is 250–350 words, opens with "Dear Hiring Manager," and ends "Regards". It uses hyphens only, never em dashes, and links 2–3 measurable achievements to the employer's needs.
  - It requires the Chrome MCP and broad `settings.json` permissions.
  - It appends an ad for the vendor's service after each letter.
- **Verdict:** **Skip.** The 250–350 word target matches the strong examples, but nothing else is needed.

### ComposioHQ/awesome-claude-skills, `tailored-resume-generator`
- **URL:** https://github.com/ComposioHQ/awesome-claude-skills/tree/master/tailored-resume-generator
- **Licence:** unclear (Apache badge, no LICENSE file)
- **Quality:** Generic keyword-matching workflow.
- **Verdict:** **Skip.**

### borghei/Claude-Skills, `resume-tailor`
- **URL:** https://github.com/borghei/Claude-Skills (`personal-productivity/resume-tailor/SKILL.md`)
- **Licence:** MIT + Commons Clause, which bars selling the software
- **What it does:** Keyword extraction, match scoring (`resume_matcher.py`) and bullet rewrites. Its best-practice list is reasonable: tailor every time, honesty over keyword stuffing, one master résumé, two pages max, single column.
- **Verdict:** **Skip.** The licence is non-standard and the focus is keyword-score.

---

## Lists checked
- **ComposioHQ/awesome-claude-skills** (79.9k stars): its writing section has Content Research Writer, Internal Comms and Tailored Resume Generator. Nothing on de-AI style.
- **travisvn/awesome-claude-skills** (15.9k): writing entries point back to anthropics `internal-comms` and `frontend-design` (anti-"AI slop" for UI, not prose).
- **hesreallyhim/awesome-claude-code** (58.4k): checked by name only.
- Search also turned up many forks and mirrors of humanizer and stop-slop (wey-gu, lanxkk, jooray, softaworks, tdimino and others). Use the upstream repos.

## What to build vs reuse
- **Build** both skills. Nothing existing covers well-written, plain, quantified résumé prose with a genre-tuned de-AI pass.
- **Reuse:**
  - the humanizer taxonomy, re-tuned;
  - the avoid-ai-writing source-fidelity contract and 1A/1B split (MIT);
  - the career-ops accuracy rule, style calibration and JD gate (MIT; ideas);
  - the varunr89 experience-discovery interview (MIT);
  - the jezweb intake and regional table (MIT);
  - the Strunk composition rules (public domain);
  - the doc-coauthoring reader test (idea only).
- **Attribution:** if any MIT text is copied, keep its copyright notice in a `NOTICE` or `LICENSES/` file next to the skill. Any text adapted from Wikipedia makes that file CC BY-SA 4.0 (see `anti-ai-prose-rules.md`).
