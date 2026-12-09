"""Push notifications through ntfy (JSON publishing, so any title works) or a chat webhook, and a healthchecks.io
dead-man ping. ALERT_WEBHOOK_URL (a Slack or Discord incoming webhook) takes the place of ntfy when it is set.

Messages carry only company, title, location, status and a link: never personal data.
"""
import json
import logging
import os
import time
import urllib.request

log = logging.getLogger("watcher.notify")
NTFY = "https://ntfy.sh/"
PRIORITY = {"min": 1, "low": 2, "default": 3, "high": 4, "max": 5}


def _post(url, data, headers):
    req = urllib.request.Request(url, data=data, method="POST", headers=headers)
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.status


def _headers(env=None):
    """JSON headers, plus the ntfy access token when NTFY_TOKEN is set. Without one, ntfy.sh counts anonymous
    publishes per IP, and a cloud host's egress IP is often shared with other services, so its quota can be gone before the
    watcher sends anything. With a token the quota is the account's own."""
    h = {"Content-Type": "application/json"}
    tok = (os.environ if env is None else env).get("NTFY_TOKEN")
    if tok:
        h["Authorization"] = f"Bearer {tok}"
    return h


def webhook_payload(hook, title, body, url=None):
    """Discord wants {"content"}; Slack and most others take {"text"}."""
    text = f"*{title}*\n{body}" + (f"\n{url}" if url else "")
    if "discord.com/" in hook or "discordapp.com/" in hook:
        return {"content": text.replace("*", "**", 2)[:1900]}
    return {"text": text}


def push(topic, title, body, url=None, priority="default", post=None, env=None):
    hook = (os.environ if env is None else env).get("ALERT_WEBHOOK_URL")
    if hook:
        try:
            status = (post or _post)(hook, json.dumps(webhook_payload(hook, title, body, url)).encode(),
                                     {"Content-Type": "application/json"})
            return 200 <= status < 300
        except Exception as e:  # never log the hook URL: it is a secret
            log.warning("webhook push failed: %s", type(e).__name__)
            return False
    if not topic:
        log.info("push skipped (no topic): %s", title)
        return False
    payload = {"topic": topic, "title": title, "message": body, "priority": PRIORITY.get(priority, 3)}
    if url:
        payload["click"] = url
    try:
        status = (post or _post)(NTFY, json.dumps(payload).encode(), _headers(env))
        return 200 <= status < 300
    except Exception as e:  # never let a notification failure stop polling
        log.warning("push failed: %s", e)
        return False


class Batcher:
    """Low-priority notes (one per send) collected into one push at most every `every_s` seconds, so a burst of
    sends can't use up ntfy's daily quota. The first
    note after a quiet spell goes out at the next flush; later ones wait for the next window."""

    SHOW = 8  # lines listed in one summary push

    def __init__(self, topic, every_s=3600, send=None, clock=time.monotonic):
        self.topic, self.every_s, self.clock = topic, every_s, clock
        self.send = send or (lambda t, b, u: push(topic, t, b, url=u, priority="low"))
        self.items, self.last = [], None

    def add(self, title, body, url=None):
        self.items.append((title, body, url))

    def flush(self):
        """Push what has collected, when the window allows. Returns True when a push was made."""
        if not self.items:
            return False
        now = self.clock()
        if self.last is not None and now - self.last < self.every_s:
            return False
        items, self.items, self.last = self.items, [], now
        if len(items) == 1:
            t, b, u = items[0]
            return self.send(t, b, u)
        sent = sum(1 for t, _, _ in items if t.startswith("Applied: "))
        title = f"{sent} applications sent" if sent == len(items) else f"{len(items)} updates ({sent} applications sent)"
        lines = [f"{t.removeprefix('Applied: ')}: {b}" for t, b, _ in items[:self.SHOW]]
        if len(items) > self.SHOW:
            lines.append(f"+{len(items) - self.SHOW} more")
        return self.send(title, "\n".join(lines), None)


EMAIL = None  # a mail.Gmail once main.run() finds the Gmail variables; reach alerts are then emailed at once


def reach_alert(p, topic, post=None):
    if EMAIL is not None and post is None:
        return EMAIL.send(f"Reach list: {p.company}", f"{p.title} — {p.location}\n\n{p.url}")
    return push(topic, f"Reach list: {p.company}", f"{p.title} — {p.location}", url=p.url, priority="high", post=post)


def ping(url):
    if not url:
        return
    try:
        urllib.request.urlopen(url, timeout=10).close()
    except Exception as e:
        log.warning("healthcheck ping failed: %s", e)
