"""run_batch against the real watcher service: the queue makes a batch, the API serves it, run_batch posts the
results, and the service stores them. The network secret is stood in for by adding the batch token to each
request (the cloud's proxy does that after the request leaves the VM)."""
import json
import os
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
from unittest import mock

from tests.tailor.test_run_batch import FakeApply, FakeDraft, git
from tests.watcher.test_main_api import CFG, NOW
from tests.watcher.test_tailor_queue import ENV, Post, add_kept
from watcher import db, tailor_queue as tq
from watcher.api import make_server

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "tailor"))
import client  # noqa: E402
import run_batch  # noqa: E402

FULL, BATCH = "full-token", "batch-token"


def with_secret(method, url, body=None):
    headers = {"Authorization": f"Bearer {BATCH}"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        data = r.read()
    return json.loads(data) if data else None


class ContractTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.files, self.root = t / "files", t / "repo"
        self.root.mkdir()
        git(self.root, "init", "-q")
        (self.root / ".gitignore").write_text("applications/_*/\n")
        git(self.root, "add", ".")
        git(self.root, "-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-q", "-m", "init")
        path = t / "w.db"
        self.c = db.connect(str(path))
        db.init_schema(self.c)
        self.keys = [add_kept(self.c, 1, rank=2.0), add_kept(self.c, 2, rank=1.0)]
        self.srv = make_server(str(path), FULL, 0, batch_token=BATCH, files_dir=str(self.files))
        Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.saved = (run_batch._bank_fn, run_batch._draft_fn, run_batch._apply_fn)
        run_batch._bank_fn = lambda: (SimpleNamespace(problems=[], entries=[]), {})
        self.patcher = mock.patch.object(client, "_call", with_secret)
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()
        run_batch._bank_fn, run_batch._draft_fn, run_batch._apply_fn = self.saved
        self.srv.shutdown()
        self.srv.server_close()
        self.c.close()
        self.tmp.cleanup()
        os.environ.pop("TAILOR_FAKE_CHECK", None)

    def batch(self, engine):
        tq.step(self.c, NOW, CFG, {**ENV, "TAILOR_ENGINE": engine}, Post())
        return self.c.execute("SELECT id FROM batches").fetchone()[0]

    def jobs(self):
        return {r["key"]: dict(r) for r in self.c.execute("SELECT key, slug, state, engine, fit FROM tailor_jobs")}

    def test_draft_batch_round_trip(self):
        bid = self.batch("draft")
        run_batch._draft_fn, run_batch._apply_fn = FakeDraft(base_source="base"), FakeApply(ok=True)
        self.assertEqual(run_batch.prepare(bid, self.root, self.base), 0)
        bdir = self.root / "applications" / f"_batch-{bid}"
        for j in self.jobs().values():
            (bdir / j["slug"] / "patch.yaml").write_text("rewordings: []\n")
        self.assertEqual(run_batch.finish(bid, self.root, self.base, restore=self.root), 0)
        jobs = self.jobs()
        self.assertEqual({j["state"] for j in jobs.values()}, {"done"})
        self.assertEqual({j["engine"] for j in jobs.values()}, {"draft"})
        for j in jobs.values():
            self.assertTrue((self.files / j["slug"] / "resume.yaml").exists())
        self.assertEqual(self.c.execute("SELECT state FROM batches WHERE id=?", (bid,)).fetchone()[0], "complete")

    def test_skill_batch_round_trip(self):
        bid = self.batch("skill")
        os.environ["TAILOR_FAKE_CHECK"] = "pass"
        run_batch.prepare(bid, self.root, self.base)
        self.assertEqual(run_batch.finish(bid, self.root, self.base, restore=self.root), 0)
        self.assertEqual({(j["state"], j["engine"]) for j in self.jobs().values()}, {("done", "skill")})

    def test_bank_error_note_and_draft_to_skill_engine_accepted(self):
        bid = self.batch("draft")
        run_batch._bank_fn = lambda: (_ for _ in ()).throw(SystemExit("bad bank"))
        os.environ["TAILOR_FAKE_CHECK"] = "pass"
        run_batch.prepare(bid, self.root, self.base)
        self.assertEqual(run_batch.finish(bid, self.root, self.base, restore=self.root), 0)
        self.assertEqual({(j["state"], j["engine"]) for j in self.jobs().values()}, {("done", "draft_to_skill")})


if __name__ == "__main__":
    unittest.main()
