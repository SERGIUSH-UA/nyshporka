"""Перед заливкою: чи названо той опис — пул і покажчик. Лише підказки.

27.09.2026 сімнадцять книг Нікополя поїхали в Супрягу під оп. 1 замість
оп. 3; під тими номерами в оп. 1 — інші села. Ворота цього не бачать і не
мусять: шифра правильна за формою. Бачить людина — якщо їй показати.
"""
from __future__ import annotations

from typing import Any

import pytest

from nyshporka.share import opys_check as C

CASE = {"repo": "DADNO", "fond": "193", "opys": "1", "spr": "201",
        "shifra": "ДАДнО 193-1-201", "title": "Нікополь", "years": [1885, 1885]}


class _Cell:
    pass


def test_the_same_number_in_another_opys_in_the_pool_is_named(monkeypatch):
    from nyshporka.share import pool

    monkeypatch.setattr(pool, "by_fond", lambda repo, fond: {
        ("3", "201", ""): _Cell(), ("1", "201", ""): _Cell(), ("3", "202", ""): _Cell()})
    got = C.check(CASE, network=False)
    assert [w["code"] for w in got] == ["pool_other_opys"]
    assert "193-3-201" in got[0]["text"] and "193-3-202" not in got[0]["text"]


def test_no_pool_snapshot_is_silence_not_a_claim(monkeypatch):
    from nyshporka.share import pool

    monkeypatch.setattr(pool, "by_fond", lambda repo, fond: None)
    assert C.check(CASE, network=False) == []


def test_the_index_title_is_shown_next_to_the_card(monkeypatch):
    from nyshporka.share import pool

    monkeypatch.setattr(pool, "by_fond", lambda repo, fond: {})
    seen: list[str] = []

    def card(label: str, fond: str, opys: str, spr: str) -> dict[str, Any]:
        seen.append(f"{label}-{fond}-{opys}-{spr}")
        return {"title": "Екатеринославский уезд с. Волосское Преображенская церковь",
                "years": "1866"}

    monkeypatch.setattr(C, "_duck_card", card)
    monkeypatch.setattr(C, "_local_db", lambda: None)
    got = C.check(CASE, network=True)
    assert seen == ["ДАДнО-193-1-201"]
    assert got[0]["code"] == "pokazhchyk"
    assert "Волосское" in got[0]["text"] and "Нікополь" in got[0]["text"]


def test_without_network_the_index_is_not_asked(monkeypatch):
    from nyshporka.share import pool

    monkeypatch.setattr(pool, "by_fond", lambda repo, fond: {})
    monkeypatch.setattr(C, "_duck_card", lambda *a: pytest.fail("мережа в пакуванні"))
    assert C.check(CASE, network=False) == []


def test_offline_environment_never_reaches_the_index(monkeypatch):
    """Тести й середовища без мережі не стукають у волонтерський сервіс."""
    from nyshporka.sources import http

    monkeypatch.setattr(http, "offline", lambda: True)
    assert C._duck_card("ДАДнО", "193", "1", "201") is None


def test_a_case_without_opys_gets_no_hints():
    assert C.check({**CASE, "opys": ""}, network=True) == []


def _copy(tmp_path, rows):
    """Мала копія покажчика тієї самої схеми, що й збирач дампу."""
    import sqlite3

    db = tmp_path / "duck_inspector_dump_20260901" / "duck.sqlite"
    db.parent.mkdir()
    con = sqlite3.connect(db)
    con.executescript("""create table archives (id, code); create table fonds (id, archive_id, code);
        create table inventories (id, fond_id, code); create table files (id, inventory_id, code, title);
        create table file_years (file_id, start_year, end_year);
        insert into archives values (1, 'ДАДнО'); insert into fonds values (1, 1, '193');
        insert into inventories values (1, 1, '1'); insert into inventories values (3, 1, '3');""")
    for fid, inv, spr, title, y1, y2 in rows:
        con.execute("insert into files values (?, ?, ?, ?)", (fid, inv, spr, title))
        if y1:
            con.execute("insert into file_years values (?, ?, ?)", (fid, y1, y2))
    con.commit()
    con.close()
    return db


def test_the_local_copy_answers_without_the_network(monkeypatch, tmp_path):
    """Копія знає справу — живий покажчик не питають зовсім."""
    from nyshporka.share import pool

    db = _copy(tmp_path, [(1, 1, "201", "Екатеринославский уезд с. Волосское", 1866, None),
                          (2, 3, "201", "Нікопольська церква", 1885, 1885)])
    monkeypatch.setenv("NYSH_DUCK_DB", str(db))
    monkeypatch.setattr(pool, "by_fond", lambda repo, fond: {})
    monkeypatch.setattr(C, "_duck_card", lambda *a: pytest.fail("мережа, коли копія знає справу"))
    got = C.check(CASE, network=True)
    assert got[0]["code"] == "pokazhchyk"
    assert "Волосское" in got[0]["text"] and "1866" in got[0]["text"]
    assert "зріз 01.09.2026" in got[0]["text"]


def test_a_case_missing_from_the_copy_goes_to_the_live_index(monkeypatch, tmp_path):
    """Справу могли внести після зрізу: «у копії немає» — не відповідь."""
    from nyshporka.share import pool

    monkeypatch.setenv("NYSH_DUCK_DB", str(_copy(tmp_path, [])))
    monkeypatch.setattr(pool, "by_fond", lambda repo, fond: {})
    asked: list[str] = []
    monkeypatch.setattr(C, "_duck_card", lambda *a: asked.append("-".join(a)) or None)
    assert C.check(CASE, network=True) == []
    assert asked == ["ДАДнО-193-1-201"]


def test_the_copy_is_not_read_outside_the_dry_run(monkeypatch, tmp_path):
    from nyshporka.share import pool

    monkeypatch.setenv("NYSH_DUCK_DB", str(_copy(tmp_path, [(1, 1, "201", "Волосское", 1866, 1866)])))
    monkeypatch.setattr(pool, "by_fond", lambda repo, fond: {})
    assert C.check(CASE, network=False) == []


def test_a_named_copy_that_is_gone_is_no_copy(monkeypatch, tmp_path):
    monkeypatch.setenv("NYSH_DUCK_DB", str(tmp_path / "nema.sqlite"))
    assert C._duck_local("ДАДнО", "193", "1", "201") is None
