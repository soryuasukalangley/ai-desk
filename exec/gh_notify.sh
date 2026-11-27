#!/usr/bin/env bash
# Post a body file to the open issue with this exact title, or open one assigned to the PM.
# usage: exec/gh_notify.sh "title" label body.md [--close]
# Needs GH_TOKEN (GITHUB_TOKEN with issues: write) and DESK_OWNER in the environment.
set -euo pipefail
title="$1"; label="$2"; body="$3"; close="${4:-}"
gh label create "$label" --color 1d76db --force >/dev/null 2>&1 || true
num=$(gh issue list --state open --label "$label" --limit 50 --json number,title \
  --jq "map(select(.title == \"$title\")) | .[0].number // empty")
if [ -n "$num" ]; then
  gh issue comment "$num" --body-file "$body" >/dev/null
else
  url=""
  if [ -n "${DESK_OWNER:-}" ]; then
    url=$(gh issue create --title "$title" --label "$label" --assignee "$DESK_OWNER" --body-file "$body" || true)
  fi
  [ -n "$url" ] || url=$(gh issue create --title "$title" --label "$label" --body-file "$body")
  num="${url##*/}"
fi
if [ "$close" = "--close" ]; then
  gh issue close "$num" --reason "not planned" >/dev/null || true
fi
echo "issue=$num"
