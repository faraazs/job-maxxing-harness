"""Only fresh postings are tailored or sent, and sends are paced so new postings always find a slot."""
import dataclasses
import json
import unittest
from datetime import datetime, timedelta, timezone

from tests.watcher.test_main_api import CFG, NOW
from tests.watcher.test_submitter import Alerts, FakeSubmit, FakeTsenta, Fixture, LIVE, Notes
from tests.watcher.test_tailor_queue import ENV, Post, add_kept, states
from watcher import db, submitter as sm, tailor_queue as tq

SHIPPED = CFG
# The shipped config has pacing off; these tests cover the pacer itself, so they turn it on. They
# also pin the board window at 3 days (shipped 7 since 2026-11-29), so a 5-day-old posting still tells the windows apart.
CFG = dataclasses.replace(CFG, send_budget=True, ready_pool=3, apply_max_age_days=3)

T = datetime(2026, 11, 26, 15, 0, tzinfo=timezone.utc)  # 09:00 Central, Thanksgiving
CYCLE_END = "2026-12-22T04:18:38.859Z"  # Tsenta's real reply shape (monthly.cycleEnd), 22:18 Central on Dec 21


class CycleTsenta(FakeTsenta):
    def __init__(self, total=290, cycle_end=CYCLE_END, **kw):
        super().__init__(total=total, **kw)
        self.cycle_end = cycle_end

    def call(self, tool, args=None):
        r = super().call(tool, args)
        if tool == "get-application-balance" and self.cycle_end:
            r["monthly"]["cycleEnd"] = self.cycle_end
        return r


def posted(c, key, published, first_seen=None, backlog=None):
    c.execute("UPDATE postings SET published = ? WHERE key = ?", (db.iso(published) if published else None, key))
    if first_seen is not None:
        c.execute("UPDATE postings SET first_seen = ? WHERE key = ?", (db.iso(first_seen), key))
    if backlog is not None:
        c.execute("UPDATE postings SET backlog = ? WHERE key = ?", (int(backlog), key))
    c.commit()


class AgeTest(unittest.TestCase):
    def test_the_shipped_age_is_seven_days(self):
        self.assertEqual(SHIPPED.apply_max_age_days, 7)

    def test_within_age_uses_the_posting_date(self):
        self.assertTrue(db.within_age(NOW - timedelta(hours=71), NOW, False, NOW, 3))
        self.assertFalse(db.within_age(NOW - timedelta(hours=73), NOW, False, NOW, 3))
        self.assertTrue(db.within_age(db.iso(NOW - timedelta(days=1)), None, True, NOW, 3))  # stored strings too

    def test_an_undated_posting_counts_from_first_seen_unless_it_is_backlog(self):
        self.assertTrue(db.within_age(None, NOW - timedelta(hours=2), False, NOW, 3))
        self.assertFalse(db.within_age(None, NOW - timedelta(days=4), False, NOW, 3))
        self.assertFalse(db.within_age(None, NOW - timedelta(hours=2), True, NOW, 3))  # open before the first poll: age unknown


class GateAgeTest(Fixture, unittest.TestCase):
    def gate(self, key, now=NOW, engines=sm.DEFAULT_ENGINES):
        return sm.gate(self.c, key, self.files, now, CFG, engines=engines)  # the 3-day board window (see CFG)

    def test_a_posting_older_than_three_days_is_too_old(self):
        k = self.job()
        posted(self.c, k, NOW - timedelta(days=4))
        self.assertEqual(self.gate(k), "too_old")
        posted(self.c, k, NOW - timedelta(days=2))
        self.assertIsNone(self.gate(k))

    def test_undated_backlog_is_too_old(self):
        k = self.job()
        posted(self.c, k, None, backlog=True)
        self.assertEqual(self.gate(k), "too_old")


