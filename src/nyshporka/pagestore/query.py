"""Fuzzy-пошук по сховищу сторінок — без SQLite.

Скоринг усе одно O(N) через rapidfuzz, тож індекс — просто нормалізовані рядки
в пам'яті з інвалідацією по mtime файлу справи (ідіома htr_store._case_index).
Нормалізація — спільна з HTR-пошуком (`translit.normalize_archival`), тому
«Сікорскій» знаходиться по «Sikorski» і навпаки. Поріг за замовчуванням 80:
дані тут людино-куровані, а не CER-30% OCR, тож шуму як у HTR (55-65) немає.
"""
from __future__ import annotations

import contextlib
import json
import re
from contextvars import ContextVar
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

from rapidfuzz import fuzz

from nyshporka.core import legacy_key
from nyshporka.pagestore import store
from nyshporka.records import names
from nyshporka.search import rank
from nyshporka.utils.translit import normalize_archival

_TOKEN_RE = re.compile(r"[^\s.,;:()\[\]{}/\\|«»\"'’—–-]+")

# path(str) → (mtime_ns, index-dict)
_CACHE: dict[str, tuple[int, dict[str, Any]]] = {}

# path(str) → (mtime_ns, ключ справи) — див. `_key_of`
_KEYS: dict[str, tuple[int, str]] = {}

#: Перелік файлів справ на один запит — див. `one_snapshot`.
_SNAP: ContextVar[dict[str, Any] | None] = ContextVar("pagestore_snap", default=None)


@contextlib.contextmanager
def one_snapshot() -> Iterator[None]:
    """Один перелік файлів сховища на весь запит.

    🔴 Пошук по серії питає сховище для кожної справи окремо, і кожен раз
    обходив усі файли справ і звіряв їхні ключі: на 20 справах ф.224 — 4,9 с
    із 29 (замір 19.10.2026). У межах знімка мапа «ключ → файли» будується
    один раз. ⚠ Лише для читання: те, що пише сховище, сюди не заходить.
    """
    if _SNAP.get() is not None:
        yield
        return
    tok = _SNAP.set({})
    try:
        yield
    finally:
        _SNAP.reset(tok)


def _files_by_key(root: Path, snap: dict[str, Any]) -> dict[str, list[Path]]:
    got = snap.get("by_key")
    if got is None:
        got = {}
        for p in _all_files(root):
            key = _key_of(p)
            if key is not None:
                got.setdefault(legacy_key.current_key(key), []).append(p)
        snap["by_key"] = got
    return got


def _key_of(path: Path) -> str | None:
    """Лише ключ справи з файлу — без індексу прізвищ.

    🔴 Мапа «ключ → файли» читає ВСІ файли сховища, а пошук по справі потім
    індексує один-два з них. Повний `_index` нормалізував кожне прізвище кожної
    справи: на 2038 файлах — 0,97 с проти 0,45 с самого розбору JSON (замір
    21.10.2026), і ця різниця платилась у кожному `text find`.
    """
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return None
    hit = _CACHE.get(str(path))
    if hit and hit[0] == mtime:
        return str(hit[1]["key"] or "")
    seen = _KEYS.get(str(path))
    if seen and seen[0] == mtime:
        return seen[1]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    key = str((data.get("key") if isinstance(data, dict) else "") or "")
    _KEYS[str(path)] = (mtime, key)
    return key


def _all_files(root: Path) -> list[Path]:
    return [p for p in sorted(root.glob("*/*.json")) if not p.name.endswith(".tmp")]


def _iter_files(case_key: str | None = None) -> Iterator[Path]:
    root = store.pages_root()
    if not root.is_dir():
        return
    # Ключі — новою формою з обох боків: людина набирає й старий ключ, а файл
    # до переносу обліку тримає старий (`nysh cases rekey`).
    want = legacy_key.current_key(case_key) if case_key is not None else None
    snap = _SNAP.get()
    if want is not None and snap is not None:
        yield from _files_by_key(root, snap).get(want, ())
        return
    for p in sorted(root.glob("*/*.json")):
        if p.name.endswith(".tmp"):
            continue
        if want is not None:
            key = _key_of(p)
            if key is not None and legacy_key.current_key(key) == want:
                yield p
        else:
            yield p


