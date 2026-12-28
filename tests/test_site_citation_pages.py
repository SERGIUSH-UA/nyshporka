"""📄 Аркуш джерела у виносках сайту роду (`citation_pages:`, #46).

🔴 `page` — вільний текст: туди пишуть і дату, і адресу, і чуже ім'я. Тому відкрита
версія показує його лише з волі власника, а живі — ніколи."""
# Фікстура `space` береться з test_site: ruff бачить у кожному параметрі перевизначення.
# ruff: noqa: F811

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest
from test_site import _p, _w, space  # noqa: F401

from nyshporka.canon import refs
from nyshporka.models import Citation, Fact, Family, GedDate, Person, Source
from nyshporka.site import build as B
from nyshporka.site import config as CFG
from nyshporka.site import render as R

LEAF, WED_LEAF = "арк. 45 зв.", "арк. 7, шлюб"
LIVING_LEAF, LIVING_WED = "арк. 5, вул. Ринок", "арк. 8, шлюб 13.06.1991"


def _facts(p: Person, page: str) -> Person:
    cite = [Citation(source_id="S_TEST_BOOK", confidence="direct", accessed=date(2026, 1, 1),
                     page=page)]
    return p.model_copy(update={"facts": [f.model_copy(update={"citations": cite})
                                          for f in p.facts]})


def _wed(page: str, year: str) -> list[Fact]:
    return [Fact(type="marriage", date=GedDate(value=year), status="confirmed", citations=[
        Citation(source_id="S_TEST_BOOK", confidence="direct", accessed=date(2026, 1, 1),
                 page=page)])]


def _canon(root: Path) -> None:
    """I9001 і I9002 давно померли; I9003 має живу дитину I9004; I9020 × I9021 живі."""
    _w(root, "persons", _facts(_p("I9001", "Іван", "Тестовий", "M", born="1850", died="1910",
                                  spouse_families=["F9001"]), LEAF))
    _w(root, "families", Family(id="F9001", husband="I9001", wife="I9002", children=["I9003"],
                                facts=_wed(WED_LEAF, "1878")))
    _w(root, "persons", _facts(_p("I9020", "Ганна", "Живченко", "F", born="1967", private=True,
                                  spouse_families=["F9020"]), LIVING_LEAF))
    _w(root, "persons", _p("I9021", "Петро", "Живченко", "M", born="1920", died="1995",
                           spouse_families=["F9020"]))
    _w(root, "families", Family(id="F9020", husband="I9021", wife="I9020",
                                facts=_wed(LIVING_WED, "1991")))


def _html(root: Path, config: str = "", *, public: bool) -> tuple[str, dict[str, str]]:
    path = root / CFG.CONFIG
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("languages: [uk]\n" + config, encoding="utf-8")
    site = B.build(root, public=public, html=True).out / "html"
    pages = {f.relative_to(site).as_posix(): f.read_text(encoding="utf-8")
             for f in site.rglob("*") if f.suffix in (".html", ".json", ".geojson")}
    return "\n".join(pages.values()), pages


@pytest.mark.parametrize(("config", "public", "shown"), [
    ("", False, True),
    ("", True, False),
    ("citation_pages: all\n", True, True),
    ("citation_pages: all\n", False, True),
    ("citation_pages: none\n", False, False),
    ("private:\n  who: thresholds\n  dates: full\n  notes: true\n  media: true\n", False, True),
])
def test_the_leaf_is_shown_where_the_owner_wants_and_never_for_the_living(
        space: Path, config: str, public: bool, shown: bool) -> None:
    _canon(space)
    text, pages = _html(space, config, public=public)
    assert "Тестова книга" in text
    assert (LEAF in text, WED_LEAF in text) == (shown, shown)
    for leak in ("вул. Ринок", "арк. 8", "13.06.1991"):
        assert leak not in text, leak
    if shown:
        note = pages["persons/I9001.html"].split('class="footnote"', 1)[1]
        assert LEAF in note and WED_LEAF in note, "аркуш — у самій виносці, а не під нею"
        assert WED_LEAF in pages["families/F9001.html"]


def test_the_public_leaf_has_no_address_and_no_name_of_the_hidden(space: Path) -> None:
    """Рядок з іменем прихованого чистка викидає, а виноска й решта аркушів лишаються."""
    p = _p("I9001", "Іван", "Тестовий", "M", born="1850", died="1910", spouse_families=["F9001"])
    pages = [LEAF + " https://example.org/scan/7", "арк. 9, поруч Оксана Тестова"]
    facts = [f.model_copy(update={"citations": [Citation(
        source_id="S_TEST_BOOK", confidence="direct", accessed=date(2026, 1, 1), page=x)]})
        for f, x in zip(p.facts, pages, strict=True)]
    _w(space, "persons", p.model_copy(update={"facts": facts}))
    text, pages_ = _html(space, "citation_pages: all\n", public=True)
    note = pages_["persons/I9001.html"].split('class="footnote"', 1)[1]
    assert LEAF in note and "Тестова книга" in note
    assert "example.org/scan" not in text and "Оксана" not in text and "арк. 9" not in text


