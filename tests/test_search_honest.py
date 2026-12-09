"""🔎 Пошук, що не мовчить (07.12.2026).

Пошук роду по прочитаному за тиждень (767 справ) зірвався п'ять разів поспіль,
і щоразу мовчки:

* швидкий індекс відмовив через пам'ять, а пошук сам пішов свіпом на 30 хв;
* перелік справ ішов справа за справою всіма каналами — 9 хв на 55 справ;
* видача обрізалась на 5000 (CLI) і 500 (`nysh search`);
* шифри цілих плівок розпізнавались справами з нулем прогонів — і випадали;
* прохід по переліку не лишав сліду, тож `coverage` показував справи не шуканими,
  а з кореня Майстерні «не шуканими» були взагалі всі.
"""
from __future__ import annotations

from typing import Any

import pytest

from nyshporka import htr_store as S
from nyshporka.search import narrow as NR
from nyshporka.search import store as ST
from nyshporka.search import textops as T


def _ledger_res(**extra: Any) -> dict[str, Any]:
    return {"case_key": "", "hits": [], "total": 0, "matches": {}, "anchor": {},
            "record": {}, "notebook": {},
            "ledger": {"channels": [], "runs": 1, "pages_scoped": 1, "frames": None,
                       "decoded": None, **extra}}


def _cases(*keys: str, empty: tuple[str, ...] = ()) -> dict[str, Any]:
    return {"rows": [{"name": f"run-{i}", "case_canon": k} for i, k in enumerate(keys)],
            "kind": "cases", "key": "", "shifra": "; ".join(keys), "keys": list(keys),
            "empty_parts": list(empty)}


# ── перелік справ: довгий — одним проходом, короткий — справа за справою ───────

def test_long_case_list_is_one_pass_not_case_by_case(monkeypatch: pytest.MonkeyPatch) -> None:
    keys = [f"ANRM/211/5/{i}" for i in range(5)]
    calls: list[dict[str, Any]] = []

    def one(q: str, k: str = "", **kw: Any) -> dict[str, Any]:
        calls.append({"scope": k, **kw})
        return _ledger_res()

    monkeypatch.setattr(S, "runs_for_scope", lambda s: _cases(*keys))
    monkeypatch.setattr(NR, "_library", lambda: {})
    monkeypatch.setattr(S, "_bound_of_listing", lambda: {})
    monkeypatch.setattr(T, "_find_one", one)
    monkeypatch.setattr(T, "_find_many", lambda *a, **k: pytest.fail("справа за справою"))
    monkeypatch.setattr(NR, "SERIES_MAX", 2)
    got = T.find("Ковальський", keys)
    assert len(calls) == 1 and calls[0]["narrow"] == NR.Narrow()
    assert calls[0]["scope_list"] == keys
    assert got["ledger"]["narrow"]["one_pass"] is True


def test_short_case_list_still_gets_every_channel(monkeypatch: pytest.MonkeyPatch) -> None:
    keys = ["ANRM/211/5/1", "ANRM/211/5/2"]
    many: list[list[str]] = []

    def fake_many(q: str, sc: dict[str, Any], **_: Any) -> dict[str, Any]:
        many.append(list(sc["keys"]))
        return _ledger_res()

    monkeypatch.setattr(S, "runs_for_scope", lambda s: _cases(*keys))
    monkeypatch.setattr(T, "_find_many", fake_many)
    monkeypatch.setattr(NR, "SERIES_MAX", 60)
    T.find("Ковальський", keys)
    assert many == [keys]


# ── названа справа без прогонів — уголос ───────────────────────────────────────

def test_union_names_cases_without_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    real = S.runs_for_scope

    def one(w: Any) -> dict[str, Any]:
        if isinstance(w, list):
            return real(w)
        rows = [] if "film" in w else [{"name": w, "case_canon": w}]
        return {"rows": rows, "kind": "case", "key": w, "shifra": w}

    monkeypatch.setattr(S, "runs_for_scope", one)
    got = S._union_scope(["ANRM/211/5/1", "ANRM 211-3-film005601712"])
    assert got["empty_parts"] == ["ANRM 211-3-film005601712"]


