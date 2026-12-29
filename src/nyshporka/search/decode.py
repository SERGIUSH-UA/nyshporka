"""🗂 Індекс декоду: пласкі кандидати на диску замість перебудови щоразу.

## Навіщо

Пошук прізвища по всьому прочитаному будував індекс наново при кожному запиті:
читав 919 МБ тексту, різав на токени, склеював переноси й пари, нормалізував
кожного кандидата. Заміряно на корпусі з 1142 прогонів (429 888 файлів):
**побудова 13 хв, зіставлення 3 хв, 22 ГБ памʼяті**, якби індекс лишався
цілим. Браузер на цей час переставав відповідати, а другий такий самий запит
коштував рівно стільки ж.

При цьому сам матчер дешевий: він порівнює короткі рядки, і rapidfuzz робить це
на C. Дорогою була саме підготовка — і вона повторювана: доки прогін не
перечитали, його кандидати ті самі.

## Що тут лежить

Один файл на прогін, `data/derived/decode_index/<прогін>.idx.gz`, рядками:

    <сторінка>\\t<номер рядка>\\t<норм1> <норм2> …

🔴 У файлі лише нормалізовані форми — те єдине, з чим працює зіставлення.
Показане слово (`matched`) і сам рядок відновлюються з `.txt` уже після того, як
хіт знайдено: таких рядків одиниці, а зберігати їх для всіх означало б утричі
роздути індекс заради даних, що майже ніколи не читаються.

🔴 Свіжість — штампом прогону, а не часом життя. Штамп той самий, що в кеші
сховища: `mtime` мети плюс кількість текстів. Прогін дочитали — індекс цієї
справи перебудується, решта лишиться. Кеш «на N хвилин» показував би щойно
прочитану сторінку як неіснуючу.

⚠ Індекс — похідне. Його можна видалити будь-коли: наступний пошук збере його
наново. Тому він і живе в `data/derived`, а не поруч із прогонами.
"""
from __future__ import annotations

import glob
import gzip
import hashlib
import os
import stat
import threading
from bisect import bisect_right
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

#: Версія формату. Змінилась розкладка кандидатів — старі файли треба
#: перебудувати, і найдешевший спосіб це зробити — не читати їх узагалі.
VERSION = 1

#: Роздільник кандидатів усередині рядка. Пробіл законний, бо нормалізована
#: форма пробілів не містить: `_squash` лишає їх лише в цілих реченнях, а сюди
#: приходять слова й склейки слів.
SEP = " "


def index_dir() -> Path:
    from nyshporka.core.workspace import workspace

    return workspace().derived / "decode_index"


def stamp_of(run: str) -> str:
    """Штамп свіжості прогону — два `stat`, без жодного обходу теки.

    🔴 Мета плюс сама тека. Раннер оновлює `_htr_meta.json` після кожної
    сторінки, а поява чи зникнення файлу міняє час теки — разом цього досить,
    щоб дочитаний прогін перебудував свій індекс.

    🔴 РОЗМІР мети — третя складова, і саме вона тут працює. `st_mtime_ns`
    називається в наносекундах, але роздільність дає файлова система: заміряно
    на NTFS — **0.34 мс**. У 300 повторах «дописали сторінку й оновили мету»
    mtime мети не змінювався 161 раз, mtime теки 261 раз, а весь штамп із двох
    часів — 161 раз, тобто в половині випадків. Тобто справу дочитали, а пошук
    цього не бачив — рівно та брехня, проти якої штамп і вигадали.
    Розмір безкоштовний (той самий `stat`) і від годинника не залежить: раннер
    дописує сторінку в `pages`, і мета РОСТЕ.

    ⚠ Саме `stat`, а не перелік `*.txt`: перелік означав би обхід теки на
    кожен прогін, тобто тисячу обходів на одне питання «чи зібрано індекс», —
    і питати про стан індексу стало б дорожче, ніж шукати.

    ⚠ Мета питається ОДНИМ `stat`, а не `is_file()` і ще раз `stat()`: той
    самий виклик відповідає і «чи це файл», і «який штамп». Головна питає штамп
    кожного прогону на кожне відкриття, тож зайвий `stat` множився на 4774
    прогони великого простору (замір 06.10.2026).
    """
    base = stamp_base(run)
    return base + _owners_suffix(run) if base else ""


