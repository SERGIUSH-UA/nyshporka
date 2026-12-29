r"""Бібліотека архівних справ — єдиний каталог «що яка справа за що відповідає».

Об'єднує два джерела в один перелік `CaseEntry`:
  1. **Канон** — усі `data/canonical/sources/S_*.md` (найкращі людські назви: `title`
     + `coverage`); канон лінкує на теку сканів через `raw_path`, тож справи роду
     приєднуються автоматично.
  2. **Диск** — усі теки сканів у `data/raw/**` (+ junction на T:); ті, що не мають
     канонічного джерела, отримують назву через fallback-ланцюг за кодом справи:
       `_source.json` → `_crawl/cases.tsv` (archium) → `wikisource_meta.json`
       → `f315_opys_merged.tsv` → код.

⚠ Теки `data/raw/dahmo_archium/**` (junction на `D:\архів\dahmo_archium`)
іменуються **id файлу на сайті** archium, а не шифрою: `f794_spr_16732` = ф.794 оп.1
спр.**2**. Резолвити лише через `_crawl/cases.tsv` (`_archium_parse`).

Опис (назва/роки/тип) — статичний, перебудовується на вимогу у `data/derived/case_library.json`.
Статус скану (скановано/готово/не скачано) — рахується наживо у консолі
(`nyshporka.console.helpers._case_status`), тут не зберігається.

Ключ справи — `REPO/фонд/опис/справа` (`core.casekey`). Опис береться з імені
теки, паспорта, каталогу чи канону, далі — опис за замовчуванням фонду з паку
архівів; не встановлено жодним — `_`.
"""
from __future__ import annotations

import csv
import json
import os
import re
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from nyshporka.archives.pack import active as _pack_active
from nyshporka.core import casekey as _ck
from nyshporka.core.casekey import FIELD_LABEL_WORD as FIELD_LABEL_WORD
from nyshporka.core.casekey import FOND_LABEL as FOND_LABEL
from nyshporka.core.casekey import FOND_TOKEN as FOND_TOKEN
from nyshporka.core.casekey import OPYS_LABEL as OPYS_LABEL
from nyshporka.core.casekey import OPYS_TOKEN as OPYS_TOKEN
from nyshporka.core.casekey import SPR_LABEL as SPR_LABEL
from nyshporka.core.casekey import SPR_TOKEN as SPR_TOKEN
from nyshporka.core.casekey import SPR_ZV_LOOSE as SPR_ZV_LOOSE
from nyshporka.core.workspace import workspace
from nyshporka.models import Source
from nyshporka.storage.files import read_source
from nyshporka.utils.atomic import CorruptFileError, read_json, write_json

# 🔴 Шляхи — функції, а не константи модуля: константа застигла б на просторі,
# що був активним у момент імпорту, і перемикання проєкту її б не зачепило.


def case_base() -> Path:
    """Корінь, від якого лічаться відносні шляхи справ (`data/raw/...`).

    Це Майстерня: кадри однакові для будь-якого проєкту.
    """
    return workspace().hub


def raw_dir() -> Path:
    return workspace().raw


def sources_dir() -> Path:
    """Картки джерел канону (`S_*.md`) — проєкт."""
    return workspace().canonical / "sources"


def source_cards() -> list[Path]:
    """Картки джерел (`S_*.md`) УСІХ проєктів Майстерні.

    🔴 Бібліотека — шар Майстерні, а джерела — у канонах проєктів. Читаючи лише
    поточний проєкт, збірка давала різну бібліотеку залежно від того, звідки
    її запустили (з роду А зникали справи, описані лише в каноні роду Б), а з
    кореня чистої Майстерні падала «вкажіть проєкт» — тобто `nysh cases build`
    там не працював зовсім.
    """
    from nyshporka.core import projects as P
    from nyshporka.core import workspace as W

    ws = workspace()
    out: list[Path] = []
    for pr in P.list_projects(ws.hub):
        out += sorted((W.Workspace(root=pr.root).canonical / "sources").glob("S_*.md"))
    return out


def library_path() -> Path:
    return workspace().derived / "case_library.json"


def scan_targets_path() -> Path:
    return workspace().spotter / "scan_targets.json"


# fallback-джерела назв для фонду 315 (опис 1)
def _wikisource_meta_path() -> Path: return raw_dir() / "dahmo_315" / "wikisource_meta.json"
def _opys_merged_path() -> Path: return raw_dir() / "dahmo_315" / "f315_opys_merged.tsv"
def _master_index_path() -> Path: return raw_dir() / "dahmo_315" / "f315_MASTER_INDEX.tsv"
def _klirovi_index_path() -> Path: return raw_dir() / "dahmo_315" / "klirovi_index.tsv"
def _davo_f904_catalog_path() -> Path: return raw_dir() / "davo" / "CATALOG_F904_OP24_OLHOPIL.md"
def _dahmo_226_catalog_path() -> Path: return raw_dir() / "dahmo_226" / "CATALOG.md"
# каталог усього оцифрованого ДАХмО (9022 справи) — краулер archium.dahmo.gov.ua
def _archium_cases_path() -> Path: return raw_dir() / "dahmo_archium" / "_crawl" / "cases.tsv"
_ARCHIUM_SLUG = "dahmo_archium"

# Скільки PDF у теці ще варто розкривати заради лічильника сторінок. Справа-PDF це
# один-два файли; десятки PDF в одній теці — вже не справа, а збірка чи корпус, і
# точне число сторінок там нічого не вирішує.
_PDF_PROBE_LIMIT = 50

# Теки data/raw/<slug>, що не містять архівних справ (описи фондів, OCR-корпуси,
# періодика за роками) — навіть якщо їх імена схожі на шифри.
_SKIP_SLUGS = {"davo_opysy", "dahmo_319_f65_opisy", "bev_pdh", "kev_pdh",
               "khev_pdh", "eev_pdh", "_console_pages"}


def skip_slugs() -> frozenset[str]:
    """Теки-не-справи: вбудований перелік разом із `skip_slugs` паку архівів.

    🔴 Пак свій `skip_slugs` читав і зливав із накладкою, але жоден обхід диска
    його не питав — усі брали лише цей захардкоджений набір. Тож тека, яку
    дослідник оголосив «не справою» у `config/archives.yaml`, однаково лягала в
    бібліотеку «справою без шифри»: так скани описів ІР НБУВ (`irnbuv/`) стали
    фантомною справою в реєстрі (12.09.2026).
    """
    return frozenset(_SKIP_SLUGS) | _pack_active().skip_slugs

# repo-slug (тека data/raw/<slug>) / архів-код → людська абревіатура.
#
# 🔴 Склад архівів більше не живе тут копією. Він жив — і розійшовся з паком
# мовчки: `nysh archive` відповідав голим кодом «DAZHO» там, де бібліотека
# показувала «ДАЖО», бо архів дописали в один словник і не дописали в другий.
# Лікується це так: читач лишається ОДИН. Тут це пак — саме він має накладку користувача
# (`<простір>/config/archives.yaml`), тобто чужий дослідник зі своїм архівом
# додає його рядком у дані, а не правкою коду.
_REPO_LABEL = _pack_active().repo_labels()

#: 🔴 Той самий архів під двома кодами роздвоював усю статистику: «ДАХмО 472» і
#: «ДАХМО 2», «ДАВО 426» і «ДАВІО 1». Причина — код архіву читається з тексту
#: шифри (`«ДАХмО 315-1-8676»` → `.upper()` → `ДАХМО`), і кириличний варіант
#: ставав окремим repo поруч із латинським каноном. Канон бібліотеки —
#: латинський код; кирилиця лишається людською міткою.
#:
#: Будується з паку: мітка архіву й кожен його псевдонім ведуть у код. Доки
#: перелік стояв літералом, кожен новий архів вимагав пам'ятати про два місця.
#: 🔴 Функція, а не словник на рівні модуля. Заморожений при імпорті знімок не
#: бачив архівів, доданих у ту саму сесію: людина тисне «Додати архів», дістає
#: ✅ — і тут-таки чує від сусіднього екрана, що такого архіву немає. `active()`
#: перечитує пак за штампом файлів сам, тож правильно питати ЙОГО щоразу.
def _repo_alias() -> dict[str, str]:
    """Будь-яке написання архіву → його КАНОНІЧНИЙ код.

    🔴🔴 Саме `canon_repo`, а не сирий код зі словника. `word_index()` про
    `same_as` не знає — вона віддає той код, під яким написання зареєстроване,
    — тож бібліотека зводила архів інакше, ніж пак, реєстрація й сховище
    сторінок. Ціна виміряна на живому просторі: 336 ключів змінили б ім'я при
    наступній перезбірці, а 13 фізичних книг стали б ДВОМА записами з різним
    числом кадрів. І накладка простору, яка існує рівно для того, щоб лишити
    давній код, на цей шлях не впливала взагалі.
    """
    pk = _pack_active()
    global _ALIAS_MEMO
    if _ALIAS_MEMO is None or _ALIAS_MEMO[0] is not pk:
        _ALIAS_MEMO = (pk, {w.upper(): c for w, c in pk.canon_word_index().items()})
    return _ALIAS_MEMO[1]


#: (пак, словник) — `_repo_alias` перебудовується лише з новим паком.
_ALIAS_MEMO: tuple[Any, dict[str, str]] | None = None


def _canon_repo(code: str | None) -> str:
    """Код архіву до канонічного латинського написання."""
    c = (code or "").strip().upper()
    return _repo_alias().get(c, c)
# тип запису (normalized) → людський підпис для UI
_RTYPE_LABEL = {
    "birth": "народження", "marriage": "шлюби", "death": "смерті",
    "confession": "сповідні", "revision": "ревізькі", "gazette": "єпарх. відомості",
    "clergy_list": "клірові", "finding_aid": "опис фонду", "other": "інше",
    "marriage_search": "шлюбні обшуки", "directory": "довідкові видання",
    "newspaper": "газети", "court": "судові справи", "estate": "станові справи", "visitation": "візитації",
    "inventory": "інвентарі", "census": "переписи", "service_record": "формулярні списки",
    "repression": "справи репресованих", "filtration": "фільтраційні справи",
    "protocol": "протоколи засідань", "personnel": "особові справи",
    "book": "друковані книги",
}


@dataclass
class CaseEntry:
    """Один запис бібліотеки справ."""

    key: str                       # "DAHMO/315/1/8433" — ключ справи (repo/fond/opys/spr)
    repo: str | None = None        # "DAHMO"
    repo_label: str | None = None  # "ДАХмО"
    fond: str | None = None        # "315"
    opys: str | None = None        # "1" (може бути None якщо невідомо)
    spr: str | None = None         # "8433"
    shifra: str = ""               # "ДАХмО 315-1-8433"
    title: str = ""                # людська назва
    year_from: int | None = None
    year_to: int | None = None
    doc_type: str = ""             # людський тип ("метричні", "Н+Ш+С", …)
    record_types: list[str] = field(default_factory=list)  # normalized (birth/…)
    rtypes_inferred: bool = False  # типи вгадані з тексту назви, не з канону
    rtypes_final: bool = False     # типи вирішені остаточно (не довгадувати з тексту)
    place: str = ""                # село/парафія/повіт для показу
    parish: str | None = None
    path: str | None = None        # rel-шлях входу для прогону (тека або .pdf)
    # Інші теки диска з тим самим ключем (справа розірвана між двома плівками,
    # `_reshoot`, вирізка по другому селу). Раніше друга тека мовчки зникала —
    # запис лишався один, і «на диску немає» було неправдою.
    extra_paths: list[str] = field(default_factory=list)
    raw_path: str | None = None    # канонічний raw_path як є
    source_id: str | None = None   # S_… якщо є канонічне джерело
    on_disk: bool = False
    frames: int | None = None      # к-сть кадрів/PDF на диску (build-time hint)
    desc_source: str = "code"      # canonical|source_json|wikisource|opys_tsv|code
    # письмо справи: latin|cyrillic|mixed — від якого залежить рушій HTR (Скриба
    # чи Писар). Порожнє = не зафіксовано, консоль вгадає з жанру/років
    # (`routers.htr._guess_script`) і чесно позначить це як здогад.
    script: str = ""
    langs: list[str] = field(default_factory=list)  # ["ru","pl","la"] — як у джерелі
    curated: bool = False          # присутня в scan_targets.json (§9)
    group: str | None = None       # черга (з scan_targets)
    why: str | None = None         # навіщо (з scan_targets)
    tag: str = ""                  # ключ для матчингу review-тек


# ── парсинг кодів справ у ключ ────────────────────────────────────────────────

# 🔴 Літерний префікс фонду тут пишеться БЕЗ дефіса (`S_DAVO_FR6129_OP24_D5`),
# бо дефіс у source_id не вживається; `_norm_fond` зводить його до канонічного
# `R-6129`. Без цієї групи ID радянського фонду не розбирався ЗОВСІМ, і картка
# справи казала «канон: фактів 0» там, де канон цитує аркуш дослівно.
_ID_RE = re.compile(r"^S_([A-Z]+?)_F([А-ЯЄІЇҐA-Z]{0,2}\d+)(?:_OP(\d+))?_D([0-9A-Za-z]+)$")
# 315-1-8433, і з літерним індексом справи: 230-1-2а (T:-рендери звуть теки так).
# ⚠️ Без суфікса літера мовчки зникала і том «2а» злипався зі справою «2».
# 🔴 Літерний префікс фонду входить у групу фонду: радянські фонди звуться «Р-6129»
# («Р» = фонди радянського періоду, окрема нумерація), і без цієї групи регекс брав
# із «ДАВіО Р-6129-24-5» саме «6129-24-5», тобто мовчки зливав фонд Р-6129 з фондом
# 6129, якби той з'явився. Дефіс одразу після літер обов'язковий, тож хвіст назви
# архіву («ДАВіО ») сюди не потрапляє.
#: Цеглини номерів (фонд, опис, справа) — одні на всі розбори (`core.casekey`).
#: 🔴 Опис теж цеглиною, а не `\d+`: літерний опис («РГАДА 210-6д-199»)
#: реєстрація приймала, а бібліотека ні — справа лягала в паспорт, але
#: каталог її не бачив (`cases chain`: no_passport).
_SHIFRA_RE = re.compile(
    rf"({FOND_TOKEN})\s*[-–]\s*({OPYS_TOKEN})\s*[-–]\s*({SPR_TOKEN})", re.IGNORECASE)

#: 🔴 АДРЕСА СПРАВИ — те, що людина набирає, коли хоче назвати книгу. Одна
#: відповідь на все, і саме тому вона тут, поруч із трьома цеглинами.
#:
#: Доти розбір адреси жив у пакеті ЧОТИРМА копіями, і вони розійшлись —
#: заміряно: `fonds.registry._KEY_RE` приймав і «ЦДІАК/127/781/534», і
#: «ДАВіО-172-4-112»; `cases.register._SHIFRA_RE` — жодної з двох;
#: `pagestore.store._KEY_RE` — теж жодної. Тобто застосунок УМІВ читати обидві
#: форми, але не тим модулем, який кличуть `pages note` і `nysh case`, і
#: відмовляв на тому, що сам-таки друкує: рядок «ДАВіО-172-4-112» стоїть у
#: видачі пошуку як адреса справи, і набрати його назад було не можна.
#: Трисегментні ключі (`pagestore.store._KEY_RE`, `fonds.registry._key_re`) з
#: тієї ж причини беруть фонд із `FOND_TOKEN`, а не `\d+` (issue #21).
#:
#: 🔴 Рівно ЧОТИРИ сегменти, з якорями. Це знімає двозначність із трисегментною
#: формою: «CDIAK/127/781» у цей шаблон не влучає, тож «фонд + справа» лишається
#: собою. Нова форма строго довша за наявну й нічого в неї не забирає.
#: 🔴 Група архіву — від ДВОХ літер. «Р-6129-24-5» і «ДАВіО Р-6129-24-5» мають
#: однакову форму, і однолітерне слово ніколи не буває назвою архіву, зате
#: завжди буває префіксом радянського фонду. Дозволивши одну літеру, ми читали б
#: ф.Р-6129 як архів «Р» і фонд 6129 — рівно та вада, від якої написаний
#: `_norm_fond`.
#: ⚠ `^…$`, а не пошук усередині рядка: адреса — це коли рядок ЦІЛКОМ є
#: адресою. Інакше запит «Метрична книга 127-1078-1662» перестав би бути
#: повнотекстовим.
#: 🔴 Позначки полів («ф.315 оп.1 спр.8433») — ті самі цеглини, що в
#: `cases.register`. Пробіл чи кома роздільником лише перед ПОЗНАЧКОЮ: поле
#: назване, і двозначності немає. Голі номери через пробіл («127 1078 1662»)
#: адресою не стають — це повнотекстовий запит.
def _addr_sep(label: str) -> str:
    return rf"(?:\s*[-–/]\s*(?:{label})?|(?:\s*[,;]\s*|\s+){label})"


