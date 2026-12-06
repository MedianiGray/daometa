# docs/_ref · 外部依据的本地镜像

这个目录存的不是新写的文档，是**别处文档在本地的副本**。存在的理由只有一条：
依据链不能只活在一个我控制不了的地方（云盘会改名、会移库、会改权限；对话会滚出窗口）。副本进仓库，`git` 就是校验和，断了能看出来。

## 规矩

1. **镜像只读**。要改内容，去源文档改，再重跑 `python tools/audit/recover_refs.py` 覆盖过来；直接在这里改会在下次抓取时被冲掉，也会让副本和源分叉。
2. **文件名固定为 `<编号>-<登记名>.md`**，编号对齐 `docs/70` 的 M- / R- 序号。不另起名称，避免和 `docs/` 正文的编号体系混淆（本目录不在 `docs/NN-` 序列里）。
3. **登记册 `docs/70` 的位置列必须写成本目录里的真实路径**，不许再写"总索引可查"这类指不到实体的说法。写不出来，就说明这份依据没落地。
4. **抓取留回执**。每次批量抓取写 `_抓取回执.json`（编号、搜索词、命中的标题与 URL、导出结果），回执进仓库，作为"这条依据从哪来的"证据。
5. **抓不回来的，就地判死**。云盘也没有、只活在对话里的，不许留着"以后再补"的模糊状态；在 `docs/70` 标清"正文已丢失"，并在 `docs/116` 里给出替代依据或作废结论。

## 当前副本（2026-12-06 首次抓取）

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

导出方式：`lark-cli drive +export --file-extension markdown`，正文完整、版式丢失（表格转 md 表、图片不带二进制）。需要原版式时按上表 token 回源开。

## 复跑

```powershell
python tools\audit\recover_refs.py --dry-run   # 只核对还能不能搜到
python tools\audit\recover_refs.py             # 搜到就覆盖本目录的副本
python tools\audit\docs_audit.py               # 全量体检，看位置列是否全部能落到本地
```
