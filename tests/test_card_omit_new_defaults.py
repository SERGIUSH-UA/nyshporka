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