_ADDR_RE = re.compile(
    rf"^(?:(?P<repo>[A-Za-zА-Яа-яЄІЇҐєіїґ'’]{{2,}})\.?\s*[-–/\s,]\s*)?"
    rf"(?:{FOND_LABEL})?(?P<fond>{FOND_TOKEN})"
    # Том опису з пробілами («оп. 18, т. 2, спр. 5») — лише між позначками «оп.» і «спр.»:
    # та сама умова, що в `cases.register`. Доти реєстрація таку шифру приймала, а
    # `resolve_case` і сервер Супряги — ні.
    rf"(?:(?:\s*[-–/,;]\s*|\s+){OPYS_LABEL}(?P<opys_vol>{_ck.OPYS_VOL_LOOSE})(?=\s*[,;]?\s*{SPR_LABEL})"
    rf"|{_addr_sep(OPYS_LABEL)}(?P<opys>{OPYS_TOKEN}))"
    # Зв'язка в архівному порядку — між описом і справою: «оп.1а св.38 д.8».
    rf"(?:(?:\s*[,;]\s*|\s+)(?:св|sv)\.?\s*(?P<zv>\d+))?"
    rf"{_addr_sep(SPR_LABEL)}(?P<spr>{SPR_ZV_LOOSE}|{SPR_TOKEN})$", re.IGNORECASE)


@dataclass(frozen=True)
class Address:
    """Розібрана адреса справи. `repo` порожній — архів не названо або не впізнано."""

    repo: str
    repo_word: str
    fond: str
    opys: str
    spr: str

    def as_text(self) -> str:
        """Назад у людський запис — тим, чим її написали."""
        head = f"{self.repo_word or self.repo} " if (self.repo_word or self.repo) else ""
        return f"{head}{self.fond}-{self.opys}-{self.spr}"


def _repo_of_word(word: str) -> str:
    """Слово перед номерами → канонічний код архіву, або порожньо.

    Питає пак, а не власну копію переліку: там живе і зведення мішаного письма
    («ДАКО» з латинською «K»), і псевдоніми. `_repo_alias` лишається другим
    заходом — під нього підпадає латинський код, написаний як є.
    """
    w = (word or "").strip()
    if not w:
        return ""
    pk = _pack_active()
    code = pk.resolve_code(w)
    if code:
        return pk.canon_repo(code)
    return _repo_alias().get(w.upper(), "")


def parse_address(value: str) -> Address | None:
    """«ЦДІАК/127/781/534» · «ЦДІАК 127-781-534» · «ДАВіО-172-4-112» · «315-1-8433» ·
    «ДАХмО ф.315 оп.1 спр.8433».

    Роздільники рівноправні: дефіс, тире й скісна означають те саме. Саме цього
    бракувало — шифра в усьому світі пишеться «фонд-опис-справа» в один ряд, тож
    три числа поспіль через скісну це перше, що набере будь-хто.

    `None` — рядок не є адресою; це не помилка, а відповідь «шукай текстом».
    """
    m = _ADDR_RE.match((value or "").strip())
    if not m:
        return None
    fond = _norm_fond(m.group("fond"))
    opys = _ck.norm_opys(m.group("opys_vol") or m.group("opys"))
    spr = _norm_spr(m.group("spr"))
    if m.group("zv") and spr and not _ck.split_zv(spr)[1]:
        spr = _norm_spr(f"{spr}св{m.group('zv')}")
    if not (fond and opys and spr):
        return None
    word = m.group("repo") or ""
    return Address(repo=_repo_of_word(word), repo_word=word,
                   fond=str(fond), opys=str(opys), spr=str(spr))


def find_by_address(addr: Address) -> list[dict[str, Any]]:
    """Записи бібліотеки, що збігаються з адресою.

    ⚠ Опис звіряється лише там, де він у записі є: більшість тек опису не несе,
    і вимога рівності викидала б із відповіді саме ті справи, що лежать на диску.
    Архів звіряється лише названий — безархівна шифра це законне питання до
    бібліотеки («де в мене 315-1-8433?»), хоч і не законна адреса для запису.
    """
    out = []
    for e in load_library():
        if str(e.get("fond") or "") != addr.fond:
            continue
        if str(_norm_spr(e.get("spr")) or "") != addr.spr:
            continue
        got_opys = _ck.norm_opys(e.get("opys"))
        if got_opys and str(got_opys) != addr.opys:
            continue
        if addr.repo and str(e.get("repo") or "") != addr.repo:
            continue
        out.append(e)
    return out
# dahmo_315, а також із суфіксом джерела/рендера: dahmo_315_fs, dahmo_230_pages.
# Радянський фонд — з літерою й дефісом: `dahmo_R-6380` (так теку називає
# `cases take`). Без цієї гілки тека не розбиралась зовсім, а паспорт `meta.json`
# шифри рядком не несе — справа лягала на диск, але бібліотека її не бачила.
_SLUG_FOND_RE = re.compile(r"^([a-z]+)_([A-Za-z]-\d+|\d+)(?:[_-][a-z0-9]+)*$")
_SPR_DIR_RE = re.compile(r"spr[-_]?0*(\w+?)$", re.IGNORECASE)    # spr-8433 / spr-199a
# опис у назві теки: `op2-spr-148` = опис 2 (інакше візьметься дефолт і буде хибним)
# ⚠ Літера опису (ЦДІАЛ ф.201: 1а, 1б, 4а) — латиницею чи кирилицею; `norm_part`
# зводить її до латинки, як у ключі з паспорта. Літера не ковтає наступний токен
# (`op2spr…` літери не дає). Додатковий опис `5доп` — єдиний багатолітерний.
# Суфікс - будь-який з таблиці `casekey` (`1а`, `5доп`, `3дод`), але не слово
# `spr` у БУДЬ-ЯКІЙ його позиції: в `op2spr-148` і `op1дspr-406` воно
# роздільник, а опис - `2` і `1д` (не `1dspr`).
# 🔴 Том опису (#85): `op18т2-spr-5` — опис 18, том 2, а не опис 18. Без нього
# тека тому 2 читалась як справа тому 1 тієї самої шифри.
_OP_PREFIX_RE = re.compile(
    rf"(?:^|[-_])op(\d+(?:(?!spr)[{_ck.LETTERS}])*?[тчt]\d+(?=spr|[^{_ck.LETTERS}0-9]|$)"
    rf"|\d+(?:(?:(?!spr)[{_ck.LETTERS}])+(?=spr|[^{_ck.LETTERS}0-9]|$))?)",
    re.IGNORECASE)
# davo-стиль тек: 010904-24-00114  → fond 904, опис 24, справа 114
# ⚠️ Літерний суфікс обов'язковий у групі справи: ДАВіО має пари 84 і 84а (ф.474 —
# дві різні книги за 1833). Без нього обидві дають ключ DAVO/474/84 і одна зникає з каталогу.
# 🔴 Провідна «1» ковтається ЛИШЕ після нулів (`010904` → 904). Без цього
# тека `1890-18-1-1873` (рік 1890 і шифра 18-1-1873) розбиралась як фонд 890,
# опис 18, справа 1 — і 28.09.2026 метрика Чернелівки поїхала в пул шифрою
# «ДАВіО 890-18-1», хоча фонд 890 — Липовецьке духовне правління 1800–1836.
_DAVO_DIR_RE = re.compile(r"^(?:0+1?0*)?(\d{3,4})[-_](\d+)[-_]0*(\d+[а-яa-z]?)", re.IGNORECASE)
_FSUB_RE = re.compile(rf"f(\d+)(?:[_-]op(\d+[{_ck.LETTERS}]*))?", re.IGNORECASE)  # f904_op24
# archium-теки: `f794_spr_16732` / `spr_16732` — число це **file_id сайту**, а не номер
# справи (16732 = «Справа 2» ф.794). Справжню шифру дає лише cases.tsv.
_ARCHIUM_DIR_RE = re.compile(r"^(?:f\d+[_-])?spr[_-](\d+)$", re.IGNORECASE)
_NUM_RE = re.compile(r"(\d+)")


#: Нормалізатори номерів живуть у `core.casekey` поруч із ключем; тут — під
#: давніми іменами, якими їх кличе пів пакета.
_norm_spr = _ck.norm_part


def _sidecar_opys(m: dict[str, Any]) -> str | None:
    """Опис справи з паспорта теки (`_source.json` / `meta.json`) або None.

    🔴 Поле має три імена: `inv` (meta.json завантажувача archium), `opys`
    (давні сайдкари) і `opis` (паспорти, які пишуть завантажувачі FS і скіл
    `fond-case`). Паспорт читали три місця, кожне своїм списком імен, і `opis`
    знало лише одне. Тож та сама тека діставала опис у бібліотеці й губила його
    в реєстрі справ: ДАЧО 1462-1-11348 (18.09.2026) лягла шифрою «1462-11348»
    поруч із «1462-1-11357» з того самого фонду. Читати опис паспорта — тільки
    звідси.
    """
    return _ck.norm_opys(m.get("inv") or m.get("opys") or m.get("opis") or "")


_norm_fond = _ck.norm_fond


def default_opys(repo: str | None, fond: str | None) -> str | None:
    """Опис, який мається на увазі, коли його не назвали: поле `default_opys` паку.

    🔴 Читач один — пак архівів (з накладкою простору). Доки поруч стояв
    власний словник у коді, вони розходились: `nysh archive` відповідав
    «опис за замовчуванням: —», а ключі мовчки добудовувались «1».
    """
    if not (repo and fond):
        return None
    try:
        return _pack_active().default_opys(repo, str(fond)) or None
    except Exception:      # пак не критичний для ключа: без нього опис невідомий
        return None


def _mk_key(repo: str | None, fond: str | None, spr: str | None,
            opys: str | None = None) -> str | None:
    """Ключ справи `REPO/фонд/опис/справа` (`core.casekey.make`).

    Опис невідомий — `_`. Збірки (`spr` на `@`) опису не мають ніколи.
    """
    return _ck.make(repo, fond, opys, spr)


@lru_cache(maxsize=1)
def _archium_cases() -> dict[str, dict[str, Any]]:
    """file_id → рядок `_crawl/cases.tsv` (fond_no, inv_label, case_no, date, …).

    Ім'я теки скану (`f794_spr_16732`) несе **id файлу на сайті**, а не архівну шифру,
    тож без цього індексу бібліотека показувала б «ДАХмО 794-16732» замість «794-1-2».
    """
    out: dict[str, dict[str, Any]] = {}
    try:
        with _archium_cases_path().open(encoding="utf-8") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                fid = (row.get("file_id") or "").strip()
                if fid:
                    out[fid] = row
    except Exception:
        pass
    return out


def _archium_parse(leaf: str) -> tuple[str, str, str | None, str] | None:
    """Тека скану archium → (DAHMO, fond, opys, spr) через cases.tsv. None якщо не в ньому."""
    m = _ARCHIUM_DIR_RE.match(leaf.strip())
    if not m:
        return None
    row = _archium_cases().get(m.group(1))
    if not row:
        return None
    fond = _norm_spr(row.get("fond_no"))
    spr_m = _NUM_RE.search(row.get("case_no") or "")      # «Справа 2» → 2
    opys_m = _NUM_RE.search(row.get("inv_label") or "")   # «Опис 1»   → 1
    if not (fond and spr_m):
        return None
    return "DAHMO", fond, (opys_m.group(1) if opys_m else None), str(_norm_spr(spr_m.group(1)))


def parse_source_id(source_id: str) -> tuple[str, str, str | None, str] | None:
    """`S_<архів>_F<фонд>_D<справа>` → (repo, fond, opys|None, spr). None якщо не справа."""
    m = _ID_RE.match(source_id.strip())
    if not m:
        return None
    repo, fond, opys, spr = m.groups()
    # 🔴 Через `_canon_repo`, як і всі інші входи (`parse_case_path`,
    # `_sidecar_case`, `_repo_from_rel`). Дослівний код з імені файла робив
    # канонічне джерело й теку на диску ДВОМА записами тієї самої книги — з
    # різним числом кадрів і різними вердиктами.
    return _canon_repo(repo), str(_norm_fond(fond)), opys, str(_norm_spr(spr))


def parse_case_path(rel: str) -> tuple[str, str, str | None, str] | None:
    """Rel-шлях теки/файлу справи → (repo, fond, opys|None, spr) або None.

    Розбирає конвенцію імен: `data/raw/<slug>/…/spr-XXXX`, davo-стиль
    `.../010904-24-00114`, або `f904_op24/<num>`. slug `dahmo_315` → repo/fond.
    """
    parts = [p for p in re.split(r"[\\/]+", rel.strip()) if p]
    if "raw" in parts:
        parts = parts[parts.index("raw") + 1:]
    if not parts:
        return None
    slug = parts[0]
    if slug in skip_slugs():
        return None
    if slug == _ARCHIUM_SLUG:
        return _archium_parse(parts[-1])
    repo = fond = opys = None
    # Архів, ВГАДАНИЙ з голого слова, якого пак не знає (`скани`, `Users`).
    guessed = False
    # Архів зі слова перед фондом (`mom_655`), якого пак теж не знає.
    named = False
    m = _SLUG_FOND_RE.match(slug)
    if m:
        repo, fond = _canon_repo(m.group(1)), _norm_fond(m.group(2))
        # 🔴 Форма `<слово>_<число>` ще не робить слово архівом. Тека
        # `mom_655-1-1` з паспортом ДАКрО діставала ключ `MOM/655/1/1`, а
        # `mom_pdf_655-1-1` поруч — `DAKRO/…` (відгук №45): друга йшла гілкою
        # вгаданого слова й питала паспорт, перша — ні.
        named = not _repo_of_word(m.group(1))
    elif slug.split("_")[0].isalpha():
        word = slug.split("_")[0]
        repo = _canon_repo(word)
        guessed = not _repo_of_word(word)
    if repo is None:
        # 🔴 Slug архіву не завжди перший сегмент. Рендери під HTR-чергу лежать на
        # архівному томі: `<том>/dahmo_230/230-1-2а`, і перший сегмент
        # там — літера диска. Далі `_DAVO_DIR_RE` розбирає «230-1-2а» як шифру у
        # davo-стилі й за відсутності repo підставляє DAVO — тобто весь ф.230
        # задвоювався: сира справа під ДАХмО і її рендер під ДАВО, з подвоєним
        # числом кадрів. Тому шукаємо `<архів>_<фонд>` у будь-якому сегменті.
        for seg in parts[:-1]:
            ms = _SLUG_FOND_RE.match(seg)
            if ms:
                repo, fond = _canon_repo(ms.group(1)), fond or _norm_fond(ms.group(2))
                named = not _repo_of_word(ms.group(1))
                break
    last = parts[-1]
    stem = re.sub(r"\.(pdf|jpe?g|png)$", "", last, flags=re.IGNORECASE)
    # 🔴 Номер друкованого видання («16 (443) 1934-02-12», «Додаток … 1935-08-12»)
    # архівною справою не є: `_SHIFRA_RE` нижче читав дату як фонд-опис-справу,
    # і різні газети одного дня ставали однією справою `CASES/1934/2/12` (у
    # партнера — сім пар і номер із додатком). Газета йде в реєстр роками
    # видання (`VYD/<код>/<рік>`), а не номерами; паспорт теки — сильніший.
    from nyshporka.vydannia_issues import is_issue_dir_name

    if is_issue_dir_name(stem):
        return _sidecar_case(rel)
    # davo-стиль повного шифру у назві теки
    md = _DAVO_DIR_RE.match(stem)
    # ⚠ Код береться через `_canon_repo`, а не літералом. Літерал обходив
    # зведення — і накладка простору, яка існує рівно для того, щоб лишити
    # давній код, на цю гілку не діяла: та сама книга діставала то канонічний
    # код (зі шляху), то літерал (звідси), тобто ДВА записи бібліотеки з
    # різними теками й різним числом кадрів.
    davio = _canon_repo("DAVIO")
    # Архів ДАВіО вгадується лише там, де на нього вказує щось, крім цифр:
    # шлях (`davo`, `davio_…`) або власний формат завантажувача з нулями
    # (`010904-24-00114`). Три числа через дефіс самі по собі — будь-чия шифра.
    if md and (repo == davio or slug == "davo"
               or (repo is None and stem.startswith("0"))):
        fond2, opys2, spr2 = md.groups()
        return (repo or davio, str(fond or _norm_spr(fond2)),
                _ck.norm_opys(opys2), str(_norm_spr(spr2)))
    # опис із проміжної теки f904_op24
    for seg in parts[1:-1]:
        fm = _FSUB_RE.fullmatch(seg)
        if fm:
            fond = fond or _norm_spr(fm.group(1))
            opys = opys or _ck.norm_opys(fm.group(2))
    # опис у самій назві теки (`op2-spr-148`) — має пріоритет над дефолтом фонду
    mop = _OP_PREFIX_RE.search(stem)
    if mop:
        opys = opys or _ck.norm_opys(mop.group(1))
    # номер справи
    spr = None
    ms = _SPR_DIR_RE.search(stem)
    if ms:
        spr = _norm_spr(ms.group(1))
    elif stem.isdigit():
        spr = _norm_spr(stem)
    else:
        msh = _SHIFRA_RE.search(stem)
        if msh:
            # 🔴 фонд саме через `_norm_fond`: група тепер може нести літерний
            # префікс радянського фонду («R-93»), а `_norm_spr` зводить рядок до
            # НИЖНЬОГО регістру — і ключ виходив «DAVO/r-93/19» проти
            # «DAVO/R-93/19» з сайдкара, тобто дві справи замість однієї.
            f1, o1, s1 = _norm_fond(msh.group(1)), _ck.norm_opys(msh.group(2)), msh.group(3)
            if fond and f1 != fond:
                # 🔴 Трійка в імені НЕ є «фонд-опис-справа», якщо фонд уже дав slug
                # і з першою групою він не збігся. Заміряно 2026-09-10 на ДАХмО
                # ф.315: теки `dahmo_315_pages/met1870-315-10037` розбирались як
                # фонд 315 (зі slug'а), ОПИС 315, справа 10037 — 53 записи з
                # фальшивим описом, які аудит ключів читав як колізію описів.
                # А `dahmo_315_small/m904-24-25` (ДАВіО 904-24-25) ставала
                # «ДАХмО 315-24-25» — чужою книгою в ф.315.
                if o1 == fond:
                    spr = _norm_spr(s1)   # «<жанр><рік>-<фонд>-<справа>»: опис невідомий
                else:
                    return _sidecar_case(rel)   # ім'я несе ЧУЖИЙ фонд — не приписувати slug'у
            else:
                fond = fond or f1
                opys = opys or o1
                spr = _norm_spr(s1)
    if not (repo and fond and spr):
        # Ім'я теки коду справи не несе (`harvest` fsfiles зве теки за плівкою й
        # кадрами: `2102930_0309-0313`). Шифра лежить у сайдкарі, писаному руками.
        return _sidecar_case(rel)
    if guessed:
        # 🔴 Паспорт сильніший за вгадане ім'я кореня. Тека під `case_roots`,
        # названа шифрою (`скани/ДАХмО 315-1-8433`), діставала ключ
        # `СКАНИ/315/8433`: архів брався з імені кореневої теки, а сайдкар, який
        # `case.register` щойно записав поруч, не питався зовсім — бо з імені
        # «все вийшло» (issue #19). Назвати теку точніше означало зламати ключ.
        # Теки без паспорта поводяться як досі.
        if _sidecar_repo_unknown(rel):
            # Паспорт прямо каже «архів невідомий» (`"archive": "?"`, шифра
            # «? 101-1-5»). Вгадане з імені кореня слово тоді — вигаданий
            # архів: вирізки з чужого диска діставали ключ на кшталт
            # `ALIEN/101/1/5`, де ALIEN — ім'я теки, а не архіву.
            return None
        side = _sidecar_case(rel)
        if side:
            return side
    elif named and not _sidecar_repo_unknown(rel):
        # Паспорт з архівом сильніший і за слово перед фондом. Паспорт «архів
        # невідомий» (`"archive": "?"`, шифра «? 605-1-59») ключа тут НЕ знімає:
        # `fs_605/605-1-59…` (замовлення порталу) жила ключем `FS/605/1/59` і
        # зникла б з реєстру.
        # 🔴 Лише архів, який знає пак: мітка «Архів 655-1-1» чи «ДАКРОО» дала б
        # ключ, що `casekey.parse` відкидає, — і `cases rekey` став би на всьому
        # просторі (облік такої справи — «stuck»).
        side = _sidecar_case(rel)
        if side and _repo_of_word(side[0]):
            return side
    return repo, fond, opys, spr


