# profile/facts.yaml (schema 1)

The facts bank, one entry per résumé fact. `tools/board/facts.py extract` builds it from `profile/master-resume.md`.

## Rules
- The master is the home of every word. Fact `text` is a copy that only flows from the master to the YAML. Change words in the master or on the résumé board, then run `extract`.
- The YAML is the home of what the master can't hold: fact ids, the sentence split of each Tsenta paragraph, `lanes`, added `keywords`, `keep` and `alt`. Extract carries those over by id.
- Ids are stored, never derived again. A retired id goes in `retired_ids` and is never reused.
- `python3 tools/board/facts.py check` exits 1 when the file is out of date with the master. `tests/board/test_facts.py` fails in the same case.
- Never in the file: contact details, salary, self-ID, the home city, Targets and the tailoring rules. Extract refuses to write a file that has them.

## Top level
```yaml
schema: 1
source: {file: profile/master-resume.md, sha: <git blob sha of the master>}
roles: [...]        # Experience, newest first, in master order
education: [...]
projects: [...]     # facts
stories: [...]      # facts; empty until the user writes them
answers: [...]      # board answers with no role, from "## Answers to open questions"
skills: [...]
adjacent: [...]     # the tools table: what the user used, and what they may also claim
questions: [...]    # open questions only
retired_ids: []
```

## Facts (`roles[].facts`, `projects`, `stories`)
```yaml
- id: tidewater-migrated-customer-accounts            # stable; never reused
  from: tsenta | bullet | project | story             # a Tsenta sentence, a "More facts" line, a project, a story
  text: Migrated 140 customer accounts to the new billing platform.
  alt: []            # other wordings the user approved; starts empty
  lanes: []          # A PS/Implementation, B Solutions Engineer, C GTM, D AI builder, E Analytics, F TPM; [] = not tagged yet
  keywords: [billing] # Skills items and tools-table terms that appear in the text, then any added on the board
  numbers: ['140']   # every number in the text, by check.py's rule (R2/S3 skipped), as quoted strings
  status: confirmed | needs_detail
  keep: false        # true = the user wants it on every résumé for its role
  label: ...         # projects only: the project's name and date
```
- A Tsenta paragraph becomes one fact per sentence, in order. Joining a role's `tsenta` texts with single spaces gives the paragraph back exactly.
- Tsenta facts are always `confirmed`. They are the user's own words.
- A date counts as numbers (`2026-09-01` gives `2026`, `09`, `01`), the same way check.py traces bullets.

## Roles
```yaml
- id: tidewater-labs
  company: Tidewater Labs
  title: Implementation Engineer
  dates: Jun 2020 – Feb 2023
  facts: [...]
  details:           # the user's filled answers to the role's prompts; raw notes, not bullet wordings
  - {id: tidewater-labs-tools, label: Tools, text: ..., numbers: [...], status: confirmed}
```

## Others
```yaml
education: [{school, degree, dates, details: [{id, label, text, numbers, status}]}]
answers:   [{id, label, text, numbers}]
skills:    [{id, label, items: [..], lanes: []}]          # items are split on top-level commas
adjacent:  [{id, used, claims: [..], ok: false}]           # ok = the user approved claiming them
questions:
- {id, source: blank | curated, about: <role id> | education | projects | stories | general,
   label, prompt, priority: 0-3, hint?, unlocks?}
```
- A blank prompt in the master is a `blank` question, never a fact. Once filled, it becomes a `details` entry and the question goes.
- A `curated` question comes from `tools/board/questions.json`. It goes once the master has a filled field with its `label` under its role, or in the answers section.

## How a fact keeps its id when the master changes
Per role and kind:
- **A board fold** says which ids it edited (with their new text), removed and added. Nothing else may differ, so nothing is guessed. Lanes, keywords, keep and alt from the board are written to the YAML only; the master is left alone.
- **A hand edit of the master:** an unchanged text keeps its id, then a changed text pairs with the most similar old one. If facts are still unpaired on both sides, the extract stops. `extract --allow-new-ids` retires those ids and mints new ones, which drops their lanes, keywords, keep and alt.
- Keywords are kept as stored while a fact's text is unchanged, so one removed on the board stays removed. When the text changes, they are derived again and the board-added ones kept.
- An `alt` wording may only use numbers the fact has, so check.py can still trace it.
