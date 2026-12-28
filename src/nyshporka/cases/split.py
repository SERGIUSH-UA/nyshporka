"""Розкласти збірну теку на справи: `nysh cases split`.

Збірна тека — кадри кількох справ під одним іменем (`cases.span`). Межі справ
машина не вгадує: людина називає їх іменами файлів «від..до», а розбивка
робить із однієї теки кілька справжніх справ — кожна зі своєю текою, паспортом,
прогонами й нотатками сховища сторінок.

🔴 Нічого не видаляється й не переміщується. Частини — жорсткі посилання на ті
самі файли кадрів під тими самими іменами; стара тека й старий прогін
лишаються на диску. Тека — з позначкою `split_into` у паспорті (справою її
більше не рахують), а прогін плівки — без жодної позначки: які його сторінки
живі, виводить облік власників (`cases.owners`) із паспортів частин. Сторінки,
які забрала справа з прогоном, пошук бачить лише в справі; кадри «-» і кадри
частин без прогону лишаються живими в прогоні плівки.

Операція не атомарна — теки, паспорти, прогони, сховище сторінок, — тож кожен
крок ідемпотентний, а `_split.json` у старій теці тримає карту: повторний
запуск після обриву доробляє те саме, `undo` знімає зроблене.
"""
from __future__ import annotations

import contextlib
import filecmp
import glob
import json
import os
import shutil
import time
from collections.abc import Iterator
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from nyshporka.htr import layout as HL

JOURNAL = "_split.json"
#: «Лишити поза справами» в карті: обкладинки плівки, чужі аркуші.
LEFTOVER = "-"
#: Поля мети прогону, що описують прогін цілком і для частини були б неправдою.
_RUN_AGGREGATES = ("stages_total", "stages_pages", "geom_lost_pages", "missing",
                   "superseded")
#: Походження кадрів, яке частина успадковує від старої теки. 🔒 `private` —
#: теж: інакше частина приватної справи ставала б відкритою саме розбивкою.
_PROVENANCE = ("fetched", "fetched_by", "fetched_from", "fetched_ref", "fetched_url",
               "film", "dgs", "private")
#: Текст і геометрія в обох формах (стиснута з 0.40.0, проста — старі прогони).
_PAGE_FILES = (".txt", *HL.GEOMETRY_SUFFIXES)


class SplitError(RuntimeError):
    """Розкласти не можна — з причиною для людини."""


@dataclass
class Part:
    spr: str                   # номер справи або `LEFTOVER`
    first: str
    last: str
    names: list[str]           # імена файлів кадрів частини, у порядку теки
    pos: tuple[int, int]       # позиції першого й останнього кадру, з одиниці
    shifra: str = ""
    key: str = ""
    dir: Path | None = None
    runs: dict[str, str] = field(default_factory=dict)   # старий прогін → новий
    notes: int = 0             # нотаток сховища сторінок, що перейдуть
    title: str = ""
    years: tuple[int | None, int | None] = (None, None)

    @property
    def leftover(self) -> bool:
        return self.spr == LEFTOVER

    def as_json(self, root: Path) -> dict[str, Any]:
        return {"spr": self.spr, "shifra": self.shifra, "key": self.key,
                "first": self.first, "last": self.last, "frames": len(self.names),
                "from": self.pos[0], "to": self.pos[1],
                "dir": _rel(self.dir, root) if self.dir else "",
                "runs": dict(self.runs), "notes": self.notes, "title": self.title}


@dataclass
class Plan:
    case_dir: Path             # тека з паспортом
    frames_dir: Path           # де самі кадри
    names: list[str]
    parts: list[Part]
    old_key: str
    runs: list[str]            # прогони старої теки (разом із голосами)
    warnings: list[tuple[str, str]] = field(default_factory=list)
    #: Маніфест кадрів у бакеті (`_r2_frames.json`), коли самих кадрів у теці
    #: немає: плівку взяли «лише прогнати», і кадри лежать архівами хмари.
    remote: dict[str, Any] | None = None

    def as_json(self, root: Path) -> dict[str, Any]:
        return {"case_dir": _rel(self.case_dir, root), "frames": len(self.names),
                "old_key": self.old_key, "runs": list(self.runs),
                "parts": [p.as_json(root) for p in self.parts]}


def _rel(p: Path, root: Path) -> str:
    try:
        return str(p.relative_to(root)).replace("\\", "/")
    except ValueError:
        return str(p).replace("\\", "/")


def _dir_keys(*dirs: Path) -> list[str]:
    """Ключі `runs_by_case_dir`, під якими можуть лежати прогони цих тек.

    🪤 Мета прогону пише теку кадрів як її бачив той, хто читав: локальне
    читання — шляхом через junction (`data/raw/…`), хмарний захід — уже
    розкритим, шляхом архівного диска, куди junction веде. Мапа ключується
    `abspath`, який junction не розкриває, тож за одним лише шляхом теки
    прогони хмари не знаходились, і розбивка ділила кадри без тексту
    (14.10.2026, ANRM 211-2).
    """
    out: list[str] = []
    for d in dirs:
        for p in (Path(os.path.abspath(d)), d.resolve()):
            if str(p) not in out:
                out.append(str(p))
    return out


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _write_json(path: Path, data: Any) -> None:
    from nyshporka.utils.atomic import atomic_write_text

    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=1) + "\n")


def _passport_json(path: Path) -> dict[str, Any]:
    """Паспорт, який далі ПЕРЕПИСУЄТЬСЯ: немає — `{}`, побитий — відмова з назвою файла.

    🔴 Не `_read_json`: той на помилці дає `{}`, і `meta[k] = v; write(meta)` клав
    на місце паспорта заглушку — шифра, DGS і `private` плівки зникали без сліду
    (рецензія 13.12.2026, B1)."""
    from nyshporka.utils.atomic import CorruptFileError, read_json_object

    try:
        return read_json_object(path)
    except CorruptFileError as exc:
        from nyshporka.cases.register import passport_refusal

        raise SplitError(passport_refusal(exc)) from None


def _sidecar_strict(d: Path) -> tuple[str, dict[str, Any]]:
    """`sidecar_of(strict=True)` з відмовою розкладки замість винятку файла."""
    from nyshporka.cases.chain import sidecar_of
    from nyshporka.utils.atomic import CorruptFileError

    try:
        return sidecar_of(d, strict=True)
    except CorruptFileError as exc:
        from nyshporka.cases.register import passport_refusal

        raise SplitError(passport_refusal(exc)) from None


