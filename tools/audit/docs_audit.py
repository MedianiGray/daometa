#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""docs 全量体检：编号、断链、空壳、外部资料、登记一致性。

用法：
    python tools/audit/docs_audit.py                     # 打印摘要
    python tools/audit/docs_audit.py --json out.json     # 落 JSON
    python tools/audit/docs_audit.py --strict            # 有致命项时退出码 1（提交前钩子用）

判据（对应 docs/71 三条硬规矩）：
  1. 编号必须在 docs/ 里有对应文件，且文件名前缀一致；
  2. 登记册 70 的"位置"栏指向的东西必须能落到本地，落不到要显式标为外部；
  3. 正文过短的文档一律可疑，不许用"占位"冒充成稿。
"""
import argparse
import json
import re
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
LEDGER70 = DOCS / "70-里程碑核心文件登记册.md"

# (?!\d) 挡住 docs/82379 这类 URL 里的长数字
REF_FULL = re.compile(r"docs[/\\](\d{2,3})(?!\d)(?:-([^\s`)\]|，。、;；]+))?")
REF_LINK = re.compile(r"\]\((\d{2,3})(?!\d)(?:-([^)]*?))?\.md\)")

SHORT_CHARS = 400


def doc_map():
    m = {}
    for p in sorted(DOCS.glob("*.md")):
        hit = re.match(r"(\d{2,3})-", p.name)
        if hit:
            m.setdefault(int(hit.group(1)), []).append(p.name)
    return m


def resolve_prefix(rel, dm):
    """把 `docs/80` 这种前缀解析到实际文件"""
    hit = re.match(r"docs[/\\](\d{2,3})(?!\d)", rel)
    if hit and int(hit.group(1)) in dm:
        return dm[int(hit.group(1))][0]
    return None


def scan_refs(dm):
    files = list(DOCS.glob("*.md")) + [p for p in ROOT.glob("*.md")]
    ok, dangling = 0, []
    for p in files:
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for rx in (REF_FULL, REF_LINK):
                for hit in rx.finditer(line):
                    num = int(hit.group(1))
                    tail = (hit.group(2) or "").strip()
                    if num in dm:
                        if tail and not any(n.endswith(tail) or tail in n for n in dm[num]):
                            dangling.append({
                                "src": p.name, "line": lineno, "num": num,
                                "name": tail, "kind": "名字不符", "actual": dm[num],
                            })
                            continue
                        ok += 1
                    else:
                        dangling.append({
                            "src": p.name, "line": lineno, "num": num,
                            "name": tail, "kind": "编号不存在", "actual": [],
                        })
    return ok, dangling


def parse_tables():
    """按表头解析 M / R 两张表，取"位置"列（不再用关键词猜列）"""
    lines = LEDGER70.read_text(encoding="utf-8").splitlines()
    header, out = None, {"M": [], "R": []}
    for line in lines:
        s = line.strip()
        if s.startswith("| 编号 |"):
            header = [c.strip() for c in s.strip("|").split("|")]
            continue
        hit = re.match(r"\|\s*([MR])-(\d{3})\s*\|", s)
        if not hit or not header:
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        idx = header.index("位置") if "位置" in header else min(4, len(cells) - 1)
        name_idx = header.index("名称") if "名称" in header else 1
        out[hit.group(1)].append({
            "id": f"{hit.group(1)}-{hit.group(2)}",
            "name": cells[name_idx] if name_idx < len(cells) else "",
            "loc": cells[idx] if idx < len(cells) else "",
        })
    return out


def judge_loc(loc, dm):
    if not loc.strip():
        return "未填"
    if "已结" in loc:
        return "已结替代"          # 正文丢失但已用一手材料替代，不再计为外挂
    if "未取得" in loc:
        return "未取得"            # 明确没有，等着补或作废
    if "对话上下文" in loc:
        return "仅对话留存"
    if "飞书" in loc:
        return "飞书云盘"
    if "本地仓库" in loc:
        return "本地仓库"
    refs = re.findall(r"`([^`]+)`", loc)
    if not refs:
        return "无路径"
    states = []
    for rel in refs:
        rel = rel.strip()           # 路径里可能带空格（文件名含空格），不能按空格切
        if (ROOT / rel).exists() or (DOCS / rel).exists():
            states.append("ok")
        elif resolve_prefix(rel, dm):
            states.append("prefix")  # 指向 docs/NN 前缀，能解析但不是完整文件名
        else:
            states.append("dead")
    if "dead" in states:
        return "本地路径失效"
    if "prefix" in states:
        return "前缀引用"
    return "本地存在"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args()

    dm = doc_map()
    files = sorted(DOCS.glob("*.md"))
    sizes, short = {}, []
    for p in files:
        n = len(p.read_text(encoding="utf-8", errors="replace"))
        sizes[p.name] = n
        if n < SHORT_CHARS:
            short.append((p.name, n))

    dup = {k: v for k, v in dm.items() if len(v) > 1}
    ok, dangling = scan_refs(dm)
    ledger = parse_tables()

    ext = {"M": [], "R": []}
    for kind in ("M", "R"):
        for row in ledger[kind]:
            row["state"] = judge_loc(row["loc"], dm)
            if row["state"] in ("仅对话留存", "飞书云盘", "本地路径失效", "未填", "无路径", "未取得"):
                ext[kind].append(row)

    # 孤儿：全仓库（含台账）都没引用过的文档；台账自引用不算
    refd = set()
    for p in list(DOCS.glob("*.md")) + list(ROOT.glob("*.md")):
        t = p.read_text(encoding="utf-8", errors="replace")
        for rx in (REF_FULL, REF_LINK):
            for h in rx.finditer(t):
                num = int(h.group(1))
                if not dm.get(num) or p.name not in dm[num]:
                    refd.add(num)
    orphans = sorted(v[0] for k, v in dm.items() if k not in refd)

    report = {
        "docs_count": len(files),
        "total_chars": sum(sizes.values()),
        "refs_ok": ok,
        "dangling": dangling,
        "duplicate_numbers": {str(k): v for k, v in dup.items()},
        "short_docs": short,
        "external": ext,
        "orphans": orphans,
    }

    print(f"# docs 全量体检  {len(files)} 篇 / {sum(sizes.values()):,} 字")
    print(f"- 引用命中：{ok}")
    print(f"- 断链与名字不符：{len(dangling)}")
    for d in dangling[:50]:
        print(f"    X {d['src']}:{d['line']}  docs/{d['num']}-{d['name']}  [{d['kind']}] 实际={d['actual']}")
    print(f"- 重号：{len(dup)} {dup if dup else ''}")
    print(f"- 短于 {SHORT_CHARS} 字：{len(short)} {short if short else ''}")
    for kind in ("M", "R"):
        print(f"- 落不到本地（{kind}，{len(ext[kind])} 条）：")
        for r in ext[kind]:
            print(f"    ~ {r['id']}  {r['state']:6s}  {r['name'][:44]}")
    print(f"- 无任何引用的孤儿：{len(orphans)}")
    for o in orphans[:15]:
        print(f"    ? {o}")

    # 致命项：断链、重号、登记位置失效（M 类）
    fatal = len(dangling) + len(dup) + sum(1 for r in ext["M"] if r["state"] == "本地路径失效")
    print(f"\n致命项合计：{fatal}")

    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"JSON -> {args.json}")

    if args.strict and fatal:
        sys.exit(1)


if __name__ == "__main__":
    main()
