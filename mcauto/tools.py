"""服务器小工具：面板上"点一下就知道"的那些东西.

这里放的全是只读的探查——不启动服务器、不改文件、不占端口。判断标准很简
单：**用户在控制台里要敲三条命令才能知道答案的事**，才值得做成按钮。

具体是五件事：

* **磁盘都去哪儿了**。``du`` 按一级子目录聚合，让"世界 900 MB、mods
  180 MB、logs 60 MB"一眼可见。日志暴涨是整合包长期运行最常见的问题。
* **端口是不是被占了**。整合包自带的 ``server.properties`` 常常是
  ``25565``，同机开第二个就撞车，报错又只在启动日志最后一行。
* **崩溃报告说人话**。``crash-reports/*.txt`` 里 ``Description:`` 下一行
  才是人看的东西，异常栈对用户没用。
* **谁玩了多久**。``world/stats/<uuid>.json`` 的 ``play_time`` 是刻数，
  除以 20 才是秒；``usercache.json`` 把 uuid 换成名字。
* **日志里搜东西**。等价于 ``grep``，但能搜到已经归档的轮转日志。

所有函数都容忍文件不存在（服务端还没跑过、被删了、权限不对），返回空值而
不是抛异常——工具页有一项取不到数据，不该让整页 500。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import time
from pathlib import Path
from typing import Any

# 一级目录的展示顺序：把用户最关心的放前面，其余按体积排
_ORDER = ("world", "mods", "logs", "backups", "libraries", "config", "plugins", "cache")


def _du(path: Path) -> tuple[int, int]:
    """(总字节, 文件数)。逐个 stat 而不用 walk 的 size，因为后者在 Windows
    上遇到正在写的文件会抛。"""
    total = 0
    files = 0
    stack = [path]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                            files += 1
                    except OSError:
                        continue
        except OSError:
            continue
    return total, files


def dir_sizes(instance, *, top: int = 10) -> list[dict[str, Any]]:
    """一级子目录的体积排行."""
    root = Path(instance.path)
    rows: list[dict[str, Any]] = []
    try:
        children = [p for p in root.iterdir() if p.is_dir()]
    except OSError:
        return rows
    for child in children:
        size, files = _du(child)
        if size <= 0:
            continue
        rows.append({"name": child.name, "bytes": size, "files": files})

    def sort_key(row: dict[str, Any]) -> tuple[int, int]:
        name = row["name"]
        rank = _ORDER.index(name) if name in _ORDER else len(_ORDER)
        return (rank, -row["bytes"])

    rows.sort(key=sort_key)
    return rows[:top]


def disk_usage(instance) -> dict[str, Any]:
    """所在盘符的剩余空间。世界备份能写到爆盘，这个数必须摆在页面上。"""
    root = Path(instance.path)
    try:
        usage = shutil.disk_usage(root)
        return {
            "path": root.anchor or str(root),
            "total": usage.total,
            "used": usage.used,
            "free": usage.free,
        }
    except OSError:
        return {"path": "", "total": 0, "used": 0, "free": 0}


def _port_state(port: int) -> str:
    """'free' / 'busy'。用 connect 试探而不是 bind：Windows 上 bind 到
    0.0.0.0 会被 TIME_WAIT 和 SO_REUSEADDR 语义坑，connect 最直白。"""
    if port <= 0:
        return "unknown"
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.25)
        if sock.connect_ex(("127.0.0.1", port)) == 0:
            return "busy"
    return "free"


def ports(instance) -> list[dict[str, Any]]:
    """游戏端口 + RCON 端口是不是空着（自己开着的话当然也算占用）。"""
    meta = instance.meta
    own_game = bool(meta.port and instance.running)
    rows = [
        {
            "port": int(meta.port or 0),
            "kind": "游戏端口",
            "state": "own" if own_game else _port_state(int(meta.port or 0)),
        }
    ]
    if meta.rcon_password:
        rows.append(
            {
                "port": int(meta.rcon_port or 0),
                "kind": "RCON",
                "state": "own" if own_game else _port_state(int(meta.rcon_port or 0)),
            }
        )
    return rows


_CRASH_DESC = re.compile(r"^Description:\s*(.+)$", re.MULTILINE)
_CRASH_EXC = re.compile(r"^(?:java\.|net\.|com\.|io\.|org\.)\S*(?:Exception|Error)\S*", re.MULTILINE)


def crash_reports(instance, *, limit: int = 5) -> list[dict[str, Any]]:
    """最近的崩溃报告，标题取 ``Description:`` 那行."""
    root = Path(instance.path) / "crash-reports"
    out: list[dict[str, Any]] = []
    if not root.is_dir():
        return out
    files = sorted(root.glob("*.txt"), key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
    for path in files[:limit]:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")[:20000]
            stat = path.stat()
        except OSError:
            continue
        desc = _CRASH_DESC.search(text)
        exc = _CRASH_EXC.search(text)
        out.append(
            {
                "file": path.name,
                "bytes": stat.st_size,
                "mtime": stat.st_mtime,
                "description": (desc.group(1).strip() if desc else "")[:200],
                "exception": (exc.group(0) if exc else "")[:160],
            }
        )
    return out


def _player_names(instance) -> dict[str, str]:
    """uuid -> 名字。usercache.json 里同时有旧格式和 name 字段。"""
    names: dict[str, str] = {}
    for candidate in ("usercache.json", "world/usercache.json"):
        path = Path(instance.path) / candidate
        try:
            raw = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError):
            continue
        for item in raw or []:
            if isinstance(item, dict) and item.get("uuid"):
                names[str(item["uuid"]).replace("-", "").lower()] = str(item.get("name") or "")
        if names:
            break
    return names


def players(instance, *, limit: int = 15) -> list[dict[str, Any]]:
    """玩家游玩时长（来自世界统计文件）。按秒算，前端自己格式化。"""
    stats_dir = Path(instance.path) / "world" / "stats"
    if not stats_dir.is_dir():
        return []
    names = _player_names(instance)
    rows: list[dict[str, Any]] = []
    for path in stats_dir.glob("*.json"):
        try:
            raw = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError):
            continue
        custom = (raw or {}).get("stats", {}).get("minecraft:custom", {})
        ticks = int(custom.get("minecraft:play_time") or custom.get("minecraft:play_one_minute") or 0)
        if not ticks:
            continue
        key = path.stem.replace("-", "").lower()
        rows.append(
            {
                "uuid": path.stem,
                "name": names.get(key) or path.stem[:8],
                "seconds": ticks / 20.0,
                "deaths": int(custom.get("minecraft:deaths") or 0),
                "mined": int(custom.get("minecraft:walk_one_cm") or 0) / 100.0,
            }
        )
    rows.sort(key=lambda r: -r["seconds"])
    return rows[:limit]


def logs(instance, *, limit: int = 8) -> list[dict[str, Any]]:
    """日志文件清单（含轮转归档）."""
    logs_dir = Path(instance.path) / "logs"
    out: list[dict[str, Any]] = []
    if not logs_dir.is_dir():
        return out
    for path in sorted(logs_dir.glob("*.log*"), key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True):
        try:
            stat = path.stat()
        except OSError:
            continue
        out.append({"file": path.name, "bytes": stat.st_size, "mtime": stat.st_mtime})
        if len(out) >= limit:
            break
    return out


def search_logs(instance, query: str, *, limit: int = 200, file: str = "") -> dict[str, Any]:
    """在日志里搜关键词，返回带行号的命中.

    默认搜 ``logs/latest.log`` 和面板自己记的控制台日志；``file`` 可以指定
    某个具体日志（包括归档）。
    """
    query = (query or "").strip()
    if not query:
        return {"query": "", "hits": [], "scanned": []}
    if file:
        safe = Path(file).name  # 只允许文件名，挡掉 ../../etc/passwd
        targets = [p for p in (Path(instance.path) / "logs" / safe,) if p.is_file()]
    else:
        targets = []
        for candidate in ("logs/latest.log", "logs/mcauto-console.log"):
            path = Path(instance.path) / candidate
            if path.is_file():
                targets.append(path)
    needle = query.lower()
    hits: list[dict[str, Any]] = []
    scanned: list[str] = []
    for path in targets:
        scanned.append(path.name)
        try:
            with path.open("r", encoding="utf-8", errors="replace") as fh:
                for number, line in enumerate(fh, 1):
                    if needle in line.lower():
                        hits.append({"file": path.name, "line": number, "text": line.rstrip()[:400]})
                        if len(hits) >= limit:
                            break
        except OSError:
            continue
        if len(hits) >= limit:
            break
    return {"query": query, "hits": hits, "scanned": scanned}


def overview(instance, settings) -> dict[str, Any]:
    """工具页要的全部数据，一次返回，省得前端打五个请求."""
    from . import mods as mods_mod

    size, files = _du(Path(instance.path))
    pack = {}
    if instance.meta.pack_slug:
        try:
            pack = mods_mod.pack_info(instance, settings)
        except Exception:  # noqa: BLE001 — 工具页不该因为联网失败整页崩
            pack = {}
    return {
        "at": time.time(),
        "dir": {"bytes": size, "files": files},
        "disk": disk_usage(instance),
        "sizes": dir_sizes(instance),
        "ports": ports(instance),
        "crashes": crash_reports(instance),
        "players": players(instance),
        "logs": logs(instance),
        "pack": pack,
    }
