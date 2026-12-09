"""Flags the watcher reads from the master résumé: is the sales line filled, and is there a salary floor?"""
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass
class MasterFlags:
    lane_b_ready: bool
    salary_floor: int | None


def _field(text, label):
    m = re.search(rf"^\s*-\s*\*\*{re.escape(label)}[^*\n]*:\*\*[ \t]*(.*)$", text, re.M)
    if not m:
        return ""
    return re.sub(r"_\([^)]*\)_", "", m.group(1)).strip()


def _money(s):
    m = re.search(r"\$?\s*(\d{2,3}(?:,\d{3})+|\d{2,3}(?:\.\d+)?\s*[kK]|\d{5,6})", s)
    if not m:
        return None
    v = m.group(1).replace(",", "").strip()
    return int(float(v[:-1]) * 1000) if v[-1] in "kK" else int(v)


def master_flags(path):
    t = Path(path).read_text()
    return MasterFlags(lane_b_ready=bool(_field(t, "Sales and SME work")),
                       salary_floor=_money(_field(t, "Salary floor")))
