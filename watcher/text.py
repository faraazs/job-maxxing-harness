import hashlib
import html
import re
import unicodedata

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
