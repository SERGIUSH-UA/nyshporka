"""🖋 Read-сторона HTR-прогонів — тексти справ, розпізнані Kraken'ом.

Пише їх раннер (`nyshporka.htr.runner`, окремий інтерпретатор рушіїв; запуск —
`nysh read`) у `reports/htr/<name>/`: `<stem>.txt` посторінково +
`_htr_meta.json` (модель, per-page орієнтація/conf).
Цей модуль лише читає — консоль (роутер htr) віддає тексти, картинки і fuzzy-пошук.

CER Kraken на скорописі XVIII-XIX ст. ~25-35%: «Franciszka Lubkowskiego» →
«Francisrha Lubhoustrio90». Тому пошук — не точний grep, а fuzzy по нормалізованих
токенах (нормалізація обох сторін: `translit.normalize_for_matching` + фолд
історичних літер і типових конфузій самого HTR). Точний патерн «genealog» реальну
«Gencaloqui» не ловить — перевірено на ф.792-1-55.

Гарди шляхів — за зразком `nyshporka.decode_hits` (справи лежать під data/raw,
сторінка = голе ім'я файлу, parent==base).
"""
from __future__ import annotations

import contextlib
import functools
import itertools
import json
import math
import os
import re
import time
from collections import OrderedDict
from collections.abc import Iterable, Iterator, Sequence
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from nyshporka.core import projects as P
from nyshporka.core.workspace import workspace
from nyshporka.records import names as NAMES
from nyshporka.search import rank as RANK
from nyshporka.utils.translit import normalize_archival


def case_base() -> Path:
    """Корінь, від якого лічаться відносні шляхи справ, — Майстерня."""
    return workspace().hub


def htr_root() -> Path:
    """Тека прогонів читання (`reports/htr`) — Майстерня."""
    return workspace().htr_reports

_TOKEN_RE = re.compile(r"[^\s.,;:()\[\]{}/\\|«»\"'’—–-]+")


@functools.lru_cache(maxsize=1 << 16)
def _norm(s: str) -> str:
    # спільна архівна нормалізація (translit.normalize_archival) — фолд
    # історичних літер + Kraken-плутанин живе тепер там. Кеш — бо розбір хітів
    # нормалізує ті самі слова сусідніх сторінок тисячі разів (замір 19.10.2026:
    # пів мільйона викликів на 40 справ).
    return normalize_archival(s)


def _case_roots() -> list[Path]:
    """Корені, з яких дозволено брати теки справ.

    Перший — завжди `data/raw` (канонічне місце). Далі — архівні корені поза
    репо: не весь архів підключений junction'ами в `data/raw`
    (`D:\\архів\\davio\\{f471_op4_d1,f635_op1_d11,f904_op24}`, `cdiak`,
    `_cdiak_rotm_myastk_flat` — ні), а заводити junction на кожну нову теку лише
    щоб поставити прогін — зайвий ручний крок.

    Перелік тепер веде `core.workspace`: env `MEGEN_CASE_ROOTS` перебиває маркер
    простору, маркер перебиває історичний дефолт `D:\\архів`, а неіснуючі
    корені відпадають — на іншій машині диска просто немає. Семантика та сама,
    змінилось лише те, звідки береться перелік: раніше він жив у цій функції й
    тому був невидимий для решти конвеєра.

    Це розширення зони гарда, тому корені задаються явним списком, а не
    «будь-який абсолютний шлях»: у в'ювері сторінок шлях приходить із запиту.
    """
    return workspace().case_roots()


#: Тимчасова тека орендованого боксу, яку хмарний раннер перевикористовує між
#: справами. На Windows вона й так не абсолютна (`/tmp/…` без диска) і відпадає
#: перевіркою існування; назвою — для машин, де такий шлях буває справжнім.
_REMOTE_SLOTS = ("/tmp/htrcase/",)

#: Абсолютний шлях Windows: `T:/…`, `E:\…`.
_WIN_DRIVE = re.compile(r"^[A-Za-z]:/")


def frames_dir_key(case_dir: str | Path | None) -> str:
    """Тека кадрів прогону як ознака «той самий набір кадрів» — або порожньо.

    🔴 Однаковий `case_dir` у мети двох прогонів доводить спільні кадри, лише
    коли це тека ЦІЄЇ машини. Хмарний раннер пише в мету тимчасову теку
    орендованого боксу (`/tmp/htrcase/pages_dl_11`) і перевикористовує її між
    справами: 28.09.2026 картка справи ДАХмО 315-1-10117 показала як «голоси
    тієї самої справи» опис ІР НБУВ і книгу костелу ф.685 — усі три читались
    у тому самому слоті. Такий шлях ідентичністю не є, і тут він дає «».

    🔴 Але не лише корені справ. Вимога «тека під `data/raw`» відрізала законні
    пари: зменшені копії для хмари (`derived/cloud/frames/…`) і теки стейджингу —
    59 тек на живому просторі, у яких Писар і Дяк читали ті самі кадри, а
    в'ювер перестав показувати другий голос. Тепер ознакою є і тека ЦІЄЇ
    машини поза коренями: шлях Windows з літерою диска (навіть прибраний —
    кадри, прочитані двома голосами, від прибирання не стають чужими) або
    абсолютна тека, що існує. Того, що теку могли перевикористати під іншу
    справу, стережеться `same_frames` звіркою ключів.
    """
    if not case_dir:
        return ""
    raw = str(case_dir).replace("\\", "/")
    if any(slot in raw.lower() for slot in _REMOTE_SLOTS):
        return ""
    p = under_raw(str(case_dir))
    if p is None:
        # 🔴 Шлях з літерою диска — тека Windows-машини, тобто цієї: хмарні бокси
        # на Linux. Існування не вимагається: стейджинг прибирають після
        # прогону, а кадри, які два голоси читали, від цього не стають чужими
        # (замір 28.09: вимога існування повертала 2 пари з 10).
        if not _WIN_DRIVE.match(raw):
            q = Path(str(case_dir))
            try:
                if not (q.is_absolute() and q.is_dir()):
                    return ""
            except OSError:
                return ""
        p = Path(os.path.abspath(Path(str(case_dir))))
    return str(p).replace("\\", "/").lower()


def _tail(case_dir: str | Path) -> str:
    """Останній сегмент шляху без регістру й кінцевих скісних."""
    return str(case_dir).replace("\\", "/").rstrip("/").rsplit("/", 1)[-1].lower()


def same_frames(a_dir: str | Path | None, a_canon: str,
                b_dir: str | Path | None, b_canon: str) -> bool:
    """Чи читали два прогони ті самі кадри: спільна тека кадрів і ключі справи,
    що не суперечать (`a_canon`/`b_canon` — `_canon_case_key` або порожньо).

    Тека доводить спільні кадри, ключ стереже від теки, перевикористаної під
    іншу справу (стейджинг). Порожній ключ з одного боку — не суперечність:
    прогін буває нічийним.

    ⚡ Спершу — ім'я теки. `frames_dir_key` повертає `abspath` теки, тож рівні
    ключі без рівного останнього сегмента неможливі, а сам ключ коштує
    `resolve()` по кожному кореню справ (junction на Windows). `scope_runs`
    звіряє прогін з УСІМ стором на кожен кроп: без цього гортач на 40 кропів
    стояв хвилини в `stat` (замір 21.10.2026).
    """
    if not a_dir or not b_dir or (
            _tail(a_dir) != _tail(b_dir)):
        return False
    fa = frames_dir_key(a_dir)
    if not fa or fa != frames_dir_key(b_dir):
        return False
    from nyshporka.core.casekey import compatible

    a, b = (a_canon or "").strip(), (b_canon or "").strip()
    return not (a and b and not compatible(a, b))


def under_raw(path: str | Path) -> Path | None:
    """Абсолютний шлях справи, якщо він під дозволеним коренем — інакше None.

    Корені: `data/raw` + архівні (див. `_case_roots`). Ім'я лишилось історичним —
    функція є гардом шляху в трьох місцях (enqueue прогону, читання сторінок
    в'ювером, `decode_hits`).

    🔴 Чому не `.resolve()`. Великі фонди лежать на T: і видні в репо через
    junction (`data/raw/dahmo_196/<spr>` → `D:\\архів\\dahmo_196_fs\\<spr>`,
    memory `disk-layout-t-drive-junctions`). `resolve()` розкриває junction, шлях
    стає `T:\\…`, і перевірка «під data/raw» падає — тобто весь ф.196 (35 справ,
    2289 сканів) неможливо було ні поставити в чергу HTR, ні показати у в'ювері:
    гард відкидав його як чужий. Виявлено 2026-07-30 при тесті enqueue.

    `os.path.abspath` нормалізує `..` (тобто traversal так само відсікається —
    `data/raw/../../etc` вийде за межі й отримає None), але junction не розкриває.
    Фолбек на `resolve()` лишається для випадку, коли симлінком є сам корінь.
    """
    p = Path(os.path.abspath(Path(path) if Path(path).is_absolute() else case_base() / path))
    for base in _case_roots():
        for cand, root in ((p, base), (p.resolve(), base.resolve())):
            try:
                cand.relative_to(root)
                return p
            except (ValueError, OSError):
                continue
    return None


def same_stem_frames(folder: Path, page: str) -> list[Path]:
    """Кадри теки з основою імені `page`, але з іншим розширенням (чи регістром).

    🔴 Стискання перед хмарою кладе кожен кадр як `<основа>.jpg`
    (`cloud.frames`), і прогін пише в мету саме це ім'я, а в теці справи лежить
    `IMG_8919.jpeg`. Доти такий кадр не знаходився зовсім: у відгуку порталу №52
    (20.12.2026) справа на 720 фото з телефона лишилась без жодного кропу.

    Перевіряються лише імена, які може мати кадр, а не вся тека: на справі з
    тисячами аркушів обхід на кожну сторінку коштував би дорожче за сам кроп.
    """
    from nyshporka.cases.walk import IMG_EXT

    stem = Path(page).stem
    found: list[Path] = []
    for ext in sorted(IMG_EXT):
        for suffix in (ext, ext.upper()):
            p = folder / f"{stem}{suffix}"
            # Диск без регістру віддає той самий файл під обома іменами.
            if p.is_file() and not any(os.path.samefile(p, q) for q in found):
                found.append(p)
    return found


def same_stem_frame(folder: Path, page: str) -> Path | None:
    """Єдиний кадр із тією самою основою; кілька — `None`: котрий із них читав
    рушій, за іменем не видно, а чужий аркуш гірший за жоден."""
    got = same_stem_frames(folder, page)
    return got[0] if len(got) == 1 else None


def lasting_case_dir(case_dir: str | Path, case_key: str = "",
                     names: Sequence[str] = ()) -> str:
    """Тека кадрів для мети прогону — та, що переживе прибирання.

    🔴 Мета запам'ятовує теку, з якої читали. Коли це тимчасовий стейджинг
    (scratchpad агента, `stage84/…/pages`), після прибирання поле веде в
    нікуди: 02.10.2026 таких мет 107, найсвіжіші — хмарні 74/84 ЦДІАК ф.2
    (23.09) і локальний ANRM 208-1183 (08.09). Тому тека поза сховищем справ
    (`under_raw`) підміняється текою справи з бібліотеки — але лише якщо в
    ній лежить КОЖЕН кадр `names`: стейджинг буває рендером PDF з іншими
    іменами, і тоді кроп брався б з чужого аркуша. Кращої немає — лишається
    дана.
    """
    given = str(case_dir or "")
    if not given or under_raw(given) is not None or not case_key:
        return given
    try:
        from nyshporka.cases.resolve import LibraryIndex
        from nyshporka.library import load_library

        idx = LibraryIndex(load_library())
        entry = idx.by_key.get(idx.canonical(case_key) or case_key) or {}
    except Exception:
        return given
    for rel in (entry.get("path"), entry.get("raw_path"),
                *(entry.get("extra_paths") or [])):
        d = under_raw(str(rel)) if rel else None
        if d is None or not d.is_dir():
            continue
        # кадри справи бувають і в самій теці, і в її `pages/`
        for cand in (d, d / "pages"):
            if cand.is_dir() and all((cand / n).is_file() or same_stem_frame(cand, n)
                                     for n in names):
                return str(cand).replace("\\", "/")
    return given


def relink_lasting(out_dir: Path, case_key: str = "") -> int:
    """Переписати в меті прогону (і його голосів) тимчасову теку на постійну.

    Стара тека лишається в `case_dir_was`. Повертає число переписаних мет.
    """
    from nyshporka.cloud.verify import META_NAME, voice_dirs
    from nyshporka.utils.atomic import CorruptFileError, read_json, write_json

    touched = 0
    for d in (Path(out_dir), *voice_dirs(Path(out_dir))):
        path = d / META_NAME
        try:
            meta = read_json(path, default=None)
        except CorruptFileError:
            continue
        if not isinstance(meta, dict):
            continue
        cur = str(meta.get("case_dir") or "")
        key = case_key or str(meta.get("case_key") or "")
        best = lasting_case_dir(cur, key, list(meta.get("pages") or {}))
        if best == cur:
            continue
        meta["case_dir_was"] = cur
        meta["case_dir"] = best
        meta["case_dir_note"] = "тимчасова тека прогону → тека справи з бібліотеки"
        write_json(path, meta)
        touched += 1
    return touched


def stamp_project(out_dir: Path, project: str | None = None) -> int:
    """Записати в мету прогону (і його голосів), з якого проєкту його замовили.

    Лише якщо позначки ще немає: дочитування чужого прогону не робить його своїм.
    `project=None` — проєкт поточного простору. Повертає число переписаних мет.
    """
    from nyshporka.cloud.verify import META_NAME, voice_dirs
    from nyshporka.core import projects as P
    from nyshporka.utils.atomic import CorruptFileError, read_json, write_json

    who = P.tag() if project is None else project
    touched = 0
    for d in (Path(out_dir), *voice_dirs(Path(out_dir))):
        path = d / META_NAME
        try:
            meta = read_json(path, default=None)
        except CorruptFileError:
            continue
        if not isinstance(meta, dict) or "project" in meta:
            continue
        meta["project"] = who
        write_json(path, meta)
        touched += 1
    return touched


# ── довідники ────────────────────────────────────────────────────────────────
_CASE_DIR_MEMO: dict[tuple[str, str], Path] = {}
_ROOT_RESOLVED: dict[str, Path] = {}


def _case_dir(name: str) -> Path | None:
    """Тека прогону за іменем — з гардом від traversal у `?name=`.

    ⚠ Розв'язаний шлях запам'ятовується: `resolve()` на NTFS коштує ~0.4 мс,
    а штамп свіжості кличе його по кілька разів на кожен із 1300 прогонів —
    4.9 с із 11 у корпусному пошуку з кешу (замір 08.09). Наявність теки
    перевіряється щоразу, лише розв'язання не повторюється.
    """
    # 🔴 `:` — теж межа: `T:/root / "C:x"` дає шлях на іншому диску.
    if not name or "/" in name or "\\" in name or ":" in name or name.startswith("."):
        return None
    key = (str(htr_root()), name)
    d = _CASE_DIR_MEMO.get(key)
    if d is not None:
        if d.is_dir():
            return d
        _CASE_DIR_MEMO.pop(key, None)
    # 🔴 Розв'язується лише КОРІНЬ, один раз, а не кожен прогін: ім'я вище вже
    # не має ні роздільників, ні диска, ні `..`, тож вийти з кореня воно не
    # може. `resolve()` на кожне з 12 803 імен коштував 8.4 с холодного
    # «Огляду» (замір 17.10.2026).
    root = _ROOT_RESOLVED.get(str(htr_root()))
    if root is None:
        root = _ROOT_RESOLVED[str(htr_root())] = htr_root().resolve()
    d = root / name
    if not d.is_dir():
        return None
    _CASE_DIR_MEMO[key] = d
    return d


_META_MEMO: dict[str, tuple[str, dict[str, Any]]] = {}
_META_MEMO_CAP = 256


def load_meta(name: str) -> dict[str, Any] | None:
    """Мета прогону; повторне читання тієї самої мети — з пам'яті процесу.

    ⚠ Ключ пам'яті — mtime і розмір файлу, тобто дописана мета перечитується.
    Мета справи на тисячу сторінок важить мегабайт, а контекст до 2400 хітів
    читав її по разу на хіт (перевірка живим пошуком 08.09).
    """
    d = _case_dir(name)
    if d is None:
        return None
    path = d / "_htr_meta.json"
    try:
        st = path.stat()
    except OSError:
        return None
    stamp = f"{st.st_mtime_ns:x}-{st.st_size:x}"
    hit = _META_MEMO.get(name)
    if hit and hit[0] == stamp:
        return dict(hit[1])
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(meta, dict):
        return None
    if len(_META_MEMO) >= _META_MEMO_CAP:
        _META_MEMO.clear()
    _META_MEMO[name] = (stamp, meta)
    return dict(meta)


#: Розширення моделі → рушій (дзеркало `htr/runner._ENGINE_BY_SUFFIX`;
#: продубльовано, бо раннер живе в іншому venv і імпортувати його не можна).
#: `.safetensors` — PP-OCRv6 (Дяк-Літописець, Скриба PPv3), читає kraken.
_ENGINE_BY_SUFFIX = {".mlmodel": "kraken", ".safetensors": "kraken", ".pt": "parseq",
                     ".ckpt": "parseq", ".pth": "parseq"}


def model_names(meta: dict[str, Any]) -> list[str]:
    """Імена моделей прогону.

    🔴 Прогін двома голосами записує обидві моделі одним полем через «+»
    (`pysar_cyr_v17.pt+diak_v4`), і це не рідкість, а рекомендований спосіб
    читати кириличну справу. Розбирати таке поле як одне ім'я означає не
    впізнати жодної з двох: розширення в нього виходить `.pt+diak_v4`, глоб
    маніфесту не збігається, і прогін лишається «без рушія» — тобто без
    бейджа, без покриття письма й без другого голосу в гортачі.
    """
    return [p.strip() for p in str(meta.get("model") or "").split("+") if p.strip()]


def engine_of_model(name: str) -> Any:
    """Модель → рушій маніфесту, або порожньо.

    Два кроки, і другий обов'язковий. Глоб маніфесту вимагає розширення
    (`diak_*.mlmodel`), а другий голос у складеному імені записаний без нього
    (`diak_v4`). Тому далі пробуємо префікс — ту саму ознаку, якою письмо
    визначають усюди: `.mlmodel` буває двох письм, і каже про них саме префікс.
    """
    from nyshporka.htr import manifest as M

    name = Path(str(name or "")).name
    if not name:
        return None
    try:
        man = M.active()
    except Exception:
        return None
    got = man.engine_for_model(name)
    if got is not None:
        return got
    low = name.lower()
    for e in man.engines:
        if low.startswith(e.id.lower() + "_"):
            return e
    return None


def run_engine(meta: dict[str, Any]) -> str:
    """Рушій прогону. Мети до 2026-07-30 поля `engine` не мають — вгадуємо з
    розширення імені моделі; воно є в кожній меті, включно з прогонами старого
    `pysar_lines_infer.py`."""
    engine = (meta.get("engine") or "").strip()
    if engine:
        return engine
    names = model_names(meta)
    model = names[0] if names else ""
    # CHURRO-прогони (VLM, `scripts/churro_*`) пишуть у `model` назву HF-репо без
    # розширення — без цієї гілки вони лишались би «без рушія», і гард змішування
    # не захищав би їхні теки
    if "churro" in model.lower():
        return "churro"
    kind = _ENGINE_BY_SUFFIX.get(Path(model).suffix.lower(), "")
    if kind:
        return kind
    # Складене ім'я другого голосу розширення не має — питаємо маніфест.
    eng = engine_of_model(model)
    return eng.kind if eng is not None else ""


def run_engine_id(meta: dict[str, Any]) -> str:
    """Прогін → ідентичність моделі (`pysar` · `diak` · `skryba`), не вид рушія.

    🔴 Два різні поняття, і плутати їх не можна. `run_engine()` віддає вид
    (`kraken` · `parseq`): він каже, яким кодом рахувалось, і саме цим гард
    боронить теки від змішування. Але одного виду замало для показу: `kraken`
    буває двох письм — латинський Скриба й кириличний Дяк, — і бейдж, зроблений
    з виду, назвав би їх однаково рівно там, де різниця вирішує.

    ⚠ Ця розбіжність уже коштувала мовчазної вади: розбір знахідок малював
    бейдж із поля `engine`, тобто з виду, а таблиця бейджів ключована
    ідентичністю — збігу не було ніколи, `<use>` на неіснуючий символ не
    помиляється, і бейдж просто не з'являвся. Порожньо там, де мала стояти
    ознака «хто це прочитав».

    Порожньо тут — законна відповідь: модель поза маніфестом (чужий файн-тюн,
    CHURRO) ідентичності не має, і вигадувати її не можна.
    """
    ids = run_engine_ids(meta)
    return ids[0] if ids else ""


def shared_of(meta: dict[str, Any]) -> str:
    """Хто поділився цим прогоном; порожньо — свій.

    🔴 Позначка без імені лишається позначкою: `?` означає «чуже, автор не
    назвався», і це НЕ те саме, що своє. Різниця тут вирішальна — своїм декодом
    відповідає той, хто шукає, а чужим не відповідає ніхто.
    """
    mark = meta.get("shared")
    if not isinstance(mark, dict):
        return ""
    return str(mark.get("from") or "").strip() or "?"


