from __future__ import annotations

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from nyshporka.models.common import LangCode, MediaRef


class Place(BaseModel):
    """Канонічна модель місця. SoT у data/canonical/places/{id}.md."""

    model_config = ConfigDict(extra="forbid")
    OMIT_IF_DEFAULT: ClassVar[frozenset[str]] = frozenset({"coords_source", "coords_checked"})

    id: str
    name: str = Field(description="Канонічна форма українською.")
    name_variants: dict[LangCode, str] = {}
    osm_id: int | None = None
    coords: tuple[float, float] | None = None
    coords_source: str | None = Field(
        default=None,
        description="Звідки координати (#51): manual, gedcom, wikidata:Q…, osm:<id>.")
    coords_checked: bool = Field(
        default=False, description="Точку підтвердила людина: з дерева чи геокодера — ні.")
    admin: list[str] = Field(
        default_factory=list,
        description="Адміністративний ланцюг: ['Україна', 'Вінницька обл.', 'Городківка'].",
    )
    period_notes: str = Field(
        default="",
        description="Зміни приналежності в часі (напр. «1939-1944 — рейхскомісаріат»).",
    )
    media: list[MediaRef] = Field(
        default_factory=list,
        description="Докази про саме місце: вирізка з карти, рядок довідника поселень, фото.",
    )
    notes: str = ""
