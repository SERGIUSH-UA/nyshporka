"""Чи прочитано бланки актів без голосу клітинок — за самим прочитаним текстом.

Перед читанням про бланк відомий лише опис справи (`htr.run.civil_acts_why`), а він
буває загальним чи хибним: книга актів 1921 року з типом «метрична» лишалась без
клітинок, і рукопис у ній губився мовчки. Після читання доказ уже на диску: рушій
читає і друковані написи бланка — «Запись о рождении», «№ записи», «актов
гражданского состояния», — а в метричній книзі їх немає.

Замір 25.12.2026, до 24 сторінок зі справи, частка сторінок із такими словами:
130 книг актів — у 76 з них не менше 20 %, 130 метрик до 1918 року — щонайбільше
13 %, 130 інших справ — щонайбільше 5 %. Решта 54 книги актів — 50 волинських і
буковинських 1920–1930-х (польських і румунських написів вираз не знає) та 4
кременчуцькі: мовчання тут НЕ доводить, що бланка немає.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

#: Друковані слова бланка акта, як їх читає рушій (з «ѣ/ъ» і обривами — ні).
PRINTED = re.compile(
    r"(актов?\s+гражд|граждан\w*\s+состоян|запис\w*\s+акт|актов\w*\s+запис|"
    r"(громадян|цивільн)\w*\s+стан|запис\w*\s+(о|про)\s+(рожд|народж|смерт|брак|шлюб)|"
    r"№\s*запис)", re.IGNORECASE)
#: Частка сторінок, від якої справа — бланки актів; менше `MIN_PAGES` не судимо.
MIN_SHARE = 0.20
MIN_PAGES = 6
SAMPLE = 24
CELLS_SUFFIX = "-cells"
ERA = 1918


def blank_share(run_dir: Path) -> tuple[int, int]:
    """(сторінок зі словами бланка, сторінок переглянуто) — вибірка рівномірно по справі."""
    pages = sorted(p for p in Path(run_dir).glob("*.txt") if not p.name.startswith("_"))
    if len(pages) < MIN_PAGES:
        return 0, len(pages)
    if len(pages) > SAMPLE:
        pages = [pages[i * len(pages) // SAMPLE] for i in range(SAMPLE)]
    hits = 0
    for p in pages:
        try:
            hits += bool(PRINTED.search(p.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            continue
    return hits, len(pages)


def _year(v: Any) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def is_blank(run_dir: Path, passport: dict[str, Any] | None = None) -> tuple[int, int] | None:
    """Прогін прочитав бланки актів — (сторінок, з переглянутих); інакше `None`.

    Мовчить, коли людина сказала «не бланк» (`form: false`) або справа скінчилась до
    1918 року: бланків актів тоді не було."""
    src = passport or {}
    if src.get("form") is False:
        return None
    last = _year(src.get("year_to")) or _year(src.get("year_from"))
    if last and last < ERA:
        return None
    hits, looked = blank_share(run_dir)
    if looked < MIN_PAGES or hits / looked < MIN_SHARE:
        return None
    return hits, looked


def _side_voice(run_dir: Path) -> bool:
    """Тека ще одного голосу того самого проходу (мета «основна+голос»), а не прогін."""
    import json

    try:
        meta = json.loads((run_dir / "_htr_meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(meta, dict) and "+" in str(meta.get("model") or "")


def missed_cells(run_dirs: Sequence[Path], passport: dict[str, Any] | None = None) -> str:
    """Попередження для прогонів ОДНІЄЇ справи: бланки прочитано без клітинок.

    🔴 Клітинки шукаються на диску, а не серед названих прогонів: голос, який людина
    свідомо не бере в пакет, прочитано, і казати «немає» про нього не можна."""
    dirs = [Path(d) for d in run_dirs]
    if any(d.name.endswith(CELLS_SUFFIX) or d.with_name(d.name + CELLS_SUFFIX).is_dir()
           for d in dirs):
        return ""
    for d in dirs:
        if _side_voice(d):
            continue
        if got := is_blank(d, passport):
            return missed_message(d.name, *got)
    return ""


def missed_message(run: str, hits: int, looked: int) -> str:
    return (f"{run}: схоже на друковані бланки актів (їхні написи — на {hits} з {looked} "
            f"переглянутих сторінок), а клітинки бланка окремо не читались, тож частину "
            f"рукопису пропущено. Дочитати лише клітинки: `nysh read <тека справи> "
            f"--form-cells`. Якщо це не бланки — `\"form\": false` у _source.json справи")


def missed_by_case(rows: Iterable[tuple[str, Path]], *, limit: int = 40) -> list[str]:
    """Те саме для багатьох прогонів: (тека справи, тека прогону) → попередження.

    Справи без теки кадрів тут мовчать: текст узято з пулу, і дочитувати нема з чого."""
    from nyshporka.htr.run import _passport

    cases: dict[str, list[Path]] = {}
    for case_dir, run_dir in rows:
        if case_dir:
            cases.setdefault(case_dir, []).append(run_dir)
    out: list[str] = []
    for case_dir, dirs in list(cases.items())[:limit]:
        if not Path(case_dir).is_dir():
            continue
        if w := missed_cells(dirs, _passport(Path(case_dir))):
            out.append(w)
    return out
