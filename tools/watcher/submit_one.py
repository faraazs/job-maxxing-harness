#!/usr/bin/env python3
"""Submit one application folder through Tsenta. Dry run unless --live.

Usage: python3 tools/watcher/submit_one.py <application-folder> <posting-url> [--live]
Refuses unless tools/render/check.py reports RESULT: PASS for the folder.
After --live, polls get-application-status every 60 s for up to 60 minutes.
"""
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from watcher.submit import http_put, submit_application  # noqa: E402
from watcher.tsenta import TokenStore, TsentaClient  # noqa: E402


def run_check(folder):
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "render" / "check.py"), str(folder)],
                       capture_output=True, text=True)
    return r.stdout


def live_client():
    return TsentaClient(TokenStore(Path.home() / ".config" / "job-watcher" / "tsenta.json"))


def poll(client, application_id, every=60, timeout=3600, sleep=time.sleep):
    """Print each status change until the application is terminal or needs action; None on timeout."""
    start, last = time.time(), None
    while time.time() - start < timeout:
        st = client.call("get-application-status", {"applicationId": application_id}) or {}
        label = st.get("statusLabel") or st.get("status")
        if label != last:
            print(f"{(time.time() - start) / 60:5.1f} min  {label}")
            last = label
        if st.get("isTerminal") or st.get("needsAction"):
            return st
        sleep(every)
    return None


def main(argv, client_factory=live_client, run_check=run_check, put=http_put):
    args = [a for a in argv if not a.startswith("--")]
    live = "--live" in argv
    if len(args) != 2:
        print(__doc__)
        return 2
    folder, url = Path(args[0]), args[1]
    out = run_check(folder).strip()
    if not out.splitlines() or not out.splitlines()[-1].startswith("RESULT: PASS"):
        print("Refusing: check.py did not report RESULT: PASS for this folder.")
        return 1
    client = client_factory()
    result = submit_application(client, folder, url, dry_run=not live, put=put)
    print(f"{result.status}  {result.tracking_url or ''}  {result.detail}")
    if live and result.status == "submitted" and result.detail:
        poll(client, result.detail)
    return 0 if result.status in ("submitted", "dry_run") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