def board_size(c, key, open_jobs):
    """Give the posting's board a listing size: 20 or fewer open jobs is a small company (watcher/size.py)."""
    ats, board = c.execute("SELECT ats, board FROM postings WHERE key = ?", (key,)).fetchone()
    c.execute("INSERT OR REPLACE INTO boards (ats, slug, open_jobs) VALUES (?, ?, ?)", (ats, board, open_jobs))
    c.commit()


class SmallCompanyAgeTest(Fixture, unittest.TestCase):
    """A small company's postings stay applyable for 7 days, everyone else's for 3."""
    def gate(self, key, now=NOW, engines=sm.DEFAULT_ENGINES):
        return sm.gate(self.c, key, self.files, now, CFG, engines=engines)  # the 3-day board window (see CFG)


    def test_the_shipped_small_company_age_is_seven_days(self):
        self.assertEqual(SHIPPED.small_max_age_days, 7)
        self.assertEqual(SHIPPED.apply_max_age_days, 7)

    def test_a_five_day_old_posting_goes_at_a_small_company_only(self):
        k = self.job()
        posted(self.c, k, NOW - timedelta(days=5))
        board_size(self.c, k, 200)
        self.assertEqual(self.gate(k), "too_old")
        board_size(self.c, k, 8)
        self.assertIsNone(self.gate(k))
        posted(self.c, k, NOW - timedelta(days=8))
        self.assertEqual(self.gate(k), "too_old")

    def test_the_tailor_queue_takes_a_five_day_old_small_company_posting(self):
        small, big = add_kept(self.c, 1), add_kept(self.c, 2, board="bigco")
        for k in (small, big):
            posted(self.c, k, NOW - timedelta(days=5))
        board_size(self.c, small, 8)
        board_size(self.c, big, 200)
        self.assertEqual([r["key"] for r in tq._eligible(self.c, NOW, CFG)], [small])

    def test_a_known_size_wins_over_the_listing_count(self):
        self.assertTrue(db._is_small("ashby", "blooming-health", 500))  # company-size.csv: small


NO_BUDGET = dataclasses.replace(CFG, send_budget=False)


class SendOrderTest(Fixture, unittest.TestCase):
    def step(self, now=NOW, cfg=NO_BUDGET, client=None):
        self.client = client or getattr(self, "client", None) or FakeTsenta()
        self.submit = getattr(self, "submit", None) or FakeSubmit()
        return sm.step(self.c, now, cfg, LIVE, self.client, Alerts(), self.files, submit=self.submit, note=Notes())

    def state(self, key):
        r = self.c.execute("SELECT state, reason FROM submissions WHERE key = ?", (key,)).fetchone()
        return tuple(r) if r else None

    def test_the_newest_posting_goes_first_even_at_a_lower_fit(self):
        old = self.job(i=1, company="a", fit=90)
        new = self.job(i=2, company="b", fit=50)
        posted(self.c, old, NOW - timedelta(hours=30))
        posted(self.c, new, NOW - timedelta(minutes=20))
        self.assertEqual(self.step(), new)

    def test_within_the_same_hour_the_better_fit_goes_first(self):
        weak = self.job(i=1, company="a", fit=50)
        strong = self.job(i=2, company="b", fit=90)
        posted(self.c, weak, NOW - timedelta(minutes=5))
        posted(self.c, strong, NOW - timedelta(minutes=50))
        self.assertEqual(self.step(), strong)

    def test_jobs_tailored_before_live_turned_on_still_go_while_their_posting_is_fresh(self):
        # Pausing sends resets the live window; a fresh job tailored during the pause must not be stranded.
        before = self.job(i=1, company="a", updated=NOW - timedelta(hours=5))
        stale = self.job(i=2, company="b", updated=NOW - timedelta(hours=5))
        posted(self.c, stale, NOW - timedelta(days=4))
        self.assertEqual(self.step(), before)
        self.step(now=NOW + timedelta(minutes=1))
        self.assertEqual(self.state(stale), ("skipped", "too_old"))

    def test_rows_below_the_first_sendable_one_are_settled_even_when_nothing_sends(self):
        sendable = self.job(i=1, company="a", fit=60)
        low = self.job(i=2, company="same", fit=WOULD_APPLY_MINUS_ONE)
        old = self.job(i=3, company="same", fit=60)
        posted(self.c, old, NOW - timedelta(days=4))
        early = NOW + timedelta(hours=21)  # 06:00 Central the next day, before the send window opens
        self.assertIsNone(self.step(now=early, cfg=CFG))
        self.assertIsNone(self.state(sendable))
        self.assertEqual((self.state(low), self.state(old)), (("skipped", "low_fit"), ("skipped", "too_old")))
        self.assertEqual(tq.company_load(self.c, early, CFG)["same"], 0)  # their company slots are free again



