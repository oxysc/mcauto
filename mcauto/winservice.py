"""把"面板 + 各个服务器"挂成 Windows 计划任务，实现开机自启。

为什么不用 ``sc create`` 装成服务：那需要一个真正的 Windows 服务宿主（NSSM、
WinSW 之类），要么自己写 SCM 回调。多一个二进制就多一处杀软误报和一坨更新负担，
而计划任务本身就能做到"开机跑、无窗口、崩溃重启"，还不用装东西，所以选了它。

两种触发方式，差别只在"谁来跑"：

* ``当前用户登录时``（默认）——不用密码，但服务器重启后必须有人登录一次。
* ``--system``（``ONSTART`` + SYSTEM 账户）——真正的无人值守，代价是任务跑在
  SYSTEM 环境下：数据目录仍然是绝对路径，没问题；但面板里的"本机 Java 列表"
  会少掉用户级的 JDK（我们自带的 ``<数据目录>/jdk`` 不受影响）。

任务名统一放在 ``mcauto\\`` 文件夹下，``mcauto autostart remove`` 只删这一组，
不会碰别人建的任务。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

FOLDER = "mcauto"
PANEL_TASK = "panel"
# 无面板、只跑托管的模式
HOST_TASK = "host"
SERVER_PREFIX = "server-"


def _task(name: str) -> str:
    # schtasks 会把 "mcauto\x" 规范化成 "\mcauto\x"，统一带前导反斜杠，
    # 这样查询/删除/创建用的是同一个名字（少一个反斜杠就查不到）。
    return f"\\{FOLDER}\\{name}"


def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")


def _quote(exe: str, args: list[str]) -> str:
    """schtasks /TR 只收一个字符串，可执行文件带空格时自己补引号。"""
    parts = [f'"{exe}"' if " " in exe else exe, *args]
    return " ".join(parts)


def create(name: str, exe: str, args: list[str], *, as_system: bool = False) -> str:
    """建一个计划任务，返回真正下发给 schtasks 的命令串。"""
    command = _quote(exe, args)
    cmd = ["schtasks", "/create", "/tn", _task(name), "/tr", command, "/f"]
    if as_system:
        cmd += ["/sc", "onstart", "/ru", "SYSTEM", "/rl", "HIGHEST"]
    else:
        cmd += ["/sc", "onlogon", "/rl", "HIGHEST"]
    done = _run(cmd)
    if done.returncode != 0:
        raise RuntimeError(
            f"创建计划任务 {name} 失败（需要管理员权限？）: "
            f"{(done.stderr or done.stdout).strip()}"
        )
    return command


def delete(name: str) -> bool:
    done = _run(["schtasks", "/delete", "/tn", _task(name), "/f"])
    return done.returncode == 0


def task_names() -> list[str]:
    """列出 mcauto 文件夹下的任务名（不带文件夹前缀）。

    输出既可能是 ``"\\mcauto\\panel"`` 也可能是 ``"mcauto\\panel"``，按两种都认。
    """
    done = _run(["schtasks", "/query", "/fo", "csv", "/nh"])
    if done.returncode != 0:
        return []
    names: list[str] = []
    prefix = FOLDER.lower()
    for line in done.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        first = line.split(",")[0].strip().strip('"').lstrip("\\")
        if not first:
            continue
        if first.lower().startswith(prefix + "\\"):
            names.append(first.split("\\", 1)[1])
    return sorted(set(names))


def query(full_name: str) -> dict[str, str] | None:
    done = _run(["schtasks", "/query", "/tn", full_name, "/fo", "list", "/v"])
    if done.returncode != 0:
        return None
    info: dict[str, str] = {}
    for line in done.stdout.splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip()
        value = value.strip()
        if key in ("TaskName", "Status", "Task To Run", "Run As User", "Schedule Type", "Next Run Time"):
            info[key] = value
    # 中文系统的字段名不一样，补一套
    aliases = {
        "任务名": "TaskName",
        "状态": "Status",
        "要运行的任务": "Task To Run",
        "运行方式": "Run As User",
        "计划类型": "Schedule Type",
        "下次运行时间": "Next Run Time",
    }
    for line in done.stdout.splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip()
        if key in aliases:
            info[aliases[key]] = value.strip()
    return info


def status() -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for name in task_names():
        info = query(_task(name)) or {}
        rows.append(
            {
                "name": name,
                "status": info.get("Status", "?"),
                "run": info.get("Run As User", "?"),
                "command": info.get("Task To Run", ""),
            }
        )
    return sorted(rows, key=lambda r: r["name"])


def install_all(
    *,
    python: str,
    settings,
    servers: list[str],
    panel: bool = True,
    host: str = "127.0.0.1",
    port: int = 8412,
    as_system: bool = False,
    headless: bool = False,
) -> list[tuple[str, str]]:
    """建开机自启任务，返回 [(任务名, 命令行)]。

    默认只建一个任务：**面板（内含托管守护进程）**。早先是"面板 + 每个服务器
    各一个任务"，但那样和托管系统会打架——守护进程正要把崩掉的服务器拉起来，
    计划任务同时也去起一份，等于两个 JVM 抢同一个世界目录，服务器直接坏档。
    现在托管只认一个入口：谁跑守护进程，谁负责拉起服务器。

    ``headless=True`` 时改建成 ``host`` 任务（不开放网页面板，只跑托管）。
    """
    created: list[tuple[str, str]] = []
    if headless:
        args = ["-m", "mcauto.cli", "host", "run"]
        created.append((HOST_TASK, create(HOST_TASK, python, args, as_system=as_system)))
    elif panel:
        args = ["-m", "mcauto.cli", "web", "--host", host, "--port", str(port)]
        created.append((PANEL_TASK, create(PANEL_TASK, python, args, as_system=as_system)))
    for name in servers:
        # 只在明确点名（--name）时建。默认走托管，不建独立任务，理由见上。
        args = ["-m", "mcauto.cli", "start", name, "--no-wait", "--accept-eula"]
        created.append(
            (SERVER_PREFIX + name, create(SERVER_PREFIX + name, python, args, as_system=as_system))
        )
    return created


def remove_all() -> list[str]:
    removed: list[str] = []
    for name in task_names():
        if delete(name):
            removed.append(name)
    return removed


def require_admin() -> bool:
    """当前进程是否管理员（只有建任务/防火墙规则时才需要）。"""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001
        return False


def data_dir_of(settings) -> Path:
    return Path(settings.data_dir)
