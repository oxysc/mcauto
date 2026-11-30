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
    if mb < MIN_HEAP_MB:
        raise HeapError(
            f"堆内存 {raw} 只有 {mb} MB，开不起来（至少 {MIN_HEAP_MB} MB）。"
            "整合包一般要 4096M 以上"
        )
    return mb


def normalize_memory(text: str) -> str:
    """返回能直接塞进 ``-Xmx`` 的规范写法（单位 M）。"""
    return f"{parse_memory(text)}M"


def heap_advice(mb: int, *, phys_mb: int | None = None) -> str:
    """给一句"这个值合不合适"的提示，界面和 CLI 共用。"""
    if phys_mb:
        half = phys_mb // 2
        if mb > int(phys_mb * 0.8):
            return f"{mb} MB 超过物理内存的 80%，服务器很可能被系统 OOM 杀掉"
        if mb > half:
            return f"{mb} MB 超过物理内存的一半（{half} MB），整合包 + 系统会抢内存"
    return ""


# ---------------------------------------------------------------- 失败签名

# 每条：id、正则、标题、为什么（用户能懂的话）、修法列表（从最该试的开始）、
# 可选的 auto（面板"一键修"能直接做的动作 id）。
SIGNATURES: list[dict[str, Any]] = [
    {
        "id": "bad_jvm_flag",
        "re": re.compile(
            r"Unrecognized VM option|"
            r"Unrecognized option:|"
            r"Error: Could not create the Java Virtual Machine|"
            r"Improperly specified VM option",
        ),
        "title": "JVM 参数里有一个不认识的选项",
        "why": (
            "面板把 JVM 参数原样交给 java，只要有一个字写错（多一个空格、\n"
            "把 -XX:+UseG1GC 写成 -XX:UseG1GC、或者抄了别的 JDK 版本的参数），\n"
            "JVM 就直接拒绝启动，日志里只有一行 Unrecognized VM option。"
        ),
        "fixes": [
            "面板：设置 → 额外的 JVM 参数，点「只用内置的 Aikar 那一套」先恢复默认",
            "对照第一行 Unrecognized VM option 'xxx' 把那个 xxx 删掉或改对",
            "换过 Java 版本的，把参数压成默认值再逐步加回来",
        ],
        "auto": "jvm_default",
    },
    {
        "id": "heap_init_over_max",
        "re": re.compile(
            r"Initial heap size set to a larger value than the maximum heap size|"
            r"InitialHeapSize set to a larger value",
        ),
        "title": "初始堆比最大堆还大（有两个 -Xms 在打架）",
        "why": (
            "命令行上出现了两个 -Xms：一个是面板按「堆内存」拼的，另一个藏在\n"
            "JVM 参数里（切成弹性堆之后会自带一条 -Xms）。JVM 只认最后一个，\n"
            "堆内存一调小就变成「初始 1280M、上限更小」，于是直接拒绝启动。"
        ),
        "fixes": [
            "面板：设置 → 堆内存，改成不小于 2G 的值，保存后再启动",
            "面板：设置 → 额外的 JVM 参数，把里面手写的 -Xms / -Xmx 删掉",
            "（新版本已经会自动剥掉这些参数，看到这条说明配置是旧的，重存一次即可）",
        ],
        "auto": "memory",
    },
    {
        "id": "heap_too_small",
        "re": re.compile(
            r"Too small maximum heap|Invalid maximum heap size|"
            r"Inconsistent (?:Max and Min )?[Mm]ax and Min heap|"
            r"Too small initial heap",
        ),
        "title": "堆内存写得不对，JVM 在启动前就退出了",
        "why": (
            "堆内存的单位被吃掉了。JVM 认的裸数字是**字节**：写 5120 等于 5 KB，"
            "它只会打一行 Too small maximum heap 就退出，连服务器都没开始加载。"
        ),
        "fixes": [
            "把堆内存改成「数字 + 单位」，例如 5G 或 4096M（面板：设置 → 实例 → 堆内存）",
            "整合包建议 4G～8G，别超过物理内存的一半",
            "改完点保存实例设置，再启动",
        ],
        "auto": "memory",
    },
    {
        "id": "eula",
        "re": re.compile(r"You need to agree to the EULA"),
        "title": "没同意 Minecraft EULA，服务器拒绝启动",
        "why": (
            "服务端要加载完所有 mod 才检查 eula.txt，所以前面看着像卡住，"
            "最后才打这一句。文件里写的是 eula=false。"
        ),
        "fixes": [
            "点下面的「同意 EULA 并启动」（面板：玩家 → 服务器信息 也有开关）",
            "或手工把实例目录里的 eula.txt 改成 eula=true",
        ],
        "auto": "eula",
    },
    {
        "id": "port_in_use",
        "re": re.compile(
            r"Failed to bind to port|Address already in use|"
            r"Perhaps a server is already running on that port",
        ),
        "title": "端口被占用了",
        "why": (
            "同一个端口上已经有进程在听——最常见的是上一次的服务器没退干净，"
            "其次才是别的软件（同机第二个服、代理）。"
        ),
        "fixes": [
            "点「换一个空闲端口并启动」（会自动找 25566 起的空口并写回配置）",
            "或者等上一次的进程退干净（任务管理器里看 java.exe）",
            "同机开第二个服必须用不同端口，RCON 端口也要不同",
        ],
        "auto": "port",
    },
    {
        "id": "java_version",
        "re": re.compile(
            r"UnsupportedClassVersionError|"
            r"class file version (\d+)\.0.*(?:only recognizes|up to)|"
            r"requires Java (?:SE )?(\d+)|"
            r"java\.lang\.UnsupportedClassVersionError",
        ),
        "title": "Java 版本不对",
        "why": (
            "mod 或服务端把一个 Java 主版本写成硬依赖，装低了直接拒绝启动"
            "（MC 1.20.5+ 要 Java 21，旧的 1.16 要 8）。"
        ),
        "fixes": [
            "点「自动装对的 Java 并启动」（会按 MC 版本挑主版本，装在 ~/.mcauto/jdk）",
            "面板：设置 → 实例 → Java 那一行能看到现在用的是哪个",
        ],
        "auto": "java",
    },
    {
        "id": "out_of_memory",
        "re": re.compile(
            r"java\.lang\.OutOfMemoryError|"
            r"There is insufficient memory for the Java Runtime Environment|"
            r"Native memory allocation .* failed",
        ),
        "title": "内存真的不够了",
        "why": (
            "这次不是单位问题，是堆给得太小或者物理内存被别的进程吃光了。"
            "OutOfMemoryError 是堆内耗尽，insufficient memory 是系统层面抢不到。"
        ),
        "fixes": [
            "把堆内存调大（面板：设置 → 实例 → 堆内存，例：6G），别超过物理内存一半",
            "关掉同机上别的 java.exe；VPS 上确认没被限内存",
            "面板：工具 → 内存 看是谁在占；必要时切成弹性堆",
        ],
        "auto": None,
    },
    {
        "id": "mod_incompatible",
        "re": re.compile(
            r"Incompatible mods? (?:set|found)!|"
            r"Missing or unsupported mandatory dependencies|"
            r"requires .{0,60} of mod .{0,60} which is missing|"
            r"Mod resolution (?:failed|encountered)|"
            r"requires (?:any version of )?\w+ \d|"
            r"Mod resolution failed|"
            r"which is missing!",
        ),
        "title": "mod 依赖不满足（服务端缺模组或版本冲突）",
        "why": (
            "整合包里某个 mod 要求另一个 mod 的特定版本，而服务端那边的 jar 不是那个版本。"
            "客户端能用不代表服务端能起——只装客户端侧的 mod 会缺依赖。"
        ),
        "fixes": [
            "面板：整合包 → 看有没有「仅客户端」的 mod 被留在了服务端",
            "面板：整合包 → 一键更新，把整套 mod 对齐到同一个版本",
            "日志里搜 Incompatible mod set 后面那几行，缺哪个补哪个",
        ],
        "auto": None,
    },
    {
        "id": "jar_missing",
        "re": re.compile(
            r"Unable to access jarfile|Could not find or load main class|"
            r"Error: Unable to access jarfile|no main manifest attribute",
        ),
        "title": "找不到启动用的 jar",
        "why": (
            "实例目录里的服务端 jar 被删了或还没装完（安装中断、手动清过目录），"
            "或者启动参数里的文件名和实际文件不一致。"
        ),
        "fixes": [
            "面板：整合包 → 一键更新（会重新校验并补齐 jar）",
            "或重新装一遍这个服务器",
            "别手动重命名服务端 jar：mcauto 记的是安装时那个名字",
        ],
        "auto": None,
    },
    {
        "id": "world_corrupt",
        "re": re.compile(
            r"Failed to load (?:level|world)|Exception generating new chunk|"
            r"level\.dat is (?:missing|corrupt)|"
            r"java\.io\.EOFException.*level\.dat|"
            r"Region file .{0,80}is invalid|chunk header is invalid|"
            r"Corrupted region file|Chunk file at .* is missing",
        ),
        "title": "世界存档读不出来",
        "why": (
            "level.dat 损坏、存档是别的版本写的，或者上次是被强杀的正在写盘。"
        ),
        "fixes": [
            "面板：托管 → 备份 → 挑最近一份「还原」（还原前会先给现在这份做快照）",
            "确认没有同名的旧存档占着目录",
            "别把高版本存档拿到低版本服务端上开",
        ],
        "auto": None,
    },
    {
        "id": "no_python_mods",
        "re": re.compile(r"java\.lang\.NoClassDefFoundError|ClassNotFoundException"),
        "title": "缺少类（jar 装了一半或依赖包没下全）",
        "why": (
            "NoClassDefFoundError 基本等于「某个 jar 里应该有这个类但没有」——"
            "下载被截断、或 mod 之间版本错配。"
        ),
        "fixes": [
            "面板：整合包 → 一键更新（会按 hash 校验每个 mod）",
            "删掉实例目录里 libraries\\ 下次启动会重下",
            "日志里 NoClassDefFoundError 后面那个类名能定位到是哪个 mod",
        ],
        "auto": None,
    },
    {
        "id": "disk_full",
        "re": re.compile(
            r"No space left on device|"
            r"java\.io\.IOException: No space left",
        ),
        "title": "磁盘满了，写不进去",
        "why": (
            "服务端要写世界存档、日志、备份；磁盘一满就是这种报错，"
            "看起来像「世界坏了」但其实是没空间。VPS 的小盘尤其容易。"
        ),
        "fixes": [
            "面板：工具 → 磁盘都去哪了，看是 logs / backups 还是 world 占的",
            "面板：托管 → 把「保留几份」调小，或删掉旧备份",
            "VPS 上看一眼 df -h；扩容或把备份挪到别处",
        ],
        "auto": None,
    },
    {
        "id": "killed_by_oom",
        "re": re.compile(
            r"Out of memory: Kill(?:ed)? process|"
            r"oom-kill:|"
            r"Killed\s*$",
            re.M,
        ),
        "title": "被系统当成内存大户杀掉了",
        "why": (
            "日志里没有 Java 的异常、进程直接消失，多半是内核 OOM killer 干的——"
            "堆给太大把整台机器的内存吃光了，或者 VPS 有内存上限。"
        ),
        "fixes": [
            "把堆内存降到物理内存的一半以下（面板：设置 → 堆内存）",
            "面板：工具 → 内存 → 切成弹性堆，让空闲内存还回系统",
            "VPS 上看 dmesg | tail 有没有 oom-kill 记录",
        ],
        "auto": "memory",
    },
]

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
