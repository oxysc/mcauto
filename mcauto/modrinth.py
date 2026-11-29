"""Modrinth API 客户端.

只用一个上游（Modrinth），因为它的 API 完全开放、无需 Key、下载直链稳定，
且返回的 ``.mrpack`` 里带 ``env.server`` 标记，能准确判断哪些 mod 服务端要装。

限速：Modrinth 对未认证请求是 300 次/分钟。这里内置令牌桶，批量抓取时自动让路。
"""

from __future__ import annotations

import json
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Iterable

from . import http
from .config import MODRINTH_API

# ---------------------------------------------------------------- 速率限制


class _RateLimiter:
    def __init__(self, per_minute: int = 240) -> None:
        self.interval = 60.0 / max(per_minute, 1)
        self._lock = threading.Lock()
        self._next = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            if now < self._next:
                delay = self._next - now
                self._next = self._next + self.interval
            else:
                delay = 0.0
                self._next = now + self.interval
        if delay > 0:
            time.sleep(delay)


_limiter = _RateLimiter()


def _get(path: str, **kwargs: Any) -> Any:
    _limiter.wait()
    return http.get_json(f"{MODRINTH_API}{path}", **kwargs)


# ---------------------------------------------------------------- 数据模型

KNOWN_LOADERS = ("fabric", "forge", "neoforge", "quilt", "rift", "liteloader")

# 插件项目（paper 系）的加载器标签。搜索 hit 里同样只有 categories，没有 loaders 字段，
# 所以要从 categories 里挑——不认这些标签的话插件卡片的加载器一栏永远是空的（实测踩过）。
KNOWN_PLUGIN_LOADERS = (
    "paper", "purpur", "spigot", "bukkit", "folia",
    "bungeecord", "waterfall", "velocity", "sponge", "minestom",
)


@dataclass
class PackFile:
    url: str
    filename: str
    size: int
    primary: bool
    sha1: str | None = None
    sha512: str | None = None

    @classmethod
    def from_api(cls, raw: dict[str, Any]) -> "PackFile":
        hashes = raw.get("hashes") or {}
        return cls(
            url=raw.get("url", ""),
            filename=raw.get("filename", ""),
            size=int(raw.get("size") or 0),
            primary=bool(raw.get("primary")),
            sha1=hashes.get("sha1"),
            sha512=hashes.get("sha512"),
        )


@dataclass
class Version:
    id: str
    version_number: str
    name: str
    version_type: str
    date_published: str
    game_versions: list[str] = field(default_factory=list)
    loaders: list[str] = field(default_factory=list)
    files: list[PackFile] = field(default_factory=list)
    dependencies: list[dict[str, Any]] = field(default_factory=list)
    changelog: str = ""

    @classmethod
    def from_api(cls, raw: dict[str, Any]) -> "Version":
        return cls(
            id=raw.get("id", ""),
            version_number=raw.get("version_number", ""),
            name=raw.get("name", ""),
            version_type=raw.get("version_type", "release"),
            date_published=raw.get("date_published", ""),
            game_versions=list(raw.get("game_versions") or []),
            loaders=list(raw.get("loaders") or []),
            files=[PackFile.from_api(f) for f in (raw.get("files") or [])],
            dependencies=list(raw.get("dependencies") or []),
            changelog=raw.get("changelog") or "",
        )

    @property
    def primary_file(self) -> PackFile | None:
        for f in self.files:
            if f.primary:
                return f
        return self.files[0] if self.files else None

    @property
    def mrpack_file(self) -> PackFile | None:
        """服务端只需要 .mrpack；同版本可能还挂了别的附件。"""
        for f in self.files:
            if f.filename.lower().endswith(".mrpack"):
                return f
        return self.primary_file


