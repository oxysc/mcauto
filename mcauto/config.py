"""配置与目录布局.

数据目录默认 ``~/.mcauto``（可用 ``MCAUTO_HOME`` 覆盖），结构::

    ~/.mcauto/
    ├── config.json          # 全局设置
    ├── cache/               # 下载缓存（mrpack、loader 安装器）
    ├── jdk/<major>/         # 自动下载的 JDK
    └── servers/<name>/      # 每个服务器一个目录（标准服务端布局）

``servers/<name>/`` 里的东西刻意保持与普通 Minecraft 服务端一致，
所以即使删掉 mcauto，也能 ``cd`` 进去手动 ``java -jar`` 启动。
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

CONFIG_NAME = "config.json"


def docs_mode() -> bool:
    """文档/演示模式：把主机名、内网 IP、公网 IP、数据目录路径换成中性占位值。

    存在的唯一理由是截图——真机截图会带出用户名路径和家里的公网 IP，
    贴到网上就是隐私泄漏，而这几项跟功能无关。
    """
    raw = os.environ.get("MCAUTO_DOCS", "").strip().lower()
    return raw not in ("", "0", "false", "off")

# 镜像优先级：先试能连的。NeoForge 官方 maven 在部分网络下完全不通（连接超时），
# CreeperHost 是社区长期维护的镜像，实测可用。
NEOFORGE_MAVENS = [
    "https://maven.creeperhost.net",
    "https://maven.neoforged.net/releases",
]
FORGE_MAVENS = [
    "https://maven.minecraftforge.net",
    "https://maven.creeperhost.net",
]
FABRIC_META = "https://meta.fabricmc.net/v2"
PAPER_FILL = "https://fill.papermc.io/v3"
PURPUR_API = "https://api.purpurmc.org/v2"
MODRINTH_API = "https://api.modrinth.com/v2"
MOJANG_MANIFEST = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
ADOPTIUM_BINARY = "https://api.adoptium.net/v3/binary/latest"


POINTER_NAME = "location.json"


def pointer_path() -> Path:
    """指向真实数据目录的"便签"。

    数据目录可以被用户改到别的盘（``mcauto datadir D:\\mcauto``）。改动写在这张便签里，
    便签本身永远待在 ``~/.mcauto``——它太小、太关键，不能跟着数据一起搬走。
    """
    return Path.home() / ".mcauto" / POINTER_NAME


def app_dir() -> Path:
    env = os.environ.get("MCAUTO_HOME")
    if env:
        return Path(env).expanduser().resolve()
    pointer = pointer_path()
    if pointer.is_file():
        try:
            raw = json.loads(pointer.read_text(encoding="utf-8"))
            hop = str(raw.get("data_dir") or "").strip()
            if hop:
                return Path(hop).expanduser().resolve()
        except (ValueError, OSError):
            pass
    return Path.home() / ".mcauto"


def set_data_dir(path: str | Path, *, move: bool = False, log=print) -> dict:
    """把数据目录改到 ``path``，可选把现有数据搬过去。

    先搬数据再改便签：中途失败时旧目录还在、便签也没动，下次启动还是老样子——
    比"便签改了但数据没搬"安全得多。
    """
    import shutil

    target = Path(path).expanduser().resolve()
    current = app_dir()
    if target == current:
        return {"ok": True, "data_dir": str(target), "moved": [], "same": True}
    target.mkdir(parents=True, exist_ok=True)
    moved: list[str] = []
    if move and current.is_dir():
        for name in ("servers", "cache", "jdk", "backups"):
            src = current / name
            if not src.is_dir():
                continue
            dst = target / name
            if dst.exists():
                raise RuntimeError(f"目标里已经有 {name}/ 了，先清理再迁移（{dst}）")
            log(f"搬 {name}/ …")
            shutil.move(str(src), str(dst))
            moved.append(name)
        for extra in ("host.log", "supervisor.paused"):
            src = current / extra
            if src.is_file():
                shutil.copy2(src, target / extra)
    pointer = pointer_path()
    pointer.parent.mkdir(parents=True, exist_ok=True)
    pointer.write_text(
        json.dumps({"data_dir": str(target)}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {"ok": True, "data_dir": str(target), "moved": moved, "from": str(current)}


@dataclass
class Settings:
    data_dir: Path = field(default_factory=app_dir)
    download_workers: int = 8
    memory: str = "4G"
    # True 时安装新服务器不看你配的 memory，而是按本机硬件现算
    # （见 tuning.heap_mb：物理内存 45%，上限 12 GB，给系统留 2 GB）。
    # 想在 4 GB 小机器上手动固定 2G，就设 auto_memory=false 再改 memory。
    auto_memory: bool = True
    java_min: int = 21
    accept_eula: bool = False
    server_port: int = 25565
    online_mode: bool = True
    motd: str = "mcauto"
    view_distance: int = 8
    simulation_distance: int = 6
    max_players: int = 20
    rcon_enabled: bool = True
    rcon_password: str = ""
    web_host: str = "127.0.0.1"
    web_port: int = 8412
    # 公网方式：auto = 按机器特征给建议，cloud = 明确是云服务器（不用穿透），
    # desktop = 明确是自己电脑（要走穿透）。检测会猜错，所以给人一个覆盖开关。
    share_mode: str = "auto"
    # 自动更新的态度：off 不查 / notify 只提示（默认）/ download 自动下载到 .mcauto-update
    auto_update: str = "notify"

    # --- 派生路径 ---
    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def servers_dir(self) -> Path:
        return self.data_dir / "servers"

    @property
    def jdk_dir(self) -> Path:
        return self.data_dir / "jdk"

    @property
    def bin_dir(self) -> Path:
        """第三方客户端（frp/ngrok/playit/cloudflared）放这里，不进系统 PATH。"""
        return self.data_dir / "bin"

    @property
    def config_path(self) -> Path:
        return self.data_dir / CONFIG_NAME

    def server_dir(self, name: str) -> Path:
        return self.servers_dir / safe_name(name)

    def ensure(self) -> None:
        for p in (self.data_dir, self.cache_dir, self.servers_dir, self.jdk_dir):
            p.mkdir(parents=True, exist_ok=True)


_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_name(name: str) -> str:
    """服务器名只允许安全字符，防止 ``../`` 之类的路径穿越。"""
    cleaned = _NAME_RE.sub("-", (name or "").strip()).strip("-.")
    if not cleaned:
        raise ValueError(f"非法的服务器名: {name!r}")
    return cleaned[:64]


def load_settings() -> Settings:
    s = Settings()
    path = s.config_path
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            raw = {}
        for key, value in raw.items():
            if not hasattr(s, key):
                continue
            current = getattr(s, key)
            if key == "data_dir":
                continue  # 数据目录由 MCAUTO_HOME / 默认值决定，不从文件读
            try:
                if isinstance(current, bool):
                    setattr(s, key, bool(value))
                elif isinstance(current, int):
                    setattr(s, key, int(value))
                elif isinstance(current, Path):
                    setattr(s, key, Path(str(value)))
                else:
                    setattr(s, key, type(current)(value))
            except (TypeError, ValueError):
                continue
    s.ensure()
    return s


def save_settings(settings: Settings) -> Path:
    settings.ensure()
    data = {k: v for k, v in asdict(settings).items() if k != "data_dir"}
    settings.config_path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return settings.config_path
