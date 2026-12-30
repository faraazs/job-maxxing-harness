---
name: setup
description: Use when someone says "set me up", wants to start using this repository for their own job search, or wants to change their targets, places, hosting, alerts or tailoring runner later.
---

# Set up the job search

This works in any AI coding agent that can read files and run commands. Where a step differs by agent, the reference file says how.

You are setting up this repository for one person's job search: their résumé facts, what they want, where the watcher runs, how they hear from it, and how tailoring runs. Everything in the repo today belongs to Jordan Rivera, a made-up example person. By the end, nothing of Jordan's is left in their copy.

Ask about anything you need. Never guess an answer about the person, their history or their accounts. Ask one topic at a time, in plain words, and offer a sensible default they can accept with "yes". When they've already answered something (in this conversation, or in a file you're replacing), don't ask again.

## Ground rules

- **Their copy must be private.** Before writing any personal data, check `git remote -v`. If the remote is a public repository, stop and help them make a private copy first (GitHub's "Use this template" button with Private selected, or a new private repo they push to). Personal files are committed, because the watcher deploys from the repo.
- Never print a token, never type a password or token into a web page, and never commit a secret. The person types sign-in codes themselves.
- Contact details, salary figures and self-ID answers stay in `profile/` and `resumes/`, nowhere else: not in commit messages, logs, alerts or chat summaries.
- Ask before anything that spends money, sends anything, or turns on live applications.
- Every fact on a résumé traces to `profile/master-resume.md`. Follow `.claude/skills/writing-rules/SKILL.md` for everything you write in their voice.

## Steps

Show the person this list at the start, and tick it off as you go. They can stop after any step and pick up later.

1. **Check the basics.** Python 3.11 or newer, git, and a private copy of the repo (above). Run the tests once: `python3 -m unittest discover -s tests -t .` (they use frozen example data, so they pass before and after setup).
2. **Tsenta.** A paid Tsenta account is required: Tsenta submits the applications. Follow [reference/tsenta.md](reference/tsenta.md): sign in, save the base profile, check the plan's monthly applications.
3. **What they want.** Ask, one at a time:
   - The job titles they want, and any they never want. Group them into lanes A to F (see the head of `watcher/config/lanes.yaml`). Ask which lane each title belongs to only when it isn't obvious.
   - Remote, hybrid or onsite; their home city; which other cities they'd work in or move to, in order.
   - Level: which seniority, and the most years of experience a posting may ask for.
   - The salary floor for postings that show no range.
   - When they could start, whether they need relocation help, how much work travel is OK, and their work authorization (only what the Tsenta profile doesn't already say).
   - Companies to never apply to (former employers, anyone else), and a reach list of dream companies whose roles they want to apply to by hand.
   - Whether to rank small companies (Series A to C, under about 150 people) higher.
   Write the answers into `watcher/config/places.yaml`, `watcher/config/watcher.yaml` (`enabled_locations`, `tz`, `blocklist`, `reach`, `feeds.tsenta_search`), `watcher/config/lanes.yaml`, and the Targets section of `profile/master-resume.md`. Set `rules.SIZE_POINTS` to zeros in `watcher/rules.py` if they don't want the small-company boost.
4. **The master résumé.** Follow [reference/master-resume.md](reference/master-resume.md): start from their current résumé or Tsenta profile, then interview them one role per question for facts, numbers and stories. Run `python3 tools/board/facts.py extract --allow-new-ids` when it's done.
5. **Base résumés.** For each lane they target, run the resume-tailor skill in base mode. Delete Jordan's base résumés for lanes they don't target. Show them each PDF and fix what they don't like.
6. **Job boards.** Follow [reference/boards.md](reference/boards.md) to give the watcher boards to poll from day one.
7. **Where the watcher runs.** Follow [reference/hosting.md](reference/hosting.md). Ask which they prefer, and recommend one if they have no preference.
8. **Alerts.** Follow [reference/alerts.md](reference/alerts.md). Ask how they want to hear about sends, interviews and problems.
9. **Tailoring.** Follow [reference/tailoring.md](reference/tailoring.md). Ask which AI coding agent should tailor (the one you are running in is the natural default) and where: their own computer or server, GitHub Actions, or, with Claude, a claude.ai routine.
   Empty Jordan's bullet out of `profile/extra-bullets.yaml` (leave `experience: []`). It's where a true, strong fact goes later, when it never reaches a page.
   Then set up saved answers: replace Jordan's entries in `profile/answers.yaml` with the person's own answers from step 3 (travel, relocation, notice period, work authorization), using `tools/answers.py`. Tell them how it works: when a form pauses on a question nobody has answered, they say "check my paused forms", get asked once, and the answer is reused ([tools/cloud/answers-prompt.md](../../../tools/cloud/answers-prompt.md)).
10. **Turn it on in stages.** Each stage is one environment variable on the host; wait for the person's yes before each one.
    1. Watch only (nothing set): check `/health`, then `/v1/status` with the full token, and show them what it found after an hour.
    2. `TAILOR_ENABLED=1`: the first batch tailors. Show them two finished résumés from `/v1/applications` (or the runner's output) before going on.
    3. `SUBMIT_DRY_RUN=1`: Tsenta uploads and checks without applying. Confirm a few pass.
    4. `SUBMIT_ENABLED=1`: live applications. Ask in so many words: "Turn on live applications now?" Remind them that auto-applying can break some job boards' terms.
11. **Optional extras.** Offer, don't push: the discovery routine (`tools/cloud/discovery-prompt.md`) that finds new company boards daily, and the follow-up routine (`tools/cloud/followup-prompt.md`) that answers recruiter mail in their Gmail. It drafts by default. Ask whether it may also send replies to real hiring companies and put agreed interviews on their calendar; only on a yes, set `reply_daily_cap` in watcher.yaml (15 is a sensible cap). Staffing vendors never get a reply, and the watcher refuses any reply holding ID documents or numbers, pay figures or a free-mail recipient. With Claude they run as claude.ai routines; with any other agent, from cron or another scheduler. See "The optional extras" in [reference/tailoring.md](reference/tailoring.md).
12. **Finish.** Search the repo for anything left of Jordan (`grep -rn "Jordan\|Fernhill\|Tidewater\|Bramble" --exclude-dir=tests --exclude-dir=.git .`) and replace or delete it. Commit with a plain message (no personal data in it), push, and confirm the deploy picked it up. Tell them what's running, where to look (`/v1/status`, alerts), and how to change a setting later (ask their agent to run this skill again for that one step).

## Changing one thing later

Run only the step that covers it. Titles or places: step 3, then redeploy. A new job or project: step 4 for that role, then step 5 for the lanes it touches. A new host: step 7, then move the secrets.
