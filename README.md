# job-maxxing-harness

An always-on job search you set up by talking to your AI coding agent. It watches company job boards, writes a one-page résumé and cover letter for each job that fits you, and submits the application through Tsenta.

It works with Claude Code, Codex, Gemini CLI, OpenCode, Cursor and others. [Claude Code has had the most use](#which-ai-you-can-use).

> [!IMPORTANT]
> **You need a paid [Tsenta](https://tsenta.com) account, whichever AI you use.** Tsenta fills in and submits every application, and your plan sets how many go out each month.
>
> **Auto-applying can break some job boards' terms of service.** You choose what gets sent, and the risk is yours. Nothing is sent until you turn on live applications.

<p align="center">
  <img src="docs/images/example-resume.png" width="680" alt="One-page example résumé for Jordan Rivera, with three jobs, a skills list and a degree">
</p>
<p align="center"><em>One of the example résumés in this repo. Jordan Rivera is made up, and setup replaces Jordan with you.</em></p>

## Get started

1. Click **Use this template** and create a **private** repository. It will hold your résumé and contact details.
2. Open your copy in your AI coding agent.
3. Say **"set me up"**.

Your agent asks about anything it needs, one topic at a time. You can stop after any step and pick it up later:

1. **Tsenta.** You sign in from your terminal, and it saves your Tsenta profile as the template for every application.
2. **What you want.** Job titles, level, places, salary floor, start date, companies to skip, and dream companies you'd rather apply to by hand.
3. **Your master résumé.** It starts from your current résumé, then interviews you about each job for facts, numbers and stories.
4. **Base résumés.** It builds one for each type of role and shows you each one.
5. **Hosting, alerts and tailoring.** You pick from [the options below](#what-you-can-choose).
6. **Turning it on.** Watch only, then tailoring, then a dry run, then live applications. Each one waits for your OK.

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

**The watcher** is a small Python service you host. It checks job boards all day and drops postings that miss your titles, level, places or age limit. It ranks what's left, with small companies higher if you like, and spreads your Tsenta applications over the month.

**The tailoring runner** is your AI agent following the skills in this repo. For each job it picks the facts that match the posting, writes the résumé and cover letter, and makes a one-page PDF.

**A check** then compares the result with your master résumé. It fails a changed employer, title or date, and any number your master résumé doesn't have. It also fails a tool on its watch list unless you've used it or approved it as a close match.

**Tsenta** fills in the form with that résumé, profile and letter.

## What you can choose

| | Options |
|---|---|
| **Where the watcher runs** | Railway, Fly.io, Docker on any machine that stays on, or any host with Python and a persistent disk |
| **Where tailoring runs** | Your own computer or server, GitHub Actions with your provider's API key, or a claude.ai routine (Claude only) |
| **Alerts** | Slack, Discord, phone pushes with ntfy, or email through Gmail |

Three extras are optional:

- **Find more job boards.** A daily run looks for new companies' boards.
- **Answer recruiter email.** An hourly run writes drafts. If you turn sending on, it can also reply to real hiring companies and put agreed interviews on your calendar. It never answers staffing vendors, and never sends ID documents or pay figures.
- **Answer form questions once.** When a form pauses on something your résumé doesn't say, tell your agent "check my paused forms". It asks you, saves the answer and reuses it. Signatures, legal statements and ID numbers always come back to you, and nothing is sent without your OK. Your agent needs Tsenta's MCP server for this.

## Which AI you can use

The watcher, the résumé renderer and the checks are plain Python and call no AI. The rest is Markdown instructions that a capable coding agent can follow.

| | Setup by chat | Unattended tailoring | How far it's been tested |
|---|---|---|---|
| **Claude Code** | Yes | Default | In daily use |
| **OpenAI Codex** | Yes | `TAILOR_AGENT=codex` | Command line only, with a stand-in model |
| **Gemini CLI** | Yes, with a paid Gemini API key or an enterprise licence | `TAILOR_AGENT=gemini` | Command line only, with a stand-in model |
| **OpenCode** (any provider, or a local model) | Yes | `TAILOR_AGENT=opencode` | Command line only, with a stand-in model |
| **Cursor** | Yes | `TAILOR_AGENT=cursor` | Not run. Built from Cursor's docs |
| **Another agent** | If it reads `AGENTS.md`, or you tell it to | `TAILOR_AGENT_CMD` | Not tested |

**No model other than Claude has written a real résumé with this yet.** "Stand-in model" means the real tool ran with scripted answers in place of its AI. It loaded the rules and skills, ran the commands and reached a test watcher. Nobody has compared how well each model writes, so read your first few résumés closely.

### What only works with Claude

- **Tailoring that starts by itself in the cloud.** The watcher can start a claude.ai routine as soon as a batch is ready. Other agents use a worker that checks for batches, either on a machine that stays on or in GitHub Actions.
- **Reading your main inbox and calendar.** The recruiter email run uses claude.ai's Gmail and Google Calendar connectors. With other agents it covers only the mailbox Tsenta applies with, unless you add your own Gmail and calendar tools.
- **The master résumé board.** This is an optional claude.ai page for editing your facts. With any other agent, edit `profile/master-resume.md` yourself or ask the agent to.

## Safety

- Live applications stay off until you set `SUBMIT_ENABLED=1`. Setup asks first.
- A dry run (`SUBMIT_DRY_RUN=1`) has Tsenta check each application without sending it.
- Companies on your blocklist are skipped. Jobs at your dream companies come to you as alerts.
- Tokens stay on your host and your computer. Alerts and logs carry no personal data.

## Working on the code

```sh
pip install -r requirements.txt jinja2
python3 -m unittest discover -s tests -t .
```

The tests use frozen example settings and need no accounts. The rendering tests also need `pdfinfo` and Chrome or Chromium (`CHROME_BIN`), and skip without them.

The [repo map](docs/repo-map.md) says what each folder is for. [AGENTS.md](AGENTS.md) has the rules every agent follows here.

## License

MIT, except the writing-rules skill. That one adapts Wikipedia's "Signs of AI writing" and is shared under CC BY-SA 4.0. See [NOTICE.md](NOTICE.md).

This project isn't affiliated with Tsenta, any AI provider or any job board.
