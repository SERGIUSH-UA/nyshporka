"""Перелік прогонів для реєстру: корінь `reports/htr` — одним переліком, у теки прогонів не заглядати.

10.12.2026: `glob("*/_htr_meta.json")` на Windows перелічував увесь вміст кожної з 51 тис. тек
прогонів (~16 млн записів, ~19 хв на збірку). Перелік кореня й пряме відкриття мети — ~2.6 хв.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from nyshporka.cases import collect as C


def _run(root: Path, name: str, meta: object | None, txt: int = 3) -> Path:
    d = root / name
    (d / "out").mkdir(parents=True)
    for i in range(txt):
        (d / f"{i:04d}.txt").write_text("x", encoding="utf-8")
    if meta is not None:
        (d / "_htr_meta.json").write_text(
            meta if isinstance(meta, str) else json.dumps(meta), encoding="utf-8")
    return d


def test_runs_listed_without_scanning_run_dirs(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "htr"
    _run(root, "b-run", {"pages": {}})
    _run(root, "a-run", {"pages": {}})
    _run(root, "no-meta", None)                        # тека без мети — не прогін
    _run(root, "old", {"pages": {}, "superseded": True})
    _run(root, "broken", "{не json")
    (root / "stray.txt").write_text("x", encoding="utf-8")   # файл у корені — не тека
    monkeypatch.setattr(C, "htr_root", lambda: root)
    scanned: list[str] = []
    real = os.scandir

    def spy(p):
        scanned.append(os.fspath(p))
        return real(p)

    monkeypatch.setattr(C.os, "scandir", spy)
    bad: list = []
    got = [n for n, _m in C._iter_htr_runs(bad)]
    assert got == ["a-run", "b-run"]                  # порядок — як у відсортованого glob
    mine = [Path(p) for p in scanned if Path(p).is_relative_to(root)]   # чужі шари (плівки) — не наша справа
    assert mine == [root]                             # жодна тека прогону не перелічувалась
    assert [Path(b["path"]).parent.name for b in bad] == ["broken"]


def test_missing_root_yields_nothing(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(C, "htr_root", lambda: tmp_path / "nope")
    assert list(C._iter_htr_runs([])) == []
