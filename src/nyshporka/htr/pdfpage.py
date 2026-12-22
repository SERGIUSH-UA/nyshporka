"""📄 Сторінка справи-PDF на вимогу — коли рендер, який читав прогін, не зберігся.

Хмарний прогін розгортає PDF у кадри на орендованому боксі й читає їх; на диску
лишається текст, а кадрів немає ніде. Гортач через це сліпий на третині
прогонів — і саме на тій третині, де справи найбільші.

🔴 головне: відповідність «кадр → сторінка PDF» тут доводиться, а не вгадується.
Показати не той аркуш гірше, ніж не показати нічого: людина звіряє прочитане з
оригіналом і робить висновок про рід — по чужій сторінці цей висновок буде
хибним і виглядатиме обґрунтованим.

Доказ дешевий і повний:

1. кадри пронумеровані щільно `1..N` (жодної діри);
2. сума сторінок усіх PDF справи дорівнює рівно `N`.

Обидві умови разом означають, що рендер ішов підряд по файлах, відсортованих
за іменем, — інших варіантів, які дали б ті самі числа, не буває. Не сходиться
бодай одна — відмова з поясненням, а не «спробуємо як вийде».

Заміряно на ДАХмО 315-1-7864: 3772 кадри, три PDF по 1217+1313+1242 = 3772.
"""
from __future__ import annotations

import contextlib
import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: Ширина рендера. Сегментація рахувалась на кадрах приблизно такого розміру;
#: дрібніше — не видно скоропису, більше — не додає читабельності, лише ваги.
DEFAULT_WIDTH = 2000

_NUM_RE = re.compile(r"(\d+)")


class PdfPageError(RuntimeError):
    """Сторінку не віддати — з поясненням, чому саме."""


@dataclass(frozen=True)
class Mapping:
    """Доведена відповідність кадрів і сторінок PDF."""

    pdfs: tuple[Path, ...]
    counts: tuple[int, ...]
    frames: int

    def locate(self, frame_no: int) -> tuple[Path, int]:
        """Номер кадру (з одиниці) → (файл PDF, сторінка з нуля)."""
        if not 1 <= frame_no <= self.frames:
            raise PdfPageError(f"кадру {frame_no} немає: у справі їх {self.frames}")
        i, index = locate_in(self.counts, frame_no)
        return self.pdfs[i], index


def frame_number(page: str) -> int | None:
    """`00042.jpg` → 42. None — якщо в імені немає числа.

    🔴 ОСТАННЄ число в імені, а не перше: `f792-1-55_0042.jpg` — це кадр 42, а
    не 792. З першим числом усі кадри такої теки мапились на одну сторінку
    PDF, і гортач показував той самий чужий аркуш для кожної.
    """
    nums = _NUM_RE.findall(Path(page).stem)
    return int(nums[-1]) if nums else None


def case_pdfs(case_dir: Path) -> list[Path]:
    """PDF справи, відсортовані за іменем — у тому ж порядку, що й рендер."""
    if not case_dir.is_dir():
        return []
    return sorted(p for p in case_dir.iterdir()
                  if p.is_file() and p.suffix.lower() == ".pdf")


def page_counts(pdfs: list[Path]) -> list[int]:
    """Сторінок у кожному PDF; не вийшло — виняток (`pdfcount.PdfCountError`).

    Через спільний лічильник із кешем на диску: `mapping()` кличуть на кожен
    показ сторінки, і без кешу 1200-сторінковий PDF відкривався щоразу заново.
    Хмарний файл тут стягується (`fetch=True`): людина попросила саме цю
    справу, і показати її без вмісту файла нічим.
    """
    from nyshporka import pdfcount

    return [pdfcount.pages(p, fetch=True) for p in pdfs]


def mapping(case_dir: Path, frames: list[str],
            total: int | None = None) -> Mapping:
    """Довести відповідність або відмовитись, назвавши причину.

    `frames` — кадри, які прогін прочитав. `total` — скільки їх було у справі,
    якщо прогін це записав (`frames_total` у меті).

    🔴 Навіщо `total`. Доказ будується на щільності `1..N`, але прогін буває
    частковим — обірваним, точковим, шардованим із утратою сторінки. Тоді
    прочитаних кадрів менше, ніж сторінок у PDF, і сувора перевірка відмовляла
    навіть там, де PDF справи лежить поруч: людина бачила «показати нічим» на
    справі, яку сама ж і читала. Знаючи знаменник, доказ лишається таким самим
    строгим — кадри мусять бути підмножиною `1..total`, а сторінок у PDF рівно
    `total`, — але вже не вимагає, щоб прогін дійшов до кінця.

    Без `total` (старі прогони, які його не писали) поведінка та сама, що й
    була: вимагаємо щільності. Це не регресія, а межа знання — вгадувати
    знаменник тут не можна, бо ціна помилки чужий аркуш.
    """
    expect = expected_frames(frames, total)
    pdfs = case_pdfs(case_dir)
    if not pdfs:
        raise PdfPageError(f"у теці справи немає PDF: {case_dir}")
    counts = page_counts(pdfs)
    check_counts(counts, expect, what="у PDF")
    return Mapping(pdfs=tuple(pdfs), counts=tuple(counts), frames=expect)


