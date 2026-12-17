#!/usr/bin/env bash
# Commit and push factory state (specs, plans, inbox, audit trail, pause file) if anything changed.
# Usage: scripts/commit-state.sh "message"
set -euo pipefail
git config user.name "factory-bot"
git config user.email "factory-bot@users.noreply.github.com"
for p in specs inbox plans signals audit PAUSED factory/managed.json; do
  if [ -e "$p" ] || git ls-files --error-unmatch "$p" >/dev/null 2>&1; then
    git add -A -- "$p"
  fi
done
if git diff --cached --quiet; then
  exit 0
fi
git commit -q -m "$1"
git pull -q --rebase
git push -q
