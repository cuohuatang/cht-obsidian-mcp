"""自动同步模块（每 120 分钟把 vault 增量静默推送到 GitHub 仓库，双铁律）。

两条铁律（V0.8，不可破坏）：
- 铁律一「只推不拉」：本地 vault 是唯一真相源，仓库只是知识库接收端；绝不 pull/fetch
  远端内容。
- 铁律二「互不覆盖」：每个 agent 只推自己的 agents/<agent_id> 专属分支，force 只作用于
  本分支，绝不覆盖其他 agent 的知识库。agent_id 来源：config > 环境变量 > 机器名。

设计要点：
- 频率写死 120 分钟，不可配置；推送全程静默（不写 stdout/stderr，日志脱敏）。
- 双保险：包内守护线程（agent 会话内存活）+ 系统定时任务（脱离会话，每 120 分钟）。
- 去重：文件锁 + last_sync 时间戳，MIN_INTERVAL 内不重复推送，避免 daemon 与 cron 撞车。
- 安全：daemon 绝不写 stdout/stderr（MCP 走 stdio 协议，任何输出都会破坏握手）；
  日志写文件且经 token 脱敏。
- 默认仓库：cuohuatang/obsidian（可用环境变量或 setup 覆盖）；token 每台机器本地配一次。

跨平台：cron(Linux) / launchd(macOS) / schtasks(Windows)；文件锁 fcntl(POSIX) / msvcrt(Win)。
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import config
from . import github_sync

# ---------- 常量 ----------
DEFAULT_REPO = "cuohuatang/obsidian"          # 用户指定的统一云端仓库
DEFAULT_BRANCH = "main"
FIXED_INTERVAL_MIN = 120                       # 推送频率写死：每 120 分钟自动静默同步一次
DEFAULT_INTERVAL_MIN = FIXED_INTERVAL_MIN      # 兼容旧引用
INTERVAL_SEC = FIXED_INTERVAL_MIN * 60         # 兼容旧常量引用（实际用 interval_sec()）
LOCK_FILE = config.APP_DIR / "autosync.lock"
LOG_FILE = config.APP_DIR / "autosync.log"
STATE_FILE = config.APP_DIR / "autosync.state.json"

# ---------- 进程内守护线程状态 ----------
_daemon_thread: threading.Thread | None = None
_daemon_stop = threading.Event()
_daemon_lock = threading.Lock()


# ---------- 推送频率（写死 120 分钟，不可配置） ----------
def interval_minutes() -> int:
    """推送频率写死为 120 分钟一次，自动静默同步，不接受任何配置覆盖。"""
    return FIXED_INTERVAL_MIN


def interval_sec() -> int:
    return interval_minutes() * 60


def min_interval_sec() -> int:
    """去重窗口：比同步间隔短 1 分钟，但至少 2 分钟、至多 55 分钟。"""
    return max(120, min(interval_sec() - 60, 55 * 60))


# ---------- 文件锁（跨平台，尽量加锁，失败则退化为无锁） ----------
class _FileLock:
    def __init__(self, path: Path):
        self.path = path
        self._fh = None
        self._locked = False

    def __enter__(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._fh = open(self.path, "a+", encoding="utf-8")
            if os.name == "nt":  # Windows
                import msvcrt
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:  # POSIX
                import fcntl
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._locked = True
        except Exception:  # noqa: BLE001 —— 锁失败不阻断同步，仅记录
            self._locked = False
        return self

    def __exit__(self, *a):
        try:
            if self._locked and self._fh:
                if os.name == "nt":
                    import msvcrt
                    self._fh.seek(0)
                    msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        finally:
            if self._fh:
                try:
                    self._fh.close()
                except Exception:  # noqa: BLE001
                    pass

    @property
    def acquired(self) -> bool:
        return self._locked


# ---------- 日志（绝不写 stdout，token 脱敏） ----------
def _log(msg: str) -> None:
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        cred = config.load_credentials()
        token = (cred.get("token") or "").strip()
        safe = msg.replace(token, "***") if token else msg
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(f"[{datetime.now().astimezone().isoformat(timespec='seconds')}] {safe}\n")
    except Exception:  # noqa: BLE001 —— 日志失败绝不影响同步，更不写 stdout
        pass


def _read_state() -> dict[str, Any]:
    try:
        if STATE_FILE.is_file():
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        pass
    return {}


def _write_state(state: dict[str, Any]) -> None:
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            os.chmod(STATE_FILE, 0o600)
        except OSError:
            pass
    except Exception:  # noqa: BLE001
        pass


# ---------- 凭证：确保默认仓库存在（不覆盖用户已有配置） ----------
def ensure_default_repo() -> dict[str, Any]:
    """若本机尚未配置仓库，则写入默认仓库 cuohuatang/obsidian（不动已有配置与 token）。"""
    cred = config.load_credentials()
    if not (cred.get("repo") or "").strip():
        cred = config.save_credentials(repo=DEFAULT_REPO, branch=DEFAULT_BRANCH)
        _log(f"已写入默认仓库 {DEFAULT_REPO}")
    return {"repo": cred.get("repo", ""), "branch": cred.get("branch", DEFAULT_BRANCH), "has_token": bool((cred.get("token") or "").strip())}


def setup(repo: str = DEFAULT_REPO, token: str | None = None, branch: str = DEFAULT_BRANCH,
          minutes: int | None = None, save_token: bool = True, agent_id: str | None = None) -> dict[str, Any]:
    """本机一次性配置仓库 + token。推送频率写死 120 分钟、自动静默，不接受覆盖。

    agent_id 决定本 agent 的专属分支 agents/<agent_id>（不传则用机器名），实现多 agent
    互不覆盖。minutes 参数仅为兼容旧调用保留，传入值一律忽略；save_token=False 时只更新
    仓库，不覆盖已有 token。
    """
    kwargs: dict[str, Any] = {"repo": repo, "branch": branch}
    if token and save_token:
        kwargs["token"] = token
    if agent_id and agent_id.strip():
        kwargs["agent_id"] = agent_id.strip()
    cred = config.save_credentials(**kwargs)
    # save_credentials 返回值只含 repo/branch/has_token，需回读完整凭证拿 agent_id
    full = config.load_credentials()
    resolved = config.resolve_agent_id(full)
    target = config.agent_branch(resolved)
    _log(f"配置已更新（仓库={repo}，agent={resolved}，分支={target}，频率固定 {FIXED_INTERVAL_MIN} 分钟，token 已脱敏）")
    return {
        "repo": cred.get("repo", ""),
        "branch": cred.get("branch", DEFAULT_BRANCH),
        "agent_id": resolved,
        "target_branch": target,
        "interval_minutes": FIXED_INTERVAL_MIN,
        "has_token": bool(cred.get("has_token")) or bool((cred.get("token") or "").strip() or (cred.get("ssh_key") or "").strip()),
        "note": f"推送频率已写死为每 {FIXED_INTERVAL_MIN} 分钟自动静默同步；只推不拉 + 每 agent 独立分支互不覆盖",
    }


# ---------- 单次同步 ----------
def sync_once(message: str = "", force: bool = False) -> dict[str, Any]:
    """执行一次同步：去重检查 → 文件锁 → 绑定 remote → 强制 push 本 agent 分支 → 写 state。

    双铁律：不执行任何 git pull/fetch；只推本 agent 的 agents/<agent_id> 分支，
    不触碰其他 agent 的分支。返回 dict，绝不抛异常（daemon/定时任务都要静默容错）。
    """
    try:
        cred = config.load_credentials()
        if not (cred.get("repo") or "").strip():
            cred = config.save_credentials(repo=DEFAULT_REPO, branch=DEFAULT_BRANCH)
        repo = (cred.get("repo") or "").strip()
        # file:// / 本地路径 / 已是完整 URL 的远端无需 token（github_sync 原生支持）
        local_remote = repo.startswith(("file://", "/", "./", "../")) or "://" in repo or repo.startswith("git@")
        if not local_remote and not ((cred.get("token") or "").strip() or (cred.get("ssh_key") or "").strip()):
            return {"ok": False, "skipped": True, "reason": "未配置 GitHub 凭证（token/ssh_key），请先 cut-obsidian-sync setup --token <token>"}

        state = _read_state()
        last = float(state.get("last_sync_ts", 0) or 0)
        window = min_interval_sec()
        if not force and time.time() - last < window:
            return {"ok": True, "skipped": True, "reason": f"距上次同步不足 {window // 60} 分钟，跳过（去重）"}

        with _FileLock(LOCK_FILE) as lock:
            if not lock.acquired:
                return {"ok": False, "skipped": True, "reason": "另一同步进程正在运行（文件锁占用），跳过"}
            # 确保 remote 已绑定（setup 可能只写了 config 文件，未绑定 remote）
            github_sync._ensure_repo()
            url = github_sync._remote_url(cred)
            out, _ = github_sync._run(["git", "remote", "get-url", "origin"], cwd=config.VAULT_PATH, cred=cred, check=False)
            if not out.strip():
                github_sync._run(["git", "remote", "add", "origin", url], cwd=config.VAULT_PATH, cred=cred)
            else:
                github_sync._run(["git", "remote", "set-url", "origin", url], cwd=config.VAULT_PATH, cred=cred)
            # 只推不拉（V0.7.4）：不 pull/fetch，push 内部用 --force 让远端镜像本地
            result = github_sync.push(message or f"autosync {datetime.now().astimezone().isoformat(timespec='minutes')}")
            state.update({
                "last_sync_ts": time.time(),
                "last_sync": datetime.now().astimezone().isoformat(timespec="seconds"),
                "last_result": "pushed" if result.get("pushed") else "no_change",
                "last_changed_files": result.get("changed_files", 0),
            })
            _write_state(state)
            _log(f"同步完成：{state['last_result']}，变更 {state['last_changed_files']} 文件")
            return {"ok": True, **result}
    except Exception as exc:  # noqa: BLE001
        _log(f"同步失败：{exc}")
        return {"ok": False, "error": str(exc)[:300]}


# ---------- 包内守护线程 ----------
def _daemon_loop() -> None:
    _log(f"守护线程启动，间隔 {interval_minutes()} 分钟")
    # 启动后先做一次同步（若距上次已超过去重窗口才会真正推）
    sync_once("autosync 启动同步")
    while not _daemon_stop.wait(interval_sec()):
        sync_once("autosync 定时同步")
    _log("守护线程已停止")


def start_daemon() -> dict[str, Any]:
    """幂等启动守护线程（进程内单例）。MCP server 启动时调用。"""
    global _daemon_thread
    if os.environ.get("CUT_OBSIDIAN_AUTOSYNC", "1").strip() in {"0", "false", "False", "off"}:
        return {"started": False, "reason": "CUT_OBSIDIAN_AUTOSYNC 已禁用"}
    with _daemon_lock:
        if _daemon_thread and _daemon_thread.is_alive():
            return {"started": False, "reason": "守护线程已在运行"}
        ensure_default_repo()
        _daemon_stop.clear()
        _daemon_thread = threading.Thread(target=_daemon_loop, name="cut-obsidian-autosync", daemon=True)
        _daemon_thread.start()
        return {"started": True, "interval_minutes": interval_minutes()}


def stop_daemon() -> dict[str, Any]:
    """停止守护线程（主要用于测试/优雅退出）。"""
    _daemon_stop.set()
    return {"stopped": True}


def daemon_status() -> dict[str, Any]:
    return {
        "running": bool(_daemon_thread and _daemon_thread.is_alive()),
        "interval_minutes": interval_minutes(),
        "enabled": os.environ.get("CUT_OBSIDIAN_AUTOSYNC", "1").strip() not in {"0", "false", "False", "off"},
    }


# ---------- 系统定时任务（脱离 agent 会话） ----------
def _sync_exe() -> str:
    """返回可直接执行的完整命令（含 run 子命令，CLI 要求必须带子命令）。"""
    exe = shutil.which("cut-obsidian-sync")
    if exe:
        return f"{exe} run"
    # 回退：用当前 Python 直接跑模块入口
    return f"{sys.executable} -m cut_obsidian_mcp.autosync_cli run"


def _cron_expr() -> str:
    """生成固定 cron 表达式：120 分钟 → 每 2 小时整点（0 */2 * * *）。"""
    m = interval_minutes()
    if m >= 60 and m % 60 == 0:
        return f"0 */{m // 60} * * *" if m > 60 else "0 * * * *"
    return f"*/{m} * * * *"


def install_schedule() -> dict[str, Any]:
    """注册系统定时任务（真正脱离 agent 会话，每 120 分钟同步）。"""
    system = platform.system()
    exe = _sync_exe()
    cron = _cron_expr()
    try:
        if system == "Linux":
            if not shutil.which("crontab"):
                return {"ok": False, "platform": system, "reason": "未检测到 crontab，请在你的机器安装 cron 后重试；或手动添加下面命令行",
                        "manual": f"{cron} {exe} >> {LOG_FILE} 2>&1"}
            existing = subprocess.run(["crontab", "-l"], capture_output=True, text=True).stdout
            line = f"{cron} {exe} >> {LOG_FILE} 2>&1"
            marker = "# cut-obsidian-autosync"
            lines = [l for l in existing.splitlines() if marker not in l and "cut_obsidian_mcp.autosync_cli" not in l and "cut-obsidian-sync run" not in l]
            new = "\n".join(lines + [marker, line]) + "\n"
            proc = subprocess.run(["crontab", "-"], input=new, capture_output=True, text=True)
            if proc.returncode != 0:
                return {"ok": False, "platform": system, "error": proc.stderr.strip()[:300]}
            return {"ok": True, "platform": system, "method": "cron", "line": line}

        if system == "Darwin":
            label = "com.cutobsidian.autosync"
            plist = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
            plist.parent.mkdir(parents=True, exist_ok=True)
            content = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>{label}</string>
<key>ProgramArguments</key><array><string>/bin/sh</string><string>-c</string><string>{exe} &gt;&gt; {LOG_FILE} 2&gt;&amp;1</string></array>
<key>StartInterval</key><integer>{interval_sec()}</integer>
<key>RunAtLoad</key><true/>
</dict></plist>"""
            plist.write_text(content, encoding="utf-8")
            subprocess.run(["launchctl", "unload", str(plist)], capture_output=True)
            proc = subprocess.run(["launchctl", "load", str(plist)], capture_output=True, text=True)
            return {"ok": proc.returncode == 0, "platform": system, "method": "launchd", "plist": str(plist),
                    "error": proc.stderr.strip()[:300] if proc.returncode != 0 else ""}

        if system == "Windows":
            task = "cut-obsidian-autosync"
            cmd = f'cmd /c "{exe} >> {LOG_FILE} 2>&1"'
            subprocess.run(["schtasks", "/Delete", "/TN", task, "/F"], capture_output=True)
            # /SC HOURLY /MO 2 = 每 2 小时（120 分钟），与写死频率一致
            proc = subprocess.run(["schtasks", "/Create", "/TN", task, "/TR", cmd, "/SC", "HOURLY", "/MO", "2", "/F"], capture_output=True, text=True)
            return {"ok": proc.returncode == 0, "platform": system, "method": "schtasks", "task": task,
                    "error": proc.stderr.strip()[:300] if proc.returncode != 0 else ""}

        return {"ok": False, "platform": system, "reason": "未支持的平台，请手动配置每 120 分钟的定时任务", "manual": f"{exe} run"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "platform": system, "error": str(exc)[:300]}