def expected_frames(frames: list[str], total: int | None = None) -> int:
    """Скільки сторінок мусить мати файл справи, щоб кадри прогону лягли на них.

    Перша половина доказу `mapping`, без файлів: кадри — підмножина `1..total`
    без повторів, а без `total` — щільно `1..N`. Спільна для PDF у теці справи
    й для онлайн-оригіналу (`htr.online`): правило одне, і розійтися воно не може.
    """
    nums = sorted(n for n in (frame_number(f) for f in frames) if n is not None)
    if not nums:
        raise PdfPageError("у прогоні немає кадрів із номером в імені")
    if total is not None and total > 0:
        if nums[-1] > total:
            raise PdfPageError(
                f"номер {nums[-1]} в імені кадру більший за число кадрів справи "
                f"({total}) — або імена файлів не нумерують аркушів (фото з телефона), "
                f"або це інший матеріал; сторінку PDF за ним не визначити")
        if len(set(nums)) != len(nums):
            # Два кадри з одним номером — імена не є нумерацією аркушів, і
            # будь-який мапінг показав би не той аркуш.
            raise PdfPageError(
                "номери кадрів у прогоні повторюються — за іменами файлів "
                "сторінку PDF не визначити; показувати не буду")
        return total
    if nums != list(range(1, len(nums) + 1)):
        # Діра в нумерації означає, що рендер не був суцільним (частину
        # кадрів відкинули, частину доклали окремо) — і зсув пішов би далі
        # по всій справі, тихо.
        holes = [n for i, n in enumerate(nums, 1) if n != i][:3]
        raise PdfPageError(
            f"нумерація кадрів не щільна (перший розрив біля {holes}), а "
            f"скільки кадрів мала справа, прогін не записав — "
            f"відповідність сторінкам PDF недоведена, показувати не буду")
    return len(nums)


def check_counts(counts: list[int] | tuple[int, ...], expect: int, *, what: str) -> None:
    """Друга половина доказу: сторінок у файлах справи рівно стільки, скільки кадрів."""
    if sum(counts) != expect:
        raise PdfPageError(
            f"сторінок {what} {sum(counts)}, а кадрів у справі {expect} — "
            f"це різний матеріал або інший рендер; показувати не буду")


def locate_in(counts: list[int] | tuple[int, ...], frame_no: int) -> tuple[int, int]:
    """Номер кадру (з одиниці) → (номер файла, сторінка з нуля) за кількостями сторінок."""
    total = sum(counts)
    if not 1 <= frame_no <= total:
        raise PdfPageError(f"кадру {frame_no} немає: у справі їх {total}")
    left = frame_no - 1
    for i, n in enumerate(counts):
        if left < n:
            return i, left
        left -= n
    raise PdfPageError(f"кадр {frame_no} не лягає в жоден файл")  # недосяжно


#: Менше стількох сторінок розгортаються в одному процесі: старт робітника
#: (~0.3 с) тоді дорожчий за виграш.
PARALLEL_MIN = 24


def _jobs() -> int:
    """Скільки процесів рендерить. Мінус два ядра — машина лишається живою."""
    import os

    return max(1, min(6, (os.cpu_count() or 2) - 2))


#: Завдання розгортання: PDF, сторінка з нуля, кадр, час PDF і розмір бокового
#: кадру старої версії, який треба переписати (0 — кадру ще немає).
Task = tuple[str, int, str, float, int]


