"""🗂 Схема паків каталогу — довідкових даних, які їдуть у комплекті.

Пак — це **незмінний файл SQLite з одним зрізом одного джерела**: газетир ЦДІАК,
опис одного фонду, поаркушевий покажчик плівок. Не одна база на все і не вічний
файл, який дописують.

🔴 **Чому пак на фонд, а не одна `opys.sqlite`.** Зріз кожного фонду має свою
дату: ф.315 зібраний у березні і ф.230 зібраний учора — це два різні твердження
про світ. В одному файлі спільна дата зрізу була б брехнею для одного з них, а
дата зрізу тут не декорація: саме нею вимірюється, чого відповідь не покриває.
Плюс покриття мусить бути видним пофондово — «вашого ф.196 тут немає» це
відповідь, а порожній список ні.

🔴 **`on_disk` у пак не їде ніколи.** У зведеному TSV реєстру опису є колонка
«на диску» — але вона описує диск дослідника на момент злиття. Правило жорстке:

    пак несе лише те, що існує в архіві;
    що лежить на диску, каже бібліотека (`fonds.registry.live_on_disk`).

Інакше кожен користувач отримав би чужий стан диска як факт про архів, а
позначка «реєстр розходиться з бібліотекою» перестала б щось означати.

## FTS5 — за формою запиту, а не за таблицею

| таблиця | токенізатор | чому |
|---|---|---|
| `places` | `trigram` | назва села коротка, а питають її трьома способами: префікс («Мяст»), інфікс («ястків») і фаззі. Триграма покриває всі три Й прискорює `LIKE '%…%'` — тобто рівно те, що зараз робиться повним сканом 4566 рядків |
| `alfavitka` | `trigram` | прізвище набирають цілком, але воно скалічене OCR |
| `opys.cases` | `unicode61` + `prefix` | заголовок справи набирають словами. Триграма роздула б індекс у 3-5 разів від тексту заради можливості, якою не користуються |
| `geog.cases` | **немає** | вільного тексту в рядку немає: `doc_type` — закритий словник, `parish` дублює назву з `places`. FTS по 348 408 рядках коштувала б мегабайти й не відповідала б на жодне питання |

🔑 **Колонка `translit`** рахується на збірці пака: `normalize_for_matching`
української назви плюс російської. Саме вона робить `Miastkowka` → `miastkovka`
знаходженим через `MATCH`, а не повним сканом із `rapidfuzz`.
"""
from __future__ import annotations

import re
import sqlite3

#: Версія схеми паків. Читач звіряє її й відмовляється працювати з чужою:
#: мовчазна робота на незнайомій схемі дала б неповні відповіді, а не помилку.
SCHEMA_VERSION = 1

#: Країна → поле реєстру, довжина цифрового коду, поле підпису.
#: Ці поселення доступні лише за вибором людини. Нові паки пишуть name_local,
#: name_pl уже існує в старих паках і лишається сумісним з ними.
REIESTRY = {"PL": ("simc", 7, "name_pl"), "SK": ("obec", 6, "name_local")}
MISTSEVI_NAZVY = {kod: pole for kod, (_, _, pole) in REIESTRY.items()}
PREFIKSY = {kod: f"p:{kod.lower()}-{pole}-" for kod, (pole, _, _) in REIESTRY.items()}

# Один перелік для побудови пака, картки клієнта і воріт сервера.
KLIUCH_MISTSIA = re.compile("|".join([
    r"Q[0-9]{1,39}", r"r:[a-z0-9-]{3,38}",
    *(rf"{prefiks}[0-9]{{{REIESTRY[kod][1]}}}" for kod, prefiks in PREFIKSY.items()),
]))

#: Сторінка 8 КБ: рядки тут короткі й численні, і на 4 КБ база помітно більша.
_PRAGMA = "PRAGMA page_size=8192;"

#: Спільне для кожного пака — тут живе «нуль мусить щось означати».
_COMMON = """
CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE coverage_scope (
    dim   TEXT NOT NULL,   -- 'opys' | 'section' | 'fond' | 'region'
    value TEXT NOT NULL,
    n     INTEGER,         -- скільки маємо
    denom INTEGER,         -- скільки має бути (NULL = невідомо, і це чесно)
    note  TEXT
);
"""

