"""Особисті паки (Регент): перелік і копія від Супряги, ключ лише на API, звірка за відповіддю сервера."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from nyshporka.cli import app
from nyshporka.setup import packs, personal

BYTES = b"regent-copy-" * 1000
SHA = hashlib.sha256(BYTES).hexdigest()
CDN = "https://cdn.nyshporka.online/vahy/regent-v7/abc/regent_v7.safetensors?exp=1&sig=x"
API = "https://api.nyshporka.online/v1/vahy/osobysti"


def _row(**over: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "pak": "regent-v7", "filename": "regent_v7.safetensors", "nazva": "Регент v7",
        "porih": 150_000, "storinok": 160_000, "dostupno": True, "umovy": "regent-1",
        "umovy_url": "https://example.invalid/umovy", "pryiniato": False, "vydano": False,
        "sha256": None, "rozmir": None, "zapusk": "nysh read <справа> --model regent_v7.safetensors",
    }
    row.update(over)
    return row


@pytest.fixture
def net(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Any]:
    """Супряга й `cdn.` — двійником через транспорт Нишпорки; журнал запитів."""
    from nyshporka.sources import http as H

    st: dict[str, Any] = {"row": _row(), "log": [], "bytes": BYTES, "post": None}

    def handler(req: httpx.Request) -> httpx.Response:
        st["log"].append((req.method, str(req.url), req.headers.get("authorization")))
        if str(req.url) == API and req.method == "GET":
            return httpx.Response(200, json={"paky": [st["row"]]})
        if str(req.url) == f"{API}/regent-v7" and req.method == "POST":
            st["post"] = json.loads(req.content)
            if st["post"].get("umovy") != "regent-1":
                return httpx.Response(409, json={"prychyna": "umovy", "detail": "умови"})
            return httpx.Response(200, json={
                "pak": "regent-v7", "filename": "regent_v7.safetensors", "url": CDN,
                "sha256": hashlib.sha256(st["bytes"]).hexdigest() if st.get("chesno", True) else SHA,
                "rozmir": len(st["bytes"]), "mitka": "6b9df37581829599", "umovy": "regent-1",
                "zapusk": "nysh read <справа> --model regent_v7.safetensors"})
        if str(req.url) == CDN:
            return httpx.Response(200, content=st["bytes"])
        return httpx.Response(404)

    monkeypatch.delenv("NYSHPORKA_NO_NETWORK", raising=False)
    monkeypatch.setenv("NYSHPORKA_SUPRIAHA_TOKEN", "kliuch-liudyny")
    monkeypatch.setattr(H, "transport", lambda proxy=None: httpx.MockTransport(handler))
    monkeypatch.setattr(H.time, "sleep", lambda s: None)
    monkeypatch.setattr(packs, "target_dir", lambda kind: tmp_path)
    monkeypatch.setattr(packs, "_VERIFIED", {})
    return st


def test_kopiia_z_klyuchem_lyshe_na_api(net: dict[str, Any], tmp_path: Path) -> None:
    [item] = personal.available()
    dst, _got = personal.fetch(item, umovy=item.umovy)
    assert dst == tmp_path / "regent_v7.safetensors" and dst.read_bytes() == BYTES
    meta = json.loads((tmp_path / "regent_v7.safetensors.osobysta.json").read_text(encoding="utf-8"))
    assert (meta["sha256"], meta["rozmir"], meta["mitka"], meta["umovy"]) == (
        SHA, len(BYTES), "6b9df37581829599", "regent-1")
    assert personal.verify("regent_v7.safetensors") and personal.verify("regent_v7.safetensors", SHA)
    assert not personal.verify("regent_v7.safetensors", "0" * 64), "сервер назвав інший хеш"
    api = [a for m, u, a in net["log"] if u.startswith(API)]
    cdn = [a for m, u, a in net["log"] if u == CDN]
    assert api and all(a == "Bearer kliuch-liudyny" for a in api)
    assert cdn == [None], "ключ Супряги не їде на cdn."
    assert net["post"] == {"umovy": "regent-1"}


def test_khesh_ne_toi_fail_ne_lyshaietsia(net: dict[str, Any], tmp_path: Path) -> None:
    net["chesno"] = False
    net["bytes"] = BYTES[:-1] + b"X"
    [item] = personal.available()
    with pytest.raises(personal.PersonalError, match="sha256 не збігся"):
        personal.fetch(item, umovy=item.umovy)
    assert not (tmp_path / "regent_v7.safetensors").exists()
    assert not (tmp_path / "regent_v7.safetensors.osobysta.json").exists()


def test_bez_suprovidnoho_ne_tsilyi(net: dict[str, Any], tmp_path: Path) -> None:
    (tmp_path / "regent_v7.safetensors").write_bytes(BYTES)
    assert not personal.verify("regent_v7.safetensors", SHA)


def test_bez_kliucha_nichoho_ne_pytaie(net: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NYSHPORKA_SUPRIAHA_TOKEN")
    monkeypatch.setattr("nyshporka.share.upload.token", lambda: "")
    with pytest.raises(personal.PersonalError, match="share login"):
        personal.available()
    assert net["log"] == []


@pytest.mark.parametrize("prychyna", ["malo_vnesku", "nemaie_poshty", "nemaie_horyshcha"])
def test_cli_nemaie_prava_drukuie_tekst_servera(net: dict[str, Any], prychyna: str) -> None:
    tekst = f"текст сервера про {prychyna}"
    net["row"] = _row(storinok=149_999, dostupno=False, prychyna=prychyna, tekst=tekst)
    res = CliRunner().invoke(app, ["models", "get", "regent-v7", "--pryimaiu-umovy"])
    assert res.exit_code == 1, res.output
    assert tekst in res.output
    assert net["post"] is None


def test_cli_bez_zghody_lyshe_umovy(net: dict[str, Any], tmp_path: Path) -> None:
    res = CliRunner().invoke(app, ["models", "get", "regent-v7"])
    assert res.exit_code == 1, res.output
    assert "--pryimaiu-umovy" in res.output and "передачі" in res.output
    assert net["post"] is None and not (tmp_path / "regent_v7.safetensors").exists()


def test_cli_zi_zghodoiu_kachaie(net: dict[str, Any], tmp_path: Path) -> None:
    res = CliRunner().invoke(app, ["models", "get", "regent-v7", "--pryimaiu-umovy"])
    assert res.exit_code == 0, res.output
    assert (tmp_path / "regent_v7.safetensors").read_bytes() == BYTES
    assert "6b9df37581829599" in res.output
    # Повторно: сервер каже «видано» з тим самим хешем — нічого не качається.
    net["row"] = _row(pryiniato=True, vydano=True, sha256=SHA, rozmir=len(BYTES))
    net["log"].clear()
    res = CliRunner().invoke(app, ["models", "get", "regent-v7"])
    assert res.exit_code == 0 and "уже на місці" in res.output
    assert [u for _m, u, _a in net["log"]] == [API]


def test_cli_nevidomyi_pak_lyshaietsia_vidmovoiu(net: dict[str, Any]) -> None:
    res = CliRunner().invoke(app, ["models", "get", "nema-takoho"])
    assert res.exit_code == 1 and "немає пака «nema-takoho»" in res.output


def test_models_list_pokazuie_osobysti_bez_merezhi(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(packs, "target_dir", lambda kind: tmp_path)
    monkeypatch.setattr(packs, "catalog", list)
    res = CliRunner().invoke(app, ["models", "list"])
    assert res.exit_code == 0, res.output
    assert "regent-v7" in res.output and "150 000" in res.output and "Горища" in res.output
    assert "nysh models get regent-v7" in res.output
