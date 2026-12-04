"""🗂 Нове поле моделі канону, поки порожнє, у картку не пишеться (`OMIT_IF_DEFAULT`):
інакше воно лягало б `null` у кожну перезаписану картку, і ту вже не прочитала б
старіша версія пакета (`extra="forbid"`)."""
from __future__ import annotations

from pathlib import Path
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from nyshporka.storage.files import write_entity


class _Inner(BaseModel):
    model_config = ConfigDict(extra="forbid")
    OMIT_IF_DEFAULT: ClassVar[frozenset[str]] = frozenset({"fresh"})

    old: str | None = None
    fresh: str | None = None


class _Card(BaseModel):
    model_config = ConfigDict(extra="forbid")
    OMIT_IF_DEFAULT: ClassVar[frozenset[str]] = frozenset({"links", "by_id"})

    id: str
    legacy: list[str] = Field(default_factory=list)
    links: list[str] = Field(default_factory=list)
    by_id: dict[str, _Inner] = Field(default_factory=dict)
    items: list[_Inner] = Field(default_factory=list)
    notes: str = ""


def _front(path: Path) -> str:
    return path.read_text(encoding="utf-8").split("---")[1]


def test_empty_new_fields_stay_out_of_the_card(tmp_path: Path) -> None:
    path = tmp_path / "X1.md"
    write_entity(path, _Card(id="X1", items=[_Inner(old="a")]))
    front = _front(path)
    assert "legacy: []" in front, "старе поле пишеться, як і раніше"
    assert "old: a" in front
    assert "links" not in front and "by_id" not in front and "fresh" not in front


def test_filled_new_fields_are_written_and_read_back(tmp_path: Path) -> None:
    import frontmatter

    path = tmp_path / "X2.md"
    card = _Card(id="X2", links=["F1"], by_id={"I1": _Inner(fresh="b")},
                 items=[_Inner(fresh="c")])
    write_entity(path, card)
    meta = frontmatter.load(str(path)).metadata
    assert meta["links"] == ["F1"]
    assert meta["by_id"] == {"I1": {"old": None, "fresh": "b"}}
    assert meta["items"] == [{"old": None, "fresh": "c"}]
    assert _Card.model_validate({**meta, "notes": ""}) == card


#: 🔒 Поля, що пишуться в картку завжди — формат картки на 0.49. Нове поле моделі
#: канону йде в `OMIT_IF_DEFAULT` своєї моделі, а не сюди: тоді, поки порожнє, його
#: немає в картці, і її читає старіша версія пакета. Розширювати цей перелік —
#: свідомо міняти формат картки для всіх канонів.
ALWAYS_WRITTEN = {
    # Нова модель #43: живе лише всередині `Family.child_relations`, яке саме
    # в OMIT_IF_DEFAULT, тож старі картки її не мають.
    "ChildRelation": {"father", "mother"},
    "Citation": {"accessed", "confidence", "note", "page", "quote", "source_id"},
    "CoverageSpan": {"note", "parish", "place_ids", "record_types", "region", "settlements",
                     "status", "year_from", "year_to"},
    "Fact": {"citations", "date", "hypothesis", "note", "place_id", "status", "type", "value"},
    "Family": {"aliases", "children", "facts", "husband", "hypothetical_children",
               "hypothetical_husband", "hypothetical_wife", "id", "notes", "wife"},
    "Floruit": {"from_year", "note", "to_year"},
    "GedDate": {"precision", "qualifier", "range_end", "value"},
    "Hit": {"case", "eye", "line", "reading", "scan", "strength"},
    "Hypothesis": {"about", "basis", "citations", "claim", "decides", "hits", "id", "notes",
                   "reopen_if", "status", "updated", "verdict", "versus"},
    "MediaRef": {"caption", "path", "sha256", "type", "url"},
    "NameVariant": {"form", "given", "lang", "primary", "surname"},
    "Person": {"aliases", "facts", "floruit", "hypothetical_parent_family",
               "hypothetical_spouse_families", "id", "media", "names", "notes", "parent_family",
               "private", "sex", "spouse_families"},
    "Place": {"admin", "coords", "id", "media", "name", "name_variants", "notes", "osm_id",
              "period_notes"},
    "Source": {"authority", "coverage", "fetched", "id", "notes", "raw_path", "repository_ref",
               "title", "type", "url"},
}


def _canon_models() -> dict[str, type[BaseModel]]:
    import inspect
    import typing

    import nyshporka.models as M

    seen: dict[str, type[BaseModel]] = {}

    def walk(cls: type[BaseModel]) -> None:
        if cls.__name__ in seen:
            return
        seen[cls.__name__] = cls
        for f in cls.model_fields.values():
            stack = [f.annotation]
            while stack:
                t = stack.pop()
                stack.extend(typing.get_args(t))
                if inspect.isclass(t) and issubclass(t, BaseModel):
                    walk(t)

    for name in ("Person", "Family", "Place", "Source", "Hypothesis"):
        walk(getattr(M, name))
    return seen


def test_every_new_canon_field_is_omitted_while_empty() -> None:
    models = _canon_models()
    assert set(models) == set(ALWAYS_WRITTEN), "нова модель канону — додай її сюди"
    for name, cls in models.items():
        omit = getattr(cls, "OMIT_IF_DEFAULT", frozenset())
        extra = set(cls.model_fields) - ALWAYS_WRITTEN[name] - omit
        assert not extra, (f"{name}: нові поля {sorted(extra)} — у OMIT_IF_DEFAULT, інакше "
                           f"вони ляжуть у кожну картку й старіша версія її не прочитає")
        for field in omit:
            assert not cls.model_fields[field].is_required(), \
                f"{name}.{field}: нове поле без типового значення не прочитає старі картки"
