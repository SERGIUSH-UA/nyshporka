"""🗄 Текстовий стор: усе прочитане в одному файлі SQLite, з тригамним індексом.

## Навіщо

Пошук по декоду платив не за текст, а за файли. Заміряно 07.09.2026 на
приватному корпусі (1452 прогони, 582 тис. сторінок, понад мільйон дрібних
файлів на NTFS): `rg` по теці прогонів — 7–41 хв, одноразовий python по всіх
`*.txt` — 7 хв 38 с, свіп по gzip-індексу — хвилина, з якої 52 с іде на
розпакування. Ліміт командного рядка в 120 с перетворював це на роботу у фоні
й опитування `sleep`. Ворог — обхід дерева, і жоден швидший regex його не лікує.

Тут дерево обходиться ОДИН раз, при індексації. Далі кожне питання до тексту —
запит до одного файлу: без `glob`, без відкриття тисяч файлів, без розпакування
корпусу заради одного прізвища.

## Що лежить

`data/derived/text_store.v4.sqlite`:

* `runs` — прогін, його штамп свіжості, ключ справи, модель;
* `pages` — сторінка прогону з СИРИМ текстом (zlib), щоб контекст, регекс і
  картка справи не торкались диска з кадрами;
* `pages.boxes` — рамки рядків сторінки з `.lines.json` і наступники за
  колонкою одним стиснутим блобом (коли прогін записав геометрію). Окремої
  таблиці рядків немає: токени рядка — це сирий текст сторінки, порізаний тим
  самим виразом, а рамка потрібна лише після знахідки (кроп, контекст);
* `fts` — FTS5 з тригамами по НОРМАЛІЗОВАНОМУ рядку, без вмісту й без позицій
  (`detail=none`): лише «у яких рядках є ця трійка»;
* `pages.cands` — ГОТОВІ кандидати кожного рядка сторінки (норми одиночних
  слів, пар, трійок, склейок через рядок і через колонку), zlib. Це те, що
  тримав gzip-індекс, і саме тому він зіставляв за секунду: породити
  кандидати наново в Python для 700 тис. рядків коштувало 190 с на запит.

🔴 Rowid рядка = `сторінка × 4096 + номер рядка`. Це не оптимізація, а спосіб
не тримати таблицю на двадцять мільйонів рядків заради зв'язку «рядок →
сторінка»: сторінка й номер відновлюються двома діленнями.

🔴 Кожен нормалізований рядок обрамлений маркерами `|`: «| ivan kovals |».
Перенесене прізвище лишає на рядку лише свій початок — і саме В КІНЦІ рядка.
Фраза «doli |» знаходить такі хвости, не тягнучи за собою кожне «Долина» посеред
тексту: заміряно, що префікс без маркера дає 150 тис. зайвих рядків на корпус.

🔴 Норма — у індексі, сире — у рядку, і це навмисно. `normalize_archival`
транслітерує в латиницю, і пошук кириличного кореня в нормі дає завжди нуль
(так уже закривали напрям, у якому рід був). Тому стем шукається в `fts`, а
регекс людини — у сирому тексті сторінки (`pages.raw`), де стоїть те, що
прочитав рушій.

🔴 Схема 4 (13.11.2026) — удвічі менший стор. До неї той самий текст лежав
чотири рази: сирий, токенами в таблиці `lines`, кандидатами й тригамами з
позиціями. Замір на 8,9 млн рядків: 138 байтів на рядок → 70 (без `lines` —
95, FTS без позицій — ще −25), запис у півтора раза швидший. FTS без позицій
не приймає фраз, довших за трійку, тож фраза розкладається на «і»-трійки
(`_flat_expr`): це завжди ширше за фразу, тобто без втрат; зайвих рядків на
оцінку — до 4 % (12 прізвищ, широкий і вузький передфільтр).

## Як шукає

Тригамний індекс не рахує схожості. Він відповідає на одне питання: у яких
рядках є такий-от підрядок. Тому пошук іде в два кроки: FTS звужує корпус до
рядків, що містять хоч один k-грам стема, далі rapidfuzz судить кандидатів
цих рядків тими самими правилами, що й досі (`htr_store.page_candidates` +
`decode._matches`). Довжину k підбирає довжина стема: для повної форми
прізвища п'ять літер, для короткого кореня — три.

Заміряно на ф.904 (84 прогони, 32 тис. сторінок, 68 сторінок зі згадками роду,
які нинішній канал бачить із балом ≥ 78): передфільтр 5-грамами лишає 0.9%
рядків за 53 мс і не губить ЖОДНОЇ сторінки зі згадкою повної форми. Губляться
лише форми ІНШОГО прізвища з тим самим коренем — не через фільтр, а тому, що
вони не є формою стема.

🔴 Стор — похідне. Його можна видалити будь-коли: наступна індексація збере
його наново з прогонів. Тому він у `data/derived`, а не поруч із доказами.
"""
from __future__ import annotations

import array
import collections
import contextlib
import functools
import hashlib
import inspect
import io
import itertools
import json
import os
import re
import sqlite3
import sys
import time
import tokenize
import zlib
from bisect import bisect_right
from collections.abc import Callable, Generator, Iterator
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from nyshporka.core.envelope import Envelope

FILE = "text_store.v4.sqlite"
#: Файл стору до схеми 4. Чинний код його не читає; повна збірка
#: (`nysh text index`) прибирає його — див. `drop_legacy`.
LEGACY_FILE = "text_store.sqlite"
#: Маркер краю рядка в нормалізованому тексті індексу.
MARK = "|"
#: Версія схеми. Змінилась розкладка — старий файл перебудовується цілком.
SCHEMA = 4
#: Скільки рядків на сторінку вміщує rowid. Kraken на розвороті дає до ~300.
LINE_BITS = 12
MAX_LINES = (1 << LINE_BITS) - 1

#: Довжина k-грама передфільтра за довжиною стема.
#:
#: 🔴 Чотири, а не п'ять, для повних форм — куплено пропуском. Пари 5-грам
#: губили «dalicinskago» (96 балів, справжня згадка): пропуск однієї літери
#: зсуває всі 5-грами, і спільною лишається одна. Пари 4-грам із розривом ≥ 3
#: її ловлять («dali» + «cins») і при цьому дають МЕНШЕ рядків на корпус
#: (99 тис. проти 184 тис.), бо розрив вимагає двох далеких доказів.
#: Короткий корінь («kovals», 6 літер) лишається на тригамах.
def kgram_len(stem: str) -> int:
    return 4 if len(stem) >= 8 else 3


#: Скільки SQLite сам чекає чужий замок на запис, перш ніж відповісти «locked».
BUSY_TIMEOUT = 60.0
#: Скільки індексація одного прогону чекає стор, зайнятий іншою сесією
#: (`optimize` на 37 ГБ, перебудова), перш ніж здатися. Доти не чекала зовсім:
#: прогін мовчки йшов у `LOCKED_SKIPPED`, і справа після хмарного прогону
#: лишалась поза пошуком (24.09.2026 — дві справи).
INDEX_WAIT_SEC = 1800.0
#: Що каже поступ, поки прогін чекає чужого запису.
PHASE_WAIT = "чекаю стор: пише інша сесія"

#: Мінімальний розрив між двома грамами пари: далекі докази, не сусідні.
PAIR_GAP = 2
#: Стільки прогонів — «суттєва збірка», після якої варто злити сегменти FTS.
OPTIMIZE_MIN = 50
#: До скількох сторінок в області передфільтр бере ГОЛІ триграми. Заміряно
#: 08.09 на 36 прогонах (7.4 тис. стор.): триграми — 40 термів, 6 с, пропущено
#: 2 з 5376 хітів gzip; пари грам — 326 термів, 37 с, пропущено 341. На корпусі
#: триграми тягнуть 9.4 млн рядків, тож там лишаються пари.
TRIGRAM_SCOPE_PAGES = 60_000
#: Від якої довжини стема доказом є лише ПАРА грам. Коротшим вистачає одної:
#: заміряно, що пари губили «kovlskii», «fedor», «ivnova» (91–94 бали).
PAIR_MIN_LEN = 11


def path() -> Path:
    from nyshporka.core.workspace import workspace

    ws = workspace()
    return (ws.text_store_dir or ws.derived) / FILE


# ── схема ────────────────────────────────────────────────────────────────────
_DDL = """
create table if not exists meta(key text primary key, value text);
create table if not exists runs(
    id integer primary key, run text unique not null, stamp text not null,
    case_key text default '', case_dir text default '', model text default '',
    script text default '', engine_ids text default '[]',
    pages int default 0, lines int default 0, geo int default 0,
    indexed_at text default '', rules text default '');
create table if not exists pages(
    id integer primary key, run_id int not null, page text not null,
    stem text not null, nlines int default 0, geo int default 0, raw blob,
    cands blob, boxes blob);
create index if not exists pages_run on pages(run_id, stem);
create virtual table if not exists fts using fts5(
    norm, content='', tokenize='trigram', contentless_delete=1, detail=none);
create table if not exists sweeps(
    run_id int not null, key text not null, body blob, primary key(run_id, key));
"""


def connect(*, readonly: bool = False, migrate: bool = False,
            any_thread: bool = False) -> sqlite3.Connection:
    """З'єднання зі стором. Схема створюється при першому відкритті.

    🔴 WAL, бо стор читають під час індексації: пошук з іншої вкладки або
    агент не мусять чекати, поки збірка дійде до кінця корпусу.

    🔴 Стор чужої схеми ЗНОСИТЬ лише `migrate=True`, тобто явна збірка. Доти
    будь-який читач, що відкривав стор на запис (`is_fresh` з каналу якорів),
    після оновлення пакета мовчки дропав 6.5 ГБ (рецензія 08.09). Тепер
    невідповідність — помилка з підказкою, а не дія.

    `any_thread` — з'єднання відкриває потік-читач, а закриває викликач.
    """
    p = path()
    if readonly and not p.is_file():
        raise FileNotFoundError(str(p))
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(p, timeout=BUSY_TIMEOUT, check_same_thread=not any_thread)
    conn.execute("pragma journal_mode=wal")
    conn.execute("pragma synchronous=normal")
    # Потік-читач бере кожну сторінку один раз, і кеш йому ні до чого, а
    # 100 МБ на кожне з восьми з'єднань у кожному воркері свіпу — це гігабайти
    # (рецензія 20.10.2026).
    conn.execute(f"pragma cache_size={-8000 if any_thread else -100000}")
    if not readonly:
        _ensure_schema(conn, migrate=migrate)
    else:
        row = None
        with contextlib.suppress(sqlite3.Error):
            row = conn.execute("select value from meta where key='schema'").fetchone()
        if row is not None and int(row[0]) != SCHEMA:
            conn.close()
            raise RuntimeError(f"стор зібрано схемою {row[0]}, чинна {SCHEMA} — "
                               f"перебудувати: nysh text index --rebuild")
    return conn


def connect_ro() -> sqlite3.Connection:
    """З'єднання ЛИШЕ для читання (`mode=ro`, `query_only`): без `mkdir`, без
    перемикання журналу (`pragma journal_mode=wal` — це запис) і без схеми.

    Для звітів, що не пишуть у дані простору (`cases owners --audit`): звичайне
    `connect(readonly=True)` створює теку стору й перемикає журнал.

    `-wal`/`-shm` поруч зі стором SQLite може лишити й тут — це нормальний слід
    читача стору в WAL, не запис даних.
    🔴 Без `immutable=1`: у стор постійно пишуть інші сесії, а `immutable` на
    змінному файлі дає хибні читання (DEVIATIONS 31, рішення координатора)."""
    p = path()
    if not p.is_file():
        raise FileNotFoundError(str(p))
    uri = f"{p.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=BUSY_TIMEOUT)
    conn.execute("pragma query_only=1")
    return conn


def _add_run_rules_column(conn: sqlite3.Connection) -> None:
    """Відбиток правил на КОЖНОМУ прогоні, а не один на весь стор.

    🔴 Стало причиною тихої брехні 08.09.2026. `ensure_all(force, reset_rules)`
    стирала єдиний рядок `meta.rules`, і перший же переіндексований прогін
    ставив туди НОВИЙ відбиток — після чого стор рапортував «правила
    збігаються», хоч решта 1327 прогонів ще тримала старих кандидатів.
    Перебудову на 6.8 ГБ убило браком пам'яті посеред, і `nysh text state`
    показав «1328 із 1328 · застаріло 0» на сторі, де 234 прогони були
    зібрані іншим правилом склейки. Знайшлось це лише прямою звіркою блобів.

    Міграція нічого не вигадує: наявним рядкам ставиться той відбиток, який
    стор і так про себе заявляв. Це не робить їх доведено свіжими — це рівно
    та сама (слабша) заява, перенесена на рівень, де її видно поштучно.
    """
    have = {r[1] for r in conn.execute("pragma table_info(runs)")}
    if "rules" in have:
        return
    conn.execute("alter table runs add column rules text default ''")
    row = conn.execute("select value from meta where key='rules'").fetchone()
    if row:
        conn.execute("update runs set rules=?", (row[0],))
    conn.commit()


def _add_run_shared_column(conn: sqlite3.Connection) -> None:
    """Чий це прогін: порожньо — свій, інакше ім'я того, хто поділився.

    🔴 Міграцією, а не підняттям `SCHEMA`. Бамп версії зносить стор цілком і
    змушує перебирати прогони наново — на цій машині це 8 ГБ і години — заради
    одного порожнього поля, яке доіснуючим рядкам однаково нічого не дасть.
    Зразок узято з `_add_run_rules_column`: додати колонку, лишити наявним
    рядкам їхню (слабшу) заяву про себе.

    🔴 Навіщо взагалі в сторі: пошук зобов'язаний називати знаменник, а «не
    знайшлось на 3770 сторінках» звучить однаково на своєму декоді й на
    чужому — при тому, що чужий читала інша модель і відповідати за нього
    ніхто тут не може.
    """
    have = {r[1] for r in conn.execute("pragma table_info(runs)")}
    if "shared" in have:
        return
    conn.execute("alter table runs add column shared text default ''")
    conn.commit()


def _ensure_schema(conn: sqlite3.Connection, *, migrate: bool = False) -> None:
    conn.executescript(_DDL)
    with contextlib.suppress(sqlite3.Error):
        _add_run_rules_column(conn)
    with contextlib.suppress(sqlite3.Error):
        _add_run_shared_column(conn)
    row = conn.execute("select value from meta where key='schema'").fetchone()
    if row is None:
        conn.execute("insert into meta(key,value) values('schema',?)", (str(SCHEMA),))
        conn.commit()
    elif int(row[0]) != SCHEMA and not migrate:
        conn.close()
        raise RuntimeError(f"стор зібрано схемою {row[0]}, чинна {SCHEMA} — "
                           f"перебудувати: nysh text index --rebuild")
    elif int(row[0]) != SCHEMA:
        # Розкладка інша — перебудова цілком. Індекси попередньої схеми не
        # мають нічого, що варто рятувати: усе відтворюється з прогонів.
        # 🔴 `sweeps` — теж: його ключ — `runs.id`, а id нової збірки почнуться з
        # одиниці, тож рядки кешу старої схеми лягли б на чужі прогони.
        conn.executescript("drop table if exists fts; drop table if exists lines;"
                           "drop table if exists pages; drop table if exists runs;"
                           "drop table if exists sweeps; delete from meta;")
        conn.executescript(_DDL)
        conn.execute("insert into meta(key,value) values('schema',?)", (str(SCHEMA),))
        conn.commit()


def exists() -> bool:
    return path().is_file()


def legacy_files() -> list[Path]:
    """Файли стору попередньої схеми поруч із чинним (сам файл, WAL, кеш трійок)."""
    d = path().parent
    if not d.is_dir():
        return []
    return sorted(f for f in d.glob(f"{LEGACY_FILE}*") if f.is_file())


def drop_legacy() -> int:
    """Прибрати стор попередньої схеми. Повертає звільнені байти.

    🔴 Лише з повної збірки, не з точкової. Чинний код старий файл не читає,
    тож під час збірки він нічого не дає пошуку — а місця займає стільки ж,
    скільки новий стор, і на диску, де стор ледве вміщався, двом не стати.
    Стор — похідне: усе відтворюється з прогонів.
    """
    freed = 0
    for f in legacy_files():
        with contextlib.suppress(OSError):
            size = f.stat().st_size
            f.unlink()
            freed += size
    return freed


def _code_text(fn: Callable[..., Any]) -> str:
    """Текст функції без коментарів і порожніх рядків — тіло відбитка правил.

    🔴 Не `ast.dump`: його вивід залежить від версії Python (поля вузлів
    міняються між мінорними), і той самий код у venv на 3.12 і 3.13 давав два
    різні відбитки. Заміряно 07.10.2026: стор показував «3346 прогонів зібрані
    ІНШИМ правилом склейки» при тотожному коді, бо наглядач хмари індексує під
    3.12, а venv проєкту дослідження — під 3.13. Коментар tokenize знаходить однаково в усіх
    версіях, тож правка коментаря, як і раніше, перебудови не вимагає.
    """
    src = inspect.getsource(fn)
    lines = src.splitlines()
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.COMMENT:
            row, col = tok.start
            lines[row - 1] = lines[row - 1][:col]
    return "\n".join(ln.rstrip() for ln in lines if ln.strip())


@functools.lru_cache(maxsize=1)
def rules_hash() -> str:
    """Відбиток правил, з яких зроблені кандидати в блобах.

    🔴 Приймач для `pages.cands`: правила склейки (`page_candidates`),
    нормалізація й геометричні константи можуть змінитись без зміни `SCHEMA`,
    і стор тоді мовчки тримав би старих кандидатів під свіжими штампами.

    🪤 Рахується РАЗ НА ПРОЦЕС, і це не оптимізація. `inspect.getsource` бере
    текст із файла НА ДИСКУ за номерами рядків код-об'єкта: якщо модуль
    правлять, поки триває довга індексація, ті самі функції нарізаються по
    зсунутих рядках і відбиток міняється посеред заходу. Заміряно 08.09.2026 —
    доіндексація 234 прогонів проставила їм відбиток, якого немає в жодної
    версії коду, і стор виглядав змішаним при тотожних кандидатах.
    """
    from nyshporka import htr_store as S
    from nyshporka.utils import translit as T

    parts: list[str] = []
    # `page_candidates` тепер вьюха — правила живуть у повній версії, і саме
    # її зміна мусить робити кандидатів застарілими.
    for fn in (S.page_candidates_full, T.normalize_archival, T._digraphs, T._squash,
               successors, _geo_cands):
        try:
            # Без коментарів: правка коментаря не має вимагати перебудови.
            parts.append(_code_text(fn))
        except (OSError, TypeError, SyntaxError, tokenize.TokenError):
            parts.append(f"{fn.__module__}.{fn.__name__}")
    parts += [str(S.LINE_BREAK_WINDOW), str(COL_GAP), str(SUCC_REACH), str(MARK)]
    # 🔴 Таблиці зведення літер — ДАНІ, і текст функцій їх не бачить. 12.11.2026
    # у фолд додали ꙋ ѹ ѯ ѱ ѿ ѧ ꙗ ѥ ꙃ ѻ ѷ: ключі пошуку змінились, а відбиток —
    # ні, тож стор на 37 тис. прогонів лишився «свіжим» зі старими ключами, і
    # доганяти його довелося стороннім скриптом із власним станом. Тепер у
    # відбитку самі таблиці (у тому вигляді, в якому їх застосовує
    # `normalize_archival`) і вираз, що ріже рядок на токени.
    parts += [repr(sorted(T._PL_DIACRITICS.items())), repr(T._PL_DIGRAPHS),
              repr(sorted(T._TAIL_ARCHIVAL_TRANS.items())), S._TOKEN_RE.pattern]
    # 🔴 Префікс версії САМОГО відбитка. Спосіб рахувати (джерело → AST)
    # змінився в минулому коміті, і живий стор на 6.5 ГБ став «застарілим за
    # правилами» без жодної зміни правил (рецензія 08.09, третій раунд). Зміна
    # способу тепер видима як така, а дослідник приймає відбиток без
    # перебудови: `nysh text index --accept-rules`. v3 — текст без коментарів
    # замість `ast.dump`, що залежав від версії Python (див. `_code_text`).
    # v4 — у відбитку таблиці зведення літер і вираз токенів; фолд 12.11.2026
    # справді змінив ключі, тож цей перехід — перебудова, а не `--accept-rules`.
    return "v4:" + hashlib.blake2b("\n".join(parts).encode("utf-8"), digest_size=8).hexdigest()


def rules_stale(conn: sqlite3.Connection) -> bool:
    """Чи кандидати стору зроблені іншими правилами, ніж чинні."""
    row = conn.execute("select value from meta where key='rules'").fetchone()
    return bool(row) and row[0] != rules_hash()


def runs_of_other_rules(conn: sqlite3.Connection) -> list[str]:
    """Прогони, чиї кандидати зроблені НЕ чинним правилом склейки.

    🔴 Головна відмінність від `rules_stale`: там одна відповідь на весь стор,
    тут — поштучно. Перебудова, яку вбили посеред, лишає стор змішаним, і
    єдиний спільний відбиток тоді бреше на користь свіжості: він уже новий,
    бо його поставив перший переіндексований прогін.
    """
    h = rules_hash()
    try:
        return [r[0] for r in conn.execute(
            "select run from runs where coalesce(rules,'') <> ? order by run", (h,))]
    except sqlite3.Error:
        return []


def accept_rules() -> str:
    """Записати чинний відбиток правил як той, яким зібрано стор.

    Рішення дослідника, не автоматика: кажеться лише тоді, коли правила
    склейки насправді не мінялись (змінився спосіб їх рахувати), інакше
    кандидати в блобах лишаться старими під свіжим відбитком.
    """
    h = rules_hash()
    conn = connect()
    try:
        conn.execute("insert or replace into meta(key,value) values('rules',?)", (h,))
        # Заява стосується ВСІХ прогонів разом, тож і ставиться на всі: інакше
        # поштучний облік показував би незгоду там, де дослідник її щойно зняв.
        with contextlib.suppress(sqlite3.Error):
            conn.execute("update runs set rules=?", (h,))
        conn.commit()
    finally:
        conn.close()
    return h


# ── свіжість ─────────────────────────────────────────────────────────────────
def stamp_of(run: str) -> str:
    """Той самий штамп, що й у gzip-індексу: мета + тека, без обходу."""
    from nyshporka.search import decode as D

    return D.stamp_of(run)


def stamps_for(runs: list[str]) -> dict[str, str]:
    """`stamp_of` для багатьох прогонів: від `BULK_RUNS` — одним переліком кореня.

    🔴 Свіп по корпусу питав штамп кожного з 16 тис. прогонів по три `stat`,
    і не раз: свіжість, знаменник, ще раз після доіндексації — ~5 с послідовно
    перед кожним корпусним пошуком (замір 22.10.2026). Штамп той самий до байта
    (`decode.stamps_of`).
    """
    from nyshporka.search import decode as D

    if len(runs) >= BULK_RUNS:
        return D.stamps_of(runs)
    return {r: stamp_of(r) for r in runs}


#: Штампи прогонів на один захід — див. `one_stamps`.
_STAMPS: ContextVar[dict[str, Any] | None] = ContextVar("store_stamps", default=None)


@contextlib.contextmanager
def one_stamps() -> Iterator[None]:
    """Одне читання штампів стору на захід, доки захід сам нічого не пише.

    🔴 Пошук по серії питав усі штампи стору тричі на справу (свіп, знаменник,
    свіжість) — 3 с на 40 справ (замір 19.10.2026). Будь-який запис у стор
    (`_begin_write`) знімок скидає: прогін, доіндексований посеред заходу,
    видно одразу.
    """
    if _STAMPS.get() is not None:
        yield
        return
    tok = _STAMPS.set({})
    try:
        yield
    finally:
        _STAMPS.reset(tok)


def stamps(conn: sqlite3.Connection) -> dict[str, str]:
    snap = _STAMPS.get()
    if snap is not None and "v" in snap:
        return dict(snap["v"])
    got = {r[0]: r[1] for r in conn.execute("select run, stamp from runs")}
    if snap is not None:
        snap["v"] = got
        return dict(got)
    return got


def is_fresh(run: str, conn: sqlite3.Connection | None = None) -> bool:
    st = stamp_of(run)
    if not st:
        return False
    own = conn is None
    if own and not path().is_file():
        return False
    try:
        c = conn or connect(readonly=True)
    except RuntimeError:
        # Стор чужої схеми: для читача це «не свіжий», а не падіння —
        # канал якорів ішов би далі файлами, як і пошук.
        return False
    try:
        row = c.execute("select stamp from runs where run=?", (run,)).fetchone()
    finally:
        if own:
            c.close()
    return bool(row) and row[0] == st


# ── індексація ───────────────────────────────────────────────────────────────
_TOKEN_RE: re.Pattern[str] | None = None


