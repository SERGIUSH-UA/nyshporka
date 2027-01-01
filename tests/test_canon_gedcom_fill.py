"""📚 Дописати джерела й медіа дерева в канон, засіяний без них (#46, `--backfill-sources`).

Мірило — сам засів: канон, засіяний без джерел і дописаний, дорівнює засіяному одразу з
ними. Поруч — чого дописування не сміє: чіпати ручні правки, дублювати на повторі й
класти цитату дерева під виправлений факт."""
from __future__ import annotations

from pathlib import Path

import pytest
from test_canon_gedcom_sources import GED as SOURCES

from nyshporka import ops as O
from nyshporka.canon import check as C
from nyshporka.canon import gedcom as G
from nyshporka.canon.gedcom_fill import append, fill
from nyshporka.core import workspace as W
from nyshporka.ids import family_id, person_id
from nyshporka.storage.files import read_entity, read_person

GED = SOURCES.replace("0 @I2@ INDI\n", """1 OBJE @O1@
0 @I2@ INDI
""").replace("2 DATE 1880\n", "2 DATE 1880\n2 OBJE @O2@\n").replace("0 @F1@ FAM\n", """0 @O1@ OBJE
1 FILE
2 FORM jpg
1 TITL Портрет: Іван
1 _OID aaa-1
0 @O2@ OBJE
1 FILE
2 FORM jpg
1 TITL Свідоцтво
0 @F1@ FAM
""")


@pytest.fixture
def gspace(tmp_path: Path) -> Path:
    pytest.importorskip("ged4py")
    return _space(tmp_path)


def _space(root: Path) -> Path:
    root.mkdir(exist_ok=True)
    (root / W.MARKER).write_text('[workspace]\nschema = 1\nname = "t"\n', encoding="utf-8")
    W.use(W.Workspace(root=root, name="t", origin="test"))
    return root


def _seed(root: Path, **kw: object) -> Path:
    path = root / "incoming" / "tree.ged"
    path.parent.mkdir(exist_ok=True)
    path.write_text(GED, encoding="utf-8")
    G.import_file(root, path, G.Options(**kw))  # type: ignore[arg-type]
    return path


def _bare(root: Path) -> Path:
    return _seed(root, import_sources=False, import_media=False)


def _cards(root: Path) -> dict[str, bytes]:
    base = root / "data" / "canonical"
    return {p.relative_to(base).as_posix(): p.read_bytes() for p in base.rglob("*.md")}


def _person(root: Path, n: int) -> Path:
    return root / "data" / "canonical" / "persons" / f"{person_id(n)}.md"


def test_a_filled_canon_equals_one_seeded_with_sources(gspace: Path) -> None:
    ged = _bare(gspace)
    bare = _cards(gspace)
    dry = fill(W.workspace(), ged, dry_run=True)
    assert not dry.written and _cards(gspace) == bare, "--dry-run нічого не пише"
    rep = fill(W.workspace(), ged)
    assert rep.written and not rep.skipped and not rep.unmatched and not rep.unverified_file
    assert (rep.updated, rep.sources, rep.citations, rep.media) == (3, 3, 5, 2)
    assert {**dry.as_dict(), "written": True} == rep.as_dict()
    got = _cards(gspace)

    other = _space(gspace / "other")
    _seed(other, import_sources=True)
    want = _cards(other)
    assert got.keys() == want.keys()
    for name in want.keys() - {"sources/S_GEDCOM.md"}:          # там час файлу (`fetched`)
        assert got[name] == want[name], name
    W.use(W.Workspace(root=gspace, name="t", origin="test"))
    assert C.check(gspace).ok

    again = fill(W.workspace(), ged)
    assert (again.updated, again.already, again.sources) == (0, 3, 0)
    assert _cards(gspace) == got, "повтор нічого не міняє"


def test_manual_edits_stay_byte_for_byte(gspace: Path) -> None:
    ged = _bare(gspace)
    path = _person(gspace, 1)
    text = path.read_text(encoding="utf-8").replace("sex: M\n", "sex: M  # звірено\n")
    text = text.rstrip("\n") + "\n\nКоваль зі слободи --- так у сповідці.\n"
    path.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
    before = path.read_text(encoding="utf-8").splitlines()
    fill(W.workspace(), ged)
    blob = path.read_bytes()
    assert b"\n" not in blob.replace(b"\r\n", b""), "кінці рядків картки ті самі"
    after = iter(blob.decode("utf-8").splitlines())
    gone = [row for row in before if row != "media: []" and row not in after]
    assert not gone, "кожен рядок картки на місці й у тому самому порядку"
    assert "Джерела з дерева" in blob.decode("utf-8").split("так у сповідці.")[1]


def test_a_corrected_fact_gets_no_tree_citation(gspace: Path) -> None:
    """🪤 Дату смерті виправлено за метрикою: цитата дерева під нею твердила б чуже."""
    ged = _bare(gspace)
    path = _person(gspace, 1)
    path.write_text(path.read_text(encoding="utf-8").replace("'1870'", "'1871'"), encoding="utf-8")
    rep = fill(W.workspace(), ged)
    assert [s.id for s in rep.unmatched] == [person_id(1)] and "1870" in rep.unmatched[0].why
    facts = {f.type: f for f in read_person(path).facts}
    assert [c.source_id for c in facts["death"].citations] == ["S_GEDCOM"]
    assert len(facts["birth"].citations) == 3


