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

import io
import re
import shutil
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal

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
from nyshporka.models.common import LangCode
from nyshporka.models.fact import FactStatus, FactType
from nyshporka.storage.files import write_entity

_MONTHS = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}

#: Тег першого рівня → тип факту. Однаково для INDI і FAM: тег, якого програма
#: не мала б класти в родину, однаково не губиться.
_TYPED: dict[str, FactType] = {
    "BIRT": "birth", "DEAT": "death", "BAPM": "baptism", "CHR": "baptism",
    "CHRA": "baptism", "BURI": "burial", "CREM": "cremation",
    "EMIG": "emigration", "IMMI": "immigration", "NATU": "naturalization",
    "CENS": "census", "RESI": "residence", "CONF": "confirmation",
    "PROB": "probate", "WILL": "will", "GRAD": "graduation", "RETI": "retirement",
    "OCCU": "occupation", "_EMPLOY": "occupation", "EDUC": "education",
    "_DEG": "education", "RELI": "religion", "NATI": "nationality",
    "DSCR": "description", "TITL": "title", "_MILT": "military",
    "MARR": "marriage", "DIV": "divorce", "ENGA": "engagement",
}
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
    "BLES": "Blessing", "ADOP": "Adoption", "ORDN": "Ordination",
    "PROP": "Property", "CAST": "Caste", "NCHI": "Number of children",
    "NMR": "Number of marriages", "_MDCL": "Medical", "_FUN": "Funeral",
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
#: Те, що свідомо не переноситься, — з причиною для звіту.
_ID_REASON = "ID запису в чужій програмі (#44)"
_CHAN_REASON = "службове: коли запис правили в програмі"
_SKIPPED: dict[str, str] = {
    "SOUR": "цитата дерева: цитатою всіх фактів є сам файл GEDCOM",
    "CHAN": _CHAN_REASON, "CREA": _CHAN_REASON, "_UPD": _CHAN_REASON,
    "_UID": _ID_REASON, "UID": _ID_REASON, "REFN": _ID_REASON, "AFN": _ID_REASON,
    "RFN": _ID_REASON, "EXID": _ID_REASON, "_FSFTID": _ID_REASON,
    "SUBM": "службове: хто надіслав файл",
    "ANCI": "службове: інтереси дослідника", "DESI": "службове: інтереси дослідника",
    "ASSO": "зв'язок поза родиною (хрещені, свідки): у моделі канону його немає",
    "ALIA": "посилання на ймовірного двійника: їх зводять руками",
    "_PHOTO": "посилання на медіа-запис, а не файл",
}
#: Теги, що стають не фактом, а частиною картки: ім'я, стать, зв'язки, медіа,
#: псевдонім, нотатки, обмеження доступу.
_CARD = frozenset({"NAME", "SEX", "FAMC", "FAMS", "HUSB", "WIFE", "CHIL", "OBJE",
                   "RIN", "NOTE", "SNOTE", "RESN"})
#: Підзаписи події, які переносяться; решта рахується у звіті як пропущена.
_FACT_SUBTAGS = frozenset({"DATE", "PLAC", "TYPE", "NOTE", "SNOTE", "AGE", "CAUS",
                           "_DCAUSE", "ADDR", "HUSB", "WIFE"})
_ADDR_PARTS = ("ADR1", "ADR2", "ADR3", "CITY", "STAE", "POST", "CTRY")
_POINTER = re.compile(r"^@[^@]+@$")


class GedcomError(ValueError):
    """Імпорт не почато — з поясненням, що зробити."""


