"""Чи прочитано бланки актів без голосу клітинок — за самим прочитаним текстом.

🔴 Модуль їде на бокс поруч із раннером (`runner.form_hint`): лише стандартна бібліотека.

Перед читанням про бланк відомий лише опис справи (`htr.run.civil_acts_why`), а він
буває загальним чи хибним: книга актів 1921 року з типом «метрична» лишалась без
клітинок, і рукопис у ній губився мовчки. Після читання доказ уже на диску: рушій
читає і друковані написи бланка — «Запись о рождении», «№ записи», «актов
гражданского состояния», — а в метричній книзі їх немає.

Замір 25.12.2026, до 24 сторінок зі справи, частка сторінок із такими словами:
130 книг актів — у 76 з них не менше 20 %, 130 метрик до 1918 року — щонайбільше
13 %, 130 інших справ — щонайбільше 5 %. Решта 54 книги актів — 50 волинських і
буковинських 1920–1930-х (латинка, див. нижче) та 4 кременчуцькі: мовчання тут НЕ
доводить, що бланка немає.

Другий замір, 25.12.2026, — рішення посеред читання, на перших 60 сторінках кожної справи:
із 131 книги актів упізнано 111, з 3 005 інших справ після 1918 року — одну, і вона теж книга актів.

🔴 Румунських і польських написів тут немає навмисно. Румунський бланк 1930-х («ofițer al
stării civile», «înainte de semnare») упізнати легко — 213 із 214 книг без хибних, — але
клітинки на ньому не допомагають (25.12.2026, 4 сторінки, слова звірено оком): записи
впоперек — 59 із 68 слів звичайним читанням, 14 клітинками, разом ті самі 59; записи,
зроблені вертикально, — 16 із 71 і 2, разом 16. Польські книги 1920–1930-х — графи, не бланк.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

#: «Запись», а не «записано»: у церковній метриці священник щомісяця пише від руки
#: «Итого въ теченіи мая записано актовъ крещенія».
_ZAPYS = r"запис(?![ая][нл])\w*"
#: Друковані слова бланка акта, як їх читає рушій (з «ѣ/ъ» і обривами — ні).
#: «Порядковий № запису» — графа судової картки, не акта.
PRINTED = re.compile(
    rf"(актов?\s+гражд|граждан\w*\s+состоян|{_ZAPYS}\s+акт|актов\w*\s+запис|"
    rf"(громадян|цивільн)\w*\s+стан|{_ZAPYS}\s+(о|про)\s+(рожд|народж|смерт|брак|шлюб)|"
    r"(?<!порядковий )№\s*запис)", re.IGNORECASE)
#: Частка сторінок, від якої справа — бланки актів; менше `MIN_PAGES` не судимо.
MIN_SHARE = 0.20
#: Те саме посеред читання: перші сторінки — не вся справа, і довідка РАЦСу, підшита
#: на початку судової справи, на них важить більше. Книгу актів, що сюди не дотягне,
#: добирає перевірка наприкінці.
MIN_SHARE_EARLY = 0.25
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


def before_forms(passport: dict[str, Any]) -> bool:
    """Справа скінчилась раніше, ніж з'явились бланки актів."""
    last = _year(passport.get("year_to")) or _year(passport.get("year_from"))
    return bool(last and last < ERA)


def is_blank(run_dir: Path, passport: dict[str, Any] | None = None) -> tuple[int, int] | None:
    """Прогін прочитав бланки актів — (сторінок, з переглянутих); інакше `None`.

    Мовчить, коли людина сказала «не бланк» (`form: false`) або справа скінчилась до
    1918 року: бланків актів тоді не було."""
    src = passport or {}
    if src.get("form") is False:
        return None
    if before_forms(src):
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
