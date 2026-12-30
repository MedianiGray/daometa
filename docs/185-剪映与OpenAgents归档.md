# 185 剪映与 OpenAgents 归档（先传后删）

> **已被 `docs/206-归档通道总账-20261230.md` 收编为分册（2026-12-30）**：打包工具选型的定案已上提进总账 §二 B3/B4 与 §五事故表；本文保留全过程细节与原始证据，正文未改。

日期：2026-12-17
范围：剪映专业版（Bytedance.JianyingPro）、OpenAgents（electron.app.OpenAgents）

## 一、判定依据

沿用 `HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\FeatureUsage\AppSwitched` 的真实切换计数：

| 应用 | 键名 | 切换次数 |
| --- | --- | --- |
| 剪映专业版 | `Bytedance.JianyingPro` | 8 |
| OpenAgents | `electron.app.OpenAgents` | 18 |
| OpenAgents 安装包 | `I:\Users\35342\Downloads\OpenAgents-1.1.8-win-x64.exe` | 1 |

## 二、三层路径：剪映分布在两个位置，且分属不同盘

只按 `%LOCALAPPDATA%` 找会严重低估体积。

| 位置 | 内容 | 体积 | 文件数 |
| --- | --- | --- | --- |
| `I:\Users\35342\AppData\Local\JianyingPro` | `Apps` | 4409.8 MB | — |
| 同上 | `JianyingPro Drafts` | 34.6 MB | 191 |
| `C:\Users\35342\AppData\Local\JianyingPro` | `User Data` | 1191.9 MB | 19094 |
| 其中 `User Data\Log` | 运行日志缓存 | 557 MB | 755 |
| 其中 `User Data\Projects` | 草稿索引 | 0 MB | 0 |

结论：程序本体在 I 盘（Apps 12.0.8.15040 = 4332.6 MB / 24999 文件，另有旧版 11.8.0.14778 = 73.7 MB）；配置与日志在 C 盘；**草稿实体在 `JianyingPro Drafts`，不是 `Projects`**（后者是空索引）。

OpenAgents：便携单文件 `I:\AI\openagents\OpenAgents-1.1.19-win-x64-portable.exe` 115.5 MB，配置 `%APPDATA%\OpenAgents` 109.2 MB / 577 文件。

## 三、打包工具选型：bsdtar 在本机静默丢文件，必须换 7-Zip

这是本轮最重要的排障结论。

### 3.1 现象

`tar -cf` 对 `I:\...\JianyingPro`（4444.4 MB / 25231 文件）生成的包：

- 成员 17327 条，其中 `Resources` 16822 条（源 23308）、`qml` **仅 1 条**（源 1340）、`plugins` 27 条全缺
- 与源比对缺失 10884 个文件，包 3468.6 MB vs 源 4444.4 MB
- **退出码与 stderr 未被捕获时，一切显示“成功”**

### 3.2 排除过程

- `qml`、`plugins` 单独打包：`rc=0`，成员 1391 / 36 条，完全正常 → 不是目录级系统性失败
- 抽样读文件：`.cpm_deploy_stamp`、`adjustPreset.webp`、`aigcBackground.png` 均正常读取
- 系统日志：近 3 小时仅 1 条 `volmgr 161`（转储文件创建失败），无 NTFS/disk 错误
- `robocopy /E /COPY:DAT /MT:16`：**25231 文件 / 4340 MB 全部成功，ERROR 行 0，失败 0**

### 3.3 结论与判据

源目录完好、磁盘可读、robocopy 可全过；**问题在 bsdtar 单线程大目录遍历期间对部分文件的静默跳过**。此后判据固化为：**本机批量打包一律先用 robocopy 生成副本并计数校验，再用 7-Zip 压缩；不再用 bsdtar 处理超过数千文件的目录。**

补充验证失败的形态：小包（草稿 35 MB）用 tar 打包后**只剩 1 条目录条目、0 个文件**，`-rf` 追加 635 MB 后 14 分钟文件大小零增长。tar 在本机的表现不可用于归档交付。

### 3.4 换用 7-Zip 后的实测

| 包 | 源 | 输出 | 校验 |
| --- | --- | --- | --- |
| `JianyingPro_Drafts_20261217.7z` | 34.6 MB / 191 文件 | 26.3 MB / 280 条 | `7z t` Everything is Ok，191 文件 |
| `JianyingPro_UserData_20261217.7z` | 634.9 MB / 18339 文件 / 5556 目录 | 399.3 MB / 23896 条 | Everything is Ok |
| `OpenAgents_20261217.7z` | 115.5 MB / 1 文件 | 115.4 MB / 4 条 | — |
| `OpenAgents_config_20261217.7z` | 109.2 MB / 577 文件 | 62.3 MB / 655 条 | — |