def _pending(case_dir: Path, pdfs: list[Path]) -> list[Task]:
    """Що ще не розгорнуто — і що розгорнуто боком: завдання в порядку справи.

    🔴 Наявний кадр переписується лише тоді, коли він байт у байт є сирим
    образом повернутої сторінки: так його поклали версії до виправлення
    `/Rotate` (`_storinka_jpeg`). Тоді рушій читав аркуш на боці — 3–9 рядків
    замість ~60, і сама лише нова версія цього не виправила б: наявні кадри
    не переписуються. Кадр, що не збігається з образом, лишається як є —
    його поклав не цей код.
    """
    counts = page_counts(pdfs)
    digits = max(4, len(str(sum(counts))))
    out: list[Task] = []
    no = 0
    for path, n in zip(pdfs, counts, strict=True):
        mtime = path.stat().st_mtime
        existing: list[tuple[int, Path]] = []
        for index in range(n):
            no += 1
            dest = case_dir / f"{no:0{digits}d}.jpg"
            if not dest.exists():
                out.append((str(path), index, str(dest), mtime, 0))
            else:
                existing.append((index, dest))
        if existing:
            out += [(str(path), index, str(dest), mtime, size)
                    for index, dest, size in _bokovi(path, existing)]
    out.sort(key=lambda t: t[2])
    return out


def _bokovi(pdf: Path, existing: list[tuple[int, Path]]) -> list[tuple[int, Path, int]]:
    """Наявні кадри, що лежать сирим образом повернутої сторінки, і їхній розмір."""
    import pypdfium2 as pdfium

    out: list[tuple[int, Path, int]] = []
    try:
        doc = pdfium.PdfDocument(str(pdf))
    except Exception:
        return out
    try:
        for index, dest in existing:
            page = doc[index]
            images = list(page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE],
                                           max_depth=1))
            if len(images) != 1 or _bez_povorotu(page, images[0]):
                continue
            try:
                if images[0].get_filters() != ["DCTDecode"]:
                    continue
                raw = bytes(images[0].get_data(decode_simple=True))
            except Exception:
                continue
            size = dest.stat().st_size
            if size == len(raw) and dest.read_bytes() == raw:
                out.append((index, dest, size))
    finally:
        doc.close()
    return out


def bokovi_kadry(case_dir: Path) -> list[str]:
    """Імена наявних кадрів, що лежать боком (сирий образ повернутої сторінки).

    Лише дивиться, нічого не пише: план читання каже про них людині, а
    розгортає їх запуск (`htr.bokovi.rozvernuty`).
    """
    pdfs = case_pdfs(case_dir)
    if not pdfs:
        return []
    return [Path(t[2]).name for t in _pending(case_dir, pdfs) if t[4]]


def _render_tasks(tasks: list[Task], width: int) -> int:
    """Розгорнути сторінки в кадри — в ЦЬОМУ процесі. Повертає, скільки записано.

    Наявний кадр пропускається, крім бокового (`stale` — його розмір): той
    переписується, поки на диску лежить саме він, а не вже виправлений.
    """
    import os

    import pypdfium2 as pdfium

    from nyshporka.utils.atomic import atomic_write_bytes

    done = 0
    docs: dict[str, Any] = {}
    try:
        for pdf, index, dest, mtime, stale in tasks:
            target = Path(dest)
            if target.exists() and (not stale or target.stat().st_size != stale):
                continue
            doc = docs.get(pdf)
            if doc is None:
                doc = docs[pdf] = pdfium.PdfDocument(pdf)
            atomic_write_bytes(Path(dest), _storinka_jpeg(doc[index], width))
            os.utime(dest, (mtime, mtime))
            done += 1
    finally:
        for doc in docs.values():
            doc.close()
    return done


#: Відбиток PDF, з яких розгорнуто кадри цієї теки.
PDF_SIGNATURE_FILE = "_pdf_from.json"


def _pdf_signature(pdfs: list[Path]) -> list[list[Any]]:
    return [[p.name, p.stat().st_size] for p in pdfs]


def _check_pdf_signature(case_dir: Path, pdfs: list[Path]) -> None:
    """Кадри в теці розгорнуто з ЦИХ PDF — або відмова.

    🔴 Розгортання пропускає наявні кадри (`dest.exists()`), а номер кадру
    не знає, з якої книги він. Підміни PDF у теці з готовими кадрами (інцидент
    14.10.2026 з кешем стискання: під старим іменем лягла інша книга) дали б
    суміш: перші N сторінок від старої книги, решта від нової, і жодної помилки.
    Тому перше розгортання кладе поруч ім'я й розмір PDF, а далі розбіжність —
    відмова, а не чистка: тека кадрів тут може бути оригіналом (кадри FS
    поруч із PDF), і зносити її мовчки не можна. Тека без відбитка (розгорнута
    до цієї перевірки або покладена завантажувачем) лишається недоведеною, але
    не відхиленою — відбиток їй не дописується, бо провенанс кадрів невідомий.
    """
    import json

    from nyshporka.cloud.verify import frames_in

    now = _pdf_signature(pdfs)
    path = case_dir / PDF_SIGNATURE_FILE
    try:
        had = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        had = None
    if had is not None:
        if had != now:
            raise PdfPageError(
                f"PDF у {case_dir} не ті, з яких розгорнуто наявні кадри "
                f"(було {had}, тепер {now}). Інакше кадри старої книги склеїлись "
                f"би з новою під однією шифрою. Приберіть кадри `*.jpg` і "
                f"`{PDF_SIGNATURE_FILE}` та повторіть.")
        return
    if not frames_in(case_dir):
        with contextlib.suppress(OSError):
            path.write_text(json.dumps(now, ensure_ascii=False), encoding="utf-8")


