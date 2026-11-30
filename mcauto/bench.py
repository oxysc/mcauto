"""跑分：在一个一次性世界里，量出这台机器跑这个服务端的真实水平。

## 为什么不用你自己的世界

跑分要**生成新区块**、**刷一堆实体**、**强制存盘**，这三件事都会改世界。在一个开了一年、
住着十几个建筑的世界里做这些，轻则世界膨胀几 GB，重则把区块写坏。所以这里换一个思路：

* 先停下服务器，把 `server.properties` 备份一份；
* 换成一套**固定的跑分参数**，世界名指向一个新建的 `mcauto-bench-<时间戳>`；
* 跑完把世界目录删掉、把 `server.properties` 原样放回去，必要时再把服务器开起来。

你的存档一个字节都不碰。代价是每次都要重新生成出生点区块（这正是我们要量的东西之一）。

## 为什么参数要"固定"，而不是用你自己的设置

跨机器对比的前提是**被测的负载一样**。所以跑分时视距、模拟距离、世界种子都写死：

| 项 | 值 | 为什么 |
|---|---|---|
| 世界种子 | `mcauto-bench` | 同一份地形，谁跑都是同一份活儿 |
| view-distance | 10 | 视距直接决定区块加载量和内存占用，不统一就没法比 |
| simulation-distance | 10 | 同上，且它是 CPU 的主要开销 |
| level-type | default | 超平坦会快十倍，那分数就没意义了 |

## 四个阶段量什么

| 阶段 | 量什么 | 为什么它能代表性能 |
|---|---|---|
| `start` | 冷启动到 `Done (X.XXXs)!` 的秒数 | 世界生成 + 加载器 + 所有 mod 初始化，一次性全考 |
| `idle` | 空载 10 秒的 MSPT 平均值 | 有没有东西在偷跑：后台任务、GC 抖动、mod 的 tick 钩子 |
| `load` | 刷 200 只僵尸后 15 秒的 MSPT 平均值 | 实体 tick 是 MC 最重的 CPU 负载，最接近"人多了会怎样" |
| `save` | `save-all flush` 往返毫秒 | 世界写盘能力（磁盘 + 单线程压缩），关服/备份慢就是因为这个 |

MSPT（每 tick 毫秒）比 TPS 灵敏得多：TPS 只会在跌到 20 以下才动，而 MSPT 从 5ms 涨到 15ms
的时候 TPS 还是满的 20.0 —— 可玩家已经能感觉到卡了。

## 分数怎么算，以及它不能干什么

每个阶段 `得分 = 100 × 参考值 / 实测值`，钳在 0–100，再按权重加权：

* `start` 25%、`idle` 25%、`load` 35%、`save` 15%

参考值是"一台 8 核 16 线程、内存 23 GB 的家用机跑 Paper 1.21"这个量级的一组数，写在
`REFERENCE` 里。**这个分数只能横向比同一台机器的前后变化、或者两台配置接近的机器**；
跨平台（Paper 和 Cobblemon 整合包）比总分是没有意义的，那两列不可比，所以报告里把
每个阶段的原始值都列出来，而不是只给一个综合分。

拿不到的数**不编**：没有 `/mspt`（原版服务端、没装 spark 的 Fabric）时，`idle`/`load`
两个阶段标成"测不了"，总分只用剩下两个阶段加权，并在报告里说明缺了什么。
"""

from __future__ import annotations

import json
import os
import random
import re
import shutil
import socket
import time
from pathlib import Path
from typing import Any

from . import manager, rcon, tuning
from .config import Settings

BENCH_VERSION = 2
HISTORY_NAME = "bench.json"
PROPS_BACKUP = "server.properties.mcauto-bench.bak"
BENCH_SEED = "mcauto-bench"
BENCH_VIEW = "10"
BENCH_SIM = "10"
ENTITY_COUNT = 2400
IDLE_SECONDS = 8.0
LOAD_SECONDS = 20.0