@dataclass
class Pack:
    id: str
    slug: str
    title: str
    description: str
    downloads: int
    follows: int
    icon_url: str | None
    server_side: str
    client_side: str
    categories: list[str] = field(default_factory=list)
    game_versions: list[str] = field(default_factory=list)
    loaders: list[str] = field(default_factory=list)
    updated: str = ""
    source_url: str | None = None
    issues_url: str | None = None

    @classmethod
    def from_api(cls, raw: dict[str, Any]) -> "Pack":
        categories = list(raw.get("categories") or [])
        # 搜索接口的 hit 里没有 loaders / game_versions 字段：加载器藏在 categories，
        # 版本列表叫 versions。项目详情接口才有 game_versions。两套都要认。
        loaders = list(raw.get("loaders") or [])
        if not loaders:
            loaders = [
                c for c in categories if c in KNOWN_LOADERS or c in KNOWN_PLUGIN_LOADERS
            ]
        versions = list(raw.get("game_versions") or raw.get("versions") or [])
        return cls(
            id=raw.get("id") or raw.get("project_id", ""),
            slug=raw.get("slug", ""),
            title=raw.get("title", ""),
            description=(raw.get("description") or "").strip(),
            downloads=int(raw.get("downloads") or 0),
            follows=int(raw.get("follows") or 0),
            icon_url=raw.get("icon_url"),
            server_side=raw.get("server_side") or "unknown",
            client_side=raw.get("client_side") or "unknown",
            categories=categories,
            game_versions=versions,
            loaders=loaders,
            updated=raw.get("updated") or raw.get("date_modified", ""),
            source_url=raw.get("source_url"),
            issues_url=raw.get("issues_url"),
        )

    @property
    def server_ok(self) -> bool:
        return self.server_side in ("required", "optional")


# ---------------------------------------------------------------- 查询


def _facets(
    *, project_type: str | None = "modpack",
    loaders: Iterable[str] | None = None,
    game_versions: Iterable[str] | None = None,
    server_side: str | None = None,
    categories: Iterable[str] | None = None,
) -> str:
    groups: list[list[str]] = []
    if project_type:
        groups.append([f"project_type:{project_type}"])
    loaders = [x for x in (loaders or []) if x]
    if loaders:
        groups.append([f"categories:{x}" for x in loaders])
    versions = [x for x in (game_versions or []) if x]
    if versions:
        groups.append([f"versions:{x}" for x in versions])
    if server_side:
        # "required" 在这里的语义是「服务端能装」，所以把 optional 也算进来。
        # 注意 Modrinth 的 facet 过滤会漏（实测 server_side:required 的返回里混进
        # server_side=unsupported 的项目），调用方还要再本地筛一遍。
        if server_side in ("required", "any"):
            groups.append(["server_side:required", "server_side:optional"])
        else:
            groups.append([f"server_side:{server_side}"])
    cats = [x for x in (categories or []) if x]
    if cats:
        groups.append([f"categories:{x}" for x in cats])
    return json.dumps(groups, separators=(",", ":"))


def search(
    query: str = "",
    *,
    project_type: str | None = "modpack",
    loaders: Iterable[str] | None = None,
    game_versions: Iterable[str] | None = None,
    server_side: str | None = None,
    categories: Iterable[str] | None = None,
    limit: int = 20,
    offset: int = 0,
    index: str = "relevance",
) -> tuple[int, list[Pack]]:
    """返回 (命中总数, 本页结果)。"""
    params = {
        "query": query,
        "limit": str(max(1, min(limit, 100))),
        "offset": str(max(0, offset)),
        "index": index,
    }
    facet = _facets(
        project_type=project_type,
        loaders=loaders,
        game_versions=game_versions,
        server_side=server_side,
        categories=categories,
    )
    if facet != "[]":
        params["facets"] = facet
    data = _get("/search?" + urllib.parse.urlencode(params))
    hits = [Pack.from_api(h) for h in (data.get("hits") or [])]
    wanted = server_side in ("required", "any")
    if wanted:
        # facet 不可靠，本地再筛：只要服务端装不上的就直接丢掉。
        raw_total = int(data.get("total_hits") or len(hits))
        hits = [p for p in hits if p.server_ok]
        return raw_total, hits
    return int(data.get("total_hits") or len(hits)), hits


def project(slug_or_id: str) -> Pack:
    return Pack.from_api(_get(f"/project/{urllib.parse.quote(slug_or_id)}"))


def projects(ids: Iterable[str]) -> list[Pack]:
    ids = [i for i in ids if i]
    if not ids:
        return []
    query = urllib.parse.urlencode({"ids": json.dumps(ids[:100], separators=(",", ":"))})
    data = _get(f"/projects?{query}")
    return [Pack.from_api(p) for p in data]


def versions(slug_or_id: str) -> list[Version]:
    raw = _get(f"/project/{urllib.parse.quote(slug_or_id)}/version")
    return [Version.from_api(v) for v in raw]


