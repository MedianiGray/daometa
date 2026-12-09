#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
memsched.py - on-demand memory governor for the local LLM stack.

Problem
-------
8 GB box. Doubao keeps ~1.8 GB of working set resident even when idle.
infer_server needs 1.8 GB (1.5B) to 4.5 GB (7B). They fight.

Idea
----
Windows keeps a process's recently touched pages in its working set. Pages that
have not been touched are still in RAM (standby list) but are counted against
the process. EmptyWorkingSet() pushes them out of the working set. Nothing is
lost: the owner faults them back in lazily if it ever needs them again.

So: before a model load, sweep the fat-but-idle processes (Doubao, browsers,
editors) and hand their pages to the loader.

Design rule: never touch anything that is (a) a critical system process,
(b) a python process (that is our own stack), or (c) ourselves. Everything else
is fair game, largest first, until the target is met.

Commands
--------
  --status          one line: free / total / level / recommended model
  --json            machine readable snapshot (for the console)
  --plan            what can run right now, with headroom math
  --ensure N        trim until N MB free, or nothing left to trim
  --auto            trim once if below low watermark (cron friendly)
  --smart           PC-Manager-style "intelligent boost": act only when commit
                    is over --on (default 80), only on processes that are not
                    using CPU and not the foreground window, with a cooldown
  --boost           the manual button: warm-up demote + trim + purge standby
  --watch SEC       loop forever, trim on low watermark
  --trim NAME       trim every process whose image name matches NAME
  --list            show candidates + working set, do nothing

