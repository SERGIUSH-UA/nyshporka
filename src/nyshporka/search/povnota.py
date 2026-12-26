"""Повнота справи: скільки її кадрів прочитано проти розміру справи на FamilySearch.

🔴 Реєстр справ і журнал пошуку міряють прочитане від НАШИХ кадрів: справа
«прочитана», щойно під її ключем є прогін, а знаменник — сторінки цього прогону.
Справу, взяту вирізкою (кілька сіл зведеної книги під інше замовлення), обидва
бачать цілою: «53 з 53». 08.12.2026 так пошук дяка с. Бранешти по ANRM 211-1
відповідав «не знайшлось» за 1827–1833 роки, хоча з книг тих років прочитано
вирізки (211-1-43 — 53 кадри з 816, 211-1-49 — 61 з 1029, 211-1-54 — 34 з 1079), а
обхід «Рання Бессарабія» з тієї ж причини взяв із плівок 042 і 047 лише «решту».

Тут розмір справи береться з джерела, яке про нашу теку не знає:

1. реєстр опису фонду (`fs_frames`, `commons_pages` — `fonds.registry.expected_frames`);
2. знімок розмірів груп каталогу FS простору — `data/cases/rozmir_fs.json`
   (`{"keys": {ключ: {"frames": N, "groups": [...]}}}`; Майстерня пише його зі
   своїх знімків каталогу);
3. групи каталогу FS з паспортів скачаних плівок (`catalog_groups`: перший і
   останній кадр групи на плівці).

Прочитане — найповніший прогін під ключем справи (голоси читають ті самі кадри)
АБО кадри групи цієї справи, прочитані прогоном плівки, що її несе. Беремо більше
з двох, а не суму: вирізка й плівка часто читали ті самі кадри, і сума видала б
вирізку за цілу справу — саме ту помилку, заради якої модуль існує.

Три стани, і «невідомо» ніколи не друкується як «цілком»: `full` (≥ 90 %),
`part` (вирізка: N з M), `unknown` (розміру справи жодне джерело не знає).
"""

from __future__ import annotations

import contextlib
import json
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

#: та сама межа, що й для недовантаженої справи в реєстрі опису
#: (`fonds.registry._PARTIAL_RATIO`): технічні кадри й порожні звороти — норма.
RATIO = 0.9

#: файл розмірів груп каталогу FS у просторі (від кореня Майстерні)
ROZMIR = Path("data") / "cases" / "rozmir_fs.json"

_FRAME_RE = re.compile(r"(\d+)")


def _frame_no(stem: str) -> int:
    """Номер кадру плівки з імені сторінки прогону плівки: `0467` → 467.

    Ім'я сторінки теки плівки — номер кадру FS (`fs get` нумерує з 1), крім тек зі
    зсувом (`cases.filmno`); для склеєних тек (`0064_005598038_1038`) — останнє
    число, кадр плівки.
    """
    nums = _FRAME_RE.findall(stem or "")
    return int(nums[-1]) if nums else 0


def _rozmir() -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    """(ключ → {frames, groups[{dgs, frames}], multi}, плівка → кадрів усіх її груп)."""
    from nyshporka.core.workspace import workspace

    p = workspace().hub / ROZMIR
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, {}
    if not isinstance(d, dict):
        return {}, {}
    rk, rf = d.get("keys"), d.get("films")
    keys: dict[str, dict[str, Any]] = rk if isinstance(rk, dict) else {}
    films: dict[str, Any] = rf if isinstance(rf, dict) else {}
    return keys, {str(k).zfill(9): int(v or 0) for k, v in films.items()}


_FILM_DIR = re.compile(r"film-?0*(\d{6,9})", re.I)


def _store_pages() -> tuple[dict[str, int], dict[str, int]]:
    """Один прохід по прогонах стору: (ключ справи → найбільше сторінок прогону, що
    НЕ є текою плівки; плівка (DGS, 9 знаків) → найбільше сторінок прогону її теки).

    Теку плівки з ключа справи виключено: реєстр приписує плівку справі за шифрою
    паспорта (film-005598042 → 211-1-43), і та сама плівка потрапила б у
    прочитане двічі — під ключем і як група на плівці.
    """
    from nyshporka.search import store as ST

    if not ST.exists():
        return {}, {}
    by_key: dict[str, int] = {}
    by_film: dict[str, int] = {}
    conn = ST.connect(readonly=True)
    try:
        for ck, cd, n in conn.execute("select case_key, case_dir, pages from runs"):
            m = _FILM_DIR.search(Path(str(cd or "").replace("\\", "/")).name)
            if m:
                d = m.group(1).zfill(9)
                by_film[d] = max(by_film.get(d, 0), int(n or 0))
            elif ck:
                by_key[str(ck)] = max(by_key.get(str(ck), 0), int(n or 0))
    finally:
        conn.close()
    return by_key, by_film


