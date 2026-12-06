# 通道互备验证：一条通道挂掉时，池化请求应自动落到另一条，并且响应头带 x-hub-fallback
import json, time, threading, urllib.request

HUB = "http://127.0.0.1:8400/v1/chat/completions"
MODEL = "both/qwen2.5-1.5b-instruct-q4_k_m"

def ask():
    body = json.dumps({"model": MODEL,
                       "messages": [{"role": "user", "content": "用一句话说明什么是缺页中断。"}],
                       "max_tokens": 24, "stream": False}).encode("utf-8")
    req = urllib.request.Request(HUB, data=body,
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=120) as r:
        return (r.headers.get("x-hub-lane"), r.headers.get("x-hub-fallback"),
                round(time.time() - t0, 2), r.status)

if __name__ == "__main__":
    res = []
    ts = [threading.Thread(target=lambda: res.append(ask())) for _ in range(2)]
    for t in ts: t.start()
    for t in ts: t.join()
    for lane, fb, dt, st in res:
        print(f"status={st} lane={lane} fallback={fb} {dt}s")