def _shared_shifra(meta: dict[str, Any]) -> str:
    """Шифра з паспорта прийнятого пакета; порожньо — свій прогін."""
    mark = meta.get("shared")
    return str(mark.get("shifra") or "").strip() if isinstance(mark, dict) else ""


def run_engine_ids(meta: dict[str, Any]) -> list[str]:
    """всі рушії прогону: другий голос пише обидві моделі одним полем.

    🔴 Саме тому список, а не рядок. Прогін «Писар + Дяк» покриває письмо
    двома рушіями, і звівши його до одного, покриття справи виглядало б
    наполовину зробленим — тобто екран радив би прогнати те, що вже прогнали.
    """
    out: list[str] = []
    for name in model_names(meta):
        eng = engine_of_model(name)
        if eng is not None and eng.id not in out:
            out.append(eng.id)
    return out


#: 🪤 фантомні рядки — скільки символів на рядок мусить лишитись, щоб сторінка
#: не вважалась підозрілою. Частка від медіани самої справи, а не абсолютне
#: число: почерк і формуляр у кожній книзі свої (медіана 25.6 симв/рядок на
#: ДАВіО 474-1-174, 7.4 на ф.726-1-7, 43.9 на ф.792-1-5).
PHANTOM_FRAC = 0.30
#: Нижче цього рядків сторінку не судимо: коротка сторінка — це нормально
#: (титулка, роздільний аркуш). Фантом упізнається саме поєднанням багато
#: рядків + мало чорнила. Замір на 474-1-174: кадр 00001 (титулка, 15 рядків /
#: 101 символ) відсікається цією умовою і хибнопозитивом не стає.
PHANTOM_MIN_LINES = 25
#: Другий бік умови — причина. Фантоми родяться там, де сегментація прийняла за
#: рядки не чорнило: просвічування зі звороту на тонкому папері, водяний знак,
#: вотермарк оцифрувальника. Такі сторінки або мають низький контраст, або їх
#: підняв `--enhance auto` (він і підсилює просвічене до рівня сигналу).
PHANTOM_CONTRAST = 40.0


def phantom_pages(name: str, frac: float = PHANTOM_FRAC,
                  min_lines: int = PHANTOM_MIN_LINES,
                  contrast_max: float = PHANTOM_CONTRAST) -> dict[str, Any]:
    """🪤 Сторінки, де кількість рядків не підкріплена чорнилом.

    Навіщо. Сегментація рахує рядки за скелетом темних смуг, а не за текстом,
    тож на аркуші з просвічуванням зі звороту вона чесно віддає 75-117 «рядків»
    там, де чорнилом написано два. Розпізнавач їх слухняно декодує — виходить
    осмислена на вигляд каша, і вона потрапляє в той самий індекс, що й справжній
    текст. Далі фаззі-пошук знаходить у ній прізвище: на ДАВіО 474-1-174 кадр
    00176 дав `htr_clan_scan` найсильніший хіт роду за всю справу («Долщикъ
    Василія», root 90.9) — на аркуші, де в чорнилі є лише «Копію настоящаго
    вводнаго листа получилъ…» і латинський підпис. Такий хіт нічим не
    відрізняється від справжнього, поки не подивишся на скан.

    🔴 Це не «сторінка-сміття». На тому самому детекторі спрацьовує роздільний
    аркуш метричної книги костелу (685-1-410 кадр 0245: «Мястковской церкви за
    септембрь 1800 года… О умершихъ» — три рядки великого письма поверх
    водяного знака-дерева і вотермарку сайту, 50 рядків / 93 символи). Текст
    там цінний, зайві лише рядки. Тому викликач має позначати хіти звідси як
    такі, що потребують ока, а не мовчки викидати сторінку.

    Ознака рахується з мети прогону, без зображень: `lines`, `chars`,
    `contrast`, `enhanced`. Три умови разом (кожна поодинці шумить):
      1. `lines >= min_lines` — інакше це просто коротка сторінка;
      2. `chars/lines < frac × медіани справи` — рядки є, чорнила нема;
      3. контраст нижчий за `contrast_max` або сторінку піднімав `--enhance`
         — тобто відома причина, чому сегментація побачила зайве.

    Замір по 79 наявних прогонах: спрацьовує на 13, максимум 15% сторінок
    (468-1-495, 20 сторінок) і 10.6% (костел 685-1-410), на великих справах —
    частки відсотка (474-1-174: 6 з 364; ф.792-1-16: 1 з 3275). Тобто фільтр
    консервативний і щільні формуляри не чистить.

    ⚠ `has_contrast` < 1.0 означає, що частина мети старіша за поле `contrast`
    (з'явилось разом із `--enhance auto`); для тих сторінок працює лише гілка
    `enhanced`, і детектор мовчки слабшає. Друкувати це число, а не ховати.

    Повертає `{"pages": {скан: {...}}, "median_cpl": …, "n_pages": …,
    "has_contrast": …, "params": {...}}`; `pages` порожній, якщо мети немає.
    """
    empty = {"pages": {}, "median_cpl": 0.0, "n_pages": 0, "has_contrast": 0.0,
             "params": {"frac": frac, "min_lines": min_lines,
                        "contrast_max": contrast_max}}
    meta = load_meta(name)
    if not meta:
        return empty
    pm = meta.get("pages")
    if not isinstance(pm, dict) or not pm:
        return empty
    rows = []
    for scan, v in pm.items():
        if not isinstance(v, dict):
            continue
        lines = v.get("lines") or 0
        if lines <= 0:
            continue
        rows.append((scan, lines, v.get("chars") or 0, v.get("contrast"),
                     v.get("enhanced")))
    if not rows:
        return empty
    cpl = sorted(c / ln for _, ln, c, _, _ in rows)
    mid = len(cpl) // 2
    median = cpl[mid] if len(cpl) % 2 else (cpl[mid - 1] + cpl[mid]) / 2
    out: dict[str, dict[str, Any]] = {}
    for scan, lines, chars, contrast, enhanced in rows:
        ratio = chars / lines
        if lines < min_lines or ratio >= median * frac:
            continue
        faint = contrast is not None and contrast < contrast_max
        if not (faint or enhanced):
            continue
        why = "вицвіла" if faint else "піднято контраст"
        out[scan] = {"lines": lines, "chars": chars, "cpl": round(ratio, 1),
                     "contrast": contrast, "enhanced": enhanced,
                     "why": f"{lines} рядків на {chars} симв. "
                            f"({ratio:.1f}/рядок проти {median:.1f} по справі), {why}"}
    return {"pages": out, "median_cpl": round(median, 1), "n_pages": len(rows),
            "has_contrast": round(sum(1 for r in rows if r[3] is not None) / len(rows), 2),
            "params": {"frac": frac, "min_lines": min_lines,
                       "contrast_max": contrast_max}}


def _sec_median(meta: dict[str, Any]) -> float | None:
    """Медіана секунд на сторінку в цьому прогоні, або порожньо.

    🔴 Порожньо, а не нуль. Нуль читався б як «читає миттєво» й дав би оцінку
    «≈0 хв» на справу в три тисячі аркушів; відсутнє число чесно каже, що
    міряти нема на чому — і тоді на екрані стоїть кількість кадрів замість
    вигаданого часу.

    ⚠ Беремо саме медіану: перші сторінки прогону несуть розігрів моделі, а
    порожні звороти — частки секунди, тож середнє хибне в обидва боки.
    """
    secs = sorted(float(p["sec"]) for p in (meta.get("pages") or {}).values()
                  if isinstance(p, dict) and isinstance(p.get("sec"), (int, float))
                  and p["sec"] > 0)
    if not secs:
        return None
    mid = len(secs) // 2
    return round(secs[mid] if len(secs) % 2 else (secs[mid - 1] + secs[mid]) / 2, 2)


#: Останній зібраний перелік прогонів і штамп, за якого його зібрали.
#: 🔴 Не заради швидкодії заради швидкодії: на просторі з 1125 прогонами
#: перелік коштує 8.2 с — стільки читаються 1125 файлів мети плюс опис справи
#: на кожен. Екран прогонів на таких паузах перестає бути переліком і стає
#: очікуванням, а гортати його доводиться постійно.
#: (штамп, живий перелік, сирі рядки усіх прогонів).
_RUNS_CACHE: tuple[Any, ...] | None = None


def _runs_stamp() -> tuple[int, int, int, str]:
    """Скільки тек прогонів, коли найсвіжіша торкалась, найсвіжіша мета, бібліотека.

    ⚠ Штамп, а не час життя: перелік мусить оновитись одразу після прогону, і
    кеш «на десять секунд» показував би щойно завершену роботу як відсутню.
    Один обхід тек коштує міллісекунди проти восьми секунд читання мет.

    🔴 Мета окремо від теки: правка `_htr_meta.json` на місці mtime теки на
    NTFS не міняє, і довгоживучий процес (в'ювер, MCP) не бачив її до
    перезапуску (рецензія 08.09, третій раунд). Бібліотека — бо шифра й кадри
    в рядку переліку беруться з неї.
    """
    return _scan()[0]


def _scan() -> tuple[tuple[int, int, int, str], list[tuple[str, os.stat_result]]]:
    """Один обхід кореня прогонів: штамп переліку й `stat` мети кожного прогону.

    ⚡ Доти штамп (`_runs_stamp`) і перелік мет (`_meta_stats`) обходили ~16 тис.
    тек кожен сам — 33 тис. `stat` і 0,75 с на кожен перелік прогонів, навіть
    коли кеш влучав (замір 23.10.2026). У межах одного запиту (`read_scope`)
    обхід — один на всіх.
    """
    from nyshporka.core.scope import once

    return once("htr.scan", _scan_reused)


#: Скільки секунд довгоживучий процес бере той самий обхід кореня прогонів
#: (`reuse_scan`); 0 — щоразу свіжий.
_SCAN_REUSE = 0.0
_SCAN_LAST: tuple[float, tuple[tuple[int, int, int, str], list[tuple[str, os.stat_result]]]] | None = None


def reuse_scan(seconds: float) -> None:
    """Дозволити процесу брати той самий обхід кореня прогонів `seconds` секунд.

    ⚡ Для воркера пачки (`share push`): кожна справа — окрема операція, і
    кожна платила за свіжий обхід ~16 тис. тек і стільки ж мет (~1 с, 32 тис.
    `stat`), хоч перелік справ пачки вирішено ще до її початку. Вікно коротке:
    прогін, що з'явився посеред пачки, підхопить наступне вікно.
    ⚠ Лише для процесів, що прогонів не пишуть.
    """
    global _SCAN_REUSE, _SCAN_LAST
    _SCAN_REUSE = max(0.0, float(seconds))
    _SCAN_LAST = None


def _scan_reused() -> tuple[tuple[int, int, int, str], list[tuple[str, os.stat_result]]]:
    global _SCAN_LAST
    if _SCAN_REUSE <= 0:
        return _scan_now()
    now = time.monotonic()
    if _SCAN_LAST is not None and now - _SCAN_LAST[0] < _SCAN_REUSE:
        return _SCAN_LAST[1]
    got = _scan_now()
    _SCAN_LAST = (now, got)
    return got


def _scan_now() -> tuple[tuple[int, int, int, str], list[tuple[str, os.stat_result]]]:
    root = htr_root()
    if not root.is_dir():
        return (0, 0, 0, ""), []
    n = 0
    newest = 0
    newest_meta = 0
    metas: list[tuple[str, os.stat_result]] = []
    with os.scandir(root) as it:
        for e in it:
            if not e.is_dir():
                continue
            n += 1
            try:
                newest = max(newest, e.stat().st_mtime_ns)
                ms = os.stat(os.path.join(e.path, "_htr_meta.json"))
            except OSError:
                continue
            newest_meta = max(newest_meta, ms.st_mtime_ns)
            metas.append((e.name, ms))
    # Порядок — як у `sorted(Path)`, що на Windows порівнює без регістру: від
    # нього залежить порядок прогонів з однаковим `updated` у видачі.
    metas.sort(key=lambda x: os.path.normcase(x[0]))
    # Бібліотека й реєстр колізій опису: від них залежать шифра й канонічний
    # ключ рядка (`case_canon`), який кеш тримає на диску. Епоха власників
    # кадрів (`cases.owners`) — від неї залежить, які прогони плівок живі.
    return (n, newest, newest_meta, "|".join(_canon_stamp()) + "|" + _owners_sig()), metas


def _owners_sig() -> str:
    try:
        from nyshporka.cases import owners as OW

        return OW.sig()
    except Exception:
        return ""


def raw_stamp(stamp: tuple[int, int, int, str],
              metas: Sequence[tuple[str, os.stat_result]]) -> tuple[Any, ...]:
    """Ключ сирих рядків: штамп переліку без епохи власників і відбиток імен.

    Імена — бо перейменування прогону (`htr rename`) не міняє ні числа тек,
    ні часу жодної мети; доти його ловила лише нова епоха в штампі."""
    import zlib

    names = zlib.crc32("\n".join(n for n, _ms in metas).encode("utf-8"))
    return (stamp[0], stamp[1], stamp[2], _lib_part(stamp[3]), names)


def _lib_part(stamp3: str) -> str:
    """Штамп бібліотеки з `stamp[3]` — без епохи власників: та на рядок не впливає."""
    head, sep, _tail = str(stamp3).rpartition("|o")
    return head if sep else str(stamp3)


def _library_stamp() -> str:
    from nyshporka.core.scope import once
    return once("htr.library_stamp", _library_stamp_now)


def _library_stamp_now() -> str:
    try:
        from nyshporka.library import library_path

        st = library_path().stat()
        return f"{st.st_mtime_ns:x}-{st.st_size:x}"
    except Exception:
        return ""


#: Знімок переліку прогонів на один запит — див. `one_listing`.
_LISTING: ContextVar[list[dict[str, Any]] | None] = ContextVar("htr_listing", default=None)
#: Ключ справи → прогони, на той самий знімок — див. `_rows_of_key`.
_KEYMAP: ContextVar[dict[str, Any] | None] = ContextVar("htr_keymap", default=None)


@contextlib.contextmanager
def one_listing() -> Iterator[None]:
    """Один перелік прогонів на весь запит.

    🔴 Кеш `list_cases()` чесний, але сам штамп — це обхід кореня прогонів:
    близько секунди на великому просторі. Пошук по корпусу питав перелік 34
    рази (вікна контексту, другий голос, знаменник) — 33 с із 105 (замір
    07.10.2026). Один запит — один момент диска: частини однієї відповіді й не
    мають бачити різних станів прогонів.

    ⚠ Лише для читання. Те, що саме пише прогони, сюди не заходить: між його
    кроками перелік справді змінюється, і знімок збрехав би саме там.
    """
    if _LISTING.get() is not None:
        yield
        return
    tok = _LISTING.set(list_cases())
    ktok = _KEYMAP.set({})
    try:
        yield
    finally:
        _KEYMAP.reset(ktok)
        _LISTING.reset(tok)


def _bound_of_listing() -> dict[str, str | None]:
    """Прив'язки прогонів — одне читання на знімок, як і сам перелік."""
    snap = _KEYMAP.get()
    if snap is None:
        return _bound_runs()
    bound: dict[str, str | None] | None = snap.get("bound")
    if bound is None:
        bound = snap["bound"] = _bound_runs()
    return bound


def _rows_of_key(rows: list[dict[str, Any]], bound: dict[str, str | None],
                 key: str) -> list[dict[str, Any]]:
    """Прогони справи `key` з переліку `rows`.

    🔴 Пошук по серії кличе область кожної справи окремо, і кожна перебирала
    весь перелік прогонів простору: на 20 справах ф.224 — 844 тис. викликів
    `run_key`, 7 с із 29 (замір 19.10.2026), на фонді з 1900 справ — хвилини.
    У межах знімка (`one_listing`) мапа будується один раз.
    """
    snap = _KEYMAP.get()
    if snap is None:
        return [r for r in rows if run_key(r, bound) == key]
    if "rows" not in snap:
        snap["rows"] = rows
    elif snap["rows"] is not rows:
        return [r for r in rows if run_key(r, bound) == key]
    by_key = snap.get("map")
    if by_key is None:
        by_key = {}
        for r in rows:
            by_key.setdefault(run_key(r, bound), []).append(r)
        snap["map"] = by_key
    return list(by_key.get(key, ()))


#: Стан прогону для людини: дочитано · читається зараз · не дочитано.
RUN_DONE, RUN_READING, RUN_STOPPED = "done", "reading", "stopped"


def mark_run_states(rows: list[dict[str, Any]]) -> None:
    """Поставити кожному прогону стан (`state`) — один раз на перелік.

    🔴 Доти екрани знали лише «дочитано чи ні», і недочитаний прогін скрізь
    звучав як «◐ триває» — зокрема той, що його спинили годину тому
    (холодний прохід 07.10.2026: «Останні прогони» на «Огляді» без позначки
    «спинено»). «Читається» тепер — лише коли прогін є в реєстрі живих
    читань (`htr.runs`): той бачить і консоль, і термінал, і чергу справ.

    ⚠ «Спинили» від «обірвалось» дані не відрізняють — обидва лишають
    недочитаний прогін без живого процесу. Тому стан один, `stopped`, а
    екран каже «не дочитано» й радить «Дочитати».
    """
    from nyshporka.htr import runs as LIVE

    live: set[str] = set()
    live_dirs: set[str] = set()
    with contextlib.suppress(Exception):
        for lv in LIVE.alive():
            # 🔴 Повний шлях, коли рядок реєстру його несе: ім'я теки однакове
            # у справ різних архівів, і «читається» світилось би на обох.
            # getattr: один рядок без поля не має гасити весь перелік живих
            # (виняток тут глушиться разом із рештою реєстру)
            if getattr(lv, "case_dir", None):
                live_dirs.add(LIVE.case_id(lv.case_dir))
            elif lv.case:
                live.add(lv.case)
    for r in rows:
        n = int(r.get("frames") or 0)
        done = bool(r.get("done")) or (n > 0 and int(r.get("pages_done") or 0) >= n)
        if done:
            r["state"] = RUN_DONE
            continue
        cdir = str(r.get("case_dir") or "")
        reading = bool(cdir) and (Path(cdir).name in live
                                  or (bool(live_dirs) and LIVE.case_id(cdir) in live_dirs))
        r["state"] = RUN_READING if reading else RUN_STOPPED


def list_cases(*, all_runs: bool = False) -> list[dict[str, Any]]:
    """Прогони з reports/htr/* — для списку в'ювера. Назва справи — з бібліотеки.

    Типово — ЖИВІ прогони: прогін плівки, чиї сторінки всі забрали справи, сюди
    не потрапляє, а частково живий іде рядком `plivka` зі сторінками, що
    лишились за плівкою (`cases.owners`). `all_runs=True` — усі прогони диска,
    як вони є: для питань «чи цю теку вже читали», а не для пошуку й віддачі.
    """
    from nyshporka.archives import pack as _PK
    from nyshporka.core.scope import read_scope

    # Один пак на весь перелік: див. `archives.pack.pinned`. Рамка — один момент
    # диска на весь прохід: без неї кожен рядок питав у файлової системи, чи не
    # змінилась бібліотека (57 тис. рядків × 2 `stat`), а корінь прогонів
    # обходився двічі.
    with _PK.pinned(), read_scope():
        if all_runs:
            return _all_view()
        return _list_cases()


def raw_rows() -> list[dict[str, Any]]:
    """Сирі рядки всіх прогонів (з кешу за штампом мети), без поділу на живе.

    Для `cases.owners`: йому треба знати, хто яку теку читав, і він не може
    питати перелік, який сам і фільтрує."""
    from nyshporka.archives import pack as _PK
    from nyshporka.core.scope import read_scope

    with _PK.pinned(), read_scope():
        return _raw_rows()


def _all_view() -> list[dict[str, Any]]:
    raw = _raw_rows()
    out = [dict(r) for r in raw]
    _mark_film(out, all_runs=True)
    return out


def _list_cases() -> list[dict[str, Any]]:
    global _RUNS_CACHE

    snap = _LISTING.get()
    if snap is not None:
        return snap
    stamp, _metas = _scan()
    if _RUNS_CACHE is not None and _RUNS_CACHE[0] == stamp and _RUNS_CACHE[1] is not None:
        live: list[dict[str, Any]] = _RUNS_CACHE[1]
        return live
    raw = _raw_rows()
    out = [dict(r) for r in raw if not r.get("superseded")]
    out = _mark_film(out, all_runs=False)
    _RUNS_CACHE = (stamp, out, raw, raw_stamp(stamp, _metas))
    return out


