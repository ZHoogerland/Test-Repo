#!/usr/bin/env bash
# Commit and push factory state (specs, plans, inbox) if anything changed.
# Usage: scripts/commit-state.sh "message"
set -euo pipefail
git config user.name "factory-bot"
git config user.email "factory-bot@users.noreply.github.com"
git add -A specs inbox plans factory/managed.json 2>/dev/null || git add -A specs inbox plans
if git diff --cached --quiet; then
  exit 0
fi
git commit -q -m "$1"
git pull -q --rebase
git push -q
