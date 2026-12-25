import io
import json
import unittest
import urllib.error

from tools.cloud import discovery as helper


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


class DiscoveryHelperTest(unittest.TestCase):
    def test_board_from_job_and_board_links(self):
        cases = {
            "https://jobs.ashbyhq.com/Acme/0b6e8f2a-1111-2222-3333-444455556666": ("ashby", "Acme"),
            "https://jobs.ashbyhq.com/Acme": ("ashby", "Acme"),
            "https://job-boards.greenhouse.io/Beta": ("greenhouse", "beta"),
            "https://boards.greenhouse.io/beta/jobs/123": ("greenhouse", "beta"),
            "https://jobs.lever.co/gamma?team=x": ("lever", "gamma"),
            "https://apply.workable.com/delta/j/ABC123/": ("workable", "delta"),
            "https://apply.workable.com/delta/": ("workable", "delta"),
            "https://example.com/careers": None,
        }
        for url, want in cases.items():
            self.assertEqual(helper.board_of({"url": url}), want, url)

    def test_put_dedupes_and_sends_boards(self):
        calls = Calls({"added": 1, "already_active": 1, "invalid": 0})
        found = {"boards": [{"url": "https://jobs.ashbyhq.com/acme", "company": "Acme", "source": "funding", "size": "small"},
                            {"url": "https://jobs.ashbyhq.com/acme/0b6e8f2a-1111-2222-3333-444455556666"},
                            {"url": "https://jobs.lever.co/beta"}, {"url": "https://nope.example/jobs"}]}
        code, out, _ = run(["put"], calls, json.dumps(found))
        self.assertEqual(code, 0)
        res = json.loads(out)
        self.assertEqual((res["boards"], res["no_board_link"], res["added"]), (2, 1, 1))
        method, path, body = calls[0]
        self.assertEqual((method, path), ("PUT", "/v1/boards/discovered"))
        self.assertEqual(json.loads(body)["boards"][0],
                         {"ats": "ashby", "slug": "acme", "company": "Acme", "source": "funding", "size": "small"})

    def test_put_bad_json_and_unavailable(self):
        self.assertEqual(run(["put"], Calls(), "nope")[0], 2)
        e = urllib.error.HTTPError("u", 401, "unauthorized", {}, io.BytesIO(b"x"))
        code, _, err = run(["put"], Calls(error=e), json.dumps({"boards": [{"url": "https://jobs.lever.co/beta"}]}))
        self.assertEqual(code, 1)
        self.assertIn("HTTP 401", err)

    def test_targets_carry_the_local_time(self):
        t = json.loads(run(["targets"], Calls())[1])
        self.assertRegex(t["now"], r"^\d{4}-\d\d-\d\d \d\d:\d\d \S+ \w+day$")

    def test_known_and_status(self):
        calls = Calls({"total": 1, "boards": ["ashby/acme"], "added_24h": 1})
        self.assertEqual(json.loads(run(["known"], calls)[1]), {"total": 1, "boards": ["ashby/acme"]})
        self.assertNotIn("boards", json.loads(run(["status"], calls)[1]))


if __name__ == "__main__":
    unittest.main()
