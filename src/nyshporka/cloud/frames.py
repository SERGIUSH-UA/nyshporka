"""🎞 Кадри перед дорогою: чи цілі, чи всі, чи не завеликі.

Усе тут стоїть ДО оренди й нічого не коштує, а ловить те, що після оренди
коштує найдорожче:

* **обрізаний кадр.** Завантажувач, убитий посеред запису, лишає файл
  правильного імені й неправильного вмісту. Рушій на ньому не падає — він
  читає верхню половину аркуша й віддає текст, тож справа виглядає прочитаною;
* **тека, яка ще качається.** Захід, пущений на недокачану справу, читає
  частину й чесно рапортує «повністю»: знаменник він бере з тієї самої теки;
* **кадри по 6–12 МБ.** Модель працює з рядковими кропами, і зайві пікселі їй
  нічого не дають, а платять за них двічі — сегментація йде по повному растру
  (заміряно: 61 с на сторінку проти 17 с на висоті 3100), і на машину їде
  вп'ятеро більше байтів. Шість оренд поспіль уже давали нуль сторінок саме
  так: архів качався довше, ніж жила машина.

🔴 Оригінали не чіпаються ніколи. Стиснута копія лягає в похідні дані простору
(`derived/cloud/frames/<ім'я справи>`), а в мету прогону після забору
вписується тека оригіналів: кроп зі стиснутого кадру вдвічі дрібніший, а
знахідку звіряють саме кропом.
"""
from __future__ import annotations

import contextlib
import os
import statistics
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from nyshporka.cloud.base import CloudError
from nyshporka.utils.exif import SIDEWAYS, TURNED, orientation, turn_by_tag

#: Тека, у яку писали пізніше за стільки секунд тому, — ще качається.
STILL_WRITING_SEC = 300

#: 🔴 Те саме, коли повноту ДОВЕДЕНО: завантажувач записав, скільки кадрів
#: віддало джерело (`_source.json` → `frames`, або повний сайдкар плівки), і
#: стільки їх на диску, кожен із цілим кінцем файла. П'ять хвилин чекання тоді
#: нічого не ловили — людина обходила їх `--allow-partial` руками (14 і
#: 15.10.2026). Короткий проміжок лишається на кадр, який ще дописується.
#: 🔴 Число з бібліотеки (`frames_expected`) доказом НЕ є: його рахують із того
#: самого диска, тож на недокачаній теці воно збігається саме з собою.
DONE_GAP_SEC = 30

#: Найдовша основа імені кадру в байтах UTF-8. Рушій на машині пише поруч із
#: кадром файли з довшим хвостом — кеш сегментації `<основа>.o270.c1600.seg.json.gz`
#: і його тимчасовий `<основа>.o270.c1600.seg.json.<pid>.tmp` (~32 байти), а Linux
#: не дає імені понад 255 байт. 21–22.11.2026 пачка з кирилицею в іменах кадрів
#: (назви тек Уманських переписів) дала на машині `Errno 36: File name too long`
#: на 414 кадрах, і захід переорендовував машини колом, бо збій ішов за справою.
MAX_FRAME_STEM_BYTES = 215

#: Медіана кадру понад стільки МБ — стискати перед дорогою.
SHRINK_MEDIAN_MB = 3.0

#: Формати, які читач на орендованій машині бере з архіву кадрів. 🔴 Вужче за
#: те, що вміє локальне читання: TIFF у цей перелік не входить, і кадр у ньому
#: мовчки випав би зі знаменника — тобто половина справи виглядала б
#: прочитаною повністю. Такі кадри перетворюються на JPEG при стисканні.
CLOUD_READY_EXT = {".jpg", ".jpeg", ".png"}

#: Робоча висота кадру. А/Б формату робився на парафіяльній книзі: сірий JPEG
#: висотою 3100 проти RGB PNG 4800×6400 дав символів 1.02×, рядків від восьми
#: символів 1.00×, і знахідка шуканого прізвища збереглась. Тобто зменшення —
#: не компроміс, а усунення марної роботи.
TARGET_HEIGHT = 3100
JPEG_QUALITY = 90

#: Кадр не вищий за це вже має робочу висоту, і стискати його нема чого, хоч
#: би скільки він важив. 🔴 Без цієї межі тека, яку завантажувач сам звів до
#: 3100 (сірий JPEG ~3 МБ на розвороті), перекодовувалась у копію того самого
#: обсягу: 29.09.2026 два томи дали 6.4 ГБ копій «×1 за обсягом» на диску,
#: де лишалось 8 ГБ.
FIT_HEIGHT = TARGET_HEIGHT

#: Скільки хвоста файла читати в пошуках маркера кінця.
_TAIL_BYTES = 8192

#: Сайдкар завантажувача плівок: `{…: {"file": ім'я, "size": байт, …}}`.
FS_SIDECAR = "_fs_meta.json"


class FramesError(CloudError):
    """Кадри не годяться в дорогу — з поясненням, що саме з ними не так."""


