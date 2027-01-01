"""🌐 Сайт роду: відкрита версія не називає живих, сторож ловить витік, приватна
показує всіх, а без MkDocs відмова каже, що поставити.

ID вигадані (`I9…`, `F9…`, `PL9…`): ворота приватних даних шукають вигляд робочих ID.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from nyshporka import ops as O
from nyshporka.core import workspace as W
from nyshporka.models import Citation, Fact, Family, GedDate, NameVariant, Person, Place, Source
from nyshporka.site import build as B
from nyshporka.site import config as CFG
from nyshporka.site import public as PUB
from nyshporka.storage.files import write_entity

SRC = "S_TEST_BOOK"
LIVING_NAME = "Оксана Тестова"


def _cite() -> list[Citation]:
    return [Citation(source_id=SRC, confidence="direct", accessed=date(2026, 1, 1))]


def _p(pid: str, given: str, surname: str, sex: str, born: str | None = None,
       died: str | None = None, **kw: object) -> Person:
    facts = [Fact(type=k, date=GedDate(value=v), status="confirmed", citations=_cite(),
                  place_id="PL9001" if k == "birth" else None)
             for k, v in (("birth", born), ("death", died)) if v]
    return Person(id=pid, names=[NameVariant(form=f"{given} {surname}", lang="uk", primary=True,
                                             given=given, surname=surname)],
                  sex=sex, facts=facts, **kw)  # type: ignore[arg-type]


def _w(root: Path, kind: str, e: object) -> None:
    path = root / "data" / "canonical" / kind / f"{e.id}.md"  # type: ignore[attr-defined]
    path.parent.mkdir(parents=True, exist_ok=True)
    write_entity(path, e)  # type: ignore[arg-type]


@pytest.fixture
def space(tmp_path: Path) -> Path:
    (tmp_path / W.MARKER).write_text('[workspace]\nschema = 1\nname = "t"\n', encoding="utf-8")
    W.use(W.Workspace(root=tmp_path, name="t", origin="test"))
    _w(tmp_path, "sources", Source(id=SRC, type="book", title="Тестова книга"))
    _w(tmp_path, "places", Place(id="PL9001", name="Село", admin=["Україна", "Вінницька обл."],
                                 coords=(48.5, 28.5)))
    _w(tmp_path, "persons", _p("I9001", "Іван", "Тестовий", "M", born="1850", died="1910",
                               spouse_families=["F9001"]))
    _w(tmp_path, "persons", _p("I9002", "Марія", "Тестова", "F", born="1855", died="1920",
                               spouse_families=["F9001"]))
    _w(tmp_path, "persons", _p("I9003", "Петро", "Тестовий", "M", born="1880", died="1950",
                               parent_family="F9001", spouse_families=["F9002"]))
    _w(tmp_path, "persons", _p("I9004", "Оксана", "Тестова", "F", born="1975",
                               parent_family="F9002", private=True,
                               notes="Живе в місті, дзвонила 2026 року."))
    _w(tmp_path, "families", Family(id="F9001", husband="I9001", wife="I9002", children=["I9003"]))
    _w(tmp_path, "families", Family(id="F9002", husband="I9003", children=["I9004"]))
    return tmp_path


def _text(folder: Path, pattern: str = "*.md") -> str:
    return "\n".join(f.read_text(encoding="utf-8") for f in folder.rglob(pattern))


def test_the_living_are_absent_from_the_public_sources(space: Path) -> None:
    rep = B.build(space, public=True, html=False)
    docs = rep.out / "docs"
    assert rep.hidden == 1
    assert not (docs / "persons" / "I9004.md").exists()
    body = _text(docs) + _text(docs / "assets", "*.json")
    assert LIVING_NAME not in body
    assert "I9004" not in _text(docs)
    assert (docs / "persons" / "I9001.md").is_file()
    family = (docs / "families" / "F9002.md").read_text(encoding="utf-8")
    assert '<span class="nysh-pc__name">приватна особа</span>' in family
    # Відкриту версію можна шукати лише серед опублікованих.
    index = (docs / "assets" / "search.json").read_text(encoding="utf-8")
    assert "I9004" not in index and LIVING_NAME not in index
    assert "I9001" in index


def test_the_private_build_shows_the_living_by_decade(space: Path) -> None:
    rep = B.build(space, public=False, html=False)
    page = (rep.out / "docs" / "persons" / "I9004.md").read_text(encoding="utf-8")
    assert "Приватна особа" in page and "1970-х" in page and "1975" not in page
    assert "дзвонила" not in page, "нотатки живих не друкуються й у приватній версії"


def test_the_private_build_tree_and_graph_show_the_living_by_decade(space: Path) -> None:
    import json

    rep = B.build(space, public=False, html=False)
    for fname in ("tree.json", "graph.json"):
        data = json.loads((rep.out / "docs" / "assets" / fname).read_text(encoding="utf-8"))
        node = next(n for n in data["nodes"] if n["id"] == "I9004")
        assert node["name"] == "Оксана Тестова" and node["sex"] == "F", fname
        assert node.get("anon") is not True and node["private"] is True
        assert node["birth"] == "1970s" and node.get("photo_url") is None, fname
        assert "1975" not in json.dumps(node) and "lived_from" not in node, fname


def test_the_public_build_tree_and_graph_keep_the_living_anonymous(space: Path) -> None:
    import json

    rep = B.build(space, public=True, html=False)
    assets = rep.out / "docs" / "assets"
    for fname in ("tree.json", "graph.json"):
        data = json.loads((assets / fname).read_text(encoding="utf-8"))
        node = next(n for n in data["nodes"] if n["id"] == "I9004")
        assert node["name"] == "(приватна особа)" and node["anon"] is True, fname
    assert "Оксана" not in (assets / "tree.json").read_text(encoding="utf-8")


def test_a_hidden_person_stays_anonymous_in_a_private_build(space: Path) -> None:
    from nyshporka.site import render as R

    raw = {"nodes": [{"id": "I9004", "name": "Оксана Тестова", "private": True, "sex": "F",
                      "birth": 1975, "birth_decade": 1970, "death": None, "death_decade": None,
                      "parent_ids": []},
                     {"id": "I9003", "name": "Петро Тестовий", "private": False, "sex": "M",
                      "birth": 1880, "birth_decade": 1880}],
           "links": [], "families": [], "events": []}
    out = R._redact_tree_graph(raw, {"I9004"}, public=False)
    hid = next(n for n in out["nodes"] if n["id"] == "I9004")
    assert hid["name"] == "(приватна особа)" and hid["birth"] is None
    out = R._redact_graph(raw, {"I9004"}, public=False)
    assert next(n for n in out["nodes"] if n["id"] == "I9004")["birth"] is None
    open_ = R._redact_tree_graph(raw, set(), public=False)
    assert next(n for n in open_["nodes"] if n["id"] == "I9004")["name"] == "Оксана Тестова"


def test_config_groups_places_and_rejects_unknown_fields(space: Path) -> None:
    cfg_path = space / CFG.CONFIG
    cfg_path.parent.mkdir(parents=True)
    cfg_path.write_text("title: Рід Тестових\nplace_groups:\n"
                        "  - {id: pod, label: Поділля, match: [вінницьк]}\n", encoding="utf-8")
    rep = B.build(space, html=False)
    docs = rep.out / "docs"
    assert "Поділля" in (docs / "places" / "index.md").read_text(encoding="utf-8")
    assert "Рід Тестових" in (rep.out / "mkdocs.yml").read_text(encoding="utf-8") or \
        "\\u0420" in (rep.out / "mkdocs.yml").read_text(encoding="utf-8")
    cfg_path.write_text("titel: помилка\n", encoding="utf-8")
    with pytest.raises(CFG.ConfigError, match="titel"):
        CFG.load(space)


def test_overlay_pages_win_and_a_foreign_folder_is_not_overwritten(space: Path) -> None:
    overlay = space / CFG.OVERLAY
    overlay.mkdir(parents=True)
    (overlay / "index.md").write_text("# Своя головна\n", encoding="utf-8")
    rep = B.build(space, html=False)
    assert (rep.out / "docs" / "index.md").read_text(encoding="utf-8") == "# Своя головна\n"
    foreign = space / "elsewhere"
    foreign.mkdir()
    (foreign / "keep.txt").write_text("чуже", encoding="utf-8")
    with pytest.raises(B.SiteError, match="не порожня"):
        B.build(space, out=foreign, html=False)


def test_a_broken_canon_stops_the_build(space: Path) -> None:
    _w(space, "persons", _p("I9005", "Зайвий", "Тестовий", "M", parent_family="F9999"))
    env = O.call("site.build", {"html": False})
    assert not env.ok and "помилок" in env.error


def test_guard_names_a_leak_in_finished_html(tmp_path: Path) -> None:
    (tmp_path / "a.html").write_text(f"<p>{LIVING_NAME}</p><p>I9004</p>", encoding="utf-8")
    (tmp_path / "search").mkdir()
    (tmp_path / "search" / "index.json").write_text('{"x": "I9004"}', encoding="utf-8")
    guard = PUB.NameGuard({"I9004": [LIVING_NAME]}, None)
    leaks = PUB.guard_site(tmp_path, {"I9004"}, set(), guard)
    assert any("ім'я" in x for x in leaks)
    assert any(x.startswith("a.html: ID") for x in leaks)
    assert any(x.startswith("search/index.json: ID") for x in leaks)


def test_declined_case_forms_are_caught_by_stems() -> None:
    """🪤 Дослівна форма не бачить відмінка — «Оксану Тестову» ловлять основи."""
    persons = [_p("I9004", "Оксана", "Тестова", "F", born="1975")]
    stems, _ = PUB.stem_probes(persons, {"I9004"})
    assert PUB.NameGuard({}, stems).hits("лист від Оксани Тестової")


def _prefix_guard(*extra: Person) -> PUB.NameGuard:
    persons = [_p("I9006", "Іван", "Коваль", "M", private=True),
               _p("I9007", "Іван", "Ковальчук", "M", born="1800", died="1860"), *extra]
    hidden = {p.id for p in persons if p.private}
    stems, _ = PUB.stem_probes(persons, hidden)
    probes, _ = PUB.literal_probes(persons, hidden)
    return PUB.NameGuard(probes, stems, PUB.shown_names(persons, hidden))


@pytest.mark.parametrize("text", ["Іван Ковальчук", "**Іван** Ковальчук, 1800", "Ковальчук Іван"])
def test_a_published_name_that_extends_a_hidden_one_is_not_a_leak(text: str) -> None:
    """🪤 #103: «Іван Коваль» — початок «Іван Ковальчук», і збірка відмовляла."""
    assert _prefix_guard().first(text) is None


