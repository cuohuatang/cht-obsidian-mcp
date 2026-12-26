"""⑪ AgentPilot 教练嫁接模块（V0.8.1）：把 HKUDS/AgentPilot 的「策略教练」接入第二大脑。

AgentPilot（MIT，https://github.com/HKUDS/AgentPilot）的定位是「给现有 Agent 当教练、
省 token」：用一个轻量 9B 策略模型引导前沿模型决定「改什么、下一步试什么、何时投入/
收手避免浪费预算」，核心是 Online Policy Learning + Agent Workspaces + OpenSpace 技能层。

本体是独立 skill / CLI（需 uv sync + Python 3.12 + 9B 策略模型 + 宿主 Agent），本模块
**不重新实现**其策略学习逻辑，而是做 MCP 桥接 + 与第二大脑打通闭环，本地免 API key：
- 第二大脑的记忆/踩坑本/纠错台账/工作流 = AgentPilot 所需的「真实反馈证据」；
- 教练简报(brief) 把开工前该召回的证据压成一份「下一步建议 + 避坑 + 预算提示」，
  让 Agent 不必每次从零推理、反复烧 token——这正是 "Better Next Moves, Fewer Wasted Tokens"
  的本地落地；
- 试错记录(trial) / 策略统计(policy) 实现轻量的「尝试→反馈→下一步」策略学习闭环，
  数据沉淀回第二大脑，随自动同步推到本 agent 的专属分支，遵守双铁律。

设计约束：
- 本地免 key：所有工具纯本地统计/检索，不调用任何外部模型、不产生费用；
- 守双铁律：只推不拉、每 agent 独立分支；trial 记录写进 vault，随 autosync 上传；
- 优雅降级：CLI / skill 缺失时返回安装指引，不抛异常打断会话；
- 保密铁律：凭证只从环境变量/本地配置读取，禁止在输出、日志、文件中回显或外传；
- 输出截断：单次返回超过 MAX_OUTPUT 字符时保留尾部。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import config
from ..storage import vault
from . import brain, corrections, lessons, memory

# ---------------------------------------------------------------- 常量

MAX_OUTPUT = 20000
_TRIAL_KIND = "agentpilot_trial"
_TRIAL_DIR = "01-流水账"  # 与记忆同源，可被 brain 消化、被 autosync 推送

# 真实 AgentPilot skill 的可选 CLI / skill 入口（仅体检与指引用，不转发伪造参数）
_OPTIONAL_CMDS = ("agentpilot", "openspace-mcp")

INSTALL_HINT = (
    "AgentPilot 本体是独立 skill（HKUDS/AgentPilot，MIT），需 Python 3.12 + uv + 9B 策略模型 + 宿主 Agent。\n"
    "把下面这段粘贴给你的 Agent（Codex / Claude Code / WorkBuddy 等），它会自动完成安装：\n\n"
    "  Install AgentPilot as a skill for this agent.\n"
    "  Repository: https://github.com/HKUDS/AgentPilot\n"
    "  Keep my existing configuration and verify the installation.\n\n"
    "安装后在宿主 Agent 里用 /agentpilot（Claude Code / Cursor / CodeBuddy / Hermes）"
    "或 @agentpilot（OpenCode）、$agentpilot（Codex CLI）调用。\n"
    "本插件的 cm_agentpilot_* 工具是本地免 key 的教练闭环，无需安装 AgentPilot 本体即可使用。\n"
    "项目定位：AgentPilot=教练省token，Hermes=常驻自治框架，Songe=本地模型空闲蒸馏适配器，三者互补。"
)

# 常驻指令：随 MCP instructions 送达客户端，让 Agent 开工前先拿教练简报、少烧 token
STANDING_ORDERS = """\
【AgentPilot 教练常驻指令（V0.8.1，本地免 key）】
1. 开工前先调 cm_agentpilot_brief(task=当前任务) 拿一份「下一步建议 + 必避坑 + 预算提示」，
   复用第二大脑已沉淀的证据，避免每次从零推理、重复烧 token。
