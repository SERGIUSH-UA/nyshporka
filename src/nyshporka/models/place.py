from __future__ import annotations

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from nyshporka.models.common import LangCode, MediaRef


class Place(BaseModel):
    """Канонічна модель місця. SoT у data/canonical/places/{id}.md."""

    model_config = ConfigDict(extra="forbid")
    OMIT_IF_DEFAULT: ClassVar[frozenset[str]] = frozenset(
        {"coords_source", "coords_checked", "qid"})

    id: str
    name: str = Field(description="Канонічна форма українською.")
    name_variants: dict[LangCode, str] = {}
    osm_id: int | None = None
    qid: str | None = Field(
        default=None,
        description="Ключ поселення (#51): той самий, що в довіднику місць, картці справи "
                    "Супряги й на її карті — `Q…` (Wikidata), `p:<країна>-<реєстр>-<код>`, `r:…`.")
    coords: tuple[float, float] | None = None
    coords_source: str | None = Field(
        default=None,
        description="Звідки координати (#51): manual, gedcom, wikidata:Q…, osm:<id>, "
                    "p:… — реєстр країни.")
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

    def forms(self) -> list[str]:
        """Усі назви місця: канонічна й варіанти; кілька форм однієї мови — через « / ».

        Уточнення в дужках («Городище (Ольгопольський повіт)») лишається частиною форми:
        воно каже, котре з однойменних це місце, а не як іще його звуть."""
        parts = (p.strip() for f in (self.name, *self.name_variants.values())
                 for p in f.split(" / "))
        return list(dict.fromkeys(p for p in parts if p))
