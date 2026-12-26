"""AgentPilot 教练嫁接模块测试（V0.8.1）：省 token 闭环、试错统计、双铁律、工具注册。"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from cut_obsidian_mcp import config
from cut_obsidian_mcp.modules import agentpilot
from cut_obsidian_mcp.server import mcp
from cut_obsidian_mcp.storage import vault


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """隔离 vault / 索引 / 配置，初始化空库。"""
    root = tmp_path / "vault"
    monkeypatch.setattr(config, "VAULT_PATH", root)
    monkeypatch.setattr(config, "INDEX_PATH", tmp_path / "index.sqlite")
    monkeypatch.setattr(config, "APP_DIR", tmp_path / "app")
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "app" / "config.json")
    monkeypatch.setattr(vault, "VAULT_PATH", root)
    monkeypatch.setattr(vault, "INDEX_PATH", tmp_path / "index.sqlite")
    vault.init_vault()
    return root


def test_brief_empty_vault_graceful(env):
    """空库也能生成简报，不报错、本地零成本。"""
    b = agentpilot.brief("提升项目性能", agent="claude-code")
    assert b["cost"] == "local_only"
    assert b["agent"] == "claude-code"
    assert "提升项目性能" in b["brief"]
    assert "预算提示" in b["brief"]
    assert b["evidence"]["memories"] == 0


def test_trial_log_and_policy_closed_loop(env):
    """试错记录 → 策略统计 → 下一步建议，形成闭环。"""
    r1 = agentpilot.trial_log("方案A-缓存", "命中率提升", True, cost_tokens=100, agent="claude-code")
    r2 = agentpilot.trial_log("方案A-缓存", "再次有效", True, cost_tokens=80, agent="claude-code")
    r3 = agentpilot.trial_log("方案B-重写", "越改越慢", False, cost_tokens=500, agent="claude-code")
    assert all(r["ok"] for r in (r1, r2, r3))
    assert all(r["path"].startswith("01-流水账/") for r in (r1, r2, r3))

    pol = agentpilot.policy(agent="claude-code")
    assert pol["total_trials"] == 3
    by_app = {x["approach"]: x for x in pol["approaches"]}
    assert by_app["方案A-缓存"]["success_rate"] == 1.0
    assert by_app["方案A-缓存"]["recommend"] == "keep"
    assert by_app["方案B-重写"]["success_rate"] == 0.0
    assert by_app["方案B-重写"]["recommend"] == "drop"

    nm = agentpilot.next_move("优化性能", budget=4, agent="claude-code")
    assert nm["decision"] == "continue"
    assert nm["allocations"][0]["approach"] == "方案A-缓存"
    assert nm["cost"] == "local_only"


def test_brief_uses_failed_trials_as_avoid_list(env):
    """失败试错进入简报的「必避坑」，实现不重复烧 token。"""
    agentpilot.trial_log("死磕旧方案", "反复失败", False, agent="doubao")
    b = agentpilot.brief("修 bug", agent="doubao")
    assert "已失败尝试" in b["brief"]
    assert "死磕旧方案" in b["brief"]
    assert b["evidence"]["failed_trials"] == 1


def test_next_move_no_history(env):
    """无历史数据时建议低成本试探，不臆断。"""
    nm = agentpilot.next_move("新任务", budget=3)
    assert nm["decision"] == "explore"
    assert nm["cost"] == "local_only"


def test_trial_log_rejects_empty_approach(env):
    assert agentpilot.trial_log("", "无方向", True)["ok"] is False


def test_doctor_ready_and_optional_cli(env):
    """核心项就绪即可用；未装 AgentPilot 本体不影响本地教练。"""
    d = agentpilot.doctor()
    assert d["ready"] is True
    names = {c["name"] for c in d["checks"]}
    assert {"vault", "index", "agent_id", "target_branch", "trials", "agentpilot_cli"} <= names
    assert "agentpilot://usage" == d["usage"]


def test_install_guide_and_usage_text():
    g = agentpilot.install_guide()
    assert "HKUDS/AgentPilot" in g
    assert "省 token" in g or "教练" in g
    u = agentpilot.usage_text()
    assert "cm_agentpilot_brief" in u
    assert "只推不拉" in u and "互不覆盖" in u


def test_agentpilot_tools_and_resource_registered():
    tools = {t.name for t in mcp._tool_manager.list_tools()}
    expected = {
        "cm_agentpilot_brief", "cm_agentpilot_next_move", "cm_agentpilot_trial_log",
        "cm_agentpilot_policy", "cm_agentpilot_doctor", "cm_agentpilot_install",
    }
    assert expected <= tools, f"缺失工具: {expected - tools}"
    resources = {str(r.uri) for r in mcp._resource_manager.list_resources()}
    assert "agentpilot://usage" in resources


def test_tool_count_is_44():
    # V0.8.0 38 工具 + V0.8.1 新增 6 个 cm_agentpilot_* = 44
    assert len(mcp._tool_manager.list_tools()) == 44


def test_dual_iron_laws_intact():
    """嫁接不得破坏双铁律：无 pull 工具、分支隔离。"""
    names = {t.name for t in mcp._tool_manager.list_tools()}
    assert "cm_github_pull" not in names
    assert config.agent_branch("claude-code") == "agents/claude-code"
