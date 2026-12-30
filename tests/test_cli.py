import base64
import io
import json
import runpy
import sys
import time
from pathlib import Path

import pytest
from conftest import SERVER, Net, Script

from admire_cli import __version__, cli, oauth
from admire_cli.store import Store

TOOLS = [
    {
        "name": "list_staff",
        "description": "List staff.\nMore detail.",
        "annotations": {"readOnlyHint": True},
        "inputSchema": {
            "properties": {
                "subdomain": {"type": "string", "description": "Org"},
                "role": {"enum": ["admin", 1]},
                "extra": {},
            },
            "required": ["subdomain"],
        },
    },
    {"name": "delete_team", "annotations": {"destructiveHint": True}},
    {"name": "add_note", "description": "x" * 150},
]

Capture = pytest.CaptureFixture[str]


@pytest.fixture
def cached(store: Store, config: Path) -> Path:
    path = config / "tools.json"
    data = {"fetched_at": time.time(), "server_url": store.load()["server_url"]}
    Store(path).save({**data, "tools": TOOLS})
    return path


@pytest.mark.usefixtures("cached")
def test_tools_listing(capsys: Capture) -> None:
    assert cli.main(["tools"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "  add_note     " + "x" * 99 + "…",
        "! delete_team  ",
        "r list_staff   List staff.",
    ]


@pytest.mark.usefixtures("cached")
@pytest.mark.parametrize(
    ("query", "names"),
    [("TEAM", ["delete_team"]), ("more", ["list_staff"]), ("zzz", [])],
)
def test_tools_filter(capsys: Capture, query: str, names: list[str]) -> None:
    assert cli.main(["tools", query, "--json"]) == 0
    assert [t["name"] for t in json.loads(capsys.readouterr().out)] == names
    assert cli.main(["tools", query]) == 0
    assert len(capsys.readouterr().out.splitlines()) == len(names)


@pytest.mark.parametrize(
    "stale",
    [
        None,
        "not json",
        "{}",
        json.dumps({"fetched_at": 0, "server_url": SERVER, "tools": []}),
        json.dumps({"fetched_at": 9e12, "server_url": "https://old", "tools": []}),
    ],
)
@pytest.mark.usefixtures("store")
def test_unusable_cache_is_refetched(
    net: Net, handshake: Script, config: Path, capsys: Capture, stale: str | None
) -> None:
    cache = config / "tools.json"
    if stale is not None:
        cache.write_text(stale)
    handshake()
    net.add({"id": 2, "result": {"tools": TOOLS}})
    assert cli.main(["tools", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == TOOLS
    saved = json.loads(cache.read_text())
    assert (saved["server_url"], saved["tools"]) == (SERVER, TOOLS)


@pytest.mark.usefixtures("cached")
def test_refresh_ignores_fresh_cache(
    net: Net, handshake: Script, capsys: Capture
) -> None:
    handshake()
    net.add({"id": 2, "result": {"tools": []}})
    assert cli.main(["tools", "--refresh"]) == 0
    assert capsys.readouterr().out == ""


@pytest.mark.usefixtures("cached")
def test_describe(capsys: Capture) -> None:
    assert cli.main(["describe", "list_staff"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "list_staff",
        "",
        "List staff.",
        "More detail.",
        "",
        "Arguments:",
        "  * subdomain (string)  Org",
        "    role (admin|1)  ",
        "    extra (any)  ",
        "",
        "  * required",
    ]
    assert cli.main(["describe", "delete_team"]) == 0
    assert capsys.readouterr().out == "delete_team\n\n\n"
    assert cli.main(["describe", "delete_team", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == TOOLS[1]


@pytest.mark.usefixtures("cached")
def test_unknown_tool_suggests_names() -> None:
    with pytest.raises(SystemExit, match=r"Unknown tool: STAFF\. Did you mean: list_s"):
        cli.main(["describe", "STAFF"])
    with pytest.raises(SystemExit, match=r"Unknown tool: zzz\. Run"):
        cli.main(["describe", "zzz"])


@pytest.mark.usefixtures("cached")
def test_call_shorthand_adds_default_subdomain(
    net: Net, handshake: Script, capsys: Capture
) -> None:
    assert cli.main(["config", "set", "subdomain", "acme"]) == 0
    handshake()
    net.add({"id": 2, "result": {"structuredContent": {"n": "é"}}})
    assert cli.main(["list_staff", "limit=10", "q=a=b"]) == 0
    assert capsys.readouterr().out == '{\n  "n": "é"\n}\n'
    assert net.calls[-1].payload["params"] == {
        "name": "list_staff",
        "arguments": {"limit": 10, "q": "a=b", "subdomain": "acme"},
    }


@pytest.mark.usefixtures("cached")
def test_call_reports_tool_error(net: Net, handshake: Script, capsys: Capture) -> None:
    result = {
        "isError": True,
        "content": [
            {"type": "text", "text": '{"a":1}'},
            {"type": "text", "text": "plain"},
            {"type": "image", "data": "x"},
        ],
    }
    for flags in ([], ["--raw"]):
        handshake()
        net.add({"id": 2, "result": result})
        assert cli.main(["call", "delete_team", *flags]) == 1
    out = capsys.readouterr().out
    pretty = json.dumps({"a": 1}, indent=2)
    image = json.dumps({"type": "image", "data": "x"}, indent=2)
    raw = json.dumps(result, indent=2)
    assert out == f"{pretty}\nplain\n{image}\n{raw}\n"


@pytest.mark.usefixtures("cached")
def test_call_prints_non_object_result(
    net: Net, handshake: Script, capsys: Capture
) -> None:
    handshake()
    net.add({"id": 2, "result": [1]})
    assert cli.main(["delete_team"]) == 0
    assert json.loads(capsys.readouterr().out) == [1]


def test_build_arguments_sources(monkeypatch: pytest.MonkeyPatch) -> None:
    tool = TOOLS[0]
    assert cli.build_arguments(tool, [], None) == {}
    monkeypatch.setenv("ADMIRE_SUBDOMAIN", "env")
    assert cli.build_arguments(tool, ["a=x"], '{"a": 1, "b": 2}') == {
        "a": "x",
        "b": 2,
        "subdomain": "env",
    }
    monkeypatch.setattr(sys, "stdin", io.StringIO('{"subdomain": "stdin"}'))
    assert cli.build_arguments(tool, [], "-") == {"subdomain": "stdin"}
    assert cli.build_arguments(TOOLS[1], [], None) == {}
    with pytest.raises(SystemExit, match="Expected key=value, got: oops"):
        cli.build_arguments(tool, ["oops"], None)


def test_config_commands(capsys: Capture) -> None:
    assert cli.main(["config", "set", "subdomain", "acme"]) == 0
    assert cli.main(["config", "get"]) == 0
    assert json.loads(capsys.readouterr().out) == {"subdomain": "acme"}
    assert cli.main(["config", "get", "subdomain"]) == 0
    assert json.loads(capsys.readouterr().out) == "acme"
    assert cli.main(["config", "unset", "subdomain"]) == 0
    assert cli.load_settings() == {}
    with pytest.raises(SystemExit, match="needs a key"):
        cli.main(["config", "unset"])
    with pytest.raises(SystemExit, match="needs a value"):
        cli.main(["config", "set", "subdomain"])


def test_status_logged_out(capsys: Capture) -> None:
    assert cli.main(["status"]) == 1
    assert capsys.readouterr().out == "Not logged in.\n"


def test_status(store: Store, capsys: Capture) -> None:
    assert cli.main(["status"]) == 0
    basic = {"server_url": SERVER, "credentials": str(store.path)}
    assert json.loads(capsys.readouterr().out) == basic

    claims = base64.urlsafe_b64encode(b'{"email": "a@b.test", "aud": "x"}').decode()
    expires = int(time.time()) + 3600
    token = f"h.{claims}.s"
    store.save({**store.load(), "access_token": token, "expires_at": expires})
    cli.save_settings({"subdomain": "acme"})
    assert cli.main(["status"]) == 0
    shown = time.strftime("%Y-%m-%d %H:%M %Z", time.localtime(expires))
    assert json.loads(capsys.readouterr().out) == {
        **basic,
        "access_token_expires": shown,
        "email": "a@b.test",
        "default_subdomain": "acme",
    }


def test_login_options(monkeypatch: pytest.MonkeyPatch, capsys: Capture) -> None:
    calls: list[tuple[str, bool]] = []

    def login(_store: Store, server: str, open_browser: bool) -> None:
        calls.append((server, open_browser))

    monkeypatch.setattr(oauth, "login", login)
    assert cli.main(["login"]) == 0
    monkeypatch.setenv("ADMIRE_SERVER_URL", "https://env.test/mcp")
    assert cli.main(["login", "--no-browser"]) == 0
    assert calls == [(cli.DEFAULT_SERVER, True), ("https://env.test/mcp", False)]
    assert capsys.readouterr().out == "Logged in.\nLogged in.\n"


def test_logout_removes_cache(net: Net, cached: Path, capsys: Capture) -> None:
    net.add("")
    assert cli.main(["logout"]) == 0
    assert not cached.exists()
    assert Store().load() == {}
    assert capsys.readouterr().out == "Logged out.\n"


@pytest.mark.usefixtures("store")
def test_transport_error_exits_1(net: Net, capsys: Capture) -> None:
    net.add("down", status=500)
    assert cli.main(["tools"]) == 1
    assert capsys.readouterr().err == "error: HTTP 500: down\n"


def test_interrupt_exits_130(monkeypatch: pytest.MonkeyPatch) -> None:
    def interrupt(_store: Store) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(oauth, "logout", interrupt)
    assert cli.main(["logout"]) == 130


def test_module_entry_point(monkeypatch: pytest.MonkeyPatch, capsys: Capture) -> None:
    monkeypatch.setattr(sys, "argv", ["admire", "--version"])
    monkeypatch.delitem(sys.modules, "admire_cli.cli")
    with pytest.raises(SystemExit) as stop:
        runpy.run_module("admire_cli.cli", run_name="__main__")
    assert stop.value.code == 0
    assert capsys.readouterr().out == f"admire-cli {__version__}\n"
