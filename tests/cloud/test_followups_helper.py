import io
import json
import unittest
import urllib.error

from tools.cloud import followups as helper


class Calls(list):
    def __init__(self, result=None, error=None):
        super().__init__()
        self.result, self.error = result, error

    def __call__(self, method, path, body=None):
        self.append((method, path, body))
        if self.error:
            raise self.error
        return self.result


def run(argv, call, stdin=""):
    out, err = io.StringIO(), io.StringIO()
    code = helper.main(argv, stdin=io.StringIO(stdin), out=out, err=err, call=call)
    return code, out.getvalue(), err.getvalue()


ITEMS = {"items": [{"thread": "t1aaaa", "message": "m1aaaa", "kind": "interview", "company": "Acme"},
                   {"thread": "t2aaaa", "message": "m2aaaa", "kind": "skip"}]}


class HelperTest(unittest.TestCase):
    def test_handled_prints_the_watchers_ids(self):
        calls = Calls({"handled": {"t1aaaa": ["m1aaaa"]}})
        code, out, _ = run(["handled"], calls)
        self.assertEqual((code, json.loads(out)), (0, {"handled": {"t1aaaa": ["m1aaaa"]}}))
        self.assertEqual(calls, [("GET", "/v1/followups", None)])

    def test_handled_says_unavailable_with_the_status_code_only(self):
        e = urllib.error.HTTPError("u", 401, "unauthorized", {}, io.BytesIO(b"body text"))
        code, out, err = run(["handled"], Calls(error=e))
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err.strip(), "handled: watcher unavailable (HTTP 401)")

    def test_report_puts_the_items_and_prints_counts_only(self):
        calls = Calls({"recorded": 2, "pushed": 1, "pending": 0})
        code, out, _ = run(["report"], calls, json.dumps(ITEMS))
        self.assertEqual((code, out.strip()), (0, "recorded 2, pushed 1, pending 0"))
        self.assertEqual(json.loads(calls[0][2]), ITEMS)
        self.assertEqual(calls[0][:2], ("PUT", "/v1/followups"))

    def test_report_checks_items_locally_before_sending(self):
        bad = {"items": [{"thread": "t1aaaa", "message": "m1aaaa", "kind": "interview", "company": "sam@example.test"}]}
        calls = Calls({})
        code, out, err = run(["report"], calls, json.dumps(bad))
        self.assertEqual((code, calls), (2, []))
        self.assertIn("items[0].company", err)
        self.assertNotIn("sam@", err + out)
        self.assertEqual(run(["report"], calls, "not json")[0], 2)

    def test_report_says_when_the_watcher_is_unreachable(self):
        code, _, err = run(["report"], Calls(error=urllib.error.URLError("no route")), json.dumps(ITEMS))
        self.assertEqual(code, 1)
        self.assertIn("watcher unavailable (URLError)", err)

    def test_requests_carry_no_authorization_header(self):
        seen = []

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b'{"handled": {}}'

        def opener(req, timeout):
            seen.append(req)
            return Resp()

        self.assertEqual(helper.call("GET", "/v1/followups", opener=opener), {"handled": {}})
        self.assertIsNone(seen[0].get_header("Authorization"))
        self.assertTrue(seen[0].full_url.endswith("/v1/followups"))

    def test_unknown_command_is_usage(self):
        self.assertEqual(run(["send"], Calls())[0], 2)


if __name__ == "__main__":
    unittest.main()


class HelperSendTest(unittest.TestCase):
    REPLY = {"mailbox": "app", "thread": "thr0001", "reply_to": "msg0002", "to": "sam@acme.test", "cc": None,
             "subject": "Re: Next steps", "body": "Thanks Sam, Tuesday works."}

    def test_send_puts_a_checked_reply(self):
        calls = Calls({"sent": "s1"})
        code, out, _ = run(["send"], calls, json.dumps(self.REPLY))
        self.assertEqual((code, out.strip(), calls[0][:2]), (0, "sent", ("PUT", "/v1/mail/send")))

    def test_send_refuses_identity_data_locally_and_says_why_on_a_watcher_refusal(self):
        calls = Calls()
        code, _, err = run(["send"], calls, json.dumps(dict(self.REPLY, body="My DOB is in March.")))
        self.assertEqual((code, calls), (2, []))
        self.assertIn("identity", err)
        e = urllib.error.HTTPError("u", 429, "x", {}, io.BytesIO(b"today's reply cap is used; leave a draft"))
        code, _, err = run(["send"], Calls(error=e), json.dumps(self.REPLY))
        self.assertEqual(code, 2)
        self.assertIn("cap", err)
