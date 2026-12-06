# 池化净收益：并发度 2 时一请求对一通道，比"单通道跑同样并发"的聚合 tok/s
import json, time, threading, urllib.request

HUB = "http://127.0.0.1:8400/v1/chat/completions"
PROMPT = "请列出 20 条常用 Linux 命令，每行一条，只写命令名。"
MAXOUT = 96
TOTAL = 10
CONC = 2

def ask(model):
    body = json.dumps({"model": model,
                       "messages": [{"role": "user", "content": PROMPT}],
                       "max_tokens": MAXOUT, "stream": False}).encode("utf-8")
    req = urllib.request.Request(HUB, data=body,
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=600) as r:
        lane = r.headers.get("x-hub-lane", "-")
        d = json.loads(r.read().decode("utf-8"))
    return lane, d.get("usage", {}).get("completion_tokens", 0)

def run(model):
    lanes, toks = {}, 0
    t0 = time.time()
    for start in range(0, TOTAL, CONC):
        out = []
        def one():
            out.append(ask(model))
        ts = [threading.Thread(target=one) for _ in range(min(CONC, TOTAL - start))]
        for t in ts: t.start()
        for t in ts: t.join()
        for lane, ct in out:
            lanes[lane] = lanes.get(lane, 0) + 1
            toks += ct
    wall = time.time() - t0
    return wall, toks, lanes

if __name__ == "__main__":
    ask("local/qwen2.5-1.5b-instruct-q4_k_m")
    ask("both/qwen2.5-1.5b-instruct-q4_k_m")
    print(f"每轮 {TOTAL} 请求，并发 {CONC}，max_tokens {MAXOUT}")
    for tag, model in [("local 单通道", "local/qwen2.5-1.5b-instruct-q4_k_m"),
                       ("both  双通道", "both/qwen2.5-1.5b-instruct-q4_k_m")]:
        w, tk, ln = run(model)
        print(f"{tag:<14} 墙钟 {w:6.2f}s  总输出 {tk:4d} tok  聚合 {tk/w:5.2f} tok/s  {ln}")
