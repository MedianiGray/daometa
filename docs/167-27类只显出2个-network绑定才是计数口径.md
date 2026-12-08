# 167-27类只显出2个-network绑定才是计数口径

日期：2026-12-08

## 一、症状

控制面 `GET /agents` 返回 27 条，客户端「工作区 → My Workspace → 本地智能体」的设备卡却写着
「DESKTOP-O1TLGDA · **2 智能体**」，底下只有 `@deepseek-hub` 与 `@opencode-hub` 两张卡。

即：实例数 27，界面可见数 2。这不是客户端缓存，也不是 catalog 没铺开。

## 二、真因

`daemon.yaml` 才是实例定义的唯一事实源，而 `POST /agents/create` 建出来的实例**只写
`name/type/role`，不写 `network` 与 `node_id`**：

```yaml
- name: aider-hub          # /agents/create 的产物：本地孤岛
  type: aider
  role: worker

- name: deepseek-hub       # 界面里唯一可见的形态：绑了工作区
  type: deepseek
  role: worker
  network: 4bc6c133
  node_id: 1710f393-76b4-4475-9b74-22d695b684f5
  env: {...}
```

`GET /agents` 对未绑定实例的 `network` 返回空串，`daemon.status.json` 里写作 `"network": "(local)"`。
界面按 `network` 分组渲染设备下的智能体，未绑定的实例不计入 → 27 条里只算出 2 条。
**catalog 的 `supportedTypes`（27）≠ 工作区可见数；后者只数有 network 绑定的实例。**

## 三、修法

绑定不需要任何 HTTP 接口：`daemon.yaml` 被守护进程监视，改完**热加载**（实测 5 秒内
`GET /agents` 的 network 分组从 `2 + 25(local)` 变成 27/27）。补两个字段即可：

```yaml
  network: 4bc6c133                                   # 工作区 slug
  node_id: 1710f393-76b4-4475-9b74-22d695b684f5        # 本机 node
```

`node_id` 与 `networks[].id/slug/endpoint/token` 都取自同一份 `daemon.yaml`，不要另造。

脚本：`tools/openagents/bind_agents_to_workspace.ps1`

- 默认干跑，只打印会改哪些实例；`-Apply` 才写，写前自动 `.bak-时间戳` 备份。
- 绑定值从已绑实例自动推断，也可 `-Network/-NodeId` 显式给。
- 写完自动读 `control.token` 打 `GET /agents` 并打印 network 分组，作为落库验证。
- 实测：对 `2 已绑 + 25 未绑` 的备份副本干跑报 25，`-Apply` 后 YAML 解析 27/27、
  daemon 侧 `network 4bc6c133 = 27`。

## 四、绑定之后的连带变化（要一起看）

1. **适配器自己会起来**：绑定即入网，各类型适配器立刻开始连工作区事件流
   （`daemon.log` 里出现 `Poll #1/#2/#3: 0 messages`）。17 条转 `running` 是正常现象，
   它们只是轮询器，不是完整 CLI 进程；实测 node 侧总工作集 258 MB / 6 进程。
2. **内存与可见度是两件事**：界面要看见 27 条只要求绑定；真正占内存的是
   `state=running` 且带完整 CLI 的那些。8 GB 机器上「全部列出、按需启动」是唯一稳的跑法。
3. **未装 CLI 的实例照样可见**：`health.installed=false / message=Not installed`，
   卡片在，点启动会报未安装。装与不装只影响可用性，不影响计数。

## 五、判据

> 客户端「本地智能体」条数 = `daemon.yaml` 中带 `network` 的实例数，
> 与 `POST /agents/create` 建了多少条无关。
> 建完必须跑一次 `bind_agents_to_workspace.ps1 -Apply`，否则界面永远只显示先绑好的那几条。

这条判据取代上一版"`/install` 装完就会出现在列表里"的错误推断：装 CLI 只改
`health.installed`，不改 `network`。

## 六、当前态

- 27 类实例：全部建成、全部绑定 `4bc6c133`、`GET /agents` 分组 27/27。
- 已装 CLI 5 个：deepseek 0.2.1-rc.5、opencode 1.19.6、codex 0.174.0、claude 2.1.337、kimi 2.9.1。
- 未装 20 类：卡片可见，启动前需 `POST /install {type}`。
- 备份：`I:\WindowsCache\Temp\daemon.yaml.bak-20261208`（改前的 2 绑 25 孤岛形态）。
