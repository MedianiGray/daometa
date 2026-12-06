#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DAO-CHECK —— 道元闸门 v1

依据：底本 A 第 1770–1784 行（D-CHECK 设计清单）与 `docs/125` §五-1 的三条规则。
设计原则：规则必须能被别人用文件路径复核；不能复核的规则不写进来。
豁免必须写进 `tools/dao/daocheck.allow`（规则|路径|理由|日期），豁免本身就是台账。

用法：
    python tools/dao/daocheck.py            # 人读
    python tools/dao/daocheck.py --json     # 机读

退出码：0 = 无 FAIL；1 = 有 FAIL。
"""

import io
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FW = os.path.join(ROOT, "firmware")
ALLOW = os.path.join(ROOT, "tools", "dao", "daocheck.allow")

LINE_LIMIT = 500          # R1：核心模块 ≤500 行（A 书第 1524、1699 行）
FUNC_LIMIT = 50           # R4：函数 ≤50 行（同上，仅告警）
ASSERT_BASELINE = 33      # R5：Makefile 里 [PASS] 断言基线，只许增不许减

INIT_RE = re.compile(r"\b([a-z][a-z0-9_]*_init)\s*\(")
REV_RE = re.compile(r"\b([a-z][a-z0-9_]*(?:_deinit|_shutdown|_free_all|_reset|_is_clean|_destroy))\s*\(")
ALLOC_RE = re.compile(r"\b(malloc|calloc|realloc|free)\s*\(")
FUNC_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_ \t\*]*\*?[A-Za-z_][A-Za-z0-9_]*\s*\([^;]*\)\s*$")


def load_allow():
    allow = {"R1": {}, "R2": {}}
    if not os.path.exists(ALLOW):
        return allow, []
    rows = []
    for ln in io.open(ALLOW, encoding="utf-8"):
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        parts = [p.strip() for p in s.split("|")]
        if len(parts) < 3:
            continue
        rule, path, reason = parts[0], parts[1].replace("\\", "/"), parts[2]
        date = parts[3] if len(parts) > 3 else ""
        if rule in allow:
            allow[rule][path] = reason
        rows.append((rule, path, reason, date))
    return allow, rows


def iter_files():
    for base, _dirs, names in os.walk(FW):
        for n in names:
            if n.endswith((".c", ".h", ".S")):
                yield os.path.join(base, n)


def rel(p):
    return os.path.relpath(p, ROOT).replace("\\", "/")


def read(p):
    return io.open(p, encoding="utf-8", errors="replace").read()


def rule_r1(allow):
    bad, exempt = [], []
    for p in iter_files():
        n = len(read(p).split("\n"))
        if n <= LINE_LIMIT:
            continue
        key = rel(p)
        if key in allow["R1"]:
            exempt.append((key, n))
        else:
            bad.append((key, n))
    return bad, exempt


def rule_r2(allow):
    """模块可逆入口：头文件声明了 *_init 的目录，必须同时有一个回收/干净态入口。"""
    by_dir = {}
    for p in iter_files():
        if not p.endswith(".h"):
            continue
        d = os.path.dirname(p)
        txt = read(p)
        by_dir.setdefault(d, {"init": set(), "rev": set()})
        by_dir[d]["init"] |= set(INIT_RE.findall(txt))
        by_dir[d]["rev"] |= set(REV_RE.findall(txt))
    bad, exempt = [], []
    for d, v in sorted(by_dir.items()):
        if not v["init"] or v["rev"]:
            continue
        key = rel(d)
        (exempt if key in allow["R2"] else bad).append((key, sorted(v["init"])))
    return bad, exempt


def rule_r3():
    hits = []
    for p in iter_files():
        for i, ln in enumerate(read(p).split("\n"), 1):
            if ALLOC_RE.search(ln) and not ln.strip().startswith(("//", "*", "/*")):
                hits.append((rel(p), i, ln.strip()[:80]))
    return hits


def rule_r4():
    """函数体长度，仅告警。粗解析：顶层签名行 + 花括号配平。"""
    out = []
    for p in iter_files():
        if not p.endswith(".c"):
            continue
        lines = read(p).split("\n")
        depth, start, name = 0, None, None
        for i, ln in enumerate(lines):
            if depth == 0 and FUNC_RE.match(ln.strip()):
                start, name = i, ln.strip()
            depth += ln.count("{") - ln.count("}")
            if start is not None and depth == 0 and "}" in ln:
                length = i - start + 1
                if length > FUNC_LIMIT:
                    out.append((rel(p), start + 1, length, name[:60]))
                start = None
    out.sort(key=lambda x: -x[2])
    return out


def rule_r5():
    mk = io.open(os.path.join(ROOT, "Makefile"), encoding="utf-8", errors="replace").read()
    n = mk.count("[PASS]")
    return n, n >= ASSERT_BASELINE


def main():
    as_json = "--json" in sys.argv
    allow, allow_rows = load_allow()
    results = []

    r1_bad, r1_ex = rule_r1(allow)
    results.append({
        "rule": "R1", "name": "核心模块 ≤%d 行" % LINE_LIMIT,
        "level": "FAIL" if r1_bad else "PASS",
        "bad": r1_bad, "exempt": r1_ex,
        "detail": "；".join("%s %d 行" % (k, n) for k, n in r1_bad),
    })

    r2_bad, r2_ex = rule_r2(allow)
    results.append({
        "rule": "R2", "name": "模块有可逆/干净态入口",
        "level": "FAIL" if r2_bad else "PASS",
        "bad": r2_bad, "exempt": r2_ex,
        "detail": "；".join("%s（只有 %s）" % (k, ",".join(v)) for k, v in r2_bad),
    })

    r3 = rule_r3()
    results.append({
        "rule": "R3", "name": "禁止动态分配",
        "level": "FAIL" if r3 else "PASS",
        "bad": r3, "exempt": [],
        "detail": "；".join("%s:%d" % (f, i) for f, i, _ in r3),
    })

    r4 = rule_r4()
    results.append({
        "rule": "R4", "name": "函数 ≤%d 行（仅告警）" % FUNC_LIMIT,
        "level": "WARN" if r4 else "PASS",
        "bad": r4, "exempt": [],
        "detail": "；".join("%s:%d %d 行" % (f, i, n) for f, i, n, _ in r4[:5]),
    })

    n_pass, ok = rule_r5()
    results.append({
        "rule": "R5", "name": "断言账 ≥%d" % ASSERT_BASELINE,
        "level": "PASS" if ok else "FAIL",
        "bad": [] if ok else [(n_pass,)],
        "exempt": [],
        "detail": "当前 %d 条 [PASS]" % n_pass,
    })

    fails = sum(1 for r in results if r["level"] == "FAIL")
    warns = sum(1 for r in results if r["level"] == "WARN")

    if as_json:
        print(json.dumps({"results": results, "fail": fails, "warn": warns,
                          "allow": [list(x) for x in allow_rows]}, ensure_ascii=False, indent=2))
    else:
        print("DAO-CHECK 道元闸门 v1（A 书 1770–1784 / docs/125 §五-1）")
        for r in results:
            line = "[%s] %s %s" % (r["level"], r["rule"], r["name"])
            print(line)
            if r["bad"] and r["rule"] == "R4":
                print("        超限：%s" % r["detail"])
            elif r["bad"]:
                print("        违规：%s" % r["detail"])
            if r["exempt"]:
                print("        豁免 %d 项（见 tools/dao/daocheck.allow）" % len(r["exempt"]))
        print("合计：FAIL %d / WARN %d / 规则 %d" % (fails, warns, len(results)))
        if allow_rows:
            print("豁免台账 %d 条：" % len(allow_rows))
            for rule, path, reason, date in allow_rows:
                print("  %s %s — %s（%s）" % (rule, path, reason, date))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
