"""Локальне перенесення карток. За замовчуванням лише попередній перегляд."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from copy import deepcopy
from graphlib import TopologicalSorter
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from pydantic import BaseModel

from nyshporka.canon.check import check
from nyshporka.canon.ids import new_id
from nyshporka.models import Family, Hypothesis, Person, Source
from nyshporka.storage.files import read_entity, write_entity

Row = dict[str, Any]
MODELS: dict[str, type[BaseModel]] = {
    "persons": Person,
    "families": Family,
    "sources": Source,
    "hypotheses": Hypothesis,
}
PREFIX = {"persons": "I", "families": "F", "hypotheses": "H"}
LINKS = {
    "parent_family",
    "hypothetical_parent_family",
    "husband",
    "wife",
    "hypothetical_husband",
    "hypothetical_wife",
}
MANY = {
    "spouse_families",
    "hypothetical_spouse_families",
    "children",
    "hypothetical_children",
    "about",
}


def _hash(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def _address(fact: Row) -> Any:
    # Зміна дати доступу або підпису не створює нового доказу.
    child = fact["note"] if fact["note"].startswith("Дитина · ") else ""
    return fact["type"], child, tuple((c["source_id"], c["page"]) for c in fact["citations"])


def _cite_key(c: Row) -> str:
    return "cite:" + _hash([c["source_id"], c["page"]])


def _cite_hash(c: Row) -> str:
    return _hash([c["quote"], c["note"]])


def _refresh(old: Row, new: Row, previous: dict[str, str], unchanged: bool) -> None:
    # Адреса лишається сталою, дослідник може змінювати обидві межі.
    base = previous.get(_cite_key(new))
    if _cite_hash(old) == _cite_hash(new) or base == _cite_hash(new):
        return
    if base != _cite_hash(old) and not (base is None and unchanged):
        raise ValueError(f"Цитата {new['page']} змінена локально. Потрібна звірка.")
    old.update(quote=new["quote"], note=new["note"])


def _facts(local: list[Row], incoming: list[Row], previous: dict[str, str]) -> list[Row]:
    unchanged = previous.get("facts") == _hash(local)
    by_addr = {_address(f): f for f in local if f["citations"]}
    result = list(local)
    for fact in incoming:
        existing = by_addr.get(_address(fact))
        if not existing:
            result.append(fact)
            continue
        if fact["date"] and existing["date"] != fact["date"]:
            raise ValueError(
                f"Звірте дату за джерелом {_address(fact)}: {existing['date']} / {fact['date']}"
            )
        for a, b in zip(existing["citations"], fact["citations"], strict=True):
            _refresh(a, b, previous, unchanged)
    return result


def _merge(
    local: Row, web: Row, previous: dict[str, str], key: str, take: set[str], keep: set[str]
) -> Row:
    result = local.copy()
    for field, value in web.items():
        old = local[field]
        if field == "facts":
            result[field] = _facts(old, value, previous)
            continue
        if field == "citations":
            citations = {(v["source_id"], v["page"]): v for v in old}
            unchanged = previous.get("citations") == _hash(old)
            for ci in value:
                _refresh(
                    citations.setdefault((ci["source_id"], ci["page"]), ci), ci, previous, unchanged
                )
            result[field] = list(citations.values())
            continue
        if old == value or previous.get(field) == _hash(value):
            continue
        name = f"{key}.{field}"
        if name in keep:
            continue
        if field in MANY:
            # Неповна добірка не вилучає інших локальних зв'язків.
            result[field] = list(dict.fromkeys(old + value))
            continue
        if field in LINKS and old is not None and name not in take:
            if value is None:
                continue
            raise ValueError(f"Перевірте зміну родини {name}: {old} → {value}")
        if not previous and not value:
            continue
        if previous.get(field) == _hash(old) or name in take or (not previous and not old):
            result[field] = value
        else:
            raise ValueError(f"Конфлікт {name}. Локально {old!r}, у добірці {value!r}")
    # Підтвердження замінює лише відповідну гіпотетичну ланку.
    for field in ("parent_family", "husband", "wife", "children", "spouse_families"):
        pending = "hypothetical_" + field
        if pending not in result or not web[field]:
            continue
        if field in MANY:
            result[pending] = [k for k in result[pending] if k not in result[field]]
        elif result[pending] == result[field]:
            result[pending] = None
        elif result[pending]:
            raise ValueError(f"Перевірте родину {key}.{field}")
    return result


def _prepare(
    data: Row, stage: Path, state: Row, bindings: dict[str, str], take: set[str], keep: set[str]
) -> list[Path]:
    root = stage / "data" / "canonical"
    mapping = state.setdefault("ids", {})
    snapshots = state.setdefault("fields", {})
    entries = []
    if set(data) != set(MODELS):
        raise ValueError("Невідомі розділи добірки")
    for group, model in MODELS.items():
        folder = root / group
        folder.mkdir(exist_ok=True, parents=True)
        for key, raw in data[group].items():
            if raw["id"] != key:
                raise ValueError("Ключ картки не відповідає даним")
            if group == "sources":
                if (
                    not re.fullmatch(r"S_NYSH_[0-9]+_[0-9a-f]{64}", key)
                    or raw.get("raw_path")
                    or not (raw.get("authority") or "").strip()
                    or not (raw.get("notes") or "").strip()
                ):
                    raise ValueError("Хибний ключ джерела")
                target = key
            else:
                prefix = PREFIX[group]
                if not re.fullmatch(prefix + r"[0-9]+", key):
                    raise ValueError("Хибний ключ картки")
                target = mapping.get(key)
                if target is None:
                    target = bindings.get(key) or new_id(
                        root,
                        "person"
                        if group == "persons"
                        else "family"
                        if group == "families"
                        else "hypothesis",
                    )
                    if target in mapping.values():
                        raise ValueError("Дві картки посилаються на одну людину")
                if not re.fullmatch(prefix + r"[0-9]+", target):
                    raise ValueError("Хибний локальний ключ")
            path = folder / f"{target}.md"
            if key in bindings and (target != bindings[key] or not path.is_file()):
                raise ValueError(f"Перевірте відповідність {key}")
            if key in mapping and not path.exists():
                raise ValueError(f"Локальну картку {target} видалено")
            mapping[key] = target
            existing = path.exists()
            if not existing:
                path.touch(exist_ok=False)  # резервуємо ID лише у тимчасовій копії
            entries.append(
                (key, path, model, existing, model.model_validate(raw).model_dump(mode="json"))
            )
    changes = []
    for key, path, model, existing, web in entries:
        web["id"] = mapping[key]
        for field in LINKS.intersection(web):
            if web[field]:
                web[field] = mapping[web[field]]
        for field in MANY.intersection(web):
            web[field] = [mapping[k] for k in web[field]]
        if model is Family:
            for fact in web["facts"]:
                if fact["note"].startswith("Дитина · "):
                    child = fact["note"].removeprefix("Дитина · ")
                    if child not in data["families"][key]["children"]:
                        raise ValueError("Перевірте посилання на дитину")
                    fact["note"] = "Дитина · " + mapping[child]
        if web.get("child_relations"):
            web["child_relations"] = {mapping[k]: v for k, v in web["child_relations"].items()}
        value = web
        if existing:
            local = read_entity(path, model).model_dump(mode="json")
            if key not in snapshots and key not in bindings and model is not Source:
                raise ValueError("Зайнятий локальний ключ")
            value = _merge(deepcopy(local), web, snapshots.get(key, {}), key, take, keep)
        snap = snapshots.setdefault(key, {})
        snap.update({field: _hash(v) for field, v in web.items()})
        for item in [web, *web.get("facts", [])]:
            for ci in item.get("citations", []):
                snap[_cite_key(ci)] = _cite_hash(ci)
        if not existing or value != local:
            entity = model.model_validate(value)
            write_entity(path, entity)
            if read_entity(path, model) != entity:
                raise ValueError(f"Не вдалося точно відтворити {key}")
            changes.append(path.relative_to(root))
    return changes


def _pereviryty_dokazy(packet: Row) -> None:
    data = packet["canonical"]
    refs = {}
    for ref in packet["evidence"]:
        sid = f"S_NYSH_{ref['vnesok']}_{ref['versiia']}"
        src = data["sources"][sid]
        if (
            sid != ref["source_id"]
            or src["authority"] != ref["author"]
            or src["notes"] != ref["license"]
        ):
            raise ValueError("Підпис або ліцензія доказу не відповідає джерелу")
        note = f"{ref['author']} · {ref['license']}"
        size = 1
        if "start" in ref or "end" in ref:
            lo, hi = ref["start"], ref["end"]
            if not 1 <= lo <= ref["riadok"] <= hi:
                raise ValueError("Хибні межі доказу")
            note += f" · {lo}–{hi}"
            size = hi - lo + 1
        refs[sid, f"{ref['fail']}:{ref['riadok']}", note] = size
    for group in ("persons", "families", "hypotheses"):
        for entity in data[group].values():
            for item in [entity, *entity.get("facts", [])]:
                for c in item.get("citations", []):
                    if refs.get((c["source_id"], c["page"], c["note"])) != len(
                        (c["quote"] or "").split("\n")
                    ):
                        raise ValueError("Цитата без адреси й атрибуції")


def _pereviryty_predkiv(root: Path) -> None:
    graph: TopologicalSorter[str] = TopologicalSorter()
    for path in (root / "families").glob("*.md"):
        f = read_entity(path, Family)
        parents = [p for p in (f.husband, f.wife, f.hypothetical_husband, f.hypothetical_wife) if p]
        if len(set(parents)) != len(parents):
            raise ValueError(f"Повтор людини в родині {f.id}")
        for child in [*f.children, *f.hypothetical_children]:
            graph.add(child, *parents)
    graph.prepare()  # CycleError до першого запису в робочий проєкт


def perenesty(
    packet: Row,
    project: Path,
    *,
    apply: bool = False,
    bindings: dict[str, str] | None = None,
    take: set[str] | None = None,
    keep: set[str] | None = None,
) -> list[str]:
    """Підготовка на копії. Під час повтору локальний ключ не залежить від імені."""
    if packet.get("schema") != "nyshporka.research/1" or not re.fullmatch(
        "[a-f0-9]{32}", packet["workspace"]
    ):
        raise ValueError("Невідомий формат добірки")
    _pereviryty_dokazy(packet)
    root = project / "data" / "canonical"
    if not root.is_dir() or root.is_symlink():
        raise ValueError("Вкажіть проєкт із текою data/canonical")
    ref = root / (".online-" + packet["workspace"] + ".json")
    if any(p.is_symlink() for p in root.rglob("*")):
        raise ValueError("У каноні є символічні посилання")
    if (take or set()) & (keep or set()) or not (bindings or {}).keys() <= packet["canonical"][
        "persons"
    ].keys():
        raise ValueError("Перевірте відповідності й рішення щодо конфліктів")
    with TemporaryDirectory(dir=root.parent) as tmp:
        stage = Path(tmp)
        copy = stage / "data" / "canonical"
        shutil.copytree(root, copy)
        statefile = copy / ref.name
        state = json.loads(statefile.read_text(encoding="utf8")) if statefile.exists() else {}
        original = {
            p.relative_to(copy): hashlib.sha256(p.read_bytes()).digest()
            for p in copy.rglob("*")
            if p.is_file()
        }
        changes = _prepare(
            packet["canonical"], stage, state, bindings or {}, take or set(), keep or set()
        )
        _pereviryty_predkiv(copy)
        report = check(stage)
        errors = [i.text for i in report.issues if i.severity == "ERROR" or i.code == "one_sided"]
        if errors:
            raise ValueError("Неузгоджені картки: " + " | ".join(errors[:5]))
        statefile.write_text(json.dumps(state, sort_keys=True), encoding="utf8")
        if apply and (changes or not ref.exists() or ref.read_bytes() != statefile.read_bytes()):
            # Резервна копія лише змінюваних файлів. Відкат також охоплює карту ключів.
            written = []
            try:
                for rel in [*changes, Path(ref.name)]:
                    dest = root / rel
                    dest.parent.mkdir(exist_ok=True)
                    before = dest.read_bytes() if dest.exists() else None
                    if original.get(rel) != (
                        hashlib.sha256(before).digest() if before is not None else None
                    ):
                        raise ValueError(f"Файл {rel} змінився під час перенесення")
                    (copy / rel).replace(dest)
                    written.append((dest, before))
            except BaseException:
                for dest, before in reversed(written):
                    if before is None:
                        dest.unlink()
                    else:
                        dest.write_bytes(before)
                raise
        return [str(x) for x in changes]
