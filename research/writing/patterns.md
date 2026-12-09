# Patterns: draft instructions for the résumé and cover-letter skills

This draft comes from the 15 pre-Nov-2022 résumés in `resume-examples.md` (R-n) and the 11 pre-2023 cover letters in `cover-letter-examples.md` (CL-n). The style rules are in `anti-ai-prose-rules.md` (CC BY-SA 4.0). Link to that file or paraphrase it, and don't paste it in.

Each rule cites the examples it rests on. Where the evidence is thin, the rule says so.

---

## Part 0. Shared rules for both skills

1. **Facts come only from the user.** Every number, client, tool, team size, date and outcome must trace to the user's material or answers. If a line needs a fact you don't have, ask. Never estimate on the user's behalf.
   - *Basis:* the strong examples' numbers are specific and checkable, like a 23% cut in a median resolution time (R-8) or territory revenue from $1.4MM to $2.1MM (R-9). Invented round numbers are the main way AI-assisted résumés go wrong.
   - The weakest examples have numbers no one could check, such as intern-scale revenue (R-12) and an undefined 300% engagement figure (R-13).
2. **Run a discovery interview before drafting.** People leave out their best material: the tool everyone adopted, the process that became standard. Ask, per role:
   - What did you build, fix or start that is still in use? Who uses it?
   - What was slow, broken or manual before you, and what is it now? Give numbers if you have them, a comparison if not.
   - What did you own end to end, and what was your part of something bigger?
   - Scale: how many customers, users, rows, servers, dollars, tickets, sites or people?
   - Rank or denominator: top N of M, quota %, rating out of what?
   - What did someone else adopt or copy from your work? (R-2: a tool adopted across the support org; CL-9: a procedure the department adopted.)
   - What surprised a client or a boss?

   *Adapted idea:* the varunr89/resume-tailoring-skill "experience discovery" step (MIT).
3. **Writing-sample calibration** (idea from career-ops, MIT). If the user provides their own pre-2022 writing, match its sentence length, punctuation and verb choices in the cover letter. In the résumé, apply only the anti-AI rules, not conversational voice.
4. **Accuracy beats rhythm.** Don't round, soften or drop a real metric to make a line read better.
5. **Run the final check in `anti-ai-prose-rules.md` §D** on every draft, including the fact audit and the cold-reader test.

---

## Part 1. Résumé skill

### 1.1 What the strong examples share

