"""Як нумеруються справи в томах опису — позначка людини в просторі (#85).

🔴 Опис буває багатотомним, і буває двох родів:

- `restart` — у кожному томі справи знову від 1 (ДАСО ф. Р-7720 оп. 18: «том 2»,
  а справи з 1). Справа 5 тому 2 — інша книга, ніж справа 5 тому 1, тож том
  іде в ключ: `…/18t2/5`.
- `continue` — том лише продовжує нумерацію. Справу цитують без тому, і том у
  ключі дав би одній книзі два ключі: облік сторінок під одним, пул — під іншим.

З шифри рід опису не видно, тож його ставить людина, подивившись в опис
(`nysh opys numbering`). Без позначки шифра з томом опису — ВІДМОВА, а не
вгадування: мовчки відкинутий том — та сама злита пара книг, яку тут лагодять.

Позначка — на весь опис, не на том. Файл живе в конфігу Майстерні поруч із
накладкою архівів: спільний для всіх проєктів простору, у пул не йде.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml

from nyshporka.core import casekey

FILE = "opys_numbering.yaml"
Mode = Literal["restart", "continue"]
MODES: tuple[str, ...] = ("restart", "continue")


class OpysNumberingError(ValueError):
    """Шифра з томом опису, якого не можна покласти в ключ без рішення людини."""


def path() -> Path:
    """Файл позначок простору. Може не існувати — це нормальний стан."""
    from nyshporka.core.workspace import workspace

    return workspace().hub_config / FILE


def _ident(repo: object, fond: object, opys: object) -> tuple[str, str, str]:
    base, _vol = casekey.split_opys_vol(opys)
    return (str(repo or "").strip().upper(), casekey.norm_fond(fond) or "", base)


def load(file: Path | None = None) -> dict[tuple[str, str, str], dict[str, Any]]:
    """Позначки з файла: (архів, фонд, опис без тому) → запис.

    🔴 Битий файл — помилка з назвою файла, а не «позначок немає»: порожній
    перелік обертається відмовою на кожну шифру з томом, і людина шукала б
    причину не там.
    """
    f = file or _safe_path()
    if f is None or not f.is_file():
        return {}
    try:
        data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise OpysNumberingError(f"{f}: позначки нумерації описів не читаються ({exc})") from None
    out: dict[tuple[str, str, str], dict[str, Any]] = {}
    for i, rec in enumerate(data.get("opysy") or [], 1):
        if not isinstance(rec, dict) or rec.get("numbering") not in MODES:
            raise OpysNumberingError(
                f"{f}: запис {i} — `numbering` має бути restart або continue")
        out[_ident(rec.get("repo"), rec.get("fond"), rec.get("opys"))] = rec
    return out


def _safe_path() -> Path | None:
    try:
        return path()
    except Exception:  # простір не визначено — позначок просто немає
        return None


def mode(repo: object, fond: object, opys: object) -> str | None:
    """`restart`, `continue` або `None` — опис не позначено."""
    rec = load().get(_ident(repo, fond, opys))
    return str(rec["numbering"]) if rec else None


def set_mode(repo: object, fond: object, opys: object, numbering: str, *,
             note: str = "", file: Path | None = None) -> Path:
    """Записати позначку опису (замінює наявну). Повертає шлях файла."""
    if numbering not in MODES:
        raise OpysNumberingError(f"нумерація — restart або continue, а не «{numbering}»")
    r, f, o = _ident(repo, fond, opys)
    if not (r and f and o and o != casekey.UNKNOWN):
        raise OpysNumberingError("потрібні архів, фонд і номер опису")
    target = file or path()
    data: dict[str, Any] = {}
    if target.is_file():
        data = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    recs = [x for x in data.get("opysy") or []
            if not (isinstance(x, dict) and _ident(x.get("repo"), x.get("fond"), x.get("opys")) == (r, f, o))]
    rec: dict[str, Any] = {"repo": r, "fond": f, "opys": casekey.show_opys(o), "numbering": numbering}
    if note:
        rec["note"] = note
    recs.append(rec)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(yaml.safe_dump({"version": 1, "opysy": recs}, allow_unicode=True,
                                     sort_keys=False), encoding="utf-8")
    return target


def as_written(opys: str) -> str:
    """Опис шифри, як його написано, — без позначки: ключ у справи вже є."""
    raw = str(opys or "").strip()
    if not raw or raw == casekey.UNKNOWN or not _has_vol(raw):
        return raw
    norm = casekey.norm_opys(raw) or raw
    return casekey.show_opys(norm) if casekey.split_opys_vol(norm)[1] else _raw_base(raw)


def _has_vol(raw: str) -> bool:
    return casekey.opys_vol_raw(raw) is not None


def _raw_base(raw: str) -> str:
    """Номер опису без тому — як його набрали: «5dop т. 2» → «5dop»."""
    got = casekey.opys_vol_raw(raw)
    return got[0] if got else raw.strip()


def apply(repo: str, fond: str, opys: str, *, shown: str = "") -> str:
    """Опис шифри → опис для ключа (у показі), або відмова з тим, що зробити.

    | у шифрі | позначка | опис ключа |
    | без тому | немає / continue | як є |
    | без тому | restart | відмова: вкажіть том |
    | том 1 | будь-яка | без суфікса (там уже лежать справи тому 1) |
    | том ≥ 2 | restart | з томом (`18т2`) |
    | том ≥ 2 | continue | без тому: нумерація наскрізна |
    | том ≥ 2 | немає | відмова: позначте опис |
    """
    raw = str(opys or "").strip()
    if not raw or raw == casekey.UNKNOWN:
        return raw
    norm = casekey.norm_opys(raw) or raw
    base, vol = casekey.split_opys_vol(norm)
    explicit = _has_vol(raw)          # «т. 1» теж том
    m = mode(repo, fond, base)
    head = f"{repo} {fond}-{casekey.show_part(base)}"
    where = f"«{shown}»: " if shown else ""
    if not explicit:
        if m == "restart":
            raise OpysNumberingError(
                f"{where}опис {head} позначено як такий, де в кожному томі справи "
                f"нумеруються з 1, тож без тому справу не визначити. Вкажіть том опису: "
                f"«оп. {casekey.show_part(base)}, т. 1, спр. …» чи «… т. 2 …».")
        return raw
    if not vol:                     # явний том 1
        return _raw_base(raw)
    if m == "restart":
        return casekey.show_opys(norm)
    if m == "continue":
        return _raw_base(raw)
    raise OpysNumberingError(
        f"{where}у шифрі том {vol} опису {head}, а чи справи в ньому нумеруються "
        f"наново з 1, невідомо. Подивіться в опис і позначте його: "
        f"`nysh opys numbering \"{head}\" restart` (у томі справи знову з 1) або "
        f"`… continue` (нумерація наскрізна). Без позначки справа 5 тому {vol} "
        f"злилась би зі справою 5 тому 1.")


def build_report(keys: list[str]) -> list[str]:
    """Попередження `cases build` про справи, що суперечать позначкам.

    Ключ теки з томом опису (`op18т2-spr-5`) береться з імені як є, позначки не
    питаючи: ім'я — явний запис людини. Тут лише видно розбіжність:

    * том ≥ 2 в описі з `continue` чи без позначки — або позначки бракує, або
      тека названа хибно;
    * опис із `restart`, де є справи без тому: це справи тому 1, і так має бути,
      але якщо серед них лежить книга тому 2 — вона злита (до #85 іншого ключа
      в неї не було).
    """
    try:
        marks = load()
    except OpysNumberingError as exc:
        return [str(exc)]
    vol_by_opys: dict[tuple[str, str, str], set[str]] = {}
    plain: set[tuple[str, str, str]] = set()
    for key in keys:
        ck = casekey.parse(key)
        if ck is None or not ck.opys_known:
            continue
        base, vol = casekey.split_opys_vol(ck.opys)
        ident = (ck.repo, ck.fond, base)
        if vol:
            vol_by_opys.setdefault(ident, set()).add(vol)
        else:
            plain.add(ident)
    out: list[str] = []
    for ident, vols in sorted(vol_by_opys.items()):
        numbering = (marks.get(ident) or {}).get("numbering")
        if numbering != "restart":
            what = "позначено як наскрізний" if numbering else "не позначено"
            out.append(f"⚠ {ident[0]} {ident[1]}-{casekey.show_part(ident[2])}: є справи з томом "
                       f"опису ({', '.join(sorted(vols))}), а опис {what}. Якщо в томах справи "
                       f"нумеруються з 1 — `nysh opys numbering \"{ident[0]} {ident[1]}-"
                       f"{casekey.show_part(ident[2])}\" restart`; якщо наскрізно — тека названа "
                       f"з томом помилково.")
    for ident, rec in sorted(marks.items()):
        if rec.get("numbering") == "restart" and ident in plain and ident not in vol_by_opys:
            out.append(f"ℹ {ident[0]} {ident[1]}-{casekey.show_part(ident[2])}: опис позначено "
                       f"«у томах справи з 1», а всі його справи — без тому, тобто тому 1. "
                       f"Якщо серед них є книга іншого тому, вона лежить під ключем тому 1.")
    return out
