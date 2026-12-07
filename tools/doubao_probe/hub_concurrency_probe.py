# -*- coding: utf-8 -*-
"""并发压测：同时投 3 条任务，看 8400 是本机队列串行还是并发拖垮。

判据：
  - 三条都有结果（不丢） = 总线不丢任务
  - 总耗时 ≈ 单条之和（串行） 或 ≈ 单条耗时（并发）
  - 若出现 5xx / 空文本 = 记失败，说明并发下不稳
"""
import http.client
import io
import json
import threading
import time

PORT = 8400
N = 3
PROMPTS = [
    "用一句话说明什么是分页",
    "用一句话说明什么是索引",
    "用一句话说明什么是事务",
]
res = {}
lock = threading.Lock()


def req(method, path, body=None, timeout=600):
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=timeout)
    d = json.dumps(body, ensure_ascii=False).encode() if body else None
    c.request(method, path, body=d, headers={"Content-Type": "application/json"})
    r = c.getresponse()
    return r.status, json.loads(r.read().decode("utf-8", "replace"))


def feed(i):
    t0 = time.time()
    try:
        st, j = req("POST", "/api/task", {"route": "local", "prompt": PROMPTS[i], "max_tokens": 48})
        with lock:
            res[i] = {"feed_status": st, "id": j.get("id"), "feed_s": round(time.time() - t0, 2)}
    except Exception as e:
        with lock:
            res[i] = {"feed_error": repr(e)}


ths = [threading.Thread(target=feed, args=(i,)) for i in range(N)]
t_start = time.time()
for t in ths:
    t.start()
for t in ths:
    t.join()
feed_elapsed = time.time() - t_start
out = ["feed 三并发总耗时 %.2fs" % feed_elapsed]
for i in range(N):
    out.append("  第%d条 %s" % (i + 1, json.dumps(res.get(i, {}), ensure_ascii=False)))

# 轮询直到全部 done/error
deadline = time.time() + 600
final = {}
while time.time() < deadline:
    done = 0
    for i in range(N):
        tid = res.get(i, {}).get("id")
        if not tid or tid in final:
            done += 1
            continue
        try:
            st, j = req("GET", "/api/task/" + tid, timeout=30)
            t = j.get("task", {})
            if t.get("status") in ("done", "error"):
                final[tid] = t
                done += 1
        except Exception:
            pass
    if done >= N:
        break
    time.sleep(1)

total = time.time() - t_start
out.append("全部结束总耗时 %.2fs（含投递）" % total)
for tid, t in final.items():
    out.append("  %s  %s  %ss  %s字  err=%s" % (
        tid, t.get("status"), t.get("elapsed_s"), t.get("chars"), t.get("error")))
    out.append("    " + str(t.get("text", ""))[:120].replace("\n", " "))

io.open(r"C:\Users\35342\AppData\Local\Temp\concur.out", "w", encoding="utf-8").write("\n".join(out))
print("ok")
