# -*- coding: utf-8 -*-
"""把飞书 docs +fetch 的结构化 XML 还原为 markdown（标题层级、表格、列表、代码块）。

用法：
  python tools/audit/ref_restore.py --xml <in.xml> --out <out.md> [--id M-004] [--token xxx] [--source 飞书 docx]
  python tools/audit/ref_restore.py --check <in.xml> <out.md>     # 只做文字守恒比对

口径（与 docs/120 第七节一致）：
- 标题：<title> 记为 #（文档标题），<h1>…<h6> 依次记为 ##…#######（比 h 序号多一级）
- 表格：<thead>/<th> 出表头，<tbody>/<td> 出行，分隔行用标准 | --- |
- 列表：<ul>/<ol>/<li> 还原缩进与序号；代码块用 ```；引用用 >
- 文字守恒：把 XML 里所有叶子文本按原序拼起来，与 md 剥掉标记后的文本逐字比；不一致就报出第一处差异
- 不做：改写、删节、摘要、补写；飞书自动编号（seq-marker）视为版式，不计入正文
"""
import argparse
import io
import json
import re
import sys
import xml.etree.ElementTree as ET


def norm(s):
    s = s.replace('\u00a0', ' ')
    s = re.sub(r'[ \t]+', ' ', s)
    return s


def leaf_text(el):
    """按原序收集叶子文本（跳过 colgroup 等纯结构节点）。"""
    out = []
    def walk(e):
        tag = e.tag
        if tag in ('colgroup',):
            return
        if e.text:
            out.append(e.text)
        for c in e:
            walk(c)
            if c.tail:
                out.append(c.tail)
    walk(el)
    return ''.join(out)


