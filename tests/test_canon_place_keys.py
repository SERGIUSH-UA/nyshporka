"""🔑 Ключі поселень канону (#51): кандидати з довідника, запис обраного, решта байт у байт.

🔴 Назва сама нічого не доводить, тож без перегляду приймається лише місце, чия точка вже
стоїть за 3 км від єдиного поселення з цією назвою."""
from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from nyshporka import karta
from nyshporka import ops as O
from nyshporka.canon import places as P
from nyshporka.catalog import store
from nyshporka.catalog.build import build_places
from nyshporka.core import workspace as W

#: qid, назва, район, область, країна, широта, довгота
TOWNS = [
    ("Q1", "Піщанка", "Тульчинський район", "Вінницька область", "UA", 48.2078, 28.8865),
    ("Q2", "Піщанка", "Самарівський район", "Дніпропетровська область", "UA", 48.58, 35.10),
    ("Q3", "Козятин", "Хмільницький район", "Вінницька область", "UA", 49.7167, 28.8333),
    ("Q4", "Слобідка", "Тульчинський район", "Вінницька область", "UA", 48.30, 28.90),
    ("Q5", "Слобідка", "Тульчинський район", "Вінницька область", "UA", 48.60, 28.60),
    ("Q6", "Ольгопіль", "Гайсинський район", "Вінницька область", "UA", 48.20, 29.50),
]


@pytest.fixture
def space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("NYSHPORKA_CATALOG", str(tmp_path / "catalog"))
    (tmp_path / "catalog").mkdir()
    store.invalidate()
    (tmp_path / W.MARKER).write_text('[workspace]\nschema = 1\nname = "t"\n', encoding="utf-8")
    W.use(W.Workspace(root=tmp_path, name="t", origin="test"))
    yield tmp_path
    W.reset()
    store.invalidate()


@pytest.fixture
def pack(space: Path) -> Path:
    dump = space / "p.json"
    dump.write_text(json.dumps([
        {"qid": q, "name_uk": n, "admin": a, "top": t, "country": c, "lat": la, "lng": lo}
        for q, n, a, t, c, la, lo in TOWNS]), encoding="utf-8")
    build_places(dump, space / "catalog" / "p.sqlite", pack_id="p", taken="2026-12-28")
    store.invalidate()
    return space


def _card(root: Path, n: int, name: str, admin: str = "Україна", coords: str = "null",
          extra: str = "") -> Path:
    path = root / "data" / "canonical" / "places" / f"PL900{n}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(f"""---
# рукою
name: {name}
id: PL900{n}
coords: {coords}  # звірити
admin: [{admin}]
{extra}---

