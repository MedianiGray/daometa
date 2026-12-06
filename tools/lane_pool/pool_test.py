# 验证通道池分流：both/ 单发应落 CPU，并发时溢出到 GPU
import json, time, threading, urllib.request

HUB = "http://127.0.0.1:8400/v1/chat/completions"
MODEL = "both/qwen2.5-1.5b-instruct-q4_k_m"
PROMPT = "用一句话说明什么是页表。"
MAXOUT = 32

def ask(tag=""):
    body = json.dumps({"model": MODEL,
                       "messages": [{"role": "user", "content": PROMPT}],
                       "max_tokens": MAXOUT, "stream": False}).encode("utf-8")
    req = urllib.request.Request(HUB, data=body,
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=600) as r:
        lane = r.headers.get("x-hub-lane", "?")
        d = json.loads(r.read().decode("utf-8"))
    dt = time.time() - t0
    ct = d.get("usage", {}).get("completion_tokens", 0)
    return tag, lane, dt, ct

def show(rows, title):
    print(title)
    for tag, lane, dt, ct in rows:
        print(f"  {tag:<6} lane={lane:<6} {dt:5.2f}s  out={ct}")

if __name__ == "__main__":
    # 预热两路，避开首次惰性初始化
    for _ in range(2):
        ask("warm")

    show([ask("solo1")], "[单发]")
    show([ask("solo2"), ask("solo3")] if False else [ask("solo2")], "[单发]")

    # 3 并发：1 个应落 local，其余落 gpu
    res = []
    def run(i): res.append(ask(f"c{i}"))
    ts = [threading.Thread(target=run, args=(i,)) for i in range(3)]
    t0 = time.time()
    for t in ts: t.start()
    for t in ts: t.join()
    wall = time.time() - t0
    show(sorted(res), f"[3 并发] wall={wall:.2f}s")
    lanes = [r[1] for r in res]
    print("lane 分布:", {l: lanes.count(l) for l in set(lanes)})

    # 两条通道都健康时的 healthz 快照
    with urllib.request.urlopen("http://127.0.0.1:8400/healthz", timeout=10) as r:
        h = json.loads(r.read().decode("utf-8"))
    print("healthz lanes:", json.dumps(h.get("lanes"), ensure_ascii=False))
