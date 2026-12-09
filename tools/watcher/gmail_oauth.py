#!/usr/bin/env python3
"""One-time Gmail sign-in for the watcher's email alerts. Run it on your own computer.

Usage: python3 tools/watcher/gmail_oauth.py ~/Downloads/client_secret_XXXX.json [--railway]
       python3 tools/watcher/gmail_oauth.py --app-mailbox [--railway]

The JSON is the "Desktop app" OAuth client you download from Google Cloud (Gmail API enabled, consent screen
published "In production" so the token doesn't expire after 7 days). The browser opens; sign in with the Gmail
the alerts should come from and go to, and allow "Send email on your behalf" (scope gmail.send, nothing else).

Saves GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET and GMAIL_REFRESH_TOKEN to ~/.config/job-watcher/gmail.env (mode 600).
With --railway it also sets them, plus ALERT_EMAIL when you type it, on the watcher service with the Railway CLI.
With --app-mailbox it signs in the application mailbox instead (the Gmail Tsenta applies with): it reuses the client
saved in gmail.env, asks for gmail.readonly and gmail.compose (read job mail, save reply drafts; never send), saves
GMAIL_APP_REFRESH_TOKEN to ~/.config/job-watcher/gmail-app.env, and with --railway sets that one variable.
Pick the application mailbox's account in the browser, not the alert account. Google shows "Google hasn't verified this
app" for these scopes: choose Advanced, then Go to job watcher.
Never prints a secret.
"""
import http.server
import json
import os
import secrets
import subprocess
import sys
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/gmail.send"
APP_SCOPE = "https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/gmail.compose"
OUT = Path.home() / ".config" / "job-watcher" / "gmail.env"
APP_OUT = Path.home() / ".config" / "job-watcher" / "gmail-app.env"
# --railway uses the Railway CLI's linked project; RAILWAY_SERVICE and RAILWAY_ENVIRONMENT pick another service.
SERVICE, ENVIRONMENT = os.environ.get("RAILWAY_SERVICE"), os.environ.get("RAILWAY_ENVIRONMENT")


def _railway_args():
    args = ["railway", "variables"]
    if SERVICE:
        args += ["--service", SERVICE]
    if ENVIRONMENT:
        args += ["--environment", ENVIRONMENT]
    return args


def read_client(path):
    d = json.loads(Path(path).expanduser().read_text())
    c = d.get("installed") or d.get("web") or {}
    if not c.get("client_id") or not c.get("client_secret"):
        sys.exit("That file has no client_id/client_secret. Download the Desktop app OAuth client JSON.")
    return c["client_id"], c["client_secret"]


def saved_client(path=OUT):
    vals = dict(line.strip().split("=", 1) for line in path.read_text().splitlines() if "=" in line) if path.exists() else {}
    if not vals.get("GMAIL_CLIENT_ID") or not vals.get("GMAIL_CLIENT_SECRET"):
        sys.exit(f"No saved client in {path}. Run the alert sign-in first, with the client JSON.")
    return vals["GMAIL_CLIENT_ID"], vals["GMAIL_CLIENT_SECRET"]


def get_code(client_id, scope=SCOPE):
    state, box = secrets.token_urlsafe(16), {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            ok = q.get("state", [""])[0] == state and "code" in q
            if ok:
                box["code"] = q["code"][0]
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Done. You can close this tab." if ok else b"Sign-in failed. Run the script again.")

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    redirect = f"http://127.0.0.1:{srv.server_address[1]}"
    url = AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": client_id, "redirect_uri": redirect, "response_type": "code", "scope": scope,
        "access_type": "offline", "prompt": "consent", "state": state})
    print("Opening the browser to sign in. If it doesn't open, paste this link:\n" + url)
    webbrowser.open(url)
    while "code" not in box:
        srv.handle_request()
    return box["code"], redirect


def exchange(client_id, client_secret, code, redirect):
    body = urllib.parse.urlencode({"client_id": client_id, "client_secret": client_secret, "code": code,
                                   "redirect_uri": redirect, "grant_type": "authorization_code"}).encode()
    with urllib.request.urlopen(urllib.request.Request(TOKEN_URL, data=body, method="POST")) as r:
        d = json.loads(r.read())
    if "refresh_token" not in d:
        sys.exit("Google sent no refresh token. Remove the app's access at myaccount.google.com/permissions and retry.")
    return d["refresh_token"]


def _write(path, values):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.writelines(f"{k}={v}\n" for k, v in values.items())
    print(f"Saved {', '.join(values)} to {path}")


def _railway(values):
    args = _railway_args()
    for k, v in values.items():
        args += ["--set", f"{k}={v}"]
    r = subprocess.run(args, capture_output=True, text=True)
    print(f"Railway: set {', '.join(values)}" if r.returncode == 0 else
          "Railway CLI failed (is it installed, signed in and linked to your watcher's project?). "
          "Set the variables in the dashboard from the file above.")


def app_mailbox(argv):
    cid, secret = saved_client()
    print("Sign in with the Gmail Tsenta applies with (the application mailbox), not the alert account.")
    code, redirect = get_code(cid, APP_SCOPE)
    values = {"GMAIL_APP_REFRESH_TOKEN": exchange(cid, secret, code, redirect)}
    _write(APP_OUT, values)
    if "--railway" in argv:
        _railway(values)
    else:
        print("Next: set GMAIL_APP_REFRESH_TOKEN on your watcher's host.")


def main(argv):
    if argv and argv[0] == "--app-mailbox":
        return app_mailbox(argv[1:])
    if not argv or argv[0].startswith("-"):
        sys.exit(__doc__)
    cid, secret = read_client(argv[0])
    code, redirect = get_code(cid)
    values = {"GMAIL_CLIENT_ID": cid, "GMAIL_CLIENT_SECRET": secret, "GMAIL_REFRESH_TOKEN": exchange(cid, secret, code, redirect)}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(OUT, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.writelines(f"{k}={v}\n" for k, v in values.items())
    print(f"Saved {', '.join(values)} to {OUT}")
    if "--railway" in argv:
        email = input("Gmail address the alerts go to (ALERT_EMAIL): ").strip()
        if email:
            values["ALERT_EMAIL"] = email
        args = _railway_args()
        for k, v in values.items():
            args += ["--set", f"{k}={v}"]
        r = subprocess.run(args, capture_output=True, text=True)
        print(f"Railway: set {', '.join(values)}" if r.returncode == 0 else
              "Railway CLI failed (is it installed, signed in and linked to your watcher's project?). "
              "Set the variables in the dashboard from the file above.")
    else:
        print("Next: set these three and ALERT_EMAIL on your watcher's host.")


if __name__ == "__main__":
    main(sys.argv[1:])
