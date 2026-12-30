"""Offline fixtures: a temporary config folder and a scripted HTTP transport."""

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from email.message import Message
from io import BytesIO
from pathlib import Path

import pytest

from admire_cli.store import Store

SERVER = "https://admire.test/mcp"


@dataclass
class Call:
    method: str
    url: str
    headers: dict[str, str]
    body: bytes | None

    @property
    def form(self) -> dict[str, str]:
        return dict(urllib.parse.parse_qsl((self.body or b"").decode()))

    @property
    def payload(self) -> dict[str, object]:
        return json.loads(self.body or b"{}")


class Reply(BytesIO):
    def __init__(self, body: object, status: int = 200, **headers: str) -> None:
        super().__init__((body if isinstance(body, str) else json.dumps(body)).encode())
        self.status = status
        self.headers = {k.replace("_", "-"): v for k, v in headers.items()}


@dataclass
class Net:
    """Replies are consumed in order. A request with no scripted reply fails the test."""

    replies: list[Reply] = field(default_factory=list)
    calls: list[Call] = field(default_factory=list)

    def add(self, body: object, status: int = 200, **headers: str) -> None:
        self.replies.append(Reply(body, status, **headers))

    def urlopen(self, req: urllib.request.Request, timeout: float) -> Reply:
        assert timeout == 60
        assert self.replies, f"unexpected request: {req.get_method()} {req.full_url}"
        assert req.data is None or isinstance(req.data, bytes)
        self.calls.append(
            Call(req.get_method(), req.full_url, dict(req.header_items()), req.data)
        )
        reply = self.replies.pop(0)
        if reply.status >= 400:
            raise urllib.error.HTTPError(
                req.full_url, reply.status, "error", Message(), reply
            )
        return reply


@pytest.fixture(autouse=True)
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in list(os.environ):
        if name.startswith("ADMIRE_") or name == "XDG_CONFIG_HOME":
            monkeypatch.delenv(name)
    folder = tmp_path / "config"
    monkeypatch.setenv("ADMIRE_CONFIG_DIR", str(folder))
    return folder


@pytest.fixture(autouse=True)
def net(monkeypatch: pytest.MonkeyPatch) -> Iterator[Net]:
    fake = Net()
    monkeypatch.setattr(urllib.request, "urlopen", fake.urlopen)
    yield fake
    assert not fake.replies, "scripted replies were never requested"


@pytest.fixture
def store() -> Store:
    """A logged-in store whose token does not expire."""
    s = Store()
    s.save(
        {
            "server_url": SERVER,
            "resource": SERVER,
            "token_endpoint": "https://auth.test/token",
            "revocation_endpoint": "https://auth.test/revoke",
            "client_id": "client",
            "access_token": "access",
            "refresh_token": "refresh",
        }
    )
    return s


Script = Callable[..., None]


@pytest.fixture
def handshake(net: Net) -> Script:
    """Script the initialize exchange, which uses request id `rpc_id`."""

    def add(rpc_id: int = 1) -> None:
        net.add({"jsonrpc": "2.0", "id": rpc_id, "result": {}}, Mcp_Session_Id="s1")
        net.add("")

    return add
