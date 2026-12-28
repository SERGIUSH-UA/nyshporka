from __future__ import annotations

import re
from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

LangCode = Literal["uk", "ru", "pl", "ro", "en", "de", "yi", "he", "other"]
DatePrecision = Literal["day", "month", "year", "decade", "century"]
DateQualifier = Literal["exact", "about", "before", "after", "between", "estimated", "calculated"]


class GedDate(BaseModel):
    """Дата у генеалогічному форматі. ISO для машинного парсингу, qualifier для семантики."""

    model_config = ConfigDict(extra="forbid")

    value: str = Field(description="ISO-формат: '1968-04-01', '1968-04' або '1968'")
    precision: DatePrecision = "day"
    qualifier: DateQualifier = "exact"
    range_end: str | None = Field(default=None, description="Кінець діапазону для BET..AND")


class NameVariant(BaseModel):
    """Форма імені у конкретній мові/традиції."""

    model_config = ConfigDict(extra="forbid")

    form: str
    lang: LangCode = "uk"
    primary: bool = False
    given: str | None = None
    surname: str | None = None


#: Місце посилання «подія чи джерело родини» в підписі медіа: у картки родини поля медіа
#: немає, тож засів із GEDCOM кладе його в картку подружжя (#47).
FAMILY_ORIGIN = "родина"
#: Те саме медіа стоїть і просто в особи: «Портрет (особа; родина)» — воно й портрет.
PERSON_ORIGIN = "особа"
_FAMILY_CAPTION = re.compile(
    rf"(?:^|\(|; ){FAMILY_ORIGIN}(?:, (?:подія|джерело)\b|; |\)|$)")


def is_family_media(m: MediaRef) -> bool:
    """Медіа родини в картці одного з подружжя — за підписом.

    🔴 Воно показується за правилами родини, а не особи: дата шлюбу каже про другого з
    подружжя й дітей, хоч сам власник картки давно помер."""
    return bool(m.caption and _FAMILY_CAPTION.search(m.caption))


def is_own_media(m: MediaRef) -> bool:
    """Чи медіа належить самій особі: лише родинне — ні, а те, що стоїть і в особи, і в її
    родини, — так."""
    return not is_family_media(m) or bool(
        re.search(rf"(?:^|\(){PERSON_ORIGIN}; ", m.caption or ""))


class MediaRef(BaseModel):
    """Посилання на медіа (фото/документ). sha256 — ключ у MANIFEST.json.

    Медіа з дерева GEDCOM буває без файлу: лише `external_id` (ID в програмі
    родоводу) і підпис — це допустимий стан, а не помилка (#47)."""

    model_config = ConfigDict(extra="forbid")
    OMIT_IF_DEFAULT: ClassVar[frozenset[str]] = frozenset({"external_id", "format", "primary"})

    sha256: str | None = None
    path: str | None = Field(default=None, description="Шлях відносно кореня проєкту.")
    url: str | None = Field(default=None, description="Оригінальний URL (може протухнути).")
    caption: str | None = None
    type: Literal["photo", "document", "other"] = "photo"
    external_id: str | None = Field(
        default=None, description="ID медіа в програмі родоводу: `<префікс>:<ID>`, як у aliases.")
    format: str | None = Field(default=None, description="Формат файлу: jpg, pdf, …")
    primary: bool = Field(default=False, description="Основне фото особи (`_PRIM Y`).")
