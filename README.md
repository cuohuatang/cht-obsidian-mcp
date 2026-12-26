# cut-obsidian-mcp

一体化 **第二大脑** MCP 服务器：**自动记忆 + 自动总结 + 踩坑本(errlore式) + 纠错台账(AgentRecall式) + Obsidian 嫁接(obsidian-mcp式) + 会话交接(session-handoff式) + 技能沉淀(session-to-skill式) + GitHub 私有仓库实时同步 + Harness² 外壳优化（递归优化提示词/护栏/记忆/工具指导）**。
免费、免 API key、纯本地，一套工具接入所有支持 MCP 的 Agent（Claude Code / Cursor / Codex / OpenCode / Gemini CLI / 豆包工作台等）。

> 当前状态：**V0.8.1**（44 工具，GitHub 仓库 `cuohuatang/cht-obsidian-mcp`；自动同步默认目标仓库 `cuohuatang/obsidian`）。
> **V0.8.1 嫁接 AgentPilot 策略教练**（HKUDS/AgentPilot，MIT）：把「给现有 Agent 当教练、省 token」用第二大脑本地免 key 落地——开工前 `cm_agentpilot_brief` 拿「下一步建议+必避坑+预算提示」，配合 `cm_agentpilot_next_move` / `trial_log` / `policy` 形成「尝试→反馈→下一步」闭环，纯本地统计不花 token。同生态定位：AgentPilot=教练省 token、Hermes=常驻自治框架、Songe=本地模型空闲蒸馏适配器，三者互补。
> **两条铁律（V0.8，不可更改）**：① **只推不拉**——插件只把本地 vault 的 markdown 笔记**单向推送**到 GitHub 知识库仓库，**永不从仓库拉取内容**，本地 vault 是唯一真相源，远端只是接收端（已移除 `cm_github_pull`）；② **互不覆盖**——每个 agent 只推送到自己的专属分支 `agents/<agent_id>`（如 `agents/claude-code`、`agents/doubao`），独占分支，force push 绝不覆盖其他 agent 的知识库。
> 自动同步：守护线程随服务启动，**推送频率写死每 120 分钟一次、自动静默**；首次配置仓库 + token + 可选 agent_id（不填用机器名），支持 **MCP elicitation 自动弹窗**（agent 首次调用工具时若未配置，自动弹原生表单收集，客户端需支持该能力；不支持则退回 `cut-obsidian-sync setup` 向导）；详见[通用接入配置.md](通用接入配置.md)第五节。
> V0.3 核心 = **第二大脑 + 云端推送**：智能体工作时后台自动消化其各分类项目 → 提炼/总结/萃取成工作流 → 打标签 → 双链 → 单向上传 GitHub 仓库。（V0.8 起为纯推送 + 每 agent 独立分支模型，多智能体共用仓库互不覆盖。）
> V0.5 起提供**云端多用户版**（GitHub OAuth 登录、每用户隔离、即存即推、即焚），V0.6 **嫁接 Harness²**（Google Research 递归 Agent Harness 优化框架）：`cm_harness2_*` 7 工具 + `cm_doctor` 自体检，优化经验闭环沉淀回第二大脑；V0.8.1 **嫁接 AgentPilot 策略教练**（HKUDS/AgentPilot）：`cm_agentpilot_*` 6 工具，本地免 key 省 token 闭环。完整设计见 [DESIGN.md](DESIGN.md)，版本记录见 [CHANGELOG.md](CHANGELOG.md)，第三方署名见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 快速开始

```bash
pip install -e ".[dev]"
cut-obsidian-mcp        # 以 MCP 服务器运行（stdio）
python -m pytest -q         # 跑测试（22 项全过）
```

## 接入（所有 Agent 同一份 JSON）

```json
{
  "mcpServers": {
    "cut-obsidian": {
      "command": "uvx",
      "args": ["cut-obsidian-mcp"],
      "env": {
        "CUT_OBSIDIAN_VAULT_PATH": "D:/Obsidian/你的库/vault",
        "CUT_OBSIDIAN_GITHUB_REPO": "你的账号/cut-obsidian-brain",
        "CUT_OBSIDIAN_GITHUB_TOKEN": "你的私有仓库 token"
      }
    }
  }
}
```

Claude Code：`claude mcp add cut-obsidian -- uvx cut-obsidian-mcp`，或写入 `.mcp.json`。

环境变量均可编辑：`CUT_OBSIDIAN_HOME`、`CUT_OBSIDIAN_VAULT_PATH`、`CUT_OBSIDIAN_INDEX_PATH`、`CUT_OBSIDIAN_GITHUB_REPO/TOKEN/BRANCH`、`CUT_OBSIDIAN_AGENT_ID`（本机智能体标识，决定专属分支 `agents/<id>`，多个 agent 填不同值即互不覆盖）。token 也可经 `cm_github_setup` 写入本地 0600 文件，不强制放环境变量。

## 工具一览（44 个）

