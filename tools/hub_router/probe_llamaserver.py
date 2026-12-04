# -*- coding: utf-8 -*-
"""llama-server 到货验收：三项接受标准，见 docs/100 第七节。

用法：
    python probe_llamaserver.py                        # 默认 127.0.0.1:11435
    python probe_llamaserver.py --base http://127.0.0.1:11435 --runs 5

三项：
    1 生成速度      不低于 infer_server 的 95%（阈值用 --base-speed 传）
    2 prompt cache  第 2 轮起 prompt 耗时降 >= 50%
    3 工具原生命中  >= 80%（20 次）

退出码：0 全过；1 有不过；2 连不上。
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import urllib.error
import urllib.request


def post(base, path, body, timeout=300):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode("utf-8"),
                                 method="POST", headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8")), time.time() - t0


def get(base, path, timeout=20):
    with urllib.request.urlopen(base + path, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace")


def timings_of(resp):
    t = resp.get("timings") or {}
    return {
        "prompt_n": t.get("prompt_n"),
        "prompt_ms": t.get("prompt_ms"),
        "predicted_n": t.get("predicted_n"),
        "predicted_ms": t.get("predicted_ms"),
        "tps": t.get("predicted_per_second"),
        "pps": t.get("prompt_per_second"),
    }


def measure_speed(base, model, runs):
    body = {"model": model, "max_tokens": 128, "temperature": 0.3,
            "messages": [{"role": "user",
                          "content": "请用大约一百二十个字说明内存带宽与推理速度的关系。"}]}
    vals, prompts = [], []
    for _ in range(runs):
        resp, _ = post(base, "/v1/chat/completions", body)
        tm = timings_of(resp)
        if tm["tps"]:
            vals.append(float(tm["tps"]))
        if tm["pps"]:
            prompts.append(float(tm["pps"]))
    return (statistics.median(vals) if vals else 0.0,
            statistics.median(prompts) if prompts else 0.0)


def measure_cache(base, model):
    """同一长前缀连发两次，比较 prompt 处理量与时延。"""
    filler = ("以下是一段用于占位的历史内容，仅用于制造前缀重复。" * 60)
    prefix = [
        {"role": "system", "content": filler},
        {"role": "user", "content": "记住这段内容，稍后会问你。"},
        {"role": "assistant", "content": "好的，我已经记下了。"},
    ]
    first, _ = post(base, "/v1/chat/completions",
                    {"model": model, "max_tokens": 16, "messages": prefix})
    second, _ = post(base, "/v1/chat/completions",
                     {"model": model, "max_tokens": 16,
                      "messages": prefix + [
                          {"role": "user", "content": "我刚才让你记住什么？用一句话回答。"}]})
    a, b = timings_of(first), timings_of(second)
    return a, b


def measure_tools(base, model, trials):
    tools = [{
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "查询指定城市的实时天气",
            "parameters": {"type": "object",
                           "properties": {"city": {"type": "string", "description": "城市名"}},
                           "required": ["city"]},
        },
    }]
    hit, detail = 0, []
    for i in range(trials):
        body = {"model": model, "max_tokens": 160, "temperature": 0.1,
                "tools": tools, "tool_choice": "auto",
                "messages": [{"role": "user", "content": "南宁今天天气怎么样？请调用工具查询。"}]}
        try:
            resp, _ = post(base, "/v1/chat/completions", body)
        except Exception as exc:
            detail.append(f"#{i} ERR {exc}")
            continue
        msg = ((resp.get("choices") or [{}])[0].get("message") or {})
        ok = bool(msg.get("tool_calls"))
        hit += 1 if ok else 0
        if not ok:
            detail.append(f"#{i} NO_CALL content={str(msg.get('content'))[:60]!r}")
    return hit, trials, detail


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:11435")
    ap.add_argument("--model", default="local")
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--trials", type=int, default=20)
    ap.add_argument("--base-speed", type=float, default=0.0,
                    help="infer_server 实测 tok/s，用于第 1 项 95% 门槛")
    args = ap.parse_args()

    try:
        st, _ = get(args.base, "/health")
        print(f"[1/4] health HTTP {st}")
    except Exception as exc:
        print(f"连不上 {args.base}: {exc}")
        return 2

    print("[2/4] 生成速度 ...")
    tps, pps = measure_speed(args.base, args.model, args.runs)
    print(f"      decode {tps:.2f} tok/s   prefill {pps:.2f} tok/s")
    speed_ok = True
    if args.base_speed > 0:
        ratio = tps / args.base_speed
        speed_ok = ratio >= 0.95
        print(f"      对照 infer_server {args.base_speed:.2f} -> {ratio*100:.1f}%  "
              f"{'PASS' if speed_ok else 'FAIL'}")

    print("[3/4] prompt cache ...")
    a, b = measure_cache(args.base, args.model)
    print(f"      首轮 prompt_n={a['prompt_n']} prompt_ms={a['prompt_ms']}")
    print(f"      次轮 prompt_n={b['prompt_n']} prompt_ms={b['prompt_ms']}")
    cache_ok = False
    if a["prompt_ms"] and b["prompt_ms"]:
        drop = 1 - float(b["prompt_ms"]) / float(a["prompt_ms"])
        cache_ok = drop >= 0.5
        print(f"      时延下降 {drop*100:.1f}%  {'PASS' if cache_ok else 'FAIL'}（门槛 50%）")
    elif a["prompt_n"] and b["prompt_n"]:
        cache_ok = b["prompt_n"] < a["prompt_n"] * 0.6
        print(f"      次轮 prompt_n 降到 {b['prompt_n']}/{a['prompt_n']}  "
              f"{'PASS' if cache_ok else 'FAIL'}")

    print("[4/4] 工具原生命中 ...")
    hit, total, detail = measure_tools(args.base, args.model, args.trials)
    rate = hit / total * 100 if total else 0
    tools_ok = rate >= 80
    print(f"      {hit}/{total} = {rate:.1f}%  {'PASS' if tools_ok else 'FAIL'}（门槛 80%）")
    for d in detail[:5]:
        print("      " + d)

    print()
    print("=" * 46)
    print(f"速度 {'PASS' if speed_ok else 'FAIL'} | 缓存 {'PASS' if cache_ok else 'FAIL'} | "
          f"工具 {'PASS' if tools_ok else 'FAIL'}")
    verdict = "三项可换" if (speed_ok and cache_ok and tools_ok) else "不达标准，别换"
    print(verdict)
    return 0 if (speed_ok and cache_ok and tools_ok) else 1


if __name__ == "__main__":
    sys.exit(main())
