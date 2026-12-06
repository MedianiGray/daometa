#!/bin/sh
# 静态分析入口：cppcheck 优先用系统装的，其次用用户目录的便携副本；
# 便携副本启动时报「std.cfg 找不到」时，把随包带的 cfg 补到二进制写死的路径
# （用户目录持久、系统层可能被快照还原，因此每次都要自检一次）。
set -e
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

PORTABLE=/home/user/toolchains/cppcheck
DATA=/usr/lib/x86_64-linux-gnu/cppcheck/cfg

BIN=$(command -v cppcheck 2>/dev/null || true)
if [ -z "$BIN" ] || [ ! -x "$BIN" ]; then
    BIN=$PORTABLE/usr/bin/cppcheck
    LD_LIBRARY_PATH=$PORTABLE/usr/lib/x86_64-linux-gnu
    export LD_LIBRARY_PATH
fi

if [ ! -f "$DATA/std.cfg" ] && [ -d "$PORTABLE/usr/lib/x86_64-linux-gnu/cppcheck/cfg" ]; then
    sudo -n mkdir -p "$DATA" 2>/dev/null || true
    sudo -n cp -r "$PORTABLE/usr/lib/x86_64-linux-gnu/cppcheck/cfg/." "$DATA/" 2>/dev/null || true
fi

# 道元闸门（D-CHECK）：文件行数、模块可逆入口、禁止动态分配、断言账
# make static-check 已先跑过 dao-check，传 --skip-dao 避免同一份报告打两遍
if [ "$1" != "--skip-dao" ]; then
    PY=python3
    command -v python3 >/dev/null 2>&1 || PY=python
    "$PY" tools/dao/daocheck.py || exit 1
fi

exec "$BIN" --enable=warning,performance,portability --error-exitcode=1 -q \
    --std=c11 --suppressions-list=scripts/cppcheck.supp \
    -I firmware/hal -I firmware/mm -I firmware/cap -I firmware/task \
    -I firmware/ipc -I firmware/dev -I firmware/drv -I firmware/bus \
    -I firmware/mon -I firmware/sync firmware/
