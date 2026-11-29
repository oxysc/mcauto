"""世界/存档搬运：服务端世界 ⇄ 客户端单机存档。

## 先说清楚一件事：这里没有"格式转换"

Minecraft 的服务端世界和客户端单机存档是**同一种东西**——都是
``level.dat`` + ``region/*.mca`` + 一堆 ``<命名空间>/<文件>``。把服务端的
``world/`` 整个塞进 ``.minecraft/saves/<名字>/``，单机就能进；反过来把
``saves/<名字>/`` 塞成服务端的 ``world/``，服务器也能开。所以这个模块做的是
**搬运 + 校验 + 收尾**，不是转码：

1. **搬**：目录整体复制（不是逐文件重新序列化，避免把区块读坏）。
2. **校验**：``level.dat`` 必须是 gzip 出来的 NBT 且能读出 ``DataVersion``——
   没有它就只是个文件夹，客户端会显示"世界已损坏"，早期失败比进去之后崩溃好。
3. **收尾**：删掉 ``session.lock``（服务端用它独占世界，带到客户端会让单机
   认为世界被占用；反过来客户端留下的 lock 会让服务器拒绝启动）。

## DataVersion 的作用

``level.dat`` 里有个整数 ``DataVersion``（1.17.1 是 2724、1.21.1 是 3955 这种）。
用高于当前客户端的版本导出的世界，客户端会拒绝或要求"升级前先备份"。所以我
们只报告它、并在导出文件名里带上，不假装能降级——真正的降级要重写区块格式，
那是第三方工具（Amulet/MCA Selector）的事，不是本模块该硬做的。
"""

from __future__ import annotations

import gzip
import os
import shutil
import struct
import time
import zipfile
from pathlib import Path
from typing import Any

# NBT 里我们要读的字段都在这一层，不需要完整实现一个 NBT 库
_TAG_END = 0
_TAG_BYTE = 1
_TAG_SHORT = 2
_TAG_INT = 3
_TAG_LONG = 4
_TAG_FLOAT = 5
_TAG_DOUBLE = 6
_TAG_BYTE_ARRAY = 7
_TAG_STRING = 8
_TAG_LIST = 9
_TAG_COMPOUND = 10
_TAG_INT_ARRAY = 11
_TAG_LONG_ARRAY = 12

_FIXED_SIZES = {
    _TAG_BYTE: 1,
    _TAG_SHORT: 2,
    _TAG_INT: 4,
    _TAG_LONG: 8,
    _TAG_FLOAT: 4,
    _TAG_DOUBLE: 8,
}

# 这些是"客户端存档里不需要、带过去反而出事"的文件
_SKIP_NAMES = {"session.lock", "level.dat_old", "level.dat_mcr"}

SAVE_DIR_NAME = "saves"


class WorldError(RuntimeError):
    """世界读不了/搬不动。消息是给用户看的中文。"""


# ---------------------------------------------------------------- NBT 最小读取


class _Reader:
    __slots__ = ("buf", "pos")

    def __init__(self, buf: bytes) -> None:
        self.buf = buf
        self.pos = 0

    def take(self, n: int) -> bytes:
        end = self.pos + n
        if end > len(self.buf):
            raise WorldError("level.dat 结构不完整（读越界）")
        chunk = self.buf[self.pos : end]
        self.pos = end
        return chunk

    def unpack(self, fmt: str, n: int) -> Any:
        (value,) = struct.unpack(fmt, self.take(n))
        return value

    def string(self) -> str:
        length = self.unpack(">H", 2)
        return self.take(length).decode("utf-8", "replace")


def _skip_payload(reader: _Reader, tag: int) -> None:
    """跳过某个 tag 的值（长度已知的类型）——只在需要时用于未知字段。"""
    if tag in _FIXED_SIZES:
        reader.take(_FIXED_SIZES[tag])
    elif tag == _TAG_STRING:
        reader.string()
    elif tag == _TAG_BYTE_ARRAY:
        n = reader.unpack(">i", 4)
        reader.take(max(0, n))
    elif tag == _TAG_INT_ARRAY:
        n = reader.unpack(">i", 4)
        reader.take(max(0, n) * 4)
    elif tag == _TAG_LONG_ARRAY:
        n = reader.unpack(">i", 4)
        reader.take(max(0, n) * 8)
    else:  # compound / list 需要递归，交给上层
        raise WorldError("遇到无法跳过的 NBT 类型")


