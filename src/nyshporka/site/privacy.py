"""Редакція канонічних даних живих для сайту (docs/).

Canonical зберігає **повні** факти живих осіб. Це джерело істини для родини.
У docs/ потрапляє відредагована версія. Що саме лишається, каже `PrivateView`
(розділ `private:` у `site.yml`); без нього — як завжди: точні дати →
десятиліття, медіа прибирається, наратив (notes) замінюється на маркер «дані
приховані», місця й значення фактів видно.

🔴 Одна точка редакції: сторінки, покажчики, `tree.json`, `graph.json` і
`places.geojson` питають той самий `PrivateView`. Коли кожен вихід округлював
сам, вони розійшлися, і точні роки живих пішли на сайт (#50).

Канон лишається повним; редакція захищає від випадкової публікації приватної
збірки. Відкрита збірка `PrivateView` не читає: живих там немає зовсім.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from nyshporka.models import Fact, Family, MediaRef, Person, Source, kin
from nyshporka.models.source import TREE_APID, TREE_IDS_LINE, TREE_REFS_HEAD, TREE_SOURCE

#: Кого приватна версія вважає живим: `flag` — лише `private: true`;
#: `thresholds` — ще й тих, кого відкрита версія ховає за `born_after`/`died_after`.
WHO = ("flag", "thresholds")
#: Точність дат живих.
DATES = ("full", "year", "decade", "none")

NOTES_WITHHELD = "_Особисті дані приховані для захисту приватності._"


@dataclass(frozen=True)
class PrivateView:
    """Що приватна версія сайту показує про живих.

    Адреси окремо не налаштовуються: окремого поля в картці немає, адреса
    стоїть у тексті `note` («Адреса: …» з `RESI` при імпорті GEDCOM), тож вона
    показується чи ховається разом із `notes`. Так само й підпис медіа: засів
    складає його з назви, дати й місця (#47).
    """

    who: str = "flag"
    dates: str = "decade"
    places: bool = True
    notes: bool = False
    media: bool = False
    #: None — усі типи фактів; інакше лише перелічені.
    facts: tuple[str, ...] | None = None

    @property
    def default(self) -> bool:
        """Типові правила: тексти сайту можуть казати «до десятиліття, без фото й нотаток»."""
        return self == STRICT

    def fact_allowed(self, fact_type: str | None) -> bool:
        return self.facts is None or fact_type in self.facts

    def year(self, y: Any) -> int | None:
        """Рік події живого в машинних виходах (дерево, граф, мапа)."""
        if not isinstance(y, int) or isinstance(y, bool) or self.dates == "none":
            return None
        return y // 10 * 10 if self.dates == "decade" else y

    @property
    def exact_years(self) -> bool:
        """Чи несуть роки живих точний рік (а не десятиліття чи нічого)."""
        return self.dates in ("full", "year")

    def fact(self, f: Fact) -> Fact:
        """Факт живого за правилами: нотатка, місце, дата."""
        # 🔴 `note` факту — той самий наратив, що й нотатки картки: адреса з
        # перепису, вік, а то й дата, якої розбирач не зрозумів («Дата: 12 травня
        # 1995»). Округлення дати до десятиліття її не прикрило б.
        update: dict[str, Any] = {}
        if not self.notes and f.note:
            update["note"] = ""
        # 🔴 Аркуш цитати — теж вільний текст («арк. 5, шлюб 13.06.1991, вул. …»), і в
        # живого його немає за жодних налаштувань (рішення дослідника, #46).
        if any(c.page for c in f.citations):
            update["citations"] = [c.model_copy(update={"page": None}) for c in f.citations]
        if not self.places and f.place_id:
            update["place_id"] = None
        if f.date is not None and self.dates != "full":
            update["date"] = (None if self.dates == "none"
                              else f.date.model_copy(update=_rounded(f.date.value, f.date.range_end,
                                                                     self.dates)))
        return f.model_copy(update=update) if update else f

    def facts_of(self, facts: list[Fact]) -> list[Fact]:
        return [self.fact(f) for f in facts if self.fact_allowed(f.type)]

    def media_of(self, media: list[MediaRef]) -> list[MediaRef]:
        """Медіа живого: файл чи адреса — за `media`, підпис — лише разом із `notes`.

        🔴 Підпис — вільний текст, і засів із GEDCOM пише в нього повну дату й місце:
        «Свідоцтво · 14 MAR 1967 · вул. …» обходило б `dates` і `places`. ID у чужій
        програмі не йде на сайт ніколи, як і `aliases`. Без файлу й без підпису від
        рядка нічого не лишається, тож такого медіа на сторінці немає."""
        if not self.media:
            return []
        out = [m.model_copy(update={"external_id": None,
                                    **({} if self.notes else {"caption": None})}) for m in media]
        return [m for m in out if m.caption or not file_less(m)]


def file_less(m: MediaRef) -> bool:
    """Медіа з дерева без файлу (#47): є лише в програмі родоводу. Відкритий сайт його
    не показує — зовнішніх ID назовні не даємо (#44), а без ID рядок порожній."""
    return not (m.url or m.path or m.sha256)


#: Типові правила; ними ж редагує відкрита збірка, хоч би що стояло в `private:`.
STRICT = PrivateView()


def _rounded(value: str, range_end: str | None, dates: str) -> dict[str, Any]:
    if dates == "year":
        return {"value": _year(value), "precision": "year",
                "range_end": _year(range_end) if range_end else None}
    return {"value": _to_decade(value), "precision": "decade", "range_end": None}


def parse(raw: object, where: str = "private") -> PrivateView:
    """Розділ `private:` із `site.yml` → `PrivateView`; помилка — `ValueError` з назвою поля."""
    if raw is None:
        return STRICT
    if not isinstance(raw, dict):
        raise ValueError(f"{where}: очікувався словник полів")
    known = ("who", "dates", "places", "notes", "media", "facts")
    unknown = sorted(set(raw) - set(known))
    if unknown:
        raise ValueError(f"{where}: невідомі поля {unknown}; є {list(known)}")
    kw: dict[str, Any] = {}
    for name, allowed in (("who", WHO), ("dates", DATES)):
        if name in raw:
            if raw[name] not in allowed:
                raise ValueError(f"{where}.{name}: {raw[name]!r} — має бути одне з {list(allowed)}")
            kw[name] = raw[name]
    for name in ("places", "notes", "media"):
        if name in raw:
            # 🔴 `places: "false"` — рядок, і він істинний: лише справжній bool.
            if not isinstance(raw[name], bool):
                raise ValueError(f"{where}.{name}: {raw[name]!r} — має бути true або false")
            kw[name] = raw[name]
    if "facts" in raw:
        facts = raw["facts"]
        if facts == "all":
            kw["facts"] = None
        elif isinstance(facts, list) and facts and all(isinstance(x, str) and x for x in facts):
            kw["facts"] = tuple(facts)
        else:
            raise ValueError(f"{where}.facts: {facts!r} — має бути all або перелік типів фактів")
    return PrivateView(**kw)


def redact_person(p: Person, view: PrivateView = STRICT) -> Person:
    """Повернути копію Person з редагованими полями для приватних осіб."""
    if not p.private:
        return p
    # Зовнішні ID (`aliases`: ID людини в Ancestry, FamilySearch) — не для сайту
    # живих за жодних налаштувань.
    update: dict[str, Any] = {"facts": view.facts_of(p.facts), "aliases": [],
                              "media": view.media_of(p.media)}
    if not view.notes:
        update["notes"] = NOTES_WITHHELD
    return p.model_copy(update=update)


def family_members(f: Family) -> set[str]:
    """Подружжя й діти родини, гіпотетичні теж (той самий склад, що в `tree.json`)."""
    return {x for x in (f.husband, f.wife, f.hypothetical_husband, f.hypothetical_wife,
                        *f.children, *f.hypothetical_children) if x}


def family_circles(families: list[Family], persons: list[Person]) -> dict[str, set[str]]:
    """Родина → усі, хто до неї належить: за її карткою і за картками самих людей.

    🔴 Зв'язок буває записаний лише з одного боку (`FAM.HUSB` є, `FAMS` немає). Рахувати склад
    одним боком — показати дату й адресу шлюбу батьків живої дитини."""
    out = {f.id: family_members(f) for f in families}
    for p in persons:
        for fid in (*kin.parent_families(p), p.hypothetical_parent_family,
                    *p.spouse_families, *p.hypothetical_spouse_families):
            if fid in out:
                out[fid].add(p.id)
    return out


def redact_family(f: Family, closed: set[str] | frozenset[str],
                  view: PrivateView = STRICT, members: set[str] | None = None) -> Family:
    """Родина, де хоч один член живий (`closed`), — з подіями за правилами живих.
    `members` — повний склад (`family_circles`); без нього — за самою карткою родини.

    🔴 Точна дата шлюбу живих — те саме, що їхній рік народження: її видно на
    сторінці родини, в «Житті» кожного з подружжя й у покажчиках."""
    if not (members or family_members(f)) & set(closed):
        return f
    return f.model_copy(update={"facts": view.facts_of(f.facts)})


#: Адреса в тексті: на відкритий сайт не йде (#46).
URL_RE = re.compile(r"\S*https?://\S+")
_TREE_REF = re.compile(r"^(- .*?\[\[[A-Za-z0-9_-]+\]\])(.*)$")


def tree_refs(notes: str, *, pages: bool, public: bool) -> str:
    """Розділ «Джерела з дерева» тіла картки — за правилами виносок (`citation_pages`).

    Аркуш, текст, дата й нотатка посилання стоять у тілі картки, а не в цитаті, і без цього
    відкритий сайт друкував би їх повз налаштування (#46). Адрес відкритий сайт не дає."""
    out, inside = [], False
    for line in notes.splitlines(keepends=True):
        if line.startswith("#"):
            inside = line.strip() == TREE_REFS_HEAD
        elif inside and (m := _TREE_REF.match(line.rstrip("\r\n"))):
            tail = m[2] if pages else ""
            if public:
                tail = URL_RE.sub("", tail)
            line = m[1] + ("" if tail.strip() == "—" else tail.rstrip()) + "\n"
        out.append(line)
    return "".join(out)


def public_source(s: Source) -> Source:
    """Картка джерела з дерева для відкритого сайту: без адреси й ID у програмі родоводу."""
    if s.type != TREE_SOURCE:
        return s
    rows = [URL_RE.sub("", line) for line in s.notes.splitlines(keepends=True)
            if not line.replace("\\", "").startswith(TREE_APID)]
    return s.model_copy(update={"url": None, "notes": "".join(rows)})


def without_tree_ids(notes: str) -> str:
    """Тіло картки без адрес і ID записів у програмі родоводу (#46): відкритий сайт їх
    не друкує, як і `aliases`."""
    return "".join(line for line in notes.splitlines(keepends=True)
                   if not line.startswith(TREE_IDS_LINE))


def strip_notes(facts: list[Fact]) -> list[Fact]:
    """Факти без `note`: вона ховається там само, де нотатки картки."""
    return [_no_note(f) for f in facts]


def _no_note(f: Fact) -> Fact:
    return f.model_copy(update={"note": ""}) if f.note else f


def _year(value: str) -> str:
    head = value.split("-")[0]
    return head if head.isdigit() else value


def _to_decade(value: str) -> str:
    head = value.split("-")[0]
    try:
        year = int(head)
    except ValueError:
        return value
    return f"{year // 10 * 10}"