GEOG = _PRAGMA + _COMMON + """
CREATE TABLE places (
    card TEXT PRIMARY KEY, section TEXT, institution TEXT,
    village_uk TEXT, village_ru TEXT,
    hist_place TEXT, uezd_gub TEXT, modern_place TEXT, church TEXT,
    eparchy TEXT, parishes TEXT, note TEXT,
    norm_uk TEXT, norm_ru TEXT,
    translit TEXT,
    n_cases INTEGER DEFAULT 0
);
CREATE INDEX ix_places_uk  ON places(norm_uk);
CREATE INDEX ix_places_ru  ON places(norm_ru);
CREATE INDEX ix_places_tr  ON places(translit);
CREATE INDEX ix_places_sec ON places(section);

-- 🔴 Словники, а не повторювані рядки. `doc_type` має близько двох десятків
-- значень на 348 408 рядків, `parish` дублює назви з `places`; у сирому вигляді
-- вони й давали більшу частину 62 МБ. Саме ця економія й оплачує FTS.
CREATE TABLE doc_types (id INTEGER PRIMARY KEY, name TEXT UNIQUE);
CREATE TABLE parishes  (id INTEGER PRIMARY KEY, name TEXT UNIQUE);

CREATE TABLE cases (
    card TEXT NOT NULL, fond TEXT, opys TEXT,
    spr TEXT, spr_int INTEGER,
    year_from INTEGER, year_to INTEGER,
    doc_type_id INTEGER, parish_id INTEGER
);
CREATE INDEX ix_cases_card ON cases(card);
CREATE INDEX ix_cases_fond ON cases(fond, opys, spr_int);

-- 🔴 FTS тут немає, і це рішення за виміром, а не за замовчуванням.
--
-- План передбачав `places_fts` (триграма) для двох задач, і жодна не вийшла:
--   • **конфузери** — двоступеневий відбір розійшовся зі старим результатом на
--     2362 картках із 4566, у 1348 конфузерів було втрачено: `fuzz.ratio`
--     набирає 78 і на розсіяних збігах, без спільного тризнакового шматка;
--   • **латинський пошук** — `LIMIT` без ранжування обрізав кандидатів
--     довільно, і `Miastkowka` віддавала нуль при збігу 94.7 з «Мястковка».
--
-- Причина спільна: **таблиця замала**. 4566 рядків повний скан із `rapidfuzz`
-- проходить за десятки мілісекунд — стільки ж, скільки коштував би FTS-шлях,
-- але без ризику тихо вкоротити відповідь. Індекс важив 2-3 МБ у кожного
-- користувача й не заробляв нічого.
--
-- ⚠ Підстава повернеться, якщо газетир виросте на порядок. Це «прибрано за
-- відсутністю користі», а не «визнано непридатним назавжди».
"""

CHURCHES = _PRAGMA + _COMMON + """
-- ⛪ Церкви Речі Посполитої близько 1772 р. за базою Б. Шади (Кольбук 1998 +
-- Radwan «Socjografia» 1782). Одна церква — один рядок; `ob_id` — ключ самої
-- бази, ним посилаються дослідницькі нотатки, тож він і тут первинний.
--
-- 🔴 Координати їдуть як є, але вони — прив'язка укладача бази, не джерела:
-- у Кольбука й Radwan'а точок немає взагалі. Для записів лише з Socjografia
-- місце буває поставлене за співзвучним сучасним селом (Jezierna Балтського
-- деканату лягла на Перельоти, які в XVIII ст. були турецьким берегом).
-- Тому читач мусить бачити `source` поруч із точкою, а не лише точку.
CREATE TABLE churches (
    ob_id       INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,   -- pl_name, як у базі
    name_v      TEXT,            -- варіанти назви (за Socjografia), через кому
    place_type  TEXT,            -- wieś | miasto
    confession  TEXT,            -- uniate | orthodox | latin
    role        TEXT,            -- main | auxiliary
    parish_of   TEXT,            -- для допоміжної: чия це парафія
    title       TEXT,            -- код присвяти як у базі (OpNMP, Michał A …)
    title_uk    TEXT,            -- присвята українською; невідомий код — як є
    material    TEXT,            -- dr | mr | dr-mr
    patronage   TEXT,            -- s | k | d | mk …
    monastery   TEXT,            -- Bazylianie | Bazylianki | ''
    voivodeship TEXT,            -- код воєводства (brac, kij, pod, rus, woł …)
    deanery     TEXT, adeaconry TEXT, diocese TEXT,
    source      TEXT,            -- сторінка Кольбука / Socjografia
    lat REAL, lng REAL,
    norm        TEXT,            -- normalize_for_matching(name)
    norm_alt    TEXT,            -- та сама назва з -ów- → -iw- (Rakówka ↔ Раківка)
    norm_v      TEXT             -- варіанти за Socjografia (+ їх чергування), через « | »
);
CREATE INDEX ix_ch_norm  ON churches(norm);
CREATE INDEX ix_ch_alt   ON churches(norm_alt);
CREATE INDEX ix_ch_dean  ON churches(deanery);
CREATE INDEX ix_ch_voiv  ON churches(voivodeship);
CREATE INDEX ix_ch_geo   ON churches(lat, lng);
"""

