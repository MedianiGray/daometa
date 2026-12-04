#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Run a matrix of probe_limit.one_run() configurations and dump results as JSONL.

Usage:
    python run_matrix.py --set 1.5b --out results_15b.jsonl
    python run_matrix.py --set 3b   --out results_3b.jsonl
    python run_matrix.py --set 7b   --out results_7b.jsonl
"""

import argparse
import json
import os
import sys
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from probe_limit import one_run  # noqa: E402

M15 = r"C:\AI\models\qwen2.5-1.5b-instruct-q4_k_m.gguf"
M15Q8 = r"I:\AI\models\qwen2.5-1.5b-instruct-q8_0.gguf"
M3 = r"C:\AI\models\qwen2.5-3b-instruct-q4_k_m.gguf"
M7 = r"I:\AI\models\qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf"

SETS = {
    "1.5b": [
        # ctx, tk, tv, threads, flash, prompt, gen, note
        (2048, "f16",  "f16",  8, False, 900, 64, "baseline"),
        (2048, "q8_0", "q8_0", 8, False, 900, 64, "kv q8"),
        (2048, "q4_0", "q4_0", 8, False, 900, 64, "kv q4"),
        (4096, "f16",  "f16",  8, False, 3500, 64, "ctx4k f16"),
        (4096, "q8_0", "q8_0", 8, False, 3500, 64, "ctx4k q8"),
        (8192, "q8_0", "q8_0", 8, False, 7000, 64, "ctx8k q8"),
        (2048, "f16",  "f16",  8, True,  900, 64, "flash-attn"),
        (2048, "f16",  "f16",  4, False, 900, 64, "threads4"),
        (2048, "f16",  "f16",  6, False, 900, 64, "threads6"),
    ],
    "kv": [
        # V cache quantization inside llama.cpp historically requires flash-attn.
        # These rows isolate: which combination is even accepted, and what it costs/gains.
        (2048, "f16",  "f16",  8, True,  900, 64, "flash f16 control"),
        (2048, "q8_0", "q8_0", 8, True,  900, 64, "flash + kv q8"),
        (2048, "q4_0", "q4_0", 8, True,  900, 64, "flash + kv q4"),
        (2048, "q8_0", "f16",  8, False, 900, 64, "K-only q8, no flash"),
        (4096, "q8_0", "q8_0", 8, True,  3500, 64, "ctx4k flash + kv q8"),
        (8192, "q8_0", "q8_0", 8, True,  7000, 64, "ctx8k flash + kv q8"),
    ],
    "3b": [
        (2048, "f16",  "f16",  8, False, 900, 64, "baseline"),
        (2048, "q8_0", "q8_0", 8, False, 900, 64, "kv q8"),
        (4096, "q8_0", "q8_0", 8, False, 3500, 64, "ctx4k q8"),
    ],
    "7b": [
        (2048, "f16",  "f16",  8, False, 900, 64, "baseline"),
        (2048, "q8_0", "q8_0", 8, False, 900, 64, "kv q8"),
    ],
}

MODELS = {"1.5b": M15, "1.5b-q8": M15Q8, "3b": M3, "7b": M7, "kv": M15}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", required=True, choices=list(SETS))
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    model = MODELS[a.set]
    if not os.path.exists(model):
        print(json.dumps({"error": "model not found", "path": model}))
        return 1

    print(f"# matrix={a.set} model={os.path.basename(model)}", flush=True)

    for ctx, tk, tv, th, fl, pt, gen, note in SETS[a.set]:
        ns = SimpleNamespace(
            model=model, ctx=ctx, tk=tk, tv=tv, threads=th,
            batch=256, ubatch=256, flash=fl, mlock=False,
            prompt_tok=pt, gen=gen,
        )
        try:
            r = one_run(ns)
        except Exception as exc:
            r = {"ctx": ctx, "tk": tk, "tv": tv, "threads": th,
                 "error": f"{type(exc).__name__}: {exc}"}
        r["note"] = note
        line = json.dumps(r, ensure_ascii=True)
        print(line, flush=True)
        with open(a.out, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    return 0


if __name__ == "__main__":
    sys.exit(main())
