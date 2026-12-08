#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从方舟 /api/v3/models 拉全量模型清单，落 I:\\AI\\config\\models.json。

为什么要单独做这件事：
  方舟的模型清单端点是 /api/v3/models（不是 OpenAI 的 /v1/models），
  hubrouter._models() 以前按 /v1/models 探测，方舟那一段永远 404，
  所以清单里只剩 hub.json 手写的那几条路由，账号里另外二十几个模型看不见也发不出去。

输出结构（不懂的字段不猜，原样留着）：
  {
    "synced_at": "...", "account_models": 50, "chat_models": 27,
    "models": [{"id","domain","context_window","max_output_tokens",
                "chat": true/false, "thinking_types":[...], "route":"arkany/<id>"}]
  }

用法：python sync_ark_models.py [--dry]
"""
import json, os, sys, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CONF = r"I:\AI\config"
KEYS = os.path.join(CONF, "keys.env")
OUT = os.path.join(CONF, "models.json")
URL = "https://ark.cn-beijing.volces.com/api/v3/models"


def read_key(name="ARK_API_KEY"):
    for line in open(KEYS, "r", encoding="utf-8", errors="replace"):
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        if k.strip() == name:
            return v.strip().strip('"').strip("'")
    return ""


def fetch(key):
    req = urllib.request.Request(URL, headers={"Authorization": "Bearer " + key})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read().decode("utf-8"))


def main():
    key = read_key()
    if not key:
        print("no ARK_API_KEY in keys.env", file=sys.stderr)
        return 2
    raw = fetch(key)
    items = raw.get("data") or []
    models = []
    for m in items:
        mid = m.get("id") or ""
        if not mid:
            continue
        api = m.get("api_supported") or {}
        chat = bool(api.get("chat/completions"))
        th = ((m.get("features") or {}).get("thinking") or {}).get("types") or []
        models.append({
            "id": mid,
            "domain": m.get("domain") or "",
            "context_window": m.get("context_window"),
            "max_output_tokens": m.get("max_output_tokens"),
            "chat": chat,
            "thinking_types": th,
            "route": ("arkany/" + mid) if chat else None,
        })
    models.sort(key=lambda x: (not x["chat"], x["id"]))
    doc = {
        "synced_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "source": URL,
        "account_models": len(models),
        "chat_models": sum(1 for x in models if x["chat"]),
        "models": models,
    }
    if "--dry" in sys.argv:
        print(json.dumps(doc, ensure_ascii=False, indent=1)[:2000])
        return 0
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    os.replace(tmp, OUT)
    print("written %s  account=%d chat=%d" % (OUT, doc["account_models"], doc["chat_models"]))
    for x in models:
        if x["chat"]:
            print("  chat  %-42s %-5s ctx=%-8s think=%s" % (
                x["id"], x["domain"], x["context_window"], ",".join(x["thinking_types"]) or "-"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
