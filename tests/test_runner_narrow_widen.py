"""🔢 Кроп вузького рядка (цифрова графа таблиці) — прямокутником завширшки з висоту рамки.

Раннер тягне kraken і torch, тож функції беруться з його тексту (`ast`), як у
`test_runner_whole_line.py`. Замір правила — коментар `NARROW_WIDEN` у раннері.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

from PIL import Image

RUNNER = Path(__file__).resolve().parents[1] / "src" / "nyshporka" / "htr" / "runner.py"
TEXT = RUNNER.read_text(encoding="utf-8")


def _ns():
    tree = ast.parse(TEXT)
    want = {"_widen_narrow", "NARROW_WIDEN", "NARROW_RATIO", "PAGE_LINES", "PARSEQ_MIN_CROP_W"}
    body = []
    for n in tree.body:
        if isinstance(n, ast.FunctionDef) and n.name in want:
            body.append(n)
        elif isinstance(n, (ast.Assign, ast.AnnAssign)):
            tgt = n.targets[0] if isinstance(n, ast.Assign) else n.target
            if isinstance(tgt, ast.Name) and tgt.id in want:
                body.append(n)
    ns: dict = {"Image": Image}
    exec(compile(ast.Module(body=body, type_ignores=[]), str(RUNNER), "exec"), ns)
    return ns


def _page():
    # чорна смуга 10 px завширшки по центру: вузька цифра «1»
    im = Image.new("L", (200, 100), 255)
    im.paste(0, (95, 20, 105, 80))
    return im


def test_narrow_line_gets_square_crop_centred_on_the_box():
    ns = _ns()
    got = ns["_widen_narrow"](_page(), [90, 20, 110, 80])         # 20 × 60
    assert got is not None
    crop, rect = got
    assert rect == (70, 20, 130, 80)                               # він же — рамка у виході
    assert crop.size == (60, 60)                                   # ширина = висота рамки
    assert crop.getpixel((30, 30)) == 0                            # цифра посередині
    assert ns["PAGE_LINES"]["widened"] == 1


def test_wide_line_and_switched_off_rule_keep_polygon_crop():
    ns = _ns()
    assert ns["_widen_narrow"](_page(), [10, 20, 190, 80]) is None      # текстовий рядок
    assert ns["_widen_narrow"](_page(), [80, 20, 130, 80]) is None      # 50/60 ≥ 0.8
    assert ns["_widen_narrow"](_page(), None) is None
    ns["NARROW_WIDEN"][0] = 0.0
    assert ns["_widen_narrow"](_page(), [90, 20, 110, 80]) is None


def test_crop_is_clamped_to_the_page():
    ns = _ns()
    crop, rect = ns["_widen_narrow"](_page(), [0, 0, 10, 100])     # біля лівого краю
    assert crop.size == (55, 100) and rect == (0, 0, 55, 100)       # центр 5, пів ширини 50


def test_lifted_top_raises_the_crop_but_not_the_decision():
    """Регент: верх кропу — з піднятої межі, а «вузький чи ні» й ширина — з вихідної рамки."""
    ns = _ns()
    crop, rect = ns["_widen_narrow"](_page(), [90, 20, 110, 80], 14)   # запас 6 px угору
    assert crop.size == (60, 66)                                    # ширина за висотою 60, не 66
    assert rect[1] == 14
    assert ns["_widen_narrow"](_page(), [80, 20, 130, 80], 5) is None   # 50/60 ≥ 0.8 і з запасом


def test_widening_goes_before_the_min_width_filter_on_both_paths():
    """Полігон одиниці буває вужчий за 8 px: розширювати треба ДО відсіву за шириною."""
    body = TEXT[TEXT.index("def _line_crops("):TEXT.index("#: 🔴 Поріг якоря 82")]
    loops = re.findall(r"w = _widen_narrow\(im, _geom\(ln\)\[0\], _top\(cln\), getattr\(ln, \"baseline\", None\)\)\n\s+\w+ = w\[0\] if w else \w+\n\s+if \w+\.width >= PARSEQ_MIN_CROP_W",
                       body)
    assert len(loops) == 2


def test_rule_is_recorded_in_run_and_voice_meta():
    assert TEXT.count('"narrow_widen": NARROW_WIDEN[0] or None') == 2
    assert '"narrow_widen")}' in TEXT                              # білий список шапки шардів
    assert '"--narrow-widen"' in TEXT


def test_vertical_line_keeps_polygon_crop():
    """Примітка на полі (базова лінія вертикальна) теж «вужча за висоту», але не цифра."""
    ns = _ns()
    assert ns["_widen_narrow"](_page(), [90, 20, 110, 80], None, [[100, 78], [100, 22]]) is None
    got = ns["_widen_narrow"](_page(), [90, 20, 110, 80], None, [[91, 70], [109, 70]])
    assert got is not None and got[1] == (70, 20, 130, 80)


def test_rule_is_taken_from_each_case_args_in_a_queue():
    """Черга: правило — з аргументів кожної справи, а не з того, що лишила попередня."""
    i = TEXT.index("def _main_case(")
    j = TEXT.index("engine = detect_engine(args.model)", i)
    near = TEXT[j:j + 700]
    assert 'NARROW_WIDEN[0] = max(0.0, float(getattr(args, "narrow_widen", NARROW_WIDEN[0]) or 0.0))' in near
    assert near.index("getattr(args, \"narrow_widen\"") < near.index('if engine not in ("parseq", "ppocr")')


def test_rule_is_off_where_crops_do_not_go_through_line_crops():
    i = TEXT.index("engine = detect_engine(args.model)")
    near = TEXT[i:i + 1200]
    assert 'if engine not in ("parseq", "ppocr") or getattr(args, "whole_line", False):' in near
    assert "NARROW_WIDEN[0] = 0.0" in near


def test_resumed_run_keeps_the_rule_it_was_started_with():
    """Сторінки однієї теки не мають різати цифри по-різному: значення — зі старої мети."""
    i = TEXT.index("# 🔢 Дочитування прогону")
    near = TEXT[i:i + 1500]
    assert 'was = float(resumed.get("narrow_widen") or 0.0)' in near
    assert "NARROW_WIDEN[0] = was" in near
    assert 'meta["narrow_widen"] = was or None' in near


def test_widened_line_writes_the_seen_rectangle_as_box_and_polygon():
    """Рамка й полігон розширеного рядка — прямокутник кропу: інакше кроп для ока й нарізка
    трену маскували б розширену рамку вузьким полігоном (чорне довкола цифри)."""
    body = TEXT[TEXT.index("def _line_crops("):TEXT.index("#: 🔴 Поріг якоря 82")]
    assert body.count("_add(ln, w[1] if w else None)") == 2
    add = body[body.index("def _add(ln, rect=None)"):body.index("_line_crops.boxes.append(b)")]
    assert "b = [int(rect[0]), b[1], int(rect[2]), b[3]]" in add     # висота вихідна
    assert "p = [[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]]" in add


def test_guest_cut_reads_the_rule_of_the_run_itself(tmp_path):
    """Нарізка трену перерізає прогін раннером: правило — з мети прогону, старий — без нього."""
    import importlib.util
    import json

    src = RUNNER.parents[1] / "train" / "guest" / "cut_runner.py"
    spec = importlib.util.spec_from_file_location("cut_runner_t", src)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    lj = tmp_path / "0001.lines.json"
    assert mod._run_narrow_widen(lj) == 0.0                         # мети немає
    (tmp_path / "_htr_meta.json").write_text(json.dumps({"model": "x"}), encoding="utf-8")
    assert mod._run_narrow_widen(lj) == 0.0                         # прогін до правила
    (tmp_path / "_htr_meta.json").write_text(json.dumps({"narrow_widen": 1.0}), encoding="utf-8")
    assert mod._run_narrow_widen(lj) == 1.0
    assert "R.NARROW_WIDEN[0] = _run_narrow_widen(args.lines_json)" in src.read_text(encoding="utf-8")
