#!/usr/bin/env bash
set -euo pipefail

# Safely commit and push ONLY campaign ledger files with pull-rebase retries.
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

MSG="${1:-chore: record comic short upload}"
FILES=(config/weekly_campaign.json config/comics_history.json)

git add -- "${FILES[@]}"
if git diff --cached --quiet -- "${FILES[@]}"; then
  echo "No ledger changes to commit."
  exit 0
fi

git commit -m "$MSG"

attempt=1
max_attempts=4
while [ "$attempt" -le "$max_attempts" ]; do
  if git push origin main; then
    echo "Ledger pushed to origin/main."
    exit 0
  fi
  echo "WARN: Push attempt ${attempt}/${max_attempts} failed; rebasing onto origin/main..." >&2
  git pull --rebase --autostash origin main || {
    git rebase --abort 2>/dev/null || true
    echo "ERROR: Rebase conflict while syncing ledgers." >&2
    exit 1
  }
  sleep $((attempt * 2))
  attempt=$((attempt + 1))
done

echo "ERROR: Failed to push ledger updates after ${max_attempts} attempts." >&2
exit 1
