import dataclasses
import functools
import json
import tempfile
from types import SimpleNamespace
import unittest
from datetime import timedelta
from pathlib import Path

from tests.watcher.test_main_api import CFG, NOW, fresh_db, kept_posting
from tests.watcher.test_tailor_queue import add_kept
from watcher import db, submitter as sm, tsenta_auth as ta
from watcher.submit import SubmitResult, submit_application
from watcher.tsenta import TsentaError
from watcher.fit import WOULD_APPLY
from watcher.keys import key_slug

PROFILE = {"personalInformation": {"city": "Denver"}, "workExperience": [], "workPreferences": {"canRelocate": True}}


class Fixture:
    """A service DB with tailored jobs and their stored files, the way Plan 3 leaves them."""

    def setUp(self):
        _, self.c = fresh_db()
        self.tmp = tempfile.TemporaryDirectory()
        self.files = Path(self.tmp.name) / "applications"

    def tearDown(self):
        self.tmp.cleanup()

    def job(self, i=1, fit=60, state="done", engine="skill", company="acme", updated=NOW, check="RESULT: PASS (0 fail, 0 warn)",
            pdf=True, profile=PROFILE, questions=None, cover=False, verdict="apply"):
        key = add_kept(self.c, i)
        self.c.execute("UPDATE postings SET company=?, company_key=? WHERE key=?", (company, company.lower(), key))
        if questions is not None:
            self.c.execute("UPDATE posting_text SET questions=? WHERE key=?", (json.dumps(questions), key))
        slug = key_slug(key)
        self.c.execute("INSERT INTO tailor_jobs (key, slug, state, engine, fit, verdict, queued_at, updated_at) "
                       "VALUES (?,?,?,?,?,?,?,?)", (key, slug, state, engine, fit, verdict, db.iso(updated), db.iso(updated)))
        self.c.commit()
        d = self.files / slug
        d.mkdir(parents=True, exist_ok=True)
        if pdf:
            (d / "resume.pdf").write_bytes(b"%PDF-1.4 x")
        if profile is not None:
            (d / "profile.json").write_text(json.dumps(profile))
        if check is not None:
            (d / "check.txt").write_text(check + "\n")
        if cover:
            (d / "cover-letter.txt").write_text("Dear team, ...")
        return key

    def gate(self, key, now=NOW, engines=sm.DEFAULT_ENGINES):
        return sm.gate(self.c, key, self.files, now, CFG, engines=engines)


class GateTest(Fixture, unittest.TestCase):
    def test_gate_passes_a_good_job(self):
        self.assertIsNone(self.gate(self.job()))

    def test_low_fit(self):
        self.assertEqual(self.gate(self.job(fit=WOULD_APPLY - 1)), "low_fit")

    def test_no_pass(self):
        self.assertEqual(self.gate(self.job(check="RESULT: FAIL (1 fail, 0 warn)")), "no_pass")
        self.assertEqual(self.gate(self.job(i=2, check=None)), "no_pass")

    def test_missing_files(self):
        self.assertEqual(self.gate(self.job(pdf=False)), "missing_files")
        self.assertEqual(self.gate(self.job(i=2, profile=None)), "missing_files")

    def test_profile_fields(self):
        self.assertEqual(self.gate(self.job(profile={"personalInformation": {}, "workExperience": []})), "profile_fields")

    def test_letter_missing(self):
        self.assertEqual(self.gate(self.job(questions=["First Name *", "Cover Letter *"])), "letter_missing")
        self.assertIsNone(self.gate(self.job(i=2, company="beta", questions=["Cover Letter *"], cover=True)))

    def test_an_optional_letter_field_needs_our_letter(self):
        # The shipped policy is any_or_unknown: an optional field gets our letter, or Tsenta fills it with its own.
        self.assertEqual(CFG.cover_letter, "any_or_unknown")
        self.assertEqual(self.gate(self.job(questions=["First Name *", "Cover Letter"])), "letter_missing")
        self.assertIsNone(self.gate(self.job(i=2, company="beta", questions=["Cover Letter"], cover=True)))
        self.assertIsNone(self.gate(self.job(i=3, company="gamma", questions=["First Name *"])))
        # A form nobody read never holds a job here: the batch's own check asks for that letter.
        self.assertIsNone(self.gate(self.job(i=4, company="delta", questions=[])))

    def test_closed(self):
        k = self.job()
        self.c.execute("UPDATE postings SET closed_at=? WHERE key=?", (db.iso(NOW), k))
        self.assertEqual(self.gate(k), "closed")

    def test_cooldown(self):
        k = self.job()
        for i in ("99", "98"):
            other = kept_posting(i)
            db.upsert_posting(self.c, other, NOW - timedelta(days=3), False)
            db.record_application(self.c, other, NOW - timedelta(days=3), "submitted", None)
            if i == "99":
                self.assertIsNone(self.gate(k))  # one send leaves the second slot
        self.assertEqual(self.gate(k), "cooldown")

    def test_company_max_one_keeps_the_old_rule(self):
        other = kept_posting("99")
        db.upsert_posting(self.c, other, NOW - timedelta(days=3), False)
        db.record_application(self.c, other, NOW - timedelta(days=3), "submitted", None)
        self.assertEqual(sm.gate(self.c, self.job(), self.files, NOW, dataclasses.replace(CFG, company_max=1)), "cooldown")

    def in_flight(self, key, state, at=NOW):
        self.c.execute("INSERT OR REPLACE INTO submissions (key, state, mode, decided_at) VALUES (?, ?, 'live', ?)",
                       (key, state, db.iso(at)))
        self.c.commit()

    def test_in_flight_rows_fill_the_company(self):
        a, b, c = self.job(i=1), self.job(i=2), self.job(i=3)
        for state in ("submitting", "retry", "unknown"):
            with self.subTest(state=state):
                self.c.execute("DELETE FROM submissions")
                self.in_flight(a, state)
                self.assertIsNone(self.gate(b))  # one in flight leaves the second slot
                self.in_flight(c, state)
                self.assertEqual(self.gate(b), "cooldown")
                self.assertIsNone(self.gate(a))  # a row never counts against its own job

    def test_a_send_still_settling_fills_one_slot_not_two(self):
        a, b = self.job(i=1), self.job(i=2)
        self.in_flight(a, "unknown")
        db.record_application(self.c, kept_posting("1"), NOW, "submitted", None)
        self.assertIsNone(self.gate(b))

    def test_in_flight_cooling_ends_with_the_window(self):
        a, b, c = self.job(i=1), self.job(i=2), self.job(i=3)
        self.in_flight(a, "unknown", NOW - timedelta(days=CFG.cooldown_days + 1))
        self.in_flight(c, "unknown", NOW - timedelta(days=CFG.cooldown_days + 1))
        self.assertIsNone(self.gate(b))

    def test_reach_name_on_another_board(self):
        k = self.job()
        self.c.execute("UPDATE postings SET ats='ashby', board='odewithkestrel', company='Odewithkestrel' WHERE key=?", (k,))
        self.assertEqual(self.gate(k), "reach")

    def test_reach(self):
        k = self.job()
        r = CFG.reach[0]
        self.c.execute("UPDATE postings SET ats=?, board=? WHERE key=?", (r["ats"], r["slug"], k))
        self.assertEqual(self.gate(k), "reach")

    def test_a_fresh_posting_tailored_long_ago_still_goes(self):
        # One age rule: the posting's age. A repost of a job tailored a week ago is as new as its posting date says.
        k = self.job(updated=NOW - timedelta(days=8))
        self.assertIsNone(self.gate(k))

    def test_already_sent(self):
        k = self.job()
        p = kept_posting("1")
        db.record_application(self.c, p, NOW - timedelta(days=1), "submitted", None)
        self.assertEqual(self.gate(k), "already_sent")

    def test_failed_application_is_not_already_sent_or_cooldown(self):
        k = self.job()
        db.record_application(self.c, kept_posting("1"), NOW - timedelta(days=1), "failed", None)
        self.assertIsNone(self.gate(k))

    def test_engine(self):
        self.assertIsNone(self.gate(self.job(engine="draft")))  # draft won the A/B (Plan 3 Task 17)
        self.assertIsNone(self.gate(self.job(i=2, company="beta", engine="draft_to_skill")))
        self.assertEqual(self.gate(self.job(i=3, company="gamma", engine="draft"), engines=("skill",)), "engine")

    def test_not_done(self):
        self.assertEqual(self.gate(self.job(state="failed_check")), "not_done")


