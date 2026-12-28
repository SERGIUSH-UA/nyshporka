"""🖼 Медіа родини з GEDCOM (#47): фото й свідоцтво під шлюбом лягають у картку одного з
подружжя, бо в картки родини поля медіа немає.

🔴 Дата шлюбу — відомість про всю родину. Поки живий хоч хтось із неї — другий із
подружжя чи дитина, — сайт показує таке медіа за правилами живих."""
from __future__ import annotations

from pathlib import Path

import pytest

from nyshporka.core import workspace as W
from nyshporka.ids import person_id
from nyshporka.models import MediaRef, NameVariant, Person
from nyshporka.models.common import is_family_media
from nyshporka.site import build as B
from nyshporka.storage.files import read_person
from nyshporka.storage.tree_graph import _select_photo

HUSBAND, WIFE = "1 HUSB @I1@\n", "1 WIFE @I2@\n"


def _ged(*, husband_dead: bool = True, wife_dead: bool = True, child_dead: bool = True,
         spouses: str = HUSBAND + WIFE) -> str:
    def person(n: int, name: str, born: int, dead: bool, link: str) -> str:
        return (f"0 @I{n}@ INDI\n1 NAME {name}\n1 BIRT\n2 DATE {born}\n"
                + ("1 DEAT\n2 DATE 1995\n" if dead else "") + link)

    return ("""0 HEAD
1 SOUR Ancestry.com Family Trees
1 GEDC
2 VERS 5.5.1
1 CHAR UTF-8
0 @O1@ OBJE
1 FILE https://example.org/svidotstvo.pdf
2 FORM pdf
2 TITL Свідоцтво про шлюб
1 DATE 14 FEB 1969
1 _OID CERT-1
"""
            + person(1, "Іван /Коваль/", 1948, husband_dead, "1 FAMS @F1@\n" if HUSBAND in spouses
                     else "")
            + person(2, "Марія /Гончар/", 1949, wife_dead, "1 FAMS @F1@\n" if WIFE in spouses
                     else "")
            + person(3, "Петро /Коваль/", 1970, child_dead, "1 FAMC @F1@\n")
            + "0 @F1@ FAM\n" + spouses + """1 CHIL @I3@
1 OBJE
2 FILE https://example.org/rodyna.jpg
2 TITL Фото подружжя
2 _PRIM Y
1 MARR
2 DATE 14 FEB 1969
2 OBJE @O1@
0 TRLR
""")


@pytest.fixture
def gspace(tmp_path: Path) -> Path:
    pytest.importorskip("ged4py")
    (tmp_path / W.MARKER).write_text('[workspace]\nschema = 1\nname = "t"\n', encoding="utf-8")
    W.use(W.Workspace(root=tmp_path, name="t", origin="test"))
    return tmp_path


def _import(root: Path, text: str, **kw: object):  # type: ignore[no-untyped-def]
    from nyshporka.canon import gedcom as G

    path = root / "incoming" / "tree.ged"
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return G.import_file(root, path, G.Options(**kw))  # type: ignore[arg-type]


def _media(root: Path, n: int) -> list[MediaRef]:
    return read_person(root / "data" / "canonical" / "persons" / f"{person_id(n)}.md").media


@pytest.mark.parametrize(("living", "owner"), [
    ({}, 1),
    ({"husband_dead": False}, 1),
    ({"wife_dead": False}, 2),
    ({"child_dead": False}, 1),
    ({"spouses": WIFE}, 2),
])
def test_family_media_goes_to_one_spouse_the_living_first(
        gspace: Path, living: dict, owner: int) -> None:
    rep = _import(gspace, _ged(**living))
    assert [m.caption for m in _media(gspace, owner)] == [
        "Свідоцтво про шлюб · 14 FEB 1969 (родина, подія: шлюб)", "Фото подружжя (родина)"]
    assert not _media(gspace, 3 - owner) and not _media(gspace, 3)
    assert not any(m.primary for m in _media(gspace, owner)), "фото родини — не портрет"
    assert dict(rep.media) == dict(rep.media_refs) == {"родина": 2}
    assert rep.tags["OBJE"].card == 1 and not rep.tags["OBJE"].skipped


def test_a_family_without_spouses_says_why_its_media_is_skipped(gspace: Path) -> None:
    rep = _import(gspace, _ged(spouses=""))
    assert not any(_media(gspace, n) for n in (1, 2, 3))
    assert rep.tags["OBJE"].skipped == {
        "у родини немає подружжя: нема картки, куди покласти медіа": 1}
    assert rep.subtags_skipped["OBJE"] == 1


def test_no_media_says_why_family_media_is_skipped(gspace: Path) -> None:
    rep = _import(gspace, _ged(), import_media=False)
    assert rep.tags["OBJE"].skipped == {"імпорт з --no-media": 1}


def test_a_family_photo_is_not_the_portrait_in_the_tree() -> None:
    def shown(*media: MediaRef) -> str | None:
        return _select_photo(Person(id="I9001", names=[NameVariant(form="Іван", primary=True)],
                                    media=list(media)))["url"]

    family = MediaRef(url="https://example.org/f.jpg", caption="Фото (родина, подія: шлюб)")
    own = MediaRef(url="https://example.org/p.jpg", caption="Портрет")
    assert shown(family) is None and shown(family, own) == own.url
    assert shown(family.model_copy(update={"primary": True}), own) == own.url
    assert not is_family_media(MediaRef(caption="родина Ковалів, 1905"))
    assert not is_family_media(MediaRef(caption="Уся родина на подвір'ї"))


