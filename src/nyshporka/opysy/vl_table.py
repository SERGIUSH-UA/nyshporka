"""Машинописний опис, прочитаний рушієм друку (PaddleOCR-VL, `nysh cloud go --print
--not-an-edition`) → таблиця справ.

Вхід — тека виходу VL опису: `NNNN.md` (сторінка розмітки, таблиця — HTML з `rowspan`/`colspan`)
і `NNNN.blocks.json` (блоки з рамками). Розбір:

1. **Таблиця** розгортається в сітку; клітинка, що лише продовжує об'єднану, у даних не
   повторюється (інакше номер чи дата впали б у кілька справ).
2. **Колонки** — за друкованими підписами шапки («Порядковий номер», «Заголовок…», «Дати…»,
   «Кількість аркушів»); кожна колонка № відкриває свій бік розвороту. Проста таблиця без
   підписів (шапка — лише номери колонок «1 2 3 …») — один бік, клітинки розбираються за
   вмістом. Сторінка без шапки бере розкладку попередньої з тим самим числом колонок.
3. **Справа** — рядок із номером; без номера — продовження назви попередньої справи того самого
   боку (VL губить порожні клітинки й зсуває решту, тож клітинки беруться за вмістом).
4. **Номери** — прочитані VL (колонку номерів рушій читає майже без хиб): підтверджений —
   сусід іде впритул; номер, що повторює попередній, — літерна справа, якій рушій загубив
   літеру («186а»), без підтвердження; номер 1 після довгого ряду — новий розділ опису.
5. **Місце справи на сторінці.** VL дає ОДНУ рамку на всю таблицю. Тіло рамки ділиться між
   справами сторінки пропорційно оцінці висоти (max(1, ⌈довжина назви / `ZNAKIV`⌉) рядків),
   шапка — `SHAPKA` рядка, смуга — із запасом `ZAPAS` px угору (`mistse=vl`). Замір 24.11.2026
   (ДАХмО ф.17 оп.1, проти місця з другого рушія): смуга накриває справу в 95 % випадків.
   Ворота пакета вимагають лише прив'язки до сторінки, а смуга — орієнтир для ока.

Колонки TSV — `KOLONKY`. `y` — пікселі рендеру сторінки (`VYSOTA`). Числа — машинне читання,
НЕ звірене оком.
"""
from __future__ import annotations

import csv
import html
import json
import math
import re
from collections import Counter
from collections.abc import Callable
from html.parser import HTMLParser
from itertools import pairwise
from pathlib import Path
from typing import Any

#: Висота рендеру сторінки для рушія друку (сірий JPEG).
VYSOTA = 2400
#: Знаків назви на рядок таблиці, рядків шапки, запас угору (px) — для смуги справи (замір 24.11).
ZNAKIV = 40
SHAPKA = 1.0
ZAPAS = 60

#: Ролі колонок за друкованими підписами шапки: українська форма 1967 р. і російська 1954 р.
#: «Старый архивный №», «Делопроизводственный №» — підписи форми № 4: VL буває повторює рядок шапки, і без них
#: він ставав справою «1» («1 | Старин архивни | Делопроизводственный №»), а справжня №1 — літерною «1а» (ДАВіО ф.606).
HEAD = [("no", r"поряд|порядк"), ("dv", r"д[іи]л?ов|д[іи]лов|дiлов|^делопроизв\w*\W*$"),
        ("old", r"^стар\w*\s+арх\w*\W*$"),
        ("title", r"заголов|заголо|зберіг|збериг"),
        ("dates", r"дати|^даты|крайн|почат"),
        ("folios", r"к[іi]ль|^количество л|арку|apky|apkу|aркуш"),
        ("note", r"зазнач|3а3н|3a3н|зазна|^отметки$")]
#: Літери, які рушій плутає з цифрами в номерах.
TR = str.maketrans({"I": "1", "l": "1", "і": "1", "O": "0", "О": "0", "о": "0", "З": "3", "з": "3"})

KOLONKY = ["opys", "no", "title", "end", "year_from", "year_to", "folios", "src_page",
           "page", "part", "row", "y", "no_src", "confirmed", "no_read", "no_span", "no_old",
           "golos", "mistse"]


def _bez_latex(t: str) -> str:
    """Номер у LaTeX-обгортці з цифровим індексом — сам номер: «$ 721^{{2}} $» → «721» (ДАВіО ф.200
    оп.1, кадр 81). Літерний індекс («$ ^{a} $») розбирає `_split` — тут не чіпається."""
    return re.sub(r"^\$\s*(\d{1,5})\s*\^\s*\{+\s*\d?\s*\}+\s*\$$", r"\1", t)


def num(t: str) -> int | None:
    # «I 53» — машинописна одиниця літерою з пробілом (ЦДІАК ф.49 оп.2, стор. 24: №153–163 губились)
    s = re.sub(r"^([Il1])\s+(?=\d)", r"\1", _bez_latex(t.strip())).translate(TR)
    s = re.sub(r"(?<=\d)\s*\^\s*(?=\d)", "0", s)  # «5^5» — 505: нуль, прочитаний як «^» (ДАВіО ф.7 оп.2)
    m = re.fullmatch(r"[^\d]{0,2}(\d{1,5})[а-яa-z]?[^\d]{0,2}", s)
    return int(m.group(1)) if m else None


# ── таблиця сторінки ─────────────────────────────────────────────────────────


def _span(v: str | None) -> int:
    """rowspan/colspan з розмітки; нечислове чи менше 1 — як 1."""
    try:
        return max(1, int(str(v or "1").strip()))
    except ValueError:
        return 1