class CompanyLoadTest(Fixture, unittest.TestCase):
    """A company's slots are held only by jobs that can still be sent: a tailored job counts while its posting is open
    and inside the posting age, and a send that may have gone counts through the cooldown, as the gate counts it."""

    def load(self, now):
        return tq.company_load(self.c, now, CFG)["acme"]

    def test_a_fresh_tailored_job_holds_its_slot(self):
        self.job()
        self.assertEqual(self.load(NOW), 1)

    def test_a_tailored_job_past_the_posting_age_frees_its_slot(self):
        k = self.job()
        posted(self.c, k, NOW - timedelta(hours=1))
        self.assertEqual(self.load(NOW + timedelta(days=CFG.apply_max_age_days)), 0)

    def test_a_tailored_job_whose_posting_closed_frees_its_slot(self):
        k = self.job()
        self.c.execute("UPDATE postings SET closed_at = ? WHERE key = ?", (db.iso(NOW), k))
        self.c.commit()
        self.assertEqual(self.load(NOW), 0)

    def test_a_send_that_may_have_gone_holds_its_slot_through_the_cooldown(self):
        k = self.job()
        self.c.execute("INSERT INTO submissions (key, state, mode, decided_at) VALUES (?, 'unknown', 'live', ?)", (k, db.iso(NOW)))
        self.c.commit()
        self.assertEqual(self.load(NOW + timedelta(days=10)), 1)
        self.assertEqual(self.load(NOW + timedelta(days=CFG.cooldown_days + 1)), 0)


WOULD_APPLY_MINUS_ONE = sm.WOULD_APPLY - 1


