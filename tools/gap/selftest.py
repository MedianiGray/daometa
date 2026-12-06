# -*- coding: utf-8 -*-
"""自测：在临时目录里造一个迷你仓库，把六种情形跑一遍。

用法：
    python selftest.py            # 全部用例，打印通过/失败
    python selftest.py -v         # 连同每次的闸门输出一起打印

退出码：全部通过 0，有不通过 1。
它不改本目录任何文件，跑完自己清理临时目录。
"""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
VERBOSE = "-v" in sys.argv

LEDGER_FIRST_TAIL = "|---|---|---|---|---|---|\n"
ROW = "| R-007 | 某规范第 4 章附表 | 真缺口 | 仓库：无；外部存储：按文件名搜 0 条；对话界面：从未出现导出件 | 本人从原站点导出，步骤见某文档第 N 节 | 2026-12-06 |\n"


def build(box):
    """把工具复制进 box/tools/gap，并造一个干净的 docs。"""
    tool = box / "tools" / "gap"
    tool.mkdir(parents=True)
    for name in ("gap_audit.py", "gap.config.json", "gap_ledger.md", "gap_allow.txt"):
        shutil.copy2(HERE / name, tool / name)
    (box / "docs").mkdir()
    (box / "docs" / "note.md").write_text("# 正常文档\n\n这里讲流程与参数，没有异常表述。\n", encoding="utf-8")
    return tool


def run(box, tool):
    p = subprocess.run(
        [sys.executable, str(tool / "gap_audit.py"),
         "--config", str(tool / "gap.config.json"), "--strict"],
        cwd=str(box), capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    out = (p.stdout or "") + (p.stderr or "")
    return p.returncode, out


def set_registry(tool, rel):
    cfg = json.loads((tool / "gap.config.json").read_text(encoding="utf-8"))
    cfg["registry"]["path"] = rel
    (tool / "gap.config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def add_closure(tool):
    cfg = json.loads((tool / "gap.config.json").read_text(encoding="utf-8"))
    cfg["closure_checks"] = [{
        "file": "docs/note.md",
        "must_contain": ["这里讲流程与参数"],
        "must_not_contain": ["未补写"],
    }]
    (tool / "gap.config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    box = Path(tempfile.mkdtemp(prefix="gapselftest_"))
    cases = []
    try:
        tool = build(box)

        code, out = run(box, tool)
        cases.append(("干净状态应放行", code == 0 and "问题：0" in out, code, out))

        (box / "docs" / "scatter.md").write_text("# 散落\n\n这份规范未取得，先记一笔。\n", encoding="utf-8")
        code, out = run(box, tool)
        cases.append(("散落表述应被拦", code == 1 and "scatter.md" in out, code, out))

        (box / "docs" / "scatter.md").unlink()
        (box / "registry.md").write_text("| R-007 | 某规范 | 未取得 | 无 | 无 |\n", encoding="utf-8")
        set_registry(tool, "registry.md")
        code, out = run(box, tool)
        cases.append(("登记册未落台账应被拦", code == 1 and "登记册第 1 行" in out, code, out))

        ledger = (tool / "gap_ledger.md").read_text(encoding="utf-8")
        (tool / "gap_ledger.md").write_text(ledger.replace(LEDGER_FIRST_TAIL, LEDGER_FIRST_TAIL + ROW, 1), encoding="utf-8")
        code, out = run(box, tool)
        cases.append(("白名单未同步应被拦", code == 1 and "白名单没有" in out, code, out))

        (tool / "gap_allow.txt").write_text("# 开放缺口\nR-007\n", encoding="utf-8")
        code, out = run(box, tool)
        cases.append(("两侧一致应放行", code == 0 and "问题：0" in out, code, out))

        add_closure(tool)
        (box / "docs" / "note.md").write_text("# 正常文档\n\n这里讲流程与参数，未补写。\n", encoding="utf-8")
        code, out = run(box, tool)
        cases.append(("已闭合内容回退应被拦", code == 1 and "又出现了旧话" in out, code, out))
    finally:
        shutil.rmtree(box, ignore_errors=True)

    passed = sum(1 for c in cases if c[1])
    for name, ok, code, out in cases:
        print("%s  %s  (exit=%d)" % ("PASS" if ok else "FAIL", name, code))
        if VERBOSE or not ok:
            for line in out.strip().splitlines():
                print("      " + line)
    print("")
    print("合计：%d / %d 通过" % (passed, len(cases)))
    sys.exit(0 if passed == len(cases) else 1)


if __name__ == "__main__":
    main()
