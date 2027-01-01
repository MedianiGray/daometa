#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# RULES v1.2.0 · 规矩单一事实源：rules/INDEX.md
"""rules_check —— 规则单源自检（机器可核，替掉"靠人记住"）

校验六项，任一 FAIL 即退出码 1：
  1 必需分册齐（INDEX/collab/ingest/deliver/naming）
  2 版本号一致（INDEX 顶部 = 各分册 = 脚本挂载）
  3 INDEX 有"请求经过规则的路径"一节
  4 daometa/HANDOFF.md 有指针
  5 lingdu/AGENTS.md 有指针（离线时 SKIP）
  6 lingdu/tools/q/*.py 都挂规则版本号（离线时 SKIP）

用法：
  python3 tools/rules/check.py            # 在 daometa 仓根跑
  python3 tools/rules/check.py --quiet    # 只打结论
"""
import argparse, glob, os, re, sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
REQUIRED = ['INDEX.md', 'collab.md', 'ingest.md', 'deliver.md', 'naming.md']
VER_RE = re.compile(r'RULES v(\d+\.\d+\.\d+)')

rows = []


def chk(name, ok, detail=''):
    rows.append((name, bool(ok), detail))
    return ok


def read(p):
    try:
        return open(p, encoding='utf-8').read()
    except Exception:
        return ''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default=ROOT)
    ap.add_argument('--lingdu', default='/home/user/work/lingdu')
    ap.add_argument('--quiet', action='store_true')
    a = ap.parse_args()
    root, lingdu = a.root, a.lingdu
    rd = os.path.join(root, 'rules')

    # 1 分册齐
    miss = [f for f in REQUIRED if not os.path.isfile(os.path.join(rd, f))]
    chk('1 分册齐', not miss, '缺 ' + ','.join(miss) if miss else '%d/%d' % (len(REQUIRED) - len(miss), len(REQUIRED)))

    # 2 版本一致
    idx = read(os.path.join(rd, 'INDEX.md'))
    m = VER_RE.search(idx)
    ver = m.group(1) if m else None
    bad = []
    for f in REQUIRED[1:]:
        s = read(os.path.join(rd, f))
        mm = VER_RE.search(s)
        if not mm or (ver and mm.group(1) != ver):
            bad.append('%s=%s' % (f, mm.group(1) if mm else '无'))
    chk('2 分册版本一致', ver and not bad, ('INDEX=%s ' % ver) + ('；不一致 ' + ', '.join(bad) if bad else ''))

    # 3 请求路径一节
    chk('3 请求路径在', ('请求经过规则的路径' in idx) and ('前置匹配' in idx), 'INDEX 第〇节')

    # 4 HANDOFF 指针
    h = read(os.path.join(root, 'HANDOFF.md'))
    chk('4 HANDOFF 指针', 'rules/INDEX.md' in h, 'HANDOFF.md')

    # 5/6 lingdu 侧（离线 SKIP）
    if os.path.isdir(lingdu):
        ag = read(os.path.join(lingdu, 'AGENTS.md'))
        chk('5 lingdu AGENTS 指针', 'rules/INDEX.md' in ag if ag else False, 'AGENTS.md')
        py = sorted(glob.glob(os.path.join(lingdu, 'tools', 'q', '*.py')))
        wrong = [os.path.basename(p) for p in py if ver and ('RULES v' + ver) not in read(p)]
        chk('6 q 脚本挂版本', bool(py) and not wrong,
            '缺版本号 ' + ','.join(wrong) if wrong else '%d 个脚本全挂 v%s' % (len(py), ver))
    else:
        chk('5 lingdu AGENTS 指针', True, 'SKIP（lingdu 副本不在）')
        chk('6 q 脚本挂版本', True, 'SKIP（lingdu 副本不在）')

    fail = [r for r in rows if not r[1]]
    if not a.quiet:
        for n, ok, d in rows:
            print('  %s %-18s %s' % ('PASS' if ok else 'FAIL', n, d))
    print('RULES v%s · %d/%d PASS%s' % (ver or '?', len(rows) - len(fail), len(rows),
                                        '' if not fail else ' · FAIL: ' + ', '.join(x[0] for x in fail)))
    return 0 if not fail else 1


if __name__ == '__main__':
    sys.exit(main())
