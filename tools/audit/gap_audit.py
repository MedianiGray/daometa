# -*- coding: utf-8 -*-
"""缺口闸门：docs/121 缺口台账 + 白名单 + 登记册 三处一致性检查。

用法：
    python tools/audit/gap_audit.py            # 报告
    python tools/audit/gap_audit.py --strict   # 有问题退出码 1（pre-commit 用这个）

检查项：
  1 台账存在且章节齐全，第一节表头 6 列、类型取值合法、真缺口的证据/取法/复查日期非空
  2 第一节编号与 tools/audit/external_allow.txt 双向一致（缺一边就报）
  3 docs/70 登记册里位置写"未取得"的编号，必须在台账第一节有一行
  4 全仓散落检查："未取得"只许出现在台账与被豁免的记录类文件里，别处必须写"见 docs/121"
  5 R-008 复发检查：摘要件不得再出现"截图中未显示/未补写"，且六国与"提瓦特的神明几乎没有被人类推翻"须在文
"""
from __future__ import print_function

import io
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(ROOT)  # tools/audit -> repo root
LEDGER = os.path.join(ROOT, "docs", "121-缺口台账.md")
ALLOW = os.path.join(ROOT, "tools", "audit", "external_allow.txt")
REG = os.path.join(ROOT, "docs", "70-里程碑核心文件登记册.md")
DOCS = os.path.join(ROOT, "docs")

TYPES = ("真缺口", "已闭合", "假边界已撤")
REQ_COLS = ["编号", "缺口内容", "类型", "证据", "取法 / 归属", "复查日期"]
# 记录类文件豁免第 4 项（这些文件本身就在记录缺口的历史）
EXEMPT = {
    "docs/01-版本演进日志.md",
    "docs/70-里程碑核心文件登记册.md",   # 登记册是缺口的第二个出口，由第 3 项单独查
    "docs/81-资料清账.md",
    "docs/116-全量资料体检-断链与外部依据台账.md",
    "docs/117-检讨-依据丢失与不再犯的判据.md",
    "docs/120-底本落盘与指纹闸.md",
    "docs/121-缺口台账.md",
}


def read(p):
    with io.open(p, encoding="utf-8") as f:
        return f.read()


def split_cells(line):
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def is_sep(line):
    return bool(re.match(r"^\s*\|[\s:\-\|]+\|\s*$", line))


def section_lines(text, start_kw, end_kw):
    lines = text.splitlines()
    out, on = [], False
    for ln in lines:
        if ln.startswith("## ") and start_kw in ln:
            on = True
            continue
        if on and ln.startswith("## ") and (end_kw is None or end_kw in ln):
            break
        if on:
            out.append(ln)
    return out


def table_rows(lines):
    """返回 (header_cells, [row_cells...])，跳过表头分隔行。"""
    header, rows = None, []
    for ln in lines:
        if not ln.strip().startswith("|"):
            if header and rows:
                break
            continue
        if is_sep(ln):
            continue
        cells = split_cells(ln)
        if header is None:
            header = cells
            continue
        rows.append(cells)
    return header, rows


