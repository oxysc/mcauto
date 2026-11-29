"""托管策略：自动重启、定时重启、自动备份、内存看门狗、定时命令.

为什么单独一个模块：这些规则的"解释权"只能有一处。面板要给表单、CLI 要给
``policy set``、守护进程要判断"这一次到底该不该重启"——三处各写一遍默认值和
阈值，迟早出现"面板写着 6 小时备份、实际 4 小时"这种对不上的鬼。

策略存在实例的 ``mcauto.json`` 的 ``policy`` 字段里，跟着实例走。换机器、拷贝
服务器目录，策略一起搬过去，不需要再配一遍。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, fields
from typing import Any

# 备份哪些东西。
#
# 默认只备"没了就得哭"的部分：存档 + 配置文件。不备 mods/ 和 libraries/——
# 那些能用 mcauto update 一条命令重下，放进每个备份里会让备份大到没法存
# （一个 Cobblemon 包的 mods 就 183 MB，每 6 小时一份一天就 700 MB）。
DEFAULT_BACKUP_GLOBS: tuple[str, ...] = (
    "world",
    "world_nether",
    "world_the_end",
    "world*",
    "server.properties",
    "eula.txt",
    "ops.json",
    "whitelist.json",
    "banned-ips.json",
    "banned-players.json",
    "fabric-server-launcher.properties",
    "config/**",
    "defaultconfigs/**",
    "plugins/*.yml",
    "plugins/*.json",
    "plugins/*.conf",
    "plugins/*.properties",
    "plugins/*/*.yml",
    "plugins/*/*.json",
    "plugins/*/*.conf",
    "plugins/*/*.properties",
    "plugins/*/config.yml",
)

_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})$")


def parse_time(text: str) -> str:
    """把 ``4:00`` / ``04:00`` 规范成 ``04:00``，非法就抛 ValueError.

    坚持规范化的原因：调度器要按字符串当键做"今天这条跑过没有"的记账，
    ``4:00`` 和 ``04:00`` 变成两个键就会一天重启两次。
    """
    m = _TIME_RE.match(text.strip())
    if not m:
        raise ValueError(f"时间格式要 HH:MM（例如 04:00），收到 {text!r}")
    hour, minute = int(m.group(1)), int(m.group(2))
    if not (0 <= hour <= 23) or not (0 <= minute <= 59):
        raise ValueError(f"时间超出范围：{text!r}")
    return f"{hour:02d}:{minute:02d}"


def parse_times(values: list[str] | str | None) -> list[str]:
    """批量规范化并去重（保持输入顺序）。支持用逗号分隔的一整串。"""
    if values is None:
        return []
    if isinstance(values, str):
        values = [v for v in values.replace("，", ",").split(",")]
    out: list[str] = []
    for raw in values:
        raw = raw.strip()
        if not raw:
            continue
        got = parse_time(raw)
        if got not in out:
            out.append(got)
    return out


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("1", "true", "yes", "on", "开"):
            return True
        if low in ("0", "false", "no", "off", "关"):
            return False
    if isinstance(value, (int, float)):
        return bool(value)
    return default


def _as_int(value: Any, default: int, *, low: int, high: int) -> int:
    try:
        got = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, got))


def _as_float(value: Any, default: float, *, low: float, high: float) -> float:
    try:
        got = float(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, got))


@dataclass
class Policy:
    """一个实例的托管规则。全部有安全默认值，缺字段不会炸。"""

    # -- 可用性 -------------------------------------------------------
    # 随守护进程启动：服务器机器重启后不用人手点一下
    auto_start: bool = False
    # 崩溃自动拉起。"崩溃"= 不是 mcauto 让它停的，进程自己没了
    auto_restart: bool = True
    # 崩溃后等几秒再拉，给端口 TIME_WAIT 和磁盘一点时间
    restart_delay: int = 15
    # 每小时最多自动重启几次。Minecraft 的崩溃经常是"起来 3 秒又崩"，
    # 没有这个上限会变成无限重启风暴，把日志和磁盘写爆
    restart_burst: int = 3

    # -- 定时重启 -----------------------------------------------------
    # 每天几点重启（服务器时间）。空 = 不自动重启
    restart_at: list[str] = field(default_factory=list)
    # 提前多少秒在游戏里公告。0 = 不公告
    restart_announce: int = 120

    # -- 备份 ---------------------------------------------------------
    backup: bool = True
    # 每几小时备份一次。0 = 不用间隔（只留手动备份）
    backup_every_hours: float = 6.0
    # 保留多少份，超出的旧的删掉
    backup_keep: int = 12
    # 运行中也备份：先 save-off + save-all flush，压完再 save-on
    backup_while_running: bool = True
    # 覆盖默认备份范围（glob）。空 = 用 DEFAULT_BACKUP_GLOBS
    backup_globs: list[str] = field(default_factory=list)

    # -- 看门狗 -------------------------------------------------------
    # 进程占用超过这个就重启。0 = 不管。放 0 默认是有理由的：
    # JVM 堆占满是正常的，真正该看的是"堆外+泄漏"，判断不准反而帮倒忙
    mem_limit_mb: int = 0

    # -- 定时命令 -----------------------------------------------------
    # [{"at": "04:00", "cmd": "say 早安"}, ...] 每天固定时间发一条
    crons: list[dict[str, str]] = field(default_factory=list)

    # -- 序列化 -------------------------------------------------------
    @classmethod
    def from_dict(cls, raw: Any) -> "Policy":
        policy = cls()
        if not isinstance(raw, dict):
            return policy
        known = {f.name for f in fields(cls)}
        for key, value in raw.items():
            if key not in known:
                continue
            if key == "restart_at":
                try:
                    policy.restart_at = parse_times(value)
                except ValueError:
                    policy.restart_at = []
            elif key == "crons":
                policy.crons = _clean_crons(value)
            elif key == "backup_globs":
                policy.backup_globs = [str(v) for v in (value or []) if str(v).strip()]
            elif key == "auto_start":
                policy.auto_start = _as_bool(value, policy.auto_start)
            elif key == "auto_restart":
                policy.auto_restart = _as_bool(value, policy.auto_restart)
            elif key == "backup":
                policy.backup = _as_bool(value, policy.backup)
            elif key == "backup_while_running":
                policy.backup_while_running = _as_bool(value, policy.backup_while_running)
            elif key == "restart_delay":
                policy.restart_delay = _as_int(value, policy.restart_delay, low=0, high=3600)
            elif key == "restart_burst":
                policy.restart_burst = _as_int(value, policy.restart_burst, low=0, high=100)
            elif key == "restart_announce":
                policy.restart_announce = _as_int(value, policy.restart_announce, low=0, high=3600)
            elif key == "backup_every_hours":
                policy.backup_every_hours = _as_float(value, policy.backup_every_hours, low=0.0, high=720.0)
            elif key == "backup_keep":
                policy.backup_keep = _as_int(value, policy.backup_keep, low=1, high=500)
            elif key == "mem_limit_mb":
                policy.mem_limit_mb = _as_int(value, policy.mem_limit_mb, low=0, high=1_000_000)
        return policy

    def to_dict(self) -> dict[str, Any]:
        return {f.name: getattr(self, f.name) for f in fields(self)}

    # -- 派生 ---------------------------------------------------------
    @property
    def globs(self) -> tuple[str, ...]:
        return tuple(self.backup_globs) if self.backup_globs else DEFAULT_BACKUP_GLOBS

    def describe(self) -> list[str]:
        """给 CLI/面板用的人类可读摘要。"""
        lines: list[str] = []
        if self.auto_start:
            lines.append("开机/守护启动时自动启动")
        if self.auto_restart:
            lines.append(
                f"崩溃后自动重启（等 {self.restart_delay}s，每小时最多 {self.restart_burst} 次）"
            )
        else:
            lines.append("崩溃后不自动重启")
        if self.restart_at:
            tail = f"，提前 {self.restart_announce}s 公告" if self.restart_announce else ""
            lines.append(f"每天 {'、'.join(self.restart_at)} 定时重启{tail}")
        if self.backup and self.backup_every_hours > 0:
            mode = "运行中热备（save-off/flush）" if self.backup_while_running else "仅停机时备份"
            lines.append(
                f"每 {self.backup_every_hours:g} 小时自动备份，保留 {self.backup_keep} 份，{mode}"
            )
        elif self.backup:
            lines.append(f"只做手动备份，保留 {self.backup_keep} 份")
        if self.mem_limit_mb:
            lines.append(f"内存超过 {self.mem_limit_mb} MB 自动重启")
        for cron in self.crons:
            lines.append(f"每天 {cron['at']} 执行 {cron['cmd']}")
        return lines or ["没有任何自动动作（纯手动）"]


def _clean_crons(raw: Any) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    if not isinstance(raw, list):
        return out
    for item in raw:
        if not isinstance(item, dict):
            continue
        cmd = str(item.get("cmd") or item.get("command") or "").strip()
        if not cmd:
            continue
        try:
            at = parse_time(str(item.get("at") or ""))
        except ValueError:
            continue
        out.append({"at": at, "cmd": cmd})
    return out
