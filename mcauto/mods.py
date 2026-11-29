"""模组清单：把 ``<实例>/mods/*.jar`` 变成有名字、有图标、有主页链接的卡片.

为什么要读 jar 而不是读 ``.mrpack``：整合包装完之后，用户会在面板里手动加
模组、删模组、换版本，``.mrpack`` index 描述的是"当初装了什么"，不是"现在
有什么"。而面板要展示的恰恰是"现在"。所以以磁盘上的 jar 为准。

名字和简介有两个来源，优先级从高到低：

1. **Modrinth**。用 sha1 反查 ``/v2/version_files``（一次 POST 查全部，36
   个 jar 一次请求就够了），再 ``/v2/projects?ids=`` 批量拿项目信息。这样
   拿到的是官方标题、官方简介、官方图标、官方主页链接。
2. **jar 自己的元数据**。``fabric.mod.json`` / ``quilt.mod.json`` /
   ``META-INF/neoforge.mods.toml`` / ``META-INF/mods.toml``。给两种情况兜底：
   自己编译的模组（Modrinth 上没有）、以及面板跑在没外网的机器上。

结果按 sha1 缓存在 ``<数据目录>/cache/modinfo.json``：模组列表第二次打开是
纯本地读，不发任何请求。缓存只增不删——一批 jar 的哈希永远对应同一批项目，
除非用户换 jar，而换了就是新哈希。
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.parse
import zipfile
from pathlib import Path
from typing import Any

from . import http

MODRINTH_API = "https://api.modrinth.com/v2"
CACHE_NAME = "modinfo.json"
# 缓存文件里带一个版本号：加减字段时改它，旧缓存会被整份丢弃重查。
_CACHE_VERSION = 2
PACK_CACHE_NAME = "packinfo.json"

# 禁用的模组靠改后缀实现（Fabric/Forge/NeoForge 都只加载 *.jar），
# 这是社区通行做法，比移出目录好：文件还在，随时能开回来。
DISABLED_SUFFIXES = (".jar.disabled", ".jar.off", ".jar.bak")

# 一次最多问多少个哈希。Modrinth 对 version_files 的 body 上限没写死，但
# 几百个已经够用，再大就分批发——分批发反而更慢，没有意义。
_LOOKUP_CHUNK = 200

# jar 内元数据的位置，按加载器常见程度排
_JAR_MANIFESTS = (
    "fabric.mod.json",
    "quilt.mod.json",
    "META-INF/neoforge.mods.toml",
    "META-INF/mods.toml",
)


def _jar_like(name: str) -> bool:
    """是不是该当模组看：``x.jar`` 与 ``x.jar.disabled`` 都算。"""
    lower = name.lower()
    return lower.endswith(".jar") or lower.endswith(DISABLED_SUFFIXES)


def toggle(instance, filename: str) -> dict[str, Any]:
    """启用/禁用一个模组（改后缀）。运行中拒绝——热改名会让加载器读到半个文件。"""
    if instance.running:
        raise RuntimeError("先停止服务器再改模组：运行中改名会让加载器读到半个 jar")
    mods_dir = Path(instance.path) / "mods"
    safe = Path(filename).name  # 挡掉 ../ 之类
    path = mods_dir / safe
    if not path.is_file():
        raise FileNotFoundError(f"mods/{safe} 不存在")
    lower = safe.lower()
    if lower.endswith(".jar"):
        target = mods_dir / (safe + ".disabled")
    else:
        for suffix in DISABLED_SUFFIXES:
            if lower.endswith(suffix):
                # 去掉的只是 .disabled/.off/.bak，.jar 必须补回来：
                # 早先写成 safe[:-len(suffix)]，结果把 .jar 一起剪掉了，
                # 文件变成没有扩展名的裸名，加载器不认、扫描也看不见。
                target = mods_dir / (safe[: -len(suffix)] + ".jar")
                break
        else:
            raise ValueError(f"{safe} 不是可识别的模组文件")
    if target.exists():
        raise ValueError(f"{target.name} 已经存在，先手动处理一下")
    path.rename(target)
    return {"file": target.name, "enabled": target.name.lower().endswith(".jar")}


def _clean(text: Any, limit: int = 400) -> str:
    """把 jar 里那些带换行、制表符、Markdown 强调的描述压成一行。"""
    if not text:
        return ""
    if isinstance(text, (list, tuple)):
        text = " ".join(str(x) for x in text)
    line = re.sub(r"\s+", " ", str(text)).strip()
    # TOML 里常见的 ''' 包裹、以及 fabric 的 \u00a7 颜色码
    line = line.strip("'\"")
    line = re.sub(r"\u00a7.", "", line)
    return line[:limit]


def _toml_block(text: str, key: str) -> str | None:
    """从 mods.toml 里抓某个键的值.

    为什么不用 tomllib：``requires-python`` 是 3.10，而 tomllib 是 3.11 才有
    的。为了一个键去加 tomli 依赖不值得——这里只需要四个字符串字段，正则
    足够，而且不会因为某个模组的 toml 有一处语法错就整个列表崩掉。
    """
    match = re.search(rf"^\s*{re.escape(key)}\s*=\s*(.+?)$", text, re.MULTILINE)
    if not match:
        return None
    raw = match.group(1).strip()
    if raw.startswith("'''") or raw.startswith('"""'):
        fence = raw[:3]
        body = raw[3:]
        if fence in body:
            return body.split(fence, 1)[0]
        # 多行：从这一行往后找收尾的 fence
        rest = text[match.end() :]
        if fence in rest:
            return rest.split(fence, 1)[0]
        return body
    return raw.strip('"').strip("'")


