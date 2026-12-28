"""🧰 Дії над прочитаним текстом поверх стору: контекст, кроп, голоси, покриття, картка.

Це те, що досі робилось одноразовими скриптами щоразу наново (заміряно на
190 сесіях: ~1 250 читань `.txt` із номером рядка, ~1 300 злиттів двох голосів,
878 кропів руками проти 318 інструментом, ~1 500 лічб сторінок). Кожна дія тут
відповідає одному повторюваному питанню дослідника:

* `ctx` — «який контекст довкола цього рядка» → сторінка, обидва голоси,
  сусіди за геометрією, роки справи, чи бачило око;
* `crop` — «покажи кроп» → вирізка рядка з кадру, з масштабом і поворотом, як
  їх бачив рушій, разом із наступним рядком;
* `voices` — «а що дав Дяк» → два голоси рядок до рядка, де зійшлись і де ні;
* `coverage` — «що не дивились» → кадри → прочитано → у сторі → чим шукали →
  скільки бачило око;
* `whatis` — «що це за справа» → картка з реєстру, паспорта, прогонів і тексту.

🔴 Жодна дія не ходить по теці прогонів: текст і геометрія беруться зі стору,
кадр — за адресою з мети або реєстру справ, паспорт — одним читанням файлу.
"""
from __future__ import annotations

import contextlib
import json
import re
import time
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from nyshporka.search import store as ST
from nyshporka.utils.exif import engine_base

_DIGITS = re.compile(r"\d+")


# ── адресація ────────────────────────────────────────────────────────────────
def _page_num(name: str) -> int | None:
    """Номер сторінки з імені кадру — ОСТАННЯ група цифр.

    Кадри називають і `0037.JPG`, і `Image00037.jpg`, і `cdiak224-712_0037.txt`;
    людина ж каже «скан 37». Порівнюються числа, а не рядки.
    """
    m = _DIGITS.findall(Path(name).stem)
    return int(m[-1]) if m else None


_PAGE_KEY = re.compile(r"(\d+)(\D*)$")


def _page_key(name: str) -> tuple[int, str] | None:
    """(номер, літерний хвіст): «0001b» → (1, «b»), «Image00037» → (37, «»).

    🔴 Хвіст значущий: розвороти «0001a»/«0001b» ділять номер, і збіг лише за
    числом мовчки віддавав аркуш «a» замість «b» — 50 тис. таких сторінок у
    живому сторі (рецензія 08.09, третій раунд).
    """
    m = _PAGE_KEY.search(Path(name).stem)
    return (int(m.group(1)), m.group(2).lower()) if m else None


def scope_runs(scope: str | Sequence[str]) -> dict[str, Any]:
    """Прогони області: справа, прогін або порожньо. ValueError — не впізнано.

    🔴 Названий прогін розширюється до всіх голосів тієї самої справи. Людина
    називає теку Писаря, а питає «що дав Дяк»: побратим лежить поруч, з тим
    самим ключем або тією самою текою кадрів, і без нього другого голосу не
    було б ні в контексті, ні в порівнянні.
    """
    from nyshporka import htr_store as S

    sc = S.runs_for_scope(scope)
    if sc.get("kind") == "run" and sc["rows"]:
        me = sc["rows"][0]
        key = str(me.get("case_canon") or "").strip() or S._canon_case_key(
            (me.get("case_key") or "").strip())
        # 🔴 тека кадрів — ознака побратима лише на цій машині й лише при
        # ключах, що не суперечать: хмарний слот `/tmp/htrcase/…` і тека
        # стейджингу бувають спільні для різних справ (`same_frames`).
        # Ключі — канонічні: мета пише і шифру, і ключ до 0.22.
        others = [r for r in S.list_cases()
                  if r.get("name") != me.get("name")
                  and ((key and (str(r.get("case_canon") or "").strip()
                                 or S._canon_case_key((r.get("case_key") or "").strip()))
                        == key)
                       or S.same_frames(me.get("case_dir"), me.get("case_canon") or "",
                                        r.get("case_dir"), r.get("case_canon") or ""))]
        sc = {**sc, "rows": [me, *others]}
    return sc


def find_page(conn: Any, run: str, page: str) -> str | None:
    """Ім'я сторінки прогону за тим, як її назвала людина.

    Спершу точний збіг імені чи основи, далі — за номером: «73», «0073»,
    «00073.jpg», «Image00073» — усе одна сторінка.
    """
    row = conn.execute(
        "select p.page from pages p join runs r on r.id=p.run_id "
        "where r.run=? and (p.page=? or p.stem=?)", (run, page, Path(page).stem)).fetchone()
    if row:
        return str(row[0])
    want = _page_key(page)
    if want is None:
        return None
    pages = [str(pg) for (pg,) in conn.execute(
        "select p.page from pages p join runs r on r.id=p.run_id where r.run=? "
        "order by p.id", (run,))]
    # 🔴 Спершу номер кадру У СПРАВІ, де ім'я його несе окремо від id джерела
    # (`0037_f351120`): остання група цифр такого імені — id кадру на сайті
    # архіву, і «скан 37» справи з ARCHIUM доти не знаходився взагалі.
    if not want[1]:
        from nyshporka.core import framename

        for pg in pages:
            if framename.parse(pg).n == want[0]:
                return pg
    for pg in pages:
        if _page_key(pg) == want:
            return pg
    if want[1]:
        return None
    # «73» без хвоста, а сторінки лише з хвостами — перша за номером
    for pg in pages:
        if _page_num(pg) == want[0]:
            return pg
    return None


#: Голоси з ВЛАСНОЮ нарізкою сторінки: клітинки бланка й письмо боком. Читає їх та сама
#: модель, що й сторінку, тож мітка — ще й із суфіксом, а рядок N у них — інший рядок.
OWN_CUT = ("cells", "vert")


def _own_cut(run: str) -> str:
    tag = run.rsplit("-", 1)[-1]
    return tag if tag in OWN_CUT and tag != run else ""


def _voices_of(rows: list[dict[str, Any]], named: bool = False) -> list[tuple[str, str]]:
    """(прогін, мітка голосу) для всіх прогонів області, по одному на модель.

    Голоси з власною нарізкою — після решти, хоч би як їх віддав реєстр: перший голос стає
    основою сторінки. `named` — прогін назвали прямо, тоді він лишається першим."""
    head, tail = (rows[:1], rows[1:]) if named else ([], rows)
    rows = [*head, *sorted(tail, key=lambda r: bool(_own_cut(str(r["name"]))))]
    out: list[tuple[str, str]] = []
    for r in rows:
        ids = r.get("engine_ids") or [r.get("engine_id") or r.get("engine") or "?"]
        run = str(r["name"])
        label = "+".join(str(x) for x in ids)
        out.append((run, f"{label}·{cut}" if (cut := _own_cut(run)) else label))
    return out