#: 参考值 = 「一台 8 核 16 线程、SATA SSD、5 GB 堆的机器跑 Paper 1.21、
#: 全新世界、负载阶段 2400 只实体」这类配置下的**优秀**水平。
#: 实测（8 核 16 线程 + 5G 堆的 Paper 1.21）：启动 8.6s、空载 1.32mspt、负载 19.7mspt、存盘 107ms
#: → 综合 84 分（A 级）。所以 84 分不是"差"，而是"贴着参考线"。
#: 参考值不是物理常量，改它会改所有历史分数的可比性 —— 所以这里带版本号
#: （`BENCH_VERSION`），历史记录里也存了当时的 version。
REFERENCE = {
    "start_s": 9.0,
    "idle_mspt": 1.0,
    "load_mspt": 16.0,
    "save_ms": 80.0,
}
WEIGHTS = {"start": 0.25, "idle": 0.25, "load": 0.35, "save": 0.15}

_COLOUR = re.compile(r"\u00a7[0-9a-fk-or]", re.IGNORECASE)
_DONE = re.compile(r"Done\s*\(([0-9.]+)s\)!")
_FREE_PORT_BASE = 25580


def _strip(text: str) -> str:
    return _COLOUR.sub("", text or "")


def _free_port(start: int = _FREE_PORT_BASE) -> int:
    for port in range(start, start + 200):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.2)
            try:
                if sock.connect_ex(("127.0.0.1", port)) != 0:
                    return port
            except OSError:
                return port
    return start


def parse_mspt(text: str) -> dict[str, float] | None:
    """从 `/mspt` 的回复里取 10 秒窗口的 avg/min/max。

    Paper 的原样回复（去掉颜色码后）是：

        Server tick times (avg/min/max) from last 5s, 10s, 1m:
        ◴ 0.1/0.0/0.1, 0.2/0.1/1.4, 0.2/0.1/1.4

    取中间那组：5 秒太抖、1 分钟太钝。
    """
    clean = _strip(text)
    if "/" not in clean:
        return None
    groups = re.findall(r"([0-9.]+)\s*/\s*([0-9.]+)\s*/\s*([0-9.]+)", clean)
    if not groups:
        return None
    avg, low, high = groups[1] if len(groups) > 1 else groups[0]
    try:
        return {"avg": round(float(avg), 2), "min": round(float(low), 2), "max": round(float(high), 2)}
    except ValueError:
        return None


def parse_tps(text: str) -> float | None:
    clean = _strip(text)
    nums = re.findall(r"([0-9]+(?:\.[0-9]+)?)", clean.split(":", 1)[-1])
    for raw in nums:
        try:
            value = float(raw)
        except ValueError:
            continue
        if 0.0 < value <= 20.0:
            return round(value, 2)
    return None


def _read_props(inst: manager.Instance) -> dict[str, str]:
    return manager.read_properties(inst.path / "server.properties")


def _write_props(inst: manager.Instance, updates: dict[str, str]) -> None:
    manager.write_properties(inst.path / "server.properties", updates)


def _sample(inst: manager.Instance, seconds: float, *, log=print,
            client: "rcon.RconClient | None" = None) -> dict[str, Any]:
    """连续采 MSPT / TPS，返回平均值与峰值。

    优先用调用方传进来的长连接：跑分要发两百多条命令，每条都重新 TCP+登录既慢，
    也把握手开销混进了被测数据里。
    """
    def ask(text: str) -> str:
        if client is not None:
            return client.command(text)
        return inst.send(text)

    mspt: list[float] = []
    tps: list[float] = []
    ends = time.time() + seconds
    while time.time() < ends:
        try:
            data = parse_mspt(ask("mspt"))
        except (RuntimeError, OSError, rcon.RconError):
            data = None
        if data:
            mspt.append(data["avg"])
        try:
            value = parse_tps(ask("tps"))
        except (RuntimeError, OSError, rcon.RconError):
            value = None
        if value is not None:
            tps.append(value)
        time.sleep(1.0)
    if not mspt and not tps:
        return {"mspt_avg": None, "mspt_max": None, "tps_avg": None, "samples": 0}
    return {
        "mspt_avg": round(sum(mspt) / len(mspt), 2) if mspt else None,
        "mspt_max": round(max(mspt), 2) if mspt else None,
        "tps_avg": round(sum(tps) / len(tps), 2) if tps else None,
        "samples": max(len(mspt), len(tps)),
    }


def _score_value(value: float | None, reference: float) -> int | None:
    if value is None or value <= 0:
        return None
    return max(0, min(100, round(100.0 * reference / value)))


def grade_of(score: int) -> str:
    """等级只是给分数一个好记的壳。阈值偏严：86 分是 A，不是 S。"""
    if score >= 90:
        return "S"
    if score >= 75:
        return "A"
    if score >= 60:
        return "B"
    if score >= 45:
        return "C"
    return "D"


