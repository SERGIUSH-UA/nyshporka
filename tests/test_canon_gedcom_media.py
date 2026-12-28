"""🖼 Медіа з GEDCOM (#47): записи `0 @O…@ OBJE` і посилання на них з особи, події
й цитати стають `media[]` особи — метаданими, без файлів (Ancestry файлів не
кладе). Нові поля `MediaRef`, поки порожні, у картку не пишуться."""
from __future__ import annotations

from pathlib import Path

import pytest

from nyshporka.canon import check as C
from nyshporka.core import workspace as W
from nyshporka.ids import person_id
from nyshporka.site import build as B
from nyshporka.storage.files import read_person

GED = """0 HEAD
1 SOUR Ancestry.com Family Trees
1 GEDC
2 VERS 5.5.1
1 CHAR UTF-8
0 @S1@ SOUR
1 TITL 1900 Census
0 @O1@ OBJE
1 FILE
2 FORM jpg
3 TYPE image
3 _MTYPE birthcertificate
2 TITL Свідоцтво про народження
1 _DSCR Копія
1 DATE 1900
1 PLAC Київ
1 _OID 1234-ABCD
0 @O2@ OBJE
1 FILE
2 FORM jpg
3 _MTYPE portrait
2 TITL Портрет
1 _OID PORT-1
0 @O3@ OBJE
1 _OID UNUSED-1
0 @O4@ OBJE
1 FILE
2 FORM pdf
2 TITL Аркуш перепису
0 @I1@ INDI
1 NAME Іван /Коваль/
1 SEX M
1 OBJE @O2@
2 _PRIM Y
2 _CROP
3 LEFT 1
1 OBJE
2 FILE https://example.org/ivan.jpg
2 TITL Фото з альбому
1 OBJE @O9@
1 BIRT
2 DATE 1800
2 OBJE @O1@
2 SOUR @S1@
3 OBJE @O1@
1 DEAT
2 DATE 1870
2 SOUR @S1@
3 OBJE @O4@
1 FAMS @F1@
0 @I2@ INDI
1 NAME Марія /Коваль/
1 SEX F
1 DEAT
2 DATE 1880
1 FAMS @F1@
0 @F1@ FAM
1 HUSB @I1@
1 WIFE @I2@
1 MARR
2 DATE 1825
2 OBJE @O2@
0 TRLR
"""


@pytest.fixture
def gspace(tmp_path: Path) -> Path:
    pytest.importorskip("ged4py")
    (tmp_path / W.MARKER).write_text('[workspace]\nschema = 1\nname = "t"\n', encoding="utf-8")
    W.use(W.Workspace(root=tmp_path, name="t", origin="test"))
    return tmp_path


def _import(root: Path, text: str = GED, **kw: object):  # type: ignore[no-untyped-def]
    from nyshporka.canon import gedcom as G

    path = root / "incoming" / "tree.ged"
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return G.import_file(root, path, G.Options(**kw))  # type: ignore[arg-type]


def _import_dry(root: Path, text: str, **kw: object):  # type: ignore[no-untyped-def]
    from nyshporka.canon import gedcom as G

    path = root / "tree.ged"
    path.write_text(text, encoding="utf-8")
    return G.import_file(root, path, G.Options(**kw), dry_run=True)  # type: ignore[arg-type]


def _card(root: Path, n: int) -> Path:
    return root / "data" / "canonical" / "persons" / f"{person_id(n)}.md"


def test_media_records_and_references_land_in_the_person(gspace: Path) -> None:
    rep = _import(gspace)
    media = read_person(_card(gspace, 1)).media
    by_id = {m.external_id: m for m in media}
    assert set(by_id) == {"ANC:PORT-1", None, "ANC:1234-ABCD", "ANC:O4"}
    portrait = by_id["ANC:PORT-1"]
    assert (portrait.type, portrait.primary, portrait.url, portrait.format) == (
        "photo", True, None, "jpg")
    cert = by_id["ANC:1234-ABCD"]
    assert cert.type == "document"
    assert cert.caption == ("Свідоцтво про народження — Копія · 1900 · Київ "
                            "(подія: народження; джерело: 1900 Census)")
    sheet = by_id["ANC:O4"]
    assert (sheet.type, sheet.caption) == ("document", "Аркуш перепису (джерело: 1900 Census)")
    assert by_id[None].url == "https://example.org/ivan.jpg", "вбудоване з FILE — як раніше"
    assert dict(rep.media) == {"особа": 2, "подія": 1, "джерело": 1}, \
        "те саме медіа з події й з цитати — один рядок"
    assert dict(rep.media_refs) == {"особа": 2, "подія": 1, "джерело": 2, "родина": 1}, \
        "а посилань — усі"
    assert rep.media_without_file == 3
    assert rep.records_skipped["OBJE"] == 1, "запис, на який ніхто не послався"
    assert "@O9@" in rep.broken_refs
    assert sum(rep.tags["OBJE"].skipped.values()) == 1 and rep.tags["OBJE"].card == 2
    assert rep.subtags_skipped["OBJE._CROP"] == 1, "кроп не вгадуємо — пропуск із лічбою"
    assert rep.subtags_skipped["OBJE"] == 0, "медіа події родини — у картці подружжя"


LOSSY = GED.replace("1 _OID 1234-ABCD\n", """1 _OID 1234-ABCD
1 _META <xml/>
1 _CREA 1 JAN 2020
1 FILE
2 FORM png
""").replace("2 DATE 1870\n2 SOUR @S1@\n3 OBJE @O4@\n", """2 DATE 1870
2 SOUR @S1@
3 OBJE @O4@
3 OBJE @O1@
2 SOUR Сімейна Біблія
3 OBJE @O1@
""").replace("1 SEX M\n", """2 SOUR @S1@
3 OBJE @O4@
1 SEX M
""").replace("3 LEFT 1\n", "3 LEFT 1\n2 _POSITION 1 2 3 4\n")


