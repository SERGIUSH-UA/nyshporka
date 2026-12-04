"""Розділ `private:` у `site.yml`: що приватна версія сайту показує про живих (#49).

Кожне значення перевіряється по ГОТОВОМУ `html` (сторінки, `search_index.json`,
`assets/*.json`), а не лише по `docs`: MkDocs індексує текст сторінок, і рік, що
вилетів зі сторінки, вилітає й у пошук.
"""
# Фікстура `space` береться з test_site: ruff бачить у кожному параметрі перевизначення.
# ruff: noqa: F811

from __future__ import annotations

import re
from pathlib import Path

import pytest
from test_site import _cite, _p, _w, space  # noqa: F401

from nyshporka.models import Fact, Family, GedDate, MediaRef
from nyshporka.site import build as B
from nyshporka.site import config as CFG
from nyshporka.site import privacy as PV

#: Сліди живих у фікстурі: кожен рядок з'являється лише з їхніх карток.
BIRTH, SPOUSE_BIRTH, WED, JOB_YEAR = "1967", "1965", "1991", "2003"
BIRTH_DAY, WED_DAY = "14 березня 1967", "13 червня 1991"
ADDRESS, CARD_NOTE, PHOTO, JOB = "Ринок, 5", "Таємна нотатка", "example.org/foto-i9020", "вчителька"


def _living(space: Path) -> None:
    """I9020 і I9021 живі (`private: true`), шлюб 13.06.1991 у PL9001; I9022 без
    прапорця, але народжена 1983 — жива за порогами відкритої версії."""
    oksana = _p("I9020", "Ганна", "Живченко", "F", born="1967-03-14", private=True,
                spouse_families=["F9020"])
    oksana = oksana.model_copy(update={
        "notes": CARD_NOTE,
        "media": [MediaRef(type="photo", url=f"https://{PHOTO}.jpg", caption="фото")],
        "facts": [*oksana.facts,
                  Fact(type="occupation", value=JOB, date=GedDate(value=JOB_YEAR),
                       note=f"Адреса: вул. {ADDRESS}", status="confirmed", citations=_cite(),
                       place_id="PL9001")]})
    _w(space, "persons", oksana)
    _w(space, "persons", _p("I9021", "Петро", "Живченко", "M", born="1965-08-02", private=True,
                            spouse_families=["F9020"]))
    _w(space, "families", Family(id="F9020", husband="I9021", wife="I9020", facts=[
        Fact(type="marriage", date=GedDate(value="1991-06-13"), status="confirmed",
             citations=_cite(), place_id="PL9001")]))
    _w(space, "persons", _p("I9022", "Ірина", "Порогова", "F", born="1983-05-01"))


def _config(space: Path, private: str = "") -> None:
    path = space / CFG.CONFIG
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("languages: [uk]\n" + private, encoding="utf-8")


def _site_text(root: Path) -> str:
    return "\n".join(f.read_text(encoding="utf-8") for f in sorted(root.rglob("*"))
                     if f.suffix in (".html", ".md", ".json", ".geojson"))


def _html(space: Path, private: str = "") -> str:
    _config(space, private)
    _living(space)
    html = B.build(space, public=False, html=True).out / "html"
    assert (html / "search" / "search_index.json").is_file()
    assert not list(html.rglob("*.full.json"))
    return _site_text(html)


def _snapshot(docs: Path) -> dict[str, str]:
    """Тексти збірки без міток часу (reindex ставить `generated_at` щоразу)."""
    return {f.relative_to(docs).as_posix(): re.sub(r'"generated(_at)?": "[^"]*"', "",
                                                   f.read_text(encoding="utf-8"))
            for f in sorted(docs.rglob("*")) if f.is_file()
            and f.suffix in (".md", ".json", ".geojson")}


# --- R2: розбір конфігу ------------------------------------------------------

@pytest.mark.parametrize(("raw", "field"), [
    ({"addresses": False}, "private"),
    ({"dates": "month"}, "private.dates"),
    ({"who": "all"}, "private.who"),
    ({"places": "false"}, "private.places"),
    ({"notes": 1}, "private.notes"),
    ({"facts": "birth"}, "private.facts"),
    ({"facts": []}, "private.facts"),
])
def test_a_bad_private_section_names_the_field(raw: dict[str, object], field: str) -> None:
    with pytest.raises(ValueError, match=re.escape(field)):
        PV.parse(raw)


def test_a_bad_private_section_stops_the_build_config(space: Path) -> None:
    _config(space, "private:\n  places: \"false\"\n")
    with pytest.raises(CFG.ConfigError, match=r"private\.places"):
        CFG.load(space)


def test_the_private_section_is_read(space: Path) -> None:
    _config(space, "private:\n  who: thresholds\n  dates: year\n  places: false\n"
                   "  notes: true\n  media: true\n  facts: [birth, marriage]\n")
    assert CFG.load(space).private == PV.PrivateView(
        who="thresholds", dates="year", places=False, notes=True, media=True,
        facts=("birth", "marriage"))


# --- R1: сумісність ----------------------------------------------------------

