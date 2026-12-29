import json

import pytest
from conftest import SERVER, Net, Script

from admire_cli.http import HTTPError
from admire_cli.mcp import Client, MCPError
from admire_cli.store import Store


def test_client_needs_a_server() -> None:
    with pytest.raises(SystemExit, match="Not logged in"):
        Client(Store())
    assert Client(Store(), "https://other.test").server_url == "https://other.test"


def test_initialize_keeps_session(store: Store, net: Net, handshake: Script) -> None:
    handshake()
    client = Client(store)
    assert client.initialize() == {}
    first, second = net.calls
    assert first.url == SERVER
    assert first.headers["Authorization"] == "Bearer access"
    assert first.payload["method"] == "initialize"
    assert "Mcp-session-id" not in first.headers
    assert second.payload["method"] == "notifications/initialized"
    assert second.headers["Mcp-session-id"] == "s1"


def test_list_tools_follows_cursor(store: Store, net: Net) -> None:
    net.add({"id": 1, "result": {"tools": [{"name": "a"}], "nextCursor": "p2"}})
    net.add({"id": 2, "result": {"tools": [{"name": "b"}]}})
    assert Client(store).list_tools() == [{"name": "a"}, {"name": "b"}]
    assert [c.payload["params"] for c in net.calls] == [{}, {"cursor": "p2"}]


def test_event_stream_returns_matching_message(store: Store, net: Net) -> None:
    events = [
        "event: message",
        'data: {"method": "progress"}',
        "",
        "",
        'data: {"id": 1,',
        'data: "result": {"ok": true}}',
    ]
    net.add("\n".join(events), Content_Type="text/event-stream; charset=utf-8")
    assert Client(store).call_tool("t", {"x": 1}) == {"ok": True}
    assert net.calls[0].payload["params"] == {"name": "t", "arguments": {"x": 1}}


@pytest.mark.parametrize(
    ("body", "content_type"),
    [("", "application/json"), ('data: {"id": 99}\n\n', "text/event-stream")],
)
def test_missing_response(store: Store, net: Net, body: str, content_type: str) -> None:
    net.add(body, Content_Type=content_type)
    with pytest.raises(MCPError, match="No response to tools/call"):
        Client(store).call_tool("t", {})


def test_rpc_error(store: Store, net: Net) -> None:
    net.add({"id": 1, "error": {"code": -32602, "message": "bad"}})
    with pytest.raises(MCPError, match=r"bad \(-32602\)"):
        Client(store).call_tool("t", {})


def test_unauthorized_refreshes_once(store: Store, net: Net) -> None:
    net.add("expired", status=401)
    net.add({"access_token": "new"})
    net.add({"id": 1, "result": "done"})
    assert Client(store).call_tool("t", {}) == "done"
    assert net.calls[1].form["grant_type"] == "refresh_token"
    assert net.calls[2].headers["Authorization"] == "Bearer new"
    assert json.loads(store.path.read_text())["refresh_token"] == "refresh"


@pytest.mark.parametrize("statuses", [[500], [401, 200, 401]])
def test_other_http_errors_propagate(
    store: Store, net: Net, statuses: list[int]
) -> None:
    for status in statuses:
        net.add({"access_token": "new"}, status=status)
    with pytest.raises(HTTPError) as err:
        Client(store).call_tool("t", {})
    assert err.value.status == statuses[-1]


def test_malformed_tool_list(store: Store, net: Net) -> None:
    net.add({"id": 1, "result": None})
    with pytest.raises(MCPError, match="Malformed tools/list result"):
        Client(store).list_tools()