Текст   картки.
""".replace("\n", "\r\n").encode())
    return path


def _states(**args: object) -> dict[str, tuple[str, list[str]]]:
    env = O.call("canon.places", args)
    assert env.ok, env.error
    return {r["id"]: (r["state"], [c["qid"] for c in r["candidates"]]) for r in env.data["rows"]}


def _canon(root: Path) -> None:
    _card(root, 1, "Піщанка (Ольгопільський повіт)", coords="[48.21, 28.89]")
    _card(root, 2, "Піщанка (Ольгопільський повіт)")
    _card(root, 3, "Піщанка")
    _card(root, 4, "Слобідка", "Україна, Вінницька область, Тульчинський район")
    _card(root, 5, "Козятин", coords="[49.60, 28.83]")
    _card(root, 6, "Козятин", coords="[46.0, 30.0]")
    _card(root, 7, "Неіснуйки")
    _card(root, 8, "Козятин", "Польща")
    _card(root, 9, "Козятин", extra="qid: Q3\n")


def test_a_country_the_catalog_does_not_hold_is_not_a_missing_name(pack: Path) -> None:
    _card(pack, 1, "Далекий", "Росія, Далекий край")
    _card(pack, 2, "Далекий", "Узбекистан", coords="[41.3, 69.2]")
    _card(pack, 3, "Козятин", "Росія, Подільська губернія", coords="[49.72, 28.83]")
    _card(pack, 4, "Далекий", "Україна")
    assert {k: v[0] for k, v in _states().items()} == {
        "PL9001": "no_country", "PL9002": "no_country", "PL9003": "sure", "PL9004": "missing"}
    warned = {w["code"]: w["text"] for w in O.call("canon.places", {}).as_dict()["warnings"]}
    assert "RU, UZ" in warned["no_country"] and "catalog places" not in warned["no_country"]


def test_every_place_is_counted_and_nothing_is_chosen_for_the_person(pack: Path) -> None:
    _canon(pack)
    assert _states() == {
        "PL9001": ("sure", ["Q1"]),
        "PL9002": ("one", ["Q1"]),
        "PL9003": ("many", ["Q1", "Q2"]),
        "PL9004": ("many", ["Q4", "Q5"]),
        "PL9005": ("one", ["Q3"]),
        "PL9006": ("far", ["Q3"]),
        "PL9007": ("missing", []),
        "PL9008": ("no_country", ["Q3"]),
    }
    env = O.call("canon.places", {"limit": 2})
    d = env.data
    assert (d["total"], d["linked"], d["unlinked"], d["found"], len(d["rows"])) == (9, 1, 8, 8, 2)
    assert d["states"] == {"sure": 1, "one": 2, "many": 2, "far": 1, "missing": 1,
                           "no_country": 1}
    assert d["countries"] == ["UA"]
    assert {w["code"] for w in env.as_dict()["warnings"]} == {"no_country", "truncated"}
    assert set(_states(state="far")) == {"PL9006"}


def test_without_the_pack_it_says_so_and_does_not_say_missing(space: Path) -> None:
    _canon(space)
    env = O.call("canon.places", {})
    assert env.ok and env.data["total"] == 9 and env.data["states"] is None
    assert [w["code"] for w in env.as_dict()["warnings"]] == ["no_pack"]
    assert "catalog update" in O.call("canon.place_link", {"pairs": ["PL9001=Q1"]}).error


def test_link_adds_the_key_and_leaves_the_rest_byte_for_byte(pack: Path) -> None:
    with_point = _card(pack, 1, "Піщанка", coords="[48.21, 28.89]")
    without = _card(pack, 2, "Козятин")
    before = with_point.read_bytes(), without.read_bytes()
    env = O.call("canon.place_link", {"pairs": ["PL9001=Q1", "PL9002=Q3"]})
    assert env.ok and [r["coords_added"] for r in env.data["linked"]] == [False, True]
    assert with_point.read_bytes() == before[0].replace(b"]\r\n---", b"]\r\nqid: Q1\r\n---")
    assert without.read_bytes() == before[1].replace(
        b"coords: null  #", b"coords: [49.7167, 28.8333]  #").replace(
        b"]\r\n---", b"]\r\nqid: Q3\r\ncoords_source: wikidata:Q3\r\n"
                    b"coords_checked: true\r\n---")
    again = O.call("canon.place_link", {"pairs": ["PL9001=Q1", "PL9002=Q3"]})
    assert again.data["already"] == 2 and not again.data["written"]
    assert O.call("canon.check", {}).data["errors"] == 0


def test_sure_takes_only_the_point_within_three_kilometres(pack: Path) -> None:
    _canon(pack)
    files = {p.stem: p.read_bytes() for p in (pack / "data/canonical/places").glob("*.md")}
    dry = O.call("canon.place_link", {"sure": True, "dry_run": True})
    assert [r["id"] for r in dry.data["linked"]] == ["PL9001"] and not dry.data["written"]
    assert files == {p.stem: p.read_bytes() for p in (pack / "data/canonical/places").glob("*.md")}
    O.call("canon.place_link", {"sure": True})
    changed = {k for k, v in files.items()
               if (pack / f"data/canonical/places/{k}.md").read_bytes() != v}
    assert changed == {"PL9001"}


def test_a_polish_place_takes_the_key_of_its_register(space: Path) -> None:
    dump = space / "pl.json"
    dump.write_text(json.dumps([
        {"country": "PL", "name_pl": "Dolina", "simc": simc, "lat": lat, "lng": 22.0,
         "admin": f"gmina {gmina}", "top": "Test"}
        for simc, lat, gmina in (("0000001", 51.0, "Testowa"), ("0000002", 52.5, "Inna"))]),
        encoding="utf-8")
    build_places(dump, space / "catalog" / "places-pl-06.sqlite", pack_id="places-pl-06",
                 taken="2026-12-28")
    store.invalidate()
    card = _card(space, 1, "Доліна", "Польща, gmina Testowa", extra="name_variants: {pl: Dolina}\n")
    key = "p:pl-simc-0000001"
    assert _states() == {"PL9001": ("one", [key])}
    assert O.call("canon.place_link", {"pairs": [f"PL9001={key}"]}).ok
    text = card.read_text(encoding="utf-8")
    assert f"qid: {key}\n" in text and f"coords_source: {key}\n" in text
    assert O.call("canon.check", {}).data["errors"] == 0


def test_what_is_not_accepted_says_why(pack: Path) -> None:
    _canon(pack)
    env = O.call("canon.place_link", {"pairs": [
        "PL9002=Q1", "PL9003=Q1", "PL9003=Q2", "PL9004=Слобідка", "PL9007=Q999",
        "PL9099=Q1", "PL9009=Q1", "PL9005=Q3"]})
    assert [r["id"] for r in env.data["linked"]] == ["PL9002", "PL9005"]
    assert {s["id"] for s in env.data["skipped"]} == {
        "PL9003", "PL9004", "PL9007", "PL9099", "PL9009"}
    codes = {w["code"]: w["text"] for w in env.as_dict()["warnings"]}
    assert "PL9005" in codes["point_away"], "точка картки за 13 км від обраного села"
    assert not O.call("canon.place_link", {"pairs": ["PL9001"]}).ok
    assert not O.call("canon.place_link", {}).ok


@pytest.mark.parametrize(("head", "want"), [
    ("id: A\ncoords:\n", "id: A\ncoords: [1.5, 2.0]\nqid: Q1\n"),
    ("id: A\ncoords: ~ # x\n", "id: A\ncoords: [1.5, 2.0] # x\nqid: Q1\n"),
    ("id: A\n", "id: A\ncoords: [1.5, 2.0]\nqid: Q1\n"),
    ("{id: A}\n", None),
    ("id: A\ncoords:\n- 1\n- 2\n", None),
])
def test_fields_are_set_in_place(head: str, want: str | None) -> None:
    got = P.set_fields(f"---\n{head}---\n\nтіло\n".encode(), {"coords": [1.5, 2.0], "qid": "Q1"})
    assert got == (None if want is None else f"---\n{want}---\n\nтіло\n".encode())


def test_the_command_line_shows_candidates_and_writes(pack: Path) -> None:
    from nyshporka.cli import app

    _canon(pack)
    out = CliRunner().invoke(app, ["canon", "places"], env={"COLUMNS": "200"}).output
    assert "Q1 Піщанка (Тульчинський район, Вінницька область) · 0.4 км" in out
    assert "місць 9 · з ключем 1 · без ключа 8" in out
    done = CliRunner().invoke(app, ["canon", "place-link", "PL9002=Q1"], env={"COLUMNS": "200"})
    assert done.exit_code == 0 and "точку записано" in done.output


def test_the_portal_rules_stay_the_same() -> None:
    """🔴 Кандидати канону не міняють прив'язки книг: інакше сервер перерахував би весь пул."""
    assert karta.PRAVYLA == 19


def test_a_key_of_another_village_is_said_and_its_point_is_not_checked(pack: Path) -> None:
    """🔴 Піщанці подано ключ Козятина: ключ записано, але мовчки це не минає."""
    card = _card(pack, 1, "Піщанка (Ольгопільський повіт)")
    env = O.call("canon.place_link", {"pairs": ["PL9001=Q3"]})
    warned = {w["code"]: w["text"] for w in env.as_dict()["warnings"]}
    assert "Піщанка" in warned["other_name"] and "Козятин" in warned["other_name"]
    text = card.read_text(encoding="utf-8")
    assert "qid: Q3" in text and "coords_checked" not in text
    assert O.call("canon.check", {}).data["errors"] == 0


@pytest.mark.parametrize(("own", "other"), [
    ("Кам'янець-Подільський", "Кам'янецький"), ("Кам'янецький", "Каменец-Подольский"),
    ("Могилівський", "Могилів-Подільський"), ("Могилевский", "Могилев-Подольский")])
def test_one_povit_under_two_names_is_one_povit(own: str, other: str) -> None:
    from nyshporka.cases.geo import _osnovy
    assert _osnovy([own]) == _osnovy([other])
