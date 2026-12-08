#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""逐个实测方舟账号里的 chat 模型：谁 200、谁被额度暂停、谁参数不对。

为什么直连方舟而不是走 8400：
  网关有降级链，某个模型 429 会静默落到 arkds 并回 200，测出来全是"好的"。
  要看真身就必须绕开降级，所以这里直接打 ark 的 chat/completions，
  只读不改（不写 hub.json、不碰 keys.env、不动额度）。

输出：
  I:\\AI\\logs\\ark_model_probe.json   逐模型结果
  I:\\AI\\logs\\ark_model_probe.md     人看的表

用法：python probe_ark_models.py [--limit 3] [--only doubao-seed-2-1-turbo]
"""
import json, os, sys, time, threading, urllib.request, urllib.error

CONF = r"I:\AI\config"
KEYS = os.path.join(CONF, "keys.env")
MODELS = os.path.join(CONF, "models.json")
LOGDIR = r"I:\AI\logs"
URL = "https://ark.cn-beijing.volces.com/api/v3/chat/completions"
OUT_J = os.path.join(LOGDIR, "ark_model_probe.json")
OUT_M = os.path.join(LOGDIR, "ark_model_probe.md")


def read_key(name="ARK_API_KEY"):
    for line in open(KEYS, "r", encoding="utf-8", errors="replace"):
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        if k.strip() == name:
            return v.strip().strip('"').strip("'")
    return ""


def probe(model, key, timeout=90):
    body = {
        "model": model,
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": 1,
        "stream": False,
    }
    # 只说"要一个字"，别让思考链把 1 个 token 的预算全吃掉（thinking 状态下 max_tokens=1 会空回）
    body["thinking"] = {"type": "disabled"}
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(URL, data=data, headers={
        "Authorization": "Bearer " + key,
        "Content-Type": "application/json",
    })
    t0 = time.time()
    status, payload, err = 0, b"", ""
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status, payload = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, payload = e.code, e.read()
    except Exception as exc:                     # 超时 / 连接断
        err = "%s: %s" % (type(exc).__name__, exc)
    dt = int((time.time() - t0) * 1000)
    code, msg, usage = "", "", None
    try:
        doc = json.loads(payload.decode("utf-8")) if payload else {}
        e = doc.get("error") or {}
        code = e.get("code") or doc.get("code") or ""
        msg = (e.get("message") or doc.get("message") or "")[:180]
        usage = doc.get("usage")
    except Exception:
        pass
    return {"model": model, "status": status, "ms": dt, "error_code": code,
            "error_msg": msg, "usage": usage, "transport_error": err}


def main():
    only = None
    limit = None
    a = sys.argv[1:]
    for i, x in enumerate(a):
        if x == "--only" and i + 1 < len(a):
            only = a[i + 1]
        if x == "--limit" and i + 1 < len(a):
            limit = int(a[i + 1])
    key = read_key()
    if not key:
        print("no ARK_API_KEY", file=sys.stderr)
        return 2
    doc = json.load(open(MODELS, "r", encoding="utf-8"))
    todo = [m["id"] for m in doc["models"] if m.get("chat")]
    if only:
        todo = [m for m in todo if only in m]
    if limit:
        todo = todo[:limit]
    print("probing %d models ..." % len(todo))

    results, lock = [], threading.Lock()

    def work(mid):
        r = probe(mid, key)
        with lock:
            results.append(r)
            print("%-42s %s %6dms %s" % (mid, r["status"], r["ms"], r["error_code"] or "-"), flush=True)

    threads = []
    for mid in todo:
        t = threading.Thread(target=work, args=(mid,))
        t.start()
        threads.append(t)
        while sum(1 for x in threads if x.is_alive()) >= 4:   # 最多四条并发
            time.sleep(0.2)
    for t in threads:
        t.join()

    results.sort(key=lambda x: (x["status"] != 200, x["model"]))
    ok = [r for r in results if r["status"] == 200]
    summary = {
        "probed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "count": len(results),
        "ok": len(ok),
        "results": results,
    }
    with open(OUT_J, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)

    # 把实测结果回写进 models.json：网关按 probe.ok 决定哪些名字进 /v1/models、
    # 哪些名字直接拒。没有这一步，清单里"看得见"和"打得通"是两回事，
    # 客户端挑一个 404 的模型，降级链会换成别的脑子回 200 —— 假成功。
    if "--no-merge" not in sys.argv:
        byid = {r["model"]: r for r in results}
        for m in doc["models"]:
            r = byid.get(m["id"])
            if r:
                m["probe"] = {
                    "status": r["status"],
                    "ok": r["status"] == 200,
                    "error_code": r["error_code"] or "",
                    "ms": r["ms"],
                    "verified_at": summary["probed_at"],
                }
        doc["probed_at"] = summary["probed_at"]
        doc["probing"] = {"count": len(results), "ok": len(ok)}
        tmp = MODELS + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
        os.replace(tmp, MODELS)
        print("merged probe status into %s" % MODELS)

    lines = ["# 方舟 chat 模型逐个实测", "",
             "探测时间 %s，共 %d 个，%d 个能出字。" % (summary["probed_at"], len(results), len(ok)),
             "", "| # | 模型 | HTTP | 耗时ms | 错误码 | 说明 |", "|---|---|---|---|---|---|"]
    for i, r in enumerate(results, 1):
        note = r["error_msg"].replace("|", "/") or r["transport_error"] or "-"
        lines.append("| %d | %s | %s | %d | %s | %s |" % (
            i, r["model"], r["status"], r["ms"], r["error_code"] or "-", note))
    with open(OUT_M, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("written %s / %s  ok=%d/%d" % (OUT_J, OUT_M, len(ok), len(results)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
