"""Дописати ID записів дерева в канон, уже засіяний із того самого GEDCOM (#44).

Засів до 0.49.14 зберігав лише `RIN`, а повторного імпорту в непорожній канон немає,
тож зіставити картки з новішим експортом дерева було нічим. Тут дописуються самі
`aliases`; решта картки — разом із ручними правками, порядком ключів і
коментарями — лишається байт у байт.

🔴 Зв'язок «картка ↔ запис» — порядок записів у файлі, бо саме за ним імпорт видав
ID. Новіший експорт того самого дерева має інший порядок, і ID лягли б на чужих
людей. Тому файл звіряється з копією, яку засів поклав у простір, а кожна пара —
ще й за іменем і датою народження (родина — за подружжям).
"""
from __future__ import annotations

import hashlib
import io
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from datetime import date
from functools import partial
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from nyshporka.canon import gedcom as G
from nyshporka.core.workspace import Workspace
from nyshporka.ids import family_id, person_id
from nyshporka.models import Family, Person
from nyshporka.models.citation import Citation
from nyshporka.storage.files import _FM_FENCE, read_entity, read_source
from nyshporka.utils.atomic import atomic_write_bytes


@dataclass
class Skipped:
    """Картка, якої не зачеплено, і чому."""

    id: str
    why: str


@dataclass
class BackfillReport:
    alias_prefix: str = ""
    persons: int = 0
    families: int = 0
    #: Картки, у які дописано (чи буде дописано), і ті, де всі ID вже були.
    updated: int = 0
    already: int = 0
    #: Скільки ID якого виду дописано.
    source_ids: Counter[str] = field(default_factory=Counter)
    skipped: list[Skipped] = field(default_factory=list)
    #: Копії файлу засіву в просторі немає — звірено лише самі картки.
    unverified_file: bool = False
    written: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {"alias_prefix": self.alias_prefix, "persons": self.persons,
                "families": self.families, "updated": self.updated,
                "already": self.already, "source_ids": dict(sorted(self.source_ids.items())),
                "skipped": [asdict(s) for s in self.skipped],
                "unverified_file": self.unverified_file, "written": self.written}


