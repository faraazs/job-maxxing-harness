# What counts as a fact

`profile/master-resume.md` is the only source. Within it, only these parts are facts:

- Role headings: `### Employer · Title · Dates`.
- The `**Tsenta bullet:**` line under each role.
- The plain bullets in a block whose bold header says "facts the tailor may use" (for example "**More facts (facts the tailor may use):**"). A `_(confirm)_` tag means the user hasn't checked that line yet: use it, and list it in `notes.md` under "Check before sending".
- The **Skills** section: tools and skills the candidate has. These may go in **Skills**; a bullet names one only if that role's own fact text names it.
- Any answer the user has filled in under a role, education, projects or stories, and each `- **Label:** answer` line in the **Answers to open questions** section (written by the résumé board; the label says what it covers). The italic `_(…)_` text is a prompt, not a fact ("30 days", "e.g. revenue" and the like are examples, not data).
- The Education line.
- The **"You used"** column of the Adjacent-tools table: tools the candidate used. These may go in **Skills**. A bullet may name a tool only if that role's own fact text names it.

`profile/facts.yaml` holds the same facts, one entry per fact with a stable id, built from this file by `tools/board/facts.py` (schema: `tools/board/facts-schema.md`). Its `lanes` are the user's lane tags (A PS / Implementation, B Solutions Engineer, C GTM, D AI builder, E Analytics, F TPM): the lanes the user sees a fact as strongest for. `keep: true` means the user wants that fact on every résumé that shows its role, and `alt` lists other wordings the user approved. Fact text there is a copy: this file's wording wins.

Everything else in the file (Targets, tailoring rules, the "You can also claim" column, the "Probably direct claims" list) is a rule or a pending question, not a fact.

## Not facts, ever

- `profile/bullet-examples.md`: never open it.
- `resumes/base/tsenta-profile.json`: contact details and the JSON shape only. Its skills list and summary are not facts; the master résumé's Skills section is.
- Your own sense of what an Implementation Engineer "would have done". If the master résumé doesn't say it, it isn't on the page.

## Never change

Employers, titles, dates, the degree exactly as the Education line writes it (don't turn "B.S." into "Bachelor of Science" or the reverse), certifications, clearances. Keep every master role on every résumé; a missing role reads as a gap.

## Tool swaps

A swap is allowed only from an Adjacent-tools row whose **OK?** column says **yes**, and only the tools that row lists. Record every swap in `notes.md` with its table row. Don't name an unapproved tool even as a comparison ("the pattern dbt formalizes" still puts dbt on the page).

## Numbers

- Only numbers in the fact lines above, plus dates.
- You may round or restyle them: "~150" → "about 150"; "400K" → "$400K". Never "150+", "over 150" or a new unit.
- No derived numbers: no years of experience, no counts of roles, clients or teams, no totals or percentages you worked out. A spelled-out count is still a count ("three customers", "dozens of clients"); ordinary words such as "one-off", "a shared library" or "first" are fine.
- `check.py` fails any number not in the fact lines and any "N years".

## Wording

Keep the master's meaning-carrying words. If a fact says "authentication", don't write "authorization" (a different product category). Words like "one-off" are words, not numbers. Don't quote numbers from the posting either (the check fails them); name the posting's fact in words.

You may split one fact line into two or three bullets, reorder clauses, and use the posting's nouns where they describe the same thing truthfully (a Looker report library is "reporting", "dashboards" and "analytics"; SSO with Okta and SAML is "identity and access management"). You may not add scope ("end to end", "owned", "pre-sales") that the fact line doesn't support. "Answered technical questions on sales calls" stays support to sales; it is not "ran pre-sales demos".