@dataclass(frozen=True)
class FramesReport:
    """Що знайшла звірка кадрів."""

    n: int
    total_mb: float
    median_mb: float
    bad: list[str] = field(default_factory=list)
    #: Скільки хвилин тому записано найсвіжіший кадр, якщо менше п'яти, —
    #: інакше `None`.
    still_writing_min: float | None = None
    #: Скільки кадрів обіцяв завантажувач (паспорт чи сайдкар плівки); 0 — не
    #: відомо. Збіг із `n` знімає п'ятихвилинне чекання (`DONE_GAP_SEC`).
    declared: int = 0
    #: Кадри у форматі, якого читач на машині не бере (`.tif` і подібні).
    #: 🔴 Не дрібниця: локальне читання TIFF розуміє, а хмарний захід пакує
    #: лише JPEG і PNG — тож такий кадр мовчки випадає зі знаменника, і
    #: половина справи виглядає прочитаною повністю.
    alien: list[str] = field(default_factory=list)
    #: Скільки кадрів вищі за робочу висоту (`FIT_HEIGHT`). `None` — висоти
    #: не міряно; тоді стискання вирішує сама медіана, як раніше.
    over_height: int | None = None
    #: Кадри з міткою EXIF «догори ногами» (`utils.exif`). 🔴 Такій справі копія
    #: потрібна за будь-якої ваги кадрів: без неї рушій читає пікселі як лежать
    #: і дає сміття без жодної помилки (ЦДІАК 442-300-2, 24.11.2026).
    upside_down: list[str] = field(default_factory=list)
    #: Кадри з міткою EXIF «на боці» (5–8, `utils.exif`). 🔴 Так само потрібна
    #: копія за будь-якої ваги: рушій без `--orient-check` читає кадр як лежить,
    #: і сторінка виходить ПОРОЖНЬОЮ (ДАВіО ф.480: 5 346 із 32 066 стор.).
    sideways: list[str] = field(default_factory=list)

    @property
    def heavy(self) -> bool:
        if self.alien or self.upside_down or self.sideways:
            return True
        if self.median_mb <= SHRINK_MEDIAN_MB:
            return False
        # важкі, але всі вже робочої висоти — перекодування нічого не дасть
        return self.over_height is None or self.over_height > 0

    def as_dict(self) -> dict[str, Any]:
        return {"n": self.n, "total_mb": self.total_mb,
                "median_mb": self.median_mb, "bad": self.bad[:50],
                "bad_count": len(self.bad),
                "still_writing_min": self.still_writing_min,
                "declared": self.declared,
                "alien": self.alien[:50], "alien_count": len(self.alien),
                "upside_down": self.upside_down[:50],
                "upside_down_count": len(self.upside_down),
                "sideways": self.sideways[:50],
                "sideways_count": len(self.sideways),
                "over_height": self.over_height, "heavy": self.heavy}


def _pil() -> Any:
    """Pillow — ліниво й зі зрозумілою відмовою.

    Оркестрація хмарного заходу живе й там, де немає ні рушія, ні його
    залежностей, тож імпорт на рівні модуля валив би `nysh cloud --help` на
    машині, де зображень ніхто не відкриває.
    """
    try:
        from PIL import Image
    except ImportError:
        raise FramesError(
            "для звірки й стискання кадрів потрібен Pillow, а його в цьому "
            "середовищі немає. Поставте: `pip install pillow` (або перевстановіть "
            "Нишпорку — Pillow входить у її основні залежності).") from None
    return Image


def _fs_sidecar(d: Path) -> dict[str, dict[str, Any]]:
    """Що завантажувач плівок записав про кожен кадр. `{}` — сайдкара немає."""
    from nyshporka.utils.atomic import CorruptFileError, read_json

    try:
        raw = read_json(d / FS_SIDECAR, default={})
    except (CorruptFileError, OSError):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for entry in (raw.values() if isinstance(raw, dict) else []):
        if isinstance(entry, dict) and entry.get("file"):
            out[str(entry["file"])] = entry
    return out


def check_frames(case_dir: Path | str, *, now: float | None = None) -> FramesReport:
    """Цілість кожного кадру: розмір, кінець файла, розбір заголовка, сайдкар.

    🔴 Кінець файла перевіряється окремо, бо `verify()` у Pillow обрізаного
    JPEG не ловить: він читає заголовок, а обрив сидить у хвості. Саме такий
    кадр лишає завантажувач, убитий посеред запису.

    🔴 Сайдкар знає РОЗМІР кожного скачаного кадру. Розбіжність означає, що
    кадр перезаписано або обрізано (дві копії черги вже писали в одну теку), а
    кадр, записаний у сайдкар, але відсутній на диску, — що тека неповна.
    Сайдкара може не бути зовсім: тоді цієї перевірки просто немає.
    """
    from nyshporka.cloud.verify import frames_in

    image = _pil()
    d = Path(case_dir)
    frames = frames_in(d)
    sidecar = _fs_sidecar(d)
    on_disk = {f.name for f in frames}
    bad: list[str] = [f"{name}: є в {FS_SIDECAR}, на диску немає"
                      for name in sorted(set(sidecar) - on_disk)]
    sizes: list[int] = []
    over_height = 0
    upside: list[str] = []
    sideways: list[str] = []
    newest = 0.0
    for f in frames:
        stem_bytes = len(f.stem.encode("utf-8"))
        if stem_bytes > MAX_FRAME_STEM_BYTES:
            bad.append(f"{f.name}: ім'я задовге для машини ({stem_bytes} байт без "
                       f"розширення, межа {MAX_FRAME_STEM_BYTES}) — перейменувати кадри "
                       f"коротше")
            continue
        stat = f.stat()
        size = stat.st_size
        newest = max(newest, stat.st_mtime)
        sizes.append(size)
        want = (sidecar.get(f.name) or {}).get("size")
        if isinstance(want, int) and not isinstance(want, bool) and want != size:
            bad.append(f"{f.name}: {size} байт, а завантажувач записав {want} — "
                       f"перезаписаний або обрізаний")
            continue
        if size == 0:
            bad.append(f"{f.name}: 0 байт")
            continue
        with f.open("rb") as fh:
            fh.seek(max(0, size - _TAIL_BYTES))
            tail = fh.read()
        suffix = f.suffix.lower()
        if suffix in (".jpg", ".jpeg") and b"\xff\xd9" not in tail:
            bad.append(f"{f.name}: обрізаний (немає кінця JPEG)")
            continue
        if suffix == ".png" and b"IEND" not in tail:
            bad.append(f"{f.name}: обрізаний (немає кінця PNG)")
            continue
        try:
            with image.open(f) as im:
                if im.size[1] > FIT_HEIGHT:
                    over_height += 1
                im.verify()
            # Мітку — окремим відкриттям: на PNG `getexif()` дочитує файл, і
            # `verify()` після нього бракує цілий кадр.
            with image.open(f) as im:
                tag = orientation(im)
                if tag == 3:
                    upside.append(f.name)
                elif tag in SIDEWAYS:
                    sideways.append(f.name)
        except Exception as exc:    # будь-яка відмова розбору = битий кадр
            bad.append(f"{f.name}: не розбирається ({type(exc).__name__})")
    alien = [f.name for f in frames if f.suffix.lower() not in CLOUD_READY_EXT]
    total = sum(sizes) / 1e6
    median = statistics.median(sizes) / 1e6 if sizes else 0.0
    age = ((now if now is not None else time.time()) - newest) if newest else None
    declared = _declared_frames(d, sidecar)
    proven = bool(declared) and len(frames) >= declared and not bad
    gap = DONE_GAP_SEC if proven else STILL_WRITING_SEC
    writing = (round(max(0.0, age) / 60, 1)
               if age is not None and age < gap else None)
    return FramesReport(n=len(frames), total_mb=round(total, 1),
                        median_mb=round(median, 2), bad=bad,
                        still_writing_min=writing, alien=alien,
                        over_height=over_height, declared=declared,
                        upside_down=upside, sideways=sideways)


