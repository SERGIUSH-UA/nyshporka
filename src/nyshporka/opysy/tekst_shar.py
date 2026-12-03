"""Опис із текстовим шаром PDF (набраний файл, а не скан) → розмітка сторінок у вигляді виходу рушія друку.

Архів публікує частину описів набраними PDF: ЦДІАК, `files/f.1351op.0001.pdf` чи `f.1325op.0002.pdf`. Текст
там уже є, і хмара рушія друку для таких описів — даремна витрата (рішення дослідника 03.12.2026). Модуль
пише для кожної сторінки ті самі файли, що повертає рушій друку: `NNNN.md` (таблиця HTML), `NNNN.blocks.json`
(рамка таблиці в пікселях рендеру `vl_table.VYSOTA`) і `NNNN.txt` (текст сторінки). Далі все спільне з
машинописом: `vl_table.build` (номери, ланцюжок, дати), нормалізація, пакет, ворота.

Як ділиться сторінка:

1. **Відрізки** — суцільні шматки тексту одного рядка з рамками (PDFium, `count_rects`).
2. **Шапка** — відрізок «Заголовок…» і все, що лежить у його смузі по висоті: підписи колонок бувають у
   кілька рядків («Діловод- / ний / номер», «№№ / з/п»). Підпис, що не назвав ролі сам, приєднується до
   колонки, з якою перетинається по ширині. Сторінка без шапки бере колонки попередньої.
3. **Колонка відрізка.** Підпис шапки стоїть посередині клітинки, а текст назви — від її лівого краю: рядок
   «Штабу» (143–179) ближчий серединою до «Діловодного номера» (106–146), ніж до «Заголовка» (212–294). Тому
   спершу — спільні ліві краї: ≥ `KRAI` відрізків сторінки з тим самим лівим краєм — це колонка, і вся група
   йде туди, куди показує середина її відрізків. Решта (числа посередині клітинки) — за найближчою серединою.
4. **Справа** — відрізок колонки № із числом; усе нижче до наступного номера — її рядок. Текст над першим
   номером сторінки — хвіст справи з попередньої (рядок без номера, `vl_table` доклеює його сам).

Що набраним вважається: на сторінках таблиці є текст (≥ `ZNAKIV_MIN` знаків) і немає зображення на
пів сторінки. Скан із текстовим шаром OCR (зображення на всю сторінку) — не сюди: його шар — чуже машинне
читання, і він іде звичайним шляхом.
"""
from __future__ import annotations

import html
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: Позначка в теці розмітки: розмітку зроблено з текстового шару, а не рушієм друку.
POZNACHKA = "_tekst_shar.json"
#: Знаків на сторінці, щоб вважати її набраною.
ZNAKIV_MIN = 150
#: Частка сторінки під зображенням, з якої сторінка — скан.
ZOBRAZHENNIA = 0.3
#: Скільки відрізків з одним лівим краєм роблять його колонкою; допуск краю (пт).
KRAI = 3
KRAI_DOPUSK = 1.5

#: Ролі колонок за підписом шапки (кожен рядок підпису окремо).
ROLI = [("no", r"^№|поряд"), ("dv", r"д[іi]ло|делопр"), ("title", r"заголов"), ("dates", r"дат"),
        ("folios", r"к[іi]льк|^арк|колич|листов"), ("note", r"прим[іи]т|примеч|зазнач|отметк")]
#: Підписи колонок у розмітці — ті, які розпізнає `vl_table.HEAD`.
NAZVY = {"no": "Порядковий номер", "dv": "Діловодний номер", "title": "Заголовок справи",
         "dates": "Крайні дати", "folios": "Кількість аркушів", "note": "Зазначки"}
#: Номер справи в колонці №: «12», «159а», «3.».
_NOMER = re.compile(r"\d{1,5}\s?[а-яa-z]?\.?")


