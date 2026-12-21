"""⑧ GitHub 仓库单向推送模块（V0.8：只推不拉 + 每 Agent 分支隔离）。

流程：智能体工作时 cm_brain_finalize / cm_github_push / 自动同步把 vault 的
markdown 笔记**单向推送**到 GitHub 仓库（默认 cuohuatang/obsidian）中该 agent
的专属分支 agents/<agent_id>。本地 vault 是唯一真相源；GitHub 仓库只是知识库
存放地，插件**永不拉取**其内容。

两条铁律（V0.8）：
- 只推不拉：没有 pull / fetch 内容的操作；push 用 --force 让远端严格等于本地。
- 互不覆盖：每个 agent 只推自己的 agents/<agent_id> 分支，独占分支，force 也
  不会覆盖其他 agent 的知识库。agent_id 冲突时靠各自 config 显式区分。

设计约束：
- token 只存本地 0600 config.json / 环境变量，绝不出现在返回、日志与 README；
- 所有 git 输出经 _redact 脱敏后才返回给调用方；
- 支持 file:// 与本地目录 remote（用于离线/测试，不注入 token）；
- 纯 subprocess 调系统 git：无额外依赖、免第三方库。
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any

from .. import config

_TIMEOUT_SEC = 60


def _git_available() -> bool:
    try:
        subprocess.run(["git", "--version"], capture_output=True, timeout=10, check=False)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def _redact(text: str, cred: dict[str, str]) -> str:
    token = cred.get("token", "")
    if token:
        text = text.replace(token, "***")
    return text


def _vault_git_dir() -> Path:
    return config.VAULT_PATH / ".git"


def _ensure_repo() -> dict[str, Any]:
    """幂等：vault 根 git init + 兜底身份，返回 vault 路径。"""
    if not _git_available():
        raise RuntimeError("系统未安装 git，无法同步 GitHub。请先安装 git。")
    config.VAULT_PATH.mkdir(parents=True, exist_ok=True)
    if not _vault_git_dir().exists():
        _run(["git", "init"], cwd=config.VAULT_PATH)
    # 兜底身份（用户可自行覆盖）
    _run(["git", "config", "user.name", "cut-obsidian-bot"], cwd=config.VAULT_PATH, check=False)
    _run(["git", "config", "user.email", "bot@cut-obsidian.local"], cwd=config.VAULT_PATH, check=False)
    return {"vault_path": str(config.VAULT_PATH)}


def _git_env(cred: dict[str, str]) -> dict[str, str] | None:
    """配置了 SSH 私钥时，为 git 子进程注入 GIT_SSH_COMMAND（V0.5：无 token 也能推）。"""
    key = (cred.get("ssh_key") or "").strip()
    if not key or not Path(key).is_file():
        return None
    cmd = (
        f"ssh -i {key} -o IdentitiesOnly=yes "
        "-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null"
    )
    env = dict(os.environ)
    env["GIT_SSH_COMMAND"] = cmd
    return env


def _run(args: list[str], cwd: Path, check: bool = True, cred: dict[str, str] | None = None) -> tuple[str, str]:
    """执行 git 命令；返回 (stdout, stderr)，均经 token 脱敏。"""
    try:
        proc = subprocess.run(
            args, cwd=cwd, capture_output=True, text=True, timeout=_TIMEOUT_SEC, check=False,
            env=_git_env(cred) if cred else None,
        )
    except subprocess.SubprocessError as exc:  # timeout / OSError
        raise RuntimeError(f"git 执行失败：{exc}") from exc
    out = proc.stdout or ""
    err = proc.stderr or ""
    if cred:
        out = _redact(out, cred)
        err = _redact(err, cred)
    if check and proc.returncode != 0:
        raise RuntimeError(err.strip() or f"git 命令失败：{' '.join(args[:3])} …")
    return out, err


def _remote_url(cred: dict[str, str]) -> str:
    """构造 remote URL：私有仓库带 token；本地/file 仓库直接使用。"""
    repo = (cred.get("repo") or "").strip()
    if not repo:
        raise RuntimeError("未配置 GitHub 仓库。请先 cm_github_setup(repo, token, branch) 或设置环境变量。")
    if repo.startswith(("file://", "/", "./", "../")) or "://" in repo or repo.startswith("git@"):
        return repo  # 本地路径或已是完整 URL，直接使用
    # V0.4 修复：owner/repo 形式此前被原样返回导致 remote 绑定失败
    if re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        token = (cred.get("token") or "").strip()
        if token:
            return f"https://x-access-token:{token}@github.com/{repo}.git"
        # V0.5：无 token 但配了 SSH 私钥时走 git@ 协议（仓库需部署对应公钥）
        ssh_key = (cred.get("ssh_key") or "").strip()
        if ssh_key:
            return f"git@github.com:{repo}.git"
        raise RuntimeError(
            "未配置 GitHub 推送凭证。请用 GitHub 登录授权，或在控制台「出库 → 高级」填写 Token / SSH 私钥（不会外泄）。"
        )
    return repo


def setup(repo: str, token: str, branch: str = "main", agent_id: str | None = None) -> dict[str, Any]:
    """配置 GitHub 仓库并绑定 remote（token 只写本地 0600 文件）。

    agent_id 决定本 agent 的专属分支 agents/<agent_id>，多 agent 互不覆盖（不填用机器名）。
    """
    kwargs: dict[str, Any] = {"repo": repo, "token": token, "branch": branch}
    if agent_id and agent_id.strip():
        kwargs["agent_id"] = agent_id.strip()
    cred = config.save_credentials(**kwargs)
    _ensure_repo()
    url = _remote_url(cred)
    out, _ = _run(["git", "remote", "get-url", "origin"], cwd=config.VAULT_PATH, check=False)
    if out.strip():
        _run(["git", "remote", "set-url", "origin", url], cwd=config.VAULT_PATH, cred=cred)
    else:
        _run(["git", "remote", "add", "origin", url], cwd=config.VAULT_PATH, cred=cred)
    resolved = config.resolve_agent_id(cred)
    return {
        "repo": cred["repo"], "branch": cred["branch"], "remote": "origin",
        "agent_id": resolved, "target_branch": config.agent_branch(resolved),
        "note": "token 已存入本地 0600 配置；推送只到本 agent 专属分支，只推不拉、互不覆盖。",
    }


def push(message: str = "") -> dict[str, Any]:
    """把 vault 的 markdown commit + **强制推送到本 agent 专属分支**（只推不拉 + 互不覆盖）。

    两条铁律：
    - 只推不拉：不 pull/fetch，--force 让远端本分支严格等于本地 vault；
    - 互不覆盖：目标是 agents/<agent_id>，本 agent 独占该分支，force 不影响他人。
    本地 vault 是唯一真相源，GitHub 仓库只是知识库存放地。无变更则跳过。
    """
    cred = config.load_credentials()
    _ensure_repo()
    _remote_url(cred)  # 校验仓库/凭证已配置
    out, _ = _run(["git", "status", "--porcelain"], cwd=config.VAULT_PATH, cred=cred)
    if not out.strip():
        return {"pushed": False, "message": "无待提交变更", "changed_files": 0,
                "agent_id": config.resolve_agent_id(cred), "branch": config.agent_branch(cred=cred)}
    changed = len([l for l in out.splitlines() if l.strip()])
    msg = (message or "cut-obsidian 第二大脑实时同步").strip()
    _run(["git", "add", "-A"], cwd=config.VAULT_PATH, cred=cred)
    _run(["git", "commit", "-m", msg], cwd=config.VAULT_PATH, cred=cred, check=False)
    agent_id = config.resolve_agent_id(cred)
    branch = config.agent_branch(agent_id)  # agents/<agent_id>，独占分支
    # 只推不拉 + 互不覆盖：--force 只作用于本 agent 的专属分支
    push_args = ["git", "push", "--force", "origin", f"HEAD:{branch}"]
    out_p, _ = _run(push_args, cwd=config.VAULT_PATH, cred=cred)
    return {
        "pushed": True,
        "message": msg,
        "changed_files": changed,
        "agent_id": agent_id,
        "branch": branch,
        "output": (out_p or "").strip()[:400],
    }


def status() -> dict[str, Any]:
    """本地与远程差异概览（不含 token）。"""
    cred = config.load_credentials()
    has_repo = bool((cred.get("repo") or "").strip())
    _ensure_repo()
    out, _ = _run(["git", "status", "--porcelain"], cwd=config.VAULT_PATH, cred=cred, check=False)
    local_changes = len([l for l in out.splitlines() if l.strip()])
    agent_id = config.resolve_agent_id(cred)
    branch = config.agent_branch(agent_id)
    ahead = behind = 0
    if has_repo:
        # behind：远端领先本地（HEAD..origin/agent_branch 的数量）
        try:
            out_b, _ = _run(["git", "rev-list", "--count", f"HEAD..origin/{branch}"], cwd=config.VAULT_PATH, cred=cred, check=False)
            behind = int(out_b.strip()) if out_b.strip().isdigit() else 0
        except Exception:  # noqa: BLE001 —— 远端未建立时忽略
            behind = 0
        # ahead：本地领先远端（origin/agent_branch..HEAD 的数量）
        try:
            out_a, _ = _run(["git", "rev-list", "--count", f"origin/{branch}..HEAD"], cwd=config.VAULT_PATH, cred=cred, check=False)
            ahead = int(out_a.strip()) if out_a.strip().isdigit() else 0
        except Exception:  # noqa: BLE001
            ahead = 0
    return {
        "repo": cred.get("repo", ""),
        "agent_id": agent_id,
        "branch": branch,  # agents/<agent_id>：本 agent 专属，互不覆盖
        "target_branch": branch,
        "local_changes": local_changes,
        "ahead_local": ahead,  # 本地领先远端（未推送）
        "behind_remote": behind,  # 仅本地缓存引用估算；插件只推不拉，不 fetch 远端内容
        "has_remote": has_repo,
        "sync_mode": "push_only",  # 铁律一：单向推送，本地 vault 是真相源
        "isolation": "per_agent_branch",  # 铁律二：每 agent 独立分支，互不覆盖
    }
