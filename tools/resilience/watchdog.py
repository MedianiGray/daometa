#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""四端口看门狗：探测 8400 / 8420 / 8430 / 11434，谁不在就把它拉起来。

为什么需要它
------------
没有看门狗的本地栈，本质上是"演示"：进程一崩、机器一重启，服务就没了，
而且没人知道。看门狗把它变成"设施"——崩了五分钟内自己回来。

用法
----
    python watchdog.py --once            # 检查一次，缺谁补谁（给计划任务用）
    python watchdog.py --watch           # 常驻，每 check_interval 秒一轮
    python watchdog.py --dry-run         # 只报状态，不启动任何东西
    python watchdog.py --status          # 打印当前状态并退出

配置
----
同目录 watchdog.json。{PY} 会被替换成当前解释器路径，
方便换机器时不用改命令。
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CONF = os.path.join(HERE, "watchdog.json")
LOG = os.path.join(HERE, "watchdog.log")

IS_WIN = os.name == "nt"


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def log(line: str) -> None:
    text = f"[{now()}] {line}"
    print(text, flush=True)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(text + "\n")
    except OSError:
        pass  # 日志写不进去不能妨碍看门狗本身干活


def port_open(host: str, port: int, timeout: float = 2.0) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        return s.connect_ex((host, port)) == 0


def load_conf() -> dict:
    with open(CONF, "r", encoding="utf-8") as f:
        return json.load(f)


def expand(cmd: list) -> list:
    return [c.replace("{PY}", sys.executable) for c in cmd]


def launch(svc: dict) -> bool:
    """在后台拉起一个服务，不等它退出。"""
    cmd = expand(svc["cmd"])
    cwd = svc.get("cwd") or HERE
    out = svc.get("stdout")
    err = svc.get("stderr")

    kwargs = {"cwd": cwd, "close_fds": True}

    # 每个服务可以有自己的一组环境变量（例如 KV_CACHE_MB）
    if svc.get("env"):
        env = os.environ.copy()
        env.update({k: str(v) for k, v in svc["env"].items()})
        kwargs["env"] = env
    if IS_WIN:
        # CREATE_NO_WINDOW 防黑窗；DETACHED_PROCESS 让子进程脱离本进程生命周期
        kwargs["creationflags"] = 0x08000000 | 0x00000008
    else:
        kwargs["start_new_session"] = True

    if out:
        os.makedirs(os.path.dirname(out), exist_ok=True)
        kwargs["stdout"] = open(out, "ab")
    else:
        kwargs["stdout"] = subprocess.DEVNULL
    if err:
        os.makedirs(os.path.dirname(err), exist_ok=True)
        kwargs["stderr"] = open(err, "ab")
    else:
        kwargs["stderr"] = subprocess.DEVNULL

    try:
        p = subprocess.Popen(cmd, **kwargs)
    except Exception as exc:
        log(f"启动失败 {svc['name']}：{type(exc).__name__}: {exc}")
        return False

    log(f"已拉起 {svc['name']}  pid={p.pid}  cmd={' '.join(cmd[1:3])}…")
    return True


def check_all(conf: dict, dry: bool) -> list:
    """返回 [(name, alive_before, alive_after)]。"""
    results = []
    for svc in conf["services"]:
        host, port = svc.get("host", "127.0.0.1"), int(svc["port"])
        alive = port_open(host, port)

        if alive:
            results.append((svc["name"], True, True))
            continue

        if dry:
            log(f"{svc['name']}:{port} 未监听（dry-run，不启动）")
            results.append((svc["name"], False, False))
            continue

        log(f"{svc['name']}:{port} 未监听，准备拉起")
        launch(svc)

        # 给冷启动留时间：推理服务加载模型可能要十几秒
        grace = int(svc.get("startup_grace", 30))
        deadline = time.time() + grace
        ok = False
        while time.time() < deadline:
            time.sleep(2)
            if port_open(host, port):
                ok = True
                break
        log(f"{svc['name']}:{port} " + ("已就绪" if ok else f"{grace}s 内未就绪，放弃本轮"))
        results.append((svc["name"], False, ok))
    return results


def summary(results: list) -> str:
    parts = []
    for name, before, after in results:
        if before:
            parts.append(f"{name}=ok")
        elif after:
            parts.append(f"{name}=restarted")
        else:
            parts.append(f"{name}=DOWN")
    return "  ".join(parts)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="检查一次就退出")
    ap.add_argument("--watch", action="store_true", help="常驻循环")
    ap.add_argument("--dry-run", action="store_true", help="只探测不启动")
    ap.add_argument("--status", action="store_true", help="打印状态")
    a = ap.parse_args()

    if not os.path.exists(CONF):
        log(f"找不到配置 {CONF}")
        return 2

    conf = load_conf()

    if a.status or a.dry_run:
        for svc in conf["services"]:
            ok = port_open(svc.get("host", "127.0.0.1"), int(svc["port"]))
            print(f"{svc['name']:8s} {svc['port']:>6} {'UP' if ok else 'DOWN'}")
        return 0

    if a.watch:
        interval = int(conf.get("check_interval", 60))
        log(f"看门狗启动，间隔 {interval}s，服务 {len(conf['services'])} 个")
        while True:
            try:
                r = check_all(conf, dry=False)
                log("状态：" + summary(r))
            except KeyboardInterrupt:
                log("收到中断，退出")
                return 0
            except Exception as exc:
                log(f"本轮异常：{type(exc).__name__}: {exc}")
            time.sleep(interval)

    r = check_all(conf, dry=False)
    log("状态：" + summary(r))
    return 0 if all(after for _, _, after in r) else 1


if __name__ == "__main__":
    sys.exit(main())