@dataclass
class Options:
    source_id: str = "S_GEDCOM"
    source_title: str = ""
    authority: str = ""
    #: Префікс для ідентифікаторів записів у чужій програмі (`RIN`) — щоб
    #: зв'язок «ця картка = той запис» пережив імпорт.
    alias_prefix: str = "GED"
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

    def as_dict(self) -> dict[str, Any]:
        return {"typed": self.typed, "other": self.other, "card": self.card,
                "skipped": dict(self.skipped), "unknown": self.unknown}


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
    #: Підзаписи подій, які не переносяться (`SOUR` під подією тощо).
    subtags_skipped: dict[str, int] = field(default_factory=dict)
    #: Записи нульового рівня, крім осіб, родин і нотаток, на які є посилання.
    records_skipped: dict[str, int] = field(default_factory=dict)
    #: Посилання на запис, якого у файлі немає (родина, особа, нотатка).
    broken_refs: list[str] = field(default_factory=list)
    #: Дати, яких розбирач не зрозумів: їхній текст лежить у `note` факту.
    dates_as_text: int = 0

    @property
    def sensitive_skipped(self) -> int:
        return sum(sum(c.skipped.values()) for t, c in self.tags.items() if t in _SENSITIVE)

    def as_dict(self) -> dict[str, Any]:
        return {"persons": self.persons, "families": self.families, "places": self.places,
                "private": self.private, "preprocess_fixes": self.preprocess_fixes,
                "source_id": self.source_id, "copied_to": self.copied_to,
                "written": self.written,
                "tags": {t: c.as_dict() for t, c in sorted(self.tags.items())},
                "subtags_skipped": dict(sorted(self.subtags_skipped.items())),
                "records_skipped": dict(sorted(self.records_skipped.items())),
                "broken_refs": list(self.broken_refs),
                "dates_as_text": self.dates_as_text,
                "sensitive_skipped": self.sensitive_skipped}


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
    #: ID канону осіб, позначених `private`: родині з ними контакти не пишуться.
    private_ids: set[str] = field(default_factory=set)
    skipped_refs: list[str] = field(default_factory=list)
    tags: dict[str, TagCount] = field(default_factory=dict)
    subtags_skipped: dict[str, int] = field(default_factory=dict)
    dates_as_text: int = 0

    def count(self, tag: str, bucket: Literal["typed", "other", "card", "skipped"],
              reason: str = "") -> None:
        c = self.tags.setdefault(tag, TagCount())
        if bucket == "skipped":
            c.skipped[reason] = c.skipped.get(reason, 0) + 1
        else:
            setattr(c, bucket, getattr(c, bucket) + 1)

    def broken(self, xref: str) -> None:
        if xref not in self.skipped_refs:
            self.skipped_refs.append(xref)


# ── передобробка ─────────────────────────────────────────────────────────────
_LEVEL = re.compile(rb"^\s*\d+ ")
_CONC = b"2 CONC "


def fix_orphan_continuations(data: bytes) -> tuple[bytes, int]:
    """Приклеїти рядки NOTE, які програма перенесла без `n CONC`.

    MyHeritage кладе в NOTE фрагменти HTML з голими переносами рядка; за
    GEDCOM 5.5.1 кожен рядок починається з рівня й тегу, і строгий парсер на
    такому падає. Лікується лише рядок одразу після NOTE/CONC/CONT — усе інше
    лишається помилкою файлу, а не нашою здогадкою.
    """
    lines = data.split(b"\n")
    fixes = 0
    for i, line in enumerate(lines):
        if not line.strip(b"\r") or _LEVEL.match(line) or line.startswith(b"\xef\xbb\xbf"):
            continue
        if i > 0 and _is_note_context(lines[i - 1]):
            lines[i] = _CONC + line
            fixes += 1
    return b"\n".join(lines), fixes


def _is_note_context(line: bytes) -> bool:
    if not _LEVEL.match(line):
        return False
    head = line.split(b" ", 2)
    return len(head) >= 2 and head[1] in (b"NOTE", b"CONC", b"CONT")


# ── імпорт ───────────────────────────────────────────────────────────────────
def canon_is_empty(canonical: Path) -> bool:
    """Жодної картки — ні особи, ні родини, ні місця, ні джерела.

    🔴 Усі чотири теки: імпорт нумерує місця й джерела з одиниці, і ручна
    картка місця з координатами інакше мовчки ставала першим місцем дерева.
    """
    return not any(any((canonical / k).glob("*.md"))
                   for k in ("persons", "families", "places", "sources"))


