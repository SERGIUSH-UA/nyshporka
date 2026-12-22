"""🇵🇱 Довідники місць за регіонами (`nysh catalog places`).

Що тут тримається тестом:

1. Найновіший файл — для кожного регіону свій, навіть коли останній реліз його не має.
2. Сусідні регіони лишаються, а позначка типового каталогу не міняється.
3. `catalog update` оновлює лише те, що вже стоїть, і своєї збірки не чіпає.
4. Без звірки не ставиться нічого.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from nyshporka import karta
from nyshporka.catalog import places, remote, store
from nyshporka.catalog.build import build_places
from nyshporka.catalog.cli import app


def _pak(tmp: Path, kod: str, nazva: str, simc: str, zriz: str) -> bytes:
    dump = tmp / "dump.json"
    dump.write_text(json.dumps([{"country": "PL", "name_pl": nazva, "simc": simc, "lat": 51.0,
                                 "lng": 22.0, "admin": "gmina Testowa", "top": "Test"}]), "utf-8")
    out = tmp / f"{kod}-{zriz}.sqlite"
    build_places(dump, out, pack_id=f"places-{kod}", taken=zriz)
    return out.read_bytes()


@pytest.fixture
def faily(tmp_path: Path) -> dict[str, bytes]:
    return {"06-staryi": _pak(tmp_path, "pl-06", "Dolina", "0000001", "2026-12-20"),
            "06-novyi": _pak(tmp_path, "pl-06", "Dolina", "0000001", "2027-01-10"),
            "18": _pak(tmp_path, "pl-18", "Skala", "0000002", "2026-12-20")}


@pytest.fixture
def catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    cat = tmp_path / "catalog"
    monkeypatch.setenv("NYSHPORKA_CATALOG", str(cat))
    monkeypatch.delenv("NYSHPORKA_NO_NETWORK", raising=False)
    store.invalidate()
    yield cat
    store.invalidate()


def _merezha(monkeypatch: pytest.MonkeyPatch, *relizy: tuple[str, dict[str, bytes]],
             pidminyty: bool = False) -> None:
    """GitHub із такими релізами: тег → {регіон: вміст файла}."""
    vmist: dict[str, bytes] = {}
    rows: list[dict[str, Any]] = []
    for tag, faily in relizy:
        assets = []
        for kod, body in faily.items():
            url = f"https://example.org/{tag}/places-{kod}.sqlite"
            vmist[url] = body[:-1] + b"x" if pidminyty else body
            assets.append({"name": f"places-{kod}.sqlite", "size": len(body),
                           "browser_download_url": url,
                           "digest": "sha256:" + hashlib.sha256(body).hexdigest()})
        rows.append({"tag_name": tag, "assets": assets})

    class Resp:
        def __init__(self, body: bytes) -> None:
            self.body = body

        def __enter__(self) -> Resp:
            return self

        def __exit__(self, *a: object) -> None:
            return None

        def read(self, n: int) -> bytes:
            out, self.body = self.body[:n], self.body[n:]
            return out

    monkeypatch.setattr(remote, "_get_json",
                        lambda url, timeout: rows if url.endswith("&page=1") else [])
    monkeypatch.setattr(remote, "urlopen", lambda req, timeout: Resp(vmist[req.full_url]))


def _nysh(*args: str) -> tuple[int, str]:
    r = CliRunner().invoke(app, list(args))
    return r.exit_code, r.output


def test_naynovishyi_dlia_kozhnoho_rehionu(faily: dict[str, bytes], catalog: Path,
                                           monkeypatch: pytest.MonkeyPatch) -> None:
    _merezha(monkeypatch, ("places-2026-12-20", {"pl-06": faily["06-staryi"], "pl-18": faily["18"]}),
             ("places-2027-01-10", {"pl-06": faily["06-novyi"]}),
             ("v0.64.0", {"pl-02": faily["18"]}))
    paky, why = places.available()
    assert not why
    assert [(p.key, p.release.tag) for p in paky] == [
        ("pl-06", "places-2027-01-10"), ("pl-18", "places-2026-12-20")]
    kod, out = _nysh("places")
    assert kod == 0 and "Люблінське (lubelskie)" in out and "Підкарпатське" in out


def test_postavyty_dva_i_onovyty(faily: dict[str, bytes], catalog: Path,
                                 monkeypatch: pytest.MonkeyPatch) -> None:
    pershyi = ("places-2026-12-20", {"pl-06": faily["06-staryi"], "pl-18": faily["18"]})
    _merezha(monkeypatch, pershyi)
    catalog.mkdir()
    store.set_origin("nyshporka-catalog-2026-12-04.zip")
    assert _nysh("places", "lubelskie")[0] == 0
    assert _nysh("places", "18", "06")[0] == 0
    assert sorted(places.installed()) == ["pl-06", "pl-18"]
    assert store.origin() == "nyshporka-catalog-2026-12-04.zip"
    assert {p.pack_id for p in store.installed("places")} == {"places-pl-06", "places-pl-18"}

    _merezha(monkeypatch, pershyi, ("places-2027-01-10", {"pl-06": faily["06-novyi"]}))
    from nyshporka.catalog.cli import _update_places

    _update_places(apply=False)
    assert places.installed()["pl-06"].read_bytes() == faily["06-staryi"]
    _update_places(apply=True)
    assert places.installed()["pl-06"].read_bytes() == faily["06-novyi"]
    assert places.installed()["pl-18"].read_bytes() == faily["18"]


def test_svoiu_zbirku_ne_zaminiuie(faily: dict[str, bytes], catalog: Path,
                                   monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka.catalog.cli import _update_places

    _merezha(monkeypatch, ("places-2026-12-20", {"pl-06": faily["06-staryi"]}))
    catalog.mkdir()
    svoia = catalog / "places-pl-06.sqlite"
    svoia.write_bytes(faily["06-novyi"])
    _update_places(apply=True)
    kod, out = _nysh("places", "06")
    assert kod == 0 and "своя збірка" in out
    assert svoia.read_bytes() == faily["06-novyi"]


def test_fail_z_reliziv_do_places_onovliuietsia(faily: dict[str, bytes], catalog: Path,
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    """Підкарпаття з v0.59.0 — не своя збірка, хоч у релізах `places-*` його немає."""
    _merezha(monkeypatch, ("places-2026-12-20", {"pl-18": faily["18"]}))
    catalog.mkdir()
    (catalog / "places-pl-18.sqlite").write_bytes(faily["06-staryi"])
    monkeypatch.setattr(places, "KOLYSHNI",
                        frozenset({hashlib.sha256(faily["06-staryi"]).hexdigest()}))
    assert places.available()[0][0].state == "old"


def test_bez_postavlenykh_merezhi_ne_pytaie(catalog: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka.catalog.cli import _update_places

    monkeypatch.setattr(remote, "_get_json", lambda *a: pytest.fail("мережі тут не треба"))
    _update_places(apply=True)


def test_pidminenyi_fail_ne_staie(faily: dict[str, bytes], catalog: Path,
                                  monkeypatch: pytest.MonkeyPatch) -> None:
    _merezha(monkeypatch, ("places-2026-12-20", {"pl-06": faily["06-staryi"]}), pidminyty=True)
    kod, out = _nysh("places", "06")
    assert kod == 1 and "не пройшов звірку" in out
    assert not places.installed()


@pytest.mark.parametrize("slovo, key", [
    ("06", "pl-06"), ("PL-06", "pl-06"), ("Люблінське", "pl-06"), ("lubelskie", "pl-06"),
    ("Люблінське воєводство", "pl-06"), ("woj. lubelskie", "pl-06"), ("люблін", "pl-06"),
    ("lodzkie", "pl-10"), ("łódzkie", "pl-10"), ("Поморське", "pl-22"), ("slaskie", "pl-24"),
    ("Dolnośląskie", "pl-02"), ("lub", ""), ("Галичина", ""), ("07", ""),
])
def test_nazva_voievodstva(slovo: str, key: str) -> None:
    paky = [places.Pak(k, remote.CatalogRelease()) for k in places.REGIONY]
    vybrani, nevidomi = places.vybraty([slovo], paky)
    assert [p.key for p in vybrani] == ([key] if key else [])
    assert nevidomi == ([] if key else [slovo])


def test_misce_bez_dovidnyka_krainy(faily: dict[str, bytes], catalog: Path, tmp_path: Path) -> None:
    """«Dolina, PL» без польського паку: бракує довідника, а не правильної назви."""
    catalog.mkdir()
    dump = tmp_path / "ua.json"
    dump.write_text(json.dumps([{"qid": "Q1", "name_uk": "Капітанка", "country": "UA",
                                 "lat": 48.0, "lng": 30.0}]), "utf-8")
    build_places(dump, catalog / "ua.sqlite", pack_id="ua", taken="2026-12-20")
    for tekst in ("Skala, PL", "p:pl-simc-0000002"):
        with pytest.raises(karta.KartaError, match="nysh catalog places"):
            karta.znaity_selo(tekst)
    (catalog / "places-pl-06.sqlite").write_bytes(faily["06-staryi"])
    store.invalidate()
    assert karta.znaity_selo("Dolina, PL")["qid"] == "p:pl-simc-0000001"
    with pytest.raises(karta.KartaError, match="Люблінське"):
        karta.znaity_selo("Skala, PL")
    with pytest.raises(karta.KartaError, match="перевірте написання"):
        karta.znaity_selo("Неіснуйківка")


def test_yedynyi_zbih_u_chastyni_rehioniv(faily: dict[str, bytes], catalog: Path,
                                          monkeypatch: pytest.MonkeyPatch) -> None:
    """«Kraków, PL» з двома воєводствами не стає хутором Люблінщини мовчки (22.12.2026)."""
    catalog.mkdir()
    (catalog / "places-pl-06.sqlite").write_bytes(faily["06-staryi"])
    key = "p:pl-simc-0000001"
    with pytest.raises(karta.KartaError, match=rf"{key}.*1 із 16"):
        karta.znaity_selo("Dolina, PL", dlia_kartky=True)
    assert karta.znaity_selo("Dolina, PL")["qid"] == key
    for tekst in (key, "Dolina, gmina Testowa, PL"):
        assert karta.znaity_selo(tekst, dlia_kartky=True)["qid"] == key
    monkeypatch.setattr(places, "installed", lambda: dict.fromkeys(places.REGIONY, catalog))
    assert karta.znaity_selo("Dolina, PL", dlia_kartky=True)["qid"] == key
