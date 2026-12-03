"""Сторінки опису з PDF → сірі JPEG під читання цілими сторінками (`nysh read <тека>`).

Висота рендера — `TARGET_H`: на ній заміряно таблицю цілих сторінок (`ruled`), і місце справи
(`y`) рахується в пікселях саме цього кадру. Готові сторінки не перерендерюються;
дописуються лише відсутні, запис атомарний.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

TARGET_H = 3100


#: Зображення в теці-джерелі (архів публікує опис кадрами, а не одним файлом).
OBRAZY = (".jpg", ".jpeg", ".png", ".tif", ".tiff")


def _pryrodnyi(p: Path) -> tuple[Any, ...]:
    """Ключ природного порядку: `2.jpg` перед `10.jpg`; числові фрагменти — числа, текст — без регістру.

    Для імен з однаковою кількістю цифр порядок той самий, що й за простим іменем."""
    chastyny = re.split(r"(\d+)", p.name.lower())
    return (*(int(c) if i % 2 else c for i, c in enumerate(chastyny)), p.name)


def obrazy(teka: Path) -> list[Path]:
    """Кадри теки-джерела в природному порядку імен (без підтек)."""
    return sorted((p for p in Path(teka).iterdir() if p.is_file() and p.suffix.lower() in OBRAZY),
                  key=_pryrodnyi)


def _do_8bit(im: Any) -> Any:
    """Сірий 8-бітний кадр; 16-бітні (`I;16*`, `I`) масштабуються, а не обрізаються."""
    import numpy as np
    from PIL import Image

    if im.mode.startswith("I;16") or im.mode in ("I", "F"):
        a = np.asarray(im).astype("float64")
        top = 65535.0 if a.max() <= 65535.0 else float(a.max())
        if im.mode in ("I", "F") and a.max() <= 255.0:
            top = 255.0
        return Image.fromarray(np.clip(a * 255.0 / top, 0, 255).round().astype("uint8"), "L")
    return im.convert("L")


def _zberehty(im: Any, out: Path, target_h: int | None = None) -> None:
    """JPEG через тимчасовий файл і `replace`: перерваний запис не лишає напівготової сторінки."""
    from PIL import Image

    if target_h is not None:
        w, h = im.size
        im = im.resize((max(1, round(w * target_h / h)), target_h), Image.Resampling.LANCZOS)
    tmp = out.with_name(f".{out.stem}.tmp")
    try:
        im.save(tmp, format="JPEG", quality=88)
        tmp.replace(out)
    finally:
        tmp.unlink(missing_ok=True)


#: Кадр — розворот, коли ширина більша за висоту в стільки разів (як `pack_dir.is_spread`).
ROZVOROT = 1.2
#: Де шукати згин: середня смуга кадру (частки ширини).
ZHYN_SMUHA = (0.42, 0.58)
#: Найбільша частка рядків, які знак зачіпає в колонці згину: більше — просвіту немає, кадр не ріжеться. Шум
#: краю аркуша на справжньому згині — до 0,03 (ЦДІАК ф.1379 оп.1); колонка тексту таблиці — від 0,4.
ZHYN_CHORNYLO = 0.05
#: Темна смуга згину — темніша за цю частку медіанної яскравості середньої смуги.
ZHYN_TEMNA = 0.6


def zhyn(im: Any) -> int | None:
    """x згину розвороту в середній смузі кадру (рядки 10–90 % висоти), двома ступенями.

    1. **Темна смуга** між сторінками (фон сканера, тінь згину): найтемніша колонка, згладжена на ~0,5 %
       ширини, темніша за `ZHYN_TEMNA` медіани смуги. Лінія таблиці тонка й після згладжування світла.
       ЦДІАК ф.1346 оп.1: смуга 46–71 при медіані 160–195.
    2. **Просвіт без знаків**, коли темної смуги немає (ф.1379 оп.1): колонка, біля якої (±0,33 % ширини)
       рядок не має знака — різкого перепаду яскравості. З колонок, де рядків зі знаком не більше
       `ZHYN_CHORNYLO`, береться найближча до середини — не найпорожніша і не з найширшої смуги:
       порожні колонки аркушів і «Зазначки» лівої сторінки теж просвіт, і ширший за згин (ф.1379, кадр 17:
       89 px проти 40, кадр 16 — згин 11 px), а різ по них віддав би номери аркушів правій половині.
       Найсвітліша колонка просвітом не є: колонка № машинопису майже порожня, і різ ішов крізь номери
       («148.», ф.1346, кадр 19).

    Кадр не розворот або ні смуги, ні просвіту (широка таблиця на одній сторінці) — None."""
    import numpy as np

    a = np.asarray(im.convert("L")).astype(np.int16)
    h, w = a.shape
    if w <= ROZVOROT * h:
        return None
    tilo = a[int(0.1 * h):int(0.9 * h)]
    x0, x1 = int(ZHYN_SMUHA[0] * w), int(ZHYN_SMUHA[1] * w)
    k = max(3, w // 200)
    yaskravist = np.convolve(tilo.mean(axis=0), np.ones(k) / k, mode="same")[x0:x1]
    i = int(np.argmin(yaskravist))
    if yaskravist[i] < ZHYN_TEMNA * float(np.median(yaskravist)):
        return i + x0
    perepad = np.zeros(tilo.shape, dtype=bool)
    perepad[:, 1:] |= np.abs(np.diff(tilo, axis=1)) > 70
    perepad[1:, :] |= np.abs(np.diff(tilo, axis=0)) > 70
    r = max(3, w // 300)
    # знак у вікні ±r навколо колонки — через кумулятивну суму по рядку
    cs = np.pad(np.cumsum(perepad.astype(np.int32), axis=1), ((0, 0), (1, 0)))
    lo = np.clip(np.arange(w) - r, 0, w)
    hi = np.clip(np.arange(w) + r + 1, 0, w)
    zachepleno = ((cs[:, hi] - cs[:, lo]) > 0).mean(axis=0)[x0:x1]
    kandydaty = np.flatnonzero(zachepleno <= ZHYN_CHORNYLO) + x0
    if not len(kandydaty):
        return None
    return int(kandydaty[np.argmin(np.abs(kandydaty - w / 2))])


def rozvoroty(teka: Path) -> bool:
    """Більшість сторінок теки — розвороти."""
    from PIL import Image

    kadry = [p for p in Path(teka).glob("*.jpg") if p.stem.isdigit()]
    rozv = 0
    for p in kadry:
        with Image.open(p) as im:
            rozv += im.width > ROZVOROT * im.height
    return bool(kadry) and rozv > len(kadry) / 2


def rozrizaty(vid: Path, kudy: Path) -> dict[str, Any]:
    """Сторінки `NNNN.jpg` → `kudy`: розворот — дві половини `NNNN_0.jpg` (ліва) і `NNNN_1.jpg` (права) за
    згином, решта — ціла `NNNN.jpg` (жорстке посилання, інакше копія). Висота половин та сама, тож місце
    справи (`y`) у половині — те саме, що в кадрі.

    Навіщо: рушій друку на розвороті машинопису вигадує праву сторінку — повторює рядки, плутає номери,
    зсуває клітинки (ЦДІАК ф.1346 оп.1 і ф.1379 оп.1: 133 справи з 191 і 205 з 369). Готове не
    переробляється."""
    import os
    import shutil

    from PIL import Image

    kudy = Path(kudy)
    kudy.mkdir(parents=True, exist_ok=True)
    rizano, tsili, bez_zhynu = 0, 0, []
    for p in sorted(x for x in Path(vid).glob("*.jpg") if x.stem.isdigit()):
        if (kudy / f"{p.stem}_0.jpg").exists() and (kudy / f"{p.stem}_1.jpg").exists():
            rizano += 1
            continue
        if (kudy / p.name).exists():
            tsili += 1
            continue
        with Image.open(p) as raw:
            im = raw.convert("L")
        x = zhyn(im)
        if x is None:
            if im.width > ROZVOROT * im.height:
                bez_zhynu.append(p.stem)
            try:
                os.link(p, kudy / p.name)
            except OSError:
                shutil.copy2(p, kudy / p.name)
            tsili += 1
            continue
        _zberehty(im.crop((0, 0, x, im.height)), kudy / f"{p.stem}_0.jpg")
        _zberehty(im.crop((x, 0, im.width, im.height)), kudy / f"{p.stem}_1.jpg")
        rizano += 1
    return {"rozvorotiv": rizano, "tsilykh": tsili, "bez_zhynu": bez_zhynu}


def render(pdf: Path, out_dir: Path, *, target_h: int = TARGET_H, force: bool = False) -> dict[str, Any]:
    """PDF чи тека кадрів → `<out_dir>/NNNN.jpg` (з 1).

    Готове пропускається, лише коли є рівно стільки сторінок, скільки в джерелі; інакше дописуються
    відсутні (`force` — усі). У результаті `warnings` (якщо є): багатосторінковий TIFF, зайві файли."""
    import pypdfium2 as pdfium

    d = Path(out_dir)
    ye_stor = {int(p.stem) for p in d.glob("*.jpg") if p.stem.isdigit()} if d.exists() else set()
    warnings: list[str] = []
    if Path(pdf).is_dir():
        from PIL import Image, ImageOps

        kadry = obrazy(Path(pdf))
        n = len(kadry)
        if not force and ye_stor == set(range(1, n + 1)) and len(list(d.glob("*.jpg"))) == n:
            return {"skip": "сторінки вже є", "pages": n}
        d.mkdir(parents=True, exist_ok=True)
        for i, k in enumerate(kadry, 1):
            if i in ye_stor and not force:
                continue
            with Image.open(k) as raw:
                nf = int(getattr(raw, "n_frames", 1))
                if nf > 1:
                    warnings.append(f"{k.name}: {nf} кадрів у файлі, взято перший")
                im = _do_8bit(ImageOps.exif_transpose(raw))
            _zberehty(im, d / f"{i:04d}.jpg", target_h)
        res: dict[str, Any] = {"pages": n, "mode": "images"}
    else:
        doc = pdfium.PdfDocument(str(pdf))
        try:
            n = len(doc)
            if not force and ye_stor == set(range(1, n + 1)) and len(list(d.glob("*.jpg"))) == n:
                return {"skip": "сторінки вже є", "pages": n}
            d.mkdir(parents=True, exist_ok=True)
            for i in range(n):
                if i + 1 in ye_stor and not force:
                    continue
                pg = doc[i]
                _, h = pg.get_size()
                im = pg.render(scale=target_h / h).to_pil().convert("L")
                pg.close()
                _zberehty(im, d / f"{i + 1:04d}.jpg")
        finally:
            doc.close()
        res = {"pages": n, "mode": "page"}
    zaivi = len(list(d.glob("*.jpg"))) - n
    if zaivi > 0:
        warnings.append(f"у {d} на {zaivi} jpg більше, ніж сторінок у джерелі (лишилось від іншого джерела?)")
    if warnings:
        res["warnings"] = warnings
    return res