def _read_value(reader: _Reader, tag: int, interested: dict[str, Any]) -> Any:
    if tag == _TAG_BYTE:
        return reader.unpack(">b", 1)
    if tag == _TAG_SHORT:
        return reader.unpack(">h", 2)
    if tag == _TAG_INT:
        return reader.unpack(">i", 4)
    if tag == _TAG_LONG:
        return reader.unpack(">q", 8)
    if tag == _TAG_FLOAT:
        return reader.unpack(">f", 4)
    if tag == _TAG_DOUBLE:
        return reader.unpack(">d", 8)
    if tag == _TAG_BYTE_ARRAY:
        n = reader.unpack(">i", 4)
        reader.take(max(0, n))
        return None
    if tag == _TAG_STRING:
        return reader.string()
    if tag == _TAG_LIST:
        item_tag = reader.unpack(">b", 1)
        length = reader.unpack(">i", 4)
        for _ in range(max(0, length)):
            _read_value(reader, item_tag, interested)
        return None
    if tag == _TAG_COMPOUND:
        _walk_compound(reader, interested)
        return None
    if tag == _TAG_INT_ARRAY:
        n = reader.unpack(">i", 4)
        reader.take(max(0, n) * 4)
        return None
    if tag == _TAG_LONG_ARRAY:
        n = reader.unpack(">i", 4)
        reader.take(max(0, n) * 8)
        return None
    raise WorldError(f"未知的 NBT 类型 {tag}")


# 读 level.dat 时只关心这三个键，其余的值照样要走完（否则位置会错）
_WANTED = {"LevelName", "DataVersion", "Version", "LastPlayed"}


def _walk_compound(reader: _Reader, interested: dict[str, Any]) -> None:
    while True:
        tag = reader.unpack(">b", 1)
        if tag == _TAG_END:
            return
        name = reader.string()
        value = _read_value(reader, tag, interested)
        if name in _WANTED and value is not None:
            if name == "Version" and isinstance(value, dict):
                interested.update(value)
            else:
                interested[name] = value


def read_level_dat(path: Path) -> dict[str, Any]:
    """读出 level.dat 里我们关心的几个字段。

    返回 ``{"level_name": str|None, "data_version": int|None, "version": str|None}``。
    读不出来抛 :class:`WorldError`（调用方会把它变成界面上的一句话）。
    """
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise WorldError(f"读不了 {path.name}：{exc}") from exc
    if not raw:
        raise WorldError(f"{path.name} 是空文件")
    if raw[:2] == b"\x1f\x8b":
        try:
            raw = gzip.decompress(raw)
        except OSError as exc:
            raise WorldError(f"{path.name} 是 gzip 但解不开：{exc}") from exc
    interested: dict[str, Any] = {}
    reader = _Reader(raw)
    try:
        tag = reader.unpack(">b", 1)
        if tag != _TAG_COMPOUND:
            raise WorldError(f"{path.name} 不是 NBT 复合结构（首字节 {tag}）")
        reader.string()  # 根名字通常是空串
        _walk_compound(reader, interested)
    except WorldError:
        raise
    except (struct.error, IndexError) as exc:
        raise WorldError(f"{path.name} 解析失败：{exc}") from exc
    result = {
        "level_name": interested.get("LevelName"),
        "data_version": interested.get("DataVersion"),
        "version": interested.get("Name"),
    }
    if result["data_version"] is None and result["level_name"] is None:
        raise WorldError(f"{path.name} 里没有 LevelName / DataVersion，可能不是世界文件")
    return result


# ---------------------------------------------------------------- 世界枚举


def _dir_size(path: Path) -> tuple[int, int]:
    total = 0
    files = 0
    for root, _dirs, names in os.walk(path):
        for name in names:
            try:
                total += (Path(root) / name).stat().st_size
                files += 1
            except OSError:
                continue
    return total, files


def level_name_of(instance) -> str:
    """服务端主世界目录名：看 server.properties 的 level-name，默认 world。"""
    from . import manager  # 局部导入，避免循环依赖

    props = manager.read_properties(Path(instance.path) / "server.properties")
    return props.get("level-name") or "world"


