# Shared helpers for the server runners (sourced by daily.sh, weekly.sh, monthly.sh).
GIT_LOCK=/tmp/tse-git.lock          # shared with bot/listener.py so two git commands never run at once

git_pull() {
  flock "$GIT_LOCK" git pull --rebase --autostash -q || echo "git pull failed: continuing with the local copy"
}

send_report() {                     # send_report FILE CAPTION
  [ -f "$1" ] && python3 bot/alerts.py --file "$1" "$2" || echo "report not sent: $1"
}

report_problems() {                 # report_problems LOG NAME: if the run had errors, send the log itself
  if grep -qE "Traceback|PUSH FAILED|CellTimeoutError|Nothing downloaded|git pull failed|report not sent" "$1"; then
    python3 bot/alerts.py "PROBLEM in the $2 run of $(date +%F): the log is attached. Send it to Claude if it is not clear."
    python3 bot/alerts.py --file "$1" "$2 log $(date +%F)"
  fi
}
