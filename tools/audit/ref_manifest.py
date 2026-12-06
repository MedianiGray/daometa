# -*- coding: utf-8 -*-
"""重算 docs/_ref/_manifest.json 的正文指纹（改过镜像正文或头部之后必须跑）。

只改 sha256 与 chars，origin / paragraphs 等说明字段原样保留；
新增或删除正文文件时，报出来让人决定要不要补条目，不擅自增删。

用法：
    python tools/audit/ref_manifest.py            # 重算并写回
    python tools/audit/ref_manifest.py --check    # 只比对，不写；有差异退出码 1
"""
from __future__ import print_function

import argparse
import hashlib
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
REF = os.path.join(REPO, 'docs', '_ref')
MANIFEST = os.path.join(REF, '_manifest.json')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true')
    args = ap.parse_args()

    man = json.load(io.open(MANIFEST, encoding='utf-8-sig'))
    listed = set()
    changed = 0
    for e in man['entries']:
        p = os.path.join(REPO, e['path'].replace('/', os.sep))
        listed.add(os.path.normcase(os.path.abspath(p)))
        if not os.path.exists(p):
            print('MISSING  %s  %s' % (e['id'], e['path']))
            changed += 1
            continue
        text = io.open(p, encoding='utf-8').read()
        sha = hashlib.sha256(text.encode('utf-8')).hexdigest()
        if sha != e['sha256'] or len(text) != e['chars']:
            changed += 1
            print('%s chars %s->%d sha %s->%s' % (
                e['id'], e.get('chars'), len(text), e.get('sha256', '')[:12], sha[:12]))
        e['sha256'] = sha
        e['chars'] = len(text)

    for name in sorted(os.listdir(REF)):
        if not name.lower().endswith('.md') or name == 'README.md':
            continue
        p = os.path.abspath(os.path.join(REF, name))
        if os.path.normcase(p) not in listed:
            print('UNLISTED %s（清单里没有，决定是否补条目）' % name)
            changed += 1

    if args.check:
        print('dirty=%d' % changed)
        return 1 if changed else 0

    io.open(MANIFEST, 'w', encoding='utf-8', newline='\n').write(
        json.dumps(man, ensure_ascii=False, indent=2) + '\n')
    print('manifest rewritten, entries=%d, changed=%d' % (len(man['entries']), changed))
    return 0


if __name__ == '__main__':
    sys.exit(main())
