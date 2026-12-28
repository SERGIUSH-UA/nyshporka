"""🧾 Реєстр справ не мовчить про нечитане і не оголошує PDF дочитаним наосліп.

Аудит 29.09.2026 знайшов у збірці реєстру дві вади одного роду — обидві робили
неповний зріз схожим на відповідь:

  · битий файл шару (`_htr_meta.json`, `clan_hunt/state.json`, файл сховища
    сторінок) зникав мовчки, і реєстр казав «пошуку не було», «ока не було».
    Один пошкоджений `state.json` давав `fuzzy_stage=none` УСІМ справам;
  · для справи-PDF знаменником покриття був один кадр на ФАЙЛ, тож прогін,
    що зупинився на 50-й сторінці з 300, виглядав повним.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest


@pytest.fixture
def space(tmp_path: Path, monkeypatch):
    """Порожній простір із підміненими шляхами модулів.

    🔴 Константи підмінюються поіменно (як у `test_case_volume`): `library`,
    `cases.db` і `cases.collect` заморожують шляхи на імпорті, і без цього
    збірка пішла б по справжньому простору розробника.
    """
    from nyshporka.core import workspace as W

    monkeypatch.setattr(W, "_override", None, raising=False)
    W._cached.cache_clear()
    W.use(W.Workspace(root=tmp_path, name="тест", origin="test"))

    from nyshporka import library as L
    from nyshporka.cases import collect as C
    from nyshporka.cases import db as DB

    for mod, attr, value in (
        (L, "case_base", lambda: tmp_path), (L, "raw_dir", lambda: tmp_path / "data" / "raw"),
        (L, "library_path", lambda: tmp_path / "data" / "derived" / "case_library.json"),
        (L, "verdicts_path", lambda: tmp_path / "data" / "spotter" / "case_verdicts.json"),
        (C, "case_base", lambda: tmp_path), (C, "htr_root", lambda: tmp_path / "reports" / "htr"),
        (C, "raw_dir", lambda: tmp_path / "data" / "raw"),
        (C, "pages_root", lambda: tmp_path / "data" / "pages"),
        (C, "clan_state", lambda: tmp_path / "data" / "clan_hunt" / "state.json"),
        (C, "derived_db", lambda: tmp_path / "data" / "derived" / "nyshporka.sqlite"),
        (DB, "index_path", lambda: tmp_path / "data" / "derived" / "case_index.sqlite"),
    ):
        monkeypatch.setattr(mod, attr, value)

    def _clear() -> None:
        for mod in (L, C, DB):
            for name in dir(mod):
                got = getattr(mod, name, None)
                if hasattr(got, "cache_clear"):
                    got.cache_clear()

    _clear()
    (tmp_path / "reports" / "htr").mkdir(parents=True)
    yield tmp_path
    _clear()


def _case(root: Path, *, jpgs: int = 0, pdf_pages: int | None = None,
          bad_pdf: bool = False) -> Path:
    """Справа ДАХмО 315-1-8433: кадри, або PDF на N сторінок, або битий PDF."""
    from nyshporka.cases import register as R

    d = root / "data" / "raw" / "справа"
    d.mkdir(parents=True)
    for i in range(1, jpgs + 1):
        (d / f"{i:04d}.jpg").write_bytes(b"x")
    if pdf_pages:
        import pypdfium2 as pdfium

        doc = pdfium.PdfDocument.new()
        for _ in range(pdf_pages):
            doc.new_page(100, 100)
        doc.save(str(d / "8433.pdf"))
        doc.close()
    if bad_pdf:
        # Не PDF зовсім: читач сторінок не відкриє його, і лишається лише
        # файловий лік — «1».
        (d / "8433.pdf").write_bytes(b"%PDF-1.4 obrizano")
    R.describe(d, shifra="ДАХмО 315-1-8433", title="Метрична книга")
    return d


def _run(root: Path, name: str, pages: list[str]) -> None:
    d = root / "reports" / "htr" / name
    d.mkdir(parents=True)
    (d / "_htr_meta.json").write_text(json.dumps({
        "version": 1, "case_dir": "data/raw/справа", "case_key": "DAHMO/315/8433",
        "model": "pysar_cyr_v17.pt", "updated": "2026-09-29T10:00:00",
        "pages": {p: {"chars": 100, "lines": 10} for p in pages},
    }, ensure_ascii=False), encoding="utf-8")


def _library() -> None:
    from nyshporka.library import build_library, write_library

    write_library(build_library())


def _only_case(rows: list[Any]) -> Any:
    got = [r for r in rows if r.key == "DAHMO/315/1/8433"]
    assert len(got) == 1, [r.key for r in rows]
    return got[0]


# ── 1. нечитані файли шарів ───────────────────────────────────────────────


def _corrupt_layers(root: Path) -> None:
    """Справа з прогоном і переглянутим аркушем + по битому файлу в кожному шарі."""
    _case(root, jpgs=3)
    _run(root, "spr-8433", ["0001.jpg", "0002.jpg", "0003.jpg"])
    broken_run = root / "reports" / "htr" / "spr-8433-bite"
    broken_run.mkdir()
    (broken_run / "_htr_meta.json").write_text("{obrizano", encoding="utf-8")

    pages = root / "data" / "pages" / "DAHMO"
    pages.mkdir(parents=True)
    (pages / "315-8433.json").write_text(json.dumps({
        "case": "DAHMO/315/8433",
        "pages": {"0001.jpg": {"status": "full"}}}), encoding="utf-8")
    (pages / "315-9999.json").write_text("[1, 2", encoding="utf-8")

    clan = root / "data" / "clan_hunt"
    clan.mkdir(parents=True)
    (clan / "state.json").write_text('{"runs": {', encoding="utf-8")


def test_unreadable_layer_files_are_reported_and_rest_survives(space: Path) -> None:
    """Битий файл іде в перелік, а решта справи збирається як була."""
    from nyshporka.cases.collect import collect_rows

    _corrupt_layers(space)
    _library()
    bad: list[dict[str, str]] = []
    rows, _ = collect_rows(unreadable=bad)

    paths = {b["path"] for b in bad}
    assert "data/clan_hunt/state.json" in paths, bad
    assert "reports/htr/spr-8433-bite/_htr_meta.json" in paths, bad
    assert "data/pages/DAHMO/315-9999.json" in paths, bad
    assert all(b["why"] for b in bad), "причина мусить бути названа"

    row = _only_case(rows)
    # Один битий файл не гасить сусідні: прогін і аркуш лишаються в справі.
    assert row.htr_runs == ["spr-8433"]
    assert row.htr_stage == "pysar"
    assert (row.pages_noted, row.pages_full) == (1, 1)


def test_non_object_pages_file_does_not_crash_build(space: Path) -> None:
    """JSON-список у сховищі сторінок раніше валив УСЮ збірку на `data.get`."""
    from nyshporka.cases.collect import collect_rows

    _case(space, jpgs=1)
    pages = space / "data" / "pages" / "DAHMO"
    pages.mkdir(parents=True)
    (pages / "315-8433.json").write_text("[]", encoding="utf-8")
    _library()
    bad: list[dict[str, str]] = []
    collect_rows(unreadable=bad)
    assert [b["path"] for b in bad] == ["data/pages/DAHMO/315-8433.json"]


def test_build_result_and_staleness_carry_unreadable(space: Path) -> None:
    """Збірка віддає перелік нагору, і кожне читання реєстру бачить неповноту."""
    from nyshporka.cases import db

    _corrupt_layers(space)
    _library()
    res = db.build_index()
    assert {b["path"] for b in res["unreadable"]} >= {"data/clan_hunt/state.json"}

    for quick in (False, True):
        st = db.staleness(quick=quick)
        assert st["stale"], f"неповний зріз не можна видавати за свіжий (quick={quick})"
        assert any("не прочитано" in r for r in st["reasons"]), st


def test_cli_build_prints_unreadable(space: Path) -> None:
    """`nysh cases build` каже про нечитане вголос і поіменно."""
    from typer.testing import CliRunner

    from nyshporka.cases.cli import app

    _corrupt_layers(space)
    _library()
    out = CliRunner().invoke(app, ["build"])
    assert out.exit_code == 0, out.output
    assert "НЕПОВНИЙ" in out.output
    assert "state.json" in out.output


def test_clean_build_reports_nothing(space: Path) -> None:
    """Без битих файлів — жодного застереження: вічно червоний прапор вимикають."""
    from nyshporka.cases import db

    _case(space, jpgs=1)
    _library()
    assert db.build_index()["unreadable"] == []
    assert not any("не прочитано" in r for r in db.staleness()["reasons"])


# ── 2. справа-PDF: знаменник — сторінки, а не файли ───────────────────────


def test_pdf_frames_are_pages_not_files(space: Path) -> None:
    """Лічильник кадрів для теки з PDF дає сторінки, а не «1 файл»."""
    from nyshporka.cases import collect as C

    _case(space, pdf_pages=5)
    C._FRAMES_INDEX = {}
    assert C._count_frames("data/raw/справа") == 5
    assert C._count_frames("data/raw/справа/8433.pdf") == 5
    C._FRAMES_INDEX = C._frames_index(C._raw_scans())
    assert C._count_frames("data/raw/справа") == 5


def test_pdf_case_with_partial_run_is_not_complete(space: Path) -> None:
    """Прогін на 2 сторінки з 5 у PDF — обірваний, а не «прочитано»."""
    from nyshporka.cases.collect import collect_rows

    _case(space, pdf_pages=5)
    _run(space, "spr-8433", ["0001.jpg", "0002.jpg"])
    _library()
    row = _only_case(collect_rows()[0])
    assert row.frames == 5
    assert row.htr_stage == "partial"


def test_uncountable_pdf_never_claims_complete(space: Path) -> None:
    """Сторінок PDF не порахувати — повноти не доведено, стан `partial`.

    Файловий лік дає знаменник «1», і прогін на одну сторінку виглядав би
    дочитаним — при тому, що в книзі їх може бути триста.
    """
    from nyshporka.cases.collect import collect_rows

    _case(space, bad_pdf=True)
    _run(space, "spr-8433", ["0001.jpg"])
    _library()
    row = _only_case(collect_rows()[0])
    assert row.htr_stage == "partial"


def test_image_case_complete_run_stays_complete(space: Path) -> None:
    """Контроль: справа з кадрами й повним прогоном лишається прочитаною."""
    from nyshporka.cases.collect import collect_rows

    _case(space, jpgs=2)
    _run(space, "spr-8433", ["0001.jpg", "0002.jpg"])
    _library()
    assert _only_case(collect_rows()[0]).htr_stage == "pysar"


def test_ordered_case_with_broken_passport_is_reported(space: Path) -> None:
    """Замовлена справа з битим паспортом не зникає мовчки (аудит 29.09.2026).

    Тека з карткою, але без кадрів — «замовлено, не завантажено». Нечитаний
    `_source.json` тут відкидався `except Exception: continue`, і справа
    просто випадала з реєстру.
    """
    from nyshporka.cases.collect import collect_rows

    ok = space / "data" / "raw" / "daoo" / "spr-1"
    ok.mkdir(parents=True)
    (ok / "_source.json").write_text(
        '{"shifra": "ДАОО 37-1-1", "title": "Метрична книга"}', encoding="utf-8")
    bad = space / "data" / "raw" / "daoo" / "spr-2"
    bad.mkdir(parents=True)
    (bad / "_source.json").write_text('{"shifra": "ДАОО 37-1-2", ', encoding="utf-8")
    listy = space / "data" / "raw" / "daoo" / "spr-3"
    listy.mkdir(parents=True)
    (listy / "_source.json").write_text("[1, 2]", encoding="utf-8")
    _library()
    got: list[dict[str, str]] = []
    rows, _ = collect_rows(unreadable=got)

    paths = {g["path"] for g in got}
    assert "data/raw/daoo/spr-2/_source.json" in paths, got
    assert "data/raw/daoo/spr-3/_source.json" in paths, got
    assert any(r.path == "data/raw/daoo/spr-1" and r.state == "ordered" for r in rows)


def test_ordered_case_repo_outside_dict_gets_latin_key(space: Path) -> None:
    """Архів поза давнім словником бере латинський код із паку архівів.

    11.11.2026 48 справ «ДАЧО 679-4-…» без кадрів на диску лягли під ключем
    `ДАЧО/679/4/…`, а їхні прогони несли `DACHO/679/4/…` — і випали в нічиї.
    """
    from nyshporka.cases.collect import collect_rows

    d = space / "data" / "raw" / "dacho_679" / "op4-spr-540"
    d.mkdir(parents=True)
    (d / "_source.json").write_text(
        '{"shifra": "ДАЧО 679-4-540", "title": "Метричні книги"}', encoding="utf-8")
    _library()
    rows, _ = collect_rows()
    keys = {r.key for r in rows if r.path == "data/raw/dacho_679/op4-spr-540"}
    assert keys == {"DACHO/679/4/540"}, keys


def test_offloaded_case_is_archived_not_ordered(space: Path) -> None:
    """Справа, чиї кадри знято після звірки з копією, — `archived`, а не «замовлено».

    30.09.2026 після вивантаження ANRM на Drive 154 справи стали `ordered`:
    паспорт є, кадрів немає — реєстр читав це як «ще не завантажено».
    Позначка буває і в теці справи, і на рівень нижче (`pages/`).
    """
    from nyshporka.cases.collect import collect_rows

    raw = space / "data" / "raw" / "daoo"
    restore = 'rclone copy "gdrive:scans-archive/raw/daoo/spr-1" "E:/x/spr-1"'
    cases = (
        ("spr-1", "", {"restore": restore, "drive_path": "scans-archive/raw/daoo/spr-1"}, {}),
        ("spr-2", "pages", {"drive_path": "scans-archive/raw/daoo/spr-2/pages"}, {}),
        ("spr-3", None, None, {}),
        ("spr-4", None, None, {"commons_url": "https://commons.wikimedia.org/wiki/File:X.pdf",
                               "purged_commons_verified": {"date": "2026-09-27"}}),
        ("spr-5", None, None, {"source": {"url": "https://sadowe.genealodzy.pl/id1703-sy51-se"},
                               "pages_dropped": {"how_to_restore": "skanoteka_download.py"}}),
    )
    for name, marker_in, marker, extra in cases:
        d = raw / name
        d.mkdir(parents=True)
        (d / "_source.json").write_text(json.dumps(
            {"shifra": f"ДАОО 37-1-{name[-1]}", "title": "Метрична книга", **extra},
            ensure_ascii=False), encoding="utf-8")
        if marker_in is not None:
            (d / marker_in).mkdir(exist_ok=True)
            (d / marker_in / "_offloaded.json").write_text(json.dumps(marker), encoding="utf-8")
    _library()
    rows, _ = collect_rows()
    got = {r.path: (r.state, r.archived_to) for r in rows}
    assert got["data/raw/daoo/spr-1"] == ("archived", restore)
    assert got["data/raw/daoo/spr-2"] == ("archived",
                                          "Google Drive: scans-archive/raw/daoo/spr-2/pages")
    assert got["data/raw/daoo/spr-3"] == ("ordered", "")
    assert got["data/raw/daoo/spr-4"] == (
        "archived", "Wikimedia Commons: https://commons.wikimedia.org/wiki/File:X.pdf")
    assert got["data/raw/daoo/spr-5"] == (
        "archived", "skanoteka_download.py · https://sadowe.genealodzy.pl/id1703-sy51-se")


def test_okrema_teka_pislia_zniattia_lyshaietsia_archived(space: Path, tmp_path_factory) -> None:
    """`nysh case --adopt` оголошує теку однієї справи коренем. Кадри знято — справа лишається
    в реєстрі `archived`, а не зникає разом із ними (PR #98, 28.12.2026)."""
    from dataclasses import replace

    from nyshporka.cases.collect import collect_rows
    from nyshporka.core import workspace as W

    d = tmp_path_factory.mktemp("skany") / "cdiak-127-1012-1167"
    d.mkdir()
    (d / "_source.json").write_text(json.dumps(
        {"shifra": "ЦДІАК 127-1012-1167", "title": "Метрична книга"}, ensure_ascii=False),
        encoding="utf-8")
    restore = 'rclone copy "gdrive:scans/1167" "E:/x/1167"'
    (d / "_offloaded.json").write_text(json.dumps({"restore": restore}), encoding="utf-8")
    W.use(replace(W.workspace(), extra_case_roots=(d,)))
    _library()
    rows, _ = collect_rows()
    got = [(r.key, r.state, r.archived_to) for r in rows if r.key.startswith("CDIAK/127")]
    assert got == [("CDIAK/127/1012/1167", "archived", restore)]


def test_commons_purged_take_passport_stays_archived(space: Path) -> None:
    """Справа з `cases take`, з якої Commons-чистка зняла PDF, — `archived`.

    01.10.2026 ДАХмО R-6380-1-215 і 1-225 випали з реєстру після чистки: паспорт
    `meta.json` від `take` шифри рядком не несе (лише `archive/fond/inv/spr`),
    а позначку `purged_commons_verified` чистка пише саме в нього.
    """
    from nyshporka.cases.collect import collect_rows

    d = space / "data" / "raw" / "dahmo_R-6380" / "spr-215"
    d.mkdir(parents=True)
    url = "https://commons.wikimedia.org/wiki/File:X.pdf"
    (d / "meta.json").write_text(json.dumps({
        "archive": "DAHMO", "fond": "R-6380", "inv": "1", "spr": "215",
        "title": "Книга РАЦС", "fetched_url": url,
        "purged_commons_verified": {"date": "2026-10-01"}}, ensure_ascii=False),
        encoding="utf-8")
    _library()
    got = {r.path: (r.state, r.archived_to, r.fond, r.spr) for r in collect_rows()[0]}
    assert got["data/raw/dahmo_R-6380/spr-215"] == (
        "archived", f"Wikimedia Commons: {url}", "R-6380", "215")


def test_archived_case_keeps_its_htr_runs(space: Path) -> None:
    """Прогін справи, чиї кадри вивантажено, лишається за нею.

    Бібліотека бачить лише справи з кадрами, і після вивантаження прогін із
    точним `case_key` мети йшов у «нічиї»: картка ANRM 5-2-442 казала
    «HTR: —» при повному тексті (30.09.2026). Друга справа перевіряє прив'язку
    лише за текою (`case_dir` без ключа).
    """
    from nyshporka.cases.collect import collect_rows

    raw = space / "data" / "raw" / "daoo"
    for n in ("1", "2"):
        d = raw / f"spr-{n}"
        d.mkdir(parents=True)
        (d / "_source.json").write_text(json.dumps(
            {"shifra": f"ДАОО 37-1-{n}", "title": "Метрична книга"}, ensure_ascii=False),
            encoding="utf-8")
        (d / "_offloaded.json").write_text('{"restore": "rclone copy x y"}', encoding="utf-8")
    _library()
    key_of = {r.path: r.key for r in collect_rows()[0]}
    k1 = key_of["data/raw/daoo/spr-1"]
    for run, case_dir, case_key in (("run-a", "data/raw/daoo/spr-1", k1),
                                    ("run-b", "data/raw/daoo/spr-2", "")):
        d = space / "reports" / "htr" / run
        d.mkdir(parents=True)
        (d / "_htr_meta.json").write_text(json.dumps({
            "version": 1, "case_dir": case_dir, "case_key": case_key,
            "model": "pysar_cyr_v17.pt", "updated": "2026-09-30T10:00:00",
            "pages": {"0001.jpg": {"chars": 100, "lines": 10}},
        }), encoding="utf-8")
    rows, orphans = collect_rows()
    by_path = {r.path: r for r in rows}
    for p, run in (("data/raw/daoo/spr-1", "run-a"), ("data/raw/daoo/spr-2", "run-b")):
        r = by_path[p]
        assert r.state == "archived"
        assert r.htr_runs == [run] and r.htr_stage == "pysar", (p, r.htr_runs, r.htr_stage)
    assert not [o for o in orphans if o["run"] in ("run-a", "run-b")], orphans



def _clear_library_caches() -> None:
    from nyshporka import library as L

    for name in dir(L):
        f = getattr(L, name, None)
        if hasattr(f, "cache_clear"):
            f.cache_clear()


def _offload(d: Path, names: list[str], marker: dict[str, Any]) -> None:
    for n in names:
        (d / n).unlink()
    (d / "_offloaded.json").write_text(json.dumps(marker), encoding="utf-8")
    _clear_library_caches()
    _library()


@pytest.mark.parametrize("marker", [
    {"restore": "E:/копія", "frames": 3, "unread_kept": 2, "frames_total": 5},
    # позначка до 0.53.5: `frames_total` немає
    {"restore": "E:/копія", "frames": 3, "unread_kept": 2},
], ids=["nova", "stara"])
def test_offload_ne_robyt_nedochytanu_spravu_prochytanoiu(space: Path,
                                                         marker: dict[str, Any]) -> None:
    """Рецензія 13.12.2026, B2: знято 3 прочитані з 5 — справа лишається частковою.

    Знаменником був лік кадрів на диску, тобто саме непрочитані: 3 з 2 — «прочитано»."""
    from nyshporka.cases.collect import collect_rows

    d = _case(space, jpgs=5)
    _run(space, "spr-8433", ["0001.jpg", "0002.jpg", "0003.jpg"])
    _library()
    before = _only_case(collect_rows()[0])
    assert (before.frames, before.state) == (5, "partial")
    _offload(d, ["0001.jpg", "0002.jpg", "0003.jpg"], marker)
    after = _only_case(collect_rows()[0])
    assert after.frames == 5
    assert after.state == "partial" and after.htr_stage == before.htr_stage


def test_offload_povernuti_kadry_ne_podvoiuiut_znamennyk(space: Path) -> None:
    from nyshporka.cases.collect import collect_rows

    d = _case(space, jpgs=5)
    _run(space, "spr-8433", ["0001.jpg", "0002.jpg", "0003.jpg", "0004.jpg", "0005.jpg"])
    # кадри повернули з копії, а позначка лишилась (її ніхто не знімає)
    (d / "_offloaded.json").write_text(json.dumps(
        {"restore": "E:/копія", "frames": 5, "unread_kept": 0}), encoding="utf-8")
    _library()
    row = _only_case(collect_rows()[0])
    assert row.frames == 5 and row.state != "partial"


def test_offload_vse_zniato_lyshaietsia_archived(space: Path) -> None:
    """Знято все — справа `archived` з нулем кадрів, навіть коли стара позначка
    подвоїла лік (кадри повертали й знімали вдруге: `frames` накопичувальне)."""
    from nyshporka.cases.collect import collect_rows

    d = _case(space, jpgs=5)
    _run(space, "spr-8433", ["0001.jpg", "0002.jpg", "0003.jpg", "0004.jpg", "0005.jpg"])
    _library()
    _offload(d, ["0001.jpg", "0002.jpg", "0003.jpg", "0004.jpg", "0005.jpg"],
             {"restore": "E:/копія", "frames": 10, "unread_kept": 0})
    row = _only_case(collect_rows()[0])
    assert (row.state, row.frames, row.htr_stage) == ("archived", 0, "pysar")


def test_rebuild_bachyt_pasport_zminenyi_inshym_protsesom(space: Path) -> None:
    """Рецензія 13.12.2026, B3: довгоживучий процес (демон, наглядач хмари) збирає
    бібліотеку вдруге — і бачить паспорт, який тим часом переписали поза ним."""
    from nyshporka.library import load_library

    d = space / "data" / "raw" / "dacho" / "тека-без-шифри-в-імені"
    d.mkdir(parents=True)
    for i in (1, 2):
        (d / f"{i:04d}.jpg").write_bytes(b"x")
    side = d / "_source.json"
    side.write_text(json.dumps({"shifra": "ДАХмО 315-1-8433"}, ensure_ascii=False),
                    encoding="utf-8")
    _library()
    keys = {e["key"] for e in load_library() if "dacho" in str(e.get("path"))}
    assert keys == {"DAHMO/315/1/8433"}
    # інший процес виправив опис сирим записом — без скидання кешів цього процесу
    side.write_text(json.dumps({"shifra": "ДАХмО 315-2-8433"}, ensure_ascii=False),
                    encoding="utf-8")
    _library()
    keys = {e["key"] for e in load_library() if "dacho" in str(e.get("path"))}
    assert keys == {"DAHMO/315/2/8433"}

# ── 3. PDF у хмарі: перебудова не стягує й не висить ──────────────────────


@pytest.fixture
def cloud_pdf(monkeypatch):
    """Кожен PDF — хмарна заглушка, а відкрити його означало б стягнути."""
    from nyshporka import pdfcount as PC

    monkeypatch.setattr(PC, "cloud_placeholder", lambda st: True)
    real = PC._open_count
    opened: list[str] = []

    def spy(path: str) -> int:
        opened.append(path)
        return real(path)

    monkeypatch.setattr(PC, "_open_count", spy)
    return opened


def test_cloud_pdf_is_skipped_and_denominator_marked_unknown(space: Path, cloud_pdf) -> None:
    """🔴 Перебудова не відкриває хмарний PDF, а справа стає «знаменник неточний».

    Сторонній користувач (macOS, жовтень 2026): 15 PDF у OneDrive, 2,9 ГБ —
    перебудова висіла, поки хмара віддавала файли лише заради числа сторінок.
    """
    from nyshporka.cases import db
    from nyshporka.cases.collect import collect_rows

    _case(space, pdf_pages=5)
    _run(space, "spr-8433", [f"{i:04d}.jpg" for i in range(1, 6)])
    res = db.rebuild()
    assert cloud_pdf == [], "хмарний PDF відкрито — перебудова стягувала б його"
    assert res["cloud"]["files"] == 1
    row = _only_case(collect_rows()[0])
    assert row.htr_stage == "partial", "без числа сторінок повноти не доведено"


def test_cli_build_names_cloud_pdfs_and_fetch_counts_them(space: Path, cloud_pdf) -> None:
    """`nysh cases build` каже про хмарні PDF; `--fetch-cloud` рахує їх один раз."""
    from typer.testing import CliRunner

    from nyshporka.cases.collect import collect_rows
    from nyshporka.cli import app

    _case(space, pdf_pages=5)
    out = CliRunner().invoke(app, ["cases", "build"])
    assert out.exit_code == 0, out.output
    assert "--fetch-cloud" in out.output and "справа" in out.output
    assert cloud_pdf == []

    out = CliRunner().invoke(app, ["cases", "build", "--fetch-cloud"])
    assert out.exit_code == 0, out.output
    assert "--fetch-cloud" not in out.output
    assert len(cloud_pdf) == 1
    assert _only_case(collect_rows()[0]).frames == 5

    # Далі — з кешу: заглушка вже не завада й не відкривається.
    out = CliRunner().invoke(app, ["cases", "build"])
    assert "--fetch-cloud" not in out.output
    assert len(cloud_pdf) == 1


def test_pdf_parts_named_p01_are_summed(tmp_path: Path) -> None:
    """`справа_p01…_pNN` — частини, а не копії тому.

    Без `p` у шаблоні частини 13 файлів (12 × 200 + 75) давали 275 кадрів
    замість 2475: повністю прочитана справа виглядала прочитаною на 11%.
    """
    import pypdfium2 as pdfium

    from nyshporka.library import _pdf_pages

    paths = []
    for i, n in enumerate((2, 2, 1), 1):
        doc = pdfium.PdfDocument.new()
        for _ in range(n):
            doc.new_page(100, 100)
        p = tmp_path / f"справа_p{i:02d}.pdf"
        doc.save(str(p))
        doc.close()
        paths.append(p)
    assert _pdf_pages(paths) == 5
    # Контроль: однакові копії тому без позначки частини рахуються раз.
    import shutil

    copies = [shutil.copy(paths[0], tmp_path / name) for name in ("том.pdf", "том-копія.pdf")]
    assert _pdf_pages([Path(c) for c in copies]) == 2