def _index(path: Path) -> dict[str, Any] | None:
    """Індекс одного файлу справи: сирі + нормалізовані рядки для скорингу."""
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return None
    hit = _CACHE.get(str(path))
    if hit and hit[0] == mtime:
        return hit[1]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    pages = data.get("pages") or {}
    surnames, places = [], []
    for scan, note in pages.items():
        for s in note.get("surnames") or []:
            surnames.append((scan, s, normalize_archival(s)))
        for s in note.get("places") or []:
            places.append((scan, s, normalize_archival(s)))
    persons = []
    # 🗺 Місце в акті — окрема вісь пошуку, не підмножина прізвищ. Питання «хто з
    # цього села трапляється в чужих книгах» без неї не ставиться взагалі: формула
    # «мѣстечка Мястковки крестьянинъ» лежить у `place` учасника, а індексувалося
    # досі саме лише прізвище. Місце тримається і на записі (`Record.places` —
    # де відбулась подія), і на учаснику (`RecordPerson.place` — звідки він),
    # і плутати їх не можна: у шлюбі наречений і наречена якраз із різних сіл.
    rec_places = []
    for rec in data.get("records") or []:
        for s in rec.get("places") or []:
            rec_places.append((rec, None, s, normalize_archival(s)))
        for p in rec.get("persons") or []:
            if p.get("place"):
                rec_places.append((rec, p, p["place"], normalize_archival(p["place"])))
            # прізвище явне, або останній токен повного імені як fallback
            raw = p.get("surname")
            if not raw:
                toks = (p.get("name") or "").split()
                raw = toks[-1] if toks else ""
            if not raw:
                continue
            persons.append((rec, p, raw, normalize_archival(raw)))
    idx = {"key": data.get("key") or "", "shifra": data.get("shifra") or "",
           "pages": pages, "surnames": surnames, "places": places,
           "persons": persons, "rec_places": rec_places}
    _CACHE[str(path)] = (mtime, idx)
    return idx


def _stems(q: str, *, given: bool = True, folk: bool = False,
           profile: bool = True) -> tuple[list[str], dict[str, str], str]:
    """Стеми запиту й звідки кожен узявся.

    🔴 Розширення тут те саме, що в пошуку по декоду, і кличеться з того самого
    місця (`records.names.expand_stems`). Друга копія правила розійшлася б із
    першою тихо, і три сховища почали б відповідати по-різному на те саме
    питання — залежно від того, в яке з них спитали.
    """
    raw = [normalize_archival(w) for w in _TOKEN_RE.findall(q) if len(w) >= 3]
    raw = [s for s in raw if len(s) >= 3]
    if not raw:
        return [], {}, ""
    if given or folk:
        stems, origin = names.expand_stems(raw, given=given, folk=folk)
    else:
        stems, origin = raw, dict.fromkeys(raw, names.ORIGIN_QUERY)
    whose = ""
    if profile:
        from nyshporka.core import profile as prof

        forms, whose = prof.forms_for_query(q)
        if forms:
            stems, origin = names.add_stems(stems, origin, forms,
                                            names.ORIGIN_PROFILE)
    return stems, origin, whose


def _asked(origin: dict[str, str]) -> list[str]:
    """Те, що набрала людина, — окремим числом від того, чим шукали насправді."""
    return [s for s, why in origin.items() if why == names.ORIGIN_QUERY]


def _added(origin: dict[str, str]) -> list[str]:
    return [s for s, why in origin.items() if why != names.ORIGIN_QUERY]


def _rank(hits: list[dict[str, Any]], on: bool) -> tuple[dict[str, int], Any]:
    """Ранг і порядок — тим самим кодом, що й у пошуку по декоду.

    🔴 Сортування тут МУСИТЬ збігатися з декодним: інакше та сама знахідка
    стояла б у різних місцях залежно від того, в яке сховище спитали, а людина
    читає перші рядки.
    """
    rul = rank.rules() if on else rank.EMPTY
    tally = rank.mark(hits, rul)
    hits.sort(key=rank.sort_key)
    return tally, rul


