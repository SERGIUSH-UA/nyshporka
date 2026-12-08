"""🎞 Плівки поруч з областю пошуку (08.12.2026).

Розділ Бранешт 1824 лежав на голові плівки 005598036 (кадри 1–395 — частина «-»
розбивки, без справи). `nysh text grep --case` по справах 211-1-32…38 і по серії
`ANRM 211-1` відповідав «не знайшлось», бо прогін плівки під ключ справи не йде
ніколи; без `--case` той самий рядок знаходився одразу. Так само Логофет ф.205,
прочитаний після розбивки плівки, лишився на плівці (1010 стор.), і пошук по
справі 205-1-4025 його не бачив. А `--case film-…` брав лише Писаря, без голосів.
"""
from __future__ import annotations

from typing import Any

import pytest

from nyshporka import htr_store as S
from nyshporka.cases import owners as OW
from nyshporka.search import film_rest as FR
from nyshporka.search import textops as T

FILM = "f:/raw/anrm_211/film-005598036"
CASE34 = "f:/raw/anrm_211/op1-spr-34"


def _rec(path: str, **kw: Any) -> dict[str, Any]:
    return {"path": path, "kind": kw.pop("kind", OW.KIND_FILM), **kw}


def _space(monkeypatch: pytest.MonkeyPatch, folders: dict[str, dict[str, Any]],
           rows: list[dict[str, Any]]) -> None:
    idx = OW.Index(folders=folders, aliases={}, reels={}, sig="t")
    monkeypatch.setattr(OW, "index", lambda **_: idx)
    monkeypatch.setattr(OW, "folder_of",
                        lambda cd, idx=None, base="": cd if cd in folders else None)
    monkeypatch.setattr(S, "list_cases", lambda **_: rows)
    monkeypatch.setattr(S, "case_base", lambda: "f:/raw")


def _film_space(monkeypatch: pytest.MonkeyPatch) -> None:
    folders = {
        FILM: _rec(FILM, reel="005598036", repo="ANRM", shifra="ANRM 211-_-film005598036",
                   split_into=["ANRM/211/1/34", "ANRM/211/1/35"]),
        CASE34: _rec(CASE34, kind=OW.KIND_CASE, split_from={"dir": FILM}),
    }
    rows = [
        {"name": "film-005598036", "case_dir": FILM, "pages_done": 346, "plivka": True},
        {"name": "film-005598036-diak_v12", "case_dir": FILM, "pages_done": 346},
        {"name": "film-005598036-logofet_ro_v11", "case_dir": FILM, "pages_done": 1010},
        {"name": "anrm_211-op1-spr-34", "case_dir": CASE34, "pages_done": 634,
         "case_canon": "ANRM/211/1/34"},
    ]
    _space(monkeypatch, folders, rows)


def _scope(*keys: str, rows: tuple[str, ...] = ("anrm_211-op1-spr-34",),
           **extra: Any) -> dict[str, Any]:
    return {"rows": [{"name": n} for n in rows], "kind": "cases", "key": "",
            "keys": list(keys), "parts": [{"kind": "case"}], **extra}


def test_film_of_a_scope_case_is_named_with_its_voices(monkeypatch: pytest.MonkeyPatch) -> None:
    _film_space(monkeypatch)
    got = FR.film_rest(_scope("ANRM/211/1/34", "ANRM/211/1/33"))
    assert len(got) == 1
    one = got[0]
    assert {r["name"] for r in one["runs"]} == {
        "film-005598036", "film-005598036-diak_v12", "film-005598036-logofet_ro_v11"}
    # голос, читаний після розбивки, — найповніший прогін плівки, і саме він знаменник
    assert one["pages"] == 1010
    assert "ANRM/211/1/34" in one["why"]


def test_single_case_scope_names_the_film_too(monkeypatch: pytest.MonkeyPatch) -> None:
    _film_space(monkeypatch)
    sc = {"rows": [{"name": "anrm_211-op1-spr-34"}], "kind": "case",
          "key": "ANRM/211/1/34", "shifra": "ANRM 211-1-34"}
    assert [x["film"] for x in FR.film_rest(sc)] == ["005598036"]


def test_unrelated_film_and_whole_space_stay_silent(monkeypatch: pytest.MonkeyPatch) -> None:
    _film_space(monkeypatch)
    assert FR.film_rest(_scope("ANRM/211/1/20", rows=())) == []
    assert FR.film_rest({"rows": [], "kind": "all", "key": ""}) == []
    assert FR.film_rest({"rows": [{"name": "film-005598036"}], "kind": "run",
                         "key": ""}) == []


def test_runs_already_in_scope_are_not_named(monkeypatch: pytest.MonkeyPatch) -> None:
    _film_space(monkeypatch)
    sc = _scope("ANRM/211/1/34", rows=("anrm_211-op1-spr-34", "film-005598036",
                                       "film-005598036-diak_v12",
                                       "film-005598036-logofet_ro_v11"))
    assert FR.film_rest(sc) == []


def test_unsplit_film_found_by_fs_catalog_group(monkeypatch: pytest.MonkeyPatch) -> None:
    film = "f:/raw/anrm_211/film-005598033"
    _space(monkeypatch,
           {film: _rec(film, kind=OW.KIND_REELCASE, reel="005598033", repo="ANRM",
                       shifra="ANRM 211-_-film005598033",
                       catalog=[{"ref": "211-1-29", "first": 1, "last": 342},
                                {"ref": "211-1-30", "first": 343, "last": 1075}])},
           [{"name": "film-005598033", "case_dir": film, "pages_done": 1192}])
    got = FR.film_rest(_scope("ANRM/211/1/30", rows=()))
    assert [x["pages"] for x in got] == [1192]
    assert "ANRM/211/1/30" in got[0]["why"]


