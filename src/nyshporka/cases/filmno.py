"""Кадр плівки за номером файла: коли номер в імені — не номер кадру котушки.

Плівку здебільшого качають з першого кадру, і файл `0123.jpg` — кадр 123. Але
справа буває розірвана між двома котушками, і кадри другої лягають під номерами,
що продовжують першу: файл `0156.jpg` — кадр 1 наступної плівки, зсув 155.

🔴 Доти номер файла брали за номер кадру всюди. 26.12.2026 `cases join` відмовляв
справі через «перетин» із сусідньою справою тієї самої плівки, якого не було.
Відмова була лише видимою частиною: той самий хибний номер ішов в облік власників,
у звірку меж справ із каталогом FamilySearch і в повноту справи. Тому правило —
одне на всіх, тут.

Зсув теки — словник `{"dgs": "007800789", "offset": 155}`: файли з номером
більшим за `offset` належать плівці `dgs`, і кадр плівки = номер − `offset`.
Файли з меншим номером — з іншої плівки, їхнього зсуву ніхто не записав.
Джерела, за порядком:

1. `film_shift` паспорта — його успадковує частина розкладки, а людина може
   вписати сама;
2. завдання завантажувача в теці плівки (`_fs_remote.json`: `dgs`, `seq_offset`).

⚠ `files[].n` паспорта завантаження джерелом не є: у справі, чиї кадри лежать у
бакеті, цього переліку немає, а старі паспорти писали туди номер файла.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

#: Завдання завантажувача плівки: яку плівку качали в теку і з яким зсувом.
JOB_FILE = "_fs_remote.json"
#: Поле паспорта теки зі зсувом — `{"dgs", "offset"}`.
FIELD = "film_shift"
_PASSPORTS = ("_source.json", "meta.json")


def _read(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _norm(dgs: Any, offset: Any) -> dict[str, Any] | None:
    """Зсув у сталій формі; нуль, сміття чи не DGS — зсуву немає."""
    d = str(dgs or "").strip()
    try:
        off = int(offset or 0)
    except (TypeError, ValueError):
        return None
    return {"dgs": d, "offset": off} if off and d.isdigit() and len(d) == 9 else None


def shift_of(folder: str | Path, passport: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Зсув номерів теки або `None` — номер файла й є номером кадру.

    `passport` — уже прочитаний паспорт теки, щоб не читати його вдруге."""
    d = Path(folder)
    if passport is None:
        passport = {}
        for name in reversed(_PASSPORTS):
            passport.update(_read(d / name))
    own = passport.get(FIELD)
    if isinstance(own, dict):
        return _norm(own.get("dgs"), own.get("offset"))
    job = _read(d / JOB_FILE)
    return _norm(job.get("dgs"), job.get("seq_offset"))


def film_no(no: int | None, shift: dict[str, Any] | None) -> int | None:
    """Кадр плівки за номером файла. `None` — номера немає або файл не з цієї плівки."""
    if no is None or not shift:
        return no
    k = no - int(shift["offset"])
    return k if k >= 1 else None
