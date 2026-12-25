r"""Прив'язка прогону до справи — чотири канали, перший успішний виграє.

🔴 Навіщо це окремий модуль, а не `join` по полю: **66 зі 189 HTR-прогонів не мають
робочого `case_dir`**. Хмарний прогін пише в мету шлях орендованого боксу
(`/tmp/htrcase/pages_dl` — 40+ прогонів), тимчасову теку стейджингу або
junction, який `dejunction()` не покриває. Тобто
третина всього декоду проєкту сьогодні «нічия», і без резолвера реєстр показав би
її як «декоду не було».

🔴 Ім'я прогону розбирається звіркою З бібліотекою, а не вгадуванням архіву. Прямо
поруч є ціна помилки: `clan_hunt.parse_case` вгадує ДАВО за формою імені, і дев'ять
справ ДАХмО ф.241 (`010241-01-00886`) записані в його реєстрі як ф.904 оп.24 —
звірка з каноном для них іде по неіснуючій справі, а нуль від бага не відрізнити
від чесного нуля. Тут кандидат приймається, лише якщо така справа **є в бібліотеці**
і збіг однозначний.
"""
from __future__ import annotations

import functools
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Generic, TypeVar

from nyshporka.cases.model import RunLink
from nyshporka.core import casekey
from nyshporka.core import legacy_key as legacy
from nyshporka.core.workspace import workspace
from nyshporka.library import (
    _archium_parse,
    default_opys,
    dejunction,
    load_library,
    parse_case_code,
)
from nyshporka.utils.atomic import CorruptFileError, read_json, write_json

_T = TypeVar("_T")


def overrides_path() -> Path:
    """Ручні прив'язки прогонів до справ — Майстерня."""
    return workspace().cases / "overrides.json"


class _ByOverridesPath(Generic[_T]):
    """Кеш на один результат, що протухає, коли міняється шлях до прив'язок.

    🔴 Не `lru_cache(maxsize=1)`: той не знає, з якого простору читав. Після
    перемикання простору (інший проєкт на Майстерні, наступний тест у тому
    самому процесі) він віддавав би прив'язки попереднього — і реєстр мовчки
    отримував би чужі збірки.
    """

    def __init__(self, fn: Callable[[], _T]) -> None:
        self._fn = fn
        self._key: str | None = None
        self._value: _T | None = None
        functools.update_wrapper(self, fn)

    def __call__(self) -> _T:
        key = str(overrides_path())
        if self._key != key or self._value is None:
            self._value = self._fn()
            self._key = key
        return self._value

    def cache_clear(self) -> None:
        self._key, self._value = None, None

#: Суфікси похідних прогонів: другий голос, черга на око, рятувальний прохід,
#: проба версії. Такий прогін описує той самий матеріал, що й базовий, тож
#: прив'язка успадковується (інакше `-diak_v4` половини справ лишились би нічиї).
_DERIVED_SUFFIXES = (
    "-review", "-rescue", "-queued", "-diak_v4", "-churro", "-parseq", "-test",
    "-skryba", "-probe", "-v5probe", "-v6probe",
)
#: Хвіст-версія моделі: `-pysar_cyr_v17`, `-skryba_f792_v6`, `-v12`, `-diak_v4`.
_MODEL_TAIL_RE = re.compile(
    r"-(?:pysar[_a-z]*|skryba[_a-z0-9]*|diak[_a-z]*|v\d+[a-z]*)$", re.IGNORECASE)

#: Число з можливим літерним томом: `7029a`, `206а`. Тому не `\d+`.
_NUM_RE = re.compile(r"(\d+[a-zа-яA-ZА-Я]?)")
#: Окремий токен-номер справи: 3+ цифри й необов'язковий літерний том. Саме
#: «окремий» і «3+» рятують від випадкової цифри в імені прогону (`t1`).
_SOLO_NUM_RE = re.compile(r"\d{3,}[a-zа-яA-ZА-Я]?")
#: Фонд, записаний як `f196` / `f904_op24`.
_FOND_TOKEN_RE = re.compile(r"^f(\d+)$", re.IGNORECASE)
#: Перший токен davo-стилю: `010904` → 904, `010241` → 241 (префікс `01` + фонд).
_DAVO_HEAD_RE = re.compile(r"^0+1?0*(\d{3,4})$")
#: Рік у діапазоні архівних справ — не номер справи.
_YEAR_LO, _YEAR_HI = 1500, 2100

#: Слово-архів у імені прогону → repo-код бібліотеки. Звужує кандидатів там, де
#: номер справи сам по собі неоднозначний (`178-51-418` є і в ДАЖО, і деінде).
_REPO_HINTS = {
    "dazho": "DAZHO", "dahmo": "DAHMO", "davo": "DAVIO", "davio": "DAVIO",
    "cdiak": "CDIAK", "anrm": "ANRM", "daoo": "DAOO", "kostel": "KOSTEL",
    "csamm": "CSAMM",
}
#: Жанрові префікси — не архіви й не номери: `spov1846`, `met1810`, `rev1854`.
_GENRE_PREFIXES = ("spov", "met", "rev", "rec", "posim", "kazky", "sud", "klir")