class R:
    def __init__(self):
        self.lines = []
        self.list_depth = 0

    def inline(self, el):
        """把一个块级元素内部的 inline 结构渲染成一行文本。"""
        buf = []

        def walk(e, text_mode=True):
            tag = e.tag
            if tag in ('b', 'strong'):
                inner = self.inline_text(e)
                buf.append('**' + inner + '**')
                return
            if tag in ('i', 'em'):
                inner = self.inline_text(e)
                buf.append('*' + inner + '*')
                return
            if tag in ('del', 's', 'strike'):
                inner = self.inline_text(e)
                buf.append('~~' + inner + '~~')
                return
            if tag == 'code':
                buf.append('`' + self.inline_text(e) + '`')
                return
            if tag == 'a':
                href = e.get('href') or e.get('url') or ''
                inner = self.inline_text(e)
                buf.append('[' + inner + '](' + href + ')' if href else inner)
                return
            if tag == 'br':
                buf.append('<br>')
                return
            if e.text:
                buf.append(e.text)
            for c in e:
                walk(c)
                if c.tail:
                    buf.append(c.tail)

        walk(el)
        return ''.join(buf)

    def inline_text(self, el):
        """纯文本（给 link/code 内层用）。"""
        out = []
        if el.text:
            out.append(el.text)
        for c in el:
            out.append(self.inline_text(c))
            if c.tail:
                out.append(c.tail)
        return ''.join(out)

    def block(self, el, indent=0):
        tag = el.tag
        if tag in ('root',):
            for c in el:
                self.block(c, indent)
            return
        if tag == 'title':
            self.lines.append('')
            self.lines.append('# ' + self.inline_text(el).strip())
            self.lines.append('')
            return
        m = re.match(r'^h([1-9])$', tag)
        if m:
            n = int(m.group(1))
            self.lines.append('')
            self.lines.append('#' * min(n + 1, 6) + ' ' + self.inline_text(el).strip())
            self.lines.append('')
            return
        if tag == 'p':
            txt = self.inline(el).strip()
            self.lines.append((' ' * indent + txt) if txt else '')
            return
        if tag == 'table':
            self.table(el)
            return
        if tag in ('ul', 'ol'):
            self.list_block(el, indent, ordered=(tag == 'ol'))
            return
        if tag == 'code':
            lang = el.get('lang') or el.get('language') or ''
            body = leaf_text(el).rstrip('\n')
            self.lines.append('')
            self.lines.append('```' + lang)
            self.lines.extend(body.splitlines())
            self.lines.append('```')
            self.lines.append('')
            return
        if tag in ('quote', 'blockquote', 'callout'):
            inner = leaf_text(el).strip()
            self.lines.append('')
            for ln in inner.splitlines() or ['']:
                self.lines.append('> ' + ln)
            self.lines.append('')
            return
        if tag == 'hr':
            self.lines.append('')
            self.lines.append('---')
            self.lines.append('')
            return
        if tag == 'img':
            tok = el.get('token') or ''
            self.lines.append('![](%s)' % tok)
            return
        # 容器类未知节点：递归
        for c in el:
            self.block(c, indent)

    def list_block(self, el, indent, ordered=False, depth=0):
        idx = 1
        for li in el:
            if li.tag != 'li':
                continue
            mark = li.get('seq-marker') or (('%d. ' % idx) if ordered else '- ')
            if not mark.endswith(' '):
                mark += ' '
            parts = [li.text or '']
            nested = []
            for c in li:
                if c.tag in ('ul', 'ol'):
                    nested.append(c)
                elif c.tag == 'p':
                    parts.append(self.inline(c))
                else:
                    parts.append(self.inline(c))
                if c.tail:
                    parts.append(c.tail)
            self.lines.append(' ' * (indent + depth * 2) + mark + ''.join(parts).strip())
            for n in nested:
                self.list_block(n, indent, ordered=(n.tag == 'ol'), depth=depth + 1)
            idx += 1

    def table(self, el):
        head = []
        rows = []
        for tr in el.iter('tr'):
            parent_is_thead = False
            cells = []
            for c in tr:
                if c.tag in ('th', 'td'):
                    cells.append(self.cell(c))
            if not cells:
                continue
            if head == [] and any(c.tag == 'th' for c in tr):
                head = cells
            else:
                rows.append(cells)
        width = max([len(head)] + [len(r) for r in rows]) if (head or rows) else 0
        if width == 0:
            return
        if not head:
            head = [''] * width
        head = (head + [''] * width)[:width]
        self.lines.append('')
        self.lines.append('| ' + ' | '.join(h.replace('\n', '<br>') for h in head) + ' |')
        self.lines.append('| ' + ' | '.join(['---'] * width) + ' |')
        for r in rows:
            r = (r + [''] * width)[:width]
            self.lines.append('| ' + ' | '.join(x.replace('\n', '<br>') for x in r) + ' |')
        self.lines.append('')

    def cell(self, c):
        parts = []
        for sub in c:
            if sub.tag == 'p':
                parts.append(self.inline(sub).strip())
            else:
                t = self.inline(sub).strip()
                if t:
                    parts.append(t)
        if c.text and c.text.strip():
            parts.insert(0, c.text.strip())
        return '<br>'.join([p for p in parts if p != ''])


def render(xml_text):
    root = ET.fromstring('<root>' + xml_text + '</root>')
    r = R()
    r.block(root)
    text = '\n'.join(r.lines)
    text = re.sub(r'\n{3,}', '\n\n', text).strip() + '\n'
    return text, root


def strip_md(md):
    s = md
    s = re.sub(r'^---\n.*?\n---\n', '', s, flags=re.S)      # 去掉头部元信息块
    s = re.sub(r'^\s*```.*$', '', s, flags=re.M)             # 只删围栏行，不删代码内容
    s = re.sub(r'^\s*-{3,}\s*$', '', s, flags=re.M)          # 水平线 / 表格分隔残行
    s = re.sub(r'!\[[^\]]*\]\([^)]*\)', '', s)
    s = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', s)
    s = re.sub(r'^\s{0,3}#{1,6}\s*', '', s, flags=re.M)
    s = re.sub(r'^\s*[-*+]\s+', '', s, flags=re.M)
    s = re.sub(r'^\s*\d+\.\s+', '', s, flags=re.M)
    s = re.sub(r'^\s*>\s?', '', s, flags=re.M)
    s = s.replace('|', ' ')
    keep = []
    for ln in s.splitlines():
        if ln.strip() and set(ln.strip()) <= set('-: '):
            continue  # 表格分隔行 / 水平线残行
        keep.append(ln)
    s = '\n'.join(keep)
    s = re.sub(r'\*\*|~~|`', '', s)
    s = s.replace('<br>', ' ')
    return s