def _tokens(s: str) -> list[str]:
    from nyshporka import htr_store as S

    return S._TOKEN_RE.findall(s)


def _norm(s: str) -> str:
    from nyshporka import htr_store as S

    return S._norm(s)


def _box4(b: Any) -> list[int] | None:
    """Рамка рядка `[x0, y0, x1, y1]` або `None`, коли рамки в рядка немає.

    🔴 Схема геометрії раннера прямо дозволяє `null` на місці рамки (рядок без
    межі й базової лінії, `runner._line_crops`). Доти тут стояло
    `int(v) for v in b[:4]` для кожної, і одна така рамка давала `TypeError`,
    який обривав увесь `text index` і доіндексацію в пошуку.
    """
    if not isinstance(b, (list, tuple)) or len(b) < 4:
        return None
    try:
        return [int(v) for v in b[:4]]
    except (TypeError, ValueError):
        return None


def _geometry_for(run_dir: Path, run: str, stem: str, nlines: int,
                  meta: dict[str, Any] | None = None) -> list[list[int] | None] | None:
    """Рамки рядків сторінки: свої, а як їх немає — з прогону-побратима.

    🔴 Голос Дяка не пише `.lines.json` — він читає ті самі рядки тією самою
    сегментацією, що й основний прогін, тож рамки в нього ТІ САМІ. Без цього
    другий голос лишався б без геометрії, а з нею у стора склейка за колонкою.
    Береться лише при збігу кількості рядків: інакше це інша нарізка.
    """
    from nyshporka.htr import layout as HL

    dirs = [run_dir]
    if "-" in run:
        base = run_dir.parent / run.rsplit("-", 1)[0]
        # 🔴 Побратим — лише прогін ТІЄЇ САМОЇ справи. Обрізання імені по
        # останньому дефісу з «met1863-904-25» давало «met1863-904» — іншу
        # справу, чиї рамки на коротких сторінках збігались числом рядків.
        if base.is_dir() and _same_case(meta, base):
            dirs.append(base)
    for d in dirs:
        data = HL.load_geometry(d, stem)
        if data is None:
            continue
        boxes = data.get("boxes") or []
        if boxes and len(boxes) == nlines:
            got = [_box4(b) for b in boxes]
            # Жодної цілої рамки — геометрії немає, а не «є, але порожня».
            return got if any(b is not None for b in got) else None
    return None


def _page_cands(lines: list[str]) -> dict[int, list[str]]:
    """Норми кандидатів кожного рядка — тими самими правилами, що й пошук.

    🔴 `page_candidates` не копіюється, а кличеться: друга копія правил
    склейки розійшлася б із першою тихо, і стор знаходив би не те, що вміє
    пояснити гортач.
    """
    from nyshporka import htr_store as S

    out: dict[int, list[str]] = {}
    for no, _raw, cands in S.page_candidates(lines):
        ns = [n for _w, n in cands if n]
        if ns:
            out[no] = ns
    return out


def _geo_cands(cands: dict[int, list[str]], lines: list[Line],
               succ: dict[int, int]) -> None:
    """Склейка за наступником на аркуші — хвіст рядка + голова того, що під ним.

    🔴 Кандидат кладеться на ОБИДВІ половини. Передфільтр знаходить або хвіст
    («doli |»), або голову («| scins»), і з якого боку прийде запит, наперед
    невідомо; кандидат на одній половині лишав би другий шлях сліпим.
    """
    first: dict[int, str] = {}
    last: dict[int, str] = {}
    for ln in lines:
        toks = ln.toks.split(" ")
        if toks and toks[0]:
            first[ln.no] = toks[0]
            last[ln.no] = toks[-1]
    for prev, nxt in succ.items():
        pt, head = last.get(prev, ""), first.get(nxt, "")
        if len(pt) < 3 or len(head) < 3 or len(pt) + len(head) < 7:
            continue
        n = _norm(pt + head)
        if not n:
            continue
        for target in (prev, nxt):
            cands.setdefault(target, []).append(n)


def _page_blob(lines: list[str], page_lines: list[Line], *, has_geo: bool,
               ) -> tuple[str, dict[int, int]]:
    """Текст блоба `pages.cands` сторінки і наступники за колонкою.

    🔴 Одна функція на збірку й на звірку (`verify`). Друга копія цих кількох
    рядків у звірці розійшлась би з першою так само тихо, як розходяться
    правила склейки, — і приймач мовчки перевіряв би сам себе.
    """
    cands = _page_cands(lines)
    succ = successors(page_lines) if has_geo else {}
    if succ:
        _geo_cands(cands, page_lines, succ)
    text = "\n".join(f"{no}\t{' '.join(ns)}" for no, ns in sorted(cands.items()) if ns)
    return text, succ


def _same_case(meta: dict[str, Any] | None, base: Path) -> bool:
    """Чи прогін `base` про ту саму справу, що й `meta`."""
    from nyshporka import htr_store as S

    if not meta:
        return False
    other = S.load_meta(base.name) or {}
    # Канонічні ключі: мета пише і шифру паспорта, і ключ до 0.22.
    key = S._canon_case_key((meta.get("case_key") or "").strip())
    okey = S._canon_case_key((other.get("case_key") or "").strip())
    cd, ocd = (meta.get("case_dir") or "").strip(), (other.get("case_dir") or "").strip()
    return bool((key and key == okey) or (cd and cd == ocd))


#: Типове `automerge` FTS5, коли в `fts_config` його не записано.
FTS_AUTOMERGE_DEFAULT = 4


def _fts_automerge(conn: sqlite3.Connection) -> int:
    """Поточне `automerge` таблиці `fts` (запис у `fts_config` або типове)."""
    row = None
    with contextlib.suppress(sqlite3.Error):
        row = conn.execute("select v from fts_config where k='automerge'").fetchone()
    try:
        return int(row[0]) if row is not None else FTS_AUTOMERGE_DEFAULT
    except (TypeError, ValueError):
        return FTS_AUTOMERGE_DEFAULT


@contextlib.contextmanager
def _no_automerge(conn: sqlite3.Connection) -> Iterator[None]:
    """Видалення з FTS без поступового злиття сегментів.

    🔴 Кожне видалення з FTS5 (`contentless_delete`) під типовим `automerge`
    платить частину «боргу злиття» — переписує великі сегменти, які лишила
    збірка без `optimize`. На сторі 74 ГБ це ~10 с на сторінку й WAL 2,3 ГБ в
    одній транзакції (розкладка плівки, 30.11.2026). Замір на синтетичному
    сторі (3,6 млн рядків, 408 МБ, SQLite 3.49): прогін 1000 стор. — 10,8 с і
    WAL 291 МБ під злиттям проти 0,2 с і 1 МБ без нього; ціна росла з числом
    видалених сторінок, доки борг не скінчився.

    Налаштування живе в `fts_config` (постійне), тож воно вимикається й
    повертається В ТІЙ САМІЙ транзакції: відкат повертає й його. Повертається
    до вставок, тож вставки зливають як завжди. Борг злиття платить `optimize`
    великої збірки, а не прибирання прогону.
    """
    prev = _fts_automerge(conn)
    if prev == 0:
        yield
        return
    conn.execute("insert into fts(fts, rank) values('automerge', 0)")
    done = False
    try:
        yield
        done = True
    finally:
        if done:
            # 🔴 Накопичене в пам'яті FTS скидається на диск ЩЕ без злиття. Без
            # цього скид при коміті бачив би вже повернуте `automerge` і платив
            # борг злиття за весь запис (стара SQLite без `flush` — як доти).
            with contextlib.suppress(sqlite3.OperationalError):
                conn.execute("insert into fts(fts) values('flush')")
        conn.execute("insert into fts(fts, rank) values('automerge', ?)", (prev,))


def _delete_run(conn: sqlite3.Connection, run_id: int) -> None:
    """Прибрати прогін зі стору (у транзакції викликача).

    Рядки FTS — по сторінці (`rowid` між межами сторінки): один спільний
    відрізок min..max зачепив би чужі сторінки, якщо id прогону не суміжні.
    Відкладене прибирання FTS (лише `pages`) не годиться: `pages.id` без
    AUTOINCREMENT, і сирітські рядки FTS лягли б на нову сторінку з тим самим id.
    """
    pids = [r[0] for r in conn.execute("select id from pages where run_id=?", (run_id,))]
    if pids:
        with _no_automerge(conn):
            for pid in pids:
                lo, hi = pid << LINE_BITS, ((pid + 1) << LINE_BITS) - 1
                conn.execute("delete from fts where rowid between ? and ?", (lo, hi))
    conn.execute("delete from pages where run_id=?", (run_id,))
    conn.execute("delete from sweeps where run_id=?", (run_id,))
    conn.execute("delete from runs where id=?", (run_id,))


def rename_runs(pairs: list[tuple[str, str]]) -> int:
    """Перейменувати прогони в сторі на місці (теку перейменовано). → скільки.

    Рядок `runs` лишається тим самим (`id`), тож сторінки, FTS, швидкий індекс і
    слід пошуку (`sweeps`) — разом із ним: «чи шукали» після перейменування не
    обнуляється. Штамп — мета й сама тека, перейменування його не міняє.
    """
    if not pairs or not exists():
        return 0
    conn = connect(migrate=True)
    try:
        _begin_write(conn, wait=INDEX_WAIT_SEC)
        n = 0
        for old, new in pairs:
            row = conn.execute("select id from runs where run=?", (old,)).fetchone()
            if not row:
                continue
            stale = conn.execute("select id from runs where run=?", (new,)).fetchone()
            if stale:
                _delete_run(conn, int(stale[0]))
            conn.execute("update runs set run=? where id=?", (new, int(row[0])))
            n += 1
        conn.commit()
    finally:
        conn.close()
    return n


# Скільки зниклих прогонів повна збірка прибирає сама. Більше — лише з явного
# `text index --prune`: зник корінь прогонів, диск не змонтовано, простір не той.
PRUNE_SAFE_SHARE = 0.5
PRUNE_SAFE_MIN = 50


def gone_runs(conn: sqlite3.Connection | None = None) -> list[str]:
    """Прогони, що лежать у сторі, а теки з `_htr_meta.json` на диску вже немає.

    🔴 Критерій — САМА тека, а не живий перелік `list_cases()`: прогін плівки,
    чиї сторінки забрали справи, у живому переліку відсутній, а тека його ціла,
    і його рядки стору — не сміття (відгук порталу №39, 05.12.2026).
    """
    from nyshporka.search import decode as D

    own = conn is None
    c: sqlite3.Connection = connect(readonly=True) if conn is None else conn
    try:
        names = [str(r) for (r,) in c.execute("select run from runs")]
    finally:
        if own:
            c.close()
    return [r for r in names if D._run_dir(r) is None]


def prune_gone(*, allow_mass: bool = False) -> dict[str, Any]:
    """Прибрати зі стору рядки прогонів, чиїх тек більше немає (відгук №39).

    Пошук ці рядки й так не бачить (область будується від диска), але вони
    займали місце, роздували «сторінок · рядків» у `text state` і вимикали
    швидкі шляхи «вся область = весь стор». Разом прибирається й індекс
    декоду (`decode_index/<прогін>.*`). Місце у файлі стору SQLite далі бере
    під нові рядки; зменшити сам файл — `text index --vacuum`.

    Запобіжник: коли кореня прогонів немає або зникла більша частина стору —
    нічого не прибирається без `allow_mass`, лише `refused` у відповіді.
    """
    from nyshporka import htr_store as S
    from nyshporka.search import decode as D

    out: dict[str, Any] = {"gone": 0, "pruned": 0, "refused": "", "runs": []}
    if not exists():
        return out
    if not S.htr_root().is_dir():
        out["refused"] = f"теки прогонів немає: {S.htr_root()}"
        return out
    conn = connect(migrate=True)
    try:
        total = int(conn.execute("select count(*) from runs").fetchone()[0])
        gone = gone_runs(conn)
        out["gone"] = len(gone)
        if not gone:
            return out
        if (not allow_mass and len(gone) > PRUNE_SAFE_MIN
                and len(gone) > total * PRUNE_SAFE_SHARE):
            out["refused"] = (f"зникли теки {len(gone)} з {total} прогонів стору — "
                              f"це схоже на не той корінь чи незмонтований диск")
            out["runs"] = gone[:20]
            return out
        _begin_write(conn, wait=INDEX_WAIT_SEC)
        for run in gone:
            for (run_id,) in conn.execute("select id from runs where run=?",
                                          (run,)).fetchall():
                _delete_run(conn, int(run_id))
        conn.commit()
        out["pruned"] = len(gone)
        out["runs"] = gone[:20]
    finally:
        conn.close()
    _drop_decode_indexes(set(gone), D.index_dir())
    return out


_DECODE_IDX_RE = re.compile(r"^(?P<run>.+)\.[0-9a-f]{12}\.v\d+\.idx\.gz$")


def _drop_decode_indexes(runs: set[str], folder: Path) -> int:
    """Прибрати файли індексу декоду цих прогонів. Скільки прибрано."""
    if not runs or not folder.is_dir():
        return 0
    n = 0
    for f in folder.iterdir():
        m = _DECODE_IDX_RE.match(f.name)
        if m and m["run"] in runs:
            with contextlib.suppress(OSError):
                f.unlink()
                n += 1
    return n


def vacuum() -> dict[str, int]:
    """Стиснути файл стору (`VACUUM`) — під замком на запис, на великому сторі довго.

    🔴 Лише з явного прохання: потрібне вільне місце розміром зі стор, а
    пошук і наглядачі хмари стоять, поки воно йде.
    """
    p = path()
    before = p.stat().st_size if p.is_file() else 0
    if not before:
        return {"before": 0, "after": 0}
    conn = connect(migrate=True)
    try:
        conn.execute("vacuum")
    finally:
        conn.close()
    return {"before": before, "after": p.stat().st_size}


def _locked_error(exc: sqlite3.OperationalError) -> bool:
    msg = str(exc).lower()
    return "locked" in msg or "busy" in msg


def _begin_write(conn: sqlite3.Connection, *, wait: float,
                 waiting: Callable[[], None] | None = None) -> None:
    """Транзакція із замком на запис ОДРАЗУ (`begin immediate`).

    🔴 Не простий `begin`. Відкладена транзакція спершу читала (`runs`), а
    писати пробувала вже після чужого коміту — і SQLite у режимі WAL відповідає
    на це «locked» одразу, без очікування `BUSY_TIMEOUT`: знімок, з якого
    читали, застарів. Повна індексація комітить після кожного прогону, тож
    паралельний `index --case` програвав майже завжди (тест
    `test_index_waits_for_another_writer_instead_of_skipping`).

    Замок, який чужа сесія тримає довше за `BUSY_TIMEOUT` (`optimize`,
    перебудова), чекається повторами до `wait` секунд.
    """
    snap = _STAMPS.get()
    if snap is not None:
        snap.pop("v", None)
    deadline = time.monotonic() + wait
    while True:
        try:
            conn.execute("begin immediate")
            return
        except sqlite3.OperationalError as exc:
            if not _locked_error(exc) or time.monotonic() >= deadline:
                raise
            if waiting:
                waiting()
            time.sleep(1.0)


def index_run(conn: sqlite3.Connection, run: str, *, wait: float = 0.0,
              waiting: Callable[[], None] | None = None) -> int:
    """Проіндексувати один прогін примусово. Повертає число рядків."""
    got = _index(conn, run, only_stale=False, wait=wait, waiting=waiting)
    return int(got or 0)


def index_run_if_stale(conn: sqlite3.Connection, run: str, *, wait: float = 0.0,
                       waiting: Callable[[], None] | None = None) -> int | None:
    """Проіндексувати прогін, якщо він ще застарілий. `None` — уже свіжий.

    🔴 Свіжість перевіряється ПІД замком на запис: поки цей процес чекав, той
    самий прогін міг проіндексувати інший (наглядач хмари й сесія агента після
    тієї самої справи). Тоді вдруге він не збирається — запити зливаються.
    """
    return _index(conn, run, only_stale=True, wait=wait, waiting=waiting)


def _run_key(run: str, meta: dict[str, Any]) -> str:
    """Ключ справи прогону для стору — рішення реєстру, а не сирий ключ мети.

    🔴 Мета прогону незмінна, тож після `cases bind` у ній лишається старий
    ключ (`DAVIO/10800/1/8` замість `DAVIO/800/1/8a`), і `text index --rebuild`
    переписував його в стор знову (відгук 18.10.2026). Нерозв'язаний прогін
    лишає ключ мети як був.
    """
    from nyshporka import htr_store as S

    raw = (meta.get("case_key") or "").strip()
    try:
        row = _ROWS.get(run) or next(
            (r for r in S.list_cases() if r.get("name") == run),
            {"name": run, "case_key": raw})
        return S.proven_key(row, _bound())
    except Exception:
        return raw


_BOUND: tuple[Any, dict[str, str | None]] | None = None
#: Рядки переліку прогонів на час одного проходу `ensure_all`.
_ROWS: dict[str, dict[str, Any]] = {}


def _bound() -> dict[str, str | None]:
    """Прив'язки людини, перечитані лише коли змінився `overrides.json`.

    Стор збирає тисячі прогонів поспіль, а прив'язок — одиниці.
    """
    global _BOUND
    from nyshporka import htr_store as S
    from nyshporka.cases.resolve import overrides_path

    try:
        st = overrides_path().stat()
        sig: Any = (st.st_mtime_ns, st.st_size)
    except OSError:
        sig = None
    if _BOUND is None or _BOUND[0] != sig:
        _BOUND = (sig, S._bound_runs())
    return _BOUND[1]


def _hidden_of(run: str, stamp: str) -> frozenset[str]:
    """Сховані сторінки прогону плівки (`cases.owners`); нічого не сховано — порожньо.

    ⚡ Питаємо власників лише тоді, коли штамп прогону несе частину `|o:`: без
    неї схованого немає за побудовою (`owners.suffix_of`), а питання на кожен
    прогін коштувало б саме того, чого масова правка мет не має платити."""
    from nyshporka.cases import owners as OW

    if not OW.o_part(stamp):
        return frozenset()
    return OW.hidden(run) or frozenset()


def _text_unchanged(d: Path, pages: int, indexed_at: str,
                    hidden: frozenset[str] = frozenset()) -> bool:
    """Чи текст прогону той самий, що ліг у стор, — хоч штамп мети й інший.

    🔴 Штамп — час і розмір `_htr_meta.json` та теки, а мету переписує багато
    що, крім читання: позначка проєкту, постійна тека справи, ключ. Одна така
    правка 22.10.2026 зробила «застарілими» 9 394 прогони з 16 079, і пошук
    пропонував перечитати в стор 3,4 млн сторінок, яких ніхто не міняв.

    Тож штамп — лише сигнал «могло змінитись», а відповідь дає сам текст:
    скільки `.txt` і чи жоден файл прогону (крім мети) не новіший за збірку.
    Час — файлової системи цієї машини, а не годинника в меті: прогін із хмари
    приходить із часом машини, що його читала.

    `hidden` — сховані сторінки прогону плівки: у стор вони не лягають (`_run_head`),
    тож і рахуватись проти `pages` не мусять. 🔴 Доти лічились усі `.txt`, і прогін
    плівки зі схованими сторінками не проходив як «змінилась лише мета» НІКОЛИ:
    кожна позначка проєкту чи перенесення кадрів давали повне перечитування, а
    регекс до того бачив його поза стором.
    """
    try:
        # Мікросекунди (з 0.37) відкидаються: секунда вниз — помилка в обережний бік.
        since = time.mktime(time.strptime(indexed_at[:19], "%Y-%m-%dT%H:%M:%S"))
    except (ValueError, OverflowError):
        return False
    n = 0
    try:
        with os.scandir(d) as it:
            for e in it:
                name = e.name
                if name.startswith("_htr_meta") or name.endswith(".tmp") or not e.is_file():
                    continue
                # Секунда збірки обрізана вниз: файл тієї самої секунди — «новіший»,
                # і прогін переіндексується. Помилка лише в обережний бік.
                if e.stat().st_mtime >= since:
                    return False
                if name.endswith(".txt") and name[:-4] not in hidden:
                    n += 1
    except OSError:
        return False
    return n > 0 and n == pages


#: Сторінка для вставки: ім'я, основа, рядків у файлі, чи є рамки, сирий текст
#: і кандидати (zlib), рамки (`_boxes_pack`) або `None`, рядків із токенами,
#: рядки FTS (номер рядка, норма).
ParsedPage = tuple[str, str, int, int, bytes, bytes, "bytes | None", int,
                   "list[tuple[int, str]]"]
#: Чисел на рядок у блобі рамок: номер, x0, y0, x1, y1, наступник (0 — немає).
BOX_INTS = 6


def _boxes_pack(lines: list[Line], succ: dict[int, int]) -> bytes | None:
    """Рамки й наступники сторінки → стиснутий блоб; без рамок — `None`.

    int32 від молодшого байта, по `BOX_INTS` чисел на рядок із рамкою. Сусідні
    рядки схожі, тож zlib стискає це до ~6 байтів на рядок — проти ~40 у
    таблиці `lines`, де кожен рядок ніс ще й свій rowid і токени.
    """
    a = array.array("i")
    for ln in lines:
        if ln.box is None:
            continue
        a.extend((ln.no, ln.box[0], ln.box[1], ln.box[2], ln.box[3], succ.get(ln.no, 0)))
    if not a:
        return None
    if sys.byteorder == "big":
        a.byteswap()
    return zlib.compress(a.tobytes(), 6)


def _boxes_unpack(blob: bytes | None
                  ) -> dict[int, tuple[tuple[int, int, int, int], int | None]]:
    """Блоб рамок → {номер рядка: (рамка, наступник або None)}."""
    if not blob:
        return {}
    a = array.array("i")
    a.frombytes(zlib.decompress(blob))
    if sys.byteorder == "big":
        a.byteswap()
    return {a[i]: ((a[i + 1], a[i + 2], a[i + 3], a[i + 4]), a[i + 5] or None)
            for i in range(0, len(a) - BOX_INTS + 1, BOX_INTS)}


def parse_run(run: str) -> dict[str, Any] | None:
    """Усе, що прогін дає стору, — БЕЗ з'єднання зі стором. `None` — теки немає.

    🔴 Розбір окремо від запису (13.11.2026). Доти `_index` брав замок на запис
    до першого читання файла й тримав його весь прогін: читання `.txt` і
    геометрії, кандидати, нормалізація, стиснення йшли під замком, тож ні
    другий процес, ні друге ядро нічого не давали. Замір на 290 тис. рядків:
    розбір — 21,6 с, сам запис готового в SQLite — 2,8 с. Тепер розбір не
    тримає нічого, і його можна рахувати в кількох процесах (`ensure_all`).

    Повертає лише прості типи: результат їде між процесами. Номери рядків —
    у межах сторінки; `rowid` FTS складає письменник, бо `pages.id` видає стор.
    """
    got = _run_head(run)
    if got is None:
        return None
    got["pages"] = parse_pages(run, got.pop("txts"))
    return got


def _run_head(run: str) -> dict[str, Any] | None:
    """Шапка прогону для стору й перелік його `.txt` — без читання сторінок."""
    from nyshporka import htr_store as S
    from nyshporka.search import decode as D

    d = D._run_dir(run)
    if d is None:
        return None
    # 🔴 Прогін плівки лягає в стор лише живими сторінками (`cases.owners`):
    # решту вже несуть прогони справ. Сховане й штамп — з того самого стану
    # власників, тож свіжість (`|o:` у штампі) відповідає тому, що лягло.
    from nyshporka.cases import owners as OW

    # Одне питання власникам: штамп будується з того самого схованого, що й
    # перелік сторінок, — інакше нова епоха між двома питаннями дала б штамп
    # одного стану при сторінках іншого (рецензія 07.12).
    got = OW.hidden(run)
    hidden = got or frozenset()
    base = D.stamp_base(run)
    stamp = base + OW.suffix_of(got) if base else ""
    meta = S.load_meta(run) or {}
    txts = [t.name for t in sorted(d.glob("*.txt")) if t.stem not in hidden]
    return {"run": run, "stamp": stamp, "txts": txts,
            "case_key": (meta.get("case_key") or ""),
            "case_dir": meta.get("case_dir") or "", "model": meta.get("model") or "",
            "script": meta.get("script") or "",
            "engine_ids": json.dumps(S.run_engine_ids(meta)), "shared": S.shared_of(meta)}


#: Мета прогону в робітникові: шматки одного прогону йдуть підряд, а мета
#: великої справи — мегабайти JSON, які не варто читати на кожен шматок.
_PARSE_META: tuple[str, dict[str, Any], dict[str, str]] | None = None


