# local_client —— 不依赖任何客户端的本地入口

## 为什么有这个目录

豆包、Claude Code、Codex、Cursor 都只是**显示器**。真正干活的是 `8400 → 8420 → 11434` 那条 HTTP 链路。
这个目录放两个最小入口，用来证明并保证：**客户端可以换，能力不会跟着走**。

## 两个入口

### 1. 网页（推荐，双击即用）

```
双击 chat.html
```

- 顶部地址栏默认 `http://127.0.0.1:8400`，点「探测」看是否连上
- Ctrl+Enter 发送，Shift+Enter 换行
- 历史存在浏览器 localStorage，页面不联网、不上传任何东西

想让手机或另一台机器也能用，先起一个静态服务（同局域网可访问）：

```powershell
$py='C:\Users\35342\AppData\Local\Programs\Python\Python312-cc\python.exe'
& $py -m http.server 8765 --directory "C:\Users\35342\Doubao\chats\2026-11-29\new-chat-1\daometa\tools\local_client"
# 手机浏览器打开 http://10.0.156.150:8765/chat.html
```

此时网页里的地址栏要填 `http://10.0.156.150:8400`，并且 8400 需要监听 `0.0.0.0`（默认只监听回环，见下）。

### 2. 命令行（最可靠，无浏览器依赖）

```powershell
& $py "…\daometa\tools\local_client\chat.py"
& $py chat.py --model local/qwen2.5-3b-instruct-q4_k_m
& $py chat.py --load I:\AI\logs\sessions\20261204-2310.json
```

会话内指令：`/exit` `/clear` `/save [路径]` `/load 路径` `/sys 文本` `/stat`

退出时自动存档到 `I:\AI\logs\sessions\<时间戳>.json`，格式是标准 OpenAI `messages` 数组——
**任何客户端都能读**，这就是跨客户端接续的载体。

## 端口与模型名

| 想用谁 | 模型名怎么写 |
|---|---|
| 本机 1.5B | `local` |
| 本机 3B | `local/qwen2.5-3b-instruct-q4_k_m` |
| 火山方舟 | `ark/<endpoint-id>`（需 `ARK_API_KEY`） |
| DeepSeek | `ds/deepseek-chat`（需 `DEEPSEEK_API_KEY`） |

无前缀走 `hub.json` 里的 `default_route`。

## 让局域网能访问（可选）

`hub.json` 里把 `listen_host` 改成 `0.0.0.0`，重启 8400，再放行防火墙：

```powershell
New-NetFirewallRule -DisplayName "hubrouter 8400" -Direction Inbound `
  -Protocol TCP -LocalPort 8400 -Action Allow -Profile Private
```

⚠️ 8400 没有鉴权。只在家庭/校园内网开，别映射到公网。

## 文件

| 文件 | 说明 |
|---|---|
| `chat.html` | 单文件网页客户端，零依赖，SSE 流式 |
| `chat.py` | 命令行客户端，零第三方依赖，会话存档 |
| `README.md` | 本文件 |