def _sidecar_repo_unknown(rel: str) -> bool:
    """Паспорт теки свідомо не називає архіву: `"archive": "?"` або шифра з «?»."""
    f = case_base() / rel / "_source.json"
    if not f.exists():
        return False
    try:
        m = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return False
    if not isinstance(m, dict):
        return False
    return (str(m.get("archive") or "").strip() == "?"
            or str(m.get("shifra") or "").strip().startswith("?"))


@lru_cache(maxsize=4096)
def _sidecar_village(rel: str | None) -> str:
    """Село з `_source.json` теки-вирізки (`harvest` по покажчику плівки)."""
    if not rel:
        return ""
    f = case_base() / rel / "_source.json"
    if not f.is_file():
        return ""
    try:
        return (json.loads(f.read_text(encoding="utf-8")).get("village") or "").strip()
    except Exception:
        return ""


#: Паспорти, які бібліотека не змогла прочитати під час останньої збірки:
#: `{шлях від кореня справ: причина}`. Їде в `case_library.json` (`unreadable`), а
#: звідти — у червоний рядок реєстру (`cases.collect`).
_BAD_PASSPORTS: dict[str, str] = {}


def _note_bad_passport(f: Path, why: object) -> None:
    try:
        rel = str(f.relative_to(case_base())).replace("\\", "/")
    except ValueError:
        rel = str(f)
    reason = f"{type(why).__name__}: {why}" if isinstance(why, BaseException) else str(why)
    _BAD_PASSPORTS[rel] = reason


def unreadable_passports() -> list[dict[str, str]]:
    """Нечитані паспорти останньої збірки, записаної в `case_library.json`."""
    data = read_json(library_path(), default={})
    got = data.get("unreadable") if isinstance(data, dict) else None
    return [x for x in got if isinstance(x, dict)] if isinstance(got, list) else []


def split_into(rel: str) -> list[str]:
    """Ключі справ, на які теку розкладено (`nysh cases split`); порожньо — не розкладено.

    🔴 Без цього розкладена тека лишалась би записом під ключем першої справи,
    а нова тека тієї справи стала б її «другим ракурсом»: кадрів у справі —
    як у всій збірці, і вона вічно «прочитана частково».

    Побитий паспорт — теж порожньо (позначки не прочитати), але не мовчки: файл
    іде в `unreadable` бібліотеки, і реєстр стоїть неповним, доки його не
    полагодять. Доти розкладена плівка з битим паспортом поверталась справою без
    жодної ознаки (рецензія 13.12.2026, B14).
    """
    f = case_base() / rel / "_source.json"
    if not f.is_file():
        return []
    try:
        raw = f.read_text(encoding="utf-8")
        if not raw.strip():   # порожній паспорт = паспорта немає, не «побитий»
            return []
        side = json.loads(raw)
    except Exception as exc:
        _note_bad_passport(f, exc)
        return []
    if not isinstance(side, dict):
        _note_bad_passport(f, "паспорт не є JSON-об'єктом")
        return []
    got = side.get("split_into") if isinstance(side, dict) else None
    if isinstance(got, list):
        return [str(k) for k in got]
    # Тека, що ввійшла цілою в справу з кількох плівок (`cases join`), — так само.
    joined = side.get("joined_into") if isinstance(side, dict) else None
    if joined:
        return [str(joined)]
    # 🔴 Плівка, з якої склейки забрали шматки (`joined_parts`), — теж уже не
    # справа: її прогін став читанням плівки (`cases.owners`), і під ключем
    # плівки справа стояла б «непрочитаною», хоч текст лежить у склейках.
    parts = side.get("joined_parts") if isinstance(side, dict) else None
    if isinstance(parts, list) and parts:
        return list(dict.fromkeys(str(p.get("key")) for p in parts
                                  if isinstance(p, dict) and p.get("key")))
    return []


@lru_cache(maxsize=4096)
def _sidecar_case(rel: str) -> tuple[str, str, str | None, str] | None:
    """(repo, fond, opys, spr) з `_source.json`/`meta.json` теки — коли ім'я мовчить."""
    d = case_base() / rel
    if not d.is_dir():
        return None
    for name in ("_source.json", "meta.json"):
        f = d / name
        if not f.exists():
            continue
        try:
            m = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        shifra = (m.get("shifra") or "").strip()
        msh = _SHIFRA_RE.search(shifra)
        if not msh:
            # `fsfiles_download.py harvest` пише шифру не як «211-3-140», а словами
            # з покажчика дзеркала: `"delo": "Ф. 211 Оп. 3 Д. 140"`. Без цієї гілки
            # усі плівки ANRM лишались «без шифри» — сховище сторінок їх не брало.
            got = _parse_delo(m.get("delo"))
            if got is None:
                got = _case_from_sheet_index(m, d)
            if got is None:
                continue
            fond, opys, spr = got
            repo = _repo_from_rel(rel)
            if repo and fond and spr:
                return repo, fond, opys, spr
            continue
        repo = _canon_repo(re.split(r"[\s\d]", shifra, maxsplit=1)[0] or "")
        if not repo.isalpha():
            repo = _repo_from_rel(rel)
        fond = _norm_fond(msh.group(1)) or ""
        opys = _ck.norm_opys(msh.group(2)) or ""
        spr = _norm_spr(msh.group(3)) or ""
        opys = _sidecar_opys(m) or opys
        if repo and fond and spr:
            return repo, str(fond), str(opys) if opys else None, str(spr)
    return None


# «Ф. 211 Оп. 3 Д. 140» / «ф.211 оп.3 спр.140» / «F. 211 Inv. 3 D. 140»
_DELO_RE = re.compile(
    r"[ФFФ]\.?\s*(\d+)\s*[.,;]?\s*(?:Оп|Inv|О)\w*\.?\s*(\d+)\s*[.,;]?\s*"
    r"(?:Д|Спр|D|Dosar)\w*\.?\s*(\d+[а-яa-z]?)", re.IGNORECASE)


def _parse_delo(value: Any) -> tuple[str, str | None, str] | None:
    """«Ф. 211 Оп. 3 Д. 140» → («211», «3», «140»). None якщо не розпізнано.

    Кілька шифр в одному полі (плівка накриває суміжні справи) — беремо першу:
    решта потрапить у свої теки, бо `harvest` ріже плівку по діапазонах кадрів.
    """
    if not value or not isinstance(value, str):
        return None
    m = _DELO_RE.search(value)
    if not m:
        return None
    fond, opys, spr = (_norm_spr(g) for g in m.groups())
    if not (fond and spr):
        return None
    return str(fond), (str(opys) if opys else None), str(spr)


# «Л. 156-741 - Кишинёв» / «Л. 742-… - Кишинёв» / «Л. 6-155»
_LISTY_RE = re.compile(r"Л\.\s*(\d+)\s*[-–]\s*(\d+|…|\.\.\.)?", re.IGNORECASE)
# частка кадрів теки, яку має накрити справа, щоб теку можна було назвати ЇЇ шифрою
_SHEET_DOMINANCE = 0.80


def _case_from_sheet_index(m: dict[str, Any], d: Path) -> tuple[str, str | None, str] | None:
    """Справа теки за перетином кадрів на диску з діапазонами «Л.» покажчика.

    Плівка сама по собі справою не є: `2086507_1864` несе спр.242-249, а
    `2256454_full` — спр.273/274/275. Брати першу-ліпшу з `sheet_index` означає
    назвати теку чужою шифрою, тобто тихо підмінити книгу. Тому справа приймається, лише якщо накриває ≥80% кадрів
    (вирізка `harvest` під одну справу), інакше тека лишається плівкою без шифри.

    «Л.» у покажчику дзеркала = номер кадру плівки, не фоліація аркуша — саме
    тому діапазон можна зіставляти з іменами файлів.
    """
    items = [x for x in (m.get("sheet_index") or []) if isinstance(x, dict)]
    # Окреме ім'я для відфільтрованого: перезапис `cases` собою ж ховає, що
    # після фільтра шифра вже точно є — і читач, і перевіряч бачать старий тип.
    parsed = [(_parse_delo(x.get("delo")), x.get("listy") or "") for x in items]
    cases = [(c, ly) for c, ly in parsed if c is not None]
    if not cases:
        return None
    uniq = {c for c, _ in cases}
    if len(uniq) == 1:
        return next(iter(uniq))

    frames = sorted(int(p.stem) for p in d.glob("*.jpg") if p.stem.isdigit())
    if not frames:
        return None
    # межі справ: заповнюємо відкриті хвости («Л. 742-…») початком наступної
    spans: list[tuple[tuple[Any, ...], int, int]] = []
    for i, (case, listy) in enumerate(cases):
        ml = _LISTY_RE.search(listy)
        if not ml:
            continue
        lo = int(ml.group(1))
        hi_raw = ml.group(2)
        if hi_raw and hi_raw.isdigit():
            hi = int(hi_raw)
        else:
            nxt = next((_LISTY_RE.search(ly) for _, ly in cases[i+1:] if _LISTY_RE.search(ly)),
                       None)
            hi = int(nxt.group(1)) - 1 if nxt else frames[-1]
        spans.append((case, lo, hi))
    if not spans:
        return None
    best, best_n = None, 0
    for case, lo, hi in spans:
        n = sum(1 for f in frames if lo <= f <= hi)
        if n > best_n:
            best, best_n = case, n
    if best and best_n >= _SHEET_DOMINANCE * len(frames):
        return best
    return None


#: Скільки літер мусить мати код, щоб його шукали в ДОВІЛЬНОМУ сегменті шляху.
#: Коротший збігається з випадковою текою частіше, ніж означає архів.
_MIN_SCANNED_CODE = 4


def _repo_from_rel(rel: str) -> str:
    """`data/raw/anrm/villages/…` → «ANRM» (slug теки одразу під data/raw).

    🔴 Сегмент «raw» трапляється не лише під `data/`. Архівний том має
    `<том>/moldavian/ANRM_134-2_revizii_1835-1875/raw/2362410`, і
    сліпе «перший сегмент після raw» давало код архіву «2362410» — номер плівки
    FamilySearch ставав окремим архівом у зведенні (три такі рядки). Тому
    спершу шукаємо відомий код у будь-якому сегменті шляху, і лише як остача
    беремо позиційний здогад.
    """
    parts = [p for p in re.split(r"[\\/]+", rel.strip()) if p]
    if not parts:
        return ""
    for seg in parts:
        code = _canon_repo(seg.split("_")[0].split("-")[0])
        # 🔴 Здогад по БУДЬ-ЯКОМУ сегменту шляху ціною в три літери коштує
        # надто дорого. Відколи в паку є «ДАК» (Київ) і «ДАС» (Севастополь),
        # тека `das_kopii` чи `dak-2024` мовчки ставала справою чужого архіву —
        # рівно та вада, від якої цей цикл рятує, лише з іншого боку. Короткий
        # код лишається робочим у СВОЇЙ позиції: його підбирає позиційний
        # розбір нижче, де сегмент і є slug'ом архіву.
        if len(code) >= _MIN_SCANNED_CODE and code in _REPO_LABEL:
            return code
    if "raw" in parts:
        parts = parts[parts.index("raw") + 1:]
    if not parts:
        return ""
    return _canon_repo(parts[0].split("_")[0])


def parse_case_code(value: str) -> tuple[str, str, str | None, str] | None:
    """Універсальний резолвер: source-id / rel-шлях / шифра → (repo, fond, opys, spr)."""
    v = value.strip()
    if v.startswith("S_"):
        return parse_source_id(v)
    return parse_case_path(v)


# ── диск ──────────────────────────────────────────────────────────────────────

def _external_files(d: Path) -> int:
    """Скільки файлів справи лежить поза репо — з `meta.json` (`files[].external_path`).

    Великі PDF архівних справ живуть на архівному томі (`D:\\архів\\**`), а не в
    `data/raw`: копія коштувала б гігабайти, symlink на Windows потребує адміна, а
    junction тут не працює — файли лежать одним списком, не по теках-справах.
    Тому тека справи може містити сам опис (`meta.json`), а матеріал бути зовнішнім.

    🔴 Рахується лише файл, який реально існує на диску: інакше запис у meta.json сам
    себе оголошував би справою, і зниклий том читався б як повна бібліотека
    (пор. приймач «диск, а не rc»). Відсутній зовнішній файл видно як `frames: 0`.
    """
    f = d / "meta.json"
    if not f.exists():
        return 0
    try:
        m = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return 0
    n = 0
    for item in (m.get("files") or []):
        ext = (item or {}).get("external_path") if isinstance(item, dict) else None
        if ext and Path(str(ext)).exists():
            n += 1
    return n


