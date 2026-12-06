# 拆开 8430 的 prefill 与 decode：用两种输出长度求边际解码速率
import json, time, statistics, urllib.request

def ask(port, model, max_tokens, prompt="用一句话说明什么是页表。"):
    body = json.dumps({"model": model,
                       "messages": [{"role": "user", "content": prompt}],
                       "max_tokens": max_tokens, "stream": False}).encode("utf-8")
    req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/chat/completions", data=body,
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=600) as r:
        d = json.loads(r.read().decode("utf-8"))
    return time.time() - t0, d.get("usage", {})

def meas(port, model, n, reps=3):
    ts, cs = [], []
    for _ in range(reps):
        dt, u = ask(port, model, n)
        ts.append(dt); cs.append(u.get("completion_tokens", 0))
    return statistics.median(ts), statistics.median(cs)

def report(tag, port, model):
    t32, c32 = meas(port, model, 32)
    t128, c128 = meas(port, model, 128)
    dec = (t128 - t32) / max(1e-9, (c128 - c32))
    print(f"[{tag}] 32tok {t32:.2f}s  128tok {t128:.2f}s  "
          f"边际解码 {1/dec:.2f} tok/s  (out {c32:.0f}->{c128:.0f})")

if __name__ == "__main__":
    report("gpu 8430", 8430, "qwen2.5-1.5b-instruct-q4_k_m")
    report("local 11434", 11434, "qwen2.5-1.5b-instruct-q4_k_m")
