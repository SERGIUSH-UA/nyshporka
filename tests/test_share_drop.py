"""Зняти прийняте з Супряги (`share drop`, відгук порталу №41).

Головне твердження: знімається лише чуже. Власний прогін тієї самої справи
лишається на місці, а справа зникає з обліку прийнятого (журнал, Бібліотека).
"""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from _share import make_run, manifest_for

from nyshporka.share import accept, bundle, journal


@pytest.fixture
def space(tmp_path: Path):
    from nyshporka.core import workspace as W

    W.use(W.Workspace(root=tmp_path / "ws", name="тест", origin="test"))
    yield tmp_path / "ws"
    W.reset()


def _take(space: Path, tmp_path: Path) -> dict:
    src = tmp_path / "donor" / "reports" / "htr"
    dirs = [make_run(src, "spr-8433"),
            make_run(src, "spr-8433-diak_v4", model="diak_cyr_v4.mlmodel")]
    m = manifest_for([bundle.voice_of(d) for d in dirs])
    pack = tmp_path / "pack.nyshtext"
    bundle.write(pack, m, dirs, frames=[{"n": 1, "name": "0001.jpg"}])
    shutil.rmtree(tmp_path / "donor")
    return accept.accept(str(pack))


def _reset() -> None:
    from nyshporka import htr_store as S

    S._RUNS_CACHE = None
    S._CACHE.clear()
    S._CASE_DIR_MEMO.clear()


def test_drop_previews_then_removes_only_foreign_runs(space: Path, tmp_path: Path) -> None:
    from nyshporka import ops as O

    got = _take(space, tmp_path)
    assert sorted(got["runs"]) == ["spr-8433", "spr-8433-diak_v4"]
    own = make_run(space / "reports" / "htr", "moie-8433",
                   model="pysar_cyr_v31.pt")
    _reset()
    assert own.is_dir()

    env = O.call("share.drop", {"target": "DAHMO/315/1/8433"})
    assert env.ok, env
    assert env.data["dropped"] is False
    assert env.data["runs"] == ["spr-8433", "spr-8433-diak_v4"]
    assert env.data["own_kept"] == ["moie-8433"]
    assert (space / "reports" / "htr" / "spr-8433").is_dir(), "перегляд нічого не чіпає"

    env = O.call("share.drop", {"target": "spr-8433-diak_v4", "confirm": True})
    assert env.ok, env
    assert env.data["dropped"] is True
    assert not (space / "reports" / "htr" / "spr-8433").exists()
    assert not (space / "reports" / "htr" / "spr-8433-diak_v4").exists()
    assert own.is_dir(), "власний прогін лишається"
    assert journal.live_imports() == []
    assert journal.stats()["imported"]["cases"] == 0
    assert got["proof"] and Path(got["proof"]).is_file(), "доказ типово лишається"


def test_drop_with_inbox_removes_the_proof(space: Path, tmp_path: Path) -> None:
    from nyshporka import ops as O

    got = _take(space, tmp_path)
    _reset()
    env = O.call("share.drop", {"target": "DAHMO/315/1/8433", "confirm": True,
                                "drop_inbox": True})
    assert env.ok, env
    assert not Path(got["proof"]).exists()


def test_reimport_after_drop_counts_again(space: Path, tmp_path: Path) -> None:
    from nyshporka import ops as O

    _take(space, tmp_path)
    _reset()
    assert O.call("share.drop", {"target": "DAHMO/315/1/8433", "confirm": True}).ok
    _reset()
    _take(space, tmp_path)
    assert len(journal.live_imports()) == 1


def test_nothing_foreign_is_an_error(space: Path) -> None:
    from nyshporka import ops as O

    make_run(space / "reports" / "htr", "moie-8433")
    _reset()
    env = O.call("share.drop", {"target": "DAHMO/315/1/8433", "confirm": True})
    assert not env.ok
    assert (space / "reports" / "htr" / "moie-8433").is_dir()
