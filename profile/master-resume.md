# Master résumé (career inventory)

This is the long version: everything true about your work, with no page limit. The tailoring skill picks from it for each job and cuts the résumé to one page, so more detail here makes better résumés.

> **Example person.** Jordan Rivera and every company below are made up. The setup skill replaces this file with yours by interviewing you one role at a time.

The "Tsenta bullet" lines match the work history on your Tsenta profile. Rough notes and fragments are fine under each role; the tailor turns them into bullets.

## Tailoring rules (proposed defaults; edit them)

- **Never change:** employers, dates, degree, certifications, licences and clearances. Background checks compare these, and a mismatch is how offers get pulled.
- **Job titles:** keep exact.
- **Tools and keywords:** may be swapped only for a row marked yes in the "Adjacent tools" table below.
- **Numbers:** only ones written here. The tailor may round them, but never invents them.

## Targets

- **Roles (no order; each gets its own base résumé and cover letter):** Implementation Engineer; Solutions Engineer; Analytics Engineer.
- **Base résumés:**
  - A) Professional Services / Implementation
  - B) Solutions Engineer (pre-sales: same bullets as A, re-weighted toward demos, discovery and proofs of concept)
  - E) Analytics Engineer
- **Titles each résumé applies to:**
  - **A:** Implementation Engineer/Consultant/Manager, Professional Services Engineer, Integration Engineer, Onboarding Engineer, Technical Account Manager, Customer Success Engineer.
  - **B:** Solutions Engineer, Sales Engineer, Solutions Consultant, Solutions Architect (pre-sales).
  - **E:** Analytics Engineer, BI Engineer.
  - **Skip:** Support Engineer, Onboarding Specialist, test automation roles.
- **Level:** mid and senior. Staff titles and postings asking for up to 8 years are judged on the work. Skip principal and director roles, and postings asking for more than 8 years.
- **Remote / hybrid / relocation:** fully remote first. Hybrid or onsite in Denver, New York or San Francisco.
- **Location line on the résumé (the tailor sets it per job):**
  - Remote roles: the home line in `watcher/config/places.yaml`.
  - City roles that are hybrid or onsite: that city's line in the same file, such as "New York, NY (relocating)".
- **Form answers for city roles:**
  - Current location: Denver, CO
  - Willing to relocate: yes
  - Needs relocation assistance: no
  - Work travel: up to 25% of the time
  - Earliest you could start in person: two weeks after an offer
- **Salary floor, for postings with no range:** $120K
- **Never apply to (former employers):** Tidewater Labs, Bramble Analytics.

## Adjacent tools you can speak to in an interview

Tools you haven't used in production but could talk through, because you know the category well. Write **yes** in the OK column for each row you'd defend in an interview. The tailor uses only rows marked yes.

| You used | You can also claim | Strength | Why it's fair | OK? |
|---|---|---|---|---|
| PostgreSQL | MySQL, MariaDB | Close | Same SQL, indexing and schema design; only dialect details differ | yes |
| Looker | Tableau, Metabase, Mode | Close | Dashboards built on SQL | yes |
| dbt | SQLMesh, Dataform | Close | SQL models in git, tested and scheduled | yes |
| Salesforce | HubSpot CRM | Close / Medium | The same objects, fields and workflow rules | yes |
| Postman, REST APIs | GraphQL APIs | Medium | Same request and auth basics; learn queries and schemas | |
| Zapier | Workato, Make, n8n | Close | Triggers, actions and API glue | yes |

## Experience

### Fernhill Software · Senior Implementation Engineer · Mar 2023 – Present
**Tsenta bullet:** Led onboarding for 35 mid-market customers on a payroll and scheduling platform. Built data migration scripts in Python and SQL that moved customers off spreadsheets and legacy HR systems. Cut average go-live time from 11 weeks to 7.

**More facts (facts the tailor may use):**
- Wrote a migration toolkit in Python that maps, validates and loads employee records from CSV exports, with a dry-run report the customer signs off before load.
- Ran discovery and scoping calls with sales for 20 prospects, and wrote the implementation section of 6 RFP responses.
- Built SSO for customers with Okta and Azure AD using SAML.
- Trained 4 new implementation engineers and wrote the team's runbook.
- Built Looker dashboards that show each customer's onboarding status to the account team.

- **Sales and SME work:** Technical lead on discovery and scoping calls with sales before a deal, and on the implementation section of RFP answers.
- **Tools:** Python, SQL, PostgreSQL, Postman, REST APIs, Okta, Azure AD, SAML, Looker, Jira, Salesforce.
- **Hardest problem you solved:** A 4,000-employee customer had three payroll systems with conflicting employee IDs. Built a matching step that joined them by name, birth date and tax ID, and flagged the 2% it couldn't match for HR to settle by hand.

### Tidewater Labs · Implementation Engineer · Jun 2020 – Feb 2023
**Tsenta bullet:** Implemented a billing platform for 60 SaaS customers. Migrated 140 customer accounts from a legacy invoicing system with zero billing errors at cutover. Built integrations with Salesforce and NetSuite through REST APIs and webhooks.

**More facts (facts the tailor may use):**
- Wrote SQL validation queries that compared invoice totals before and after each migration.
- Built Zapier workflows that alerted account managers when a customer's sync failed.
- Answered technical questions on 15 sales calls a quarter for prospects in the final stage.

- **Tools:** SQL, PostgreSQL, Salesforce, NetSuite, REST APIs, webhooks, Zapier, Postman.

### Bramble Analytics · Data Analyst · Aug 2018 – May 2020
**Tsenta bullet:** Built weekly sales and retention reports for 12 regional managers in Looker. Modeled order data in dbt and PostgreSQL. Automated a monthly forecast that used to take two days by hand.

- **Tools:** SQL, dbt, PostgreSQL, Looker, Python, Excel.

## Skills
- **Languages:** SQL, Python
- **Data:** dbt, PostgreSQL, Looker, data modeling, ETL
- **Integrations:** REST APIs, webhooks, Postman, Zapier, Salesforce, NetSuite
- **Identity:** SSO, SAML, Okta, Azure AD

## Education
University of Colorado Boulder · B.S. Information Science · Aug 2014 – May 2018

## Projects and side work
- **Open-source CSV validator (2024):** A small Python library that checks CSV exports against a schema and prints a readable error report.

## Stories for cover letters
One short story per role, each 2 to 5 sentences: the situation, what you did, and what changed. Cover letters draw from these.
1. At Fernhill Software, customers took 11 weeks on average to go live because every migration was done by hand in spreadsheets. I wrote a migration toolkit with a dry-run report the customer signs off before anything loads. Go-live time dropped to 7 weeks, and the team now uses the toolkit on every new customer.
2. At Tidewater Labs, a billing migration for 140 accounts had to finish over one weekend with no invoice errors. I wrote SQL checks that compared every invoice total before and after the move and ran them after each batch. The cutover finished with zero billing errors.
3. At Bramble Analytics, the monthly forecast took two days of copying numbers between spreadsheets. I modeled the order data in dbt and built the forecast as a scheduled report, so it was ready on the first of each month.
