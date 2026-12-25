import json
import os
import subprocess
import sys
import tempfile
import threading
import tomllib
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "worker"))
import agents  # noqa: E402

BATCH = "b20260101000000abcd"


class CommandTest(unittest.TestCase):
    def cmd(self, env=None, **kw):
        return agents.command("PROMPT", env=env or {}, **kw)

    def test_claude_is_the_default_and_keeps_its_command(self):
        name, argv, stdin, extra = self.cmd()
        self.assertEqual((name, argv[:3], stdin, extra), ("claude", ["claude", "-p", "PROMPT"], None, {}))
        self.assertEqual(argv[-2:], ["--model", "opus"])
        self.assertIn("acceptEdits", argv)

    def test_every_agent_gets_the_prompt_as_one_argument(self):
        for name in agents.BUILD:
            _, argv, stdin, _ = self.cmd({"TAILOR_AGENT": name})
            self.assertEqual(argv[0], agents.BINARIES[name])
            self.assertEqual((argv.count("PROMPT"), stdin), (1, None), name)

    def test_only_claude_has_a_default_model(self):
        for name in agents.BUILD:
            self.assertEqual("--model" in self.cmd({"TAILOR_AGENT": name})[1], name == "claude")
            argv = self.cmd({"TAILOR_AGENT": name, "TAILOR_MODEL": "m1"})[1]
            self.assertEqual(argv[argv.index("--model") + 1], "m1")

    def test_codex_stays_sandboxed_with_the_network_on(self):
        argv = self.cmd({"TAILOR_AGENT": "codex"})[1]
        self.assertEqual(argv[argv.index("--sandbox") + 1], "workspace-write")
        self.assertIn("sandbox_workspace_write.network_access=true", argv)

    def test_gemini_trusts_the_folder_so_it_reads_agents_md(self):
        _, argv, _, extra = self.cmd({"TAILOR_AGENT": "gemini"})
        self.assertEqual(extra, {"GEMINI_CLI_TRUST_WORKSPACE": "true"})
        self.assertNotIn("--skip-trust", argv)

    def test_opencode_denies_what_is_not_listed(self):
        rules = json.loads(self.cmd({"TAILOR_AGENT": "opencode"})[3]["OPENCODE_CONFIG_CONTENT"])["permission"]
        self.assertEqual((rules["*"], rules["bash"]["*"], rules["webfetch"]), ("deny", "deny", "deny"))
        self.assertEqual(list(rules)[0], "*")  # the last match wins, so the catch-all comes first
        web = json.loads(self.cmd({"TAILOR_AGENT": "opencode"}, web=True)[3]["OPENCODE_CONFIG_CONTENT"])["permission"]
        self.assertEqual((web["webfetch"], web["websearch"]), ("allow", "allow"))

    def test_web_tools_only_when_asked(self):
        for name, mark in (("claude", "WebSearch"), ("codex", "web_search"), ("gemini", "gemini-policy-web")):
            self.assertNotIn(mark, " ".join(self.cmd({"TAILOR_AGENT": name})[1]))
            self.assertIn(mark, " ".join(self.cmd({"TAILOR_AGENT": name}, web=True)[1]))

    def test_custom_command(self):
        env = {"TAILOR_AGENT_CMD": "mine run --m={model} {prompt}", "TAILOR_MODEL": "m1", "TAILOR_AGENT": "codex"}
        self.assertEqual(self.cmd(env), ("mine", ["mine", "run", "--m=m1", "PROMPT"], None, {}))
        self.assertEqual(self.cmd({"TAILOR_AGENT_CMD": "mine run"}), ("mine", ["mine", "run"], "PROMPT", {}))
        self.assertEqual(self.cmd(env, agent="codex")[0], "codex")  # --agent on the command line wins

    def test_unknown_agent(self):
        with self.assertRaises(ValueError):
            self.cmd({"TAILOR_AGENT": "nope"})


class WorkerTest(unittest.TestCase):
    """The worker against a stub watcher, with a stub agent."""

    def setUp(self):
        self.asked = asked = []

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                asked.append((self.path, self.headers.get("Authorization")))
                body = json.dumps({"id": BATCH}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def worker(self, **env):
        base = {k: v for k, v in os.environ.items() if not k.startswith("TAILOR_")}
        return subprocess.run([sys.executable, str(ROOT / "tools/worker/tailor_worker.py"), "--once"], text=True,
                              capture_output=True, timeout=60,
                              env={**base, "WATCHER_URL": f"http://127.0.0.1:{self.srv.server_port}",
                                   "BATCH_API_TOKEN": "tok", **env})

    def test_a_batch_reaches_the_agent(self):
        with tempfile.TemporaryDirectory() as d:
            stub, got = Path(d) / "agent.py", Path(d) / "got.txt"
            stub.write_text(f"import sys\nopen({str(got)!r}, 'w').write(sys.stdin.read())\n")
            r = self.worker(TAILOR_AGENT_CMD=f"{sys.executable} {stub}")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn(f"<routine-fire-payload>{BATCH}</routine-fire-payload>", got.read_text())
        self.assertEqual(self.asked, [("/v1/batches/next", "Bearer tok")])
        self.assertNotIn("tok", r.stdout.replace("tailoring", ""))

    def test_no_batch_is_taken_when_the_agent_is_missing(self):
        r = self.worker(TAILOR_AGENT_CMD="no-such-agent-here {prompt}")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no batch was taken", r.stderr)
        self.assertEqual(self.asked, [])


class LayoutTest(unittest.TestCase):
    """The files other agents look for must stay in step with .claude/skills."""

    def test_every_skill_is_linked_and_listed(self):
        skills = {p.parent.name for p in (ROOT / ".claude/skills").glob("*/SKILL.md")}
        rules = (ROOT / "AGENTS.md").read_text()
        for s in skills:
            link = ROOT / ".agents/skills" / s
            self.assertTrue((link / "SKILL.md").samefile(ROOT / ".claude/skills" / s / "SKILL.md"),
                            f"run: ln -s ../../.claude/skills/{s} .agents/skills/{s}")
            self.assertIn(f".claude/skills/{s}/SKILL.md", rules)
        self.assertEqual({p.name for p in (ROOT / ".agents/skills").iterdir()}, skills)

    def test_claude_and_gemini_read_agents_md(self):
        self.assertEqual((ROOT / "CLAUDE.md").read_text().strip(), "@AGENTS.md")
        self.assertIn("AGENTS.md", json.loads((ROOT / ".gemini/settings.json").read_text())["context"]["fileName"])

    def test_gemini_policies_parse(self):
        for p in (ROOT / "tools/worker").glob("*.toml"):
            self.assertTrue(tomllib.loads(p.read_text())["rule"])


if __name__ == "__main__":
    unittest.main()
