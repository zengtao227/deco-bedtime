"""从 Deco 的本地管理接口读在线设备（非官方，随固件可能变化）。断网不走这里，见 deco_app.py。"""

import threading
from base64 import b64decode
from collections.abc import Iterator
from contextlib import contextmanager
from json import dumps

from tplinkrouterc6u import TPLinkDecoClient

from deco_bedtime.config import normalize_mac

CLIENT_LIST_PATH = "admin/client?form=client_list"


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


def _decode_name(name: str) -> str:
    try:
        return b64decode(name, validate=True).decode()
    except ValueError:
        return name