#: Сила опису справи — чим вона вища, тим більше про справу знає не лише ім'я теки.
#: Використовується для розв'язання дублікатів ключа (див. `LibraryIndex._pick`).
_DESC_RANK = {
    "canonical": 100, "davo_catalog": 90, "catalog_md": 90, "klirovi_index": 85,
    "source_json": 80, "meta_json": 75, "archium_catalog": 70, "fs_titleread": 65,
    "wikisource": 60, "opys_tsv": 50, "fs_master": 40, "code": 0,
}


def _norm(v: str | None) -> str | None:
    """`00114` → `114`, `7029A` → `7029a`. Порожнє → None."""
    if v is None:
        return None
    s = str(v).strip().lower().lstrip("0")
    return s or ("0" if str(v).strip() else None)


@dataclass(frozen=True)
class _Cand:
    """Кандидат-шифра, здобутий з імені прогону."""

    fond: str
    spr: str
    opys: str | None = None
    repo: str | None = None


class LibraryIndex:
    """Індекси бібліотеки для звірки кандидатів (fond/opys/spr, шлях, ключ)."""

    def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
        self._moves: dict[str, str] | None = None
        self.rows = rows if rows is not None else load_library()
        self.by_key: dict[str, dict[str, Any]] = {}
        self.by_path: dict[str, str] = {}
        self._by_fos: dict[tuple[Any, ...], list[str]] = defaultdict(list)
        self._by_fs: dict[tuple[Any, ...], list[str]] = defaultdict(list)
        self._by_spr: dict[str, list[str]] = defaultdict(list)
        for e in self.rows:
            key = e.get("key")
            if not key:
                continue
            self.by_key[key] = e
            for p in (e.get("path"), e.get("raw_path"), *(e.get("extra_paths") or [])):
                if p:
                    self.by_path[str(p).replace("\\", "/").rstrip("/")] = key
            fond, opys, spr = (_norm(e.get("fond")), _norm(e.get("opys")),
                               _norm(e.get("spr")))
            if not (fond and spr):
                continue
            if opys:
                self._by_fos[(fond, opys, spr)].append(key)
            self._by_fs[(fond, spr)].append(key)
            self._by_spr[spr].append(key)

    def _pick(self, keys: list[str], repo: str | None) -> str | None:
        """Однозначний ключ зі списку кандидатів (з урахуванням підказки архіву).

        🔴 Один номер справи законно трапляється у двох записах бібліотеки, і не
        завжди це різні справи: тека зменшених копій `data/raw/dahmo_315_small/`
        тримає входи для хмари з чужих фондів (`m357-1-23`, `m904-24-25`), а slug
        теки каже «DAHMO/315». Наслідок — фантом `DAHMO/357/23` поруч зі справжньою
        `DAVO/357/23` (канон, з назвою), і обидві мають ті самі 323 кадри.
        Тому при кількох кандидатах виграє **сильніший опис**: фантом завжди
        `desc_source="code"`, бо про нього не знає ніхто, крім імені теки.
        Рівна сила — свідомо None: краще нерозв'язане, ніж навмання обране.
        """
        if repo:
            keys = [k for k in keys if (self.by_key[k].get("repo") or "") == repo] or keys
        uniq = sorted(set(keys))
        if len(uniq) == 1:
            return uniq[0]
        if not uniq:
            return None
        ranked = sorted(uniq, key=lambda k: (
            -_DESC_RANK.get(self.by_key[k].get("desc_source") or "code", 0),
            -int(self.by_key[k].get("frames") or 0), k))
        best, second = ranked[0], ranked[1]
        if _DESC_RANK.get(self.by_key[best].get("desc_source") or "code", 0) > \
                _DESC_RANK.get(self.by_key[second].get("desc_source") or "code", 0):
            return best
        return None

    def lookup(self, cand: _Cand) -> str | None:
        """Кандидат → key справи, лише якщо збіг однозначний."""
        if cand.opys:
            hit = self._pick(self._by_fos.get((cand.fond, cand.opys, cand.spr), []),
                             cand.repo)
            if hit:
                return hit
        return self._pick(self._by_fs.get((cand.fond, cand.spr), []), cand.repo)

    def lookup_spr(self, spr: str, repo: str | None = None) -> str | None:
        """Лише номер справи (`spov1846-7864`) — приймаємо, якщо в усій бібліотеці один."""
        return self._pick(self._by_spr.get(spr, []), repo)

    def moves(self) -> dict[str, str]:
        """Карта переїзду ключів простору — раз на індекс (на збірку реєстру)."""
        got: dict[str, str] | None = getattr(self, "_moves", None)
        if got is None:
            try:
                got = legacy.moves()
            except Exception:
                got = {}
            self._moves = got
        return got

    def canonical(self, key: str) -> str | None:
        """Ключ (новий чи старий) → ключ бібліотеки, або None.

        Суворіше за `lookup`, бо тут ключ уже названий, а не вгаданий з імені:
        архів мусить збігтися, а названий опис — бути тим самим або невідомим
        у бібліотеці. Інакше `DAVIO/904/24/25` тихо став би справою 25 іншого
        опису того самого фонду. Старий ключ (до 0.22) іде через карту
        переїзду; лише справу, якої карта не знає, шукаємо за полями.
        """
        if not key:
            return None
        if key in self.by_key:
            return key
        ck = casekey.parse(key)
        if ck is not None:
            if ck.bundle:
                return None                 # збірка — ключ не нормалізується
            repo, f, o, s = ck.repo, ck.fond, (ck.opys if ck.opys_known else ""), ck.spr
        else:
            moved = legacy.translate(key)
            if moved:
                return moved if moved in self.by_key else None
            old = casekey.parse_legacy(key)
            if not old or old[0] == "?":
                return None
            repo, f, o, s = old[0], old[1], old[2] or "", old[3]
        f, o, s = _norm(f) or "", _norm(o) or "", _norm(s) or ""
        if not (f and s):
            return None

        def same_repo(keys: list[str]) -> list[str]:
            return [k for k in keys if (self.by_key[k].get("repo") or "") == repo]

        want = o or _norm(default_opys(repo, f))
        if want:
            hit = self._pick(same_repo(self._by_fos.get((f, want, s), [])), repo)
            if hit:
                return hit
        keys = same_repo(self._by_fs.get((f, s), []))
        if o:
            loose = [k for k in keys if not _norm(self.by_key[k].get("opys"))]
            return self._pick(loose, repo)
        # 🔴 Опису не названо, а в бібліотеці кілька справ цього номера в різних
        # описах — це РІЗНІ книги (ANRM 211-1-140 і 211-3-140), не дублікати.
        # «Сильніший опис» тут приписав би прогін чужій справі.
        if len({_norm(self.by_key[k].get("opys")) for k in keys}) > 1:
            return None
        return self._pick(keys, repo)