def _mark_film(rows: list[dict[str, Any]], *, all_runs: bool) -> list[dict[str, Any]]:
    """Рядки прогонів плівок — живими сторінками (`cases.owners`), на місці.

    Повністю схований прогін у живий перелік не йде; частково живий — рядком
    `plivka` з `pages_live` (= `pages_done`) і `pages_all`. 🔴 Помилка обліку
    власників — перелік як без нього: дубль видно, сховане — ні.
    """
    try:
        from nyshporka.cases import owners as OW

        stamps = {name: f"{ms.st_mtime_ns:x}-{ms.st_size:x}" for name, ms in _scan()[1]}
        hid = OW.hidden_bulk([str(r.get("name") or "") for r in rows], stamps)
        repl = OW.replaced_bulk([str(r.get("name") or "") for r in rows], stamps)
        film = OW.film_names()
    except Exception:
        return rows
    out: list[dict[str, Any]] = []
    for r in rows:
        h = hid.get(str(r.get("name") or ""))
        if h is None:
            out.append(r)
            continue
        total = int(r.get("pages_done") or 0)
        live = max(0, total - len(h))
        if r.get("name") in film:
            # Зведена справа (частина, яку забрала склейка) лишається справою:
            # під своїм ключем іде рештою сторінок; `plivka` — лише плівка.
            r["plivka"] = True
        r["pages_all"] = total
        r["pages_live"] = live
        r["pages_done"] = live
        # крок Б: сховане таблицею `align` заміняє жива сторінка під тим самим
        # ключем — для знаменника справи ці сторінки прочесано (`unique_pages`)
        if repl.get(str(r.get("name") or "")):
            r["pages_cover"] = live + repl[str(r.get("name") or "")]
        if live <= 0 and not all_runs:
            continue
        out.append(r)
    return out


def _raw_rows() -> list[dict[str, Any]]:
    global _RUNS_CACHE

    stamp, metas = _scan()
    from nyshporka.core.dovha import Dovha

    # Сирі рядки від епохи власників не залежать: нова епоха (розкладка в
    # пачці) не перечитує кеш рядків з диска — лише живий перелік поверх них.
    key = raw_stamp(stamp, metas)
    if _RUNS_CACHE is not None and len(_RUNS_CACHE) > 3 and _RUNS_CACHE[3] == key:
        got: list[dict[str, Any]] | None = (_RUNS_CACHE[2] if len(_RUNS_CACHE) > 2
                                             else _RUNS_CACHE[1])
        if got is not None:
            return got
    # 🔴 Кеш на диску ПО ПРОГОНАХ, за штампом мети кожного (mtime+розмір —
    # той самий, що в `decode.stamp_of`). Читання 1300 мет коштує 3 с у КОЖНІЙ
    # команді нового процесу; кеш за mtime кореня зривався щоразу, коли хоч
    # один прогін живий, а правку мети на місці не бачив узагалі (рецензія
    # 08.09). Тепер перечитуються лише прогони, чия мета змінилась.
    lib = _lib_part(stamp[3])
    entries = _runs_cache_read(lib)
    changed = False
    out: list[dict[str, Any]] = []
    if not htr_root().is_dir():
        return out
    try:
        from nyshporka.library import describe_case as _describe
    except Exception:  # бібліотека не критична для списку
        def _describe(_p: str) -> dict[str, Any] | None:  # type: ignore[misc]
            return None
    # ⚡ Опис — раз на теку, а не на прогін: голоси справи читають ту саму теку
    # (57 тис. прогонів — 22 тис. тек), а розбір шляху коштує найбільше з усього
    # проходу. Живе лише цей прохід: далі бібліотека може змінитись.
    opysy: dict[str, dict[str, Any] | None] = {}

    def describe_case(p: str) -> dict[str, Any] | None:
        if p not in opysy:
            opysy[p] = _describe(p)
        return opysy[p]

    seen: set[str] = set()
    # Мети тисяч щойно забраних прогонів читаються хвилинами — зроблене пишеться
    # частинами: рядок кешу дійсний сам собою, за штампом своєї мети.
    khid = Dovha("читаю перелік прогонів", len(metas),
                 None if CACHE_WRITE_OFF.get()
                 else lambda: _runs_cache_write(entries, lib) if changed else None)
    for name, ms in metas:
        if seen:
            khid.krok()
        seen.add(name)
        mstamp = f"{ms.st_mtime_ns:x}-{ms.st_size:x}"
        hit = entries.get(name)
        # Заглушка старої версії (`{"name", "superseded"}` без `case_dir`) —
        # промах: рядок перечитується повним. Схема та сама (8), тож стара й нова
        # версії не перебудовують кеш одна одній (рецензія 07.12: 48,5 тис. мет).
        if hit and hit.get("stamp") == mstamp and isinstance(hit.get("row"), dict)                 and "case_dir" in hit["row"]:
            row = hit["row"]
            if hit.get("lib") != lib:
                # 🔴 Змінилась бібліотека, а не мета: з неї в рядку лише шифра,
                # назва, кадри й канонічний ключ. Перерахувати їх — мілісекунди;
                # перечитати мету — секунди на прогін. Доти кожен `nysh case`
                # скидав кеш цілком, і наступна команда читала ~11 тис. мет
                # 10+ хв (14.10.2026: розбивка двох плівок — по 10 хв на кожну).
                row = _decorate(dict(row), describe_case)
                entries[name] = {"stamp": mstamp, "lib": lib, "row": row}
                changed = True
            out.append(dict(row))
            continue
        changed = True
        meta = load_meta(name)
        if not meta:
            entries.pop(name, None)
            continue
        out.append(_decorate({
            "name": name,
            "case_dir": meta.get("case_dir") or "",
            # спільні кадри рахуються лише за текою в просторі — див. `frames_dir_key`
            "frames_key": frames_dir_key(meta.get("case_dir") or ""),
            # Прийнятий із пулу прогін справи в бібліотеці часто не має (кадрів
            # нема), але шифру несе паспорт пакета — без неї серія
            # («RGIA 592-25») не бачила жодного такого прогону. Шифра з мети
            # лежить окремо: поля з бібліотеки перераховує `_decorate`.
            "shared_shifra": _shared_shifra(meta) or "",
            # 🔴 Шифра З мети, а не з бібліотеки. Це різні числа: `shifra` вище —
            # прикраса переліку, яку дав резолвер, а `case_key` — те, що прогін
            # несе В собі. Саме за ним справу впізнає будь-хто поза цим
            # простором, і саме його порожність робить прогін нічиїм: текст є,
            # а чия це справа — невідомо, і зшивати доводиться руками.
            "case_key": (meta.get("case_key") or "").strip(),
            "pages_done": len(meta.get("pages") or {}),
            "failed": len(meta.get("failed") or []),
            "done": bool(meta.get("done")),
            "model": meta.get("model") or "",
            # рушій і письмо прогону: на одну справу їх буває кілька (латинку читає
            # Скриба, кирилицю Писар), і без цього не сказати, чим прочитана сторінка
            "engine": run_engine(meta),
            # Ідентичність моделі — окремо від виду: `kraken` буває двох письм.
            "engine_id": run_engine_id(meta),
            # Прогін двома голосами покриває два рушії; звівши його до
            # одного, покриття справи виглядало б наполовину зробленим.
            "engine_ids": run_engine_ids(meta),
            "script": meta.get("script") or "",
            # 🤝 Чужий прогін: ім'я того, хто ним поділився, або порожньо для
            # свого. Знаменник пошуку зобов'язаний це називати — «не знайшлось
            # на 3770 сторінках» звучить однаково на своєму декоді й на чужому,
            # при тому що чужий читала інша модель і відповідати за нього
            # тут нікому.
            "shared": shared_of(meta),
            "device": meta.get("device") or "",
            "enhance": meta.get("enhance") or "",
            # ⏱ Медіана секунд на сторінку — замір цієї машини, а не константа.
            # Єдине чесне джерело оцінки часу: та сама справа на чужій карті
            # читається в рази інакше, а на процесорі — на порядок.
            "sec_median": _sec_median(meta),
            "updated": meta.get("updated") or "",
            # Хто замовив прогін (`stamp_project`); без позначки — корінь старого типу.
            "project": P.tag_of(meta.get("project")),
            # 🔴 Застаріла позначка `superseded` (до обліку власників): прогін
            # схований цілим, доки `nysh cases owners --sync` не зніме її й не
            # покладе в стор живі сторінки. Рядок повний — для `all_runs`.
            "superseded": bool(meta.get("superseded")),
        }, describe_case))
        entries[name] = {"stamp": mstamp, "lib": lib, "row": dict(out[-1])}
    gone = [n for n in entries if n not in seen]
    for n in gone:
        entries.pop(n, None)
    out.sort(key=lambda c: c["updated"], reverse=True)
    # Живий перелік рахується окремо (`_list_cases`): облік власників сам питає
    # ці сирі рядки, тож тут його кликати не можна.
    _RUNS_CACHE = (stamp, None, out, key)
    if changed or gone:
        _runs_cache_write(entries, lib)
    return out


def _meta_stats() -> list[tuple[str, os.stat_result]]:
    """(ім'я прогону, stat його `_htr_meta.json`) — у порядку імен.

    ⚡ Не `glob("*/_htr_meta.json")`: `pathlib` для такого шаблону читає ВЕСЬ
    вміст кожної теки прогону — тисячі `.txt` у кожній з ~19 тис. тек, — і
    перелік у новому процесі стояв 6–7 с у `glob` (профіль `text find`
    21.10.2026: 7.6 с із 21). Тут — той самий один обхід кореня, що й для
    штампа (`_scan`).
    """
    return _scan()[1]


def _decorate(row: dict[str, Any], describe_case: Any) -> dict[str, Any]:
    """Поля рядка, що беруться з бібліотеки справ і реєстру колізій опису.

    Окремо від решти рядка навмисно: решта залежить лише від мети прогону й
    кешується за її штампом, а ці поля старіють щоразу, коли змінюється
    бібліотека, — і перераховуються без читання мети.
    """
    case = None
    # Шифра — прикраса переліку: прогін без розв'язаної справи лишається
    # видимим, просто без неї. Падати тут означало б сховати цілий перелік
    # через один нерозв'язаний шлях.
    with contextlib.suppress(Exception):
        case = describe_case(row.get("case_dir") or "")
    row["shifra"] = (case or {}).get("shifra") or row.get("shared_shifra") or ""
    row["title"] = (case or {}).get("title") or ""
    # Той самий ключ у канонічній формі — для звірки «чи не суперечать
    # ключі» без `resolve_case` на кожен прогін (`same_frames`, в'ювер).
    row["case_canon"] = _stale_opys(
        _canon_case_key(str(row.get("case_key") or "").strip()),
        str((case or {}).get("key") or ""))
    # 🔴 Кадри справи — знаменник покриття, і їдуть вони поруч із
    # чисельником навмисно. Без них лишається саме число прочитаних
    # сторінок, а поділити його нема на що: покриття, пораховане від
    # себе самого, завжди дорівнює 100% і читається як «прочитано
    # все». Порожньо тут законне — опису справи може не бути.
    row["frames"] = int((case or {}).get("frames") or 0)
    return row


def _stale_opys(meta_key: str, lib_key: str) -> str:
    """Ключ мети, записаний до виправлення опису, — ключем справи з бібліотеки.

    🔴 Мета прогону не переписується, а розбір опису змінювався: літерний опис
    «5д» колись читався як «5». Після оновлення справа з'являлась у реєстрі як
    `…/5d/…`, а її прогони з `…/5/…` у меті лишались нічиїми: «прочитаного
    немає» у `share pack`, і кожен прогін доводилось прив'язувати руками
    (відгук 18.10.2026). Тека прогону вказує на справу бібліотеки — і коли
    ключі різняться ЛИШЕ описом, це та сама справа.

    Інший фонд чи номер справи самим збігом теки не перебивається: там тека й
    мета можуть суперечити по-справжньому, і рішення — за людиною (`cases bind`).

    🔴 Виняток — переїзд, записаний у карті простору (`legacy_key.moves`), хай
    змінився архів, опис чи номер справи (виправлений паспорт): її
    пише перебудова бібліотеки, коли ТА САМА тека дістала інший ключ
    (`library._renamed`). Справа, що змінила архів (`MOM/655/1/1` →
    `DAKRO/655/1/1`, відгук №45), інакше лишала свої прогони під старим ключем:
    після першого нового прогону старі голоси випадали з області справи, а
    `share suggest` пропонував віддати `MOM/…`.
    """
    from nyshporka.core import casekey

    if not lib_key or meta_key == lib_key:
        return meta_key
    a, b = casekey.parse(meta_key), casekey.parse(lib_key)
    if a is None or b is None:
        return meta_key
    same = (a.repo, a.fond, a.spr) == (b.repo, b.fond, b.spr) and a.opys != b.opys
    if same or _recorded_moves().get(meta_key) == lib_key:
        return lib_key
    return meta_key


def _recorded_moves() -> dict[str, str]:
    """Карта переїзду ключів простору — раз на операцію (`core.scope`)."""
    from nyshporka.core import legacy_key
    from nyshporka.core.scope import once

    def _read() -> dict[str, str]:
        try:
            return legacy_key.moves()
        except Exception:
            return {}

    return once("htr.recorded_moves", _read)


def run_key(row: dict[str, Any], bound: dict[str, str | None] | None = None) -> str:
    """Ключ справи рядка прогону — те саме рішення, що й реєстр справ.

    Спершу ручна прив'язка (`cases bind`), потім канонічний ключ рядка. 🔴 Сирий
    `case_key` мети тут не годиться: після `cases bind` реєстр і Супряга
    показували справу правильно, а `share suggest` пропонував віддати
    «справу без кадрів» зі старим ключем, і стор тексту після `--rebuild`
    лишав той самий старий ключ (відгук 18.10.2026).
    """
    bound = _bound_runs() if bound is None else bound
    name = row.get("name")
    if name in bound:
        return _canon_case_key(bound[name] or "")
    if row.get("plivka"):
        # 🔴 Прогін плівки під ключ справи не йде ніколи: його сторінки, що
        # лишились живими, — саме ті, яких справи НЕ забрали (`cases.owners`).
        return ""
    if "case_canon" in row:
        return str(row.get("case_canon") or "")
    return _canon_case_key(str(row.get("case_key") or "").strip())


def proven_key(row: dict[str, Any], bound: dict[str, str | None] | None = None) -> str:
    """Ключ мети — або той, що ДОВЕДЕНО замість нього: прив'язкою людини чи текою.

    На відміну від `run_key`, недоведений ключ лишається в тій формі, в якій
    його записав прогін: з нею звіряються журнали віддачі й відмов, і
    канонізувати кожен рядок означало б розійтися з ними.
    """
    bound = _bound_runs() if bound is None else bound
    raw = str(row.get("case_key") or "").strip()
    if row.get("name") in bound:
        return run_key(row, bound)
    if row.get("plivka"):
        return ""
    canon = str(row.get("case_canon") or "")
    # Тека прогону довела іншу справу (застарілий опис, `_stale_opys`).
    if canon and raw and canon != _canon_case_key(raw):
        return canon
    return raw


def _runs_cache_path() -> Path:
    return workspace().derived / "runs_cache.json"


#: Версія РЯДКА кешу прогонів. Кеш ключований міткою мети, тож нове поле в
#: рядку інакше не з'явилось би доти, доки мета не зміниться, — і читач бачив би
#: рядки без нього як рядки, у яких це поле порожнє. Різниця між «немає» і
#: «порожньо» тут не косметична: саме нею позначається чужий прогін.
#: 6 — `case_canon` у формі ключа з описом (0.22).
#: 7 — `shared_shifra` і штамп бібліотеки на рядок, а не на файл (0.29).
#: 8 — `project`: хто замовив прогін.
#: Повний рядок для прогону із застарілим `superseded` (облік власників кадрів:
#: живість — фільтр ПІСЛЯ кешу) схеми не міняє: заглушка старої версії без
#: `case_dir` — промах кешу, а повний рядок стара версія сама відсіює за
#: `superseded`. Нова схема змусила б перечитати всі ~48,5 тис. мет.
ROW_SCHEMA = 8


def _runs_cache_read(lib: str = "") -> dict[str, dict[str, Any]]:
    """Кеш по прогонах. Штамп бібліотеки — на кожному рядку (`lib`): чужа
    бібліотека не скидає кеш, а лише перераховує поля з неї (`_decorate`)."""
    try:
        data = json.loads(_runs_cache_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    if int(data.get("row_schema") or 1) != ROW_SCHEMA:
        return {}
    ent = data.get("entries")
    return {str(k): v for k, v in ent.items() if isinstance(v, dict)} if isinstance(ent, dict) else {}


#: Чужий `runs_cache.<pid>.tmp`, старший за це (секунд), — недописаний
#: процесом, що впав: запис кешу триває секунди, не години.
RUNS_CACHE_TMP_MAX_AGE = 6 * 3600


#: Рамка «лише читання» (`cases.owners.read_only`, аудит): кеш прогонів не
#: пишеться, рядки лишаються в пам'яті процесу.
CACHE_WRITE_OFF: ContextVar[bool] = ContextVar("htr_cache_write_off", default=False)


def _runs_cache_write(entries: dict[str, dict[str, Any]], lib: str = "") -> None:
    if CACHE_WRITE_OFF.get():
        return
    p = _runs_cache_path()
    tmp = p.with_suffix(f".{os.getpid()}.tmp")
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps({"lib": lib, "row_schema": ROW_SCHEMA,
                                   "entries": entries}, ensure_ascii=False),
                       encoding="utf-8")
        tmp.replace(p)
    except OSError:
        # кеш — зручність, не умова роботи; але недописаний файл — свій, прибрати
        # (рецензія 07.12: на живому 45 таких по ~30 МБ від 06.10)
        with contextlib.suppress(OSError):
            tmp.unlink()
    _runs_cache_sweep_tmp(p)


def _runs_cache_sweep_tmp(p: Path) -> None:
    """Прибрати чужі `runs_cache.<pid>.tmp`, старші за `RUNS_CACHE_TMP_MAX_AGE`."""
    rx = re.compile(rf"^{re.escape(p.stem)}\.\d+\.tmp$")
    now = time.time()
    try:
        entries = list(os.scandir(p.parent))
    except OSError:
        return
    for e in entries:
        if not rx.match(e.name):
            continue
        with contextlib.suppress(OSError):
            if now - e.stat().st_mtime > RUNS_CACHE_TMP_MAX_AGE:
                os.unlink(e.path)


def runs_by_case_dir(*, all_runs: bool = False) -> dict[str, list[dict[str, Any]]]:
    """Мапа resolved-case_dir → прогони цієї теки. Для масового збагачення пікера
    файлового браузера (десятки тек за один запит) — щоб не пере-читувати всі
    `_htr_meta.json` per-тека (`list_cases()` уже це робить один раз).

    ⏱ Мапа пам'ятається, доки `list_cases()` віддає ТОЙ САМИЙ перелік: він
    перезбирається за власним штампом (`_runs_stamp`), щойно прогін з'явився
    чи змінився, — і тоді перебудовується й мапа. Без цього кожен виклик
    наново рахував `abspath` для всіх прогонів: на просторі з 4774 прогонами це 0.3 с, а
    стан черги кличе мапу на кожен етап кожної справи, тож екран «Черга»
    стояв секундами (замір 06.10.2026). ⚠ Мапа спільна — викликач її не править.
    """
    global _RUNS_BY_DIR

    if all_runs:
        # Усі прогони диска — «чи цю теку вже читали» (розкладену плівку теж).
        return _by_dir(list_cases(all_runs=True))
    rows = list_cases()
    root = str(case_base())
    memo = _RUNS_BY_DIR
    if memo is not None and memo[0] is rows and memo[1] == root:
        return memo[2]
    out: dict[str, list[dict[str, Any]]] = {}
    for c in rows:
        # abspath, не resolve: ключ мусить збігатися з тим, що дає `under_raw`,
        # інакше junction-справи (ф.196 на T:) не матчились би з пікером
        try:
            key = str(Path(os.path.abspath(case_base() / (c.get("case_dir") or ""))))
        except OSError:
            continue
        out.setdefault(key, []).append(c)
    # Сам перелік тримається в пам'яті поруч: порівняння `is` інакше могло б
    # збігтись із новим списком, що зайняв адресу зібраного сміттям старого.
    _RUNS_BY_DIR = (rows, root, out)
    return out


