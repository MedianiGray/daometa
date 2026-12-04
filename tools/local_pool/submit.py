#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""云端侧投递器：往仓库 pool/inbox 写任务，本机 worker 轮询取走执行。

用法：
    # 单条（从 stdin 读 prompt）
    echo "把这段文档压缩成 5 条要点" | python submit.py --repo . --tag digest

    # 批量（JSONL：每行 {"id":..,"messages":..} 或 {"prompt":..}）
    python submit.py --repo . --file tasks.jsonl

    # 直接指定
    python submit.py --repo . --id t001 --prompt "..." --model local-3b --max-tokens 800

约定：
  - id 不填则用时间戳；重复 id 不会覆盖 inbox 里未执行的同名任务。
  - 只写文件，不碰网络。推送由调用方决定（--push）。
"""

import argparse
import json
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

INBOX = "pool/inbox"


def now():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def write_task(repo: Path, task: dict) -> Path:
    (repo / INBOX).mkdir(parents=True, exist_ok=True)
    tid = task["id"]
    p = repo / INBOX / f"{tid}.json"
    if p.exists():
        print(f"已存在，跳过：{p.name}")
        return p
    p.write_text(json.dumps(task, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"投递：{p.name}")
    return p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=".", help="仓库根目录")
    ap.add_argument("--id", default="")
    ap.add_argument("--prompt", default="")
    ap.add_argument("--file", default="", help="JSONL 任务文件")
    ap.add_argument("--model", default="", help="覆盖默认档位")
    ap.add_argument("--max-tokens", type=int, default=512)
    ap.add_argument("--tag", default="")
    ap.add_argument("--push", action="store_true")
    args = ap.parse_args()

    repo = Path(args.repo).expanduser().resolve()
    count = 0

    if args.file:
        with open(args.file, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                t = json.loads(line)
                t.setdefault("id", f"t{int(time.time()*1000)}-{uuid.uuid4().hex[:6]}")
                t.setdefault("max_tokens", args.max_tokens)
                if args.model:
                    t["model"] = args.model
                if args.tag:
                    t["tag"] = args.tag
                t.setdefault("created", now())
                write_task(repo, t)
                count += 1
    else:
        prompt = args.prompt
        if not prompt and not sys.stdin.isatty():
            prompt = sys.stdin.read().strip()
        if not prompt:
            print("没有 prompt：用 --prompt 或管道输入")
            return 2
        tid = args.id or f"t{int(time.time()*1000)}-{uuid.uuid4().hex[:6]}"
        task = {
            "id": tid,
            "prompt": prompt,
            "max_tokens": args.max_tokens,
            "created": now(),
        }
        if args.model:
            task["model"] = args.model
        if args.tag:
            task["tag"] = args.tag
        write_task(repo, task)
        count = 1

    if args.push and count:
        subprocess.run(["git", "-C", str(repo), "add", "pool"], check=False)
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m",
                        f"pool: 投递 {count} 个任务 {now()}"], check=False)
        subprocess.run(["git", "-C", str(repo), "push", "-q", "origin", "HEAD"], check=False)
        print(f"已推送 {count} 个任务")
    return 0


if __name__ == "__main__":
    sys.exit(main())
