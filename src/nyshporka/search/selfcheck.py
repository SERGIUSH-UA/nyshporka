"""🎯 Самоперевірка пошуку: чи бачить він те, що око вже знайшло.

🔴 Третє з трьох чисел, без яких нуль не є відповіддю — і єдине, якого пакет
не вмів порахувати. Перші два («чи читабельний декод», «скільки сторінок
прошукано») пошук віддає сам; це — ні, і його доводилось брати на віру.

**Джерело позитиву — сховище сторінок**, тобто аркуші, де прізвище виписала
ЛЮДИНА, дивлячись на скан. Незалежне від пошуку за побудовою: якщо він їх не
бачить, нуль по решті справи не означає нічого.

🔴 **Знаменник — позитиви ∩ фактично декодовані сторінки.** Аркуш, який око
знає, а рушій не читав, у знаменник не входить: інакше ми міряли б повноту
декоду й називали б це якістю пошуку.

🔴 **Два числа, не одне: «знайдено» і «подано».** Сторінка може бути знайдена
й при цьому не потрапити в показане — саме там вимірювач починає брехати у свій
бік. У приватному конвеєрі це коштувало рядка з найвищим балом справи: recall
каналу його враховував, а на око він не подавався.

⚠ Позитивів може не бути. Тоді це **відмова, а не нуль**: порожній recall і
нульовий recall означають протилежне, і зводити їх в одне число означає видати
неміряне за поміряне.
"""
from __future__ import annotations

import contextlib
import re
from collections.abc import Iterator
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Report:
    """Що знає око, що бачить машина, і чого не бачить."""

    #: Ключ справи, як його зрозумів резолвер.
    key: str = ""
    shifra: str = ""
    #: Чим міряли.
    query: str = ""
    #: Аркуші, де око виписало це прізвище (сховище сторінок + цитати канону).
    eye: int = 0
    #: З них — названі цитатами канону.
    canon: int = 0
    #: З них декодовані — це і є знаменник.
    denom: list[str] = field(default_factory=list)
    #: Знайдені пошуком (понад порогом).
    found: list[str] = field(default_factory=list)
    #: Із знайдених — ті, що потрапили в показане.
    shown: list[str] = field(default_factory=list)
    #: Чому міряти не вийшло. Непорожнє — жодного числа не друкуємо.
    why: str = ""

    @property
    def measured(self) -> bool:
        return not self.why and bool(self.denom)

    @property
    def missed(self) -> list[str]:
        return sorted(set(self.denom) - set(self.found))

    @property
    def found_not_shown(self) -> list[str]:
        return sorted(set(self.found) - set(self.shown))

    def pct(self, part: list[str]) -> int:
        return round(100 * len(part) / len(self.denom)) if self.denom else 0


