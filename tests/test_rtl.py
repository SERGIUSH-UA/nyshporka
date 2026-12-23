"""Іврит у програмі: письмо справа наліво тримається логічними властивостями.

Фізичний відступ (`margin-left`) у спільному стилі українською виглядає добре, а
івритом стає не з того боку, і без знімка цього не видно. Тож нове правило пише
`margin-inline-start`, а де бік справді фізичний (гортач сканів, стрілочка з
рамки) — рядок стоїть у переліку нижче.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src" / "nyshporka"
STYLI = [
    "daemon/static/app.css",
    "daemon/static/access.css",
    "ui/static/base.css",
    "site/data/assets/css/theme.css",
    "site/data/assets/css/tree.css",
    "site/data/assets/css/map.css",
    "site/data/assets/css/graph.css",
]
FIZYCHNE = re.compile(
    r"(?:margin|padding)-(?:left|right)\b|border-(?:left|right)\b"
    r"|text-align:\s*(?:left|right)\b|float:\s*(?:left|right)\b"
)
CHOTYRY = re.compile(
    r"\b(?:margin|padding):\s*([^\s;}]+) ([^\s;}]+) ([^\s;}]+) ([^\s;}!]+)\s*[;}]"
)
#: Бік тут фізичний навмисно: стрілочки, намальовані рамкою (їх розвертає
#: `transform` у правилах `[dir="rtl"]`), і бічна панель гортача сканів.
DOZVOLENO = (
    "border-right: 2px solid var(--fg-3); border-bottom: 2px solid var(--fg-3);",
    "border-right: 2px solid var(--fg-3); border-top: 2px solid var(--fg-3);",
    ".chev-s { display: inline-block;",
    "background: var(--s-1); border-left: 1px solid var(--line-2);",
)


def _ryadky(shliakh: str) -> list[tuple[int, str]]:
    text = (SRC / shliakh).read_text(encoding="utf-8")
    bez = re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m[0]), text, flags=re.S)
    return [(i, r) for i, r in enumerate(bez.split("\n"), 1) if '[dir="rtl"]' not in r]


@pytest.mark.parametrize("shliakh", STYLI)
def test_no_physical_sides_in_shared_styles(shliakh: str) -> None:
    vady = []
    for i, r in _ryadky(shliakh):
        if any(d in r for d in DOZVOLENO):
            continue
        if FIZYCHNE.search(r) or any(m[2] != m[4] for m in CHOTYRY.finditer(r)):
            vady.append(f"{shliakh}:{i} {r.strip()[:100]}")
    assert not vady, "лівий-правий бік у спільному стилі ламає іврит:\n" + "\n".join(vady)


def test_console_turns_the_page_for_hebrew() -> None:
    js = (SRC / "daemon/static/core/strings.js").read_text(encoding="utf-8")
    assert "['he', 'עברית']" in js
    assert "documentElement.dir" in js
    assert (SRC / "daemon/static/core/strings/he.js").is_file()


def test_family_tree_canvas_stays_left_to_right() -> None:
    """Дерево малюється в координатах: розвернуте, воно губить підписи за картками."""
    css = (SRC / "site/data/assets/css/theme.css").read_text(encoding="utf-8")
    m = re.search(r'\[dir="rtl"\] :is\(([^)]*)\) \{ direction: ltr; \}', css)
    assert m
    for klas in (".nysh-tree__svg", ".nysh-graph__canvas", ".nysh-map__canvas"):
        assert klas in m[1]