def _declared_frames(d: Path, sidecar: dict[str, dict[str, Any]]) -> int:
    """Скільки кадрів віддало джерело за словами завантажувача; 0 — не відомо.

    Паспорт (`_source.json` → `frames`) пише завантажувач із каталогу джерела;
    сайдкар плівки FamilySearch — по запису на кадр.
    """
    from nyshporka.utils.atomic import CorruptFileError, read_json

    try:
        raw = read_json(d / "_source.json", default={})
    except (CorruptFileError, OSError):
        raw = {}
    n = raw.get("frames") if isinstance(raw, dict) else None
    if isinstance(n, int) and not isinstance(n, bool) and n > 0:
        return n
    return len(sidecar)


# ── стискання ────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class ShrinkResult:
    """Що зробило стискання."""

    dst: Path
    total: int
    done: int
    skipped: int
    rotated: int = 0
    #: Кадри, де ширина більша за висоту. Саме число, без вироку: це або
    #: телефонна зйомка з книгою на боці, або законний кадр-розворот.
    landscape: int = 0
    src_bytes: int = 0
    dst_bytes: int = 0
    failed: list[str] = field(default_factory=list)
    #: Скільки кадрів повернуто на 180° за міткою EXIF «догори ногами».
    flipped: int = 0
    #: Скільки кадрів повернуто за міткою EXIF «на боці» (5–8).
    turned: int = 0

    @property
    def ratio(self) -> float:
        return round(self.src_bytes / self.dst_bytes, 1) \
            if self.src_bytes and self.dst_bytes else 0.0


def shrink_dir_for(case_dir: Path | str, name: str = "") -> Path:
    """Куди стискати кадри: `<похідні>/cloud/frames/<ім'я справи>`.

    🔴 Ім'я теки = ім'я справи, бо план бере з нього ім'я прогону й теку
    результату. Стиснуте в `frames-<щось>` дало б прогін із чужим іменем, і
    текст ліг би не поруч зі справою, а в теку, якої ніхто не шукатиме.

    `name` — ім'я прогону з `htr.runname.run_name`: без нього дві справи з
    однаковою текою (`spr-145` у двох фондах) стискались би в одну.
    """
    from nyshporka.core.workspace import workspace

    d = Path(case_dir)
    stem = name or (d.parent.name if d.name == "pages" else d.name)
    return workspace().derived / "cloud" / "frames" / stem


#: Паспорт стиснутої копії: чия вона.
CLAIM_FILE = "_from.txt"


#: Відбиток вмісту оригіналу, з якого складено копію (`_from.json`). Окремий
#: файл, а не другий рядок `_from.txt`: `_from.txt` читають інші (друкарські
#: видання беруть його цілком як шлях), і старі кеші мають лише його.
FINGERPRINT_FILE = "_from.json"

#: Позначка у відбитку: кадри з міткою EXIF у цій копії повернуті. `1` —
#: лише «догори ногами» (3), з 24.11.2026; `2` — ще й «на боці» (5–8), з
#: 08.12.2026. Кеш із меншою позначкою, ніж потрібно теці, недійсний.
UPRIGHT_MARK = 2
#: Позначка, якої досить теці, де є лише кадри догори ногами.
UPRIGHT_MARK_FLIP_ONLY = 1


def source_fingerprint(files: list[Path]) -> dict[str, Any]:
    """Дешевий відбиток теки кадрів: кількість і хеш переліку «ім'я + розмір».

    🔴 Без читання байтів і БЕЗ mtime. Розмір + ім'я ловить підміну книги
    (інший скан того самого номера ніколи не важить рівно стільки ж по всіх
    кадрах), а mtime тека губить при кожному копіюванні на інший диск — і
    відтворюваний кеш на години стискання інвалідувався б без причини.
    """
    import hashlib

    h = hashlib.sha1()
    for p in files:
        h.update(f"{p.name}\0{p.stat().st_size}\n".encode())
    return {"n": len(files), "sig": h.hexdigest()}


