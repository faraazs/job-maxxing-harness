import re

from watcher.text import norm

# "Staff" no longer drops a job by its title; the description's years and the tailor's fit verdict
# decide. Principal, director and the rest stay out. "Member of Technical Staff" names no level at all.
_MTS = re.compile(r"\b(?:members? of (?:the )?)?technical staff\b", re.I)
_CHIEF = re.compile(r"\bchief of staff\b", re.I)
STAFF = re.compile(r"\bstaff\b", re.I)
ABOVE_STAFF = re.compile(r"\b(principal|distinguished|head of|director|vp|vice president|chief)\b", re.I)
SENIOR = re.compile(r"\b(senior|sr\.?|lead|iii|iv)\b", re.I)
JUNIOR = re.compile(r"\b(junior|jr\.?|associate|entry|i)\b", re.I)
YOE = re.compile(r"(\d{1,2})\s*\+?\s*(?:-|–|—|to)?\s*(?:\d{1,2}\s*)?\+?\s*years?", re.I)


def title_level(title):
    t = _MTS.sub(" ", norm(title))
    if ABOVE_STAFF.search(t) or _CHIEF.search(t):
        return "staff+"
    if STAFF.search(t):
        return "staff"
    if SENIOR.search(t):
        return "senior"
    if JUNIOR.search(t) and not re.search(r"\bii\b", t, re.I):
        return "junior"
    return "mid"


# "6–9 years in software" and "4+ years in implementation" ask for years without the word "experience". That
# reading needs a "+" or a range, so "10 years of growth" and "8 years in a row" (company history) don't count.
_FIELD_AFTER = re.compile(r"\s+(?:of|in|with|as|doing|building|working|shipping|leading|managing)\b", re.I)
_RANGE = re.compile(r"\d\s*(?:-|–|—|to)\s*\d")
_SPAN_BEFORE = re.compile(r"\b(?:in|over|within|under|past|last|next|nearly|almost|about)\s+$", re.I)


def min_years(text):
    """Largest minimum among 'N+ years' / 'N–M years' phrases near the word 'experience', or followed by the
    field they ask for ('4+ years in implementation', '6–9 years in software'). A range counts by its minimum."""
    t = text or ""
    found = []
    for m in YOE.finditer(t):
        window = t[max(0, m.start() - 60): m.end() + 60].lower()
        n = int(m.group(1))
        ask = "+" in m.group(0) or _RANGE.search(m.group(0))
        field = ask and _FIELD_AFTER.match(t, m.end()) and not _SPAN_BEFORE.search(t[max(0, m.start() - 20): m.start()])
        if ("experience" in window or field) and n <= 20:
            found.append(n)
    return max(found) if found else None
