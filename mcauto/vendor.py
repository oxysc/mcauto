"""离线包（vendor/）：把 VPS 上要下的东西提前备好，装的时候直接拿本地文件.

为什么要这一层：国内 VPS 拉 Adoptium 的 JDK（190 MB 起）、Paper 的构建快照、
Fabric 的 meta，速度经常只有几十 KB/s，装一个整合包能拖半小时。这些东西
**版本固定、内容固定**，完全可以在一台快机器上下载一次，塞进安装包里带过去。

约定（都可以被环境变量覆盖）：

    vendor/
      jdk/21/jdk-21.0.9+10/bin/java        # 直接是解压后的目录，VPS 上不用再解压
      jars/paper-1.21.1-132.jar            # 按"服务器会落地的文件名"命名
      jars/fabric-server-mc.1.21.1-…jar
      meta/                                # 按 URL 的 sha1 命名，小 JSON 缓存
        3f2a….json

三条使用路径，互不干扰：

1. ``http.download()`` 落盘前先问 ``stage()``：本地有同名文件就直接复制过去，
   连哈希都按调用方给的 sha1/sha512/size 复核，不对就走网络。
2. ``java._candidates()`` 把 ``vendor/jdk/*/bin/java`` 排在最前面，
   所以 ``require_java()`` 根本不会触发下载。
3. ``http.get_json()`` 先看 ``meta/<sha1(url)>.json``，有就用。

没装离线包时这一层全部是空操作，行为和以前完全一样。
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import unquote, urlparse

VENDOR_ENV = "MCAUTO_VENDOR"
OFFLINE_ENV = "MCAUTO_OFFLINE"

_PKG = Path(__file__).resolve().parent
_CHUNK = 256 * 1024


def root() -> Path | None:
    """离线包根目录；没有就返回 None.

    查找顺序：环境变量 → 包旁边的 ``vendor/``（zip 解压后的布局）→ 上一级。
    做成"没有就算了"而不是报错，是为了让源码运行的用户无感。
    """
    explicit = os.environ.get(VENDOR_ENV, "").strip()
    if explicit:
        path = Path(explicit).expanduser()
        return path if path.is_dir() else None
    for candidate in (_PKG.parent / "vendor", _PKG / "vendor"):
        if candidate.is_dir():
            return candidate
    return None


def offline() -> bool:
    """``MCAUTO_OFFLINE=1`` 时，网络失败会被明确说成"离线包里没有"，方便排查。"""
    return os.environ.get(OFFLINE_ENV, "").strip() not in ("", "0", "false", "False")


def _hash(path: Path, algo: str) -> str:
    h = hashlib.new(algo)
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(_CHUNK), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def matches(path: Path, *, sha1: str | None = None, sha512: str | None = None,
            size: int | None = None) -> bool:
    if not path.is_file():
        return False
    if size and path.stat().st_size != size:
        return False
    if sha1 and _hash(path, "sha1") != sha1.lower():
        return False
    if sha512 and _hash(path, "sha512") != sha512.lower():
        return False
    return True


def _names(url: str, dest: Path) -> list[str]:
    """一个下载可能对上的文件名：落盘名优先，其次 URL 末段/末段去引号."""
    names = [dest.name]
    base = unquote(Path(urlparse(url).path).name)
    for candidate in (base, dest.name):
        if candidate and candidate not in names:
            names.append(candidate)
    # 有的 URL 末段带查询串已经去掉；再兜一次"去扩展名前缀相同"的情况
    if base and "." in base:
        stem = base.split(".")[0]
        if stem and stem not in names:
            names.append(stem)
    return names


def _pool() -> list[Path]:
    """所有可能装着文件的目录。jars/ 优先，其次包根目录（有的包直接把 jar 平铺）。"""
    base = root()
    if base is None:
        return []
    out: list[Path] = []
    for sub in ("jars", "files", "."):
        d = base / sub if sub != "." else base
        if d.is_dir():
            out.append(d)
    return out


def _manifest_entry(url: str) -> dict | None:
    """清单里这条 URL 对应的条目.

    为什么要清单：服务器落地文件名是固定的（``paper.jar`` / ``server.jar`` /
    ``fabric-server-launch.jar``），不同 MC 版本全会撞名。所以包里按
    ``sha1(url)`` 存文件，再用清单把"哪个 URL → 哪个文件"对回去。
    """
    for entry in manifest().get("files") or []:
        if entry.get("url") == url:
            return entry
    return None


def find(url: str, dest: Path, *, sha1: str | None = None, sha512: str | None = None,
         size: int | None = None) -> Path | None:
    """在离线包里找这个下载对应的文件，找不到或对不上校验就返回 None。"""
    base = root()
    if base is None:
        return None

    entry = _manifest_entry(url)
    if entry and entry.get("file"):
        candidate = base / entry["file"]
        want_size = size or entry.get("size") or 0
        if candidate.is_file() and matches(candidate, sha1=sha1, sha512=sha512, size=want_size or None):
            return candidate

    for directory in _pool():
        for name in _names(url, dest):
            candidate = directory / name
            if candidate.is_file() and matches(candidate, sha1=sha1, sha512=sha512, size=size):
                return candidate
    return None


def stage(url: str, dest: Path, *, sha1: str | None = None, sha512: str | None = None,
          size: int | None = None, log=print) -> bool:
    """把离线包里的对应文件复制到 dest。成功返回 True。

    复制而不是硬链接：离线包常常在 U 盘/另一块盘上，跨卷硬链接会失败。
    目标存在时先比哈希，一致就直接复用（省一次 190 MB 的拷贝）。
    """
    if matches(dest, sha1=sha1, sha512=sha512, size=size):
        return True
    source = find(url, dest, sha1=sha1, sha512=sha512, size=size)
    if source is None:
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".fromvendor")
    try:
        shutil.copyfile(source, tmp)
    except OSError as exc:
        print(f"  [warn] 离线包文件复制失败（{exc}），改走网络", file=sys.stderr)
        try:
            tmp.unlink()
        except OSError:
            pass
        return False
    entry = _manifest_entry(url) or {}
    want_size = size or entry.get("size") or None
    if not matches(tmp, sha1=sha1, sha512=sha512, size=want_size):
        # 包里的文件和期望不符（被改过/版本不对）——宁可走网络，也不装个错的
        print(f"  [warn] 离线包里的 {source.name} 校验不通过，改走网络", file=sys.stderr)
        try:
            tmp.unlink()
        except OSError:
            pass
        return False
    os.replace(tmp, dest)
    log(f"  本地包: {entry.get('name') or source.name} → {dest.name}（没走网络）")
    return True


def jdk_dirs() -> list[Path]:
    """离线包里带的 JDK，按主版本号从大到小。

    只返回"含 java 可执行文件"的目录，避免把还没解压完的残包塞给调用方。
    """
    base = root()
    if base is None:
        return []
    jdk_root = base / "jdk"
    if not jdk_root.is_dir():
        return []
    exe = "java.exe" if os.name == "nt" else "java"
    out: list[tuple[int, Path]] = []
    for major_dir in jdk_root.iterdir():
        if not major_dir.is_dir():
            continue
        try:
            major = int(major_dir.name)
        except ValueError:
            major = 0
        # Adoptium 解压出来是 <jdk-homedir>/bin/java(.exe)，中间那层名字带版本号
        for exe_path in major_dir.glob(f"*/bin/{exe}"):
            out.append((major, exe_path))
    out.sort(key=lambda pair: pair[0], reverse=True)
    return [path for _, path in out]


def jdk_majors() -> list[str]:
    """离线包里带了哪几个 JDK 主版本（给 describe / vendor 命令显示用）。"""
    base = root()
    if base is None or not (base / "jdk").is_dir():
        return []
    out = [d.name for d in (base / "jdk").iterdir()
           if d.is_dir() and (d.name.isdigit() or d.name.isalpha())]
    return sorted(out, key=lambda s: (len(s), s))


def meta_path(url: str) -> Path | None:
    base = root()
    if base is None:
        return None
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()
    return base / "meta" / f"{digest}.json"


def meta_bytes(url: str) -> bytes | None:
    """离线包里缓存的这个 URL 的 JSON（没有就 None）。"""
    path = meta_path(url)
    if path is not None and path.is_file():
        return path.read_bytes()
    return None


def cache_meta(url: str, data: bytes) -> None:
    """把一次成功的 JSON 响应写进离线包目录（打包脚本用；运行时也顺手缓存）。"""
    path = meta_path(url)
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    except OSError:
        pass


def wheel_count() -> int:
    """包里带了多少个 Python 轮子（面板依赖，离线装用）。"""
    base = root()
    if base is None or not (base / "wheels").is_dir():
        return 0
    return sum(1 for _ in (base / "wheels").glob("*.whl"))


def describe() -> str:
    """一行人类可读的离线包状态，给 ``mcauto doctor`` / 安装日志用。"""
    base = root()
    if base is None:
        return "离线包: 没有（所有依赖从网上拉）"
    jars = list((base / "jars").glob("*")) if (base / "jars").is_dir() else []
    total = sum(f.stat().st_size for f in jars if f.is_file())
    majors = ", ".join(jdk_majors()) or "无"
    wheels = wheel_count()
    extra = f"  ·  轮子 {wheels} 个" if wheels else ""
    return (f"离线包: {base}  ·  JDK {majors}  ·  jar {len(jars)} 个 / "
            f"{total / 1048576:.0f} MB{extra}")


def manifest(base: Path | None = None) -> dict:
    """读离线包自己的清单（打包脚本写的），没有就给个空壳。"""
    target = (base or root())
    if target is None:
        return {"files": []}
    path = target / "MANIFEST.json"
    if not path.is_file():
        return {"files": []}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"files": []}


def iter_names(names: Iterable[str]) -> list[str]:
    """小工具：去重保序，打包脚本拼文件名时用。"""
    seen: set[str] = set()
    out: list[str] = []
    for name in names:
        if name and name not in seen:
            seen.add(name)
            out.append(name)
    return out
