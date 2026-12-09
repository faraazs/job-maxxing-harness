# Job boards to poll

The watcher reads company job boards on Greenhouse, Ashby, Lever and Workable through their public APIs. It finds boards in four ways:

- **Tsenta's job feed** (`feeds.tsenta_*` in watcher.yaml): every job there on one of those four systems puts its company's board on the active list.
- **Remote job boards** (`feeds.remote_sources`): Remotive, Himalayas, Remote OK, Jobicy and We Work Remotely, read for the company boards their jobs link to.
- **The discovery routine** (optional, `tools/cloud/discovery-prompt.md`): searches the web daily for new companies.
- **The pool:** every `ats,slug` CSV in `data/boards/`. The nightly sweep tries each pool board and keeps the ones with a matching posting.

The repo ships an empty `data/boards/pool.csv`, so the first days rely on the feeds. To start with a large pool:

1. Ask whether they want one. A big pool finds more jobs from day one, at the cost of more requests overnight.
2. If yes, the public lists in `github.com/Feashliaa/job-board-aggregator` (its `data/` folder: Greenhouse, Lever and Ashby slugs) are a good source. They are CC BY-NC 4.0: fine for a personal job search, not for anything sold. Tell the person that before downloading.
3. Download the lists, convert them to `ats,slug` rows (ats is `greenhouse`, `ashby`, `lever` or `workable`; slug is the board name in the URL, such as `acme` in `jobs.ashbyhq.com/acme`), and save them as `data/boards/seed.csv`. Drop duplicates.
4. Add any companies the person already knows they like: find each company's board link on its careers page and add the row to `data/boards/pool.csv`.

`data/boards/active.csv` (optional, same columns plus `matches,last_match_published`) seeds boards to poll from the first start, before the sweep finds them. `data/company-size.csv` (ats, slug, company, size, source) tells the ranker which companies are small, mid or large; the discovery routine fills it as it goes.