@_ByOverridesPath
def load_overrides() -> dict[str, Any]:
    """Ручні рішення реєстру (git). Найвищий пріоритет — це рішення людини.

    Дві секції. `runs` — пряма прив'язка прогону до справи там, де автомат не може
    (ім'я `spov1846-parish56` несе номер парафії, і автомат прийняв би 56 за номер
    справи). `bundles` — одиниці роботи, які архівною справою не є: прогін `fuzovka`
    покриває ~100 вирізок із різних справ ф.211, зібраних за селом, тож прив'язка
    до однієї справи була б вигадкою, а викидання сховало б 3390 сторінок декоду.

    🔴 Побитий файл кидає `CorruptFileError`, а не порожньо. Цей файл правлять
    текстовим редактором (так написано двома абзацами нижче, у `bind_run`), тож
    зайва кома — очікуваний стан, а не екзотика. Читач, що на ній віддавав `{}`,
    у парі з `bind_run` («прочитати → додати ключ → записати») стирав усі
    попередні прив'язки й усі `bundles` на першому ж записі.
    """
    data = read_json(overrides_path(), default={})
    if not isinstance(data, dict):
        raise CorruptFileError(overrides_path(), "у корені не об'єкт")
    return dict(data)


@_ByOverridesPath
def _run_overrides() -> dict[str, dict[str, Any]]:
    """ім'я прогону → рішення (з обох секцій; `bundles.runs` розгортається)."""
    data = load_overrides()
    out: dict[str, dict[str, Any]] = dict(data.get("runs") or {})
    for key, b in (data.get("bundles") or {}).items():
        for run in b.get("runs") or []:
            out.setdefault(run, {"key": key, "why": b.get("label") or ""})
    return out


def _stored_key_ok(key: str) -> bool:
    """Чи записаний у прив'язці ключ має будову ключа справи.

    Лише будова, без бібліотеки: ключ нової форми (і збірка), старий ключ до
    0.22, який переводить карта переїзду, і ключ друкованого видання.
    """
    from nyshporka import vydannia

    return bool(casekey.parse(key) or casekey.is_legacy(key) or vydannia.parse(key))


