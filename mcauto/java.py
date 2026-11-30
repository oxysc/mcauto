"""Java 运行时：找、验、装.

整合包对 Java 版本很挑：1.20.5 之前要 17，1.20.5~1.21.x 要 21，
26.x 起要 25+。版本不对的典型症状是启动瞬间
``UnsupportedClassVersionError`` 或加载器 installer 直接崩。

所以这里不假设 ``java`` 能用，而是：
  1. 扫描候选（JAVA_HOME / PATH / 自动下载的 JDK / 常见安装目录）
  2. 逐个跑 ``java -version`` 解析主版本
  3. 挑第一个满足要求的
  4. 都不满足时从 Adoptium 下一个
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import sys
import urllib.parse
import zipfile
from pathlib import Path

from . import http, vendor
from .config import ADOPTIUM_BINARY, Settings

_VERSION_RE = re.compile(r'version "(\d+)(?:\.(\d+))?')

# Minecraft 版本 -> 需要的 Java 主版本
def required_java(mc_version: str) -> int:
    minor = _mc_minor(mc_version)
    if minor is None:
        return 21
    if minor >= 26:      # 26.x 及以后
        return 25
    if minor >= 21:      # 1.21.x
        return 21
    if minor >= 20.5:    # 1.20.5 ~ 1.20.6
        return 21
    if minor >= 18:      # 1.18 ~ 1.20.4
        return 17
    return 17


def _mc_minor(mc_version: str) -> float | None:
    """把 "1.21.1" 变成 21.1，"26.3" 变成 26.3；无法解析返回 None。"""
    parts = re.findall(r"\d+", mc_version or "")
    if not parts:
        return None
    try:
        if parts[0] == "1" and len(parts) >= 2:
            major, minor = int(parts[1]), int(parts[2]) if len(parts) > 2 else 0
            return major + minor / 100.0
        major = int(parts[0])
        minor = int(parts[1]) if len(parts) > 1 else 0
        return major + minor / 100.0
    except (ValueError, IndexError):
        return None


def java_major(exe: Path | str) -> int | None:
    exe = Path(exe)
    if not exe.is_file():
        return None
    try:
        out = subprocess.run(
            [str(exe), "-version"],
            capture_output=True,
            text=True,
            timeout=25,
            errors="replace",
        )
    except (OSError, subprocess.SubprocessError):
        return None
    text = (out.stderr or "") + (out.stdout or "")
    m = _VERSION_RE.search(text)
    if not m:
        return None
    major = int(m.group(1))
    if major == 1 and m.group(2):  # 老式 1.8.0_xxx
        major = int(m.group(2))
    return major


def _candidates(settings: Settings) -> list[Path]:
    out: list[Path] = []

    def add(p: str | os.PathLike[str] | None) -> None:
        if not p:
            return
        path = Path(p)
        if path.is_dir():
            exe = path / ("java.exe" if os.name == "nt" else "bin/java")
            if exe.is_file():
                out.append(exe)
            alt = path / "bin" / ("java.exe" if os.name == "nt" else "java")
            if alt.is_file():
                out.append(alt)
        elif path.is_file():
            out.append(path)

    # 离线包自带的 JDK 排最前：VPS 上 Adoptium 往往只有几十 KB/s，
    # 包里带了就不该再去下载一遍。
    for exe in vendor.jdk_dirs():
        add(exe)

    add(os.environ.get("JAVA_HOME"))
    add(os.environ.get("JDK_HOME"))
    found = shutil.which("java")
    if found:
        out.append(Path(found))

    # 我们自己下的 JDK
    if settings.jdk_dir.is_dir():
        exe_name = "java.exe" if os.name == "nt" else "java"
        for child in sorted(settings.jdk_dir.iterdir(), reverse=True):
            add(child)
            # 只认 java.exe / java，不能用 "java*"，否则会把 java.dll、javac.exe
            # 这些也当候选丢进来，每个都要跑一次 -version，白白等超时。
            for exe in child.glob(f"*/bin/{exe_name}"):
                add(exe)

    patterns: list[str] = []
    if os.name == "nt":
        roots = [
            r"C:\Program Files\Java",
            r"C:\Program Files\Eclipse Adoptium",
            r"C:\Program Files\Microsoft",
            r"C:\Program Files\Amazon Corretto",
            r"C:\Program Files\BellSoft",
            r"C:\Program Files\Zulu",
        ]
        for root in roots:
            p = Path(root)
            if p.is_dir():
                patterns.extend(str(d) for d in p.iterdir() if d.is_dir())
    else:
        for root in ("/usr/lib/jvm", "/usr/java", "/opt/java", "/opt/jdk", str(Path.home() / ".jdks")):
            p = Path(root)
            if p.is_dir():
                patterns.extend(str(d) for d in p.iterdir())

    for base in patterns:
        exe = Path(base) / "bin" / ("java.exe" if os.name == "nt" else "java")
        if exe.is_file():
            out.append(exe)

    # 去重保序
    seen: set[str] = set()
    uniq: list[Path] = []
    for p in out:
        key = str(p).lower()
        if key in seen:
            continue
        seen.add(key)
        uniq.append(p)
    return uniq


def find_java(
    settings: Settings, min_major: int = 21, *, exact: bool = False
) -> tuple[Path | None, int | None]:
    """找一个可用的 java。

    优先返回主版本**正好等于** min_major 的那个：Minecraft 和大量 mod 会在
    ``fabric.mod.json`` / ``mods.toml`` 里把 Java 主版本写成硬依赖（Cobblemon
    就写着 ``depends java @ [21]``），装 27 上去会直接被加载器拒绝，报
    "需要 Java 21 但已安装 27"。所以"能用更高的版本"这件事在 mod 面前不成立。

    ``exact=True`` 时没有正好匹配的就返回 (None, None)，让调用方去下载；
    否则退回到"大于等于 min_major 里最小的那个"。
    """
    found: list[tuple[Path, int]] = []
    for exe in _candidates(settings):
        major = java_major(exe)
        if major is not None:
            found.append((exe, major))
    for exe, major in found:
        if major == min_major:
            return exe, major
    if exact:
        return None, None
    ok = [(e, m) for e, m in found if m >= min_major]
    if ok:
        return min(ok, key=lambda pair: pair[1])
    return None, None


def list_java(settings: Settings) -> list[tuple[Path, int | None]]:
    out: list[tuple[Path, int | None]] = []
    for exe in _candidates(settings):
        out.append((exe, java_major(exe)))
    return out


def _adoptium_platform() -> tuple[str, str]:
    if os.name == "nt":
        return "windows", "x64"
    machine = platform.machine().lower()
    arch = "aarch64" if machine in ("aarch64", "arm64") else "x64"
    return "linux", arch


# 官方 API 会 302 到 GitHub Releases；从国内（尤其机房 VPS）实测只有 0.07 MB/s，
# 190 MB 的 JDK 要下四十多分钟，用户等不下去。国内镜像同一文件实测 8.68 MB/s（快 120 倍）。
# 镜像目录页直接给文件名，所以给一条"抓目录 → 拼 URL"的路，官方 API 只作最后兜底。
#
# 顺序按实测排：
#   mirrors.cernet.edu.cn —— 联合镜像站，自动挑最近的校园镜像。Adoptium 目前还没进联邦（404），
#                            放在最前面只是"进了就自动生效"，404 的代价只有一次请求。
#   tuna / nju            —— 实测都带 Adoptium 目录，204 ms / 140 ms。
#   huaweicloud           —— 目录页在，但没有文件链接，属于碰运气。
ADOPTIUM_MIRRORS = (
    "https://mirrors.cernet.edu.cn/Adoptium/{major}/jdk/{arch}/{os}/",
    "https://mirrors.tuna.tsinghua.edu.cn/Adoptium/{major}/jdk/{arch}/{os}/",
    "https://mirrors.nju.edu.cn/adoptium/{major}/jdk/{arch}/{os}/",
    "https://mirrors.huaweicloud.com/adoptium/{major}/jdk/{arch}/{os}/",
)


def _mirror_templates() -> tuple[str, ...]:
    """MCAUTO_JDK_MIRROR 可以塞自己的镜像（用 {major}/{arch}/{os} 占位），塞了就只用它。"""
    extra = os.environ.get("MCAUTO_JDK_MIRROR", "").strip()
    if extra:
        return tuple(part.strip() for part in extra.split(",") if part.strip())
    return ADOPTIUM_MIRRORS


def _version_key(name: str) -> tuple:
    """从 OpenJDK21U-jdk_x64_linux_hotspot_21.0.13.1_2.tar.gz 抓出版本号排序。"""
    m = re.search(r"hotspot_([\d._]+?)\.(?:tar\.gz|zip)$", name)
    if not m:
        return ()
    return tuple(int(p) for p in re.findall(r"\d+", m.group(1)))


def mirror_archives(major: int, os_name: str, arch: str) -> list[str]:
    """从镜像目录页抓出该平台所有 JDK 归档，新的排前面。失败返回空列表。"""
    suffix = ".zip" if os_name == "windows" else ".tar.gz"
    tag = f"jdk_{arch}_{os_name}_hotspot"
    found: list[str] = []
    for template in _mirror_templates():
        base = template.format(major=major, arch=arch, os=os_name)
        try:
            # 只试一次、短超时：镜像 404 是常态（联邦里没这个仓库），不该为它重试三遍。
            html = http.get_bytes(base, timeout=8, retries=1, limit=400_000).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - 镜像挂了就换下一个
            continue
        links = re.findall(r'href="([^"]+)"', html)
        names = [ln for ln in links if tag in ln and ln.endswith(suffix)]
        if not names:
            continue
        names.sort(key=_version_key, reverse=True)
        for name in names[:3]:
            found.append(urllib.parse.urljoin(base, name))
        if found:
            break
    return found


def jdk_urls(major: int, os_name: str, arch: str) -> list[str]:
    """按"镜像优先、官方兜底"给出候选下载地址。"""
    urls = mirror_archives(major, os_name, arch)
    urls.append(
        f"{ADOPTIUM_BINARY}/{major}/ga/{os_name}/{arch}/jdk/hotspot/normal/eclipse"
        f"?project=jdk&vendor=eclipse"
    )
    return urls


def install_jdk(settings: Settings, major: int, log=print) -> Path:
    """下载 Temurin JDK 到 settings.jdk_dir/<major>/。返回 java 路径。"""
    settings.ensure()
    target_dir = settings.jdk_dir / str(major)
    exe_name = "java.exe" if os.name == "nt" else "bin/java"
    existing = list(target_dir.glob(f"*/bin/{exe_name}"))
    if existing:
        return existing[0]

    os_name, arch = _adoptium_platform()
    suffix = "zip" if os_name == "windows" else "tar.gz"
    urls = jdk_urls(major, os_name, arch)
    log(f"  下载 JDK {major} ({os_name}/{arch}) … 候选 {len(urls)} 个源")
    target_dir.mkdir(parents=True, exist_ok=True)

    archive = settings.cache_dir / f"temurin-{major}-{os_name}-{arch}.{suffix}"
    error: Exception | None = None
    for index, url in enumerate(urls, 1):
        host = urllib.parse.urlparse(url).netloc
        try:
            log(f"  [{index}/{len(urls)}] {host}")
            http.download(url, archive, timeout=180, progress=True, label=f"JDK {major}")
            break
        except (RuntimeError, OSError) as exc:
            error = exc
            log(f"  这个源不行（{exc}），换下一个")
            archive.unlink(missing_ok=True)
    else:
        raise RuntimeError(f"JDK {major} 所有下载源都失败，最后一个错误：{error}")

    if suffix == "zip":
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(target_dir)
    else:
        import tarfile

        with tarfile.open(archive, "r:gz") as tf:
            tf.extractall(target_dir, filter="data")

    for exe in target_dir.glob(f"*/bin/{exe_name}"):
        major_found = java_major(exe)
        if major_found:
            log(f"  JDK {major_found} 就绪: {exe}")
            return exe
    raise RuntimeError(f"JDK {major} 解压后没有找到可用的 java")


def require_java(
    settings: Settings,
    min_major: int,
    *,
    exact: bool = False,
    auto_install: bool = True,
    log=print,
) -> tuple[Path, int]:
    exe, major = find_java(settings, min_major, exact=exact)
    if exe is not None and major is not None:
        return exe, major

    if auto_install:
        want = f"正好 {min_major}" if exact else f"{min_major}+"
        log(f"  本机没有 Java {want}，自动下载 Temurin JDK {min_major} …")
        try:
            exe = install_jdk(settings, min_major, log=log)
        except (RuntimeError, OSError) as exc:
            # 下载失败就退回"版本比要求的更高也能跑"的老路，别直接崩掉
            fallback, fallback_major = find_java(settings, min_major, exact=False)
            if fallback is not None and fallback_major is not None:
                log(f"  下载失败（{exc}），改用 Java {fallback_major}: {fallback}")
                return fallback, fallback_major
            raise
        major_found = java_major(exe)
        if not major_found or major_found < min_major:
            raise RuntimeError(f"自动安装的 JDK 版本不足: {exe} -> {major_found}")
        return exe, major_found

    hint = f"正好 Java {min_major}" if exact else f"Java {min_major}+"
    raise RuntimeError(f"需要{hint}，但本机没找到。请安装 JDK {min_major}，或去掉 --no-java 让工具自己下")