Exit codes: 0 ok, 2 target not reached (only for --ensure).
"""

import argparse
import ctypes
import json
import os
import subprocess
import sys
import time
from ctypes import wintypes

# ---------------------------------------------------------------- win32 shims

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_SET_QUOTA = 0x0100
PROCESS_VM_READ = 0x0010

MB = 1024 * 1024


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def meminfo():
    m = MEMORYSTATUSEX()
    m.dwLength = ctypes.sizeof(m)
    kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    # ullTotalPageFile is the commit limit (phys + pagefile), ullAvailPageFile is
    # the remaining commit charge. "Can another process start" is answered here,
    # not by free physical RAM -- that number is always low because Windows uses
    # the rest as standby cache.
    commit_total = m.ullTotalPageFile or 1
    commit_pct = round(100.0 * (commit_total - m.ullAvailPageFile) / commit_total)
    return {
        "total_mb": round(m.ullTotalPhys / MB),
        "free_mb": round(m.ullAvailPhys / MB),
        "load_pct": m.dwMemoryLoad,
        # dwMemoryLoad is physical occupancy, which is what decides whether the
        # compositor still has room for a frame. On 8 GB this is the number the
        # user actually feels: above ~70% the UI starts stuttering even though
        # commit is nowhere near its limit.
        "phys_pct": m.dwMemoryLoad,
        "commit_pct": commit_pct,
    }


def enum_pids():
    arr = (wintypes.DWORD * 8192)()
    needed = wintypes.DWORD()
    psapi.EnumProcesses(ctypes.byref(arr), ctypes.sizeof(arr), ctypes.byref(needed))
    n = needed.value // ctypes.sizeof(wintypes.DWORD)
    return [arr[i] for i in range(n)]


def image_name(pid):
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return None
    buf = ctypes.create_unicode_buffer(1024)
    size = wintypes.DWORD(1024)
    ok = kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size))
    kernel32.CloseHandle(h)
    return os.path.basename(buf.value) if ok else None


def working_set(pid):
    h = kernel32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid)
    if not h:
        return 0
    pmc = PROCESS_MEMORY_COUNTERS()
    pmc.cb = ctypes.sizeof(pmc)
    ok = psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb)
    kernel32.CloseHandle(h)
    return pmc.WorkingSetSize if ok else 0


def trim(pid):
    h = kernel32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_QUERY_INFORMATION, False, pid)
    if not h:
        return False
    ok = psapi.EmptyWorkingSet(h)
    kernel32.CloseHandle(h)
    return bool(ok)


# ------------------------------------------------- what PC Manager adds: patience
#
# PC Manager's "intelligent boost" does not sweep on a timer. It waits for the
# machine to actually be under commit pressure, and even then it skips the process
# you are looking at. Both halves matter: a blind 5-minute timer turns hot pages
# into cold ones (they come back as disk reads), and trimming the foreground app
# is exactly the lag the user blames on the cleaner.
#
# So: sample CPU time over a short window, and treat "spent CPU recently" as
# "leave alone". GetForegroundWindow covers the rest.

class FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wintypes.DWORD),
                ("dwHighDateTime", wintypes.DWORD)]


kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE, ctypes.POINTER(FILETIME),
                                     ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME),
                                     ctypes.POINTER(FILETIME)]

user32 = ctypes.WinDLL("user32", use_last_error=True)


def cpu_seconds(pid):
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return None
    try:
        c, e, k, u = FILETIME(), FILETIME(), FILETIME(), FILETIME()
        if not kernel32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e),
                                        ctypes.byref(k), ctypes.byref(u)):
            return None
        ticks = ((k.dwHighDateTime << 32) | k.dwLowDateTime) + \
                ((u.dwHighDateTime << 32) | u.dwLowDateTime)
        return ticks / 10_000_000.0
    finally:
        kernel32.CloseHandle(h)


def is_active(pid, window=0.25, threshold=0.03):
    """True when this process did real work inside `window` seconds."""
    a = cpu_seconds(pid)
    if a is None:
        return True          # cannot read it -> assume it matters
    time.sleep(window)
    b = cpu_seconds(pid)
    if b is None:
        return True
    return (b - a) > threshold


def foreground_pid():
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return 0
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


# --------------------------------------------------- the part PC Manager hides
#
# Microsoft PC Manager's "boost" is not magic. Its Microsoft.WIC.PCManager.Utilities
# plugin calls exactly four things, and so do we now:
#
#   1. EmptyWorkingSet / SetProcessWorkingSetSize   -> push working sets out
#   2. NtSetSystemInformation(SystemMemoryListInformation, MemoryPurgeStandbyList)
#   3. SetSystemFileCacheSize(SystemFileCacheInformation)   -> shrink file cache
#   4. SetProcessInformation(ProcessMemoryPriority)  -> demote idle processes
#
# (1) alone is what this script used to do, and it bounces back: the owner faults
# its pages in again within seconds. (4) is what stops the bounce -- the kernel
# now knows those pages are the first to go. (2) is what actually returns physical
# RAM to the free list, because standby pages are clean but still resident.
#
# (3) needs SeIncreaseQuotaPrivilege and resizes a global; it fights the OS file
# cache and is left out on purpose. (2) needs SeProfileSingleProcessPrivilege,
# which a normal user token does not hold -- so a scheduled task running as SYSTEM
# is the right host for the deep pass.

ntdll = ctypes.WinDLL("ntdll", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

PROCESS_SET_INFORMATION = 0x0200
TOKEN_ADJUST_PRIVILEGES = 0x0020
TOKEN_QUERY = 0x0008
SE_PRIVILEGE_ENABLED = 0x00000002

SE_PROFILE_SINGLE_PROCESS = "SeProfileSingleProcessPrivilege"
SE_INCREASE_QUOTA = "SeIncreaseQuotaPrivilege"

SystemMemoryListInformation = 80
MemoryEmptyWorkingSets = 2
MemoryFlushModifiedList = 3
MemoryPurgeStandbyList = 4
MemoryPurgeLowPriorityStandbyList = 5

ProcessMemoryPriority = 0
MEMORY_PRIORITY_VERY_LOW = 1
MEMORY_PRIORITY_LOW = 2
MEMORY_PRIORITY_MEDIUM = 3
MEMORY_PRIORITY_NORMAL = 5

ntdll.NtSetSystemInformation.restype = ctypes.c_long
ntdll.NtSetSystemInformation.argtypes = [wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG]


class LUID(ctypes.Structure):
    _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]


class LUID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Luid", LUID), ("Attributes", wintypes.DWORD)]


class TOKEN_PRIVILEGES(ctypes.Structure):
    _fields_ = [("PrivilegeCount", wintypes.DWORD),
                ("Privileges", LUID_AND_ATTRIBUTES * 1)]


class MEMORY_PRIORITY_INFORMATION(ctypes.Structure):
    _fields_ = [("MemoryPriority", wintypes.ULONG)]


ERROR_SUCCESS = 0
ERROR_NOT_ALL_ASSIGNED = 1300  # token simply does not hold the privilege

# Declare the signatures: without argtypes ctypes passes a Python str as
# char*, and the BOOL returns come back as signed ints.
advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
advapi32.OpenProcessToken.restype = wintypes.BOOL
advapi32.LookupPrivilegeValueW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.POINTER(LUID)]
advapi32.LookupPrivilegeValueW.restype = wintypes.BOOL
advapi32.AdjustTokenPrivileges.argtypes = [wintypes.HANDLE, wintypes.BOOL,
                                            ctypes.POINTER(TOKEN_PRIVILEGES), wintypes.DWORD,
                                            ctypes.c_void_p, ctypes.c_void_p]
advapi32.AdjustTokenPrivileges.restype = wintypes.BOOL


def enable_privilege(name):
    """Turn a token privilege on. Returns (ok, win32_error).

    1300 means the token does not hold this privilege at all (a filtered or
    non-admin token); 0 means it is enabled now. Anything else is a real error.
    """
    h = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(),
                                     TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY,
                                     ctypes.byref(h)):
        return False, ctypes.get_last_error()
    try:
        luid = LUID()
        if not advapi32.LookupPrivilegeValueW(None, name, ctypes.byref(luid)):
            return False, ctypes.get_last_error()
        tp = TOKEN_PRIVILEGES()
        tp.PrivilegeCount = 1
        tp.Privileges[0].Luid = luid
        tp.Privileges[0].Attributes = SE_PRIVILEGE_ENABLED
        # AdjustTokenPrivileges does NOT clear the thread's last error when it
        # succeeds, so reading it without resetting first just returns whatever
        # the previous call left behind -- that stale code used to be reported
        # as "no privilege" even for a SYSTEM token. Reset, then ask.
        kernel32.SetLastError(ERROR_SUCCESS)
        if not advapi32.AdjustTokenPrivileges(h, False, ctypes.byref(tp), 0, None, None):
            return False, ctypes.get_last_error()
        # Success with ERROR_NOT_ALL_ASSIGNED means "accepted, but not granted".
        err = ctypes.get_last_error()
        return (err == ERROR_SUCCESS), err
    finally:
        kernel32.CloseHandle(h)


def purge_standby(mode=MemoryPurgeStandbyList):
    """Push the standby list back to the free list.

    Returns 0 on success, -1 if the token does not hold the privilege,
    -2 if enabling it failed for another reason, else the raw NTSTATUS.
    """
    ok, err = enable_privilege(SE_PROFILE_SINGLE_PROCESS)
    if not ok:
        return -1 if err == ERROR_NOT_ALL_ASSIGNED else -2
    cmd = ctypes.c_int(mode)
    st = ntdll.NtSetSystemInformation(SystemMemoryListInformation,
                                      ctypes.byref(cmd), ctypes.sizeof(cmd))
    st &= 0xFFFFFFFF
    return 0 if st == 0 else st


def set_mem_priority(pid, priority=MEMORY_PRIORITY_VERY_LOW):
    """Tell the kernel this process's pages are the first it should evict."""
    h = kernel32.OpenProcess(PROCESS_SET_INFORMATION | PROCESS_QUERY_LIMITED_INFORMATION,
                             False, pid)
    if not h:
        return False
    try:
        mpi = MEMORY_PRIORITY_INFORMATION(priority)
        return bool(kernel32.SetProcessInformation(h, ProcessMemoryPriority,
                                                   ctypes.byref(mpi), ctypes.sizeof(mpi)))
    finally:
        kernel32.CloseHandle(h)


