"""Польський пілот. Новий пак не змінює української автоматичної прив'язки."""
import json
import sqlite3
from pathlib import Path

import pytest

from nyshporka import karta
from nyshporka.catalog import query
from nyshporka.catalog.build import build_places
from nyshporka.share import card


def test_reiestr_inshoi_krainy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NYSHPORKA_CATALOG", str(tmp_path))
    dump = tmp_path / "places.json"

    def pobuduvaty(**zminy: object) -> None:
        row = {"country": "SK", "obec": "001234", "name_local": "Skúška",
               "lat": 49.0, "lng": 21.0, **zminy}
        dump.write_text(json.dumps([row]), encoding="utf-8")
        build_places(dump, tmp_path / "test.sqlite", pack_id="test", taken="2026-12-20")

    for zle in (1234, "12345", "0123456", "０１２３４５"):
        with pytest.raises(ValueError, match="OBEC"):
            pobuduvaty(obec=zle)
    with pytest.raises(ValueError, match="країні"):
        pobuduvaty(qid="p:pl-simc-0123456")
    pobuduvaty(qid="Q42")
    key = "p:sk-obec-001234"
    assert karta.znaity_selo("Skuska, SK")["qid"] == key
    d = karta.dovidnyk(pamiat=False)
    assert d is not None and not any(r["qid"] == key for r in d.vsi)
    assert d.alternate["Q42"] == key
    assert karta.znaity_selo(key)["nazva"] == "Skúška"
    assert card.normalize(selo={"qid": key})["selo"]["qid"] == key


