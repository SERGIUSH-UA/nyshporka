"""👁 Гортач: показати, звідки взявся рядок тексту.

Правило, на якому тримається весь пошук роду: **виявити ≠ перевірити**. Машина
подає кандидата, вирішує око — і другий рушій тут не суддя, бо ознака в
пікселях. Доти, доки дивитись нічим, кожна знахідка лишається здогадом.

🔴 Вартість перегляду рахується геометрією, а не бажанням. Ціла сторінка для
моделі коштує близько 1550 токенів, рядок 1600×190 — близько 400. Різниця в
чотири рази на кожну звірку, а звірок за сеанс бувають десятки. Тому дефолт —
рядок, а сторінка вимагає явного слова.

🔴 Рамка домальовується, коли беремо рядок із запасом. Без неї модель бачить
три рядки й не знає, який із них оцінює, — і чесно оцінює не той.
"""
from __future__ import annotations

import base64
import io
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

Region = Literal["line", "page"]

#: Скільки пікселів навколо рядка лишати. Рядок скоропису має виносні елементи
#: (петлі «д», «р», «у»), і впритул обрізаний рядок читається гірше за оригінал.
DEFAULT_PAD = 24

#: Стеля ширини вирізки рядка. Ширше не робить читабельнішим, лише дорожчим.
LINE_MAX_W = 1600
#: Стеля сторони для повної сторінки.
PAGE_MAX = 1400


class ViewError(RuntimeError):
    """Показати нема чого — з поясненням, чому саме."""


@dataclass(frozen=True)
class Shot:
    """Готове зображення + що на ньому."""

    png: bytes
    width: int
    height: int
    region: Region
    line: int | None = None
    text: str = ""
    note: str = ""

    @property
    def data_url(self) -> str:
        return "data:image/png;base64," + base64.b64encode(self.png).decode("ascii")

    def as_dict(self) -> dict[str, Any]:
        return {"region": self.region, "line": self.line, "width": self.width,
                "height": self.height, "text": self.text, "note": self.note}


def turn(im: Any, orient: int) -> Any:
    """Повернути так, як повертав раннер перед читанням: `orient` градусів
    ПРОТИ годинникової (`Image.ROTATE_*`, див. `runner.rotated`).

    🔴 Сторінку прогону тут повертало `im.rotate(-orient)`, тобто ЗА
    годинниковою. На сторінці з `orient` 90 чи 270 це давало аркуш догори
    дриґом відносно того, що бачив рушій, і рамки рядків лягали на чужі
    місця. Помітили, коли кроп (`text crop`) став брати сторінку з того
    самого рендера, що й перегляд: кроп повертав як раннер, а перегляд навпаки.
    """
    from PIL import Image

    how = {90: Image.Transpose.ROTATE_90, 180: Image.Transpose.ROTATE_180,
           270: Image.Transpose.ROTATE_270}.get(int(orient or 0) % 360)
    return im.transpose(how) if how is not None else im


def _open_rotated(src: Path, orient: int) -> Any:
    """Кадр, повернутий на `orient` ЗА годинниковою — конвенція мети нарізки
    лабораторії трену (`train.cut.page_image`), а НЕ мети прогону.

    ⚠ Мета прогону пише кут проти годинникової (`runner.rotated`); сторінку
    прогону повертає `turn`.
    """
    from PIL import Image

    with Image.open(src) as raw:
        im = raw.convert("RGB")
    # 🔴 Той самий кут, яким користувався OCR. Рамки рядків лежать у
    # координатах повернутого зображення; показати неповернуте означає
    # покласти рамку на чуже місце — і виглядатиме це як «модель марить».
    if orient:
        im = im.rotate(-orient, expand=True)
    return im


def _open_run_scan(src: Path, orient: int, size: Any = None) -> Any:
    """Скан сторінки прогону, повернутий так, як його читав раннер.

    Кадр із міткою «догори ногами» спершу повертається на 180°, «на боці» —
    за міткою, якщо так його бачив рушій (`utils.exif.engine_base`, вирішує
    геометрія `size`), і в тих координатах лежать рамки.
    """
    from PIL import Image

    from nyshporka.utils.exif import engine_base

    with Image.open(src) as raw:
        im = engine_base(raw, int(orient or 0), size)
    return turn(im, orient)


