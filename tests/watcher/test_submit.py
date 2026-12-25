import json
import sys
import tempfile
import unittest
from pathlib import Path

from watcher.submit import SubmitResult, map_error, submit_application
from watcher.tsenta import TsentaError

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "watcher"))
import submit_one  # noqa: E402


def make_folder(cover=True):
    d = Path(tempfile.mkdtemp())
    (d / "resume.pdf").write_bytes(b"%PDF-1.4 fake")
    (d / "profile.json").write_text(json.dumps({"personalInformation": {"firstName": "X"}}))
    if cover:
        (d / "cover-letter.txt").write_text("Dear team,\nHello.\n")
    return d


class FakeClient:
    def __init__(self, apply_error=None, check_result=None, apply_result=None, errors=None):
        self.apply_result = apply_result
        self.errors = errors or {}  # tool -> exception raised by that call
        self.calls = []
        self.n_upload = 0
        self.apply_error = apply_error
        self.check_result = check_result or {"ok": True, "bytes": 13, "viewUrl": "https://view/signed"}

    def call(self, tool, args=None):
        self.calls.append((tool, args))
        if tool in self.errors:
            raise self.errors[tool]
        if tool == "request-resume-upload":
            self.n_upload += 1
            return {"uploadId": f"U{self.n_upload}", "uploadUrl": f"https://put/{self.n_upload}", "expiresInSeconds": 300}
        if tool == "check-custom-resume":
            return self.check_result
        if tool == "apply-with-custom-resume":
            if self.apply_error:
                raise TsentaError(422, json.dumps({"ok": False, "error": "tool_error", "message": self.apply_error}))
            if self.apply_result is not None:
                return self.apply_result
            return {"applicationId": "app_1", "trackingUrl": "https://tsenta.example/app_1", "remaining": 411}
        raise AssertionError(tool)

    def tools(self):
        return [c[0] for c in self.calls]


