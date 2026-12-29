import os
from dataclasses import dataclass
from pathlib import Path

import yaml

PACKAGE = Path(__file__).resolve().parent
ROOT = PACKAGE.parent
DEFAULT = PACKAGE / "config" / "watcher.yaml"


@dataclass
class Config:
    enabled_locations: list
    all_locations: list
    poll_priority_s: int
    poll_rest_s: int
    priority_cap_per_host: int
    ghost_skip: int
    cooldown_days: int
    company_max: int  # applications per company per cooldown_days, sent and in flight together
    blocklist: list
    reach: list
    digest_hour: int
    sweep_hour: int
    tz: str
    db_path: Path
    master_path: Path
    ntfy_topic: str | None
    healthcheck_url: str | None
    api_token: str | None
    batch_token: str | None = None
    batch_max: int = 6
    batch_min_gap_s: int = 600
    batch_expire_s: int = 2700
    tailor_daily_cap: int = 18
    backlog_daily_cap: int = 25
    cover_letter: str = "required_only"
    intro_messages: bool = False  # true: Wellfound jobs get our own "What interests you" answer (watcher/intro.py)
    applied_by_hand: tuple = ()  # {company, title} of jobs sent outside the watcher, never sent again
    submit_cap: int = 18
    submit_cap_start: int = 5
    submit_ramp_days: int = 3
    apply_max_age_days: int = 3  # only postings this new are tailored or sent
    small_max_age_days: int = 7  # the same for a small company's postings (watcher/size.py)
    feed_small_window: bool = False  # true: every Tsenta-feed (and LinkedIn) posting gets small_max_age_days
    wellfound_max_age_days: int = 7  # the same for a posting on Wellfound, where few jobs are under a week old
    send_budget: bool = True  # pace live sends: what's left of Tsenta's month over the days left in its cycle
    send_hours: tuple = (7, 19)  # local hours (tz) the day's share accrues over
    ready_pool: int = 3  # tailor only while fewer jobs than this wait to send (0: no pacing)
    fresh_reserve: int = 1  # send-window slots held back for a posting under fresh_minutes old
    fresh_minutes: int = 60
    email_every_s: int = 3 * 3600  # with Gmail alerts on: one summary email of sends and updates this often
    email_summary: bool = True  # false: no summary email; only urgent alerts are emailed
    email_digest: bool = True  # false: no daily digest email
    reply_daily_cap: int = 0  # 0: drafts only; replies the follow-up routine may send a day (tz), both mailboxes (PUT /v1/mail/send)
    public_url: str | None = None  # this service's own address, for the "mark it done" link in request emails
    tsenta_token_path: Path = Path("/data/tsenta.json")
    feeds: dict | None = None  # Tsenta feed and LinkedIn search (watcher/feeds.py, watcher/linkedin.py)


def load_config(path=None, env=os.environ):
    """Settings from watcher/config/watcher.yaml (WATCHER_CONFIG points at another file), plus env variables."""
    path = path or os.environ.get("WATCHER_CONFIG") or DEFAULT
    d = yaml.safe_load(Path(path).read_text())
    master = Path(env.get("MASTER_PATH", "profile/master-resume.md"))
    return Config(
        **d,
        db_path=Path(env.get("WATCHER_DB", "/data/watcher.db")),
        master_path=master if master.is_absolute() else ROOT / master,
        ntfy_topic=env.get("NTFY_TOPIC") or None,
        healthcheck_url=env.get("HEALTHCHECK_URL") or None,
        api_token=env.get("WATCHER_API_TOKEN") or None,
        batch_token=env.get("BATCH_API_TOKEN") or None,
        tsenta_token_path=Path(env.get("TSENTA_TOKEN_PATH", "/data/tsenta.json")),
    )
