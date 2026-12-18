"""Helper for the hourly follow-up routine (tools/cloud/followup-prompt.md), run inside its cloud session.

  python3 tools/cloud/followups.py handled            prints {"handled": {thread id: [message ids]}}, or exits 1
  python3 tools/cloud/followups.py report < items.json  checks {"items": [...]} locally, PUTs it, prints the counts

The application mailbox (the Gmail Tsenta applies with, watcher/appmail.py), through the watcher; each exits 3 when
the watcher says it isn't set up:
  python3 tools/cloud/followups.py app-threads          the inbox's last day: each thread's latest message, no body
  python3 tools/cloud/followups.py app-thread <id>      one thread with each message's plain text
  python3 tools/cloud/followups.py app-drafts           {"threads": [thread ids that already hold a draft]}
  python3 tools/cloud/followups.py app-draft < d.json   saves a reply draft: {"reply_to", "to", "cc", "subject", "body"}

Sending a reply to a real hiring company, from either mailbox:
  python3 tools/cloud/followups.py send < s.json  {"mailbox": "main"|"app", "thread", "reply_to", "to", "cc", "subject", "body"}
The watcher checks the reply first (watcher/outmail.py) and answers 400 naming the rule it broke (identity documents
or numbers, a long number, a pay figure, a free-mail recipient), 409 for a thread answered in the last 12 hours, 429
once the day's cap is used. send exits 0 when sent, 2 when refused (leave a draft instead), 1 when unreachable.

It sends no Authorization header: the environment's network secret adds the batch token to requests for the watcher
host after they leave the VM, so the session never sees it. handled and report print ids and counts only; the app-* commands print the mail they read.
"""
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from watcher.appmail import validate_draft  # noqa: E402
from watcher.outmail import validate_send  # noqa: E402
from watcher.followups import validate  # noqa: E402

BASE = os.environ.get("WATCHER_URL", "").rstrip("/")  # your watcher's address, set by the setup skill


def call(method, path, body=None, opener=urllib.request.urlopen):
    headers = {"Content-Type": "application/json"} if body is not None else {}
    if os.environ.get("BATCH_API_TOKEN"):  # outside a claude.ai routine, which adds the token itself
        headers["Authorization"] = "Bearer " + os.environ["BATCH_API_TOKEN"]
    req = urllib.request.Request(BASE + path, data=body, method=method, headers=headers)
    with opener(req, timeout=60) as r:
        data = r.read()
    return json.loads(data) if data else None


def _why(e):
    return f"HTTP {e.code}" if isinstance(e, urllib.error.HTTPError) else type(e).__name__


def main(argv, stdin=sys.stdin, out=sys.stdout, err=sys.stderr, call=call):
    if argv == ["handled"]:
        try:
            res = call("GET", "/v1/followups")
        except (urllib.error.URLError, OSError, ValueError) as e:
            print(f"handled: watcher unavailable ({_why(e)})", file=err)
            return 1
        json.dump(res, out)
        out.write("\n")
        return 0
    if argv == ["report"]:
        try:
            payload = json.load(stdin)
        except ValueError:
            print("report: stdin is not JSON", file=err)
            return 2
        items, why = validate(payload)
        if items is None:
            print(f"report: {why}", file=err)
            return 2
        try:
            res = call("PUT", "/v1/followups", json.dumps(payload).encode())
        except (urllib.error.URLError, OSError, ValueError) as e:
            print(f"report: watcher unavailable ({_why(e)})", file=err)
            return 1
        print(f"recorded {res['recorded']}, pushed {res['pushed']}, pending {res['pending']}", file=out)
        return 0
    if argv == ["send"]:
        try:
            fields, why = validate_send(json.load(stdin))
        except ValueError:
            fields, why = None, "stdin is not JSON"
        if fields is None:
            print(f"send: refused: {why}", file=err)
            return 2
        try:
            res = call("PUT", "/v1/mail/send", json.dumps(fields).encode())
        except urllib.error.HTTPError as e:
            why = e.read().decode(errors="replace")[:200] if e.code in (400, 409, 429, 503) else ""
            print(f"send: refused ({_why(e)}{': ' + why if why else ''})", file=err)
            return 2 if e.code in (400, 409, 429, 503) else 1
        except (urllib.error.URLError, OSError, ValueError) as e:
            print(f"send: watcher unavailable ({_why(e)})", file=err)
            return 1
        print("sent", file=out)
        return 0
    app = {"app-threads": ("GET", "/v1/appmail/threads"), "app-drafts": ("GET", "/v1/appmail/drafts")}
    if len(argv) == 1 and argv[0] in app or (len(argv) == 2 and argv[0] == "app-thread") or argv == ["app-draft"]:
        body = None
        if argv[0] == "app-thread":
            if not argv[1].isalnum():
                print("app-thread: bad thread id", file=err)
                return 2
            method, path = "GET", f"/v1/appmail/threads/{argv[1]}"
        elif argv[0] == "app-draft":
            try:
                fields, why = validate_draft(json.load(stdin))
            except ValueError:
                fields, why = None, "stdin is not JSON"
            if fields is None:
                print(f"app-draft: {why}", file=err)
                return 2
            method, path, body = "PUT", "/v1/appmail/drafts", json.dumps(fields).encode()
        else:
            method, path = app[argv[0]]
        try:
            res = call(method, path, body)
        except urllib.error.HTTPError as e:
            print(f"{argv[0]}: {'not set up' if e.code == 503 else _why(e)}", file=err)
            return 3 if e.code == 503 else 1
        except (urllib.error.URLError, OSError, ValueError) as e:
            print(f"{argv[0]}: watcher unavailable ({_why(e)})", file=err)
            return 1
        json.dump(res, out)
        out.write("\n")
        return 0
    print("usage: followups.py handled | report < items.json | send < reply.json | app-threads | app-thread <id> | app-drafts | "
          "app-draft < draft.json", file=err)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
