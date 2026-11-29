"""按这台机器的实际情况算出该给多少内存、开几个 GC 线程、视距给多大。

为什么需要单独一个模块：整合包模板里写的 ``4G`` 是"给 4 GB 小机器也能跑"的
下限值。同一份模板放到 16 核 64 GB 的 Windows Server 上，它照样只要 4 GB，
而 JVM 那边又默认按"逻辑核数"开一堆 GC 线程——内存给少了会频繁 Full GC，
线程开多了在 MC 这种单线程主导的负载上纯属抢 CPU。

所以这里把两件事一起算：

* 堆内存：按物理内存的 45% 给，夹在 1–12 GB 之间，并且永远给系统留够 2 GB。
* 多核参数：``-XX:ActiveProcessorCount`` 显式声明核数（Windows Server 上
  处理器亲和性/作业对象限制有时会让 JVM 只看到一半），``-XX:ParallelGCThreads``
  按 JDK 的公式算但封顶 8（MC 到 8 条 GC 线程之后再涨没有意义，Aikar 也是这个口径），
  ``-XX:ConcGCThreads`` 取它的四分之一。

全部数值都是可解释的：``plan()`` 返回的 ``notes`` 会写清楚每一刀为什么这么切，
``mcauto tune`` 直接把这段打印出来，用户不用信我，可以自己对着改。
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = [
    "Hardware",
    "detect",
    "heap_mb",
    "heap_str",
    "jvm_flags",
    "default_jvm_flags",
    "properties",
    "plan",
    "format_plan",
    "apply_to",
]

# Aikar 那套 G1 参数里与机器无关的部分（内存在下面按需插入）
_AIKAR_FIXED = [
    "-XX:+UseG1GC",
    "-XX:+ParallelRefProcEnabled",
    "-XX:MaxGCPauseMillis=200",
    "-XX:+UnlockExperimentalVMOptions",
    "-XX:+DisableExplicitGC",
    "-XX:+AlwaysPreTouch",
    "-XX:G1NewSizePercent=30",
    "-XX:G1MaxNewSizePercent=40",
    "-XX:G1ReservePercent=20",
    "-XX:G1HeapWastePercent=5",
    "-XX:G1MixedGCCountTarget=4",
    "-XX:InitiatingHeapOccupancyPercent=15",
    "-XX:G1MixedGCLiveThresholdPercent=90",
    "-XX:G1RSetUpdatingPauseTimePercent=5",
    "-XX:SurvivorRatio=32",
    "-XX:+PerfDisableSharedMem",
    "-XX:MaxTenuringThreshold=1",
    "-Dusing.aikars.flags=https://mcflags.emc.gs",
    "-Daikars.new.flags=true",
    # 崩溃现场留档。相对路径 → 落在 <实例>/logs/，不会弄脏工作目录。
    "-XX:ErrorFile=logs/hs_err_pid%p.log",
    "-XX:+HeapDumpOnOutOfMemoryError",
    "-XX:HeapDumpPath=logs/",
]


@dataclass
class Hardware:
    """够用来调参的一组机器信息，全部可序列化。"""

    os_name: str = "?"
    os_release: str = "?"
    product: str = ""
    is_server: bool = False
    machine: str = "?"
    cpu_model: str = "?"
    cores_physical: int = 1
    cores_logical: int = 1
    ram_mb: int = 0
    disk_free_mb: int = 0
    disk_total_mb: int = 0
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "os_name": self.os_name,
            "os_release": self.os_release,
            "product": self.product,
            "is_server": self.is_server,
            "machine": self.machine,
            "cpu_model": self.cpu_model,
            "cores_physical": self.cores_physical,
            "cores_logical": self.cores_logical,
            "ram_mb": self.ram_mb,
            "disk_free_mb": self.disk_free_mb,
            "disk_total_mb": self.disk_total_mb,
        }


# ---------------------------------------------------------------- 探测


def _win_registry_product() -> tuple[str, str, bool]:
    """返回 (ProductName, CurrentBuildNumber, 是否服务器版)。

    ``platform`` 在 Windows Server 上给出的 release 是 "10" 或 "2022Server"
    这类含糊值，真正区分 Server 与桌面版的是注册表里的 ProductName。
    """
    try:
        import winreg
    except ImportError:
        return "", "", False
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
        ) as key:
            product = str(winreg.QueryValueEx(key, "ProductName")[0])
            build = str(winreg.QueryValueEx(key, "CurrentBuildNumber")[0])
    except OSError:
        return "", "", False
    return product, build, "server" in product.lower()


def _win_cpu_info() -> tuple[str, int, int]:
    """(型号, 物理核, 逻辑核)。PowerShell 拿不到就退回 os.cpu_count()。"""
    script = (
        "$c = Get-CimInstance Win32_Processor | Select-Object -First 1 "
        "Name,NumberOfCores,NumberOfLogicalProcessors; "
        "$c | ConvertTo-Json -Compress"
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        if out.returncode == 0 and out.stdout.strip():
            import json

            data = json.loads(out.stdout.strip())
            if isinstance(data, list):
                data = data[0]
            logical = int(data.get("NumberOfLogicalProcessors") or 0)
            physical = int(data.get("NumberOfCores") or 0)
            model = str(data.get("Name") or "?").strip()
            if logical > 0:
                return model, max(1, physical or logical // 2), logical
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    logical = os.cpu_count() or 1
    return "?", max(1, logical // 2), logical


def _linux_cpu_info() -> tuple[str, int, int]:
    model = "?"
    physical = 0
    logical = 0
    ids: set[str] = set()
    try:
        text = Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace")
    except OSError:
        logical = os.cpu_count() or 1
        return model, max(1, logical // 2), logical
    for line in text.splitlines():
        key, _, value = line.partition(":")
        key = key.strip()
        value = value.strip()
        if key == "model name" and model == "?":
            model = value
        elif key == "processor":
            logical += 1
        elif key == "physical id":
            ids.add(value)
        elif key == "cpu cores" and physical == 0:
            try:
                physical = int(value)
            except ValueError:
                pass
    sockets = max(1, len(ids))
    if physical and sockets:
        physical = physical * sockets
    return model, max(1, physical or max(1, logical // 2)), max(1, logical)


def _disk(path: Path) -> tuple[int, int]:
    for probe in (path, path.anchor and Path(path.anchor) or Path(".")):
        try:
            usage = shutil.disk_usage(str(probe))
            return usage.free // (1024 * 1024), usage.total // (1024 * 1024)
        except OSError:
            continue
    return 0, 0


def detect(data_dir: Path | None = None) -> Hardware:
    """探测本机硬件。不抛异常——拿不到就给保守值并在 ``notes`` 里说明。"""
    hw = Hardware()
    hw.os_name = platform.system()
    hw.os_release = platform.release() or "?"
    hw.machine = platform.machine() or "?"
    if hw.os_name == "Windows":
        product, build, is_server = _win_registry_product()
        if product:
            hw.product = product
            hw.is_server = is_server
            hw.os_release = f"{product} (build {build})" if build else product
        hw.cpu_model, hw.cores_physical, hw.cores_logical = _win_cpu_info()
    else:
        hw.cpu_model, hw.cores_physical, hw.cores_logical = _linux_cpu_info()

    from .stats import system_stats

    try:
        sysinfo = system_stats()
        hw.ram_mb = int(sysinfo.mem_total_mb)
        if hw.cores_logical <= 1 and sysinfo.cpu_count > 1:
            hw.cores_logical = sysinfo.cpu_count
    except Exception:  # noqa: BLE001 - 探测失败不该挡住调参
        hw.notes.append("读不到系统内存信息，内存按 4 GB 保守估")

    if hw.ram_mb <= 0:
        hw.ram_mb = 4096
    if hw.cores_logical <= 0:
        hw.cores_logical = os.cpu_count() or 1
    if hw.cores_physical <= 0:
        hw.cores_physical = max(1, hw.cores_logical // 2)

    root = data_dir or Path.home()
    hw.disk_free_mb, hw.disk_total_mb = _disk(Path(root))
    return hw


# ---------------------------------------------------------------- 计算


def heap_mb(hw: Hardware, share: int = 1) -> int:
    """建议堆大小（MB）。

    取物理内存的 45%，再按下面的夹逼：
    * 上限 12 GB —— 再大 GC 停顿反而变长，MC 也用不完；
    * 下限 1 GB —— 低于这个连原版都紧；
    * 永远给系统留 2 GB（Windows Server 本身 + 我们的面板要几百 MB）；
    * 对齐到 512 MB，方便读。

    ``share`` 是"这台机器上要同时开几个服务端"：同一台机上开两个，就各拿一半，
    否则两个实例都按整机 45% 要内存，一起跑就互相挤到 swap 上（比单开还慢）。
    """
    if hw.ram_mb <= 0:
        return 2048
    share = max(1, int(share))
    target = int(hw.ram_mb * 0.45 / share)
    target = min(target, 12288)
    target = min(target, max(1024, hw.ram_mb - 2048))
    target = max(1024, target)
    return max(512, (target // 512) * 512)


def heap_str(hw: Hardware | None = None, share: int = 1) -> str:
    """``heap_mb`` 的 "6G" 形式。"""
    mb = heap_mb(hw or detect(), share)
    return f"{mb // 1024}G" if mb % 1024 == 0 else f"{mb}M"


def _parallel_gc_threads(cores: int) -> int:
    """JDK 的默认公式，封顶 8。

    官方公式（>8 核时 ``8 + (n-8)*5/8``）在 32 核机器上会算出 23 条 GC 线程，
    对 MC 这种"一个主线程干活"的负载只会互相抢核。8 条足够，再多不加。
    """
    if cores <= 8:
        return max(1, cores)
    return 8


def jvm_flags(hw: Hardware | None = None, heap: int | None = None) -> list[str]:
    """按机器和堆大小生成完整 JVM 参数（Aikar 基线 + 多核参数）。"""
    hw = hw or detect()
    heap = heap or heap_mb(hw)
    cores = max(1, hw.cores_logical)
    physical = max(1, hw.cores_physical)
    parallel = _parallel_gc_threads(cores)
    conc = max(1, parallel // 4)

    if heap >= 8192:
        region = "16M"
    elif heap >= 4096:
        region = "8M"
    else:
        region = "4M"

    flags = [
        # 让 JVM 看到全部逻辑核：Windows Server 上受亲和性/作业对象限制时
        # 它可能只认出物理核，GC 线程上限也跟着变小。
        f"-XX:ActiveProcessorCount={cores}",
        f"-XX:ParallelGCThreads={parallel}",
        f"-XX:ConcGCThreads={conc}",
        f"-XX:G1HeapRegionSize={region}",
    ]
    flags.extend(_AIKAR_FIXED)
    if hw.ram_mb >= 16384 and physical >= 8:
        # 堆够大时预触页面（Aikar 已开 AlwaysPreTouch）之外，再让 G1 早一点
        # 开始并发标记，避免大堆在 45% 处才开始收集导致尖峰。
        flags.append("-XX:G1PeriodicGCInterval=60000")
    return flags


_cache: list[str] | None = None


def default_jvm_flags() -> list[str]:
    """给 loaders 用的按机器调好的默认参数（探测结果缓存，只算一次）。"""
    global _cache
    if _cache is None:
        _cache = jvm_flags()
    return list(_cache)


def properties(hw: Hardware | None = None, heap: int | None = None) -> dict[str, str]:
    """``server.properties`` 里跟性能有关的几项建议值。

    只返回 vanilla 认得的键（Spigot/Paper 那些 ``entity-activation-range``
    是插件配置，写了 vanilla 会当未知键忽略，不如不写）。
    """
    hw = hw or detect()
    heap = heap or heap_mb(hw)
    cores = max(1, hw.cores_physical)

    if cores <= 2:
        view = 6
    elif cores <= 4:
        view = 8
    else:
        view = 10
    if heap < 3072:
        view = min(view, 6)
    sim = max(4, view - 4)

    if heap >= 8192:
        players = 50
    elif heap >= 4096:
        players = 20
    else:
        players = 10

    return {
        "view-distance": str(view),
        "simulation-distance": str(sim),
        "max-players": str(players),
        # 压缩交给 CPU：低于 256 字节的包不值得压。CPU 特别弱就干脆关掉。
        "network-compression-threshold": "-1" if cores <= 2 else "256",
        # 每次存盘强制刷盘是卡顿大户，Paper 也建议关
        "sync-chunk-writes": "false",
        "entity-broadcast-range-percentage": "100" if cores > 4 else "80",
    }


def plan(
    hw: Hardware | None = None, heap: int | None = None, share: int = 1
) -> dict[str, Any]:
    """一份完整的建议，含给人看的解释。``share`` 见 :func:`heap_mb`。"""
    hw = hw or detect()
    heap = heap or heap_mb(hw, share)
    cores_l = max(1, hw.cores_logical)
    parallel = _parallel_gc_threads(cores_l)

    notes = [
        f"CPU：{hw.cpu_model}（{hw.cores_physical} 物理核 / {cores_l} 逻辑核）"
        + ("，服务器系统" if hw.is_server else ""),
        f"内存：{hw.ram_mb / 1024:.1f} GB",
        f"建议堆：{heap} MB（物理内存的 45%"
        + (f" ÷ {share} 个实例" if share > 1 else "")
        + "，上限 12 GB，且给系统留 2 GB）",
        f"GC 线程：Parallel={parallel}（核数 {cores_l} 封顶 8），"
        f"Conc={max(1, parallel // 4)}（四分之一）",
        f"ActiveProcessorCount={cores_l}：显式告诉 JVM 有几个核，"
        "避免 Windows Server 上它自己只认出物理核",
    ]
    if hw.ram_mb < 8192:
        notes.append("内存偏小：视距和最大玩家数已经压到保守值，别再往上加 mod")
    if hw.cores_physical <= 2:
        notes.append("只有 2 个物理核：建议关掉网络压缩（threshold=-1），压缩比 CPU 更贵")
    if hw.disk_free_mb and hw.disk_free_mb < 5120:
        notes.append(
            f"磁盘只剩 {hw.disk_free_mb / 1024:.1f} GB：一个中等整合包实例约 2–4 GB，"
            "装之前先清点空间"
        )

    return {
        "hardware": hw.as_dict(),
        "heap_mb": heap,
        "heap": f"{heap // 1024}G" if heap % 1024 == 0 else f"{heap}M",
        "jvm_flags": jvm_flags(hw, heap),
        "properties": properties(hw, heap),
        "notes": notes,
    }


def format_plan(p: dict[str, Any] | None = None) -> str:
    """把 plan 排成人读的几段文字。"""
    p = p or plan()
    hw = p["hardware"]
    out = ["硬件", f"  系统    {hw['os_release']}", f"  CPU     {hw['cpu_model']}"]
    out.append(
        f"          物理核 {hw['cores_physical']} / 逻辑核 {hw['cores_logical']}"
        + ("  （Windows Server）" if hw["is_server"] else "")
    )
    out.append(f"  内存    {hw['ram_mb'] / 1024:.1f} GB")
    if hw["disk_total_mb"]:
        out.append(
            f"  磁盘    剩余 {hw['disk_free_mb'] / 1024:.1f} GB / "
            f"共 {hw['disk_total_mb'] / 1024:.1f} GB"
        )
    out.append("")
    out.append("建议")
    for note in p["notes"]:
        out.append(f"  · {note}")
    out.append("")
    out.append(f"堆参数  -Xms{p['heap']} -Xmx{p['heap']}")
    out.append("JVM 参数")
    for flag in p["jvm_flags"]:
        out.append(f"  {flag}")
    out.append("")
    out.append("server.properties 建议")
    for key, value in p["properties"].items():
        out.append(f"  {key}={value}")
    return "\n".join(out)


def apply_to(instance: Any, p: dict[str, Any] | None = None, *, write_props: bool = True) -> list[str]:
    """把建议写进一个实例。

    返回做了哪些改动的说明；``write_props=False`` 时只动内存和 JVM 参数
    （正在运行的实例不适合改 properties，改了下一次启动才生效但会覆盖用户手改的）。
    """
    from .manager import read_properties, write_properties

    p = p or plan()
    changed: list[str] = []

    old_memory = instance.meta.memory
    if old_memory != p["heap"]:
        instance.meta.memory = p["heap"]
        changed.append(f"堆内存 {old_memory} → {p['heap']}")

    launcher = instance.meta.launcher or {}
    old_flags = list(launcher.get("jvm_flags") or [])
    if old_flags != p["jvm_flags"]:
        launcher["jvm_flags"] = list(p["jvm_flags"])
        instance.meta.launcher = launcher
        changed.append(f"JVM 参数 {len(old_flags)} 条 → {len(p['jvm_flags'])} 条")

    if write_props:
        path = instance.path / "server.properties"
        if path.is_file():
            current = read_properties(path)
            updates = {}
            for key, value in p["properties"].items():
                # 没写过的键才补，写过的不动用户的设置
                if key not in current:
                    updates[key] = value
            if updates:
                current.update(updates)
                write_properties(path, current)
                changed.append("server.properties 补了 " + ", ".join(sorted(updates)))

    instance.save()
    return changed
