"""Відгук №45: справа змінює АРХІВ у ключі, а не опис — облік іде за нею.

Тека `mom_655-1-1` з паспортом ДАКрО до 0.53.4 мала ключ `MOM/655/1/1`: слово
перед фондом бралось за архів, паспорт не питався. Після виправлення розбору
ключ стає `DAKRO/655/1/1`, і все, що людина записала під старим, — нотатки
сторінок, картка Супряги, прогони обох голосів — має знайтись під новим без
перейменування тек і без повторного HTR. Відкат повертає облік як був.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from _cherha import drop_space, frames, make_space, write_run

OLD, NEW = "MOM/655/1/1", "DAKRO/655/1/1"


@pytest.fixture
def mom_space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from nyshporka.library import build_library, write_library

    root = make_space(tmp_path, monkeypatch)
    d = frames(root, "mom_655-1-1")
    write_library(build_library())                       # ключ з імені: MOM
    htr = root / "reports" / "htr"
    write_run(htr / "mom_655-1-1_pysar", d, key=OLD)
    write_run(htr / "mom_655-1-1_diak_v16", d, key=OLD)
    _json(root / "data/pages/MOM/655-1-1.json", {
        "version": 1, "key": OLD, "repo": "MOM", "fond": "655", "opys": "1", "spr": "1",
        "pages": {"0001.jpg": {"scan": "0001.jpg", "page_type": "birth",
                               "surnames": ["Коваль"], "noted": "2026-12-01",
                               "status": "full"}},
        "records": []})
    _json(root / "data/share/cards.json", {OLD: {"title": "Метрика"}})
    yield root, d
    drop_space()


def _json(p: Path, data: Any) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _read(p: Path) -> Any:
    return json.loads(p.read_text(encoding="utf-8"))


def _passport(d: Path) -> None:
    from nyshporka import library as L

    _json(d / "_source.json", {"shifra": "ДАКрО 655-1-1", "repo": "DAKRO"})
    L._sidecar_case.cache_clear()


def test_the_rebuild_names_the_move_and_rekey_carries_the_record(mom_space) -> None:
    from nyshporka import htr_store as H
    from nyshporka import library as L
    from nyshporka.cases import rekey as RK
    from nyshporka.core import legacy_key
    from nyshporka.pagestore import store as S

    root, d = mom_space
    assert {e.key for e in L.build_library()} >= {OLD}
    _passport(d)
    L.write_library(L.build_library())
    assert L.LAST_RENAMED == {OLD: NEW}
    assert any("rekey --apply" in line for line in L.renamed_report())

    pl = RK.plan()
    assert OLD in pl.moves and pl.moves[OLD] == NEW, pl.moves
    got = RK.apply()
    assert got["problems"] == [], got
    assert got["census_after"]["page_notes"] == got["census_before"]["page_notes"]

    ref = S.resolve_case("ДАКрО 655-1-1")
    assert ref.key == NEW
    case = S.load_case(ref)
    assert case is not None and set(case.pages) == {"0001.jpg"}
    assert NEW in _read(root / "data/share/cards.json")
    assert OLD not in _read(root / "data/share/cards.json")

    legacy_key.reset()
    H._META_MEMO.clear()
    H._canon_case_key.cache_clear()
    from nyshporka.search import textops as T

    sc = T.scope_runs("ДАКрО 655-1-1")
    assert sc.get("key") == NEW, sc
    assert {str(r["name"]) for r in sc["rows"]} == {
        "mom_655-1-1_pysar", "mom_655-1-1_diak_v16"}, "обидва голоси без повторного HTR"


def test_old_voices_stay_with_the_case_after_a_new_run(mom_space) -> None:
    """🔴 Прогони йдуть за справою не лише запасним шляхом «за текою»: той
    вмикається, коли за ключем не знайшлося ЖОДНОГО прогону. Перший новий
    прогін під `DAKRO` інакше лишав у справі лише себе, а старі голоси —
    під `MOM`, і `share suggest` пропонував віддати `MOM/…`."""
    from nyshporka import htr_store as H
    from nyshporka import library as L
    from nyshporka.cases import rekey as RK
    from nyshporka.core import legacy_key
    from nyshporka.search import textops as T

    root, d = mom_space
    _passport(d)
    L.write_library(L.build_library())
    assert RK.apply()["problems"] == []
    write_run(root / "reports" / "htr" / "dakro_655-1-1_pysar_v32", d, key=NEW)
    legacy_key.reset()
    H._META_MEMO.clear()
    H._canon_case_key.cache_clear()
    H._RUNS_CACHE = None

    sc = T.scope_runs("ДАКрО 655-1-1")
    assert {str(r["name"]) for r in sc["rows"]} == {
        "mom_655-1-1_pysar", "mom_655-1-1_diak_v16", "dakro_655-1-1_pysar_v32"}
    rows = {str(r["name"]): r for r in H._list_cases()}
    for name in ("mom_655-1-1_pysar", "mom_655-1-1_diak_v16"):
        assert H.run_key(rows[name]) == NEW, rows[name]
        assert H.proven_key(rows[name]) == NEW, rows[name]


def test_rollback_returns_the_record(mom_space) -> None:
    from nyshporka import library as L
    from nyshporka.cases import rekey as RK

    root, d = mom_space
    before = {p.relative_to(root).as_posix(): p.read_bytes()
              for p in (root / "data" / "pages").rglob("*.json")}
    cards = (root / "data/share/cards.json").read_bytes()
    _passport(d)
    L.write_library(L.build_library())
    RK.apply()
    RK.rollback(force=True)
    after = {p.relative_to(root).as_posix(): p.read_bytes()
             for p in (root / "data" / "pages").rglob("*.json")}
    assert after == before
    assert (root / "data/share/cards.json").read_bytes() == cards


def test_pages_dir_keeps_an_alias_and_moves_a_new_archive(mom_space) -> None:
    """Псевдонім архіву в ключі (`DAVIO` при теці `DAVO`) файла не рухає — до
    0.53.4 тека завжди лишалась, де була; переїжджає лише справді інший архів."""
    from nyshporka.cases.rekey import _pages_dir

    assert _pages_dir("DAVO", "DAVIO") == "DAVO"
    assert _pages_dir("DAVIO", "DAVO") == "DAVIO"
    assert _pages_dir("DAKRO", "DAKRO") == "DAKRO"
    assert _pages_dir("MOM", "DAKRO") == "DAKRO"


def test_registry_and_search_agree_when_the_old_key_is_live_again(mom_space) -> None:
    """Старий ключ знову належить живій справі (з'явилась справжня книга `MOM`):
    прогін старої теки лишається прочитанням DAKRO і в пошуку, і в реєстрі —
    а не стає прочитанням нової, ще не читаної книги."""
    from nyshporka import htr_store as H
    from nyshporka import library as L
    from nyshporka.cases.resolve import resolve_run
    from nyshporka.core import legacy_key

    root, d = mom_space
    _passport(d)
    L.write_library(L.build_library())
    assert L.LAST_RENAMED == {OLD: NEW}
    frames(root, "2027/mom_655/655-1-1")
    L._sidecar_case.cache_clear()
    L.write_library(L.build_library())
    assert {e.key for e in L.build_library()} >= {OLD, NEW}
    legacy_key.reset()
    H._META_MEMO.clear()
    H._canon_case_key.cache_clear()
    H._RUNS_CACHE = None
    row = {str(r["name"]): r for r in H._list_cases()}["mom_655-1-1_pysar"]
    assert H.run_key(row) == NEW
    assert resolve_run("mom_655-1-1_pysar", str(d), meta_key=OLD).key == NEW


def test_a_card_already_under_the_new_key_wins_the_merge(mom_space) -> None:
    """Картка, записана вже за правильною шифрою, свіжіша за стару: порядок
    рядків у `cards.json` не вирішує; нотатки обох файлів сторінок зливаються."""
    from nyshporka import library as L
    from nyshporka.cases import rekey as RK
    from nyshporka.pagestore import store as S

    root, d = mom_space
    _json(root / "data/share/cards.json", {OLD: {"title": "стара", "years": [1840, 1845]},
                                           NEW: {"title": "нова"}})
    _json(root / "data/pages/DAKRO/655-1-1.json", {
        "version": 1, "key": NEW, "repo": "DAKRO", "fond": "655", "opys": "1", "spr": "1",
        "pages": {"0002.jpg": {"scan": "0002.jpg", "page_type": "birth",
                               "surnames": ["Мельник"], "noted": "2026-12-02",
                               "status": "full"}}, "records": []})
    _passport(d)
    L.write_library(L.build_library())
    assert RK.apply()["problems"] == []
    cards = _read(root / "data/share/cards.json")
    assert cards == {NEW: {"title": "нова", "years": [1840, 1845]}}, cards
    case = S.load_case(S.resolve_case(NEW))
    assert case is not None and set(case.pages) == {"0001.jpg", "0002.jpg"}
