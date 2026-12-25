"""How to run one unattended prompt with each AI coding agent. tailor_worker.py and run_prompt.py both use this.

Pick the agent with TAILOR_AGENT (or --agent): claude (the default), codex, gemini, opencode or cursor. For any other
command-line agent set TAILOR_AGENT_CMD to its command; "{prompt}" and "{model}" are filled in, and without "{prompt}"
the prompt goes to its standard input:
  TAILOR_AGENT_CMD='myagent run --yes {prompt}'

What each agent may do unattended differs, because the tools do:
  claude, gemini, opencode   an allow-list: edit files, and run python3, grep, ls, pdfinfo and date. It keeps a run on
                             its task, but python3 can do anything you can, so it isn't a sandbox
  codex                      its own sandbox: writes stay in this folder, and commands may use the network
  cursor, TAILOR_AGENT_CMD   no limit from here: run these in a container or on a machine kept for this
"""
import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
DEFAULT = "claude"
DEFAULT_MODELS = {"claude": "opus"}  # every other agent uses the model set in its own config unless one is named
BINARIES = {"claude": "claude", "codex": "codex", "gemini": "gemini", "opencode": "opencode", "cursor": "agent"}
SHELL = ("python3", "grep", "ls", "pdfinfo", "date")


def _claude(prompt, model, web):
    tools = ["Read", "Write", "Edit", "Glob", "Grep", *(f"Bash({c}:*)" for c in SHELL)]
    if web:
        tools += ["WebSearch", "WebFetch"]
    return ["claude", "-p", prompt, "--allowedTools", ",".join(tools), "--permission-mode", "acceptEdits",
            *(["--model", model] if model else [])], {}


def _codex(prompt, model, web):
    # The sandbox blocks the network by default, and the prompts talk to your watcher.
    return ["codex", "exec", "--sandbox", "workspace-write", "-c", "sandbox_workspace_write.network_access=true",
            *(["-c", 'web_search="live"'] if web else []), *(["--model", model] if model else []), prompt], {}


def _gemini(prompt, model, web):
    policies = [HERE / "gemini-policy.toml", *([HERE / "gemini-policy-web.toml"] if web else [])]
    args = [a for p in policies for a in ("--policy", str(p))]
    # The variable, not --skip-trust: with the flag, Gemini CLI skips .gemini/settings.json and never loads AGENTS.md.
    return ["gemini", *args, *(["--model", model] if model else []), "-p", prompt], {"GEMINI_CLI_TRUST_WORKSPACE": "true"}


def _opencode(prompt, model, web):
    allow = "allow" if web else "deny"
    rules = {"*": "deny", "read": "allow", "edit": "allow", "glob": "allow", "grep": "allow", "list": "allow",
             "skill": "allow", "bash": {"*": "deny", **{f"{c} *": "allow" for c in SHELL},},
             "webfetch": allow, "websearch": allow}
    env = {"OPENCODE_CONFIG_CONTENT": json.dumps({"permission": rules})}
    if web:
        env["OPENCODE_ENABLE_EXA"] = "1"  # turns on its web search tool
    return ["opencode", "run", *(["--model", model] if model else []), prompt], env


def _cursor(prompt, model, web):
    return ["agent", "-p", "--force", *(["--model", model] if model else []), prompt], {}


BUILD = {"claude": _claude, "codex": _codex, "gemini": _gemini, "opencode": _opencode, "cursor": _cursor}


def command(prompt, agent=None, model=None, web=False, env=os.environ):
    """(name, argv, stdin text or None, extra environment) for one run. web: the prompt needs web search."""
    custom = env.get("TAILOR_AGENT_CMD")
    if custom and not agent:
        parts = shlex.split(custom)
        if not parts:
            raise ValueError("TAILOR_AGENT_CMD is empty")
        use = model or env.get("TAILOR_MODEL") or ""
        argv = [prompt if p == "{prompt}" else p.replace("{model}", use) for p in parts]
        return parts[0], argv, None if "{prompt}" in parts else prompt, {}
    name = agent or env.get("TAILOR_AGENT") or DEFAULT
    if name not in BUILD:
        raise ValueError(f"unknown agent {name!r}: use one of {', '.join(BUILD)}, or set TAILOR_AGENT_CMD")
    argv, extra = BUILD[name](prompt, model or env.get("TAILOR_MODEL") or DEFAULT_MODELS.get(name), web)
    return name, argv, None, extra


def missing(agent=None, env=os.environ):
    """The command that isn't installed, or None. Checked before a batch is taken, so none is lost to a typo."""
    _, argv, _, _ = command("", agent, env=env)
    return None if shutil.which(argv[0]) else argv[0]


def run(prompt, agent=None, model=None, web=False):
    """Run the prompt in this repository. Returns (agent name, exit code)."""
    name, argv, stdin, extra = command(prompt, agent, model, web)
    r = subprocess.run(argv, cwd=ROOT, env={**os.environ, **extra}, text=True,
                       **({"input": stdin} if stdin is not None else {"stdin": subprocess.DEVNULL}))
    return name, r.returncode
