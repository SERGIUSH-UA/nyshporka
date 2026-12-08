"""Кадр догори ногами (EXIF Orientation = 3): кроп і перегляд бачать його так, як рушій.

Стискач хмари повертає такі кадри (`cloud.frames.shrink`), і рамки рядків лежать
у координатах повернутого. Перегляд сторінки прогону мусить повертати так само,
інакше рамка лягає на протилежний кут аркуша (ЦДІАК 442-300-2, 24.11.2026).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from nyshporka.utils import exif as X

Image = pytest.importorskip("PIL.Image")


def _frame(path: Path, orientation: int) -> Path:
    from PIL import ImageDraw

    im = Image.new("RGB", (40, 60), "white")
    ImageDraw.Draw(im).rectangle([0, 0, 40, 20], fill="black")     # темне вгорі пікселів
    tags = Image.Exif()
    tags[0x0112] = orientation
    im.save(path, "JPEG", quality=95, exif=tags)
    return path


@pytest.mark.parametrize(("orientation", "flip"), [(1, False), (3, True), (6, False), (8, False)])
def test_only_the_upside_down_mark_counts(tmp_path: Path, orientation: int, flip: bool) -> None:
    with Image.open(_frame(tmp_path / "f.jpg", orientation)) as im:
        assert X.is_upside_down(im) is flip


def test_a_frame_without_exif_is_not_upside_down(tmp_path: Path) -> None:
    Image.new("RGB", (10, 10), "white").save(tmp_path / "f.jpg", "JPEG")
    with Image.open(tmp_path / "f.jpg") as im:
        assert X.is_upside_down(im) is False
    assert X.upright(im, False) is im


def test_the_run_page_view_turns_an_upside_down_frame(tmp_path: Path) -> None:
    from nyshporka.htr import view as V

    im = V._open_run_scan(_frame(tmp_path / "f.jpg", 3), 0)
    g = im.convert("L")
    assert g.getpixel((20, 2)) > 200 and g.getpixel((20, 57)) < 80
    plain = V._open_run_scan(_frame(tmp_path / "p.jpg", 1), 0).convert("L")
    assert plain.getpixel((20, 2)) < 80


# ── кадр на боці (мітка 5–8): кроп бачить ту копію, яку бачив рушій ─────────
# Старі прогони читали сирі пікселі (рамки в їхніх координатах), нові — копію,
# повернуту стискачем хмари. Розрізняє геометрія рушія (`size`).
def _sideways(path: Path, tag: int) -> Path:
    """Книжковий аркуш (40×60) із темним верхом, знятий на боці з міткою `tag`."""
    from PIL import ImageDraw

    page = Image.new("RGB", (40, 60), "white")
    ImageDraw.Draw(page).rectangle([0, 0, 40, 20], fill="black")
    raw = X.turn_by_tag(page, {6: 8, 8: 6}[tag])
    tags = Image.Exif()
    tags[0x0112] = tag
    raw.save(path, "JPEG", quality=95, exif=tags)
    return path


def _dark_top(im) -> bool:
    g = im.convert("L")
    return g.width < g.height and g.getpixel((g.width // 2, 2)) < 80 < g.getpixel((g.width // 2, g.height - 3))


@pytest.mark.parametrize("tag", [6, 8])
def test_engine_base_turns_by_the_mark_when_the_engine_saw_the_turned_copy(tmp_path: Path, tag: int) -> None:
    with Image.open(_sideways(tmp_path / "f.jpg", tag)) as raw:
        assert X.is_sideways(raw) and not X.is_upside_down(raw)
        assert _dark_top(X.engine_base(raw, 0, [40, 60]))         # новий прогін: копія повернута


@pytest.mark.parametrize("tag", [6, 8])
def test_engine_base_keeps_raw_pixels_for_old_runs(tmp_path: Path, tag: int) -> None:
    with Image.open(_sideways(tmp_path / "f.jpg", tag)) as raw:
        same = X.engine_base(raw, 0, [60, 40])                    # старий, forced0: сирий, лежить
        assert same.size == (60, 40)
        assert X.engine_base(raw, 90, [40, 60]).size == (60, 40)  # старий, детектор повернув сам
        assert X.engine_base(raw, 0, None).size == (60, 40)       # геометрії немає — як було


def test_engine_base_still_flips_upside_down_and_leaves_plain_frames(tmp_path: Path) -> None:
    with Image.open(_frame(tmp_path / "u.jpg", 3)) as raw:
        g = X.engine_base(raw, 0, [40, 60]).convert("L")
        assert g.getpixel((20, 2)) > 200 and g.getpixel((20, 57)) < 80
    with Image.open(_frame(tmp_path / "p.jpg", 1)) as raw:
        assert X.engine_base(raw, 0, [60, 40]).size == (40, 60)   # без мітки не крутимо


def test_the_run_page_view_turns_a_sideways_frame_the_engine_saw_upright(tmp_path: Path) -> None:
    from nyshporka.htr import view as V

    assert _dark_top(V._open_run_scan(_sideways(tmp_path / "f.jpg", 6), 0, [40, 60]))
    assert V._open_run_scan(_sideways(tmp_path / "g.jpg", 8), 0, [60, 40]).size == (60, 40)