def run_binds() -> tuple[dict[str, str | None], dict[str, str]]:
    """Ручні прив'язки: (придатні: ім'я → ключ або None, побиті: ім'я → що записано).

    `None` серед придатних — прогін свідомо зроблено нічиїм (`key: null`).

    🔴 Побита прив'язка не перебиває мету прогону. 12.10.2026 у `overrides.json`
    лягло «ДАХО 31-141-139» замість `DAHO/31/141/139`: як рішення людини воно
    стояло першим, перекрило правильний `case_key` з `_htr_meta.json`, і після
    перебудови прочитана справа значилась непрочитаною — без жодного слова.
    Такий рядок тепер пропускається, а реєстр і `cases bind` про нього кажуть.
    """
    src = _run_overrides()
    # Резолвер питає це на кожен прогін реєстру. Розбір перераховується лише
    # тоді, коли `_run_overrides` віддав новий об'єкт, тобто після його
    # `cache_clear` — і тому окремого скидання, яке хтось забуде, тут немає.
    if _BINDS_MEMO and _BINDS_MEMO[0][0] is src:
        return _BINDS_MEMO[0][1]
    good: dict[str, str | None] = {}
    broken: dict[str, str] = {}
    for name, ov in src.items():
        raw = str(ov.get("key") or "").strip()
        if not raw:
            good[name] = None
        elif _stored_key_ok(raw):
            good[name] = raw
        else:
            broken[name] = raw
    _BINDS_MEMO[:] = [(src, (good, broken))]
    return good, broken


_BINDS_MEMO: list[tuple[dict[str, dict[str, Any]], tuple[dict[str, str | None], dict[str, str]]]] = []


def broken_binds() -> list[dict[str, str]]:
    """Побиті прив'язки з підказкою, яким ключем їх виправити (якщо вгадується)."""
    out = []
    for name, raw in sorted(run_binds()[1].items()):
        fixed, _ = normalize_key(raw)
        out.append({"run": name, "key": raw, "fix": fixed or ""})
    return out


def broken_binds_report() -> list[str]:
    """Рядки попередження для людини: що побито і якою командою виправити."""
    lines = []
    for b in broken_binds():
        fix = (f"nysh cases bind {b['run']} {b['fix']} --why …" if b["fix"]
               else f"nysh cases bind {b['run']} <АРХІВ/фонд/опис/справа> --why …")
        lines.append(f"⚠ прив'язка прогону {b['run']} → «{b['key']}» негодяща (не ключ "
                     f"справи) і пропущена — справа береться з мети прогону. "
                     f"Виправити: {fix}")
    return lines


def normalize_key(value: str) -> tuple[str | None, str]:
    """Ключ, як його назвала людина → (ключ нової форми або None, чому None).

    Розуміє ключ (`DAHO/31/141/139`), старий ключ до 0.22, ключ видання
    (`VYD/PEV/1880`) і шифру людським записом через ту саму адресу, що й пошук
    (`ДАХО 31-141-139`, `ДАХмО ф.315 оп.1 спр.8433`). Шифра без архіву ключем
    не стає: той самий фонд-опис-справа є в багатьох архівах.
    """
    from nyshporka import vydannia
    from nyshporka.library import parse_address

    s = str(value or "").strip()
    if not s:
        return None, "ключ справи порожній"
    vyd = vydannia.parse(s)
    if vyd:
        return vydannia.key(*vyd), ""
    ck = casekey.parse(s)
    if ck is not None:
        return legacy.current_key(ck.key), ""
    if casekey.is_legacy(s):
        new = legacy.current_key(s)
        if casekey.parse(new):
            return new, ""
        return None, f"старий ключ «{s}» не переводиться на нову форму"
    addr = parse_address(s)
    if addr is not None:
        if not addr.repo:
            what = f"архів «{addr.repo_word}» не впізнано" if addr.repo_word \
                else "архів не названо"
            return None, (f"{what} — назвіть ключем: "
                          f"<АРХІВ>/{addr.fond}/{addr.opys}/{addr.spr}")
        made = casekey.make(addr.repo, addr.fond, addr.opys, addr.spr)
        if made:
            return made, ""
    return None, (f"«{s}» не є ключем справи: потрібна форма АРХІВ/фонд/опис/справа, "
                  f"наприклад DAHMO/315/1/8433")


def bundles() -> dict[str, dict[str, Any]]:
    """Оголошені збірки: ключ → опис (для рядків реєстру, яких немає в бібліотеці)."""
    return dict(load_overrides().get("bundles") or {})


def set_aside() -> dict[str, dict[str, Any]]:
    """Теки, відкладені дослідником як «не справа»: шлях → `{why, at}`.

    🔴 Книга, газета, корпус для навчання — матеріал, якому архівної шифри не
    буде ніколи. Без цього рішення вони вічно стояли серед «нових тек» поруч
    із тим, що справді чекає опису (холодний прохід 07.10.2026: ~120 випусків
    однієї газети), і список переставав бути переліком справ до роботи.
    Рішення людини, тож живе тут, поруч зі збірками й прив'язками прогонів, і
    перебудова реєстру його не змиває. Шлях — тека або її батьківська тека:
    відкладене ціле накриває й те, що в ньому з'явиться потім.
    """
    return dict(load_overrides().get("set_aside") or {})


def aside_for(rel: str, aside: dict[str, Any]) -> tuple[str, str] | None:
    """Чи відкладено теку `rel` (саму або під відкладеною) → (ключ, причина)."""
    for p, v in aside.items():
        base = str(p).rstrip("/")
        if rel == base or rel.startswith(base + "/"):
            why = str((v or {}).get("why") or "") if isinstance(v, dict) else ""
            return base, why
    return None


