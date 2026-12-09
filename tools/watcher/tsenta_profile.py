#!/usr/bin/env python3
"""Save your default Tsenta résumé profile as resumes/base/tsenta-profile.json, the template every application's
profile.json is built from. Run tools/watcher/tsenta_login.py first.

Usage: python3 tools/watcher/tsenta_profile.py [--out resumes/base/tsenta-profile.json]

The file holds your contact details, so it stays in your private copy of the repo. Prints only the sections it found.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from watcher.tsenta import TokenStore, TsentaClient  # noqa: E402

DEFAULT_TOKENS = Path.home() / ".config" / "job-watcher" / "tsenta.json"
NEEDED = ("personalInformation", "workExperience", "education", "skillCategories", "workPreferences")


def find_profile(obj):
    """The dict that holds the profile sections, wherever the reply nests it."""
    if isinstance(obj, dict):
        if all(k in obj for k in NEEDED[:2]):
            return obj
        for v in obj.values():
            found = find_profile(v)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = find_profile(v)
            if found is not None:
                return found
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "resumes" / "base" / "tsenta-profile.json"))
    ap.add_argument("--tokens", default=str(DEFAULT_TOKENS))
    a = ap.parse_args()
    client = TsentaClient(TokenStore(Path(a.tokens)))
    profiles = client.call("list-resume-profiles")
    rows = profiles if isinstance(profiles, list) else (profiles or {}).get("profiles") or []
    default = next((p for p in rows if p.get("isDefault")), rows[0] if rows else None)
    if not default:
        sys.exit("Tsenta has no résumé profile yet. Upload a résumé in Tsenta first.")
    profile = find_profile(client.call("get-resume-profile", {"resumeProfileId": default["id"]}))
    if profile is None:
        sys.exit("Couldn't find the profile sections in Tsenta's reply. Save it with the Tsenta connector instead "
                 "(see .claude/skills/setup/reference/tsenta.md).")
    missing = [k for k in NEEDED if k not in profile]
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(profile, indent=2, ensure_ascii=False) + "\n")
    print(f"saved {a.out}: {len(profile.get('workExperience') or [])} roles"
          + (f"; missing sections: {', '.join(missing)}" if missing else ""))


if __name__ == "__main__":
    main()