MAPS = _PRAGMA + _COMMON + """
-- 🗺 Газетири старих рукописних карт: кожен підпис поселення на аркуші, як
-- його написав картограф, із точкою на місцевості й сучасним відповідником.
-- Одна карта — один рядок `maps`; один підпис — один рядок `map_places`.
--
-- 🔴 Три різні твердження в одному рядку, і їх не можна змішувати:
--   1) `name` — що написано на аркуші (читання, з позначкою, як його звірено:
--      `reading`); це джерело;
--   2) `lat/lng` — прив'язка аркуша до місцевості за містами-якорями (похибка
--      карти — у `maps.georef`); це обчислення, не джерело;
--   3) `modern_*` — найближче сучасне поселення зі схожою назвою (`ident`
--      каже, наскільки впевнено); це ототожнення, а не факт карти.
CREATE TABLE maps (
    map_id     TEXT PRIMARY KEY,   -- braclaw1790
    title      TEXT NOT NULL,      -- назва з картуша
    year       INTEGER,
    region     TEXT,               -- що зображено (воєводство, повіт)
    holder     TEXT,               -- де оригінал, сигнатура
    authors    TEXT,
    scale      TEXT,
    width INTEGER, height INTEGER, -- аркуш у пікселях скану (система x/y)
    georef     TEXT,               -- JSON: метод, якорі, похибка (медіана, 90 %)
    method     TEXT,               -- як читано й звірено
    note       TEXT
);
CREATE TABLE map_places (
    map_id   TEXT NOT NULL,
    key      TEXT NOT NULL,        -- стабільний ключ підпису в межах карти
    name     TEXT NOT NULL,        -- як на карті (польська орфографія карти)
    kind     TEXT,                 -- town | village
    x INTEGER, y INTEGER,          -- точка на аркуші
    lat REAL, lng REAL,            -- з прив'язки аркуша
    reading  TEXT,                 -- agree | dict | arbiters | disputed
    readings TEXT,                 -- інші читання через « | »
    modern_qid   TEXT, modern_name TEXT, modern_admin TEXT,
    modern_km    REAL,             -- від точки прив'язки до сучасного поселення
    modern_score REAL,             -- схожість назв 0..1
    ident    TEXT,                 -- confirmed | probable | none
    church_ob_id INTEGER,          -- церква ~1772 бази Шади (пак churches)
    church_name  TEXT,
    norm     TEXT,                 -- normalize_for_matching(name)
    norm_alt TEXT,                 -- -ów- → -iw- (Rakówka ↔ Раківка)
    norm_modern TEXT,              -- normalize_for_matching(modern_name)
    skel     TEXT,                 -- кістяк назви карти (karta.skeleton + о/і)
    skel_modern TEXT,              -- кістяк сучасної назви
    PRIMARY KEY (map_id, key)
);
CREATE INDEX ix_mp_norm   ON map_places(norm);
CREATE INDEX ix_mp_alt    ON map_places(norm_alt);
CREATE INDEX ix_mp_modern ON map_places(norm_modern);
CREATE INDEX ix_mp_geo    ON map_places(lat, lng);
"""

PLACES = _PRAGMA + _COMMON + """
-- 🗺 Сучасні поселення з координатами (Wikidata). Це не ще один газетир, а
-- ТОЧКА для кожного села газетира ЦДІАК, у якого точок немає взагалі: без неї
-- коло сусідів працює лише від церков 1772, а зшивка «церква ↔ село»
-- перевіряється за воєводством замість відстані.
--
-- `admin` несе ВСІ значення P131 — чинні й колишні: у газетирі в полі «нині»
-- стоїть район до реформи 2020 («Бершадський р-н»), і саме він розводить
-- однойменні села однієї області.
CREATE TABLE modern (
    qid      TEXT PRIMARY KEY,
    name_uk  TEXT, name_ru TEXT, name_pl TEXT, name_en TEXT,
    aliases  TEXT,           -- псевдоніми uk/ru/pl, через « | »
    kind     TEXT,           -- село | селище | смт | місто | …
    admin    TEXT,           -- усі адмінодиниці (P131), через « | »
    top      TEXT,           -- область (або верхня одиниця країни)
    country  TEXT,           -- UA | MD
    lat REAL, lng REAL,
    norm_uk  TEXT, norm_ru TEXT,
    norm_alias TEXT,         -- нормалізовані псевдоніми, через « | »
    translit TEXT
);
CREATE INDEX ix_md_uk  ON modern(norm_uk);
CREATE INDEX ix_md_ru  ON modern(norm_ru);
CREATE INDEX ix_md_top ON modern(top);
CREATE INDEX ix_md_geo ON modern(lat, lng);
"""