def test_every_reference_to_a_scan_is_named_and_counted(gspace: Path) -> None:
    """Зв'язок скану з фактом і джерелом тримається на підписі: лише перше місце
    посилання — це мовчки загублені решта."""
    rep = _import(gspace, LOSSY)
    by_id = {m.external_id: m for m in read_person(_card(gspace, 1)).media}
    assert (by_id["ANC:1234-ABCD"].caption or "").endswith(
        "(подія: народження; джерело: 1900 Census; джерело: Сімейна Біблія)")
    assert dict(rep.media_refs) == {"особа": 2, "подія": 1, "джерело": 5, "родина": 1}
    assert sum(rep.media.values()) == 4
    assert by_id["ANC:PORT-1"].caption == "Портрет (особа; родина, подія: шлюб)", \
        "власне медіа особи називає й себе: інакше воно вважалось би лише родинним"


def test_what_a_media_record_loses_is_in_the_report(gspace: Path) -> None:
    rep = _import(gspace, LOSSY)
    lost = rep.subtags_skipped
    assert (lost["OBJE._META"], lost["OBJE._CREA"], lost["OBJE.FILE"]) == (1, 1, 1), \
        "запис рахується раз, хоч посилань на нього чотири; другий FILE — теж пропуск"
    assert lost["OBJE._CROP"] == 1 and lost["OBJE._POSITION"] == 1


FAMILY_SOURCE = GED.replace("2 OBJE @O2@\n0 TRLR", """2 OBJE @O2@
2 SOUR @S1@
3 OBJE @O4@
1 SOUR @S1@
2 OBJE @O4@
0 TRLR""")


def test_scans_under_the_sources_of_a_family_do_not_vanish_silently(gspace: Path) -> None:
    lost = [_import_dry(gspace, text, import_media=False).subtags_skipped["OBJE"]
            for text in (GED, FAMILY_SOURCE)]
    assert lost[1] - lost[0] == 2
    kept = [_import_dry(gspace, text) for text in (GED, FAMILY_SOURCE)]
    assert [r.media_refs["родина"] for r in kept] == [1, 3]
    assert [r.subtags_skipped["OBJE"] for r in kept] == [0, 0]


def test_empty_new_media_fields_stay_out_of_the_card(gspace: Path) -> None:
    _import(gspace)
    text = _card(gspace, 1).read_text(encoding="utf-8")
    album = text.split("url: https://example.org/ivan.jpg", 1)[1].split("- sha256", 1)[0]
    assert "external_id" not in album and "format" not in album and "primary" not in album
    assert "primary: true" in text and "external_id: ANC:PORT-1" in text


def test_no_media_keeps_the_old_import(gspace: Path) -> None:
    rep = _import(gspace, import_media=False)
    media = read_person(_card(gspace, 1)).media
    assert [m.url for m in media] == ["https://example.org/ivan.jpg"]
    assert rep.records_skipped["OBJE"] == 4
    assert all("--no-media" in why for why in rep.tags["OBJE"].skipped)
    assert not rep.media


def test_the_imported_canon_passes_the_check_without_media_warnings(gspace: Path) -> None:
    _import(gspace)
    report = C.check(gspace)
    assert report.ok, [i for i in report.issues if i.severity == "ERROR"]
    assert not [i for i in report.issues if "media" in i.code]


def test_the_site_shows_media_without_a_file_as_a_line(gspace: Path) -> None:
    _import(gspace)
    docs = B.build(gspace, public=False, html=False).out / "docs"
    page = (docs / "persons" / f"{person_id(1)}.md").read_text(encoding="utf-8")
    assert "лише в програмі родоводу `ANC:1234-ABCD`" in page
    assert "[оригінал](https://example.org/ivan.jpg)" in page


def test_a_media_caption_naming_a_hidden_person_stays_off_the_public_site(
        gspace: Path) -> None:
    living = GED.replace("2 TITL Портрет", "2 TITL Портрет з Ганною Ковальчук").replace(
        "0 TRLR\n", "0 @I3@ INDI\n1 NAME Ганна /Ковальчук/\n1 SEX F\n1 BIRT\n2 DATE 1985\n"
                    "0 TRLR\n")
    _import(gspace, living)
    assert read_person(_card(gspace, 3)).private
    html = B.build(gspace, public=True, html=True).out / "html"
    text = "\n".join(f.read_text(encoding="utf-8") for f in html.rglob("*")
                     if f.is_file() and f.suffix in (".html", ".json"))
    assert "Ковальчук" not in text


def test_check_warns_on_empty_and_duplicate_media(gspace: Path) -> None:
    from nyshporka.models import MediaRef
    from nyshporka.storage.files import write_entity

    _import(gspace)
    path = _card(gspace, 2)
    maria = read_person(path)
    write_entity(path, maria.model_copy(update={"media": [
        MediaRef(caption="порожнє"), MediaRef(external_id="ANC:X"),
        MediaRef(external_id="ANC:X", caption="вдруге")]}))
    codes = [i.code for i in C.check(gspace).issues if i.where == maria.id]
    assert codes.count("media_empty") == 1 and codes.count("media_duplicate") == 1


def test_the_public_site_does_not_show_media_without_a_file(gspace: Path) -> None:
    _import(gspace)
    html = B.build(gspace, public=True, html=True).out / "html"
    text = "\n".join(f.read_text(encoding="utf-8") for f in html.rglob("*")
                     if f.is_file() and f.suffix in (".html", ".json"))
    assert "1234-ABCD" not in text and "PORT-1" not in text
    assert "https://example.org/ivan.jpg" in text