#: Останні відрендерені сторінки: (run, page) → PNG.
#: 🔴 Кеш тут не оптимізація «про всяк випадок». Гортач кличуть порядково —
#: людина клацає рядок за рядком однієї сторінки, — а рендер сторінки з PDF на
#: 1200 аркушів коштує близько шести секунд. Без кешу перегляд двадцяти рядків
#: перетворюється на дві хвилини очікування, і ним просто не користуються.
#: Розмір навмисно малий: сторінка важить мегабайти.
_RENDER_CACHE: dict[tuple[str, str, str, int], bytes] = {}
_RENDER_CACHE_MAX = 4


def _cached_render(run: str, page: str, case_dir: str, width: int,
                   make: Callable[[], bytes]) -> bytes:
    # 🔴 Тека — частина ключа. Справа часто лежить у кількох теках (оригінали,
    # зменшені копії для хмари, посторінковий рендер), і `_page_image` пробує їх
    # по черзі. Без теки в ключі друга ітерація дістала б із кешу сторінку
    # першої теки — тобто рівно те, від чого захищається весь цей модуль:
    # чужий аркуш під правильним підписом. Ширина — теж: кроп просить сторінку
    # у розмірі геометрії рушія, перегляд — у своєму.
    key = (run, page, case_dir, width)
    hit = _RENDER_CACHE.get(key)
    if hit is not None:
        return hit
    png: bytes = make()
    if len(_RENDER_CACHE) >= _RENDER_CACHE_MAX:
        _RENDER_CACHE.pop(next(iter(_RENDER_CACHE)))
    _RENDER_CACHE[key] = png
    return png


def shell_arg(value: str) -> str:
    """Аргумент для оболонки: у лапках, якщо в ньому є пробіл чи дужка.

    🔴 Не косметика. Імена прогонів беруться з назв тек, а ті в людей виглядають
    як «ДАКрО 705-1-1 (Н-Арх - Варваринська церква 1882-1884)» — з пробілами й
    дужками. Підказка, зліплена без лапок, розсипається на десяток аргументів у
    будь-якій оболонці, тобто скопійована команда падає, і людина читає це як
    «порада не працює» (звіт користувача 29.08.2026).
    ⚠ Подвійні лапки, а не одинарні: в іменах трапляється апостроф («Мар'янівка»),
    і одинарні лапки на ньому б і зламались. Символу «"» у назві теки не буває —
    Windows його не дозволяє, а POSIX-теки з ним у цей шлях не потрапляють.
    """
    s = str(value or "")
    if s and not (s != s.strip() or any(c in s for c in " 	()[]&|;<>$`\"\\")):
        return s
    # ⚠ Усередині подвійних лапок POSIX-оболонка ВСЕ ОДНО розкриває `$` і
    # зворотну лапку — тобто тека з іменем `спр-100$HOME` дала б підказку, яка
    # тихо підставить чуже значення замість того, щоб хоча б чесно впасти. Тому
    # ці символи екрануються, а не просто загортаються.
    for ch in ("\\", '"', "$", "`"):
        s = s.replace(ch, "\\" + ch)
    return f'"{s}"' 


def _page_image(run: str, page: str) -> Any:
    """Зображення сторінки: готовий скан або рендер зі справи-PDF.

    🔴 Другий шлях не «про всяк випадок». Хмарний прогін розгортає PDF у кадри
    на орендованому боксі; на диску лишається текст, а кадрів немає ніде. Без
    рендера на вимогу гортач сліпий саме на найбільших справах — тих, які
    взагалі мають сенс читати машиною.
    """
    from nyshporka import htr_store as S

    got = S.resolve_scan(run, page)
    if got is not None:
        from nyshporka.search.textops import _geometry_size

        src, orient = got
        return _open_run_scan(src, orient, _geometry_size(run, page))
    try:
        im, orient, _pdf, _index = pdf_page(run, page)
    except ViewError as exc:
        if why := S.why_no_frame(run, page):
            raise ViewError(f"сторінку «{page}» показати нічим: {why}") from exc
        raise
    return turn(im, orient)


def _page_image_for_eye(run: str, page: str) -> tuple[Any, str]:
    """Як `_page_image`, але для показу людині: третім шляхом — онлайн-оригінал.

    Повертає (зображення, примітка). Примітка порожня, коли аркуш локальний, і
    називає джерело з адресою, коли його взято з мережі (`htr.online`).
    🔴 Лише для показу: `_page_image` кличе й нарізка навчальних даних, а їй
    мініатюра джерела замість кадру, який читав рушій, не годиться.
    """
    try:
        return _page_image(run, page), ""
    except ViewError as exc:
        from nyshporka.htr import online as ON

        try:
            got = ON.page_image(run, page)
        except ON.OnlineError as exc2:
            raise ViewError(f"{exc}\n  онлайн-оригінал: {exc2}") from exc2
        return turn(got.image, got.orient), (f"кадру на цій машині немає — аркуш з "
                                             f"онлайн-оригіналу: {got.label} ({got.url})")


