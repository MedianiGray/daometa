# OpenAgents 本地腿接 8400

把 OpenAgents Launcher 里的**本地 agent** 指向 daometa 的 8400 网关，不登任何账号、不花余额。

## 它为什么能改

OpenAgents 不是"自己说话"的客户端——它是编排层：把 Claude Code / Codex / OpenCode / **DeepSeek Harness** 这类 agent 装到本机，再把它们接到工作空间。所以模型端点不在壳里，在**每个 agent 自己的环境变量**里。而环境变量的落盘位置只有一个：

```
%USERPROFILE%\.openagents\env\<type>.env      # 一行一个 KEY=value，# 开头是注释
```

启动时 `agent-launcher/src/env.js` 读这个文件，按注册表的 `resolve_env` 规则把通用的 `LLM_*` 映射成各家 agent 认的名字，再交给子进程。

对 `type=deepseek`（就是 DeepSeek Harness，headless 跑在私有 `DSH_HOME` 里）还有一层：base URL 的路径**以版本段结尾**（`…/v1`）时被判为 OpenAI 兼容网关，适配器会自己写一份私有 `cordis.patch.yml`：

```yaml
- id: llm-pi-ai
  config:
    providers:
      openai-gateway:
        api: openai-completions
        baseURL: "http://127.0.0.1:8400/v1"
        apiKeyEnv: DEEPSEEK_API_KEY
        models:
          - id: "ark/doubao-seed-2-1-turbo-260628"

- id: agent-default-model
  config:
    provider: openai-gateway
    model: "ark/doubao-seed-2-1-turbo-260628"
```

也就是说：**不必动 Electron 壳**，写 env 文件就够。

## 用法

Windows（PowerShell）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File seed_openagents_8400.ps1
```

Linux / macOS 或想先看效果：

```bash
python3 apply_openagents_env.py --dry-run
python3 apply_openagents_env.py
```

换模型就换前缀（`ark/` `pro/` `ds/` `kimi/` `glm/` `local/`）：

```powershell
powershell ... -Model "pro/doubao-seed-2-1-pro-260915"
```

## 写进去的东西

| agent 类型 | 变量 |
|---|---|
| `deepseek`（DeepSeek Harness） | `DEEPSEEK_API_KEY` `DEEPSEEK_BASE_URL` `DEEPSEEK_MODEL` |
| `opencode` / `codex` | `LLM_API_KEY` `LLM_BASE_URL` `LLM_MODEL` + 各自 `OPENAI_*` / `*_MODEL` |

key 随便填（8400 不校验），脚本默认写 `hub-local-8400`。

脚本会**合并**而不是覆盖：文件里原有的其它键保留，同名键用新值；改动前留 `.bak-<时间戳>`。

## 四条要注意的

1. **模型 id 必须带路由前缀**。`ark/doubao-seed-2-1-turbo-260628` 才是方舟那条腿；写成裸 `doubao-seed-2-1-turbo-260628` 会落到网关默认路由 `local`，由本机 1.5B 回答。
2. **launcher 会自己装一份 dsh**（`npm i -g @deepseek-ai/dsh@0.2.1-rc.5`），跑在私有 `DSH_HOME` 里，跟桌面端 Harness（rc.3，`~/.dsh`）互不干扰；`~/.dsh/cordis.patch.yml` 对它无效，env 文件才是唯一开关。
3. **网页端（workspace.openagents.org）的云端 agent 改不了**：Yumi 之类跑在 OpenAgents 那边，`127.0.0.1:8400` 对它没有意义。网页端能用到 8400 的前提，是同一工作空间里连上的是**本机 agent**。
4. **网关要先起**：`I:\AI\tokenhub\hub.ps1 up`。`/v1/models` 已放行，launcher 的模型下拉能正常读。

## 验证方法

跑完看两处：

- `I:\AI\logs\usage.jsonl` 新条目里 `client` 出现 `deepseek-harness/`，`route=ark`；
- launcher 里该 agent 显示"已配置"（env 文件里有 key），发一句话能回。

本目录两个脚本的等价性：`apply_openagents_env.py` 是在云上实跑验证过的参考实现（含幂等与保留未知键），`seed_openagents_8400.ps1` 是同一逻辑的 Windows 版本。
