"""🌱 Засіяти порожній канон із GEDCOM — експорту MyHeritage, Geni, FamilySearch,
Трекера Роду чи будь-якої програми родоводу.

🔴 Лише в ПОРОЖНІЙ канон. Злиття з наявним тут немає й не буде: GEDCOM нумерує
осіб по-своєму, і повторний імпорт поверх правленого канону або перетер би
чужу працю, або наплодив би двійників, яких потім зводять руками. Засівання —
один раз; далі канон ведуть файлами.

🔴 Цитата на все одна — сам файл GEDCOM, рівень `indirect`: дерево, зібране в
іншій програмі, є переказом джерел, а не джерелом. Тому й статус факту за
замовчуванням `hypothesis`, а `confirmed` — лише коли імпорт явно попросили
вірити дереву (`trust_tree`).

🔴 Нуль мовчки пропущених тегів. Кожен тег першого рівня INDI і FAM або стає
фактом (типізованим чи `other` з міткою), або частиною картки, або пропуском із
причиною у звіті (`ImportReport.tags`). Імпорт, що переносив лише частину
тегів і мовчав про решту, давав дерево, яке виглядало повним: на ~950 осіб
Ancestry пропало 167 `FACT`, 21 `_MILT`, 13 `NATU` і нотатки ~850 подій (#45).
Ідентифікатори й контакти (SSN, EMAIL…) за замовчуванням пропускаються —
теж із рядком у звіті.

Сам файл кладеться в `data/source/gedcom/` — цитата посилається на копію в
просторі, а не на завантаження, яке завтра зникне.

Потребує `ged4py` (`pip install nyshporka[gedcom]`).
"""
from __future__ import annotations

import html
import io
import re
import shutil
from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal

from nyshporka.canon.check import _FACT_UK, span_of
from nyshporka.ids import family_id, person_id, place_id
from nyshporka.models import (
    Citation,
    Fact,
    Family,
    GedDate,
    MediaRef,
    NameVariant,
    Person,
    Place,
    Source,
)
from nyshporka.models.common import FAMILY_ORIGIN, PERSON_ORIGIN, LangCode
from nyshporka.models.fact import AFTER_DEATH, FactStatus, FactType
from nyshporka.models.family import ChildRelation, ParentRelation
from nyshporka.models.kin import BIRTH, UNKNOWN, is_nonbirth
from nyshporka.models.source import TREE_APID, TREE_IDS_LINE, TREE_REFS_HEAD, TREE_SOURCE
from nyshporka.storage.files import write_entity
from nyshporka.utils.text import md_text

_MONTHS = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}
#: Ancestry пише дати по-людськи: «Abt. 1850», «Bef. 12 Mar 1850», «After 1891»,
#: «12 April 1870», а MyHeritage — й німецькою («5 März 1861»). Розбирач GEDCOM
#: бере лише ABT/BEF/AFT і три літери місяця — решта лягала текстом у нотатку,
#: поза хронологією й часовою шкалою.
_DATE_WORDS = {
    **dict.fromkeys(("abt", "about"), "ABT"), **dict.fromkeys(("bef", "before"), "BEF"),
    **dict.fromkeys(("aft", "after"), "AFT"), **dict.fromkeys(("bet", "between"), "BET"),
    "est": "EST", "cal": "CAL", "sept": "SEP",
    **{w: m[:3].upper() for m in ("january", "february", "march", "april", "may", "june",
                                  "july", "august", "september", "october", "november",
                                  "december") for w in (m, m[:3])},
    "januar": "JAN", "februar": "FEB", **dict.fromkeys(("märz", "mär", "mrz"), "MAR"),
    "mai": "MAY", "juni": "JUN", "juli": "JUL", **dict.fromkeys(("oktober", "okt"), "OCT"),
    **dict.fromkeys(("dezember", "dez"), "DEC"),
}
_DATE_WORD = re.compile(rf"\b({'|'.join(_DATE_WORDS)})\b\.?", re.IGNORECASE)

#: Тег першого рівня → тип факту. Однаково для INDI і FAM: тег, якого програма
#: не мала б класти в родину, однаково не губиться.
_TYPED: dict[str, FactType] = {
    "BIRT": "birth", "DEAT": "death", "BAPM": "baptism", "CHR": "baptism",
    "CHRA": "baptism", "BURI": "burial", "CREM": "cremation",
    "EMIG": "emigration", "IMMI": "immigration", "NATU": "naturalization",
    "CENS": "census", "RESI": "residence", "CONF": "confirmation",
    "PROB": "probate", "WILL": "will", "GRAD": "graduation", "RETI": "retirement",
    "ADOP": "adoption",
    "OCCU": "occupation", "_EMPLOY": "occupation", "EDUC": "education",
    "_DEG": "education", "RELI": "religion", "NATI": "nationality",
    "DSCR": "description", "TITL": "title", "_MILT": "military",
    "MARR": "marriage", "DIV": "divorce", "ENGA": "engagement",
}
#: Назва події в підписі медіа: «подія: шлюб». `_FACT_UK` — для «факт шлюбу».
_EVENT_UK = {**_FACT_UK, "death": "смерть", "marriage": "шлюб", "education": "освіта",
             "emigration": "еміграція", "military": "служба", "religion": "віра",
             "nationality": "народність", "immigration": "імміграція",
             "naturalization": "натуралізація", "census": "перепис",
             "confirmation": "конфірмація", "probate": "спадкова справа", "will": "заповіт",
             "cremation": "кремація", "engagement": "заручини", "graduation": "випуск",
             "retirement": "вихід на пенсію", "description": "зовнішність", "title": "титул",
             "guardianship": "опіка"}
#: Тег → людська мітка для факту `other`: `value` = «<TYPE або мітка>: <значення>»,
#: як завжди працював `EVEN`.
#:
#: 🔴 Оголошення, контракт, дозвіл на шлюб — не шлюб, а скасування чи позов — не
#: розлучення: `canon check` бере найраніший рік шлюбу, і оголошення за рік до
#: вінчання зсунуло б хронологію. Похорон (`_FUN`) — не поховання з тієї ж
#: причини.
_OTHER: dict[str, str] = {
    "EVEN": "Event", "FACT": "Fact", "NO": "Did not happen",
    "FCOM": "First communion", "BARM": "Bar mitzvah", "BASM": "Bat mitzvah",
    "BLES": "Blessing", "ORDN": "Ordination",
    "PROP": "Property", "CAST": "Caste", "NCHI": "Number of children",
    "NMR": "Number of marriages", "_MDCL": "Medical", "_FUN": "Funeral", "_WLNK": "Web link",
    "_ELEC": "Elected office", "_EXCM": "Excommunication",
    "BAPL": "LDS baptism", "CONL": "LDS confirmation", "ENDL": "LDS endowment",
    "INIL": "LDS initiatory", "SLGC": "LDS child sealing", "SLGS": "LDS spouse sealing",
    "MARB": "Marriage banns", "MARC": "Marriage contract", "MARL": "Marriage license",
    "MARS": "Marriage settlement", "ANUL": "Annulment", "DIVF": "Divorce filed",
    "_SEPR": "Separation",
}
#: 🔴 Ідентифікатори й контакти: за замовчуванням не переносяться (R7). З
#: `include_identifiers` — як `other` з цією міткою, і лише для не-private.
_SENSITIVE: dict[str, str] = {
    "SSN": "SSN", "IDNO": "ID number", "_MILTID": "Military ID",
    "EMAIL": "Email", "_EMAIL": "Email", "PHON": "Phone", "FAX": "Fax",
    "WWW": "Website", "ADDR": "Address",
}
#: 🔴 R7 описує клас, а не перелік: програми пишуть `_SSN`, `EMAI`, `_PHONE`,
#: `_MOBILE`, `_URL`. Тег, схожий на ідентифікатор чи контакт, — чутливий, хоч
#: його й немає в `_SENSITIVE`; інакше він ішов би `other` у канон живих.
_SENSITIVE_TAG = re.compile(
    r"^_?(SSN|IDNO|MILTID|E?MAILS?|EMAI|PHONE?|MOBILE|CELL|FAX|WWW|URL|WEB(SITE)?|"
    r"ADDR(ESS)?)$")
#: `FACT`/`EVEN` з таким `TYPE` — номер документа чи контакт, а не подія.
#: 🔴 Словосполучення, а не голі «tax»/«phone»: «Tax List», «Tax Assessment»,
#: «Phone Directory» в Ancestry — свідчення проживання з датою й місцем, і як
#: «ідентифікатор» вони губились навіть у давно померлих.
_ID_TYPE = re.compile(
    r"\b(ssn|social security|passport|паспорт\w*|id|identifi\w*|ідентифік\w*|"
    r"tax ?(id|number|no|code)|taxpayer|іпн|інн|e-?mail|(tele)?phone(?! director| book)|"
    r"телефон[уи]?|address(es)?|адрес[аиуі]?)\b", re.IGNORECASE)
_SENSITIVE_NO_FLAG = "чутливе: потрібен --include-identifiers"
_SENSITIVE_PRIVATE = "чутливе: особа жива (private)"
#: ID запису в чужій програмі — у `aliases` картки (`Options.save_source_id`).
_ID_TAGS = ("_UID", "UID", "REFN", "AFN", "RFN", "EXID", "_FSFTID")
#: Програма з `HEAD.SOUR` → префікс `aliases`: ID з двох дерев в одній картці
#: не сплутаються. Підрядок без регістру; невідома програма — `GED`.
_PROGRAM_PREFIX = (("ancestry", "ANC"), ("myheritage", "MH"), ("familysearch", "FS"),
                   ("gramps", "GRAMPS"))
#: `QUAY` посилання на джерело → `confidence` цитати. `direct` імпорт не ставить
#: ніколи: за рубрикою канону його дає лише звірка оком, а не оцінка програми.
_QUAY = {"0": "speculative", "1": "circumstantial"}
#: Тип картки джерела, на яке посилалося дерево (`--import-sources`).
#: Те, що свідомо не переноситься, — з причиною для звіту.
_SKIPPED: dict[str, str] = {
    "SOUR": "цитата дерева: цитатою всіх фактів є сам файл GEDCOM; перенести — --import-sources",
    **dict.fromkeys(("CHAN", "CREA", "_UPD"), "службове: коли запис правили в програмі"),
    **dict.fromkeys(_ID_TAGS, "ID запису в чужій програмі: імпорт з --no-source-id"),
    "SUBM": "службове: хто надіслав файл",
    **dict.fromkeys(("ANCI", "DESI"), "службове: інтереси дослідника"),
    "ASSO": "зв'язок поза родиною (хрещені, свідки): у моделі канону його немає",
    "ALIA": "посилання на ймовірного двійника: їх зводять руками",
    "_PHOTO": "посилання на медіа-запис, а не файл",
}
#: Теги, що стають не фактом, а частиною картки: ім'я, стать, зв'язки, медіа,
#: псевдонім, нотатки й мітки дерева (`_MTTAG` Ancestry), обмеження доступу.
_CARD_PERSON = frozenset({"NAME", "SEX", "FAMC", "FAMS", "OBJE", "RIN", "NOTE", "SNOTE",
                          "_MTTAG", "RESN"})
_CARD_FAMILY = frozenset({"HUSB", "WIFE", "CHIL", "OBJE", "RIN", "NOTE", "SNOTE", "_MTTAG",
                          "RESN"})
_CARD = _CARD_PERSON | _CARD_FAMILY
#: Атрибути: їхній зміст — значення. Подія без дати й місця — лише згадка, і
#: `--trust-tree` її не підтверджує (довідка: «факти з датою чи місцем»).
_ATTRIBUTES = frozenset({"occupation", "education", "religion", "nationality",
                         "description", "title", "other"})