2. 面对多条可选路径或预算有限时，调 cm_agentpilot_next_move(task, budget) 决定先试哪个、
   何时收手；调 cm_agentpilot_policy() 看各方向历史成功率再分配预算。
3. 一次重要尝试结束后，用 cm_agentpilot_trial(approach, outcome, success) 记录策略与反馈，
   让策略越用越准（数据写回第二大脑，随本 agent 专属分支自动同步）。
4. 双铁律不变：只推不拉、每 agent 独立分支互不覆盖；本教练模块纯本地统计，不调用外部模型、不产生费用。
"""


# ---------------------------------------------------------------- 内部工具


def _clip(text: str) -> str:
    text = (text or "").strip()
    return "...(输出过长已截断，保留尾部)...\n" + text[-MAX_OUTPUT:] if len(text) > MAX_OUTPUT else text


def _safe_call(fn, **kw):
    """任何检索异常都不应压垮教练工具。"""
    try:
        return fn(**kw)
    except Exception:  # noqa: BLE001
        return [] if fn in (memory.recall, corrections.check, vault.recent, vault.search) else {}


def _read_trials(agent: str | None = None) -> list[dict[str, Any]]:
    """从 vault 索引读取全部 trial 记录（含 meta）。"""
    rows = _safe_call(vault.recent, kind=_TRIAL_KIND, top_k=500)
    if agent:
        # recent() 不带 agent 字段，需要读 note meta 过滤
        out = []
        for r in rows:
            try:
                note = vault.read_note_by_id(r["note_id"])
                if note and (note.get("meta", {}).get("agent") or "") == agent:
                    out.append(note)
            except Exception:  # noqa: BLE001
                continue
        return out
    out = []
    for r in rows:
        try:
            note = vault.read_note_by_id(r["note_id"])
            if note:
                out.append(note)
        except Exception:  # noqa: BLE001
            continue
    return out


# ---------------------------------------------------------------- 6 个工具实现


def brief(task: str, agent: str | None = None, category: str | None = None, top_k: int = 5) -> dict[str, Any]:
    """教练简报（省 token 核心）：开工前把第二大脑相关证据压成「下一步建议 + 避坑 + 预算提示」。

    纯本地检索，不调用任何外部模型、不产生费用。
    """
    query = (task or "").strip() or "工作流 经验"
    mems = _safe_call(memory.recall, query=query, top_k=top_k)
    corr = _safe_call(corrections.check, query=query, top_k=3)
    inj = _safe_call(lessons.inject, query=query, top_k=3)
    wfs = _safe_call(vault.search, query=query, kind="workflow", top_k=3)
    trials = _read_trials(agent)

    # 从未成功的试错里提炼「别重复踩的坑」
    wasted = [t for t in trials if t.get("meta", {}).get("success") is False]
    wasted_titles = [t.get("meta", {}).get("approach") or t.get("meta", {}).get("title", "") for t in wasted[:5]]
    wasted_titles = [w for w in wasted_titles if w]

    lines = [f"# AgentPilot 教练简报 · {datetime.now().strftime('%Y-%m-%d %H:%M')}", "", f"任务：{query}", ""]
    lines.append("## ① 已验证做法（可直接复用，省去从零推理）")
    lines += [f"- {m.get('title', '')}" for m in mems if m.get("title")] or ["- （暂无相关记忆）"]
    if wfs:
        lines.append("## ② 相关工作流（第二大脑沉淀）")
        lines += [f"- {w.get('title', '')}" for w in wfs if w.get("title")]
    lines.append("## ③ 必避坑（历史纠错 / 教训）")
    avoid = [c.get("title", "") or c.get("correction", "") for c in corr if isinstance(c, dict)]
    avoid += [f"教训：{h.get('title', '')}" for h in (inj.get("injected") or []) if isinstance(inj, dict) and isinstance(h, dict)]
    avoid += [f"已失败尝试：{w}" for w in wasted_titles]
    lines += [f"- {a}" for a in avoid[:6] if a] or ["- （暂无记录）"]
    lines.append("## ④ 预算提示")
    lines.append("- 先低成本试探：只改一处、跑最小验证，再决定是否放大；重复失败就换方向，别死磕。")
    lines.append("- 本简报纯本地生成，零 token 成本；试错后调 cm_agentpilot_trial 记录，策略会越用越准。")

    return {
        "task": query,
        "agent": agent or config.resolve_agent_id(),
        "brief": _clip("\n".join(lines)),
        "evidence": {
            "memories": len(mems), "workflows": len(wfs),
            "corrections": len(corr), "trials": len(trials), "failed_trials": len(wasted),
        },
        "cost": "local_only",
    }


def next_move(task: str, budget: int = 3, agent: str | None = None, category: str | None = None) -> dict[str, Any]:
    """下一步决策：基于历史试错成功率给出「继续/换方向/收手」建议与预算分配（纯本地统计）。"""
    trials = _read_trials(agent)
    by_approach: dict[str, list[bool]] = defaultdict(list)
    for t in trials:
        meta = t.get("meta", {})
        app = meta.get("approach")
        if app and isinstance(meta.get("success"), bool):
            by_approach[str(app)].append(meta["success"])

    if not by_approach:
        return {
            "decision": "explore",
            "advice": "暂无历史试错数据，先用 1 次低成本试探建立基线，再调 cm_agentpilot_trial 记录结果。",
            "budget": budget,
            "allocations": [],
            "cost": "local_only",
        }

    scored = []
    for app, outcomes in by_approach.items():
        rate = sum(outcomes) / len(outcomes)
        scored.append({"approach": app, "success_rate": round(rate, 2), "trials": len(outcomes)})
    scored.sort(key=lambda x: (-x["success_rate"], x["trials"]))

    best = scored[0]
    if best["success_rate"] >= 0.5:
        decision = "continue"
        advice = f"优先继续「{best['approach']}」（成功率 {best['success_rate']}），把主要预算投给它。"
    else:
        decision = "pivot"
        advice = "历史成功率偏低，建议换方向或先收手复盘，避免继续烧预算；参考 brief 里的避坑清单。"

    # 简单预算分配：成功率越高分得越多，至少给每个方向 1 次
    weights = [max(0.1, s["success_rate"]) for s in scored[:3]]
    total = sum(weights)
    alloc = [{"approach": s["approach"], "trials": max(1, round(budget * w / total))}
             for s, w in zip(scored[:3], weights)]
    return {
        "decision": decision,
        "advice": advice,
        "task": task,
        "budget": budget,
        "allocations": alloc,
        "cost": "local_only",
    }


def trial_log(
    approach: str,
    outcome: str,
    success: bool,
    cost_tokens: int = 0,
    agent: str | None = None,
    category: str | None = None,
) -> dict[str, Any]:
    """记录一次策略试错（策略/结果/是否有效/花费），沉淀回第二大脑供下次决策。"""
    app = (approach or "").strip()
    if not app:
        return {"ok": False, "reason": "approach 不能为空"}
    note_id = f"ap-{uuid.uuid4().hex[:12]}"
    rel = f"{_TRIAL_DIR}/{datetime.now().strftime('%Y-%m-%d-%H%M%S')}-{note_id[3:9]}.md"
    meta = {
        "note_id": note_id,
        "title": f"AgentPilot 试错：{app[:40]}",
        "type": _TRIAL_KIND,
        "tags": ["agentpilot", "trial", "success" if success else "failed"],
        "model": "any",
        "agent": agent or config.resolve_agent_id(),
        "category": category,
        "approach": app,
        "outcome": (outcome or "").strip(),
        "success": bool(success),
        "cost_tokens": int(cost_tokens or 0),
    }
    content = (
        f"## 策略 / 方向\n{app}\n\n"
        f"## 结果\n{(outcome or '').strip() or '（未填）'}\n\n"
        f"## 是否有效\n{'成功' if success else '失败'}\n\n"
        f"## 报告 token 花费\n{cost_tokens}\n"
    )
    vault.write_note(rel, content, meta, overwrite=False)
    return {
        "ok": True, "path": rel, "approach": app, "success": bool(success),
        "note": "已沉淀回第二大脑，随本 agent 专属分支自动同步（只推不拉、互不覆盖）",
    }


def policy(agent: str | None = None, top_k: int = 10) -> dict[str, Any]:
    """策略统计：从历史试错汇总各方向成功率与推荐/弃用建议（纯本地）。"""
    trials = _read_trials(agent)
    by_approach: dict[str, dict[str, Any]] = defaultdict(lambda: {"success": 0, "fail": 0, "tokens": 0})
    for t in trials:
        meta = t.get("meta", {})
        app = meta.get("approach")
        if not app:
            continue
        rec = by_approach[str(app)]
        if meta.get("success") is True:
            rec["success"] += 1
        elif meta.get("success") is False:
            rec["fail"] += 1
        rec["tokens"] += int(meta.get("cost_tokens") or 0)

    rows = []
    for app, r in by_approach.items():
        n = r["success"] + r["fail"]
        rows.append({
            "approach": app, "trials": n,
            "success": r["success"], "fail": r["fail"],
            "success_rate": round(r["success"] / n, 2) if n else 0.0,
            "tokens": r["tokens"],
            "recommend": "keep" if r["success"] > r["fail"] else ("drop" if r["fail"] > r["success"] else "explore"),
        })
    rows.sort(key=lambda x: (-x["success_rate"], -x["trials"]))
    return {
        "agent": agent or config.resolve_agent_id(),
        "total_trials": len(trials),
        "approaches": rows[:top_k],
        "cost": "local_only",
    }


def doctor() -> dict[str, Any]:
    """体检：vault/索引是否就绪、试错记录数、真实 AgentPilot skill 是否安装。"""
    checks: list[dict[str, Any]] = []

    def _add(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": ok, "detail": detail})

    try:
        config.VAULT_PATH.mkdir(parents=True, exist_ok=True)
        _add("vault", True, str(config.VAULT_PATH))
    except OSError as exc:
        _add("vault", False, str(exc))
    _add("index", config.INDEX_PATH.is_file(), str(config.INDEX_PATH) + ("" if config.INDEX_PATH.is_file() else "（首次写入时自动创建）"))
    _add("agent_id", True, config.resolve_agent_id())
    _add("target_branch", True, config.agent_branch())
    trials = _read_trials()
    _add("trials", True, f"{len(trials)} 条策略试错记录")
    installed = [c for c in _OPTIONAL_CMDS if shutil.which(c)]
    _add("agentpilot_cli", bool(installed), "、".join(installed) if installed else "未安装（可选；本地教练工具无需本体即可用）")
    # 仅核心项决定 ready；index 首次写入自愈、AgentPilot 本体为可选增强
    core = {"vault", "agent_id", "target_branch", "trials"}
    return {
        "ready": all(c["ok"] for c in checks if c["name"] in core),
        "checks": checks,
        "install_hint": INSTALL_HINT if not installed else "",
        "usage": "agentpilot://usage",
    }


def install_guide() -> str:
    """返回真实 AgentPilot 安装指引 + 本插件教练闭环用法。"""
    return INSTALL_HINT + "\n\n---\n\n" + STANDING_ORDERS


def usage_text() -> str:
    """AgentPilot 嫁接使用手册（资源 agentpilot://usage）。"""
    path = Path(__file__).resolve().parent.parent / "references" / "agentpilot-usage.md"
    if path.is_file():
        return path.read_text(encoding="utf-8")
    return install_guide()
