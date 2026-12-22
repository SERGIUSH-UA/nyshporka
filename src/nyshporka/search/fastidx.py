"""⚡ Швидкий передфільтр пошуку роду — індекс Tantivy поверх стору тексту.

Стор (`search.store`) шукає кандидатів FTS-триграмами блоками по 60 тис.
сторінок; на корпусі це хвилини на прізвище. Індекс тут знаходить РЯДКИ, де
може стояти прізвище, за секунди: нечіткий пошук по словнику кандидатів
(автомат Левенштейна над FST). Вердикт і далі виносить той самий
`store._match_unique` з тим самим порогом — індекс лише звужує, ЩО оцінювати.

🔴 Документ — рядок, і в нього три поля, бо прізвище в шумному декоді сидить у
слові по-різному (заміри 20.10.2026 на 10 тис. сторінок ф.224, еталон — повна
оцінка всіх різних слів вибірки):

* `c` — кандидати рядка (слова, пари, трійки, склейки переносу). Ловить
  прізвище НА ПОЧАТКУ слова; стем без 1–3 перших літер — коли рушій зіпсував
  сам початок.
* `x` — ті самі кандидати ЗАДОМ НАПЕРЕД. Ловить прізвище В КІНЦІ склейки
  (`grigoriimakiimelnikk`) і слово зі скаліченим початком (`blescinskii`), бо
  префіксний автомат бачить лише початок терма.
* `y` — хвости довгих сирих слів рядка: прізвище ПОСЕРЕДИНІ зліпленого слова
  (`inanasamelnikami`).

Документ-сторінка губив менше лише тому, що дооцінював усю сторінку — у 9–42
рази більше слів (на корпусі «Мельник» — 13 хв); документ-рядок без `x`/`y` губив
склейки й скалічені початки. Три поля разом: з балом ≥90 нуль утрат на трьох
прізвищах із чотирьох (на четвертому — склейки, чия згадка знайдена в сусідньому
рядку), у смузі 85–89 утрат утричі менше, ніж у сторінки.

🔴 Похідне від стору, не від прогонів: індекс доганяє стор за штампами
прогонів (`sync`), а прогін, якого в індексі ще немає чи який змінився, пошук
бере старим шляхом. Індекс можна видалити будь-коли.

⚠ Необов'язковий: без пакета `tantivy` (`nyshporka[fast]`) усе працює як
раніше, свіпом стору.
"""
from __future__ import annotations

import contextlib
import itertools
import json
import os
import re
import shutil
import sqlite3
import time
import zlib
from collections.abc import Callable, Generator, Iterator
from pathlib import Path
from typing import Any

#: Тека індексу поруч зі стором.
DIR = "fastidx"
#: Які прогони індекс уже несе і під яким штампом стору.
STATE = "runs.json"
#: Перелік файлів, які веде сам Tantivy (його й прибирає після злиття).
MANAGED = ".managed.json"
#: Версія схеми індексу; інша — індекс збирається наново.
SCHEMA = 3
#: Токенайзер полів: слово ділиться ЛИШЕ пробілом (див. `_analyzer`).
TOKENIZER = "ws"
#: Терм довший за стільки байтів відкидається — як у `default` Tantivy.
TERM_MAX = 40
#: Хвости сирих слів від такої довжини — для прізвища посередині зліпленого слова.
SFX_MIN = 10
#: Хвіст коротший за стільки літер не індексується: він збігається з усім.
SFX_TAIL = 6
#: Від якої довжини стема запит бере ще й його початок (`SHORT_HEAD` літер, ±1):
#: для скорочених форм роду, до яких від повного стему понад дві правки.
SHORT_FROM = 9
SHORT_HEAD = 5
#: Пам'ять письменника індексу; Tantivy ділить її між потоками.
WRITER_HEAP = 400_000_000
#: Від скількох сторінок збірка рахує текст полів воркерами: старт процесу —
#: секунди, на справі він дорожчий за саму роботу.
PARALLEL_PAGES = 20_000
#: Скільки рядків між комітами під час збірки: обрив не губить зроблене.
COMMIT_EVERY = 2_000_000
#: Точковий догін: скільки секунд чекати письменника, якого тримає інший процес.
#: Чужий точковий догін — секунди; довше тримає лише повна збірка, а її чекати
#: даремно (наглядачі хмари після кожного забору кличуть `text index --case`).
LOCK_WAIT_SEC = 20.0
#: Точковий догін: скільки рядків інших, ще неохоплених прогонів (їх пропустив
#: `busy` чужого процесу) доганяється разом із названими; найменші — першими.
CATCHUP_LINES = 600_000
#: Прибирання при повному догоні (`_sweep`): `meta.json` не мінявся щонайменше
#: стільки секунд — тоді жоден читач уже не відкриває сегмент, що щойно помер.
SWEEP_QUIET_SEC = 60.0
#: …і не довше за стільки секунд під замком письменника: точкові догони наглядачів
#: хмари чекають замка (`LOCK_WAIT_SEC`), і прибирання не має їх затримувати.
#: Що не встигло — знімає наступний повний догін.
SWEEP_BUDGET_SEC = 5.0
_SEGMENT_ID = re.compile(r"[0-9a-f]{32}")
#: Рядків на один потік письменника в точковому догоні: кожен потік кладе
#: свій сегмент, і малій справі вісім сегментів на коміт — зайве.
LINES_PER_THREAD = 100_000
#: Політика злиття Tantivy — типова `LogMergePolicy`; tantivy-py не вміє її ні
#: змінити, ні злити вибрані сегменти. Тут її цифри, щоб порахувати наперед,
#: скільки рядків перепише злиття (перевіряє `test_merge_plan_matches_tantivy`).
MERGE_MIN_SEGMENTS = 8
MERGE_LEVEL_LOG = 0.75
MERGE_MIN_LAYER = 10_000
MERGE_MAX_DOCS = 10_000_000
#: Точковий догін чекає злиття, лише якщо воно перепише не більше стількох
#: рядків (замір на живому сторі — у `merge_cost`); більше лишається повному
#: догону (`text index --fast`).
MERGE_WAIT_DOCS = 4_000_000
#: Повна збірка зупиняється й чекає злиття, щойно воно відстало на стільки
#: рядків (`merge_cost`). Спокійний каскад переписує до ~12 млн (рівень із 8
#: сегментів до `MERGE_MAX_DOCS` плюс нижчі), тож двічі більше — це вже черга.
#: 🔴 Без цього письменник обганяв злиття: на 544 млн рядків у теці стояло 683
#: сегменти, процес тримав ~6 ГБ власної пам'яті й до 16 ГБ відображених файлів,
#: система знімала його через брак пам'яті, а обрив лишав усі дрібні сегменти
#: наступному запуску (бойова збірка 13.11.2026, п'ять запусків).
MERGE_BACKLOG_DOCS = 24_000_000


