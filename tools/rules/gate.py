#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# RULES v1.9.0 · 规矩单一事实源：rules/INDEX.md
"""gate —— 规则闸：写账、推账之前先过一遍规则自检

这是 rules/INDEX.md 第〇节「规则前置匹配」的机器实现：
规则没挂到位，就不许动账本。以前靠"人记得先看一眼"，现在靠这道闸。

用法：
  python3 tools/rules/gate.py               # 手动跑一次（要求满眼：无 FAIL、无 SKIP）
  python3 tools/rules/gate.py --allow-skip  # 允许降级（只用于临时排障，写账前不用）
  python3 tools/rules/gate.py --strict      # 找不到 check.py 也算失败

脚本内调用（不得绕过）：
  from gate import rules_gate          # 或 subprocess 调本文件
  if not rules_gate(): sys.exit(7)

约定：
  · 默认 check.py 路径取环境变量 RULES_CHECK，否则找同仓 tools/rules/check.py；
  · 找不到 check.py 时打印 SKIP 并放行（非 --strict），避免把闸做成死锁；
  · 返回 True/False，调用方据此决定是否继续写账。
"""
import os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CHECK = os.path.join(HERE, 'check.py')


def _check_path(extra=()):
    for p in (os.environ.get('RULES_CHECK'), DEFAULT_CHECK) + tuple(extra):
        if p and os.path.isfile(p):
            return p
    return None


def rules_gate(extra=(), strict=False, quiet=False, allow_skip=False, lingdu=None):
    p = _check_path(extra)
    if not p:
        if not quiet:
            print('rules gate: SKIP（找不到 check.py）')
        return not strict
    cmd = [sys.executable, p, '--quiet']
    if not allow_skip:
        cmd.append('--require-full')
    if lingdu:
        cmd += ['--lingdu', lingdu]
    r = subprocess.run(cmd, capture_output=True, text=True)
    out = (r.stdout or r.stderr or '').strip().splitlines()
    if not quiet:
        print('rules gate: ' + (out[-1] if out else '(无输出)'))
    return r.returncode == 0


def main():
    strict = '--strict' in sys.argv
    allow_skip = '--allow-skip' in sys.argv
    lingdu = None
    for i, a in enumerate(sys.argv):
        if a == '--lingdu' and i + 1 < len(sys.argv):
            lingdu = sys.argv[i + 1]
        elif a.startswith('--lingdu='):
            lingdu = a.split('=', 1)[1]
    ok = rules_gate(strict=strict, allow_skip=allow_skip, lingdu=lingdu)
    return 0 if ok else 7


if __name__ == '__main__':
    sys.exit(main())
