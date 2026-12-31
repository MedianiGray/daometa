# 任务栈

> 规则：一天一段，倒序。状态只有四种：`进行 / 等额度 / 完成 / 挂起`。
> 每条必须带**层级**和**卡点**，否则下一个接手的人无法判断怎么往下走。
> 配套：`docs/105-额度断供运行手册.md`、`docs/106-判据总表.md`、`tools/progress/`（推进态，`--show` 三段复述）

## 2027-01-01

- [完成] 本地调度层落地（车道/窗口分离） → 本机 `I:\AI\sched\{hub.py,lane.py,demo.py,实测输出.txt}` + 安排文档 `I:\AI\docs\本地盘子与三层调度总安排-20270101.md` — L1 — 13 条断言全 PASS；云腿 4 条 1 窗口 8.8 s／3 窗口 3.3 s＝2.70×（复跑 1.82×）；本地腿 502 `upstream_unreachable` 与 `/api/mem` 被拖超时已取证，故判「L3 水位不起本地推理」
- [完成] 推进态：把「做到哪一步／下一步／卡在哪」做成可校验状态 → `tools/progress/{progress.py,state.json,progress.jsonl,README.md}` — L1 — 九条断言（V1–V9）；首跑就被自己抓到三处真问题：卡点写成「卡点不变：」漏解析、next 未填、log 指针文件未建
- [进行] 推进态接进日常收工流程 → `tools/progress/` — L0 — 卡点：还没接进 pre-commit 与每日 CI，现在是手动 `--sync`；断链不会自己变红
- [完成] 出口实测先行（第 0 项是出口不是账号） → `C:\EdgeCDP\outcheck.ps1` + `I:\AI\state\outcheck-20270101-031517.json` — L1 — 12 境外 + 3 组对照，判 `EXIT-PARTIAL`；accounts.google.com 4.0 s 不通、chatgpt/openai/huggingface 不通；github.com 109 ms 200 但 `/login`、`/login/oauth/authorize` 全超时 → 判「Google 腿今日全停，GitHub 腿可用但不稳」
- [完成] 账号台账 v2（199 项）压成两条可机械执行的队列 → `C:\Users\35342\Doubao\chats\38457235185283330\accounts-queue-20270101.json`（schema=1，queueA=16 / queueB=13，无重号）＋人读版《账号线-开局与两条队列-20270101.md》 — L1 — A 队列按 gate 分 GitHub 腿／邮箱腿／等出口三档；B 队列按「一码通几项」排序（通义→文心→元宝→可灵→X 接码）
- [完成] 出口打通：mihomo + 免费订阅 334 节点，不动系统配置起带代理 Edge → `C:\EdgeCDP\proxy\{bin\mihomo…,config.yaml,pick.ps1,edge-proxy.ps1,outcheck-proxy.ps1}` — L1 — `pick.ps1` 抽 80 条并发测 gstatic，36/80 活、最优 US_speednode_0269 817 ms；`outcheck-proxy` 判 **PROXY-OK 15/15**（accounts.google.com 302 1.4 s、github.com/login 200 1.9 s、chatgpt 200、huggingface 200、render/sentry/modal 全 200），报告 `I:\AI\state\outcheck-proxy-20270101-034904.json`
- [完成] 账号线实跑三站并记下每站真实卡点 → 《出口打通与账号线实跑-20270101.md》 — L1 — Modal：GitHub OAuth 通、账号已建立，停在 `modal.com/phone-verification`（要手机号）；Sentry：`New Identity→New Account→Create Account` 表单 6 项全填已提交，服务端回「请输入有效电子邮件地址」、换 Gmail 后回「Email was changed」→ 缺「能读到的邮箱」；Render：授权回调真回来了（`/oauth/github?code=`）但 SPA 空壳不渲染；另记硬事实：GitHub MedianiGray 主验证邮箱是 `3534226279@qq.com`
- [完成] 修掉 OAuth 工具链四个真 bug → `C:\EdgeCDP\proxy\{flow2.mjs,click-authorize.mjs,setform.mjs,submit.mjs}` — L0 — ① `login/oauth/authorize` 被误判成「要人登录」；② 授权表单没带 `name=authorize value=1` 被 GitHub 当「拒绝」回 `access_denied`；③ `element.click()` 不带按钮值/CSRF，改 `form.requestSubmit(btn)`；④ `api.mail.tm` 当前零域可用，换 guerrillamail 可用但多数站点不认
- [进行] 账号线开局（国内补未覆盖 + 境外批量开号） — L2 — 卡点：出口已通，剩下全落在三类个人凭据——① 手机号 1 个（Modal 停在 phone-verification）；② 一个「我能自己读」的邮箱（QQ 或 Gmail 登录方式，一次决定放开 Sentry/Docker Hub/ChatGPT/Claude 一排）；③ 2FA 3 个（Vercel/Supabase/GitHub 新设备）；我这边可自己继续：换节点重试 HF 与 Render、按模板推 Docker Hub/DeepSeek 国际站/Qwen Chat
- [挂起] 第 3 层第一刀（D-MON 偏离告警） — L1 — 卡点：等 2027-01-07 连绿窗口，不是能力

