#!/usr/bin/env bash
set -euo pipefail
run_id="${1:-}"
if [[ -n "$run_id" && ! "$run_id" =~ ^[A-Za-z0-9_-]{16,80}$ ]]; then
  echo '请求编号格式不正确。' >&2; exit 2
fi
# Match only the allowlisted operational records; never dump general personal logs.
if [[ -n "$run_id" ]]; then
  ssh -i /home/aaatrucklrx/下载/codex_use.pem -o BatchMode=yes ubuntu@150.158.32.37 "sudo -n journalctl -u xiaowo-web --since '24 hours ago' --no-pager -o cat | grep 'run_diagnostics ' | grep -F -- '$run_id'"
else
  ssh -i /home/aaatrucklrx/下载/codex_use.pem -o BatchMode=yes ubuntu@150.158.32.37 "sudo -n journalctl -u xiaowo-web --since '2 hours ago' --no-pager -o cat | grep 'run_diagnostics ' | tail -20"
fi