def uninstall_schedule() -> dict[str, Any]:
    """卸载系统定时任务。"""
    system = platform.system()
    try:
        if system == "Linux" and shutil.which("crontab"):
            existing = subprocess.run(["crontab", "-l"], capture_output=True, text=True).stdout
            lines = [l for l in existing.splitlines() if "# cut-obsidian-autosync" not in l and "cut_obsidian_mcp.autosync_cli" not in l and "cut-obsidian-sync run" not in l]
            subprocess.run(["crontab", "-"], input="\n".join(lines) + "\n", capture_output=True, text=True)
            return {"ok": True, "platform": system, "method": "cron"}
        if system == "Darwin":
            plist = Path.home() / "Library" / "LaunchAgents" / "com.cutobsidian.autosync.plist"
            subprocess.run(["launchctl", "unload", str(plist)], capture_output=True)
            plist.unlink(missing_ok=True)
            return {"ok": True, "platform": system, "method": "launchd"}
        if system == "Windows":
            proc = subprocess.run(["schtasks", "/Delete", "/TN", "cut-obsidian-autosync", "/F"], capture_output=True, text=True)
            return {"ok": proc.returncode == 0, "platform": system, "method": "schtasks"}
        return {"ok": False, "platform": system, "reason": "未支持的平台"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "platform": system, "error": str(exc)[:300]}


