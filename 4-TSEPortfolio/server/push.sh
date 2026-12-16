#!/bin/bash
# Commits the new data, reports and decision log, and pushes them to GitHub.
cd "$(dirname "$0")/.." || exit 1
exec 8>/tmp/tse-git.lock
flock 8                              # wait if the bot is pushing a trade right now
git add data reports universe.csv symbols.csv
if git diff --cached --quiet; then
  echo "nothing new to push"
  exit 0
fi
git commit -q -m "$1"
if git pull --rebase --autostash -q && git push -q; then
  echo "pushed: $1"
else
  echo "PUSH FAILED: check the GitHub key (server/README.md, step 3)"
fi
