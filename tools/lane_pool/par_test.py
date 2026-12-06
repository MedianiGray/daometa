# 双通道并发测试：local(CPU, 11434/8420) vs gpu(AMD OpenCL, 8430)
# 目的：判断两条通道并行时是否互相抢占，以及各自的稳定 t/s
import json, time, threading, urllib.request, statistics

HUB = "http://127.0.0.1:8400/v1/chat/completions"
M_LOCAL = "local/qwen2.5-1.5b-instruct-q4_k_m"
M_GPU   = "gpu/qwen2.5-1.5b-instruct-q4_k_m"
PROMPT = "请用一句话说明什么是虚拟内存，不要展开。"
MAXOUT = 32

def ask(model, text=PROMPT, max_tokens=MAXOUT):
    body = json.dumps({"model": model,
                       "messages": [{"role": "user", "content": text}],
                       "max_tokens": max_tokens, "stream": False}).encode("utf-8")
    req = urllib.request.Request(HUB, data=body,
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=600) as r:
        d = json.loads(r.read().decode("utf-8"))
    dt = time.time() - t0
    u = d.get("usage", {})
    return dt, u.get("prompt_tokens", 0), u.get("completion_tokens", 0)

def tps(dt, ct):
    return ct / dt if dt > 0 and ct > 0 else 0.0

def warmup():
    for m in (M_LOCAL, M_GPU):
        for _ in range(2):
            try: ask(m, "你好", 8)
            except Exception as e: print("warm err", m, e)

def solo(model, reps=3):
    rows = []
    for _ in range(reps):
        dt, pt, ct = ask(model)
        rows.append((dt, pt, ct, tps(dt, ct)))
    dt = statistics.median([r[0] for r in rows])
    ct = statistics.median([r[2] for r in rows])
    return dt, ct, ct / dt, rows

def parallel(reps=3):
    """同一时刻各发一条，测两通道互扰。"""
    out = []
    for _ in range(reps):
        res = {}
        def run(k, m):
            res[k] = ask(m)
        ts = [threading.Thread(target=run, args=("local", M_LOCAL)),
              threading.Thread(target=run, args=("gpu",   M_GPU))]
        t0 = time.time()
        for t in ts: t.start()
        for t in ts: t.join()
        wall = time.time() - t0
        out.append((wall, res))
    return out

if __name__ == "__main__":
    warmup()
    ldt, lct, ltps, lrows = solo(M_LOCAL)
    gdt, gct, gtps, grows = solo(M_GPU)
    print(f"[solo-local] median {ldt:.2f}s  out={lct:.0f}  {ltps:.2f} tok/s")
    print(f"[solo-gpu  ] median {gdt:.2f}s  out={gct:.0f}  {gtps:.2f} tok/s")

    pr = parallel()
    lw = statistics.median([r[1]["local"][0] for r in pr])
    gw = statistics.median([r[1]["gpu"][0] for r in pr])
    wall = statistics.median([r[0] for r in pr])
    print(f"[par-local ] {lw:.2f}s  相对单条 {lw/ldt:.2f}x")
    print(f"[par-gpu   ] {gw:.2f}s  相对单条 {gw/gdt:.2f}x")
    print(f"[par-wall  ] {wall:.2f}s  串行需 {ldt+gdt:.2f}s")
    thr_seq = 2.0 / (ldt + gdt)
    thr_par = 2.0 / wall
    print(f"[throughput] 串行 {thr_seq:.3f} req/s -> 并行 {thr_par:.3f} req/s ({thr_par/thr_seq:.2f}x)")