RKPARISHES = _PRAGMA + _COMMON + """
-- ⛪ Римо-католицькі парафії ХІХ ст. зі складом сіл і книгами за роками —
-- таблиці укладача (сторінка парафії: перелік сіл + «рік · архів · шифра ·
-- хрещення/шлюби/поховання»). Це відповідь на питання, якого не знає жоден
-- покажчик справ: **до якого костелу ходило село**. Покажчик бачить костел
-- лише в самому містечку, а село за 10 км лежить у його книгах мовчки.
--
-- 🔴 Шифра — як у таблиці укладача, без перевірки проти опису. Рядок, де
-- шифру не розпізнано, їде з `raw` як є: вигадана шифра гірша за порожню.
CREATE TABLE parishes (
    slug     TEXT PRIMARY KEY,   -- ключ сторінки укладача
    name     TEXT NOT NULL,      -- назва парафії, як у джерелі
    gubernia TEXT, dekanat TEXT,
    url      TEXT,               -- сторінка парафії — посилатись на неї, не на копію
    overview INTEGER DEFAULT 0,  -- огляд деканату, а не парафія
    links    TEXT                -- інші посилання сторінки (Geneteka, теки копій), через « | »
);
CREATE TABLE villages (
    slug  TEXT NOT NULL,         -- парафія
    name  TEXT NOT NULL,         -- назва села, як у джерелі (без «с.», «м-ко»)
    lang  TEXT,                  -- pl | uk
    forms TEXT                   -- згорнуті ASCII-форми для пошуку, через « | »
);
CREATE INDEX ix_rkv_slug ON villages(slug);
CREATE TABLE books (
    slug      TEXT NOT NULL,
    years     TEXT, year_from INTEGER, year_to INTEGER,
    archive   TEXT,              -- код архіву, як у джерелі (DAChmO, DAWiO, CDIAK …)
    shifra    TEXT,              -- фонд-опис-справа; порожньо — не розпізнано
    shifry    TEXT,              -- кілька шифр рядка, через « | »
    types     TEXT,              -- chrzty | śluby | pogrzeby, через « | »
    raw       TEXT               -- рядок таблиці як є, через « | »
);
CREATE INDEX ix_rkb_slug ON books(slug);
"""

COURTBOOKS = _PRAGMA + _COMMON + """
-- 📜 Покажчики осіб і місць гродських книг XVII–XVIII ст. («Staropolskie Księgi
-- Sądowe» укладача): транскрибовані книги ЦДІАК і загублені книги KAC, від
-- яких лишився друкований опис. Відповідь на «хто з роду стояв перед гродом і
-- в якому акті» — з адресою акта на сторінці укладача.
--
-- 🔴 Це покажчик, а не звірений текст: транскрипції готовано з мовною
-- моделлю, невпевнене — `[?]` у гаслі чи описі, як у джерелі.
CREATE TABLE books (
    sig         TEXT PRIMARY KEY,  -- «44-1-3» (ЦДІАК ф-оп-спр) або «KAC 5»
    kind        TEXT NOT NULL,     -- transcribed | lost
    title       TEXT, genre TEXT,
    office      TEXT,              -- грод чи уряд, як у джерелі
    voivodeship TEXT,
    years       TEXT, year_from INTEGER, year_to INTEGER,
    about       TEXT,
    url         TEXT               -- сторінка книги в укладача
);
CREATE TABLE acts (
    sig TEXT NOT NULL, akt TEXT NOT NULL,
    url TEXT NOT NULL,             -- сторінка частини з якорем акта
    PRIMARY KEY (sig, akt)
);
CREATE TABLE persons (
    sig   TEXT NOT NULL,
    name  TEXT NOT NULL,           -- гасло як у джерелі
    descr TEXT,                    -- роль у документі
    acts  TEXT,                    -- номери актів, як у джерелі («91, 92», «II/20»)
    forms TEXT,                    -- згорнуті основи прізвища, через « | »
    given TEXT                     -- згорнуті решта слів гасла (ім'я), через « | »
);
CREATE INDEX ix_cbp_sig ON persons(sig);
CREATE TABLE places (
    sig   TEXT NOT NULL,
    name  TEXT NOT NULL,
    descr TEXT,                    -- форми з рукопису й прив'язка (воєводство, повіт)
    acts  TEXT,
    forms TEXT
);
CREATE INDEX ix_cbl_sig ON places(sig);
"""