def _pdf_pages(paths: list[Path]) -> int:
    """Сторінок у теці; 0 — якщо не вийшло. Стеля файлів боронить від періодики.

    🔴 не проста сума: у теці справи разом лежать частини («Ч.1»…«Ч.6») і той
    самий том одним файлом, а часто ще й вирізка на кілька аркушів. Сліпе
    додавання дає подвійний лік, і реєстр показує недороблений декод там, де його
    зроблено повністю (виміряно 2026-08-16):
      · спр.6862 — Ч.1-6 (1955 стор.) + `_combined_6862.pdf` (1955) → «3910»,
        покриття 1955/3910 читалось як «50%»;
      · спр.6775 — Ч.1-3 (962) + два повні файли по 962 + вирізка 22 → «2908»,
        тобто «33%».
    Ціна: обидві справи потрапили в рекомендацію «догнати прогін у хмарі», хоча
    гнати не було чого.

    Частини й повний том — це два представлення однієї справи, тому береться
    більше з них, а не сума. Копії (однакове число сторінок) рахуються раз.

    🔴 Частина — це й `_p01`: `справа_p01.pdf … _p13.pdf` (12 × 200 + 75 стор.)
    без `p` у шаблоні йшли як «копії одного тому», і реєстр давав 275 кадрів
    замість 2475 — повністю прочитана справа виглядала прочитаною на 11%
    (відгук стороннього користувача, жовтень 2026). `pdfpage.mapping` ті самі
    файли складав підряд, тобто два місця коду мали різне уявлення про частину.

    Сторінки рахує `pdfcount` — з кешем на диску, і хмарну заглушку він не
    відкриває (див. там). Не пораховано бодай один файл — 0 для всієї теки:
    сума без нього була б хибним знаменником, а не заниженим. Цикл при цьому
    йде до кінця, щоб перебудова назвала ВСІ пропущені хмарні файли.
    """
    from nyshporka import pdfcount

    if not paths or len(paths) > _PDF_PROBE_LIMIT:
        return 0
    part_re = re.compile(r"(^|[ _.\-])(ч|part|pt|p)\s*\.?\s*\d+", re.IGNORECASE)
    parts = 0
    singles: list[int] = []
    failed = False
    for p in paths:
        try:
            n = pdfcount.pages(p)
        except pdfcount.PdfCountError:
            failed = True
            continue
        if part_re.search(p.stem):
            parts += n
        else:
            singles.append(n)
    if failed:
        return 0
    whole = max(singles) if singles else 0
    if parts and whole:
        return max(parts, whole)
    if parts:
        return parts
    # без частин: копії того самого тому не додаємо
    return sum(sorted(set(singles), reverse=True)[:1]) if len(set(singles)) == 1 else sum(set(singles))


def _count_case(d: Path) -> tuple[int, int]:
    """(images, сторінки) у теці справи або в її `pages/`; PDF на архівному томі
    — через `external_path`.

    🔴 Друге число — сторінки PDF, а не кількість файлів (виправлено 2026-08-15).
    Справа, завантажена одним PDF (вікі-дзеркало ДАВіО: `904-24-17/904-24-17.pdf`,
    275 стор.), давала `frames=1` і ставала в бібліотеці невідрізненною від голої
    картки опису — справи, якої на диску немає взагалі. **Ціна помилки виміряна:**
    по реєстру виходило, що метрик Гарячківки 1861-1870 у нас немає, і їх замовили
    в архіві вдруге, хоча обидва томи (спр.17 і 19, 275 і 313 стор.) лежали на диску.

    Замір 2026-08-15: 95 PDF-тек у `data/raw` (періодика й описи вже відсічені
    `_SKIP_SLUGS`), ~4.5 мс на файл проти 16.3 с самого обходу диска.
    ⚠ Не вийшло порахувати (немає бібліотеки, битий файл, тека понад стелю) —
    лишається файловий лік: занижене число краще за нуль, бо нуль читається як
    «на диску нічого немає».
    """
    from nyshporka.cases.walk import scan_dir

    return _count_case_from_scan(scan_dir(d, d.parent, (d.name,), 1))


def _count_case_from_scan(scan: Any) -> tuple[int, int]:
    """Те саме, що `_count_case`, але з уже прочитаної теки (`cases.walk.DirScan`).

    ⏱ Обхід читає теку один раз і вже має лічильники; тут лишається тільки
    логіка «де саме шукати», яка й була суттю функції. Було `iterdir()` з
    `p.is_file()` і `p.suffix` — два системні виклики на кожен кадр.
    """
    from nyshporka.cases.walk import scan_dir

    d = scan.path
    # Кадри — за спільним правилом знаменника (`walk.frame_names`): JPEG/PNG,
    # а тека з самих TIFF теж матеріал, а не гола картка (аудит 29.09.2026).
    imgs, pdfs = scan.n_frames, scan.n_pdf
    pdf_paths: list[Path] = list(scan.pdf_paths)
    # 🔴 Кадри бувають на один шар глибше, і теку з ними видно не всім
    # завантажувачам однаково: `cdiak_download.py` (рушій ARCHIUM — ЦДІАК,
    # ЦДАМЛМ) кладе скани у `<справа>/pages/`, тоді як решта сипле їх у корінь.
    # Обхід лише кореня рахував такій справі нуль кадрів, тобто вона ставала
    # невідрізненною від голої картки опису — рівно та помилка, що вже коштувала
    # повторного замовлення в архіві (див. вище про PDF). Заміряно на ЦДІАК
    # ф.224: 6 справ, 313 кадрів, серед них обидві метрики М'ястківки XVIII ст.
    # (спр.864 і 865) — бібліотека бачила 3 теки з 9.
    # Заглядаємо саме в `pages`, а не рекурсією: у теці справи поруч лежать
    # `_decoded`, кропи й інші похідні, і рекурсія рахувала б їх як кадри.
    if not (imgs or pdfs):
        # 🔴 Порівняння через `normcase`, а не `"pages" in scan.dirs`: на Windows
        # `(d / "pages").is_dir()`, яке тут стояло, знаходило й теку `Pages`, бо
        # файлова система регістронечутлива. Точний збіг рядка тихо втратив би
        # такі теки — тобто справа знову стала б «без кадрів».
        name = next((n for n in scan.dirs
                     if os.path.normcase(n) == os.path.normcase("pages")), None)
        if name is not None:
            sub = scan_dir(d / name, scan.base, (*scan.rel_parts, name),
                           scan.depth + 1)
            imgs, pdfs = sub.n_frames, sub.n_pdf
            pdf_paths = list(sub.pdf_paths)
    if not (imgs or pdfs):
        pdfs = _external_files(d)
    elif pdf_paths and not imgs:
        pdfs = _pdf_pages(pdf_paths) or pdfs
    return imgs, pdfs


def _scan_roots() -> list[Path]:
    """Де шукати теки справ: `data/raw` плюс оголошені корені поза простором.

    🔴 Довго сканувалась лише `data/raw`, і через це скани мусили лежати
    всередині простору. Для дослідника це нормально — він сам будував дерево;
    для людини зі сканами на зовнішньому диску це означало, що заведена справа
    просто не з'являлась ніде, без жодної помилки.

    Корені вже описані в `nyshporka.toml` (`case_roots`) і в
    `Workspace.case_roots()` — саме як «корені, з яких дозволено брати теки
    справ». Тут вони нарешті використовуються за призначенням: зона лишається
    явним переліком, а не «будь-який абсолютний шлях».
    """
    roots: list[Path] = [raw_dir()]
    try:
        from nyshporka.core.workspace import workspace

        # 🔴 Порівнюємо шляхи як Є (з поправкою на регістр), а не `resolve()`:
        # `data/raw` містить junction'и на архівний диск, і резолвінг прирівняв
        # би корінь до його цілі — тобто мовчки викинув би з обходу або сам
        # `data/raw`, або оголошений корінь.
        known = {os.path.normcase(str(raw_dir()))}
        for p in workspace().case_roots():
            key = os.path.normcase(str(p))
            if key not in known:
                known.add(key)
                roots.append(p)
    except Exception:
        # Без простору (тести холодного ядра, виклик поза робочою текою)
        # лишається канонічний корінь — це не привід не зібрати бібліотеку.
        pass
    return [r for r in roots if r.exists()]


#: Ознаки теки, з якої кадри знято свідомо (`cases.collect`: `OFFLOAD_MARKER`,
#: `DROPPED_FIELD`, `COMMONS_PURGE_FIELD`). Копія тут, а не імпорт: `cases`
#: тягне за собою половину пакета, а бібліотеку збирають і без нього.
_OFFLOAD_MARKER = "_offloaded.json"
_FRAMES_GONE_FIELDS = ("pages_dropped", "purged_commons_verified")


def _frames_removed(d: Path, dirs: tuple[str, ...] = ()) -> bool:
    """Тека без кадрів — справа, з якої кадри знято після прочитання чи звірки.

    🔴 Обхід бере лише теки з кадрами, і така справа зникала з бібліотеки
    разом зі своїм паспортом. Справою тоді ставала копія доказів у сторі
    цитат (ті самі ім'я й номер, але без паспорта): ЦДІАК ф.2 — 18 справ, чий
    паспорт каже оп.1, дістали ключ з `_`, а цитування замовнику
    (`_split.json` лежить при паспорті) вело в теку без нього.
    Порожня тека-картка опису такою не є: позначка мусить бути явною.

    Так само явна — маніфест кадрів у бакеті (`_r2_frames.json`): справу взяли
    «лише прогнати», кадри лягли архівами хмари й на диск не приходили. Без
    цього її прогін лишався нерозв'язаним — текст є, а справа «не прочитана».
    """
    from nyshporka.cloud.verify import REMOTE_FRAMES

    if (d / _OFFLOAD_MARKER).is_file() or any((d / s / _OFFLOAD_MARKER).is_file() for s in dirs):
        return True
    if (d / REMOTE_FRAMES).is_file():
        return True
    for name in ("_source.json", "meta.json"):
        f = d / name
        if not f.is_file():
            continue
        try:
            m = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(m, dict) and any(k in m for k in _FRAMES_GONE_FIELDS):
            return True
    return False


def _scan_disk_cases(limit: int | None = None) -> list[tuple[str, int, int]]:
    """Теки коренів справ (1-4 рівні) з зображеннями/PDF → [(шлях, images, pdfs)].

    🔴 Стелі за замовчуванням немає. Доки тут стояло `limit=4000`, великий
    простір мовчки обрізався на 4000 теках із 6800: обхід іде по рівнях, тож
    під стелю потрапляли саме вкладені справи (`anrm/villages/<село>/<тека>`,
    `<джерело>/<парафія>/<вирізка>`), — понад тисяча справ без жодної ознаки
    випадала з бібліотеки, а `cases bind` відмовляв «справи немає» на
    заведеній теці (15.10.2026).

    4-й рівень з'явився з `fsfiles_download.py harvest`: `anrm/villages/<село>/<тека>`
    — одна тека на справу, ім'я за плівкою й кадрами, шифра в `_source.json`.

    Шлях повертається відносним, доки тека лежить у просторі, — щоб простір
    можна було перенести на інший диск чи віддати колезі. Для теки за межами
    простору відносного шляху не існує, тож іде абсолютний; читачі складають
    його як `case_base() / path`, а це на обох платформах віддає сам абсолютний шлях.

    ⏱ Обхід — `cases.walk`, один прохід замість чотирьох `glob`-патернів, кожен
    з яких обходив дерево згори наново. Порядок видачі там відтворено дослівно
    (по рівнях, сортування об'єктами `Path`), бо від нього залежить, які теки
    потраплять під стелю `limit`, — паритет закріплено `tests/test_walk_parity.py`.
    """
    from nyshporka.cases.walk import case_depth, record_cut, scan_dir, walk_root

    out: list[tuple[str, int, int]] = []
    seen: set[Path] = set()
    depth = case_depth()
    cut: list[str] = []

    def on_cut(_: int, below: list[Path]) -> None:
        for d in below:
            try:
                cut.append(str(d.relative_to(case_base())).replace("\\", "/"))
            except ValueError:
                cut.append(str(d).replace("\\", "/"))

    raw_key = os.path.normcase(str(raw_dir()))
    for base in _scan_roots():
        # 🔴 Оголошений корінь може бути сам текою справи: людина показує на
        # «D:/Метрики 1858», а не на теку, що їх містить. Обхід видає лише
        # вміст, тож без цієї перевірки оголошена тека лишалась би невидимою —
        # тобто дія «взяти під облік» тихо не давала б нічого.
        # Для `data/raw` цього не робимо: розкидані там файли — не справа.
        #
        # 🔴 Перевіряється сам корінь, а не його місце в списку. Поки тут стояло
        # `if i`, ознакою «це не data/raw» був індекс 0 — а `_scan_roots()`
        # відсіює неіснуючі теки, і в щойно створеному просторі `data/raw` ще
        # немає. Оголошена тека ставала нульовою й тихо випадала з обробки —
        # тобто вада вражала рівно перший запуск, той самий, де людина показує
        # на свою теку сканів і бачить «✅ взято під облік» над порожньою
        # бібліотекою.
        if os.path.normcase(str(base)) != raw_key and base not in seen:
            root_scan = scan_dir(base, base.parent, (base.name,), 1)
            imgs, pdfs = _count_case_from_scan(root_scan)
            if imgs or pdfs or (root_scan.n_files and _frames_removed(base, root_scan.dirs)):
                seen.add(base)
                out.append((str(base).replace("\\", "/"), imgs, pdfs))
        for scan in walk_root(base, max_depth=depth, skip_slugs=skip_slugs(),
                              on_truncate=on_cut):
            d = scan.path
            if d in seen or d.name.startswith("_"):
                continue
            imgs, pdfs = _count_case_from_scan(scan)
            if imgs or pdfs or (scan.n_files and _frames_removed(d, scan.dirs)):
                seen.add(d)
                # 🔴 без `resolve()`. Тека справи буває junction'ом на
                # архівний диск; резолвінг підмінив би шлях ціллю — і вся
                # прив'язка (прогони, цитати, реєстр) поїхала б на інший
                # рядок без жодної помилки. Це вже ставалось: «косметична»
                # заміна коштувала 35 справ ф.196.
                try:
                    path = str(d.relative_to(case_base()))
                except ValueError:
                    path = str(d)
                out.append((path.replace("\\", "/"), imgs, pdfs))
            if limit is not None and len(out) >= limit:
                return out
    # Лише повний обхід: обірваний стелею `limit` бачив не все дерево.
    if limit is None:
        record_cut(depth, cut)
    return out


# ── fallback-резолвери назв ───────────────────────────────────────────────────

@lru_cache(maxsize=1)
def _wikisource_meta() -> dict[str, Any]:
    try:
        return dict(json.loads(_wikisource_meta_path().read_text(encoding="utf-8")))
    except Exception:
        return {}


