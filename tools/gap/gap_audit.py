#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""缺口闸门（通用版）。

一个仓库只允许一个“缺什么”的权威出口，本脚本负责看住它：
  1. 台账结构：四节齐全、第一节六列表头、类型取值合法、真缺口字段不空、日期合式、编号不重。
  2. 双向一致：台账第一节的编号集合 == 白名单文件的编号集合（少一边就报）。
  3. 登记册：登记册里标“未取得”的编号，必须在台账第一节有行。
  4. 散落表述：扫描范围内任何文件出现缺口类词，同句必须指向台账，否则判为“又到处立账”。
  5. 已闭合回退：配置里声明的“已闭合内容”，证据文件必须仍含关键串、且不得再出现“缺失”类旧话。

用法：
  python gap_audit.py --config gap.config.json            # 只报告，退出码 0
  python gap_audit.py --config gap.config.json --strict    # 有问题退出码 1（给钩子和 CI 用）
"""

import argparse
import json
import re
import sys
from pathlib import Path

CN_SECTIONS = {"一": 1, "二": 2, "三": 3, "四": 4}


def find_repo_root(start, hints=()):
    """从配置文件所在目录往上找仓库根。

    优先找含 .git 的目录；没有 git（比如刚拷出来的模板）时，退而找含扫描目录的目录，
    否则工具放在 tools/gap 下就会把 docs/ 解析到 tools/gap/docs，扫不到东西。
    """
    p = start
    chain = []
    for _ in range(10):
        chain.append(p)
        if (p / ".git").exists():
            return p
        if p.parent == p:
            break
        p = p.parent
    for cand in chain:
        for h in hints:
            if h and (cand / h).exists():
                return cand
    return start


def load_config(path):
    cfg_path = Path(path).resolve()
    if not cfg_path.exists():
        print("找不到配置文件：%s" % cfg_path)
        sys.exit(2)
    with cfg_path.open("r", encoding="utf-8") as f:
        cfg = json.load(f)
    # 配置里的路径先按“仓库根”解析，找不到再按“工具目录”解析。
    # 这样 docs/70.md 这类仓库内路径与 gap_ledger.md 这类随身文件都能写相对路径。
    hints = list((cfg.get("scan") or {}).get("roots") or [])
    return cfg, find_repo_root(cfg_path.parent, hints), cfg_path.parent


def read_text(path):
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_text(encoding="utf-8", errors="replace")


def split_sections(text):
    """按 '## 一、' 这样的二级标题切四节；返回 {序号: [行]}。"""
    sections = {}
    current = None
    buf = []
    for line in text.splitlines():
        m = re.match(r"^##\s*([一二三四])[、.．]", line)
        if m:
            if current is not None:
                sections[current] = buf
            current = CN_SECTIONS[m.group(1)]
            buf = []
        elif line.startswith("## ") and current is not None:
            sections[current] = buf
            current = None
            buf = []
        elif current is not None:
            buf.append(line)
    if current is not None:
        sections[current] = buf
    return sections


def table_rows(lines):
    """从一段行里取出 markdown 表格的数据行（去掉表头与分隔行）。"""
    rows = []
    for line in lines:
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
            continue
        rows.append(cells)
    return rows


def parse_allowlist(path):
    if not path.exists():
        return None, "白名单文件不存在：%s" % path
    ids = []
    for line in read_text(path).splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        ids.append(s.split()[0].strip())
    return ids, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="gap.config.json")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--json", action="store_true", help="输出结构化结果（给别的脚本消费）")
    ap.add_argument("--list", action="store_true", help="只列出当前开放缺口")
    args = ap.parse_args()

    cfg, repo_root, tool_dir = load_config(args.config)
    problems = []

    def resolve(rel):
        """先按仓库根找，找不到再按工具目录找；都不在就按仓库根返回（便于报错）。"""
        rel = str(rel)
        cand = (repo_root / rel).resolve()
        if cand.exists():
            return cand
        alt = (tool_dir / rel).resolve()
        if alt.exists():
            return alt
        return cand

    ledger_path = resolve(cfg["ledger"])
    if not ledger_path.exists():
        print("台账不存在：%s" % ledger_path)
        sys.exit(1)
    ledger_text = read_text(ledger_path)
    sections = split_sections(ledger_text)

    fmt = cfg.get("ledger_format", {})
    id_re = re.compile(fmt.get("id_pattern", r"[A-Z]+-\d{3}"))
    open_types = fmt.get("open_types", ["真缺口"])
    all_types = fmt.get("all_types", ["真缺口", "已闭合", "假边界已撤"])
    required_headers = fmt.get("required_headers", ["编号", "缺口内容", "类型", "证据", "取法", "复查日期"])
    min_cols = int(fmt.get("min_columns", 6))

    # ---- 1. 台账结构 ----
    for n in (1, 2, 3, 4):
        if n not in sections:
            problems.append("台账缺第%s节（需要一、二、三、四四节）" % {1: "一", 2: "二", 3: "三", 4: "四"}[n])

    open_ids = []
    open_rows = []
    if 1 in sections:
        rows = table_rows(sections[1])
        if not rows:
            problems.append("第一节没有表格（表头也缺）")
        else:
            header = rows[0]
            flat = "|".join(header)
            for need in required_headers:
                if need not in flat:
                    problems.append("第一节表头缺列「%s」，当前表头：%s" % (need, flat))
            if len(header) < min_cols:
                problems.append("第一节表头只有 %d 列，至少要 %d 列" % (len(header), min_cols))
            for cells in rows[1:]:
                if len(cells) < min_cols:
                    problems.append("第一节有一行列数不足 %d：%s" % (min_cols, "|".join(cells)))
                    continue
                gid, content, gtype, evidence, owner, date = cells[:6]
                if not id_re.fullmatch(gid):
                    problems.append("第一节编号不合格式（应为 %s）：%s" % (id_re.pattern, gid))
                if gtype not in all_types:
                    problems.append("%s 的类型「%s」不在允许取值 %s 内" % (gid, gtype, all_types))
                if gtype in open_types:
                    open_ids.append(gid)
                    open_rows.append((gid, content))
                    if content in ("", "-", "—"):
                        problems.append("%s 缺口内容为空" % gid)
                    if evidence in ("", "-", "—"):
                        problems.append("%s 证据列空着（要写清仓库/云盘/对话各自查到什么）" % gid)
                    if owner in ("", "-", "—"):
                        problems.append("%s 取法/归属列空着" % gid)
                    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
                        problems.append("%s 复查日期不是 YYYY-MM-DD：%s" % (gid, date))
    else:
        open_ids = []

    closed_ids = []
    if 3 in sections:
        rows = table_rows(sections[3])
        for cells in rows[1:]:
            if cells and id_re.fullmatch(cells[0]):
                closed_ids.append(cells[0])
    dup = set(open_ids) & set(closed_ids)
    for gid in sorted(dup):
        problems.append("%s 同时在第一节与第三节（闭合了就要从第一节删掉）" % gid)

    # ---- 2. 双向一致 ----
    allow_path = resolve(cfg["allowlist"])
    allow_ids, err = parse_allowlist(allow_path)
    allow_count = 0
    if err:
        problems.append(err)
    else:
        allow_count = len(allow_ids)
        only_ledger = sorted(set(open_ids) - set(allow_ids))
        only_allow = sorted(set(allow_ids) - set(open_ids))
        for gid in only_ledger:
            problems.append("台账第一节有 %s，白名单没有（体检会把它当外部依赖）" % gid)
        for gid in only_allow:
            problems.append("白名单有 %s，台账第一节没有（缺口变成了安静的零）" % gid)

    # ---- 3. 登记册 ----
    reg = cfg.get("registry", {}) or {}
    reg_path_str = reg.get("path", "")
    registry_checked = 0
    if reg_path_str:
        reg_path = resolve(reg_path_str)
        if not reg_path.exists():
            problems.append("登记册不存在：%s" % reg_path)
        else:
            marker = reg.get("marker", "未取得")
            rid_re = re.compile(reg.get("id_pattern", r"[A-Z]+-\d{3}"))
            skip_words = reg.get("skip_words", [])
            for idx, line in enumerate(read_text(reg_path).splitlines(), 1):
                if marker not in line:
                    continue
                if any(w and w in line for w in skip_words):
                    continue
                ids = rid_re.findall(line)
                for gid in ids:
                    registry_checked += 1
                    if gid not in open_ids:
                        problems.append("登记册第 %d 行把 %s 标为「%s」，但台账第一节没有这一行" % (idx, gid, marker))

    # ---- 4. 散落表述 ----
    scan = cfg.get("scan", {}) or {}
    roots = [(repo_root / r).resolve() for r in scan.get("roots", ["."])]
    globs = scan.get("globs", ["**/*.md"])
    exempt = {resolve(e).as_posix().lower() for e in scan.get("exempt", [])}
    exempt.add(ledger_path.as_posix().lower())
    if reg_path_str:
        exempt.add(resolve(reg_path_str).as_posix().lower())
    words = [w for w in scan.get("words", []) if w]
    pointer = scan.get("pointer", cfg["ledger"])
    skip_patterns = [re.compile(p) for p in (scan.get("skip_line_patterns") or [])]
    scatter_hits = 0
    if words:
        for root in roots:
            if not root.exists():
                continue
            seen = set()
            for g in globs:
                for path in root.glob(g):
                    if not path.is_file():
                        continue
                    rp = str(path.resolve()).lower()
                    if rp in exempt or rp in seen:
                        continue
                    seen.add(rp)
                    try:
                        lines = read_text(path).splitlines()
                    except OSError:
                        continue
                    for idx, line in enumerate(lines, 1):
                        if pointer in line:
                            continue
                        if any(p.search(line) for p in skip_patterns):
                            continue
                        hit = next((w for w in words if w in line), None)
                        if hit:
                            scatter_hits += 1
                            rp2 = path.resolve()
                            rel = rp2.relative_to(repo_root) if str(rp2).startswith(str(repo_root)) else rp2
                            problems.append("散落「%s」表述：%s:%d（须同句指向 %s，或移入台账）" % (hit, rel, idx, pointer))

    # ---- 5. 已闭合回退 ----
    closure_hits = 0
    for item in cfg.get("closure_checks", []) or []:
        f = resolve(item["file"])
        if not f.exists():
            problems.append("闭合检查的文件不存在：%s" % f)
            continue
        text = read_text(f)
        closure_hits += 1
        for s in item.get("must_contain", []):
            if s not in text:
                problems.append("%s 里找不到已闭合内容的关键串：%s（闭合证据被删改？）" % (item["file"], s))
        for s in item.get("must_not_contain", []):
            if s in text:
                problems.append("%s 里又出现了旧话：%s（已闭合的内容被写回缺失）" % (item["file"], s))

    # ---- 输出 ----
    if args.json:
        print(json.dumps({
            "ledger": str(ledger_path),
            "open": [{"id": gid, "content": content} for gid, content in open_rows],
            "open_count": len(open_ids),
            "allow_count": allow_count,
            "registry_checked": registry_checked,
            "scatter_hits": scatter_hits,
            "closure_files": closure_hits,
            "problems": problems,
            "ok": not problems,
        }, ensure_ascii=False, indent=2))
        sys.exit(1 if (problems and args.strict) else 0)

    if args.list:
        if not open_rows:
            print("当前无开放缺口。")
        for gid, content in open_rows:
            print("%s  %s" % (gid, content))
        sys.exit(0)

    print("# 缺口闸门")
    print("- 台账开放缺口：%d 条%s" % (len(open_ids), ("（%s）" % "、".join(open_ids)) if open_ids else ""))
    print("- 白名单条目：%d 条" % allow_count)
    if reg_path_str:
        print("- 登记册「%s」命中：%d 条" % (reg.get("marker", "未取得"), registry_checked))
    if words:
        print("- 散落表述：%d 处（扫描 %d 个词）" % (scatter_hits, len(words)))
    if closure_hits:
        print("- 闭合回退检查：%d 个文件" % closure_hits)
    print("- 问题：%d" % len(problems))
    for p in problems:
        print("  ! %s" % p)

    if problems and args.strict:
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