def _trim(hits: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """Зріз показаного; службова нормалізована форма у відповідь не їде."""
    out = hits[:limit]
    for h in out:
        h.pop("norm", None)
    return out


def _score(norm: str, stems: list[str], origin: dict[str, str] | None = None) -> tuple[int, str]:
    """Найкращий бал і СТЕМ, яким його взято — щоб хіт умів назвати написання."""
    # 0.0, а не 0: rapidfuzz рахує у float, і ціле тут лише прикидалося б типом.
    best = 0.0
    by = ""
    for stem in stems:
        # закороткий рядок не може легітимно матчити довгий стем (гард htr_store)
        if len(norm) < max(4, int(len(stem) * 0.6)):
            continue
        if (origin or {}).get(stem) == names.ORIGIN_GIVEN and not names.fits_nest(norm, stem):
            continue
        sc = fuzz.ratio(norm, stem)
        if len(norm) >= len(stem):
            sc = max(sc, fuzz.partial_ratio(norm, stem))  # відмінкові хвости
        if sc > best:
            best, by = sc, stem
    return round(best), by


def grep_surnames(q: str, thresh: int = 80, case_key: str | None = None,
                  places: bool = False, limit: int = 200, *,
                  given: bool = True, folk: bool = False,
                  rank_hits: bool = True,
                  profile: bool = True,
                  keep: Callable[[str], bool] | None = None) -> dict[str, Any]:
    """Fuzzy по всіх збережених прізвищах (або місцях) усіх справ.

    `keep` — фільтр за ключем справи (рік і архів, `search.narrow`): справа,
    якої він не пускає, не шукається й у знаменник не входить.

    ⚠ Гніздо імен розкривається і для осі МІСЦЯ теж, і це свідомо: назва села
    поділяє з іменем ту саму нормалізацію, а зайвий стем там просто нічого не
    знаходить. Окремий вимикач на вісь був би ручкою, яку ніхто не крутить.
    """
    stems, origin, whose = _stems(q, given=given, folk=folk, profile=profile)
    if not stems:
        return {"hits": [], "cases": 0, "error": "закороткий запит"}
    hits, scanned = [], 0
    for path in _iter_files(case_key):
        idx = _index(path)
        if not idx:
            continue
        if keep is not None and not keep(str(idx["key"] or "")):
            continue
        scanned += 1
        for scan, raw, norm in idx["places" if places else "surnames"]:
            sc, by = _score(norm, stems, origin)
            if sc >= thresh:
                note = idx["pages"].get(scan) or {}
                hits.append({"key": idx["key"], "shifra": idx["shifra"], "scan": scan,
                             "page_type": note.get("page_type") or "",
                             "status": note.get("status") or "",
                             "matched": raw, "score": sc,
                             "norm": norm,
                             "stem": by,
                             "stem_origin": origin.get(by, names.ORIGIN_QUERY),
                             "comment": store.own_comment(
                                 path, scan, note.get("comment") or "")})
    ranked, rul = _rank(hits, rank_hits)
    return {"hits": _trim(hits, limit), "total": len(hits), "cases": scanned,
            "stems": stems, "stems_asked": _asked(origin),
            "stems_added": _added(origin), "folk": bool(folk),
            "ranked": ranked, "rank_rules": len(rul.rank_down),
            "rank_confusers": len(rul.confusers),
            "rank_dead": list(rul.dead), "rank_broken": list(rul.broken),
            "profile_of": whose, "thresh": thresh}


def grep_records(q: str, thresh: int = 80, case_key: str | None = None,
                 role: str | None = None, rtype: str | None = None,
                 place: bool = False, limit: int = 200, *,
                 given: bool = True, folk: bool = False,
                 rank_hits: bool = True,
                 profile: bool = True,
                 keep: Callable[[str], bool] | None = None) -> dict[str, Any]:
    """Fuzzy по учасниках записів; `place=True` — шукати по місцю, а не прізвищу.
    `keep` — фільтр за ключем справи, як у `grep_surnames`.

    Пошук по місцю відповідає на питання, якого прізвищевий не бере: «які акти
    згадують це поселення» — байдуже, під яким прізвищем. Саме так шукають
    односельців у книгах чужих парафій.
    """
    stems, origin, whose = _stems(q, given=given, folk=folk, profile=profile)
    if not stems:
        return {"hits": [], "cases": 0, "error": "закороткий запит"}
    hits, scanned = [], 0
    for path in _iter_files(case_key):
        idx = _index(path)
        if not idx:
            continue
        if keep is not None and not keep(str(idx["key"] or "")):
            continue
        scanned += 1
        for rec, person, raw, norm in idx["rec_places" if place else "persons"]:
            # Місце з рівня запису учасника не має — тоді фільтр ролі не звужує,
            # а знищував би вибірку, тож застосовуємо його лише там, де є особа.
            if role and person is not None and person.get("role") != role:
                continue
            if role and person is None:
                continue
            if rtype and rec.get("rtype") != rtype:
                continue
            sc, by = _score(norm, stems, origin)
            if sc >= thresh:
                d = rec.get("date") or {}
                hits.append({"key": idx["key"], "shifra": idx["shifra"],
                             "rid": rec.get("rid") or "", "rtype": rec.get("rtype") or "",
                             "date": d.get("value") if isinstance(d, dict) else "",
                             "scans": rec.get("scans") or [],
                             "role": (person or {}).get("role") or "",
                             "name": (person or {}).get("name") or "",
                             "place": raw if place else (person or {}).get("place") or "",
                             "stem": by,
                             "stem_origin": origin.get(by, names.ORIGIN_QUERY),
                             "norm": norm,
                             "score": sc})
    ranked, rul = _rank(hits, rank_hits)
    return {"hits": _trim(hits, limit), "total": len(hits), "cases": scanned,
            "stems": stems, "stems_asked": _asked(origin),
            "stems_added": _added(origin), "folk": bool(folk),
            "ranked": ranked, "rank_rules": len(rul.rank_down),
            "rank_confusers": len(rul.confusers),
            "rank_dead": list(rul.dead), "rank_broken": list(rul.broken),
            "profile_of": whose, "thresh": thresh}
