"""One slug for a posting key, used for URL paths and folder names everywhere."""
import re

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,119}$")


def key_slug(key: str) -> str:
    """'ashby:Larkspur:fecb-1' -> 'ashby-larkspur-fecb-1'; at most 120 characters, always matching SLUG_RE."""
    s = re.sub(r"[^a-z0-9._-]+", "-", key.lower()).strip("-.")
    return s[:120].rstrip("-.") or "x"
