import json
import unittest
from datetime import timedelta

from tests.watcher.test_main_api import CFG, NOW, fresh_db
from tests.watcher.test_notify_digest import NOW as DNOW, CFG as DCFG, seeded, with_tailored
from tests.watcher.test_tailor_queue import ENV, Post, add_kept
from watcher import api, tailor_queue as tq
from watcher.digest import build_digest


def run_batches(c, env, n):
    engines = []
    t = NOW
    for i in range(n):
        add_kept(c, 100 + i, at=t)
        tq.step(c, t, CFG, env, Post())
        bid, eng = c.execute("SELECT id, engine FROM batches ORDER BY created_at DESC LIMIT 1").fetchone()
        engines.append(eng)
        c.execute("UPDATE tailor_jobs SET state='done' WHERE batch_id=?", (bid,))
        c.execute("UPDATE batches SET state='complete' WHERE id=?", (bid,))
        t += timedelta(minutes=11)
    return engines


class EngineSwitchTest(unittest.TestCase):
    def test_default_engine_is_skill(self):
        _, c = fresh_db()
        self.assertEqual(run_batches(c, ENV, 2), ["skill", "skill"])

    def test_draft_engine(self):
        _, c = fresh_db()
        self.assertEqual(run_batches(c, {**ENV, "TAILOR_ENGINE": "draft"}, 2), ["draft", "draft"])

    def test_ab_alternates_by_batch(self):
        _, c = fresh_db()
        self.assertEqual(run_batches(c, {**ENV, "TAILOR_ENGINE": "ab"}, 4), ["skill", "draft", "skill", "draft"])
        jobs = {r["engine"] for r in c.execute("SELECT engine FROM tailor_jobs")}
        self.assertEqual(jobs, {"skill", "draft"})

    def test_batch_json_carries_engine(self):
        _, c = fresh_db()
        run_batches(c, {**ENV, "TAILOR_ENGINE": "draft"}, 1)
        add_kept(c, 999)
        tq.step(c, NOW + timedelta(minutes=30), CFG, {**ENV, "TAILOR_ENGINE": "draft"}, Post())
        bid = c.execute("SELECT id FROM batches WHERE state='fired'").fetchone()[0]
        self.assertEqual(api.batch_json(c, bid, "required_only")["engine"], "draft")

    def test_result_engine_stored_and_in_digest(self):
        c = with_tailored(seeded(), [(1, "done", 63, 17, 28), (2, "done", 50, 10, 20), (3, "done", 50, 10, 20),
                                     (4, "done", 50, 10, 20)])
        for i, eng in [(1, "skill"), (2, "draft"), (3, "draft_patch_failed"), (4, "draft_to_skill")]:
            c.execute("UPDATE tailor_jobs SET engine=? WHERE key LIKE ?", (eng, f"%:{5000 + i}"))
        c.commit()
        _, body = build_digest(c, DNOW - timedelta(days=1), DNOW, DCFG)
        sec = body.split("Tailored (shadow)")[1]
        for i, letter in [(1, "S"), (2, "D"), (3, "D!"), (4, "D→S")]:
            self.assertIn(f"· {letter} · Tail{i} —", sec)


if __name__ == "__main__":
    unittest.main()
