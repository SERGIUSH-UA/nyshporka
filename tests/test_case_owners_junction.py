"""Облік власників крізь junction: архів `data/raw/<архів>` підключено зв'язком
на інший диск (на живому 5 323 з 16 909 тек індексу).

🔴 Рецензія 2, N1: журнал змінених тек писав справжній шлях, а досяжність теки
рахувалась від справжнього шляху відносно `data/raw`. Тека за junction після
`touch(folders=[…])` випадала з індексу, `verify_index` повертала її обходом,
і наступне питання знову викидало — без кінця.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest
from _cherha import drop_space, make_space


def _link(link: Path, target: Path) -> None:
    try:
        if sys.platform == "win32":
            import _winapi

            _winapi.CreateJunction(str(target), str(link))
        else:
            os.symlink(target, link, target_is_directory=True)
    except (OSError, AttributeError) as exc:
        pytest.skip(f"зв'язок теки тут не створюється: {exc}")


@pytest.fixture
def space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    make_space(ws, monkeypatch)
    from nyshporka.cases import owners

    owners.forget()
    yield ws
    owners.forget()
    drop_space()


def _side(d: Path, **kw: object) -> None:
    (d / "_source.json").write_text(json.dumps(kw, ensure_ascii=False), encoding="utf-8")


def _run(ws: Path, name: str, d: Path, names: list[str]) -> None:
    out = ws / "reports" / "htr" / name
    out.mkdir(parents=True)
    for n in names:
        (out / f"{Path(n).stem}.txt").write_text(f"{name} {n}\n", encoding="utf-8")
    (out / "_htr_meta.json").write_text(json.dumps({
        "case_dir": str(d), "model": "pysar_cyr_v31.pt", "done": True,
        "updated": "2026-12-01", "pages": {n: {"lines": 1} for n in names}}), encoding="utf-8")


@pytest.fixture
def linked(space: Path, tmp_path: Path) -> tuple[Path, Path]:
    """`data/raw/anrm_211` → `<tmp>/archive/anrm_211`: плівка й частина за зв'язком."""
    target = tmp_path / "archive" / "anrm_211"
    film = target / "film-005601612"
    part = target / "op3-spr-50"
    film.mkdir(parents=True)
    part.mkdir()
    for i in range(1, 5):
        (film / f"{i:04d}.jpg").write_bytes(b"x")
    for i in (1, 2):
        (part / f"{i:04d}.jpg").write_bytes(b"x")
    _side(film, dgs="005601612", shifra="ANRM 211-3-film005601612", split_into=["ANRM/211/3/50"])
    _side(part, dgs="005601612", shifra="ANRM 211-3-50",
          split_from={"dir": "data/raw/anrm_211/film-005601612",
                      "first": "0001.jpg", "last": "0002.jpg"})
    (space / "data" / "raw").mkdir(parents=True, exist_ok=True)
    link = space / "data" / "raw" / "anrm_211"
    _link(link, target)
    _run(space, "film-005601612", link / "film-005601612", [f"{i:04d}.jpg" for i in range(1, 5)])
    _run(space, "op3-spr-50", link / "op3-spr-50", ["0001.jpg", "0002.jpg"])
    return link / "film-005601612", link / "op3-spr-50"


def _fresh() -> None:
    from nyshporka import htr_store as S
    from nyshporka.cases import owners as OW

    S._RUNS_CACHE = None
    S._META_MEMO.clear()
    OW.forget()


def test_touch_teky_za_junction_ne_vykydaie_yii(space: Path, linked: tuple[Path, Path]) -> None:
    from nyshporka.cases import owners as OW

    film, part = linked
    OW.touch("тест")
    _fresh()
    assert OW.hidden("film-005601612") == {"0001", "0002"}
    n = len(OW.index().folders)
    for given in (part, Path(os.path.realpath(part))):      # лексичний і справжній шлях
        OW.touch("частина", folders=[given, film])
        _fresh()
        idx = OW.index()
        assert len(idx.folders) == n
        assert OW.folder_of(str(part), idx) is not None
        assert OW.hidden("film-005601612") == {"0001", "0002"}


def test_verify_index_za_junction_ne_zatsykliuietsia(space: Path,
                                                     linked: tuple[Path, Path]) -> None:
    from nyshporka.cases import owners as OW

    _film, part = linked
    OW.touch("тест")
    _fresh()
    OW.index()
    assert OW.verify_index() == []
    OW.touch("частина", folders=[part])
    _fresh()
    assert OW.folder_of(str(part), OW.index()) is not None   # журнал застосовано й збережено
    _fresh()
    assert OW.verify_index() == []          # журнал не загубив теку — звіряти нічого
    assert OW.verify_index() == []


def test_touch_teky_za_hlybokym_junction_ne_vykydaie_yii(space: Path, tmp_path: Path) -> None:
    """08.12: `data/raw/anrm/f205_films/<плівка>` — junction третього рівня (на T:).
    `touch` справжнім шляхом (так його дає індекс прогонів) викидав плівку з
    індексу до повного обходу: друга `--add-part` у пачці не бачила плівки."""
    from nyshporka.cases import owners as OW

    target = tmp_path / "archive" / "film-007785404"
    target.mkdir(parents=True)
    for i in range(1, 4):
        (target / f"{i:04d}.jpg").write_bytes(b"x")
    _side(target, dgs="007785404", shifra="ANRM 205-1-film007785404")
    films = space / "data" / "raw" / "anrm" / "f205_films"
    films.mkdir(parents=True)
    link = films / "film-007785404"
    _link(link, target)
    _run(space, "film-007785404", link, [f"{i:04d}.jpg" for i in range(1, 4)])
    OW.touch("тест")
    _fresh()
    n = len(OW.index().folders)
    assert OW.folder_of(str(link), OW.index()) is not None
    OW.touch("журнал", folders=[Path(os.path.realpath(link))])
    tail = OW.dirty_path().read_text(encoding="utf-8").splitlines()[-1]
    assert os.path.normcase(tail) == os.path.normcase(os.path.abspath(link))   # лексичний
    for given in (Path(os.path.realpath(link)), link, Path(os.path.realpath(link))):
        OW.touch("частина", folders=[given])
        OW.touch("частина ще раз", folders=[given])
        _fresh()
        idx = OW.index()
        assert len(idx.folders) == n
        assert OW.folder_of(str(given), idx) is not None
