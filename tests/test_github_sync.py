"""V0.3 GitHub 私有仓库同步测试：本地 bare 仓库模拟远端，验证 setup/push/status/脱敏。"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from cut_obsidian_mcp import config
from cut_obsidian_mcp.modules import github_sync
from cut_obsidian_mcp.storage import vault

FAKE_TOKEN = "ghp_TEST_TOKEN_123456"


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """隔离环境：vault + 本地 bare 远端 + config.json 落到 tmp。"""
    root = tmp_path / "vault"
    remote = tmp_path / "remote.git"
    monkeypatch.setattr(vault, "VAULT_PATH", root)
    monkeypatch.setattr(vault, "INDEX_PATH", tmp_path / "index.sqlite")
    monkeypatch.setattr(config, "VAULT_PATH", root)
    monkeypatch.setattr(config, "INDEX_PATH", tmp_path / "index.sqlite")
    monkeypatch.setattr(config, "APP_DIR", tmp_path / "app")
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "app" / "config.json")
    vault.init_vault()
    subprocess.run(["git", "init", "--bare", str(remote)], capture_output=True, check=True)
    return root, remote


def test_setup_and_push_roundtrip(env: tuple[Path, Path]) -> None:
    root, remote = env
    setup = github_sync.setup(repo=str(remote), token=FAKE_TOKEN, branch="main")
    assert setup["repo"] == str(remote)
    assert "token" not in " ".join(map(str, setup.values())) or FAKE_TOKEN not in str(setup)
    # 写入一条笔记后 push
    vault.write_note(
        "01-流水账/2026-10-23-000001.md",
        "测试：云端同步内容",
        {"note_id": "mem-sync-1", "title": "同步测试", "type": "memory", "tags": ["测试"], "agent": "claude-code"},
    )
    result = github_sync.push(message="V0.3 同步测试")
    assert result["pushed"] is True
    assert result["changed_files"] >= 1
    # 远端 bare 应有 commit（git init --bare 默认 HEAD 可能是 master，用 --all 覆盖）
    head = subprocess.run(
        ["git", "log", "--all", "--oneline", "-1"], cwd=remote, capture_output=True, text=True, check=False
    ).stdout
    assert head.strip(), "远端应存在首个 commit"
    # 二次 push 无变更 → 跳过
    again = github_sync.push()
    assert again["pushed"] is False


def test_status_after_push(env: tuple[Path, Path]) -> None:
    root, remote = env
    github_sync.setup(repo=str(remote), token=FAKE_TOKEN)
    vault.write_note(
        "01-流水账/2026-10-23-000002.md",
        "第二条同步内容",
        {"note_id": "mem-sync-2", "title": "同步二", "type": "memory", "tags": [], "agent": "codex"},
    )
    github_sync.push(message="status 测试")
    st = github_sync.status()
    assert st["repo"] == str(remote)
    assert st["local_changes"] == 0
    assert st["has_remote"] is True
    assert FAKE_TOKEN not in str(st), "status 不得泄漏 token"
    # 再写一条 → local_changes=1
    vault.write_note(
        "01-流水账/2026-10-23-000003.md",
        "未推送内容",
        {"note_id": "mem-sync-3", "title": "未推送", "type": "memory", "tags": [], "agent": "codex"},
    )
    st2 = github_sync.status()
    assert st2["local_changes"] == 1


def test_redact_never_leaks_token(env: tuple[Path, Path]) -> None:
    cred = {"token": FAKE_TOKEN}
    assert FAKE_TOKEN not in github_sync._redact(f"错误信息含 {FAKE_TOKEN} 结尾", cred)  # noqa: SLF001
    assert "***" in github_sync._redact(f"错误信息含 {FAKE_TOKEN}", cred)  # noqa: SLF001


def test_push_uses_force_and_no_pull_function(monkeypatch: pytest.MonkeyPatch, env: tuple[Path, Path]) -> None:
    """V0.7.4 只推不拉：push 必须带 --force，且模块不再提供 pull。"""
    assert not hasattr(github_sync, "pull"), "不应再有 pull() 函数"
    root, remote = env
    github_sync.setup(repo=str(remote), token=FAKE_TOKEN)
    vault.write_note(
        "01-流水账/2026-10-23-000004.md",
        "force 推送测试",
        {"note_id": "mem-force-1", "title": "force", "type": "memory", "tags": [], "agent": "codex"},
    )
    calls: list[list[str]] = []
    real_run = github_sync._run

    def spy_run(args, *a, **k):
        calls.append(args)
        return real_run(args, *a, **k)

    monkeypatch.setattr(github_sync, "_run", spy_run)
    github_sync.push(message="force 测试")
    push_calls = [c for c in calls if c[:2] == ["git", "push"]]
    assert push_calls and "--force" in push_calls[0], f"push 应带 --force：{push_calls}"
    assert not any(c[:2] == ["git", "pull"] for c in calls), "不得执行 git pull"
    assert not any(c[:2] == ["git", "fetch"] for c in calls), "不得执行 git fetch"


def test_force_push_overrides_diverged_remote(env: tuple[Path, Path]) -> None:
    """远端本 agent 分支领先（分叉）时，--force 仍能让本地覆盖本分支（单向推送核心行为）。"""
    root, remote = env
    github_sync.setup(repo=str(remote), token=FAKE_TOKEN, agent_id="codex")
    vault.write_note(
        "01-流水账/2026-10-23-000005.md",
        "本地真相源",
        {"note_id": "mem-force-2", "title": "本地", "type": "memory", "tags": [], "agent": "codex"},
    )
    github_sync.push(message="本地首次推送")
    # 模拟远端本 agent 分支被推进了一步（分叉）：直接在裸仓库另一个分支制造内容
    clone = env[0].parent / "other-clone"
    subprocess.run(["git", "clone", str(remote), str(clone)], capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "other@x.com"], cwd=clone, capture_output=True)
    subprocess.run(["git", "config", "user.name", "other"], cwd=clone, capture_output=True)
    (clone / "remote-only.md").write_text("远端独有内容", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=clone, capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "远端分叉"], cwd=clone, capture_output=True, check=True)
    subprocess.run(["git", "push", "origin", "HEAD:agents/codex"], cwd=clone, capture_output=True, check=False)
    # 本地再写一条并 force push → 应成功，远端本分支回到本地镜像
    vault.write_note(
        "01-流水账/2026-10-23-000006.md",
        "本地覆盖远端",
        {"note_id": "mem-force-3", "title": "覆盖", "type": "memory", "tags": [], "agent": "codex"},
    )
    result = github_sync.push(message="force 覆盖")
    assert result["pushed"] is True, f"force push 应成功：{result}"
    # 远端本 agent 分支不应再有那个 remote-only 文件（被本地镜像覆盖）
    ls = subprocess.run(["git", "ls-tree", "-r", "--name-only", "agents/codex"], cwd=remote, capture_output=True, text=True).stdout
    assert "remote-only.md" not in ls, "force push 后远端本分支应等于本地，不含远端独有文件"


def test_agent_branches_do_not_overwrite_each_other(monkeypatch, tmp_path) -> None:
    """V0.8 铁律二：两个 agent 推到同一仓库的不同分支，互不覆盖。"""
    remote = tmp_path / "multi.git"
    subprocess.run(["git", "init", "--bare", str(remote)], capture_output=True, check=True)

    def agent_vault(name: str, note: str) -> Path:
        v = tmp_path / f"vault-{name}"
        v.mkdir(parents=True)
        subprocess.run(["git", "init"], cwd=v, capture_output=True, check=True)
        subprocess.run(["git", "config", "user.email", "a@b.c"], cwd=v, capture_output=True)
        subprocess.run(["git", "config", "user.name", name], cwd=v, capture_output=True)
        (v / "note.md").write_text(note, encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=v, capture_output=True, check=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=v, capture_output=True, check=True)
        subprocess.run(["git", "push", "--force", str(remote), f"HEAD:agents/{name}"], cwd=v, capture_output=True, check=True)
        return v

    agent_vault("claude-code", "claude 的知识库")
    agent_vault("doubao", "豆包的知识库")

    def show(branch: str) -> str:
        return subprocess.run(["git", "show", f"{branch}:note.md"], cwd=remote, capture_output=True, text=True).stdout.strip()

    assert show("agents/claude-code") == "claude 的知识库"
    assert show("agents/doubao") == "豆包的知识库"
    assert show("agents/claude-code") != show("agents/doubao"), "两 agent 内容不得互相覆盖"


def test_branch_is_agent_scoped_and_never_main(monkeypatch, env) -> None:
    """V0.8：push 目标是 agents/<agent_id>，不是 main；status 反映双铁律。"""
    root, remote = env
    github_sync.setup(repo=str(remote), token=FAKE_TOKEN, agent_id="my-agent")
    vault.write_note(
        "01-流水账/2026-10-23-000007.md",
        "分支隔离测试",
        {"note_id": "mem-iso-1", "title": "隔离", "type": "memory", "tags": [], "agent": "my-agent"},
    )
    calls: list[list[str]] = []
    real_run = github_sync._run

    def spy_run(args, *a, **k):
        calls.append(args)
        return real_run(args, *a, **k)

    monkeypatch.setattr(github_sync, "_run", spy_run)
    result = github_sync.push(message="隔离测试")
    push_calls = [c for c in calls if c[:2] == ["git", "push"]]
    assert push_calls and "HEAD:agents/my-agent" in push_calls[0], f"应推到专属分支：{push_calls}"
    assert result["agent_id"] == "my-agent"
    assert result["branch"] == "agents/my-agent"
    st = github_sync.status()
    assert st["sync_mode"] == "push_only"
    assert st["isolation"] == "per_agent_branch"
    assert st["target_branch"] == "agents/my-agent"
