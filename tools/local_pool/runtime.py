#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""后端适配层：不假设对面是谁，先探测，再按能力调用。

为什么需要：本地推理引擎不止一种（llama.cpp / Ollama / vLLM / OpenVINO / MLX / LM Studio），
它们的 /v1 表面一致，但上下文、量化、设备信息藏在不同端点。硬编码某一家，换引擎就要改代码。

用法：
    python runtime.py --base http://127.0.0.1:11434            # 探测并打印能力
    python runtime.py --base ... --chat "你好"                  # 单发
    python runtime.py --base ... --bench 3                      # 连测 3 次取均值
    python runtime.py --scan 11434,8420,8000                   # 扫多个端口
"""

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request


def _get(url, timeout=3):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace")


def _post(url, payload, timeout=600):
    req = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer local"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def detect(base):
    """返回后端画像：engine / models / ctx / quant / device / raw。"""
    out = {"base": base, "engine": "unknown", "models": [], "ctx": None,
           "quant": None, "device": None, "ok": False, "notes": []}

    # 1 模型清单（OpenAI 兼容优先）
    for path in ("/v1/models", "/api/tags"):
        try:
            st, body = _get(base.rstrip("/") + path)
            j = json.loads(body)
            if "data" in j:
                out["models"] = [m.get("id") for m in j["data"]]
            elif "models" in j:
                out["models"] = [m.get("name") for m in j["models"]]
                out["engine"] = "ollama"
            if out["models"]:
                out["ok"] = True
                break
        except Exception:
            continue

    # 2 llama.cpp 的 /props 暴露真实上下文与模型路径（必须含特征字段，否则是别人的探活体）
    try:
        st, body = _get(base.rstrip("/") + "/props")
        p = json.loads(body)
        if not (isinstance(p, dict) and ({"default_generation_settings", "model_path", "n_ctx"} & set(p.keys()))):
            raise ValueError("not llama.cpp props")
        out["engine"] = "llama.cpp"
        out["ctx"] = (p.get("default_generation_settings") or {}).get("n_ctx") or p.get("n_ctx")
        mp = p.get("model_path") or ""
        if mp:
            out["notes"].append(f"model_path={mp}")
            low = mp.lower()
            for q in ("q4_k_m", "q5_k_m", "q6_k", "q8_0", "q4_0", "iq4_xs", "f16"):
                if q in low:
                    out["quant"] = q.upper()
                    break
    except Exception:
        pass

    # 3 ollama 的 /api/show 给参数量与量化
    if out["engine"] == "ollama" or not out["quant"]:
        m = (out["models"] or [""])[0]
        if m:
            try:
                st, body = _post(base.rstrip("/") + "/api/show", {"name": m}, timeout=5)
                d = json.loads(body) if isinstance(body, str) else body
                det = d.get("details") or {}
                out["quant"] = out["quant"] or det.get("quantization_level")
                out["notes"].append(f"params={det.get('parameter_size')} family={det.get('family')}")
                mi = d.get("model_info") or {}
                for k, v in mi.items():
                    if k.endswith("context_length"):
                        out["ctx"] = out["ctx"] or v
            except Exception:
                pass

    # 4 vLLM 的特征：/version 返回纯版本号（JSON 或文本），而不是 {"ok":true} 这类探活体
    try:
        st, body = _get(base.rstrip("/") + "/version")
        b = body.strip()
        if b:
            try:
                jv = json.loads(b)
                ver = jv.get("version") if isinstance(jv, dict) else None
            except Exception:
                jv, ver = None, b
            looks_ver = bool(ver) and re.fullmatch(r"v?\d+(\.\d+){1,3}([+\-].*)?", str(ver).strip())
            if looks_ver and out["engine"] in ("unknown", "openai-compatible"):
                out["engine"] = "vLLM"
                out["notes"].append(f"version={ver}")
    except Exception:
        pass

    if not out["models"]:
        out["notes"].append("没有模型清单，可能只支持 OpenAI 兼容的 chat 端点")
    if out["engine"] == "unknown":
        out["engine"] = "openai-compatible" if out["ok"] else "unknown"
    return out


def chat(base, model, messages, max_tokens=512, temperature=0.2, timeout=600):
    j = _post(base.rstrip("/") + "/v1/chat/completions",
              {"model": model, "messages": messages, "max_tokens": max_tokens,
               "temperature": temperature, "stream": False}, timeout=timeout)
    text = j["choices"][0]["message"]["content"]
    return text, (j.get("usage") or {})


def bench(base, model, n=3, max_tokens=64):
    rows = []
    for i in range(n):
        t0 = time.time()
        try:
            _, u = chat(base, model, [{"role": "user", "content": "用一句话解释内存带宽。"}], max_tokens)
            el = time.time() - t0
            c = u.get("completion_tokens") or 0
            rows.append({"i": i + 1, "s": round(el, 2), "tok": c,
                         "tok_s": round(c / el, 2) if c else None})
        except Exception as e:
            rows.append({"i": i + 1, "error": f"{type(e).__name__}: {e}"})
    ok = [r for r in rows if r.get("tok_s")]
    avg = round(sum(r["tok_s"] for r in ok) / len(ok), 2) if ok else None
    return {"runs": rows, "avg_tok_s": avg, "n_ok": len(ok), "n": n}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:11434")
    ap.add_argument("--model", default="")
    ap.add_argument("--chat", default="")
    ap.add_argument("--bench", type=int, default=0)
    ap.add_argument("--scan", default="", help="端口列表，如 11434,8420")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    if a.scan:
        res = []
        for port in [p.strip() for p in a.scan.split(",") if p.strip()]:
            d = detect(f"http://127.0.0.1:{port}")
            res.append(d)
            print(f"{port:>6}  ok={d['ok']}  engine={d['engine']:<10} models={','.join(d['models']) or '-'}  ctx={d['ctx']}")
        if a.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    d = detect(a.base)
    model = a.model or (d["models"][0] if d["models"] else "")
    if a.bench:
        if not model:
            print("没有可用模型，无法 bench")
            return 2
        r = bench(a.base, model, a.bench)
        d["bench"] = r
        print(json.dumps({"detect": d, "bench": r}, ensure_ascii=False, indent=2))
        return 0

    if a.chat:
        if not model:
            print("没有可用模型")
            return 2
        t0 = time.time()
        text, u = chat(a.base, model, [{"role": "user", "content": a.chat}])
        print(text)
        print(f"\n— {model} | {u.get('completion_tokens')} tok | {time.time()-t0:.2f}s")
        return 0

    print(json.dumps(d, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
