# tools/harness —— 把 DeepSeek Harness 的脑子指到 8400

`DeepSeek Harness 0.2.1-rc.3` 是 Electron 客户端，配置文件是 harness home 下的 `cordis.patch.yml`
（home = `$DSH_HOME`，默认 `~/.dsh`）。本目录存放这份 patch 的正本与安装/启动脚本。

## 文件

| 文件 | 作用 |
|---|---|
| `cordis.patch.yml` | 正本：`agent-default-model` → `hub8400`，`llm-pi-ai.providers.hub8400` 六条模型 |
| `install_patch.ps1` | 建 `~/.dsh`、备份旧 patch、落新 patch、探 8400 |
| `start_harness.cmd` | 先建 `~/.dsh` 再启 exe（缺目录会 ENOENT 崩，见 `docs/148` §一） |

## 用法

```powershell
# 1. 网关先起来
I:\AI\tokenhub\hub.ps1 up

# 2. 装/更新 patch
powershell -ExecutionPolicy Bypass -File I:\...\daometa\tools\harness\install_patch.ps1

# 3. 起客户端
I:\...\daometa\tools\harness\start_harness.cmd
```

## 不开 GUI 也能验

```bat
set DSH=I:\Users\35342\AppData\Local\Programs\DeepSeek Harness\resources\runtime\cli\bin\dsh.cmd
%DSH% --profile headless --dump-config
%DSH% --profile headless "只回两个字：在的"
```

答案走 stdout，落账在 `I:\AI\logs\usage.jsonl`（`client` 字段会自报 `deepseek-harness/<版本>`）。
`--profile desktop --dump-config` 会被拒（Electron 独占该 profile），验 home 层用 headless 即可。

## 注意

- 空白或纯注释的 `cordis.patch.yml` 会让启动**失败**；要停用该层写 `[]`。
- patch 条目按 `id` 命中，`config` 是整块替换——加字段时要把原字段一起重述。
- 模型 id 的第一段是 hub 路由前缀，后缀在"路由自带固定模型"时会被覆盖，只影响显示。
- 工具调用需要云端腿；`local/` 那条 1.5B 只能出字兜底。
