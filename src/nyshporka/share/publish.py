"""📤 Зібрати свій декод у пакет: від шифри до файлу й рядка каталогу.

Порядок тут не випадковий: спершу збираємо ЗАЯВУ (що це за справа, скільки
кадрів, чим читали), проганяємо її крізь ворота — і лише тоді пишемо файл.
Зворотний порядок (зібрати, потім перевірити) залишає на диску пакет, який не
можна віддавати, і рано чи пізно хтось його однаково віддасть.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
from pathlib import Path
from typing import Any

from nyshporka.share import (
    align,
    bundle,
    catalog,
    fingerprint,
    gates,
    journal,
    opys,
    opys_check,
    znimok,
)
from nyshporka.share import segment as SG
from nyshporka.share.bundle import Manifest
from nyshporka.share.profile import DEFAULT_LICENSE


class PublishError(RuntimeError):
    """Пакет не зібрати — з названою причиною."""


def resolve_runs(scope: str, *,
                 skip: tuple[str, ...] | list[str] = ()) -> tuple[list[Path], dict[str, Any]]:
    """Теки прогонів для справи або для одного прогону, разом із голосами.

    🔴 Голоси добираються ЗАВЖДИ. Справу читають двома моделями, і пакет із
    однією з них виглядає повним: сторінки на місці, знаменник сходиться, а
    другого прочитання просто немає — і отримувач про це не дізнається.
    """
    from nyshporka import htr_store as S
    from nyshporka.cloud.verify import voice_dirs
    from nyshporka.core.workspace import workspace

    scope = (scope or "").strip()
    if not scope:
        raise PublishError("не названо, що пакувати: шифра справи або ім'я прогону")
    zn = znimok.potochnyi()
    try:
        # Пачка вже знає прогони справи (`share/znimok.py`): перелік усього
        # простору в кожному воркері — гігабайт пам'яті й хвилини перебудов.
        got = zn.oblast(scope) if zn is not None else None
        if got is None:
            got = S.runs_for_scope(scope)
    except ValueError as exc:
        raise PublishError(str(exc)) from exc
    if got.get("kind") not in ("case", "run"):
        # 🔴 Серія фонду — не справа. Шифру, якої не розібрав резолвер,
        # пошук чесно розуміє як серію і збирає прогони за хвостом цифр:
        # «ДАВіО ф.792 оп.1 спр.25» так зібрало чужий прогін `25-1-182`, і
        # пакет поїхав би з чужим текстом під цією шифрою.
        keys = ", ".join(got.get("keys") or []) or "—"
        raise PublishError(
            f"«{scope}» не розпізнано як одну справу (знайдено серію: {keys}). "
            "Назвіть справу ключем, напр. DAVO/792/25")
    rows = got.get("rows") or []
    if got.get("kind") == "run" and any(r.get("plivka") for r in rows):
        # 🔴 Прогін плівки, чиї сторінки забрали справи: його живе — кадри поза
        # справами, і під шифрою справи вони б поїхали в пул чужим текстом.
        raise PublishError(
            f"«{scope}» — прогін плівки, не справа: її кадри розійшлись по справах "
            f"(`nysh cases owners --audit`). Віддавайте справи, які їх забрали")
    rows = [r for r in rows if not r.get("plivka")]
    if not rows:
        raise PublishError(
            f"для «{scope}» прочитаного немає. Що є взагалі: nysh text state")
    root = workspace().htr_reports
    dirs: list[Path] = []
    for r in rows:
        d = root / str(r.get("name") or "")
        if not d.is_dir():
            continue
        if d not in dirs:
            dirs.append(d)
        for v in voice_dirs(d):
            # 🔴 Голос без мети — невідомо, якою моделлю читали, і ворота
            # відмовили б через нього ВСЬОМУ пакету. Такий голос не їде.
            if v not in dirs and (v / bundle.META_NAME).is_file():
                dirs.append(v)
    dirs, skipped = choose_voices(dirs, str(got.get("key") or ""), skip=skip,
                                  own=[str(r.get("name") or "") for r in rows])
    dirs = _align_live_view(dirs, skipped)
    got["skipped_runs"] = skipped
    if not dirs:
        why = "; ".join(f"{s['run']}: {s['why']}" for s in skipped)
        raise PublishError(f"теки прогонів для «{scope}» немає на диску"
                           + (f" (відкинуто: {why})" if why else ""))
    return dirs, got


_LIVE_VIEW: list[Path] = []


def _align_live_view(dirs: list[Path], skipped: list[dict[str, str]]) -> list[Path]:
    """Прогони, частину сторінок яких сховала таблиця `align` (крок Б обліку
    власників), — у пакет лише живими сторінками.

    Під одним ключем справи лежать читач (пул, інша зйомка) і частина з текстом
    плівки; на кадрі таблиці живе одна сторінка тієї самої лінії, друга —
    сховано. Пакет із теки прогону цілою віз би обидві: той самий аркуш двічі
    під двома іменами (`frame_0002` і `0001`). Тут такий прогін іде копією теки
    без схованих сторінок (тимчасова тека з тим самим іменем, мета — з тими
    самими сторінками); прогін, у якого не лишилось жодної, не їде. Решта
    прогонів — як були (зведені справи склейок цим не зачеплено)."""
    import atexit
    import tempfile

    from nyshporka.cases import owners as OW

    zn = znimok.potochnyi()
    repl = (zn.zamineno if zn is not None and all(d.name in zn.imena for d in dirs)
            else OW.replaced_bulk([d.name for d in dirs]))
    if not repl:
        return dirs
    out: list[Path] = []
    base: Path | None = None
    for d in dirs:
        if not repl.get(d.name):
            out.append(d)
            continue
        hid = (zn.skhovano.get(d.name) if zn is not None and repl is zn.zamineno
               else OW.hidden(d.name)) or frozenset()
        files = [f for f in d.iterdir() if f.is_file()]

        def gone(name: str, hid: frozenset[str] = hid) -> bool:
            parts = name.split(".")
            return any(".".join(parts[:i]) in hid for i in range(1, len(parts)))

        if not any(f.name.endswith(".txt") and not gone(f.name) for f in files):
            skipped.append({"run": d.name, "why": "усі сторінки замінено живими сторінками "
                                                  "тієї самої лінії під цим ключем (align)"})
            continue
        if base is None:
            base = Path(tempfile.mkdtemp(prefix="nysh_pack_live_"))
            _LIVE_VIEW.append(base)
            atexit.register(shutil.rmtree, base, True)
        view = base / d.name
        view.mkdir()
        for f in files:
            if gone(f.name) or f.name == bundle.META_NAME:
                continue
            shutil.copy2(f, view / f.name)
        meta = _meta_of(d)
        if isinstance(meta.get("pages"), dict):
            meta["pages"] = {k: v for k, v in meta["pages"].items()
                             if OW.stem_of(k) not in hid}
        (view / bundle.META_NAME).write_text(json.dumps(meta, ensure_ascii=False, indent=1),
                                             encoding="utf-8")
        out.append(view)
    return out


def _meta_of(d: Path) -> dict[str, Any]:
    from nyshporka.utils.atomic import CorruptFileError, read_json

    try:
        raw = read_json(d / bundle.META_NAME, default={})
    except CorruptFileError:
        return {}
    return raw if isinstance(raw, dict) else {}


#: Чому прогін не їде в пакет: його прийнято із Супряги.
_WHY_SHARED = "чужий прийнятий прогін — його віддає автор, не ви"


def choose_voices(dirs: list[Path], key: str, *,
                  skip: tuple[str, ...] | list[str] = (),
                  own: tuple[str, ...] | list[str] = ()) -> tuple[list[Path], list[dict[str, str]]]:
    """Які прогони справи — голоси пакета, а які лишаються вдома. І чому.

    🔴 «Усі теки з ключем справи» — не те саме, що «прочитання справи». На
    живому просторі серед них стояли:

    * **заміри** (`control_run`): латинська модель по кириличному аркушу,
      прогнана, щоб ДОВЕСТИ, що польських вставок немає, — 942 сторінки
      сміттєвого тексту, які в пакеті стали б рівноправним голосом;
    * **проби**: 15 і 40 кадрів тією самою моделлю, яка потім прочитала всі
      602 — їхні рядки вдруге лягали б у знаменник і в хеш змісту;
    * **сусіди за префіксом**: `voice_dirs` бере будь-яку теку `<прогін>-*`,
      і для короткого імені `010241` туди потрапляли прогони ІНШИХ справ;
    * **чужі прийняті** (`shared`): їх уже віддав автор, і перепакувати їх
      від свого імені не можна.

    Проба впізнається не за іменем, а за змістом: її сторінки цілком входять
    у повніший прогін ТІЄЇ САМОЇ моделі. Прогони однієї моделі по різних
    частинах справи (сторінки не вкладені) лишаються обидва.

    `skip` — імена прогонів, які людина чи агент прибрали явно.

    `own` — прогони, які відбір справи (`runs_for_scope`) уже визнав за цю
    справу: за прив'язкою `cases bind` чи за текою кадрів. 🔴 `case_key` у
    меті — шифра паспорта НА МИТЬ прогону, і після `nysh case --shifra` він
    застаріває. 29.09 сімнадцять справ Нікополя, переведених з оп. 1 на оп. 3,
    так відмовили цілком: «прогін іншої справи (ДАДнО 193-1-201)», а
    `cases bind` не допомагав, бо тут його ніхто не питав. Ключ мети лишається
    сторожем лише для решти — сусідів за префіксом (`voice_dirs`), і сусід, що
    читав ту саму теку кадрів або прив'язаний до справи, — теж свій.
    """
    from nyshporka import htr_store as S

    skipped: list[dict[str, str]] = []
    keep: list[tuple[Path, dict[str, Any], set[str]]] = []
    want = S._canon_case_key(key) if key else ""
    skip_set = {str(s).strip() for s in skip if str(s).strip()}
    try:
        from nyshporka.cases import owners as OW

        zn = znimok.potochnyi()
        films = zn.plivky if zn is not None else OW.film_runs()
    except Exception:
        films = set()
    own_set = {n for n in own if n}
    bound = S._bound_runs() if want else {}
    own_frames = {S.frames_dir_key(_meta_of(d).get("case_dir"))
                  for d in dirs if d.name in own_set} - {""}
    for d in dirs:
        meta = _meta_of(d)
        if d.name in skip_set:
            skipped.append({"run": d.name, "why": "прибрано явно (--skip-run)"})
            continue
        its = str(meta.get("case_key") or "")
        if d.name in bound:
            ours = S._canon_case_key(bound[d.name] or "") == want
        else:
            ours = (d.name in own_set
                    or S.frames_dir_key(meta.get("case_dir")) in own_frames)
        inshoi = (f"прогін іншої справи ({its})"
                  if want and its and not ours and S._canon_case_key(its) != want else "")
        if meta.get("shared"):
            skipped.append({"run": d.name, "why": inshoi or _WHY_SHARED})
            continue
        if meta.get("superseded") or d.name in films:
            skipped.append({"run": d.name, "why": "прогін збірної теки, розкладеної "
                                                  "на справи (читання плівки)"})
            continue
        if meta.get("control_run"):
            skipped.append({"run": d.name, "why": "вимірювальний прогін "
                                                  "(control_run), а не прочитання"})
            continue
        if inshoi:
            skipped.append({"run": d.name, "why": inshoi})
            continue
        pages = {p.name for p in d.glob(bundle.PACKED_TEXT)}
        keep.append((d, meta, pages))

    # 🔴 Проба читає ТІ САМІ кадри, що й повніший прогін. Прогони різних тек
    # кадрів (алфавітні підтеки картотеки) мають кожен своє `0001.txt…`, і за
    # самими іменами менша літера виглядала б пробою більшої — і мовчки
    # випадала б із пакета.
    fkeys = [S.frames_dir_key(m.get("case_dir")) for _, m, _ in keep]

    def _same_frames(i: int, j: int) -> bool:
        return not (fkeys[i] and fkeys[j] and fkeys[i] != fkeys[j])

    out: list[Path] = []
    for i, (d, meta, pages) in enumerate(keep):
        model = str(meta.get("model") or "")
        wider = next((o for j, (o, m, p) in enumerate(keep)
                      if j != i and str(m.get("model") or "") == model and model
                      and _same_frames(i, j)
                      and pages <= p and (len(p) > len(pages) or j < i)), None)
        if wider is not None and pages:
            skipped.append({"run": d.name,
                            "why": f"пробний: усі його {len(pages)} стор. є в "
                                   f"повнішому прогоні {wider.name} тієї самої моделі"})
            continue
        out.append(d)
    return out, skipped


def _frame_set(home: Path, total: int) -> str:
    """Один ідентифікатор набору, якщо паспорт знає хеш КОЖНОГО кадру.

    Не дає права накладати рамки на зображення. Для цього є align.
    """
    from nyshporka.cases.register import read_sidecar

    side = read_sidecar(home)
    for block, algo, size in (("files", "sha256", 64), ("pages", "md5", 32)):
        rows = side.get(block)
        if not isinstance(rows, list) or not total or len(rows) != total:
            continue
        hashes = [str(r.get(algo) or "").lower() for r in rows if isinstance(r, dict)]
        if len(hashes) == total and all(re.fullmatch(f"[0-9a-f]{{{size}}}", h) for h in hashes):
            return hashlib.sha256((algo + ":" + ",".join(hashes)).encode()).hexdigest()
    return ""


def _shooting_home(key: str, dirs: list[Path]) -> Path | None:
    """У справи з кількома джерелами паспорт вибирає прогін.

    Лише зареєстровані теки цієї справи. Шлях з мети (стейджинг,
    хмарний слот) сам собою не дає права читати паспорт або кадри.
    """
    from nyshporka import htr_store as S
    from nyshporka.cases.register import read_sidecar
    from nyshporka.core.workspace import workspace
    from nyshporka.library import library_lookup

    try:
        rows = align._rows_of(library_lookup().entries, key)
    except (OSError, ValueError):
        return None
    paths = [workspace().hub / p for row in rows
             for p in [row.get("path"), *(row.get("extra_paths") or [])] if p]
    if len(paths) < 2:
        return None

    def root(p: Path) -> Path:
        return (p.parent if p.name == align.FRAMES_SUBDIR else p).resolve()

    homes = {root(p) for p in paths}
    if len(homes) < 2:
        return None
    sources: dict[Path, str] = {}
    for home in homes:
        side = read_sidecar(home)
        # Різні номери плівок самі по собі нічого не доводять. Справа
        # може продовжуватися на наступній плівці. Вимагаємо власних
        # переліків кадрів, не застосовуємо до розкладених частин.
        if side.get("split_from") or not (side.get("files") or side.get("pages")):
            continue
        source = side.get("fetched_ref") or side.get("dgs") or side.get("source")
        if source:
            sources[home] = str((side.get("fetched_from"), source))
    if len(set(sources.values())) < 2:
        return None
    selected: dict[str, tuple[Path, str]] = {}
    for d in dirs:
        raw = _meta_of(d).get("case_dir")
        path = S.under_raw(raw) if raw else None
        if not path or (home := root(path)) not in sources:
            raise PublishError(f"У справи кілька зйомок. Перевірте теку кадрів прогону {d.name}.")
        selected.setdefault(sources[home], (home, d.name))
    if len(selected) != 1:
        names = ", ".join(name for _, name in selected.values())
        raise PublishError(f"У справи кілька зйомок. Пакуйте кожну окремо за назвою "
                           f"прогону (nysh share pack <прогін>): {names or key}")
    return next(iter(selected.values()))[0]


def _case_block(scope_info: dict[str, Any], case_dir: Path | None) -> dict[str, Any]:
    """Шифра й опис справи — з паспорта теки, а не з нашого ключа.

    🔴 `key_local` їде довідково й ніколи як ідентичність: опис у ньому може
    бути припущеним (опис за замовчуванням фонду) чи невідомим (`_`), тож в
    іншого дослідника та сама справа дістане інший ключ (`align` пояснює).
    """
    from nyshporka.cases.register import parse_shifra, read_sidecar

    key = str(scope_info.get("key") or "")
    shifra = str(scope_info.get("shifra") or "")
    side = read_sidecar(case_dir) if case_dir else {}
    shifra = str(side.get("shifra") or shifra)
    out: dict[str, Any] = {"shifra": shifra, "key_local": key}
    if shifra:
        try:
            s = parse_shifra(shifra)
            out.update(repo=s.repo, fond=s.fond, opys=s.opys, spr=s.spr)
        except Exception:
            pass
    for src, dst in (("title", "title"), ("place", "place")):
        if side.get(src):
            out[dst] = side[src]
    # Жанр — кодом зі словника пакета, а не вільним текстом паспорта: картка
    # фільтрує каталог за ним, а в дослідницьких паспортах поле зветься
    # `record_type` і пишеться як завгодно («Ревізькі казки причту…»).
    code, types = opys.genre(side, str(out.get("title") or ""))
    if code:
        out["doc_type"] = code
    if types:
        out["record_types"] = types
    out.update(opys.sidecar_extras(side))
    raw_years = ([] if opys.sidecar_years_from_fs(side)
                 else [side.get("year_from"), side.get("year_to")])
    years = [int(y) for y in raw_years
             if isinstance(y, (int, str)) and str(y).isdigit()]
    if years:
        out["years"] = [min(years), max(years)]
    places = side.get("villages_from_index") or side.get("covers")
    if isinstance(places, list) and places:
        from nyshporka.share import card as K

        out["places"] = [str(p) for p in places][:K.MAX_PLACES]
    elif side.get("place"):
        out["places"] = [str(side["place"])]
    return out


def _normalize_shifra(case: dict[str, Any], key: str) -> dict[str, Any]:
    """Шифра, яку розбирає резолвер, — навіть коли паспорт записав її інакше.

    🔴 Паспорти тримають шифру як завгодно: «ДАВіО ф.726 оп.1 спр.26»,
    «Р-93-3-19» без архіву, «ДАЖО 178-51-418 (арк. сільської секції)».
    Резолвер таких не розбирає, і справа йшла б у каталог під шифрою, за
    якою її ніхто не знайде. Ключ справи відомий — тоді в маніфест іде його
    канонічна шифра, а запис паспорта лишається поруч довідково.
    """
    from nyshporka.core.casekey import UNKNOWN
    from nyshporka.pagestore import resolve_case

    raw = str(case.get("shifra") or "")
    try:
        own = resolve_case(raw)
    except Exception:
        own = None
    ref = own
    if own is not None and own.opys and own.opys != UNKNOWN:
        if "." not in own.opys:
            return case
    elif key:
        try:
            ref = resolve_case(key)
        except Exception:
            ref = own
    if ref is None:
        return case
    if not ref.opys or ref.opys == UNKNOWN or "." in ref.opys:
        # Супряга з клієнтом 0.62 приймає APRAD/44/30.4/1187, але відхиляє
        # «APRad 44-30.4-1187». Відомий опис з паспорта має перевагу над ключем теки.
        # 🔴 Опис невідомий: шифру пул розбирає лише у формі ключа
        # (`HUNGARICANA/12/_/158`). Форму «HUNGARICANA 12-_-158» резолвер
        # клієнта приймає, а пул — ні, і заливка падала 400 «немає ні шифри,
        # ні архіву з номерами» (13.10.2026, перепис Закарпаття 1921).
        if raw == ref.key:
            return case
        out = {**case, "shifra": ref.key}
        if raw:
            out["shifra_pasport"] = raw
        return out
    from nyshporka.library import _shifra

    canon = _shifra(ref.repo, ref.fond, ref.opys, ref.spr)
    try:
        if resolve_case(canon).key != ref.key:
            return case
    except Exception:
        return case
    out = {**case, "shifra": canon, "repo": ref.repo, "fond": ref.fond,
           "opys": ref.opys, "spr": ref.spr}
    if raw and raw != canon:
        out["shifra_pasport"] = raw
    return out


def _teky_pasportu(case_dir: Path | None) -> list[Path]:
    """Тека справи й теки, з яких її сторінки відрендерено (`rendered_from`).

    🔴 Справу, читану з PDF, рушій бачить як теку відрендерених сторінок, і
    паспорт цієї теки каже лише «рендер із PDF для HTR-черги». Звідки PDF —
    знає паспорт теки ПОРУЧ із самим PDF. Заміряно 28.09.2026: у пулі стояло
    822 книги без посилання на скани, і для 298 з них посилання лежало саме
    там — у паспорті теки-джерела або в її `meta.json`.
    """
    from nyshporka.cases.register import read_sidecar

    if case_dir is None:
        return []
    out = [Path(case_dir)]
    try:
        from nyshporka.core.workspace import workspace

        root: Path | None = workspace().hub
    except Exception:
        root = None
    for rel in read_sidecar(Path(case_dir)).get("rendered_from") or []:
        p = Path(str(rel))
        bazy = [x for x in (root, Path(case_dir)) if x is not None]
        for cand in ([p] if p.is_absolute() else [b / p for b in bazy]):
            if cand.parent.is_dir() and cand.parent not in out:
                out.append(cand.parent)
                break
    return out


def _ref_z_adresy(url: str) -> dict[str, str] | None:
    """Ідентифікатор зйомки з адреси сканів — або None для чужого хоста.

    Одне правило на `--link` і на паспорт: розійдуться — і та сама адреса
    Commons із прапорця стане посиланням, а з паспорта ні. Так і було:
    `source_url` паспорта їхав як `url`, якого пул не приймає, і скани
    губились дорогою.
    """
    from urllib.parse import unquote

    url = str(url or "").strip()
    if not url:
        return None
    commons = re.search(r"commons\.wikimedia\.org/wiki/(?:File|Файл):([^?#]+)",
                        unquote(url), re.IGNORECASE)
    if commons:
        return {"source": "commons", "ref": f"file:{commons.group(1)}", "url": url}
    from nyshporka.core import scan_hosts

    # Пряма адреса файлу (і мініатюра): назва в Commons — сегмент після тек хеша.
    imia = scan_hosts.commons_name(url)
    if imia:
        return {"source": "commons", "ref": f"file:{imia}", "url": url}
    dgs = re.search(r"familysearch\.org/.*?(?:imageGroupNumbers=|/film/|dgs[:=])"
                    r"(\d{6,9})", url, re.IGNORECASE)
    if dgs:
        return {"source": "fs", "ref": f"dgs:{dgs.group(1)}", "url": url}
    # Та сама форма, що пише сайдкар (`viewer_id` → `file:<id>`).
    archium = re.search(r"archium\.[\w.-]+/file-viewer/(\d+)", url, re.IGNORECASE)
    if archium:
        return {"source": "archium", "ref": f"file:{archium.group(1)}", "url": url}
    # Сканотека ПТГ: одиниця фонду (`id1703-sy160-se`) у будь-якій із її баз.
    from nyshporka.core import skanoteka

    unit = skanoteka.from_url(url)
    if unit is not None:
        return {"source": skanoteka.SOURCE, "ref": unit.ref, "url": unit.url}
    # Szukaj w Archiwach (державні архіви Польщі): зйомка — одиниця порталу.
    # Адреса окремого скана (`/skan/-/skan/<hash>`) одиниці не називає.
    from nyshporka.core import szukaj

    sz_unit = szukaj.from_url(url)
    if sz_unit is not None:
        return {"source": szukaj.SOURCE, "ref": sz_unit.ref, "url": sz_unit.url}
    # Сервер сканів AGAD: зйомка — книга Метрики Коронної (`mk:183`).
    from nyshporka.core import agad

    book = agad.from_url(url)
    if book is not None:
        return {"source": agad.SOURCE, "ref": book.ref, "url": book.url}
    # Той самий сервер, метричні зеспіли: зйомка — одиниця зеспілу.
    zes = agad.zespol_from_url(url)
    if zes is not None:
        return {"source": agad.SOURCE, "ref": zes.ref, "url": zes.url}
    # Hungaricana: зйомка — том бібліотеки порталу (переглядач чи тека на CDN).
    from nyshporka.core import hungaricana

    vol = hungaricana.from_url(url)
    if vol is not None:
        return {"source": hungaricana.SOURCE, "ref": vol.ref, "url": vol.url}
    # Polona (Biblioteka Narodowa): зйомка — об'єкт за UUID; стара адреса
    # `item/…` перекладається API сайту, без відповіді зйомки не називає.
    from nyshporka.core import polona

    item = polona.resolve(url)
    if item is not None:
        return {"source": polona.SOURCE, "ref": item.ref, "url": item.url}
    # OpenHeritage, Google Drive, Flickr, Internet Archive, Matricula, epaveldas,
    # Raduraksti — лише розбір адреси, той самий модуль кличе й сервер.
    z = scan_hosts.from_url(url)
    if z is not None:
        return {"source": z.source, "ref": z.ref, "url": z.url}
    return _govua(url)


#: Джерело сканів «сайт державної установи України» (`*.gov.ua`): обласні архіви викладають
#: справи на власних сайтах (ДАХО — archives.kh.gov.ua, файли на daho.archives.gov.ua).
#: Рішення дослідника 27.11.2026: хост `.gov.ua` — відоме джерело без окремих перевірок архіву.
GOVUA = "govua"


def _govua(url: str) -> dict[str, str] | None:
    """Адреса на `*.gov.ua` — зйомка `govua:url:<адреса>`; інакше None.

    Хост звіряється розібраним, а не підрядком: `gov.ua.example.com` чи `…?x=.gov.ua` — не те.
    Лише http(s) і без логіна в адресі: портал робить із неї посилання для людей."""
    from urllib.parse import urlparse, urlunparse

    try:
        u = urlparse(str(url or "").strip())
        host = (u.hostname or "").lower()
    except ValueError:
        return None
    if u.scheme not in ("http", "https") or u.username or u.password:
        return None
    if not (host == "gov.ua" or host.endswith(".gov.ua")):
        return None
    clean = urlunparse((u.scheme, u.netloc.lower(), u.path or "/", "", u.query, ""))
    return {"source": GOVUA, "ref": f"url:{clean}", "url": str(url).strip()}


def _commons_nazvy(raw: Any) -> list[str]:
    """Назви файлів Commons: багатотомна справа пише їх через «;»."""
    out = []
    for chast in str(raw or "").split(";"):
        imia = chast.strip().removeprefix("File:").removeprefix("Файл:").strip()
        if imia:
            out.append(imia)
    return out


def refs_from_sidecar(case_dir: Path | None) -> list[dict[str, str]]:
    """Стабільні посилання на джерело зйомки — єдине, що не залежить від нас.

    Ключ справи в кожного свій, а `File:…` у Commons або DGS у FamilySearch
    однакові для всіх. Саме за ними отримувач знайде ті самі аркуші.

    Паспорт шукається й у теці, з якої сторінки відрендерено
    (`_teky_pasportu`), і читається в усіх формах, у яких посилання в
    паспортах справді лежить: поля `dgs`/`commons_title`/`viewer_id`, назва
    Commons у мітці чистки бінарників, адреси файлів у старому `meta.json`.
    """
    from nyshporka.cases.register import read_sidecar

    out: list[dict[str, str]] = []

    def add(source: str, ref: str, url: str = "") -> None:
        if ref and not any(r["source"] == source and r["ref"] == ref for r in out):
            row = {"source": source, "ref": ref}
            if url:
                row["url"] = url
            out.append(row)

    def z_adresy(url: Any) -> bool:
        got = _ref_z_adresy(str(url or ""))
        if got:
            add(got["source"], got["ref"], got.get("url", ""))
        return got is not None

    for teka in _teky_pasportu(case_dir):
        side = read_sidecar(teka)
        if side.get("dgs") or side.get("fs_film") or side.get("film"):
            ident = side.get("dgs") or side.get("fs_film") or side.get("film")
            add("fs", f"dgs:{ident}" if side.get("dgs") else f"film:{ident}",
                str(side.get("fsfiles_url") or side.get("base_url") or ""))
        for imia in _commons_nazvy(side.get("commons_title")):
            add("commons", f"file:{imia}", str(side.get("commons_url") or ""))
        # Бінарники Commons прибрано після звірки — назва лишилась у мітці.
        pcv = side.get("purged_commons_verified")
        if isinstance(pcv, dict):
            for imia in _commons_nazvy(pcv.get("commons_title")):
                add("commons", f"file:{imia}")
        if side.get("viewer_id"):
            add("archium", f"file:{side['viewer_id']}",
                str(side.get("viewer_url") or ""))
        if side.get("babynyar_case"):
            add("babynyar", f"case:{side['babynyar_case']}",
                str(side.get("babynyar_url") or ""))
        # Старий паспорт завантажувача (`meta.json`): адреса в кожного файлу.
        for f in side.get("files") or []:
            if isinstance(f, dict):
                z_adresy(f.get("source_url"))
        # Паспорт, де джерело описано блоком (`"source": {"name", "url", ...}`),
        # як пише завантажувач Сканотеки. Доти такий паспорт не давав жодного
        # посилання: читались лише плоскі `source_url` / `duck_url`.
        # Паспорт завантаження `nysh get` (`fetched_url`): лише відомий хост
        # сканів — адресою «звідки качали» невідомий хост ще не стає джерелом.
        z_adresy(side.get("fetched_url"))
        nested = side.get("source")
        nested_url = str(nested.get("url") or "") if isinstance(nested, dict) else ""
        for url in (side.get("source_url"), nested_url, side.get("duck_url")):
            if url and not z_adresy(url):
                add("url", str(url), str(url))
                break
    return out


#: Старе ім'я: ним кличуть `commons_zalyv` і тести.
_refs_from_sidecar = refs_from_sidecar


def _refs_from_links(links: list[dict[str, str]]) -> list[dict[str, str]]:
    """Ідентифікатори зйомки з посилань, які людина дала сама (`--link`).

    🔴 Лише користувацькі посилання й лише відомі хости сканів. Реєстрові
    лишаються в `links` (див. `_links_from_registry`): вони кажуть «справа
    там є», а не «знімали звідти». А людина, яка дала `--link` на файл
    Commons, називає саме джерело своїх сканів — і ворота досі казали їй
    `no_refs` з порадою додати той самий `--link`, який вона вже додала.
    """
    out: list[dict[str, str]] = []
    for link in links:
        got = _ref_z_adresy(str(link.get("url") or ""))
        if got:
            out.append(got)
    return out


def _merge_refs(pershi: list[dict[str, str]],
                dodatkovi: list[dict[str, str]]) -> list[dict[str, str]]:
    """Сайдкар важить більше: джерело, яке він уже назвав, не перебивається."""
    out = list(pershi)
    for r in dodatkovi:
        if not any(x.get("source") == r["source"] for x in out):
            out.append(r)
    return out


def _links_from_registry(shifra: str) -> list[dict[str, str]]:
    """Куди піти по ці скани — з реєстру опису фонду.

    🔴 Саме `links`, а НЕ `refs`, і це не косметика. `refs` на боці пулу
    означає «та сама ЗЙОМКА» і склеює зйомки між собою; реєстр опису знає
    лише, що СПРАВА є на FamilySearch чи в Commons — а качали її, може,
    зовсім не звідти. Реєстрове посилання в `refs` склеїло б дві різні
    зйомки однієї справи в одну, тобто приписало б чужі координати рядків
    чужим пікселям. `links` цього не роблять: вони для ока, не для добору.

    Навіщо взагалі: ворота попереджають `no_refs` — «звірити знахідку з
    зображенням отримувачу буде нікуди піти». На десятьох засіяних справах
    сайдкари джерела не мали (`spr-6940` прямо каже «DGS не зафіксовано на
    момент завантаження»), а реєстр опису його знає — просто пакувальник
    туди не заглядав.

    Мовчить у будь-якій халепі: пакування не має падати через те, що
    реєстру фонду немає або простір ще не зібраний.
    """
    row = opys.registry_row(shifra)
    if not row:
        return []

    out: list[dict[str, str]] = []
    fs = _fs_link(str(row.get("fs_dgs") or ""), str(row.get("fs_film") or ""))
    if fs:
        out.append(fs)
    commons = str(row.get("commons_title") or "").strip()
    if commons:
        out.append({"label": f"Wikimedia Commons: {commons}",
                    "url": str(row.get("commons_url") or "").strip()})
    archium = str(row.get("archium_url") or "").strip()
    if archium:
        out.append({"label": "ARCHIUM, посторінкові скани", "url": archium})
    return [x for x in out if x["url"]]


#: DGS FamilySearch — 9 цифр із нулями попереду (005773162, 118463212);
#: номер мікроплівки — до 7 (2360571). Коротше 8 цифр — не DGS.
_DGS_MIN_DIGITS = 8


def _fs_link(dgs: str, film: str = "") -> dict[str, str] | None:
    """Посилання на FamilySearch: за DGS — на образи, за мікроплівкою — на каталог.

    🔴 Поле `fs_film` реєстру різні збирачі заповнюють різним: вікіджерела
    кладуть туди DGS, а покажчик катаграфій ANRM — номер мікроплівки
    (2360571). Пошук образів FamilySearch за номером мікроплівки нічого не
    знаходить, тож до 07.11.2026 картки ANRM ф.134 вели на порожню видачу під
    підписом «DGS 2360571». Мікроплівку FamilySearch шукає каталог.
    """
    dgs, film = dgs.strip(), film.strip()
    if not dgs and film.isdigit() and len(film) >= _DGS_MIN_DIGITS:
        dgs, film = film, ""
    if dgs:
        return {"label": f"FamilySearch, DGS {dgs}",
                "url": "https://www.familysearch.org/records/images/"
                       f"search-results?imageGroupNumbers={dgs}"}
    if film.isdigit():
        return {"label": f"FamilySearch, мікроплівка {film}",
                "url": "https://www.familysearch.org/search/catalog/results"
                       f"?count=20&query=%2Bfilm_number%3A{film}"}
    return None


def _links_from_refs(refs: list[dict[str, str]]) -> list[dict[str, str]]:
    """DGS зйомки, з якої читано, — посиланням для ока.

    Реєстр знає, де справа є взагалі; паспорт — з якої плівки взято саме ці
    кадри. Номер, коротший за DGS (у давніх паспортах у полі `dgs` бувала
    мікроплівка дзеркала), посиланням на образи не стає.
    """
    out: list[dict[str, str]] = []
    for r in refs:
        ref = str(r.get("ref") or "")
        if r.get("source") != "fs" or not ref.startswith("dgs:"):
            continue
        num = ref[4:].strip()
        if num.isdigit() and len(num) >= _DGS_MIN_DIGITS:
            out.append(_fs_link(num) or {})
    return [x for x in out if x]


def _with_registry(own: list[dict[str, str]], shifra: str,
                   refs: list[dict[str, str]] | None = None) -> list[dict[str, str]]:
    """Свої посилання, плівка зйомки з паспорта, реєстрові — без повторів.

    🔴 Назване людиною йде першим і не витісняється: вона знає, звідки
    качала САМЕ ЦЮ зйомку, а реєстр знає лише, де справа є взагалі.
    """
    out = list(own)
    seen = {x.get("url", "").strip().rstrip("/") for x in out}
    for link in [*_links_from_refs(refs or []), *_links_from_registry(shifra)]:
        if link["url"].rstrip("/") not in seen:
            out.append(link)
            seen.add(link["url"].rstrip("/"))
    return out


def _znamennyk(frames_block: dict[str, Any],
               row: dict[str, Any] | None) -> dict[str, Any]:
    """Знаменник покриття — кадри КОПІЇ справи, а не теки на диску.

    🔴 Тека тримає рівно те, що скачали: з дзеркала взяли 5 кадрів із 824 — і
    маніфест казав «5 із 5», каталог Супряги малював повну смугу, а ворота
    20 % такий уривок пропускали. Реєстр опису знає, скільки кадрів має
    копія. Поріг той самий, що в «partial» бібліотеки: завантажувач пропускає
    технічні кадри, і дрібний недобір — не уривок.
    """
    from nyshporka.fonds.registry import _PARTIAL_RATIO, expected_frames

    want = expected_frames(row) if row else 0
    have = int(frames_block.get("total") or 0)
    if want and have < want * _PARTIAL_RATIO:
        # `listed` лишається кадрами на диску: за ним іде прив'язка тексту.
        return {**frames_block, "total": want, "on_disk": have}
    return frames_block


def _ne_menshe_za_prochytane(frames_block: dict[str, Any],
                             storinok: int) -> dict[str, Any]:
    """Знаменник, менший за прочитані сторінки, — не знаменник.

    Сторінка — це кадр (розворот теж один кадр), тож справа не може мати
    кадрів менше, ніж із неї прочитано. 04.10.2026 три книги ДАСО 743-5
    поїхали з «85 кадрів» при 282 сторінках: у теці справи лежав лише
    розділ однієї церкви, а прогін ішов по всій плівці. Картка Супряги
    показала покриття 330 %, і сервер такого числа не перебиває.

    Число скидається, а не підганяється під сторінки: скільки кадрів у
    цілій справі, звідси не видно. `listed` лишається — за ним прив'язка
    тексту й відбиток. Далі пакування просить назвати число (див. відмову
    `bez_znamennyka`).
    """
    total = int(frames_block.get("total") or 0)
    if 0 < total < storinok:
        return {**{k: v for k, v in frames_block.items() if k != "total_src"}, "total": 0}
    return frames_block


def _kadriv_offloaded(teka: Path) -> int:
    """Скільки кадрів мала справа за маркером `_offloaded.json` (кадри винесено на копію).

    Маркер пишуть скрипти простору, а не `nysh disk offload` (той пише
    `_frames_removed.json`), тож формат інший: `оригінали.кадрів` або `frames`.
    Не прочитався — нуль: знаменника не вгадуємо.
    """
    import json

    dirs = [teka, teka.parent] if teka.name == "pages" else [teka]
    for d in dirs:
        f = d / "_offloaded.json"
        if not f.is_file():
            continue
        try:
            got = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return 0
        if not isinstance(got, dict):
            return 0
        syri = got.get("оригінали")
        orig = syri if isinstance(syri, dict) else {}
        for value in (orig.get("кадрів"), got.get("frames_total"), got.get("frames")):
            try:
                n = int(value or 0)
            except (TypeError, ValueError):
                continue
            if n > 0:
                return n
    return 0


def _znamennyk_z_pasporta(frames_block: dict[str, Any],
                          home: Path | None) -> dict[str, Any]:
    """Скільки кадрів мала справа, коли самих кадрів на диску вже немає.

    🔴 Лише знаменник: `listed` лишається нулем, бо прив'язувати текст нема
    до чого, і відбитка теж не буде. Але «кадрів не названо» там, де паспорт
    знає число, змушувало картку мовчати про повноту прочитаного.

    Маніфест кадрів у бакеті (`_r2_frames.json`) — теж знаменник: частина
    плівки після `cases split` і справа після `cases join` поля `frames_got`
    у паспорті не мають, а перелік їхніх кадрів лежить саме там.
    """
    from nyshporka.cases.register import read_sidecar
    from nyshporka.cloud.verify import remote_manifest

    if home is None or frames_block.get("total"):
        return frames_block
    for teka in _teky_pasportu(home):
        side = read_sidecar(teka)
        try:
            man = remote_manifest(teka)
        except ValueError:
            man = None
        if man:
            return {**frames_block, "total": len(man["frames"]), "on_disk": 0}
        removed: dict[str, Any] = {}
        f = teka / "_frames_removed.json"
        if f.is_file():
            try:
                import json

                got = json.loads(f.read_text(encoding="utf-8"))
                removed = got if isinstance(got, dict) else {}
            except (OSError, ValueError):
                removed = {}
        # Старий `meta.json`: сторінки кожного PDF справи.
        storinok_pdf = 0
        for fl in side.get("files") or []:
            try:
                storinok_pdf += int((fl or {}).get("pagecount") or 0)
            except (TypeError, ValueError, AttributeError):
                continue
        # 🔴 Старий `meta.json` завантажувача зйомок (колекція Коваля, 19.10.2026):
        # число кадрів — `frames_count`, перелік — `pages[]`. Без цього справа,
        # чиї кадри знято після читання, пакувалась із «кадрів не названо».
        pages = side.get("pages")
        kadriv_meta = len(pages) if isinstance(pages, list) else 0
        for value in (removed.get("frames_was"), _kadriv_offloaded(teka),
                      side.get("frames"), side.get("frames_got"),
                      side.get("frames_count"), kadriv_meta, side.get("n_pages"),
                      storinok_pdf):
            try:
                n = int(value or 0)
            except (TypeError, ValueError):
                continue
            if n > 0:
                return {**frames_block, "total": n, "on_disk": 0}
    return frames_block


def kadriv_pasporta(key: str) -> int:
    """Кадри справи за паспортом теки (плівка FS, `_offloaded`, старий `meta.json`); 0 — немає."""
    home = align.case_home_for(key) if key else None
    if home is None:
        return 0
    return int(_znamennyk_z_pasporta({"total": 0}, home).get("total") or 0)


def znamennyk_spravy(key: str, shifra: str = "") -> dict[str, Any]:
    """Скільки кадрів має справа і ЗВІДКИ це число — те саме, що візьме пакування.

    🔴 Одна відповідь на три місця. Пакувальник шукає число в п'яти джерелах,
    а перелік неподіленого дивився лише в бібліотеку: справа з числом у
    паспорті чи в картці стояла там «без кадрів», хоча пакувалась, і навпаки —
    картка не казала, чи число взагалі є, доки пакування не відмовляло.

    `total` — 0, коли числа немає ніде; `unknown` — причина з картки, якщо
    людина її назвала.
    """
    from nyshporka.fonds.registry import _PARTIAL_RATIO, expected_frames
    from nyshporka.share import card as K

    out: dict[str, Any] = {"total": 0, "source": "", "unknown": ""}
    if not key:
        return out
    kartka = K.get(key)
    out["unknown"] = str(kartka.get("frames_unknown") or "")
    case_dir = align.case_dir_for(key)
    na_dysku = len(align.frames_sorted(case_dir)) if case_dir else 0
    total, source = na_dysku, ("кадри на диску" if na_dysku else "")
    # 🔴 Паспорт і тоді, коли кадри на диску є: справа з кадрами в R2 лишає в
    # теці один-три, а паспорт знає плівку (`frames_got` 1229). Доти такі
    # справи з прочитаними трьома сторінками стояли «готовими» (28.10.2026,
    # 61 справа ДАХмО ф.315 — хмарний прогін обірвався на перших кадрах).
    z_pasporta = kadriv_pasporta(key)
    if z_pasporta > total:
        total, source = z_pasporta, "паспорт теки"
    if not total:
        total = align.library_frames(key)
        source = "бібліотека" if total else ""
    row = opys.registry_row(shifra) if shifra else None
    want = expected_frames(row) if row else 0
    if want and total < want * _PARTIAL_RATIO:
        total, source = want, "реєстр опису"
    try:
        z_kartky = int(kartka.get("frames") or 0)
    except (TypeError, ValueError):
        z_kartky = 0
    if z_kartky and z_kartky >= na_dysku:
        total, source = z_kartky, "картка"
    out.update(total=total, source=source)
    return out


def guard_private(key: str, private_ok: bool) -> None:
    """Приватна справа в пакет не йде без рішення автора (`--private-ok`).

    🔒 Пакет — вхід до віддачі в Супрягу: сам він лежить у вихідних, але все,
    що з ним роблять далі, шле вміст справи з машини. Тож зупинка — тут, щоб
    не будувати пакет, який не можна віддати.
    """
    if private_ok or not key:
        return
    from nyshporka.cases import privacy

    passport = privacy.is_private(key)
    if passport is not None:
        raise PrivateCase(key, passport, privacy.refusal(key, passport, "пакет для Супряги"))


class PrivateCase(PublishError):
    """Справа позначена private, а рішення автора (`--private-ok`) не було."""

    def __init__(self, key: str, passport: Path, message: str) -> None:
        super().__init__(message)
        self.key, self.passport = key, passport

    def data(self) -> dict[str, Any]:
        return {"refusal": "private", "case": self.key, "passport": str(self.passport)}


def build_manifest(scope: str, *,
                   hash_frames: bool = False,
                   publisher: str = "", contact: str = "", site: str = "",
                   note: str = "", links: list[dict[str, str]] | None = None,
                   extra: dict[str, Any] | None = None,
                   license_text: str = DEFAULT_LICENSE,
                   source_terms: str = "",
                   archive_name: str = "",
                   skip_runs: tuple[str, ...] | list[str] = (),
                   card_fields: dict[str, Any] | None = None,
                   runs: tuple[list[Path], dict[str, Any]] | None = None,
                   segment_frames: list[dict[str, Any]] | None = None,
                   private_ok: bool = False,
                   ) -> tuple[Manifest, list[Path], list[dict[str, Any]], dict[str, Any]]:
    """Скласти заяву пакета. Файл ще не пишеться — спершу ворота.

    `card_fields` — поля картки поверх запам'ятованої (`share/card.py`):
    назва, роки, місця, жанр, які людина чи агент задали самі.

    `runs` і `segment_frames` — пакет сегмента (`pack_segments`): прогони вже
    відібрані й складені на стейджі, кадри — лише кадри сегмента. 🔴 Тоді
    знаменник — ці кадри й більше нічого: число цілої справи з картки,
    паспорта чи реєстру дало б сегментові покриття 4 % і відмову воріт. Число
    справи їде окремо — `case.frames_total`.
    """
    from nyshporka.share import card as K

    run_dirs, info = runs if runs is not None else resolve_runs(scope, skip=skip_runs)
    key = str(info.get("key") or "")
    guard_private(key, private_ok)
    seg_mode = segment_frames is not None
    shooting = _shooting_home(key, run_dirs) if key and not seg_mode else None
    case_dir = (align._frames_dir(shooting) if shooting else
                align.case_dir_for(key) if key and not seg_mode else None)
    if seg_mode:
        frames = list(segment_frames or [])
    else:
        frames = align.frames_of(case_dir, hash_frames=hash_frames) if case_dir else []
    # Тека справи — паспорт — буває й без кадрів (прибрані після читання).
    # Кадри й відбиток — лише з `case_dir`; опис, посилання й знаменник — звідси.
    home = shooting or (align.case_home_for(key) if key else None)
    voices = [bundle.voice_of(d) for d in run_dirs]
    voices = [v for v in voices if v.pages]
    if not voices:
        raise PublishError(
            f"у теках прогонів немає жодної сторінки тексту: {', '.join(d.name for d in run_dirs)}")

    teksty = {d.name: {p.name: p.read_text(encoding="utf-8", errors="replace")
                       for p in sorted(d.glob(bundle.PACKED_TEXT))} for d in run_dirs}
    counted = bundle.tally(teksty, {v.run: v.model for v in voices})
    decode = {
        "pages": counted["pages"],
        "lines": counted["lines"],
        "chars": counted["chars"],
        "text_lines": counted["text_lines"],
        "text_chars": counted["text_chars"],
        "blank_pages": counted["blank_pages"],
        "voices": [v.as_json() for v in voices],
        # 🔴 Хеш ЗМІСТУ пакета — не той самий, що sha256 файла. Файл того
        # самого прогону, спакований двічі, має різні байти (час у маніфесті,
        # mtime у tar, час у gzip), тож за ним «це вже віддавали» не
        # впізнати. Зведений по всіх голосах, у порядку імен прогонів, щоб
        # порядок обходу тек на нього не впливав.
        "content_sha256": _content_of(voices),
    }
    frames_block: dict[str, Any] = (
        align.summary(frames) if frames
        else {"total": 0, "listed": 0, "with_sha256": 0, "with_apid": 0})
    # Відбиток зйомки: п'ять кадрів і два хеші на кожен. Коштує частку
    # секунди й ~30 МБ читання — на відміну від хешування всієї справи, від
    # якого відмовились саме через ціну. Саме він робить мітку `exact`
    # можливою для того, хто качав ту саму зйомку, але розбирав її своїм
    # інструментом.
    if case_dir is not None:
        got = fingerprint.fingerprint(case_dir)
        if fingerprint.checked(got):
            frames_block["fingerprint"] = got
    pub: dict[str, str] = {}
    if publisher:
        pub["handle"] = publisher
    if contact:
        pub["contact"] = contact
    if site:
        pub["url"] = site
    lic = {"text": license_text, "images": "не входять"}
    if source_terms:
        lic["source_terms"] = source_terms
    if not frames and not seg_mode:
        frames_block = _znamennyk_z_pasporta(frames_block, home)
    if not frames_block.get("total") and key and not seg_mode and not shooting:
        # Паспорт мовчить, а бібліотека знає сторінки PDF — це й є кадри
        # справи, читаної з PDF. `listed` лишається нулем: зображень, до яких
        # прив'язувати текст, на диску немає.
        n = align.library_frames(key)
        if n > 0:
            frames_block = {**frames_block, "total": n, "on_disk": 0}
    case = _normalize_shifra(_case_block(info, home), key)
    if archive_name.strip():
        # Архіву немає в довіднику — назву дає людина. Сервер покаже її на
        # картці, доки архів не з'явиться в довіднику пакета.
        case["repo_name"] = archive_name.strip()[:120]
    row = opys.registry_row(str(case.get("shifra") or ""))
    if not seg_mode and not shooting:
        frames_block = _znamennyk(frames_block, row)
    # Паспорт мовчить або тримає робочу нотатку — назву й роки дає реєстр
    # опису: він вичитаний з друкованого опису фонду, а не складений нами.
    library = next((str(r.get("title") or "") for r in info.get("rows") or []
                    if r.get("title")), "")
    nazva = opys.title(str(case.get("title") or ""), row, library)
    if nazva:
        case["title"] = nazva
    else:
        case.pop("title", None)
    if not case.get("doc_type"):
        code, types = opys.genre(case, nazva)
        if code:
            case["doc_type"] = code
        if types:
            case["record_types"] = types
    if not nazva:
        # Опис фонду назви не має: краще «Сповідні розписи · Iampol'
        # (каталог FamilySearch)», ніж картка «без назви» — але лише з полів
        # цієї справи й з назвою джерела.
        from nyshporka.cases.register import read_sidecar

        side = read_sidecar(home) if home else {}
        z_kataloga = opys.catalog_title(row) or opys.fs_stub_title(str(side.get("title") or ""))
        nazva = z_kataloga or opys.passport_title(side, str(case.get("doc_type") or ""))
        if nazva:
            case["title"] = nazva
            case["title_src"] = "catalog" if z_kataloga else "pasport"
    if row and not case.get("years"):
        ry = opys.trusted_registry_years(row)
        if ry:
            case["years"] = ry
    # Роки паспорта справи з FamilySearch — лише з підтвердженням самим текстом
    # (головний голос — перший прогін справи). Картка людини нижче — поверх.
    roky_perevirka: dict[str, Any] = {}
    if case.get("years") and home is not None and not seg_mode:
        from nyshporka.cases.register import read_sidecar

        side_r = read_sidecar(home)
        if opys.roky_z_fs(side_r):
            tekst = opys.roky_tekstu(teksty.get(run_dirs[0].name, {}))
            fs = [int(y) for y in case["years"]]
            roky_perevirka = {"fs": fs, "text_mode": (tekst.most_common(1)[0][0]
                                                     if tekst else None)}
            if not opys.fs_roky_pidtverdzheno(fs, tekst):
                case.pop("years", None)
                roky_perevirka["dropped"] = True
    # 🔴 Картка людини — ОСТАННЬОЮ, поверх усього зібраного: паспорт і
    # реєстр — здогад пакувальника, а задане руками — рішення.
    kartka = dict(K.get(key))
    if shooting:
        # Картка спільна. Число кадрів та адресу іншої зйомки не успадковуємо.
        for field in ("frames", "frames_unknown", "scans"):
            kartka.pop(field, None)
    kartka.update(card_fields or {})
    if kartka:
        case = K.apply(case, kartka)
        nazva = str(case.get("title") or "")
    if kartka.get("frames") and not seg_mode:
        # Число, назване людиною, — з каталогу чи опису, — сильніше за будь-який
        # здогад. Але не менше, ніж кадрів справді лежить: тоді воно хибне.
        n = int(kartka["frames"])
        listed = int(frames_block.get("listed") or 0)
        if n >= listed:
            # `total_src` каже пулу, що це слово людини, а не лічба теки: лише воно
            # знімає з картки примітку «Прогін частковий» (відгук 67 порталу).
            frames_block = {**frames_block, "total": n, "on_disk": listed,
                            "total_src": "card"}
    frames_block = _ne_menshe_za_prochytane(frames_block, int(counted["pages"]))
    if not frames_block.get("total") and frames and not seg_mode:
        # 🔴 Кадри на диску — лише частина (справа з кадрами в R2 і забутим
        # одним кадром у теці): число з диску скинуто, тож питаємо паспорт, як
        # і для теки без кадрів. 28.10.2026 так п'ять справ ф.196 із 119–531
        # кадрами плівки стали «1 кадр» і не пакувались.
        z_pasporta = _ne_menshe_za_prochytane(
            _znamennyk_z_pasporta(frames_block, home), int(counted["pages"]))
        if z_pasporta.get("total"):
            frames_block = {**z_pasporta, "on_disk": int(frames_block.get("listed") or 0)}
    # Причина, з якої числа кадрів немає, живе в картці — щоб її бачило кожне
    # пакування цієї справи (пачкою, автовіддача), а не лише те, де її назвали.
    extra = dict(extra or {})
    # Поруч із названим числом причина застаріла: картки, збережені до 0.68.1, несуть обидва.
    if (kartka.get("frames_unknown") and not extra.get(FRAMES_UNKNOWN)
            and not frames_block.get("total_src")):
        extra[FRAMES_UNKNOWN] = str(kartka["frames_unknown"])
    # Робочий запис паспорта про жанр (`record_type`) — вільний текст
    # дослідника, і в картку він іде лише очищеним, як і назва.
    if case.get("record_type"):
        clean_type = opys.clean_text(str(case["record_type"]))
        if clean_type:
            case["record_type"] = clean_type
        else:
            case.pop("record_type", None)
    described = opys.build(
        str(case.get("shifra") or ""), row=row,
        frames_total=int(frames_block.get("total") or 0),
        geometry_pages=_geometry_pages(run_dirs),
        text_pages=counted["pages"])
    if roky_perevirka:
        described = {**(described or {}), "years_check": roky_perevirka}
    # Куди ляже книга на карті Супряги — тим самим рушієм, що й у пулі
    # (`nyshporka.karta`): людина бачить це до заливки, а не ніколи.
    karta_info: dict[str, Any] = {}
    if not seg_mode:
        try:
            from nyshporka import karta

            karta_info = karta.dlia_spravy(
                str(case.get("repo") or ""), str(case.get("title") or ""),
                str(case.get("place") or ""), [str(x) for x in case.get("places") or []],
                selo_lyudyny=str((case.get("karta") or {}).get("qid") or ""),
                dodatkovi=(case.get("karta") or {}).get("dodatkovi"))
        except Exception:   # карта — підказка, а не умова пакування
            karta_info = {}
    if karta_info:
        described = {**(described or {}), "karta": karta_info}
    if described:
        case["details"] = described
    if shooting and not frames:
        digest = _frame_set(shooting, int(frames_block.get("total") or 0))
        if digest:
            frames_block["set_sha256"] = digest
    # «Де кадри» з картки — першим: це власник САМЕ ЦІЄЇ зйомки, і воно
    # мусить їхати з кожним пакуванням, а не лише з тим, де його назвали.
    scans = K.scans_link(kartka)
    taken = {s["url"] for s in scans}
    own = scans + [x for x in (links or []) if x.get("url") not in taken]
    refs = _merge_refs(_refs_from_sidecar(home), _refs_from_links(own))
    m = Manifest(
        case=case,
        refs=refs,
        frames=frames_block, decode=decode, publisher=pub, note=note,
        links=_with_registry(own, str(case.get("shifra") or ""), refs),
        extra=dict(extra or {}), license=lic,
        tool=bundle._tool_version(), created=time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    details = {"skipped_runs": list(info.get("skipped_runs") or []),
               "card": kartka, "key": key, "multiple_shootings": bool(shooting),
               "odyn_prohin": info.get("kind") == "run"}
    return m, run_dirs, frames, details


def _content_of(voices: list[bundle.Voice]) -> str:
    """Один хеш змісту на весь пакет — зведення хешів голосів.

    Голос без свого хеша (старий прогін, перепакований новим клієнтом)
    просто не бере участі: краще віддати хеш меншого набору, ніж вигадати
    його й отримати тихий «дубль» там, де його немає.
    """
    parts = sorted(v.content_sha256 for v in voices if v.content_sha256)
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0]
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def _geometry_pages(run_dirs: list[Path]) -> int:
    """Скільки сторінок має рамки рядків — у найповнішому голосі."""
    from nyshporka.htr import layout as HL

    return max((len(HL.geometry_stems(d)) for d in run_dirs), default=0)


#: Поле `extra` маніфесту: чому число кадрів справи невідоме.
FRAMES_UNKNOWN = "frames_unknown"
#: Поле `extra` маніфесту: чому автор віддає з назвою-заглушкою.
STUB_TITLE_OK = "stub_title_ok"


def _zbirna_teka(key: str, run_dirs: list[Path]) -> str:
    """Чому цю теку не можна спакувати однією справою; порожньо — можна."""
    from nyshporka.cases import span as SP

    names = [d.name for d in run_dirs]
    case_dir = align.case_dir_for(key) if key else None
    got = (SP.of_dir(case_dir, *names) if case_dir is not None
           else SP.of_passport({}, *names))
    if got is None:
        return ""
    return f"збірна тека: {got.why}. {SP.fix(str(case_dir or names[0]))}"


def _rozkladena(run_dirs: list[Path]) -> str:
    """Чому справу не можна спакувати одним пакетом; порожньо — можна.

    🔴 Обернений до «збірної» випадок: ОДНА справа лежить у кількох теках кадрів
    (завантажувач клав кожне село зведеної книги окремою текою), і реєстр бачить
    їх під одним ключем. Звичайний пакет такого не вміє: кадри брались з однієї
    теки, текст — з усіх, і 16.10.2026 у маніфест ішло «кадрів 0, рамок 7 з 15»
    без жодної відмови. Частини картотеки — інший випадок, для них `--segments`.
    """
    from nyshporka import htr_store as S

    po_tekakh: dict[str, list[str]] = {}
    for d in run_dirs:
        t = S.frames_dir_key(_meta_of(d).get("case_dir"))
        if t:
            po_tekakh.setdefault(t, []).append(d.name)
    teky = sorted(po_tekakh)
    if len(teky) < 2:
        return ""
    names = ", ".join(Path(t).name for t in teky[:4]) + (" …" if len(teky) > 4 else "")
    # 🔴 Назвати прогони КОЖНОЇ теки. Друга тека часто — не частина справи, а
    # проба чи трен-набір (кадр-два з індексом FS) з кількома голосами; без
    # переліку людина пропускала один голос, а другий лишав теку в пакеті
    # (21.11.2026: `--skip-run 127-1015-38` без `127-1015-38-diak_v10`).
    runs = "; ".join(f"{Path(t).name}: {', '.join(sorted(po_tekakh[t]))}" for t in teky[:4])
    def kadriv(t: str) -> int:
        try:
            return sum(1 for f in Path(t).iterdir()
                       if f.suffix.lower() in (".jpg", ".jpeg", ".png", ".tif", ".tiff"))
        except OSError:
            return 0

    # Підозріла тека — з меншою кількістю КАДРІВ на диску (проба має кадр-два),
    # а не з меншою кількістю прогонів: голосів у проби буває стільки ж.
    mensha = min(teky, key=lambda t: (kadriv(t), len(po_tekakh[t])))
    skip = " ".join(f"--skip-run {r}" for r in sorted(po_tekakh[mensha]))
    return (f"справу розкладено на {len(teky)} тек кадрів ({names}), а пакет бере "
            f"кадри з однієї — у пул поїхав би текст без своїх кадрів. Прогони за "
            f"теками — {runs}. Якщо тека {Path(mensha).name} — проба чи трен-набір, "
            f"а не частина справи, пропустіть УСІ її прогони: {skip}. Якщо теки — "
            f"вирізки з плівки (село за селом), назвіть місце кожної на плівці "
            f"(`nysh share part <тека> --film N --frames-on-film A-B --folios …`) і "
            f"пакуйте `--segments --by-part`; частини картотеки — `--segments`; "
            f"інакше зведіть кадри й прогони в одну теку справи")


def _ponad_steliu(files: int, *, nbytes: int = 0) -> str:
    """Чому пакет не прийме пул; порожньо — прийме."""
    if files + SG._TOP_FILES > SG.POOL_MAX_MEMBERS:
        return (f"у пакеті було б {files + SG._TOP_FILES} файлів, а пул приймає до "
                f"{SG.POOL_MAX_MEMBERS}. Справа завелика для одного пакета — "
                f"пакуйте сегментами: nysh share pack <справа> --segments")
    if nbytes > SG.POOL_MAX_TEXT_BYTES:
        return (f"пакет важить {nbytes >> 20} МБ, а пул приймає до "
                f"{SG.POOL_MAX_TEXT_BYTES >> 20} МБ. Пакуйте сегментами: "
                f"nysh share pack <справа> --segments")
    return ""


#: Менше кадрів на аркуш опису ціла справа мати не може: кадр — сторінка
#: або розворот, тобто щонайбільше один аркуш. Запас — на хибу в описі й
#: на чисті аркуші, яких не знімали.
MIN_KADRIV_NA_ARKUSH = 0.75
#: Номер справи з хвостом частини: «д. 502-2» каталогу FamilySearch лягав у
#: ключ як справа `502_2`.
#: Справа зі зв'язкою теж буває частиною (ГААО ф.687 оп.1а: «53 св. 56» на двох
#: плівках): `53sv56_2` у ключі, `53св56_2` у шифрі.
_CHASTYNA_FS = re.compile(r"^(\d+[a-zа-яієїґ]?(?:sv\d+|св\d+)?)_(\d+)$")


def chastyna_spravy(key: str, shifra: str, kadriv: int) -> str:
    """Чому справа — частина, а не ціла; порожньо — ознак немає.

    🔴 Знаменник частини плівки після `cases split` (і справи після `join`) —
    її власні кадри, тож покриття виходить 100 % і там, де FS зняв справу на
    кількох плівках, а скачано одну. 29.10.2026 так у партії ф.127 пішли б 40
    шматків як повні справи (127-1012-2556: 72 кадри з 1354 арк.). Дві ознаки:
    позначка `incomplete` у паспорті теки (вердикт людини чи звірки з
    каталогом) і кадрів менше, ніж аркушів в описі архіву.
    """
    from nyshporka.cases.register import read_sidecar

    home = align.case_home_for(key) if key else None
    pomitka = read_sidecar(home).get("incomplete") if home is not None else None
    if pomitka:
        why = pomitka.get("why") if isinstance(pomitka, dict) else pomitka
        return (f"справу позначено в паспорті неповною: {why}. Віддати як неповну: "
                f"--partial \"що саме прочитано\"")
    chastyna = next((m for m in (_CHASTYNA_FS.match(x) for x in (
        key.rsplit("/", 1)[-1] if key else "", shifra.rsplit("-", 1)[-1] if shifra else ""))
        if m), None)
    if chastyna:
        return (f"номер справи «{chastyna.group(0)}» — частина {chastyna.group(2)} справи "
                f"{chastyna.group(1)} (так каталог FamilySearch зве частини однієї справи на "
                f"різних плівках). Зведіть усі частини: nysh cases join <тека справи "
                f"{chastyna.group(1)}> --part … --shifra «…-{chastyna.group(1)}»; віддати саму "
                f"частину — лише з --partial \"частина {chastyna.group(2)}\"")
    row = opys.registry_row(shifra) if shifra else None
    try:
        arkushiv = int(str((row or {}).get("folios") or "0").strip() or 0)
    except ValueError:
        arkushiv = 0
    if arkushiv >= 10 and 0 < kadriv < MIN_KADRIV_NA_ARKUSH * arkushiv:
        return (f"у справі {kadriv} кадрів, а в описі архіву {arkushiv} арк.: кадр — "
                f"сторінка чи розворот, тож ціла справа має кадрів не менше, ніж "
                f"аркушів. Це частина справи — решта, мабуть, на іншій плівці або не "
                f"знята. Віддати як неповну: --partial \"кадри A–B з ~{arkushiv} арк.\"")
    return ""


def _kray(case: dict[str, Any]) -> list[dict[str, str]]:
    """Підказка «справа торкається краю плівки» (`share.kray`) — збій її не валить пакет."""
    from nyshporka.share import align, kray

    try:
        return kray.check(align.case_dir_for(str(case.get("key_local") or "")))
    except Exception:       # підказка, не умова пакування
        return []


def _cells_missing(case: dict[str, Any], run_dirs: list[Path]) -> str:
    """Бланки актів, прочитані без клітинок (`htr.form_text`) — збій її не валить пакет."""
    from nyshporka.htr.form_text import missed_cells
    from nyshporka.htr.run import _passport
    from nyshporka.share import align

    try:
        home = align.case_dir_for(str(case.get("key_local") or ""))
        return missed_cells(run_dirs, _passport(home) if home is not None else None)
    except Exception:       # попередження, не умова пакування
        return ""


def _holos_lyshyvsia(voices: list[dict[str, Any]], skipped: list[dict[str, str]]) -> str:
    """Голос справи, який не їде, бо його взято із Супряги, а в пакеті такого немає.

    Рядок «не їде» в підсумку є і так, але сірий, а в пакетній віддачі його не видно: справа
    виходила з одним голосом замість двох мовчки (ДАСО 1191-4, PR #97, 28.12.2026)."""
    from nyshporka import htr_store as S
    from nyshporka.cases.owners import families_of

    ye: set[str] = set()
    for v in voices:
        ye |= families_of(str(v.get("model") or ""))
    lyshylys = [str(x["run"]) for x in skipped if x.get("why") == _WHY_SHARED and x.get("run")]
    inshi = [r for r in lyshylys
             if not families_of(str(_meta_of(S.htr_root() / r).get("model") or "")) & ye]
    if not inshi:
        return ""
    return (f"не їде голос {', '.join(inshi)}: його взято із Супряги, і віддає його автор. "
            f"У пакеті голосів: {len(voices)}. Щоб віддати справу й цим голосом, прочитайте "
            f"її такою моделлю самі")


def _znak_prohoniv(run_dirs: list[Path]) -> str:
    """Прогони в імені пакета, коли пакується не вся справа.

    🔴 Частини однієї справи мають ту саму шифру, тож без цього другий пакет
    переписував перший — і той їхав у пул із чужим текстом (26.12.2026)."""
    return hashlib.sha256("\n".join(sorted(d.name for d in run_dirs)).encode()).hexdigest()[:8]


def pack(scope: str, dest: Path | None = None, *, geometry: bool = True,
         hash_frames: bool = False, partial_why: str = "",
         dry_run: bool = False, stub_title_ok: str = "", **meta: Any) -> dict[str, Any]:
    """Зібрати пакет справи. `dry_run` — показати, що поїде, і нічого не писати.

    Пишеться ДВА файли, коли геометрія є на диску: текстовий пакет і пакет
    геометрії поруч із ним. Це не два заходи для людини — вона й далі каже
    «спакуй справу», — а два об'єкти для пулу: текст качають усі, геометрію
    лише ті, у кого ті самі кадри.

    `geometry=False` лишає другий файл незібраним. Текстовий від цього не
    змінюється ні на байт, тож хеш змісту той самий і повторним внеском він
    не стане.
    """
    card_fields = meta.pop("card_fields", None) or {}
    remember = bool(meta.pop("remember_card", True))
    skip_runs = meta.get("skip_runs")
    if stub_title_ok.strip():
        # Рішення автора віддати з заглушкою їде з пакетом: пул і читач бачать,
        # що назву свідомо не встановлено, а не забули.
        meta["extra"] = {**(meta.get("extra") or {}), STUB_TITLE_OK: stub_title_ok.strip()}
    m, run_dirs, frames, details = build_manifest(
        scope, hash_frames=hash_frames, card_fields=card_fields, **meta)
    if partial_why.strip():
        m.extra["partial"] = partial_why.strip()
    verdict = gates.check(m, partial_why=partial_why)
    if cells := _cells_missing(m.case, run_dirs):
        verdict.warn("cells_missing", cells)
    if holos := _holos_lyshyvsia(m.decode.get("voices") or [], details["skipped_runs"]):
        verdict.warn("shared_voice_skipped", holos)
    sketch = bundle.plan(run_dirs)
    geom_dirs = [d for d in run_dirs if bundle.has_geometry(d)]
    geom_sketch = bundle.plan(geom_dirs, patterns=bundle.PACKED_GEOM) if geom_dirs else None
    out: dict[str, Any] = {
        "manifest": m.as_json(),
        "gates": verdict.as_json(),
        "runs": [d.name for d in run_dirs],
        # 🔴 Що лишилось удома і чому — завжди видно: проба чи замір, мовчки
        # викинуті з пакета, виглядали б як загублений голос.
        "skipped_runs": details["skipped_runs"],
        "card": details["card"],
        "files": len(sketch["files"]),
        "bytes_raw": sketch["bytes"],
        "frames_listed": len(frames),
        "geometry_on_disk": bool(geom_dirs),
        # Чи названо той опис: пул — завжди (офлайн), покажчик — лише в пробі,
        # бо це запит у мережу. Лише підказки, заливку вони не зупиняють.
        "opys_check": opys_check.check(m.case, network=dry_run) + _kray(m.case),
        "karta": dict((m.case.get("details") or {}).get("karta") or {}),
    }
    # 🔴 Пакет без числа кадрів справи не збирається мовчки. Ворота його
    # пускають із попередженням (і пускатимуть: ними судить і пул, а старі
    # клієнти мусять заливати далі) — але отримувач такого пакета не відрізнить
    # прочитану справу від уривка. Тож той, хто пакує ЗАРАЗ, мусить або назвати
    # число, або сказати вголос, що його немає й чому (звіт користувача
    # 29.09.2026).
    bez_znamennyka = ""
    if m.frames_total <= 0 and not str(m.extra.get(FRAMES_UNKNOWN) or "").strip():
        bez_znamennyka = (
            "кадрів справи не названо — без цього числа отримувач не відрізнить "
            "прочитану справу від уривка. Назвіть його з каталогу чи опису: "
            "--frames N (або `nysh share card <справа> --frames N`). Якщо числа "
            "справді взяти нізвідки: --frames-unknown \"чому\"")
        na_dysku = int(m.frames.get("listed") or 0)
        if 0 < na_dysku < m.pages:
            # Кадри на диску є, але їх менше, ніж прочитано (`_ne_menshe_za_prochytane`):
            # загальна порада «назвіть з каталогу» тут не пояснює, що сталося.
            bez_znamennyka = (
                f"прочитано {m.pages} сторінок, а в теці справи лише {na_dysku} "
                f"кадрів — тека тримає частину справи (решту кадрів прибрано чи "
                f"розкладено по інших теках), тож знаменником це число бути не може. "
                f"Назвіть кадри цілої справи: --frames N, не менше {m.pages} (або "
                f"`nysh share card <справа> --frames N`). Якщо числа взяти нізвідки: "
                f"--frames-unknown \"чому\"")
        out["pack_refusals"] = [bez_znamennyka]
    # 🔴 Збірна тека не пакується як одна справа: у каталог пулу поїхала б
    # шифра першої з кадрами й текстом усіх. Відмова тут, а не у воротах —
    # ворота імпортує пул, і теки на диску він не бачить.
    zbirna = _zbirna_teka(details.get("key") or "", run_dirs)
    if zbirna:
        out.setdefault("pack_refusals", []).append(zbirna)
    rozkladena = _rozkladena(run_dirs)
    if rozkladena:
        out.setdefault("pack_refusals", []).append(rozkladena)
    chastyna = "" if partial_why.strip() else chastyna_spravy(
        str(details.get("key") or ""), str(m.case.get("shifra") or ""), m.frames_total)
    if chastyna:
        out.setdefault("pack_refusals", []).append(chastyna)
    # 🔴 Назва-заглушка — відмова, а не попередження: пачкою (`push --ready`)
    # попередження ніхто не читає, і в пулі лягли тисячі карток «Церковні
    # записи (за каталогом FamilySearch)» (11.11.2026). Автор, який іде на
    # принцип, віддає з `--stub-title-ok "чому"`.
    zahlushka = "" if stub_title_ok.strip() else opys.zahlushka(m.case, details.get("card"))
    if zahlushka:
        out["title_stub"] = zahlushka
        out.setdefault("pack_refusals", []).append(opys.zahlushka_vidmova(zahlushka))
    from nyshporka.setup import sample as zrazok
    if zrazok.tse_zrazok(str(details.get("key") or ""), [d.name for d in run_dirs]):
        out.setdefault("pack_refusals", []).append(
            "це зразкова справа з інсталятора: вона вчить працювати з Нишпоркою, а її "
            "текст уже є в Супрязі. Віддавати її не треба")
    # 🔴 Стеля пулу — до запису, а не після заливки: пакет понад неї пул
    # відкидав уже тоді, коли байти доїхали.
    zavelykyi = _ponad_steliu(len(sketch["files"]))
    if zavelykyi:
        out.setdefault("pack_refusals", []).append(zavelykyi)
    if dry_run:
        out["files_list"] = [f["arc"] for f in sketch["files"]]
        if geometry and geom_sketch:
            out["geom_files_list"] = [f["arc"] for f in geom_sketch["files"]]
            out["geom_bytes_raw"] = geom_sketch["bytes"]
        out["dry_run"] = True
        return out
    if not verdict.passed:
        raise PublishError("ворота не пропустили пакет:\n" + gates.describe(verdict))
    if bez_znamennyka:
        raise PublishError(bez_znamennyka)
    if zbirna:
        raise PublishError(zbirna)
    if rozkladena:
        raise PublishError(rozkladena)
    if chastyna:
        raise PublishError(chastyna)
    if zahlushka:
        raise PublishError(opys.zahlushka_vidmova(zahlushka))
    if zavelykyi:
        raise PublishError(zavelykyi)

    if card_fields and details["multiple_shootings"]:
        card_fields = {k: v for k, v in card_fields.items()
                       if k not in ("frames", "frames_unknown", "scans")}
    if card_fields and remember and details["key"]:
        # Задане на пакуванні живе й далі: наступне пакування (автовіддача,
        # `suggest --all`, дочитування новою моделлю) візьме ту саму картку.
        from nyshporka.share import card as K

        out["card_saved"] = K.set_fields(details["key"], card_fields)

    name = bundle.suggest_name(m)
    if details["multiple_shootings"]:
        name = f"{Path(name).stem}_{m.decode['content_sha256'][:12]}{bundle.SUFFIX}"
    elif details["odyn_prohin"] or skip_runs or partial_why.strip():
        name = f"{Path(name).stem}_{_znak_prohoniv(run_dirs)}{bundle.SUFFIX}"
    dest = Path(dest) if dest else (journal.share_dir() / journal.OUTBOX / name)
    if dest.is_dir():
        dest = dest / name
    wrote = bundle.write(dest, m, run_dirs, frames=frames)
    if int(wrote["bytes"]) > SG.POOL_MAX_TEXT_BYTES:
        Path(wrote["path"]).unlink(missing_ok=True)
        raise PublishError(_ponad_steliu(0, nbytes=int(wrote["bytes"])))
    out.update(wrote)

    geom: dict[str, Any] | None = None
    if geometry and geom_dirs:
        # Той самий маніфест і той самий перелік кадрів: geom-пакет мусить
        # називати ту саму справу, інакше приймач не знає, до чого його класти.
        geom = bundle.write(bundle.geom_path(dest), m, geom_dirs, frames=frames,
                            patterns=bundle.PACKED_GEOM)
        out["geom"] = geom
    else:
        # 🔴 Geom-файл від ПОПЕРЕДНЬОГО пакування цієї справи лежить під тим
        # самим іменем і належить іншому тексту. Лишений тут, він поїхав би
        # у пул разом із новим текстом, і кроп різав би не ті рядки.
        stale = bundle.geom_path(dest)
        if stale.is_file():
            stale.unlink()
            out["geom_removed"] = str(stale)

    row = catalog.row_for(m, sha256=wrote["sha256"], nbytes=wrote["bytes"])
    out["catalog_row"] = row.as_tsv()
    out["catalog"] = row.as_json()
    journal.record(journal.PACKED, shifra=m.shifra,
                   case_key=str(m.case.get("key_local") or ""),
                   pages=m.pages, bytes=wrote["bytes"], sha256=wrote["sha256"],
                   path=wrote["path"], models=", ".join(m.models()),
                   geom_bytes=int(geom["bytes"]) if geom else 0)
    return out


#: Тека сегментів справи в outbox: `<справа>~segments/`. Публікується цілою
#: (`nysh share publish <тека>`), тож у ній лежить лише чинний поділ.
SEGMENTS_DIR_SUFFIX = "~segments"
#: Позначка в теці сегментів, поки її пакування не завершилось (`pack_segments`).
#: Тека з нею — суміш нових сегментів і старих від попереднього поділу, тож
#: віддавати її (`share publish <тека>`) не можна.
SEGMENTS_UNFINISHED = ".pakuvannia-ne-zaversheno"


def _catagrafii() -> Any:
    """Покажчик катаграфій простору — або `None`, коли знімка немає."""
    try:
        from nyshporka.core.workspace import workspace
        from nyshporka.sources.catagrafii import CatagrafiiSource

        src = CatagrafiiSource(workspace().hub)
        return src if src.catalog_source()[0] == "workspace" else None
    except Exception:
        return None


def _dosar(shifra: str) -> str:
    """Номер справи ANRM ф.134 оп.2 — лише цієї серії покажчик і знає."""
    from nyshporka.cases.register import parse_shifra

    try:
        s = parse_shifra(shifra)
    except Exception:
        return ""
    if (s.repo or "").upper() != "ANRM" or str(s.fond) != "134" or str(s.opys) not in ("2", ""):
        return ""
    return str(s.spr) if str(s.spr).isdigit() else ""


def case_range(shifra: str, home: Path | None) -> list[dict[str, Any]]:
    """Де справа лежить на плівках: [{fs_film, from, to, src, certain}].

    🔴 Плівка — не справа: на одній плівці кілька справ. Межі беруться з
    паспорта справи (`film_ranges`, записав дослідник), а без нього — з
    покажчика катаграфій з позначкою `src: index` і певністю за його
    `confidence`. Нічого не знайшлось — порожньо, і перевірка меж мовчить.
    """
    from nyshporka.cases.register import read_sidecar

    side = read_sidecar(home) if home else {}
    raw = side.get("film_ranges")
    out: list[dict[str, Any]] = []
    if isinstance(raw, list):
        for r in raw:
            if not isinstance(r, dict):
                continue
            rng = SG.parse_range(f"{r.get('from')}-{r.get('to')}") or SG.parse_range(r.get("frames"))
            film = str(r.get("fs_film") or r.get("film") or "").strip()
            if film and rng:
                out.append({"fs_film": film, "from": rng[0], "to": rng[1],
                            "src": SG.SRC_PASSPORT, "certain": True})
    if out:
        return out[:8]
    dosar = _dosar(shifra)
    src = _catagrafii() if dosar else None
    if src is None:
        return []
    from nyshporka.sources.catagrafii import reels

    d = src.dossiers().get(dosar) or {}
    certain = str(d.get("confidence") or "").strip().lower() in SG.CERTAIN
    for film, rng_s in reels(d.get("microfilm", ""), d.get("image_range", "")):
        rng = SG.parse_range(rng_s)
        if film and rng:
            out.append({"fs_film": film, "from": rng[0], "to": rng[1],
                        "src": SG.SRC_INDEX, "certain": certain,
                        "how": str(d.get("confidence") or "")})
    return out[:8]


def index_hint(shifra: str, village: str) -> dict[str, Any]:
    """Що покажчик катаграфій каже про село в цій справі — лише підказка.

    🔴 У маніфест не йде: вирізку людина різала сама, і її кадри можуть не
    збігатися з рядком покажчика (той рахує кадри в томі FS). Підставляти
    їх мовчки — вигадувати дані; узяти можна лише явно (`share part
    --from-index`), і тоді поле підписане `index`.
    """
    dosar = _dosar(shifra)
    src = _catagrafii() if dosar and village.strip() else None
    if src is None:
        return {}
    from nyshporka.sources.catagrafii import skeleton

    want = skeleton(village)
    if not want:
        return {}
    try:
        lines = src._data()[1]
    except Exception:
        return {}
    for r in lines:
        if r.get("dosar", "").strip() != dosar:
            continue
        both = skeleton(f"{r.get('village', '')} {r.get('village_ru', '')}")
        if want in both:
            return {k: str(r.get(k) or "").strip() for k in
                    ("village", "village_ru", "volume", "folios", "microfilm",
                     "image_range", "confidence")
                    if str(r.get(k) or "").strip()}
    return {}


def pack_segments(scope: str, dest_dir: Path | None = None, *,
                  partial_why: str = "", dry_run: bool = False,
                  hash_frames: bool = False,
                  max_files: int = SG.SEG_MAX_FILES,
                  max_raw: int = SG.SEG_MAX_RAW,
                  by_part: bool | None = None,
                  geometry: bool = True,
                  **meta: Any) -> dict[str, Any]:
    """Спакувати справу сегментами — для тієї, якої один пакет не вміщує.

    Кожен сегмент — повноцінний пакет зі своїми воротами, знаменником (його
    кадри) і хешем змісту; спільне в них — шифра, `case.frames_total` і
    `case.segment.set`. Пул зводить їх в одну книгу.

    Два поділи:

    * **за абеткою** (картотека): суміжні частини жадібно в сегменти під
      стелі; геометрія не їде — її прив'язка йде за іменами кадрів, а імена
      мають префікс частини;
    * **вирізками з плівки** (`by_part`, або сам, коли кожна частина має
      паспорт із місцем на плівці — `nysh share part`): село = сегмент зі
      сталим ключем за плівкою й кадрами, набір один на справу, межі справи
      на плівках звіряються, рамки рядків їдуть окремим пакетом поруч.

    `dry_run` показує лише поділ: стейдж пів мільйона сторінок заради
    перегляду не будується.
    """
    import shutil

    from nyshporka.core.workspace import workspace
    from nyshporka.share import card as K

    card_fields = meta.pop("card_fields", None) or {}
    remember = bool(meta.pop("remember_card", True))
    skip = meta.pop("skip_runs", ()) or ()
    run_dirs, info = resolve_runs(scope, skip=skip)
    key = str(info.get("key") or "")
    guard_private(key, bool(meta.get("private_ok")))
    parts = SG.with_extracts(SG.parts_of(run_dirs))
    # Справа вирізками з плівки — коли кожна частина каже, де вона на плівці;
    # `by_part=True` вимагає цього явно, `False` — пакує за абеткою як раніше.
    extracts = SG.is_extract_case(parts) if by_part is None else bool(by_part)
    segs = (SG.plan_extracts(parts, max_files=max_files, max_raw=max_raw) if extracts
            else SG.plan(parts, max_files=max_files, max_raw=max_raw))
    home = align.case_home_for(key) if key else None
    pasport = _case_block(info, home)
    kartka = {**(K.get(key) if key else {}), **card_fields}
    try:
        z_kartky = int(kartka.get("frames") or 0)
    except (TypeError, ValueError):
        z_kartky = 0
    refusals: list[str] = []
    rng: list[dict[str, Any]] = []
    if extracts:
        # 🔴 Знаменник справи вирізками — НЕ сума кадрів на диску: тека тримає
        # лише прочитані села, і їхня сума видала б уривок за всю справу.
        # Число цілої справи — з картки, а без неї — з меж справи на плівках.
        shifra = str(pasport.get("shifra") or info.get("shifra") or "")
        rng = case_range(shifra, home)
        z_mezh = sum(int(r["to"]) - int(r["from"]) + 1 for r in rng)
        case_total = z_kartky or z_mezh
        frames_source = ("картка" if z_kartky else
                         ("покажчик катаграфій" if rng and rng[0]["src"] == SG.SRC_INDEX
                          else "паспорт справи") if z_mezh else "")
        bad, warn = SG.check_extracts(parts, rng)
        refusals.extend(bad)
        if by_part and not SG.is_extract_case(parts):
            refusals.extend(
                f"«{SG.clean_label(p.label)}»: частина не каже, де вона на плівці — "
                f"nysh share part \"{p.frames_dir or p.label}\" --film … "
                f"--frames-on-film A-B" for p in parts if not p.extract)
    else:
        na_dysku = SG.frames_on_disk(parts)
        case_total = max(z_kartky, na_dysku)
        frames_source = ("картка" if z_kartky >= na_dysku and z_kartky
                         else "кадри на диску" if na_dysku else "")
        warn = []
    out: dict[str, Any] = {
        "scope": scope, "key": key, "parts": len(parts),
        "mode": SG.MODE_EXTRACT if extracts else SG.MODE_ALPHA,
        "runs": [d.name for d in run_dirs],
        "skipped_runs": list(info.get("skipped_runs") or []),
        "frames_total": case_total,
        "frames_source": frames_source,
        "segments": [s.as_json() for s in segs],
    }
    if extracts:
        out["case_range"] = rng
        out["extract_warnings"] = warn
        shifra = str(pasport.get("shifra") or info.get("shifra") or "")
        hints = {}
        for p in parts:
            village = str((p.extract or {}).get("village") or SG.clean_label(p.label))
            got = index_hint(shifra, village)
            if got:
                hints[p.label] = got
        if hints:
            out["index_hints"] = hints
    zbirna = _zbirna_teka(key, run_dirs)
    if zbirna:
        refusals.append(zbirna)
    frames_unknown = str(kartka.get("frames_unknown") or "").strip()
    if not case_total and not frames_unknown:
        refusals.append(
            ("кадрів цілої справи не названо, а межі справи на плівках невідомі "
             "(сума вирізок — не справа): назвіть число з опису чи каталогу "
             "(--frames N) або причину (--frames-unknown \"чому\")") if extracts else
            "кадрів справи не названо, і в теках частин кадрів немає: назвіть "
            "число з опису (--frames N) або причину (--frames-unknown \"чому\")")
    # 🔴 Справа сегментами — це картотеки й збірки на сотні тисяч кадрів, і
    # часто без номера справи (`@назва`). Без назви й років пул показує її як
    # «Справа без назви в описі» з транслітом теки замість шифри — так 15.10.2026
    # лягла перша картотека (Р-7641), і знайти її було нічим.
    if not (kartka.get("title") or pasport.get("title")):
        refusals.append("у справи немає назви: --title \"назва з опису архіву\"")
    if not (kartka.get("years") or pasport.get("years")):
        refusals.append("у справи немає років: --years 1942-1945")
    if refusals:
        out["pack_refusals"] = refusals
    if dry_run:
        out["dry_run"] = True
        return out
    if refusals:
        raise PublishError("\n".join(refusals))
    if card_fields and remember and key:
        out["card_saved"] = K.set_fields(key, card_fields)

    set_key = (SG.set_id_extracts(key or scope) if extracts
               else SG.set_id(key or scope, segs))
    stage_root = workspace().derived / "share-segments" / bundle.safe_name(key or scope)
    target = Path(dest_dir) if dest_dir else None
    written: list[Path] = []
    rows: list[dict[str, Any]] = []
    try:
        for seg in segs:
            staged = SG.stage(seg, stage_root / bundle.safe_name(seg.key),
                              geometry=extracts and geometry)
            frames = (SG.extract_frames_for(seg, hash_frames=hash_frames) if extracts
                      else SG.frames_for(seg, hash_frames=hash_frames))
            m, _, _, _ = build_manifest(scope, runs=(staged, info),
                                        segment_frames=frames,
                                        card_fields=card_fields, **meta)
            m.case["frames_total"] = case_total
            m.case["segment"] = SG.segment_block(seg, set_key,
                                                 case_range=rng if extracts else None)
            m.schema = SG.SCHEMA_EXTRACT if extracts else SG.SCHEMA_SEGMENT
            if extracts:
                if frames_source:
                    m.case["frames_total_src"] = frames_source
                part = seg.pieces[0].part
                # Джерело зйомки — плівка САМЕ ЦЬОГО села: справа на двох
                # плівках інакше йшла б із посиланням на першу для всіх сіл.
                own_refs = _refs_from_sidecar(part.frames_dir)
                ext = part.extract or {}
                film = str(ext.get("fs_film") or "")
                # Плівку, названу людиною в `share part`, — у джерела зйомки;
                # з покажчика — ні: `refs` склеюють зйомки, а здогад покажчика
                # про чужу вирізку зйомкою не є.
                if (film and (ext.get("src") or {}).get("fs_film") != SG.SRC_INDEX
                        and not any(r.get("source") == "fs" for r in own_refs)):
                    own_refs.append({"source": "fs", "ref": f"film:{film}"})
                if own_refs:
                    m.refs = own_refs
                if part.frames_dir is not None:
                    fp = fingerprint.fingerprint(part.frames_dir)
                    if fingerprint.checked(fp):
                        m.frames["fingerprint"] = fp
                declared = int(ext.get("frames") or 0)
                if declared and not int(m.frames.get("total") or 0) and seg.pieces[0].stems is None:
                    # Зображень на диску немає (читали з PDF), а скільки кадрів у
                    # вирізці, людина назвала діапазоном на плівці.
                    m.frames = {**m.frames, "total": declared,
                                "on_disk": int(m.frames.get("listed") or 0)}
            verdict = gates.check(m, partial_why=partial_why)
            if not verdict.passed:
                raise PublishError(f"сегмент {seg.n}/{seg.of} «{seg.label}»: ворота "
                                   f"не пропустили:\n" + gates.describe(verdict))
            if target is None:
                stem = bundle.suggest_name(m)[: -len(bundle.SUFFIX)]
                if info.get("kind") == "run" or skip:
                    stem += f"_{_znak_prohoniv(run_dirs)}"
                target = journal.share_dir() / journal.OUTBOX / (stem + SEGMENTS_DIR_SUFFIX)
            if not written:
                # 🔴 Старі сегменти прибираються лише ПІСЛЯ повного пакування;
                # обрив посередині лишав теку з новими й старими разом, і
                # `share publish <тека>` віддав би обидва поділи. Позначка
                # знімається в кінці, після прибирання.
                target.mkdir(parents=True, exist_ok=True)
                (target / SEGMENTS_UNFINISHED).write_text(
                    "пакування сегментів не завершилось — перепакуйте справу "
                    "(nysh share pack --segments), перш ніж віддавати теку\n",
                    encoding="utf-8")
            # Вирізка — за своїм ключем, а не номером: номер зсувається з
            # кожним доданим селом, а ім'я файла мусить лишатись тим самим.
            tail = (f"~{bundle.safe_name(seg.key)}" if extracts
                    else f"~{seg.n:03d}of{seg.of:03d}")
            name = bundle.suggest_name(m)[: -len(bundle.SUFFIX)] + tail + bundle.SUFFIX
            wrote = bundle.write(target / name, m, staged, frames=frames)
            if int(wrote["bytes"]) > SG.POOL_MAX_TEXT_BYTES:
                Path(wrote["path"]).unlink(missing_ok=True)
                raise PublishError(
                    f"сегмент {seg.n}/{seg.of} «{seg.label}» важить "
                    f"{int(wrote['bytes']) >> 20} МБ — більше за стелю пулу "
                    f"{SG.POOL_MAX_TEXT_BYTES >> 20} МБ. Повторіть із меншим "
                    f"--segment-files (зараз {max_files})")
            written.append(Path(wrote["path"]))
            geom: dict[str, Any] | None = None
            geom_dirs = [d for d in staged if bundle.has_geometry(d)] if extracts else []
            if geom_dirs:
                geom = bundle.write(bundle.geom_path(Path(wrote["path"])), m, geom_dirs,
                                    frames=frames, patterns=bundle.PACKED_GEOM)
                written.append(Path(geom["path"]))
            journal.record(journal.PACKED, shifra=m.shifra, case_key=key,
                           pages=m.pages, bytes=wrote["bytes"],
                           sha256=wrote["sha256"], path=wrote["path"],
                           models=", ".join(m.models()),
                           segment=f"{seg.key} ({seg.n}/{seg.of})",
                           geom_bytes=int(geom["bytes"]) if geom else 0)
            rows.append({**seg.as_json(), **wrote, "pages": m.pages,
                         "frames": m.frames_total,
                         **({"geom": geom} if geom else {}),
                         **({"extract": m.case["segment"].get("extract")} if extracts else {}),
                         "warnings": [w.get("text") for w in
                                      verdict.as_json().get("warnings") or []]})
    finally:
        shutil.rmtree(stage_root, ignore_errors=True)
    # 🔴 Пакети попереднього поділу з цієї теки — геть: публікується тека
    # цілком, і старий сегмент поїхав би поруч із новими.
    stale: list[str] = []
    if target is not None and target.is_dir():
        keep = {p.resolve() for p in written}
        for f in target.glob("*" + bundle.SUFFIX):
            if f.resolve() not in keep:
                f.unlink()
                stale.append(f.name)
        (target / SEGMENTS_UNFINISHED).unlink(missing_ok=True)
    out.update(segments=rows, dir=str(target) if target else "", set=set_key,
               removed_stale=stale)
    return out