def run(case: str, q: str = "", *, thresh: int = 80, limit: int = 100,
        shown_hits: list[dict[str, Any]] | None = None,
        all_hits: list[dict[str, Any]] | None = None,
        all_pages: list[tuple[str, str]] | None = None) -> Report:
    """Поміряти recall пошуку на тому, що вже виписало око.

    ⚠ `q` за замовчуванням береться з профілю простору: міряти треба саме тим
    прізвищем, яким шукають, інакше число не про цей пошук.
    """
    from nyshporka import htr_store as S
    from nyshporka.pagestore import query as PQ
    from nyshporka.search import store as ST
    from nyshporka.pagestore import store as PS

    if not q:
        try:
            from nyshporka.core.profile import active

            prof = active()
            q = prof.display or prof.name
        except Exception:
            return Report(why="нема чим міряти: ні запиту, ні профілю простору")
    rep = Report(query=q)
    try:
        ref = PS.resolve_case(case)
    except Exception as exc:
        return Report(query=q, why=str(exc))
    rep.key, rep.shifra = ref.key, ref.shifra

    # 🔴 Аркуш ототожнюється за ОСНОВОЮ імені без регістру. Око записує «00301»,
    # мета прогону — «00301.jpg», еталон — «00301.JPG»; порівняння рядків тут
    # давало «жоден аркуш ока не прочитаний рушієм» на справі, прочитаній
    # цілком, — тобто recall не мірявся там, де він був найпотрібніший.
    eye = {_pid(h["scan"]) for h in
           (PQ.grep_surnames(q, thresh=thresh, case_key=ref.key)["hits"] or [])}
    # 🔴 Канон — теж око. Відомий позитив нерідко лежить ЛИШЕ в цитатах осіб
    # (`data/canonical`), а не у сховищі сторінок, і selfcheck казав «міряти
    # нема на чому» на справі, де рід був знайдений (перевірка 08.09).
    canon = canon_pages(q, ref, thresh)
    rep.canon = len(canon)
    eye |= canon
    rep.eye = len(eye)
    if not eye:
        rep.why = ("ні сховище сторінок, ні цитати канону не називають аркуша цієї "
                   "справи з цим прізвищем — міряти нема на чому. Занесіть хоч один "
                   "аркуш, де ви його бачили оком")
        return rep

    try:
        scope = S.runs_for_scope(ref.key)
    except Exception as exc:
        rep.why = str(exc)
        return rep
    decoded: set[str] = set()
    for row in scope["rows"]:
        for page in ((S.case_pages(row["name"]) or {}).get("pages") or []):
            decoded.add(_pid(str(page.get("page") or "")))
    rep.denom = sorted(eye & decoded)
    if not rep.denom:
        rep.why = (f"жоден із {len(eye)} аркушів, де око бачило прізвище, не "
                   f"прочитаний рушієм — recall НЕ ВИМІРЯНИЙ, нулю по цій "
                   f"справі вірити не можна")
        return rep

    # Хіти можна передати готовими (`find` уже їх має) — тоді пошук не
    # повторюється двічі заради тих самих чисел.
    if shown_hits is None:
        # Одна справа: повільний свіп тут — секунди, тож відмова швидкого індексу
        # (`SlowRefused`) не має валити самоперевірку після вже даної відповіді.
        with ST.allow_slow(True):
            got = S.search(q, name=ref.key, thresh=thresh, limit=limit)
        shown_hits, total = got["hits"], int(got["total"] or 0)
    else:
        total = len(all_hits) if all_hits is not None else len(shown_hits)
    rep.shown = sorted({_pid(h["page"]) for h in shown_hits} & set(rep.denom))
    # 🔴 «Знайдено» рахується по ВСІХ хітах понад порогом, а «подано» — лише по
    # тих, що влізли в `limit`. Розрив між ними і є те, чого одне число не
    # показує: сторінка знайшлась, а на око не поїхала.
    if all_pages is not None:
        rep.found = sorted({_pid(pg) for _run, pg in all_pages} & set(rep.denom))
        return rep
    if all_hits is None:
        with ST.allow_slow(True):
            wide = S.search(q, name=ref.key, thresh=thresh, limit=max(limit, total))
        all_hits = wide["hits"]
    rep.found = sorted({_pid(h["page"]) for h in all_hits} & set(rep.denom))
    return rep


def _pid(name: str) -> str:
    """Тотожність аркуша: основа імені без регістру («00301.JPG» → «00301»)."""
    from pathlib import Path

    return Path(str(name or "")).stem.lower()


_SCAN_RE = re.compile(r"(\d{3,5})\.(?:jpe?g|png|tiff?)|скан[иу]?\s*№?\s*(\d{3,5})", re.IGNORECASE)
_MEDIA_RE = re.compile(r"d(\d+)_(\d{3,5})")


def _scans_in(text: str) -> set[str]:
    return {(a or b).lower() for a, b in _SCAN_RE.findall(text or "")}


def _norm_path(p: str) -> str:
    return str(p or "").replace("\\", "/").rstrip("/").lower()


#: Прочитані картки осіб: шлях → (час зміни, розмір, особа або None).
_PERSONS: dict[str, tuple[int, int, Any]] = {}


def _person(path: Any, read: Any) -> Any:
    """Картка особи — розібрана один раз, доки файл не змінився.

    🔴 Самоперевірка кличеться на кожну справу серії, і кожна перечитувала
    весь канон: на фонді зі 109 справ — 42 837 розборів YAML, 89 с із 189
    (замір 07.10.2026). Ключ — час зміни й розмір: правку картки видно одразу.
    """
    try:
        st = path.stat()
    except OSError:
        return None
    key = str(path)
    got = _PERSONS.get(key)
    if got is not None and got[0] == st.st_mtime_ns and got[1] == st.st_size:
        return got[2]
    try:
        person = read(path)
    except Exception:
        person = None
    _PERSONS[key] = (st.st_mtime_ns, st.st_size, person)
    return person


