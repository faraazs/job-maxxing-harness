#!/usr/bin/env python3
"""Pull-mode tailoring worker: takes batches from your watcher and tailors each one with a headless AI coding agent.

Use it when the watcher runs with TAILOR_MODE=pull, on any machine that has your agent signed in (your laptop, a small
server, a scheduled GitHub Action). Claude Code is the default; TAILOR_AGENT picks codex, gemini, opencode or cursor,
and TAILOR_AGENT_CMD any other command (tools/worker/agents.py). It needs this repository checked out, Chrome or
Chromium, pdfinfo, and:
  WATCHER_URL       your watcher's address
  BATCH_API_TOKEN   the watcher's batch token (never the full WATCHER_API_TOKEN)

  python3 tools/worker/tailor_worker.py          # keep running: check every 2 minutes
  python3 tools/worker/tailor_worker.py --once   # take at most one batch, then exit (for cron or CI)

Each batch runs the agent on tools/cloud/tailor-prompt.md, the same prompt a claude.ai routine uses. The worker prints
only batch ids and exit codes, never a token.
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import agents

ROOT = Path(__file__).resolve().parents[2]
PROMPT = ROOT / "tools" / "cloud" / "tailor-prompt.md"


def next_batch(base, token):
    req = urllib.request.Request(base + "/v1/batches/next", headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read()
    except urllib.error.HTTPError as e:
        raise SystemExit(f"watcher answered HTTP {e.code} for /v1/batches/next") from None
    return json.loads(body)["id"] if body else None


def run(batch_id, agent=None, model=None):
    prompt = PROMPT.read_text() + f"\n\n<routine-fire-payload>{batch_id}</routine-fire-payload>\n"
    print(f"batch {batch_id}: tailoring", flush=True)
    name, code = agents.run(prompt, agent, model)
    print(f"batch {batch_id}: {name} exited {code}", flush=True)
    return code


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--every", type=int, default=120, help="seconds between checks")
    ap.add_argument("--agent", help="which agent to run: " + ", ".join(agents.BUILD) + " (default: TAILOR_AGENT, or claude)")
    ap.add_argument("--model", help="default: TAILOR_MODEL, or opus for claude and the agent's own setting for the rest")
    a = ap.parse_args()
    base = os.environ.get("WATCHER_URL", "").rstrip("/")
    token = os.environ.get("BATCH_API_TOKEN", "")
    if not base or not token:
        sys.exit("set WATCHER_URL and BATCH_API_TOKEN")
    try:
        gone = agents.missing(a.agent)
    except ValueError as e:
        sys.exit(str(e))
    if gone:
        sys.exit(f"{gone} is not installed or not on PATH; no batch was taken")
    while True:
        bid = next_batch(base, token)
        if bid:
            run(bid, a.agent, a.model)
        if a.once:
            return
        if not bid:
            time.sleep(a.every)


if __name__ == "__main__":
    main()