@pytest.mark.parametrize("text", [
    "Іван Коваль", "Коваль Іван", "Іван Ковальчук і Іван Коваль",
    # Продовження слова, яке не є іменем опублікованого, винятком не стає.
    "Іван Ковальчуков"])
def test_the_hidden_name_is_still_caught_next_to_a_longer_published_one(text: str) -> None:
    assert _prefix_guard().hits(text)


def test_an_appended_case_ending_is_still_caught_when_stems_are_off() -> None:
    """🪤 Для тезок основи вимкнені, тож «Іван Бондаря» бачить лише дослівна форма:
    межа слова після неї цей захист прибрала б."""
    persons = [_p("I9006", "Іван", "Бондар", "M", private=True),
               _p("I9007", "Іван", "Бондаренко", "M", born="1800", died="1860")]
    stems, ambiguous = PUB.stem_probes(persons, {"I9006"})
    assert stems is None and ambiguous == ["Іван Бондар"]
    probes, _ = PUB.literal_probes(persons, {"I9006"})
    guard = PUB.NameGuard(probes, stems, PUB.shown_names(persons, {"I9006"}))
    assert guard.hits("підпис Іван Бондаря")
    assert not guard.hits("Іван Бондаренко")


def test_a_published_name_does_not_excuse_a_longer_hidden_one() -> None:
    guard = _prefix_guard(_p("I9008", "Іван", "Ковальчук-Тестовий", "M", private=True))
    assert guard.hits("Іван Ковальчук-Тестовий")
    assert not guard.hits("Іван Ковальчук")


