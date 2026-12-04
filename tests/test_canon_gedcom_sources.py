"""📚 Джерела дерева GEDCOM (#46, `--import-sources`): записи `SOUR`/`REPO` стають
картками `tree_source`, посилання під подією — цитатою факту поруч із цитатою на
сам файл, а посилання з імені, статі й самої особи — рядками тіла картки. Без
прапорця канон той самий, що й раніше."""
from __future__ import annotations

from pathlib import Path

import pytest

from nyshporka import ops as O
from nyshporka.canon import check as C
from nyshporka.core import workspace as W
from nyshporka.ids import family_id, person_id
from nyshporka.site import build as B
from nyshporka.storage.files import read_family, read_person, read_source

GED = """0 HEAD
1 SOUR Ancestry.com Family Trees
1 GEDC
2 VERS 5.5.1
1 CHAR UTF-8
0 @R1@ REPO
1 NAME Ancestry.com
0 @R2@ REPO
1 NAME Нікуди не веде
0 @S1@ SOUR
1 TITL 1900 United States Federal Census
1 AUTH Ancestry.com
1 PUBL Provo, UT, USA
1 REPO @R1@
1 _APID 1,7602::0
0 @S2@ SOUR
1 AUTH Лише автор
0 @I1@ INDI
1 NAME Іван /Коваль/
2 SOUR @S2@
3 PAGE запис про ім'я
1 SEX M
2 SOUR @S2@
1 BIRT
2 DATE 1800
2 SOUR @S1@
3 PAGE Year: 1900;
4 CONC  Roll: 12
4 CONT Page: 3
3 DATA
4 DATE 1 JUN 1900
4 TEXT Born abt 1800
4 WWW https://www.ancestry.com/x
3 QUAY 3
3 _APID 1,7602::123
2 SOUR Сімейна  Біблія
1 DEAT
2 DATE 1870
2 SOUR @S1@
3 QUAY 0
2 SOUR сімейна біблія
1 SOUR @S1@
2 PAGE про особу загалом
1 FAMS @F1@
0 @I2@ INDI
1 NAME Марія /Коваль/
1 SEX F
1 FAMS @F1@
1 DEAT
2 DATE 1880
2 SOUR @S9@
0 @F1@ FAM
1 HUSB @I1@
1 WIFE @I2@
1 MARR
2 DATE 1825
2 SOUR @S1@
3 PAGE шлюб
1 SOUR @S2@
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


def _import(root: Path, **kw: object):  # type: ignore[no-untyped-def]
    from nyshporka.canon import gedcom as G

    return G.import_file(root, _ged(root), G.Options(**kw))  # type: ignore[arg-type]


def _canon(root: Path) -> Path:
    return root / "data" / "canonical"


def test_without_the_flag_nothing_changes(gspace: Path) -> None:
    rep = _import(gspace)
    assert sorted(f.stem for f in (_canon(gspace) / "sources").glob("*.md")) == ["S_GEDCOM"]
    ivan = read_person(_canon(gspace) / "persons" / f"{person_id(1)}.md")
    assert all([c.source_id for c in f.citations] == ["S_GEDCOM"] for f in ivan.facts)
    assert "Джерела з дерева" not in ivan.notes
    assert rep.records_skipped["SOUR"] == 2 and rep.records_skipped["REPO"] == 2
    assert "--import-sources" in next(iter(rep.tags["SOUR"].skipped))
    assert (rep.tree_sources, rep.tree_citations, rep.tree_refs_listed) == (0, 0, 0)


def test_source_records_become_tree_source_cards(gspace: Path) -> None:
    rep = _import(gspace, import_sources=True)
    census = read_source(_canon(gspace) / "sources" / "S_ANC_S1.md")
    assert (census.type, census.title, census.authority, census.repository_ref, census.url) == (
        "tree_source", "1900 United States Federal Census", "Ancestry.com", "Ancestry.com", None)
    assert "[[S_GEDCOM]]" in census.notes and "Provo, UT, USA" in census.notes
    assert "1,7602::0" in census.notes
    assert read_source(_canon(gspace) / "sources" / "S_ANC_S2.md").title == "Лише автор"
    bible = read_source(_canon(gspace) / "sources" / "S_ANC_T1.md")
    assert bible.title == "Сімейна  Біблія", "однакові тексти — одна картка"
    assert not (_canon(gspace) / "sources" / "S_ANC_T2.md").exists()
    assert rep.tree_sources == 3
    assert "SOUR" not in rep.records_skipped
    assert rep.records_skipped["REPO"] == 1, "сховище, на яке ніхто не послався"
    assert "@S9@" in rep.broken_refs


def test_a_fact_keeps_the_file_citation_first_and_gets_the_tree_ones(gspace: Path) -> None:
    rep = _import(gspace, import_sources=True)
    ivan = read_person(_canon(gspace) / "persons" / f"{person_id(1)}.md")
    birth = next(f for f in ivan.facts if f.type == "birth")
    gedcom, census, bible = birth.citations
    assert gedcom.source_id == "S_GEDCOM"
    assert census.source_id == "S_ANC_S1"
    assert census.page == "Year: 1900; Roll: 12\nPage: 3"
    assert census.quote == "Born abt 1800"
    assert census.confidence == "indirect", "QUAY 3 не дає direct: його дає лише звірка оком"
    assert "https://www.ancestry.com/x" in (census.note or "")
    assert "1,7602::123" in (census.note or "") and "не звірено" in (census.note or "")
    assert bible.source_id == "S_ANC_T1"
    death = next(f for f in ivan.facts if f.type == "death")
    assert [c.source_id for c in death.citations] == ["S_GEDCOM", "S_ANC_S1", "S_ANC_T1"]
    assert death.citations[1].confidence == "speculative", "QUAY 0"
    assert birth.status == "hypothesis", "джерела в дереві самі статусу не дають"
    fam = read_family(_canon(gspace) / "families" / f"{family_id(1)}.md")
    assert fam.facts[0].citations[1].page == "шлюб"
    assert rep.tree_citations == 5
    assert "SOUR" not in rep.subtags_skipped or rep.subtags_skipped["SOUR"] == 1  # @S9@


def test_record_name_and_sex_references_are_listed_in_the_body(gspace: Path) -> None:
    rep = _import(gspace, import_sources=True)
    ivan = read_person(_canon(gspace) / "persons" / f"{person_id(1)}.md")
    assert "### Джерела з дерева" in ivan.notes
    assert "- [[S_ANC_S1]] — про особу загалом" in ivan.notes
    assert "- ім'я «Іван Коваль»: [[S_ANC_S2]] — запис про ім'я" in ivan.notes
    assert "- стать: [[S_ANC_S2]]" in ivan.notes
    fam = read_family(_canon(gspace) / "families" / f"{family_id(1)}.md")
    assert "- [[S_ANC_S2]]" in fam.notes
    assert rep.tree_refs_listed == 4
    assert rep.tags["SOUR"].card == 2 and not rep.tags["SOUR"].skipped


def test_the_imported_canon_passes_the_check(gspace: Path) -> None:
    _import(gspace, import_sources=True)
    report = C.check(gspace)
    assert report.ok, [i for i in report.issues if i.severity == "ERROR"]
    assert not [i for i in report.issues if i.code == "wikilink"]
    assert not [i for i in report.issues if i.code == "tree_only"], "hypothesis — не confirmed"


def test_trust_tree_facts_resting_on_the_tree_alone_are_noted(gspace: Path) -> None:
    _import(gspace, import_sources=True, trust_tree=True)
    report = C.check(gspace)
    tree_only = [i for i in report.issues if i.code == "tree_only"]
    assert tree_only and {i.severity for i in tree_only} == {"INFO"}
    assert not [i for i in report.issues if i.code == "weak_confirmed"]


def test_the_op_takes_the_flag(gspace: Path) -> None:
    env = O.call("canon.import", {"file": str(_ged(gspace)), "import_sources": True,
                                  "dry_run": True})
    assert env.ok and env.data["tree_sources"] == 3 and env.data["tree_citations"] == 5
    assert not (_canon(gspace) / "sources").exists()


LIVING = GED.replace("0 TRLR\n", """0 @S3@ SOUR
1 TITL Школа 1967
0 @I3@ INDI
1 NAME Ганна /Коваль/
1 SEX F
1 BIRT
2 DATE 14 MAR 1967
2 SOUR @S3@
3 PAGE Year: 1967; School 1967
3 DATA
4 TEXT born 1967
0 TRLR
""")


def test_tree_citations_of_the_living_stay_off_the_private_site(gspace: Path) -> None:
    from nyshporka.canon import gedcom as G

    G.import_file(gspace, _ged(gspace, LIVING), G.Options(import_sources=True))
    hanna = read_person(_canon(gspace) / "persons" / f"{person_id(3)}.md")
    assert hanna.private
    html = B.build(gspace, public=False, html=True).out / "html"
    text = "\n".join(f.read_text(encoding="utf-8") for f in html.rglob("*")
                     if f.is_file() and f.suffix in (".html", ".json", ".geojson"))
    assert "Ганна Коваль" in text
    assert "1967" not in text


def test_dates_full_brings_back_the_sources_of_the_living(gspace: Path) -> None:
    from nyshporka.canon import gedcom as G
    from nyshporka.site import config as CFG

    G.import_file(gspace, _ged(gspace, LIVING), G.Options(import_sources=True))
    cfg = gspace / CFG.CONFIG
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text("languages: [uk]\nprivate:\n  dates: full\n", encoding="utf-8")
    html = B.build(gspace, public=False, html=True).out / "html"
    text = "\n".join(f.read_text(encoding="utf-8") for f in html.rglob("*.html"))
    assert "Школа 1967" in text


NAME_ONLY = GED.replace("0 TRLR\n", """0 @I3@ INDI
1 NAME Ганна /Коваль/
2 SOUR Свідоцтво 1967
1 SEX F
1 BIRT
2 DATE 14 MAR 1967
0 TRLR
""")


@pytest.mark.parametrize("public", [False, True])
def test_a_source_listed_only_in_the_body_of_the_living_stays_off_the_site(
        gspace: Path, public: bool) -> None:
    from nyshporka.canon import gedcom as G

    G.import_file(gspace, _ged(gspace, NAME_ONLY), G.Options(import_sources=True))
    assert "[[S_ANC_T" in read_person(_canon(gspace) / "persons" / f"{person_id(3)}.md").notes
    html = B.build(gspace, public=public, html=True).out / "html"
    text = "\n".join(f.read_text(encoding="utf-8") for f in html.rglob("*")
                     if f.is_file() and f.suffix in (".html", ".json", ".geojson"))
    assert "1967" not in text
