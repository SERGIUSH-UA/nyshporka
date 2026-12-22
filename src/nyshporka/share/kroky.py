"""👣 Кроки заливки на диску: який запит, скільки тривав, що відповів пул.

Навіщо. Кроки (`upload._Etapy`) жили в пам'яті процесу й вертались разом із
відповіддю. Пачка на сотні справ, що вперлась у 429, показувала «заливка» без
відповіді на просте питання: реєстрація, байти чи перевірка (звіт користувача,
22.12.2026). А вбитий процес не лишав нічого.

🔴 Не в `journal.jsonl`. Журнал обміну доводить походження чужого факту: він
буває під git, не чиститься ніколи, і його цілим читають `share suggest`,
`share stats` і бібліотека. П'ять рядків діагностики на справу роздули б його й
лягли б у чужу історію. Тут — похідне: файл у `data/derived`, із межею розміру.

🔴 Запис кроку не має права зачепити заливку: байти — робота, а це слід. Тому
короткий замок і жодного винятку назовні.
"""
from __future__ import annotations

import contextlib
import json
import re
from pathlib import Path
from typing import Any

FILE = "upload-steps.jsonl"
#: Попередній файл: після `MAX_BYTES` поточний стає ним, а старіший зникає.
FILE_OLD = "upload-steps.1.jsonl"
#: ~20 тис. рядків, тобто кілька тисяч справ.
MAX_BYTES = 5 * (1 << 20)
#: Скільки чекати на замок. Не дочекались — рядок пропущено, заливка йде далі.
LOCK_S = 5.0

#: Події файла: крок заливки, пачка заснула на стелі пулу, пачка прокинулась.
STEP = "step"
WAIT = "wait"
RESUME = "resume"

_ZAPYT_V_ADRESI = re.compile(r"(https?://[^\s?#]+)[?#]\S*")


def path() -> Path:
    from nyshporka.core.workspace import workspace

    return workspace().derived / "share" / FILE


def adresa(url: str, *, lyshe_host: bool = False) -> str:
    """Адреса без параметрів і без імені з паролем.

    🔴 Посилання на сховище підписане: його параметри дають право писати від імені
    внеску, а в адресі реєстрації їде причина заміни. `lyshe_host` — для сховища:
    ключ об'єкта нічого не пояснює, а хост каже, куди мережа не пускає.
    """
    from urllib.parse import urlsplit

    try:
        p = urlsplit(url)
        host = p.hostname or ""
        port = f":{p.port}" if p.port else ""
    except ValueError:
        return ""
    if not p.scheme or not host:
        return ""
    return f"{p.scheme}://{host}{port}" + ("" if lyshe_host else p.path)


def tekst(error: str) -> str:
    """Перший рядок відмови без параметрів адрес усередині."""
    first = (error.strip().splitlines() or [""])[0]
    return _ZAPYT_V_ADRESI.sub(r"\1", first)[:300]


def record(event: str, **fields: Any) -> None:
    """Дописати рядок. Ніколи не кидає."""
    with contextlib.suppress(Exception):
        _dopysaty(event, fields)


def _dopysaty(event: str, fields: dict[str, Any]) -> None:
    from nyshporka.core.xrate import _locked
    from nyshporka.share.journal import _now

    row: dict[str, Any] = {"at": _now(), "event": event}
    row.update({k: v for k, v in fields.items() if v not in (None, "", [], {})})
    f = path()
    f.parent.mkdir(parents=True, exist_ok=True)
    # Воркери пачки — окремі процеси й пишуть в один файл; чому дозапис на Windows
    # потребує замка — `journal.record`.
    with _locked(f.with_name("upload-steps.lock"), timeout=LOCK_S):
        if f.is_file() and f.stat().st_size >= MAX_BYTES:
            # Файл хтось читає (Windows не дасть перейменувати) — дописуємо далі.
            with contextlib.suppress(OSError):
                f.replace(f.with_name(FILE_OLD))
        with f.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
