"""🗺 Місця з GEDCOM (#51, перший етап): координати з `PLAC.MAP.LATI/LONG` з
`coords_source: gedcom`, мова латинської назви не `en` навмання, помітна порожня
мапа. Нові поля місця, поки порожні, у картку не пишуться."""
from __future__ import annotations

from pathlib import Path

import pytest

from nyshporka.canon import check as C
from nyshporka.core import workspace as W
from nyshporka.ids import place_id
from nyshporka.models import Place
from nyshporka.storage.files import read_place, write_entity

GED = """0 HEAD
1 GEDC
2 VERS 5.5.1
1 CHAR UTF-8
0 @I1@ INDI
1 NAME Іван /Коваль/
1 SEX M
1 BIRT
2 DATE 1850
2 PLAC Kraków, Galicia, Austria
3 MAP
4 LATI N50.0614
4 LONG E19.9366
1 RESI
2 DATE 1880
2 PLAC Kraków, Galicia, Austria
3 MAP
4 LATI N50.5
4 LONG E19.9
1 DEAT
2 DATE 1900
2 PLAC Chicago, Illinois, USA
3 MAP
4 LATI 41.8781
4 LONG W87.6298
1 BURI
2 PLAC Буенос-Айрес
3 MAP
4 LATI N95.0
4 LONG E10.0
1 CENS
2 DATE 1890
2 PLAC Київ, Україна
0 TRLR
"""


@pytest.fixture
def gspace(tmp_path: Path) -> Path:
    pytest.importorskip("ged4py")
    (tmp_path / W.MARKER).write_text('[workspace]\nschema = 1\nname = "t"\n', encoding="utf-8")
    W.use(W.Workspace(root=tmp_path, name="t", origin="test"))
    return tmp_path


def _import(root: Path, text: str = GED):  # type: ignore[no-untyped-def]
    from nyshporka.canon import gedcom as G

    path = root / "incoming" / "tree.ged"
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return G.import_file(root, path, G.Options())


def _place(root: Path, n: int) -> Place:
    return read_place(root / "data" / "canonical" / "places" / f"{place_id(n)}.md")


def test_map_coordinates_come_with_their_source(gspace: Path) -> None:
    rep = _import(gspace)
    krakow, chicago, buenos, kyiv = (_place(gspace, n) for n in (1, 2, 3, 4))
    assert krakow.coords == pytest.approx((50.0614, 19.9366)), "перша точка з кількох"
    assert (krakow.coords_source, krakow.coords_checked) == ("gedcom", False)
    assert chicago.coords == pytest.approx((41.8781, -87.6298)), "W — від'ємна довгота"
    assert buenos.coords is None and buenos.coords_source is None, "широта 95 — не точка"
    assert kyiv.coords is None
    assert (rep.places_with_coords, rep.coords_invalid, rep.coords_conflicts) == (2, 1, 1)


def test_a_latin_name_is_not_english_by_default(gspace: Path) -> None:
    _import(gspace)
    assert _place(gspace, 1).name_variants == {"pl": "Kraków"}
    assert _place(gspace, 2).name_variants == {}, "мову «Chicago» не вгадати — не пишемо"
    assert _place(gspace, 4).name_variants == {"uk": "Київ"}


def test_empty_coordinate_fields_stay_out_of_the_card(gspace: Path) -> None:
    _import(gspace)
    root = gspace / "data" / "canonical" / "places"
    assert "coords_source: gedcom" in (root / f"{place_id(1)}.md").read_text(encoding="utf-8")
    kyiv = (root / f"{place_id(4)}.md").read_text(encoding="utf-8")
    assert "coords_source" not in kyiv and "coords_checked" not in kyiv


def test_check_rejects_a_point_off_the_earth(gspace: Path) -> None:
    _import(gspace)
    path = gspace / "data" / "canonical" / "places" / f"{place_id(4)}.md"
    write_entity(path, _place(gspace, 4).model_copy(update={"coords": (120.0, 30.0)}))
    other = gspace / "data" / "canonical" / "places" / f"{place_id(3)}.md"
    write_entity(other, _place(gspace, 3).model_copy(update={"coords_checked": True}))
    codes = {(i.severity, i.code, i.where) for i in C.check(gspace).issues}
    assert ("ERROR", "coords_range", place_id(4)) in codes
    assert ("WARN", "coords_source", place_id(3)) in codes


@pytest.mark.parametrize("public", [False, True])
def test_an_empty_map_says_so_and_privately_where_to_add(gspace: Path, public: bool) -> None:
    from nyshporka.site import build as B

    _import(gspace, GED.replace("3 MAP\n4 LATI N50.0614\n4 LONG E19.9366\n", "")
            .replace("3 MAP\n4 LATI N50.5\n4 LONG E19.9\n", "")
            .replace("3 MAP\n4 LATI 41.8781\n4 LONG W87.6298\n", ""))
    page = (B.build(gspace, public=public, html=False).out / "docs" / "places-map.md"
            ).read_text(encoding="utf-8")
    assert "Мапа порожня" in page
    assert ("nysh canon index" in page) is (not public)


def test_a_map_with_points_has_no_empty_notice(gspace: Path) -> None:
    from nyshporka.site import build as B

    _import(gspace)
    page = (B.build(gspace, public=False, html=False).out / "docs" / "places-map.md"
            ).read_text(encoding="utf-8")
    assert "Мапа порожня" not in page


def _with_key(root: Path, n: int, qid: str) -> None:
    path = root / "data" / "canonical" / "places" / f"{place_id(n)}.md"
    write_entity(path, _place(root, n).model_copy(update={"qid": qid}))


def test_a_place_without_a_key_has_the_old_card(gspace: Path) -> None:
    _import(gspace)
    card = gspace / "data" / "canonical" / "places" / f"{place_id(1)}.md"
    assert "qid" not in card.read_text(encoding="utf-8")
    _with_key(gspace, 1, "Q31487")
    assert "qid: Q31487" in card.read_text(encoding="utf-8") and _place(gspace, 1).qid == "Q31487"


def test_check_knows_a_bad_key_and_two_cards_of_one_place(gspace: Path) -> None:
    _import(gspace)
    for n, qid in ((1, "Q31487"), (2, "Краків"), (3, "p:pl-simc-0972192"), (4, "Q31487")):
        _with_key(gspace, n, qid)
    found = {(i.severity, i.code, i.where) for i in C.check(gspace).issues
             if i.code.startswith("place_")}
    assert found == {("ERROR", "place_key", place_id(2)), ("INFO", "place_twin", place_id(1))}


def test_the_base_knows_the_key(gspace: Path) -> None:
    import sqlite3

    from nyshporka.storage.reindex import reindex

    _import(gspace)
    _with_key(gspace, 1, "Q31487")
    con = sqlite3.connect(reindex(gspace).sqlite_path)
    try:
        rows = dict(con.execute("SELECT id, qid FROM places"))
    finally:
        con.close()
    assert rows[place_id(1)] == "Q31487" and rows[place_id(2)] is None


@pytest.mark.parametrize("public", [False, True])
def test_the_key_is_for_the_program_and_not_for_the_site(gspace: Path, public: bool) -> None:
    from nyshporka.site import build as B

    _import(gspace)
    _with_key(gspace, 1, "Q31487")
    docs = B.build(gspace, public=public, html=False).out / "docs"
    text = "\n".join(f.read_text(encoding="utf-8") for f in docs.rglob("*")
                     if f.suffix in (".md", ".json", ".geojson"))
    assert "Kraków" in text and "Q31487" not in text