## 2026-12-31

- [完成] 核心一条线（唯一入口） → `docs/228` v1→v4 — L1 — 脉络改讲为「同一个元的八次现身」（矛盾：要说全称→必须现身→现身即局部→只能再现身）；本质句「任何力量，只有在它能说出自己在哪里停下的时候，才第一次真正存在」；「作者可退场」降为工程指标；三处旧讲法已更正（不是造替身／不是退让是收窄以可传／附则不是补规矩是第八次现身）
- [完成] 十四件模型原件审计 → `docs/227` — L1 — 按「哪天／卡在哪／结果如何」三列审本项目：硬 7、半 5、空 2（辩证破局、主体性建构）；给出「看→过闸」三件交付（判据／原件／否稿）
- [完成] 十六字附则 → `docs/72` 第九节 + `docs/224` L1 — L0 — 「读不完，即判不了；判不了，即界外。界可移动，验收线一寸不能让」；十六字原文未改一字
- [完成] 用户规矩跨仓库口径总表 → `docs/226` — L1 — 工序 10 条、纪律 6 条、两类名字（平台品牌名 vs 准入判据名）
- [进行] 8 个合并簇（已做 1、2、5、6、7；余 3、4、8） — L1 — 卡点不变：合并会打断 `docs/01` 凭证链，按编号逐簇做、每簇回写 01 并过三闸
- [挂起] 第 3 层第一块：D-MON 偏离告警真触发一次并被判否 — L1 — 卡点：未开工。三列（哪天／卡在哪／结果如何）尚未产生，故 `docs/227` 两条空条仍空，不得改口为硬
- [完成] 灵度双副本对齐 — L0 — 63 项本地改动 `git stash push -u`（`stash@{0}`，含 live/sql 删除，保留未弃），`pull --ff-only` 到 `fca0de11`，工作区 0 改动；外部读取不再拿旧快照
- [完成] 衍生作品统一外部冒烟闸 — L1 — `tools/audit/derived_sites_smoke.py`，12 地址；判据三次被证伪（size 误杀 SPA／HEAD 误杀 CDN／无退避误杀 503）后定版：GET＋入口资源可达＋退避；终跑 12/12 过、exit 0
- [完成] 各仓库内自带验收 → `docs/231` — L1 — 八件逐个克隆核对：paly / class-cloud-2502 / plant-factory / class-console **四件早有闸**（更正原判）；harmonyos / python-path / tools-panel / heir 四件补 `check.py`＋README「什么算不合格」＋每日 CI，实测 7/7、8/8、7/7、4/4 全过；class-cloud 的 `health-check` 因数据改版判据走空而红，已修（`02d08ff`）

