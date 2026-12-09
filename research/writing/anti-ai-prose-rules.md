# Anti-AI-prose rules for résumés and cover letters

> **Licence for this file: CC BY-SA 4.0** (https://creativecommons.org/licenses/by-sa/4.0/).
> This file adapts material from **"Wikipedia:Signs of AI writing"** by Wikipedia contributors (WikiProject AI Cleanup), revision 1386649346 of 2026-11-19:
> https://en.wikipedia.org/w/index.php?title=Wikipedia:Signs_of_AI_writing&oldid=1386649346
> That page is licensed CC BY-SA 4.0.
> **Changes:** condensed, reorganized, made prescriptive, re-tuned for résumé and cover-letter genre, and "write this instead" fixes added. Material from other sources is cited inline.
> **ShareAlike applies.** Any skill file that embeds text from this file must also be CC BY-SA 4.0 with this attribution. To avoid that, the skill should *link to* or *paraphrase* these rules in fresh words.

---

## 0. How to use these rules

1. **These are symptoms, not the disease.** Wikipedia's page says it describes signs, not rules. It warns that treating the signs as the problems "could just make detection harder". The real failure underneath almost every tell is *generic content*. LLMs regress to the mean: a specific, unusual fact turns into a generic, important-sounding one. Their example is an inventor of a specific train-coupling device who becomes "a revolutionary titan of industry". So fix the content, not just the wording.
2. **Every fix is one of three moves:**
   - **(a) state the specific fact** the vague phrase was standing in for, if you have it from the user's material;
   - **(b) cut** the phrase;
   - **(c) ask the user** for the missing fact.
   **Never invent a number, a name, a scope or an outcome to make a line concrete.** This is the source-fidelity rule (adapted in spirit from conorbronsdon/avoid-ai-writing and career-ops `modes/_writing.md`, both MIT). Accuracy beats style. Don't soften or round a real metric for rhythm.
3. **Density matters more than single hits.** One "crucial" proves nothing. A paragraph with "crucial", "robust", "fostering" and "landscape" is an AI paragraph. Wikipedia: these words "often co-occur … where there is one, there are likely others."
4. **Strength tiers.** Sections B1–B6 justify a rewrite on one sighting, with one exception in B1: a single *earned* contrast may stay. The rest need two or more tells in the same paragraph.
5. **A user's writing sample overrides these rules.** If the user's own pre-2022 writing uses dashes or semicolons, keep them at the same rate (the humanizer skill's voice rule, MIT).

## 1. Genre carve-outs: résumé conventions that are NOT tells

Don't "fix" these. They are how good résumés have always looked (see `resume-examples.md`).

| Normal in résumés | Why it's fine | What *would* be the tell |
|---|---|---|
| Subjectless bullets that start with a past-tense verb ("Built…", "Cut…") | The standard résumé register for decades | Bullets that start with a bold label and a colon ("**Leadership:** Led…") |
| A trailing *-ing* clause that carries a metric ("…, reducing month-end close from 9 days to 4") | It carries a fact | A trailing *-ing* clause that carries an abstraction ("…, ensuring seamless alignment across stakeholders") |
| Short section labels ("Experience", "Education", "Skills") | Conventional | Title-case marketing headings ("Core Competencies & Value Proposition") or emoji |
| Sentence fragments, no articles ("Managed 4-person team; shipped v2 in 6 months") | Density convention | none |
| Repeating plain verbs ("Built", "Built", "Wrote") | Clarity beats variety | Thesaurus cycling ("Spearheaded… Orchestrated… Championed… Pioneered…") |
| Numbers, dates, tool names, client counts | The point of a résumé | Round, unsourced numbers that the user never supplied |

---

## A. Words and phrases

Three lists, kept separate on purpose.
- **A1** is AI-era vocabulary, backed by corpus research.
- **A2** is common words that only matter at density.
- **A3** is *pre-AI résumé clichés*: weak writing whoever wrote it, but not evidence of AI. Don't present an A3 hit as an AI tell.

### A1. Flag on sight (AI-era vocabulary)
Sources:
- Wikipedia "High density of AI vocabulary" and related lists (CC BY-SA)
- Kobak et al. 2025 excess style words
- Juzek & Ward 2025 focal words
- Liang et al. 2024 adjectives

| Word or phrase | Write this instead |
|---|---|
| delve / delve into | looked at, analysed, dug into, or just name what you did ("audited 14 dashboards") |
| tapestry, rich tapestry | cut, or name the actual parts |
| testament ("a testament to") | cut; state the fact the testament points at |
| pivotal, pivotal role | name the role: "owned", "was the only engineer on", "made the call to" |
| underscore / underscores (verb) | shows, or cut the clause |
| showcase / showcasing | shows; or cut ("showcasing my skills in X" → delete) |
| boasts (meaning "has") | has |
| garner / garnered | got, won, earned, drew |
| intricate / intricacies | complex, or say what made it hard ("400 custom fields across 3 legacy CRMs") |
| meticulous / meticulously | cut; show care with a fact ("zero reconciliation breaks over 18 months") |
| vibrant | cut |
| realm | area, field, or name it |
| landscape (abstract: "the data landscape") | market, field, or name it ("mid-market logistics software") |
| interplay | how X affects Y |
| bolstered | raised, strengthened, or a number |
| groundbreaking | cut, or say what was first ("first self-serve onboarding flow at the company") |
| commendable, notable, versatile, innovative (as self-description) | cut; show it with evidence |
| multifaceted | cut, or list the facets |
| align / aligns with | matches, fits, supports; often cut |
| fostering / foster (a culture of…) | cut, or name the practice ("ran weekly incident reviews") |
| advancements | improvements, or name them |
| enduring, indelible mark, lasting legacy | cut |
| serves as / stands as / functions as | is, was |
| "valuable insights" | name the finding ("found 30% of churn came from one onboarding step") |
| "navigate the complexities of" | handled, worked through, or name the complexity |
| "evolving landscape", "fast-paced environment" | cut, or name the change ("after the 2020 shift to remote sales") |

### A2. Flag on density (2+ in a paragraph, or the same one 3+ times in a document)
These are ordinary words with heavy LLM over-use. They are not banned.
- Kobak et al.'s "common" marker set: *across, additionally, comprehensive, crucial, enhancing, exhibited, insights, notably, particularly, within*. Their other top excess words: *potential, findings, significant, valuable, highlights*.
- Wikipedia's lists also include: *key* (adj.), *robust*, *enhance*, *emphasizing*, *highlighting*.
- Wikipedia's mid-2026 list: *challenge, clearer, dependable, echoed, foster, leverage, matters, multifaceted, practical, prioritize, quietly, steady, universally*.

| Pattern | Write this instead |
|---|---|
| "Additionally," opening a sentence | Start with the subject, or "Also" mid-sentence, or nothing |
| crucial / key / critical / vital (adjectives of importance) | Say *why* it mattered with a consequence: "the integration that blocked a $400K renewal" |
| robust | name the property: "handled 2M rows/day", "zero downtime in 14 months" |
| comprehensive | name the coverage ("all 37 state filings") |
| leverage (verb) | use |
| enhance / enhancing | improve, or the number |
| across / within used loosely ("across the organization") | name who: "for the 3 support teams" |
| "X matters", "this matters because" | cut; the fact should make the case |

### A3. Pre-AI résumé clichés (weak, not AI evidence)
- **Ask a Manager** (Alison Green): self-assessments from people the employer doesn't know carry almost no weight, so show the trait through what you did. Her examples include clearing an old case backlog and devising a faster process. Source: askamanager.org 2014/09 post on demonstrating initiative and work ethic (Wayback capture 2014-09-28).
- **Orwell** (1946): prefer the short word; cut words you can cut; avoid stale figures of speech and pretentious diction.
- **Federal plain-language guidance** (now digital.gov): active voice, and avoid "hidden verbs" (nominalizations like *-tion*, *-ment*, or "make a decision" for "decide").

| Cliché | Write this instead |
|---|---|
| results-driven, results-oriented, detail-oriented, self-starter, team player, hard-working, go-getter, dynamic, passionate | Cut. Prove it with a bullet. |
| "proven track record of…" | Cut the frame; list the record |
| "Responsible for…", "Duties included…" | Past-tense action verb + what changed ("Ran payroll for 140 staff across 3 states") |
| "Helped / assisted with…" | Say your part exactly: "Wrote the test plan for…", "Built the import scripts for…" |
| "Utilized" | Used |
| "Spearheaded / orchestrated / championed" (as default verbs) | Led, ran, started, built, set up |
| "Excellent written and verbal communication skills" | Cut; show it ("wrote the 40-page admin guide now sent to every new customer") |
| "Synergy", "think outside the box", "move the needle", "best-in-class", "world-class" | Cut |
| "Made improvements to", "conducted an analysis of", "provided support for" (hidden verbs) | improved, analysed, supported (better still, the specific verb) |
| Objective statement ("Seeking a challenging role where I can grow…") | Cut. If you need a header line, use a plain title ("Implementation engineer, data pipelines and SaaS onboarding") |

---

## B. Structural tells (sentence and document shape)

Each item gives what it looks like in résumés and cover letters, and the fix. B1–B6 are strong: rewrite on one sighting.

### B1. Negative parallelism: "not X but Y", "not just X, but Y", "Y rather than X" (Wikipedia: Negative parallelisms)
- **Looks like:**
  - "I don't just build dashboards; I build decision tools."
  - "This role isn't just a job for me, it's a chance to…"
  - "…treated data as a product rather than a by-product."
  - The mid-2026 variant is a corrective "rather than" framing.
- **Why it's a tell:** the negative half rebuts something nobody claimed, to make the positive half sound bigger.
- **Fix:** state Y with its evidence. "Built the pricing dashboard the sales VP used in every quarterly forecast."
- **Earned-contrast exception:** at most one per document, and only when it corrects a belief the reader really holds or both halves carry facts. For example: "My title was analyst, but I was the only engineer on the integration team."
- **Evidence:** four successful pre-2023 human cover letters use this shape (`cover-letter-examples.md`): CL-1 and CL-9 once each, CL-8 and CL-11 twice each. They worked because of their specifics, not the contrasts. Keep at most one; a second contrast in the same document is the tell.

### B2. Inflated significance and legacy (Wikipedia: Undue emphasis on significance, legacy, and broader trends)
- **Watch for:** "played a pivotal/crucial/key role in", "marking a significant shift", "setting the stage for", "a testament to", "reflects a broader", "shaping the future of".
- **Looks like:** "Played a pivotal role in the company's digital transformation journey."
- **Fix:** name the action and its measurable result. "Moved 23 clients from spreadsheets to the new platform in 5 months." If there is no result, cut the claim or ask the user what changed.

### B3. Superficial *-ing* tails carrying an abstraction (Wikipedia: Superficial analyses)
- **Watch for:** "…, ensuring …", "…, highlighting …", "…, fostering …", "…, contributing to …", "…, reflecting …", "…, enhancing …".
- **Looks like:**
  - "Automated weekly reporting, ensuring stakeholders had timely insights."
  - "Led onboarding for enterprise clients, fostering strong relationships."
- **Fix:** replace the tail with the consequence and a number ("Automated the weekly revenue report, saving finance 6 hours a week"), or end the sentence at the action. A trailing *-ing* with a real metric is fine (see section 1).

### B4. Vague attribution and borrowed authority (Wikipedia: Vague attributions; Undue emphasis on notability)
- **Watch for:** "recognized by leadership for…", "praised by stakeholders", "widely regarded as", "industry-recognized", "featured in [list of outlets]", "trusted by Fortune 500 companies".
- **Fix:** name the source and the specific thing. "Won the 2021 Q3 support award (1 of 40 engineers)", "Client NPS rose from 31 to 58". Or cut. Cover letters: drop "experts agree that…" framing entirely.

### B5. Vague connection or association (Wikipedia: Vague expression of connection or association)
- **Watch for:** "associated with", "involved in", "connected to", "exposure to", "worked in connection with".
- **Looks like:** "Involved in the migration to Snowflake."
- **Fix:** say exactly what you did: "Wrote the dbt models and backfill scripts for the Snowflake migration (180 tables)." If the user's part was small, say so plainly. "Exposure to" becomes "used X for Y" or gets cut.

### B6. Chatbot residue and placeholders (Wikipedia: Collaborative communication; Phrasal templates)
- **Watch for:**
  - "Here is a tailored cover letter…", "I hope this helps", "Certainly!", "Feel free to adjust…"
  - unfilled brackets: [Company Name], [Hiring Manager], [specific project]
  - "check/verify … before submitting"
- **Fix:** delete. Before output, scan for `[`, `{` and "insert". Address a real name if the user supplied one, otherwise "Dear Hiring Manager" or the team name.

### B7. Forced groups of three (Wikipedia: Rule of three)
- **Looks like:**
  - "Strategic, analytical, and customer-focused professional"
  - "to drive efficiency, scalability, and growth"
  - three bullets of identical length under every job
- **Fix:** keep the items that are true and have evidence. Two is fine, and so is one or four. Vary bullet counts by job relevance. The strongest examples have 2–6 bullets per role, uneven.

### B8. Copula avoidance (Wikipedia: Avoidance of basic copulatives)
- **Looks like:**
  - "This role serves as an exciting opportunity…"
  - "My background stands as proof…"
  - "The platform boasts/features/offers…"
- **Fix:** is, was, has. Wikipedia's "Signs of human writing" lists simple *is/has* phrasing as more typical of humans.

### B9. Generic openers (cover letters): weak, not fatal
- **Looks like:**
  - "I am writing to express my strong interest in the [Role] position at [Company]."
  - "I am excited to apply for…"
  - "As a highly motivated and results-driven professional…"
  - staged run-ups: "Here's the thing:", "Let me explain why…", "In today's fast-paced world…"
- **Calibration:** 5 of the 11 successful pre-2023 letters in `cover-letter-examples.md` open with a stock application sentence. CL-1, the data-analyst letter that got an offer, opens with "I am excited to apply". They worked because the specific claim arrived by sentence two.
- **Fix:** cut the stock sentence, or keep it to one short line naming the role. The most specific true reason you fit must arrive by sentence two. The "As a highly motivated…" self-description and staged run-ups are always cut. See `patterns.md` §2.2.

### B10. Generic closers and summary endings
- **Looks like:**
  - "I am confident that my skills and experience make me an ideal fit."
  - "I would welcome the opportunity to contribute to your team's continued success."
  - "In summary,…", "Ultimately,…", "Overall,…" (Wikipedia: section summaries)
  - one-line dramatic paragraph closers ("That's the kind of impact I bring.")
- **Fix:**
  - End on a specific next step or a short plain line: "I'd be glad to talk about how I'd approach your onboarding backlog."
  - "Thank you for your time" is conventional and fine *once*. It isn't a tell on its own; it becomes one when stacked with "confident… ideal fit… continued success".
  - Never restate the letter in the last paragraph.

### B11. Em dashes: use rarely, and vary your punctuation
- Wikipedia (revision above) moved em-dash overuse to "Historical indicators (2022–September 2026)". It says recent models are increasingly hard-coded to avoid em dashes. It also says that a lack of punctuation variety, only commas and periods, "has become its own sign of AI writing". It cites a July 2026 study finding that, of contemporary models, **only Claude** used em dashes more than professional writers. These skills run on Claude.
- **Rule:**
  - Résumé: at most one em dash per page, preferably none. Use a comma, a semicolon or parentheses.
  - Cover letter: at most one per letter.
  - Spaced " — " in the middle of a sentence is the most AI-typical form.
  - **Don't** go comma-and-period-only. Some semicolons, colons, parentheses and varied sentence lengths read human.

### B12. Formatting by rule (Wikipedia: Style)
- **Watch for:**
  - Title Case Headings On Everything
  - bold inline-header lists ("**Impact:** …")
  - bold sprinkled through prose
  - emoji in headings or bullets
  - Markdown asterisks pasted into a Word document
- **Fix:**
  - Sentence-case or all-caps short section labels.
  - Bold only for names, titles and employers, consistently.
  - No emoji.
  - No bold in a cover letter body.
  - Curly quotes are fine inside a Word or PDF document. They matter as a tell only in plain-text fields.

### B13. Arguing with no one, and stacked hedges
- **Looks like:**
  - "While some may see my career path as unconventional, …"
  - "I'm not saying I have every skill listed, but…"
  - "could potentially help", "may be able to contribute"
- **Fix:** state the fact once. "I spent 3 years running my own analytics consultancy before returning to an in-house role." Keep one real hedge where honesty needs it ("I haven't used Workday, but I've implemented two other HRIS systems").

### B14. Writing about the document, or re-explaining what the reader knows
- **Looks like:**
  - "In this letter I will outline…"
  - "As you can see from my attached résumé…"
  - restating the job ad back to them: "You are seeking a candidate who can manage implementations, communicate with stakeholders, and…"
- **Fix:** cut. Use the letter for what the résumé can't say: why this job, context behind a pivot, one story with detail.

### B15. Inflated hyphenated compounds and buzz adjectives at density
- **Watch for:** data-driven, customer-centric, cross-functional, end-to-end, best-in-class, high-impact, mission-critical, forward-thinking. Several in one bullet is a tell. *Cross-functional* once, used literally, is fine.
- **Fix:** name the parties or the data. "Worked with sales, support and two client IT teams" instead of "cross-functional collaboration".

### B16. Metronomic rhythm
- **Looks like:** every sentence 15–20 words, or every bullet the same length and shape. Wikipedia notes mid-2026 output keeps to a strict 8–20 word band.
- **Fix:** vary it. Strong pre-2022 cover letters mix 6-word and 30-word sentences, and their bullets range from one line to three.

### B17. Elegant variation and synonym cycling (Wikipedia: Lexical diversity, historical)
- **Looks like:** "the platform… the solution… the tool… the system" for one thing; every bullet given a different fancy verb.
- **Fix:** name a thing once and keep calling it that. Repeat plain verbs.

### B18. "Despite challenges" and future-outlook formulas (Wikipedia: Outline-like conclusions)
- **Looks like:** "Despite facing significant challenges, I successfully…", "Looking ahead, I am eager to…"
- **Fix:** name the obstacle and what you did ("The vendor API rate-limited us to 100 calls/min, so I batched the sync overnight").

---

## C. "Write it like a human": positive rules

Adapted from Wikipedia's "Signs of human writing → Syntax" (CC BY-SA), plus Orwell and plain-language guidance. Wikipedia lists these as *more common in human-written text than in AI text*:

1. **Plain is/has.** "There is a…", "It has…", "was", "is".
2. **Plain verbs over stiff synonyms.** wrote (not authored), moved (not relocated), used (not utilized), tried (not attempted). Résumé additions: ran, built, wrote, fixed, cut, sold, hired, trained, set up, shipped, closed.
3. **Definite and superlative claims, when true.** "was the first", "the only", "one of two". Specific claims that can be checked read human. LLMs avoid them because they are statistically rare.
4. **Some qualifiers and intensifiers, in moderation.** "very", "perhaps", "tends to". An occasional "I think" in a cover letter is human. Zero hedges *and* zero intensifiers reads machine-smoothed.
5. **Small wordy constructions are allowed.** "as a result of", "in order to", "the fact that". Don't machine-strip every one.
6. Orwell: short words, cut needless words, active voice, no stale metaphors.
7. Plain language (digital.gov): active voice, present tense where possible, turn hidden verbs back into verbs.
8. **Specific beats important.** If a sentence tells the reader something is important, replace it with the detail that would make them conclude that themselves.

---

## D. Final check (run on every draft)

1. Search for A1 words. Each hit gets replaced or cut.
2. Count A2 words per paragraph. If there are 2 or more, rewrite the paragraph.
3. Scan for B1–B6 (strong tells): "not just", "rather than", "pivotal", "-ing" tails with no number, "recognized/praised", "involved in/exposure to", brackets, "Here is".
4. Count em dashes against the B11 limit, and check that punctuation is still varied.
5. **Fact audit.** Every number, client, tool, date and scope must trace to the user's material. Mark anything that doesn't, and ask.
6. **Read-aloud test.** Would the user say this sentence to a hiring manager across a table? If not, rewrite it in the words they'd use.
7. **Cold-reader test** (idea from anthropics `doc-coauthoring`). A fresh reader, given only the document, should be able to say in one sentence what this person did and why they fit this job.

---

## Sources

**Primary (adapted, CC BY-SA 4.0)**
- Wikipedia contributors, "Wikipedia:Signs of AI writing", WikiProject AI Cleanup, revision 1386649346 (2026-11-19). https://en.wikipedia.org/w/index.php?title=Wikipedia:Signs_of_AI_writing&oldid=1386649346 . Licence: CC BY-SA 4.0. Sections used: Content (significance, notability, superficial analyses, vague connection, vague attributions, outline-like conclusions), Language and grammar (AI vocabulary, copulatives, negative parallelisms, rule of three), Style, Communication intended for the user, Signs of human writing, Historical indicators (em dashes, section summaries, promotional language, elegant variation).
- Wikipedia contributors, "Wikipedia:Manual of Style/Words to watch" (puffery and weasel-word lists, checked 2026-11-19). https://en.wikipedia.org/wiki/Wikipedia:Manual_of_Style/Words_to_watch . CC BY-SA 4.0.

**Research on LLM vocabulary**
- Kobak, D., González-Márquez, R., Horvát, E.-Á., Lause, J. "Delving into LLM-assisted writing in biomedical publications through excess vocabulary." *Science Advances* 11(27), 2 July 2025. arXiv:2406.07016.
  - Analysed 15M+ PubMed abstracts from 2010–2024, and estimates at least 13.5% of 2024 abstracts were LLM-processed.
  - Rare excess words: *delves* (frequency ratio 28.0), *underscores* (13.8), *showcasing* (10.7).
  - Common excess words: *potential*, *findings*, *crucial*.
  - Ten-word common marker set: across, additionally, comprehensive, crucial, enhancing, exhibited, insights, notably, particularly, within.
  - 66% of 2024 excess style words were verbs and 14% adjectives.
- Juzek, T. S. & Ward, Z. B. "Why Does ChatGPT 'Delve' So Much? Exploring the Sources of Lexical Overrepresentation in Large Language Models." COLING 2025, pp. 6397–6411. arXiv:2412.11385. Focal words: delve(s/d/ing), showcasing/showcases, boasts, underscore(s/ing), comprehending, intricate/intricacies, surpassing/surpasses, garnered, emphasizing, realm, groundbreaking, advancements, aligns.
- Liang, W. et al. "Monitoring AI-Modified Content at Scale: A Case Study on the Impact of ChatGPT on AI Conference Peer Reviews." ICML 2024. arXiv:2403.07183. In ICLR 2024 reviews, "commendable", "meticulous" and "intricate" were 9.8×, 34.7× and 11.2× more likely to appear; "innovative", "notable" and "versatile" were also tracked.

**Editor and style guides**
- Orwell, G. "Politics and the English Language" (*Horizon*, April 1946). Orwell Foundation: https://www.orwellfoundation.com/the-orwell-foundation/orwell/essays-and-other-works/politics-and-the-english-language/
- Digital.gov (GSA), plain language guide, "Writing for understanding" (successor to the Federal Plain Language Guidelines at plainlanguage.gov). https://digital.gov/guides/plain-language/writing
- Strunk, W. *The Elements of Style* (1918, public domain), composition rules 10–13 and 16–18, as packaged in obra/the-elements-of-style.
- Green, A. Ask a Manager, on subjective self-assessments in résumés: https://www.askamanager.org/2014/09/how-can-my-resume-demonstrate-initiative-problem-solving-work-ethic-and-other-qualities.html (Wayback capture 20140928035416).

**Secondary (MIT-licensed skills consulted for structure; no text copied)**
- blader/humanizer (pattern strength ranking, voice-sample override)
- conorbronsdon/avoid-ai-writing (source-fidelity contract, 1A/1B split)
- santifer/career-ops `modes/_writing.md` ("accuracy always wins over style")
