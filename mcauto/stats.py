"""进程与主机实时指标：不依赖 psutil。

为什么要自己写（而不是 ``import psutil``）：

* 这个项目的卖点是"一台 VPS 上 ``pip install`` 完就能跑"，多一个 C 扩展依赖
  就多一份装不上的风险（Windows 上还容易撞到没 wheel 的 Python 版本）。
* 我们真正需要的只有四个数：CPU 占用、常驻内存、线程数、运行时长。
  Windows 用 ``GetProcessTimes`` + ``GetProcessMemoryInfo``，Linux 读
  ``/proc/<pid>``，两边都是系统自带、零依赖、微秒级。

CPU 占用是**差值**不是瞬时值：操作系统不提供瞬时 CPU 百分比，所有工具
（包括 psutil）都是拿两次采样的累计 CPU 时间除以间隔。所以这里用一个
按 pid 缓存上一次采样的表；第一次调用返回 0.0，之后才准。

``psutil`` 装了也不会被用到——保持单一路径，避免"有的机器线程数是对的、
有的机器是 None"这种只在某台机器上复现的差异。
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

IS_WINDOWS = os.name == "nt"

# ---------------------------------------------------------------- 公共类型


@dataclass
class ProcessStats:
    """一次进程采样。字段在取不到时一律为 None，调用方负责显示占位符。"""

    pid: int
    cpu_percent: float | None = None
    rss_mb: float | None = None
    threads: int | None = None
    uptime_s: float | None = None
    # 上一次采样的时间戳，用于算差值；不对外暴露
    _sampled_at: float = field(default=0.0, repr=False)
    _cpu_seconds: float = field(default=0.0, repr=False)

    def as_dict(self) -> dict[str, object]:
        return {
            "pid": self.pid,
            "cpu_percent": None if self.cpu_percent is None else round(self.cpu_percent, 1),
            "rss_mb": None if self.rss_mb is None else round(self.rss_mb, 1),
            "threads": self.threads,
            "uptime_s": None if self.uptime_s is None else round(self.uptime_s, 0),
        }


@dataclass
class SystemStats:
    cpu_count: int
    load_1: float | None
    mem_total_mb: float | None
    mem_avail_mb: float | None

    def as_dict(self) -> dict[str, object]:
        used = None
        if self.mem_total_mb and self.mem_avail_mb is not None:
            used = round(self.mem_total_mb - self.mem_avail_mb, 0)
        return {
            "cpu_count": self.cpu_count,
            "load_1": None if self.load_1 is None else round(self.load_1, 2),
            "mem_total_mb": None if self.mem_total_mb is None else round(self.mem_total_mb, 0),
            "mem_avail_mb": None if self.mem_avail_mb is None else round(self.mem_avail_mb, 0),
            "mem_used_mb": used,
        }


# ---------------------------------------------------------------- Windows


if IS_WINDOWS:  # pragma: no cover - 平台分支
    import ctypes
    from ctypes import wintypes

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _psapi = ctypes.WinDLL("psapi", use_last_error=True)

    _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    _TH32CS_SNAPTHREAD = 0x00000004

    class _FILETIME(ctypes.Structure):
        _fields_ = [
            ("dwLowDateTime", wintypes.DWORD),
            ("dwHighDateTime", wintypes.DWORD),
        ]

    class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    class _THREADENTRY32(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ThreadID", wintypes.DWORD),
            ("th32OwnerProcessID", wintypes.DWORD),
            ("tpBasePri", wintypes.LONG),
            ("tpDeltaPri", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
        ]

    class _MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", wintypes.DWORD),
            ("dwMemoryLoad", wintypes.DWORD),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.GetProcessTimes.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
    ]
    _kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    _kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    _kernel32.Thread32First.argtypes = [wintypes.HANDLE, ctypes.POINTER(_THREADENTRY32)]
    _kernel32.Thread32Next.argtypes = [wintypes.HANDLE, ctypes.POINTER(_THREADENTRY32)]
    _psapi.GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_PROCESS_MEMORY_COUNTERS),
        wintypes.DWORD,
    ]
    _kernel32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(_MEMORYSTATUSEX)]

    # FILETIME 是"1601-01-01 起的 100 纳秒数"，换算成 Unix 时间要减掉这个偏移。
    _FILETIME_UNIX_OFFSET = 11_644_473_600.0

    def _filetime_seconds(ft: _FILETIME) -> float:
        return ((ft.dwHighDateTime << 32) | ft.dwLowDateTime) / 10_000_000.0

    def _filetime_unix(ft: _FILETIME) -> float:
        return _filetime_seconds(ft) - _FILETIME_UNIX_OFFSET

    def _thread_count(pid: int) -> int | None:
        handle = _kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPTHREAD, 0)
        if handle in (None, wintypes.HANDLE(-1).value):
            return None
        try:
            entry = _THREADENTRY32()
            entry.dwSize = ctypes.sizeof(_THREADENTRY32)
            count = 0
            ok = _kernel32.Thread32First(handle, ctypes.byref(entry))
            while ok:
                if entry.th32OwnerProcessID == pid:
                    count += 1
                ok = _kernel32.Thread32Next(handle, ctypes.byref(entry))
            return count
        finally:
            _kernel32.CloseHandle(handle)

    def _sample(pid: int) -> ProcessStats | None:
        handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return None
        try:
            # 已退出的进程句柄仍然打得开（僵尸），先问退出码再谈采样
            code = wintypes.DWORD()
            if not _kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return None
            if code.value != 259:  # STILL_ACTIVE
                return None
            creation, exit_, kern, user = _FILETIME(), _FILETIME(), _FILETIME(), _FILETIME()
            if not _kernel32.GetProcessTimes(
                handle,
                ctypes.byref(creation),
                ctypes.byref(exit_),
                ctypes.byref(kern),
                ctypes.byref(user),
            ):
                return None
            mem = _PROCESS_MEMORY_COUNTERS()
            mem.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS)
            rss = None
            if _psapi.GetProcessMemoryInfo(handle, ctypes.byref(mem), mem.cb):
                rss = mem.WorkingSetSize / (1024 * 1024)
            started = _filetime_unix(creation)
            stats = ProcessStats(pid=pid, rss_mb=rss)
            stats._cpu_seconds = _filetime_seconds(kern) + _filetime_seconds(user)
            stats.uptime_s = max(0.0, time.time() - started)
        finally:
            _kernel32.CloseHandle(handle)
        stats.threads = _thread_count(pid)
        return stats

    def system_stats() -> SystemStats:
        mem = _MEMORYSTATUSEX()
        mem.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        total = avail = None
        if _kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
            total = mem.ullTotalPhys / (1024 * 1024)
            avail = mem.ullAvailPhys / (1024 * 1024)
        return SystemStats(
            cpu_count=os.cpu_count() or 1,
            load_1=None,  # Windows 没有 load average，别编一个假的
            mem_total_mb=total,
            mem_avail_mb=avail,
        )

else:  # pragma: no cover - 平台分支
    _CLK_TCK = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100

    def _read(path: str) -> str:
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                return fh.read()
        except OSError:
            return ""

    def _sample(pid: int) -> ProcessStats | None:
        raw = _read(f"/proc/{pid}/stat")
        if not raw:
            return None
        # 第 2 个字段是括起来的进程名，可能含空格，先把它切掉再按空格分列
        close = raw.rfind(")")
        fields = raw[close + 2 :].split()
        try:
            if fields[0] == "Z":  # 僵尸进程，别当成还在跑
                return None
            utime, stime = int(fields[11]), int(fields[12])
            threads = int(fields[17])
            start_ticks = int(fields[19])
        except (IndexError, ValueError):
            return None
        stats = ProcessStats(pid=pid, threads=threads)
        stats._cpu_seconds = (utime + stime) / _CLK_TCK
        try:
            with open("/proc/uptime", encoding="utf-8") as fh:
                total_uptime = float(fh.read().split()[0])
            stats.uptime_s = max(0.0, total_uptime - start_ticks / _CLK_TCK)
        except (OSError, ValueError, IndexError):
            stats.uptime_s = None
        status = _read(f"/proc/{pid}/status")
        for line in status.splitlines():
            if line.startswith("VmRSS:"):
                try:
                    stats.rss_mb = int(line.split()[1]) / 1024
                except (IndexError, ValueError):
                    pass
                break
        return stats

    def system_stats() -> SystemStats:
        total = avail = None
        for line in _read("/proc/meminfo").splitlines():
            key, _, rest = line.partition(":")
            parts = rest.split()
            if not parts:
                continue
            try:
                value = int(parts[0]) / 1024
            except ValueError:
                continue
            if key == "MemTotal":
                total = value
            elif key == "MemAvailable":
                avail = value
        try:
            load_1 = os.getloadavg()[0]
        except (OSError, AttributeError):
            load_1 = None
        return SystemStats(
            cpu_count=os.cpu_count() or 1,
            load_1=load_1,
            mem_total_mb=total,
            mem_avail_mb=avail,
        )


# ---------------------------------------------------------------- 对外接口

# pid -> 上一次采样。只保留最近访问的若干个，防止长期运行后表无限长大。
_LAST: dict[int, ProcessStats] = {}


def process_stats(pid: int) -> ProcessStats | None:
    """采样一次进程；进程已退出返回 None。

    CPU 百分比是"自上次调用以来"的平均占用（单核 100% 为满）。
    """
    now = time.monotonic()
    fresh = _sample(pid)
    if fresh is None:
        _LAST.pop(pid, None)
        return None

    previous = _LAST.get(pid)
    fresh._sampled_at = now
    if previous is not None and previous._sampled_at > 0:
        elapsed = now - previous._sampled_at
        if elapsed > 0.05:
            delta = fresh._cpu_seconds - previous._cpu_seconds
            fresh.cpu_percent = max(0.0, delta / elapsed * 100.0)
    _LAST[pid] = fresh

    if len(_LAST) > 64:
        for stale in list(_LAST)[:-32]:
            _LAST.pop(stale, None)
    return fresh


# ---------------------------------------------------------------- 整机指标

# 上一次整机 CPU 采样：(忙时间, 总时间)。
_CPU_PREV: dict[str, tuple[float, float]] = {}
# 上一次算出来的百分比：差分算不出来时沿用，别让界面跳回 None。
_CPU_LAST: dict[str, float] = {}


def system_cpu_percent() -> float | None:
    """整机 CPU 占用百分比（0-100）。

    为什么自己算而不用 psutil：面板的目标是 ``pip install`` 完就能跑，
    多一个编译依赖就多一批装不上的机器。Windows 上 ``GetSystemTimes``
    返回的是"开机以来的累计时间"，所以必须两次采样求差——第一次调用
    没有前值，返回 None，前端显示 ``—`` 就好，绝不编一个数字骗人。

    注意 Windows 的 kernel time **包含 idle**，所以
    ``busy = (kernel_delta - idle_delta) + user_delta``，
    直接把 kernel+user 当分子会把空闲算成满载。
    """
    if IS_WINDOWS:
        idle, kernel, user = _FILETIME(), _FILETIME(), _FILETIME()
        if not _kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return None
        idle_t = _filetime_seconds(idle)
        kernel_t = _filetime_seconds(kernel)
        user_t = _filetime_seconds(user)
        total = kernel_t + user_t
        busy = (kernel_t - idle_t) + user_t
    else:
        raw = ""
        try:
            with open("/proc/stat", encoding="utf-8") as fh:
                raw = fh.readline()
        except OSError:
            return None
        parts = raw.split()
        if len(parts) < 8 or parts[0] != "cpu":
            return None
        try:
            nums = [float(x) for x in parts[1:]]
        except ValueError:
            return None
        idle_t = nums[3] + (nums[4] if len(nums) > 4 else 0.0)  # idle + iowait
        total = sum(nums)
        busy = total - idle_t

    prev = _CPU_PREV.get("busy_total")
    _CPU_PREV["busy_total"] = (busy, total)
    if prev is None:
        return None
    prev_busy, prev_total = prev
    d_total = total - prev_total
    d_busy = busy - prev_busy
    if d_total <= 0:
        # 两次采样挨得太近（面板刷新、连续调接口）算不出差分。
        # 这里返回上一次的值而不是 None：否则界面上 CPU 会莫名其妙跳到 "—"。
        return _CPU_LAST.get("pct")
    pct = max(0.0, min(100.0, d_busy / d_total * 100.0))
    _CPU_LAST["pct"] = pct
    return pct
