#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""路径清单的查看与勾选。数据在 paths.json，不改代码就能增删。

用法：
    python paths.py                      # 全部
    python paths.py --feas today         # 只看现在能做的
    python paths.py --cost 0             # 只看零成本
    python paths.py --cat 软件优化
    python paths.py --stats              # 分类统计
    python paths.py --done P-11          # 标记已落地（写入 paths.done.json）
"""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "paths.json"
DONE = HERE / "paths.done.json"


def load_done():
    if DONE.exists():
        try:
            return set(json.loads(DONE.read_text(encoding="utf-8")))
        except Exception:
            return set()
    return set()


def save_done(s):
    DONE.write_text(json.dumps(sorted(s), ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--feas", default="")
    ap.add_argument("--cat", default="")
    ap.add_argument("--cost", default="")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--done", default="")
    ap.add_argument("--undone", action="store_true")
    a = ap.parse_args()

    d = json.loads(DATA.read_text(encoding="utf-8"))
    rows = d["paths"]
    done = load_done()

    if a.done:
        done.add(a.done)
        save_done(done)
        print(f"已标记 {a.done}（共 {len(done)} 条落地）")
        return 0

    sel = rows
    if a.feas:
        sel = [r for r in sel if r["feas"] == a.feas]
    if a.cat:
        sel = [r for r in sel if r["cat"] == a.cat]
    if a.cost:
        if a.cost == "0":
            sel = [r for r in sel if r["cost"] == 0]
        else:
            sel = [r for r in sel if str(r["cost"]) != "0"]
    if a.undone:
        sel = [r for r in sel if r["id"] not in done]

    if a.stats:
        print(f"总路径 {len(rows)} 条；已落地 {len(done)} 条")
        for k, v in Counter(r["cat"] for r in rows).most_common():
            print(f"  {k:8} {v:>2} 条（today {sum(1 for r in rows if r['cat']==k and r['feas']=='today')}）")
        print("  可行度：", dict(Counter(r["feas"] for r in rows)))
        print(f"  零成本：{sum(1 for r in rows if r['cost']==0)} 条")
        return 0

    for r in sel:
        mark = "✓" if r["id"] in done else " "
        print(f"[{mark}] {r['id']}  {r['name']}")
        print(f"      前提 {r['pre']}｜成本 {r['cost']}｜{r['gain']}｜风险 {r['risk']}｜{r['feas']}")
    print(f"\n共 {len(sel)} 条")
    return 0


if __name__ == "__main__":
    sys.exit(main())
