"""Перейменувати прогін: тека, голоси, ручна прив'язка, текстовий стор.

Прогони розрізняються лише іменем теки в `reports/htr`. Коли два різні прогони
претендують на одне голе ім'я (`op1-spr-5` справи ДАТО 318-1-5 і такий самий
пакет ДАЗпО 246-1-5 з пулу), людині доводилось переносити теку руками й
перебирати весь стор пошуку (відгук №26, 24.11.2026). Тут це одна команда.

Голоси `<прогін>-<мітка>` їдуть разом, але лише ті, чия мета про ту саму
справу: префікс `op1-spr-5-` може мати й прогін зовсім іншої справи.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from nyshporka.utils.atomic import write_json


class RenameError(ValueError):
    """Перейменування неможливе: ім'я негодяще, зайняте або прогону немає."""


def _ok_name(name: str) -> bool:
    return bool(name) and "/" not in name and "\\" not in name \
        and not name.startswith(".") and name.strip() == name and name not in (".", "..")


def _same_case(a: Path, b: Path) -> bool:
    """Чи два прогони про ту саму справу: ключ у меті сумісний або тека кадрів та сама."""
    from nyshporka.cloud.verify import read_meta
    from nyshporka.core.casekey import compatible
    from nyshporka.htr.runname import _canon, _norm

    ma, mb = read_meta(a), read_meta(b)
    ka, kb = _canon(str(ma.get("case_key") or "")), _canon(str(mb.get("case_key") or ""))
    if ka and kb:
        return compatible(ka, kb)
    da, db = str(ma.get("case_dir") or ""), str(mb.get("case_dir") or "")
    return bool(da and db and _norm(da) == _norm(db))


def plan(old: str, new: str, *, root: Path | None = None) -> list[tuple[str, str]]:
    """Пари (старе → нове) для теки й її голосів. Відмова — `RenameError`."""
    if root is None:
        from nyshporka.core.workspace import workspace

        root = workspace().htr_reports
    if not _ok_name(old) or not _ok_name(new):
        raise RenameError(f"ім'я прогону негодяще: {old!r} → {new!r}")
    if old.casefold() == new.casefold():
        raise RenameError("нове ім'я те саме, що й старе")
    src = root / old
    if not src.is_dir():
        raise RenameError(f"прогону {old} немає в {root}")
    pairs = [(old, new)]
    head = old + "-"
    with os.scandir(root) as it:
        for e in it:
            if e.is_dir() and e.name.startswith(head) and _same_case(src, root / e.name):
                pairs.append((e.name, new + e.name[len(old):]))
    busy = [b for _, b in pairs if (root / b).exists()]
    if busy:
        raise RenameError(f"ім'я вже зайняте: {', '.join(busy)}")
    return pairs


def _move_binds(pairs: list[tuple[str, str]]) -> list[str]:
    """Ручні прив'язки `overrides.json` — під нові імена. → перенесені імена."""
    from nyshporka.cases import resolve as R

    data = dict(R.load_overrides())
    runs = dict(data.get("runs") or {})
    moved = [a for a, _ in pairs if a in runs]
    if not moved:
        return []
    for a, b in pairs:
        if a in runs:
            runs[b] = runs.pop(a)
    data["runs"] = runs
    write_json(R.overrides_path(), data, indent=1)
    R.load_overrides.cache_clear()
    R._run_overrides.cache_clear()
    return moved


def rename(old: str, new: str, *, dry_run: bool = False,
           reindex: bool = True) -> dict[str, Any]:
    """Перейменувати прогін і його голоси. Повертає, що зроблено."""
    from nyshporka.core.workspace import workspace
    from nyshporka.share.accept import _rename_dir

    root = workspace().htr_reports
    pairs = plan(old, new, root=root)
    out: dict[str, Any] = {"pairs": [{"from": a, "to": b} for a, b in pairs],
                           "dry_run": dry_run, "binds": [], "indexed": [], "in_store": 0}
    if dry_run:
        return out
    done: list[tuple[str, str]] = []
    try:
        for a, b in pairs:
            _rename_dir(root / a, root / b)
            done.append((a, b))
    except OSError:
        # Половина перейменованих — гірше за жодного: повертаємо як було.
        for a, b in reversed(done):
            _rename_dir(root / b, root / a)
        raise
    out["binds"] = _move_binds(pairs)
    # Власники кадрів рахують прогони за іменами: нова епоха (`cases.owners`).
    from nyshporka.cases import owners as OW

    OW.touch("htr rename", folders=[])
    from nyshporka.search import store as ST

    if reindex and ST.exists():
        out["in_store"] = ST.rename_runs(pairs)
        # Свіже проскакує миттю; змінене за цей час — доганяється.
        out["indexed"] = list(ST.ensure_all([b for _, b in pairs], optimize=False))
    return out
