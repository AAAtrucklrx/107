#!/usr/bin/env bash
# Restore a verified course snapshot. Run as the application user.
set -euo pipefail
backup=$(realpath -e -- "${1:?Usage: rollback_icourse.sh /path/to/course_data-TIMESTAMP.db}")
root=$(cd "$(dirname "$0")/../.." && pwd)
target="$root/data/course_data.db"

exec 9>>"$root/data/.course_db_refresh.lock"
flock -n 9 || { echo '评课刷新任务持锁，回滚已中止' >&2; exit 1; }

read -r digest filename < "$backup.sha256"
[[ $digest =~ ^[[:xdigit:]]{64}$ && $filename == "${backup##*/}" ]]
[[ -f $target && ! -L $target ]]
# 正常发布的快照使用 DELETE 模式。附属文件可能属于正在使用的旧库。
for suffix in -wal -shm -journal; do
  if [[ -e $target$suffix || -e $backup$suffix ]]; then
    echo "发现 SQLite 附属文件 $suffix，回滚已中止" >&2
    exit 1
  fi
done

staging=$(mktemp "$target.rollback.XXXXXXXX")
trap 'rm -f -- "$staging"' EXIT
cat -- "$backup" > "$staging"
chmod --reference="$target" "$staging"
printf '%s  %s\n' "$digest" "$staging" | sha256sum --check --status
sync -d -- "$staging"
mv -fT -- "$staging" "$target"
sync -- "$root/data" || echo '已替换，目录 fsync 失败' >&2
printf '已恢复 %s，SHA-256 %s\n' "$target" "$digest"