def _read_fingerprint(dst_dir: Path) -> dict[str, Any] | None:
    import json

    try:
        got = json.loads((dst_dir / FINGERPRINT_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) and "sig" in got else None


def _purge_cache(dst_dir: Path) -> int:
    """Прибрати стиснуті кадри й службові файли ЦІЄЇ копії. Повертає, скільки кадрів."""
    from nyshporka.cloud.verify import frames_in

    n = 0
    for q in frames_in(dst_dir):
        q.unlink(missing_ok=True)
        n += 1
    for q in dst_dir.glob("*.part"):
        q.unlink(missing_ok=True)
    (dst_dir / FINGERPRINT_FILE).unlink(missing_ok=True)
    return n


def drop_cache(name: str) -> int:
    """Прибрати стиснуту копію справи `name` після повного забору. Повертає, скільки кадрів.

    🔴 За кілька днів роботи ця тека виросла в користувачки до 20 ГБ і
    заповнила диск C до нуля — і наступний захід упав на пакуванні (відгук
    18.10.2026). Копія відтворювана (стискання детерміноване), а потрібна лише
    до кінця заходу, тож наглядач кличе це гачком при вердикті `ok`.

    Чіпається лише власна копія: тека прямо в `cloud/frames`, з паспортом
    `_from.txt`, без лінків. Решта — нуль і жодної дії.
    """
    import shutil

    from nyshporka.core.workspace import workspace

    root = (workspace().derived / "cloud" / "frames").resolve()
    d = root / name
    if (not name or Path(name).name != name or not d.is_dir() or d.is_symlink()
            or d.resolve().parent != root or not (d / CLAIM_FILE).is_file()):
        return 0
    n = _purge_cache(d)
    shutil.rmtree(d, ignore_errors=True)
    return n


def _claim_dir(dst_dir: Path, src_dir: Path,
               files: list[Path] | None = None, *,
               on_line: Any = None, flips: bool = False,
               sideways: bool = False) -> None:
    """Записати, чию копію тут складено, — або відмовити, якщо вона чужа.

    🔴 Ім'я теки справи унікальним не буває: `pages`, `spr-1`, `probe` з різних
    архівів збігаються постійно, а імена кадрів у них однакові (`0001.jpg`).
    Стискання ж пропускає готове, тож друга справа мовчки дістала б кадри
    ПЕРШОЇ й поїхала читати чужу книгу під своєю шифрою. Перелік імен цього не
    ловить — саме тому копія підписана шляхом оригіналу.

    🔴 Шлях — не весь підпис (інцидент 14.10.2026). `data/raw/davo_904/
    op31-spr-5` з книгою на 302 кадри стиснули в кеш `op31-spr-5`; наступного
    дня теку перейменували на `-6`, а під старим іменем поклали ІНШУ книгу на
    624 сторінки. Шлях той самий → `_claim_dir` пропустив, `shrink` взяв готові
    302 старі кадри, і на машину поїхала стара книга під новою шифрою (помітив
    лише наглядач: «у плані 624 кадрів, бокс рахував 302»). Тому поруч зі
    шляхом лежить відбиток вмісту оригіналу (`_from.json`: кількість кадрів і
    хеш імен+розмірів).

    Розбіжність відбитка НЕ відмова, а недійсний кеш: це відтворюваний build
    за тим самим шляхом, тож його знесено й стиснуто наново. Відмова змушувала б
    людину чистити теку руками, а помилка лишалась би можливою — гірше того,
    що кеш однаково нічого не вартий. Від чужого ШЛЯХУ запобіжник лишився
    відмовою, як було: там невідомо, чия то тека, і зносити її не наше рішення.
    Усі наступні читачі кешу беруть його вже після `shrink`, а прогони на
    ньому спираються лише через план, який будується з уже стиснутого.

    Старий кеш без відбитка (десятки таких на диску) не ламаємо, але й не
    довіряємо сліпо: кількість кадрів у ньому мусить збігатися з оригіналом.
    Менше — недійсний; це перетинається з обірваним стисканням старого зразка,
    і воно просто починається наново (дорожче, зате без чужої книги). Збіг
    кількості приймається, відбиток дописується.

    🔴 `flips` — в оригіналі є кадри догори ногами (`utils.exif`), `sideways` —
    на боці (мітка 5–8). Копія таких кадрів має бути повернутою, і відбиток це
    засвідчує позначкою `upright`. Кеш без позначки (чи з позначкою `1`, коли
    є кадри на боці) складено до повороту — недійсний: ім'я й розмір оригіналу
    ті самі, а пікселі в кеші лежать неповернуті.
    """
    claim = dst_dir / CLAIM_FILE
    mine = str(src_dir.resolve())
    try:
        theirs = claim.read_text(encoding="utf-8").strip()
    except OSError:
        theirs = ""
    if theirs and theirs != mine:
        raise FramesError(
            f"у {dst_dir} лежить стиснута копія ІНШОЇ теки ({theirs}) — імена "
            f"тек справ збіглися. Приберіть її або перейменуйте теку справи; "
            f"інакше на машину поїхали б чужі кадри під вашою шифрою.")
    if not theirs:
        with contextlib.suppress(OSError):
            claim.write_text(mine, encoding="utf-8")
    if files is None:
        return
    now = source_fingerprint(files)
    need = UPRIGHT_MARK if sideways else (UPRIGHT_MARK_FLIP_ONLY if flips else 0)
    if need:
        now["upright"] = UPRIGHT_MARK
    have = _read_fingerprint(dst_dir)
    if theirs:      # копія з підписом-шляхом — наша; чию тека без підпису, невідомо
        from nyshporka.cloud.verify import frames_in

        cached = len(frames_in(dst_dir))
        if have is not None:
            same = have.get("sig") == now["sig"] and have.get("n") == now["n"]
            why = "вміст оригіналу змінився під тим самим шляхом"
            if same and need and int(have.get("upright") or 0) < need:
                same = False
                why = "кадри з міткою EXIF лежать у кеші неповернутими"
        else:
            same = cached == 0 or (cached == now["n"] and not need)
            why = (f"старий кеш без відбитка: у ньому {cached} кадрів, а в "
                   f"оригіналі {now['n']}"
                   + ("; кадри з міткою EXIF у ньому не повернуті" if need else ""))
        if not same:
            gone = _purge_cache(dst_dir)
            if on_line:
                on_line(f"⚠ кеш стиснутих кадрів недійсний ({why}) — знесено "
                        f"{gone} кадрів, стискаю наново")
    import json

    with contextlib.suppress(OSError):
        (dst_dir / FINGERPRINT_FILE).write_text(
            json.dumps(now, ensure_ascii=False), encoding="utf-8")


def default_jobs() -> int:
    """Скільки кадрів стискати одночасно.

    💰 Замір 21.09.2026 (40 кадрів ДАХмО ф.315, медіана 6 МБ, 8 ядер):
    один потік — 104 кадр/хв, чотири — 362, вісім — 484 (×4.6). На партії з
    шести тисяч кадрів це різниця між годиною й чвертю години, тобто питання
    не зручності, а того, чи доживе людина до старту заходу.

    Мінус два ядра — щоб машина лишалась живою: стискання часто йде, поки
    людина працює. Стеля у вісім: далі впирається диск, а не процесор.
    """
    return max(1, min(8, (os.cpu_count() or 2) - 2))


def shrink(src: Path | str, dst: Path | str, *, target_h: int = TARGET_HEIGHT,
           quality: int = JPEG_QUALITY, rotate_landscape: bool = False,
           jobs: int = 0, on_line: Any = None) -> ShrinkResult:
    """Зменшити кадри до робочого розміру: сірий JPEG заданої висоти.

    Ідемпотентно: наявне в цілі пропускається, тож перерване стискання
    доганяється повторним викликом. Кадр пишеться в тимчасовий файл і лише
    потім дістає своє ім'я — інакше обірваний запис лишив би в цілі рівно той
    обрізаний кадр, від якого стоїть `check_frames`, і наступний виклик
    пропустив би його як готовий.

    🔴 Кадр НА БОЦІ. Зменшення без повороту стискає аркуш, покладений на бік,
    по короткій стороні: висота рядка падає вдвічі, і рушій розсипається ще до
    сегментації. На замовній телефонній зйомці це норма, а не виняток (706
    кадрів із 711 в одній партії). Правило повороту одне й перевірене оком:
    ширина більша за висоту → 90° за годинниковою. Мітки EXIF для цього
    правила не досить — на тому ж матеріалі вона стояла на восьми кадрах із 711.
    Але де мітка Є, кадр повертається за нею завжди і ПЕРШИМ: «догори ногами»
    (`3`) — на 180°, «на боці» (`5–8`) — як показує переглядач
    (`utils.exif`; ЦДІАК 442-300-2, 24.11.2026; ДАВіО ф.480, 08.12.2026).

    🔴 Але безумовно крутити НЕ МОЖНА: є законно-ландшафтний матеріал —
    кадр-розворот, два аркуші в одному. Тихий поворот таких кадрів був би тією
    самою мовчазною пасткою з іншого боку. Тому без `rotate_landscape` не
    крутиться нічого, а число ландшафтних кадрів повертається у результаті —
    щоб вибір не лишився мовчазним у жодному напрямку.
    """
    from nyshporka.cloud.verify import frames_in

    image = _pil()
    say = on_line or (lambda _s: None)
    src_dir, dst_dir = Path(src), Path(dst)
    if not src_dir.is_dir():
        raise FramesError(f"немає теки {src_dir}")
    files = frames_in(src_dir)
    stems: dict[str, str] = {}
    for p in files:
        # 🔴 Усе стає `<ім'я>.jpg`, тож `0001.png` і `0001.jpg` зіллються в
        # один кадр, і захід прочитає на сторінку менше без жодної помилки.
        if p.stem in stems:
            raise FramesError(
                f"у теці два кадри з одним іменем: {stems[p.stem]} і {p.name}. "
                f"Після стискання вони стали б одним файлом — перейменуйте один.")
        stems[p.stem] = p.name

    # Передпрохід ДО захоплення теки: кадри догори ногами вирішують, чи
    # придатний уже складений кеш (`_claim_dir(flips=…)`).
    landscape = 0
    tags: dict[str, int] = {}       # ім'я → мітка EXIF, за якою кадр повертається
    for p in files:
        try:
            with image.open(p) as probe:
                tag = orientation(probe)
                w, h = probe.width, probe.height
                if tag in SIDEWAYS:
                    w, h = h, w         # ландшафт міряється ПІСЛЯ повороту за міткою
                if w > h:
                    landscape += 1
                if tag in TURNED:
                    tags[p.name] = tag
        except Exception:
            pass        # битий кадр назве основний прохід, не передпрохід

    dst_dir.mkdir(parents=True, exist_ok=True)
    _claim_dir(dst_dir, src_dir, files, on_line=say,
               flips=any(v == 3 for v in tags.values()),
               sideways=any(v in SIDEWAYS for v in tags.values()))
    stale = sorted(q.name for q in frames_in(dst_dir) if q.stem not in stems)
    if stale:
        # Не видаляємо: тека з таким іменем могла лишитись від ІНШОЇ справи з
        # тим самим іменем теки, і зносити чуже мовчки — не наше рішення.
        raise FramesError(
            f"у {dst_dir} лежать кадри, яких немає у справі "
            f"({', '.join(stale[:5])}{' …' if len(stale) > 5 else ''}) — це "
            f"стиснута копія іншої теки з тим самим іменем. Приберіть її й "
            f"повторіть.")

    done = skipped = rotated = flipped = turned = 0
    src_bytes = dst_bytes = 0
    failed: list[str] = []
    lock = threading.Lock()

    def one(p: Path) -> None:
        """Один кадр. 🔴 Усе, що вирішує долю ПАКЕТА, лишилось у батька:
        захоплення теки, чужі кадри в цілі, збіг імен, приймач по числу кадрів
        і перевірка ландшафту. Тут — рівно робота над файлом."""
        nonlocal done, skipped, rotated, flipped, turned, src_bytes, dst_bytes
        out = dst_dir / (p.stem + ".jpg")
        if out.exists():
            with lock:
                skipped += 1
                dst_bytes += out.stat().st_size
            return
        # pid і потік в імені: два заходи однієї справи (інша модель, інше
        # письмо) стискають у ту саму теку, і спільний тимчасовий файл дав би
        # кадр, зшитий із двох половин. Вміст у них однаковий, тож хто з двох
        # перейменує останнім — байдуже. Потік в імені потрібен і всередині
        # одного заходу: кадри йдуть у кілька потоків.
        tmp = out.with_name(f"{out.name}.{os.getpid()}.{threading.get_ident()}.part")
        try:
            # 🔴 `with`, а не голий `open`: присвоєння результату `resize` губить
            # посилання на ВІДКРИТИЙ файл, не закриваючи його. На кількасот
            # кадрів дескриптори вичерпуються, і процес гине мовчки — без
            # винятку й без рядка в лозі (тека на 942 кадри падала на 700–870-му).
            with image.open(p) as opened:
                im = opened
                # 🔴 Мітка EXIF при збереженні губиться (копія йде без EXIF),
                # тож пікселі повертаються тут — інакше рушій прочитає кадр
                # догори ногами (сміття) чи боком (порожня сторінка) без жодної
                # помилки (`utils.exif`). 🔴 ДО повороту ландшафту: кадр на боці
                # за міткою після неї вже книжковий.
                tag = tags.get(p.name, 1)
                if tag in TURNED:
                    im = turn_by_tag(im, tag)
                    with lock:
                        if tag == 3:
                            flipped += 1
                        else:
                            turned += 1
                # 🔴 Поворот СТРОГО ПЕРЕД зменшенням: `target_h` міряє довгу
                # сторону аркуша, а на кадрі, покладеному на бік, довга сторона
                # — це ширина.
                if rotate_landscape and im.width > im.height:
                    im = im.transpose(image.ROTATE_270)   # 90° за годинниковою
                    with lock:
                        # Єдиний лічильник, що лишався поза локом; на восьми
                        # потоках він недорахував би повороти — а саме це число
                        # людина читає, щоб переконатись, що `--rotate-landscape`
                        # зробив те, про що вона просила.
                        rotated += 1
                if im.height > target_h:
                    w = round(im.width * target_h / im.height)
                    im = im.resize((w, target_h), image.LANCZOS)
                # Сірий: колір у скорописі не несе сигналу, а важить утричі більше.
                im = im.convert("L")
            im.save(tmp, "JPEG", quality=quality, optimize=True)
            im.close()
            tmp.replace(out)
            with lock:
                src_bytes += p.stat().st_size
                dst_bytes += out.stat().st_size
                done += 1
                if done % 100 == 0:
                    say(f"стиснуто {done} з {len(files)}")
        except Exception as exc:        # один битий кадр не валить пакет
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)
            with lock:
                if out.exists():
                    # Сусідній захід тієї самої справи встиг покласти цей кадр
                    # першим (на Windows заміна відкритого файла відмовляє).
                    skipped += 1
                else:
                    failed.append(f"{p.name}: {type(exc).__name__}")

    workers = default_jobs() if jobs <= 0 else max(1, int(jobs))
    if workers == 1:
        for p in files:
            one(p)
    else:
        # Потоки, а не процеси: Pillow відпускає GIL на зменшенні й записі, а
        # процеси на Windows стартують через spawn — тобто імпортують пакет
        # заново в кожному, і бібліотека перестала б бути придатною до виклику
        # звідки завгодно. Замір лишається в лозі заходу.
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(one, files))

    got = len(frames_in(dst_dir))
    if failed or got != len(files):
        # 🔴 Приймач — число кадрів у ЦІЛІ, а не лічильник у пам'яті.
        raise FramesError(
            f"стискання дало {got} кадрів із {len(files)}"
            + (f"; не вийшли: {'; '.join(failed[:5])}" if failed else "")
            + ". Читати неповну копію немає сенсу.")
    if rotate_landscape:
        left = []
        for q in frames_in(dst_dir):
            try:
                with image.open(q) as probe:
                    if probe.width > probe.height:
                        left.append(q.name)
            except Exception:
                pass
        if left:
            raise FramesError(
                f"після повороту в цілі лишилось {len(left)} ландшафтних кадрів: "
                f"{', '.join(left[:5])}{' …' if len(left) > 5 else ''}")
    return ShrinkResult(dst=dst_dir, total=len(files), done=done, skipped=skipped,
                        rotated=rotated, landscape=landscape,
                        src_bytes=src_bytes, dst_bytes=dst_bytes, flipped=flipped,
                        turned=turned)


