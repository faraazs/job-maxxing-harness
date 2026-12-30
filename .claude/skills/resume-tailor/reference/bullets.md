# Bullets and skills

Craft rules from `research/writing/patterns.md` (Part 1).

## Bullet anatomy

`[plain past-tense verb] [specific thing] [for whom / at what scale], [result: metric, or who adopted it]`

- Put the result at the end, or lead with it. Never bury it mid-sentence.
- No metric? Use adoption or scope as the proof: who uses it, how widely ("a migration toolkit the team now uses on every new customer"). Don't reach for a number.
- Honest scope: say exactly what the candidate's part was ("worked with the CTO to refactor…" stays a partnership, not "led").
- Plain verbs, repeated freely: built, wrote, cut, moved, set up, ran, led, configured, created, managed. Past tense for every bullet, current roles included.
- Tools go in Skills. Name a tool inside a bullet only when it is the point and that role's fact lines name it (in the example master: Python and SQL at Fernhill Software, Salesforce and NetSuite at Tidewater Labs, Looker and dbt at Bramble Analytics).
- One to two lines each. Uneven counts are good.
- To shorten a master line, cut words and keep the rest as the master has it. Don't add joining words (", covering", ", including") to merge or reshape it. `check.py` lets a cut-down master line through, but new wording can match `bullet-examples.md` and fail.

## How many bullets

- Roles that match the posting: as many bullets as there are distinct facts that serve the posting, usually 3–6. A role with one fact line usually makes 2–3 bullets. Never restate a fact to pad.
- Older or less relevant roles: 1–2 bullets.
- `profile/role-bullets.yaml` can set a min and max for a role, when the person wants one job to stand out. A `lanes:` entry gives a role other counts for one lane. Its counts win over the two lines above; the draft engine and the trim read it.

## Fill the page (bullets before type size)

Use as many relevant bullets as one page holds. Extra room goes to bullets first; bigger type is what's left over.
1. Put the bullets every résumé for this posting needs under `bullets:`. Put each further distinct fact that matches the posting under that role's `candidates:`, best first. A candidate must be a fact from the master résumé like any bullet. Don't add filler; a role with no further matching fact has no candidates.
2. Run `python3 tools/render/fill.py applications/<folder>` once. It adds the longest run of candidates (in role order, then rank) that keeps the page at 10.5pt or above, removes the `candidates` keys, rebuilds, and prints `ADDED n` and a `LEFT OUT:` line per candidate it couldn't fit. Copy the `LEFT OUT:` lines into `notes.md`'s trims.
3. Don't rebuild one bullet at a time. If you change wording afterwards, run `build.py` again; it trims if the page overflows.
- Order bullets within each role so the posting's needs come first. Keep roles in reverse chronological order by start date, as in the master résumé.

## Using the posting's words (aggressive tailoring, truthfully)

For each posting keyword, find the fact that does the same thing and use the posting's noun for it. "Weekly sales reports in Looker" → the posting's "analytics", "dashboards", "self-serve reporting". "Built SSO with Okta using SAML" → "identity and access management", "security". If no fact does it, the keyword goes under "Keywords missed" with what would unlock it (approve an Adjacent-tools row, or add the fact under a role in the master résumé). No keyword blocks, no hidden text, no adjectives pasted from the ad.

## No summary or headline

The résumé is a standard chronological page: the name row, then Experience, Skills and Education. Don't write a summary, profile, objective or headline line, and don't add a `summary` key to `resume.yaml` (`build.py` drops one if it finds it). The posting's nouns go in the bullets and Skills, and the first bullets of each matching role do the job a summary used to.

## Skills

Two to four grouped lines (for example "Data and reporting", "Implementation", "Automation and AI tools"). Posting-matching items first. Items come from the fact lines or the tool names in the "You used" column (not its descriptive phrases); plain capability phrases are fine when a fact backs them (data migration, SQL reporting, SSO configuration). A tool that appears only in that column, tied to no role: when you list one, add "confirm where <tool> was used" to "Check before sending".

## Lane emphasis (facts only)

Write one line per lane the user targets: which facts lead for that lane. The setup skill fills this in with the user. For the example person:

- **A Implementation / PS:** Fernhill onboarding, the migration toolkit and the go-live cut; Tidewater billing migrations and integrations.
- **B Solutions (pre-sales):** same body as A; lead with the discovery and scoping calls, RFP sections and sales-call support. Don't claim demos or deals unless the master résumé lists them.
- **E Analytics:** Bramble dbt models and Looker reports; Fernhill onboarding dashboards; Tidewater SQL validation.