def _same_cut(voices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Голоси, які можна ставити рядок до рядка: перший і ті, що не мають власної нарізки.

    Перший — той, чиї рядки показують; назвали голос клітинок прямо — він і буде першим."""
    if _own_cut(str(voices[0]["run"])):
        return voices[:1]
    return [v for v in voices if not _own_cut(str(v["run"]))]


# ── контекст ─────────────────────────────────────────────────────────────────
def ctx(scope: str, page: str, line: int | None = None, *, window: int = 4,
        full: bool = False) -> dict[str, Any]:
    """Сторінка навколо рядка: усі голоси, сусіди за геометрією, роки, око.

    🔴 Сторінку читати сторінкою, не вікном (правило з приватного конвеєра:
    класифікація по ±2 рядки — це фільтр, а не контекст). Вікно тут лише
    обмежує друк; `full` віддає всю сторінку.
    """
    from nyshporka import htr_store as S

    sc = scope_runs(scope)
    rows = sc["rows"]
    if not rows:
        return {"error": f"у області «{scope}» немає жодного прогону"}
    try:
        conn = ST.connect(readonly=True)
    except RuntimeError as exc:
        return {"error": str(exc)}
    try:
        voices: list[dict[str, Any]] = []
        pid_main: int | None = None
        page_name = ""
        for run, label in _voices_of(rows, sc.get("kind") == "run"):
            pg = find_page(conn, run, page)
            if pg is None:
                continue
            text = ST.page_text(run, pg, conn) or []
            voices.append({"run": run, "voice": label, "page": pg, "lines": text})
            if pid_main is None:
                pid_main = ST._page_id(conn, run, pg)
                page_name = pg
        if not voices or pid_main is None:
            return {"error": f"сторінки «{page}» немає в жодному прогоні області «{scope}»"}
        geo = ST._page_lines(conn, pid_main)
    finally:
        conn.close()
    base = voices[0]["lines"]
    n = len(base)
    succ = {ln.no: ln.succ for ln in geo if ln.succ}
    pred = {v: k for k, v in succ.items()}
    if line is not None and not 1 <= line <= n:
        return {"error": f"рядка {line} немає: на сторінці {n} рядків"}
    if full or line is None:
        lo, hi = 1, n
    else:
        lo, hi = max(1, line - window), min(n, line + window)
    paired = _same_cut(voices)
    aligned = all(len(v["lines"]) == n for v in paired)
    out_lines: list[dict[str, Any]] = []
    for no in range(lo, hi + 1):
        item: dict[str, Any] = {"no": no, "text": base[no - 1] if no <= n else ""}
        if len(paired) > 1:
            item["voices"] = {v["voice"]: (v["lines"][no - 1] if no <= len(v["lines"]) else "")
                              for v in paired[1:]}
        if no == line:
            item["mark"] = "»"
        if succ.get(no):
            item["geo_next"] = succ[no]
        if pred.get(no):
            item["geo_prev"] = pred[no]
        out_lines.append(item)
    key = str(sc.get("key") or "")
    years = S.case_years(key) if key else (None, None)
    eye: dict[str, Any] | None = None
    notebook: list[dict[str, Any]] = []
    if key:
        with contextlib.suppress(Exception):
            from nyshporka.pagestore import store as PS

            ref = PS.resolve_case(key)
            st = PS.case_status(ref, scans=[page_name])
            eye = (st.get("scans") or [{}])[0]
            notebook = _notebook_readings(ref, page_name)
    # Звірене оком читання стає поряд із рядком лише на ТІЙ САМІЙ нарізці:
    # номер рядка має сенс тільки в прогоні, на який його записано. Решта
    # лишається окремим блоком зі своїм прогоном і номером.
    runs_same_cut = {v["run"] for v in voices if len(v["lines"]) == n}
    for it in out_lines:
        mine = [r for r in notebook if r.get("run") in runs_same_cut
                and r.get("line_no") == it["no"]]
        if mine:
            it["notebook"] = mine
    return {"scope": sc["kind"], "case_key": key, "shifra": sc.get("shifra") or "",
            "page": page_name, "line": line, "lines_total": n,
            "voices": [{"run": v["run"], "voice": v["voice"]} for v in voices],
            "aligned": aligned, "years": list(years), "eye": eye,
            "notebook": notebook,
            "geo_next": succ.get(line) if line else None,
            "geo_prev": pred.get(line) if line else None,
            "scan_link": _scan_link(str(voices[0]["run"]), page_name),
            "window": out_lines}


def _notebook_readings(ref: Any, page: str) -> list[dict[str, Any]]:
    """Звірені оком читання сторінки з нотатника справи — свої й чужі."""
    from nyshporka.pagestore import notebook as NB
    from nyshporka.pagestore import store as PS

    cf = PS.load_case(ref)
    if cf is None:
        return []
    out: list[dict[str, Any]] = []
    for n in NB.readings_for(cf.notes, page):
        out.append({"uid": n.uid, "text": n.text,
                    "run": n.line.run if n.line else "",
                    "line_no": n.line.line_no if n.line else None,
                    "was": n.was.text if n.was else "",
                    "reader": n.reader, "model": n.model,
                    "by": n.origin.by if n.origin else "",
                    "confidence": n.confidence})
    return out


def _scan_link(run: str, page: str) -> dict[str, str] | None:
    """Де ця сторінка в джерелі сканів — для звірки оком і цитати.

    Поки що вміє Сканотеку ПТГ: розворот, розрізаний на дві сторінки, має
    в джерелі один номер скана, і без переведення назад людина не знайде
    сторінку, яку бачить у декоді (`core.skanoteka`). Помилка тут не валить
    відповідь: посилання — довідка, а не умова.
    """
    try:
        from nyshporka.core import skanoteka

        return skanoteka.page_link(run, page)
    except Exception:
        return None


# ── кроп ─────────────────────────────────────────────────────────────────────
def _rotated(im: Any, orient: int) -> Any:
    from PIL import Image

    if orient == 90:
        return im.transpose(Image.Transpose.ROTATE_90)
    if orient == 180:
        return im.transpose(Image.Transpose.ROTATE_180)
    if orient == 270:
        return im.transpose(Image.Transpose.ROTATE_270)
    return im


def _geometry_size(run: str, page: str) -> list[int] | None:
    """Розмір зображення, у якому лежать рамки: свій `.lines.json`, інакше —
    побратима тієї самої справи (стор позичає в нього й рамки)."""
    from nyshporka import htr_store as S

    geom = S.page_lines(run, page) or {}
    size = geom.get("size")
    if size:
        return [int(size[0]), int(size[1])]
    if "-" in run:
        base = run.rsplit("-", 1)[0]
        bmeta, mine = S.load_meta(base) or {}, S.load_meta(run) or {}
        mk, bk = (mine.get("case_key") or "").strip(), (bmeta.get("case_key") or "").strip()
        same = (mk and mk == bk) or S.same_frames(
            mine.get("case_dir"), S._canon_case_key(mk), bmeta.get("case_dir"),
            S._canon_case_key(bk))
        if same:
            geom = S.page_lines(base, page) or {}
            size = geom.get("size")
            if size:
                return [int(size[0]), int(size[1])]
    return None


class FrameError(RuntimeError):
    """Кадру сторінки на цій машині немає — з причиною для людини."""


def engine_frame(run: str, page: str, *, online: bool = False) -> dict[str, Any]:
    """Кадр сторінки таким, яким його бачив рушій: повернутий, у масштабі рамок.

    Рамки рядків лежать у координатах тієї копії кадру, яку бачив рушій
    (повернутої на `orient` з мети й у розмірі `size` з `.lines.json`). Кадр на
    диску буває більший і неповернутий. Повертає `image` (RGB, повернуте),
    `k` — множник рамки до пікселів цього зображення, `orient`, `frame` і
    `frame_source` (`meta|registry|pdf|online:commons|online:archium`). Спільне
    для кропа пошуку й нарізки навчальних пар із нотатника (`train.notes`).

    `online` — коли ні скану, ні PDF немає, узяти сторінку з онлайн-оригіналу
    (`htr.online`). Лише для показу людині: нарізка навчальних даних мережею не
    ходить, бо мініатюра джерела не той кадр, який читав рушій.
    """
    from PIL import Image

    from nyshporka import htr_store as S

    size = _geometry_size(run, page)
    frame_link: dict[str, str] | None = None
    got = S.resolve_scan_how(run, page)
    if got is not None:
        src, orient, frame_source = got
        frame = str(src)
        with Image.open(src) as raw:
            # 🔴 Кадр із міткою EXIF рушій бачив повернутим (так його готує
            # стискач хмари, `utils.exif`), і рамки лежать у координатах
            # повернутого. Сирий кадр давав кроп із протилежного кута аркуша.
            # Мітку «на боці» (5–8) старі прогони читали сирою — вирішує
            # геометрія рушія (`engine_base`).
            base = engine_base(raw, int(orient or 0), size)
    else:
        # 🔴 Справа-PDF: хмарний прогін розгортав PDF у кадри на орендованому
        # боксі, тож кадрів на диску немає, а `page.view` ту саму сторінку
        # рендерив із PDF. Кроп відповідав «кадру немає», і гортач (`text sheet`)
        # ішов без кропів якраз на найбільших справах (відгук стороннього
        # користувача, жовтень 2026). Тепер шлях спільний із переглядом:
        # відповідність кадр → сторінка доводиться в `pdfpage.mapping`, а не
        # вгадується. Рендер — у ширину геометрії рушія до повороту, тож рамки
        # лягають без перерахунку.
        from nyshporka.htr import view as V

        meta_orient = int(((S.load_meta(run) or {}).get("pages") or {})
                          .get(page, {}).get("orient") or 0)
        width = None
        if size and size[0]:
            width = size[1] if meta_orient % 180 else size[0]
        try:
            base, orient, pdf, index = V.pdf_page(run, page, width=width)
            frame, frame_source = f"{pdf} · с.{index + 1}", "pdf"
        except V.ViewError as exc:
            if (why := S.why_no_frame(run, page)) and not online:
                raise FrameError(f"кадр для {run} · {page} не взято: {why}") from exc
            if not online:
                raise FrameError(f"кадру для {run} · {page} на цій машині немає, і з PDF "
                                 f"справи його не відтворити: {exc}") from exc
            from nyshporka.htr import online as ON

            try:
                remote = ON.page_image(run, page, width=width)
            except ON.OnlineError as exc2:
                raise FrameError(f"кадру для {run} · {page} на цій машині немає, з PDF "
                                 f"справи його не відтворити ({exc}), і з онлайн-оригіналу "
                                 f"теж: {exc2}") from exc2
            base, orient = remote.image, remote.orient
            frame, frame_source = remote.label, f"online:{remote.source}"
            frame_link = remote.scan_link()
    im = _rotated(base, int(orient))
    if im is not base:
        base.close()            # без повороту `_rotated` віддає той самий об'єкт
    k = 1.0
    if size and size[0]:
        if (im.width > im.height) != (size[0] > size[1]):
            im = im.transpose(Image.Transpose.ROTATE_270)
        k = im.width / float(size[0])
    out: dict[str, Any] = {"image": im, "k": k, "orient": int(orient), "frame": frame,
                           "frame_source": frame_source}
    if frame_link is not None:
        out["frame_link"] = frame_link
    return out


#: Рамка запису проти рамки рядка в геометрії прогону — допуск на округлення
#: (той самий, що в `train.notes.BOX_TOL`).
LINE_BOX_TOL = 2


def line_poly(run: str, page: str, line_no: int,
              bbox: Sequence[float]) -> list[list[float]] | None:
    """Полігон рядка `line_no` (з одиниці) з геометрії прогону; немає — None.

    Полігон береться лише тоді, коли рамка рядка в прогоні та сама, що в записі:
    прогін могли перечитати після звірки, і під тим самим номером тоді лежить
    інший рядок — його фігура обрізала б кроп звіреного.
    """
    from nyshporka import htr_store as S

    geom = S.page_lines(run, page) or {}
    boxes, polys = geom.get("boxes") or [], geom.get("polys") or []
    i = int(line_no) - 1
    if not (0 <= i < len(boxes) and i < len(polys)):
        return None
    box, poly = boxes[i], polys[i]
    if not box or not poly or len(poly) < 3 or len(box) < 4 or len(bbox) < 4:
        return None
    if any(abs(float(a) - float(b)) > LINE_BOX_TOL
           for a, b in zip(box[:4], bbox[:4], strict=True)):
        return None
    return [[float(x), float(y)] for x, y in poly]


def line_image(run: str, page: str, bbox: Sequence[float], *,
               poly: Sequence[Sequence[float]] | None = None) -> Any:
    """Рядок за рамкою рушія — PIL-зображення без полів і без сусідів.

    Для навчальної пари: кроп мусить бути саме тим рядком, який звірено, а не
    смугою з наступним, як у кропа пошуку (`crop(with_next=True)`).

    З `poly` (координати прогону, як і рамка) усе поза фігурою рядка — чорне:
    рядок скоропису йде похило, і прямокутник рамки захоплює сусідів. Чорне, а
    не біле — як у `train.cut.crop_by_poly` і в нарізці kraken.
    """
    fr = engine_frame(run, page)
    im, k = fr["image"], fr["k"]
    x0, y0, x1, y1 = (float(v) * k for v in bbox)
    box = (max(0, int(x0)), max(0, int(y0)), min(im.width, round(x1)),
           min(im.height, round(y1)))
    if box[2] <= box[0] or box[3] <= box[1]:
        raise FrameError(f"рамка {list(bbox)} поза кадром {run} · {page}")
    piece = im.crop(box)
    im.close()
    if poly and len(poly) >= 3:
        from PIL import Image

        mask = poly_mask(piece.size,
                         [(float(x) * k - box[0], float(y) * k - box[1]) for x, y in poly])
        if mask is not None:
            black = Image.new(piece.mode, piece.size, "black")
            black.paste(piece, mask=mask)
            piece = black
    return piece


#: Найменша частка рамки, яку мусить покрити полігон рядка, щоб кроп різали ним.
POLY_MIN_COVER = 0.2


def poly_mask(size: tuple[int, int], pts: Sequence[tuple[float, float]]) -> Any:
    """Маска полігона в координатах кропа; None — полігон негодящий.

    Вироджений полігон (точки на одній прямій), полігон поза рамкою чи в іншому
    масштабі дав би чорний кроп замість рядка. Такий відкидається, і кроп
    лишається прямокутним: рядок із сусідами кращий за порожній.
    """
    from PIL import Image, ImageDraw

    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).polygon(list(pts), fill=255)
    cover = sum(mask.histogram()[128:]) / max(1, size[0] * size[1])
    return mask if cover >= POLY_MIN_COVER else None


def crop(scope: str, page: str, line: int, *, with_next: bool = True, wide: bool = False,
         pad: int = 12, scale: float = 1.0, out: str | Path | None = None,
         with_prev: bool = False) -> dict[str, Any]:
    """Вирізка рядка з кадру — за рамкою рушія, з поворотом і масштабом.

    🔴 Рамки лежать у координатах тієї копії кадру, яку бачив рушій: повернутої
    на `orient` з мети й у розмірі `size` з `.lines.json`. Кадр на диску буває
    інший — більший і неповернутий. Без обох поправок кроп ріже порожнє поле й
    читається як «пустий скан»; заміряно 07.09: три спроби по 40 с на один кроп.

    `with_next` бере в кроп ще й наступний рядок — за геометрією, коли вона
    показує наступника в іншій колонці, інакше за файлом: прізвище часто
    переноситься. `wide` — на всю ширину сторінки.
    """
    from PIL import Image

    sc = scope_runs(scope)
    rows = sc["rows"]
    try:
        conn = ST.connect(readonly=True)
    except RuntimeError as exc:
        return {"error": str(exc)}
    try:
        # 🔴 Рамки позичаються в іншого прогону лише при ТІЙ САМІЙ нарізці
        # (число рядків збігається): перший-ліпший прогін із рамками різав
        # рядок N із чужої сегментації, і картка гортача показувала чужий
        # рядок з виглядом правильного (рецензія 08.09). Названий прогін —
        # перший у переліку області.
        named: tuple[str, str, int, int, int] | None = None
        cands: list[tuple[str, str, int, int, int]] = []
        for r in rows:
            run = str(r["name"])
            pg = find_page(conn, run, page)
            if pg is None:
                continue
            pid = ST._page_id(conn, run, pg)
            if pid is None:
                continue
            row = conn.execute("select geo, nlines from pages where id=?", (pid,)).fetchone()
            item = (run, pg, pid, int(row[0] or 0), int(row[1] or 0))
            if named is None:
                named = item
            cands.append(item)
        if named is None:
            return {"error": f"сторінки «{page}» немає в області «{scope}»"}
        chosen = next((c for c in cands if c[3] and c[4] == named[4]), None)
        if chosen is None:
            return {"error": f"рамок для {named[0]} · {named[1]} немає: прогін без "
                             f"геометрії, а побратими з рамками мають іншу нарізку "
                             f"({named[4]} рядків тут)"}
        run, pg, pid = chosen[0], chosen[1], chosen[2]
        lines = ST._page_lines(conn, pid)
    finally:
        conn.close()
    by_no = {ln.no: ln for ln in lines}
    target = by_no.get(line)
    if target is None or target.box is None:
        return {"error": f"рамки рядка {line} у прогоні {run} немає — прогін без "
                         f"геометрії або рядок порожній"}
    tbox = target.box
    boxes = [tbox]
    joined = [line]

    # 🔴 Сусід іде в кроп лише тоді, коли його рамка на аркуші поруч: перетин по
    # горизонталі й щілина не більша за півтора рядки. Наступник «за файлом» у
    # табличному списку стоїть в іншій графі чи на пів сторінки нижче, і спільна
    # рамка давала смугу на всю колонку з шуканим словом десь угорі (ДАК 312-1-27,
    # 00168 р.118 → 616×2269; замір 15.09.2026). Номер і текст сусіда лишаються.
    def near(other: tuple[int, int, int, int]) -> bool:
        a = tbox
        if min(a[2], other[2]) <= max(a[0], other[0]):
            return False
        gap = max(other[1] - a[3], a[1] - other[3])
        return gap <= 1.5 * max(a[3] - a[1], other[3] - other[1])

    nxt_no: int | None = None
    if with_next:
        nxt_no = target.succ or (line + 1 if (line + 1) in by_no else None)
        nxt = by_no.get(nxt_no) if nxt_no else None
        nbox = nxt.box if nxt else None
        if nxt and nbox is not None and near(nbox):
            boxes.append(nbox)
            joined.append(nxt.no)
    # Хвіст після переносу («-щинскій») читається лише з ГОЛОВОЮ, а вона в
    # попередньому рядку — за геометрією (чий наступник цей рядок), інакше за файлом.
    prev_no: int | None = None
    if with_prev:
        prev_no = next((ln.no for ln in lines if ln.succ == line), None) \
            or (line - 1 if (line - 1) in by_no else None)
        prev = by_no.get(prev_no) if prev_no else None
        pbox = prev.box if prev else None
        if prev and pbox is not None and near(pbox):
            boxes.append(pbox)
            joined.append(prev.no)
    try:
        fr = engine_frame(run, pg, online=True)
    except FrameError as exc:
        return {"error": str(exc)}
    im, k, orient = fr["image"], fr["k"], fr["orient"]
    frame, frame_source = fr["frame"], fr["frame_source"]
    with im:
        x0 = float(min(b[0] for b in boxes) - pad)
        y0 = float(min(b[1] for b in boxes) - pad)
        x1 = float(max(b[2] for b in boxes) + pad)
        y1 = float(max(b[3] for b in boxes) + pad)
        if abs(k - 1.0) > 0.01:
            x0, y0, x1, y1 = (v * k for v in (x0, y0, x1, y1))
        if wide:
            x0, x1 = 0.0, float(im.width)
        box = (max(0, int(x0)), max(0, int(y0)), min(im.width, int(x1)), min(im.height, int(y1)))
        piece = im.crop(box)
        if scale != 1.0:
            piece = piece.resize((max(1, int(piece.width * scale)),
                                  max(1, int(piece.height * scale))),
                                 Image.Resampling.LANCZOS)
        if out is None:
            from nyshporka.core.workspace import workspace

            dst = workspace().derived / "crops" / run / f"{Path(pg).stem}_l{line}.png"
        else:
            dst = Path(out)
        dst.parent.mkdir(parents=True, exist_ok=True)
        piece.save(dst)
        return {"run": run, "page": pg, "line": line, "next": nxt_no, "prev": prev_no,
                "joined": joined,
                "frame": frame, "frame_source": frame_source,
                "scan_link": _scan_link(run, pg) or fr.get("frame_link"),
                "orient": int(orient), "scale_k": round(k, 3),
                "scale": scale,
                "box": list(box), "out": str(dst), "width": piece.width,
                "height": piece.height, "text": target.toks,
                "next_text": by_no[nxt_no].toks if nxt_no and nxt_no in by_no else "",
                "prev_text": by_no[prev_no].toks if prev_no and prev_no in by_no else ""}


# ── голоси ───────────────────────────────────────────────────────────────────
#: Поріг «зійшлись» по нормалізованому рядку. 97, а не 90: на рядку в 30 літер
#: одна заміна дає ~93, а одна літера — це вся різниця між двома прізвищами.
AGREE = 97


def voices(scope: str, page: str, *, lines: tuple[int, int] | None = None
           ) -> dict[str, Any]:
    """Два голоси рядок до рядка: де зійшлись, де розійшлись.

    🔴 Збіг голосів — надійне ЧИТАННЯ, не приналежність (правило приватного
    конвеєра): чужий рід читається так само надійно, як свій. Розбіжність —
    сигнал, що ознака в пікселях і судити має око.
    """
    from rapidfuzz import fuzz

    from nyshporka import htr_store as S

    sc = scope_runs(scope)
    rows = sc["rows"]
    try:
        conn = ST.connect(readonly=True)
    except RuntimeError as exc:
        return {"error": str(exc)}
    try:
        got: list[dict[str, Any]] = []
        for run, label in _voices_of(rows, sc.get("kind") == "run"):
            pg = find_page(conn, run, page)
            if pg is None:
                continue
            got.append({"run": run, "voice": label, "page": pg,
                        "lines": ST.page_text(run, pg, conn) or []})
    finally:
        conn.close()
    if not got:
        return {"error": f"сторінки «{page}» немає в області «{scope}»"}
    got = _same_cut(got)
    if len(got) < 2:
        return {"error": f"у області «{scope}» лише один голос ({got[0]['voice']}): "
                         f"порівнювати нема з чим", "voices": [got[0]["voice"]]}
    n = max(len(v["lines"]) for v in got)
    aligned = all(len(v["lines"]) == n for v in got)
    lo, hi = (1, n) if not lines else (max(1, lines[0]), min(n, lines[1]))
    out: list[dict[str, Any]] = []
    agree = disagree = 0
    for no in range(lo, hi + 1):
        texts = {v["voice"]: (v["lines"][no - 1] if no <= len(v["lines"]) else "")
                 for v in got}
        vals = [t for t in texts.values() if t.strip()]
        sim: float | None = None
        if len(vals) >= 2:
            sim = round(fuzz.ratio(S._norm(vals[0]), S._norm(vals[1])), 1)
            if sim >= AGREE:
                agree += 1
            else:
                disagree += 1
        out.append({"no": no, "sim": sim, "agree": (sim is not None and sim >= AGREE),
                    **texts})
    return {"scope": sc["kind"], "case_key": sc.get("key") or "", "page": got[0]["page"],
            "voices": [v["voice"] for v in got], "aligned": aligned,
            "lines_total": n, "agree": agree, "disagree": disagree, "lines": out}


# ── покриття ─────────────────────────────────────────────────────────────────
def coverage(scope: str = "", *, unsearched: bool = False, vyrizky: bool = False,
             limit: int = 300) -> dict[str, Any]:
    """Кадри → прочитано → у сторі → чим шукали → скільки бачило око.

    🔴 П'ять чисел, і всі з різних джерел: кадри й прочитане — з реєстру справ,
    свіжість — зі стору, «чим шукали» — зі сліду свіпу, око — зі сховища
    сторінок. Порахувати одне з іншого не можна: саме їх розбіжність і є
    відповіддю на «що не дивились».
    """
    from nyshporka.cases import db as CDB
    from nyshporka.search import trace as TRACE

    q = ""
    run_names: set[str] = set()
    if scope:
        try:
            sc = scope_runs(scope)
            q = str(sc.get("key") or "")
            run_names = {str(r["name"]) for r in sc["rows"]}
        except ValueError:
            q = scope
    try:
        rows = CDB.query_rows(q=q, kind="case", limit=0)
    except FileNotFoundError as exc:
        # Реєстру ще немає — це відповідь, а не поламка: без нього немає ні
        # кадрів, ні «прочитано», і покриття міряти нема від чого.
        return {"scope": scope, "unsearched": unsearched, "cases": [], "truncated": 0,
                "total": {"cases": 0, "frames": 0, "decoded": 0, "with_runs": 0,
                          "in_store": 0, "searched": 0, "eye_touched": 0},
                "why": str(exc)}
    if scope and q and not any(str(r.get("key")) == q for r in rows):
        rows = [r for r in rows if q.lower() in str(r.get("key") or "").lower()]
    elif scope and q:
        rows = [r for r in rows if str(r.get("key")) == q]
    elif scope and run_names:
        # Прогін без ключа справи: покриття лише тих рядків реєстру, що
        # згадують його, а не всього корпусу.
        rows = [r for r in rows
                if run_names & set(json.loads(r.get("htr_runs") or "[]")
                                   if isinstance(r.get("htr_runs"), str)
                                   else (r.get("htr_runs") or []))]
    known: dict[str, str] = {}
    if ST.exists():
        conn = ST.connect(readonly=True)
        try:
            known = ST.stamps(conn)
        finally:
            conn.close()
    out: list[dict[str, Any]] = []
    runs_of = {id(r): (json.loads(r["htr_runs"]) if isinstance(r.get("htr_runs"), str)
                       else list(r.get("htr_runs") or [])) for r in rows}
    # ⚡ Штампи — гуртом, одним переліком кореня (`stamps_for`), а не `stamp_of`
    # на кожен прогін серії: поштучно це три `stat` і питання власникам на прогін.
    now = ST.stamps_for(sorted({x for rr in runs_of.values() for x in rr})) if known else {}
    for r in rows:
        key = str(r.get("key") or "")
        runs = runs_of[id(r)]
        fresh = sum(1 for x in runs if known.get(x) and known[x] == now.get(x))
        searched = TRACE.of(key) if key else []
        item = {"key": key, "shifra": r.get("shifra") or "", "frames": int(r.get("frames") or 0),
                "decoded": int(r.get("htr_pages_max") or 0), "runs": len(runs),
                "in_store": fresh, "searched": [{"q": s.get("q"), "when": s.get("when"),
                                                 "channels": s.get("channels")}
                                                for s in searched[:3]],
                "eye_noted": int(r.get("pages_noted") or 0),
                "eye_full": int(r.get("pages_full") or 0),
                "fuzzy_stage": r.get("fuzzy_stage") or ""}
        if unsearched and (not runs or searched or item["fuzzy_stage"] not in ("", "none")):
            continue
        out.append(item)
    # ✂ Розмір справи на FS (`povnota`): «прочитано» вище міряє від наших кадрів, і
    # вирізка сіл виглядає там цілою справою. Лише для прочитаних — непрочитане й
    # так видно; без області — лише з `--vyrizky` (весь реєстр — тисячі ключів).
    if scope or vyrizky:
        from nyshporka.search import povnota as PV

        pv: dict[str, dict[str, Any]] = {}
        with contextlib.suppress(Exception):
            pv = PV.povnota([x["key"] for x in out if x["runs"]],
                            {x["key"]: x["decoded"] for x in out})
        from nyshporka.search import film_rest as FR

        for x in out:
            x["fs"] = pv.get(FR._norm_key(x["key"])) if x["key"] else None
        if vyrizky:
            out = [x for x in out if (x.get("fs") or {}).get("state") == "part"]
    total = {"cases": len(out), "frames": sum(x["frames"] for x in out),
             "decoded": sum(x["decoded"] for x in out),
             "with_runs": sum(1 for x in out if x["runs"]),
             "in_store": sum(1 for x in out if x["runs"] and x["in_store"] == x["runs"]),
             "searched": sum(1 for x in out if x["searched"] or x["fuzzy_stage"] not in ("", "none")),
             "eye_touched": sum(1 for x in out if x["eye_noted"]),
             "vyrizky": sum(1 for x in out if (x.get("fs") or {}).get("state") == "part"),
             "fs_unknown": sum(1 for x in out if (x.get("fs") or {}).get("state") == "unknown")}
    return {"scope": scope, "unsearched": unsearched, "vyrizky": vyrizky, "total": total,
            "cases": out[:limit], "truncated": max(0, len(out) - limit)}


# ── картка справи ────────────────────────────────────────────────────────────
_CAP_TOKEN = re.compile(r"^[A-ZА-ЯІЇЄҐѲѢ][^\W\d_]{4,}$")
_STOP = {"Священникъ", "Крестьяне", "Крестьянинъ", "Крестьянка", "Іоаннъ", "Марія",
         "Анна", "Иванъ", "Іосифъ", "Петръ", "Василій", "Григорій", "Николай", "Михаилъ",
         "Ѳеодоръ", "Стефанъ", "Евдокія", "Параскева", "Пелагія", "Екатерина"}


def whatis(scope: str) -> dict[str, Any]:
    """Картка справи: реєстр, паспорт, прогони, слід пошуку, око, слова тексту.

    «Топ слів» — найчастіші слова з великої літери в тексті головного прогону,
    без найпоширеніших імен і формул. Це не покажчик, а підказка: які прізвища
    й топоніми стоять у книзі найчастіше.
    """
    from nyshporka import htr_store as S
    from nyshporka.cases import db as CDB
    from nyshporka.search import trace as TRACE

    sc = scope_runs(scope)
    key = str(sc.get("key") or "")
    row: dict[str, Any] = {}
    if key:
        with contextlib.suppress(FileNotFoundError):
            for r in CDB.query_rows(q=key, limit=5):
                if str(r.get("key") or "") == key:
                    row = r
                    break
    source: dict[str, Any] = {}
    path = str(row.get("path") or "")
    if path:
        from nyshporka.core.workspace import workspace

        p = Path(path)
        p = p if p.is_absolute() else workspace().hub / p
        side = p / "_source.json" if p.is_dir() else p.parent / "_source.json"
        with contextlib.suppress(OSError, ValueError):
            source = json.loads(side.read_text(encoding="utf-8"))
    runs_out: list[dict[str, Any]] = []
    top: list[tuple[str, int]] = []
    if ST.exists():
        conn = ST.connect(readonly=True)
        try:
            for r in sc["rows"]:
                run = str(r["name"])
                got = conn.execute("select id, pages, lines, geo, model, script "
                                   "from runs where run=?", (run,)).fetchone()
                if not got:
                    runs_out.append({"run": run, "in_store": False})
                    continue
                runs_out.append({"run": run, "in_store": True, "pages": got[1],
                                 "lines": got[2], "geo": got[3], "model": got[4],
                                 "script": got[5], "engine_ids": r.get("engine_ids") or []})
            if runs_out and runs_out[0].get("in_store"):
                rid = conn.execute("select id from runs where run=?",
                                   (runs_out[0]["run"],)).fetchone()[0]
                cnt: Counter[str] = Counter()
                for (pid,) in conn.execute("select id from pages where run_id=?", (rid,)):
                    for ln in ST._raw_lines(conn, int(pid)):
                        for tok in S._TOKEN_RE.findall(ln):
                            if _CAP_TOKEN.match(tok) and tok not in _STOP:
                                cnt[tok] += 1
                top = cnt.most_common(20)
        finally:
            conn.close()
    phantoms: dict[str, int] = {}
    for r in sc["rows"]:
        with contextlib.suppress(Exception):
            ph = S.phantom_pages(str(r["name"]))
            phantoms[str(r["name"])] = len(ph.get("pages") or []) if isinstance(ph, dict) else 0
    eye: dict[str, Any] | None = None
    if key:
        with contextlib.suppress(Exception):
            from nyshporka.pagestore import store as PS

            eye = PS.case_status(PS.resolve_case(key))
    return {"scope": sc["kind"], "case_key": key, "shifra": sc.get("shifra") or row.get("shifra") or "",
            "title": row.get("title") or "", "years": [row.get("year_from"), row.get("year_to")],
            "place": row.get("place_raw") or "", "doc_type": row.get("doc_type") or "",
            "frames": row.get("frames"), "source": {k: source.get(k) for k in
                                                    ("archive", "shifra", "title", "record_type",
                                                     "place", "script", "langs", "year_from",
                                                     "year_to", "downloaded_via", "note")
                                                    if source.get(k) is not None},
            "runs": runs_out, "phantom_pages": phantoms,
            "searched": TRACE.of(key) if key else [],
            "eye": eye, "top_words": top}



# ── find: усі канали разом ───────────────────────────────────────────────────
#: Стем коротший за стільки літер названий у журналі окремо.
SHORT_STEM = 6
#: Чому канали роду не ганяли, коли запит не про рід.
_NOT_FAMILY = ("запит не про жоден рід із профілів простору — люди роду тут ні до "
               "чого")
#: Порада до `_NOT_FAMILY` — окремо: агентові й терміналу вона потрібна, а людині
#: в консолі показувати команду, яку нема куди набрати, не можна.
_NOT_FAMILY_FIX = "назвати рід явно: `--family <профіль>`, перелік: `nysh profile`"
#: Чому канали роду не ганяли, коли рід не впізнано через побитий файл профілів.
_PROFILE_BROKEN = "файл профілів не читається — написання й люди роду не підставлені"
_PROFILE_BROKEN_FIX = "виправити файл профілів: `nysh profile` покаже, де помилка"


def _query_is_profile(q: str, fam: Any = None) -> bool:
    """Чи запит є написанням прізвища роду — стемом, не схожістю.

    `fam` — рід, про який питаємо; без нього — рід, який підібрав запит серед
    усіх профілів файла (`profile.family_for_query`).
    """
    from nyshporka import htr_store as S

    try:
        from nyshporka.core import profile as PROF

        if fam is None:
            fam = PROF.family_for_query(q)
        if fam is None:
            return False
        forms, whose = PROF.forms_for_query(q, prof=fam)
    except Exception:
        return False
    if not whose:
        return False
    want = {S._norm(w) for w in S._TOKEN_RE.findall(q)}
    have = {S._norm(f) for f in forms} | {S._norm(whose)}
    have |= {S._norm(x) for x in (fam.all_spellings() or [])}
    subs = {S._norm(x) for x in (fam.substrings or ()) if x}
    if not want:
        return False
    if want <= {h for h in have if h}:
        return True
    # 🔴 Написання, якого профіль не вивів правилом, але яке несе його ПІДРЯДОК
    # («оваль», «kowal»), — теж про рід: саме таким рід реально знаходили на 96
    # балів, а точний гейт відрізав його разом із конфузером (рецензія 08.09,
    # третій раунд). Конфузер підрядка не має — «долин» не містить «долищ».
    return all(any(s and s in w for s in subs) for w in want)


def find(q: str, scope: str | Sequence[str] = "", *, thresh: int = 78, limit: int = 40,
         context: int = 1, family: str = "",
         with_terms: Sequence[str] = (), narrow: Any = None,
         run: str = "") -> dict[str, Any]:
    """Пошук роду в області — див. `_find_dispatch`; тут лише те, що область
    сама про себе каже журналу: названі справи без жодного прогону."""
    from nyshporka import htr_store as S

    with S.one_listing():
        res = _find_dispatch(q, scope, thresh=thresh, limit=limit, context=context,
                             family=family, with_terms=with_terms, narrow=narrow, run=run)
        empty: list[str] = []
        rest: list[dict[str, Any]] = []
        pv: dict[str, dict[str, Any]] = {}
        if scope and not run:
            from nyshporka.search import film_rest as FR

            with contextlib.suppress(ValueError):
                sc = S.runs_for_scope(scope)
                if not isinstance(scope, str):
                    empty = list(sc.get("empty_parts") or [])
                rest = FR.film_rest(sc)
                with contextlib.suppress(Exception):
                    from nyshporka.search import povnota as PV

                    pv = {k: v for k, v in PV.for_scope(sc).items() if v.get("state") == "part"}
    if isinstance(res.get("ledger"), dict):
        if empty:
            res["ledger"]["empty_parts"] = empty
        if rest:
            res["ledger"]["film_rest"] = rest
        if pv:
            res["ledger"]["povnota"] = pv
    return res


def read_since(day: str, scope: str | Sequence[str] = "") -> list[str]:
    """Справи (ключі), чиї прогони лягли в стор від дня `day` («2026-11-30»).

    🔴 «Що я прочитав за тиждень» — найчастіше питання після хвилі прогонів, і
    відповіді на нього не було: перелік збирали руками з бази стору, і він
    губив прогони без ключа справи (07.12.2026). Прогін без ключа йде своїм
    іменем — так само, як у серії. `scope` — перетин із названою областю.
    ValueError — дата не в формі РРРР-ММ-ДД або за нею нічого не прочитано.
    """
    from datetime import date

    from nyshporka import htr_store as S
    from nyshporka.search import store as ST

    try:
        date.fromisoformat(day.strip())
    except ValueError:
        raise ValueError(f"--since: дата «{day}» — потрібна форма РРРР-ММ-ДД") from None
    names = set(ST.runs_indexed_since(day.strip()))
    if not names:
        raise ValueError(f"від {day} у стор не лягло жодного прогону — шукати нема в чому")
    sc = S.runs_for_scope(scope) if scope else S.runs_for_scope("")
    out: list[str] = []
    for r in sc["rows"]:
        if str(r.get("name")) not in names:
            continue
        # 🔴 Прогін плівки — сам собі область: його «ключ справи» («ANRM/211/3/film005601612»,
        # «ANRM 88-_-film007785487») пошук не розбирає або не находить за ним жодного прогону,
        # і одна така назва валила весь `--since` (08.12.2026: 320 плівок із 539 справ).
        k = (str(r.get("name")) if r.get("plivka")
             else str(r.get("case_canon") or "").strip() or str(r.get("name")))
        out.append(k)
    got = list(dict.fromkeys(out))
    if not got:
        raise ValueError(f"від {day} прочитане є в сторі ({len(names)} прогонів), але жодного "
                         f"з них немає в переліку прогонів"
                         + (" названої області" if scope else "")
                         + " — їхні теки зникли з диска (`nysh text state`)")
    return got


def _find_dispatch(q: str, scope: str | Sequence[str] = "", *, thresh: int = 78,
                   limit: int = 40, context: int = 1, family: str = "",
                   with_terms: Sequence[str] = (), narrow: Any = None,
                   run: str = "") -> dict[str, Any]:
    """Пошук роду в області: одна справа, прогін, серія або кілька справ.

    `narrow` (`search.narrow.Narrow`) — рік і/або архів: область стає переліком
    справ у фільтрі й шукається як серія, кожна справа зі своїм журналом.
    ValueError — фільтр не лишив жодної справи (текст зі знаменником).

    🔴 Серія й перелік розкладаються на справи, а не шукаються одним заходом.
    Якорі (вікно років справи) і самоперевірка (аркуші, виписані оком)
    існують лише для однієї справи, тож спільний захід мовчки лишав без них
    усю серію, а знаменник «кадрів ?» не казав, яка справа прочитана не вся.
    Кожна справа тепер отримує повний пошук і свій запис у журналі заходу.

    `with_terms` (`--with`) — слова-ознаки для каналу запису: ім'я чи прізвище
    поруч із прізвищем запиту. Канал вмикається і там, де прізвище запиту не
    рід профілю, але потребує справи.

    `run` (`--run`) — лише цей голос, без решти прогонів справи (відгук №40):
    гортач з одного голосу, напр. того, що має рамки. Журнал тоді каже, що
    область звужена до прогону, і нуль стосується лише його.
    """
    from nyshporka import htr_store as S
    from nyshporka.pagestore import query as PQ
    from nyshporka.search import selfcheck as SC
    from nyshporka.search import trace as TRACE

    # 🔴 Один перелік прогонів на весь захід. Серія розкладається на справи, і
    # кожна питала перелік знову: на фонді зі 109 справ — 524 обходи кореня
    # прогонів, 46 с із 189 (замір 07.10.2026). Те саме для сховища сторінок,
    # канону самоперевірки й сліду: на ф.224 (1900 справ) обв'язка справи
    # коштувала в 8 разів більше за сам пошук (замір 19.10.2026).
    with (S.one_listing(), PQ.one_snapshot(), SC.one_snapshot(), TRACE.batch(),
          ST.one_stamps()):
        if run:
            try:
                sc_run = S.runs_for_scope(run)
            except ValueError:
                sc_run = {"kind": ""}
            if sc_run["kind"] != "run":
                return {"error": f"прогону «{run}» немає — `--run` приймає ім'я теки "
                                 f"прогону (`nysh text whatis <справа>` їх називає)"}
            want = ""
            if isinstance(scope, str) and scope:
                want = str(S.runs_for_scope(scope).get("key") or "")
            if want and sc_run.get("key") and str(sc_run["key"]) != want:
                return {"error": f"прогін «{run}» належить справі {sc_run['key']}, "
                                 f"а не {want}"}
            return _find_one(q, run, thresh=thresh, limit=limit, context=context,
                             family=family, with_terms=with_terms, one_run=True)
        if narrow is None and scope:
            sc0 = S.runs_for_scope(scope)
            if sc0["kind"] == "cases":
                from nyshporka.search import narrow as NR

                n_items = len(sc0.get("keys") or []) + sum(
                    1 for r in sc0["rows"] if not str(r.get("case_canon") or "").strip())
                if n_items > NR.SERIES_MAX:
                    # 🔴 Довгий перелік справ — одним проходом, як великий відбір за
                    # роком чи архівом. Справа за справою всіма каналами це години:
                    # 07.12.2026 перелік із 55 справ ANRM 211 ішов 9 хв, а тижневі
                    # 767 справ — понад годину, і якорі з записом давали 200 тис.
                    # хітів шуму. Журнал (`one_pass`) каже, які канали не ганяли.
                    narrow = NR.Narrow()
        if narrow is not None:
            from nyshporka.search import narrow as NR

            sc = NR.apply(S.runs_for_scope(scope or ""), narrow)
            items = len(sc["keys"]) + int(sc["narrow"].get("no_case_kept") or 0)
            if items <= NR.SERIES_MAX:
                res = _find_many(q, sc, thresh=thresh, limit=limit, context=context,
                                 family=family, with_terms=with_terms)
            else:
                # 🔴 Великий відбір — одним проходом, як корпус. Справами по одній
                # 4844 справи ДАХмО 1795–1858 шукались 45 хв (замір 03.11.2026);
                # канали імен і запису живуть у межах справи, тож тут вони
                # вимкнені так само, як на всьому корпусі, — і журнал це каже.
                res = _find_one(q, scope if isinstance(scope, str) else "",
                                thresh=thresh, limit=limit, context=context,
                                family=family, with_terms=with_terms, narrow=narrow,
                                scope_list=None if isinstance(scope, str) else list(scope))
            if isinstance(res.get("ledger"), dict):
                res["ledger"]["narrow"] = {**sc["narrow"],
                                           "one_pass": items > NR.SERIES_MAX}
            return res
        if scope:
            sc = S.runs_for_scope(scope)
            if sc["kind"] == "cases":
                return _find_many(q, sc, thresh=thresh, limit=limit, context=context,
                                  family=family, with_terms=with_terms)
        return _find_one(q, scope if isinstance(scope, str) else "", thresh=thresh,
                         limit=limit, context=context, family=family,
                         with_terms=with_terms)


def _find_many(q: str, sc: dict[str, Any], *, thresh: int, limit: int,
               context: int, family: str = "",
               with_terms: Sequence[str] = ()) -> dict[str, Any]:
    """`find` по кожній справі області й зведення.

    Прогін без ключа справи шукається сам по собі: викинути його з серії
    означало б нуль по тексту, якого ніхто не прошукав.
    """
    keys = [str(k) for k in (sc.get("keys") or []) if k]
    keyed = set(keys)
    loose = [str(r["name"]) for r in sc["rows"]
             if not str(r.get("case_canon") or "").strip()
             or str(r.get("case_canon")) not in keyed]
    from nyshporka.core import progress as P

    one: list[tuple[str, dict[str, Any]]] = []
    items = keys + loose
    stopped = False
    for i, k in enumerate(items, 1):
        if P.stopped():
            stopped = True
            break
        # Поступ — по справах серії. Внутрішній («блоки корпусу 1 із 1») для
        # кожної справи свій і лише перебивав би цей: стояло б «1 із 1» на
        # весь фонд (холодний прохід 07.10.2026: 151 с на одному рядку).
        P.report(i, len(items), "справи серії")
        with P.sink(None):
            got = _find_one(q, k, thresh=thresh, limit=limit, context=context,
                            family=family, with_terms=with_terms)
        if got.get("error"):
            return {"error": f"«{k}»: {got['error']}"}
        one.append((k, got))
        if got.get("stopped"):
            stopped = True
            break
    merged = _merge_finds(q, sc, one, limit=limit)
    merged["stopped"] = stopped
    return merged


def _sum_fold(parts: list[Any]) -> dict[str, Any]:
    """Звести `glue_fold` справ серії: числа додаються, `skipped` — якщо будь-де."""
    got = [p for p in parts if isinstance(p, dict)]
    return {"pages": sum(int(p.get("pages") or 0) for p in got),
            "folded": sum(int(p.get("folded") or 0) for p in got),
            "late": sum(int(p.get("late") or 0) for p in got),
            "skipped": any(p.get("skipped") for p in got),
            "total_exact": all(p.get("total_exact", True) for p in got)}


def _merge_finds(q: str, sc: dict[str, Any], one: list[tuple[str, dict[str, Any]]],
                 *, limit: int) -> dict[str, Any]:
    """Звести відповіді по справах в одну — з переліком справ у журналі."""
    from nyshporka.search import couples as COUPLES
    from nyshporka.search import rank as RANK

    def top(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        # Той самий порядок, що в одній справі (`rank.sort_key`): клас рангу,
        # вид збігу, бал. Сортування самим балом повертало на верхівку серії
        # «100» стема всередині чужого слова.
        return sorted(items, key=RANK.sort_key)[:limit]

    # Шифра з рядка переліку: резолвер без запису в бібліотеці не знає опису
    # («РГІА 592-?-941»), а паспорт прийнятого пакета його знає.
    by_key: dict[str, str] = {}
    for row in sc["rows"]:
        k0 = str(row.get("case_canon") or row.get("name") or "")
        if row.get("shifra"):
            by_key.setdefault(k0, str(row["shifra"]))
    hits: list[dict[str, Any]] = []
    anchors: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    couples: list[dict[str, Any]] = []
    cases: list[dict[str, Any]] = []
    for k, r in one:
        led = r["ledger"]
        shifra = by_key.get(k) or r.get("shifra") or ""
        for h in r.get("hits") or []:
            hits.append({**h, "case_key": r.get("case_key") or k,
                         "shifra": shifra or h.get("shifra") or ""})
        anc = r.get("anchor") or {}
        for h in anc.get("hits") or []:
            anchors.append({**h, "case_key": r.get("case_key") or k})
        cpl = r.get("couple") or {}
        for h in cpl.get("hits") or []:
            couples.append({**h, "case_key": r.get("case_key") or k,
                            "shifra": shifra or h.get("shifra") or ""})
        rec = r.get("record") or {}
        for h in rec.get("hits") or []:
            records.append({**h, "case_key": r.get("case_key") or k,
                            "shifra": shifra or h.get("shifra") or ""})
        chans = {c["id"]: c for c in led["channels"]}
        cases.append({
            "key": r.get("case_key") or "", "scope": k, "shifra": shifra,
            "total": int(r.get("total") or 0), "anchor": int(anc.get("total") or 0),
            "couple": int(cpl.get("total") or 0), "record": int(rec.get("total") or 0),
            "pages": led.get("pages_scoped"), "frames": led.get("frames"),
            "decoded": led.get("decoded"), "runs": led.get("runs"),
            "shared": bool(led.get("shared")),
            "channels": {cid: bool(c.get("ran")) for cid, c in chans.items()}})
    leds = [r["ledger"] for _, r in one]

    def total_of(field: str) -> int | None:
        vals = [x.get(field) for x in leds]
        return None if any(v is None for v in vals) else sum(int(v or 0) for v in vals)

    def chan(cid: str, label: str) -> dict[str, Any]:
        got = [c for x in leds for c in x["channels"] if c["id"] == cid]
        ran = [c for c in got if c.get("ran")]
        out: dict[str, Any] = {"id": cid, "label": label, "ran": bool(ran),
                               "of_cases": len(one), "ran_cases": len(ran)}
        if cid in ("surname", "anchor", "couple", "record", "notebook"):
            out["hits"] = sum(int(c.get("hits") or 0) for c in got)
        if cid == "record":
            merged: dict[str, list[str]] = {}
            for c in got:
                for src in c.get("sources") or []:
                    for lab in src["terms"]:
                        if lab not in merged.setdefault(src["source"], []):
                            merged[src["source"]].append(lab)
            out["sources"] = [{"source": k, "terms": v} for k, v in merged.items()]
        if cid == "selfcheck":
            out.update(eye=sum(int(c.get("eye") or 0) for c in ran),
                       found=sum(int(c.get("found") or 0) for c in ran),
                       shown=sum(int(c.get("shown") or 0) for c in ran),
                       missed=[m for c in ran for m in (c.get("missed") or [])])
        if not ran:
            out["why"] = next((str(c.get("why")) for c in got if c.get("why")), "")
        return out

    shared_runs = [x["shared"] for x in leds if x.get("shared")]
    shared = ({"runs": sum(s["runs"] for s in shared_runs),
               "of_runs": sum(int(x.get("runs") or 0) for x in leds),
               "pages": sum(int(s.get("pages") or 0) for s in shared_runs),
               "from": sorted({w for s in shared_runs for w in s.get("from") or []})}
              if shared_runs else None)
    ledger = {
        "frames": total_of("frames"), "decoded": total_of("decoded"),
        "runs": sum(int(x.get("runs") or 0) for x in leds),
        "in_store": sum(int(x.get("in_store") or 0) for x in leds),
        "shared": shared,
        "unindexed": sum(int(x.get("unindexed") or 0) for x in leds),
        "voices": sorted({v for x in leds for v in x.get("voices") or []}),
        "scripts": sorted({v for x in leds for v in x.get("scripts") or []}),
        "backend": leds[0].get("backend") if leds else None, "cache": None,
        "rules_stale": any(x.get("rules_stale") for x in leds),
        "short_stems": sorted({v for x in leds for v in x.get("short_stems") or []}),
        "pages_scoped": total_of("pages_scoped"),
        "channels": [chan("surname", "прізвище"), chan("anchor", "якорі"),
                     chan("couple", "подружжя канону в одному записі"),
                     chan("record", "запис"),
                     chan("latin", "латинський голос"),
                     chan("selfcheck", "самоперевірка на аркушах, виписаних оком"),
                     chan("notebook", "нотатник справи: звірене оком (у знаменник "
                                      "не йде, нуля не дає)")],
        "searched_before": [], "cases": cases,
        # Серія опису проти реєстру опису (`htr_store._series_scope`): скільки
        # справ там є і яких тут не прочитано — у суму вище вони не входять.
        "series": sc.get("series")}
    return {"q": q, "scope": "cases", "case_key": "", "shifra": sc.get("shifra") or "",
            "hits": top(hits), "total": sum(c["total"] for c in cases),
            "matches": {kind: sum(int((r.get("matches") or {}).get(kind) or 0) for _, r in one)
                        for kind in RANK.MATCH_KINDS},
            "glue_fold": _sum_fold([r.get("glue_fold") for _, r in one]),
            "stems": one[0][1].get("stems") if one else [],
            "stems_dropped": sorted({s for _, r in one for s in r.get("stems_dropped") or []}),
            "anchor": {"on": any(c["anchor"] for c in cases), "hits": top(anchors),
                       "total": sum(c["anchor"] for c in cases)},
            "couple": {"on": any(r.get("couple", {}).get("on") for _, r in one),
                       "hits": sorted(couples, key=COUPLES.sort_key)[:limit],
                       "total": sum(c["couple"] for c in cases)},
            "record": {"on": any(r.get("record", {}).get("on") for _, r in one),
                       "hits": top(records), "total": sum(c["record"] for c in cases)},
            "family": next((r.get("family") for _, r in one if r.get("family")), None),
            "notebook": {"on": True, "total": sum(len((r.get("notebook") or {}).get("hits")
                                                      or []) for _, r in one),
                         "hits": [{**h, "case_key": r.get("case_key") or k}
                                  for k, r in one
                                  for h in (r.get("notebook") or {}).get("hits") or []]},
            "selfcheck": None, "ledger": ledger}


def _find_one(q: str, scope: str = "", *, thresh: int = 78, limit: int = 40,
              context: int = 1, family: str = "",
              with_terms: Sequence[str] = (), narrow: Any = None,
              scope_list: list[str] | None = None,
              one_run: bool = False) -> dict[str, Any]:
    """Пошук усіма каналами пакета з журналом заходу.

    🔴 Журнал — не прикраса. «Шукай ще» доти означало імпровізацію, бо жоден
    пошук не казав, які канали по цій справі вже ганяли. Тут кожен канал
    названий: ганяли — з числами, не ганяли — з причиною.
    """
    from nyshporka import htr_store as S
    from nyshporka.cases import db as CDB
    from nyshporka.search import selfcheck as SC
    from nyshporka.search import trace as TRACE

    in_case = bool(scope) and narrow is None
    from nyshporka.core import profile as PROF

    # 🏠 Чий рід. Названий явно (`--family`) — той; ні — той профіль файла,
    # написанням якого є запит. Доти пошук знав лише активний профіль, і родина,
    # заведена другим профілем (замовлення, сусідній рід), шукалась голим
    # словом: без написань, без людей-якорів, без каналу запису.
    fam = None
    if family:
        try:
            fam = PROF.resolve(family)
        except PROF.ProfileError as exc:
            return {"error": str(exc)}
    else:
        with contextlib.suppress(Exception):
            fam = PROF.family_for_query(q)
    # 🔴 Запит «про рід» — лише коли він СТЕМОМ збігається з формою роду, а не
    # схожий на 85: сусідній рід із тим самим коренем схожий на 85, і профіль
    # підмішував 26 форм роду в пошук конфузера (рецензія 08.09). Якорі й запис —
    # теж лише для запиту про рід: люди роду чужому прізвищу ні до чого. Рід,
    # названий явно, — про рід за означенням: людина сама сказала чий.
    about_profile = fam is not None and (bool(family) or _query_is_profile(q, fam))
    # 🔴 Ім'я прогону як область означає СПРАВУ цього прогону: пошук іде по всіх
    # її голосах, і журнал рахує ті самі прогони, що й пошук. Доти пошук брав
    # один прогін, а журнал — усі голоси справи, і нуль по Писарю читався як
    # «перевірено й латинкою» (рецензія 08.09, третій раунд). Прогін без ключа
    # лишається сам: журнал тоді чесно каже про один голос.
    sc: dict[str, Any] = {"rows": S.list_cases(), "kind": "all", "key": ""}
    search_scope: str | list[str] = scope
    if narrow is not None:
        # Відбір року й архіву одним проходом (`find`): область — та сама
        # множина, що в журналі, бо обидва беруть `narrow.apply`.
        from nyshporka.search import narrow as NR

        search_scope = scope_list if scope_list is not None else scope
        sc = NR.apply(S.runs_for_scope(search_scope or ""), narrow)
    elif scope:
        sc = S.runs_for_scope(scope)
        if sc["kind"] == "run" and sc.get("key") and not one_run:
            with contextlib.suppress(ValueError):
                sc = S.runs_for_scope(str(sc["key"]))
                search_scope = str(sc["key"])
    # 🔴 `--with` вмикає канал запису й для прізвища, що не є родом профілю:
    # ознаки тоді дає сама людина, а не `kin`. Справа потрібна й тут.
    with_terms = tuple(w for w in with_terms if str(w).strip())
    res = S.search(q, name=search_scope or None, narrow=narrow, thresh=thresh,
                   limit=limit,
                   context=context, given=True, folk=False, rank=True,
                   profile=about_profile, anchors=in_case and about_profile,
                   family=fam.name if (about_profile and fam is not None) else "",
                   record=in_case and (about_profile or bool(with_terms)),
                   with_terms=with_terms)
    if res.get("error") and not res.get("hits"):
        return {"error": str(res["error"])}
    anchor: dict[str, Any] = res.get("anchor") or {"on": False}
    couple: dict[str, Any] = res.get("couple") or {"on": False}
    record: dict[str, Any] = res.get("record") or {"on": False}
    # 🔴 Побитий файл профілів інакше читався б як «запит не про рід»: пошук ішов
    # одним набраним словом, а журнал казав, що так і треба.
    # Пошук питає профіль лише для запиту «про рід», тож причину питаємо й тут.
    profile_broken = str(res.get("profile_broken") or "") or PROF.config_problem()
    not_family = _PROFILE_BROKEN if profile_broken and not family else _NOT_FAMILY
    canon_problems = [str(x) for x in anchor.get("canon_problems") or []]
    key = str(res.get("scope_key") or sc.get("key") or "")
    rows: list[dict[str, Any]] = list(sc["rows"])
    voices = sorted({str(x) for r in rows for x in (r.get("engine_ids") or [])})
    scripts = sorted({str(r.get("script") or "") for r in rows if r.get("script")})
    frames = decoded = None
    if key:
        with contextlib.suppress(Exception):
            for r in CDB.query_rows(q=key, limit=5):
                if str(r.get("key") or "") == key:
                    frames = int(r.get("frames") or 0)
                    decoded = int(r.get("htr_pages_max") or 0)
                    break
    known: dict[str, str] = {}
    if ST.exists():
        with contextlib.suppress(RuntimeError):
            conn = ST.connect(readonly=True)
            try:
                known = ST.stamps(conn)
            finally:
                conn.close()
    # ⚡ Гуртом (`stamps_for`): по корпусу поштучний `stamp_of` — секунди `stat`
    # і питань власникам ще раз, уже після пошуку, лише заради числа в журналі.
    names = [str(r["name"]) for r in rows]
    now = ST.stamps_for(names) if known else {}
    fresh = sum(1 for n in names if known.get(n) and known[n] == now.get(n))
    total = int(res.get("total") or 0)
    shown = list(res.get("hits") or [])
    # Сторінок із хітами — лише коли показано ВСЕ; інакше число брехало б
    # («262387 хітів / 2 стор.» на обрізаній видачі).
    hit_pages = res.get("hit_pages")
    pages_hit: int | None = (len({(str(a), str(b)) for a, b in hit_pages})
                             if hit_pages is not None
                             else len({(h["name"], h["page"]) for h in shown})
                             if total <= len(shown) else None)
    has_latin = any("skryba" in v for v in voices) or "latin" in scripts
    if has_latin and "latin" not in scripts:
        scripts = sorted({*scripts, "latin"})
    channels: list[dict[str, Any]] = [
        {"id": "surname", "label": "прізвище (ціле слово + корінь, склейки в кандидатах)",
         "ran": True, "hits": total, "pages": pages_hit,
         "stems": len(res.get("stems") or []), "dropped": res.get("stems_dropped") or [],
         "glue_fold": res.get("glue_fold")},
        {"id": "anchor", "label": "якорі: ім'я + по батькові роду у вікні років",
         "ran": bool(anchor.get("on")) and bool(anchor.get("given")) and bool(anchor.get("patronymic")),
         "hits": int(anchor.get("total") or 0),
         "canon_problems": canon_problems,
         "why": ("лише в межах однієї справи: вікно якорів береться з її років" if not in_case
                 else not_family if not about_profile
                 else ("канон прочитано не весь: " + "; ".join(canon_problems[:3])
                       + (f" і ще {len(canon_problems) - 3}" if len(canon_problems) > 3 else "")
                       if anchor.get("on") and canon_problems
                       and not (anchor.get("given") and anchor.get("patronymic"))
                       else "у профілі й каноні немає пари ім'я + по батькові у вікні "
                       f"{anchor.get('years') or 'справи'}" if anchor.get("on") else ""))},
        {"id": "couple", "label": "подружжя: чоловік і дружина з канону в одному записі",
         "ran": bool(couple.get("couples")), "hits": int(couple.get("total") or 0),
         "couples": int(couple.get("couples") or 0),
         "why": ("лише в межах однієї справи: подружжя звужуються її роками" if not in_case
                 else not_family if not about_profile
                 else "у каноні немає подружжя, де в обох є ім'я й по батькові, "
                      "у вікні років справи" if not couple.get("couples") else "")},
        {"id": "record",
         "label": "запис: ознаки родини в межах одного запису, через усі колонки",
         "ran": bool(record.get("on")) and bool(record.get("terms")),
         "hits": int(record.get("total") or 0),
         "geo_pages": int(record.get("geo_pages") or 0),
         "common": list(record.get("common") or []),
         "sources": _sign_sources(record),
         "why": ("лише в межах однієї справи: ознаки людей звужуються її роками"
                 if not in_case else not_family if not about_profile and not with_terms
                 else ("менше двох ознак у вікні "
                       f"{record.get('years') or 'справи'}: "
                       + ("додайте ще слово `--with` (ім'я чи прізвище поруч)"
                          + (f"; закороткі й пропущені: {', '.join(record['ignored'])}"
                             if record.get("ignored") else "")
                          if with_terms else "заповніть `kin` профілю або додайте `--with`")
                       if record.get("on") and not record.get("terms") else ""))},
        {"id": "latin", "label": "латинський голос (Скриба) у тій самій області",
         "ran": has_latin,
         "why": "" if has_latin
                else "у області немає прогону латинкою: польський текст читати Скрибою"},
    ]
    for ch in channels:
        why = str(ch.get("why") or "")
        if why == _NOT_FAMILY:
            ch["fix"] = _NOT_FAMILY_FIX
        elif why == _PROFILE_BROKEN:
            ch["fix"] = _PROFILE_BROKEN_FIX
        elif why.startswith("лише в межах однієї справи"):
            ch["fix"] = "назвати справу: `--case <справа>`"
    selfcheck: dict[str, Any] | None = None
    if in_case and key:
        # Один пошук: самоперевірка рахує по сторінках усіх хітів, які пошук
        # уже віддав (`hit_pages`), а не другим повним проходом.
        rep = SC.run(key, q, thresh=max(thresh, 78), limit=max(limit, 100),
                     shown_hits=shown,
                     all_pages=[(str(a), str(b)) for a, b in (res.get("hit_pages") or [])])
        selfcheck = SC.as_dict(rep)
        channels.append({"id": "selfcheck", "label": "самоперевірка на аркушах, виписаних оком",
                         "ran": bool(rep.measured), "why": rep.why or "",
                         "eye": rep.eye, "found": len(rep.found), "shown": len(rep.shown),
                         "missed": rep.missed})
        # 🏠 Той самий знаменник ока міряє й канал запису: аркуш, який око бачило,
        # а прізвищний свіп не підняв, запис може підняти — і навпаки.
        if rep.measured and record.get("on"):
            rec_pages = {SC._pid(str(h.get("page") or "")) for h in record.get("hits") or []}
            for ch in channels:
                if ch["id"] == "record":
                    ch["eye_found"] = sorted(set(rep.denom) & rec_pages)
                    ch["eye_denom"] = len(rep.denom)
    notebook: dict[str, Any] = {"on": False, "hits": [], "total": 0}
    if in_case and key:
        notebook = _notebook_find(key, list(res.get("stems") or []), thresh=thresh)
        channels.append({
            "id": "notebook",
            "label": "нотатник справи: звірене оком (у знаменник не йде, нуля не дає)",
            "ran": bool(notebook["readings"]), "hits": notebook["total"],
            "readings": notebook["readings"],
            "why": "" if notebook["readings"] else "у нотатнику справи звірених рядків немає"})
    # ⚠ Короткий стем із гнізда імен («anna») `partial_ratio` знаходить усередині
    # будь-якого слова — 1171 хітів на 128 сторінках (рецензія 08.09, третій раунд).
    short = sorted({str(s) for s in (res.get("stems") or []) if len(str(s)) < SHORT_STEM})
    # 🤝 Чужа частка області. Нуль на своєму декоді й нуль на чужому — різні
    # відповіді: чуже читала інша модель, за його повноту тут ніхто не
    # відповідає, і перечитати його можна лише попросивши в того, хто дав.
    # Без цього рядка знаменник виглядає однаково в обох випадках.
    shared_rows = [r for r in rows if str(r.get("shared") or "")]
    shared: dict[str, Any] | None = None
    if shared_rows:
        who = sorted({str(r["shared"]) for r in shared_rows})
        shared = {"runs": len(shared_rows), "of_runs": len(rows),
                  "pages": S.unique_pages(shared_rows), "from": who}
    ledger = {"frames": frames, "decoded": decoded, "runs": len(rows), "in_store": fresh,
              "shared": shared,
              "unindexed": int(res.get("unindexed") or 0), "voices": voices,
              "scripts": scripts, "backend": res.get("backend"),
              "cache": res.get("cache"), "rules_stale": bool(res.get("rules_stale")),
              "short_stems": short, "profile_broken": profile_broken,
              "pages_scoped": res.get("pages"), "channels": channels,
              "searched_before": TRACE.of(key) if key else []}
    if one_run:
        ledger["only_run"] = scope
    if sc["kind"] == "all":
        from nyshporka.search import reach as _R

        ledger["reach"] = _R.reach(len(rows))
    return {"q": q, "scope": sc["kind"], "case_key": key, "shifra": res.get("scope_shifra") or "",
            "hits": res.get("hits") or [], "total": res.get("total"),
            # Спинений пошук — неповна відповідь, і вона мусить про це казати.
            "stopped": bool(res.get("stopped")),
            # Розклад «знайдено» за видом збігу (`rank.MATCH_KINDS`).
            "matches": res.get("matches") or {},
            # Скільки склейок злито з рядком початку слова (див. `fold_glue_hits`).
            "glue_fold": res.get("glue_fold"),
            "stems": res.get("stems"), "stems_dropped": res.get("stems_dropped") or [],
            "anchor": anchor, "couple": couple, "record": record,
            "family": res.get("family"),
            "notebook": notebook, "selfcheck": selfcheck, "ledger": ledger}


def truncation_note(parts: Sequence[tuple[str, int, int]], limit: int, cap: int) -> str:
    """Текст попередження про обрізану видачу, або порожньо, коли обрізано нічого.

    🔴 Обрізання мусить бути видно в конверті, а не лише приглушеним рядком
    «показано N із M» внизу консолі: агент читає конверт, і сто сорок із
    трьох тисяч хітів виглядали для нього як уся відповідь. `parts` —
    (канал, показано, знайдено); підказка — `--limit N`, де N не більше `cap`.
    """
    cut = [(lab, shown, total) for lab, shown, total in parts if total and shown < total]
    if not cut:
        return ""
    want = min(max(total for _l, _s, total in cut), cap)
    return ("видачу обрізано за --limit " + str(limit) + ": "
            + "; ".join(f"{lab} — показано {shown} із {total}" for lab, shown, total in cut)
            + f". Більше — `--limit {want}`" + (f" (стеля {cap})" if want == cap else "")
            + "; усе без стелі — `--limit 0`")


def as_surname_note(words: Sequence[str]) -> str:
    """Попередження про слова `--with`, які пішли прізвищем: довідник імен їх
    не знає, тож гнізда написань (латина, пестливі) для них немає."""
    return (f"«{', '.join(words)}» немає в довіднику імен — шукається як прізвище, "
            "лише цим написанням; якщо це ім'я, латинська й пестлива форми не знайдуться")


def _sign_sources(record: dict[str, Any]) -> list[dict[str, Any]]:
    """Звідки ознаки каналу запису: «--with», «профіль», «канон», «запит» — з
    переліком слів. Без цього «знайдено записів 3» не каже, ЧИМ їх знайдено."""
    by: dict[str, list[str]] = {}
    for t in record.get("terms") or []:
        by.setdefault(str(t.get("source") or "?"), []).append(str(t.get("label")))
    return [{"source": k, "terms": v} for k, v in by.items()]


#: Розгорнутий стем коротший за це в пошук пари не йде (`near`).
SHORT_NEAR = 4


def near(q: str, other: str, scope: str | Sequence[str] = "", *, window: int = 1,
         thresh: int = 78, limit: int = 40, follow: bool = False) -> dict[str, Any]:
    """Два слова поруч: ім'я + прізвище, прізвище + село, ім'я + по батькові,
    два прізвища одного запису.

    Перше слово шукається по всій області тим самим свіпом, що й прізвище
    (зі швидким індексом на корпусі), друге — лише на рядках ±`window` довкола
    кожного його місця (`store.near_lines`). Котре з двох шукати по області,
    вирішує довжина: довше слово рідше трапляється, тож іде першим, а ім'я чи
    коротке село — другим.

    🔴 Обидва слова розгортаються так само, як у пошуку прізвища: гніздо імен,
    написання роду з профілю. «Явдоха» поруч із прізвищем ловить «Євдокію».

    ⚠ Слово в кінці рядка стор склеює з початком наступного (перенос часто
    без дефіса), тож перше слово буває знайдене й на наступному рядку. Вікно
    рахується від кожного рядка, де воно знайдене, — тобто для слова в кінці
    рядка вниз воно на рядок ширше.

    `follow` — друге слово ОДРАЗУ після першого в тому самому рядку, у тому
    порядку, як набрано (`store.follow_lines`): ім'я + по батькові, ім'я +
    прізвище. Вікно тоді — той самий рядок.
    """
    from nyshporka import htr_store as S
    from nyshporka.core import progress as P
    from nyshporka.records import names as NAMES
    from nyshporka.search import decode as D

    if not ST.exists():
        return {"error": "текстового стору ще немає: nysh text index"}
    qa = S.query_stems(q)
    qb = S.query_stems(other)
    for got in (qa, qb):
        if got.get("error"):
            return {"error": str(got["error"])}
    first, second = (q, other), (qa, qb)
    swapped = max(map(len, qb["asked"])) > max(map(len, qa["asked"]))
    if swapped:
        first, second = (other, q), (qb, qa)
    if follow:
        window = 0

    short: list[str] = []

    def whole(qs: dict[str, Any]) -> list[str]:
        stems, _dropped = ST.whole_stems(
            qs["stems"], keep=[s for s in qs["stems"]
                               if qs["origin"].get(s) != NAMES.ORIGIN_PROFILE])
        # 🔴 Короткий двійник із гнізда імен («jan» від «Іван») `partial_ratio`
        # знаходить усередині будь-якого слова — «Стефанъ» поруч із прізвищем
        # ставав парою «Іван + прізвище». Набране людиною лишається.
        cut = [s for s in stems if len(s) < SHORT_NEAR and s not in qs["asked"]]
        short.extend(cut)
        return [s for s in stems if s not in cut]

    stems_a, stems_b = whole(second[0]), whole(second[1])
    sc = S.runs_for_scope(scope or "")
    rows = sc["rows"]
    names = [r["name"] for r in rows]
    budget = len(names) if sc["kind"] != "all" else D.INLINE_BUILD
    got = ST.sweep(stems_a, names, thresh=thresh, build_budget=budget,
                   progress=P.report, cancel=P.stopped)
    hits_a = D.lyshe_imena(got["hits"], stems_a, second[0]["origin"], thresh)
    spots = [(h["name"], h["page"], h["line_no"], h["norm"]) for h in hits_a]
    # 🔴 У `follow` відбір без правила «схоже на перше — не друге»: інакше
    # «Петро» поруч із довшим «Петрович» (шукається першим) випадав ще до суду
    # сусідства, а сусідство й так розводить два різні токени (рецензія 20.10.2026).
    pairs = ST.near_lines(stems_b, spots, window=window, thresh=thresh,
                          first=None if follow else stems_a, origin=second[1]["origin"])
    if follow:
        # Рядки, де друге слово є взагалі, — і лише на них порядок по сирому
        # тексту: сирий рядок дорожчий за кандидатів, а пар у рази менше, ніж
        # місць першого слова.
        idx = sorted(pairs)
        left, right = (stems_b, stems_a) if swapped else (stems_a, stems_b)
        org_a, org_b = second[0]["origin"], second[1]["origin"]
        pairs = {}
        for j, (lw, rw) in ST.follow_lines(left, right, [spots[i] for i in idx],
                                           thresh=thresh, origins=(org_b, org_a) if swapped
                                           else (org_a, org_b)).items():
            mine, theirs = (rw, lw) if swapped else (lw, rw)
            hits_a[idx[j]] = {**hits_a[idx[j]], "norm": mine[0], "score": mine[1],
                              "stem": mine[2]}
            pairs[idx[j]] = (hits_a[idx[j]]["line_no"], theirs[0], theirs[1], theirs[2])
    found: list[dict[str, Any]] = []
    for i, (no, norm, score, stem) in pairs.items():
        h = dict(hits_a[i])
        found.append({**h, "near": {"name": h["name"], "page": h["page"], "line_no": no,
                                    "line_index": no - 1, "norm": norm, "stem": stem,
                                    "score": score}})
    found.sort(key=lambda h: (-(h["score"] + h["near"]["score"]), h["name"],
                              str(h["page"]), h["line_no"]))
    # Одна пара — один раз. Слово в кінці рядка склейка переносу знаходить і на
    # наступному рядку, і те саме друге слово ставало парою двічі: число
    # «знайдено» росло на рівному місці (рецензія 20.10.2026). Лишається
    # сильніша, на рівних — верхній рядок, тобто саме слово, а не склейка.
    seen: set[tuple[str, str, int]] = set()
    uniq: list[dict[str, Any]] = []
    for h in found:
        k = (str(h["name"]), str(h["page"]), int(h["near"]["line_no"]))
        if k not in seen:
            seen.add(k)
            uniq.append(h)
    found = uniq
    shown = found[:limit]
    S._resolve(shown)
    S._resolve([h["near"] for h in shown])
    by_run = {r["name"]: r for r in rows}
    for h in shown:
        row = by_run.get(h["name"]) or {}
        h["case_key"] = (row.get("case_key") or "").strip()
        h["shifra"] = row.get("shifra") or ""
        h["stem_origin"] = second[0]["origin"].get(str(h.get("stem") or ""),
                                                   NAMES.ORIGIN_QUERY)
        h["near"]["stem_origin"] = second[1]["origin"].get(str(h["near"].get("stem") or ""),
                                                           NAMES.ORIGIN_QUERY)
    return {"q": first[0], "other": first[1], "window": window, "thresh": thresh,
            "follow": follow,
            "hits": shown, "total": len(found),
            "pages_hit": len({(h["name"], h["page"]) for h in found}),
            "stems": stems_a, "stems_other": stems_b, "stems_short_dropped": short,
            "first_total": len(hits_a),
            "first_pages": len({(h["name"], h["page"]) for h in hits_a}),
            "scope": sc["kind"], "case_key": sc["key"], "shifra": sc.get("shifra") or "",
            "pages": S.unique_pages(rows), "runs": len(rows),
            "unindexed": int(got.get("unindexed") or 0),
            "fast_runs": int(got.get("fast_runs") or 0),
            "fast_error": got.get("fast_error") or "",
            "rules_stale": bool(got.get("rules_stale")),
            "stopped": bool(got.get("cancelled"))}


def _notebook_find(key: str, stems: list[str], *, thresh: int) -> dict[str, Any]:
    """Звірені оком читання справи, у яких є шукане, — свої й з пулу.

    🔴 Окремий канал, а не голос: око читало вибрані рядки, тож відсутність
    збігу тут нічого не каже про справу. Збіг показується разом із тим, що на
    цьому рядку прочитав рушій (`was`) — видно, що саме рушій покрутив і чому
    основний канал рядок пропустив.
    """
    from rapidfuzz import fuzz

    from nyshporka import htr_store as S
    from nyshporka.pagestore import notebook as NB
    from nyshporka.pagestore import store as PS

    out: dict[str, Any] = {"on": True, "hits": [], "total": 0, "readings": 0}
    try:
        cf = PS.load_case(PS.resolve_case(key))
    except ValueError:
        return out
    if cf is None or not stems:
        return out
    reads = [n for n in NB.live(cf.notes) if n.kind == "reading"]
    out["readings"] = len(reads)
    for n in reads:
        words = [S._norm(w) for w in S._TOKEN_RE.findall(n.text)]
        best = max((fuzz.partial_ratio(s, w) for s in stems for w in words
                    if len(w) >= min(len(s), 3)), default=0)
        if best >= thresh:
            out["hits"].append({
                "uid": n.uid, "page": n.page, "text": n.text, "score": round(best),
                "run": n.line.run if n.line else "",
                "line_no": n.line.line_no if n.line else None,
                "was": n.was.text if n.was else "",
                "by": n.origin.by if n.origin else "",
                "reader": n.reader, "model": n.model})
    out["total"] = len(out["hits"])
    return out



# ── етап 4: гортач із вердиктами ─────────────────────────────────────────────
VERDICTS = ("hit", "known", "other-surname", "noise", "unreadable")
VERDICT_LABEL = {"hit": "наш рід", "known": "уже в каноні", "other-surname": "інше прізвище",
                 "noise": "не прізвище", "unreadable": "не читається"}
VERDICTS_FILE = "verdicts.json"


def _verdicts_path() -> Path:
    from nyshporka.core.workspace import workspace

    return workspace().project_derived / VERDICTS_FILE


def verdicts_load(key: str) -> dict[str, dict[str, Any]]:
    """Вердикти по справі: «прогін|сторінка|рядок» → запис."""
    try:
        data = json.loads(_verdicts_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    from nyshporka.core import legacy_key

    got = legacy_key.get(data, key) if isinstance(data, dict) else None
    return dict(got) if isinstance(got, dict) else {}


def _verdict_stem_key(ck: str) -> str:
    parts = ck.split("|")
    if len(parts) >= 3:
        parts[1] = Path(parts[1]).stem.lower()
    return "|".join(parts)


def _verdicts_save(key: str, items: dict[str, dict[str, Any]]) -> None:
    """Дописати вердикти справи в журнал гортача.

    🔴 Аудит 29.09.2026: читання тут ковтало будь-яку помилку як `{}`, і запис
    однієї справи перезаписував журнал ВСІХ — досить було антивіруса, що тримав
    файл у мить читання, чи зайвої коми. Тепер незчитаний або побитий журнал —
    `CorruptFileError`, і файл лишається як був: це рішення людини, починати
    їх «заново» мовчки не можна. Лок — бо два імпорти вердиктів паралельно
    читали той самий стан і другий губив записи першого; а tmp із фіксованою
    назвою `verdicts.tmp` вони ще й перетирали одне одному (у `write_json` —
    pid у назві й повтор заміни на зайнятій цілі).
    """
    from nyshporka.core.casekey import require_current
    from nyshporka.pagestore.store import _lock
    from nyshporka.utils.atomic import CorruptFileError, read_json, write_json

    require_current("вердикти рядків гортача")
    p = _verdicts_path()
    with _lock(p):
        data = read_json(p, default={})
        if not isinstance(data, dict):
            raise CorruptFileError(p, "у корені не об'єкт")
        cur: dict[str, Any] = dict(data[key]) if isinstance(data.get(key), dict) else {}
        cur.update(items)
        data[key] = cur
        write_json(p, data, indent=1, trailing_nl=False)


def _crop_b64(scope: str, page: str, line: int, *, max_w: int = 1400,
              seen: set[str] | None = None, online: set[str] | None = None,
              card: dict[str, Any] | None = None) -> str:
    """Кроп рядка як JPEG у base64 для вбудування в HTML; порожньо — не вийшло.

    `seen` збирає прогони, чий кадр узято НЕ з меты, а з теки за реєстром: у
    гортачі людина виносить вердикт саме по картинці, тож підмінений аркуш тут
    коштує найдорожче, і мовчати про нього не можна.
    """
    import base64
    import io

    from PIL import Image

    got = crop(scope, page, line, with_next=True)
    if got.get("error"):
        return ""
    if seen is not None and got.get("frame_source") == "registry":
        seen.add(str(got.get("run") or scope))
    if str(got.get("frame_source") or "").startswith("online:"):
        # Кадр із мережі: людина мусить знати, звідки аркуш, і мати посилання
        # на сторінку в джерелі — звірити її там цілком.
        if online is not None:
            online.add(str(got.get("run") or scope))
        if card is not None and not card.get("scan_link"):
            card["scan_link"] = got.get("scan_link")
    try:
        with Image.open(got["out"]) as raw:
            im: Any = raw.convert("RGB")
            if im.width > max_w:
                im = im.resize((max_w, round(im.height * max_w / im.width)),
                               Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=72, optimize=True)
    except OSError:
        return ""
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _esc(s: Any) -> str:
    import html

    return html.escape(str(s or ""))


# Порт `nysh serve` за замовчуванням — той самий, що `daemon.app.DEFAULT_PORT`
# (звіряє тест). Сюди не імпортується: модуль сервера тягне FastAPI, а аркуш
# кандидатів будується й без нього.
SERVE_PORT = 8788


def sheet(q: str, scope: str, *, thresh: int = 78, limit: int = 60, crops: int = 40,
          out: str | Path | None = None, serve_port: int = SERVE_PORT,
          triage: bool = True, run: str = "") -> dict[str, Any]:
    """HTML-гортач: кандидати з контекстом, другим голосом і кропом, поле вердикту.

    🔴 Вердикт виносить людина. Гортач не має кнопки «закрити все»: кожен рядок
    отримує свій вибір, а «наш рід» не проставляється за замовчуванням.
    Колонка вердикту експортується в JSON, який `verdicts_import` заносить у
    сховище сторінок — щоб наступна сесія не передивлялась той самий аркуш.

    `triage` (див. `search.triage`) розкладає картки на «на вердикт», «слабке»,
    «уже відоме» й «закрито: не прізвище» ДО кропу: кроп отримують лише перші
    два, а відоме й закрите лежать згорнутими з причиною й тим самим полем
    вердикту — людина бачить, що й чому відсіяно, і може не погодитись.
    """
    got = find(q, scope, thresh=thresh, limit=limit, context=2 if triage else 1, run=run)
    if got.get("error"):
        return {"error": str(got["error"])}
    key = str(got.get("case_key") or "")
    known = verdicts_load(key) if key else {}
    # Імпорт кладе вердикт під ключем аркуша сховища («0077»), гортач знає
    # сторінку прогону («0077.jpg»): звірка за основою, інакше людина судить
    # той самий рядок удруге.
    known_stem = {_verdict_stem_key(k): v for k, v in known.items()}
    hits = list(got.get("hits") or [])
    cards: list[dict[str, Any]] = []
    for h in hits:
        run, page, no = str(h["name"]), str(h["page"]), int(h["line_no"])
        ck = f"{run}|{page}|{no}"
        prev = known.get(ck) or known_stem.get(_verdict_stem_key(ck)) or {}
        # 🔴 Хіт-склейка раніше стояв на рядку продовження, і вердикт ліг під його
        # номером. Тепер хіт — на рядку початку слова; старі вердикти читаються
        # за колишніми номерами (`legacy_line_nos`) як за запасним ключем.
        for old_no in h.get("legacy_line_nos") or []:
            if prev:
                break
            ok = f"{run}|{page}|{old_no}"
            prev = known.get(ok) or known_stem.get(_verdict_stem_key(ok)) or {}
        cards.append({"key": ck, "run": run, "page": page, "line": no,
                      "score": h.get("score"), "matched": h.get("matched"),
                      "text": h.get("line"), "stem": h.get("stem"),
                      "before": (h.get("context") or {}).get("before") or [],
                      "after": (h.get("context") or {}).get("after") or [],
                      "alt": (h.get("alt") or {}).get("line") or "",
                      "rank_why": h.get("rank_why") or "", "img": "",
                      "glue": h.get("glue"), "legacy_line_nos": h.get("legacy_line_nos") or [],
                      "scan_link": _scan_link(run, page), "triage": None,
                      "verdict": prev.get("verdict") or "", "note": prev.get("note") or ""})
    counts: dict[str, int] = {}
    if triage and cards:
        from nyshporka.search import triage as TR

        stems = list(dict.fromkeys([q] + [str(c["stem"]) for c in cards if c.get("stem")]))
        counts = TR.triage(cards, q, key, stems)
        order = {None: 0, TR.WEAK: 1, TR.KNOWN: 2, TR.CLOSED: 3}
        cards.sort(key=lambda c: order[(c["triage"] or {}).get("code")])
    n_crops = 0
    by_registry: set[str] = set()
    by_online: set[str] = set()
    for c in cards:
        if n_crops >= crops:
            break
        if (c["triage"] or {}).get("code") in ("known", "closed"):
            continue
        c["img"] = _crop_b64(c["run"], c["page"], c["line"], seen=by_registry,
                             online=by_online, card=c)
        n_crops += bool(c["img"])
    led = got["ledger"]
    html_doc = _render_sheet(q, got, cards, led, serve_port=serve_port,
                             triaged=bool(triage and cards))
    if out is None:
        from nyshporka.core.workspace import workspace

        safe = re.sub(r"[^\w.-]+", "_", f"{key or scope}_{q}")
        dst = workspace().derived / "sheets" / f"{safe}.html"
    else:
        dst = Path(out)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(html_doc, encoding="utf-8")
    return {"out": str(dst), "cards": len(cards), "crops": n_crops, "case_key": key,
            "total": got.get("total"), "known_verdicts": len(known), "ledger": led,
            "frames_by_registry": sorted(by_registry),
            "frames_online": sorted(by_online), "triage": counts}


def _page_link(run: str, page: str, line_no: int, port: int) -> str:
    """Посилання на сторінку хіта цілком у запущеному `nysh serve`.

    🔴 Скан у файл не вбудовується: сторінка важить ~1 МБ, і сорок карток
    зробили б аркуш на десятки мегабайт. Кроп рядка лишається в картці, а
    цілий аркуш — із рамками, підсвіченим рядком і текстом — показує застосунок.

    ⚠ Номер рядка в застосунку рахується з нуля, у картці — з одиниці.
    """
    from urllib.parse import urlencode

    q = urlencode({"run": run, "page": page, "line": max(0, line_no - 1), "full": 1})
    return f"http://127.0.0.1:{port}/#view?{q}"


def _render_sheet(q: str, got: dict[str, Any], cards: list[dict[str, Any]],
                  led: dict[str, Any], *, serve_port: int = SERVE_PORT,
                  triaged: bool = False) -> str:
    dl = _esc(re.sub(r"[^\w.-]+", "_", str(got.get("case_key") or "case")))
    opts = "".join(f'<option value="{v}">{_esc(VERDICT_LABEL[v])}</option>' for v in VERDICTS)
    groups: dict[str | None, list[str]] = {}
    for c in cards:
        tri = c.get("triage") or {}
        code = tri.get("code")
        parts = groups.setdefault(code, [])
        reason = (f'<div class="tri tri-{_esc(code)}">відсів: {_esc(tri.get("why"))}</div>'
                  if code else "")
        ctx_b = "".join(f'<div class="ctx">↑ {_esc(x)}</div>' for x in c["before"])
        ctx_a = "".join(f'<div class="ctx">↓ {_esc(x)}</div>' for x in c["after"])
        alt = f'<div class="alt">2-й голос: {_esc(c["alt"])}</div>' if c["alt"] else ""
        img = (f'<img src="data:image/jpeg;base64,{c["img"]}" alt="кроп">' if c["img"]
               else '<div class="noimg">кроп не робився: розділ згорнуто відсівом</div>'
               if code in ("known", "closed") else
               '<div class="noimg">кропу немає (кадр не знайдено, без геометрії або понад --crops)</div>')
        why = f' <span class="why">↓ {_esc(c["rank_why"])}</span>' if c["rank_why"] else ""
        full = (f'<a class="full" href="{_esc(_page_link(c["run"], c["page"], c["line"], serve_port))}"'
                f' target="nysh">сторінка цілком ↗</a>')
        sl = c.get("scan_link") or {}
        if sl.get("url"):
            full += (f' · <a class="full" href="{_esc(sl["url"])}" target="_blank" rel="noopener"'
                     f' title="{_esc(sl.get("cite", ""))}">скан {_esc(sl.get("scan", ""))} у джерелі ↗</a>')
        sel = opts.replace(f'value="{c["verdict"]}"', f'value="{c["verdict"]}" selected') \
            if c["verdict"] else opts
        parts.append(f'''<section class="card" data-key="{_esc(c["key"])}" data-run="{_esc(c["run"])}"
 data-page="{_esc(c["page"])}" data-line="{c["line"]}">
<header><b>{_esc(c["score"])}</b> · {_esc(c["run"])} · {_esc(c["page"])} · рядок {c["line"]}
 · <span class="m">{_esc(c["matched"])}</span>{why}</header>
{reason}{ctx_b}<div class="line">» {_esc(c["text"])}</div>{ctx_a}{alt}
{img}
{full}
<div class="verdict"><label>вердикт <select><option value="">—</option>{sel}</select></label>
<label>прізвище як у джерелі <input class="surname" placeholder="лише для «наш рід» / «уже в каноні»"></label>
<label>примітка <input class="note" value="{_esc(c["note"])}"></label></div>
</section>''')
    from nyshporka.search.triage import LABEL

    body = "".join(groups.get(None) or [])
    if groups.get("weak"):
        body += (f'<h2>{_esc(LABEL["weak"])} · {len(groups["weak"])}</h2>'
                 + "".join(groups["weak"]))
    for code in ("known", "closed"):
        if groups.get(code):
            body += (f'<details class="grp"><summary>{_esc(LABEL[code])} · '
                     f'{len(groups[code])} — розгорнути, щоб перевірити відсів</summary>'
                     + "".join(groups[code]) + "</details>")
    chans = " · ".join(f"{ch['id']} {'✓' if ch['ran'] else '✗'}" for ch in led.get("channels") or [])
    head = (f"кадрів {led.get('frames') if led.get('frames') is not None else '?'} · "
            f"прочитано {led.get('decoded') if led.get('decoded') is not None else '?'} · "
            f"у сторі {led.get('in_store')}/{led.get('runs')} · голоси "
            f"{', '.join(led.get('voices') or []) or '—'} · канали: {chans}")
    return f'''<!doctype html><html lang="uk"><head><meta charset="utf-8">
<title>гортач · {_esc(q)} · {_esc(got.get("shifra") or got.get("case_key") or "")}</title>
<style>
body{{font:15px/1.4 system-ui,sans-serif;margin:0;padding:16px 20px;background:#f6f4ef;color:#222}}
h1{{font-size:20px;margin:0 0 4px}} .sub{{color:#555;margin-bottom:14px}}
.card{{background:#fff;border:1px solid #ddd;border-radius:8px;padding:10px 14px;margin:0 0 12px}}
header b{{font-size:18px}} .m{{background:#ffe9a8;padding:0 4px}} .why{{color:#a55}}
.ctx{{color:#777}} .line{{font-size:17px;margin:4px 0}} .alt{{color:#357;font-style:italic}}
img{{max-width:100%;border:1px solid #ccc;margin:8px 0;display:block}}
.noimg{{color:#999;font-style:italic;margin:6px 0}}
.full{{display:inline-block;margin:0 0 6px}}
.verdict{{display:flex;gap:16px;flex-wrap:wrap;align-items:center;margin-top:6px}}
.verdict input{{width:260px}} select{{font-size:15px}}
.bar{{position:sticky;top:0;background:#f6f4ef;padding:8px 0;border-bottom:1px solid #ccc;margin-bottom:12px}}
button{{font-size:15px;padding:6px 12px}} textarea{{width:100%;height:160px;margin-top:8px}}
.card.done{{border-color:#8b8}} .card.done header{{color:#585}}
h2{{font-size:17px;margin:18px 0 8px}} .tri{{color:#7a5a00;font-size:14px;margin:2px 0}}
details.grp{{margin:18px 0}} details.grp summary{{cursor:pointer;font-weight:600;padding:6px 0}}
</style></head><body>
<h1>«{_esc(q)}» · {_esc(got.get("shifra") or got.get("case_key") or got.get("scope"))}</h1>
<div class="sub">{_esc(head)} · показано {len(cards)} із {_esc(got.get("total"))}{_esc(
    "" if not triaged else
    f" · на вердикт {len(groups.get(None) or [])}, слабких {len(groups.get('weak') or [])}, "
    f"відомих {len(groups.get('known') or [])}, закрито {len(groups.get('closed') or [])}")}</div>
<div class="bar"><button onclick="collect()">Зібрати вердикти → JSON</button>
 <span id="cnt"></span>
 <div><small>Далі: <code>nysh text verdicts &lt;файл.json&gt; --case &lt;справа&gt;</code> — занесе в сховище сторінок.</small></div>
 <div><small>«Сторінка цілком» відкривається в застосунку: потрібен запущений <code>nysh serve</code> (порт {serve_port}).</small></div>
<textarea id="out" placeholder="тут з'явиться JSON"></textarea></div>
{body}
<script>
function collect(){{
  const rows=[];
  document.querySelectorAll('.card').forEach(c=>{{
    const v=c.querySelector('select').value; if(!v) return;
    c.classList.add('done');
    rows.push({{run:c.dataset.run,page:c.dataset.page,line_no:parseInt(c.dataset.line),
      verdict:v,surname:c.querySelector('.surname').value.trim(),
      note:c.querySelector('.note').value.trim(),source:'sheet'}});
  }});
  const txt=JSON.stringify(rows,null,1);
  document.getElementById('out').value=txt;
  document.getElementById('cnt').textContent=rows.length+' вердиктів';
  try{{
    const a=document.createElement('a');
    a.href=URL.createObjectURL(new Blob([txt],{{type:'application/json'}}));
    a.download='verdicts_{dl}.json';
    a.click();
  }}catch(e){{}}
}}
document.querySelectorAll('select').forEach(s=>s.addEventListener('change',e=>{{
  e.target.closest('.card').classList.toggle('done',!!e.target.value);}}));
</script></body></html>'''


def verdicts_import(path: str | Path, scope: str, *, q: str = "", agent: str = "text.verdicts"
                    ) -> dict[str, Any]:
    """Занести вердикти з JSON гортача у сховище сторінок і в журнал вердиктів.

    🔴 Кожен переглянутий аркуш іде в сховище — і «не прізвище», і «не
    читається», не лише «наш рід»: негативний результат коштує тих самих очей,
    а без запису наступна сесія передивиться той самий аркуш. Статус аркуша —
    `partial`: вердикт по рядку не є повним переліком прізвищ сторінки.
    """
    try:
        rows = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"error": f"файл вердиктів не читається: {exc}"}
    if not isinstance(rows, list):
        return {"error": "очікувався JSON-масив вердиктів"}
    return verdicts_apply(rows, scope, q=q, agent=agent)


#: Звідки вердикт про прізвище приймається: кнопка гортача й кнопка Розбору
#: в консолі — тобто рука людини.
HUMAN_SOURCES = ("sheet", "console")


def verdicts_apply(rows: list[Any], scope: str, *, q: str = "",
                   agent: str = "text.verdicts") -> dict[str, Any]:
    """Ядро `verdicts_import`: вердикти рядків — у сховище сторінок і журнал."""
    from nyshporka.pagestore import store as PS
    from nyshporka.pagestore.models import PageNote

    sc = scope_runs(scope)
    key = str(sc.get("key") or "")
    if not key:
        return {"error": f"область «{scope}» не має ключа справи — вердикти нікуди класти"}
    ref = PS.resolve_case(key)
    existing = (PS.load_case(ref) or PS._empty_case(ref)).pages
    # 🔴 Око записує «00301», мета прогону — «00301.jpg». Нотатка кладеться
    # під ІСНУЮЧИМ ключем аркуша, інакше той самий аркуш подвоюється, і облік
    # ока («birth, full») підміняється вердиктом рядка (рецензія 08.09).
    by_stem = {Path(k).stem.lower(): k for k in existing}
    items: dict[str, dict[str, Any]] = {}
    notes: list[PageNote] = []
    bad: list[str] = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        v = str(r.get("verdict") or "")
        page = str(r.get("page") or "")
        if v not in VERDICTS or not page:
            bad.append(str(r))
            continue
        # 🔴 Вердикт про прізвище («наш рід», «уже в каноні», «інше прізвище»)
        # приймається лише з гортача, тобто від людини (`source: sheet`, який
        # ставить кнопка). Агент, зібравши JSON руками, може закрити хіба
        # «не прізвище» й «не читається» — те, що йому й дозволено.
        if (v in ("hit", "known", "other-surname")
                and str(r.get("source") or "") not in HUMAN_SOURCES):
            bad.append(f"{r.get('run')}|{page}|{r.get('line_no')}: «{VERDICT_LABEL[v]}» "
                       f"без походження з гортача — вердикт про прізвище виносить людина")
            continue
        page = by_stem.get(Path(page).stem.lower(), page)
        ck = f"{r.get('run')}|{page}|{r.get('line_no')}"
        items[ck] = {"verdict": v, "note": str(r.get("note") or ""),
                     "surname": str(r.get("surname") or ""), "q": q,
                     "when": time.strftime("%Y-%m-%d"), "by": agent}
        surnames = [str(r["surname"])] if r.get("surname") and v in ("hit", "known") else []
        comment = f"вердикт пошуку{(' «' + q + '»') if q else ''}, рядок {r.get('line_no')}: " \
                  f"{VERDICT_LABEL[v]}" + (f" — {r['note']}" if r.get("note") else "")
        prev = existing.get(page)
        # Тип і спосіб уже описаного аркуша не затираються вердиктом рядка:
        # «birth», побачений оком, не стає «other» (рецензія 08.09).
        notes.append(PageNote(scan=page, page_type=prev.page_type if prev else "other",
                              surnames=surnames, status="partial",
                              method=prev.method if prev else "visual",
                              comment=comment, agent=agent))
    if not items:
        return {"error": "жодного дійсного вердикту в файлі", "bad": bad[:5]}
    rep = PS.annotate_pages(ref, notes)
    journal = ""
    from nyshporka.utils.atomic import CorruptFileError

    try:
        _verdicts_save(key, items)
    except (OSError, CorruptFileError) as exc:
        # Сховище сторінок уже оновлене; журнал гортача — ні. Сказати, а не
        # впасти: повтор імпорту домержив би коментар удруге.
        journal = f"журнал вердиктів не записано: {exc}"
    return {"case_key": key, "shifra": ref.shifra, "imported": len(items),
            "pages_added": len(rep.added), "pages_merged": len(rep.merged),
            "errors": rep.errors + ([journal] if journal else []), "bad": bad[:5],
            "by_verdict": dict(Counter(x["verdict"] for x in items.values()))}



# ── етап 6: регекс по шарах поза декодом ─────────────────────────────────────
#: Шари простору й де вони лежать. «Нотатки» — усе під `reports/`, КРІМ теки
#: прогонів: та тримає понад мільйон файлів, і обхід її коштує хвилини.
LAYERS = ("canon", "opys", "notes", "pages")

#: Рядок погляду у файлі справи (`indent=1` кладе кожне поле на свій рядок).
VIEW_LINE = re.compile(r'^\s*"(comment|agent)"\s*:')

#: Стеля обходу текстів OCR описів у `data/derived/*opys*`.
#:
#: 🔴 Стеля лишається — вона рятує від теки на десятки тисяч дрібних файлів.
#: Але про кожне спрацювання треба СКАЗАТИ: мовчазне звуження вибірки читається
#: як «не знайшлось», тобто дає хибний нуль там, де ми просто не дивились.
OPYS_FILE_CAP = 5000


def layer_files(layer: str) -> tuple[list[Path], list[str]]:
    """Файли шару і перелік звужень, які довелось зробити.

    Обхід дешевий за побудовою: канон — сотні карток, описи — десятки TSV і
    текстів OCR, нотатки — теки `reports/` без `htr`. Друге значення порожнє,
    коли шар прочесано ПОВНІСТЮ; інакше кожен рядок називає теку й числа.
    """
    from nyshporka.core.workspace import workspace

    ws = workspace()
    out: list[Path] = []
    cuts: list[str] = []
    if layer == "canon":
        out += sorted(ws.canonical.rglob("*.md")) if ws.canonical.is_dir() else []
    elif layer == "opys":
        raw = ws.raw
        if raw.is_dir():
            for d in sorted(raw.iterdir()):
                reg = d / "registry"
                if reg.is_dir():
                    out += sorted(reg.glob("*.tsv"))
                for side in sorted(d.glob("*_opys*.tsv")):
                    out.append(side)
        der = ws.derived
        if der.is_dir():
            for d in sorted(der.iterdir()):
                if d.is_dir() and "opys" in d.name.lower():
                    found = sorted(d.rglob("*.txt"))
                    out += found[:OPYS_FILE_CAP]
                    if len(found) > OPYS_FILE_CAP:
                        cuts.append(f"{d.name}: файлів {len(found)},"
                                    f" прочесано {OPYS_FILE_CAP}")
    elif layer == "pages":
        # Сховище сторінок разом із нотатником справи: коментарі аркушів,
        # звірені оком рядки, помилки опису, копії. Одна справа — один файл.
        from nyshporka.pagestore import store as PS

        if PS.pages_root().is_dir():
            out += sorted(PS.pages_root().glob("*/*.json"))
        # Погляд проєкту-підтеки (коментарі під його ціль) лежить окремо.
        if PS.view_mode() == "file" and ws.views.is_dir():
            out += sorted(ws.views.glob("*/*.json"))
    elif layer == "notes":
        rep = ws.reports
        if rep.is_dir():
            out += sorted(rep.glob("*.md"))
            for d in sorted(rep.iterdir()):
                if d.is_dir() and d.name != "htr":
                    out += sorted(d.rglob("*.md"))
    return out, cuts


#: Розширення, які має сенс читати регексом у теці, поданій ззовні.
DIR_SUFFIXES = (".md", ".txt", ".tsv", ".yaml", ".yml", ".json")


def dir_files(extra: list[str] | None) -> tuple[list[Path], list[str]]:
    """Файли тек і файлів, поданих `--dir`, — окремий шар, а не домішка.

    🔴 Раніше `--dir` домішувався до шару `notes` і для решти шарів мовчки
    ігнорувався: `--where canon --dir <тека>` читався як «прочесали й теку»,
    а насправді теку не відкривали. Тепер це власний шар зі своїм знаменником,
    і кожна причина не прочитати щось називається вголос.
    """
    out: list[Path] = []
    notes: list[str] = []
    for e in extra or []:
        p = Path(e)
        if p.is_file():
            out.append(p)
        elif p.is_dir():
            got = sorted(x for x in p.rglob("*")
                         if x.suffix.lower() in DIR_SUFFIXES)
            if not got:
                notes.append(f"{e}: тека є, але читабельних файлів"
                             f" ({', '.join(DIR_SUFFIXES)}) у ній немає")
            out += got
        else:
            notes.append(f"{e}: шляху не існує")
    return out, notes


def grep_layers(pattern: str, layers: list[str], *, ignore_case: bool = True,
                limit: int = 100, context: int = 0, extra: list[str] | None = None
                ) -> dict[str, Any]:
    """Регекс по канону, описах і нотатках — щоб «ми це вже знаємо?» було одним
    запитом, а не грепом по чотирьох схованках.

    Тека з `--dir` іде ОКРЕМИМ шаром `dir`: вона читається рівно раз, скільки б
    шарів не просили, і має власний знаменник у відповіді.
    """
    import re as _re

    flags = _re.IGNORECASE if ignore_case else 0
    try:
        rx = _re.compile(pattern, flags)
    except _re.error as exc:
        return {"error": f"регекс не розбирається: {exc}"}
    hits: list[dict[str, Any]] = []
    per_layer: dict[str, dict[str, int]] = {}
    cuts: list[str] = []
    from nyshporka.core.workspace import workspace
    from nyshporka.pagestore import store as PS

    root = workspace().root
    # 🔴 У проєкті-підтеці вбудований коментар файла справи — погляд кореня
    # старого типу, тобто чужий висновок: такі рядки не читаються, а лише
    # рахуються в «ще в проєкті …» (`core.projects.peek`).
    foreign_view = PS.view_mode() == "file"
    todo = list(layers) + (["dir"] if extra else [])
    for layer in todo:
        if layer == "dir":
            files, notes = dir_files(extra)
        else:
            files, notes = layer_files(layer)
        cuts += notes
        n_files = n_hits = 0
        for f in files:
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            n_files += 1
            lines = text.split("\n")
            skip_view = (foreign_view and layer == "pages"
                         and f.is_relative_to(PS.pages_root()))
            for i, ln in enumerate(lines, 1):
                if not rx.search(ln):
                    continue
                if skip_view and VIEW_LINE.match(ln):
                    continue
                n_hits += 1
                if len(hits) >= limit:
                    continue
                try:
                    rel = str(f.relative_to(root)).replace("\\", "/")
                except ValueError:
                    rel = str(f)
                h: dict[str, Any] = {"layer": layer, "file": rel, "line_no": i,
                                     "line": ln.strip()[:400]}
                if context:
                    h["before"] = [x.strip()[:200] for x in lines[max(0, i - 1 - context):i - 1]]
                    h["after"] = [x.strip()[:200] for x in lines[i:i + context]]
                hits.append(h)
        per_layer[layer] = {"files": n_files, "hits": n_hits}
    return {"hits": hits, "total": sum(v["hits"] for v in per_layer.values()),
            "layers": per_layer, "cuts": cuts}
