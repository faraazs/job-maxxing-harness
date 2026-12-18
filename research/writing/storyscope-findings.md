# StoryScope: what AI writing does at the level of structure

Source: Jenna Russell, Rishanth Rajendhran, Chau Minh Pham, Mohit Iyyer and John Wieting (University of Maryland and
Google DeepMind), "StoryScope: Investigating idiosyncrasies in AI fiction", arXiv:2604.03136, COLM 2026.
Code and data: https://github.com/jenna-russell/storyscope (MIT, Copyright 2026 Jenna Russell).

## What they did

They took 10,272 writing prompts, each reverse-engineered from a published human short story, and had five models
write a story for each one: GPT-5.4, Claude Sonnet 4.6, Gemini 3 Flash, DeepSeek V3.2 and Kimi K2.5. That gives
61,608 stories of about 5,000 words. An LLM then scored every story on 304 narrative features across 10 dimensions
(plot, agents, style, temporal structure and so on). Narrative features alone tell human from AI at 93.2% macro-F1,
and 30 core features carry most of that. The AI stories sit together in one region of the feature space; the human
ones spread out. The six most-confused pairs in the six-way classifier are all AI against AI.

Their own headline: AI stories over-explain themes, run tidy single-track plots and resolve everything, while human
stories leave more moral ambiguity and more loose ends.

## The numbers we use

Recomputed on 2026-12-10 from the released `data/storyscope_features.parquet` (61,575 scored stories) with
`storyscope_stats.py` in this folder. "AI" pools all five models. Each figure is the share of stories with that value.

| Feature (id) | Value | Human | AI | Claude |
|---|---|---|---|---|
| Narrator comments on the theme or lesson (SIT_MET_501) | yes | 52% | 76% | 80% |
| Thematic explicitness and moralizing (SIT_MET_303) | 4 or 5 of 5 | 41% | 85% | 83% |
| Thematic unity: everything serves one theme (PLT_THM_008) | 5 of 5 | 41% | 74% | 80% |
| Protagonist arc (PLT_MOR_004) | positive growth or enlightenment | 44% | 68% | 80% |
| Ending closure (PLT_MOR_003) | closed, fates settled | 62% | 75% | 79% |
| Aftermath after the climax (PLT_MOR_007) | extended | 15% | 51% | 60% |
| Extended metaphor over several sentences (STY_FIG_004) | present | 40% | 83% | 75% |
| A recurring metaphor motif (STY_FIG_005) | present | 69% | 96% | 93% |
| Sound patterning, alliteration, rhythm (STY_TON_006) | noticeable | 55% | 91% | 82% |
| Parallel or list-like sentence structures (STY_CPX_012) | prominent | 70% | 99% | 99% |
| Register (STY_ALL_015) | mixed, code-switching | 56% | 19% | 7% |
| Tone (STY_TON_021) | earnest or lyrical | 40% | 71% | 83% |
| Tone (STY_TON_021) | ironic or wry | 36% | 13% | 10% |
| Humor (STY_TON_023) | none at all | 12% | 38% | 37% |
| Emotion shown through body sensations and metaphor (AGENT_EMO_009) | dominant | 39% | 81% | 68% |
| Narration labels the character's traits ("she was stubborn") (AGENT_ATTR_004) | yes | 58% | 69% | 74% |
| Information packed into each sentence (STY_TON_029) | 4 of 5 | 36% | 62% | 64% |
| Pop culture or brand-name allusions (STY_ALL_018) | present | 40% | 13% | 9% |

Claude's own fingerprint, where it differs from both humans and the other models:

| Feature (id) | Value | Human | Other AI | Claude |
|---|---|---|---|---|
| Predominant sentence length (STY_CPX_002) | 21 to 35 words | 46% | 41% | 85% |
| Predominant sentence length (STY_CPX_002) | 11 to 20 words | 50% | 58% | 13% |
| Subordination depth (STY_CPX_011) | 4 of 5 | 29% | 26% | 56% |
| Parenthetical asides (STY_CPX_013) | frequent | 14% | 6% | 32% |
| Summary over scene, tell over show (STY_CPX_006) | summary-leaning | 12% | 11% | 24% |
| Concrete vs abstract words (STY_FIG_009) | concrete (4 of 5) | 84% | 68% | 48% |
| Event escalation (EVT_SCH_003) | strong (4 of 5) | 60% | 64% | 32% |
| Event-type variety (EVT_TYP_004) | high | 51% | 51% | 21% |

## What carries over to letters, answers and emails

StoryScope scored fiction, and the authors say the results apply mainly to long-form fiction. Some features (dream
sequences, red herrings, plot twists) don't apply to a cover letter. These do, because they are about how a writer
handles meaning, endings, figures of speech and sentences, and a letter has all four:

1. **Spelling out the meaning.** The strongest signal. AI tells the reader what the story meant ("That taught me…",
   "That's why I care about…"). Humans stop on the event and let the reader draw it.
2. **A growth arc and a tidy wrap-up.** AI protagonists grow and learn; endings settle everything and run long. In a
   letter this is the "I learned / I realized / it made me a better…" arc and the closing paragraph that sums up.
3. **Everything bent to one theme.** Every paragraph circles back to "fit". Humans let a real detail stand without
   tying it to the thesis.
4. **Metaphor and extended conceits.** North stars, bridges, engines, DNA, journeys, a metaphor carried across a
   paragraph.
5. **Sound and rhythm.** Alliteration, cadenced triads, parallel sentence frames. It reads as performed.
6. **One earnest register.** Humans mix registers, use a brand or tool name, and allow a dry line. AI stays earnest
   and never jokes.
7. **Trait labels and body-feeling.** "I'm a natural problem-solver", "it lit me up". Humans show the trait through
   what they did.
8. **Claude-specific:** long sentences (mostly 21 to 35 words), deep subordinate clauses, many parenthetical asides,
   abstract nouns, summary instead of a concrete moment, and flat escalation (every paragraph the same weight). The
   tailoring runner is Claude, so these matter most here. In one real job search, its cover letters had
   median sentence lengths of 19.5 to 24 words.

Caveats: the Claude data is Sonnet 4.6, not the model that writes our letters today, so treat the Claude rows as a
direction, not a measurement. The scoring is itself done by an LLM. None of this is a detector: it says what to
avoid, not how to prove who wrote something.

## Where it landed

- `.claude/skills/writing-rules/SKILL.md`: checklist rows 17 to 23, and row 11 now says to go easy on parentheses.
- `.claude/skills/writing-rules/lint.py`: `LESSON` (stated lessons, growth arcs, summing-up lines), metaphor and
  trait-label phrases in `FLAG_ON_SIGHT`, and, for cover letters and prose, WARNs for long sentences and for more
  than two parenthetical asides.
