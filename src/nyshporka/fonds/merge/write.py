"""💾 Запис реєстру, черги розбіжностей і покриття.

⚠ Три речі тут визначають байти файлів, і жодна не видна з логіки:
закінчення рядка, спосіб чистки клітинки й порядок колонок. Тест логіки їх не
побачить, а читач файлу — одразу.
"""
from __future__ import annotations

import csv
import io
import re
from pathlib import Path
from typing import Any

from nyshporka.fonds.merge.sources import COLUMNS
from nyshporka.fonds.merge.text import opys_sort
from nyshporka.utils.atomic import CorruptFileError, atomic_write_text, write_json

CONFLICT_COLUMNS = ("opys", "spr", "field", "value_a", "src_a", "value_b",
                    "src_b", "score", "verdict", "note")
UNRESOLVED_COLUMNS = ("source", "file", "opys", "spr", "why")

_RE_CELL = re.compile(r"[\t\r\n]+")


def cell(value: Any) -> str:
    """Клітинка TSV: рве лише те, що ламає формат.

    🔴 Не спільна `flat()` зі збирачів: та схлопує будь-які пробільні пробіги,
    а тут подвійні пробіли всередині заголовка лишаються — вони прийшли з опису
    й належать текстові. Різниця вилізе рівно на тих заголовках, де вона є.
    """
    return _RE_CELL.sub(" ", str(value))


def _write_tsv(path: Path, header: tuple[str, ...],
               rows: list[list[str]]) -> None:
    """TSV атомарно й побайтово (явний LF — золоті фікстури звіряються байтами).

    🔴 Атомарність тут не косметика: `conflicts.tsv` — єдина копія вердиктів,
    які дослідник вписав у чергу розбіжностей, і `run.py` читає їх із того
    самого файлу, який наступним рядком перезаписує. Обрив посеред `open("w")`
    лишав обрізаний файл, тобто стирав ту роботу без сліду.
    """
    buf = io.StringIO(newline="")
    wr = csv.writer(buf, delimiter="\t", lineterminator="\n")
    wr.writerow(header)
    wr.writerows(rows)
    atomic_write_text(path, buf.getvalue(), newline="\n")


def write_merged(path: Path, reg: dict[Any, dict[str, Any]]) -> int:
    """Реєстр фонду. Повертає кількість рядків."""
    rows = sorted(reg.values(),
                  key=lambda r: (opys_sort(r["opys"]), int(r["spr_int"]),
                                 r["spr_letter"]))
    body = []
    for r in rows:
        out = dict(r)
        out["sources"] = ",".join(sorted(r["src"]))
        out["title_alt"] = "; ".join(r["title_alt"])
        out["surnames"] = "; ".join(r["surnames"])
        body.append([cell(out.get(c, "")) for c in COLUMNS])
    _write_tsv(path, tuple(COLUMNS), body)
    return len(rows)


def carry_verdicts(path: Path, conflicts: list[dict[str, str]]) -> int:
    """Перенести рішення людини в щойно зібрану чергу. Повертає, скільки.

    🔴 Черга будується з нуля щоразу, тож без цього все, що дослідник вписав у
    вердикт, зникало б із наступним прогоном — і та сама розбіжність поверталась
    би нерозібраною, скільки б разів її не закривали.

    Ключ навмисно грубий (опис, справа, поле): формулювання джерел міняється від
    скрейпу до скрейпу, а рішення стосується справи, а не рядка тексту.

    ⚠ Нотатка без вердикту не переноситься. Вона буває й наша власна,
    авто-згенерована; перенести її означало б «зберегти рішення», якого не було.
    """
    if not path.is_file():
        return 0
    old: dict[tuple[str, str, str], tuple[str, str]] = {}
    with path.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            v = (row.get("verdict") or "").strip()
            if v:
                old[(row.get("opys", ""), row.get("spr", ""),
                     row.get("field", ""))] = (v, (row.get("note") or "").strip())
    kept = 0
    for c in conflicts:
        hit = old.get((c["opys"], c["spr"], c["field"]))
        if hit and not c["verdict"]:
            c["verdict"], c["note"] = hit
            kept += 1
    return kept


