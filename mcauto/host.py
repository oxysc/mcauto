"""托管守护进程：自动启动、崩溃重启、定时重启、自动备份、内存看门狗、定时命令.

为什么要有这么一层：面板关掉、SSH 断开、人不在电脑前，服务器照样得按时备份、
崩了自己爬起来。把它做成独立的循环（而不是塞进 web 请求里）还有一个好处——
``mcauto host`` 可以脱离面板单独跑，被 Windows 计划任务 / systemd 拉起。

## 怎么判断"崩溃"和"我让它停的"

只看进程没了是不够的：用户从面板点了停止，下一秒守护进程就把它当成崩溃拉起来，
于是"停止"按钮永远停不下来。

办法是给 ``Instance.stop()`` 留一个标记文件 ``mcauto.stopped``，``start()`` 清掉它。
过渡到"不运行"时先看标记：

* 有标记 → 上次动作是停止，不重启（并且取消已排队的自动重启）；
* 没有标记 → 进程是自己没的，按策略重启（受"每小时最多 N 次"抑制）。

这个判断不依赖时间窗口，所以机器重启、时钟跳变、守护进程自己刚启动，结论都一样。

## 为什么重启要分档公告

直接 ``stop`` 一个有人在线跑着的服务器，玩家会掉线丢手上的东西，红石农场会停在
半路。所以定时重启会提前在游戏里 ``say`` 若干次（倒计时 120/60/30/10/5 秒），
到点先备份再停，停完立刻拉起。
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Callable

from . import backup as backup_mod
from . import manager, policy as policy_mod
from . import stats as stats_mod
from .config import Settings
from pathlib import Path

TICK = 3.0
# 实例目录 15 秒扫一次就够：新建/策略改动能接受这点延迟，而每次都读盘太浪费
REFRESH_EVERY = 5
# 公告倒计时档位（秒）。超过 announce 秒的档位不报，免得开局就念
ANNOUNCE_LADDER = (300, 180, 120, 60, 30, 15, 10, 5)

# "全部停止"落的开关：有这个文件，守护进程一律不动手（不自启、不重启、不看门狗）。
# 为什么用文件而不是内存标志：``mcauto host`` 是独立进程，面板管不到它。
PAUSED_NAME = "supervisor.paused"


def paused_path(settings: Settings) -> Path:
    return Path(settings.data_dir) / PAUSED_NAME


def paused(settings: Settings) -> bool:
    return paused_path(settings).is_file()


def set_paused(settings: Settings, on: bool, *, why: str = "") -> None:
    path = paused_path(settings)
    if on:
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().isoformat(timespec="seconds")
        path.write_text(f"{stamp}\t{why}\n", encoding="utf-8")
    else:
        path.unlink(missing_ok=True)


def stop_all(
    settings: Settings,
    *,
    force: bool = False,
    timeout: float = 25.0,
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    """停止一切：先挂起守护进程，再停所有实例，最后杀残留 java。

    ``force=True`` 时对还不退的实例再补一刀（TerminateProcess / taskkill）。
    """
    set_paused(settings, True, why="全部停止")
    stopped: list[str] = []
    failed: list[str] = []
    log("守护进程已挂起：不会再自启、重启或做定时任务")
    for inst in manager.list_instances(settings):
        name = inst.meta.name
        if not inst.running:
            continue
        log(f"停止 {name} …")
        try:
            ok = inst.stop(timeout=timeout, echo=False)
        except Exception as exc:  # noqa: BLE001
            log(f"  停止 {name} 出错：{exc!r}")
            ok = False
        if ok:
            stopped.append(name)
        else:
            failed.append(name)
    killed = manager.kill_orphans(settings, force=True) if (force or failed) else []
    if killed:
        log(f"清理残留 java 进程：{', '.join(str(k) for k in killed)}")
    if failed and not force:
        log("有实例没在超时内退出；要强杀可以再点一次（force）")
    return {
        "paused": True,
        "stopped": stopped,
        "failed": failed,
        "killed": killed,
        "at": datetime.now().isoformat(timespec="seconds"),
    }


@dataclass
class Event:
    at: str
    kind: str  # start/stop/crash/restart/backup/info/warn/error/cmd
    name: str
    text: str

    def as_dict(self) -> dict[str, str]:
        return {"at": self.at, "kind": self.kind, "name": self.name, "text": self.text}


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _next_daily(hhmm: str, now: datetime | None = None) -> datetime:
    """今天这个点还没到就今天，否则明天。"""
    now = now or datetime.now()
    hour, minute = (int(x) for x in hhmm.split(":"))
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return target


class Supervisor:
    def __init__(
        self,
        settings: Settings,
        *,
        echo: bool = True,
        tick: float = TICK,
    ) -> None:
        self.settings = settings
        self.echo = echo
        self.tick = max(1.0, tick)
        self.started_at = time.time()
        self.events: deque[Event] = deque(maxlen=400)

        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._ticks = 0

        self._instances: dict[str, manager.Instance] = {}
        self._was_running: dict[str, bool] = {}
        self._restart_due: dict[str, float] = {}
        self._burst: dict[str, list[float]] = {}
        self._stopping: set[str] = set()
        self._busy: set[str] = set()
        self._daily: dict[tuple[str, str], float] = {}
        self._announced: dict[tuple[str, str, int], bool] = {}
        self._next_backup: dict[str, float] = {}
        self._next_cron: dict[tuple[str, str, str], float] = {}

    # -- 日志 ---------------------------------------------------------
    def log(self, kind: str, name: str, text: str) -> None:
        event = Event(_now_iso(), kind, name, text)
        with self._lock:
            self.events.append(event)
        line = f"[{event.at}] {kind.upper():8} {name or '-':20} {text}"
        try:
            path = self.settings.data_dir / "host.log"
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass
        if self.echo:
            print(line, flush=True)

    def _log_for(self, name: str) -> Callable[[str], None]:
        """给 backup.create 用的 logger：缩进后写进事件流。"""
        return lambda msg: self.log("backup", name, msg.strip())

    # -- 生命周期 -----------------------------------------------------
    def start_background(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self.run_forever, name="mcauto-host", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=self.tick * 2)

    @property
    def alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive()) or (
            threading.current_thread().name == "mcauto-host"
        )

    def run_forever(self) -> None:
        self.log("info", "-", "托管守护进程已启动")
        while not self._stop.is_set():
            try:
                self.tick_once()
            except Exception as exc:  # noqa: BLE001
                # 守护进程绝对不能因为单个实例抛错就退出——那等于所有服务器失去托管
                self.log("error", "-", f"tick 出错：{exc!r}")
            self._stop.wait(self.tick)
        self.log("info", "-", "托管守护进程已退出")

    # -- 每轮 ---------------------------------------------------------
    def _refresh(self) -> None:
        try:
            instances = manager.list_instances(self.settings)
        except Exception as exc:  # noqa: BLE001
            self.log("error", "-", f"读取实例列表失败：{exc!r}")
            return
        self._instances = {inst.meta.name: inst for inst in instances}
        # 实例被删了就把记账一起清掉，不然字典会随着反复建删一直长
        for name in list(self._was_running):
            if name not in self._instances:
                for book in (
                    self._was_running,
                    self._restart_due,
                    self._burst,
                    self._next_backup,
                    self._stopping,
                ):
                    book.pop(name, None)  # type: ignore[call-overload]
                for key in [k for k in self._daily if k[0] == name]:
                    self._daily.pop(key, None)
                for key in [k for k in self._announced if k[0] == name]:
                    self._announced.pop(key, None)
                for key in [k for k in self._next_cron if k[0] == name]:
                    self._next_cron.pop(key, None)

    def tick_once(self) -> None:
        # 用户点了"全部停止"：什么都不做，连自启都不做。
        if paused(self.settings):
            return
        self._ticks += 1
        if self._ticks % REFRESH_EVERY == 1 or not self._instances:
            self._refresh()
        now = time.time()
        for name, inst in list(self._instances.items()):
            try:
                self._tick_instance(inst, now)
            except Exception as exc:  # noqa: BLE001
                self.log("error", name, f"处理出错：{exc!r}")

    def _tick_instance(self, inst: manager.Instance, now: float) -> None:
        name = inst.meta.name
        pol = policy_mod.Policy.from_dict(inst.meta.policy)
        running = inst.running
        prev = self._was_running.get(name)

        # 第一次看到这个实例：只登记，不做任何动作。
        # 否则"守护进程启动时服务器本来就没开"会被当成一次崩溃。
        if prev is None:
            self._was_running[name] = running
            self._init_schedule(inst, pol, now)
            if not running and pol.auto_start:
                self._start_now(inst, "开机自启")
            return

        # 1) 运行 -> 不运行：崩溃 还是 手动停止
        #    「快速崩溃」（进程比一次巡检还短命）看不到 True，用残留的 pid 文件兜住：
        #    stop() 会删掉 mcauto.pid，所以"文件还在 + 进程没了"就是崩溃。
        stale_pid = (not running) and inst.pid_path.is_file() and not self._marked_stopped(inst)
        if (prev and not running) or stale_pid:
            self._was_running[name] = False
            if name in self._stopping:
                return
            if self._marked_stopped(inst):
                if self._restart_due.pop(name, None) is not None:
                    self.log("info", name, "手动停止，已取消排队中的自动重启")
                else:
                    self.log("info", name, "已手动停止")
                return
            if stale_pid:
                # 清掉残留：不然下一轮巡检还会把它当成一次新的崩溃
                try:
                    inst.pid_path.unlink(missing_ok=True)
                except OSError:
                    pass
            if pol.auto_restart and self._burst_ok(name, pol):
                delay = max(0, pol.restart_delay)
                self._restart_due[name] = now + delay
                # 关键：排一次就记一次。原来只在内存看门狗和定时重启里记，
                # 崩溃重启从来不记 → "1 小时最多 N 次"这条限制形同不存在。
                self._note_burst(name)
                used = len(self._burst.get(name, []))
                self.log(
                    "crash",
                    name,
                    f"进程意外退出，{delay}s 后自动重启（1 小时内第 {used}/{pol.restart_burst} 次）",
                )
            else:
                if not pol.auto_restart:
                    self.log("warn", name, "进程意外退出；自动重启已关闭，不再拉起")
                else:
                    used = len(self._burst.get(name, []))
                    self.log(
                        "warn",
                        name,
                        f"进程意外退出；1 小时内已重启 {used} 次，达到上限，不再自动拉起。"
                        "修好原因后在面板点「启动」",
                    )
                    # 光记一句"不重启了"没用，得把原因也存下来，用户回来才看得到
                    try:
                        inst.explain_failure(0, save=True)
                    except Exception:  # noqa: BLE001 - 诊断失败不能影响守护进程
                        pass

        # 2) 到点重启
        due = self._restart_due.get(name)
        if due is not None and now >= due:
            self._restart_due.pop(name, None)
            if self._marked_stopped(inst):
                self.log("info", name, "已被手动停止，跳过自动重启")
            elif not inst.running:
                self._start_now(inst, "崩溃后自动重启")

        if not inst.running:
            # 没在跑的时候不排备份/命令，避免"备份一个不存在的世界"
            return

        # 3) 定时重启倒计时
        self._tick_daily_restart(inst, pol, now)
        # 4) 定时命令
        self._tick_crons(inst, pol, now)
        # 5) 自动备份
        self._tick_backup(inst, pol, now)
        # 6) 内存看门狗
        self._tick_watchdog(inst, pol, now)

    # -- 标记文件 -----------------------------------------------------
    @staticmethod
    def _marked_stopped(inst: manager.Instance) -> bool:
        marker = getattr(inst, "stop_marker", None)
        return bool(marker is not None and marker.is_file())

    # -- 启动/重启 ----------------------------------------------------
    def _start_now(self, inst: manager.Instance, why: str) -> None:
        name = inst.meta.name
        if name in self._busy:
            return
        self._busy.add(name)
        try:
            self.log("start", name, f"{why}：启动")
            inst.start(wait_ready=False, echo=False, accept_eula=False)
            self._was_running[name] = True
            self._next_backup.setdefault(name, time.time() + 300)
            self.log("ok", name, "已拉起")
        except Exception as exc:  # noqa: BLE001
            self._was_running[name] = False
            self.log("error", name, f"启动失败：{exc}")
        finally:
            self._busy.discard(name)

    def _restart_worker(
        self, inst: manager.Instance, pol: policy_mod.Policy, why: str, do_backup: bool
    ) -> None:
        name = inst.meta.name
        self._stopping.add(name)
        try:
            if do_backup and pol.backup:
                try:
                    backup_mod.create(inst, policy=pol, log=self._log_for(name), reason=why)
                except Exception as exc:  # noqa: BLE001
                    self.log("error", name, f"重启前备份失败（继续重启）：{exc}")
            # mark=False：这次停止是守护进程自己发起的，不算"用户要停"
            inst.stop(timeout=90, echo=False, mark=False)
            self._was_running[name] = False
            time.sleep(1.5)
            # 这 1.5 秒里用户可能正好按了停止。不查这一下就会出现
            # "我点了停止，它却又自己起来了" —— 用户视角就是"停止和自动重启在打架"。
            if self._marked_stopped(inst):
                self.log("info", name, f"{why}：期间收到手动停止，已取消这次重启")
                return
            self.log("restart", name, f"{why}：重启")
            inst.start(wait_ready=False, echo=False, accept_eula=False)
            self._was_running[name] = True
            self._next_backup[name] = time.time() + pol.backup_every_hours * 3600
            self.log("ok", name, "重启完成")
        except Exception as exc:  # noqa: BLE001
            self._was_running[name] = False
            self.log("error", name, f"重启失败：{exc}")
        finally:
            self._stopping.discard(name)
            self._busy.discard(name)

    def _spawn_restart(
        self, inst: manager.Instance, pol: policy_mod.Policy, why: str, *, do_backup: bool
    ) -> None:
        name = inst.meta.name
        if name in self._busy:
            self.log("warn", name, f"{why}：上一次操作还没结束，跳过")
            return
        self._busy.add(name)
        threading.Thread(
            target=self._restart_worker,
            args=(inst, pol, why, do_backup),
            name=f"mcauto-restart-{name}",
            daemon=True,
        ).start()

    # -- 频率抑制 -----------------------------------------------------
    def _burst_ok(self, name: str, pol: policy_mod.Policy) -> bool:
        """一小时窗口内最多重启 ``restart_burst`` 次。"""
        if pol.restart_burst <= 0:
            return True
        now = time.time()
        history = [t for t in self._burst.get(name, []) if now - t < 3600]
        self._burst[name] = history
        return len(history) < pol.restart_burst

    def _note_burst(self, name: str) -> None:
        self._burst.setdefault(name, []).append(time.time())

    # -- 排程初始化 ---------------------------------------------------
    def _init_schedule(self, inst: manager.Instance, pol: policy_mod.Policy, now: float) -> None:
        name = inst.meta.name
        for at in pol.restart_at:
            key = (name, at)
            if key not in self._daily:
                self._daily[key] = _next_daily(at).timestamp()
        for cron in pol.crons:
            key = (name, cron["at"], cron["cmd"])
            if key not in self._next_cron:
                self._next_cron[key] = _next_daily(cron["at"]).timestamp()

        # 备份排程：已经有一份就按最后一份的时间 + 间隔，否则给 5 分钟热身
        if name not in self._next_backup:
            if not pol.backup or pol.backup_every_hours <= 0:
                self._next_backup[name] = float("inf")
            else:
                existing = backup_mod.list_backups(inst.path)
                if existing:
                    last = max(
                        datetime.fromisoformat(b["mtime"]).timestamp()  # type: ignore[arg-type]
                        for b in existing
                    )
                    self._next_backup[name] = last + pol.backup_every_hours * 3600
                else:
                    self._next_backup[name] = now + 300

    # -- 定时重启 -----------------------------------------------------
    def _tick_daily_restart(
        self, inst: manager.Instance, pol: policy_mod.Policy, now: float
    ) -> None:
        name = inst.meta.name
        for at in pol.restart_at:
            key = (name, at)
            fire = self._daily.get(key)
            if fire is None:
                self._daily[key] = _next_daily(at).timestamp()
                continue
            remaining = fire - now
            if remaining <= 0:
                self._daily[key] = _next_daily(at, datetime.now() + timedelta(seconds=1)).timestamp()
                for k in [k for k in self._announced if k[0] == name and k[1] == at]:
                    self._announced.pop(k, None)
                self._note_burst(name)
                self._spawn_restart(inst, pol, f"定时重启 {at}", do_backup=True)
                continue
            if pol.restart_announce <= 0:
                continue
            for threshold in ANNOUNCE_LADDER:
                if threshold > pol.restart_announce:
                    continue
                akey = (name, at, threshold)
                if self._announced.get(akey):
                    continue
                if remaining <= threshold:
                    self._announced[akey] = True
                    try:
                        inst.send(f"say [服务器] {threshold} 秒后重启（自动备份），请先回安全区")
                    except Exception:  # noqa: BLE001
                        pass
                    self.log("info", name, f"已公告：{threshold}s 后重启")

    # -- 定时命令 -----------------------------------------------------
    def _tick_crons(self, inst: manager.Instance, pol: policy_mod.Policy, now: float) -> None:
        name = inst.meta.name
        for cron in pol.crons:
            key = (name, cron["at"], cron["cmd"])
            fire = self._next_cron.get(key)
            if fire is None:
                self._next_cron[key] = _next_daily(cron["at"]).timestamp()
                continue
            if now < fire:
                continue
            self._next_cron[key] = _next_daily(cron["at"], datetime.now() + timedelta(seconds=1)).timestamp()
            try:
                reply = inst.send(cron["cmd"])
                self.log("cmd", name, f"{cron['at']} 执行 {cron['cmd']!r} → {reply[:80]}")
            except Exception as exc:  # noqa: BLE001
                self.log("warn", name, f"定时命令失败：{exc}")

    # -- 自动备份 -----------------------------------------------------
    def _tick_backup(self, inst: manager.Instance, pol: policy_mod.Policy, now: float) -> None:
        name = inst.meta.name
        due = self._next_backup.get(name)
        if due is None or due == float("inf"):
            return
        if now < due:
            return
        if name in self._busy:
            return  # 正在重启/备份，下一轮再说
        self._busy.add(name)
        interval = pol.backup_every_hours * 3600 if pol.backup_every_hours > 0 else float("inf")
        self._next_backup[name] = now + interval
        threading.Thread(
            target=self._backup_worker,
            args=(inst, pol),
            name=f"mcauto-backup-{name}",
            daemon=True,
        ).start()

    def _backup_worker(self, inst: manager.Instance, pol: policy_mod.Policy) -> None:
        name = inst.meta.name
        try:
            made = backup_mod.create(inst, policy=pol, log=self._log_for(name), reason="自动备份")
            if made:
                self.log("backup", name, f"完成：{made.name}")
        except Exception as exc:  # noqa: BLE001
            self.log("error", name, f"自动备份失败：{exc}")
        finally:
            self._busy.discard(name)

    # -- 内存看门狗 ---------------------------------------------------
    def _tick_watchdog(self, inst: manager.Instance, pol: policy_mod.Policy, now: float) -> None:
        if pol.mem_limit_mb <= 0:
            return
        pid = inst.pid()
        if pid is None:
            return
        name = inst.meta.name
        sample = stats_mod.process_stats(pid)
        if sample is None:
            return
        if sample.rss_mb < pol.mem_limit_mb:
            return
        if not self._burst_ok(name, pol):
            self.log("warn", name, f"内存 {sample.rss_mb:.0f} MB 超限，但重启次数已达上限")
            return
        self._note_burst(name)
        self._spawn_restart(
            inst, pol, f"内存 {sample.rss_mb:.0f} MB 超 {pol.mem_limit_mb} MB", do_backup=True
        )

    # -- 查询 ---------------------------------------------------------
    def status(self) -> dict[str, Any]:
        with self._lock:
            events = [e.as_dict() for e in list(self.events)[-80:]][::-1]
        rows: list[dict[str, Any]] = []
        for name, inst in list(self._instances.items()):
            pol = policy_mod.Policy.from_dict(inst.meta.policy)
            daily = {
                at: datetime.fromtimestamp(self._daily[(name, at)]).isoformat(timespec="minutes")  # type: ignore[index]
                for at in pol.restart_at
                if (name, at) in self._daily
            }
            nxt = self._next_backup.get(name)
            rows.append(
                {
                    "name": name,
                    "running": inst.running,
                    "auto_start": pol.auto_start,
                    "auto_restart": pol.auto_restart,
                    "restart_at": pol.restart_at,
                    # 前端只需要"下一个时间点"，多个档位时取最近的那个；
                    # 每个档位的具体时间在 restart_schedule 里（排查用）
                    "next_restart": min(daily.values()) if daily else None,
                    "restart_schedule": daily,
                    "backup": pol.backup,
                    "backup_every_hours": pol.backup_every_hours,
                    "backup_keep": pol.backup_keep,
                    "next_backup": (
                        datetime.fromtimestamp(nxt).isoformat(timespec="minutes")
                        if nxt not in (None, float("inf"))
                        else None
                    ),
                    "mem_limit_mb": pol.mem_limit_mb,
                    "restart_pending": self._restart_due.get(name) is not None,
                    "busy": name in self._busy,
                }
            )
        return {
            "alive": True,
            "paused": paused(self.settings),
            "started_at": datetime.fromtimestamp(self.started_at).isoformat(timespec="seconds"),
            "uptime_s": int(time.time() - self.started_at),
            "tick_s": self.tick,
            "instances": rows,
            "events": events,
        }

    def backup_all(self, *, reason: str = "手动全部备份") -> list[str]:
        made: list[str] = []
        for inst in list(self._instances.values()):
            pol = policy_mod.Policy.from_dict(inst.meta.policy)
            try:
                path = backup_mod.create(inst, policy=pol, log=self._log_for(inst.meta.name), reason=reason)
                if path:
                    made.append(path.name)
            except Exception as exc:  # noqa: BLE001
                self.log("error", inst.meta.name, f"备份失败：{exc}")
        return made
