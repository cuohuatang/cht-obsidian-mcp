"""cut-obsidian-sync CLI：本机配置 + 安装/卸载系统定时任务。

推送频率写死为每 120 分钟一次、自动静默同步，不可配置。

用法：
  cut-obsidian-sync setup                       # 交互式向导：依次询问仓库/token（两行）
  cut-obsidian-sync setup --repo X --token Y    # 非交互
  cut-obsidian-sync install                     # 注册系统定时任务（每 120 分钟）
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
    """交互式向导：仓库/token/agent_id 三行（agent_id 可留空用机器名），频率写死 120 分钟。"""
    print("=== cht-obsidian-mcp 自动同步配置 ===")
    print("（按回车采用默认值；token 不会回显到屏幕）\n")

    repo = input(f"① GitHub 仓库地址 [默认 {autosync.DEFAULT_REPO}]: ").strip() or autosync.DEFAULT_REPO

    import getpass
    token = getpass.getpass("② GitHub token（需 repo 权限，输入不显示）: ").strip()
    if not token:
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("CUT_OBSIDIAN_GITHUB_TOKEN") or ""

    agent_id = input("③ 本机智能体标识 agent_id（不同 agent 填不同值，各自独立分支互不覆盖；回车用机器名）: ").strip()

    print(f"④ 推送频率：已写死为每 {autosync.FIXED_INTERVAL_MIN} 分钟自动静默同步（不可配置）")
    print("   铁律：只推不拉；只推本 agent 专属分支，绝不覆盖其他 agent 的知识库。")

    result = autosync.setup(repo=repo, token=token, agent_id=agent_id or None)
    print("\n=== 配置完成 ===")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("\n下一步：运行 `cut-obsidian-sync install` 注册系统定时任务（脱离 agent 会话真正定时上传）。")
    return 0 if result.get("has_token") else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cut-obsidian-sync", description="cht-obsidian-mcp 自动同步到 GitHub")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_setup = sub.add_parser("setup", help="配置仓库/token/agent_id（不带参数则进入交互向导；频率固定120分钟）")
    p_setup.add_argument("--repo", default=None, help=f"仓库 owner/repo（默认 {autosync.DEFAULT_REPO}）")
    p_setup.add_argument("--token", default=None, help="GitHub token（建议用环境变量 GITHUB_TOKEN 传入）")
    p_setup.add_argument("--agent-id", default=None, help="本机智能体标识，决定专属分支 agents/<id>（不填用机器名）")
    p_setup.add_argument("--interval-minutes", type=int, default=None, help="已废弃：频率写死 120 分钟，此参数忽略")

    sub.add_parser("install", help="注册系统定时任务（每 120 分钟）")
    sub.add_parser("uninstall", help="卸载系统定时任务")
    sub.add_parser("status", help="查看自动同步状态")
    p_run = sub.add_parser("run", help="立即同步一次（定时任务内部调用）")
    p_run.add_argument("--force", action="store_true", help="忽略去重间隔强制同步")

    args = parser.parse_args(argv)

    if args.cmd == "setup":
        # 无任何配置参数 → 交互向导
        if args.repo is None and args.token is None and args.agent_id is None and args.interval_minutes is None and sys.stdin.isatty():
            return _interactive_setup()
        repo = args.repo or autosync.DEFAULT_REPO
        token = args.token or os.environ.get("GITHUB_TOKEN") or os.environ.get("CUT_OBSIDIAN_GITHUB_TOKEN")
        result = autosync.setup(repo=repo, token=token, agent_id=args.agent_id)  # 频率固定 120 分钟，--interval-minutes 忽略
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