def _by_dir(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for c in rows:
        try:
            key = str(Path(os.path.abspath(case_base() / (c.get("case_dir") or ""))))
        except OSError:
            continue
        out.setdefault(key, []).append(c)
    return out


#: Остання мапа `runs_by_case_dir()`: (перелік, з якого зібрана, корінь, мапа).
_RUNS_BY_DIR: tuple[list[dict[str, Any]], str, dict[str, list[dict[str, Any]]]] | None = None


def find_runs_for_case(case: str, *, all_runs: bool = False) -> list[dict[str, Any]]:
    """Прогони, чия case_dir збігається з `case` (та сама розрізнення теки, що при
    enqueue) — щоб пікер показав «прогін уже був» ще до постановки в чергу.

    `all_runs=True` — і прогони плівки, чиї сторінки забрали справи: «прогін уже
    був» мусить бачити й розкладену плівку."""
    case = (case or "").strip()
    if not case:
        return []
    case_dir = Path(os.path.abspath(
        Path(case) if Path(case).is_absolute() else case_base() / case))
    return runs_by_case_dir(all_runs=all_runs).get(str(case_dir), [])


def unique_pages(rows: list[dict[str, Any]]) -> int:
    """Скільки різних сторінок прочитано в цих прогонах.

    🔴 Не сума `pages_done`. Справу з двома письмами читають двома голосами —
    Писар кирилицю, Скриба латинку, — і кожен проходить ті самі аркуші. Сума
    дає рівно подвійний знаменник, тобто «не знайшлось у 6 сторінках» на справі
    з трьох. Знаменник, більший за наявне, гірший за відсутній: він виглядає як
    ширше покриття, ніж було, і саме за ним закривають напрям.

    Тому по кожній справі береться найповніший прогін, а не всі разом — так
    само, як це давно робить реєстр (`cases.collect`, `htr_pages_max`).
    ⚠ Нічийний прогін (без ключа й теки) рахується сам за себе: склеївши їх
    усіх в одну групу, ми б втратили знаменник саме там, де він найкрихкіший.
    """
    groups: dict[str, int] = {}
    for r in rows:
        key = (r.get("case_key") or "").strip()
        if not key:
            case_dir = (r.get("case_dir") or "").strip()
            key = f"dir:{case_dir}" if case_dir else f"run:{r.get('name')}"
        # `pages_cover` — живі сторінки плюс сховані таблицею `align` (їх заміняє
        # жива сторінка іншого прогону того самого ключа на тому самому кадрі):
        # інакше читач, частину якого замінила новіша частина, тягнув би
        # знаменник справи вниз, хоч прочесано не менше
        n = int(r.get("pages_cover") or r.get("pages_done") or 0)
        groups[key] = max(groups.get(key, 0), n)
    return sum(groups.values())


def local_reads() -> dict[str, dict[str, list[str]]]:
    """Прочитане на цій машині за канонічним ключем справи: своє й прийняте.

    🔴 Може показати ЗАЙВЕ: тут кожен прогін диска, зокрема читання плівок і прогони,
    чиї сторінки забрали інші справи. «Справи тут немає» з цієї мапи — остаточне, а
    «є» звіряє `not_a_reading`, і лише для знайдених прогонів. Доти мапа йшла з
    `list_cases`, тобто після обліку сторінок УСІХ плівок, і взяти з пулу одну
    справу коштувало хвилин мовчання (відгук 58).

    `{ключ: {"own": [прогони], "taken": [прогони]}}`. Ключ — той самий, яким
    `runs_for_scope` збирає справу: прив'язка людини (`cases.bind`) понад мету
    прогону. Прогін без ключа сюди не входить — чия це справа, невідомо.

    🔴 Звірка з пулом іде за КЛЮЧЕМ справи, а не за іменем прогону. Своя справа
    лежить тут як `spr-8734`, у пулі — як `DAHMO_315-1-8734`; захист прийому від
    зіткнення імен їх не бачить, і серія з пулу клала дубль поверх прочитаного.

    ⚡ Результат кешується на диску за штампом обходу кореня прогонів (кількість
    тек, найновіші mtime тек і мет, штамп бібліотеки) і прив'язками людини.
    Без кешу кожен `share pull` нового процесу перебудовував мапу з переліку
    прогонів: ~2,7 с поверх самого обходу (замір 21.11.2026). Будь-яка зміна
    прогону, мети, бібліотеки чи прив'язки міняє штамп — і кеш перебудовується.
    """
    bound = _bound_runs()
    stamp = _local_reads_stamp(bound)
    if (hit := _local_reads_cache_read(stamp)) is not None:
        return hit
    out = _local_reads_now(bound)
    _local_reads_cache_write(stamp, out)
    return out


def _local_reads_stamp(bound: dict[str, str | None]) -> str:
    import hashlib

    scan_stamp, _metas = _scan()
    b = hashlib.sha1(json.dumps(bound, sort_keys=True, ensure_ascii=False)
                     .encode("utf-8")).hexdigest()[:16]
    # «r» — мапа сирих рядків; кеш старших версій (після обліку плівок) — інша мапа.
    return f"{ROW_SCHEMA}r|{scan_stamp[0]}|{scan_stamp[1]}|{scan_stamp[2]}|{scan_stamp[3]}|{b}"


def _local_reads_cache_path() -> Path:
    return workspace().derived / "local_reads_cache.json"


def _local_reads_cache_read(stamp: str) -> dict[str, dict[str, list[str]]] | None:
    try:
        data = json.loads(_local_reads_cache_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("stamp") != stamp:
        return None
    reads = data.get("reads")
    return reads if isinstance(reads, dict) else None


def _local_reads_cache_write(stamp: str, reads: dict[str, dict[str, list[str]]]) -> None:
    p = _local_reads_cache_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"stamp": stamp, "reads": reads}, ensure_ascii=False),
                       encoding="utf-8")
        tmp.replace(p)
    except OSError:
        pass  # кеш — зручність, не умова роботи


def _local_reads_now(bound: dict[str, str | None]) -> dict[str, dict[str, list[str]]]:
    out: dict[str, dict[str, list[str]]] = {}
    for r in raw_rows():
        if r.get("superseded"):
            continue
        name = str(r.get("name") or "")
        if name in bound:
            key = _canon_case_key(bound[name] or "")
        else:
            key = str(r.get("case_canon") or "") or _canon_case_key(
                (r.get("case_key") or "").strip())
            if not key and r.get("shared") and r.get("shifra"):
                # Прийняте старшими версіями лежить без ключа в меті, але
                # шифру несе паспорт пакета — інакше серія з пулу брала б ту
                # саму справу вдруге (06.10.2026: 59 справ ДАЖО 1-78).
                with contextlib.suppress(Exception):
                    key = _canon_case_key(str(r["shifra"]))
        if not key:
            # Ключа нема — справу видно лише за іменем теки (`unkeyed_like`).
            out.setdefault("", {"own": [], "taken": []})[
                "taken" if r.get("shared") else "own"].append(name)
            continue
        slot = out.setdefault(key, {"own": [], "taken": []})
        slot["taken" if r.get("shared") else "own"].append(name)
    return out


def rows_of(names: Iterable[str]) -> list[dict[str, Any]]:
    """Рядки лише цих прогонів — ті самі, що в `list_cases`, без обліку решти плівок."""
    from nyshporka.cases import owners as OW
    from nyshporka.core.scope import read_scope

    want = set(names)
    with read_scope(), OW.tochkovo(want):
        rows = [dict(r) for r in raw_rows() if r.get("name") in want and not r.get("superseded")]
        return _mark_film(rows, all_runs=False)


def not_a_reading(names: Iterable[str]) -> set[str]:
    """Які з цих прогонів не є прочитаною справою: читання плівки або прогін, чиї
    сторінки всі забрали інші справи. Прогону, якого на диску немає, тут не буде."""
    want = set(names)
    bound = _bound_runs()
    live = {str(r.get("name") or "") for r in rows_of(want)
            if not r.get("plivka") or r.get("name") in bound}
    return {n for r in raw_rows() if (n := str(r.get("name") or "")) in want} - live


def unkeyed_like(local: dict[str, dict[str, list[str]]], fond: str, opys: str,
                 spr: str) -> list[str]:
    """Прогони без ключа справи, чиє ім'я несе «фонд-опис-справа».

    🔴 Запасна звірка для `local_reads`: прогін без ключа (`kostel-685-3-106-1847`,
    тека з чужого scratchpad) за ключем не видно, і серія з пулу клала б поверх
    нього дубль. Збіг за іменем — не доказ, тому він лише ЗУПИНЯЄ прийом, а не
    вирішує, що справа прочитана: вирішує людина (`share import` або `cases bind`).
    """
    if not (fond and spr):
        return []
    sep = r"[-_]"
    body = sep.join(re.escape(x) for x in (fond, opys, spr) if x)
    pat = re.compile(rf"(?<![0-9a-z]){body}(?![0-9a-zа-я])", re.IGNORECASE)
    slot = local.get("") or {}
    return [n for n in (*slot.get("own", []), *slot.get("taken", [])) if pat.search(n)]


def runs_for_scope(scope: str | Sequence[str]) -> dict[str, Any]:
    """Прогони, у яких шукати: `scope` — справа, прогін або порожньо (весь корпус).

    🔴 Одна функція на чисельник і знаменник. Доти, доки область пошуку
    вибиралась в одному місці, а знаменник рахувався в іншому, відповідь
    звучала як «не знайшлось у 1 прогонах (320 669 сторінок)»: шукали в справі,
    а звітували обсягом усього простору. Знаменник від чужої роботи — це вже не
    нуль зі знаменником, а нуль із чужим алібі.

    🔴 Справа, а не лише прогін. Ім'я теки прогону — наша внутрішня дрібниця;
    людина (і кнопка «шукати в цій справі») знає справу за ключем чи шифрою.
    Доти, доки сюди приймалось лише ім'я теки, ключ `DAHMO/315/159` не
    резолвився в жодну теку й пошук чесно відповідав «не знайшлось у 0
    прогонах» — тобто нуль хітів на справі, де рід є.

    ValueError — якщо рядок не впізнано ні як прогін, ні як справу; текст
    відмови нормативний (перелік прийнятних форм дає `pagestore.resolve_case`).

    Кілька областей (список) — їх об'єднання, `kind="cases"`; `parts` каже,
    що дала кожна, щоб знаменник можна було назвати по справах.
    """
    if not isinstance(scope, str):
        wants = list(dict.fromkeys(w.strip() for w in scope if w and w.strip()))
        if len(wants) <= 1:
            return runs_for_scope(wants[0] if wants else "")
        return _union_scope(wants)
    rows = list_cases()
    want = (scope or "").strip()
    if not want:
        return {"rows": rows, "kind": "all", "key": "", "shifra": ""}

    bound = _bound_of_listing()

    def key_of(r: dict[str, Any]) -> str:
        # Рядок переліку вже несе канонічний ключ; рахувати його вдруге на
        # кожен прогін простору — те, що коштувало 45 с на команду.
        return run_key(r, bound)

    by_name = [r for r in rows if r.get("name") == want]
    if by_name:
        # Ключ прогону віддається разом із ним: те саме значення `--case` має
        # означати ту саму справу і в пошуку по декоду, і в пошуку по
        # виписаному. Порожньо тут законне — прогін буває нічийним.
        return {"rows": by_name,
                "kind": "run",
                "key": key_of(by_name[0]),
                "shifra": by_name[0].get("shifra") or ""}

    from nyshporka.pagestore.store import resolve_case

    try:
        ref = resolve_case(want)
    except ValueError:
        # 🔴 Фонд або опис — теж область: «904-24», «ДАВіО 904-24», «230-1»
        # означають усі справи серії. Доти доводилось ганяти справи по одній
        # (перевірка живим пошуком 08.09). Збіг — за хвостом шифри прогону,
        # тож «230-1» не тягне «230-10».
        from nyshporka import vydannia

        code = vydannia.parse_series(want)
        if code:
            # Усі роки друкованого видання: `VYD/PEV` — як «904-24» для фонду.
            head = f"{vydannia.REPO}/{code}/"
            series = [r for r in rows if key_of(r).startswith(head)]
        else:
            series = _series_rows(rows, want)
            if series:
                _series_archive_check(want, series)
        if not series:
            repo, parts = _series_head(want) if not code else ("", [])
            if repo and len(parts) == 2:
                # Серію названо з архівом, а прочитаного в ній немає: відмова
                # резолвера справи («не розпізнав») тут бреше про форму запиту.
                info = _series_scope(want, [], [])
                listed = (info or {}).get("listed")
                raise ValueError(
                    f"серія «{want}»: на цій машині не прочитано жодної справи "
                    f"цього опису" + (f" (у реєстрі опису справ {listed})"
                                      if listed else "")) from None
            raise
        # Канонічні ключі: за ними область розкладається на справи
        # (`textops.find`), і шифра в меті не дає тієї самої справи двічі.
        keys = sorted({k for k in (key_of(r) for r in series) if k})
        out: dict[str, Any] = {"rows": series, "kind": "cases", "key": "", "shifra": want,
                               "keys": keys}
        if not code:
            info = _series_scope(want, series, keys)
            if info:
                out["series"] = info
        return out
    mine = _rows_of_key(rows, bound, ref.key)
    case_dir = ref.path or ("" if mine else _registry_path(ref.key))
    if not mine and case_dir:
        # Прогін, який не несе ключа в собі, ще може вказувати на ту саму теку.
        # Це не рідкість: ключ у меті з'явився пізніше за самі прогони.
        # ⚠ Крім тих, кого людина прив'язала деінде або зробила нічиїм: її
        # рішення сильніше за шлях у меті — так само, як у резолвері.
        found = find_runs_for_case(case_dir)
        if not found and not ref.path:
            # ⚠ Тека кадрів часто — з'єднання на архівний диск, і мета пише ціль
            # з'єднання, а реєстр — `data/raw/…`.
            real = os.path.realpath(_abs_case_dir(case_dir))
            if os.path.normcase(real) != os.path.normcase(_abs_case_dir(case_dir)):
                found = find_runs_for_case(real)
        mine = [r for r in found
                if bound.get(str(r.get("name")), ref.key) == ref.key]
    out = {"rows": mine, "kind": "case", "key": ref.key, "shifra": ref.shifra}
    film_path = ref.path or _split_film_dir(ref)
    if film_path:
        _add_film_parts(out, film_path, rows, bound)
    return out


def _registry_path(key: str) -> str:
    """Тека справи з реєстру — коли бібліотека справи не знає.

    🔴 Плівка FS, узята в хмару (`fs get --to-cloud`), лягає в реєстр за паспортом
    («замовлене», ключ `…/film<DGS>`), а бібліотека її не бере: шифра з
    `film005613313` замість номера справи не розбирається. `resolve_case` тоді
    дає порожній шлях, і прогін, що не несе ключа в меті (партія стартувала
    раніше, ніж реєстр знав теку), за ключем не знаходився зовсім: 10.12.2026
    `text find --case ANRM/211/12/film005613313` — «0 прогонів» при трьох
    прочитаних голосах.
    """
    with contextlib.suppress(Exception):
        from nyshporka.cases import db as CDB

        for row in CDB.query_rows(q=key, limit=5):
            if str(row.get("key") or "") == key and row.get("path"):
                return str(row["path"])
    return ""


_FILM_SPR = re.compile(r"^film0*(\d{6,})$", re.I)


def _split_film_dir(ref: Any) -> str:
    """Тека розкладеної плівки за ключем `…/film<DGS>`.

    Бібліотека після розкладки плівки справою її не тримає (`split_into` — «не
    справа»), тож `resolve_case` дає порожній шлях. Теку знає облік власників:
    котушка з тим самим номером і `split_into`; архів і фонд — із шифри теки.
    """
    m = _FILM_SPR.match(str(getattr(ref, "spr", "") or ""))
    if not m:
        return ""
    reel = m.group(1).lstrip("0")
    try:
        from nyshporka.cases import owners as OW

        idx = OW.index()
    except Exception:
        return ""
    want = f"{ref.repo} {ref.fond}-".casefold()
    hits = []
    for real, rec in idx.folders.items():
        if not rec.get("split_into") or re.sub(r"\D", "", str(rec.get("reel") or "")).lstrip("0") != reel:
            continue
        shifra = str(rec.get("shifra") or "").casefold()
        if shifra and not shifra.startswith(want):
            continue
        hits.append(str(rec.get("path") or real))
    return hits[0] if len(hits) == 1 else ""


def _abs_case_dir(path: str) -> str:
    p = Path(path)
    return os.path.normcase(os.path.abspath(p if p.is_absolute() else case_base() / p))


def _add_film_parts(out: dict[str, Any], film_path: str, rows: list[dict[str, Any]],
                    bound: dict[str, str | None]) -> None:
    """Плівка, розкладена на справи: її текст живе в прогонах частин.

    🔴 Розкладка (`cases split`) переносить прогони плівки в прогони справ, і
    `--case <плівка>` після неї відповідав «0 прогонів» — плівки ніби й не
    читали (08.12.2026: `text grep --case ANRM/211/19/film005610744` порожньо при
    справах 211-19-42/43, розрізаних з неї). Зв'язок записаний з обох боків:
    `split_into` у паспорті плівки і `split_from.dir` у паспорті частини, — тож
    область плівки = її власні прогони (шматки поза справами) + прогони частин.

    Частина береться лише тоді, коли її `split_from.dir` — саме ця тека: справа,
    СКЛЕЄНА з кількох плівок (`join_from`), несе й чужі кадри з тими самими
    номерами, тож у область плівки не йде — її названо в `film_parts_skipped`.
    Номери сторінок частин — кадри плівки (розкладка їх не перейменовує).
    """
    film_dir = _abs_case_dir(film_path)
    side = _read_json_quiet(Path(film_dir) / "_source.json")
    keys = [str(k) for k in side.get("split_into") or [] if k]
    if not keys:
        return
    have = {str(r.get("name")) for r in out["rows"]}
    # Власні прогони плівки — кадри, яких жодна справа не забрала (частина «-»).
    # ⚠ Тека кадрів часто — з'єднання (`data/raw/…` → тека архіву на іншому диску), і
    # мета прогону пише будь-який з двох шляхів: звіряти справжні шляхи, а
    # кандидатів брати за іменем теки — `realpath` на кожен прогін простору дорогий.
    film_real = os.path.normcase(os.path.realpath(film_dir))
    base = Path(film_dir).name.casefold()
    own = [r for r in rows
           if str(r.get("name")) not in have and bound.get(str(r.get("name"))) is None
           and r.get("case_dir")
           and Path(str(r["case_dir"]).replace("\\", "/")).name.casefold() == base
           and os.path.normcase(os.path.realpath(_abs_case_dir(str(r["case_dir"])))) == film_real]
    if own:
        out["rows"] = [*out["rows"], *own]
        have.update(str(r.get("name")) for r in own)
    parts: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for k in dict.fromkeys(keys):
        prows = _rows_of_key(rows, bound, _canon_case_key(k) or k)
        dirs = {str(r.get("case_dir") or "") for r in prows if r.get("case_dir")}
        mine_dirs = []
        for d in dirs:
            sf = _read_json_quiet(Path(_abs_case_dir(d)) / "_source.json").get("split_from")
            if isinstance(sf, dict) and sf.get("dir") and os.path.normcase(os.path.realpath(
                    _abs_case_dir(str(sf["dir"])))) == film_real:
                mine_dirs.append(d)
        take = [r for r in prows if str(r.get("case_dir") or "") in mine_dirs]
        if not take:
            skipped.append({"key": k, "why": "частина не з цієї розкладки (склейка чи інша тека)"
                            if prows else "прогонів частини немає"})
            continue
        new = [r for r in take if str(r.get("name")) not in have]
        have.update(str(r.get("name")) for r in new)
        out["rows"] = [*out["rows"], *new]
        parts.append({"key": k, "runs": [str(r.get("name")) for r in take]})
    if parts:
        out["film_parts"] = parts
    if skipped:
        out["film_parts_skipped"] = skipped


def _read_json_quiet(p: Path) -> dict[str, Any]:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _trace_cases(scope: dict[str, Any], raw_hits: list[dict[str, Any]], *,
                 q: str, thresh: int) -> None:
    """Слід каналу прізвища в кожну справу переліку: хіти, сторінки й голоси — свої."""
    from nyshporka.search import trace as TRACE

    want = set(str(k) for k in scope.get("keys") or [])
    by_case: dict[str, list[dict[str, Any]]] = {}
    case_of: dict[str, str] = {}
    for r in scope["rows"]:
        k = str(r.get("case_canon") or "").strip()
        if k in want:
            by_case.setdefault(k, []).append(r)
            case_of[str(r.get("name"))] = k
    hits: dict[str, int] = {}
    for h in raw_hits:
        hk = case_of.get(str(h.get("name")))
        if hk:
            hits[hk] = hits.get(hk, 0) + 1
    with TRACE.batch():
        for k, rows in by_case.items():
            TRACE.note(k, q=q, thresh=thresh, hits=hits.get(k, 0),
                       pages=unique_pages(rows),
                       models=[m for r in rows for m in (r.get("engine_ids") or [])],
                       channels=["surname"])


def _union_scope(wants: list[str]) -> dict[str, Any]:
    """Об'єднання кількох областей. Нерозпізнана — відмова з її ж текстом:
    мовчки пропустити одну з названих справ означало б нуль про неї без
    жодного прогону."""
    rows: dict[str, dict[str, Any]] = {}
    keys: set[str] = set()
    parts: list[dict[str, Any]] = []
    for w in wants:
        try:
            one = runs_for_scope(w)
        except ValueError as exc:
            raise ValueError(f"«{w}»: {exc}") from exc
        for r in one["rows"]:
            rows.setdefault(str(r.get("name")), r)
        got = set(one.get("keys") or ()) | ({one["key"]} if one.get("key") else set())
        keys |= got
        parts.append({"scope": w, "kind": one["kind"], "key": one.get("key") or "",
                      "shifra": one.get("shifra") or "",
                      "runs": [r.get("name") for r in one["rows"]]})
    # 🔴 Названа справа без жодного прогону в переліку — не тиха дірка: її
    # нуль був би «шукали, немає» про текст, якого пошук не бачив (07.12.2026:
    # шифри цілих плівок ANRM 211 розпізнавались справою з нулем прогонів).
    empty = [p["scope"] for p in parts if not p["runs"]]
    return {"rows": list(rows.values()), "kind": "cases", "key": "",
            "shifra": "; ".join(wants), "keys": sorted(keys), "parts": parts,
            "empty_parts": empty}


def _canon_case_key(value: str) -> str:
    """Ключ справи з мети прогону — канонічним ключем, навіть коли там шифра.

    🔴 Мета прогону — запис на мить прогону, і переписувати її ніхто не
    зобов'язаний: частина прогонів несе в `case_key` шифру («ДАХмО 315-1-75»),
    частина — ключ до 0.22 («DAHMO/315/75», «CDIAK/127-1078/2969»). Звірка за
    рядком їх не бачить при власній справі: пошук `--case` відповідав «жодного
    прогону», а пакувальник — «прочитаного немає» на справі, прочитаній
    повністю. Тому кожен ключ мети проходить резолвер (старий — через карту
    переїзду простору).
    """
    if not value:
        return value
    stamp = _canon_stamp()
    kesh = _CANON_KESH.get(stamp)
    if kesh is None:
        # Два покоління: сусідній потік може дочитувати під попереднім штампом.
        while len(_CANON_KESH) > 1:
            _CANON_KESH.pop(next(iter(_CANON_KESH)), None)
        kesh = _CANON_KESH[stamp] = {}
    got = kesh.get(value)
    if got is None:
        got = kesh[value] = _canon_now(value)
    return got


