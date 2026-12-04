"""🔗 ID записів GEDCOM в `aliases` (#44): зв'язок «ця картка = той запис у
програмі родоводу» переживає засів, картку знаходить пошук за цим ID, база роду
тримає його таблицею, а відкритий сайт його не друкує."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from test_site import _p, _w, space  # noqa: F401

from nyshporka import ops as O
from nyshporka.core import workspace as W
from nyshporka.ids import family_id, person_id
from nyshporka.models import Family
from nyshporka.site import build as B
from nyshporka.storage.files import read_family, read_person
from nyshporka.storage.reindex import reindex

# MyHeritage сам пише префікс у RIN (`MH:I1`) — xref `@I1@` з префіксом дає те саме.
GED = """0 HEAD
1 SOUR MYHERITAGE
2 NAME MyHeritage Family Tree Builder
1 GEDC
2 VERS 5.5.1
1 CHAR UTF-8
0 @I1@ INDI
1 NAME Іван /Коваль/
1 SEX M
1 BIRT
2 DATE 1800
1 FAMS @F1@
1 RIN MH:I1
1 _UID 3F2504E0-4F89-11D3-9A0C-0305E82C3301
1 REFN 123
1 EXID KWCB-QS8
2 TYPE https://www.familysearch.org/
0 @I2@ INDI
1 NAME Марія /Коваль/
1 SEX F
1 FAMS @F1@
1 _UID
0 @F1@ FAM
1 HUSB @I1@
1 WIFE @I2@
1 _UID F00D
0 TRLR
"""


@pytest.fixture
def gspace(tmp_path: Path) -> Path:
    pytest.importorskip("ged4py")
    (tmp_path / W.MARKER).write_text('[workspace]\nschema = 1\nname = "t"\n', encoding="utf-8")
    W.use(W.Workspace(root=tmp_path, name="t", origin="test"))
    return tmp_path


def _ged(root: Path, text: str = GED) -> Path:
    path = root / "incoming" / "tree.ged"
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _card(root: Path, kind: str, n: int) -> list[str]:
    canonical = root / "data" / "canonical"
    if kind == "persons":
        return read_person(canonical / kind / f"{person_id(n)}.md").aliases
    return read_family(canonical / kind / f"{family_id(n)}.md").aliases


def test_every_record_id_goes_to_aliases_once(gspace: Path) -> None:
    from nyshporka.canon import gedcom as G

    rep = G.import_file(gspace, _ged(gspace))
    assert rep.alias_prefix == "MH", "префікс — з HEAD.SOUR"
    assert _card(gspace, "persons", 1) == [
        "MH:I1", "UID:3F2504E0-4F89-11D3-9A0C-0305E82C3301", "MH:REFN:123",
        "EXID:https://www.familysearch.org/:KWCB-QS8"], "RIN MH:I1 не дублює xref"
    assert _card(gspace, "persons", 2) == ["MH:I2"]
    assert _card(gspace, "families", 1) == ["MH:F1", "UID:F00D"]
    assert dict(rep.source_ids) == {"xref": 3, "UID": 2, "REFN": 1, "EXID": 1}
    uid = rep.tags["_UID"]
    assert (uid.card, uid.skipped) == (2, {"ID без значення": 1}), "порожній ID — пропуск"
    assert rep.tags["EXID"].card == rep.tags["REFN"].card == 1


def test_no_source_id_keeps_the_old_import(gspace: Path) -> None:
    from nyshporka.canon import gedcom as G

    rep = G.import_file(gspace, _ged(gspace), G.Options(save_source_id=False))
    assert rep.alias_prefix == "GED", "без ID записів префікс як раніше, не з HEAD"
    assert _card(gspace, "persons", 1) == ["GED:MH:I1"]
    assert _card(gspace, "families", 1) == []
    assert not rep.source_ids.get("xref")
    assert set(rep.tags["_UID"].skipped) == {"ID запису в чужій програмі: імпорт з --no-source-id"}


def test_an_explicit_prefix_wins_over_the_header(gspace: Path) -> None:
    from nyshporka.canon import gedcom as G

    G.import_file(gspace, _ged(gspace), G.Options(alias_prefix="T"))
    assert _card(gspace, "persons", 1)[:3] == ["T:I1", "T:MH:I1",
                                               "UID:3F2504E0-4F89-11D3-9A0C-0305E82C3301"]


@pytest.mark.parametrize(("program", "prefix"), [
    ("Ancestry.com Family Trees", "ANC"), ("MYHERITAGE", "MH"),
    ("FamilySearch Family Tree", "FS"), ("Gramps 5.2", "GRAMPS"),
    ("RootsMagic", "GED"), ("", "GED"),
])
def test_program_prefix(program: str, prefix: str) -> None:
    pytest.importorskip("ged4py")
    from nyshporka.canon import gedcom as G

    assert G.program_prefix(program) == prefix


def test_the_op_takes_the_prefix_from_the_header_and_reports_ids(gspace: Path) -> None:
    env = O.call("canon.import", {"file": str(_ged(gspace)), "dry_run": True})
    assert env.ok and env.data["alias_prefix"] == "MH"
    assert env.data["source_ids"]["xref"] == 3
    env = O.call("canon.import", {"file": str(_ged(gspace)), "save_source_id": False,
                                  "dry_run": True})
    assert env.data["alias_prefix"] == "GED" and "xref" not in env.data["source_ids"]


def test_card_search_finds_a_family_by_alias(space: Path) -> None:  # noqa: F811
    _w(space, "families", Family(id="F9001", husband="I9001", wife="I9002",
                                 children=["I9003"], aliases=["ANC:F123456789"]))
    env = O.call("canon.cards", {"q": "anc:f123456789"})
    assert env.ok and [r["id"] for r in env.data["rows"]] == ["F9001"]


def test_the_family_db_holds_aliases(space: Path) -> None:  # noqa: F811
    _w(space, "persons", _p("I9001", "Іван", "Тестовий", "M", born="1850", died="1910",
                            spouse_families=["F9001"], aliases=["ANC:I1", "UID:AB"]))
    _w(space, "families", Family(id="F9001", husband="I9001", wife="I9002",
                                 children=["I9003"], aliases=["ANC:F1"]))
    reindex(space)
    con = sqlite3.connect(space / "data" / "derived" / "nyshporka.sqlite")
    try:
        rows = con.execute("SELECT card_id, kind, alias FROM aliases ORDER BY alias").fetchall()
    finally:
        con.close()
    assert rows == [("F9001", "family", "ANC:F1"), ("I9001", "person", "ANC:I1"),
                    ("I9001", "person", "UID:AB")]


def test_the_public_site_does_not_print_aliases(space: Path) -> None:  # noqa: F811
    _w(space, "persons", _p("I9001", "Іван", "Тестовий", "M", born="1850", died="1910",
                            spouse_families=["F9001"], aliases=["ANC:I777001"]))
    _w(space, "families", Family(id="F9001", husband="I9001", wife="I9002",
                                 children=["I9003"], aliases=["ANC:F777002"]))
    private = B.build(space, public=False, html=False).out / "docs"
    text = "\n".join(f.read_text(encoding="utf-8") for f in private.rglob("*.md"))
    assert "ANC:I777001" in text and "ANC:F777002" in text, "приватна версія їх показує"
    public = B.build(space, public=True, html=False).out / "docs"
    text = "\n".join(f.read_text(encoding="utf-8") for f in public.rglob("*")
                     if f.is_file() and f.suffix in (".md", ".json", ".geojson"))
    assert "777001" not in text and "777002" not in text


def test_a_file_with_xref_only_warns_that_ids_may_be_unstable(gspace: Path) -> None:
    bare = "\n".join(ln for ln in GED.splitlines()
                     if not ln.startswith(("1 RIN", "1 _UID", "1 REFN", "1 EXID", "2 TYPE")))
    env = O.call("canon.import", {"file": str(_ged(gspace, bare + "\n")), "dry_run": True})
    assert env.ok and "no_stable_ids" in {w.code for w in env.warnings}
    env = O.call("canon.import", {"file": str(_ged(gspace)), "dry_run": True})
    assert "no_stable_ids" not in {w.code for w in env.warnings}


def test_the_private_site_does_not_print_aliases_of_the_living(space: Path) -> None:  # noqa: F811
    _w(space, "persons", _p("I9004", "Оксана", "Тестова", "F", born="1975",
                            parent_family="F9002", private=True, aliases=["ANC:I777004"]))
    docs = B.build(space, public=False, html=False).out / "docs"
    text = "\n".join(f.read_text(encoding="utf-8") for f in docs.rglob("*")
                     if f.is_file() and f.suffix in (".md", ".json", ".geojson"))
    assert "Оксана" in text and "777004" not in text
