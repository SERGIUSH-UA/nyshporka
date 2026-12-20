"""Згода на оновлення архівів, цілісність, сумісність і приватність."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from nyshporka import ops
from nyshporka.archives import pack, release
from nyshporka.core import workspace
from nyshporka.setup import archive_update as update
from nyshporka.setup import notices


@pytest.fixture
def key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Ed25519PrivateKey:
    secret = Ed25519PrivateKey.generate()
    pub = tmp_path / "archives.pub"
    pub.write_text(secret.public_key().public_bytes_raw().hex(), "ascii")
    monkeypatch.setattr(release, "PUBLIC_KEY", pub)
    monkeypatch.setattr(workspace, "_state_path", lambda: tmp_path / "state.json")
    monkeypatch.delenv(release.SERVER_FILE, raising=False)
    monkeypatch.setattr(pack, "_overlay_paths", lambda: [])
    return secret


def signed(key: Ed25519PrivateKey, number: int = 1, **fields: Any) -> bytes:
    row = {"label": "AP Syn", "name": "Testowe", "aliases": ["ASYN"], "country": "PL", **fields}
    raw = json.dumps({"format": "nyshporka-archives-1", "published": "2026-12-19", "number": number,
                      "repositories": {"PLSYN": row}}).encode()
    return key.sign(raw).hex().encode() + b"\n" + raw


@pytest.fixture
def requests(key: Ed25519PrivateKey, monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    sent: list[httpx.Request] = []

    def handle(req: httpx.Request) -> httpx.Response:
        sent.append(req)
        if "if-none-match" in req.headers:
            return httpx.Response(304)
        return httpx.Response(200, stream=httpx.ByteStream(signed(key)))

    original = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(handle), **kw))
    monkeypatch.delenv("NYSHPORKA_NO_NETWORK")
    return sent


def test_no_implicit_consent(requests: list[httpx.Request], monkeypatch: pytest.MonkeyPatch) -> None:
    assert not notices.refresh_later(console=True)
    assert not pack.active().resolve_code("ASYN")
    workspace.state_set(net_updates=True, net_supriaha_notices=True, net_archives="false",
                        notices_cache={"releases_at": 1e12, "supriaha_at": 1e12})
    monkeypatch.setattr(notices, "logged_in", lambda: True)
    assert not notices.settings()["archives"] and not notices.due(console=True)
    assert not notices.refresh_later(console=True)
    notices.refresh(console=True)
    assert not requests
    notices.set_settings(archives=True, updates=False, supriaha=False)
    assert not notices.due() and notices.due(console=True)
    notices.refresh()
    assert not requests
    notices.set_settings(archives=False)
    notices.refresh(console=True)
    assert not requests


def test_one_consent_one_public_request(requests: list[httpx.Request], key: Ed25519PrivateKey) -> None:
    assert ops.call("settings.net", {"archives": True}).ok
    notices.refresh(console=True)
    assert len(requests) == 1
    req = requests[0]
    assert req.method == "GET" and str(req.url) == update.URL and not req.content
    assert set(req.headers) <= {"host", "accept", "accept-encoding", "connection", "user-agent"}
    assert req.headers["user-agent"] == "Nyshporka-Archives"
    assert pack.active().resolve_code("ASYN") == "PLSYN"
    assert not notices.due(console=True)
    notices.refresh(console=True)
    assert len(requests) == 1
    notices.set_settings(archives=False)
    assert ops.call("notices.check", {"archives_only": True}).ok
    assert len(requests) == 2 and requests[-1].headers["if-none-match"] == release.etag(signed(key))
    assert not notices.settings()["archives"] and not update.status()["failed"]


def test_offline_even_manual(requests: list[httpx.Request], monkeypatch: pytest.MonkeyPatch) -> None:
    notices.set_settings(archives=True)
    monkeypatch.setenv("NYSHPORKA_NO_NETWORK", "1")
    assert not notices.refresh_later(console=True)
    assert not ops.call("notices.check", {"archives_only": True}).ok
    assert not requests


def test_revoked_before_send(requests: list[httpx.Request], monkeypatch: pytest.MonkeyPatch) -> None:
    notices.set_settings(archives=True)
    original = update._fetch

    def revoke(tag: str, manual: bool) -> bytes | None:
        notices.set_settings(archives=False)
        return original(tag, manual)

    monkeypatch.setattr(update, "_fetch", revoke)
    with pytest.raises(ValueError):
        update.update()
    assert not requests


def test_failure_keeps_previous(requests: list[httpx.Request], monkeypatch: pytest.MonkeyPatch) -> None:
    notices.set_settings(archives=True)
    update.update()
    monkeypatch.setattr(update, "_fetch", lambda tag, manual: b"broken")
    with pytest.raises(ValueError):
        update.update(manual=True)
    assert update.status()["failed"] and not update.due()
    assert pack.active().resolve_code("AP Syn") == "PLSYN"


def test_other_console_holds_lock(tmp_path: Path, requests: list[httpx.Request]) -> None:
    from nyshporka.core.lock import LockBusy, WorkspaceLock

    notices.set_settings(archives=True)
    with WorkspaceLock(tmp_path / "archives-update"), pytest.raises(LockBusy):
        update.update()
    assert not requests
    update.update()
    assert len(requests) == 1


def test_no_key_no_request(requests: list[httpx.Request], monkeypatch: pytest.MonkeyPatch,
                           tmp_path: Path) -> None:
    monkeypatch.setattr(release, "PUBLIC_KEY", tmp_path / "missing.pub")
    notices.set_settings(archives=True)
    assert not notices.due(console=True)
    assert not ops.call("notices.check", {"archives_only": True}).ok
    assert not requests


def test_archive_switch_does_not_need_login(requests: list[httpx.Request],
                                            monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(notices, "logged_in", lambda: pytest.fail("не слід питати ключ"))
    assert ops.call("settings.net", {"archives": True}).ok
    assert ops.call("settings.net", {"archives": False}).ok
    assert not requests


def test_check_only(requests: list[httpx.Request]) -> None:
    assert update.update(manual=True, check=True)["number"] == 1
    assert not pack.active().resolve_code("ASYN") and not update.status()


def test_one_conflict_is_local(key: Ed25519PrivateKey, tmp_path: Path,
                               monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "archives.signed"
    local = tmp_path / "local.yaml"
    local.write_text("repositories:\n  USER: {label: ASYN}\n", "utf-8")
    first = json.loads(signed(key).split(b"\n", 1)[1])
    first["repositories"]["PLTWO"] = {"country": "PL", "label": "Second", "name": "Test"}
    payload = json.dumps(first).encode()
    blob = key.sign(payload).hex().encode() + b"\n" + payload
    monkeypatch.setattr(pack, "_overlay_paths", lambda: [local])
    release.install(blob, target)
    a = pack.active()
    assert a.resolve_code("ASYN") == "USER" and a.conflicts == ("PLSYN",)
    assert a.resolve_code("Second") == "PLTWO"
    assert a.resolve_code("ДАХмО") == "DAHMO"
    monkeypatch.setattr(pack, "_overlay_paths", lambda: [])
    b = pack.active()
    assert b.resolve_code("ASYN") == "PLSYN" and not b.conflicts
    assert b.resolve_code("Second") == "PLTWO"
    monkeypatch.setattr(pack, "_overlay_paths", lambda: [local])
    assert pack.active().conflicts == ("PLSYN",) and target.read_bytes() == blob


def test_ua_local_and_rollback(key: Ed25519PrivateKey, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "archives.signed"
    local = tmp_path / "archives.yaml"
    data = "repositories:\n  USER: {label: Local}\n"
    local.write_text(data, "utf-8")
    monkeypatch.setattr(pack, "_overlay_paths", lambda: [local])
    with pack.pinned() as before:
        release.install(signed(key), target)
        assert pack.active() is before
    new = pack.active()
    assert new.resolve_code("Local") == "USER" and new.resolve_code("ASYN") == "PLSYN"
    assert all(new.repositories[k] == r for k, r in before.repositories.items())
    assert new.fonds == before.fonds
    assert new.resolve_code("ДАХмО") == "DAHMO"
    assert local.read_text("utf-8") == data
    release.install(signed(key, 2, name="Nowe"), target)
    assert pack.active().repositories["PLSYN"].name == "Nowe"
    for bad in (signed(key, 1), signed(key, 2, name="Other"), signed(key, 3, aliases=[]),
                signed(key, 3, label="DAHMO"),
                signed(key, 3, aliases=["ASYN", "ДАХмО."]), signed(key, 3, same_as="DAHMO"),
                signed(key, 3, sites={}), signed(key, 3, default_opys=1),
                signed(Ed25519PrivateKey.generate(), 4), signed(key, 5)[:-2]):
        with pytest.raises(ValueError):
            release.install(bad, target)
    assert pack.active().repositories["PLSYN"].name == "Nowe"
    target.write_bytes(b"broken")
    assert pack.active().repositories["PLSYN"].name == "Testowe"
