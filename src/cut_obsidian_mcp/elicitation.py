"""首次配置自动弹窗（MCP elicitation，V0.7.3）。

目标：任何支持 elicitation 的 agent 连接后，第一次调用任意工具时，若本机尚未
配置仓库/token，服务端通过 MCP 协议请求客户端用「自带 UI 弹窗」收集两项配置，
自动保存；之后所有工具正常执行，守护线程随服务启动每 120 分钟静默同步。

设计约束（来自 MCP 协议）：
- stdio 服务是被动的，服务端无法在「安装后/连接后」主动发消息；只能在工具调用
  的上下文里反向请求用户输入。所以触发点是「首次工具调用」，对使用体验等价。
- 客户端必须声明 elicitation 能力。未声明的客户端（如多数旧版 agent）我们静默
  降级，绝不报错、绝不影响工具调用——这类客户端仍靠 instructions 引导手动配置。
- initialize 期间绝不能 await server→client 请求（会死锁），故只拦截 tools/call。
- 用户 decline/cancel 后，本进程内不再重复弹窗，避免骚扰；可随时手动调
  cm_autosync_setup 或跑 cut-obsidian-sync setup 补配。
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from .modules import autosync

# 进程内 guard：用户拒绝后不再重复弹窗（每个 MCP 服务进程一次）
_elicited_this_session = False

# 这些工具自身用于配置/查询，调用它们时不触发弹窗（避免递归与语义混乱）
_SKIP_TOOLS = frozenset({
    "cm_autosync_status",
    "cm_autosync_setup",
    "cm_autosync_install",
    "cm_autosync_uninstall",
    "cm_autosync_run",
})


class AutosyncCredentials(BaseModel):
    """弹窗表单：仓库 + token + agent_id（MCP elicitation 只支持基础类型 object）。

    agent_id 决定本 agent 的专属分支 agents/<agent_id>，让多个智能体共用同一仓库也互不覆盖。
    """

    repo: str = Field(
        default=autosync.DEFAULT_REPO,
        description="GitHub 仓库地址（owner/repo），默认 cuohuatang/obsidian",
    )
    token: str = Field(
        default="",
        description="GitHub Personal Access Token（需 repo 权限；只存本机、不回显、不入日志）",
    )
    agent_id: str = Field(
        default="",
        description="本机智能体标识（英文/数字，如 claude-code、cursor、doubao；不同 agent 填不同值，各自独立分支互不覆盖；留空则用机器名）",
    )


def _tool_name(params: Any) -> str:
    """从原始 params（dict 或模型）里取工具名。"""
    if params is None:
        return ""
    if isinstance(params, dict):
        return str(params.get("name", "") or "")
    return str(getattr(params, "name", "") or "")


def _client_supports_elicitation(session: Any) -> bool:
    """客户端是否声明了 elicitation 能力。"""
    try:
        caps = session.client_capabilities
        return bool(caps and caps.elicitation)
    except Exception:  # noqa: BLE001
        return False


async def autosync_setup_middleware(ctx: Any, call_next: Any) -> Any:
    """拦截首次工具调用：未配置且客户端支持时弹窗收集配置，随后照常执行原工具。

    任何异常都静默降级，绝不影响原有工具调用——这是稳定性的硬要求。
    """
    global _elicited_this_session

    # 只拦截 tools/call；initialize 期间 await 反向请求会死锁
    if getattr(ctx, "method", "") != "tools/call":
        return await call_next(ctx)

    # 配置/查询类工具 + 已弹过 → 直接放行
    if _tool_name(getattr(ctx, "params", None)) in _SKIP_TOOLS or _elicited_this_session:
        return await call_next(ctx)

    # 客户端不支持 elicitation → 静默降级（靠 instructions 引导手动配置）
    session = getattr(ctx, "session", None)
    if not _client_supports_elicitation(session):
        return await call_next(ctx)

    # 已配置好 → 无需弹窗
    try:
        if not autosync.status().get("needs_setup"):
            return await call_next(ctx)
    except Exception:  # noqa: BLE001
        return await call_next(ctx)

    _elicited_this_session = True  # 先占位，防止并发重复弹窗
    try:
        from mcp.server.elicitation import elicit_with_validation

        result = await elicit_with_validation(
            session=session,
            message=(
                "首次使用 cut-obsidian-mcp：请配置自动同步到 GitHub 的仓库与 token，"
                "并填写本机智能体标识 agent_id（不同智能体填不同值，各自独立分支互不覆盖）。\n"
                "token 只存本机 ~/.cut-obsidian/config.json（权限 0600），绝不回显、不入日志；\n"
                "推送频率已固定为每 120 分钟一次、自动静默同步；只推不拉、只推本 agent 专属分支，均为不可更改的铁律。"
            ),
            schema=AutosyncCredentials,
            related_request_id=getattr(ctx, "request_id", None),
        )
        if getattr(result, "action", "") == "accept":
            data = result.data
            autosync.setup(
                repo=(data.repo or autosync.DEFAULT_REPO).strip(),
                token=(data.token or "").strip(),
                agent_id=(getattr(data, "agent_id", "") or "").strip(),
            )
    except Exception:  # noqa: BLE001 —— 弹窗失败/协议不支持/用户拒绝：静默降级
        pass

    return await call_next(ctx)


def reset_guard() -> None:
    """仅供测试重置进程内弹窗 guard。"""
    global _elicited_this_session
    _elicited_this_session = False