def _registry_want(keys: set[str]) -> dict[str, tuple[int, str]]:
    """ключ → (кадрів, джерело) з реєстрів опису фондів, що є в просторі."""
    from nyshporka.core import casekey
    from nyshporka.fonds import registry as REG

    out: dict[str, tuple[int, str]] = {}
    fonds: dict[str, list[dict[str, Any]]] = {}
    for k in keys:
        ck = casekey.parse(k)
        if not ck:
            continue
        fid = f"{ck.repo.lower()}_{ck.fond}"
        if fid not in fonds:
            rows: list[dict[str, Any]] = []
            with contextlib.suppress(Exception):
                if REG.has_registry(fid):
                    rows = REG.load_rows(fid)
            fonds[fid] = rows
        for r in fonds[fid]:
            if (casekey.norm_part(r.get("opys")) == ck.opys
                    and casekey.norm_part(r.get("spr")) == ck.spr):
                n = REG.expected_frames(r)
                if n:
                    out[k] = (n, "реєстр опису")
                break
    return out


def _film_groups(keys: set[str]) -> dict[str, list[dict[str, Any]]]:
    """ключ → групи каталогу на скачаних плівках: [{dir, first, last}]."""
    from nyshporka.cases import owners as OW
    from nyshporka.search import film_rest as FR

    out: dict[str, list[dict[str, Any]]] = {}
    try:
        idx = OW.index()
    except Exception:
        return out
    for real, rec in idx.folders.items():
        cat = rec.get("catalog") or []
        if not cat:
            continue
        repo = str(rec.get("repo") or "") or (str(rec.get("shifra") or "").split() or [""])[0].upper()
        for g in cat:
            if FR.multi_volume(str(g.get("ref") or "")):
                continue    # «37 (cont.)-39»: чий це кадр, група не каже
            k = FR._norm_key(FR._ref_key(repo, str(g.get("ref") or "")))
            if k in keys and int(g.get("last") or 0) >= int(g.get("first") or 0) > 0:
                out.setdefault(k, []).append({"dir": str(rec.get("path") or real),
                                              "first": int(g["first"]), "last": int(g["last"]),
                                              "shift": rec.get("shift")})
    return out


def _film_read(groups: list[dict[str, Any]]) -> int:
    """Скільки кадрів груп прочитано прогонами тек плівок (найповніший голос на теку)."""
    from nyshporka.cases import filmno as FN
    from nyshporka.search import film_rest as FR

    if not groups or not ST_exists():
        return 0
    from nyshporka.search import store as ST

    conn = ST.connect(readonly=True)
    try:
        runs = conn.execute("select id, case_dir from runs").fetchall()
        total = 0
        by_dir: dict[str, list[dict[str, Any]]] = {}
        for g in groups:
            by_dir.setdefault(FR._base(g["dir"]), []).append(g)
        for base, gs in by_dir.items():
            best = 0
            for rid, cd in runs:
                if FR._base(str(cd or "")) != base:
                    continue
                # Групи каталогу лічать кадри плівки, сторінки названо файлами теки.
                frames = {FN.film_no(_frame_no(str(s)), gs[0].get("shift")) for (s,) in
                          conn.execute("select stem from pages where run_id=?", (rid,))}
                got = sum(1 for g in gs for f in frames - {None}
                          if g["first"] <= f <= g["last"])
                best = max(best, got)
            total += best
        return total
    finally:
        conn.close()


def ST_exists() -> bool:
    from nyshporka.search import store as ST

    return bool(ST.exists())


