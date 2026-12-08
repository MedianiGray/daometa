#!/usr/bin/env python3
"""infer_server - 本地 GGUF 推理服务（OpenAI 兼容）

用 llama-cpp-python 加载 GGUF，在本机 CPU 上跑；对外暴露 /v1/chat/completions，
格式与 OpenAI 一致，因此 tokenhub 可以直接把它当上游。

默认监听 127.0.0.1:11434（沿用 Ollama 的端口习惯），单模型单实例，请求加锁串行。

用法：
  py -3.12 infer_server.py --model I:\\AI\\models\\qwen2.5-1.5b-instruct-q4_k_m.gguf
"""

from __future__ import annotations

import argparse
import json
import os
import re
import threading
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

# Windows 上 MSVC OpenMP 的等待策略默认是 active：模型跑过一次之后，空闲 worker
# 会在自旋里等下一批活，实测空转烧掉 3~4 个逻辑核（4 核机器直接满载），
# 解码从 13 tok/s 掉到 1.5 tok/s。必须在 import llama_cpp 之前改成 passive，
# 让闲置线程睡下去。装不了/无所谓的环境也安全。
os.environ.setdefault("OMP_WAIT_POLICY", "PASSIVE")

try:
    from llama_cpp import Llama, LlamaRAMCache
except ImportError as exc:  # 没编译好就别猜
    raise SystemExit(f"llama_cpp 未安装：{exc}")

STATE: dict = {"llm": None, "model_path": "", "model_name": "local-gguf", "ctx": 0,
               "cache_mb": 0}
GPU_LOCK = threading.Lock()


def load_model(path: str, ctx: int, threads: int, gpu_layers: int, mlock: bool = False) -> None:
    t0 = time.time()
    # OMP 池大小跟着 --threads 走，免得两套线程数打架（llama.cpp 内部另有 n_threads_batch）
    os.environ.setdefault("OMP_NUM_THREADS", str(threads))
    llm = Llama(
        model_path=path,
        n_ctx=ctx,
        n_threads=threads,
        n_threads_batch=threads,
        n_batch=256,
        n_gpu_layers=gpu_layers,
        verbose=False,
        use_mlock=mlock,
        use_mmap=True,
    )
    STATE["llm"] = llm
    STATE["model_path"] = path
    STATE["model_name"] = os.path.splitext(os.path.basename(path))[0]
    STATE["ctx"] = ctx

    # 前缀缓存：多轮对话每次重发全部历史，前缀 90% 重复。llama-cpp-python 自带的
    # LlamaRAMCache 用 longest_token_prefix 做最长公共前缀复用（不是精确匹配），
    # 命中时直接 load_state 跳过重算 prefill。1.5B/2048ctx 一份 KV 约 57MB，
    # 默认给 192MB 够存三份，可用内存吃紧的机器用 KV_CACHE_MB 调小即可。
    try:
        cache_mb = int(os.environ.get("KV_CACHE_MB", "192"))
    except ValueError:
        cache_mb = 192
    if cache_mb > 0:
        llm.set_cache(LlamaRAMCache(capacity_bytes=cache_mb * 1024 * 1024))
    STATE["cache_mb"] = cache_mb

    print(f"[infer] loaded {path} in {time.time() - t0:.1f}s "
          f"(ctx={ctx}, threads={threads}, gpu_layers={gpu_layers}, "
          f"kv_cache={cache_mb}MB, omp_wait={os.environ.get('OMP_WAIT_POLICY')})", flush=True)


def _normalize_messages(body: dict) -> list[dict]:
    """把入参消息规整成 llama-cpp 能吃、且能跑多轮工具循环的形状。

    关键：assistant 的 tool_calls、tool 消息的 tool_call_id、name 必须原样保留。
    agent 的第二轮请求就是靠这些字段把"我调了哪个函数、拿到了什么"接回去的；
    只留 role/content 会让模型每轮都以为自己还没调过工具，直接死循环。
    """
    msgs = body.get("messages")
    if isinstance(msgs, list) and msgs:
        out = []
        for m in msgs:
            role = m.get("role", "user")
            content = m.get("content", "")
            if isinstance(content, list):  # 多段内容拼成纯文本
                content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
            item = {"role": role, "content": "" if content is None else str(content)}
            if m.get("tool_calls"):
                item["tool_calls"] = m["tool_calls"]
            if m.get("tool_call_id"):
                item["tool_call_id"] = m["tool_call_id"]
            if m.get("name"):
                item["name"] = m["name"]
            out.append(item)
        return out
    prompt = body.get("prompt", "")
    if isinstance(prompt, list):
        prompt = prompt[0] if prompt else ""
    return [{"role": "user", "content": str(prompt)}]


