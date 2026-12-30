import base64
import hashlib
import http.client
import json
import time
import urllib.parse
import webbrowser
from collections.abc import Callable

import pytest
from conftest import SERVER, Net

from admire_cli import oauth
from admire_cli.store import Store

AUTH = "https://auth.test"


def callback(url: str, path: str) -> tuple[int, str]:
    """GET a path on the CLI's own loopback callback server."""
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
    port = urllib.parse.urlparse(query["redirect_uri"]).port
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", path)
        resp = conn.getresponse()
        return resp.status, resp.read().decode()
    finally:
        conn.close()


def state_of(url: str) -> str:
    return urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["state"][0]


@pytest.fixture
def discovery(net: Net) -> Net:
    net.add({"resource": SERVER, "authorization_servers": [f"{AUTH}/"]})
    net.add(
        {
            "registration_endpoint": f"{AUTH}/register",
            "authorization_endpoint": f"{AUTH}/authorize",
            "token_endpoint": f"{AUTH}/token",
        }
    )
    net.add({"client_id": "cid"})
    return net


@pytest.fixture
def browser(monkeypatch: pytest.MonkeyPatch) -> Callable[[Callable[[str], None]], None]:
    def install(visit: Callable[[str], None]) -> None:
        monkeypatch.setattr(webbrowser, "open", visit)

    return install


def test_login_in_browser(
    discovery: Net, browser: Callable[[Callable[[str], None]], None]
) -> None:
    discovery.add({"access_token": "a", "refresh_token": "r", "expires_in": 100})
    seen: list[str] = []

    def visit(url: str) -> None:
        seen.append(url)
        assert callback(url, "/favicon.ico")[0] == 404
        status, body = callback(url, f"/callback?code=c0de&state={state_of(url)}")
        assert status == 200
        assert "Logged in" in body

    browser(visit)
    store = Store()
    before = int(time.time())
    oauth.login(store, SERVER)

    creds = store.load()
    assert creds["server_url"] == SERVER
    assert (creds["access_token"], creds["refresh_token"]) == ("a", "r")
    assert before + 100 <= creds["expires_at"] <= time.time() + 100
    assert [c.url for c in discovery.calls] == [
        "https://admire.test/.well-known/oauth-protected-resource/mcp",
        f"{AUTH}/.well-known/oauth-authorization-server",
        f"{AUTH}/register",
        f"{AUTH}/token",
    ]
    token = discovery.calls[-1].form
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(seen[0]).query))
    digest = hashlib.sha256(token["code_verifier"].encode()).digest()
    assert (
        base64.urlsafe_b64encode(digest).decode().rstrip("=")
        == (query["code_challenge"])
    )
    assert token["code"] == "c0de"
    assert token["redirect_uri"] == query["redirect_uri"]


def test_login_without_browser_waits_for_callback(
    discovery: Net,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    browser: Callable[[Callable[[str], None]], None],
) -> None:
    discovery.add({"access_token": "a"})
    browser(lambda url: pytest.fail(f"browser opened {url}"))

    def user_visits(_seconds: float) -> None:
        url = capsys.readouterr().out.split()[-1]
        callback(url, f"/callback?code=c&state={state_of(url)}")

    monkeypatch.setattr(oauth.time, "sleep", user_visits)
    store = Store()
    oauth.login(store, SERVER, open_browser=False)
    creds = store.load()
    assert creds["access_token"] == "a"
    assert "refresh_token" not in creds
    assert "expires_at" not in creds


@pytest.mark.parametrize(
    ("path", "status", "message"),
    [
        (
            "/callback?error=access_denied&error_description=no",
            400,
            "Login failed: access_denied no",
        ),
        ("/callback?code=c&state=forged", 200, "state mismatch"),
    ],
)
def test_login_rejects_bad_callback(
    discovery: Net,
    browser: Callable[[Callable[[str], None]], None],
    path: str,
    status: int,
    message: str,
) -> None:
    statuses: list[int] = []
    browser(lambda url: statuses.append(callback(url, path)[0]))
    with pytest.raises(SystemExit, match=message):
        oauth.login(Store(), SERVER)
    assert statuses == [status]
    assert Store().load() == {}


@pytest.mark.usefixtures("discovery")
def test_login_times_out() -> None:
    with pytest.raises(SystemExit, match="Login timed out"):
        oauth.login(Store(), SERVER, open_browser=False, timeout=0)


def test_access_token_refreshes_when_expiring(store: Store, net: Net) -> None:
    assert oauth.access_token(store) == "access"
    store.save({**store.load(), "expires_at": int(time.time()) + 3600})
    assert oauth.access_token(store) == "access"
    store.save({**store.load(), "expires_at": int(time.time()) + 30})
    net.add({"access_token": "new", "refresh_token": "rotated", "expires_in": 3600})
    assert oauth.access_token(store) == "new"
    assert store.load()["refresh_token"] == "rotated"


def test_token_errors(store: Store, net: Net) -> None:
    net.add("no", status=400)
    with pytest.raises(SystemExit, match=r"Token refresh failed \(400\)"):
        oauth.refresh(store)
    store.clear()
    with pytest.raises(SystemExit, match="Not logged in"):
        oauth.access_token(store)
    with pytest.raises(SystemExit, match="Session expired"):
        oauth.refresh(store)


@pytest.mark.parametrize("status", [200, 500])
def test_logout_revokes_and_always_clears(store: Store, net: Net, status: int) -> None:
    net.add("", status=status)
    oauth.logout(store)
    assert net.calls[0].url == f"{AUTH}/revoke"
    assert net.calls[0].form["token"] == "refresh"
    assert store.load() == {}


def test_logout_without_credentials_makes_no_request(net: Net) -> None:
    oauth.logout(Store())
    assert net.calls == []


def test_decode_jwt_claims() -> None:
    payload = base64.urlsafe_b64encode(json.dumps({"sub": "u1"}).encode()).decode()
    assert oauth.decode_jwt_claims(f"h.{payload.rstrip('=')}.s") == {"sub": "u1"}
    assert oauth.decode_jwt_claims("opaque") == {}
    assert oauth.decode_jwt_claims("h.!!!.s") == {}
