import dataclasses
import json
import logging
import unittest
from dataclasses import replace
from datetime import timedelta

from tests.watcher.test_main_api import CFG, NOW, fresh_db, kept_posting
from watcher import db, tailor_queue as tq
from watcher.models import Decision

TOKEN = "routine-secret-token-value"
ENV = {"TAILOR_ENABLED": "1", "ROUTINE_FIRE_URL": "https://api.example/fire", "ROUTINE_TOKEN": TOKEN}


class Post:
    def __init__(self, codes=None):
        self.calls, self.codes = [], list(codes or [])

    def __call__(self, url, data, headers):
        self.calls.append((url, json.loads(data), headers))
        return self.codes.pop(0) if self.codes else 200


class Alerts(list):
    def __call__(self, title, body):
        self.append((title, body))


def add_kept(c, i, rank=1.0, board="acme", alert=False, keep=True, at=NOW, company=None, backlog=False, released=False):
    """A kept job with stored text. Each gets its own company unless one is given (two jobs per company are queued)."""
    p = kept_posting(str(i))
    p.board, p.company = board, company or f"co{i}"
    db.upsert_posting(c, p, at - timedelta(minutes=5), False)
    db.save_decision(c, p, Decision(keep, "", "A", "remote", 0, rank, alert), at - timedelta(minutes=5))
    db.store_text(c, p.key, p.text, [], at - timedelta(minutes=5))
    if backlog:
        c.execute("UPDATE postings SET backlog = 1 WHERE key = ?", (p.key,))
    if released:
        c.execute("INSERT INTO released (key, at, kept, reason) VALUES (?, ?, 1, '')", (p.key, db.iso(at)))
    c.commit()
    return p.key


def sent(c, key, company, at, status="sent"):
    c.execute("INSERT INTO applications (key, company_key, submitted_at, status) VALUES (?, ?, ?, ?)",
              (key, db.norm(company), db.iso(at), status))
    c.commit()


def states(c):
    return {r["key"]: r["state"] for r in c.execute("SELECT key, state FROM tailor_jobs")}


