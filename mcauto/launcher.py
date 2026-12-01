"""一键开服：把"检查包 → 备 Python → 装依赖 → 装本体 → 备 Java → 起面板 → 开浏览器 → 释放内存"
串成一条有反馈的流水线。

为什么要有这个模块：离线包里 `install-offline.sh/.ps1` 加 `mcauto.cmd` 那套是"给会看命令行的人"
用的，双击党看到的只有一闪而过的窗口。启动器把每一步都变成可上报的状态（``emit(stage, state,
detail)``），上层怎么表现都行——Windows 上是 `mcauto.exe` 的自绘窗口，Linux 上是同一份代码的
ANSI 终端界面（VPS 多半没有桌面，硬塞 GTK 反而装不上）。

两种来源（对应界面上的两个按钮）::

    离线  只用包里的东西：vendor/wheels 装依赖、vendor/jdk 当 Java、vendor/jars 起服务端，
          全程不联网（pip 用 --no-index，jar/JDK 走 vendor.stage 的本地复制）。
    在线  依赖、JDK 走国内镜像拿最新版（CERNET → 清华 → 南大 → 华为 → 官方兜底），
          本体仍用包里的源码装（还没发 PyPI，去 PyPI 找 mcauto 只会 404）。

阶段 id 是稳定的，界面靠它定位哪一行亮起来；改名字只改 ``STAGES`` 里的 label，别改 id。
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from typing import Callable

from . import __version__, vendor
from .config import Settings, load_settings

# (id, 界面上的中文标题)
STAGES: tuple[tuple[str, str], ...] = (
    ("preflight", "检查离线包"),
    ("python", "准备 Python"),
    ("deps", "安装面板依赖"),
    ("core", "安装 mcauto"),
    ("java", "准备 Java"),
    ("panel", "启动面板"),
    ("open", "打开面板"),
    ("trim", "释放内存"),
)

CERNET = "https://mirrors.cernet.edu.cn/pypi/simple/"
CERNET_HOST = "mirrors.cernet.edu.cn"

Emit = Callable[[str, str, str], None]


# --------------------------------------------------------------------------- 上报


def emit_tsv(stage: str, state: str, detail: str) -> None:
    """给 GUI 读的格式：一行三列，制表符分隔。Rust 那边不用写 JSON 解析。"""
    line = "\t".join((stage, state, detail.replace("\t", " ").replace("\n", " ")))
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def emit_json(stage: str, state: str, detail: str) -> None:
    sys.stdout.write(json.dumps({"stage": stage, "state": state, "detail": detail},
                                ensure_ascii=False) + "\n")
    sys.stdout.flush()


def emit_plain(stage: str, state: str, detail: str) -> None:
    mark = {"run": "…", "ok": "✓", "fail": "✗", "skip": "·"}.get(state, " ")
    sys.stdout.write(f"  {mark} {stage:<10} {detail}\n")
    sys.stdout.flush()


# --------------------------------------------------------------------------- 小工具


def _rss_mb() -> float:
    """当前进程常驻内存（MB）。Windows 读 psapi，Linux 读 /proc/self/statm。"""
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class COUNT(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t),
                            ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t),
                            ("PeakPagefileUsage", ctypes.c_size_t)]

            c = COUNT()
            c.cb = ctypes.sizeof(c)
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            psapi = ctypes.WinDLL("psapi", use_last_error=True)
            if psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb):
                return c.WorkingSetSize / 1048576
        else:
            with open("/proc/self/statm", encoding="ascii") as fh:
                pages = int(fh.read().split()[1])
            return pages * os.sysconf("SC_PAGE_SIZE") / 1048576
    except Exception:  # 读不到就算了，界面少一行数字不影响开服
        pass
    return 0.0


def _trim_self() -> float:
    """把本进程的工作集还给系统，返回释放了多少 MB。

    Windows 用 ``EmptyWorkingSet``；Linux 用 glibc 的 ``malloc_trim``（musl 上没有就跳过）。
    这只是"启动器自己不占着内存"，被启动的面板/服务端在另一个进程里，互不影响。
    """
    before = _rss_mb()
    try:
        import ctypes

        if os.name == "nt":
            psapi = ctypes.WinDLL("psapi", use_last_error=True)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            psapi.EmptyWorkingSet(kernel32.GetCurrentProcess())
        else:
            libc = ctypes.CDLL("libc.so.6")
            libc.malloc_trim(0)
    except Exception:
        pass
    after = _rss_mb()
    return max(0.0, before - after)


def _panel_already_up(port: int) -> bool:
    """端口上是不是已经有一个 mcauto 面板在跑（那就别再起第二个）。"""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/system", timeout=1.2) as resp:
            if resp.status != 200:
                return False
            body = json.loads(resp.read(65536).decode("utf-8", "replace"))
            # /api/system 的键是 cpu_count（不是 cpu），认错了会把"面板已起来"判成失败
            return isinstance(body, dict) and "cpu_count" in body and "mem_total_mb" in body
    except (urllib.error.URLError, OSError, ValueError):
        return False


def _wait_panel(port: int, timeout: float = 90.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _panel_already_up(port):
            return True
        time.sleep(0.5)
    return False


def _pip(py: Path, args: list[str]) -> tuple[int, str]:
    cmd = [str(py), "-m", "pip", *args, "--disable-pip-version-check", "--no-input"]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode, out.strip()


def _tail(text: str, lines: int = 2) -> str:
    keep = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return " / ".join(keep[-lines:])[:200]


# --------------------------------------------------------------------------- 各阶段


def _stage_preflight(emit: Emit, mode: str) -> tuple[bool, Path | None]:
    emit("preflight", "run", "找离线包…")
    root = vendor.root()
    if root is None:
        if mode == "offline":
            emit("preflight", "fail", "没找到 vendor 目录，离线模式装不了")
            return False, None
        emit("preflight", "ok", "没有 vendor 目录，全部走镜像")
        return True, None
    jars = len(list((root / "jars").glob("*.jar"))) if (root / "jars").is_dir() else 0
    wheels = vendor.wheel_count()
    jdks = len(vendor.jdk_dirs())
    emit("preflight", "ok", f"{root.name} · jar {jars} · 轮子 {wheels} · JDK {jdks}")
    if mode == "offline" and wheels == 0:
        emit("preflight", "fail", "离线包里没有 wheels，建议改用在线模式")
        return False, None
    return True, root


def _stage_python(emit: Emit) -> bool:
    emit("python", "run", "检查解释器…")
    ver = f"{sys.version_info[0]}.{sys.version_info[1]}.{sys.version_info[2]}"
    if sys.version_info < (3, 10):
        emit("python", "fail", f"{ver} 太旧，需要 3.10+")
        return False
    kind = "包内自带" if "vendor" in sys.executable.replace("\\", "/") else "系统"
    emit("python", "ok", f"{ver}（{kind}）{Path(sys.executable).name}")
    return True


def _stage_deps(emit: Emit, mode: str, root: Path | None, py: Path) -> bool:
    emit("deps", "run", "安装 fastapi / uvicorn / certifi…")
    if mode == "offline":
        wheels = root / "wheels" if root else None
        if not wheels or not wheels.is_dir():
            emit("deps", "fail", "离线模式但没有 wheels 目录")
            return False
        code, out = _pip(py, ["install", "--no-index", "--find-links", str(wheels),
                              "--upgrade", "fastapi", "uvicorn", "certifi"])
        if code == 0:
            emit("deps", "ok", "用包里的轮子装好了，全程没联网")
            return True
        emit("deps", "fail", _tail(out))
        return False
    code, out = _pip(py, ["install", "--index-url", CERNET, "--trusted-host", CERNET_HOST,
                          "--upgrade", "fastapi", "uvicorn", "certifi"])
    if code == 0:
        emit("deps", "ok", "从 CERNET 镜像拿到最新版")
        return True
    emit("deps", "fail", _tail(out))
    return False


def _pack_root(root: Path | None) -> Path | None:
    """vendor/ 的上一级才是带 pyproject.toml 的包根。

    preflight 返回的是 vendor 目录（wheels/jars 都在它下面），但 `pip install <路径>`
    要的是包根——拿 vendor 去装会报 "Neither 'setup.py' nor 'pyproject.toml' found"。
    """
    if root is None:
        return None
    for cand in (root.parent, root):
        if (cand / "pyproject.toml").is_file():
            return cand
    return None


def _stage_core(emit: Emit, mode: str, root: Path | None, py: Path) -> bool:
    emit("core", "run", "安装 mcauto…")
    try:
        from importlib.metadata import version as dist_version

        have = dist_version("mcauto")
    except Exception:
        have = ""
    if have == __version__:
        emit("core", "skip", f"已经是 {have}，跳过")
        return True
    src = _pack_root(root)
    target = str(src) if src else "."
    code, out = _pip(py, ["install", "--no-deps", "--no-build-isolation", "--upgrade", target])
    if code != 0 and root is not None and (root / "wheels").is_dir():
        # 兜底那一档故意留着构建隔离：有些发行版的 python3 没装 setuptools，
        # 带 --no-build-isolation 会报 Cannot import 'setuptools.build_meta'。
        # 隔离构建 + --find-links 会用包里那个 setuptools 轮子，仍然不联网。
        code, out = _pip(py, ["install", "--no-index", "--find-links", str(root / "wheels"),
                              "--no-deps", "--upgrade", target])
    if code == 0:
        emit("core", "ok", f"装好 {__version__}")
        return True
    emit("core", "fail", _tail(out))
    return False


def _stage_java(emit: Emit, mode: str, settings: Settings) -> bool:
    from . import gpu, java

    emit("java", "run", "找 Java 21…")
    exe, major = java.find_java(settings, 21, exact=True)
    if exe is not None:
        emit("java", "ok", f"Java {major} · {exe.parent.parent.name if exe.parent.name == 'bin' else exe}")
        return True
    if mode == "offline":
        emit("java", "ok", "包里没有 JDK，先用面板装（服务端启动时再找）")
        return True
    emit("java", "run", "包内没有，去镜像下 Temurin 21…")
    try:
        got = java.install_jdk(settings, 21, log=lambda m: emit("java", "run", str(m)[:120]))
    except Exception as exc:  # 下载失败不该挡住面板
        emit("java", "ok", f"下载失败（{type(exc).__name__}），先用面板跑，稍后再装")
        return True
    emit("java", "ok", f"下好了 {got}")
    return True


def _stage_panel(emit: Emit, port: int, root: Path | None) -> tuple[bool, bool]:
    """起面板。返回 (成功?, 是不是复用了已有面板)。"""
    if _panel_already_up(port):
        emit("panel", "ok", f"{port} 端口上已经有一个面板，直接用它")
        return True, True
    emit("panel", "run", f"在 {port} 端口起面板…")
    env = dict(os.environ)
    if root is not None:
        env["MCAUTO_VENDOR"] = str(root)
    env.setdefault("PYTHONUTF8", "1")
    cwd = _pack_root(root) or root
    kw: dict = {"env": env, "cwd": str(cwd) if cwd else None,
                "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os.name == "nt":
        # CREATE_NO_WINDOW：子进程有自己的隐藏控制台，启动器退出后它还能活着
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    else:
        kw["start_new_session"] = True
    subprocess.Popen([sys.executable, "-m", "mcauto.cli", "web", "--port", str(port)], **kw)
    if _wait_panel(port):
        emit("panel", "ok", f"http://127.0.0.1:{port}/ 已就绪")
        return True, False
    emit("panel", "fail", "等了 90 秒面板还没起来，换个端口或用 mcauto.cmd web 看报错")
    return False, False


def _stage_open(emit: Emit, port: int, browser: bool) -> None:
    url = f"http://127.0.0.1:{port}/"
    if not browser:
        emit("open", "skip", f"按参数没有开浏览器，地址 {url}")
        return
    emit("open", "run", "叫浏览器…")
    try:
        ok = webbrowser.open(url)
    except Exception:
        ok = False
    emit("open", "ok" if ok else "skip", url if ok else f"没找到浏览器，手动打开 {url}")


def _stage_trim(emit: Emit) -> None:
    emit("trim", "run", "把启动器自己的内存还给系统…")
    before = _rss_mb()
    freed = _trim_self()
    if freed >= 0.1:
        emit("trim", "ok", f"释放 {freed:.1f} MB（面板在别的进程里，不受影响）")
    else:
        emit("trim", "ok", f"启动器本身只占 {before:.0f} MB，工作集已还给系统")


# --------------------------------------------------------------------------- 主流程


def _pack_temp(root: pathlib.Path) -> pathlib.Path:
    """给 pip 一个包内临时目录。

    VPS 的 /tmp 常常只有几百 MB（有的直接挂成 tmpfs 一半内存），
    而 Windows 上 %TEMP% 也可能不可写 —— 那种情况下 pip 会报
    `No usable temporary directory found`，跟真正的原因（磁盘/权限）差得很远。
    """
    for cand in (root / ".mc-tmp", root.parent / ".mc-tmp"):
        try:
            cand.mkdir(parents=True, exist_ok=True)
            probe = cand / ".probe"
            probe.write_text("x", encoding="utf-8")
            probe.unlink()
        except OSError:
            continue
        return cand
    return pathlib.Path(tempfile.gettempdir())


def run(mode: str = "offline", *, port: int = 8413, emit: Emit = emit_plain,
        browser: bool = True, settings: Settings | None = None) -> int:
    """跑一遍流水线，返回退出码（0 = 面板就绪）。"""
    _tmp = _pack_temp(pathlib.Path(__file__).resolve().parent.parent)
    os.environ.setdefault("TMPDIR", str(_tmp))
    os.environ.setdefault("TMP", str(_tmp))
    os.environ.setdefault("TEMP", str(_tmp))
    mode = "offline" if mode not in ("offline", "online") else mode
    settings = settings or load_settings()
    # 窗口模式靠 D3D12 / Vulkan，没显卡时连第一帧都画不出来 —— 提前认输，换成网页。
    if mode in ("auto", "window"):
        _gpu = gpu.detect()
        if _gpu.get("ok"):
            emit("gpu", "ok", gpu.describe(_gpu))
        else:
            emit("gpu", "warn", gpu.describe(_gpu))
            if mode == "window":
                emit("plan", "warn", f"没有 GPU 渲染能力，改用网页模式（{_gpu.get('reason') or '未知原因'}）")
            mode = "web"
    emit("plan", "ok", f"{'离线（包内）' if mode == 'offline' else '在线（镜像最新）'} · 端口 {port}")
    py = Path(sys.executable)

    ok, root = _stage_preflight(emit, mode)
    if not ok:
        return 1
    if not _stage_python(emit):
        return 1
    if not _stage_deps(emit, mode, root, py):
        return 1
    if not _stage_core(emit, mode, root, py):
        return 1
    if not _stage_java(emit, mode, settings):
        return 1
    ok, _reused = _stage_panel(emit, port, root)
    if not ok:
        return 1
    _stage_open(emit, port, browser)
    _stage_trim(emit)
    emit("done", "ok", f"面板已就绪 http://127.0.0.1:{port}/")
    return 0


# --------------------------------------------------------------------------- 终端界面


def _ansi(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m"


def tui(port: int, mode: str | None = None, browser: bool = True) -> int:
    """Linux/VPS 上的终端界面：没有桌面也能选离线/在线，并看到每一步。

    非 TTY（比如 ssh 里直接管道进来）时退化成纯文本，不吐转义序列。
    """
    interactive = sys.stdin.isatty() and sys.stdout.isatty()
    if mode is None and not interactive:
        mode = "offline"

    if interactive and mode is None:
        choice = 0
        options = ("离线（用包里的东西，不联网）", "在线（走镜像下最新版）")
        while True:
            sys.stdout.write("\033[2J\033[H")
            sys.stdout.write("\n  " + _ansi("mcauto", "38;5;141;1") + "  "
                             + _ansi("一键开服", "38;5;245") + f"   v{__version__}\n\n")
            for i, text in enumerate(options):
                mark = _ansi("▸", "38;5;45;1") if i == choice else " "
                label = _ansi(text, "38;5;255;1" if i == choice else "38;5;245")
                sys.stdout.write(f"   {mark} {label}\n")
            sys.stdout.write("\n   " + _ansi("↑↓ 选择 · Enter 开始 · q 退出", "38;5;240") + "\n")
            sys.stdout.flush()
            key = _read_key()
            if key in ("q", "\x03"):
                return 0
            # 60% 键盘没有方向键：数字键直接选（1 离线 / 2 在线），j/k 也能用。
            if key in ("1", "2"):
                choice = int(key) - 1
                mode = "offline" if choice == 0 else "online"
                break
            if key in ("up", "k"):
                choice = (choice - 1) % len(options)
            elif key in ("down", "j"):
                choice = (choice + 1) % len(options)
            elif key in ("enter", "\r", "\n"):
                mode = "offline" if choice == 0 else "online"
                break
        sys.stdout.write("\033[2J\033[H\n")

    sys.stdout.write(f"  mcauto 一键开服  v{__version__}  ·  {'离线' if mode == 'offline' else '在线'}\n\n")
    rc = run(mode, port=port, emit=lambda s, st, d: _emit_tui(s, st, d), browser=browser)
    sys.stdout.write("\n")
    return rc


def _emit_tui(stage: str, state: str, detail: str) -> None:
    label = dict(STAGES).get(stage, stage)
    colour = {"run": "38;5;45", "ok": "38;5;48", "fail": "38;5;203", "skip": "38;5;245"}.get(state, "38;5;250")
    mark = {"run": "◐", "ok": "✓", "fail": "✗", "skip": "·"}.get(state, " ")
    sys.stdout.write(f"   {_ansi(mark, colour + ';1')} {label:<12} {_ansi(detail, '38;5;245')}\n")
    sys.stdout.flush()


def _read_key() -> str:
    """读一个键。Windows 用 msvcrt，POSIX 用 termios 原始模式。"""
    if os.name == "nt":
        import msvcrt

        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):
            return {"H": "up", "P": "down"}.get(msvcrt.getwch(), "")
        return {"\r": "enter", "q": "q", "\x03": "\x03"}.get(ch, ch)
    import termios
    import tty

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        ch = sys.stdin.read(1)
        if ch == "\x1b":
            rest = sys.stdin.read(2)
            return {"[A": "up", "[B": "down"}.get(rest, "")
        return {"\r": "enter", "\n": "enter"}.get(ch, ch)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


# --------------------------------------------------------------------------- 体检


def check(*, port: int = 8413, settings: Settings | None = None) -> int:
    """只体检，不开服：跑到「Java 备好」就停，不起面板、不开浏览器。

    单文件启动器菜单里的「4) 检测环境」走这里。以前是把 ``--menu`` 传给
    argparse，而它根本没有这个参数——直接报 usage 退出去，看着像"检测失败"。
    现在 ``--check`` / ``--menu`` 是同一个东西，两个都认。
    """
    settings = settings or load_settings()
    mode = "offline"  # 单文件里跑，包一定在本地
    py = Path(sys.executable)
    print(f"  mcauto 一键开服 v{__version__} · 环境检测（不会启动服务器）\n")

    fails: list[str] = []
    ok, root = _stage_preflight(emit_plain, mode)
    if not ok:
        fails.append("离线包")

    if _stage_python(emit_plain):
        # 依赖/核心/Java 都要用解释器和包路径，前面挂了就没必要再往下试
        if _stage_deps(emit_plain, mode, root, py):
            if _stage_core(emit_plain, mode, root, py):
                if not _stage_java(emit_plain, mode, settings):
                    fails.append("Java")
            else:
                fails.append("核心文件")
        else:
            fails.append("Python 依赖")
    else:
        fails.append("Python")

    busy = _panel_already_up(port)
    emit_plain("panel", "ok" if busy else "skip",
               f"端口 {port} " + ("已经有一个面板在跑" if busy else "空着，可以直接开服"))

    print()
    if fails:
        print(f"  结论：{len(fails)} 项没通过（{'、'.join(fails)}）。上面的 ✗ 那几行就是原因。")
        print("  多半是包没解压全，或者系统缺 python3-venv。重跑一次单文件可以修掉前者。")
        return 1
    print("  结论：一切正常，可以开服。回到菜单选 1/2/3 就行。")
    return 0


# --------------------------------------------------------------------------- 入口


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="mcauto.launcher", add_help=True,
                                 description="一键开服：装依赖、备 Java、起面板、开浏览器、释放内存")
    ap.add_argument("--mode", choices=("offline", "online"), default=None,
                    help="离线=只用包里的东西；在线=走镜像拿最新版")
    ap.add_argument("--port", type=int, default=None, help="面板端口（默认 8413）")
    ap.add_argument("--format", choices=("tsv", "json", "plain"), default="plain",
                    help="上报格式：GUI 读 tsv，脚本读 json")
    ap.add_argument("--no-browser", action="store_true", help="不要自动开浏览器")
    ap.add_argument("--tui", action="store_true", help="终端界面（Linux/VPS 用）")
    # --menu 是 Windows 单文件菜单「4) 只检测环境」传过来的老名字，保留成别名，
    # 不然那个已经发出去的 exe 点 4 只会看到 argparse 的 usage。
    ap.add_argument("--check", "--menu", dest="check", action="store_true",
                    help="只检测环境，不启动（菜单里的「4) 检测」）")
    args = ap.parse_args(argv)

    settings = load_settings()
    port = args.port or settings.web_port or 8413
    browser = not args.no_browser

    if args.check:
        return check(port=port, settings=settings)
    if args.tui:
        return tui(port, args.mode, browser)

    emitter = {"tsv": emit_tsv, "json": emit_json, "plain": emit_plain}[args.format]
    if args.mode is None:
        emitter("plan", "fail", "没有选择来源：--mode offline|online")
        return 2
    return run(args.mode, port=port, emit=emitter, browser=browser, settings=settings)


if __name__ == "__main__":
    raise SystemExit(main())
