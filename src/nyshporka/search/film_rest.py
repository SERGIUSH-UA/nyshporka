"""Прогони плівок поруч з областю пошуку: текст, якого область справ не взяла.

🔴 Область `--case` збирається за ключами справ (`htr_store.runs_for_scope`), а
прогін плівки під ключ справи не йде ніколи (`htr_store.run_key`): його живі
сторінки — саме ті кадри, яких жодна справа не забрала. Тому пошук по справах і
серії мовчки обходить:

- кадри плівки поза справами (частина «-» розбивки). 08.12.2026 так випав розділ
  Бранешт 1824 на голові плівки 005598036 (кадри 1–395, за каталогом FS —
  продовження 211-1-33): `--case` по справах 211-1-32…38 і по серії `ANRM 211-1`
  відповідав «не знайшлось», а без `--case` той самий рядок знаходився одразу;
- голос, прочитаний після розбивки плівки (ф.205: Логофет 1010 сторінок на
  плівці 007785400, справи якої мають лише Писаря);
- плівку, ще не розкладену на справи, з якої каталог FS називає справи області.

Знаменник при цьому виглядав чесним. Ця функція називає такі прогони, щоб журнал
пошуку сказав про них червоним рядком. В область вона їх НЕ додає: чия це справа,
невідомо, і зарахувати сторінки плівки справі означало б вигадати власника.
"""

from __future__ import annotations

import contextlib
import re
from typing import Any

#: «211-1-29», «211-1/33 (cont.)», «Volume 211-1-43» — шифра групи каталогу FS без
#: архіву. Префікс «Volume» каталог ставить частині груп ANRM (211-1-43 на плівці
#: 005598042): без нього група випадала, і справа здавалась удвічі меншою.
_REF_RE = re.compile(r"^\s*(?:vol(?:ume)?\.?\s*)?(\d+[a-zа-я]?)[-/](\w+)[-/](\w+)", re.I)


#: група на кілька томів: «Volume 211-1/37 (cont.)-39», «211-1-65-66_1835-1837» — хвіст
#: після шифри першого тому.
_MULTI_RE = re.compile(r"^\s*(?:\(cont\.?\)?)?\s*-\s*\d", re.I)


def multi_volume(ref: str) -> bool:
    """Група каталогу охоплює кілька томів: її розмір першому тому не належить."""
    m = _REF_RE.match(ref or "")
    return bool(m and _MULTI_RE.match((ref or "")[m.end():]))


def _ref_key(repo: str, ref: str) -> str:
    from nyshporka.core import casekey

    m = _REF_RE.match(ref or "")
    if not (repo and m):
        return ""
    return casekey.make(repo, m.group(1), m.group(2), m.group(3)) or ""


def _norm_key(k: str) -> str:
    """Ключ у канонічній формі без резолвера (`casekey.parse`): ~0 мс замість ~0,5."""
    from nyshporka.core import casekey

    ck = casekey.parse(k)
    return ck.key if ck else k


def _film_keys(rec: dict[str, Any]) -> set[str]:
    """Ключі справ, які плівка несе за розбивкою чи за каталогом FS.

    ⚡ Без `_canon_case_key`: розбивка й каталог пишуть ключі вже новою формою, а
    резолвер справи на кожну теку котушки коштував 7 с на серію (замір 08.12.2026).
    """
    out = {str(k) for k in rec.get("split_into") or [] if k}
    for p in (rec.get("split_journal") or {}).get("parts") or []:
        if p.get("key"):
            out.add(str(p["key"]))
    repo = str(rec.get("repo") or "")
    if not repo:
        with contextlib.suppress(Exception):
            repo = (str(rec.get("shifra") or "").split() or [""])[0].upper()
    for g in rec.get("catalog") or []:
        k = _ref_key(repo, str(g.get("ref") or ""))
        if k:
            out.add(k)
    return {_norm_key(k) for k in out}


_SHIFRA_RE = re.compile(r"^\s*(\S+)\s+([^-\s]+)-([^-\s]+)-")


def _own_fond(rec: dict[str, Any]) -> tuple[str, str, str] | None:
    """(архів, фонд, опис) з шифри паспорта плівки — без резолвера справи.

    ⚡ `resolve_case` на кожну котушку простору коштував 4 с на серію (замір
    08.12.2026); тут потрібні лише архів, фонд і чи відомий опис.
    """
    from nyshporka.core import casekey

    m = _SHIFRA_RE.match(str(rec.get("shifra") or ""))
    if not m:
        return None
    fond = casekey.norm_fond(m.group(2))
    return (m.group(1).upper(), fond, m.group(3)) if fond else None


def _base(path: str) -> str:
    return path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1].casefold()


def _heads(scope: dict[str, Any]) -> set[tuple[str, str, str]]:
    """(архів, фонд, опис) серій області; для переліку справ — порожньо."""
    from nyshporka.core import casekey

    is_series = bool(scope.get("series")) or (
        scope.get("kind") == "cases" and not scope.get("parts"))
    is_series = is_series or any(p.get("kind") == "cases" for p in scope.get("parts") or [])
    if not is_series:
        return set()
    out: set[tuple[str, str, str]] = set()
    for k in scope.get("keys") or []:
        ck = casekey.parse(k)
        if ck:
            out.add((ck.repo, ck.fond, ck.opys))
    return out


