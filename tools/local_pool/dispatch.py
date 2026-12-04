#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""任务路由：把 pool/inbox 顶层的任务分给有能力的节点。

为什么需要它：约束是会变的。今天只有一台 8 GB 笔记本，明天可能多一台服务器、
后天可能换手机热点、下周可能加内存。任务不该写死「谁来跑」，只该写「要多强」。

用法：
    python dispatch.py --repo .              # 分一轮
    python dispatch.py --repo . --loop 60    # 常驻

任务可写：
    {"id":"t1","prompt":"...","tier":"fast"}        # 要快，小模型能干
    {"id":"t2","prompt":"...","tier":"deep"}        # 要准，上大模型
    {"id":"t3","prompt":"...","model":"local-7b"}   # 指定模型
    {"id":"t4","prompt":"...","min_ram_gb":16}      # 要 16 GB 以上节点
不写 tier 视为 any，按节点 tok/s 从快到慢分。
"""

import argparse
import json
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

INBOX = "pool/inbox"
NODES = "pool/nodes"
PENDING = "pool/pending"
STALE_S = 600  # 10 分钟没心跳视为离线


def now():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def log(m):
    print(f"[{now()}] {m}", flush=True)


def load_nodes(repo: Path):
    out = []
    if not (repo / NODES).exists():
        return out
    for p in sorted((repo / NODES).glob("*.json")):
        try:
            c = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        try:
            seen = datetime.fromisoformat(c.get("last_seen", ""))
            age = (datetime.now(timezone.utc) - seen).total_seconds()
        except Exception:
            age = 1e9
        c["online"] = age <= STALE_S
        c["age_s"] = int(age)
        out.append(c)
    return out


def fits(task: dict, node: dict) -> bool:
    if task.get("model") and task["model"] not in (node.get("models") or []):
        return False
    need = float(task.get("min_ram_gb") or 0)
    if need and float(node.get("ram_gb") or 0) < need:
        return False
    return True


def score(task: dict, node: dict) -> float:
    """分数越高越优先。tier 匹配 > 速度。"""
    t = task.get("tier") or "any"
    nt = node.get("tier") or "any"
    s = float(node.get("tok_per_sec") or 0)
    if t == "any":
        # 不挑：快的先上，但 deep 节点留一点余量避免被粗活占满
        return s if nt != "deep" else s * 0.6
    if t == nt:
        return 1000 + s
    if nt == "any":
        return 500 + s
    return -1  # tier 不匹配且节点不万能，不派


def dispatch_once(repo: Path) -> int:
    nodes = [n for n in load_nodes(repo) if n.get("online")]
    (repo / PENDING).mkdir(parents=True, exist_ok=True)
    tasks = sorted((repo / INBOX).glob("*.json"), key=lambda p: p.stat().st_mtime)
    if not tasks:
        return 0
    if not nodes:
        log("没有在线节点，本轮不分")
        return 0

    moved = 0
    for tp in tasks:
        try:
            task = json.loads(tp.read_text(encoding="utf-8"))
        except Exception as e:
            (repo / PENDING).mkdir(exist_ok=True)
            shutil.move(str(tp), str(repo / PENDING / tp.name))
            (repo / PENDING / (tp.stem + ".reason.txt")).write_text(f"任务 JSON 解析失败：{e}", encoding="utf-8")
            log(f"坏任务 {tp.name} 移入 pending")
            continue

        cands = [(score(task, n), n) for n in nodes if fits(task, n)]
        cands = [(s, n) for s, n in cands if s > 0]
        if not cands:
            slug = task.get("id") or tp.stem
            (repo / PENDING / f"{slug}.json").write_text(
                json.dumps(task, ensure_ascii=False, indent=2), encoding="utf-8")
            why = f"无满足条件的在线节点：tier={task.get('tier','any')} model={task.get('model','')} min_ram_gb={task.get('min_ram_gb',0)}；在线节点={[(n['id'], n.get('tier'), n.get('ram_gb'), n.get('tok_per_sec')) for n in nodes]}"
            (repo / PENDING / f"{slug}.reason.txt").write_text(why, encoding="utf-8")
            if tp.exists():
                tp.unlink()
            log(f"挂起 {slug}：{why}")
            continue

        cands.sort(key=lambda x: -x[0])
        node = cands[0][1]
        dest = repo / INBOX / node["id"]
        dest.mkdir(parents=True, exist_ok=True)
        target = dest / tp.name
        if target.exists():
            target = dest / f"{tp.stem}-{int(time.time())}.json"
        shutil.move(str(tp), str(target))
        log(f"{tp.name} → {node['id']}（tier={node.get('tier')} {node.get('tok_per_sec')} tok/s）")
        moved += 1
    return moved


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=".")
    ap.add_argument("--loop", type=int, default=0)
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args()
    repo = Path(a.repo).expanduser().resolve()
    if not (repo / ".git").exists():
        log(f"不是 git 仓库：{repo}")
        return 2
    n = dispatch_once(repo)
    log(f"本轮分派 {n} 个")
    if a.loop and not a.once:
        while True:
            time.sleep(a.loop)
            dispatch_once(repo)
    return 0


if __name__ == "__main__":
    sys.exit(main())
