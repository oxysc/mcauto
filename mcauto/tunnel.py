"""公网可达性：先判断"这台机器是不是云服务器"，再决定怎么让玩家连进来。

## 为什么先要判断机器类型

同一套界面在两种场景下该给的建议完全相反：

- **云服务器**（有公网 IP）：**不需要穿透**。只要把服务端绑到 ``0.0.0.0``、在安全组/防火墙
  放行 25565，玩家就能直连。这时候再去装 frp/ngrok 是纯添乱——多一层中转，延迟还更高。
- **自己电脑**（NAT 后面）：默认**谁也连不进来**。要么在路由器上做端口映射（要有公网 IP），
  要么用穿透。而穿透方案之间差别很大：要不要自己有服务器、要不要玩家也装东西、
  免费额度够不够，这些必须写清楚，不能一句"支持内网穿透"糊过去。

所以本模块的第一件事是 `detect()`：拿 DMI/主板型号、CPU 数、开机时长、是否有桌面会话
这几个信号投票，给出 ``mode = "cloud" | "desktop"`` 和**判断依据**（依据要显示给用户看，
让他自己能否决——猜错了得有办法改）。

## 每个方案都写清楚代价

``PROVIDERS`` 里的每条都带 ``needs``（要不要 token / 要不要自己的服务器 / 玩家要不要装东西）
和 ``why``。不做"一键穿透"的假承诺：**穿透服务都要账号**，我们能自动做的是下载客户端、
生成配置、起进程、把分到的地址读出来——账号和 token 那一步必须人来。

## 进程管理

穿透客户端是长期进程，所以按实例记 ``<实例>/tunnel.json``：provider、pid、地址、启动时间。
``stop()`` 按 pid 杀（Windows 用 ``taskkill /F /T``，连带子进程）。日志落
``<实例>/logs/tunnel.log``，地址解析就从日志里正则抓——不同客户端的输出格式不一样，
``_ADDR_PATTERNS`` 按 provider 分别写。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import http
from .config import docs_mode

IS_WINDOWS = os.name == "nt"
TUNNEL_META = "tunnel.json"
LOG_NAME = "logs/tunnel.log"


def _docs() -> bool:
    """文档模式（见 config.docs_mode）：截图时别把真实网段/公网 IP 带出去。"""
    return docs_mode()


# 各种客户端把"分给你的地址"打在日志里的样子
_ADDR_PATTERNS: dict[str, list[str]] = {
    "ngrok": [r"tcp://([\w.-]+:\d+)"],
    "playit": [r"(?:address|addr)[: ]+([\w.-]+:\d+)", r"([\w-]+\.playit\.gg:\d+)"],
    "frp": [r"start proxy success", r"remote[_ ]port[^0-9]*(\d+)"],
    "cloudflared": [r"Registered tunnel connection", r"([\w-]+\.cfargotunnel\.com)"],
    "tailscale": [r"(\d+\.\d+\.\d+\.\d+)"],
}


@dataclass
class Provider:
    """一个穿透方案的全部事实：能不能自动做、要人做什么、代价是什么。"""

    id: str
    name: str
    why: str
    needs: list[str] = field(default_factory=list)
    free: str = ""
    latency: str = ""
    players_install: str = ""
    download: str = ""
    # 能不能由 mcauto 下载客户端并起进程
    auto: bool = True
    # 需要用户填哪些字段（前端照这个出表单）
    fields: list[dict[str, str]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "why": self.why,
            "needs": self.needs,
            "free": self.free,
            "latency": self.latency,
            "players_install": self.players_install,
            "download": self.download,
            "auto": self.auto,
            "fields": self.fields,
        }


PROVIDERS: dict[str, Provider] = {
    "direct": Provider(
        id="direct",
        name="直接公网直连",
        why="机器已经有公网 IP（云服务器/家里有公网 IP + 端口映射）。最快、延迟最低，不经过任何中转。",
        needs=["云服务器：安全组放行 25565", "自己电脑：路由器做 25565 端口映射"],
        free="免费（云服务器本身的流量照算）",
        latency="最低（玩家直连你）",
        players_install="不用装任何东西",
        auto=False,
        fields=[],
    ),
    "playit": Provider(
        id="playit",
        name="playit.gg",
        why="专门给游戏联机做的免费穿透，不用自己有服务器，客户端的地址是固定域名，朋友加进服务器列表就能玩。",
        needs=["在 playit.gg 注册（免费）", "把 Dashboard 里的 secret key 贴进来"],
        free="免费档够小服（带宽/并发有限，人多会限制）",
        latency="绕一跳（取决于离你最近的节点）",
        players_install="不用装任何东西（直接连 xxx.playit.gg:端口）",
        download="https://github.com/playit-cloud/playit-agent",
        auto=True,
        fields=[
            {"key": "secret", "label": "Secret key", "hint": "playit.gg → Agent → Secret key（一串很长的 base64）", "secret": "1"},
        ],
    ),
    "frp": Provider(
        id="frp",
        name="frp（自己的云服务器当中转）",
        why="你手上如果已经有一台云服务器，frp 最划算：流量走自己的机器、地址自己定、不限速。",
        needs=["一台有公网 IP 的服务器（跑 frps）", "填服务器地址 + 一个自定义 token"],
        free="免费（用你自己的服务器带宽）",
        latency="绕一跳（你 → 你的服务器 → 玩家）",
        players_install="不用装任何东西（连 你的服务器IP:端口）",
        download="https://github.com/fatedier/frp",
        auto=True,
        fields=[
            {"key": "server", "label": "服务器地址", "hint": "跑 frps 那台机器的公网 IP 或域名"},
            {"key": "server_port", "label": "frps 端口", "hint": "默认 7000"},
            {"key": "token", "label": "认证 token", "hint": "自己定一个，frps 和 frpc 两边填一样的", "secret": "1"},
            {"key": "remote_port", "label": "对外端口", "hint": "玩家连的那个端口，默认跟本地一样"},
        ],
    ),
    "ngrok": Provider(
        id="ngrok",
        name="ngrok",
        why="一条命令就能通，配置文件都不用，适合临时开一下给朋友进。",
        needs=["在 ngrok.com 注册（免费）", "把 Authtoken 贴进来"],
        free="免费档：1 个在线隧道、地址每次重启都会变",
        latency="绕一跳",
        players_install="不用装任何东西",
        download="https://bin.equinox.io/c/bNyj1mQVY4c/ngrok-v3-stable-windows-amd64.zip",
        auto=True,
        fields=[
            {"key": "authtoken", "label": "Authtoken", "hint": "ngrok Dashboard → Your Authtoken", "secret": "1"},
        ],
    ),
    "cloudflared": Provider(
        id="cloudflared",
        name="Cloudflare Tunnel",
        why="如果你的域名托管在 Cloudflare，可以用它做 TCP 隧道，稳定性不错。",
        needs=["Cloudflare 账号 + 一个域名", "创建 tunnel 并拿到 token"],
        free="免费（Cloudflare 不额外收费）",
        latency="绕 Cloudflare 边缘节点",
        players_install="**要装 cloudflared**（玩家侧执行 cloudflared access tcp …），只适合自己也懂技术的朋友",
        download="https://github.com/cloudflare/cloudflared",
        auto=True,
        fields=[
            {"key": "token", "label": "Tunnel token", "hint": "Cloudflare Zero Trust → Tunnels → 复制 token", "secret": "1"},
        ],
    ),
    "tailscale": Provider(
        id="tailscale",
        name="Tailscale（组私有网络）",
        why="不穿透到公网，而是把你们几台机器拉进同一个虚拟局域网。最安全、不怕被扫端口。",
        needs=["所有人装 Tailscale 并加入同一个 tailnet", "（或开 Funnel 才能给非 tailnet 的人）"],
        free="免费档 100 台设备",
        latency="P2P 直连成功时几乎无感，打洞失败才走中继",
        players_install="**要装 Tailscale 并登同一个账号组**",
        download="https://tailscale.com/download",
        auto=False,
        fields=[],
    ),
    "lan": Provider(
        id="lan",
        name="只开内网",
        why="只给同一个路由器下的人玩（宿舍、家里）。不做穿透，最省事也最安全。",
        needs=[],
        free="免费",
        latency="局域网延迟",
        players_install="不用装，连你的内网 IP 就行",
        auto=False,
        fields=[],
    ),
}


# --------------------------------------------------------------------------- 检测

def _windows_model() -> str:
    """主板/整机型号。云厂商的虚拟机会露出 KVM / VMware / Virtual Machine 这类字样。"""
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-CimInstance Win32_ComputerSystem).Model"],
            capture_output=True, text=True, timeout=8, **({"encoding": "utf-8", "errors": "replace"} if sys.version_info >= (3, 6) else {}),
        )
        return (out.stdout or "").strip()
    except Exception:  # noqa: BLE001 - 探测失败不该影响开服
        return ""


def _linux_dmi() -> str:
    for name in ("product_name", "sys_vendor", "board_vendor"):
        try:
            text = Path(f"/sys/class/dmi/id/{name}").read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            continue
        if text:
            return text
    return ""


_VIRTUAL_HINTS = (
    "kvm", "vmware", "virtualbox", "virtual machine", "qemu", "xen", "bochs",
    "openstack", "amazon ec2", "alibaba", "tencent", "huawei cloud", "google compute",
    "microsoft corporation virtual", "parallels", "hyper-v",
)


def _uptime_days() -> float:
    if IS_WINDOWS:
        try:
            import ctypes

            ticks = ctypes.windll.kernel32.GetTickCount64()
            return ticks / 1000 / 86400
        except Exception:  # noqa: BLE001
            return 0.0
    try:
        return float(Path("/proc/uptime").read_text().split()[0]) / 86400
    except OSError:
        return 0.0


def lan_ip() -> str:
    """本机对内网地址。文档模式下给一个中性值，避免截出真实网段。"""
    if _docs():
        # 192.0.2.0/24 是 RFC 5737 的 TEST-NET-1，专门留给文档/示例用。
        # 早先这里给的是 192.168.1.10——看着像真的家用网段，读者分不清是不是作者的地址。
        return "192.0.2.10"
    """拿本机内网地址。连一个不存在的地址不会真发包，但内核会把出口地址填好。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def public_ip() -> str:
    """出口公网地址（拿不到返回空串）。文档模式不探测——家里 IP 不该出现在截图里。"""
    if _docs():
        # 203.0.113.0/24 是 RFC 5737 专门留给文档示例的地址段，用它比编一个真实段更规矩
        return "203.0.113.7"
    """查本机公网地址。优先 IPv4：端口映射/穿透讲的基本都是 v4，v6 直连是另一码事。

    串几个备用站点——`api.ipify.org` 在国内网络下经常被掐（实测 WinError 10054）。
    """
    pending_v6 = ""
    for url in ("https://v4.ident.me", "https://api.ipify.org", "https://icanhazip.com"):
        try:
            raw = http.get_bytes(url, timeout=6, retries=1).decode("ascii", "ignore").strip()
        except Exception:  # noqa: BLE001 - 拿不到公网 IP 不该影响开服
            continue
        if re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", raw):
            return raw
        if raw and ":" in raw and not pending_v6:
            pending_v6 = raw
    return pending_v6


