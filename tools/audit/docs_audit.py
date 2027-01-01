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
import hashlib
import json
import re
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
LEDGER70 = DOCS / "70-里程碑核心文件登记册.md"
ALLOW_FILE = ROOT / "tools" / "audit" / "external_allow.txt"
REF_MANIFEST = DOCS / "_ref" / "_manifest.json"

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


ENTRY_SOURCES = ("01-版本演进日志.md", "118-任务书总索引.md")


def entry_index():
    """入口口径：编号文档必须至少在一个指定入口文件里被指到。

    入口文件只有两个：版本日志（docs/01）与任务书总索引（docs/118）。
    任务书不进版本日志——`docs/118` 当初就是为消灭"24 篇任务书孤儿"立的索引，
    它的存在理由就是给任务书一个入口；其余编号文档的入口在版本日志。
    只看"全仓有没有人引用"不够：孤儿闸只能抓"谁都没想到"，抓不到
    "进了库但没有任何指定入口"这一类——2026-12-12 查出 docs/160、167–180
    共 15 篇，三轮审计全绿却查无入口。本篇规则补的就是这个洞。
    """
    nums = set()
    for name in ENTRY_SOURCES:
        p = DOCS / name
        if not p.exists():
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        # `180-中文标题` 形态：连字符后必须是标题首字符，挡掉 2026-12-11 这类日期
        for m in re.finditer(r"(?<!\d)(\d{2,3})-[\u4e00-\u9fa5A-Za-z]", text):
            nums.add(int(m.group(1)))
        # `docs/180` 形态
        for m in re.finditer(r"docs[/\\](\d{2,3})(?!\d)", text):
            nums.add(int(m.group(1)))
    return nums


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


def load_allow():
    """外挂白名单。一行一条：`R-008   # 理由（必须有归属，写不进理由就是没归属）`。
    白名单是"已判定、已交代"的清单，不是"暂时不管"的清单。"""
    if not ALLOW_FILE.exists():
        return {}
    out = {}
    for line in ALLOW_FILE.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        ident, _, note = s.partition("#")
        ident, note = ident.strip(), note.strip()
        if ident:
            out[ident] = note or "（未写理由）"
    return out


