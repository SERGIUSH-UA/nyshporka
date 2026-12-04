"""Редакція канонічних даних для публічного рендеру (docs/).

Canonical зберігає **повні** факти живих осіб. Це джерело істини для родини.
У docs/ потрапляє відредагована версія: точні дати → десятиліття, медіа
прибирається, наратив (notes) замінюється на маркер «дані приховані».

Канон лишається повним; редакція захищає від випадкової публікації приватної
збірки.
"""

from __future__ import annotations

from nyshporka.models import Fact, Family, Person


def redact_person(p: Person) -> Person:
    """Повернути копію Person з редагованими полями для приватних осіб."""
    if not p.private:
        return p
    return p.model_copy(
        update={
            "facts": [_redact_fact(f) for f in p.facts],
            "media": [],
            "notes": "_Особисті дані приховані для захисту приватності._",
        }
    )


def redact_family(f: Family, closed: set[str] | frozenset[str]) -> Family:
    """Родина, де хоч один член живий (`closed`), — з датами подій до десятиліття.

    🔴 Точна дата шлюбу живих — те саме, що їхній рік народження: її видно на
    сторінці родини, в «Житті» кожного з подружжя й у покажчиках. Члени — ті самі,
    що в `tree.json` (подружжя й діти, гіпотетичні теж)."""
    members = {x for x in (f.husband, f.wife, f.hypothetical_husband, f.hypothetical_wife,
                           *f.children, *f.hypothetical_children) if x}
    if not members & set(closed):
        return f
    return f.model_copy(update={"facts": [_redact_fact(x) for x in f.facts]})


def strip_notes(facts: list[Fact]) -> list[Fact]:
    """Факти без `note`: вона ховається там само, де нотатки картки."""
    return [_no_note(f) for f in facts]


def _no_note(f: Fact) -> Fact:
    return f.model_copy(update={"note": ""}) if f.note else f


def _redact_fact(f: Fact) -> Fact:
    # 🔴 `note` факту — той самий наратив, що й нотатки картки: адреса з
    # перепису, вік, а то й дата, якої розбирач не зрозумів («Дата: 12 травня
    # 1995»). Округлення дати до десятиліття її не прикрило б.
    f = _no_note(f)
    if f.date is None:
        return f
    new_date = f.date.model_copy(
        update={
            "value": _to_decade(f.date.value),
            "precision": "decade",
            "range_end": None,
        }
    )
    return f.model_copy(update={"date": new_date})


def _to_decade(value: str) -> str:
    head = value.split("-")[0]
    try:
        year = int(head)
    except ValueError:
        return value
    return f"{year // 10 * 10}"