class BudgetTest(Fixture, unittest.TestCase):
    """What's left of the month ÷ the days left in Tsenta's cycle (today included), spread from 07:00 to 19:00
    Central, counting only sends after the day's first balance read."""

    def setUp(self):
        super().setUp()
        self.client, self.submit, self.alerts = CycleTsenta(), FakeSubmit(), Alerts()

    def jobs(self, n, at=T):
        keys = []
        for i in range(1, n + 1):
            k = self.job(i=i, company=f"co{i}", updated=at)
            posted(self.c, k, at - timedelta(minutes=30 + i))
            keys.append(k)
        return keys

    def step(self, now):
        return sm.step(self.c, now, CFG, LIVE, self.client, self.alerts, self.files, submit=self.submit, note=Notes())

    def sends(self):
        return len(self.submit.calls)

    def test_todays_share_is_whats_left_over_the_days_left(self):
        self.jobs(1)
        self.step(T)
        b = sm.budget_status(self.c, T, CFG)
        self.assertEqual((b["days_left"], b["per_day"]), (26, 12))  # 290 left, Nov 26 to Dec 21: ceil(290 / 26)

    def test_the_share_is_spread_across_the_send_window(self):
        self.jobs(8)
        for _ in range(5):
            self.step(T)
        self.assertEqual(self.sends(), 2)  # 09:00 Central: 2 of 12 hours gone, ceil(12 * 2 / 12)
        self.step(T + timedelta(minutes=1))
        self.assertEqual(self.sends(), 3)  # each slot opens at the start of its stretch
        for _ in range(5):
            self.step(T + timedelta(hours=4))
        self.assertEqual(self.sends(), 5)  # 13:00 Central: half the window, 6 slots, 1 held for a posting under an hour old

    def old_jobs(self, n, at, age=timedelta(hours=5)):
        for i in range(1, n + 1):
            k = self.job(i=100 + i, company=f"old{i}", updated=at)
            posted(self.c, k, at - age - timedelta(minutes=i))

    def test_one_slot_is_held_for_a_posting_under_an_hour_old(self):
        self.old_jobs(4, T)
        for _ in range(4):
            self.step(T)
        self.assertEqual(self.sends(), 1)  # 09:00 Central: 2 slots open, 1 held for a new posting
        fresh = self.job(i=1, company="fresh", updated=T)
        posted(self.c, fresh, T - timedelta(minutes=20))
        self.assertEqual(self.step(T), fresh)
        self.step(T)
        self.assertEqual(self.sends(), 2)

    def test_the_held_slot_goes_to_older_jobs_when_the_window_closes(self):
        late = T + timedelta(hours=9, minutes=30)  # 18:30 Central
        self.old_jobs(13, late)
        for _ in range(13):
            self.step(late)
        self.assertEqual(self.sends(), 11)  # all 12 slots open, 1 held
        self.step(late + timedelta(minutes=30))  # 19:00 Central
        self.assertEqual(self.sends(), 12)

    def test_nothing_goes_before_the_window_opens_and_a_held_step_asks_tsenta_nothing(self):
        self.jobs(2)
        early = T.replace(hour=12, minute=30)  # 06:30 Central
        self.step(early)
        self.step(early + timedelta(minutes=1))
        self.assertEqual(self.sends(), 0)
        self.assertEqual(self.client.calls.count("get-application-balance"), 1)  # the day's first read only

    def test_sends_before_the_first_read_dont_count(self):
        # Deploy day: the Central day already holds sends made before the budget existed.
        for i in range(20):
            self.c.execute("INSERT INTO submissions (key, state, mode, decided_at, submitted_at) VALUES (?,?,?,?,?)",
                           (f"old{i}", "submitted", "live", db.iso(T - timedelta(hours=3)), db.iso(T - timedelta(hours=3))))
        self.c.commit()
        self.jobs(1)
        self.step(T)
        self.assertEqual(self.sends(), 1)

    def test_the_last_day_of_the_cycle_spends_everything(self):
        last = datetime(2026, 12, 21, 15, 0, tzinfo=timezone.utc)
        self.client = CycleTsenta(total=30)
        self.jobs(1, at=last)
        self.step(last)
        self.assertEqual(sm.budget_status(self.c, last, CFG)["per_day"], 30)

    def test_without_a_cycle_end_it_keeps_the_last_known_then_assumes_thirty_days(self):
        self.client = CycleTsenta(cycle_end=None)
        self.jobs(2)
        db.kv_set(self.c, sm.CYCLE_KEY, "2026-12-22T04:18:38.859000+00:00")
        self.step(T)
        self.assertEqual(sm.budget_status(self.c, T, CFG)["days_left"], 26)
        db.kv_set(self.c, sm.BUDGET_KEY, "")
        db.kv_set(self.c, sm.CYCLE_KEY, "2026-11-01T00:00:00+00:00")  # past: no longer the cycle
        self.step(T + timedelta(minutes=1))
        self.assertEqual(sm.budget_status(self.c, T, CFG)["days_left"], 30)

    def test_a_balance_read_stores_the_cycle_end(self):
        self.jobs(1)
        self.step(T)
        self.assertEqual(db.parse(db.kv_get(self.c, sm.CYCLE_KEY)), db.parse("2026-12-22T04:18:38.859+00:00"))

    def test_off_means_no_budget(self):
        self.jobs(5)
        for m in range(5):
            sm.step(self.c, T + timedelta(minutes=m), NO_BUDGET, LIVE, self.client, self.alerts, self.files,
                    submit=self.submit, note=Notes())
        self.assertEqual(self.sends(), 5)


