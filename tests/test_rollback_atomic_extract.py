"""Відкат із архіву не псує файл, який мав повернути (рецензія 13.12.2026, B9).

Розпаковка йшла просто в ціль (`dst.open("wb")` + копіювання): обрив посеред
читання члена архіву лишав файл обрізаним — порожнім там, де до відкату лежала
ціла (хай і пізніша) версія.
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest
from _cherha import drop_space, make_space


@pytest.fixture
def space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    make_space(tmp_path, monkeypatch)
    yield tmp_path
    drop_space()


def _broken_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(self, *a, **kw):
        raise OSError("диск відпав посеред читання архіву")

    monkeypatch.setattr(zipfile.ZipExtFile, "read", boom)
    monkeypatch.setattr(zipfile.ZipExtFile, "read1", boom)
    monkeypatch.setattr(zipfile.ZipExtFile, "readinto", boom, raising=False)


def _home(root: Path, sub: Path) -> Path:
    home = root / sub / "20261213-120000"
    home.mkdir(parents=True)
    with zipfile.ZipFile(home / "backup.zip", "w") as z:
        z.writestr("data/pages/TEST/1-1-1.json", '{"pages": {"0001.jpg": {}}}')
    return home


def test_split_views_rollback_obryv_ne_obrizaie_fail(space: Path,
                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka.pagestore import split_views as SV

    home = _home(space, SV.SPLIT_DIR)
    (home / "journal.json").write_text(json.dumps({"done": False}), encoding="utf-8")
    f = space / "data" / "pages" / "TEST" / "1-1-1.json"
    f.parent.mkdir(parents=True)
    f.write_text('{"pages": {"0001.jpg": {}, "0002.jpg": {}}}', encoding="utf-8")
    _broken_reads(monkeypatch)
    with pytest.raises(OSError):
        SV.rollback(force=True)
    assert json.loads(f.read_text(encoding="utf-8"))["pages"], "файл цілий, не обрізаний"


def test_rekey_rollback_obryv_ne_obrizaie_fail(space: Path,
                                              monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka.cases import rekey as RK

    home = _home(space, RK.REKEY_DIR)
    (home / "journal.json").write_text(json.dumps({"created": [], "kept": []}),
                                       encoding="utf-8")
    f = space / "data" / "pages" / "TEST" / "1-1-1.json"
    f.parent.mkdir(parents=True)
    f.write_text('{"pages": {"0001.jpg": {}, "0002.jpg": {}}}', encoding="utf-8")
    _broken_reads(monkeypatch)
    with pytest.raises(OSError):
        RK.rollback(force=True)
    assert json.loads(f.read_text(encoding="utf-8"))["pages"], "файл цілий, не обрізаний"
