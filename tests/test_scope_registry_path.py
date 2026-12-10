"""Справа, якої бібліотека не знає, — область пошуку бере теку з реєстру.

10.12.2026, обхід iasi1868: плівки FS, узяті в хмару (`fs get --to-cloud`), лягли в
реєстр за паспортом (`ANRM/211/12/film005613313`), а бібліотека їх не бере: шифра з
`film…` замість номера справи не розбирається. `resolve_case` давав порожній шлях,
прогін без ключа в меті не знаходився за ключем, і `text find --case` відповідав
«0 прогонів» при трьох прочитаних голосах. Мета пише ціль з'єднання (`T:/…`), реєстр —
`data/raw/…`: звіряти треба обидві форми.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from nyshporka.pagestore.store import CaseRef

KEY = "ANRM/211/12/film005613313"  # gitleaks:allow — ключ справи, не секрет


@pytest.fixture
def scope(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    from nyshporka.core import workspace as W

    W.use(W.Workspace(root=tmp_path / "ws", name="тест", origin="test"))
    from nyshporka import htr_store as S
    from nyshporka.cases import db as CDB
    from nyshporka.cases import resolve as R
    from nyshporka.pagestore import store as PS

    S._canon_case_key.cache_clear()
    monkeypatch.setattr(R, "overrides_path", lambda: tmp_path / "overrides.json")
    R.load_overrides.cache_clear()
    R._run_overrides.cache_clear()

    real = tmp_path / "archive" / "film-005613313"     # ціль з'єднання
    real.mkdir(parents=True)
    rel = "data/raw/anrm_211/film-005613313"            # шлях реєстру
    link = tmp_path / "base" / rel
    link.parent.mkdir(parents=True)
    runs = [{"name": f"film-005613313{v}", "case_key": "", "case_dir": str(real),
             "pages_done": 203} for v in ("", "-diak_v18")]
    runs.append({"name": "чужий", "case_key": "", "case_dir": str(tmp_path / "інша"),
                  "pages_done": 7})
    monkeypatch.setattr(S, "case_base", lambda: tmp_path / "base")
    monkeypatch.setattr(S, "list_cases", lambda: [dict(r) for r in runs])
    monkeypatch.setattr(S, "find_runs_for_case", lambda p, **_: [
        dict(r) for r in runs
        if os.path.normcase(os.path.abspath(r["case_dir"])) == os.path.normcase(
            os.path.abspath(p if Path(p).is_absolute() else tmp_path / "base" / p))])
    monkeypatch.setattr(S.os.path, "realpath",
                        lambda p, **_: str(real) if Path(p) == link else os.path.abspath(p))
    reg = {"rows": [{"key": KEY, "path": rel}]}
    monkeypatch.setattr(CDB, "query_rows",
                        lambda q="", limit=0, **_: [r for r in reg["rows"] if q in r["key"]])
    monkeypatch.setattr(PS, "resolve_case", lambda v, **_: CaseRef(
        key=KEY, repo="ANRM", fond="211", spr="film005613313", opys="12",
        shifra="ANRM 211-12-film005613313", path=""))
    yield S, reg
    S._canon_case_key.cache_clear()
    R.load_overrides.cache_clear()
    R._run_overrides.cache_clear()
    W.reset()


def test_case_unknown_to_library_takes_its_folder_from_the_registry(scope: Any) -> None:
    S, _ = scope
    sc = S.runs_for_scope("ANRM 211-12-film005613313")
    assert sc["kind"] == "case" and sc["key"] == KEY
    assert {r["name"] for r in sc["rows"]} == {"film-005613313", "film-005613313-diak_v18"}


def test_no_registry_row_stays_empty(scope: Any) -> None:
    """Реєстр справи не знає — область чесно порожня, шлях не вигадується."""
    S, reg = scope
    reg["rows"].clear()
    assert S.runs_for_scope("ANRM 211-12-film005613313")["rows"] == []