FIXTURES = Path(__file__).resolve().parent / "fixtures"


class BalanceClient:
    def __init__(self, reply):
        self.reply = reply

    def call(self, tool, args=None):
        assert tool == "get-application-balance"
        return self.reply


RAMP = dataclasses.replace(CFG, submit_cap_start=5, submit_cap=24, submit_ramp_days=3, send_budget=False)  # the ramp logic, whatever the yaml says
STEP_CFG = dataclasses.replace(CFG, send_budget=False)  # the send budget has its own tests in test_age_budget


class CapTest(Fixture, unittest.TestCase):
    def test_live_config_has_no_working_daily_cap(self):
        # 200 is a runaway brake only.
        self.sent(NOW - timedelta(days=1))
        self.assertEqual(sm.cap_left(self.c, NOW, CFG), 200)
        self.assertEqual(CFG.tailor_daily_cap, 200)

    def sent(self, at, mode="live", state="submitted", i=None):
        i = i or len(self.c.execute("SELECT key FROM submissions").fetchall()) + 1
        self.c.execute("INSERT INTO submissions (key, state, mode, decided_at, submitted_at) VALUES (?,?,?,?,?)",
                       (f"k{i}", state, mode, db.iso(at), db.iso(at)))
        self.c.commit()

    def test_ramp_is_5_for_3_days_then_24(self):
        self.assertEqual(sm.cap_left(self.c, NOW, RAMP), 5)  # nothing sent yet: the ramp hasn't started
        self.sent(NOW)
        self.sent(NOW)
        self.assertEqual(sm.cap_left(self.c, NOW, RAMP), 3)
        self.assertEqual(sm.cap_left(self.c, NOW + timedelta(days=2), RAMP), 5)
        self.assertEqual(sm.cap_left(self.c, NOW + timedelta(days=3), RAMP), 24)

    def test_dry_runs_never_start_the_ramp_or_count(self):
        for _ in range(4):
            self.sent(NOW - timedelta(days=5), mode="dry_run", state="dry_run")
            self.sent(NOW, mode="dry_run", state="dry_run")
        self.assertEqual(sm.cap_left(self.c, NOW, RAMP), 5)

    def test_submitting_counts_against_the_cap(self):
        self.sent(NOW, state="submitting")
        self.assertEqual(sm.cap_left(self.c, NOW, RAMP), 4)

    def test_cap_resets_at_local_midnight(self):
        late = NOW.replace(hour=5, minute=30) + timedelta(days=1)  # 23:30 Central on the 20th
        self.sent(late)
        self.assertEqual(sm.cap_left(self.c, late, RAMP), 4)
        self.assertEqual(sm.cap_left(self.c, late + timedelta(hours=1), RAMP), 5)  # 00:30 Central on the 21st

    def test_balance_from_real_reply(self):
        reply = json.loads((FIXTURES / "tsenta_balance.json").read_text())
        self.assertEqual(sm.balance_left(BalanceClient(reply)), 600)
        self.assertEqual(sm.balance_left(BalanceClient({**reply, "total": 0})), 0)

    def test_balance_unknown_shape_is_none(self):
        self.assertIsNone(sm.balance_left(BalanceClient({"plan": "x"})))
        self.assertIsNone(sm.balance_left(BalanceClient(None)))


class Alerts(list):
    def __call__(self, title, body):
        self.append((title, body))


class Notes(list):
    """Quiet pushes: (title, body, click url)."""

    def __call__(self, title, body, url=None):
        self.append((title, body, url))


QUERY_NONE = json.loads((Path(__file__).resolve().parent / "fixtures" / "tsenta_list_query_none.json").read_text())


class FakeTsenta:
    """Answers the read-only tools and the upload/check steps; an apply only through `errors`; any other call fails.
    list-applications replies in Tsenta's real query shape: coverage.complete is false whenever a query is used."""

    def __init__(self, total=600, apps=(), errors=None):
        self.total, self.apps, self.errors, self.calls, self.args = total, list(apps), dict(errors or {}), [], []

    def call(self, tool, args=None):
        self.calls.append(tool)
        self.args.append((tool, args))
        e = self.errors.get(tool)
        if isinstance(e, list):  # one exception per call until the list runs out
            e = e.pop(0) if e else None
        if e is not None:
            raise e
        if tool == "get-application-balance":
            return {"monthly": {"remaining": self.total}, "total": self.total}
        if tool == "list-applications":
            return {**QUERY_NONE, "applications": self.apps}
        if tool == "request-resume-upload":
            return {"uploadId": "U1", "uploadUrl": "https://put/1"}
        if tool == "check-custom-resume":
            return {"ok": True}
        raise AssertionError(f"unexpected Tsenta call {tool}")