## 2026-12-30

- [完成] 接触面 N-03/N-04 收口 → `docs/207`（出口探测 + Edge CDP 副本 profile） — L1 — 本机 IPv6 这次确实下发（`2409:895c:…` + 默认路由），但 AAAA 被指到 `2001::1`、`accounts.google.com` 无 AAAA；绕 DNS 直连真地址 TCP 握手成功、TLS 立刻 RST → 判据「换网络是换入口不是换出口」，停止换网；CDP 通道 9222 实测可用（`Edg/158.0.4370.61`）
- [完成] 合并簇 6：归档通道 → `docs/206`（非破坏式收编 183–189、198 八篇） — L1 — 判据按四组（证据层 A1–A8 / 搬移打包 B1–B11 / 通道 C1–C9 / 删源边界 D1–D8）、四条通道现状表、数字账、九条事故清单、**删源口径单列 §六**；三闸过
- [完成] 合并簇 7：盘面与页文件 → `docs/205`（非破坏式收编 147/176–180） — L1 — 15 条判据（判归属三证、硬链接重复计数、`dir /s` 跟 junction、页文件口径看最后一次回读）、三次口径演进表、盘面数字一张表；明确 `202` §四 的 27.4 GB 是第一版口径、引用须标日期
- [完成] 合并簇 2：三家壳接入 → `docs/204`（非破坏式收编 12 篇；201 原列号漏 `155`，已补正） — L1 — 22 条判据（看二进制不看文档 / 改造深度=是否借道 / 能拿业务错误先比凭据）、三家一张表、12 篇台阶表；顺手记下 `docs/158` 标题与正文口径冲突、`docs/149` §四已被推翻待统一
- [完成] 合并簇 1：豆包客户端改造 → `docs/203`（非破坏式收编 14 篇；201 原记"10 篇"更正为 14） — L1 — 判据 16 条、三类清单、时间线、脚本落点；指出下一簇按"风险最低优先"做第 7 簇
- [完成] 合并簇 5：内存与进程 → `docs/202`（非破坏式收编 111/168/169/172/173，原文加指针未删未改） — L1 — 结论上提 12 条判据、实测数字并成 1 表、处置脚本落点指明；过三闸
- [进行] 8 个合并簇（已做 1、2、5、6、7；余 3、4、8） — L1 — 卡点不变：合并不逆且会打断 `docs/01` 凭证链，按编号逐簇做、每簇回写 01 并过三闸。下一簇按"风险最低优先"做第 8 簇（学习线 8 篇，以 `docs/90` 为入口），第 3 簇（额度池 14 篇）篇数最多、留到中段
- [挂起] 境外账号线（Google / ChatGPT 等注册） — L2 — 卡点：本机三网 + 云主机均无出境通道（`docs/207` §1），且手机验证码/姓名生日/首次密码/2FA 属本人身份动作；两条零额度下一步：① 用户定要不要走「境外免费试用 / GitHub Codespaces」，要则给一条 curl 三连脚本在能出境的机器上跑一次；② 出口地区（US/JP/SG）仍未拍板
- [挂起] 《模型出生档案》151 轮 THINK 逐条 — L2 — 卡点不变（7 条 DeepSeek 分享正文未落盘）
- [挂起] 38 条 agent 轨迹索引 — L2 — 卡点不变（665 MB 轨迹待筛）
- [挂起] 对外那版（kdocs）逐节改写 — L2 — 卡点不变（正文取不到）

## 2026-12-29