def test_the_relative_of_a_hidden_person_has_no_leaf_on_the_public_site(space: Path) -> None:
    """Там, де прихований поруч, нотаток на відкритому сайті немає — і аркушів теж."""
    _w(space, "persons", _facts(_p("I9003", "Петро", "Тестовий", "M", born="1880", died="1950",
                                   parent_family="F9001", spouse_families=["F9002"]),
                                "арк. 12, з донькою"))
    assert "арк. 12" not in _html(space, "citation_pages: all\n", public=True)[0]
    assert "арк. 12" in _html(space, public=False)[0]


def test_a_withheld_source_keeps_its_leaf_to_itself(space: Path) -> None:
    _w(space, "sources", Source(id="S_TEST_BOOK", type="oral", title="Розмова"))
    _canon(space)
    text, _ = _html(space, "citation_pages: all\n", public=True)
    assert LEAF not in text and "Розмова" not in text


def _crop(root: Path, page: str, source: str = "S_TEST_BOOK") -> None:
    """Факт I9001 і шлюб F9001 із тією самою вирізкою-доказом."""
    crop = refs.citations_dir(root) / "test" / "d1_0045_ivan.jpg"
    crop.parent.mkdir(parents=True, exist_ok=True)
    crop.write_bytes(b"\xff\xd8\xff\xd9")
    cite = [Citation(source_id=source, confidence="direct", accessed=date(2026, 1, 1), page=page,
                     note="Доказ: `data/source/citations/test/d1_0045_ivan.jpg`")]
    p = _p("I9001", "Іван", "Тестовий", "M", born="1850", died="1910", spouse_families=["F9001"])
    _w(root, "persons", p.model_copy(update={"facts": [
        f.model_copy(update={"citations": cite}) for f in p.facts]}))
    _w(root, "families", Family(id="F9001", husband="I9001", wife="I9002", children=["I9003"], facts=[
        f.model_copy(update={"citations": cite}) for f in _wed(page, "1878")]))


def _titles(root: Path, config: str, *, public: bool) -> set[str]:
    """Підписи під вирізками — на сторінках особи й родини."""
    path = root / CFG.CONFIG
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(config, encoding="utf-8")
    docs = B.build(root, public=public, html=False).out / "docs"
    out: set[str] = set()
    for name in ("persons/I9001", "families/F9001"):
        text = (docs / f"{name}.md").read_text(encoding="utf-8")
        found = re.findall(r'nysh-fact-crop" href="[^"]+" title="([^"]*)"', text)
        assert found, f"{name}: вирізки під фактом немає"
        out.update(found)
    return out


@pytest.mark.parametrize(("config", "public", "caption"), [
    ("", False, LEAF),
    ("", True, "Документ"),
    ("citation_pages: all\n", True, LEAF),
    ("citation_pages: none\n", True, "Документ"),
    ("citation_pages: none\n", False, "d1 0045 ivan"),
])
def test_the_crop_caption_follows_the_footnote(
        space: Path, config: str, public: bool, caption: str) -> None:
    """Сховане у виносці не читається й під вирізкою — ні в особи, ні в родини."""
    _crop(space, LEAF)
    assert _titles(space, "languages: [uk]\n" + config, public=public) == {caption}


@pytest.mark.parametrize(("lang", "label"), [("uk", "Документ"), ("en", "Document"), ("pl", "Dokument")])
def test_the_public_label_speaks_the_language_of_the_site(lang: str, label: str) -> None:
    token = R._LANG.set(lang)
    try:
        assert R._doc_label() == label
    finally:
        R._LANG.reset(token)


def test_the_public_crop_caption_has_no_address(space: Path) -> None:
    _crop(space, LEAF + " https://example.org/scan/7")
    assert _titles(space, "languages: [uk]\ncitation_pages: all\n", public=True) == {LEAF}


def test_the_crop_of_a_withheld_source_says_no_leaf(space: Path) -> None:
    _w(space, "sources", Source(id="S_TEST_BOOK", type="oral", title="Розмова"))
    _crop(space, LEAF)
    assert _titles(space, "languages: [uk]\ncitation_pages: all\n", public=True) == {"Документ"}


def test_a_wrong_value_names_the_field(space: Path) -> None:
    (space / CFG.CONFIG).parent.mkdir(parents=True, exist_ok=True)
    (space / CFG.CONFIG).write_text("citation_pages: public\n", encoding="utf-8")
    with pytest.raises(CFG.ConfigError, match="citation_pages"):
        CFG.load(space)
