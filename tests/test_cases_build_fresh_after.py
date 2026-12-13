"""Щойно зібраний реєстр свіжий: збірка не червоніє від власних записів.

Рецензія 13.12.2026, B6: свіжість тепер звіряє джерела зі знімком, знятим ДО
збору. Якщо збірка сама щось пише в джерела після знімка (каталог справ, облік,
мета прогонів), реєстр став би вічно червоним, а таких воріт ніхто не читає.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from _cherha import drop_space, frames, make_space, write_run


@pytest.fixture
def space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    make_space(tmp_path, monkeypatch)
    yield tmp_path
    drop_space()


def test_rebuild_then_staleness_is_fresh(space: Path) -> None:
    from nyshporka.cases import db
    from nyshporka.cases import register as REG
    from nyshporka.pagestore import store as PS
    from nyshporka.pagestore.models import PageNote

    d = frames(space, "dahmo_315/spr-8433", 4)
    REG.describe(d, shifra="ДАХмО 315-1-8433")
    write_run(space / "reports" / "htr" / "spr-8433", d, key="DAHMO/315/1/8433", pages=3)
    db.rebuild(rescan=True)
    PS.annotate_pages(PS.resolve_case("ДАХмО 315-1-8433"),
                      [PageNote(scan="0001.jpg", page_type="birth", surnames=["Петров"])])
    db.rebuild(rescan=True)
    st = db.staleness()
    assert st["stale"] is False, st["reasons"]
    # і другий раз поспіль — та сама відповідь
    db.rebuild(rescan=True)
    assert db.staleness()["stale"] is False
