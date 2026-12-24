"""访问 Deco 主路由的本地管理接口（非官方，随固件可能变化）。"""

import threading
from base64 import b64decode, b64encode
from collections.abc import Iterator
from contextlib import contextmanager
from json import dumps

from tplinkrouterc6u import TPLinkDecoClient

from deco_bedtime.config import normalize_mac

CLIENT_LIST_PATH = "admin/client?form=client_list"
BLOCK_LIST_PATH = "admin/client?form=black_list"


class DecoRouter:
    def __init__(self, host: str, username: str, password: str) -> None:
        self._host = host
        self._username = username
        self._password = password
        # Deco 同一时间只认一个管理会话，网页线程和定时线程必须排队。
        self._lock = threading.Lock()

    @contextmanager
    def _session(self) -> Iterator[TPLinkDecoClient]:
        with self._lock:
            # Deco 用自签名证书，没有可以校验的签发者。
            client = TPLinkDecoClient(
                self._host, self._password, self._username, verify_ssl=False
            )
            client.authorize()
            try:
                yield client
            finally:
                client.logout()

    def online_devices(self) -> list[dict]:
        with self._session() as client:
            reply = client.request(
                CLIENT_LIST_PATH,
                dumps({"operation": "read", "params": {"device_mac": "default"}}),
            )
        return [
            {"mac": normalize_mac(item["mac"]), "name": _decode_name(item["name"])}
            for item in reply["client_list"] or []
            if item.get("online")
        ]

    def set_blocked(self, mac: str, name: str, blocked: bool) -> None:
        """拉黑或解除一台设备，并读回名单核对。

        先读名单再写：上一次写入可能超时但已经生效，这样重试不会重复写。
        """
        with self._session() as client:
            if _is_blocked(client, mac) == blocked:
                return
            entry = (
                {
                    "mac": mac,
                    "name": b64encode(name.encode()).decode(),
                    "client_type": "other",
                }
                if blocked
                else mac
            )
            client.request(
                BLOCK_LIST_PATH,
                dumps(
                    {
                        "operation": "block" if blocked else "unblock",
                        "params": {"client_list": [entry]},
                    }
                ),
            )
            if _is_blocked(client, mac) != blocked:
                raise RuntimeError("Deco 名单没有变成预期状态")


def _is_blocked(client: TPLinkDecoClient, mac: str) -> bool:
    reply = client.request(BLOCK_LIST_PATH, dumps({"operation": "list"}))
    # 名单为空时固件返回 {} 而不是 []。
    return any(normalize_mac(item["mac"]) == mac for item in reply["client_list"] or [])


def _decode_name(name: str) -> str:
    try:
        return b64decode(name, validate=True).decode()
    except ValueError:
        return name