def import_file(root: Path, ged_path: Path, opts: Options | None = None, *,
                dry_run: bool = False) -> ImportReport:
    try:
        from ged4py.parser import GedcomReader
    except ImportError as exc:
        raise GedcomError("для імпорту потрібен ged4py: pip install nyshporka[gedcom]") from exc

    opts = opts or Options()
    canonical = root / "data" / "canonical"
    if not ged_path.is_file():
        raise GedcomError(f"файлу немає: {ged_path}")
    if not canon_is_empty(canonical):
        raise GedcomError(
            "канон у просторі вже є — імпорт лише засіває порожній. Злиття з "
            "наявним не робиться: воно перетерло б правлене або наплодило двійників")

    data, fixes = fix_orphan_continuations(ged_path.read_bytes())
    try:
        with GedcomReader(io.BytesIO(data)) as g:
            indi = list(g.records0("INDI"))
            fams = list(g.records0("FAM"))
            notes = {str(r.xref_id): r.value for r in g.records0("NOTE")
                     if r.xref_id and isinstance(r.value, str)}
            level0 = [str(r.tag) for r in g.records0()]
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
    ctx = _Ctx(
        person_map={str(r.xref_id): person_id(i + 1) for i, r in enumerate(indi)},
        family_map={str(r.xref_id): family_id(i + 1) for i, r in enumerate(fams)},
        places=_collect_places([*indi, *fams]),
        citation=Citation(source_id=source.id, confidence="indirect", accessed=date.today(),
                          note=f"Перенесено з GEDCOM ({ged_path.name})."),
        opts=opts,
        notes=notes,
    )
    persons = [_person(r, ctx) for r in indi]
    families = [_family(r, ctx) for r in fams]

    records_skipped: dict[str, int] = {}
    for tag in level0:
        if tag not in ("HEAD", "TRLR", "INDI", "FAM", "NOTE"):
            records_skipped[tag] = records_skipped.get(tag, 0) + 1
    if unused := len(set(notes) - ctx.notes_used):
        records_skipped["NOTE"] = unused
    rep = ImportReport(persons=len(persons), families=len(families),
                       places=len(ctx.places), private=sum(p.private for p in persons),
                       preprocess_fixes=fixes, source_id=source.id,
                       copied_to=dest.relative_to(root).as_posix(),
                       tags=ctx.tags, subtags_skipped=ctx.subtags_skipped,
                       records_skipped=records_skipped, broken_refs=list(ctx.skipped_refs),
                       dates_as_text=ctx.dates_as_text)
    if dry_run:
        return rep

    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        shutil.copy2(ged_path, dest)
    for kind, items in (("persons", persons), ("families", families),
                        ("places", list(ctx.places.values())), ("sources", [source])):
        for e in items:
            write_entity(canonical / kind / f"{e.id}.md", e)
    rep.written = True
    return rep


def _collect_places(records: Iterable[Any]) -> dict[str, Place]:
    names: list[str] = []
    for record in records:
        for sub in record.sub_records:
            for sub2 in sub.sub_records:
                if sub2.tag == "PLAC" and isinstance(sub2.value, str) and sub2.value \
                        and sub2.value not in names:
                    names.append(sub2.value)
    out: dict[str, Place] = {}
    for i, raw in enumerate(names):
        # GEDCOM PLAC іде від найвужчого (село) до країни; `admin` канону — навпаки.
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        name = parts[0] if parts else raw
        out[raw] = Place(id=place_id(i + 1), name=name,
                         name_variants={_guess_lang(name): name}, admin=list(reversed(parts)))
    return out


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
    if not _POINTER.match(value):
        return value
    if value not in ctx.notes:
        ctx.broken(value)
        return ""
    ctx.notes_used.add(value)
    return ctx.notes[value]


def _address(sub: Any) -> str:
    """ADDR зі склеєним CONT і частинами (місто, країна…) одним рядком."""
    head = sub.value.replace("\n", ", ") if isinstance(sub.value, str) else ""
    parts = [p for p in (_text(sub, t) for t in _ADDR_PARTS) if p and p not in head]
    return ", ".join(x for x in (head, *parts) if x)


def _fact(kind: FactType, label: str | None, sub: Any, ctx: _Ctx) -> Fact:
    """Подія чи атрибут цілком: DATE, PLAC, TYPE, значення, CAUS, NOTE, AGE, ADDR.

    `label` — мітка для `other`, коли в тегу немає `TYPE`. Значення `Y`
    (`1 DEAT Y`) — прапорець «подія була», а не текст.
    """
    raw = sub.value if isinstance(sub.value, str) and sub.value and sub.value != "Y" else None
    cause = _text(sub, "CAUS") or _text(sub, "_DCAUSE")
    note: list[str] = []
    body = raw
    if cause and kind == "death":
        body = cause
    elif cause:
        note.append(f"Причина: {cause}")
    head = _text(sub, "TYPE") or label
    value = f"{head}: {body}" if head and body else (head or body)

    dv = _sub(sub, "DATE")
    when = _convert_date(dv) if dv is not None else None
    if dv is not None and when is None:
        # Дату, якої розбирач не зрозумів («Abt. 1850», «весна 1897»), не
        # викидаємо: дослідник прочитає її сам.
        note.append(f"Дата: {getattr(dv, 'phrase', None) or dv}")
        ctx.dates_as_text += 1
    raw_place = _sub(sub, "PLAC")
    where = ctx.places[raw_place].id if isinstance(raw_place, str) and raw_place in ctx.places else None

    for s in sub.sub_records:
        if s.tag == "AGE" and isinstance(s.value, str) and s.value:
            note.append(f"Вік: {s.value}")
        elif s.tag in ("HUSB", "WIFE") and (age := _text(s, "AGE")):
            note.append(f"Вік {'чоловіка' if s.tag == 'HUSB' else 'дружини'}: {age}")
        elif s.tag == "ADDR" and (addr := _address(s)):
            note.append(f"Адреса: {addr}")
        elif s.tag in ("NOTE", "SNOTE") and (text := _note_text(s.value, ctx)):
            note.append(text)
        elif s.tag not in _FACT_SUBTAGS:
            ctx.subtags_skipped[s.tag] = ctx.subtags_skipped.get(s.tag, 0) + 1
    return Fact(type=kind, date=when, place_id=where, value=value, note="\n".join(note),
                citations=[ctx.citation], status=_status(bool(when or where or body), ctx.opts))


