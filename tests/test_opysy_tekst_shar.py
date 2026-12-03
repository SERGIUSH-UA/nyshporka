"""Набраний опис (текстовий шар PDF, не скан): розмітка сторінок з відрізків тексту і шлях `nysh opys read`
без хмари. Відрізки синтетичні — з координатами, як їх дає PDFium на ЦДІАК ф.1351 оп.1 і ф.1325 оп.2."""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from nyshporka import ops_opysy as OO
from nyshporka.opysy import tekst_shar as TS
from nyshporka.opysy import vl_table as VT

V = TS.Vidrizok

#: Шапка ЦДІАК ф.1325 оп.2: підписи в кілька рядків, «Діло­водний» з м'яким переносом.
SHAPKA = [V(66.6, 64.1, 84.4, 74.0, "№№ "), V(71.2, 74.7, 82.1, 84.0, "з/п "),
          V(94.2, 60.1, 115.3, 70.0, "Діло-"), V(90.4, 70.8, 119.3, 80.0, "водний"),
          V(94.0, 83.2, 118.0, 92.0, "номер"), V(198.2, 69.7, 270.4, 79.0, "Заголовок справи "),
          V(377.7, 69.7, 426.8, 79.0, "Крайні дати "), V(448.6, 64.1, 487.8, 73.0, "Кількість "),
          V(461.4, 76.6, 477.4, 85.0, "арк."), V(500.4, 69.7, 540.3, 79.0, "Примітки"),
          V(299.5, 46.2, 307.1, 55.0, "11")]


def _sprava(y: float, no: str, nazva: list[str], daty: list[str], ark: str,
            dv: str = "") -> list[TS.Vidrizok]:
    # назва на пів пункту ВИЩЕ за номер — як у справжньому PDF
    out = [V(69.3, y + 0.5, 80.3, y + 10, no)]
    if dv:
        out.append(V(100.0, y + 0.4, 112.0, y + 10, dv))
    out += [V(120.4, y + 14.2 * i, 120.4 + 5 * len(t), y + 14.2 * i + 10, t) for i, t in enumerate(nazva)]
    out += [V(374.7, y + 14.2 * i + 0.9, 374.7 + 5 * len(t), y + 14.2 * i + 10, t) for i, t in enumerate(daty)]
    out.append(V(462.5, y + 1.3, 473.9, y + 10, ark))
    return out


def _storinka(vv: list[TS.Vidrizok]) -> TS.Storinka:
    return TS.Storinka(595.0, 842.0, tuple(vv), 1500, 0.0, "текст сторінки")


def _spravy(md: str, prev: Any = None) -> tuple[list[dict[str, Any]], Any]:
    sides, prev = VT.records(md, prev)
    return [r for s in sides for r in s], prev


def test_storinka_z_shapkoiu_dilyt_spravy_za_nomeramy() -> None:
    """Номер справи — смуга донизу; назва, вища за номер на пів пункту, — своєї справи, а не попередньої;
    короткий рядок назви («Штабу») — у назву, хоч серединою він ближчий до діловодного номера."""
    vv = [*SHAPKA,
          *_sprava(106.0, "52 ", ["Прибутково-видаткова книга офіцерської ", "допоміжної каси", "Штабу"],
                   ["1 січня ", "1844 р. – ", "1 січня 1845 р."], "40"),
          *_sprava(167.0, "53 ", ["Судові справи військових поселян, ", "звинувачуваних у корчмуванні"],
                   ["21 лютого ", "1851 р. – ", "10 січня ", "1852 р."], "198", dv="17"),
          *_sprava(242.0, "53а", ["Діловодний опис справ 1 кавалерійського ", "округу"],
                   ["1826 – ", "1860 рр."], "103")]
    md, blocks, kol = TS.rozmitka(_storinka(vv))
    assert kol is not None and [r for r, _, _ in kol][:3] == ["no", "dv", "title"]
    recs, _ = _spravy(md)
    assert [r["no"] for r in recs] == [52, 53, 53]
    assert recs[0]["title"] == ["Прибутково-видаткова книга офіцерської допоміжної каси Штабу"]
    assert recs[1]["old"] == "17" and "1852" in " ".join(recs[1]["dates"]) and recs[1]["folios"] == ["198"]
    assert recs[2]["no_raw"] == "53а"
    tab = blocks["blocks"][0]
    assert tab["label"] == "table" and 0 < tab["bbox"][1] < tab["bbox"][3] <= VT.VYSOTA


def test_storinka_bez_shapky_bere_kolonky_poperednoi() -> None:
    """Сторінка без шапки: колонки попередньої, номер сторінки згори — не справа, текст над першим номером —
    хвіст справи з попередньої сторінки."""
    _, _, kol = TS.rozmitka(_storinka([*SHAPKA, *_sprava(106.0, "1", ["Ревізька казка слободи"],
                                                          ["1816 р."], "97")]))
    vv = [V(299.5, 30.0, 307.1, 40.0, "12"), V(120.4, 60.0, 260.0, 70.0, "Куп'янського повіту"),
          *_sprava(90.0, "2", ["Посімейні списки 2-го взводу"], ["1829 р."], "173")]
    md, _, _ = TS.rozmitka(_storinka(vv), kol)
    recs, _ = _spravy(md)
    assert recs[0].get("cont") and recs[0]["title"] == ["Куп'янського повіту"]
    assert [r["no"] for r in recs[1:]] == [2]


