"""插件商城：在 Modrinth 上搜插件、装进 plugins/、读回本地已装的插件。

## 为什么插件单独一个模块

插件和模组在 Modrinth 上是两种 ``project_type``，安装位置不同（``plugins/`` 与
``mods/``），元数据也不同：Bukkit 系的插件 jar 里是 ``plugin.yml`` / ``paper-plugin.yml``
/ ``bungee.yml`` 几个 YAML，而 Fabric/NeoForge 是 ``fabric.mod.json`` / ``mods.toml``。
把这些混进 ``mods.py`` 只会让两边都难读。

## 版本匹配的坑

Paper 的插件通常只标 ``paper`` 或 ``spigot``，甚至只标 ``bukkit``；用户装的是
Paper，插件页面却写着"支持 spigot"。所以查询时要把 ``paper/purpur/spigot/bukkit``
一起当加载器传进去，否则一半插件搜不到（这是实测踩过的：只传 paper 时
EssentialsX 这种老牌插件直接不出现）。

MC 版本同理：1.21.1 的插件大多只标到 ``1.21``，所以除了精确版本还要并上"主.次"
这一级。
"""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from pathlib import Path
from typing import Any

from . import http, modrinth

# Bukkit 系服务端能吃的插件加载器标签
PLUGIN_LOADERS = ("paper", "purpur", "spigot", "bukkit", "folia")

# 服务端加载器 → 它能不能装插件
PLUGIN_CAPABLE = {"paper", "purpur", "spigot", "bukkit", "folia", "vanilla"}
PLUGIN_MANIFESTS = ("plugin.yml", "paper-plugin.yml", "bungee.yml", "velocity-plugin.json")

_LINE = re.compile(r"^(\w[\w-]*)\s*:\s*(.+?)\s*$")


def server_loader_of(instance) -> str:
    """实例的加载器类别（loader 字段可能是 ``paper`` 也可能是 ``paper 1.21.1-132``）。"""
    meta = getattr(instance, "meta", None)
    raw = str(getattr(meta, "loader", "") or "").split()
    return (raw[0] if raw else "").lower()


def can_install_plugins(instance) -> bool:
    return server_loader_of(instance) in PLUGIN_CAPABLE


def _version_filter(instance) -> tuple[list[str], list[str]]:
    """(加载器列表, 游戏版本列表)。游戏版本带上"主.次"一级。"""
    meta = getattr(instance, "meta", None)
    mc = str(getattr(meta, "minecraft", "") or "")
    games: list[str] = []
    if mc:
        games.append(mc)
        parts = mc.split(".")
        if len(parts) >= 2:
            games.append(".".join(parts[:2]))
    return list(PLUGIN_LOADERS), games


def search(
    query: str = "",
    *,
    loader: str = "paper",
    mc: str = "",
    limit: int = 20,
    offset: int = 0,
) -> tuple[int, list[modrinth.Pack]]:
    """搜插件，返回 ``(命中总数, 本页结果)``。

    ``loader``/``mc`` 为空就不过滤（面板的"全部版本"就是这个）。
    """
    loaders = [loader] if loader and loader != "any" else list(PLUGIN_LOADERS)
    games = [mc] if mc else []
    if mc and mc.count(".") >= 2:
        games.append(".".join(mc.split(".")[:2]))
    return modrinth.search(
        query,
        project_type="plugin",
        loaders=loaders,
        game_versions=games,
        limit=limit,
        offset=offset,
    )


def _plugin_versions(instance, slug: str) -> list[modrinth.Version]:
    """筛出这个服务端能用的版本：加载器交集 + 游戏版本包含当前 MC。"""
    meta = getattr(instance, "meta", None)
    mc = str(getattr(meta, "minecraft", "") or "")
    major = ".".join(mc.split(".")[:2]) if mc.count(".") >= 2 else mc
    out: list[modrinth.Version] = []
    for version in modrinth.versions(slug):
        tags = {x.lower() for x in version.loaders}
        if not (tags & set(PLUGIN_LOADERS)):
            continue
        if mc and mc not in version.game_versions and (not major or major not in version.game_versions):
            continue
        out.append(version)
    return out


def _manifest(path: Path) -> dict[str, Any]:
    """从插件 jar 里读 plugin.yml 之类的元数据（只取顶层几个标量）。"""
    info: dict[str, Any] = {"name": None, "version": None, "description": None, "main": None}
    try:
        with zipfile.ZipFile(path) as zf:
            for candidate in PLUGIN_MANIFESTS:
                try:
                    raw = zf.read(candidate)
                except KeyError:
                    continue
                text = raw.decode("utf-8", "replace")
                for line in text.splitlines():
                    if line.startswith((" ", "\t", "#", "-")):
                        continue
                    match = _LINE.match(line)
                    if not match:
                        continue
                    key, value = match.group(1), match.group(2).strip("'\"")
                    if key in info and info[key] is None:
                        info[key] = value
                if info["name"]:
                    break
    except (OSError, zipfile.BadZipFile):
        pass
    if not info["name"]:
        # 没有 manifest 的 jar（比如只放了 libs）用文件名兜底，别显示成空白
        info["name"] = re.sub(r"[-_.]?\d[\w.\-]*$", "", path.stem) or path.stem
    return info


