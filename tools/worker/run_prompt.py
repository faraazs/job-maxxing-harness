#!/usr/bin/env python3
"""Run one of the scheduled prompts in tools/cloud/ once with your AI coding agent, on your own machine.

Use it from cron, launchd or a CI schedule when you don't use claude.ai routines:
  python3 tools/worker/run_prompt.py discovery   # daily: finds new companies' job boards
  python3 tools/worker/run_prompt.py followup    # hourly: drafts replies to recruiter email

It needs WATCHER_URL and BATCH_API_TOKEN, like tailor_worker.py. Pick the agent with TAILOR_AGENT or --agent
(tools/worker/agents.py).
"""
import argparse
import os
import sys

import agents

PROMPTS = {"discovery": True, "followup": False}  # name: whether it searches the web


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name", choices=sorted(PROMPTS))
    ap.add_argument("--agent", help=", ".join(agents.BUILD))
    ap.add_argument("--model")
    a = ap.parse_args()
    if not os.environ.get("WATCHER_URL") or not os.environ.get("BATCH_API_TOKEN"):
        sys.exit("set WATCHER_URL and BATCH_API_TOKEN")
    try:
        gone = agents.missing(a.agent)
    except ValueError as e:
        sys.exit(str(e))
    if gone:
        sys.exit(f"{gone} is not installed or not on PATH")
    agent, code = agents.run(f"Read tools/cloud/{a.name}-prompt.md and follow it exactly.", a.agent, a.model, PROMPTS[a.name])
    print(f"{a.name}: {agent} exited {code}", flush=True)
    sys.exit(code)


if __name__ == "__main__":
    main()
