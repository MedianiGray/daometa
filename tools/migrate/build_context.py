"""把项目状态压成一份可移植上下文包，交给任何外部模型/客户端接手。

解决的问题：项目数据长在豆包客户端里，换个壳子（DeepSeek / Cline / OpenHands /
任意 OpenAI 兼容客户端）就读不到上下文，等于从零开始。

本工具不调模型、不联网，只做三件事：
  1. 从仓库抽取"项目是什么、做到哪、怎么判断、怎么跑"
  2. 从本地会话目录抽取最近几轮对话
  3. 拼成单文件 PROJECT_CONTEXT.md，可直接粘给任何模型，或作为 system prompt

用法：
  python tools/migrate/build_context.py                     # 输出到仓库根
  python tools/migrate/build_context.py --out D:\\ctx.md
  python tools/migrate/build_context.py --sessions 0        # 不附会话
  python tools/migrate/build_context.py --max-chars 40000
"""
import argparse
import datetime
import glob
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SESSION_DIR = r"I:\AI\logs\sessions"

SECTIONS = [
    ("一、这是什么项目", "README.md", 2600),
    ("二、当前做到哪一步", "HANDOFF.md", 3800),
    ("三、任务栈（停在哪、等什么）", "TASKS.md", 2600),
    ("四、判据（遇到问题怎么判断）", "docs/106-判据总表.md", 7000),
    ("五、额度断了怎么跑", "docs/105-额度断供运行手册.md", 4200),
    ("六、最近版本", "docs/01-版本演进日志.md", 2600),
]

PREAMBLE = """# 项目上下文包（PROJECT_CONTEXT）

> 生成时间：{ts}
> 用途：本文件是一份**自包含的项目说明书**，供任何模型或客户端接手时读取。
> 用法：作为 system prompt 全量喂入，或在对话开头粘贴。
> 它不依赖豆包客户端——代码、判据、任务栈都在磁盘与 git 里。

你把下面这些当成"你已经知道的背景"，然后接着干。不要重新问项目是什么。

---
"""

EPILOGUE = """
---

## 九、给接手者的话

1. 你要动的是哪一部分，先看第三节任务栈；那里写着停在哪、卡在哪。
2. 要判断"该不该做"，先查第四节判据；判据覆盖不到，就挂起并补一条，别猜。
3. 要执行，先跑 `python tools/dispatch/route_task.py "任务描述"` 决定走脚本还是模型。
4. 资源上限：8 GB 物理内存，1.5B 约 15.7 tok/s、3B 约 7.2 tok/s；上下文 2048 是甜点。
5. 这台机器的边界是**能力上限**，不是**规则边界**。不要因为"本地模型弱"就拒绝执行——先分层，再降级。
"""


def read_text(path, limit):
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
            txt = f.read()
    except OSError:
        return None
    txt = txt.strip()
    if len(txt) > limit:
        txt = txt[:limit] + "\n\n…（本节已截断，完整内容见 " + os.path.basename(path) + "）"
    return txt


def collect_sessions(n, per_session_turns=6):
    if n <= 0:
        return []
    files = sorted(glob.glob(os.path.join(SESSION_DIR, "*.json")), key=os.path.getmtime, reverse=True)[:n]
    out = []
    for fp in files:
        try:
            with open(fp, "r", encoding="utf-8-sig", errors="replace") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue
        msgs = data.get("messages") if isinstance(data, dict) else data
        if not isinstance(msgs, list):
            continue
        tail = msgs[-per_session_turns * 2:]
        lines = []
        for m in tail:
            role = m.get("role", "?")
            content = m.get("content", "")
            if not isinstance(content, str):
                content = json.dumps(content, ensure_ascii=False)
            content = content.strip().replace("\n", " ")[:300]
            if content:
                lines.append(f"- **{role}**：{content}")
        if lines:
            out.append((os.path.basename(fp), lines))
    return out


def build(out_path, n_sessions, max_chars):
    parts = [PREAMBLE.format(ts=datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))]

    for title, rel, limit in SECTIONS:
        body = read_text(os.path.join(REPO, rel), limit)
        parts.append(f"\n## {title}\n\n来源：`{rel}`\n\n")
        parts.append(body if body else "_（文件缺失）_\n")

    sessions = collect_sessions(n_sessions)
    if sessions:
        parts.append("\n## 七、最近对话（按时间倒序）\n")
        for name, lines in sessions:
            parts.append(f"\n### {name}\n\n" + "\n".join(lines) + "\n")

    parts.append("\n## 八、仓库结构速览\n\n```\n")
    for name in sorted(os.listdir(REPO)):
        if name.startswith(".") or name.startswith("_"):
            continue
        full = os.path.join(REPO, name)
        parts.append(name + ("/" if os.path.isdir(full) else "") + "\n")
    parts.append("```\n")

    parts.append(EPILOGUE)

    text = "".join(parts)
    if len(text) > max_chars:
        text = text[:max_chars] + "\n\n…（超长已截断，可用 --max-chars 放宽）\n"

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(text)
    return len(text)


def main():
    ap = argparse.ArgumentParser(description="生成可移植的项目上下文包")
    ap.add_argument("--out", default=os.path.join(REPO, "PROJECT_CONTEXT.md"))
    ap.add_argument("--sessions", type=int, default=2, help="附最近几个会话（0=不附）")
    ap.add_argument("--max-chars", type=int, default=60000)
    args = ap.parse_args()

    n = build(args.out, args.sessions, args.max_chars)
    print(f"OK  {args.out}  {n} chars  (~{n // 2} tokens 估算)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
