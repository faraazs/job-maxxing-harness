# job-maxxing-harness

An always-on job search you set up by talking to your AI coding agent: Claude Code, Codex, Gemini CLI, OpenCode, Cursor or another one. It watches company job boards, keeps the postings that fit you, writes a one-page résumé and cover letter for each one from your own career facts, and submits the application through Tsenta.

> [!IMPORTANT]
> **You need a paid [Tsenta](https://tsenta.com) account.** Tsenta fills in and submits every application. Your plan's monthly applications set how many go out.
>
> **Auto-applying can break some job boards' terms of service.** You choose what gets sent, and the risk is yours. Everything starts in watch-only mode, and live applications stay off until you turn them on.

## How it works

```mermaid
flowchart LR
    A[Company job boards<br/>Greenhouse, Ashby, Lever, Workable] --> W
    F[Tsenta job feed<br/>remote job boards] --> W
    W[Watcher<br/>filters and ranks postings] -->|batch of jobs| T[Tailoring runner<br/>your AI agent]
    T -->|résumé, profile, cover letter| W
    W -->|checked application| S[Tsenta submits it]
    W -.->|alerts| Y[You]
```

- **The watcher** is a small Python service you host. It polls job boards all day and drops postings that miss your titles, level, places or freshness window. It ranks the rest (small companies can rank higher) and spreads your Tsenta applications over the month.
- **The tailoring runner** is an AI coding agent following the skills in this repo. For each job it picks the true facts that match the posting, writes the résumé and cover letter in your words, renders a one-page PDF, and runs a check. The check fails any number, tool or employer that isn't in your master résumé.
- **Tsenta** fills in the application form with that résumé, profile and letter.

## Get started

1. Click **Use this template** and create a **private** repository. Your copy will hold your résumé and contact details, so keep it private.
2. Open your copy in your AI coding agent. See [Which AI you can use](#which-ai-you-can-use).
3. Say **"set me up"**.

Your agent walks you through the rest and asks about anything it needs:

| Step | What it asks or does |
|---|---|
| Tsenta | Signs you in from your terminal and saves your Tsenta profile as the template for every application |
| What you want | Job titles, remote or in person, your home city and the cities you'd move to, level, salary floor, start date, companies to skip, and dream companies to apply to by hand |
| Your master résumé | Starts from your current résumé, then interviews you one job at a time for facts, numbers and stories |
| Base résumés | Builds a one-page résumé per role type and shows you each one |
| Hosting | Deploys the watcher where you choose |
| Alerts | Sets up how you hear about sends, interviews and problems |
| Tailoring | Sets up which agent tailors each batch, and where |
| Turning it on | Watch only, then tailoring, then a dry run, then live applications, each after your OK |

The repo ships with a made-up example person, Jordan Rivera, so you can see every file filled in before you start. Setup replaces all of it with yours.

## Your choices

| | Options |
|---|---|
| **Watcher hosting** | Railway, Fly.io, Docker on any server or a computer that stays on, or any host that runs Python with a persistent disk |
| **Tailoring** | A worker on your own computer or server running your agent; GitHub Actions with your provider's API key; or, with Claude, a claude.ai routine fired for each batch |
| **Alerts** | Slack or Discord webhook, phone pushes with ntfy, or email through Gmail |
| **Extras** | A daily run that finds new companies' job boards, and an hourly one that answers recruiter email in Gmail: drafts by default, or, if you turn it on, sent replies to real hiring companies (never to staffing vendors, never with ID documents or pay figures) and agreed interviews on your calendar |
| **Form questions** | When a form pauses on something your résumé doesn't say, tell your agent "check my paused forms". It asks you once, saves the answer, and reuses it. Signatures, legal statements and ID numbers always come back to you, and nothing is sent without your OK. Needs Tsenta's MCP server in your agent |

## Which AI you can use

The watcher, the résumé renderer and the checks are plain Python and call no AI. The rest is instructions in Markdown that any capable coding agent can follow.

| | Setup and editing by chat | Unattended tailoring | Checked |
|---|---|---|---|
| **Claude Code** | Yes | Default | In daily use |
| **OpenAI Codex** | Yes | `TAILOR_AGENT=codex` | Its command line, with a stand-in model: no real résumé yet |
| **Gemini CLI** | Yes, with a paid Gemini API key or an enterprise licence | `TAILOR_AGENT=gemini` | Its command line, with a stand-in model: no real résumé yet |
| **OpenCode** (any provider, or a local model) | Yes | `TAILOR_AGENT=opencode` | Its command line, with a stand-in model: no real résumé yet |
| **Cursor** | Yes | `TAILOR_AGENT=cursor` | From Cursor's docs only |
| **Another agent** | If it reads `AGENTS.md`, or you tell it to | `TAILOR_AGENT_CMD` | No |

"Stand-in model" means the real tool ran with scripted answers in place of its AI. It loaded the rules and skills, ran the commands, reached a test watcher, and (Gemini CLI and OpenCode) refused a command off the list. Nobody has compared how well each model writes, so read your first few résumés closely.

**What only works with Claude:**

- **Tailoring that starts by itself in the cloud.** The watcher can fire a claude.ai routine the moment a batch is ready. With any other agent, a worker checks for batches every couple of minutes, on a machine that stays on or in GitHub Actions.
- **Reading your main inbox and calendar.** The follow-up run is written for claude.ai's Gmail and Google Calendar connectors. With other agents it covers only the mailbox Tsenta applies with, unless you add your own Gmail and calendar tools.
- **The master résumé board.** It's an optional claude.ai page for editing your facts. Everyone else edits `profile/master-resume.md`, by hand or by asking the agent.

**Tsenta is required whichever AI you use.**

## What's in the repo

| Path | What it is |
|---|---|
| `watcher/` | The watcher service: pollers, rules, ranking, the tailoring queue, the Tsenta submitter, alerts and its HTTP API |
| `watcher/config/` | Your settings: `watcher.yaml` (caps, sources, alerts), `places.yaml` (home and cities), `lanes.yaml` (job titles) |
| `profile/` | Your master résumé, the facts file built from it, and your saved answers to form questions |
| `resumes/base/` | Your Tsenta profile template and one base résumé per role type |
| `AGENTS.md` | The rules every agent follows here. `CLAUDE.md` imports it, and `.gemini/settings.json` points Gemini CLI at it |
| `.claude/skills/` | `setup`, `resume-tailor`, `cover-letter`, `intro-message`, `writing-rules` and the Claude-only `master-board`. `.agents/skills/` links to them for Codex and Gemini CLI |
| `tools/render/` | Renders résumé PDFs and checks every claim against your master résumé |
| `tools/tailor/` | Drives one tailoring batch |
| `tools/worker/` | The worker that tailors batches on your own machine or in GitHub Actions, and how it runs each agent |
| `tools/cloud/` | The prompts for tailoring, discovery and follow-ups, and the claude.ai routine setup |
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

MIT. The writing-rules skill adapts Wikipedia's "Signs of AI writing" and is shared under CC BY-SA 4.0. See [NOTICE.md](NOTICE.md). This project isn't affiliated with Tsenta, any AI provider or any job board.