def put_aside(paths: list[str], why: str = "", *, undo: bool = False) -> dict[str, Any]:
    """Відкласти теки як «не справа» або повернути їх до нових тек."""
    import datetime as _dt

    data = dict(load_overrides())
    aside = dict(data.get("set_aside") or {})
    for p in paths:
        key = str(p).rstrip("/")
        if undo:
            aside.pop(key, None)
        else:
            aside[key] = {"why": why, "at": _dt.date.today().isoformat()}
    if aside:
        data["set_aside"] = aside
    else:
        data.pop("set_aside", None)
    write_json(overrides_path(), data, indent=1)
    load_overrides.cache_clear()
    _run_overrides.cache_clear()
    return {"paths": [str(p).rstrip("/") for p in paths], "undo": undo,
            "path": str(overrides_path())}


def bind_run(run: str, key: str, why: str = "", *, force: bool = False) -> dict[str, Any]:
    """Прив'язати прогін до справи руками — і записати чому.

    🔴 Досі це можна було зробити лише текстовим редактором у
    `data/cases/overrides.json`, а підказку про сам файл друкував `cases
    orphans`. Тобто найчастіший ремонт («прогін не зводиться до справи, бо в
    меті шлях орендованого боксу») вимагав від людини знати розкладку
    внутрішнього файлу — і саме тому третина декоду лишалась «нічиєю».

    `why` не косметика: рішення людини сильніше за будь-який автомат, тож через
    півроку має бути видно, на чому воно стояло. Порожнє поле тут — та сама
    вигадка, що й прив'язка без підстави.

    🔴 Саме тому, що це рішення найсильніше, записується лише ключ справи. Шифра
    людським записом зводиться до ключа (`ДАХО 31-141-139` → `DAHO/31/141/139`),
    а те, що ключем не стає, відхиляється. Доти рядок ішов у файл як є,
    перекривав правильний ключ мети, і прочитана справа ставала непрочитаною
    (12.10.2026). Ключ, якого немає в бібліотеці, теж відхиляється — описка в
    номері дала б ту саму тиху підміну; `force` — для справи, ще не заведеної.
    """
    if not run or "/" in run or "\\" in run:
        raise ValueError(f"ім'я прогону негодяще: {run!r}")
    if not key or not str(key).strip():
        raise ValueError("ключ справи обов'язковий")
    casekey.require_current("прив'язка прогону до справи")
    from nyshporka import vydannia

    # Побитий файл прив'язок — перша відмова: з ним не записати жодного ключа.
    data = dict(load_overrides())
    asked = str(key).strip()
    got, why_not = normalize_key(asked)
    if got is None:
        raise ValueError(f"прив'язку не записано: {why_not}")
    in_library = True
    if not vydannia.parse(got):
        idx = LibraryIndex()
        lib = got if got in idx.by_key else idx.canonical(got)
        if lib:
            got = lib
        elif force:
            in_library = False
        else:
            raise ValueError(
                f"справи {got} у бібліотеці немає — перевірте архів і номери. Якщо "
                f"справу ще не заведено, заведіть її або прив'яжіть із --force")
    key = got
    runs = dict(data.get("runs") or {})
    runs[run] = {"key": key, **({"why": why} if why else {})}
    data["runs"] = runs
    write_json(overrides_path(), data, indent=1)
    # 🔴 Кеші скидаємо обидва. `load_overrides` і `_run_overrides` кешовані
    # `lru_cache`, тож без цього правка підхопилась би лише після рестарту
    # процесу — а людина, яка щойно прив'язала прогін, одразу тисне «показати»
    # і бачить ту саму відмову. Виглядає це як «не спрацювало».
    load_overrides.cache_clear()
    _run_overrides.cache_clear()
    return {"run": run, "key": key, "why": why, "path": str(overrides_path()),
            "asked": asked, "normalized": asked != key, "in_library": in_library}


def _tokens(name: str) -> list[str]:
    return [t for t in re.split(r"[-_\s]+", name.strip()) if t]


def _repo_hint(tokens: list[str]) -> str | None:
    for t in tokens:
        hit = _REPO_HINTS.get(t.lower())
        if hit:
            return hit
    return None