#: Підзаписи події, які переносяться; решта рахується у звіті як пропущена.
_FACT_SUBTAGS = frozenset({"DATE", "PLAC", "TYPE", "NOTE", "SNOTE", "AGE", "CAUS",
                           "_DCAUSE", "ADDR", "HUSB", "WIFE"})
_ADDR_PARTS = ("ADR1", "ADR2", "ADR3", "CITY", "STAE", "POST", "CTRY")
#: Підзаписи джерел і медіа, які переносяться (#46, #47); решту рахує `_leftovers`.
_SOUR_RECORD = frozenset({"TITL", "AUTH", "PUBL", "REPO", "WWW", "_APID", "NOTE", "SNOTE"})
_SOUR_IDS = ("_APID", "_WPID", "_HPID")
_SOUR_REF = frozenset({"PAGE", "DATA", "QUAY", "NOTE", "SNOTE", "OBJE", *_SOUR_IDS})
_SOUR_DATA = frozenset({"DATE", "TEXT", "WWW"})
_OBJE_RECORD = frozenset({"FILE", "FORM", "TITL", "_DSCR", "DATE", "PLAC", "_OID"})
_OBJE_REF = frozenset({"_PRIM"})
#: Їх буває кілька, і беруться всі; з решти — перший, а повтор іде у звіт.
_REPEATED = frozenset({"NOTE", "SNOTE", "OBJE"})
_POINTER = re.compile(r"^@[^@]+@$")
#: Записи нульового рівня, які імпорт бере; решта — у `records_skipped`.
_LEVEL0_KEPT = frozenset({"HEAD", "TRLR", "INDI", "FAM", "NOTE", "SNOTE", "_MTTAG"})
#: GEDCOM 7: явне «нічого» замість посилання — не бите посилання.
_VOID = "@VOID@"


class GedcomError(ValueError):
    """Імпорт не почато — з поясненням, що зробити."""


@dataclass
class Options:
    source_id: str = "S_GEDCOM"
    source_title: str = ""
    authority: str = ""
    #: Префікс для ідентифікаторів записів у чужій програмі (xref, `RIN`,
    #: `REFN`) — щоб зв'язок «ця картка = той запис» пережив імпорт. Порожньо —
    #: з програми в `HEAD.SOUR` (`program_prefix`), а з `save_source_id=False` — `GED`.
    alias_prefix: str | None = None
    #: Зберігати ID записів (xref, `_UID`/`UID`, `EXID`, `REFN`, `AFN`, `RFN`,
    #: `_FSFTID`) в `aliases`: даних це не псує, а втрачене при засіві потім не
    #: відновити — повторного імпорту в непорожній канон немає. `False` — лише `RIN`.
    save_source_id: bool = True
    #: Переносити джерела дерева (записи `SOUR`, `REPO` і посилання на них):
    #: картки `tree_source` і цитати фактів поруч із цитатою на сам файл.
    import_sources: bool = False
    #: Переносити медіа (`OBJE`): записи `0 @O…@ OBJE` і посилання на них з особи,
    #: події й цитати — у `media[]` особи, метаданими, без файлів.
    import_media: bool = True
    #: Хто без дати смерті й народжений не раніше цього року, вважається живим.
    private_born_after: int = 1946
    #: Вірити дереву: факти з датою чи місцем — `confirmed`, а не `hypothesis`.
    trust_tree: bool = False
    #: Переносити ідентифікатори й контакти (SSN, IDNO, EMAIL, …) — лише для
    #: осіб не `private`. За замовчуванням — ні: вони пропускаються й рахуються.
    include_identifiers: bool = False


@dataclass
class TagCount:
    """Що сталося з усіма входженнями одного тегу першого рівня."""

    typed: int = 0
    other: int = 0
    #: Стало частиною картки (ім'я, зв'язок, медіа, нотатки), а не фактом.
    card: int = 0
    #: Причина → скільки пропущено.
    skipped: dict[str, int] = field(default_factory=dict)
    #: Тег не з таблиці: перенесено як `other` із самим тегом за мітку.
    unknown: bool = False

    @property
    def total(self) -> int:
        return self.typed + self.other + self.card + sum(self.skipped.values())


@dataclass
class ImportReport:
    persons: int = 0
    families: int = 0
    places: int = 0
    private: int = 0
    preprocess_fixes: int = 0
    source_id: str = ""
    copied_to: str = ""
    written: bool = False
    #: 🔴 Нуль мовчки пропущених тегів — інваріант: сума кожного рядка дорівнює
    #: числу входжень тегу першого рівня в INDI і FAM. Дерево, що виглядає
    #: повним, а повним не є, гірше за явно неповне: «вже є» ніхто не шукає.
    tags: dict[str, TagCount] = field(default_factory=dict)
    #: Підзаписи, які не переносяться: під подією — сам тег (`SOUR`), у записах і
    #: посиланнях джерел та медіа — з їхнім тегом (`SOUR.ABBR`, `OBJE._META`).
    subtags_skipped: Counter[str] = field(default_factory=Counter)
    #: Записи нульового рівня, крім осіб, родин і нотаток, на які є посилання.
    records_skipped: Counter[str] = field(default_factory=Counter)
    #: Посилання на запис, якого у файлі немає (родина, особа, нотатка).
    broken_refs: list[str] = field(default_factory=list)
    #: Дати, яких розбирач не зрозумів: їхній текст лежить у `note` факту.
    dates_as_text: int = 0
    #: Префікс `aliases`, яким імпорт підписав ID записів (`--alias-prefix` чи з `HEAD.SOUR`).
    alias_prefix: str = ""
    #: Скільки ID якого виду лягло в `aliases` (xref, RIN, UID, EXID, REFN, AFN, RFN).
    source_ids: Counter[str] = field(default_factory=Counter)
    #: `--import-sources`: картки джерел дерева, цитати фактів на них і посилання,
    #: перелічені в тілі картки (з самої особи чи родини, з імені, зі статі).
    tree_sources: int = 0
    tree_citations: int = 0
    tree_refs_listed: int = 0
    #: Медіа в картках осіб за місцем першого посилання (особа, подія, джерело), усі
    #: посилання на них і скільки медіа без файлу — лише ID у програмі родоводу.
    media: Counter[str] = field(default_factory=Counter)
    media_refs: Counter[str] = field(default_factory=Counter)
    media_without_file: int = 0
    #: Нерідні зв'язки дитини з батьком чи матір'ю за типом (#43), особи з кількома
    #: батьківськими родинами, особи без рідної родини (основною стала нерідна),
    #: суперечності `PEDI` і `_FREL`/`_MREL` (узято `_FREL`/`_MREL`), невідомі
    #: значення типів (стали `other`).
    child_relations: Counter[str] = field(default_factory=Counter)
    other_parent_families: int = 0
    nonbirth_primary: int = 0
    relation_conflicts: int = 0
    relation_values_unknown: Counter[str] = field(default_factory=Counter)
    #: Координати місць з `PLAC.MAP` (#51): скільки місць їх дістали, скільки
    #: значень не розібрано, скільки місць мали в різних подіях різні точки.
    places_with_coords: int = 0
    coords_invalid: int = 0
    coords_conflicts: int = 0

    @property
    def sensitive_skipped(self) -> int:
        return sum(n for c in self.tags.values() for why, n in c.skipped.items()
                   if why in (_SENSITIVE_NO_FLAG, _SENSITIVE_PRIVATE))

    def as_dict(self) -> dict[str, Any]:
        return {"persons": self.persons, "families": self.families, "places": self.places,
                "private": self.private, "preprocess_fixes": self.preprocess_fixes,
                "source_id": self.source_id, "copied_to": self.copied_to,
                "written": self.written,
                "tags": {t: asdict(c) for t, c in sorted(self.tags.items())},
                "subtags_skipped": dict(sorted(self.subtags_skipped.items())),
                "records_skipped": dict(sorted(self.records_skipped.items())),
                "broken_refs": list(self.broken_refs),
                "dates_as_text": self.dates_as_text,
                "sensitive_skipped": self.sensitive_skipped,
                "alias_prefix": self.alias_prefix,
                "source_ids": dict(sorted(self.source_ids.items())),
                "tree_sources": self.tree_sources, "tree_citations": self.tree_citations,
                "tree_refs_listed": self.tree_refs_listed,
                "media": dict(sorted(self.media.items())),
                "media_refs": dict(sorted(self.media_refs.items())),
                "media_without_file": self.media_without_file,
                "child_relations": dict(sorted(self.child_relations.items())),
                "other_parent_families": self.other_parent_families,
                "nonbirth_primary": self.nonbirth_primary,
                "relation_conflicts": self.relation_conflicts,
                "relation_values_unknown": dict(self.relation_values_unknown),
                "places_with_coords": self.places_with_coords,
                "coords_invalid": self.coords_invalid,
                "coords_conflicts": self.coords_conflicts}


@dataclass
class _Ctx:
    person_map: dict[str, str]
    family_map: dict[str, str]
    places: dict[str, Place]
    citation: Citation
    opts: Options
    #: Записи NOTE за xref — для `NOTE @N…@`.
    notes: dict[str, str] = field(default_factory=dict)
    notes_used: set[str] = field(default_factory=set)
    #: Назви міток дерева Ancestry за xref — для `_MTTAG @T…@`.
    marks: dict[str, str] = field(default_factory=dict)
    #: ID канону осіб, позначених `private`: родині з ними контакти не пишуться.
    private_ids: set[str] = field(default_factory=set)
    #: xref подружжя з родин `RESN confidential/privacy`: вони стають private.
    closed: set[str] = field(default_factory=set)
    #: Звіт збирається по ходу; лічильники записів `import_file` дописує в кінці.
    rep: ImportReport = field(default_factory=ImportReport)
    #: `--import-sources`: картки джерел за xref запису `SOUR` і за текстом
    #: джерела без запису (`2 SOUR Сімейна Біблія`), щоб однакові текст звести в одну.
    tree_sources: dict[str, Source] = field(default_factory=dict)
    text_sources: dict[str, Source] = field(default_factory=dict)
    #: Записи `REPO` за xref → назва сховища; ті, на які послалось джерело.
    repos: dict[str, str] = field(default_factory=dict)
    repos_used: set[str] = field(default_factory=set)
    #: Файл дерева — для приміток карток джерел.
    ged_name: str = ""
    #: Записи `0 @O…@ OBJE` за xref і ті, на які послались.
    media_records: dict[str, Any] = field(default_factory=dict)
    media_used: set[str] = field(default_factory=set)
    #: Назви джерел за xref — підпис медіа цитати («джерело: …»).
    source_titles: dict[str, str] = field(default_factory=dict)
    #: Медіа картки, яку зараз будують: (місце посилання, підпис місця, медіа);
    #: `None` — нема куди покласти (`--no-media`, дописування ID).
    media_sink: list[tuple[str, str | None, MediaRef]] | None = None
    #: ID особи → її медіа, а далі медіа її родин: у картку вони лягають, коли прочитано
    #: всі родини (`_unique_media`).
    person_media: dict[str, list[tuple[str, str | None, MediaRef]]] = field(default_factory=dict)
    #: (xref дитини, xref родини) → тип зв'язку з файлу (#43) і пари, де родина —
    #: не основна батьківська для дитини.
    links: dict[tuple[str, str], ChildRelation] = field(default_factory=dict)
    other_links: set[tuple[str, str]] = field(default_factory=set)
    #: xref родини → діти, що названі в ній лише з боку особи: `INDI.FAMC` з
    #: нерідним типом (`PEDI`, `_FREL`/`_MREL`), а `CHIL` у родині немає.
    #: MyHeritage так пише родину всиновлювачів, додану на сайті (#43, #53).
    famc_only: dict[str, list[str]] = field(default_factory=dict)

    def count(self, tag: str, bucket: Literal["typed", "other", "card"]) -> TagCount:
        c = self.rep.tags.setdefault(tag, TagCount())
        setattr(c, bucket, getattr(c, bucket) + 1)
        return c

    def skip(self, tag: str, reason: str) -> None:
        c = self.rep.tags.setdefault(tag, TagCount())
        c.skipped[reason] = c.skipped.get(reason, 0) + 1

    def broken(self, xref: str) -> None:
        # Повтори прибирає `import_file`: перевірка `in` по списку тут була б O(n²).
        self.rep.broken_refs.append(xref)


