# Where tailoring runs

The watcher queues kept jobs into batches of up to `batch_max`. A tailoring runner takes each batch, writes a one-page résumé, profile and cover letter per job with an AI coding agent (the resume-tailor and cover-letter skills, driven by `tools/cloud/tailor-prompt.md`), checks each one with `tools/render/check.py`, and posts the results back. The runner needs this repo checked out, Python with `jinja2` and `pyyaml`, Chrome or Chromium, and `pdfinfo` (poppler).

Ask which agent and which place fit them. If they use claude.ai with Claude Code on the web, recommend the routine (A). With any other agent, or to run on their own machine, recommend the worker (B). To pay per use with an API key and keep no machine on, recommend GitHub Actions (C).

## Which agent

The worker runs Claude Code unless `TAILOR_AGENT` names another one. Sign in to the agent once on that machine, or set its API key.

| `TAILOR_AGENT` | Tool | API key for CI | What an unattended run may do |
|---|---|---|---|
| `claude` (default) | Claude Code | `ANTHROPIC_API_KEY` | Edit files; run python3, grep, ls, pdfinfo and date |
| `codex` | OpenAI Codex CLI | `CODEX_API_KEY` | Codex's own sandbox: write in this folder, use the network |
| `gemini` | Gemini CLI | `GEMINI_API_KEY` | The same list as Claude Code (`tools/worker/gemini-policy.toml`) |
| `opencode` | OpenCode, with whichever provider or local model it's set up for | that provider's own | The same list as Claude Code |
| `cursor` | Cursor CLI (`agent`) | `CURSOR_API_KEY` | Everything: it runs with `--force`, so use a container or a machine kept for this |

- `TAILOR_MODEL` picks the model, in the form that tool expects (OpenCode wants `provider/model`). Unset, Claude Code uses `opus` and the others use the model in their own settings. Use the strongest model they have: the checks catch an invented fact, not a dull résumé.
- Any other command-line agent: set `TAILOR_AGENT_CMD`, for example `TAILOR_AGENT_CMD='myagent run --yes {prompt}'`. Without `{prompt}`, the prompt goes to its standard input. It has to be able to edit files, run `python3`, and reach the watcher without stopping to ask.
- Codex keeps `.git` read-only in its sandbox. A run that edits a tracked file by mistake therefore gets that edit reported, not undone, at the end of the batch: check `git status` on that machine now and then.
- Google ended Gemini CLI for personal Google accounts in June 2026, so it needs a paid Gemini API key or an enterprise licence. Its replacement, Antigravity CLI (`agy`), isn't built in; try it through `TAILOR_AGENT_CMD`.
- The postings an agent reads are written by strangers. The allow-list keeps a run on its task, but python3 can do anything the person's own account can, so it isn't a sandbox. For any agent, a separate user account or a container is safer than their main login.
- Before turning tailoring on with an agent they haven't used here, watch the first batch closely. This setup has had the most use with Claude Code.

## A. A claude.ai routine (`TAILOR_MODE=routine`, Claude only)

The watcher fires a claude.ai Claude Code routine once per batch.

1. In claude.ai, create a cloud environment for this repo (their private copy). Setup script: `bash tools/cloud/setup.sh`. Network: allow the watcher's host. Add a network secret for the watcher's host whose value is the bare `BATCH_API_TOKEN` (no "Bearer", no variable name): it is added to the routine's requests to the watcher, so the session never sees the token. Set the environment variable `WATCHER_URL` to the watcher's address.
2. Create a routine on that environment with an API trigger. Its message: "Follow tools/cloud/tailor-prompt.md. The batch id is in the routine-fire-payload block." Model: the most capable Claude model they have, at medium effort.
3. Copy the routine's fire URL and token into the host as `ROUTINE_FIRE_URL` and `ROUTINE_TOKEN`, and set `TAILOR_MODE=routine`.
4. Prompt changes land when they merge to the branch the routine checks out.

## B. A worker on their own computer or server (`TAILOR_MODE=pull`)

1. Set `TAILOR_MODE=pull` on the host. Batches then wait at `GET /v1/batches/next` instead of being sent anywhere.
2. On the machine that will tailor: the agent installed and signed in (see "Which agent"), this repo cloned, `pip install jinja2 pyyaml`, Chrome or Chromium (`CHROME_BIN` if it isn't found), and `pdfinfo`.
3. Run `WATCHER_URL=https://<address> BATCH_API_TOKEN=... python3 tools/worker/tailor_worker.py`, with `TAILOR_AGENT=<name>` in front for any agent but Claude Code. It checks every 2 minutes, runs the agent on the tailor prompt for each batch, and prints only batch ids and exit codes. Keep it running with launchd, systemd, or a terminal multiplexer; `--once` takes one batch and exits, for cron.
4. A laptop that sleeps only tailors while it's awake; batches wait (and expire after `batch_expire_s`, then requeue once) in between.

## C. GitHub Actions (`TAILOR_MODE=pull`)

1. Set `TAILOR_MODE=pull` on the host.
2. Copy `docs/examples/tailor-worker.yml` to `.github/workflows/tailor-worker.yml` in their private repo.
3. For an agent other than Claude Code, change the three lines marked in that file: the install command, `TAILOR_AGENT` and the key.
4. Add repository secrets `WATCHER_URL`, `BATCH_API_TOKEN` and the agent's API key (`ANTHROPIC_API_KEY` for Claude Code; usage is billed to it). The person pastes them in the repo's Settings → Secrets.
5. It runs every 15 minutes and takes at most one batch per run.

## The optional extras

Discovery (daily) finds new companies' job boards. Follow-ups (hourly) answer recruiter email.

- **With claude.ai routines:** add them to the environment from A, with the messages "Follow tools/cloud/discovery-prompt.md" and "Follow tools/cloud/followup-prompt.md". Follow-ups also need the Gmail and Google Calendar connectors. Limit each routine's tools to what its prompt names.
- **With any other agent, or on their own machine:** schedule `python3 tools/worker/run_prompt.py discovery` and `python3 tools/worker/run_prompt.py followup` with cron, launchd or systemd. They take the same variables as the worker. Discovery needs an agent that can search the web; OpenCode's search uses the Exa service.
- **What follow-ups cover without claude.ai connectors:** the mailbox Tsenta applies with, once `GMAIL_APP_REFRESH_TOKEN` is set (`tools/watcher/gmail_oauth.py --app-mailbox`). That one goes through the watcher and works with every agent. The main inbox and the calendar need a Gmail and a calendar MCP server added to the agent and allowed for unattended runs, which isn't set up here. Without a calendar, interview requests come to the person instead of being answered.

## Turning it on

`TAILOR_ENABLED=1` on the host starts batching. Watch the first batch through: the runner's output ends with a SUMMARY table, and `/v1/status` shows the batch done. Open two of the finished résumés with the person before going further.
