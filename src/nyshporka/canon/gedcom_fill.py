"""Дописати джерела й медіа дерева в канон, уже засіяний із того самого GEDCOM (#46).

Засів без `--import-sources` (а до 0.49.14 — і без медіа) лишав у каноні самі факти, а
повторного імпорту в непорожній канон немає. Тут дерево збирається в пам'яті тим самим
кодом, що й засів (`gedcom.read_tree`), і в картки дописується лише те, чого в них
бракує: картки `tree_source`, цитати фактів, перелік «Джерела з дерева» в тілі, медіа.
Решта картки — ручні правки, порядок ключів, коментарі — лишається байт у байт.

🔴 Картка береться за тими самими ознаками, що й для ID (`gedcom_ids`): файл засіву, ім'я
і дата народження, подружжя. Факт — за типом, датою, місцем і значенням. Факт, якого так
не знайдено (його виправили чи прибрали), цитати не дістає і названий у звіті: цитата
дерева під виправленою датою твердила б те, чого в джерелі немає.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

import frontmatter
import yaml
from pydantic import ValidationError

from nyshporka.canon import gedcom as G
from nyshporka.canon.gedcom_ids import (
    Skipped,
    births,
    family_differs,
    front_bounds,
    person_differs,
    same_as_seeded,
)
from nyshporka.core.workspace import Workspace
from nyshporka.models import Family, Person
from nyshporka.models.common import MediaRef
from nyshporka.models.fact import Fact
from nyshporka.models.source import TREE_REFS_HEAD, TREE_SOURCE
from nyshporka.storage.files import _omit_new_defaults, read_entity, read_source, write_entity
from nyshporka.utils.atomic import atomic_write_bytes

#: Куди в шапці картки дописати і що: `("media",)`, `("facts", 2, "citations")`.
Adds = dict[tuple[Any, ...], list[dict[str, Any]]]


@dataclass
class FillReport:
    persons: int = 0
    families: int = 0
    #: Картки, у які дописано (чи буде дописано), і ті, де все вже було.
    updated: int = 0
    already: int = 0
    #: Нові картки джерел дерева, цитати фактів, картки з переліком у тілі, медіа.
    sources: int = 0
    citations: int = 0
    bodies: int = 0
    media: int = 0
    skipped: list[Skipped] = field(default_factory=list)
    #: Факти файлу з джерелами, яких у картці не знайдено, — цитати не дописано.
    unmatched: list[Skipped] = field(default_factory=list)
    unverified_file: bool = False
    written: bool = False

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def fill(ws: Workspace, ged_path: Path, opts: G.Options | None = None, *,
         dry_run: bool = False) -> FillReport:
    """Дописати джерела й медіа карткам, засіяним із `ged_path`."""
    opts = replace(opts or G.Options(), import_sources=True)
    if not ged_path.is_file():
        raise G.GedcomError(f"файлу немає: {ged_path}")
    rep = FillReport(
        unverified_file=not same_as_seeded(ws, ged_path.read_bytes(), opts.source_id))
    tree = G.read_tree(ws.proot, ged_path, opts)
    rep.persons, rep.families = len(tree.persons), len(tree.families)

    foreign: set[str] = set()
    fresh = []
    for s in tree.tree_sources:
        path = ws.canonical / "sources" / f"{s.id}.md"
        if not path.is_file():
            fresh.append((path, s))
            continue
        try:
            ours = read_source(path).type == TREE_SOURCE
        except (ValidationError, yaml.YAMLError, ValueError, OSError):
            ours = False
        if not ours:
            foreign.add(s.id)
            rep.skipped.append(Skipped(s.id, "картка з таким ID уже є, і вона не з дерева — "
                                             "посилань на неї не дописано"))
    rep.sources = len(fresh)

    writes: list[tuple[Path, bytes]] = []
    sure: set[str] = set()

    def take(kind: str, model: type[Any], want: Person | Family) -> None:
        path = ws.canonical / kind / f"{want.id}.md"
        if not path.is_file():
            rep.skipped.append(Skipped(want.id, "картки немає"))
            return
        try:
            card = read_entity(path, model)
        except (ValidationError, yaml.YAMLError, ValueError, OSError) as exc:
            rep.skipped.append(Skipped(want.id, f"картку не прочитано: {type(exc).__name__}"))
            return
        why = (person_differs(want.names, births(want.facts), card) if isinstance(want, Person)
               else family_differs((want.husband, want.wife), card, sure))
        if why:
            rep.skipped.append(Skipped(want.id, why))
            return
        sure.add(want.id)
        adds, lost = _citations(want.facts, card.facts, foreign)
        cites = sum(len(v) for v in adds.values())
        rep.unmatched += [Skipped(want.id, x) for x in lost]
        media = (_media(want.media, card.media)
                 if isinstance(want, Person) and opts.import_media else [])
        if media:
            adds[("media",)] = media
        body = "" if TREE_REFS_HEAD in card.notes else _refs(want.notes, foreign)
        if not adds and not body:
            rep.already += 1
            return
        after = append(path.read_bytes(), adds, body)
        if after is None or not _reads(after, model):
            rep.skipped.append(Skipped(want.id, "поля картки не розібрано — допишіть рукою"))
            return
        writes.append((path, after))
        rep.updated += 1
        rep.citations += cites
        rep.media += len(media)
        rep.bodies += bool(body)

    for p in tree.persons:
        take("persons", Person, p)
    for f in tree.families:
        take("families", Family, f)

    if tree.persons and not sure:
        raise G.GedcomError(
            "жодна картка не звірилась із файлом — канон засіяно не з нього. Візьміть "
            "той самий файл, з якого робили `nysh canon import`")
    if dry_run:
        return rep
    # Джерела — першими: обірваний запис лишає зайву картку, а не цитату в нікуди.
    for path, s in fresh:
        write_entity(path, s)
    for path, blob in writes:
        atomic_write_bytes(path, blob)
    rep.written = True
    return rep


# ── що дописати ──────────────────────────────────────────────────────────────
def _fact_key(f: Fact, *, place: bool) -> tuple[Any, ...]:
    d = f.date
    return (f.type, (d.value, d.qualifier, d.range_end) if d else None, f.value,
            f.place_id if place else None)


def _pairs(want: list[Fact], have: list[Fact]) -> dict[int, int]:
    """Факт файлу → факт картки. Однакові — по черзі, коли їх порівну; місце могли
    виправити, тож решту звіряємо без нього, але лише один до одного."""
    out: dict[int, int] = {}
    for place in (True, False):
        mine: dict[Any, list[int]] = defaultdict(list)
        theirs: dict[Any, list[int]] = defaultdict(list)
        for i, f in enumerate(want):
            if i not in out:
                mine[_fact_key(f, place=place)].append(i)
        used = set(out.values())
        for j, f in enumerate(have):
            if j not in used:
                theirs[_fact_key(f, place=place)].append(j)
        for key, ii in mine.items():
            jj = theirs.get(key, [])
            if len(ii) == len(jj) and (place or len(ii) == 1):
                out.update(zip(ii, jj, strict=True))
    return out


def _citations(want: list[Fact], have: list[Fact], foreign: set[str]
               ) -> tuple[Adds, list[str]]:
    pairs = _pairs(want, have)
    adds: Adds = {}
    lost: list[str] = []
    for i, f in enumerate(want):
        # перша цитата — на сам файл, її засів поклав завжди
        cites = [c for c in f.citations[1:] if c.source_id not in foreign]
        if not cites:
            continue
        if i not in pairs:
            when = f" {f.date.value}" if f.date else ""
            lost.append(f"факт {f.type}{when}{f' «{f.value}»' if f.value else ''}: у картці "
                        f"такого немає або їх кілька, джерел не дописано — {len(cites)}")
            continue
        there = Counter((c.source_id, c.page) for c in have[pairs[i]].citations)
        new = []
        for c in cites:
            if there[(c.source_id, c.page)] > 0:
                there[(c.source_id, c.page)] -= 1
            else:
                new.append(_dump(c))
        if new:
            adds[("facts", pairs[i], "citations")] = new
    return adds, lost


def _media(want: list[MediaRef], have: list[MediaRef]) -> list[dict[str, Any]]:
    ids = {m.external_id for m in have if m.external_id}
    urls = {m.url for m in have if m.url}
    primary = any(m.primary for m in have)
    out = []
    for m in want:
        if m.external_id in ids or (m.url and m.url in urls):
            continue
        # основне фото, обране в каноні, лишається основним
        out.append(_dump(m.model_copy(update={"primary": False}) if primary else m))
    return out


def _refs(notes: str, foreign: set[str]) -> str:
    """Розділ «Джерела з дерева» з тіла, зібраного засівом."""
    at = notes.rfind(TREE_REFS_HEAD)
    if at < 0 or any(f"[[{s}]]" in notes[at:] for s in foreign):
        return ""
    return notes[at:].strip()


def _dump(entity: Any) -> dict[str, Any]:
    full: dict[str, Any] = entity.model_dump(mode="json")
    _omit_new_defaults(entity, full)
    return full


def _reads(blob: bytes, model: type[Any]) -> bool:
    post = frontmatter.loads(blob.decode("utf-8"))
    try:
        model.model_validate({**post.metadata, "notes": post.content.strip()})
    except ValidationError:
        return False
    return True


# ── запис: лише нові рядки ───────────────────────────────────────────────────
def _get(node: Any, key: Any) -> Any | None:
    if isinstance(key, int):
        ok = isinstance(node, yaml.SequenceNode) and key < len(node.value)
        return node.value[key] if ok else None
    if not isinstance(node, yaml.MappingNode):
        return None
    return next((v for k, v in node.value if k.value == key), None)


def _end(node: Any) -> int:
    """Де справді кінчається вузол: у блокового `end_mark` стоїть на наступному ключі,
    уже за порожніми рядками й коментарями."""
    while not isinstance(node, yaml.ScalarNode) and not node.flow_style and node.value:
        last = node.value[-1]
        node = last[1] if isinstance(last, tuple) else last
    return int(node.end_mark.index)


def append(blob: bytes, adds: Adds, body: str = "") -> bytes | None:
    """Дописати елементи в переліки шапки й розділ у кінець тіла, не торкаючись решти.

    🔴 Не `write_entity` — з тієї самої причини, що й `gedcom_ids.add_aliases`. `None` —
    поле записане так, що дописати точково не вдалось."""
    text = blob.decode("utf-8")
    if (bounds := front_bounds(text)) is None:
        return None
    nl = "\r\n" if "\r\n" in text else "\n"
    start, end = bounds
    head = text[start:end]
    root = yaml.compose(head)
    want = yaml.safe_load(head)
    edits: list[tuple[int, int, str]] = []
    for path, items in adds.items():
        node: Any = root
        for key in path:
            node = _get(node, key)
            if node is None:
                break
        empty = node is None or (isinstance(node, yaml.ScalarNode)
                                 and node.tag == "tag:yaml.org,2002:null") \
            or (isinstance(node, yaml.SequenceNode) and not node.value)
        if empty:
            if len(path) != 1:
                return None
            rows = _rows(items, "", nl)
            if node is None:
                edits.append((len(head), len(head), f"{path[0]}:{nl}{rows}"))
            else:
                a, b = node.start_mark.index, node.end_mark.index
                at = head.index("\n", b) + 1
                edits.append((at, at, rows))
                edits.append((len(head[:a].rstrip(" ")), b, ""))
        elif isinstance(node, yaml.SequenceNode) and not node.flow_style:
            first = node.value[0].start_mark.index
            line = head.rfind("\n", 0, first) + 1
            indent = head[line:first].split("-", 1)[0]
            at = head.index("\n", max(_end(node) - 1, 0)) + 1
            if indent.strip():
                return None
            edits.append((at, at, _rows(items, indent, nl)))
        else:
            return None
        holder = want
        for key in path[:-1]:
            holder = holder[key]
        holder[path[-1]] = [*(holder.get(path[-1]) or []), *deepcopy(items)]
    out = head
    for a, b, new in sorted(edits, reverse=True):
        out = out[:a] + new + out[b:]
    try:
        if yaml.safe_load(out) != want:
            return None
    except yaml.YAMLError:
        return None
    tail = text[end:]
    if body:
        tail = tail.rstrip("\r\n") + nl + nl + body.replace("\n", nl) + nl
    return (text[:start] + out + tail).encode("utf-8")


def _rows(items: list[dict[str, Any]], indent: str, nl: str) -> str:
    dumped = yaml.safe_dump(items, allow_unicode=True, sort_keys=False, default_flow_style=False)
    return "".join(f"{indent}{row}{nl}" if row else nl for row in dumped.split("\n")[:-1])
