# AgentPilot 教练嫁接 · 使用手册

> 对应 `cm_agentpilot_*` 工具（V0.8.1）。本地免 API key，纯检索 + 本地统计，零 token 成本。

## 定位

[HKUDS/AgentPilot](https://github.com/HKUDS/AgentPilot)（MIT）是「给现有 Agent 当教练、省 token」的系统：
用一个轻量 9B 策略模型引导前沿模型决定「改什么、下一步试什么、何时投入或收手」，
核心是 Online Policy Learning + Agent Workspaces + OpenSpace 技能层。

同生态的三个定位（互补，不冲突）：

| 项目 | 定位 |
|---|---|
| **AgentPilot** | 给现有 Agent 当教练、选下一步、省 token |
| **Hermes** | 能常驻干活的完整自治 Agent 框架（NousResearch） |
| **Songe** | 给本地模型在空闲时自动蒸馏变强的适配器（sous-labs） |

## 本插件嫁接了什么

AgentPilot 本体是独立 skill / CLI（需 Python 3.12 + uv + 9B 策略模型 + 宿主 Agent）。
本插件**不重新实现**其策略学习逻辑，而是把它的「教练 + 省 token」理念用第二大脑本地落地：
第二大脑的记忆 / 踩坑本 / 纠错台账 / 工作流就是 AgentPilot 需要的「真实反馈证据」。

| 工具 | 作用 |
|---|---|
| `cm_agentpilot_brief` | 开工前教练简报：召回相关证据，压成「下一步建议 + 必避坑 + 预算提示」 |
| `cm_agentpilot_next_move` | 下一步决策：基于历史成功率给「继续 / 换方向 / 收手」与预算分配 |
| `cm_agentpilot_trial_log` | 记录一次试错（策略/结果/是否有效/花费），沉淀回第二大脑 |
| `cm_agentpilot_policy` | 策略统计：各方向成功率、推荐保留 / 弃用 |
| `cm_agentpilot_doctor` | 体检：vault / 索引 / agent 分支 / 试错数 / 本体是否安装 |
| `cm_agentpilot_install` | 真实 AgentPilot skill 安装指引 + 教练闭环用法 |

## 省 token 闭环（每次会话）

```
开工前  cm_agentpilot_brief(task)         ← 复用历史证据，不从零推理
        ↓
决策    cm_agentpilot_next_move / policy  ← 选方向、分配预算、知道何时收手
        ↓
执行    宿主 Agent 干活（可配合真实 /agentpilot 9B 教练）
        ↓
复盘    cm_agentpilot_trial_log(...)      ← 策略与反馈写回第二大脑
        ↓
同步    autosync 每 120 分钟静默推到 agents/<agent_id>（只推不拉、互不覆盖）
```

## 双铁律（不可更改）

1. **只推不拉**：绝不从 GitHub 仓库拉取内容。
2. **互不覆盖**：每个 agent 推自己的 `agents/<agent_id>` 分支，trial 记录随本分支上传，不碰他人。

本教练模块**纯本地**：不调用任何外部模型、不花 token、不读凭证、不产生网络请求。