# ── передобробка ─────────────────────────────────────────────────────────────
_LEVEL = re.compile(rb"^\s*\d+ ")
#: Кінці рядків — як у ged4py: `\r` теж. MyHeritage пише й `\r\r\n`, і ріжучи
#: лише по `\n`, латка не бачила порожнього рядка, на якому падав ged4py.
_LINE_END = re.compile(rb"\r\n|\r|\n")
#: Теги з текстом, що триває рядками `CONC`/`CONT`: нотатка й текст цитати.
_TEXT_TAGS = (b"NOTE", b"TEXT")


def fix_orphan_continuations(data: bytes) -> tuple[bytes, int]:
    """Приклеїти рядки тексту, які програма перенесла без `n CONT`.

    MyHeritage кладе в NOTE фрагменти HTML, а в TEXT цитати — записи сайту, з
    голими й порожніми рядками; за GEDCOM 5.5.1 кожен рядок починається з рівня
    й тегу, і строгий парсер на такому падає. Лікується лише рядок одразу після
    NOTE/TEXT/CONC/CONT — усе інше лишається помилкою файлу, а не здогадкою.

    Голий рядок — це перенос у тексті, тож `CONT`: з `CONC` слова зливались
    («рядок одинрядок два»).

    🔴 Рівень продовження — на один глибше за NOTE/TEXT (і той самий, що в
    CONC/CONT перед ним). Завжди `2 CONC` валив увесь файл на першій нотатці
    події (`2 NOTE`): ged4py бачив продовження не того рівня.
    """
    lines = _LINE_END.split(data)
    fixes = 0
    for i, line in enumerate(lines):
        if i == 0 or _LEVEL.match(line) or (not line and i == len(lines) - 1):
            continue
        level = _continuation_level(lines[i - 1])
        if level is not None:
            lines[i] = b"%d CONT " % level + line
            fixes += 1
    return b"\n".join(lines), fixes


def _continuation_level(line: bytes) -> int | None:
    """Рівень продовження після цього рядка, якщо це NOTE/TEXT/CONC/CONT; інакше None."""
    if not _LEVEL.match(line):
        return None
    head = line.split(None, 3)  # рівень, [xref,] тег — решта рядка не потрібна
    if len(head) > 2 and head[1].startswith(b"@"):  # `0 @N1@ NOTE …`
        head = [head[0], *head[2:]]
    if len(head) < 2 or head[1] not in (*_TEXT_TAGS, b"CONC", b"CONT"):
        return None
    return int(head[0]) + (head[1] in _TEXT_TAGS)


# ── імпорт ───────────────────────────────────────────────────────────────────
def canon_is_empty(canonical: Path) -> bool:
    """Жодної картки — ні особи, ні родини, ні місця, ні джерела.

    🔴 Усі чотири теки: імпорт нумерує місця й джерела з одиниці, і ручна
    картка місця з координатами інакше мовчки ставала першим місцем дерева.
    """
    return not any(any((canonical / k).glob("*.md"))
                   for k in ("persons", "families", "places", "sources"))


@dataclass
class Tree:
    """Дерево з файлу, зібране в картки, але ще не записане."""

    rep: ImportReport
    persons: list[Person]
    families: list[Family]
    places: list[Place]
    #: Картка самого файлу і картки джерел, на які посилалося дерево.
    source: Source
    tree_sources: list[Source]
    #: Куди засів кладе копію файлу.
    dest: Path


def import_file(root: Path, ged_path: Path, opts: Options | None = None, *,
                dry_run: bool = False) -> ImportReport:
    canonical = root / "data" / "canonical"
    if not ged_path.is_file():
        raise GedcomError(f"файлу немає: {ged_path}")
    if not canon_is_empty(canonical):
        raise GedcomError(
            "канон у просторі вже є — імпорт лише засіває порожній. Злиття з "
            "наявним не робиться: воно перетерло б правлене або наплодило двійників")
    tree = read_tree(root, ged_path, opts or Options())
    rep = tree.rep
    if dry_run:
        return rep

    tree.dest.parent.mkdir(parents=True, exist_ok=True)
    if not tree.dest.exists():
        shutil.copy2(ged_path, tree.dest)
    for kind, items in (("persons", tree.persons), ("families", tree.families),
                        ("places", tree.places),
                        ("sources", [tree.source, *tree.tree_sources])):
        for e in items:
            write_entity(canonical / kind / f"{e.id}.md", e)
    rep.written = True
    return rep


def read_tree(root: Path, ged_path: Path, opts: Options) -> Tree:
    """Прочитати файл і зібрати картки; нічого не пише."""
    try:
        from ged4py.parser import GedcomReader
    except ImportError as exc:
        raise GedcomError("для імпорту потрібен ged4py: pip install nyshporka[gedcom]") from exc

    data, fixes = fix_orphan_continuations(ged_path.read_bytes())
    try:
        with GedcomReader(io.BytesIO(data), encoding=_gedcom7_encoding(data)) as g:
            indi = list(g.records0("INDI"))
            fams = list(g.records0("FAM"))
            # GEDCOM 7 кладе спільні нотатки в записи SNOTE, 5.5.1 — у NOTE.
            notes = {str(r.xref_id): r.value
                     for r in [*g.records0("NOTE"), *g.records0("SNOTE")]
                     if r.xref_id and isinstance(r.value, str)}
            marks = _marks(g.records0("_MTTAG"))
            program = _head_program(g.header)
            sour_records = list(g.records0("SOUR")) if opts.import_sources else []
            media_records = ({str(r.xref_id): r for r in g.records0("OBJE") if r.xref_id}
                             if opts.import_media else {})
            source_titles = ({str(r.xref_id): _text(r, "TITL") or _text(r, "AUTH") or ""
                              for r in g.records0("SOUR") if r.xref_id}
                             if opts.import_media else {})
            repo_records = ({str(r.xref_id): r for r in g.records0("REPO") if r.xref_id}
                            if opts.import_sources else {})
            repos = {xref: _repo_name(r) for xref, r in repo_records.items()}
            # Теги — з індексу ged4py: `records0()` без тегу розбирав би весь
            # файл удруге (заміряно: пробний імпорт 5 тис. осіб — 8 с проти 5,4 с).
            records_skipped = Counter(tag for _, tag in g.index0 if tag not in _LEVEL0_KEPT)
    except Exception as exc:
        raise GedcomError(f"GEDCOM не читається: {type(exc).__name__}: {exc}") from exc
    if not indi:
        raise GedcomError("у файлі жодної особи (записів INDI) — це точно GEDCOM дерева?")

    dest = root / "data" / "source" / "gedcom" / ged_path.name
    source = Source(
        id=opts.source_id, type="gedcom",
        title=opts.source_title or f"GEDCOM-експорт дерева ({ged_path.name})",
        authority=opts.authority or None,
        raw_path=dest.relative_to(root).as_posix(),
        fetched=datetime.fromtimestamp(ged_path.stat().st_mtime, tz=UTC),
        notes="Засіяно командою `nysh canon import`. Дерево з іншої програми — "
              "переказ джерел, а не джерело: факти звідси чекають звірки.",
    )
    if not opts.alias_prefix:
        opts = replace(opts, alias_prefix=program_prefix(program) if opts.save_source_id
                       else "GED")
    pkeys = [_key(r, i) for i, r in enumerate(indi)]
    fkeys = [_key(r, i) for i, r in enumerate(fams)]
    coord_stats: Counter[str] = Counter()
    ctx = _Ctx(
        person_map={k: person_id(i + 1) for i, k in enumerate(pkeys)},
        family_map={k: family_id(i + 1) for i, k in enumerate(fkeys)},
        places=_collect_places([*indi, *fams], coord_stats),
        citation=Citation(source_id=source.id, confidence="indirect", accessed=date.today(),
                          note=f"Перенесено з GEDCOM ({ged_path.name})."),
        opts=opts,
        notes=notes,
        marks=marks,
        closed=_closed_spouses(fams),
        repos=repos,
        ged_name=ged_path.name,
        media_records=media_records,
        source_titles=source_titles,
    )
    for r in sour_records:
        if r.xref_id:
            ctx.tree_sources[str(r.xref_id)] = _tree_source(r, ctx)
    ctx.links = _child_links(indi, fams, ctx)
    persons = [_person(r, k, ctx) for r, k in zip(indi, pkeys, strict=True)]
    families = [_family(r, k, ctx) for r, k in zip(fams, fkeys, strict=True)]
    for p in persons:
        p.media = _unique_media(ctx.person_media[p.id], ctx)

    for xref in ctx.repos_used:
        _leftovers(repo_records[xref], frozenset({"NAME"}), "REPO", ctx)
    for xref in ctx.media_used:
        _media_leftovers(media_records[xref], _OBJE_RECORD, ctx)
    if opts.import_sources:
        records_skipped.pop("SOUR", None)
        if unused_repos := len(set(repos) - ctx.repos_used):
            records_skipped["REPO"] = unused_repos
        else:
            records_skipped.pop("REPO", None)
    if opts.import_media:
        if unused_media := len(set(media_records) - ctx.media_used):
            records_skipped["OBJE"] = unused_media
        else:
            records_skipped.pop("OBJE", None)
    if unused := len(set(notes) - ctx.notes_used):
        records_skipped["NOTE"] = unused
    rep = ctx.rep
    rep.persons, rep.families, rep.places = len(persons), len(families), len(ctx.places)
    rep.places_with_coords = sum(p.coords is not None for p in ctx.places.values())
    rep.coords_invalid = coord_stats["invalid"]
    rep.coords_conflicts = coord_stats["conflict"]
    rep.private = sum(p.private for p in persons)
    rep.preprocess_fixes, rep.source_id = fixes, source.id
    rep.copied_to = dest.relative_to(root).as_posix()
    rep.records_skipped = records_skipped
    rep.broken_refs = list(dict.fromkeys(rep.broken_refs))
    rep.alias_prefix = opts.alias_prefix or ""
    rep.tree_sources = len(ctx.tree_sources) + len(ctx.text_sources)
    return Tree(rep=rep, persons=persons, families=families, places=list(ctx.places.values()),
                source=source, tree_sources=[*ctx.tree_sources.values(),
                                             *ctx.text_sources.values()], dest=dest)


def _key(record: Any, i: int) -> str:
    """Ключ запису в таблицях імпорту.

    🔴 GEDCOM 7 дозволяє запис без `@xref@`, коли на нього ніхто не посилається;
    ged4py дає тоді `None`, і пошук за ним валив імпорт `KeyError`. Ключ із `#`
    жодне посилання файлу не назве: у xref такого знака не буває.
    """
    return str(record.xref_id) if record.xref_id else f"#{record.tag}{i}"