def detect(*, probe_public: bool = True) -> dict[str, Any]:
    """判断这台机器是云服务器还是自己电脑，并把依据列出来。"""
    docs = _docs()
    # 文档模式下型号、主机名都要换掉：截图上"主机名 XT-xxxx + 主板型号"这两项凑起来
    # 足够定位到具体某一台机器，跟功能演示毫无关系。
    model = "台式机主板（文档模式已隐去型号）" if docs else (
        _windows_model() if IS_WINDOWS else _linux_dmi())
    low = model.lower()
    hits = [h for h in _VIRTUAL_HINTS if h in low]
    up = _uptime_days()
    cores = os.cpu_count() or 1

    reasons: list[str] = []
    if hits:
        reasons.append(f"主板/整机型号是 {model!r}，带虚拟化特征（{', '.join(hits)}）→ 像云服务器")
    elif model:
        reasons.append(f"主板/整机型号是 {model!r}，不像虚拟机镜像 → 像自己电脑")
    else:
        reasons.append("读不到主板型号，只能按其它信号猜")

    if up >= 7:
        reasons.append(f"已连续开机 {up:.1f} 天 → 像长期运行的服务器")
    if cores >= 8 and IS_WINDOWS:
        reasons.append(f"{cores} 个逻辑核（云服务器常见 2/4 核，家用机常见 8 核以上）")

    score = (2 if hits else 0) + (1 if up >= 7 else 0) - (1 if cores >= 8 and IS_WINDOWS else 0)
    mode = "cloud" if score >= 2 else "desktop"
    confidence = "high" if abs(score) >= 2 else "low"

    return {
        "mode": mode,
        "confidence": confidence,
        "reasons": reasons,
        "model": model,
        "cpu_count": cores,
        "uptime_days": round(up, 2),
        "lan_ip": lan_ip(),
        "public_ip": public_ip() if probe_public else "",
        "hostname": "demo-server" if docs else socket.gethostname(),
        "os": f"{os.name} {sys.platform}",
    }