def stamp_base(run: str) -> str:
    """Штамп мети й теки прогону — без частини власників (`stamp_of` без `|o:`)."""
    from nyshporka import htr_store as S

    d = S._case_dir(run)
    if d is None:
        return ""
    try:
        m = os.stat(d / "_htr_meta.json")
        if not stat.S_ISREG(m.st_mode):
            return ""
        return f"{m.st_mtime_ns:x}-{m.st_size:x}-{os.stat(d).st_mtime_ns:x}"
    except OSError:
        return ""


def _owners_suffix(run: str) -> str:
    """`|o:<відбиток>` для прогону плівки (`cases.owners`), інакше порожньо.

    🔴 Одна точка свіжості для зміни власника: розкладка, склейка, зняття,
    декларація чи новий прогін справи міняють, які сторінки плівки живі, а
    мета й тека прогону плівки лишаються ті самі. Без цього штампа стор і
    запасний індекс тримали б учорашню підмножину як свіжу. Решта прогонів
    (не плівки) суфікса не має — їхні штампи не змінились."""
    try:
        from nyshporka.cases import owners as OW

        return OW.stamp_suffix(run)
    except Exception:
        return ""


def stamps_of(runs: list[str]) -> dict[str, str]:
    """`stamp_of` для багатьох прогонів одним переліком кореня.

    Перелік кореня замінює `_case_dir` (його `is_dir` і розв'язання шляху):
    лишаються два `stat` на прогін — мета й тека — замість трьох.

    🔴 Час ТЕКИ — лише окремим `os.stat`, не з переліку. `DirEntry.stat()` на
    Windows бере відомості із запису в батьківській теці, а NTFS оновлює їх
    із запізненням: на щойно зміненій теці перелік показав старий час, `os.stat`
    — новий (пак 22.10.2026). Штамп із переліку розходився б із тим, що пише
    індексація (`stamp_of`), і прогін, який саме читається, виглядав би
    застарілим на кожному пошуку.
    """
    from nyshporka import htr_store as S

    # Без регістру, як файлова система Windows і `_case_dir`: «ABC» — та сама
    # тека, що «abc» (рецензія 22.10.2026).
    want: dict[str, list[str]] = {}
    for r in runs:
        if r and not r.startswith("."):
            want.setdefault(os.path.normcase(r), []).append(r)
    out = dict.fromkeys(runs, "")
    if not want:
        return out
    root = S._ROOT_RESOLVED.get(str(S.htr_root()))
    if root is None:
        root = S._ROOT_RESOLVED[str(S.htr_root())] = S.htr_root().resolve()
    try:
        it = os.scandir(root)
    except OSError:
        return out
    seen: set[str] = set()
    metas: dict[str, str] = {}
    with it:
        for e in it:
            key = os.path.normcase(e.name)
            names = want.get(key)
            if not names:
                continue
            seen.add(key)
            try:
                if not e.is_dir():
                    continue
                m = os.stat(os.path.join(e.path, "_htr_meta.json"))
                if stat.S_ISREG(m.st_mode):
                    st = (f"{m.st_mtime_ns:x}-{m.st_size:x}-"
                          f"{os.stat(e.path).st_mtime_ns:x}")
                    for r in names:
                        out[r] = st
                        metas[r] = f"{m.st_mtime_ns:x}-{m.st_size:x}"
            except OSError:
                continue
    # Частина власників — тим самим рядком, що поштучно (`stamp_of`).
    try:
        from nyshporka.cases import owners as OW

        suf = OW.stamp_suffixes([r for r in runs if out.get(r)], metas)
    except Exception:
        suf = {}
    for r, tail in suf.items():
        if out.get(r):
            out[r] += tail
    # 🔴 Чого перелік не знайшов — питається поштучно, як у `stamp_of`, тобто
    # самою файловою системою. `normcase` знімає регістр лише на Windows, а APFS
    # на macOS теж без регістру (і без різниці NFC/NFD): «проба-верх» поштучно
    # знаходив теку «Проба-Верх», а гуртом (від `BULK_RUNS`) — ні, і штампи
    # розходились. Чого немає зовсім — один невдалий `stat`.
    for key, names in want.items():
        if key not in seen:
            for r in names:
                out[r] = stamp_of(r)
    return out


def _run_dir(run: str) -> Path | None:
    from nyshporka import htr_store as S

    d = S._case_dir(run)
    if d is None or not (d / "_htr_meta.json").is_file():
        return None
    return d


