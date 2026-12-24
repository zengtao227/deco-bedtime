import json
import struct
from unittest.mock import MagicMock, patch

import paramiko
import pytest

from deco_bedtime import deco_app
from deco_bedtime.deco_app import AppSession, DecoApp, DecoAppError, DecoLoginRejected

MAC = "AA-BB-CC-DD-EE-01"


class FakeDeco:
    """按真实报文格式应答，回复分两段发，模拟长名单。"""

    def __init__(self, listed=(), ignore_writes=False):
        self.listed, self.ignore_writes = set(listed), ignore_writes
        self.ops, self.out, self.reply = [], b"", b""

    def sendall(self, data):
        assert data[2] == 5 and struct.unpack(">H", data[4:6])[0] == len(data) - 16
        _, _, op, kind, _, number, _, _, offset = struct.unpack(">BBHBBHIII", data[16:36])
        if kind == 2:
            self.reply = self.handle(op, data[36:])
        part = self.reply[offset : offset + 40]
        head = struct.pack(">BBHBBHIII", 1, 2, op, 5, 0, number, 0, len(self.reply), offset)
        payload = head + part
        self.out += struct.pack(">BBBBHBBII", 1, 1, 5, 0, len(payload), 0, 0, 1, 0) + payload

    def handle(self, op, body):
        if op == deco_app.OP_OPEN:
            return b"token"
        params = json.loads(body).get("params")
        if op == deco_app.OP_BLOCKED_LIST:
            items = [{"mac": mac} for mac in self.listed]
            return json.dumps({"error_code": 0, "result": {"client_list": items}}).encode()
        self.ops.append(op)
        if not self.ignore_writes:
            if op == deco_app.OP_BLOCK:
                self.listed.add(params["client_list"][0]["mac"])
            else:
                self.listed -= set(params["client_list"])
        return b'{"error_code":0}'

    def recv(self, size):
        data, self.out = self.out[:size], self.out[size:]
        return data


BLOCK, UNBLOCK = deco_app.OP_BLOCK, deco_app.OP_UNBLOCK


@pytest.mark.parametrize(
    "listed,want,ops",
    [
        ([], True, [BLOCK]),
        # 网页接口留下的名单不等于真断网，必须重新拉黑，不能跳过。
        ([MAC], True, [UNBLOCK, BLOCK]),
        ([MAC, "OTHER"], False, [UNBLOCK]),
    ],
)
def test_block_is_always_sent_and_only_touches_this_mac(listed, want, ops):
    deco = FakeDeco(listed)
    deco_app.apply_block(AppSession(deco), MAC, "手机", want)
    assert deco.ops == ops
    assert (MAC in deco.listed) == want
    assert ("OTHER" in deco.listed) == ("OTHER" in listed)


def test_unconfirmed_block_raises():
    with pytest.raises(DecoAppError):
        deco_app.apply_block(AppSession(FakeDeco(ignore_writes=True)), MAC, "x", True)


@pytest.fixture
def transport():
    with (
        patch.object(deco_app.socket, "create_connection", MagicMock()),
        patch.object(deco_app.paramiko, "Transport") as factory,
    ):
        factory.return_value.get_remote_server_key.return_value.asbytes.return_value = b"key"
        yield factory.return_value


def test_rejected_login_is_never_repeated(transport):
    transport.auth_password.side_effect = paramiko.AuthenticationException
    app = DecoApp("https://router", "a@example.com", "wrong")
    for _ in range(3):
        with pytest.raises(DecoLoginRejected):
            app.set_blocked(MAC, "x", True)
    assert transport.auth_password.call_count == 1


def test_password_is_not_sent_to_an_unknown_router(transport):
    app = DecoApp("https://router", "a@example.com", "secret", host_key="other")
    with pytest.raises(DecoAppError):
        app.set_blocked(MAC, "x", True)
    transport.auth_password.assert_not_called()
