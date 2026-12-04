from __future__ import annotations

from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from nyshporka.models.fact import Fact

#: Зв'язок дитини з батьком чи матір'ю родини (#43). Читати його — лише через
#: `nyshporka.models.kin.relation`, не з `Family.child_relations` напряму: там же
#: правило для дитини, якої в переліку немає.
ParentRelation = Literal["birth", "adopted", "step", "foster", "guardian", "sealing",
                         "unknown", "other"]


class ChildRelation(BaseModel):
    """Тип зв'язку дитини з чоловіком (`father`) і дружиною (`mother`) родини."""

    model_config = ConfigDict(extra="forbid")

    father: ParentRelation = "birth"
    mother: ParentRelation = "birth"


class Family(BaseModel):
    """Канонічна модель родини (шлюб). SoT у data/canonical/families/{id}.md."""

    model_config = ConfigDict(extra="forbid")
    OMIT_IF_DEFAULT: ClassVar[frozenset[str]] = frozenset({"child_relations"})

    id: str
    husband: str | None = None
    wife: str | None = None
    children: list[str] = []
    # Гіпотетичні (не верифіковані) члени родини. Дзеркало Person.hypothetical_*.
    # Двосторонність: Person.hypothetical_parent_family=F → F.hypothetical_children містить P.
    hypothetical_husband: str | None = None
    hypothetical_wife: str | None = None
    hypothetical_children: list[str] = []
    child_relations: dict[str, ChildRelation] = Field(
        default_factory=dict,
        description="Нерідні зв'язки: ID дитини → тип зв'язку з батьком і з матір'ю. "
                    "Дитини немає в переліку — вона рідна з обох боків (#43).")
    facts: list[Fact] = []
    aliases: list[str] = []
    notes: str = ""
