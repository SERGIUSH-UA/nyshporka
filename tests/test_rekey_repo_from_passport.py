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
