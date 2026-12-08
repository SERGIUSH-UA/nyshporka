"""🔁 Реєстр справ збирається ЛИШЕ через чергу `db.rebuild` (09.12.2026).

`build_index()` напряму — повз замок і повз злиття одночасних запитів: два
два `cases build` через модуль `cases.cli` і `nysh cases build` трьох сесій ішли разом по ~5 хв, ділячи
диск. Цей тест не пускає нового прямого виклику поза `cases/db.py`; свідомий виняток
(перенос `rekey` при зупинених сесіях) — позначкою `# noqa: build-queue` з причиною.
"""
from __future__ import annotations

import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "nyshporka"


def test_build_index_lyshe_cherez_rebuild() -> None:
    bad = []
    for f in SRC.rglob("*.py"):
        if f.name == "db.py" and f.parent.name == "cases":
            continue
        if f.parent.name == "geog":           # інший реєстр (газетир), своя функція
            continue
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if ("db.build_index(" in line and not line.lstrip().startswith("#")
                    and "noqa: build-queue" not in line):
                bad.append(f"{f.relative_to(SRC)}:{i}")
    assert not bad, f"прямий виклик build_index повз чергу db.rebuild: {bad}"


def test_cases_cli_build_ide_cherhoiu(monkeypatch) -> None:
    from typer.testing import CliRunner

    from nyshporka.cases import cli as C
    from nyshporka.cases import db

    calls = []
    monkeypatch.setattr(db, "rebuild", lambda **kw: calls.append(kw) or
                        {"coalesced": True, "cases": 1, "orphans": 0, "path": "x"})
    monkeypatch.setattr(db, "build_index", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("build_index напряму")))
    r = CliRunner().invoke(C.app, ["build"])
    assert r.exit_code == 0, r.output
    assert calls == [{}]
