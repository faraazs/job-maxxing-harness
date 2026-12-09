import json
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from threading import Thread

from watcher import db
from watcher.api import make_server

FULL, BATCH = "full-token", "batch-token"


class BatchAuthTest(unittest.TestCase):
    def start(self, batch_token=BATCH):
        self.tmp = tempfile.TemporaryDirectory()
        path = Path(self.tmp.name) / "w.db"
        conn = db.connect(str(path))
        db.init_schema(conn)
        conn.close()
        self.srv = make_server(str(path), FULL, 0, batch_token=batch_token)
        Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def call(self, method, path, token=None, body=None):
        req = urllib.request.Request(self.base + path, data=body, method=method)
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_batch_token_opens_ping(self):
        self.start()
        self.assertEqual(self.call("GET", "/v1/batches/ping", BATCH)[0], 204)

    def test_batch_token_cannot_read_status(self):
        self.start()
        self.assertEqual(self.call("GET", "/v1/status", BATCH)[0], 401)

    def test_full_token_opens_ping(self):
        self.start()
        self.assertEqual(self.call("GET", "/v1/batches/ping", FULL)[0], 204)

    def test_no_token_401(self):
        self.start()
        self.assertEqual(self.call("GET", "/v1/batches/ping")[0], 401)
        self.assertEqual(self.call("PUT", "/v1/batches/ping", body=b"x")[0], 401)

    def test_ping_put_counts_bytes(self):
        self.start()
        code, body = self.call("PUT", "/v1/batches/ping", BATCH, b"\0" * 1048576)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body), {"bytes": 1048576})

    def test_put_over_cap_413(self):
        # Headers only: the server must refuse on Content-Length alone, without reading the body.
        import http.client
        self.start()
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=5)
        c.putrequest("PUT", "/v1/batches/ping")
        c.putheader("Authorization", f"Bearer {BATCH}")
        c.putheader("Content-Length", str(5 * 1048576 + 1))
        c.endheaders()
        self.assertEqual(c.getresponse().status, 413)
        c.close()

    def test_no_batch_token_configured_rejects_batch_token(self):
        self.start(batch_token=None)
        self.assertEqual(self.call("GET", "/v1/batches/ping", BATCH)[0], 401)
        self.assertEqual(self.call("GET", "/v1/batches/ping", "")[0], 401)


if __name__ == "__main__":
    unittest.main()
