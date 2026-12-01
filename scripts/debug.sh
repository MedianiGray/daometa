#!/usr/bin/env bash
# 一键调试：起 QEMU（停住等 gdb）→ gdb-multiarch 连接 → 停在 main
#
#   scripts/debug.sh           交互式（TUI 风格纯命令行）
#   scripts/debug.sh --batch   非交互自检：连上、命中 main、打印现场、退出
#
# 环境变量：GDB_PORT 端口（默认 1234）、QEMU_BIN、GDB_BIN
set -euo pipefail
cd "$(dirname "$0")/.."

ELF=build/daometa.elf
QEMU_BIN=${QEMU_BIN:-qemu-system-riscv64}
GDB_BIN=${GDB_BIN:-gdb-multiarch}
PORT=${GDB_PORT:-1234}
LOG=${SERIAL_LOG:-build/debug_serial.log}
MODE=${1:-interactive}

[ -f "$ELF" ] || { echo "缺少 $ELF，请先 make" >&2; exit 1; }
command -v "$GDB_BIN" >/dev/null || { echo "缺少 $GDB_BIN，请先 apt-get install gdb-multiarch" >&2; exit 1; }
command -v "$QEMU_BIN" >/dev/null || { echo "缺少 $QEMU_BIN，请把 xPack QEMU 加入 PATH" >&2; exit 1; }

"$QEMU_BIN" -M virt -m 128M -bios none -kernel "$ELF" \
    -serial "file:$LOG" -display none -gdb "tcp::$PORT" -S >/dev/null 2>&1 &
QPID=$!
trap 'kill "$QPID" 2>/dev/null || true' EXIT

# 等 gdb 端口就绪，最多 5 秒
for _ in $(seq 1 50); do
    if (exec 3<>"/dev/tcp/127.0.0.1/$PORT") 2>/dev/null; then break; fi
    sleep 0.1
done

# 注意两点：ELF 必须排在 -ex 之前（否则执行 -ex 时符号表还没加载）；
# 含空格的命令必须整体作为一个参数传，不能用变量拼接后被分词拆散。
if [ "$MODE" = "--batch" ]; then
    "$GDB_BIN" -q -batch "$ELF" -x scripts/kernel.gdb \
        -ex "target remote :$PORT" \
        -ex "break main" -ex "continue" \
        -ex "irq" -ex "tasks" -ex "cur" \
        -ex "detach" -ex "quit"
else
    echo "已连到 QEMU :$PORT，停在 main。常用命令：tasks / cur / irq / trapframe / c / si / bt"
    "$GDB_BIN" -q "$ELF" -x scripts/kernel.gdb \
        -ex "target remote :$PORT" \
        -ex "break main" -ex "continue"
fi