def backfill(ws: Workspace, ged_path: Path, opts: G.Options | None = None, *,
             dry_run: bool = False) -> BackfillReport:
    """Дописати `aliases` карткам, засіяним із `ged_path`. Нічого іншого не міняє."""
    try:
        from ged4py.parser import GedcomReader
    except ImportError as exc:
        raise G.GedcomError("потрібен ged4py: pip install nyshporka[gedcom]") from exc

    opts = replace(opts or G.Options(), save_source_id=True, import_media=False,
                   import_sources=False)
    if not ged_path.is_file():
        raise G.GedcomError(f"файлу немає: {ged_path}")
    raw = ged_path.read_bytes()
    rep = BackfillReport(unverified_file=not same_as_seeded(ws, raw, opts.source_id))

    data, _fixes = G.fix_orphan_continuations(raw)
    try:
        with GedcomReader(io.BytesIO(data), encoding=G._gedcom7_encoding(data)) as g:
            indi, fams = list(g.records0("INDI")), list(g.records0("FAM"))
            program = G._head_program(g.header)
            if not opts.alias_prefix:
                opts = replace(opts, alias_prefix=G.program_prefix(program))
            pkeys = [G._key(r, i) for i, r in enumerate(indi)]
            fkeys = [G._key(r, i) for i, r in enumerate(fams)]
            ctx = G._Ctx(
                person_map={k: person_id(i + 1) for i, k in enumerate(pkeys)},
                family_map={k: family_id(i + 1) for i, k in enumerate(fkeys)},
                places=G._collect_places([*indi, *fams], Counter()),
                citation=Citation(source_id=opts.source_id, confidence="indirect",
                                  accessed=date.today()),
                opts=opts, ged_name=ged_path.name)
            persons = [(ctx.person_map[k], G._names(r), births(G._record_facts(r, ctx)[0]),
                        G._record_ids(r, k, opts)) for r, k in zip(indi, pkeys, strict=True)]
            families = [(ctx.family_map[k], _spouses(r, ctx), G._record_ids(r, k, opts))
                        for r, k in zip(fams, fkeys, strict=True)]
    except Exception as exc:
        raise G.GedcomError(f"GEDCOM не читається: {type(exc).__name__}: {exc}") from exc
    rep.alias_prefix = opts.alias_prefix or ""
    rep.persons, rep.families = len(persons), len(families)

    writes: list[tuple[Path, bytes]] = []
    sure: set[str] = set()

    def take(kind: str, model: type[Any], cid: str, ids: list[tuple[str, str]],
             differs: Callable[[Any], str]) -> None:
        path = ws.canonical / kind / f"{cid}.md"
        if not path.is_file():
            rep.skipped.append(Skipped(cid, "картки немає"))
            return
        try:
            card = read_entity(path, model)
        except (ValidationError, yaml.YAMLError, ValueError, OSError) as exc:
            rep.skipped.append(Skipped(cid, f"картку не прочитано: {type(exc).__name__}"))
            return
        if why := differs(card):
            rep.skipped.append(Skipped(cid, why))
            return
        sure.add(cid)
        # `RIN` засів без прапорця вже поклав як `GED:<RIN>` — вдруге його не треба.
        fresh = [(k, a) for k, a in ids if a not in card.aliases
                 and not (k == "RIN" and _old_rin(a, opts.alias_prefix or "") & set(card.aliases))]
        if not fresh:
            rep.already += 1
            return
        before = path.read_bytes()
        after = add_aliases(before, [a for _, a in fresh])
        if after is None:
            rep.skipped.append(Skipped(cid, "поля aliases не розібрано — допишіть рукою"))
            return
        writes.append((path, after))
        rep.updated += 1
        rep.source_ids.update(k for k, _ in fresh)

    for cid, names, born, ids in persons:
        take("persons", Person, cid, ids, partial(person_differs, names, born))
    for cid, spouses, ids in families:
        take("families", Family, cid, ids, partial(family_differs, spouses, sure=sure))

    if persons and not sure:
        raise G.GedcomError(
            "жодна картка не звірилась із файлом — канон засіяно не з нього. Візьміть "
            "той самий файл, з якого робили `nysh canon import`")
    if dry_run:
        return rep
    for path, blob in writes:
        atomic_write_bytes(path, blob)
    rep.written = True
    return rep


def same_as_seeded(ws: Workspace, raw: bytes, source_id: str) -> bool:
    """Чи файл — той, з якого засіяно. Копії в просторі немає — `False`; інший файл — відмова."""
    card = ws.canonical / "sources" / f"{source_id}.md"
    if not card.is_file():
        raise G.GedcomError(
            f"картки джерела {source_id} немає — канон засіяно не імпортом GEDCOM або з "
            f"іншим --source-id")
    try:
        rel = read_source(card).raw_path
    except (ValidationError, yaml.YAMLError, ValueError) as exc:
        raise G.GedcomError(f"картку джерела {source_id} не прочитано: {exc}") from exc
    kept = ws.proot / rel if rel else None
    if kept is None or not kept.is_file():
        return False
    if hashlib.sha256(kept.read_bytes()).digest() != hashlib.sha256(raw).digest():
        raise G.GedcomError(
            f"це не той файл, з якого засіяно канон: порядок записів у новішому експорті "
            f"інший, і ID лягли б на чужих людей. Засіяно з {rel} — подайте його")
    return True


def person_differs(names: list[Any], born: list[str], card: Person) -> str:
    """Чим особа з файлу різниться від картки; порожньо — та сама."""
    mine = {_flat(n.form) for n in card.names}
    want = next(n for n in names if n.primary).form
    if _flat(want) not in mine:
        return f"ім'я у файлі «{want}», у картці його немає"
    have = births(card.facts)
    if born and not set(born) & set(have):
        return (f"дата народження у файлі {', '.join(born)}, "
                f"у картці {', '.join(have) or 'немає'}")
    return ""


