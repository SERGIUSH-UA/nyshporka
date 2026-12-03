"""📄 PDF справи з кадрів — без перестискання.

Кожен JPEG лягає у файл байт у байт (`PdfImage.load_jpeg`, фільтр DCT): PDF не гірший за
кадри, з яких його зібрано, і не важчий за них. Розмір сторінки — за роздільністю кадру
(немає її в заголовку — 300 dpi), тож аркуш на екрані Commons має справжні пропорції.

Лише JPEG: PNG чи TIFF довелося б перекодувати, а перекодоване вже не та зйомка, яку людина
погодилась віддати. Такі справи відмовляються з поясненням.

Поворот з EXIF іде в поворот сторінки, а не в пікселі. Той самий набір кадрів дає той самий
файл байт у байт (дата й `/ID` сталі): повтор після збою впізнає залите за SHA-1.
"""
from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Sequence
from pathlib import Path

from nyshporka.commons_zalyv.api import ZalyvError

JPEG = frozenset({".jpg", ".jpeg"})
DPI_TYPOVO = 300


#: EXIF Orientation → поворот сторінки за годинниковою. Пікселі лишаються як є: повертає переглядач.
#: 🔴 Замовна зйомка ЦДІАК приходить з EXIF 3 цілими справами (24.11.2026) — без цього аркуші
#: лягли б на Commons догори ногами, публічно.
_POVOROT = {1: 0, 3: 180, 6: 90, 8: 270}
_EXIF_ORIENTATION = 0x0112


def _kadr(path: Path) -> tuple[float, float, int]:
    """Розмір сторінки в пунктах і поворот із EXIF."""
    from PIL import Image

    with Image.open(path) as im:
        if im.format != "JPEG":
            raise ZalyvError(f"{path.name} — не JPEG ({im.format}), хоч і з розширенням "
                             f"{path.suffix}")
        w, h = im.size
        dpi = im.info.get("dpi") or (DPI_TYPOVO, DPI_TYPOVO)
        orient = int(im.getexif().get(_EXIF_ORIENTATION) or 1)
    if orient not in _POVOROT:
        raise ZalyvError(f"{path.name}: дзеркальна орієнтація в EXIF ({orient}) — такий кадр без "
                         "перекодування правильно не покласти")
    try:
        dx, dy = float(dpi[0]) or DPI_TYPOVO, float(dpi[1]) or DPI_TYPOVO
    except (TypeError, ValueError, IndexError):
        dx = dy = DPI_TYPOVO
    # Роздільність, що дає аркуш на кілька метрів, — сміття в заголовку, не правда про зйомку.
    if dx < 50 or dy < 50:
        dx = dy = DPI_TYPOVO
    return w * 72.0 / dx, h * 72.0 / dy, _POVOROT[orient]


#: PDFium пише час створення (словник Info — на ПОЧАТКУ файла) і випадковий `/ID` (трейлер — у
#: кінці): той самий набір кадрів давав би щоразу інший файл, і повтор після збою не впізнав би
#: вже залитого на Commons за SHA-1. 🔴 Заміряно на 442-300-3 (668 МБ, 01.12.2026): дата стоїть
#: на зміщенні 461, тож правити лише хвіст було мало.
_DATA = re.compile(rb"(/CreationDate\(D:)\d{14}")
_ID = re.compile(rb"/ID\s*\[\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*\]")
_VIKNO = 1 << 16


def _stalyi_khvist(path: Path, vidbytok: str) -> None:
    """Дата й `/ID` — сталі, тієї самої довжини (зміщення в таблиці xref не зсуваються).

    Правиться голова й хвіст файла (по 64 КБ), посередині — лише байти кадрів."""
    rozmir = path.stat().st_size
    vikna = [(0, rozmir)] if rozmir <= 2 * _VIKNO else [(0, _VIKNO), (rozmir - _VIKNO, _VIKNO)]

    def ident(m: re.Match[bytes]) -> bytes:
        n = len(m.group(1))
        h = (vidbytok * (n // len(vidbytok) + 1))[:n].upper().encode()
        return m.group(0).replace(m.group(1), h).replace(m.group(2), h)

    with path.open("r+b") as fh:
        for start, dovzhyna in vikna:
            fh.seek(start)
            bulo = fh.read(dovzhyna)
            novyi = _ID.sub(ident, _DATA.sub(rb"\g<1>19700101000000", bulo))
            if len(novyi) != len(bulo):
                raise ZalyvError("PDF змінив довжину під час правки дати — файл не чіпаю")
            if novyi != bulo:
                fh.seek(start)
                fh.write(novyi)


def zibraty(kadry: Sequence[Path], kudy: Path, *,
            on_kadr: Callable[[int, int], None] | None = None) -> int:
    """Кадри по порядку → один PDF. Повертає кількість сторінок."""
    import pypdfium2 as pdfium

    if not kadry:
        raise ZalyvError("кадрів немає — PDF збирати нема з чого")
    chuzhi = [p.name for p in kadry if p.suffix.lower() not in JPEG]
    if chuzhi:
        raise ZalyvError(f"на Commons іде лише зйомка JPEG без перекодування, а тут ще "
                         f"{len(chuzhi)} інших кадрів (напр. {chuzhi[0]})")
    kudy = Path(kudy)
    kudy.parent.mkdir(parents=True, exist_ok=True)
    chastkovyi = kudy.with_name(kudy.name + ".part")
    pdf = pdfium.PdfDocument.new()
    try:
        vidbytok = hashlib.sha256()
        for i, p in enumerate(kadry, 1):
            w, h, povorot = _kadr(p)
            vidbytok.update(f"{p.name}\0{p.stat().st_size}\0".encode())
            page = pdf.new_page(w, h)
            img = pdfium.PdfImage.new(pdf)
            img.load_jpeg(str(p), pages=[page], inline=False)
            img.set_matrix(pdfium.PdfMatrix().scale(w, h))
            page.insert_obj(img)
            page.gen_content()
            if povorot:
                page.set_rotation(povorot)
            page.close()
            if on_kadr is not None:
                on_kadr(i, len(kadry))
        pdf.save(str(chastkovyi))
        pdf.close()
        _stalyi_khvist(chastkovyi, vidbytok.hexdigest())
    except Exception:
        chastkovyi.unlink(missing_ok=True)
        raise
    finally:
        pdf.close()
    chastkovyi.replace(kudy)
    return len(kadry)