7-Zip 参数：`a -t7z -mx=1 -mmt=8`。`User Data` 排除 `Log`（557 MB 纯缓存）。

坑：`Start-Process -ArgumentList` 数组不加引号，`User Data` 被拆成 `User` + `Data`，7z 报 `系统找不到指定的文件`，产出 0 文件。改用 `'"User Data"'` 显式带引号。

## 四、上传与校验

归档目录：`I:\移动云盘同步盘\家底_上传_20261214\20261217_软件归档`（与 184 同目录）。

判据三层：

1. **占位符**：5 个文件（4 包 + README）`Attributes & 0x400` 全部置位
2. **云端增量**：`usedSpace` 67,463,282,688 → 68,714,233,856（+1.25 GB，与 603 MB 压缩体积相符）
3. **读回校验**：从占位符读首 6 字节，四包均为 `37 7A BC AF 27 1C`（7z 签名），尺寸逐一等于源压缩结果；草稿包完整 `7z t` 为 `Everything is Ok`（88 目录 / 191 文件 / 36,282,481 字节）

## 五、本地清理结果

| 目标 | 动作 | 结果 |
| --- | --- | --- |
| `I:\...\Local\JianyingPro\JianyingPro Drafts` | 删除 | DEL-OK |
| `C:\...\Local\JianyingPro\User Data` | 删除（含 Log 557 MB） | DEL-OK |
| `I:\AI\openagents` | 删除 | DEL-OK |
| `%APPDATA%\OpenAgents` | 删除 | DEL-OK |
| 快捷方式 4 个（桌面 1 + 开始菜单 3） | 删除 | LNK-OK，空目录一并移除 |
| `HKCU\...\Uninstall\JianyingPro` | 删除 | REG-OK |

空间：I 盘 8.39 GB → 12.1 GB（含删除 4.4 GB 临时副本）。

## 六、未完成项：剪映程序本体 4332.6 MB

**未打包、未删除。** 原因不是判断问题，是硬件带宽。

实测事实：

- `D:`、`I:`、`K:` 属**同一颗物理盘**（`physicaldisk(0 d: i: k:)`），当前磁盘队列长度 **45**
- 顺序读 695 MB 级文件（`onnxruntime_providers_cuda.dll`）耗时数分钟，有效带宽 1–3 MB/s
- 同一时刻 `Doubao.exe` 自身占用约 2 MB/s
- `tar` 单线程写 0.41 MB/s；7-Zip `-mmt=8` 在 4.4 GB 目录上 15 分钟仅产出 64 MB
- 4.4 GB 整包若继续，预计数小时，且中途磁盘争用会反复推倒重来

处理方式：程序目录保持原状（可用 `I:\Users\35342\AppData\Local\JianyingPro\Apps\JianyingPro.exe` 直接启动，但快捷方式与卸载项已删）。README 已写明三种后续选项：继续等、保持现状、删本地改用官网 12.0.8 重装。

## 七、沉淀的判据

1. 打包前先 robocopy 副本并做文件数与字节数双向校验，任何一项不等就不进入压缩环节。
2. bsdtar 打包必须捕获 `2>err.txt` 并核对成员数；成员数与源文件数不等即判失败，不看退出码。
3. `.7z`/`.tar` 上传校验用“占位符 + 云端 usedSpace 增量 + 读回首字节签名”；7z 签名 `37 7A BC AF 27 1C`，tar 无固定签名，改读包内清单。
4. 同一物理盘多盘符（D/I/K）不能按盘符估算可用带宽，必须按物理盘看队列长度。
5. 便携单文件应用与 Electron 多文件应用的归档形态不同：前者可直接归档 exe + 配置，后者必须先按“程序本体 / 数据 / 缓存”三分，缓存（日志）不进云盘。

## 八、产物清单

- 云盘：`JianyingPro_Drafts_20261217.7z`、`JianyingPro_UserData_20261217.7z`、`OpenAgents_20261217.7z`、`OpenAgents_config_20261217.7z`、`README_20261217_JianyingPro_OpenAgents.txt`
- 脚本：`pack_jy2.ps1`（串行 7z 打包）、`pack_jy_oa.ps1`（初版 tar 方案，已作废但保留排障痕迹）
- 诊断产物：`I:\stage_tar` 清理完毕，仅留校验脚本
