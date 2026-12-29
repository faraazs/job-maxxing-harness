---
name: writing-rules
description: Use when writing or reviewing any résumé bullet, cover letter, application answer, email or other prose for this job search, and whenever text might read as AI-written (puffed-up words, "not just X but Y", generic openers and closers, -ing tails, em dashes, stated lessons, tidy wrap-ups, metaphors, long Claude-style sentences).
---

# Writing rules

Most AI-sounding prose is generic content, not bad words. A specific fact gets replaced by an important-sounding vague one. So every fix is one of three moves:

1. **State the specific fact** the vague phrase stood for, if the user's material has it.
2. **Cut** the phrase.
3. **Flag it for the user** (in `notes.md`) when the fix needs a fact you don't have.

Never invent a number, name, scope or outcome to make a line concrete. Facts come only from `profile/master-resume.md`; never read `profile/bullet-examples.md` (a writing guide full of placeholders, not facts). Accuracy beats rhythm: don't round, soften or drop a real metric so a line reads better.

**Open questions on an application form:** follow [form-answers.md](form-answers.md) first. It starts from the candidate's own words, not from a draft.

## Checklist (run on every draft)

| # | Look for | Fix |
|---|---|---|
| 1 | Words that became common with chatbots: delve, tapestry, testament, pivotal, underscore, showcase, boasts, garner, intricate, meticulous, vibrant, realm, landscape, interplay, bolster, groundbreaking, innovative, versatile, multifaceted, foster, streamline, empower, elevate, harness, unlock, holistic, transformative, impactful, "aligns with", "serves as", "valuable insights" | Plain word (is, has, shows, got, used) or the fact itself |
| 2 | Two or more of these in one paragraph: across, comprehensive, crucial, key, critical, vital, robust, enhance, insights, notably, particularly, within, significant, valuable, end-to-end, data-driven, cross-functional | Rewrite the paragraph around a fact. One alone is fine |
| 3 | "Not just X, but Y", "it's not X, it's Y", "more than just", "rather than", "isn't only" | Say Y with its evidence. One earned contrast per document is allowed, when the reader really holds the belief you correct |
| 4 | Inflated significance: "played a key role", "set the stage", "shaping the future", "a testament to" | Name the action and what changed |
| 5 | A trailing "-ing" clause carrying an abstraction ("…, ensuring alignment", "…, enabling faster decisions") | Replace with the consequence and a number, or end the sentence. An -ing clause carrying a real metric is fine |
| 6 | Borrowed authority or vague links: "recognized by", "praised for", "involved in", "exposure to" | Say exactly what you did, or cut |
| 7 | Chatbot leftovers: "Here is", "I hope this helps", brackets, `{}`, "insert", "TBD" | Delete. No placeholders ever ship |
| 8 | Stock openers ("I am writing to express my interest", "excited to apply") | One short line naming the role at most; the specific claim arrives by sentence two |
| 9 | Stock closers ("I am confident…", "ideal fit", "strong fit", "I believe my…", "welcome the opportunity", "continued success", "In summary") | End on a concrete next step or one plain thanks |
| 10 | Rule of three by habit; every bullet the same length; every sentence 15–20 words | Keep the items that are true; vary bullet counts and sentence lengths |
| 11 | Em dashes | None: readers now take a single one as a sign of AI. Use commas, colons, semicolons or a period, and don't go commas-and-periods only. Parentheses are fine once or twice; Claude overuses them (row 23) |
| 12 | Résumé clichés: results-driven, detail-oriented, passionate, team player, proven track record, responsible for, utilized, spearheaded, orchestrated, championed, leverage, seamless | Cut, or replace with a plain verb (led, ran, built, wrote, cut, set up) |
| 13 | Bold labels in bullets, bold in a letter, emoji, Title Case Headings | Short plain section labels; no bold in letters |
| 14 | Restating the job ad back to the reader, citing it ("Your posting says…", "The job description asks for…"), or writing about the letter ("In this letter…") | Cut; say the thing itself ("Your customers are banks") and use the space for one story the résumé can't tell. At most one mention of the posting |
| 15 | Enthusiasm and sincerity words: excited, thrilled, eager, drawn to, "what excites me", deeply, truly, genuinely | Cut the word and name the specific thing the interest is in |
| 16 | Staged setups that announce a point before making it ("The part I'd start with is…", "The step that made it hold was…", "The result?", "Here's why"), and a neat one-line moral that ends a paragraph ("That is a conventions problem, and conventions are what my work came down to") | Make the point directly, or end the paragraph on the fact. At most one setup per letter |

### Structure tells (StoryScope)

From a study of 61,608 stories by humans and five models (UMD and Google DeepMind, 2026; numbers in `research/writing/storyscope-findings.md`). Words are only part of it: AI text also has a shape. These rows are about that shape.

