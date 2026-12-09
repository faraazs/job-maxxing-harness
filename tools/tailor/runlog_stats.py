#!/usr/bin/env python3
"""Turns, seconds and context characters from a saved `RemoteTrigger get_run_log` text.

Usage: python3 tools/tailor/runlog_stats.py <file>

Each event line is `[timestamp] kind: content`. An event's size is its shown text without the trailing
`… [+N chars]` marker, plus N. Context characters are, for each tool call, the total size of the prompt,
assistant output and tool results before it, summed over all tool calls: a proxy for input tokens x 4.
"""
import json
import re
import sys
from datetime import datetime

LINE = re.compile(r"^\[(\S+)\]\s+([^:]+):\s?(.*)$")
MORE = re.compile(r"\s*…?\s*\[\+(\d+) chars\]\s*$")
COUNTED = ("user", "assistant", "tool_use", "tool_result")


def _size(content):
    m = MORE.search(content)
    return len(content[:m.start()]) + int(m.group(1)) if m else len(content)


def stats(text):
    cum = total = calls = 0
    first = last = None
    turns = seconds = None
    for line in text.splitlines():
        m = LINE.match(line.strip())
        if not m:
            continue
        ts, kind, content = m.groups()
        try:
            t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            first, last = first or t, t
        except ValueError:
            pass
        head = kind.split()[0]
        if head == "result":
            tm, dm = re.search(r"turns=(\d+)", content), re.search(r"duration=(\d+)s", content)
            turns = int(tm.group(1)) if tm else None
            seconds = int(dm.group(1)) if dm else None
            continue
        if head == "tool_use":
            total += cum
            calls += 1
        if head in COUNTED:
            cum += _size(content)
    if seconds is None and first and last:
        seconds = int((last - first).total_seconds())
    return {"turns": turns if turns is not None else calls, "seconds": seconds, "tool_calls": calls, "context_chars": total}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    print(json.dumps(stats(open(sys.argv[1]).read())))