def _collect_places(records: Iterable[Any], stats: Counter[str]) -> dict[str, Place]:
    """Місця з `PLAC` подій; координати — з `PLAC.MAP.LATI/LONG` (#51).

    Та сама назва в кількох подіях з різними точками — береться перша, а
    розбіжність іде в `stats["conflict"]`; нерозібране значення — у `invalid`."""
    names: list[str] = []
    coords: dict[str, tuple[float, float]] = {}
    for record in records:
        for sub in record.sub_records:
            for sub2 in sub.sub_records:
                if sub2.tag != "PLAC" or not isinstance(sub2.value, str) or not sub2.value:
                    continue
                if sub2.value not in names:
                    names.append(sub2.value)
                point = _map_point(sub2, stats)
                if point is None:
                    continue
                seen = coords.setdefault(sub2.value, point)
                if seen != point and max(abs(seen[0] - point[0]), abs(seen[1] - point[1])) > 1e-4:
                    stats["conflict"] += 1
    out: dict[str, Place] = {}
    for i, raw in enumerate(names):
        # GEDCOM PLAC іде від найвужчого (село) до країни; `admin` канону — навпаки.
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        name = parts[0] if parts else raw
        lang = _place_lang(name)
        point = coords.get(raw)
        out[raw] = Place(id=place_id(i + 1), name=name,
                         name_variants={lang: name} if lang else {},
                         admin=list(reversed(parts)), coords=point,
                         coords_source="gedcom" if point else None)
    return out


_DEGREE = re.compile(r"^\s*([NSEW])?\s*([+-]?\d{1,3}(?:[.,]\d+)?)\s*([NSEW])?\s*$", re.I)


def _degree(value: Any, axis: str) -> float | None:
    """`N50.4501`, `E30.52`, `S12.5`, `50.45`, `-30,5` → градуси зі знаком."""
    if not isinstance(value, str) or not (m := _DEGREE.match(value)):
        return None
    hemi = (m.group(1) or m.group(3) or "").upper()
    if hemi and hemi not in (("N", "S") if axis == "lat" else ("E", "W")):
        return None
    deg = float(m.group(2).replace(",", "."))
    if hemi in ("S", "W"):
        deg = -abs(deg)
    limit = 90 if axis == "lat" else 180
    return deg if -limit <= deg <= limit else None


def _map_point(plac: Any, stats: Counter[str]) -> tuple[float, float] | None:
    for m in plac.sub_records:
        if m.tag != "MAP":
            continue
        lat, lon = _degree(_sub(m, "LATI"), "lat"), _degree(_sub(m, "LONG"), "lon")
        if lat is None or lon is None:
            stats["invalid"] += 1
            return None
        return (lat, lon)
    return None


#: Латинка з діакритикою, що каже мову: польська, румунська, німецька. Без
#: неї мову латинської назви не вгадати («Chicago», «Kiev»), і варіант не пишемо.
_LATIN_HINTS: tuple[tuple[str, LangCode], ...] = (
    ("ąćęłńśźżĄĆĘŁŃŚŹŻ", "pl"), ("ășțşţĂȘȚŞŢ", "ro"), ("äöüßÄÖÜ", "de"),
    # «ó» буває й чеське, й угорське, але в назвах наших теренів — польське.
    ("óÓ", "pl"))


def _place_lang(name: str) -> LangCode | None:
    """Мова назви місця: кирилиця — як `_guess_lang`; латинка — лише з
    діакритикою, що її видає (#51: 739 з 746 місць пробного імпорту були `en`)."""
    if any("Ѐ" <= ch <= "ӿ" for ch in name):
        return _guess_lang(name)
    return next((lang for chars, lang in _LATIN_HINTS if any(c in name for c in chars)), None)


def _sub(record: Any, tag: str) -> Any:
    for s in record.sub_records:
        if s.tag == tag:
            return s.value
    return None


def _status(has_data: bool, opts: Options) -> FactStatus:
    return "confirmed" if (has_data and opts.trust_tree) else "hypothesis"


def _text(record: Any, tag: str) -> str | None:
    v = _sub(record, tag)
    return v if isinstance(v, str) and v else None


def _note_text(value: Any, ctx: _Ctx) -> str:
    """Текст NOTE: сам рядок або запис NOTE за посиланням `@N…@`."""
    if not isinstance(value, str) or not value:
        return ""
    if value == _VOID:
        return ""
    if not _POINTER.match(value):
        return _plain(value)
    if value not in ctx.notes:
        ctx.broken(value)
        return ""
    ctx.notes_used.add(value)
    return _plain(ctx.notes[value])


#: Назва тегу кінчається пробілом, `/` чи `>`, як і для браузера: з межею слова
#: `\b` «<b. 1850>», «<i.e. Jack>», «<p. 45>» зникали з нотаток як теги.
_NAME_END = r"(?=[\s/>])"
_BLOCK_TAG = re.compile(rf"<(br|/?p|/?div|/?li|/?tr|/?h\d){_NAME_END}[^>]*>", re.IGNORECASE)
#: Лише відомі теги HTML: «John <son> b. 1850» чи «x < y > z» — текст, а не
#: розмітка, і імпорт без втрат його не ріже.
_ANY_TAG = re.compile(
    r"</?(a|abbr|b|big|blockquote|body|br|center|cite|code|dd|del|div|dl|dt|em|embed|"
    r"font|form|h\d|head|hr|html|i|iframe|img|input|ins|kbd|li|link|mark|meta|object|ol|"
    r"p|pre|q|s|script|small|span|strike|strong|style|sub|sup|svg|table|tbody|td|tfoot|"
    rf"th|thead|tr|tt|u|ul){_NAME_END}[^>]*>|<!--.*?-->|<!doctype[^>]*>",
    re.IGNORECASE | re.DOTALL)
_SCRIPT = re.compile(r"<(script|style)\b.*?</\1\s*>", re.IGNORECASE | re.DOTALL)
_BLANK_LINES = re.compile(r"\n{3,}")


def _plain(text: str) -> str:
    """HTML із чужого дерева → текст.

    🔴 MyHeritage кладе в NOTE шматки HTML, а сайт роду друкує нотатки як
    Markdown: незакритий `<div>` ламав «Життя», а `<script>` із чужого дерева
    опинився б на відкритому сайті. Текст лишається, розмітка — ні.

    🔴 До нерухомої точки: розкодування після вирізання повертало з
    `&lt;script&gt;` живий `<script>`. Кожен прохід текст лише коротшає.
    """
    if "<" not in text and "&" not in text:
        return text
    while True:
        before = text
        text = _SCRIPT.sub("", text)
        text = _BLOCK_TAG.sub("\n", text)
        text = html.unescape(_ANY_TAG.sub("", text))
        if text == before:
            break
    return _BLANK_LINES.sub("\n\n", text).strip("\n")


def _address(sub: Any) -> str:
    """ADDR зі склеєним CONT і частинами (місто, країна…) одним рядком.

    Частина, що вже стоїть у рядку адреси окремим шматком, не повторюється; але
    порівнюються шматки, а не підрядки: «Київ» у «вул. Київська» — не місто.
    """
    head = sub.value.replace("\n", ", ") if isinstance(sub.value, str) else ""
    have = {x.strip().casefold() for x in head.split(",")}
    parts = [p for p in (_text(sub, t) for t in _ADDR_PARTS) if p and p.casefold() not in have]
    return ", ".join(x for x in (head, *parts) if x)


def _fact(kind: FactType, label: str | None, sub: Any, ctx: _Ctx,
          consumed: frozenset[str] = frozenset()) -> Fact:
    """Подія чи атрибут цілком: DATE, PLAC, TYPE, значення, CAUS, NOTE, AGE, ADDR.

    `label` — мітка для `other`; `TYPE` її уточнює («Adoption (Legal)»), а
    заміняє лише загальну мітку `EVEN`/`FACT`. Значення `Y` (`1 DEAT Y`) —
    прапорець «подія була», а не текст.
    """
    raw = sub.value if isinstance(sub.value, str) and sub.value and sub.value != "Y" else None
    if raw is None and (title := _text(sub, "TITL")):
        # `_WLNK` Ancestry: назва посилання — у TITL, сама адреса — у NOTE.
        raw, consumed = title, consumed | {"TITL"}
    cause = _text(sub, "CAUS") or _text(sub, "_DCAUSE")
    note: list[str] = []
    body = raw
    if cause and kind == "death":
        body = cause
        if raw and raw != cause:
            # Текст самої смерті («Died at home») — не причина: лишається поруч.
            note.append(_plain(raw))
    elif cause:
        note.append(f"Причина: {cause}")
    if kind == "residence" and raw:
        # 🔴 Вміст RESI — адреса (так його визначає GEDCOM 7). У `value` її
        # друкував би сайт і в живого, а `note` живого не друкується ніде.
        note.append(f"Адреса: {raw}")
        body = None
    subtype = _text(sub, "TYPE")
    head = (f"{label} ({subtype})" if label and subtype and sub.tag not in ("EVEN", "FACT")
            else subtype or label)
    value = f"{head}: {body}" if head and body else (head or body)

    dv = _sub(sub, "DATE")
    when = _convert_date(dv) if dv is not None else None
    if dv is not None and when is None:
        # Дату, якої розбирач не зрозумів («весна 1897», «між війнами»), не
        # викидаємо: дослідник прочитає її сам.
        note.append(f"Дата: {getattr(dv, 'phrase', None) or dv}")
        ctx.rep.dates_as_text += 1
    raw_place = _sub(sub, "PLAC")
    where = ctx.places[raw_place].id if isinstance(raw_place, str) and raw_place in ctx.places else None

    # Цитата на сам файл — завжди перша: походження факту видно, хоч би на які
    # джерела посилалося дерево.
    cites = [ctx.citation]
    for s in sub.sub_records:
        if s.tag == "AGE" and isinstance(s.value, str) and s.value:
            note.append(f"Вік: {s.value}")
        elif s.tag in ("HUSB", "WIFE") and (age := _text(s, "AGE")):
            note.append(f"Вік {'чоловіка' if s.tag == 'HUSB' else 'дружини'}: {age}")
        elif s.tag == "ADDR" and (addr := _address(s)):
            note.append(f"Адреса: {addr}")
        elif s.tag in ("NOTE", "SNOTE") and (text := _note_text(s.value, ctx)):
            note.append(text)
        elif s.tag == "OBJE":
            what = head if kind == "other" and head else _EVENT_UK.get(kind, kind)
            _take_media(s, ctx, "подія", f"подія: {what}")
        elif s.tag == "SOUR" and ctx.opts.import_sources:
            _citation_media(s, ctx)
            if (cite := _tree_citation(s, ctx)) is not None:
                cites.append(cite)
                ctx.rep.tree_citations += 1
            else:
                ctx.rep.subtags_skipped["SOUR"] += 1
        elif s.tag not in _FACT_SUBTAGS and s.tag not in consumed:
            if s.tag == "SOUR":
                _citation_media(s, ctx)
            ctx.rep.subtags_skipped[s.tag] += 1
    has_data = when or where or (kind in _ATTRIBUTES and (body or subtype))
    return Fact(type=kind, date=when, place_id=where, value=_plain(value) if value else None,
                note="\n".join(note), citations=cites,
                status=_status(bool(has_data), ctx.opts))