| # | Look for | Fix |
|---|---|---|
| 17 | Saying what the story meant: "That taught me…", "That's why I…", "This is what…", "what it came down to", "at its core". AI narrators state the lesson in 76% of stories, humans in 52% | Stop on the fact. The reader draws the lesson. A sentence whose only job is to explain the one before it goes |
| 18 | A growth arc: "I learned", "I realized", "it made me a better…", "since then I've always…" | Say what you did differently next time, as an action with its result, or cut |
| 19 | A tidy wrap-up: a closing paragraph that sums up the letter, ties every thread off, or restates the fit | End on the last concrete fact plus one plain line (availability, a thanks). Loose ends are fine |
| 20 | Every paragraph bent back to one theme ("fit", "the same instinct", "which is exactly what you need") | Let each fact stand on its own. Don't add connective tissue that tells the reader how pieces relate |
| 21 | Metaphor and extended conceits: north star, bridge the gap, engine, DNA, muscle, journey, fuel, spark, "at the heart of"; a figure carried across sentences | Use the literal words. Business writing needs no figures of speech |
| 22 | One earnest register throughout; trait labels ("I'm a natural problem-solver", "I thrive in…", "at heart"); feelings told through the body ("lit me up") | Write how the candidate talks: contractions, plain words, real tool and company names, a dry aside if it's theirs. Show the trait through what they did |
| 23 | The model's own fingerprint (measured on Claude; other models share most of it): most sentences 21 to 35 words, stacked subordinate clauses, frequent parenthetical asides, abstract nouns, summary in place of a moment, and every paragraph the same weight | Most sentences under 20 words, one idea each. At most two asides. Concrete nouns. Give one moment real detail (what was on the screen, who asked, what number moved) and keep the rest short |

### Shape tells in live letters (2026-12-18 review)

From a read of a batch of generated letters against humanizer 5.0 and avoid-ai-writing 3.42. The word-level tells above were gone; these were left.

| # | Look for | Fix |
|---|---|---|
| 24 | The employer's pitch, product or the job's duties paraphrased back ("Your platform lets business users…", "Your team spends much of its time on…", "<Company> sells…") in a sentence with none of the candidate's facts | Cut it. A fact about them goes in the same sentence as the candidate's matching fact ("Your customers move off legacy payroll systems, and at Fernhill Software I…"). The lint warns on one such sentence and fails two |
| 25 | Paragraphs that make the same move in the same order (claim, list of details, result), and one long middle paragraph | Tell the story in time order, in short sentences; drop a paragraph that only restates the résumé. The lint warns on a letter paragraph over 100 words |
| 26 | "The part" staging: "Identity is the part I know from the inside", "the part of the stack I've…" | State the fact. The lint counts it as a staged setup |
| 27 | Unnamed or superlative sources: "the industry's best sources", "experts agree", "studies show" | Name the source, or drop the superlative ("industry sources") |
| 28 | Acronym stacks in a letter sentence ("SAML, OAuth and OpenID Connect, and LDAP and Active Directory") | Keep the one or two the employer uses; the résumé carries the rest |
| 29 | A story stretched onto a job it doesn't match (a marketing-analytics dashboard as the lead for a security operations job) | Write a shorter letter on the closest real facts. A stretch reads as generated faster than any word does |

## Voice sample

If `profile/voice-sample.md` exists, read it before drafting a letter or an answer and match its rhythm, word choice and punctuation. Use it for style only: no fact, number or event comes from it, and it never overrides the facts rules or the checklist.

**Not tells in a résumé:** subjectless past-tense bullets, fragments without articles, repeating plain verbs ("Built… Built…"), a trailing clause that carries a number, short section labels.

## Final pass

1. Run the mechanical pass on plain-text files: `python3 .claude/skills/writing-rules/lint.py <file.txt> --kind cover|answers|prose [--min N --max N]`. For résumés, `tools/render/check.py` runs it on the rendered text; never lint a YAML file. Fix every FAIL. Read every WARN and fix it unless the flagged phrase carries a fact.
2. **Fact audit:** every number, tool, client, date and scope traces to `profile/master-resume.md`. Anything that doesn't is cut or flagged.
3. **Read-aloud test:** would the candidate say this sentence across a table to a hiring manager? If not, rewrite it in their words.
4. **Cold-reader test:** a stranger reading only this text can say in one sentence what the person did and why they fit this job.

Don't fix generic content by swapping phrases. If the paragraph is still generic after the lint passes, it needs a fact or it needs to go.

Sources and licence: see [NOTICE.md](NOTICE.md). Full research: `research/writing/anti-ai-prose-rules.md` and `research/writing/storyscope-findings.md`.