def test_a_hidden_name_at_the_end_of_a_published_one() -> None:
    """Збіг буває й не з початку: приховане ім'я — кінець довшого опублікованого."""
    guard = PUB.NameGuard({"I9006": ["Іван Коваль"]}, None, ["Петро Іван Коваль"])
    assert not guard.hits("Петро Іван Коваль")
    assert guard.hits("Павло Іван Коваль") and guard.hits("Іван Коваль")


def test_the_public_build_keeps_a_person_whose_name_extends_a_hidden_one(space: Path) -> None:
    _w(space, "persons", _p("I9006", "Іван", "Коваль", "M", private=True))
    _w(space, "persons", _p("I9007", "Іван", "Ковальчук", "M", born="1800", died="1860"))
    rep = B.build(space, public=True, html=B.mkdocs_available())
    assert not rep.leaks, rep.leaks
    page = (rep.out / "docs" / "persons" / "I9007.md").read_text(encoding="utf-8")
    assert "# Іван Ковальчук" in page
    assert not (rep.out / "docs" / "persons" / "I9006.md").exists()


def test_without_mkdocs_the_refusal_names_the_extra(space: Path,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(B, "mkdocs_available", lambda: False)
    env = O.call("site.build", {})
    assert not env.ok and "набір site" in env.error and "pip install nyshporka[site]" not in env.error


@pytest.mark.skipif(not B.mkdocs_available(), reason="MkDocs не встановлено (extra site)")
def test_public_html_passes_the_guard(space: Path) -> None:
    env = O.call("site.build", {"public": True})
    assert env.ok, env.error
    html = Path(env.data["html"])
    assert (html / "index.html").is_file()
    assert LIVING_NAME not in _text(html, "*.html")


@pytest.mark.skipif(not B.mkdocs_available(), reason="MkDocs не встановлено (extra site)")
def test_life_events_render_place_links_not_raw_markdown(space: Path) -> None:
    """🪤 `markdown="1"` на `<li>` не діє, поки його немає на `<ol>`: подія
    показувала сирий «[Село](../places/PL9001.md)» — код місця замість назви."""
    env = O.call("site.build", {})
    assert env.ok, env.error
    page = (Path(env.data["html"]) / "persons" / "I9001.html").read_text(encoding="utf-8")
    assert "PL9001.md)" not in page
    assert 'href="../places/PL9001.html">Село</a>' in page


def test_each_fact_shows_its_own_evidence_crop(space: Path) -> None:
    """Вирізка стоїть під фактом, який вона доводить, — не лише зноска на
    джерело й не лише галерея внизу; і в особи, і в родини."""
    from nyshporka.canon import refs

    crop = refs.citations_dir(space) / "test" / "test_book_0001_ivan.jpg"
    crop.parent.mkdir(parents=True, exist_ok=True)
    crop.write_bytes(b"\xff\xd8\xff\xd9")
    note = "Звірено оком. Доказ: `data/source/citations/test/test_book_0001_ivan.jpg`"
    cite = [Citation(source_id=SRC, confidence="direct", accessed=date(2026, 1, 1),
                     page="скан 0001", note=note)]
    me = _p("I9001", "Іван", "Тестовий", "M", died="1910", spouse_families=["F9001"])
    me = me.model_copy(update={"facts": [*me.facts, Fact(type="birth", date=GedDate(value="1850"),
                                                       status="confirmed", citations=cite)]})
    _w(space, "persons", me)
    _w(space, "families", Family(id="F9001", husband="I9001", wife="I9002", children=["I9003"],
                                 facts=[Fact(type="marriage", date=GedDate(value="1874"),
                                             status="confirmed", citations=cite)]))
    rep = B.build(space, public=False, html=False)
    docs = rep.out / "docs"
    url = "../assets/citations/test/test_book_0001_ivan.jpg"
    for page in (docs / "persons" / "I9001.md", docs / "families" / "F9001.md"):
        body = page.read_text(encoding="utf-8")
        life = body[body.index("nysh-life"):]
        assert f'<img src="{url}"' in life and 'title="скан 0001"' in life, page.name
    assert (docs / "assets" / "citations" / "test" / "test_book_0001_ivan.jpg").is_file()
    # Шлюб у «Житті» дружини несе ту саму вирізку.
    wife = (docs / "persons" / "I9002.md").read_text(encoding="utf-8")
    assert f'<img src="{url}"' in wife


def test_marriage_of_the_family_shows_in_each_spouses_life(space: Path) -> None:
    """Шлюб записано в картці родини — але в «Житті» обох подружжя він є,
    з ім'ям другого й зі своєю зноскою на джерело."""
    fam = Family(id="F9001", husband="I9001", wife="I9002", children=["I9003"],
                 facts=[Fact(type="marriage", date=GedDate(value="1874"), status="confirmed",
                             value="свідки Петро й Павло", citations=_cite())])
    _w(space, "families", fam)
    rep = B.build(space, public=False, html=False)
    page = (rep.out / "docs" / "persons" / "I9002.md").read_text(encoding="utf-8")
    life = page[page.index("nysh-life"):]
    assert "nysh-life__item--marriage" in life
    assert "⚭ Іван Тестовий; свідки Петро й Павло" in life
    assert f"[^{SRC}]:" in page


@pytest.mark.skipif(not B.mkdocs_available(), reason="MkDocs не встановлено (extra site)")
def test_a_failed_mkdocs_build_is_a_site_error(space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """MkDocs збирає сайт у процесі nysh: його відмова — зрозуміла `SiteError`
    з причиною, а не голий виняток посеред команди."""
    import mkdocs.config as MC
    from mkdocs.exceptions import ConfigurationError

    def broken(*_a: object, **_k: object) -> None:
        raise ConfigurationError("зламаний конфіг")

    monkeypatch.setattr(MC, "load_config", broken)
    with pytest.raises(B.SiteError, match=r"mkdocs build не зібрав сайт:\n.*зламаний конфіг"):
        B.build(space, public=True)


# ── відкрита версія: витоки, знайдені рецензією ─────────────────────────────
def _scan(space: Path, name: str, size: tuple[int, int] = (300, 40)) -> str:
    from PIL import Image

    rel = f"data/source/citations/test/{name}"
    f = space / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    Image.new("L", size, 200).save(f)
    return rel


def test_a_scan_cited_by_a_hidden_card_stays_home_whatever_the_manifest_says(space: Path) -> None:
    """🔴 Застарілий `cited_by` виніс на сайт метрику живої людини.

    Скан, на який посилається прихована картка, не публікується, навіть якщо
    маніфест приписує його опублікованій; скан лише опублікованої — публікується.
    """
    import json

    from nyshporka.canon import evidence as E

    hers = _scan(space, "oksana_birth.jpg")
    his = _scan(space, "petro_birth.jpg", (310, 40))
    both = _scan(space, "family_census.jpg", (320, 40))
    _w(space, "persons", _p("I9004", "Оксана", "Тестова", "F", born="1975",
                            parent_family="F9002", private=True,
                            notes=f"Доказ: `{hers}`, перепис: `{both}`"))
    _w(space, "persons", _p("I9003", "Петро", "Тестовий", "M", born="1880", died="1950",
                            parent_family="F9001", spouse_families=["F9002"],
                            notes=f"Доказ: `{his}`, перепис: `{both}`"))
    E.manifest_path(space).parent.mkdir(parents=True, exist_ok=True)
    E.manifest_path(space).write_text(json.dumps({
        hers: {"secured_to": hers, "cited_by": ["I9003.md"]},
        his: {"secured_to": his, "cited_by": ["I9003.md"]}}), encoding="utf-8")
    rep = B.build(space, public=True, html=False)
    docs = rep.out / "docs"
    assert not list(docs.rglob("oksana_birth.jpg")), "скан прихованої опубліковано"
    assert not list(docs.rglob("family_census.jpg")), "спільний із прихованою скан опубліковано"
    assert "oksana" not in _text(docs)
    assert list(docs.rglob("petro_birth.jpg")), "скан опублікованого загубився"


def test_private_case_stays_off_the_public_site_but_not_the_private(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """🔒 Справа з `private` у паспорті: на відкритому сайті ні шифри, ні кропу."""
    from nyshporka.cases import privacy

    # Вигаданий архів із літерним фондом: ID справжнього канону сюди не можна.
    sid = "S_TESTA_FR9001_D9"
    _w(space, "sources", Source(id=sid, type="archive", title="Тест-архів Р-9001-9 сповідна"))
    crop = _scan(space, "petro_confession.jpg", (330, 40))
    _w(space, "persons", Person(
        id="I9003", names=[NameVariant(form="Петро Тестовий", lang="uk", primary=True,
                                       given="Петро", surname="Тестовий")],
        sex="M", parent_family="F9001", spouse_families=["F9002"],
        facts=[Fact(type="birth", date=GedDate(value="1880"), status="confirmed",
                    citations=[Citation(source_id=sid, confidence="direct",
                                        accessed=date(2026, 1, 1))])],
        notes=f"Доказ: `{crop}`"))
    asked: list[str] = []

    def is_private(key: str) -> Path | None:
        asked.append(key)
        return space / "_source.json" if "/R-9001/" in key and key.endswith("/9") else None

    monkeypatch.setattr(privacy, "is_private", is_private)
    rep = B.build(space, public=True, html=False)
    docs = rep.out / "docs"
    assert rep.private_sources == [sid], asked
    assert not list(docs.rglob("petro_confession.jpg")), "кроп приватної справи на сайті"
    assert sid not in _text(docs) and "Тест-архів" not in _text(docs)
    assert "Петро" in _text(docs), "сама особа лишається"
    rep = B.build(space, public=False, html=False)
    assert list((rep.out / "docs").rglob("petro_confession.jpg")), "приватний сайт — усе"


def test_other_spellings_of_a_hidden_name_are_scrubbed(space: Path) -> None:
    overlay = space / CFG.OVERLAY
    overlay.mkdir(parents=True)
    (overlay / "story.md").write_text(
        "# Історія\n\n"
        "Рядок перший: Тестова Оксана приїхала.\n\n"
        "Рядок другий: **Оксана** Тестова писала.\n\n"
        "Рядок третій: [Оксана](../x.md) Тестова дзвонила.\n\n"
        "Рядок четвертий: лишається.\n", encoding="utf-8")
    rep = B.build(space, public=True, html=False)
    story = (rep.out / "docs" / "story.md").read_text(encoding="utf-8")
    assert "Оксана" not in story
    assert "лишається" in story


def test_the_guard_reads_the_escaped_search_index(tmp_path: Path) -> None:
    import json

    (tmp_path / "search").mkdir()
    (tmp_path / "search" / "search_index.json").write_text(
        json.dumps({"docs": [{"text": "Мар\u2019яна Тестова"}]}), encoding="utf-8")
    guard = PUB.NameGuard({"I9008": ["Мар'яна Тестова"]}, None)
    assert PUB.guard_site(tmp_path, {"I9008"}, set(), guard), "ім'я в \\uXXXX пройшло сторожа"


def test_overlay_files_other_than_pages_stay_out_of_the_public_site(space: Path) -> None:
    overlay = space / CFG.OVERLAY
    (overlay / "stories").mkdir(parents=True)
    (overlay / "stories" / "letter.txt").write_text(f"{LIVING_NAME}, I9004", encoding="utf-8")
    rep = B.build(space, public=True, html=False)
    assert not (rep.out / "docs" / "stories" / "letter.txt").exists()
    assert rep.skipped == ["stories/letter.txt"]
    private = B.build(space, public=False, html=False)
    assert (private.out / "docs" / "stories" / "letter.txt").exists()


def test_hidden_nodes_carry_no_years_and_families_no_marriage_year(space: Path) -> None:
    import json

    _w(space, "families", Family(id="F9002", husband="I9003", children=["I9004"],
                                 facts=[Fact(type="marriage", date=GedDate(value="1905-06-01"),
                                             status="confirmed")]))
    rep = B.build(space, public=True, html=False)
    tree = json.loads((rep.out / "docs" / "assets" / "tree.json").read_text(encoding="utf-8"))
    node = next(n for n in tree["nodes"] if n["id"] == "I9004")
    assert not {"lived_from", "lived_to", "birth_decade"} & set(node)
    assert node["birth"] is None and node["name"] == "(приватна особа)"
    fam = next(f for f in tree["families"] if f["id"] == "F9002")
    assert fam["marriage_year"] is None
    page = (rep.out / "docs" / "families" / "F9002.md").read_text(encoding="utf-8")
    assert "1905" not in page, "точна дата шлюбу родини з прихованою"


def test_a_public_build_without_hidden_still_drops_oral_sources(space: Path) -> None:
    _w(space, "persons", _p("I9004", "Оксана", "Тестова", "F", born="1908", died="1980",
                            parent_family="F9002"))
    _w(space, "sources", Source(id="S_TEST_ORAL", type="oral", title="Розповідь сусідки"))
    p = _p("I9001", "Іван", "Тестовий", "M", born="1850", died="1910", spouse_families=["F9001"])
    p.facts[0].citations.append(Citation(source_id="S_TEST_ORAL", confidence="indirect",
                                         accessed=date(2026, 1, 1)))
    _w(space, "persons", p)
    rep = B.build(space, public=True, html=False)
    assert rep.hidden == 0
    assert not (rep.out / "docs" / "sources" / "S_TEST_ORAL.md").exists()


def test_a_recent_burial_counts_as_a_recent_death() -> None:
    p = _p("I9006", "Ганна", "Тестова", "F", born="1950")
    p.facts.append(Fact(type="burial", date=GedDate(value="2019")))
    assert "I9006" in PUB.hidden_ids([p], CFG.SiteConfig())


def _dated(pid: str, **dates: GedDate) -> Person:
    return Person(id=pid, names=[NameVariant(form=pid, lang="uk", primary=True)],
                  facts=[Fact(type=k, date=d) for k, d in dates.items()])  # type: ignore[arg-type]


def _range(year: str, qualifier: str, end: str | None = None) -> GedDate:
    return GedDate(value=year, precision="year", qualifier=qualifier, range_end=end)


def test_the_public_site_takes_the_latest_year_a_date_allows() -> None:
    """«Між 1900 і 1990» — це й 1990: перший рік відкривав би, можливо, живого.
    Дата «до» вже й так читалась своєю межею."""
    hidden = PUB.hidden_ids([
        _dated("I9101", birth=_range("1900", "between", "1990")),
        _dated("I9102", birth=GedDate(value="1910"), death=_range("1990", "between", "2005")),
        _dated("I9103", birth=GedDate(value="1850"), death=_range("1900", "before")),
    ], CFG.SiteConfig())
    assert hidden == {"I9101", "I9102"}


def test_an_after_date_decides_only_when_its_own_year_does() -> None:
    """«Після 1900» живого не виключає, як і в імпорті: вирішує решта картки, а не
    знає ніхто — прихований."""
    hidden = PUB.hidden_ids([
        _dated("I9201", birth=_range("1900", "after")),
        _dated("I9202", birth=_range("1900", "after"), census=GedDate(value="1910")),
        _dated("I9203", death=_range("1880", "after")),
        _dated("I9204", birth=GedDate(value="1850"), death=_range("1880", "after")),
        _dated("I9205", birth=GedDate(value="1850"), death=_range("2001", "after")),
    ], CFG.SiteConfig())
    assert hidden == {"I9201", "I9203", "I9205"}


def test_the_build_folder_is_ignored_by_git(space: Path) -> None:
    rep = B.build(space, html=False)
    assert (rep.out / ".gitignore").read_text(encoding="utf-8").strip() == "*"


def test_public_without_html_is_refused(space: Path) -> None:
    env = O.call("site.build", {"public": True, "html": False})
    assert not env.ok and "сторож" in env.error


def _hypotheses(root: Path) -> None:
    from nyshporka.models import Hypothesis
    _w(root, "hypotheses", Hypothesis(
        id="H9001", claim="Петро [[I9003]] — син Івана [[I9001]].", status="open",
        about=["I9003", "I9001", "F9001"], basis="Сусідство в сповідці.",
        decides="Метрика народження 1880.", updated=date(2026, 1, 1)))
    _w(root, "hypotheses", Hypothesis(
        id="H9002", claim="Оксана [[I9004]] — онука Івана.", status="closed",
        about=["I9004"], verdict="Дослідник: так.", reopen_if="Інша метрика.",
        updated=date(2026, 1, 1)))


def test_hypotheses_get_pages_and_show_on_persons(space: Path) -> None:
    _hypotheses(space)
    rep = B.build(space, html=False)
    docs = rep.out / "docs"
    page = (docs / "hypotheses" / "H9001.md").read_text(encoding="utf-8")
    assert "Метрика народження 1880." in page and "Відкрита" in page
    assert "H9001.md" in (docs / "hypotheses" / "index.md").read_text(encoding="utf-8")
    person = (docs / "persons" / "I9003.md").read_text(encoding="utf-8")
    assert "../hypotheses/H9001.md" in person
    assert "../hypotheses/H9001.md" in (docs / "families" / "F9001.md").read_text(encoding="utf-8")
    assert rep.counts["hypotheses"] == 2


def test_public_build_drops_hypotheses_about_the_hidden(space: Path) -> None:
    _hypotheses(space)
    rep = B.build(space, public=True, html=False)
    docs = rep.out / "docs"
    assert (docs / "hypotheses" / "H9001.md").is_file()
    assert not (docs / "hypotheses" / "H9002.md").exists()
    assert "H9002" not in (docs / "hypotheses" / "index.md").read_text(encoding="utf-8")
    assert rep.counts["hypotheses"] == 1


def test_wikilink_to_a_person_is_labelled_with_the_name(tmp_path: Path) -> None:
    pytest.importorskip("mkdocs")  # хуки сайту — лише з набором `site`
    from nyshporka.site import hooks as H
    docs = tmp_path / "docs"
    (docs / "persons").mkdir(parents=True)
    (docs / "persons" / "I9001.md").write_text("# x\n", encoding="utf-8")
    (docs / "assets").mkdir()
    (docs / "assets" / "search.json").write_text(
        '[{"id": "I9001", "n": "Іван Тестовий"}]', encoding="utf-8")
    cfg = {"docs_dir": str(docs)}
    H.on_files([], config=cfg)
    out = H.on_page_markdown("Син [[I9001]], брат [[I9099]].", page=None, config=cfg, files=None)
    assert out == "Син [[I9001|Іван Тестовий]], брат *I9099*."


def test_a_fact_note_shows_in_the_life_and_hides_with_the_card_notes(space: Path) -> None:
    """#45: `note` факту (NOTE, AGE, ADDR з GEDCOM) — під фактом у «Житті».

    🔴 Ховається там само, де нотатки картки: у живого — навіть у приватній
    збірці (там бувають адреса з перепису й дата, яку розбирач не зрозумів, тож
    округлення до десятиліття її не прикрило б); у відкритій — у кожного, хто
    торкається прихованого."""
    def with_note(p: Person, text: str) -> Person:
        return p.model_copy(update={"facts": [
            *p.facts, Fact(type="immigration", date=GedDate(value="1900"), note=text,
                           status="confirmed", citations=_cite())]})

    _w(space, "persons", with_note(
        _p("I9001", "Іван", "Тестовий", "M", born="1850", died="1910",
           spouse_families=["F9001"]), "Судно Kaiser\nпорт Гамбург"))
    _w(space, "persons", with_note(
        _p("I9003", "Петро", "Тестовий", "M", born="1880", died="1950",
           parent_family="F9001", spouse_families=["F9002"]), "Вік: 20"))
    _w(space, "persons", with_note(
        _p("I9004", "Оксана", "Тестова", "F", born="1975", parent_family="F9002",
           private=True), "Дата: 12 травня 1995"))
    docs = B.build(space, public=False, html=False).out / "docs"
    ivan = (docs / "persons" / "I9001.md").read_text(encoding="utf-8")
    assert "Судно Kaiser" in ivan[ivan.index("nysh-life"):] and "порт Гамбург" in ivan
    assert "Вік: 20" in (docs / "persons" / "I9003.md").read_text(encoding="utf-8")
    assert "12 травня" not in (docs / "persons" / "I9004.md").read_text(encoding="utf-8")

    docs = B.build(space, public=True, html=False).out / "docs"
    assert "Судно Kaiser" in (docs / "persons" / "I9001.md").read_text(encoding="utf-8")
    assert "Вік: 20" not in _text(docs), "Петро — батько прихованої: нотатки не публікуються"


def test_a_recent_cremation_counts_as_a_recent_death(space: Path) -> None:
    """Кремація (і спадкова справа) без запису смерті — та сама смерть, що й
    поховання: недавня означає живих найближчих (#45 — до нього `CREM` і
    `PROB` губились при імпорті, тож і не публікувались)."""
    from nyshporka.site.config import SiteConfig

    cfg = SiteConfig()
    recent = cfg.died_after + 1
    cremated = _p("I9101", "Петро", "Тестовий", "M", born="1910")
    cremated.facts.append(Fact(type="cremation", date=GedDate(value=str(recent))))
    probated = _p("I9102", "Павло", "Тестовий", "M", born="1910")
    probated.facts.append(Fact(type="probate", date=GedDate(value=str(recent))))
    hidden = PUB.hidden_ids([cremated, probated], cfg)
    assert {"I9101", "I9102"} <= hidden


def test_a_living_spouse_keeps_the_family_fact_notes_off_even_the_private_site(
        space: Path) -> None:
    """`note` живого не друкується й у приватній збірці — і нотатка шлюбу теж:
    «вінчались на вулиці Ринок, 5» — адреса живої людини."""
    _w(space, "persons", _p("I9006", "Тарас", "Тестовий", "M", born="1880", died="1950",
                            spouse_families=["F9003"]))
    _w(space, "persons", _p("I9005", "Олена", "Тестова", "F", born="1885",
                            private=True, spouse_families=["F9003"]))
    _w(space, "families", Family(
        id="F9003", husband="I9006", wife="I9005",
        facts=[Fact(type="marriage", date=GedDate(value="1910"), status="confirmed",
                    note="вінчались на вулиці Ринок, 5", citations=_cite())]))
    docs = B.build(space, public=False, html=False).out / "docs"
    assert "вулиці Ринок" not in _text(docs)


def test_a_fact_note_is_text_not_markup(space: Path) -> None:
    _w(space, "persons", _p("I9001", "Іван", "Тестовий", "M", born="1850", died="1910",
                            spouse_families=["F9001"]).model_copy(update={"facts": [
        Fact(type="residence", note="<div class=\"x\">кв. 4 & <b>двір</b>",
             status="confirmed", citations=_cite())]}))
    page = (B.build(space, public=False, html=False).out / "docs" / "persons"
            / "I9001.md").read_text(encoding="utf-8")
    assert '<div class="x">' not in page and "&lt;b&gt;двір&lt;/b&gt;" in page


def test_a_fact_value_and_note_are_text_not_markup_or_links(space: Path) -> None:
    """🔴 `value` факту тепер несе вміст `FACT`, `DSCR`, `_XYZ` із чужого дерева,
    а `| e` у `note` не рятує від Markdown: `[x](javascript:…)` ставав посиланням.
    Посилання дослідника на картку (`[[I…]]`) лишається посиланням."""
    markdown = pytest.importorskip("markdown")
    _w(space, "persons", _p("I9001", "Іван", "Тестовий", "M", born="1850", died="1910",
                            spouse_families=["F9001"]).model_copy(update={"facts": [
        Fact(type="other", value="_XYZ: <img src=x onerror=alert(1)>", status="confirmed",
             citations=_cite()),
        Fact(type="other", value="[клік](javascript:alert(1))", status="confirmed",
             citations=_cite()),
        Fact(type="residence", value="біля [[I9003]]", note="[джерело](javascript:alert(2))",
             status="confirmed", citations=_cite())]}))
    page = (B.build(space, public=False, html=False).out / "docs" / "persons"
            / "I9001.md").read_text(encoding="utf-8")
    html = markdown.markdown(page, extensions=["md_in_html", "attr_list"])
    assert "<img src=x" not in html
    assert 'href="javascript' not in html
    assert "[[I9003]]" in page, "посилання на картку не екрануються"


def test_family_notes_with_a_living_member_stay_off_even_the_private_site(
        space: Path) -> None:
    """Нотатки картки родини (тепер і `NOTE` родини з GEDCOM) — той самий наратив,
    що й `note` її фактів: з живим у родині не друкуються в жодній збірці, як і
    нотатки картки самої живої особи (`privacy.redact_person`)."""
    _w(space, "persons", _p("I9006", "Тарас", "Тестовий", "M", born="1880", died="1950",
                            spouse_families=["F9003"]))
    _w(space, "persons", _p("I9005", "Олена", "Тестова", "F", born="1985",
                            private=True, spouse_families=["F9003"]))
    _w(space, "families", Family(id="F9003", husband="I9006", wife="I9005",
                                 notes="вінчались на вулиці Ринок, 5"))
    docs = B.build(space, public=False, html=False).out / "docs"
    assert "вулиці Ринок" not in _text(docs)



def _living_couple(space: Path, *, mixed: bool = False) -> None:
    """Шлюб 13.06.1998 у PL9001 (#50). Дружина I9004 (1975) жива; чоловік I9005 —
    живий (1973) або, у змішаній родині, без прапорця (1940), а шлюб тоді
    гіпотеза: така подія висить на чоловікові, не на живій дружині."""
    _w(space, "persons", _p("I9004", "Оксана", "Тестова", "F", born="1975", private=True,
                            parent_family="F9002", spouse_families=["F9003"]))
    _w(space, "persons", _p("I9005", "Андрій", "Тестовий", "M",
                            born="1940" if mixed else "1973", private=not mixed,
                            spouse_families=["F9003"]))
    _w(space, "families", Family(id="F9003", husband="I9005", wife="I9004", facts=[
        Fact(type="marriage", date=GedDate(value="1998-06-13"),
             status="hypothesis" if mixed else "confirmed",
             citations=_cite(), place_id="PL9001")]))


def _years_in(root: Path, years: tuple[str, ...], suffixes: tuple[str, ...]) -> list[str]:
    return sorted(f"{f.relative_to(root)}: {y}" for f in root.rglob("*") if f.suffix in suffixes
                  for y in years if y in f.read_text(encoding="utf-8"))


@pytest.mark.parametrize("mixed", [False, True], ids=["both-living", "one-living"])
def test_the_private_build_keeps_the_living_to_a_decade(space: Path, mixed: bool) -> None:
    """🔴 Приватна збірка: роки живих не точніше за десятиліття ніде — ні на
    сторінках, ні в `assets/*` (#50)."""
    _living_couple(space, mixed=mixed)
    docs = B.build(space, public=False, html=False).out / "docs"
    years = ("1975", "1998") if mixed else ("1975", "1973", "1998")
    leaks = _years_in(docs, years, (".md", ".json", ".geojson"))
    assert not leaks, "\n".join(leaks)
    assert not list(docs.rglob("*.full.json"))
    # Десятиліття лишається: приватна версія живих показує, а не стирає.
    assert "1990-х" in (docs / "families" / "F9003.md").read_text(encoding="utf-8")
    assert "1990-х" in (docs / "persons" / "I9005.md").read_text(encoding="utf-8")
    assert "1970-х" in (docs / "places" / "PL9001.md").read_text(encoding="utf-8")
    if not mixed:
        assert "1970-х" in (docs / "families" / "index.md").read_text(encoding="utf-8")


def test_the_private_html_keeps_the_living_to_a_decade(space: Path) -> None:
    """Те саме по готовому `html`: MkDocs індексує текст сторінок у
    `search_index.json` (#50)."""
    (space / CFG.CONFIG).parent.mkdir(parents=True, exist_ok=True)
    (space / CFG.CONFIG).write_text("languages: [uk]\n", encoding="utf-8")
    _living_couple(space, mixed=True)
    html = B.build(space, public=False, html=True).out / "html"
    assert (html / "search" / "search_index.json").is_file()
    leaks = _years_in(html, ("1975", "1998"), (".html", ".json", ".geojson"))
    assert not leaks, "\n".join(leaks)
    assert not list(html.rglob("*.full.json"))


def test_stale_full_json_is_removed_from_the_private_build(space: Path) -> None:
    """Повна графа зі старої збірки не лишається в docs (#50)."""
    out = B.build(space, public=False, html=False).out / "docs" / "assets"
    (out / "tree.full.json").write_text("{}", encoding="utf-8")
    B.build(space, public=False, html=False)
    assert not (out / "tree.full.json").exists()


def test_fact_crop_frame_does_not_inherit_the_gallery_ratio() -> None:
    """Кроп під подією носить клас плитки галереї заради лайтбоксу, але її рамка 4/3
    лишала під широким рядком метрики сотні пікселів порожнечі."""
    css = (Path(B.__file__).parent / "data/assets/css/theme.css").read_text(encoding="utf-8")
    tile = css.index(".md-typeset .nysh-gallery__item {")
    crop = css.index(".md-typeset .nysh-fact-crop { aspect-ratio: auto;")
    assert crop > tile, "однакова вага селекторів: перемагає правило, що стоїть нижче"