def _record_facts(record: Any, ctx: _Ctx) -> tuple[list[Fact], list[Any]]:
    """Факти запису з таблиць і `_DCAUSE`; чутливе — окремо, на потім.

    Частини картки (`_CARD`) рахує `_count_card`; тут — усе інше.
    """
    facts: list[Fact] = []
    sensitive: list[Any] = []
    causes: list[Any] = []
    for sub in record.sub_records:
        tag = sub.tag
        if tag in _CARD:
            continue
        if _restricted(sub):
            # Подію закрито в самому дереві: не переносимо її зовсім, а не
            # переносимо й друкуємо з нотаткою.
            ctx.skip(tag, "подію закрито в дереві (RESN)")
        elif _is_sensitive(sub):
            sensitive.append(sub)
        elif record.tag == "INDI" and _aka(sub):
            # Інше ім'я (`FACT` + `TYPE AKA`, `_AKA`) — варіант у `names`, не факт.
            ctx.count(tag, "card")
        elif tag in _TYPED:
            # `ADOP.FAMC` — до якої родини всиновлено: тип зв'язку, не поле факту.
            facts.append(_fact(_TYPED[tag], None, sub, ctx,
                               consumed=frozenset({"FAMC"}) if tag == "ADOP" else frozenset()))
            ctx.count(tag, "typed")
        elif tag in _OTHER:
            facts.append(_fact("other", _OTHER[tag], sub, ctx))
            ctx.count(tag, "other")
        elif tag == "SOUR" and ctx.opts.import_sources:
            # Джерело про особу чи родину загалом — переліком у тілі картки.
            if _source_of(sub, ctx) is not None:
                ctx.count(tag, "card")
            else:
                ctx.skip(tag, "посилання без джерела або на запис, якого у файлі немає")
        elif tag in _ID_TAGS and ctx.opts.save_source_id:
            # Сам ID лягає в `aliases` (`_aliases`); порожній — нічого не несе.
            if _source_id(sub, ctx.opts.alias_prefix or "GED"):
                ctx.count(tag, "card")
            else:
                ctx.skip(tag, "ID без значення")
        elif tag in _SKIPPED:
            ctx.skip(tag, _SKIPPED[tag])
        elif tag == "_DCAUSE":
            causes.append(sub)
        else:
            # Невідомий тег не губиться: `other` із самим тегом за мітку.
            facts.append(_fact("other", tag, sub, ctx))
            ctx.count(tag, "other").unknown = True
    _death_causes(causes, facts, ctx)
    return facts, sensitive


def _death_causes(causes: list[Any], facts: list[Fact], ctx: _Ctx) -> None:
    """`_DCAUSE` першого рівня (Ancestry) → значення факту смерті.

    🔴 Без `DEAT` смерть НЕ створюється: факт смерті знімає з особи `private`, і
    причина з чужого дерева відкрила б сайтові живу людину. Тоді — `other`.
    """
    death = next((f for f in facts if f.type == "death"), None)
    for sub in causes:
        cause = sub.value if isinstance(sub.value, str) and sub.value else None
        if death is None:
            facts.append(_fact("other", "Cause of death", sub, ctx))
            ctx.count("_DCAUSE", "other")
            continue
        # Підзаписи проходять той самий розбір: дата й місце — смерті, якщо в
        # неї їх немає, нотатка — у смерть, решта — у звіт, а не мовчки геть.
        extra = _fact("death", None, sub, ctx)
        lines = [death.note, extra.note]
        if cause and not death.value:
            death.value = cause
        elif cause and cause != death.value:
            lines.append(f"Причина смерті: {cause}")
        if death.date is None:
            death.date = extra.date
        elif extra.date is not None and extra.date != death.date:
            lines.append(f"Дата в _DCAUSE: {extra.date.value}")
        if death.place_id is None:
            death.place_id = extra.place_id
        elif extra.place_id is not None and extra.place_id != death.place_id:
            lines.append(f"Місце в _DCAUSE: {_text(sub, 'PLAC')}")
        death.status = _status(bool(death.date or death.place_id), ctx.opts)
        death.note = "\n".join(x for x in lines if x)
        ctx.count("_DCAUSE", "typed")


def _identifiers(sensitive: list[Any], allowed: bool, ctx: _Ctx) -> list[Fact]:
    """Ідентифікатори й контакти: `other`, якщо дозволено, інакше пропуск з причиною."""
    facts: list[Fact] = []
    for sub in sensitive:
        if allowed:
            label = _SENSITIVE.get(sub.tag, sub.tag)
            fact = _fact("other", label, sub, ctx, consumed=frozenset(_ADDR_PARTS))
            if sub.tag == "ADDR" and (addr := _address(sub)):
                fact.value = f"{label}: {addr}"
            facts.append(fact)
            ctx.count(sub.tag, "other")
        else:
            ctx.skip(sub.tag, _SENSITIVE_PRIVATE if ctx.opts.include_identifiers
                     else _SENSITIVE_NO_FLAG)
    return facts


def _record_notes(record: Any, ctx: _Ctx) -> str:
    """NOTE першого рівня (і за посиланням) і мітки Ancestry → тіло картки з
    позначкою джерела.

    🔴 Тіло картки — Markdown, і сайт друкує його як є. Текст чужого дерева
    екранується (`md_text`): інакше `[x](javascript:…)` чи `{: onclick=…}`
    з нотатки ставали посиланням і атрибутом на відкритому сайті.
    """
    texts = [md_text(t) for t in (_note_text(s.value, ctx) for s in record.sub_records
                                  if s.tag in ("NOTE", "SNOTE")) if t]
    if marks := [ctx.marks[s.value] for s in record.sub_records
                 if s.tag == "_MTTAG" and s.value in ctx.marks]:
        texts.append(md_text("Мітки Ancestry: " + ", ".join(marks)))
    body = "### З GEDCOM\n\n" + "\n\n".join(texts) if texts else ""
    if ctx.opts.import_sources and (refs := _listed_sources(record, ctx)):
        body = (body + "\n\n" if body else "") + f"{TREE_REFS_HEAD}\n\n" + "\n".join(refs)
    return body


def _count_card(record: Any, ctx: _Ctx, famcs: tuple[Any, ...] = ()) -> None:
    """Частини картки — у звіт; те, що з них не вмістилось, — пропуском з причиною.

    `famcs` — підзаписи FAMC, що стали батьківськими родинами; решта FAMC — пропуск.
    """
    family = record.tag == "FAM"
    own = _CARD_FAMILY if family else _CARD_PERSON
    for s in record.sub_records:
        if s.tag not in _CARD:
            continue
        if s.tag not in own:
            ctx.skip(s.tag, f"у картці {'родини' if family else 'особи'} такого поля немає")
        elif family and s.tag == "OBJE" and ctx.media_sink is None:
            ctx.skip(s.tag, "імпорт з --no-media" if not ctx.opts.import_media else
                     "у родини немає подружжя: нема картки, куди покласти медіа")
        elif s.tag == "RESN" and not _restricted(record):
            ctx.skip(s.tag, "обмеження без confidential/privacy: канон його не тримає")
        elif s.tag == "FAMC" and not any(s is f for f in famcs):
            ctx.skip(s.tag, _famc_skip_reason(s.value, ctx))
        elif s.tag == "OBJE" and not ctx.opts.import_media and _media(s) is None:
            ctx.skip(s.tag, "медіа без FILE або посилання на запис OBJE: імпорт з --no-media")
        elif s.tag == "OBJE" and ctx.opts.import_media and _media_ref(s, ctx) is None:
            ctx.skip(s.tag, "медіа без FILE і без ID або посилання на запис, якого у файлі немає")
        elif (s.tag in ("NOTE", "SNOTE") and isinstance(s.value, str)
              and _POINTER.match(s.value) and s.value != _VOID and s.value not in ctx.notes):
            ctx.skip(s.tag, "посилання на нотатку, якої у файлі немає")
        elif s.tag == "_MTTAG" and s.value not in ctx.marks:
            ctx.skip(s.tag, "посилання на мітку, якої у файлі немає")
        else:
            ctx.count(s.tag, "card")


def _famc_skip_reason(xref: Any, ctx: _Ctx) -> str:
    """Чому FAMC не стала батьківською родиною."""
    if xref == _VOID:
        return "@VOID@: явне «нічого», а не родина"
    if xref not in ctx.family_map:
        return "посилання на родину, якої у файлі немає"
    return "та сама батьківська родина вдруге"


def _is_sensitive(sub: Any) -> bool:
    """Ідентифікатор чи контакт: за тегом або, у `FACT`/`EVEN`, — за `TYPE`."""
    if sub.tag in _SENSITIVE or _SENSITIVE_TAG.match(sub.tag):
        return True
    return sub.tag in ("FACT", "EVEN") and bool(_ID_TYPE.search(_text(sub, "TYPE") or ""))


def _closed_spouses(fams: list[Any]) -> set[str]:
    """xref подружжя з родин, закритих у дереві (`RESN confidential/privacy`).

    Позначки private у родини немає: сайт ховає родину через її людей, тож
    закрита родина закриває подружжя.
    """
    out: set[str] = set()
    for f in fams:
        if _restricted(f):
            out |= {v for v in (_sub(f, "HUSB"), _sub(f, "WIFE")) if isinstance(v, str)}
    return out


#: Версія GEDCOM — `HEAD.GEDC.VERS`, а не будь-який `2 VERS`: під `HEAD.SOUR`
#: стоїть версія програми, і Legacy 7 чи RootsMagic 7 пишуть там `7.x`.
_GEDC7 = re.compile(rb"\n\s*1 GEDC\s*\n(?:\s*[2-9] [^\n]*\n)*?\s*2 VERS 7")


def _gedcom7_encoding(data: bytes) -> str | None:
    """GEDCOM 7 — завжди UTF-8 і без `CHAR`; ged4py без `CHAR` бере ANSEL і
    падає на першій кирилиці. Для 5.5.1 кодування вирішує сам ged4py."""
    head = data[:4096]
    if _GEDC7.search(head) and not re.search(rb"\n\s*1 CHAR ", head):
        return "utf-8"
    return None


def _restricted(record: Any) -> bool:
    """`RESN confidential/privacy` — програма сама каже, що запис закритий."""
    resn = _text(record, "RESN")
    return resn is not None and any(w in resn.lower() for w in ("confidential", "privacy"))


def _leftovers(record: Any, known: frozenset[str], where: str, ctx: _Ctx) -> None:
    """Підзаписи, яких імпорт не переносить, — у звіт як `SOUR.ABBR`, `OBJE._META`.

    🔴 Рахується й повтор тегу, з якого беруть лише перший (другий `FILE` запису
    медіа, другий `TEXT` цитати): мовчки загублений він виглядав би перенесеним."""
    seen: set[str] = set()
    for s in record.sub_records:
        if s.tag not in known or (s.tag in seen and s.tag not in _REPEATED):
            ctx.rep.subtags_skipped[f"{where}.{s.tag}"] += 1
        seen.add(s.tag)


def _repo_name(record: Any) -> str:
    """`NAME` запису `REPO`. ged4py розбирає будь-який `NAME` як ім'я людини —
    кортежем (ім'я, прізвище, суфікс), тож назву сховища складаємо назад."""
    value = _sub(record, "NAME")
    if isinstance(value, tuple):
        return " ".join(str(x) for x in value if x)
    return value if isinstance(value, str) else ""


def _tree_source_id(raw: str, ctx: _Ctx) -> str:
    """`S_<префікс>_<xref>`: префікс той самий, що в `aliases` (#44), — ручні
    картки джерел з ним не зіткнуться."""
    tail = re.sub(r"[^0-9A-Za-z_-]+", "_", raw.strip("@")).strip("_") or "X"
    return f"S_{ctx.opts.alias_prefix or 'GED'}_{tail}"