def test_a_card_that_does_not_match_is_left_alone(gspace: Path) -> None:
    ged = _bare(gspace)
    path = _person(gspace, 1)
    path.write_text(path.read_text(encoding="utf-8").replace("'1800'", "'1812'"), encoding="utf-8")
    before = path.read_bytes()
    rep = fill(W.workspace(), ged)
    assert {s.id for s in rep.skipped} == {person_id(1), family_id(1)}
    assert path.read_bytes() == before


def test_a_source_card_of_the_researcher_is_not_cited_as_the_tree_one(gspace: Path) -> None:
    ged = _bare(gspace)
    sid = "S_ANC_S1"
    mine = gspace / "data" / "canonical" / "sources" / f"{sid}.md"
    mine.write_text(f"---\nid: {sid}\ntype: archive\ntitle: Моя картка\n---\n", encoding="utf-8")
    before = mine.read_bytes()
    rep = fill(W.workspace(), ged)
    assert sid in {s.id for s in rep.skipped} and mine.read_bytes() == before
    assert all(f"source_id: {sid}" not in b.decode("utf-8") for b in _cards(gspace).values())


def test_the_main_photo_chosen_in_the_canon_stays_main(gspace: Path) -> None:
    ged = _bare(gspace)
    path = _person(gspace, 1)
    text = path.read_text(encoding="utf-8")
    assert "media: []\n" in text
    path.write_text(text.replace("media: []\n", "media:\n- path: data/source/me.jpg\n"
                                                "  type: photo\n  primary: true\n"),
                    encoding="utf-8")
    fill(W.workspace(), ged)
    media = read_person(path).media
    assert [m.primary for m in media] == [True, False] and media[0].path == "data/source/me.jpg"


def test_the_op_reports_and_refuses_a_newer_export(gspace: Path) -> None:
    ged = _bare(gspace)
    env = O.call("canon.import", {"file": str(ged), "backfill_sources": True, "dry_run": True})
    assert env.ok and env.data["citations"] == 5 and "dry_run" in {w.code for w in env.warnings}
    both = O.call("canon.import", {"file": str(ged), "backfill_sources": True,
                                   "backfill_source_id": True})
    assert not both.ok
    ged.write_text(GED.replace("0 TRLR", "0 @I3@ INDI\n1 NAME Петро /Коваль/\n0 TRLR"),
                   encoding="utf-8")
    newer = O.call("canon.import", {"file": str(ged), "backfill_sources": True})
    assert not newer.ok and "не той файл" in str(newer.error)


@pytest.mark.parametrize("field", [
    "media: []\n", "media: []  # порожньо\n", "media:\n", "", "media:\n- path: a\n",
    "media:\n  - path: a\n    caption: 'два\n\n      рядки'\n\n  # далі\n", "media: null\n"])
@pytest.mark.parametrize("last", [False, True])
def test_items_are_added_to_any_way_the_field_is_written(field: str, last: bool) -> None:
    import yaml

    text = f"---\nid: I1\n{field}{'' if last else 'sex: M  # звірено' + chr(10)}---\n\nТіло.\n"
    new = {"path": "b", "caption": "рядок: «один»\nдругий"}
    got = append(text.encode("utf-8"), {("media",): [new]}, "### Ще\n\n- [[S_1]]")
    assert got is not None
    was = yaml.safe_load(text.split("---\n")[1])
    now = yaml.safe_load(got.decode("utf-8").split("---\n")[1])
    assert now == {**was, "media": [*(was.get("media") or []), new]}
    assert got.decode("utf-8").endswith("---\n\nТіло.\n\n### Ще\n\n- [[S_1]]\n")
    assert ("# звірено" in got.decode("utf-8")) is not last


def test_a_flow_list_is_refused_rather_than_rewritten() -> None:
    text = "---\nid: I1\nmedia: [{path: a}]\n---\n"
    assert append(text.encode("utf-8"), {("media",): [{"path": "b"}]}) is None


def test_the_living_stay_off_the_public_site_after_the_fill(gspace: Path) -> None:
    """Дописане не відкриває прихованих: джерело, яке цитує лише живий, на сайт не йде."""
    from nyshporka.site import build as B

    living = GED.replace("0 TRLR", "0 @S7@ SOUR\n1 TITL Витяг Тестової 1985\n0 @I3@ INDI\n"
                                   "1 NAME Оксана /Тестова/\n1 BIRT\n2 DATE 1985\n2 SOUR @S7@\n"
                                   "0 TRLR")
    path = gspace / "incoming" / "tree.ged"
    path.parent.mkdir()
    path.write_text(living, encoding="utf-8")
    G.import_file(gspace, path, G.Options(import_media=False))
    assert fill(W.workspace(), path).written
    assert read_entity(_person(gspace, 3), type(read_person(_person(gspace, 1)))).private
    rep = B.build(gspace, public=True, html=False)
    text = "\n".join(f.read_text(encoding="utf-8") for f in rep.out.rglob("*")
                     if f.suffix in (".md", ".json"))
    assert "Коваль" in text and "Тестов" not in text and "S_ANC_S7" not in text
