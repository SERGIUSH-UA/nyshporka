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
    # Нерідні батьки (#43): рішення про усиновлення чи опіку — фактом з датою й
    # цитатою, а не лише позначкою на зв'язку в `Family.child_relations`.
    "adoption",
    "guardianship",
    "other",
]

#: Сліди смерті, що вже настала: без запису смерті вони кажуть те саме, що й
#: вона. Один перелік на `canon check` (`maybe_living`), відкритий сайт
#: (`public.hidden_ids`) і `private` з імпорту GEDCOM: розійдуться — сайт
#: покаже того, кого check не попередив, або навпаки.
AFTER_DEATH: tuple[FactType, ...] = ("burial", "cremation", "probate")

#: Події дитинства (#43): рік такої події — майже рік народження, а не доросле
#: життя. Ні оцінка років (`reindex`), ні відкритий сайт (`public.hidden_ids`) не
#: можуть відступати від нього на «дорослу роль»: усиновлену 1930 року дитину
#: показали б як народжену до 1915-го.
CHILDHOOD: tuple[FactType, ...] = ("adoption", "guardianship")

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
