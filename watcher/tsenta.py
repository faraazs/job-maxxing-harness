"""Client for Tsenta's agent HTTP API (https://tsenta.com/agents.md).

Tokens live in a 0600 JSON file: access_token, refresh_token, client_id, expires_at (epoch seconds).
The access token lasts an hour; the refresh token expires after 30 days without a refresh.
Never log or print token values.
"""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE_URL = "https://api.autojobs.me"
UA = "personal-job-watcher/1.0"
REFRESH_MARGIN_S = 60


class TsentaError(Exception):
    def __init__(self, status, body):
        super().__init__(f"Tsenta HTTP {status}: {body[:300]}")
        self.status = status
        self.body = body


class TokenStore:
    def __init__(self, path):
        self.path = Path(path)

    def load(self):
        return json.loads(self.path.read_text())

    def save(self, tokens):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(tokens, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)


def _request(method, url, data=None, headers=None, timeout=60):
    req = urllib.request.Request(url, data=data, method=method, headers={"User-Agent": UA, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read().decode("utf-8", "replace")


class TsentaClient:
    def __init__(self, store, base_url=BASE_URL):
        self.store = store
        self.base = base_url.rstrip("/")
        self._mcp_session = None
        self._mcp_id = 0

    # --- auth -------------------------------------------------------------
    def _refresh(self):
        t = self.store.load()
        form = urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": t["refresh_token"],
                                       "client_id": t["client_id"]}).encode()
        status, _, body = _request("POST", f"{self.base}/oauth/token", form,
                                   {"Content-Type": "application/x-www-form-urlencoded"})
        if status != 200:
            raise TsentaError(status, body)
        d = json.loads(body)
        t["access_token"] = d["access_token"]
        t["expires_at"] = time.time() + float(d.get("expires_in", 3600))
        if d.get("refresh_token"):
            t["refresh_token"] = d["refresh_token"]  # saved before any further call, in case it rotates
        self.store.save(t)
        return t["access_token"]

    def _access(self):
        t = self.store.load()
        if float(t.get("expires_at", 0)) - time.time() < REFRESH_MARGIN_S:
            return self._refresh()
        return t["access_token"]

    def _authed(self, method, path, payload=None, extra=None):
        data = None if payload is None else json.dumps(payload).encode()
        hdrs = {"Accept": "application/json", **({"Content-Type": "application/json"} if data is not None else {}),
                **(extra or {})}
        status, headers, body = _request(method, self.base + path, data, {**hdrs, "Authorization": f"Bearer {self._access()}"})
        if status == 401:
            token = self._refresh()
            status, headers, body = _request(method, self.base + path, data, {**hdrs, "Authorization": f"Bearer {token}"})
        return status, headers, body

    # --- HTTP tools ---------------------------------------------------------
    def call(self, tool, args=None):
        status, _, body = self._authed("POST", f"/api/v1/agent/tools/{tool}", args or {})
        if status != 200:
            raise TsentaError(status, body)
        d = json.loads(body)
        if not d.get("ok", True):
            raise TsentaError(status, body)
        return d.get("result")

    def list_tools(self):
        status, _, body = self._authed("GET", "/api/v1/agent/tools")
        if status != 200:
            raise TsentaError(status, body)
        return [{"name": t.get("name"), "description": t.get("description", ""), **t} for t in json.loads(body).get("tools", [])]

    # --- MCP fallback -------------------------------------------------------
    def _mcp(self, method, params=None, notify=False):
        msg = {"jsonrpc": "2.0", "method": method, **({"params": params} if params is not None else {})}
        if not notify:
            self._mcp_id += 1
            msg["id"] = self._mcp_id
        extra = {"Accept": "application/json, text/event-stream"}
        if self._mcp_session:
            extra["Mcp-Session-Id"] = self._mcp_session
        status, headers, body = self._authed("POST", "/api/v1/mcp", msg, extra)
        sid = {k.lower(): v for k, v in headers.items()}.get("mcp-session-id")
        if sid:
            self._mcp_session = sid
        if notify:
            return None
        if status != 200:
            raise TsentaError(status, body)
        if body.lstrip().startswith(("event:", "data:")):
            body = "\n".join(line[5:].strip() for line in body.splitlines() if line.startswith("data:"))
        d = json.loads(body)
        if "error" in d:
            raise TsentaError(status, json.dumps(d["error"]))
        return d["result"]

    def _mcp_init(self):
        if self._mcp_session is None:
            self._mcp("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                     "clientInfo": {"name": "personal-job-watcher", "version": "1.0"}})
            self._mcp("notifications/initialized", notify=True)

    def call_mcp(self, tool, args):
        self._mcp_init()
        res = self._mcp("tools/call", {"name": tool, "arguments": args})
        texts = [c.get("text", "") for c in res.get("content", []) if c.get("type") == "text"]
        try:
            return json.loads(texts[0]) if len(texts) == 1 else res
        except json.JSONDecodeError:
            return {"text": texts[0]}

    def list_tools_mcp(self):
        self._mcp_init()
        return self._mcp("tools/list").get("tools", [])