class Boom:
    def __getattr__(self, name):
        raise AssertionError(f"no Tsenta call expected, got {name}")


class FakeSubmit:
    def __init__(self, *results):
        self.results, self.calls = list(results), []

    def __call__(self, client, folder, url, dry_run=False, put=None):
        self.calls.append((Path(folder).name, url, dry_run))
        default = SubmitResult("dry_run", None, "checked") if dry_run else SubmitResult("submitted", "https://track/1", "app-1")
        r = self.results.pop(0) if self.results else default
        if isinstance(r, Exception):
            raise r
        return r


LIVE, DRY = {"SUBMIT_ENABLED": "1"}, {"SUBMIT_DRY_RUN": "1"}


class StepTest(Fixture, unittest.TestCase):
    def step(self, now=NOW, env=LIVE, client=None, submit=None, alerts=None, cfg=STEP_CFG, note=None):
        self.client = client if client is not None else (self.client if hasattr(self, "client") else FakeTsenta())
        self.submit = submit if submit is not None else (self.submit if hasattr(self, "submit") else FakeSubmit())
        self.alerts = alerts if alerts is not None else (self.alerts if hasattr(self, "alerts") else Alerts())
        self.notes = note if note is not None else (self.notes if hasattr(self, "notes") else Notes())
        return sm.step(self.c, now, cfg, env, self.client, self.alerts, self.files, submit=self.submit, note=self.notes)

    def row(self, key):
        r = self.c.execute("SELECT * FROM submissions WHERE key=?", (key,)).fetchone()
        return dict(r) if r else None

    def apps(self):
        return [dict(r) for r in self.c.execute("SELECT key, company_key, status FROM applications")]

    def test_off_makes_no_tsenta_call(self):
        self.job()
        self.assertIsNone(sm.step(self.c, NOW, CFG, {}, Boom(), Alerts(), self.files, submit=FakeSubmit()))
        self.assertIsNone(self.row("ashby:acme:1"))

    def test_wellfound_forms_wait_with_no_row_until_our_answers_are_on(self):
        k = self.job()
        self.c.execute("UPDATE postings SET url = 'https://wellfound.com/jobs/1-solutions-engineer' WHERE key = ?", (k,))
        self.step(cfg=dataclasses.replace(STEP_CFG, intro_messages=False))
        self.assertEqual((self.submit.calls, self.row(k)), ([], None))
        slug = self.c.execute("SELECT slug FROM tailor_jobs WHERE key = ?", (k,)).fetchone()[0]
        (Path(self.files) / slug / "intro-message.txt").write_text("I built a thing like yours.")
        self.step(cfg=dataclasses.replace(STEP_CFG, intro_messages=True))
        self.assertEqual(self.row(k)["state"], "submitted")

    def test_a_wellfound_job_without_our_answer_is_skipped(self):
        k = self.job()
        self.c.execute("UPDATE postings SET url = 'https://wellfound.com/jobs/1-solutions-engineer' WHERE key = ?", (k,))
        self.step(cfg=dataclasses.replace(STEP_CFG, intro_messages=True))
        self.assertEqual((self.submit.calls, self.row(k)["reason"]), ([], "intro_missing"))

    def test_the_postings_extra_steps_are_tracked_only_once_the_send_went(self):
        k = self.job()
        self.c.execute("UPDATE tailor_jobs SET asks = '[\"email_person\"]' WHERE key = ?", (k,))
        self.step()
        self.assertEqual(self.row(k)["state"], "submitted")
        rows = self.c.execute("SELECT kind, company, note FROM followups").fetchall()
        self.assertEqual([r["kind"] for r in rows], ["posting_step"])
        self.assertIn("in your own words", rows[0]["note"])

    def test_both_switches_means_dry_run(self):
        k = self.job()
        self.step(env={**LIVE, **DRY})
        self.assertEqual(self.submit.calls[0][2], True)
        self.assertEqual(self.row(k)["state"], "dry_run")

    def test_dry_run_never_records_an_application_even_if_submit_says_sent(self):
        k = self.job()
        self.step(env=DRY, submit=FakeSubmit(SubmitResult("submitted", "https://track/1", "app-1")))
        self.assertEqual(self.apps(), [])
        self.assertEqual(self.row(k)["state"], "failed")

    def test_dry_run_checks_but_never_applies_or_cools_down(self):
        k = self.job()
        self.step(env=DRY, submit=FakeSubmit(SubmitResult("dry_run", None, "uploaded and checked")))
        self.assertEqual((self.row(k)["state"], self.row(k)["mode"]), ("dry_run", "dry_run"))
        self.assertEqual(self.apps(), [])
        self.assertNotIn("get-application-balance", self.client.calls)

    def test_live_submit_records_application_and_cooldown(self):
        k = self.job()
        self.assertEqual(self.step(), k)
        r = self.row(k)
        self.assertEqual((r["state"], r["mode"], r["app_id"], r["tracking_url"]), ("submitted", "live", "app-1", "https://track/1"))
        self.assertEqual(self.apps(), [{"key": k, "company_key": "acme", "status": "submitted"}])
        self.assertEqual(self.submit.calls, [(key_slug(k), "https://x/1", False)])

    def test_results_from_before_the_age_window_are_never_looked_at(self):
        # Jobs tailored before live mode began go while their posting is fresh (test_age_budget); older ones are left.
        self.step()  # live turns on: nothing to send yet
        old = self.job(updated=NOW - timedelta(days=CFG.small_max_age_days, hours=1))
        self.step(now=NOW + timedelta(minutes=1))
        self.assertIsNone(self.row(old))
        new = self.job(i=2, company="beta", updated=NOW + timedelta(minutes=2))
        self.assertEqual(self.step(now=NOW + timedelta(minutes=3)), new)

    def test_dry_run_rows_never_go_live(self):
        k = self.job()
        self.step(env=DRY, submit=FakeSubmit(SubmitResult("dry_run", None, "ok")))
        self.step(now=NOW + timedelta(minutes=1))
        self.assertEqual(self.row(k)["state"], "dry_run")
        self.assertEqual(len(self.submit.calls), 1)

    def test_a_requeued_dry_run_row_goes_live(self):
        # Jobs ready before going live are sent too.
        k = self.job()
        self.step(env=DRY, submit=FakeSubmit(SubmitResult("dry_run", None, "ok")))
        self.step(now=NOW + timedelta(minutes=1))  # live turns on after the row was tailored
        self.assertEqual(self.row(k)["state"], "dry_run")
        self.assertEqual(sm.requeue(self.c, k, NOW + timedelta(minutes=2)), "requeued")
        self.assertIsNone(self.row(k))
        self.assertEqual(self.step(now=NOW + timedelta(minutes=3), submit=FakeSubmit()), k)
        self.assertEqual((self.row(k)["state"], self.row(k)["mode"]), ("submitted", "live"))

    def test_a_requeued_row_still_goes_through_the_gate(self):
        k = self.job(verdict="stretch")
        self.step(now=NOW + timedelta(minutes=1))
        self.assertEqual(sm.requeue(self.c, k, NOW + timedelta(minutes=2)), "requeued")
        self.step(now=NOW + timedelta(minutes=3))
        self.assertEqual((self.row(k)["state"], self.row(k)["reason"]), ("skipped", "fit_verdict"))
        self.assertEqual(self.submit.calls, [])

    def test_requeue_leaves_live_sends_and_unknown_rows_alone(self):
        k = self.job()
        self.step()
        self.assertEqual(sm.requeue(self.c, k, NOW), "already_live")
        self.assertEqual(self.row(k)["state"], "submitted")
        self.assertEqual(sm.requeue(self.c, "ashby:nope:9", NOW), "unknown")
        self.assertEqual(sm.requeue(self.c, self.job(i=2, company="beta", state="stopped"), NOW), "not_done")

    def test_third_job_at_company_skipped_cooldown(self):
        a = self.job(i=1, fit=70)
        b = self.job(i=2, fit=65)
        c = self.job(i=3, fit=60)
        for m in range(3):
            self.step(now=NOW + timedelta(minutes=m))
        self.assertEqual((self.row(a)["state"], self.row(b)["state"]), ("submitted", "submitted"))
        self.assertEqual((self.row(c)["state"], self.row(c)["reason"]), ("skipped", "cooldown"))

    def test_a_failed_send_lets_a_cooldown_skip_at_its_company_go(self):
        # The skip was right while both slots were taken; once Tsenta says one send failed, the slot is free again.
        self.job(i=1, fit=70)
        self.job(i=2, fit=65)
        c = self.job(i=3, fit=60)
        self.step(now=NOW, submit=FakeSubmit(SubmitResult("submitted", "https://track/1", "app-1"),
                                             SubmitResult("submitted", "https://track/2", "app-2")))
        for m in (1, 2):
            self.step(now=NOW + timedelta(minutes=m))
        self.assertEqual(self.row(c)["reason"], "cooldown")
        sm.follow_up(self.c, NOW + timedelta(minutes=5), LIVE,
                     StatusClient({"app-1": [status("FAILED", terminal=True)], "app-2": [status("RUNNING")]}), Alerts())
        self.assertEqual(self.step(now=NOW + timedelta(minutes=6)), c)
        self.assertEqual(self.row(c)["state"], "submitted")

    def test_the_daily_refresh_of_an_old_failure_leaves_new_cooldown_skips_alone(self):
        # The failure freed one slot once. After it is filled again, re-reading that failure each day frees nothing.
        self.job(i=1, fit=70)
        self.job(i=2, fit=65)
        c = self.job(i=3, fit=60)
        d = self.job(i=4, fit=55)
        self.step(now=NOW, submit=FakeSubmit(*(SubmitResult("submitted", f"https://track/{n}", f"app-{n}") for n in (1, 2, 3))))
        for m in (1, 2):
            self.step(now=NOW + timedelta(minutes=m))
        replies = {"app-1": [status("FAILED", terminal=True)], "app-2": [status("RUNNING")], "app-3": [status("RUNNING")]}
        sm.follow_up(self.c, NOW + timedelta(minutes=5), LIVE, StatusClient(replies), Alerts())
        self.assertEqual(self.step(now=NOW + timedelta(minutes=6)), c)
        self.step(now=NOW + timedelta(minutes=7))
        self.assertEqual(self.row(d)["reason"], "cooldown")
        sm.follow_up(self.c, NOW + timedelta(hours=20), LIVE, StatusClient(replies), Alerts(), daily=True)
        self.assertEqual((self.row(d) or {}).get("reason"), "cooldown")

    def test_a_failed_send_leaves_other_companies_skips_alone(self):
        self.job(i=1, fit=70)
        self.job(i=2, fit=65)
        self.job(i=3, fit=60)
        other = self.job(i=4, fit=50, company="beta")
        self.c.execute("INSERT INTO submissions (key, state, reason, mode, decided_at) VALUES (?, 'skipped', 'cooldown', 'live', ?)",
                       (other, db.iso(NOW)))
        self.c.commit()
        self.step(now=NOW, submit=FakeSubmit(SubmitResult("submitted", "https://track/1", "app-1"),
                                             SubmitResult("submitted", "https://track/2", "app-2")))
        for m in (1, 2):
            self.step(now=NOW + timedelta(minutes=m))
        sm.follow_up(self.c, NOW + timedelta(minutes=5), LIVE,
                     StatusClient({"app-1": [status("FAILED", terminal=True)], "app-2": [status("RUNNING")]}), Alerts())
        self.assertEqual(self.row(other)["reason"], "cooldown")

    def test_a_posting_that_reopens_can_be_sent_again(self):
        # A listing that briefly leaves a posting out closes it; its closed skip mustn't outlive the posting coming back.
        k = self.job()
        self.c.execute("UPDATE postings SET closed_at = ? WHERE key = ?", (db.iso(NOW), k))
        self.c.commit()
        self.assertIsNone(self.step())
        self.assertEqual((self.row(k)["state"], self.row(k)["reason"]), ("skipped", "closed"))
        db.upsert_posting(self.c, kept_posting("1"), NOW + timedelta(minutes=5), False)  # listed again
        self.assertEqual(self.step(now=NOW + timedelta(minutes=6)), k)

    def test_a_reopen_leaves_other_skips_alone(self):
        k = self.job(fit=10)
        self.step()
        self.c.execute("UPDATE postings SET closed_at = ? WHERE key = ?", (db.iso(NOW), k))
        self.c.commit()
        db.upsert_posting(self.c, kept_posting("1"), NOW + timedelta(minutes=5), False)
        self.assertEqual((self.row(k)["state"], self.row(k)["reason"]), ("skipped", "low_fit"))

    def test_skip_is_recorded_with_reason(self):
        k = self.job(fit=10)
        self.step()
        self.assertEqual((self.row(k)["state"], self.row(k)["reason"]), ("skipped", "low_fit"))
        self.assertEqual(self.submit.calls, [])

    # A push for every send, and a speed line in the evening summary.
    def test_a_live_send_pushes_a_quiet_note_with_its_speed(self):
        k = self.job()  # posted an hour before NOW
        self.step()
        self.assertEqual(self.notes, [("Applied: acme", "Implementation Engineer · fit 60 · 60 min after posting", "https://x/1")])
        self.assertEqual(self.alerts, [])

    def test_dry_runs_and_skips_push_no_note(self):
        self.job()
        self.step(env=DRY, submit=FakeSubmit(SubmitResult("dry_run", None, "ok")))
        self.job(i=2, company="beta", fit=10)
        self.step(now=NOW + timedelta(minutes=1))
        self.assertEqual(self.notes, [])

    def test_reaching_the_limit_pushes_once_a_day_naming_the_next_job(self):
        keys = [self.job(i=i, company=f"co{i}") for i in range(1, 8)]
        for m in range(8):
            self.step(now=NOW + timedelta(minutes=m), cfg=RAMP)
        limit = [n for n in self.notes if n[0] == "Send limit reached"]
        self.assertEqual(len(limit), 1)
        self.assertEqual(limit[0][1], "All 5 of today's sends are used. Next up: co6 — Implementation Engineer (fit 60), "
                                      "after local midnight.")
        self.assertEqual(len(self.notes), 6)  # 5 sends and one limit note

    def test_cap_reached_waits(self):
        keys = [self.job(i=i, company=f"co{i}") for i in range(1, 7)]
        for m in range(7):
            self.step(now=NOW + timedelta(minutes=m), cfg=RAMP)
        self.assertEqual(len(self.submit.calls), 5)
        self.assertIsNone(self.row(keys[-1]))  # waits for tomorrow, no row yet
        self.step(now=NOW + timedelta(days=1), cfg=RAMP)
        self.assertEqual(self.row(keys[-1])["state"], "submitted")

    def test_zero_balance_pauses_quota_and_alerts_once(self):
        k = self.job()
        self.step(client=FakeTsenta(total=0))
        self.step(now=NOW + timedelta(minutes=1))
        self.assertEqual(ta.paused(self.c, NOW + timedelta(minutes=1)), "quota")
        self.assertEqual(len(self.alerts), 1)
        self.assertEqual(self.submit.calls, [])
        self.assertIsNone(self.row(k))

    def test_quota_pause_clears_when_balance_returns(self):
        k = self.job()
        self.step(client=FakeTsenta(total=0))
        self.client.total = 600
        self.step(now=NOW + timedelta(minutes=30))  # checked at most hourly
        self.assertEqual(ta.paused(self.c, NOW + timedelta(minutes=30)), "quota")
        self.step(now=NOW + timedelta(hours=1, minutes=1))
        self.assertIsNone(ta.paused(self.c, NOW + timedelta(hours=1, minutes=1)))
        self.step(now=NOW + timedelta(hours=1, minutes=2))
        self.assertEqual(self.row(k)["state"], "submitted")

    def test_quota_pause_clears_with_nothing_waiting_to_send(self):
        # rows tailored before the pause expire in 7 days and the plan resets later, so the recheck can't need a row
        ta.set_pause(self.c, "quota")
        db.kv_set(self.c, sm.QUOTA_KEY, db.iso(NOW))
        self.step(now=NOW + timedelta(hours=1, minutes=1), client=FakeTsenta(total=600))
        self.assertIsNone(ta.paused(self.c, NOW + timedelta(hours=1, minutes=1)))

    def test_quota_from_apply_alerts_once_a_day_across_pause_cycles(self):
        self.job()
        q = SubmitResult("quota", None, "out of applications")
        self.submit = FakeSubmit(q, q)
        self.step()
        self.step(now=NOW + timedelta(hours=1, minutes=1))  # the balance reads 600, so the pause clears
        self.step(now=NOW + timedelta(hours=1, minutes=2))  # and the apply says quota again
        self.assertEqual(len(self.submit.calls), 2)
        self.assertEqual(len(self.alerts), 1)

    def test_balance_failure_counts_as_an_error(self):
        for i in range(1, 4):
            self.job(i=i, company=f"co{i}")
        self.client = FakeTsenta(errors={"get-application-balance": TsentaError(503, "down")})
        for m in range(3):
            self.step(now=NOW + timedelta(minutes=m))
        self.assertEqual(ta.paused(self.c, NOW + timedelta(minutes=3)), "errors")
        self.assertEqual(len(self.alerts), 1)
        self.assertEqual(self.submit.calls, [])

    def test_quota_reply_from_apply_pauses_and_keeps_the_job(self):
        k = self.job()
        self.step(submit=FakeSubmit(SubmitResult("quota", None, "out of applications")))
        self.assertEqual(ta.paused(self.c, NOW), "quota")
        self.assertIsNone(self.row(k))

    def test_paused_does_nothing(self):
        self.job()
        ta.set_pause(self.c, "signin")
        self.assertIsNone(sm.step(self.c, NOW, CFG, LIVE, Boom(), Alerts(), self.files, submit=FakeSubmit()))

    def test_manual_goes_to_hand_list(self):
        k = self.job()
        self.step(submit=FakeSubmit(SubmitResult("manual", None, "requires an application password")))
        self.assertEqual(self.row(k)["state"], "manual")
        self.assertEqual(self.apps(), [])

    def test_profile_error_fails_and_alerts(self):
        k = self.job()
        self.step(submit=FakeSubmit(SubmitResult("profile_error", None, "profile JSON invalid")))
        self.assertEqual(self.row(k)["state"], "failed")
        self.assertEqual(len(self.alerts), 1)

    def test_already_applied_reply_ends_as_already(self):
        k = self.job()
        self.step(submit=FakeSubmit(SubmitResult("already", None, "already applied")))
        self.assertEqual(self.row(k)["state"], "already")
        self.assertEqual(self.apps()[0]["status"], "already")

    def test_three_errors_pause_four_hours_then_resume(self):
        keys = [self.job(i=i, company=f"co{i}") for i in range(1, 5)]
        err = SubmitResult("error", None, "HTTP 500")
        self.submit = FakeSubmit(err, err, err)
        for m in range(3):
            self.step(now=NOW + timedelta(minutes=m))
        self.assertEqual(ta.paused(self.c, NOW + timedelta(minutes=3)), "errors")
        self.assertEqual(len(self.alerts), 1)
        self.assertIsNone(self.step(now=NOW + timedelta(hours=3)))
        self.assertIsNotNone(self.step(now=NOW + timedelta(hours=4, minutes=5)))

    def test_error_is_retried_once_then_failed(self):
        k = self.job()
        err = SubmitResult("error", None, "HTTP 500")
        self.submit = FakeSubmit(err, err)
        self.step()
        self.assertEqual(self.row(k)["state"], "retry")
        self.step(now=NOW + timedelta(minutes=11))
        self.assertEqual(self.row(k)["state"], "failed")

    def test_apply_timeout_left_submitting_then_found_in_list_is_submitted(self):
        k = self.job()
        self.step(submit=FakeSubmit(TimeoutError("read timed out")))
        self.assertEqual(self.row(k)["state"], "submitting")
        self.client.apps = [{"applicationId": "app-9", "url": "https://x/1/", "status": "COMPLETED"}]
        self.step(now=NOW + timedelta(minutes=5))  # too soon to look
        self.assertEqual(self.row(k)["state"], "submitting")
        self.step(now=NOW + timedelta(minutes=11))
        self.assertEqual((self.row(k)["state"], self.row(k)["app_id"]), ("submitted", "app-9"))
        self.assertEqual(len(self.submit.calls), 1)  # never applied twice
        self.assertEqual(self.apps()[0]["status"], "submitted")

    def test_not_in_list_is_never_reapplied_and_alerts(self):
        k = self.job()
        self.step(submit=FakeSubmit(TimeoutError("reset")))
        self.step(now=NOW + timedelta(minutes=11))
        self.step(now=NOW + timedelta(minutes=30))
        self.assertEqual(len(self.submit.calls), 1)
        self.assertEqual(self.row(k)["state"], "unknown")
        self.assertEqual(len(self.alerts), 1)

    def test_apply_504_through_real_submit_is_looked_up_not_reapplied(self):
        k = self.job()
        client = FakeTsenta(errors={"apply-with-custom-resume": TsentaError(504, "gateway timeout")})
        self.step(client=client, submit=functools.partial(submit_application, put=lambda u, b: 200))
        self.assertEqual(self.row(k)["state"], "submitting")
        self.step(now=NOW + timedelta(minutes=11))
        self.assertEqual(client.calls.count("apply-with-custom-resume"), 1)
        self.assertIn("list-applications", client.calls)
        self.assertEqual(self.row(k)["state"], "unknown")

    def test_stuck_lookup_searches_the_job_link_for_the_job_id(self):
        self.job()
        self.step(submit=FakeSubmit(TimeoutError("reset")))
        self.step(now=NOW + timedelta(minutes=11))
        args = [a for t, a in self.client.args if t == "list-applications"][0]
        self.assertEqual((args["query"], args["fields"]), ("1", ["job link"]))

    def test_failed_stuck_lookup_backs_off_and_other_jobs_still_go(self):
        a = self.job(i=1, company="aco")
        self.step(submit=FakeSubmit(TimeoutError("reset")))
        b = self.job(i=2, company="bco", updated=NOW + timedelta(minutes=1))
        self.client.errors["list-applications"] = [TsentaError(503, "down")]  # the stuck lookup fails, then the list works
        self.step(now=NOW + timedelta(minutes=11))
        self.assertEqual((self.row(a)["state"], self.row(b)["state"]), ("submitting", "submitted"))
        looks = self.client.calls.count("list-applications")
        self.step(now=NOW + timedelta(minutes=12))
        self.assertEqual(self.client.calls.count("list-applications"), looks)  # not every tick

    def test_finds_the_real_reply_row_by_url(self):
        reply = json.loads((FIXTURES / "tsenta_list_query_match.json").read_text())
        cl = FakeTsenta(apps=reply["applications"])
        self.assertEqual(sm.find_in_list(cl, "x", "https://example.invalid/x")["applicationId"], "applicationId_1")

    def test_url_match_keeps_the_query_string(self):
        cl = FakeTsenta(apps=[{"applicationId": "a2", "url": "https://agility.example/careers?gh_jid=2"}])
        self.assertIsNone(sm.find_in_list(cl, "1", "https://agility.example/careers?gh_jid=1"))
        cl.apps.append({"applicationId": "a1", "url": "https://www.Agility.example/careers/?gh_jid=1#apply"})
        self.assertEqual(sm.find_in_list(cl, "1", "https://agility.example/careers?gh_jid=1")["applicationId"], "a1")

    def test_missing_application_id_filled_from_list(self):
        k = self.job()

        def submit(client, folder, url, dry_run=False):  # Tsenta lists the application once it's taken
            client.apps.append({"applicationId": "app-7", "url": "https://x/1", "status": "RUNNING"})
            return SubmitResult("submitted", None, "no applicationId in reply; keys: ok")
        self.step(submit=submit)
        self.assertEqual(self.row(k)["app_id"], "app-7")

    NO_ID = SubmitResult("submitted", None, "no applicationId in reply; keys: ok, data.message")

    def follow(self, minutes):
        return sm.follow_up(self.c, NOW + timedelta(minutes=minutes), LIVE, self.client, self.alerts)

    def test_reply_without_an_id_keeps_and_logs_its_key_names(self):
        k = self.job()
        with self.assertLogs("watcher.submitter", "WARNING") as logs:
            self.step(submit=FakeSubmit(self.NO_ID))
        self.assertEqual((self.row(k)["state"], self.row(k)["app_id"]), ("submitted", None))
        self.assertIn("keys: ok, data.message", self.row(k)["detail"])
        self.assertTrue(any("keys: ok, data.message" in m for m in logs.output))

    def test_missing_id_found_in_a_later_list_read(self):  # Tsenta's list can lag the apply
        k = self.job()
        self.step(submit=FakeSubmit(self.NO_ID))
        self.client.apps.append({"applicationId": "app-9", "url": "https://x/1", "status": "RUNNING"})
        self.follow(3)
        self.assertEqual(self.row(k)["app_id"], "app-9")
        self.assertIn("keys: ok, data.message", self.row(k)["detail"])  # the reply's shape survives the find
        self.assertEqual(self.alerts, [])

    def test_missing_id_alerts_once_after_two_hours_then_stops_looking(self):
        k = self.job()
        self.step(submit=FakeSubmit(self.NO_ID))
        self.follow(3)
        self.assertEqual(self.alerts, [])
        self.follow(121)
        self.follow(124)
        self.assertEqual(len(self.alerts), 1)
        self.assertEqual(self.alerts[0][0], "Check one application by hand")
        self.assertIn("acme", self.alerts[0][1])
        looks = self.client.calls.count("list-applications")
        self.follow(130)
        self.assertEqual(self.client.calls.count("list-applications"), looks)
        self.assertEqual(self.row(k)["state"], "submitted")  # it may have gone: the cooldown stays
        self.assertIn("keys: ok, data.message", self.row(k)["detail"])  # kept for whoever checks by hand
        self.assertIn("2 hours", self.row(k)["detail"])

    def test_missing_id_lookup_waits_between_reads(self):
        self.job()
        self.step(submit=FakeSubmit(self.NO_ID))
        looks = self.client.calls.count("list-applications")
        self.follow(1)  # too soon
        self.assertEqual(self.client.calls.count("list-applications"), looks)
        self.follow(3)
        self.follow(4)
        self.assertEqual(self.client.calls.count("list-applications"), looks + 1)

    def test_send_past_two_hours_gets_one_last_look_before_the_alert(self):  # a row the watcher never re-read
        k = self.job()
        self.step(submit=FakeSubmit(self.NO_ID))
        self.client.apps.append({"applicationId": "app-5", "url": "https://x/1", "status": "COMPLETED"})
        self.follow(150)
        self.assertEqual((self.row(k)["app_id"], self.alerts), ("app-5", []))

    def test_old_send_without_an_id_never_alerts(self):
        self.job()
        self.step(submit=FakeSubmit(self.NO_ID))
        self.follow(60 * 25)
        self.assertEqual(self.alerts, [])

    def test_posting_already_in_tsentas_history_is_not_sent_again(self):
        k = self.job()
        self.client = FakeTsenta(apps=[{"applicationId": "old-1", "url": "https://x/1", "status": "COMPLETED"}])
        self.step()
        self.assertEqual(self.submit.calls, [])
        self.assertEqual((self.row(k)["state"], self.row(k)["app_id"]), ("already", "old-1"))
        self.assertEqual(self.apps()[0]["status"], "already")

    def test_pre_apply_lookup_failure_never_applies_blind(self):
        k = self.job()
        self.client = FakeTsenta(errors={"list-applications": TsentaError(503, "down")})
        self.step()
        self.assertEqual(self.submit.calls, [])
        self.assertIsNone(self.row(k))

    def test_phrase_falls_back_to_the_url_tail(self):
        self.assertEqual(sm._phrase("6248674004", "https://www.agility.example/about/job-post?gh_jid=6248674004"),
                         "6248674004")
        self.assertEqual(sm._phrase("999", "https://jobs.example/acme/abc-123/"), "abc-123")