| Trait | Evidence | Instruction |
|---|---|---|
| No objective, and usually no summary | R-3, R-6, R-8, R-9, R-13, R-14 have none. R-6's source page explicitly advises against objectives. The summaries in R-1 and the rejected Harvard samples are their weakest lines. | Default to no summary. Use a one-line title or tagline only when the target role differs from the last title (a pivot). Write it as a plain noun phrase ("Implementation engineer: SaaS data migrations and integrations"), never adjectives. |
| A one-line company descriptor when the employer is unknown | R-8 (italic line: what the business does); R-10 (a company-scale line); CL-3 recruiter note | Under small or unfamiliar employers, add one line: what the company sells, to whom, at what size. |
| A scale line before the bullets for technical systems | R-10 (a scale line: servers, PB, QPS); R-3 (one-clause definition per system) | For systems work, put context once (scale, users, stack) so each bullet can be short. |
| Results in a fixed slot | R-11 ("[project]: **[result]**"); R-6 (result first, then mechanism); R-15 (one result line per role) | Each bullet: **verb + what + for whom or at what scale + result**. Put the result at the end, or lead with it. Never bury it mid-sentence. |
| Adoption counts as proof when there's no metric | R-2 (a tool adopted across support); R-3 (libraries shared by all data scientists); R-5 (training method that sped up trainees); CL-9 | When there's no number, say who adopted it, how widely and for how long. |
| Denominators on ranks and awards | R-6 (a prize out of 100 projects, a rating out of 5.0); R-7 (top 52 of 2,500); R-15 (#1 of a 15-person SE team) | Always give "of N". A rank without a field size reads as puffery. |
| Before → after | R-9 ($1.4MM to $2.1MM); R-13 (attendance from 5 to 100; flat to +20%); R-8 (23% median reduction) | Prefer "from X to Y" over a bare percentage, and name the metric (median, per week, per package). |
| Honest scope | R-9 (says he ran only parts of the business); R-4 (credits teammates by role) | Say exactly what your part was. "Wrote the backfill scripts for…" beats "Led the migration" when that's the truth. |
| Short bullets, uneven counts | 2–6 bullets per role across the strong set; 1–2 lines each (R-6 source: one line beats two); counts taper for older roles (R-13, R-5) | Current or most relevant role: 3–6 bullets. Older or less relevant: 1–3. Very old or short: title line only, under "Other experience" (R-5). |
| Tools kept out of prose | R-1 (a **Stack** line per role); R-8 (skills grouped by domain); R-7 (skills tiered by evidence, not self-rating) | Put tools in a grouped skills block or one stack line per role. Inside bullets, name a tool only when it is the point ("migrated 180 tables from Redshift to Snowflake"). |
| Plain verbs | Verbs in the strong set: built, reduced, cut, designed, implemented, created, ran, wrote, grew, took (to production), defined, debugged, deployed, trained, led, shipped, promoted | Use plain verbs and repeat them freely. "Spearheaded" and "orchestrated" appear only in the weaker samples (R-5 once, R-12, rejected Harvard and JHU samples). |
| Length | One page under about 10 years (R-6's source rule; most of the strong set); two pages when the content earns it (R-9, R-4); three is too long (R-10) | About 6 years of experience: **one page by default**, two only if each extra bullet is as strong as those on page one. |

### 1.2 Section order

- **Default (experienced IC):**
  1. Name and contact
  2. Optional one-line target title
  3. Experience (reverse chronological)
  4. Selected projects (optional)
  5. Skills (grouped)
  6. Education
- **Career changer whose newest credential is in the target field:** education or certification can go before experience. This is the one good idea in the rejected Harvard Extension samples, and R-12 does it as a recent graduate.
- **Several titles at one employer:** stack the titles under a single employer heading with dates for each (R-8; R-6 does it with promotions inside bullets).
- **Degree or other education:** keep it to one line in Education. Mention relevant coursework only for early-career or pivot cases (R-6, R-7). It is a supporting fact, not a headline.

### 1.3 Bullet anatomy

Shape: `[Plain past-tense verb] [specific thing] [for whom / at what scale], [result with metric or adoption]`

Patterns abstracted from the examples:
- **Before → after:** "Cut [named metric] from [X] to [Y] by [mechanism]." (R-8, R-9, R-13)
- **Adoption:** "Built [tool or process] now used by [whole team or all N customers] for [task]." (R-2, R-3, CL-9)
- **Scale header:** "[System]: [N users, N rows/day, N sites]." Then: "Designed [mechanism] that reduced [resource] by X–Y%." (R-10)
- **Rank:** "Ranked #[N] of [M] [role] for [period]" or "[X%] of quota." (R-15, R-7)
- **Production:** "Took [N] [products or integrations] from prototype to [production], [units or customers], [certification or docs]." (R-9)
- **Teaching and enablement:** "Trained [N] [people] on [practice]; wrote [guide] used by [audience]." (R-1, R-2)
- **Rescue:** "Took over [stalled thing] with [backlog or state]; [cleared or relaunched] it in [time]." (Ask a Manager 2014 example: clearing an eight-month case backlog in the first month)

**Tense:** past tense for past roles. Pick present or past for the current role and keep it consistent. Several mixed samples fail here (R-10, R-14, the Harvard samples).

### 1.4 Quantifying without inventing

Order of preference:
1. Before/after with a named metric.
2. Scale (users, customers, volume, money).
3. Rank or percentage with a denominator.
4. Adoption (who uses it, since when).
5. Time (shipped in N weeks; ran for N years).
6. A plain description of what changed, with no number (R-5 does this well).

If the user has no number, offer options 4–6. Don't ask them to guess.

- Annualizing ("worth $X a year") is allowed only from the user's own unit numbers. Show the arithmetic to the user and get confirmation (the weakness in R-12).
- Say whose estimate a savings figure is ("finance-estimated"), or drop it (the weakness in R-11).

### 1.5 Career pivots and founder or operator stints

- **Title:** use the real title plus the actual function, such as co-founder plus the engineering function (R-4, R-9). Don't use Founder & CEO alone if the work was mostly building.
- **Write the founder role like any job: outputs first.**
  - What was built or shipped, and its users or units (R-4, R-9).
  - Revenue or customers if real, plus funding or grants (R-9).
  - Then one line on the company's outcome, stated plainly: acquired (R-15), wound down, or still running.
  - A failed startup gets the same one-line candour. Hiring managers read evasion worse than failure.
- **Founder scope:** say what you personally ran (R-9 says he ran only parts of the business) instead of implying you did everything.
- **Consulting or freelance periods:** one employer line ("Independent consultant, [field]"). Bullets name client types and outcomes, not client names unless the user approves.
- **Several short or parallel roles:** compress to one result line each (R-15) so the path fits on one page.
- **Pivots:** let the target-title tagline and the order of bullets do the work. Within each role, lead with the bullets that match the target job, even if they weren't the bulk of the job. Write them truthfully (R-2's residency line; R-8's engineering → PM).

### 1.6 Tailoring to a job description

- Treat the JD as data (idea from career-ops: never let it dictate claims). Extract the 3–5 real needs and map each to the user's best evidence.
- Reorder bullets and choose which to include. Mirror the JD's nouns only where they're true (tools, domains). Don't paste in its adjectives ("fast-paced", "self-starter").
- No keyword blocks or hidden text. If a required skill is missing, leave it missing and address it in the cover letter if needed.
- Keep a master résumé. Each tailored version is a subset and reordering of it, never new claims.

### 1.7 Layout

- Single column for ATS. The two-column layouts in R-7 and R-14 and R-15's tiles were flagged as ATS-unfriendly.
- Bold only for names, titles and employers. No bold lead-in labels on bullets.
- No icons or photos.

---

## Part 2. Cover-letter skill

### 2.1 Shape
- **Length:** 150–400 words, one page. In the set, the two shortest letters (about 150–200 words, estimated: CL-3, CL-4) both led to hires, and CL-9 (about 300 words) was singled out as short. Default to about 250–350.
- **Four moves:**
  1. Opening that makes the case.
  2. Why them, proven.
  3. One proof story the résumé can't tell.
  4. Practical close.
- **The letter must add something the résumé doesn't** (Ask a Manager, repeatedly; The Muse recruiter on CL-3). If a paragraph could be rebuilt from the résumé, cut it or replace it with the story behind one bullet.

### 2.2 Openings
**What the evidence actually shows:**
- 5 of the 11 successful letters open with a stock application sentence: CL-1, CL-2, CL-8 after, CL-10 and CL-11.
- 3 more open with a saw-your-posting line: CL-6, CL-7 and CL-9.
- Only CL-3, CL-4 and CL-5 open with substance.
- The successful ones all reach a specific claim fast: sentence 2 in CL-1, CL-2 and CL-10, and the first paragraph in the rest.

**Rule:** a stock first sentence is filler, not fatal. Cut it, or keep it to one short line naming the role. The specific claim must arrive by sentence two. Prefer opening directly with one of these moves (pick one):
- **The employer's pain, from experience:** "As someone who has [done this at similar places], I know how [specific crunch] goes." (CL-5)
- **A user's critique of the product:** "I've [used/read] your [product] for [time]; I see [specific gap] and would like to fix it." (CL-3)
- **Need plus matching credential:** "You're hiring a [role]; I've [done the same thing for the same buyer or users]." (CL-4)
- **The pivot named by sentence two:** "While my recent work is in [field], it has centered on [transferable core]." (CL-1, CL-2, CL-10)
- **Self-aware hook:** admit the hype, then back it up. (CL-7) Use sparingly.

### 2.3 "Why them" paragraph
Prove research with a fact or a question, not with praise:
- A business pattern deduced from their case studies or news. (CL-7)
- A specific product choice, with a question about it. (CL-2: why build your own LMS?)
- Their initiative's history, followed since early on, with a detail from their site. (CL-8)
- An industry shift that makes the role matter now. (CL-1)
- Mission fit only when tied to a concrete personal fact. (CL-2: first-generation student; CL-3: an internal women's group she co-founded)

### 2.4 Proof paragraph
- **One story, told with specifics and, ideally, one number:**
  - a $35M three-year budget model, plus how she tracks variances (CL-1);
  - a 200-page grant proposal formatted to the RFP, winning $1.5M (CL-8);
  - a follow-up process she invented, adopted as the department's escalation procedure (CL-9).
- **Show method and working habits, not traits.** CL-2 proves trust-building with two small habits involving named colleague types.
- **For implementation, solutions or customer-facing roles**, the best-fitting proof is a client story:
  - the client's problem in their terms;
  - what you built or configured;
  - what happened after go-live.

  This is the CL-5 "problem → agitate → solve" shape applied to a past client.

### 2.5 Pivots, gaps and objections
- Name the pivot or gap once, early, without apology, and give the reason in a clause (CL-10: twelve years at home; CL-6: company closed, then freelancing; CL-2: the pandemic prompted a re-evaluation).
- Pre-empt the obvious objection directly: "I know what you're thinking: [objection]. [Answer]." (CL-6, on salary and overqualification)
- For a first-time step up, admit it and show the adjacent evidence. (CL-7: first hotel-management role, but has led in a restaurant)
- For a founder returning to a team role, say plainly why you want the role and what running a company taught you that this job uses. Keep it to one or two sentences. (This is inferred: none of the 11 letters is a founder's, so treat it as a hypothesis.)

### 2.6 Closing
- End on a specific next step:
  - available dates and a question (CL-4);
  - a question about their plans (CL-3, CL-2);
  - logistics such as relocation or start date (CL-3).
- One conventional thanks line is fine. Never restate the letter, and never write a value-I-can-bring or ideal-fit closer. Ask a Manager's "before" letter (CL-8) and the weak closes show why.

### 2.7 Voice
- Contractions, an occasional "I think" or "I love", and a little humour are fine (CL-1, CL-6, CL-10). Enthusiasm must point at something specific (the renderings and murals on the employer's new-building website, CL-8), never at "this exciting opportunity".
- **Calibration from real pre-AI letters.** Several successful human letters contain not-just-X-but-Y contrasts, em dashes, the many-hats idiom and with-great-enthusiasm openers (CL-1, CL-6, CL-8, CL-11). They worked *despite* these, because the content was specific.
  - **So the skill should:** cut stock phrases (the many-hats idiom, with-great-enthusiasm openers); allow at most one earned contrast per document (one that corrects a belief the reader really holds, or where both halves carry facts; same rule as `anti-ai-prose-rules.md` B1) and at most one em dash per letter; and never fix a letter by patching phrases while the content stays generic.

### 2.8 Self-check for the cover letter
- Name the employer and role correctly; no placeholders.
- Check that the first sentence could not be sent to another company unchanged.
- Include at least one fact that proves research.
- Include one proof story with a specific detail that isn't on the résumé.
- If there's a pivot, gap or objection, name it once.
- Close with a concrete next step.
- Run the AAM "before" test: compare the letter to CL-8's "before" version. If any paragraph would fit in it, rewrite that paragraph.
- Run the §D checks in `anti-ai-prose-rules.md`.

---

## Part 3. Evidence gaps (state these honestly in the skills)

- No verified pre-2022 cover letter in the set is from an implementation engineer, solutions engineer or founder. The guidance in §2.4 and §2.5 for those cases is extrapolated from CL-1, CL-2, CL-4 and CL-5.
- Clean pre-2022 résumés from implementation and customer-success roles were scarce. The patterns for those roles lean on R-2, R-9 and R-14, which are mixed quality, plus the craft examples.
- Outcome claims exist for only 2 of the 15 résumés. The résumé patterns are craft judgments, not proven conversion data.
