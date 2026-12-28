"""Голоси прогону: корінь на десятки тисяч тек не обходиться на кожну справу."""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from nyshporka.cloud import verify


def _davno(p: Path) -> None:
    """Тека, яку давно не чіпали: свіжій кеш навмисно не вірить."""
    t = time.time() - 60
    os.utime(p, (t, t))


def test_golosy_z_kesha_i_novyi_holos_vydno(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for n in ("spr-1", "spr-1-diak", "spr-2-diak"):
        (tmp_path / n).mkdir()
    (tmp_path / "spr-1-nota.txt").write_text("x", encoding="utf-8")
    _davno(tmp_path)
    obkhodiv: list[str] = []
    spravzhnii = os.scandir

    def _lichyty(p: str | Path) -> object:
        obkhodiv.append(str(p))
        return spravzhnii(p)

    monkeypatch.setattr(verify.os, "scandir", _lichyty)
    assert [d.name for d in verify.voice_dirs(tmp_path / "spr-1")] == ["spr-1-diak"]
    assert [d.name for d in verify.voice_dirs(tmp_path / "spr-2")] == ["spr-2-diak"]
    assert len(obkhodiv) == 1            # друга справа — з уже прочитаних імен

    (tmp_path / "spr-1-skryba").mkdir()  # тека змінилась — кеш не чинний
    assert [d.name for d in verify.voice_dirs(tmp_path / "spr-1")] == ["spr-1-diak", "spr-1-skryba"]


def test_koreni_nema(tmp_path: Path) -> None:
    assert verify.voice_dirs(tmp_path / "nema" / "spr-1") == ()
