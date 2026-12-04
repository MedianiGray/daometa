# -*- coding: utf-8 -*-
"""hubrouter 端到端测试：路由 / 记账 / 工具调用 / 降级。"""
import json
import sys
import time
import urllib.request
import urllib.error

BASE = "http://127.0.0.1:8400"


def call(method, path, body=None, headers=None, timeout=180):
    url = BASE + path
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, dict(r.headers), raw, time.time() - t0
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read(), time.time() - t0


def show(tag, st, hd, raw, dt):
    print(f"\n=== {tag} ===")
    print(f"  status={st}  {dt*1000:.0f} ms  fallback={hd.get('x-hub-fallback') or hd.get('X-Hub-Fallback')}")
    txt = raw.decode("utf-8", "replace")
    if "text/event-stream" in (hd.get("Content-Type") or ""):
        lines = [l for l in txt.splitlines() if l.startswith("data:")][:3]
        print("  SSE head:", " | ".join(lines)[:300])
    else:
        try:
            obj = json.loads(txt)
            print("  " + json.dumps(obj, ensure_ascii=False)[:600])
        except json.JSONDecodeError:
            print("  " + txt[:300])


def main():
    ok = 0
    fail = 0

    st, hd, raw, dt = call("GET", "/healthz")
    show("1 healthz", st, hd, raw, dt)
    ok += st == 200

    st, hd, raw, dt = call("GET", "/v1/models")
    show("2 models", st, hd, raw, dt)
    ok += st == 200

    body = {"model": "local/qwen2.5-1.5b-instruct-q4_k_m",
            "messages": [{"role": "user", "content": "用一句话说明什么是内存带宽。"}],
            "max_tokens": 80, "temperature": 0.3}
    st, hd, raw, dt = call("POST", "/v1/chat/completions", body)
    show("3 chat local", st, hd, raw, dt)
    ok += st == 200

    tools = [{
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "查询指定城市的实时天气",
            "parameters": {
                "type": "object",
                "properties": {"city": {"type": "string", "description": "城市名，如 南宁"}},
                "required": ["city"],
            },
        },
    }]
    body = {"model": "local/qwen2.5-1.5b-instruct-q4_k_m",
            "messages": [{"role": "user", "content": "南宁今天天气怎么样？请调用工具查询。"}],
            "tools": tools, "tool_choice": "auto",
            "max_tokens": 200, "temperature": 0.1}
    st, hd, raw, dt = call("POST", "/v1/chat/completions", body)
    show("4 tool_calls", st, hd, raw, dt)
    tool_ok = False
    try:
        obj = json.loads(raw.decode("utf-8"))
        tc = (obj["choices"][0]["message"] or {}).get("tool_calls")
        tool_ok = bool(tc)
        print("  tool_calls present =", tool_ok)
        if tc:
            print("  fn =", tc[0]["function"]["name"], " args =", tc[0]["function"]["arguments"])
    except Exception:
        pass
    ok += st == 200 and tool_ok

    # 第二轮：把工具结果喂回去，看多轮是否闭环
    if tool_ok:
        msgs = [
            {"role": "user", "content": "南宁今天天气怎么样？请调用工具查询。"},
            {"role": "assistant", "content": None, "tool_calls": tc},
            {"role": "tool", "tool_call_id": tc[0].get("id", "call_1"),
             "content": "晴，22 摄氏度，湿度 65%"},
        ]
        body2 = {"model": "local/qwen2.5-1.5b-instruct-q4_k_m",
                 "messages": msgs, "tools": tools,
                 "max_tokens": 120, "temperature": 0.3}
        st, hd, raw, dt = call("POST", "/v1/chat/completions", body2)
        show("5 tool round-trip", st, hd, raw, dt)
        ok += st == 200

    body = {"model": "local/qwen2.5-1.5b-instruct-q4_k_m",
            "messages": [{"role": "user", "content": "数到三"}],
            "max_tokens": 40, "stream": True}
    st, hd, raw, dt = call("POST", "/v1/chat/completions", body)
    show("6 stream", st, hd, raw, dt)
    ok += st == 200

    body = {"model": "ark/doubao-pro", "messages": [{"role": "user", "content": "hi"}],
            "max_tokens": 8}
    st, hd, raw, dt = call("POST", "/v1/chat/completions", body, timeout=40)
    show("7 ark no-key", st, hd, raw, dt)
    ok += st in (401, 403, 200, 502)

    st, hd, raw, dt = call("GET", "/stats")
    show("8 stats", st, hd, raw, dt)
    ok += st == 200

    print(f"\n===== PASS {ok} / 8 =====")
    return 0 if ok >= 6 else 1


if __name__ == "__main__":
    sys.exit(main())