def _count_prompt_tokens(llm, messages: list[dict]) -> int:
    try:
        text = "".join(m["content"] for m in messages)
        return len(llm.tokenize(text.encode("utf-8"), add_bos=True))
    except Exception:
        return 0


# ---------------------------------------------------------------------------
# 工具调用兜底解析
#
# 小模型（1.5B/3B）经常不按 llama.cpp 的期望吐结构化 tool_calls，而是把
# <tool_call>{"name":..,"arguments":..}</tool_call> 当普通文本写进 content，
# 甚至多包一层花括号写成 {{"name":..}}。客户端拿到这种文本没法执行工具。
# 服务层必须把它还原成 OpenAI 的 tool_calls，否则 agent 循环第一步就断。
# ---------------------------------------------------------------------------
TOOL_CALL_RE = re.compile(r"<tool_call>\s*(.*?)\s*</tool_call>", re.S)
FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.M)


def _scan_balanced(s: str, start: int):
    """从 s[start] 的 '{' 起，按括号配平截出一个完整对象；字符串内的括号不计。"""
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(s)):
        ch = s[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return s[start:i + 1]
    return None


def _loads_lenient(s: str):
    """尽量把一个可能被包了花括号/围栏/废话的 JSON 片段解析出来。

    小模型常见两种脏输出：
      {"name": ...}       正常
      {{"name": ...}}     多一个外层 '{'，整体不平衡 —— 简单剥一层会切掉合法的 '}'
    所以按括号配平扫描，从每个 '{' 起试，能配平且能解析的才算。
    """
    s = s.strip()
    if not s:
        return None
    s = FENCE_RE.sub("", s).strip()
    for i, ch in enumerate(s):
        if ch != "{":
            continue
        sub = _scan_balanced(s, i)
        if not sub:
            continue
        try:
            obj = json.loads(sub)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            return obj
    # 最后手段：截取第一个 { 到最后一个 }
    i, j = s.find("{"), s.rfind("}")
    if 0 <= i < j:
        try:
            obj = json.loads(s[i:j + 1])
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
    return None


def _parse_tool_calls_from_text(text: str) -> list[dict]:
    calls = []
    if not text:
        return calls
    for idx, frag in enumerate(TOOL_CALL_RE.findall(text)):
        obj = _loads_lenient(frag)
        if not obj:
            continue
        name = obj.get("name") or obj.get("tool") or obj.get("function")
        if isinstance(name, dict):          # {"function": {"name": ...}}
            name = name.get("name")
        if not name:
            continue
        args = obj.get("arguments", obj.get("parameters", obj.get("args", {})))
        if isinstance(args, str):
            args_str = args
        else:
            args_str = json.dumps(args, ensure_ascii=False)
        calls.append({
            "id": f"call_{int(time.time()*1000)}_{idx}_{uuid.uuid4().hex[:6]}",
            "type": "function",
            "function": {"name": str(name), "arguments": args_str},
        })
    return calls


def _normalize_tool_calls(res: dict) -> dict:
    """把 content 里的 <tool_call> 文本提升为结构化 tool_calls。"""
    try:
        ch = (res.get("choices") or [{}])[0]
    except (IndexError, AttributeError):
        return res
    msg = ch.get("message") or {}
    if msg.get("tool_calls"):
        return res
    text = msg.get("content") or ""
    if "<tool_call>" not in text:
        return res
    calls = _parse_tool_calls_from_text(text)
    if not calls:
        return res
    msg["tool_calls"] = calls
    # 原文保留在 content 里会让客户端重复处理，清空并置 finish_reason
    msg["content"] = ""
    ch["message"] = msg
    ch["finish_reason"] = "tool_calls"
    res["choices"][0] = ch
    return res


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "infer_server/1.0"

    def log_message(self, fmt, *args):
        return

    def _json(self, code: int, obj: dict) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/health", "/healthz"):
            self._json(200, {
                "ok": STATE["llm"] is not None,
                "model": STATE["model_name"],
                "ctx": STATE["ctx"],
                "kv_cache_mb": STATE.get("cache_mb", 0),
            })
            return
        if path in ("/v1/models", "/api/tags"):
            if path == "/api/tags":
                self._json(200, {"models": [{"name": STATE["model_name"], "model": STATE["model_name"]}]})
            else:
                self._json(200, {"object": "list", "data": [{
                    "id": STATE["model_name"], "object": "model", "owned_by": "local"}]})
            return
        self._json(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in ("/v1/chat/completions", "/v1/completions", "/api/chat", "/api/generate"):
            self._json(404, {"error": f"unsupported path {path}"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            self._json(400, {"error": "invalid json body"})
            return

        llm = STATE["llm"]
        if llm is None:
            self._json(503, {"error": "model_not_loaded"})
            return

        messages = _normalize_messages(body)
        max_tokens = int(body.get("max_tokens") or body.get("num_predict") or 512)
        temperature = float(body.get("temperature", 0.7))
        stream = bool(body.get("stream", False))
        oa_path = path

        # 工具定义原样下传。Qwen2.5 系列的 chat template 认 tools，会把它渲染成
        # <tools>...</tools> 段并约束出 JSON 形式的 tool_calls。
        extra: dict = {}
        if body.get("tools"):
            extra["tools"] = body["tools"]
            if body.get("tool_choice") is not None:
                extra["tool_choice"] = body["tool_choice"]

        with GPU_LOCK:  # llama.cpp 实例非线程安全，串行化
            if not stream:
                t0 = time.time()
                try:
                    res = llm.create_chat_completion(
                        messages=messages, max_tokens=max_tokens,
                        temperature=temperature, stream=False, **extra,
                    )
                except Exception as exc:
                    self._json(500, {"error": "inference_failed", "detail": str(exc)})
                    return
                usage = res.get("usage") or {}
                if not usage.get("prompt_tokens"):
                    pt = _count_prompt_tokens(llm, messages)
                    ct = res.get("usage", {}).get("completion_tokens") or 0
                    usage = {"prompt_tokens": pt, "completion_tokens": ct,
                             "total_tokens": pt + ct}
                    res["usage"] = usage
                res["model"] = STATE["model_name"]
                res = _normalize_tool_calls(res)
                res["x_elapsed_ms"] = int((time.time() - t0) * 1000)
                if oa_path in ("/api/chat", "/api/generate"):
                    msg = (res.get("choices") or [{}])[0].get("message") or {}
                    text = msg.get("content") or ""
                    omsg = {"role": "assistant", "content": text}
                    if msg.get("tool_calls"):
                        omsg["tool_calls"] = msg["tool_calls"]
                    self._json(200, {
                        "model": STATE["model_name"],
                        "message": omsg,
                        "response": text,
                        "done": True,
                        "prompt_eval_count": usage.get("prompt_tokens", 0),
                        "eval_count": usage.get("completion_tokens", 0),
                    })
                else:
                    self._json(200, res)
                return

            # 流式
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()

            def emit(payload: dict) -> None:
                data = ("data: " + json.dumps(payload, ensure_ascii=False) + "\n\n").encode("utf-8")
                self.wfile.write(b"%x\r\n" % len(data) + data + b"\r\n")
                self.wfile.flush()

            # 带 tools 的请求走"缓冲流式"：agent 必须拿到完整 tool_calls 才能执行，
            # 逐字流式会把 JSON 切碎，客户端拼不回来。先生成完整结果，再按 SSE 外形吐出。
            if extra.get("tools"):
                t0 = time.time()
                try:
                    res = llm.create_chat_completion(
                        messages=messages, max_tokens=max_tokens,
                        temperature=temperature, stream=False, **extra,
                    )
                except Exception as exc:
                    emit({"error": "inference_failed", "detail": str(exc)})
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                    return
                res = _normalize_tool_calls(res)
                res["model"] = STATE["model_name"]
                ch0 = (res.get("choices") or [{}])[0]
                msg0 = ch0.get("message") or {}
                created = int(time.time())
                cid = "chatcmpl-" + uuid.uuid4().hex[:24]

                def frame(delta: dict, finish=None) -> dict:
                    return {"id": cid, "object": "chat.completion.chunk", "created": created,
                            "model": STATE["model_name"],
                            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}

                emit(frame({"role": "assistant", "content": ""}))
                calls = msg0.get("tool_calls")
                if calls:
                    for i, c in enumerate(calls):
                        emit(frame({"tool_calls": [{"index": i, "id": c["id"],
                                                    "type": "function",
                                                    "function": c["function"]}]}))
                    emit(frame({}, "tool_calls"))
                else:
                    txt = msg0.get("content") or ""
                    if txt:
                        emit(frame({"content": txt}))
                    emit(frame({}, "stop"))
                u = res.get("usage") or {}
                emit({"id": cid, "object": "chat.completion.chunk", "created": created,
                      "model": STATE["model_name"], "choices": [],
                      "usage": {"prompt_tokens": u.get("prompt_tokens", 0),
                                "completion_tokens": u.get("completion_tokens", 0),
                                "total_tokens": u.get("total_tokens", 0)},
                      "x_elapsed_ms": int((time.time() - t0) * 1000)})
                done = b"data: [DONE]\n\n"
                self.wfile.write(b"%x\r\n" % len(done) + done + b"\r\n")
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
                return

            prompt_tokens = _count_prompt_tokens(llm, messages)
            completion_text = ""
            try:
                for chunk in llm.create_chat_completion(
                    messages=messages, max_tokens=max_tokens,
                    temperature=temperature, stream=True, **extra,
                ):
                    chunk["model"] = STATE["model_name"]
                    delta = ((chunk.get("choices") or [{}])[0].get("delta") or {})
                    piece = delta.get("content") or ""
                    if isinstance(piece, str):
                        completion_text += piece
                    # 工具调用的参数也是产出 token，按文本粗略累计，免得用量少算
                    for tc in (delta.get("tool_calls") or []):
                        fn = (tc or {}).get("function") or {}
                        if isinstance(fn.get("arguments"), str):
                            completion_text += fn["arguments"]
                    emit(chunk)
                ct = len(llm.tokenize(completion_text.encode("utf-8"), add_bos=False)) if completion_text else 0
                emit({"model": STATE["model_name"], "choices": [], "usage": {
                    "prompt_tokens": prompt_tokens, "completion_tokens": ct,
                    "total_tokens": prompt_tokens + ct}})
                done = b"data: [DONE]\n\n"
                self.wfile.write(b"%x\r\n" % len(done) + done + b"\r\n")
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
            except BrokenPipeError:
                pass
            except Exception:
                try:
                    emit({"error": traceback.format_exc()[-600:]})
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                except Exception:
                    pass


class SingleInstanceServer(ThreadingHTTPServer):
    """端口被占就直接失败，不跟已有实例抢监听。

    http.server 默认 allow_reuse_address=True，在 Windows 上等于允许后来的进程
    把 11434 抢走：两个实例同时"监听"同一个端口，客户端一会儿连到有模型的、
    一会儿连到正在加载的，表现就是请求半路被 reset（10054）。
    """

    allow_reuse_address = False
    daemon_threads = True


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=r"I:\AI\models\qwen2.5-1.5b-instruct-q4_k_m.gguf")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=11434)
    ap.add_argument("--ctx", type=int, default=2048)
    ap.add_argument("--threads", type=int, default=6)
    ap.add_argument("--gpu-layers", type=int, default=0)
    # 把权重钉在物理内存里，避免被内存清理工具/系统修剪换出到 pagefile
    ap.add_argument("--mlock", action="store_true")
    args = ap.parse_args()

    if not os.path.exists(args.model):
        raise SystemExit(f"模型不存在：{args.model}")

    # 先抢端口再加载模型：端口被占就立刻失败，不必白扛 2GB 权重进内存
    try:
        srv = SingleInstanceServer((args.host, args.port), Handler)
    except OSError as exc:
        raise SystemExit(
            f"端口 {args.host}:{args.port} 已被占用（{exc}）。"
            f"先确认没有别的 infer_server 在跑：Get-CimInstance Win32_Process "
            f"-Filter \"Name like '%python%'\" | ? {{$_.CommandLine -like '*infer_server.py*'}}"
        )
    load_model(args.model, args.ctx, args.threads, args.gpu_layers, args.mlock)
    print(f"[infer] listening http://{args.host}:{args.port}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.shutdown()


if __name__ == "__main__":
    main()