class StatusClient:
    def __init__(self, replies):
        self.replies, self.calls = {k: list(v) for k, v in replies.items()}, []

    def call(self, tool, args=None):
        assert tool == "get-application-status", tool
        self.calls.append(args["applicationId"])
        q = self.replies[args["applicationId"]]
        return q.pop(0) if len(q) > 1 else q[0]


def status(st, terminal=False, needs=False):
    base = json.loads((FIXTURES / "tsenta_status.json").read_text())
    return {**base, "status": st, "jobStatus": st, "isTerminal": terminal, "needsAction": needs}


class FollowUpTest(Fixture, unittest.TestCase):
    def sent(self, i, at=NOW, app_id=None, company=None):
        k = self.job(i=i, company=company or f"co{i}")
        self.c.execute("INSERT INTO submissions (key, state, mode, app_id, status, status_at, decided_at, submitted_at) "
                       "VALUES (?, 'submitted', 'live', ?, 'SUBMITTED', ?, ?, ?)", (k, app_id or f"a{i}", db.iso(at), db.iso(at), db.iso(at)))
        db.record_application(self.c, SimpleNamespace(key=k, company=company or f"co{i}"), at, "submitted", None)
        return k

    def st(self, k):
        return self.c.execute("SELECT status FROM submissions WHERE key=?", (k,)).fetchone()[0]

    def test_follow_up_until_terminal(self):
        k = self.sent(1)
        cl = StatusClient({"a1": [status("RUNNING"), status("COMPLETED", terminal=True)]})
        alerts = Alerts()
        self.assertEqual(sm.follow_up(self.c, NOW + timedelta(minutes=1), LIVE, cl, alerts), 0)  # too soon
        self.assertEqual(sm.follow_up(self.c, NOW + timedelta(minutes=3), LIVE, cl, alerts), 1)
        self.assertEqual(self.st(k), "RUNNING")
        sm.follow_up(self.c, NOW + timedelta(minutes=6), LIVE, cl, alerts)
        self.assertEqual(self.st(k), "COMPLETED")
        self.assertEqual(sm.follow_up(self.c, NOW + timedelta(minutes=10), LIVE, cl, alerts), 0)
        self.assertEqual(alerts, [])

    def test_at_most_three_a_step_within_two_hours(self):
        for i in range(1, 6):
            self.sent(i)
        old = self.sent(9, at=NOW - timedelta(hours=3))
        cl = StatusClient({f"a{i}": [status("RUNNING")] for i in (1, 2, 3, 4, 5, 9)})
        self.assertEqual(sm.follow_up(self.c, NOW + timedelta(minutes=3), LIVE, cl, Alerts()), 3)
        self.assertNotIn("a9", cl.calls)

    def test_failed_or_needs_action_alerts_once(self):
        a = self.sent(1)
        b = self.sent(2)
        cl = StatusClient({"a1": [status("FAILED", terminal=True)], "a2": [status("PENDING_SUBMIT_REVIEW", needs=True)]})
        alerts = Alerts()
        sm.follow_up(self.c, NOW + timedelta(minutes=3), LIVE, cl, alerts)
        sm.follow_up(self.c, NOW + timedelta(minutes=6), LIVE, cl, alerts)
        self.assertEqual(len(alerts), 2)

    def test_error_code_on_a_running_status_is_not_a_failure(self):
        self.sent(1, company="acme")
        alerts = Alerts()
        cl = StatusClient({"a1": [{**status("RUNNING"), "errorCode": "RETRYING"}]})
        sm.follow_up(self.c, NOW + timedelta(minutes=3), LIVE, cl, alerts)
        self.assertTrue(db.in_cooldown(self.c, "acme", NOW + timedelta(minutes=4), CFG.cooldown_days, 1))
        self.assertEqual(alerts, [])

    def test_failed_send_frees_the_cooldown(self):
        self.sent(1, company="acme")
        sm.follow_up(self.c, NOW + timedelta(minutes=3), LIVE, StatusClient({"a1": [status("FAILED", terminal=True)]}), Alerts())
        self.assertFalse(db.in_cooldown(self.c, "acme", NOW + timedelta(minutes=4), CFG.cooldown_days, 1))

    def test_daily_refresh_covers_14_days(self):
        for i, days in ((1, 1), (2, 10), (3, 20)):
            self.sent(i, at=NOW - timedelta(days=days))
            self.c.execute("UPDATE submissions SET status='COMPLETED' WHERE app_id=?", (f"a{i}",))
        cl = StatusClient({f"a{i}": [status("COMPLETED", terminal=True)] for i in (1, 2, 3)})
        self.assertEqual(sm.follow_up(self.c, NOW, LIVE, cl, Alerts(), daily=True), 2)
        self.assertEqual(sorted(cl.calls), ["a1", "a2"])

    def test_follow_up_off_when_submitting_off(self):
        self.sent(1)
        self.assertEqual(sm.follow_up(self.c, NOW + timedelta(minutes=3), {}, Boom(), Alerts()), 0)
        self.assertEqual(sm.follow_up(self.c, NOW + timedelta(minutes=3), DRY, Boom(), Alerts()), 0)