# ---------------------------------------------------------------- policy

# Never trim: touching these causes hangs, flicker or self-injury.
SYSTEM_SAFE = {
    "system", "registry", "memory compression", "smss.exe", "csrss.exe",
    "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe", "dwm.exe",
    "explorer.exe", "svchost.exe", "audiodg.exe", "fontdrvhost.exe",
    "ctfmon.exe", "sihost.exe", "taskhostw.exe", "searchhost.exe",
    "startmenuexperiencehost.exe", "shellexperiencehost.exe", "runtimebroker.exe",
    "securityhealthservice.exe", "spoolsv.exe", "msmpeng.exe",
}

# Our own stack -- trimming these throws away the model weights we just loaded.
OWN_STACK = {"infer_server", "hubrouter", "tokenhub_queue"}

# Fat but idle. Big win, low cost.
TRIM_TARGETS = {
    "doubao.exe", "doubao", "msedge.exe", "chrome.exe", "firefox.exe",
    "code.exe", "devenv.exe", "winword.exe", "excel.exe", "powerpnt.exe",
    "wps.exe", "et.exe", "wpp.exe", "typora.exe", "obsidian.exe",
    "wechat.exe", "weixin.exe", "qq.exe", "dingtalk.exe", "feishu.exe",
    "lark.exe", "potplayermini64.exe", "vlc.exe", "spotify.exe",
    "360se.exe", "qqbrowser.exe", "sogouexplorer.exe",
    "photoshop.exe", "illustrator.exe", "premiere pro.exe",
    "jupyter-notebook.exe", "node.exe", "java.exe",
}