def test_polski_nazvy_tilky_za_vyborom(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NYSHPORKA_CATALOG", str(tmp_path))
    dump = tmp_path / "places.json"

    def pak(kod: str, rows: list[dict]) -> None:
        dump.write_text(json.dumps(rows), encoding="utf-8")
        build_places(dump, tmp_path / f"{kod}.sqlite", pack_id=kod, taken="2026-12-19")

    base = {"country": "PL", "name_pl": "Jarosław", "lat": 50.02, "lng": 22.67}
    for code in ("", 1234567, "123456", "01234567", "0123-56", "٠١٢٣٤٥٦"):
        with pytest.raises(ValueError, match="SIMC"):
            pak("invalid", [{**base, "simc": code}])
    with pytest.raises(ValueError, match="SIMC"):
        pak("invalid", [base])
    with pytest.raises(ValueError, match="Повтор"):
        pak("invalid", [{**base, "simc": "0123456"}] * 2)
    with pytest.raises(ValueError, match="name_pl"):
        pak("invalid", [{"qid": "Q9", "country": "PL", "name_uk": "Лодзь"}])

    pak("ua", [{"qid": "Q1", "country": "UA", "name_uk": "Долина", "name_pl": "Dolina",
                "top": "Івано-Франківська область", "lat": 48.97, "lng": 24.01}])

    def pryv(dov: karta.Dovidnyk) -> list[karta.Tochka]:
        return karta.pryviazaty(dov, repo="AGAD", title="", place="Долина", places=[])

    old = karta.dovidnyk(pamiat=False)
    assert old is not None
    before = pryv(old)
    assert [t.qid for t in before] == ["Q1"]

    key = "p:pl-simc-0123456"
    assert not karta.pryviazaty(old, repo="AGAD", title="", place="Долина",
                               places=[], selo_lyudyny=key)
    with pytest.raises(card.CardError):
        card.normalize(selo={"qid": "p:pl-simc-0123456!"})
    pl = {"country": "PL", "lat": 50.02, "lng": 22.67, "top": "Podkarpackie"}
    pak("pl", [
        {**pl, "qid": "Q2", "name_pl": "Jarosław"},
        {**pl, "qid": "Q3", "name_pl": "Dolina", "name_uk": "Долина"},
        {**pl, "qid": "Q4", "name_pl": "Nowa Wieś", "admin": "Bielski"},
        {**pl, "qid": "Q5", "name_pl": "Nowa Wieś", "admin": "Sanocki"},
        {**pl, "simc": "0123456", "name_pl": "Łódź", "lat": 51.76, "lng": 19.46, "top": "Łódzkie"},
    ])
    con = sqlite3.connect(tmp_path / "pl.sqlite")
    try:
        assert con.execute("SELECT name_uk, name_pl FROM modern WHERE qid='Q2'").fetchone() == (
            "", "Jarosław")
    finally:
        con.close()
    dov = karta.dovidnyk()
    assert dov is not None
    assert pryv(dov) == before
    assert [d["qid"] for d in query._modern_index()["долина"]] == ["Q1"]
    # Заміна старого ключа йде з паку нового місця (`replaces`), а не з коду.
    zamina = tmp_path / "zamina"
    zamina.mkdir()
    (zamina / "ua.sqlite").write_bytes((tmp_path / "ua.sqlite").read_bytes())
    nove = "p:pl-simc-7654321"
    riadok = {**pl, "simc": "7654321", "name_pl": "Dolina", "replaces": ["Q1"]}
    for zle, match in ((["Q1!"], "QID"), ("Q1", "списком"), (["Q1", "Q1"], "Повтор")):
        dump.write_text(json.dumps([{**riadok, "replaces": zle}]), encoding="utf-8")
        with pytest.raises(ValueError, match=match):
            build_places(dump, zamina / "zle.sqlite", pack_id="zle", taken="2026-12-21")
    dump.write_text(json.dumps([riadok]), encoding="utf-8")
    build_places(dump, zamina / "pl.sqlite", pack_id="pl", taken="2026-12-21")
    with monkeypatch.context() as ctx:
        ctx.setenv("NYSHPORKA_CATALOG", str(zamina))
        merged = karta.dovidnyk(pamiat=False)
        assert merged is not None
        assert merged.pereneseni == {"Q1": nove}
        assert karta.poselennia(merged, "Q1") == karta.poselennia(merged, nove)
        assert "долина" in merged.za_vyborom[nove]["kl"]
        assert not any(r["qid"] == "Q1" for r in merged.vsi)
        assert not pryv(merged)
    assert karta.znaity_selo("Dolina, UA")["qid"] == "Q1"
    assert karta.znaity_selo("Dolina, PL")["qid"] == "Q3"
    with pytest.raises(karta.KartaError, match="PL"):
        karta.znaity_selo("Dolina")
    lodz = karta.znaity_selo("Lodz")
    assert lodz["nazva"] == "Łódź" and lodz["qid"] == key
    assert card.apply({}, card.normalize(selo=lodz))["karta"]["qid"] == key
    fields = card.normalize(selo=[lodz, karta.znaity_selo("Dolina, UA"), lodz])
    choice = card.apply({}, fields)["karta"]
    assert choice["qid"] == key and choice["dodatkovi"] == ["Q1"]
    probe = karta.dlia_spravy("APPRZ", "", "", [], selo_lyudyny=key, dodatkovi=["Q1", key])
    assert [t["qid"] for t in probe["tochky"]] == [key, "Q1"]
    assert card.normalize(selo=[lodz, lodz]) == card.normalize(selo=lodz)
    assert card.normalize(selo=[]) == {"selo": ""}
    with pytest.raises(karta.KartaError, match="кілька"):
        karta.znaity_selo("Nowa Wies")
    assert karta.znaity_selo("Nowa Wieś, Sanocki")["qid"] == "Q5"
    vybir = karta.znaity_selo("Jaroslaw")
    assert vybir == {"qid": "Q2", "nazva": "Jarosław", "oblast": "Podkarpackie"}
    # Коротка згадка збігається з першим словом повної назви в заголовку.
    zg = ["Dolina", "Dolina Wielka"]
    def pryklad(title: str, places: list[str]) -> list[str]:
        return [t.qid for t in karta.pryviazaty(dov, repo="APPRZ", title=title, place="",
                                                places=places, selo_lyudyny="Q2")]
    assert pryklad("Jarosław, Dolina Wielka", zg) == ["Q2"]
    assert pryklad("Jarosław", ["Долина"]) == ["Q2", "Q1"]
    assert zg == ["Dolina", "Dolina Wielka"]
    info = karta.dlia_spravy("APPRZ", "", "Долина", [], selo_lyudyny=vybir["qid"])
    assert [(t["qid"], t["nazva"], t["sposib"]) for t in info["tochky"]] == [
        ("Q2", "Jarosław", "lyudyna")]


def test_simc_odnoimenni(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NYSHPORKA_CATALOG", str(tmp_path))
    rows = [{"country": "PL", "name_pl": "Nowa Wieś", "simc": code, "lat": 50, "lng": 22,
             "admin": f"gmina {gmina} | powiat testowy", "top": "Podkarpackie"}
            for code, gmina in [("0664444", "Trzebownisko"), ("0349889", "Dukla")]]
    rows.append({**rows[0], "name_pl": "Kazimierka", "simc": "0598820",
                 "admin": "Krasne | gmina Adamówka | powiat przeworski"})
    dump = tmp_path / "places.json"
    dump.write_text(json.dumps(rows), encoding="utf-8")
    build_places(dump, tmp_path / "pl.sqlite", pack_id="pl", taken="2026-12-19")
    from types import SimpleNamespace

    from nyshporka import ops_share

    arg = SimpleNamespace(selo="Kazimierka", case="DAHMO/1/1/1")
    with pytest.raises(card.CardError, match="Kazimierka, PL"):
        ops_share._card(arg)
    for text in ("Kazimierka, PL", "Kazimierka, Adamowka", "p:pl-simc-0598820"):
        arg.selo = text
        assert card.apply({}, ops_share._card(arg))["karta"]["qid"] == "p:pl-simc-0598820"
    with pytest.raises(karta.KartaError, match="p:pl-simc-0664444"):
        karta.znaity_selo("Nowa Wies, PL")
    with pytest.raises(karta.KartaError):
        karta.znaity_selo("Nowa Wieś, gmina Trzebowisko, PL")
    with pytest.raises(karta.KartaError):
        karta.znaity_selo("Nowa Wieś, gmina Dukl, PL")
    assert karta.znaity_selo("Nowa Wies, Dukla, PL")["qid"] == "p:pl-simc-0349889"
    key = "p:pl-simc-0664444"
    assert karta.znaity_selo("Nowa Wies, gmina Trzebownisko, PL")["qid"] == key
    assert karta.znaity_selo(key)["qid"] == key
    with pytest.raises(karta.KartaError):
        karta.znaity_selo(key + ", UA")


def test_two_dolyny(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NYSHPORKA_CATALOG", str(tmp_path))
    ua = {"qid": "Q1", "country": "UA", "name_uk": "Долина", "lat": 48.97, "lng": 24.01}
    pl = {"qid": "Q2", "country": "PL", "name_pl": "Dolina", "name_uk": "Долина",
          "lat": 50.02, "lng": 22.67, "top": "Podkarpackie"}
    key = "p:pl-simc-0123456"
    dump = tmp_path / "input.json"

    def build(rows: list[dict]) -> dict:
        dump.write_text(json.dumps([ua, *rows]), encoding="utf-8")
        return build_places(dump, tmp_path / "test.sqlite", pack_id="places-test", taken="2026-12-19")

    def points(choice: str) -> list[karta.Tochka]:
        dov = karta.dovidnyk()
        assert dov is not None
        return karta.pryviazaty(dov, repo="AGAD", title="", place="Долина", places=[],
                               selo_lyudyny=choice)

    build([pl])
    assert points("Q2")[0].manual_only and points("Q2")[0].country == "PL"
    for missing in ("Q2", key, "r:missing"):
        build([])
        assert points(missing) == []
        assert points("")[0].qid == "Q1"
    both = {**pl, "simc": "0123456"}
    build([both])
    assert points("Q2") == points(key) and points("Q2")[0].qid == key
    assert points("")[0].country == "UA" and not points("")[0].manual_only
    with pytest.raises(ValueError, match="Повтор"):
        build([{**both, "qid": "Q1"}])
    assert build([{**both, "lng": None}])["missing_coordinates"] == 1
    assert not points(key) and not points("Q2")


def test_tesky_v_odnii_hmini(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NYSHPORKA_CATALOG", str(tmp_path))
    base = {"country": "PL", "name_pl": "Ślizów", "top": "Dolnośląskie",
            "admin": "gmina Syców | powiat oleśnicki", "lat": 51.30, "lng": 17.71}
    rows = [{**base, "simc": f"{i:07}", "kind": typ, "lng": 17.71 + i / 100}
            for i, typ in enumerate(["wieś", "osada", "osada leśna", "osada leśna"], 1)]
    rows[3].update(name_pl="Las", aliases="Ślizów")
    dump = tmp_path / "input.json"
    dump.write_text(json.dumps(rows), encoding="utf-8")
    build_places(dump, tmp_path / "test.sqlite", pack_id="test", taken="2026-12-20")

    def vybir(q: str) -> str:
        return str(karta.znaity_selo(q, dlia_kartky=True)["qid"])

    with pytest.raises(karta.KartaError) as exc:
        vybir("Ślizów, gmina Syców, PL")
    msg = str(exc.value)
    assert "wieś" in msg and "osada leśna" in msg and "Dolnośląskie" in msg
    assert "17.74000" in msg and "17.75000" in msg and "17.72000" not in msg
    assert vybir("Ślizów, gmina Syców, wieś, PL") == "p:pl-simc-0000001"
    assert vybir("Slizow, Sycow, osada, PL") == "p:pl-simc-0000002"
    with pytest.raises(karta.KartaError, match="кілька однойменних"):
        vybir("Slizow, Sycow, osada lesna, PL")
    with pytest.raises(karta.KartaError):
        vybir("Slizow, Sycow, osad, PL")
    assert vybir("p:pl-simc-0000004") == "p:pl-simc-0000004"
    with pytest.raises(karta.KartaError):
        vybir("Slizow, gmina Sycow, osada, UA")

    with pytest.raises(karta.KartaError, match="kilka miejscowości") as exc:
        karta.znaity_selo("Slizow, Sycow, PL", dlia_kartky=True, mova="pl")
    assert "p:pl-simc-0000001" in str(exc.value)
    assert karta.znaity_selo("Slizow, Sycow, osada, PL", mova="pl")["qid"] == "p:pl-simc-0000002"


def test_mova_kartky(monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    from nyshporka import ops
    from nyshporka.core.envelope import ok
    from nyshporka.share import cli

    calls = []

    def read_card(op, args):
        assert op == "share.card"
        calls.append(args)
        return ok({"case_key": args["case"], "card": {
            "selo": {"qid": "Q146595", "nazva": "Болехів"}}})

    monkeypatch.setattr(ops, "call", read_card)
    monkeypatch.delenv("NYSHPORKA_LANG", raising=False)
    monkeypatch.setenv("LC_ALL", "pl_PL.UTF-8")
    runner = CliRunner()
    cmd = ["card", "AGAD/301/0/57"]
    assert "na mapie: Болехів" in runner.invoke(cli.app, cmd).output
    assert calls[-1]["mova"] == "pl"
    pl_json = runner.invoke(cli.app, [*cmd, "--json"])
    assert "mova" not in calls[-1]
    monkeypatch.setenv("NYSHPORKA_LANG", "uk")
    assert "на карті: Болехів" in runner.invoke(cli.app, cmd).output
    uk_json = runner.invoke(cli.app, [*cmd, "--json"])
    assert pl_json.exit_code == uk_json.exit_code == 0
    assert json.loads(pl_json.output) == json.loads(uk_json.output)
