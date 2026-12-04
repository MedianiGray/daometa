#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Measure the real limit of this machine: prefill / decode speed and RSS
under different n_ctx, KV cache type, thread count and batch size.

Engine: llama-cpp-python 0.3.38, low-level eval() so prefill and decode are
timed separately (no tokenizer / sampler overhead in the number).

Output: one JSON object per run, appended to --out file, also printed.

Only ASCII is written to stdout so PowerShell never chokes on encoding.
"""

import argparse
import ctypes
import gc
import json
import os
import sys
import time
from ctypes import wintypes

from llama_cpp import Llama

GGML = {"f16": 1, "q8_0": 8, "q4_0": 2, "f32": 0}


class PMC(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
    ]


def rss_mb() -> float:
    try:
        k32 = ctypes.WinDLL("kernel32")
        psapi = ctypes.WinDLL("psapi")
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        h = k32.GetCurrentProcess()
        c = PMC()
        c.cb = ctypes.sizeof(PMC)
        if psapi.GetProcessMemoryInfo(h, ctypes.byref(c), c.cb):
            return round(c.WorkingSetSize / 1048576, 1)
        return -2.0
    except Exception:
        return -3.0


def build_prompt(tok_target: int, tok) -> list:
    """Build a Chinese prompt of roughly tok_target tokens."""
    unit = "本机推理服务的实际速度，取决于内存带宽与模型体积的比值，以及每一层算子是否被频繁换页。"
    text = ""
    while len(tok(text.encode("utf-8"))) < tok_target:
        text += unit
    ids = tok(text.encode("utf-8"))
    return ids[:tok_target]


def one_run(a) -> dict:
    t_load0 = time.perf_counter()
    llm = Llama(
        model_path=a.model,
        n_ctx=a.ctx,
        n_threads=a.threads,
        n_batch=a.batch,
        n_ubatch=a.ubatch,
        use_mmap=True,
        use_mlock=a.mlock,
        type_k=GGML[a.tk],
        type_v=GGML[a.tv],
        flash_attn=a.flash,
        verbose=False,
    )
    load_s = round(time.perf_counter() - t_load0, 2)
    rss_after_load = rss_mb()

    ids = build_prompt(a.prompt_tok, llm.tokenize)
    n_prompt = len(ids)

    # ---- prefill ----
    llm.reset()
    t0 = time.perf_counter()
    llm.eval(ids)
    t1 = time.perf_counter()
    prefill_s = t1 - t0

    # ---- decode (greedy, no sampler noise) ----
    gen = 0
    for _ in range(a.gen):
        tid = llm.sample(top_k=1, top_p=1.0, temp=0.0)
        llm.eval([tid])
        gen += 1
    t2 = time.perf_counter()
    decode_s = t2 - t1

    res = {
        "model": os.path.basename(a.model),
        "ctx": a.ctx,
        "tk": a.tk,
        "tv": a.tv,
        "threads": a.threads,
        "batch": a.batch,
        "ubatch": a.ubatch,
        "flash": a.flash,
        "mlock": a.mlock,
        "load_s": load_s,
        "prompt_tok": n_prompt,
        "prefill_s": round(prefill_s, 2),
        "prefill_tok_s": round(n_prompt / prefill_s, 1) if prefill_s > 0 else None,
        "gen_tok": gen,
        "decode_s": round(decode_s, 2),
        "decode_tok_s": round(gen / decode_s, 2) if decode_s > 0 else None,
        "rss_after_load_mb": rss_after_load,
        "rss_peak_mb": rss_mb(),
    }

    del llm
    gc.collect()
    time.sleep(1.0)
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--ctx", type=int, default=2048)
    ap.add_argument("--tk", default="f16", choices=list(GGML))
    ap.add_argument("--tv", default="f16", choices=list(GGML))
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--batch", type=int, default=256)
    ap.add_argument("--ubatch", type=int, default=256)
    ap.add_argument("--flash", action="store_true")
    ap.add_argument("--mlock", action="store_true")
    ap.add_argument("--prompt-tok", type=int, default=900)
    ap.add_argument("--gen", type=int, default=64)
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    try:
        res = one_run(a)
    except Exception as exc:
        res = {"model": os.path.basename(a.model), "ctx": a.ctx, "tk": a.tk,
               "tv": a.tv, "threads": a.threads, "error": f"{type(exc).__name__}: {exc}"}

    line = json.dumps(res, ensure_ascii=True)
    print(line, flush=True)
    if a.out:
        with open(a.out, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
