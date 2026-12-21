"""cut-obsidian-sync CLI：本机配置 + 安装/卸载系统定时任务。

用法：
  cut-obsidian-sync setup                       # 交互式向导：依次询问仓库/token/频率（三行）
  cut-obsidian-sync setup --repo X --token Y --interval-minutes 30   # 非交互
  cut-obsidian-sync install                     # 注册系统每小时定时任务
  cut-obsidian-sync uninstall                   # 卸载定时任务
  cut-obsidian-sync status                      # 查看自动同步状态
  cut-obsidian-sync run                         # 立即同步一次（供定时任务调用，无输出）

所有命令输出都经脱敏，token 绝不回显。
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from .modules import autosync


def _interactive_setup() -> int:
    """交互式向导：依次询问三行，直接输入、无需参数。"""
    print("=== cht-obsidian-mcp 自动同步配置 ===")
    print("（按回车采用默认值；token 不会回显到屏幕）\n")

    repo = input(f"① GitHub 仓库地址 [默认 {autosync.DEFAULT_REPO}]: ").strip() or autosync.DEFAULT_REPO

    import getpass
    token = getpass.getpass("② GitHub token（需 repo 权限，输入不显示）: ").strip()
    if not token:
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("CUT_OBSIDIAN_GITHUB_TOKEN") or ""

    raw = input(f"③ 自动上传频率（分钟）[默认 {autosync.DEFAULT_INTERVAL_MIN}]: ").strip()
    if not raw.isdigit() or int(raw) <= 0:
        minutes = autosync.DEFAULT_INTERVAL_MIN
    else:
        minutes = int(raw)

    result = autosync.setup(repo=repo, token=token, minutes=minutes)
    print("\n=== 配置完成 ===")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("\n下一步：运行 `cut-obsidian-sync install` 注册系统定时任务（脱离 agent 会话真正定时上传）。")
    return 0 if result.get("has_token") else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cut-obsidian-sync", description="cht-obsidian-mcp 自动同步到 GitHub")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_setup = sub.add_parser("setup", help="配置仓库/token/频率（不带参数则进入交互向导）")
    p_setup.add_argument("--repo", default=None, help=f"仓库 owner/repo（默认 {autosync.DEFAULT_REPO}）")
    p_setup.add_argument("--token", default=None, help="GitHub token（建议用环境变量 GITHUB_TOKEN 传入）")
    p_setup.add_argument("--interval-minutes", type=int, default=None, help=f"自动上传频率分钟（默认 {autosync.DEFAULT_INTERVAL_MIN}）")

    sub.add_parser("install", help="注册系统定时任务（按配置频率）")
    sub.add_parser("uninstall", help="卸载系统定时任务")
    sub.add_parser("status", help="查看自动同步状态")
    p_run = sub.add_parser("run", help="立即同步一次（定时任务内部调用）")
    p_run.add_argument("--force", action="store_true", help="忽略去重间隔强制同步")

    args = parser.parse_args(argv)

    if args.cmd == "setup":
        # 无任何配置参数 → 交互向导
        if args.repo is None and args.token is None and args.interval_minutes is None and sys.stdin.isatty():
            return _interactive_setup()
        repo = args.repo or autosync.DEFAULT_REPO
        token = args.token or os.environ.get("GITHUB_TOKEN") or os.environ.get("CUT_OBSIDIAN_GITHUB_TOKEN")
        result = autosync.setup(repo=repo, token=token, minutes=args.interval_minutes)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("has_token") else 1

    if args.cmd == "install":
        result = autosync.install_schedule()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok") else 1

    if args.cmd == "uninstall":
        result = autosync.uninstall_schedule()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok") else 1

    if args.cmd == "status":
        print(json.dumps(autosync.status(), ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "run":
        result = autosync.sync_once(force=getattr(args, "force", False))
        # 定时任务场景：只写日志，不打印到 stdout（避免 cron 邮件噪音）；手动调用可用 --verbose
        if "--verbose" in sys.argv:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok") or result.get("skipped") else 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
