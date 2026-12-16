#!/usr/bin/env python
"""Стелі залежностей: чи не вийшла на PyPI версія, вища за стелю в `pyproject.toml`.

Стеля (`tokenizers>=0.23,<2`) береже людей від чужого мажорного релізу, що міняє API:
15.12.2026 `tokenizers` 1.0 прибрав `enable_truncation`, і `nysh share filtr` падав у
кожного, хто ставив extra `filtr` після цього, — без жодного нашого коміту.

Але за стелею прогін «Свіжі залежності» нової версії вже не бачить. Цей скрипт — другий
бік стелі: щодня питає PyPI, і коли за стелею з'являється реліз, завдання червоніє з
назвою пакета. Тоді — поставити нову версію, прогнати пак і підняти стелю (або спершу
виправити код).

    python tools/steli.py        # код 1, якщо якась стеля вже позаду

Лише stdlib: без середовища пакета.
"""
from __future__ import annotations

import json
import re
import sys
import tomllib
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
_REQ = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*([^;]*)")
_VER = re.compile(r"\d+(?:\.\d+)*")


def steli(pyproject: dict[str, Any]) -> dict[str, str]:
    """{пакет: стеля} — з `dependencies` і всіх extras; лише строге `<`."""
    proj = pyproject.get("project", {})
    reqs = list(proj.get("dependencies", []))
    for group in proj.get("optional-dependencies", {}).values():
        reqs += group
    out: dict[str, str] = {}
    for req in reqs:
        m = _REQ.match(req)
        if not m:
            continue
        name = m.group(1).lower().replace("_", "-")
        for part in m.group(2).split(","):
            part = part.strip()
            if part.startswith("<") and not part.startswith("<="):
                out[name] = part[1:].strip()
    return out


def _ver(v: str) -> tuple[int, ...]:
    m = _VER.match(v)
    nums = [int(x) for x in m.group(0).split(".")] if m else [0]
    while len(nums) > 1 and nums[-1] == 0:
        nums.pop()
    return tuple(nums)


def pozadu(nova: str, stelia: str) -> bool:
    """Чи версія `nova` вже не проходить під стелею `<stelia`."""
    return _ver(nova) >= _ver(stelia)


def _pypi(name: str) -> str:
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/json", timeout=30) as r:
        return str(json.load(r)["info"]["version"])


def main(fetch: Callable[[str], str] = _pypi, pyproject: Path = ROOT / "pyproject.toml") -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8")
    caps = steli(tomllib.loads(pyproject.read_text(encoding="utf-8")))
    if not caps:
        print("стель у pyproject немає")
        return 0
    rc = 0
    for name, cap in sorted(caps.items()):
        try:
            nova = fetch(name)
        except Exception as exc:  # мережа: сказати й рахувати збоєм
            print(f"🔴 {name}: PyPI не відповів ({exc})")
            rc = 1
            continue
        if pozadu(nova, cap):
            print(f"🔴 {name}: на PyPI {nova}, стеля <{cap} — перевірити нову версію й підняти стелю")
            print(f"::error::{name} {nova} уже за стелею <{cap}")
            rc = 1
        else:
            print(f"✅ {name}: на PyPI {nova}, стеля <{cap}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