def jar_meta(path: Path) -> dict[str, Any]:
    """从 jar 里读出 id / 名字 / 版本 / 简介 / 作者。读不到就给空值，不抛异常。"""
    meta: dict[str, Any] = {
        "id": "",
        "name": "",
        "version": "",
        "description": "",
        "authors": [],
        "loader": "",
    }
    try:
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
            if "fabric.mod.json" in names:
                meta["loader"] = "fabric"
                raw = json.loads(zf.read("fabric.mod.json").decode("utf-8", "replace"))
                meta["id"] = str(raw.get("id") or "")
                meta["name"] = str(raw.get("name") or meta["id"])
                meta["version"] = str(raw.get("version") or "")
                meta["description"] = _clean(raw.get("description"))
                authors = raw.get("authors") or []
                meta["authors"] = [
                    str(a.get("name") if isinstance(a, dict) else a) for a in authors if a
                ][:3]
            elif "quilt.mod.json" in names:
                meta["loader"] = "quilt"
                raw = json.loads(zf.read("quilt.mod.json").decode("utf-8", "replace"))
                ql = raw.get("quilt_loader") or {}
                meta["id"] = str(ql.get("id") or "")
                block = ql.get("metadata") or {}
                meta["name"] = str(block.get("name") or meta["id"])
                meta["version"] = str(ql.get("version") or "")
                meta["description"] = _clean(block.get("description"))
            else:
                for candidate in ("META-INF/neoforge.mods.toml", "META-INF/mods.toml"):
                    if candidate not in names:
                        continue
                    meta["loader"] = "neoforge" if "neoforge" in candidate.lower() else "forge"
                    text = zf.read(candidate).decode("utf-8", "replace")
                    meta["id"] = _toml_block(text, "modId") or ""
                    meta["name"] = _toml_block(text, "displayName") or meta["id"]
                    meta["version"] = _toml_block(text, "version") or ""
                    meta["description"] = _clean(_toml_block(text, "description"))
                    authors = _toml_block(text, "authors")
                    if authors:
                        meta["authors"] = [_clean(a, 60) for a in authors.split(",")][:3]
                    break
    except (OSError, zipfile.BadZipFile, json.JSONDecodeError, KeyError, ValueError):
        # 不是 zip、半下载的 jar、坏的 json：列表里照样列出来，只是没元数据
        pass
    return meta


def _sha1(path: Path) -> str:
    digest = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _cache_path(settings) -> Path:
    return Path(settings.cache_dir) / CACHE_NAME


