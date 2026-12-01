"""启动失败之后：从日志里认出发生了什么，并给一条能照着做的修法。

服务器起不来是最让人生气的一步，而 Java 报的原文往往**指向错误的地方**：

- 堆内存写成 ``5120``（以为单位是 MB）时，JVM 按"字节"理解 —— ``-Xmx5120``
  等于 5 KB，于是它只打两行 ``Too small maximum heap``，连 main class 都没跑到。
  用户看到的是"内存太小"，实际是"单位没写"，于是把 5G 改成 8G，再崩一次。
- EULA 没同意时服务端要加载完几百个 mod 才报 ``You need to agree to the EULA``，
  前三分钟的白屏让人以为是卡死。
- 端口占用报的是 ``Failed to bind to port``，但真正占着端口的是上一次没退干净的
  自己（``mcauto.pid`` 还在）。
- Fabric 的 mod 版本不对会报 ``Incompatible mod set!`` 后面跟一屏依赖树，
  真正有用的那一行在中间。

所以这里做三件事：把 ``memory`` 这种自由文本**规范化**（写错就在启动前拦住）、
把已知的失败签名**认出来**、每个签名配一套"为什么 + 怎么办"的修法。
``manager.wait_ready`` 在进程提前退出时调用 :func:`analyse`，结果存进
``mcauto.json`` 的 ``last_crash``，面板的"上次启动失败"卡片直接读它。
"""

from __future__ import annotations

import os
import re
from typing import Any

# 单位换算：JVM 自己只认字节，人类只会写 G/M。这里统一成 M（服务器堆至少几百 M，
# 用 M 做规范化不会丢精度，也不会出现 0.5G 这种 JVM 不接受的写法）。
_UNITS = {
    "": None,  # 没写单位，按 MB 理解（见 normalize_memory）
    "b": 1 / (1024 * 1024),
    "k": 1 / 1024,
    "kb": 1 / 1024,
    "m": 1,
    "mb": 1,
    "g": 1024,
    "gb": 1024,
    "t": 1024 * 1024,
    "tb": 1024 * 1024,
}

# 服务端堆的下限：低于这个数，1.21 的整合包连加载都过不去
MIN_HEAP_MB = 512


class HeapError(ValueError):
    """堆内存写法不对（名字带下划线，避免和内置 MemoryError 冲突）。"""


def parse_memory(text: str) -> int:
    """把 ``5G`` / ``5120M`` / ``5120`` / ``5 GB`` 这类写法换成 MB。

    **没写单位时按 MB 算**，而不是按 JVM 的字节：``-Xmx5120`` 是 5 KB，
    这正是 ``Too small maximum heap`` 最常见的原因，用户脑子里的单位是 MB。
    """
    raw = (text or "").strip()
    if not raw:
        raise HeapError("堆内存不能为空，写个像 5G 或 4096M 的值")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([A-Za-z]{0,2})", raw)
    if not m:
        raise HeapError(f"看不懂堆内存 {raw!r}：要写成 5G、4096M 或 5120 这种")
    value = float(m.group(1))
    unit = m.group(2).lower()
    if unit not in _UNITS:
        raise HeapError(f"看不懂单位 {unit!r}：只能是 G / M / K（例：5G、4096M）")
    mb = value if _UNITS[unit] is None else value * _UNITS[unit]
    mb = int(round(mb))
    return mb


def normalize_memory(text: str) -> str:
    """返回能直接塞进 ``-Xmx`` 的规范写法（单位 M）。"""
    return f"{parse_memory(text)}M"


def heap_advice(mb: int, *, phys_mb: int | None = None) -> str:
    """堆内存提示。

    这里**不做任何上限拦截**：用户明确要求"填多少都放行"。
    JVM 在 Linux 上即使 -Xmx 超过物理内存也能起来（虚拟地址），
    真占满时由内核 OOM killer 处理；起不来时启动失败诊断会解释原因。
    """
    return ""


def analyse(
    text: str,
    *,
    memory: str | None = None,
    phys_mb: int | None = None,
) -> dict[str, Any] | None:
    """从日志里认出失败原因。认不出返回 None（调用方自己展示原文）。"""
    body = text or ""
    for sig in SIGNATURES:
        m = sig["re"].search(body)
        if not m:
            continue
        diag: dict[str, Any] = {
            "id": sig["id"],
            "title": sig["title"],
            "why": sig["why"],
            "fixes": list(sig["fixes"]),
            "auto": sig["auto"],
            "matched": m.group(0)[:160],
        }
        if sig["id"] == "heap_too_small" and memory:
            diag["why"] += f"\n当前写的是 {memory!r}。"
            try:
                diag["suggest"] = normalize_memory(memory)
            except HeapError:
                diag["suggest"] = "5G"
                diag["why"] += (
                    f"\n（低于 {MIN_HEAP_MB} MB 的写法一律起不来；裸数字 JVM 按字节读）"
                )
        if sig["id"] == "out_of_memory" and phys_mb:
            diag["why"] += f"\n物理内存 {phys_mb} MB。"
        return diag
    return None


def audit(text: str) -> list[dict[str, Any]]:
    """逐条扫日志里**所有**能认出来的毛病（不是只报第一个、也不要求进程退出）。

    为什么要这个：服务器起来了但满屏 WARN 是常态（端口被占过一次、某个 mod 缺依赖、
    watch 报 `Can't keep up`），只看"有没有崩"会把这些全漏掉。体检页拿它列清单。
    """
    out: list[dict[str, Any]] = []
    if not text:
        return out
    seen: set[str] = set()
    for sig in SIGNATURES:
        pattern = sig.get("re")
        if not pattern:
            continue
        for m in pattern.finditer(text):
            sid = sig["id"]
            if sid in seen:  # 同一类只报一次，但带上第一次出现的那行
                break
            seen.add(sid)
            line_start = text.rfind("\n", 0, m.start()) + 1
            line_end = text.find("\n", m.end())
            sample = text[line_start: line_end if line_end > 0 else len(text)].strip()
            out.append(
                {
                    "id": sid,
                    "title": sig.get("title", sid),
                    "why": sig.get("why", ""),
                    "fixes": list(sig.get("fixes", [])),
                    "auto": sig.get("auto"),
                    "level": "error" if sig.get("auto") == "memory" or sid in _FATAL_IDS else "warn",
                    "sample": sample[:300],
                }
            )
            break
    order = {"error": 0, "warn": 1}
    out.sort(key=lambda d: order.get(d["level"], 2))
    return out


_FATAL_IDS = {"heap_too_small", "heap_init_over_max", "eula", "jar_missing",
              "java_version", "world_corrupt", "port_in_use"}


def render(diag: dict[str, Any] | None, *, tail: list[str] | None = None) -> str:
    """把诊断结果排成给人看的几行（CLI 和日志文件共用）。"""
    if not diag:
        out = ["没认出是哪一类失败。原文最后几行："]
        for line in (tail or [])[-12:]:
            out.append("  " + line)
        return "\n".join(out)
    out = [f"启动失败：{diag['title']}", "", f"为什么：{diag['why']}", "", "怎么办："]
    for i, fix in enumerate(diag.get("fixes") or [], 1):
        out.append(f"  {i}. {fix}")
    if diag.get("suggest"):
        out.append("")
        out.append(f"建议值：{diag['suggest']}")
    if tail:
        out.append("")
        out.append("日志最后几行：")
        for line in tail[-8:]:
            out.append("  " + line)
    return "\n".join(out)
