"""Позначка «Уже взято» у видачі `share.pull` (ідея з відгуку порталу 65).

🔴 Позначка йде з журналу обміну, а не з обходу прогонів: на великому просторі
обхід коштує секунди, а в холодній програмі — хвилину, і пошук чекав би на неї.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from nyshporka import htr_store
from nyshporka import ops as O
from nyshporka.share import catalog as C
from nyshporka.share import journal
from nyshporka.share import segment as SG


@pytest.fixture
def space(tmp_path: Path):
    from nyshporka.core import workspace as W

    W.use(W.Workspace(root=tmp_path, name="тест", origin="test"))
    yield tmp_path
    W.reset()


def _row(repo: str, fond: str, opys: str, spr: str, *, shifra: str = "", segment: str = "") -> C.Row:
    return C.Row(shifra=shifra or f"{repo} {fond}-{opys}-{spr}", repo=repo, fond=fond, opys=opys,
                 spr=spr, segment=segment, url="https://x/t", sha256="a" * 64)


@pytest.fixture
def find(space: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    def no_sweep() -> None:
        raise AssertionError("пошук обходить прогони заради позначки")

    monkeypatch.setattr(htr_store, "local_reads", no_sweep)

    def run(*rows: C.Row) -> list[bool]:
        monkeypatch.setattr(C, "search", lambda *a, **k: (list(rows), len(rows), 99))
        env = O.call("share.pull", {"query": "тест"})
        assert env.ok, env.error
        return [r["taken"] for r in env.data["found"]]

    return run


def _took(key: str, *runs: str) -> None:
    journal.record(journal.IMPORTED, shifra=key, case_key=key, pages=3, runs=list(runs) or ["r"])


def test_taken_case_is_marked_and_its_neighbour_is_not(find: Any) -> None:
    _took("CDIAK/127/1012/8")
    assert find(_row("CDIAK", "127", "1012", "8"), _row("CDIAK", "127", "1012", "80"),
                _row("CDIAK", "127", "1013", "8")) == [True, False, False]


def test_dropped_case_loses_the_mark_and_gets_it_back(find: Any) -> None:
    row = _row("CDIAK", "127", "1012", "8")
    _took("CDIAK/127/1012/8")
    journal.record(journal.DROPPED, case_key="CDIAK/127/1012/8")
    assert find(row) == [False]
    _took("CDIAK/127/1012/8")
    assert find(row) == [True]


def test_given_away_is_not_taken(find: Any) -> None:
    journal.record(journal.PACKED, shifra="CDIAK 127-1012-8", case_key="CDIAK/127/1012/8", pages=3)
    assert find(_row("CDIAK", "127", "1012", "8")) == [False]


def test_archive_code_synonym(find: Any) -> None:
    """Пул пише Вінницький архів `DAVIO`, журнал простору — `DAVO`."""
    _took("DAVO/904/1/5")
    assert find(_row("DAVIO", "904", "1", "5")) == [True]


def test_only_the_taken_segment_is_marked(find: Any) -> None:
    _took("DASO/7641/1/1", SG.run_name("daso_7641", "dal"))
    assert find(_row("DASO", "7641", "1", "1", segment="dal"),
                _row("DASO", "7641", "1", "1", segment="ban")) == [True, False]


def test_printed_edition_year(find: Any) -> None:
    """Рік видання не має опису, і ключ четвірки на нього не лягає."""
    _took("VYD/KHEV/1916", "vyd_khev_1916")
    assert find(_row("VYD", "KHEV", "", "1916", shifra="VYD/KHEV/1916"),
                _row("VYD", "KHEV", "", "1917", shifra="VYD/KHEV/1917")) == [True, False]
