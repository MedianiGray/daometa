#!/usr/bin/env python3
"""hubrouter - 本地多上游模型路由网关（OpenAI 兼容）

一个入口，按 model 名前缀把请求分给不同后端：

    local/* 或裸模型名   -> 本机 infer_server  http://127.0.0.1:11434
    gpu/*   或 amd/*     -> 本机 llama-server   http://127.0.0.1:8430（AMD OpenCL）
    both/*  或 pool/*    -> 通道池：CPU 优先、GPU 溢出（见 resolve_pool）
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
import subprocess
import sys
import threading
import time
import traceback
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIG = os.path.join(HERE, "..", "config", "hub.json")
DEFAULT_KEYS = os.environ.get("HUBROUTER_KEYS") or r"I:\AI\config\keys.env"

# 运行时状态：当前选中的路由与自动模式开关（供 /console 与 /api/* 使用）
CURRENT_ROUTE = None
AUTO_MODE = False

_lock = threading.Lock()
_today_cache = {"day": None, "tokens": 0}
_last_probe = {}


def load_keys_env(path: str | None = None, override: bool = False) -> int:
    """把 keys.env 里的 KEY=VALUE 灌进 os.environ。

    网关原先只读环境变量，导致"往 keys.env 填了 key 却不生效"。
    这里在模块加载期调用一次，保存 key 时再单条写入并立即更新 os.environ，
    两边都不需要重启进程。
    """
    p = path or DEFAULT_KEYS
    if not os.path.exists(p):
        return 0
    n = 0
    try:
        with open(p, "r", encoding="utf-8") as fh:
            for line in fh:
                s = line.strip()
                if not s or s.startswith("#"):
                    continue
                if s.startswith("export "):
                    s = s[7:]
                if "=" not in s:
                    continue
                k, v = s.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if not k:
                    continue
                if override or not os.environ.get(k):
                    os.environ[k] = v
                n += 1
    except OSError as exc:
        print(f"[hub] keys.env load failed ({p}): {exc}", flush=True)
    return n


def write_key(key_env: str, value: str, path: str | None = None) -> bool:
    """把单条 key 写回 keys.env：有同名行就替换，没有就追加。"""
    if not key_env:
        return False
    p = path or DEFAULT_KEYS
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        lines = []
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8") as fh:
                lines = fh.read().splitlines()
        hit = False
        for i, line in enumerate(lines):
            s = line.strip()
            if s.startswith("#") or "=" not in s:
                continue
            if s.split("=", 1)[0].strip() == key_env:
                lines[i] = f"{key_env}={value}"
                hit = True
                break
        if not hit:
            lines.append(f"{key_env}={value}")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        os.environ[key_env] = value
        return True
    except OSError as exc:
        print(f"[hub] write key failed: {exc}", flush=True)
        return False


def save_config(cfg: dict, path: str | None = None) -> str:
    p = path or cfg.get("_config_path") or DEFAULT_CONFIG
    out = {k: v for k, v in cfg.items() if not k.startswith("_")}
    d = os.path.dirname(p)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, p)
    return p


def reload_cfg() -> dict:
    global CFG, LEDGER, DAILY_QUOTA
    CFG = load_config(CFG.get("_config_path"))
    LEDGER = CFG["ledger"]

# ---- 异步任务总线（1.66.0）TASK_BUS_MARK -----------------------------------
# 为什么要它：/v1/chat/completions 是同步的，一次长活会把调用方一直挂住。
# 客服端（豆包里的技能、壳内页面）真正需要的是"投进去、稍后来取"。
# 只新增端点，不碰既有转发路径：worker 通过回环再打一次本进程，
# 因此路由、降级、记账、通道池全部沿用原逻辑，没有第二套实现。
TASKS = {}
TASK_LOCK = threading.Lock()
TASK_KEEP = 200


def _task_dir() -> str:
    """任务结果落盘目录：跟账本同级（LEDGER 在模块后段才赋值，故延迟求值）。"""
    ledger = globals().get("LEDGER") or ""
    return os.path.join(os.path.dirname(ledger) or ".", "tasks")


def _task_save(t: dict) -> None:
    try:
        d = _task_dir()
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, t["id"] + ".json"), "w", encoding="utf-8") as fh:
            json.dump(t, fh, ensure_ascii=False)
    except OSError:
        pass


def _task_view(t: dict) -> dict:
    return {k: t.get(k) for k in ("id", "status", "model", "label", "created", "started",
                                  "finished", "elapsed_s", "chars", "route", "error")} | {"text": t.get("text")}


def _task_worker(tid: str) -> None:
    with TASK_LOCK:
        t = TASKS.get(tid) or {}
        t["status"] = "running"
        t["started"] = time.time()
        TASKS[tid] = t
        prompt, model, system = t.get("prompt", ""), t.get("model") or "local/qwen", t.get("system")
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    payload = json.dumps({"model": model, "messages": msgs, "stream": False}, ensure_ascii=False).encode("utf-8")
    err, text, route = None, "", ""
    try:
        port = int(CFG["listen_port"])
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1800)
        conn.request("POST", "/v1/chat/completions", body=payload,
                     headers={"Content-Type": "application/json", "X-Tokenhub-Client": "hub-task"})
        resp = conn.getresponse()
        raw = resp.read()
        if resp.status != 200:
            err = "http %d: %s" % (resp.status, raw[:300].decode("utf-8", "replace"))
        else:
            j = json.loads(raw.decode("utf-8"))
            text = j["choices"][0]["message"]["content"]
            route = j.get("route") or j.get("_route") or ""
    except Exception as exc:  # noqa: BLE001 - 任务失败要落盘，不吞
        err = "%s: %s" % (type(exc).__name__, exc)
    with TASK_LOCK:
        t = TASKS.get(tid) or {}
        t.update({"status": "error" if err else "done", "text": text, "error": err,
                  "route": route, "finished": time.time()})
        if t.get("started"):
            t["elapsed_s"] = round(t["finished"] - t["started"], 2)
        t["chars"] = len(text or "")
        TASKS[tid] = t
        if len(TASKS) > TASK_KEEP:
            for old in sorted(TASKS, key=lambda k: TASKS[k].get("created", 0))[:len(TASKS) - TASK_KEEP]:
                TASKS.pop(old, None)
    _task_save(t)
    print("[task] %s %s %ss %d chars %s" % (tid, "done" if not err else "error",
                                            t.get("elapsed_s"), t.get("chars", 0), err or ""), flush=True)


def task_new(prompt: str, model: str = "", system: str = "", label: str = "") -> dict:
    tid = datetime.now().strftime("%H%M%S") + "-" + str(int(time.time() * 1000) % 1000).zfill(3)
    t = {"id": tid, "status": "queued", "prompt": prompt, "model": model or "local/qwen",
         "system": system, "label": label, "created": time.time(), "text": ""}
    with TASK_LOCK:
        TASKS[tid] = t
    threading.Thread(target=_task_worker, args=(tid,), daemon=True).start()
    return t


def task_get(tid: str):
    with TASK_LOCK:
        return TASKS.get(tid)


def task_list(limit: int = 20) -> list:
    with TASK_LOCK:
        items = sorted(TASKS.values(), key=lambda t: t.get("created", 0), reverse=True)[:limit]
        return [_task_view(t) for t in items]


# ----------------------------------------------------------------------------
# 上下文与文件面（L3）
# 额度断了以后，壳内页面光"能出字"不够：新窗口什么都不知道，也不能读写文件。
# 这里补两样：一个上下文端点（投递时自动带 system），一组受限文件端点（只在自己的根里走）。
# 文件端点不是通用文件管理器，白名单之外一律拒绝，且只认文本扩展名。
# ----------------------------------------------------------------------------
CONTEXT_MAX = 1800   # 本机 1.5B ctx 只有 2048，上下文卡在 1800 字以内，别把窗口挤没了
FS_READ_MAX = 400 * 1024
FS_WRITE_MAX = 1024 * 1024
FS_TEXT_EXT = {".md", ".txt", ".json", ".py", ".ps1", ".html", ".css", ".js", ".cjs",
               ".yaml", ".yml", ".toml", ".ini", ".cfg", ".csv", ".log", ".gitignore", ".bat", ".cmd"}


def _fs_roots() -> list:
    raw = os.environ.get("HUB_FS_ROOTS") or ""
    roots = [x.strip() for x in raw.split(os.pathsep) if x.strip()]
    if not roots:
        roots = [r"I:\AI"]
        up2 = os.path.dirname(os.path.dirname(HERE))
        # 只有上两级仍带目录名时才收进来；否则会退化成盘符根（如 I:\），等于开放整盘
        if os.path.dirname(up2) != up2:
            roots.append(up2)
    return [os.path.realpath(r) for r in roots]


def _fs_guard(path: str) -> tuple[str, str]:
    """规范化后必须落在白名单根里。返回 (realpath, 错误)；错误为空表示通过。"""
    if not path:
        return "", "path required"
    p = os.path.realpath(os.path.expanduser(path))
    low = os.path.normcase(p)
    for root in _fs_roots():
        r = os.path.normcase(root)
        if low == r or low.startswith(r + os.sep):
            return p, ""
    return p, "path outside allowed roots"


def _context_path() -> str:
    cand = [os.environ.get("HUB_CONTEXT_FILE") or "",
            r"I:\AI\config\PROJECT_CONTEXT.md",
            os.path.join(HERE, "PROJECT_CONTEXT.md")]
    for c in cand:
        if c and os.path.isfile(c):
            return c
    return ""


def context_view() -> dict:
    p = _context_path()
    if not p:
        return {"ok": False, "error": "PROJECT_CONTEXT.md 不存在",
                "hint": "放到 I:\\AI\\config\\PROJECT_CONTEXT.md，或用 HUB_CONTEXT_FILE 指定"}
    try:
        with open(p, encoding="utf-8", errors="replace") as fh:
            txt = fh.read(CONTEXT_MAX + 1)
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "path": p, "chars": len(txt),
            "truncated": len(txt) > CONTEXT_MAX, "text": txt[:CONTEXT_MAX]}


def fs_list(path: str) -> dict:
    p, err = _fs_guard(path)
    if err:
        # 空路径最常见：把白名单根一并回给页面，前端据此自动落到第一个根
        return {"ok": False, "error": err, "roots": _fs_roots()}
    if not os.path.isdir(p):
        return {"ok": False, "error": "not a directory", "roots": _fs_roots()}
    items = []
    try:
        with os.scandir(p) as it:
            for e in it:
                try:
                    st = e.stat()
                except OSError:
                    continue
                items.append({"name": e.name, "dir": e.is_dir(),
                              "size": 0 if e.is_dir() else st.st_size,
                              "mtime": datetime.fromtimestamp(st.st_mtime).strftime("%m-%d %H:%M")})
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    items.sort(key=lambda x: (not x["dir"], x["name"].lower()))
    parent = os.path.dirname(p)
    proot = any(os.path.normcase(parent) == os.path.normcase(r) or
                os.path.normcase(parent).startswith(os.path.normcase(r) + os.sep)
                for r in _fs_roots())
    return {"ok": True, "path": p, "parent": parent if proot else "",
            "items": items, "roots": _fs_roots()}


def fs_read(path: str) -> dict:
    p, err = _fs_guard(path)
    if err:
        return {"ok": False, "error": err}
    if not os.path.isfile(p):
        return {"ok": False, "error": "not a file"}
    size = os.path.getsize(p)
    if size > FS_READ_MAX:
        return {"ok": False, "error": "file too large (%d KB > %d KB)" % (size // 1024, FS_READ_MAX // 1024)}
    ext = os.path.splitext(p)[1].lower()
    if ext and ext not in FS_TEXT_EXT:
        return {"ok": False, "error": "unsupported ext " + ext}
    try:
        with open(p, encoding="utf-8", errors="replace") as fh:
            return {"ok": True, "path": p, "text": fh.read(), "size": size}
    except OSError as exc:
        return {"ok": False, "error": str(exc)}


def fs_write(path: str, text) -> dict:
    p, err = _fs_guard(path)
    if err:
        return {"ok": False, "error": err}
    if not isinstance(text, str):
        return {"ok": False, "error": "text required"}
    raw = text.encode("utf-8")
    if len(raw) > FS_WRITE_MAX:
        return {"ok": False, "error": "text too large (%d KB)" % (len(raw) // 1024)}
    ext = os.path.splitext(p)[1].lower()
    if ext and ext not in FS_TEXT_EXT:
        return {"ok": False, "error": "unsupported ext " + ext}
    existed = os.path.exists(p)
    try:
        d = os.path.dirname(p)
        if d:
            os.makedirs(d, exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "path": p, "bytes": len(raw), "created": not existed}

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
            # utf-8-sig：PowerShell 的 Out-File -Encoding UTF8 会写 BOM，
            # 带 BOM 的 hub.json 用 utf-8 读会在首字符炸掉、整个网关起不来（踩过）。
            with open(p, "r", encoding="utf-8-sig") as fh:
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
load_keys_env()
LEDGER = CFG["ledger"]
DAILY_QUOTA = int(CFG.get("daily_quota") or 0)
CURRENT_ROUTE = CFG.get("default_route") or "local"
AUTO_MODE = False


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
    # 429 是"这一家此刻不收活"，不只是这一次失败：给该路由挂 60 秒冷宫，
    # 后续同类请求直接越过它。record() 是所有出口的唯一汇点，写在这里
    # 流式/非流式/降级重发三条路都不会漏。
    if status == 429 and route:
        try:
            _set_cooldown(route)
        except Exception:
            pass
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
ARK_MODELS_FILE = os.path.join(HERE, "..", "config", "models.json")
_ark_models_cache = {"mtime": 0.0, "ids": [], "alive": [], "think": {}}


def _ark_load() -> dict:
    """读 models.json 快照（按 mtime 缓存）。读不到就保留上一次的，绝不抛。

    三份东西各管一件事：
      ids    —— 账号清单里所有能走 chat 的名字（目录）
      alive  —— 其中实测 200 的（菜单）。没做过实测的按"活"算，保持向后兼容
      think  —— 每个名字支持的 thinking 类型，用来决定要不要发 thinking=disabled
    """
    try:
        st = os.stat(ARK_MODELS_FILE)
    except OSError:
        return _ark_models_cache
    if st.st_mtime != _ark_models_cache["mtime"]:
        try:
            with open(ARK_MODELS_FILE, "r", encoding="utf-8") as f:
                doc = json.load(f)
            rows = [m for m in (doc.get("models") or []) if m.get("chat") and m.get("id")]
            ids = [m["id"] for m in rows]
            alive = [m["id"] for m in rows if (m.get("probe") or {}).get("ok", True)]
            think = {m["id"]: (m.get("thinking_types") or []) for m in rows}
        except (OSError, ValueError, KeyError):
            return _ark_models_cache
        _ark_models_cache.update({"mtime": st.st_mtime, "ids": ids,
                                  "alive": alive, "think": think})
    return _ark_models_cache


def _arkany_models() -> list[str]:
    """方舟账号里"现在真能出字"的模型名白名单（菜单用）。

    权威来源是 /api/v3/models 的落盘快照 + probe_ark_models.py 回写的实测状态。
    读不到就返回空表，调用方按"不校验"处理 —— 宁可让上游 404，
    也不要因为清单文件缺失把整条透传路由打死。
    """
    d = _ark_load()
    return list(d["alive"] or d["ids"])


def _ark_all_chat() -> list[str]:
    """账号清单里所有 chat 名字（含已 429/404 的），用来区分"没这模型"和"这模型不可用"。"""
    return list(_ark_load()["ids"])


def _ark_probe_of(mid: str) -> dict:
    """取某个模型的实测记录，用来在报错里写清它是被暂停还是不存在。"""
    try:
        with open(ARK_MODELS_FILE, "r", encoding="utf-8") as f:
            doc = json.load(f)
        for m in doc.get("models") or []:
            if m.get("id") == mid:
                return m.get("probe") or {}
    except (OSError, ValueError):
        pass
    return {}


def _ark_think_types(mid: str) -> list[str]:
    """该模型支持的 thinking 类型（enabled/disabled/auto）。清单里没有就返回空表。"""
    return list(_ark_load()["think"].get(mid) or [])


def route_by_name(name: str) -> dict | None:
    for r in CFG["routes"]:
        if r["name"] == name:
            return r
    return None


def route_ready(r: dict | None) -> bool:
    """这条路由现在能不能真出字。

    判据只有一条：它自己声明了 key_env，却拿不到环境变量值 —— 那一发必然 401/403。
    没有 key_env 的路由（本机、无需鉴权的自建服务）以及 pool，一律算就绪。
    为什么值得单独判：2026-12-07 实测，选 `ds/` 会依次撞 `ds→kimi→glm→or` 四家，
    白白花 3~7 秒在外网上换来四次 401，最后落本机 1.5B，客户端看到的却是 **HTTP 200**。
    """
    if not r:
        return False
    if r.get("kind") == "pool":
        return True
    env = r.get("key_env")
    if not env:
        return True
    return bool(os.environ.get(env, "").strip())


def first_ready_cloud(exclude: str | None = None) -> dict | None:
    """按配置顺序挑第一条"有钥的云"。配置里 `ark` 排在 `ds/kimi/glm/or` 之前，
    所以无钥路由的兜底会落到方舟那条接力腿上，而不是掉到本机 1.5B。
    """
    for r in CFG["routes"]:
        if r.get("kind") == "cloud" and r["name"] != exclude and route_ready(r):
            return r
    return None


LOCAL_STATE = os.path.join(HERE, "..", "config", "local_state.json")


def local_state() -> dict:
    """当前 11434 真正装的是哪个档位。

    ai-local.ps1 起服务时写、停服务时清。为什么非要这份状态：llama-server 一次只装
    一个权重，只有一个 --alias；而网关在转发前会把 model 改写成路由里的 model
    （见 do_POST 的 body["model"] = route.get("model") or upstream_model）。没有这份
    状态，客户端要 7B 也会拿到 1.5B 的 200 —— 就是 docs/180 记的"看起来成功、其实
    换了个脑子"。宁可 409，也不许静默改脑。
    """
    try:
        with open(LOCAL_STATE, "r", encoding="utf-8-sig") as fh:
            return json.load(fh) or {}
    except (OSError, json.JSONDecodeError):
        return {}


def local_route() -> dict:
    return route_by_name("local") or {}


def local_tiers() -> list:
    return list(local_route().get("tiers") or [])


def local_gate(model: str):
    """本地档位闸。返回 None 表示放行，返回 dict 表示应回 409 并原样告诉客户端。"""
    parts = model.split("/", 1)
    if len(parts) != 2:
        return None
    mid = parts[1]
    st = local_state()
    loaded = str(st.get("id") or "").strip()
    if not loaded:
        return None                       # 服务没起或没写状态：交给下游报错，这里不猜
    if mid in (loaded, "qwen", "local"):
        return None
    tiers = {str(t.get("id") or ""): t for t in local_tiers()}
    hint_api = 'POST http://127.0.0.1:8400/api/local/switch  {"tier": "<key>"}'
    if mid not in tiers:
        return {"error": "unknown_local_tier", "model": model, "loaded": loaded,
                "tiers": sorted(tiers.keys()),
                "hint": "该名字不是本地档位；清单 GET http://127.0.0.1:8400/v1/models"}
    t = tiers[mid]
    if not t.get("available", True):
        return {"error": "tier_not_provisioned", "model": model, "tier": mid,
                "loaded": loaded, "requires": t.get("requires") or "",
                "note": t.get("note") or "",
                "hint": "该档位本机没就位；继续用 local/" + loaded}
    return {"error": "tier_not_loaded", "model": model, "tier": mid, "loaded": loaded,
            "switch_key": t.get("key") or "",
            "switch_cmd": "powershell -NoProfile -ExecutionPolicy Bypass -File I:\\AI\\bin\\ai-local.ps1 up -Model "
                          + str(t.get("key") or ""),
            "switch_api": hint_api,
            "hint": "档位没装到服务端；先切档再发请求，或直接用已装档位 local/" + loaded}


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
        # base 自带版本段（/v1、/v3 …）时，客户端仍按 OpenAI 习惯发 /v1/...：
        # 直接把客户的版本段去掉，避免 /api/v3/v1/chat/completions 这类拼出 404。
        # 方舟的 base 是 /api/v3，客户端发 /v1/chat/completions —— 就是这一段踩过。
        tail = prefix.rsplit("/", 1)[-1] if prefix else ""
        if tail[:1] == "v" and tail[1:].isdigit() and path.startswith("/v") and path.count("/") >= 3:
            path = "/" + path.split("/", 2)[2]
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


def _all_cloud(tried: list) -> bool:
    """整条尝试链上是不是全是云端腿。

    只在这条链全云、且已经没有下一跳时，才把"上游 429"包装成 503 明说"云端全挂"。
    链上沾了本地腿就不包装：那时候把上游原码透传更诚实（客户端能自己判断要重试还是换档）。
    """
    if not tried:
        return False
    for n in tried:
        r = route_by_name(n)
        if not r or r.get("kind") != "cloud":
            return False
    return True


def _estimate_prompt_tokens(body: dict) -> int:
    """粗估请求前缀 token 数：中英混排按 3 字符 ≈ 1 token。

    只给"本地腿窗口闸"用，不追求精度——8192 窗口的活，差两成也不改变结论。
    图片按 1 张 ≈ 1024 token 计（本地 1.5B 根本没有视觉，走到这儿就会被闸下来）。
    """
    try:
        msgs = body.get("messages")
        chars, images = 0, 0
        if isinstance(msgs, list):
            for m in msgs:
                c = m.get("content") if isinstance(m, dict) else None
                if isinstance(c, str):
                    chars += len(c)
                elif isinstance(c, list):
                    for part in c:
                        if not isinstance(part, dict):
                            continue
                        if isinstance(part.get("text"), str):
                            chars += len(part["text"])
                        if str(part.get("type") or "").startswith("image"):
                            images += 1
        chars += len(str(body.get("prompt") or "")) + len(str(body.get("system") or ""))
        if not chars and not images:
            return 0
        return int(chars / 3.0) + images * 1024 + 8
    except Exception:
        return 0


def _utf8_content_type(raw: str, fallback: str = "application/json; charset=utf-8") -> str:
    """归一化透传的 Content-Type，保证 JSON 与 SSE 都带 charset=utf-8。

    为什么必须有：上游不一定给 charset。OpenRouter 的 /chat/completions 只回
    "application/json"，PowerShell 5.1 的 Invoke-RestMethod 在缺 charset 时按
    ISO-8859-1 解码，中文就整段变成 "ç©ç..." 的乱码；浏览器与 JS 客户端默认按 UTF-8
    处理所以看不出来，于是这个问题只在自己的脚本里暴露，容易误判成"这家模型不支持中文"。
    JSON 本来就只有 UTF-8 一种编码（RFC 8259 §8.1），统一补上不会改变语义。
    """
    ct = (raw or "").strip()
    if not ct:
        return fallback
    low = ct.lower()
    if low.startswith("application/json") or low.startswith("text/json"):
        return "application/json; charset=utf-8"
    if low.startswith("text/event-stream"):
        return "text/event-stream; charset=utf-8"
    return ct


def _rebind_body(raw: bytes, route: dict) -> bytes:
    """降级换路由时，把请求体里的 model 换成新路由的模型名。

    为什么必须有：body["model"] 在进入 _forward 之前只按"起始路由"改写过一次，
    之后降级只是换 base/key，body 原样重发。跨云降级时下一家会收到上一家的模型名，
    于是 404，一路降到底部 local —— 表面上"降级链生效了"，实际每一档云都没用上。
    顺带按新路由的 no_think 重置 thinking 字段：带思考标记去要求不思考的接口会 400。
    """
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return raw
    if not isinstance(data, dict):
        return raw
    changed = False
    want = route.get("model")
    if want and data.get("model") != want:
        data["model"] = want
        changed = True
    if route.get("no_think"):
        if not isinstance(data.get("thinking"), dict) or data["thinking"].get("type") != "disabled":
            data["thinking"] = {"type": "disabled"}
            changed = True
    elif isinstance(data.get("thinking"), dict) and data["thinking"].get("type") == "disabled":
        data.pop("thinking", None)
        changed = True
    if not changed:
        return raw
    return json.dumps(data, ensure_ascii=False).encode("utf-8")


_COOLDOWN = {}
COOLDOWN_SEC = 60.0


def _set_cooldown(name: str, sec: float = COOLDOWN_SEC) -> None:
    _COOLDOWN[name] = time.time() + sec


def _in_cooldown(name: str) -> bool:
    until = _COOLDOWN.get(name)
    if not until:
        return False
    if time.time() >= until:
        _COOLDOWN.pop(name, None)
        return False
    return True


def _pick_fallback(name: str, tried: list):
    """按 fallback 链挑下一个未尝试的路由。配置支持字符串或列表。

    列表即"多级降级"：ark → ds → kimi → glm → local，哪家还有额度就用哪家。
    刚 429 过的路由进 60 秒冷宫：ark 家族一起限流时，不跳过去白挨一次，
    但只有在链上还有别的候选时才跳过——只剩它，还是得试。
    """
    fb = (CFG.get("fallback") or {}).get(name)
    if not fb:
        return None
    cands = fb if isinstance(fb, list) else [fb]
    fresh = [c for c in cands if c not in tried and route_ready(route_by_name(c))]
    for c in fresh:
        if not _in_cooldown(c):
            return c
    return fresh[0] if fresh else None


# ----------------------------------------------------------------------------
# 通道池（pool）：一个模型名，多个后端，按在途请求数分流
# ----------------------------------------------------------------------------
# 为什么要有这个：
#   同一台机器上两条算力通道（CPU 的 infer_server、GPU 的 llama-server）跑同一个模型，
#   单条延迟 CPU 更快、总吞吐两条加起来更高。"二选一"要么浪费第二条通道，
#   要么把每个单请求都塞给更慢的那条。池化后由网关按"谁闲着"动态决定，
#   调用方仍然只写一个模型名。
#
# strategy:
#   spill（默认）—— 按 members 顺序找第一个"在途数 < spill_after"的通道，都满了挑最闲的。
#                   成员按"单条更快"排前面，就得到"快的优先、慢的溢出"。
#   rr          —— 纯轮询，用于两条通道能力完全等价、只想要吞吐的场景。
_POOL_LOCK = threading.Lock()
_POOL_INFLIGHT: dict[str, int] = {}
_POOL_RR: dict[str, int] = {}
_POOL_SERVED: dict[str, int] = {}


def _lane_enter(name: str) -> None:
    with _POOL_LOCK:
        _POOL_INFLIGHT[name] = _POOL_INFLIGHT.get(name, 0) + 1
        _POOL_SERVED[name] = _POOL_SERVED.get(name, 0) + 1


def _lane_leave(name: str) -> None:
    with _POOL_LOCK:
        _POOL_INFLIGHT[name] = max(0, _POOL_INFLIGHT.get(name, 1) - 1)


def _lane_busy(name: str) -> int:
    with _POOL_LOCK:
        return _POOL_INFLIGHT.get(name, 0)


def pool_snapshot() -> dict:
    """给控制台/健康检查看的分流快照。"""
    with _POOL_LOCK:
        return {k: {"inflight": _POOL_INFLIGHT.get(k, 0),
                    "served": _POOL_SERVED.get(k, 0)} for k in _POOL_SERVED}


def resolve_pool(route: dict) -> tuple[dict, str | None]:
    """把一个 kind=pool 的路由解析成具体成员。返回 (成员路由, 成员名)。

    成员不存在时原样返回入参，让后续逻辑照常报上游不可达，而不是静默换模型。
    """
    names = [str(m) for m in (route.get("members") or [])]
    members = [r for r in (route_by_name(n) for n in names) if r]
    if not members:
        return route, None

    strategy = str(route.get("strategy") or "spill").lower()
    if strategy == "rr":
        with _POOL_LOCK:
            idx = _POOL_RR.get(route["name"], 0) % len(members)
            _POOL_RR[route["name"]] = idx + 1
        pick = members[idx]
    else:
        # 容量闸门：按 members 顺序，前面那条没满就不动后面那条。
        # 实测 CPU 通道并发会自伤（3 并发比串行还慢），所以它通常只给 1；
        # GPU 通道自己有队列，可以吃下更多溢出。
        caps = route.get("capacity") or {}
        default_first = int(route.get("spill_after") or 1)

        def cap_of(m: dict, idx: int) -> int:
            if m["name"] in caps:
                return int(caps[m["name"]])
            return default_first if idx == 0 else 10 ** 6

        pick = None
        for idx, m in enumerate(members):
            if _lane_busy(m["name"]) < cap_of(m, idx):
                pick = m
                break
        if pick is None:                        # 全满：退化为最闲的
            pick = min(members, key=lambda m: _lane_busy(m["name"]))
    return pick, pick["name"]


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

    def _mem_view(self) -> dict:
        """Live memory snapshot. Policy stays in memsched.py so there is one source of truth."""
        script = r"I:\AI\tokenhub\memsched.py"
        try:
            out = subprocess.run([sys.executable, script, "--json"],
                                 capture_output=True, text=True, timeout=25)
            if out.returncode == 0 and out.stdout.strip():
                return json.loads(out.stdout)
            return {"error": (out.stderr or ("memsched exit %d" % out.returncode))[:300]}
        except Exception as exc:
            return {"error": repr(exc)[:300]}

    def _mem_trim(self) -> dict:
        """One-shot emergency trim, capped so a stuck sweep cannot hang the console."""
        script = r"I:\AI\tokenhub\memsched.py"
        try:
            before = self._quick_free()
            out = subprocess.run([sys.executable, script, "--ensure", "2400"],
                                 capture_output=True, text=True, timeout=150)
            free = None
            for line in (out.stdout or "").splitlines():
                if line.startswith("RESULT") and "free=" in line:
                    try:
                        free = int(line.rsplit("free=", 1)[1])
                    except ValueError:
                        pass
            return {"ok": out.returncode == 0, "free_mb": free, "before_mb": before,
                    "gained": (free - before) if (free is not None and before) else None}
        except Exception as exc:
            return {"ok": False, "error": repr(exc)[:200]}

    @staticmethod
    def _quick_free() -> int:
        try:
            import ctypes

            class _M(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

            m = _M()
            m.dwLength = ctypes.sizeof(m)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return round(m.ullAvailPhys / 1048576)
        except Exception:
            return 0

    def _read_body(self) -> bytes:
        try:
            n = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            n = 0
        return self.rfile.read(n) if n else b""

    # ---- GET ----
    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/console", "/ui", "/"):
            self._serve_console()
            return
        if path == "/api/routes":
            self._json(200, self._routes_view())
            return
        if path == "/api/mem":
            self._json(200, self._mem_view())
            return
        if path == "/api/mem/trim":
            self._json(200, self._mem_trim())
            return
        if path in ("/healthz", "/health"):
            self._json(200, {
                "ok": True,
                "routes": [{"name": r["name"], "base": r.get("base", ""), "kind": r.get("kind")} for r in CFG["routes"]],
                "lanes": pool_snapshot(),
                "config": CFG.get("_config_path", "(defaults)"),
            })
            return
        if path == "/stats":
            self._json(200, self._stats())
            return
        if path == "/api/tasks":
            q = parse_qs(urlparse(self.path).query)
            try:
                limit = max(1, min(100, int((q.get("limit") or ["20"])[0])))
            except ValueError:
                limit = 20
            self._json(200, {"ok": True, "tasks": task_list(limit)})
            return
        if path.startswith("/api/task/"):
            tid = path.rsplit("/", 1)[-1]
            t = task_get(tid)
            if not t:
                self._json(404, {"ok": False, "error": "no such task"})
                return
            self._json(200, {"ok": True, "task": _task_view(t)})
            return
        if path in ("/v1/models", "/models"):
            self._json(200, self._models())
            return
        if path == "/api/local/state":
            self._json(200, {"ok": True, "state": local_state(), "tiers": local_tiers()})
            return
        if path == "/api/context":
            self._json(200, context_view())
            return
        if path == "/api/fs":
            q = parse_qs(urlparse(self.path).query)
            self._json(200, fs_list((q.get("path") or [""])[0]))
            return
        if path == "/api/file":
            q = parse_qs(urlparse(self.path).query)
            self._json(200, fs_read((q.get("path") or [""])[0]))
            return
        self._json(404, {"error": "not found"})

    def _serve_console(self) -> None:
        f = os.path.join(HERE, "modelhub.html")
        try:
            with open(f, "rb") as fh:
                body = fh.read()
        except OSError:
            body = "<h1>modelhub.html 缺失</h1>".encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _routes_view(self) -> dict:
        out = []
        for r in CFG["routes"]:
            kenv = r.get("key_env")
            key = os.environ.get(kenv, "") if kenv else ""
            masked = ""
            if key:
                masked = (key[:4] + "..." + key[-4:]) if len(key) > 8 else "****"
            lp = _last_probe.get(r["name"], {})
            out.append({
                "name": r["name"],
                "base": r.get("base", ""),
                "prefix": r.get("prefix", []),
                "kind": r.get("kind", "cloud"),
                "model": r.get("model", ""),
                "free": bool(r.get("free")),
                "keyEnv": kenv or "",
                "hasKey": (bool(key) or not kenv),
                "keyMasked": masked,
                "ready": route_ready(r),
                "lastStatus": lp.get("status"),
                "lastOk": lp.get("ok"),
            })
        return {"routes": out, "current": CURRENT_ROUTE, "auto": AUTO_MODE,
                "fallback": CFG.get("fallback", {}),
                "config": CFG.get("_config_path", "(defaults)")}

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
        """模型清单必须只发"能路由的 id"。

        教训：上游 /v1/models 给的是裸名（glm-5.3、kimi-k3 …），而 match_route 只认
        带前缀的名字。客户端从这份清单里挑一个裸名发过来，会静默落到 default_route
        （本机 1.5B），而且照样 200 —— 看起来成功，其实是换了个脑子回答。所以：
        1) 先按 CFG 的每条路由生成"前缀 + model"的规范 id（这是客户端该发的名字）；
        2) 再探测上游做补充，探测到的裸名一律补上该路由的前缀，保持可路由；
        3) 方舟这类没有 /models 端点的上游也不会因此从清单里消失。
        """
        out = []
        seen = set()

        def add(mid: str, route: str, origin: str, **extra):
            if not mid or mid in seen:
                return
            seen.add(mid)
            row = {"id": mid, "object": "model", "owned_by": route, "origin": origin}
            row.update(extra)
            out.append(row)

        for r in CFG["routes"]:
            model = r.get("model")
            prefixes = r.get("prefix") or []
            if not model or not prefixes:
                continue                     # 池化路由没有自己的上游，成员各自会被扫到
            add(prefixes[0] + model, r["name"], "config")

        # 本地档位：一个 llama-server 一次只装一个权重，但清单必须把"可切的档位"全发出来，
        # 否则客户端永远只看得见当前那一个（2026-12-12 实测：Harness 下拉里只有 1.5B）。
        # available=false 的档位也发：发出来才有入口，选中时由 local_gate 给 409 + 算式。
        st = local_state()
        loaded = str(st.get("id") or "").strip()
        for t in local_tiers():
            tid = str(t.get("id") or "")
            if not tid:
                continue
            add("local/" + tid, "local", "tier",
                available=bool(t.get("available", True)),
                loaded=(tid == loaded),
                label=str(t.get("label") or tid),
                tier_key=str(t.get("key") or ""),
                note=str(t.get("note") or ""))

        for r in CFG["routes"]:
            base = r.get("base")
            prefixes = r.get("prefix") or []
            if not base or not prefixes:
                continue
            # 方舟：清单端点在 /api/v3/models，不是 OpenAI 的 /v1/models。
            # 以前按 /v1/models 探，方舟所有路由都 404，账号里另外二十几个 chat 模型
            # 因此从清单里消失 —— 客户端看不到也就发不出去。改成读落盘快照，
            # 一次枚举全部 chat 模型，统一挂 arkany/ 前缀（透传路由按后缀取值）。
            if "ark.cn-beijing.volces.com" in base:
                known = _arkany_models()
                if known:
                    for mid in known:
                        add("arkany/" + mid, "arkany", "upstream")
                    continue
            pfx = prefixes[0]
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
                        if not mid:
                            continue
                        if not mid.startswith(tuple(prefixes)):
                            mid = pfx + mid   # 裸名补前缀，避免发出不可路由的 id
                        if mid.split("/")[-1] == "local":
                            continue          # 上游把"local"当占位名吐出来，不是真模型
                        add(mid, r["name"], "upstream")
                conn.close()
            except Exception:
                continue
        if not out:
            out = [{"id": "local/qwen", "object": "model", "owned_by": "local", "origin": "fallback"}]
        return {"object": "list", "data": out}

    # ---- POST ----
    def do_POST(self):
        path = urlparse(self.path).path
        raw = self._read_body()

        if path.startswith("/api/"):
            self._handle_api(path, raw)
            return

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
        # 本地档位闸：清单里挂了几档，不等于服务端已经装的就是它。
        # 名字与已装档位不一致时回 409（带切档命令/算式），绝不在改写 model 之后回 200。
        if route.get("name") in ("local", "gpu"):
            gate = local_gate(model)
            if gate:
                self._json(409, gate)
                return
        # 透传路由的白名单校验：名字不在 models.json 里就不要发出去。
        # 为什么必须挡：方舟对不存在的模型回 404，而 404 会走降级链，最后落本机 1.5B，
        # 客户端拿到的是 200 —— 又是一个"看起来成功、其实换了个脑子"的假阳性。
        if route.get("name") == "arkany" and not route.get("model"):
            alive = _arkany_models()
            if alive and upstream_model not in alive:
                allc = _ark_all_chat()
                pr = _ark_probe_of(upstream_model)
                if upstream_model in allc:
                    self._json(409, {
                        "error": "model_unavailable",
                        "route": "arkany",
                        "model": upstream_model,
                        "upstream_status": pr.get("status"),
                        "upstream_code": pr.get("error_code") or "",
                        "verified_at": pr.get("verified_at") or "",
                        "hint": "账号清单里有这个名字，但实测打不通（429=额度暂停 / 404=该模型未开通）。"
                                "换 arkany/doubao-seed-2-0-lite-260428 或 arkany/deepseek-v4-pro-ga-260813；"
                                "恢复豆包 2-1 需在方舟控制台调安全体验模式"})
                else:
                    self._json(400, {
                        "error": "unknown_model",
                        "route": "arkany",
                        "model": upstream_model,
                        "known": len(alive),
                        "hint": "该名字不在 models.json 的 chat 白名单里。清单 GET http://127.0.0.1:8400/v1/models ，"
                                "更新用 python I:\\AI\\tokenhub\\sync_ark_models.py"})
                return
        # 无钥路由不再假装能用：直接改派到有钥的云（方舟那条接力腿），并留痕。
        # 不这么做的话，`ds/` 会一路 401 撞到 local，回一个"200 + 本机 1.5B"。
        self._no_key_pivot = None
        self._pre_tried = []
        if not route_ready(route):
            pivot = route["name"]
            alt = first_ready_cloud(exclude=pivot)
            if alt is not None:
                self._no_key_pivot = pivot
                self._pre_tried = [pivot]
                route = alt
                upstream_model = route.get("model") or upstream_model
            else:
                self._json(400, {"error": "route_no_key", "route": pivot,
                                 "key_env": route.get("key_env"),
                                 "hint": "该路由没配 key，且全网没有可代答的有钥云路由；"
                                         "在 I:\\AI\\config\\keys.env 填 " + str(route.get("key_env")) + " 后重试"})
                return
        # 池化路由：先落到具体通道，再交给统一的转发/降级逻辑
        lane = None
        if route.get("kind") == "pool":
            route, lane = resolve_pool(route)
        body["model"] = route.get("model") or upstream_model
        # 本地腿窗口闸：8192 窗口的 1.5B 接 10k 前缀只有两条路——拒（500 context window）
        # 或惨慢（i5-8250U 上 prefill 46 t/s，3 分钟起）。与其让标准模式在这里卡死，
        # 不如立刻 409 说清楚"这活本地干不了、该走云端腿"。显式 local/ 请求同样受此闸约束，
        # 因为闸讲的是物理能力，不是路由偏好。
        win = int(route.get("ctx_window") or 0)
        if win:
            est = _estimate_prompt_tokens(body)
            if est and est > int(win * 0.92):
                self._json(409, {
                    "error": "prompt_exceeds_local_window",
                    "route": route["name"],
                    "window": win,
                    "estimated_prompt_tokens": est,
                    "hint": "本地腿窗口 %d，当前前缀约 %d token，装不下。"
                            "大前缀（标准模式 ~10k）请走云端腿 ds/ 或 dspro/；"
                            "要用本地就把前缀压到 %d token 以内（极简模式 616 token 是够的）。"
                            % (win, est, int(win * 0.92)),
                })
                return
        # 透传路由的思考开关按模型能力逐个决定：清单里写了支持 disabled 才发这个字段，
        # 没写的（character / 老 qwen）原样放行，免得一句 400 把模型判死。
        if route.get("name") == "arkany" and "thinking" not in body:
            if "disabled" in _ark_think_types(body["model"]):
                body["thinking"] = {"type": "disabled"}
        # 出字场景不要思考链：方舟 turbo 默认 auto，思考 token 能吃掉正文十几倍
        # （实测 4,384 ct 里正文明明只有 249 字）。路由标 no_think 且客户端没显式要求时才关。
        if route.get("no_think") and "thinking" not in body:
            body["thinking"] = {"type": "disabled"}
        out = json.dumps(body, ensure_ascii=False).encode("utf-8")

        if lane:
            _lane_enter(lane)
            self._lane = lane
        try:
            self._forward(route, path, out, model, stream, client)
        finally:
            if lane:
                _lane_leave(lane)

    # ---- 控制台 API ----
    def _route_order(self) -> list:
        """自动模式的尝试顺序：免费路由优先 → 当前路由起沿 fallback 链 → 其余 → local 收尾。"""
        seq, seen = [], set()
        for r in CFG["routes"]:
            if r.get("free") and r["name"] not in seen:
                seq.append(r["name"])
                seen.add(r["name"])
        start = CURRENT_ROUTE or CFG.get("default_route") or "local"
        fb = CFG.get("fallback", {}) or {}
        cur = start
        for _ in range(16):
            if cur in seen or route_by_name(cur) is None:
                break
            seq.append(cur)
            seen.add(cur)
            nxt = fb.get(cur)
            if isinstance(nxt, list):
                nxt = nxt[0] if nxt else None
            if not nxt:
                break
            cur = nxt
        for r in CFG["routes"]:
            if r["name"] not in seen and r["name"] != "local":
                seq.append(r["name"])
                seen.add(r["name"])
        if "local" not in seen:
            seq.append("local")
        # 没配 key 的路由放最后：自动模式不该花时间去撞必败的 401
        return [n for n in seq if route_ready(route_by_name(n))] + \
               [n for n in seq if not route_ready(route_by_name(n))]

    def _probe_one(self, name: str) -> dict:
        r = route_by_name(name)
        if r is None:
            return {"name": name, "ok": False, "status": 0, "ms": 0, "err": "no such route"}
        t0 = time.time()
        payload = {"model": r.get("model") or "probe",
                   "messages": [{"role": "user", "content": "hi"}],
                   "max_tokens": 1, "stream": False}
        try:
            scheme, host, port, https, full = build_target(r["base"], "/v1/chat/completions")
        except Exception as exc:
            res = {"name": name, "ok": False, "status": 0, "ms": 0, "err": str(exc)[:120]}
            _last_probe[name] = res
            return res
        headers = {"Content-Type": "application/json"}
        kenv = r.get("key_env")
        if kenv:
            k = os.environ.get(kenv, "")
            if k:
                headers["Authorization"] = "Bearer " + k
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            conn = (http.client.HTTPSConnection if https else http.client.HTTPConnection)(
                host, port, timeout=int(r.get("timeout") or 12) if int(r.get("timeout") or 12) <= 20 else 20)
            conn.request("POST", full, data, headers)
            resp = conn.getresponse()
            status = resp.status
            resp.read()
            conn.close()
            res = {"name": name, "ok": status < 400, "status": status,
                   "ms": int((time.time() - t0) * 1000)}
        except Exception as exc:
            res = {"name": name, "ok": False, "status": 0,
                   "ms": int((time.time() - t0) * 1000), "err": str(exc)[:120]}
        _last_probe[name] = res
        return res

    def _handle_api(self, path: str, raw: bytes) -> None:
        global CURRENT_ROUTE, AUTO_MODE
        try:
            body = json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._json(400, {"ok": False, "error": "invalid json"})
            return

        if path == "/api/local/switch":
            key = str(body.get("tier") or "").strip()
            tiers = {str(t.get("key") or ""): t for t in local_tiers()}
            if not key or key not in tiers:
                self._json(400, {"ok": False, "error": "unknown_local_tier",
                                 "tiers": sorted(tiers.keys())})
                return
            t = tiers[key]
            if not t.get("available", True):
                self._json(409, {"ok": False, "error": "tier_not_provisioned",
                                 "tier": t.get("id"), "requires": t.get("requires") or "",
                                 "note": t.get("note") or ""})
                return
            try:
                subprocess.Popen(
                    ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                     "-File", "I:\\AI\\bin\\ai-local.ps1", "up", "-Model", key],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except OSError as exc:
                self._json(500, {"ok": False, "error": str(exc)})
                return
            self._json(202, {"ok": True, "tier": t.get("id"), "key": key,
                             "note": "后台切档：先停旧服务再装新权重，1.5B/3B 十几秒，"
                                     "7B 可能数分钟；轮询 /api/local/state 看 state.tier"})
            return

        if path == "/api/current":
            name = str(body.get("name") or "")
            if route_by_name(name) is None:
                self._json(404, {"ok": False, "error": "no such route"})
                return
            CURRENT_ROUTE = name
            CFG["default_route"] = name
            try:
                save_config(CFG)
            except OSError as exc:
                self._json(500, {"ok": False, "error": str(exc)})
                return
            self._json(200, {"ok": True, "current": name})
            return

        if path == "/api/auto":
            AUTO_MODE = bool(body.get("on"))
            picked, results = CURRENT_ROUTE, []
            if AUTO_MODE:
                for nm in self._route_order():
                    st = self._probe_one(nm)
                    results.append(st)
                    if st.get("ok"):
                        picked = nm
                        break
                if picked:
                    CURRENT_ROUTE = picked
                    CFG["default_route"] = picked
                    try:
                        save_config(CFG)
                    except OSError:
                        pass
            self._json(200, {"ok": True, "current": picked, "results": results})
            return

        if path == "/api/task":
            prompt = str(body.get("prompt") or "").strip()
            if not prompt:
                self._json(400, {"ok": False, "error": "prompt required"})
                return
            t = task_new(prompt, str(body.get("model") or ""), str(body.get("system") or ""),
                         str(body.get("label") or ""))
            self._json(200, {"ok": True, "id": t["id"], "status": t["status"], "model": t["model"]})
            return

        if path == "/api/file":
            res = fs_write(str(body.get("path") or ""), body.get("text"))
            self._json(200 if res.get("ok") else 400, res)
            return

        if path == "/api/probe":
            if body.get("all"):
                res = [self._probe_one(r["name"]) for r in CFG["routes"]]
                self._json(200, {"ok": True, "results": res})
                return
            name = str(body.get("name") or "")
            if route_by_name(name) is None:
                self._json(404, {"ok": False, "error": "no such route"})
                return
            self._json(200, self._probe_one(name))
            return

        if path == "/api/routes":
            name = str(body.get("name") or "").strip()
            if not name or not name.replace("-", "").replace("_", "").isalnum():
                self._json(400, {"ok": False, "error": "name must be alnum/-/_"})
                return
            r = route_by_name(name)
            create = bool(body.get("create")) or r is None
            if r is None:
                r = {"name": name, "prefix": [name + "/"], "base": "",
                     "key_env": (name.upper() + "_API_KEY"), "timeout": 180, "kind": "cloud"}
                CFG["routes"].append(r)
            base = str(body.get("base") or "").strip()
            if base:
                if not base.startswith(("http://", "https://")):
                    self._json(400, {"ok": False, "error": "base must start with http(s)://"})
                    return
                r["base"] = base.rstrip("/")
            pf = body.get("prefix")
            if isinstance(pf, list) and pf:
                r["prefix"] = [str(x).strip() for x in pf if str(x).strip()]
            elif isinstance(pf, str) and pf.strip():
                r["prefix"] = [pf.strip()]
            if body.get("model") is not None:
                r["model"] = str(body.get("model")).strip()
            if body.get("kind") in ("local", "cloud"):
                r["kind"] = body["kind"]
            if body.get("free") is not None:
                r["free"] = bool(body.get("free"))
            # key_env：允许改"取哪一把钥匙"，不动 keys.env 内容。
            # 换上游平台（方舟 <-> 原生 DeepSeek）必须同时换 key_env，否则拿旧 key 打新域只会 401。
            if body.get("key_env") is not None:
                ke = str(body.get("key_env")).strip()
                if ke and not (ke.replace("_", "").replace("-", "").isalnum()):
                    self._json(400, {"ok": False, "error": "key_env must be alnum/_/-"})
                    return
                if ke:
                    r["key_env"] = ke
            key = body.get("key")
            if isinstance(key, str) and key.strip():
                kenv = r.get("key_env") or (name.upper() + "_API_KEY")
                r["key_env"] = kenv
                if not write_key(kenv, key.strip()):
                    self._json(500, {"ok": False, "error": "cannot write keys.env"})
                    return
            elif create and not r.get("key_env"):
                r["key_env"] = name.upper() + "_API_KEY"
            try:
                p = save_config(CFG)
                reload_cfg()
            except (OSError, ValueError) as exc:
                self._json(500, {"ok": False, "error": str(exc)})
                return
            self._json(200, {"ok": True, "name": name, "config": p, "created": create})
            return

        self._json(404, {"ok": False, "error": "unknown api"})

    # ---- 转发 ----
    def _forward(self, route: dict, path: str, body: bytes, model: str,
                 stream: bool, client: str, tried_in: list | None = None) -> None:
        tried = list(tried_in) if tried_in else ([*(getattr(self, "_pre_tried", None) or []), route["name"]])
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
                fb = _pick_fallback(route["name"], tried)
                if fb:
                    fr = route_by_name(fb)
                    if fr:
                        tried.append(fb)
                        route = fr
                        body = _rebind_body(body, fr)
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
                        body = _rebind_body(body, fr)
                        self._forward(fr, path, body, model, stream, client, tried_in=tried)
                        return
                if _all_cloud(tried):
                    # 云端各腿全挂、且链上明确没有本地腿：给出可读的 503，而不是把
                    # 上游 429 原样透传（客户端分不清"这家限流"和"整个池子空了"）。
                    detail = resp.read()[:400].decode("utf-8", "replace")
                    record(model, 0, 0, int((time.time() - started) * 1000),
                           False, client, route["name"], 503)
                    self._json(503, {
                        "error": "all_cloud_legs_exhausted",
                        "route": route["name"],
                        "upstream_status": status,
                        "tried": tried,
                        "upstream_body": detail,
                        "hint": "云端各腿全部失败（额度/限流/鉴权）。按当前策略不再静默降级到本地小模型，"
                                "避免 10k 级前缀被换成 8192 窗口的 1.5B。要极简模式请显式发 local/；"
                                "否则等额度恢复，或去方舟控制台加额度。",
                    })
                    try:
                        conn.close()
                    except Exception:
                        pass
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
            self.send_header("Content-Type", _utf8_content_type(resp.getheader("Content-Type"), "application/json; charset=utf-8"))
            self.send_header("Content-Length", str(len(payload)))
            if len(tried) > 1:
                self.send_header("x-hub-fallback", "->".join(tried))
            self.send_header("x-hub-route", route["name"])
            self.send_header("x-hub-model", str(use_model))
            if getattr(self, "_no_key_pivot", None):
                self.send_header("x-hub-no-key", self._no_key_pivot)
            lane = getattr(self, "_lane", None)
            if lane:
                self.send_header("x-hub-lane", lane)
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
                    body = _rebind_body(body, fr)
                    self._forward_retry(fr, path, body, model, client, tried, started)
                    return
            if _all_cloud(tried):
                record(model, 0, 0, int((time.time() - started) * 1000), True, client, route["name"], 503)
                self._json(503, {
                    "error": "all_cloud_legs_exhausted",
                    "route": route["name"],
                    "upstream_status": status,
                    "tried": tried,
                    "upstream_body": payload[:400].decode("utf-8", "replace"),
                    "hint": "云端各腿全部失败；按当前策略不再静默降级到本地小模型。"
                            "极简模式请显式发 local/。",
                })
                try:
                    conn.close()
                except Exception:
                    pass
                return
            record(model, 0, 0, int((time.time() - started) * 1000), True, client, route["name"], status)
            self.send_response(status)
            self.send_header("Content-Type", _utf8_content_type(resp.getheader("Content-Type"), "application/json; charset=utf-8"))
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        self.send_response(status)
        self.send_header("Content-Type", _utf8_content_type(resp.getheader("Content-Type"), "text/event-stream; charset=utf-8"))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Transfer-Encoding", "chunked")
        if len(tried) > 1:
            self.send_header("x-hub-fallback", "->".join(tried))
        self.send_header("x-hub-route", route["name"])
        self.send_header("x-hub-model", str(model))
        if getattr(self, "_no_key_pivot", None):
            self.send_header("x-hub-no-key", self._no_key_pivot)
        lane = getattr(self, "_lane", None)
        if lane:
            self.send_header("x-hub-lane", lane)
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

        # 降级后的这一跳同样要能继续降级。旧版在这里直接写响应：ark 家族整体
        # 429 时，第一跳已落在 arkpro，429 就原样吐回客户端，后面的 arklite/
        # arkmini/local 再没机会被试——账本里连续十几行 route=arkpro st=429、
        # 一行降级都没有，就是这么来的。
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
                    record(model, 0, 0, int((time.time() - started) * 1000),
                           True, client, route["name"], status)
                    body = _rebind_body(body, fr)
                    self._forward_retry(fr, path, body, model, client, tried, started)
                    return
            if _all_cloud(tried):
                record(model, 0, 0, int((time.time() - started) * 1000), True, client, route["name"], 503)
                self._json(503, {
                    "error": "all_cloud_legs_exhausted",
                    "route": route["name"],
                    "upstream_status": status,
                    "tried": tried,
                    "upstream_body": payload[:400].decode("utf-8", "replace"),
                    "hint": "云端各腿全部失败；按当前策略不再静默降级到本地小模型。"
                            "极简模式请显式发 local/。",
                })
                try:
                    conn.close()
                except Exception:
                    pass
                return
            record(model, 0, 0, int((time.time() - started) * 1000), True, client, route["name"], status)
            self.send_response(status)
            self.send_header("Content-Type", _utf8_content_type(resp.getheader("Content-Type"), "application/json; charset=utf-8"))
            self.send_header("Content-Length", str(len(payload)))
            if len(tried) > 1:
                self.send_header("x-hub-fallback", "->".join(tried))
            self.send_header("x-hub-route", route["name"])
            self.send_header("x-hub-model", str(model))
            self.end_headers()
            self.wfile.write(payload)
            try:
                conn.close()
            except Exception:
                pass
            return

        self.send_response(status)
        self.send_header("Content-Type", _utf8_content_type(resp.getheader("Content-Type"), "text/event-stream; charset=utf-8"))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("x-hub-fallback", "->".join(tried))
        self.send_header("x-hub-route", route["name"])
        self.send_header("x-hub-model", str(model))
        if getattr(self, "_no_key_pivot", None):
            self.send_header("x-hub-no-key", self._no_key_pivot)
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
        if r.get("kind") == "pool":
            desc = "pool(" + ",".join(r.get("members") or []) + ")"
            state = str(r.get("strategy") or "spill")
        else:
            desc = r.get("base", "")
        print(f"[hub] route {r['name']:<6} {desc:<46} {state}", flush=True)

    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True

    # 短入口：壳内浏览器地址栏只敲 127.0.0.1（或 localhost）就能到这个驾驶舱。
    # 8 个字符 vs 22 个字符，天天要用的时候差别很大。绑不上（端口被占/无权限）就安静跳过，
    # 主端口 8400 不受影响。
    short = None
    try:
        short = ThreadingHTTPServer((host, 80), Handler)
        short.daemon_threads = True
        import threading as _th
        _th.Thread(target=short.serve_forever, daemon=True).start()
        print(f"[hub] short entry http://{host}/  (port 80)", flush=True)
    except Exception as exc:
        short = None
        print(f"[hub] short entry skipped: {exc}", flush=True)

    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.shutdown()
        if short:
            short.shutdown()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print(traceback.format_exc()[-1200:], flush=True)
        raise SystemExit(1)