#: 📚 Покажчик метрик за селом (`geog.metrics`): запис — церква, костел, синагога,
#: сільрада чи група сіл РАЦС з місцем і справами за типом запису. Ключі назв
#: (`names`) рахує збирач тими самими функціями, що й читач.
METRICS = _PRAGMA + _COMMON + """
CREATE TABLE parishes (
    id INTEGER PRIMARY KEY,
    vol TEXT,            -- джерело всередині пака (том каталогу, опис фонду)
    source TEXT,         -- те саме словами: «Т. 4, …», «<архів>, опис ф.Р-…»
    page INTEGER,        -- сторінка джерела (0 — немає)
    archive TEXT,        -- скорочення архіву, як у джерелі: ДАІФО, ЦДІАЛ
    conf TEXT, gub TEXT, eparchy TEXT,
    church TEXT,         -- церква/костел/група сіл, як у джерелі
    settl_type TEXT, place TEXT, place_alt TEXT,
    volost TEXT, povit TEXT, sotnya TEXT,
    attached_raw TEXT, note TEXT
);
CREATE TABLE names (
    parish_id INTEGER NOT NULL,
    name TEXT,
    kind TEXT,           -- place | attached | page | sr
    key TEXT, stem TEXT, first TEXT,
    fold TEXT,           -- транслітерований ключ (лише між письмами)
    pref TEXT            -- перші 4 літери fold — вибірка нечіткого збігу
);
CREATE INDEX ix_mn_key ON names(key);
CREATE INDEX ix_mn_stem ON names(stem);
CREATE INDEX ix_mn_first ON names(first);
CREATE INDEX ix_mn_pref ON names(pref);
CREATE INDEX ix_mn_pid ON names(parish_id);
CREATE TABLE refs (
    parish_id INTEGER NOT NULL,
    kinds TEXT,          -- «народження + шлюб»
    years TEXT,          -- як у джерелі: «1835-1837,1839-1844»
    fond TEXT, opys TEXT, spr TEXT
);
CREATE INDEX ix_mr_pid ON refs(parish_id);
CREATE INDEX ix_mr_case ON refs(fond, opys, spr);
"""

#: Домен → DDL. Ключ домену входить в ім'я пака: `geog-cdiak-2026.08.sqlite`.
DDL: dict[str, str] = {"geog": GEOG, "churches": CHURCHES, "maps": MAPS,
                       "places": PLACES, "rkparishes": RKPARISHES,
                       "courtbooks": COURTBOOKS, "metrics": METRICS}


def apply(con: sqlite3.Connection, domain: str) -> None:
    """Створити схему домену в порожній базі."""
    ddl = DDL.get(domain)
    if ddl is None:
        raise ValueError(f"невідомий домен пака: {domain!r}; є: {', '.join(DDL)}")
    con.executescript(ddl)


def check(con: sqlite3.Connection, domain: str) -> str:
    """Порожньо, якщо пак придатний; інакше — чому ні.

    Відмова, а не мовчазна робота: пак чужої схеми віддав би неповний набір
    колонок, тобто відповідь із дірками, яку ніхто не відрізнить від повної.
    """
    try:
        row = con.execute("SELECT v FROM meta WHERE k='schema'").fetchone()
    except sqlite3.Error as exc:
        return f"не читається як пак каталогу ({exc})"
    if row is None:
        return "у паку немає версії схеми"
    try:
        got = int(row[0])
    except (TypeError, ValueError):
        return f"версія схеми не число: {row[0]!r}"
    if got != SCHEMA_VERSION:
        from nyshporka.catalog.store import install_hint

        return (f"пак схеми v{got}, а застосунок знає v{SCHEMA_VERSION} — "
                f"оновіть каталог: {install_hint()}")
    try:
        dom = con.execute("SELECT v FROM meta WHERE k='domain'").fetchone()
    except sqlite3.Error:
        dom = None
    if dom is not None and str(dom[0]) != domain:
        return f"це пак домену «{dom[0]}», а не «{domain}»"
    return ""
