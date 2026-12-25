"""List one ATS board as Postings (Greenhouse, Ashby, Lever, Workable). Workable is read through
the public widget feed its careers pages use."""
import re
import urllib.parse
from datetime import datetime, timezone

from watcher.http import get_json
from watcher.models import Posting
from watcher.text import strip_html

GH = "https://boards-api.greenhouse.io/v1/boards"
WK = "https://apply.workable.com/api"
WORKPLACE = {"remote": "Remote", "hybrid": "Hybrid", "onsite": "OnSite", "on-site": "OnSite"}


def _dt(v):
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)):
        return datetime.fromtimestamp(v / 1000, timezone.utc)
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)  # a bare date (Workable's published_on) is UTC midnight


def _n_locs(loc):
    parts = [p for p in re.split(r"\s*(?:\||;|•)\s*", loc or "") if p.strip()]
    return max(1, len(parts))


def _greenhouse(slug, d):
    out = []
    for j in d.get("jobs", []):
        loc = (j.get("location") or {}).get("name", "")
        out.append(Posting(ats="greenhouse", board=slug, job_id=str(j["id"]), title=j.get("title", ""), url=j.get("absolute_url", ""),
                           location=loc, workplace="", published=_dt(j.get("first_published")), comp=[], text=None,
                           company=j.get("company_name") or slug, n_locations=_n_locs(loc)))
    return out


def _ashby(slug, d):
    out = []
    for j in d.get("jobs", []):
        if j.get("isListed") is False:
            continue
        locs = [j.get("location") or ""] + [s.get("location", "") for s in (j.get("secondaryLocations") or [])]
        locs = [x for x in locs if x]
        comp = [c for c in ((j.get("compensation") or {}).get("summaryComponents") or []) if c.get("compensationType") == "Salary"]
        out.append(Posting(ats="ashby", board=slug, job_id=str(j.get("id")), title=j.get("title", ""), url=j.get("jobUrl", ""),
                           location=" | ".join(locs), workplace=j.get("workplaceType") or "", published=_dt(j.get("publishedAt")),
                           comp=comp, text=j.get("descriptionPlain") or strip_html(j.get("descriptionHtml")),
                           company=urllib.parse.unquote(slug),  # "acme%20ai" on a board named with a space
                           n_locations=max(1, len(locs))))
    return out


def _lever(slug, d):
    out = []
    for j in d if isinstance(d, list) else []:
        c = j.get("categories") or {}
        locs = [c.get("location") or ""] + [x for x in (c.get("allLocations") or []) if x != c.get("location")]
        locs = [x for x in locs if x]
        text = "\n".join(x for x in [j.get("openingPlain"), j.get("descriptionPlain"), j.get("descriptionBodyPlain"),
                                     *[(li.get("text", "") + "\n" + strip_html(li.get("content", ""))) for li in (j.get("lists") or [])],
                                     j.get("additionalPlain"), j.get("salaryDescriptionPlain")] if x)
        out.append(Posting(ats="lever", board=slug, job_id=str(j.get("id")), title=j.get("text", ""), url=j.get("hostedUrl", ""),
                           location=" | ".join(locs), workplace=WORKPLACE.get(str(j.get("workplaceType", "")).lower(), ""),
                           published=_dt(j.get("createdAt")), comp=[j["salaryRange"]] if j.get("salaryRange") else [],
                           text=text, company=urllib.parse.unquote(slug), n_locations=max(1, len(locs))))
    return out


def _wk_loc(x):
    return ", ".join(v for v in (x.get("city"), x.get("region") or x.get("state"), x.get("country")) if v)


def _workable_text(j):
    parts = [strip_html(j.get(k)) for k in ("description", "full_description", "requirements", "benefits") if j.get(k)]
    return "\n\n".join(x for x in parts if x) or None


