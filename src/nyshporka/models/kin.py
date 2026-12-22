"""👪 Зв'язок дитини з батьками родини (#43): одна точка правди.

Канон тримає тип зв'язку лише в `Family.child_relations`, і лише нерідний.
Правило для дитини, якої там немає, живе тут, а не в кожному читачеві:

- родина в `other_parent_families` (чи `hypothetical_other_parent_families`)
  дитини — тип не записано (`unknown`): інакше дитина мала б дві рідні родини й
  подвійних предків;
- будь-яка інша (рідна `parent_family`, гіпотетична, стара картка без нових
  полів) — рідна з обох боків, як і до #43.

`check`, дерево, reindex, сайт і `public.hidden_ids` питають лише ці функції.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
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
    if child is not None and family.id in (*child.other_parent_families,
                                           *child.hypothetical_other_parent_families):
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


#: Ким доводиться брат чи сестра (R17). `half_*` — спільний один рідний, а другі
#: батьки відомі й різні. `father`/`mother` — спільний цей, а другого в когось не
#: записано: рідні вони чи ні, канон не знає, і вирішувати за нього не можна.
SiblingKind = Literal["full", "half_father", "half_mother", "father", "mother", "step", "other"]


@dataclass(frozen=True)
class Sibling:
    id: str
    kind: SiblingKind
    hypothetical: bool = False


class SiblingIndex:
    """Брати й сестри особи з типом: з її батьківських родин і з інших родин її
    рідних батьків. Індекс — раз на канон: пошук родин за батьком не лінійний."""

    def __init__(self, persons: Iterable[Person], families: Iterable[Family]) -> None:
        self.persons = {p.id: p for p in persons}
        self.families = {f.id: f for f in families}
        self._by_parent: dict[str, list[Family]] = {}
        for f in self.families.values():
            for pid in dict.fromkeys(x for x in (f.husband, f.wife) if x):
                self._by_parent.setdefault(pid, []).append(f)

    def birth_parents(self, pid: str) -> tuple[str | None, str | None]:
        """(батько, мати) — лише рідні й підтверджені."""
        person = self.persons.get(pid)
        father = mother = None
        for fid in parent_families(person) if person else []:
            fam = self.families.get(fid)
            if fam is None or pid not in fam.children:
                continue
            rel = relation(fam, pid, person)
            father = father or (fam.husband if rel.father == "birth" else None)
            mother = mother or (fam.wife if rel.mother == "birth" else None)
        return father, mother

    def of(self, pid: str) -> list[Sibling]:
        person = self.persons.get(pid)
        if person is None:
            return []
        own = [self.families[f] for f in parent_families(person) if f in self.families]
        out: dict[str, Sibling] = {}

        def add(cid: str, fam: Family, hyp: bool) -> None:
            if cid != pid and cid in self.persons and cid not in out:
                out[cid] = Sibling(cid, self._kind(pid, cid, fam, hyp), hyp)

        for fam in own:
            for cid in fam.children:
                add(cid, fam, False)
        for par in self.birth_parents(pid):
            for fam in self._by_parent.get(par, []) if par else []:
                for cid in fam.children:
                    if parent_relation(fam, cid, par or "", self.persons.get(cid)) == "birth":
                        add(cid, fam, False)
        for fam in own:
            for cid in fam.hypothetical_children:
                add(cid, fam, True)
        return list(out.values())

    def _kind(self, pid: str, cid: str, fam: Family, hyp: bool) -> SiblingKind:
        mine, theirs = relation(fam, pid, self.persons[pid]), relation(fam, cid, self.persons[cid])
        in_fam = pid in fam.children
        if in_fam and not is_nonbirth(mine) and not is_nonbirth(theirs):
            return "full"
        af, am = self.birth_parents(pid)
        bf, bm = self.birth_parents(cid)
        if hyp:
            bf = bf or (fam.husband if theirs.father == "birth" else None)
            bm = bm or (fam.wife if theirs.mother == "birth" else None)
        same_f, same_m = bool(af) and af == bf, bool(am) and am == bm
        if same_f and same_m:
            return "full"
        if same_f:
            return "half_father" if am and bm else "father"
        if same_m:
            return "half_mother" if af and bf else "mother"
        step = "step" in (mine.father, mine.mother, theirs.father, theirs.mother)
        return "step" if step else "other"
