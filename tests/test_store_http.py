import json
import stat
from pathlib import Path

import pytest
from conftest import Net

from admire_cli import http
from admire_cli.store import Store, config_dir


def test_config_dir_precedence(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert config_dir() == tmp_path / "config"
    monkeypatch.delenv("ADMIRE_CONFIG_DIR")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert config_dir() == tmp_path / "xdg" / "admire-cli"
    monkeypatch.delenv("XDG_CONFIG_HOME")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert config_dir() == tmp_path / "home" / ".config" / "admire-cli"


def test_store_round_trip_is_private(tmp_path: Path) -> None:
    store = Store(tmp_path / "secrets" / "creds.json")
    assert store.load() == {}
    store.save({"access_token": "x"})
    assert store.load() == {"access_token": "x"}
    assert stat.S_IMODE(store.path.stat().st_mode) == 0o600
    assert stat.S_IMODE(store.path.parent.stat().st_mode) == 0o700
    assert [p.name for p in store.path.parent.iterdir()] == ["creds.json"]
    store.clear()
    store.clear()
    assert store.load() == {}


def test_requests_send_expected_bodies(net: Net) -> None:
    net.add({"a": 1})
    net.add({"b": 2})
    net.add({"c": 3})
    net.add("  ")
    assert http.get_json("https://x.test/a") == {"a": 1}
    assert http.post_json("https://x.test/b", {"k": "v"}) == {"b": 2}
    assert http.post_form("https://x.test/c", {"k": "a b"}) == {"c": 3}
    assert http.post_form("https://x.test/d", {}) == {}
    get, post, form, _ = net.calls
    assert (get.method, get.body) == ("GET", None)
    assert get.headers["User-agent"] == "admire-cli"
    assert json.loads(post.body or b"") == {"k": "v"}
    assert post.headers["Content-type"] == "application/json"
    assert form.body == b"k=a+b"


def test_http_error_keeps_status_and_truncates_message(net: Net) -> None:
    net.add("x" * 600, status=503)
    with pytest.raises(http.HTTPError) as err:
        http.request("GET", "https://x.test")
    assert err.value.status == 503
    assert err.value.body == "x" * 600
    assert str(err.value) == "HTTP 503: " + "x" * 500
