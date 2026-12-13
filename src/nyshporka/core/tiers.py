"""Рівні й шари команд — без pydantic, щоб їх брав і старт CLI.

`core.routes` (позначки друкованих команд) імпортується кожним викликом
`nysh`, і разом із реєстром оп (`core.ops`) тягнув pydantic ще до того, як
стало відомо, яку команду кличуть. Самі назви рівнів і шарів живуть тут;
`core.ops` бере їх звідси ж, тож список один.
"""
from __future__ import annotations

from typing import Literal

Tier = Literal["core", "situational", "rare"]
Scope = Literal["hub", "project", "mixed"]
TIERS: tuple[str, ...] = ("core", "situational", "rare")
SCOPES: tuple[str, ...] = ("hub", "project", "mixed")