def test_the_primary_photo_is_the_one_in_the_tree() -> None:
    media = [MediaRef(url="https://example.org/1.jpg"),
             MediaRef(external_id="ANC:1", primary=True),
             MediaRef(url="https://example.org/2.jpg", primary=True)]
    who = Person(id="I9001", names=[NameVariant(form="Іван", primary=True)], media=media)
    assert _select_photo(who)["url"] == "https://example.org/2.jpg"


#: Сліди медіа родини на сайті: адреси, підписи, дата шлюбу.
TRACES = ("rodyna.jpg", "svidotstvo.pdf", "Фото подружжя", "Свідоцтво про шлюб", "14 FEB 1969")


def _site(root: Path, *, public: bool, private: str = "") -> str:
    config = root / "data" / "site" / "site.yml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text("languages: [uk]\n" + private, encoding="utf-8")
    html = B.build(root, public=public, html=True).out / "html"
    return "\n".join(f.read_text(encoding="utf-8") for f in html.rglob("*")
                     if f.is_file() and f.suffix in (".html", ".json", ".geojson"))


@pytest.mark.parametrize("public", [False, True])
def test_family_media_of_the_dead_is_on_the_site(gspace: Path, public: bool) -> None:
    _import(gspace, _ged())
    text = _site(gspace, public=public)
    assert [x for x in TRACES if x not in text] == []


@pytest.mark.parametrize("public", [False, True])
@pytest.mark.parametrize("living", ["husband_dead", "wife_dead", "child_dead"])
def test_family_media_with_a_living_member_stays_off_the_site(
        gspace: Path, living: str, public: bool) -> None:
    _import(gspace, _ged(**{living: False}))
    text = _site(gspace, public=public)
    assert "Коваль" in text
    assert [x for x in TRACES if x in text] == []


@pytest.mark.parametrize("public", [False, True])
def test_a_family_photo_marked_primary_does_not_leak_through_the_tree(
        gspace: Path, public: bool) -> None:
    from nyshporka.storage.files import write_entity

    _import(gspace, _ged(child_dead=False))
    path = gspace / "data" / "canonical" / "persons" / f"{person_id(1)}.md"
    p = read_person(path)
    write_entity(path, p.model_copy(update={
        "media": [m.model_copy(update={"primary": True}) for m in p.media]}))
    assert [x for x in TRACES if x in _site(gspace, public=public)] == []


def test_media_true_shows_the_family_scan_without_its_caption(gspace: Path) -> None:
    """Дата шлюбу батьків живої дитини — у підписі, а він лише разом із `notes`."""
    _import(gspace, _ged(child_dead=False))
    text = _site(gspace, public=False, private="private:\n  media: true\n")
    assert "rodyna.jpg" in text and "svidotstvo.pdf" in text
    assert "14 FEB 1969" not in text and "Свідоцтво про шлюб" not in text


@pytest.mark.parametrize("public", [False, True])
def test_a_marriage_linked_from_one_side_is_still_the_marriage_of_the_living(
        gspace: Path, public: bool) -> None:
    """🔴 `FAM.HUSB` є, а `FAMS` у чоловіка немає: дата шлюбу батьків живої дитини не виходить."""
    _import(gspace, _ged(child_dead=False).replace("1 DEAT\n2 DATE 1995\n1 FAMS @F1@\n",
                                                   "1 DEAT\n2 DATE 1995\n", 1))
    assert not read_person(gspace / "data" / "canonical" / "persons"
                           / f"{person_id(1)}.md").spouse_families
    assert _media(gspace, 1), "медіа родини — у картці чоловіка"
    assert [x for x in TRACES if x in _site(gspace, public=public)] == []


def test_a_photo_of_the_person_and_the_family_is_still_the_portrait(gspace: Path) -> None:
    """Той самий файл і в особи, і в родини — портрет, хоч підпис називає й родину."""
    _import(gspace, _ged().replace("1 FAMS @F1@\n", """1 OBJE
2 FILE https://example.org/rodyna.jpg
2 TITL Фото подружжя
1 FAMS @F1@
""", 1))
    who = read_person(gspace / "data" / "canonical" / "persons" / f"{person_id(1)}.md")
    assert "Фото подружжя (особа; родина)" in [m.caption for m in who.media]
    assert _select_photo(who)["url"] == "https://example.org/rodyna.jpg"


def test_the_public_site_has_no_caption_when_a_child_is_living(gspace: Path) -> None:
    """Підпис власного фото померлого називає рідних не гірше за нотатку картки."""
    ged = _ged(child_dead=False).replace("1 FAMS @F1@\n", """1 OBJE
2 FILE https://example.org/portret.jpg
2 TITL З сином Петром, вул. Лугова 7
1 FAMS @F1@
""", 1)
    _import(gspace, ged)
    text = _site(gspace, public=True)
    assert "portret.jpg" in text and "Лугова" not in text
