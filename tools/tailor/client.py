"""HTTP client for the watcher's batch API, used inside the cloud run.

Auth: on a claude.ai routine, the environment's network secret adds the batch token to requests for the watcher's
host after they leave the VM, so the run never sees the token. Anywhere else (a pull-mode worker), set
BATCH_API_TOKEN and this client sends it.
"""
import json
import os
import urllib.request

BASE = os.environ.get("WATCHER_URL", "").rstrip("/")  # your watcher's address, set by the setup skill


def _call(method, url, body=None):
    headers = {"Content-Type": "application/json"} if body is not None else {}
    if os.environ.get("BATCH_API_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["BATCH_API_TOKEN"]
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read()
    return json.loads(data) if data else None


def get_batch(base, batch_id):
    return _call("GET", f"{base}/v1/batches/{batch_id}")


def put_result(base, batch_id, slug, payload):
    return _call("PUT", f"{base}/v1/batches/{batch_id}/results/{slug}", json.dumps(payload).encode())