#: Довжина дайджесту штампа в імені файлу індексу (шістнадцяткових знаків).
DIGEST_LEN = 12


def _digest(stamp: str) -> str:
    """Коротке ім'я штампа для імені файлу."""
    return hashlib.blake2b(stamp.encode("utf-8"), digest_size=DIGEST_LEN // 2).hexdigest()


def index_path(run: str, stamp: str = "") -> Path:
    """Шлях індексу. штамп У імені, і це не косметика.

    🔴 Свіжість перевіряється існуванням файлу — тобто одним `stat`, — а не
    відкриттям архіву заради першого рядка. На корпусі це різниця між «стан
    індексу видно одразу» і «питання про стан коштує секунди».

    ⚠ Ім'я прогону — вже безпечне ім'я теки (`reports/htr/<run>`), тож окремої
    санітизації не треба: якби воно було небезпечним, теки прогону не існувало б.
    """
    st = stamp or stamp_of(run)
    return index_dir() / _index_name(run, st)


def _index_name(run: str, stamp: str) -> str:
    """Ім'я файлу індексу — одне правило для шляху й для звірки з переліком теки."""
    return f"{run}.{_digest(stamp)}.v{VERSION}.idx.gz"


def is_fresh(run: str) -> bool:
    """Чи індекс цього прогону відповідає тому, що на диску."""
    st = stamp_of(run)
    return bool(st) and index_path(run, st).is_file()


def build(run: str) -> int:
    """Зібрати індекс одного прогону. Повертає, скільки рядків у ньому.

    🔴 Кандидати беруться з `htr_store._case_index`, а не рахуються тут наново.
    Правила склейки (перенос через рядок, пара, трійка) вистраждані замірами й
    задокументовані там; друга їх копія розійшлася б із першою тихо, і пошук
    почав би знаходити не те, що вміє знаходити гортач.
    """
    from nyshporka import htr_store as S

    stamp = stamp_of(run)
    if not stamp:
        return 0
    index = S._case_index(run)
    path = index_path(run, stamp)
    path.parent.mkdir(parents=True, exist_ok=True)
    # pid і потік у назві: два одночасні `build()` (дві вкладки, агент і
    # демон) інакше писали б в ОДИН `.part`, і перший `os.replace` ставив би
    # під валідним штампом файл, який другий ще дописує.
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.part")
    with gzip.open(tmp, "wt", encoding="utf-8", newline="\n") as fh:
        fh.write(stamp + "\n")
        for page, ln_no, _raw, cands in index:
            norms = SEP.join(n for _w, n in cands if n)
            if not norms:
                continue
            fh.write(f"{page}\t{ln_no}\t{norms}\n")
    # 🔴 Атомарна підміна. Обірваний запис (місце на диску, Ctrl+C) інакше
    # лишив би файл, чий штамп збігається, а вміст обрізаний, — і пошук мовчки
    # перестав би бачити хвіст справи.
    os.replace(tmp, path)
    # Індекси попередніх станів цього прогону більше ніколи не знадобляться:
    # штамп у їхньому імені вже не збігається ні з чим. Лишити їх означало б
    # тримати на диску стільки копій, скільки разів справу дочитували.
    # 🔴 Шаблон — точний: ім'я прогону, екрановане, і рівно дайджест штампа.
    # Доти `{run}.*` захоплював і індекс сусіда, чиє ім'я починається з
    # `{run}.` (`spr-12` → `spr-12.lat`), і кожна збірка одного зносила другий.
    pattern = f"{glob.escape(run)}.{'[0-9a-f]' * DIGEST_LEN}.v{VERSION}.idx.gz"
    for old in index_dir().glob(pattern):
        if old != path:
            try:
                old.unlink()
            except OSError:
                continue
    # Кеш сховища тримає щойно побудований індекс цілком; на корпусі це
    # десятки гігабайтів, тож віддаємо памʼять одразу після запису.
    S._CACHE.pop(run, None)
    return len(index)


def ensure(run: str) -> bool:
    """Індекс прогону на місці й свіжий. `False` — зібрати не було з чого."""
    if is_fresh(run):
        return True
    return build(run) > 0 or index_path(run).is_file()


def read(run: str) -> tuple[list[str], list[int], list[tuple[str, int]]] | None:
    """Пласкі кандидати прогону + межі рядків.

    Повертає `(norms, starts, lines)`: `norms` — усі кандидати підряд,
    `lines[i]` — сторінка й номер i-го рядка, `starts[i]` — з якого місця в
    `norms` починаються його кандидати.

    🔴 Межі, а не власник на кожного кандидата. Власників було б стільки ж,
    скільки кандидатів (мільйони на корпус), і будувались би вони в Python —
    тобто розбір індексу коштував би дорожче за саме зіставлення. Хіти ж
    поодинокі, і для них рядок знаходиться двійковим пошуком.

    ⚠ Пласко навмисно: саме в такому вигляді rapidfuzz порівнює гуртом; список
    списків довелось би розплющувати, а це знову Python на мільйонах.
    """
    path = index_path(run)
    if not path.is_file():
        return None
    norms: list[str] = []
    starts: list[int] = []
    lines: list[tuple[str, int]] = []
    try:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            fh.readline()                      # штамп
            for row in fh:
                parts = row.rstrip("\n").split("\t", 2)
                if len(parts) < 3 or not parts[2]:
                    continue
                try:
                    ln = int(parts[1])
                except ValueError:
                    continue
                starts.append(len(norms))
                lines.append((parts[0], ln))
                norms += parts[2].split(SEP)
    except (OSError, EOFError):
        return None
    return norms, starts, lines


def stats(runs: list[str] | None = None) -> dict[str, Any]:
    """Скільки прогонів зібрано й скільки лишилось — знаменник для екрана.

    🔴 «Зібрано 40 із 1142» і «зібрано все» — різні відповіді на питання «чому
    пошук такий довгий», і без першої людина чекає, не знаючи чого.

    `runs` — імена прогонів, якщо викликач уже має перелік (головна бере його
    один раз на зріз); без нього перелік береться тут.

    🔴 Наявність індексу звіряється з ОДНИМ переліком теки індексів, а не
    `is_file()` на кожен прогін. Це те саме питання («чи лежить файл із цим
    штампом»), поставлене в той самий момент, але на просторі з 4774 прогонами
    поштучні `stat` коштували секунду на кожне відкриття головної (06.10.2026).
    Штамп кожного прогону при цьому береться наживо (`stamp_of`) — переліком
    його не замінити, бо саме він ловить дочитану справу.
    """
    from nyshporka import htr_store as S

    if runs is None:
        try:
            runs = [c["name"] for c in S.list_cases()]
        except Exception:
            runs = []
    have = _files()
    fresh = len(runs) - _stale_in(runs, have)
    return {"runs": len(runs), "indexed": fresh, "stale": len(runs) - fresh,
            "bytes": sum(have.values()), "dir": str(index_dir())}


def _files() -> dict[str, int]:
    """Файли індексу чинної версії одним переліком теки: ім'я → розмір."""
    d = index_dir()
    have: dict[str, int] = {}
    tail = f".v{VERSION}.idx.gz"
    try:
        with os.scandir(d) as it:
            for e in it:
                if e.name.endswith(tail) and e.is_file():
                    # ⚠ Розмір із запису теки: на Windows він приходить разом
                    # із переліком, без окремого виклику. Індекс пишеться в
                    # `.part` і підміняється цілим, тож відкритого на запис
                    # файлу з таким іменем не буває, і розмір у переліку не
                    # відстає від справжнього.
                    have[e.name] = e.stat().st_size
    except OSError:
        pass
    return have


def _stale_in(runs: list[str], have: dict[str, int]) -> int:
    stamps = stamps_of(runs) if len(runs) >= 200 else {r: stamp_of(r) for r in runs}
    return sum(1 for r in runs if not (st := stamps[r]) or _index_name(r, st) not in have)


def stale_count(runs: list[str]) -> int:
    """Скільки з цих прогонів індекс ще не має або має застарілими — те саме, що
    `not is_fresh(r)` на кожному, але одним переліком."""
    return _stale_in(runs, _files())


def ensure_all(runs: list[str], *,
               progress: Callable[[int, int, str], None] | None = None,
               ) -> Iterator[str]:
    """Догнати індекс по переліку прогонів, звітуючи про кожен.

    ⚠ Генератор навмисно: збирання корпусу триває хвилини, і той, хто його
    запустив, мусить бачити, де воно зараз, — інакше довга робота нічим не
    відрізняється від зависання.
    """
    from nyshporka.core import progress as P

    total = len(runs)
    for i, run in enumerate(runs, 1):
        if progress:
            progress(i, total, run)
        P.report(i, total, "прогонів")
        if ensure(run):
            yield run


def _matches(norms: list[str], stems: list[str], thresh: int
             ) -> dict[int, tuple[float, int]]:
    """Кандидати понад поріг: індекс кандидата → (бал, індекс СТЕМА).

    🔴 Другим числом іде саме стем, а не той самий індекс кандидата, як було
    доти. Відколи запит розширюється написаннями гнізда імен, «яким стемом
    знайдено» перестало бути деталлю реалізації: хіт по набраному й хіт по
    двійнику з довідника — різні за силою відповіді, і зливати їх означає
    показати як рівні. Викликач цим числом підписує кожен хіт.

    🔴 Правило зіставлення ТЕ саме, що було в поцикловому пошуку, і це не збіг:
    воно вистраждане замірами. Закороткий кандидат не порівнюється зовсім
    (чотирилітерні уламки шумлять на 86 балів), а `partial_ratio` додається
    лише там, де кандидат не коротший за стем — саме він пропускає відмінкові
    хвости («-iego», «-ого»).

    🔴 `extract` замість власного циклу, і не заради краси: він відсіює нижче
    порога всередині C, не створюючи в Python ні числа, ні кортежа на кожен із
    мільйонів кандидатів. Гуртовий `cdist` дав би те саме, але потребує numpy —
    а той у пакеті лише для розробки, і тягнути його в базові залежності
    заради одного виклику немає підстав.

    ⚠ Довжинні умови накладаються після, на кількох знайдених, а не до, на
    мільйонах: вони лише викидають кандидатів, тож порядок не міняє відповіді,
    зате міняє ціну.
    """
    from rapidfuzz import fuzz, process

    best: dict[int, tuple[float, int]] = {}

    def take(items: list[Any], need: int, floor: int, si: int) -> None:
        for _choice, score, j in items:
            n = len(norms[j])
            if n < need or n < floor:
                continue
            cur = best.get(j)
            if cur is None or score > cur[0]:
                best[j] = (float(score), si)

    for si, stem in enumerate(stems):
        need = max(4, int(len(stem) * 0.6))
        take(process.extract(stem, norms, scorer=fuzz.ratio,
                             score_cutoff=thresh, limit=None), need, 0, si)
        take(process.extract(stem, norms, scorer=fuzz.partial_ratio,
                             score_cutoff=thresh, limit=None), need, len(stem), si)
    return best


def lyshe_imena(hits: list[dict[str, Any]], stems: list[str], origin: dict[str, str],
                thresh: int) -> list[dict[str, Any]]:
    """Хіти без прізвищ, що лише починаються з короткої форми імені (`names.fits_nest`).

    Слово, яке взяв такий стем, міряється рештою стемів запиту: набране людиною чи інша
    форма могли збігтися й самі, просто з меншим балом."""
    from nyshporka.records import names as NAMES

    def dodano(stem: str, norm: str) -> bool:
        return origin.get(stem) == NAMES.ORIGIN_GIVEN and not NAMES.fits_nest(norm, stem)

    insha: dict[str, tuple[float, str] | None] = {}
    out: list[dict[str, Any]] = []
    for h in hits:
        norm = str(h.get("norm") or "")
        if not norm or not dodano(str(h.get("stem") or ""), norm):
            out.append(h)
            continue
        if norm not in insha:
            reshta = [s for s in stems if not dodano(s, norm)]
            got = _matches([norm], reshta, thresh).get(0)
            insha[norm] = (got[0], reshta[got[1]]) if got else None
        if (z := insha[norm]) is not None:
            out.append({**h, "score": round(z[0]), "stem": z[1]})
    return out


#: Скільки незібраних прогонів пошук згоден зібрати сам, усередині запиту.
#:
#: 🔴 Число, а не «так/ні». Обидві крайності хибні: збирати завжди означає
#: чверть години мовчазного очікування на корпусі, не збирати ніколи — що
#: щойно дочитана справа не шукається, доки людина окремо не попросить індекс.
#: Кілька прогонів коштують секунди, і саме стільки їх з'являється після
#: звичайного читання.
INLINE_BUILD = 24


def sweep(stems: list[str], runs: list[str], *, thresh: int = 78,
          build_budget: int = 0,
          progress: Callable[[int, int, str], None] | None = None,
          cancel: Callable[[], bool] | None = None) -> dict[str, Any]:
    """Прочесати прогони за індексом. Повертає хіти без контексту й слова.

    🔴 Один прогін за раз, і його кандидати гинуть одразу після зіставлення.
    Доти індекс накопичувався цілком: на цьому корпусі це 22 ГБ, тобто пошук
    не «повільний», а неможливий — процес помирав або ставив машину на коліна.

    🔴 `build_budget` — головне рішення модуля. Зібрати індекс усього корпусу
    коштує чверть години; зробити це «дорогою», усередині запиту з браузера,
    означає повісити застосунок і не сказати, на чому. Але й ніколи не збирати
    не можна: тоді щойно дочитана справа мовчки не шукається. Тому бюджет —
    число прогонів: скільки їх бракує, стільки й коштує, і рішення приймається
    до роботи, а не посеред неї.

    ⚠ Або всі, або жоден: якщо незібраних більше за бюджет, не збирається
    жодного. Зібрати «скільки встигнеться» означало б віддати відповідь, чий
    знаменник залежить від того, в якому порядку лежать теки.

    ⚠ `scanned` рахує прогони, які справді прочесані, а не ті, що просились:
    без індексу (порожня тека, збій читання) прогін у знаменник не йде, інакше
    нуль виглядав би повнішим, ніж він є.
    """
    from nyshporka.core import progress as P

    build_missing = 0 < stale_count(runs) <= max(0, build_budget)
    hits: list[dict[str, Any]] = []
    scanned = 0
    missing = 0
    total = len(runs)
    cancelled = False
    for i, run in enumerate(runs, 1):
        if cancel and cancel():
            # Обрізаний свіп мусить сказати про себе: без прапорця перелік
            # перших N прогонів виглядав би відповіддю по всіх.
            cancelled = True
            break
        if progress:
            progress(i, total, run)
        P.report(i, total, "прогонів")
        ready = ensure(run) if build_missing else is_fresh(run)
        if not ready:
            missing += 1
            continue
        got = read(run)
        if not got:
            continue
        norms, starts, lines = got
        if not norms:
            continue
        scanned += 1
        # Найкращий кандидат кожного рядка — а не кожен кандидат понад поріг:
        # рядок у видачі один, і показувати його стільки разів, скільки в ньому
        # схожих слів, означало б роздути число знахідок.
        by_line: dict[tuple[str, int], tuple[float, int, int]] = {}
        for j, (sc, si) in _matches(norms, stems, thresh).items():
            key = lines[bisect_right(starts, j) - 1]
            cur = by_line.get(key)
            if cur is None or sc > cur[0]:
                by_line[key] = (sc, j, si)
        for (page, ln), (sc, j, si) in by_line.items():
            hits.append({"name": run, "page": page, "line_no": ln,
                         "line_index": ln - 1, "norm": norms[j],
                         # Стем, яким саме знайдено, — щоб хіт по двійнику з
                         # довідника не читався як хіт по набраному.
                         "stem": stems[si] if si < len(stems) else "",
                         "score": round(sc)})
    return {"hits": hits, "scanned": scanned, "runs": total,
            "unindexed": missing, "cancelled": cancelled}


# ── чому свіп лишається однопроцесним ────────────────────────────────────────
# 🔴 Перевірено заміром, тричі, і всі три способи розпаралелити відпали:
#
# * потоки — ×0.9 на чотирьох, ×0.6 на восьми: rapidfuzz тримає GIL увесь свіп;
# * `cdist(workers=-1)` — ×0.9: він паралелить по запитах, а запит тут один;
# * пул процесів — 435 с проти 216 на повному корпусі. На Windows робітник
#   піднімається повторним імпортом пакета, і десять таких імпортів коштують
#   більше за саму роботу. Гірше: викликач без `if __name__ == "__main__"`
#   отримує від такого пулу власний скрипт у кожному робітнику — тобто множення
#   роботи, яке виглядає як зависання.
#
# Тому прискорення шукали не в ядрах, а в тому, щоб не робити зайвого: індекс
# на диску замість перебудови щоразу (13 хв → 0), удвічі дешевша нормалізація,
# межі рядків замість власника на кожного кандидата.
