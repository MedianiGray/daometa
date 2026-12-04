#!/usr/bin/env python3
"""hubrouter - 本地多上游模型路由网关（OpenAI 兼容）

一个入口，按 model 名前缀把请求分给不同后端：

    local/* 或裸模型名   -> 本机 infer_server  http://127.0.0.1:11434
    ark/*   或 doubao/*  -> 火山引擎方舟       https://ark.cn-beijing.volces.com/api/v3
    ds/*    或 deepseek/*-> DeepSeek 官方      https://api.deepseek.com

存在的理由：
  harness（dsh / aider / 任何 OpenAI 客户端）只需要配一个 base_url，
  后端换源、降级、分级全在这里做，调用方无感。每次调用记账，本地与云端同账本。

设计要点：
  1. 完全兼容 tokenhub 的接口面（/healthz /stats /v1/models /v1/chat/... /api/chat），
     可无缝替换同端口的 tokenhub，账本格式一致。
  2. 前缀只决定"去哪"，转发时剥掉，上游看到的是干净的模型名。
  3. 云端失败（连不上 / 5xx / 401）且请求还没开始写响应时，按配置降级到本地，
     并在响应头打 x-hub-fallback，调用方可以据此判断这次是不是被降级了。
  4. 强制指定路由：请求头 X-Hub-Route: local|ark|ds 优先级最高。

零第三方依赖，只用标准库。默认监听 127.0.0.1:8420。
"""

from __future__ import annotations

import http.client
import json
import os
import socket
import sys
import threading
import time
import traceback
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIG = os.path.join(HERE, "..", "config", "hub.json")

_lock = threading.Lock()
_today_cache = {"day": None, "tokens": 0}

DEFAULT_ROUTES = [
    {"name": "local", "prefix": ["local/"], "base": "http://127.0.0.1:11434",
     "key_env": None, "timeout": 900, "kind": "local"},
    {"name": "ark", "prefix": ["ark/", "doubao/"],
     "base": "https://ark.cn-beijing.volces.com/api/v3",
     "key_env": "ARK_API_KEY", "timeout": 180, "kind": "cloud"},
    {"name": "ds", "prefix": ["ds/", "deepseek/"],
     "base": "https://api.deepseek.com",
     "key_env": "DEEPSEEK_API_KEY", "timeout": 240, "kind": "cloud"},
]


# ----------------------------------------------------------------------------
# 配置
# ----------------------------------------------------------------------------
def load_config(path: str | None = None) -> dict:
    p = path or os.environ.get("HUBROUTER_CONFIG") or DEFAULT_CONFIG
    cfg = {
        "listen_host": "127.0.0.1",
        "listen_port": 8420,
        "ledger": r"I:\AI\logs\usage.jsonl",
        "daily_quota": 0,
        "routes": DEFAULT_ROUTES,
        "fallback": {"ark": "local", "ds": "local"},
        "default_route": "local",
    }
    if os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as fh:
                user = json.load(fh)
            for k, v in user.items():
                if k == "routes" and isinstance(v, list) and v:
                    cfg["routes"] = v
                elif k in cfg:
                    cfg[k] = v
            cfg["_config_path"] = p
        except (OSError, json.JSONDecodeError) as exc:
            print(f"[hub] config load failed ({p}): {exc}", flush=True)
    else:
        print(f"[hub] config not found, using defaults ({p})", flush=True)
    return cfg


CFG = load_config()
LEDGER = CFG["ledger"]
DAILY_QUOTA = int(CFG.get("daily_quota") or 0)


# ----------------------------------------------------------------------------
# 记账（与 tokenhub 同格式，多一个 route 字段）
# ----------------------------------------------------------------------------
def _today() -> str:
    return date.today().isoformat()


def _ensure_dir() -> None:
    d = os.path.dirname(LEDGER)
    if d:
        os.makedirs(d, exist_ok=True)