def parse_pages(run: str, names: list[str]) -> list[ParsedPage]:
    """Сторінки прогону (імена `.txt`) → готове до вставки. Сторінки незалежні:
    склейки переносу живуть у межах аркуша, тож прогін можна ділити на шматки."""
    global _PARSE_META
    from nyshporka import htr_store as S
    from nyshporka.search import decode as D

    d = D._run_dir(run)
    if d is None:
        return []
    # Ключ — зі штампом: перечитаний прогін має те саме ім'я й іншу мету.
    # 🔴 Штамп — без частини власників: імена сторінок від неї не залежать, а
    # питання про неї в процесі-робітникові рахувало б облік усіх плівок (відгук 58).
    key = f"{run}|{D.stamp_base(run)}"
    if _PARSE_META is None or _PARSE_META[0] != key:
        meta = S.load_meta(run) or {}
        # Чого нема в меті голосу — ім'я кадру з базового прогону (відгук №38).
        _PARSE_META = (key, meta, S.stem_pages(run, meta))
    _key, meta, stem2page = _PARSE_META
    pages: list[ParsedPage] = []
    for name in names:
        txt = d / name
        try:
            text = txt.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lines = text.splitlines()
        if len(lines) > MAX_LINES:
            lines = lines[:MAX_LINES]
        # 🔴 Без запису в меті сторінка зветься ОСНОВОЮ імені, не «0002.txt»:
        # ім'я з «.txt» протікало у вердикти та кроп як неіснуючий скан.
        page = stem2page.get(txt.stem, txt.stem)
        boxes = _geometry_for(d, run, txt.stem, len(lines), meta)
        page_lines: list[Line] = []
        for i, ln in enumerate(lines, 1):
            toks = _tokens(ln)
            if not toks:
                continue
            b = boxes[i - 1] if boxes else None
            page_lines.append(Line(i, " ".join(toks),
                                   (b[0], b[1], b[2], b[3]) if b else None))
        blob, succ = _page_blob(lines, page_lines, has_geo=bool(boxes))
        ftsrows: list[tuple[int, str]] = []
        for pl in page_lines:
            norms = " ".join(_norm(tk) for tk in pl.toks.split(" ") if len(tk) >= 3)
            if norms:
                ftsrows.append((pl.no, f"{MARK} {norms} {MARK}"))
        pages.append((page, txt.stem, len(lines), int(boxes is not None),
                      zlib.compress("\n".join(lines).encode("utf-8"), 6),
                      zlib.compress(blob.encode("utf-8"), 6),
                      _boxes_pack(page_lines, succ), len(page_lines), ftsrows))
    return pages


def _settle_fresh(conn: sqlite3.Connection, run: str, stamp: str) -> bool:
    """Під замком: чи прогін уже свіжий (тоді транзакцію закрито, `True`).

    Свіжий — той самий штамп і відбиток правил; або змінилась лише мета, і
    тоді поновлюються штамп і поля з неї, а текст лишається як був.
    """
    from nyshporka import htr_store as S
    from nyshporka.cases.owners import o_part
    from nyshporka.search import decode as D

    row = conn.execute("select stamp, coalesce(rules,''), coalesce(indexed_at,''), "
                       "coalesce(pages,0) from runs where run=?", (run,)).fetchone()
    if row and stamp and row[0] == stamp and row[1] == rules_hash():
        conn.rollback()
        return True
    d = D._run_dir(run)
    # 🔴 «Змінилась лише мета» — лише коли частина власників штампа та сама:
    # інакше перехід «усі сторінки → підмножина» лише перештампувався б, а
    # забрані справами сторінки лишились би в сторі вдруге.
    if (row and stamp and d is not None and row[1] == rules_hash()
            and o_part(str(row[0])) == o_part(stamp)
            and _text_unchanged(d, int(row[3]), str(row[2]), _hidden_of(run, stamp))):
        meta = S.load_meta(run) or {}
        conn.execute(
            "update runs set stamp=?, case_key=?, case_dir=?, model=?, script=?, "
            "engine_ids=?, shared=? where run=?",
            (stamp, _run_key(run, meta), meta.get("case_dir") or "",
             meta.get("model") or "", meta.get("script") or "",
             json.dumps(S.run_engine_ids(meta)), S.shared_of(meta), run))
        conn.commit()
        return True
    return False


def _write_parsed(conn: sqlite3.Connection, got: dict[str, Any], *,
                  merge: bool = True) -> int:
    """Під замком: старе геть, розібране (`parse_run`) — у стор. Число рядків.

    🔴 Спершу видалення старого, потім вставка нового, і все в ОДНІЙ
    транзакції: обірваний захід (Ctrl+C, диск) лишає стор у попередньому
    стані, а не з половиною справи під свіжим штампом.

    ⏱ `merge=False` — вставка без поступового злиття сегментів FTS (як
    видалення в `_delete_run`). Кожна вставка під `automerge` платить частину
    боргу злиття всього стору: на живому сторі 75 ГБ прогін плівки (406 стор.,
    35 832 рядки) писався 6–69 с, без злиття — 0,1 с (замір 09.12.2026). Пачка
    `cases batch` із 252 прогонів через це йшла ~70 хв. Борг тоді платить
    `optimize` збірки або звичайний `text index`, який зливає як завжди.
    """
    with contextlib.nullcontext() if merge else _no_automerge(conn):
        n = _put_parsed(conn, got)
    conn.commit()
    return n


def _put_parsed(conn: sqlite3.Connection, got: dict[str, Any]) -> int:
    """Тіло `_write_parsed` без коміту (коміт — у викликача)."""
    run = str(got["run"])
    old = conn.execute("select id from runs where run=?", (run,)).fetchone()
    if old:
        _delete_run(conn, int(old[0]))
    if not got["pages"]:
        # 🔴 Тека без жодного `.txt` у стор не лягає: рядок `runs` зі штампом
        # робив її «свіжою» і «прочесаною», тобто знаменник ріс на прогін, у
        # якому нема чого шукати (рецензія 08.09, третій раунд).
        return 0
    if conn.execute("select 1 from meta where key='rules'").fetchone() is None:
        conn.execute("insert into meta(key,value) values('rules',?)", (rules_hash(),))
    cur = conn.execute(
        "insert into runs(run, stamp, case_key, case_dir, model, script, engine_ids, "
        "indexed_at, rules, shared) values(?,?,?,?,?,?,?,?,?,?)",
        (run, got["stamp"], _run_key(run, {"case_key": got["case_key"]}), got["case_dir"],
         got["model"], got["script"], got["engine_ids"],
         # 🔴 З мікросекундами: позначка тексту швидкого індексу (`fastidx`) —
         # саме вона, і перечитаний у ту саму секунду прогін (SQLite міг видати
         # той самий id) інакше лишився б «тим самим».
         datetime.now().isoformat(timespec="microseconds"),
         rules_hash(), got["shared"]))
    run_id = int(cur.lastrowid or 0)
    n_lines = n_geo = 0
    for page, stem, nlines, geo, raw, cands, boxes, n_rows, ftsrows in got["pages"]:
        cur = conn.execute(
            "insert into pages(run_id, page, stem, nlines, geo, raw, cands, boxes) "
            "values(?,?,?,?,?,?,?,?)", (run_id, page, stem, nlines, geo, raw, cands, boxes))
        base = int(cur.lastrowid or 0) << LINE_BITS
        conn.executemany("insert into fts(rowid,norm) values(?,?)",
                         [(base + no, norm) for no, norm in ftsrows])
        n_lines += n_rows
        n_geo += geo
    conn.execute("update runs set pages=?, lines=?, geo=? where id=?",
                 (len(got["pages"]), n_lines, n_geo, run_id))
    return n_lines


def _index(conn: sqlite3.Connection, run: str, *, only_stale: bool, wait: float,
           waiting: Callable[[], None] | None,
           parsed: dict[str, Any] | None = None, merge: bool = True) -> int | None:
    """Проіндексувати один прогін. Повертає число рядків.

    Замок на запис береться двічі й обидва рази ненадовго: спершу — спитати,
    чи прогін уже свіжий (тоді його й не розбирають), удруге — покласти
    розібране. Між ними (`parse_run`) стор вільний для інших письменників, тож
    свіжість під другим замком питається знову: прогін міг зібрати сусід.
    `parsed` — уже розібране робітником `ensure_all`.
    """
    from nyshporka.search import decode as D

    if D._run_dir(run) is None:
        return 0
    if only_stale and parsed is None:
        _begin_write(conn, wait=wait, waiting=waiting)
        if _settle_fresh(conn, run, stamp_of(run)):
            return None
        conn.rollback()
    got = parsed if parsed is not None else parse_run(run)
    if got is None:
        return 0
    _begin_write(conn, wait=wait, waiting=waiting)
    if only_stale and _settle_fresh(conn, run, str(got["stamp"])):
        return None
    return _write_parsed(conn, got, merge=merge)


def meta_only_check(conn: sqlite3.Connection) -> Callable[[str], bool]:
    """Предикат `_ParseAhead`: прогін змінився лише метою — штампувати без розбору.

    🔴 Власники кадрів змінились (`|o:`) — це зміна тексту в сторі, не мети."""
    from nyshporka.cases.owners import o_part
    from nyshporka.search import decode as D

    rules_now = rules_hash()
    rows = {str(r[0]): (int(r[1] or 0), str(r[2] or ""), str(r[3] or ""))
            for r in conn.execute(
                "select run, coalesce(pages,0), coalesce(indexed_at,''), "
                "coalesce(stamp,'') from runs where coalesce(rules,'')=?", (rules_now,))}

    def meta_only(run: str) -> bool:
        row = rows.get(run)
        d = D._run_dir(run) if row else None
        if not row or d is None:
            return False
        now = stamp_of(run)
        return (o_part(row[2]) == o_part(now)
                and _text_unchanged(d, row[0], row[1], _hidden_of(run, now)))

    return meta_only


def restamp_meta_only(runs: list[str], *, conn: sqlite3.Connection | None = None,
                      cancel: Callable[[], bool] | None = None,
                      stamps: dict[str, str] | None = None) -> int:
    """Прогони, у яких змінилась ЛИШЕ мета, — новий штамп без перечитування. Скільки поновлено.

    🔴 04.11.2026: перенесення кадрів переписало `case_dir` у меті прогонів одного опису, і
    `text grep` по ньому прочесав 9 прогонів із 328 — решта стала «застарілою», хоча текст
    той самий. Збірка (`_index`) уже з 22.10 знала, як це відрізнити (`_text_unchanged`:
    кількість `.txt` і жоден файл прогону, крім мети, не новіший за `indexed_at`), а пошук
    — ні: регекс не доганяв стор зовсім, свіп — лише в межах бюджету. Перевірка — один
    перелік теки прогону, тож без бюджету; справжня зміна тексту лишається на збірку.

    Запис — коротким замком (`BUSY_TIMEOUT`): стор тримає інша сесія — прогін лишається
    застарілим, і відповідь каже про нього тривогою, а не чекає.
    """
    from nyshporka.cases.owners import o_part
    from nyshporka.search import decode as D

    if not runs or not exists():
        return 0
    own = conn is None
    c = conn or connect()
    n = 0
    try:
        rules_now = rules_hash()
        rows = {str(r[0]): (str(r[1]), str(r[2] or ""), int(r[3] or 0), str(r[4] or ""))
                for r in c.execute("select run, stamp, coalesce(indexed_at,''), "
                                   "coalesce(pages,0), coalesce(rules,'') from runs")}
        st = stamps if stamps is not None else stamps_for(runs)
        for r in runs:
            if cancel and cancel():
                break
            row = rows.get(r)
            s = st.get(r)
            if not row or not s or row[0] == s or row[3] != rules_now:
                continue
            if o_part(row[0]) != o_part(s):
                # Змінились власники кадрів — це зміна тексту в сторі, не мети.
                continue
            d = D._run_dir(r)
            if d is None or not _text_unchanged(d, row[2], row[1], _hidden_of(r, s)):
                continue
            try:
                if index_run_if_stale(c, r) is None:
                    n += 1
            except sqlite3.OperationalError as exc:
                if not _locked_error(exc):
                    raise
                with contextlib.suppress(sqlite3.Error):
                    c.rollback()
                break
    finally:
        if own:
            c.close()
    return n


def ensure(run: str, conn: sqlite3.Connection | None = None) -> bool:
    own = conn is None
    c = conn or connect()
    try:
        if is_fresh(run, c):
            return True
        got = index_run_if_stale(c, run)
        return got is None or got > 0
    finally:
        if own:
            c.close()


#: Прогони, які остання збірка пропустила через замок іншої сесії. Мовчазний
#: пропуск виглядав як «тека без .txt» (рецензія 08.09, третій раунд).
LOCKED_SKIPPED: list[str] = []


#: Від скількох прогонів збірка розбирає їх у процесах-робітниках: старт
#: процесу — секунди, на одній справі він дорожчий за саму роботу.
PARALLEL_RUNS = 8
#: Скільки розібраних шматків на робітника чекає письменника. Розібране —
#: це готова вставка в пам'яті (≈150 байтів на рядок), тож черга обмежена:
#: письменник відстав — робітники стоять, а не їдять пам'ять.
AHEAD_PER_WORKER = 3
#: Скільки сторінок в одному завданні робітника.
CHUNK_PAGES = 64
#: Пам'ять одного робітника розбору, ГБ, — для розрахунку їх числа від заліза.
INDEX_WORKER_GB = 0.6
#: Перебити число робітників розбору (1 — усе в одному процесі, як раніше).
INDEX_WORKERS_ENV = "NYSHPORKA_INDEX_WORKERS"


def index_workers(n_runs: int) -> int:
    """Скільки процесів дати розбору прогонів: від заліза, не більше прогонів."""
    raw = os.environ.get(INDEX_WORKERS_ENV, "").strip()
    try:
        n = int(raw) if raw else 0
    except ValueError:
        n = 0
    if n <= 0:
        n = _hardware_workers(INDEX_WORKER_GB) if n_runs >= PARALLEL_RUNS else 1
    return max(1, min(n, n_runs))


class _ParseAhead:
    """Розбір прогонів наперед у процесах, видача — у порядку переліку.

    🔴 Порядок запису лишається порядком переліку: сторінки прогону лягають у
    стор підряд, і на цьому тримається пошук у межах справи (`_fts_rows` бере
    відрізок rowid). Тому робітники лише рахують, а пише один процес.

    🔴 Одиниця роботи — шматок сторінок, а не прогін. Прогони різняться на три
    порядки (сотня рядків — пів мільйона); коли завданням був цілий прогін,
    великий розбирався одним ядром, черга за ним стояла, і письменник 40 %
    часу чекав (замір 13.11.2026: 6 і 10 робітників давали ті самі 40 тис.
    рядків/с).

    Прогін, у якого змінилась лише мета, наперед не розбирається: його
    закриває `_settle_fresh` без читання тексту (22.10.2026 таких було 9 394).
    """

    def __init__(self, todo: list[str], conn: sqlite3.Connection, *, force: bool) -> None:
        self._tasks = self._plan(todo)
        #: (прогін, шапка або None, майбутній шматок або None) у порядку переліку.
        self._queue: collections.deque[tuple[str, Any, Any]] = collections.deque()
        self._pool: Any = None
        self._meta_only: Callable[[str], bool] = lambda run: False
        self._workers = index_workers(len(todo))
        if self._workers <= 1:
            return
        import multiprocessing as mp
        from concurrent.futures import ProcessPoolExecutor

        from nyshporka.core.workspace import workspace

        if not force:
            self._meta_only = meta_only_check(conn)
        self._pool = ProcessPoolExecutor(
            max_workers=self._workers, mp_context=mp.get_context("spawn"),
            initializer=_block_init, initargs=(workspace(),))

    def _plan(self, todo: list[str]) -> Iterator[tuple[str, Any, Any]]:
        """Завдання в порядку переліку: перший шматок прогону несе його шапку."""
        for run in todo:
            if self._meta_only(run):
                yield run, None, None
                continue
            head = _run_head(run)
            if head is None:
                yield run, None, None
                continue
            names: list[str] = head.pop("txts")
            chunks = [names[i:i + CHUNK_PAGES] for i in range(0, len(names), CHUNK_PAGES)]
            head["chunks"] = len(chunks)
            head["pages"] = []
            if not chunks:
                yield run, head, None
            for k, chunk in enumerate(chunks):
                yield run, (head if k == 0 else None), chunk

    def _refill(self) -> None:
        while self._pool is not None and len(self._queue) < self._workers * AHEAD_PER_WORKER:
            task = next(self._tasks, None)
            if task is None:
                return
            run, head, chunk = task
            fut = self._pool.submit(parse_pages, run, chunk) if chunk is not None else None
            self._queue.append((run, head, fut))

    def take(self, run: str) -> dict[str, Any] | None:
        """Розібране для `run`, або `None` — тоді `_index` розбере сам."""
        if self._pool is None:
            return None
        self._refill()
        name, head, fut = self._queue.popleft()
        if name != run:
            raise RuntimeError(f"порядок розбору зламано: чекав {run}, прийшов {name}")
        if head is None:
            return None
        left = int(head.pop("chunks"))
        while True:
            if fut is not None:
                head["pages"] += fut.result()
                left -= 1
            self._refill()
            if left <= 0:
                return dict(head)
            name, _none, fut = self._queue.popleft()
            if name != run:
                raise RuntimeError(f"порядок розбору зламано: чекав {run}, прийшов {name}")

    def close(self) -> None:
        pool, self._pool = self._pool, None
        self._queue.clear()
        if pool is not None:
            pool.shutdown(wait=True, cancel_futures=True)


def ensure_all(runs: list[str], *, force: bool = False, reset_rules: bool = False,
               progress: Callable[[int, int, str], None] | None = None,
               optimize: bool | None = None,
               ) -> Iterator[str]:
    """Догнати стор по переліку прогонів, звітуючи про кожен.

    Генератор навмисно: перша збірка корпусу триває десятки хвилин, і той, хто
    її запустив, мусить бачити, де вона зараз. `force` перебудовує й свіже —
    після зміни правил розбору токенів чи геометрії.

    `optimize` — злиття ВСІХ сегментів FTS у кінці. Типово воно йде з `force`
    або після ≥`OPTIMIZE_MIN` зібраних прогонів. `False` — для точкової
    переіндексації кількох прогонів (розбивка теки, прийом пакета): злиття
    стору на десятки ГБ під write-lock коштувало хвилин на кожну теку й
    тримало замок для сусідніх процесів (14.10.2026).
    """
    from nyshporka.core import progress as P

    built = 0
    LOCKED_SKIPPED.clear()
    conn = connect(migrate=True)
    ahead: _ParseAhead | None = None
    try:
        if force and reset_rules:
            conn.execute("delete from meta where key='rules'")
            conn.commit()
        known = stamps(conn)
        # 🔴 Прогін вважається свіжим за ДВОМА умовами: незмінений штамп теки
        # І той самий відбиток правил склейки. Доти друга умова була одна на
        # весь стор, і перебудова, вбита посеред, лишала змішаний стор, який
        # рапортував повну свіжість. Тепер недороблене доганяється звичайним
        # `text index`, без другої перебудови на 40 хвилин.
        rules_now = rules_hash()
        by_rules = {r[0]: (r[1] or "") for r in
                    conn.execute("select run, coalesce(rules,'') from runs")}
        # 🔴 Поступ — лише по тих, кого справді збираємо. Свіжі проскакують за
        # мілісекунди, і в одному знаменнику з ними оцінка «лишилось ≈» на
        # консолі виходила годинами там, де робота триває хвилини (16
        # застарілих із 4860 стояли першими й задавали темп на всі 4860).
        todo: list[str] = []
        for run in runs:
            st = stamp_of(run)
            if st and known.get(run) == st and by_rules.get(run) == rules_now \
                    and not force:
                yield run
                continue
            todo.append(run)
        total = len(todo)
        gave_up = False
        # Ключ справи кожного прогону береться з переліку (`_run_key`); перелік
        # — один на весь прохід, а не обхід кореня прогонів на кожен прогін.
        _ROWS.clear()
        if todo:
            from nyshporka import htr_store as S
            from nyshporka.cases import owners as OW

            with contextlib.suppress(Exception):
                if OW.tochka_dlia(todo):
                    # `_run_key` прогону, якого тут немає, шукає його в повному переліку
                    _ROWS.update({run: {"name": run, "case_key": str(
                        (S.load_meta(run) or {}).get("case_key") or "").strip()} for run in todo})
                    _ROWS.update({str(r.get("name")): r for r in S.rows_of(todo)})
                else:
                    _ROWS.update({str(r.get("name")): r for r in S.list_cases()})
        # Розбір наперед у процесах-робітниках; запис — тут, у порядку переліку.
        ahead = _ParseAhead(todo, conn, force=force)
        # ⏱ Поступове злиття на вставці — лише там, де ніхто інший борг не
        # заплатить: `optimize` у кінці (`force`, `optimize=True`) зливає все
        # одно, а точкова переіндексація (`optimize=False`: розкладка, склейка,
        # прийом пакета) платила б за весь стор 75 ГБ на кожному прогоні.
        merge = optimize is None and not force
        for i, run in enumerate(todo, 1):
            if gave_up:
                # Стор тримають довше за `INDEX_WAIT_SEC`: решту не чекаємо по
                # пів години кожен — вони названі в `LOCKED_SKIPPED`.
                LOCKED_SKIPPED.append(run)
                continue
            if progress:
                progress(i, total, run)
            P.report(i, total, "прогонів")

            def waiting(i: int = i) -> None:
                if progress:
                    progress(i, total, PHASE_WAIT)
                P.report(i, total, PHASE_WAIT)

            try:
                got: int | None = _index(conn, run, only_stale=not force,
                                         wait=INDEX_WAIT_SEC, waiting=waiting,
                                         parsed=ahead.take(run), merge=merge)
            except sqlite3.OperationalError as exc:
                if not _locked_error(exc):
                    raise
                with contextlib.suppress(sqlite3.Error):
                    conn.rollback()
                LOCKED_SKIPPED.append(run)
                gave_up = True
                ahead.close()
                continue
            if got is None:
                # Уже зібрав інший процес, поки ми чекали замка.
                yield run
            elif got > 0:
                built += 1
                yield run
        # 🔴 Спільний відбиток стору (`meta.rules`) доганяє поштучний. Він
        # ставився лише раз, при першій збірці, тож після зміни правил і
        # повного догону звичайним `text index` стор і далі казав «відбиток не
        # збігається, перебудуйте» — хоч жодного прогону на старих правилах
        # уже не було (замір 13.11.2026). Поки хоч один такий є — не чіпаємо:
        # тоді бреше не він, а змішаний стор, і про це каже `rules_other`.
        with contextlib.suppress(sqlite3.Error):
            if (conn.execute("select 1 from runs limit 1").fetchone()
                    and not conn.execute("select 1 from runs where coalesce(rules,'')<>? "
                                         "limit 1", (rules_now,)).fetchone()
                    and conn.execute("select 1 from meta where key='rules' and value<>?",
                                     (rules_now,)).fetchone()):
                conn.execute("insert or replace into meta(key,value) values('rules',?)",
                             (rules_now,))
                conn.commit()
        # `optimize` зливає ВСІ сегменти FTS під write-lock — на 6.5 ГБ це
        # не для кожного `index --case`; лише коли зібрано багато або примусово.
        # Зайнятий стор — не причина валити вже зроблену індексацію: злиття
        # сегментів лише прискорює, і його зробить наступна збірка.
        if optimize if optimize is not None else (force or built >= OPTIMIZE_MIN):
            try:
                conn.execute("insert into fts(fts) values('optimize')")
                conn.commit()
            except sqlite3.OperationalError as exc:
                if not _locked_error(exc):
                    raise
                with contextlib.suppress(sqlite3.Error):
                    conn.rollback()
    finally:
        if ahead is not None:
            ahead.close()
        _ROWS.clear()
        conn.close()


def stale_count(runs: list[str], conn: sqlite3.Connection | None = None) -> int:
    """Скільки з цих прогонів стор ще не має або має застарілими."""
    if not path().is_file():
        return len(runs)
    own = conn is None
    c = conn or connect(readonly=True)
    try:
        known = stamps(c)
    finally:
        if own:
            c.close()
    # Штамп — один раз на прогін: це `stat` на теку й мету, а прогонів у
    # простору буває 12 тис. (два виклики коштували 7 с на кожне «Огляду»).
    st = stamps_for(runs)
    return sum(1 for r in runs if not st[r] or known.get(r) != st[r])


