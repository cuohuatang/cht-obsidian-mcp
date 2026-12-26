# CHANGELOG

## 0.8.1 · 2026-12-26
**变更（嫁接 AgentPilot 策略教练，本地免 key 省 token）**
- 参照 V0.6 嫁接 Harness² 的模式，接入 [HKUDS/AgentPilot](https://github.com/HKUDS/AgentPilot)（MIT）「给现有 Agent 当教练、省 token」的理念：
  不重新实现 9B 策略模型逻辑，而是用第二大脑（记忆/踩坑本/纠错台账/工作流）作为「真实反馈证据」做本地免 key 的教练闭环
- 新增 `modules/agentpilot.py` + 6 个 `cm_agentpilot_*` 工具：`brief`（开工前教练简报，压成「下一步建议+必避坑+预算提示」）、
  `next_move`（继续/换方向/收手与预算分配）、`trial_log`（试错记录沉淀回第二大脑）、`policy`（各方向成功率统计）、
  `doctor`（体检）、`install`（真实 AgentPilot skill 安装指引）
- 新增 `agentpilot://usage` 资源（`references/agentpilot-usage.md`）与 `AGENTPILOT_STANDING_ORDERS` 常驻指令（开工前先拿简报、少烧 token）
- `cm_doctor` 增加 `agentpilot_coach` 检查项
- 明确同生态定位：AgentPilot=教练省 token / Hermes=常驻自治框架 / Songe=本地模型空闲蒸馏适配器，三者互补
- 双铁律不变（只推不拉、每 agent 独立分支）；教练模块纯本地统计，不调用外部模型、不花 token、不读凭证
- 工具数 38 → 44；测试 89 → 99 项全绿；真实 MCP 握手验证 44 工具、资源、常驻指令与本地零成本简报

## 0.8.0 · 2026-12-21
**变更（多 Agent 分支隔离，双铁律正式固化）**
- 确立**两条不可更改的铁律**：①只推不拉 ②每个 agent 知识库互不覆盖
- 核心机制：每个 agent 推送到自己的专属分支 `agents/<agent_id>`（如 `agents/claude-code`、`agents/doubao`），
  独占分支，force push 只作用于本分支，绝不覆盖其他 agent 的知识库；全程无 pull/fetch
- 新增 `agent_id` 概念：解析优先级 config.json > 环境变量 `CUT_OBSIDIAN_AGENT_ID` > 机器名；
  `config.resolve_agent_id()` / `config.agent_branch()`，`agent_id` 经 slug 清洗为合法分支名
- `github_sync.push()` / `status()` 与 `autosync.setup()` / `status()` 均支持并返回 `agent_id`、`target_branch`，
  status 新增 `isolation=per_agent_branch`、`sync_mode=push_only`
- `cm_github_setup` / `cm_autosync_setup` 增加 `agent_id` 参数；elicitation 弹窗表单改收仓库+token+agent_id（去掉 branch）；
  CLI `cut-obsidian-sync setup` 增加第三行 agent_id 与 `--agent-id` 参数
- 更新 instructions / 各模块 docstring / README / 通用接入配置.md 为双铁律语义
- 测试 86 → 89 项全绿（新增两 agent 分支互不覆盖、分支为 agent 专属非 main、agent_id 解析三项）；
  真实 MCP 握手验证 38 工具、setup 带 agent_id、status 返回专属分支

## 0.7.4 · 2026-12-21
**变更（单向推送：只推不拉）**
- 定位明确：GitHub 仓库（默认 `cuohuatang/obsidian`）只是**知识库存放地**，插件只把本地 vault 的 markdown 笔记**单向推送**上去，**永不拉取**仓库内容
- `github_sync.push()` 改用 `git push --force`：本地 vault 是唯一真相源，远端严格镜像本地；禁止拉取后普通 push 遇远端领先会失败，force 保证每次推送成功
- 删除 `git pull --rebase`：`autosync.sync_once()` 不再有任何 pull/fetch 操作
- **移除 `cm_github_pull` 工具**，工具数 39 → 38；`cm_github_status` 增加 `sync_mode=push_only`
- 更新 instructions / 各模块 docstring 为「只推不拉」语义
- 测试 84 → 86 项全绿（新增 force 推送覆盖分叉远端、push 带 --force 且无 pull 两项）；MCP 握手验证 38 工具、无 cm_github_pull

## 0.7.3 · 2026-12-21
**新增（首次配置自动弹窗 · MCP elicitation）**
- 新增 middleware `autosync_setup_middleware`：agent 首次调用任意工具时，若本机未配置仓库/token，通过 **MCP elicitation** 请求客户端用自带 UI 弹出原生表单收集 ① 仓库 ② token ③ 分支，并自动保存；随后原工具照常执行。这是 MCP 协议内唯一能触发「agent 原生弹窗」的官方途径
- 客户端支持 elicitation 才弹窗；不支持的客户端静默降级（靠 instructions 引导手动配置），绝不报错、绝不影响工具调用
- 配置/查询类工具（`cm_autosync_*`）不触发弹窗；用户 decline/cancel 后本进程不再重复弹窗
- 全程容错：initialize 阶段不拦截（避免死锁）、弹窗异常静默降级；token 只在表单内收集，保存走本地 0600 文件
- 版本：0.7.2 → 0.7.3；测试 76 → 84 项全绿（新增 8 项 elicitation 测试）；真实 MCP stdio 端到端验证弹窗触发与降级两种路径通过

## 0.7.2 · 2026-12-21
**变更（推送频率写死）**
- 推送频率由可配置改为**写死 120 分钟一次、自动静默同步**，不接受任何配置覆盖
- `interval_minutes()` 固定返回 120，忽略 config 的 `autosync_minutes` 与环境变量 `CUT_OBSIDIAN_AUTOSYNC_MINUTES`
- cron 表达式固定 `0 */2 * * *`，launchd/schtasks 间隔固定 7200 秒；去重窗口联动
- 交互向导从三行改为两行（仓库 + token），不再询问频率；`--interval-minutes` 参数保留但忽略（兼容旧调用）
- `cm_autosync_setup` 去掉 interval_minutes 参数；instructions 与 setup_prompt 改为"频率写死 120 分钟"
- 测试 77 → 75 项全绿

## 0.7.1 · 2026-12-21
**新增（配置向导 + 频率可配置）**
- `cut-obsidian-sync setup` 不带参数进入交互向导，依次询问三行：① GitHub 仓库地址 ② token（getpass 不回显）③ 自动上传频率（分钟）
- 上传频率从硬编码 60 分钟改为可配置：存 `config.json` 的 `autosync_minutes`，`CUT_OBSIDIAN_AUTOSYNC_MINUTES` 环境变量可覆盖；daemon 间隔、去重窗口、cron/launchd/schtasks 表达式全部按频率联动
- `cm_autosync_setup` 增加 `interval_minutes` 参数；`cm_autosync_status` 增加 `needs_setup` + `setup_prompt`，首次连接引导 agent 用界面向用户索要三项配置
- MCP instructions 增加首次配置引导（★标记），任何 agent 连接后自动引导配置
- 修复 `setup()` 参数名遮蔽模块函数的 bug；修复 has_token 判断（读 config 返回的 has_token 字段）
- 测试 70 → 77 项全绿

## 0.7.0 · 2026-12-21
**新增（每小时自动同步）**
- 目标：任何 agent 只要安装本插件，其写入 vault 的记录每小时自动上传到 `cuohuatang/obsidian` 私有仓库
- 新增 `modules/autosync.py`：双保险调度——包内守护线程（agent 会话内存活）+ 系统定时任务（cron/launchd/schtasks，脱离会话）；文件锁 + 55 分钟去重避免双保险撞车；push 前 `pull --rebase` 降低多机并发冲突
- 新增 `cut-obsidian-sync` CLI：`setup`（本机一次配 token，0600 文件）/ `install` / `uninstall` / `status` / `run`（供定时任务调用）
- 新增 5 个 MCP 工具 `cm_autosync_*`；默认仓库 `cuohuatang/obsidian` 写入代码默认值，token 每台机器本地配一次、绝不回显/入日志
- 守护线程所有输出写 `~/.cut-obsidian/autosync.log`，绝不污染 MCP stdio 协议（已用真实客户端握手验证）
- 工具总数 34 → 39；测试 56 → 70 项全绿

**注意**
- 与 obsidian-git 自动 push 二选一，不可同时推同一仓库（避免冲突）；新模式与 Obsidian 客户端解耦

## 0.6.1 · 2026-11-03
**新增（Self Improving 错题本 · WebUI 化）**
- 用户控制台新增第三张主页卡片「🩹 纠错本 · Self Improving」与对应视图，直接映射抖音推广的 Self Improving 技能：
  - 左栏「📌 你纠正过它」：可视化历史纠正（标题列表 + 严重度选择：高=常驻生效 / 中 / 低）
  - 右栏「✅ 下次它自动做到」：已沉淀的纠正/教训，开工前 AI 自动注入套用
  - 视频同款文案：「相当于给 AI 看了个错题本，纠正一次永久生效」
- 新增 `/api/app/corrections`（GET 列出 + POST 记一笔并立即推送），按用户隔离、复用 V0.2 纠错台账 `cm_correction_log` + 踩坑本 `cm_lesson_add` 引擎，未绑仓库时返回明确 400
- 说明：Self Improving 的核心能力（结构化纠正 + 永久生效 + 开工自动套用）cht-obsidian 自 V0.2 即内置（纠错台账 AgentRecall 式 + 踩坑本 errlore 式），本次为将其搬到 WebUI 让用户可见可用

## 0.6.0 · 2026-10-25
**新增（Harness² 嫁接）**
- 移植 cuohuatang/harness2（Apache-2.0，Google Research Harness² 框架的 MCP 封装）为内置模块 `modules/harness.py`：
  - `cm_harness2_doctor/demo/setup/check/run/judge/report` 7 工具：包装 Harness² 6 个 CLI 入口（递归优化 sweep：先 dry_run 预览 → max_tasks=1 小跑 → judge → report），CLI 缺失时返回安装指引而非报错；单次输出超 2 万字符自动截断
  - `cm_doctor`：cht-obsidian 自身一键体检（vault 可写 / config 0600 / git / 索引 / GitHub 同步配置 / Harness² CLI），分级报告 + 修复建议
  - `harness2://usage` MCP 资源：完整使用手册随连接可取
  - MCP instructions 增加 Harness² 常驻指令（触发时机 / 成本闸门 / 参数一致性 / 故障处理 / 闭环沉淀 / 保密铁律）
- 经验闭环：优化循环产出的"被采纳外壳 + 有证据经验"经 cm_memory_save / cm_lesson_add 沉淀回第二大脑（记忆库 × 优化器）
- 新增 `scripts/harness2_doctor.sh` 裸机体检脚本与 `THIRD_PARTY_NOTICES.md` 署名文件

**变更**
- 工具总数 26 → 34；测试 39 → 56 项全绿；版本 0.5.1 → 0.6.0
- 定位说明：云端多用户版默认不装 Harness² CLI（每用户需自带模型凭证），完整功能在本地 stdio 模式使用

## 0.5.1 · 2026-10-24
**新增**
- 用户控制台改版「入库/出库」双卡片：📥 入库（✍️ 手动记录 / 🤖 从 Agent 采集 / 💬 从微信采集，自动拆条即存即推），📤 出库（仓库绑定 / 立即推送 / 钥匙管理）
- 出库高级区支持自定义推送凭证：`/api/app/key` 保存 GitHub Token 或 SSH 私钥（0600 保密、格式校验、整体替换）；无 token 时 `github_sync` 自动走 git@ SSH 协议并注入 `GIT_SSH_COMMAND`
- 采集入库接口 `/api/app/import`：Agent 源递归提取 JSON 文本、微信源按空行/日期自动切分，单次上限 50 条
- 部署包补入 `deploy.sh` 一键部署脚本与部署 README

**修复**
- 入库接口字段对齐前端（`text`/`content` 双兼容），响应补 `imported` 计数

**变更**
- 版本 0.5.0 → 0.5.1；测试 35 → 39 项全绿

## 0.3.0 · 2026-10-23
**新增**
- 第二大脑模块（6 个新工具）：`cm_brain_process` 一键消化管线（收集→聚类→提炼→工作流页→打标签→双链→MOC）、`cm_brain_finalize` 会话终结一键（周总结+技能建议+消化+上传）、`cm_brain_moc`、`cm_brain_status`
- GitHub 私有仓库实时同步（4 个新工具）：`cm_github_setup/push/pull/status`，token 仅存本地 0600 文件，输出全程脱敏
- 多 Agent 分空间：`agent`/`category` 参数（记忆/踩坑/纠错），第二大脑按 Agent 隔离并聚合
- 06-第二大脑 目录 + MOC 导航页（Obsidian 双链自动聚合）

**修复**
- 正式安装与源码开发分离：开发期回退 editable 安装

**变更**
- 工具总数 18 → 26；版本 0.3.0

## 0.2.0 · 2026-10-11
**新增**
- 会话交接 3 工具（六段式 handoff，未答问题转问）；技能沉淀 2 工具（suggest 自动提示 + propose 真实提炼草稿）

**修复**
- read_note_by_id 兼容 ID/路径；memory.save 同日覆盖改为独立文件

**变更**
- 工具总数 13 → 18

## 0.1.0 · 2026-10-08
**新增**
- 13 工具：记忆（jieba+FTS5 中文检索、BM25+TF-IDF 混合）、踩坑本、纠错台账、经验总结（纯规则）、Obsidian 嫁接（vault 默认 ~/.cuohuatang/vault 可编辑、双链约定）
- GitHub 公开仓库发布，tag v0.1.0
