"""用 Deco App 的通道拉黑和解除设备。

路由器本地网页接口的拉黑只会把设备写进名单，并不真的断网（在 X50-5G 上实测），
App 走的是另一条通道：主路由 20001 端口的 SSH，里面转发到只在本机监听的 20002 端口。
登录名是 TP-Link 账号邮箱的 SHA-1，密码是账号密码。

报文格式参考 mthsg/pydeco-tmp（MIT License, Copyright (c) 2026 mthsg）。
"""

import base64
import hashlib
import json
import socket
import struct
import threading
import time
import zlib
from typing import Any
from urllib.parse import urlsplit

import paramiko

SSH_PORT = 20001
APP_SERVICE = ("127.0.0.1", 20002)
TIMEOUT_SECONDS = 15.0

OP_OPEN = 0x0001
OP_BLOCK = 0x4017
OP_BLOCKED_LIST = 0x4018
OP_UNBLOCK = 0x4019

_CRC_SEED = 0x5A6B7C8D
_KEEP_ALIVE, _DATA = 4, 5
_REQUEST, _NEXT_PART, _RESPONSE = 2, 4, 5
_PACKET = struct.Struct(">BBBBHBBII")
_MESSAGE = struct.Struct(">BBHBBHIII")
_MAX_REPLY_BYTES = 4_000_000


class DecoAppError(Exception):
    """Deco 拒绝了请求，或者回复看不懂。"""


class DecoLoginRejected(DecoAppError):
    """TP-Link 账号或密码不对。"""


def _packet(payload: bytes, serial: int) -> bytes:
    def header(crc: int) -> bytes:
        return _PACKET.pack(1, 1, _DATA, 0, len(payload), 0, 0, serial, crc)

    return header(zlib.crc32(header(_CRC_SEED) + payload)) + payload


def _message(opcode: int, kind: int, body: bytes, number: int, offset: int = 0) -> bytes:
    return (
        _MESSAGE.pack(
            1, 2, opcode, kind, 0, number, zlib.crc32(body), len(body), offset
        )
        + body
    )


class AppSession:
    """在已打开的通道上收发请求；通道只需要有 sendall 和 recv。"""

    def __init__(self, channel: Any) -> None:
        self._channel = channel
        self._serial = 0
        self._number = -1

    def _send(self, message: bytes) -> None:
        self._serial += 1
        self._channel.sendall(_packet(message, self._serial))

    def _read(self, size: int) -> bytes:
        data = b""
        while len(data) < size:
            part = self._channel.recv(size - len(data))
            if not part:
                raise DecoAppError("Deco 提前断开了连接")
            data += part
        return data

    def _receive(self) -> bytes:
        while True:
            head = self._read(4)
            if head[2] == _KEEP_ALIVE:
                self._channel.sendall(head)
            elif head[2] == _DATA:
                rest = self._read(_PACKET.size - 4)
                return self._read(struct.unpack(">H", rest[:2])[0])

    def request(self, opcode: int, body: bytes = b"") -> bytes:
        self._number += 1
        self._send(_message(opcode, _REQUEST, body, self._number))
        data = b""
        while True:
            payload = self._receive()
            _, _, _, kind, error, number, _, total, _ = _MESSAGE.unpack_from(payload)
            if number != self._number:
                continue
            if error or kind != _RESPONSE or total > _MAX_REPLY_BYTES:
                raise DecoAppError(f"操作 {opcode:#06x} 失败 error={error} kind={kind}")
            data += payload[_MESSAGE.size :]
            if len(data) >= total:
                return data
            self._send(_message(opcode, _NEXT_PART, b"", self._number, len(data)))

    def call(self, opcode: int, params: dict | None = None) -> dict:
        body: dict = {"config_version": int(time.time() * 1000)}
        if params is not None:
            body["params"] = params
        raw = self.request(opcode, json.dumps(body, separators=(",", ":")).encode())
        reply = json.loads(raw) if raw else {}
        if reply.get("error_code", 0) != 0:
            raise DecoAppError(f"操作 {opcode:#06x} 失败 error_code={reply['error_code']}")
        return reply.get("result") or {}


def blocked_macs(session: AppSession) -> set[str]:
    return {item["mac"] for item in session.call(OP_BLOCKED_LIST).get("client_list", [])}


def apply_block(session: AppSession, mac: str, name: str, blocked: bool) -> None:
    """总是发送命令，不因为名单里已经有就跳过：在名单里不代表真的断了。"""
    if blocked:
        if mac in blocked_macs(session):
            session.call(OP_UNBLOCK, {"client_list": [mac]})
        entry = {
            "mac": mac,
            "name": base64.b64encode(name.encode()).decode(),
            "client_type": "other",
        }
        session.call(OP_BLOCK, {"client_list": [entry]})
    else:
        session.call(OP_UNBLOCK, {"client_list": [mac]})
    if (mac in blocked_macs(session)) != blocked:
        raise DecoAppError("Deco 名单没有变成预期状态")


class DecoApp:
    def __init__(self, host: str, email: str, password: str, host_key: str = "") -> None:
        self._host = urlsplit(host).hostname or host
        self._user = hashlib.sha1(email.strip().encode()).hexdigest()
        self._password = password
        self._host_key = host_key
        self._rejected = False
        self._lock = threading.Lock()

    def set_blocked(self, mac: str, name: str, blocked: bool) -> None:
        self.run(lambda session: apply_block(session, mac, name, blocked))

    def run(self, work: Any) -> Any:
        with self._lock:
            if self._rejected:
                # 反复用错的密码登录会锁住 TP-Link 账号；改好密码、重启后才再试。
                raise DecoLoginRejected("之前登录被拒绝，不再重试")
            with socket.create_connection((self._host, SSH_PORT), TIMEOUT_SECONDS) as sock:
                transport = paramiko.Transport(sock)
                try:
                    return work(self._open(transport))
                finally:
                    transport.close()

    def _open(self, transport: paramiko.Transport) -> AppSession:
        transport.start_client(timeout=TIMEOUT_SECONDS)
        if self._host_key and fingerprint(transport) != self._host_key:
            # 密码是整个 TP-Link 账号的，不能交给冒充路由器的设备。
            raise DecoAppError("路由器的 SSH 指纹变了，没有发送密码")
        try:
            transport.auth_password(self._user, self._password)
        except paramiko.AuthenticationException:
            self._rejected = True
            raise DecoLoginRejected("TP-Link 账号或密码不对") from None
        channel = transport.open_channel(
            "direct-tcpip", APP_SERVICE, ("127.0.0.1", 0), timeout=TIMEOUT_SECONDS
        )
        channel.settimeout(TIMEOUT_SECONDS)
        session = AppSession(channel)
        session.request(OP_OPEN)
        return session


def fingerprint(transport: paramiko.Transport) -> str:
    digest = hashlib.sha256(transport.get_remote_server_key().asbytes()).digest()
    return base64.b64encode(digest).decode().rstrip("=")