def stats(only: list[str] | None = None) -> dict[str, Any]:
    """Скільки прогонів у сторі, скільки застаріло, скільки важить.

    `only` — лише ці прогони (`text index --case`): перелік корпусу й штампи
    16 тис. прогонів коштували ~0,7 с із 2,5 на справу, що вже в сторі.
    Розмір, сторінки й рядки лишаються стору цілого.
    """
    from nyshporka import htr_store as S

    if only is not None:
        runs = list(only)
    else:
        try:
            runs = [c["name"] for c in S.list_cases()]
        except Exception:
            runs = []
    p = path()
    if not p.is_file():
        return {"runs": len(runs), "indexed": 0, "stale": len(runs), "bytes": 0,
                "pages": 0, "lines": 0, "geo": 0, "file": str(p), "exists": False}
    conn = connect(readonly=True)
    try:
        known = stamps(conn)
        st = stamps_for(runs)
        fresh = sum(1 for r in runs if known.get(r) and known[r] == st[r])
        row = conn.execute("select coalesce(sum(pages),0), coalesce(sum(lines),0), "
                           "coalesce(sum(geo),0) from runs").fetchone()
        rstale = rules_stale(conn)
        other = runs_of_other_rules(conn)
    finally:
        conn.close()
    return {"runs": len(runs), "indexed": fresh, "stale": len(runs) - fresh,
            "bytes": p.stat().st_size, "pages": int(row[0]), "lines": int(row[1]),
            "geo": int(row[2]), "file": str(p), "exists": True,
            # Правила склейки змінились після збірки: кандидати в блобах старі,
            # штампи цього не бачать — лише `text index --rebuild`.
            "rules_stale": rstale,
            # 🔴 А це — ПОШТУЧНО: скільки прогонів зібрані іншим правилом.
            # Саме його бракувало, коли перебудову вбило посеред і стор
            # рапортував «застаріло 0» на 234 прогонах зі старими кандидатами.
            "rules_other": len(other)}


# ── звірка блобів ────────────────────────────────────────────────────────────
def _sample(ids: list[int], k: int) -> list[int]:
    """Перша, остання й рівномірно між ними; `k <= 0` — усі."""
    if k <= 0 or len(ids) <= k:
        return list(ids)
    if k == 1:
        return [ids[0]]
    step = (len(ids) - 1) / (k - 1)
    return list(dict.fromkeys(ids[round(i * step)] for i in range(k)))


def _verify_page(conn: sqlite3.Connection, pid: int, cands: bytes | None,
                 geo: int) -> list[str]:
    """Що на сторінці розійшлось із чинним кодом: `toks`, `succ`, `cands`."""
    lines = _raw_lines(conn, pid)
    stored = _page_lines(conn, pid)
    what: list[str] = []
    # Токени зі схеми 4 не зберігаються (їх дає сирий текст), тож звіряти з
    # чинним кодом лишилось наступників і кандидатів.
    text, succ = _page_blob(lines, stored, has_geo=bool(geo))
    if succ != {ln.no: ln.succ for ln in stored if ln.succ}:
        what.append("succ")
    have = zlib.decompress(cands).decode("utf-8") if cands is not None else None
    if have != text:
        what.append("cands")
    return what


def verify(runs: list[str] | None = None, *, sample: int = 3) -> dict[str, Any]:
    """Звірка блобів: чи дає чинний код тих самих кандидатів, що лежать у сторі.

    🔴 Єдиний приймач однорідності стору після обірваної перебудови. Відбиток
    правил (`runs.rules`) — лише заява про те, яким кодом зібрано прогін, і
    08.09.2026 вона збрехала в обидва боки: спершу «правила чинні» на 234
    прогонах зі старими кандидатами, потім «правила інші» на 234 прогонах із
    тотожними (відбиток посеред заходу нарізався по зсунутих рядках). Обидва
    рази правду сказала лише пряма звірка, і досі її робили разовим скриптом.

    Звірка читає лише БД: сирий текст сторінки, рядки й рамки лежать там же,
    тож обходу тек прогонів немає. Кандидати перераховуються `_page_blob` —
    тією самою функцією, що й при збірці.

    `differ[].rules_same` розводить два діагнози: `False` — прогін просто
    зібраний старим правилом, його доганяє `text index`; `True` — відбиток
    каже «чинне», а кандидати інші, і `text index` такого прогону не побачить.
    """
    from nyshporka.core import progress as P

    h = rules_hash()
    conn = connect(readonly=True)
    try:
        rows = conn.execute(
            "select id, run, coalesce(rules,'') from runs order by run").fetchall()
        missing: list[str] = []
        if runs is not None:
            want = set(runs)
            rows = [r for r in rows if r[1] in want]
            missing = sorted(want - {r[1] for r in rows})
        differ: list[dict[str, Any]] = []
        fingerprint_only: list[str] = []
        n_pages = 0
        for i, (rid, run, rules) in enumerate(rows, 1):
            P.report(i, len(rows), "прогонів")
            pids = [r[0] for r in conn.execute(
                "select id from pages where run_id=? order by id", (rid,))]
            bad: list[dict[str, Any]] = []
            for pid in _sample(pids, sample):
                page, cands, geo = conn.execute(
                    "select page, cands, geo from pages where id=?", (pid,)).fetchone()
                n_pages += 1
                what = _verify_page(conn, pid, cands, geo)
                if what:
                    bad.append({"page": page, "what": what})
            if bad:
                differ.append({"run": run, "rules_same": rules == h, "pages": bad})
            elif rules != h:
                fingerprint_only.append(run)
    finally:
        conn.close()
    return {"runs_checked": len(rows), "pages_checked": n_pages, "sample": sample,
            "rules": h, "differ": differ, "fingerprint_only": fingerprint_only,
            "missing": missing}


# ── читання сторінки зі стору ────────────────────────────────────────────────
@dataclass
class Line:
    no: int
    toks: str
    box: tuple[int, int, int, int] | None
    #: Номер рядка, який іде за цим НА АРКУШІ (за геометрією), коли він не
    #: наступний у файлі. Рахується при індексації — `successors()`.
    succ: int | None = None


def _page_id(conn: sqlite3.Connection, run: str, page: str) -> int | None:
    row = conn.execute(
        "select p.id from pages p join runs r on r.id=p.run_id "
        "where r.run=? and (p.page=? or p.stem=?)", (run, page, Path(page).stem)).fetchone()
    return int(row[0]) if row else None


def page_text(run: str, page: str, conn: sqlite3.Connection | None = None) -> list[str] | None:
    """Сирий текст сторінки як у `.txt`, без походу на диск із прогонами."""
    own = conn is None
    c = conn or connect(readonly=True)
    try:
        pid = _page_id(c, run, page)
        if pid is None:
            return None
        return _raw_lines(c, pid)
    finally:
        if own:
            c.close()


def _raw_lines(conn: sqlite3.Connection, pid: int) -> list[str]:
    row = conn.execute("select raw from pages where id=?", (pid,)).fetchone()
    if not row or row[0] is None:
        return []
    return zlib.decompress(row[0]).decode("utf-8").split("\n")


def _page_lines(conn: sqlite3.Connection, pid: int) -> list[Line]:
    """Рядки сторінки з токенами, рамкою й наступником.

    Токени — сирий текст сторінки, порізаний тим самим виразом, що й при
    збірці; рамки й наступники — з блоба `pages.boxes`. Рядок без жодного
    токена не повертається, як і раніше.
    """
    row = conn.execute("select raw, boxes from pages where id=?", (pid,)).fetchone()
    if not row or row[0] is None:
        return []
    boxes = _boxes_unpack(row[1])
    out: list[Line] = []
    for no, ln in enumerate(zlib.decompress(row[0]).decode("utf-8").split("\n"), 1):
        toks = _tokens(ln)
        if not toks:
            continue
        box, succ = boxes.get(no, (None, None))
        out.append(Line(no, " ".join(toks), box, succ))
    return out


def _page_boxes(conn: sqlite3.Connection, pid: int) -> dict[int, tuple[int, int, int, int]]:
    """Рамки рядків сторінки: {номер рядка: рамка} — без тексту й кандидатів,
    які каналу запису не потрібні."""
    row = conn.execute("select boxes from pages where id=?", (pid,)).fetchone()
    return {no: box for no, (box, _succ) in _boxes_unpack(row[0] if row else None).items()}


# ── склейка за колонкою ──────────────────────────────────────────────────────
#: Частка ширини сторінки, більша за яку прогалина між лівими краями рядків
#: означає нову колонку.
COL_GAP = 0.12
#: Скільки висот рядка вниз шукати наступника в колонці.
SUCC_REACH = 2.5


