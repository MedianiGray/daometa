#!/usr/bin/env bash
# 接力台 · 记账间自驱 ticker
# 云主机上原来的 crontab 两行没了（crontab 被清空），房间就停在 07:20。
# 这里不碰系统 crontab，用一条自驱进程把它接上：每 20 分钟让各 agent 各说一句、导出、有变化才推。
# 用法：bash tools/chatd_tick.sh          # 常驻（setsid 起，脱离会话）
#       bash tools/chatd_tick.sh --once   # 只跑一轮，给 crontab/systemd 用
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$(pwd)
LOG="$ROOT/docs/ticker.log"
PY=$(command -v python3 || echo /usr/bin/python3)
WHO_NAME=$(git log -1 --format=%an)
WHO_MAIL=$(git log -1 --format=%ae)

ONCE=0
[ "${1:-}" = "--once" ] && ONCE=1

echo "[$(date +%Y-%m-%dT%H:%M:%S%z)] ticker start pid=$$ root=$ROOT once=$ONCE" >>"$LOG"

while true; do
  ts=$(date +%Y-%m-%dT%H:%M:%S%z)
  # 先拉：人在 GitHub 网页上改的 docs/chat/inbox.md 靠这一步才落到本地，收件箱才读得到。
  # --autostash：每轮自己也在改 room.jsonl，不带它 pull 会一直报「有未暂存改动」直接失败
  git pull -q --rebase --autostash origin HEAD:main >>"$LOG" 2>&1 || echo "[$(date +%Y-%m-%dT%H:%M:%S%z)] pull failed" >>"$LOG"
  # 反向收：群里人说的话 → 房间（这一步在人说话那条链上，必须在 tick 之前，
  # 否则人说完要等下一轮才被看见）。CLI 代发带「由豆包工作发送」后缀，会被自己剔掉，不会自激。
  "$PY" tools/chatd.py feishu-pull >>"$LOG" 2>&1 || true
  "$PY" tools/chatd.py signin >>"$LOG" 2>&1
  "$PY" tools/chatd.py tick   >>"$LOG" 2>&1
  "$PY" tools/chatd.py export >>"$LOG" 2>&1
  "$PY" tools/next/next.py --tick >>"$LOG" 2>&1
  "$PY" tools/loopd.py --once >>"$LOG" 2>&1 || true
  "$PY" tools/rules/board.py  >/dev/null 2>&1 || true
  # 推回群里：新进房间的话和它的回应，手机上就能看见，不用去翻网页。
  "$PY" tools/chatd.py feishu >>"$LOG" 2>&1 || true

  if ! git diff --quiet -- docs NEXT.md; then
    git add -A docs NEXT.md >/dev/null 2>&1
    git -c user.name="$WHO_NAME" -c user.email="$WHO_MAIL" \
        commit -q -m "ta: 记账间 $ts" >/dev/null 2>&1
    git push -q origin HEAD:main >>"$LOG" 2>&1 || echo "[$ts] push failed" >>"$LOG"
    echo "[$ts] 已提交并推送" >>"$LOG"
  else
    echo "[$ts] 无变化，跳过提交" >>"$LOG"
  fi
  [ "$ONCE" = "1" ] && { echo "[$(date +%Y-%m-%dT%H:%M:%S%z)] 单轮结束" >>"$LOG"; break; }
  # 5 分钟一轮而不是 20 分钟：本机每 10 分钟报心跳，收得慢就会把「活着」看成像「静默」，
  # 而 GitHub 那边 25 分钟不开单就会误报。轮次成本就这样（一次 pull + 几次 python）。
  sleep 300
done
