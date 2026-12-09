#!/usr/bin/env python3
"""One-time Tsenta sign-in for the job watcher. You type your Tsenta email and the 6-digit code Tsenta emails you.

Usage: python3 tools/watcher/tsenta_login.py
Saves tokens to ~/.config/job-watcher/tsenta.json (mode 600). Never prints token values.
"""
import getpass
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from watcher.tsenta import BASE_URL, TokenStore, TsentaError, _request  # noqa: E402

DEFAULT_PATH = Path.home() / ".config" / "job-watcher" / "tsenta.json"


def _post(base_url, path, payload):
    status, _, body = _request("POST", base_url + path, json.dumps(payload).encode(),
                               {"Content-Type": "application/json", "Accept": "application/json"})
    if status != 200:
        raise TsentaError(status, body)
    return json.loads(body)


def login(email, read_code, store, base_url=BASE_URL):
    started = _post(base_url, "/api/v1/agent-signup/start", {"email": email, "agent_name": "Job watcher"})
    print(f"Code sent to {started.get('sent_to', 'your email')}.")
    code = read_code("Code from the email: ").strip()
    d = _post(base_url, "/api/v1/agent-signup/verify", {"signup_id": started["signup_id"], "code": code})
    store.save({"access_token": d["access_token"], "refresh_token": d["refresh_token"], "client_id": d["client_id"],
                "expires_at": time.time() + float(d.get("expires_in", 3600))})
    print(f"Signed in. Tokens saved to {store.path}")
    return d.get("account")


if __name__ == "__main__":
    email = input("Your Tsenta email: ").strip()
    account = login(email, getpass.getpass, TokenStore(DEFAULT_PATH))
    print(f"Account: {account if isinstance(account, str) else json.dumps(account)[:200]}")
