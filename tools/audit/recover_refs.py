#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把登记册里"只在飞书云盘"的资料抓回本地 docs/_ref/。

背景：docs/70 的 M / R 表里有 10 条位置写成"飞书云空间（总索引可查）"，
一旦飞书侧改名、移库或权限变化，依据链就断。本脚本按标题搜到 docx，
导出 markdown 落 `docs/_ref/<编号>-<标题>.md`，并写一份抓取回执。

用法：
    python tools/audit/recover_refs.py --dry-run    # 只搜不导出
    python tools/audit/recover_refs.py              # 搜索 + 导出
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "_ref"

# (编号, 登记名称, 搜索词)  —— 搜索词控制在 30 字内
TARGETS = [
    ("M-004", "项目启动书", "大道元灵 项目启动书"),
    ("M-005", "产物总盘", "产物总盘"),
    ("M-006", "原始资料总账", "原始资料总账"),
    ("M-007", "系列产物设计方案", "系列产物设计方案"),
    ("M-008", "文件与产物互通管理方案", "文件与产物互通管理方案"),
    ("R-003", "Windows-MCP 储备调研", "Windows-MCP"),
    ("R-004", "搞机工具箱 Web 版储备调研", "搞机工具箱"),
    ("R-005", "马兆远讲座思想参照整理", "马兆远"),
    ("R-006", "智能体技能仓库储备调研", "智能体技能仓库"),
    ("R-007", "本地模型与 Agent 部署储备调研", "本地模型 Agent 部署"),
]


def lark_bin():
    p = shutil.which("lark-cli")
    if not p:
        sys.exit("找不到 lark-cli")
    return p


def run(args):
    bin_ = lark_bin()
    cmd = [bin_] + args
    if bin_.lower().endswith((".cmd", ".bat")):
        cmd = ["cmd", "/c"] + cmd
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")


def search(query):
    r = run(["drive", "+search", "--query", query, "--format", "json", "--page-size", "10"])
    if r.returncode != 0:
        return [], (r.stderr or r.stdout or "")[:300]
    try:
        payload = json.loads(r.stdout)
    except json.JSONDecodeError:
        return [], "返回不是 JSON"
    data = payload.get("data", {})
    out = []
    for it in data.get("results", []):
        meta = it.get("result_meta", {}) or {}
        title = it.get("title") or it.get("title_highlighted") or ""
        title = title.replace("<h>", "").replace("</h>", "").replace("<hb>", "").replace("</hb>", "")
        out.append({
            "title": title,
            "type": meta.get("doc_types") or it.get("doc_type") or "",
            "url": meta.get("url") or it.get("url", ""),
        })
    return out, ""


def bigrams(s):
    s = "".join(ch for ch in s if not ch.isspace())
    return {s[i:i + 2] for i in range(len(s) - 1)}


def pick(cands, want, query=""):
    """按"标题与登记名称的字面重合度"挑选：先看搜索词是否落在标题里，
    再看二字组重合率；都不沾边则判未命中。"""
    key = [k for k in query.replace("·", " ").split() if k]
    want_g = bigrams(want)
    scored = []
    for c in cands:
        t = c["title"]
        tok = sum(1 for k in key if k in t)
        tg = bigrams(t)
        overlap = len(want_g & tg) / max(1, len(want_g))
        score = tok * 10 + overlap * 10
        scored.append((score, -len(t), t, c))
    scored.sort(reverse=True)
    if not scored or scored[0][0] < 3:
        return None
    return scored[0][3]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    receipt = []
    for ident, name, query in TARGETS:
        cands, err = search(query)
        hit = pick(cands, name, query)
        row = {"id": ident, "name": name, "query": query,
               "candidates": cands[:3], "picked": hit, "error": err, "exported": None}
        if hit and not args.dry_run:
            safe = name.replace("/", "_")
            r = run(["drive", "+export", "--url", hit["url"],
                     "--file-extension", "markdown",
                     "--file-name", f"{ident}-{safe}.md",
                     "--output-dir", str(OUT), "--overwrite"])
            row["exported"] = {"ok": r.returncode == 0,
                               "out": (r.stdout or "")[-300:], "err": (r.stderr or "")[-300:]}
        receipt.append(row)
        status = "OK " if (hit and (args.dry_run or row["exported"]["ok"])) else "MISS"
        print(f"{status} {ident} {name}  -> {hit['title'] if hit else '未命中'}  {hit['url'] if hit else ''}")
        if err:
            print(f"      err: {err}")

    (OUT / "_抓取回执.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    ok = sum(1 for r in receipt if r["picked"])
    print(f"\n命中 {ok}/{len(TARGETS)}；回执 -> docs/_ref/_抓取回执.json")


if __name__ == "__main__":
    main()