def _tree_source(record: Any, ctx: _Ctx) -> Source:
    """Запис `0 @S…@ SOUR` → картка `tree_source`. Не звірене джерело: на нього
    лише посилалося дерево, тож тип окремий від архівних справ."""
    title = (_text(record, "TITL") or _text(record, "AUTH")
             or next((t.splitlines()[0] for t in (_note_text(s.value, ctx)
                                                  for s in record.sub_records
                                                  if s.tag in ("NOTE", "SNOTE")) if t), None)
             or str(record.xref_id).strip("@"))
    _leftovers(record, _SOUR_RECORD, "SOUR", ctx)
    for s in record.sub_records:
        if s.tag == "REPO":
            _leftovers(s, frozenset(), "SOUR.REPO", ctx)
    repo = _sub(record, "REPO")
    repo_name = None
    if isinstance(repo, str) and repo in ctx.repos:
        ctx.repos_used.add(repo)
        repo_name = ctx.repos[repo] or None
    elif isinstance(repo, str) and _POINTER.match(repo) and repo != _VOID:
        ctx.broken(repo)
    body = [f"Джерело з дерева ({ctx.ged_name}): на нього посилалося дерево, не звірено. "
            f"Походження — [[{ctx.citation.source_id}]]."]
    for tag, label in (("PUBL", "Видання"), ("_APID", TREE_APID)):
        if v := _text(record, tag):
            body.append(md_text(f"{label}: {_plain(v)}"))
    body += [md_text(t) for t in (_note_text(s.value, ctx) for s in record.sub_records
                                  if s.tag in ("NOTE", "SNOTE")) if t]
    return Source(id=_tree_source_id(str(record.xref_id), ctx), type=TREE_SOURCE,
                  title=_plain(title), authority=_text(record, "AUTH"),
                  repository_ref=repo_name, url=_text(record, "WWW"),
                  notes="\n\n".join(body))


def _source_of(sour: Any, ctx: _Ctx) -> Source | None:
    """Картка джерела для посилання `SOUR`: за xref запису чи за текстом
    джерела без запису (однакові тексти — одна картка)."""
    value = sour.value
    if not isinstance(value, str) or not value.strip() or value == _VOID:
        return None
    if _POINTER.match(value):
        if value not in ctx.tree_sources:
            ctx.broken(value)
            return None
        return ctx.tree_sources[value]
    key = " ".join(value.split()).casefold()
    if key not in ctx.text_sources:
        n = len(ctx.text_sources) + 1
        ctx.text_sources[key] = Source(
            id=_tree_source_id(f"T{n}", ctx), type=TREE_SOURCE, title=_plain(value.strip()),
            notes=f"Джерело з дерева ({ctx.ged_name}) без окремого запису SOUR: "
                  f"на нього посилалося дерево, не звірено. Походження — "
                  f"[[{ctx.citation.source_id}]].")
    return ctx.text_sources[key]


@dataclass
class _SourRef:
    """Що несе посилання на джерело (`SOUR`), крім самого джерела."""

    page: str | None
    quote: str | None
    quay: str
    when: str | None
    #: Адреса й ID запису в програмі родоводу: `WWW: …`, `_APID: …`.
    ids: list[str]
    notes: list[str]


def _sour_ref(sour: Any, ctx: _Ctx) -> _SourRef:
    data = next((s for s in sour.sub_records if s.tag == "DATA"), None)
    ids: list[str] = []
    when = quote = None
    if data is not None:
        _leftovers(data, _SOUR_DATA, "SOUR.DATA", ctx)
        when, quote = _sub(data, "DATE"), _text(data, "TEXT")
        if url := _text(data, "WWW"):
            ids.append(f"WWW: {url}")
    if quote is None:
        # Джерело без запису (`2 SOUR Сімейна Біблія`) несе текст прямо під собою.
        quote = _text(sour, "TEXT")
        _leftovers(sour, _SOUR_REF | {"TEXT"}, "SOUR", ctx)
    else:
        _leftovers(sour, _SOUR_REF, "SOUR", ctx)
    ids += [f"{tag}: {v}" for tag in _SOUR_IDS if (v := _text(sour, tag))]
    page = _text(sour, "PAGE")
    return _SourRef(
        page=_plain(page) if page else None, quote=_plain(quote) if quote else None,
        quay=(_text(sour, "QUAY") or "").strip(), when=str(when) if when is not None else None,
        ids=ids, notes=[t for t in (_note_text(s.value, ctx) for s in sour.sub_records
                                    if s.tag in ("NOTE", "SNOTE")) if t])


def _tree_citation(sour: Any, ctx: _Ctx) -> Citation | None:
    """Посилання `SOUR` під подією → цитата факту: `PAGE`, `DATA.TEXT`, `QUAY`;
    `DATA.WWW`, `_APID`, `DATA.DATE`, `NOTE` — у `note`."""
    source = _source_of(sour, ctx)
    if source is None:
        return None
    ref = _sour_ref(sour, ctx)
    note = ["Цитата з дерева, не звірено.", *([f"Дата запису: {ref.when}"] if ref.when else []),
            *ref.ids, *ref.notes]
    return Citation(source_id=source.id, page=ref.page, quote=ref.quote,
                    confidence=_QUAY.get(ref.quay, "indirect"),  # type: ignore[arg-type]
                    accessed=ctx.citation.accessed, note="\n".join(note))


def _listed_sources(record: Any, ctx: _Ctx) -> list[str]:
    """Посилання на джерела з самої особи чи родини, з імені й зі статі — для них
    у моделі немає цитат, тож рядки тіла картки з `[[S_…]]`.

    🔴 Адреса й ID запису в програмі родоводу — окремим рядком (`TREE_IDS_LINE`): тіло
    картки друкує й відкритий сайт, а їх він прибирає."""
    rows: list[str] = []

    def add(sour: Any, what: str) -> None:
        source = _source_of(sour, ctx)
        if source is None:
            if what:
                ctx.rep.subtags_skipped["SOUR"] += 1
            return
        ref = _sour_ref(sour, ctx)
        bits = [ref.page, f"«{ref.quote}»" if ref.quote else None,
                f"дата запису: {ref.when}" if ref.when else None, *ref.notes,
                f"QUAY {ref.quay}" if ref.quay else None]
        said = " · ".join(md_text(" ".join(b.split())) for b in bits if b)
        rows.append(f"- {what}[[{source.id}]]" + (f" — {said}" if said else ""))
        if ref.ids:
            rows.append(TREE_IDS_LINE + md_text("; ".join(" ".join(_plain(x).split()) for x in ref.ids)))
        ctx.rep.tree_refs_listed += 1

    for sub in record.sub_records:
        if sub.tag == "SOUR":
            add(sub, "")
        elif sub.tag in ("NAME", "SEX"):
            label = "ім'я" if sub.tag == "NAME" else "стать"
            if sub.tag == "NAME":
                given, surname = _split_name(sub)
                form = " ".join(x for x in (given, surname) if x)
                label = f"ім'я «{md_text(form)}»" if form else label
            for s in sub.sub_records:
                if s.tag == "SOUR":
                    add(s, f"{label}: ")
    return rows


def program_prefix(program: str) -> str:
    """Префікс `aliases` для програми з `HEAD.SOUR` (назва чи її `NAME`)."""
    low = program.casefold()
    return next((pre for word, pre in _PROGRAM_PREFIX if word in low), "GED")


def _head_program(header: Any) -> str:
    """`HEAD.SOUR` і його `NAME` одним рядком — для `program_prefix`."""
    sour = header.sub_tag("SOUR") if header is not None else None
    if sour is None:
        return ""
    return " ".join(v for v in (sour.value, _text(sour, "NAME")) if isinstance(v, str))


def _prefixed(prefix: str, value: str) -> str:
    """`MH:I1` лишається `MH:I1`, а не `MH:MH:I1`: MyHeritage сам пише префікс у RIN."""
    return value if value.startswith(f"{prefix}:") else f"{prefix}:{value}"


def _source_id(sub: Any, prefix: str) -> str | None:
    """Один ID запису в чужій програмі — у вигляді для `aliases`, або None."""
    value = sub.value.strip() if isinstance(sub.value, str) else ""
    if not value:
        return None
    if sub.tag in ("_UID", "UID"):
        return f"UID:{value}"
    if sub.tag == "EXID":
        kind = _text(sub, "TYPE")
        return f"EXID:{kind}:{value}" if kind else f"EXID:{value}"
    if sub.tag == "_FSFTID":
        return f"EXID:https://www.familysearch.org/:{value}"
    if sub.tag == "REFN":
        return f"{prefix}:REFN:{value}"
    return f"{sub.tag}:{value}"  # AFN, RFN


#: Вид ID для звіту імпорту.
_ID_KIND = {"_UID": "UID", "UID": "UID", "_FSFTID": "EXID"}


def _record_ids(record: Any, key: str, opts: Options) -> list[tuple[str, str]]:
    """(вид, ID) запису: xref, `RIN` і (з `save_source_id`) решта `_ID_TAGS`, без повторів."""
    prefix = opts.alias_prefix or "GED"
    found: list[tuple[str, str]] = []
    if opts.save_source_id and not key.startswith("#"):
        found.append(("xref", _prefixed(prefix, key.strip("@"))))
    rin = _sub(record, "RIN")
    if isinstance(rin, str) and rin.strip():
        found.append(("RIN", _prefixed(prefix, rin.strip())))
    if opts.save_source_id:
        for sub in record.sub_records:
            if sub.tag in _ID_TAGS and (alias := _source_id(sub, prefix)):
                found.append((_ID_KIND.get(sub.tag, sub.tag), alias))
    out: dict[str, str] = {}
    for kind, alias in found:
        out.setdefault(alias, kind)
    return [(kind, alias) for alias, kind in out.items()]


def _aliases(record: Any, key: str, ctx: _Ctx) -> list[str]:
    """ID запису для `aliases` картки — з підрахунком за видами у звіт."""
    ids = _record_ids(record, key, ctx.opts)
    ctx.rep.source_ids.update(kind for kind, _ in ids)
    return [alias for _, alias in ids]


def _ref(xref: Any, table: dict[str, str], ctx: _Ctx) -> str | None:
    """Посилання на запис, якого у файлі немає, — пропуск, а не падіння імпорту."""
    if not isinstance(xref, str) or not xref or xref == _VOID:
        return None
    if xref not in table:
        ctx.broken(xref)
        return None
    return table[xref]


#: `PEDI` (GEDCOM 5.5.1 і 7) → тип зв'язку з обома батьками.
_PEDI: dict[str, ParentRelation] = {
    "birth": "birth", "adopted": "adopted", "foster": "foster", "sealing": "sealing",
    "other": "other", "unknown": "unknown"}
#: Ancestry `_FREL`/`_MREL` і фраза `PEDI OTHER` → тип зв'язку з одним із батьків.
_REL_WORDS: dict[str, ParentRelation] = {
    "natural": "birth", "birth": "birth", "biological": "birth", "adopted": "adopted",
    "step": "step", "foster": "foster", "guardian": "guardian", "sealed": "sealing",
    "sealing": "sealing", "unknown": "unknown", "private": "unknown", "related": "other",
    "other": "other"}


def _rel_word(value: str | None, ctx: _Ctx, table: dict[str, ParentRelation]
              ) -> ParentRelation | None:
    """Значення типу зв'язку з файлу; незнайоме — `other` і рядок у звіті."""
    word = (value or "").strip().casefold()
    if not word:
        return None
    if word in table:
        return table[word]
    ctx.rep.relation_values_unknown[word] += 1
    return "other"


def _pedi(famc: Any, ctx: _Ctx) -> ParentRelation | None:
    pedi = next((s for s in famc.sub_records if s.tag == "PEDI"), None)
    if pedi is None:
        return None
    kind = _rel_word(pedi.value if isinstance(pedi.value, str) else None, ctx, _PEDI)
    if kind == "other":
        # GEDCOM 7: `PEDI OTHER` + `PHRASE step` — фраза точніша за `other`.
        phrase = (_text(pedi, "PHRASE") or "").strip().casefold()
        kind = _REL_WORDS.get(phrase, "other")
    return kind


def _frel(sub: Any, ctx: _Ctx) -> ChildRelation | None:
    """`_FREL`/`_MREL` під `CHIL` родини чи `FAMC` особи (Ancestry, FTM)."""
    father = _rel_word(_text(sub, "_FREL"), ctx, _REL_WORDS)
    mother = _rel_word(_text(sub, "_MREL"), ctx, _REL_WORDS)
    if father is None and mother is None:
        return None
    return ChildRelation(father=father or "birth", mother=mother or "birth")


