"""RCON 客户端（Source RCON 协议）.

Minecraft 的 RCON 是 TCP 上的极简二进制协议，一个包:

    int32 length   # 后面所有字节的长度
    int32 id
    int32 type     # 3=登录 2=命令 0=响应
    bytes body
    byte 0
    byte 0

有 RCON 就能在服务器已经跑起来、且没有 stdin 的情况下执行命令
（网页面板就是这么干的）。
"""

from __future__ import annotations

import socket
import struct
from dataclasses import dataclass

SERVERDATA_AUTH = 3
SERVERDATA_AUTH_RESPONSE = 2
SERVERDATA_EXECCOMMAND = 2
SERVERDATA_RESPONSE_VALUE = 0

# 登录成功后服务端会发一个 id=-1 的空 RESPONSE_VALUE，用来探测多包响应
_PROBE = b"\x00"


class RconError(RuntimeError):
    pass


@dataclass
class RconClient:
    host: str = "127.0.0.1"
    port: int = 25575
    password: str = ""
    timeout: float = 10.0

    _sock: socket.socket | None = None
    _req_id: int = 0

    def __post_init__(self) -> None:
        self._req_id = 0

    # -- 连接 ---------------------------------------------------------
    def connect(self) -> None:
        try:
            self._sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        except OSError as exc:
            raise RconError(f"连不上 RCON {self.host}:{self.port} — {exc}") from exc
        self._sock.settimeout(self.timeout)
        self._send(SERVERDATA_AUTH, self.password)
        resp_id, resp_type, _ = self._recv()
        if resp_id == -1:
            self.close()
            raise RconError("RCON 密码错误")
        if resp_id != 1:
            self.close()
            raise RconError(f"RCON 登录响应异常 (id={resp_id})")
        # 吃掉登录时的探测包。
        # 注意：**原版/Paper 其实不发这个包**，所以这里只能等很短时间。
        # 早先这里用了整个 timeout（10 秒），结果是每条 `Instance.send()` 都要
        # 白等 10 秒 —— 跑分时刷 200 只实体要 33 分钟，日志里能看到每次命令
        # 间隔正好 10 秒。探测包本来就是个可选的兼容性动作，50ms 足够。
        previous = self._sock.gettimeout()
        self._sock.settimeout(0.05)
        try:
            self._recv()
        except (socket.timeout, RconError, OSError):
            pass
        finally:
            if self._sock is not None:
                self._sock.settimeout(previous)

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            finally:
                self._sock = None

    def __enter__(self) -> "RconClient":
        self.connect()
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    # -- 收发 ---------------------------------------------------------
    def _next_id(self) -> int:
        self._req_id = (self._req_id + 1) % 0x7FFFFFFF
        return self._req_id

    def _send(self, kind: int, body: str) -> int:
        if self._sock is None:
            raise RconError("RCON 未连接")
        rid = self._next_id()
        payload = struct.pack("<ii", rid, kind) + body.encode("utf-8") + b"\x00\x00"
        self._sock.sendall(struct.pack("<i", len(payload)) + payload)
        return rid

    def _recv_exact(self, n: int) -> bytes:
        if self._sock is None:
            raise RconError("RCON 未连接")
        chunks = bytearray()
        while len(chunks) < n:
            chunk = self._sock.recv(n - len(chunks))
            if not chunk:
                raise RconError("RCON 连接被服务端关闭")
            chunks.extend(chunk)
        return bytes(chunks)

    def _recv(self) -> tuple[int, int, str]:
        raw_len = self._recv_exact(4)
        (length,) = struct.unpack("<i", raw_len)
        if length < 0 or length > 1 << 22:
            raise RconError(f"RCON 包长度异常: {length}")
        data = self._recv_exact(length)
        if len(data) < 10:
            raise RconError("RCON 包太短")
        rid, kind = struct.unpack("<ii", data[:8])
        body = data[8:-2].decode("utf-8", errors="replace")
        return rid, kind, body

    def command(self, text: str) -> str:
        if self._sock is None:
            self.connect()
        self._send(SERVERDATA_EXECCOMMAND, text)
        parts: list[str] = []
        while True:
            rid, kind, body = self._recv()
            if kind == SERVERDATA_RESPONSE_VALUE:
                parts.append(body)
                # 大多数服务端一个包就完事；短响应直接返回，避免等超时
                if len(body) < 4000:
                    break
            elif kind == SERVERDATA_AUTH_RESPONSE:
                continue
            else:
                break
        return "".join(parts).strip()


def query(host: str, port: int, password: str, text: str, *, timeout: float = 10.0) -> str:
    with RconClient(host=host, port=port, password=password, timeout=timeout) as client:
        return client.command(text)