def available() -> bool:
    try:
        import tantivy  # noqa: F401
    except ImportError:
        return False
    return True


def path() -> Path:
    from nyshporka.search import store as ST

    return ST.path().parent / DIR


def exists() -> bool:
    return available() and bool(state())


def _schema() -> Any:
    import tantivy

    sb = tantivy.SchemaBuilder()
    sb.add_integer_field("pid", stored=False, indexed=True, fast=True)
    sb.add_integer_field("ln", stored=False, indexed=False, fast=True)
    sb.add_integer_field("run", stored=False, indexed=True, fast=True)
    for field in ("c", "x", "y"):
        sb.add_text_field(field, stored=False, tokenizer_name=TOKENIZER, index_option="basic")
    return sb.build()


def _analyzer() -> Any:
    """Пробіл — єдиний роздільник: слово в індексі те саме, що оцінює свіп.

    🔴 `default` Tantivy ріже слово на кожному не-літерно-цифровому знаку, а
    кандидати стору (`htr_store._TOKEN_RE` + `_norm`) їх лишають: `=` Скриби
    на місці `z` (`Siemas=ko` = Siemaszko), `_ + * ~ ^`, титло й наголос
    (`dol҃inskii`). Розірване слово давало терми `siemas` і `ko`, і жоден не
    доходив до стему за дві правки — справжня згадка з балом 88 зникала з
    корпусного пошуку (відгук порталу №2, 24.10.2026). Цілим словом `siemas=ko`
    за одну заміну від `siemaszko`, тож автомат його бере.
    """
    import tantivy

    return (tantivy.TextAnalyzerBuilder(tantivy.Tokenizer.whitespace())
            .filter(tantivy.Filter.remove_long(TERM_MAX))
            .filter(tantivy.Filter.lowercase())
            .build())


def _open(create: bool) -> Any:
    import tantivy

    d = path()
    if create:
        d.mkdir(parents=True, exist_ok=True)
    index = tantivy.Index(_schema(), path=str(d), reuse=True)
    # Токенайзер не зберігається в індексі: без реєстрації на КОЖНОМУ відкритті
    # письменник упаде на невідомому імені.
    index.register_tokenizer(TOKENIZER, _analyzer())
    return index