class TailorAgeTest(unittest.TestCase):
    def setUp(self):
        from tests.watcher.test_main_api import fresh_db
        _, self.c = fresh_db()

    def test_postings_older_than_three_days_are_not_queued(self):
        old, new = add_kept(self.c, 1), add_kept(self.c, 2)
        posted(self.c, old, NOW - timedelta(days=4))
        posted(self.c, new, NOW - timedelta(days=2))
        tq.enqueue_kept(self.c, NOW, CFG)
        self.assertEqual(set(states(self.c)), {new})

    def test_undated_postings_count_from_first_seen_unless_backlog(self):
        seen = add_kept(self.c, 1)
        held = add_kept(self.c, 2, backlog=True, released=True)
        posted(self.c, seen, None, first_seen=NOW - timedelta(hours=3))
        posted(self.c, held, None)
        tq.enqueue_kept(self.c, NOW, CFG)
        self.assertEqual(set(states(self.c)), {seen})

    def test_queued_jobs_that_pass_the_age_are_aged_out_and_free_their_company(self):
        k = add_kept(self.c, 1, company="same")
        tq.enqueue_kept(self.c, NOW, CFG)
        later = NOW + timedelta(days=3)  # the posting was an hour old at NOW
        tq.step(self.c, later, CFG, {**ENV, "TAILOR_ENABLED": "1"}, Post(), lambda *a: None)
        self.assertEqual(states(self.c)[k], "aged")
        self.assertEqual(tq.company_load(self.c, later, CFG)["same"], 0)

    def test_queued_undated_backlog_is_aged_out_too(self):
        # An undated backlog posting has no age to go by, so it counts as too old; a NULL test must not keep it queued.
        k = add_kept(self.c, 1)
        tq.enqueue_kept(self.c, NOW, CFG)
        posted(self.c, k, None, backlog=True)
        self.assertEqual(tq.age_out(self.c, NOW, CFG), 1)
        self.assertEqual(states(self.c)[k], "aged")

    def test_the_newest_posting_is_tailored_first(self):
        cfg = dataclasses.replace(CFG, batch_max=1)
        old = add_kept(self.c, 1, rank=90.0)
        new = add_kept(self.c, 2, rank=10.0)
        posted(self.c, old, NOW - timedelta(hours=40))
        posted(self.c, new, NOW - timedelta(minutes=10))
        tq.enqueue_kept(self.c, NOW, cfg)
        tq.next_batch(self.c, NOW, cfg, ENV)
        self.assertEqual({k for k, s in states(self.c).items() if s == "in_batch"}, {new})


