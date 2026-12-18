"""The application mailbox: the Gmail that Tsenta applies with, read, given reply drafts and sent replies for the
hourly follow-up routine (tools/cloud/followup-prompt.md). Sending goes only through PUT /v1/mail/send, which checks
the reply first (watcher/outmail.py: no identity documents or numbers, no pay figures, no free-mail recipients, a
daily cap).

Three variables turn it on: GMAIL_CLIENT_ID and GMAIL_CLIENT_SECRET (the same Google client as the alert email) and
GMAIL_APP_REFRESH_TOKEN, made on your computer by `tools/watcher/gmail_oauth.py --app-mailbox` with the scopes gmail.readonly
(read the mail a reply answers) and gmail.compose (save the draft).

Mail content passes through to the routine that asked for it and nowhere else: log lines carry the call and the HTTP
status only, never an address, subject, body or token.
"""
import base64
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage

log = logging.getLogger("watcher.appmail")
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://gmail.googleapis.com/gmail/v1/users/me"
VARS = ("GMAIL_CLIENT_ID", "GMAIL_CLIENT_SECRET", "GMAIL_APP_REFRESH_TOKEN")
INBOX_QUERY = "in:inbox newer_than:1d -from:me -category:promotions -category:social -category:forums"
MAX_BODY_CHARS = 20000


def configured(env):
    return all((env or {}).get(k) for k in VARS)


def _http(method, url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status, r.read()


class AppMailError(Exception):
    def __init__(self, status, what):
        super().__init__(f"{what}: HTTP {status}")
        self.status = status


def _headers(payload):
    return {h["name"].lower(): h["value"] for h in (payload or {}).get("headers", [])}


def _plain(payload):
    """The first text/plain part, decoded; the snippet stands in when a message has none."""
    if not payload:
        return ""
    if payload.get("mimeType") == "text/plain" and (payload.get("body") or {}).get("data"):
        return base64.urlsafe_b64decode(payload["body"]["data"] + "==").decode("utf-8", "replace")
    for part in payload.get("parts") or []:
        text = _plain(part)
        if text:
            return text
    return ""


def _summary(m, full=False):
    h = _headers(m.get("payload"))
    out = {"id": m.get("id"), "thread": m.get("threadId"), "from": h.get("from"), "to": h.get("to"), "cc": h.get("cc"),
           "subject": h.get("subject"), "date": h.get("date"), "labels": m.get("labelIds") or [],
           "snippet": m.get("snippet")}
    if full:
        out["text"] = (_plain(m.get("payload")) or m.get("snippet") or "")[:MAX_BODY_CHARS]
    return out


class AppMailbox:
    def __init__(self, env, http=None, clock=time.time):
        self.cid, self.secret, self.refresh = (env[k] for k in VARS)
        self.http, self.clock = http or _http, clock
        self.access, self.expires = None, 0.0

    def _token(self):
        if self.access and self.clock() < self.expires - 60:
            return self.access
        body = urllib.parse.urlencode({"client_id": self.cid, "client_secret": self.secret,
                                       "refresh_token": self.refresh, "grant_type": "refresh_token"}).encode()
        _, raw = self.http("POST", TOKEN_URL, body, {"Content-Type": "application/x-www-form-urlencoded"})
        d = json.loads(raw)
        self.access, self.expires = d["access_token"], self.clock() + float(d.get("expires_in", 3600))
        return self.access

    def _call(self, what, method, path, query=None, body=None):
        url = API + path + ("?" + urllib.parse.urlencode(query, doseq=True) if query else "")
        data = json.dumps(body).encode() if body is not None else None
        for attempt in (0, 1):
            try:
                headers = {"Authorization": f"Bearer {self._token()}"}
                if data is not None:
                    headers["Content-Type"] = "application/json"
                _, raw = self.http(method, url, data, headers)
                return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as e:
                if e.code == 401 and attempt == 0:
                    self.access = None
                    continue
                log.warning("app mailbox %s failed: HTTP %s", what, e.code)
                raise AppMailError(e.code, what) from None
            except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
                log.warning("app mailbox %s failed: %s", what, type(e).__name__)
                raise AppMailError(502, what) from None

    def threads(self, query=INBOX_QUERY, limit=50):
        """Threads matching the Gmail query, each with its latest message (headers and snippet, no body)."""
        res = self._call("list threads", "GET", "/threads", {"q": query, "maxResults": min(int(limit), 50)})
        out = []
        for t in res.get("threads") or []:
            th = self._call("read thread", "GET", f"/threads/{t['id']}",
                            {"format": "metadata", "metadataHeaders": ["From", "To", "Cc", "Subject", "Date"]})
            msgs = th.get("messages") or []
            if msgs:
                out.append({**_summary(msgs[-1]), "messages": len(msgs)})
        return {"threads": out}

    def thread(self, thread_id):
        th = self._call("read thread", "GET", f"/threads/{thread_id}", {"format": "full"})
        return {"thread": thread_id, "messages": [_summary(m, full=True) for m in th.get("messages") or []]}

    def drafts(self):
        """Thread ids that already hold a draft."""
        res = self._call("list drafts", "GET", "/drafts", {"maxResults": 100})
        return {"threads": sorted({(d.get("message") or {}).get("threadId") for d in res.get("drafts") or []} - {None})}

    def _reply_raw(self, reply_to, to, subject, body, cc=None):
        orig = self._call("read message", "GET", f"/messages/{reply_to}",
                          {"format": "metadata", "metadataHeaders": ["Message-ID", "References"]})
        h = _headers(orig.get("payload"))
        m = EmailMessage()
        m["To"] = to
        if cc:
            m["Cc"] = cc
        m["Subject"] = subject
        if h.get("message-id"):
            m["In-Reply-To"] = h["message-id"]
            m["References"] = (h.get("references", "") + " " + h["message-id"]).strip()
        m.set_content(body)
        return base64.urlsafe_b64encode(m.as_bytes()).decode(), orig.get("threadId")

    def create_draft(self, reply_to, to, subject, body, cc=None):
        """A reply draft in the thread of message `reply_to`. Returns the draft id. Saving is all it does."""
        raw, thread = self._reply_raw(reply_to, to, subject, body, cc)
        res = self._call("save draft", "POST", "/drafts", body={"message": {"raw": raw, "threadId": thread}})
        log.info("app mailbox draft saved")
        return {"draft": res.get("id"), "thread": thread}

    def send(self, reply_to, to, subject, body, cc=None):
        """Send a reply in the thread of message `reply_to`. Only PUT /v1/mail/send calls this, after
        outmail.validate_send. Returns the sent message id."""
        raw, thread = self._reply_raw(reply_to, to, subject, body, cc)
        res = self._call("send reply", "POST", "/messages/send", body={"raw": raw, "threadId": thread})
        log.info("app mailbox reply sent")
        return {"sent": res.get("id"), "thread": thread}


def validate_draft(d):
    """(fields, None) or (None, why) for a POST /v1/appmail/drafts body."""
    if not isinstance(d, dict):
        return None, "body must be a JSON object"
    for k in ("reply_to", "to", "subject", "body"):
        if not isinstance(d.get(k), str) or not d[k].strip():
            return None, f"{k} is required"
    if d.get("cc") is not None and not isinstance(d["cc"], str):
        return None, "cc must be a string"
    if len(d["body"]) > 10000:
        return None, "body is too long"
    if any(c in d[k] for k in ("to", "subject") for c in "\r\n") or (d.get("cc") and any(c in d["cc"] for c in "\r\n")):
        return None, "headers can't hold line breaks"
    return {k: d.get(k) for k in ("reply_to", "to", "subject", "body", "cc")}, None