def test_napys_i_rik_ne_lypnut_do_nazvy() -> None:
    """Засвідчувальний напис під останньою справою й заголовок року між справами — не назва справи."""
    vv = [*SHAPKA, *_sprava(106.0, "1", ["Ревізька казка"], ["1816 р."], "97"),
          V(200.0, 150.0, 260.0, 160.0, "1817 год"),
          *_sprava(170.0, "2", ["Посімейні списки"], ["1817 р."], "173"),
          V(120.4, 230.0, 400.0, 240.0, "В опис внесено 2 справи, у тому числі"),
          V(120.4, 244.0, 300.0, 254.0, "літерних немає")]
    md, _, _ = TS.rozmitka(_storinka(vv))
    recs, _ = _spravy(md)
    assert [(r["no"], r["title"]) for r in recs] == [(1, ["Ревізька казка"]), (2, ["Посімейні списки"])]


def test_perenos_i_defis() -> None:
    """PDFium позначає однаково і перенос, і справжній дефіс у кінці рядка: зливається лише слово, яке
    документ знає цілим; решта — дефіс."""
    sl = TS.Slovnyk(z_defisom=frozenset({"прибутково-видаткова"}),
                    tsili=frozenset({"діловодний", "військових", "прибуткововидаткова"}))
    assert TS._zlyty(["Діло\x02", "водний номер"], sl) == "Діловодний номер"
    assert TS._zlyty(["військо\x02", "вих поселян"], sl) == "військових поселян"
    assert TS._zlyty(["біля мостів у сл. Ново\x02", "Катеринослав"], sl) == "біля мостів у сл. Ново-Катеринослав"
    assert TS._zlyty(["біля мостів у сл. Ново-", "Катеринослав"]) == "біля мостів у сл. Ново-Катеринослав"
    assert TS._zlyty(["1844 р. –", "1 січня 1845 р."]) == "1844 р. – 1 січня 1845 р."
    assert TS._zlyty(["Кавалерійського полку 1\x02", "го округу"], sl) == "Кавалерійського полку 1-го округу"
    assert TS._zlyty(["Прибутково\x02", "видаткова книга"], sl) == "Прибутково-видаткова книга"
    assert TS._zlyty(["військово\x02", "робітничого батальйону"], sl) == "військово-робітничого батальйону"
    # слова документ не знає — дефіс: хибний «Діло-водний» пошук пробачає, злите складне слово — ні
    assert TS._zlyty(["Діло\x02", "водний номер"]) == "Діло-водний номер"
    assert TS.rozvyazaty("державно\x02владних органах; Діло\x02водний; Ново\x02Катеринослав", sl) == \
        "державно-владних органах; Діловодний; Ново-Катеринослав"


def test_storinka_bez_tablytsi_lyshe_tekst() -> None:
    md, blocks, kol = TS.rozmitka(_storinka([V(85.0, 60.0, 500.0, 70.0, "ПЕРЕДМОВА до опису фонду")]))
    assert kol is None and "<table" not in md and blocks == {"blocks": []}


def test_skan_ne_nabranyi(tmp_path: Path) -> None:
    """Скан (зображення на всю сторінку, тексту немає) — не текстовий шлях."""
    pdf = tmp_path / "skan.pdf"
    Image.new("RGB", (800, 1100), "white").save(pdf)
    assert TS.ye_shar(pdf) is False
    assert TS.nabranyi(TS.Storinka(595, 842, (), 2000, 0.95)) is False
    assert TS.nabranyi(TS.Storinka(595, 842, (), 2000, 0.0)) is True


# ── шлях `nysh opys read` ─────────────────────────────────────────────────────


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka.opysy import remote as R

    monkeypatch.setattr(R, "policy", lambda repo, fond, base="": {"open": True})
    monkeypatch.setattr(OO, "_orenda_ye", lambda: False)


