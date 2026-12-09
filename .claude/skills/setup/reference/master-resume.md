# Building the master résumé

`profile/master-resume.md` is the long version of the person's career: every true fact, with no page limit. The tailor picks from it for each job, and every number, tool and claim on every résumé has to trace back to it. Keep Jordan's file open as the model for its format; the parsers depend on it.

## Format the scripts read

- Sections in this order: Tailoring rules, Targets, Adjacent tools, Experience, Skills, Education, Projects and side work, Stories for cover letters.
- One heading per role: `### Employer · Title · Mon YYYY – Mon YYYY` (or `– Present`), newest first. Use the same employer, title and dates as the Tsenta profile.
- Under each role, a `**Tsenta bullet:**` line with the role's paragraph as it reads in Tsenta.
- Extra facts go in a block headed `**More facts (facts the tailor may use):**`, one plain `- ` line per fact.
- Labelled answers go on `- **Label:** answer` lines (Tools, Hardest problem you solved, Sales and SME work). The watcher keeps lane B (Solutions Engineer) off until a role has a filled `Sales and SME work` line.
- Education: one line, `School · Degree · Mon YYYY – Mon YYYY`.
- Targets holds `- **Salary floor, for postings with no range:** $NNNK` and the form answers (`- Current location: City, ST`, relocation, start date). These are rules, not résumé facts, and never leave this file.
- The Adjacent tools table has five columns: You used | You can also claim | Strength | Why it's fair | OK?. A swap is allowed only on rows where the person wrote yes.

## Interview

1. **Start from what exists.** Ask for their current résumé (a file path, or pasted text) or use the Tsenta profile you saved. Write the role headings, Tsenta bullets, Skills and Education from it, then show them the headings and ask if any role is missing.
2. **One role per question.** For each role, newest first, ask in one message for: what the company and their team did; what they built, ran or changed; numbers (customers, users, money, time saved, percentages); tools they used there; one hard problem and how it turned out; for customer-facing roles, any sales support (discovery calls, demos, RFPs). Rough answers are fine: you turn them into fact lines. Don't move to the next role until this one has at least three facts or the person says that's all.
3. **Never improve a fact.** Write what they said, in their words where you can. No rounded-up numbers, no added scope ("led" when they said "worked on"), no tools they didn't name. When an answer is vague, ask one follow-up for the specific thing.
4. **Stories.** For each role, one story of 2 to 5 sentences: the situation, what they did, what changed. Draft it from their facts and ask them to correct it. When they have no story for a role, leave its slot empty with an italic prompt; never invent one.
5. **Adjacent tools.** Suggest rows for tools close to ones they used (the same category or a managed version of the same thing) and ask them to mark yes only on rows they'd defend in an interview.
6. **Check.** Run `python3 tools/board/facts.py extract --allow-new-ids`, then `python3 tools/board/facts.py check`. Fix whatever it reports. Also update `.claude/skills/resume-tailor/reference/bullets.md`'s "Lane emphasis" section: one line per lane saying which of their facts lead.
7. **Writing guide.** `profile/bullet-examples.md` is a generic guide with placeholders. Leave it, or let them replace it with their own; the tailor never reads it.