@dataclass(frozen=True)
class Vidrizok:
    x0: float
    y0: float
    x1: float
    y1: float
    t: str

    @property
    def xc(self) -> float:
        return (self.x0 + self.x1) / 2


@dataclass(frozen=True)
class Storinka:
    w: float
    h: float
    vidrizky: tuple[Vidrizok, ...]
    znakiv: int
    zobrazhennia: float  # найбільша частка сторінки під одним зображенням
    tekst: str = ""  # текст сторінки в порядку PDF: проза — реченнями, а не відрізками


def _chystyi(t: str) -> str:
    # PDFium віддає м'який перенос як \x02 («Діло\x02водний»)
    return t.replace("\x02", "-").replace("\r", " ").replace("\n", " ").replace("\xa0", " ")


def storinky(pdf: Path) -> list[Storinka]:
    """Відрізки тексту й частка зображень кожної сторінки PDF (y — згори вниз, у пунктах)."""
    import pypdfium2 as pdfium
    import pypdfium2.raw as pdfium_c

    out: list[Storinka] = []
    doc = pdfium.PdfDocument(str(pdf))
    try:
        for i in range(len(doc)):
            pg = doc[i]
            w, h = pg.get_size()
            tp = pg.get_textpage()
            vv = []
            for k in range(tp.count_rects()):
                le, bo, ri, to = tp.get_rect(k)
                t = _chystyi(tp.get_text_bounded(le, bo, ri, to))
                if t.strip():
                    vv.append(Vidrizok(le, h - to, ri, h - bo, t))
            zobr = 0.0
            for o in pg.get_objects(max_depth=2):
                if o.type == pdfium_c.FPDF_PAGEOBJ_IMAGE:
                    le, bo, ri, to = o.get_pos()
                    zobr = max(zobr, abs((ri - le) * (to - bo)) / (w * h))
            # `force_this` — сам текстовий ряд сторінки в порядку PDF (без нього PDFium мовчки бере `bounded`)
            syryi = tp.get_text_range(force_this=True)
            tekst = re.sub(r"[ \t]+\n", "\n", syryi.replace("\x02", "-").replace("\r", ""))
            out.append(Storinka(w, h, tuple(vv), tp.count_chars(), zobr, tekst))
            tp.close()
            pg.close()
    finally:
        doc.close()
    return out


def nabranyi(st: Storinka) -> bool:
    return st.znakiv >= ZNAKIV_MIN and st.zobrazhennia < ZOBRAZHENNIA


def ye_shar(pdf: Path, u_tablytsi: tuple[int, int] | None = None) -> bool:
    """Опис набраний: на сторінках таблиці (або на всіх) щонайменше 90 % — з текстом і без скану."""
    if Path(pdf).is_dir() or not Path(pdf).is_file():
        return False
    try:
        ss = storinky(Path(pdf))
    except Exception:  # битий чи зашифрований PDF: просто не текстовий шлях
        return False
    if u_tablytsi:
        ss = ss[u_tablytsi[0] - 1:u_tablytsi[1]]
    return bool(ss) and sum(nabranyi(s) for s in ss) >= 0.9 * len(ss)


# ── сторінка → колонки й рядки ────────────────────────────────────────────────


def _rol(t: str) -> str | None:
    s = t.strip().lower()
    for r, rx in ROLI:
        if re.search(rx, s):
            return r
    return None


