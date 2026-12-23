"""⬆ Запас угору кропів PP (`--pp-line-lift`) записується в мету прогону.

Нарізка трену (`train cut`) бере з мети, з яким запасом прогін вирізав рядки: мітка
мусить лягти на той самий кроп, що бачив рушій. Раннер тягне kraken і torch, тож
перевірки — по його тексту, як у `test_runner_narrow_widen.py`.
"""
from __future__ import annotations

from pathlib import Path

RUNNER = Path(__file__).resolve().parents[1] / "src" / "nyshporka" / "htr" / "runner.py"
TEXT = RUNNER.read_text(encoding="utf-8")


def test_lift_is_recorded_in_run_and_voice_meta_and_survives_shards():
    assert TEXT.count('"pp_line_lift": PP_LINE_LIFT[0] or None') == 2   # мета прогону й голосу
    assert '"narrow_widen", "pp_line_lift")}' in TEXT                  # білий список шапки шардів


def test_lift_is_taken_per_case_and_off_where_it_does_not_act():
    """Черга: запас — з аргументів кожної справи; поза PP-основою мета не каже, що діяв."""
    i = TEXT.index("def _main_case(")
    j = TEXT.index("engine = detect_engine(args.model)", i)
    near = TEXT[j:j + 1500]
    assert ('PP_LINE_LIFT[0] = max(0.0, float(getattr(args, "pp_line_lift", PP_LINE_LIFT[0]) '
            'or 0.0))') in near
    assert 'if engine != "ppocr":\n        PP_LINE_LIFT[0] = 0.0' in near
    k = near.index('if engine != "ppocr"')
    assert near[k:k + 120].count("PP_LINE_LIFT[0] = 0.0") == 1


def test_lift_acts_only_in_the_pp_page_reader():
    """Якщо запас почне діяти ще десь, умова вимкнення вище мусить змінитись разом із ним."""
    uses = [ln.strip() for ln in TEXT.splitlines()
            if "PP_LINE_LIFT[0]" in ln and "_line_crops(" in ln]
    assert uses == ["crops = _line_crops(src, seg, PP_LINE_LIFT[0], PP_SIDE_PAD[0])"]


def test_resumed_run_keeps_the_lift_it_was_started_with():
    i = TEXT.index("# 🔢 Дочитування прогону")
    near = TEXT[i:i + 2500]
    assert 'if "pp_line_lift" in resumed:' in near
    assert 'was_lift = float(resumed.get("pp_line_lift") or 0.0)' in near
    assert "PP_LINE_LIFT[0] = was_lift" in near
    assert 'meta["pp_line_lift"] = was_lift or None' in near