def test_read_nabranyi_bez_hmary(tmp_path: Path, server: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Набраний опис: `read` не ставить хмари, таблиця — з текстового шару, голос прогону — `pdf_text_layer`.
    Форма, яку назвав агент (`blank`), шляху не міняє: текст уже є."""
    from nyshporka.opysy import hmara as H

    def _go(args: list[str]) -> Any:
        raise AssertionError("набраний опис не має йти в хмару")

    monkeypatch.setattr(H, "_cloud_go", _go)
    pdf = tmp_path / "opys.pdf"
    Image.new("RGB", (595, 842), "white").save(pdf, save_all=True,
                                               append_images=[Image.new("RGB", (595, 842), "white")] * 2)
    st1 = _storinka([V(85.0, 60.0, 500.0, 70.0, "ПЕРЕДМОВА")])
    st2 = _storinka([*SHAPKA, *_sprava(106.0, "1", ["Ревізька казка слободи Нижня Дуванка"], ["1816 р."], "97"),
                     *_sprava(167.0, "2", ["Посімейні списки 2-го взводу"], ["1829 р."], "173")])
    st3 = _storinka([V(299.5, 30.0, 307.1, 40.0, "3"),
                     *_sprava(90.0, "3", ["Судова справа військових поселян"], ["1828 р. – ", "1829 р."], "178")])
    monkeypatch.setattr(TS, "storinky", lambda p: [st1, st2, st3])
    d = tmp_path / "opys"
    url = "https://upload.wikimedia.org/wikipedia/commons/a/ab/Opys.pdf"
    env = OO.opysy_read(OO.ReadOpysArgs(dir=str(d), pdf=str(pdf), repo="ЦДІАК", fond="1325", opys="2",
                                        url=url, language="uk"))
    assert env.ok and env.data.get("meta_potribni")
    assert OO.opysy_meta(OO.MetaArgs(dir=str(d), forma="blank", kolonky="nomer,delovod,nazva,pochatok,arkushi",
                                     sprav=3, dzherelo="останній номер", storinky="2-3")).ok
    env = OO.opysy_read(OO.ReadOpysArgs(dir=str(d), language="uk"))
    assert env.ok, env
    assert env.data["sprav"] == 3 and env.data["pachok_normalizatsii"] >= 1, env.data
    assert any("текстовий шар" in k for k in env.data["zrobleno"])
    meta = json.loads((d / "run" / "_htr_meta.json").read_text(encoding="utf-8"))
    assert meta["model"] == "pdf_text_layer"
    rows = list(csv.DictReader((d / "table.tsv").open(encoding="utf-8"), delimiter="\t"))
    assert [r["no"] for r in rows] == ["1", "2", "3"] and rows[2]["year_to"] == "1829"
    # повтор — нічого не перечитує й хмари не кличе
    assert OO.opysy_read(OO.ReadOpysArgs(dir=str(d), language="uk")).ok
    # пакет складається з голосом текстового шару; нормалізацію назв ворота вимагають, як і для машинопису
    b = OO.opysy_build(OO.BuildArgs(dir=str(d)))
    assert b.ok, b
    manifest = json.loads((d / "paket" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["engines"] == ["pdf_text_layer"] and manifest["quality"]["klass"] == "low", manifest


def test_read_many_nabranyi_poza_chergoiu_hmary(tmp_path: Path, server: None,
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    """Кілька тек разом: набраний опис складається тут, у спільний захід хмари йде лише машинописний скан."""
    from nyshporka.opysy import hmara as H

    vyklyky: list[list[str]] = []

    def _go(args: list[str]) -> Any:
        vyklyky.append(args)
        out = Path(args[args.index("--out-root") + 1]) / Path(args[0]).name
        return 0, {"verdict": "detached", "run_id": "druk-1", "out_dir": str(out)}, ""

    monkeypatch.setattr(H, "_cloud_go", _go)
    nabranyi = _storinka([*SHAPKA, *_sprava(106.0, "1", ["Ревізька казка слободи"], ["1816 р."], "97")])
    skan = TS.Storinka(595.0, 842.0, (), 0, 1.0)
    pdfy = {}
    for imia in ("tekst", "skan"):
        p = tmp_path / f"{imia}.pdf"
        Image.new("RGB", (595, 842), "white").save(p)
        pdfy[imia] = p
    monkeypatch.setattr(TS, "storinky", lambda p: [nabranyi] if Path(p).stem == "tekst" else [skan])
    url = "https://upload.wikimedia.org/wikipedia/commons/a/ab/Opys.pdf"
    tekyy = []
    for imia, fond in (("tekst", "1325"), ("skan", "1346")):
        d = tmp_path / imia
        assert OO.opysy_read(OO.ReadOpysArgs(dir=str(d), pdf=str(pdfy[imia]), repo="ЦДІАК", fond=fond, opys="1",
                                             url=url, language="uk")).data.get("meta_potribni")
        assert OO.opysy_meta(OO.MetaArgs(dir=str(d), forma="typed", kolonky="nomer,nazva,pochatok,arkushi",
                                         sprav=1, dzherelo="останній номер", storinky="1-1")).ok
        tekyy.append(str(d))
    env = OO.opysy_read_many(OO.ReadManyArgs(dirs=tekyy, language="uk"))
    assert env.ok, env
    stany = {Path(r["dir"]).name: r["stan"] for r in env.data["opysy"]}
    assert stany["tekst"] == "hotovo" and stany["skan"] == "postavleno", stany
    assert len(vyklyky) == 1 and env.data["zakhody"][0]["tek"] == 1
