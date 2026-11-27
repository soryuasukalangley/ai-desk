#!/usr/bin/env bash
# Commit the given paths and push to main, rebasing on races with other desk jobs.
# usage: exec/commit_push.sh "message" path [path...]
set -euo pipefail
msg="$1"; shift
git config user.name "desk-bot"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
for p in "$@"; do  # skip paths that neither exist nor are tracked (e.g. desk/KILL when not set)
  if [ -e "$p" ] || git ls-files --error-unmatch -- "$p" >/dev/null 2>&1; then
    git add -A -- "$p"
  fi
done
if git diff --cached --quiet; then
  echo "nothing to commit"
  exit 0
fi
git commit -q -m "$msg"
for i in 1 2 3 4 5; do
  if git push -q origin HEAD:main; then
    echo "pushed: $msg"
    exit 0
  fi
  sleep $((i * 3))
  git pull -q --rebase origin main
done
echo "push failed after 5 tries" >&2
exit 1