class TailorPaceTest(unittest.TestCase):
    """Tailoring keeps a small pool of jobs ready to send instead of tailoring everything kept, since only about a
    third of the fresh jobs worth applying to can be sent."""

    def setUp(self):
        from tests.watcher.test_main_api import fresh_db
        _, self.c = fresh_db()
        self.post = Post()

    def ready(self, i, fit=60, verdict="apply", published=NOW - timedelta(hours=2)):
        k = add_kept(self.c, i)
        posted(self.c, k, published)
        self.c.execute("INSERT INTO tailor_jobs (key, slug, state, engine, fit, verdict, queued_at, updated_at) "
                       "VALUES (?, ?, 'done', 'skill', ?, ?, ?, ?)", (k, k, fit, verdict, db.iso(NOW), db.iso(NOW)))
        self.c.commit()
        return k

    def step(self, now=NOW):
        tq.step(self.c, now, CFG, ENV, self.post, lambda *a: None)

    def test_pacing_ships_off(self):
        self.assertEqual(SHIPPED.ready_pool, 0)
        self.assertFalse(SHIPPED.send_budget)

    def test_no_batch_while_the_pool_is_full(self):
        ready = [self.ready(i) for i in range(1, 4)]
        self.ready(9, fit=WOULD_APPLY_MINUS_ONE)  # not worth sending: not in the pool
        posted(self.c, add_kept(self.c, 5), NOW - timedelta(hours=2))  # over an hour old: waits for the pool
        self.step()
        self.assertEqual(self.post.calls, [])
        self.assertEqual(tq.ready_pool(self.c, NOW, CFG), 3)
        self.c.execute("INSERT INTO submissions (key, state, mode, decided_at, submitted_at) VALUES (?, 'submitted', 'live', ?, ?)",
                       (ready[0], db.iso(NOW), db.iso(NOW)))
        self.c.commit()
        self.step(NOW + timedelta(minutes=1))
        self.assertEqual(len(self.post.calls), 1)

    def kept_at(self, i, published):
        k = add_kept(self.c, i)
        posted(self.c, k, published)
        return k

    def batch_size(self):
        r = self.c.execute("SELECT size FROM batches").fetchone()
        return r[0] if r else None

    def test_a_posting_under_an_hour_old_is_tailored_even_with_the_pool_full(self):
        for i in range(1, 4):
            self.ready(i)
        k = self.kept_at(5, NOW - timedelta(minutes=10))
        self.kept_at(6, NOW - timedelta(hours=2))
        self.step()
        self.assertEqual(len(self.post.calls), 1)
        self.assertEqual(self.batch_size(), 1)
        self.assertEqual(states(self.c)[k], "in_batch")

    def test_with_the_pool_full_one_new_posting_is_tailored_at_a_time(self):
        # In the window most new postings are under an hour old, so letting them all through would undo the pacing.
        for i in range(1, 4):
            self.ready(i)
        for i in range(5, 9):
            self.kept_at(i, NOW - timedelta(minutes=10 + i))
        self.step()
        self.assertEqual(self.batch_size(), 1)

    def test_a_new_posting_already_ready_holds_back_the_next(self):
        for i in range(1, 4):
            self.ready(i)
        self.ready(4, published=NOW - timedelta(minutes=15))  # tailored, waiting for the held slot
        self.kept_at(5, NOW - timedelta(minutes=10))
        self.step()
        self.assertEqual(self.post.calls, [])

    def test_outside_the_send_window_a_new_posting_waits_for_the_pool(self):
        night = NOW + timedelta(hours=13)  # 22:00 Central
        for i in range(1, 4):
            self.ready(i)
        self.kept_at(5, night - timedelta(minutes=10))
        self.step(night)
        self.assertEqual(self.post.calls, [])

    def test_a_batch_takes_only_what_the_pool_lacks(self):
        self.ready(1)
        for i in range(5, 10):
            self.kept_at(i, NOW - timedelta(hours=2))
        self.step()
        self.assertEqual(self.batch_size(), 2)

    def test_no_batch_once_todays_share_is_used(self):
        add_kept(self.c, 5)
        sm.start_budget(self.c, NOW, CFG, 30, db.parse("2026-11-22T00:00:00+00:00") + timedelta(days=30))  # 1 a day
        self.c.execute("INSERT INTO submissions (key, state, mode, decided_at, submitted_at) VALUES ('x', 'submitted', 'live', ?, ?)",
                       (db.iso(NOW), db.iso(NOW)))
        self.c.commit()
        self.step()
        self.assertEqual(self.post.calls, [])


class StatusTest(Fixture, unittest.TestCase):
    def test_status_shows_the_budget_and_the_pool(self):
        from watcher import api
        sm.start_budget(self.c, NOW, CFG, 290, db.parse("2026-12-22T04:18:38+00:00"))
        s = api.status(self.c, NOW, env={})
        self.assertIsNone(s["send_budget"])  # pacing is off in the test settings
        self.assertIn("ready_pool", s)


if __name__ == "__main__":
    unittest.main()
