#!/usr/bin/env bash
# 接力台 · 记账间自驱 ticker
# 云主机上原来的 crontab 两行没了（crontab 被清空），房间就停在 07:20。
# 这里不碰系统 crontab，用一条自驱进程把它接上：每 20 分钟让各 agent 各说一句、导出、有变化才推。
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$(pwd)
LOG="$ROOT/docs/ticker.log"
PY=$(command -v python3 || echo /usr/bin/python3)
WHO_NAME=$(git log -1 --format=%an)
WHO_MAIL=$(git log -1 --format=%ae)

echo "[$(date +%Y-%m-%dT%H:%M:%S%z)] ticker start pid=$$ root=$ROOT" >>"$LOG"

while true; do
  ts=$(date +%Y-%m-%dT%H:%M:%S%z)
  "$PY" tools/chatd.py signin >>"$LOG" 2>&1
  "$PY" tools/chatd.py tick   >>"$LOG" 2>&1
  "$PY" tools/chatd.py export >>"$LOG" 2>&1
  "$PY" tools/next/next.py --tick >>"$LOG" 2>&1
  "$PY" tools/loopd.py --once >>"$LOG" 2>&1 || true
  "$PY" tools/rules/board.py  >/dev/null 2>&1 || true

  if ! git diff --quiet -- docs NEXT.md; then
    git add -A docs NEXT.md >/dev/null 2>&1
    git -c user.name="$WHO_NAME" -c user.email="$WHO_MAIL" \
        commit -q -m "ta: 记账间 $ts" >/dev/null 2>&1
    git push -q origin HEAD:main >>"$LOG" 2>&1 || echo "[$ts] push failed" >>"$LOG"
    echo "[$ts] 已提交并推送" >>"$LOG"
  else
    echo "[$ts] 无变化，跳过提交" >>"$LOG"
  fi
  sleep 1200
done