def _project_row(pack) -> dict[str, Any] | None:
    """Pack → 前端要好用的扁平字典（与 mods.py 的 project 结构保持一致）。"""
    if pack is None:
        return None
    return {
        "id": pack.id,
        "slug": pack.slug,
        "title": pack.title,
        "description": pack.description,
        "icon_url": pack.icon_url,
        "downloads": pack.downloads,
        "follows": pack.follows,
        "url": f"https://modrinth.com/plugin/{pack.slug}",
    }


def list_installed(instance) -> list[dict[str, Any]]:
    """列出 plugins/ 里已装的插件，能对上 Modrinth 的就带上主页与图标。"""
    directory = Path(instance.path) / "plugins"
    if not directory.is_dir():
        return []
    files = sorted(p for p in directory.iterdir() if p.is_file() and p.suffix.lower() == ".jar")
    cache_file = Path(instance.path) / "plugininfo.json"
    cache: dict[str, Any] = {}
    try:
        cache = json.loads(cache_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}

    rows: list[dict[str, Any]] = []
    pending: dict[str, dict[str, Any]] = {}
    for path in files:
        key = f"{path.name}:{path.stat().st_size}"
        meta = _manifest(path)
        row: dict[str, Any] = {
            "file": path.name,
            "size": path.stat().st_size,
            "name": meta["name"],
            "version": meta["version"],
            "description": meta["description"],
            "main": meta["main"],
            "sha1": None,
            "project": None,
        }
        cached = cache.get(key)
        if isinstance(cached, dict):
            row["sha1"] = cached.get("sha1")
            row["project"] = cached.get("project")
        else:
            pending[key] = row
        rows.append(row)

    if pending:
        try:
            hashes = {key: mods_sha1(directory / key.rsplit(":", 1)[0]) for key in pending}
            looked = modrinth.version_files([h for h in hashes.values() if h])
            for key, row in pending.items():
                sha = hashes[key]
                row["sha1"] = sha
                row["project"] = _project_row(looked.get(sha or ""))
                cache[key] = {"sha1": sha, "project": row["project"]}
            cache_file.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
        except (RuntimeError, OSError):
            pass  # 离线也能列本地信息，只是没有主页链接
    return rows


def mods_sha1(path: Path) -> str | None:
    """算 sha1（Modrinth 用 sha1 反查）。"""
    import hashlib

    digest = hashlib.sha1()
    try:
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                digest.update(chunk)
    except OSError:
        return None
    return digest.hexdigest()


def install(instance, slug: str, *, version_id: str | None = None, log=print) -> dict[str, Any]:
    """把某个插件的最新（或指定）构建装进 plugins/。"""
    if not can_install_plugins(instance):
        raise RuntimeError(
            f"这个服务器是 {server_loader_of(instance) or '未知加载器'}，装不了 Bukkit 系插件。"
            "插件只能装在 Paper/Purpur/Spigot 上。"
        )
    versions = _plugin_versions(instance, slug)
    if not versions:
        raise RuntimeError(f"{slug} 没有适配 MC {getattr(instance.meta, 'minecraft', '?')} 的版本")
    chosen = None
    if version_id:
        chosen = next((v for v in versions if v.id == version_id), None)
        if chosen is None:
            raise RuntimeError(f"{slug} 里没有版本 {version_id}")
    else:
        chosen = next((v for v in versions if v.version_type == "release"), versions[0])
    file = chosen.primary_file
    if file is None:
        raise RuntimeError(f"{slug} 的版本 {chosen.version_number} 没有可下载文件")
    directory = Path(instance.path) / "plugins"
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / Path(file.filename).name
    if target.exists() and not version_id:
        # 同名就说明已经装过这个版本，别重复下（插件重名覆盖是"我更新了怎么没变"的根源）
        if file.sha1 and mods_sha1(target) == file.sha1:
            log(f"  {target.name} 已存在且哈希一致，跳过")
            return {"file": target.name, "skipped": True, "version": chosen.version_number}
    log(f"  下载 {file.filename}（{file.size / 1048576:.1f} MB）")
    http.download(
        file.url,
        target,
        sha1=file.sha1,
        sha512=file.sha512,
        size=file.size,
        label=file.filename,
    )
    return {
        "file": target.name,
        "slug": slug,
        "version": chosen.version_number,
        "version_type": chosen.version_type,
        "skipped": False,
    }


def remove(instance, filename: str) -> dict[str, Any]:
    """删一个插件 jar（只删 plugins/ 下的一级文件，挡掉 ../ 之类）。"""
    directory = Path(instance.path) / "plugins"
    target = directory / Path(filename).name
    if not target.is_file():
        raise FileNotFoundError(f"plugins/{Path(filename).name} 不存在")
    target.unlink()
    return {"ok": True, "file": target.name}
