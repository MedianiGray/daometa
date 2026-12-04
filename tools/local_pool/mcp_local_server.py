#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把本机模型包成一个 MCP server（stdio），任何支持 MCP 的客户端都能直接调用。

这是「改造豆包」最接近正解的一条：MCP 走 stdio，客户端在本机拉起这个进程，
**不需要网络、不需要公网 IP、不需要隧道**。客户端只要在配置里写一行启动命令。

用法（客户端配置里写这段就行）：
    command: python
    args: ["C:\\...\\tools\\local_pool\\mcp_local_server.py", "--base", "http://127.0.0.1:11434", "--model", "local-3b"]

自测（不需要客户端，直接喂 JSON-RPC）：
    python mcp_local_server.py --selftest
"""

import argparse
import json
import sys
import urllib.request

PROTOCOL = "2025-06-18"

TOOLS = [
    {
        "name": "local_generate",
        "description": "用本机离线模型生成文本。适合摘要、改写、打标、初稿、格式转换等不需要联网的活。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "要做的事"},
                "system": {"type": "string", "description": "可选的系统提示"},
                "model": {"type": "string", "description": "可选，覆盖默认档位（需上游已加载该模型名）"},
                "max_tokens": {"type": "integer", "default": 512},
                "temperature": {"type": "number", "default": 0.2},
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "local_status",
        "description": "查询本机算力状态：端点是否可用、加载了哪些模型、默认档位。",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def chat(base, model, messages, max_tokens=512, temperature=0.2, timeout=600):
    payload = {"model": model, "messages": messages, "max_tokens": max_tokens,
               "temperature": temperature, "stream": False}
    req = urllib.request.Request(
        base.rstrip("/") + "/v1/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer local"},
        method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = json.loads(r.read().decode("utf-8"))
    return body["choices"][0]["message"]["content"], body.get("usage") or {}


def probe(base):
    try:
        with urllib.request.urlopen(base.rstrip("/") + "/v1/models", timeout=3) as r:
            j = json.loads(r.read().decode("utf-8"))
        return [m.get("id") for m in j.get("data", [])]
    except Exception:
        return []


def handle(req, cfg):
    """返回 JSON-RPC 响应 dict；通知类请求返回 None。"""
    mid = req.get("id")
    method = req.get("method")
    params = req.get("params") or {}

    def ok(result):
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def err(code, msg):
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": msg}}

    if method == "initialize":
        return ok({
            "protocolVersion": PROTOCOL,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "daometa-local-pool", "version": "1.0.0"},
        })
    if method in ("notifications/initialized", "initialized"):
        return None
    if method == "tools/list":
        return ok({"tools": TOOLS})
    if method == "ping":
        return ok({})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if name == "local_status":
            models = probe(cfg["base"])
            txt = (f"端点 {cfg['base']}：{'可用' if models else '不可用'}\n"
                   f"模型：{', '.join(models) if models else '（无）'}\n"
                   f"默认档位：{cfg['model']}")
            return ok({"content": [{"type": "text", "text": txt}]})
        if name == "local_generate":
            msgs = []
            if args.get("system"):
                msgs.append({"role": "system", "content": args["system"]})
            msgs.append({"role": "user", "content": args.get("prompt", "")})
            try:
                text, usage = chat(cfg["base"], args.get("model") or cfg["model"], msgs,
                                   int(args.get("max_tokens", 512)),
                                   float(args.get("temperature", 0.2)))
                txt = f"{text}\n\n— 本机 {cfg['model']}｜{usage.get('completion_tokens', '?')} tok"
                return ok({"content": [{"type": "text", "text": txt}]})
            except Exception as e:
                return ok({"content": [{"type": "text", "text": f"本机推理失败：{type(e).__name__}: {e}"}],
                           "isError": True})
        return err(-32601, f"未知工具：{name}")

    return err(-32601, f"未知方法：{method}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:11434")
    ap.add_argument("--model", default="local-3b")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    cfg = {"base": a.base, "model": a.model}

    if a.selftest:
        samples = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "local_status", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
             "params": {"name": "local_generate", "arguments": {"prompt": "用一句话说明什么是 MCP"}}},
            {"jsonrpc": "2.0", "id": 9, "method": "no/such"},
        ]
        for s in samples:
            r = handle(s, cfg)
            print(json.dumps({"req": s, "resp": r}, ensure_ascii=False)[:400])
        return 0

    # stdio 主循环：一行一个 JSON-RPC
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception as e:
            print(json.dumps({"jsonrpc": "2.0", "id": None,
                              "error": {"code": -32700, "message": f"parse error: {e}"}}), flush=True)
            continue
        resp = handle(req, cfg)
        if resp is not None:
            print(json.dumps(resp, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
