"""自动同步模块测试：默认仓库、去重、凭证、CLI、工具注册。"""

from __future__ import annotations

import json

import pytest

from cut_obsidian_mcp import __version__
from cut_obsidian_mcp.modules import autosync
from cut_obsidian_mcp.server import mcp


def test_default_repo_constant():
    assert autosync.DEFAULT_REPO == "cuohuatang/obsidian"
    assert autosync.DEFAULT_INTERVAL_MIN == 60
    assert autosync.min_interval_sec() < autosync.interval_sec()


def test_ensure_default_repo(monkeypatch, tmp_path):
    cfg = {"repo": "", "branch": "main", "token": ""}
    monkeypatch.setattr(autosync.config, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(autosync.config, "APP_DIR", tmp_path)

    def fake_save(**kw):
        cfg.update(kw)
        return dict(cfg)

    monkeypatch.setattr(autosync.config, "load_credentials", lambda: dict(cfg))
    monkeypatch.setattr(autosync.config, "save_credentials", fake_save)

    r = autosync.ensure_default_repo()
    assert r["repo"] == "cuohuatang/obsidian"
    assert r["has_token"] is False


def test_ensure_default_repo_keeps_existing(monkeypatch, tmp_path):
    cfg = {"repo": "me/other", "branch": "dev", "token": "t"}
    monkeypatch.setattr(autosync.config, "APP_DIR", tmp_path)

    def fake_save(**kw):
        raise AssertionError("已有仓库不应被覆盖")

    monkeypatch.setattr(autosync.config, "load_credentials", lambda: dict(cfg))
    monkeypatch.setattr(autosync.config, "save_credentials", fake_save)
    r = autosync.ensure_default_repo()
    assert r["repo"] == "me/other"


def test_sync_once_without_credentials_skips(monkeypatch, tmp_path):
    monkeypatch.setattr(autosync.config, "APP_DIR", tmp_path)
    monkeypatch.setattr(autosync.config, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(autosync.config, "load_credentials", lambda: {"repo": "cuohuatang/obsidian", "branch": "main"})
    monkeypatch.setattr(autosync.config, "save_credentials", lambda **kw: dict(kw))
    r = autosync.sync_once()
    assert r["ok"] is False
    assert r["skipped"] is True
    assert "凭证" in r["reason"]


def test_sync_once_dedup(monkeypatch, tmp_path):
    import time
    state = {"last_sync_ts": time.time(), "last_sync": "now", "last_result": "pushed"}
    monkeypatch.setattr(autosync.config, "APP_DIR", tmp_path)
    monkeypatch.setattr(autosync, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(autosync, "_read_state", lambda: dict(state))
    called = {"n": 0}

    def fake_run(*a, **k):
        called["n"] += 1
        return "", ""

    monkeypatch.setattr(autosync.github_sync, "_run", fake_run)
    monkeypatch.setattr(autosync.github_sync, "_ensure_repo", lambda: {"vault_path": "x"})
    monkeypatch.setattr(autosync.config, "load_credentials", lambda: {"repo": "cuohuatang/obsidian", "token": "t", "branch": "main"})

    r = autosync.sync_once()
    assert r["skipped"] is True
    assert called["n"] == 0  # 去重时不触碰 git


def test_interval_minutes_from_config(monkeypatch):
    monkeypatch.delenv("CUT_OBSIDIAN_AUTOSYNC_MINUTES", raising=False)
    monkeypatch.setattr(autosync.config, "load_credentials", lambda: {"autosync_minutes": 15})
    assert autosync.interval_minutes() == 15
    assert autosync.interval_sec() == 900


def test_interval_minutes_env_override(monkeypatch):
    monkeypatch.setenv("CUT_OBSIDIAN_AUTOSYNC_MINUTES", "5")
    monkeypatch.setattr(autosync.config, "load_credentials", lambda: {"autosync_minutes": 15})
    assert autosync.interval_minutes() == 5  # 环境变量优先


def test_cron_expr_follows_interval(monkeypatch):
    monkeypatch.setattr(autosync, "interval_minutes", lambda: 15)
    assert autosync._cron_expr() == "*/15 * * * *"
    monkeypatch.setattr(autosync, "interval_minutes", lambda: 60)
    assert autosync._cron_expr() == "0 * * * *"
    monkeypatch.setattr(autosync, "interval_minutes", lambda: 120)
    assert autosync._cron_expr() == "0 */2 * * *"


def test_setup_stores_interval(monkeypatch):
    saved = {}

    def fake_save(**kw):
        saved.update(kw)
        return {"repo": kw.get("repo", ""), "branch": kw.get("branch", "main"), "has_token": bool(kw.get("token"))}

    monkeypatch.setattr(autosync.config, "save_credentials", fake_save)
    monkeypatch.setattr(autosync, "interval_minutes", lambda: 30)
    r = autosync.setup(repo="cuohuatang/obsidian", token="t", minutes=30)
    assert saved["autosync_minutes"] == 30
    assert r["interval_minutes"] == 30


def test_setup_rejects_zero_interval(monkeypatch):
    r = autosync.setup(minutes=0)
    assert r["ok"] is False
    assert "分钟" in r["error"]


def test_status_needs_setup_false_with_token(monkeypatch, tmp_path):
    monkeypatch.setattr(autosync.config, "APP_DIR", tmp_path)
    monkeypatch.setattr(autosync.config, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(autosync, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(autosync.config, "load_credentials", lambda: {"repo": "x/y", "token": "secret"})
    monkeypatch.setattr(autosync, "_probe_schedule", lambda: {"installed": False, "method": "test"})
    s = autosync.status()
    assert s["needs_setup"] is False
    assert s["setup_prompt"] == ""
    assert "secret" not in str(s)


def test_setup_never_returns_token(monkeypatch, tmp_path):
    monkeypatch.setattr(autosync.config, "APP_DIR", tmp_path)
    monkeypatch.setattr(
        autosync.config, "save_credentials",
        lambda **kw: {"repo": kw.get("repo", ""), "branch": kw.get("branch", "main"), "has_token": bool(kw.get("token"))},
    )
    r = autosync.setup(token="supersecret")
    assert "supersecret" not in json.dumps(r)
    assert r["has_token"] is True


def test_status_contains_default_repo(monkeypatch, tmp_path):
    monkeypatch.setattr(autosync.config, "APP_DIR", tmp_path)
    monkeypatch.setattr(autosync.config, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(autosync, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(autosync.config, "load_credentials", lambda: {"repo": "", "branch": "main"})
    monkeypatch.setattr(autosync, "_probe_schedule", lambda: {"installed": False, "method": "test"})
    s = autosync.status()
    assert s["default_repo"] == "cuohuatang/obsidian"
    assert s["interval_minutes"] == 60
    assert s["needs_setup"] is True  # 无 token → 触发首次配置引导
    assert "cm_autosync_setup" in s["setup_prompt"]
    assert "daemon" in s and "system_schedule" in s


def test_all_autosync_tools_registered():
    tools = {t.name for t in mcp._tool_manager.list_tools()}
    for name in ("cm_autosync_status", "cm_autosync_setup", "cm_autosync_install", "cm_autosync_uninstall", "cm_autosync_run"):
        assert name in tools


def test_tool_count_is_39():
    assert len(mcp._tool_manager.list_tools()) == 39


def test_version_bumped():
    assert __version__ == "0.7.1"


def test_sync_once_binds_remote_when_missing(monkeypatch, tmp_path):
    """首次同步时若 origin 未绑定，应自动绑定（否则 push 报 origin 不存在）。"""
    calls = []

    def fake_run(args, cwd, check=True, cred=None):
        calls.append(args)
        if args[:2] == ["git", "remote"] and args[2] == "get-url":
            return "", ""  # 未绑定
        return "", ""

    monkeypatch.setattr(autosync.config, "APP_DIR", tmp_path)
    monkeypatch.setattr(autosync, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(autosync, "LOCK_FILE", tmp_path / "lock")
    monkeypatch.setattr(autosync, "_read_state", lambda: {})
    monkeypatch.setattr(autosync, "_write_state", lambda s: None)
    monkeypatch.setattr(autosync.github_sync, "_run", fake_run)
    monkeypatch.setattr(autosync.github_sync, "_ensure_repo", lambda: {"vault_path": "x"})
    monkeypatch.setattr(autosync.github_sync, "_remote_url", lambda c: "file:///tmp/r.git")
    monkeypatch.setattr(autosync.github_sync, "push", lambda m="": {"pushed": True, "changed_files": 1})
    monkeypatch.setattr(autosync.config, "load_credentials", lambda: {"repo": "file:///tmp/r.git", "branch": "main"})

    autosync.sync_once(force=True)
    assert any(args[:2] == ["git", "remote"] and args[2] == "add" for args in calls), calls


def test_sync_exe_includes_run_subcommand(monkeypatch):
    """定时任务命令必须带 run 子命令，否则 CLI 报缺参数。"""
    monkeypatch.setattr(autosync.shutil, "which", lambda name: "/usr/local/bin/cut-obsidian-sync" if name == "cut-obsidian-sync" else None)
    cmd = autosync._sync_exe()
    assert cmd.endswith(" run"), f"定时任务命令缺少 run 子命令: {cmd}"


def test_install_cron_command_has_run(monkeypatch, tmp_path):
    """无 crontab 时给出的手动命令也必须带 run。"""
    monkeypatch.setattr(autosync.config, "APP_DIR", tmp_path)
    monkeypatch.setattr(autosync, "LOG_FILE", tmp_path / "autosync.log")
    monkeypatch.setattr(autosync.platform, "system", lambda: "Linux")
    monkeypatch.setattr(autosync.shutil, "which", lambda name: None)  # 无 crontab、无 cut-obsidian-sync
    r = autosync.install_schedule()
    assert r["ok"] is False
    assert "autosync_cli run" in r["manual"], r


def test_cli_setup_output_no_token(monkeypatch, tmp_path, capsys):
    from cut_obsidian_mcp import autosync_cli
    monkeypatch.setattr(autosync, "setup", lambda **kw: {"repo": kw.get("repo"), "branch": "main", "has_token": bool(kw.get("token"))})
    rc = autosync_cli.main(["setup", "--token", "leaky-token"])
    out = capsys.readouterr().out
    assert "leaky-token" not in out
    assert rc == 0


def test_interactive_wizard_collects_three_fields(monkeypatch, capsys):
    """交互向导三行：仓库(input) / token(getpass) / 频率(input)。"""
    import builtins
    import getpass
    from cut_obsidian_mcp import autosync_cli

    answers = iter(["my/repo", "25"])
    monkeypatch.setattr(builtins, "input", lambda prompt="": next(answers))
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": "mytoken123")
    captured = {}

    def fake_setup(**kw):
        captured.update(kw)
        return {"repo": kw.get("repo"), "branch": "main", "interval_minutes": 30, "has_token": True}

    monkeypatch.setattr(autosync_cli.autosync, "setup", fake_setup)
    rc = autosync_cli._interactive_setup()
    out = capsys.readouterr().out
    assert rc == 0
    assert captured["repo"] == "my/repo"
    assert captured["token"] == "mytoken123"
    assert captured["minutes"] == 25
    assert "mytoken123" not in out  # token 不回显