# Memory needed by each model, weights + KV at ctx 2048 + slack.
MODEL_NEED = {
    "1.5B-q4": 2100,
    "3B-q4": 3400,
    "7B-q3": 4100,
    "7B-q4": 5000,
}


def level_of(free_mb):
    if free_mb >= 4200:
        return "L0", "7B-q4 可试"
    if free_mb >= 2600:
        return "L1", "3B 舒适 / 7B-q3 可试"
    if free_mb >= 1600:
        return "L2", "3B 贴边 / 1.5B 舒适"
    return "L3", "只能 1.5B"


def trim_ok(name):
    if not name:
        return False
    low = name.lower()
    if low in SYSTEM_SAFE:
        return False
    if low in TRIM_TARGETS:
        return True
    # python/node are our stack or someone's notebook -- leave alone
    if low.startswith("python"):
        return False
    return False


def scan():
    me = os.getpid()
    out = []
    for pid in enum_pids():
        if pid == me or pid in (0, 4):
            continue
        name = image_name(pid)
        if not name:
            continue
        ws = working_set(pid)
        if ws < 8 * MB:
            continue
        out.append({"pid": pid, "name": name, "ws_mb": round(ws / MB, 1),
                    "trim": trim_ok(name)})
    out.sort(key=lambda x: -x["ws_mb"])
    return out


def do_sweep(verbose=False):
    before = meminfo()["free_mb"]
    hit = []
    for p in scan():
        if not p["trim"]:
            continue
        if trim(p["pid"]):
            hit.append(p["name"])
            if verbose:
                print("  trim %-28s pid=%-6d ws=%6.1f MB" % (p["name"], p["pid"], p["ws_mb"]))
            time.sleep(0.02)
    time.sleep(0.5)
    after = meminfo()["free_mb"]
    return before, after, hit


def do_deep(verbose=True):
    """Full pass, in the same order PC Manager does it.

    1. demote every idle fat process to MEMORY_PRIORITY_VERY_LOW
    2. sweep their working sets out
    3. purge the standby list  (this is the step that returns real RAM)
    4. sweep once more, since the purge usually exposes pages still held
    """
    m0 = meminfo()["free_mb"]

    demoted = 0
    for p in scan():
        if p["trim"] and set_mem_priority(p["pid"], MEMORY_PRIORITY_VERY_LOW):
            demoted += 1

    b1, a1, hit1 = do_sweep(verbose=verbose)
    st = purge_standby()
    time.sleep(0.6)
    b2, a2, hit2 = do_sweep(verbose=verbose)

    after = meminfo()["free_mb"]
    report = {
        "free_before": m0,
        "free_after": after,
        "gain": after - m0,
        "demoted": demoted,
        "trim1_gain": a1 - b1,
        "trim2_gain": a2 - b2,
        "purge_status": st,
        "procs": len(hit1) + len(hit2),
    }
    if verbose:
        if st == 0:
            pstat = "ok"
        elif st == -1:
            pstat = "no-privilege"
        elif st == -2:
            pstat = "adjust-fail"
        else:
            pstat = hex(st)
        print("deep: %d -> %d MB (+%d)  demoted=%d trimmed=%d purge=%s"
              % (m0, after, report["gain"], demoted, report["procs"], pstat))
    return report


def ensure(target_mb, rounds=3, verbose=True, deep=True):
    best = meminfo()["free_mb"]
    if best >= target_mb:
        if verbose:
            print("already ok: free=%d MB >= target=%d MB" % (best, target_mb))
        return True, best
    for r in range(1, rounds + 1):
        before = meminfo()["free_mb"]
        if before >= target_mb:
            return True, before
        if verbose:
            print("[round %d] free=%d MB, target=%d MB" % (r, before, target_mb))
        b, a, hit = do_sweep(verbose=verbose)
        best = a
        if verbose:
            print("[round %d] %d -> %d MB  (%d procs trimmed)" % (r, b, a, len(hit)))
        if best >= target_mb:
            return True, best
        if a <= before + 20:
            # Cheap trim saturated: the pages we pushed out came straight back.
            # Escalate once to the full recipe (demote + purge standby), which
            # changes what the kernel is allowed to keep, not just what it holds.
            if deep and r == 1:
                if verbose:
                    print("[escalate] cheap trim saturated -> deep pass")
                rep = do_deep(verbose=verbose)
                best = rep["free_after"]
                if best >= target_mb:
                    return True, best
                continue
            if verbose:
                print("[stop] no net gain this round, further trimming is counter-productive")
            break
        time.sleep(0.8)
    return best >= target_mb, best


