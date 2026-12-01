#!/usr/bin/env bash
# 跑冒烟并等到「完成标记」再收尾，而不是固定等满 N 秒。
#
#   scripts/run_smoke.sh            读到 DONE_MARK 即结束，最多等 LIMIT 秒
#
# 环境变量：QEMU_BIN、SMP（默认 2）、DONE_MARK（默认 p111 clean）、LIMIT（默认 10）
# 说明：固定 sleep 的写法有两个毛病——跑得快时白等，跑得慢时又被截断，
#      而且截断出来的日志"看起来像卡死"，容易误判。等标记才是有意义判据。
set -uo pipefail
cd "$(dirname "$0")/.."

ELF=build/daometa.elf
LOG=build/smoke.log
QEMU_BIN=${QEMU_BIN:-qemu-system-riscv64}
DONE_MARK=${DONE_MARK:-p111 clean}
LIMIT=${LIMIT:-10}
SMP=${SMP:-2}

[ -f "$ELF" ] || { echo "缺少 $ELF，请先 make" >&2; exit 1; }
: > "$LOG"

"$QEMU_BIN" -M virt -smp "$SMP" -m 128M -bios none -kernel "$ELF" \
    -serial "file:$LOG" -display none >/dev/null 2>&1 &
QPID=$!
trap 'kill "$QPID" 2>/dev/null || true' EXIT

t0=$(date +%s%N)
seen=0
while :; do
    if grep -q -- "$DONE_MARK" "$LOG" 2>/dev/null; then seen=1; break; fi
    kill -0 "$QPID" 2>/dev/null || break
    ms=$(( ($(date +%s%N) - t0) / 1000000 ))
    if [ "$ms" -ge $((LIMIT * 1000)) ]; then break; fi
    sleep 0.1
done

kill "$QPID" 2>/dev/null || true
wait "$QPID" 2>/dev/null || true
ms=$(( ($(date +%s%N) - t0) / 1000000 ))
if [ "$seen" = "1" ]; then
    printf '冒烟完成：命中 "%s"，用时 %d.%03d 秒\n' "$DONE_MARK" $((ms / 1000)) $((ms % 1000))
else
    printf '冒烟未完成：%d 秒内未命中 "%s"（日志见 %s）\n' $((ms / 1000)) "$DONE_MARK" "$LOG"
fi