def score_of(phases: dict[str, Any]) -> dict[str, Any]:
    """算分。缺项按权重重新归一，而不是当成 0 分。"""
    parts: dict[str, int] = {}
    start = (phases.get("start") or {}).get("seconds")
    if start:
        parts["start"] = _score_value(float(start), REFERENCE["start_s"]) or 0
    idle = (phases.get("idle") or {}).get("mspt_avg")
    if idle:
        parts["idle"] = _score_value(float(idle), REFERENCE["idle_mspt"]) or 0
    load = (phases.get("load") or {}).get("mspt_avg")
    if load:
        parts["load"] = _score_value(float(load), REFERENCE["load_mspt"]) or 0
    save = (phases.get("save") or {}).get("ms")
    if save:
        parts["save"] = _score_value(float(save), REFERENCE["save_ms"]) or 0
    total_weight = sum(WEIGHTS[k] for k in parts) or 1.0
    total = round(sum(WEIGHTS[k] * v for k, v in parts.items()) / total_weight)
    missing = [k for k in WEIGHTS if k not in parts]
    return {
        "total": total,
        "grade": grade_of(total),
        "parts": parts,
        "missing": missing,
        "weights_used": {k: WEIGHTS[k] for k in parts},
    }


def hardware() -> dict[str, Any]:
    """记下跑分时的机器，避免"换了个 CPU 比上次高 20 分"这种误读。"""
    try:
        hw = tuning.detect()
    except Exception:
        return {}
    from .config import docs_mode

    return {
        # 文档模式下把型号隐掉：截图要发到公开仓库，型号属于"能认出是谁的机器"的信息
        "cpu": "台式机 CPU（文档模式已隐去型号）" if docs_mode() else hw.cpu_model,
        "cores": hw.cores_physical,
        "threads": hw.cores_logical,
        "ram_mb": round(hw.ram_mb),
        "os": f"{hw.os_name} {hw.os_release}".strip(),
    }


def history_path(inst: manager.Instance) -> Path:
    return inst.path / HISTORY_NAME


def history(inst: manager.Instance) -> list[dict[str, Any]]:
    path = history_path(inst)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    runs = data.get("runs") if isinstance(data, dict) else None
    return runs if isinstance(runs, list) else []


def save_history(inst: manager.Instance, entry: dict[str, Any], *, keep: int = 20) -> None:
    runs = [entry, *history(inst)][:keep]
    payload = {"version": BENCH_VERSION, "runs": runs}
    path = history_path(inst)
    tmp = path.with_suffix(".json.part")
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def _supported(inst: manager.Instance) -> dict[str, Any]:
    """跑分依赖 `/mspt`；原版和没装 spark 的 Fabric 拿不到。"""
    loader = (inst.meta.loader or "").lower()
    has_mspt = loader in ("paper", "purpur", "folia", "spigot")
    return {
        "loader": loader,
        "mspt": has_mspt,
        "note": "" if has_mspt else "这个服务端没有 /mspt，只能量启动和存盘两项（想全量跑分请装 spark）",
    }