def shapka(vv: tuple[Vidrizok, ...] | list[Vidrizok]) -> tuple[list[tuple[str, float, float]], float] | None:
    """Колонки шапки зліва направо — (роль, лівий край, правий край) — і низ шапки; немає шапки — None."""
    kotva = next((v for v in vv if _rol(v.t) == "title" and len(v.t.strip()) < 40), None)
    if kotva is None:
        return None
    vys = kotva.y1 - kotva.y0
    smuha = [v for v in vv if v.y1 > kotva.y0 - 2.5 * vys and v.y0 < kotva.y1 + 2.5 * vys
             and len(v.t.strip()) < 40]
    kol: dict[str, list[float]] = {}
    for v in smuha:
        r = _rol(v.t)
        if r and r not in kol:
            kol[r] = [v.x0, v.x1, v.y1]
    if "no" not in kol or "title" not in kol:
        return None
    for v in smuha:
        if _rol(v.t):
            continue
        # «з/п», «ний», «номер», «арк.» — продовження підпису колонки, з якою найбільше перетин
        best, perety = None, 0.0
        for r, (a, b, _) in kol.items():
            p = min(b, v.x1) - max(a, v.x0)
            if p > perety:
                best, perety = r, p
        if best is not None:
            a, b, y = kol[best]
            kol[best] = [min(a, v.x0), max(b, v.x1), max(y, v.y1)]
    niz = max(y for _, _, y in kol.values())
    return sorted(((r, a, b) for r, (a, b, _) in kol.items()), key=lambda c: c[1]), niz


