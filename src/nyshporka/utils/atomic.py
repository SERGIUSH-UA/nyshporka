"""Запис, який не лишає обрізаного файлу, і читання, яке не видає порожнечу за дані.

Дві біди, від яких тут захист, — різні, але ходять парою і разом знищують
роботу людини:

1. **Обрив посеред запису.** `path.write_text(...)` спершу вкорочує файл до нуля,
   а потім наповнює. Ctrl+C, повний диск чи падіння в цю мить лишають на диску
   обрізаний JSON. Ідіома `tmp` + `os.replace` розписана в пакеті руками
   принаймні в шістнадцяти місцях — і рівно там, де лежать рішення людини
   (вердикти хітів, прив'язки прогонів, черга розбіжностей фонду), її забули.

2. **Тихе `except: return {}`.** Читач, який на побитому файлі віддає порожньо,
   у парі з писачем `data = load(); data[k] = v; save(data)` не просто ховає
   помилку — він стирає все, що там було. Одна зайва кома, вписана редактором у
   `overrides.json`, коштує всіх попередніх прив'язок. Тому `read_json` розводить
   «файла ще немає» (порожньо — нормальний стан) і «файл не розбирається»
   (виняток, і хай писач відмовиться писати).

Атомарність тут — тільки від обриву, не від двох писачів одночасно: для цього
потрібен лок (`pagestore.store._lock`, `core.lock`).
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

__all__ = ["CorruptFileError", "atomic_write_bytes", "atomic_write_text",
           "read_json", "read_json_object", "replace_retrying", "write_json"]

#: Скільки разів перечекати зайнятий файл на Windows.
_REPLACE_TRIES = 4
_REPLACE_PAUSE = 0.2


class CorruptFileError(RuntimeError):
    """Файл є, але не розбирається. Читати нíчого — і писати поверх не можна."""

    def __init__(self, path: Path, why: str) -> None:
        self.path = Path(path)
        self.why = why
        super().__init__(
            f"{path} не розбирається ({why}). Файл не перезаписано, щоб не "
            f"втратити те, що в ньому лишилось: полагодьте його руками або "
            f"відсуньте вбік, і повторіть дію.")


def _replace(tmp: Path, path: Path, *, keep_tmp: bool = False) -> None:
    """`os.replace` із перечікуванням: на Windows ціль може саме читати в'ювер.

    `keep_tmp` — не видаляти tmp, коли всі спроби не вдались: дороге зібране
    (пак каталогу) лишається, щоб його можна було покласти руками."""
    for attempt in range(_REPLACE_TRIES):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == _REPLACE_TRIES - 1:
                if not keep_tmp:
                    tmp.unlink(missing_ok=True)
                raise
            time.sleep(_REPLACE_PAUSE)


def replace_retrying(tmp: Path | str, path: Path | str, *, keep_tmp: bool = False) -> None:
    """Публічне ім'я `_replace` — для писачів, що готують tmp самі (SQLite).

    База реєстру збирається в tmp-файлі з'єднанням `sqlite3`, тож текстовий
    писач тут не підходить, а заміна з перечікуванням потрібна та сама.
    """
    _replace(Path(tmp), Path(path), keep_tmp=keep_tmp)


def atomic_write_text(path: Path | str, text: str, *, encoding: str = "utf-8",
                      newline: str | None = None) -> Path:
    """Записати текст так, щоб на диску був або старий файл, або новий цілий.

    `newline` — як у `open()`: `None` перекладає `\\n` у `os.linesep` (на Windows
    це CRLF), `"\\n"` пише байт-у-байт. Реєстри фондів звіряються побайтово з
    золотом, тож там передається явний LF.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # pid у назві: паралельні шарди й агентські сесії інакше перетирають tmp
    # один одному, і в ціль їде чужа половина.
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(text, encoding=encoding, newline=newline)
    except BaseException:
        # Повний диск чи Ctrl+C посеред запису: обрізаний tmp інакше лишався
        # поруч із ціллю назавжди.
        tmp.unlink(missing_ok=True)
        raise
    _replace(tmp, path)
    return path


def atomic_write_bytes(path: Path | str, blob: bytes) -> Path:
    """Те саме для кадрів: недокачаний скан не має виглядати як завантажений."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.part")
    try:
        tmp.write_bytes(blob)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    _replace(tmp, path)
    return path


def write_json(path: Path | str, data: Any, *, indent: int | None = 2,
               trailing_nl: bool = True, newline: str | None = None) -> Path:
    """JSON атомарно, кирилицею як є (`ensure_ascii=False`).

    `trailing_nl` — чи ставити перенос у кінці файлу; `newline` — чим писати
    самі переноси (див. `atomic_write_text`).
    """
    text = json.dumps(data, ensure_ascii=False, indent=indent)
    return atomic_write_text(path, text + ("\n" if trailing_nl else ""),
                             newline=newline)


def read_json(path: Path | str, default: Any = None) -> Any:
    """Прочитати JSON. Немає файла — `default`; є, але побитий — виняток.

    🔴 Саме тут проходить межа, через яку губилися дані: «порожньо» повертається
    тільки коли файла справді немає. Побитий вміст — це `CorruptFileError`, бо
    інакше наступний запис зітре рішення, які там ще читаються очима.
    """
    path = Path(path)
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return default
    except OSError as e:                      # тека зникла, немає прав, диск відпав
        raise CorruptFileError(path, f"не читається: {e}") from e
    if not raw.strip():                       # порожній файл — те саме, що немає
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        raise CorruptFileError(path, f"рядок {e.lineno}: {e.msg}") from e


def read_json_object(path: Path | str) -> dict[str, Any]:
    """JSON-об'єкт для запису поверх: немає файла — `{}`; побитий чи не об'єкт — виняток.

    Для паспортів і реєстрів, які читають, щоб дописати поле й записати назад
    (`meta = read(); meta[k] = v; write(meta)`). Читач, що на помилці дає `{}`, у
    такій парі переписує файл заглушкою, і шифра, DGS чи позначка `private`
    зникають без сліду (рецензія 13.12.2026, B1).
    """
    got = read_json(path, default={})
    if not isinstance(got, dict):
        raise CorruptFileError(Path(path), "у корені не об'єкт")
    return got
