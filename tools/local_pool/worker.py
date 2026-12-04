#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本机算力池 worker：把仓库里的任务文件喂给本地推理服务，结果写回同一个仓库。

用法（本机，I:\\AI 那台）：
    python worker.py --repo C:\\Users\\35342\\Doubao\\chats\\2026-11-29\\new-chat-1\\daometa --once
    python worker.py --repo <同上> --loop 30

设计约束（来自 docs/74 与 docs/92）：
  1. 串行执行。本机 7.43 GB 物理内存，并发只会换页，不会更快。
  2. 幂等。outbox 里已有同 id 结果就跳过，不重复烧电。
  3. 只走本地端点，不碰云端密钥。端点探活失败直接退出，不重试到天亮。
  4. 记账写 JSONL，一行一任务，便于事后算真实吞吐。
"""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

INBOX = "pool/inbox"
OUTBOX = "pool/outbox"
FAILED = "pool/failed"
LEDGER = "pool/ledger.jsonl"


def now():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def log(msg):
    print(f"[{now()}] {msg}", flush=True)


def ensure_dirs(repo: Path):
    for d in (INBOX, OUTBOX, FAILED):
        (repo / d).mkdir(parents=True, exist_ok=True)


def probe(base: str, timeout: float = 3.0) -> bool:
    """探活：优先 /v1/models，退而求其次 GET 根路径。ollama、llama.cpp、vLLM 都有前者。"""
    for path in ("/v1/models", "/models", "/"):
        try:
            with urllib.request.urlopen(base.rstrip("/") + path, timeout=timeout) as r:
                if r.status < 500:
                    return True
        except Exception:
            continue
    return False


def chat(base: str, model: str, messages, max_tokens=512, temperature=0.2, timeout=600):
    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": False,
    }
    req = urllib.request.Request(
        base.rstrip("/") + "/v1/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer local"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = json.loads(r.read().decode("utf-8"))
    text = ""
    try:
        text = body["choices"][0]["message"]["content"]
    except Exception:
        text = json.dumps(body, ensure_ascii=False)[:2000]
    usage = body.get("usage") or {}
    return text, usage


def append_ledger(repo: Path, row: dict):
    with (repo / LEDGER).open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def run_one(repo: Path, task_path: Path, base: str, default_model: str) -> bool:
    raw = task_path.read_text(encoding="utf-8")
    task = json.loads(raw)
    tid = task.get("id") or task_path.stem
    out_path = repo / OUTBOX / f"{tid}.json"
    if out_path.exists():
        log(f"skip {tid}（已有结果）")
        task_path.unlink()
        return True

    messages = task.get("messages")
    if not messages:
        # 允许简写：{"prompt": "..."}
        messages = [{"role": "user", "content": task.get("prompt", "")}]
    model = task.get("model") or default_model
    t0 = time.time()
    try:
        text, usage = chat(
            base,
            model,
            messages,
            max_tokens=int(task.get("max_tokens", 512)),
            temperature=float(task.get("temperature", 0.2)),
        )
        elapsed = round(time.time() - t0, 2)
        result = {
            "id": tid,
            "ok": True,
            "model": model,
            "text": text,
            "usage": usage,
            "elapsed_s": elapsed,
            "done_at": now(),
            "tag": task.get("tag", ""),
        }
        out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        append_ledger(repo, {
            "id": tid, "ok": True, "model": model,
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "elapsed_s": elapsed, "at": now(),
        })
        log(f"done {tid}  {elapsed}s  {usage.get('completion_tokens')} tok")
        task_path.unlink()
        return True
    except Exception as e:
        elapsed = round(time.time() - t0, 2)
        msg = f"{type(e).__name__}: {e}"
        fail = repo / FAILED / f"{tid}.json"
        fail.write_text(json.dumps({
            "id": tid, "ok": False, "error": msg,
            "task": task, "failed_at": now(),
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        append_ledger(repo, {"id": tid, "ok": False, "error": msg, "elapsed_s": elapsed, "at": now()})
        log(f"FAIL {tid}  {msg}")
        task_path.unlink()
        return False


def git_sync(repo: Path, push: bool):
    def run(*args):
        return subprocess.run(["git", "-C", str(repo), *args],
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
    run("add", "pool")
    staged = run("diff", "--cached", "--quiet")
    if staged.returncode == 0:
        log("git: 没有变化，跳过提交")
        return
    c = run("-c", "user.name=local-pool", "-c", "user.email=local-pool@localhost",
            "commit", "-q", "-m", f"pool: worker 产出 {now()}")
    if c.returncode != 0:
        log(f"git commit 失败：{c.stderr.strip()[:300]}")
        return
    if push:
        p = run("push", "-q", "origin", "HEAD")
        log("git: 已推送" if p.returncode == 0 else f"git push 失败：{p.stderr.strip()[:300]}")
    else:
        log("git: 已本地提交（--no-push）")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True, help="仓库根目录")
    ap.add_argument("--base", default="http://127.0.0.1:11434", help="本地推理端点")
    ap.add_argument("--model", default="local-3b", help="任务未指定 model 时的默认档位")
    ap.add_argument("--once", action="store_true", help="只跑一轮")
    ap.add_argument("--loop", type=int, default=0, help="守护间隔秒数")
    ap.add_argument("--no-push", action="store_true", help="只提交不推送")
    ap.add_argument("--limit", type=int, default=0, help="本轮最多跑几个任务（0=全部）")
    ap.add_argument("--skip-probe", action="store_true")
    args = ap.parse_args()

    repo = Path(args.repo).expanduser().resolve()
    if not (repo / ".git").exists():
        log(f"不是 git 仓库：{repo}")
        return 2
    ensure_dirs(repo)

    if not args.skip_probe and not probe(args.base):
        log(f"本地端点不通：{args.base}。先跑 I:\\AI\\bin\\ai-serve.ps1 -Model 3b")
        return 3

    log(f"worker 启动 repo={repo} base={args.base} model={args.model}")

    def round_():
        tasks = sorted((repo / INBOX).glob("*.json"), key=lambda p: p.stat().st_mtime)
        if args.limit:
            tasks = tasks[: args.limit]
        if not tasks:
            log("inbox 空")
            return 0
        ok = 0
        for t in tasks:
            if run_one(repo, t, args.base, args.model):
                ok += 1
        git_sync(repo, push=not args.no_push)
        return ok

    n = round_()
    if args.loop and not args.once:
        while True:
            time.sleep(args.loop)
            round_()
    return 0 if n >= 0 else 1


if __name__ == "__main__":
    sys.exit(main())