# ── щільність письма ─────────────────────────────────────────────────────────
#: Менше стількох прочитаних сторінок — щільності не називаємо: медіана з
#: трьох аркушів описує ці три аркуші, а не книгу.
DENSITY_MIN_PAGES = 10


def lines_per_page(out_dir: Path | str, *, sample: int = 200) -> float | None:
    """Медіана рядків на сторінку з уже прочитаного. `None` — міряти нема з чого.

    Потрібна кошторису: темп читання рахується від щільності, і прогноз на
    типові 124 рядки промахується вдвічі на сповідному розписі. Перший захід
    її не знає, і це чесний стан; повторний (догін, перечитування після стелі
    бюджету) — знає з текстів, які вже лежать на диску.
    """
    d = Path(out_dir)
    if not d.is_dir():
        return None
    counts: list[int] = []
    for p in sorted(d.glob("*.txt")):
        if p.name.startswith("_"):
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        counts.append(sum(1 for ln in text.splitlines() if ln.strip()))
        if len(counts) >= sample:
            break
    if len(counts) < DENSITY_MIN_PAGES:
        return None
    return float(statistics.median(counts))


#: Менше стількох прочитаних сусідів по опису — щільності з них не називаємо.
DENSITY_MIN_NEIGHBOURS = 2


def series_of(case_key: str) -> tuple[str, str, str] | None:
    """`DARO/R-740/2/58` → `("DARO", "R-740", "2")`. Ключ без опису — `None`."""
    parts = (case_key or "").strip().split("/")
    if len(parts) != 4 or not all(parts):
        return None
    return parts[0].upper(), parts[1], parts[2]


