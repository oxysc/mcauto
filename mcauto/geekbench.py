"""Geekbench 跑分（接入 LeGeekbench）。

`itbulu/LeGeekbench` 是一个 Linux 脚本：自己从 `cdn.geekbench.com` 下 Geekbench 5/6/7，
解压、跑分、把成绩传到 `browser.geekbench.com`，然后把 Single-Core / Multi-Core 打出来。

这里不重写它，只做"接进 mcauto"的三件事：

1. 把它下到 `vendor/`（或缓存目录），校验是一份 bash 脚本而不是一段 HTML 错误页；
2. 用 `bash` 跑它，实时把输出喂给面板/客户端（跑一轮 GB6 要好几分钟）；
3. 从输出里抠出单核/多核分数和浏览器结果链接，存进历史（`geekbench.json`）。

两条腿走路：Linux 走 `itbulu/LeGeekbench`（下官方包、跑、上传、打印分数）；
Windows 直接跑 Geekbench 官方 Windows 包里带的 `geekbenchN.exe --cpu`（官方包自带 CLI），
只在用户点跑分时按需下载，不重分发二进制。Windows 上另有 mcauto 自己的一次性世界
跑分（2400 实体、看 MSPT），那个反映的是这个服能带多少人。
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


def available(settings: Settings) -> dict:
    """这台机器能不能跑 Geekbench：Windows 走官方 CLI，Linux 走 LeGeekbench。"""
    import platform

    if platform.system() == "Windows":
        rows = {}
        for major, (_, label) in GB_WIN_VERSIONS.items():
            exe, why = _win_exe(settings, major)
            rows[major] = {"label": label, "about": "Geekbench 官方 Windows 包自带的命令行", "ready": exe is not None, "why": why}
        return {"ok": True, "engine": "geekbench-cli", "shell": "geekbench.exe", "versions": rows,
                "why": "" if any(r["ready"] for r in rows.values()) else "还没下载官方包，点一次跑分就会自动下（约 200 MB）"}

    shell = bash()
    why = ""
    if not shell:
        why = "没装 bash：LeGeekbench 是 bash 脚本，Linux 上先装 bash/wget/tar"
    return {"ok": bool(shell), "engine": "legeekbench", "shell": shell or "", "versions": VERSIONS, "why": why}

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


def status(settings: Settings) -> dict:
    import platform

    if platform.system() == "Windows":
        rows = {}
        for major, (_, label) in GB_WIN_VERSIONS.items():
            exe, why = _win_exe(settings, major)
            rows[major] = {"label": label, "ready": exe is not None, "why": why}
        return {"platform": "windows", "versions": rows, "engine": "geekbench-cli"}

    shell = bash()
    rows = {}
    for major, meta in VERSIONS.items():
        rows[major] = {
            "label": meta["label"],
            "ready": bool(shell),
            "why": "" if shell else "no bash for legeekbench",
        }
    return {"platform": "linux" if shell else "unknown", "versions": rows, "engine": "legeekbench"}

def run(
    settings: Settings,
    version: str = "6",
    *,
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    """跑一轮 Geekbench，返回解析出来的分数。阻塞，可能要几分钟。"""

    import platform

    if platform.system() == "Windows":
        return run_windows(settings, version, log=log)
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
    info["running"] = status(settings)
    return info


# ----- Windows：直接接 Geekbench 官方 CLI -----
#
# 上游 LeGeekbench 是 bash 脚本，Windows 上没有可用 CLI，但 Geekbench 官方给自己
# 的 Windows 包就带命令行（geekbench6.exe --cpu）。所以 Windows 这条路不走第三方，
# 直接下官方包、跑 CLI、解析它的输出。许可证上这是"自己机器上跑自己的副本"，
# 我们不重分发它的二进制——只在用户点"跑分"时按需下载。

GB_WIN_BASE = "https://cdn.geekbench.com"
GB_WIN_VERSIONS = {
    "6": ("6.7.1", "Geekbench 6.7.1"),
    "5": ("5.5.1", "Geekbench 5.5.1"),
}


def _win_exe(settings: Settings, major: str, *, download: bool = False) -> tuple[Path | None, str]:
    """返回 (geekbenchN.exe 路径, 说明)。没有就返回 (None, 原因)。"""
    import platform

    if platform.system() != "Windows":
        return None, "不是 Windows"
    ver, label = GB_WIN_VERSIONS.get(major, ("", ""))
    if not ver:
        return None, f"Windows 上只接了 GB5 和 GB6（GB7 只有 Linux 那条路）"
    root = work_dir(settings) / f"win{major}"
    exe = root / f"geekbench{major}.exe"
    if exe.is_file():
        return exe, label
    if not download:
        # 只查状态时绝不联网：界面上"能不能跑"不该卡住十几秒去下一个 200MB 的包。
        return None, "还没下载（点跑分时再下）"
    url = f"{GB_WIN_BASE}/Geekbench-{ver}-Windows.zip"
    archive = root / "gb.zip"
    try:
        root.mkdir(parents=True, exist_ok=True)
        http.download(url, archive, timeout=180, progress=None, label=f"下载 {label}")
        import zipfile

        with zipfile.ZipFile(archive) as zf:
            zf.extractall(root, filter="data")
        archive.unlink(missing_ok=True)
    except Exception as exc:  # noqa: BLE001
        return None, f"下不动官方包（{exc}）"
    for hit in root.rglob(f"geekbench{major}.exe"):
        return hit, label
    return None, "包下下来了但里面没有 geekbench 可执行文件"


def win_available(settings: Settings, major: str = "6") -> dict:
    exe, why = _win_exe(settings, major)
    return {"ok": exe is not None, "exe": str(exe or ""), "why": why}


def run_windows(settings: Settings, major: str = "6", *, log=print) -> dict:
    """在 Windows 上跑官方 CLI，解析 Single/Multi-Core Score。"""
    exe, why = _win_exe(settings, major, download=True)
    if exe is None:
        return {"ok": False, "why": why}
    log(f"跑 {exe.name}（几分钟，别关窗口）…")
    proc = subprocess.Popen(
        [str(exe), "--cpu"],
        cwd=str(exe.parent),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    single = multi = None
    url = ""
    tail: list[str] = []
    assert proc.stdout is not None
    for line in proc.stdout:
        line = line.rstrip()
        tail.append(line)
        if len(tail) > 400:
            tail = tail[-400:]
        if single is None and (_SINGLE.search(line)):
            single = int(_SINGLE.search(line).group(1))
        if multi is None and (_MULTI.search(line)):
            multi = int(_MULTI.search(line).group(1))
        if not url and _BROWSER.search(line):
            url = _BROWSER.search(line).group(0)
        log(line)
    proc.wait()
    entry = {
        "version": major,
        "engine": "geekbench-cli",
        "single": single,
        "multi": multi,
        "url": url,
        "at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    _push_history(settings, entry)
    return {"ok": single is not None, "entry": entry, "tail": tail[-30:]}


def status_windows(settings: Settings) -> dict:
    """给界面用：Windows 上能跑哪些版本、能不能马上跑。"""
    rows = {}
    for major, (_, label) in GB_WIN_VERSIONS.items():
        exe, why = _win_exe(settings, major)
        rows[major] = {"label": label, "ready": exe is not None, "why": why}
    return {"platform": "windows", "versions": rows}
