"""Кадр із міткою EXIF `Orientation`: догори ногами (3) і на боці (5–8).

🔴 Замовна зйомка архіву приходить так цілими справами (ЦДІАК 442-88-271а,
442-300-2, листопад 2026): пікселі лежать догори ногами, а людина цього не
бачить, бо переглядач повертає кадр за міткою. Рушій мітки не читає, тож
справа читалась догори ногами й давала сміття без жодної помилки. Стискач
хмари мітку губив, не повернувши пікселів, і кроп різав сирий кадр за рамками
повернутої копії.

🔴 Мітки 6/8 (кадр на боці) до 08.12.2026 свідомо не чіпались: вважалось, що
рушій сам перебере кути 90/270. Але перебір кута давно вимкнено за
замовчуванням (`runner --orient-check`, без нього `force_orient = 0`), і такий
кадр читався боком і виходив ПОРОЖНІМ. ДАВіО ф.480 (Synology-шар архіву):
5 346 із 32 066 сторінок справ 1–26 без тексту, у справах 10, 12, 21 —
пів книги й більше. Тепер стискач хмари повертає за міткою і 5–8.

Тому всі, хто бачить кадр замість рушія або поруч із ним — стискач хмари,
кроп і перегляд сторінки, — повертають такий кадр однаково:

* `3` — на 180° завжди (так з 24.11.2026);
* `5–8` — стискач повертає завжди; кроп і перегляд — ЛИШЕ коли геометрія
  рушія (`size` з `.lines.json`) каже, що рушій бачив повернуту копію
  (`engine_base`). Старі прогони читали сирі пікселі, і рамки лежать у їхніх
  координатах; поворот за міткою поклав би рамки на чужі місця.

Чисте дзеркало (`2`, `4`) не чіпається ніде: його в архівній зйомці не
трапляється, а вгадати за геометрією, чи рушій бачив віддзеркалене, не можна.

⚠ Кадр на боці БЕЗ мітки (ф.480 справи 8, 25) звідси не видно: напрям повороту
на таких кадрах різний від справи до справи, і правила для нього немає —
лише око.
"""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

#: Тег EXIF `Orientation`.
ORIENTATION_TAG = 0x0112
#: Значення «догори ногами» (поворот на 180°).
UPSIDE_DOWN = 3
#: Значення «на боці»: сторони кадру міняються місцями.
SIDEWAYS = frozenset({5, 6, 7, 8})
#: Мітки, за якими пікселі повертаються.
TURNED = frozenset({UPSIDE_DOWN}) | SIDEWAYS


def orientation(im: Any) -> int:
    """Значення мітки `Orientation` відкритого кадру; без мітки чи битий EXIF — 1."""
    try:
        return int(im.getexif().get(ORIENTATION_TAG, 1) or 1)
    except Exception:       # битий EXIF — не наша справа тут, кадр лишаємо як є
        return 1


def is_upside_down(im: Any) -> bool:
    """Чи несе відкритий кадр мітку «догори ногами». Читає лише заголовок."""
    return orientation(im) == UPSIDE_DOWN


def is_sideways(im: Any) -> bool:
    """Чи несе відкритий кадр мітку «на боці» (5–8)."""
    return orientation(im) in SIDEWAYS


def upright(im: Any, flip: bool) -> Any:
    """Повернути на 180°, якщо `flip`; інакше той самий об'єкт."""
    if not flip:
        return im
    from PIL import Image

    return im.transpose(Image.Transpose.ROTATE_180)


def turn_by_tag(im: Any, tag: int) -> Any:
    """Пікселі так, як їх показує переглядач за міткою `tag` (3, 5–8).

    Те саме, що `ImageOps.exif_transpose`, але без дзеркал 2/4 і без читання
    мітки з самого `im` — викликач уже знає її з передпроходу. Інша мітка —
    той самий об'єкт.
    """
    from PIL import Image

    how = {3: Image.Transpose.ROTATE_180, 5: Image.Transpose.TRANSPOSE,
           6: Image.Transpose.ROTATE_270, 7: Image.Transpose.TRANSVERSE,
           8: Image.Transpose.ROTATE_90}.get(int(tag))
    return im.transpose(how) if how is not None else im


def _portrait_after(w: int, h: int, orient: int) -> bool | None:
    """Чи книжковий кадр (w×h) після повороту рушія на `orient`; квадрат — None."""
    if orient % 180:
        w, h = h, w
    return None if w == h else h > w


def engine_base(raw: Any, orient: int = 0,
                size: Sequence[int] | None = None) -> Any:
    """RGB-кадр таким, яким його отримав рушій ДО свого повороту на `orient`.

    `raw` — відкритий сирий кадр з диска, `size` — розмір зображення рамок
    (`.lines.json`, уже після повороту рушія). Мітка `3` — поворот на 180°
    завжди. Мітка `5–8` — поворот за міткою лише тоді, коли повернута копія
    лягає на `size` за формою (книжкова/альбомна), а сирий кадр — ні: так
    розрізняються прогони після стискача з поворотом і старі, що читали сирі
    пікселі. Немає `size` чи кадр квадратний — сирий кадр, як було.
    """
    tag = orientation(raw)
    im = raw.convert("RGB")
    if tag == UPSIDE_DOWN:
        return upright(im, True)
    if tag not in SIDEWAYS or not size or len(size) < 2 or not size[0] or not size[1]:
        return im
    want = None if size[0] == size[1] else size[1] > size[0]
    as_raw = _portrait_after(im.width, im.height, int(orient or 0))
    if want is None or as_raw is None or as_raw == want:
        return im
    return turn_by_tag(im, tag)
