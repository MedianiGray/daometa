#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""ds_leg.py — DeepSeek 原生腿的余额哨兵。

背景：ds 路由现在指火山方舟（原生腿余额 0 时会 402，靠 fallback 兜到 kimi/ark）。
本脚本每跑一次：读 keys.env 的 DEEPSEEK_API_KEY -> 调 /user/balance
  - is_available=true 且 ds 还在方舟 -> 走 POST /api/routes 热切回原生（deepseek-flash，
    同时把 key_env 从 ARK_API_KEY 换成 DEEPSEEK_API_KEY），不重启网关；切换后回读校验。
  - 余额仍为 0 -> 不改任何东西，只在状态翻转时记一行日志（避免每半小时刷屏）。
  - 已经指向原生 -> 什么都不做。

用法：
  python I:\\AI\\tokenhub\\ds_leg.py            # 正常巡检（计划任务用这个）
  python I:\\AI\\tokenhub\\ds_leg.py --status   # 只看余额和当前 ds 指向，不改
  python I:\\AI\\tokenhub\\ds_leg.py --ark      # 强制切回方舟（回滚用）
"""
import argparse
import json
import os
import sys
import time
import urllib.request

HUB = "http://127.0.0.1:8400"
NATIVE_BASE = "https://api.deepseek.com"
NATIVE_MODEL = "deepseek-flash"
ARK_BASE = "https://ark.cn-beijing.volces.com/api/v3"
ARK_MODEL = "deepseek-v4-pro-ga-260813"
KEYS = r"I:\AI\config\keys.env"
LOG = r"I:\AI\logs\dsleg.log"
STATE = r"I:\AI\config\.dsleg_state"


def log(msg):
    line = "%s %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line)
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def read_key():
    if not os.path.exists(KEYS):
        return ""
    with open(KEYS, "r", encoding="utf-8", errors="replace") as f:
        for raw in f:
            s = raw.strip()
            if s.startswith("DEEPSEEK_API_KEY"):
                _, _, v = s.partition("=")
                return v.strip().strip('"').strip("'")
    return ""


def http_json(url, payload=None, headers=None, timeout=20):
    data = None
    hdrs = dict(headers or {})
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs,
                                 method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read().decode("utf-8", "replace")
    return json.loads(body) if body.strip() else {}


def balance(key):
    d = http_json(NATIVE_BASE + "/user/balance",
                  headers={"Authorization": "Bearer " + key})
    infos = d.get("balance_infos") or []
    avail = bool(d.get("is_available"))
    total = infos[0].get("total_balance") if infos else "?"
    cur = infos[0].get("currency") if infos else "?"
    return avail, total, cur


def ds_route():
    d = http_json(HUB + "/api/routes")
    for r in d.get("routes", []):
        if r.get("name") == "ds":
            return r
    return None


def flip(base, model, key_env=None):
    body = {"name": "ds", "base": base, "model": model, "kind": "cloud"}
    if key_env:
        # 换平台必须同时换钥匙来源；POST /api/routes 自 1.66.21 起支持 key_env 字段
        body["key_env"] = key_env
    return http_json(HUB + "/api/routes", body)


def state_get():
    try:
        with open(STATE, "r", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def state_set(v):
    try:
        with open(STATE, "w", encoding="utf-8", newline="\n") as f:
            f.write(v)
    except OSError:
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--ark", action="store_true")
    args = ap.parse_args()

    key = read_key()
    r = ds_route()

    if args.ark:
        flip(ARK_BASE, ARK_MODEL, "ARK_API_KEY")
        r2 = ds_route()
        log("强制切回方舟 base=%s model=%s" % (r2.get("base"), r2.get("model")))
        return 0

    if not r:
        log("ERROR 网关 /api/routes 里没有 ds 路由")
        return 1
    cur_base = r.get("base") or ""
    native = cur_base.rstrip("/") == NATIVE_BASE

    if not key:
        if args.status:
            log("status: DEEPSEEK_API_KEY 为空，ds.base=%s" % cur_base)
        return 0

    try:
        avail, total, cur = balance(key)
    except Exception as exc:  # 网络/网关异常不改配置
        if args.status:
            log("status: 查余额失败 %s；ds.base=%s" % (exc, cur_base))
        return 0

    if args.status:
        log("status: is_available=%s balance=%s %s；ds.base=%s model=%s；原生指向=%s"
            % (avail, total, cur, cur_base, r.get("model"), native))
        return 0

    if avail and not native:
        flip(NATIVE_BASE, NATIVE_MODEL, "DEEPSEEK_API_KEY")
        r2 = ds_route()
        ok = (r2.get("base") or "").rstrip("/") == NATIVE_BASE
        log("FLIP -> 原生 base=%s model=%s (回读校验 %s) 余额=%s %s"
            % (r2.get("base"), r2.get("model"), "PASS" if ok else "FAIL", total, cur))
        state_set("native")
        return 0 if ok else 2

    if native and not avail:
        flip(ARK_BASE, ARK_MODEL, "ARK_API_KEY")
        r2 = ds_route()
        log("FLIP -> 方舟（原生余额已耗尽 %s %s）base=%s" % (total, cur, r2.get("base")))
        state_set("ark")
        return 0

    # 状态没变：只在翻转时写一行
    want = "native" if native else "ark"
    if state_get() != want:
        log("OBSERVE ds.base=%s 余额=%s %s is_available=%s（不改配置）"
            % (cur_base, total, cur, avail))
        state_set(want)
    return 0


if __name__ == "__main__":
    sys.exit(main())