def list_worlds(instance) -> list[dict[str, Any]]:
    """列出这个服务端能搬的世界。

    服务端的世界通常是 ``world/``、``world_nether/``、``world_the_end/``，但
    1.16+ 以后下界和末地默认打包在 ``world/DIM-1``、``world/DIM1`` 里，所以只
    把一级目录里"有 level.dat"的当世界，另外把带 ``level.dat`` 的三兄弟补上。
    """
    root = Path(instance.path)
    main = level_name_of(instance)
    candidates: list[Path] = []
    if (root / main / "level.dat").is_file():
        candidates.append(root / main)
    for extra in ("world", "world_nether", "world_the_end"):
        path = root / extra
        if path.is_dir() and path not in candidates and (path / "level.dat").is_file():
            candidates.append(path)

    rows: list[dict[str, Any]] = []
    for path in candidates:
        size, files = _dir_size(path)
        info: dict[str, Any] = {
            "name": path.name,
            "path": str(path),
            "bytes": size,
            "files": files,
            "main": path.name == main,
            "level_name": None,
            "data_version": None,
            "version": None,
            "error": None,
        }
        try:
            info.update(read_level_dat(path / "level.dat"))
        except WorldError as exc:
            info["error"] = str(exc)
        rows.append(info)
    return rows


# ---------------------------------------------------------------- 导出到客户端


def _safe_folder(name: str) -> str:
    cleaned = "".join(ch for ch in name if ch not in '\\/:*?"<>|').strip().strip(".")
    return cleaned or "world"


def export_client(
    instance,
    world: str,
    *,
    out_dir: Path | None = None,
    name: str | None = None,
    log=print,
) -> dict[str, Any]:
    """把一个世界打包成客户端存档 zip（内部多一层 ``<名字>/``）。

    为什么多一层：客户端把 ``.minecraft/saves/<名字>/level.dat`` 当世界，直接
    压扁成 ``level.dat`` 用户解压后还得自己建文件夹，几乎必错一次。多包的这一层
    就是"解压到 saves 目录即可"。
    """
    root = Path(instance.path)
    src = root / world
    if not src.is_dir():
        raise WorldError(f"没有这个世界目录：{world}")
    level = src / "level.dat"
    if not level.is_file():
        raise WorldError(f"{world} 里没有 level.dat，不是可搬运的世界")
    info = read_level_dat(level)

    save_name = _safe_folder(name or str(info.get("level_name") or world))
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target_dir = Path(out_dir) if out_dir else root / "exports"
    target_dir.mkdir(parents=True, exist_ok=True)
    suffix = ""
    if info.get("data_version"):
        suffix = f"-dv{info['data_version']}"
    target = target_dir / f"{_safe_folder(world)}-client-{stamp}{suffix}.zip"

    written = 0
    skipped = 0
    total = 0
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.writestr(f"{save_name}/", "")  # 显式留下世界目录本身
        for path in sorted(src.rglob("*")):
            if path.is_dir():
                continue
            if path.name in _SKIP_NAMES:
                skipped += 1
                continue
            arc = f"{save_name}/{path.relative_to(src).as_posix()}"
            try:
                zf.write(path, arc)
                total += path.stat().st_size
                written += 1
            except OSError as exc:  # 正在写的区块文件，跳过但不中断
                log(f"  [warn] 跳过 {path.name}：{exc}")
                skipped += 1
        # 记一句备注，导入时能认出这包是谁压的
        zf.comment = f"mcauto client save · {save_name} · dv{info.get('data_version')}".encode()

    log(
        f"  导出 {save_name}：{written} 个文件，{total / 1048576:.1f} MB"
        f"（跳过 {skipped} 个 session.lock/临时文件）"
    )
    return {
        "file": str(target),
        "name": target.name,
        "save_name": save_name,
        "bytes": target.stat().st_size,
        "files": written,
        "data_version": info.get("data_version"),
        "level_name": info.get("level_name"),
    }


# ---------------------------------------------------------------- 导回服务端


def _find_save_root(base: Path) -> Path | None:
    """在解压出来的目录里找真正含 level.dat 的那一层。"""
    if (base / "level.dat").is_file():
        return base
    for child in sorted(base.iterdir()):
        if child.is_dir() and (child / "level.dat").is_file():
            return child
    return None