# ---------------------------------------------------------------- model swap

INFER_PORT = 11434
INFER_SCRIPT = r"I:\AI\tokenhub\infer_server.py"
INFER_LOG = r"I:\AI\logs\infer-11434.log"

# tag -> (weights path, budget MB). Budget = weights + KV(ctx2048) + runtime slack.
# 1.5b 留在 SSD（C:）：它是常驻热模型，冷启动快慢直接体现在壳里第一条回答上。
# 3b 指 I 盘：2026-12-07 核对 SHA256 与 C 盘那份完全相同，删掉 C 盘的重复份省 2007 MB；
# 该档要 3300 MB 才起（当前 free ≈ 2.9 GB），本来就起不来，搬去 HDD 不影响现有行为。
MODELS = {
    "1.5b": (r"C:\AI\models\qwen2.5-1.5b-instruct-q4_k_m.gguf", 2100),
    "3b": (r"I:\AI\models\qwen2.5-3b-instruct-q4_k_m.gguf", 3300),
    "7b": (r"I:\AI\models\qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf", 5200),
}


def port_pid(port):
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"],
                             capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return None
    for line in out.splitlines():
        if (":%d" % port) in line and "LISTEN" in line.upper():
            parts = line.split()
            if parts and parts[-1].isdigit():
                return int(parts[-1])
    return None


def stop_pid(pid):
    subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
    for _ in range(24):
        time.sleep(0.25)
        if port_pid(INFER_PORT) is None:
            return True
    return False


def start_infer(model_path, threads=8, ctx=2048):
    f = open(INFER_LOG, "ab")
    p = subprocess.Popen(
        [sys.executable, INFER_SCRIPT, "--model", model_path,
         "--port", str(INFER_PORT), "--threads", str(threads), "--ctx", str(ctx)],
        stdout=f, stderr=f, creationflags=0x00000008,
    )
    return p.pid


def wait_healthy(timeout=300):
    import urllib.request
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/v1/models" % INFER_PORT, timeout=3) as r:
                if r.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(2)
    return False


def cmd_swap(tag):
    if tag not in MODELS:
        print("unknown tag; choose: " + ", ".join(MODELS))
        return 2
    path, need = MODELS[tag]
    if not os.path.exists(path):
        print("missing model file: " + path)
        return 2

    print("swap -> %s  (%s)" % (tag, os.path.basename(path)))
    print("  step 1: unload current model on :%d" % INFER_PORT)
    pid = port_pid(INFER_PORT)
    if pid:
        print("    stop pid=%d ..." % pid)
        stop_pid(pid)
        print("    port released: %s" % (port_pid(INFER_PORT) is None))
    else:
        print("    nothing listening, skip")

    print("  step 2: free memory (need %d MB)" % need)
    ok, got = ensure(need, rounds=3, verbose=True)
    print("    free=%d MB  %s" % (got, "OK" if ok else "SHORT (will try anyway)"))

    print("  step 3: load %s" % tag)
    newpid = start_infer(path)
    print("    pid=%d, waiting for /v1/models ..." % newpid)
    if wait_healthy():
        print("  RESULT OK  model=%s pid=%d" % (tag, newpid))
        return 0

    print("  RESULT FAIL  %s did not become healthy in 300s" % tag)
    print("  rolling back to 1.5b")
    stop_pid(newpid)
    time.sleep(2)
    rb = start_infer(MODELS["1.5b"][0])
    if wait_healthy(180):
        print("  rollback OK pid=%d" % rb)
    else:
        print("  rollback FAILED -- run watchdog.py --once")
    return 2



# ---------------------------------------------------------------- commands

def cmd_status():
    m = meminfo()
    lv, hint = level_of(m["free_mb"])
    print("phys=%d%% free=%d MB / total=%d MB level=%s -> %s"
          % (m["phys_pct"], m["free_mb"], m["total_mb"], lv, hint))
    print("commit=%d%%" % m["commit_pct"])


def cmd_json():
    m = meminfo()
    lv, hint = level_of(m["free_mb"])
    procs = [p for p in scan() if p["trim"]]
    reclaim = round(sum(p["ws_mb"] for p in procs) * 0.55, 0)
    print(json.dumps({
        "total_mb": m["total_mb"],
        "free_mb": m["free_mb"],
        "load_pct": m["load_pct"],
        "level": lv,
        "hint": hint,
        "reclaimable_mb": reclaim,
        "candidates": procs[:8],
        "models": MODEL_NEED,
    }, ensure_ascii=False))


