"""Submit one tailored application through Tsenta's custom-résumé flow.

request-resume-upload -> PUT the PDF -> check-custom-resume -> apply-with-custom-resume.
The PDF goes to the ATS verbatim; form fields come from profile.json.
"""
import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from watcher import intro
from watcher.tsenta import TsentaError


@dataclass
class SubmitResult:
    status: str  # submitted | dry_run | already | quota | manual | profile_error | error | unsure
    tracking_url: str | None
    detail: str


def map_error(text):
    t = (text or "").lower()
    if "already applied" in t:
        return "already"
    if "out of applications" in t:
        return "quota"
    if "application password" in t:
        return "manual"
    if "profile json" in t:
        return "profile_error"
    return "error"


def http_put(url, data):
    req = urllib.request.Request(url, data=data, method="PUT", headers={"Content-Type": "application/pdf"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except OSError:
        return -1


def _check_failed(chk):
    return not isinstance(chk, dict) or chk.get("ok") is False or chk.get("valid") is False or "error" in chk


def _summary(chk):
    """The check result without its signed view URL."""
    keep = {k: v for k, v in (chk or {}).items() if "url" not in k.lower()} if isinstance(chk, dict) else chk
    return json.dumps(keep, sort_keys=True)[:300]


def _upload(client, pdf, put):
    """Stage the PDF; a failed PUT (expired URL) gets one fresh upload URL. Returns uploadId or None."""
    for _ in range(2):
        staged = client.call("request-resume-upload", {})
        if put(staged["uploadUrl"], pdf) == 200:
            return staged["uploadId"]
    return None


def submit_application(client, folder, url, dry_run=False, put=http_put):
    """Upload, check, then apply. A failure before the apply is "error" (nothing was sent, safe to retry). At the
    apply only replies Tsenta names (already, quota, manual, profile) are definite; any other apply failure is
    "unsure", because Tsenta may have taken the application before the reply was lost."""
    folder = Path(folder)
    pdf = (folder / "resume.pdf").read_bytes()
    profile = json.loads((folder / "profile.json").read_text())
    if intro.wants_intro(url) and (folder / intro.FILE).is_file():
        profile = intro.add_to_profile(profile, (folder / intro.FILE).read_text())
    cover = folder / "cover-letter.txt"
    try:
        upload_id = _upload(client, pdf, put)
        if upload_id is None:
            return SubmitResult("error", None, "PDF upload failed twice")
        chk = client.call("check-custom-resume", {"uploadId": upload_id})
        if _check_failed(chk):
            return SubmitResult("error", None, f"check-custom-resume refused: {_summary(chk)}")
    except TsentaError as e:
        return SubmitResult(map_error(e.body), None, e.body[:300])
    except OSError as e:
        return SubmitResult("error", None, f"before the apply: {type(e).__name__}")
    if dry_run:
        return SubmitResult("dry_run", None, f"uploaded and checked {upload_id}: {_summary(chk)}")
    args = {"url": url, "uploadId": upload_id, "profile": profile}
    if cover.exists() and cover.read_text().strip():
        args["coverLetter"] = {"text": cover.read_text()}
    try:
        res = client.call("apply-with-custom-resume", args) or {}
    except TsentaError as e:
        named = map_error(e.body)
        return SubmitResult("unsure" if named == "error" else named, None, e.body[:300])
    except OSError as e:
        return SubmitResult("unsure", None, f"apply interrupted: {type(e).__name__}")
    tracking = _find_key(res, "trackingUrl") or res.get("tracking_url") or res.get("url")
    app_id = _find_key(res, "applicationId") or res.get("id")
    if not app_id:
        return SubmitResult("submitted", tracking, "no applicationId in reply; keys: " + ", ".join(_key_paths(res)))
    return SubmitResult("submitted", tracking, str(app_id))


def _find_key(obj, key):
    """First value stored under `key` anywhere in a nested reply (breadth-first)."""
    queue = [obj]
    while queue:
        cur = queue.pop(0)
        if isinstance(cur, dict):
            if cur.get(key):
                return cur[key]
            queue.extend(cur.values())
        elif isinstance(cur, list):
            queue.extend(cur)
    return None


def _key_paths(obj, prefix=""):
    """Dotted key names in a reply, never values, so an unknown shape can be logged safely."""
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            path = f"{prefix}{k}"
            out.extend(_key_paths(v, path + ".") if isinstance(v, dict) else [path])
    return out