def _canon_stamp() -> tuple[str, str]:
    """Від чого залежить канонічний ключ — раз на виклик операції читання (`core.scope`)."""
    from nyshporka.core.scope import once
    return once("htr.canon_stamp", _canon_stamp_now)


def _canon_stamp_now() -> tuple[str, str]:
    """Від чого залежить канонічний ключ: бібліотека й карта переїзду ключів.

    🔴 Кеш без штампа в довгоживучому процесі (в'ювер, демон) віддавав ключ,
    порахований до перебудови бібліотеки чи до переносу обліку.
    """
    from nyshporka.core import legacy_key

    mv = ""
    with contextlib.suppress(Exception):
        st = (case_base() / legacy_key.MOVES).stat()
        mv = f"{st.st_mtime_ns:x}-{st.st_size:x}"
    return (_library_stamp(), f"{mv}|r{_CANON_RULES}")


#: Версія правил розбору ключа (`pagestore.store.resolve_case`). Канонічний ключ
#: рядка лежить у кеші прогонів на диску, і без неї нове правило не діяло б
#: доти, доки не перебудують бібліотеку: 08.12.2026 шифра «ДАЧвО 1245-_-film…»
#: уже розбиралась, а рядки 16 плівок і далі несли сирий ключ мети.
#: 2 — шифра з невідомим описом («_», «?»).
#: 3 — переїзд ключа з карти простору (справа змінила архів, відгук №45).
_CANON_RULES = "3"


#: Канонічні ключі за штампом джерел. 🔴 Без стелі на число ключів: перелік
#: прогонів щоразу проходить УСІ ключі по колу, і `lru_cache` на 16 384 при
#: 22 436 різних ключах (22.12.2026) не давав жодного влучання — витісняв саме
#: те, що спитають наступним. Росте лише до числа ключів простору: новий штамп
#: заводить новий словник, а старі відпадають.
_CANON_KESH: dict[tuple[str, str], dict[str, str]] = {}


def _canon_now(value: str) -> str:
    try:
        from nyshporka.pagestore.store import resolve_case

        return resolve_case(value).key or value
    except Exception:
        return value


#: Тести й перебудови скидають кеш так само, як до штампа.
_canon_case_key.cache_clear = _CANON_KESH.clear  # type: ignore[attr-defined]


def _bound_runs() -> dict[str, str | None]:
    """Прив'язки прогонів, які поставила людина (`cases.bind`): ім'я → ключ.

    🔴 Пошук питає те саме рішення, що й реєстр справ (`cases.resolve.resolve_run`,
    канал 1). Доти область справи будувалась лише з `case_key` і `case_dir` мети:
    після `cases.bind` реєстр казав «нерозв'язаних 0» і показував прогін при
    справі, а `search --case` на тій самій справі відповідав «жодного прогону»
    (issue #20). Два здорові на вигляд ствердження про одне й те саме, протилежні.

    `None` — прогін свідомо зроблено нічиїм (`key: null`), і в жодну справу він не
    потрапляє, хоч би куди вказувала мета. Побитий `overrides.json` не ковтається:
    мовчки проігнорувати рішення людини і є та вада, яку тут лагодимо.

    🔴 Прив'язка, чий ключ не є ключем справи («ДАХО 31-141-139»), сюди не
    потрапляє — інакше прогін виходив би з області своєї справи в нікуди. Про
    неї попереджає `cases build`; область будується з мети, як без прив'язки.
    """
    from nyshporka.cases.resolve import run_binds

    return dict(run_binds()[0])


_SERIES_RE = re.compile(r"(\d+(?:[-/]\d+[a-zа-я]?)*)\s*$")
_LETTERS_ONLY = re.compile(r"^[^\W\d_]+$")


def _series_match(text: str) -> re.Match[str] | None:
    """Числовий хвіст запиту як серія «фонд[-опис…]»; None — це не серія.

    🔴 Цифри, приклеєні до слова, — не фонд. «film-004058959-logofet_ro_v11»
    розбиралось як серія «11» без архіву (префікс не з самих літер, тож архів
    не обмежував), і `text index --case` прогону, схованого обліком власників,
    підставляло 22 прогони ЦДІАК ф.11 (міграція кроку Б, 08.12.2026). Так само
    повелися б «-diak_v10», «-diak_v16», щойно в просторі з'явиться фонд 10 чи 16.
    Серія відділена від префікса пробілом, «/», «-» чи «.» («ДАХмО 315-1»,
    «IRNBUV/1», «ф.315 оп.1»), а не стоїть упритул до літери чи «_».
    """
    m = _SERIES_RE.search(text)
    if not m:
        return None
    before = text[m.start() - 1] if m.start() else ""
    if before.isalpha() or before == "_":
        return None
    return m


def _series_rows(rows: list[dict[str, Any]], want: str) -> list[dict[str, Any]]:
    """Прогони справ, чия шифра починається з фонду/опису запиту.

    🔴 Архів із запиту — частина серії, а не прикраса. Доти звірявся лише хвіст
    із цифр, тож «IRNBUV/1» означало «будь-який фонд 1»: 13.09.2026 пошук роду по
    фонду I ІР НБУВ узяв 16 прогонів замість 14, серед них метрику ДАЖО 1-74-42,
    і чужа кирилична справа зайняла більшість гортача. Знаменник при цьому
    звучав як відповідь про фонд.

    Префікс, який пак архівів упізнає, обмежує серію цим архівом (з урахуванням
    `same_as`: ДАВО = ДАВіО). Префікс із самих літер, але невідомий, — порожня
    серія, тобто відмова: здогад «мабуть, будь-який архів» саме й був вадою.
    Префікс без архіву («904-24», «ф.315 оп.1») поводиться як досі.
    """
    text = want.replace("\\", "/").strip()
    m = _series_match(text)
    if not m:
        return []
    head = m.group(1).replace("/", "-")
    word = text[:m.start()].strip(" /-_.,:;")
    repo = ""
    if word and _LETTERS_ONLY.match(word):
        from nyshporka.archives import active

        repo = active().resolve_code(word)
        if not repo:
            return []
    out: list[dict[str, Any]] = []
    for r in rows:
        tail = _row_tail(r)
        # Лише як префікс серії: «315-1» — це фонд і опис, а не справа 1.
        if not tail or not (tail == head or tail.startswith(head + "-")):
            continue
        if repo and not _row_in_archive(r, repo):
            continue
        out.append(r)
    return out


def _row_tail(row: dict[str, Any]) -> str:
    """«Фонд-опис-справа» прогону: з ключа справи, а без опису в ключі — з шифри.

    🔴 Ключ першим. Доти першою йшла шифра, і з неї брався останній токен —
    а бібліотека пише шифру й як «ІА ф.630 оп.1 спр.94». Хвіст «спр.94» не
    влучав у жодну серію, до ключа черга не доходила, і серія «ІА 630-1»
    відмовляла на 24 прочитаних справах (06.10.2026). Шифра лишається запасом
    для прогонів без ключа чи з ключем без опису (прийняте з пулу).
    """
    tail = _key_tail(row)
    if tail and "-_-" not in tail:
        return tail
    return _shifra_tail(str(row.get("shifra") or "")) or tail


def _key_tail(row: dict[str, Any]) -> str:
    """«Фонд-опис-справа» з канонічного ключа рядка; порожньо — ключа нема.

    Опис невідомий — «_» на його місці: така справа в серію опису не влучає.
    """
    from nyshporka.core import casekey

    raw = str(row.get("case_canon") or row.get("case_key") or "").strip()
    ck = casekey.parse(raw) or casekey.parse(_canon_case_key(raw))
    if ck is None or ck.bundle:
        return ""
    return f"{ck.fond}-{ck.opys}-{ck.spr}"


def _shifra_tail(shifra: str) -> str:
    """«Фонд-опис-справа» з шифри в будь-якій людській формі: «ДАХмО 315-1-8433»,
    «ІА ф.630 оп.1 спр.94», «1-3-9». Розбір — той самий, що в реєстрації справи,
    зведення частин — те саме, що в ключі (`casekey.make_key`)."""
    from nyshporka.cases.register import _SHIFRA_RE as _REG_SHIFRA
    from nyshporka.core import casekey

    m = _REG_SHIFRA.search(shifra.strip()) if shifra.strip() else None
    if not m:
        return ""
    return (f"{casekey.norm_fond(m.group('fond'))}-{casekey._norm_opys(m.group('opys'))}"
            f"-{casekey.norm_part(m.group('spr'))}")


def _row_in_archive(row: dict[str, Any], repo: str) -> bool:
    """Чи прогін належить архіву: за ключем справи, а без ключа — за шифрою.

    Прогін, архів якого не встановлюється ні так, ні так, у серію архіву не
    йде: віднести нічийний прогін до названого архіву — той самий здогад.
    """
    from nyshporka.archives import active

    own = _row_archive(row)
    return bool(own) and active().same_archive(own, repo)


def _row_archive(row: dict[str, Any]) -> str:
    """Канонічний код архіву прогону: з ключа справи, без ключа — з шифри.
    Порожньо — архів не встановлюється."""
    from nyshporka.archives import active

    pack = active()
    key = str(row.get("case_canon") or row.get("case_key") or "").strip()
    own = key.split("/", 1)[0] if "/" in key else ""
    if not own:
        parts = str(row.get("shifra") or "").strip().split()
        own = pack.resolve_code(parts[0]) if len(parts) > 1 else ""
    return pack.canon_repo(own) if own else ""


def _series_head(want: str) -> tuple[str, list[str]]:
    """Серія запиту → (архів, [фонд, опис…]). Архів порожній — не названо."""
    from nyshporka.archives import active

    text = want.replace("\\", "/").strip()
    m = _series_match(text)
    if not m:
        return "", []
    word = text[:m.start()].strip(" /-_.,:;")
    repo = active().resolve_code(word) if word and _LETTERS_ONLY.match(word) else ""
    return repo, m.group(1).replace("/", "-").split("-")


def series_form_ok(want: str, head: str) -> bool:
    """Чи прочитає пошук `want` як серію `head` («фонд» чи «фонд-опис») з архівом.

    Розбір серії бере лише числовий хвіст шифри, тож «ДАВіО R-6129-24» він
    читає як «6129-24» без архіву, а «MNK 90» — з архівом, якого пак не знає.
    Обидва дають відмову, хоча прочитане в них є.
    """
    repo, parts = _series_head(want)
    return bool(repo) and "-".join(parts) == head.replace("/", "-")


def _series_scope(want: str, series: list[dict[str, Any]],
                  keys: list[str]) -> dict[str, Any] | None:
    """Серія «архів + фонд + опис» проти реєстру опису: скільки справ там є і
    яких із них на цій машині не прочитано.

    🔴 Знаменник серії рахує прочитане, а не опис. «Не знайшлось у 20 справах»
    звучить як відповідь про опис і тоді, коли в описі їх 60, — тому справи
    реєстру без жодного прогону називаються числом. Реєстру фонду немає —
    `listed=None`: «скільки справ в описі, невідомо», а не «усі прочитані».
    Лише для фонду з описом: серія самого фонду описів не перелічує.
    """
    from nyshporka.archives import active
    from nyshporka.core import casekey
    from nyshporka.fonds import registry as R

    repo, parts = _series_head(want)
    if len(parts) != 2:
        return None
    if not repo:
        archives = {a for a in (_row_archive(r) for r in series) if a}
        if len(archives) != 1:
            return None
        repo = archives.pop()
    repo = active().canon_repo(repo)
    fond, opys = parts
    listed = R.opys_keys(repo, fond, opys)
    have = {(ck.fond, ck.opys, ck.spr) for ck in map(casekey.parse, keys) if ck}
    unread = [k for k in (listed or [])
              if (ck := casekey.parse(k)) and (ck.fond, ck.opys, ck.spr) not in have]
    return {"repo": repo, "label": active().repo_label(repo), "fond": fond, "opys": opys,
            "read": len(keys),
            "listed": None if listed is None else len(listed), "unread": unread}


def _series_archive_check(want: str, series: list[dict[str, Any]]) -> None:
    """Серія без архіву, що влучила в кілька архівів, — відмова з переліком форм.

    Номери фондів і описів повторюються між архівами: «630-1» без архіву, що
    зібрав справи двох архівів, давав би знаменник про суміш, який звучить як
    відповідь про один опис (той самий урок, що «IRNBUV/1» 13.09.2026).
    """
    from nyshporka.archives import active

    repo, parts = _series_head(want)
    if repo or not parts:
        return
    archives = sorted({a for a in (_row_archive(r) for r in series) if a})
    if len(archives) > 1:
        pack = active()
        head = "-".join(parts)
        forms = ", ".join(f"«{pack.repo_label(a)} {head}»" for a in archives)
        raise ValueError(
            f"серія «{want}» без архіву влучає в кілька архівів — назви архів: {forms}")


def case_pages(name: str) -> dict[str, Any] | None:
    """Мета + сторінки прогону (для навігації в'ювера)."""
    meta = load_meta(name)
    if meta is None:
        return None
    pages = []
    for pg, info in sorted((meta.get("pages") or {}).items()):
        pages.append({"page": pg, **{k: info.get(k) for k in
                                     ("orient", "lines", "chars", "conf", "sec",
                                      "gap_loop", "suspect_confab")}})
    return {"name": name, "case_dir": meta.get("case_dir") or "",
            "model": meta.get("model") or "", "done": bool(meta.get("done")),
            "engine": run_engine(meta), "engine_id": run_engine_id(meta),
            "engine_ids": run_engine_ids(meta),
            "script": meta.get("script") or "",
            "case_key": (meta.get("case_key") or "").strip(),
            "failed": meta.get("failed") or [], "pages": pages}


def read_page_text(name: str, page: str) -> dict[str, Any] | None:
    meta = load_meta(name)
    if meta is None:
        return None
    info = (meta.get("pages") or {}).get(page)
    if info is None:
        return None
    d = _case_dir(name)
    txt = d / (Path(page).stem + ".txt") if d else None
    if txt is None or not txt.is_file() or txt.parent != d:
        return None
    # `errors="replace"`, як і стор: один `.txt` не в UTF-8 не валить показ сторінки.
    lines = txt.read_text(encoding="utf-8", errors="replace").splitlines()
    return {"page": page, "lines": lines, "orient": info.get("orient", 0),
            "conf": info.get("conf"), "detector": info.get("detector")}


def page_lines(name: str, page: str) -> dict[str, Any] | None:
    """🖼 Геометрія рядків сторінки — щоб в'ювер міг показати, звідки рядок тексту.

    Джерело — `<стем>.lines.json`, який пише прогін: `boxes` (AABB, ним ріжуть
    кропи) і `polys` (полігон рядка — рядок скоропису йде похило, тож його bbox
    накриває сусідів; підсвічувати треба фігуру). Індекс рамки == номер рядка в
    `.txt`, вирівнювання гарантує сам прогін.

    Рамки лежать у координатах повернутого зображення — того самого, яким
    `/htr/img` віддає скан, тож фронту лишається тільки вписати `size` у
    viewBox. Старі файли `size` не мають: тоді він добирається із заголовка
    скану (пікселі не декодуються).

    Відсутність рамок — не помилка: kraken-прогони до 2026-08-09 їх не писали
    зовсім. Повертається `has=False`, і в'ювер просто лишається без оверлея.
    """
    meta = load_meta(name)
    if meta is None:
        return None
    info = (meta.get("pages") or {}).get(page)
    if info is None:
        return None
    from nyshporka.htr import layout as HL

    d = _case_dir(name)
    f = HL.geometry_path(d, Path(page).stem) if d else None
    if f is None or f.parent != d:
        return {"page": page, "has": False}
    try:
        data = HL.read_geometry(f)
    except (OSError, ValueError):
        return {"page": page, "has": False}
    if not isinstance(data, dict) or not isinstance(data.get("boxes"), list):
        return {"page": page, "has": False}
    # 🔴 Лише числа. Рамки й розмір консоль вписує в SVG через `innerHTML`, а
    # `.lines.json` приїжджає й з орендованої машини (`cloud fetch`): рядок на
    # місці числа вийшов би з атрибута й виконався б у сторінці застосунку —
    # разом із її токеном. Зіпсована рамка стає `null`, як рядок без обведення,
    # тож нумерація рядків не зсувається.
    boxes = [_numbers(b) for b in data["boxes"]]
    if not boxes:
        return {"page": page, "has": False}
    size = _numbers(data.get("size"))
    if size is not None and len(size) < 2:
        size = None
    if not size:
        got = resolve_scan(name, page)
        if got is not None:
            src, orient = got
            wh = _image_size(src)
            if wh:
                size = [wh[1], wh[0]] if orient in (90, 270) else [wh[0], wh[1]]
    if not size:
        # 🔴 Рамки Є, але масштаб невідомий — і це різні речі, які досі
        # виглядали однаково. Так буває саме на PDF-прогонах: старий
        # `.lines.json` без `size`, а скану, з якого можна доміряти, на цій
        # машині немає (кадри жили на орендованому боксі). Накласти рамку на
        # рендер тут нічим — але сказати «рамок немає» означає збрехати про
        # причину, а причина лікується по-різному: рамки додає перепрогін,
        # масштаб — поява самого скану.
        return {"page": page, "has": False, "boxes_known": True,
                "why": "прогін не записав розміру зображення, тож рамку рядка "
                       "накласти нічим — показано всю сторінку (рамки в цьому "
                       "прогоні є, бракує лише масштабу)"}
    raw_polys = data.get("polys")
    polys = [_points(p) for p in raw_polys] if isinstance(raw_polys, list) and raw_polys else None
    if polys is not None and len(polys) != len(boxes):
        polys = None            # довжини розійшлись — краще прямокутник, ніж не той рядок
    return {"page": page, "has": True, "size": size,
            "boxes": boxes, "polys": polys}


def _numbers(v: Any) -> list[int | float] | None:
    """Список чисел із чужого JSON як є — або None, якщо там бодай щось інше.

    NaN і нескінченність — теж «щось інше» (аудит 29.09.2026): `json` їх читає,
    а відповідь демона (`allow_nan=False`) на них падає 500, тож одна зіпсована
    рамка валила показ усієї сторінки.
    """
    if not isinstance(v, list) or not v:
        return None
    if not all(isinstance(x, (int, float)) and not isinstance(x, bool)
               and math.isfinite(x) for x in v):
        return None
    return list(v)


def _points(v: Any) -> list[list[int | float]] | None:
    """Полігон рядка: список пар чисел — або None."""
    if not isinstance(v, list) or not v:
        return None
    pts = [_numbers(p) for p in v]
    if any(p is None for p in pts):
        return None
    return [p for p in pts if p is not None]


def _image_size(path: Path) -> list[int] | None:
    try:
        from PIL import Image

        with Image.open(path) as im:
            return [int(im.width), int(im.height)]
    except (ImportError, OSError):
        return None


def voice_base(name: str, meta: dict[str, Any] | None = None) -> str:
    """Базовий прогін голосу (`спр.101-diak_v15` → `спр.101`) тієї самої справи; порожньо — немає.

    Правило — як у рамок голосу (`search.store._geometry_for`): ім'я до
    останнього дефісу, і лише коли справа та сама. Обрізання по дефісу саме
    по собі з «met1863-904-25» давало іншу справу.
    """
    if "-" not in name:
        return ""
    base = name.rsplit("-", 1)[0]
    if not base or _case_dir(base) is None:
        return ""
    meta = meta if meta is not None else (load_meta(name) or {})
    other = load_meta(base) or {}
    key = _canon_case_key(str(meta.get("case_key") or "").strip())
    okey = _canon_case_key(str(other.get("case_key") or "").strip())
    cd = str(meta.get("case_dir") or "").strip()
    ocd = str(other.get("case_dir") or "").strip()
    return base if (key and key == okey) or (cd and cd == ocd) else ""


def stem_pages(name: str, meta: dict[str, Any] | None = None) -> dict[str, str]:
    """Основа `.txt` → ім'я сторінки (кадру): з мети прогону, а чого там нема — з базового.

    🔴 Мета голосу буває неповною: у пакеті ДАЧО 679-1-101 голос Дяка мав
    1117 сторінок тексту і лише 183 записи в меті (відгук порталу №38,
    05.12.2026). Сторінка без запису звалась основою чи «…_00299.txt», кадру
    до неї не шукали, і гортач давав «кропу немає» на тексті, для якого і
    кадр, і рамки є. Той самий кадр базовий прогін справи називає точно.
    """
    meta = meta if meta is not None else (load_meta(name) or {})
    own = {Path(pg).stem: pg for pg in (meta.get("pages") or {})}
    base = voice_base(name, meta)
    if not base:
        return own
    got = {Path(pg).stem: pg for pg in ((load_meta(base) or {}).get("pages") or {})}
    got.update(own)
    return got


def resolve_scan(name: str, page: str) -> tuple[Path, int] | None:
    """Оригінальний скан сторінки + кут повороту, яким користувався OCR."""
    got = resolve_scan_how(name, page)
    return None if got is None else (got[0], got[1])


