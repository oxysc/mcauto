"""开服推荐：纯净端装好之后"接下来该装什么"。

## 这个模块只做选择，不存数据

推荐清单本身是人工挑过、逐条核对过 Modrinth 的数据，放在 ``recommend_data.py``
里（纯数据模块，不含逻辑、不发请求）。这里负责三件事：

1. 按实例的加载器选出该看哪一组（Paper/Purpur 看插件组，Fabric/NeoForge/Forge
   看模组组，vanilla 看插件组——因为 vanilla 用户下一步基本都会转 Paper）。
2. 标出哪些已经装了（读磁盘，不读清单：用户可能自己装过）。
3. 点"装"时把请求转发给 ``plugins.install`` 或 ``mods.install``。

## 为什么数据文件可以缺失

``recommend_data.py`` 是联网核对生成的，可能被删掉、也可能在精简部署里没带。
缺了就让推荐区显示空列表，而不是让整个面板 import 失败——推荐只是锦上添花，
绝不应该是单点故障。
"""

from __future__ import annotations

from typing import Any

from . import mods, plugins

try:  # 数据文件是生成物，允许缺席
    from .recommend_data import DISPLAY_LIMIT, RECOMMENDATIONS
except ImportError:  # pragma: no cover - 精简部署/生成失败
    RECOMMENDATIONS: dict[str, list[dict[str, Any]]] = {}
    DISPLAY_LIMIT = 8

# 加载器 → 推荐组。spigot/bukkit 用户吃的是插件，跟 paper 一组。
_GROUP_OF = {
    "paper": "paper",
    "purpur": "purpur",
    "spigot": "paper",
    "bukkit": "paper",
    "folia": "paper",
    "vanilla": "vanilla",
    "fabric": "fabric",
    "quilt": "fabric",
    "neoforge": "neoforge",
    "forge": "forge",
}

_PLUGIN_GROUPS = {"paper", "purpur", "vanilla"}


def group_key(instance) -> str:
    """这个实例该看哪一组推荐（未知加载器按插件组算）。"""
    raw = str(getattr(getattr(instance, "meta", None), "loader", "") or "").split()
    loader = raw[0].lower() if raw else ""
    return _GROUP_OF.get(loader, "paper")


def kind_of_group(group: str) -> str:
    return "plugin" if group in _PLUGIN_GROUPS else "mod"


def _installed_slugs(instance, group: str, settings=None) -> set[str]:
    """磁盘上已经装了的项目 slug（插件读 plugin.yml 反查，模组读 modinfo 缓存）。"""
    found: set[str] = set()
    if kind_of_group(group) == "plugin":
        try:
            for row in plugins.list_installed(instance):
                project = row.get("project") or {}
                if project.get("slug"):
                    found.add(str(project["slug"]))
        except (OSError, RuntimeError):
            pass
        return found
    if settings is None:
        return found
    try:
        data = mods.scan(instance, settings)
    except (OSError, RuntimeError):
        return found
    for row in data.get("mods") or []:
        project = row.get("project") or {}
        if project.get("slug"):
            found.add(str(project["slug"]).lower())
    return found


def for_instance(instance, settings=None) -> dict[str, Any]:
    """给一个实例算推荐清单。

    返回 ``{group, kind, limit, installed_count, total, items: [...]}``，每条
    item 在原始字段上补 ``installed``（是否已装）。
    """
    group = group_key(instance)
    kind = kind_of_group(group)
    items = [dict(x) for x in (RECOMMENDATIONS.get(group) or [])]
    installed = _installed_slugs(instance, group, settings)
    for item in items:
        item["installed"] = str(item.get("slug", "")).lower() in installed
    return {
        "group": group,
        "kind": kind,
        "limit": DISPLAY_LIMIT,
        "installed_count": sum(1 for x in items if x["installed"]),
        "total": len(items),
        "items": items[: max(1, int(DISPLAY_LIMIT or 8))],
    }


def install(instance, slug: str, *, version_id: str | None = None, log=print) -> dict[str, Any]:
    """按实例类型分派：插件走 plugins.install，模组走 mods.install。"""
    group = group_key(instance)
    if kind_of_group(group) == "plugin":
        return plugins.install(instance, slug, version_id=version_id, log=log)
    return mods.install(instance, slug, version_id=version_id, log=log)


def groups() -> dict[str, int]:
    """各组的条数，给面板做"这条数据是空的吗"的判断。"""
    return {key: len(items) for key, items in RECOMMENDATIONS.items()}