def _record_facts(record: Any, ctx: _Ctx) -> tuple[list[Fact], list[Any], list[Any]]:
    """Факти запису з таблиць; чутливе й `_DCAUSE` — окремо, на потім.

    Частини картки (`_CARD`) рахує `_count_card`; тут — усе інше.
    """
    facts: list[Fact] = []
    sensitive: list[Any] = []
    causes: list[Any] = []
    for sub in record.sub_records:
        tag = sub.tag
        if tag in _CARD:
            continue
        if tag in _TYPED:
            facts.append(_fact(_TYPED[tag], None, sub, ctx))
            ctx.count(tag, "typed")
        elif tag in _OTHER:
            facts.append(_fact("other", _OTHER[tag], sub, ctx))
            ctx.count(tag, "other")
        elif tag in _SENSITIVE:
            sensitive.append(sub)
        elif tag in _SKIPPED:
            ctx.count(tag, "skipped", _SKIPPED[tag])
        elif tag == "_DCAUSE":
            causes.append(sub)
        else:
            # Невідомий тег не губиться: `other` із самим тегом за мітку.
            facts.append(_fact("other", tag, sub, ctx))
            ctx.count(tag, "other")
            ctx.tags[tag].unknown = True
    return facts, sensitive, causes


def _death_causes(causes: list[Any], facts: list[Fact], ctx: _Ctx) -> None:
    """`_DCAUSE` першого рівня (Ancestry) → значення факту смерті.

    🔴 Без `DEAT` смерть НЕ створюється: факт смерті знімає з особи `private`, і
    причина з чужого дерева відкрила б сайтові живу людину. Тоді — `other`.
    """
    for sub in causes:
        cause = sub.value if isinstance(sub.value, str) and sub.value else None
        death = next((f for f in facts if f.type == "death"), None)
        if death is None:
            facts.append(_fact("other", "Cause of death", sub, ctx))
            ctx.count("_DCAUSE", "other")
            continue
        if cause and not death.value:
            death.value = cause
        elif cause and cause != death.value:
            death.note = "\n".join(x for x in (death.note, f"Причина смерті: {cause}") if x)
        ctx.count("_DCAUSE", "typed")


def _identifiers(sensitive: list[Any], allowed: bool, ctx: _Ctx) -> list[Fact]:
    """Ідентифікатори й контакти: `other`, якщо дозволено, інакше пропуск з причиною."""
    facts: list[Fact] = []
    for sub in sensitive:
        if allowed:
            fact = _fact("other", _SENSITIVE[sub.tag], sub, ctx)
            if sub.tag == "ADDR" and (addr := _address(sub)):
                fact.value = f"{_SENSITIVE['ADDR']}: {addr}"
            facts.append(fact)
            ctx.count(sub.tag, "other")
        elif ctx.opts.include_identifiers:
            ctx.count(sub.tag, "skipped", "чутливе: особа жива (private)")
        else:
            ctx.count(sub.tag, "skipped", "чутливе: потрібен --include-identifiers")
    return facts


def _record_notes(record: Any, ctx: _Ctx) -> str:
    """NOTE першого рівня (і за посиланням) → тіло картки з позначкою джерела."""
    texts = [t for t in (_note_text(s.value, ctx) for s in record.sub_records
                         if s.tag in ("NOTE", "SNOTE")) if t]
    return "### З GEDCOM\n\n" + "\n\n".join(texts) if texts else ""


def _count_card(record: Any, ctx: _Ctx) -> None:
    """Частини картки — у звіт; те, що з них не вмістилось, — пропуском з причиною."""
    famc_seen = False
    for s in record.sub_records:
        if s.tag not in _CARD:
            continue
        if s.tag == "FAMC" and famc_seen:
            ctx.count(s.tag, "skipped", "друга батьківська родина: канон тримає одну (#43)")
        elif s.tag == "OBJE" and _media(s) is None:
            ctx.count(s.tag, "skipped", "медіа без FILE або посилання на запис OBJE")
        else:
            famc_seen = famc_seen or s.tag == "FAMC"
            ctx.count(s.tag, "card")