if __name__ == "__main__":
    unittest.main()


def _ts(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")  # Tsenta's appliedAt shape, as seen 2026-11-24


class Grouped:
    """list-applications with groupBy company, newest first, in pages; any other call fails the test."""

    def __init__(self, rows, page_size, fail=None):
        self.rows, self.size, self.fail, self.args = rows, page_size, fail, []

    def call(self, tool, args=None):
        if tool != "list-applications" or (args or {}).get("groupBy") != "company":
            raise AssertionError(f"unexpected Tsenta call {tool} {args}")
        self.args.append(args)
        if self.fail:
            raise self.fail
        p = args.get("page", 1)
        rows = self.rows[(p - 1) * self.size:p * self.size]
        pages = -(-len(self.rows) // self.size)
        return {"applications": rows, "pagination": {"page": p, "limit": self.size, "total": len(self.rows),
                                                      "totalPages": pages}}


class SeedCooldownTest(unittest.TestCase):
    def setUp(self):
        _, self.c = fresh_db()
        d = CFG.cooldown_days
        self.rows = [{"companyName": "Ferngate", "companyDomain": "ferngate.com", "appliedAt": _ts(NOW - timedelta(days=2)),
                      "status": "APPLIED"},
                     {"companyName": "ScriptPro", "appliedAt": _ts(NOW - timedelta(days=d - 1)), "status": "APPLIED"},
                     {"companyName": "Chenega MIOS SBU", "appliedAt": _ts(NOW - timedelta(days=d + 1)), "status": "APPLIED"},
                     {"companyName": "Older", "appliedAt": _ts(NOW - timedelta(days=d + 30)), "status": "APPLIED"}]

    def test_companies_applied_to_within_the_window_are_cooled(self):
        client = Grouped(self.rows, page_size=2)
        self.assertEqual(sm.seed_cooldowns(self.c, NOW, CFG, client, page_size=2), 2)
        self.assertTrue(db.in_cooldown(self.c, "ferngate", NOW, CFG.cooldown_days, 1))  # the Ashby slug matches the name
        self.assertTrue(db.in_cooldown(self.c, "ScriptPro", NOW, CFG.cooldown_days, 1))
        self.assertFalse(db.in_cooldown(self.c, "Chenega MIOS SBU", NOW, CFG.cooldown_days, 1))  # older history is ignored
        self.assertEqual([a["page"] for a in client.args], [1, 2])  # stops at the first row past the window
        row = self.c.execute("SELECT key, submitted_at, status, tracking_url FROM applications WHERE company_key = 'ferngate'"
                             ).fetchone()
        self.assertEqual(tuple(row), ("tsenta:ferngate", db.iso(NOW - timedelta(days=2)), "tsenta_history", None))

    def test_it_runs_once(self):
        sm.seed_cooldowns(self.c, NOW, CFG, Grouped(self.rows, page_size=2), page_size=2)
        self.assertEqual(sm.seed_cooldowns(self.c, NOW, CFG, Boom()), 0)
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM applications").fetchone()[0], 2)

    def test_a_failed_read_is_tried_again(self):
        with self.assertRaises(TsentaError):
            sm.seed_cooldowns(self.c, NOW, CFG, Grouped(self.rows, 2, fail=TsentaError(503, "down")), page_size=2)
        with self.assertRaises(ValueError):  # a reply without the list isn't taken as "no history"
            sm.seed_cooldowns(self.c, NOW, CFG, SimpleNamespace(call=lambda tool, args=None: {"rows": []}))
        self.assertEqual(sm.seed_cooldowns(self.c, NOW, CFG, Grouped(self.rows, page_size=2), page_size=2), 2)

    def test_a_seeded_row_is_not_a_send_of_any_posting(self):
        sm.seed_cooldowns(self.c, NOW, CFG, Grouped(self.rows, page_size=2), page_size=2)
        self.assertIsNone(self.c.execute("SELECT 1 FROM applications WHERE key LIKE 'ashby:%'").fetchone())
