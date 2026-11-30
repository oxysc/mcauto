"""有没有 GPU 渲染能力。

窗口模式（Rune）走的是 D3D12 / Vulkan，没有可用显卡时它连第一帧都画不出来——
这时候最好的选择不是"试试看"，而是**提前认输**并告诉用户该用网页或终端模式。

判定原则：宁严勿宽。
- Windows：加载得到 d3d12.dll，且至少有一块**不是** "Microsoft Basic Render Driver /
  Basic Display Adapter"（那是系统在没显卡时塞的软件光栅器）的显示适配器。
- Linux：有 /dev/dri/renderD128 之类的渲染节点，或者 vulkaninfo 能列出设备。
- 判断不了就返回 ok=False 并说明原因，让上层退到网页/终端。
"""

from __future__ import annotations

import os
import platform
import subprocess
from typing import Any

# "没显卡"时系统会挂这些名字出来（远程桌面、虚拟机、纯软件光栅器）。
# 中英文都列，因为系统语言会影响 Win32_VideoController 返回的名字。
_SOFTWARE_HINTS = (
    "basic render driver", "basic display adapter", "remote display adapter",
    "parsec virtual display", "virtual display", "llvmpipe", "swiftshader",
    "基本渲染驱动程序", "基本显示适配器", "远程显示适配器", "虚拟显示",
)
# 认得出的真显卡厂商；命中任意一个就认为它确实能渲染
_VENDOR_HINTS = (
    "nvidia", "geforce", "quadro", "tesla", "rtx", "gtx",
    "amd", "radeon", "firepro", "instinct",
    "intel", "arc ", "iris", "uhd graphics",
    "apple", "adreno", "mali",
    "apple m", "virtio-gpu", "vmware svga", "hyper-v video",
)


def _windows() -> dict[str, Any]:
    import ctypes

    try:
        ctypes.WinDLL("d3d12.dll")
    except OSError as exc:
        return {"ok": False, "kind": "none", "name": "", "reason": f"系统里没有 d3d12.dll（{exc}）"}

    names: list[str] = []
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name"],
            capture_output=True, text=True, timeout=20,
        )
        names = [line.strip() for line in (out.stdout or "").splitlines() if line.strip()]
    except Exception:  # noqa: BLE001 - 查不到不等于没有，交给下面的兜底
        names = []

    def score(name: str) -> int:
        low = name.lower()
        if any(bad in low for bad in _SOFTWARE_HINTS):
            return -1
        if any(good in low for good in _VENDOR_HINTS):
            return 2
        return 0

    ranked = sorted(names, key=score, reverse=True)
    best = ranked[0] if ranked else ""
    if names and score(best) > 0:
        return {"ok": True, "kind": "hardware", "name": best, "reason": "", "all": names}
    if names:
        return {
            "ok": False, "kind": "software", "name": best, "all": names,
            "reason": f"只找到软件渲染器或认不出型号的适配器（{best}），窗口模式画不出来",
        }
    # 枚举不到（CIM 被裁剪、服务没起、权限不足…）：退一步看显卡驱动文件在不在。
    # nvldumdx.dll = NVIDIA 的用户态驱动，atio6axx.dll / amdvlk64.dll = AMD，igc64.dll = Intel。
    import os as _os

    sysdir = _os.path.join(_os.environ.get("SystemRoot", r"C:\Windows"), "System32")
    drivers = {
        "nvldumdx.dll": "NVIDIA 驱动",
        "atio6axx.dll": "AMD 驱动",
        "amdvlk64.dll": "AMD Vulkan 驱动",
        "igc64.dll": "Intel 驱动",
    }
    found = [label for name, label in drivers.items() if _os.path.exists(_os.path.join(sysdir, name))]
    if found:
        return {"ok": True, "kind": "driver", "name": found[0], "reason": "", "all": names}
    return {
        "ok": False, "kind": "unknown", "name": "", "all": names,
        "reason": "枚举不到显示适配器，也没找到显卡驱动文件（远程桌面 / 无显卡环境）",
    }


def _linux() -> dict[str, Any]:
    dri = []
    base = "/dev/dri"
    if os.path.isdir(base):
        dri = sorted(os.listdir(base))
    render = [d for d in dri if d.startswith("renderD")]
    if render:
        name = ""
        try:
            out = subprocess.run(["vulkaninfo", "--summary"], capture_output=True, text=True, timeout=15)
            for line in (out.stdout or "").splitlines():
                if "deviceName" in line:
                    name = line.split("=", 1)[-1].strip()
                    break
        except Exception:  # noqa: BLE001
            name = ""
        return {"ok": True, "kind": "hardware", "name": name or render[0], "reason": ""}
    if dri:
        return {"ok": False, "kind": "software", "name": ", ".join(dri),
                "reason": f"/dev/dri 里只有 {' '.join(dri)}，没有渲染节点（renderD*）"}
    return {"ok": False, "kind": "none", "name": "", "reason": "这台机器没有 /dev/dri（没有显卡设备）"}


def detect() -> dict[str, Any]:
    """返回 {ok, kind, name, reason, all?}；ok=True 才代表窗口模式能起来。"""

    system = platform.system()
    if system == "Windows":
        info = _windows()
    elif system == "Linux":
        info = _linux()
    else:
        info = {"ok": False, "kind": "none", "name": "", "reason": f"{system} 上没有做窗口模式适配"}
    info.setdefault("all", [])
    info["system"] = system
    return info


def describe(info: dict[str, Any] | None = None) -> str:
    info = info or detect()
    if info.get("ok"):
        name = info.get("name") or "未知适配器"
        return f"可渲染 · {name}"
    return f"没有 GPU 渲染能力 · {info.get('reason') or '未知原因'}"
