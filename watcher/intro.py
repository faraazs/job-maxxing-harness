"""Our own answer to the one question Wellfound's apply form asks, "What interests you about working for this company?".

Tsenta fills that box itself, from the application's profile. It takes no answer from us directly, so the answer goes
into the profile's notes (additionalInfo), which Tsenta reads as facts for form filling. The tailor writes it to
intro-message.txt by the intro-message skill.
"""
from urllib.parse import urlsplit

FILE = "intro-message.txt"
NOTES_MAX = 2000  # Tsenta's limit on additionalInfo
LEAD = 'Answer to "What interests you about working for this company?" (use this text word for word): '


def wants_intro(url, on=True):
    """Whether a job's form is Wellfound's own."""
    host = (urlsplit(url or "").hostname or "").lower()
    return bool(on) and (host == "wellfound.com" or host.endswith(".wellfound.com"))


def held_sql(cfg, table="p"):
    """An SQL condition that leaves out Wellfound's own forms while intro_messages is off: those jobs wait, with no
    skip recorded, until the person has read the first answers and turned them on."""
    if getattr(cfg, "intro_messages", False):
        return "1"
    url = f"COALESCE({table}.url, '')"
    return f"NOT ({url} LIKE '%://wellfound.com/%' OR {url} LIKE '%.wellfound.com/%')"


def add_to_profile(profile, text):
    """A copy of the profile with the answer first in its notes. Older notes keep every whole line that still fits."""
    text = " ".join((text or "").split())
    if not text:
        return profile
    kept = [LEAD + text]
    for line in (profile.get("additionalInfo") or "").splitlines():
        if line.strip() and len("\n".join(kept + [line])) <= NOTES_MAX:
            kept.append(line)
    return {**profile, "additionalInfo": "\n".join(kept)}