# --------------------------------------------------------------------------- 二进制

def bin_dir(settings) -> Path:
    return settings.data_dir / "bin"


def _gh_latest_asset(repo: str, must: tuple[str, ...], nice: tuple[str, ...] = ()) -> str:
    """从 GitHub 最新 release 里挑一个下载地址。挑不到就抛错，不猜 URL。"""
    meta = http.get_json(f"https://api.github.com/repos/{repo}/releases/latest")
    assets = meta.get("assets") or []
    scored: list[tuple[int, str]] = []
    for a in assets:
        name = (a.get("name") or "").lower()
        if not all(m in name for m in must):
            continue
        bonus = sum(1 for n in nice if n in name)
        scored.append((bonus, a.get("browser_download_url") or ""))
    scored.sort(key=lambda x: -x[0])
    for _, url in scored:
        if url:
            return url
    raise RuntimeError(f"{repo} 的最新版本里没有找到合适的下载文件（需要包含 {', '.join(must)}）")


def _platform_asset() -> tuple[tuple[str, ...], tuple[str, ...]]:
    if IS_WINDOWS:
        return ("windows", "amd64"), ("x86_64", "amd64")
    return ("linux", "amd64"), ("x86_64", "amd64")


def _extract(archive: Path, dest: Path) -> Path | None:
    """zip / tar.gz 解到 dest，返回里面最大的可执行文件。"""
    import tarfile
    import zipfile

    dest.mkdir(parents=True, exist_ok=True)
    if archive.suffix.lower() == ".zip":
        with zipfile.ZipFile(archive) as zf:
            for member in zf.namelist():
                if member.endswith("/"):
                    continue
                target = dest / Path(member).name
                with zf.open(member) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
    elif archive.name.lower().endswith((".tar.gz", ".tgz")):
        with tarfile.open(archive) as tf:
            for member in tf.getmembers():
                if not member.isfile():
                    continue
                f = tf.extractfile(member)
                if not f:
                    continue
                target = dest / Path(member.name).name
                with f, open(target, "wb") as out:
                    shutil.copyfileobj(f, out)
    else:
        return archive
    cands = [p for p in dest.iterdir() if p.is_file() and p.suffix.lower() not in (".txt", ".md", ".json", ".yml", ".yaml")]
    if not cands:
        return None
    return max(cands, key=lambda p: p.stat().st_size)