def _restricted(record: Any) -> bool:
    """`RESN confidential/privacy` — програма сама каже, що запис закритий."""
    resn = _text(record, "RESN")
    return resn is not None and any(w in resn.lower() for w in ("confidential", "privacy"))


def _aliases(record: Any, ctx: _Ctx) -> list[str]:
    rin = _sub(record, "RIN")
    return [f"{ctx.opts.alias_prefix}:{rin}"] if isinstance(rin, str) and rin else []


def _ref(xref: Any, table: dict[str, str], ctx: _Ctx) -> str | None:
    """Посилання на запис, якого у файлі немає, — пропуск, а не падіння імпорту."""
    if not isinstance(xref, str) or not xref:
        return None
    if xref not in table:
        ctx.broken(xref)
        return None
    return table[xref]


def _person(record: Any, ctx: _Ctx) -> Person:
    facts, sensitive, causes = _record_facts(record, ctx)
    _death_causes(causes, facts, ctx)
    media: list[MediaRef] = []
    spouse_families: list[str] = []
    for sub in record.sub_records:
        if sub.tag == "OBJE":
            ref = _media(sub)
            if ref is not None:
                media.append(ref)
        elif sub.tag == "FAMS":
            fid = _ref(sub.value, ctx.family_map, ctx)
            if fid:
                spouse_families.append(fid)
    _count_card(record, ctx)
    pid = ctx.person_map[record.xref_id]
    private = _is_private(facts, ctx.opts.private_born_after) or _restricted(record)
    if private:
        ctx.private_ids.add(pid)
    facts += _identifiers(sensitive, ctx.opts.include_identifiers and not private, ctx)
    sex = _sub(record, "SEX")
    return Person(
        id=pid,
        names=_names(record),
        sex=sex if sex in ("M", "F") else "U",
        private=private,
        parent_family=_ref(_sub(record, "FAMC"), ctx.family_map, ctx),
        spouse_families=spouse_families,
        aliases=_aliases(record, ctx),
        facts=facts,
        media=media,
        notes=_record_notes(record, ctx),
    )


def _family(record: Any, ctx: _Ctx) -> Family:
    facts, sensitive, causes = _record_facts(record, ctx)
    _death_causes(causes, facts, ctx)
    children = [c for c in (_ref(s.value, ctx.person_map, ctx)
                            for s in record.sub_records if s.tag == "CHIL") if c]
    husband = _ref(_sub(record, "HUSB"), ctx.person_map, ctx)
    wife = _ref(_sub(record, "WIFE"), ctx.person_map, ctx)
    _count_card(record, ctx)
    # Контакти родини — лише коли жоден із подружжя не прихований.
    allowed = ctx.opts.include_identifiers and not ({husband, wife} & ctx.private_ids)
    facts += _identifiers(sensitive, allowed, ctx)
    return Family(
        id=ctx.family_map[record.xref_id],
        husband=husband,
        wife=wife,
        children=children,
        facts=facts,
        aliases=_aliases(record, ctx),
        notes=_record_notes(record, ctx),
    )


def _names(record: Any) -> list[NameVariant]:
    names: list[NameVariant] = []
    for sub in record.sub_records:
        if sub.tag != "NAME":
            continue
        given, surname = _split_name(sub)
        form = " ".join(p for p in (given, surname) if p) or "—"
        names.append(NameVariant(form=form, lang=_guess_lang(form), primary=not names,
                                 given=given, surname=surname))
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


def _media(sub: Any) -> MediaRef | None:
    url = caption = None
    for s in sub.sub_records:
        if s.tag == "FILE" and isinstance(s.value, str):
            url = s.value
        elif s.tag == "TITL" and isinstance(s.value, str):
            caption = s.value
    return MediaRef(url=url, caption=caption, type="photo") if url else None


def _is_private(facts: Iterable[Fact], born_after: int) -> bool:
    """Живий, поки не доведено протилежне: без смерті й без року народження — теж."""
    birth_year: int | None = None
    for f in facts:
        if f.type == "death":
            return False
        if f.type == "birth" and f.date and f.date.value[:4].isdigit():
            birth_year = int(f.date.value[:4])
    return birth_year is None or birth_year >= born_after


def _convert_date(dv: Any) -> GedDate | None:
    """ged4py DateValue → GedDate."""
    cls = type(dv).__name__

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
              "DateValueCalculated": "calculated"}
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