@lru_cache(maxsize=1)
def _opys_merged() -> dict[tuple[str, str], dict[str, Any]]:
    """(opys, spr_norm) → row(dict). Опис фонду 315 з Вікіджерел/ukrfamily."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    try:
        with _opys_merged_path().open(encoding="utf-8") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                op = (row.get("opys") or "").strip()
                sp = _norm_spr(row.get("spr"))
                if op and sp:
                    out[(op, sp)] = row
    except Exception:
        pass
    return out


@lru_cache(maxsize=1)
def _master_index() -> dict[tuple[str, str], dict[str, Any]]:
    """(opys, spr) → рядок f315_MASTER_INDEX.tsv (12.8k справ фонду 315).

    ⚠ Колонку `title` ігноруємо — вона генерична («Церковні записи, Подільська
    духовна консисторія (ф. 315), 1795-1920») однакова для всіх 12813 рядків, тобто
    виглядає як опис, але не каже про справу нічого. Цінні: `read_*` (людська звірка
    титулки, 177 справ) і — як останній шанс — FS-метадані (place/record_type), які
    НЕнадійні (див. memory dahmo-f315-opys-full-scrape: FS масово хибно тегає
    адмін-справи «Religious Records»).
    """
    out: dict[tuple[str, str], dict[str, Any]] = {}
    try:
        with _master_index_path().open(encoding="utf-8") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                op = (row.get("opys") or "").strip()
                sp = _norm_spr(row.get("spr"))
                if op and sp:
                    out[(op, sp)] = row
    except Exception:
        pass
    return out


@lru_cache(maxsize=1)
def _klirovi_index() -> dict[str, Any]:
    """spr → рядок klirovi_index.tsv (курований індекс клірових відомостей ф.315)."""
    out: dict[str, dict[str, Any]] = {}
    try:
        with _klirovi_index_path().open(encoding="utf-8") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                sp = _norm_spr(row.get("spr"))
                if sp:
                    out[sp] = row
    except Exception:
        pass
    return out


_F904_ROW_RE = re.compile(
    r"^\|\s*\*{0,2}([^|*]+?)\*{0,2}\s*\|\s*\*{0,2}(\d{4})\s*[–-]\s*(\d{4})\*{0,2}\s*\|"
    r"\s*\*{0,2}спр\.(\d+)\*{0,2}")
_F904_PART = {"Н": "народження", "Ш": "шлюби", "С": "смерті"}


@lru_cache(maxsize=1)
def _davo_f904_catalog() -> dict[str, Any]:
    """spr → {part, year_from, year_to} з людського каталогу ДАВО ф.904 оп.24
    (М'ястківська Свято-Благовіщенська ц.). Рядки виду `| Н | 1876-1885 | спр.53 |`."""
    out: dict[str, dict[str, Any]] = {}
    try:
        for line in _davo_f904_catalog_path().read_text(encoding="utf-8").splitlines():
            m = _F904_ROW_RE.match(line.strip())
            if not m:
                continue
            part, yf, yt, spr = m.groups()
            sp = _norm_spr(spr)
            if sp and sp not in out:
                out[sp] = {"part": part.strip(), "year_from": int(yf), "year_to": int(yt)}
    except Exception:
        pass
    return out


# `| 80 | 1043 | 1854 | ревізькі казки (IX рев.), однодворці | Ольгопільський | 1067 | …`
_D226_ROW_RE = re.compile(
    r"^\|\s*(\d+)\s*\|\s*\*{0,2}(\d+)\*{0,2}\s*\|\s*\*{0,2}([^|*]*?)\*{0,2}\s*\|"
    r"\s*\*{0,2}([^|]+?)\*{0,2}\s*\|\s*\*{0,2}([^|*]*?)\*{0,2}\s*\|")


@lru_cache(maxsize=1)
def _dahmo_226_catalog() -> dict[str, Any]:
    """spr → {opys, year, type, uezd} з курованого CATALOG.md ф.226
    (Подільська казенна палата — ревізькі казки; таблиця ведеться вручну).

    Ключ — лише справа: ім'я теки `spr-1043` опису не несе, а каталог знає що це
    оп.80 → звідти ж і уточнюємо шифру (інакше показували б «226-1043»).

    ⚠️ Парсимо лише секцію «Наявне в нас»: у файлі три таблиці з різними колонками
    (`inv|spr|рік|тип|повіт|…`, `inv|spr|рік|вміст|стан`, `inv|spr|в описі|реальний
    вміст|вердикт`) — без цієї межі рядки пізніших таблиць лізуть у поле «тип».
    """
    out: dict[str, dict[str, Any]] = {}
    try:
        in_section = False
        for line in _dahmo_226_catalog_path().read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if s.startswith("##"):
                in_section = s.startswith("## Наявне в нас")
                continue
            if not in_section:
                continue
            m = _D226_ROW_RE.match(s)
            if not m:
                continue
            inv, spr, year, typ, uezd = (g.strip() for g in m.groups())
            sp, op = _norm_spr(spr), _norm_spr(inv)
            if sp and op and typ and typ != "тип":
                out[sp] = {"opys": op, "year": _to_int(year), "type": typ, "uezd": uezd}
    except Exception:
        pass
    return out


# хвіст опису archium дублює вже наявні поля: «…, 27.10.1881-18.12.1882, 244 арк.»
_ARCHIUM_TAIL_RE = re.compile(r"\s*,\s*\d{2}\.\d{2}\.\d{4}\s*[–-]?\s*(?:\d{2}\.\d{2}\.\d{4})?"
                              r"(?:\s*,\s*\d+\s*арк\.?)?\s*$")
_ARCHIUM_SHEETS_RE = re.compile(r"\s*,\s*\d+\s*арк\.?\s*$")
# «Церква, с. Зеленці, Проскурівського повіту» → населений пункт із опису
_SETTLEMENT_RE = re.compile(r"(?:^|,\s*)((?:с|м|смт|сщ|м-ко)\.?\s+[^,]{2,80})", re.IGNORECASE)
# «м. Ольгопіль Ольгопільського повіту Подільської губернії» → без губернії (шум у списку)
_GUB_TAIL_RE = re.compile(r"\s+\S+ої\s+губернії.*$", re.IGNORECASE)


# Жанр-маркери справи книгою записів. Без них типи не вгадуємо: описи прокурорських
# фондів рясніють «смерті», «ревізії», «віросповідання» у слідчому, а не метричному
# сенсі — і 10 карних справ падало у фільтр «смерті» поруч із метричними книгами.
_ARCHIUM_GENRE = ("метрич", "метрик", "сповідальн", "сповідн", "исповед",
                  "ревізьк", "ревизск", "казк", "кліров", "клирови", "посімейн")


def _archium_desc(row: dict[str, Any]) -> dict[str, Any]:
    """Рядок cases.tsv → поля опису для CaseEntry (title/роки/місце)."""
    desc = (row.get("description") or "").strip()
    for rx in (_ARCHIUM_TAIL_RE, _ARCHIUM_SHEETS_RE):
        desc = rx.sub("", desc).strip()
    fond_title = (row.get("fond_title") or "").strip()
    title = desc or f"{fond_title} — {(row.get('case_no') or '').strip()}".strip(" —")
    years = re.findall(r"\b(1[6-9]\d{2}|20\d{2})\b", row.get("date") or "")
    ms = _SETTLEMENT_RE.search(desc) or _SETTLEMENT_RE.search(fond_title)
    return {"title": title, "doc_type": "",
            "year_from": int(years[0]) if years else None,
            "year_to": int(years[-1]) if years else None,
            "place": _GUB_TAIL_RE.sub("", ms.group(1)).strip() if ms else "",
            "desc_source": "archium_catalog",
            "rtypes_final": None if any(g in desc.lower() for g in _ARCHIUM_GENRE) else []}


def _strip_links(text: Any) -> str:
    """Прибрати `[[PL-місце]]`-лінки з поля сайдкара («Назва села … — [[PL-місце]]»).

    `covers`/`place` буває й списком сіл — скіл `share-case` велить писати
    `covers` саме так (ЦДІАК 224-3-126: чотири села). Список з'єднується через «; »;
    доки його подавали в `re.sub` як є, `cases build` падав на першій такій
    справі й не вносив у реєстр жодної наступної (відгук №33).
    """
    if isinstance(text, (list, tuple)):
        text = "; ".join(s for s in (_strip_links(x) for x in text) if s)
    elif not isinstance(text, str):
        text = str(text) if text is not None else ""
    t = re.sub(r"\[\[[^\]]*\]\]", "", text)
    return re.sub(r"\s+", " ", t).strip().rstrip("—-–").strip()


def _genitive(uezd: str) -> str:
    """Назва повіту в родовий: «Ольгопільський» → «Ольгопільського».

    Усі повіти в індексах — прикметники на -ський/-цький (klirovi_index.tsv тримає
    їх у називному), тож правило -ий → -ого покриває всі.
    """
    return uezd[:-2] + "ого" if uezd.endswith("ий") else uezd


def _clean_wiki(text: str) -> str:
    """Прибрати вікі-розмітку [[File:…]]/[[Категорія:…]]/[[…]] і зайві пробіли."""
    text = re.sub(r"\[\[[^\]]*\]\]", " ", text or "")
    text = re.sub(r"[{}|]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


_HARVEST_YEAR_RE = re.compile(r"\b(1[6-9]\d\d)\b")


def _harvest_desc(m: dict[str, Any], single_case: bool = False) -> dict[str, Any] | None:
    """Опис теки `fsfiles harvest` з полів покажчика дзеркала. None якщо їх нема."""
    sod = (m.get("soderzhanie") or "").strip()
    village = (m.get("village") or "").strip()
    listy = (m.get("listy") or "").strip()
    if not (sod or village):
        return None
    years = sorted({int(y) for y in _HARVEST_YEAR_RE.findall(sod)})
    frames = (m.get("frame_range_on_disk") or m.get("frames_taken") or "").strip()
    bits = [b for b in (village, sod) if b]
    title = " — ".join(bits)
    if frames:
        title += f" (кадри {frames})"
    # Плівка на кілька справ ключа не дістає (`_case_from_sheet_index`), тож єдине
    # місце, де видно її склад — назва. Без цього матеріал спр.306-309 виглядав би
    # у каталозі як безіменна тека, і «справи на диску немає» було б неправдою.
    cases = []
    for it in (m.get("sheet_index") or []):
        got = _parse_delo(it.get("delo")) if isinstance(it, dict) else None
        if got and got not in cases:
            cases.append(got)
    if len(cases) > 1 and not single_case:
        fond = cases[0][0]
        same_fond = all(c[0] == fond for c in cases)
        listed = ", ".join(f"{c[1] or '?'}-{c[2]}" if same_fond else f"{c[0]}-{c[1] or '?'}-{c[2]}"
                           for c in cases[:8])
        more = f" +{len(cases) - 8}" if len(cases) > 8 else ""
        title = (f"плівка на {len(cases)} справ: "
                 + (f"ф.{fond} оп." if same_fond else "") + listed + more
                 + (f" — {title}" if title else ""))
    return {"title": title[:300], "place": village,
            "year_from": years[0] if years else None,
            "year_to": years[-1] if years else None,
            "listy": listy}


def _fallback_name(rel_path: str, key_parts: tuple[Any, ...] | None) -> dict[str, Any]:
    """Назва теки без канону: _source.json → wikisource → opys_tsv → код."""
    d = case_base() / rel_path
    stub: dict[str, Any] | None = None   # роки з сайдкара без назви, див. нижче
    # 1) сайдкар у теці — писаний руками, найточніший опис поза каноном.
    #    дві конвенції: `_source.json` (shifra/record_type/frames) і `meta.json`
    #    (archive/fond/inv/doc_type/place/folios — 18 тек). Читаємо обидві.
    for name in ("_source.json", "meta.json"):
        src = d / name if d.is_dir() else None
        if not (src and src.exists()):
            continue
        try:
            m = json.loads(src.read_text(encoding="utf-8"))
        except Exception:
            continue
        title = (m.get("title") or "").strip()
        # формат гуляє: одні сайдкари пишуть year_from/year_to, інші — `year`;
        # місце буває у `place` або `covers` (spr-6739 vs spr-8676)
        yf = _to_int(m.get("year_from")) or _to_int(m.get("year"))
        yt = _to_int(m.get("year_to")) or yf
        if not yf:
            # четверта конвенція сайдкара — суцільний рядок `dates` («1847-1848»,
            # «21.09.1845–1850»). Так пише сайдкар, складений при читанні титулки
            # оком, тож роки в ньому найточніші з наявних. Доки гілки не було,
            # 43 справи лежали в реєстрі без років, маючи їх у сайдкарі (ф.196
            # кріпосні акти, ф.241 інвентарі, ЦДІАК ф.224) — тобто фільтр `--year`
            # не бачив саме тих справ, які людина вже прочитала.
            yf, yt = _years_span(m.get("years") or m.get("dates"))
        harvest = None
        if not title:
            # сайдкар `harvest` (fsfiles) `title` не має — опис лежить у полях
            # покажчика дзеркала: `soderzhanie` (англійська анотація FS з роком),
            # `village`, `listy` (діапазон кадрів). Без цієї гілки справа лишалась
            # безіменною в каталозі, хоч шифра з `delo` вже читалась.
            # `key_parts` != None означає, що тека все-таки звелась до однієї справи
            # (вирізка `harvest` під неї) — тоді перелік справ плівки в назві зайвий
            harvest = _harvest_desc(m, single_case=key_parts is not None)
            if harvest is None:
                # 🔴 Сайдкар без назви (титулку ще не читали) — але роки, місце й
                # письмо в ньому вже є. Доки тут стояв голий `continue`, разом із
                # назвою відкидались і роки: справа падала аж у гілку `code` і
                # ставала в реєстрі беззнаменниковою (ф.196 спр.1506, 11782, 13889,
                # 14627, 2-64, 8-712 — усі з `dates` у сайдкарі). Тримаємо роки як
                # залишок і віддаємо в кінці, якщо назви не дасть жодне інше джерело.
                if yf and stub is None:
                    stub = {"title": "",
                            "doc_type": (m.get("record_type")
                                         or m.get("doc_type") or "").strip(),
                            "year_from": yf, "year_to": yt,
                            "place": _strip_links(m.get("place")
                                                  or m.get("covers") or ""),
                            "desc_source": ("source_json" if name == "_source.json"
                                            else "meta_json")}
                continue
            title = harvest["title"]
        if harvest:
            yf, yt = yf or harvest["year_from"], yt or harvest["year_to"]
        delo = _parse_delo(m.get("delo")) if not (m.get("shifra") or "").strip() else None
        return {"title": title,
                "doc_type": (m.get("record_type") or m.get("doc_type") or "").strip(),
                "year_from": yf, "year_to": yt,
                "place": _strip_links(m.get("place") or m.get("covers")
                                      or (harvest or {}).get("place") or ""),
                "shifra_hint": (m.get("shifra") or "").strip(),
                # Різниця в одну літеру імені поля коштувала ключа без опису:
                # тека `spr-33` у ДАВіО ф.904 несе 904-30-33 (юдейська книга
                # Жабокрича), а 904-24-33 — Вільшанка; під спільним ключем це
                # або перезапис, або тихе змішування двох різних книг (пор.
                # `case-key-needs-opys-anrm-f211`). Імена поля — `_sidecar_opys`.
                "opys_hint": _sidecar_opys(m) or (delo[1] if delo else None),
                "desc_source": "source_json" if name == "_source.json" else "meta_json"}
    # ДАХмО archium — офіційний опис справи з краулу каталогу (найточніше поза каноном)
    if _ARCHIUM_SLUG in re.split(r"[\\/]+", rel_path):
        m = _ARCHIUM_DIR_RE.match(Path(rel_path).name)
        row = _archium_cases().get(m.group(1)) if m else None
        if row:
            return _archium_desc(row)

    # ДАХмО ф.226 — курований CATALOG.md (ревізькі казки однодворців)
    if key_parts and key_parts[0] == "DAHMO" and key_parts[1] == "226":
        c = _dahmo_226_catalog().get(key_parts[3])
        if c:
            uezd = c["uezd"].strip()
            place = f"{uezd} повіт" if uezd and uezd != "—" else ""
            title = c["type"][0].upper() + c["type"][1:]
            if place:
                title += f" — {_genitive(uezd)} повіту"
            return {"title": title, "doc_type": c["type"], "year_from": c["year"],
                    "year_to": c["year"], "place": place, "opys_hint": c["opys"],
                    "desc_source": "catalog_md"}

    # ДАВО ф.904 оп.24 — людський каталог М'ястківської Свято-Благовіщенської ц.
    if key_parts and key_parts[0] in ("DAVIO", "DAVO") and key_parts[1] == "904" \
            and (key_parts[2] or "") == "24":
        c = _davo_f904_catalog().get(key_parts[3])
        if c:
            part = _F904_PART.get(c["part"].split()[0], c["part"])
            okr = " (окружний том)" if "окр" in c["part"] else ""
            return {"title": f"Метрична книга Свято-Благовіщенської церкви м-ка "
                             f"М'ястківка — {part}{okr}",
                    "doc_type": part, "year_from": c["year_from"], "year_to": c["year_to"],
                    "place": "М'ястківка, Ольгопільський пов.", "desc_source": "davo_catalog"}

    # фонд 315: клірові-індекс → людська звірка титулки → wikisource → опис-TSV → FS-мета
    if key_parts and key_parts[0] == "DAHMO" and key_parts[1] == "315":
        opys, spr = key_parts[2] or "1", key_parts[3]
        kl = _klirovi_index().get(spr)
        if kl and (kl.get("uezd") or "").strip():
            uezd = kl["uezd"].strip()
            leaves = (kl.get("leaves") or "").strip()
            return {"title": f"Клірові відомості церков {_genitive(uezd)} повіту"
                             + (f" ({leaves} арк.)" if leaves else ""),
                    "doc_type": "клірові", "year_from": _to_int(kl.get("year")),
                    "year_to": _to_int(kl.get("year")),
                    "place": f"{uezd} повіт", "desc_source": "klirovi_index"}
        mi = _master_index().get((opys, spr))
        if mi:
            # людська звірка титулки — найнадійніше поза каноном
            note = (mi.get("read_note") or "").strip().lstrip("—").strip()
            village = (mi.get("read_village") or "").strip().strip("—").strip()
            rtypes = (mi.get("read_types") or "").strip()
            if note or village:
                title = note or f"{village} — {rtypes}".strip(" —")
                return {"title": title, "doc_type": rtypes,
                        "year_from": _to_int(mi.get("read_span")) or _to_int(mi.get("year_from")),
                        "year_to": _to_int(mi.get("year_to")),
                        "place": village or (mi.get("place") or "").strip(),
                        "desc_source": "fs_titleread"}
        wk = _wikisource_meta().get(f"{opys}-{spr}")
        if wk:
            title = _clean_wiki(wk.get("title") or "")
            dt = (wk.get("doc_type") or "").strip()
            if title or dt:
                return {"title": title or f"{dt} ({wk.get('year','')})".strip(),
                        "doc_type": dt, "year_from": _to_int(wk.get("year")),
                        "year_to": None, "place": "", "desc_source": "wikisource"}
        row = _opys_merged().get((opys, spr))
        if row and (row.get("title") or "").strip():
            return {"title": row["title"].strip(), "doc_type": "",
                    "year_from": _to_int(row.get("year_from")),
                    "year_to": _to_int(row.get("year_to")), "place": "",
                    "desc_source": "opys_tsv"}
        # останній шанс — FS-метадані. Позначаємо «FS-індекс», бо тип/місце не звірені
        # з титулкою, і FS часто помиляється (адмін-справи тегає «Religious Records»).
        if mi and ((mi.get("place") or "").strip() or (mi.get("record_type") or "").strip()):
            place = (mi.get("place") or "").strip()
            rt = (mi.get("record_type") or "").strip()
            return {"title": f"FS-індекс (не звірено з титулкою): {rt or '?'}"
                             + (f" — {place}" if place else ""),
                    "doc_type": "", "year_from": _to_int(mi.get("year_from")),
                    "year_to": _to_int(mi.get("year_to")), "place": place,
                    "desc_source": "fs_master"}
    return stub or {"title": "", "doc_type": "", "year_from": None, "year_to": None,
                    "place": "", "desc_source": "code"}


def _years_span(v: Any) -> tuple[int | None, int | None]:
    """«1861-1870» або «1857-1866, 1869-1873» → (1861, 1870) / (1857, 1873).

    Третя конвенція сайдкара, крім `year_from/year_to` і `year`: суцільний рядок
    років. Так пише `_source.json` справ, знятих із Wikimedia Commons, де роки
    стоять просто в назві файла. Без розбору такі справи лежали в реєстрі без
    років узагалі, тобто фільтр `--year` їх не бачив жодного разу — а це саме ті
    справи, які качаються безкоштовно й у яких шукають прогалину десятиліття.

    ⚠ Повертається обвідна, а не покриття: «1857-1866, 1869-1873» дасть
    (1857, 1873), хоча 1867-68 у книзі немає. Для фільтра «може містити рік X»
    це правильна семантика (краще показати зайве, ніж сховати потрібне), але
    вважати обвідну доказом покриття не можна — точні роки в назві справи.
    """
    years = sorted({int(y) for y in _HARVEST_YEAR_RE.findall(str(v or ""))})
    return (years[0], years[-1]) if years else (None, None)


def _to_int(v: Any) -> int | None:
    try:
        return int(str(v).strip()[:4])
    except (TypeError, ValueError):
        return None


#: Мова в сайдкарі → письмо. Кириличні й латинописні мови діловодства
#: Правобережжя: до 1830-х польська/латина, далі російська.
_LANG_SCRIPT = {"ru": "cyrillic", "uk": "cyrillic", "cs": "cyrillic",
                "pl": "latin", "la": "latin", "lat": "latin", "de": "latin"}
_SCRIPT_ALIASES = {
    "cyrillic": "cyrillic", "cyr": "cyrillic", "кирилиця": "cyrillic",
    "кириллица": "cyrillic", "ru": "cyrillic", "рос": "cyrillic",
    "latin": "latin", "lat": "latin", "латинка": "latin", "латиниця": "latin",
    "pl": "latin", "пол": "latin",
    "mixed": "mixed", "мішане": "mixed", "змішане": "mixed", "both": "mixed",
}


def _sidecar_script(rel_path: str | None) -> tuple[str, list[str]]:
    """Письмо й мови справи з сайдкара — зафіксовані людиною, не вгадані.

    Чому не самої евристики: `routers.htr._guess_script` судить із жанру й років,
    і на тримовних фондах це принципово ненадійно — ДАВіО ф.474 має російську
    рамку, латинські обляти актів XVIII ст. і польські контракти в одній книзі
    (спр.115 узагалі польськомовна, чого опис не згадує). Такі справи вимагають
    двох прогонів різними рушіями, і сказати це може лише той, хто бачив аркуші.

    Приймаємо і `script`, і `langs`/`lang`: якщо вказані лише мови, письмо
    виводимо з них (кілька різних → `mixed`).
    """
    if not rel_path:
        return "", []
    d = case_base() / rel_path
    if not d.is_dir():
        return "", []
    for name in ("_source.json", "meta.json"):
        p = d / name
        if not p.exists():
            continue
        try:
            m = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        raw_langs = m.get("langs") or m.get("lang") or m.get("languages") or []
        if isinstance(raw_langs, str):
            raw_langs = [x.strip() for x in re.split(r"[,;/]+", raw_langs) if x.strip()]
        langs = [str(x).strip().lower() for x in raw_langs if str(x).strip()]
        script = _SCRIPT_ALIASES.get(str(m.get("script") or "").strip().lower(), "")
        if not script and langs:
            got = {_LANG_SCRIPT.get(x) for x in langs} - {None}
            script = (got.pop() or "") if len(got) == 1 else ("mixed" if got else "")
        if script or langs:
            return script, langs
    return "", []


# ── визначення типу запису з тексту (лише для справ без канонічних record_types) ──
# Канон дає нормалізовані типи напряму; решта описів (wikisource/_source.json/опис-TSV)
# — вільний текст, тож без цього фільтр «шлюби» не бачив би пів курованої черги.
_RTYPE_HINTS: list[tuple[str, tuple[str, ...]]] = [
    ("birth", ("народж", "рождени", "родившихся", "хрещ", "крещ")),
    ("marriage", ("шлюб", "брак", "бракосочет", "вінчан")),
    ("death", ("смерт", "умерших", "померл")),
    ("confession", ("сповід", "исповед", "сповідальн")),
    ("revision", ("ревіз", "ревизск", "ревизьк", "посімейн", "посемейн", "сказк",
                  "семейный рекрут", "семейные рекрут", "сімейний рекрут", "сімейні рекрут")),
    ("clergy_list", ("кліров", "клиров")),
    # Відомості, а не будь-що єпархіальне: «метричні книги Подільської єпархії»
    # чи «звіт єпархіального архітектора» газетою не є (`_GAZETTE`).
    ("gazette", (" вид-газета ",)),
    ("marriage_search", ("обшук", "обыск", "обиск")),
    ("directory", ("календар", "месяцеслов", "місяцеслов", "памятная книжка",
                   "пам'ятна книжка", "памятн книжк", "пам'ятн книжк")),
    ("court", ("судов", "судебн", "суду", "суда ")),
    # Без голого «станов»: воно сидить у «постанові» й «установі».
    ("estate", ("дворян", "шляхт", "родовідн", "родословн", "приписк",
                "станові справ", "станова справ", "станових справ",
                "про походж", "о происхожд")),
    ("visitation", ("візитац", "визитац", "wizyt")),
    ("inventory", ("інвентар", "инвентар", "inwentar")),
    # Без голого «перепис»: воно сидить у «переписці» консисторії.
    ("census", ("перепис насел", "перепис жител", "перепись", "переписн")),
    ("service_record", ("формуляр", "послужн")),
    # Радянські справи. Без голого «протокол»: протокол допиту лежить у кожній
    # кримінальній справі, а голе «справ» — у кожній назві. Без голих
    # «кримінальн»/«уголовн»/«слідч»: так зветься й дореволюційна справа
    # судової палати 1856 р., а «справою репресованого» вона не є. Без голого
    # «виконком»: метрична книга ЗАГС «при сільському виконкомі» — не протокол.
    ("repression", ("репрес", "архівно-кримінальн", "архивно-уголовн",
                    "архівно-слідч", "архивно-следствен", "нквс", "нквд", "огпу")),
    ("filtration", ("фільтрац", "фильтрац")),
    ("protocol", ("протоколи засідан", "протокол засідан", "протоколы заседан",
                  "протокол заседан")),
    ("personnel", ("особов справ", "особова справ", "особові справ",
                   "личное дело", "личные дела", "личных дел")),
    ("book", ("книга пам'яті", "книга памяті", "книга памяти", "мартиролог",
              "список виборц", "списки виборц", "избирател")),
]

#: Конкретніший тип прибирає ширший, який стоїть у тій самій назві: справа
#: репресованого має і «суд», і «протокол допиту», фільтраційна — «слідчі»
#: матеріали. Без цього два типи давали картці порожній жанр.
_NARROWER = {"repression": ("court", "protocol", "personnel"),
             "filtration": ("repression", "personnel"),
             # Клірова відомість сама містить послужні списки причту.
             "clergy_list": ("service_record",)}

#: Шлюбний обшук — не шлюб: вінчання там ще немає, є перевірка, чи можна
#: вінчати. Слово «шлюбний» поруч з обшуком інакше дописує книзі ще й
#: `marriage`, і два типи не дають картці жодного коду.
_SEARCH_PHRASE = re.compile(r"(?:шлюбн|брачн|бракосочетальн)\w*\s+(?:обшук|обыск|обиск)\w*")

#: Довідник єпархії («Памятная книжка Подольской епархии») — не відомості,
#: хоч «єпарх» у назві й стоїть.
_NOT_GAZETTE_IF = ("directory",)

_GAZETTE = re.compile(r"[єе]парх\w*\s+(?:в[іеѣ]дом|изв[еѣ]ст|вісник|вестник|вѣстник)\w*")

_NOT_REVISION = re.compile(r"ревізійн\w*|ревизионн\w*")

#: Корінь ознаки стоїть у назві, але говорить не про вид справи (30.12.2026):
#: «віросповідання» — не сповідь, «принявшего святое крещение» — не запис про
#: хрещення, «с. Дворянська Терешка» — не дворянська справа, «ссуда» — не суд.
#: Вирізаються самі слова, а не звужуються ознаки до межі слова: у назвах
#: трапляється «про_народження_» й «1904народження», і межа їх загубила б.
_NOT_TYPE = re.compile("|".join((
    r"(?:приня|прийня|прийма|восприя)\w*\s+(?:\w+\s+){0,2}?(?:крещ|хрещ)\w*",
    r"(?:(?<=\bне)|(?<=\bново)|(?<=\bвы)|(?<=\bви)|(?<=\bпере))(?:крещ|хрещ)\w*",
    r"(?:хрещат|крещат)\w*",
    r"\b(?:с\.|сл\.|сел\w\b|слобод\w*|хут\w*\.?|станиц\w*)\s*(?:хрещ|крещ|дворянс[кь]|судов)\w*",
    r"дворянск\w+\s+терешк\w*",
    r"незаконно(?:рожд|народж)\w*",
    r"(?:вбивств|убивств|удушен|задушен|труп)\w*\s+(?:\w+\s+){0,2}?новонародж\w*",
    r"(?:веро|вѣро|ино)исповед\w*|(?:віро|іно)сповід\w*",
    r"исповедани[яюей]\w*|міністерств\w*\s+сповідань",
    r"перевіз\w*",
    r"смертельн\w*|\w+смертн\w*|насмерть|смертн\w+\s+(?:убийств|приговор|кар|казн|вирок)\w*",
    r"забракова\w*|браковск\w*|браківськ\w*|за\s+браком",
    r"\b[сп]о?с+уд\w*",
)))

#: Справу названо самим видом документа: він і є видом, а стан, єпархія чи
#: село в тій самій назві — лише про кого вона й звідки. Називний відмінок
#: навмисно: «виписка з метричних книг» і «по ревизским сказкам» — не вони.
_METRIC_HEAD = re.compile(
    r"(?<!про )(?<!за )(?<!на )(?:метрична книга|метричні книги|книга метричн|метричні записи"
    r"|метрическая книга|метрические книги|книга метрическ|метрические записи)")
_REVISION_HEAD = re.compile(
    r"(?:ревизск(?:ая|ие|ія)|ревізьк(?:а|і))\s+(?:\w+\s+)?с?казк")
_HEAD_DROPS = {"metric": ("estate", "gazette", "court", "revision"),
               "revision": ("estate", "court")}

#: Приписка до стану: «о причислении к астраханскому мещанству».
_ESTATE_ENTRY = re.compile(
    r"(?:причислен|зачислен(?!\w*\s+[ву]\s+рекрут)|перечислен|приписк|приписан|зарахуван)\w*\s+(?:[\w-]+,?\s+){0,5}?"
    r"(?:м[еі]щан|куп[еі]ч|купц)\w*")

#: Рекрутський чи призовний список — сам документ. Голе «рекрутское
#: присутствие» не годиться: це установа, що стоїть перед назвою будь-якої
#: своєї справи.
_DRAFT_LIST = re.compile(
    r"(?:рекрутс|призывн|призовн)\w*\s+(?:\w+\s+)?(?:спис|роспис|розпис|книг)"
    r"|(?:спис|роспис|розпис)\w*\s+(?:\w+\s+)?(?:рекрут(?!с)|призовник|призывник|новобран)")


def _infer_record_types(*texts: str) -> list[str]:
    """Евристика типів із назви/типу документа. Порожньо — якщо нічого не впізнали."""
    blob = " ".join(t for t in texts if t).lower()
    if not blob:
        return []
    # «Ревізійна комісія» — установа, а не ревізькі казки: ознака «ревіз»
    # інакше записує її протоколи в перепис.
    blob = _NOT_REVISION.sub(" ", blob)
    blob = _SEARCH_PHRASE.sub(" обшук ", blob)
    blob = _GAZETTE.sub(" вид-газета ", _NOT_TYPE.sub(" ", blob))
    out = [code for code, keys in _RTYPE_HINTS if any(k in blob for k in keys)]
    revision = bool(_REVISION_HEAD.search(blob))
    if revision:
        out = [c for c in out if c not in _HEAD_DROPS["revision"]]
        # «Ревизские сказки о крещёных татарах» — не записи про хрещення.
        if "birth" in out and not re.search(r"народж|рождени|родивш", blob):
            out.remove("birth")
    elif _METRIC_HEAD.search(blob):
        out = [c for c in out if c not in _HEAD_DROPS["metric"]]
    if not {"revision", "estate"} & set(out) and _ESTATE_ENTRY.search(blob):
        out.append("estate")
    # Посімейний рекрутський список — посімейний; виписка з метрик для
    # призовного списку — метрика.
    if (not revision and "service_record" not in out and _DRAFT_LIST.search(blob)
            and not re.search(r"с[еі]мейн|метрич|метрик", blob)):
        out = [*(c for c in out if c != "revision"), "service_record"]
    if any(c in out for c in _NOT_GAZETTE_IF) and "gazette" in out:
        out.remove("gazette")
    for narrow in ("filtration", "repression", "clergy_list"):
        if narrow in out:
            out = [c for c in out if c not in _NARROWER[narrow]]
    # «Н+Ш+С» / «Н, Ш, С» — стисла нотація зведеної метрики
    if re.search(r"\bн\s*[+,/]\s*ш\s*[+,/]\s*с\b", blob):
        out = list(dict.fromkeys([*out, "birth", "marriage", "death"]))
    # «метрична книга» без уточнення частини = усі три частини
    if not out and ("метрич" in blob or "метрик" in blob):
        out = ["birth", "marriage", "death"]
    return out


# ── канон ─────────────────────────────────────────────────────────────────────

_REF_OPYS_RE = re.compile(rf"(?:Опис|оп\.?)\s*({_ck.OPYS_NUMBER})", re.IGNORECASE)


def _opys_from_ref(ref: str | None) -> str | None:
    """Опис із `repository_ref` («…, Опис 1, Справа 8433») — авторитетніше за id."""
    m = _REF_OPYS_RE.search(ref or "")
    return m.group(1) if m else None


_REF_SPR_RE = re.compile(r"(?:Справа|спр\.?)\s*(\d+)\s*-?\s*([^\W\d_])(?![^\W\d_])",
                         re.IGNORECASE)


def _spr_from_ref(ref: str | None, spr: str) -> str:
    """Літерний індекс справи з `repository_ref`, коли id його загубив.

    🔴 id канону без літери при «Справа 199-А» в `repository_ref` давав ключ
    `CDIAK/127/199` — справу без літери, якої в описі немає. Той самий ключ
    дістали прогони, і пакувальник не знаходив ні теки кадрів, ні паспорта.
    Літера береться лише тоді, коли номер у `repository_ref` той самий.
    """
    m = _REF_SPR_RE.search(ref or "")
    if not m or m.group(1) != str(spr):
        return spr
    return str(_norm_spr(f"{m.group(1)}{m.group(2)}"))


def _source_to_entry(src: Source) -> CaseEntry | None:
    """Канонічне джерело → CaseEntry (тільки якщо id парситься як справа)."""
    parsed = parse_source_id(src.id)
    if not parsed:
        return None
    repo, fond, opys, spr = parsed
    spr = _spr_from_ref(src.repository_ref, spr)
    opys = opys or _opys_from_ref(src.repository_ref) or default_opys(repo, fond)
    key = _mk_key(repo, fond, spr, opys)
    if not key:
        return None
    years = [c.year_from for c in src.coverage if c.year_from]
    years_to = [c.year_to or c.year_from for c in src.coverage if (c.year_to or c.year_from)]
    rtypes: list[str] = []
    place = parish = None
    for c in src.coverage:
        for rt in c.record_types:
            if rt not in rtypes:
                rtypes.append(rt)
        if not place:
            place = (c.settlements[0] if c.settlements else None) or c.parish or c.region
        if not parish:
            parish = c.parish
    raw = (src.raw_path or "").strip() or None
    rel = raw.replace("\\", "/").rstrip("/") if raw else None
    return CaseEntry(
        key=key, repo=repo, repo_label=_REPO_LABEL.get(repo, repo),
        fond=fond, opys=opys, spr=spr,
        shifra=_shifra(repo, fond, opys, spr),
        title=src.title.strip(), year_from=min(years) if years else None,
        year_to=max(years_to) if years_to else None,
        doc_type=_rtypes_label(rtypes), record_types=rtypes,
        place=place or "", parish=parish,
        raw_path=rel, source_id=src.id, desc_source="canonical",
        tag=_tag_from_path(rel) if rel else f"{fond}-{opys or '1'}-{spr}",
    )


def _shifra(repo: str | None, fond: str | None, opys: str | None,
            spr: str | None) -> str:
    """Шифра справи для показу (`casekey.show_shifra`): ключ латинський, а
    шифра кириличного архіву — кирилицею, як в описі: «ДАХмО 227-5доп-291»,
    не «227-5dop-291». Ця шифра їде в маніфести пулу й на картку справи."""
    return _ck.show_shifra(_REPO_LABEL.get(repo or "", repo or ""), fond, opys, spr)


def _rtypes_label(rtypes: list[str]) -> str:
    """Стислий людський тип: народж./шлюб/смерть → «Н+Ш+С», решта — підписи."""
    if not rtypes:
        return ""
    metric = [r for r in rtypes if r in ("birth", "marriage", "death")]
    other = [r for r in rtypes if r not in ("birth", "marriage", "death")]
    parts = []
    if metric:
        parts.append("+".join({"birth": "Н", "marriage": "Ш", "death": "С"}[r]
                              for r in ("birth", "marriage", "death") if r in metric))
    parts.extend(_RTYPE_LABEL.get(r, r) for r in other)
    return ", ".join(parts)


def _tag_from_path(rel: str) -> str:
    return Path(rel).name if rel else ""


# ── scan_targets (курована черга §9) ──────────────────────────────────────────

def _load_curated() -> dict[str, dict[str, Any]]:
    """rel-path → {group, why, tag, expected} з scan_targets.json (для позначки 🎖)."""
    out: dict[str, dict[str, Any]] = {}
    try:
        data = json.loads(scan_targets_path().read_text(encoding="utf-8"))
    except Exception:
        return out
    for t in data.get("targets", []):
        rel = str(t.get("path", "")).replace("\\", "/").rstrip("/")
        if rel:
            out[rel] = t
    return out


# ── build ─────────────────────────────────────────────────────────────────────

def _same_case(by_rfs: dict[tuple[str, str, str], list[CaseEntry]], repo: str,
               fond: str, opys: str | None, spr: str) -> CaseEntry | None:
    """Запис бібліотеки тієї самої справи: той самий архів, фонд, справа й опис.

    Опис теки — названий або, коли тека мовчить, опис за замовчуванням фонду.
    Йому підходить запис того самого опису або єдиний запис, чий опис
    невідомий. 🔴 Запис ІНШОГО опису — ніколи, навіть єдиний: тека
    `dahmo_230/spr-12` без опису в імені — це 230-1-12 за замовчуванням фонду, а
    не «ще один ракурс» справи 230-3-12, хоч та й була б єдиною з номером 12.
    Лише коли опису немає ні в теці, ні у фонду, справа приймається за єдиним
    записом із таким номером.
    """
    cands = by_rfs.get((repo, fond, spr)) or []
    if not cands:
        return None
    want = _ck.norm_opys(opys or default_opys(repo, fond))
    if not want:
        return cands[0] if len(cands) == 1 else None
    hit = [e for e in cands if _ck.norm_opys(e.opys) == want]
    if hit:
        return hit[0]
    loose = [e for e in cands if not e.opys]
    return loose[0] if len(loose) == 1 else None


def forget_disk_caches() -> None:
    """Скинути кеші того, що бібліотека прочитала з диска: паспорти тек і каталоги.

    🔴 Кеші живуть на процес, а збірку просять і довгоживучі процеси: демон,
    наглядач хмари (`cloud go` → `db.rebuild`). Паспорт, переписаний іншим
    процесом (`nysh case` у сусідній сесії), такий процес не бачив до
    перезапуску, і бібліотека збиралась зі старою шифрою (рецензія 13.12.2026,
    B3). Скидається на початку кожної збірки: у межах однієї збірки кеш і далі
    економить повторні читання, а свіжий процес (`nysh cases build`) нічого
    не платить — його кеші й так порожні.
    """
    for fn in (_sidecar_case, _sidecar_village, _archium_cases, _wikisource_meta,
               _opys_merged, _master_index, _klirovi_index, _davo_f904_catalog,
               _dahmo_226_catalog):
        fn.cache_clear()


def build_library() -> list[CaseEntry]:
    """Зібрати бібліотеку: канон ∪ диск, злиття за справою (архів, фонд, опис, справа)."""
    forget_disk_caches()
    by_key: dict[str, CaseEntry] = {}
    by_raw: dict[str, CaseEntry] = {}
    by_rfs: dict[tuple[str, str, str], list[CaseEntry]] = {}
    disk: list[CaseEntry] = []
    _BAD_PASSPORTS.clear()

    def index(e: CaseEntry) -> None:
        by_rfs.setdefault((e.repo or "", e.fond or "", e.spr or ""), []).append(e)

    # 1) канонічні джерела
    for md in source_cards():
        try:
            src = read_source(md)
        except Exception:
            continue
        entry = _source_to_entry(src)
        if not entry:
            continue
        # кілька канонічних джерел на ту саму справу — виграє те, що з назвою
        prev = by_key.get(entry.key)
        if prev is None or (not prev.title and entry.title):
            by_key[entry.key] = entry
        if entry.raw_path:
            by_raw[entry.raw_path] = by_key[entry.key]
    for e in by_key.values():
        index(e)

    # 2) канонічний raw_path під data/raw — головний: пінимо до скану диска, інакше
    #    сусідня тека з тим самим ключем перебиває оголошене джерело (інцидент: ф.357
    #    спр.23 — канон вказує на `…_reshoot`, а скан диска підставляв
    #    `010357-01-00023`, тож «є прогін» рахувалось по одній теці, а «→ скан»
    #    запускав іншу). raw_path на `data/source/archives/**` не пінимо — то стор
    #    першоджерел, а прогін іде по теці в data/raw (її знайде крок 3).
    for e in list(by_key.values()):
        # Локальна змінна, а не `e.raw_path` двічі: перевіряч не доводить
        # звуження крізь `(x or "")`, а читач через це не бачить, що далі
        # шлях уже точно є.
        raw = e.raw_path or ""
        if not raw.startswith("data/raw/"):
            continue
        p = case_base() / raw
        if not p.exists():
            continue
        e.path = raw
        e.tag = _tag_from_path(raw)
        i, d = _count_case(p) if p.is_dir() else (0, _pdf_pages([p]) or 1)
        e.frames = i or d
        e.on_disk = bool(e.frames)

    # 3) теки сканів на диску
    for rel, imgs, pdfs in _scan_disk_cases():
        if split_into(rel):
            # Збірну теку розкладено на справи: її кадри тепер рахуються в
            # теках частин, а сама вона справою не є (`cases.split`).
            continue
        frames = imgs or pdfs
        entry = by_raw.get(rel)
        parsed = parse_case_path(rel)
        # 🔴 Опис теки — з імені, а коли ім'я мовчить (`dadno_193/spr-213`), з
        # паспорта. Без паспорта тека справи 193-3-213 приставала б до
        # справи 193-1-213 як «другий ракурс», хоча інший опис — інша книга.
        opys_here = parsed[2] if parsed else None
        if parsed and not opys_here:
            side = _sidecar_case(rel)
            if side and side[1] == parsed[1] and side[3] == parsed[3]:
                opys_here = side[2]
        if entry is None and parsed:
            entry = _same_case(by_rfs, parsed[0], parsed[1], opys_here, parsed[3])
        if entry is not None:
            # Тека є — ще не означає «на диску»: кадри з неї могли зняти заради
            # місця (`_offloaded.json`, `pages_dropped`), і тоді позначка брехала.
            entry.on_disk = entry.on_disk or bool(frames)
            if not entry.path:
                entry.path = rel
                entry.frames = frames
                # тег має описувати вхід прогону. Раніше лишався від raw_path канону
                # («315-1-6664.pdf», «159 справа Григорій») і не матчив review-теки ніколи.
                entry.tag = _tag_from_path(rel)
                continue
            if rel == entry.path:
                continue
            # Дві теки однієї справи — не завжди один матеріал: том метрик повіту
            # нарізаний по селах, і вирізка Царевки не є «іншим ракурсом» вирізки
            # Фузовки, а окремим входом прогону. Решта (справа на двох плівках,
            # `_reshoot`, сторінкові рендери) — extra_paths.
            v_new, v_old = _sidecar_village(rel), _sidecar_village(entry.path)
            if not (v_new and v_old and v_new != v_old):
                # Опис знає, як правило, лише один зі шляхів: тека `spr-24a` його
                # не несе, а T:-рендер тієї самої книги зветься `230-1-24a`.
                # Без цього шифра лишалась «ДАХмО 230-24a» — без опису, і справа
                # не знаходилась пошуком за «230-1-24». Те саме з паспортом:
                # копія доказів без паспорта, а тека з паспортом — друга.
                if parsed and opys_here and not entry.opys:
                    # ⚠️ Шифру переписуємо, лише якщо вона машинна (зібрана з
                    # тих самих полів). Людська з сайдкара чи канону сильніша —
                    # там опис міг бути свідомо іншим.
                    machine = _shifra(entry.repo, entry.fond, None, entry.spr)
                    entry.opys = opys_here
                    if entry.shifra == machine:
                        entry.shifra = _shifra(entry.repo, entry.fond,
                                               entry.opys, entry.spr)
                entry.extra_paths.append(rel)
                continue
        # Тека не є архівною справою (річні теки єпарх. відомостей, OCR-корпуси,
        # описи фондів) — код справи з неї не парситься → у бібліотеку не йде.
        if not parsed:
            continue
        # нова справа поза каноном → fallback-назва
        repo, fond, opys, spr = parsed
        fb = _fallback_name(rel, parsed)
        # опис із каталогу авторитетніший за дефолт фонду (ім'я теки його не несе);
        # за каталогом — паспорт теки
        side = _sidecar_case(rel) if not opys else None
        side_opys = side[2] if side and side[1] == fond and side[3] == spr else None
        opys = opys or fb.get("opys_hint") or side_opys or default_opys(repo, fond)
        key = _mk_key(repo, fond, spr, opys)
        if not key:
            continue          # без ключа запис ніде не знайдеться
        shifra = fb.get("shifra_hint") or _shifra(repo, fond, opys, spr)
        # `rtypes_final=[]` від резолвера = «жанр не книга записів, не вгадувати»
        final = fb.get("rtypes_final")
        rtypes = _infer_record_types(fb["title"], fb["doc_type"]) if final is None else final
        new = CaseEntry(
            key=key, repo=repo, repo_label=_REPO_LABEL.get(repo or "", repo),
            fond=fond, opys=opys, spr=spr, shifra=shifra,
            title=fb["title"], doc_type=fb["doc_type"] or _rtypes_label(rtypes),
            record_types=rtypes, rtypes_inferred=bool(rtypes) and final is None,
            rtypes_final="rtypes_final" in fb,
            year_from=fb["year_from"], year_to=fb["year_to"], place=fb["place"],
            path=rel, raw_path=rel, on_disk=True, frames=frames,
            desc_source=fb["desc_source"], tag=_tag_from_path(rel),
        )
        disk.append(new)
        index(new)

    # Ключ — після всіх злиттів: запис канону міг дістати опис від теки.
    # Записи з однаковим ключем (вирізки різних сіл одного тому) лишаються
    # окремими входами; сам ключ належить першому (`LibraryLookup`).
    entries: list[CaseEntry] = []
    twins: list[CaseEntry] = []
    seen: set[str] = set()
    for e in [*by_key.values(), *disk]:
        e.key = _mk_key(e.repo, e.fond, e.spr, e.opys) or e.key
        (twins if e.key in seen else entries).append(e)
        seen.add(e.key)
    entries += twins

    # 3c) справи, взяті з Супряги без кадрів: самий текст, теки на диску немає.
    #     🔴 Доти така справа не з'являлась у Бібліотеці взагалі, а її прогони
    #     лишались «нічиїми»: реєстр прив'язує прогін лише до відомої справи, а
    #     пошук при цьому знаходив у ній сотні рядків (прохід новачка 23.10.2026).
    pool = _pool_rows()
    for e in entries:
        got = pool.get(e.key)
        # Тека справи без назви (щойно завантажені кадри) — назва й роки з пакета.
        if got and not e.title:
            e.title = str(got.get("title") or "")
            e.year_from = e.year_from or _to_int(got.get("year_from"))
            e.year_to = e.year_to or _to_int(got.get("year_to"))
    entries += _pool_only_entries(pool, seen)

    # 3b) теки в data/raw не знайшлось → вхід = raw_path канону як є (першоджерело-PDF
    #     у data/source/archives тощо). Краще, ніж лишити справу зовсім без входу.
    for e in entries:
        if e.path is None and e.raw_path:
            p = case_base() / e.raw_path
            if p.exists():
                e.path = e.raw_path
                e.tag = _tag_from_path(e.raw_path)
                i, d = _count_case(p) if p.is_dir() else (0, _pdf_pages([p]) or 1)
                e.frames = i or d
                e.on_disk = bool(e.frames)

    # 4) позначка курованих (🎖) з scan_targets.json
    curated = _load_curated()
    for e in entries:
        label = ""
        for cand in (e.path, e.raw_path):
            t = curated.get((cand or "").rstrip("/"))
            if t:
                e.curated = True
                e.group = t.get("group")
                e.why = t.get("why")
                e.tag = t.get("tag") or e.tag
                label = t.get("label") or ""
                break
        # типи, яких канон не дав — вгадуємо з тексту (мітка черги «шлюби Проскурів
        # 1866» / назва / тип), інакше фільтр за типом мовчки ховав би пів каталогу
        if not e.record_types and not e.rtypes_final:
            e.record_types = _infer_record_types(e.title, e.doc_type, label, e.why or "")
            e.rtypes_inferred = bool(e.record_types)
            if e.record_types and not e.doc_type:
                e.doc_type = _rtypes_label(e.record_types)

    # 4b) письмо/мови з сайдкара — вирішує, яким рушієм читати справу
    for e in entries:
        for cand in (e.path, e.raw_path):
            script, langs = _sidecar_script(cand)
            if script or langs:
                e.script, e.langs = script, langs
                break

    entries.sort(key=lambda e: (not e.curated, e.repo_label or "", e.fond or "",
                                _to_int(e.spr) or 0))
    return entries


def _pool_rows() -> dict[str, dict[str, Any]]:
    """Прийняте з Супряги за ключем справи (`share.journal`), найсвіжіше — останнім."""
    try:
        from nyshporka.share import journal

        rows = journal.live_imports()
    except Exception:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        ck = _ck.parse(str(r.get("case_key") or ""))
        key = (_mk_key(ck.repo, ck.fond, ck.spr, ck.opys) or "") if ck else ""
        if key:
            if not r.get("title"):
                r = {**r, **_title_from_bundle(str(r.get("path") or ""))}
            out[key] = r
    return out


def _pool_only_entries(pool: dict[str, dict[str, Any]],
                       known: set[str]) -> list[CaseEntry]:
    """Записи для прийнятих справ, яких немає ні в каноні, ні на диску.

    Кадрів у них немає: `on_disk=False`, `frames=0`."""
    from nyshporka.archives.pack import active

    out: list[CaseEntry] = []
    for key, r in pool.items():
        ck = _ck.parse(key)
        if ck is None or key in known:
            continue
        known.add(key)
        y_from, y_to = _to_int(r.get("year_from")), _to_int(r.get("year_to"))
        out.append(CaseEntry(
            key=key, repo=ck.repo, repo_label=active().repo_label(ck.repo),
            fond=ck.fond, opys=ck.opys, spr=ck.spr,
            shifra=str(r.get("shifra") or ""), title=str(r.get("title") or ""),
            year_from=y_from, year_to=y_to, place=str(r.get("place") or ""),
            on_disk=False, frames=0, desc_source="pool"))
    return out


def _title_from_bundle(path: str) -> dict[str, Any]:
    """Назва й роки з маніфесту пакета — для записів журналу до 0.37, де їх немає."""
    if not path or not Path(path).is_file():
        return {}
    try:
        from nyshporka.share import bundle

        case = bundle.read_manifest(Path(path)).case
    except Exception:
        return {}
    years = list(case.get("years") or [])
    return {"title": str(case.get("title") or ""),
            "year_from": years[0] if years else None,
            "year_to": years[-1] if years else None}


#: Що змінило ключ у останній перебудові: старий → новий (`write_library`).
LAST_RENAMED: dict[str, str] = {}


def _renamed(entries: list[CaseEntry]) -> dict[str, str]:
    """Справи, чий ключ змінився від попередньої бібліотеки: старий → новий.

    Тотожність — тека справи: та сама тека під іншим ключем означає, що
    паспорт назвав інший опис чи архів. Старий ключ, який і далі належить живій справі,
    не переїжджає — це вже інша книга.
    """
    try:
        old = read_json(library_path(), default={})
    except CorruptFileError:
        return {}
    prev: dict[str, str] = {}
    for c in (old.get("cases") if isinstance(old, dict) else None) or []:
        k = str((c or {}).get("key") or "") if isinstance(c, dict) else ""
        if _ck.parse(k) is None:
            continue
        for p in (c.get("path"), c.get("raw_path")):
            if p:
                prev.setdefault(str(p).replace("\\", "/").rstrip("/"), k)
    live = {e.key for e in entries if e.key}
    out: dict[str, str] = {}
    for e in entries:
        for p in (e.path, e.raw_path):
            was = prev.get(str(p).replace("\\", "/").rstrip("/")) if p else None
            if was and e.key and was != e.key and was not in live:
                out[was] = e.key
                break
    return out


def renamed_report() -> list[str]:
    """Рядки для людини про справи, що змінили ключ в останній перебудові."""
    if not LAST_RENAMED:
        return []
    out = [f"⚠ справ змінили ключ (паспорт назвав інший опис чи архів): {len(LAST_RENAMED)}"]
    out += [f"  {old} → {new}" for old, new in list(LAST_RENAMED.items())[:10]]
    out.append("  облік під старим ключем перенесе `nysh cases rekey --apply`")
    return out


def write_library(entries: list[CaseEntry]) -> Path:
    """Записати бібліотеку у data/derived/case_library.json.

    Справа, що змінила ключ (у паспорті виправили опис), іде в карту переїзду
    простору (`core.legacy_key.record_moves`): облік під старим ключем потім
    переносить `nysh cases rekey --apply`. Лише на перенесеному просторі — до
    переносу карту рахує сам перенос.
    """
    from datetime import UTC, datetime

    from nyshporka.core import legacy_key

    LAST_RENAMED.clear()
    if _ck.keys_current():
        LAST_RENAMED.update(_renamed(entries))
        if LAST_RENAMED:
            legacy_key.record_moves(case_base(), LAST_RENAMED,
                                    made=datetime.now(UTC).isoformat(timespec="seconds"))
    payload = {
        "_comment": ("Бібліотека архівних справ (канон ∪ диск). Опис статичний — "
                     "перебудова: `nysh cases build` або кнопка 🔄 у консолі. "
                     "Статус скану рахується наживо (не тут)."),
        "count": len(entries),
        "cases": [asdict(e) for e in entries],
        # паспорти, які збірка не прочитала (`split_into`): реєстр каже про них
        # червоним рядком, а не мовчки рахує розкладену плівку справою
        "unreadable": [{"path": k, "why": v} for k, v in sorted(_BAD_PASSPORTS.items())],
    }
    # tmp тепер із pid: спільний `.json.tmp` дві перебудови поспіль (кнопка в
    # консолі + `cases build` у терміналі) писали одночасно й перетирали одна одну.
    return write_json(library_path(), payload, indent=1, trailing_nl=False)


# ── читання / резолвер для пікера ─────────────────────────────────────────────

# ── ручні вердикти по справах (USER-рішення оком) ────────────────────────────
def verdicts_path() -> Path:
    """Ручні вердикти по справах — рішення людини під ціль проєкту."""
    return workspace().data / "spotter" / "case_verdicts.json"


def verdicts_path_here() -> Path | None:
    """Файл вердиктів проєкту або `None` у корені чистої Майстерні.

    Вердикт («роду немає») — рішення під ціль проєкту, у Майстерні цілі
    немає. Бібліотека там показує справи без вердиктів, а не відмову: доти
    вона з кореня не відкривалась зовсім.
    """
    from nyshporka.core.workspace import NoProjectError

    try:
        return verdicts_path()
    except NoProjectError:
        return None


# `no_clan` — головний: USER сам переглянув справу (мала/швидка) і роду там немає.
# Це рішення людини і воно не застаріває від зміни моделі — на відміну від скану.
VERDICT_KINDS = {
    "no_clan": {"emoji": "🚫", "label": "роду немає (вручну)"},
    "clan_found": {"emoji": "🎯", "label": "рід знайдено"},
    "recheck": {"emoji": "🔁", "label": "перевірити ще раз"},
}


def load_verdicts() -> dict[str, Any]:
    """key справи → {verdict, note, pages, date}. Порожньо якщо файла ще нема.

    🔴 Порожньо — тільки коли файла немає. Побитий файл кидає `CorruptFileError`:
    тут лежать рішення ока, які за коментарем вище не застарівають, а `set_verdict`
    пише поверх прочитаного — тож проковтнута помилка розбору стирала їх усі.
    """
    path = verdicts_path_here()
    if path is None:
        return {}
    data = read_json(path, default={"verdicts": {}})
    if not isinstance(data, dict):
        raise CorruptFileError(path, "у корені не об'єкт")
    from nyshporka.core import legacy_key

    # До переносу обліку ключі тут старі; читачі питають новими.
    return legacy_key.rekeyed(dict(data.get("verdicts") or {}))


def set_verdict(key: str, verdict: str | None, note: str = "",
                pages: int | None = None, date: str = "") -> dict[str, Any]:
    """Виставити/зняти ручний вердикт справи (verdict=None або "" знімає)."""
    if verdict and verdict not in VERDICT_KINDS:
        raise ValueError(f"невідомий вердикт: {verdict}")
    _ck.require_current("вердикт справи")
    from nyshporka.core import legacy_key

    # Старий ключ з нотаток чи пам'яті агента — та сама справа, а не новий рядок
    # поруч, якого ніхто не прочитає.
    key = legacy_key.current_key(key) or key
    data = load_verdicts()
    if verdict:
        data[key] = {"verdict": verdict, "note": note or "",
                     "pages": pages, "date": date or ""}
    else:
        data.pop(key, None)
    payload = {"_comment": ("Ручні вердикти по справах (перегляд оком). Не застарівають "
                            "від зміни YOLO-моделі — на відміну від скану. Ключ = key "
                            "справи з case_library.json."),
               "verdicts": data}
    write_json(verdicts_path(), payload, indent=1, trailing_nl=False)
    return dict(data.get(key, {}))


def load_library() -> list[dict[str, Any]]:
    """Прочитати case_library.json (порожньо якщо ще не збудовано).

    🔴 Порожньо — лише коли файла НЕМАЄ. Побитий файл кидає `CorruptFileError`:
    доти одна зайва кома робила бібліотеку «порожньою» без жодної ознаки, і
    далі кожен резолв справи чесно відповідав «на диску знайдено: жодного».
    """
    data = read_json(library_path(), default={})
    cases = data.get("cases") if isinstance(data, dict) else None
    if not isinstance(cases, list):
        return []
    # Бібліотека, збудована до 0.22, несе старі ключі. Новий ключ рахується з
    # полів того самого запису, а старий лишається поруч (`legacy_key`): з нього
    # будується карта переїзду, доки облік не перенесено.
    for e in cases:
        k = e.get("key")
        if isinstance(e, dict) and k and _ck.is_legacy(k):
            e["legacy_key"] = k
            e["key"] = _mk_key(e.get("repo"), e.get("fond"), e.get("spr"),
                               e.get("opys")) or k
    return list(cases)


@dataclass(frozen=True)
class LibraryLookup:
    """Бібліотека, розкладена для пошуку за ключем, (фонд, справа) і шляхом.

    🔴 Записи спільні для всіх, хто взяв індекс, — лише на читання. Кому
    треба змінити запис, копіює його (`dict(e)`).
    """

    by_key: dict[str, dict[str, Any]]
    by_fond_spr: dict[tuple[str, str], tuple[dict[str, Any], ...]]
    by_path: dict[str, dict[str, Any]]
    #: усі записи в порядку бібліотеки — і ті, що ділять ключ із першим
    entries: tuple[dict[str, Any], ...] = ()

    @classmethod
    def build(cls, entries: list[dict[str, Any]]) -> LibraryLookup:
        by_key: dict[str, dict[str, Any]] = {}
        groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
        by_path: dict[str, dict[str, Any]] = {}
        for e in entries:
            if e.get("key"):
                # перший виграє — як `next(...)` у резолвері до індексу
                by_key.setdefault(str(e["key"]), e)
            groups.setdefault((str(e.get("fond") or ""), str(e.get("spr") or "")),
                              []).append(e)
            for p in (e.get("path"), e.get("raw_path")):
                if p:
                    by_path[str(p).replace("\\", "/").rstrip("/")] = e
        return cls(by_key=by_key,
                   by_fond_spr={k: tuple(v) for k, v in groups.items()},
                   by_path=by_path, entries=tuple(entries))

    def same_fond_spr(self, fond: str, spr: str) -> tuple[dict[str, Any], ...]:
        """Записи з тим самим фондом і справою — у БУДЬ-ЯКОМУ архіві й описі.

        Для звірки архіву (один архів під двома кодами) і для переліку
        описів у відмові; справу за цим не вибирають.
        """
        return self.by_fond_spr.get((str(fond), str(spr)), ())

    def find(self, repo: str, fond: str, opys: str | None,
             spr: str) -> dict[str, Any] | None:
        """Запис справи за четвіркою; правило — `_same_case` збірки бібліотеки."""
        want = _ck.norm_opys(opys or default_opys(repo, fond))
        key = _mk_key(repo, fond, spr, want or None)
        if key and key in self.by_key:
            return self.by_key[key]
        cands = [e for e in self.same_fond_spr(fond, spr) if e.get("repo") == repo]
        if not want:
            return cands[0] if len(cands) == 1 else None
        hit = [e for e in cands if _ck.norm_opys(e.get("opys")) == want]
        if hit:
            return hit[0]
        loose = [e for e in cands if not e.get("opys")]
        return loose[0] if len(loose) == 1 else None


def library_lookup(loader: Any = None) -> LibraryLookup:
    """Індекс бібліотеки; перечитується, лише коли файл змінився.

    🔴 Резолвер справи кличуть на кожен прогін простору, і доти кожен виклик
    читав і розбирав case_library.json заново: 3302 прогони × 27 мс = 45 с на
    будь-якій команді з `--case` (замір 30.09.2026). Штамп — шлях, mtime і
    розмір файла, тож перебудова бібліотеки (`write_library`, атомарна
    заміна) видна одразу, і в довгоживучому процесі теж.

    `loader` — функція, що дає записи; модуль, який тримає своє ім'я
    `load_library` (`pagestore.store`), передає його, щоб підміна в тестах
    діяла. Сама функція — частина ключа кешу.
    """
    load = loader or load_library
    try:
        st = library_path().stat()
        stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        stamp = (-1, -1)
    return _lookup_for(load, str(library_path()), *stamp)


@lru_cache(maxsize=4)
def _lookup_for(load: Any, path: str, mtime_ns: int, size: int) -> LibraryLookup:
    return LibraryLookup.build(load())


@lru_cache(maxsize=1)
def _junctions() -> list[tuple[str, str]]:
    """[(фізична ціль, rel-шлях у репо)] для junction-тек `data/raw` — 1-2 рівні.

    🐞 Файл-браузер консолі робить `Path.resolve()`, а той розкриває junction:
    тека `data/raw/dahmo_archium/olhopilska_f794` повертається клієнту як
    `D:\\архів\\dahmo_archium\\olhopilska_f794`. Такий шлях не має в собі
    сегмента `raw`, тож `parse_case_path` здавався, і всі 287 справ трьох
    прокурорських фондів ДАХмО показувались у пікері як «справи нема в
    бібліотеці» — при тому, що в бібліотеці вони є (і з описом, і з письмом).
    Два рівні: junction буває і на слузі (`data/raw/bev_pdh`), і на підтеці
    всередині нього (`data/raw/dahmo_archium/olhopilska_f794`).
    """
    out: list[tuple[str, str]] = []
    if not raw_dir().exists():
        return out
    for depth in ("*", "*/*"):
        for d in raw_dir().glob(depth):
            if not d.is_dir():
                continue
            try:
                real = d.resolve()
                real.relative_to(case_base())
            except ValueError:  # фізично поза репо → junction/symlink
                rel = str(d.relative_to(case_base())).replace("\\", "/")
                out.append((str(real).replace("\\", "/").rstrip("/").lower(), rel))
            except OSError:
                continue
    # довші цілі першими: junction на підтеці має вигравати над junction на слузі
    out.sort(key=lambda t: -len(t[0]))
    return out


def dejunction(path: str) -> str | None:
    """Фізичний шлях крізь junction → rel-шлях у репо (None якщо не з наших тек)."""
    p = str(path).replace("\\", "/").rstrip("/")
    low = p.lower()
    # Префікси шляху від найдовшого — словником, а не перебором усіх junction:
    # перелік прогонів питав це 11 тис. разів, і перебір коштував 9 с (замір
    # 20.10.2026). Найдовший збіг виграє, як і в сортуванні `_junctions`.
    jmap = _junction_map()
    if not jmap:
        return None
    cut = len(low)
    while cut > 0:
        rel = jmap.get(low[:cut])
        if rel is not None:
            return rel + p[cut:]
        cut = low.rfind("/", 0, cut)
    return None


def _junction_map() -> dict[str, str]:
    """Ціль → rel; перебудовується разом із переліком `_junctions`."""
    global _JMAP
    js = _junctions()
    if _JMAP is None or _JMAP[0] is not js:
        out: dict[str, str] = {}
        for target, rel in js:
            out.setdefault(target, rel)
        _JMAP = (js, out)
    return _JMAP[1]


_JMAP: tuple[list[tuple[str, str]], dict[str, str]] | None = None


def describe_case(path: str) -> dict[str, Any] | None:
    """Знайти опис справи за шляхом входу (для збагачення пікера консолі).

    Кеш скидається коли case_library.json перезаписано (`library_lookup`).
    """
    if not path or not library_path().exists():
        return None
    lk = library_lookup()
    by_path = lk.by_path
    rel = str(path).replace("\\", "/").rstrip("/")
    # абсолютний шлях → rel від кореня, якщо можливо
    if rel not in by_path:
        try:
            rel_root = str(Path(path).resolve().relative_to(case_base())).replace("\\", "/").rstrip("/")
            if rel_root in by_path:
                rel = rel_root
        except (ValueError, OSError):
            pass
    # шлях крізь junction (D:\архів\…) → назад у data/raw/…
    if rel not in by_path:
        rel = dejunction(path) or rel
    if rel in by_path:
        return dict(by_path[rel])
    parsed = parse_case_code(rel) or parse_case_code(path)
    if parsed:
        hit = lk.find(*parsed)
        return dict(hit) if hit else None
    return None


# Псевдо-неймспейси ідентифікаторів банку: це не теки на диску, а походження запису.
_BANK_NS = ("_addtp/", "_direct/", "_synthetic/", "_svshch/")


def describe_bank_case(case_id: str) -> dict[str, Any] | None:
    """Опис справи за ідентифікатором запису банку (`data/spotter/canonical/pages.jsonl`).

    Ідентифікатор там — не шлях: `davo_904_24/010904-24-00053` (тека/підтека),
    `_addtp/dahmo_315-spr-159` (псевдо-неймспейс + «тека-підтека» через дефіс),
    `_direct/v1`, `_synthetic/b1` (походження, справи не мають взагалі).
    Пробуємо кілька нормалізацій і беремо першу, що резолвиться в бібліотеці.
    Свідомо не вгадуємо шифру з тексту — краще None, ніж вигаданий номер справи.
    """
    if not case_id:
        return None
    cands = [case_id]
    rest = case_id
    for ns in _BANK_NS:
        if case_id.startswith(ns):
            rest = case_id[len(ns):]
            cands.append(rest)
            break
    # «dahmo_315-spr-159» → «dahmo_315/spr-159»: перший дефіс розділяє теку й підтеку
    if "-" in rest and "/" not in rest:
        a, b = rest.split("-", 1)
        cands += [f"{a}/{b}", f"data/raw/{a}/{b}"]
    cands.append(f"data/raw/{rest}")
    for c in cands:
        if (info := describe_case(c)):
            return info
    return None