def write_conflicts(path: Path, conflicts: list[dict[str, str]]) -> None:
    _write_tsv(path, CONFLICT_COLUMNS,
               [[cell(c.get(k, "")) for k in CONFLICT_COLUMNS] for c in conflicts])


def write_coverage(path: Path, coverage: dict[str, Any]) -> None:
    """Покриття фонду. 🔴 Кінці рядків задано явно.

    Без цього `write_text` перекладає перенос у `os.linesep`: на Windows
    покриття виходить із CRLF, а реєстр поруч — із LF. Наслідок не
    косметичний: у сховищі, що нормалізує кінці рядків, файл ставав
    «зміненим» після кожної перезбірки, хоч жодне число в ньому не
    рухалось, — і справжня зміна покриття тонула в цьому шумі.
    """
    write_json(path, coverage, indent=2, newline="\n")


def _has_human_input(path: Path) -> bool:
    """Чи вписала людина в бланк хоч одну шифру."""
    try:
        with path.open(encoding="utf-8-sig", newline="") as fh:
            return any((r.get("opys") or r.get("spr") or "").strip()
                       for r in csv.DictReader(fh, delimiter="	"))
    except (OSError, UnicodeDecodeError):
        return True          # прочитати не вдалось — не чіпати


def write_unresolved(path: Path, unresolved: list[tuple[str, str]]) -> bool:
    """Скани, шифру яких не розібрано. Повертає, чи файл записано.

    🔴 Порожні колонки тут навмисні: це бланк для ручного заповнення. Шифру не
    вгадувати — вгадана вона виглядає як прочитана.
    """
    if not unresolved:
        # 🔴 Порожній перелік означає, що всі скани розібрались, — а файл із
        # минулої збірки лишався на місці й свідчив протилежне: черга ручного
        # розбору виглядала непорожньою тоді, коли розбирати вже нічого.
        # ⚠ Але прибирати можна лише бланк: це файл для заповнення руками, і
        # вписана людиною шифра — єдина копія тієї роботи.
        if path.is_file() and not _has_human_input(path):
            path.unlink()
        return False
    # 🔴 Вписане людиною переїжджає в новий бланк (рецензія 13.12.2026, B4): доти
    # кожна збірка з непорожньою чергою переписувала бланк порожніми колонками, і
    # шифри, вписані руками, зникали. Рядок, якого в черзі вже немає, лишається в
    # кінці: вписане — єдина копія тієї роботи.
    filled = _human_rows(path)
    body: list[list[str]] = []
    for source, name in unresolved:
        opys, spr, why = filled.pop((source, name), ("", "", ""))
        body.append([source, name, opys, spr, why])
    body += [[source, name, *vals] for (source, name), vals in filled.items()]
    _write_tsv(path, UNRESOLVED_COLUMNS, body)
    return True


def check_unresolved(path: Path) -> None:
    """Бланк розбирається — або `CorruptFileError`. Кличеться ДО запису реєстру:
    інакше відмова на бланку приходила вже після переписаних `merged`,
    `conflicts` і `coverage` (повторна рецензія 13.12.2026)."""
    _human_rows(path)


def _human_rows(path: Path) -> dict[tuple[str, str], tuple[str, str, str]]:
    """Рядки бланка, у які людина щось вписала: (джерело, файл) → (опис, справа, чому)."""
    if not path.is_file():
        return {}
    out: dict[tuple[str, str], tuple[str, str, str]] = {}
    # `utf-8-sig`: бланк, збережений з Excel, починається з BOM, і без цього
    # перша колонка звалась би «\ufeffsource» — рядки не знаходили б свого ключа
    try:
        with path.open(encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh, delimiter="\t"):
                vals = tuple((r.get(k) or "").strip() for k in ("opys", "spr", "why"))
                if any(vals):
                    out[((r.get("source") or "").strip(), (r.get("file") or "").strip())] = (
                        vals[0], vals[1], vals[2])
    except UnicodeDecodeError as exc:
        raise CorruptFileError(path, f"не UTF-8 — збережено в іншому кодуванні? ({exc.reason}); "
                                     f"вписане руками в ньому не перенести") from None
    return out