def successors(lines: list[Line]) -> dict[int, int]:
    """Рядок → рядок, який іде за ним НА АРКУШІ, а не в файлі.

    🔴 Сегментація табличного бланка віддає рядки не в порядку читання: на
    еталонному розвороті метрики хвіст прізвища стоїть у рядку 15, а голова —
    у рядку 24, хоча на аркуші вони одна під одною. Вікно склейки в три рядки
    до неї не дістає, і прізвище лишається невидимим.

    Правило: колонки — це скупчення лівих країв; хвіст рядка належить колонці,
    у якій закінчується його правий край (широкий рядок починається зліва, а
    закінчується в сусідній колонці); наступник — найближчий знизу рядок тієї
    колонки. Повертає лише ті пари, яких файловий порядок не дає сам.

    ⚠ Рахується при індексації для кожної сторінки з рамками, тож мусить бути
    дешевим: колонки відсортовані за верхнім краєм, наступник береться
    двійковим пошуком.
    """
    from bisect import bisect_left

    boxed = [ln for ln in lines if ln.box]
    if len(boxed) < 6:
        return {}
    width = max(b.box[2] for b in boxed if b.box) or 1
    xs = sorted(b.box[0] for b in boxed if b.box)
    cols: list[list[int]] = [[xs[0]]]
    for x in xs[1:]:
        if x - cols[-1][-1] > COL_GAP * width:
            cols.append([x])
        else:
            cols[-1].append(x)
    lefts = [min(c) for c in cols if len(c) >= 3]
    if len(lefts) < 2:
        return {}
    # Допуск малий навмисно: правий край рядка лівої колонки стоїть за кілька
    # десятків пікселів від лівого краю правої, і широкий допуск відносив би
    # звичайний рядок лівої колонки до правої.
    tol = width * 0.01

    def col_of(x: int) -> int:
        best = 0
        for i, left in enumerate(lefts):
            if left - tol <= x:
                best = i
        return best

    heights = sorted(b.box[3] - b.box[1] for b in boxed if b.box)
    h = max(heights[len(heights) // 2], 1)
    by_col: dict[int, list[tuple[int, int]]] = {}
    for ln in boxed:
        assert ln.box
        by_col.setdefault(col_of(ln.box[0]), []).append((ln.box[1], ln.no))
    for arr in by_col.values():
        arr.sort()
    out: dict[int, int] = {}
    for ln in boxed:
        assert ln.box
        col = by_col.get(col_of(ln.box[2]))
        if not col:
            continue
        arr = col
        ys = [y for y, _no in arr]
        i = bisect_left(ys, int(ln.box[1] + h * 0.3) + 1)
        while i < len(arr):
            y0, no = arr[i]
            if y0 - ln.box[3] >= h * SUCC_REACH:
                break
            if no != ln.no:
                if no != ln.no + 1:
                    out[ln.no] = no
                break
            i += 1
    return out


# ── зіставлення ──────────────────────────────────────────────────────────────
def whole_stems(stems: list[str], keep: tuple[str, ...] | list[str] = ()
                ) -> tuple[list[str], list[str]]:
    """Лишити цілі написання; голови, хвости й склейки переносу — геть.

    Фрагмент — стем із дефісом чи пробілом, або строгий СУФІКС іншого стема
    («alskii» ⊂ «kovalskii» — хвіст переносу). Префікс фрагментом не є:
    «kovalska» ⊂ «kovalskago» — це відмінкова форма, не уламок.

    🔴 `keep` — те, що набрала людина: воно не викидається ніколи. «Анна» після
    розкриття гнізда імен давала «ganna», і суфіксне правило викидало саме
    набране слово (рецензія 08.09). Повертає (цілі, відкинуті).
    """
    asked = set(keep)
    clean = [s for s in stems if s and (("-" not in s and " " not in s) or s in asked)]
    out: list[str] = []
    dropped: list[str] = [s for s in stems if s not in clean]
    for s in clean:
        frag = s not in asked and any(o != s and len(o) > len(s) and o.endswith(s)
                                      for o in clean)
        (dropped if frag else out).append(s)
    return out, dropped


def match_expr(stems: list[str], *, wide: bool = False) -> str:
    """Вираз FTS: доказ, що рядок ВАРТО судити rapidfuzz.

    Три способи, кожен сам по собі достатній:

    * дві k-грами одного стема, взяті з різних місць (розрив ≥ 3 для 4-грам),
      — слово з покаліченою серединою чи хвостом;
    * початок стема в КІНЦІ рядка («doli |») — хвіст перенесеного прізвища;
    * k-грама стема на ПОЧАТКУ рядка («| scins») — голова перенесеного.

    🔴 Одна k-грама будь-де — замало. Заміряно на корпусі з 42 млн рядків:
    самі 5-грами тягнули 496 тис. рядків (кінцівка «-нскій» стоїть у кожному
    прізвищі), пари — 72 тис.; на еталоні ф.904 пари з маркерами не губили
    жодної згадки, яку губили б не через розрив рядка.
    """
    terms: set[str] = set()
    if not wide:
        # 🔴 У межах справи чи фонду — голі триграми. Ціна запиту FTS росте з
        # числом термів, а не рядків; триграми майже повторюють gzip-свіп
        # (2 пропуски з 5376) і в шість разів швидші за пари.
        for s in stems:
            terms.update(f'"{s[i:i + 3]}"' for i in range(max(1, len(s) - 2)))
        return " OR ".join(sorted(terms))
    for s in stems:
        k = kgram_len(s)
        if len(s) <= k + 1:
            terms.add(f'"{s}"')
            continue
        grams = [s[i:i + k] for i in range(len(s) - k + 1)]
        # Тригамні пари з розривом ≥ 3 — острівець із п'яти літер посеред
        # покаліченого слова («scin»+«cins»), який пари 4-грам не бачать.
        tri = [s[i:i + 3] for i in range(len(s) - 2)]
        for i, a in enumerate(tri):
            for b in tri[i + 3:]:
                terms.add(f'("{a}" AND "{b}")')
        if len(s) < PAIR_MIN_LEN:
            # 🔴 Короткому стему пари не лишають місця: одна правка в
            # «kovalskii» (9 літер) вбиває три сусідні грами, і другого доказу
            # немає — «kovlskii» (94 бали) губився. Для таких — будь-яка грама.
            terms.update(f'"{g}"' for g in grams)
        gap = PAIR_GAP if k >= 4 else 2
        for i, a in enumerate(grams):
            for b in grams[i + gap:]:
                terms.add(f'("{a}" AND "{b}")')
        # Хвіст перенесеного прізвища — БУДЬ-ЯКИЙ початок стема від трьох
        # літер, і саме в кінці рядка: «ков |», «коваль |», «ковальск |».
        for cut in range(3, len(s)):
            terms.add(f'"{s[:cut]} {MARK}"')
        for g in grams[1:]:
            terms.add(f'"{MARK} {g}"')
    return " OR ".join(sorted(terms))


def textless(runs: list[str]) -> set[str]:
    """Прогони, у теці яких немає жодного `.txt`, — шукати там нічого.

    Стор їх свідомо не кладе (`_write_parsed`: рядок `runs` без сторінок роздував
    би знаменник). Тож у борг стору реєстру (`cases.db.store_debt`) вони не йдуть:
    порада «догнати: nysh text index» такого рядка не зніме ніколи.
    ⚠ Пошук (`sweep`, `grep`) їх і далі лічить «поза стором»: порожня тека буває
    недочитаним прогоном (хмара, `done: false`), і тоді нуль по справі справді
    нічого не доводить (`test_a_run_without_texts_is_not_counted_as_covered`).
    🔴 08.12.2026: п'ять порожніх заготовок розкладки (ЦДІАК 127-1012-952…956,
    лише `_htr_meta.json`) тримали червоний рядок `cases build`, хоча текст
    цих справ лежав у сторі трьома голосами.

    Один перелік теки на прогін і лише по тих, що вже поза стором, — їх
    одиниці; тека без мети сюди не йде (вона й не прогін для стору).
    """
    from nyshporka.search import decode as D

    out: set[str] = set()
    for r in runs:
        d = D._run_dir(r)
        if d is None:
            continue
        try:
            with os.scandir(d) as it:
                if not any(e.name.endswith(".txt") for e in it):
                    out.add(r)
        except OSError:
            continue
    return out


def _run_ids(conn: sqlite3.Connection, runs: list[str], *, fresh_only: bool = False,
             stamps: dict[str, str] | None = None) -> dict[str, int]:
    """run → id. `fresh_only` бере лише прогони зі свіжим штампом: дочитана
    справа зі старим текстом у сторі — це прочесане «вчорашнє», і воно не
    може зараховуватись як покрите (рецензія 08.09)."""
    out: dict[str, int] = {}
    if len(runs) >= BULK_RUNS:
        # Велика область — одним запитом і одним переліком кореня, а не
        # запитом і трьома `stat` на прогін (1,2 с на корпусний `grep`).
        from nyshporka.search import decode as D

        rows = {str(r): (int(i), str(s)) for r, i, s in
                conn.execute("select run, id, stamp from runs")}
        fresh = (stamps if stamps is not None else D.stamps_of(runs)) if fresh_only else {}
        for run in runs:
            got = rows.get(run)
            if got is None or (fresh_only and not _usable(got[1], fresh.get(run, ""))):
                continue
            out[run] = got[0]
        return out
    for run in runs:
        row = conn.execute("select id, stamp from runs where run=?", (run,)).fetchone()
        if not row:
            continue
        if fresh_only and not _usable(str(row[1]), stamps[run] if stamps is not None
                                      and run in stamps else stamp_of(run)):
            continue
        out[run] = int(row[0])
    return out


def _usable(stored: str, now: str) -> bool:
    """Чи прогін у сторі годиться для пошуку: штамп свіжий — або застарів лише
    в частині власників (`|o:`).

    🔴 Друге — щоб прогін плівки, якому змінились власники кадрів (злиття
    обліку, розкладка до переіндексації), шукався своїм учорашнім текстом, а
    не випадав із пошуку цілим: помилка в бік дубля, а не схованої сторінки.
    Текст прогону той самий — змінилось лише, які його сторінки живі. Червоний
    рядок `cases build` (`o_stale`) і `stale_count` такі прогони й далі
    рахують застарілими, тож переіндексація їх доганяє."""
    if not now:
        return False
    if stored == now:
        return True
    return stored.partition("|o:")[0] == now.partition("|o:")[0]


#: З якої кількості прогонів `_run_ids` бере всі рядки й штампи гуртом:
#: перелік кореня коштує ~0,2 с, три `stat` прогону — ~0,07 мс.
BULK_RUNS = 200


def _pages_for(conn: sqlite3.Connection, pids: set[int], run_ids: set[int]
               ) -> dict[int, tuple[int, str]]:
    """pid → (run_id, page) лише для названих сторінок — а не для всього корпусу
    заради трьох хітів (мапа 512 тис. сторінок коштувала 2 с на кожен `grep`)."""
    out: dict[int, tuple[int, str]] = {}
    ordered = sorted(pids)
    for i in range(0, len(ordered), 500):
        chunk = ordered[i:i + 500]
        marks = ",".join("?" * len(chunk))
        for pid, rid, page in conn.execute(
                f"select id, run_id, page from pages where id in ({marks})", chunk):
            if int(rid) in run_ids:
                out[int(pid)] = (int(rid), str(page))
    return out


#: Літери латинки, якими диграф ПОЧИНАЄТЬСЯ (sz, cz, rz, ch, sch, gh) і
#: якими ЗАКІНЧУЄТЬСЯ. «h» у голові — для «sch»/«gh», зрізаних перед голосною
#: («Kowalsch» з «Kowalschinski»: норма «kowalsh» не є підрядком «kowalskinski»). Літерал, розрізаний посеред диграфа, нормалізується не
#: так, як ціле слово («zczynski»→«zcinski» ⊄ «kowalscinski»), тож з країв
#: зрізаються лише ті літери, що могли бути половиною диграфа через зріз.
#: Кирилиця диграфів не має — не чіпається.
_DIGRAPH_HEAD = set("sczrgh")
_DIGRAPH_TAIL = set("zchie")


def _literal_core(lit: str) -> str:
    if not re.search(r"[A-Za-z]", lit):
        return lit
    core = lit
    while core and core[0].lower() in _DIGRAPH_TAIL:
        core = core[1:]
    while core and core[-1].lower() in _DIGRAPH_HEAD:
        core = core[:-1]
    return core


def _page_texts(conn: sqlite3.Connection, pids: list[int], run_ids: set[int]
                ) -> Iterator[tuple[int, str, bytes | None]]:
    """(run_id, page, стиснений текст) названих сторінок області — за зростанням id.

    🔴 Одне читання рядка `pages` на сторінку. Доти `grep` брав спершу назву
    (`_pages_for`), а потім текст (`_raw_lines`) — два випадкові звертання до
    таблиці на 3,4 млн рядків, і на широкому літералі саме вони, а не регекс,
    коштували дві третини часу (замір 21.10.2026).
    """
    for _pid, rid, page, raw in _page_rows(conn, pids, run_ids):
        yield rid, page, raw


def _page_rows(conn: sqlite3.Connection, pids: list[int], run_ids: set[int]
               ) -> Iterator[tuple[int, int, str, bytes | None]]:
    """(pid, run_id, page, стиснений текст) — те саме, що `_page_texts`, з номером сторінки."""
    for i in range(0, len(pids), 500):
        chunk = pids[i:i + 500]
        marks = ",".join("?" * len(chunk))
        rows = conn.execute(
            f"select id, run_id, page, raw from pages where id in ({marks})", chunk).fetchall()
        rows.sort(key=lambda r: int(r[0]))
        for pid, rid, page, raw in rows:
            if int(rid) in run_ids:
                yield int(pid), int(rid), str(page), raw


def _run_texts(conn: sqlite3.Connection, run_ids: list[int]
               ) -> Iterator[tuple[int, str, bytes | None]]:
    """Те саме для ВСІХ сторінок прогонів області — повний прохід без передфільтра.

    Уся база — одним послідовним проходом по таблиці; менша область — номери
    сторінок за індексом прогону, далі тим самим порядком, що й `_page_texts`.
    """
    want = set(run_ids)
    if not want:
        return
    if len(want) >= _runs_total(conn):
        for _pid, rid, page, raw in conn.execute(
                "select id, run_id, page, raw from pages order by id"):
            if int(rid) in want:
                yield int(rid), str(page), raw
        return
    pids: list[int] = []
    for rid in run_ids:
        pids.extend(int(p) for (p,) in conn.execute(
            "select id from pages where run_id=?", (rid,)))
    yield from _page_texts(conn, sorted(set(pids)), want)


#: Стільки прогонів ще варто обмежувати діапазонами rowid у запиті FTS.
#: Заміряно: той самий вираз по всьому корпусу — 6–14 с, у діапазоні одного
#: прогону — мілісекунди. Понад стелю область і так майже весь корпус.
SCOPE_RANGES_MAX = 300


_FTS_TERM = re.compile(r'"([^"]*)"')


def _flat_expr(expr: str) -> str:
    """Вираз FTS без фраз: фраза, довша за трійку, → «і» її трійок.

    🔴 Індекс без позицій (`detail=none`) фраз не приймає взагалі. Трійки
    фрази через «і» — завжди НАДМНОЖИНА рядків фрази, тож передфільтр нічого
    не губить; розрізняє їх той самий суд rapidfuzz чи регекс, що й досі.
    Заміряно 13.11.2026: зайвих рядків до 4 %, час запиту той самий.
    """
    def one(m: re.Match[str]) -> str:
        phrase = m.group(1)
        if len(phrase) <= 3:
            return m.group(0)
        grams = dict.fromkeys(phrase[i:i + 3] for i in range(len(phrase) - 2))
        return "(" + " AND ".join(f'"{g}"' for g in grams) + ")"

    return _FTS_TERM.sub(one, expr)


def _fts_rows(conn: sqlite3.Connection, expr: str, run_ids: list[int], *, start: int = 0
              ) -> Iterator[tuple[int]]:
    """Rowid рядків, що відповідають виразу, — у межах прогонів області.

    🔴 Діапазон rowid у самому запиті, а не фільтр після. Сторінки прогону
    вставляються підряд, тож його рядки лежать одним відрізком rowid; FTS5
    користується цим і не читає постингів поза ним. Без цього пошук по ОДНІЙ
    справі коштував стільки ж, скільки по корпусу (18 с замість долі секунди).

    ⚠ ОДИН запит на область, а не по прогону: вираз зі ста термами коштує
    півсекунди на саме розгортання, і 84 прогони еталона давали 58 с. Береться
    спільний відрізок від найменшого до найбільшого rowid області; чужі
    сторінки всередині нього відсіює викликач по `pages`.
    """
    expr = _flat_expr(expr)
    total = int(conn.execute("select count(*) from runs").fetchone()[0])
    # 🔴 Майже весь стор — без блоків: їх рахунок (два запити на прогін) на
    # корпусі коштував 2 с, а далі все одно йшов запит по всьому корпусу, бо
    # блоків виходило більше за `SCOPE_RANGES_MAX` (замір 21.11.2026).
    wide = not run_ids or len(run_ids) * 10 >= total * 9
    blocks = _scope_blocks(conn, run_ids) if not wide else []
    if wide or len(blocks) > SCOPE_RANGES_MAX:
        # Порядок rowid явний: на ньому стоїть потік `_grep_fts_pids`.
        yield from conn.execute(
            "select rowid from fts where fts match ? and rowid >= ? order by rowid",
            (expr, start))
        return
    # 🔴 Блоки, а не один спільний відрізок. Голос, доіндексований пізніше,
    # лежить у кінці файлу, і відрізок від першого до останнього накривав
    # третину корпусу: 6.6 с проти 2.2 с сумою блоків (рецензія 08.09).
    for lo, hi in blocks:
        if hi < start:
            continue
        yield from conn.execute(
            "select rowid from fts where fts match ? and rowid between ? and ? order by rowid",
            (expr, max(lo, start), hi))


def _scope_blocks(conn: sqlite3.Connection, run_ids: list[int]) -> list[tuple[int, int]]:
    """Суцільні відрізки rowid, які накривають сторінки цих прогонів."""
    spans: list[tuple[int, int]] = []
    for rid in run_ids:
        row = conn.execute("select min(id), max(id) from pages where run_id=?",
                           (rid,)).fetchone()
        if row and row[0] is not None:
            spans.append((int(row[0]), int(row[1])))
    spans.sort()
    out: list[tuple[int, int]] = []
    for a, b in spans:
        if out and a <= out[-1][1] + 1:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return [(a << LINE_BITS, ((b + 1) << LINE_BITS) - 1) for a, b in out]


#: Скільки з'єднань читають блоби сторінок одночасно. Сторінки-кандидати
#: розкидані по всьому стору, і кожна — окреме випадкове читання з диска: один
#: потік стоїть у черзі глибини 1 й чекає ~0.2 мс на сторінку. Вісім потоків
#: читають ту саму пачку з 20 тис. сторінок за 0.45 с замість 4.2 с, далі
#: виграшу майже немає (16 — 0.35 с; замір 20.10.2026, NVMe, холодний кеш).
READ_THREADS = 8
#: Сторінок в одному запиті потоку-читача.
READ_CHUNK = 250
#: Від скількох сторінок читати потоками: старт з'єднань — мілісекунди.
READ_PARALLEL_FROM = 2 * READ_CHUNK


def _blobs_of(conn: sqlite3.Connection, chunk: list[int]) -> list[tuple[int, str]]:
    marks = ",".join("?" * len(chunk))
    return [(int(pid), zlib.decompress(blob).decode("utf-8"))
            for pid, blob in conn.execute(
                f"select id, cands from pages where id in ({marks})", chunk)
            if blob is not None]


def _blob_chunks(conn: sqlite3.Connection, pids: list[int], *,
                 progress: Callable[[int, int, str], None] | None,
                 cancel: Callable[[], bool] | None,
                 ) -> Iterator[list[tuple[int, str]]]:
    """Розпаковані блоби пачками, у порядку `pids`.

    🔴 Дооцінку швидкого каналу й свіп тримало не зіставлення, а диск: на
    пачці з 20 тис. сторінок читання блобів займало 4–8 с, бал — 1–2 с (замір
    20.10.2026). Тому велика вибірка читається кількома з'єднаннями в потоках:
    sqlite і zlib відпускають GIL, а розбір рядків лишається у викликача.

    ⚠ Потоки беруть СВОЇ з'єднання, тож бачать лише закомічене. Тому вони
    вмикаються, тільки коли викликач не тримає відкритої транзакції.
    """
    if len(pids) < READ_PARALLEL_FROM or conn.in_transaction:
        for i in range(0, len(pids), 500):
            if cancel and cancel():
                return
            if progress:
                progress(i, len(pids), "")
            yield _blobs_of(conn, pids[i:i + 500])
        return
    import threading
    from collections import deque
    from concurrent.futures import Future, ThreadPoolExecutor

    local = threading.local()
    opened: list[sqlite3.Connection] = []
    lock = threading.Lock()

    def job(chunk: list[int]) -> list[tuple[int, str]]:
        c = getattr(local, "conn", None)
        if c is None:
            c = local.conn = connect(readonly=True, any_thread=True)
            with lock:
                opened.append(c)
        return _blobs_of(c, chunk)

    chunks = [pids[i:i + READ_CHUNK] for i in range(0, len(pids), READ_CHUNK)]
    from nyshporka.core.cpu import usable_cores

    threads = max(1, min(READ_THREADS, usable_cores()))
    ex = ThreadPoolExecutor(max_workers=threads)
    # Вікно наперед, а не всі пачки разом: розпаковані сторінки в кілька разів
    # більші за потрібні рядки, і повна вибірка лягала б у пам'ять цілком.
    ahead: deque[Future[list[tuple[int, str]]]] = deque()
    try:
        nxt = 0
        for i in range(len(chunks)):
            while nxt < len(chunks) and len(ahead) < 2 * threads:
                ahead.append(ex.submit(job, chunks[nxt]))
                nxt += 1
            if cancel and cancel():
                return
            if progress:
                progress(i * READ_CHUNK, len(pids), "")
            yield ahead.popleft().result()
    finally:
        ex.shutdown(wait=True, cancel_futures=True)
        for c in opened:
            c.close()


def _cands_batch(conn: sqlite3.Connection, wanted: dict[int, set[int]], *,
                 progress: Callable[[int, int, str], None] | None = None,
                 cancel: Callable[[], bool] | None = None,
                 ) -> Iterator[tuple[int, int, list[str]]]:
    """Кандидати потрібних рядків для всіх сторінок."""
    for part in _blob_chunks(conn, sorted(wanted), progress=progress, cancel=cancel):
        for pid, text in part:
            for no, rest in _lines_of(text, wanted[pid]):
                yield pid, no, rest.split(" ")


def _lines_of(text: str, nos: set[int]) -> Iterator[tuple[int, str]]:
    """Рядки блоба з потрібними номерами, за зростанням номера.

    🔴 Пошуком «⏎номер⇥» у C, а не розбором усієї сторінки в Python: потрібних
    рядків — 2–3 % (пачка з 20 тис. сторінок — 40 тис. рядків із 1.2–2.6 млн),
    і розбір решти був найдорожчою частиною дооцінки, щойно диск перестав нею
    бути (замір 20.10.2026). Блоб пише `_page_blob`: рядок на номер, номери
    зростають, слова через пробіл.
    """
    for no in sorted(nos):
        head = f"{no}\t"
        if text.startswith(head):
            start = len(head)
        else:
            at = text.find(f"\n{head}")
            if at < 0:
                continue
            start = at + 1 + len(head)
        end = text.find("\n", start)
        rest = text[start:] if end < 0 else text[start:end]
        if rest:
            yield no, rest


def _match_unique(norms: list[str], stems: list[str], thresh: int
                  ) -> dict[int, tuple[float, int]]:
    """Те саме, що `decode._matches`, гуртом на всі кандидати.

    З numpy — один `cdist` на всі стеми й усі ядра; без нього — `extract` по
    стему, як у gzip-індексу, по унікальних формах.

    ⚠ Дедуплікація форм тут свідомо НЕ робиться з numpy: у межах блока на
    60 тис. сторінок різних форм дві третини (склейки унікальні за побудовою),
    і словник на 4.5 млн рядків коштував 2.7 с проти 0.4 с виграшу в `cdist`
    (замір 08.09, третій раунд).
    """
    from nyshporka.search import decode as D

    got = _match_cdist(norms, stems, thresh)
    if got is not None:
        return got
    uniq: dict[str, int] = {}
    order: list[str] = []
    back: list[int] = []
    for n in norms:
        k = uniq.get(n)
        if k is None:
            k = len(order)
            uniq[n] = k
            order.append(n)
        back.append(k)
    best_u = D._matches(order, stems, thresh)
    out: dict[int, tuple[float, int]] = {}
    for j, k in enumerate(back):
        hit = best_u.get(k)
        if hit is not None:
            out[j] = hit
    return out


def _partial_bound(stem_len: int, lens: Any, thresh: int) -> Any:
    """Нижня межа `ratio`, без якої `partial_ratio ≥ thresh` неможливий.

    `ratio` = 200·LCS/(S+L). `partial_ratio` — це `ratio` стема проти вікна
    кандидата; вікно може бути коротшим за стем лише скраю, і найкоротше
    вікно w, здатне дати thresh, — w = t·S/(200−t). Звідси LCS зі стемом не
    менший за t/100·(S+w)/2, а LCS із цілим кандидатом — не менший за LCS із
    його вікном. Тож `ratio` цілого кандидата ≥ 200·LCS_min/(S+L). Мінус
    одиниця — запас на округлення до uint8.
    """
    import numpy as np

    w_min = thresh * stem_len / (200 - thresh)
    lcs_min = thresh / 100 * (stem_len + w_min) / 2
    return np.floor(200 * lcs_min / (stem_len + lens)) - 1


def _match_cdist(order: list[str], stems: list[str], thresh: int
                 ) -> dict[int, tuple[float, int]] | None:
    """Гуртове зіставлення через numpy, або None, якщо numpy немає."""
    try:
        import numpy as np
        from rapidfuzz import fuzz
        from rapidfuzz.process import cdist
    except ImportError:
        return None
    if not order:
        return {}
    lens = np.fromiter((len(n) for n in order), dtype=np.int32, count=len(order))
    best: dict[int, tuple[float, int]] = {}
    # Правило те саме, що в `decode._matches`: закороткий кандидат не
    # порівнюється, `partial_ratio` — лише коли кандидат не коротший за стем.
    # 🔴 `ratio` рахується з НИЗЬКИМ порогом: він і хіт, і передфільтр для
    # `partial_ratio`, який коштував 60 % зіставлення (27.6 млн пар на 16 тис.
    # сторінок), — див. `_partial_bound`. Той самий результат до бала.
    # `np.max`, а не метод: заглушки numpy 2.5 не мають перевантаження `ndarray.max()`
    # без осі (ні порожнього, ні з `axis=None`).
    lmax = int(np.max(lens)) if len(lens) else 0
    cutoff = 0
    if stems:
        cutoff = max(0, int(min(float(_partial_bound(len(s), np.int32(lmax), thresh))
                                for s in stems)))
    # ⚡ Один гуртовий прохід. Сам `ratio` дешевий; дорогі тут перетворення
    # пів мільйона рядків на кожен виклик `cdist` і маски numpy на кожен стем
    # (замір 21.10.2026 на пачці 0.53 млн слів × 22 стеми: другий прохід
    # 0.19 с, маски 0.29 с із 0.73). `score_hint`, `score_cutoff` і понад два
    # потоки на цей прохід не впливають.
    r = cdist(stems, order, scorer=fuzz.ratio, score_cutoff=cutoff,
              dtype=np.uint8, workers=-1)
    span = np.arange(lmax + 1, dtype=np.int32)
    gates: dict[int, Any] = {}
    for si, stem in enumerate(stems):
        size = len(stem)
        need = max(4, int(size * 0.6))
        floor = max(need, size)
        gate = gates.get(size)
        if gate is None:
            # Межа `partial` залежить лише від довжин стема й слова: таблиця на
            # довжину стема, закороткому слову — недосяжна (256).
            b = _partial_bound(size, span, thresh)
            gate = gates[size] = np.where(span >= floor, np.clip(b, 0, 255),
                                          256).astype(np.int16)[lens]
        row = r[si]
        hit: dict[int, int] = {}
        # ⚠ Хіт за `ratio` — із порогом у самому rapidfuzz: там поріг
        # порівнюється з дробовим балом, а uint8 округлює 77.8 до 78. Тож
        # округлений бал ≥ порога лише відбирає кандидатів (дробовий ≥ порога
        # завжди округлюється не нижче), а точний бал рахується на них.
        cand = np.flatnonzero(row >= thresh)
        if len(cand):
            cand = cand[lens[cand] >= need]
        if len(cand):
            exact = cdist([stem], [order[int(j)] for j in cand], scorer=fuzz.ratio,
                          score_cutoff=thresh, dtype=np.uint8, workers=-1)[0]
            for j, v in zip(cand.tolist(), exact.tolist(), strict=True):
                if v >= thresh:
                    hit[j] = v
        idx = np.flatnonzero(row >= gate)
        if len(idx):
            pr = cdist([stem], [order[int(j)] for j in idx], scorer=fuzz.partial_ratio,
                       score_cutoff=thresh, dtype=np.uint8, workers=-1)[0]
            for j, v in zip(idx.tolist(), pr.tolist(), strict=True):
                if v >= thresh and v > hit.get(j, 0):
                    hit[j] = v
        for j, v in hit.items():
            cur = best.get(j)
            if cur is None or v > cur[0]:
                best[j] = (float(v), si)
    return best


def _cands_of(conn: sqlite3.Connection, pid: int, nos: set[int]
              ) -> list[tuple[int, list[str]]]:
    """Кандидати потрібних рядків сторінки з блоба `pages.cands`."""
    row = conn.execute("select cands from pages where id=?", (pid,)).fetchone()
    if not row or row[0] is None:
        return []
    return [(no, rest.split(" "))
            for no, rest in _lines_of(zlib.decompress(row[0]).decode("utf-8"), nos)]


# ── кеш свіпів по прогонах ───────────────────────────────────────────────────
#: Версія формату кешу свіпів; зміна зіставлення — новий ключ, старі рядки
#: просто не читаються.
SWEEP_CACHE_VERSION = 1

#: Один хіт у кеші: сторінка, рядок, форма, бал, стем.
SweepRow = tuple[int, int, str, int, str]


def _sweep_key(stems: list[str], thresh: int) -> str:
    return hashlib.blake2b(
        json.dumps([sorted(stems), int(thresh), SWEEP_CACHE_VERSION],
                   ensure_ascii=False).encode("utf-8"), digest_size=10).hexdigest()


def _pack(rows: list[SweepRow]) -> bytes:
    return zlib.compress("\n".join(
        f"{pid}\t{no}\t{norm}\t{score}\t{stem}" for pid, no, norm, score, stem in rows
    ).encode("utf-8"), 6)


def _unpack(body: bytes | None) -> list[SweepRow]:
    if not body:
        return []
    out: list[SweepRow] = []
    for line in zlib.decompress(body).decode("utf-8").split("\n"):
        if not line:
            continue
        pid, no, norm, score, stem = line.split("\t")
        out.append((int(pid), int(no), norm, int(score), stem))
    return out


def _blocks_by_pages(conn: sqlite3.Connection, run_ids: list[int]) -> list[list[int]]:
    """Прогони блоками не більше `TRIGRAM_SCOPE_PAGES` сторінок, за порядком id."""
    sizes: dict[int, int] = {}
    ids = sorted(run_ids)
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        marks = ",".join("?" * len(chunk))
        for rid, n in conn.execute(f"select id, pages from runs where id in ({marks})", chunk):
            sizes[int(rid)] = int(n or 0)
    out: list[list[int]] = []
    cur: list[int] = []
    acc = 0
    for rid in ids:
        n = sizes.get(rid, 0)
        if cur and acc + n > TRIGRAM_SCOPE_PAGES:
            out.append(cur)
            cur, acc = [], 0
        cur.append(rid)
        acc += n
    if cur:
        out.append(cur)
    return out


def _sweep_block(conn: sqlite3.Connection, stems: list[str], run_ids: list[int],
                 thresh: int, *, progress: Callable[[int, int, str], None] | None = None,
                 cancel: Callable[[], bool] | None = None,
                 ) -> dict[int, list[SweepRow]] | None:
    """Свіп одного блока прогонів триграмами. None — перервано."""
    from nyshporka import htr_store as S

    expr = match_expr(stems)
    run_set = set(run_ids)
    raw: dict[int, set[int]] = {}
    for (rid,) in _fts_rows(conn, expr, run_ids):
        raw.setdefault(rid >> LINE_BITS, set()).add(rid & MAX_LINES)
    pages = _pages_for(conn, set(raw), run_set)
    # 🔴 Разом із рядком беруться кілька наступних. Склейка переносу
    # («Липовень» ⏎ «комъ») приписується рядку з ГОЛОВОЮ, а k-грам стема
    # стоїть у рядку з хвостом; без розширення хіт зникав би саме там, де
    # прізвище розірване, — рівно те, заради чого склейка існує.
    reach = S.LINE_BREAK_WINDOW
    wanted: dict[int, set[int]] = {}
    for pid, nos in raw.items():
        if pid in pages:
            wanted[pid] = {n for no in nos for n in range(no, no + reach + 1)}
    # Один виклик rapidfuzz на всі кандидати, а не по рядку, і кандидати —
    # ГОТОВІ, з блоба сторінки: породжувати їх наново в Python для сотень
    # тисяч рядків коштувало 190 с на запит по корпусу.
    norms: list[str] = []
    starts: list[int] = []
    owner: list[tuple[int, int]] = []
    for pid, no, ns in _cands_batch(conn, wanted, progress=progress, cancel=cancel):
        starts.append(len(norms))
        owner.append((pid, no))
        norms.extend(ns)
    if cancel and cancel():
        return None
    by_line: dict[tuple[int, int], tuple[float, int, int]] = {}
    for j, (sc, si) in _match_unique(norms, stems, thresh).items():
        key = owner[bisect_right(starts, j) - 1]
        cur = by_line.get(key)
        if cur is None or sc > cur[0]:
            by_line[key] = (sc, j, si)
    out: dict[int, list[SweepRow]] = {rid: [] for rid in run_ids}
    for (pid, no), (sc, j, si) in by_line.items():
        out[pages[pid][0]].append((pid, no, norms[j], round(sc), stems[si]))
    return out


#: Скільки процесів чешуть корпус одночасно; `None` — від заліза (`sweep_workers`).
#: Блок — розбір блобів кандидатів у Python (GIL), тож паралелять процеси, не потоки.
SWEEP_WORKERS: int | None = None
#: Змінна оточення, що перебиває і залізо, і `SWEEP_WORKERS`; `1` — по одному.
SWEEP_WORKERS_ENV = "NYSH_SWEEP_WORKERS"
#: Пам'ять одного воркера, ГБ. Пачка дооцінки швидкого каналу (20 тис. сторінок)
#: — пік 0,61 приватної пам'яті (замір 22.10.2026), тут із запасом.
#: 🔴 Блок свіпу триграмами — НЕ 1,5 ГБ, як записали 13.10: корпусний свіп роду
#: (23 написання, без швидкого індексу) тримав у трьох воркерах 2,5 / 5,1 / 7,7 ГБ
#: приватної пам'яті, і система зняла процеси через брак пам'яті, не дочекавшись
#: піку (22.10.2026). 8 — нижня межа поміряного, а не стеля; цей шлях вмикається,
#: коли швидкий індекс відмовив запиту як заширокому.
BLOCK_WORKER_GB = 8.0
FAST_WORKER_GB = 0.75
#: Яку частку ВІЛЬНОЇ пам'яті можна віддати воркерам. 11.10.2026 система вбила
#: три важкі процеси, що стояли поруч із WSL і редактором, — половина лишає
#: запас на те, що запуститься поруч під час свіпу.
MEM_SHARE = 0.5


def sweep_workers(n_blocks: int, *, worker_gb: float = BLOCK_WORKER_GB) -> int:
    """Скільки процесів дати свіпу: від заліза, а не сталою.

    🔴 Нишпорка йде на різне залізо: стала «3» на ноутбуці з 8 ГБ — це 4,5 ГБ
    воркерам понад сам процес пошуку, а на машині з 12 ядрами й 32 ГБ вона
    лишає половину ядер без роботи (корпус: 3 процеси — 79 с, 6 — 62–67 с, замір
    22.10.2026). Тому: фізичні ядра, половина вільної пам'яті на пам'ять
    воркера, не більше пачок. Змінна оточення чи
    `SWEEP_WORKERS` перебивають розрахунок.
    """
    raw = os.environ.get(SWEEP_WORKERS_ENV, "").strip()
    n: int | None = None
    if raw:
        try:
            n = int(raw)
        except ValueError:
            n = None
    if n is None:
        n = SWEEP_WORKERS if SWEEP_WORKERS is not None else _hardware_workers(worker_gb)
    return max(1, min(n, n_blocks))


def _hardware_workers(worker_gb: float) -> int:
    from nyshporka.core.cpu import usable_cores

    by_cores = usable_cores()
    try:
        import psutil

        # Фізичні ядра, а не логічні: бал rapidfuzz у кожному воркері й так бере
        # кілька потоків, і понад фізичні ядра процеси лише ділять ті самі. На
        # 6 фізичних / 12 логічних: 6 процесів — 67 с, 11 — 64 с за вдвічі
        # більшої пам'яті (замір 22.10.2026).
        physical = psutil.cpu_count(logical=False)
        if physical:
            by_cores = min(by_cores, int(physical))
        free_gb = psutil.virtual_memory().available / 2 ** 30
    except Exception:
        return max(1, min(by_cores, 2))     # пам'ять невідома — обережно
    by_mem = int(free_gb * MEM_SHARE / max(worker_gb, 0.1))
    return max(1, min(by_cores, by_mem))


def _block_init(ws: Any) -> None:
    """Воркер працює в просторі того, хто кликав: `--workspace` живе лише в
    батьківському процесі, і без цього воркер відкрив би чужий стор."""
    from nyshporka.core.workspace import use

    use(ws)


def _block_job(stems: list[str], block: list[int], thresh: int
               ) -> dict[int, list[SweepRow]] | None:
    conn = connect(readonly=True)
    try:
        return _sweep_block(conn, stems, block, thresh)
    finally:
        conn.close()


def _sweep_parallel(conn: sqlite3.Connection, stems: list[str], blocks: list[list[int]],
                    thresh: int, key: str, workers: int, *,
                    marks: dict[int, str],
                    progress: Callable[[int, int, str], None] | None = None,
                    cancel: Callable[[], bool] | None = None,
                    ) -> tuple[list[dict[int, list[SweepRow]] | None], bool]:
    """Блоки в `workers` процесах. Кеш кожного блока пишеться, щойно він готовий:
    обірваний свіп не губить прочесане. Повертає результати В ПОРЯДКУ блоків —
    той самий порядок хітів, що й у послідовного проходу."""
    import multiprocessing as mp
    from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait

    from nyshporka.core.workspace import workspace

    out: list[dict[int, list[SweepRow]] | None] = [None] * len(blocks)
    ctx = mp.get_context("spawn")
    ex = ProcessPoolExecutor(max_workers=workers, mp_context=ctx,
                             initializer=_block_init, initargs=(workspace(),))
    cancelled = False
    try:
        futs = {ex.submit(_block_job, stems, b, thresh): i for i, b in enumerate(blocks)}
        pending = set(futs)
        done_n = 0
        while pending:
            if cancel and cancel():
                cancelled = True
                break
            # Таймаут лише заради `cancel`: блок іде десятки секунд, і людина,
            # що натиснула «стоп», не мусить чекати його кінця.
            done, pending = wait(pending, timeout=1.0, return_when=FIRST_COMPLETED)
            for f in done:
                got = f.result()
                i = futs[f]
                out[i] = got
                done_n += 1
                if progress:
                    progress(done_n, len(blocks), PHASE_SWEEP)
                if got is not None:
                    _sweep_put(conn, key, got, marks)
    finally:
        ex.shutdown(wait=True, cancel_futures=True)
    return out, cancelled


def _index_marks(conn: sqlite3.Connection, run_ids: list[int]) -> dict[int, str]:
    """`runs.id` → `indexed_at`: позначка збірки, під якою прогін зараз у сторі."""
    out: dict[int, str] = {}
    for i in range(0, len(run_ids), 500):
        chunk = run_ids[i:i + 500]
        marks = ",".join("?" * len(chunk))
        for rid, at in conn.execute(
                f"select id, coalesce(indexed_at,'') from runs where id in ({marks})", chunk):
            out[int(rid)] = str(at)
    return out


def _sweep_put(conn: sqlite3.Connection, key: str, got: dict[int, list[SweepRow]],
               marks: dict[int, str]) -> bool:
    """Покласти результати блока в кеш; замок іншої сесії — просто без кешу.

    🔴 Кешується лише прогін, який і досі в сторі під тією самою збіркою, що була
    на початку свіпу (`marks`). Ключ кешу — `runs.id`, а SQLite видає звільнений
    найбільший id повторно: прогін, перебудований іншою сесією, поки цей свіп
    рахував, отримував той самий id, і результат СТАРОГО тексту лягав у кеш
    нового — назавжди, до наступної перебудови. Перевірка й запис — в одній
    транзакції: збірка, що встигла між ними, зірве запис, а не проскочить.
    """
    if not got:
        return True
    try:
        conn.execute("begin")
        now = _index_marks(conn, list(got))
        rows = [(rid, key, _pack(lst)) for rid, lst in got.items()
                if rid in marks and now.get(rid) == marks[rid]]
        if rows:
            conn.executemany("insert or replace into sweeps(run_id, key, body) values(?,?,?)",
                             rows)
        conn.commit()
        return True
    except sqlite3.OperationalError:
        with contextlib.suppress(sqlite3.Error):
            conn.rollback()
        return False


#: Фази свіпу для поступу. Людина бачить їх у черзі робіт: «індекс нових
#: прогонів 3 із 8» і «блоки корпусу 12 із 40» — дві різні роботи, і одне
#: «прогін 0 із 0» на обидві виглядало як зависання (холодний прохід 07.10.2026).
PHASE_INDEX = "індекс нових прогонів"
PHASE_SWEEP = "блоки корпусу"
PHASE_PAGES = "сторінки корпусу"
PHASE_FAST = "швидкий індекс: рядки-кандидати"


def sweep(stems: list[str], runs: list[str], *, thresh: int = 78,
          build_budget: int = 0,
          progress: Callable[[int, int, str], None] | None = None,
          cancel: Callable[[], bool] | None = None,
          fast: bool | None = None) -> dict[str, Any]:
    """Прочесати прогони через стор. Та сама відповідь, що `decode.sweep`.

    🔴 Або всі, або жоден — як і в gzip-індексу: якщо застарілих прогонів
    більше за бюджет, жоден не збирається, і `unindexed` каже, скільки лишилось
    поза пошуком. Зібрати «скільки встигнеться» означало б віддати нуль зі
    знаменником, що залежить від порядку тек.

    🔴 Кеш по ПРОГОНАХ, ключ — стеми й поріг. Той самий рід шукають по корпусу
    щосесії, а прочитаних справ між сесіями додається кілька: перший свіп
    рахує все (хвилини), кожен наступний — лише нові чи перечитані прогони.
    Кеш живе з прогоном: перечитали — `_delete_run` зніс і його рядок кешу.

    🔴 Один режим передфільтра — триграми, блоками до `TRIGRAM_SCOPE_PAGES`.
    Режим «корпусу» на парах грам губив 5 % сторінок саме в смузі 78–84, де
    живуть скалічені форми, і при цьому коштував 48 с FTS (рецензія 08.09,
    третій раунд); триграми в межах блока на 30 тис. сторінок губили 0 сторінок.
    """

    conn = connect()
    try:
        known = stamps(conn)
        st = stamps_for(runs)
        stale = [r for r in runs if st[r] and known.get(r) != st[r]]
        # Змінилась лише мета — штамп поновлюється без бюджету (один перелік теки);
        # бюджет — лише на справжню зміну тексту.
        if stale and restamp_meta_only(stale, conn=conn, cancel=cancel):
            known = stamps(conn)
            stale = [r for r in runs if st[r] and known.get(r) != st[r]]
        if 0 < len(stale) <= max(0, build_budget):
            for i, r in enumerate(stale, 1):
                if cancel and cancel():
                    # Спинили посеред індексування: прочісувати нічого не
                    # починаємо — відповідь була б на індексі, що сам не знає,
                    # скільки в ньому бракує.
                    return {"hits": [], "scanned": 0, "runs": len(runs),
                            "unindexed": len(runs), "backend": "store", "cached": 0,
                            "computed": 0, "cancelled": True,
                            "rules_stale": rules_stale(conn)}
                if progress:
                    progress(i, len(stale), PHASE_INDEX)
                try:
                    # Пошук людини не чекає пів години: лише `BUSY_TIMEOUT`.
                    index_run_if_stale(conn, r)
                except sqlite3.OperationalError as exc:
                    # Інша сесія тримає стор на запис: цей прогін лишається
                    # поза пошуком і йде в `unindexed`, а не валить запит.
                    if not _locked_error(exc):
                        raise
                    with contextlib.suppress(sqlite3.Error):
                        conn.rollback()
            known = stamps(conn)
            st = stamps_for(runs)
        ready = [r for r in runs if st[r] and known.get(r) == st[r]]
        missing = len(runs) - len(ready)
        ids = _run_ids(conn, ready)
        by_id = {v: k for k, v in ids.items()}
        hits: list[dict[str, Any]] = []
        rstale = rules_stale(conn)
        if not ids or not stems:
            return {"hits": hits, "scanned": len(ready), "runs": len(runs),
                    "unindexed": missing, "backend": "store", "cached": 0,
                    "computed": 0, "rules_stale": rstale}
        key = _sweep_key(stems, thresh)
        run_ids = list(ids.values())
        # Позначка збірки кожного прогону ДО свіпу: кеш пишеться лише під неї.
        built = _index_marks(conn, run_ids)
        cached: dict[int, bytes | None] = {}
        with contextlib.suppress(sqlite3.OperationalError):
            for i in range(0, len(run_ids), 500):
                chunk = run_ids[i:i + 500]
                marks = ",".join("?" * len(chunk))
                for rid, body in conn.execute(
                        f"select run_id, body from sweeps where key=? and run_id in ({marks})",
                        [key, *chunk]):
                    cached[int(rid)] = body
        todo = [rid for rid in run_ids if rid not in cached]
        rows: list[SweepRow] = []
        for body in cached.values():
            rows.extend(_unpack(body))
        # ⚡ Передфільтр Tantivy (`search.fastidx`) для прогонів, які індекс несе
        # під свіжим штампом; решта — триграмами, як завжди.
        fast_runs: list[int] = []
        fast_rows = 0
        fast_error = ""
        cancelled = False
        todo_pages = 0
        if todo and _fast_wanted(fast):
            from nyshporka.search import fastidx as FX

            # Запит до індексу — 12–50 с незалежно від області; свіп малої
            # області дешевший. Індекс береться, коли область велика, коли
            # відповідь для цих стемів уже порахована, або коли його просили явно.
            todo_pages = _pages_of_runs(conn, todo)
            if fast or FX.known(stems) or todo_pages >= FAST_MIN_PAGES:
                fast_runs = FX.covered(conn, todo)
        if fast_runs:
            try:
                got_fast = _sweep_fast_cached(conn, stems, fast_runs, thresh, key,
                                              built=built,
                                              whole=len(fast_runs) == _runs_total(conn),
                                              progress=progress, cancel=cancel)
            except _FastCancelled:
                cancelled = True
                fast_runs = []
                todo = []
            except Exception as exc:  # індекс лише прискорює
                # Зіпсований чи зайнятий індекс не валить пошук: ті самі прогони
                # іде прочесати точний шлях, триграми (рецензія 20.10.2026).
                # 🔴 Але не мовчки й не сам. Індекс узяли, бо область велика, а
                # свіп великої області — це десятки хвилин (07.12.2026: 767 справ,
                # 30 хв, а людина чекала хвилини й не знала чому). Тож без
                # дозволу на повільний шлях пошук повертається з причиною й
                # виходом, а свіпом іде лише тоді, коли людина сказала «так».
                fast_error = f"{type(exc).__name__}: {exc}"
                if not slow_allowed():
                    raise SlowRefused.from_fast(
                        exc, pages=todo_pages or _pages_of_runs(conn, fast_runs),
                        runs=len(fast_runs)) from exc
                from nyshporka.search import fastidx as FX

                why = ("заширокий для швидкого індексу" if isinstance(exc, FX.TooBroad)
                       else "швидкий індекс недоступний")
                print(f"⚠ {why} ({exc}) — шукаю свіпом, як просили", file=sys.stderr)
                fast_runs = []
            else:
                for lst in got_fast.values():
                    rows.extend(lst)
                    fast_rows += len(lst)
                fast_set = set(fast_runs)
                todo = [rid for rid in todo if rid not in fast_set]
        if todo and fast is not False:
            _refuse_silent_sweep(conn, todo)
        blocks = _blocks_by_pages(conn, todo)
        workers = sweep_workers(len(blocks))
        if workers > 1:
            outs, cancelled = _sweep_parallel(conn, stems, blocks, thresh, key, workers,
                                              marks=built,
                                              progress=progress, cancel=cancel)
            for got in outs:
                if got is None:
                    continue
                for lst in got.values():
                    rows.extend(lst)
            blocks = []
        for bi, block in enumerate(blocks, 1):
            if progress:
                progress(bi, len(blocks), PHASE_SWEEP)
            # Один блок — поступ зсередини нього (сторінки кандидатів): інакше на
            # весь пошук стояло «блоки корпусу 1 із 1».
            inner = None
            if progress and len(blocks) == 1:
                def inner(i: int, n: int, _w: str) -> None:
                    progress(i, n, PHASE_PAGES)
            got = _sweep_block(conn, stems, block, thresh, progress=inner, cancel=cancel)
            if got is None:
                cancelled = True
                break
            for lst in got.values():
                rows.extend(lst)
            _sweep_put(conn, key, got, built)
        if fast_runs and not fast_rows and not cancelled:
            # 🔴 Нуль не друкується на передфільтрі: швидкий канал губить частину
            # смуги 90–94, тож «немає» по області підтверджує свіп триграмами.
            # Рахуються рядки САМЕ швидкої частини: хіти з кешу свіпу по інших
            # прогонах тієї ж області нуля швидкого каналу не підтверджують
            # (рецензія 20.10.2026). Одиниця — область, як усюди в пакеті: пошук
            # по серії питає справу за справою, і нуль справи підтверджує свіп
            # цієї справи; поштучно по прогонах корпусу це був би повний свіп.
            for block in _blocks_by_pages(conn, fast_runs):
                got = _sweep_block(conn, stems, block, thresh, cancel=cancel)
                if got is None:
                    cancelled = True
                    break
                for lst in got.values():
                    rows.extend(lst)
                _sweep_put(conn, key, got, built)
            fast_runs = []
        pages = _pages_for(conn, {r[0] for r in rows}, set(run_ids))
        for pid, no, norm, score, stem in rows:
            got_page = pages.get(pid)
            if got_page is None:
                continue
            hits.append({"name": by_id[got_page[0]], "page": got_page[1], "line_no": no,
                         "line_index": no - 1, "norm": norm, "stem": stem, "score": score})
        return {"hits": hits, "scanned": len(ready), "runs": len(runs),
                "unindexed": missing, "backend": "store", "cached": len(cached),
                "computed": len(todo), "cancelled": cancelled, "rules_stale": rstale,
                "fast_runs": len(fast_runs), "fast_error": fast_error}
    finally:
        conn.close()


#: Змінна оточення: `0` — не брати передфільтр Tantivy, навіть якщо індекс є.
FAST_ENV = "NYSH_FAST"

#: Дозвіл на повільний шлях: свіп великої області, коли швидкий індекс відмовив.
_SLOW_OK: ContextVar[bool] = ContextVar("nysh_slow_ok", default=False)


def slow_allowed() -> bool:
    """Чи дозволено в цьому запиті йти свіпом там, де відмовив швидкий індекс."""
    return _SLOW_OK.get()


@contextlib.contextmanager
def allow_slow(on: bool = True) -> Iterator[None]:
    """Дозволити (чи ні) повільний свіп у межах блока — `--sweep` команди пошуку."""
    tok = _SLOW_OK.set(bool(on))
    try:
        yield
    finally:
        _SLOW_OK.reset(tok)


def _gb(b: int) -> str:
    return f"{b / 2**30:.1f} ГБ"


#: Скільки коштує свіп — в усіх відмовах однаково.
SLOW_NOTE = ("Свіпом без індексу ця область іде довго (замір 07.12.2026: 493 тис. "
             "сторінок — 30 хв). Іти свіпом — `--sweep`.")


class SlowRefused(Exception):
    """Швидкий індекс відмовив на великій області (чи його немає), а свіпу ніхто не дозволяв.

    🔴 Навмисно НЕ `RuntimeError`: `htr_store.search` ловить `RuntimeError` стору
    й мовчки переходить на gzip-індекс — відмова мусить дійти до людини.
    """

    def __init__(self, text: str, *, reason: str, pages: int, runs: int,
                 total: int = 0, limit: int = 0, need_bytes: int = 0,
                 free_bytes: int | None = None) -> None:
        super().__init__(text)
        self.reason = reason
        self.pages = pages
        self.runs = runs
        self.total = total
        self.limit = limit
        self.need_bytes = need_bytes
        self.free_bytes = free_bytes

    def envelope(self) -> Envelope:
        """Відмова конвертом операції: текст причини й числа в `data.slow_refused`."""
        from nyshporka.core.envelope import fail

        env = fail(str(self))
        env.data = {"slow_refused": self.as_dict()}
        return env

    def as_dict(self) -> dict[str, Any]:
        return {"reason": self.reason, "pages": self.pages, "runs": self.runs,
                "rows": self.total, "limit": self.limit, "need_bytes": self.need_bytes,
                "free_bytes": self.free_bytes, "text": str(self)}

    @classmethod
    def from_fast(cls, exc: BaseException, *, pages: int, runs: int) -> SlowRefused:
        from nyshporka.search import fastidx as FX

        area = f"{runs} прогонів, {pages:_} сторінок".replace("_", " ")
        slow = SLOW_NOTE
        if isinstance(exc, FX.TooBroad) and exc.by_memory:
            free = _gb(exc.free_bytes) if exc.free_bytes is not None else "?"
            text = (f"швидкому індексу бракує пам'яті: запит бере {exc.total:_} рядків "
                    f"індексу, а вільної пам'яті ({free}) вистачає на {exc.limit or 0:_}. "
                    f"Звільніть пам'ять до ~{_gb(exc.need_bytes)} вільної (закрийте важкі "
                    f"процеси) і повторіть — тоді індекс знайде за хвилини. Область: {area}. "
                    + slow).replace("_", " ")
            return cls(text, reason="memory", pages=pages, runs=runs, total=exc.total,
                       limit=exc.limit or 0, need_bytes=exc.need_bytes,
                       free_bytes=exc.free_bytes)
        if isinstance(exc, FX.TooBroad):
            text = (f"запит заширокий для швидкого індексу на будь-якій машині: бере "
                    f"{exc.total:_} рядків, стеля {FX.MAX_HITS:_}. Звузьте область "
                    f"(--case, --year, --archive) або написання. Область: {area}. "
                    + slow).replace("_", " ")
            return cls(text, reason="too_broad", pages=pages, runs=runs, total=exc.total,
                       limit=exc.limit or 0)
        text = (f"швидкий індекс недоступний ({type(exc).__name__}: {exc}). "
                f"Перевірте `nysh text state` / `nysh text index --fast`. Область: {area}. "
                + slow)
        return cls(text, reason="unavailable", pages=pages, runs=runs)

    @classmethod
    def no_index(cls, *, pages: int, runs: int) -> SlowRefused:
        """Індексу немає, або він цих прогонів ще не бачив."""
        from nyshporka.search import fastidx as FX

        if FX.exists():
            reason, what = "behind", ("швидкий індекс цих прогонів ще не бачив. "
                                      "Догнати: `nysh text index --fast`")
        elif FX.available():
            reason, what = "no_index", ("швидкого індексу ще не зібрано. "
                                        "Зібрати: `nysh text index --fast`")
        else:
            from nyshporka.setup.update import how_to_update

            reason, what = "no_index", (
                f"швидкого індексу немає. Поставити: `{how_to_update(add=('fast',))}`, "
                f"далі зібрати: `nysh text index --fast`")
        area = f"{runs} прогонів, {pages:_} сторінок".replace("_", " ")
        return cls(f"пошук не почато: область завелика, а {what}. Або звузьте її: --case, "
                   f"--year, --archive. Область: {area}. {SLOW_NOTE}",
                   reason=reason, pages=pages, runs=runs)


#: Від скількох сторінок в області передфільтр Tantivy дешевший за свіп: свіп
#: корпусу (3 млн стор.) — ~4,6 хв трьома воркерами, запит до індексу — 12–50 с
#: плюс дооцінка рядків (заміри 20.10.2026).
FAST_MIN_PAGES = 200_000


def runs_indexed_since(day: str) -> list[str]:
    """Імена прогонів, що лягли в стор (`indexed_at`) від дня `day` включно.

    ⚠ Перечитаний чи переіндексований старий прогін теж «ліг» від цього дня:
    для пошуку роду це правильно — його текст змінився.
    """
    conn = connect(readonly=True)
    try:
        return [str(r[0]) for r in conn.execute(
            "select run from runs where indexed_at >= ? order by run", (day,))]
    finally:
        conn.close()


def _refuse_silent_sweep(conn: sqlite3.Connection, run_ids: list[int]) -> None:
    """🔴 Велику область без швидкого індексу не обходимо мовчки.

    Відмова була лише для індексу, який є, але не впорався. Без індексу той самий обхід
    ішов без слова: на 6,6 млн сторінок — години, а агент обривав команду й бачив порожній
    вивід, схожий на «не знайшлось» (відгук порталу 63, 29.12.2026). У вікні обхід іде
    далі: там видно поступ і є кому спинити.
    """
    from nyshporka.core import progress as P

    if (slow_allowed() or P.stoppable()
            or os.environ.get(FAST_ENV, "").strip() == "0"):
        return
    pages = _pages_of_runs(conn, run_ids)
    if pages >= FAST_MIN_PAGES:
        raise SlowRefused.no_index(pages=pages, runs=len(run_ids))


def _pages_of_runs(conn: sqlite3.Connection, run_ids: list[int]) -> int:
    total = 0
    for i in range(0, len(run_ids), 500):
        chunk = run_ids[i:i + 500]
        marks = ",".join("?" * len(chunk))
        total += int(conn.execute(f"select coalesce(sum(pages), 0) from runs where id in ({marks})",
                                  chunk).fetchone()[0])
    return total


def _fast_wanted(fast: bool | None) -> bool:
    if fast is not None:
        return fast
    if os.environ.get(FAST_ENV, "").strip() == "0":
        return False
    from nyshporka.search import fastidx as FX

    return FX.exists()


def _runs_total(conn: sqlite3.Connection) -> int:
    return int(conn.execute("select count(*) from runs").fetchone()[0])


class _FastCancelled(Exception):
    """Людина спинила пошук посеред швидкого каналу: нічого не кешувати."""


def _sweep_fast_cached(conn: sqlite3.Connection, stems: list[str], run_ids: list[int],
                       thresh: int, key: str, *, whole: bool, built: dict[int, str],
                       progress: Callable[[int, int, str], None] | None = None,
                       cancel: Callable[[], bool] | None = None,
                       ) -> dict[int, list[SweepRow]]:
    """Прогони через Tantivy, з кешем під окремим ключем: його відповідь не та
    сама, що в триграм, і змішувати їх в одному рядку кешу не можна."""
    from nyshporka.search import fastidx as FX

    fkey = f"{key}{FAST_KEY_SUFFIX}:s{FX.SCHEMA}q{FX.QUERY_VERSION}"
    out: dict[int, list[SweepRow]] = {}
    with contextlib.suppress(sqlite3.OperationalError):
        for i in range(0, len(run_ids), 500):
            chunk = run_ids[i:i + 500]
            marks = ",".join("?" * len(chunk))
            for rid, body in conn.execute(
                    f"select run_id, body from sweeps where key=? and run_id in ({marks})",
                    [fkey, *chunk]):
                out[int(rid)] = _unpack(body)
    todo = [rid for rid in run_ids if rid not in out]
    if todo:
        got = _sweep_fast(conn, stems, todo, thresh, whole=whole and not out,
                          progress=progress, cancel=cancel)
        _sweep_put(conn, fkey, got, built)
        out.update(got)
    return out


#: Ключ кешу відповідей швидкого каналу — поруч із ключем свіпу.
FAST_KEY_SUFFIX = ":fast"


def _sweep_fast(conn: sqlite3.Connection, stems: list[str], run_ids: list[int],
                thresh: int, *, whole: bool = False,
                progress: Callable[[int, int, str], None] | None = None,
                cancel: Callable[[], bool] | None = None) -> dict[int, list[SweepRow]]:
    """Рядки-кандидати з Tantivy → той самий `_match_unique` лише по них.
    `whole` — прогони покривають увесь стор, фільтр за ними зайвий.

    🔴 Дооцінка поширеного прізвища — мільйони рядків, і в одному процесі вона
    програвала свіпу, який іде трьома воркерами («Мельник» на корпусі: 6 хв
    дооцінки проти 4 хв усього свіпу, замір 20.10.2026). Тому від
    `FAST_PARALLEL_PAGES` сторінок вона йде тими самими воркерами, що й свіп.
    """
    from nyshporka.search import fastidx as FX

    # Прогін кожного рядка індекс віддає сам (поле `run`): звірка сторінок зі
    # стором (`_pages_for`) на мільйоні кандидатів коштувала 121 с — більше за
    # усю дооцінку (замір 20.10.2026).
    if progress:
        progress(0, 1, PHASE_FAST)
    got = FX.by_run(stems)
    if cancel and cancel():
        raise _FastCancelled
    run_of: dict[int, int] = {}
    wanted: dict[int, set[int]] = {}
    for rid in (got.keys() if whole else run_ids):
        for pid, no in got.get(rid, ()):
            run_of[pid] = rid
            wanted.setdefault(pid, set()).add(no)
    pids = sorted(wanted)
    chunks = [{p: sorted(wanted[p]) for p in pids[i:i + FAST_CHUNK_PAGES]}
              for i in range(0, len(pids), FAST_CHUNK_PAGES)]
    workers = (sweep_workers(len(chunks), worker_gb=FAST_WORKER_GB)
               if len(pids) >= FAST_PARALLEL_PAGES else 1)
    if workers > 1:
        import multiprocessing as mp
        from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait

        from nyshporka.core.workspace import workspace

        parts: list[list[SweepRow]] = []
        ex = ProcessPoolExecutor(max_workers=workers, mp_context=mp.get_context("spawn"),
                                 initializer=_block_init, initargs=(workspace(),))
        try:
            pending = {ex.submit(_fast_job, stems, ch, thresh) for ch in chunks}
            while pending:
                # Таймаут лише заради `cancel`: пачка йде секунди, і «стоп» не
                # мусить чекати кінця всієї дооцінки (рецензія 20.10.2026).
                if cancel and cancel():
                    raise _FastCancelled
                done, pending = wait(pending, timeout=1.0, return_when=FIRST_COMPLETED)
                parts.extend(f.result() for f in done)
                if progress:
                    progress(len(parts), len(chunks), PHASE_FAST)
        finally:
            ex.shutdown(wait=True, cancel_futures=True)
    else:
        parts = []
        for i, ch in enumerate(chunks, 1):
            if cancel and cancel():
                raise _FastCancelled
            parts.append(_rerank_lines(conn, stems, ch, thresh))
            if progress:
                progress(i, len(chunks), PHASE_FAST)
    out: dict[int, list[SweepRow]] = {rid: [] for rid in run_ids}
    for part in parts:
        for pid, no, norm, sc, stem in part:
            out.setdefault(run_of[pid], []).append((pid, no, norm, sc, stem))
    return out


#: Сторінок-кандидатів на одну пачку дооцінки.
FAST_CHUNK_PAGES = 20_000
#: Від скількох сторінок-кандидатів дооцінка йде воркерами: старт процесу —
#: секунди, і для малої видачі він дорожчий за саму роботу.
FAST_PARALLEL_PAGES = 40_000


def _rerank_lines(conn: sqlite3.Connection, stems: list[str], chunk: dict[int, list[int]],
                  thresh: int) -> list[SweepRow]:
    """(pid, рядок, слово, бал, стем) для рядків пачки з балом не нижче порога."""
    norms: list[str] = []
    starts: list[int] = []
    owner: list[tuple[int, int]] = []
    for pid, no, ns in _cands_batch(conn, {p: set(v) for p, v in chunk.items()}):
        starts.append(len(norms))
        owner.append((pid, no))
        norms.extend(ns)
    by_line: dict[tuple[int, int], tuple[float, int, int]] = {}
    for j, (sc, si) in _match_unique(norms, stems, thresh).items():
        k = owner[bisect_right(starts, j) - 1]
        cur = by_line.get(k)
        if cur is None or sc > cur[0]:
            by_line[k] = (sc, j, si)
    return [(pid, no, norms[j], round(sc), stems[si])
            for (pid, no), (sc, j, si) in by_line.items()]


def _fast_job(stems: list[str], chunk: dict[int, list[int]], thresh: int) -> list[SweepRow]:
    conn = connect(readonly=True)
    try:
        return _rerank_lines(conn, stems, chunk, thresh)
    finally:
        conn.close()


# ── друге слово поруч із першим ──────────────────────────────────────────────
#: Місце першого слова: прогін, сторінка, рядок (з одиниці), слово-кандидат.
Spot = tuple[str, int | str, int, str]


def _match_names(norms: list[str], stems: list[str], thresh: int,
                 origin: dict[str, str] | None) -> dict[int, tuple[float, int]]:
    """`_match_unique` без прізвищ, що лише починаються з короткої форми імені
    (`names.fits_nest`): те саме правило, що й для першого слова (`decode.lyshe_imena`)."""
    got = _match_unique(norms, stems, thresh)
    if not origin:
        return got
    from nyshporka.records import names as NAMES

    def chuzhe(stem: str, norm: str) -> bool:
        return origin.get(stem) == NAMES.ORIGIN_GIVEN and not NAMES.fits_nest(norm, stem)

    insha: dict[str, tuple[float, int] | None] = {}
    for j in [j for j, (_sc, si) in got.items() if chuzhe(stems[si], norms[j])]:
        norm = norms[j]
        if norm not in insha:
            reshta = [k for k, s in enumerate(stems) if not chuzhe(s, norm)]
            z = _match_unique([norm], [stems[k] for k in reshta], thresh).get(0)
            insha[norm] = (z[0], reshta[z[1]]) if z else None
        if (kraschyi := insha[norm]) is None:
            del got[j]
        else:
            got[j] = kraschyi
    return got


def near_lines(stems: list[str], spots: list[Spot], *, window: int = 1,
               thresh: int = 78, first: list[str] | None = None,
               origin: dict[str, str] | None = None,
               ) -> dict[int, tuple[int, str, int, str]]:
    """Друге слово у вікні ±`window` рядків довкола кожного місця першого.

    Повертає індекс місця → (рядок, слово, бал, стем) найкращого збігу; на
    рівних балах — ближчий рядок. Бал виносить той самий `_match_unique`, що й
    прізвищний свіп, тож поріг і правило довжини ті самі.

    🔴 Друге слово судиться лише на рядках біля першого, а не по всій області:
    ім'я чи село на корпусі стоїть на мільйонах рядків, і окремий свіп по ньому
    коштував би більше, ніж перший. Перетин після двох свіпів дав би ту саму
    відповідь за в рази більшу ціну.

    🔴 Кандидат, схожий на перше слово (`first` — його стеми) не менше, ніж на
    друге, другим не зараховується: це саме перше слово або склейка з ним.
    Без цього «Іван» знаходився б усередині «Іваненко» на тому самому місці.
    Правило «не міститься в першому» тут не годиться: кандидати стору — це й
    пари слів, і перше слово часто знайдене парою «Иванъ Вербищинскій», яка
    містить справжнє ім'я поруч.
    """
    if not spots or not stems:
        return {}
    conn = connect(readonly=True)
    try:
        at = _spot_pids(conn, spots)
        wanted: dict[int, set[int]] = {}
        for (_run, _page, no, _w), pid in zip(spots, at, strict=True):
            if pid is not None:
                wanted.setdefault(pid, set()).update(range(max(0, no - window), no + window + 1))
        norms: list[str] = []
        owner: list[tuple[int, int]] = []
        for pid, no, ns in _cands_batch(conn, wanted):
            norms.extend(ns)
            owner.extend([(pid, no)] * len(ns))
    finally:
        conn.close()
    by_line: dict[tuple[int, int], list[tuple[int, str, int]]] = {}
    for j, (sc, si) in _match_names(norms, stems, thresh, origin).items():
        by_line.setdefault(owner[j], []).append((round(sc), norms[j], si))
    as_first: dict[str, int] = {}
    if first:
        words = sorted({w for hits in by_line.values() for _sc, w, _si in hits})
        as_first = {words[j]: round(sc)
                    for j, (sc, _si) in _match_unique(words, first, thresh).items()}
    out: dict[int, tuple[int, str, int, str]] = {}
    for i, (_run, _page, no, word) in enumerate(spots):
        pid = at[i]
        if pid is None:
            continue
        best: tuple[tuple[int, int, int], int, str, int] | None = None
        for dist in range(window + 1):
            for line in (no,) if dist == 0 else (no - dist, no + dist):
                for sc, w, si in by_line.get((pid, line), ()):
                    if w == word or as_first.get(w, 0) >= sc:
                        continue
                    # на рівних — ближчий рядок, далі найкоротший кандидат:
                    # саме слово, а не пара з ним («Иванъ», не «родился Иванъ»)
                    key = (sc, -dist, -len(w))
                    if best is None or key > best[0]:
                        best = (key, line, w, si)
        if best is not None:
            out[i] = (best[1], best[2], best[0][0], stems[best[3]])
    return out


def _spot_pids(conn: sqlite3.Connection, spots: list[Spot]) -> list[int | None]:
    """pid сторінки кожного місця (None — сторінки в сторі немає)."""
    run_ids = _run_ids(conn, sorted({str(s[0]) for s in spots}))
    pid_of: dict[tuple[str, str], int] = {}
    for run, rid in run_ids.items():
        for pid, page in conn.execute("select id, page from pages where run_id=?", (rid,)):
            pid_of[(run, str(page))] = int(pid)
    return [pid_of.get((str(run), str(page))) for run, page, _no, _w in spots]


#: Пара слів одного рядка: (слово, бал, стем) лівого й (слово, бал, стем) правого.
Follow = tuple[tuple[str, int, str], tuple[str, int, str]]


def follow_lines(left: list[str], right: list[str], spots: list[Spot], *,
                 thresh: int = 78,
                 origins: tuple[dict[str, str] | None, dict[str, str] | None] = (None, None),
                 ) -> dict[int, Follow]:
    """Праве слово ОДРАЗУ після лівого в тому самому рядку: ім'я + по батькові.

    Повертає індекс місця → найсильніша така пара в рядку місця. Слова — норми
    токенів сирого рядка, бал — той самий `_match_unique`, що в свіпі.

    🔴 Порядок і сусідство судяться по сирому рядку, а не по кандидатах стору:
    кандидати — це ще й пари та склейки слів, записані без роздільника, тож із
    них не видно, котре слово стоїть за котрим. Через це `near` на корпусі давав
    «Кирила Осипова» (по батькові навпаки) і двох різних людей сусідніх рядків
    на рівних із «Іосифъ Кириловъ» — 97 тис. пар, верхні 300 усі з балом 100
    (20.10.2026).

    ⚠ Правила `near_lines` «схоже на перше — не друге» тут немає й не треба:
    ліве й праве — різні токени рядка, тож саме перше слово другим стати не
    може, а «Петръ Петровъ» (ім'я й по батькові одного кореня) — справжня пара.
    Тому й відбір рядків для цього режиму (`textops.near`) іде без нього.

    ⚠ Межа — рядок: пара, розірвана переносом («…Іосифъ» / «Кириловъ…»), тут
    не знаходиться; її ловить звичайний `near` з вікном 1.
    """
    if not spots or not left or not right:
        return {}
    conn = connect(readonly=True)
    try:
        at = _spot_pids(conn, spots)
        nos: dict[int, set[int]] = {}
        for (_run, _page, no, _w), pid in zip(spots, at, strict=True):
            if pid is not None:
                nos.setdefault(pid, set()).add(no)
        line_of: dict[tuple[int, int], str] = {}
        for pid, want in nos.items():
            lines = _raw_lines(conn, pid)
            for no in want:
                if 0 < no <= len(lines):
                    line_of[(pid, no)] = lines[no - 1]
    finally:
        conn.close()
    from nyshporka import htr_store as S

    # Сусіди — лише через пробіл: кома, крапка чи риска між словами — це вже
    # перелік чи межа речення («Іосифъ, Кириловъ» — двоє людей), а не ім'я з
    # по батькові.
    adj: list[list[tuple[str, str]]] = []
    for (_run, _page, no, _w), pid in zip(spots, at, strict=True):
        line = line_of.get((pid, no), "") if pid is not None else ""
        ms = list(S._TOKEN_RE.finditer(line))
        adj.append([(_norm(m.group()), _norm(n.group())) for m, n in itertools.pairwise(ms)
                    if line[m.end():n.start()].isspace()])
    words = sorted({w for ps in adj for pair in ps for w in pair if w})
    as_left = {words[j]: (round(sc), si)
               for j, (sc, si) in _match_names(words, left, thresh, origins[0]).items()}
    as_right = {words[j]: (round(sc), si)
                for j, (sc, si) in _match_names(words, right, thresh, origins[1]).items()}
    out: dict[int, Follow] = {}
    for i, ps in enumerate(adj):
        best: tuple[int, Follow] | None = None
        for a, b in ps:
            la, rb = as_left.get(a), as_right.get(b)
            if la is None or rb is None:
                continue
            got = ((a, la[0], left[la[1]]), (b, rb[0], right[rb[1]]))
            if best is None or la[0] + rb[0] > best[0]:
                best = (la[0] + rb[0], got)
        if best is not None:
            out[i] = best[1]
    return out


# ── регекс по сирому тексту ──────────────────────────────────────────────────
_LIT_RE = re.compile(r"[^\W\d_]{3,}", re.UNICODE)
_VERBOSE_FLAG = re.compile(r"\(\?[a-zA-Z-]*x[a-zA-Z-]*[:)]")


def literals_of(pattern: str) -> list[str] | None:
    """Літерали, без яких рядок регексу не збігається, — по одному на гілку.

    Повертає перелік, де кожна верхньорівнева гілка представлена своїм
    найдовшим літералом (≥ 3 літери), або None, якщо хоч одна гілка такого не
    має: тоді передфільтр не звужує без втрат, і сканується все.

    ⚠ Свідомо груба розкладка. Літерал, за яким іде квантифікатор, вкорочується
    на останню літеру; символ, що стоїть перед `|` у групі, не розбирається.
    Гірше, що може статись, — надто широкий передфільтр; звузити нуль він не
    може, бо береться найдовший літерал гілки, а не всі.
    """
    # 🔴 Прапор «x» (verbose): пробіли й «# коментар» регекс ігнорує, а
    # розкладка брала б слова коментаря як обов'язковий літерал — хибний нуль.
    if _VERBOSE_FLAG.search(pattern):
        return None
    depth = 0
    branches: list[str] = [""]
    # 🔴 Група з альтернативою «(Дол|Дал)» або з квантифікатором «(Долищ)?»
    # не гарантує ЖОДНОЇ своєї літери: перша версія брала «Дол» як обов'язкове
    # і передфільтр відсіював усі «Далищ…» — на корпусі 1 370 рядків замість
    # 24 318 (рецензія 08.09). Тепер уміст такої групи стирається до `\x00`.
    groups: list[tuple[int, bool]] = []      # (позиція початку в гілці, є «|»)
    i = 0
    in_class = False
    while i < len(pattern):
        ch = pattern[i]
        if ch == "\\":
            branches[-1] += "\x00\x00"
            i += 2
            continue
        if in_class:
            if ch == "]":
                in_class = False
                branches[-1] += "\x00"
            i += 1
            continue
        if ch == "[":
            in_class = True
        elif ch == "(":
            branches[-1] += "\x00"
            special = i + 1 < len(pattern) and pattern[i + 1] == "?"
            if special and pattern.startswith("(?:", i):
                i += 2
                groups.append((len(branches[-1]), False))
            elif special and pattern.startswith("(?P<", i):
                j = pattern.find(">", i)
                i = j if j > 0 else i + 3
                groups.append((len(branches[-1]), False))
            else:
                # (?!…), (?<!…), (?=…), (?#…), (?i)… — їхній уміст не є
                # обов'язковим текстом рядка; група стирається при «)».
                groups.append((len(branches[-1]), special))
                if special:
                    i += 1
            depth += 1
        elif ch == ")":
            depth -= 1
            start, alt = groups.pop() if groups else (0, False)
            quant = i + 1 < len(pattern) and pattern[i + 1] in "?*+{"
            if alt or quant:
                branches[-1] = branches[-1][:start]
            branches[-1] += "\x00"
        elif ch == "|" and depth == 0:
            branches.append("")
        elif ch == "|":
            if groups:
                groups[-1] = (groups[-1][0], True)
            branches[-1] += "\x00"
        elif ch in "?*+{":
            # квантифікатор робить попередню літеру необов'язковою
            if branches[-1] and branches[-1][-1] != "\x00":
                branches[-1] = branches[-1][:-1] + "\x00"
            if ch == "{":
                j = pattern.find("}", i)
                i = j if j > 0 else i
        elif ch in ".^$":
            branches[-1] += "\x00"
        else:
            branches[-1] += ch
        i += 1
    out: list[str] = []
    for br in branches:
        lits = _LIT_RE.findall(br)
        if not lits:
            return None
        out.append(max(lits, key=len))
    return out


#: Група з самих літер «(Ков|Кав)» / «(?:ов|ев|)» і клас із самих літер
#: «[оа]», без квантифікатора після, не екрановані.
_ALT_GROUP = re.compile(r"(?<!\\)\((?:\?:)?([^\W\d_]*(?:\|[^\W\d_]*)+)\)(?![?*+{])")
_LETTER_CLASS = re.compile(r"(?<!\\)\[([^\W\d_]{2,})\](?![?*+{])")
#: Стеля варіантів: далі передфільтр із сотні фраз дорожчий за виграш.
VARIANTS_MAX = 32


def _variants(pattern: str) -> list[str]:
    """Регекс → варіанти, у яких малі групи й класи з літер розгорнуто.

    🔴 Лише для ПЕРЕДФІЛЬТРА: кожен збіг регексу проходить рівно одну гілку
    групи без квантифікатора (чи одну літеру класу), тож містить літерал
    принаймні одного варіанта — звуження без втрат. Сам регекс по рядках
    іде як є. Без цього «(Ков|Кав)альчинск» давав передфільтр «альчинск»: на
    корпусі гілки прізвища так читали вдесятеро більше сторінок (замір 21.10.2026).

    ⚠ Розгортаються лише групи без вкладених дужок і без метасимволів; решту
    `literals_of` стирає, як і раніше. Більше `VARIANTS_MAX` — не розгортати.
    """
    out = [pattern]
    while True:
        nxt: list[str] = []
        grew = False
        for p in out:
            m = _ALT_GROUP.search(p) or _LETTER_CLASS.search(p)
            if m is None:
                nxt.append(p)
                continue
            body = m.group(1)
            alts = body.split("|") if m.re is _ALT_GROUP else list(dict.fromkeys(body))
            nxt.extend(p[:m.start()] + a + p[m.end():] for a in alts)
            grew = True
        if not grew:
            return out
        nxt = list(dict.fromkeys(nxt))
        if len(nxt) > VARIANTS_MAX:
            return out
        out = nxt


def _prefilter_phrases(pattern: str) -> list[str] | None:
    """Нормалізовані фрази передфільтра — по одній на варіант гілки, або None.

    Кожен варіант мусить дати фразу ≥ 3 нормалізованих літер, інакше
    передфільтр не звужує без втрат (див. `grep`).
    """
    if _VERBOSE_FLAG.search(pattern):
        return None
    phrases: list[str] = []
    for var in _variants(pattern):
        lits = literals_of(var)
        if not lits:
            return None
        for lit in lits:
            n = _norm(_literal_core(lit))
            if len(n) < 3:
                return None
            phrases.append(n)
    return list(dict.fromkeys(phrases))


#: Скільки нормалізованих літер фрази йде в FTS — див. `_cheap_window`.
PHRASE_WINDOW = 6
#: Частоти трійок за вибіркою стору — одна на процес.
_TRIGRAMS: dict[str, Any] = {}


def _trigram_freq(conn: sqlite3.Connection) -> dict[str, int]:
    """Частота трійок літер у нормалізованих словах — за вибіркою рядків стору.

    Лише для вибору вікна фрази, тож точність не потрібна: «kov» і «nsk»
    трапляються в мільйонах рядків, «stk» і «dol» — у десятки разів рідше, і
    вибірка в кілька тисяч рядків це розрізняє.
    """
    got = _TRIGRAMS.get(str(path()))
    if got is not None:
        return dict(got)
    top = int(conn.execute("select max(id) from pages").fetchone()[0] or 0)
    # 🔴 Вибірка коштує 0,3–0,7 с, а кожен `nysh text grep` — новий процес:
    # пошук по справі за 0,05 с ставав 0,3 с. Частоти мови від нових справ
    # майже не рухаються, тож файл живе, доки стор не виріс удвічі.
    cache = Path(f"{path()}.trigrams.json")
    try:
        saved = json.loads(cache.read_text(encoding="utf-8"))
        if int(saved["top"]) > 0 and top <= 2 * int(saved["top"]):
            _TRIGRAMS[str(path())] = dict(saved["freq"])
            return dict(saved["freq"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    freq: dict[str, int] = {}
    step = max(1, top // 400)
    for pid in range(1, int(top) + 1, step):
        for ln in _raw_lines(conn, pid):
            for tk in _tokens(ln):
                if len(tk) < 3:
                    continue
                n = _norm(tk)
                for i in range(len(n) - 2):
                    freq[n[i:i + 3]] = freq.get(n[i:i + 3], 0) + 1
    _TRIGRAMS[str(path())] = dict(freq)
    if top:
        try:
            from nyshporka.utils.atomic import write_json

            write_json(cache, {"top": top, "freq": freq}, indent=None)
        except OSError:
            pass                    # кеш — зручність: наступний процес порахує знову
    return dict(freq)


def _cheap_window(phrase: str, freq: dict[str, int]) -> str:
    """Найдешевша частина нормалізованої фрази на `PHRASE_WINDOW` літер.

    🔴 FTS5 платить за фразу сумою довжин списків її трійок, а не числом
    збігів: на корпусі п'ять літер — 0,9 с, ті самі сім (з частою трійкою
    «kov», 8 млн рядків) — 6,5 с; у межах однієї справи фраза на десять літер —
    1,6 с при нулі збігів (замір 21.10.2026). Рідкісні трійки водночас і дешеві, і
    вибіркові, тож вікно з найменшою сумою частот звужує майже так само.
    Частина нормалізованої фрази — підрядок нормалізованого рядка, тож
    звуження лишається без втрат.
    """
    if len(phrase) <= PHRASE_WINDOW:
        return phrase
    best, at = -1, 0
    for i in range(len(phrase) - PHRASE_WINDOW + 1):
        w = phrase[i:i + PHRASE_WINDOW]
        cost = sum(freq.get(w[j:j + 3], 0) for j in range(PHRASE_WINDOW - 2))
        if best < 0 or cost < best:
            best, at = cost, i
    return phrase[at:at + PHRASE_WINDOW]


def _prefilter(conn: sqlite3.Connection, pattern: str
               ) -> tuple[list[str], list[str]] | None:
    """(фрази для FTS, цілі фрази) передфільтра, або None.

    Цілі фрази — по одній на варіант розгорнутої групи; у FTS іде найдешевша
    частина кожної (`_cheap_window`). Частоти трійок потрібні лише тоді, коли
    якась фраза довша за вікно.
    """
    full = _prefilter_phrases(pattern)
    if not full:
        return None
    freq = _trigram_freq(conn) if any(len(n) > PHRASE_WINDOW for n in full) else {}
    return list(dict.fromkeys(_cheap_window(n, freq) for n in full)), full


def _line_gate_safe(pattern: str) -> bool:
    """Чи можна відсіяти сторінку одним пошуком по всьому її тексту.

    Збіг у рядку лишається збігом у тексті сторінки (з `re.MULTILINE`), крім
    конструкцій, що бачать за межу рядка інакше: абсолютні якорі (`\\A`,
    `\\Z`), заперечні перевірки (`(?!`, `(?<!` — за межею рядка тепер стоїть
    `\\n`, а не порожнеча), вимкнення прапорів (`(?-`) і атомарні та
    посесивні конструкції (`(?>`, `*+`, `++`, `?+`, `}+`): `x\\s*+$` на сторінці
    з'їдає `\\n` і вже не відкочується до кінця рядка (рецензія 22.10.2026).
    """
    if any(t in pattern for t in ("\\A", "\\Z", "(?!", "(?<!", "(?-", "(?>")):
        return False
    # Посесивний квантифікатор — «+» одразу після квантифікатора, не екранований.
    return not re.search(r"(?<!\\)(?:[*+?]|\})\+", pattern)


_FOLD_GROUP_HEAD = re.compile(r"\(\?(?:P<[^>]*>|P=[^)]*\)|#[^)]*\)|<[=!]|[:=!]|[a-zA-Z-]+[:)])")
_FOLD_QUANT = re.compile(r"[*+?]|\{\d*,?\d*\}")
_FOLD_META = set("\\[](){}|*+?.^$")


def _fold_lit(text: str) -> str:
    """Літерал регексу після тієї самої норми, що й рядок (`normalize_archival`)."""
    from nyshporka.utils.translit import normalize_archival

    # `normalize_archival` стискає й обрізає пробіли, а на межі літерала пробіл
    # у регексі значущий («(а|б) Петров») — тож крайні пробіли переносяться.
    core = text.strip()
    lead = " " if text[:1].isspace() else ""
    tail = " " if len(text) > len(core) and text[-1:].isspace() and core else ""
    if not core:
        return " " if text else ""
    return lead + re.escape(normalize_archival(core)) + tail


def _fold_class(body: str, negated: bool) -> str:
    """Клас `[...]` у нормі: кожен член нормалізується, діапазони розгортаються.

    Член, що став кількома літерами (щ → sc), виходить альтернативою; член, що
    зник (ъ, ь), робить клас необов'язковим. Керівні послідовності (`\\d`) лишаються.
    """
    from nyshporka.utils.translit import normalize_archival

    singles: set[str] = set()
    multis: set[str] = set()
    keep: list[str] = []
    optional = False
    items: list[str] = []
    i = 0
    while i < len(body):
        if body[i] == "\\" and i + 1 < len(body):
            keep.append(body[i:i + 2])
            i += 2
            continue
        if i + 2 < len(body) and body[i + 1] == "-":
            lo, hi = ord(body[i]), ord(body[i + 2])
            if hi < lo or hi - lo > 1024:
                raise ValueError(f"діапазон [{body[i]}-{body[i + 2]}] не розгортається для --fold")
            items.extend(chr(c) for c in range(lo, hi + 1))
            i += 3
            continue
        items.append(body[i])
        i += 1
    for ch in items:
        n = normalize_archival(ch)
        if not n:
            optional = True
        elif len(n) == 1:
            singles.add(n)
        else:
            multis.add(n)
    cls = "".join(re.escape(c) for c in sorted(singles)) + "".join(keep)
    if negated:
        # «Не sc» класом не виразити: багатолітерний член у запереченому класі випадає.
        return f"[^{cls}]" if cls else "."
    parts = [f"[{cls}]"] if cls else []
    parts.extend(re.escape(m) for m in sorted(multis))
    if not parts:
        return ""
    if optional:
        # Порожня гілка, а не «?» ззовні: далі може стояти власний квантифікатор.
        return "(?:" + "|".join(parts) + "|)"
    return parts[0] if len(parts) == 1 else "(?:" + "|".join(parts) + ")"


def fold_pattern(pattern: str) -> str:
    """Регекс, переписаний під НОРМАЛІЗОВАНИЙ рядок (той, за яким ходить індекс).

    Нормалізуються лише літерали й члени класів; метасимволи (групи, `|`,
    квантифікатори, `\\d`, `\\b`, прив'язки) лишаються. Літерал перед
    квантифікатором нормалізується окремо від решти, а його образ береться в
    `(?:…)`, бо норма може змінити довжину («ъ» зникає, «щ» стає «sc»): інакше
    `?` чи `+` прилипли б до однієї літери з кількох. Довжина впливає лише на
    пошук, вивід бере сирі рядки.

    ⚠ `\\xNN`/`\\uNNNN` не розбираються (лишаються як є); `ValueError` — на
    діапазоні, який не розгорнути, і на незакритому класі.
    """
    out: list[str] = []
    lit: list[str] = []

    def flush(quantified: bool = False) -> None:
        if not lit:
            return
        text = "".join(lit)
        lit.clear()
        if quantified:
            out.append(_fold_lit(text[:-1]))
            out.append("(?:" + _fold_lit(text[-1]) + ")")
        else:
            out.append(_fold_lit(text))

    i = 0
    n = len(pattern)
    while i < n:
        ch = pattern[i]
        if ch == "\\":
            flush()
            nxt = pattern[i + 1:i + 2]
            width = {"x": 4, "u": 6, "U": 10}.get(nxt, 2) if nxt.isalnum() and nxt.isascii() else 2
            out.append(pattern[i:i + width])
            i += width
            continue
        if ch == "[":
            flush()
            j = i + 1
            neg = pattern[j:j + 1] == "^"
            if neg:
                j += 1
            k = j + 1 if j < n and pattern[j] == "]" else j
            while k < n and pattern[k] != "]":
                k += 2 if pattern[k] == "\\" else 1
            if k >= n:
                raise ValueError("клас «[» не закрито")
            out.append(_fold_class(pattern[j:k], neg))
            i = k + 1
            continue
        if ch == "(":
            flush()
            m = _FOLD_GROUP_HEAD.match(pattern, i)
            head = m.group(0) if m else "("
            out.append(head)
            i += len(head)
            continue
        if ch in _FOLD_META:
            q = _FOLD_QUANT.match(pattern, i)
            if q:
                flush(quantified=True)
                out.append(q.group(0))
                i = q.end()
                continue
            flush()
            out.append(ch)
            i += 1
            continue
        lit.append(ch)
        i += 1
    flush()
    return "".join(out)


#: Позиція у видачі `grep`: (номер сторінки в сторі, індекс рядка з нуля).
#: Збіги йдуть за зростанням позиції — той самий запит на тому самому сторі дає
#: той самий порядок, і на цьому стоять гортання (`offset`) і курсор.
GrepPos = tuple[int, int]
#: Індекс рядка «сторінку пройдено до кінця» — більший за будь-який справжній.
PAGE_END = MAX_LINES + 1

_CURSOR = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def encode_cursor(pos: GrepPos, skip: int = 0) -> str:
    """Курсор видачі: продовжити ПІСЛЯ `pos`, пропустивши ще `skip` збігів.

    Для споживача непрозорий: береться з `next_cursor` і віддається назад як є.
    Прив'язаний до стану стору — після `text index` позиції ті самі для старих
    прогонів, але нові сторінки можуть стати й до, і після курсора.
    """
    return f"{pos[0]}.{pos[1]}.{skip}"


def decode_cursor(text: str) -> tuple[GrepPos, int]:
    m = _CURSOR.match(text.strip())
    if not m:
        raise ValueError(f"курсор «{text}» не розбирається — беріть його з `next_cursor` відповіді")
    return (int(m.group(1)), int(m.group(2))), int(m.group(3))


@dataclass
class _GrepPart:
    """Що дала одна пачка сторінок — у порядку видачі."""

    #: перші `keep` збігів пачки (з `pid` і `run_id`, ще без імені прогону)
    hits: list[dict[str, Any]]
    #: збігів пачки до точки зупинки
    count: int
    #: прочесані сторінки області за зростанням
    pages: list[int]
    #: прогін → перша його прочесана сторінка
    runs: dict[int, int]
    #: усе до цієї позиції включно прочесано
    passed: GrepPos | None
    #: стала на `stop_at` збігів
    capped: bool = False
    #: обрив: Ctrl+C у процесі або сигнал зупинки воркерові
    interrupted: bool = False


def _empty_part() -> _GrepPart:
    return _GrepPart([], 0, [], {}, None)


#: Як часто пачка дивиться на сигнал зупинки (сторінок).
GREP_HALT_EVERY = 200


def _grep_part(conn: sqlite3.Connection, rx: re.Pattern[str], gate: re.Pattern[str] | None,
               pids: list[int], run_set: set[int], after: GrepPos | None, keep: int,
               stop_at: int | None, context: int, fold: bool,
               halt: Callable[[], bool] | None = None) -> _GrepPart:
    """Регекс по сторінках `pids` (за зростанням) — до `stop_at` збігів або до кінця.

    `after`: на сторінці курсора рядки до нього включно пропускаються (сторінки
    перед ним до пачки не потрапляють). Ctrl+C посеред пачки не губить
    знайденого: пачка повертається з `interrupted`, а все, що в ній є, — чесний
    префікс видачі.
    """
    from nyshporka.utils.translit import normalize_archival

    part = _empty_part()
    try:
        for k, (pid, rid_, page, blob) in enumerate(_page_rows(conn, pids, run_set)):
            if halt is not None and k % GREP_HALT_EVERY == 0 and halt():
                part.interrupted = True
                return part
            part.pages.append(pid)
            part.runs.setdefault(rid_, pid)
            if blob is not None:
                text = zlib.decompress(blob).decode("utf-8")
                if gate is None or gate.search(text):
                    raw = text.split("\n")
                    lo = after[1] if after is not None and pid == after[0] else -1
                    for i, ln in enumerate(raw):
                        if i <= lo or not rx.search(normalize_archival(ln) if fold else ln):
                            continue
                        part.count += 1
                        if len(part.hits) < keep:
                            h: dict[str, Any] = {"run_id": rid_, "pid": pid, "page": page,
                                                 "line_no": i + 1, "line_index": i, "line": ln}
                            if context:
                                h["before"] = raw[max(0, i - context):i]
                                h["after"] = raw[i + 1:i + 1 + context]
                            part.hits.append(h)
                        if stop_at is not None and part.count >= stop_at:
                            part.passed = (pid, i)
                            part.capped = True
                            return part
            part.passed = (pid, PAGE_END)
    except KeyboardInterrupt:
        part.interrupted = True
        return part
    if pids:
        # Сторінки поза областю (`run_set`) теж пройдено — до останньої пачки.
        part.passed = (pids[-1], PAGE_END)
    return part


class _GrepAcc:
    """Складання пачок у видачу — строго в порядку позицій.

    `skip` збігів пропускається, далі `limit` іде у видачу, а ще один — проба:
    знайдено його — `more` правдиве без повного обходу. `stop_total` None —
    рахувати до кінця області (`count_all`).
    """

    def __init__(self, skip: int, limit: int, count_all: bool,
                 emit: Callable[[dict[str, Any]], None]) -> None:
        self.skip, self.limit = skip, limit
        self.keep_total = skip + limit + 1
        self.stop_total: int | None = None if count_all else self.keep_total
        self.emit = emit
        self.seen = 0
        self.out = 0
        self.pages = 0
        self.runs: dict[int, int] = {}
        self.passed: GrepPos | None = None
        self.last_seen: GrepPos | None = None
        self.last_out: GrepPos | None = None
        self.capped = False
        self.interrupted = False

    @property
    def done(self) -> bool:
        return self.capped or self.interrupted

    def keep_left(self) -> int:
        return max(0, self.keep_total - self.seen)

    def stop_left(self) -> int | None:
        return None if self.stop_total is None else max(1, self.stop_total - self.seen)

    def absorb(self, part: _GrepPart) -> None:
        base = self.seen
        count, pages, runs, passed = part.count, part.pages, part.runs, part.passed
        capped = part.capped
        if self.stop_total is not None and base + count >= self.stop_total:
            # Пачка воркера могла піти далі за точку зупинки видачі (свій
            # `stop_at` вона брала на момент подачі) — зрізається до неї.
            n_in = self.stop_total - base
            h = part.hits[n_in - 1]
            pos = (int(h["pid"]), int(h["line_index"]))
            count, passed, capped = n_in, pos, True
            pages = pages[:bisect_right(pages, pos[0])]
            runs = {r: p for r, p in runs.items() if p <= pos[0]}
        for j, h in enumerate(part.hits[:count]):
            idx = base + j
            at = (int(h["pid"]), int(h["line_index"]))
            self.last_seen = at
            if self.skip <= idx < self.skip + self.limit:
                self.last_out = at
                self.out += 1
                self.emit(h)
        self.seen += count
        self.pages += len(pages)
        for r, p in runs.items():
            self.runs.setdefault(r, p)
        if passed is not None and (self.passed is None or passed > self.passed):
            self.passed = passed
        self.capped = self.capped or capped
        self.interrupted = self.interrupted or part.interrupted

    def resume(self, after: GrepPos | None) -> str:
        """Курсор продовження: після останнього виданого, а коли видачу не
        дозаповнено (обрив) — після прочесаного, з рештою пропуску."""
        if self.out >= self.limit and self.last_out is not None:
            return encode_cursor(self.last_out)
        marks = [p for p in (self.passed, self.last_seen, after) if p is not None]
        pos = max(marks) if marks else (0, PAGE_END)
        return encode_cursor(pos, max(0, self.skip - self.seen))


def _grep_fts_pids(conn: sqlite3.Connection, expr: str, run_ids: list[int],
                   start_pid: int) -> Generator[int, None, None]:
    """Сторінки-кандидати передфільтра за зростанням — потоком, а не переліком.

    🔴 Потік, бо FTS віддає рядки в порядку rowid: широкий літерал («ivan» — 7,9
    млн рядків) матеріалізувався 18 с, а перша тисяча рядків приходить за 17 мс
    (замір 21.11.2026). Видача з ліміту бере лише стільки, скільки треба.
    """
    last = -1
    for (rid,) in _fts_rows(conn, expr, run_ids, start=start_pid << LINE_BITS):
        p = int(rid) >> LINE_BITS
        if p != last:
            last = p
            yield p


def _scope_pids(conn: sqlite3.Connection, run_ids: list[int]) -> list[int]:
    """Номери всіх сторінок області за зростанням."""
    if len(set(run_ids)) >= _runs_total(conn):
        return [int(p) for (p,) in conn.execute("select id from pages order by id")]
    out: list[int] = []
    for rid in run_ids:
        out.extend(int(p) for (p,) in conn.execute("select id from pages where run_id=?", (rid,)))
    return sorted(set(out))


def _grep_scope_pids(conn: sqlite3.Connection, run_ids: list[int],
                     start_pid: int) -> Generator[int, None, None]:
    """Усі сторінки області від `start_pid` за зростанням — для регексу без літерала."""
    if not run_ids:
        return
    if len(set(run_ids)) >= _runs_total(conn):
        for (p,) in conn.execute("select id from pages where id >= ? order by id", (start_pid,)):
            yield int(p)
        return
    for p in _scope_pids(conn, run_ids):
        if p >= start_pid:
            yield p


def grep(pattern: str, runs: list[str], *, ignore_case: bool = True,
         limit: int = 200, context: int = 0, fold: bool = False,
         offset: int = 0, cursor: str = "", count_all: bool = True,
         on_hit: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
    """Регекс по сирому тексту прогонів — те, що робив `rg --no-ignore`, але
    без обходу дерева й без сліпоти `.gitignore`.

    Літерали регексу звужують корпус через FTS (нормалізовані, як фрази), далі
    сам регекс іде по сирих рядках лише тих сторінок. Регекс без літерала ≥ 3
    літер сканує всі рядки області, і відповідь про це каже.

    `fold=True`: регекс (`fold_pattern`) іде по НОРМАЛІЗОВАНОМУ рядку, тією самою
    нормою, що й індекс («Тимофей Петров» знаходить «Тимоѳей Петровъ»); у хітах
    лишається сирий рядок. Норма знімає регістр, тож `fold` завжди нечутливий до
    регістру.

    Гортання. Збіги впорядковані за (сторінка в сторі, рядок). `offset` —
    пропустити стільки збігів від початку (або від `cursor`); `cursor` — з
    `next_cursor` попередньої відповіді: обхід починається одразу з його
    позиції (діапазон rowid у FTS, `id >=` у повному обході), тож далека
    сторінка не коштує переобходу початку.

    `count_all=False` — рання зупинка: обхід спиняється, щойно знайдено
    `offset + limit + 1` збігів (останній — проба для `more`). Тоді `total`
    None (повного числа ніхто не рахував), `total_at_least` — нижня межа,
    `stopped_early`, `next_offset`, `next_cursor`. `count_all=True` (типово, для
    внутрішніх викликачів) — обхід до кінця й точний `total`, як доти.

    Ctrl+C посеред обходу — не виняток, а відповідь: знайдене до обриву,
    `interrupted`, курсор продовження. `on_hit` — кожен виданий збіг одразу
    (потоковий запис у файл); тоді `hits` у відповіді порожній.
    """
    flags = re.IGNORECASE if (ignore_case or fold) else 0
    pattern_run = pattern
    try:
        rx = re.compile(pattern, flags)
        if fold:
            pattern_run = fold_pattern(pattern)
            rx = re.compile(pattern_run, flags)
    except re.error as exc:
        return {"hits": [], "error": f"регекс не розбирається: {exc}"}
    except ValueError as exc:
        return {"hits": [], "error": f"--fold: {exc}"}
    try:
        after, skip0 = decode_cursor(cursor) if cursor else (None, 0)
    except ValueError as exc:
        return {"hits": [], "error": str(exc)}
    # Відсів сторінки одним пошуком по її тексту — див. `_line_gate_safe`. У
    # нормі сирий текст сторінки для відсіву не годиться.
    gate = (re.compile(pattern, flags | re.MULTILINE)
            if not fold and _line_gate_safe(pattern) else None)
    # 🔴 Штампи прогонів — один раз на запит. Доти їх брали двічі (свіжість
    # мети й відбір свіжих прогонів): на корпусі 41 тис. прогонів це 2×4,5 с
    # `stat` перед кожним `text grep` (замір 21.11.2026). Між двома читаннями
    # тексти не змінюються: `restamp_meta_only` пише лише в стор.
    fresh = stamps_for(runs)
    # Прогони з переписаною лише метою — свіжими, перш ніж рахувати область.
    with contextlib.suppress(sqlite3.Error, OSError):
        restamp_meta_only(runs, stamps=fresh)
    collected: list[dict[str, Any]] = []
    conn = connect(readonly=True)
    try:
        ids = _run_ids(conn, runs, fresh_only=True, stamps=fresh)
        if not ids:
            # 🔴 Жодного свіжого прогону в області — шукати нема де. Доти порожній
            # перелік доходив до FTS як «без обмеження» (`_fts_rows`: [] = увесь
            # стор), і регекс по справі, яку ще не внесли в стор, прочісував
            # УВЕСЬ корпус, а на нулі — ще й удруге (`literal_pages`), щоб
            # зрештою відкинути все чуже. Відповідь та сама — нуль у нуль
            # сторінок, і `unindexed` каже, чому.
            return {"hits": [], "total": 0, "runs": 0, "runs_asked": len(runs),
                    "unindexed": len(runs), "pages": 0, "pages_scanned": 0,
                    "prefiltered": False, "literals": literals_of(pattern) or [],
                    "literal_pages": None, "offset": offset, "cursor": cursor,
                    "returned": 0, "total_at_least": 0, "more": False,
                    "next_offset": None, "next_cursor": None, "stopped_early": False,
                    "interrupted": False, "runs_scanned": 0, "stopped_at": None}
        by_id = {v: k for k, v in ids.items()}
        run_list = list(ids.values())
        run_set = set(run_list)

        def emit(h: dict[str, Any]) -> None:
            h = dict(h)
            h.pop("pid", None)
            got = {"name": by_id[h.pop("run_id")], **h}
            if on_hit is not None:
                on_hit(got)
            else:
                collected.append(got)

        lits = literals_of(pattern)
        # 🔴 Кожна гілка (і кожен варіант розгорнутої групи) мусить дати фразу.
        # «ськ» після нормалізації — «sk», дві літери; доти така гілка мовчки
        # випадала з OR, а порожній вираз давав нуль сторінок із позначкою
        # «звужено» (рецензія 08.09).
        chosen = _prefilter(conn, pattern) if lits else None
        phrases = chosen[1] if chosen else None
        start_pid = after[0] if after is not None else 0
        source: Generator[int, None, None]
        if chosen:
            expr = " OR ".join(f'"{n}"' for n in chosen[0])
            source = _grep_fts_pids(conn, expr, run_list, start_pid)
        else:
            source = _grep_scope_pids(conn, run_list, start_pid)
        prefiltered = bool(chosen)
        acc = _GrepAcc(offset + skip0, limit, count_all, emit)
        try:
            _grep_drive(conn, source, pattern_run, flags, fold, rx, gate, run_set, after,
                        context, acc)
        finally:
            # Рання зупинка лишає потік кандидатів недочитаним — закрити його
            # ДО з'єднання, а не віддати збирачеві сміття з мертвим курсором.
            source.close()
        complete = not acc.done
        whole = complete and after is None
        total = acc.seen if whole else None
        # Без передфільтра знаменник повного обходу — прочесане, як доти.
        n_pages = _pages_of_runs(conn, run_list) if prefiltered or not whole else acc.pages
        literal_pages: int | None = None
        if prefiltered and whole and not total:
            # Нуль регексу: скільки сторінок мають ЦІЛИЙ літерал у нормі (а не
            # лише вікно передфільтра) — це й каже «орфографія, а не слово».
            full = " OR ".join(f'"{n}"' for n in phrases or [])
            literal_pages = len(_pages_for(
                conn, {rid >> LINE_BITS for (rid,) in _fts_rows(conn, full, run_list)},
                run_set))
        more = acc.done or acc.seen > acc.skip + acc.limit
        stopped_at: dict[str, Any] | None = None
        if acc.done and acc.passed is not None:
            row = conn.execute("select run_id, page from pages where id=?",
                               (acc.passed[0],)).fetchone()
            if row is not None:
                stopped_at = {"name": by_id.get(int(row[0]), ""), "page": str(row[1]),
                              "line_no": (acc.passed[1] + 1
                                          if acc.passed[1] < PAGE_END else None)}
        return {"hits": collected, "total": total, "runs": len(ids),
                "runs_asked": len(runs), "unindexed": len(runs) - len(ids),
                "pages": n_pages, "pages_scanned": acc.pages,
                "prefiltered": prefiltered, "literals": lits or [],
                # Скільки сторінок мали літерал У НОРМІ: нуль регексу при
                # непорожньому передфільтрі означає орфографію («ь»/«ъ»), а
                # не відсутність слова — і про це треба сказати.
                # ⚠ Рахується лише на нулі: з хітами його ніхто не читає, а
                # повна фраза в FTS — найдорожча частина `grep`.
                "literal_pages": literal_pages,
                # ── гортання й чесність неповної відповіді ──
                "offset": offset, "cursor": cursor, "returned": acc.out,
                "total_at_least": acc.seen,
                "more": more,
                "next_offset": offset + acc.out if more else None,
                "next_cursor": acc.resume(after) if more else None,
                "stopped_early": acc.done, "interrupted": acc.interrupted,
                "runs_scanned": len(acc.runs), "stopped_at": stopped_at}
    finally:
        conn.close()


#: Від скількох сторінок-кандидатів `grep` іде процесами (старт процесу — секунди).
GREP_PARALLEL_PAGES = 30_000
#: Скільки перших сторінок великої області прочісується в самому процесі,
#: перш ніж піднімати воркери: видача з ліміту майже завжди набирається тут.
GREP_SEQ_PAGES = 2_000
#: Сторінок на одну пачку процесу.
GREP_CHUNK_PAGES = 20_000
#: Пам'ять процесу `grep`, ГБ: сторінки йдуть потоком, у пам'яті — лише хіти пачки.
GREP_WORKER_GB = 0.3


def _grep_drive(conn: sqlite3.Connection, source: Iterator[int], pattern: str, flags: int,
                fold: bool, rx: re.Pattern[str], gate: re.Pattern[str] | None,
                run_set: set[int], after: GrepPos | None, context: int,
                acc: _GrepAcc) -> None:
    """Обхід: мала область — у процесі; велика — спершу її початок у процесі,
    далі процесами, якщо видачу ще не набрано."""
    it = iter(source)
    try:
        head = list(itertools.islice(it, GREP_PARALLEL_PAGES))
        peek = next(it, None)
    except KeyboardInterrupt:
        acc.interrupted = True
        return
    if peek is None:
        _grep_local(conn, rx, gate, head, run_set, after, context, fold, acc)
        return
    if acc.stop_total is not None:
        # Видача з ліміту майже завжди набирається на початку — без старту пулу.
        # Повний лік (`count_all`) пройде все однаково: воркери одразу, як доти,
        # бо послідовний початок лише відклав би їх (Коваль по корпусу: +6 с).
        first, head = head[:GREP_SEQ_PAGES], head[GREP_SEQ_PAGES:]
        _grep_local(conn, rx, gate, first, run_set, after, context, fold, acc)
        if acc.done:
            return
    _grep_parallel(conn, pattern, flags, fold, rx, gate, itertools.chain(head, [peek], it),
                   run_set, after, context, acc)


def _grep_local(conn: sqlite3.Connection, rx: re.Pattern[str], gate: re.Pattern[str] | None,
                pids: list[int], run_set: set[int], after: GrepPos | None, context: int,
                fold: bool, acc: _GrepAcc) -> None:
    """Сторінки в самому процесі — відрізками по `GREP_SEQ_PAGES`.

    🔴 Відрізками, а не однією пачкою: збіг іде у видачу (і в файл `--do`) лише
    тоді, коли пачку складено, а пачка в 30 тис. сторінок під `--fold` — це
    хвилина. Убитий за цю хвилину процес не лишив би у файлі нічого.
    """
    step = max(1, GREP_SEQ_PAGES)
    for i in range(0, len(pids), step):
        acc.absorb(_grep_part(conn, rx, gate, pids[i:i + step], run_set, after,
                              acc.keep_left(), acc.stop_left(), context, fold))
        if acc.done:
            return


def _chunked(it: Iterator[int], n: int) -> Iterator[list[int]]:
    while True:
        ch = list(itertools.islice(it, n))
        if not ch:
            return
        yield ch


#: Сигнал зупинки у воркері `grep` (з `_grep_init`).
_GREP_HALT: Any = None


def _grep_init(ws: Any, halt: Any) -> None:
    """Воркер `grep`: простір того, хто кликав, і сигнал зупинки.

    Ctrl+C на Windows отримує вся консоль, воркери теж; тут він ігнорується —
    зупиняє їх головний процес (`halt`), і знайдене складає він же.
    """
    import signal

    global _GREP_HALT
    _block_init(ws)
    _GREP_HALT = halt
    for name in ("SIGINT", "SIGBREAK"):
        sig = getattr(signal, name, None)
        if sig is not None:
            with contextlib.suppress(ValueError, OSError):
                signal.signal(sig, signal.SIG_IGN)


def _grep_job(pattern: str, flags: int, pids: list[int], run_set: set[int],
              after: GrepPos | None, keep: int, stop_at: int | None, context: int,
              fold: bool = False) -> _GrepPart:
    """`pattern` при `fold` — уже складений `fold_pattern`."""
    halt = _GREP_HALT
    if halt is not None and halt.is_set():
        part = _empty_part()
        part.interrupted = True
        return part
    rx = re.compile(pattern, flags)
    gate = (re.compile(pattern, flags | re.MULTILINE)
            if not fold and _line_gate_safe(pattern) else None)
    conn = connect(readonly=True)
    try:
        return _grep_part(conn, rx, gate, pids, run_set, after, keep, stop_at, context, fold,
                          halt=halt.is_set if halt is not None else None)
    finally:
        conn.close()


def _grep_parallel(conn: sqlite3.Connection, pattern: str, flags: int, fold: bool,
                   rx: re.Pattern[str], gate: re.Pattern[str] | None, pids: Iterator[int],
                   run_set: set[int], after: GrepPos | None, context: int,
                   acc: _GrepAcc) -> None:
    """Той самий прохід пачками в процесах — від заліза (`sweep_workers`).

    🔴 Пачки — відрізки сторінок за зростанням номера, і складаються вони в
    тому ж порядку, тож видача та сама, що в одному процесі. У польоті —
    вікно на кілька пачок більше за воркерів, а не вся область: набралась
    видача — решта не подається, воркери отримують сигнал зупинки й виходять
    за ≤ `GREP_HALT_EVERY` сторінок; пул закривається до повернення.
    """
    from concurrent.futures import TimeoutError as FutureTimeout

    chunks = _chunked(pids, GREP_CHUNK_PAGES)
    hw = sweep_workers(1 << 20, worker_gb=GREP_WORKER_GB)
    window = hw + 2
    ready: collections.deque[list[int]] = collections.deque()
    try:
        for first in chunks:
            ready.append(first)
            if len(ready) >= window:
                break
    except KeyboardInterrupt:
        acc.interrupted = True
        return
    workers = min(hw, len(ready))

    def pull() -> list[int] | None:
        if ready:
            return ready.popleft()
        return next(chunks, None)

    if workers <= 1:
        try:
            while not acc.done:
                ch = pull()
                if ch is None:
                    return
                _grep_local(conn, rx, gate, ch, run_set, after, context, fold, acc)
        except KeyboardInterrupt:
            acc.interrupted = True
        return
    import multiprocessing as mp
    from concurrent.futures import ProcessPoolExecutor

    from nyshporka.core.workspace import workspace

    ctx = mp.get_context("spawn")
    halt = ctx.Event()
    ex = ProcessPoolExecutor(max_workers=workers, mp_context=ctx,
                             initializer=_grep_init, initargs=(workspace(), halt))
    futs: collections.deque[Any] = collections.deque()
    try:
        while True:
            while len(futs) < window:
                ch = pull()
                if ch is None:
                    break
                futs.append(ex.submit(_grep_job, pattern, flags, ch, run_set, after,
                                      acc.keep_left(), acc.stop_left(), context, fold))
            if not futs:
                return
            fut = futs.popleft()
            # Очікування з тайм-аутом: на Windows безстрокове чекання не
            # пропускає Ctrl+C до кінця пачки.
            while True:
                try:
                    part = fut.result(timeout=0.5)
                    break
                except FutureTimeout:
                    continue
            acc.absorb(part)
            if acc.done:
                return
    except KeyboardInterrupt:
        acc.interrupted = True
    finally:
        halt.set()
        for f in futs:
            f.cancel()
        ex.shutdown(wait=True, cancel_futures=True)


def runs_named(conn: sqlite3.Connection) -> list[str]:
    return [r[0] for r in conn.execute("select run from runs order by run")]

