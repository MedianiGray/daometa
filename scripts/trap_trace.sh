#!/usr/bin/env bash
# 把 QEMU `-d int` 日志反解析成"哪条指令触发了什么陷阱、对应哪个函数哪一行"
#
#   scripts/trap_trace.sh [日志文件]
#
# 环境变量：ADDR2LINE（默认取 xPack 的）、ELF（默认 build/daometa.elf）、LAST（默认 20 条）
set -euo pipefail
cd "$(dirname "$0")/.."

LOG=${1:-build/trap.log}
ELF=${ELF:-build/daometa.elf}
ADDR2LINE=${ADDR2LINE:-riscv-none-elf-addr2line}
LAST=${LAST:-20}

[ -f "$LOG" ] || { echo "缺少日志 $LOG，请先 make trace" >&2; exit 1; }
[ -f "$ELF" ] || { echo "缺少 $ELF，请先 make" >&2; exit 1; }
command -v "$ADDR2LINE" >/dev/null || { echo "缺少 $ADDR2LINE" >&2; exit 1; }

echo "── 陷阱分类统计 ──"
grep -o 'desc=[a-z_]*' "$LOG" | sort | uniq -c | sort -rn | awk '{printf "  %-28s %s 次\n", $2, $1}'

echo "── 最后 $LAST 条（epc → 函数:行）──"
grep -o "async:[01], cause:[0-9a-f]*,[^,]*epc:0x[0-9a-f]*,[^,]*, desc=[a-z_]*" "$LOG" \
  | sed -E 's/.*async:([01]), cause:[0-9a-f]*, epc:0x([0-9a-f]*), .*desc=([a-z_]*)/\1 \2 \3/' \
  | tail -n "$LAST" \
  | while read -r async epc desc; do
        loc=$("$ADDR2LINE" -f -e "$ELF" "0x$epc" | paste -sd' ' -)
        # 去掉构建机的绝对路径前缀与 discriminator 噪声，只留 文件:行 可读位置
        loc=$(printf '%s' "$loc" | sed -E 's#(^| )[^ ]*/daometa/#\1#g; s# \(discriminator [0-9]+\)##g')
        case "$desc" in
            m_timer)       tag="时钟中断" ;;
            machine_ecall) tag="主动让出" ;;
            *)             tag="异常" ;;
        esac
        printf "  %-8s %-16s 0x%s  %s\n" "$tag" "$desc" "$epc" "$loc"
    done