def install(provider: str, settings, *, log=print) -> Path:
    """下载并放置客户端二进制，返回可执行文件路径。已存在就直接用。"""
    meta = PROVIDERS.get(provider)
    if not meta or not meta.auto:
        raise RuntimeError(f"{provider} 不需要（或无法）由 mcauto 安装")
    out = bin_dir(settings) / provider
    exist = [p for p in out.glob("*") if p.is_file() and (p.suffix.lower() in (".exe", "") or os.access(p, os.X_OK))] if out.exists() else []
    if exist:
        return max(exist, key=lambda p: p.stat().st_size)

    dest = out
    dest.mkdir(parents=True, exist_ok=True)
    if provider == "ngrok":
        url = meta.download
    elif provider == "playit":
        must, nice = _platform_asset()
        url = _gh_latest_asset("playit-cloud/playit-agent", must, nice)
    elif provider == "frp":
        must, nice = _platform_asset()
        url = _gh_latest_asset("fatedier/frp", must, nice)
    elif provider == "cloudflared":
        must, nice = _platform_asset()
        url = _gh_latest_asset("cloudflare/cloudflared", must + ("cloudflared",), nice)
    else:
        raise RuntimeError(f"没有 {provider} 的下载地址")

    log(f"下载 {meta.name} 客户端…")
    suffix = ".zip" if url.lower().endswith(".zip") else (".tar.gz" if url.lower().endswith((".tar.gz", ".tgz")) else Path(url).suffix)
    archive = dest / f"pkg{suffix or '.bin'}"
    http.download(url, archive)
    exe = _extract(archive, dest)
    if exe is None:
        raise RuntimeError("下载包里没找到可执行文件")
    try:
        archive.unlink()
    except OSError:
        pass
    if not IS_WINDOWS and exe.suffix != ".exe":
        exe.chmod(0o755)
    if IS_WINDOWS and exe.suffix.lower() != ".exe":
        renamed = exe.with_suffix(".exe")
        exe.replace(renamed)
        exe = renamed
    log(f"装好了：{exe.name}")
    return exe


