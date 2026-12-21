"""首次配置自动弹窗（MCP elicitation）测试。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from cut_obsidian_mcp import elicitation
from cut_obsidian_mcp.modules import autosync


def _ctx(name: str = "cm_doctor", supports: bool = True, method: str = "tools/call"):
    caps = SimpleNamespace(elicitation=object() if supports else None)
    session = SimpleNamespace(client_capabilities=caps)
    return SimpleNamespace(method=method, params={"name": name}, session=session, request_id=7)


@pytest.fixture(autouse=True)
def _reset_guard():
    elicitation.reset_guard()
    yield
    elicitation.reset_guard()


@pytest.mark.asyncio
async def test_non_tools_call_passes_through(monkeypatch):
    """initialize 等非 tools/call 不拦截（避免死锁）。"""
    calls = []

    async def call_next(ctx):
        calls.append("next")
        return "ok"

    async def no_elicit(**kw):
        raise AssertionError("不应弹窗")

    monkeypatch.setattr("mcp.server.elicitation.elicit_with_validation", no_elicit, raising=False)
    out = await elicitation.autosync_setup_middleware(_ctx(method="initialize"), call_next)
    assert out == "ok" and calls == ["next"]


@pytest.mark.asyncio
async def test_unsupported_client_degrades(monkeypatch):
    """客户端不支持 elicitation → 静默降级，不弹窗、不报错。"""
    calls = []

    async def call_next(ctx):
        calls.append("next")
        return "ok"

    async def no_elicit(**kw):
        raise AssertionError("不支持时不应弹窗")

    monkeypatch.setattr("mcp.server.elicitation.elicit_with_validation", no_elicit, raising=False)
    monkeypatch.setattr(autosync, "status", lambda: {"needs_setup": True})
    out = await elicitation.autosync_setup_middleware(_ctx(supports=False), call_next)
    assert out == "ok" and calls == ["next"]


@pytest.mark.asyncio
async def test_setup_tools_never_trigger(monkeypatch):
    """配置/查询类工具不触发弹窗（避免递归）。"""
    calls = []

    async def call_next(ctx):
        calls.append("next")
        return "ok"

    async def no_elicit(**kw):
        raise AssertionError("配置类工具不应弹窗")

    monkeypatch.setattr("mcp.server.elicitation.elicit_with_validation", no_elicit, raising=False)
    for name in ("cm_autosync_status", "cm_autosync_setup", "cm_autosync_install", "cm_autosync_uninstall", "cm_autosync_run"):
        elicitation.reset_guard()
        out = await elicitation.autosync_setup_middleware(_ctx(name=name), call_next)
        assert out == "ok"
    assert len(calls) == 5


@pytest.mark.asyncio
async def test_first_tool_call_elicits_and_saves(monkeypatch):
    """首次工具调用：未配置 + 支持 → 弹窗，accept 后自动保存配置，然后放行原工具。"""
    saved = {}
    calls = []

    async def call_next(ctx):
        calls.append("next")
        return "doctor-ok"

    async def fake_elicit(**kw):
        assert kw["message"]
        assert kw["schema"] is elicitation.AutosyncCredentials
        return SimpleNamespace(action="accept", data=SimpleNamespace(
            repo="cuohuatang/obsidian", token="ghp_TEST", agent_id="cursor"))

    monkeypatch.setattr("mcp.server.elicitation.elicit_with_validation", fake_elicit, raising=False)
    monkeypatch.setattr(autosync, "status", lambda: {"needs_setup": True})
    monkeypatch.setattr(autosync, "setup", lambda **kw: saved.update(kw) or {"has_token": True})

    out = await elicitation.autosync_setup_middleware(_ctx(), call_next)
    assert out == "doctor-ok" and calls == ["next"]
    assert saved["repo"] == "cuohuatang/obsidian"
    assert saved["token"] == "ghp_TEST"
    assert saved["agent_id"] == "cursor"
    assert "branch" not in saved  # 弹窗不再收集 branch，改收 agent_id


@pytest.mark.asyncio
async def test_decline_does_not_save_and_no_repeat(monkeypatch):
    """用户 decline → 不保存；且本进程后续工具调用不再重复弹窗。"""
    elicit_calls = []

    async def call_next(ctx):
        return "ok"

    async def fake_elicit(**kw):
        elicit_calls.append(kw)
        return SimpleNamespace(action="decline", data=None)

    monkeypatch.setattr("mcp.server.elicitation.elicit_with_validation", fake_elicit, raising=False)
    monkeypatch.setattr(autosync, "status", lambda: {"needs_setup": True})

    def must_not_setup(**kw):
        raise AssertionError("decline 不应保存配置")

    monkeypatch.setattr(autosync, "setup", must_not_setup)
    await elicitation.autosync_setup_middleware(_ctx(), call_next)
    await elicitation.autosync_setup_middleware(_ctx(name="cm_memory_recall"), call_next)
    assert len(elicit_calls) == 1  # 只弹一次


@pytest.mark.asyncio
async def test_already_configured_no_elicit(monkeypatch):
    """已配置 → 不弹窗。"""
    calls = []

    async def call_next(ctx):
        calls.append("next")
        return "ok"

    async def no_elicit(**kw):
        raise AssertionError("已配置不应弹窗")

    monkeypatch.setattr("mcp.server.elicitation.elicit_with_validation", no_elicit, raising=False)
    monkeypatch.setattr(autosync, "status", lambda: {"needs_setup": False})
    out = await elicitation.autosync_setup_middleware(_ctx(), call_next)
    assert out == "ok" and calls == ["next"]


@pytest.mark.asyncio
async def test_elicit_error_degrades_gracefully(monkeypatch):
    """弹窗抛错（协议/客户端问题）→ 静默降级，不影响原工具。"""
    calls = []

    async def call_next(ctx):
        calls.append("next")
        return "ok"

    async def boom(**kw):
        raise RuntimeError("client cannot elicit")

    monkeypatch.setattr("mcp.server.elicitation.elicit_with_validation", boom, raising=False)
    monkeypatch.setattr(autosync, "status", lambda: {"needs_setup": True})
    out = await elicitation.autosync_setup_middleware(_ctx(), call_next)
    assert out == "ok" and calls == ["next"]


def test_credential_schema_primitive_types():
    """MCP elicitation 只支持基础类型 object 表单，含 agent_id。"""
    schema = elicitation.AutosyncCredentials.model_json_schema()
    for f in ("repo", "token", "agent_id"):
        assert schema["properties"][f]["type"] == "string"
