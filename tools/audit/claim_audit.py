# -*- coding: utf-8 -*-
"""claim_audit.py —— 完成声明的凭证核验（判据一的可执行版）

两个模式：

1) 默认：扫 `docs/` 里的**推送 / 同步类完成声明**，判断同一行（或其上一行）
   有没有凭证（commit 短号 / 反引号路径 / URL）。不计入：成熟度标签（已落地、
   已归档是 `docs/70` 的取值）、元话语与引文、同形异义的"同步"（同步原语）。

2) `--log`：逐条扫 `docs/01-版本演进日志.md` 的版本条目，统计
   「有几条写了产物路径」「有几条写了 commit 短号」。条目是最典型的完成声明，
   它该带的两样凭证就是路径与 commit。

两者都是**报告器**，不是闸门：历史条目按当时惯例写成，不追溯改判；它把
"完成声明有没有凭证"变成一个可数的数，不靠记性。

用法：
  python tools/audit/claim_audit.py
  python tools/audit/claim_audit.py --json tools/audit/out/claims.json
  python tools/audit/claim_audit.py --log
"""
import io
import json
import os
import re
import sys

CLAIM = re.compile(u'(已推送|已同步|仓库同步完成|已提交并推送|提交记录已追加|已提交到|提交并推送|推送至)')
CRED = re.compile(u'([0-9a-f]{7,40})|(`[^`]*(docs/|tools/|\\.git/)[^`]*`)|(https?://)')
META = re.compile(u'(凡说|声明了|这句话|不计|当作引文)')
HASH = re.compile(u'`[0-9a-f]{7,40}`|(?:commit|提交凭证|提交)[^\\n]{0,12}[0-9a-f]{7,40}')
PATH = re.compile(u'`[^`]*(docs/|tools/|firmware/)[^`]*`|https?://')
QUOTES = u'"\u201c\u2018 '


def is_quote(line, pos):
    return pos > 0 and line[pos - 1] in QUOTES


def scan(root='docs'):
    stat = {'total': 0, 'backed': [], 'bare': [], 'meta': 0}
    for dirpath, _, names in os.walk(root):
        if '_ref' in dirpath.replace('\\', '/').split('/'):
            continue
        for n in sorted(names):
            if not n.endswith('.md'):
                continue
            if n.startswith('117-'):
                continue  # 117 通篇在讨论"仓库同步完成"这句话本身
            p = os.path.join(dirpath, n)
            try:
                lines = io.open(p, encoding='utf-8').read().split('\n')
            except Exception:
                continue
            for i, ln in enumerate(lines):
                m = CLAIM.search(ln)
                if not m:
                    continue
                if META.search(ln) or is_quote(ln, m.start()):
                    stat['meta'] += 1
                    continue
                stat['total'] += 1
                window = (lines[i - 1] + '\n' if i > 0 else '') + ln
                rec = {'file': p.replace('\\', '/'), 'line': i + 1, 'text': ln.strip()[:160]}
                (stat['backed'] if CRED.search(window) else stat['bare']).append(rec)
    return stat


def scan_log(path='docs/01-版本演进日志.md'):
    lines = io.open(path, encoding='utf-8').read().split('\n')
    heads = [i for i, l in enumerate(lines) if l.startswith('## ')]
    entries = []
    for k, i in enumerate(heads):
        end = heads[k + 1] if k + 1 < len(heads) else len(lines)
        body = '\n'.join(lines[i:end])
        entries.append({
            'title': lines[i][3:].strip()[:70],
            'line': i + 1,
            'has_path': bool(PATH.search(body)),
            'has_hash': bool(HASH.search(body)),
        })
    return entries


def main():
    if '--log' in sys.argv:
        es = scan_log()
        n = len(es)
        np_ = sum(1 for e in es if e['has_path'])
        nh = sum(1 for e in es if e['has_hash'])
        print('# 演进日志条目凭证覆盖')
        print('- 条目数：%d' % n)
        print('- 写了产物路径：%d' % np_)
        print('- 写了 commit 短号：%d' % nh)
        print('- 两样都没有：%d' % sum(1 for e in es if not e['has_path'] and not e['has_hash']))
        for e in es:
            if not e['has_hash']:
                print('    ? %s:%d | %s' % ('docs/01-版本演进日志.md', e['line'], e['title']))
        if '--json' in sys.argv:
            out = sys.argv[sys.argv.index('--json') + 1]
            io.open(out, 'w', encoding='utf-8').write(
                json.dumps({'entries': n, 'with_path': np_, 'with_hash': nh, 'detail': es},
                           ensure_ascii=False, indent=2))
            print('JSON -> %s' % out)
        return

    s = scan()
    print('# 完成声明凭证核验（推送 / 同步类）')
    print('- 真实声明：%d' % s['total'])
    print('- 有凭证：%d' % len(s['backed']))
    print('- 裸声明：%d' % len(s['bare']))
    print('- 引用 / 元话语（不计入）：%d' % s['meta'])
    for r in s['backed'][:12]:
        print('    ok %s:%d | %s' % (r['file'], r['line'], r['text'][:110]))
    for r in s['bare']:
        print('    ? %s:%d | %s' % (r['file'], r['line'], r['text']))
    if '--json' in sys.argv:
        out = sys.argv[sys.argv.index('--json') + 1]
        io.open(out, 'w', encoding='utf-8').write(json.dumps(s, ensure_ascii=False, indent=2))
        print('JSON -> %s' % out)


if __name__ == '__main__':
    main()