def run(inst: manager.Instance, settings: Settings, *, keep: bool = False,
        restart_after: bool | None = None, log=print) -> dict[str, Any]:
    """跑一遍。返回报告字典，同时写进 `<实例>/bench.json` 的历史。"""
    import shutil as _shutil  # 局部导入，避免与顶部重名混乱

    was_running = inst.running
    if restart_after is None:
        restart_after = was_running
    world_name = f"mcauto-bench-{time.strftime('%Y%m%d-%H%M%S')}"
    world_dir = inst.path / world_name
    props_file = inst.path / "server.properties"
    backup = inst.path / PROPS_BACKUP
    supported = _supported(inst)
    report: dict[str, Any] = {
        "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "version": BENCH_VERSION,
        "instance": inst.meta.name,
        "pack": inst.meta.pack_title or inst.meta.pack_slug or inst.meta.loader,
        "minecraft": inst.meta.minecraft,
        "loader": inst.meta.loader,
        "memory": inst.meta.memory,
        "supported": supported,
        "hardware": hardware(),
        "phases": {},
        "notes": [],
    }
    port = _free_port()
    rcon_port = _free_port(port + 200)
    password = manager.random_password()
    # 跑分要借实例的端口/RCON 密码跑在自己的一次性世界上，跑完必须原样还回去，
    # 否则用户下次点启动会连到已被删掉的跑分世界上。
    original = (inst.meta.port, inst.meta.rcon_port, inst.meta.rcon_password)
    log(f"[1/5] 准备一次性世界 {world_name}（原存档不动）")
    try:
        if inst.running:
            log("      先停掉正在跑的服务器…")
            inst.stop(timeout=120.0, echo=False)
            if inst.running:
                raise RuntimeError("服务器没有停下来，跑分需要独占这个世界")

        if props_file.is_file():
            _shutil.copy2(props_file, backup)
        _write_props(inst, {
            "level-name": world_name,
            "level-seed": BENCH_SEED,
            "level-type": "minecraft:normal",
            "view-distance": BENCH_VIEW,
            "simulation-distance": BENCH_SIM,
            "server-port": str(port),
            "enable-rcon": "true",
            "rcon.port": str(rcon_port),
            "rcon.password": password,
            "spawn-protection": "0",
            "max-players": "20",
            "difficulty": "normal",
            "online-mode": "false",
            "enable-command-block": "true",
        })

        log("[2/5] 冷启动（世界生成 + 加载器 + mod 初始化，这一次全考）")
        began = time.time()
        inst.meta.port = int(port)
        inst.meta.rcon_port = int(rcon_port)
        inst.meta.rcon_password = password
        # 用 start(wait_ready=True) 而不是自己再调 wait_ready()：start() 内部会把
        # "本次启动分隔行"的字节偏移记下来，只认这一次的 Done；否则会立刻命中
        # 上一次启动留下的 `Done ( … )`，把启动时间量成 0.0 秒（踩过）。
        inst.start(accept_eula=True, wait_ready=True, ready_timeout=600.0, echo=False)
        elapsed = time.time() - began
        done_match = None
        try:
            # inst.tail() 返回的是行列表，不是整段文本
            tail = "\n".join(inst.tail(400))
            found = _DONE.findall(tail)
            done_match = float(found[-1]) if found else None
        except (OSError, RuntimeError):
            pass
        report["phases"]["start"] = {
            "seconds": round(elapsed, 2),
            "done_seconds": done_match,
            "note": "从进程启动到控制台出现 Done 的墙钟时间",
        }
        log(f"      就绪用时 {elapsed:.1f}s（服务端自己报 Done {done_match or '?'}s）")

        # 后面全是 RCON 命令（采样、刷实体、存盘），开一条长连接复用到底。
        session = rcon.RconClient(host="127.0.0.1", port=int(rcon_port), password=password, timeout=15.0)
        try:
            session.connect()
        except rcon.RconError as exc:
            session = None  # type: ignore[assignment]
            report["notes"].append(f"RCON 连接失败，tick 相关阶段会缺失：{exc}")

        log(f"[3/5] 空载采样 {IDLE_SECONDS:.0f}s")
        time.sleep(3.0)
        report["phases"]["idle"] = _sample(inst, IDLE_SECONDS, log=log, client=session)
        log(f"      空载 MSPT {report['phases']['idle'].get('mspt_avg')}")

        log(f"[4/5] 刷 {ENTITY_COUNT} 只僵尸，采样 {LOAD_SECONDS:.0f}s")
        spawned = 0
        if session is not None:
            try:
                session.command("forceload add -16 -16 16 16")
            except (RuntimeError, OSError, rcon.RconError):
                pass
            rng = random.Random(7)
            for _ in range(ENTITY_COUNT):
                x, z = rng.randint(-12, 12), rng.randint(-12, 12)
                try:
                    session.command(f"summon minecraft:zombie {x} 96 {z} "
                                    "{NoAI:0b,PersistenceRequired:1b,Health:20f}")
                    spawned += 1
                except (RuntimeError, OSError, rcon.RconError):
                    break
        report["notes"].append(f"实体负载阶段实际生成 {spawned} 只僵尸")
        time.sleep(2.0)
        report["phases"]["load"] = _sample(inst, LOAD_SECONDS, log=log, client=session)
        report["phases"]["load"]["entities"] = spawned
        log(f"      负载 MSPT {report['phases']['load'].get('mspt_avg')}（{spawned} 只实体）")

        log("[5/5] 强制存盘计时")
        t0 = time.time()
        try:
            # 存盘必须走 RCON：控制台里没有 stdin 可写
            ask = session.command if session is not None else inst.send
            ask("save-off")
            ask("save-all flush")
            # save-all 是异步的：等控制台出现 "Saved the game" 才算数
            deadline = t0 + 180.0
            ok = False
            while time.time() < deadline:
                if "Saved the game" in "\n".join(inst.tail(120)):
                    ok = True
                    break
                time.sleep(0.15)
            saved_ms = (time.time() - t0) * 1000.0
            report["phases"]["save"] = {
                "ms": round(saved_ms, 1),
                "ok": ok,
                "note": "save-off → save-all flush → 控制台出现 Saved the game",
            }
            log(f"      存盘 {saved_ms:.0f}ms")
        except (RuntimeError, OSError, rcon.RconError) as exc:
            report["phases"]["save"] = {"ms": None, "ok": False, "note": f"存盘命令失败：{exc}"}
        finally:
            if session is not None:
                try:
                    session.command("save-on")
                except (RuntimeError, OSError, rcon.RconError):
                    pass
                session.close()

        report["score"] = score_of(report["phases"])
        report["ok"] = True
    except Exception as exc:  # noqa: BLE001 - 跑分任何一步失败都要能看到原始原因
        report["ok"] = False
        report["error"] = f"{type(exc).__name__}: {exc}"
        report.setdefault("score", score_of(report.get("phases") or {}))
        log(f"[失败] {report['error']}")
    finally:
        try:
            if inst.running:
                inst.stop(timeout=120.0, echo=False)
        except Exception:  # noqa: BLE001
            pass
        # 还原属性表：这一步必须成功，否则用户下次开服会连到跑分世界的端口上
        if backup.is_file():
            try:
                _shutil.copy2(backup, props_file)
                backup.unlink(missing_ok=True)
            except OSError:
                report["notes"].append("警告：server.properties 没能还原，备份留在 " + str(backup))
        try:
            inst.meta.port, inst.meta.rcon_port, inst.meta.rcon_password = original
            inst.save()
        except OSError:
            pass
        if not keep and world_dir.is_dir():
            _shutil.rmtree(world_dir, ignore_errors=True)
            report["notes"].append(f"已删除跑分世界 {world_name}")
        elif keep:
            report["notes"].append(f"跑分世界保留在 {world_dir}（--keep）")
        if restart_after:
            try:
                inst.start(accept_eula=True, wait_ready=False, echo=False)
                report["notes"].append("已把服务器重新开起来")
            except Exception as exc:  # noqa: BLE001
                report["notes"].append(f"重新开服失败：{exc}")
    if report.get("ok"):
        save_history(inst, {
            "at": report["at"],
            "version": BENCH_VERSION,
            "total": report["score"]["total"],
            "grade": report["score"]["grade"],
            "parts": report["score"]["parts"],
            "phases": report["phases"],
            "hardware": report["hardware"],
        })
    return report