def neighbour_lines_per_page(case_key: str, *, db_path: Path | None = None
                             ) -> tuple[float, int] | None:
    """Щільність НЕЧИТАНОЇ справи з прочитаних справ того самого опису.

    Повертає `(рядків на сторінку, скільки сусідів)`; `None` — сусідів менше
    `DENSITY_MIN_NEIGHBOURS` або реєстру немає. Береться медіана по справах їхніх
    СЕРЕДНІХ (рядки рушія / сторінки з реєстру справ, обидва з одного прогону) —
    те саме середнє, що дає вибірка. Жодного обходу файлів: лише реєстр.

    Заміряно 04.10.2026 на 125 справах, де є і вибірка, і сусіди: медіана
    розбіжності з вибіркою 8 %, заниження не глибше −26 %, але тонка справа
    іншого жанру в густому описі отримує щільність опису (+200…400 %). Тому
    сусіди — лише для партії: там гроші рахуються за максимумом по справах, і
    завищена нетипова справа його не піднімає.
    """
    import sqlite3

    from nyshporka.cases import db as CDB

    try:
        con = CDB._connect(db_path)
    except (FileNotFoundError, sqlite3.Error):
        return None
    try:
        row = con.execute("SELECT repo, fond, opys FROM cases WHERE key = ?",
                          (case_key,)).fetchone()
        series = ((str(row["repo"]).upper(), str(row["fond"]), str(row["opys"]))
                  if row is not None and row["opys"] else series_of(case_key))
        if series is None:
            return None
        rows = con.execute(
            "SELECT htr_lines_max AS l, htr_pages_max AS p FROM cases "
            "WHERE upper(repo) = ? AND fond = ? AND opys = ? AND key <> ? "
            "AND htr_pages_max >= ? AND htr_lines_max > 0",
            (*series, case_key, DENSITY_MIN_PAGES)).fetchall()
    except sqlite3.Error:
        return None
    finally:
        con.close()
    if len(rows) < DENSITY_MIN_NEIGHBOURS:
        return None
    return round(statistics.median(r["l"] / r["p"] for r in rows), 1), len(rows)


