"""`--case <плівка>` після розкладки бачить текст частин (08.12.2026).

Розкладка переносить прогони плівки в прогони справ, і пошук за ключем плівки
відповідав «0 прогонів» (`ANRM/211/19/film005610744`, справи 211-19-42/43).
Зв'язок записаний з обох боків — `split_into` плівки і `split_from.dir` частини —
тож область плівки бере прогони частин. Справа, склеєна з іншої теки, не йде:
її кадри з тими самими номерами — чужа плівка.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from nyshporka.pagestore.store import CaseRef

FILM_KEY = "ANRM/211/19/film005610744"


def _side(d: Path, data: dict[str, Any]) -> None:
    d.mkdir(parents=True, exist_ok=True)
    (d / "_source.json").write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    from nyshporka.core import workspace as W

    W.use(W.Workspace(root=tmp_path / "ws", name="тест", origin="test"))
    from nyshporka import htr_store as S
    from nyshporka.cases import owners as OW
    from nyshporka.cases import resolve as R
    from nyshporka.pagestore import store as PS

    S._canon_case_key.cache_clear()
    monkeypatch.setattr(R, "overrides_path", lambda: tmp_path / "overrides.json")
    R.load_overrides.cache_clear()
    R._run_overrides.cache_clear()
    monkeypatch.setattr(S, "case_base", lambda: tmp_path)

    film = tmp_path / "raw/anrm_211/film-005610744"
    _side(film, {"dgs": "005610744", "shifra": "ANRM 211-19-film005610744",
                 "split_into": ["ANRM/211/19/42", "ANRM/211/19/43", "ANRM/211/19/44"]})
    _side(tmp_path / "raw/anrm_211/op19-spr-42",
          {"split_from": {"dir": "raw/anrm_211/film-005610744"}})
    _side(tmp_path / "raw/anrm_211/op19-spr-43",
          {"split_from": {"dir": "raw/anrm_211/film-005610744"}})
    # справа 44 склеєна з іншої плівки — у область цієї плівки не йде
    _side(tmp_path / "raw/anrm_211/op19-spr-44",
          {"join_from": [{"dir": "raw/anrm_211/film-005610745"}]})
    rows = [
        {"name": "op19-spr-42", "case_dir": "raw/anrm_211/op19-spr-42",
         "case_key": "ANRM/211/19/42", "pages_done": 640},
        {"name": "op19-spr-42-diak_v16", "case_dir": "raw/anrm_211/op19-spr-42",
         "case_key": "ANRM/211/19/42", "pages_done": 640},
        {"name": "op19-spr-43", "case_dir": "raw/anrm_211/op19-spr-43",
         "case_key": "ANRM/211/19/43", "pages_done": 300},
        {"name": "op19-spr-44", "case_dir": "raw/anrm_211/op19-spr-44",
         "case_key": "ANRM/211/19/44", "pages_done": 200},
        # власний прогін плівки — кадри поза справами
        {"name": "film-005610744", "case_dir": "raw/anrm_211/film-005610744", "pages_done": 1},
        {"name": "op19-spr-41", "case_dir": "raw/anrm_211/op19-spr-41",
         "case_key": "ANRM/211/19/41", "pages_done": 900},
    ]
    monkeypatch.setattr(S, "list_cases", lambda **_: [dict(r) for r in rows])
    monkeypatch.setattr(S, "find_runs_for_case", lambda p, **_: [])
    idx = OW.Index(folders={str(film): {"path": str(film), "reel": "DGS:005610744",
                                        "shifra": "ANRM 211-19-film005610744",
                                        "split_into": ["ANRM/211/19/42"], "kind": "film"}},
                   aliases={}, reels={}, sig="t")
    monkeypatch.setattr(OW, "index", lambda **_: idx)

    def _resolve(v: str, *, claim: bool = True) -> CaseRef:
        if v == FILM_KEY:
            # бібліотека розкладену плівку справою не тримає — шляху немає
            return CaseRef(key=FILM_KEY, repo="ANRM", fond="211", spr="film005610744",
                           opys="19", shifra="ANRM 211-19-film005610744", path="")
        raise ValueError(f"не розпізнав {v}")

    monkeypatch.setattr(PS, "resolve_case", _resolve)
    yield S
    S._canon_case_key.cache_clear()
    R.load_overrides.cache_clear()
    R._run_overrides.cache_clear()
    W.reset()


def test_split_film_scope_takes_its_parts(space: Any) -> None:
    sc = space.runs_for_scope(FILM_KEY)
    assert sc["kind"] == "case" and sc["key"] == FILM_KEY
    assert {r["name"] for r in sc["rows"]} == {
        "op19-spr-42", "op19-spr-42-diak_v16", "op19-spr-43", "film-005610744"}
    assert [p["key"] for p in sc["film_parts"]] == ["ANRM/211/19/42", "ANRM/211/19/43"]
    # склейка з чужої теки — названа, але не взята
    assert [p["key"] for p in sc["film_parts_skipped"]] == ["ANRM/211/19/44"]
