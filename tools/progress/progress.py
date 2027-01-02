#!/usr/bin/env python3
# RULES v1.9.1
# -*- coding: utf-8 -*-
"""progress.py —— 推进态：把「做到哪一步、下一步是什么、卡在哪」从散文变成可校验的状态。

为什么要有它：里程碑登记册（docs/70）记的是「产出过的核心文件」，TASKS.md 记的是
「每天干了什么」，HANDOFF.md 记的是「换了客户端怎么接上」。这三样都是**回头看**的。
缺的是**往前推**的那一份：当前阶段是什么、哪几件正在做、每件卡在哪、下一件是什么。
散文写这一份，三天后就和事实脱节；所以写成一份机器可读的 state.json + 九条断言。

用法（零依赖，Windows / Linux 同一份）：
    python3 tools/progress/progress.py --sync            # 从 TASKS.md/docs/70/git 生成本周 state
    python3 tools/progress/progress.py --show            # 三段复述，给人和 agent 看
    python3 tools/progress/progress.py --step "说明" --evidence 路径   # 追加一条推进记录
    python3 tools/progress/progress.py --verify          # 九条断言，退出码 0/1

退出码：0 全过；1 有失败项。任何一条 FAIL 都别当成偶发。
"""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import date, datetime

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
STATE_DIR = os.path.join(ROOT, "tools", "progress")
STATE = os.path.join(STATE_DIR, "state.json")
LOG = os.path.join(STATE_DIR, "progress.jsonl")
TASKS = os.path.join(ROOT, "TASKS.md")
REGISTRY = os.path.join(ROOT, "docs", "70-里程碑核心文件登记册.md")
HANDOFF = os.path.join(ROOT, "HANDOFF.md")

OK = "  [PASS] "
BAD = "  [FAIL] "
fails = []


def ok(msg):
    print(OK + msg)


def bad(msg):
    fails.append(msg)
    print(BAD + msg)