def test_find_puts_empty_cases_into_the_ledger(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(S, "runs_for_scope",
                        lambda s: _cases("ANRM/211/5/1", empty=("ANRM 211-3-film1",)))
    monkeypatch.setattr(T, "_find_dispatch", lambda *a, **k: _ledger_res())
    got = T.find("Ковальський", ["ANRM/211/5/1", "ANRM 211-3-film1"])
    assert got["ledger"]["empty_parts"] == ["ANRM 211-3-film1"]


def test_text_find_warns_about_cases_without_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka.ops_text import TextFindArgs, text_find

    monkeypatch.setattr(T, "find", lambda *a, **k: _ledger_res(empty_parts=["ANRM 211-3-film1"]))
    env = text_find(TextFindArgs(q="Ковальський", case=["A/1/1/1", "ANRM 211-3-film1"]))
    w = [x for x in env.warnings if x.code == "case_no_runs"]
    assert w and "ANRM 211-3-film1" in w[0].text


# ── слід: перелік прочесано каналом прізвища — запис у кожну справу ────────────

def test_case_list_leaves_a_trace_in_every_case(monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka.search import trace as TRACE

    noted: dict[str, dict[str, Any]] = {}
    monkeypatch.setattr(TRACE, "note", lambda k, **kw: noted.__setitem__(k, kw))
    sc = {"kind": "cases", "keys": ["A/1/1/1", "A/1/1/2"],
          "rows": [{"name": "r1", "case_canon": "A/1/1/1", "engine_ids": ["pysar"],
                    "pages_done": 10},
                   {"name": "r2", "case_canon": "A/1/1/2", "engine_ids": ["diak"],
                    "pages_done": 5}]}
    S._trace_cases(sc, [{"name": "r1"}, {"name": "r1"}], q="Ковальський", thresh=78)
    assert set(noted) == {"A/1/1/1", "A/1/1/2"}
    assert noted["A/1/1/1"]["hits"] == 2 and noted["A/1/1/2"]["hits"] == 0
    assert noted["A/1/1/2"]["channels"] == ["surname"]


# ── відмова швидкого індексу — повертається з причиною ─────────────────────────

def test_text_find_returns_with_the_reason_instead_of_a_silent_sweep(
        monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka.ops_text import TextFindArgs, text_find

    seen: list[bool] = []

    def refuse(*_a: Any, **_k: Any) -> dict[str, Any]:
        seen.append(ST.slow_allowed())
        if not ST.slow_allowed():
            raise ST.SlowRefused("швидкому індексу бракує пам'яті … `--sweep`",
                                 reason="memory", pages=493_073, runs=2404,
                                 total=6_541_664, limit=489_047)
        return _ledger_res()

    monkeypatch.setattr(T, "find", refuse)
    env = text_find(TextFindArgs(q="Ковальський"))
    assert not env.ok and "пам'яті" in (env.error or "")
    assert env.data["slow_refused"]["reason"] == "memory"
    assert env.data["slow_refused"]["rows"] == 6_541_664
    env = text_find(TextFindArgs(q="Ковальський", sweep=True))
    assert env.ok and seen == [False, True]


def test_memory_refusal_names_how_much_to_free() -> None:
    from nyshporka.search import fastidx as FX

    exc = FX.TooBroad("x", total=6_541_664, limit=489_047, free_bytes=391_000_000)
    assert exc.by_memory
    got = ST.SlowRefused.from_fast(exc, pages=493_073, runs=2404)
    assert got.reason == "memory"
    text = str(got)
    assert "6 541 664" in text and "489 047" in text and "--sweep" in text
    assert "0.4 ГБ" in text                       # стільки було вільно
    wide = FX.TooBroad("x", total=FX.MAX_HITS + 5, limit=FX.MAX_HITS)
    assert not wide.by_memory
    assert ST.SlowRefused.from_fast(wide, pages=1, runs=1).reason == "too_broad"


def test_slow_refused_is_not_a_runtime_error() -> None:
    """🔴 `htr_store.search` ловить `RuntimeError` стору й мовчки йде gzip-індексом."""
    assert not issubclass(ST.SlowRefused, RuntimeError)


# ── без стелі ─────────────────────────────────────────────────────────────────

def test_limit_zero_means_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka.ops_text import UNCAPPED, TextFindArgs, text_find

    asked: list[int] = []

    def spy(*_a: Any, limit: int = 0, **_k: Any) -> dict[str, Any]:
        asked.append(limit)
        return _ledger_res()

    monkeypatch.setattr(T, "find", spy)
    text_find(TextFindArgs(q="Ковальський", limit=0))
    assert asked == [UNCAPPED]


def test_truncation_note_offers_no_ceiling() -> None:
    note = T.truncation_note([("прізвище", 5000, 7508)], 5000, cap=5000)
    assert "7508" in note and "--limit 0" in note


# ── прочитане з дати ───────────────────────────────────────────────────────────

def test_read_since_gives_the_cases_of_runs_indexed_since(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ST, "runs_indexed_since", lambda day: ["r1", "r3"])
    monkeypatch.setattr(S, "runs_for_scope", lambda s: {
        "kind": "all", "key": "", "shifra": "",
        "rows": [{"name": "r1", "case_canon": "A/1/1/1"},
                 {"name": "r2", "case_canon": "A/1/1/2"},
                 {"name": "r3", "case_canon": ""}]})
    assert T.read_since("2026-11-30") == ["A/1/1/1", "r3"]


def test_read_since_names_a_film_run_by_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    """08.12.2026: ключ прогону плівки («ANRM/211/3/film005601612») пошук не розбирає
    чи не находить за ним прогону — одна така назва валила весь `--since`."""
    monkeypatch.setattr(ST, "runs_indexed_since", lambda day: ["film-1", "r1"])
    monkeypatch.setattr(S, "runs_for_scope", lambda s: {
        "kind": "all", "key": "", "shifra": "",
        "rows": [{"name": "film-1", "case_canon": "ANRM/211/3/film1", "plivka": True},
                 {"name": "r1", "case_canon": "A/1/1/1"}]})
    assert T.read_since("2026-11-30") == ["film-1", "A/1/1/1"]


def test_read_since_refuses_bad_date_and_empty_week(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="РРРР-ММ-ДД"):
        T.read_since("30.11.2026")
    monkeypatch.setattr(ST, "runs_indexed_since", lambda day: [])
    with pytest.raises(ValueError, match="жодного прогону"):
        T.read_since("2026-11-30")


# ── покриття з кореня Майстерні ─────────────────────────────────────────────────

def test_coverage_without_project_says_searched_is_not_counted(
        monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka.ops_text import TextCoverageArgs, text_coverage
    from nyshporka.search import trace as TRACE

    monkeypatch.setattr(TRACE, "_own_path", lambda ws=None: None)
    monkeypatch.setattr(T, "coverage", lambda *a, **k: {"cases": [], "truncated": 0})
    env = text_coverage(TextCoverageArgs())
    assert "no_project_trace" in [w.code for w in env.warnings]


def test_text_near_returns_the_refusal_and_takes_sweep(monkeypatch: pytest.MonkeyPatch) -> None:
    """Рецензія 09.12: `text.near` кликав свіп без дозволу й віддавав відмову рядком без
    `data.slow_refused`, а `--sweep`, який радила відмова, у нього не було."""
    from nyshporka.ops_text import TextNearArgs, text_near

    seen: list[bool] = []

    def refuse(*_a: Any, **_k: Any) -> dict[str, Any]:
        seen.append(ST.slow_allowed())
        if not ST.slow_allowed():
            raise ST.SlowRefused("заширока область … `--sweep`", reason="too_broad",
                                 pages=10, runs=2)
        raise ValueError("свіп дозволено")         # далі op — не предмет цього тесту

    monkeypatch.setattr(T, "near", refuse)
    env = text_near(TextNearArgs(q="Іван", other="Ковальський"))
    assert not env.ok and env.data["slow_refused"]["reason"] == "too_broad"
    env = text_near(TextNearArgs(q="Іван", other="Ковальський", sweep=True))
    assert not env.ok and "свіп дозволено" in (env.error or "")
    assert seen == [False, True]


def test_refusal_details_reach_the_json_reader() -> None:
    """`--json` відмови несе `data` (тут — `slow_refused`); звичайна відмова поля не має."""
    env = ST.SlowRefused("x", reason="memory", pages=1, runs=1).envelope()
    got = env.as_dict()
    assert got["ok"] is False and got["data"]["slow_refused"]["reason"] == "memory"
    from nyshporka.core.envelope import fail

    assert "data" not in fail("просто відмова").as_dict()