def pdf_page(run: str, page: str, *, width: int | None = None
             ) -> tuple[Any, int, Path, int]:
    """Сторінка справи-PDF, що відповідає кадру прогону, — НЕПОВЕРНУТА.

    Повертає (зображення, `orient` з мети, файл PDF, індекс сторінки з нуля).
    Поворот лишається викликачеві: перегляд і кроп повертають по-своєму
    (кроп ще звіряє орієнтацію з геометрією), а рендер у них спільний.
    `width` — ширина рендера; кроп просить ширину геометрії рушія, тож рамки
    лягають без перерахунку масштабу.
    """
    from PIL import Image

    from nyshporka import htr_store as S
    from nyshporka.htr import pdfpage as P

    w = int(width or P.DEFAULT_WIDTH)
    meta = S.load_meta(run) or {}
    frames = list(meta.get("pages") or {})
    # Скільки кадрів мала справа, а не скільки прочитано. Частковий прогін без
    # цього знаменника не міг довести відповідність — див. `pdfpage.mapping`.
    total = meta.get("frames_total")
    total = int(total) if isinstance(total, (int, float, str)) and str(total).isdigit() else None
    orient = int((meta.get("pages") or {}).get(page, {}).get("orient") or 0)
    # 🔴 Причини відмови збираємо, а не ковтаємо. `mapping()` формулює чотири
    # різні причини поіменно («немає PDF», «сторінок 3772, а кадрів 3771»,
    # «нумерація не щільна»), а до людини доїжджало одне узагальнене «або…, або…»
    # — тобто підказка, з якою нічого не зробиш. Ціна тут не косметична: за
    # кожною з причин стоїть інша дія (докласти PDF, перепрогнати, прив'язати
    # справу), і не назвати її означає лишити людину гадати.
    why: list[str] = []
    tried = 0
    for case_dir in _case_dirs(run, meta):
        tried += 1

        def make(d: Path = case_dir) -> bytes:
            return P.render(d, frames, page, width=w, total=total)

        try:
            png = _cached_render(run, page, str(case_dir), w, make)
            no = P.frame_number(page)
            path, index = P.mapping(case_dir, frames, total).locate(int(no or 0))
        except P.PdfPageError as exc:
            why.append(f"{case_dir.name}: {exc}")
            continue                      # інша тека — інша спроба
        except Exception as exc:
            why.append(f"{case_dir.name}: {type(exc).__name__}: {exc}")
            continue
        with Image.open(io.BytesIO(png)) as raw:
            im = raw.convert("RGB")
        return im, orient, path, index

    if not tried and meta.get("case_key"):
        # 🔴 Справа відома, а кадрів на машині немає — так лягає текст, узятий
        # із Супряги. Порада «прив'яжіть прогін» тут вела в глухий кут: прогін
        # уже прив'язаний, бракує самих кадрів (прохід новачка 23.10.2026).
        raise ViewError(
            f"сторінку «{page}» показати нічим: кадрів справи {meta['case_key']} на "
            f"цій машині немає — текст прочитано без них (узято з Супряги чи з "
            f"іншої машини). Рядки праворуч читаються й так. Щоб бачити аркуш, "
            f"завантажте кадри справи («Каталоги» → шифра справи), і текст ляже "
            f"на них після перезбірки реєстру.")
    if not tried:
        raise ViewError(
            f"сторінку «{page}» показати нічим: готового скану немає, і теки "
            f"справи цей прогін не називає (у меті або чужий шлях, або нічого). "
            f"Прив'яжіть прогін до справи на екрані «Прогони», у блоці нічиїх, "
            f"або командою: nysh cases bind {shell_arg(run)} <ключ>")
    raise ViewError(
        f"сторінку «{page}» показати нічим: готового скану немає, а зі справи "
        f"її не відтворити. Показати не той аркуш гірше, ніж не показати.\n  "
        + "\n  ".join(why))


def _case_dirs(run: str, meta: dict[str, Any]) -> list[Path]:
    """Теки, де може лежати матеріал справи — з мети й з реєстру."""
    from nyshporka import htr_store as S

    out: list[Path] = []
    base = S.under_raw(meta.get("case_dir") or "")
    if base is not None and base.is_dir():
        out.append(base)
    for d in S._case_dirs_via_registry(run):
        if d not in out:
            out.append(d)
    return out