def cmd_plan():
    m = meminfo()
    free = m["free_mb"]
    procs = [p for p in scan() if p["trim"]]
    reclaim = sum(p["ws_mb"] for p in procs) * 0.55
    print("now: free=%d MB  可回收≈%d MB  合计≈%d MB" % (free, reclaim, free + reclaim))
    print("")
    for name, need in sorted(MODEL_NEED.items(), key=lambda x: x[1]):
        ok_now = free >= need
        ok_after = (free + reclaim) >= need
        mark = "可以" if ok_now else ("腾一下可以" if ok_after else "不行")
        print("  %-9s 需要 %5d MB   %s" % (name, need, mark))


def cmd_list():
    for p in scan():
        flag = "TRIM" if p["trim"] else "keep"
        print("  %-4s %-30s pid=%-6d %7.1f MB" % (flag, p["name"], p["pid"], p["ws_mb"]))


def cmd_trim(name):
    n = 0
    for p in scan():
        if p["name"].lower() == name.lower() or name.lower() in p["name"].lower():
            if trim(p["pid"]):
                print("trimmed %s pid=%d ws=%.1f MB" % (p["name"], p["pid"], p["ws_mb"]))
                n += 1
    print("done, %d process(es)" % n)


def cmd_auto(low=1500):
    m = meminfo()
    if m["free_mb"] >= low:
        print("skip: free=%d MB >= %d" % (m["free_mb"], low))
        return 0
    # Deep pass is expensive (purges file cache, costs a disk re-read later),
    # so it only fires when we are genuinely squeezed, not merely below watermark.
    if m["free_mb"] < low * 0.7:
        rep = do_deep(verbose=False)
        print("deep: %d -> %d MB (+%d) demoted=%d purge=%s"
              % (rep["free_before"], rep["free_after"], rep["gain"],
                 rep["demoted"], "ok" if rep["purge_status"] == 0 else rep["purge_status"]))
        return 0
    b, a, hit = do_sweep(verbose=False)
    print("trim: %d -> %d MB (+%d) over %d procs" % (b, a, a - b, len(hit)))
    return 0


def cmd_watch(sec, low=1500):
    print("watching every %ds, low watermark %d MB" % (sec, low))
    while True:
        try:
            m = meminfo()
            if m["free_mb"] < low:
                b, a, hit = do_sweep()
                print("[%s] %d -> %d MB (+%d)" % (time.strftime("%H:%M:%S"), b, a, a - b))
            time.sleep(sec)
        except KeyboardInterrupt:
            return 0


# ------------------------------------------------------- intelligent boost

SMART_STATE = r"I:\AI\logs\mem_smart_state.json"


