"""HTTP 层：所有出网请求都走这里.

集中处理三件容易踩坑的事：

1. **CA 证书**。Python 自带的 openssl 默认路径在 Windows 上经常是空的，
   直接 ``urlopen("https://cdn.modrinth.com/...")`` 会报
   ``CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate``。
   这里优先用 certifi 的 bundle，没有 certifi 才退回系统默认。
2. **重试**。CDN 偶发 5xx / 连接重置，统一指数退避重试。
3. **断点与校验**。先写 ``.part`` 再 rename，大小/哈希不符就重下。
"""

from __future__ import annotations

import hashlib
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

USER_AGENT = "mcauto/1.0 (+https://modrinth.com) python-urllib"
DEFAULT_TIMEOUT = 60.0
_CHUNK = 256 * 1024

_CTX: ssl.SSLContext | None = None


def context() -> ssl.SSLContext:
    """全局复用的 SSLContext（优先 certifi）。"""
    global _CTX
    if _CTX is None:
        try:
            import certifi  # type: ignore

            _CTX = ssl.create_default_context(cafile=certifi.where())
        except Exception:
            _CTX = ssl.create_default_context()
    return _CTX


def _request(url: str, *, headers: dict[str, str] | None = None, method: str = "GET") -> urllib.request.Request:
    hdrs = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    if headers:
        hdrs.update(headers)
    return urllib.request.Request(url, headers=hdrs, method=method)


class Progress:
    """单行进度条。不是 tty 时静默（避免把日志刷满）。"""

    def __init__(self, label: str, total: int, *, stream=None) -> None:
        self.label = label
        self.total = max(int(total or 0), 0)
        self.done = 0
        self.stream = stream or sys.stderr
        self.enabled = bool(getattr(self.stream, "isatty", lambda: False)())
        self._last = 0.0
        self._last_pct = -1

    @staticmethod
    def _human(n: float) -> str:
        for unit in ("B", "KB", "MB", "GB", "TB"):
            if abs(n) < 1024.0:
                return f"{n:3.1f}{unit}"
            n /= 1024.0
        return f"{n:.1f}PB"

    def update(self, done: int) -> None:
        self.done = done
        if not self.enabled:
            return
        now = time.monotonic()
        if now - self._last < 0.1:
            return
        self._last = now
        if self.total > 0:
            pct = min(100, int(done * 100 / self.total))
            if pct == self._last_pct:
                return
            self._last_pct = pct
            bar = "#" * (pct // 4) + "." * (25 - pct // 4)
            text = f"\r  {self.label[:34]:<34} [{bar}] {pct:3d}%  {self._human(done)}/{self._human(self.total)}"
        else:
            text = f"\r  {self.label[:34]:<34} {self._human(done)}"
        self.stream.write(text)
        self.stream.flush()

    def done_line(self) -> None:
        if self.enabled:
            self.stream.write("\n")
            self.stream.flush()


def _verify(path: Path, sha1: str | None, sha512: str | None, size: int | None) -> bool:
    if not path.is_file():
        return False
    if size and path.stat().st_size != size:
        return False
    if sha1:
        h = hashlib.sha1()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(_CHUNK), b""):
                h.update(chunk)
        if h.hexdigest().lower() != sha1.lower():
            return False
    if sha512:
        h = hashlib.sha512()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(_CHUNK), b""):
                h.update(chunk)
        if h.hexdigest().lower() != sha512.lower():
            return False
    return True


