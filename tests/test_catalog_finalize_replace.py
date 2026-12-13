"""Пак каталогу кладеться заміною поверх старого (рецензія 13.12.2026, B12).

Доти `finalize` видаляв старий пак і лише тоді перейменовував новий: збій заміни
лишав каталог без пака зовсім, а на Windows `unlink` відкритої бази падав.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest


def test_zbii_zaminy_lyshaie_staryi_pak(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka.catalog import build as B
    from nyshporka.utils import atomic

    out = tmp_path / "geog.sqlite"
    out.write_bytes(b"old pack")
    con, tmp = B._open_fresh(out, "geog")

    def locked(*_a, **_k):
        raise PermissionError("пак читає пошук")

    monkeypatch.setattr(os, "replace", locked)
    monkeypatch.setattr(Path, "replace", locked)
    monkeypatch.setattr(atomic, "_REPLACE_PAUSE", 0)
    with pytest.raises(PermissionError, match="закрийте") as exc:
        B.finalize(con, tmp, out, domain="geog", pack_id="t", taken="2026-12-13",
                   source="тест", built_from="x", rows=0)
    assert out.read_bytes() == b"old pack"
    # Повторна рецензія 13.12.2026: зібраний пак не видаляється, відмова його називає.
    assert tmp.is_file() and str(tmp) in str(exc.value)


def test_novyi_pak_stae_na_mistse_staroho(tmp_path: Path) -> None:
    import sqlite3

    from nyshporka.catalog import build as B

    out = tmp_path / "geog.sqlite"
    out.write_bytes(b"old pack")
    con, tmp = B._open_fresh(out, "geog")
    got = B.finalize(con, tmp, out, domain="geog", pack_id="t", taken="2026-12-13",
                     source="тест", built_from="x", rows=0)
    assert got["path"] == str(out) and not tmp.exists()
    c = sqlite3.connect(out)
    try:
        assert dict(c.execute("SELECT k, v FROM meta"))["pack_id"] == "t"
    finally:
        c.close()