def _load_today() -> int:
    if _today_cache["day"] == _today():
        return _today_cache["tokens"]
    total = 0
    if os.path.exists(LEDGER):
        try:
            with open(LEDGER, "r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if rec.get("day") == _today():
                        total += int(rec.get("total_tokens", 0))
        except OSError:
            total = 0
    _today_cache["day"] = _today()
    _today_cache["tokens"] = total
    return total


def usage_today() -> int:
    with _lock:
        return _load_today()


def record(model: str, pt: int, ct: int, latency_ms: int,
           stream: bool, client: str, route: str, status: int) -> None:
    rec = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "day": _today(),
        "model": model,
        "prompt_tokens": int(pt or 0),
        "completion_tokens": int(ct or 0),
        "total_tokens": int((pt or 0) + (ct or 0)),
        "latency_ms": int(latency_ms),
        "tps": round(ct / (latency_ms / 1000.0), 2) if latency_ms > 0 and ct else 0,
        "stream": bool(stream),
        "client": client,
        "route": route,
        "status": status,
    }
    with _lock:
        try:
            _ensure_dir()
            with open(LEDGER, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError:
            pass
        if _today_cache["day"] != _today():
            _today_cache["day"] = _today()
            _today_cache["tokens"] = 0
        _today_cache["tokens"] += rec["total_tokens"]


def _extract_usage(payload: dict) -> tuple[int, int]:
    usage = payload.get("usage") or {}
    pt = usage.get("prompt_tokens")
    ct = usage.get("completion_tokens")
    if pt is None:
        pt = payload.get("prompt_eval_count", 0)
    if ct is None:
        ct = payload.get("eval_count", 0)
    return int(pt or 0), int(ct or 0)


# ----------------------------------------------------------------------------
# 路由
# ----------------------------------------------------------------------------
def route_by_name(name: str) -> dict | None:
    for r in CFG["routes"]:
        if r["name"] == name:
            return r
    return None


def match_route(model: str, forced: str | None = None) -> tuple[dict, str]:
    """返回 (路由配置, 剥离前缀后的上游模型名)。"""
    if forced:
        r = route_by_name(forced)
        if r:
            for p in r.get("prefix") or []:
                if model.startswith(p):
                    return r, model[len(p):]
            return r, model

    best, best_len, best_prefix = None, -1, ""
    for r in CFG["routes"]:
        for p in (r.get("prefix") or []):
            if p and model.startswith(p) and len(p) > best_len:
                best, best_len, best_prefix = r, len(p), p
    if best is not None:
        return best, model[len(best_prefix):]

    # 无前缀：按默认路由，模型名原样传
    d = route_by_name(CFG.get("default_route", "local")) or CFG["routes"][0]
    return d, model


def split_base(base: str) -> tuple[str, str, int, bool]:
    """把 base url 拆成 (scheme, host, port, is_https)。"""
    u = urlparse(base)
    https = (u.scheme or "http").lower() == "https"
    host = u.hostname or "127.0.0.1"
    port = u.port or (443 if https else 80)
    return u.scheme or "http", host, port, https


def build_target(base: str, path: str) -> tuple[str, str, int, bool, str]:
    """返回 (scheme, host, port, is_https, 完整 path)。

    兼容两种客户端写法：`/v1/chat/completions` 与 `/chat/completions`。
    base 已带 /v1 且 path 也以 /v1 开头时只保留一份，避免 /v1/v1 拼出 404。
    """
    u = urlparse(base)
    scheme, host, port, https = split_base(base)
    prefix = u.path.rstrip("/")
    if prefix and (path == prefix or path.startswith(prefix + "/")):
        full = path
    else:
        full = prefix + path
    return scheme, host, port, https, full


# ----------------------------------------------------------------------------
# HTTP 处理
# ----------------------------------------------------------------------------
def _need_fallback(status: int) -> bool:
    """需要降级的响应码。

    401/402/403/429 = 鉴权失效、欠费、额度耗尽、限流。这几种在"换一家云接着干活"
    的场景里与 5xx 等价，必须触发 fallback，否则额度一没整条链路就卡死。
    404 也纳入：模型名在某家云不存在、或该家网关对无 key 直接回 404，
    同样属于"这家用不了，换下一家"。
    """
    return status in (401, 402, 403, 404, 429) or status >= 500


def _pick_fallback(name: str, tried: list):
    """按 fallback 链挑下一个未尝试的路由。配置支持字符串或列表。

    列表即"多级降级"：ark → ds → kimi → glm → local，哪家还有额度就用哪家。
    """
    fb = (CFG.get("fallback") or {}).get(name)
    if not fb:
        return None
    cands = fb if isinstance(fb, list) else [fb]
    for c in cands:
        if c not in tried:
            return c
    return None


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "hubrouter/1.0"

    def log_message(self, fmt, *args):
        return

    def end_headers(self):
        """统一注入 CORS 头：让 file:// 打开的页面和别的客户端也能直连本网关。

        放在 end_headers 里一处即可覆盖 JSON、SSE、错误三条出口，
        不必在每个 send_header 处重复。CORS 只影响浏览器同源策略，
        不改变任何鉴权行为——本网关本来就没有鉴权，靠监听回环地址防护。
        """
        if not getattr(self, "_cors_done", False):
            self._cors_done = True
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header(
                "Access-Control-Allow-Headers",
                "Content-Type, Authorization, X-Priority, X-Hub-Route, X-Tokenhub-Client",
            )
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Max-Age", "86400")
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ---- 小工具 ----
    def _json(self, code: int, obj: dict) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self) -> bytes:
        try:
            n = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            n = 0
        return self.rfile.read(n) if n else b""

    # ---- GET ----
    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/healthz", "/health"):
            self._json(200, {
                "ok": True,
                "routes": [{"name": r["name"], "base": r["base"], "kind": r.get("kind")} for r in CFG["routes"]],
                "config": CFG.get("_config_path", "(defaults)"),
            })
            return
        if path == "/stats":
            self._json(200, self._stats())
            return
        if path in ("/v1/models", "/models"):
            self._json(200, self._models())
            return
        self._json(404, {"error": "not found"})

    def _stats(self) -> dict:
        today = _today()
        agg = {"day": today, "requests": 0, "prompt_tokens": 0, "completion_tokens": 0,
               "total_tokens": 0, "avg_tps": 0.0, "by_model": {}, "by_route": {}}
        tps_sum, tps_n = 0.0, 0
        if os.path.exists(LEDGER):
            try:
                with open(LEDGER, "r", encoding="utf-8") as fh:
                    for line in fh:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            rec = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if rec.get("day") != today:
                            continue
                        agg["requests"] += 1
                        agg["prompt_tokens"] += int(rec.get("prompt_tokens", 0))
                        agg["completion_tokens"] += int(rec.get("completion_tokens", 0))
                        agg["total_tokens"] += int(rec.get("total_tokens", 0))
                        if rec.get("tps"):
                            tps_sum += float(rec["tps"])
                            tps_n += 1
                        m = rec.get("model", "unknown")
                        s = agg["by_model"].setdefault(m, {"requests": 0, "total_tokens": 0})
                        s["requests"] += 1
                        s["total_tokens"] += int(rec.get("total_tokens", 0))
                        rt = rec.get("route", "local")
                        s2 = agg["by_route"].setdefault(rt, {"requests": 0, "total_tokens": 0})
                        s2["requests"] += 1
                        s2["total_tokens"] += int(rec.get("total_tokens", 0))
            except OSError:
                pass
        agg["avg_tps"] = round(tps_sum / tps_n, 2) if tps_n else 0.0
        agg["quota"] = DAILY_QUOTA
        agg["remaining"] = (DAILY_QUOTA - agg["total_tokens"]) if DAILY_QUOTA > 0 else "unlimited"
        return agg

    def _models(self) -> dict:
        out = []
        seen = set()
        for r in CFG["routes"]:
            base = r["base"]
            try:
                scheme, host, port, https, full = build_target(base, "/v1/models")
                conn = (http.client.HTTPSConnection if https else http.client.HTTPConnection)(host, port, timeout=8)
                headers = {}
                key = os.environ.get(r.get("key_env") or "", "") if r.get("key_env") else ""
                if key:
                    headers["Authorization"] = "Bearer " + key
                conn.request("GET", full, headers=headers)
                resp = conn.getresponse()
                payload = resp.read()
                if resp.status < 400:
                    data = json.loads(payload.decode("utf-8"))
                    for m in (data.get("data") or data.get("models") or []):
                        mid = m.get("id") or m.get("name")
                        if not mid or mid in seen:
                            continue
                        seen.add(mid)
                        out.append({"id": mid, "object": "model", "owned_by": r["name"]})
                conn.close()
            except Exception:
                continue
        if not out:
            out = [{"id": "local/qwen", "object": "model", "owned_by": "local"}]
        return {"object": "list", "data": out}

    # ---- POST ----
    def do_POST(self):
        path = urlparse(self.path).path
        raw = self._read_body()

        quota = DAILY_QUOTA
        if quota > 0 and usage_today() >= quota:
            self._json(429, {"error": "daily_token_quota_exceeded",
                             "quota": quota, "used": usage_today()})
            return

        allowed = ("/v1/chat/completions", "/v1/completions", "/v1/embeddings",
                   "/api/chat", "/api/generate")
        if path not in allowed:
            self._json(404, {"error": f"unsupported path {path}"})
            return

        try:
            body = json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._json(400, {"error": "invalid json body"})
            return

        model = str(body.get("model", "local/qwen"))
        stream = bool(body.get("stream", False))
        client = self.headers.get("X-Tokenhub-Client") or self.headers.get("User-Agent", "local")
        forced = self.headers.get("X-Hub-Route")

        route, upstream_model = match_route(model, forced)
        body["model"] = upstream_model
        out = json.dumps(body, ensure_ascii=False).encode("utf-8")

        self._forward(route, path, out, model, stream, client)

    # ---- 转发 ----
    def _forward(self, route: dict, path: str, body: bytes, model: str,
                 stream: bool, client: str, tried_in: list | None = None) -> None:
        tried = list(tried_in) if tried_in else [route["name"]]
        resp = None
        conn = None
        started = time.time()

        while True:
            try:
                scheme, host, port, https, full = build_target(route["base"], path)
                conn = (http.client.HTTPSConnection if https else http.client.HTTPConnection)(
                    host, port, timeout=float(route.get("timeout", 600)))
                headers = {"Content-Type": "application/json"}
                for h in ("X-Priority", "X-Tokenhub-Client"):
                    hv = self.headers.get(h)
                    if hv:
                        headers[h] = hv
                key_env = route.get("key_env")
                if key_env:
                    key = os.environ.get(key_env, "")
                    if key:
                        headers["Authorization"] = "Bearer " + key
                conn.request("POST", full, body=body, headers=headers)
                resp = conn.getresponse()
            except Exception as exc:
                # 连不上：还没写响应，可以降级重试
                fb = (CFG.get("fallback") or {}).get(route["name"])
                if fb and fb not in tried:
                    fr = route_by_name(fb)
                    if fr:
                        tried.append(fb)
                        route = fr
                        if conn:
                            try:
                                conn.close()
                            except Exception:
                                pass
                        continue
                self._json(502, {
                    "error": "upstream_unreachable",
                    "route": route["name"],
                    "detail": str(exc),
                    "tried": tried,
                    "hint": f"确认 {route['name']} 后端可达；本地需先启动 infer_server",
                })
                return
            break

        status = resp.status

        # 非流式
        if not stream:
            # 额度耗尽 / 欠费 / 鉴权失效与 5xx 同等对待：换一家云接着干，别卡死在这里
            if _need_fallback(status):
                fb = _pick_fallback(route["name"], tried)
                if fb:
                    fr = route_by_name(fb)
                    if fr:
                        tried.append(fb)
                        try:
                            conn.close()
                        except Exception:
                            pass
                        record(model, 0, 0, int((time.time() - started) * 1000),
                               True, client, route["name"], status)
                        self._forward(fr, path, body, model, stream, client, tried_in=tried)
                        return
            payload = resp.read()
            latency = int((time.time() - started) * 1000)
            pt = ct = 0
            use_model = model
            try:
                data = json.loads(payload.decode("utf-8"))
                pt, ct = _extract_usage(data)
                use_model = data.get("model", model)
            except (UnicodeDecodeError, json.JSONDecodeError):
                pass
            record(use_model, pt, ct, latency, False, client, route["name"], status)

            self.send_response(status)
            self.send_header("Content-Type", resp.getheader("Content-Type", "application/json; charset=utf-8"))
            self.send_header("Content-Length", str(len(payload)))
            if len(tried) > 1:
                self.send_header("x-hub-fallback", "->".join(tried))
            self.end_headers()
            self.wfile.write(payload)
            try:
                conn.close()
            except Exception:
                pass
            return

        # 流式：先判状态，额度耗尽与 5xx 都不进入 SSE 透传，改走降级
        if _need_fallback(status):
            payload = resp.read()
            fb = _pick_fallback(route["name"], tried)
            if fb:
                fr = route_by_name(fb)
                if fr:
                    tried.append(fb)
                    try:
                        conn.close()
                    except Exception:
                        pass
                    self._forward_retry(fr, path, body, model, client, tried, started)
                    return
            record(model, 0, 0, int((time.time() - started) * 1000), True, client, route["name"], status)
            self.send_response(status)
            self.send_header("Content-Type", resp.getheader("Content-Type", "application/json"))
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        self.send_response(status)
        self.send_header("Content-Type", resp.getheader("Content-Type", "text/event-stream; charset=utf-8"))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Transfer-Encoding", "chunked")
        if len(tried) > 1:
            self.send_header("x-hub-fallback", "->".join(tried))
        self.end_headers()

        pt = ct = 0
        tail = b""
        try:
            while True:
                chunk = resp.read(4096)
                if not chunk:
                    break
                tail = (tail + chunk)[-8192:]
                self.wfile.write(b"%x\r\n" % len(chunk) + chunk + b"\r\n")
                self.wfile.flush()
        except Exception:
            pass
        finally:
            try:
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
            except Exception:
                pass

        for line in reversed(tail.split(b"\n")):
            line = line.strip()
            if not line or not line.startswith(b"data:"):
                continue
            frag = line[5:].strip()
            if frag in (b"[DONE]", b""):
                continue
            try:
                obj = json.loads(frag.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            p, c = _extract_usage(obj)
            if c or p:
                pt, ct = p, c
                break

        record(model, pt, ct, int((time.time() - started) * 1000), True, client, route["name"], status)
        try:
            conn.close()
        except Exception:
            pass

    def _forward_retry(self, route, path, body, model, client, tried, started):
        """降级后的流式重发（响应头还没写，安全）。"""
        try:
            scheme, host, port, https, full = build_target(route["base"], path)
            conn = (http.client.HTTPSConnection if https else http.client.HTTPConnection)(
                host, port, timeout=float(route.get("timeout", 600)))
            headers = {"Content-Type": "application/json"}
            for h in ("X-Priority", "X-Tokenhub-Client"):
                hv = self.headers.get(h)
                if hv:
                    headers[h] = hv
            key_env = route.get("key_env")
            if key_env:
                key = os.environ.get(key_env, "")
                if key:
                    headers["Authorization"] = "Bearer " + key
            conn.request("POST", full, body=body, headers=headers)
            resp = conn.getresponse()
        except Exception as exc:
            self._json(502, {"error": "fallback_unreachable", "route": route["name"],
                             "detail": str(exc), "tried": tried})
            return

        status = resp.status
        self.send_response(status)
        self.send_header("Content-Type", resp.getheader("Content-Type", "text/event-stream; charset=utf-8"))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("x-hub-fallback", "->".join(tried))
        self.end_headers()

        pt = ct = 0
        tail = b""
        try:
            while True:
                chunk = resp.read(4096)
                if not chunk:
                    break
                tail = (tail + chunk)[-8192:]
                self.wfile.write(b"%x\r\n" % len(chunk) + chunk + b"\r\n")
                self.wfile.flush()
        except Exception:
            pass
        finally:
            try:
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
            except Exception:
                pass

        for line in reversed(tail.split(b"\n")):
            line = line.strip()
            if not line or not line.startswith(b"data:"):
                continue
            frag = line[5:].strip()
            if frag in (b"[DONE]", b""):
                continue
            try:
                obj = json.loads(frag.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            p, c = _extract_usage(obj)
            if c or p:
                pt, ct = p, c
                break

        record(model, pt, ct, int((time.time() - started) * 1000), True, client, route["name"], status)
        try:
            conn.close()
        except Exception:
            pass


def port_taken(host: str, port: int) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.6)
    try:
        return s.connect_ex((host, port)) == 0
    finally:
        s.close()


def main() -> None:
    host = CFG["listen_host"]
    port = int(CFG["listen_port"])

    if port_taken(host, port):
        print(f"[hub] port {port} already in use -- stop tokenhub first", flush=True)
        raise SystemExit(2)

    _ensure_dir()
    _load_today()

    print(f"[hub] listening http://{host}:{port}", flush=True)
    print(f"[hub] ledger    {LEDGER}", flush=True)
    for r in CFG["routes"]:
        key = os.environ.get(r.get("key_env") or "", "") if r.get("key_env") else ""
        state = "key-ok" if key else ("no-key" if r.get("key_env") else "no-auth")
        print(f"[hub] route {r['name']:<6} {r['base']:<46} {state}", flush=True)

    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.shutdown()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print(traceback.format_exc()[-1200:], flush=True)
        raise SystemExit(1)