#: Скільки кадрів сегментувати, щоб оцінити щільність нечитаної справи.
#: Заміри 01.10.2026: ±4–7 % на рівномірних книгах, −30 % на збірній сповідці
#: (щільні блоки підряд) — проти припущених 60 рядків, що помилялись удвічі.
DENSITY_PROBE_SAMPLE = 40
#: Вибірка справи в ПАРТІЇ. Гроші партії рахуються за максимумом по справах,
#: а вибір машини — за типовою щільністю, тож точність окремої справи там
#: важить менше. Замір 05.10.2026 (ДАЖО 1-78, три книги): 20 кадрів дають
#: ±1…17 % від 40-кадрової оцінки за половину часу.
DENSITY_BATCH_SAMPLE = 20
#: Стеля часу гостя: на карті ~1 хв, на процесорі вибірка менша, але повільніша.
DENSITY_PROBE_TIMEOUT = 900
#: Скільки чекати, поки гість-сеанс завантажить рушій і модель.
DENSITY_READY_TIMEOUT = 300


def _probe_cache(frames: list[Path], d: Path) -> Path:
    import hashlib

    from nyshporka.core.workspace import workspace

    newest = max((f.stat().st_mtime for f in frames), default=0.0)
    key = hashlib.sha1(f"{d.resolve()}|{len(frames)}|{newest:.0f}".encode()).hexdigest()[:16]
    return workspace().derived / "cloud" / "density" / f"{key}.json"


def _guest() -> Path:
    return Path(__file__).resolve().parents[1] / "htr" / "density_probe.py"


