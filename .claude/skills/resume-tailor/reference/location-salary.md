# Lane, location line, work mode, salary and form answers

The user's own answers live in three places: `profile/master-resume.md` (Targets: titles, level, never-apply list, salary floor, form answers), `watcher/config/places.yaml` (home and the cities they'd work in) and `watcher/config/watcher.yaml` (`enabled_locations`, in rank order). Read them; don't ask the user again what they already answered there.

## Lane

Match the posting title against the title map in `profile/master-resume.md` (Targets → "Titles each résumé applies to"). Judge by the description too: a "Solutions Engineer" at an AI company that embeds with customers may be lane D. **Stop** (write the reason in `notes.md`, build nothing) if: the posting is on the Skip list; the employer is on the never-apply list; the title says Staff, Principal, Director, Head of or VP; or the posting's *minimum* experience is more than the master's Level line allows ("5–10 years" has a minimum of 5). "Senior" in a title never stops a job by itself.

**Flag, don't stop** (in "Check before sending"): a coding-round lane (FDE, Applied AI, Harness, GTM) where the posting hints at algorithm interviews; a posting published more than 60 days ago; a lane-B pre-sales posting when the master résumé has no demo, discovery or deal facts (weak fit).

## Location line and `meta.work_mode`

Read the posting's location and workplace type, then `watcher/config/places.yaml` and `enabled_locations`.

| Posting | work_mode | location_line |
|---|---|---|
| Any US-remote option, even alongside offices ("Boston Hybrid \| US Remote", "Remote - US"), when `remote` is enabled | remote | `home.line` |
| Hybrid or on-site in an enabled city | hybrid / onsite | that city's `line`, such as `New York, NY (relocating)` |
| Hybrid or on-site in the home city, when `home` is enabled | hybrid / onsite | `home.line` |
| Hybrid or on-site anywhere else, or non-US only | stop | Write "Not built: location outside the user's list" in `notes.md` and stop |

When a posting lists several offices with no remote option, use the user's highest-ranked enabled place among them (the order of `enabled_locations`). The cover letter's relocation line names the same city.

**When you stop:** keep `posting.md`, and make the first line of `notes.md` `Not built: <reason>`, followed by anything worth knowing if it's built later. `check.py` then reports `RESULT: STOPPED`.

Remote limited to states that exclude the home state: use `home.line` and flag it in `notes.md`. Never write a street address in a relocation city, and never say the candidate already lives there.

## Salary (`meta.salary_max`)

- The top of the posted **base** range, as a plain number: `$120K – $145K` → `145000`. A `"maxValue"` in the posting's structured comp wins.
- Several ranges by location (pay zones or tiers): use the one for where the user applies from. A remote role is paid by home's zone (the zone naming the home city or state, else a catch-all such as "all other US locations"); a city role by that city's zone. In a batch, job.json's `salary_max` is already that zone's top and posting.md's Pay range line names the zone; keep it. If notes.md says no range names where the user applies from, keep job.json's number (the first range) and leave the flag. Outside a batch, if no range names the place, use the first and flag it.
- OTE or commission plans: use the base range when the posting gives one. A structured-comp entry with `"compensationType": "Salary"` is the base.
- Total pay only: when the posting says the range itself includes a bonus or commission (total target compensation, TTC, OTE, on-target earnings, "total compensation including base salary, bonus, equity") and gives no base range, the answer is the top less an assumed 10% bonus: the top ÷ 1.1, rounded up to the thousand (`$200K – $220K OTE` → `200000`). A plain pay range, or a base range with a bonus paid on top ("eligible for an annual bonus"), keeps its top. Don't flag it. A package description that lists a bonus isn't the range, and a line that covers only some roles ("For sales roles, the range provided is the OTE range") doesn't count. In a batch, job.json's `salary_max` already has this applied; keep it.
- No range posted: answer an estimate, three-quarters up the range the company likely pays for this role, rounded up to the thousand and never under the master résumé's salary floor. Set `meta.salary_max` to it and keep `meta.no_posted_range: true`. In a batch, job.json's `salary_max` is already the watcher's estimate, `salary_estimate` says what it rests on, and notes.md's Salary max line gives the range; keep it and don't flag it. Outside a batch, estimate from posted ranges for the same kind of role and level, the company's first, and write the basis in `notes.md`; with nothing comparable, use the floor.
- Hourly or non-USD pay: set `meta.no_posted_range: true` and leave salary out; flag it in `notes.md`. (Once the floor is set, the watcher drops these before they reach a batch.)

## Form answers (written into `profile.json` by `build.py`)

- Current location stays home on every form: `personalInformation` is never changed, except that `build.py` empties its summary (résumés have none).
- `canRelocate`: true. `canWorkInPerson`: true for any hybrid/on-site role this skill builds, unchanged for remote roles.
- Relocation assistance: Tsenta has no field for it. For city roles, write the master's answer in `notes.md`, such as "Relocation assistance: no (no Tsenta field; answer by hand if asked)".
- Start date: the master's "Earliest you could start" answer. The Tsenta base's `canStartImmediately` and `noticePeriodDays` should already match it; flag a mismatch.