class TailorQueueTest(unittest.TestCase):
    def setUp(self):
        _, self.c = fresh_db()

    def step(self, now, post=None, alert=None, env=ENV, cfg=CFG):
        tq.step(self.c, now, cfg, env, post if post is not None else Post(), alert if alert is not None else Alerts())

    def test_disabled_does_nothing(self):
        add_kept(self.c, 1)
        post = Post()
        self.step(NOW, post, env={**ENV, "TAILOR_ENABLED": "0"})
        self.step(NOW, post, env={k: v for k, v in ENV.items() if k != "TAILOR_ENABLED"})
        self.assertEqual((states(self.c), post.calls), ({}, []))

    def test_wellfound_forms_wait_until_our_answers_are_on(self):
        k = add_kept(self.c, 1)
        self.c.execute("UPDATE postings SET url = 'https://wellfound.com/jobs/1-solutions-engineer' WHERE key = ?", (k,))
        self.step(NOW, cfg=dataclasses.replace(CFG, intro_messages=False))
        self.assertEqual(states(self.c), {})
        self.step(NOW, cfg=dataclasses.replace(CFG, intro_messages=True))
        self.assertIn(k, states(self.c))

    def feed_job(self, i, company, title=None, days_old=0, board="feed"):
        """A kept feed posting (ats tsenta) under the company's written name."""
        old = add_kept(self.c, i, company=company)
        key = f"tsenta:{board}:{i}"
        for table in ("postings", "decisions", "posting_text"):
            self.c.execute(f"UPDATE {table} SET key = ? WHERE key = ?", (key, old))
        self.c.execute("UPDATE postings SET ats = 'tsenta', board = ?, published = ? WHERE key = ?",
                       (board, db.iso(NOW - timedelta(days=days_old)), key))
        self.c.commit()
        return key

    def test_a_role_sent_from_the_companys_own_board_is_not_sent_again_from_a_feed(self):
        mine = add_kept(self.c, 1, company="quillmate-ai")
        sent(self.c, mine, "quillmate-ai", NOW - timedelta(days=5))
        again = self.feed_job(2, "Quillmate")
        other = self.feed_job(3, "Someone Else")
        eligible = [r["key"] for r in tq._eligible(self.c, NOW, CFG)]
        self.assertNotIn(again, eligible)
        self.assertIn(other, eligible)

    def test_a_companys_slots_count_every_spelling_of_its_name(self):
        for i, name in ((1, "quillmate-ai"), (2, "Quillmate")):
            sent(self.c, f"x{i}", name, NOW - timedelta(days=5))
        self.assertTrue(db.in_cooldown(self.c, "Quillmate AI", NOW, CFG.cooldown_days, 2))
        self.assertNotIn(self.feed_job(3, "Quillmate, Inc."), [r["key"] for r in tq._eligible(self.c, NOW, CFG)])

    def test_wellfound_has_its_own_age_window(self):
        on = replace(CFG, intro_messages=True, wellfound_max_age_days=30)
        w, w_old = self.feed_job(1, "One", days_old=20, board="wellfound"), self.feed_job(2, "Two", days_old=31, board="wellfound")
        f = self.feed_job(3, "Three", days_old=20)
        self.assertEqual([r["key"] for r in tq._eligible(self.c, NOW, on)], [w])
        self.assertEqual(tq._eligible(self.c, NOW, replace(on, wellfound_max_age_days=7)), [])

    def test_one_in_flight(self):
        add_kept(self.c, 1)
        post = Post()
        self.step(NOW, post)
        add_kept(self.c, 2, at=NOW + timedelta(minutes=20))
        self.step(NOW + timedelta(minutes=20), post)  # first batch still in flight (not expired, not complete)
        self.assertEqual(len(post.calls), 1)
        self.assertEqual(states(self.c)["ashby:acme:2"], "queued")

    def test_no_batch_fires_while_tsenta_is_out_of_applications(self):
        from watcher import tsenta_auth
        k = add_kept(self.c, 1)
        post = Post()
        tsenta_auth.set_pause(self.c, "quota")
        self.step(NOW, post)
        self.assertEqual((post.calls, states(self.c)[k]), ([], "queued"))
        tsenta_auth.set_pause(self.c, "signin")  # a sign-in pause is fixed in a day, so tailoring carries on
        self.step(NOW + timedelta(minutes=1), post)
        self.assertEqual(len(post.calls), 1)

    def test_min_gap_between_fires(self):
        k1 = add_kept(self.c, 1)
        post = Post()
        self.step(NOW, post)
        self.c.execute("UPDATE tailor_jobs SET state='done' WHERE key=?", (k1,))
        self.c.execute("UPDATE batches SET state='complete'")
        add_kept(self.c, 2)
        self.step(NOW + timedelta(seconds=CFG.batch_min_gap_s - 60), post)
        self.assertEqual(len(post.calls), 1)
        self.step(NOW + timedelta(seconds=CFG.batch_min_gap_s), post)
        self.assertEqual(len(post.calls), 2)

    def test_batch_max_and_rank_order(self):
        for i in range(8):
            add_kept(self.c, i, rank=float(i))
        self.step(NOW, cfg=replace(CFG, ready_pool=0))  # pacing off: a full batch (test_age_budget covers the pool)
        rows = self.c.execute("SELECT t.key FROM tailor_jobs t JOIN decisions d ON d.key=t.key "
                              "WHERE t.state='in_batch' ORDER BY d.rank DESC").fetchall()
        self.assertEqual([r["key"] for r in rows], [f"ashby:acme:{i}" for i in (7, 6, 5, 4, 3, 2)])
        self.assertEqual(self.c.execute("SELECT size FROM batches").fetchone()[0], 6)

    def test_daily_cap_leaves_the_rest_waiting(self):
        for i in range(4):
            add_kept(self.c, i, rank=float(i))
        self.step(NOW, env={**ENV, "TAILOR_DAILY_CAP": "3"})
        st = states(self.c)
        self.assertNotIn("ashby:acme:0", st)  # lowest rank misses the cap and has no row yet
        self.assertEqual(len(st), 3)
        self.assertEqual(tq.waiting(self.c, NOW, CFG), 1)

    def test_queue_status_shows_the_cap_what_it_used_and_what_waits(self):
        for i in range(4):
            add_kept(self.c, i, rank=float(i))
        env = {"TAILOR_DAILY_CAP": "3"}
        tq.enqueue_kept(self.c, NOW, CFG, env)
        self.assertEqual(tq.queue_status(self.c, NOW, CFG, env),
                         {"cap": 3, "queued_today": 3, "room": 0, "waiting": 1,
                          "backlog_cap": CFG.backlog_daily_cap, "backlog_queued_today": 0})

    def test_capped_job_is_queued_the_next_day(self):
        for i in range(5):
            add_kept(self.c, i, rank=float(i))
        tq.enqueue_kept(self.c, NOW, CFG, {"TAILOR_DAILY_CAP": "1"})
        self.assertEqual(tq.enqueue_kept(self.c, NOW + timedelta(days=1), CFG, {"TAILOR_DAILY_CAP": "18"}), 4)
        self.assertEqual(set(states(self.c).values()), {"queued"})
        self.assertEqual(tq.waiting(self.c, NOW + timedelta(days=1), CFG), 0)

    def test_old_skipped_cap_rows_are_reconsidered(self):
        k = add_kept(self.c, 1)
        self.c.execute("INSERT INTO tailor_jobs (key, slug, state, engine, attempts, queued_at, updated_at) "
                       "VALUES (?, 's', 'skipped_cap', 'skill', 0, ?, ?)", (k, db.iso(NOW), db.iso(NOW)))
        db.init_schema(self.c)  # the startup cleanup, once, not a write every step
        self.assertEqual(tq.enqueue_kept(self.c, NOW + timedelta(days=1), CFG, {}), 1)
        self.assertEqual(states(self.c)[k], "queued")

    def test_stuck_created_batch_expires_and_requeues_once(self):
        k = add_kept(self.c, 1)
        post = Post()
        tq.enqueue_kept(self.c, NOW, CFG, ENV)
        tq.next_batch(self.c, NOW, CFG, ENV)  # the process dies before the fire: the batch stays 'created'
        self.step(NOW + timedelta(minutes=10), post)
        self.assertEqual(len(post.calls), 0)  # still inside the expiry window
        self.step(NOW + timedelta(minutes=46), post)  # expired -> requeued -> fired in a new batch
        self.assertEqual((len(post.calls), states(self.c)[k]), (1, "in_batch"))
        self.step(NOW + timedelta(minutes=92), post)  # that batch expires too -> failed, no further fire
        self.assertEqual((len(post.calls), states(self.c)[k]), (1, "failed"))

    def test_reach_never_queued(self):
        add_kept(self.c, 1, board="kestrel", alert=True, keep=False)
        p_key = add_kept(self.c, 2, board="kestrel")  # kept, but on a reach board: still never queued
        self.c.execute("UPDATE postings SET ats='greenhouse' WHERE key=?", (p_key,))
        self.step(NOW)
        self.assertEqual(states(self.c), {})

    def test_expire_keeps_posted_results(self):
        k1, k2 = add_kept(self.c, 1), add_kept(self.c, 2)
        self.step(NOW)
        self.c.execute("UPDATE tailor_jobs SET state='done' WHERE key=?", (k1,))
        self.step(NOW + timedelta(minutes=46))
        st = states(self.c)
        self.assertEqual(st[k1], "done")

    def test_expire_requeues_once_then_fails(self):
        k = add_kept(self.c, 1)
        post = Post()
        self.step(NOW, post)
        t = NOW + timedelta(minutes=46)
        self.step(t, post)  # expired -> requeued -> fired again in a new batch
        self.assertEqual(len(post.calls), 2)
        self.assertEqual(states(self.c)[k], "in_batch")
        self.step(t + timedelta(minutes=46), post)  # second expiry -> failed, no third fire
        self.assertEqual(states(self.c)[k], "failed")
        self.assertEqual(len(post.calls), 2)

    def test_fire_failure_requeues_and_backs_off(self):
        k = add_kept(self.c, 1)
        post = Post(codes=[500, 500, 500, 500, 500, 500, 500, 200])
        self.step(NOW, post)
        self.assertEqual((len(post.calls), states(self.c)[k]), (1, "queued"))
        self.step(NOW + timedelta(minutes=29), post)
        self.assertEqual(len(post.calls), 1)
        self.step(NOW + timedelta(minutes=30), post)  # second failure
        self.assertEqual(len(post.calls), 2)
        self.step(NOW + timedelta(minutes=30 + 59), post)
        self.assertEqual(len(post.calls), 2)
        self.step(NOW + timedelta(minutes=30 + 60), post)
        self.assertEqual(len(post.calls), 3)
        t = NOW + timedelta(minutes=90)
        for _ in range(5):  # waits keep doubling, but never past 4 hours
            t += timedelta(hours=4)
            self.step(t, post)
        self.assertEqual(len(post.calls), 8)
        self.assertEqual(states(self.c)[k], "in_batch")

    def test_two_failures_alert_once(self):
        add_kept(self.c, 1)
        post, alerts = Post(codes=[500, 503, 500]), Alerts()
        self.step(NOW, post, alerts)
        self.assertEqual(alerts, [])
        self.step(NOW + timedelta(minutes=30), post, alerts)
        self.step(NOW + timedelta(minutes=90), post, alerts)
        self.assertEqual(len(alerts), 1)
        self.assertIn("503", alerts[0][1])
        self.assertNotIn(TOKEN, alerts[0][0] + alerts[0][1])

    def test_fire_body_is_batch_id_only(self):
        add_kept(self.c, 1)
        post = Post()
        self.step(NOW, post)
        url, body, headers = post.calls[0]
        bid = self.c.execute("SELECT id FROM batches").fetchone()[0]
        self.assertEqual((url, body), ("https://api.example/fire", {"text": bid}))
        self.assertEqual(headers["Authorization"], f"Bearer {TOKEN}")
        self.assertEqual(headers["anthropic-beta"], "experimental-cc-routine-2026-04-01")

    def test_pull_mode_sends_nothing_and_hands_the_batch_to_a_worker(self):
        add_kept(self.c, 1)
        post = Post()
        self.step(NOW, post, env={"TAILOR_ENABLED": "1", "TAILOR_MODE": "pull"})
        self.assertEqual(post.calls, [])
        bid = self.c.execute("SELECT id FROM batches WHERE state = 'fired'").fetchone()[0]
        self.assertEqual(tq.next_for_worker(self.c), bid)

    def test_fire_never_logs_token(self):
        add_kept(self.c, 1)
        with self.assertLogs("watcher.tailor_queue", level=logging.DEBUG) as logs:
            self.step(NOW, Post(codes=[500]))
            self.step(NOW + timedelta(minutes=30))
        text = "\n".join(logs.output)
        self.assertNotIn(TOKEN, text)
        self.assertNotIn("api.example", text)
        self.assertIn("500", text)

    def test_a_company_with_two_sends_in_the_window_is_not_queued(self):
        k = add_kept(self.c, 1, company="acme")
        sent(self.c, "x1", "acme", NOW - timedelta(days=3))
        self.step(NOW)
        self.assertIn(k, states(self.c))  # one send leaves the second slot
        k2 = add_kept(self.c, 2, company="beta")
        sent(self.c, "y1", "beta", NOW - timedelta(days=3))
        sent(self.c, "y2", "beta", NOW - timedelta(days=2))
        self.step(NOW + timedelta(minutes=30))
        self.assertNotIn(k2, states(self.c))