def read(p):
    with open(p, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def today():
    return date.today().isoformat()


def git_head():
    try:
        out = subprocess.run(["git", "-C", ROOT, "rev-parse", "--short", "HEAD"],
                             capture_output=True, text=True, timeout=20)
        return out.stdout.strip() or "unknown"
    except Exception:
        return "unknown"


# ---------- 解析 TASKS.md ----------

ENTRY = re.compile(r"^- \[(进行|等额度|完成|挂起)\]\s*(.+)$")


def parse_tasks(text):
    """返回 (最新日期, [(状态, 标题, 层级, 卡点)])，只取最新一段。"""
    cur_date = None
    latest = None
    items = []
    for line in text.splitlines():
        m = re.match(r"^##\s+(\d{4}-\d{2}-\d{2})\s*$", line)
        if m:
            if latest is not None:
                break
            cur_date = m.group(1)
            latest = cur_date
            continue
        if latest is None:
            continue
        m = ENTRY.match(line.strip())
        if m:
            status, rest = m.group(1), m.group(2)
            layer = ""
            lm = re.search(r"\bL[0-3]\b", rest)
            if lm:
                layer = lm.group(0)
            blocker = ""
            # 「卡点：」「卡点不变：」「卡点(3)：」都算写清了——要卡的是「没写」
            bm = re.search(r"卡点[^：:]{0,8}[：:]\s*(.+)$", rest)
            if bm:
                blocker = bm.group(1).strip()
            title = re.split(r"\s+[—→]\s+| — ", rest)[0].strip()
            items.append({"status": status, "title": title[:60],
                          "layer": layer, "blocker": blocker})
    return latest, items


def max_milestone(text):
    nums = [int(x) for x in re.findall(r"M-(\d{3})", text)]
    return max(nums) if nums else 0


# ---------- state 读写 ----------

def load_state():
    if not os.path.exists(STATE):
        return None
    with open(STATE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_state(st):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, STATE)


def append_log(rec):
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


# ---------- 命令 ----------

def cmd_sync(_a):
    st = load_state() or {}
    tdate, items = parse_tasks(read(TASKS)) if os.path.exists(TASKS) else (None, [])
    acting = [x for x in items if x["status"] in ("进行", "等额度")]
    blocked = [x for x in items if x["status"] == "挂起"]
    st.update({
        "schema": 1,
        "updated": today(),
        "head": git_head(),
        "tasks_date": tdate or st.get("tasks_date"),
        "milestone_max": "M-%03d" % max_milestone(read(REGISTRY)) if os.path.exists(REGISTRY) else st.get("milestone_max"),
        "acting": [{"title": x["title"], "layer": x["layer"],
                    "blocker": x["blocker"] or "（TASKS.md 未写卡点）"} for x in acting],
        "blocked": [{"title": x["title"], "layer": x["layer"],
                     "blocker": x["blocker"] or "（TASKS.md 未写卡点）"} for x in blocked],
        "pointers": {
            "tasks": "TASKS.md",
            "registry": "docs/70-里程碑核心文件登记册.md",
            "handoff": "HANDOFF.md",
            "criteria": "docs/106-判据总表.md",
            "gap": "docs/121-缺口台账.md",
            "log": "tools/progress/progress.jsonl",
        },
    })
    # phase / next 保留人工写的内容，不覆盖；缺了才补占位
    st.setdefault("phase", "（待填）")
    st.setdefault("next", {"title": "（待填）", "why": "（待填）", "first": "（待填）"})
    save_state(st)
    if not os.path.exists(LOG):
        open(LOG, "a", encoding="utf-8").close()
    # B3：收工同步时顺手把「下一步账」刷到同一个 HEAD。
    # 不这么做，state 和 NEXT 会各走各的：一边新一边旧，而第 12 项只盯 NEXT、看不见 state 过期。
    if not getattr(_a, "no_next", False):
        try:
            import subprocess as _sp
            nxt = os.path.join(ROOT, "tools", "next", "next.py")
            if os.path.exists(nxt):
                r = _sp.run([sys.executable, nxt, "--tick"], capture_output=True, text=True, timeout=120)
                tail = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()
                if tail:
                    print("收工一并刷下一步账：" + tail[-1])
        except Exception as e:
            print("收工刷下一步账失败（不影响 state）：%s" % e)
    print("已同步：TASKS %s，进行 %d 条，挂起 %d 条，里程碑到 %s，HEAD %s"
          % (st["tasks_date"], len(st["acting"]), len(st["blocked"]),
             st["milestone_max"], st["head"]))


def cmd_show(_a):
    st = load_state()
    if not st:
        print("还没有 state.json，先跑 --sync")
        return 1
    print("现在在哪：%s（更新 %s · HEAD %s · 里程碑到 %s）"
          % (st.get("phase"), st.get("updated"), st.get("head"), st.get("milestone_max")))
    nxt = st.get("next") or {}
    print("下一步：%s —— 为什么：%s；第一刀：%s"
          % (nxt.get("title"), nxt.get("why"), nxt.get("first")))
    if st.get("acting"):
        print("正在做：")
        for x in st["acting"]:
            print("  - [%s] %s ｜卡点：%s" % (x.get("layer") or "—", x["title"], x["blocker"]))
    else:
        print("正在做：无")
    if st.get("blocked"):
        print("挂起（不是能力问题就写清等什么）：")
        for x in st["blocked"]:
            print("  - %s ｜%s" % (x["title"], x["blocker"]))
    return 0


def cmd_step(a):
    rec = {"ts": datetime.now().isoformat(timespec="seconds"),
           "status": a.status, "text": a.step, "evidence": a.evidence or ""}
    append_log(rec)
    print("已记一条：%s %s" % (a.status, a.step))
    return 0


def cmd_verify(_a):
    print("== 推进态九条断言 ==")
    st = load_state()
    if not st:
        bad("V1 state.json 不存在（先 --sync）")
        return 1
    ok("V1 可解析：schema=%s" % st.get("schema"))

    upd = st.get("updated", "")
    try:
        d = datetime.strptime(upd, "%Y-%m-%d").date()
        if d > date.today():
            bad("V2 updated=%s 在未来" % upd)
        else:
            ok("V2 updated=%s 合法且不超前" % upd)
    except Exception:
        bad("V2 updated=%r 不是 YYYY-MM-DD" % upd)

    bad_act = [x["title"] for x in st.get("acting", []) if not x.get("blocker") or "未写卡点" in x.get("blocker", "")]
    if bad_act:
        bad("V3 进行项缺卡点：%s" % "；".join(bad_act[:3]))
    else:
        ok("V3 %d 条进行项都写了卡点" % len(st.get("acting", [])))

    nxt = st.get("next") or {}
    missing = [k for k in ("title", "why", "first") if not nxt.get(k) or nxt.get(k) == "（待填）"]
    if missing:
        bad("V4 next 缺字段：%s" % ",".join(missing))
    else:
        ok("V4 next 三字段齐：%s" % nxt["title"])

    text = read(TASKS) if os.path.exists(TASKS) else ""
    ghost = [x["title"] for x in st.get("acting", []) if x["title"][:12] not in text]
    if ghost:
        bad("V5 进行项在 TASKS.md 找不到（疑似编造）：%s" % "；".join(ghost[:3]))
    else:
        ok("V5 %d 条进行项都能在 TASKS.md 对上" % len(st.get("acting", [])))

    if os.path.exists(LOG):
        recs = [json.loads(l) for l in read(LOG).splitlines() if l.strip()]
        ts = [r.get("ts", "")[:10] for r in recs if r.get("ts")]
        if ts and ts != sorted(ts):
            bad("V6 推进记录日期倒退")
        else:
            ok("V6 推进记录 %d 条，日期不倒退" % len(recs))
        naked = [r for r in recs if r.get("status") == "done" and not r.get("evidence")]
        if naked:
            bad("V9 %d 条『完成』没有证据路径（口头完成）：%s"
                % (len(naked), naked[0].get("text", "")[:30]))
        else:
            ok("V9 每条『完成』都带证据路径")
    else:
        ok("V6 还没有推进记录（首次）")
        ok("V9 还没有『完成』记录（跳过）")

    miss = [k for k, v in (st.get("pointers") or {}).items()
            if v.endswith((".md", ".jsonl")) and not os.path.exists(os.path.join(ROOT, v))]
    if miss:
        bad("V7 指针指向的文件不存在：%s" % ",".join(miss))
    else:
        ok("V7 指针 %d 个全部真实存在" % len(st.get("pointers") or {}))

    m = st.get("milestone_max", "")
    if m and m not in text + (read(REGISTRY) if os.path.exists(REGISTRY) else ""):
        bad("V8 声明的里程碑 %s 在册子里查不到" % m)
    else:
        ok("V8 里程碑 %s 在册" % (m or "—"))

    print("\n结论：%s" % ("全过（退出码 0）" if not fails else "%d 条 FAIL（退出码 1）" % len(fails)))
    return 0 if not fails else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sync", action="store_true")
    ap.add_argument("--no-next", action="store_true", help="收工同步时不顺带刷 NEXT.md（默认会刷）")
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--step")
    ap.add_argument("--status", default="doing", choices=["doing", "done", "blocked"])
    ap.add_argument("--evidence", default="")
    a = ap.parse_args()
    if a.sync:
        cmd_sync(a); cmd_verify(a); return 0
    if a.show:
        return cmd_show(a)
    if a.step:
        rc = cmd_step(a)
        cmd_verify(a)
        return rc
    if a.verify:
        return cmd_verify(a)
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
