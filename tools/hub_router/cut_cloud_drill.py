# -*- coding: utf-8 -*-
r"""断云端演练：另起一个隔离的 hubrouter 实例，云端 key 全部缺席，验证降级链必落本机。

用法（PowerShell）：
    python tools\hub_router\cut_cloud_drill.py
    python tools\hub_router\cut_cloud_drill.py --port 8401 --prompt "用一句中文说明你在哪跑"

它做什么：
1. 读生产配置 hub.json，拷一份到 --work 目录，只改 listen_port / ledger；
2. 从副本里剔掉 gpu 路由（8430 的服务常年不起，留着只会让降级链多一步无效重试）；
3. keys 文件写空，**并在子进程环境里 pop 掉所有云端 key**——只清空文件不够，
   进程环境中若已有同名变量，网关照样能取到，实验就成了自欺；
4. 起实例、等 /healthz、按一条云端路由打一次、打印 x-hub-fallback；
5. 无论成败都杀进程。

退出码：0 = 降级到本机且出字；1 = 未降级 / 未出字 / 实例没起来。
"""
import argparse
import http.client
import json
import os
import subprocess
import sys
import time

PROD_CFG = r"I:\AI\config\hub.json"
HUB = r"I:\AI\tokenhub\hubrouter.py"
WORK = r"I:\AI\work\s2"
CLOUD_KEYS = ["ARK_API_KEY", "DEEPSEEK_API_KEY", "MOONSHOT_API_KEY", "ZHIPU_API_KEY", "OPENROUTER_API_KEY"]


def build_isolation(port, work):
    os.makedirs(work, exist_ok=True)
    cfg = json.load(open(PROD_CFG, encoding="utf-8"))
    cfg["listen_port"] = port
    cfg["ledger"] = os.path.join(work, "usage_drill.jsonl")
    cfg["routes"] = [r for r in cfg["routes"] if r.get("name") != "gpu"]
    for k, chain in cfg.get("fallback", {}).items():
        cfg["fallback"][k] = [x for x in chain if x != "gpu"]
    cfg_path = os.path.join(work, "hub.json")
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    keys_path = os.path.join(work, "keys.env")
    with open(keys_path, "w", encoding="utf-8") as f:
        f.write("# 故意留空：模拟第四层全断\n")
    return cfg_path, keys_path


def req(port, method, path, body=None, timeout=300):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    data = json.dumps(body, ensure_ascii=False).encode() if body else None
    c.request(method, path, body=data, headers={"Content-Type": "application/json"})
    r = c.getresponse()
    return r.status, dict(r.getheaders()), r.read().decode("utf-8", "replace")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8401)
    ap.add_argument("--work", default=WORK)
    ap.add_argument("--prompt", default="用一句中文说明你正在哪台机器上跑")
    ap.add_argument("--cloud-model", default="ark/doubao-1-5-lite-32k-250115")
    a = ap.parse_args()

    cfg_path, keys_path = build_isolation(a.port, a.work)
    env = os.environ.copy()
    for k in CLOUD_KEYS:
        env.pop(k, None)
    env["HUBROUTER_CONFIG"] = cfg_path
    env["HUBROUTER_KEYS"] = keys_path

    log_path = os.path.join(a.work, "drill.log")
    log = open(log_path, "wb")
    p = subprocess.Popen([sys.executable, HUB], env=env, stdout=log, stderr=subprocess.STDOUT)
    print("instance pid=%s port=%s cfg=%s" % (p.pid, a.port, cfg_path))
    try:
        for _ in range(60):
            time.sleep(1)
            try:
                st, _, raw = req(a.port, "GET", "/healthz", timeout=3)
                if st == 200:
                    break
            except OSError:
                pass
        else:
            print("FAIL: 实例 60s 内未就绪，看 %s" % log_path)
            return 1

        body = {"model": a.cloud_model,
                "messages": [{"role": "user", "content": a.prompt}],
                "max_tokens": 24, "stream": False}
        t0 = time.time()
        st, hdr, raw = req(a.port, "POST", "/v1/chat/completions", body)
        el = time.time() - t0
        text = ""
        if st == 200:
            j = json.loads(raw)
            if j.get("choices"):
                text = j["choices"][0].get("message", {}).get("content", "")
        chain = hdr.get("x-hub-fallback", "")
        print("status=%s  %.1fs" % (st, el))
        print("x-hub-fallback=%s" % chain)
        print("text=%s" % text[:300].replace("\n", " "))
        if st != 200 or "local" not in chain or not text.strip():
            print("FAIL: 没有落到本机出字")
            return 1
        print("PASS: 云端全断时降级到本机并出字")
        return 0
    finally:
        p.terminate()
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
        log.close()


if __name__ == "__main__":
    sys.exit(main())