def _numbers(tokens: list[str]) -> list[str]:
    """Числа-кандидати з токенів; рік, приліплений до жанру, відкидається.

    `spov1846-7864` → ['7864']: 1846 сидить у жанровому префіксі й означає рік
    книги, а не номер справи. `196-1-5953` → ['196','1','5953'].
    """
    out: list[str] = []
    for t in tokens:
        low = t.lower()
        fm = _FOND_TOKEN_RE.match(low)
        if fm:                                   # `f196` — це фонд
            out.append(_norm(fm.group(1)) or "")
            continue
        glued = any(low.startswith(p) for p in _GENRE_PREFIXES) and not low.isdigit()
        for m in _NUM_RE.finditer(t):
            raw = m.group(1)
            digits = re.sub(r"\D", "", raw)
            if glued and digits.isdigit() and _YEAR_LO <= int(digits) <= _YEAR_HI:
                continue                          # рік у жанровому префіксі
            head = _DAVO_HEAD_RE.match(raw)
            if head and len(raw) >= 5:
                out.append(_norm(head.group(1)) or "")
            else:
                out.append(_norm(raw) or "")
    return [x for x in out if x]


def _strip_all_tails(name: str) -> str:
    """Зняти всі хвости голосу й версії: `…-diak_v4-review` → `…`.

    🔴 Хвіст моделі — це не число справи, і плутати їх не можна. `bershad-678-64`
    розбиралось правильно, а `bershad-678-64-diak_v4` давало числа
    `['678','64','4']`, трійка (678, 64, 4) не знаходилась, і `lookup` падав на
    пару **(678, 4)** — тобто другий голос усіх чотирьох бершадських справ
    прив'язувався до чужої справи 678-1-4 (титульна заглушка на 3 кадри).
    Помилка тиха за побудовою: реєстр показував справу «прогнано одним
    голосом», а другий голос — під чужим шифром.

    Знімаємо ітеративно, бо хвости складаються (`-skryba-test`, `-parseq`).
    """
    cur = name
    for _ in range(4):
        nxt = _strip_derived(cur)
        if not nxt or nxt == cur:
            break
        cur = nxt
    return cur


def name_candidates(name: str) -> list[_Cand]:
    """Ім'я прогону → впорядковані кандидати-шифри (спершу точніші)."""
    tokens = _tokens(_strip_all_tails(name))
    repo = _repo_hint(tokens)
    nums = _numbers(tokens)
    cands: list[_Cand] = []
    # трійки fond-opys-spr: `178-51-418`, `685-3-104`, `010904-24-00214`
    for i in range(len(nums) - 2):
        cands.append(_Cand(fond=nums[i], opys=nums[i + 1], spr=nums[i + 2], repo=repo))
    # пари fond-spr: `315-8059`, `904-25`
    for i in range(len(nums) - 1):
        cands.append(_Cand(fond=nums[i], spr=nums[i + 1], repo=repo))
    return cands


def _strip_derived(name: str) -> str | None:
    """Ім'я базового прогону для похідного (`…-diak_v4` → `…`). None якщо не похідний."""
    for suf in _DERIVED_SUFFIXES:
        if name.endswith(suf) and len(name) > len(suf):
            return name[: -len(suf)]
    stripped = _MODEL_TAIL_RE.sub("", name)
    return stripped if stripped != name and stripped else None


#: Тека-слug `<архів>_<фонд>` із необов'язковим суфіксом: `dahmo_315_pages`
#: (посторінковий рендер PDF), `dahmo_315_small` (зменшені копії), `cdiak_224`.
_SLUG_SUFFIXED_RE = re.compile(r"^([a-z]+)_(\d+)(?:_[a-z]+)?$", re.IGNORECASE)
#: Номер справи в імені теки: `spr-7864`, `spr7864_parish56_1846`, `m357-1-23`.
_SPR_IN_NAME_RE = re.compile(r"(?:^|[-_])(?:spr|m)[-_]?0*(\d+[a-zа-я]?)", re.IGNORECASE)
#: Службові підтеки: кадри лежать усередині, а ім'я справи — на рівень вище
#: (`cdiak_224/spr-864/pages` — метрики М'ястківки 1752-1777).
_SERVICE_DIRS = {"pages", "images", "scans", "jpg", "jpeg", "img", "frames"}


def parse_slug_case(rel: str) -> tuple[str, str, str | None, str] | None:
    """Тека → (repo, fond, opys|None, spr) там, де `library.parse_case_path` мовчить.

    🔴 Два випадки, і обидва коштували видимості цілих фондів:
    · слуг із суфіксом — `data/raw/dahmo_315_pages/spr-7864` (3773 кадри рендеру
      сповідки 1846): бібліотека розбирає слуг лише як `<архів>_<фонд>`;
    · кадри у службовій підтеці — `data/raw/cdiak_224/spr-864/pages`: розбирається
      останній сегмент, тобто слово «pages». Саме так зникли метрики М'ястківки
      1752-1777 — найраніший зріз, який узагалі є в проєкті.
    """
    parts = [p for p in re.split(r"[\\/]+", rel.strip()) if p]
    if "raw" in parts:
        parts = parts[parts.index("raw") + 1:]
    if len(parts) < 2:
        return None
    m = _SLUG_SUFFIXED_RE.match(parts[0])
    if not m:
        return None
    repo, fond = m.group(1).upper(), _norm(m.group(2))
    # Кадри можуть лежати у службовій підтеці — тоді ім'я справи на рівень вище.
    leaf = parts[-1]
    if leaf.lower() in _SERVICE_DIRS and len(parts) > 2:
        leaf = parts[-2]
    ms = _SPR_IN_NAME_RE.search(leaf)
    if not (fond and ms):
        return None
    spr = _norm(ms.group(1))
    if not spr:
        return None
    # Ім'я може нести чужий фонд (`dahmo_315_small/m357-1-23` — це ДАВіО ф.357):
    # шифра з імені сильніша за фонд зі слуга.
    inner = re.match(r"^m(\d+)[-_](\d+)[-_](\d+)$", leaf, re.IGNORECASE)
    if inner:
        return (repo, _norm(inner.group(1)) or fond, _norm(inner.group(2)),
                _norm(inner.group(3)) or spr)
    return (repo, fond, None, spr)


