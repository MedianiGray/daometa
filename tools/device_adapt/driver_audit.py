#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""driver_audit - 显卡与触控板驱动台账检测器（Windows，只读）

用法：
    python driver_audit.py                 # 人读报告
    python driver_audit.py --json          # 机器可读
    python driver_audit.py --json --out adapters.json
    python driver_audit.py --no-vulkan     # 跳过 vulkaninfo

退出码：0 正常；2 关键目标缺失
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile

TIMEOUT = 180


def run_ps(script: str) -> str:
    """把脚本写成 UTF-8 BOM 的 .ps1 再执行，结果由脚本自己落盘，避开控制台编码。"""
    d = tempfile.mkdtemp(prefix="drvaudit_")
    ps1 = os.path.join(d, "probe.ps1")
    out = os.path.join(d, "out.txt")
    body = "$ErrorActionPreference='SilentlyContinue'\r\n" + script.replace("__OUT__", out.replace("\\", "\\\\"))
    with open(ps1, "w", encoding="utf-8-sig", newline="\r\n") as f:
        f.write(body)
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", ps1],
                   capture_output=True, timeout=TIMEOUT)
    try:
        with open(out, "r", encoding="utf-8-sig", errors="replace") as f:
            return f.read()
    except FileNotFoundError:
        return ""
    finally:
        for p in (ps1, out):
            try:
                os.remove(p)
            except OSError:
                pass
        try:
            os.rmdir(d)
        except OSError:
            pass


def collect_drivers() -> list[dict]:
    """一次 CIM 查询拿全部签名驱动，比逐设备取属性快一个数量级。"""
    script = r"""
$rows = @()
Get-CimInstance Win32_PnPSignedDriver | Where-Object {
  $_.DeviceClass -in @('DISPLAY','MOUSE','HIDCLASS') -or $_.DeviceID -match 'SYNA|VEN_1002|VEN_8086'
} | ForEach-Object {
  $rows += [ordered]@{
    name     = $_.DeviceName
    cls      = $_.DeviceClass
    deviceid = $_.DeviceID
    hwid     = $_.HardwareID
    version  = $_.DriverVersion
    date     = "$($_.DriverDate)"
    provider = $_.DriverProviderName
    inf      = $_.InfName
  }
}
$rows | ConvertTo-Json -Depth 4 -Compress | Out-File -FilePath '__OUT__' -Encoding utf8
"""
    raw = run_ps(script).strip()
    if not raw:
        return []
    if raw.startswith("{"):
        obj = json.loads(raw)
        return [obj]
    return json.loads(raw)


def collect_vulkan() -> list[dict]:
    script = r"""
& 'C:\Windows\System32\vulkaninfo.exe' --summary 2>&1 | Out-File -FilePath '__OUT__' -Encoding utf8
"""
    raw = run_ps(script)
    gpus, cur = [], None
    for line in raw.splitlines():
        s = line.strip()
        if s.startswith("GPU") and s.endswith(":"):
            if cur:
                gpus.append(cur)
            cur = {"slot": s[:-1]}
            continue
        if cur is not None and "=" in s:
            k, _, v = s.partition("=")
            k, v = k.strip(), v.strip()
            if k in ("apiVersion", "deviceName", "deviceType", "vendorID", "deviceID", "driverInfo", "driverName"):
                cur[k] = v
    if cur:
        gpus.append(cur)
    return gpus