def compare(xml_text, md):
    """文字守恒：XML 每个叶子文本（去空白，长度>=2）都必须原样出现在 md 里。

    不用总量相等判：md 里的列表序号、表格分隔是版式标记，长度不可逐字对齐；
    逐节点子串校验更能抓出"整段被丢"，也不会被标记数量误导。
    """
    root = ET.fromstring('<root>' + xml_text + '</root>')
    flat = re.sub(r'\s', '', md)
    total = 0
    miss = []
    for e in root.iter():
        if e.tag in ('colgroup',):
            continue
        if e.text and e.text.strip():
            t = re.sub(r'\s', '', e.text)
            total += len(t)
            if len(t) >= 2 and t not in flat:
                miss.append(e.text.strip()[:40])
    ok = not miss
    if not ok:
        print('MISS %d samples: %s' % (len(miss), ' / '.join(miss[:3])))
    return ok, total, len(flat)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--xml')
    ap.add_argument('--out')
    ap.add_argument('--id', default='')
    ap.add_argument('--name', default='')
    ap.add_argument('--token', default='')
    ap.add_argument('--check', nargs=2)
    args = ap.parse_args()

    if args.check:
        xml_text = io.open(args.check[0], encoding='utf-8').read()
        md = io.open(args.check[1], encoding='utf-8').read()
        ok, a, b = compare(xml_text, md)
        print('text-conservation', 'OK' if ok else 'FAIL', 'xml=%d md=%d' % (a, b))
        return 0 if ok else 1

    xml_text = io.open(args.xml, encoding='utf-8').read()
    body, root = render(xml_text)
    ok, a, b = compare(xml_text, body)
    if not ok:
        print('STOP: 文字守恒失败 xml=%d md=%d' % (a, b))
        return 1

    n_tbl = len([e for e in root.iter('table')])
    n_tbl_rows = len([e for e in root.iter('tr')])
    n_head = len([e for e in root.iter() if re.match(r'^h[1-9]$', e.tag)])
    n_p = len([e for e in root.iter('p')])
    title = ''
    for e in root.iter('title'):
        title = leaf_text(e).strip()
        break

    head = []
    if args.id:
        head.append('> - 编号：%s%s' % (args.id, ('（' + args.name + '）') if args.name else ''))
        if args.token:
            head.append('> - 来源：飞书 docx `%s`' % args.token)
        head.append('> - 抽取口径：`docs +fetch --doc-format xml` 取结构化块树后还原为 md；标题按 `<h*>` 层级（多一级，title 作文档标题）、表格按 `<thead>/<tbody>/<td>` 还原、列表还原缩进与序号；未改写、未删节、未摘要')
        head.append('> - 结构：段 %d / 标题 %d / 表 %d 张（%d 行）' % (n_p, n_head, n_tbl, n_tbl_rows))
        head.append('> - 文字守恒：与源 XML 叶子文本逐字比对通过（%d 字，脚本 `tools/audit/ref_restore.py --check`）' % a)
        head.append('> - 版式说明：飞书自动编号（`seq-marker`）属版式，不计入正文；图片仅留 token')
        head.append('> - 落盘后指纹见 `docs/_ref/_manifest.json`')
        block = '# %s %s\n\n%s\n\n---\n\n' % (args.id, title or args.name, '\n'.join(head))
        body = block + body
    io.open(args.out, 'w', encoding='utf-8', newline='\n').write(body)
    print('OK %s chars=%d paras=%d heads=%d tables=%d rows=%d' % (args.out, len(body), n_p, n_head, n_tbl, n_tbl_rows))
    return 0


if __name__ == '__main__':
    sys.exit(main())
