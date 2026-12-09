import json
import os
import stat
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import parse_qs

from tests.watcher.fakeserver import FakeServer, js
from watcher.tsenta import TokenStore, TsentaClient, TsentaError


def make_store(expires_in=3600, access="A1", refresh="R1"):
    d = tempfile.mkdtemp()
    s = TokenStore(Path(d) / "tsenta.json")
    s.save({"access_token": access, "refresh_token": refresh, "client_id": "C1", "expires_at": time.time() + expires_in})
    return s


def token_route(new_refresh=None):
    def fn(h, body):
        resp = {"access_token": "A2", "token_type": "Bearer", "expires_in": 3600, "scope": "x"}
        resp["refresh_token"] = new_refresh or parse_qs(body.decode())["refresh_token"][0]
        return js(200, resp)
    return fn


def ok_tool(h, body):
    return js(200, {"tool": "get-profile-status", "ok": True, "result": {"auth": h.headers.get("Authorization")}})


class TsentaClientTest(unittest.TestCase):
    def test_bearer_header_sent(self):
        with FakeServer({("POST", "/api/v1/agent/tools/get-profile-status"): ok_tool}) as srv:
            out = TsentaClient(make_store(), base_url=srv.url).call("get-profile-status")
        self.assertEqual(out, {"auth": "Bearer A1"})

    def test_refresh_when_expiring(self):
        routes = {("POST", "/oauth/token"): token_route(), ("POST", "/api/v1/agent/tools/get-profile-status"): ok_tool}
        with FakeServer(routes) as srv:
            out = TsentaClient(make_store(expires_in=30), base_url=srv.url).call("get-profile-status")
            first = srv.requests[0]
        self.assertEqual(first["path"], "/oauth/token")
        form = parse_qs(first["body"].decode())
        self.assertEqual(form["grant_type"], ["refresh_token"])
        self.assertEqual(form["refresh_token"], ["R1"])
        self.assertEqual(form["client_id"], ["C1"])
        self.assertEqual(out, {"auth": "Bearer A2"})

    def test_refresh_rotation_saved(self):
        store = make_store(expires_in=30)
        seen = {}

        def tool(h, body):
            seen["refresh_at_call"] = json.loads(store.path.read_text())["refresh_token"]
            return ok_tool(h, body)

        routes = {("POST", "/oauth/token"): token_route(new_refresh="R2"), ("POST", "/api/v1/agent/tools/get-profile-status"): tool}
        with FakeServer(routes) as srv:
            TsentaClient(store, base_url=srv.url).call("get-profile-status")
        self.assertEqual(seen["refresh_at_call"], "R2")
        self.assertEqual(store.load()["refresh_token"], "R2")

    def test_401_refreshes_once_then_retries(self):
        calls = {"n": 0}

        def tool(h, body):
            calls["n"] += 1
            if calls["n"] == 1:
                return js(401, {"error": "invalid_token", "error_description": "expired"})
            return ok_tool(h, body)

        routes = {("POST", "/oauth/token"): token_route(), ("POST", "/api/v1/agent/tools/get-profile-status"): tool}
        with FakeServer(routes) as srv:
            out = TsentaClient(make_store(), base_url=srv.url).call("get-profile-status")
            refreshes = [r for r in srv.requests if r["path"] == "/oauth/token"]
        self.assertEqual(out, {"auth": "Bearer A2"})
        self.assertEqual(len(refreshes), 1)

    def test_second_401_raises(self):
        routes = {("POST", "/oauth/token"): token_route(),
                  ("POST", "/api/v1/agent/tools/get-profile-status"): lambda h, b: js(401, {"error": "invalid_token"})}
        with FakeServer(routes) as srv:
            with self.assertRaises(TsentaError) as cm:
                TsentaClient(make_store(), base_url=srv.url).call("get-profile-status")
            refreshes = [r for r in srv.requests if r["path"] == "/oauth/token"]
        self.assertEqual(cm.exception.status, 401)
        self.assertEqual(len(refreshes), 1)

    def test_tool_error_raises_with_message_in_body(self):
        routes = {("POST", "/api/v1/agent/tools/apply-with-custom-resume"):
                  lambda h, b: js(422, {"ok": False, "error": "tool_error", "message": "already applied to this job"})}
        with FakeServer(routes) as srv:
            with self.assertRaises(TsentaError) as cm:
                TsentaClient(make_store(), base_url=srv.url).call("apply-with-custom-resume", {"url": "u"})
        self.assertEqual(cm.exception.status, 422)
        self.assertIn("already applied", cm.exception.body)

    def test_store_mode_0600(self):
        store = make_store()
        self.assertEqual(stat.S_IMODE(os.stat(store.path).st_mode), 0o600)

    def test_list_tools_returns_names(self):
        routes = {("GET", "/api/v1/agent/tools"): lambda h, b: js(200, {"tools": [
            {"name": "a", "description": "da", "input_schema": {}}, {"name": "b", "description": "db", "input_schema": {}}]})}
        with FakeServer(routes) as srv:
            tools = TsentaClient(make_store(), base_url=srv.url).list_tools()
        self.assertEqual([t["name"] for t in tools], ["a", "b"])
        self.assertEqual(tools[0]["description"], "da")

    def test_call_mcp_initializes_then_calls(self):
        def mcp(h, body):
            msg = json.loads(body)
            if msg.get("method") == "initialize":
                return js(200, {"jsonrpc": "2.0", "id": msg["id"], "result": {"protocolVersion": "2025-06-18"}},
                          {"Mcp-Session-Id": "S1"})
            if "id" not in msg:
                return 202, {}, b""
            assert h.headers.get("Mcp-Session-Id") == "S1"
            return js(200, {"jsonrpc": "2.0", "id": msg["id"],
                            "result": {"content": [{"type": "text", "text": "{\"balance\": 412}"}]}})

        with FakeServer({("POST", "/api/v1/mcp"): mcp}) as srv:
            out = TsentaClient(make_store(), base_url=srv.url).call_mcp("get-application-balance", {})
        self.assertEqual(out, {"balance": 412})

    def test_list_tools_mcp(self):
        def mcp(h, body):
            msg = json.loads(body)
            if msg.get("method") == "initialize":
                return js(200, {"jsonrpc": "2.0", "id": msg["id"], "result": {}}, {"Mcp-Session-Id": "S1"})
            if "id" not in msg:
                return 202, {}, b""
            return js(200, {"jsonrpc": "2.0", "id": msg["id"], "result": {"tools": [{"name": "apply-with-custom-resume"}]}})

        with FakeServer({("POST", "/api/v1/mcp"): mcp}) as srv:
            names = [t["name"] for t in TsentaClient(make_store(), base_url=srv.url).list_tools_mcp()]
        self.assertEqual(names, ["apply-with-custom-resume"])


if __name__ == "__main__":
    unittest.main()