def test_series_names_films_of_the_series_and_unknown_opys_of_the_fond(
        monkeypatch: pytest.MonkeyPatch) -> None:
    a, b, c = "f:/raw/x/film-a", "f:/raw/x/film-b", "f:/raw/x/film-c"
    _space(monkeypatch,
           {a: _rec(a, reel="1", repo="ANRM", split_into=["ANRM/211/1/40"]),
            b: _rec(b, reel="2", shifra="ANRM 211-_-film2"),
            c: _rec(c, reel="3", shifra="ANRM 88-_-film3")},
           [{"name": n, "case_dir": d, "pages_done": 5}
            for n, d in (("film-a", a), ("film-b", b), ("film-c", c))])
    sc = _scope("ANRM/211/1/5", rows=(), series={"listed": 3})
    got = {x["runs"][0]["name"]: x["why"] for x in FR.film_rest(sc)}
    assert set(got) == {"film-a", "film-b"}
    assert "опис невідомий" in got["film-b"]
    # перелік справ (не серія) плівок фонду з невідомим описом не тягне
    assert {x["runs"][0]["name"] for x in FR.film_rest(_scope("ANRM/211/1/5", rows=()))} == set()


def test_note_names_pages_runs_and_the_way_out() -> None:
    rest = [{"dir": FILM, "film": "005598036", "why": "несе справи області: ANRM/211/1/34",
             "pages": 346, "runs": [{"name": "film-005598036", "pages": 346},
                                    {"name": "film-005598036-diak_v12", "pages": 346}]}]
    text = FR.note(rest)
    assert "346 стор." in text and "film-005598036 (" in text and "прогонів плівки 1" in text
    assert "--case <прогін плівки>" in text
    # названо найповніший прогін, а не найкоротше ім'я (ф.205: Писар 15, Логофет 1010)
    f205 = [{"dir": "d", "film": "007785400", "why": "w", "pages": 1010,
             "runs": [{"name": "spr3610", "pages": 15},
                      {"name": "spr3610-logofet_ro_v11", "pages": 1010}]}]
    assert "spr3610-logofet_ro_v11 (1010 стор." in FR.note(f205)
    assert FR.note([]) == ""


def test_find_puts_film_rest_into_the_ledger(monkeypatch: pytest.MonkeyPatch) -> None:
    rest = [{"dir": FILM, "film": "x", "why": "w", "pages": 3, "runs": [{"name": "f", "pages": 3}]}]
    monkeypatch.setattr(S, "runs_for_scope", lambda s: _scope("ANRM/211/1/34"))
    monkeypatch.setattr(T, "_find_dispatch", lambda *a, **k: {
        "hits": [], "total": 0, "ledger": {"channels": []}})
    monkeypatch.setattr(FR, "film_rest", lambda sc: rest)
    got = T.find("Ковальський", "ANRM/211/1/34")
    assert got["ledger"]["film_rest"] == rest


def test_text_find_warns_about_film_rest(monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka.ops_text import TextFindArgs, text_find

    rest = [{"dir": FILM, "film": "x", "why": "w", "pages": 346,
             "runs": [{"name": "film-005598036", "pages": 346}]}]
    monkeypatch.setattr(T, "find", lambda *a, **k: {
        "case_key": "", "hits": [], "total": 0, "matches": {}, "anchor": {}, "record": {},
        "notebook": {}, "ledger": {"channels": [], "runs": 1, "pages_scoped": 1,
                                   "frames": None, "decoded": None, "film_rest": rest}})
    env = text_find(TextFindArgs(q="Ковальський", case="ANRM/211/1/34"))
    w = [x for x in env.warnings if x.code == "film_rest"]
    assert w and "film-005598036" in w[0].text


def test_grep_by_film_run_takes_its_voices_and_warns(monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka.ops_text import TextGrepArgs, text_grep
    from nyshporka.search import store as ST

    asked: list[list[str]] = []
    names = ["film-005598036", "film-005598036-diak_v12", "film-005598036-logofet_ro_v11"]

    def grep(pattern: str, runs: list[str], **_: Any) -> dict[str, Any]:
        asked.append(list(runs))
        return {"hits": [], "total": 0, "total_at_least": 0, "returned": 0, "more": False,
                "next_offset": None, "next_cursor": None, "interrupted": False,
                "runs": len(runs), "runs_asked": len(runs), "unindexed": 0, "pages": 0,
                "pages_scanned": 0, "prefiltered": True, "literals": [],
                "stopped_early": False, "runs_scanned": len(runs), "stopped_at": None}

    rest = [{"dir": FILM, "film": "x", "why": "w", "pages": 3, "runs": [{"name": "f", "pages": 3}]}]
    monkeypatch.setattr(ST, "exists", lambda: True)
    monkeypatch.setattr(ST, "grep", grep)
    monkeypatch.setattr(T, "scope_runs", lambda s: {
        "rows": [{"name": n} for n in names], "kind": "run", "key": "", "shifra": ""})
    monkeypatch.setattr(FR, "film_rest", lambda sc: rest)
    monkeypatch.setattr(S, "list_cases", lambda **_: [])
    env = text_grep(TextGrepArgs(pattern="Бранищ", case="film-005598036"))
    assert asked == [names]
    assert [x.code for x in env.warnings if x.code == "film_rest"] == ["film_rest"]