class ProbeSession:
    """Гість вибірки, що живе на всю партію: імпорти й модель — один раз.

    🔴 Доти кожна справа партії піднімала свій процес: 7.6 с імпортів torch і
    kraken плюс 1.5 с моделі на кожну — на трьох справах ДАЖО 1-78 це 27 с
    одного й того самого (05.10.2026). Сеанс відповідає рядком JSON на запит;
    усе інше, що він друкує (kraken і torch балакучі), відкидається за `dir`.
    Збій сеансу — не збій заходу: справа лишається з припущеною щільністю.
    """

    def __init__(self) -> None:
        self._proc: Any = None
        self._lines: Any = None
        self._err: list[str] = []
        self.dead = ""

    def _start(self, py: Path, guest: Path, env: dict[str, str]) -> None:
        import queue
        import subprocess

        self._proc = subprocess.Popen(
            [str(py), str(guest), "--serve"], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            encoding="utf-8", errors="replace", env=env)
        self._lines = queue.Queue()

        def pump(stream: Any, sink: Any) -> None:
            for line in stream:
                sink(line)
            sink(None)

        err = self._err

        def keep_err(line: str | None) -> None:
            if line is not None:
                err.append(line)
                del err[:-20]

        threading.Thread(target=pump, args=(self._proc.stdout, self._lines.put),
                         daemon=True).start()
        threading.Thread(target=pump, args=(self._proc.stderr, keep_err),
                         daemon=True).start()

    def _answer(self, timeout: float, want: Any) -> dict[str, Any] | None:
        import json
        import queue

        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            try:
                line = self._lines.get(timeout=left)
            except queue.Empty:
                return None
            if line is None:
                return None
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                got = json.loads(line)
            except ValueError:
                continue
            if isinstance(got, dict) and want(got):
                return got

    def ask(self, py: Path, guest: Path, env: dict[str, str], d: Path,
            sample: int) -> dict[str, Any]:
        import json

        if self.dead:
            return {"ok": False, "why": self.dead}
        if self._proc is None:
            self._start(py, guest, env)
            ready = self._answer(DENSITY_READY_TIMEOUT, lambda g: "ready" in g)
            if not ready or not ready.get("ready"):
                why = (ready or {}).get("why") or "".join(self._err)[-200:] or \
                    "гість вибірки не відповів"
                self._fail(why)
                return {"ok": False, "why": self.dead}
        try:
            assert self._proc.stdin is not None
            self._proc.stdin.write(json.dumps({"dir": str(d), "sample": sample}) + "\n")
            self._proc.stdin.flush()
        except OSError as exc:
            self._fail(f"гість вибірки впав: {exc}")
            return {"ok": False, "why": self.dead}
        got = self._answer(DENSITY_PROBE_TIMEOUT, lambda g: g.get("dir") == str(d))
        if got is None:
            self._fail(f"гість вибірки мовчить понад {DENSITY_PROBE_TIMEOUT} с")
            return {"ok": False, "why": self.dead}
        return got

    def _fail(self, why: str) -> None:
        self.dead = why
        self.close()

    def close(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        with contextlib.suppress(OSError, ValueError):
            if proc.stdin is not None:
                proc.stdin.close()
        try:
            proc.wait(timeout=20)
        except Exception:
            with contextlib.suppress(OSError):
                proc.kill()


def lines_per_page_probe(frames_dir: Path | str, *, sample: int = DENSITY_PROBE_SAMPLE,
                         on_line: Any = None,
                         session: ProbeSession | None = None) -> float | None:
    """Рядків на сторінку НЕЧИТАНОЇ справи — з сегментації вибірки кадрів.

    `None` — оцінити нічим (немає середовища рушіїв, гість упав): кошторис
    тоді лишається на припущенні, як доти. Повертається СЕРЕДНЄ, а не медіана:
    час заходу — сума рядків, і на збірній сповідці (медіана 18, середнє 33)
    медіана занизила б його майже вдвічі. Результат кешується в похідних
    даних простору за текою, числом кадрів і часом найновішого — повторний
    `--dry-run` і справжній запуск не сегментують удруге. Кеш меншої вибірки
    (партійної) більшу не заміняє.

    `session` — гість, що живе на всю партію (`ProbeSession`); без нього —
    окремий процес на цей один замір.
    """
    import json
    import subprocess

    d = Path(frames_dir)
    if not d.is_dir():
        return None
    frames = [p for p in d.iterdir() if p.is_file()
              and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".tif", ".tiff")]
    if not frames:
        return None
    cache = _probe_cache(frames, d)
    with contextlib.suppress(OSError, ValueError):
        got = json.loads(cache.read_text(encoding="utf-8"))
        # Записи до 05.10.2026 поля `sample` не мають — усі вони з 40 кадрів.
        if got.get("ok") and got.get("lines_mean") and \
                int(got.get("sample") or DENSITY_PROBE_SAMPLE) >= sample:
            return float(got["lines_mean"])
    try:
        from nyshporka.htr.env import foreign_env, venv_python
        from nyshporka.setup.doctor import engine_venv

        py = venv_python(engine_venv())
    except Exception:
        return None
    if not py.exists():
        return None
    guest = _guest()
    if on_line:
        # ~1 с на кадр на GTX 1650 з потоками векторизації (05.10.2026).
        on_line(f"щільність невідома — сегментую {sample} кадрів вибірки "
                f"(~{sample} с на карті)")
    if session is not None:
        got = session.ask(py, guest, foreign_env(), d, sample)
        err = ""
    else:
        try:
            res = subprocess.run([str(py), str(guest), str(d), "--sample", str(sample)],
                                 capture_output=True, text=True, encoding="utf-8",
                                 errors="replace", timeout=DENSITY_PROBE_TIMEOUT,
                                 env=foreign_env())
        except (OSError, subprocess.TimeoutExpired):
            return None
        lines = (res.stdout or "").strip().splitlines()
        try:
            got = json.loads(lines[-1]) if lines else {}
        except ValueError:
            got = {}
        err = res.stderr or ""
    if not isinstance(got, dict) or not got.get("ok") or not got.get("lines_mean"):
        if on_line:
            why = got.get("why") if isinstance(got, dict) else ""
            on_line(f"⚠ вибірка не вдалась ({why or err[-200:]}) — "
                    f"щільність лишається припущеною")
        return None
    with contextlib.suppress(OSError):
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({**got, "sample": sample, "frames_dir": str(d)},
                                    ensure_ascii=False), encoding="utf-8")
    if on_line:
        on_line(f"вибірка {got['n']} кадрів: {got['lines_mean']:g} рядк/стор у середньому "
                f"(медіана {got['lines_median']:g}), {got.get('sec')} с на {got.get('device')}")
    return float(got["lines_mean"])