#: Особи канону з прізвищем запиту на один захід — див. `one_snapshot`.
_SNAP: ContextVar[dict[Any, Any] | None] = ContextVar("selfcheck_snap", default=None)


@contextlib.contextmanager
def one_snapshot() -> Iterator[None]:
    """Один перебір канону на весь захід.

    🔴 Пошук по серії кличе самоперевірку на кожну справу, і кожна перебирала
    всі картки осіб і звіряла їхні прізвища з запитом: на 20 справах ф.224 —
    1,5 с (замір 19.10.2026), на фонді з 1900 справ — хвилини. Особи з цим
    прізвищем від справи не залежать, тож у межах знімка шукаються один раз.
    """
    if _SNAP.get() is not None:
        yield
        return
    tok = _SNAP.set({})
    try:
        yield
    finally:
        _SNAP.reset(tok)


def _persons_named(root: Any, want: str, thresh: int) -> list[Any]:
    """Картки осіб, чиє прізвище схоже на запит, — у порядку файлів."""
    from rapidfuzz import fuzz

    from nyshporka.storage.files import read_person
    from nyshporka.utils.translit import normalize_archival

    snap = _SNAP.get()
    key = ("persons", str(root), want, thresh)
    if snap is not None and key in snap:
        return list(snap[key])
    got: list[Any] = []
    for path in sorted((root / "persons").glob("*.md")):
        person = _person(path, read_person)
        if person is None:
            continue
        surnames = [str(getattr(nm, "surname", "") or "") for nm in person.names]
        if any(s and fuzz.ratio(normalize_archival(s), want) >= thresh for s in surnames):
            got.append(person)
    if snap is not None:
        snap[key] = got
    return list(got)


def canon_pages(q: str, ref: Any, thresh: int = 80) -> set[str]:
    """Аркуші справи, які канон цитує для осіб із цим прізвищем.

    Джерела аркуша: цитата факту (`page`/`note` зі «скан 0034.JPG»), коли
    джерело цитати веде в теку цієї справи (`raw_path`), і медіа особи
    (`d114_0034.jpg` — справа й скан у самому імені). Канону немає — порожньо.
    """
    try:
        from nyshporka.core.workspace import workspace
        from nyshporka.storage.files import read_source
        from nyshporka.utils.translit import normalize_archival
    except Exception:
        return set()
    from nyshporka.core.workspace import NoProjectError

    try:
        root = workspace().canonical
    except NoProjectError:
        return set()  # Майстерня без проєкту: канону роду тут немає
    if not (root / "persons").is_dir():
        return set()
    want = normalize_archival(q)
    case_dir = _norm_path(str(getattr(ref, "path", "") or ""))
    spr = str(getattr(ref, "spr", "") or "")
    snap = _SNAP.get()
    src_ok: dict[tuple[str, str], bool] = ({} if snap is None
                                           else snap.setdefault(("sources", str(root)), {}))

    def source_matches(sid: str) -> bool:
        k = (sid, case_dir)
        if k not in src_ok:
            ok = False
            p = root / "sources" / f"{sid}.md"
            if p.is_file() and case_dir:
                with contextlib.suppress(Exception):
                    src = read_source(p)
                    ok = bool(src.raw_path) and _norm_path(str(src.raw_path)) == case_dir
            src_ok[k] = ok
        return src_ok[k]

    out: set[str] = set()
    for person in _persons_named(root, want, thresh):
        for fact in person.facts:
            for c in fact.citations:
                if source_matches(c.source_id):
                    out |= _scans_in(c.page or "") | _scans_in(c.note or "")
        for m in getattr(person, "media", None) or []:
            mm = _MEDIA_RE.search(str(getattr(m, "path", "") or ""))
            if mm and spr and mm.group(1) == spr:
                out.add(mm.group(2).lower())
    return out


def as_dict(rep: Report) -> dict[str, Any]:
    return {"key": rep.key, "shifra": rep.shifra, "query": rep.query,
            "measured": rep.measured, "why": rep.why,
            "eye": rep.eye, "canon": rep.canon, "denominator": rep.denom,
            "found": rep.found, "found_pct": rep.pct(rep.found),
            "shown": rep.shown, "shown_pct": rep.pct(rep.shown),
            "missed": rep.missed, "found_not_shown": rep.found_not_shown}