# --------------------------------------------------------------------------- 配置

def _config_path(inst, provider: str) -> Path:
    return Path(inst.path) / f"tunnel-{provider}" / ("tunnel.yml" if provider == "cloudflared" else f"{provider}.toml")


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _port_of(inst) -> int:
    return int(getattr(inst.meta, "port", 25565) or 25565)


def build_command(inst, provider: str, cfg: dict[str, str], exe: Path) -> tuple[list[str], Path | None]:
    """按方案生成启动命令 + 必要时的配置文件。返回 (argv, config_path)。"""
    port = _port_of(inst)
    base = Path(inst.path) / f"tunnel-{provider}"
    work = base
    work.mkdir(parents=True, exist_ok=True)

    if provider == "ngrok":
        argv = [str(exe), "tcp", str(port), "--log", "stdout", "--log-format", "logfmt"]
        if cfg.get("authtoken"):
            argv += ["--authtoken", cfg["authtoken"]]
        return argv, None

    if provider == "playit":
        # agent 从工作目录读 playit.toml；cwd 已设成 tunnel-playit，所以不用传路径
        _write(work / "playit.toml", f'secret_key = "{cfg.get("secret", "")}"\n')
        return [str(exe)], work / "playit.toml"

    if provider == "frp":
        remote = cfg.get("remote_port") or str(port)
        text = (
            f'serverAddr = "{cfg.get("server", "")}"\n'
            f'serverPort = {int(cfg.get("server_port") or 7000)}\n'
            'auth.method = "token"\n'
            f'auth.token = "{cfg.get("token", "")}"\n'
            "\n"
            "[[proxies]]\n"
            f'name = "mcauto-{Path(inst.path).name}"\n'
            'type = "tcp"\n'
            'localIP = "127.0.0.1"\n'
            f"localPort = {port}\n"
            f"remotePort = {int(remote)}\n"
        )
        cfg_file = _write(work / "frpc.toml", text)
        return [str(exe), "-c", str(cfg_file)], cfg_file

    if provider == "cloudflared":
        text = (
            f"tunnel: {cfg.get('tunnel_id', '')}\n"
            f"credentials-file: {cfg.get('credentials', '')}\n"
            "ingress:\n"
            f"  - service: tcp://127.0.0.1:{port}\n"
            "  - service: http_status:404\n"
        )
        cfg_file = _write(work / "tunnel.yml", text)
        argv = [str(exe), "tunnel", "--config", str(cfg_file), "run"]
        if cfg.get("token"):
            argv = [str(exe), "tunnel", "run", "--token", cfg["token"]]
        return argv, cfg_file

    raise RuntimeError(f"{provider} 没有可自动生成的启动命令")


def frps_config(port: int = 7000, token: str = "") -> str:
    """给用户的云服务器用：把这段丢进 frps.toml 就起来了。"""
    return (
        "# 放在有公网 IP 的服务器上，文件名 frps.toml\n"
        "# 启动：./frps -c frps.toml\n"
        f"bindPort = {port}\n"
        'auth.method = "token"\n'
        f'auth.token = "{token}"\n'
        "\n"
        "# 别忘了在云厂商安全组里放行：7000（frp 控制端口）+ 玩家连的 25565\n"
    )


# --------------------------------------------------------------------------- 进程

def _meta_path(inst) -> Path:
    return Path(inst.path) / TUNNEL_META