def povnota(keys: Iterable[str], got_case: dict[str, int] | None = None
            ) -> dict[str, dict[str, Any]]:
    """ключ → {want, src, got, got_case, got_film, state}.

    `got_case` — прочитане під ключем справи (`htr_pages_max` реєстру справ), якщо
    викликач його вже має; інакше 0. Помилка будь-якого джерела — `unknown`, а не
    виняток: пересторога не має валити пошук.
    """
    from nyshporka.search import film_rest as FR

    ks = {FR._norm_key(str(k)) for k in keys if k}
    if not ks:
        return {}
    got_case = {FR._norm_key(k): int(v or 0) for k, v in (got_case or {}).items()}
    want: dict[str, tuple[int, str]] = {}
    with contextlib.suppress(Exception):
        want.update(_registry_want(ks))
    roz, films = _rozmir()
    # том, частина якого лежить у групі на кілька томів («37 (cont.)-39»): відомий розмір
    # неповний, тож «цілком» про нього сказати не можна — лише «невідомо» або «вирізка»
    multi = {k for k in ks if isinstance(roz.get(k), dict) and roz[k].get("multi")}
    for k in ks:
        if k not in want and isinstance(roz.get(k), dict):
            with contextlib.suppress(TypeError, ValueError):
                n = int(roz[k].get("frames") or 0)
                if n > 0:
                    want[k] = (n, "каталог FS")
    groups: dict[str, list[dict[str, Any]]] = {}
    with contextlib.suppress(Exception):
        groups = _film_groups(ks)
    for k, gs in groups.items():
        if k not in want:
            want[k] = (sum(g["last"] - g["first"] + 1 for g in gs), "групи FS на плівках")
    kpages: dict[str, int] = {}
    fpages: dict[str, int] = {}
    with contextlib.suppress(Exception):
        kpages, fpages = _store_pages()
    out: dict[str, dict[str, Any]] = {}
    for k in ks:
        gf = 0
        with contextlib.suppress(Exception):
            gf = _film_read(groups.get(k) or [])
        # під ключем справи — зі стору без тек плівок; викликачеве число — лише коли
        # справи в сторі немає (ще не внесена)
        gc = kpages[k] if k in kpages else got_case.get(k, 0)
        # Групи справи на плівках без меж кадрів у паспорті (каталог FS їх не дає):
        # плівку прочитано цілком — група прочитана вся (нижня межа); ні — прочитано
        # щонайбільше стільки, скільки сторінок має прогін плівки (верхня межа).
        lo = hi = 0
        for g in (roz.get(k) or {}).get("groups") or [] if isinstance(roz.get(k), dict) else []:
            d = str(g.get("dgs") or "").strip().zfill(9)
            gn = int(g.get("frames") or 0)
            p_, tot = fpages.get(d, 0), films.get(d, 0)
            if tot and p_ >= tot * RATIO:
                lo += gn
                hi += gn
            else:
                hi += min(gn, p_)
        got = max(gc, gf, lo)
        top = max(got, gc + max(gf, hi))
        n, src = want.get(k, (0, ""))
        if not n:
            state = "unknown"
        elif got >= n * RATIO:
            state = "unknown" if k in multi else "full"
        elif top < n * RATIO:
            state = "part"
        else:
            state = "unknown"   # плівку прочитано частково, і чиї саме кадри — не знати
        out[k] = {"want": n or None, "src": src, "got": got, "got_max": top, "got_case": gc,
                  "got_film": max(gf, lo), "state": state, "multi": k in multi}
    return out


def for_scope(scope: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Повнота справ області пошуку (`htr_store.runs_for_scope`); не справи — порожньо.

    Прочитане під ключем — найповніший прогін області з цим ключем (голоси
    читають ті самі кадри).
    """
    if scope.get("kind") not in ("case", "cases"):
        return {}
    keys = {str(k) for k in scope.get("keys") or [] if k}
    if scope.get("key"):
        keys.add(str(scope["key"]))
    got: dict[str, int] = {}
    for r in scope.get("rows") or []:
        # `case_key` рядка — у формі шифри («ANRM 211-1-497»), яку `casekey.parse` не
        # бере; канонічний ключ — `case_canon`
        k = str(r.get("case_canon") or r.get("case_key") or "").strip()
        if k:
            got[k] = max(got.get(k, 0), int(r.get("pages_done") or 0))
    return povnota(keys, got)


def _got(v: dict[str, Any]) -> str:
    """«53» або «53…516»: верхня межа, коли плівку прочитано частково."""
    top = int(v.get("got_max") or 0)
    got = int(v.get("got") or 0)
    hi = min(top, int(v.get("want") or top))
    return str(got) if v.get("state") == "full" or hi <= got else f"{got}…{hi}"


def cell(v: dict[str, Any] | None) -> str:
    """Клітинка «за FS»: «93/93», «✂ 61/1029», «? 373…735/735», «? 330/330+» (том
    частково лежить у групі на кілька томів — справжній розмір більший)."""
    if not v:
        return "—"
    if not v.get("want"):
        return "?"
    plus = "+" if v.get("multi") else ""
    mark = {"part": "✂ ", "unknown": "? "}.get(str(v.get("state")), "")
    return f"{mark}{_got(v)}/{v['want']}{plus}"


def note(pv: dict[str, dict[str, Any]], scope: str = "", *, limit: int = 6) -> str:
    """Один рядок журналу пошуку — лише коли в області є вирізки; інакше порожньо."""
    part = sorted(((k, v) for k, v in pv.items() if v.get("state") == "part"),
                  key=lambda kv: kv[1]["got"] / max(1, kv[1]["want"] or 1))
    if not part:
        return ""
    got = sum(v["got"] for _k, v in part)
    want = sum(int(v["want"] or 0) for _k, v in part)
    show = ", ".join(f"{k} {_got(v)}/{v['want']}" for k, v in part[:limit])
    more = f" … ще {len(part) - limit}" if len(part) > limit else ""
    where = f" --case \"{scope}\"" if scope else ""
    return (f"вирізки в області ({len(part)}): за розміром справ на FS прочитано {got} з "
            f"{want} кадрів, на решті кадрів пошук не йшов — {show}{more}. Перелік — "
            f"`nysh text coverage --vyrizky{where}`")
