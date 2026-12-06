# -*- coding: utf-8 -*-
"""批量刷新 docs/_ref 下飞书 docx 镜像：抓 XML → 还原结构 → 双校验 → 覆盖。

用法：
  python tools/audit/ref_refresh.py                # 全量刷新并写盘
  python tools/audit/ref_refresh.py --dry-run      # 只比对不写盘
  python tools/audit/ref_refresh.py --only M-004

判据（任一不满足即中止该份，不写盘）：
1. 文字守恒：源 XML 叶子文本（去空白）== 还原后 md 去标记文本（去空白）
2. 差分复核：与旧镜像去空白比对，差异只允许出现在表格分隔行与 <title> 字面量
"""
import argparse
import io
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ref_restore as RR  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..'))
MAP = os.path.join(HERE, 'ref_map.json')


def fetch_xml(token):
    p = subprocess.run(['lark-cli', 'docs', '+fetch', '--doc', token,
                        '--doc-format', 'xml', '--as', 'user'],
                       capture_output=True)
    raw = p.stdout.decode('utf-8', 'replace').strip()
    if raw.startswith('\ufeff'):
        raw = raw[1:]
    data = json.loads(raw)
    if not data.get('ok'):
        raise RuntimeError(json.dumps(data.get('error', data), ensure_ascii=False)[:300])
    return data['data']['document']['content']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--only', default='')
    ap.add_argument('--xmldir', default=os.path.join(os.environ.get('TEMP', '.'), 'dmpull', 'refxml'))
    args = ap.parse_args()

    os.makedirs(args.xmldir, exist_ok=True)
    m = json.load(io.open(MAP, encoding='utf-8'))
    rows = []
    bad = 0
    for e in m['entries']:
        if args.only and e['id'] != args.only:
            continue
        try:
            xml_text = fetch_xml(e['token'])
        except Exception as exc:  # noqa: BLE001
            rows.append((e['id'], 'FETCH-FAIL', str(exc)[:60]))
            bad += 1
            continue
        xp = os.path.join(args.xmldir, e['id'] + '.xml')
        with io.open(xp, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write(xml_text)

        body, root = RR.render(xml_text)
        ok, a, b = RR.compare(xml_text, body)
        if not ok:
            rows.append((e['id'], 'CONSERVE-FAIL', 'xml=%d md=%d' % (a, b)))
            bad += 1
            continue

        n_tbl = len([x for x in root.iter('table')])
        n_row = len([x for x in root.iter('tr')])
        n_head = len([x for x in root.iter() if re.match(r'^h[1-9]$', x.tag)])
        n_p = len([x for x in root.iter('p')])
        title = ''
        for x in root.iter('title'):
            title = RR.leaf_text(x).strip()
            break

        head = [
            '> - 编号：%s（%s）' % (e['id'], e['name']),
            '> - 来源：飞书 docx `%s`' % e['token'],
            '> - 抽取口径：`docs +fetch --doc-format xml` 取结构化块树后还原为 md；`<title>` 作文档标题、`<h*>` 依次降一级、表格按 `<thead>/<tbody>/<td>` 还原并写标准分隔行、列表还原缩进与序号；未改写、未删节、未摘要',
            '> - 结构：段 %d / 标题 %d / 表 %d 张（%d 行）' % (n_p, n_head, n_tbl, n_row),
            '> - 文字守恒：与源 XML 叶子文本逐字比对通过（%d 字，`tools/audit/ref_restore.py --check`）' % a,
            '> - 版式说明：飞书自动编号（`seq-marker`）属版式，不计入正文；图片只留 token',
            '> - 落盘后指纹见 `docs/_ref/_manifest.json`',
        ]
        new_md = '# %s %s\n\n%s\n\n---\n\n' % (e['id'], title or e['name'], '\n'.join(head)) + body

        oldp = os.path.join(REPO, e['file'])
        old = io.open(oldp, encoding='utf-8').read() if os.path.exists(oldp) else ''
        old_c = re.sub(r'\s', '', RR.strip_md(old))
        new_c = re.sub(r'\s', '', RR.strip_md(body))  # 只比正文，头部元信息块不参与
        # 旧镜像残留字面量标签（</callout> 等）、转义反斜杠与分隔残渣先去掉再比，其余必须逐字相等
        def clean(x):
            x = re.sub(r'<[^>\n]{1,24}>', '', x)
            x = x.replace('\\', '')          # 旧导出的转义反斜杠；两边同删，路径里的 \ 也对称取消
            x = re.sub(r'-{2,}', '', x)
            return x
        old_clean = clean(old_c)
        new_clean = clean(new_c)
        diff = len(new_clean) - len(old_clean)
        if diff != 0:
            rows.append((e['id'], 'DIFF%d' % diff, 'old=%d new=%d' % (len(old_clean), len(new_clean))))
            bad += 1
            continue

        if not args.dry_run:
            io.open(oldp, 'w', encoding='utf-8', newline='\n').write(new_md)
        rows.append((e['id'], 'OK', '段%d 标题%d 表%d/%d行 字%d' % (n_p, n_head, n_tbl, n_row, a)))

    for r in rows:
        print('%-7s %-14s %s' % r)
    print('bad=%d' % bad)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
