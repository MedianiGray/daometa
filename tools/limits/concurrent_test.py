#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Does concurrency actually help on this machine?

llama-server --parallel N is hard to emulate exactly, but the question that
matters is simple: with the SAME total thread budget, is it faster to serve
two requests one-after-another, or at the same time?

  mode serial : 1 process, T threads, 2 requests back to back
  mode par    : 2 processes, T/2 threads each, both start at the same moment

If wall time in "par" is about half of "serial", concurrency wins.
If it is about equal, the memory bus is the bottleneck and --parallel gains nothing.

Usage:
    python concurrent_test.py --model ... --threads 8 --gen 64
"""

import argparse
import json
import multiprocessing as mp
import os
import sys
import time

UNIT = "本机推理服务的实际速度，取决于内存带宽与模型体积的比值，以及每一层算子是否被频繁换页。"


def build_ids(tok, target):
    text = ""
    while len(tok(text.encode("utf-8"))) < target:
        text += UNIT
    return tok(text.encode("utf-8"))[:target]


def _worker(model, ctx, threads, gen, prompt_tok, go, q):
    from llama_cpp import Llama
    llm = Llama(model_path=model, n_ctx=ctx, n_threads=threads, verbose=False)
    ids = build_ids(llm.tokenize, prompt_tok)

    # warm up: fill KV once so the timed part is pure decode
    llm.reset()
    llm.eval(ids)
    for _ in range(2):
        tid = llm.sample(top_k=1, top_p=1.0, temp=0.0)
        llm.eval([tid])
    llm.reset()
    llm.eval(ids)

    go.wait()
    t0 = time.perf_counter()
    for _ in range(gen):
        tid = llm.sample(top_k=1, top_p=1.0, temp=0.0)
        llm.eval([tid])
    t1 = time.perf_counter()
    q.put({"pid": os.getpid(), "sec": round(t1 - t0, 3)})


def run_par(model, ctx, threads_each, gen, prompt_tok, n):
    ctx_mp = mp.get_context("spawn")
    go = ctx_mp.Event()
    q = ctx_mp.Queue()
    ps = [ctx_mp.Process(target=_worker, args=(model, ctx, threads_each, gen, prompt_tok, go, q))
          for _ in range(n)]
    for p in ps:
        p.start()
    # give every worker time to load the model before the gun fires
    time.sleep(1.0)
    deadline = time.time() + 300
    while q.qsize() < 0 and time.time() < deadline:
        time.sleep(0.2)
    time.sleep(3.0)

    t0 = time.perf_counter()
    go.set()
    res = [q.get(timeout=600) for _ in range(n)]
    t1 = time.perf_counter()

    for p in ps:
        p.join(timeout=30)
        if p.is_alive():
            p.terminate()

    wall = t1 - t0
    return {
        "mode": f"par{n}",
        "threads_each": threads_each,
        "wall_s": round(wall, 3),
        "per_req": res,
        "total_tok": gen * n,
        "total_tok_s": round(gen * n / wall, 2),
    }


def run_serial(model, ctx, threads, gen, prompt_tok, n):
    from llama_cpp import Llama
    llm = Llama(model_path=model, n_ctx=ctx, n_threads=threads, verbose=False)
    ids = build_ids(llm.tokenize, prompt_tok)

    llm.reset()
    llm.eval(ids)
    per = []
    t_all0 = time.perf_counter()
    for _ in range(n):
        llm.reset()
        llm.eval(ids)
        t0 = time.perf_counter()
        for _ in range(gen):
            tid = llm.sample(top_k=1, top_p=1.0, temp=0.0)
            llm.eval([tid])
        t1 = time.perf_counter()
        per.append(round(t1 - t0, 3))
    t_all1 = time.perf_counter()

    wall = t_all1 - t_all0
    return {
        "mode": f"serial{n}",
        "threads_each": threads,
        "wall_s": round(wall, 3),
        "per_req": per,
        "total_tok": gen * n,
        "total_tok_s": round(gen * n / wall, 2),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--ctx", type=int, default=2048)
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--gen", type=int, default=64)
    ap.add_argument("--prompt-tok", type=int, default=300)
    ap.add_argument("--n", type=int, default=2, help="requests / workers")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    rows = []
    try:
        rows.append(run_serial(a.model, a.ctx, a.threads, a.gen, a.prompt_tok, a.n))
    except Exception as exc:
        rows.append({"mode": "serial", "error": f"{type(exc).__name__}: {exc}"})
    try:
        rows.append(run_par(a.model, a.ctx, max(1, a.threads // a.n), a.gen, a.prompt_tok, a.n))
    except Exception as exc:
        rows.append({"mode": "par", "error": f"{type(exc).__name__}: {exc}"})

    for r in rows:
        line = json.dumps(r, ensure_ascii=True)
        print(line, flush=True)
        if a.out:
            with open(a.out, "a", encoding="utf-8") as f:
                f.write(line + "\n")
    return 0


if __name__ == "__main__":
    mp.freeze_support()
    sys.exit(main())