def resolve_scan_how(name: str, page: str) -> tuple[Path, int, str] | None:
    """Те саме, але третім значенням — ЯК кадр знайшовся: `meta` чи `registry`.

    🔴 Різниця не технічна. `meta` означає, що шлях у меті прогону живий і кадр
    узято звідти, де рушій його й бачив. `registry` означає, що шлях мертвий
    (хмарний прогін записав теку орендованого бокса) і тека дібрана за шифрою
    вже нами — а тоді збіг ІМЕНІ файла ще не є збігом кадру: плоский стейджинг
    перенумеровує сторінки, і `0001.jpg` однієї теки це не `0001.jpg` іншої.
    Такий кроп треба звіряти рядком `скан:`, і про це має бути сказано вголос.

    Гарди як у decode_hits.scan_path: `page` — голе ім'я, тека справи — під
    data/raw (junction'и на T: лінковані туди ж), результат — прямо в ній.

    Точне ім'я має перевагу в обох каналах. Немає його ніде — береться кадр із
    тією самою основою й іншим розширенням (`same_stem_frames`), якщо він один і
    його пропорції ті, в яких сторінку бачив рушій.
    """
    if not page or "/" in page or "\\" in page or page.startswith("."):
        return None
    meta = load_meta(name)
    if meta is None:
        return None
    info = (meta.get("pages") or {}).get(page)
    if info is None:
        # Сторінка голосу без запису в його меті — кадр той самий, що в
        # базового прогону справи (відгук №38): шукаємо там, під його іменем.
        vbase = voice_base(name, meta)
        if vbase:
            bpage = stem_pages(vbase).get(Path(page).stem) or page
            return resolve_scan_how(vbase, bpage)
        return None
    orient = int(info.get("orient") or 0)
    # junction-safe: див. `under_raw` — `.resolve()` тут відкидав увесь ф.196
    base = under_raw(meta.get("case_dir") or "")
    if base is not None:
        target = Path(os.path.abspath(base / page))
        if target.parent == base and target.is_file():
            return target, orient, "meta"

    # 🔴 Фолбек через реєстр справ, і він подвоює зону видимості гортача.
    # Хмарний прогін пише в мету шлях орендованого бокса
    # (`/tmp/htrcase/pages_dl`) або стейджингу — теки, якої на цій машині немає
    # й не було. Текст такого прогону є, рамки рядків є, а подивитись оком
    # нічим: `case_dir` веде в нікуди. Резолвер саме для цього й існує — він
    # зводить ім'я прогону до справи бібліотеки, а в неї шлях уже справжній.
    #
    # Заміряно 2026-08-15 на 478 прогонах: скан лежить там, де каже мета, у
    # 161; ще 165 знаходяться цим фолбеком (34% → 68%). Решта 150 — справи, що
    # лежать PDF-ом: прогін читав рендер, якого на цій машині ніколи не було,
    # і вгадувати відповідність «кадр → сторінка PDF» тут не можна — показати
    # не той аркуш гірше, ніж не показати нічого.
    registry = _case_dirs_via_registry(name)
    for cand in registry:
        target = Path(os.path.abspath(cand / page))
        if target.parent == cand and target.is_file():
            return target, orient, "registry"
    for folder, how in _frame_folders(meta, registry):
        twin = same_stem_frame(folder, page)
        if twin is not None and _same_shape(name, page, twin):
            return twin, orient, how
    return None


def _frame_folders(meta: dict[str, Any], registry: list[Path]) -> list[tuple[Path, str]]:
    """Теки, де шукається кадр прогону, і канал кожної (`meta` | `registry`)."""
    base = under_raw(meta.get("case_dir") or "")
    out = [(base, "meta")] if base is not None and base.is_dir() else []
    return out + [(d, "registry") for d in registry if d != base]


def _shape_differs(size: Sequence[float], real: Sequence[float]) -> bool:
    """Чи інші пропорції в кадру, ніж у тому, що бачив рушій. Поворот на 90° —
    не інший кадр: рушій міг крутити аркуш, тож звіряється в обидва боки."""
    want = size[0] / size[1] if size[1] else 0.0
    here = real[0] / real[1] if real[1] else 0.0
    return bool(want and here and min(abs(want - here), abs(want - 1 / here)) > 0.02)


def _recorded_size(name: str, page: str) -> list[float] | None:
    """Розмір кадру, записаний самим рушієм (`size` у `.lines.json`), — свій, а в
    голосу без геометрії базового прогону.

    🔴 Не `page_lines`: той добирає відсутній розмір із файла скану через
    `resolve_scan`, тобто питав би розмір у кадру, який тут і перевіряється.
    """
    from nyshporka.htr import layout as HL

    for run in (name, voice_base(name)):
        d = _case_dir(run) if run else None
        f = HL.geometry_path(d, Path(page).stem) if d else None
        if f is None or f.parent != d:
            continue
        try:
            data = HL.read_geometry(f)
        except (OSError, ValueError):
            continue
        size = _numbers(data.get("size")) if isinstance(data, dict) else None
        if size and len(size) >= 2:
            return size
    return None


def _same_shape(name: str, page: str, frame: Path) -> bool:
    """Кадр з іншим розширенням — той самий аркуш за пропорціями геометрії.
    Геометрії чи розміру немає — звіряти нічим, і вирішує основа імені."""
    size = _recorded_size(name, page)
    real = _image_size(frame) if size else None
    return not (size and real and _shape_differs(size, real))


def why_no_frame(name: str, page: str) -> str:
    """Чому кадр із тією самою основою імені не взято; порожньо — такого немає.

    🔴 Без цього відмова називала лише запасний шлях («номер кадру поза межами
    справи — інший матеріал»), хоча кадри лежали в теці, і людина шукала
    причину не там (відгук порталу №52).
    """
    meta = load_meta(name)
    if meta is None or not page or "/" in page or "\\" in page or page.startswith("."):
        return ""
    for folder, _how in _frame_folders(meta, _case_dirs_via_registry(name)):
        got = same_stem_frames(folder, page)
        if len(got) > 1:
            return (f"у теці {folder.name} кілька кадрів з іменем «{Path(page).stem}» "
                    f"({', '.join(p.name for p in got)}) — котрий із них прочитано, "
                    f"не видно; лишіть у теці один")
        if got:
            return (f"у теці {folder.name} є {got[0].name}, але пропорції в нього інші, "
                    f"ніж у прочитаного кадру, — це інший аркуш")
    return ""


def frames_match_meta(run: str, sample: int = 3) -> tuple[bool, str]:
    """Чи ті самі кадри бачить споживач декоду, що бачив рушій.

    🔴 «Кадрів у теці стільки ж» доказом НЕ є. Плоский стейджинг перенумеровує
    сторінки, тож тека може мати рівно стільки ж файлів із тими самими іменами
    і бути іншою книгою. Тому три перевірки, і кожна може відмовити окремо:

    1. **ім'я** — сторінки з мети існують у теці, куди резолвиться скан;
    2. **обсяг** — кадрів у теці не менше, ніж сторінок у прогоні;
    3. **пропорції** — для `sample` сторінок із рамками розмір, у якому рушій
       бачив кадр (`size` у `.lines.json`), звіряється з реальним розміром
       файла з точністю до `orient`. Розбіжність співвідношення сторін означає
       ІНШИЙ кадр, і це єдина з трьох перевірок, яка ловить перенумерований
       стейджинг.

    Повертає `(усе сходиться, чому ні)`. Порожня причина при `False` не буває:
    мовчазний `False` тут був би тим самим мовчазним звуженням.
    """
    meta = load_meta(run)
    if meta is None:
        return False, "даних прогону немає"
    pages = list((meta.get("pages") or {}).keys())
    if not pages:
        return False, "мета не називає жодної сторінки"
    missing = [p for p in pages if resolve_scan(run, p) is None]
    if missing:
        return False, (f"кадрів немає для {len(missing)} із {len(pages)} сторінок"
                       f" (напр. {', '.join(missing[:3])})")
    first = resolve_scan(run, pages[0])
    assert first is not None
    folder = first[0].parent
    have = sum(1 for x in folder.iterdir() if x.is_file())
    if have < len(pages):
        return False, (f"у теці {folder.name} кадрів {have}, а сторінок прогону "
                       f"{len(pages)}")
    checked = bad = 0
    for page in pages:
        if checked >= sample:
            break
        geom = page_lines(run, page)
        size = (geom or {}).get("size")
        got = resolve_scan(run, page)
        if not size or got is None:
            continue
        real = _image_size(got[0])
        if not real:
            continue
        checked += 1
        if _shape_differs(size, real):
            bad += 1
    if bad:
        return False, (f"пропорції кадру не сходяться з тим, у чому читав рушій:"
                       f" {bad} із {checked} звірених сторінок")
    if not checked:
        return True, "імена й обсяг сходяться; геометрії немає — звіряти нічим"
    return True, ""


def _case_dirs_via_registry(run: str) -> list[Path]:
    """Теки, де можуть лежати скани цього прогону, за реєстром справ.

    Справа часто лежить у кількох теках — оригінали, зменшені копії для хмари,
    посторінковий рендер PDF, — і сторінка з тим самим іменем є не в кожній.
    Тому повертається перелік, а не одна тека.
    """
    try:
        from nyshporka.cases.resolve import LibraryIndex, resolve_run
        from nyshporka.library import load_library
    except Exception:
        return []
    # 🔴 Резолвер питається ПОВНІСТЮ, як його питає реєстр справ
    # (`cases.collect._rows_from_runs`). Доти сюди йшов голий `resolve_run(run)`
    # — без `case_dir` і без `meta_key`, тобто два найсильніші з шести каналів
    # були вимкнені просто тим, що аргументи не передали. Наслідок бачив
    # користувач, а не розробник: реєстр показував прогін прив'язаним, а гортач
    # на тій самій справі казав «теки справи цей прогін не називає» і слав
    # набирати `nysh cases bind` у терміналі.
    meta = load_meta(run) or {}
    try:
        link = resolve_run(run, str(meta.get("case_dir") or ""),
                           meta_key=str(meta.get("case_key") or ""))
    except Exception:
        return []
    if not link.key:
        return []
    out: list[Path] = []
    try:
        idx = LibraryIndex(load_library())
        entry = idx.by_key.get(link.key) or {}
    except Exception:
        return []
    for rel in (entry.get("path"), entry.get("raw_path"),
                *(entry.get("extra_paths") or [])):
        if not rel:
            continue
        d = under_raw(str(rel))
        if d is not None and d.is_dir() and d not in out:
            out.append(d)
    return out


# ── fuzzy-пошук ──────────────────────────────────────────────────────────────
# Кеш нормалізованих токенів: name → (cache_key, [(page, line_no, raw, [(tok, norm)])])
# 🔴 Зі стелею (LRU за прогонами й рядками разом). Кеш потрібен повторному читанню ТОГО САМОГО
# прогону в одному процесі (скан, фантоми, парний прохід, кілька формул поспіль). Без стелі процес,
# що проходить сотні прогонів, тримав увесь їхній текст: 10.11.2026 скан роду по 598 прогонах обходу
# дійшов до 19 ГБ (~1,7 КБ на рядок індексу), і машині лишилось 0,5 ГБ. Останній прогін лишається
# в кеші завжди, навіть більший за стелю рядків.
CASE_INDEX_CACHE_RUNS = 32
CASE_INDEX_CACHE_LINES = 400_000
_CACHE: OrderedDict[str, tuple[str, list[Any]]] = OrderedDict()


def _trim_case_cache() -> None:
    """Викинути найдавніше використані прогони, доки кеш не вкладеться в обидві стелі."""
    total = sum(len(v[1]) for v in _CACHE.values())
    while len(_CACHE) > 1 and (len(_CACHE) > CASE_INDEX_CACHE_RUNS or total > CASE_INDEX_CACHE_LINES):
        _, (_, idx) = _CACHE.popitem(last=False)
        total -= len(idx)

#: Скільки попередніх рядків тримати для склейки розірваного прізвища.
#: 1 = лише сусідній (стара поведінка). У табличних бланках сегментація зшиває
#: колонки і половинки розходяться на 2-3 рядки, тому дефолт 3.
LINE_BREAK_WINDOW = 3

#: Від скількох літер половина далекої склейки вважається ПОВНИМ словом.
#:
#: 🔴 Дві повні половини — це не перенос, а хімера з двох цілих слів, які на
#: аркуші стоять за рядок-два одне від одного: «собрание-2⏎дворян»,
#: «дворянского-3⏎дворян», «Гуллецъ-3⏎заскаст». Заміряно на корпусі: такими є
#: 22% усіх далеких склейок, а самі далекі склейки дають 12% кандидатів індексу.
#:
#: Межа 6 підібрана заміром на золотому наборі дослідницького конвеєра (3124
#: аркуші з вердиктом ока), і вона єдина безкоштовна:
#:
#: | межа | аркушів роду над порогом | шум | хітів | втрата |
#: |---|---|---|---|---|
#: | без правила | 499 із 526 | 783 | 11136 | — |
#: | 4 | 493 | 754 | 8175 | 6 |
#: | 5 | 496 | 764 | 8777 | 3 |
#: | **6** | **499** | **773** | **9109** | **0** |
#: | 7 | 499 | 775 | 9435 | 0 |
#:
#: Нижче 6 різати не можна: одиночний токен береться в кандидати від 4 літер,
#: тож половина в 4-5 літер ще буває уламком переносу («доли», «щин»).
WHOLE_WORD = 6

#: Скільки змістовних символів мусить набратись у контексті з кожного боку.
#: 🔴 Огризок контекстом не вважається: сусідній рядок «на», «и», «3» не пояснює
#: нічого, тож вікно розсувається далі, доки не набереться цієї міри. Без такого
#: розсування «контекст» на щільних формулярах виявляється порожнім рівно там,
#: де він найпотрібніший — між колонками таблиці.
MIN_CTX_CHARS = 24
#: Стеля розсування, щоб вікно не з'їло півсторінки на аркуші з обривками.
MAX_CTX_LINES = 4


def line_window(name: str, page: str, line_index: int, *, side: int = 1,
                min_chars: int = MIN_CTX_CHARS) -> dict[str, Any]:
    """Рядок разом із сусідами — розсувне вікно, а не фіксовані ±N.

    🔴 Навіщо вікно, якщо є сам рядок. Рядок-хіт не розрізняє прізвищ зі
    спільним коренем, а в одній парафії їх буває кілька; заміряно на метриках
    одного села: 78 кандидатів верхівки розклались на три різні роди зі
    спільним коренем плюс причт — і за самим рядком вони зливаються в купу
    однаково правдоподібних хітів.

    Розрізняє їх сусідство: перенесена половина слова читається лише разом із
    наступним рядком; стан і роль («крестьянка», «псаломщикомъ») зазвичай
    стоять у сусідньому рядку, а не в тому самому.
    """
    got = read_page_text(name, page) or {}
    lines: list[str] = list(got.get("lines") or [])
    if not lines or not 0 <= line_index < len(lines):
        return {"before": [], "line": "", "after": []}

    def grab(rng: range) -> list[str]:
        out: list[str] = []
        chars = 0
        for i in rng:
            if len(out) >= MAX_CTX_LINES:
                break
            s = lines[i].strip()
            out.append(s)
            chars += len(_TOKEN_RE.sub("", s).strip()) + sum(
                len(t) for t in _TOKEN_RE.findall(s) if len(t) >= 3)
            if chars >= min_chars and len(out) >= side:
                break
        return out

    before = grab(range(line_index - 1, -1, -1))[::-1]
    after = grab(range(line_index + 1, len(lines)))
    return {"before": before, "line": lines[line_index], "after": after}


def voice_pair(name: str) -> str | None:
    """Прогін-побратим тієї самої справи, зроблений іншим рушієм.

    🔴 Два голоси на одному рядку — не надлишок. Там, де вони збіглись, читання
    надійне; де розійшлись — це сигнал, а не шум: рушій із мовною моделлю
    підставляє правдоподібне слово, а CTC калічить локально, зберігаючи корінь.
    Саме розбіжність і показує, що ознака в пікселях, а отже суддя — око.
    """
    meta = load_meta(name) or {}
    # 🔴 Порівнюються ідентичності моделей, а не вид рушія. Вид (`kraken` ·
    # `parseq`) для цього питання завузький одразу з двох боків: латинський
    # Скриба й кириличний Дяк — обидва `kraken`, а прогін «Писар + Дяк» має
    # вид першої моделі й на вигляд не відрізняється від самого Писаря.
    #
    # ⚠ Побратим — це прогін, у якого є рушій, якого немає в мене. Тому
    # різниця несиметрична: у прогону, що вже несе обидва голоси, побратима
    # немає — і це правильна відповідь, а не порожнеча через недогляд.
    mine = set(run_engine_ids(meta)) or {run_engine(meta)}
    key = _canon_case_key((meta.get("case_key") or "").strip())
    base = str(meta.get("case_dir") or "")
    # 🔴 По рядках переліку, не по метах: перелік уже несе ключ, теку й рушії
    # кожного прогону, а читання 1326 мет на КОЖЕН прогін із хітами давало
    # 9 хвилин на `find --json --limit 2400` (перевірка живим пошуком 08.09).
    for other in list_cases():
        nm = str(other.get("name") or "")
        if not nm or nm == name:
            continue
        theirs_key = str(other.get("case_canon") or "").strip() or _canon_case_key(
            str(other.get("case_key") or "").strip())
        same = ((key and theirs_key == key)
                or (base and str(other.get("case_dir") or "") == base))
        if not same:
            continue
        theirs = set(other.get("engine_ids") or []) or {str(other.get("engine") or "")}
        if theirs - mine:
            return nm
    return None


def _case_index(name: str) -> list[Any]:
    d = _case_dir(name)
    meta_path = d / "_htr_meta.json" if d else None
    if d is None or meta_path is None or not meta_path.is_file():
        return []
    txts = sorted(d.glob("*.txt"))
    # 🔴 Та сама точка фільтра, що в сторі (`search.store._run_head`): прогін
    # плівки дає лише живі сторінки (`cases.owners`), інакше запасний пошук на
    # gzip приносив би сторінку двічі — з плівки й зі справи.
    from nyshporka.cases import owners as OW

    hidden = OW.hidden(name)
    if hidden:
        txts = [t for t in txts if t.stem not in hidden]
    key = f"{meta_path.stat().st_mtime_ns}|{len(txts)}|{OW.stamp_suffix(name)}"
    hit = _CACHE.get(name)
    if hit and hit[0] == key:
        _CACHE.move_to_end(name)
        return hit[1]
    meta = load_meta(name) or {}
    stem2page = stem_pages(name, meta)
    index = []
    for txt in txts:
        page = stem2page.get(txt.stem, txt.name)
        for ln_no, raw, cands in page_candidates(
                txt.read_text(encoding="utf-8", errors="replace").splitlines()):
            index.append((page, ln_no, raw, cands))
    _CACHE[name] = (key, index)
    _CACHE.move_to_end(name)
    _trim_case_cache()
    return index


def page_candidates(lines: list[str]) -> Iterator[tuple[int, str, list[tuple[str, str]]]]:
    """Рядки сторінки → кандидати на збіг, без походження.

    Вьюха над `page_candidates_full`: та сама послідовність, зрізаний третій
    елемент. Форма збережена, бо її читають споживачі поза пакетом.
    """
    for no, raw, cands in page_candidates_full(lines):
        yield no, raw, [(w, n) for w, n, _kind in cands]


#: Види кандидата — звідки він узявся в рядку.
#:
#: 🔴 Вид потрібен не для звіту, а для СУДУ: далека склейка (`glue2`/`glue3`)
#: поводиться інакше за решту — вона перетинає поріг `partial_ratio` самою
#: довжиною хвоста й тягне бал вікна на голову, якої в збігу немає. Судити її
#: тими самими правилами, що й цілий токен, означає піднімати сміття над
#: правдою. Доти вид відновлювали здогадом по сепаратору в слові.
KIND_TOKEN = "tok"
KIND_PAIR = "pair"
KIND_TRIPLE = "triple"
KIND_GLUE = "glue"          # + номер `back`: glue1, glue2, glue3
FAR_KINDS = ("glue2", "glue3")


def page_candidates_full(lines: list[str]
                         ) -> Iterator[tuple[int, str, list[tuple[str, str, str]]]]:
    """Рядки сторінки → кандидати на збіг із ВИДОМ (форма без номера початку)."""
    for no, raw, cands in page_candidates_src(lines):
        yield no, raw, [(w, n, kind) for w, n, kind, _src in cands]