def film_rest(scope: dict[str, Any]) -> list[dict[str, Any]]:
    """Живі прогони плівок, що несуть справи області, але в область не ввійшли.

    `scope` — відповідь `htr_store.runs_for_scope` (справа, перелік справ, серія).
    Повертає по плівці: `dir`, `film`, `why`, `runs` [{name, pages}], `pages`
    (найповніший прогін — голоси читають ті самі кадри, як у `unique_pages`).
    Помилка обліку власників — порожньо: попередження не має валити пошук.
    """
    kind = scope.get("kind")
    if kind not in ("case", "cases"):
        return []
    keys = {str(k) for k in scope.get("keys") or [] if k}
    if scope.get("key"):
        keys.add(str(scope["key"]))
    if not keys:
        return []
    try:
        from nyshporka import htr_store as S
        from nyshporka.cases import owners as OW
        from nyshporka.core import casekey

        idx = OW.index()
        rows = S.list_cases()
    except Exception:
        return []
    keys = {_norm_key(k) for k in keys}
    heads = _heads(scope)
    fonds = {(r, f) for r, f, _o in heads}
    have = {str(r.get("name") or "") for r in scope.get("rows") or []}
    # Теки, що можуть бути плівкою: котушка, розбивка або групи каталогу FS.
    # ⚡ Решту (тисячі тек справ) не чіпати, а прогони шукати не `owners.runs`
    # (обхід усіх мет, ~6 с), а за іменем теки й лише потім `folder_of`.
    cand = {real: rec for real, rec in idx.folders.items()
            if rec.get("kind") != OW.KIND_CASE
            and (rec.get("reel") or rec.get("split_into") or rec.get("split_journal")
                 or rec.get("catalog"))}
    bases = {_base(real) for real in cand}
    by_folder: dict[str, list[str]] = {}
    base_dir = str(S.case_base())
    for r in rows:
        name = str(r.get("name") or "")
        cd = str(r.get("case_dir") or "")
        if not cd or name in have or _base(cd) not in bases:
            continue
        real = OW.folder_of(cd, idx, base=base_dir)
        if real in cand:
            by_folder.setdefault(real, []).append(name)
    live = {str(r.get("name") or ""): r for r in rows}
    out: list[dict[str, Any]] = []
    for real, names in by_folder.items():
        rec = cand[real]
        fkeys = _film_keys(rec)
        why = ""
        hit = sorted(fkeys & keys)
        if hit:
            why = "несе справи області: " + ", ".join(hit[:5])
        elif heads:
            parsed = [ck for ck in (casekey.parse(k) for k in fkeys) if ck]
            if any((ck.repo, ck.fond, ck.opys) in heads for ck in parsed):
                why = "несе справи цієї серії"
            else:
                own = _own_fond(rec) if not fkeys else None
                if own and own[2] == casekey.UNKNOWN and (own[0], own[1]) in fonds:
                    why = "плівка того самого фонду, опис невідомий"
        if not why:
            continue
        pages = {n: int(live[n].get("pages_done") or 0) for n in names}
        runs: list[dict[str, Any]] = [{"name": n, "pages": k} for n, k in pages.items() if k > 0]
        if not runs:
            continue
        out.append({"dir": str(rec.get("path") or real),
                    "film": str(rec.get("reel") or ""),
                    "shifra": str(rec.get("shifra") or ""),
                    "why": why, "runs": runs,
                    "pages": max(pages.values())})
    out.sort(key=lambda x: (-x["pages"], x["dir"]))
    return out


def note(rest: list[dict[str, Any]], *, limit: int = 6) -> str:
    """Червоний рядок журналу: скільки сторінок плівок пошук обминув і де.

    Названо найповніший прогін плівки: на ф.205 Писар лишив на плівці 15 сторінок,
    а Логофет — 1010, і ім'я Писаря поруч із числом 1010 вводило б в оману. Не
    «без власника»: кадри голосу, читаного після розбивки, власника мають — текст
    лише лежить не під ключем справи.
    """
    if not rest:
        return ""
    total = sum(int(x["pages"]) for x in rest)
    parts = []
    for x in rest[:limit]:
        top = max(x["runs"], key=lambda r: (int(r["pages"]), -len(str(r["name"]))))
        others = len(x["runs"]) - 1
        parts.append(f"{top['name']} ({x['pages']} стор."
                     + (f", ще прогонів плівки {others}" if others > 0 else "")
                     + f"; {x['why']})")
    more = f" … ще плівок {len(rest) - limit}" if len(rest) > limit else ""
    return (f"текст плівок поза областю: {total} стор. на плівках цих справ лежить не під "
            f"ключем справи — у пошук і знаменник не увійшов (плівок {len(rest)}): "
            + "; ".join(parts) + more
            + ". Шукати: `nysh text grep … --case <прогін плівки>` (бере й голоси) або без `--case`")
