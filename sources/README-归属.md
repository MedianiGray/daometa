# 底本归属（2026-12-31 整理）

一个原则：**每条会话只有一个身份，每个身份只有一个文件位置。**

## 一、DeepSeek（`sources/deepseek-2026/`）

| 文件 | 真实身份 | 第一问／内容特征 |
|---|---|---|
| `silicon-dao-2026-03/v01–v18.txt` | **硅道二元体系确认与下一步**（2026-03）的分支正文 | 开篇即「我们需要整合缩减，只留取必要部分」；11 份砍到 7 份，再逐份「最终重置」 |
| `silicon-dao-2026-03/DeepSeek18版实测清单.md` | 上述分支的抓取清单 | **表头会话名写错**（写成一键部署那条），以内容为准 |
| `ds_priv_3ccf7588-影音互动AI与OpenClaw定位.txt` | **一键部署影影互动 AI 程序方案** | 「怎么做一个程序一键部署音影互动AI内嵌openclaw」；结尾给 OpenClaw 三否 |
| `ds_priv_474bcf41-国际官方终版文稿评估.txt` | **文稿状态评估与优化建议** | 「用表格中英文对照，看看该文稿是不是到达了最佳状态」；AI 判「准终版」 |
| `ds_qqt66wv3xw02cbu18p.txt` | 同一份文稿的分享版 | 首段「适配国际官方场景…」；**与 474bcf41 是同一内容，算一份半** |
| `ds_ppefgh1tx5grwthbt6.txt` | **对标 OpenClaw 全维度升级** | 首句「对标OpenClaw（龙虾）全维度碾压式升级」；能力扩充段在此 |
| `ds_3zvyxi8oo8p2tibdvw.txt` | 一键部署方案的分享版 | 同一主题的另一条 |
| `ds_ermi8i3oz3uv8yyvrq.txt` | AI 生成 PPT 产品设计 | 「打造一款完美的 AI 生成 PPT 产品」 |
| `ds_kp549kozi48md13qda.txt` | 稳定核心版软件调试（最长，175 KB） | 「稳定核心版：就是用户最后测试可用的那个简化稳定…」 |
| `ds_odfjnobebe17ojg1pn.txt` | 四级词汇笔记预处理 | 「帮我预处理一下这些笔记」 |
| `ds_h95qs9uzz7a2dt1hd1.txt` | 联网搜索汇总（39 网页） | 以搜索结果为起点的整合 |
| `ds_rf4h.txt` | 抖音截图＋大学计划 | 首行是截图文件名 |
| `ds_utdoe0mhg8xfgb08a3.txt` | 作息系统 | 「给我整一个作息调整的系统列表」 |

## 二、豆包（`sources/doubao-2026-03/`）

| 文件 | 会话 | 条数 |
|---|---|---|
| `xs2-yuanguanli-20260318-0329.txt` | 元管理（大学英语二＋四级＋专业练习元管理方案） | 136 |
| `xtp-mingmingyuanling-20260320-0521.txt` | **AI 中文命名元灵原因** | 131 |
| `x1srt-jiangwo-20260328.txt` | 讲我 | 126 |
| `x1ux-shenfen-sixiang-20260328.txt` | 身份与思想体系 | 16 |
| `a9f2c9ab47c33-yingwenming-kairio-20250910.txt` | 2025-09-10 英文名（夜浆果 Kairio-Qin 一线） | 55 |

`sources/doubao-2026-12/` 四份是 **DOM 快照失败样本**，只有 2 段不同正文，**不作任何引用**。

## 三、飞书拉回件（`sources/feishu-2026/`）

| 件 | 说明 |
|---|---|
| `chanwuzongpan-v2-20261202.md` | 用户自写的《产物总盘 v2》飞书文档导出（11.6 KB 纯文本） |
| `fenxi/` 7 件 | 2026-12-02 的分析底稿，含总盘 **v1（37,882 字）与 v2（24,651 字）两版**；v2 比飞书导出版全 |
| `yuantou64/` | 原始抓取件，已把 `v01–v18` 与四份分支清单移入 `deepseek-2026/silicon-dao-2026-03/`，剩余为 `SiliconMeta&DaoMeta project.docx`、18 版 json、`doubao-yuan-management-full.txt`、`ds-3ccf-*` 三件等 |

## 四、与 `docs/_ref/` 的关系（重要，别再重复拉）

三本大部头**早已在 `docs/_ref/` 里**，带指纹、受审计闸门保护，保真度更高（含表格与标题结构）：

| 已有 | 字 | 我今天误建的重份（已删） | 字 |
|---|---|---|---|
| `docs/_ref/R-022-硅道二元-从元架构到元合时代.md` | 84,084 | `sources/feishu-2026/硅道二元…全套分册.md` | 83,080 |
| `docs/_ref/R-023-元的基本概念与元时代概述.md` | 30,560 | `sources/feishu-2026/元的基本概念…专著.md` | 28,756 |
| `docs/_ref/R-024-大道元灵产品产出总纲-V1.1.md` | 5,591 | `sources/feishu-2026/大道元灵-产品产出总纲-V1.1.md` | 5,492 |

**规矩：引用这三本一律用 `docs/_ref/`，`sources/` 下不再放副本。**