def page_candidates_src(lines: list[str]
                        ) -> Iterator[tuple[int, str, list[tuple[str, str, str, int]]]]:
    """Рядки сторінки → кандидати з видом І номером рядка, де слово ПОЧИНАЄТЬСЯ.

    Для токена, пари й трійки початок — сам рядок; для склейки переносу — рядок
    першої половини (`glue1` — сусідній, `glue2`/`glue3` — той, що за 2-3
    рядки з токенами вище). Один дім на весь застосунок.

    🔴 Виділено з побудови індексу, бо цих правил склейки потребують два
    читачі: індекс пошуку (гуртом) і розбір знайденого хіта (одна сторінка,
    щоб назвати саме те слово, яке збіглося). Друга копія правил розійшлася б
    із першою тихо — і пошук почав би знаходити не те, що вміє пояснити.

    ⚠ Стан переносів (`prev_toks`) живе В межах сторінки: перенос через
    останній рядок аркуша на перший рядок наступного не буває, а якби ми його
    допустили, склейка йшла б через розворот.
    """
    prev_toks: list[tuple[str, int]] = []   # (хвіст, номер рядка) — для переносів
    for ln_no, raw in enumerate(lines, 1):
        toks = _TOKEN_RE.findall(raw)
        # ⚠ окремий фільтр «рядків-огризків» тут не потрібен — перевірено
        # заміром 2026-07-31, щоб наступний не пішов тим самим хибним
        # шляхом. На порожньому звороті сегментація ріже волокна паперу як
        # рядки, і декод віддає «с / и / св / 1 ; 7 / сащъ». Таких рядків
        # у корпусі 23.7%, і виглядають вони як явне джерело хибних збігів,
        # але кандидатів з них майже не виходить: одиночний токен береться
        # від 4 літер, пара — від 6 сумарно, тож огризок і так відсіюється
        # довжиною. Спроба глушити їх явно прибрала 0.1% кандидатів і
        # нуль хітів на восьми контрольних запитах (рід, Ярошинські,
        # М'ястківка, Ігнатків, Kowalski, Szczurowski).
        # 🔴 А глушити такий рядок цілком (разом із хвостом у `prev_toks`)
        # прямо шкідливо: у вузькій колонці перша половина прізвища буває
        # сама в огризку («doi» / «szczynskiego»), і на ф.792-1-16 такий
        # варіант з'їв три склейки роду.
        cands: list[tuple[str, str, str, int]] = []
        # 🔴 Прізвище, розірване переносом через рядок. У вузьких колонках
        # метрик це норма: «…Teodor Sikor» / «ski z odnodworką»
        # (костел ф.685, 1847, єдиний підтверджений латинський хіт роду).
        # Цілого слова в тексті не існує, тому пошук по повній формі мовчить
        # при будь-якій якості HTR — 43-50 балів проти порогу 78.
        #
        # 🔴🔴 вікно, А не сусідній рядок (2026-07-29). Сегментація табличного
        # бланку зшиває колонки в один рядок, тож половинки прізвища
        # розповзаються: на еталоні 685-3-106_0273 «Dolsz» стоїть у рядку 31,
        # а «czynski» — аж у 33. Склейка лише з попереднім рядком той запис
        # пропускала (перевірено на бойовому виводі всіх версій Скриби).
        # ⚠ Далекі склейки суворіші за сусідню. Через рядок-два половинки
        # злітаються вже не за законом переносу, а випадково, тож уламок в
        # одну-дві літери («d» + «Jaroszynkim») дає хибний бал на самому лише
        # сусідньому слові. Для back≥2 вимагаємо, щоб обидві частини були
        # осмислені; сусідній рядок лишається як був — там 39% знахідок.
        for back, (pt, pt_ln) in enumerate(reversed(prev_toks), 1):
            if not toks or len(pt) + len(toks[0]) < 7:
                continue
            if back >= 2 and (len(pt) < 3 or len(toks[0]) < 3):
                continue
            # 🔴 …і не склеюємо два ПОВНИХ слова через рядок: це вже не перенос,
            # а хімера, яка бере поріг `partial_ratio` самою довжиною хвоста й
            # дістає бал вікна на голову, якої в збігу немає. Заміряно: знімає
            # 18% кандидатів і 10 сторінок шуму, не втрачаючи жодного аркуша
            # роду з еталона (`WHOLE_WORD`).
            if back >= 2 and len(pt) >= WHOLE_WORD and len(toks[0]) >= WHOLE_WORD:
                continue
            sep = "-" if back == 1 else f"-{back}⏎"
            cands.append((f"{pt}{sep}{toks[0]}", _norm(pt + toks[0]),
                          f"{KIND_GLUE}{back}", pt_ln))
        for i, t in enumerate(toks):
            if len(t) >= 4:
                cands.append((t, _norm(t), KIND_TOKEN, ln_no))
            # прізвище часто розірване пробілом («Lubkow skiego») — клеїмо пару
            if i + 1 < len(toks) and len(t) + len(toks[i + 1]) >= 6:
                pair = t + toks[i + 1]
                cands.append((f"{t} {toks[i + 1]}", _norm(pair), KIND_PAIR, ln_no))
            # Kraken на невідомих довгих словах іноді рве їх на 3 фрагменти
            # («Siko rski» замість «Sikorski») — пара тоді все ще
            # шум (найкращий склеєний уламок ~65-70), лише трійка виявляє
            # слово. Гард на довжину кожного фрагмента — інакше комбінаторно
            # клеїмо випадкові сусідні слова нормальної прози.
            if (
                i + 2 < len(toks)
                and len(t) <= 8 and len(toks[i + 1]) <= 8 and len(toks[i + 2]) <= 8
                and len(t) + len(toks[i + 1]) + len(toks[i + 2]) >= 9
            ):
                triple = t + toks[i + 1] + toks[i + 2]
                cands.append((f"{t} {toks[i + 1]} {toks[i + 2]}", _norm(triple),
                              KIND_TRIPLE, ln_no))
        if toks:
            prev_toks.append((toks[-1], ln_no))
            del prev_toks[:-LINE_BREAK_WINDOW]
        if cands:
            yield ln_no, raw, cands


def query_stems(q: str, *, given: bool = True, folk: bool = False, profile: bool = True,
                family: str = "") -> dict[str, Any]:
    """Стеми запиту, як їх шукає `search`: набране, гніздо імен, написання роду.

    Повертає `stems`, `origin` (стем → звідки), `asked` (набране), `whose`
    (чиє написання підмішано), `fam` (профіль роду або None), `profile_broken`
    (чому файл профілів не читається; "" — читається) — або `error`.
    """
    stems = [_norm(w) for w in _TOKEN_RE.findall(q) if len(w) >= 3]
    stems = [s for s in stems if len(s) >= 3]
    if not stems:
        return {"error": "закороткий запит"}
    # 🔴 Набране людиною лишається окремим числом. Знаменник «шукали ось цим»
    # після розширення перестає збігатися з тим, що набрали, і без обох чисел
    # нуль читається не про те: «не знайшлось по п'яти написаннях» і «не
    # знайшлось по одному» — різні відповіді.
    asked = list(stems)
    origin: dict[str, str] = dict.fromkeys(stems, NAMES.ORIGIN_QUERY)
    if given or folk:
        stems, origin = NAMES.expand_stems(stems, given=given, folk=folk)
    # 🔴 Написання прізвища з профілю простору. Профіль знає 10-13 форм, людина
    # набирає одну; доти жодна з решти в пошук не потрапляла. Два з семи
    # реальних спотворень декоду переходять поріг ЛИШЕ завдяки їм.
    whose = ""
    fam = None
    from nyshporka.core import profile as PROF

    if family:
        try:
            fam = PROF.resolve(family)
        except PROF.ProfileError as exc:
            return {"error": str(exc)}
    elif profile:
        with contextlib.suppress(Exception):
            fam = PROF.family_for_query(q)
    broken = ""
    if profile or family:
        forms, whose = PROF.forms_for_query(q, prof=fam if family else None)
        if forms:
            stems, origin = NAMES.add_stems(stems, origin, forms,
                                            NAMES.ORIGIN_PROFILE)
        # Побитий файл профілів інакше неможливо відрізнити від «запит не про
        # рід»: обидва дають порожнє `whose`.
        broken = PROF.config_problem()
    return {"stems": stems, "origin": origin, "asked": asked, "whose": whose, "fam": fam,
            "profile_broken": broken}


def search(q: str, name: str | Sequence[str] | None = None, thresh: int = 78,
           limit: int = 200, context: int = 0, *,
           given: bool = True, folk: bool = False,
           rank: bool = True, profile: bool = True,
           anchors: bool = False, family: str = "",
           record: bool = False, with_terms: Sequence[str] = (),
           narrow: Any = None) -> dict[str, Any]:
    """Fuzzy-пошук по текстах прогонів. `name=None` — по всіх справах.

    `narrow` (`search.narrow.Narrow`) — рік і/або архів: область звужується до
    справ у фільтрі (ValueError, якщо не лишилось жодної).

    `context` — скільки рядків сусідства додати до кожного хіта (0 = без них).
    Вікно розсувне (`line_window`) і, якщо у справи є прогін другим рушієм,
    несе ще й його читання того самого рядка: збіг голосів означає надійне
    читання, розбіжність — що ознака в пікселях і судити має око.

    `given` — розкривати гніздо написань імені з довідника (`records.names`).
    `folk` — додавати ще й побутових двійників; за замовчуванням вимкнено, бо
    зв'язок там біографічний, а не орфографічний.
    `rank` — опускати вниз те, що профіль пояснює чужим словом (`search.rank`).
    Саме опускати: жоден кандидат не зникає.
    `profile` — додавати написання прізвища з профілю простору, коли запит саме
    про це прізвище.
    `anchors` — ще й канал імен: рядки, де ім'я й по батькові роду стоять поруч.
    Окремим списком, не домішується до прізвищних хітів.
    `family` — чий рід шукаємо, ім'я профілю з файла. Порожньо — рід, написанням
    якого є запит (`profile.family_for_query`), серед усіх профілів, не лише
    активного. Від роду беруться написання, правила рангу, якорі й ознаки запису.
    `record` — канал запису (`search.record`): ознаки родини, зведені в межах
    одного запису через усі колонки. Як і якорі — лише в межах справи.
    `with_terms` — слова-ознаки від людини (`--with`) для каналу запису: ім'я з
    довідника чи прізвище, ще по ознаці на слово. Лише разом з `record`.

    🔴 Контекст рахується лише для показаних хітів, після зрізу за `limit`.
    Інакше на справі з тисячею збігів кожен пошук читав би тисячу сторінок
    заради вікон, які ніхто не побачить.
    """
    qs = query_stems(q, given=given, folk=folk, profile=profile, family=family)
    if qs.get("error"):
        return {"hits": [], "cases": 0, "error": qs["error"]}
    stems, origin, asked = qs["stems"], qs["origin"], qs["asked"]
    whose, fam = qs["whose"], qs["fam"]
    profile_broken = str(qs.get("profile_broken") or "")
    from nyshporka.core import progress as P
    from nyshporka.search import decode as D

    scope = runs_for_scope(name or "")
    if narrow is not None:
        from nyshporka.search import narrow as NR

        scope = NR.apply(scope, narrow)
    rows = scope["rows"]
    names = [r["name"] for r in rows]
    # 🔴 Індекс однієї справи збирається на місці — це секунди, і людина
    # просила саме цю справу. Індекс усього корпусу — чверть години, і робити
    # це мовчки всередині запиту означає повісити застосунок.
    budget = len(names) if scope["kind"] != "all" else D.INLINE_BUILD
    # 🔴 Стор, а не gzip-індекс, щойно він покриває область не гірше. Заміряно
    # 07.09.2026: той самий свіп по одній справі — 0.6 с проти 4 с, по
    # корпусу — секунди проти хвилини, з якої 52 с ішло на розпакування.
    # Фолбек лишається на час, поки стор доганяє корпус: інакше перший день
    # після появи стору пошук по всьому прочитаному показував би нуль зі
    # знаменником «1294 прогони поза пошуком».
    from nyshporka.search import store as ST

    backend = "gzip"
    backend_why = ""
    if ST.exists():
        try:
            st_stale = ST.stale_count(names)
            # gzip-індекс питається лише тоді, коли стор сам відстає: на корпусі
            # це два `stat` на кожен із 16 тис. прогонів — ~2 с перед кожним
            # пошуком, щоб порівняти з нулем (замір 22.10.2026).
            # 🔴 І лише гуртом: поштучно кожен прогін наново читав стан власників —
            # 200 с мовчанки на 61 тис. прогонів, коли стор відстав на 82; гуртом
            # 5 с (замір 29.12.2026, відгук порталу 63).
            if st_stale <= budget or st_stale <= D.stale_count(names):
                backend = "store"
        except RuntimeError as exc:
            # Стор чужої схеми: не зносити, не падати — gzip і сказати вголос.
            backend_why = str(exc)
    dropped: list[str] = []
    if backend == "store":
        # 🔴 Фрагменти стема в стор не йдуть. Профіль тримає голови й хвости
        # переносу («doli-», «scinskii», «doli- scinskii») для каналу, що клеїв
        # їх сам; стор уже має склейки серед кандидатів, а хвіст «щинскій» як
        # самостійний стем збігається на 100 з кожним «-щинскій» у книзі:
        # заміряно на 230-1-13 — 2113 хітів, верхівка суцільно чужа.
        # Суфіксне правило — лише для написань із профілю (голови й хвости
        # переносу); набране й гніздо імен з довідника не чіпаються: «Ганна»
        # розкривалась у «anna», і саме її суфіксне правило викидало.
        stems, dropped = ST.whole_stems(
            stems, keep=[s for s in stems if origin.get(s) != NAMES.ORIGIN_PROFILE])
        try:
            got = ST.sweep(stems, names, thresh=thresh, build_budget=budget,
                           progress=P.report, cancel=P.stopped)
        except RuntimeError as exc:
            backend, backend_why = "gzip", str(exc)
            got = D.sweep(stems, names, thresh=thresh, build_budget=budget,
                          cancel=P.stopped)
    else:
        got = D.sweep(stems, names, thresh=thresh, build_budget=budget,
                      cancel=P.stopped)
    raw_hits = D.lyshe_imena(got["hits"], stems, origin, thresh)
    # 🔴 Склейка переносу й прямий збіг на тому самому рядку — один запис.
    glue_fold = fold_glue_hits(raw_hits)
    # 🔴 Ранг ставиться ДО зрізу за `limit`. Інакше службовий формуляр і сусідній
    # рід лишались би на верхівці, а знахідка — за межею показаного: замір
    # приватного конвеєра дає 60 сильних кандидатів, у яких три верхні місця за
    # балом займає рубрика книги, а самого роду немає жодного.
    rul = RANK.rules(fam) if rank else RANK.EMPTY
    ranked = RANK.mark(raw_hits, rul)
    # Вид збігу — до сортування: він і порядок, і розклад числа «знайдено».
    matches = RANK.classify(raw_hits, thresh)
    raw_hits.sort(key=RANK.sort_key)
    shown = raw_hits[:limit]

    # Рушій кожного прогону — щоб у результатах було видно, хто знайшов. Це і є
    # робочий бік симбіозу: у тримовній справі один аркуш ловить Скриба, сусідній
    # Писар, і за міткою одразу ясно, кому з них вірити на цьому письмі.
    #
    # ⚠ Читається лише для показаних: мета кожного прогону — окремий файл, і на
    # корпусі це тисяча читань заради поля, яке побачать у двадцяти рядках.
    # 🔴 Справа хіта — з переліку прогонів, а не з імені теки. Ім'я прогону не є
    # адресою справи, і доти, доки хіт не ніс ключа, кожен споживач добудовував
    # його сам: гортач слав у облік `h.name` і діставав нормативну відмову, а
    # колонка «шифра» в таблиці показувала назву теки. Ключ народжується тут
    # один раз — і фікції зникають в обох місцях одразу.
    by_run = {r["name"]: r for r in rows}
    engines: dict[str, tuple[str, str, str, list[str]]] = {}
    for h in shown:
        nm = h["name"]
        if nm not in engines:
            m = load_meta(nm) or {}
            engines[nm] = (run_engine(m), m.get("script") or "",
                           run_engine_id(m), run_engine_ids(m))
        eng, scr, eid, eids = engines[nm]
        row = by_run.get(nm) or {}
        h["case_key"] = (row.get("case_key") or "").strip()
        h["shifra"] = row.get("shifra") or ""
        # 🔴 всі рушії прогону, а не один. Прогін двома голосами пише обидві
        # моделі одним полем через «+», і `run_engine_id` віддає з них перший:
        # на теці Дяка мітка виходила «pysar», тобто читання приписувалось не
        # тій моделі. Канал «два голоси» ключується саме цією міткою, тож
        # помилка тут тиха й перевертає висновок про надійність рядка.
        h["engine_ids"] = eids
        # 🔴 два номери того самого рядка, і це не дублювання.
        # `line_no` — номер для людини, з одиниці, як у редакторі; його
        # показує таблиця хітів. `line_index` — індекс рамки в
        # `.lines.json`, з нуля, і саме його чекає гортач.
        #
        # Доти, доки поле було одне, кнопка 👁 у пошуку передавала
        # людський номер туди, де ждали індекс, — і показувала сусідній
        # рядок. Гірше за відсутність кнопки: вона зроблена рівно заради
        # «виявити ≠ перевірити», а віддавала оку не той рядок, який
        # знайшла машина, з тим самим виглядом правильної відповіді.
        h["engine"], h["script"], h["engine_id"] = eng, scr, eid
        # 🔴 Звідки взявся стем, яким знайдено. Хіт по набраному й хіт по
        # двійнику з довідника виглядають однаково, а важать по-різному: другий
        # ще треба звірити з тим, що людина шукала саме цю особу.
        h["stem_origin"] = origin.get(str(h.get("stem") or ""),
                                      NAMES.ORIGIN_QUERY)
    _resolve(shown, anchor=True)
    fold_shown_collisions(shown, glue_fold)
    if context:
        _add_context(shown, side=context)
    phantom_n, blind = mark_phantoms(shown)
    # 🧾 Слід свіпу — щоб наступна сесія знала, чим справу вже шукали. Пишеться
    # лише в межах справи: свіп по корпусу не належить жодній із них.
    before: list[dict[str, Any]] = []
    stale_before: list[dict[str, Any]] = []
    if scope["key"]:
        from nyshporka.search import trace as TRACE

        models = [m for r in rows for m in (r.get("engine_ids") or [])]
        # 🔴 Читаємо ДО запису: інакше «чим шукали раніше» містило б цей самий
        # запит, і кожен свіп підтверджував би сам себе.
        before = TRACE.of(scope["key"])
        stale_before = TRACE.stale(scope["key"], models)
        # 🔴 Спинений свіп справу не прочесав: його нуль записався б як «шукали
        # по всіх сторінках», затер би повний запис того самого запиту, і
        # `coverage --unsearched` сховав би справу.
        if not got.get("cancelled"):
            TRACE.note(scope["key"], q=q, thresh=thresh, hits=len(raw_hits),
                       pages=unique_pages(rows), models=models,
                       channels=["surname"] + (["anchor", "couple"] if anchors else [])
                       + (["record"] if record else []))
    elif scope.get("kind") == "cases" and scope.get("keys") and not got.get("cancelled"):
        # 🧾 Перелік справ (повторений `--case`, відбір за роком чи архівом)
        # прочесано каналом прізвища ЦІЛКОМ — кожна названа справа. Без сліду
        # наступна сесія бачила їх «не шуканими» й шукала знову (07.12.2026:
        # 767 справ тижня, `coverage` після проходу показував старі дати).
        # Корпус (`kind="all"`) слід не пише: він не називав жодної справи.
        _trace_cases(scope, raw_hits, q=q, thresh=thresh)
    # ⚓ Другий канал іде ОКРЕМИМ списком, а не домішується до першого. Прізвищний
    # нуль мусить лишитись прізвищним нулем: «не знайшлось прізвища, зате поруч
    # стоять наші імена» — це дві різні відповіді, і зливати їх означає втратити
    # обидві. Так само рахує їх і приватний конвеєр.
    anchor: dict[str, Any] = {"on": bool(anchors)}
    if anchors:
        from nyshporka.search import anchors as A

        y1, y2 = case_years(scope["key"]) if scope["key"] else (None, None)
        keys = A.keys(y1, y2, prof=fam)
        found = [] if keys.empty else anchor_hits(rows, keys)
        anchor.update({"hits": found[:limit], "total": len(found),
                       "given": list(keys.given), "patronymic": list(keys.patronymic),
                       "people": keys.people, "undated": keys.undated,
                       "years": list(keys.years) if keys.years else [],
                       "canon_problems": list(keys.canon_problems)})
    # 💍 Подружжя канону в одному записі: чотири слова замість двох, тож видача —
    # одиниці, а не тисячі рядків каналу імен.
    couple: dict[str, Any] = {"on": bool(anchors)}
    if anchors:
        from nyshporka.search import couples as CP

        y1, y2 = case_years(scope["key"]) if scope["key"] else (None, None)
        couple.update(CP.scan(rows, [c for c in CP.from_canon(fam) if c.fits(y1, y2)],
                              limit=limit))
        by_name = {r["name"]: r for r in rows}
        for h in couple["hits"]:
            row = by_name.get(h["name"]) or {}
            h["case_key"] = (row.get("case_key") or "").strip()
            h["shifra"] = row.get("shifra") or ""
    # 🏠 Третій канал — теж окремим списком і з тієї самої причини. Він дивиться
    # не на рядок, а на запис: ознаки родини з різних колонок одного запису.
    rec: dict[str, Any] = {"on": bool(record)}
    if record:
        from nyshporka.search import record as REC

        y1, y2 = case_years(scope["key"]) if scope["key"] else (None, None)
        ts = REC.terms(fam, q, y1, y2, with_terms=with_terms)
        got_rec = REC.scan(rows, ts, limit=limit)
        by_run = {r["name"]: r for r in rows}
        for h in got_rec["hits"]:
            row = by_run.get(h["name"]) or {}
            h["case_key"] = (row.get("case_key") or "").strip()
            h["shifra"] = row.get("shifra") or ""
        rec.update(got_rec)
        rec.update({"people": ts.people, "undated": ts.undated,
                    "years": list(ts.years) if ts.years else []})
    return {"hits": shown, "total": len(raw_hits), "cases": got["scanned"],
            # 🔴 Із чого складається «знайдено»: 296 тис. на «Ярошинський»
            # виглядали як відповідь, а дві третини з них — стем усередині
            # чужих слів. Число без розкладу читається як «майже всюди».
            "matches": matches,
            "stems": stems, "stems_asked": asked,
            "stems_added": [s for s in stems if origin.get(s) != NAMES.ORIGIN_QUERY],
            "folk": bool(folk), "thresh": thresh,
            # Скільки хітів опущено вниз і за що. Числа їдуть у знаменник:
            # «нічого не позначено» і «правил немає» — різні відповіді.
            "ranked": ranked, "rank_rules": len(rul.rank_down),
            "rank_confusers": len(rul.confusers),
            "rank_dead": list(rul.dead), "rank_broken": list(rul.broken),
            # Чиї написання підмішано. Порожньо — профіль не впізнав запит
            # своїм, і це теж відповідь: шукали лише набраним.
            "profile_of": whose, "anchor": anchor, "couple": couple, "record": rec,
            # Чому профіль не допоміг, коли причина — побитий файл, а не запит.
            "profile_broken": profile_broken,
            "family": ({"name": fam.name, "display": fam.display or fam.name}
                       if fam is not None else None),
            # Чим цю справу вже шукали. `stale` — записи іншими моделями: вони
            # виглядають як зроблена робота, а зроблені гіршим рушієм.
            "searched_before": before, "searched_stale": stale_before,
            # 🔴 Знаменник їде звідси ж, із тих самих прогонів, у яких шукали.
            # Порахований окремо, він щоразу розходився з чисельником —
            # див. `runs_for_scope`.
            "pages": unique_pages(rows), "runs_scoped": len(rows),
            "scope": scope["kind"], "scope_key": scope["key"],
            "scope_shifra": scope["shifra"], "narrow": scope.get("narrow") or {},
            # 🔴 Знаменник індексу, а не лише прогонів. Прочесане й наявне —
            # різні числа доти, доки індекс не догнав корпус, і нуль на
            # частковому індексі означає зовсім не те, що нуль на повному.
            "runs_total": got["runs"], "unindexed": got["unindexed"],
            # 🔴 Пошук спинили посеред роботи: перелік і знаменник обрізані.
            # Без цього прапорця частковий свіп виглядав би повною відповіддю.
            "stopped": bool(got.get("cancelled")),
            # Чим прочесано: стор чи gzip-індекс. Нуль на частковому сторі й
            # нуль на повному gzip-індексі — різні відповіді.
            "backend": backend, "backend_why": backend_why,
            # Скільки прогонів узято з кешу свіпів стору, скільки пораховано
            # зараз; чи кандидати стору зроблені чинними правилами.
            "cache": {"runs": int(got.get("cached") or 0),
                      "computed": int(got.get("computed") or 0),
                      # Скільки прогонів звузив передфільтр Tantivy (`search.fastidx`).
                      "fast": int(got.get("fast_runs") or 0)} if backend == "store" else None,
            "rules_stale": bool(got.get("rules_stale")),
            # Які написання профілю не пішли в стор і чому — див. `whole_stems`.
            "stems_dropped": dropped,
            # Сторінки ВСІХ хітів понад порогом, а не лише показаних: самоперевірці
            # й журналу потрібен саме цей знаменник, і без нього `find` робив
            # другий повний пошук лише заради нього.
            "hit_pages": sorted({(h["name"], h["page"]) for h in raw_hits}),
            "phantom": phantom_n, "phantom_blind": blind,
            # Скільки хітів-склейок злито з рядком початку слова (див. `fold_glue_hits`).
            "glue_fold": glue_fold}


