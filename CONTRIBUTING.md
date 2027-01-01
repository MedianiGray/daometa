# 怎么往这个仓库提东西

这个仓库判据比人多，所以入口只有三条：**先读规矩**、**自己跑判据**、**用证据说话**。

## 一、先读规矩（一分钟）

`rules/INDEX.md` 是规矩的单一事实源，**首页即当前版本号**。九册各管一段：协作与推送（`collab`）、入站与素材（`ingest`）、交付（`deliver`）、命名（`naming`）、钩子（`HOOK`）、覆盖率（`COVERAGE`）、冲突账本（`CONFLICTS`）、脚本分级（`SCRIPTS`）。

要改规矩：改正文 → 升版本号 → `python3 tools/rules/mirror.py` 重生成跨仓镜像 → `check.py` → 两个仓都提（先 `lingdu` 后 `daometa`）。

## 二、提交前自己跑这四条

```bash
python3 tools/rules/check.py --require-full   # 12 项：分册/版本/指针/钩子/覆盖率/冲突/脚本/镜像/下一步账
python3 tools/audit/docs_audit.py --strict    # docs 体检：断链、重号、孤儿、无入口、无编号
python3 tools/next/next.py --tick             # 重算「下一步」（NEXT.md 落后超过 3 个提交会红）
python3 tools/rules/evidence.py               # 想动判据时：12 项逐项注入，必须 12/12 抓住
```

全绿再提。红着提上来，CI 会原样再红一次——那不是沟通，是噪音。

## 三、用证据说话

- 说"修好了"，附命令与退出码；说"覆盖了"，附注入与 FAIL 原文。
- 一条判据只在**它抓得住某种破坏**时才算数：只报绿、不做破坏对照的判据，按未成立处理（`docs/246`／`docs/248` 是范例）。
- 「下一步」写在 `NEXT.md`，由 `tools/next/next.py` 生成，不手写。想改方向就改它的输入（判据现状、推进态、最新篇留的未验项），别改输出。

## 四、别做的事

- 改生成物（`lingdu/RULES_MIRROR.md`、`docs/evidence.html`）——手改会被第 11 项与正文摘要抓出来。
- 在共写仓用 `git add -A`。
- 把"跑通了"当验证结论；跑通只是没红，不等于打得住。
