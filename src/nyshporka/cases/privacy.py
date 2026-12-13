"""🔒 Приватна справа — позначка `private` у паспорті (`_source.json`).

Приватне означає «нікуди з машини», а не «не видно з інших проєктів»: між
своїми проєктами справа шукається як будь-яка інша. І це фільтр, а не замок —
рішення дослідника 19.10.2026: автоматика (автовіддача, відкритий сайт)
приватну справу пропускає, а ручна дія, що шле вміст у мережу, відмовляє, доки
автор не скаже явно (`--private-ok`).

Хмарне читання позначка не чіпає: кадри на орендованій карті не публікуються,
бокс знищується після прогону.

🔴 Перевірки читають паспорт наживо, а не колонку реєстру: реєстр старіє, і
справа, позначена хвилину тому, проскочила б у Супрягу за вчорашнім зрізом.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from nyshporka.utils.atomic import CorruptFileError

#: Поле паспорта. Справжнє лише значення `true`: інше — не приватна.
FIELD = "private"

#: Прапорець, яким автор віддає приватну справу свідомо.
OVERRIDE = "--private-ok"


def project_default() -> bool:
    """Чи позначає проєкт свої нові справи приватними (`[project] private_default`)."""
    from nyshporka.core import workspace as W

    ws = W.workspace()
    if ws.project is None:
        return False
    tab = W.read_project_table(ws.root) or {}
    return bool(tab.get("private_default"))


def _dirs_of(key: str) -> list[Path]:
    """Усі теки справи: з бібліотеки (і зайві), і теку паспорта без кадрів."""
    from nyshporka.core.workspace import workspace
    from nyshporka.library import library_lookup
    from nyshporka.share import align

    out: list[Path] = []
    root = workspace().hub
    try:
        rows: tuple[dict[str, Any], ...] = library_lookup().entries
    except Exception:
        rows = ()
    for row in align._rows_of(rows, key):
        for rel in [row.get("path"), *(row.get("extra_paths") or [])]:
            if rel:
                p = Path(rel)
                out.append(p if p.is_absolute() else root / p)
    home = align.case_home_for(key)
    if home is not None:
        out.append(home)
    return out


def passport_of(case_dir: Path) -> Path | None:
    """Паспорт теки, якщо вона позначена приватною; інакше `None`.

    Читається так само, як `register.read_sidecar`: перший сайдкар-об'єкт теки.

    🔒 Побитий сайдкар — теж приватна (повертається він сам): позначки не
    прочитати, а помилка в бік «не приватна» відпустила б справу в Супрягу.
    Доти терплячий читач давав `{}`, і приватна справа з однією зайвою комою
    в паспорті йшла як відкрита (рецензія 13.12.2026, B1)."""
    from nyshporka.cases.register import SIDECAR

    d = Path(case_dir)
    home = d.parent if d.name == "pages" else d
    for f in _sidecars(d):
        try:
            raw = f.read_text(encoding="utf-8")
            if not raw.strip():   # порожній паспорт = паспорта немає (як `read_json`)
                continue
            data = json.loads(raw)
        except (OSError, ValueError):
            return f
        if isinstance(data, dict):
            return home / SIDECAR if data.get(FIELD) is True else None
    return None


def _sidecars(d: Path) -> list[Path]:
    from nyshporka.cases.register import SIDECAR

    dirs = [d, d.parent] if d.name == "pages" else [d]
    return [f for x in dirs for f in (x / SIDECAR, x / "meta.json") if f.is_file()]


def unreadable_passport(case_dir: Path) -> CorruptFileError | None:
    """Перший побитий сайдкар теки (паспорт чи паспорт завантажувача) — або `None`."""
    from nyshporka.utils.atomic import CorruptFileError, read_json_object

    for f in _sidecars(Path(case_dir)):
        try:
            read_json_object(f)
        except CorruptFileError as exc:
            return exc
    return None


def is_private(key: str) -> Path | None:
    """Паспорт, що позначає справу приватною, — або `None`.

    Справа буває кількома теками: приватна, якщо позначена хоч одна.
    """
    key = (key or "").strip()
    if not key:
        return None
    for d in _dirs_of(key):
        got = passport_of(d)
        if got is not None:
            return got
    return None


def refusal(key: str, passport: Path, what: str) -> str:
    """Одне повідомлення на всі ручні дії: що зупинено, чим віддати, як зняти."""
    bad = unreadable_passport(passport.parent)
    if bad is not None and os.path.normcase(str(bad.path)) == os.path.normcase(str(passport)):
        return (f"паспорт справи {key} ({bad.path}) не читається ({bad.why}), тож позначку "
                f"private не перевірити — {what} не робиться. Полагодьте файл руками (або "
                f"поверніть з копії); не видаляйте й не відсувайте його: без паспорта "
                f"справа піде як відкрита")
    return (f"справа {key} позначена private у паспорті ({passport}) — {what} не "
            f"робиться без явного рішення. Віддати рішенням автора: {OVERRIDE}; "
            f"зняти позначку: nysh case <тека справи> --public")