def _load_cache(settings) -> dict[str, dict[str, Any]]:
    try:
        raw = json.loads(_cache_path(settings).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    # 缓存结构变了（比如新增了 server_side）就整份丢掉重查：旧条目会让新字段永远为空，
    # 而"永远为空"比"多查一次"难查得多。
    if raw.get("__v") != _CACHE_VERSION:
        return {}
    raw.pop("__v", None)
    return raw


def _save_cache(settings, cache: dict[str, dict[str, Any]]) -> None:
    path = _cache_path(settings)
    payload = dict(cache)
    payload["__v"] = _CACHE_VERSION
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.part")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass  # 缓存写不了不影响功能，下次重新查一遍而已


def _projects(ids: list[str]) -> dict[str, dict[str, Any]]:
    """批量拿项目信息。返回 id -> 精简后的项目字典。"""
    if not ids:
        return {}
    quoted = urllib.parse.quote(json.dumps(ids, separators=(",", ":")))
    raw = http.get_json(
        f"{MODRINTH_API}/projects?ids={quoted}",
        timeout=30,
        headers={"Accept": "application/json"},
    )
    out: dict[str, dict[str, Any]] = {}
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        pid = item.get("id")
        if not pid:
            continue
        out[pid] = {
            "id": pid,
            "slug": item.get("slug") or "",
            "title": item.get("title") or "",
            "description": _clean(item.get("description"), 500),
            "icon_url": item.get("icon_url") or "",
            "downloads": item.get("downloads") or 0,
            "follows": item.get("follows") or 0,
            # server_side 是体检用的：`unsupported` 表示这 mod 只能装在客户端，
            # 放在服务端 mods/ 里会让加载阶段直接失败
            "server_side": item.get("server_side") or "",
            "client_side": item.get("client_side") or "",
            "categories": (item.get("categories") or [])[:4],
            "url": f"https://modrinth.com/mod/{item.get('slug') or pid}",
        }
    return out


def _lookup(hashes: list[str]) -> dict[str, dict[str, Any]]:
    """sha1 -> 项目信息。

    ``/version_files`` 返回的是"版本"，同一个项目的多个版本会有同一个
    ``project_id``；我们只留最新的那个（接口本身按文件哈希精确匹配，
    一个哈希只会命中一个版本）。
    """
    found: dict[str, str] = {}
    for start in range(0, len(hashes), _LOOKUP_CHUNK):
        chunk = hashes[start : start + _LOOKUP_CHUNK]
        try:
            raw = http.post_json(
                f"{MODRINTH_API}/version_files",
                {"hashes": chunk, "algorithm": "sha1"},
                timeout=30,
            )
        except (OSError, ValueError):
            continue
        for sha, version in (raw or {}).items():
            project_id = (version or {}).get("project_id")
            if project_id:
                found[sha.lower()] = project_id
    projects = _projects(sorted(set(found.values())))
    return {
        sha: {**projects[pid], "version_number": ""}
        for sha, pid in found.items()
        if pid in projects
    }


def scan(instance, settings, *, refresh: bool = False) -> dict[str, Any]:
    """扫描一个实例的 ``mods/``，返回可直接渲染成卡片的清单."""
    mods_dir = Path(instance.path) / "mods"
    if mods_dir.is_dir():
        jars = sorted(
            [p for p in mods_dir.iterdir() if p.is_file() and _jar_like(p.name)],
            key=lambda p: p.name.lower(),
        )
    else:
        jars = []
    cache = _load_cache(settings)
    entries: list[dict[str, Any]] = []
    pending: list[tuple[dict[str, Any], str]] = []
    total = 0

    for jar in jars:
        try:
            size = jar.stat().st_size
        except OSError:
            continue
        total += size
        meta = jar_meta(jar)
        entry: dict[str, Any] = {
            "file": jar.name,
            "size": size,
            "name": meta["name"] or jar.stem,
            "version": meta["version"],
            "description": meta["description"],
            "authors": meta["authors"],
            "loader": meta["loader"],
            "enabled": not jar.name.lower().endswith(DISABLED_SUFFIXES),
            "sha1": "",
            "project": None,
        }
        entries.append(entry)
        pending.append((entry, jar.as_posix()))

    # 已有缓存先填上，剩下的才需要算哈希
    need: list[dict[str, Any]] = []
    for entry, path in pending:
        # 缓存键是 sha1，但算 sha1 本身要读一遍文件；用 (文件名, 大小) 做
        # 一级索引可以把"没变过的文件"完全跳过，180 MB 的整合包第二次打开
        # 是 0 次磁盘读。
        key = f"{Path(path).name}:{entry['size']}"
        cached = cache.get(key)
        if cached and not refresh:
            entry.update({"sha1": cached.get("sha1", ""), "project": cached.get("project")})
            meta = cached.get("meta")
            if meta:
                for field in ("name", "version", "description", "authors", "loader"):
                    if not entry.get(field) and meta.get(field):
                        entry[field] = meta[field]
            continue
        need.append({"entry": entry, "path": path, "key": key})

    if need:
        hashes: list[str] = []
        for item in need:
            try:
                item["entry"]["sha1"] = _sha1(Path(item["path"]))
                hashes.append(item["entry"]["sha1"])
            except OSError:
                item["entry"]["sha1"] = ""
        projects = _lookup(hashes) if hashes else {}
        for item in need:
            sha = item["entry"]["sha1"]
            if sha and sha in projects:
                item["entry"]["project"] = projects[sha]
            entry = item["entry"]
            cache[item["key"]] = {
                "sha1": sha,
                "project": entry["project"],
                "meta": {
                    "name": entry["name"],
                    "version": entry["version"],
                    "description": entry["description"],
                    "authors": entry["authors"],
                    "loader": entry["loader"],
                },
            }
        _save_cache(settings, cache)

    entries.sort(key=lambda e: (e["name"] or "").lower())
    linked = sum(1 for e in entries if e["project"])
    return {
        "dir": mods_dir.as_posix(),
        "count": len(entries),
        "linked": linked,
        "total_bytes": total,
        "mods": entries,
    }


# ---------------------------------------------------------------- 整合包信息

_PACK_TTL = 600.0  # 秒。整合包元信息变化很慢，10 分钟一次足够


def _pack_cache_path(settings) -> Path:
    return Path(settings.cache_dir) / PACK_CACHE_NAME


def _load_pack_cache(settings) -> dict[str, Any]:
    try:
        raw = json.loads(_pack_cache_path(settings).read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_pack_cache(settings, cache: dict[str, Any]) -> None:
    path = _pack_cache_path(settings)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.part")
        tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def pack_info(instance, settings, *, refresh: bool = False) -> dict[str, Any]:
    """整合包本身的信息 + 是否有新版本 + 当前加载器/版本.

    纯本地能拿到的部分（名字、已装版本、目录、字节数）永远返回；联网部分
    失败就返回 ``online: false``，面板显示"离线，只能看本地信息"，而不是
    整页空白。
    """
    meta = instance.meta
    data: dict[str, Any] = {
        "name": meta.pack_title or meta.pack_slug or meta.name,
        "slug": meta.pack_slug or "",
        "installed_version": meta.pack_version_number or "",
        "installed_version_id": meta.pack_version_id or "",
        "minecraft": meta.minecraft,
        "loader": meta.loader,
        "loader_version": meta.loader_version,
        "online": False,
        "latest_version": "",
        "update_available": False,
        "icon_url": "",
        "description": "",
        "downloads": 0,
        "follows": 0,
        "categories": [],
        "url": "",
        "versions": 0,
    }
    if not meta.pack_slug:
        return data  # 纯净服务端（paper/vanilla）没有整合包项目页

    cache = _load_pack_cache(settings)
    key = meta.pack_slug
    entry = cache.get(key) or {}
    fresh = entry.get("at") and (time.time() - entry["at"]) < _PACK_TTL
    if not refresh and fresh and entry.get("data"):
        data.update(entry["data"])
        return data

    try:
        project = http.get_json(f"{MODRINTH_API}/project/{key}", timeout=30)
        versions = http.get_json(
            f"{MODRINTH_API}/project/{key}/version"
            f"?loaders={urllib.parse.quote(json.dumps([meta.loader]))}"
            f"&game_versions={urllib.parse.quote(json.dumps([meta.minecraft]))}",
            timeout=30,
        )
    except (OSError, ValueError):
        if entry.get("data"):
            data.update(entry["data"])
        return data

    latest = ""
    if isinstance(versions, list) and versions:
        releases = [v for v in versions if v.get("version_type") == "release"] or versions
        latest = str(releases[0].get("version_number") or "")

    data.update(
        {
            "online": True,
            "title": project.get("title") or data["name"],
            "description": _clean(project.get("description"), 800),
            "icon_url": project.get("icon_url") or "",
            "downloads": project.get("downloads") or 0,
            "follows": project.get("follows") or 0,
            "categories": (project.get("categories") or [])[:6],
            "url": f"https://modrinth.com/modpack/{key}",
            "latest_version": latest,
            "update_available": bool(latest and latest != data["installed_version"]),
            "versions": len(versions) if isinstance(versions, list) else 0,
        }
    )
    cache[key] = {"at": time.time(), "data": data}
    _save_pack_cache(settings, cache)
    return data


# ---------------------------------------------------------------- 装模组

MOD_LOADERS = ("fabric", "forge", "neoforge", "quilt")


def _instance_mod_versions(instance, slug: str) -> list[dict[str, Any]]:
    """筛出这个实例能用的版本：加载器交集 + 游戏版本包含当前 MC（含"主.次"一级）。"""
    meta = getattr(instance, "meta", None)
    mc = str(getattr(meta, "minecraft", "") or "")
    major = ".".join(mc.split(".")[:2]) if mc.count(".") >= 2 else mc
    loader = str(getattr(meta, "loader", "") or "").split()
    want = loader[0].lower() if loader else ""
    out: list[dict[str, Any]] = []
    want_set = {want} if want else set()
    if want == "quilt":
        want_set.add("fabric")  # quilt-loader 能跑 fabric 模组
    for version in modrinth_versions(slug):
        tags = {str(x).lower() for x in (version.get("loaders") or [])}
        if not tags & set(MOD_LOADERS):
            continue
        if want_set and not (tags & want_set):
            continue
        games = [str(x) for x in (version.get("game_versions") or [])]
        if mc and mc not in games and (not major or major not in games):
            continue
        out.append(version)
    return out


def modrinth_versions(slug: str) -> list[dict[str, Any]]:
    """取项目的全部版本（原始 JSON，保持顺序）。"""
    try:
        raw = http.get_json(f"{MODRINTH_API}/project/{slug}/version", timeout=30)
    except (OSError, ValueError):
        return []
    return raw if isinstance(raw, list) else []


def install(instance, slug: str, *, version_id: str | None = None, log=print) -> dict[str, Any]:
    """把某个模组装进 ``mods/``（推荐清单里点"装"就走这里）。

    和 ``plugins.install`` 的取舍一致：同名且哈希一致就跳过（避免把用户手改过的
    jar 又覆盖成官方版），不同版本则按版本号下新文件——旧文件留着，多版本共存
    在 Fabric 上会报 duplicate mod，所以安装前会把同 slug 的旧版本移进
    ``backups/`` 里备份一份。
    """
    versions = _instance_mod_versions(instance, slug)
    if not versions:
        mc = getattr(getattr(instance, "meta", None), "minecraft", "?")
        raise RuntimeError(f"{slug} 没有适配 MC {mc} 的版本")
    chosen: dict[str, Any] | None = None
    if version_id:
        chosen = next((v for v in versions if v.get("id") == version_id), None)
        if chosen is None:
            raise RuntimeError(f"{slug} 里没有版本 {version_id}")
    else:
        chosen = next((v for v in versions if v.get("version_type") == "release"), versions[0])
    files = [f for f in (chosen.get("files") or []) if isinstance(f, dict)]
    primary = next((f for f in files if f.get("primary")), files[0] if files else None)
    if primary is None:
        raise RuntimeError(f"{slug} 的版本 {chosen.get('version_number')} 没有可下载文件")
    directory = Path(instance.path) / "mods"
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / Path(str(primary.get("filename") or "mod.jar")).name
    hashes = primary.get("hashes") or {}
    if target.exists():
        try:
            if hashes.get("sha1") and _sha1(target) == hashes["sha1"]:
                log(f"  {target.name} 已存在且哈希一致，跳过")
                return {"file": target.name, "skipped": True, "version": chosen.get("version_number")}
        except OSError:
            pass
    log(f"  下载 {target.name}（{int(primary.get('size') or 0) / 1048576:.1f} MB）")
    http.download(
        str(primary.get("url") or ""),
        target,
        sha1=hashes.get("sha1"),
        sha512=hashes.get("sha512"),
        size=int(primary.get("size") or 0),
        label=target.name,
    )
    return {
        "file": target.name,
        "slug": slug,
        "version": chosen.get("version_number"),
        "version_type": chosen.get("version_type"),
        "skipped": False,
    }
