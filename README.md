# job-maxxing-harness

An always-on job search you set up by talking to Claude. It watches company job boards, keeps the postings that fit you, writes a one-page résumé and cover letter for each one from your own career facts, and submits the application through Tsenta.

> [!IMPORTANT]
> **You need a paid [Tsenta](https://tsenta.com) account.** Tsenta fills in and submits every application. Your plan's monthly applications set how many go out.
>
> **Auto-applying can break some job boards' terms of service.** You choose what gets sent, and the risk is yours. Everything starts in watch-only mode, and live applications stay off until you turn them on.

## How it works

```mermaid
flowchart LR
    A[Company job boards<br/>Greenhouse, Ashby, Lever, Workable] --> W
    F[Tsenta job feed<br/>remote job boards] --> W
    W[Watcher<br/>filters and ranks postings] -->|batch of jobs| T[Tailoring runner<br/>Claude Code]
    T -->|résumé, profile, cover letter| W
    W -->|checked application| S[Tsenta submits it]
    W -.->|alerts| Y[You]
```

- **The watcher** is a small Python service you host. It polls job boards all day and drops postings that miss your titles, level, places or freshness window. It ranks the rest (small companies can rank higher) and spreads your Tsenta applications over the month.
- **The tailoring runner** is Claude Code following the skills in this repo. For each job it picks the true facts that match the posting, writes the résumé and cover letter in your words, renders a one-page PDF, and runs a check. The check fails any number, tool or employer that isn't in your master résumé.
- **Tsenta** fills in the application form with that résumé, profile and letter.

## Get started

1. Click **Use this template** and create a **private** repository. Your copy will hold your résumé and contact details, so keep it private.
2. Open your copy in Claude Code (in your terminal, the desktop app, or [claude.ai/code](https://claude.ai/code)).
3. Say **"set me up"**.

Claude walks you through the rest and asks about anything it needs:

| Step | What Claude asks or does |
|---|---|
| Tsenta | Signs you in from your terminal and saves your Tsenta profile as the template for every application |
| What you want | Job titles, remote or in person, your home city and the cities you'd move to, level, salary floor, start date, companies to skip, and dream companies to apply to by hand |
| Your master résumé | Starts from your current résumé, then interviews you one job at a time for facts, numbers and stories |
| Base résumés | Builds a one-page résumé per role type and shows you each one |
| Hosting | Deploys the watcher where you choose |
| Alerts | Sets up how you hear about sends, interviews and problems |
| Tailoring | Sets up where Claude tailors each batch |
| Turning it on | Watch only, then tailoring, then a dry run, then live applications, each after your OK |

The repo ships with a made-up example person, Jordan Rivera, so you can see every file filled in before you start. Setup replaces all of it with yours.

## Your choices

| | Options |
|---|---|
| **Watcher hosting** | Railway, Fly.io, Docker on any server or a computer that stays on, or any host that runs Python with a persistent disk |
| **Tailoring** | A claude.ai routine fired for each batch; a worker on your own computer or server running Claude Code; or GitHub Actions with an Anthropic API key |
| **Alerts** | Slack or Discord webhook, phone pushes with ntfy, or email through Gmail |
| **Extras** | A daily routine that finds new companies' job boards, and an hourly routine that answers recruiter email in Gmail: drafts by default, or, if you turn it on, sent replies to real hiring companies (never to staffing vendors, never with ID documents or pay figures) and agreed interviews on your calendar |

## What's in the repo

| Path | What it is |
|---|---|
| `watcher/` | The watcher service: pollers, rules, ranking, the tailoring queue, the Tsenta submitter, alerts and its HTTP API |
| `watcher/config/` | Your settings: `watcher.yaml` (caps, sources, alerts), `places.yaml` (home and cities), `lanes.yaml` (job titles) |
| `profile/` | Your master résumé and the facts file built from it |
| `resumes/base/` | Your Tsenta profile template and one base résumé per role type |
| `.claude/skills/` | `setup`, `resume-tailor`, `cover-letter` and `writing-rules` |
| `tools/render/` | Renders résumé PDFs and checks every claim against your master résumé |
| `tools/tailor/` | Drives one tailoring batch |
| `tools/worker/` | The worker that tailors batches on your own machine or in GitHub Actions |
| `tools/cloud/` | Prompts for the claude.ai routines: tailoring, discovery and follow-up drafts |
| `tools/watcher/` | Sign-in helpers for Tsenta and Gmail, and optional Mac readers for LinkedIn and Wellfound |

## Safety

- Live applications are off until you set `SUBMIT_ENABLED=1`, and setup asks before it does.
- A dry run (`SUBMIT_DRY_RUN=1`) sends each application to Tsenta to check without applying.
- Nothing reaches a résumé or a cover letter unless it traces to your master résumé.
- Companies on your blocklist are never contacted, and roles at your reach-list companies come to you instead of being sent.
- Tokens stay on your host and your computer. Alerts and logs carry no personal data.

## Development

```sh
pip install -r requirements.txt jinja2
python3 -m unittest discover -s tests -t .
```

The tests run on frozen example settings in `tests/fixtures/` and need no accounts or credentials. Rendering tests need Chrome or Chromium (`CHROME_BIN`) and `pdfinfo`; they skip without them.

## License

MIT. The writing-rules skill adapts Wikipedia's "Signs of AI writing" and is shared under CC BY-SA 4.0. See [NOTICE.md](NOTICE.md). This project isn't affiliated with Tsenta or any job board.