def test_an_explicit_default_section_changes_nothing(space: Path) -> None:
    """Без розділу і з явно типовими значеннями — та сама збірка, байт у байт."""
    _living(space)
    _config(space)
    bare = _snapshot(B.build(space, public=False, html=False).out / "docs")
    _config(space, "private:\n  who: flag\n  dates: decade\n  places: true\n"
                   "  notes: false\n  media: false\n  facts: all\n")
    explicit = _snapshot(B.build(space, public=False, html=False).out / "docs")
    assert bare == explicit


def test_the_public_build_ignores_the_private_section(space: Path) -> None:
    """Відкрита версія строга, хоч би що дозволяв розділ `private:`. Живий,
    якого відкрита версія показує поіменно (`extra_show`), — теж за строгими
    правилами: інакше `dates: full` виніс би його точні дати назовні."""
    _living(space)
    show = "extra_show: [I9020]\n"
    _config(space, show)
    bare = _snapshot(B.build(space, public=True, html=False).out / "docs")
    assert "persons/I9020.md" in bare, "живий з extra_show має сторінку"
    _config(space, show + "private:\n  who: thresholds\n  dates: full\n  notes: true\n"
                          "  media: true\n")
    loose = _snapshot(B.build(space, public=True, html=False).out / "docs")
    assert bare == loose


# --- R3/R7: кожне значення по готовому html ----------------------------------

def test_default_keeps_the_living_to_a_decade(space: Path) -> None:
    text = _html(space)
    for leak in (BIRTH, SPOUSE_BIRTH, WED, JOB_YEAR, ADDRESS, CARD_NOTE, PHOTO):
        assert leak not in text, leak
    assert "1960-х" in text and "1990-х" in text
    assert "дати показано до десятиліття" in text, "типова позначка лишилась"


def test_dates_full_shows_exact_dates(space: Path) -> None:
    text = _html(space, "private:\n  dates: full\n")
    assert BIRTH_DAY in text and WED_DAY in text
    assert ADDRESS not in text and CARD_NOTE not in text and PHOTO not in text
    assert "частину даних приховано" in text, "нейтральна позначка"


def test_dates_year_shows_the_year_only(space: Path) -> None:
    text = _html(space, "private:\n  dates: year\n")
    assert BIRTH in text and WED in text
    assert BIRTH_DAY not in text and WED_DAY not in text
    assert "березня 1967" not in text and "червня 1991" not in text


def test_dates_none_removes_years_everywhere(space: Path) -> None:
    """`dates: none` прибирає роки й з дерева та покажчиків, не лише зі сторінки (R6)."""
    text = _html(space, "private:\n  dates: none\n")
    for leak in (BIRTH, SPOUSE_BIRTH, WED, JOB_YEAR, "1960-х", "1990-х", "2000-х"):
        assert leak not in text, leak
    assert "Ганна Живченко" in text, "живу видно за іменем"


def test_places_false_hides_the_places_of_the_living(space: Path, ) -> None:
    _config(space, "private:\n  places: false\n")
    _living(space)
    docs = B.build(space, public=False, html=False).out / "docs"
    page = (docs / "persons" / "I9020.md").read_text(encoding="utf-8")
    assert "PL9001" not in page
    assert "I9020" not in (docs / "places" / "PL9001.md").read_text(encoding="utf-8")
    assert "I9020" not in (docs / "assets" / "places.geojson").read_text(encoding="utf-8")
    assert "PL9001" not in (docs / "families" / "F9020.md").read_text(encoding="utf-8")
    text = _html(space, "private:\n  places: false\n")
    assert "Ганна Живченко" in text


def test_notes_true_shows_notes_and_addresses(space: Path) -> None:
    text = _html(space, "private:\n  notes: true\n")
    assert CARD_NOTE in text and ADDRESS in text
    assert BIRTH not in text and PHOTO not in text


def test_media_true_shows_photos(space: Path) -> None:
    text = _html(space, "private:\n  media: true\n")
    assert PHOTO in text
    assert CARD_NOTE not in text and BIRTH not in text


def test_facts_list_keeps_only_listed_types(space: Path) -> None:
    text = _html(space, "private:\n  facts: [birth]\n")
    assert JOB not in text and JOB_YEAR not in text
    assert "1990-х" not in text, "шлюбу в переліку немає"
    assert "1960-х" in text


def test_who_thresholds_treats_the_recently_born_as_living(space: Path) -> None:
    flag = _html(space)
    assert "1983" in flag, "з who: flag особу без прапорця видно повністю"
    text = _html(space, "private:\n  who: thresholds\n")
    assert "1983" not in text and "1980-х" in text
    assert "Ірина Порогова" in text


def test_who_thresholds_also_holds_when_render_is_called_directly(space: Path) -> None:
    """Сайт, зібраний `render.build` без `site.build`, теж бачить пороги: їх рахує сам рендер."""
    from nyshporka.site import render as R
    _config(space, "private:\n  who: thresholds\n")
    _living(space)
    docs = space / "docs_direct"
    R.build(space, docs_dir=docs, cfg=CFG.load(space), public=False)
    text = _site_text(docs)
    assert "Ірина Порогова" in text
    assert "1983" not in text and "1980-х" in text
