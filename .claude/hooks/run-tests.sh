#!/usr/bin/env bash
# Claude Code Stop hook: a turn may not end while the test suite is failing.
# Exit 0 = allow the stop. Exit 2 = block it; stderr is shown to Claude.
set -u

input=$(cat)

# If we are already continuing because of this hook, let the turn end
# so a persistent failure cannot loop forever.
if printf '%s' "$input" | python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin).get("stop_hook_active") is True else 1)' 2>/dev/null; then
  exit 0
fi

cd "${CLAUDE_PROJECT_DIR:-$(dirname "$0")/../..}" || exit 0

output=$(timeout 100 python3 -m pytest -q 2>&1)
status=$?
if [ "$status" -eq 0 ]; then
  exit 0
fi

{
  if [ "$status" -eq 124 ]; then
    echo "Test gate: the test suite did not finish within 100 seconds."
  else
    echo "Test gate: the test suite is failing. Fix it before ending the turn."
  fi
  printf '%s\n' "$output" | tail -n 60
} >&2
exit 2