def _read_json(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _read_journal(path: Path) -> dict[str, Any]:
    """Журнал розбивки — або відмова, якщо під тим самим іменем лежить чужий файл.

    🔴 `_split.json` пише й завантажувач Сканотеки ПТГ: карту «сторінка →
    скан, бік» для розворотів, розрізаних по згину (`core.skanoteka`). Це
    єдиний зв'язок сторінки декоду з номером скана в джерелі. `--undo` на
    такій теці видалив би його як «свій журнал».
    """
    from nyshporka.core import skanoteka

    data = _read_json(path)
    if skanoteka.is_map(data):
        raise SplitError(f"{path.name} у цій теці — карта сканів Сканотеки ПТГ "
                         f"(сторінка → скан), а не журнал розбивки. Розкладати "
                         f"чи знімати розбивку тут нема чого; файл не чіпаю: {path}")
    return data


# ── карта ────────────────────────────────────────────────────────────────────
def parse_part(spec: str) -> tuple[str, str, str]:
    """`"926=0001.jpg..0120.jpg"` → `("926", "0001.jpg", "0120.jpg")`."""
    what, sep, span = str(spec).partition("=")
    first, dots, last = span.partition("..")
    what, first, last = what.strip(), first.strip(), last.strip()
    if not (sep and dots and what and first and last):
        raise SplitError(
            f"частина «{spec}»: чекаю «<справа>=<перший файл>..<останній файл>», "
            f"напр. «926=0001.jpg..0120.jpg»; кадри поза справами — «-=…»")
    return what, first, last


def load_map(path: str | Path) -> list[tuple[str, str, str]]:
    """Карта з файла JSON: `[{"spr": "926", "first": "…", "last": "…"}, …]`."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SplitError(f"карту «{path}» не прочитано: {exc}") from None
    if not isinstance(raw, list):
        raise SplitError(f"карта «{path}» мусить бути списком частин")
    out = []
    for row in raw:
        if not isinstance(row, dict):
            raise SplitError(f"карта «{path}»: частина мусить бути об'єктом — {row!r}")
        what = str(row.get("spr") or row.get("shifra") or "").strip()
        first, last = str(row.get("first") or "").strip(), str(row.get("last") or "").strip()
        if not (what and first and last):
            raise SplitError(f"карта «{path}»: у частині бракує spr, first або last — {row!r}")
        out.append((what, first, last))
    return out


def _base_shifra(meta: dict[str, Any]) -> Any:
    from nyshporka.cases import register as REG

    text = str(meta.get("shifra") or "").strip()
    if not text:
        return None
    try:
        return REG.parse_shifra(text, repo_hint=str(meta.get("repo") or ""))
    except REG.RegisterError:
        return None


def _shifra_of(what: str, base: Any) -> Any:
    """Шифра частини: повна, як її написано, або номер справи в тому самому описі."""
    from nyshporka.cases import register as REG

    if any(ch in what for ch in " -–/"):
        try:
            return REG.parse_shifra(what, repo_hint=base.repo if base else "", typed=True)
        except REG.RegisterError as exc:
            raise SplitError(f"частина «{what}»: {exc}") from None
    if base is None:
        raise SplitError(
            f"частину названо номером «{what}», а в паспорті теки шифри немає — "
            f"звідки взяти архів, фонд і опис, невідомо. Назвіть шифру повністю: "
            f"«РДІА 592-25-{what}=…»")
    return replace(base, spr=what.lstrip("0") or "0")


def rest_only(case_dir: str | Path, specs: list[tuple[str, str, str]], *,
              dry_run: bool = False) -> dict[str, Any] | None:
    """Карта з самих «-» на плівці, чиї кадри забрали склейки, — зняти плівку.

    Плівка буває вся роздана склейкам (`cases join`), крім кадрів, що не
    належать жодній справі замовлення (хвіст справи, прочитаної деінде). Справ
    у карті тоді немає — і доти `split` відмовляв («менше двох справ»), а
    плівка лишалась у бібліотеці «справою» поруч зі склеєними (04.11.2026,
    ANRM 134-2-56: к.0871 — останній кадр справи 55). Тут ці кадри названо
    «поза справами», а решту мусять покривати шматки склейок (`joined_parts`).
    Не та карта (є справи або склейок немає) — `None`, і далі звичайний план."""
    from nyshporka.cases import join as J
    from nyshporka.cases.register import case_path
    from nyshporka.core.workspace import workspace
    from nyshporka.share import align

    if not specs or any(what != "-" for what, _a, _b in specs):
        return None
    d = case_path(case_dir)
    _, meta = _sidecar_strict(d)
    if not meta.get(J.JOINED_PARTS):
        return None
    frames_dir = align._frames_dir(d)
    local = [p.name for p in align.frames_sorted(frames_dir)] if frames_dir else []
    remote = _remote_manifest(d, local)
    names = sorted(str(f["name"]) for f in remote["frames"]) if remote is not None else local
    pos = {n: i for i, n in enumerate(names)}
    outside: set[str] = set()
    for _w, first, last in specs:
        for name in (first, last):
            if name not in pos:
                raise SplitError(f"частина «-»: файла «{name}» у теці немає")
        outside.update(names[pos[first]:pos[last] + 1])
    from nyshporka.cases import owners as OW

    taken = J.claimed(meta, names) | OW.claimed_names(d, names)
    free = [n for n in names if n not in taken and n not in outside]
    if free:
        raise SplitError(
            f"{len(free)} кадрів плівки не забрала жодна склейка і не названо «поза "
            f"справами»: від «{free[0]}» до «{free[-1]}»")
    keys = list(dict.fromkeys(str(p["key"]) for p in meta[J.JOINED_PARTS]))
    out = {"case_dir": _rel(d, workspace().hub), "frames": len(names), "rest_only": True,
           "split_into": keys, "outside": len(outside), "claimed": len(taken),
           "dry_run": dry_run}
    if not dry_run:
        runs = J._piece_runs(d, d if remote is not None else (frames_dir or d))
        J.retire_if_covered(d, names, runs, outside)
        OW.touch("split rest_only", folders=[d])
        _forget_caches()
        index: dict[str, Any] = {"catalog": False, "store": 0, "notes": []}
        # Плівку знято з бібліотеки, а її прогони — ні: стор переписує їх цілими,
        # лише живими сторінками (кадри «-» лишаються в пошуку).
        sync_store([], sorted(set(runs) | set(OW.touched_runs(d))), index)
        out["notes"] = index["notes"]
    return out


def plan(case_dir: str | Path, specs: list[tuple[str, str, str]]) -> Plan:
    """Що станеться, якщо розкласти теку за цією картою. Нічого не пише."""
    from nyshporka import htr_store as S
    from nyshporka import library as L
    from nyshporka.cases import take
    from nyshporka.cases.register import case_path
    from nyshporka.cloud.verify import own_voice_dirs
    from nyshporka.core.workspace import workspace
    from nyshporka.htr.runname import run_name
    from nyshporka.share import align

    d = case_path(case_dir)
    if not d.is_dir():
        raise SplitError(f"теки немає: {d}")
    frames_dir = align._frames_dir(d)
    local = [p.name for p in align.frames_sorted(frames_dir)] if frames_dir else []
    remote = _remote_manifest(d, local)
    if remote is not None:
        frames_dir = d
        names = sorted(str(f["name"]) for f in remote["frames"])
    elif frames_dir is None:
        raise SplitError(f"у теці {d} немає кадрів")
    else:
        names = local
    if not specs:
        raise SplitError("карти немає: назвіть частини — --part "
                         "«<справа>=<перший файл>..<останній файл>» або --map <файл>")
    _, meta = _sidecar_strict(d)
    base = _base_shifra(meta)
    pos = {n: i for i, n in enumerate(names)}
    taken: dict[str, str] = {}
    parts: list[Part] = []
    for what, first, last in specs:
        for name in (first, last):
            if name not in pos:
                raise SplitError(f"частина «{what}»: файла «{name}» у теці немає")
        a, b = pos[first], pos[last]
        if a > b:
            raise SplitError(f"частина «{what}»: «{first}» стоїть після «{last}»")
        mine = names[a:b + 1]
        for name in mine:
            if name in taken:
                raise SplitError(f"кадр «{name}» потрапив у дві частини: "
                                 f"«{taken[name]}» і «{what}»")
            taken[name] = what
        if what == "?":
            raise SplitError(f"частина {first}..{last}: номер справи не заповнено («?») — "
                             f"прочитайте шифру з картки на листі `nysh cases cards`")
        part = Part(spr=what if what != LEFTOVER else LEFTOVER, first=first, last=last,
                    names=mine, pos=(a + 1, b + 1))
        if not part.leftover:
            sh = _shifra_of(what, base)
            part.spr = sh.spr
            part.shifra = sh.as_text()
            part.key = str(L._mk_key(sh.repo, sh.fond, sh.spr, sh.opys) or "")
            part.dir = take.case_dir_for(sh.repo, sh.fond, sh.spr, "", sh.opys or "")
        parts.append(part)

    free = [n for n in names if n not in taken]
    if free:
        raise SplitError(
            f"карта не покриває {len(free)} кадрів: від «{free[0]}» до «{free[-1]}». "
            f"Кожен кадр мусить належати частині; ті, що поза справами, назвіть "
            f"явно: --part «-={free[0]}..{free[-1]}»")
    real = [p for p in parts if not p.leftover]
    # Одна справа й шматок поза справами (`-`) — теж розбивка: шматок — початок
    # чи кінець справи з сусідньої плівки, і його далі зводить `cases join`.
    if not real or len(parts) < 2:
        raise SplitError("у карті менше двох справ — розкладати нічого. Якщо тека "
                         "— одна справа: nysh case <тека> --one-case")
    keys = [p.key for p in real]
    twice = sorted({k for k in keys if keys.count(k) > 1})
    if twice:
        raise SplitError(f"справу названо двічі: {', '.join(twice)} — кадри однієї "
                         f"справи мають іти одним відтинком")
    for p in real:
        assert p.dir is not None
        if p.dir.resolve() in (d.resolve(), frames_dir.resolve()):
            raise SplitError(f"частина «{p.spr}» лягла б у ту саму теку, що розкладається")

    from nyshporka.cases import owners as OW

    try:
        same = OW.refuse_overlap(d, [n for p in real for n in p.names],
                                 exclude=[p.dir for p in real if p.dir is not None],
                                 key_of={n: p.key for p in real for n in p.names})
    except OW.OwnersError as exc:
        raise SplitError(str(exc)) from None
    root = workspace().hub
    out = Plan(case_dir=d, frames_dir=frames_dir, names=names, parts=parts,
               old_key=_old_key(d, meta), runs=[], remote=remote)
    out.warnings += [("same_case_reading", w) for w in same]
    # Усі прогони теки, і заміщені колись цілими (`superseded`) теж: їхній
    # текст розбивка переносить у частини так само.
    by_dir = S.runs_by_case_dir(all_runs=True)
    mains = {str(r.get("name") or "") for key in _dir_keys(frames_dir, d)
             for r in by_dir.get(key) or []} - {""}
    allruns = set(mains)
    for name in sorted(mains):
        allruns |= {v.name for v in own_voice_dirs(S.htr_root() / name)}
    out.runs = sorted(allruns)
    bases = sorted(n for n in allruns
                   if not any(n != o and n.startswith(o + "-") for o in allruns))
    for p in real:
        assert p.dir is not None
        new_base = run_name(p.dir, p.key)
        for idx, base_run in enumerate(bases):
            target = new_base if idx == 0 else f"{new_base}-{base_run}"
            for run in sorted(allruns):
                if run == base_run:
                    p.runs[run] = target
                elif run.startswith(base_run + "-"):
                    p.runs[run] = target + run[len(base_run):]
        _describe_from_registry(p)
    _count_notes(out)
    _foresee(out, root)
    return out


def _remote_manifest(d: Path, local: list[str]) -> dict[str, Any] | None:
    """Маніфест кадрів у бакеті (`cloud.verify.remote_manifest`) — з відмовою розбивки."""
    from nyshporka.cloud.verify import remote_manifest

    try:
        return remote_manifest(d, local)
    except ValueError as exc:
        raise SplitError(f"{exc} — розкладати за ним не можна") from None


def _old_key(d: Path, meta: dict[str, Any]) -> str:
    from nyshporka.cases import chain as C

    base = _base_shifra(meta)
    if base is not None:
        from nyshporka import library as L

        return str(L._mk_key(base.repo, base.fond, base.spr, base.opys) or "")
    try:
        return str(C.judge(d).key or "")
    except Exception:
        return ""


def _describe_from_registry(p: Part) -> None:
    """Назва й роки частини з реєстру опису — лише те, чому там вірять."""
    try:
        from nyshporka.share import opys

        row = opys.registry_row(p.shifra)
        got = opys.from_registry(row) if row else {}
    except Exception:
        return
    p.title = str(got.get("title") or "")
    p.years = (got.get("year_from"), got.get("year_to"))


def _pagestore_ref(address: str) -> Any:
    from nyshporka.pagestore import resolve_case

    try:
        return resolve_case(address)
    except Exception:
        return None


def _count_notes(pl: Plan) -> None:
    from nyshporka.pagestore import store as PS

    ref = _pagestore_ref(pl.old_key) if pl.old_key else None
    cf = PS.load_case(ref) if ref is not None else None
    if cf is None:
        return
    have = {k.casefold() for k in cf.pages}
    for p in pl.parts:
        if not p.leftover:
            p.notes = sum(1 for n in p.names if n.casefold() in have)


def _foresee(pl: Plan, root: Path) -> None:
    """Те, чого розбивка не зробить сама, — сказати до того, як щось змінено."""
    from nyshporka.core.workspace import workspace

    for p in pl.parts:
        if p.leftover or p.dir is None:
            continue
        if p.dir.is_dir() and not _ours(p, pl):
            raise SplitError(
                f"тека частини «{p.spr}» уже існує й містить інше: {_rel(p.dir, root)}. "
                f"Розбивка чужих файлів не чіпає — звільніть теку або назвіть іншу шифру")
        for old, new in p.runs.items():
            target = workspace().htr_reports / new
            if target.is_dir() and _read_json(target / "_htr_meta.json").get(
                    "split_from", {}).get("run") != old:
                raise SplitError(
                    f"прогін «{new}» уже існує й не походить із цієї розбивки — "
                    f"частина «{p.spr}» лягла б поверх чужого тексту")
    try:
        from nyshporka.share.suggest import _komirka

        cell = _komirka(pl.old_key) if pl.old_key else None
    except Exception:
        cell = None
    if cell is not None and cell.pages and cell.mine:
        pl.warnings.append((
            "already_shared",
            f"цю теку вже віддано в Супрягу під шифрою першої справи ({pl.old_key}, "
            f"{cell.pages} стор.): там лежить текст усіх справ теки. Розбивка на "
            f"диску цього не відкличе — напишіть у Супрягу, щоб внесок зняли, і "
            f"віддайте справи наново"))
    if pl.old_key:
        pl.warnings.append((
            "references",
            f"посилання на стару шифру ({pl.old_key}) у каноні, вердиктах і нотатках "
            f"розбивка не переписує: після неї кадри справ, крім першої, лежать під "
            f"іншими ключами — перегляньте їх"))


def _ours(p: Part, pl: Plan) -> bool:
    """Чи все, що вже лежить у теці частини, — її власні кадри з цієї розбивки."""
    from nyshporka.cloud.verify import REMOTE_FRAMES

    assert p.dir is not None
    ok = {JOURNAL, "_source.json", "_fs_meta.json"}
    if pl.remote is not None:
        ok.add(REMOTE_FRAMES)
    for f in p.dir.iterdir():
        if f.name in ok:
            continue
        src = pl.frames_dir / f.name
        if f.is_dir() or f.name not in p.names or not _same(src, f):
            return False
    return True


def _same(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b) or filecmp.cmp(a, b, shallow=False)
    except OSError:
        return False


# ── розкласти ────────────────────────────────────────────────────────────────
def split(case_dir: str | Path, specs: list[tuple[str, str, str]], *,
          copy: bool = False, rebuild: bool = True) -> dict[str, Any]:
    """Розкласти теку на справи за картою. Повертає, що зроблено.

    `rebuild=False` — каталог справ не перебудовувати (пачка тек: один
    `cases build` у кінці); текстовий стор оновлюється однаково."""
    from nyshporka.cases.register import case_path
    from nyshporka.core.workspace import workspace

    root = workspace().hub
    here = case_path(case_dir)
    journal = here / JOURNAL
    old = _read_journal(journal)
    # 🔴 Журнал питається ДО плану: після обриву теки частин уже лежать, і план
    # за іншою картою побачив би в них «чуже» — тобто назвав би не ту причину.
    if old.get("state") == "done":
        raise SplitError(f"теку вже розкладено ({old.get('at')}). Інша карта — "
                         f"спершу зняти: nysh cases split \"{_rel(here, root)}\" --undo")
    if old and _spans(old.get("parts") or []) != [(a, b) for _w, a, b in specs]:
        raise SplitError("у теці лежить незавершена розбивка за ІНШОЮ картою. Дороблю "
                         "лише ту саму; щоб почати наново — --undo")
    pl = plan(case_dir, specs)
    if old:
        # 🔴 Після обриву прогони старої теки беруться з журналу, а не з
        # переліку: журнал — те, що розбивка обіцяла перенести.
        pl.runs = [str(r) for r in old.get("runs") or pl.runs]
        for p, was in zip(pl.parts, old.get("parts") or [], strict=False):
            if was.get("runs"):
                p.runs = {str(k): str(v) for k, v in was["runs"].items()}
    want = [p.as_json(root) for p in pl.parts]
    _write_json(journal, {"state": "doing", "at": _now(), "copy": copy, "parts": want,
                          "runs": pl.runs, "old_key": pl.old_key,
                          "made_passport": old.get("made_passport",
                                                   not (pl.case_dir / "_source.json").is_file())})
    real = [p for p in pl.parts if not p.leftover]
    from nyshporka.cases import owners as OW

    for p in real:
        _frames(pl, p, copy=copy)
        _passport(pl, p, root)
        # 🔴 Епоха одразу за паспортом частини: обрив далі не лишає заяви, якої
        # облік власників не бачить. Теку — в журнал індексу (`owners.dirty`):
        # розкладка в пачці не обходить увесь `data/raw`.
        OW.touch("cases split: частина", folders=[p.dir] if p.dir else [])
        _fs_meta(pl, p)
        _seg_cache(pl, p)
        for run in pl.runs:
            _split_run(pl, p, run, root)
    moved = _move_notes(pl)
    _mark_old(pl, root)
    # Позначка розбивки плівки (`split_into`) — та сама вимога: епоха за нею.
    # Обрив до стору доганяє будь-який `nysh text index` (штамп `|o:` інший).
    OW.touch("cases split", folders=[pl.case_dir])
    index = _reindex(pl, rebuild=rebuild)
    done = json.loads(journal.read_text(encoding="utf-8"))
    done.update(state="done", done_at=_now())
    _write_json(journal, done)
    return {**pl.as_json(root), "notes_moved": moved, "index": index,
            "journal": _rel(journal, root)}


# ── додати частину (крок Б обліку власників) ─────────────────────────────────
#: Позначка частини, доданої до вже розкладеної (чи не розкладеної) плівки.
ADDED = "added"


def add_plan(case_dir: str | Path, spec: tuple[str, str, str]) -> Plan:
    """Що зробить `add_part`: ОДНА частина плівки під ключем справи. Нічого не пише.

    Навіщо: читання плівки (новіша модель) кадрів справи, яку читано деінде
    (пул, інша зйомка), лежить під ключем плівки — пошук бачить його не під
    шифрою справи, а декларація `coverage` до кроку Б мусила його ховати.
    Частина кладе цей текст під ключ справи, нічого не стираючи, а котра
    сторінка жива на кадрі — читач чи частина, — вирішує облік власників
    (`align` у `reels.json`).

    🔴 Тека частини — канонічна (`case_dir_for`), а коли там уже лежить інше
    (читач тієї самої справи з іншої зйомки: `data/raw/anrm_211/op19-spr-13`) —
    з хвостом котушки `_f<dgs>`, як `127-1012-1351_f005681794`. Відмова, коли
    й ця зайнята чужим, коли кадри вже має читання ІНШОЇ справи
    (`refuse_overlap`) і коли ім'я прогону частини зайняте не цією розбивкою."""
    from nyshporka import htr_store as S
    from nyshporka import library as L
    from nyshporka.cases import take
    from nyshporka.cases.register import case_path
    from nyshporka.cloud.verify import own_voice_dirs
    from nyshporka.core.workspace import workspace
    from nyshporka.htr.runname import run_name
    from nyshporka.share import align

    what, first, last = spec
    if what in ("", "?", LEFTOVER):
        raise SplitError(f"частина «{what}»: назвіть справу — шифра чи номер у тому самому описі")
    d = case_path(case_dir)
    if not d.is_dir():
        raise SplitError(f"теки немає: {d}")
    frames_dir = align._frames_dir(d)
    local = [x.name for x in align.frames_sorted(frames_dir)] if frames_dir else []
    remote = _remote_manifest(d, local)
    if remote is not None:
        frames_dir = d
        names = sorted(str(f["name"]) for f in remote["frames"])
    elif frames_dir is None:
        raise SplitError(f"у теці {d} немає кадрів")
    else:
        names = local
    pos = {n: i for i, n in enumerate(names)}
    for name in (first, last):
        if name not in pos:
            raise SplitError(f"частина «{what}»: файла «{name}» у теці немає")
    a, b = pos[first], pos[last]
    if a > b:
        raise SplitError(f"частина «{what}»: «{first}» стоїть після «{last}»")
    _, meta = _sidecar_strict(d)
    sh = _shifra_of(what, _base_shifra(meta))
    p = Part(spr=sh.spr, first=first, last=last, names=names[a:b + 1], pos=(a + 1, b + 1),
             shifra=sh.as_text(), key=str(L._mk_key(sh.repo, sh.fond, sh.spr, sh.opys) or ""))
    # Справа вже серед частин цієї теки: друга частина того самого ключа — лише
    # освіження старшого читання (нижче, `_not_older_claimant`), інакше відмова.
    refresh = p.key in [str(k) for k in meta.get("split_into") or []]
    pl = Plan(case_dir=d, frames_dir=frames_dir, names=names, parts=[p],
              old_key=_old_key(d, meta), runs=[], remote=remote)
    canon = take.case_dir_for(sh.repo, sh.fond, sh.spr, "", sh.opys or "")
    dgs = str(meta.get("dgs") or "").strip()
    cands = [canon] + ([canon.with_name(f"{canon.name}_f{dgs}")] if dgs else [])
    # Освіження: теки частин журналу під цим ключем — старше читання, не «наша» тека
    olds: set[Path] = set()
    if refresh:
        from nyshporka.core.workspace import workspace as _ws

        hub = _ws().hub
        for e in _read_journal(_case_of(case_dir) / JOURNAL).get("parts") or []:
            if str(e.get("key") or "") == p.key and e.get("dir"):
                olds.add((hub / str(e["dir"])).resolve())
    for c in cands:
        p.dir = c
        if c.resolve() in (d.resolve(), frames_dir.resolve(), *olds):
            continue
        if not c.is_dir() or _ours(p, pl):
            break
    else:
        raise SplitError(f"тека частини «{p.spr}» зайнята: {canon}"
                         + (f" і {cands[-1].name}" if len(cands) > 1 else "")
                         + " — звільніть теку або назвіть іншу шифру")
    if p.dir != canon:
        pl.warnings.append(("dir_suffix", f"канонічна тека {canon.name} зайнята (читач тієї "
                                          f"самої справи?) — частина ляже в {p.dir.name}"))
    from nyshporka.cases import owners as OW

    have = [c for c in OW.same_key_claimants(d, p.names, p.key)
            if p.dir is None or os.path.normcase(c) != os.path.normcase(str(p.dir))]
    by_dir = S.runs_by_case_dir(all_runs=True)
    mains = {str(r.get("name") or "") for key in _dir_keys(frames_dir, d)
             for r in by_dir.get(key) or []} - {""}
    allruns = set(mains)
    for name in sorted(mains):
        allruns |= {v.name for v in own_voice_dirs(S.htr_root() / name)}
    pl.runs = sorted(allruns)
    bases = sorted(n for n in allruns
                   if not any(n != o and n.startswith(o + "-") for o in allruns))
    if refresh and not have:
        raise SplitError(f"справа {p.key} уже серед частин цієї теки (split_into) — "
                         f"другу частину того самого ключа не додаю")
    carry: dict[str, int] = {}
    if have:
        why, carry = _older_claimant_lines(have, allruns, p.key)
        if why and refresh:
            raise SplitError(f"справа {p.key} уже серед частин цієї теки (split_into) — "
                             f"другу частину того самого ключа не додаю: {why}")
        if why:
            raise SplitError(f"кадри вже заявляє тека справи під тим самим ключем {p.key}: "
                             f"{why} — друга частина дала б той самий текст двічі. Якщо її "
                             f"прогони з позначкою superseded — nysh cases owners --sync")
        pl.warnings.append(("older_reading", "кадри заявляє старше читання тієї самої справи ("
                            + ", ".join(Path(c).name for c in have) + ") — частина понесе "
                            "лінії " + ", ".join(sorted(carry)) + "; на них змагання тек "
                            "справи ховає старше, крім сторінок зі сховища сторінок і тих, де "
                            "нове читання бідніше; нічого не стирається"))
    try:
        same = OW.refuse_overlap(d, p.names, exclude=[p.dir, *have],
                                 key_of={n: p.key for n in p.names})
    except OW.OwnersError as exc:
        raise SplitError(str(exc)) from None
    pl.warnings += [("same_case_reading", w) for w in same]
    new_base = run_name(p.dir, p.key)
    if have and p.dir is not None and _foreign_run(new_base, allruns):
        # Канонічне ім'я прогону має старше читання тієї самої справи (`op3-spr-311`
        # з іншої розкладки) — частина бере ім'я своєї теки (`…_f<dgs>`).
        if p.dir.name == new_base:
            if not dgs:
                raise SplitError(f"прогін «{new_base}» уже має старше читання тієї самої справи, "
                                 f"а котушки в паспорті плівки немає — назвіть іншу теку")
            p.dir = p.dir.with_name(f"{p.dir.name}_f{dgs}")
            if p.dir.is_dir() and not _ours(p, pl):
                raise SplitError(f"тека частини «{p.spr}» зайнята: {p.dir}")
        olds_all = {*(x.resolve() for x in olds), *(Path(c).resolve() for c in have)}
        if p.dir.resolve() in olds_all:
            raise SplitError(f"тека частини «{p.spr}» — {p.dir} — це тека старшого читання "
                             f"тієї самої справи: друге освіження туди не кладу")
        alt = run_name(p.dir, p.key)
        if alt == new_base or _foreign_run(alt, allruns):
            raise SplitError(f"прогін «{new_base}» уже має старше читання тієї самої справи, "
                             f"а запасне ім'я «{alt}» теж зайняте")
        pl.warnings.append(("run_suffix", f"прогін «{new_base}» уже має старше читання — "
                                          f"частина ляже текою {p.dir.name}, прогоном «{alt}»"))
        new_base = alt
    keep = allruns
    if have:
        # лише прогони, строго новіші за старше читання на своїй лінії: рівна версія —
        # той самий текст, лишається за старшою текою (рецензія 08.12, п. 4)
        from nyshporka.cases import owners as _OW

        _rs = _OW.runs(_OW.index())

        def _newer(r: str) -> bool:
            v = _rs.by_name[r].voice if r in _rs.by_name else ("?", None)
            return v[0] in carry and v[1] is not None and int(v[1]) > carry[v[0]]

        keep = {r for r in allruns if _newer(r)}
        bases = [b for b in bases if b in keep]
        if not bases:
            raise SplitError(f"жоден основний прогін плівки не новіший за старше читання "
                             f"справи {p.key} — частина без основного голосу не складається")
    for i, base_run in enumerate(bases):
        target = new_base if i == 0 else f"{new_base}-{base_run}"
        for run in sorted(keep):
            if run == base_run:
                p.runs[run] = target
            elif run.startswith(base_run + "-"):
                p.runs[run] = target + run[len(base_run):]
    if not p.runs:
        raise SplitError(f"у теки {d.name} немає прогонів — частині нема чого нести під ключ "
                         f"справи")
    _describe_from_registry(p)
    for old, new in p.runs.items():
        rdir = workspace().htr_reports / new
        if rdir.is_dir() and (_read_json(rdir / "_htr_meta.json").get(
                "split_from") or {}).get("run") != old:
            raise SplitError(f"прогін «{new}» уже існує й не походить із цієї розбивки — "
                             f"частина «{p.spr}» лягла б поверх чужого тексту")
    _count_notes(pl)
    if p.notes:
        pl.warnings.append(("notes_stay", f"{p.notes} сторінок частини мають записи сховища "
                                          f"сторінок під ключем теки ({pl.old_key}) — вони "
                                          f"лишаються там (додана частина їх не переносить)"))
    return pl


def _older_claimant_lines(claimants: list[str], film_runs: set[str], key: str
                          ) -> tuple[str, dict[str, int]]:
    """Тека справи під тим самим ключем уже заявляє кадри: (чому відмова, лінії моделі,
    які частина понесе). Порожня причина — частина лягає поряд, змагання тек справи
    (`owners._case_contest`: та сама справа, та сама лінія, новіша версія) ховає
    старше читання на лініях, які несе частина.

    Повертає {лінія: найновіша версія претендентів (-1 — лінії в них немає)} для ліній,
    де плівка СТРОГО новіша. Частина несе лише прогони плівки, новіші за це число: рівна
    версія — той самий текст двічі, тож така лінія лишається за претендентом (плівку
    на кадрах частини однаково ховає заява). Відмова: склейка й тека з проміжком
    кадрів у назві (змагання їх не розводить), прогін претендента з нерозібраною
    версією чи під іншим ключем (змагання групує за ключем прогону), жодної новішої
    лінії (варіант «А» однозначності стору, 08.12)."""
    from nyshporka.cases import owners as OW

    idx = OW.index()
    rs = OW.runs(idx)
    ck = OW._canon_key(key)
    best: dict[str, int] = {}
    for n in film_runs:
        info = rs.by_name.get(n)
        if info is None or info.superseded or info.voice[1] is None:
            continue
        line, ver = info.voice[0], int(info.voice[1])
        best[line] = max(best.get(line, ver), ver)
    old: dict[str, int] = {}
    for c in claimants:
        real = OW.folder_of(c, idx) or c
        name = Path(c).name
        # Склейка — тека справи, як і частина: змагання (та сама справа, та сама
        # лінія) розводить її покадрово — на кадрах цієї плівки старше ховається,
        # на кадрах інших котушок склейка лишається живою. Тека, з якої кадри
        # ЗАБРАЛА склейка, у змаганні не бере участі — відмова.
        if OW.is_joined_case(idx, real):
            return f"{name} — її кадри забрала склейка (змагання її не розводить)", {}
        if OW._NAME_SPAN.search(Path(real).name):
            return f"{name} — проміжок кадрів у назві теки (змагання його не бере)", {}
        live = [n for n in rs.by_folder.get(real, []) if not rs.by_name[n].superseded]
        for n in live:
            info = rs.by_name[n]
            if info.voice[1] is None:
                return f"{name}: версію моделі прогону {n} не розібрано", {}
            # Змагання групує за ключем прогону як записано: та сама справа іншим
            # написанням ключа частину не побачить — обидва читання лишились би живими.
            if OW._canon_key(info.key or "") != ck or (info.key or "") != key:
                return (f"{name}: прогін {n} під ключем «{info.key or '—'}», а не {key} "
                        f"(змагання тек справи його не побачить)"), {}
            old[info.voice[0]] = max(old.get(info.voice[0], -1), int(info.voice[1]))
    carry = {line: old.get(line, -1) for line, ver in best.items() if ver > old.get(line, -1)}
    if not carry or not any(line in old for line in carry):
        shown = ", ".join(f"{k} v{v}" for k, v in sorted(old.items())) or "—"
        return f"читання претендентів ({shown}) не старше за плівку на жодній спільній лінії", {}
    return "", carry


def _foreign_run(name: str, allruns: set[str]) -> bool:
    """Тека прогону `name` є й походить не з цієї плівки (`split_from`)."""
    from nyshporka.core.workspace import workspace

    rdir = workspace().htr_reports / name
    if not rdir.is_dir():
        return False
    return (_read_json(rdir / "_htr_meta.json").get("split_from") or {}).get("run") not in allruns


def add_part(case_dir: str | Path, spec: tuple[str, str, str], *, copy: bool = False,
             rebuild: bool = True) -> dict[str, Any]:
    """Додати до теки плівки ОДНУ частину під ключем справи (`add_plan`).

    Плівка буває вже розкладена (`_split.json`, `done`), знята склейками
    (`rest_only`) чи не розкладена зовсім: старі частини не чіпаються.
    Журнал теки дістає нову частину з позначкою `added`, а `split_into` —
    її ключ (злиттям); `undo` знімає і її (і повертає `split_into`, який був до
    журналу, якщо журнал завела саме додана частина). Нотатки сховища сторінок
    не переносяться."""
    from nyshporka.core.workspace import workspace

    root = workspace().hub
    here = _case_of(case_dir)
    journal = here / JOURNAL
    old = _read_journal(journal)
    if old and old.get("state") not in ("done", "adding"):
        raise SplitError("у теці лежить незавершена розбивка — спершу доробити її чи зняти "
                         "(--undo)")
    resume = old.get("state") == "adding"
    pl = add_plan(case_dir, spec) if not resume else None
    if resume:
        was = (old.get("parts") or [{}])[-1]
        if (str(was.get("first")), str(was.get("last"))) != (spec[1], spec[2]):
            raise SplitError("у теці лежить незавершене додавання ІНШОЇ частини — дороблю лише "
                             "ту саму або --undo")
        pl = _resume_plan(here, was, spec)
    assert pl is not None
    p = pl.parts[0]
    side = here / "_source.json"
    before = _passport_json(side).get("split_into")
    entry = {**p.as_json(root), ADDED: _now()}
    if resume:
        data = old
    elif old:
        # решта «-» старої розбивки, що перекриває додану частину, урізається:
        # кадр або в частині, або в решті (рецензія кроку Б, п. 5); `--undo-part`
        # повертає записи решти, як були
        kept_parts, rest_was, rest_new = _carve_rest(old.get("parts") or [], p, pl.names)
        entry["rest_was"] = rest_was
        entry["rest_new"] = rest_new
        entry["runs_added"] = sorted(set(pl.runs) - set(old.get("runs") or []))
        # додана частина — ОСТАННЯ в журналі: доробка після обриву бере саме її
        data = {**old, "parts": [*kept_parts, entry],
                "runs": sorted(set(old.get("runs") or []) | set(pl.runs))}
    else:
        data = {"at": _now(), "copy": copy, "parts": [entry], "runs": pl.runs,
                "old_key": pl.old_key, "made_passport": not side.is_file(),
                "split_into_before": before}
    if not resume and not copy:
        _link_probe(pl, p)          # до журналу: відмова не лишає «adding» і порожньої теки
    data["state"] = "adding"
    _write_json(journal, data)
    from nyshporka.cases import owners as OW

    _frames(pl, p, copy=copy)
    _passport(pl, p, root)
    OW.touch("cases split --add-part: частина", folders=[p.dir] if p.dir else [])
    _fs_meta(pl, p)
    _seg_cache(pl, p)
    for run in pl.runs:
        if run in p.runs:
            _split_run(pl, p, run, root)
    meta = _passport_json(side)
    meta["split_into"] = list(dict.fromkeys([*(meta.get("split_into") or []), p.key]))
    meta.setdefault("split_at", _now())
    _write_json(side, meta)
    OW.touch("cases split --add-part", folders=[pl.case_dir])
    index = _reindex(pl, rebuild=rebuild)
    done = json.loads(journal.read_text(encoding="utf-8"))
    done.update(state="done", done_at=_now())
    _write_json(journal, done)
    return {**pl.as_json(root), "added": p.key, "dir": _rel(p.dir, root) if p.dir else "",
            "index": index, "journal": _rel(journal, root)}


def _carve_rest(parts: list[dict[str, Any]], p: Part, names: list[str]
                ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Записи журналу без перекриття решти «-» з частиною `p`: (нові записи,
    урізані записи решти як були, їхні залишки). Позиції — з одиниці."""
    a, b = p.pos
    out: list[dict[str, Any]] = []
    was: list[dict[str, Any]] = []
    new: list[dict[str, Any]] = []
    for e in parts:
        lo, hi = int(e.get("from") or 0), int(e.get("to") or 0)
        if e.get("spr") != LEFTOVER or e.get("dir") or hi < a or lo > b or not lo:
            out.append(e)
            continue
        was.append(e)
        for x, y in ((lo, a - 1), (b + 1, hi)):
            if x <= y:
                rest = {**e, "first": names[x - 1], "last": names[y - 1], "from": x, "to": y,
                        "frames": y - x + 1}
                new.append(rest)
                out.append(rest)
    return out, was, new


def _remove_part(part: dict[str, Any], d: Path, root: Path, frames_dir: Path,
                 src_ref: Any, kept: list[str], gone_runs: list[str]) -> None:
    """Прибрати одну частину журналу: її прогони (лише дослівні вибірки), кадри
    й паспорт у її теці; нотатки сховища — назад під ключ теки (`undo`).

    🔴 Додана частина (`--add-part`) нотаток при додаванні не забирала: під
    ключем справи лежать нотатки ЧИТАЧА, часто з тими самими іменами сторінок
    («0434.jpg», 005783105 ↔ 134/2/745). Їх не рухати — інакше зняття частини
    переносить записи читача під ключ плівки (проба живої міграції 08.12)."""
    from nyshporka import htr_store as S
    from nyshporka.cases import owners as OW
    from nyshporka.cloud.verify import META_NAME, REMOTE_FRAMES
    from nyshporka.pagestore import store as PS
    from nyshporka.share import align

    pdir = root / str(part["dir"])
    for old, new in (part.get("runs") or {}).items():
        run_dir = S.htr_root() / str(new)
        if not run_dir.is_dir():
            continue
        if _read_json(run_dir / META_NAME).get("split_from", {}).get("run") != old \
                or not _run_is_copy(run_dir, S.htr_root() / str(old)):
            kept.append(f"прогін {new}: змінено після розбивки — лишаю")
            continue
        shutil.rmtree(run_dir)
        gone_runs.append(str(new))
    if src_ref is not None and part.get("shifra") and not part.get(ADDED):
        dst_ref = _pagestore_ref(str(part["shifra"]))
        if dst_ref is not None and pdir.is_dir():
            names = [x.name for x in align.frames_sorted(pdir)] or [
                str(f.get("name")) for f in
                _read_json(pdir / REMOTE_FRAMES).get("frames") or []]
            PS.move_pages(dst_ref, src_ref, names)
    if not pdir.is_dir():
        return
    side = _read_json(pdir / "_source.json")
    mine = str((side.get("split_from") or {}).get("dir") or "") == _rel(d, root)
    for f in list(pdir.iterdir()):
        frame = f.is_file() and (frames_dir / f.name).is_file() and _same(frames_dir / f.name, f)
        if frame or (mine and f.name in ("_source.json", align.FS_META, REMOTE_FRAMES)):
            f.unlink()
    with contextlib.suppress(OSError):
        pdir.rmdir()
    # заяви частини вже немає — епоха одразу, теку в журнал індексу
    OW.touch("cases split --undo: частина", folders=[pdir])
    if pdir.is_dir():
        kept.append(f"тека {part['dir']}: у ній лишились файли не з розбивки")


def undo_part(case_dir: str | Path, what: str, *, dry_run: bool = False,
              rebuild: bool = True) -> dict[str, Any]:
    """Зняти ЛИШЕ додану частину (`add_part`) — за ключем чи номером справи.

    Старі частини розбивки не чіпаються; записи решти «-», які частина
    урізала, повертаються; ключ виходить з `split_into`. Якщо журнал завела
    саме ця частина і інших у ньому немає — це повне зняття (`undo`)."""
    from nyshporka.core.workspace import workspace
    from nyshporka.share import align

    d = _case_of(case_dir)
    root = workspace().hub
    journal = _read_journal(d / JOURNAL)
    if not journal:
        raise SplitError(f"розбивки в теці немає (файла {JOURNAL} не знайдено): {d}")
    if journal.get("state") != "done":
        raise SplitError("розбивка в теці незавершена — спершу доробити її (--add-part тим "
                         "самим) чи зняти цілою (--undo)")
    parts = list(journal.get("parts") or [])
    want = what.strip()
    hits = [e for e in parts if e.get(ADDED) and want in (
        str(e.get("key") or ""), str(e.get("spr") or ""), str(e.get("shifra") or ""))]
    if not hits:
        raise SplitError(f"доданої частини «{what}» у журналі немає (--undo-part знімає лише "
                         f"частини, додані --add-part)")
    if len(hits) > 1 and len({str(e.get("key") or "") for e in hits}) == 1:
        # освіження: кілька доданих частин одного ключа — знімається новіша
        hits = [max(hits, key=lambda e: (str(e.get(ADDED) or ""), parts.index(e)))]
    if len(hits) > 1:
        raise SplitError(f"«{what}» підходить кільком доданим частинам — назвіть ключ справи")
    e = hits[0]
    rest_new = [x for x in e.get("rest_new") or [] if isinstance(x, dict)]
    left = [x for x in parts if x is not e and x not in rest_new]
    left += [x for x in e.get("rest_was") or [] if isinstance(x, dict)]
    left.sort(key=lambda x: int(x.get("from") or 0))
    alone = not any(x.get("dir") for x in left)
    if alone:
        # журнал завела ця частина — повне зняття (повертає `split_into`, що був до неї)
        if dry_run:
            return {**undo_plan(case_dir), "undo_part": str(e.get("key") or "")}
        return {**undo(case_dir, rebuild=rebuild), "undo_part": str(e.get("key") or "")}
    if dry_run:
        return {"case_dir": _rel(d, root), "dry_run": True, "undo_part": str(e.get("key") or ""),
                "dir": str(e.get("dir") or ""), "runs": sorted((e.get("runs") or {}).values())}
    frames_dir = align._frames_dir(d) or d
    kept: list[str] = []
    gone_runs: list[str] = []
    # паспорт — до першого кроку: побитий зупиняє зняття, а не лишає його навпіл
    passport = d / "_source.json"
    meta = _passport_json(passport)
    _remove_part(e, d, root, frames_dir, _pagestore_ref(str(journal.get("old_key") or "")),
                 kept, gone_runs)
    journal["parts"] = left
    drop = set(e.get("runs_added") or [])
    journal["runs"] = [r for r in journal.get("runs") or [] if r not in drop]
    _write_json(d / JOURNAL, journal)
    key = str(e.get("key") or "")
    if not any(str(x.get("key") or "") == key for x in left):
        # ключ лишається, поки під ним стоїть інша частина (освіжена — старша)
        meta["split_into"] = [k for k in meta.get("split_into") or [] if str(k) != key]
    _write_json(passport, meta)
    from nyshporka.cases import owners as OW

    OW.touch("cases split --undo-part", folders=[d])
    _forget_caches()
    index: dict[str, Any] = {"catalog": False, "store": 0, "notes": []}
    _catalog(rebuild, index)
    fresh = set(OW.touched_runs(d, frames_dir))
    sync_store(gone_runs, sorted(fresh - set(gone_runs)), index)
    return {"case_dir": _rel(d, root), "undo_part": key, "runs_removed": gone_runs,
            "kept": kept, "notes": index["notes"]}


def _live_text(runs: list[str] | set[str], stem: str) -> bool:
    """Сторінка `stem` має текст хоч в одному прогоні плівки і там не схована."""
    from nyshporka import htr_store as S
    from nyshporka.cases import owners as OW

    root = S.htr_root()
    for r in runs:
        if (root / r / f"{stem}.txt").is_file() and stem not in (OW.hidden(r) or frozenset()):
            return True
    return False


def refresh(*, reel: str = "", series: str = "", dry_run: bool = True,
            only: list[str] | None = None) -> dict[str, Any]:
    """Освіжити частини: новіше читання плівки, сховане під СТРОГО старшим читанням
    справи (клас аудиту `sprava_starsha`), — під ключ справи частиною `add_part`.

    Пари бере свіжий аудит власників (`owners.audit`, лише читання); межі частини —
    перша й остання сховані сторінки плівки цієї справи. Що `add_plan` не пускає
    (склейка, рівна версія, кадри іншої справи між межами, зайняте ім'я), лишається
    у звіті з причиною — нічого не пишеться. `dry_run` (типово) — лише план.
    Застосування — однією пачкою (`batch`): стор у кінці, каталог — `nysh cases build`.
    Нічого не стирається: кожну додану частину знімає `--undo-part` (08.12.2026:
    варіант «А» однозначності стору — 7 691 сторінка новішого тексту лежала схованою)."""
    from nyshporka.cases import owners as OW
    from nyshporka.core.workspace import workspace

    aud = OW.audit(reel=reel, series=series, examples=0)
    pairs = list((aud.get("sprava_starsha") or {}).get("pary") or [])
    if only:
        want = {OW._canon_key(k) for k in only}
        pairs = [e for e in pairs if OW._canon_key(e["key"]) in want]
    OW.index()                    # тепле: _frame_names нижче читає індекс
    rows: list[dict[str, Any]] = []
    for e in pairs:
        film = str(e.get("path") or e["film"])        # лексичний шлях (журнал власників)
        names = {Path(n).stem: Path(n).name for n in OW._frame_names(e["film"])}
        got = sorted(names[Path(pg).stem] for pg in e["pages"] if Path(pg).stem in names)
        row: dict[str, Any] = {"film": film, "key": e["key"], "reel": e.get("reel"),
                               "frames": int(e.get("frames") or len(got)),
                               "case_dirs": e.get("case_dirs") or []}
        if not got:
            rows.append({**row, "ok": False, "error": "сторінок плівки серед кадрів теки немає"})
            continue
        parts = e["key"].split("/")
        what = f"{parts[0]} {'-'.join(parts[1:])}" if len(parts) == 4 else e["key"]
        spec = (what, got[0], got[-1])
        row.update(first=got[0], last=got[-1], spec=f"{what}={got[0]}..{got[-1]}")
        # Між першою й останньою схованою сторінкою — живий кадр плівки з текстом
        # (справа його не заявляє: склейка з кількох шматків однієї плівки) —
        # частина забрала б його під чужий ключ (рецензія 08.12). Відмова.
        order = [Path(n).stem for n in sorted(names.values())]
        a, b = order.index(Path(got[0]).stem), order.index(Path(got[-1]).stem)
        mine = {Path(pg).stem for pg in e["pages"]}
        gap = [st for st in order[a:b + 1] if st not in mine and _live_text(e.get("runs") or [], st)]
        if gap:
            rows.append({**row, "ok": False,
                         "error": f"між межами {len(gap)} живих кадрів плівки поза справою "
                                  f"(напр. {gap[0]}) — частина забрала б їх під ключ; "
                                  f"розкласти шматками: nysh cases split <плівка> --add-part"})
            continue
        try:
            pl = add_plan(film, spec)
            p = pl.parts[0]
            if OW._canon_key(p.key) != OW._canon_key(e["key"]):
                raise SplitError(f"ключ частини {p.key} ≠ {e['key']}")
            row.update(ok=True, dir=_rel(p.dir, workspace().hub) if p.dir else "",
                       names=len(p.names), runs=dict(p.runs),
                       warnings=[c for c, _t in pl.warnings])
        except SplitError as exc:
            row.update(ok=False, error=str(exc))
        rows.append(row)
    out: dict[str, Any] = {"dry_run": dry_run, "pairs": len(rows),
                           "ok": sum(1 for r in rows if r.get("ok")),
                           "frames_ok": sum(r["frames"] for r in rows if r.get("ok")),
                           "rows": rows}
    if dry_run:
        return out
    done: list[dict[str, Any]] = []
    with batch(rebuild=False) as summary:
        for r in rows:
            if not r.get("ok"):
                continue
            parts = r["spec"].rsplit("=", 1)
            first, last = parts[1].split("..")
            try:
                # план ще раз: попередня частина пачки могла змінити картину
                pl = add_plan(r["film"], (parts[0], first, last))
                if dict(pl.parts[0].runs) != r["runs"]:
                    raise SplitError("план розійшовся з пробою — пропускаю")
                add_part(r["film"], (parts[0], first, last), rebuild=False)
                done.append({"key": r["key"], "dir": r["dir"]})
            except SplitError as exc:
                r.update(ok=False, error=str(exc))
    out.update(done=done, store=summary)
    out["notes"] = ["каталог справ не перебудовано — nysh cases build; потім "
                    "nysh cases owners --audit (клас sprava_starsha має зменшитись)"]
    return out


def _case_of(case_dir: str | Path) -> Path:
    from nyshporka.cases.register import case_path

    return case_path(case_dir)


def _resume_plan(here: Path, was: dict[str, Any], spec: tuple[str, str, str]) -> Plan:
    """План доробки після обриву: тека й прогони — з журналу (що обіцяно)."""
    from nyshporka.core.workspace import workspace
    from nyshporka.share import align

    root = workspace().hub
    frames_dir = align._frames_dir(here)
    local = [x.name for x in align.frames_sorted(frames_dir)] if frames_dir else []
    remote = _remote_manifest(here, local)
    if remote is not None:
        frames_dir = here
        names = sorted(str(f["name"]) for f in remote["frames"])
    else:
        assert frames_dir is not None
        names = local
    a, b = names.index(spec[1]), names.index(spec[2])
    p = Part(spr=str(was.get("spr") or ""), first=spec[1], last=spec[2], names=names[a:b + 1],
             pos=(a + 1, b + 1), shifra=str(was.get("shifra") or ""),
             key=str(was.get("key") or ""), dir=root / str(was.get("dir") or ""),
             runs={str(k): str(v) for k, v in (was.get("runs") or {}).items()})
    j = _read_json(here / JOURNAL)
    return Plan(case_dir=here, frames_dir=frames_dir, names=names, parts=[p],
                old_key=str(j.get("old_key") or ""), runs=[str(r) for r in j.get("runs") or []],
                remote=remote)


def _spans(parts: list[dict[str, Any]]) -> list[tuple[str, str]]:
    return [(str(p.get("first")), str(p.get("last"))) for p in parts]


def _link_probe(pl: Plan, p: Part) -> None:
    """Чи ляже жорстке посилання з теки плівки туди, де буде тека частини.

    🔴 Без проби `--add-part` (і автоосвіження в `text index --case`) на кадрах за
    junction на іншому томі писав журнал `adding`, заводив теку й падав на першому
    кадрі — і далі кожна розбивка цієї плівки відмовляла «незавершене додавання»
    (рецензія 09.12). Проба — до журналу: відмова нічого по собі не лишає."""
    if pl.remote is not None or not p.names or p.dir is None:
        return
    src = pl.frames_dir / p.names[0]
    home = p.dir if p.dir.is_dir() else p.dir.parent
    if not src.is_file() or not home.is_dir():
        return
    probe = home / f".nysh-link-probe-{os.getpid()}"
    try:
        os.link(src, probe)
    except OSError as exc:
        raise SplitError(
            f"жорстке посилання на кадри плівки не створюється ({exc}): тека частини на "
            f"іншому томі або файлова система їх не вміє. Скопіювати кадри (місце на диску "
            f"подвоїться) — --copy") from None
    with contextlib.suppress(OSError):
        probe.unlink()


def _frames(pl: Plan, p: Part, *, copy: bool) -> None:
    assert p.dir is not None
    p.dir.mkdir(parents=True, exist_ok=True)
    if pl.remote is not None:
        _remote_part(pl, p)
        return
    for name in p.names:
        src, dst = pl.frames_dir / name, p.dir / name
        if dst.exists():
            continue
        try:
            os.link(src, dst)
        except OSError as exc:
            if not copy:
                raise SplitError(
                    f"жорстке посилання на «{name}» не створилось ({exc}): тека "
                    f"частини на іншому томі або файлова система їх не вміє. "
                    f"Скопіювати кадри (місце на диску подвоїться) — --copy") from None
            shutil.copy2(src, dst)


def _remote_part(pl: Plan, p: Part) -> None:
    """Кадри в бакеті: частині — її рядки маніфесту й ті архіви, де вони лежать.

    Архів плівки один на всі справи, тож у ньому лишаються й чужі кадри; хмара
    бере з нього лише названі в маніфесті частини (`frames` архіву звужено).
    """
    from nyshporka.cloud.verify import REMOTE_FRAMES

    assert p.dir is not None and pl.remote is not None
    mine = set(p.names)
    data = {k: v for k, v in pl.remote.items() if k not in ("frames", "parts")}
    data["frames"] = [f for f in pl.remote["frames"] if str(f.get("name")) in mine]
    data["parts"] = [{**part, "frames": [n for n in part["frames"] if n in mine],
                      "frames_in_archive": len(part["frames"])}
                     for part in pl.remote["parts"] if mine & set(part["frames"])]
    data["split_from"] = {"first": p.first, "last": p.last, "from": p.pos[0], "to": p.pos[1]}
    _write_json(p.dir / REMOTE_FRAMES, data)


def _passport(pl: Plan, p: Part, root: Path) -> None:
    from nyshporka.cases import filmno as FN
    from nyshporka.cases import register as REG

    assert p.dir is not None
    REG.describe(p.dir, shifra=p.shifra, title=p.title, year_from=p.years[0],
                 year_to=p.years[1])
    side = p.dir / "_source.json"
    meta = _passport_json(side)
    _, old = _sidecar_strict(pl.case_dir)
    loader = _passport_json(pl.case_dir / "meta.json")
    for key in _PROVENANCE:
        value = old.get(key) or loader.get(key)
        if value and key not in meta:
            meta[key] = value
    # Імена кадрів частина успадковує від плівки — отже, і зсув їхніх номерів.
    shift = FN.shift_of(pl.case_dir, {**loader, **old})
    if shift:
        meta.setdefault(FN.FIELD, shift)
    # 🔴 Походження частини — у її паспорті: тека переїжджає й потрапляє до
    # колег, і «ці кадри вирізано з плівки такої-то» мусить їхати разом із нею.
    meta["split_from"] = {"dir": _rel(pl.case_dir, root), "first": p.first,
                          "last": p.last, "frames": len(p.names),
                          "from": p.pos[0], "to": p.pos[1]}
    if pl.remote is not None:
        meta["frames_remote"] = True
        if pl.remote.get("bucket"):
            meta["r2_bucket"] = pl.remote["bucket"]
        meta["r2_keys"] = [part["key"] for part in pl.remote["parts"]
                           if set(p.names) & set(part["frames"])]
    meta.pop("spr_to", None)
    _write_json(side, meta)


def _fs_meta(pl: Plan, p: Part) -> None:
    """Id кадрів FamilySearch — частині лише її власні."""
    from nyshporka.share import align

    assert p.dir is not None
    src = pl.frames_dir / align.FS_META
    if not src.is_file():
        return
    raw = _read_json(src)
    stems = {Path(n).stem for n in p.names}
    mine = {k: v for k, v in raw.items() if k in stems or k in p.names}
    if mine:
        _write_json(p.dir / align.FS_META, mine)


def _seg_cache(pl: Plan, p: Part) -> None:
    """Готова сегментація — під новий шлях, щоб перечитування не рахувало її знову."""
    from nyshporka.core.workspace import workspace
    from nyshporka.htr.run import seg_cache_dir

    assert p.dir is not None
    derived = workspace().derived
    src, dst = seg_cache_dir(pl.frames_dir, derived), seg_cache_dir(p.dir, derived)
    if not src.is_dir():
        return
    for name in p.names:
        for f in src.glob(f"{glob.escape(Path(name).stem)}.o*"):
            target = dst / f.name
            if target.exists():
                continue
            dst.mkdir(parents=True, exist_ok=True)
            try:
                os.link(f, target)
            except OSError:
                shutil.copy2(f, target)


def _split_run(pl: Plan, p: Part, run: str, root: Path) -> None:
    """Сторінки частини — у власний прогін із власною метою."""
    from nyshporka import htr_store as S
    from nyshporka.cloud.verify import META_NAME, QUARANTINE_NAME

    assert p.dir is not None
    src = S.htr_root() / run
    dst = S.htr_root() / p.runs[run]
    meta = _read_json(src / META_NAME)
    if not meta:
        return
    mine = set(p.names)
    stems = {Path(n).stem for n in p.names}
    dst.mkdir(parents=True, exist_ok=True)
    for stem in stems:
        for suffix in _PAGE_FILES:
            f = src / f"{stem}{suffix}"
            if f.is_file() and not (dst / f.name).exists():
                shutil.copy2(f, dst / f.name)
    new = {k: v for k, v in meta.items() if k not in _RUN_AGGREGATES}
    pages = {k: v for k, v in (meta.get("pages") or {}).items() if k in mine}
    rel_style = not Path(str(meta.get("case_dir") or "")).is_absolute()
    new.update(
        case_dir=_rel(p.dir, root) if rel_style else str(p.dir),
        case_key=p.key, frames_total=len(p.names), pages=pages,
        split_from={"run": run, "dir": _rel(pl.case_dir, root), "at": _now()})
    for key in ("failed", "quarantined"):
        if isinstance(meta.get(key), list):
            new[key] = [n for n in meta[key] if n in mine]
    # У побічних теках голосів `done` — число сторінок, у головній — «дочитано».
    new["done"] = (len(pages) if not isinstance(meta.get("done"), bool)
                   else all(n in pages for n in p.names))
    _write_json(dst / META_NAME, new)
    quar = _read_json(src / QUARANTINE_NAME)
    held = quar.get("pages") if isinstance(quar.get("pages"), dict) else None
    if held:
        kept = {k: v for k, v in held.items() if k in mine}
        if kept:
            _write_json(dst / QUARANTINE_NAME, {"version": 1, "pages": kept})


def _move_notes(pl: Plan) -> int:
    from nyshporka.pagestore import store as PS

    src = _pagestore_ref(pl.old_key) if pl.old_key else None
    if src is None:
        return 0
    moved = 0
    for p in pl.parts:
        if p.leftover or not p.notes:
            continue
        dst = _pagestore_ref(p.shifra)
        if dst is None:
            continue
        moved += PS.move_pages(src, dst, p.names)["pages"]
    return moved


def _mark_old(pl: Plan, root: Path) -> None:
    """Стара тека — не справа (`split_into`). Прогони плівки позначок не мають:
    живість їхніх сторінок рахує `cases.owners` із паспортів частин."""
    side = pl.case_dir / "_source.json"
    meta = _passport_json(side)
    meta["split_into"] = [p.key for p in pl.parts if not p.leftover]
    meta["split_at"] = _now()
    _write_json(side, meta)


def _forget_caches() -> None:
    from nyshporka import htr_store as S
    from nyshporka import library as L

    for fn in ("_sidecar_case", "load_library"):
        clear = getattr(getattr(L, fn, None), "cache_clear", None)
        if clear is not None:
            clear()
    S._RUNS_CACHE = None
    S._META_MEMO.clear()
    from nyshporka.cases import owners as OW

    OW.forget()


# ── пачка ────────────────────────────────────────────────────────────────────
@dataclass
class _Batch:
    """Що пачка відклала: перебудову каталогу й зміни стору — на один прохід у кінці."""

    rebuild: bool
    #: прогін → `True` (переписати в стор цілим, лише живими сторінками) /
    #: `False` (прибрати: теки прогону вже немає); остання дія перемагає
    store: dict[str, bool] = field(default_factory=dict)
    steps: int = 0


_BATCH: ContextVar[_Batch | None] = ContextVar("cases_batch", default=None)
BATCH_NOTE = "каталог справ і стор — одним проходом у кінці пачки"


@contextlib.contextmanager
def batch(*, rebuild: bool = True) -> Iterator[dict[str, Any]]:
    """Пачка розкладок, склейок і знять: каталог справ і стор — ОДИН раз у кінці.

    ⏱ Доти кожна тека платила свій прохід: перебудову каталогу (обхід усіх
    прогонів, хвилини на корпусі), з'єднання зі стором, перелік прогонів і
    робітників розбору в `ensure_all` — 30.11.2026 ~3 хв на плівку при мірилі
    «вся віддача обходу — 30 хв». Тут `split`, `undo`, `join` і зняття склейки
    лише записують, які прогони прибрати і які зібрати; у кінці — одна
    перебудова (`rebuild`), одне прибирання й один `ensure_all` на всю пачку.

    Прохід у кінці йде й після винятку: зроблені теки мусять потрапити в пошук.
    Вкладена пачка зливається із зовнішньою. Звіт кінця — у словнику, який
    повертає `with` (заповнюється на виході).
    """
    if _BATCH.get() is not None:
        yield {"catalog": False, "store": 0, "dropped": 0, "notes": [BATCH_NOTE]}
        return
    b = _Batch(rebuild=rebuild)
    token = _BATCH.set(b)
    out: dict[str, Any] = {"catalog": False, "store": 0, "dropped": 0, "notes": []}
    try:
        yield out
    finally:
        _BATCH.reset(token)
        if b.steps:
            out.update(_flush(b))


def _flush(b: _Batch) -> dict[str, Any]:
    from nyshporka.search import store as ST

    _forget_caches()
    out: dict[str, Any] = {"catalog": False, "store": 0, "dropped": 0, "notes": []}
    _catalog(b.rebuild, out)
    drop = [r for r, keep in b.store.items() if not keep]
    fresh = [r for r, keep in b.store.items() if keep]
    if ST.exists():
        try:
            out["dropped"] = _drop_from_store(drop)
            out["store"] = (sum(1 for _ in ST.ensure_all(fresh, force=True, optimize=False))
                            if fresh else 0)
        except Exception as exc:
            out["notes"].append(f"текстовий стор не оновився ({exc}) — "
                                f"nysh text index --case <справа>")
    return out


def _catalog(rebuild: bool, out: dict[str, Any]) -> None:
    """Перебудувати каталог справ — або відкласти (пачка, `rebuild=False`)."""
    from nyshporka.cases import db

    b = _BATCH.get()
    if b is not None:
        b.steps += 1
        out["notes"].append(BATCH_NOTE)
        return
    if not rebuild:
        out["notes"].append("каталог справ не перебудовано (відкладено) — "
                            "після останньої теки пачки: nysh cases build")
        return
    try:
        db.rebuild(rescan=True)
        out["catalog"] = True
    except Exception as exc:
        out["notes"].append(f"каталог справ не перезібрався ({exc}) — nysh cases build")


def sync_store(drop: list[str], fresh: list[str], out: dict[str, Any]) -> None:
    """Прибрати `drop` зі стору й зібрати `fresh` — зараз або в кінці пачки."""
    from nyshporka.search import store as ST

    b = _BATCH.get()
    if b is not None:
        for run in drop:
            b.store.pop(run, None)
            b.store[run] = False
        for run in fresh:
            b.store.pop(run, None)
            b.store[run] = True
        b.steps += 1
        return
    if not ST.exists():
        return
    try:
        _drop_from_store(drop)
        if fresh:
            out["store"] = sum(1 for _ in ST.ensure_all(fresh, force=True, optimize=False))
    except Exception as exc:
        out["notes"].append(f"текстовий стор не оновився ({exc}) — "
                            f"nysh text index --case <справа>")


def _reindex(pl: Plan, *, rebuild: bool = True) -> dict[str, Any]:
    """Каталог справ і текстовий стор: нове показати пошуку, плівку — переписати.

    ⏱ Перебудова каталогу — це обхід усього диска (хвилини на тисячах справ), а
    стор чіпає лише прогони цієї теки. Пачка тек відкладає каталог
    (`rebuild=False`) і перебудовує його один раз у кінці: інакше десять тек
    платили десять повних обходів (14.10.2026: ~3 хв на теку).
    """
    from nyshporka.cases import owners as OW

    _forget_caches()
    out: dict[str, Any] = {"catalog": False, "store": 0, "notes": []}
    _catalog(rebuild, out)
    fresh = {n for p in pl.parts if not p.leftover for n in p.runs.values()}
    # 🔴 Прогони плівки — у `fresh`, а не в `drop`: стор переписує їх цілими,
    # лише живими сторінками (`_write_parsed` → `_delete_run`). Кадри «-» і
    # частини без прогону лишаються в пошуку під плівкою.
    fresh |= set(pl.runs) | set(OW.touched_runs(pl.case_dir, pl.frames_dir))
    sync_store([], sorted(fresh), out)
    return out


def _drop_from_store(runs: list[str]) -> int:
    """Прибрати прогони зі стору: одне з'єднання, одна транзакція. Скільки прибрано."""
    from nyshporka.search import store as ST

    if not runs:
        return 0
    n = 0
    conn = ST.connect(migrate=True)
    try:
        for run in runs:
            for (run_id,) in conn.execute("select id from runs where run=?", (run,)).fetchall():
                ST._delete_run(conn, int(run_id))
                n += 1
        conn.commit()
    finally:
        conn.close()
    return n


# ── зняти ────────────────────────────────────────────────────────────────────
def undo_plan(case_dir: str | Path) -> dict[str, Any]:
    """Що зняла б `undo`, — нічого не чіпаючи (`--undo --dry-run`).

    🔴 04.11.2026 `nysh cases split <тека> --undo --dry-run` справді знімав
    розбивку: гілка `undo` стояла в операції раніше за `dry_run`. Тут — ті самі
    перевірки, що в `undo`, без жодного запису."""
    from nyshporka import htr_store as S
    from nyshporka.cases.register import case_path
    from nyshporka.cloud.verify import META_NAME
    from nyshporka.core.workspace import workspace

    d = case_path(case_dir)
    root = workspace().hub
    journal = _read_journal(d / JOURNAL)
    if not journal:
        raise SplitError(f"розбивки в теці немає (файла {JOURNAL} не знайдено): {d}")
    _refuse_mixed(journal)
    parts: list[dict[str, Any]] = []
    kept: list[str] = []
    for part in journal.get("parts") or []:
        if not part.get("dir"):
            continue
        gone: list[str] = []
        for old, new in (part.get("runs") or {}).items():
            run_dir = S.htr_root() / str(new)
            if not run_dir.is_dir():
                continue
            if _read_json(run_dir / META_NAME).get("split_from", {}).get("run") != old \
                    or not _run_is_copy(run_dir, S.htr_root() / str(old)):
                kept.append(f"прогін {new}: змінено після розбивки — лишився б")
                continue
            gone.append(str(new))
        parts.append({"dir": str(part["dir"]), "shifra": part.get("shifra") or "",
                      "runs_removed": gone, "dir_exists": (root / str(part["dir"])).is_dir()})
    return {"case_dir": _rel(d, root), "dry_run": True, "parts": parts,
            "runs_removed": [r for p in parts for r in p["runs_removed"]],
            "runs_restored": [str(r) for r in journal.get("runs") or []], "kept": kept}


def _refuse_mixed(journal: dict[str, Any]) -> None:
    """Повне зняття не зносить разом зі старою розбивкою додані частини (і
    навпаки): спершу `--undo-part` кожної доданої (рецензія кроку Б, п. 5)."""
    real = [e for e in journal.get("parts") or [] if e.get("dir")]
    added = [e for e in real if e.get(ADDED)]
    if added and len(added) < len(real):
        keys = ", ".join(str(e.get("key") or e.get("spr")) for e in added)
        raise SplitError(f"у журналі поруч зі старою розбивкою — додані частини ({keys}): "
                         f"спершу nysh cases split <тека> --undo-part <ключ> для кожної")


def undo(case_dir: str | Path, *, rebuild: bool = True) -> dict[str, Any]:
    """Зняти розбивку: прибрати лише те, що вона створила, і повернути позначки.

    `rebuild=False` — каталог справ не перебудовувати (пачка знять: один
    `nysh cases build` у кінці). Доти зняття перебудовувало каталог завжди, хоч
    `--no-rebuild` передано: 15–25 хв на кожну плівку (30.11.2026). Стор
    оновлюється в обох випадках."""
    from nyshporka import htr_store as S
    from nyshporka.cases.register import case_path
    from nyshporka.cloud.verify import META_NAME
    from nyshporka.core.workspace import workspace
    from nyshporka.share import align

    d = case_path(case_dir)
    root = workspace().hub
    journal = _read_journal(d / JOURNAL)
    if not journal:
        raise SplitError(f"розбивки в теці немає (файла {JOURNAL} не знайдено): {d}")
    _refuse_mixed(journal)
    frames_dir = align._frames_dir(d) or d
    kept: list[str] = []
    gone_runs: list[str] = []
    src_ref = _pagestore_ref(str(journal.get("old_key") or ""))
    # паспорт — до першого кроку: побитий зупиняє зняття, а не лишає його навпіл
    passport = d / "_source.json"
    meta = _passport_json(passport)
    for part in journal.get("parts") or []:
        if not part.get("dir"):
            continue
        _remove_part(part, d, root, frames_dir, src_ref, kept, gone_runs)
    meta.pop("split_into", None)
    meta.pop("split_at", None)
    # журнал завела додана частина (`add_part`) на вже знятій склейками чи
    # позначеній теці — повернути позначку, яка була до неї
    if journal.get("split_into_before"):
        meta["split_into"] = journal["split_into_before"]
    if journal.get("made_passport") and not {k for k in meta if k != "unidentified"}:
        passport.unlink(missing_ok=True)
    elif passport.is_file():
        _write_json(passport, meta)
    for run in journal.get("runs") or []:
        # Застаріла позначка (розбивки до обліку власників): прогін плівки був
        # схований цілим — зняти, інакше зняття розбивки сховало б його текст.
        f = S.htr_root() / str(run) / META_NAME
        m = _read_json(f)
        if m.pop("superseded", None) is not None:
            _write_json(f, m)
    (d / JOURNAL).unlink(missing_ok=True)
    from nyshporka.cases import owners as OW

    OW.touch("cases split --undo", folders=[d])
    _forget_caches()
    index: dict[str, Any] = {"catalog": False, "store": 0, "notes": []}
    _catalog(rebuild, index)
    fresh = {str(r) for r in journal.get("runs") or []} | set(OW.touched_runs(d, frames_dir))
    sync_store(gone_runs, sorted(fresh - set(gone_runs)), index)
    return {"case_dir": _rel(d, root), "runs_removed": gone_runs, "kept": kept,
            "notes": index["notes"]}


def _run_is_copy(new: Path, old: Path) -> bool:
    """Чи прогін частини досі дослівна вибірка зі старого — тоді його можна прибрати."""
    for f in new.iterdir():
        if f.name.startswith("_"):
            continue
        if not (old / f.name).is_file() or not filecmp.cmp(f, old / f.name, shallow=False):
            return False
    return True