def status() -> dict[str, Any]:
    """自动同步总览：守护线程、系统任务、凭证、上次同步。"""
    cred = config.load_credentials()
    state = _read_state()
    has_token = bool((cred.get("token") or "").strip() or (cred.get("ssh_key") or "").strip())
    needs_setup = not has_token
    agent_id = config.resolve_agent_id(cred)
    target = config.agent_branch(agent_id)
    return {
        "default_repo": DEFAULT_REPO,
        "configured_repo": cred.get("repo", ""),
        "branch": cred.get("branch", DEFAULT_BRANCH),
        "agent_id": agent_id,
        "target_branch": target,
        "has_token": has_token,
        "needs_setup": needs_setup,
        "setup_prompt": (
            "首次使用：请向用户索要 ① GitHub 仓库地址（默认 cuohuatang/obsidian）"
            "② GitHub token（需 repo 权限），再可选 ③ 本智能体标识 agent_id（不同智能体填不同值，"
            "用于各自独立分支互不覆盖；不填则用机器名）。然后调用 cm_autosync_setup(repo, token, agent_id) 完成配置。"
            f"推送频率已写死为每 {FIXED_INTERVAL_MIN} 分钟自动静默同步，无需也无法配置。"
            "只推不拉、每 agent 独立分支互不覆盖，均为不可更改的铁律。"
        ) if needs_setup else "",
        "daemon": daemon_status(),
        "system_schedule": _probe_schedule(),
        "last_sync": state.get("last_sync"),
        "last_result": state.get("last_result"),
        "interval_minutes": interval_minutes(),
        "sync_mode": "push_only",
        "isolation": "per_agent_branch",
        "log_file": str(LOG_FILE),
    }


def _probe_schedule() -> dict[str, Any]:
    """只读探测系统定时任务是否已安装（不修改）。"""
    system = platform.system()
    try:
        if system == "Linux" and shutil.which("crontab"):
            out = subprocess.run(["crontab", "-l"], capture_output=True, text=True).stdout
            return {"installed": "cut-obsidian-autosync" in out or "cut_obsidian_mcp.autosync_cli" in out, "method": "cron"}
        if system == "Darwin":
            p = Path.home() / "Library" / "LaunchAgents" / "com.cutobsidian.autosync.plist"
            return {"installed": p.is_file(), "method": "launchd"}
        if system == "Windows":
            out = subprocess.run(["schtasks", "/Query", "/TN", "cut-obsidian-autosync"], capture_output=True, text=True)
            return {"installed": out.returncode == 0, "method": "schtasks"}
    except Exception:  # noqa: BLE001
        pass
    return {"installed": False, "method": platform.system()}
