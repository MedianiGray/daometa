# -*- coding: utf-8 -*-
"""本地对话命令行客户端：只依赖标准库，指向 8400 网关（或任何 OpenAI 兼容地址）。

为什么要有它
------------
豆包这个前端是众多客户端之一，它的额度与本地算力是两件独立的事。
本脚本证明：只要 8400 还活着，没有云端额度也能对话。

用法
----
    python chat.py
    python chat.py --model local/qwen2.5-3b-instruct-q4_k_m
    python chat.py --base http://10.0.156.150:8400     # 手机/另一台机器上跑
    python chat.py --load I:\\AI\\logs\\sessions\\20261204-2310.json

会话内指令
----------
    /exit          退出（自动存档）
    /clear         清空上下文（不删存档）
    /save [路径]   立刻存档
    /load 路径     载入一份历史，接着聊
    /sys 文本      换系统提示
    /stat          显示本轮速度与当前上下文长度
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

DEFAULT_BASE = "http://127.0.0.1:8400"
DEFAULT_MODEL = "local"
DEFAULT_SYSTEM = "你是一个运行在本机的助手。回答简洁，给结论优先，不确定就说不确定。"
SESS_DIR = r"I:\AI\logs\sessions"


def stream_chat(base: str, model: str, messages: list, max_tokens: int,
                temperature: float, timeout: int = 600):
    """逐块吐出增量文本，最后返回 (完整文本, 首字耗时, 总耗时)。"""
    body = json.dumps({
        "model": model, "stream": True, "max_tokens": max_tokens,
        "temperature": temperature, "messages": messages,
    }).encode("utf-8")
    req = urllib.request.Request(
        base.rstrip("/") + "/v1/chat/completions", data=body, method="POST",
        headers={"Content-Type": "application/json"},
    )

    t0 = time.time()
    first = 0.0
    acc = []
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        for raw in resp:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if not data or data == "[DONE]":
                continue
            try:
                j = json.loads(data)
            except json.JSONDecodeError:
                continue
            choices = j.get("choices") or []
            if not choices:
                continue
            delta = (choices[0].get("delta") or {}).get("content")
            if delta:
                if not first:
                    first = time.time() - t0
                acc.append(delta)
                sys.stdout.write(delta)
                sys.stdout.flush()
    return "".join(acc), first, time.time() - t0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=DEFAULT_BASE)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--system", default=DEFAULT_SYSTEM)
    ap.add_argument("--max-tokens", type=int, default=512)
    ap.add_argument("--temperature", type=float, default=0.7)
    ap.add_argument("--load", default="")
    args = ap.parse_args()

    messages = []
    if args.load and os.path.exists(args.load):
        with open(args.load, "r", encoding="utf-8") as f:
            saved = json.load(f)
        messages = saved.get("messages", [])
        print(f"[已载入 {len(messages)} 条历史：{args.load}]")

    system = args.system
    print(f"端点 {args.base}   模型 {args.model}")
    print("输入问题回车发送；/exit 退出，/clear 清空，/save 存档，/stat 看速度。\n")

    last_stat = ""
    while True:
        try:
            text = input("你 > ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not text:
            continue
        if text in ("/exit", "/quit", "/q"):
            break
        if text == "/clear":
            messages = []
            print("[上下文已清空]")
            continue
        if text.startswith("/save"):
            parts = text.split(maxsplit=1)
            path = parts[1] if len(parts) > 1 else ""
            print("[已存档] " + save_session(messages, system, args, path))
            continue
        if text.startswith("/load "):
            path = text[6:].strip()
            if os.path.exists(path):
                with open(path, "r", encoding="utf-8") as f:
                    messages = json.load(f).get("messages", [])
                print(f"[已载入 {len(messages)} 条]")
            else:
                print("[文件不存在]")
            continue
        if text.startswith("/sys "):
            system = text[5:].strip()
            print("[系统提示已更新，下一轮生效]")
            continue
        if text == "/stat":
            print(last_stat or "[还没有请求]")
            continue

        messages.append({"role": "user", "content": text})
        payload = ([{"role": "system", "content": system}] if system else []) + messages

        sys.stdout.write("AI > ")
        sys.stdout.flush()
        try:
            answer, first, total = stream_chat(
                args.base, args.model, payload, args.max_tokens, args.temperature)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            print(f"\n[HTTP {exc.code}] {detail}")
            messages.pop()
            continue
        except Exception as exc:  # 网络、超时、连接被拒
            print(f"\n[请求失败] {type(exc).__name__}: {exc}")
            print(f"[检查] {args.base}/healthz 是否可达，模型名 {args.model} 是否存在")
            messages.pop()
            continue

        print()
        if answer:
            messages.append({"role": "assistant", "content": answer})

        n_chars = len(answer)
        tps = n_chars / total if total > 0 else 0
        last_stat = (f"首字 {first:.2f}s   总 {total:.2f}s   "
                     f"{n_chars} 字   {tps:.1f} 字/秒   上下文 {len(messages)} 轮消息")
        print(f"      [{last_stat}]\n")

    if messages:
        print("[自动存档] " + save_session(messages, system, args))
    print("再见。")


def save_session(messages, system, args, path=""):
    if not path:
        os.makedirs(SESS_DIR, exist_ok=True)
        path = os.path.join(SESS_DIR, time.strftime("%Y%m%d-%H%M%S") + ".json")
    else:
        parent = os.path.dirname(os.path.abspath(path))
        if parent:
            os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({
            "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "model": args.model,
            "base": args.base,
            "system": system,
            "messages": messages,
        }, f, ensure_ascii=False, indent=2)
    return path


if __name__ == "__main__":
    main()