class BacklogAndCompanyTest(unittest.TestCase):
    def setUp(self):
        _, self.c = fresh_db()

    def queued(self):
        return set(states(self.c))

    def test_backlog_waits_for_release_then_queues_up_to_the_daily_backlog_cap(self):
        cfg = replace(CFG, backlog_daily_cap=2)
        held = add_kept(self.c, 1, backlog=True)
        rel = {add_kept(self.c, i, backlog=True, released=True) for i in range(2, 6)}
        fresh = {add_kept(self.c, i) for i in range(6, 9)}
        tq.enqueue_kept(self.c, NOW, cfg)
        self.assertNotIn(held, self.queued())
        self.assertEqual((len(self.queued() & rel), fresh <= self.queued()), (2, True))
        tq.enqueue_kept(self.c, NOW + timedelta(hours=1), cfg)  # same day: no more backlog
        self.assertEqual(len(self.queued() & rel), 2)
        tq.enqueue_kept(self.c, NOW + timedelta(days=1), cfg)
        self.assertEqual(len(self.queued() & rel), 4)

    def test_backlog_cap_comes_from_the_variable_when_set(self):
        for i in range(1, 4):
            add_kept(self.c, i, backlog=True, released=True)
        self.assertEqual(tq.enqueue_kept(self.c, NOW, CFG, {"BACKLOG_DAILY_CAP": "1"}), 1)

    def test_fresh_jobs_outrank_backlog_for_the_same_day(self):
        cfg = replace(CFG, backlog_daily_cap=1)
        old = add_kept(self.c, 1, rank=0.5, backlog=True, released=True)
        new = add_kept(self.c, 2, rank=80.0)
        tq.enqueue_kept(self.c, NOW, cfg)
        self.assertEqual(self.queued(), {old, new})

    def test_a_fresh_job_goes_into_the_next_batch_ahead_of_higher_ranked_backlog(self):
        cfg = replace(CFG, batch_max=1)
        add_kept(self.c, 1, rank=90.0, backlog=True, released=True)
        fresh = add_kept(self.c, 2, rank=10.0)
        tq.enqueue_kept(self.c, NOW, cfg)
        bid = tq.next_batch(self.c, NOW, cfg, ENV)
        self.assertEqual({k for k, s in states(self.c).items() if s == "in_batch"}, {fresh})
        self.assertTrue(bid)

    def test_the_shipped_rule_is_two_jobs_per_company(self):
        self.assertEqual(CFG.company_max, 2)

    def test_a_fresh_job_takes_a_company_slot_ahead_of_backlog_siblings(self):
        top = add_kept(self.c, 1, rank=90.0, company="same", backlog=True, released=True)
        add_kept(self.c, 2, rank=80.0, company="same", backlog=True, released=True)
        fresh = add_kept(self.c, 3, rank=10.0, company="same")
        tq.enqueue_kept(self.c, NOW, CFG)
        self.assertEqual(self.queued(), {fresh, top})

    def test_two_jobs_per_company_until_one_is_settled(self):
        a1 = add_kept(self.c, 1, rank=3.0, company="same")
        a2 = add_kept(self.c, 2, rank=2.0, company="same")
        a3 = add_kept(self.c, 3, rank=1.0, company="same")
        other = add_kept(self.c, 4, company="other")
        tq.enqueue_kept(self.c, NOW, CFG)
        self.assertEqual(self.queued(), {a1, a2, other})
        self.c.execute("UPDATE tailor_jobs SET state = 'done', updated_at = ? WHERE key = ?", (db.iso(NOW), a1))
        tq.enqueue_kept(self.c, NOW + timedelta(hours=1), CFG)  # tailored, not sent yet: still in flight
        self.assertNotIn(a3, self.queued())
        self.c.execute("INSERT INTO submissions (key, state, reason, decided_at) VALUES (?, 'skipped', 'fit_verdict', ?)",
                       (a1, db.iso(NOW + timedelta(hours=1))))
        tq.enqueue_kept(self.c, NOW + timedelta(hours=2), CFG)  # turned down by the gate: the next role gets its turn
        self.assertIn(a3, self.queued())

    def test_sends_and_jobs_in_flight_share_the_two_slots(self):
        sent(self.c, "x1", "same", NOW - timedelta(days=10))
        a1 = add_kept(self.c, 1, rank=2.0, company="same")
        a2 = add_kept(self.c, 2, rank=1.0, company="same")
        tq.enqueue_kept(self.c, NOW, CFG)
        self.assertEqual(self.queued(), {a1})  # one sent plus one in flight fills the company
        sent(self.c, "x2", "late", NOW - timedelta(days=CFG.cooldown_days + 1))  # a send outside the window doesn't count
        sent(self.c, "x3", "late", NOW - timedelta(days=1), status="failed")  # nor does a send Tsenta failed
        b1 = add_kept(self.c, 3, rank=2.0, company="late")
        b2 = add_kept(self.c, 4, rank=1.0, company="late")
        tq.enqueue_kept(self.c, NOW + timedelta(minutes=5), CFG)
        self.assertTrue({b1, b2} <= self.queued())

    def test_a_job_that_is_sent_and_still_settling_fills_one_slot_not_two(self):
        a1 = add_kept(self.c, 1, rank=2.0, company="same")
        a2 = add_kept(self.c, 2, rank=1.0, company="same")
        tq.enqueue_kept(self.c, NOW, CFG)
        self.c.execute("UPDATE tailor_jobs SET state = 'done', updated_at = ? WHERE key IN (?, ?)", (db.iso(NOW), a1, a2))
        self.c.execute("INSERT INTO submissions (key, state, mode, decided_at) VALUES (?, 'unknown', 'live', ?)",
                       (a1, db.iso(NOW)))
        sent(self.c, a1, "same", NOW)  # the send was recorded, the reply is still unknown
        self.c.execute("INSERT INTO submissions (key, state, reason, decided_at) VALUES (?, 'skipped', 'fit_verdict', ?)",
                       (a2, db.iso(NOW)))
        a3 = add_kept(self.c, 3, rank=0.5, company="same")
        tq.enqueue_kept(self.c, NOW + timedelta(hours=1), CFG)
        self.assertIn(a3, self.queued())

    def test_company_max_one_keeps_the_old_rule(self):
        cfg = replace(CFG, company_max=1)
        a1 = add_kept(self.c, 1, rank=2.0, company="same")
        add_kept(self.c, 2, rank=1.0, company="same")
        k = add_kept(self.c, 3, company="cool")
        sent(self.c, "x1", "cool", NOW - timedelta(days=3))
        tq.enqueue_kept(self.c, NOW, cfg)
        self.assertEqual(self.queued(), {a1})
        self.assertNotIn(k, self.queued())

    def test_a_failed_tailor_frees_the_company(self):
        a1 = add_kept(self.c, 1, rank=3.0, company="same")
        a2 = add_kept(self.c, 2, rank=2.0, company="same")
        a3 = add_kept(self.c, 3, rank=1.0, company="same")
        tq.enqueue_kept(self.c, NOW, CFG)
        self.c.execute("UPDATE tailor_jobs SET state = 'failed' WHERE key = ?", (a1,))
        tq.enqueue_kept(self.c, NOW + timedelta(hours=1), CFG)
        self.assertEqual(self.queued(), {a1, a2, a3})


if __name__ == "__main__":
    unittest.main()