def download(
    url: str,
    dest: Path | str,
    *,
    sha1: str | None = None,
    sha512: str | None = None,
    size: int | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    retries: int = 4,
    progress: bool = True,
    label: str | None = None,
) -> Path:
    """下载到 dest，已存在且哈希匹配则直接跳过。返回最终路径。

    落盘前先问 ``vendor.stage()``：装了离线包（VPS 上最常这么用）时，
    JDK/jar 这些固定文件直接从包里复制，一次网络请求都不发。
    """
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)

    if dest.is_file() and _verify(dest, sha1, sha512, size):
        return dest

    from . import vendor  # 循环导入：vendor 只用标准库，放函数里最安全

    try:
        if vendor.stage(url, dest, sha1=sha1, sha512=sha512, size=size):
            return dest
    except Exception as exc:  # noqa: BLE001 - 离线包坏了不能拖垮正常下载
        print(f"  [warn] 用离线包失败（{exc}），改走网络", file=sys.stderr)

    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        tmp = dest.with_name(dest.name + ".part")
        try:
            req = _request(url)
            with urllib.request.urlopen(req, timeout=timeout, context=context()) as resp, tmp.open("wb") as f:
                total = int(resp.headers.get("Content-Length") or 0) or (size or 0)
                h1, h512 = hashlib.sha1(), hashlib.sha512()
                prog = Progress(label or dest.name, total) if progress else None
                written = 0
                while True:
                    chunk = resp.read(_CHUNK)
                    if not chunk:
                        break
                    f.write(chunk)
                    h1.update(chunk)
                    h512.update(chunk)
                    written += len(chunk)
                    if prog:
                        prog.update(written)
                if prog:
                    prog.done_line()
            if sha1 and h1.hexdigest().lower() != sha1.lower():
                raise ValueError(f"sha1 不匹配: 期望 {sha1} 实际 {h1.hexdigest()}")
            if sha512 and h512.hexdigest().lower() != sha512.lower():
                raise ValueError(f"sha512 不匹配（文件可能被截断或被篡改）")
            if size and tmp.stat().st_size != size:
                raise ValueError(f"大小不匹配: 期望 {size} 实际 {tmp.stat().st_size}")
            os.replace(tmp, dest)
            return dest
        except Exception as exc:  # noqa: BLE001 — 重试所有网络/校验错误
            last_err = exc
            try:
                tmp.unlink()
            except OSError:
                pass
            if attempt < retries:
                time.sleep(min(2**attempt, 10))
    raise OSError(f"下载失败（已重试 {retries} 次）{url}\n  最后错误: {last_err}")


def get_bytes(url: str, *, timeout: float = DEFAULT_TIMEOUT, retries: int = 3, limit: int | None = None) -> bytes:
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(_request(url), timeout=timeout, context=context()) as resp:
                data = resp.read() if limit is None else resp.read(limit)
            return data
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            if attempt < retries:
                time.sleep(min(2**attempt, 8))
    raise OSError(f"请求失败 {url}: {last_err}")


def get_json(
    url: str,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    retries: int = 3,
    headers: dict[str, str] | None = None,
) -> Any:
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            req = _request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout, context=context()) as resp:
                raw = resp.read()
            _remember_meta(url, raw)
            return json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            # 4xx 是确定性的，重试没意义
            if 400 <= exc.code < 500 and exc.code not in (408, 429):
                raise
            last_err = exc
        except Exception as exc:  # noqa: BLE001
            last_err = exc
        if attempt < retries:
            time.sleep(min(2**attempt, 8))
    cached = _cached_meta(url)
    if cached is not None:
        return cached
    raise OSError(f"请求失败 {url}: {last_err}")


def _remember_meta(url: str, raw: bytes) -> None:
    """把 meta JSON 顺手存进离线包目录，下次断网/慢网能直接用。"""
    if len(raw) > 2 * 1048576:  # 只缓存 meta 级别的小文件
        return
    from . import vendor

    if vendor.root() is not None:
        vendor.cache_meta(url, raw)


def _cached_meta(url: str) -> Any | None:
    """网络失败的兜底：离线包里有这个 URL 的副本就用它。"""
    from . import vendor

    raw = vendor.meta_bytes(url)
    if raw is None:
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    print(f"  [offline] 用离线包里的缓存响应: {url}", file=sys.stderr)
    return data


def post_json(
    url: str,
    payload: Any,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    retries: int = 3,
    headers: dict[str, str] | None = None,
) -> Any:
    """POST 一个 JSON 并解析 JSON 回复.

    Modrinth 的 ``/v2/version_files`` 靠 POST 批量查哈希——一次问几百个，
    比逐个 GET 快两个数量级，也是面板"模组列表带主页链接"能秒开的原因。
    """
    body = json.dumps(payload).encode("utf-8")
    hdrs = {"Content-Type": "application/json", "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            req = _request(url, headers=hdrs, method="POST")
            req.data = body
            with urllib.request.urlopen(req, timeout=timeout, context=context()) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if 400 <= exc.code < 500 and exc.code not in (408, 429):
                raise
            last_err = exc
        except Exception as exc:  # noqa: BLE001
            last_err = exc
        if attempt < retries:
            time.sleep(min(2**attempt, 8))
    raise OSError(f"请求失败 {url}: {last_err}")


def reachable(url: str, *, timeout: float = 8.0) -> bool:
    """轻量探活，用来在镜像列表里挑一个能连的。"""
    try:
        req = _request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=timeout, context=context()) as resp:
            return 200 <= resp.status < 400
    except Exception:  # noqa: BLE001
        return False


def first_reachable(candidates: list[str], *, timeout: float = 8.0) -> str | None:
    for url in candidates:
        if reachable(url, timeout=timeout):
            return url
    return None
