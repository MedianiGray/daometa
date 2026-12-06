# docs/_ref · 外部依据的本地镜像

这个目录存的不是新写的文档，是**别处文档在本地的副本**。存在的理由只有一条：
依据链不能只活在一个我控制不了的地方（云盘会改名、会移库、会改权限；对话会滚出窗口）。副本进仓库，`git` 就是校验和，断了能看出来。

## 规矩

1. **镜像只读**。要改内容，去源文档改，再重跑 `python tools/audit/recover_refs.py` 覆盖过来；直接在这里改会在下次抓取时被冲掉，也会让副本和源分叉。
2. **文件名固定为 `<编号>-<登记名>.md`**，编号对齐 `docs/70` 的 M- / R- 序号。不另起名称，避免和 `docs/` 正文的编号体系混淆（本目录不在 `docs/NN-` 序列里）。
3. **登记册 `docs/70` 的位置列必须写成本目录里的真实路径**，不许再写"总索引可查"这类指不到实体的说法。写不出来，就说明这份依据没落地。
4. **抓取留回执**。每次批量抓取写 `_抓取回执.json`（编号、搜索词、命中的标题与 URL、导出结果），回执进仓库，作为"这条依据从哪来的"证据。
5. **抓不回来的，就地判死**。云盘也没有、只活在对话里的，不许留着"以后再补"的模糊状态；在 `docs/70` 标清"正文已丢失"，并在 `docs/116` 里给出替代依据或作废结论。
6. **每一份正文都要进指纹清单**。本目录下任何 `.md`（`README.md` 与 `_manifest.json` 除外）都必须有一条 `_manifest.json` 记录（sha256 + 字数 + 原件来源）。`docs_audit.py` 双向查：清单里的必须原样在，台账指向本目录的必须在清单里，任一不满足即致命、提交被拦（远端 GitHub Actions 同跑一遍，本地 `--strict` 之外的第二层）。改正文就得同时改清单里的哈希——**改不是禁止，不申报才是禁止**。
7. **结构要还原，不许只留文字流**。从 docx 抽正文时，标题按 Word 样式还原层级、表格按 `w:tr`/`w:tc` 还原 md 表、`mc:Fallback` 副本要剥、Word 自动目录不收（它是标题索引不是原文）。抽完做两道校验：段落级逐字比对 + 全文 `w:t` 总量比对（绕开段落切分，防"整类段落被丢"）。做法与实测见 `docs/120` 第七节。
8. **在线 docx 走 XML，不走 markdown 导出**。`lark-cli docs +fetch --doc-format xml` 才有 `<h*>`/`<table>` 的层级与表体；`drive +export --file-extension markdown` 会把标题压成一级、分隔写成 `|-|-|-|`、正文残留 `<title>`/`</callout>` 字面量；`--file-extension docx` 解出来的段落样式只剩一种（实测 M-004：31 块仅 7 块 `style=1`），层级在导出那步就丢了。还原器 `tools/audit/ref_restore.py`，批量入口 `tools/audit/ref_refresh.py`，校验口径见 `docs/124` 第四节。

## 当前副本（2026-12-06：首次抓取 + 旧底本入仓）

| 编号 | 登记名 | 文件 | 源 |
|---|---|---|---|
| M-004 | 项目启动书 | `M-004-项目启动书.md` | 飞书 docx `M2FId2RrLoSs1hxXl6mcdqemnis` |
| M-005 | 产物总盘 v2 | `M-005-产物总盘.md` | 飞书 docx `YmMNdwBLYo5aGHxBiVLcsMOdn5b` |
| M-006 | 原始资料总账 | `M-006-原始资料总账.md` | 飞书 docx `X5LXd7Yy0ofK65xWfylcCgZynue` |
| M-007 | 系列产物设计方案 | `M-007-系列产物设计方案.md` | 飞书 docx `YgPLdojeWoJ3P4xCYoRch26VnIc` |
| M-008 | 文件与产物互通管理方案 | `M-008-文件与产物互通管理方案.md` | 飞书 docx `AfEtdTvP9o89t1xuES0cISLAnOc` |
| R-003 | Windows-MCP 储备调研 | `R-003-Windows-MCP 储备调研.md` | 飞书 docx `Qgt2dCea5okuNOxLFoqczi4vnLe` |
| R-004 | 搞机工具箱 Web 版储备调研 | `R-004-搞机工具箱 Web 版储备调研.md` | 飞书 docx `HwPFdnOo8oIH8hxTB5fc5SLgnTc` |
| R-005 | 马兆远讲座思想参照整理 | `R-005-马兆远讲座思想参照整理.md` | 飞书 docx `AoGcdkjNuoitScxkrQWcoOO3n0e` |
| R-006 | 智能体技能仓库储备调研 | `R-006-智能体技能仓库储备调研.md` | 飞书 docx `IWf4doGawogwHaxwFtecmdiknih` |
| R-007 | 本地模型与 Agent 部署储备调研 | `R-007-本地模型与 Agent 部署储备调研.md` | 飞书 docx `Eh2GdDbJYouMb2xo1lKcjxYancb` |
| R-009 | 智能体 OS（Agentic OS）产业路线调研 | `R-009-AgenticOS产业路线调研.md` | 对话原文由用户重发（2026-12-06） |
| R-022 | 底本 A《硅道二元：从元架构到元合时代》 | `R-022-硅道二元-从元架构到元合时代.md` | 云盘压缩包 `W1tgbhyPtovUgGxQm0OcFcMpnoh` 内 `SiliconMeta&DaoMeta project.docx` |
| R-023 | 底本 B《元的基本概念与元时代概述》 | `R-023-元的基本概念与元时代概述.md` | 同上压缩包内同名 docx |
| R-024 | 底本 C《产品产出总纲 V1.1》 | `R-024-大道元灵产品产出总纲-V1.1.md` | 云盘文件 `MgCfbI096omz2TxTGjIcw3WAnIb` |

（R-012 与 R-005 指同一份正文，清单里按路径只记一条。）

导出方式按源分三种：**飞书在线 docx** 走 `lark-cli docs +fetch --doc-format xml` + `tools/audit/ref_refresh.py` 还原（2026-12-06 已把 M-004～M-008、R-003～R-007 共 10 份全部重抽一遍，标题层级与表格骨架都保住了）；**文件型 docx / 压缩包**走 `drive +download` 后用 `zipfile` 解 `word/document.xml`——第一版按 `</w:p>` 切段（表格拍平、标题丢失，已废弃），第二版用 ElementTree 按 `w:p`/`w:tbl` 走并还原标题与表格，见规矩 7；**对话原文**（R-009）由用户重发落盘，没有 XML 可取。需要原版式时按上表 token 回源开原件。

## 复跑

```powershell
python tools\audit\recover_refs.py --dry-run   # 只核对还能不能搜到
python tools\audit\recover_refs.py             # 搜到就覆盖本目录的副本
python tools\audit\docs_audit.py               # 全量体检，看位置列是否全部能落到本地
```