def _read_state() -> dict[str, Any]:
    try:
        raw = json.loads((path() / STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def state() -> dict[int, str]:
    """run_id → позначка тексту стору, з якою прогін лежить в індексі. Інша схема — порожньо."""
    raw = _read_state()
    if raw.get("schema") != SCHEMA:
        return {}
    runs = raw.get("runs") or {}
    return {int(k): str(v) for k, v in runs.items()}


def _save_state(st: dict[int, str]) -> None:
    from nyshporka.utils.atomic import write_json

    write_json(path() / STATE, {"schema": SCHEMA,
                                "runs": {str(k): v for k, v in sorted(st.items())}}, indent=0)


#: Знак, що не є літерою чи цифрою, — там, де `default` Tantivy різав слово.
_NON_ALNUM = re.compile(r"(?:[^\w]|_)+")
#: Те саме, але пробіл не рахується: один пошук на весь рядок замість слова.
_ODD = re.compile(r"[^\w ]|_")


def _with_parts(text: str) -> str:
    """Слова цілими і, якщо в слові є не-літерний знак, ще й його частини.

    🔴 Ціле слово ловить згадку зі знаком усередині (`siemas=ko`), частини —
    прізвище ПІСЛЯ знака (`x=kowalski`) і шматки задовгої склейки, яку
    `TERM_MAX` відкидає цілою. Лише разом вони не губять нічого з того, що
    бачив `default` (замір 24.10.2026 на 120 тис. сторінок: без частин — мінус
    643 хіти «Коваля» з тих, що бачив старий індекс).
    """
    if not _ODD.search(text):        # звичайний рядок: частин немає
        return text
    out = text.split(" ")
    for t in text.split(" "):
        if _NON_ALNUM.search(t):
            out.extend(p for p in _NON_ALNUM.split(t) if p)
    return " ".join(out)


def _suffixes(raw: str) -> str:
    from nyshporka import htr_store as S

    out: list[str] = []
    for tok in S._TOKEN_RE.findall(raw):
        n = S._norm(tok)
        if len(n) >= SFX_MIN:
            out.extend(n[k:] for k in range(2, len(n) - SFX_TAIL + 1))
    return _with_parts(" ".join(out))


#: Рядок індексу до `Document`: (pid, рядок, c, x, y) — те, що вміє передати воркер.
Fields = tuple[int, int, str, str, str]


def _fields(pid: int, cands: bytes, raw: bytes | None) -> Iterator[Fields]:
    """Поля рядків сторінки: кандидати, вони ж задом наперед, хвости сирих слів."""
    raws = zlib.decompress(raw).decode("utf-8").split("\n") if raw is not None else []
    for line in zlib.decompress(cands).decode("utf-8").split("\n"):
        no_s, _sep, rest = line.partition("\t")
        if not rest:
            continue
        no = int(no_s)
        c = _with_parts(rest)
        src = raws[no - 1] if 0 < no <= len(raws) else ""
        yield int(pid), no, c, " ".join(t[::-1] for t in c.split(" ")), _suffixes(src)


def _docs(pid: int, run_id: int, cands: bytes, raw: bytes | None) -> Iterator[Any]:
    """Документи рядків сторінки."""
    import tantivy

    for p, no, c, x, y in _fields(pid, cands, raw):
        yield tantivy.Document(pid=p, ln=no, run=int(run_id), c=c, x=x, y=y)


_PAGES_SQL = "select id, cands, raw from pages where run_id=? and cands is not null"


def _run_fields(rid: int) -> tuple[int, list[Fields]]:
    """Воркер: поля всіх рядків одного прогону (стор — лише читання)."""
    from nyshporka.search import store as ST

    conn = ST.connect(readonly=True)
    try:
        return rid, [f for pid, cands, raw in conn.execute(_PAGES_SQL, (rid,))
                     for f in _fields(pid, cands, raw)]
    finally:
        conn.close()


def _point_threads(lines: int) -> int:
    """Потоки письменника для точкового догону: не більше, ніж по `LINES_PER_THREAD`
    рядків на потік, бо кожен потік, що встиг узяти документи, лишає свій сегмент
    (замір 25.10.2026: 3 тис. рядків на 2 потоки — 2 сегменти на коміт)."""
    return max(1, min(_writer_threads(), lines // LINES_PER_THREAD))


def _writer_threads() -> int:
    """Потоки письменника від ядер: з двома `add_document` чекав на індексацію
    (замір 24.10.2026, 1,5 млн рядків: 2 потоки — 17,7 с, 8 — 12,8 с)."""
    from nyshporka.core.cpu import usable_cores

    return min(8, max(2, usable_cores() // 3))


def _by_run(conn: sqlite3.Connection, todo: list[int], threads: int
            ) -> Generator[tuple[int, list[Fields]], None, None]:
    """(прогін, його поля): воркерами, коли збірка велика, інакше в цьому процесі.

    🔴 Текст полів — чистий Python і майже половина часу збірки (той самий замір:
    21,7 с із 48), тож без процесів він сидів на одному ядрі. Документи й запис
    лишаються тут, бо письменник у Tantivy один. У польоті не більше двох прогонів
    на воркер: відповіді, яких головний ще не записав, не накопичуються в пам'яті.
    """
    from nyshporka.core.cpu import usable_cores
    from nyshporka.search import store as ST

    # Шматками: повна збірка — десятки тисяч прогонів, а SQLite бере не більше
    # 32 766 параметрів на запит («too many SQL variables», 13.11.2026, 37 361 прогін).
    pages = 0
    for i in range(0, len(todo), 500):
        chunk = todo[i:i + 500]
        marks = ",".join("?" * len(chunk))
        pages += conn.execute(f"select coalesce(sum(pages), 0) from runs where id in ({marks})",
                              chunk).fetchone()[0]
    workers = min(ST.sweep_workers(len(todo), worker_gb=ST.FAST_WORKER_GB),
                  max(1, usable_cores() - threads - 1))
    if pages < PARALLEL_PAGES or workers < 2:
        for rid in todo:
            yield rid, [f for pid, cands, raw in conn.execute(_PAGES_SQL, (rid,))
                        for f in _fields(pid, cands, raw)]
        return
    import multiprocessing as mp
    from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait

    from nyshporka.core.workspace import workspace

    ex = ProcessPoolExecutor(max_workers=workers, mp_context=mp.get_context("spawn"),
                             initializer=ST._block_init, initargs=(workspace(),))
    try:
        queue = iter(todo)
        pending = {ex.submit(_run_fields, rid) for rid in itertools.islice(queue, 2 * workers)}
        while pending:
            done, pending = wait(pending, return_when=FIRST_COMPLETED)
            for fut in done:
                nxt = next(queue, None)
                if nxt is not None:
                    pending.add(ex.submit(_run_fields, nxt))
                yield fut.result()
    finally:
        ex.shutdown(wait=True, cancel_futures=True)


def _store_marks(conn: sqlite3.Connection) -> dict[int, tuple[str, str]]:
    """run_id → (позначка тексту, давня позначка штампом).

    Позначка тексту — коли стор зібрав прогін (`at:<indexed_at>`, з
    мікросекундами). 🔴 Не штамп мети: штамп стор оновлює й тоді, коли
    змінилась лише мета (позначка проєкту, тека справи), а текст той самий. Доти
    така правка 9 361 прогону змушувала індекс перебудовувати їх усі — години й
    гігабайти пам'яті (23.10.2026).

    🔴 І не відбиток правил. Він входив у позначку до 25.10.2026, і
    `nysh text index --accept-rules` («правила не мінялись») міняв його на всіх
    16 тис. прогонів — тобто «приймав» правила ціною перебудови 33 ГБ індексу.
    Прогін, який стор справді зібрав наново, дістає новий `indexed_at`, тож
    перебудова правилом від позначки не залежить.

    Давня позначка (`<штамп>|<правила>`) — те, що індекс писав до цього: запис,
    що з нею збігається, той самий текст, і переводиться без перебудови.
    """
    return {int(r[0]): (f"at:{r[3] or ''}", f"{r[1]}|{r[2] or ''}")
            for r in conn.execute("select id, stamp, rules, indexed_at from runs")}


def _same_text(have: str | None, mark: str, legacy: str) -> bool:
    """Чи запис індексу `have` несе той самий текст, що позначка стору.

    Покоління записів: `at:<t>` (чинне), `at:<t>|<правила>` (24–25.10.2026,
    правила в позначці) і `<штамп>|<правила>` (до 0.37).
    """
    return have is not None and have != "" and (
        have in (mark, legacy) or have.startswith(mark + "|"))


def covered(conn: sqlite3.Connection, run_ids: list[int]) -> list[int]:
    """Прогони, які індекс несе з тим самим текстом, що й стор."""
    if not available():
        return []
    st = state()
    if not st:
        return []
    now = _store_marks(conn)
    return [rid for rid in run_ids
            if rid in st and rid in now and _same_text(st[rid], *now[rid])]


def segment_docs() -> list[tuple[int, int]]:
    """(max_doc, живих документів) кожного закоміченого сегмента; читає `meta.json`."""
    try:
        meta = json.loads((path() / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out: list[tuple[int, int]] = []
    for seg in meta.get("segments") or []:
        top = int(seg.get("max_doc") or 0)
        gone = int((seg.get("deletes") or {}).get("num_deleted_docs") or 0)
        out.append((top, top - gone))
    return out


def merge_plan(segments: list[tuple[int, int]]) -> list[list[int]]:
    """Що злила б типова політика Tantivy: розміри сегментів кожної групи, каскадом.

    Політика: сегменти до `MERGE_MAX_DOCS` живих документів сортуються за
    розміром і діляться на рівні (різниця log2 розміру менша за
    `MERGE_LEVEL_LOG`; менші за `MERGE_MIN_LAYER` — один рівень); рівень від
    `MERGE_MIN_SEGMENTS` сегментів зливається в один. Злитий сегмент може
    набрати новий рівень, тож рахується каскад до спокою.
    """
    import math

    pool = list(segments)
    plan: list[list[int]] = []
    for _ in range(64):
        small = sorted((sg for sg in pool if sg[1] <= MERGE_MAX_DOCS),
                       key=lambda sg: -sg[0])
        levels: list[list[tuple[int, int]]] = []
        top = math.inf
        for sg in small:
            size = math.log2(max(sg[1], MERGE_MIN_LAYER))
            if size < top - MERGE_LEVEL_LOG:
                top = size
                levels.append([])
            levels[-1].append(sg)
        merging = [lv for lv in levels if len(lv) >= MERGE_MIN_SEGMENTS]
        if not merging:
            break
        for lv in merging:
            plan.append([sg[1] for sg in lv])
            for sg in lv:
                pool.remove(sg)
            pool.append((sum(sg[0] for sg in lv), sum(sg[1] for sg in lv)))
    return plan


def merge_cost(segments: list[tuple[int, int]] | None = None) -> int:
    """Скільки документів перепише злиття, яке Tantivy захоче зробити зараз.

    Це число, а не кількість сегментів, бо рівні з 8 малих сегментів зливаються
    за секунди, а рівень із 8 сегментів по 6–10 млн рядків — десятки гігабайтів і
    години. Перше точковий догін чекає, друге лишає повному (`MERGE_WAIT_DOCS`).
    """
    plan = merge_plan(segment_docs() if segments is None else segments)
    return sum(sum(group) for group in plan)


def segments_state() -> dict[str, int]:
    """Скільки сегментів в індексі і скільки рядків перепише чекаюче злиття."""
    segs = segment_docs()
    return {"segments": len(segs), "merge_pending_docs": merge_cost(segs)}


def _lines_of(conn: sqlite3.Connection, ids: list[int]) -> dict[int, int]:
    """Скільки рядків у прогонах за станом стору (для вибору потоків і догону)."""
    out: dict[int, int] = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        marks = ",".join("?" * len(chunk))
        out.update({int(r): int(n or 0) for r, n in conn.execute(
            f"select id, lines from runs where id in ({marks})", chunk)})
    return out


def _managed() -> frozenset[str] | None:
    """Перелік файлів, які веде Tantivy (`.managed.json`), як він зараз лежить на диску."""
    try:
        raw = json.loads((path() / MANAGED).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return frozenset(raw) if isinstance(raw, list) else None


def _mark(name: str) -> tuple[int, int, int] | None:
    """Відбиток файла індексу без відкриття: (номер файла, розмір, час зміни).

    Tantivy підміняє `meta.json` і `.managed.json` атомарно, новим файлом, тож підміну
    видно за номером. 🔴 Не читати їх тут: Python на Windows відкриває файл без
    `FILE_SHARE_DELETE`, і чужа підміна саме в цю мить падає з `PermissionDenied`.
    """
    try:
        s = (path() / name).stat()
    except OSError:
        return None
    return (s.st_ino, s.st_size, s.st_mtime_ns)


def _open_writer(threads: int, wait: float) -> Any | None:
    """Письменник на щойно відкритому індексі, або `None`, якщо замок тримає інший процес
    довше за `wait` секунд.

    🔴 Tantivy читає перелік своїх файлів (`.managed.json`) один раз, при відкритті
    індексу, а з кожним новим файлом переписує його цілим. Індекс, відкритий раніше, ніж
    чужий письменник дописав сегмент чи `.del`, затирав їх у переліку, і коли сегмент
    згодом умирав, його файли лишались на диску назавжди (відтворено 16.12.2026; на
    корпусі тоді знайдено 24 сегменти з 30.11, 5,8 ГБ, — чи всі вони звідси, не
    встановлено). Тож індекс відкривається тут, а не береться готовим, і після замка
    звіряється з диском: чужий письменник закомітив між відкриттям і замком (змінились
    і перелік, і `meta.json`) — замок віддається, індекс відкривається наново.
    Відкриття великого індексу коштує секунди, тому під час чекання замка індекс не
    перевідкривається.

    🔴 Змінився лише перелік — письменника брати. Це злиття письменника, відпущеного
    без чекання (точковий догін, `del w` у `_sync`): воно дописує файли й перелік уже
    БЕЗ замка, а `meta.json` не чіпає — сегмент такого злиття мертвонароджений, його
    файли знімає повний догін (`_sweep`). Перевідкриття тут нічого не виграє: злиття
    переписує перелік знову, поки не скінчиться (хвилини) чи поки не вийде його процес.
    0.55.1–0.55.2 перевідкривали й на це: точковий догін одразу після точкового з
    дорогим злиттям віддавав `busy` і пропускав прогін, а з `LOCK_WAIT_SEC` ще й чекав
    до 20 с (CI 16.12.2026: Windows — 16 з 30 серій по 12 догонів, 0.55.0 — 0 з 30).
    """
    deadline = time.monotonic() + wait
    reopened = 0
    while True:
        before = _mark("meta.json")
        listed = _mark(MANAGED)
        index = _open(create=True)
        w = None
        while w is None:
            try:
                w = index.writer(WRITER_HEAP, threads)
            except ValueError:
                if time.monotonic() >= deadline:
                    return None
                time.sleep(0.5)
        if _mark(MANAGED) == listed or _mark("meta.json") == before:
            return w
        del w, index            # чужий письменник закомітив, поки ми відкривали — наново
        reopened += 1
        if reopened >= 3 and time.monotonic() >= deadline:
            return None


def sync(conn: sqlite3.Connection, *,
         progress: Callable[[int, int, str], None] | None = None,
         only: set[int] | None = None,
         lock_wait: float = 0.0) -> dict[str, Any]:
    """Догнати індекс до стору (`_sync`); повний догін (`only is None`) спершу ще й
    прибирає файли сегментів, яких Tantivy не веде (`_sweep`). Точковий — ні: його
    кличуть наглядачі хмари після кожного забору, і він не має чекати зайвого.

    Прибирання — підстраховка, а не частина догону: його збій іде у відповідь
    (`sweep_error`), а догін робиться далі.
    """
    swept: dict[str, int] | None = None
    sweep_error = None
    if only is None:
        try:
            swept = _sweep()
        except Exception as exc:  # збій прибирання не зупиняє догону
            sweep_error = f"{type(exc).__name__}: {exc}"
    out = _sync_past_swap(conn, progress=progress, only=only, lock_wait=lock_wait)
    if swept:
        out["swept"] = swept
    if sweep_error:
        out["sweep_error"] = sweep_error
    return out


#: Скільки разів повторити догін, який Windows перебила на підміні `.managed.json`.
SWAP_TRIES = 5


def _is_swap_clash(exc: ValueError) -> bool:
    """Відмова Windows у доступі до файла, а не вада індексу чи тексту."""
    return "PermissionDenied" in str(exc)


def _sync_past_swap(conn: sqlite3.Connection, *,
                    progress: Callable[[int, int, str], None] | None,
                    only: set[int] | None, lock_wait: float) -> dict[str, Any]:
    """`_sync`, що переживає чужу підміну переліку файлів.

    🔴 На кожен новий файл сегмента Tantivy підміняє `.managed.json` атомарно. Злиття
    письменника, відпущеного без чекання (`del w`), робить те саме вже без замка, і
    на Windows дві підміни водночас — «Access is denied»: догін падав, хоч з
    індексом усе гаразд (CI 21–22.12.2026, чотири прогони; дослід 22.12.2026 —
    59 з 59 під час підмін, і кожен вдався з першого повтору). Коміту тоді не
    було, а стан пишеться лише після нього, тож повтор починає з чистого. Інша
    відмова чи п'ята поспіль ідуть нагору як є.
    """
    for n in range(1, SWAP_TRIES + 1):
        try:
            return _sync(conn, progress=progress, only=only, lock_wait=lock_wait)
        except ValueError as exc:
            if n == SWAP_TRIES or not _is_swap_clash(exc):
                raise
        # Поза `except`: жива помилка тримає кадр `_sync` із письменником, а з ним і
        # замок, — повтор тоді віддавав би `busy` замість догону.
        time.sleep(0.05 * n)
    raise AssertionError("недосяжно")


def _sweep() -> dict[str, int] | None:
    """Під замком письменника зняти файли сегментів, яких немає ні серед живих
    (`meta.json`), ні в переліку Tantivy (`.managed.json`). Їх не прибере жодне злиття.

    🔴 Звідки вони: письменник, відпущений без чекання злиття (точковий догін, `del w`
    у `_sync`), дає злиттю дописати сегмент, народжений мертвим, і переписати перелік
    уже без замка; тоді його ж (або чужі свіжі файли) затирає наступний письменник.
    Перекрити це, не чекаючи злиття в точковому догоні, нема чим, тож сміття
    знімається тут (16.12.2026: 24 сегменти з 30.11, 5,8 ГБ, знято руками).

    Під замком нових сегментів ніхто не пише; файл, що не знімається (його тримає
    читач на Windows), лишається до наступного разу. `None` — прибирати не було коли
    або нічого (замок зайнятий, `meta.json` щойно мінявся, індексу немає, індекс
    іншої схеми).

    🔴 Замка не чекає: зайнятий — прибирання пропускається до наступного повного
    догону. Під час хмарного читання замок бере точковий догін наглядачів, і
    прибирання не має ні ставати в чергу, ні подвоювати чекання самого догону.
    🔴 Індекс іншої схеми (стан `runs.json` не наш) не відкривається поточною
    схемою — Tantivy кидає `ValueError`; його зносить і збирає `_sync`, тож тут
    він пропускається. Без стану (перша збірка ще не дійшла до коміту) — теж.
    """
    d = path()
    if not (d / "meta.json").is_file() or _read_state().get("schema") != SCHEMA:
        return None
    w = _open_writer(1, 0.0)
    if w is None:
        return None
    try:
        try:
            meta_file = d / "meta.json"
            if time.time() - meta_file.stat().st_mtime < SWEEP_QUIET_SEC:
                return {"files": 0, "bytes": 0, "postponed": 1}
            segments = json.loads(meta_file.read_text(encoding="utf-8"))["segments"]
            live = {str(seg["segment_id"]).replace("-", "") for seg in segments}
        except (OSError, ValueError, KeyError, TypeError):
            return None
        managed = _managed()
        if managed is None:
            return None
        deadline = time.monotonic() + SWEEP_BUDGET_SEC
        files = freed = held = left = 0
        for f in sorted(d.iterdir()):
            seg = f.name.split(".")[0]
            if not _SEGMENT_ID.fullmatch(seg) or seg in live or f.name in managed:
                continue
            if time.monotonic() > deadline:
                left += 1
                continue
            try:
                size = f.stat().st_size
                f.unlink()
            except OSError:
                held += 1
                continue
            files += 1
            freed += size
        out = {"files": files, "bytes": freed}
        if held:
            out["held"] = held
        if left:
            out["left"] = left
        return out if files or held or left else None
    finally:
        del w               # нічого не дописано й не закомічено: злиттю нема з чого стати


def _sync(conn: sqlite3.Connection, *,
          progress: Callable[[int, int, str], None] | None = None,
          only: set[int] | None = None,
          lock_wait: float = 0.0) -> dict[str, Any]:
    """Догнати індекс до стору: нові й змінені прогони — заново, зниклі — геть.

    Письменник у Tantivy один на індекс; якщо його тримає інший процес довше за
    `lock_wait` секунд, догін пропускається (`busy`) — пошук тоді бере
    неохоплені прогони старим шляхом. Індекс іншої схеми стирається й
    збирається з нуля (лише повним догоном).

    `only` — точковий догін: названі прогони плюс до `CATCHUP_LINES` рядків
    інших неохоплених (їх пропустив чужий `busy`), і БЕЗ чекання на злиття,
    крім дешевого (`MERGE_WAIT_DOCS`).
    🔴 Доти `text index --case <справа>` доганяв увесь корпус і чекав, поки
    Tantivy зіллє багатогігабайтні сегменти (33 ГБ, 54 сегменти): 2 хв 54 с на
    справу, що вже була в сторі, а п'ять таких викликів наглядачів разом — години
    й переповнений диск (25.10.2026). Але й зовсім без злиття сегменти ростуть
    без меж: кожен коміт — від 1 до 8 нових (по потоку письменника), і після
    сотень справ пошук ходив би по тисячах. Тож малий каскад (`merge_cost`)
    зливається тут же, а великий лишається повному догону (`text index --fast`)
    і названий у відповіді (`merge_pending_docs`).
    """
    # Стирається лише індекс, який СКАЗАВ, що він іншої схеми (є `runs.json`).
    # Тека без стану — це, найпевніше, перша збірка в іншому процесі, яка ще не
    # дійшла до коміту: стерти її означало б вирвати теку з-під живого
    # письменника (рецензія 20.10.2026). Тут вирішує замок письменника нижче.
    if (path() / STATE).is_file() and _read_state().get("schema") != SCHEMA:
        if only is not None:
            # 🔴 Точковий догін не зносить 33 ГБ заради однієї справи: індекс
            # лише з нею виглядав би повним, а решту корпусу пошук мовчки брав би
            # свіпом. Стирає й збирає наново повний догін.
            return {"added": 0, "removed": 0, "lines": 0, "busy": False, "schema_old": True}
        shutil.rmtree(path())
    if not (path() / "meta.json").is_file():
        _open(create=True)      # тека й порожній індекс; готовий тут не відкривати — це секунди
    st = state()
    now = _store_marks(conn)
    gone = [rid for rid in st if rid not in now and (only is None or rid in only)]
    todo: list[int] = []
    behind: list[int] = []         # неохоплене, чого точковий догін не просили
    moved = False
    for rid, (mark, legacy) in now.items():
        have = st.get(rid)
        if have == mark:
            continue
        named = only is None or rid in only
        if _same_text(have, mark, legacy):     # давній запис, текст той самий — лише нова позначка
            if named:
                st[rid] = mark
                moved = True
        elif named:
            todo.append(rid)
        else:
            behind.append(rid)
    catchup = 0
    if behind:
        sizes = _lines_of(conn, behind)
        budget = CATCHUP_LINES
        for rid in sorted(behind, key=lambda r: (sizes.get(r, 0), r)):
            if sizes.get(rid, 0) > budget:
                break
            budget -= sizes.get(rid, 0)
            todo.append(rid)
            catchup += 1
    if not gone and not todo:
        if moved:
            _save_state(st)
        out: dict[str, Any] = {"added": 0, "removed": 0, "lines": 0, "busy": False}
        if only is None and merge_cost():
            # Догін нічого не додав, але злиття чекає: повний догін його й робить.
            out["merged"] = _merge_now(lock_wait)
        return out
    threads = _writer_threads()
    if only is not None:
        threads = _point_threads(sum(_lines_of(conn, todo).values()))
    elif merge_cost() > MERGE_BACKLOG_DOCS and not _merge_now(lock_wait):
        # Обірвана збірка лишила чергу злиття: спершу звести її одним потоком,
        # а не відкривати всі дрібні сегменти під повним письменником.
        return {"added": 0, "removed": 0, "lines": 0, "busy": True}
    w = _open_writer(threads, lock_wait)
    if w is None:
        return {"added": 0, "removed": 0, "lines": 0, "busy": True}
    lines = since = added = 0
    cheap = True
    lost = False                # письменника після чекання злиття взяв інший процес
    runs = _by_run(conn, todo, threads)
    try:
        for rid in [*gone, *todo]:
            w.delete_documents_by_term("run", rid)
        import tantivy

        for i, (rid, fields) in enumerate(runs, 1):
            if progress:
                progress(i, len(todo), "індекс Tantivy")
            for p, no, c, x, y in fields:
                w.add_document(tantivy.Document(pid=p, ln=no, run=rid, c=c, x=x, y=y))
            lines += len(fields)
            since += len(fields)
            added = i
            st[rid] = now[rid][0]
            if since >= COMMIT_EVERY:
                w.commit()
                _save_state(st)
                since = 0
                if only is None and merge_cost() > MERGE_BACKLOG_DOCS:
                    # Злиття відстало: дочекатись його, перш ніж писати далі.
                    # `wait_merging_threads` забирає письменника — відкрити знову.
                    w.wait_merging_threads()
                    reopened = _open_writer(threads, LOCK_WAIT_SEC)
                    if reopened is None:
                        lost = True
                        break
                    w = reopened
        if not lost:
            for rid in gone:
                st.pop(rid, None)
            w.commit()
            _save_state(st)
            cheap = only is None or merge_cost() <= MERGE_WAIT_DOCS
            if cheap:
                w.wait_merging_threads()
            else:
                del w               # відпустити замок письменника одразу, злиття не чекаючи
    except BaseException:
        with contextlib.suppress(Exception):
            w.rollback()
        raise
    finally:
        runs.close()
    if lost:
        return {"added": added, "removed": 0, "lines": lines, "busy": True, "catchup": catchup}
    out = {"added": len(todo), "removed": len(gone), "lines": lines, "busy": False,
           "catchup": catchup}
    if not cheap:
        out["merge_pending_docs"] = merge_cost()
    return out


def _merge_now(lock_wait: float) -> bool:
    """Порожній коміт, щоб Tantivy взявся за чекаючі злиття, і чекання на них."""
    w = _open_writer(1, lock_wait)
    if w is None:
        return False
    w.commit()
    w.wait_merging_threads()
    return True


def query_terms(stems: list[str]) -> list[tuple[str, str, int]]:
    """(поле, терм, правок) по трьох полях; повтори прибрано, і більш нічого.

    🔴 Терми НЕ згортаються за префіксом. Здавалося б, коли стем A — початок
    стему B, префіксний автомат A покриває все, що B; на моделі «якийсь початок
    слова в межах d» це доводилось, але префіксний режим Tantivy вужчий за
    модель: рецензія 20.10.2026 знайшла на живому індексі слова, які B бере,
    а A — ні (тест `test_the_prefix_mode_of_tantivy_is_narrower_than_the_model`). Згортання
    скорочувало запит роду вдвічі ціною тихих утрат, тож його прибрано.
    """
    raw: list[tuple[str, str, int]] = []
    for s in stems:
        far = 2 if len(s) >= 8 else 1
        raw.append(("c", s, 2))
        raw.append(("x", s[::-1], far))
        raw.append(("y", s, far))
        for k in (1, 2, 3):
            if len(s) - k >= 6:
                # Скалічений початок: у `c` — стем без перших літер, у `x` той
                # самий стем задом наперед (хвіст терма обрізано, і префіксний
                # збіг не вимагає зіпсованих літер).
                raw.append(("c", s[k:], 1))
                raw.append(("x", s[k:][::-1], 1))
        if len(s) >= SHORT_FROM:
            # 🔴 Скорочена й скалічена форма прізвища — справжні згадки роду з
            # голдсету дослідника (бал 80), коротші за стем на 4–5 літер, тож
            # двох правок до повного стему не вистачає. Спільний у них лише
            # початок; бал і далі виносить `_match_unique`, тож зайві кандидати
            # у видачу не йдуть.
            raw.append(("c", s[:SHORT_HEAD], 1))
    return list(dict.fromkeys(raw))


#: Скільки потоків ділять терми запиту (див. `by_run`).
QUERY_THREADS = min(8, os.cpu_count() or 1)
#: Скільки рядків індексу запит може зібрати; ширший іде свіпом (див. `by_run`).
#: Межа — сума по частинах (рядок, що збігся термами двох частин, рахується двічі).
#: Замір 20.10.2026 (сума по частинах запиту, корпус 227 млн рядків): Шевченко 1,1 млн,
#: Мельник 2,8, Коваль 13,1; Іосиф із гніздом (там «Осип») — понад 50, Іван — 279.
#: Це СТЕЛЯ: на слабшій машині межу знижує вільна пам'ять (`max_hits`).
MAX_HITS = 16_000_000
#: Пам'ять на один збіг під час збору, байти: ~230 тимчасово в Tantivy і ~300 у
#: готовій відповіді (пари за прогонами); пік на 3,9 млн збігів — 0,9 ГБ
#: (замір 22.10.2026), тут із запасом.
HIT_BYTES = 400
#: Яку частку вільної пам'яті можна віддати під збір.
HIT_MEM_SHARE = 0.5


def max_hits() -> int:
    """Скільки збігів цей процес може зібрати, не ризикуючи пам'яттю машини.

    🔴 Нишпорка йде на різне залізо: 16 млн збігів — це ~6 ГБ, і на ноутбуці з
    8 ГБ процес упав би без виводу (відмова пам'яті в Rust не ловиться). Ширший
    за межу запит іде свіпом — повільніше, але без падіння.
    """
    free = free_memory()
    if free is None:
        return MAX_HITS
    return min(MAX_HITS, int(free * HIT_MEM_SHARE / HIT_BYTES))


def _query_threads() -> int:
    """Потоки на частини термів: доступні ядра (з квотою контейнера), до 8."""
    try:
        from nyshporka.core.cpu import usable_cores

        return max(1, min(QUERY_THREADS, usable_cores()))
    except Exception:
        return QUERY_THREADS


class TooBroad(RuntimeError):
    """Запит бере забагато рядків індексу — передфільтр тут не звужує.

    🔴 Дві різні причини під одним ім'ям, і людині вони кажуть протилежне.
    `by_memory` — межу знизила вільна пам'ять цієї миті: той самий запит за
    хвилину, коли пам'ять звільниться, пройде індексом за хвилину. Інакше
    запит ширший за стелю `MAX_HITS` — індекс тут не допоможе на жодній машині.
    07.12.2026 пошук роду по 767 справах тижня пішов свіпом на 30 хв із
    поясненням «заширокий»: межа була 489 тис. рядків замість 16 млн, бо
    вільно лишалось 0,39 ГБ із 32, а сам запит брав 6,5 млн рядків.
    """

    def __init__(self, why: str, *, total: int = 0, limit: int | None = None,
                 free_bytes: int | None = None) -> None:
        super().__init__(why)
        self.total = total
        self.limit = limit
        self.free_bytes = free_bytes

    @property
    def by_memory(self) -> bool:
        """Межу нижче стелі дала вільна пам'ять, а не ширина самого запиту."""
        # Межа 0 — найчистіший випадок пам'яті (вільно ні на що), тож «не задано» —
        # це None, а не нуль.
        return self.limit is not None and self.limit < MAX_HITS and self.total <= MAX_HITS

    @property
    def need_bytes(self) -> int:
        """Скільки вільної пам'яті треба, щоб цей запит пройшов індексом."""
        return int(self.total * HIT_BYTES / HIT_MEM_SHARE)


def _own_mapped() -> int:
    """Сторінки файлів, які ЦЕЙ процес тримає відображеними в пам'ять (Windows), байти.

    🔴 Tantivy відкриває індекс через mmap: рахунок збігів (`_count_part`) торкається
    постингів, і їхні сторінки лягають у робочий набір процесу. Windows не рахує їх
    у `available`, хоч чисті сторінки файлу система забирає за першої потреби. Тож
    перевірка після рахунку міряла пам'ять, яку зайняв сам індекс: 08.12.2026 запит
    роду по корпусу (6,4 млн рядків) двічі відмовив «вільно 0,5 ГБ», коли до запуску
    було 15 ГБ, а процес тримав 10,3 ГБ робочого набору при 0,9 ГБ приватної пам'яті.
    На Linux `MemAvailable` уже враховує кеш файлів, тож там поправки немає.
    """
    try:
        import psutil

        mi = psutil.Process().memory_info()
        private = getattr(mi, "private", None)
        if private is None:          # не Windows
            return 0
        return max(0, int(getattr(mi, "wset", 0)) - int(private))
    except Exception:
        return 0


def free_memory() -> int | None:
    """Пам'ять, яку цей процес може взяти зараз, байти; None — коли її не видно.

    Вільне машини плюс власні відображені сторінки індексу (`_own_mapped`): вони
    віддаються системі без жодного запису на диск.
    """
    try:
        import psutil

        return int(psutil.virtual_memory().available) + _own_mapped()
    except Exception:
        return None


#: Скільки відповідей індексу тримати в пам'яті процесу.
ANSWERS_KEEP = 3
#: Версія запиту (`query_terms`): входить у ключ кешу відповідей швидкого каналу в
#: сторі, тож зміна схеми запиту не лишає старих відповідей.
QUERY_VERSION = 2

#: Відповіді індексу на процес: (стеми, штамп стану) → прогін → [(pid, рядок)].
_ANSWERS: dict[tuple[str, tuple[str, ...], int], dict[int, list[tuple[int, int]]]] = {}
#: Запити, заширокі для індексу (той самий ключ) → (чому, скільки рядків брав).
_BROAD: dict[tuple[str, tuple[str, ...], int], tuple[str, int]] = {}


def by_run(stems: list[str]) -> dict[int, list[tuple[int, int]]]:
    """Рядки-кандидати всього корпусу, розкладені за прогонами. Один запит на процес.

    🔴 Запит до індексу коштує однаково — що на справу, що на корпус: автомат
    іде по ВСЬОМУ словнику, а фільтр за прогоном накладається після (заміри
    20.10.2026: 12–50 с на прізвище). Пошук по серії кличе свіп на кожну справу,
    і 150 справ серії означали 150 повних проходів — пів години на те, що свіп
    робить за три хвилини. Тому відповідь рахується раз на прізвище й кешується
    до наступної зміни індексу, а справа бере з неї свої рядки.
    """

    # Без стану відповіді немає — і це помилка, а не порожня відповідь: тихі нулі
    # лягли б у кеш швидкого каналу як «тут нічого» (рецензія 20.10.2026).
    stamp = (path() / STATE).stat().st_mtime_ns
    key = (str(path()), tuple(stems), stamp)
    got = _ANSWERS.get(key)
    if got is not None:
        return got
    if key in _BROAD:
        # Пошук по серії кличе індекс на кожну справу — не перераховувати.
        # У кеші лише відмови за стелею, тож межа тут — сама стеля.
        why, total = _BROAD[key]
        raise TooBroad(why, total=total, limit=MAX_HITS)
    index = _open(create=False)
    index.reload()
    terms = query_terms(stems)
    # 🔴 Частинами в потоках: запит до індексу однопотоковий, а терми
    # незалежні. Рід із двома сотнями термів — 186 с одним запитом і 18 с вісьмома
    # потоками, та сама множина рядків (замір 20.10.2026).
    k = max(1, min(_query_threads(), len(terms)))
    parts = [terms[i::k] for i in range(k)] if terms else []
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=k) as ex:
        counted = list(ex.map(lambda part: _count_part(index, part), parts))
        total = sum(n for _s, _q, n in counted)
        # 🔴 Спершу рахунок, потім збір. Короткий стем («Осип» у гнізді «Іосифа»)
        # бере п'яту частину корпусу — 50 млн рядків (з гніздом «Іосифа» сума частин
        # 78 млн із 227), і Tantivy, збираючи їх,
        # просив 2,3 ГБ одним шматком: відмова пам'яті в Rust не ловиться, процес
        # падав без відповіді (20.10.2026). Такому запиту передфільтр однаково не
        # допомагає, тож він іде свіпом триграмами (`store.sweep` ловить помилку).
        limit = max_hits()
        if total > limit:
            why = f"запит бере {total:_} рядків індексу, межа {limit:_}".replace("_", " ")
            # Кешується лише відмова за стелею: межу нижче стелі дала вільна
            # пам'ять ЦЬОГО моменту, і за хвилину той самий запит уже пройде
            # (рецензія 22.10.2026).
            if total > MAX_HITS:
                _BROAD[key] = (why, total)
            raise TooBroad(why, total=total, limit=limit, free_bytes=free_memory())
        found = list(ex.map(lambda c: _collect_part(*c), counted))
    seen: set[tuple[int, int]] = set()
    out: dict[int, list[tuple[int, int]]] = {}
    for part in found:
        for p, ln, rid in part:
            if (p, ln) not in seen:
                seen.add((p, ln))
                out.setdefault(rid, []).append((p, ln))
    for pairs in out.values():
        pairs.sort()
    # Відповідь поширеного прізвища — мільйони пар; тримаємо лише останні кілька.
    while len(_ANSWERS) >= ANSWERS_KEEP:
        _ANSWERS.pop(next(iter(_ANSWERS)))
    _ANSWERS[key] = out
    return out


def _count_part(index: Any, terms: list[tuple[str, str, int]]) -> tuple[Any, Any, int]:
    """(searcher, запит, скільки документів він бере) для частини термів."""
    import tantivy

    schema = index.schema
    q = tantivy.Query.boolean_query([(tantivy.Occur.Should, tantivy.Query.fuzzy_term_query(
        schema, field, term, distance=d, transposition_cost_one=True, prefix=True))
        for field, term, d in terms])
    searcher = index.searcher()
    return searcher, q, searcher.search(q, limit=1, count=True).count or 0


def _collect_part(searcher: Any, q: Any, n: int) -> list[tuple[int, int, int]]:
    """(pid, рядок, прогін) документів, де збігся хоч один із термів."""
    if not n:
        return []
    # 🔴 Без `order_by_field`: збір у порядку поля бере в Tantivy ~2,5 КБ
    # тимчасової пам'яті на збіг, без нього — ~0,23 КБ (замір 22.10.2026). Рід
    # із профілем — 3,9 млн збігів, і вісім частин разом давали пік 4,9 ГБ у
    # головному процесі. Порядок наводить `by_run` уже на готових парах.
    hits = [addr for _k, addr in searcher.search(q, limit=n).hits]
    return [(int(p), int(ln), int(rid)) for p, ln, rid in zip(
        searcher.fast_field_values("pid", hits), searcher.fast_field_values("ln", hits),
        searcher.fast_field_values("run", hits), strict=True)
        if p is not None and ln is not None and rid is not None]


def known(stems: list[str]) -> bool:
    """Чи відповідь на ці стеми вже порахована в цьому процесі."""
    try:
        stamp = (path() / STATE).stat().st_mtime_ns
    except OSError:
        return False
    return (str(path()), tuple(stems), stamp) in _ANSWERS


def candidates(stems: list[str], run_ids: list[int] | None = None
               ) -> list[tuple[int, int]]:
    """(pid стору, номер рядка) рядків, де може стояти прізвище. `run_ids` — лише в цих прогонах."""
    got = by_run(stems)
    want = got.keys() if run_ids is None else run_ids
    return sorted({x for rid in want for x in got.get(rid, ())})


__all__ = ["SCHEMA", "TooBroad", "available", "by_run", "candidates", "covered", "exists", "known",
           "merge_cost", "merge_plan", "path", "query_terms", "segments_state", "state", "sync"]