class SubmitTest(unittest.TestCase):
    def test_dry_run_never_calls_apply(self):
        c = FakeClient()
        r = submit_application(c, make_folder(), "https://job", dry_run=True, put=lambda u, b: 200)
        self.assertEqual(r.status, "dry_run")
        self.assertEqual(c.tools(), ["request-resume-upload", "check-custom-resume"])

    def test_check_failure_stops_apply(self):
        c = FakeClient(check_result={"valid": False, "message": "not a PDF"})
        r = submit_application(c, make_folder(), "https://job", put=lambda u, b: 200)
        self.assertEqual(r.status, "error")
        self.assertIn("not a PDF", r.detail)
        self.assertNotIn("apply-with-custom-resume", c.tools())

    def test_dry_run_detail_shows_check(self):
        r = submit_application(FakeClient(), make_folder(), "https://job", dry_run=True, put=lambda u, b: 200)
        self.assertIn('"bytes": 13', r.detail)
        self.assertNotIn("https://view", r.detail)

    def test_put_sends_pdf_bytes(self):
        got = {}

        def put(url, data):
            got["url"], got["data"] = url, data
            return 200

        submit_application(FakeClient(), make_folder(), "https://job", put=put)
        self.assertEqual(got, {"url": "https://put/1", "data": b"%PDF-1.4 fake"})

    def test_expired_upload_retries_once(self):
        c = FakeClient()
        codes = iter([403, 200])
        r = submit_application(c, make_folder(), "https://job", put=lambda u, b: next(codes))
        self.assertEqual(r.status, "submitted")
        self.assertEqual(c.n_upload, 2)
        apply_args = [a for t, a in c.calls if t == "apply-with-custom-resume"][0]
        self.assertEqual(apply_args["uploadId"], "U2")

    def test_upload_failing_twice_is_error_without_apply(self):
        c = FakeClient()
        r = submit_application(c, make_folder(), "https://job", put=lambda u, b: 403)
        self.assertEqual(r.status, "error")
        self.assertNotIn("apply-with-custom-resume", c.tools())

    def test_submitted_carries_tracking_url_and_apply_args(self):
        c = FakeClient()
        r = submit_application(c, make_folder(), "https://job", put=lambda u, b: 200)
        self.assertEqual(r, SubmitResult("submitted", "https://tsenta.example/app_1", "app_1"))
        args = [a for t, a in c.calls if t == "apply-with-custom-resume"][0]
        self.assertEqual(args["url"], "https://job")
        self.assertEqual(args["profile"], {"personalInformation": {"firstName": "X"}})
        self.assertEqual(args["coverLetter"], {"text": "Dear team,\nHello.\n"})

    def test_application_id_found_when_nested(self):
        # Live run 2026-11-22: the reply had a tracking URL but no top-level id, so no status was followed.
        c = FakeClient(apply_result={"application": {"applicationId": "app_9", "status": "RUNNING"},
                                     "trackingUrl": "https://tsenta.example/m/x", "balance": {"total": 599}})
        r = submit_application(c, make_folder(), "https://jobs.example/1", put=lambda u, b: 200)
        self.assertEqual((r.status, r.tracking_url, r.detail), ("submitted", "https://tsenta.example/m/x", "app_9"))

    def test_missing_application_id_reports_reply_keys_not_values(self):
        c = FakeClient(apply_result={"result": {"state": "queued"}, "trackingUrl": "https://tsenta.example/m/y"})
        r = submit_application(c, make_folder(), "https://jobs.example/1", put=lambda u, b: 200)
        self.assertEqual(r.status, "submitted")
        self.assertTrue(r.detail.startswith("no applicationId in reply; keys:"))
        self.assertIn("result.state", r.detail)
        self.assertNotIn("queued", r.detail)

    def test_a_wellfound_answer_goes_into_the_profile_notes(self):
        folder = make_folder(cover=False)
        (folder / "intro-message.txt").write_text("I built\nrollouts like yours.\n")
        for url, sent in (("https://wellfound.com/jobs/1-x", True), ("https://jobs.lever.co/x/1", False)):
            c = FakeClient()
            submit_application(c, folder, url, put=lambda u, b: 200)
            notes = [a for t, a in c.calls if t == "apply-with-custom-resume"][0]["profile"].get("additionalInfo", "")
            self.assertEqual("I built rollouts like yours." in notes, sent)

    def test_cover_letter_optional(self):
        c = FakeClient()
        submit_application(c, make_folder(cover=False), "https://job", put=lambda u, b: 200)
        args = [a for t, a in c.calls if t == "apply-with-custom-resume"][0]
        self.assertNotIn("coverLetter", args)

    def test_apply_error_is_mapped(self):
        r = submit_application(FakeClient(apply_error="out of applications"), make_folder(), "https://job",
                               put=lambda u, b: 200)
        self.assertEqual(r.status, "quota")

    def test_apply_server_error_is_unsure(self):
        # a 504 after Tsenta took the application must never read as "not applied"
        c = FakeClient(errors={"apply-with-custom-resume": TsentaError(504, "gateway timeout")})
        self.assertEqual(submit_application(c, make_folder(), "https://job", put=lambda u, b: 200).status, "unsure")

    def test_apply_unnamed_tool_error_is_unsure(self):
        r = submit_application(FakeClient(apply_error="something new"), make_folder(), "https://job", put=lambda u, b: 200)
        self.assertEqual(r.status, "unsure")

    def test_apply_transport_error_is_unsure(self):
        c = FakeClient(errors={"apply-with-custom-resume": TimeoutError("read timed out")})
        self.assertEqual(submit_application(c, make_folder(), "https://job", put=lambda u, b: 200).status, "unsure")

    def test_named_apply_errors_stay_definite(self):
        for text, want in (("already applied", "already"), ("requires an application password", "manual"),
                           ("Invalid profile JSON. Fix these fields: x", "profile_error")):
            with self.subTest(text=text):
                r = submit_application(FakeClient(apply_error=text), make_folder(), "https://job", put=lambda u, b: 200)
                self.assertEqual(r.status, want)

    def test_failures_before_the_apply_are_retryable_errors(self):
        for tool, exc in (("request-resume-upload", TsentaError(503, "down")), ("request-resume-upload", TimeoutError("t")),
                          ("check-custom-resume", ConnectionResetError("reset"))):
            with self.subTest(tool=tool, exc=type(exc).__name__):
                c = FakeClient(errors={tool: exc})
                r = submit_application(c, make_folder(), "https://job", put=lambda u, b: 200)
                self.assertEqual(r.status, "error")
                self.assertNotIn("apply-with-custom-resume", c.tools())

    def test_map_error(self):
        table = {
            "already applied to this job": "already",
            "out of applications": "quota",
            "requires an application password": "manual",
            "Invalid profile JSON. Fix these fields: x": "profile_error",
            "the profile JSON you supplied is missing: y": "profile_error",
            "something new": "error",
        }
        for text, want in table.items():
            with self.subTest(text=text):
                self.assertEqual(map_error(text), want)


class SubmitOneTest(unittest.TestCase):
    def test_refuses_without_pass(self):
        made = []
        import io
        from contextlib import redirect_stdout
        with redirect_stdout(io.StringIO()):
            code = submit_one.main([str(make_folder()), "https://job", "--live"],
                                   client_factory=lambda: made.append(1),
                                   run_check=lambda folder: "…\nRESULT: FAIL (2 fail, 0 warn)")
        self.assertEqual(code, 1)
        self.assertEqual(made, [])

    def test_dry_run_by_default(self):
        c = FakeClient()
        import io
        from contextlib import redirect_stdout
        with redirect_stdout(io.StringIO()):
            code = submit_one.main([str(make_folder()), "https://job"], client_factory=lambda: c,
                                   run_check=lambda folder: "RESULT: PASS (0 fail, 0 warn)", put=lambda u, b: 200)
        self.assertEqual(code, 0)
        self.assertNotIn("apply-with-custom-resume", c.tools())

    def test_poll_stops_on_terminal_and_prints_changes(self):
        seq = iter([{"statusLabel": "Optimizing"}, {"statusLabel": "Optimizing"},
                    {"statusLabel": "Submitted", "isTerminal": True}])

        class C:
            def call(self, tool, args):
                assert tool == "get-application-status" and args == {"applicationId": "app_1"}
                return next(seq)

        import io
        from contextlib import redirect_stdout
        out, sleeps = io.StringIO(), []
        with redirect_stdout(out):
            st = submit_one.poll(C(), "app_1", every=60, timeout=3600, sleep=sleeps.append)
        self.assertTrue(st["isTerminal"])
        self.assertEqual(sleeps, [60, 60])
        self.assertEqual([l.split()[-1] for l in out.getvalue().splitlines()], ["Optimizing", "Submitted"])


if __name__ == "__main__":
    unittest.main()