def _kolonky_vidrizkiv(tilo: list[Vidrizok], kol: list[tuple[str, float, float]]) -> list[str]:
    """Роль колонки кожного відрізка тіла: група за спільним лівим краєм — туди, куди показує середина її
    відрізків; поодинокий — за найближчою серединою підпису шапки."""
    seredyny = [(r, (a + b) / 2) for r, a, b in kol]

    def najblyzhcha(x: float) -> str:
        return min(seredyny, key=lambda c: abs(c[1] - x))[0]

    hrupy: dict[int, list[int]] = defaultdict(list)
    kraii: list[float] = []
    for i, v in enumerate(tilo):
        k = next((j for j, x in enumerate(kraii) if abs(x - v.x0) <= KRAI_DOPUSK), None)
        if k is None:
            kraii.append(v.x0)
            k = len(kraii) - 1
        hrupy[k].append(i)
    roli = [najblyzhcha(v.xc) for v in tilo]
    for idx in hrupy.values():
        if len(idx) < KRAI:
            continue
        # середина групи — медіана серединок, щоб короткі рядки («Штабу») не тягли її вбік
        xs = sorted(tilo[i].xc for i in idx)
        r = najblyzhcha(xs[len(xs) // 2])
        for i in idx:
            roli[i] = r
    return roli


def _zlyty(chastyny: list[str]) -> str:
    """Рядки клітинки в один текст: перенос «Діловод-» + «ний» — без дефіса й пробілу."""
    out = ""
    for c in chastyny:
        c = c.strip()
        if not c:
            continue
        if out.endswith("-") and c[:1].islower() and not out.endswith(" -"):
            out = out[:-1] + c
        else:
            out = f"{out} {c}" if out else c
    return re.sub(r"\s{2,}", " ", out)


def rozmitka(st: Storinka, poperedni: list[tuple[str, float, float]] | None = None
             ) -> tuple[str, dict[str, Any], list[tuple[str, float, float]] | None]:
    """Сторінка → (розмітка HTML, блоки з рамкою таблиці у пікселях `VYSOTA`, колонки для наступної).

    Без шапки й без колонок попередньої — розмітка без таблиці (лише текст сторінки)."""
    from nyshporka.opysy.vl_table import VYSOTA

    vv = sorted(st.vidrizky, key=lambda v: (round(v.y0, 0), v.x0))
    sh = shapka(vv)
    if sh is not None:
        kol, niz = sh
        tilo = [v for v in vv if v.y0 >= niz - 1]
    elif poperedni is not None:
        kol = poperedni
        # номер сторінки над таблицею — геть: самі цифри у верхніх 7 % сторінки
        tilo = [v for v in vv if not (v.y0 < 0.07 * st.h and re.fullmatch(r"\s*-?\s*\d{1,4}\s*-?\s*", v.t))]
    else:
        return f"<div>{html.escape(st.tekst)}</div>", {"blocks": []}, None
    roli = _kolonky_vidrizkiv(tilo, kol)
    poriadok = [r for r, _, _ in kol]
    # Справа — смуга від її номера донизу. Рядок назви буває на пів пункту ВИЩЕ номера своєї справи (інший
    # шрифт: «52» — 106,3, назва — 105,8, ЦДІАК ф.1325 оп.2), тож межа — з допуском на пів рядка.
    nomery = sorted((v for v, r in zip(tilo, roli, strict=True) if r == "no" and _NOMER.fullmatch(v.t.strip())),
                    key=lambda v: v.y0)
    riadky: list[dict[str, list[Vidrizok]]] = [{}] + [{"no": [v]} for v in nomery]
    for v, r in zip(tilo, roli, strict=True):
        if any(v is n for n in nomery):
            continue
        dopusk = (v.y1 - v.y0) / 2
        k = sum(1 for n in nomery if n.y0 <= v.y0 + dopusk)  # 0 — хвіст справи з попередньої сторінки
        riadky[k].setdefault(r, []).append(v)
    if not riadky[0]:
        riadky = riadky[1:]
    tr = ["<tr>" + "".join(f"<td>{NAZVY[r]}</td>" for r in poriadok) + "</tr>"]
    for rd in riadky:
        komirky = []
        for r in poriadok:
            chastyny = sorted(rd.get(r, []), key=lambda v: (round(v.y0, 0), v.x0))
            komirky.append(f"<td>{html.escape(_zlyty([v.t for v in chastyny]))}</td>")
        tr.append("<tr>" + "".join(komirky) + "</tr>")
    s = VYSOTA / st.h
    vsi = [v for v in vv if v.y0 >= (niz - 30 if sh is not None else 0)] or vv
    x0 = min(v.x0 for v in vsi) if vsi else 0.0
    x1 = max(v.x1 for v in vsi) if vsi else st.w
    y0 = (niz - 30) if sh is not None else min((v.y0 for v in tilo), default=0.0)
    y1 = max((v.y1 for v in tilo), default=st.h)
    blocks = {"blocks": [{"label": "table", "bbox": [round(x0 * s), round(max(0.0, y0) * s),
                                                     round(x1 * s), round(y1 * s)]}]}
    return "<table border=1>" + "".join(tr) + "</table>", blocks, kol


def zapysaty(pdf: Path, vl_dir: Path, u_tablytsi: tuple[int, int] | None = None) -> dict[str, Any]:
    """Розмітка всіх сторінок у `vl_dir`; сторінки поза таблицею — лише текстом (там не справи)."""
    vl = Path(vl_dir)
    vl.mkdir(parents=True, exist_ok=True)
    ss = storinky(Path(pdf))
    kol = None
    tablyts = 0
    for i, st in enumerate(ss, 1):
        stem = f"{i:04d}"
        u_tab = u_tablytsi is None or u_tablytsi[0] <= i <= u_tablytsi[1]
        if u_tab:
            md, blocks, kol = rozmitka(st, kol)
            tablyts += md.startswith("<table")
        else:
            md, blocks = f"<div>{html.escape(st.tekst)}</div>", {"blocks": []}
        (vl / f"{stem}.md").write_text(md, encoding="utf-8")
        (vl / f"{stem}.blocks.json").write_text(json.dumps(blocks), encoding="utf-8")
        (vl / f"{stem}.txt").write_text(st.tekst, encoding="utf-8")
    zvit = {"storinok": len(ss), "z_tablytseiu": tablyts, "dzherelo": "pdf_text_layer"}
    (vl / POZNACHKA).write_text(json.dumps(zvit, ensure_ascii=False), encoding="utf-8")
    return zvit


def z_shar(vl_dir: Path) -> bool:
    """Розмітку теки зроблено з текстового шару PDF."""
    return (Path(vl_dir) / POZNACHKA).exists()
