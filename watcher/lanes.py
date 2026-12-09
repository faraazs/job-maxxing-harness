"""Job title -> résumé lane A–F, from config/lanes.yaml (LANES_PATH points at another file)."""
import os
import re
from pathlib import Path

import yaml

from watcher.text import norm

_CFG = yaml.safe_load(Path(os.environ.get("LANES_PATH") or Path(__file__).resolve().parent / "config" / "lanes.yaml").read_text())
_EXCL = re.compile(_CFG["exclude"], re.I)
_SKIP = re.compile(_CFG["skip"], re.I)
_PEOPLE_MANAGER = re.compile(_CFG["people_manager"], re.I)
_HW = re.compile(_CFG["harness_hardware"], re.I)
_HW_WORDS = re.compile(_CFG["harness_hardware_words"], re.I)
_HARNESS_NEEDS = re.compile(_CFG["harness_needs"], re.I)
_AI = re.compile(_CFG["ai_text"], re.I)
_LANES = [(x["lane"], x["name"], re.compile(x["pattern"], re.I)) for x in _CFG["lanes"]]
_SA = re.compile(r"solutions? architect", re.I)


def lane_of(title, text=None):
    t = norm(title)
    if _EXCL.search(t) or _SKIP.search(t) or _PEOPLE_MANAGER.search(t):
        return None
    for lane, name, rx in _LANES:
        if not rx.search(t):
            continue
        if name == "harness" and (_HW.search(t) or _HW_WORDS.search(t) or not _HARNESS_NEEDS.search(t)):
            return None
        if lane == "B" and _SA.search(t) and text and len(_AI.findall(norm(text))) >= _CFG["ai_text_min_hits"]:
            return "D"
        return lane
    return None
