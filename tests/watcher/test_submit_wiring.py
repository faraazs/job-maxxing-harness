import unittest
from datetime import timedelta

from tests.watcher.test_main_api import CFG, NOW, fresh_db
from watcher import submitter as sm

LIVE = {"SUBMIT_ENABLED": "1"}


class RefreshOnly:
    """A client that may only refresh: any tool call fails the test."""

    def __init__(self):
        self.refreshes = 0

    def _refresh(self):
        self.refreshes += 1
        return "x"

    def call(self, tool, args=None):
        raise AssertionError(f"no tool call expected, got {tool}")


class Calls(list):
    def step(self, conn, now, cfg, env, client, alert, files_dir, **kw):
        self.append(("step", now))

    def follow(self, conn, now, env, client, alert, daily=False):
        self.append(("daily" if daily else "follow", now))

    def seed(self, conn, now, cfg, client):
        self.append(("seed", now))


def no_seed(conn, now, cfg, client):
    return 0


class SubmitTickTest(unittest.TestCase):
    def setUp(self):
        _, self.c = fresh_db()

    def test_tick_hands_the_quiet_note_to_the_step(self):
        got = {}

        def step(conn, now, cfg, env, client, alert, files_dir, note=None):
            got["note"] = note

        def note(title, body, url=None):
            pass

        sm.submit_tick(self.c, NOW, CFG, LIVE, lambda: RefreshOnly(), lambda t, b: None, "/x", step=step,
                       follow=lambda *a, **k: 0, seed=no_seed, note=note)
        self.assertIs(got["note"], note)

    def tick(self, now, env, factory, calls=None):
        calls = calls if calls is not None else Calls()
        sm.submit_tick(self.c, now, CFG, env, factory, lambda t, b: None, "/nonexistent",
                       step=calls.step, follow=calls.follow, seed=no_seed)
        return calls

    def test_the_cooldown_seed_runs_before_the_step_only_when_on(self):
        calls = Calls()
        for env in ({}, LIVE):
            sm.submit_tick(self.c, NOW, CFG, env, lambda: RefreshOnly(), lambda t, b: None, "/x",
                           step=calls.step, follow=calls.follow, seed=calls.seed)
        self.assertEqual(calls[:2], [("seed", NOW), ("step", NOW)])

    def test_a_failed_seed_holds_the_step_but_not_the_follow_up(self):
        calls = Calls()

        def bad_seed(*a):
            raise RuntimeError("tsenta down")
        with self.assertLogs("watcher.submitter", "ERROR"):
            sm.submit_tick(self.c, NOW, CFG, LIVE, lambda: RefreshOnly(), lambda t, b: None, "/x",
                           step=calls.step, follow=calls.follow, seed=bad_seed)
        self.assertNotIn(("step", NOW), calls)
        self.assertIn(("follow", NOW), calls)

    def test_no_token_file_builds_no_client(self):
        calls = self.tick(NOW, LIVE, lambda: None)
        self.assertEqual(calls, [])

    def test_refresh_hourly_even_when_off(self):
        client = RefreshOnly()
        calls = Calls()
        for m in (0, 30, 61):
            self.tick(NOW + timedelta(minutes=m), {}, lambda: client, calls)
        self.assertEqual(client.refreshes, 2)
        self.assertEqual(calls, [])

    def test_on_runs_step_and_follow_each_tick_and_daily_once(self):
        client = RefreshOnly()
        calls = Calls()
        for m in (0, 1):
            self.tick(NOW + timedelta(minutes=m), LIVE, lambda: client, calls)
        kinds = [k for k, _ in calls]
        self.assertEqual(kinds.count("step"), 2)
        self.assertEqual(kinds.count("follow"), 2)
        self.assertEqual(kinds.count("daily"), 1)
        self.tick(NOW + timedelta(days=1), LIVE, lambda: client, calls)
        self.assertEqual([k for k, _ in calls].count("daily"), 2)

    def test_a_raising_step_never_escapes(self):
        def boom(*a, **k):
            raise RuntimeError("tsenta down")
        with self.assertLogs("watcher.submitter", level="ERROR"):
            sm.submit_tick(self.c, NOW, CFG, LIVE, lambda: RefreshOnly(), lambda t, b: None, "/x", step=boom, follow=boom, seed=no_seed)

    def test_off_clears_the_since_windows_even_without_a_token_file(self):
        from watcher import db
        for m in ("live", "dry_run"):
            db.kv_set(self.c, f"submit_{m}_since", "2026-11-20T15:00:00+00:00")
        self.tick(NOW, {}, lambda: None)
        self.assertEqual([db.kv_get(self.c, f"submit_{m}_since") for m in ("live", "dry_run")], ["", ""])

    def test_follow_up_runs_even_when_the_step_raises(self):
        calls = Calls()

        def boom(*a, **k):
            raise RuntimeError("list lookup down")
        with self.assertLogs("watcher.submitter", level="ERROR"):
            sm.submit_tick(self.c, NOW, CFG, LIVE, lambda: RefreshOnly(), lambda t, b: None, "/x", step=boom, seed=no_seed,
                           follow=calls.follow)
        self.assertEqual([k for k, _ in calls], ["follow", "daily"])

    def test_a_raising_factory_never_escapes(self):
        def bad():
            raise ValueError("token file unreadable")
        with self.assertLogs("watcher.submitter", level="ERROR"):
            sm.submit_tick(self.c, NOW, CFG, LIVE, bad, lambda t, b: None, "/x")


if __name__ == "__main__":
    unittest.main()