def family_differs(spouses: tuple[str | None, str | None], card: Family,
                   sure: set[str]) -> str:
    """Те саме для родини; `sure` — уже звірені картки осіб."""
    if (card.husband, card.wife) != spouses:
        return "подружжя в картці інше, ніж у файлі"
    if not any(spouses):
        return "у родині немає подружжя — звірити нічим"
    if unsure := [s for s in spouses if s and s not in sure]:
        return f"картку подружжя не звірено: {', '.join(unsure)}"
    return ""


def births(facts: list[Any]) -> list[str]:
    return [f.date.value for f in facts if f.type == "birth" and f.date]


def _spouses(record: Any, ctx: G._Ctx) -> tuple[str | None, str | None]:
    return (G._ref(G._sub(record, "HUSB"), ctx.person_map, ctx),
            G._ref(G._sub(record, "WIFE"), ctx.person_map, ctx))


def _flat(text: str) -> str:
    return " ".join(text.split()).casefold()


def _old_rin(alias: str, prefix: str) -> set[str]:
    return {f"GED:{alias}", f"GED:{alias.removeprefix(f'{prefix}:')}"}


def front_bounds(text: str) -> tuple[int, int] | None:
    """Де в тексті картки стоїть YAML-шапка: від першого поля до закривного `---`."""
    fences = list(_FM_FENCE.finditer(text.replace("\r\n", " \n")))
    if len(fences) < 2 or fences[0].start() != 0:
        return None
    return text.index("\n") + 1, fences[1].start()


def add_aliases(blob: bytes, new: list[str]) -> bytes | None:
    """Дописати рядки в `aliases` картки, не торкаючись решти байтів.

    🔴 Не `write_entity`: він пересобирає всю картку — інший порядок ключів,
    зниклі коментарі, — і в історії кожна з тисяч карток виглядала б
    переписаною. `None` — поле записане так, що дописати точково не вдалось.
    """
    text = blob.decode("utf-8")
    if (bounds := front_bounds(text)) is None:
        return None
    nl = "\r\n" if "\r\n" in text else "\n"
    start, end = bounds
    head = text[start:end]
    node = yaml.compose(head)
    if not isinstance(node, yaml.MappingNode):
        return None
    items = [yaml.safe_dump([a], allow_unicode=True, width=10**9).rstrip("\n") for a in new]
    value = next((v for k, v in node.value if k.value == "aliases"), None)
    if value is None:
        out = head + f"aliases:{nl}" + "".join(f"{i}{nl}" for i in items)
    elif isinstance(value, yaml.SequenceNode) and value.value and not value.flow_style:
        last = value.value[-1]
        line = head.rfind("\n", 0, last.start_mark.index) + 1
        indent = head[line:last.start_mark.index].split("-", 1)[0]
        at = head.index("\n", last.end_mark.index - 1) + 1
        out = head[:at] + "".join(f"{indent}{i}{nl}" for i in items) + head[at:]
    elif isinstance(value, yaml.SequenceNode) and value.value:
        inside = ", ".join(i.removeprefix("- ") for i in items)
        at = value.value[-1].end_mark.index
        out = head[:at] + ", " + inside + head[at:]
    elif isinstance(value, yaml.SequenceNode) or value.tag == "tag:yaml.org,2002:null":
        a, b = value.start_mark.index, value.end_mark.index
        at = head.index("\n", b) + 1
        out = (head[:a].rstrip(" ") + head[b:at] + "".join(f"{i}{nl}" for i in items)
               + head[at:])
    else:
        return None
    was, now = yaml.safe_load(head), yaml.safe_load(out)
    if now.get("aliases") != [*(was.get("aliases") or []), *new] or \
            {k: v for k, v in now.items() if k != "aliases"} != \
            {k: v for k, v in was.items() if k != "aliases"}:
        return None
    return (text[:start] + out + text[end:]).encode("utf-8")
