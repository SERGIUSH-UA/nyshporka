"""`nysh text rename-run`: тека, голоси тієї самої справи, прив'язка, стор (відгук №26)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from _share import make_run

from nyshporka import ops as O
from nyshporka.htr import rename as RN


@pytest.fixture
def space(tmp_path: Path) -> Any:
    from nyshporka.core import workspace as W

    W.use(W.Workspace(root=tmp_path / "ws", name="тест", origin="test"))
    yield tmp_path / "ws"
    W.reset()


def _root(space: Path) -> Path:
    d = space / "reports" / "htr"
    d.mkdir(parents=True, exist_ok=True)
    return d


def test_teka_i_holosy_tiiei_samoi_spravy(space: Path) -> None:
    root = _root(space)
    make_run(root, "op1-spr-5", case_key="DAZPO/246/1/5")
    make_run(root, "op1-spr-5-diak", case_key="DAZPO/246/1/5")
    chuzhyi = make_run(root, "op1-spr-5-12", case_key="DATO/318/1/5")

    env = O.call("text.rename_run", {"old": "op1-spr-5", "new": "dazpo-op1-spr-5"})

    assert env.ok, env.errors
    assert (root / "dazpo-op1-spr-5").is_dir() and (root / "dazpo-op1-spr-5-diak").is_dir()
    assert not (root / "op1-spr-5").exists() and not (root / "op1-spr-5-diak").exists()
    assert chuzhyi.is_dir(), "прогін іншої справи з тим самим префіксом не чіпається"


def test_dry_run_nichoho_ne_rukhaie(space: Path) -> None:
    root = _root(space)
    make_run(root, "op1-spr-5", case_key="DAZPO/246/1/5")
    env = O.call("text.rename_run", {"old": "op1-spr-5", "new": "x-op1-spr-5", "dry_run": True})
    assert env.ok and env.data["pairs"] == [{"from": "op1-spr-5", "to": "x-op1-spr-5"}]
    assert (root / "op1-spr-5").is_dir() and not (root / "x-op1-spr-5").exists()


def test_zainiate_imia_vidmova(space: Path) -> None:
    root = _root(space)
    make_run(root, "a", case_key="DAZPO/246/1/5")
    make_run(root, "b", case_key="DATO/318/1/5")
    env = O.call("text.rename_run", {"old": "a", "new": "b"})
    assert not env.ok
    assert (root / "a").is_dir()


def test_pryviazka_overrides_pereizhdzhaie(space: Path) -> None:
    from nyshporka.cases import resolve as R

    root = _root(space)
    make_run(root, "op1-spr-5", case_key="")
    p = R.overrides_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"runs": {"op1-spr-5": {"key": "DAZPO/246/1/5", "why": "т"}}}),
                 encoding="utf-8")
    R.load_overrides.cache_clear()
    R._run_overrides.cache_clear()

    got = RN.rename("op1-spr-5", "dazpo-op1-spr-5", reindex=False)

    assert got["binds"] == ["op1-spr-5"]
    runs = json.loads(p.read_text(encoding="utf-8"))["runs"]
    assert "dazpo-op1-spr-5" in runs and "op1-spr-5" not in runs
