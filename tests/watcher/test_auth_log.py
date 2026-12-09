import http.client
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from threading import Thread

from watcher import db
from watcher.api import auth_shape, make_server

SECRET = "s3cr3t-value-0123456789abcdef"


def headers(*values):
    h = http.client.HTTPMessage()
    for v in values:
        h["Authorization"] = v
    return h


class AuthShapeTest(unittest.TestCase):
    def test_no_header_reads_absent(self):
        self.assertEqual(auth_shape(headers()), "auth=absent")

    def test_bearer_header_gives_scheme_and_length_only(self):
        out = auth_shape(headers(f"Bearer {SECRET}"))
        self.assertEqual(out, f"auth=present count=1 scheme=Bearer cred_len={len(SECRET)}")
        self.assertNotIn(SECRET, out)

    def test_a_bare_token_is_not_taken_for_a_scheme(self):
        out = auth_shape(headers(SECRET))
        self.assertEqual(out, f"auth=present count=1 scheme=none cred_len={len(SECRET)}")
        self.assertNotIn(SECRET, out)

    def test_a_doubled_prefix_shows_in_the_length(self):
        out = auth_shape(headers(f"Bearer Bearer {SECRET}"))
        self.assertEqual(out, f"auth=present count=1 scheme=Bearer cred_len={len('Bearer ') + len(SECRET)}")
        self.assertNotIn(SECRET, out)

    def test_two_headers_are_counted(self):
        self.assertIn("count=2", auth_shape(headers("Bearer a", "Bearer b")))


class AuthLogTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        path = Path(self.tmp.name) / "w.db"
        conn = db.connect(str(path))
        db.init_schema(conn)
        conn.close()
        self.srv = make_server(str(path), "right-token", 0)
        Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def test_a_401_logs_the_header_shape_without_the_value(self):
        req = urllib.request.Request(self.base + "/v1/status")
        req.add_header("Authorization", f"Bearer {SECRET}")
        with self.assertLogs("watcher.api", "WARNING") as cm:
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(req, timeout=5)
        self.assertEqual(e.exception.code, 401)
        line = "\n".join(cm.output)
        self.assertIn("401 GET /v1/status", line)
        self.assertIn(f"scheme=Bearer cred_len={len(SECRET)}", line)
        self.assertNotIn(SECRET, line)


if __name__ == "__main__":
    unittest.main()
