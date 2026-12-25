# notes.md template

Start the file with these headings at step 3, then fill each in as you finish it. `check.py` needs the five headings marked * (write them without the asterisk), a `Coverage:` line, and no leftover placeholders such as "(in progress)" or `<…>`.

**Fit verdict** (job mode only; base notes leave the section out). Write it last. The first line under the heading starts with one of three words, then the reason:
- `apply`: the master résumé's facts cover the kind of work the role mostly is (implementation, integrations, solutions engineering, analytics, AI building), and no hard requirement is missing.
- `stretch`: a hard requirement has no fact behind it. Name it. There are four kinds:
  - a domain the posting asks experience or knowledge of (EHR, MDM, insurance data, banking, accounting), in its requirements, or in the title and duties when it has no requirements list. The company's industry alone doesn't count when the requirements don't ask for it;
  - managing people: direct reports the role hires, coaches or reviews;
  - a minimum of years in a field the master doesn't show at all. Fewer years than asked, in a field the master does show, isn't a stretch;
  - ML research or model training. Building on LLMs isn't that.
- `skip`: the posting turns out to be outside what the watcher checks: the lanes (for example a people-manager title), the location, or the level. When skip and stretch both fit, write skip.

- Staff title, or 7 to 8 years asked: judge the work, not the title or the number. `apply` when the main work is what the facts show (building with AI, deployments, integrations, customer-facing technical work) and no hard requirement is missing. `stretch` when the facts cover only part of the main work, or the role sets technical direction for several teams. `skip` when it mostly leads or manages other people.
- Pay is never a stretch, and a posted range that tops out a little low isn't a skip: skip on pay only when the top is more than 10% under the master résumé's salary floor.

A missing tool or platform never makes a job a stretch, even when the main work runs on it (a HubSpot or Salesforce admin role is still the kind of work it is); list it under "Keywords missed". Nor does a nice-to-have. The watcher holds stretch and skip jobs back from submitting, and `check.py` fails a verdict line that doesn't start with one of the three words.

**What counts as one keyword:** each distinct tool, platform, method, domain noun or title word in the posting's responsibilities and requirements, counted once per concept (a product's sub-features count once with the product). "Matched" means the résumé says it, or a plain synonym of it, truthfully.

```markdown
# Notes: <Company>, <Role>

## Fit verdict
<apply | stretch | skip>: <the reason, naming the required item>

## Choices
- Lane: <letter> (<why, from the title map>)
- Work mode and location line: <remote → the home line | …> (<the posting's location text>)
- Salary max: <number> (<the range it came from>)

## Keywords matched *
<keyword>: <where it appears, e.g. "Fernhill Software bullet 1", "Skills">
…
Coverage: <matched> of <total> (<percent>%)

## Keywords missed *
<keyword>: <why: no fact names it> → <what would unlock it: "mark the GraphQL row yes", "add HubSpot under Tidewater Labs if true">

## Tool swaps *
None (no Adjacent-tools row is marked yes).   ← or one line per swap with its table row

## Numbers used *
<number as written>: <source line, e.g. "Tidewater Labs Tsenta bullet: Migrated 140 customer accounts">

## Trimmed by build.py
<TRIMMED lines, or "None">

## Check before sending *
- <each judgment call, open question or missing fact for the user>
```