def vytiahnuty_kadry(case_dir: Path, width: int = DEFAULT_WIDTH, *, jobs: int = 0,
                     on_line: Any = None, lyshe_bokovi: bool = False,
                     vypravleni: list[str] | None = None,
                     tilky: set[str] | None = None) -> int:
    """Розгорнути PDF справи в кадри `0001.jpg…` поруч. Повертає, скільки записано.

    🔴 Нумерація — рівно та, що доводить `mapping`: щільна `1..N` підряд по
    файлах, відсортованих за іменем. Інакше переглядач показав би не той
    аркуш проти прочитаного.

    Сторінка-скан із ОДНИМ вбудованим JPEG віддає його байти як є — без
    перестиснення, тобто без втрати дрібного скоропису; інша сторінка
    рендериться на `width` пікселів. Наявні кадри не переписуються: обірване
    розгортання дочитується, а не починається наново. Виняток — кадр, що лежить
    сирим образом повернутої сторінки (`_pending`): його розгорнула версія до
    0.27 боком, і він рендериться наново.

    🔴 Кадр бере час зміни свого PDF, а не мить розгортання. Ворота хмари
    (`cloud.frames.check_frames`) питають за часом кадрів, чи тека ще
    качається, і щойно розгорнута справа виглядала б недокачаною ще п'ять
    хвилин. Питання ж про джерело: докачано PDF — докачано й кадри.

    ⚡ Рендер іде в кількох ПРОЦЕСАХ (`jobs`, 0 — за ядрами): pdfium не
    потокобезпечний навіть на різних документах, а одна сторінка JPEG 2000
    рендериться ~0.6–0.8 с. Заміряно 05.10.2026: ДАЖО 1-78-965 і 966 (329 і
    383 стор.) розгортались в один потік 212 і 208 с — половина всієї
    підготовки хмарного заходу. Робітник, що впав, нічого не ламає: його
    сторінки дорендерюються тут же, в цьому процесі.

    `lyshe_bokovi` — для теки, де кадри вже є: лише переписати бокові, а
    відсутніх не дорендерювати. `vypravleni` дістає імена переписаних
    бокових кадрів — прочитане з них відкладає `htr.bokovi`. Кадри там могли прийти й не з цього PDF
    (плівка FS поруч із PDF Commons), і повне розгортання задвоїло б справу.
    `tilky` — переписати лише ці бокові кадри (імена): решту `htr.bokovi`
    лишає боком, бо прочитане з них відкласти не вдалось.
    """
    import subprocess
    import sys
    import time

    pdfs = case_pdfs(case_dir)
    if not pdfs:
        return 0
    _check_pdf_signature(case_dir, pdfs)
    tasks = _pending(case_dir, pdfs)
    if lyshe_bokovi:
        tasks = [t for t in tasks if t[4]]
    if tilky is not None:
        tasks = [t for t in tasks if not t[4] or Path(t[2]).name in tilky]
    if not tasks:
        return 0
    say = on_line or (lambda _s: None)
    bokom = sum(1 for t in tasks if t[4])
    workers = min(jobs if jobs > 0 else _jobs(), max(1, len(tasks) // PARALLEL_MIN))
    t0 = time.perf_counter()
    say(f"розгортаю PDF у кадри: {len(tasks)} стор."
        + (f" у {workers} процесах" if workers > 1 else ""))
    if workers > 1:
        import json

        # Суцільні шматки, а не через одну: кожен робітник відкриває свої PDF
        # один раз і йде по них підряд.
        size = -(-len(tasks) // workers)
        procs = []
        for k in range(workers):
            chunk = tasks[k * size:(k + 1) * size]
            if not chunk:
                continue
            proc = subprocess.Popen(
                [sys.executable, "-m", "nyshporka.htr.pdfpage", "--width", str(width)],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
            procs.append(proc)
            assert proc.stdin is not None
            proc.stdin.write(json.dumps(chunk))
            proc.stdin.close()
        for proc in procs:
            assert proc.stderr is not None
            err = proc.stderr.read()
            if proc.wait() and err.strip():
                say(f"⚠ робітник розгортання впав ({err.strip()[-200:]}) — дорендерюю тут")
    # Що лишилось (один процес, малий PDF або робітник, що впав) — тут.
    _render_tasks(tasks, width)
    written = sum(1 for _pdf, _i, dest, _m, _s in tasks if Path(dest).exists())
    say(f"розгорнуто {written} кадрів за {time.perf_counter() - t0:.0f} с")
    if bokom and vypravleni is not None:
        # Розгорнутий наново кадр уже не той, що був: розмір інший за розмір
        # сирого образу. Що з ним робити далі (прочитане, кеш) — `htr.bokovi`.
        vypravleni += [Path(dest).name for _p, _i, dest, _m, stale in tasks
                       if stale and Path(dest).is_file()
                       and Path(dest).stat().st_size != stale]
    return written


def _storinka_jpeg(page: Any, width: int) -> bytes:
    """JPEG сторінки: вбудований як є, коли він там один, інакше рендер на `width`.

    📏 Ширина, а не власна роздільність скану, — свідомо. Скан у JPEG 2000
    (ДАЖО 1-78-965, розворот 3908×3131) рендериться в 2000×1624, і А/Б на 20
    сторінках тієї справи (05.10.2026, Писар v19 + Дяк-Літописець) різниці
    з кадром 3800×3100 не показав: згода голосів 0.680 проти 0.672, рядків
    ≥0.8 — 55.7 проти 55.0 %, пік карти той самий (сегментатор усе одно
    зводить кадр до 1800), а сторінка вищої роздільності читалась на 19 %
    довше й важила вдвічі більше в заливці.

    🔴 Байти як є — лише коли PDF кладе образ без повороту: сторінка без
    `/Rotate` і матриця без обертання чи дзеркала. Фото з телефона лежить у
    PDF боком (4032×3024), а прямо його ставить `/Rotate 90` сторінки; сирі
    байти дали б рушію аркуш на боці. Так ДАК 312-1-51, 53, 55, 57
    (05.10.2026) прочитались по 3–9 рядків на сторінку замість ~60. Рендер
    `/Rotate` враховує.
    """
    import pypdfium2 as pdfium

    images = list(page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE],
                                   max_depth=1))
    if len(images) == 1 and _bez_povorotu(page, images[0]):
        try:
            if images[0].get_filters() == ["DCTDecode"]:
                raw = bytes(images[0].get_data(decode_simple=True))
                if raw[:2] == b"\xff\xd8":
                    return raw
        except Exception:
            pass    # незвичний образ — рендер нижче впорається
    scale = max(0.5, min(6.0, width / max(1.0, page.get_width())))
    pil = page.render(scale=scale).to_pil()
    buf = io.BytesIO()
    pil.convert("RGB").save(buf, format="JPEG", quality=92)
    return buf.getvalue()


def _bez_povorotu(page: Any, image: Any) -> bool:
    """Чи кладе PDF образ на сторінку прямо: без `/Rotate`, повороту й дзеркала."""
    try:
        if page.get_rotation() % 360:
            return False
        a, b, c, d, _e, _f = image.get_matrix().get()
    except Exception:
        return False
    return bool(b == 0 and c == 0 and a > 0 and d > 0)


def render(case_dir: Path, frames: list[str], page: str,
           width: int = DEFAULT_WIDTH, total: int | None = None) -> bytes:
    """PNG сторінки справи-PDF, що відповідає кадру `page`."""
    import pypdfium2 as pdfium

    no = frame_number(page)
    if no is None:
        raise PdfPageError(f"з імені «{page}» не видно номера кадру")
    path, index = mapping(case_dir, frames, total).locate(no)
    doc = pdfium.PdfDocument(str(path))
    try:
        pdf_page = doc[index]
        scale = max(0.5, min(6.0, width / max(1.0, pdf_page.get_width())))
        pil = pdf_page.render(scale=scale).to_pil()
    finally:
        doc.close()
    buf = io.BytesIO()
    pil.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _worker(argv: list[str]) -> int:
    """Робітник `vytiahnuty_kadry`: завдання — JSON зі stdin."""
    import json
    import sys

    width = int(argv[argv.index("--width") + 1]) if "--width" in argv else DEFAULT_WIDTH
    tasks = [tuple(t) for t in json.loads(sys.stdin.read() or "[]")]
    _render_tasks(tasks, width)
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(_worker(sys.argv[1:]))