def _read_state():
    try:
        with open(SMART_STATE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _write_state(d):
    try:
        os.makedirs(os.path.dirname(SMART_STATE), exist_ok=True)
        with open(SMART_STATE, "w", encoding="utf-8") as f:
            json.dump(d, f)
    except Exception:
        pass


# Physical-pressure work. The 8 GB machine does not run out of commit first -- it
# runs out of *physical* frames, and then the compositor has nothing left to draw
# the cursor with. So the new闸 is phys_pct: below target, leave everything alone;
# above it, walk the biggest idle working sets back into the pagefile (very-low
# memory priority first, so the kernel prefers them when it needs frames back).
#
# Never touched here: system processes, our own stack, and interpreters -- trimming
# python/node mid-run is a disk read storm, not a win.
PAGE_LOCK = {"python.exe", "python3.exe", "python3.12.exe", "pythonw.exe",
             "node.exe", "pip_main.exe", "memsched.exe",
             "powershell.exe", "pwsh.exe", "cmd.exe", "conhost.exe", "wsl.exe"}


def paged_ok(name, min_ws_mb=40):
    if not name:
        return False
    low = name.lower()
    if low in SYSTEM_SAFE or low in OWN_STACK or low in PAGE_LOCK:
        return False
    if low.startswith("python") or low.startswith("node"):
        return False
    return True


def paged_out(target_pct=60, min_ws_mb=40, rounds=8, batch=4, verbose=True):
    """Push idle background working sets to the pagefile until phys <= target."""
    before = meminfo()
    moved = []
    for _ in range(rounds):
        m = meminfo()
        if m["phys_pct"] <= target_pct:
            break
        fg = foreground_pid()
        cands = []
        for p in scan():
            if p["ws_mb"] < min_ws_mb or p["pid"] == fg:
                continue
            if not paged_ok(p["name"], min_ws_mb):
                continue
            if is_active(p["pid"]):
                continue
            cands.append(p)
        if not cands:
            break
        cands.sort(key=lambda x: -x["ws_mb"])
        for p in cands[:batch]:
            set_mem_priority(p["pid"], MEMORY_PRIORITY_VERY_LOW)
            if trim(p["pid"]):
                moved.append("%s(%.0f)" % (p["name"], p["ws_mb"]))
                if verbose:
                    print("  pageout %-24s pid=%-6d ws=%5.0f MB" % (p["name"], p["pid"], p["ws_mb"]))
        time.sleep(0.6)
    after = meminfo()
    if verbose:
        print("[%s] pageout: phys=%d%%->%d%% free=%d->%dMB moved=%d%s"
              % (time.strftime("%H:%M:%S"), before["phys_pct"], after["phys_pct"],
                 before["free_mb"], after["free_mb"], len(moved),
                 ("  " + ", ".join(moved[:8])) if moved else ""))
    return before, after, moved


def growth_trim(grow_mb=40, cap=240):
    """Catch the leak-shaped ones: same pid, bigger working set than last sample,
    still idle. Those are the "不断增多" background processes -- demote and trim
    them so they live in the pagefile instead of eating frames."""
    st = _read_state()
    prev = st.get("ws", {}) or {}
    now, hit = {}, []
    fg = foreground_pid()
    for p in scan():
        key = str(p["pid"])
        now[key] = p["ws_mb"]
        old = prev.get(key)
        if old is None or p["ws_mb"] < 60:
            continue
        if p["ws_mb"] - old < grow_mb:
            continue
        if p["pid"] == fg or not paged_ok(p["name"]):
            continue
        if is_active(p["pid"]):
            continue
        set_mem_priority(p["pid"], MEMORY_PRIORITY_VERY_LOW)
        if trim(p["pid"]):
            hit.append("%s(+%.0f)" % (p["name"], p["ws_mb"] - old))
    st = _read_state()
    st["ws"] = dict(sorted(now.items(), key=lambda kv: -kv[1])[:cap])
    _write_state(st)
    if hit:
        print("[%s] growth-trim: %s" % (time.strftime("%H:%M:%S"), ", ".join(hit[:8])))
    return hit


def cmd_smart(on=85, low=400, interval=180, phys=65, target=None, verbose=True):
    """Act only under real pressure, only on what is not being used.

    Two gates now, because two different failures look similar from the inside:

    * phys_pct  -- physical frames are gone, the UI drops frames. This is the
                   one that actually hurts on 8 GB, and it fires far earlier
                   than commit does.
    * commit    -- genuinely no room to commit; only then is purging the
                   standby list worth it.

    The remedy for the first is not "free RAM" but paging the growth out: demote
    idle fat processes to very-low memory priority and trim their working sets,
    in biggest-first order, stopping as soon as the target is met. The cooldown
    stays -- one action per `interval`, so a stuck watermark cannot become a loop.
    """
    now = time.time()
    st = _read_state()
    last = float(st.get("ts", 0) or 0)
    m = meminfo()

    if now - last < interval:
        print("smart: cooldown %ds (last %s)" % (
            int(interval - (now - last)),
            time.strftime("%H:%M:%S", time.localtime(last)) if last else "-"))
        return 0

    tp = target if target else max(phys - 5, 45)
    quiet = m["phys_pct"] <= phys and m["commit_pct"] <= on and m["free_mb"] >= low
    if quiet:
        print("smart: skip phys=%d%% commit=%d%% free=%dMB (gates phys%d/commit%d/free%dMB)"
              % (m["phys_pct"], m["commit_pct"], m["free_mb"], phys, on, low))
        growth_trim()
        return 0

    before = m
    moved = []
    if m["phys_pct"] > phys:
        _, _, moved = paged_out(tp, verbose=verbose)

    # Commit-side work, unchanged in spirit: only when commit itself is short.
    m2 = meminfo()
    hit = 0
    if m2["commit_pct"] > on or m2["free_mb"] < low:
        fg = foreground_pid()
        skipped = 0
        for p in scan():
            if not p["trim"] or p["pid"] == fg:
                skipped += 1
                continue
            if is_active(p["pid"]):
                skipped += 1
                continue
            if trim(p["pid"]):
                hit += 1
        time.sleep(0.5)

    after = meminfo()
    purge_note = ""
    if after["free_mb"] < low and after["commit_pct"] > 92:
        st2 = purge_standby()
        purge_note = " purge=%s" % ("ok" if st2 == 0 else st2)
        time.sleep(0.4)
        after = meminfo()

    growth_trim()
    print("[%s] smart: phys=%d%%->%d%% commit=%d%% free=%d->%dMB (+%d) paged=%d trimmed=%d%s"
          % (time.strftime("%H:%M:%S"), before["phys_pct"], after["phys_pct"],
             after["commit_pct"], before["free_mb"], after["free_mb"],
             after["free_mb"] - before["free_mb"], len(moved), hit, purge_note))
    st = _read_state()
    st.update({"ts": now, "phys_pct": after["phys_pct"],
               "commit_pct": after["commit_pct"],
               "gain": after["free_mb"] - before["free_mb"]})
    _write_state(st)
    return 0


def cmd_boost():
    """The desktop button: full PC-Manager recipe, one pass, then report."""
    m = meminfo()
    print("[%s] boost start: commit=%d%% free=%dMB"
          % (time.strftime("%H:%M:%S"), m["commit_pct"], m["free_mb"]))
    return do_deep(verbose=True) and 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--ensure", type=int, metavar="MB")
    ap.add_argument("--auto", action="store_true")
    ap.add_argument("--smart", action="store_true", help="gated, idle-only trim (PC-Manager style)")
    ap.add_argument("--boost", action="store_true", help="full recipe once: demote + trim + purge")
    ap.add_argument("--on", type=int, default=85, help="commit%% gate for --smart")
    ap.add_argument("--interval", type=int, default=180, help="cooldown seconds for --smart")
    ap.add_argument("--phys", type=int, default=65,
                    help="physical%% gate for --smart: above this, page out idle working sets")
    ap.add_argument("--target", type=int, default=None,
                    help="physical%% to page down to (default: phys-5)")
    ap.add_argument("--pageout", action="store_true",
                    help="page out idle background working sets to --target, once")
    ap.add_argument("--growth", action="store_true",
                    help="trim only the processes that grew since the last sample")
    ap.add_argument("--watch", type=int, metavar="SEC")
    ap.add_argument("--trim", metavar="NAME")
    ap.add_argument("--swap", metavar="TAG", help="1.5b | 3b | 7b")
    ap.add_argument("--purge", action="store_true", help="purge standby list only")
    ap.add_argument("--prio", action="store_true", help="demote idle processes' memory priority")
    ap.add_argument("--deep", action="store_true", help="prio + trim + purge standby")
    ap.add_argument("--low", type=int, default=1500)
    a = ap.parse_args()

    if a.swap:
        return cmd_swap(a.swap.lower())
    if a.status:
        cmd_status()
    elif a.json:
        cmd_json()
    elif a.plan:
        cmd_plan()
    elif a.list:
        cmd_list()
    elif a.purge:
        st = purge_standby()
        m = meminfo()
        if st == 0:
            print("purge=ok free=%d MB" % m["free_mb"])
        elif st == -1:
            print("purge=no-privilege (token lacks SeProfileSingleProcessPrivilege; run as SYSTEM)")
        elif st == -2:
            print("purge=adjust-fail free=%d MB" % m["free_mb"])
        else:
            print("purge=fail status=0x%X free=%d MB" % (st, m["free_mb"]))
    elif a.prio:
        n = 0
        for p in scan():
            if p["trim"] and set_mem_priority(p["pid"], MEMORY_PRIORITY_VERY_LOW):
                n += 1
        print("demoted %d process(es) to MEMORY_PRIORITY_VERY_LOW" % n)
    elif a.deep:
        do_deep(verbose=True)
    elif a.ensure is not None:
        ok, got = ensure(a.ensure)
        print("RESULT %s free=%d" % ("OK" if ok else "SHORT", got))
        return 0 if ok else 2
    elif a.auto:
        return cmd_auto(a.low)
    elif a.smart:
        return cmd_smart(a.on, a.low, a.interval, a.phys, a.target)
    elif a.pageout:
        paged_out(a.target if a.target else max(a.phys - 5, 45))
        growth_trim()
        return 0
    elif a.growth:
        growth_trim()
        return 0
    elif a.boost:
        return cmd_boost()
    elif a.watch is not None:
        return cmd_watch(a.watch, a.low)
    elif a.trim:
        cmd_trim(a.trim)
    else:
        ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
