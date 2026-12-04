"""👪 Зв'язок дитини з батьками родини (#43): одна точка правди.

Канон тримає тип зв'язку лише в `Family.child_relations`, і лише нерідний.
Правило для дитини, якої там немає, живе тут, а не в кожному читачеві:

- родина в `other_parent_families` дитини — тип не записано (`unknown`): інакше
  дитина мала б дві рідні родини й подвійних предків;
- будь-яка інша (рідна `parent_family`, гіпотетична, стара картка без нових
  полів) — рідна з обох боків, як і до #43.

`check`, дерево, reindex, сайт і `public.hidden_ids` питають лише ці функції.
"""
from __future__ import annotations

from typing import Literal

from nyshporka.models.family import ChildRelation, Family, ParentRelation
from nyshporka.models.person import Person

Side = Literal["father", "mother"]

BIRTH = ChildRelation()
UNKNOWN = ChildRelation(father="unknown", mother="unknown")

#: Родовідна лінія за замовчуванням: предки, покоління й лічильники предків і
#: нащадків ідуть лише рідними зв'язками. Ширше — `lineage:` у `data/site/site.yml`.
LINEAGE_DEFAULT: frozenset[ParentRelation] = frozenset({"birth"})


def relation(family: Family, child_id: str, child: Person | None = None) -> ChildRelation:
    """Тип зв'язку дитини з чоловіком і дружиною родини."""
    if (rel := family.child_relations.get(child_id)) is not None:
        return rel
    if child is not None and family.id in child.other_parent_families:
        return UNKNOWN
    return BIRTH


def side_of(family: Family, parent_id: str) -> Side | None:
    """Ким особа є в родині: батьком (чоловік, і гіпотетичний) чи матір'ю."""
    if parent_id in (family.husband, family.hypothetical_husband):
        return "father"
    if parent_id in (family.wife, family.hypothetical_wife):
        return "mother"
    return None


def of_side(rel: ChildRelation, side: Side) -> ParentRelation:
    return rel.father if side == "father" else rel.mother


def parent_relation(family: Family, child_id: str, parent_id: str,
                    child: Person | None = None) -> ParentRelation:
    """Зв'язок дитини з одним із подружжя; не чоловік і не дружина — `unknown`."""
    side = side_of(family, parent_id)
    return of_side(relation(family, child_id, child), side) if side else "unknown"


def parent_families(person: Person) -> list[str]:
    """Усі батьківські родини особи: рідна першою, далі інші, без повторів."""
    out = [person.parent_family] if person.parent_family else []
    return out + [f for f in person.other_parent_families if f not in out]


def is_nonbirth(rel: ChildRelation) -> bool:
    return rel.father != "birth" or rel.mother != "birth"