def summary(report: dict[str, Any]) -> list[str]:
    """给 CLI 用的中文行。"""
    lines: list[str] = []
    score = report.get("score") or {}
    if report.get("ok"):
        lines.append(f"总分 {score.get('total')} / 100（{score.get('grade')} 级）")
    else:
        lines.append(f"跑分失败：{report.get('error')}")
    start = (report.get("phases") or {}).get("start") or {}
    if start.get("seconds"):
        lines.append(f"  启动   {start['seconds']:.1f}s  → {score.get('parts', {}).get('start', '-')} 分")
    idle = (report.get("phases") or {}).get("idle") or {}
    if idle.get("mspt_avg") is not None:
        lines.append(f"  空载   {idle['mspt_avg']} mspt  → {score.get('parts', {}).get('idle', '-')} 分")
    load = (report.get("phases") or {}).get("load") or {}
    if load.get("mspt_avg") is not None:
        lines.append(f"  负载   {load['mspt_avg']} mspt（{load.get('entities')} 只实体）"
                     f"  → {score.get('parts', {}).get('load', '-')} 分")
    save = (report.get("phases") or {}).get("save") or {}
    if save.get("ms"):
        lines.append(f"  存盘   {save['ms']:.0f}ms  → {score.get('parts', {}).get('save', '-')} 分")
    missing = score.get("missing") or []
    if missing:
        lines.append("  缺项：" + "、".join(missing) + "（没有 /mspt 就量不了 tick 时间）")
    for note in report.get("notes") or []:
        lines.append("  · " + note)
    return lines
