#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本机算力体检：一条命令回答「这台机器现在能跑什么、跑多快、卡在哪」。

用法：
    python doctor.py
    python doctor.py --base http://127.0.0.1:11434 --model local-3b
    python doctor.py --bw 22.9          # 已知内存带宽时传入，用于算理论天花板

输出五段：端点 / 模型 / 内存 / 实测 / 判定。
"""

import argparse
import ctypes
import json
import os
import platform
import subprocess
import sys
import time
import urllib.request


def mem_gb():
    """返回 (物理 GB, 提交上限 GB 或 None)。"""
    if sys.platform.startswith("win"):
        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = MS()
        m.dwLength = ctypes.sizeof(MS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return round(m.ullTotalPhys / 2**30, 2), round(m.ullTotalPageFile / 2**30, 2)
    try:
        info = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":", 1)
                info[k] = int(v.strip().split()[0]) * 1024
        total = round(info["MemTotal"] / 2**30, 2)
        swap = info.get("SwapTotal", 0)
        return total, round((info["MemTotal"] + swap) / 2**30, 2)
    except Exception:
        return 0.0, None


def cpu_name():
    if sys.platform.startswith("win"):
        try:
            out = subprocess.run(["wmic", "cpu", "get", "name"], capture_output=True, text=True,
                                 encoding="utf-8", errors="replace").stdout
            return " ".join(out.split()[1:]) or "unknown"
        except Exception:
            return "unknown"
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except Exception:
        pass
    return platform.processor() or "unknown"


def get(url, timeout=3):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace")


def list_models(base):
    for path in ("/v1/models", "/api/tags", "/models"):
        try:
            st, body = get(base.rstrip("/") + path)
            if st != 200:
                continue
            j = json.loads(body)
            if "data" in j:
                return [m.get("id") for m in j["data"]]
            if "models" in j:  # ollama 原生
                return [m.get("name") for m in j["models"]]
        except Exception:
            continue
    return []


def timed_chat(base, model, max_tokens=64):
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "用一句话说明什么是内存带宽。"}],
        "max_tokens": max_tokens, "temperature": 0.2, "stream": False,
    }
    req = urllib.request.Request(
        base.rstrip("/") + "/v1/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer local"},
        method="POST")
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=300) as r:
        body = json.loads(r.read().decode("utf-8"))
    el = max(time.time() - t0, 0.01)
    u = body.get("usage") or {}
    comp = u.get("completion_tokens") or 0
    return comp / el, comp, el


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:11434")
    ap.add_argument("--model", default="")
    ap.add_argument("--bw", type=float, default=0, help="内存带宽 GB/s（实测聚合值），用于算理论天花板")
    a = ap.parse_args()

    print("=" * 56)
    print("本机算力体检")
    print("=" * 56)

    phys, commit = mem_gb()
    print(f"CPU     : {cpu_name()}")
    print(f"物理内存: {phys} GB" + (f"（提交上限 {commit} GB）" if commit else ""))

    # 1 端点
    alive = False
    try:
        get(a.base.rstrip("/") + "/v1/models")
        alive = True
    except Exception as e:
        print(f"端点    : ✗ 不通（{a.base}）  {type(e).__name__}")
        print("\n判定：推理服务没起。先执行 ai-serve.ps1 -Model 3b 再体检。")
        return 1
    print(f"端点    : ✓ {a.base}")

    # 2 模型
    models = list_models(a.base)
    print(f"已加载  : {', '.join(models) if models else '（服务未报模型列表）'}")
    model = a.model or (models[0] if models else "")

    # 3 实测
    if not model:
        print("\n判定：不知道用哪个模型测。加 --model 指定。")
        return 2
    try:
        tps, comp, el = timed_chat(a.base, model)
        print(f"实测    : {tps:.2f} tok/s（{comp} tok / {el:.2f}s，模型 {model}）")
    except Exception as e:
        print(f"实测    : ✗ {type(e).__name__}: {e}")
        print("\n判定：端点通但推理失败。多半是模型名不对或权重没下载完。")
        return 3

    # 4 理论天花板（内存带宽 / 每 token 需过的权重量）
    judge = []
    if a.bw:
        # 粗估：3B Q4≈1.7 GB，7B Q4≈4.1 GB，14B Q4≈8.2 GB，按 4.5 bit/param
        for name, gb in (("3B Q4", 1.7), ("7B Q4", 4.1), ("14B Q4", 8.2)):
            ceil = a.bw / gb
            judge.append(f"{name}: 上限≈{ceil:.1f} tok/s")
        print("理论天花板: " + " | ".join(judge) + f"（按带宽 {a.bw} GB/s）")

    # 5 判定
    print("-" * 56)
    if tps >= 12:
        v = "跑得舒服：3B 可用，短对话/批量任务都行"
    elif tps >= 6:
        v = "可用：3B 适合批量粗活，交互式会有点等"
    elif tps >= 2.5:
        v = "勉强：只适合跑批（一次投很多，慢慢出），不适合对话"
    else:
        v = "太慢：低于 2.5 tok/s，人机交互基本没法用，建议降档或换节点"
    print(f"判定    : {v}")

    if phys and phys < 10:
        print(f"内存约束: {phys} GB —— 只能串行，别并发；7B 会大量换页")
    if commit and phys and commit - phys < 4 and sys.platform.startswith("win"):
        print("页文件  : 余量小，7B 以上容易 OOM，先把 pagefile 拉到 8 GB 固定")

    print("\n下一步：把 tok/s 和 mem 写进 pool/nodes/<你的节点>.json，dispatch 就会按能力派活。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
