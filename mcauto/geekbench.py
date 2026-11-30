"""Geekbench 跑分（接入 LeGeekbench）。

`itbulu/LeGeekbench` 是一个 Linux 脚本：自己从 `cdn.geekbench.com` 下 Geekbench 5/6/7，
解压、跑分、把成绩传到 `browser.geekbench.com`，然后把 Single-Core / Multi-Core 打出来。

这里不重写它，只做"接进 mcauto"的三件事：

1. 把它下到 `vendor/`（或缓存目录），校验是一份 bash 脚本而不是一段 HTML 错误页；
2. 用 `bash` 跑它，实时把输出喂给面板/客户端（跑一轮 GB6 要好几分钟）；
3. 从输出里抠出单核/多核分数和浏览器结果链接，存进历史（`geekbench.json`）。

为什么只在 Linux 上启用：Geekbench 官方 Windows 版是 GUI 程序，没有合法的无人值守 CLI 路径；
Windows 上 mcauto 有自己的"一次性世界"跑分（2400 实体、看 MSPT），那个才反映"这个服能带多少人"。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from . import http
from .config import Settings

RAW = "https://raw.githubusercontent.com/itbulu/LeGeekbench/main/legeekbench.sh"
SCRIPT_NAME = "legeekbench.sh"
HISTORY_NAME = "geekbench.json"
KEEP = 20

# 面板上给的选项：一次只跑一个版本最省时间
VERSIONS: dict[str, dict[str, str]] = {
    "5": {"label": "Geekbench 5", "about": "老版本，分数偏低，和网上大多数 VPS 测评可比"},
    "6": {"label": "Geekbench 6", "about": "现在最常引用的版本，建议先用这个"},
    "7": {"label": "Geekbench 7", "about": "最新版，要求 4 GB 内存，跑得最久"},
}

_SINGLE = re.compile(r"Single[- ]?Core\s*(?:Score)?[^0-9]{0,20}(\d{2,7})", re.I)
_MULTI = re.compile(r"Multi[- ]?Core\s*(?:Score)?[^0-9]{0,20}(\d{2,7})", re.I)
_BROWSER = re.compile(r"https://browser\.geekbench\.com/v\d/cpu/\d+")

_lock = threading.Lock()
_running: dict[str, Any] = {"version": "", "started": 0.0, "lines": []}


def work_dir(settings: Settings) -> Path:
    """脚本与它自己的 workdir 都放缓存目录，别污染包目录。"""
    path = Path(settings.cache_dir) / "geekbench"
    path.mkdir(parents=True, exist_ok=True)
    return path


def history_path(settings: Settings) -> Path:
    return work_dir(settings) / HISTORY_NAME


def bash() -> str | None:
    for name in ("bash", "sh"):
        found = shutil.which(name)
        if found:
            return found
    return None


def available(settings: Settings) -> dict[str, Any]:
    """能不能跑：只在 Linux 上算可用，缺 bash 或缺写权限就说清楚。"""
    if os.name == "nt":
        return {
            "ok": False,
            "why": "LeGeekbench 是 Linux 脚本（Geekbench 官方 Windows 版只有 GUI）。"
                   "Windows 上请用 mcauto 自带的跑分：一次性世界 + 2400 实体，看 MSPT。",
            "versions": VERSIONS,
        }
    shell = bash()
    if not shell:
        return {"ok": False, "why": "没找到 bash —— LeGeekbench 是个 bash 脚本", "versions": VERSIONS}
    try:
        work_dir(settings)
    except OSError as exc:
        return {"ok": False, "why": f"缓存目录写不进去：{exc}", "versions": VERSIONS}
    return {"ok": True, "shell": shell, "script": str(script_path(settings)), "versions": VERSIONS}


def script_path(settings: Settings) -> Path:
    return work_dir(settings) / SCRIPT_NAME


def ensure_script(settings: Settings, *, force: bool = False, log: Callable[[str], None] = print) -> Path:
    """取 LeGeekbench 脚本；已经有一份像样的就不重复下载。"""
    path = script_path(settings)
    if path.is_file() and not force:
        head = path.read_bytes()[:200]
        if b"#!/bin/bash" in head or b"legeekbench" in path.read_bytes()[:4000]:
            return path
    log("下载 LeGeekbench 脚本…")
    http.download(RAW, path, timeout=30, retries=2, label="legeekbench.sh")
    head = path.read_bytes()[:4000]
    if b"<html" in head.lower() or b"404: Not Found" in head:
        path.unlink(missing_ok=True)
        raise RuntimeError("拿到的是错误页，不是脚本（raw.githubusercontent.com 可能被劫持或仓库改了路径）")
    return path


def history(settings: Settings) -> list[dict[str, Any]]:
    path = history_path(settings)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return data if isinstance(data, list) else []


def _push_history(settings: Settings, entry: dict[str, Any]) -> None:
    items = history(settings)
    items.insert(0, entry)
    path = history_path(settings)
    tmp = path.with_suffix(".json.part")
    tmp.write_text(json.dumps(items[:KEEP], ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def status() -> dict[str, Any]:
    with _lock:
        return {
            "running": bool(_running["version"]),
            "version": _running["version"],
            "elapsed": round(time.time() - _running["started"], 1) if _running["version"] else 0.0,
            "tail": list(_running["lines"])[-40:],
        }


def run(
    settings: Settings,
    version: str = "6",
    *,
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    """跑一轮 Geekbench，返回解析出来的分数。阻塞，可能要几分钟。"""
    if version not in VERSIONS:
        raise ValueError(f"不认识的版本：{version}（可选 {', '.join(VERSIONS)}）")
    info = available(settings)
    if not info.get("ok"):
        raise RuntimeError(info.get("why", "这台机器上跑不了"))

    script = ensure_script(settings, log=log)
    shell = info["shell"]
    cwd = work_dir(settings)
    with _lock:
        if _running["version"]:
            raise RuntimeError(f"已经有一轮 Geekbench {_running['version']} 在跑")
        _running.update({"version": version, "started": time.time(), "lines": []})

    log(f"开始 Geekbench {version}（首次要下 100–300 MB，跑 3–15 分钟）…")
    single = multi = None
    url = ""
    code = 1
    try:
        proc = subprocess.Popen(  # noqa: S603 - 固定脚本路径 + 版本号
            [shell, str(script), str(version)],
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=0,
        )
        assert proc.stdout is not None
        for raw in proc.stdout:
            line = raw.decode("utf-8", "replace").rstrip()
            if not line:
                continue
            with _lock:
                _running["lines"].append(line)
                if len(_running["lines"]) > 400:
                    del _running["lines"][:200]
            log(line)
            if single is None:
                m = _SINGLE.search(line)
                if m:
                    single = int(m.group(1))
            if multi is None:
                m = _MULTI.search(line)
                if m:
                    multi = int(m.group(1))
            if not url:
                m = _BROWSER.search(line)
                if m:
                    url = m.group(0)
        code = proc.wait()
    finally:
        with _lock:
            _running.update({"version": "", "started": 0.0})

    entry = {
        "at": datetime.now().isoformat(timespec="seconds"),
        "version": version,
        "single": single,
        "multi": multi,
        "url": url,
        "exit": code,
        "host": _host_line(),
    }
    if single or multi:
        _push_history(settings, entry)
        log(f"Geekbench {version}：单核 {single} / 多核 {multi}")
    else:
        log(f"Geekbench {version} 没解析出分数（退出码 {code}）——看上面的原始输出")
    return entry


def _host_line() -> str:
    """一行硬件摘要，存进历史，方便对比换机前后的分。"""
    parts = []
    try:
        if os.name == "nt":
            return os.environ.get("PROCESSOR_IDENTIFIER", "Windows")
        model = Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace")
        m = re.search(r"model name\s*:\s*(.+)", model)
        if m:
            parts.append(m.group(1).strip())
        mem = Path("/proc/meminfo").read_text(encoding="utf-8", errors="replace")
        m2 = re.search(r"MemTotal:\s*(\d+)", mem)
        if m2:
            parts.append(f"{int(m2.group(1)) // 1024} MB")
    except OSError:
        pass
    return " · ".join(parts) or "Linux"


def describe(settings: Settings) -> dict[str, Any]:
    info = available(settings)
    info["history"] = history(settings)
    info["running"] = status()
    return info