def _child_links(indi: list[Any], fams: list[Any], ctx: _Ctx
                 ) -> dict[tuple[str, str], ChildRelation]:
    """(xref дитини, xref родини) → тип зв'язку (#43).

    Джерела: `INDI.FAMC.PEDI` (обидва батьки разом), `_FREL`/`_MREL` під
    `FAM.CHIL` чи `INDI.FAMC` (окремо для батька й матері) і `INDI.ADOP.FAMC.ADOP`
    (`HUSB`/`WIFE`/`BOTH` — хто всиновив). Розійшлись `PEDI` і `_FREL`/`_MREL` —
    беремо другі, бо вони окремі для кожного з батьків, і рахуємо суперечність."""
    pedi: dict[tuple[str, str], ChildRelation] = {}
    split: dict[tuple[str, str], ChildRelation] = {}
    adopted: dict[tuple[str, str], str] = {}
    for r in indi:
        if not r.xref_id:
            continue
        cx = str(r.xref_id)
        for s in r.sub_records:
            if s.tag == "FAMC" and isinstance(s.value, str):
                if (kind := _pedi(s, ctx)) is not None:
                    pedi[(cx, s.value)] = ChildRelation(father=kind, mother=kind)
                if (rel := _frel(s, ctx)) is not None:
                    split[(cx, s.value)] = rel
            elif s.tag == "ADOP":
                for f in s.sub_records:
                    if f.tag == "FAMC" and isinstance(f.value, str):
                        adopted[(cx, f.value)] = (_text(f, "ADOP") or "BOTH").strip().upper()
    for r in fams:
        if not r.xref_id:
            continue
        for s in r.sub_records:
            if (s.tag == "CHIL" and isinstance(s.value, str)
                    and (rel := _frel(s, ctx)) is not None):
                split[(s.value, str(r.xref_id))] = rel
    chil = {(str(s.value), str(r.xref_id)) for r in fams if r.xref_id
            for s in r.sub_records if s.tag == "CHIL" and isinstance(s.value, str)}
    for r in indi:
        if not r.xref_id:
            continue
        cx = str(r.xref_id)
        for s in r.sub_records:
            link = (cx, s.value) if s.tag == "FAMC" and isinstance(s.value, str) else None
            if (link and link not in chil and cx not in ctx.famc_only.get(link[1], ())
                    and is_nonbirth(split.get(link) or pedi.get(link) or BIRTH)):
                ctx.famc_only.setdefault(link[1], []).append(cx)
    out: dict[tuple[str, str], ChildRelation] = {}
    for link in {*pedi, *split, *adopted}:
        rel = split.get(link) or pedi.get(link) or BIRTH
        if link in split and link in pedi and split[link] != pedi[link]:
            ctx.rep.relation_conflicts += 1
        if (who := adopted.get(link)) is not None:
            rel = ChildRelation(
                father="adopted" if who in ("HUSB", "BOTH") and rel.father == "birth"
                else rel.father,
                mother="adopted" if who in ("WIFE", "BOTH") and rel.mother == "birth"
                else rel.mother)
        out[link] = rel
    return out


def _parent_families(record: Any, key: str, ctx: _Ctx
                     ) -> tuple[tuple[Any, ...], str | None, list[str]]:
    """Усі FAMC особи → (використані підзаписи, рідна родина, інші).

    Основна — перша рідна з обох боків; немає такої — перша з одним рідним
    боком; немає й такої — перша за порядком (звіт: `nonbirth_primary`).
    `@VOID@` чи бите посилання першим не ховають справжніх батьків у другій."""
    seen: dict[str, tuple[Any, str, ChildRelation]] = {}
    for s in record.sub_records:
        if s.tag == "FAMC" and (fid := _ref(s.value, ctx.family_map, ctx)) and fid not in seen:
            seen[fid] = (s, str(s.value), ctx.links.get((key, str(s.value)), BIRTH))
    if not seen:
        return (), None, []
    rows = list(seen.items())
    primary = (next((fid for fid, (_, _, rel) in rows if not is_nonbirth(rel)), None)
               or next((fid for fid, (_, _, rel) in rows
                        if "birth" in (rel.father, rel.mother)), None))
    if primary is None:
        primary = rows[0][0]
        ctx.rep.nonbirth_primary += 1
    others = [fid for fid, _ in rows if fid != primary]
    for fid in others:
        ctx.other_links.add((key, seen[fid][1]))
    ctx.rep.other_parent_families += bool(others)
    return tuple(s for s, _, _ in seen.values()), primary, others


def _person(record: Any, key: str, ctx: _Ctx) -> Person:
    ctx.media_sink = []
    facts, sensitive = _record_facts(record, ctx)
    # Порядок медіа в картці: самої особи, її подій, джерел картки, імені й статі.
    from_facts, ctx.media_sink = ctx.media_sink, []
    spouse_families: list[str] = []
    for sub in record.sub_records:
        if sub.tag == "OBJE":
            if ctx.opts.import_media:
                _take_media(sub, ctx, "особа", None)
            elif (ref := _media(sub)) is not None:
                ctx.media_sink.append(("особа", None, ref))
        elif sub.tag == "FAMS":
            fid = _ref(sub.value, ctx.family_map, ctx)
            if fid:
                spouse_families.append(fid)
    own, ctx.media_sink = ctx.media_sink, []
    _record_source_media(record, ctx)
    famcs, parent_family, other_parents = _parent_families(record, key, ctx)
    _count_card(record, ctx, famcs)
    pid = ctx.person_map[key]
    ctx.person_media[pid] = [*own, *from_facts, *ctx.media_sink]
    ctx.media_sink = None
    private = (_is_private(facts, ctx.opts.private_born_after) or _restricted(record)
               or key in ctx.closed)
    if private:
        ctx.private_ids.add(pid)
    facts += _identifiers(sensitive, ctx.opts.include_identifiers and not private, ctx)
    sex = _sub(record, "SEX")
    return Person(
        id=pid,
        names=_names(record),
        sex=sex if sex in ("M", "F") else "U",
        private=private,
        parent_family=parent_family,
        other_parent_families=other_parents,
        spouse_families=spouse_families,
        aliases=_aliases(record, key, ctx),
        facts=facts,
        notes=_record_notes(record, ctx),
    )


def _family(record: Any, key: str, ctx: _Ctx) -> Family:
    husband = _ref(_sub(record, "HUSB"), ctx.person_map, ctx)
    wife = _ref(_sub(record, "WIFE"), ctx.person_map, ctx)
    # 🔴 Медіа родини — у картку живого з подружжя, щоб його ховала вже сама картка;
    # обоє померлі — чоловіка, а без нього дружини.
    spouses = [x for x in (husband, wife) if x]
    owner = next((x for x in spouses if x in ctx.private_ids), spouses[0] if spouses else None)
    ctx.media_sink = [] if owner and ctx.opts.import_media else None
    facts, sensitive = _record_facts(record, ctx)
    for sub in record.sub_records:
        if sub.tag == "OBJE" and ctx.media_sink is not None:
            _take_media(sub, ctx, "особа", None)
    _record_source_media(record, ctx)
    children: list[str] = []
    child_relations: dict[str, ChildRelation] = {}
    # Дитина з `INDI.FAMC` нерідного типу без `CHIL` — так, ніби `CHIL` стояв
    # у кінці: інакше тип губився б, а `check` бачив би однобічне посилання.
    xrefs = [str(s.value) for s in record.sub_records
             if s.tag == "CHIL" and isinstance(s.value, str)]
    for xref in [*xrefs, *ctx.famc_only.get(key, [])]:
        if not (cid := _ref(xref, ctx.person_map, ctx)) or cid in children:
            continue
        children.append(cid)
        link = (xref, key)
        rel = ctx.links.get(link, BIRTH)
        if link in ctx.other_links and not is_nonbirth(rel):
            # Друга батьківська родина без типу у файлі: рідною її не назвати —
            # тоді дитина мала б дві рідні родини.
            rel = UNKNOWN
        if is_nonbirth(rel):
            child_relations[cid] = rel
            ctx.rep.child_relations.update(
                f"{side}: {kind}" for side, kind in (("батько", rel.father),
                                                     ("мати", rel.mother)) if kind != "birth")
    _count_card(record, ctx)
    if owner and ctx.media_sink is not None:
        ctx.person_media[owner] += [
            # «Основне» тут — фото родини, а не портрет цієї особи.
            (FAMILY_ORIGIN, f"{FAMILY_ORIGIN}, {origin}" if origin else FAMILY_ORIGIN,
             ref.model_copy(update={"primary": False}))
            for _where, origin, ref in ctx.media_sink]
    ctx.media_sink = None
    # Контакти родини — лише коли ніхто з її людей не прихований: адреса родини
    # з живою дитиною — адреса живої людини.
    allowed = (ctx.opts.include_identifiers and not _restricted(record)
               and not ({husband, wife, *children} & ctx.private_ids))
    facts += _identifiers(sensitive, allowed, ctx)
    return Family(
        id=ctx.family_map[key],
        husband=husband,
        wife=wife,
        children=children,
        child_relations=child_relations,
        facts=facts,
        aliases=_aliases(record, key, ctx),
        notes=_record_notes(record, ctx),
    )


#: `TYPE` факту, що несе інше ім'я особи (Ancestry: `1 FACT … / 2 TYPE AKA`).
_AKA_TYPES = frozenset({"aka", "a.k.a.", "also known as"})


def _aka(sub: Any) -> str | None:
    """Інше ім'я з `FACT`/`EVEN` з `TYPE AKA` чи з `_AKA` (FTM, Legacy)."""
    if sub.tag == "_AKA" or (sub.tag in ("FACT", "EVEN")
                             and (_text(sub, "TYPE") or "").strip().casefold() in _AKA_TYPES):
        # `_AKA John /Koval/` — прізвище в скісних, як у NAME: риски не частина імені.
        value = " ".join(_plain(sub.value).replace("/", " ").split())             if isinstance(sub.value, str) else ""
        return value or None
    return None


def _names(record: Any) -> list[NameVariant]:
    names: list[NameVariant] = []
    for sub in record.sub_records:
        if sub.tag == "NAME":
            given, surname = _split_name(sub)
            form = " ".join(p for p in (given, surname) if p) or "—"
            names.append(NameVariant(form=form, lang=_guess_lang(form), primary=not names,
                                     given=given, surname=surname))
        elif (aka := _aka(sub)) and not _restricted(sub) and not _is_sensitive(sub):
            # Ancestry так пише інші варіанти імені (#43, R15): досі вони ставали
            # фактом «Fact (AKA)» і пошук за ними картки не знаходив.
            names.append(NameVariant(form=aka, lang=_guess_lang(aka), primary=not names))
    return names or [NameVariant(form="—", primary=True)]


def _split_name(sub: Any) -> tuple[str | None, str | None]:
    """(ім'я, прізвище) з NAME. Дочірні GIVN/SURN надійніші за кортеж значення."""
    given: str | None = None
    surname: str | None = None
    val = sub.value
    if isinstance(val, tuple) and val:
        given = val[0] or None
        surname = val[1] if len(val) > 1 and val[1] else None
    for s in sub.sub_records:
        if s.tag == "GIVN" and isinstance(s.value, str) and s.value:
            given = s.value
        elif s.tag == "SURN" and isinstance(s.value, str) and s.value:
            surname = s.value
    return given, surname


