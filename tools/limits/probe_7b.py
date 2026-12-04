"""7B 极限压测：在 8 GB 物理机上验证 Q4_K_M 7B 是否"可跑"，而不只是"能加载"。

与 probe_limit.py 的区别：
  1. 后台线程按 200 ms 采样【系统空闲内存】和【本进程 RSS】，记录全程最小值；
  2. 空闲内存跌破 --floor-mb 立即抛异常中止，避免把页文件打爆导致系统卡死；
  3. prefill / decode 分开计时，报 tok/s。

用法：
  python tools/limits/probe_7b.py --ctx 512 --batch 64 --prompt-tok 128 --gen 24
"""
import argparse
import ctypes
import json
import os
import sys
import threading
import time

import llama_cpp

M7 = r"I:\AI\models\qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf"

k32 = ctypes.windll.kernel32
psapi = ctypes.windll.psapi


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_ulong),
        ("PageFaultCount", ctypes.c_ulong),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def rss_mb():
    pmc = PROCESS_MEMORY_COUNTERS()
    pmc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
    h = k32.GetCurrentProcess()
    if not psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb):
        return -1.0
    return pmc.WorkingSetSize / (1024 * 1024)


def sys_free_mb():
    ms = MEMORYSTATUSEX()
    ms.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if not k32.GlobalMemoryStatusEx(ctypes.byref(ms)):
        return -1.0
    return ms.ullAvailPhys / (1024 * 1024)


class Monitor(threading.Thread):
    def __init__(self, floor_mb, interval=0.2):
        super().__init__(daemon=True)
        self.floor = floor_mb
        self.interval = interval
        self.min_free = 1e9
        self.max_rss = 0.0
        self.trip = False
        self.stop_flag = threading.Event()
        self.t0 = time.time()
        self.trace = []

    def run(self):
        while not self.stop_flag.is_set():
            f = sys_free_mb()
            r = rss_mb()
            self.min_free = min(self.min_free, f)
            self.max_rss = max(self.max_rss, r)
            self.trace.append((round(time.time() - self.t0, 2), round(f), round(r)))
            if f >= 0 and f < self.floor:
                self.trip = True
                return
            self.stop_flag.wait(self.interval)

    def stop(self):
        self.stop_flag.set()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=M7)
    ap.add_argument("--ctx", type=int, default=512)
    ap.add_argument("--batch", type=int, default=64)
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--prompt-tok", type=int, default=128)
    ap.add_argument("--gen", type=int, default=24)
    ap.add_argument("--floor-mb", type=float, default=120.0)
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    rec = {
        "model": os.path.basename(args.model),
        "ctx": args.ctx,
        "batch": args.batch,
        "threads": args.threads,
        "prompt_tok_target": args.prompt_tok,
        "gen": args.gen,
        "floor_mb": args.floor_mb,
    }

    free0 = sys_free_mb()
    rec["sys_free_before_mb"] = round(free0)

    # 中文提示，按字数重复到目标 token 量级
    base = "本机算力极限测试，用于测量推理速度与内存占用。"
    reps = max(1, args.prompt_tok // 20)
    prompt = (base * reps)[: args.prompt_tok * 3]

    mon = Monitor(floor_mb=args.floor_mb)
    mon.start()

    t_load0 = time.time()
    status = "ok"
    llm = None
    try:
        llm = llama_cpp.Llama(
            model_path=args.model,
            n_ctx=args.ctx,
            n_batch=args.batch,
            n_ubatch=args.batch,
            n_threads=args.threads,
            flash_attn=True,
            verbose=False,
        )
        rec["load_s"] = round(time.time() - t_load0, 2)
        rec["rss_after_load_mb"] = round(rss_mb())
        rec["sys_free_after_load_mb"] = round(sys_free_mb())

        if mon.trip:
            raise MemoryError("low memory right after load")

        # prefill
        t0 = time.time()
        llm.reset()
        llm.eval(llm.tokenize(prompt.encode("utf-8")))
        rec["prefill_s"] = round(time.time() - t0, 2)
        rec["prompt_tokens"] = len(llm.tokenize(prompt.encode("utf-8")))
        if rec["prompt_tokens"]:
            rec["prefill_tps"] = round(rec["prompt_tokens"] / max(rec["prefill_s"], 1e-9), 2)

        # decode
        t1 = time.time()
        n = 0
        for _ in range(args.gen):
            llm.eval([llm.token_eos() if False else llm.tokenize(b"a")[0]])
            n += 1
            if mon.trip:
                raise MemoryError("low memory during decode")
        rec["decode_s"] = round(time.time() - t1, 2)
        rec["decode_tokens"] = n
        rec["decode_tps"] = round(n / max(rec["decode_s"], 1e-9), 2)

    except MemoryError as e:
        status = "aborted_low_memory"
        rec["error"] = str(e)
    except Exception as e:
        status = "error"
        rec["error"] = type(e).__name__ + ": " + str(e)[:300]
    finally:
        mon.stop()
        mon.join(timeout=2)

    rec["status"] = status
    rec["min_sys_free_mb"] = round(mon.min_free) if mon.min_free < 1e8 else None
    rec["max_rss_mb"] = round(mon.max_rss)
    rec["monitor_samples"] = len(mon.trace)
    rec["total_s"] = round(time.time() - t_load0, 2)

    line = json.dumps(rec, ensure_ascii=False)
    if args.out:
        with open(args.out, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    print(line)

    if llm is not None:
        del llm


if __name__ == "__main__":
    main()
