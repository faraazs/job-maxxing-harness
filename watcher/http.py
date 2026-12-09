"""Polite JSON fetching: one request per second per host, an honest user agent, backoff on 429/403/503."""
import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

log = logging.getLogger("watcher.http")
UA = "personal-job-watcher/1.0"
RETRY = {429, 403, 503}


class HostLimiter:
    def __init__(self, min_interval=1.0, clock=time.monotonic, sleep=time.sleep):
        self.min_interval, self.clock, self.sleep = min_interval, clock, sleep
        self._last = {}
        self._locks = {}
        self._guard = threading.Lock()

    def wait(self, host):
        with self._guard:
            lock = self._locks.setdefault(host, threading.Lock())
        with lock:
            last = self._last.get(host)
            if last is not None:
                delay = last + self.min_interval - self.clock()
                if delay > 0:
                    self.sleep(delay)
            self._last[host] = self.clock()


def get_json(url, limiter, timeout=30, sleep=time.sleep):
    host = urllib.parse.urlsplit(url).netloc
    status = -1
    for attempt in range(1, 4):
        limiter.wait(host)
        log.debug("GET %s", url)
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            status = e.code
            if status not in RETRY:
                return status, None
        except ValueError:
            return -3, None  # bad JSON: the board's problem, not the host's
        except OSError:
            return -1, None
        if attempt < 3:
            sleep(10 * attempt)
    return status, None