def shot(run: str, page: str, *, line: int | None = None,
         region: Region = "line", pad: int = DEFAULT_PAD,
         annotate: bool = True) -> Shot:
    """Зображення сторінки або одного її рядка.

    `line` — номер рядка в `.txt` прогону (з нуля); він же індекс рамки.
    """
    from PIL import ImageDraw

    from nyshporka import htr_store as S

    im, source_note = _page_image_for_eye(run, page)

    geo = S.page_lines(run, page) or {}
    boxes = geo.get("boxes") or []
    # `read_page_text` віддає готовий перелік рядків (ключ `lines`), а не один
    # рядок тексту. Індекс тут == індекс рамки: вирівнювання гарантує прогін.
    text_lines: list[str] = list((S.read_page_text(run, page) or {}).get("lines") or [])

    if region == "page" or line is None:
        note = ""
        if line is not None:
            note = "рамок рядків у цьому прогоні немає — показано всю сторінку"
        im.thumbnail((PAGE_MAX, PAGE_MAX))
        return Shot(png=_png(im), width=im.width, height=im.height,
                    region="page", line=line,
                    text="\n".join(text_lines), note=_join(note, source_note))

    if not boxes:
        # Прогони до 2026-08-09 рамок не писали. Це не помилка — але й мовчки
        # віддати сторінку замість рядка не можна: вартість інша вчетверо.
        im.thumbnail((PAGE_MAX, PAGE_MAX))
        return Shot(png=_png(im), width=im.width, height=im.height,
                    region="page", line=line, text="\n".join(text_lines),
                    note=_join(geo.get("why")
                               or "прогін не зберіг рамок рядків — показано всю сторінку",
                               source_note))
    if not 0 <= line < len(boxes):
        raise ViewError(f"рядка {line} немає: у сторінці їх {len(boxes)}")

    # 🔴 Рамку масштабуємо під фактичне зображення, і це не запобіжник «на
    # всяк випадок». Рамки лежать у координатах того зображення, яке читав
    # прогін (`size` у `.lines.json`), а показуємо ми або той самий скан
    # (масштаб 1.0), або рендер із PDF — а він завжди виходить шириною
    # `pdfpage.DEFAULT_WIDTH`. Розійшлися ширини — і кроп рядка з'їжджає:
    # людина бачить сусідній рядок, вважаючи, що бачить свій. Тобто канал
    # «рендер із PDF» був коректний лише для цілої сторінки.
    kx, ky = _scale(geo.get("size"), im)
    x0, y0, x1, y1 = (int(v) for v in boxes[line][:4])
    x0, x1 = int(x0 * kx), int(x1 * kx)
    y0, y1 = int(y0 * ky), int(y1 * ky)
    box = (max(0, x0 - pad), max(0, y0 - pad),
           min(im.width, x1 + pad), min(im.height, y1 + pad))
    crop = im.crop(box)
    if annotate and pad:
        # 🔴 Без рамки модель бачить кілька рядків і не знає, який оцінює.
        # Саме тому `pad` і `annotate` йдуть парою.
        d = ImageDraw.Draw(crop)
        d.rectangle([x0 - box[0], y0 - box[1], x1 - box[0], y1 - box[1]],
                    outline=(220, 40, 40), width=3)
    if crop.width > LINE_MAX_W:
        crop.thumbnail((LINE_MAX_W, LINE_MAX_W))
    txt = text_lines[line] if line < len(text_lines) else ""
    return Shot(png=_png(crop), width=crop.width, height=crop.height,
                region="line", line=line, text=txt, note=source_note)


def _join(*notes: str) -> str:
    return "; ".join(n for n in notes if n)


def _scale(size: Any, im: Any) -> tuple[float, float]:
    """Коефіцієнти «координати прогону → пікселі показаного зображення».

    `size` — розмір зображення, на якому прогін рахував рамки. Немає його
    (старі `.lines.json`) — лишаємо 1.0: гадати масштаб не можна, а рівний
    масштаб хоча б відповідає найчастішому випадку, коли показуємо той самий
    скан, який і читали.
    """
    try:
        w, h = int(size[0]), int(size[1])
    except (TypeError, ValueError, IndexError):
        return 1.0, 1.0
    if w <= 0 or h <= 0:
        return 1.0, 1.0
    return im.width / w, im.height / h


def _png(im: Any) -> bytes:
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