def collect_touchpad_extra() -> dict:
    script = r"""
$lines = @()
$svc = Get-Service -Name 'SynTP*' | Select-Object -First 1
$lines += "SYNTP_SERVICE=" + $svc.Name
$lines += "SYNTP_STATUS=" + $svc.Status
$lines += "SYNA_DIR=" + (Test-Path 'C:\Program Files\Synaptics')
$lines += "SYNA_DIR86=" + (Test-Path 'C:\Program Files (x86)\Synaptics')
$lines += "PTP_KEY=" + (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\PrecisionTouchPad')
$u = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*' |
     Where-Object { $_.DisplayName -match 'Synaptics|Touchpad' } | Select-Object -First 1
$lines += "SYNA_PKG=" + $u.DisplayName
$lines += "SYNA_VER=" + $u.DisplayVersion
$lines | Out-File -FilePath '__OUT__' -Encoding utf8
"""
    raw = run_ps(script)
    d = {}
    for line in raw.splitlines():
        if "=" in line:
            k, _, v = line.partition("=")
            d[k.strip()] = v.strip()
    return d


def parse_pci(deviceid: str) -> tuple[str, str, str]:
    r"""从 PCI\VEN_xxxx&DEV_yyyy&SUBSYS_zzzz... 里取 vid/did/subsys。"""
    s = (deviceid or "").upper()
    vid = did = subsys = ""
    if not s.startswith("PCI\\"):
        return "", "", ""
    for token in s[4:].split("&"):
        if token.startswith("VEN_"):
            vid = token[4:]
        elif token.startswith("DEV_"):
            did = token[4:]
        elif token.startswith("SUBSYS_"):
            subsys = token[7:]
    return vid, did, subsys


def classify(drivers: list[dict], vulkan: list[dict], tp: dict) -> dict:
    gpus, virtuals, tps, comps = [], [], [], []

    for d in drivers:
        did = d.get("deviceid") or ""
        hwid = d.get("hwid") or ""
        cls = (d.get("cls") or "").upper()
        name = d.get("name") or ""

        if cls == "DISPLAY":
            if did.upper().startswith("ROOT\\"):
                virtuals.append({"name": name, "device_id": did, "provider": d.get("provider")})
                continue
            vid, dev, sub = parse_pci(did)
            gpus.append({
                "name": name,
                "device_id": did,
                "vid": vid, "did": dev, "subsys": sub,
                "driver_version": d.get("version"),
                "driver_date": (d.get("date") or "")[:10],
                "provider": d.get("provider"),
                "inf": d.get("inf"),
            })
            continue

        if "SYNA" in did.upper() or "SYNA" in hwid.upper():
            tps.append({
                "name": name,
                "class": cls,
                "device_id": did,
                "hwid": hwid,
                "driver_version": d.get("version"),
                "provider": d.get("provider"),
                "inf": d.get("inf"),
            })
            continue

        # 芯片组/HID 相关组件
        if any(k in did.upper() for k in ("VEN_8086&DEV_9D", "I2C", "GPIO")):
            comps.append({"name": name, "class": cls, "device_id": did,
                          "driver_version": d.get("version"), "provider": d.get("provider")})

    vk = {}
    for g in vulkan:
        key = f"{(g.get('vendorID') or '').lower().replace('0x','')}:{(g.get('deviceID') or '').lower().replace('0x','')}"
        if key not in ("", ":"):
            vk[key] = g

    for g in gpus:
        g["vulkan"] = vk.get(f"{g['vid'].lower()}:{g['did'].lower()}")

    discrete = any((g.get("vulkan") or {}).get("deviceType", "").endswith("DISCRETE_GPU") for g in gpus)
    ptp = any("UP:000D_U:0005" in (t.get("hwid") or "") for t in tps)
    syn = bool(tp.get("SYNTP_SERVICE")) or tp.get("SYNA_DIR") == "True" or tp.get("SYNA_DIR86") == "True"

    return {
        "machine": {
            "captured_at": __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "host": os.environ.get("COMPUTERNAME", ""),
        },
        "gpus": gpus,
        "virtual_displays": virtuals,
        "touchpads": tps,
        "components": comps,
        "touchpad_env": tp,
        "verdict": {
            "vulkan_device_count": len(vulkan),
            "discrete_gpu_vulkan": discrete,
            "precision_touchpad": ptp,
            "synaptics_suite_installed": syn,
            "multitouch_expected": ptp or syn,
        },
    }


