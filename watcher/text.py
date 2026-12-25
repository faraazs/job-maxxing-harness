import hashlib
import html
import re
import unicodedata
from functools import lru_cache
from urllib.parse import unquote

from watcher.regions import NONUS_RE, REMOTE_RE, US_RE

_REGION = [re.compile(US_RE.pattern, re.I), NONUS_RE, REMOTE_RE]


def strip_html(h):
    h = html.unescape(h or "")
    h = re.sub(r"<(br|p|li|div|h\d)[^>]*>", "\n", h, flags=re.I)
    h = re.sub(r"<[^>]+>", " ", h)
    return re.sub(r"[ \t\xa0]+", " ", html.unescape(h))


def norm(s):
    s = html.unescape(html.unescape(s or ""))
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s).strip().lower()


_NAME_TAIL = {"inc", "llc", "ltd", "corp", "corporation", "co", "ai", "hq", "labs", "lab", "io", "com", "careers", "jobs"}


@lru_cache(maxsize=200_000)
def company_id(name):
    """One id for a company however a source writes it: a board gives its slug ("quillmate-ai", "q-2%20ai"), a feed the
    name ("Quillmate", "Q-2 AI"). Letters and digits only, without endings like Inc or AI unless that leaves too little."""
    words = re.findall(r"[a-z0-9]+", norm(unquote(name or "")))
    full = "".join(words)
    while len(words) > 1 and words[-1] in _NAME_TAIL:
        words.pop()
    short = "".join(words)
    return short if len(short) >= 4 else full


def _is_region(s):
    from watcher.geo import CITY_RE  # local import: geo doesn't depend on text
    return any(rx.search(s) for rx in _REGION) or any(rx.search(s) for rx in CITY_RE.values())


def norm_title(t):
    t = norm(t)
    t = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", t)
    m = re.search(r"\s+[-–—]\s+(.*)$", t)
    if m and _is_region(m.group(1)):  # only a region or location suffix
        t = t[:m.start()]
    return re.sub(r"\s+", " ", t).strip(" ,-")


def content_hash(s):
    return hashlib.sha256(norm(s).encode()).hexdigest()
