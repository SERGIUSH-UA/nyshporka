"""🏘 Назви місця канону: усі форми, зв'язок зі справами реєстру, група на мапі (#51)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from nyshporka.cases import geo
from nyshporka.core import workspace as W
from nyshporka.models import Place
from nyshporka.storage.files import write_entity


def test_forms_split_the_variants_of_one_language() -> None:
    pl = Place(id="PL9001", name="Тестівка (Вигаданий повіт)",
               name_variants={"uk": "Тестівка / Озерна", "pl": "Testówka / Jeziorna", "ru": ""})
    assert pl.forms() == ["Тестівка (Вигаданий повіт)", "Тестівка", "Озерна", "Testówka",
                          "Jeziorna"]
    assert Place(id="PL9002", name="А/Б").forms() == ["А/Б"], "без пробілів — частина назви"


@pytest.fixture
def space(tmp_path: Path):  # type: ignore[no-untyped-def]
    (tmp_path / W.MARKER).write_text('[workspace]\nschema = 1\nname = "t"\n', encoding="utf-8")
    W.use(W.Workspace(root=tmp_path, name="t", origin="test"))
    for pl in (Place(id="PL9001", name="Шумейки (Ольгопільський повіт)",
                     name_variants={"uk": "Шумейки / Озірна"}, admin=["Україна", "Тестова обл."],
                     coords=(48.5, 28.5)),
               Place(id="PL9002", name="Козятин", admin=["Україна", "Вінницька область"],
                     coords=(49.7, 28.8))):
        path = tmp_path / "data" / "canonical" / "places" / f"{pl.id}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        write_entity(path, pl)
    geo._canon_places_in.cache_clear()
    yield tmp_path
    geo._canon_places_in.cache_clear()
    W.reset()


@pytest.mark.parametrize(("settlement", "uezds", "want"), [
    ("Шумейки", ["Ольгопільський"], "PL9001"),
    ("Озірна", ["Ольгопольский"], "PL9001"),
    ("Озірна", [], "PL9001"),
    ("Озірна", ["Olgopol"], "PL9001"),
    ("Озірна", ["Звенигородський"], None),
    ("Козятин", ["Бердичівський"], "PL9002"),
    ("Неіснуйки", [], None),
])
def test_a_case_finds_its_place_and_not_a_namesake(
        space: Path, settlement: str, uezds: list[str], want: str | None) -> None:
    assert geo.match_place_id([settlement], uezds) == want


@pytest.mark.parametrize(("groups", "want"), [
    ("", {"PL9001": "other", "PL9002": "other"}),
    ("place_groups:\n  - {id: podillia, label: Моє, match: [тестова]}\n",
     {"PL9001": "podillia", "PL9002": "other"}),
])
def test_the_map_group_comes_from_the_site_settings(
        space: Path, groups: str, want: dict[str, str]) -> None:
    from nyshporka.storage.reindex import reindex

    (space / "data" / "site").mkdir(parents=True)
    (space / "data" / "site" / "site.yml").write_text(groups, encoding="utf-8")
    reindex(space)
    gj = json.loads((space / "data" / "derived" / "places.geojson").read_text(encoding="utf-8"))
    assert {f["properties"]["id"]: f["properties"]["region"] for f in gj["features"]} == want


def test_the_map_groups_places_by_the_settings_only() -> None:
    import nyshporka.site

    js = (Path(nyshporka.site.__file__).parent / "data/assets/js/places-map.js").read_text(
        encoding="utf-8")
    assert "props.region" not in js