def _workable(slug, d):
    """The widget feed: one account's open jobs. A job with no description in the feed gets it from workable_detail."""
    out = []
    for j in (d.get("jobs") if isinstance(d, dict) else None) or []:
        code = j.get("shortcode")
        if not code:
            continue
        locs = [_wk_loc(x) for x in (j.get("locations") or []) if isinstance(x, dict) and not x.get("hidden")]
        locs = [x for x in locs if x] or [x for x in [_wk_loc(j)] if x]
        remote = j.get("telecommuting") is True or str(j.get("workplace") or j.get("workplace_type") or "").lower() == "remote"
        wp = "Remote" if remote else WORKPLACE.get(str(j.get("workplace") or j.get("workplace_type") or "").lower(), "")
        out.append(Posting(ats="workable", board=slug, job_id=str(code), title=j.get("title", ""),
                           url=f"https://apply.workable.com/{slug}/j/{code}/",
                           location=" | ".join(locs) or ("Remote" if remote else ""), workplace=wp,
                           published=_dt(j.get("published_on") or j.get("published") or j.get("created_at")), comp=[],
                           text=_workable_text(j), company=d.get("name") or slug, n_locations=max(1, len(locs))))
    return out


URLS = {
    "greenhouse": lambda s: f"{GH}/{s}/jobs",
    "ashby": lambda s: f"https://api.ashbyhq.com/posting-api/job-board/{s}?includeCompensation=true",
    "lever": lambda s: f"https://api.lever.co/v0/postings/{s}?mode=json",
    "workable": lambda s: f"{WK}/v1/widget/accounts/{s}?details=true",
}
PARSE = {"greenhouse": _greenhouse, "ashby": _ashby, "lever": _lever, "workable": _workable}


def list_board(board, limiter, get=get_json):
    status, d = get(URLS[board.ats](board.slug), limiter)
    if status != 200 or d is None:
        return status, []
    return status, PARSE[board.ats](board.slug, d)


def greenhouse_detail(board, job_id, limiter, get=get_json):
    """(status, Posting), or (status, None) when the fetch failed: the caller tells a host failure (rate limit,
    outage, network) from a posting that is gone or broken."""
    status, j = get(f"{GH}/{board.slug}/jobs/{job_id}?questions=true&pay_transparency=true", limiter)
    if status != 200 or not j:
        return status, None
    loc = (j.get("location") or {}).get("name", "")
    return status, Posting(ats="greenhouse", board=board.slug, job_id=str(j["id"]), title=j.get("title", ""), url=j.get("absolute_url", ""),
                   location=loc, workplace="", published=_dt(j.get("first_published")), comp=list(j.get("pay_input_ranges") or []),
                   text=strip_html(j.get("content")), company=j.get("company_name") or board.slug,
                   questions=[q["label"] + (" *" if q.get("required") else "") for q in (j.get("questions") or []) if q.get("label")],
                   n_locations=max(_n_locs(loc), len(j.get("offices") or [])))


def workable_detail(board, job_id, limiter, get=get_json):
    """(status, Posting) with the description, for a Workable job whose listing came without one; (status, None) when
    the fetch failed. Only the text and the date come from here: the listing's other fields stay."""
    status, j = get(f"{WK}/v2/accounts/{board.slug}/jobs/{job_id}", limiter)
    if status != 200 or not isinstance(j, dict):
        return status, None
    text = _workable_text(j)
    if not text:
        return -3, None  # a 200 with no description: the posting's problem, so it counts toward giving up
    return status, Posting(ats="workable", board=board.slug, job_id=str(job_id), title=j.get("title", ""),
                           url=f"https://apply.workable.com/{board.slug}/j/{job_id}/", location="", workplace="",
                           published=_dt(j.get("published") or j.get("published_on") or j.get("created_at")), comp=[], text=text,
                           company=board.slug)


DETAIL = {"greenhouse": greenhouse_detail, "workable": workable_detail}


def job_detail(board, job_id, limiter, get=get_json):
    """The detail fetch for a board whose listing can come without descriptions (Greenhouse, Workable)."""
    return DETAIL[board.ats](board, job_id, limiter, get)
