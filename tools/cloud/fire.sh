#!/usr/bin/env bash
# Fire the cloud task named in ~/.config/job-watcher/routine.env. Usage: fire.sh <label>
# The env file holds ROUTINE_FIRE_URL and ROUTINE_TOKEN and must be mode 600. Prints only the session URL.
set -euo pipefail
F="${ROUTINE_ENV:-$HOME/.config/job-watcher/routine.env}"
[ -f "$F" ] || { echo "missing $F" >&2; exit 1; }
MODE=$(stat -f %Lp "$F" 2>/dev/null || stat -c %a "$F")
[ "$MODE" = 600 ] || { echo "$F must be mode 600 (is $MODE)" >&2; exit 1; }
# shellcheck disable=SC1090
. "$F"
: "${ROUTINE_FIRE_URL:?missing in $F}" "${ROUTINE_TOKEN:?missing in $F}"
LABEL="${1:?usage: fire.sh <label>}"
BODY=$(python3 -c 'import json,sys; print(json.dumps({"text": sys.argv[1]}))' "$LABEL")
curl -sS -X POST "$ROUTINE_FIRE_URL" \
  -H "Authorization: Bearer $ROUTINE_TOKEN" \
  -H "anthropic-beta: experimental-cc-routine-2026-04-01" \
  -H "anthropic-version: 2023-06-01" \
  -H "Content-Type: application/json" \
  -d "$BODY" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get("claude_code_session_url") or d)'
