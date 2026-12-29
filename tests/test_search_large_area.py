"""🔎 Велика область без швидкого індексу: відмова з причиною, а не мовчазний обхід.

Окремо від `test_fastidx.py`: той цілком пропускається, коли немає пакета `tantivy`, а
перевіряється тут саме машина без нього.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest


@pytest.fixture
def space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Простір із двома прогонами: рід є в «проба», у «чужий» — немає."""
    from nyshporka.core import workspace as W

    (tmp_path / "nyshporka.toml").write_text("[workspace]\nschema = 1\n", encoding="utf-8")
    W.reset()
    W.use(W.Workspace(root=tmp_path, name="тест", origin="test"))
    pages = {
        "проба": {"0001": "въ селѣ Вербівцахъ\nродился Иванъ Вербищинскій\n",
                  "0002": "Священникъ Петръ Р\nкрестилъ младенца\n",
                  "0003": "восприемникъ Павелъ Шевчукъ\n"},
        "чужий": {"0001": "Ковальскій Iосифъ\nи жена его Марія\n"},
    }
    for run, txts in pages.items():
        d = tmp_path / "reports" / "htr" / run
        d.mkdir(parents=True)
        for stem, text in txts.items():
            (d / f"{stem}.txt").write_text(text, encoding="utf-8")
        (d / "_htr_meta.json").write_text(json.dumps({
            "model": "pysar_cyr_v17.pt", "script": "cyrillic",
            "pages": {f"{s}.jpg": {"lines": 2} for s in txts}}), encoding="utf-8")
    from nyshporka import htr_store as S

    monkeypatch.setattr(S, "case_base", lambda: tmp_path)
    monkeypatch.setattr(S, "htr_root", lambda: tmp_path / "reports" / "htr")
    monkeypatch.delenv("NYSH_FAST", raising=False)
    S._CACHE.clear()
    S._RUNS_CACHE = None
    yield tmp_path
    W.reset()


def _lines(res: dict) -> dict[tuple[str, str, int], int]:
    return {(h["name"], h["page"], h["line_no"]): h["score"] for h in res["hits"]}


def test_a_large_area_without_the_index_is_refused_not_walked_in_silence(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Відгук порталу 63: індексу немає, 6,6 млн сторінок — обхід на години без слова, і
    обірвана команда виглядала як «не знайшлось»."""
    from nyshporka import htr_store as S
    from nyshporka.core import progress as P
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    assert list(ST.ensure_all(["проба", "чужий"])) == ["проба", "чужий"]
    stem, runs = S._norm("Вербищинскій"), ["проба", "чужий"]
    monkeypatch.setattr(FX, "exists", lambda: False)
    walked: list[int] = []
    real = ST._sweep_block
    monkeypatch.setattr(ST, "_sweep_block", lambda *a, **k: walked.append(1) or real(*a, **k))

    monkeypatch.setattr(ST, "FAST_MIN_PAGES", 1)
    monkeypatch.setattr(FX, "available", lambda: False)
    with pytest.raises(ST.SlowRefused) as got:
        ST.sweep([stem], runs)
    assert got.value.reason == "no_index" and got.value.pages > 0 and not walked
    assert "fast" in str(got.value) and "--case" in str(got.value) and "--sweep" in str(got.value)
    monkeypatch.setattr(FX, "available", lambda: True)
    with pytest.raises(ST.SlowRefused) as got:
        ST.sweep([stem], runs)
    assert "ще не зібрано" in str(got.value) and "nysh text index --fast" in str(got.value)

    # Відповідь є там, де на обхід погодились: `--sweep`, вікно з кнопкою зупинки, NYSH_FAST=0.
    with P.stop_scope(threading.Event()):
        res = ST.sweep([stem], runs)
    assert _lines(res) and walked
    with ST.allow_slow():
        assert _lines(ST.sweep([stem], runs)) == _lines(res)
    monkeypatch.setenv("NYSH_FAST", "0")
    assert _lines(ST.sweep([stem], runs)) == _lines(res)


def test_a_small_area_without_the_index_is_still_answered(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka import htr_store as S
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    assert list(ST.ensure_all(["проба", "чужий"])) == ["проба", "чужий"]
    monkeypatch.setattr(FX, "exists", lambda: False)
    assert _lines(ST.sweep([S._norm("Вербищинскій")], ["проба", "чужий"]))


def test_runs_the_index_has_not_seen_are_named(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Індекс є, але цих прогонів ще не бачив — той самий мовчазний обхід."""
    from nyshporka import htr_store as S
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    assert list(ST.ensure_all(["проба", "чужий"])) == ["проба", "чужий"]
    monkeypatch.setattr(ST, "FAST_MIN_PAGES", 1)
    monkeypatch.setattr(FX, "exists", lambda: True)
    monkeypatch.setattr(FX, "known", lambda _s: False)
    monkeypatch.setattr(FX, "covered", lambda _c, _r: [])
    with pytest.raises(ST.SlowRefused) as got:
        ST.sweep([S._norm("Вербищинскій")], ["проба", "чужий"])
    assert got.value.reason == "behind" and "ще не бачив" in str(got.value)


@pytest.mark.parametrize(("op", "args"), [
    ("search.run", {"q": "Вербищинскій", "where": "decode"}),
    ("text.find", {"q": "Вербищинскій"}),
    ("text.near", {"q": "Вербищинскій", "other": "Иванъ"}),
    ("text.sheet", {"q": "Вербищинскій", "case": "проба"})])
def test_every_search_operation_hands_the_refusal_over(
        space: Path, monkeypatch: pytest.MonkeyPatch, op: str, args: dict) -> None:
    """Відмова — конверт із причиною й числами, а не обірвана операція, і `sweep` її знімає."""
    import nyshporka.ops as O
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    assert list(ST.ensure_all(["проба", "чужий"])) == ["проба", "чужий"]
    monkeypatch.setattr(FX, "exists", lambda: False)
    monkeypatch.setattr(ST, "FAST_MIN_PAGES", 1)
    env = O.call(op, args)
    assert not env.ok and env.data["slow_refused"]["reason"] == "no_index"
    assert "не почато" in str(env.error)
    assert O.call(op, {**args, "sweep": True}).ok


def test_choosing_the_store_does_not_ask_every_run_apart(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Стор відстав більше, ніж на бюджет, — і запасний індекс питали поштучно: 200 с
    мовчанки на 61 тис. прогонів ще до першої сторінки (замір 29.12.2026)."""
    from nyshporka import htr_store as S
    from nyshporka.search import decode as D
    from nyshporka.search import store as ST

    names = ["проба", "чужий"]
    assert D.stale_count(names) == sum(1 for n in names if not D.is_fresh(n)) == 2
    D.build("проба")
    assert D.stale_count(names) == sum(1 for n in names if not D.is_fresh(n)) == 1
    assert D.stats(names)["indexed"] == 1

    assert list(ST.ensure_all(names)) == names
    monkeypatch.setattr(ST, "stale_count", lambda *_a, **_k: 1)
    monkeypatch.setattr(D, "INLINE_BUILD", 0)

    def apart(_run: str) -> bool:
        raise AssertionError("свіжість питають поштучно")

    monkeypatch.setattr(D, "is_fresh", apart)
    assert S.search("Вербищинскій", context=0)["hits"]