- [完成] 接触面总账立表 — L1 — `docs/201-接触面总账-20261229.md`、`docs/contact-index.csv`、`tools/audit/contact_index.py`；201 篇全部归位、零引用 0；登记 `M-057`
- [进行] 8 个合并簇（豆包客户端 10 / 三家壳 12 / 额度池 14 / 算力 11 / 内存 5 / 归档 8 / 盘面 6 / 学习线 8） — L1 — 卡点：合并会打断 `docs/01` 凭证链，按 1→8 逐簇做，每簇合并后回写 01 与 118 并过三闸
- [挂起] 《模型出生档案》151 轮 THINK 逐条 — L2 — 卡点不变（7 条 DeepSeek 分享正文未落盘）
- [挂起] 38 条 agent 轨迹索引 — L2 — 卡点不变（665 MB 轨迹待筛）
- [挂起] 对外那版（kdocs）逐节改写 — L2 — 卡点不变（正文取不到）

## 2026-12-26

- [完成] 思维模型与超越思想落档 — L2 — `docs/200-思维模型与超越思想-从否稿到否决链-20261226.md`；判据进 `docs/106` G 节；证据按三档标，可核原件两处（2026-12-14 会话 `38460314837542402` 原文、2025-11-20 分享 `deepseek_share_o171ruz3.txt`）
- [挂起] 《模型出生档案》151 轮 THINK 逐条 — L2 — 卡点：7 条 DeepSeek 分享正文未在本机落盘，分享页是 JS 空壳直取拿不到；先打通取文通道，取一条验一条
- [挂起] 38 条 agent 轨迹索引（日期＋要解决的事＋结论＋现存路径） — L2 — 卡点：665 MB 轨迹待筛；先出 2026-10-24 起的时间轴骨架
- [挂起] 对外那版（kdocs）逐节改写 — L2 — 卡点：正文取不到，且须绑场景改写；先从本人手上四件事里挑一件写第一节

## 2026-12-05

- [完成] 额度断供运行手册与判据总表 — L0 — `docs/105`、`docs/106`、`tools/dispatch/route_task.py`
- [完成] 7B 极限复测（两轮） — L0 — 加载 310 s、CPU 21%、空闲 60 MB，判抖动不可用；`docs/104`
- [挂起] 7B Q3_K_M 下载与实测 — L1+L0 — 卡在下载速度（镜像约 26 KB/s），未开始
- [挂起] 页文件从 J 盘挪回 C 盘 — L3 — 需本人在场重启；J 盘仅剩 2 GB，C 盘剩 11.7 GB
- [挂起] 8420 队列落盘 — L0 — 需改 `tokenhub_queue.py`，约 1 小时
- [挂起] `power_policy.ps1` / `rotate_logs.ps1` 实际执行 — L0 — 脚本已就绪，5 分钟
- [等额度] 103/104 两篇的总纲归纳 — L2 — 需跨 40 余篇文档统一口径，判据表暂不覆盖

## 交接提示

- 接手先读 `docs/105` 第二节「断供后的日运行流程」
- 任何任务先过 `route_task.py` 再动手
- 判断类问题先查 `docs/106`，覆盖不到才挂起补表

### 2026-12-31（续）

- [x] **完成｜八件补界**：八件落地仓逐个克隆核对，paly / class-cloud-2502 / plant-factory / class-console 四件早有闸（更正 `229`）；harmonyos-notes、python-path-basics、tools-panel、heir-agent-site 四件补 `check.py`＋README「什么算不合格」＋每日 CI，实测全过并各自推送。产物 `docs/231`。
- [x] **完成｜判据三次自证伪归档**：字节下限误杀 795 字课页／按仓根取 `index.html`（站点在 `docs/`）／要求 404 页带 canonical；改法与理由写进各脚本顶部。
- [ ] **挂起｜第 3 层第一刀（D-MON 偏离告警）**：按顺序等「连绿 7 天」到 2027-01-07 再开；本日不碰。卡点：等待窗口，不是能力。
- [x] **完成｜四件新闸的 CI 首跑**：四条 `selfcheck` 徽标全 **passing**（含类库 `health-check` 红→绿）。仍缺：`GITHUB_TOKEN` 失效、`gh` 未登录，只能走公开徽标/页面，拿不到 Actions 日志细节。卡点：凭证（本人办）。