def main():
    errs = []
    if not os.path.isfile(LEDGER):
        print("FAIL 缺少 docs/121-缺口台账.md。缺口没有唯一出口，等于没有闸门。")
        return 1

    text = read(LEDGER)
    for sec in ("一、当前仍开放的缺口", "二、已核、不计入缺口的情形", "三、已闭合", "四、这张表怎么维护"):
        if sec not in text:
            errs.append("台账缺章节：%s" % sec)

    # 1 第一节
    s1 = section_lines(text, "一、当前仍开放的缺口", "二、")
    header, rows = table_rows(s1)
    if header is None:
        errs.append("第一节无表格")
        open_ids = []
    else:
        if [h.replace(" ", "") for h in header] != [c.replace(" ", "") for c in REQ_COLS]:
            # 允许表头在列名后加注明，如"证据（三项检索：仓库 / 云盘 / 对话界面）"
            ok = True
            for h, c in zip(header, REQ_COLS):
                if not h.replace(" ", "").startswith(c.replace(" ", "")):
                    ok = False
                    break
            if not ok:
                errs.append("第一节表头不符，应为：%s；实为：%s" % (" | ".join(REQ_COLS), " | ".join(header)))
        open_ids = []
        for r in rows:
            if len(r) != 6:
                errs.append("第一节行宽 %d≠6：%s" % (len(r), " | ".join(r)[:80]))
                continue
            gid, content, gtype, ev, fix, date = r
            open_ids.append(re.split(r"[（(]", gid)[0].strip())
            if gtype not in TYPES:
                errs.append("%s 类型取值非法：%s（只许 %s）" % (gid, gtype, "/".join(TYPES)))
            if not content or len(content) < 4:
                errs.append("%s 缺口内容为空或过短" % gid)
            if not ev or len(ev) < 10:
                errs.append("%s 证据列太薄，必须写仓库/云盘/对话界面三处检索结果" % gid)
            if not fix or len(fix) < 4:
                errs.append("%s 取法/归属为空" % gid)
            if not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
                errs.append("%s 复查日期格式应为 YYYY-MM-DD，实为：%s" % (gid, date))

    # 2 白名单双向一致
    allow_ids = []
    if os.path.isfile(ALLOW):
        for ln in read(ALLOW).splitlines():
            s = ln.strip()
            if not s or s.startswith("#"):
                continue
            m = re.match(r"^([A-Z]+-\d+)", s)
            if m:
                allow_ids.append(m.group(1))
    else:
        errs.append("缺少 tools/audit/external_allow.txt")
    for i in allow_ids:
        if i not in open_ids:
            errs.append("白名单有 %s，但台账第一节没有对应真缺口（要么补行，要么销号）" % i)
    for i in open_ids:
        if i not in allow_ids:
            errs.append("台账第一节有 %s，但白名单没有（外挂依据必须机器可读）" % i)

    # 3 登记册"未取得"行必须在台账
    if os.path.isfile(REG):
        for ln in read(REG).splitlines():
            if "未取得" in ln and ln.strip().startswith("|"):
                if "摘掉" in ln or "已不再" in ln or "已落地" in ln:
                    continue
                cells = split_cells(ln)
                if cells:
                    rid = re.split(r"[（(|\s]", cells[0])[0].strip()
                    if rid.startswith(("R-", "M-")) and rid not in open_ids:
                        errs.append("登记册 %s 写着未取得，台账第一节没有这一行" % rid)
    else:
        errs.append("缺少 docs/70-里程碑核心文件登记册.md")

    # 4 散落检查
    stray = []
    for dp, dn, fns in os.walk(DOCS):
        for fn in fns:
            if not fn.endswith(".md"):
                continue
            p = os.path.join(dp, fn)
            rel = os.path.relpath(p, ROOT).replace("\\", "/")
            if rel in EXEMPT:
                continue
            for i, ln in enumerate(read(p).splitlines(), 1):
                if "未取得" in ln and "docs/121" not in ln:
                    stray.append("%s:%d" % (rel, i))
    if stray:
        errs.append("散落未取得表述 %d 处（须改为'见 docs/121'或移入台账）：%s" % (len(stray), ", ".join(stray[:8])))

    # 5 R-008 复发检查
    r008 = os.path.join(DOCS, "_ref", "R-008-原神解读-归档摘要.md")
    if os.path.isfile(r008):
        t = read(r008)
        for bad in ("截图中未显示", "未补写", "原文从未成文（"):
            if bad in t:
                errs.append("R-008 摘要件仍含旧缺口措辞：%s" % bad)
        need = ["提瓦特的神明几乎没有被人类推翻", "蒙德", "璃月", "稻妻", "须弥", "枫丹", "至冬",
                "天理的本质与困境", "出路"]
        miss = [w for w in need if w not in t]
        if miss:
            errs.append("R-008 摘要件缺内容：%s" % "、".join(miss))
    else:
        errs.append("找不到 R-008 摘要件")

    print("# 缺口闸门")
    print("- 台账开放缺口：%d 条（%s）" % (len(open_ids), "、".join(open_ids) if open_ids else "无"))
    print("- 白名单外挂：%d 条（%s）" % (len(allow_ids), "、".join(allow_ids) if allow_ids else "无"))
    print("- 问题：%d" % len(errs))
    for e in errs:
        print("  ! " + e)
    if "--strict" in sys.argv and errs:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
