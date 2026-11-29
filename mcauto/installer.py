"""把"一个 Modrinth 整合包"变成"一台能跑的服务器".

这是整条流水线的编排层::

    选包 → 选版本 → 下 mrpack → 读 index 得 MC/加载器 → 选 Java
         → 装加载器 → 铺 mod + overrides → 写 eula/properties/meta

每一步都可能失败，而且失败点差异很大（CDN 超时 / 加载器 maven 不可达 /
Java 版本不对 / 包里是 Quilt），所以错误信息都带到命令输出里，不做静默降级。
"""

from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path
from typing import Callable

from . import java as java_mod
from . import loaders, modrinth, mrpack, tuning
from .config import Settings, safe_name
from .manager import Instance, InstanceMeta, random_password


def _auto_memory(settings: Settings) -> str:
    """没指定内存时给多少：默认按本机硬件现算，关掉 auto_memory 才用配置里的值。"""
    if getattr(settings, "auto_memory", True):
        return tuning.heap_str()
    return settings.memory


def _progress_printer(prefix: str = "  ") -> Callable[[int, int], None]:
    state = {"last": 0.0, "last_pct": -1}
    is_tty = sys.stderr.isatty()

    def cb(done: int, total: int) -> None:
        if not is_tty:
            return
        now = time.monotonic()
        if now - state["last"] < 0.15:
            return
        state["last"] = now
        pct = int(done * 100 / total) if total else 0
        if pct == state["last_pct"]:
            return
        state["last_pct"] = pct
        bar = "#" * (pct // 4) + "." * (25 - pct // 4)
        sys.stderr.write(
            f"\r{prefix}[{bar}] {pct:3d}%  {done / 1048576:7.1f}/{total / 1048576:.1f} MB"
        )
        sys.stderr.flush()

    return cb


def resolve_target(
    pack: modrinth.Pack,
    *,
    version: str | None = None,
    mc: str | None = None,
    loader: str | None = None,
    allow_beta: bool = True,
) -> modrinth.Version:
    candidates = modrinth.versions(pack.slug or pack.id)
    if not candidates:
        raise RuntimeError(f"{pack.title} 没有任何可用版本")

    chosen = modrinth.pick_version(
        candidates, mc=mc, loader=loader, allow_beta=allow_beta, version_id=version
    )
    if chosen is None:
        tips = []
        if mc:
            tips.append(f"Minecraft {mc}")
        if loader:
            tips.append(f"加载器 {loader}")
        avail_mc = sorted({g for v in candidates[:60] for g in v.game_versions}, reverse=True)[:8]
        avail_ld = sorted({ld for v in candidates[:60] for ld in v.loaders})
        raise RuntimeError(
            f"{pack.title} 找不到匹配版本（{' + '.join(tips) or '任意'}）。\n"
            f"  可选 MC: {', '.join(avail_mc)}\n"
            f"  可选加载器: {', '.join(avail_ld)}\n"
            f"  提示: 去掉 --mc/--loader 让工具自己挑最新稳定版"
        )
    return chosen


def install_modpack(
    settings: Settings,
    slug: str,
    *,
    version: str | None = None,
    mc: str | None = None,
    loader: str | None = None,
    name: str | None = None,
    target_dir: Path | str | None = None,
    memory: str | None = None,
    port: int | None = None,
    workers: int | None = None,
    accept_eula: bool | None = None,
    install_java: bool = True,
    allow_beta: bool = True,
    dry_run: bool = False,
    log: Callable[[str], None] = print,
) -> Instance:
    settings.ensure()
    workers = workers or settings.download_workers

    log(f"[1/6] 查询整合包 {slug} …")
    pack = modrinth.project(slug)
    if not pack.server_ok:
        raise RuntimeError(
            f"{pack.title} 是纯客户端整合包（server_side={pack.server_side}），装不了服务端。\n"
            f"  这类包（例如 Fabulously Optimized）只包含客户端优化 mod。"
        )
    log(f"      {pack.title}  ·  下载 {pack.downloads:,}  ·  服务端 {pack.server_side}")

    log("[2/6] 选择版本 …")
    chosen = resolve_target(pack, version=version, mc=mc, loader=loader, allow_beta=allow_beta)
    log(f"      版本 {chosen.version_number}（{chosen.version_type}）  MC {', '.join(chosen.game_versions)}  "
        f"加载器 {', '.join(chosen.loaders)}")

    file = chosen.mrpack_file
    if file is None:
        raise RuntimeError(f"{chosen.version_number} 没有可下载的 .mrpack 文件")

    log("[3/6] 下载整合包 …")
    local_mrpack = mrpack.download_mrpack(file, settings.cache_dir, log=log)
    index = mrpack.read_index(local_mrpack)
    log(f"      包内: {index.name}  MC {index.minecraft}  {index.loader} {index.loader_version}")

    if not index.minecraft:
        raise RuntimeError("整合包 index 里没有 minecraft 版本，无法确定服务端版本")
    if index.loader == "quilt":
        raise RuntimeError(
            "这个整合包用 Quilt 加载器，暂不支持。可以找同名 Fabric 版本，或用 Quilt 官方 installer 手动装。"
        )

    need_java = java_mod.required_java(index.minecraft)
    log(f"[4/6] 准备 Java（需要正好 {need_java}）…")
    # exact=True：整合包里的 mod 常把 Java 主版本写成硬依赖（Cobblemon 就是
    # "depends java @ [21]"），装 27 会被加载器直接拒绝，所以这里要正好的版本。
    java_exe, java_ver = java_mod.require_java(
        settings, need_java, exact=True, auto_install=install_java, log=log
    )
    log(f"      使用 Java {java_ver}: {java_exe}")

    server_name = safe_name(name or pack.slug or pack.id)
    dest = Path(target_dir).expanduser().resolve() if target_dir else settings.server_dir(server_name)
    if dest.exists() and any(dest.iterdir()) and not (dest / "mcauto.json").exists():
        raise RuntimeError(f"目标目录 {dest} 已存在且非空，且不是 mcauto 实例。换个 --name 或 --dir")
    dest.mkdir(parents=True, exist_ok=True)

    if dry_run:
        log(f"[dry-run] 将安装到 {dest}")
        log(f"[dry-run] 服务端文件 {len(mrpack.server_entries(index))} 个，"
            f"客户端独有 {len(mrpack.client_only_entries(index))} 个会被跳过")
        raise SystemExit(0)

    log(f"[5/6] 安装加载器 {index.loader} …")
    launcher = loaders.install_loader(
        index.loader,
        dest,
        index.minecraft,
        index.loader_version,
        java=java_exe,
        log=log,
    )
    for note in launcher.notes:
        log(f"      {note}")

    log(f"[6/6] 铺 mod 与配置（{workers} 线程）…")
    report = mrpack.install_pack(
        local_mrpack,
        dest,
        side="server",
        workers=workers,
        progress=_progress_printer(),
        log=log,
        clean_removed=False,
    )
    if report.failures:
        log("      [warn] 以下文件下载失败（可在服务器启动前重跑 install 补下）:")
        for path, err in report.failures[:10]:
            log(f"        - {path}: {err}")
    log(f"      {report.summary()}")

    existing = (dest / "mcauto.json").is_file()
    if existing:
        instance = Instance.load(dest, settings)
        meta = instance.meta
    else:
        meta = InstanceMeta(name=server_name)
        instance = Instance.create(dest, meta, settings)

    meta.name = server_name
    meta.pack_slug = pack.slug
    meta.pack_title = pack.title
    meta.pack_version_id = chosen.id
    meta.pack_version_number = chosen.version_number
    meta.minecraft = index.minecraft
    meta.loader = launcher.kind
    meta.loader_version = launcher.version
    meta.java = str(java_exe)
    meta.memory = memory or _auto_memory(settings)
    meta.port = port or settings.server_port
    meta.rcon_port = meta.port + 10 if meta.port + 10 < 65535 else 25575
    if not meta.rcon_password:
        meta.rcon_password = random_password()
    meta.launcher = {
        "kind": launcher.kind,
        "version": launcher.version,
        "args": launcher.args,
        "jvm_flags": launcher.jvm_flags,
        "notes": launcher.notes,
    }
    instance.settings = settings
    instance.save()

    accept = settings.accept_eula if accept_eula is None else accept_eula
    if accept:
        meta.eula_accepted = True
        instance.save()
    instance.prepare_files(accept_eula=accept)
    if not accept:
        log("      注意: 还没同意 Minecraft EULA（eula.txt = false），启动前需要 `mcauto start --accept-eula`")

    log("")
    log(f"安装完成: {instance.path}")
    log(f"  mcauto start {meta.name} --accept-eula")
    return instance


def update_instance(
    settings: Settings,
    instance: Instance,
    *,
    version: str | None = None,
    workers: int | None = None,
    accept_eula: bool | None = None,
    force: bool = False,
    log: Callable[[str], None] = print,
) -> mrpack.Diff:
    """把实例更新到整合包的另一个（默认最新）版本。"""
    meta = instance.meta
    if not meta.pack_slug:
        raise RuntimeError(f"{meta.name} 不是从整合包装的，无法用 update")
    if instance.running and not force:
        raise RuntimeError(f"{meta.name} 正在运行，先 stop 再 update（或加 --force）")

    workers = workers or settings.download_workers
    pack = modrinth.project(meta.pack_slug)
    candidates = modrinth.versions(meta.pack_slug)

    target = None
    if version:
        target = modrinth.pick_version(candidates, version_id=version)
    else:
        target = modrinth.pick_version(candidates, mc=meta.minecraft, loader=meta.loader, allow_beta=True)
    if target is None:
        raise RuntimeError(f"找不到可更新的版本（version={version or '最新'}）")
    if target.id == meta.pack_version_id and not force:
        log(f"  已经是最新版本 {target.version_number}，无需更新")
        return mrpack.Diff()

    log(f"  更新 {meta.pack_version_number} → {target.version_number}")
    file = target.mrpack_file
    if file is None:
        raise RuntimeError("目标版本没有 .mrpack 文件")

    local = mrpack.download_mrpack(file, settings.cache_dir, log=log)
    index = mrpack.read_index(local)

    if index.minecraft != meta.minecraft:
        raise RuntimeError(
            f"MC 版本变了（{meta.minecraft} → {index.minecraft}），加载器和世界都要重建。\n"
            f"  建议新建实例: mcauto install {meta.pack_slug} --mc {index.minecraft} --name {meta.name}-{index.minecraft}"
        )
    if index.loader != meta.loader:
        raise RuntimeError(f"加载器变了（{meta.loader} → {index.loader}），请新建实例")

    diff = mrpack.diff_against(index, instance.path, side="server")
    log(f"  差异: {diff.describe()}")
    if diff.empty and not force:
        log("  文件内容一致，只更新版本号")
    else:
        if diff.added:
            log(f"    新增: {', '.join(diff.added[:6])}{' …' if len(diff.added) > 6 else ''}")
        if diff.changed:
            log(f"    变更: {', '.join(diff.changed[:6])}{' …' if len(diff.changed) > 6 else ''}")
        if diff.removed:
            log(f"    移除: {', '.join(diff.removed[:6])}{' …' if len(diff.removed) > 6 else ''}")

        java_exe, _ = java_mod.require_java(
            settings, java_mod.required_java(index.minecraft), exact=True, log=log
        )
        launcher = loaders.install_loader(
            index.loader,
            instance.path,
            index.minecraft,
            index.loader_version,
            java=java_exe,
            log=log,
        )
        report = mrpack.install_pack(
            local,
            instance.path,
            side="server",
            workers=workers,
            progress=_progress_printer(),
            log=log,
            clean_removed=True,
        )
        log(f"    {report.summary()}")
        meta.loader_version = launcher.version
        meta.launcher = {
            "kind": launcher.kind,
            "version": launcher.version,
            "args": launcher.args,
            "jvm_flags": launcher.jvm_flags,
            "notes": launcher.notes,
        }
        meta.java = str(java_exe)

    meta.pack_version_id = target.id
    meta.pack_version_number = target.version_number
    instance.save()

    accept = settings.accept_eula if accept_eula is None else accept_eula
    if accept:
        meta.eula_accepted = True
        instance.save()
    instance.prepare_files(accept_eula=accept)
    log(f"  更新完成: {meta.name} → {target.version_number}")
    return diff


def install_vanilla_server(
    settings: Settings,
    mc_version: str,
    *,
    kind: str = "paper",
    name: str | None = None,
    target_dir: Path | str | None = None,
    memory: str | None = None,
    port: int | None = None,
    accept_eula: bool | None = None,
    install_java: bool = True,
    log: Callable[[str], None] = print,
) -> Instance:
    """非整合包：直接装 Paper/Purpur/原版。"""
    settings.ensure()
    kind = (kind or "paper").lower()
    need_java = java_mod.required_java(mc_version)
    log(f"[1/3] 准备 Java（需要 {need_java}+，{kind} {mc_version}）…")
    java_exe, java_ver = java_mod.require_java(
        settings, need_java, auto_install=install_java, log=log
    )
    log(f"      使用 Java {java_ver}: {java_exe}")

    server_name = safe_name(name or f"{kind}-{mc_version}")
    dest = Path(target_dir).expanduser().resolve() if target_dir else settings.server_dir(server_name)
    dest.mkdir(parents=True, exist_ok=True)

    log(f"[2/3] 安装 {kind} {mc_version} …")
    launcher = loaders.install_loader(
        kind, dest, mc_version, None, java=java_exe, log=log
    )

    meta = InstanceMeta(
        name=server_name,
        pack_slug="",
        pack_title=f"{kind} {mc_version}",
        pack_version_number=launcher.version,
        minecraft=mc_version,
        loader=launcher.kind,
        loader_version=launcher.version,
        java=str(java_exe),
        memory=memory or _auto_memory(settings),
        port=port or settings.server_port,
    )
    meta.rcon_port = meta.port + 10 if meta.port + 10 < 65535 else 25575
    meta.rcon_password = random_password()
    meta.launcher = {
        "kind": launcher.kind,
        "version": launcher.version,
        "args": launcher.args,
        "jvm_flags": launcher.jvm_flags,
        "notes": launcher.notes,
    }
    instance = Instance.create(dest, meta, settings)
    accept = settings.accept_eula if accept_eula is None else accept_eula
    if accept:
        meta.eula_accepted = True
        instance.save()
    instance.prepare_files(accept_eula=accept)

    log(f"[3/3] 完成: {dest}")
    log(f"  mcauto start {server_name} --accept-eula")
    return instance
