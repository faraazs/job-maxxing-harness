#!/usr/bin/env python3
"""Recompute the StoryScope shares quoted in storyscope-findings.md.

Needs pandas and pyarrow, and a clone of https://github.com/jenna-russell/storyscope (MIT).

  python3 research/writing/storyscope_stats.py <path-to-storyscope-clone> [FEATURE_ID ...]

With no ids it prints every feature the findings file quotes. Each table is the share of stories per value,
by source (human, claude, gpt, gemini, deepseek, kimi) plus the five models pooled as "ai".
"""
import json
import sys
from pathlib import Path

import pandas as pd

QUOTED = ["SIT_MET_501", "SIT_MET_303", "PLT_THM_008", "PLT_MOR_004", "PLT_MOR_003", "PLT_MOR_007", "STY_FIG_004",
          "STY_FIG_005", "STY_TON_006", "STY_CPX_012", "STY_ALL_015", "STY_TON_021", "STY_TON_023", "AGENT_EMO_009",
          "AGENT_ATTR_004", "STY_TON_029", "STY_ALL_018", "STY_CPX_002", "STY_CPX_011", "STY_CPX_013", "STY_CPX_006",
          "STY_FIG_009", "EVT_SCH_003", "EVT_TYP_004"]
SOURCES = ["human", "claude", "gpt", "gemini", "deepseek", "kimi"]


def main():
    root = Path(sys.argv[1])
    ids = sys.argv[2:] or QUOTED
    df = pd.read_parquet(root / "data" / "storyscope_features.parquet")
    tax = json.loads((root / "data" / "taxonomy.json").read_text())["feature_taxonomy"]
    meta = {f["id"]: f for d in tax.values() for a in d["aspects"].values() for f in a["features"]}
    for fid in ids:
        f = meta[fid]
        part = df[["source"]].assign(value=df[fid].astype(str))
        if f["type"] == "multi_select":  # one row per selected value, as a share of stories
            part = part.assign(value=part.value.str.split("|")).explode("value")
        counts = pd.crosstab(part.value.to_numpy(), part.source.to_numpy())
        totals = df.source.value_counts()
        share = counts / totals[counts.columns]
        share["ai"] = counts[[s for s in SOURCES[1:]]].sum(axis=1) / totals[SOURCES[1:]].sum()
        share = share[SOURCES + ["ai"]].round(2)
        print(f"\n{fid} {f['name']} ({f['type']})\n{share[share.max(axis=1) >= 0.05].to_string()}")


if __name__ == "__main__":
    main()
