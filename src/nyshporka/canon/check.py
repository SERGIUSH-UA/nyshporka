"""🩺 Перевірка канону: чи цілий він після правки.

Канон правлять файлами (агент або людина), тож після кожної правки питання одне:
чи не зламали ми щось поруч. Модель pydantic ловить лише форму однієї картки.
Усе, що лежить МІЖ картками, — зв'язки в обидва боки, хронологія родини,
існування місця й джерела, файл доказу на диску — видно тільки звідси.

Рівні:

* `ERROR` — канон бреше або не читається: неіснуючий ID, картка не за схемою,
  народження після смерті, доказ, якого немає на диску. Код повернення 1.
* `WARN` — підозріло, але буває правдою: однобічний зв'язок, вік батька 72,
  факт `confirmed` без цитати.
* `INFO` — довідка: особа без жодних зв'язків.

🔴 Одна зіпсована картка не валить перевірку: вона стає рядком ERROR, решта
канону перевіряється далі. Інакше перша ж помилка ховала б усі наступні, і
виправлення йшло б по одній за прогін.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from math import inf
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from nyshporka.models import Family, GedDate, Hypothesis, Person, Place, Source
from nyshporka.models import kin as K
from nyshporka.models.fact import AFTER_DEATH
from nyshporka.models.hypothesis import MAX_HITS
from nyshporka.storage.files import read_entity

Severity = Literal["ERROR", "WARN", "INFO"]

KINDS: dict[str, type[BaseModel]] = {
    "persons": Person,
    "families": Family,
    "places": Place,
    "sources": Source,
    "hypotheses": Hypothesis,
}

#: Посилання в тексті картки: `[[I1234]]`, `[[S_ARCHIVE_X]]`.
WIKILINK = re.compile(r"\[\[([A-Za-z0-9_]+)\]\]")

#: Шляхи доказів у тексті картки. У бектіках — цілком (там бувають пробіли),
#: голий — до роздільника, YAML-поле — до кінця рядка.
_IN_TICKS = re.compile(r"`(data/source/[^`]+)`")
_BARE = re.compile(r"(?<![`\w])(data/source/[^\s\"'`)\]]+)")
_YAML_FIELD = re.compile(
    r"^\s*(?:raw_path|path|secured_to):\s*['\"]?(data/source/[^'\"]+?)['\"]?\s*$",
    re.MULTILINE)
#: Те, що схоже на шлях, але ним не є: шаблон `<year>`, перелік `{a,b}`,
#: діапазон сторінок `p253-255`.
_TEMPLATE = re.compile(r"[<>{}]")
_RANGE_TAIL = re.compile(r"_p?\d+-\d+(\.\w+)?$")

#: Межі віку батьків при народженні дитини. Нижче 14 — помилка (не буває),
#: вище — попередження (буває, але рідко й варте другого погляду).
MIN_PARENT_AGE = 14
MAX_FATHER_AGE = 70
MAX_MOTHER_AGE = 50
MAX_LIFESPAN = 110

#: Роль і вид факту в реченні для людини (`Issue.say`); у `text` лишаються поля.
_ROLE_UK = {"husband": "Чоловік", "wife": "Дружина",
            "hypothetical_husband": "Гіпотетичний чоловік",
            "hypothetical_wife": "Гіпотетична дружина",
            "батько": "Батько", "мати": "Мати"}
_FACT_UK = {"birth": "народження", "death": "смерті", "marriage": "шлюбу",
            "divorce": "розлучення", "residence": "проживання", "occupation": "заняття",
            "education": "освіти", "baptism": "хрещення", "burial": "поховання",
            "emigration": "еміграції", "military": "служби", "religion": "віри",
            "nationality": "народності", "immigration": "імміграції",
            "naturalization": "натуралізації", "census": "перепису",
            "confirmation": "конфірмації", "probate": "спадкової справи", "will": "заповіту",
            "cremation": "кремації", "engagement": "заручин", "graduation": "випуску",
            "retirement": "виходу на пенсію", "description": "зовнішності",
            "title": "титулу", "adoption": "усиновлення",
            "guardianship": "опіки", "other": "іншого виду"}

#: Подія, що не буває раніше за іншу: (раніша, пізніша, речення для людини).
#: 🔴 Лише WARN. Дати сюди найчастіше приходять із чужих дерев, а людина могла
#: прибути двічі: натуралізація раніше ПЕРШОЇ записаної імміграції — привід
#: подивитись ще раз, а не доказ брехні канону.
_EVENT_ORDER: tuple[tuple[str, str, str], ...] = (
    ("immigration", "naturalization", "Натуралізація {late} раніше за імміграцію {early}"),
    ("death", "probate", "Спадкова справа {late} раніше за смерть {early}"),
    ("death", "cremation", "Кремація {late} раніше за смерть {early}"),
)

#: Хто без дати смерті й народжений не раніше стількох років тому, імовірно живий.
LIVING_WINDOW = 100

#: Рівні доказу, з якими `confirmed` чесний. Решта — підстава для гіпотези.
STRONG_CONFIDENCE = frozenset({"direct", "indirect"})
#: Джерела-дерева: сам файл GEDCOM і джерела, на які він посилався (не звірені).
TREE_TYPES = frozenset({"gedcom", "tree_source"})


@dataclass(frozen=True)
class Issue:
    """Одна знахідка перевірки.

    `text` — для того, хто правитиме картку: назви полів, ID, як у файлі.
    `say` — те саме реченням для людини в консолі, `who` — про кого воно
    (особа, а не родина, де знахідку знайдено). 🔴 Консоль показувала `text`, і
    дослідник читав «parent_family і hypothetical_parent_family», «wife … у
    віці 7», «мав(ла) 51 років» (прохід канону 22.10.2026). `text` не чіпаємо:
    за ним агент знаходить, яке поле правити.
    """

    severity: Severity
    code: str
    where: str
    text: str
    say: str = ""
    who: str = ""

    def as_dict(self) -> dict[str, str]:
        out = {"severity": self.severity, "code": self.code,
               "where": self.where, "text": self.text}
        if self.say:
            out["say"] = self.say
        if self.who:
            out["who"] = self.who
        return out


@dataclass
class Canon:
    """Прочитаний канон: сутності за ID і файли, які не прочитались."""

    root: Path
    persons: dict[str, Person] = field(default_factory=dict)
    families: dict[str, Family] = field(default_factory=dict)
    places: dict[str, Place] = field(default_factory=dict)
    sources: dict[str, Source] = field(default_factory=dict)
    hypotheses: dict[str, Hypothesis] = field(default_factory=dict)
    #: ID → файл, звідки його взято (для повідомлень).
    files: dict[str, Path] = field(default_factory=dict)

    @property
    def canonical(self) -> Path:
        return self.root / "data" / "canonical"

    def all_ids(self) -> set[str]:
        return (set(self.persons) | set(self.families) | set(self.places)
                | set(self.sources) | set(self.hypotheses))

    def counts(self) -> dict[str, int]:
        return {"persons": len(self.persons), "families": len(self.families),
                "places": len(self.places), "sources": len(self.sources),
                "hypotheses": len(self.hypotheses)}


@dataclass
class Report:
    canon: Canon
    issues: list[Issue] = field(default_factory=list)
    hashed: bool = False

    def add(self, severity: Severity, code: str, where: str, text: str,
            *, say: str = "", who: str = "") -> None:
        self.issues.append(Issue(severity, code, where, text, say, who))

    def count(self, severity: Severity) -> int:
        return sum(1 for i in self.issues if i.severity == severity)

    @property
    def ok(self) -> bool:
        return self.count("ERROR") == 0

    def as_dict(self) -> dict[str, Any]:
        order = {"ERROR": 0, "WARN": 1, "INFO": 2}
        return {
            "root": str(self.canon.canonical),
            "loaded": self.canon.counts(),
            "errors": self.count("ERROR"),
            "warnings": self.count("WARN"),
            "info": self.count("INFO"),
            "hashed": self.hashed,
            "issues": [i.as_dict() for i in sorted(
                self.issues, key=lambda i: (order[i.severity], i.code, i.where))],
        }


# ── читання ──────────────────────────────────────────────────────────────────
def load(root: Path, report: Report | None = None) -> Canon:
    """Прочитати весь канон; збій картки — рядок звіту, а не виняток."""
    canon = Canon(root=root)
    for kind, model in KINDS.items():
        folder = canon.canonical / kind
        if not folder.is_dir():
            continue
        bucket: dict[str, Any] = getattr(canon, kind)
        for path in sorted(folder.glob("*.md")):
            rel = _rel(root, path)
            try:
                entity = read_entity(path, model)
            except ValidationError as exc:
                if report is not None:
                    report.add("ERROR", "schema", rel, _short_validation(exc))
                continue
            except Exception as exc:  # битий YAML, кодування
                if report is not None:
                    report.add("ERROR", "unreadable", rel, f"{type(exc).__name__}: {exc}")
                continue
            eid: str = entity.id  # type: ignore[attr-defined]
            if eid in bucket:
                if report is not None:
                    report.add("ERROR", "duplicate_id", rel,
                               f"ID {eid} уже є в {_rel(root, canon.files[eid])}")
                continue
            # 🔴 Ім'я файлу мусить збігатися з ID: за іменем файлу картку
            # шукають і агент, і посилання `[[…]]` на сайті. Розбіжність
            # з'являється, коли картку копіюють як заготовку й забувають id.
            if path.stem != eid and report is not None:
                report.add("ERROR", "file_name", rel,
                           f"у файлі id «{eid}», а ім'я файлу «{path.stem}»")
            bucket[eid] = entity
            canon.files[eid] = path
    return canon


def _short_validation(exc: ValidationError) -> str:
    parts = []
    for e in exc.errors()[:4]:
        loc = ".".join(str(x) for x in e.get("loc", ()))
        parts.append(f"{loc}: {e.get('msg', '')}")
    more = len(exc.errors()) - 4
    return "; ".join(parts) + (f" (і ще {more})" if more > 0 else "")


def _rel(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


@dataclass(frozen=True)
class Span:
    """Роки, у які подія могла статись: «до 1880» — будь-який рік по 1880.

    Хронологія свариться, лише коли суперечність лишається за будь-якого року
    з проміжку: смерть «після 1880» не раніше за дитину 1886 року. `None` —
    межі немає. «Близько» — рік, як і був.
    """

    year: int
    qualifier: str = "exact"
    end: int | None = None

    @property
    def lo(self) -> int | None:
        return None if self.qualifier == "before" else self.year

    @property
    def hi(self) -> int | None:
        return None if self.qualifier == "after" else self.end or self.year

    def __str__(self) -> str:
        if self.end:
            return f"між {self.year} і {self.end}"
        return {"before": "до ", "after": "після "}.get(self.qualifier, "") + str(self.year)


def span_of(date: GedDate | None) -> Span | None:
    m = re.match(r"\d{4}", date.value) if date else None
    if date is None or m is None:
        return None
    end = re.match(r"\d{4}", date.range_end or "") if date.qualifier == "between" else None
    return Span(int(m.group()), date.qualifier, int(end.group()) if end else None)


def _most(early: Span, late: Span) -> float:
    """Найбільше можливе `late − early` у роках; без межі — нескінченність."""
    return inf if late.hi is None or early.lo is None else late.hi - early.lo


def _least(early: Span, late: Span) -> float:
    """Найменше можливе `late − early` у роках; без межі — мінус нескінченність."""
    return -inf if late.lo is None or early.hi is None else late.lo - early.hi


def _first(spans: Iterable[Span]) -> Span | None:
    return min(spans, key=_order, default=None)


def _order(s: Span) -> tuple[int, str]:
    return s.year, str(s)


def _age(n: float, bound: str, *spans: Span) -> str:
    """Вік із точних дат — число; з «до/після/між» — межа: «щонайменше 55»."""
    return str(n) if all(s.lo == s.hi for s in spans) else f"{bound} {n}"


# ── перевірка ────────────────────────────────────────────────────────────────
def check(root: Path, *, hash_evidence: bool = False) -> Report:
    report = Report(canon=Canon(root=root), hashed=hash_evidence)
    canon = load(root, report)
    report.canon = canon
    _links(canon, report)
    _kin(canon, report)
    _chronology(canon, report)
    _refs(canon, report)
    _citations(canon, report)
    _media(canon, report)
    _coords(canon, report)
    _place_keys(canon, report)
    _hypotheses(canon, report)
    _evidence(canon, report, hash_evidence)
    _regions(canon, report)
    _orphans(canon, report)
    return report


def _coords(c: Canon, r: Report) -> None:
    """Точка місця в межах Землі; джерело точки без самої точки — описка (#51)."""
    for pid, pl in c.places.items():
        if pl.coords is None:
            if pl.coords_source or pl.coords_checked:
                r.add("WARN", "coords_source", pid,
                      "coords_source/coords_checked без coords",
                      say="Записано, звідки координати, а самих координат немає")
            continue
        lat, lon = pl.coords
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            r.add("ERROR", "coords_range", pid, f"coords {lat}, {lon} поза межами",
                  say=f"Координати {lat}, {lon} не на Землі: широта −90…90, довгота −180…180")


def _place_keys(c: Canon, r: Report) -> None:
    """Ключ поселення (`qid`): записаний як ключ, і одне поселення — одна картка (#51).

    Однаковий ключ — довідка, а не помилка: місто й кладовище в ньому чи хутір, що
    злився із селом, бувають окремими картками свідомо."""
    from nyshporka.catalog.schema import KLIUCH_MISTSIA

    owners: dict[str, list[str]] = {}
    for pid, pl in c.places.items():
        if pl.qid is None:
            continue
        if not KLIUCH_MISTSIA.fullmatch(pl.qid):
            r.add("ERROR", "place_key", pid, f"qid «{pl.qid}» — не ключ поселення",
                  say=f"Ключ поселення «{pl.qid}» записано не так: буває Q123, "
                      "p:pl-simc-0972192 або r:…")
            continue
        owners.setdefault(pl.qid, []).append(pid)
    for qid, pids in owners.items():
        if len(pids) > 1:
            who = ", ".join(f"{c.places[p].name} ({p})" for p in pids)
            r.add("INFO", "place_twin", pids[0], f"той самий qid {qid}: {', '.join(pids)}",
                  say=f"Той самий ключ поселення {qid} у кількох місць: {who}. "
                      "Можливо, це одна картка двічі")


def _media(c: Canon, r: Report) -> None:
    """Медіа без жодного посилання — порожній рядок; те саме медіа двічі в картці
    (за `external_id`) — двійник. Медіа без файлу, але з `external_id` — норма
    дерева з програми родоводу (#47)."""
    owners: list[tuple[str, Person | Place]] = [*c.persons.items(), *c.places.items()]
    for eid, card in owners:
        seen: set[str] = set()
        for m in card.media:
            if not (m.path or m.sha256 or m.url or m.external_id):
                r.add("WARN", "media_empty", eid,
                      f"медіа «{m.caption or '—'}» без шляху, sha256, url і external_id",
                      say="Медіа ні на що не посилається")
            if m.external_id:
                if m.external_id in seen:
                    r.add("WARN", "media_duplicate", eid,
                          f"медіа {m.external_id} у картці двічі",
                          say=f"Те саме медіа {m.external_id} записано двічі")
                seen.add(m.external_id)


def _regions(c: Canon, r: Report) -> None:
    """Коди регіонів у покритті джерел — ті, що є в `regions.yml`.

    Без цього індекс падає на першому ж невідомому коді, і людина бачить трасу
    замість рядка «ось яке джерело й який код».
    """
    spans = [(sid, span.region) for sid, s in c.sources.items() for span in s.coverage]
    if not spans:
        return
    path = c.canonical / "regions.yml"
    if not path.is_file():
        r.add("ERROR", "regions", "regions.yml",
              f"{len(spans)} спанів покриття мають коди регіонів, а реєстру "
              f"data/canonical/regions.yml немає")
        return
    from nyshporka.models import load_regions

    try:
        codes = load_regions(c.root).codes()
    except Exception as exc:
        r.add("ERROR", "regions", "regions.yml", f"реєстр не читається: {exc}")
        return
    for sid, code in spans:
        if code not in codes:
            r.add("ERROR", "regions", sid, f"код регіону «{code}» відсутній у regions.yml")


def _links(c: Canon, r: Report) -> None:
    """Зв'язки особа ↔ родина: існування, обидва боки, стать."""
    P, F = c.persons, c.families
    for pid, p in P.items():
        if p.parent_family and p.parent_family not in F:
            r.add("ERROR", "missing_ref", pid, f"parent_family → немає {p.parent_family}")
        if p.hypothetical_parent_family and p.hypothetical_parent_family not in F:
            r.add("ERROR", "missing_ref", pid,
                  f"hypothetical_parent_family → немає {p.hypothetical_parent_family}")
        for fid in p.spouse_families:
            if fid not in F:
                r.add("ERROR", "missing_ref", pid, f"spouse_families → немає {fid}")
        for fid in p.hypothetical_spouse_families:
            if fid not in F:
                r.add("ERROR", "missing_ref", pid, f"hypothetical_spouse_families → немає {fid}")
            if fid in p.spouse_families:
                r.add("WARN", "both_levels", pid,
                      f"{fid} і в spouse_families, і в hypothetical_spouse_families",
                      say="Шлюб записано і як доведений, і як гіпотетичний")
        if p.parent_family and p.parent_family == p.hypothetical_parent_family:
            r.add("WARN", "both_levels", pid,
                  "parent_family і hypothetical_parent_family вказують на одну родину",
                  say="Батьківську родину записано і як доведену, і як гіпотетичну")
        # Зворотний бік: особа каже «я в родині», а родина про неї не знає.
        if p.parent_family in F:
            fam = F[p.parent_family]
            if pid not in fam.children:
                r.add("WARN", "one_sided", pid,
                      f"parent_family = {fam.id}, але в {fam.id}.children її немає",
                      say=f"Батьківська родина {fam.id} не має цієї особи серед дітей")
        for fid in p.spouse_families:
            if fid in F and pid not in (F[fid].husband, F[fid].wife):
                r.add("WARN", "one_sided", pid,
                      f"spouse_families містить {fid}, але там вона не чоловік і не дружина",
                      say=f"У шлюбі {fid} ця особа не записана ні чоловіком, ні дружиною")

    for fid, f in F.items():
        for role, who, bad_sex in (("husband", f.husband, "F"), ("wife", f.wife, "M")):
            if not who:
                continue
            if who not in P:
                r.add("ERROR", "missing_ref", fid, f"{role} → немає {who}")
                continue
            if P[who].sex == bad_sex:
                r.add("ERROR", "sex", fid, f"{role} {who} має sex={bad_sex}")
            if fid not in P[who].spouse_families:
                r.add("WARN", "one_sided", fid,
                      f"{role} {who} не має {fid} у spouse_families",
                      say=f"{_ROLE_UK[role]} у родині, але в картці особи цього шлюбу немає",
                      who=who)
        for cid in f.children:
            if cid not in P:
                r.add("ERROR", "missing_ref", fid, f"children → немає {cid}")
            elif P[cid].parent_family != fid and fid not in P[cid].other_parent_families:
                r.add("WARN", "one_sided", fid,
                      f"children містить {cid}, але в нього parent_family = "
                      f"{P[cid].parent_family}",
                      say=f"Дитина в родині {fid}, а в картці дитини батьківська родина інша",
                      who=cid)
        for role, who, bad_sex in (("hypothetical_husband", f.hypothetical_husband, "F"),
                                   ("hypothetical_wife", f.hypothetical_wife, "M")):
            if not who:
                continue
            if who not in P:
                r.add("ERROR", "missing_ref", fid, f"{role} → немає {who}")
                continue
            if P[who].sex == bad_sex:
                r.add("ERROR", "sex", fid, f"{role} {who} має sex={bad_sex}")
            if (fid not in P[who].hypothetical_spouse_families
                    and fid not in P[who].spouse_families):
                r.add("WARN", "one_sided", fid,
                      f"{role} {who} не має {fid} у (hypothetical_)spouse_families",
                      say=f"{_ROLE_UK[role]} у родині, але в картці особи цього шлюбу немає",
                      who=who)
        for cid in f.hypothetical_children:
            if cid not in P:
                r.add("ERROR", "missing_ref", fid, f"hypothetical_children → немає {cid}")
            elif fid not in (P[cid].hypothetical_parent_family, P[cid].parent_family,
                             *P[cid].other_parent_families,
                             *P[cid].hypothetical_other_parent_families):
                r.add("WARN", "one_sided", fid,
                      f"hypothetical_children містить {cid}, але його "
                      f"(hypothetical_)parent_family вказує деінде",
                      say=f"Гіпотетична дитина родини {fid}, а в картці дитини "
                          f"батьківська родина інша",
                      who=cid)


#: Нерідний зв'язок — для `kin_primary`: `unknown` нерідним не вважаємо.
_NONBIRTH_KNOWN = frozenset({"adopted", "step", "foster", "guardian", "sealing", "other"})
#: Факт, що каже про нерідний зв'язок, і тип зв'язку, що мав би бути поруч (R9).
_KIN_FACTS = {"adoption": "adopted", "guardianship": "guardian"}


def _kin(c: Canon, r: Report) -> None:
    """Нерідні батьки (#43): кілька батьківських родин і тип зв'язку дитини з
    кожним із батьків. Тип читаємо лише через `models.kin`."""
    P, F = c.persons, c.families
    for pid, p in P.items():
        for fid in p.other_parent_families:
            if fid not in F:
                r.add("ERROR", "missing_ref", pid, f"other_parent_families → немає {fid}")
                continue
            fam = F[fid]
            if fid == p.parent_family:
                r.add("ERROR", "kin_conflict", pid,
                      f"{fid} і в parent_family, і в other_parent_families",
                      say=f"Родина {fid} записана і рідною, і нерідною")
            if pid not in fam.children and pid not in fam.hypothetical_children:
                r.add("WARN", "one_sided", pid,
                      f"other_parent_families містить {fid}, але в {fid}.children її немає",
                      say=f"Батьківська родина {fid} не має цієї особи серед дітей")
            elif pid not in fam.child_relations:
                r.add("WARN", "kin_unknown", fid,
                      f"{pid} в other_parent_families, а в child_relations типу немає",
                      say="Дитину записано в другій батьківській родині, а тип зв'язку "
                          "(мачуха, опікун, прийомні) — ні",
                      who=pid)
        for fid in p.hypothetical_other_parent_families:
            if fid not in F:
                r.add("ERROR", "missing_ref", pid,
                      f"hypothetical_other_parent_families → немає {fid}")
                continue
            if fid in (p.parent_family, *p.other_parent_families):
                r.add("WARN", "both_levels", pid,
                      f"{fid} і доведена батьківська родина, і в "
                      f"hypothetical_other_parent_families",
                      say="Батьківську родину записано і як доведену, і як гіпотетичну")
            elif pid not in F[fid].hypothetical_children:
                r.add("WARN", "one_sided", pid,
                      f"hypothetical_other_parent_families містить {fid}, але в "
                      f"{fid}.hypothetical_children її немає",
                      say=f"Батьківська родина {fid} не має цієї особи серед гіпотетичних дітей")
            elif pid not in F[fid].child_relations:
                r.add("WARN", "kin_unknown", fid,
                      f"{pid} в hypothetical_other_parent_families, а в child_relations "
                      f"типу немає",
                      say="Дитину записано в другій батьківській родині, а тип зв'язку "
                          "(мачуха, опікун, прийомні) — ні",
                      who=pid)
        if p.other_parent_families and not p.parent_family:
            r.add("WARN", "kin_no_primary", pid,
                  "є other_parent_families, а parent_family немає",
                  say="Нерідні батьки записані, а рідна (основна) родина — ні")
        if p.parent_family in F:
            rel = K.relation(F[p.parent_family], pid, p)
            if rel.father in _NONBIRTH_KNOWN and rel.mother in _NONBIRTH_KNOWN:
                r.add("WARN", "kin_primary", pid,
                      f"parent_family {p.parent_family} нерідна з обох боків "
                      f"({rel.father}/{rel.mother})",
                      say=f"Основною батьківською стоїть нерідна родина {p.parent_family}")
        families = [F[f] for f in K.parent_families(p) if f in F]
        kinds = {K.of_side(K.relation(f, pid, p), side) for f in families
                 for side in ("father", "mother")}
        facts = {f.type for f in p.facts}
        for fact, kind in _KIN_FACTS.items():
            if fact in facts and kind not in kinds:
                r.add("INFO", "kin_fact", pid,
                      f"факт {fact}, а родини з {kind} у child_relations немає",
                      say=f"Є факт {_FACT_UK[fact]}, а батьківської родини з цим типом "
                          f"зв'язку немає")
            elif kind in kinds and fact not in facts:
                r.add("INFO", "kin_fact", pid,
                      f"зв'язок {kind} без факту {fact}",
                      say=f"Зв'язок «{kind}» записано, а факту {_FACT_UK[fact]} з датою "
                          f"й цитатою немає")
    for fid, f in F.items():
        kids = {*f.children, *f.hypothetical_children}
        for cid, rel in f.child_relations.items():
            if cid not in kids:
                r.add("ERROR", "kin_conflict", fid,
                      f"child_relations має {cid}, якого немає в children",
                      say=f"Тип зв'язку записано для {cid}, а серед дітей родини його немає")
                continue
            for side, kind, other, partner in (("father", rel.father, rel.mother, f.wife),
                                               ("mother", rel.mother, rel.father, f.husband)):
                # Вітчим — чоловік рідної матері: без неї в родині «step» ні до кого.
                if kind == "step" and not (partner and other == "birth"):
                    r.add("WARN", "kin_step", fid,
                          f"{cid}: {side} step, а рідного з другого боку немає",
                          say=("Вітчим" if side == "father" else "Мачуха")
                              + " без рідного батька чи матері в тій самій родині",
                          who=cid)


def _chronology(c: Canon, r: Report) -> None:
    births: dict[str, Span | None] = {}
    deaths: dict[str, Span | None] = {}
    for pid, p in c.persons.items():
        for kind, store in (("birth", births), ("death", deaths)):
            facts = [f for f in p.facts if f.type == kind]
            spans = sorted({s for f in facts if (s := span_of(f.date))}, key=_order)
            los = [s.lo for s in spans if s.lo is not None]
            his = [s.hi for s in spans if s.hi is not None]
            if len(spans) > 1 and los and his and max(los) > min(his):
                said = ", ".join(map(str, spans))
                r.add("ERROR", "conflict", pid, f"кілька {kind} з різними роками [{said}]",
                      say=f"Роки {_FACT_UK[kind]} розходяться: {said}")
            elif len(facts) > 1:
                r.add("WARN", "duplicate_fact", pid, f"{len(facts)} фактів {kind} (дубль?)",
                      say=f"Фактів {_FACT_UK[kind]}: {len(facts)} — можливо, дубль")
            store[pid] = span_of(facts[0].date) if facts else None
        b, d = births[pid], deaths[pid]
        # Приватна збірка сайту ховає живих лише за позначкою `private`, тож
        # імовірно живий без неї — це дати й нотатки живої людини на сторінці.
        # Народження «між» — за пізнішим кінцем: людина могла народитись і тоді.
        # Смерть і без дати — смерть, як і для `private` в імпорті.
        if (b and not p.private
                and (b.hi or b.year) >= date.today().year - LIVING_WINDOW
                and not any(f.type == "death" or f.type in AFTER_DEATH for f in p.facts)):
            r.add("WARN", "maybe_living", pid,
                  f"народжений {b}, смерті немає, а private: false — якщо живий, "
                  f"позначити private: true",
                  say=f"Народження {b}, смерті немає — можливо, живий, а на сайті "
                      f"не прихований")
        if b and d and _most(b, d) < 0:
            r.add("ERROR", "chronology", pid, f"народження {b} пізніше за смерть {d}",
                  say=f"Народження {b} пізніше за смерть {d}")
        elif b and d and (least := _least(b, d)) > MAX_LIFESPAN:
            lived = _age(least, "щонайменше", b, d)
            r.add("WARN", "chronology", pid, f"прожив {lived} років",
                  say=f"Тривалість життя {lived} (роки {b}–{d})")
        _event_order(pid, p, r)

    for fid, f in c.families.items():
        m = _first(s for x in f.facts if x.type == "marriage" if (s := span_of(x.date)))
        if m:
            for role, who in (("husband", f.husband), ("wife", f.wife)):
                if not who:
                    continue
                b, d = births.get(who), deaths.get(who)
                age = _most(b, m) if b else inf
                if b and age < 0:
                    r.add("ERROR", "chronology", fid,
                          f"шлюб {m} раніше за народження {role} {who} ({b})",
                          say=f"Шлюб {m} раніше за народження ({b})", who=who)
                elif b and age < MIN_PARENT_AGE:
                    wed = _age(age, "щонайбільше", b, m)
                    r.add("WARN", "chronology", fid,
                          f"{role} {who} у шлюбі у віці {wed}",
                          say=f"{_ROLE_UK[role]} у шлюбі у віці {wed} "
                              f"(народж. {b}, шлюб {m})",
                          who=who)
                if d and _most(m, d) < 0:
                    r.add("ERROR", "chronology", fid,
                          f"шлюб {m} після смерті {role} {who} ({d})",
                          say=f"Шлюб {m} після смерті ({d})", who=who)
        for cid in f.children:
            cb = births.get(cid)
            if not cb:
                continue
            for role, who, top in (("батько", f.husband, MAX_FATHER_AGE),
                                   ("мати", f.wife, MAX_MOTHER_AGE)):
                # Вік і смерть до народження міряються лише рідним: мачуха могла
                # народитись після пасинка, опікун — померти до народження онука.
                if not who or K.parent_relation(f, cid, who, c.persons.get(cid)) != "birth":
                    continue
                b, d = births.get(who), deaths.get(who)
                if b:
                    # Замолодий — навіть за найбільшого можливого віку, застарий — за
                    # найменшого.
                    young, old = _most(b, cb), _least(b, cb)
                    if young < MIN_PARENT_AGE or old > top:
                        level: Severity = "ERROR" if young < MIN_PARENT_AGE else "WARN"
                        aged = (_age(young, "щонайбільше", b, cb) if level == "ERROR"
                                else _age(old, "щонайменше", b, cb))
                        # Дитина в реченні — іменем у називному: ID підміняє консоль.
                        r.add(level, "chronology", fid,
                              f"{role} {who} мав(ла) {aged} років при народженні {cid}",
                              say=f"{_ROLE_UK[role]} у віці {aged}, дитина {cid} "
                                  f"народжена {cb}",
                              who=who)
                # +1 рік на посмертне народження; для матері це неможливо.
                if d and _least(d, cb) > 1:
                    sev: Severity = "ERROR" if role == "мати" else "WARN"
                    died = "помер" if role == "батько" else "померла"
                    r.add(sev, "chronology", fid,
                          f"{role} {who} помер(ла) {d}, а {cid} народився {cb}",
                          say=f"{_ROLE_UK[role]} {died} {d}, а дитина {cid} народжена {cb}",
                          who=who)


def _event_order(pid: str, p: Person, r: Report) -> None:
    """Пари подій, з яких одна не буває раніше за іншу (`_EVENT_ORDER`)."""
    def first(kind: str) -> Span | None:
        return _first(s for f in p.facts if f.type == kind if (s := span_of(f.date)))

    for early_kind, late_kind, say in _EVENT_ORDER:
        early, late = first(early_kind), first(late_kind)
        if early and late and _most(early, late) < 0:
            r.add("WARN", "chronology", pid,
                  f"{late_kind} {late} раніше за {early_kind} {early}",
                  say=say.format(late=late, early=early), who=pid)


def _facts(c: Canon) -> Iterable[tuple[str, Any]]:
    for pid, p in c.persons.items():
        for f in p.facts:
            yield pid, f
    for fid, fam in c.families.items():
        for f in fam.facts:
            yield fid, f


def _refs(c: Canon, r: Report) -> None:
    """Місця, джерела й `[[…]]` вказують на те, що є."""
    for owner, f in _facts(c):
        if f.place_id and f.place_id not in c.places:
            r.add("ERROR", "missing_ref", owner, f"{f.type}: place_id {f.place_id} не існує")
        for cit in f.citations:
            if cit.source_id not in c.sources:
                r.add("ERROR", "missing_ref", owner,
                      f"{f.type}: цитата на джерело {cit.source_id}, якого немає")
    known = c.all_ids()
    for eid, path in c.files.items():
        text = path.read_text(encoding="utf-8")
        for m in sorted(set(WIKILINK.findall(text))):
            if m not in known:
                r.add("WARN", "wikilink", eid, f"[[{m}]] → такого ID немає",
                      say=f"Посилання на {m}, а такої картки немає")


def _citations(c: Canon, r: Report) -> None:
    """Статус факту має спиратись на доказ відповідної сили."""
    for owner, f in _facts(c):
        if f.status != "confirmed":
            continue
        if not f.citations:
            r.add("WARN", "uncited", owner,
                  f"{f.type}: confirmed без жодної цитати — у дереві виглядає як доведений",
                  say=f"Факт {_FACT_UK[f.type]} позначено доведеним, а джерела немає")
        elif not any(ci.confidence in STRONG_CONFIDENCE for ci in f.citations):
            r.add("WARN", "weak_confirmed", owner,
                  f"{f.type}: confirmed, але цитати лише "
                  f"{sorted({ci.confidence for ci in f.citations})}",
                  say=f"Факт {_FACT_UK[f.type]} позначено доведеним, а джерела лише "
                      f"непрямі чи слабкі")
        if f.citations and all(
                (src := c.sources.get(ci.source_id)) is not None and src.type in TREE_TYPES
                for ci in f.citations):
            # Довідка, а не попередження: `--trust-tree` — свідоме рішення людини.
            r.add("INFO", "tree_only", owner,
                  f"{f.type}: confirmed тримається лише деревом GEDCOM — звірити з документом",
                  say=f"Факт {_FACT_UK[f.type]} доведений лише деревом з іншої програми")


# ── гіпотези ─────────────────────────────────────────────────────────────────
#: Відкрита гіпотеза, якої не торкались стільки днів, — напевно, забута.
STALE_DAYS = 60


def _hypotheses(c: Canon, r: Report) -> None:
    """Кожна відкрита гіпотеза каже, що її розв'яже; кожен спірний факт — на гіпотезі.

    🔴 Це правила-ERROR навмисно: правило в нотатках агент забуває через десять
    кроків, а git-хук канону не пускає в коміт картку з помилкою. Тож спірний
    факт без гіпотези чи гіпотеза без «що розв'яже» не лягають у канон узагалі.
    """
    from nyshporka.core import casekey

    known = c.all_ids()
    for hid, h in c.hypotheses.items():
        if h.status != "closed" and not h.decides.strip():
            r.add("ERROR", "hyp_no_decides", hid,
                  "відкрита гіпотеза без `decides`: який документ чи рядок її розв'яже")
        if h.status == "closed" and not (h.verdict.strip() and h.reopen_if.strip()):
            r.add("ERROR", "hyp_no_reopen", hid,
                  "закрита гіпотеза без `verdict` (хто й коли вирішив) або `reopen_if` "
                  "(який новий доказ її відкриває)")
        if h.status == "awaiting" and not h.hits:
            r.add("ERROR", "hyp_awaiting_no_hits", hid,
                  "чекає вердикту, але хітів немає — на що тоді дивитись людині")
        if len(h.hits) > MAX_HITS:
            r.add("ERROR", "hyp_too_many_hits", hid,
                  f"{len(h.hits)} хітів, а людина розбирає не більше {MAX_HITS}: решта — "
                  f"у звіті заходу, тут лише ті, від яких щось залежить")
        for ref in (*h.about, *h.versus):
            if ref not in known:
                r.add("ERROR", "missing_ref", hid, f"посилання на {ref}, якого немає")
        for vid in h.versus:
            if vid in c.hypotheses and hid not in c.hypotheses[vid].versus:
                r.add("WARN", "one_sided", hid, f"versus {vid}, а {vid} про {hid} не знає",
                      say=f"Гіпотеза суперечить {vid}, а та про неї не згадує")
        for cit in h.citations:
            if cit.source_id not in c.sources:
                r.add("ERROR", "missing_ref", hid, f"цитата на джерело {cit.source_id}, якого немає")
        for hit in h.hits:
            ck = casekey.parse(hit.case)
            if ck is None:
                r.add("ERROR", "hyp_bad_case", hid,
                      f"хіт «{hit.case}»: не ключ справи (треба REPO/фонд/опис/справа)")
            elif ck.key != hit.case:
                r.add("ERROR", "hyp_bad_case", hid,
                      f"хіт «{hit.case}»: ключ пишеться «{ck.key}» — інакше вердикт "
                      f"із журналу до нього не знайдеться")
        if h.status != "closed" and (date.today() - h.updated).days > STALE_DAYS:
            r.add("WARN", "hyp_stale", hid,
                  f"не оновлювалась з {h.updated} — або рухається, або чесно закривається",
                  say=f"Гіпотеза не оновлювалась з {h.updated:%d.%m.%Y}")

    for owner, f in _facts(c):
        if f.hypothesis and f.hypothesis not in c.hypotheses:
            r.add("ERROR", "missing_ref", owner, f"{f.type}: hypothesis {f.hypothesis} не існує")
        elif f.status == "disputed" and not f.hypothesis:
            r.add("ERROR", "disputed_unlinked", owner,
                  f"{f.type}: disputed без `hypothesis` — спірний факт мусить казати, "
                  f"чим він вирішиться")

    covered = {x for h in c.hypotheses.values() for x in h.about}
    for pid, p in c.persons.items():
        if ((p.hypothetical_parent_family or p.hypothetical_spouse_families
             or p.hypothetical_other_parent_families) and pid not in covered):
            r.add("WARN", "hypothetical_unlinked", pid,
                  "гіпотетичний родинний зв'язок без гіпотези, що має цю особу в `about`",
                  say="Гіпотетичний родинний зв'язок не описано жодною гіпотезою")
    for fid, fam in c.families.items():
        if fam.hypothetical_children and fid not in covered:
            r.add("WARN", "hypothetical_unlinked", fid,
                  "гіпотетичні діти без гіпотези, що має цю родину в `about`",
                  say="Гіпотетичних дітей не описано жодною гіпотезою")

    _verdict_ready(c, r)


def _verdict_ready(c: Canon, r: Report) -> None:
    """Вердикт на хіт уже записано гортачем, а гіпотеза досі його чекає."""
    waiting = [(hid, h) for hid, h in c.hypotheses.items() if h.status != "closed" and h.hits]
    if not waiting:
        return
    path = c.root / "data" / "derived" / "verdicts.json"
    try:
        journal = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(journal, dict):
        return
    from nyshporka.core import legacy_key

    for hid, h in waiting:
        for hit in h.hits:
            rows = legacy_key.get(journal, hit.case)
            if not isinstance(rows, dict):
                continue
            for ck, row in rows.items():
                parts = ck.split("|")
                if len(parts) < 3 or Path(parts[1]).stem.lower() != hit.scan.lower():
                    continue
                if hit.line is not None and parts[2] != str(hit.line):
                    continue
                verdict = row.get("verdict") if isinstance(row, dict) else None
                r.add("WARN", "hyp_verdict_ready", hid,
                      f"на хіт {hit.case} {hit.scan} уже є вердикт «{verdict}» — "
                      f"оновити гіпотезу й вирізати хіт",
                      say=f"На знахідку вже є вердикт «{verdict}» — гіпотезу пора оновити")
                break


# ── докази ───────────────────────────────────────────────────────────────────
def manifest_path(root: Path) -> Path:
    from nyshporka.canon import refs as R

    return R.citations_dir(root) / "MANIFEST_citations.json"


def evidence_refs(text: str) -> set[str]:
    found = set(_IN_TICKS.findall(text)) | set(_BARE.findall(text)) | set(_YAML_FIELD.findall(text))
    return {p.strip().rstrip(".,;:)»") for p in found}


def _resolves(resolve: Callable[[str], Path], p: str) -> bool:
    """Чи вказує рядок на щось реальне.

    🔴 Спершу диск, потім здогадки: `PPR_1925-1930.pdf` — справжній файл, хоч
    і схожий на діапазон сторінок.
    """
    if resolve(p).exists():
        return True
    # Ім'я з пробілами голий regex обрізав по першому пробілу. Приймаємо лише
    # єдиного кандидата з таким префіксом — кілька означають збіг, а не файл.
    parent, _, stem = p.rpartition("/")
    folder = resolve(parent + "/")
    if stem and folder.is_dir() and len(list(folder.glob(stem + "*"))) == 1:
        return True
    if "," in p:
        parts = [x.strip() for x in p.split(",") if x.strip()]
        base = parts[0].rpartition("/")[0]
        if all(resolve(x if "/" in x else f"{base}/{x}").exists() for x in parts):
            return True
    return False


def _evidence(c: Canon, r: Report, hash_evidence: bool) -> None:
    from nyshporka.canon import refs as R

    root = c.root
    resolve = R.resolver(root)
    for eid, path in c.files.items():
        refs = evidence_refs(path.read_text(encoding="utf-8"))
        for p in sorted(refs):
            if len(p.split("/")) < 4 or _resolves(resolve, p):
                continue
            # Той самий шлях міг потрапити двічі: цілим і обрізаним по пробілу.
            if any(q != p and q.startswith(p) and _resolves(resolve, q) for q in refs):
                continue
            if _TEMPLATE.search(p):
                r.add("WARN", "not_a_path", eid, f"{p}: шаблон або перелік — не шлях",
                      say="Доказ записано шаблоном чи переліком, а не файлом")
            elif _RANGE_TAIL.search(p):
                r.add("WARN", "not_a_path", eid,
                      f"{p}: діапазон сторінок замість файлу — розписати явно",
                      say="Доказ записано діапазоном сторінок, а не файлом")
            else:
                r.add("ERROR", "evidence_missing", eid, f"доказу немає на диску: {p}")

    man = manifest_path(root)
    if not man.is_file():
        return
    try:
        records = json.loads(man.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        r.add("ERROR", "manifest", _rel(root, man), f"маніфест не читається: {exc}")
        return
    if isinstance(records, list):
        records = {str(r.get("secured_to") or i): r for i, r in enumerate(records)
                   if isinstance(r, dict)}
    for key, rec in records.items():
        if not isinstance(rec, dict):
            continue
        target = rec.get("secured_to") or key
        f = resolve(target)
        cited = rec.get("cited_by") or []
        foreign = _foreign_owners(root, cited)
        if not f.is_file():
            if foreign:
                r.add("WARN", "manifest_missing_foreign", target,
                      f"чужий доказ: цитує лише проєкт {', '.join(foreign)} — "
                      f"ця перевірка його не лагодить (cited_by {cited})",
                      say="Доказ чужого проєкту Майстерні відсутній на диску")
            else:
                r.add("ERROR", "manifest_missing", target,
                      f"у маніфесті є, на диску немає (cited_by {cited})")
            continue
        if hash_evidence and rec.get("sha256"):
            got = hashlib.sha256(f.read_bytes()).hexdigest()
            if got != rec["sha256"]:
                msg = f"sha256 у маніфесті {rec['sha256'][:12]}…, на диску {got[:12]}…"
                if foreign:
                    r.add("WARN", "manifest_hash_foreign", target,
                          f"чужий доказ: цитує лише проєкт {', '.join(foreign)} — "
                          f"ця перевірка його не лагодить ({msg})",
                          say="Хеш доказу чужого проєкту Майстерні розійшовся з диском")
                else:
                    r.add("ERROR", "manifest_hash", target, msg)


def _foreign_owners(root: Path, cited: list[object]) -> list[str]:
    """Проєкти з `cited_by`, якщо доказ цитують ЛИШЕ вони, а не цей проєкт.

    Маніфест один на Майстерню: чужий зламаний доказ не мусить валити перевірку
    (і збірку сайту) цього проєкту. Порожній `cited_by` (власник невідомий) і
    корінь старого типу без проєктів — як раніше, ERROR: тоді повертається `[]`.
    """
    from nyshporka.canon import refs as R

    if R.project_id(root) is None or not cited:
        return []
    entries = [x for x in cited if isinstance(x, str)]
    if not entries or any(R.owns(root, x) for x in entries):
        return []
    return sorted({x.split(":", 1)[0] if ":" in x else x for x in entries})


def _orphans(c: Canon, r: Report) -> None:
    linked: set[str] = set()
    for f in c.families.values():
        linked.update(f.children, f.hypothetical_children)
        linked.update(x for x in (f.husband, f.wife, f.hypothetical_husband,
                                  f.hypothetical_wife) if x)
    for pid, p in c.persons.items():
        if (p.parent_family or p.other_parent_families or p.spouse_families
                or p.hypothetical_parent_family or p.hypothetical_spouse_families
                or p.hypothetical_other_parent_families or pid in linked):
            continue
        r.add("INFO", "orphan", pid, f"{p.primary_name}: жодного зв'язку, навіть гіпотетичного",
              say="Жодного родинного зв'язку, навіть гіпотетичного")
