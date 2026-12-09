from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class Board:
    ats: str  # greenhouse | ashby | lever | workable
    slug: str


@dataclass
class Posting:
    ats: str
    board: str
    job_id: str
    title: str
    url: str
    location: str
    workplace: str  # Remote | Hybrid | OnSite | ""
    published: datetime | None
    comp: list[dict]
    text: str | None  # plain description; None until fetched (Greenhouse list)
    company: str
    questions: list[str] = field(default_factory=list)
    n_locations: int = 1

    @property
    def key(self):
        return f"{self.ats}:{self.board}:{self.job_id}"


@dataclass
class Decision:
    keep: bool
    reason: str  # "" when kept
    lane: str | None
    loc_key: str | None
    ghost: int
    rank: float
    alert: bool