def file_sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check_ref_manifest(ledger):
    """docs/_ref 底本正文的指纹闸（2026-12-06 加）。

    管的是"正文曾经存在、后来变短/被换/被删"这一类——字数统计看不出来，哈希看得出来。
    双向：清单里的文件必须原样在（缺→错，哈希不符→错）；
    台账里指向 docs/_ref/ 的条目必须在清单里（新塞进来没登记的→错）。
    返回 (条目数, 问题列表)。
    """
    if not REF_MANIFEST.exists():
        return 0, [{"kind": "清单缺失", "id": "-", "detail": str(REF_MANIFEST)}]
    try:
        man = json.loads(REF_MANIFEST.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return 0, [{"kind": "清单损坏", "id": "-", "detail": str(e)}]

    entries = man.get("entries") or []
    problems, known = [], set()
    for e in entries:
        ident, rel = e.get("id", "?"), e.get("path", "")
        known.add(rel.replace("\\", "/"))
        p = ROOT / rel
        if not p.exists():
            problems.append({"kind": "正文缺失", "id": ident, "detail": rel})
            continue
        real = file_sha256(p)
        if real != e.get("sha256"):
            problems.append({
                "kind": "正文被改动", "id": ident,
                "detail": f"{rel} 清单={e.get('sha256','')[:12]} 实际={real[:12]}",
            })

    # 反向：台账位置里出现 docs/_ref/ 下的文件，必须在清单里
    for kind in ("M", "R"):
        for row in ledger[kind]:
            for rel in re.findall(r"`([^`]+)`", row["loc"]):
                rel = rel.strip().replace("\\", "/")
                if rel == "docs/_ref/_manifest.json":
                    continue        # 清单自身不是底本
                if rel.startswith("docs/_ref/") and rel not in known:
                    problems.append({
                        "kind": "底本未入清单", "id": row["id"],
                        "detail": f"{rel}（不在 _manifest.json）",
                    })
    return len(entries), problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args()

    dm = doc_map()
    files = sorted(DOCS.glob("*.md"))
    # 2027-01-02 加的：docs/ 下不带三号编号的 .md 不进 doc_map，等于孤儿、无入口、断链全套检查
    # 都绕过它——库存在一个"看文件名就隐身"的缝。实案：docs/本地同步与建仓说明.md 一直躺着没人发现。
    # 不设白名单：说明类文档也一样该有号、该有入口。
    unnumbered = sorted(p.name for p in files if not re.match(r"^\d{2,3}-", p.name))
    sizes, short = {}, []
    for p in files:
        n = len(p.read_text(encoding="utf-8", errors="replace"))
        sizes[p.name] = n
        if n < SHORT_CHARS:
            short.append((p.name, n))

    dup = {k: v for k, v in dm.items() if len(v) > 1}
    ok, dangling = scan_refs(dm)
    ledger = parse_tables()

    allow = load_allow()
    ext = {"M": [], "R": []}
    for kind in ("M", "R"):
        for row in ledger[kind]:
            row["state"] = judge_loc(row["loc"], dm)
            if row["state"] in ("仅对话留存", "飞书云盘", "本地路径失效", "未填", "无路径", "未取得"):
                row["allowed"] = allow.get(row["id"], "")
                ext[kind].append(row)

    # 底本正文指纹闸：清单里的必须原样在，指向 _ref 的必须在清单里
    n_man, man_problems = check_ref_manifest(ledger)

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

    # 入口闸：有编号但两个指定入口都没提到 = 有文件、没入口
    entry_nums = entry_index()
    entryless = sorted(n for n in dm if n not in entry_nums)

    report = {
        "docs_count": len(files),
        "total_chars": sum(sizes.values()),
        "refs_ok": ok,
        "dangling": dangling,
        "duplicate_numbers": {str(k): v for k, v in dup.items()},
        "short_docs": short,
        "external": ext,
        "orphans": orphans,
        "entryless": [dm[n][0] for n in entryless],
        "unnumbered": unnumbered,
    }

    print(f"# docs 全量体检  {len(files)} 篇 / {sum(sizes.values()):,} 字")
    print(f"- 引用命中：{ok}")
    print(f"- 断链与名字不符：{len(dangling)}")
    for d in dangling[:50]:
        print(f"    X {d['src']}:{d['line']}  docs/{d['num']}-{d['name']}  [{d['kind']}] 实际={d['actual']}")
    print(f"- 重号：{len(dup)} {dup if dup else ''}")
    print(f"- 短于 {SHORT_CHARS} 字：{len(short)} {short if short else ''}")
    for kind in ("M", "R"):
        n_ext = len(ext[kind])
        print(f"- 落不到本地（{kind}，{n_ext} 条）：")
        for r in ext[kind]:
            tag = "已归属" if r.get("allowed") else "**无归属**"
            print(f"    ~ {r['id']}  {r['state']:6s}  {tag}  {r['name'][:44]}")
    print(f"- 无任何引用的孤儿：{len(orphans)}")
    for o in orphans[:15]:
        print(f"    ? {o}")
    print(f"- 无入口（不在 docs/01 也不在 docs/118）：{len(entryless)}")
    for n in entryless[:20]:
        print(f"    ? {dm[n][0]}")
    print(f"- 无编号（不计入任何检查）：{len(unnumbered)}")
    for u in unnumbered[:15]:
        print(f"    ! {u}")
    print(f"- 底本指纹清单：{n_man} 条，异常 {len(man_problems)}")
    for pr in man_problems[:20]:
        print(f"    ! [{pr['kind']}] {pr['id']}  {pr['detail']}")

    # 致命项：断链、重号、M 类位置失效、"外挂但没有归属"、底本指纹异常、无入口。
    # 后两条是 2026-12-06 检讨后加的：允许存在外挂，等于给丢失留了合法出口；
    # 正文只在云盘/内存里，等于把"还在不在"交给记性。
    # 无入口是 2026-12-12 加的：文件在库、却没有任何指定入口，等于没人知道它存在。
    unowned = [r for k in ("M", "R") for r in ext[k] if not r.get("allowed")]
    fatal = len(dangling) + len(dup) \
        + sum(1 for r in ext["M"] if r["state"] == "本地路径失效") \
        + len(unowned) + len(man_problems) + len(entryless) + len(unnumbered)
    print(f"\n致命项合计：{fatal}"
          + (f"（其中外挂无归属 {len(unowned)} 条、底本指纹异常 {len(man_problems)} 条、"
             f"无入口 {len(entryless)} 篇、无编号 {len(unnumbered)} 篇）"
             if unowned or man_problems or entryless or unnumbered else ""))

    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"JSON -> {args.json}")

    if args.strict and fatal:
        sys.exit(1)


if __name__ == "__main__":
    main()