#: Вікно (у рядках), у якому два хіти однієї сторінки можуть мати спільний
#: початок слова: склейка сягає на `LINE_BREAK_WINDOW` рядків із токенами вгору,
#: а порожні рядки між ними вікно подовжують — звідси запас.
FOLD_NEAR = LINE_BREAK_WINDOW + 5
#: Стеля сторінок, які зведення читає наперед. Понад неї воно не робиться, і
#: `glue_fold.skipped` каже про це вголос: мовчазне недозведення — це тихо
#: завищені лічильники.
FOLD_MAX_PAGES = 30_000


def _hit_cands(lines: list[str], want_lines: set[int]
               ) -> dict[int, list[tuple[str, str, str, int]]]:
    """Кандидати лише потрібних рядків сторінки (з видом і рядком початку)."""
    out: dict[int, list[tuple[str, str, str, int]]] = {}
    last = max(want_lines, default=0)
    for ln, _raw, cands in page_candidates_src(lines):
        if ln in want_lines:
            out[ln] = cands
        if ln >= last:
            break
    return out


def _cand_of(cands: list[tuple[str, str, str, int]], want: str
             ) -> tuple[str, str, str, int] | None:
    return next((c for c in cands if c[1] == want), None)


def fold_glue_hits(hits: list[dict[str, Any]]) -> dict[str, Any]:
    """Злити хіти-склейки з рядком, де слово ПОЧИНАЄТЬСЯ. Змінює `hits` на місці.

    🔴 Склейка «кінець рядка + початок наступного» знаходиться на наступному
    рядку, а слово стоїть на попередньому — і той самий попередній рядок зазвичай
    є у видачі ще й прямим хітом. Без зведення один запис рахувався двічі
    (замір на Коваленку: 3540 «рядків» → 2200 після зведення; на Соколовському
    8143 → 4542). Тут для кожного хіта-склейки визначається рядок початку, і
    склейка, що збіглась з іншим хітом того ж рядка, зникає з видачі, а в
    пережилого лишається слід у `folded` (рядок продовження, слово, вид, бал) і
    старі номери в `legacy_line_nos` — за ними вердикти, поставлені «на
    наступному рядку», знаходять свій рядок (див. `textops.sheet`).

    Правила: якщо на рядку початку є прямий хіт (токен, пара, трійка) —
    лишаються ВСІ прямі, склейки йдуть у `folded`; якщо прямих немає, лишається
    найсильніша зі склейок. Прямі між собою не зводяться: це інший облік, його
    не чіпаємо.

    ⚠ Читає лише сторінки, на яких є два хіти ближче за `FOLD_NEAR` рядків:
    склейка без сусідки колізії не дає, її рядок початку виставить `_resolve`
    при показі. Тому лічильник звичайно точний, а не лише показаного.
    """
    by_page: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for h in hits:
        by_page.setdefault((h["name"], h["page"]), []).append(h)
    todo: list[tuple[str, str]] = []
    for key, hs in by_page.items():
        nos = sorted(int(h["line_no"]) for h in hs)
        if any(b - a <= FOLD_NEAR for a, b in itertools.pairwise(nos)):
            todo.append(key)
    rep: dict[str, Any] = {"pages": len(todo), "folded": 0, "skipped": False, "late": 0,
                           "total_exact": True}
    if len(todo) > FOLD_MAX_PAGES:
        # Дешевий шлях для широкої видачі (корпус: ~155 тис. сторінок з сусідніми
        # хітами): зведення не робиться, `total` — ВЕРХНЯ межа (склейки й прямі
        # хіти одного слова ще не злиті), а видачу чистить `fold_shown_collisions`.
        rep["skipped"] = True
        rep["total_exact"] = False
        return rep
    drop: set[int] = set()
    for key in todo:
        hs = by_page[key]
        lines = list((read_page_text(key[0], key[1]) or {}).get("lines") or [])
        if not lines:
            continue
        cands = _hit_cands(lines, {int(h["line_no"]) for h in hs})
        groups: dict[int, list[tuple[dict[str, Any], tuple[str, str, str, int] | None]]] = {}
        for h in hs:
            c = _cand_of(cands.get(int(h["line_no"])) or [], str(h.get("norm") or ""))
            # 🔴 Норми, яких текстові правила не відтворюють (геометрична склейка
            # стору, `_geo_cands`: хвіст рядка + голова того, що під ним на
            # аркуші), — це слово, що стоїть на ЦЬОМУ рядку: рахуються прямими.
            # Без цього геосклейка й текстова склейка того самого слова лишались
            # двома записами (Коваленко 127-1012-2414: «Матѳемъ Кова-» двічі).
            src = c[3] if c is not None else int(h["line_no"])
            groups.setdefault(src, []).append((h, c))
        for members in groups.values():
            glue = [(h, c) for h, c in members if c is not None and c[2].startswith(KIND_GLUE)]
            if not glue:
                continue
            direct = [h for h, c in members if c is None or not c[2].startswith(KIND_GLUE)]
            if direct:
                keep, gone = direct, glue
            elif len(glue) > 1:
                best = max(glue, key=lambda m: float(m[0].get("score") or 0))
                keep, gone = [best[0]], [m for m in glue if m[0] is not best[0]]
            else:
                continue
            for g, c in gone:
                drop.add(id(g))
                rec = {"line_no": int(g["line_no"]), "matched": c[0], "kind": c[2],
                       "score": g.get("score"), "stem": g.get("stem")}
                for k in keep:
                    k.setdefault("folded", []).append(rec)
                    k.setdefault("legacy_line_nos", []).append(int(g["line_no"]))
    if drop:
        hits[:] = [h for h in hits if id(h) not in drop]
    rep["folded"] = len(drop)
    return rep


def fold_shown_collisions(shown: list[dict[str, Any]], rep: dict[str, Any] | None = None
                          ) -> int:
    """Страховка після `_resolve(anchor=True)`: склейка, що стала на рядок, де вже
    є інший показаний хіт, зливається з ним. Змінює `shown` на місці.

    Зведення до рангу не бачить пар, далших за `FOLD_NEAR`, чи сторінок понад
    `FOLD_MAX_PAGES`; тут довіряємо вже відомому рядку початку. Лічильник
    `total` це не виправляє (хіти поза показом не читались) — лише видачу.
    """
    at: dict[tuple[str, str, int], dict[str, Any]] = {}
    for h in shown:
        if "glue" not in h:
            at.setdefault((h["name"], h["page"], int(h["line_no"])), h)
    drop: set[int] = set()
    for h in shown:
        if "glue" not in h:
            continue
        k = (h["name"], h["page"], int(h["line_no"]))
        tgt = at.get(k)
        if tgt is None:
            at[k] = h
            continue
        drop.add(id(h))
        tgt.setdefault("folded", []).append({
            "line_no": h["glue"]["line_no"], "matched": h.get("matched"),
            "kind": h["glue"]["kind"], "score": h.get("score"), "stem": h.get("stem")})
        tgt.setdefault("legacy_line_nos", []).extend(h.get("legacy_line_nos") or [])
    if drop:
        shown[:] = [h for h in shown if id(h) not in drop]
    if rep is not None:
        rep["late"] = len(drop)
    return len(drop)


def _resolve(hits: list[dict[str, Any]], *, anchor: bool = False) -> None:
    """Дописати хітам сам рядок і слово, яке збіглося.

    🔴 Індекс тримає лише нормалізовані форми — саме тому він у двадцять разів
    менший за текст. Показане слово відновлюється тут, і лише для тих кількох
    рядків, які людина побачить: перебудувати кандидатів однієї сторінки
    коштує мілісекунди, а зберігати їх для всіх означало б утричі роздути
    індекс заради даних, що майже ніколи не читаються.

    ⚠ Кандидати рахує `page_candidates` — та сама функція, що будувала індекс.
    Друга копія правил склейки розійшлася б із першою тихо, і пошук почав би
    показувати не те слово, яким знайшов.
    """
    cands_of: dict[tuple[str, str], dict[int, list[tuple[str, str, str, int]]]] = {}
    text_of: dict[tuple[str, str], list[str]] = {}
    # Склейка рядка залежить лише від попередніх рядків, тож кандидатів сторінки
    # досить рахувати до останнього рядка з хітом: решта сторінки — даремна
    # робота (на серії ф.224 — половина часу всього `find`, замір 19.10.2026).
    last: dict[tuple[str, str], int] = {}
    for h in hits:
        key = (h["name"], h["page"])
        last[key] = max(last.get(key, 0), int(h["line_no"]))
    for h in hits:
        key = (h["name"], h["page"])
        if key not in cands_of:
            got = read_page_text(h["name"], h["page"]) or {}
            text_of[key] = list(got.get("lines") or [])
            page: dict[int, list[tuple[str, str, str, int]]] = {}
            for ln, _raw, cands in page_candidates_src(text_of[key]):
                page[ln] = cands
                if ln >= last[key]:
                    break
            cands_of[key] = page
        want = h.pop("norm", "")
        cands = cands_of[key].get(h["line_no"]) or []
        c = _cand_of(cands, want)
        h["matched"] = c[0] if c else want
        lines = text_of[key]
        idx = h["line_no"] - 1
        h["line"] = lines[idx] if 0 <= idx < len(lines) else ""
        # 🔴 Хіт-склейка стоїть на рядку ПРОДОВЖЕННЯ («…-Селенія»), а слово
        # починається вище («Коваленко» наприкінці попереднього рядка). Людині,
        # кропу й контексту потрібен рядок початку; рядок продовження — окремим
        # полем `glue`. Старий номер лишається в `legacy_line_nos`: вердикти
        # гортача ключені «прогін|сторінка|рядок», і поставлені на рядку
        # продовження читаються за ним як за запасним ключем.
        # ⚠ Лише для `search`: `near`/`follow` ідуть тим самим `_resolve`, але
        # їхній обрахунок прив'язаний до номера рядка збігу.
        if anchor and c and c[2].startswith(KIND_GLUE) and 1 <= c[3] < h["line_no"]:
            h["glue"] = {"kind": c[2], "line_no": h["line_no"], "line": h["line"]}
            h.setdefault("legacy_line_nos", []).append(h["line_no"])
            h["line_no"] = c[3]
            h["line_index"] = c[3] - 1
            h["line"] = lines[c[3] - 1] if c[3] - 1 < len(lines) else ""


def case_years(key: str) -> tuple[int | None, int | None]:
    """Роки справи: спершу реєстр, далі — те, що занесло око.

    🔴 Вікно якорів будується саме з них, тож джерело мусить бути названим. У
    реєстрі роки приходять із каталогу й сайдкарів, у сховищі сторінок — із
    того, що дослідник побачив на аркуші; друге точніше, але буває порожнім.

    ⚠ Числа-сміття відсіюються діапазоном: у полі «роки» аркуша трапляється
    все, що схоже на рік, включно з номером двору й сучасною датою.
    """
    lo: list[int] = []
    hi: list[int] = []
    with contextlib.suppress(Exception):
        from nyshporka.cases import db as CDB

        for row in CDB.query_rows(q=key, limit=5):
            if str(row.get("key") or "") != key:
                continue
            for fld, box in (("year_from", lo), ("year_to", hi)):
                got = row.get(fld)
                if isinstance(got, int) and 1400 <= got <= 2100:
                    box.append(got)
    with contextlib.suppress(Exception):
        from nyshporka.pagestore import store as PS

        case = PS.load_case(PS.resolve_case(key))
        if case is not None:
            seen = [y for note in case.pages.values()
                    for y in (note.years or []) if 1400 <= int(y) <= 2100]
            for rec in case.records:
                got = re.search(r"(1[4-9]\d\d|20\d\d)",
                                str(getattr(rec.date, "value", "") or ""))
                if got:
                    seen.append(int(got.group(1)))
            if seen:
                lo.append(min(seen))
                hi.append(max(seen))
    if not lo and not hi:
        return None, None
    return (min(lo) if lo else None), (max(hi) if hi else None)


def anchor_hits(rows: list[dict[str, Any]], k: Any) -> list[dict[str, Any]]:
    """Рядки, де ім'я й по батькові роду стоять поруч.

    ⚠ Читає ТЕКСТ прогонів, а не стиснений індекс: індекс тримає самі лише
    нормалізовані кандидати, а тут потрібен порядок токенів у рядку. Тому канал
    і живе в межах справи — на корпусі це було б перечитування всього декоду.
    """
    from nyshporka.search import anchors as A
    from nyshporka.search import store as ST

    out: list[dict[str, Any]] = []
    for row in rows:
        name = row["name"]
        # 🔴 Текст береться зі стору, коли він свіжий: обхід `.txt` теки прогону
        # коштував ~9 с на справу й суперечив усьому задуму стору.
        lines = list(_lines_for_anchors(name, ST))
        for i, t, nxt in A.scan_many([raw for _pg, _no, raw in lines], k):
            page, ln_no, raw = lines[i]
            pair = (t, nxt)
            out.append({"name": name, "page": page, "line_no": ln_no,
                        "line_index": ln_no - 1,
                        # 🔴 Канал названий у самому хіті. Знахідка за іменами
                        # важить інакше, ніж за прізвищем: вона каже «тут наші
                        # люди», а не «тут наше прізвище».
                        "channel": "anchor", "stem": " ".join(pair),
                        "stem_origin": "anchor", "matched": " ".join(pair),
                        "line": raw,
                        "case_key": row.get("case_key") or "",
                        "shifra": row.get("shifra") or ""})
    return out


def _lines_for_anchors(name: str, ST: Any) -> Iterator[tuple[str, int, str]]:
    """Рядки прогону для каналу якорів: зі стору, інакше з файлів."""
    if ST.exists() and ST.is_fresh(name):
        conn = ST.connect(readonly=True)
        try:
            rid = conn.execute("select id from runs where run=?", (name,)).fetchone()
            if rid:
                for pid, page in conn.execute(
                        "select id, page from pages where run_id=? order by id", (rid[0],)):
                    for i, raw in enumerate(ST._raw_lines(conn, int(pid)), 1):
                        if raw.strip():
                            yield str(page), i, raw
                return
        finally:
            conn.close()
    for page, ln_no, raw, _cands in _case_index(name):
        yield page, ln_no, raw


def mark_phantoms(hits: list[dict[str, Any]]) -> tuple[int, float]:
    """🪤 Позначити хіти, що стоять на сторінках без чорнила. НЕ прибирати.

    🔴 Позначка, а не фільтр, і це рішення. Той самий детектор спрацьовує на
    роздільному аркуші метричної книги, де три рядки великого письма лежать
    поверх водяного знака: рядки там зайві, а текст цінний. Викинувши сторінку,
    ми відібрали б у ока рівно те, заради чого воно й дивиться.

    ⚠ Рахуємо тільки для показаних хітів і по одному разу на прогін: детектор
    читає всю мету прогону, і на видачі з п'ятисот справ це були б п'ятсот
    зайвих читань заради позначки на десятку рядків.

    Повертає `(скільки позначено, найгірший `has_contrast`)`. Друге число —
    чесність самого детектора: на старих метах поля `contrast` немає, працює
    лише гілка `enhanced`, і детектор мовчки слабшає. Це треба друкувати, а не
    ховати: інакше «фантомів немає» читається як «сторінки чисті», хоч означає
    «нічим було перевірити».
    """
    cache: dict[str, dict[str, Any]] = {}
    marked, blind = 0, 1.0
    for h in hits:
        nm = h.get("name") or ""
        if nm not in cache:
            try:
                cache[nm] = phantom_pages(nm)
            except Exception:
                cache[nm] = {"pages": {}, "has_contrast": 1.0}
        rep = cache[nm]
        blind = min(blind, float(rep.get("has_contrast") or 0.0))
        info = (rep.get("pages") or {}).get(h.get("page") or "")
        if info:
            h["phantom"] = True
            h["phantom_why"] = info.get("why") or ""
            marked += 1
    return marked, round(blind, 2) if cache else 1.0


def _add_context(hits: list[dict[str, Any]], *, side: int) -> None:
    """Дописати кожному хіту вікно сусідів і читання другого голосу.

    Побратим шукається раз на прогін, а сторінка другого голосу читається раз
    на сторінку: на верхівці пошуку хіти йдуть купками по кілька з одного
    аркуша, і без кешу та сама сторінка перечитувалась би щоразу.
    """
    pairs: dict[str, str | None] = {}
    alt_pages: dict[tuple[str, str], list[str]] = {}
    own_len: dict[tuple[str, str], int] = {}
    for h in hits:
        nm, page, idx = h["name"], h["page"], h["line_index"]
        win = line_window(nm, page, idx, side=side)
        h["context"] = {"before": win["before"], "after": win["after"]}
        if nm not in pairs:
            pairs[nm] = voice_pair(nm)
        other = pairs[nm]
        if not other:
            continue
        key = (other, page)
        if key not in alt_pages:
            alt_pages[key] = list((read_page_text(other, page) or {}).get("lines") or [])
        alt = alt_pages[key]
        if (nm, page) not in own_len:
            own_len[(nm, page)] = len((read_page_text(nm, page) or {}).get("lines") or [])
        # 🔴 Рядок другого голосу беремо за тим самим індексом. Це коректно лише
        # тоді, коли обидва прогони ділять ті самі рамки рядків (спільний кеш
        # сегментації). Доти це припускалось без перевірки, а сторінка, яку
        # голос сегментував наново (інший кеш, дочитана окремо, рятунок), дає
        # інше число рядків — і «другий голос» показував сусідній рядок, що
        # гірше за його відсутність. Той самий критерій, що в `text ctx` і
        # `_geometry_for` стору: рівна кількість рядків.
        if len(alt) == own_len[(nm, page)] and 0 <= idx < len(alt):
            h["alt"] = {"run": other, "line": alt[idx]}
