from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from nyshporka.models.citation import Citation
from nyshporka.models.common import GedDate

FactType = Literal[
    "birth",
    "death",
    "marriage",
    "divorce",
    "residence",
    "occupation",
    "education",
    "baptism",
    "burial",
    "emigration",
    "military",
    "religion",
    "nationality",
    # Події, які GEDCOM має окремими тегами (#45): у `other` вони розмивались,
    # і перевірка хронології не могла їх розрізнити.
    "immigration",
    "naturalization",
    "census",
    "confirmation",
    "probate",
    "will",
    "cremation",
    "engagement",
    "graduation",
    "retirement",
    "description",
    "title",
    "other",
]

FactStatus = Literal["confirmed", "hypothesis", "disputed"]


class Fact(BaseModel):
    """Одиниця факту: подія/атрибут із датою, місцем і списком цитат."""

    model_config = ConfigDict(extra="forbid")

    type: FactType
    date: GedDate | None = None
    place_id: str | None = None
    value: str | None = None
    citations: list[Citation] = []
    status: FactStatus = "hypothesis"
    #: Супровід події, для якого немає окремого поля: `NOTE`, `AGE`, `ADDR` з
    #: GEDCOM. В експортах Ancestry саме тут зміст запису — адреса з перепису,
    #: судно, порт. Порожньо — нічого; картки без поля читаються як і були.
    note: str = ""
    #: Картка гіпотези (`H…`), що каже, чим цей факт вирішиться. Для `disputed`
    #: обов'язкова: спірний факт без неї `canon check` не пропускає.
    hypothesis: str | None = None