def version_files(hashes: Iterable[str], *, algorithm: str = "sha1") -> dict[str, Pack | None]:
    """按文件哈希反查项目（Modrinth 的 ``POST /version_files``）。

    这是把"磁盘上一个 jar"变成"Modrinth 上的某个项目"的唯一官方途径：批量一次
    最多 200 个哈希，比逐个搜文件名准得多（整合包里的 jar 名字经常被改过）。
    返回 ``{哈希: Pack | None}``——对不上的是用户自己编的 mod 或非 Modrinth 来源。
    """
    wanted = [h for h in hashes if h]
    if not wanted:
        return {}
    _limiter.wait()
    raw = http.post_json(
        f"{MODRINTH_API}/version_files",
        {"hashes": wanted[:200], "algorithm": algorithm},
    )
    found: dict[str, dict[str, Any]] = raw if isinstance(raw, dict) else {}
    ids: list[str] = []
    for version in found.values():
        pid = str(version.get("project_id") or "")
        if pid and pid not in ids:
            ids.append(pid)
    table = {p.id: p for p in projects(ids)} if ids else {}
    return {
        sha: table.get(str(version.get("project_id") or ""))
        for sha, version in found.items()
    }


def version(version_id: str) -> Version:
    return Version.from_api(_get(f"/version/{urllib.parse.quote(version_id)}"))


# ---------------------------------------------------------------- 选版

_LOADER_ALIASES = {
    "fabric": "fabric",
    "forge": "forge",
    "neoforge": "neoforge",
    "quilt": "quilt",
}


def _norm_loader(name: str) -> str:
    low = (name or "").lower()
    return _LOADER_ALIASES.get(low, low)


def pick_version(
    candidates: list[Version],
    *,
    mc: str | None = None,
    loader: str | None = None,
    allow_beta: bool = False,
    version_id: str | None = None,
) -> Version | None:
    """按版本号精确指定 > 过滤条件 + 稳定优先 + 最新。"""
    if version_id:
        for v in candidates:
            if v.id == version_id or v.version_number == version_id:
                return v
        return None

    pool = list(candidates)
    if mc:
        pool = [v for v in pool if mc in v.game_versions]
    if loader:
        want = _norm_loader(loader)
        pool = [v for v in pool if want in {_norm_loader(x) for x in v.loaders}]
    if not pool:
        return None

    order = {"release": 0, "beta": 1, "alpha": 2}
    if not allow_beta:
        stable = [v for v in pool if v.version_type == "release"]
        if stable:
            pool = stable

    def key(v: Version) -> tuple[int, str]:
        return (order.get(v.version_type, 3), v.date_published)

    pool.sort(key=key)
    # 同一类型里取日期最新的
    best_type = order.get(pool[0].version_type, 3)
    same = [v for v in pool if order.get(v.version_type, 3) == best_type]
    same.sort(key=lambda v: v.date_published, reverse=True)
    return same[0] if same else pool[0]


def game_versions_available(slug: str) -> list[str]:
    seen: list[str] = []
    for v in versions(slug):
        for gv in v.game_versions:
            if gv not in seen:
                seen.append(gv)
    return seen


# ---------------------------------------------------------------- 爬取


def crawl(
    *,
    loaders: Iterable[str] | None = None,
    game_versions: Iterable[str] | None = None,
    server_only: bool = True,
    min_downloads: int = 0,
    max_packs: int = 200,
    page_size: int = 100,
    sort: str = "downloads",
    query: str = "",
    progress=None,
) -> list[Pack]:
    """翻页抓取整合包列表，按下载量过滤。

    这是"爬虫"的主体：Modrinth 没有全量导出接口，只能靠 search 分页。
    未认证请求上限 300 次/分钟，page_size=100 时一次翻页就是一次请求，
    抓 200 个包只要 2 次请求，非常轻。
    """
    out: list[Pack] = []
    seen: set[str] = set()
    offset = 0
    total = None
    while len(out) < max_packs:
        hits_total, page = search(
            query,
            project_type="modpack",
            loaders=loaders,
            game_versions=game_versions,
            server_side="required" if server_only else None,
            limit=page_size,
            offset=offset,
            index=sort,
        )
        total = hits_total if total is None else total
        if not page:
            break
        for p in page:
            if p.id in seen:
                continue
            if p.downloads < min_downloads:
                continue
            seen.add(p.id)
            out.append(p)
            if len(out) >= max_packs:
                break
        offset += page_size
        if progress:
            progress(len(out), min(total, max_packs) if total else max_packs)
        if offset >= total:
            break
    return out
