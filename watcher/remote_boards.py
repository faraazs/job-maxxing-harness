"""Remote job boards with public feeds, read for the company boards they link to.

Once the pool has been swept, the watcher needs new companies. Remote boards (Remotive, Himalayas, Remote OK, Jobicy, We Work Remotely) list remote jobs at companies
the pool may not have. A job whose title passes precheck and whose link (or text) points at a Greenhouse, Ashby, Lever
or Workable posting puts that board on the active list, exactly like a Tsenta-feed job (watcher/feeds.py), and the
poller judges its postings with the full listing. Nothing here queues or sends a job.

Each source is read at most every remote_every_s, one request per source, and a failing source doesn't stop the rest.
Parsing is lenient: a field a source drops or renames just finds fewer links, and the counts in /v1/status
(feeds.remote) show it.
"""
import json
import logging
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter

from watcher import feeds
from watcher.rules import precheck

log = logging.getLogger("watcher.remote_boards")
UA = "personal-job-watcher/1.0 (one request per source every few hours)"
_ATS_LINK = re.compile(r"https?://(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/[^\s\"'<>)]+"
                       r"|https?://jobs\.ashbyhq\.com/[^\s\"'<>)]+|https?://jobs\.lever\.co/[^\s\"'<>)]+"
                       r"|https?://apply\.workable\.com/[^\s\"'<>)]+", re.I)


def _get(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json, application/rss+xml, */*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def _s(v):
    if isinstance(v, list):
        return ", ".join(str(x) for x in v if x)
    return str(v) if v is not None else ""


def _job(title, location, company, urls, text):
    return {"title": _s(title).strip(), "location": _s(location).strip() or "Remote", "company": _s(company).strip(),
            "urls": [u for u in urls if isinstance(u, str) and u], "text": _s(text)}


def parse_remotive(body):
    return [_job(j.get("title"), j.get("candidate_required_location"), j.get("company_name"), [j.get("url")],
                 j.get("description")) for j in (json.loads(body).get("jobs") or []) if isinstance(j, dict)]


def parse_himalayas(body):
    d = json.loads(body)
    return [_job(j.get("title"), j.get("locationRestrictions") or j.get("location"), j.get("companyName"),
                 [j.get("applicationLink"), j.get("guid"), j.get("url")], j.get("description") or j.get("excerpt"))
            for j in (d.get("jobs") or []) if isinstance(j, dict)]


def parse_remoteok(body):
    d = json.loads(body)
    return [_job(j.get("position"), j.get("location"), j.get("company"), [j.get("apply_url"), j.get("url")],
                 j.get("description")) for j in (d if isinstance(d, list) else []) if isinstance(j, dict) and j.get("position")]


def parse_jobicy(body):
    return [_job(j.get("jobTitle"), j.get("jobGeo"), j.get("companyName"), [j.get("url")],
                 j.get("jobDescription") or j.get("jobExcerpt")) for j in (json.loads(body).get("jobs") or []) if isinstance(j, dict)]


def parse_rss(body):
    """We Work Remotely: one <item> per job, title "Company: Title", region in <region>."""
    out = []
    for item in ET.fromstring(body).iter("item"):
        t = item.findtext("title") or ""
        company, _, title = t.partition(": ")
        out.append(_job(title or t, item.findtext("region"), company if title else "", [item.findtext("link")],
                        item.findtext("description")))
    return out


PARSERS = {"remotive": parse_remotive, "himalayas": parse_himalayas, "remoteok": parse_remoteok, "jobicy": parse_jobicy,
           "rss": parse_rss}


def links(job):
    """Pollable boards a job points at: its own links first, then any ATS link in its text."""
    out = []
    for u in job["urls"] + _ATS_LINK.findall(job["text"] or ""):
        b = feeds.board_from_url(u)
        if b and b not in out:
            out.append(b)
    return out


def read_source(conn, now, cfg, flags, src, stats, get=_get):
    """One source: fetch, parse, and activate the boards of jobs that pass precheck."""
    body = get(src["url"])
    jobs = PARSERS[src["kind"]](body)
    stats[f"{src['name']}:read"] += len(jobs)
    for j in jobs:
        if not j["title"] or feeds._reach_company(j["company"], cfg):
            stats["skipped"] += 1
            continue
        if not precheck(j["title"], j["location"], "Remote", cfg, flags):
            stats["filtered"] += 1
            continue
        found = links(j)
        if not found:
            stats["no_board_link"] += 1
            continue
        for b in found:
            stats["on_board"] += 1
            added = feeds.discover_board(conn, b, now)
            stats["boards_added"] += added
            stats[f"{src['name']}:boards_added"] += added


def run(conn, now, cfg, flags, feed_cfg, get=_get):
    """Never raises. Reads every configured source once when due, and records the counts as feed source 'remote'."""
    if not feed_cfg.get("remote_enabled") or not feeds.due(conn, "remote", now, int(feed_cfg.get("remote_every_s", 21600))):
        return None
    stats, errors = Counter(), []
    for src in feed_cfg.get("remote_sources") or []:
        if src.get("kind") not in PARSERS or not src.get("url") or not src.get("name"):
            continue
        try:
            read_source(conn, now, cfg, flags, src, stats, get=get)
        except (urllib.error.URLError, OSError, ValueError, ET.ParseError) as e:
            feeds.db_rollback(conn)
            stats[f"{src['name']}:error"] += 1
            errors.append(f"{src['name']}: {type(e).__name__}: {e}"[:120])
        except Exception as e:  # a parser surprise must not stop the other sources
            feeds.db_rollback(conn)
            log.exception("remote source %s failed", src.get("name"))
            stats[f"{src['name']}:error"] += 1
            errors.append(f"{src['name']}: {type(e).__name__}"[:120])
    feeds.record(conn, "remote", now, stats, ok=not errors, error="; ".join(errors) or None, tz=cfg.tz)
    log.info("remote boards: %s", dict(stats))
    return stats
