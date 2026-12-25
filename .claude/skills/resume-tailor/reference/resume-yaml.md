# resume.yaml format

`resume.yaml` is the single source for the PDF and for `profile.json`. Contact details come from `resumes/base/tsenta-profile.json` at build time, so they never go in the YAML.

```yaml
meta:
  mode: job                    # job | base
  lane: A                      # A–F
  company: Example Co          # job mode
  role: Implementation Engineer
  posting_url: https://...
  work_mode: remote            # remote | hybrid | onsite  (see location-salary.md)
  salary_max: 145000           # job mode: top of posted base range, or the estimate when none is posted (location-salary.md); else no_posted_range: true
location_line: Denver, CO      # exactly one line from watcher/config/places.yaml: home.line, or a city's line (see location-salary.md)
experience:                    # every master-résumé role, reverse chronological by start date
  - company: Fernhill Software # exact, as in the master résumé heading
    title: Senior Implementation Engineer
    dates: Mar 2023 – Present
    bullets:                   # most relevant first; build.py trims from the end of the longest role
                               # quote any bullet that contains ": " (build.py repairs it if you don't, and says so)
      - text: Led onboarding for 35 mid-market customers on a payroll and scheduling platform.
        keep: true             # optional: never trimmed
      - Cut average go-live time from 11 weeks to 7.
    candidates:                # job mode only, optional: extra distinct facts, best first; fill.py adds what fits
      - "Built SSO for customers with Okta and Azure AD using SAML."
  # … the other roles, each with at least one bullet …
skills:                        # 2–4 lines; posting's matching terms first; only fact-backed items
  - label: Data and reporting
    items: [SQL, PostgreSQL, dbt, Looker]
  - label: Implementation
    items: [Data migration, REST APIs, SSO and SAML]
education:
  - school: University of Colorado Boulder
    degree: B.S. Information Science
    dates: Aug 2014 – May 2018
```

In a base résumé, a bullet can also carry `lanes: [A, B]` to say which lanes it suits; without it, the bullet counts for that résumé's own lane. To keep an old wording off new résumés after a better bullet replaces it, add a pattern to `profile/retired-wordings.yaml`.

Rules the scripts enforce: every master role present with exact employer, title and dates; education exact; one page; font ≥ 10.5pt; numbers and tools traced; location line valid for the work mode; salary equals the posting's max.

## What build.py writes into profile.json

It copies `resumes/base/tsenta-profile.json` and changes only: `personalInformation.summary` (always empty: résumés have no summary), each `workExperience[].responsibilities` (= that role's final bullets), `skillCategories[].skills` (= your skills items, filed under the base's category ids), `workPreferences.expectedAnnualSalary` (= `salary_max` as a plain string), `canRelocate` (true) and `canWorkInPerson` (true for any hybrid/on-site role on the city list, or at home when home is enabled). Keys, ids, titles, dates, address and demographics stay as they are. The JSON holds personal data: it lives only in `applications/` and `resumes/`; never copy it anywhere else.