def render(rep: dict) -> str:
    L = []
    v = rep["verdict"]
    L.append("=" * 66)
    L.append(" 驱动台账检测报告")
    L.append("=" * 66)
    L.append(f" 主机 {rep['machine']['host']}  采集 {rep['machine']['captured_at']}")
    L.append("")
    L.append("[显卡]")
    for g in rep["gpus"]:
        vk = g.get("vulkan") or {}
        dt = vk.get("deviceType", "")
        kind = "独显" if dt.endswith("DISCRETE_GPU") else ("核显" if dt.endswith("INTEGRATED_GPU") else "未暴露 Vulkan")
        L.append(f"  - {g['name']}  [{kind}]")
        L.append(f"    PCI    : {g['vid']}:{g['did']}  SUBSYS {g['subsys']}")
        L.append(f"    驱动   : {g['driver_version']}  {g['driver_date']}  {g['provider']}")
        L.append(f"    INF    : {g['inf']}")
        if vk:
            L.append(f"    Vulkan : 可用  api={vk.get('apiVersion')}  driver={vk.get('driverInfo')}")
        else:
            L.append("    Vulkan : 未在这块设备上暴露")
    if rep["virtual_displays"]:
        L.append("  虚拟显示（远程栈，非实体 GPU）：")
        for d in rep["virtual_displays"]:
            L.append(f"    - {d['name']}  [{d['provider']}]")
    L.append("")
    L.append("[触控板与相关组件]")
    for t in rep["touchpads"]:
        L.append(f"  - {t['name']}  ({t['class']})")
        L.append(f"    实例   : {t['device_id']}")
        L.append(f"    驱动   : {t['driver_version']}  {t['provider']}  {t['inf']}")
    for c in rep["components"]:
        L.append(f"  · {c['name']}  {c['driver_version']}  {c['provider']}")
    L.append("")
    L.append("[判定]")
    L.append(f"  Vulkan 物理设备数      : {v['vulkan_device_count']}")
    L.append(f"  独显已被 Vulkan 识别   : {'是' if v['discrete_gpu_vulkan'] else '否'}")
    L.append(f"  精准触控板 PTP         : {'是' if v['precision_touchpad'] else '否'}")
    L.append(f"  Synaptics 套件在位     : {'是' if v['synaptics_suite_installed'] else '否'}")
    L.append(f"  多指手势可用（预期）   : {'是' if v['multitouch_expected'] else '否'}")
    L.append("")
    L.append("[动作]")
    if v["discrete_gpu_vulkan"]:
        L.append("  显卡：Vulkan 通路成立 → 可下 llama.cpp Vulkan 版实测；")
        L.append("        预期 prefill 明显提速，生成阶段受显存带宽限制。")
    else:
        L.append("  显卡：Vulkan 未识别独显 → 放弃该路，走 CPU。")
    if v["multitouch_expected"]:
        L.append("  触控板：组件在位。若手势仍失效，查设置页与 Fn 锁定。")
    else:
        L.append("  触控板：非 PTP 且无 Synaptics 套件 → 多指手势必然不可用；")
        L.append("          需安装联想官方 Synaptics 触控板驱动（含 SynTP 服务）。")
    L.append("=" * 66)
    return "\n".join(L)


def main() -> int:
    if os.name != "nt":
        print("[driver_audit] Windows only")
        return 1
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out", default="")
    ap.add_argument("--no-vulkan", action="store_true")
    a = ap.parse_args()

    drivers = collect_drivers()
    vulkan = [] if a.no_vulkan else collect_vulkan()
    tp = collect_touchpad_extra()
    rep = classify(drivers, vulkan, tp)

    if a.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print(render(rep))

    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(rep, f, ensure_ascii=False, indent=2)
        print(f"\n[已写入] {a.out}")

    v = rep["verdict"]
    return 0 if (rep["gpus"] or rep["touchpads"]) else 2


if __name__ == "__main__":
    sys.exit(main())
