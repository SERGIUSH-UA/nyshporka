"""Перед заливкою: чи названо той опис. Лише попередження — заливку це не зупиняє.

27.09.2026 сімнадцять книг Нікополя поїхали в Супрягу під оп. 1 замість
оп. 3. Під тими номерами в оп. 1 лежать інші села (193-1-201 — Волоське 1866),
тож текст ліг би в каталог під чужою книгою. Ворота це не ловлять і не мусять:
шифра розбирається, опис у ній є — просто не той.

Дві підказки, які людина бачить до заливки:

* **пул** — та сама справа вже є в Супрязі під іншим описом. Це законно (інший
  опис — інша книга), але варто переконатись, що опис названо саме той.
  Перевірка офлайнова (зріз пулу), тож іде на кожному пакуванні;
* **покажчик** (Качиний Інспектор, `sources.duck`) — що за описом фонду лежить
  під цією шифрою: назва й роки поруч із назвою з паспорта. Лише в пробному
  пакуванні. Спершу локальна копія (SQLite з публічного дампу, `[duck] db`
  маркера Майстерні чи `NYSH_DUCK_DB`): без мережі й без черги до чужого
  сервера. Справи в копії немає чи копії немає — живий запит, коли мережа
  дозволена.

🔴 Нових відмов тут немає: ворота `share.gates` імпортує сервер, і відмова
вдарила б по всіх клієнтах одразу. А рішення «це та книга» — за людиною.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

__all__ = ["check"]


def _pool_neighbours(repo: str, fond: str, opys: str, spr: str) -> list[str]:
    """Описи, під якими ця сама справа вже лежить у пулі (крім нашого)."""
    from nyshporka.share import pool

    try:
        cells = pool.by_fond(repo, fond)
    except Exception:       # зріз пулу — підказка, не умова пакування
        return []
    if not cells:
        return []
    i = len(spr)
    while i and not spr[i - 1].isdigit():
        i -= 1
    num, letter = spr[:i], spr[i:]
    return sorted({o for (o, s, lt) in cells
                   if s == num and lt == letter and o and o != opys})


#: Локальна копія покажчика: SQLite з публічного дампу Качиного Інспектора
#: (archive.org, `creator:"inspector.duckarchive.com"`), збирач — у Майстерні.
#: Шлях — `[duck] db` маркера Майстерні або змінна `NYSH_DUCK_DB`.
_LOCAL_SQL = """select f.title, min(y.start_year), max(coalesce(y.end_year, y.start_year))
 from files f join inventories i on i.id = f.inventory_id
 join fonds d on d.id = i.fond_id join archives a on a.id = d.archive_id
 left join file_years y on y.file_id = f.id
 where a.code = ? and d.code = ? and i.code = ? and f.code = ?
 group by f.id"""


def _local_db() -> Path | None:
    """Файл локальної копії покажчика, якщо його названо й він є на диску."""
    import os

    raw = os.environ.get("NYSH_DUCK_DB", "").strip()
    if not raw:
        try:
            from nyshporka.core.workspace import _read_toml, workspace

            raw = str((_read_toml(workspace().hub_marker).get("duck") or {}).get("db") or "")
        except Exception:   # простору немає — копії теж
            raw = ""
    p = Path(raw) if raw else None
    return p if p is not None and p.is_file() else None


def _duck_local(label: str, fond: str, opys: str, spr: str) -> dict[str, Any] | None:
    """Картка справи з локальної копії, `{}` — у копії такої справи немає, `None` — копії немає.

    🔴 `{}` і `None` різні: «у зрізі немає» лишає дорогу живому запиту (справу
    могли внести після зрізу), а без копії поведінка та сама, що й до неї.
    """
    db = _local_db()
    if db is None:
        return None
    try:
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        try:
            rows = con.execute(_LOCAL_SQL, (label, fond, opys, spr)).fetchall()
        finally:
            con.close()
    except sqlite3.Error:   # бита чи чужа база — як її немає
        return None
    if not rows:
        return {}
    title, y1, y2 = rows[0]
    years = "" if not y1 else (str(y1) if str(y1) == str(y2 or y1) else f"{y1}-{y2}")
    import re

    m = re.search(r"(20\d\d)(\d\d)(\d\d)", db.parent.name)
    return {"title": " ".join(str(title or "").split()), "years": years,
            "source": f"копія, зріз {m[3]}.{m[2]}.{m[1]}" if m else "локальна копія"}


def _duck_card(label: str, fond: str, opys: str, spr: str) -> dict[str, Any] | None:
    """Картка справи з покажчика або `None` (мережа заборонена, справи немає, збій)."""
    from nyshporka.sources.http import offline

    if offline():
        return None
    try:
        from nyshporka.sources.duck import DuckSource

        return DuckSource().case_card(f"{label}-{fond}-{opys}-{spr}")
    except Exception:       # покажчик волонтерський: мовчить — значить не знаємо
        return None


def check(case: dict[str, Any], *, network: bool) -> list[dict[str, str]]:
    """Підказки про опис для блоку `case` маніфесту: `[{code, text}]`."""
    repo = str(case.get("repo") or "")
    fond = str(case.get("fond") or "")
    opys = str(case.get("opys") or "")
    spr = str(case.get("spr") or "")
    shifra = str(case.get("shifra") or "")
    if not (repo and fond and opys and spr):
        return []
    out: list[dict[str, str]] = []

    others = _pool_neighbours(repo, fond, opys, spr)
    if others:
        from nyshporka.library import _REPO_LABEL

        label = _REPO_LABEL.get(repo, repo)
        names = ", ".join(f"«{label} {fond}-{o}-{spr}»" for o in others)
        out.append({"code": "pool_other_opys", "text": (
            f"у Супрязі вже є {names} — справа того самого номера в іншому "
            f"описі. Це інша книга; переконайтесь, що для «{shifra}» опис "
            f"названо саме той")})

    if network:
        from nyshporka.library import _REPO_LABEL

        label = _REPO_LABEL.get(repo, repo)
        card = _duck_local(label, fond, opys, spr) or _duck_card(label, fond, opys, spr)
        if card and card.get("title"):
            years = f", {card['years']}" if card.get("years") else ""
            mine = str(case.get("title") or "").strip()
            mine_years = case.get("years") or []
            mine_txt = (f" У картці — «{mine}»"
                        + (f", {mine_years[0]}–{mine_years[-1]}" if mine_years else "")
                        if mine else "")
            out.append({"code": "pokazhchyk", "text": (
                f"за Качиним Інспектором"
                + (f" ({card['source']})" if card.get("source") else "")
                + f" «{shifra}» — «{card['title']}»{years}."
                f"{mine_txt}. Якщо це різні книги, опис чи номер справи названо "
                f"не той")})
    return out