| 模块 | 工具 |
|---|---|
| 记忆 | `cm_memory_save` `cm_memory_recall` `cm_memory_search` |
| 总结 | `cm_summarize` `cm_summary_weekly` |
| 踩坑本 | `cm_lesson_add` `cm_lesson_inject` |
| 纠错台账 | `cm_correction_log` `cm_correction_verify` `cm_correction_check` |
| Obsidian | `cm_vault_init` `cm_obsidian_read` `cm_obsidian_write` |
| 会话交接 | `cm_handoff_create` `cm_handoff_list` `cm_handoff_resume` |
| 技能沉淀 | `cm_skill_suggest` `cm_skill_propose` |
| **GitHub 单向推送（V0.8，只推不拉 + 每 agent 分支隔离）** | `cm_github_setup` `cm_github_push` `cm_github_status` |
| **第二大脑（V0.3）** | `cm_brain_process` `cm_brain_finalize` `cm_brain_moc` `cm_brain_status` |
| **自体检（V0.6）** | `cm_doctor` |
| **Harness² 嫁接（V0.6）** | `cm_harness2_doctor` `cm_harness2_demo` `cm_harness2_setup` `cm_harness2_check` `cm_harness2_run` `cm_harness2_judge` `cm_harness2_report`（另提供 `harness2://usage` 资源） |
| **每 120 分钟自动静默同步（V0.7）** | `cm_autosync_status` `cm_autosync_setup` `cm_autosync_install` `cm_autosync_uninstall` `cm_autosync_run` |
| **AgentPilot 策略教练（V0.8.1，本地免 key）** | `cm_agentpilot_brief` `cm_agentpilot_next_move` `cm_agentpilot_trial_log` `cm_agentpilot_policy` `cm_agentpilot_doctor` `cm_agentpilot_install`（另提供 `agentpilot://usage` 资源） |

## V0.3 核心玩法：第二大脑 + GitHub 私有仓库实时同步

```
① 开工前   cm_memory_recall + cm_correction_check + cm_lesson_inject（agent=你的智能体）
② 工作中   cm_memory_save / cm_lesson_add / cm_correction_log（带 agent + category 分类项目）
③ 会话结束 cm_brain_finalize(agent=..., push=true) —— 一条命令：
           周总结 → 技能建议 → 消化管线（聚类→提炼→工作流页→打标签→双链→MOC）
           → 实时 push 到 GitHub 私有仓库
④ 单向上传 任意 Agent 的笔记实时 push 到自己的专属分支 agents/<agent_id>（只推不拉、互不覆盖）；
           本地 vault 即真相源，远端本分支严格镜像本地（如需在 Obsidian 里查看，可自行用 obsidian-git 拉取，与本插件无关）
```

- **多 Agent 分空间**：每个智能体用自己的 `agent` 标识记录，第二大脑按 Agent 隔离记忆、按 `category` 聚合分类项目；
- **后台自动消化**：`cm_brain_process` 把窗口内未消化素材按共同标签聚类，自动提炼工作流步骤/规则/失败处理，生成 04-经验总结 主题页（frontmatter 含 type/category/status/confidence/knowledge_expire_date=+180天/last_updated/source/tags），原素材打"已消化"标签并双链回源；
- **MOC 导航**：06-第二大脑/<agent>/MOC.md 按分类自动聚合全部工作流页，Obsidian 图谱即第二大脑；
- **安全**：GitHub token 只存本地 0600 文件/环境变量，所有 git 输出脱敏，绝不外泄。

## V0.2 核心：静默提炼工作流 → 生成 skill

```
每次会话结束：cm_summarize 沉淀要点 → cm_skill_suggest 检查重复工作流
→ 同一主题≥2次即自动提示："需要我把『×××』静默提炼成一个 skill 吗？"
→ 用户同意后 cm_skill_propose 从历史记录真实提炼：
   工作流步骤 + 规则（踩坑本）+ 失败处理（纠错台账）+ 来源双链
   → 生成 SKILL.md 草稿（只展示不写盘，推荐 ~/.agents/skills/<name>/SKILL.md）
```

## 检索（混合）

默认 **hybrid = BM25（SQLite FTS5）+ TF-IDF 向量余弦**（纯本地、无外部模型），结果带 `method: bm25/hybrid/vector` 字段可审计；中文经 jieba 分词。

## 数据（Obsidian 唯一真相源）

```
~/.cut-obsidian/vault/           ← markdown 真相源（Obsidian 直接打开）
├── 01-流水账/          ← 记忆（按 agent/category 打标）
├── 02-踩坑本/          ← 踩坑本（errlore 式，含 [[双链]] 回源）
├── 03-纠错台账/        ← 纠错台账（AgentRecall 式，含 [[双链]] 回源）
├── 04-经验总结/        ← 工作流主题页（消化管线自动生成）
├── 05-交接/            ← 六段式会话交接
└── 06-第二大脑/<agent>/MOC.md   ← MOC 导航（V0.3 自动聚合）
~/.cut-obsidian/index.sqlite   ← 检索索引（FTS5 + 向量缓存，可重建）
```

双链约定：`cm_lesson_add(..., links=["01-流水账/2026-10-09"])`、`cm_correction_log(..., links=[...])` → 写入 frontmatter 并在正文渲染 `[[...]]`；消化管线自动给工作流页生成 `[[相对路径|标题]]` 双链，Obsidian 图谱互通。

## 许可

MIT © cuohuatang
