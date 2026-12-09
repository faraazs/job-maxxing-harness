# Where tailoring runs

The watcher queues kept jobs into batches of up to `batch_max`. A tailoring runner takes each batch, writes a one-page résumé, profile and cover letter per job with Claude Code (the resume-tailor and cover-letter skills, driven by `tools/cloud/tailor-prompt.md`), checks each one with `tools/render/check.py`, and posts the results back. The runner needs this repo checked out, Python with `jinja2` and `pyyaml`, Chrome or Chromium, and `pdfinfo` (poppler).

Ask which fits them. If they use claude.ai with Claude Code on the web, recommend the routine. If they'd rather run on their own machine or pay per use with an API key, recommend the worker or GitHub Actions.

## A. A claude.ai routine (`TAILOR_MODE=routine`)

The watcher fires a claude.ai Claude Code routine once per batch.

1. In claude.ai, create a cloud environment for this repo (their private copy). Setup script: `bash tools/cloud/setup.sh`. Network: allow the watcher's host. Add a network secret for the watcher's host whose value is the bare `BATCH_API_TOKEN` (no "Bearer", no variable name): it is added to the routine's requests to the watcher, so the session never sees the token. Set the environment variable `WATCHER_URL` to the watcher's address.
2. Create a routine on that environment with an API trigger. Its message: "Follow tools/cloud/tailor-prompt.md. The batch id is in the routine-fire-payload block." Model: the most capable Claude model they have, at medium effort.
3. Copy the routine's fire URL and token into the host as `ROUTINE_FIRE_URL` and `ROUTINE_TOKEN`, and set `TAILOR_MODE=routine`.
4. Prompt changes land when they merge to the branch the routine checks out.

The same environment can run the optional routines: discovery (daily, message "Follow tools/cloud/discovery-prompt.md") and follow-up drafts (hourly, message "Follow tools/cloud/followup-prompt.md", with the Gmail and Google Calendar connectors). Limit each routine's tools to what its prompt names.

## B. A worker on their own computer or server (`TAILOR_MODE=pull`)

1. Set `TAILOR_MODE=pull` on the host. Batches then wait at `GET /v1/batches/next` instead of being sent anywhere.
2. On the machine that will tailor: Claude Code installed and signed in, this repo cloned, `pip install jinja2 pyyaml`, Chrome or Chromium (`CHROME_BIN` if it isn't found), and `pdfinfo`.
3. Run `WATCHER_URL=https://<address> BATCH_API_TOKEN=... python3 tools/worker/tailor_worker.py`. It checks every 2 minutes, runs `claude -p` with the tailor prompt for each batch, and prints only batch ids and exit codes. Keep it running with launchd, systemd, or a terminal multiplexer; `--once` takes one batch and exits, for cron.
4. A laptop that sleeps only tailors while it's awake; batches wait (and expire after `batch_expire_s`, then requeue once) in between.

## C. GitHub Actions (`TAILOR_MODE=pull`)

1. Set `TAILOR_MODE=pull` on the host.
2. Copy `docs/examples/tailor-worker.yml` to `.github/workflows/tailor-worker.yml` in their private repo.
3. Add repository secrets `WATCHER_URL`, `BATCH_API_TOKEN` and `ANTHROPIC_API_KEY` (an Anthropic API key; usage is billed to it). The person pastes them in the repo's Settings → Secrets.
4. It runs every 15 minutes and takes at most one batch per run.

## Turning it on

`TAILOR_ENABLED=1` on the host starts batching. Watch the first batch through: the runner's output ends with a SUMMARY table, and `/v1/status` shows the batch done. Open two of the finished résumés with the person before going further.