class _Tables(HTMLParser):
    """Усі `<table>` сторінки: [[(текст, rowspan, colspan)…] рядок…] таблиця…"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[tuple[str, int, int]]]] = []
        self._cell: list[str] | None = None
        self._span = (1, 1)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "table":
            self.tables.append([])
        elif tag == "tr" and self.tables:
            self.tables[-1].append([])
        elif tag in ("td", "th") and self.tables and self.tables[-1]:
            self._cell = []
            self._span = (_span(a.get("rowspan")), _span(a.get("colspan")))

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._cell is not None:
            text = re.sub(r"\s+", " ", "".join(self._cell)).strip()
            self.tables[-1][-1].append((text, *self._span))
            self._cell = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def grid(rows: list[list[tuple[str, int, int]]]) -> list[list[tuple[str, bool]]]:
    """Сітка таблиці: [(текст, перша_клітинка)] — продовження об'єднаної несе той самий
    текст із `False`."""
    out: list[list[tuple[str, bool]]] = []
    carry: dict[tuple[int, int], str] = {}
    for r, row in enumerate(rows):
        line: list[tuple[str, bool]] = []
        c = 0
        cells = iter(row)
        while True:
            while (r, c) in carry:
                line.append((carry.pop((r, c)), False))
                c += 1
            cell = next(cells, None)
            if cell is None:
                break
            text, rs, cs = cell
            for k in range(cs):
                line.append((text, k == 0))
                for dr in range(1, rs):
                    carry[(r + dr, c + k)] = text
            c += cs
        while (r, c) in carry:
            line.append((carry.pop((r, c)), False))
            c += 1
        out.append(line)
    return out


def _role(text: str) -> str | None:
    t = text.lower()
    for role, rx in HEAD:
        if re.search(rx, t):
            return role
    return None


def layout(g: list[list[tuple[str, bool]]]) -> tuple[list[dict[str, int]], int]:
    """Боки розвороту з ролями колонок і індекс першого рядка даних (шапка — рядки згори з
    підписами ролей; бік починається колонкою `no`)."""
    width = max((len(r) for r in g), default=0)
    roles: dict[int, str] = {}
    body = 0
    for i, row in enumerate(g[:4]):
        # підпис колонки короткий, назва справи — ні: інакше «…о порядке представлений к наградам» з першої
        # справи ставав підписом «Порядковий», колонка № зсувалась праворуч, і номери сторінки губились
        # (ЦДІАК ф.1379 оп.1, кадр 21). Число в першій клітинці ознакою не є: другий рядок шапки буває
        # з номером колонки («1 | Старый архивный | Делопроизводственный №», ДАВіО ф.606)
        found = {c: r for c, (t, _) in enumerate(row) if len(t) <= 60 and (r := _role(t))}
        # рядок шапки має хоч один власний підпис: клітинка шапки, об'єднана вниз («Зазначки» на rowspan
        # у три рядки справ), рядки справ шапкою не робить (ЦДІАК ф.1379 оп.1, кадр 26: справи 225–227)
        if not found or (i and not any(row[c][1] for c in found)):
            break
        for c, r in found.items():
            roles.setdefault(c, r)
        body = i + 1
    if not roles:
        return [], 0
    starts = sorted(c for c, r in roles.items() if r == "no")
    titles = sorted(c for c, r in roles.items() if r == "title")
    if starts and len(titles) > len(starts):
        # підпис «Порядковий номер» одного боку не прочитався, а заголовок — так: колонка №
        # стоїть на тому самому відступі від заголовка
        shift = titles[0] - starts[0]
        for t in titles[len(starts):]:
            if t - shift > starts[-1]:
                starts.append(t - shift)
    if not starts:
        starts = [0]
    sides = []
    for k, s in enumerate(starts):
        e = starts[k + 1] if k + 1 < len(starts) else width
        side = {"no": s}
        for c in range(s, e):
            r = roles.get(c)
            if r and r not in side:
                side[r] = c
        sides.append(side)
    return sides, body


def _no_livishe(g: list[list[tuple[str, bool]]], body: int, sides: list[dict[str, int]]) -> None:
    """Номери справ стоять на колонку лівіше від підпису «Порядковий номер»: шапка, яку прочитав VL, має
    зайву колонку зліва («Сп | Порядковый номер | …»), а рядки — ні. Тоді колонка № першого боку — та, що
    лівіше: у більшості (≥ 60 %, хоча б два) рядків даних, де вона непорожня, там число, а в колонці під
    підписом — ні. Інакше номери сторінки губились (ЦДІАК ф.1346 оп.1, кадр 22: 188–191)."""
    if not sides or sides[0]["no"] < 1:
        return
    s = sides[0]["no"]
    dani = [r for r in g[body:] if len(r) > s and r[s - 1][1] and r[s - 1][0].strip()]
    tam = [r for r in dani if num(r[s - 1][0].strip()) is not None and num(r[s][0].strip()) is None]
    if len(tam) >= 2 and len(tam) >= 0.6 * len(dani):
        sides[0]["no"] = s - 1


def _zrostaiucha(a: list[int]) -> list[int]:
    """Найдовша строго зростаюча підпослідовність (рядки шапки короткі — квадратична досить)."""
    best: list[list[int]] = []
    for i, x in enumerate(a):
        kand = [best[j] for j in range(i) if a[j] < x]
        best.append([*max(kand, key=len, default=[]), x])
    return max(best, key=len, default=[])


def _nomery_kolonok(g: list[list[tuple[str, bool]]]) -> int | None:
    """Шапка з самих номерів колонок («1 2 3 4 5 6») у перших двох рядках: індекс першого
    рядка даних за нею, інакше None.

    VL читає таку шапку з вадами, і через них сторінка губилась цілком (ДАВіО ф.5 оп.3: 18
    сторінок із 56, 557 справ із 826): склеює дві клітинки («2\\n4»), губить номер порожньої
    колонки («1 2 3 6») або домішує сусіднє число («2 3 24 6»). Тому клітинки діляться на
    числа, і досить, щоб зростаючий ряд номерів колонок (до 12) покривав ≥ 70 % чисел рядка.
    Рядок даних сюди не потрапляє: у ньому є назва, а тут кожне число — одна-дві цифри.
    🔴 Ряд починається з 1 або 2: шапка «3 4 5 6» — права сторінка розвороту без колонки №, і
    якби її взяти, назви справ сторінки приклеїлись би до останньої справи попередньої (ЦДІАК
    ф.49 оп.2, стор. 112 → справа 995)."""
    for i, row in enumerate(g[:2]):
        chysla = [x for t, first in row if first for x in t.split()]
        if len(chysla) < 2 or not all(re.fullmatch(r"\d{1,2}", x) for x in chysla):
            continue
        n = _zrostaiucha([int(x) for x in chysla if int(x) <= 12])
        if n and n[0] in (1, 2) and len(n) >= max(2, 0.7 * len(chysla)) and (len(n) > 2 or n[-1] - n[0] <= 3):
            return i + 1
    return None


def _persha_chysla(g: list[list[tuple[str, bool]]]) -> bool:
    """Рядки таблиці починаються переважно з числа (≥ 60 % рядків, хоча б два). Береться перша
    НЕПОРОЖНЯ клітинка рядка: у формі № 4 перші колонки («Порядковий №», «Старий архівний №»)
    машинопис лишає порожніми, а номер справи стоїть у третій (ДАВіО ф.5 оп.3). Рядок, чия перша
    непорожня клітинка лише продовжує об'єднану згори (номер справи з `rowspan`), не рахується:
    інакше другий рядок назви тієї самої справи йшов би за «не число» (ДАХмО ф.17 оп.2, стор. 50)."""
    persha = []
    for r in g:
        c = next(((t.strip(), first) for t, first in r if t.strip()), None)
        if c is not None and c[1]:
            persha.append(c[0])
    if len(persha) >= 2 and sum(num(t) is not None for t in persha) >= 0.6 * len(persha):
        return True
    return _kolonka_nomeriv(g)


def _kolonka_nomeriv(g: list[list[tuple[str, bool]]]) -> bool:
    """Одна з перших трьох колонок — колонка номерів: її непорожні клітинки (≥ 3) переважно (≥ 60 %)
    числа, а праворуч від числа в тому самому рядку — назва (≥ 6 літер). Так розпізнається сторінка,
    де назва справи займає кілька рядків таблиці без об'єднаних клітинок: рядків із номером там
    лише кожен четвертий-п'ятий, і частка за першою непорожньою клітинкою рядка її відкидала (ДАВіО
    ф.200 оп.1, кадр 81: справи 721–728). Покажчик сіл (номери справ без назв праворуч) — не таблиця."""
    width = max((len(r) for r in g), default=0)
    for c in range(min(3, width)):
        klitynky = [(r, r[c][0].strip()) for r in g if len(r) > c and r[c][1] and r[c][0].strip()]
        z_nazvoiu = [t for r, t in klitynky if num(t) is not None
                     and any(first and len(re.findall(r"[^\W\d_]", x)) >= 6 for x, first in r[c + 1:])]
        if len(klitynky) >= 3 and len(z_nazvoiu) >= 2 and len(z_nazvoiu) >= 0.6 * len(klitynky):
            return True
    return False


_MONTH = re.compile(r"(?:янв|фев|мар|апр|ма[яй]|июн|июл|ион|авг|сен|окт|ноя|дек|сiч|січ|лют|бер|"
                    r"кві|тра|чер|лип|сер|вер|жов|лис|гру)", re.I)


def _is_date(t: str) -> bool:
    return bool(_MONTH.search(t) or re.search(r"1[6-9]\d\d", t.translate(TR))) and len(t) < 60


def _starts_case(t: str) -> bool:
    return bool(re.match(r"(?:По|О|Об|Дело|Дѣло|Переписка|Сведения|Ведомост|Список|Журнал|Рапорт|"
                         r"Отчет)", t))


#: «То же …» / «Те саме …» — назва справи, що повторює попередню (VL пише й латиницею: «To me»). З роком
#: така клітинка схожа на дату й губилась разом зі справою (ЦДІАК ф.49 оп.2, №2872–2908: «То же за 1730 г.»).
#: Письмо буває змішане — «To же» (латинські T, o), «То ме»: інакше «To же за 1898 г.» ішов у дати, і справи
#: 530–540 зливались із попередньою як уривки дат (ДАВіО ф.7 оп.2, стор. 49).
#: «То не» — «То же», де VL прочитав «ж» як «н» (ДАВіО ф.468 оп.2, №11 «То не г.1»: без назви справа губилась).
_TO_ZHE = re.compile(r"\s*(?:[тt][оo]\s*[жmмн][еe]|тоже|те\s*саме|те\s*ж)\b", re.I)

#: Заголовок року між справами машинопису («1797 год», «I847 год») у колонці назви чи дат — не дата справи.
#: VL дає його рядком таблиці без номера, і він доклеювався до дат попередньої справи («26 июля 1795 г.
#: 1796 год» — рік кінця 1796 замість 1795), а над шапкою сторінки ставав «датою» рядка з номером сторінки:
#: той ішов за справу з порожньою назвою (ДАВіО ф.799 оп.1, стор. 6, 17, 18, 22: «справи» 2, 6, 4, 21).
#: Дата справи в машинописі — «1797 г.», не «год».
#: Одиницю машинопис бив літерою I і посеред року («I8I5 год», ДАВіО ф.606).
_ROK_ZAHOLOVOK = re.compile(r"\s*[1I]\s?[6-9][\dI]{2}\s*(?:год|годы|г[оo]д|рік|роки)\.?\s*", re.I)
#: «127. Приказы …» — номер справи з крапкою й назва з великої літери в одній клітинці.
_NOMER_I_NAZVA = re.compile(r"(\d{1,5})\s*\.\s+([А-ЯЁІЇЄҐѢ].*)$", re.S)
#: Шум у колонці № на місці літерного номера: VL читає «5а» як «На» (ДАВіО ф.799 оп.1, стор. 2).
_LITERNYI_SHUM = re.compile(r"\S{0,2}[абвгab]")


def _split(row: list[tuple[str, bool]], lo: int, hi: int) -> dict[str, Any]:
    """Клітинки одного боку розвороту за ВМІСТОМ: номер — перше число до назви; дата — місяць
    або рік; аркуші — число після дати."""
    out: dict[str, Any] = {"no": None, "no_raw": "", "old": "", "title": [], "dates": [],
                           "folios": [], "shum": ""}
    for c in range(lo, min(hi, len(row))):
        text, first = row[c]
        # літеру номера VL пише верхнім індексом LaTeX: «322 $ ^{a} $» — це «322a»
        t = re.sub(r"\s*\$\s*\^\s*\{?\s*([^\W\d_])\s*\}?\s*\$", r"\1", text).strip()
        # нуль усередині номера VL буває читає як «^»: «5^5» — це 505 (ДАВіО ф.7 оп.2, стор. 47: №505–509
        # лишались без номера й липли до №504)
        t = re.sub(r"(?<=\d)\s*\^\s*(?=\d)", "0", _bez_latex(t))
        if not first or not t:
            continue
        if _ROK_ZAHOLOVOK.fullmatch(t):
            out["rik"] = True
            continue
        n = num(t)
        if (n is None and out["no"] is None and not out["title"] and not out["dates"]
                and (m := _NOMER_I_NAZVA.match(t)) and len(re.findall(r"[^\W\d_]", m.group(2))) >= 6):
            # номер і назва в одній клітинці, яку VL об'єднав через колонки («127. Приказы …», ЦДІАК
            # ф.1379 оп.1, кадр 19): номер — окремо, решта — назва
            out["no"], out["no_raw"] = int(m.group(1)), f"{m.group(1)}."
            out["title"].append(m.group(2))
            continue
        if n is not None and out["no"] is None and not out["title"] and not out["dates"]:
            out["no"] = n
            out["no_raw"] = t
        elif (n is None and out["no"] is None and not out["title"] and not out["dates"] and not out["shum"]
              and len(t) <= 3 and re.search(r"[^\W\d_]", t) and not _MONTH.search(t)):
            out["shum"] = t  # колонка № прочитана як літери («На» замість «5а») — див. `_okrema_sprava`
        elif (out["no"] is not None and not out["old"] and not out["title"] and not out["dates"]
              and re.search(r"\d", t) and len(t) <= 12 and not _is_date(t) and not _TO_ZHE.match(t)):
            out["old"] = t
        elif (n is not None and out["title"] and not out["dates"] and re.fullmatch(r"\d{4}", t)
              and 1600 <= n <= 2030
              and any(row[k][1] and num(row[k][0].strip()) is not None
                      for k in range(c + 1, min(hi, len(row))))):
            out["dates"].append(t)  # рік без місяця після назви, а за ним ще число (аркуші)
        elif n is not None and (out["dates"] or out["title"]):
            if re.search(r"\d", t):
                out["folios"].append(t)
        elif not out["title"] and _TO_ZHE.match(t):
            out["title"].append(t)
        elif _is_date(t) and not (len(re.findall(r"[^\W\d_]", t)) > 25):
            out["dates"].append(t)
        elif len(re.findall(r"[^\W\d_]", t)) >= 6:
            out["title"].append(t)
    return out


_KYR = re.compile(r"[А-Яа-яЁёІіЇїЄєҐґѢѣ]")
#: Початок засвідчувального напису: «В даний розділ опису внесено…», «В настоящую опись внесено…»,
#: «Внесено на підставі акту…», «Итого…», «Разом…», «Літерні номери — немає», «Опис склав», «СХВАЛЕНО».
#: Слово після «В» буває прочитане криво («В дачий розділ опису»), тому — будь-яке.
_ZASVIDCHENNIA = re.compile(r"(?:в\s+\w{2,10}\s+(?:оп[иа]с|розд)|внесено\b|итого\b|всего\b|"
                            r"разом\b|усього\b|всього\b|л[іи]терн\w*\s+номер|пропущен\w*\s+номер|"
                            r"опис\w*\s+склав|опись\s+составил|схвалено\b|одобрено\b|перев[іи]рено\b|"
                            r"проверено\b|"
                            # написи старих описів (ДАВіО ф.5, ф.7, ф.12): «Под литером дела…» («питером» —
                            # так VL), «Отсутствуют ед. хр.», «Выбыли дела», «Дважды дописаны», «Дописано
                            # дело №…», «Опись перепечатана / усовершенствована», «Пропущены №№»
                            r"под\s+\w?итер|отсутству\w*\b|выбыл\w*\s+дел|дважды\s+\w+|дописан\w*\s+дел|"
                            r"опис\w*\s+(?:пере|усоверш|удосконал|подготов)|пропущен\w*\s+№)", re.I)


def _do_zasvidchennia(g: list[list[tuple[str, bool]]]) -> list[list[tuple[str, bool]]]:
    """Рядки таблиці до засвідчувального напису. Машинопис ставить напис у ту саму таблицю після
    останньої справи, і VL дає його рядками без номера: вони ставали «справами без номера» (ДАВіО ф.5
    оп.3, стор. 57), а на ф.7 оп.2, стор. 51 зводили частку рядків із номером до 6 з 12 — і сторінка з
    №558–562 губилась цілком. Напис — рядок, чия перша непорожня клітинка — засвідчувальна фраза,
    а не номер."""
    for i, r in enumerate(g):
        t = next((t.strip() for t, first in r if first and t.strip()), "")
        if t and num(t) is None and _ZASVIDCHENNIA.match(t):
            return g[:i]
    return g


def _nomer_ryadka(t: str) -> int | None:
    """Рядок тексту — сам номер справи («1785», «I44», «144a», «## 340»), без назви; інакше None."""
    t = re.sub(r"^#+\s*", "", t).strip()
    if len(re.findall(r"[^\W\d_]", t)) > 2:
        return None
    m = re.fullmatch(r"(\d{1,5})\s*[а-вa-b]?\.?", t.translate(TR))
    return int(m.group(1)) if m else None


def tekst_records(md: str) -> list[dict[str, Any]]:
    """Справи сторінки, яку VL віддав текстом, а не таблицею: номер — окремим рядком, за ним назва.

    Обережно, бо в тексті немає колонок: номер відкриває справу, лише коли йде за попереднім (крок 0–3,
    0 — літерна справа) або, перший на сторінці, коли за ним стоїть назва; решта чисел — аркуші чи
    номер сторінки, і їх відкинуто. Рядок з великої літери після рядка, що скінчився крапкою, — справа,
    якій VL загубив номер (номер поставить ланцюжок). Текст до першої справи з малої літери — хвіст
    попередньої сторінки. Рядок, де латиниці більше, ніж кирилиці, — рукописна вставка, яку рушій друку
    прочитав латиницею («Cnucos pereii»): геть. Аркуші не беруться — VL кладе їх стовпчиком у кінці."""
    lines = [s for s in (re.sub(r"^#+\s*", "", ln).strip()
                         for ln in html.unescape(re.sub(r"<[^>]+>", " ", md)).splitlines()) if s]
    recs: list[dict[str, Any]] = []
    ostannii: int | None = None
    kinets_rechennia = True
    for i, ln in enumerate(lines):
        n = _nomer_ryadka(ln)
        if n is not None:
            dali = next((x for x in lines[i + 1:i + 3] if _nomer_ryadka(x) is None), "")
            if ((ostannii is None and len(_KYR.findall(dali)) >= 6)
                    or (ostannii is not None and 0 <= n - ostannii <= 3)):
                recs.append({"no": n, "no_raw": re.sub(r"^#+\s*", "", ln), "old": "", "title": [],
                             "dates": [], "folios": [], "lantsiuzhok": ostannii is not None})
                ostannii = n
                kinets_rechennia = False
            continue
        if 2 * len(_KYR.findall(ln)) < len(re.findall(r"[^\W\d_]", ln)):
            # кирилиці менше половини літер: рукописна вставка, прочитана латиницею чи грецькою
            # («Cnucos pereii», «ΠΕΡΕΒΙΡΕΗΟ»)
            continue
        # номер і назва одним рядком: «1935 Письма Земецкого … за 1765-66 гг. 4»
        m = re.match(r"((?:[Il1]\s?)?\d{1,5}(?:\s?[а-вa-b](?![^\W\d_]))?)\.?\s+(\S.*)$", ln)
        if m and (n := _nomer_ryadka(m.group(1))) is not None and len(_KYR.findall(m.group(2))) >= 3 and (
                (ostannii is not None and 0 <= n - ostannii <= 3)
                or (ostannii is None and m.group(2)[:1].isupper() and len(_KYR.findall(m.group(2))) >= 6)):
            nazva, fol = m.group(2).strip(), []
            if (f := re.search(r"(?<=[^\d\s])\s+(\d{1,4})$", nazva)) and re.search(r"г\.?\s+\d{1,4}$", nazva):
                nazva, fol = nazva[:f.start()].strip(), [f.group(1)]
            recs.append({"no": n, "no_raw": m.group(1), "old": "", "title": [nazva], "dates": [],
                         "folios": fol, "lantsiuzhok": ostannii is not None})
            ostannii = n
            kinets_rechennia = nazva.endswith(".")
            continue
        if _ROK_ZAHOLOVOK.fullmatch(ln):
            continue  # заголовок року між справами — не дата попередньої справи
        if _ZASVIDCHENNIA.match(ln):
            # засвідчувальний напис розділу чи опису — далі справ на сторінці немає. Інакше напис ставав
            # «справою без номера» і збивав ланцюжок (ДАХмО ф.17 оп.2, стор. 23: №72–74 → 14–16)
            break
        litery = len(re.findall(r"[^\W\d_]", ln))
        if litery < 3:
            continue
        if _is_date(ln) and litery <= 6 and recs and not recs[-1].get("cont"):
            recs[-1]["dates"].append(ln)
            continue
        nova = kinets_rechennia and ln[:1].isupper()
        if not recs:
            # хвіст попередньої сторінки теж буває з великої («Потоцкому за 1790 г.») — справою без
            # номера стає лише довгий рядок
            nova = nova and litery >= 20
            recs.append({"no": None, "title": [ln], "dates": [], "folios": [],
                         **({"lost_no": True} if nova else {"cont": True})})
        elif nova and (recs[-1]["title"] or recs[-1].get("no") is None):
            recs.append({"no": None, "title": [ln], "dates": [], "folios": [], "lost_no": True})
        else:
            recs[-1]["title"].append(ln)
        kinets_rechennia = ln.rstrip().endswith(".")
    return recs


def _arkushi(folios: list[str]) -> bool:
    """Серед чисел колонки аркушів є саме кількість аркушів (1–3 цифри), а не рік з переносу дати."""
    return any(re.fullmatch(r"\d{1,3}", f.strip()) for f in folios)


def _okrema_sprava(cell: dict[str, Any], poperednia: dict[str, Any]) -> bool:
    """Рядок без прочитаного номера — окрема справа, а не продовження назви попередньої: назва з великої
    літери (≥ 12 літер) і СВОЇ аркуші, а попередня справа аркуші вже має. Продовження назви власних аркушів
    не має. Інакше літерна справа, якій VL не прочитав номера («На» замість «5а»), зливалась із попередньою:
    «…Рощаковского Федора Книга записи родившихся…» (ДАВіО ф.799 оп.1, стор. 2). Назва великими літерами —
    заголовок розділу («МАТЕРИАЛЫ, ХАРАКТЕРИЗУЮЩИЕ…», ЦДІАК ф.49 оп.3), не справа."""
    nazva = " ".join(cell["title"])
    litery = re.findall(r"[^\W\d_]", nazva)
    return (nazva[:1].isupper() and len(litery) >= 20 and len(re.findall(r"[^\W\d_]{2,}", nazva)) >= 3
            and sum(c.isupper() for c in litery) < 0.6 * len(litery)
            # «В описъ внесено 926 дел…» (ДАВіО ф.200 оп.1, стор. 101) — напис, не справа. У `_ZASVIDCHENNIA`
            # цього не додано: там напис обриває таблицю, а «В опись внесены ед.хр. №100–102» стоїть і посеред
            # опису, перед справами 103–108 (ДАВіО ф.792)
            and not _ZASVIDCHENNIA.match(nazva) and not re.match(r"в\s+опис", nazva, re.I)
            and _arkushi(cell["folios"]) and _arkushi(poperednia.get("folios") or []))


def records(md: str, prev: tuple[int, list[dict[str, int]]] | None = None
            ) -> tuple[list[list[dict[str, Any]]], tuple[int, list[dict[str, int]]] | None]:
    """Справи сторінки по боках розвороту і розкладка для наступної сторінки."""
    p = _Tables()
    p.feed(md)
    sides_out: list[list[dict[str, Any]]] = []
    if not p.tables:
        # VL віддав сторінку текстом, без таблиці (машинопис без ліній — ЦДІАК ф.49 оп.2: 21 сторінка
        # з 283): справи — за рядками номерів
        recs = tekst_records(md)
        return ([recs] if recs else []), prev
    for rows in p.tables:
        g = _do_zasvidchennia(grid(rows))
        if not g:
            continue
        width = max(len(r) for r in g)
        sides, body = layout(g)
        if not sides:
            if (n := _nomery_kolonok(g)) is not None:
                sides, body = [{"no": 0}], n
            elif prev and prev[0] == width:
                sides, body = prev[1], 0
            elif _persha_chysla(g):
                # шапки немає, а розкладка попередньої не підходить (VL загубив порожню колонку
                # «Примітки» — інша ширина): перша колонка переважно числа — це номери, решту
                # клітинок `_split` розбирає за вмістом. Інакше таблиця сторінки пропадала цілком
                # (машинописний опис ДРАЦС: 179 справ замість 217)
                sides, body = [{"no": 0}], 0
            else:
                continue
        else:
            _no_livishe(g, body, sides)
        prev = (width, sides)
        per_side: list[list[dict[str, Any]]] = [[] for _ in sides]
        bounds = [s["no"] for s in sides] + [width]
        dani = g[body:]
        for j, row in enumerate(dani):
            for k in range(len(sides)):
                cell = _split(row, bounds[k], bounds[k + 1])
                recs = per_side[k]
                if cell["no"] is not None:
                    recs.append({"no": cell["no"], "no_raw": cell["no_raw"], "old": cell["old"],
                                 "title": cell["title"], "dates": cell["dates"],
                                 "folios": cell["folios"],
                                 # кандидат на зсув колонки № — див. `_zsuv_kolonky`
                                 **({"_rik_zsuv": True} if (
                                     cell.get("rik") and not cell["title"] and (cell["dates"] or cell["folios"])
                                     and j + 1 < len(dani)
                                     and _split(dani[j + 1], bounds[k], bounds[k + 1])["no"] is not None) else {})})
                elif cell["title"] and recs and recs[-1]["title"] and (
                        (okrema := _okrema_sprava(cell, recs[-1])) or _starts_case(cell["title"][0])):
                    # `vstavka` — зайвий рядок без номера для ланцюжка; номер він дістає лише з ланцюжка, а літеру —
                    # лише з шуму в колонці № («На»): між n і n+1 це буває і літерна, і зсув колонки № (ф.200, кадр 83:
                    # 744 без номера, а 737–743 зсунуто), тож порожній номер чесніший за вигаданий
                    recs.append({"no": None, "title": cell["title"], "dates": cell["dates"],
                                 "folios": cell["folios"], "lost_no": True, "vstavka": True,
                                 **({"literna": cell["shum"]} if okrema and _LITERNYI_SHUM.fullmatch(cell["shum"])
                                    else {})})
                elif recs and (cell["title"] or cell["dates"]):
                    recs[-1]["title"] += cell["title"]
                    recs[-1]["dates"] += cell["dates"]
                    recs[-1]["folios"] = recs[-1]["folios"] or cell["folios"]
                elif cell["title"]:
                    recs.append({"no": None, "title": cell["title"], "dates": cell["dates"],
                                 "folios": [], "cont": True})
        sides_out += [_zsuv_kolonky(recs) for recs in per_side]
    return sides_out, prev


def _zsuv_kolonky(recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Колонку № VL зсунув на рядок угору: біля заголовка року стоять номер наступної справи й дати з аркушами
    попередньої, кожен номер нижче теж на одиницю більший, і остання справа сторінки лишається без номера
    (ДАВіО ф.200 оп.1, кадри 39 і 58: «332 | 1862 год | дати №331 | 76», «509 | 1877 год | 10 августа 1877г.»).
    Тоді дати рядка — попередній справі, номер — геть, номери нижче — на одиницю менші, остання справа — наступний
    за ними. Ланцюжку цього не лишено: з пропущеним далі в описі номером (ф.200 — 765) найдовший ланцюжок ішов
    саме через зсунутий ряд. Без справи без номера в кінці сторінки рядок лишається: це справжня справа, якій VL
    загубив назву, а рік прочитав поруч (кадр 93: «824 | 1915 год | 22 января 1915 г.…» — «Материалы об оценке…»)."""
    zsuv = bool(recs) and recs[-1].get("no") is None and bool(recs[-1].get("vstavka"))
    out: list[dict[str, Any]] = []
    zsunuto = False
    for r in recs:
        if r.pop("_rik_zsuv", False) and zsuv and out and not zsunuto:
            out[-1]["dates"] += r["dates"]
            out[-1]["folios"] = out[-1]["folios"] or r["folios"]
            zsunuto = True
            continue
        if zsunuto and isinstance(r.get("no"), int) and r["no"] > 1:
            # прочитане VL лишається в `no_read`, номер — виведений, не підтверджений
            r["zsuv_z"] = r.get("no_raw") or str(r["no"])
            r["no"] -= 1
            r["no_raw"], r["zsuv"] = str(r["no"]), True
        out.append(r)
    if zsunuto:
        ostannii = next((r["no"] for r in reversed(out) if isinstance(r.get("no"), int)), None)
        if ostannii is not None:
            out[-1]["no"], out[-1]["no_raw"] = ostannii + 1, ""
            out[-1]["zsuv"] = True
    return out


# ── номери ───────────────────────────────────────────────────────────────────

#: Латинська літера номера в читанні VL («136a») — кирилична в оригіналі.
_LITERA = {"a": "а", "b": "б"}
#: Наступна літера літерної справи: «186» → «186а», «136а» → «136б».
_NASTUPNA = {"": "а", "а": "б", "б": "в", "в": "г"}


def _nomer_vl(raw: str) -> tuple[int | None, str]:
    """(номер, літера) з клітинки номера: «136a» → (136, «а»); «I304» → (1304, «»): машинопис бив
    одиницю літерою I, і без заміни номер губив першу цифру (ЦДІАК ф.49 оп.2: 304 замість 1304)."""
    raw = re.sub(r"^([Il1])\s+(?=\d)", r"\1", raw.strip())
    # літера через дефіс: «45-а» — літерна 45а (ДАВіО ф.200 оп.1); без цього рядок ішов за звичайний 45, і
    # ланцюжок зсував на +1 правильні номери після нього
    m = re.fullmatch(r"\D{0,2}(\d{1,5})\s*[-–]?\s*([^\W\d_])?\W{0,2}", re.sub(
        r"^\D{0,2}[\dIlі]+", lambda x: x.group(0).translate(TR), raw))
    if not m:
        return None, ""
    lit = (m.group(2) or "").lower()
    return int(m.group(1)), _LITERA.get(lit, lit)


#: На скільки номер мусить упасти, щоб бути підозрою на втрачені перші цифри; на скільки вперед
#: шукати продовження.
SPAD = 20
VPERED_TSYFRY = 3


def _pershi_tsyfry(recs: list[dict[str, Any]]) -> None:
    """Номер, якому VL загубив перші цифри, — продовження ряду: «85» після 384 — це 385, якщо 385
    закінчується на «85». Ряд таких номерів буває довгий (ДАВіО ф.200 оп.1, кадр 45: 385–395 читались
    85–95), і строгий ланцюжок його не перекривав, коли в описі пропущено номер (393): рядків між
    опорами 384 і 396 на один менше, ніж номерів. Добудований номер підтвердженим не стає."""
    ost: int | None = None
    rozdil = None
    for r in recs:
        if r["_rozdil"] != rozdil:
            rozdil, ost = r["_rozdil"], None
        n, lit = r["_n"]
        if n is None:
            continue
        s = str(n)
        if ost is not None and n + SPAD < ost and len(s) >= 2:
            # одна цифра («0», «3») — надто часто шум чи уривок сусіднього рядка (ЦДІАК ф.442: «0» біля
            # рядка-продовження ставав 60 і зсував прочитаний 62); добудовується рівно одна перша цифра
            c = next((c for c in range(ost + 1, ost + 1 + VPERED_TSYFRY)
                      if len(str(c)) == len(s) + 1 and str(c).endswith(s)), None)
            if c is not None:
                r["_n"] = (c, lit)
                r["_dobudovano"] = True
                ost = c
                continue
        if not lit:
            ost = n


def _vtracheni_riady(recs: list[dict[str, Any]]) -> None:
    """Ряд номерів, якому VL загубив перші цифри, коли за рядом номери знову йдуть від того місця, де впали:
    «1. 2. 3. 4. 5.» після 90 і перед 97 — це 91–95, «33.–38.» між 126 і 139 — 133–138, «00. 01.–04.» між 199 і
    205 — 200–204. Перша цифра ховається у вигині сторінки біля корінця, тож на правій половині розвороту так
    буває цілими рядами (ЦДІАК ф.1379 оп.1, кадри 16, 19, 24). Без цього «1.» відкривало новий розділ, і
    решта опису нумерувалась ланцюжком від хибного початку.

    Ряд — номери, що йдуть один за одним (+1); добудовується, лише коли наступний за рядом номер більший за
    останній перед падінням і не далі за `SPAD` від кінця ряду, а кожен номер ряду — закінчення відповідного
    числа. Номери з однієї цифри — лише рядом від трьох (одна цифра надто часто шум). Добудований номер
    підтвердженим не стає."""
    z = [r for r in recs if r["_n"][0] is not None and not r["_n"][1]]
    ost: int | None = None
    i = 0
    while i < len(z):
        n = z[i]["_n"][0]
        if ost is not None and n + SPAD < ost:
            j = i
            while j + 1 < len(z) and z[j + 1]["_n"][0] == z[j]["_n"][0] + 1:
                j += 1
            riad = [z[k]["_n"][0] for k in range(i, j + 1)]
            dali = z[j + 1]["_n"][0] if j + 1 < len(z) else None
            korotki = any(len(str(x)) < 2 for x in riad)
            if dali is not None and ost < dali <= ost + len(riad) + SPAD and (not korotki or len(riad) >= 3):
                c0 = next((c for c in range(ost + 1, dali - len(riad) + 1)
                           if all(len(str(c + d)) > len(str(x)) and str(c + d).endswith(str(x))
                                  for d, x in enumerate(riad))), None)
                if c0 is not None:
                    for d, k in enumerate(range(i, j + 1)):
                        z[k]["_n"] = (c0 + d, "")
                        z[k]["_dobudovano"] = True
                    ost, i = c0 + len(riad) - 1, j + 1
                    continue
        ost = n
        i += 1


def _nomery(recs: list[dict[str, Any]]) -> None:
    """Номери справ із читання VL (див. докстрінг модуля, п. 4)."""
    # окрема справа без номера (`_okrema_sprava`), у колонці № якої шум на місці літерного («На» — «5а», ДАВіО
    # ф.799 оп.1), — наступна літера після попередньої, без підтвердження. Решті таких номер ставить ланцюжок,
    # а що лишилось без номера — без номера
    for i, r in enumerate(recs):
        if r["_n"][0] is not None or not r.get("_literna"):
            continue
        pered = next((recs[j]["_n"] for j in range(i - 1, -1, -1) if recs[j]["_n"][0] is not None), None)
        if pered is not None:
            r["_n"] = (pered[0], _NASTUPNA.get(pered[1], ""))
            r["_vyvedena"] = True
    _vtracheni_riady(recs)
    rozdil = 0
    ostannii: int | None = None
    for r in recs:
        n, _lit = r["_n"]
        if n == 1 and ostannii is not None and ostannii >= 10:
            rozdil += 1
        r["_rozdil"] = rozdil
        if n is not None:
            ostannii = n
    _pershi_tsyfry(recs)
    z_nomerom = [r for r in recs if r["_n"][0] is not None]
    for k, r in enumerate(z_nomerom):
        n, lit = r["_n"]
        pered = z_nomerom[k - 1] if k and z_nomerom[k - 1]["_rozdil"] == r["_rozdil"] else None
        if pered is None or lit:
            continue
        pn, plit = pered["_n"]
        dali = z_nomerom[k + 1]["_n"][0] if k + 1 < len(z_nomerom) else None
        if n == pn or (len(str(n)) > 1 and str(n)[:-1] == str(pn) and dali == pn + 1):
            r["_n"] = (pn, _NASTUPNA.get(plit, ""))
            r["_vyvedena"] = True
    skilky: dict[tuple[Any, ...], int] = {}
    for r in recs:
        if r["_n"][0] is not None:
            key = (r["_rozdil"], *r["_n"])
            skilky[key] = skilky.get(key, 0) + 1

    def susid(i: int, krok: int) -> dict[str, Any] | None:
        j = i + krok
        while 0 <= j < len(recs) and recs[j]["_rozdil"] == recs[i]["_rozdil"]:
            if recs[j]["_n"][0] is not None:
                return recs[j]
            j += krok
        return None

    for i, r in enumerate(recs):
        n, lit = r["_n"]
        pered, pislia = susid(i, -1), susid(i, 1)
        p = pered["_n"][0] if pered else None
        q = pislia["_n"][0] if pislia else None
        r.update(no="", no_src="", confirmed="", no_span="")
        lit_pislia = pislia["_n"][1] if pislia is not None else ""
        if r.get("_vyvedena"):
            r.update(no=f"{n}{lit}", no_src="read")
        elif r.get("_dobudovano"):
            # перші цифри — з ряду, а не з читання: не підтверджено, у Супрязі — «звірити»
            r.update(no=f"{n}{lit}", no_src="seq")
        elif n is not None and skilky[(r["_rozdil"], n, lit)] == 1 and (
                (p is not None and (n == p + 1 or (lit and n == p)))
                or (q is not None and (q == n + 1 or (q == n and lit_pislia)))):
            r.update(no=f"{n}{lit}", no_src="read", confirmed="neighbors")
        elif p is not None and q is not None and q - p == 2 and not lit and not lit_pislia:
            r.update(no=p + 1, no_src="seq", confirmed="between")
        elif n is not None:
            r.update(no=f"{n}{lit}", no_src="read")


def _tochnyi_lantsiuzhok(reads: list[tuple[int, int]], look: int = 200) -> list[tuple[int, int]]:
    """Найдовший ланцюжок прочитаних номерів, де номер росте РІВНО на стільки, скільки рядків між
    ними: опора, між якою й наступною рядків рівно стільки, скільки бракує номерів."""
    n = len(reads)
    best, prev = [1] * n, [-1] * n
    for b in range(n):
        ib, nb = reads[b]
        for a in range(max(0, b - look), b):
            ia, na = reads[a]
            if ib - ia >= 1 and nb - na == ib - ia and best[a] + 1 > best[b]:
                best[b], prev[b] = best[a] + 1, a
    if not n:
        return []
    k = max(range(n), key=lambda i: best[i])
    out = []
    while k >= 0:
        out.append(reads[k])
        k = prev[k]
    return out[::-1]


#: Довгий проміжок між опорами (рядків) і на скільки свій ряд прочитаних номерів може бути зсунутий від опор.
DOVHYI_PROMIZHOK = 20
ZSUV_RIADU = 10


def _svii_riad(vnutri: list[tuple[int, int]], ka: int, va: int, kb: int) -> bool:
    """Довгий проміжок між опорами, а прочитані номери в ньому — свій узгоджений ряд із невеликим зсувом
    від опор: його не перебивати. Рядків і номерів між опорами буває порівну лише тому, що дві вади
    взаємно гасяться: літерна справа (зайвий рядок «45а») і пропущений в описі номер (393) — і
    ланцюжок зсував на +1 правильні 46–392 (ДАВіО ф.200 оп.1). Короткий проміжок заповнюється, як і
    був: там VL буває читає «старі номери» (ДАХмО ф.17 оп.2, стор. 36: 101–105 замість 107–111)."""
    if kb - ka <= DOVHYI_PROMIZHOK or len(vnutri) < 3:
        return False
    zsuv_opor = va - ka
    zgoda = sum(1 for k, n in vnutri if n - k == zsuv_opor)
    zsuv, skilky = Counter(n - k for k, n in vnutri).most_common(1)[0]
    return (zsuv != zsuv_opor and abs(zsuv - zsuv_opor) <= ZSUV_RIADU and skilky >= 3
            and skilky >= 0.6 * len(vnutri) and skilky > zgoda)


#: Ряд прочитаних номерів (+1 рядок за рядком), якому ланцюжок вірить у проміжку з кількома зсувами.
RIAD = 3


def _riady(recs: list[dict[str, Any]], idx: list[int], ka: int, kb: int, va: int, vb: int) -> dict[int, int]:
    """Рядки проміжку між опорами, чиї номери лишаються прочитаними: ряд від `RIAD` номерів, що ростуть на
    одиницю рядок за рядком, увесь між значеннями опор (va < n < vb), а ряди між собою — за зростанням.
    Рядків між опорами стільки ж, скільки номерів, буває лише випадково: рушій десь пропустив рядки
    (зациклився на половині розвороту, загубив рядок), а десь додав зайві (продовження назви окремим
    рядком, сміття), і ланцюжок переписував на 1–6 прочитані й підтверджені сусідами номери на 135 рядках
    (ЦДІАК ф.1379 оп.1). Ряд, що виходить за опори (старі номери, ДАХмО ф.17 оп.2: 83–101 замість 85–102;
    «14, 15, 16» між 71 і 75), ланцюжок виправляє, як і досі. Добудований номер (перші цифри з ряду) —
    теж частина ряду."""
    def n_(k: int) -> int | None:
        n, lit = recs[idx[k]]["_n"]
        return None if lit else n

    kand: list[tuple[int, int]] = []
    k = ka + 1
    while k < kb:
        n = n_(k)
        j = k
        while n is not None and j + 1 < kb and n_(j + 1) == n_(j) + 1:  # type: ignore[operator]
            j += 1
        # ряд — цілим: увесь між опорами. Ряд старих номерів, що починається нижче лівої опори (ДАХмО ф.17:
        # 83… після 84), — ні, і його ланцюжок виправляє
        if n is not None and j - k + 1 >= RIAD and va < n and n + j - k < vb:
            kand += [(m, n + m - k) for m in range(k, j + 1)]
        k = j + 1
    # ряди мусять іти за зростанням: ряд, що вибивається («232.–238.» там, де 282–288, — машинопис
    # плутає 3 і 8), — не опора, його виправляє ланцюжок
    zrost = set(_zrostaiucha([n for _, n in kand]))
    return {m: n for m, n in kand if n in zrost}


def _zapovnyty(recs: list[dict[str, Any]], idx: list[int], kotvy: list[tuple[int, int]]) -> None:
    """Між сусідніми опорами, де рядків рівно стільки, скільки номерів, — номери за порядком. У довгому
    проміжку зі своїм узгодженим рядом прочитаних (`_svii_riad`) лишається прочитане, яке підтверджує
    безпосередній сусід (n−1 перед ним чи n+1 після); решта рядків — як завжди, за опорами."""
    for (ka, va), (kb, vb) in pairwise(kotvy):
        if kb - ka < 2 or kb - ka != vb - va:
            continue
        vnutri = [(k, n) for k in range(ka + 1, kb) for n, lit in [recs[idx[k]]["_n"]]
                  if n is not None and not lit and not recs[idx[k]].get("_dobudovano")]
        # лише коли в проміжку є прочитана літерна справа: саме вона з пропущеним номером дає «рядків
        # стільки ж, скільки номерів» при зсунутому ряді. Без літери узгоджений ряд зі зсувом — це
        # хибне читання, і ланцюжок його виправляє (ДАХмО ф.17 оп.2, стор. 26–32: 83–101 замість 85–102)
        # окрема справа без номера (`_okrema_sprava`) — так само зайвий рядок, як і літерна: з пропущеним в описі
        # номером дає «рядків стільки ж, скільки номерів» (ДАВіО ф.200 оп.1, стор. 39 і пропущений 393)
        literna = any(recs[idx[k]]["_n"][1] or recs[idx[k]].get("_vstavka") for k in range(ka + 1, kb))
        chytano = dict(vnutri) if literna and _svii_riad(vnutri, ka, va, kb) else {}
        riady = _riady(recs, idx, ka, kb, va, vb)
        if riady:
            # решта рядків — від найближчих рядів чи опор, і лише там, де між ними рядків стільки ж, скільки номерів
            opory = sorted([(ka, va), (kb, vb), *riady.items()])
            for k in range(ka + 1, kb):
                if k in riady:
                    continue
                lp = max(o for o in opory if o[0] < k)
                rp = min(o for o in opory if o[0] > k)
                if rp[0] - lp[0] == rp[1] - lp[1]:
                    r = recs[idx[k]]
                    nn = lp[1] + k - lp[0]
                    if str(r.get("no")) != str(nn) or (r.get("_dobudovano") and not r.get("confirmed")):
                        r.update(no=nn, no_src="seq", confirmed="between")
            continue
        for k in range(ka + 1, kb):
            r = recs[idx[k]]
            n = chytano.get(k)
            if n is not None and (chytano.get(k - 1) == n - 1 or chytano.get(k + 1) == n + 1):
                continue
            if (r["_n"][1] or r.get("_vstavka")) and chytano:
                continue  # літерна справа (і окрема без номера) в такому проміжку — за читанням
            # добудований (перші цифри з ряду), що збігся з ланцюжком, підтверджено так само
            if str(r.get("no")) != str(va + k - ka) or (r.get("_dobudovano") and not r.get("confirmed")):
                r.update(no=va + k - ka, no_src="seq", confirmed="between")


def _lantsiuzhkom(recs: list[dict[str, Any]]) -> None:
    """Номери, які VL прочитав не з тієї колонки чи переплутав цифри, — ланцюжком у межах розділу.

    Машинописний опис часто має номер за порядком, вписаний ВІД РУКИ над порожньою клітинкою, і
    друкований «№ за старим описом» поруч. VL читає рукописні цифри погано («10, 104, 108, 109»
    замість 136–139) або бере старий номер («14, 15, 16» замість 72–74). Двома проходами:
    1. строгий ланцюжок — опори лише там, де номер росте рівно на число рядків; між ними номери за
       порядком. Випадкове прочитане, що лягло б у звичайний ланцюжок, лічби не ламає;
    2. звичайний ланцюжок (`numbering.chain`) по вже виправлених — де лічба сходиться.
    Літерні справи (номер не росте) розривають строгий ланцюжок: їхні межі лишаються за читанням.
    Замір 25.11.2026 (опис ДРАЦС, 217 справ, звірено оком сторінки 24, 39–42): підтверджено 158 → 207,
    стрибків номерів 24 → 5."""
    from nyshporka.opysy import numbering as NU

    for rozdil in sorted({r["_rozdil"] for r in recs}):
        idx = [i for i, r in enumerate(recs) if r["_rozdil"] == rozdil]
        # опора — лише прочитаний номер: добудований (перші цифри з ряду) підтверджується ланцюжком;
        # число, прочитане в розділі двічі, — теж не опора: одне з двох читань хибне, і хибне, що випадково
        # лягло в ряд, перебивало правильні номери між рідкими опорами (ДАВіО ф.7 оп.2, стор. 5: «3» вдруге
        # у рядку 5 — опора, і 7…45 ставали 4…42 «між опорами»; 236 справ зі зсувом −3)
        skilky: dict[int, int] = {}
        for i in idx:
            n, lit = recs[i]["_n"]
            if n is not None and not lit:
                skilky[n] = skilky.get(n, 0) + 1
        chyst = [(k, recs[i]["_n"][0]) for k, i in enumerate(idx)
                 if recs[i]["_n"][0] is not None and not recs[i]["_n"][1] and not recs[i].get("_dobudovano")]
        za_riadkom = dict(chyst)
        # повтор, якого не підтверджує жоден безпосередній сусід, — не опора; узгоджений ряд повторів
        # («83, 84, 85» на місці 85–87, ДАХмО ф.17 оп.2) лишається опорою — його виправляє сам ланцюжок
        reads = [(k, n) for k, n in chyst
                 if not (skilky[n] > 1 and za_riadkom.get(k - 1) != n - 1 and za_riadkom.get(k + 1) != n + 1)]
        _zapovnyty(recs, idx, _tochnyi_lantsiuzhok(reads))
        reads2 = [(k, int(v)) for k, i in enumerate(idx) for v in [recs[i].get("no")]
                  if (isinstance(v, int) or (isinstance(v, str) and v.isdigit()))
                  and not (recs[i].get("_dobudovano") and not recs[i].get("confirmed"))]
        _zapovnyty(recs, idx, NU.chain(reads2))
        _poza_poriadkom(recs, idx)


#: Цифри, які машинопис і рушій плутають між собою («118» там, де 113; «232.» там, де 282).
SPLUTANI = {"3": "8", "8": "36", "6": "85", "5": "6", "0": "8", "1": "7", "7": "1"}


def _indeksy_zrostaiuchoi(a: list[int]) -> list[int]:
    """Індекси найдовшої строго зростаючої підпослідовності (O(n log n): описи бувають на тисячі рядків)."""
    import bisect

    khvosty: list[int] = []
    kintsi: list[int] = []
    pered = [-1] * len(a)
    for i, x in enumerate(a):
        j = bisect.bisect_left(khvosty, x)
        if j == len(khvosty):
            khvosty.append(x)
            kintsi.append(i)
        else:
            khvosty[j], kintsi[j] = x, i
        pered[i] = kintsi[j - 1] if j else -1
    out, k = [], kintsi[-1] if kintsi else -1
    while k >= 0:
        out.append(k)
        k = pered[k]
    return out[::-1]


def _riad_splutanyi(recs: list[dict[str, Any]], idx: list[int], ryad: list[tuple[int, int]], t: int, u: int,
                    v_poriadku: set[int], zainiato: Counter[int]) -> None:
    """Довгий ряд, що вибивається з порядку, виправляється лише цілим і лише однією заміною: та сама цифра
    на тому самому місці в кожному номері ряду (машинопис сплутав 3 і 8 на цілій сторінці: «184–189» там,
    де 134–139, ЦДІАК ф.1346 оп.1; «2287–2294» там, де 2237–2244, ДАВіО ф.468 оп.1) дає ряд за зростанням,
    увесь між сусідами p і q і на вільних номерах. Більше ніж одна така заміна — ряд лишається, як був."""
    p = next((ryad[s][1] for s in range(t - 1, -1, -1) if s in v_poriadku), None)
    q = next((ryad[s][1] for s in range(u + 1, len(ryad)) if s in v_poriadku), None)
    if p is None or q is None:
        return
    nomery = [str(ryad[s][1]) for s in range(t, u + 1)]
    dovzh = len(nomery[0])
    if any(len(x) != dovzh for x in nomery):
        return
    variants = []
    for j in range(dovzh):
        d = nomery[0][j]
        if any(x[j] != d for x in nomery):
            continue
        for c in SPLUTANI.get(d, ""):
            nov = [int(x[:j] + c + x[j + 1:]) for x in nomery]
            if (all(p < v < q and not zainiato[v] for v in nov) and all(a < b for a, b in pairwise(nov))):
                variants.append(nov)
    if len(variants) != 1:
        return
    for s, v in zip(range(t, u + 1), variants[0], strict=True):
        k, n = ryad[s]
        zainiato[n] -= 1
        zainiato[v] += 1
        ryad[s] = (k, v)
        v_poriadku.add(s)
        recs[idx[k]].update(no=v, no_src="seq", confirmed="")


def _poza_poriadkom(recs: list[dict[str, Any]], idx: list[int]) -> None:
    """Номер, що після ланцюжка вибивається з порядку (не в найдовшій зростаючій послідовності розділу), між
    сусідами p і q, які в порядку:
    - одна сплутана цифра (`SPLUTANI`) дає єдиний вільний номер між p і q — він («118» між 112 і 115 — це
      113, ЦДІАК ф.1346 оп.1, стор. 15);
    - інакше, якщо він у сусідньому рядку за p, а q = p+2 і p+1 вільний, — p+1 («106.» між 95 і 97 — 96,
      ф.1379 оп.1, стор. 15);
    - інакше, якщо таке число в розділі вже є, — номер знімається: рушій вигадав рядок (повторив справу
      під «107.»), а хибний номер у Засіках гірший за порожній.
    Номер, що вибивається, але ніде не повторюється, лишається прочитаним: таке буває і в самому описі.
    Виправлене не підтверджене — у Супрязі «звірити»."""
    ryad = [(k, int(v)) for k, i in enumerate(idx) for v in [recs[idx[k]].get("no")]
            if isinstance(v, int) or (isinstance(v, str) and v.isdigit())]
    if len(ryad) < 3:
        return
    v_poriadku = set(_indeksy_zrostaiuchoi([n for _, n in ryad]))
    zainiato = Counter(n for _, n in ryad)
    # лише короткий збій (1–2 рядки поспіль): довгий ряд, що вибивається, — то кадр, знятий двічі, старі
    # номери чи передмова, і ці рядки ланцюжок і людина розбирають інакше (ДАВіО ф.468 оп.1, стор. 157, 184)
    korotkyi: set[int] = set()
    t = 0
    while t < len(ryad):
        if t in v_poriadku:
            t += 1
            continue
        u = t
        while u + 1 < len(ryad) and u + 1 not in v_poriadku:
            u += 1
        if u - t < 2:
            korotkyi.update(range(t, u + 1))
        else:
            _riad_splutanyi(recs, idx, ryad, t, u, v_poriadku, zainiato)
        t = u + 1
    for t in range(len(ryad)):
        if t in v_poriadku or t not in korotkyi:
            continue
        p = next((ryad[s][1] for s in range(t - 1, -1, -1) if s in v_poriadku), None)
        q = next((ryad[s][1] for s in range(t + 1, len(ryad)) if s in v_poriadku), None)
        if p is None or q is None:
            continue
        k, n = ryad[t]
        r = recs[idx[k]]
        s = str(n)
        kand = {int(s[:j] + c + s[j + 1:]) for j, d in enumerate(s) for c in SPLUTANI.get(d, "")}
        kand = {c for c in kand if p < c < q and not zainiato[c]}
        poperednii = ryad[t - 1][1] if t else None
        if len(kand) == 1:
            nove: int | str = kand.pop()
        elif poperednii == p and q == p + 2 and not zainiato[p + 1] and ryad[t - 1][0] == ryad[t][0] - 1:
            nove = p + 1
        elif zainiato[n] > 1:
            nove = ""
        else:
            continue
        zainiato[n] -= 1
        if nove != "":
            zainiato[nove] += 1  # type: ignore[index]
            ryad[t] = (k, nove)  # type: ignore[assignment]
            v_poriadku.add(t)
        r.update(no=nove, no_src="seq" if nove != "" else "", confirmed="")
    _literni_splutani(recs, idx)


def _literni_splutani(recs: list[dict[str, Any]], idx: list[int]) -> None:
    """Літерна справа, чия основа — не попередній номер, а одна сплутана цифра робить її ним: «189а» одразу
    за 139 — це 139а (ЦДІАК ф.1346 оп.1, кадр 18; машинопис плутає 3 і 8). Не підтверджено — «звірити»."""
    pered: int | None = None
    for i in idx:
        r = recs[i]
        v = str(r.get("no") or "")
        if v.isdigit():
            pered = int(v)
            continue
        m = re.fullmatch(r"(\d+)([^\W\d_]{1,2})", v)
        if not m or pered is None or int(m.group(1)) == pered:
            continue
        s = m.group(1)
        if len(s) == len(str(pered)) and any(
                s[:j] + c + s[j + 1:] == str(pered) for j, d in enumerate(s) for c in SPLUTANI.get(d, "")):
            r.update(no=f"{pered}{m.group(2)}", no_src="seq", confirmed="")


def _zlyty(chastyny: list[str]) -> str:
    """Назва з клітинок: перенос зливається лише на МЕЖІ клітинок і лише перед малою літерою;
    дефіси всередині клітинки («м-ко», «1881-1892») лишаються."""
    out = ""
    for ch in (html.unescape(c).strip() for c in chastyny):
        if not ch:
            continue
        if out.endswith(("-", "—")) and ch[:1].islower():
            out = out[:-1] + ch
        else:
            out = f"{out} {ch}" if out else ch
    return out


# ── місце справи й таблиця опису ────────────────────────────────────────────

_ROK = re.compile(r"1[6-9]\d\d")
_SHAPKA_RYADOK = re.compile(r"заголов\w* справ|назва справ|дата початку|кількість арк", re.I)


def _vaha(r: dict[str, Any]) -> float:
    return max(1.0, math.ceil(len(" ".join(r["title"])) / ZNAKIV))


#: Блоки VL з текстом сторінки (без номера сторінки й колонтитулів) — рамка справ, коли таблиці немає.
TEKST_BLOKY = ("content", "text", "paragraph_title", "aside_text")


def smuhy(spravy: list[dict[str, Any]], khvist: list[dict[str, Any]],
          blocks: dict[str, Any]) -> list[tuple[int, int]] | None:
    """Смуги справ сторінки (y0, y1) у рамці таблиці VL; без таблиці — у рамці, що охоплює текстові
    блоки (сторінка, яку VL віддав текстом: інакше кожна справа діставала всю сторінку, і ворота не
    пускали опис — «рядки на тому самому місці», ЦДІАК ф.49 оп.2); без жодної рамки — None."""
    tab = next((b for b in blocks.get("blocks", []) if b.get("label") == "table"), None)
    if not spravy:
        return None
    if tab is not None:
        y0, y1 = float(tab["bbox"][1]), float(tab["bbox"][3])
    else:
        tekst = [b["bbox"] for b in blocks.get("blocks", [])
                 if b.get("label") in TEKST_BLOKY and len(b.get("bbox") or []) == 4]
        if not tekst:
            return None
        y0, y1 = float(min(b[1] for b in tekst)), float(max(b[3] for b in tekst))
    vagy = [_vaha(r) for r in spravy]
    kh = sum(_vaha(r) for r in khvist)
    krok = (y1 - y0) / (SHAPKA + kh + sum(vagy))
    y = y0 + (SHAPKA + kh) * krok
    out = []
    for v in vagy:
        out.append((max(0, int(y) - ZAPAS), int(y + v * krok)))
        y += v * krok
    return out


#: Ім'я файлу розмітки: сторінка `NNNN` або половина розвороту `NNNN_K` (K = 0 ліва, 1 права), яку рушій
#: друку читав окремо (`pages.rozrizaty`).
_STEM = re.compile(r"^(\d+)(?:_(\d))?$")


def kliuch(stem: str) -> tuple[int, int] | None:
    """(сторінка, половина) з імені файлу розмітки; не наше ім'я — None."""
    m = _STEM.match(stem)
    return (int(m.group(1)), int(m.group(2) or 0)) if m else None


def storinky(vl_dir: Path) -> dict[tuple[int, int], tuple[list[dict[str, Any]], dict[str, Any]]]:
    """Справи кожного кадру (`NNNN.md`, з 1) чи половини розвороту (`NNNN_K.md`) у порядку таблиці й блоки.
    Рядок без назви й без дат (номери колонок, що не склались у шапку) — не справа."""
    out: dict[tuple[int, int], tuple[list[dict[str, Any]], dict[str, Any]]] = {}
    prev = None
    fails = [(k, p) for p in Path(vl_dir).glob("[0-9]*.md") if (k := kliuch(p.stem)) is not None]
    for k, p in sorted(fails):
        sides, prev = records(p.read_text(encoding="utf-8", errors="replace"), prev)
        bl = p.with_name(f"{p.stem}.blocks.json")
        blocks = json.loads(bl.read_text(encoding="utf-8")) if bl.exists() else {}
        out[k] = ([r for side in sides for r in side if r.get("cont") or r["title"] or r["dates"]],
                  blocks)
    return out


def _porozhni(spravy: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Рядки без назви: продовження колонки дат — до попередньої справи; назва, яку VL поклав у дати, — у
    назву.

    Машинопис ставить дату початку й кінця в два рядки («5 марта / 1828 / 30 декаб / 1828»), і VL робить
    з другого окремий рядок, а уривок року («805», «1806») бере за номер (ДАВіО ф.792: 15 таких).
    Справа ж, у якої VL відніс назву до дат («Книга записи доверенностей», «Решения суда за 1799 г.»), —
    справа."""
    out: list[dict[str, Any]] = []
    for v in spravy:
        if any(t.strip() for t in v.get("title") or []):
            out.append(v)
            continue
        daty = " ".join(v.get("dates") or [])
        if len(re.findall(r"[^\W\d_]", daty)) >= 12:
            out.append({**v, "title": [daty], "dates": []})
            continue
        poperednia = out[-1] if out else None
        n = v.get("no")
        pn = poperednia.get("no") if poperednia else None
        if isinstance(pn, int) and n is not None and 0 < n - pn <= 2:
            # номер іде слідом за попереднім — справа, хоч і ≥ 1500: у великому описі це не уривок року
            # (ЦДІАК ф.49 оп.2, №2872–2908 «То же за 1730 г.» зливались у №2871)
            if len(re.findall(r"[^\W\d_]", daty)) >= 3:
                v = {**v, "title": [daty], "dates": []}
            out.append(v)
            continue
        if poperednia is not None and (n is None or n >= 1500 or (isinstance(pn, int) and n > pn + 50)):
            poperednia["dates"] = [*poperednia.get("dates", []), *(v.get("dates") or [])]
            if not poperednia.get("folios") and v.get("folios"):
                poperednia["folios"] = v["folios"]
            continue
        out.append(v)
    return out


def _bez_dubliv(spravy: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Рядок, який VL видав двічі поспіль: назва та сама (схожість ≥ 0.9, цифри однакові), ті самі дати й
    аркуші. Другий — геть. ДАХмО ф.17 оп.2, стор. 36: рядок №112 повторено з номером «113», і ланцюжок
    зсував на −1 справи 102–112. Справа «То же» з тими самими датами — не дубль: назва коротка."""
    from difflib import SequenceMatcher

    out: list[dict[str, Any]] = []
    for v in spravy:
        p = out[-1] if out else None
        if p is not None and v.get("dates") and v.get("folios"):
            a, b = _zlyty(p.get("title") or []), _zlyty(v.get("title") or [])
            if (len(a) >= 30 and re.findall(r"\d+", a) == re.findall(r"\d+", b)
                    and " ".join(p.get("dates") or []) == " ".join(v["dates"])
                    and p.get("folios") == v["folios"] and SequenceMatcher(None, a, b).ratio() >= 0.9):
                continue
        out.append(v)
    return out


def _poriadok_storinok(recs: list[dict[str, Any]]) -> list[int]:
    """Сторінки в порядку опису: сусідні дві, кожна зі своїм послідовним рядом номерів, що стикуються з
    сусідами лише переставленими, — переставлені (порядок файлів ≠ порядок аркушів).

    ДАВіО ф.792 (25.11.2026): кадри 10, 11, 12 мають 59–66, 76–84, 67–75 — VL читав правильно, а ланцюжок
    за порядком файлів «виправляв» правильні номери. Переставляються лише такі пари: ряди з ≥ 3 номерів,
    ≥ 70 % кроків +1 (VL буває задвоює номер), і стик точний з обох боків."""
    # одиниця — кадр, а розворот, який рушій читав половинами, — кожна половина (`_od`)
    storinky: list[int] = []
    for r in recs:
        if r["_od"] not in storinky:
            storinky.append(r["_od"])
    riad: dict[int, tuple[int, int] | None] = {}
    for st in storinky:
        nn = [r["_n"][0] for r in recs if r["_od"] == st and r["_n"][0] is not None and not r["_n"][1]]
        if nn:
            # уривки років між номерами («818», «1824») — геть: від медіани сторінки далі, ніж рядків + 5
            med = sorted(nn)[len(nn) // 2]
            nn = [n for n in nn if abs(n - med) <= len(nn) + 5]
        kroky = [b - a for a, b in pairwise(nn)]
        riad[st] = (nn[0], nn[-1]) if len(nn) >= 3 and sum(k == 1 for k in kroky) >= 0.7 * len(kroky) else None
    p = storinky[:]
    for i in range(1, len(p) - 1):
        pered, a, b = riad.get(p[i - 1]), riad.get(p[i]), riad.get(p[i + 1])
        if pered and a and b and a[0] != pered[1] + 1 and b[0] == pered[1] + 1 and a[0] == b[1] + 1:
            p[i], p[i + 1] = p[i + 1], p[i]
    return p


#: Римський номер розділу, як його читає VL («VI.» → «У1.», «І.», «XII»).
_RYMSKYI = re.compile(r"[IVXІУЛ1]{1,5}\.?")


def _rozdil_zaholovok(v: dict[str, Any]) -> bool:
    """Рядок таблиці — заголовок розділу, а не справа: у колонці № римський номер («У1.» — це VI), назва
    великими літерами, без дат і аркушів («VI. ШТАБ 6 МАЛОРОССИЙСКОГО КОННОГО КАЗАЧЬЕГО ПОЛКА», ЦДІАК
    ф.1379 оп.1, кадр 36). Інакше він ставав справою №1 і рвав ланцюжок номерів."""
    if v.get("dates") or v.get("folios") or not _RYMSKYI.fullmatch((v.get("no_raw") or "").strip()):
        return False
    litery = re.findall(r"[^\W\d_]", " ".join(v.get("title") or []))
    return len(litery) >= 10 and sum(ch.isupper() for ch in litery) >= 0.8 * len(litery)


def _rik_zaholovok(v: dict[str, Any]) -> bool:
    """Рядок таблиці — рік, а не справа: число 1500–2030 у колонці № і без аркушів, а назва — уривок
    сусідньої колонки дат («ЗАНВАРА») чи штамп («ЦИФРОВА КОПІЯ»), коротше 12 літер. Довша назва —
    справа, над якою стояв рік: номер у неї знімається, далі його ставить ланцюжок."""
    n = v.get("no")
    if v.get("lantsiuzhok"):
        # номер сторінки-тексту, прийнятий лише тому, що йде слідом за попереднім, — не рік
        return False
    if not (isinstance(n, int) and 1500 <= n <= 2030 and not v.get("folios")):
        return False
    if len(re.findall(r"[^\W\d_]", " ".join(v.get("title") or []))) >= 12:
        # рік над справою злився з її рядком («1803» замість №20 «Протоколы заседаний суда»): справа
        # лишається, номер — з ланцюжка
        v["no"], v["no_raw"] = None, ""
        return False
    return True


def build(vl_dir: Path, out_tsv: Path, opys: str = "",
          u_tablytsi: Callable[[str], bool] | None = None) -> dict[str, Any]:
    """Тека виходу VL опису → таблиця справ TSV (`KOLONKY`); підсумок — числа. `u_tablytsi` —
    сторінки таблиці з метаданих опису (`Meta.u_tablytsi`): титул і засвідчувальний напис — поза нею."""
    st = storinky(Path(vl_dir))
    if u_tablytsi is not None:
        st = {k: v for k, v in st.items() if u_tablytsi(f"{k[0]:04d}")}
    recs: list[dict[str, Any]] = []
    stat = {"sprav": 0, "mistse_vl": 0, "bez_ramky": 0}
    poperednii: tuple[int, int] | None = None
    for od, (page, part) in enumerate(sorted(st)):
        stem = f"{page:04d}"
        vse, blocks = st[(page, part)]
        khvist = [v for v in vse if v.get("cont")]
        # Рядок, де стоїть лише рік (1799, 1828…), — заголовок року між справами машинопису, не справа:
        # VL дає його рядком таблиці з числом у колонці №. Без цього опис ДАВіО ф.792 мав 169 «справ»
        # замість 114, а роки, що йдуть один за одним, збивали ланцюжок номерів.
        spravy = [v for v in vse if not v.get("cont") and not _rik_zaholovok(v) and not _rozdil_zaholovok(v)]
        stat["sprav"] += len(spravy)
        # хвіст справи з попередньої сторінки (чи лівої половини того самого розвороту) — до неї
        sumizhna = poperednii is not None and (
            (poperednii[0] == page and poperednii[1] == part - 1) or (poperednii[0] == page - 1 and part == 0))
        prev = recs[-1] if recs and sumizhna and recs[-1]["_kl"] == poperednii else None
        poperednii = (page, part)
        tekst = [t for v in khvist for t in v["title"] if not _SHAPKA_RYADOK.search(t)]
        if prev is not None and tekst:
            prev["title"] = _zlyty([prev["title"], *tekst])
        spravy = _bez_dubliv(_porozhni(spravy))
        sm = smuhy(spravy, khvist, blocks)
        for k, v in enumerate(spravy):
            if sm is not None:
                y0, y1 = sm[k]
                stat["mistse_vl"] += 1
            else:
                y0, y1 = 0, VYSOTA
                stat["bez_ramky"] += 1
            fol = [x for x in re.findall(r"\d+", " ".join(v["folios"])) if x.strip("0")]
            recs.append({
                "page": stem, "part": str(part), "row": len(recs), "src_page": page,
                "_od": od, "_kl": (page, part),
                "y": f"{y0}-{max(y1, y0 + 1)}", "mistse": "vl", "golos": "vl",
                "no_read": (v.get("zsuv_z") or v.get("no_raw") or v.get("literna")
                            or ("" if v.get("no") is None else str(v["no"]))),
                "_literna": bool(v.get("literna")), "_vstavka": bool(v.get("vstavka")),
                "no_old": v.get("old") or "", "title": _zlyty(v["title"]),
                "end": " ".join(v["dates"]), "folios": fol[0] if fol else "",
                "_n": (_nomer_vl(v.get("no_raw") or "") if v.get("no") is not None else (None, ""))})
            if recs[-1]["_n"][0] is None and v.get("no") is not None:
                recs[-1]["_n"] = (v["no"], "")
            if v.get("zsuv"):
                recs[-1]["_dobudovano"] = True  # номер — з виправлення зсуву колонки №, не з читання
    # номери — у порядку сторінок ОПИСУ: архів буває викладає два аркуші переставленими
    poriadok = _poriadok_storinok(recs)
    za_opysom = sorted(recs, key=lambda r: (poriadok.index(r["_od"]), r["row"]))
    _nomery(za_opysom)
    _lantsiuzhkom(za_opysom)
    out_tsv = Path(out_tsv)
    out_tsv.parent.mkdir(parents=True, exist_ok=True)
    with out_tsv.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=KOLONKY, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        for r in recs:
            roky = [int(y) for y in _ROK.findall(r["end"])]
            w.writerow({**r, "opys": opys, "year_from": min(roky) if roky else "",
                        "year_to": max(roky) if roky else ""})
    return {"cases": len(recs), "pages": len(st),
            "z_nomerom": sum(1 for r in recs if r["no"] != ""),
            "pidtverdzheno": sum(1 for r in recs if r["confirmed"]), **stat}
