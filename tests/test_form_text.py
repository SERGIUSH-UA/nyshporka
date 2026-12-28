"""Бланк актів упізнається за прочитаним текстом, коли опис справи про нього мовчить."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from nyshporka.htr import form_text as F
from nyshporka.htr import run as RUN
from nyshporka.htr import session as S

BLANK = "Запись\nо рождении\n12 № записи.\nПодотдел записей актов гражданского состояния\n"
PARISH = "Метрическая книга\nкто именно родились\nзаконная жена его\n"


def _run(root: Path, name: str, texts: list[str], model: str = "m.pt") -> Path:
    d = root / name
    d.mkdir(parents=True)
    for i, t in enumerate(texts):
        (d / f"{i + 1:04d}.txt").write_text(t, encoding="utf-8")
    (d / "_htr_meta.json").write_text(json.dumps({"model": model}), encoding="utf-8")
    return d


def test_forms_read_without_cells_are_named_with_the_command(tmp_path: Path) -> None:
    w = F.missed_cells([_run(tmp_path, "akty", [BLANK, PARISH] * 20)], {"year_from": 1921})
    assert "akty" in w and "12 з 24" in w and "--form-cells" in w and '"form": false' in w


@pytest.mark.parametrize(("texts", "passport"), [
    ([PARISH] * 20, {"year_from": 1921}),                       # книга з графами
    ([BLANK] + [PARISH] * 19, {}),                              # поодинока згадка
    ([BLANK] * 3, {}),                                          # замало сторінок, щоб судити
    ([BLANK] * 20, {"form": False}),                            # людина сказала «не бланк»
    ([BLANK] * 20, {"year_from": 1840, "year_to": 1850}),       # бланків тоді не було
])
def test_everything_else_is_silent(tmp_path: Path, texts: list[str], passport: dict) -> None:
    assert F.missed_cells([_run(tmp_path, "sprava", texts)], passport) == ""


@pytest.mark.parametrize(("line", "blank"), [
    ("Итого въ теченіи мая записано актовъ крещенія", False),   # підсумок місяця в метриці
    ("того въ м. Мартѣ записала актовъ Крещенія", False),
    ("Порядковий № запису", False),                             # судова картка
    ("Подотдел записей актов", True),
    ("ЗАПИС АКТУ ПРО ШЛЮБ", True),
    ("Запис про народження № 118", True),
    ("Запись о рождении", True),
    ("№ записи", True),
])
def test_the_word_record_is_a_form_and_the_verb_is_not(line: str, blank: bool) -> None:
    assert bool(F.PRINTED.search(line)) is blank


def test_cells_on_disk_or_a_side_voice_are_silent(tmp_path: Path) -> None:
    side = _run(tmp_path, "akty-diak", [BLANK] * 10, model="m.pt+diak")
    assert F.missed_cells([side], {}) == ""
    base = _run(tmp_path, "akty", [BLANK] * 10)
    assert F.missed_cells([base, side], {})
    (tmp_path / "akty-cells").mkdir()
    # голос прочитано, хоч серед названих прогонів його немає
    assert F.missed_cells([base, side], {}) == ""


def test_many_cases_speak_only_where_frames_are_here(tmp_path: Path) -> None:
    case = tmp_path / "kadry"
    case.mkdir()
    a = _run(tmp_path, "a", [BLANK] * 10)
    assert len(RUN.missed_cells_by_case([(str(case), a), (str(tmp_path / "nema"), a), ("", a)])) == 1
    (case / "_source.json").write_text(json.dumps({"form": False}), encoding="utf-8")
    assert RUN.missed_cells_by_case([(str(case), a)]) == []


@pytest.mark.parametrize(("passport", "asked", "said"), [
    ({"title": "Книга реєстрації народжень", "year_from": 1920}, None, True),
    ({"title": "Метрична книга, шлюби", "year_from": 1933}, None, True),
    ({"title": "Книга реєстрації народжень", "year_from": 1920}, False, False),
    ({"title": "Книга реєстрації народжень", "year_from": 1920, "form": False}, None, False),
    ({"title": "Список військовоповинних народження 1897 року", "year_from": 1923}, None, False),
    ({"title": "Метрична книга, народження", "year_from": 1890}, None, False),
    # книзі латинкою клітинки не допомагають — ні з графами, ні на румунському бланку
    ({"title": "Книга реєстрації шлюбів", "year_from": 1932, "script": "latin"}, None, False),
    ({"title": "Книга реєстрації шлюбів", "year_from": 1932, "script": "cyrillic"}, None, True),
    # тут клітинки вмикаються самі, і підказувати нема чого
    ({"title": "Книга актів цивільного стану про шлюб", "year_from": 1932}, None, False),
    ({}, None, False),
    # рік з назви — той самий, що й для самих клітинок
    ({"title": "Книга реєстрації народжень за 1920 рік"}, None, True),
    ({"title": "Книга реєстрації народжень, спр. 1920"}, None, False),
    # покажчик: не вмикаємо й не радимо
    ({"title": "Алфавітний журнал реєстрації актів про народження", "year_from": 1924},
     None, False),
])
def test_the_hint_before_the_start(tmp_path: Path, passport: dict, asked: bool | None,
                                   said: bool) -> None:
    (tmp_path / "_source.json").write_text(json.dumps(passport), encoding="utf-8")
    assert bool(RUN.cells_hint(tmp_path, asked)) is said


@dataclass(frozen=True)
class _Plan:
    """План, чий «раннер» пише заданий текст, а з клітинками — теку `-cells`."""

    case_dir: Path
    out_dir: Path
    text: str
    cells_rc: int = 0
    form_cells: bool = False
    form_open: bool = True
    form_why: str = ""
    frames: int = 8
    gpu_lock: Path | None = None

    def command(self, **_kw: Any) -> list[str]:
        import sys

        code = ("import pathlib,sys\n"
                f"out=pathlib.Path({str(self.out_dir)!r})\n"
                f"cells={self.form_cells}\n"
                "d=out.with_name(out.name+'-cells') if cells else out\n"
                "d.mkdir(exist_ok=True)\n"
                f"[(d/f'{{n:04d}}.txt').write_text({self.text!r},encoding='utf-8')"
                " for n in range(1,9)]\n"
                f"sys.exit({self.cells_rc} if cells else 0)")
        return [sys.executable, "-c", code]


@pytest.fixture
def place(tmp_path: Path):
    from nyshporka.core import workspace as W

    (tmp_path / "nyshporka.toml").write_text("[workspace]\nschema = 1\n", encoding="utf-8")
    W.reset()
    W.use(W.Workspace(root=tmp_path, name="тест", origin="test"))
    d = tmp_path / "skany"
    d.mkdir()
    for n in range(1, 9):
        (d / f"{n:04d}.jpg").write_bytes(b"x")
    yield d, tmp_path / "reports" / "htr" / "skany"
    W.reset()


@pytest.mark.parametrize(("text", "form_open", "cells"), [
    (BLANK, True, True), (PARISH, True, False), (BLANK, False, False)],
    ids=["blank", "parish", "told-no"])
def test_reading_adds_the_cells_itself(place, text: str, form_open: bool, cells: bool) -> None:
    d, out = place
    got = S.read_case(_Plan(d, out, text, form_open=form_open))
    assert got.ok and got.done == 8
    assert out.with_name("skany-cells").is_dir() is cells
    assert any("skany-cells" in n for n in got.notes) is cells


def test_failed_cells_do_not_fail_the_read_pages(place) -> None:
    d, out = place
    got = S.read_case(_Plan(d, out, BLANK, cells_rc=3))
    assert got.ok and got.done == 8
    assert any("код раннера 3" in n for n in got.notes)


def test_a_romanian_form_does_not_ask_for_cells() -> None:
    """Румунський бланк упізнати легко, але клітинки на ньому нічого не додають (замір у
    докстрингу `form_text`): його слова у вираз не вносити без нового заміру."""
    for t in ("Ofițer al stării civile", "Eventuale îndreptări înainte de semnare",
              "Sexul și confesiunea noului născut", "Din registrul mitrical pentru născuți"):
        assert not F.PRINTED.search(t), t