def load_meta(inst) -> dict[str, Any]:
    try:
        return json.loads(_meta_path(inst).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_meta(inst, data: dict[str, Any]) -> None:
    _meta_path(inst).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if IS_WINDOWS:
        try:
            import ctypes

            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
            if not handle:
                return False
            code = ctypes.c_ulong(0)
            ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            ctypes.windll.kernel32.CloseHandle(handle)
            return bool(ok) and code.value == 259
        except Exception:  # noqa: BLE001
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _log_path(inst) -> Path:
    return Path(inst.path) / LOG_NAME


def _parse_addr(provider: str, text: str, cfg: dict[str, str]) -> str:
    for pat in _ADDR_PATTERNS.get(provider, []):
        m = re.search(pat, text, re.I)
        if m:
            if m.groups():
                return m.group(1)
            return ""
    if provider == "frp" and cfg.get("server"):
        return f"{cfg['server']}:{cfg.get('remote_port') or ''}".rstrip(":")
    return ""


def start(inst, provider: str, cfg: dict[str, str], settings, *, log=print, wait: float = 8.0) -> dict[str, Any]:
    """起穿透客户端。返回 {ok, provider, pid, address}。

    ``wait`` 是"等多久去日志里读对外地址"：面板走 API 时传 0（立刻返回、前端轮询状态），
    CLI 里保留几秒能直接把地址打出来。
    """
    meta = PROVIDERS.get(provider)
    if not meta:
        raise RuntimeError(f"未知的穿透方案：{provider}")
    if not meta.auto:
        raise RuntimeError(f"{meta.name} 需要手工配置，mcauto 只给说明")

    exe = install(provider, settings, log=log)
    argv, cfg_file = build_command(inst, provider, cfg, exe)

    log_path = _log_path(inst)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(log_path, "ab")  # noqa: SIM115 - 交出去给子进程，随进程结束回收
    handle.write(f"\n===== tunnel {provider} {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n".encode())
    handle.flush()

    kwargs: dict[str, Any] = {"stdout": handle, "stderr": subprocess.STDOUT, "stdin": subprocess.DEVNULL}
    if IS_WINDOWS:
        kwargs["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(argv, cwd=str(Path(inst.path) / f"tunnel-{provider}"), **kwargs)

    data = {
        "provider": provider,
        "pid": proc.pid,
        "argv": argv,
        "config": str(cfg_file) if cfg_file else "",
        "cfg": {k: ("***" if k in ("token", "secret", "authtoken") else v) for k, v in cfg.items()},
        "started": time.strftime("%Y-%m-%d %H:%M:%S"),
        "address": "",
    }
    _save_meta(inst, data)

    # 等一会儿读日志里的对外地址：客户端握手要几秒
    deadline = time.time() + max(0.0, wait)
    addr = ""
    while time.time() < deadline:
        time.sleep(0.5)
        try:
            text = log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        addr = _parse_addr(provider, text[-8000:], cfg)
        if addr:
            break
        if proc.poll() is not None:
            break
    data["address"] = addr
    data["alive"] = proc.poll() is None
    _save_meta(inst, data)
    if addr:
        log(f"穿透已起：{addr}")
    else:
        log("穿透进程已起，但还没从日志里读到对外地址——去看 Dashboard 或稍后点刷新")
    return {"ok": True, "provider": provider, "pid": proc.pid, "address": addr, "alive": data["alive"]}


def stop(inst, *, log=print) -> dict[str, Any]:
    data = load_meta(inst)
    pid = int(data.get("pid") or 0)
    if not pid or not _pid_alive(pid):
        data["alive"] = False
        _save_meta(inst, data)
        return {"ok": True, "alive": False, "note": "本来就没在跑"}
    if IS_WINDOWS:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
    else:
        try:
            os.killpg(os.getpgid(pid), 15)
        except OSError:
            try:
                os.kill(pid, 15)
            except OSError:
                pass
    time.sleep(0.8)
    data["alive"] = _pid_alive(pid)
    _save_meta(inst, data)
    log("穿透已停" if not data["alive"] else "穿透进程还在，可能被系统护着")
    return {"ok": True, "alive": data["alive"]}


def status(inst) -> dict[str, Any]:
    """当前实例的穿透状态 + 日志尾巴（前端直接显示，省一次请求）。"""
    data = load_meta(inst)
    pid = int(data.get("pid") or 0)
    alive = _pid_alive(pid)
    tail = ""
    try:
        text = _log_path(inst).read_text(encoding="utf-8", errors="replace")
        tail = "\n".join(text.strip().splitlines()[-25:])
    except OSError:
        pass
    provider = data.get("provider") or ""
    addr = data.get("address") or ""
    if not addr and provider and alive:
        addr = _parse_addr(provider, tail, data.get("cfg") or {})
    port = _port_of(inst)
    return {
        "provider": provider,
        "provider_name": PROVIDERS.get(provider).name if provider in PROVIDERS else "",
        "pid": pid,
        "alive": alive,
        "address": addr,
        "started": data.get("started") or "",
        "config": data.get("config") or "",
        "port": port,
        "lan": f"{lan_ip()}:{port}",
        "log": tail,
    }


def require_online_note(mode: str) -> str:
    """一句话结论，前端直接摆在最上面。"""
    if mode == "cloud":
        return "这台是云服务器：**不需要穿透**。把服务端绑到 0.0.0.0，安全组放行端口，玩家就能直连。"
    return "这台像自己的电脑：默认 NAT 后面谁也连不进来。要么路由做端口映射，要么选一个穿透方案。"