def _marks(records: Iterable[Any]) -> dict[str, str]:
    """Мітки дерева Ancestry за xref: `0 @T1@ _MTTAG` / `1 NAME Direct Ancestor`.

    ged4py ділить NAME на ім'я й прізвище і тут: назва мітки — їх склейка.
    """
    out: dict[str, str] = {}
    for r in records:
        name = r.sub_tag("NAME")
        text = " ".join(p.strip() for p in _split_name(name) if p and p.strip()) if name else ""
        if r.xref_id and text:
            out[str(r.xref_id)] = text
    return out


#: `_MTYPE` Ancestry (чи `FORM.TYPE`) → тип медіа канону.
_MTYPE_PHOTO = frozenset({"portrait", "headstone", "photo", "image", "picture"})
_MTYPE_OTHER = frozenset({"story", "other"})
_FORMAT_PHOTO = frozenset({"jpg", "jpeg", "png", "gif", "tif", "tiff", "bmp", "webp"})


def _media_type(mtype: str | None, fmt: str | None) -> Literal["photo", "document", "other"]:
    m = (mtype or "").strip().casefold()
    if m in _MTYPE_PHOTO:
        return "photo"
    if m in _MTYPE_OTHER:
        return "other"
    if m:
        return "document"  # *certificate, document, newspaperarticle, census…
    if (fmt or "").strip().casefold().lstrip(".") in _FORMAT_PHOTO or not fmt:
        return "photo"
    return "document"


def _media_ref(sub: Any, ctx: _Ctx) -> MediaRef | None:
    """`OBJE` (вбудований чи посилання на запис `0 @O…@ OBJE`) → `MediaRef`.

    Файлу в експорті може не бути (Ancestry): тоді медіа — це `external_id`
    (`_OID` чи xref запису) і підпис із `TITL`, `_DSCR`, `DATE`, `PLAC`. Адресу
    в програмі родоводу не складаємо: вигадана адреса гірша за жодну."""
    record, xref = sub, None
    if isinstance(sub.value, str) and _POINTER.match(sub.value):
        if sub.value == _VOID:
            return None
        if sub.value not in ctx.media_records:
            ctx.broken(sub.value)
            return None
        record, xref = ctx.media_records[sub.value], sub.value
        ctx.media_used.add(sub.value)
    file = next((s for s in record.sub_records if s.tag == "FILE"), None)
    url = file.value.strip() if file is not None and isinstance(file.value, str) else ""
    form = next((s for s in [*(file.sub_records if file is not None else []),
                             *record.sub_records] if s.tag == "FORM"), None)
    fmt = form.value.strip() if form is not None and isinstance(form.value, str) else ""
    mtype = (_text(form, "_MTYPE") or _text(form, "TYPE")) if form is not None else None
    title = (_text(file, "TITL") if file is not None else None) or _text(record, "TITL")
    dscr = _text(record, "_DSCR")
    when = _sub(record, "DATE")
    oid = _text(record, "_OID")
    prefix = ctx.opts.alias_prefix or "GED"
    ext = (_prefixed(prefix, oid.strip()) if oid else
           _prefixed(prefix, xref.strip("@")) if xref else None)
    if not url and not ext:
        return None
    head = " — ".join(_plain(t) for t in (title, dscr) if t)
    bits = [b for b in (head, _plain(str(when)) if when is not None else "",
                        _plain(_text(record, "PLAC") or "")) if b]
    return MediaRef(url=url or None, caption=" · ".join(bits) or None,
                    type=_media_type(mtype, fmt), external_id=ext, format=fmt or None,
                    primary=(_text(sub, "_PRIM") or "").strip().upper().startswith("Y"))


def _media_leftovers(record: Any, known: frozenset[str], ctx: _Ctx) -> None:
    """Неперенесене в записі медіа чи вбудованому `OBJE` — разом із `FILE` і `FORM`."""
    _leftovers(record, known, "OBJE", ctx)
    files = [s for s in record.sub_records if s.tag == "FILE"]
    for file in files:
        _leftovers(file, frozenset({"FORM", "TITL"}), "OBJE.FILE", ctx)
    for s in (s for holder in [record, *files] for s in holder.sub_records if s.tag == "FORM"):
        _leftovers(s, frozenset({"TYPE", "_MTYPE"}), "OBJE.FORM", ctx)


def _take_media(sub: Any, ctx: _Ctx, where: str, origin: str | None) -> None:
    """Посилання `OBJE` чи вбудоване медіа — у медіа особи; `origin` — звідки посилання,
    для підпису. Не взяте рахується: `OBJE` самої особи — у таблиці тегів
    (`_count_card`), решта — серед підзаписів."""
    ref = _media_ref(sub, ctx) if ctx.media_sink is not None and ctx.opts.import_media else None
    if ref is None or ctx.media_sink is None:
        if where != "особа":
            ctx.rep.subtags_skipped["OBJE"] += 1
        return
    ctx.media_sink.append((where, origin, ref))
    if isinstance(sub.value, str) and _POINTER.match(sub.value):
        # Сам запис рахує `import_file` — раз, хоч би скільки на нього посилань.
        _leftovers(sub, _OBJE_REF, "OBJE", ctx)
    else:
        _media_leftovers(sub, _OBJE_RECORD | _OBJE_REF, ctx)


def _citation_media(sour: Any, ctx: _Ctx) -> None:
    """Скан під посиланням на джерело — у медіа особи з підписом «джерело: …»."""
    value = sour.value if isinstance(sour.value, str) else ""
    title = ctx.source_titles.get(value) or ("" if _POINTER.match(value) else value.strip())
    for s in sour.sub_records:
        if s.tag == "OBJE":
            _take_media(s, ctx, "джерело", f"джерело: {_plain(title)}" if title else "джерело")


def _record_source_media(record: Any, ctx: _Ctx) -> None:
    """Скани під джерелами самої картки, імені й статі. Самі джерела — рядками тіла
    картки (`_listed_sources`), а без `--import-sources` — у звіт."""
    for sub in record.sub_records:
        if sub.tag == "SOUR":
            _citation_media(sub, ctx)
        elif sub.tag in ("NAME", "SEX"):
            for s in sub.sub_records:
                if s.tag == "SOUR":
                    _citation_media(s, ctx)
                    if not ctx.opts.import_sources:
                        ctx.rep.subtags_skipped["SOUR"] += 1


def _unique_media(found: list[tuple[str, str | None, MediaRef]], ctx: _Ctx) -> list[MediaRef]:
    """Одне медіа, на яке особа посилається з кількох місць, — один рядок
    (за `external_id`); `primary` — з будь-якого посилання.

    Підпис називає всі місця: «Свідоцтво (подія: народження; джерело: Метрика)».
    Зв'язок скану з фактом і джерелом тримається лише на ньому."""
    out: dict[Any, MediaRef] = {}
    origins: dict[Any, list[str]] = {}
    for where, origin, ref in found:
        key = ref.external_id or (ref.url, ref.caption)
        if key not in out:
            out[key] = ref
            if ctx.opts.import_media:
                ctx.rep.media[where] += 1
                ctx.rep.media_without_file += not (ref.url or ref.path)
        elif ref.primary and not out[key].primary:
            out[key] = out[key].model_copy(update={"primary": True})
        if ctx.opts.import_media:
            ctx.rep.media_refs[where] += 1
        if (place := origin or PERSON_ORIGIN) not in origins.setdefault(key, []):
            origins[key].append(place)
    for places in origins.values():
        # «особа» в підписі — лише поруч із родиною: інакше фото родини не відрізнити від портрета.
        if PERSON_ORIGIN in places:
            places.remove(PERSON_ORIGIN)
            if any(x.startswith(FAMILY_ORIGIN) for x in places):
                places.insert(0, PERSON_ORIGIN)
    return [ref.model_copy(update={"caption": f"{ref.caption} ({said})" if ref.caption else said})
            if (said := "; ".join(origins.get(key, []))) else ref for key, ref in out.items()]


def _media(sub: Any) -> MediaRef | None:
    url = caption = None
    for s in sub.sub_records:
        if s.tag == "FILE" and isinstance(s.value, str):
            url = s.value
        elif s.tag == "TITL" and isinstance(s.value, str):
            caption = s.value
    return MediaRef(url=url, caption=caption, type="photo") if url else None


def _is_private(facts: Iterable[Fact], born_after: int) -> bool:
    """Живий, поки не доведено протилежне: без смерті й без року народження — теж.

    Поховання, кремація, заповіт (`AFTER_DEATH`) — теж смерть, як і для `canon
    check` та відкритого сайту. Рік народження — верхня межа: «після 1900» живого
    не виключає, а з «між 1900 і 1990» береться 1990.
    """
    birth_year: int | None = None
    for f in facts:
        if f.type == "death" or f.type in AFTER_DEATH:
            return False
        if f.type == "birth" and (s := span_of(f.date)) and s.hi is not None:
            birth_year = s.hi
    return birth_year is None or birth_year >= born_after


def _convert_date(dv: Any) -> GedDate | None:
    """ged4py DateValue → GedDate; дата словами (`_DATE_WORDS`) — після їх заміни."""
    if (got := _gedcom_date(dv)) is not None:
        return got
    text = getattr(dv, "phrase", None) or str(dv)
    words = _DATE_WORD.sub(lambda m: _DATE_WORDS[m.group(1).lower()], text)
    if words == text:
        return None
    from ged4py.date import DateValue
    return _gedcom_date(DateValue.parse(words))


def _gedcom_date(dv: Any) -> GedDate | None:
    """DateValue → GedDate або None, якщо дати не зрозуміли.

    🔴 ged4py бере будь-яке слово за місяць («12 Juni 1900»): від дати з
    незнайомим лишався рік, і ніщо про це не казало.
    """
    cls = type(dv).__name__
    parts = [d for a in ("date", "date1", "date2") if (d := getattr(dv, a, None)) is not None]
    if any(d.month and str(d.month).upper() not in _MONTHS for d in parts):
        return None

    def value(cal: Any) -> tuple[str, str]:
        y = cal.year
        m = _MONTHS.get(str(cal.month).upper()) if cal.month else None
        d = cal.day
        if y and m and d:
            return f"{y:04d}-{m:02d}-{d:02d}", "day"
        if y and m:
            return f"{y:04d}-{m:02d}", "month"
        return (f"{y:04d}", "year") if y else (str(cal), "year")

    simple = {"DateValueSimple": "exact", "DateValueAbout": "about",
              "DateValueBefore": "before", "DateValueAfter": "after",
              "DateValueEstimated": "estimated", "DateValueInterpreted": "estimated",
              "DateValueCalculated": "calculated",
              "DateValueFrom": "after", "DateValueTo": "before"}
    if cls in simple:
        v, p = value(dv.date)
        return GedDate(value=v, precision=p, qualifier=simple[cls])  # type: ignore[arg-type]
    if cls in ("DateValueRange", "DateValuePeriod"):
        d1 = getattr(dv, "date1", None) or getattr(dv, "from_date", None)
        d2 = getattr(dv, "date2", None) or getattr(dv, "to_date", None)
        if d1 and d2:
            v1, p = value(d1)
            v2, _ = value(d2)
            return GedDate(value=v1, precision=p, qualifier="between",  # type: ignore[arg-type]
                           range_end=v2)
        if d1:
            v, p = value(d1)
            return GedDate(value=v, precision=p, qualifier="after")  # type: ignore[arg-type]
        if d2:
            v, p = value(d2)
            return GedDate(value=v, precision=p, qualifier="before")  # type: ignore[arg-type]
    return None


def _guess_lang(s: str) -> LangCode:
    """Грубо: ї/є/і/ґ → uk; інша кирилиця → ru; латиниця → en."""
    if any(ch in s for ch in "їєіІЇЄҐґ"):
        return "uk"
    if any("Ѐ" <= ch <= "ӿ" for ch in s):
        return "ru"
    return "en"