def slug_case(rel: str, index: LibraryIndex) -> str | None:
    """Те саме, але одразу зведене до наявної справи бібліотеки."""
    parsed = parse_slug_case(rel)
    if not parsed:
        return None
    repo, fond, opys, spr = parsed
    return index.lookup(_Cand(fond=fond, spr=spr, opys=opys, repo=repo))


def known_path(path: str, index: LibraryIndex) -> str | None:
    """Ключ справи, чию САМЕ теку бібліотека знає. Без угадування з імені теки."""
    if not path:
        return None
    rel = str(path).replace("\\", "/").rstrip("/")
    return index.by_path.get(rel) or index.by_path.get(dejunction(path) or "")


def _from_path(path: str, index: LibraryIndex) -> str | None:
    """Шлях (rel, абсолютний, крізь junction) → key справи."""
    if not path:
        return None
    known = known_path(path, index)
    if known:
        return known
    rel = str(path).replace("\\", "/").rstrip("/")
    for cand in (dejunction(path), rel):
        if not cand:
            continue
        parsed = parse_case_code(cand)
        if parsed:
            hit = index.lookup(_Cand(fond=_norm(parsed[1]) or "", spr=_norm(parsed[3]) or "",
                                     opys=_norm(parsed[2]), repo=parsed[0]))
            if hit:
                return hit
        hit = slug_case(cand, index)
        if hit:
            return hit
    return None


def resolve_run(name: str, case_dir: str = "", index: LibraryIndex | None = None,
                _depth: int = 0, meta_key: str = "") -> RunLink:
    """Прогін → `RunLink`. `key=None` означає «не прив'язався» і це видимий стан."""
    idx = index or LibraryIndex()
    # Ключ мети буває до 0.22 — тоді він переводиться за картою переїзду.
    meta_key = legacy.current_key(meta_key) if meta_key else meta_key
    good, broken = run_binds()
    if name in good:                                     # 1) рішення людини
        ov = _run_overrides().get(name) or {}
        return RunLink(run=name, key=good[name], resolved_by="override",
                       note=ov.get("why") or ov.get("label") or "", case_dir=case_dir)
    link = _resolve_auto(name, case_dir, idx, _depth, meta_key)
    if name in broken:
        # Побита прив'язка не перебиває мету, але й не зникає мовчки: її видно в
        # нотатці рядка реєстру й у попередженні `cases build`.
        why = f"ручна прив'язка «{broken[name]}» негодяща — пропущено"
        link = replace(link, note=f"{why}; {link.note}" if link.note else why)
    return link