def import_client(
    instance,
    source: str | Path,
    *,
    name: str | None = None,
    keep_old: bool = True,
    log=print,
) -> dict[str, Any]:
    """把客户端存档（zip 或目录）搬成服务端世界。

    必须停机：服务器会一直往 region 里写，热替换出来的世界是拼的。

    旧的同名世界不删除，改名成 ``<名字>.bak-<时间戳>`` 留着——还原世界是那种
    "想清楚了才敢做、做错了想哭"的操作，多留一份几乎不花什么代价。
    """
    if instance.running:
        raise WorldError("先停止服务器再导世界：运行中替换会让服务器写坏区块")

    src = Path(source)
    if not src.exists():
        raise WorldError(f"找不到 {src}")

    root = Path(instance.path)
    staging = root / "imports" / time.strftime("stage-%Y%m%d-%H%M%S")
    staging.mkdir(parents=True, exist_ok=True)

    cleanup_staging = True
    try:
        if src.is_file():
            if zipfile.is_zipfile(src):
                log(f"  解压 {src.name} …")
                with zipfile.ZipFile(src) as zf:
                    for member in zf.namelist():
                        # 挡 zip-slip：绝对路径与 .. 一律丢掉
                        parts = Path(member).parts
                        if not parts or member.startswith("/") or ".." in parts:
                            continue
                        dest = staging.joinpath(*parts)
                        if member.endswith("/"):
                            dest.mkdir(parents=True, exist_ok=True)
                            continue
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        with zf.open(member) as fh, open(dest, "wb") as out:
                            shutil.copyfileobj(fh, out, 1 << 20)
            else:
                raise WorldError(f"{src.name} 不是 zip，也不是世界目录")
            search_root = staging
        elif src.is_dir():
            search_root = src
            cleanup_staging = False
        else:
            raise WorldError(f"{src} 既不是目录也不是 zip")

        save_root = _find_save_root(search_root)
        if save_root is None:
            raise WorldError("这包里没有找到 level.dat —— 请确认传的是世界目录（含 level.dat）而不是 .minecraft 根目录")
        info = read_level_dat(save_root / "level.dat")

        world_name = _safe_folder(name or str(info.get("level_name") or save_root.name))
        target = root / world_name
        backup = None
        if target.exists():
            if keep_old:
                backup = root / f"{world_name}.bak-{time.strftime('%Y%m%d-%H%M%S')}"
                target.rename(backup)
                log(f"  旧世界已改名保留：{backup.name}")
            else:
                shutil.rmtree(target)
        shutil.copytree(save_root, target, ignore=shutil.ignore_patterns(*_SKIP_NAMES))

        # session.lock 不覆盖过来（shutil 已忽略），但目标里如果残留就删掉
        lock = target / "session.lock"
        if lock.exists():
            lock.unlink()

        renamed = ""
        if world_name != level_name_of(instance):
            renamed = (
                f"提示：服务端 server.properties 的 level-name 是 "
                f"「{level_name_of(instance)}」，这个世界叫「{world_name}」。"
                f"要用它当主世界，请把 level-name 改成 {world_name} 再启动。"
            )
        size, files = _dir_size(target)
        log(f"  已导入 {world_name}：{files} 个文件，{size / 1048576:.1f} MB")
        return {
            "world": world_name,
            "path": str(target),
            "bytes": size,
            "files": files,
            "backup": str(backup) if backup else None,
            "data_version": info.get("data_version"),
            "note": renamed,
        }
    finally:
        if cleanup_staging:
            shutil.rmtree(staging, ignore_errors=True)
        else:
            # 目录来源时不删用户的东西，只清理我们建的 imports 空壳
            imports = root / "imports"
            if imports.is_dir() and not any(imports.iterdir()):
                imports.rmdir()


def client_saves_dir() -> Path | None:
    """猜本机 .minecraft/saves，用于"直接把存档放到客户端"的场景。"""
    appdata = os.environ.get("APPDATA")
    if appdata:
        path = Path(appdata) / ".minecraft" / SAVE_DIR_NAME
        if path.is_dir():
            return path
    return None
