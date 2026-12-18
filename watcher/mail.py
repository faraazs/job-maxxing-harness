"""Email alerts through the Gmail API, sent from and to the user's own Gmail.

Many hosts block outbound SMTP, so this uses Gmail's HTTPS API with an OAuth refresh token
(scope gmail.send only). Four variables turn it on: GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET, GMAIL_REFRESH_TOKEN and
ALERT_EMAIL (the address it sends from and to). `tools/watcher/gmail_oauth.py` makes the refresh token on your computer.

Messages carry only company, title, location, status and a link, as the phone pushes did: never personal data.
Nothing here logs a token, the address or an exception's text.
"""
import base64
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage

log = logging.getLogger("watcher.mail")
TOKEN_URL = "https://oauth2.googleapis.com/token"
SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
VARS = ("GMAIL_CLIENT_ID", "GMAIL_CLIENT_SECRET", "GMAIL_REFRESH_TOKEN", "ALERT_EMAIL")
SUBJECT_PREFIX = "Job watcher: "


def configured(env):
    return all((env or {}).get(k) for k in VARS)


def _http(url, data, headers):
    req = urllib.request.Request(url, data=data, method="POST", headers=headers)
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.status, r.read()


class Gmail:
    def __init__(self, env, http=None, clock=time.time):
        self.cid, self.secret, self.refresh, self.to = (env[k] for k in VARS)
        self.http, self.clock = http or _http, clock
        self.access, self.expires = None, 0.0

    def _token(self):
        if self.access and self.clock() < self.expires - 60:
            return self.access
        body = urllib.parse.urlencode({"client_id": self.cid, "client_secret": self.secret,
                                       "refresh_token": self.refresh, "grant_type": "refresh_token"}).encode()
        status, raw = self.http(TOKEN_URL, body, {"Content-Type": "application/x-www-form-urlencoded"})
        d = json.loads(raw)
        self.access, self.expires = d["access_token"], self.clock() + float(d.get("expires_in", 3600))
        return self.access

    def raw(self, subject, body):
        m = EmailMessage()
        m["From"] = m["To"] = self.to
        m["Subject"] = SUBJECT_PREFIX + subject
        m.set_content(body)
        return base64.urlsafe_b64encode(m.as_bytes()).decode()

    def _post(self, payload):
        data = json.dumps(payload).encode()
        for attempt in (0, 1):
            try:
                status, _ = self.http(SEND_URL, data, {"Authorization": f"Bearer {self._token()}",
                                                       "Content-Type": "application/json"})
                return 200 <= status < 300
            except urllib.error.HTTPError as e:
                if e.code == 401 and attempt == 0:
                    self.access = None  # a revoked or expired access token: refresh once and retry
                    continue
                raise

    def reply(self, thread, to, subject, body, cc=None):
        """A reply from the main Gmail to a recruiter, in Gmail thread `thread` (the follow-up routine, through
        PUT /v1/mail/send, which checks it first with outmail.validate_send). True once Gmail took it. Never raises.
        gmail.send can't read the message it answers, so there is no In-Reply-To: Gmail threads it by thread id and
        subject."""
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = self.to, to, subject
        if cc:
            m["Cc"] = cc
        m.set_content(body)
        try:
            return self._post({"raw": base64.urlsafe_b64encode(m.as_bytes()).decode(), "threadId": thread})
        except urllib.error.HTTPError as e:
            log.warning("reply failed: HTTP %s", e.code)
        except Exception as e:
            log.warning("reply failed: %s", type(e).__name__)
        return False

    def send(self, subject, body):
        """True once Gmail took the message. Never raises."""
        try:
            return self._post({"raw": self.raw(subject, body)})
        except urllib.error.HTTPError as e:
            log.warning("email failed: HTTP %s", e.code)
        except Exception as e:
            log.warning("email failed: %s", type(e).__name__)
        return False


URGENT = ("high", "max")


class Outbox:
    """Where every alert goes. With Gmail set up: high-priority alerts (reach list, interviews, action needed, replies
    sent) are emailed at once, and everything else, the per-send notes included, waits for one summary email every
    `every_s` seconds; with summary False (email_summary: false) everything else is
    dropped. Without Gmail, alerts go to ntfy as before (push(title, body, url, priority))."""

    def __init__(self, gmail=None, push=None, every_s=3 * 3600, clock=time.monotonic, summary=True):
        self.gmail, self.push, self.every_s, self.clock, self.summary = gmail, push, every_s, clock, summary
        self.items, self.last = [], clock()  # the first summary goes out one window after a start, not at once

    def alert(self, title, body, url=None, priority="default"):
        if self.gmail is None:
            return self.push(title, body, url, priority)
        if priority in URGENT:
            return self.gmail.send(title, body + (f"\n\n{url}" if url else ""))
        if self.summary:
            self.items.append((title, body, url))
        return True

    def now(self, title, body):
        """Send at once (the evening digest, the setup test)."""
        if self.gmail is None:
            return self.push(title, body, None, "default")
        return self.gmail.send(title, body)

    def flush(self):
        """Send the summary when one is due. Returns True when an email went out."""
        if self.gmail is None or not self.items or self.clock() - self.last < self.every_s:
            return False
        subject, text = summary(self.items)
        if self.gmail.send(subject, text):
            self.items, self.last = [], self.clock()
            return True
        self.last = self.clock() - self.every_s + 600  # Gmail refused: keep the notes and try again in 10 minutes
        return False


def summary(items):
    sent = [(t.removeprefix("Applied: "), b, u) for t, b, u in items if t.startswith("Applied: ")]
    other = [(t, b, u) for t, b, u in items if not t.startswith("Applied: ")]
    parts = []
    if sent:
        parts.append(f"{len(sent)} application{'s' if len(sent) != 1 else ''} sent")
    if other:
        parts.append(f"{len(other)} other update{'s' if len(other) != 1 else ''}")
    lines = []
    if other:
        lines.append("Updates")
        lines += [f"- {t}: {b}" + (f"\n  {u}" if u else "") for t, b, u in other]
        lines.append("")
    if sent:
        lines.append("Sent")
        lines += [f"- {c}: {b}" + (f"\n  {u}" if u else "") for c, b, u in sent]
    return ", ".join(parts), "\n".join(lines).strip() + "\n"