def _resolve_auto(name: str, case_dir: str, idx: LibraryIndex, _depth: int,
                  meta_key: str) -> RunLink:
    """Канали 2–5 резолвера: усе, крім рішення людини."""
    # Друковане видання (`VYD/<код>/<рік>`) архівною справою не є й у бібліотеці
    # його немає. Без цієї гілки розбір імені нижче бере рік із `vyd_pev_1869`
    # за номер справи й тихо приписує газету чужій справі №1869.
    from nyshporka import vydannia

    vyd = vydannia.from_run(name, meta_key)
    if vyd:
        return RunLink(run=name, key=vyd, resolved_by="vydannia", case_dir=case_dir,
                       note="друковане видання")
    # 2а) ключ мети переїхав (карта простору: та сама тека дістала інший ключ),
    # а тека прогону веде саме туди. Перевіряється ДО каналу 2: старий ключ міг
    # знову стати живою справою (з'явилась справжня книга), і прогін інакше
    # ставав її прочитанням — розходячись із пошуком (`htr_store._stale_opys`).
    if meta_key and case_dir:
        moved = idx.moves().get(meta_key)
        if moved and moved != meta_key and _from_path(case_dir, idx) == moved:
            return RunLink(run=name, key=moved, resolved_by="case_dir", case_dir=case_dir,
                           note=f"ключ мети {meta_key} переїхав → {moved}")
    # 2) ключ, записаний самим прогоном (`case_key` у меті) — його рахували там,
    # де тека справи ще була під рукою, тож він надійніший за будь-який здогад.
    # ⚠ Ключ збірки має вигляд `DAVO/904/@opys24` — «@» стоїть у третьому
    # сегменті, а не на початку рядка. Доки перевірка була `startswith("@")`,
    # проставлена в меті збірка не приймалась і прогін ішов далі на розбір
    # імені — тобто ремонт мети для збірок не діяв узагалі.
    if meta_key and (meta_key in idx.by_key or meta_key.startswith("@")
                     or "/@" in meta_key):
        return RunLink(run=name, key=meta_key, resolved_by="meta_key", case_dir=case_dir)
    # Та сама шифра в іншій формі (з описом чи без) — теж ключ мети, не здогад.
    canon = idx.canonical(meta_key) if meta_key else None
    if canon:
        return RunLink(run=name, key=canon, resolved_by="meta_key", case_dir=case_dir,
                       note=f"ключ мети {meta_key} → {canon}")
    hit = _from_path(case_dir, idx)                      # 3) шлях із мети прогону
    if hit:
        return RunLink(run=name, key=hit, resolved_by="case_dir", case_dir=case_dir)
    # 🔴 Ключ мети названо, але справи в бібліотеці немає (кадри знято, лишився
    # паспорт). Тоді здогад нижче не має права суперечити йому архівом чи
    # фондом: прогін `spr-599` з `case_key: DAHMO/315/599` інакше тихо ставав
    # справою ЦДІАК 127-1016-599 — «єдиним» номером 599 у бібліотеці — і нова,
    # ще не читана справа значилась прочитаною (виміряно 01.10.2026).
    link = _guess_run(name, case_dir, idx, _depth)
    if link.key and meta_key and not _same_fond(link.key, meta_key):
        return RunLink(run=name, key=None, resolved_by="none", case_dir=case_dir,
                       note=f"здогад {link.key} суперечить ключу мети {meta_key}, "
                            f"а його справи в бібліотеці немає")
    return link


def _same_fond(key: str, meta_key: str) -> bool:
    """Чи той самий архів і фонд у двох ключах (`DAHMO/315/1/599`, `CDIAK/127/1016/599`)."""
    def rf(k: str) -> tuple[str, str] | None:
        ck = casekey.parse(k)
        if ck is not None:
            return ck.repo, ck.fond
        old = casekey.parse_legacy(k)
        return (old[0], old[1]) if old else None
    a, b = rf(key), rf(meta_key)
    return a is None or b is None or a == b


def _guess_run(name: str, case_dir: str, idx: LibraryIndex, _depth: int) -> RunLink:
    """Кроки 3–5 резолвера: шифра в імені прогону, самотній номер, базовий прогін."""
    for cand in name_candidates(name):                   # 3) шифра в імені прогону
        hit = idx.lookup(cand)
        if hit:
            return RunLink(run=name, key=hit, resolved_by="run_name", case_dir=case_dir,
                           note=f"{cand.fond}-{cand.opys or '?'}-{cand.spr}")
    # archium-стиль `f794_spr_16736`: номер у імені — id файлу на сайті, не справа
    arch = _archium_parse(re.sub(r"^f\d+[_-]", "", name))
    if arch:
        hit = idx.lookup(_Cand(fond=_norm(arch[1]) or "", spr=_norm(arch[3]) or "",
                               opys=_norm(arch[2]), repo=arch[0]))
        if hit:
            return RunLink(run=name, key=hit, resolved_by="archium", case_dir=case_dir)
    # 4) самотній номер справи — але лише з окремого числового токена на 3+ цифри.
    # 🔴 Без цієї умови будь-яка цифра в імені ставала номером справи: тека
    # `cdiak_224/spr-864/pages` під прогоном `t1` прив'язалась до «DAVO/885/1»,
    # бо «1» з імені знайшлась у бібліотеці як єдина справа №1. Такий промах
    # гірший за нерозв'язаний прогін: він тихий і приписує чужий декод.
    tokens = _tokens(name)
    # ⚠ Літерний том — частина номера, а не сміття: `spov1816-7029a` це справа
    # 7029 том А, і вимога «чисто цифровий токен» відрізала б її.
    solo = [t for t in tokens if _SOLO_NUM_RE.fullmatch(t)]
    nums = _numbers(tokens)
    if len(solo) == 1 and len(nums) == 1:
        hit = idx.lookup_spr(_norm(solo[0]) or "", _repo_hint(tokens))
        if hit:
            return RunLink(run=name, key=hit, resolved_by="run_name",
                           case_dir=case_dir, note=f"справа {solo[0]}, збіг єдиний")
    base = _strip_derived(name)                          # 5) успадкувати від базового
    if base and _depth < 3:
        parent = resolve_run(base, "", idx, _depth + 1)
        if parent.key:
            return RunLink(run=name, key=parent.key, resolved_by="derived",
                           note=f"від «{base}»", case_dir=case_dir)
    return RunLink(run=name, key=None, resolved_by="none", case_dir=case_dir)
