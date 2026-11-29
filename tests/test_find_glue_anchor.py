"""`find`: хіт-склейка стоїть на рядку, де слово починається, і не рахується двічі."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

PAGES = {
    # сусідній рядок: пряме слово на 1-му рядку + склейка на 2-му
    "0001": "свидѣтель Иванъ Коваленко\nСеленія Веслошкута жители\nвъ селѣ\n",
    # склейка без прямого хіта: слово розірване переносом
    "0002": "крестьянинъ Ков\nаленко сынъ Петръ\nвъ селѣ\n",
    # через колонку: початок слова на 2 рядки вище
    "0003": "свидѣтель Сок\nпулковъ\nоловскій Петръ\nвъ селѣ\n",
    # без жодного збігу
    "0004": "крестилъ младенца\nвъ селѣ\n",
}


@pytest.fixture
def space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from nyshporka.core import workspace as W

    (tmp_path / "nyshporka.toml").write_text("[workspace]\nschema = 1\n", encoding="utf-8")
    W.reset()
    W.use(W.Workspace(root=tmp_path, name="тест", origin="test"))
    d = tmp_path / "reports" / "htr" / "проба"
    d.mkdir(parents=True)
    for stem, text in PAGES.items():
        (d / f"{stem}.txt").write_text(text, encoding="utf-8")
    (d / "_htr_meta.json").write_text(json.dumps({
        "model": "pysar_cyr_v17.pt", "script": "cyrillic",
        "pages": {f"{s}.jpg": {"lines": 4} for s in PAGES}}), encoding="utf-8")
    from nyshporka import htr_store as S
    from nyshporka.search import store as ST

    monkeypatch.setattr(S, "case_base", lambda: tmp_path)
    monkeypatch.setattr(S, "htr_root", lambda: tmp_path / "reports" / "htr")
    monkeypatch.setenv("NYSH_FAST", "0")
    S._CACHE.clear()
    S._RUNS_CACHE = None
    assert list(ST.ensure_all(["проба"])) == ["проба"]
    yield tmp_path
    W.reset()


def _by_page(res):
    out = {}
    for h in res["hits"]:
        out.setdefault(str(h["page"]).split(".")[0], []).append(h)
    return out


def _search(q):
    from nyshporka import htr_store as S

    return S.search(q, name="проба", context=2, profile=False, given=False)


def test_neighbour_glue_is_folded_into_the_direct_hit_on_the_word_line(space) -> None:
    res = _search("Коваленко")
    on1 = _by_page(res)["0001"]
    # прямий хіт і склейка з рядка 2 — один запис, і він на рядку 1, де слово стоїть
    assert len(on1) == 1
    h = on1[0]
    assert h["line_no"] == 1 and h["line_index"] == 0
    assert "Коваленко" in h["line"] and "Селенія" not in h["line"]
    assert [f["line_no"] for f in h["folded"]] == [2]
    assert h["folded"][0]["matched"] == "Коваленко-Селенія"
    assert h["legacy_line_nos"] == [2]
    assert h["context"]["after"][0].startswith("Селенія")
    assert res["glue_fold"]["folded"] == 1


def test_lone_glue_hit_is_anchored_on_the_line_of_the_word_start(space) -> None:
    res = _search("Коваленко")
    h = _by_page(res)["0002"][0]
    assert h["matched"] == "Ков-аленко"
    assert h["line_no"] == 1 and h["line"] == "крестьянинъ Ков"
    # рядок продовження — окремим полем, старий номер — для вердиктів
    assert h["glue"] == {"kind": "glue1", "line_no": 2, "line": "аленко сынъ Петръ"}
    assert h["legacy_line_nos"] == [2]


def test_column_glue_points_at_the_line_two_above(space) -> None:
    res = _search("Соколовскій")
    (h,) = _by_page(res)["0003"]
    assert h["matched"] == "Сок-2⏎оловскій"
    assert h["line_no"] == 1 and h["line_index"] == 0 and h["line"] == "свидѣтель Сок"
    assert h["glue"]["line_no"] == 3 and h["glue"]["kind"] == "glue2"
    assert h["legacy_line_nos"] == [3]
    # контекст — довкола рядка початку, а не продовження
    assert h["context"]["before"] == []
    assert h["context"]["after"][:2] == ["пулковъ", "оловскій Петръ"]


def test_totals_count_one_record_per_word(space) -> None:
    res = _search("Коваленко")
    assert res["total"] == len(res["hits"]) == 2


def test_page_candidates_full_keeps_its_shape_and_src_knows_the_start() -> None:
    from nyshporka import htr_store as S

    lines = ["свидѣтель Сок", "пулковъ", "оловскій Петръ"]
    full = {no: c for no, _r, c in S.page_candidates_full(lines)}
    assert all(len(c) == 3 for cs in full.values() for c in cs)
    src = {no: c for no, _r, c in S.page_candidates_src(lines)}
    far = [c for c in src[3] if c[2] == "glue2"]
    assert far and far[0][3] == 1
    near = [c for c in src[3] if c[2] == "glue1"]
    assert near and near[0][3] == 2


def test_old_verdict_on_the_continuation_line_is_still_found(space, monkeypatch) -> None:
    from nyshporka.search import textops as T

    # вердикт, поставлений ще на рядку продовження (старий ключ)
    old = {"проба|0003.jpg|3": {"verdict": "noise", "note": "старий"}}
    monkeypatch.setattr(T, "verdicts_load", lambda key: old)
    monkeypatch.setattr(T, "_crop_b64", lambda *a, **k: "")
    real_find = T.find
    # тестова справа без ключа в реєстрі: журнал вердиктів ключується справою
    monkeypatch.setattr(T, "find", lambda *a, **k: {**real_find(*a, **k), "case_key": "T/1/1/1"})
    out = space / "sheet.html"
    got = T.sheet("Соколовскій", "проба", out=out, crops=0, triage=False)
    assert got["cards"] == 1
    html = out.read_text(encoding="utf-8")
    assert 'value="noise" selected' in html
    # новий ключ має перевагу над запасним
    both = {**old, "проба|0003.jpg|1": {"verdict": "unreadable", "note": "новий"}}
    monkeypatch.setattr(T, "verdicts_load", lambda key: both)
    T.sheet("Соколовскій", "проба", out=out, crops=0, triage=False)
    html = out.read_text(encoding="utf-8")
    assert 'value="unreadable" selected' in html and 'value="noise" selected' not in html


def test_a_hit_with_a_norm_the_text_rules_cannot_make_counts_as_direct(space, monkeypatch) -> None:
    """Геосклейка стору дає норму, якої текст не відтворює: вона стоїть на своєму
    рядку, і текстова склейка того самого слова зливається з нею."""
    from nyshporka import htr_store as S

    lines = ["крестьянинъ Ков", "аленко сынъ Петръ", "вънъ"]
    monkeypatch.setattr(S, "read_page_text", lambda n, p: {"lines": lines})
    geo = {"name": "r", "page": "1.jpg", "line_no": 1, "line_index": 0,
           "norm": "kovalenkom", "stem": "kovalenko", "score": 95}
    glue = {"name": "r", "page": "1.jpg", "line_no": 2, "line_index": 1,
            "norm": S._norm("Коваленко"), "stem": "kovalenko", "score": 100}
    hits = [geo, glue]
    rep = S.fold_glue_hits(hits)
    assert hits == [geo] and rep["folded"] == 1
    assert geo["folded"][0]["line_no"] == 2 and geo["legacy_line_nos"] == [2]


def test_shown_collisions_are_folded_after_anchoring() -> None:
    from nyshporka import htr_store as S

    direct = {"name": "r", "page": "1.jpg", "line_no": 5, "score": 90}
    glue = {"name": "r", "page": "1.jpg", "line_no": 5, "score": 100, "matched": "a-b",
            "glue": {"kind": "glue1", "line_no": 6, "line": "x"}, "legacy_line_nos": [6]}
    other = {"name": "r", "page": "1.jpg", "line_no": 9, "score": 80}
    shown = [glue, direct, other]
    rep: dict = {}
    assert S.fold_shown_collisions(shown, rep) == 1 and rep["late"] == 1
    assert shown == [direct, other]
    assert direct["legacy_line_nos"] == [6] and direct["folded"][0]["line_no"] == 6
    keys = [(h["name"], h["page"], h["line_no"]) for h in shown]
    assert len(keys) == len(set(keys))


def test_glue_fold_reaches_the_find_operation_answer(space) -> None:
    from nyshporka import ops as O

    env = O.call("text.find", {"q": "Коваленко", "case": "проба"})
    assert env.ok
    gf = env.data.get("glue_fold")
    assert gf and gf["folded"] == 1 and gf["skipped"] is False
    surname = next(c for c in env.data["ledger"]["channels"] if c["id"] == "surname")
    assert surname["glue_fold"]["folded"] == 1


def test_wide_result_skips_the_fold_and_says_total_is_an_upper_bound(space, monkeypatch) -> None:
    from nyshporka import htr_store as S

    monkeypatch.setattr(S, "FOLD_MAX_PAGES", 0)
    res = _search("Коваленко")
    assert res["glue_fold"]["skipped"] is True and res["glue_fold"]["total_exact"] is False
    assert res["total"] == 3  # 2 на сторінці 0001 і 1 на 0002 — не зведено
    # видача все одно без колізій
    keys = [(h["name"], h["page"], h["line_no"]) for h in res["hits"]]
    assert len(keys) == len(set(keys))
