"""Власник кадру котушки: яке читання кадру живе в пошуку.

Плівку (котушку) читають цілою, а потім її кадри забирають справи:
розкладка (`cases split`, паспорт частини `split_from`), склейка (`cases join`,
паспорт справи `join_from`), окрема тека справи з тією самою котушкою (досилка
`…_d100`: імена кадрів — номери FamilySearch). Доти облік дублів був
прапорцем на ЦІЛОМУ прогоні плівки (`superseded`), а правда посторінкова: кадри
«поза справами» (`-`) зникали з пошуку разом із прогоном, а прогони плівок, від
яких склейки взяли шматки, шукались удруге поруч зі справами (аудит 07.12.2026).

Тут власника виводять ПОСТОРІНКОВО, з боку справи, і нічого не пишуть у мету
прогонів. Правило для кадру *f* і родини голосу *v* (pysar, diak, logofet,
skryba, regent — префікс імені моделі):

* читання справ живі завжди;
* читання плівки живе лише тоді, коли для (*f*, *v*) немає читання справи;
  з кількох читань плівки живе одне: власна тека DGS, інша тека того самого DGS,
  дзеркало (декларація); за рівності — новіше;
* справа без прогону (чи без цієї сторінки, чи без цієї родини) кадр не
  забирає — він лишається за плівкою; «-» у карті заявою не є;
* картки й мішені зйомки (`_cards/`) у читанні плівки не живуть (D3).

🔴 Помилка лише в бік дубля: теку чи прогін, яких індекс не впізнав, не
ховають ніколи. Хіт двічі видно й лікується; схована сторінка не видна нікому.

Ідентичність котушки — паспорт (`dgs`, 9-значні `film`/`fetched_ref` → DGS,
7-значний `film` → MF), ім'я теки — лише запас. MF↔DGS і покриття рівня справи
— тільки декларацією людини (`reels.json`): ядро не вгадує за назвами джерел.

Дві похідні, обидві в `data/derived`:

* `owners_index.json` — тека → котушка, заяви, картки; перебудовується за
  ЕПОХОЮ (`owners.epoch`), яку торкають розкладка, склейка, обидва зняття,
  `rest_only`, декларація, перейменування прогону, `nysh case` (поля котушки й
  заяв), картки; `cases build` звіряє індекс із диском (`verify_index`);
* `owners_live.json` — сховані сторінки кожного прогону плівки з переліком
  залежностей (мети прогонів, від яких відповідь залежить). Наявність прогонів
  справ рахується під час запиту, кеш лише пам'ятає відповідь за штампами мет.
"""
from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import os
import re
import shutil
import time
import uuid
from collections.abc import Iterable, Iterator
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: Файл епохи власників — у `data/derived`.
EPOCH_NAME = "owners.epoch"
#: Похідний індекс тек.
INDEX_NAME = "owners_index.json"
#: Сховані сторінки прогонів плівок із залежностями.
LIVE_NAME = "owners_live.json"
#: Декларації людини: дзеркала MF↔DGS і покриття рівня справи.
REELS_NAME = "reels.json"
#: Рамка «лише читання» (`read_only`): похідні власників і кеш прогонів не пишуться.
_READ_ONLY: ContextVar[bool] = ContextVar("nysh_owners_read_only", default=False)


@contextlib.contextmanager
def read_only() -> Iterator[None]:
    """Нічого не писати: ні індекс, ні кеш сховного, ні `runs_cache` (аудит).

    Усе рахується в пам'яті процесу; на диску лишається як було."""
    from nyshporka import htr_store as S

    t1 = _READ_ONLY.set(True)
    t2 = S.CACHE_WRITE_OFF.set(True)
    try:
        yield
    finally:
        S.CACHE_WRITE_OFF.reset(t2)
        _READ_ONLY.reset(t1)


#: Версія формату індексу: змінилась — індекс перебудовується.
#: 6 — заява старої склейки (без `join_from` у паспорті) з журналу `_join.json`;
#: тека з шифрою-заглушкою цілої плівки (`…-film005601999`) — плівка, не досилка.
#: 7 — заява з журналу лише за шифри в паспорті (склейка без шифри — як була).
#: 8 — зсув номерів файлів теки відносно кадрів плівки (`shift`, `cases.filmno`).
INDEX_VERSION = 8
#: Шифра-заглушка цілої плівки: «ANRM 211-5-film005601999», «ДАЧвО 605-1-film110580211».
_FILM_SHIFRA = re.compile(r"-film\s*\d{6,}", re.IGNORECASE)
#: Версія кешу сховного: змінились правила — відповіді рахуються наново.
#: 4 — заява кадру лише сторінкою з текстом (N3) і `coverage` за лінією
#: моделі (крок А): відбитки котушок і мети тих самих прогонів не змінились,
#: тож старі записи інакше пройшли б звірку свіжими.
#: 5 — крок Б: читач і частина записів `align` теж ховаються, залежність від
#: файла сховища сторінок (`file:`), лік замін (`replaced`).
#: 6 — `align` + `prefer: reader`: частина поступається читачеві поза таблицею
#: й там, де не доведена (рецензія кроку Б, 08.12).
#: 7 — дві справи на тих самих кадрах: лишається одне читання лінії (аудит 08.12).
#: 8 — відбиток ключів залежностей (`kfp`), штамп `overrides.json` в епосі,
#: заміни спірної справи в `replaced`, захист і версія плівки-заглушки.
LIVE_VERSION = 8
#: Глибина обходу `data/raw`: `bess_early/anrm_88/film-…`, `anrm/f205_films/…`.
DEPTH = 3

#: Види тек в індексі.
KIND_FILM = "film"          # котушка, з якої забирали: її прогони — читання плівки
KIND_CASE = "case"          # тека справи із заявою (`split_from`/`join_from`)
KIND_REELCASE = "reelcase"  # тека справи з ідентичністю котушки (досилка)

_PASSPORTS = ("_source.json", "meta.json")
#: Завдання завантажувача: зсув номерів файлів відносно кадрів плівки (`cases.filmno`).
_FILM_JOB = "_fs_remote.json"
_SPLIT = "_split.json"
_JOIN = "_join.json"
_CARDS_DIR = "_cards"


class OwnersError(RuntimeError):
    """Дія над власниками неможлива — з причиною для людини."""


# ── дрібниці ─────────────────────────────────────────────────────────────────
def _derived() -> Path:
    from nyshporka.core.workspace import workspace

    return workspace().derived


def epoch_path() -> Path:
    return _derived() / EPOCH_NAME


def reels_path() -> Path:
    """Декларації котушок — поруч із ручними прив'язками (`cases/overrides.json`)."""
    from nyshporka.cases.resolve import overrides_path

    return overrides_path().parent / REELS_NAME


def touch(why: str = "", folders: Iterable[str | Path] | None = None) -> None:
    """Нова епоха: індекс власників звіриться при наступному питанні.

    `folders` — теки, чиї паспорти чи журнали змінились: індекс перечитає лише
    їх (журнал `owners.dirty`), а кеш сховного перерахує лише котушки, чиї
    записи індексу змінились. `None` — невідомо, що змінилось: повний обхід
    `data/raw` (≈15 с на живому). Порожній перелік — тек не чіпали
    (перейменування прогону, декларація, `--sync`).

    Вміст — випадковий токен, а не лише час: два торкання в межах однієї
    роздільності годинника файлової системи інакше дали б ту саму епоху.
    🔴 Журнал пишеться ДО токена: хто побачив новий токен, бачить і теки.
    """
    from nyshporka.utils.atomic import atomic_write_text

    p = epoch_path()
    full = folders is None
    with contextlib.suppress(OSError):
        p.parent.mkdir(parents=True, exist_ok=True)
    try:
        _mark_dirty(folders)
    except OSError:
        # 🔴 Журнал не дописався (на Windows його саме міг замінювати інший `nysh`):
        # епоха однаково нова, але індекс мусить обійти `data/raw` цілком — інакше
        # змінена тека лишилась би невидимою до наступного обходу (рецензія 09.12).
        full = True
        # Позначка в епосі не тримається: наступне вдале торкання (інший процес,
        # `folders=[…]`) переписує епоху без неї, і повний обхід губився
        # (рецензія 13.12.2026, B11). Окремий файл знімає лише сам повний обхід.
        with contextlib.suppress(OSError):
            atomic_write_text(full_path(), uuid.uuid4().hex + "\n")
    with contextlib.suppress(OSError):
        atomic_write_text(p, json.dumps({"token": uuid.uuid4().hex,
                                         "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                                         "why": why, **({"full": True} if full else {})},
                                        ensure_ascii=False) + "\n")
    forget()


#: Журнал змінених тек (перший рядок — покоління, далі — шляхи).
DIRTY_NAME = "owners.dirty"
#: Більший журнал — наступне торкання робить повний обхід і заводить новий.
DIRTY_MAX_BYTES = 4 << 20


def dirty_path() -> Path:
    return _derived() / DIRTY_NAME


def _dirty_state() -> tuple[str, int]:
    """(покоління журналу, розмір у байтах); журналу немає — ("", 0)."""
    try:
        with open(dirty_path(), "rb") as fh:
            head = fh.readline().decode("utf-8", "replace").strip()
            size = os.fstat(fh.fileno()).st_size
    except OSError:
        return "", 0
    return head, size


def _new_generation() -> str:
    from nyshporka.utils.atomic import atomic_write_text

    gen = uuid.uuid4().hex
    atomic_write_text(dirty_path(), gen + "\n")
    return gen


def _mark_dirty(folders: Iterable[str | Path] | None) -> None:
    if folders is None:
        _new_generation()           # повний обхід: старі записи журналу ні до чого
        return
    # 🔴 Шлях — лексичний (як його бачить простір), не справжній: тека за
    # junction (`data/raw/anrm_211` → `T:/…/archive`) справжнім шляхом лежить
    # поза `data/raw`, і журнал викидав її з індексу (рецензія 2, N1).
    lines = []
    for f in folders:
        with contextlib.suppress(OSError, ValueError):
            lines.append(_journal_path(f))
    if not lines:
        return
    head, size = _dirty_state()
    if not head or size > DIRTY_MAX_BYTES:
        _new_generation()
        return
    with open(dirty_path(), "a", encoding="utf-8") as fh:
        fh.write("".join(x + "\n" for x in lines))


def _journal_path(f: str | Path) -> str:
    """Шлях теки для журналу `owners.dirty` — лексичний під `data/raw`.

    `_lexical` розгортає лише junction верхнього рівня (`data/raw/<архів>`);
    тека за глибшим (`data/raw/anrm/f205_films/<плівка>` → T:), названа
    справжнім шляхом, лишалась поза `data/raw`, і будь-який процес — і зі
    старим ядром — викидав її з індексу до повного обходу (08.12.2026: друга
    `--add-part` у пачці не бачила плівки). Лексичний шлях знає запис індексу."""
    from nyshporka import library as L

    raw = Path(L.raw_dir())
    lex = _lexical(raw, Path(f))
    if lex is not None:
        return os.path.abspath(str(lex))
    real = os.path.normcase(os.path.realpath(str(f)))
    rec = (_INDEX.folders.get(real) if _INDEX is not None else None) or {}
    if not rec.get("path"):
        rec = (_read_json(_derived() / INDEX_NAME).get("folders") or {}).get(real) or {}
    got = str(rec.get("path") or "")
    if got and _lexical(raw, Path(got)) is not None:
        return os.path.abspath(got)
    return os.path.abspath(str(f))


def _file_sig(p: Path) -> str:
    try:
        st = p.stat()
    except OSError:
        return "-"
    return f"{st.st_mtime_ns:x}-{st.st_size:x}"


#: Позначка «потрібен повний обхід» (журнал змінених тек не дописався); знімає її
#: лише сам повний обхід — наступні торкання її не переписують.
FULL_NAME = "owners.full"


def full_path() -> Path:
    return _derived() / FULL_NAME


def _full_pending() -> str:
    """Вміст позначки повного обходу (унікальний токен) або порожньо."""
    try:
        return full_path().read_text(encoding="utf-8").strip() or "-"
    except OSError:
        return ""


def _epoch_full() -> bool:
    """Епоха вимагає повного обходу: журнал змінених тек тоді не дописався."""
    try:
        return bool(json.loads(epoch_path().read_text(encoding="utf-8")).get("full"))
    except (OSError, ValueError, AttributeError):
        return False


def _epoch_token() -> str:
    try:
        raw = json.loads(epoch_path().read_text(encoding="utf-8"))
        return str(raw.get("token") or "") or "-"
    except (OSError, ValueError, AttributeError):
        return "-"


def sig() -> str:
    """Відбиток стану власників: епоха + декларації. Для штампа переліку прогонів."""
    return f"o{INDEX_VERSION}:{_epoch_token()}:{_file_sig(reels_path())}"


def _read_json(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _norm(p: str | Path) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def _real(p: str | Path) -> str:
    """Шлях для порівняння: справжній (крізь junction `data/raw/…` → `T:/…/archive`).

    Відносний шлях — від робочої теки або від кореня простору (`join._here`)."""
    from nyshporka.cases import join as J

    q = J._here(p)
    return os.path.normcase(os.path.realpath(q))


_DIGITS = re.compile(r"\d+")


def frame_no(name: str) -> int | None:
    """Номер кадру з імені: остання група цифр основи (`0341.jpg` → 341,
    `2328638_0515.jpg` → 515). Без цифр — `None`."""
    got = _DIGITS.findall(Path(str(name)).stem)
    return int(got[-1]) if got else None


def stem_of(name: str) -> str:
    """Основа імені кадру (як `Path.stem`) — рядковими операціями: `Path` на
    839 тис. сторінок `health` коштував 37 с із 130 (замір 07.12, крок Б)."""
    return os.path.splitext(os.path.basename(str(name)))[0]


def _txt_stems(d: Path | None) -> set[str]:
    """Основи `*.txt` теки прогону одним `scandir` (не `glob`: 30 с на живому)."""
    if d is None:
        return set()
    try:
        with os.scandir(d) as it:
            return {e.name[:-4] for e in it if e.name.endswith(".txt")}
    except OSError:
        return set()


def family_of(model: str) -> str:
    """Родина голосу з імені моделі: `pysar_cyr_v17.pt` → `pysar`, `diak_v4` → `diak`."""
    name = Path(str(model).strip()).name.lower()
    head = re.split(r"[_.\-\s]", name, maxsplit=1)[0]
    return head or "?"


@functools.lru_cache(maxsize=4096)
def families_of(model_field: str) -> frozenset[str]:
    """Родина голосу прогону — одна: те, що після ОСТАННЬОГО «+».

    Прогін доданого голосу (`--with`) пише в меті `pysar_cyr_v31.pt+diak_v16`:
    перша частина — модель рядків основного прогону, голос — друга (так само
    `train.cut.model_voice`, `share.bundle`). Дві родини з такого імені дали б
    прогонові Дяка право ховати Писаря тієї самої плівки (рецензія 07.12:
    ~1 тис. живих сторінок на трьох плівках)."""
    last = str(model_field or "").rsplit("+", 1)[-1].strip()
    return frozenset({family_of(last) if last else "?"})


#: Розширення файлів ваг, які відкидаються з імені моделі.
_MODEL_EXT = (".pt", ".pth", ".mlmodel", ".safetensors", ".onnx", ".bin", ".ckpt")
#: Лінії з різними іменами, що є однією лінією (Дяк: `diak_v16` і `diak_cyr_v6`).
_LINE_ALIASES = {"diak_cyr": "diak"}


@functools.lru_cache(maxsize=4096)
def voice_of(model_field: str) -> tuple[str, int | None]:
    """Лінія й версія голосу прогону: ім'я моделі (після останнього «+») без
    `_vN` і розширення, і N. Версію не розібрано — `None`.

    🔴 Порівнювати можна лише версії однієї ЛІНІЇ (рішення координатора,
    рецензія 2): номер у межах родини дає хибний порядок (`skryba_f792_v6`
    kraken проти бойового `skryba_pp_v5`), а дата прогону як тай-брейк на
    живому відкрила б ≈402 тис. сторінок."""
    last = str(model_field or "").rsplit("+", 1)[-1].strip()
    name = Path(last).name.lower()
    for ext in _MODEL_EXT:
        if name.endswith(ext):
            name = name[: -len(ext)]
            break
    m = re.fullmatch(r"(.+?)_v(\d+)", name)
    if not m:
        return (name or "?", None)
    return (_LINE_ALIASES.get(m.group(1), m.group(1)), int(m.group(2)))


def not_older(a: tuple[str, int | None], b: tuple[str, int | None]) -> bool:
    """Голос `a` не старший за `b`: та сама лінія, обидві версії розібрано, a ≥ b.

    Різні лінії чи нерозібрана версія — `False`: порядку немає, живуть обидва."""
    return a[0] == b[0] and a[1] is not None and b[1] is not None and a[1] >= b[1]


def reel_of(meta: dict[str, Any], dirname: str = "") -> tuple[str, str]:
    """Ідентичність котушки теки: (`DGS:<9>` | `MF:<7>` | ``, звідки).

    Паспорт першим: `dgs`, 9-значні `film` чи `fetched_ref` → DGS; 7-значний
    `film` → MF. Ім'я теки (група з 9 чи 7 цифр) — лише запас."""
    dgs = str(meta.get("dgs") or "").strip()
    if dgs.isdigit() and len(dgs) == 9:
        return f"DGS:{dgs}", "passport"
    for key in ("film", "fetched_ref"):
        val = str(meta.get(key) or "").strip()
        if val.isdigit() and len(val) == 9:
            return f"DGS:{val}", "passport"
    film = str(meta.get("film") or "").strip()
    if film.isdigit() and len(film) == 7:
        return f"MF:{film}", "passport"
    for grp in _DIGITS.findall(dirname or ""):
        if len(grp) == 9:
            return f"DGS:{grp}", "name"
        if len(grp) == 7:
            return f"MF:{grp}", "name"
    return "", ""


# ── декларації ───────────────────────────────────────────────────────────────
def load_reels(*, strict: bool = False) -> dict[str, Any]:
    """`reels.json`: {"mirrors": [...], "coverage": [...]}; немає файла — порожньо.

    `strict` — для того, хто злитий результат ЗАПИСУЄ (`declare`): побитий файл —
    `OwnersError` з назвою файла. Без цього `declare` клав на місце побитого
    `reels.json` лише нові записи, і всі ручні декларації зникали (рецензія
    13.12.2026, B5). Читачі лишаються терплячими (облік не сміє зірвати збірку),
    а файл називає червоний рядок обліку (`health` → `reels_unreadable`)."""
    if strict:
        from nyshporka.utils.atomic import CorruptFileError, read_json_object

        try:
            raw = read_json_object(reels_path())
        except CorruptFileError as exc:
            raise OwnersError(
                f"декларації {exc.path} не розбираються ({exc.why}), тож нічого не дописую. "
                f"Полагодьте файл руками (або поверніть з копії) і повторіть; без нього "
                f"облік іде так, ніби дзеркал і покриття не оголошено") from None
    else:
        raw = _read_json(reels_path())
    return {"version": 1, "mirrors": list(raw.get("mirrors") or []),
            "coverage": list(raw.get("coverage") or [])}


def _int(v: Any, what: str) -> int:
    try:
        return int(str(v).strip().split(".")[0])
    except (TypeError, ValueError):
        raise OwnersError(f"{what}: «{v}» — не число кадру") from None


def reels_problem() -> str:
    """Чому `reels.json` не читається — або порожньо (файла немає чи він цілий)."""
    from nyshporka.utils.atomic import CorruptFileError, read_json_object

    try:
        read_json_object(reels_path())
    except CorruptFileError as exc:
        return str(exc)
    return ""


def validate_reels(data: dict[str, Any]) -> list[str]:
    """Помилки декларацій (порожньо — усе гаразд). Нічого не вгадує й не виправляє."""
    from nyshporka.core import casekey

    errs: list[str] = []
    seen_mf: dict[tuple[str, int, int], str] = {}
    for i, m in enumerate(data.get("mirrors") or []):
        where = f"mirrors[{i}]"
        if not isinstance(m, dict):
            errs.append(f"{where}: мусить бути об'єктом")
            continue
        mf, dgs = str(m.get("mf") or "").strip(), str(m.get("dgs") or "").strip()
        if not (mf.isdigit() and len(mf) == 7):
            errs.append(f"{where}: mf «{mf}» — чекаю 7 цифр мікрофільму")
        if not (dgs.isdigit() and len(dgs) == 9):
            errs.append(f"{where}: dgs «{dgs}» — чекаю 9 цифр DGS")
        try:
            a, b = _int(m.get("from", 1), where + ".from"), _int(m.get("to", 99999), where + ".to")
            _int(m.get("offset", 0), where + ".offset")
        except OwnersError as exc:
            errs.append(str(exc))
            continue
        if a > b:
            errs.append(f"{where}: from {a} більше за to {b}")
        for (omf, oa, ob), odgs in seen_mf.items():
            if omf == mf and not (b < oa or a > ob) and odgs != dgs:
                errs.append(f"{where}: кадри MF {mf} {a}–{b} уже віддано DGS {odgs}")
        seen_mf[(mf, a, b)] = dgs
        if not str(m.get("why") or "").strip():
            errs.append(f"{where}: не названо підставу (why)")
    for i, c in enumerate(data.get("coverage") or []):
        where = f"coverage[{i}]"
        if not isinstance(c, dict):
            errs.append(f"{where}: мусить бути об'єктом")
            continue
        dgs = str(c.get("dgs") or "").strip()
        if not (dgs.isdigit() and len(dgs) == 9):
            errs.append(f"{where}: dgs «{dgs}» — чекаю 9 цифр DGS")
        try:
            a, b = _int(c.get("from"), where + ".from"), _int(c.get("to"), where + ".to")
        except OwnersError as exc:
            errs.append(str(exc))
            continue
        if a > b:
            errs.append(f"{where}: from {a} більше за to {b}")
        if str(c.get("prefer") or "") not in ("", "reader", "film"):
            errs.append(f"{where}: prefer «{c.get('prefer')}» — лише «reader» або «film»")
        key = str(c.get("key") or "").strip()
        ck = casekey.parse(key)
        if ck is None or ck.bundle:
            errs.append(f"{where}: key «{key}» — не ключ справи (напр. ANRM/134/2/448)")
        if not str(c.get("why") or "").strip():
            errs.append(f"{where}: не названо підставу (why)")
        if "align" in c:
            errs += _validate_align(where, c, a, b)
    # 1:1 по всіх записах: сторінка читача — один кадр (і через дві котушки
    # того самого читача), кадр котушки — одна сторінка
    pages: dict[tuple[str, str, str], str] = {}
    frames_: dict[tuple[str, int], str] = {}
    for i, c in enumerate(data.get("coverage") or []):
        if not isinstance(c, dict) or not isinstance(c.get("align"), dict):
            continue
        for k, v in c["align"].items():
            pk = (str(c.get("key") or ""), str(c.get("reader") or ""), str(v).strip())
            if pk in pages:
                errs.append(f"coverage[{i}].align: сторінку читача «{v}» уже віддано кадру "
                            f"{pages[pk]} — таблиця мусить бути 1:1")
            pages[pk] = f"{c.get('dgs')}:{k}"
            with contextlib.suppress(TypeError, ValueError):
                fk = (str(c.get("dgs") or ""), int(k))
                if fk in frames_:
                    errs.append(f"coverage[{i}].align: кадр {k} котушки {c.get('dgs')} уже "
                                f"зіставлено в {frames_[fk]} — таблиця мусить бути 1:1")
                frames_[fk] = f"coverage[{i}]"
    return errs


def _validate_align(where: str, c: dict[str, Any], a: int, b: int) -> list[str]:
    """Помилки таблиці `align` одного запису (крок Б): кадр котушки → основа
    сторінки названого читача (`reader` — основний прогін, його голоси —
    `<reader>-…`). `prefer` разом з `align` не годиться: таблиця вирішує
    посторінково. `prefer: "reader"` разом з нею — проміжок поводиться як стара
    декларація (плівку й частину ховає читач у родинах, які він має), крім
    кадрів таблиці, де частину доведено новішою й не біднішою; `prefer: "film"`
    — ні."""
    errs: list[str] = []
    al = c.get("align")
    if not isinstance(al, dict):
        return [f"{where}: align мусить бути об'єктом «кадр котушки → основа сторінки читача»"]
    if not str(c.get("reader") or "").strip():
        errs.append(f"{where}: align без reader — назвіть основний прогін читача")
    if str(c.get("prefer") or "") not in ("", "reader"):
        errs.append(f"{where}: prefer «{c.get('prefer')}» разом з align — лише «reader» "
                    f"(частина поступається читачеві там, де таблиця її не довела)")
    for k, v in al.items():
        try:
            f = int(str(k))
        except ValueError:
            errs.append(f"{where}.align: «{k}» — не номер кадру")
            continue
        if not a <= f <= b:
            errs.append(f"{where}.align: кадр {f} поза проміжком {a}–{b}")
        if not isinstance(v, str) or not v.strip() or "/" in v or "\\" in v:
            errs.append(f"{where}.align[{k}]: «{v}» — не основа сторінки читача")
    return errs


def _decl_id(kind: str, d: dict[str, Any]) -> tuple[Any, ...]:
    if kind == "mirrors":
        return (str(d.get("mf")), str(d.get("dgs")), int(d.get("from", 1)), int(d.get("to", 99999)))
    return (str(d.get("dgs")), int(d["from"]), int(d["to"]), str(d.get("key")))


def declare(path: str | Path, *, dry_run: bool = False) -> dict[str, Any]:
    """Злити декларації з файла (формат `reels.json`) у `reels.json` простору.

    Запис із `"remove": true` прибирає такий самий наявний. Перевірка — до
    запису: помилка хоч в одному рядку — не пишеться нічого."""
    from nyshporka.utils.atomic import atomic_write_text

    src = Path(path)
    try:
        incoming = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise OwnersError(f"декларацію «{path}» не прочитано: {exc}") from None
    if not isinstance(incoming, dict):
        raise OwnersError(f"декларація «{path}» мусить бути об'єктом "
                          f"{{\"mirrors\": [...], \"coverage\": [...]}}")
    cur = load_reels(strict=True)
    added = removed = 0
    for kind in ("mirrors", "coverage"):
        rows = list(cur.get(kind) or [])
        for d in incoming.get(kind) or []:
            if not isinstance(d, dict):
                raise OwnersError(f"{kind}: запис мусить бути об'єктом — {d!r}")
            if d.get("remove"):
                try:
                    want = _decl_id(kind, d)
                except (KeyError, TypeError, ValueError):
                    raise OwnersError(f"{kind}: запис на зняття неповний — {d!r}") from None
                keep = [r for r in rows if _decl_id(kind, r) != want]
                removed += len(rows) - len(keep)
                rows = keep
                continue
            errs = validate_reels({kind: [d]})
            if errs:
                raise OwnersError("; ".join(errs))
            want = _decl_id(kind, d)
            rows = [r for r in rows if _decl_id(kind, r) != want]
            rows.append({k: v for k, v in d.items() if k != "remove"})
            added += 1
        cur[kind] = rows
    errs = validate_reels(cur)
    if errs:
        raise OwnersError("декларації разом суперечать: " + "; ".join(errs))
    out = {"path": str(reels_path()), "added": added, "removed": removed,
           "mirrors": len(cur["mirrors"]), "coverage": len(cur["coverage"]),
           "dry_run": dry_run}
    if not dry_run:
        reels_path().parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(reels_path(), json.dumps(cur, ensure_ascii=False, indent=1) + "\n")
        touch("declare", folders=[])
    return out


# ── індекс тек ───────────────────────────────────────────────────────────────
#: Найдовший крайовий шматок «-», який облік вважає картками (сховано з читання
#: плівки). Не `cards.LEADER_MAX` (6): той вирішує, чи шматок — справа, а тут
#: сховане зникає з пошуку. Замір на живому 07.12 (крайові «-» карт карток,
#: 1212 рядків): 1 кадр — 46, 2 — 592, 3 — 542, 4 — 31, 6 — 1, 5 — жодного.
#: Довший шматок ракордом не підтверджено, тож він лишається в пошуку:
#: помилка в бік дубля (картка в пошуку), а не схованого тексту.
EDGE_CARDS_MAX = 4


def _card_names(d: Path) -> list[str]:
    """Кадри-картки й мішені зйомки теки (D3) — за ознаками самого ядра.

    * кадр із `_cards/_ocr.jsonl`, чий текст `cardread.kind_of` визначає як
      картку чи мішень (усе, крім `other`);
    * крайовий шматок «-» карти `_cards/map.json` (перший чи останній рядок) не
      довший за `EDGE_CARDS_MAX` кадрів — ракорд, таблиця роздільності.
    """
    from nyshporka.cases import cardread as CR

    cdir = d / _CARDS_DIR
    out: set[str] = set()
    ocr = cdir / CR.OCR_CACHE
    if ocr.is_file():
        try:
            lines = ocr.read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        for line in lines:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict) or not row.get("name"):
                continue
            if CR.kind_of(str(row.get("en") or ""), str(row.get("ru") or "")) != "other":
                out.add(str(row["name"]))
    mp = cdir / CR.MAP
    if mp.is_file():
        try:
            rows = json.loads(mp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            rows = []
        if isinstance(rows, list) and rows:
            for row in (rows[0], rows[-1]):
                if not isinstance(row, dict) or str(row.get("spr") or "") != "-":
                    continue
                a, b = frame_no(str(row.get("first") or "")), frame_no(str(row.get("last") or ""))
                if a is None or b is None or b < a or b - a + 1 > EDGE_CARDS_MAX:
                    continue
                first, last = str(row["first"]), str(row["last"])
                ext = Path(first).suffix
                width = len(stem_of(first))
                for n in range(a, b + 1):
                    name = f"{n:0{width}d}{ext}"
                    if first <= name <= last:
                        out.add(name)
    return sorted(out)


def _map_rows(d: Path) -> list[dict[str, Any]]:
    from nyshporka.cases import cardread as CR

    mp = d / _CARDS_DIR / CR.MAP
    if not mp.is_file():
        return []
    try:
        rows = json.loads(mp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _lst(x: Any) -> list[Any]:
    """Поле паспорта чи журналу, яке має бути переліком: інша форма — порожньо, а не виняток.

    🔴 Один паспорт нетипової форми (`split_into` числом, `runs` рядком) валив `index()`, а
    `cases build` і пошук ковтали виняток мовчки — облік власників вимикався для всього
    простору, і хіти йшли двічі (рецензія 09.12; той самий клас, що `covers` у 0.49.10)."""
    return list(x) if isinstance(x, (list, tuple)) else []


def _sep(x: Any) -> str:
    """Шлях із паспорта чи журналу — роздільниками цієї системи.

    Журнали й паспорти, записані на Windows (`data\\raw\\anrm_211\\film-…`), на Linux і
    macOS читались як одне ім'я з зворотними скісними — тека не знаходилась (CI 09.12,
    простір, перенесений з Windows)."""
    s = str(x or "")
    return s.replace("\\", "/") if os.sep == "/" else s


def _piece_offset(p: dict[str, Any]) -> dict[str, int]:
    """Зсув частини склейки, чиї кадри названо номерами плівки (`join._plan`).

    Склейка без цього поля (зроблена раніше чи без зсуву) носить імена файлів."""
    with contextlib.suppress(TypeError, ValueError):
        off = int(p.get("offset") or 0)
        return {"offset": off} if off else {}
    return {}


def _folder_record(d: Path) -> dict[str, Any] | None:
    """Те, що індексу треба знати про теку: паспорт, журнали, картки."""
    from nyshporka.cases import filmno as FN
    from nyshporka.core import skanoteka

    STATS["folder_record"] += 1
    fsig = _fsig(d)          # до читання: правка під час читання — новий підпис
    side = _read_json(d / "_source.json")
    loader = _read_json(d / "meta.json")
    meta = {**loader, **side}
    split_j = _read_json(d / _SPLIT)
    if skanoteka.is_map(split_j):
        split_j = {}       # карта сканів Сканотеки ПТГ, а не журнал розбивки
    join_j = _read_json(d / _JOIN)
    if not (meta or split_j or join_j):
        return None
    reel, reel_from = reel_of(meta, d.name)
    rec: dict[str, Any] = {
        "path": str(d), "reel": reel, "reel_from": reel_from,
        "shifra": str(meta.get("shifra") or ""),
        "spr_to": bool(meta.get("spr_to")),
        "split_into": [str(k) for k in _lst(meta.get("split_into"))],
        "joined_into": str(meta.get("joined_into") or ""),
        "joined_parts": [p for p in _lst(meta.get("joined_parts")) if isinstance(p, dict)],
        "repo": str(meta.get("repo") or ""),
    }
    sh = FN.shift_of(d, meta) if reel else None
    if sh:
        # Номер файла — не номер кадру плівки (`cases.filmno`). Поле лише там, де зсув є.
        rec["shift"] = {"reel": f"DGS:{sh['dgs']}", "offset": sh["offset"]}
    # Групи каталогу FS — лише для аудиту (шифра проміжку), у сховане не йдуть.
    cat: list[dict[str, Any]] = []
    for g in _lst(meta.get("catalog_groups")):
        if isinstance(g, dict):
            with contextlib.suppress(TypeError, ValueError):
                cat.append({"ref": str(g.get("ref") or ""), "first": int(g.get("first") or 0),
                            "last": int(g.get("last") or 0)})
    if cat:
        rec["catalog"] = cat
    sf = meta.get("split_from")
    if isinstance(sf, dict) and sf.get("dir"):
        rec["split_from"] = {"dir": _sep(sf["dir"]), "first": str(sf.get("first") or ""),
                             "last": str(sf.get("last") or "")}
    jf = meta.get("join_from")
    if isinstance(jf, list) and jf:
        rec["join_from"] = [{"dir": _sep(p.get("dir")), "film": str(p.get("film") or ""),
                             "first": str(p.get("first") or ""), "last": str(p.get("last") or ""),
                             **_piece_offset(p)}
                            for p in jf if isinstance(p, dict)]
    if _lst(split_j.get("parts")):
        rec["split_journal"] = {
            "state": str(split_j.get("state") or ""),
            "runs": [str(r) for r in _lst(split_j.get("runs"))],
            "parts": [{"spr": str(p.get("spr") or ""), "key": str(p.get("key") or ""),
                       "first": str(p.get("first") or ""), "last": str(p.get("last") or ""),
                       "dir": _sep(p.get("dir"))}
                      for p in _lst(split_j["parts"]) if isinstance(p, dict)]}
    if _lst(join_j.get("pieces")) and not rec.get("join_from") and rec.get("shifra"):
        # 🔴 Склейка до 0.37.x (до 29.10.2026) писала лише журнал: паспорт без
        # `join_from`, і тека ставала досилкою котушки з паспорта. Сторінка
        # `0420_007785403_0300` хвоста з другої плівки тоді лягала на кадр 300
        # ПЕРШОЇ плівки — чужа заява (ANRM 205-1-4422 проти 4025: хибна пара
        # «справа + справа» й сховане читання плівки; аудит 08.12, 6 тек). Заява
        # береться з журналу: ті самі шматки, що поклала склейка.
        # Лише з шифрою в паспорті: сучасна склейка БЕЗ шифри теж пише самий
        # журнал (`join.py`), і її тека лишається, як була (рецензія 08.12, п. 4).
        got = [{"dir": _sep(p.get("src")), "film": str(p.get("label") or ""),
                "first": str(p.get("first") or ""), "last": str(p.get("last") or ""),
                **_piece_offset(p)}
               for p in _lst(join_j["pieces"])
               if isinstance(p, dict) and p.get("src") and p.get("label")]
        if got:
            rec["join_from"] = got
    if _lst(join_j.get("pieces")):
        jr = join_j.get("runs")
        rec["join_journal"] = {
            "key": str(join_j.get("key") or ""),
            "runs": {str(k): str(v) for k, v in jr.items()} if isinstance(jr, dict) else {},
            "pieces": [{"src": _sep(p.get("src")), "first": str(p.get("first") or ""),
                        "last": str(p.get("last") or ""), "label": str(p.get("label") or "")}
                       for p in _lst(join_j["pieces"]) if isinstance(p, dict)]}
    rec["fsig"] = fsig
    if (d / _CARDS_DIR).is_dir():
        rec["cards"] = _card_names(d)
        rec["map"] = _map_rows(d)
    return rec


def _walk(raw: Path) -> Iterable[Path]:
    """Теки з паспортом чи журналом під `data/raw` — до `DEPTH` рівнів.

    Тека з паспортом глибше першого рівня — лист: у теки кадрів не спускаємось
    (обхід кожної справи перелічив би мільйони кадрів). Тека першого рівня
    (`data/raw/<архів>`) з паспортом — це паспорт архіву, а не справи: у неї
    спускаємось (рецензія 07.12: `rgia_592/_source.json` ховав від індексу 186
    тек — джерела розкладок і частини). Таких тек кілька десятків. Підтеки з «_»
    і «.» (`_cards`, кеші) — не теки справ."""
    stack: list[tuple[Path, int]] = [(raw, 0)]
    names = (*_PASSPORTS, _SPLIT, _JOIN)
    while stack:
        here, depth = stack.pop()
        try:
            entries = [e for e in os.scandir(here) if e.is_dir()
                       and not e.name.startswith(("_", "."))]
        except OSError:
            continue
        for e in sorted(entries, key=lambda x: x.name):
            p = Path(e.path)
            if any(os.path.isfile(os.path.join(e.path, n)) for n in names):
                yield p
                if depth == 0 and DEPTH > 1:
                    stack.append((p, depth + 1))
                continue
            if depth + 1 < DEPTH:
                stack.append((p, depth + 1))


@dataclass
class Index:
    """Тека (справжній шлях, `normcase`) → запис; псевдоніми шляхів; декларації."""

    folders: dict[str, dict[str, Any]]
    aliases: dict[str, str]
    reels: dict[str, Any]
    sig: str
    #: котушка → теки (справжні), що її несуть
    by_reel: dict[str, list[str]] = field(default_factory=dict)
    #: справжня тека джерела → теки справ, що забрали з неї кадри
    claimants_of: dict[str, list[str]] = field(default_factory=dict)
    #: ключ справи → теки склейок (`join_from`) під ним; рахується на вимогу
    join_dests: dict[str, list[str]] | None = None
    #: котушка → відбиток (`_reel_fp`) у межах цього індексу
    fp_memo: dict[str, str] = field(default_factory=dict)
    #: корені `data/raw` (шляхом простору й справжнім) із роздільником у кінці
    roots: tuple[str, ...] = ()
    #: записи `coverage` з таблицею `align` (крок Б), розібрані; рахується на вимогу
    align_recs: list[AlignRec] | None = None

    def folder(self, real: str) -> dict[str, Any] | None:
        return self.folders.get(real)


#: Файли теки, від яких залежить її запис в індексі (підпис — час і розмір).
_SIG_FILES = (*_PASSPORTS, _SPLIT, _JOIN, _FILM_JOB, f"{_CARDS_DIR}/map.json",
              f"{_CARDS_DIR}/_ocr.jsonl")


def _fsig(d: Path) -> str:
    return "|".join(_file_sig(d / n) for n in _SIG_FILES)


def _resolve(rec: dict[str, Any]) -> None:
    """Заяви з боку справи: шляхи джерел — справжніми (крізь junction)."""
    sf = rec.get("split_from")
    if sf:
        with contextlib.suppress(OSError, ValueError):
            sf["real"] = _real(sf["dir"])
    for jf in rec.get("join_from") or []:
        with contextlib.suppress(OSError, ValueError):
            jf["real"] = _real(jf["dir"]) if jf["dir"] else ""
    for piece in (rec.get("join_journal") or {}).get("pieces") or []:
        with contextlib.suppress(OSError, ValueError):
            piece["real"] = _real(piece["src"]) if piece["src"] else ""


#: лічильник для тестів і замірів: скільки тек прочитано з диска
STATS: dict[str, int] = {"folder_record": 0, "compute_reel": 0, "walk": 0}


def _build_index(prev: dict[str, Any] | None = None) -> dict[str, Any]:
    """Обхід `data/raw`. Запис теки, чиї файли (паспорти, журнали, картки) не
    змінились за підписом, береться з `prev` без читання JSON."""
    from nyshporka import library as L
    from nyshporka.core.dovha import Dovha

    STATS["walk"] += 1
    raw = L.raw_dir()
    khid = Dovha("обходжу теки з кадрами", 0, None)
    old: dict[str, dict[str, Any]] = (prev or {}).get("folders") or {}
    folders: dict[str, dict[str, Any]] = {}
    aliases: dict[str, str] = {}
    for d in _walk(raw):
        khid.krok()
        try:
            real = os.path.normcase(os.path.realpath(d))
        except OSError:
            continue
        was = old.get(real)
        if was is not None and was.get("fsig") == _fsig(d):
            rec: dict[str, Any] | None = was
        else:
            rec = _folder_record(d)
            if rec is not None:
                _resolve(rec)
        if rec is None:
            continue
        folders[real] = rec
        aliases[_norm(d)] = real
        aliases[real] = real
    return {"version": INDEX_VERSION, "folders": folders, "aliases": aliases}


def _lexical(raw: Path, d: Path) -> Path | None:
    """Тека `d` лексичним шляхом під `data/raw` — так, як її бачить `_walk`.

    Шлях журналу вже лексичний; справжній шлях (крізь junction верхнього рівня
    `data/raw/<архів>` → інший диск) переводиться назад за тими junction'ами.
    Поза `data/raw` — `None`."""
    lex = os.path.abspath(d)
    base = os.path.abspath(raw)
    try:
        if os.path.commonpath([os.path.normcase(lex), os.path.normcase(base)]) \
                == os.path.normcase(base):
            return Path(lex)
    except ValueError:
        pass
    real = os.path.normcase(os.path.realpath(lex))
    try:
        entries = list(os.scandir(base))
    except OSError:
        return None
    for e in entries:
        try:
            top = os.path.normcase(os.path.realpath(e.path))
        except OSError:
            continue
        if top == os.path.normcase(e.path):
            continue                       # не зв'язок — лексичний шлях і так під raw
        try:
            if os.path.commonpath([real, top]) == top:
                return Path(e.path) / os.path.relpath(real, top)
        except ValueError:
            continue
    return None


def _reachable(raw: Path, d: Path) -> bool:
    """Чи обхід `_walk` дійшов би до теки `d` (глибина, теки «_»/«.», листи).

    Рахується від ЛЕКСИЧНОГО шляху під `data/raw`, як і сам обхід: справжній
    шлях теки за junction лежить поза `data/raw` (рецензія 2, N1)."""
    lex = _lexical(raw, d)
    if lex is None:
        return False
    try:
        rel = Path(os.path.relpath(lex, os.path.abspath(raw)))
    except ValueError:
        return False
    parts = rel.parts
    if not parts or parts[0] == ".." or len(parts) > DEPTH:
        return False
    if any(p.startswith(("_", ".")) for p in parts):
        return False
    names = (*_PASSPORTS, _SPLIT, _JOIN)
    here = Path(os.path.abspath(raw))
    for depth, p in enumerate(parts[:-1]):
        here = here / p
        # тека з паспортом глибше першого рівня — лист (див. `_walk`)
        if depth >= 1 and any((here / n).is_file() for n in names):
            return False
    return True


def _apply_dirty(data: dict[str, Any], off: int, size: int) -> None:
    """Перечитати теки з журналу `owners.dirty` (байти off..size) на місці."""
    from nyshporka import library as L

    try:
        with open(dirty_path(), "rb") as fh:
            fh.seek(off)
            chunk = fh.read(max(0, size - off)).decode("utf-8", "replace")
    except OSError:
        return
    raw = Path(L.raw_dir())
    folders: dict[str, dict[str, Any]] = data["folders"]
    aliases: dict[str, str] = data["aliases"]
    for line in dict.fromkeys(x.strip() for x in chunk.splitlines() if x.strip()):
        lex = _lexical(raw, Path(line))
        d = lex if lex is not None else Path(line)
        try:
            real = os.path.normcase(os.path.realpath(d))
        except OSError:
            continue
        if lex is None:
            # junction глибше за `data/raw/<архів>` (`anrm/f205_films/<плівка>` → T:):
            # `_lexical` його не розгортає — лексичний шлях знає попередній запис
            # індексу; без цього тека випадала з індексу до повного обходу (08.12)
            prev = str((folders.get(real) or {}).get("path") or "")
            if prev:
                lex = _lexical(raw, Path(prev))
                if lex is not None:
                    d = lex
        folders.pop(real, None)
        for k in [k for k, v in aliases.items() if v == real]:
            aliases.pop(k)
        if lex is None or not d.is_dir() or not _reachable(raw, d):
            continue
        rec = _folder_record(d)
        if rec is None:
            continue
        _resolve(rec)
        folders[real] = rec
        aliases[real] = real
        aliases[_norm(d)] = real


def _classify(data: dict[str, Any], reels: dict[str, Any]) -> Index:
    folders: dict[str, dict[str, Any]] = data["folders"]
    idx = Index(folders=folders, aliases=data["aliases"], reels=reels, sig=data.get("sig", ""))
    mirrors: dict[str, list[dict[str, Any]]] = {}
    for m in reels.get("mirrors") or []:
        with contextlib.suppress(TypeError, ValueError):
            mirrors.setdefault(f"MF:{m['mf']}", []).append(
                {"dgs": f"DGS:{m['dgs']}", "from": int(m.get("from", 1)),
                 "to": int(m.get("to", 99999)), "offset": int(m.get("offset", 0))})
    targets: set[str] = set()
    for real, rec in folders.items():
        srcs = []
        if rec.get("split_from", {}).get("real"):
            srcs.append(rec["split_from"]["real"])
        srcs += [jf["real"] for jf in rec.get("join_from") or [] if jf.get("real")]
        for s in srcs:
            idx.claimants_of.setdefault(s, []).append(real)
            targets.add(s)
    for real, rec in folders.items():
        rec["mirror"] = mirrors.get(rec.get("reel") or "", [])
        claimant = bool(rec.get("split_from") or rec.get("join_from"))
        film_marks = bool(rec.get("split_into") or rec.get("joined_parts")
                          or rec.get("joined_into") or rec.get("split_journal"))
        if claimant:
            kind = KIND_CASE
        elif film_marks or real in targets or rec["mirror"]:
            kind = KIND_FILM
        elif rec.get("reel") and _FILM_SHIFRA.search(str(rec.get("shifra") or "")):
            # Шифра-заглушка цілої плівки («ANRM 211-5-film005601999»): це читання
            # котушки, а не справа. Досилкою вона жила поруч зі справами, розкладеними
            # з іншої теки тієї самої котушки, — дубль «справа + справа» (аудит
            # 08.12: 32 теки, напр. 005601999 ↔ 211-5-23…26, 110580211). Плівкою —
            # як котушка без шифри: лише коли кадри котушки читає ще хтось.
            # 🔴 Під справою така плівка ховається лише там, де читання справи
            # тієї самої лінії не старше (`stub_film`, `_hidden_base`): заглушки
            # ДАЧвО 605 прочитано Писарем v31, а справи `fs_…` — v28.
            kind = "reel"
            rec["stub_film"] = True
        elif rec.get("reel") and rec.get("shifra") and not rec.get("spr_to"):
            kind = KIND_REELCASE
        elif rec.get("reel"):
            kind = "reel"           # котушка без шифри й без заяв — вирішиться нижче
        else:
            kind = ""
        rec["kind"] = kind
        reel = rec.get("reel") or ""
        if kind == KIND_FILM and not reel:
            reel = "DIR:" + real
        rec["reel_key"] = reel
        for r in sorted(_rec_reels(real, rec)):
            idx.by_reel.setdefault(r, []).append(real)
        rec["rank"] = _rank(real, rec)
    for real, rec in folders.items():
        if rec["kind"] != "reel":
            continue
        # Котушка без шифри — плівка, лише коли її кадри ще хтось читає (інша
        # тека того самого DGS, тека справи). Сама по собі вона лишається, як
        # була: прогін живий цілим і не стає «плівкою» в переліку.
        others = [f for r in _rec_reels(real, rec) for f in idx.by_reel.get(r, []) if f != real]
        rec["kind"] = KIND_FILM if others else ""
    for v in idx.by_reel.values():
        v.sort()
    return idx


def _rec_reels(real: str, rec: dict[str, Any]) -> set[str]:
    """Усі котушки, на які `to_reel` кладе кадри теки: своя, дзеркала, плівка зі зсувом.

    🔴 Кожен, хто перелічує котушки теки, бере їх звідси: котушка, якої перелік не
    назвав, не потрапляє ні в `by_reel`, ні в залежності кешу, і читання на ній
    лишається в пошуку двічі."""
    out = {str(rec.get("reel_key") or "")} | {str(m["dgs"]) for m in rec.get("mirror") or []}
    sh = rec.get("shift")
    if sh:
        out.add(sh["reel"])
        if sh["reel"] == rec.get("reel"):
            out.add("DIR:" + real)      # файли до зсуву: чия це плівка, не записано
    return out - {""}


def own_reels(real: str, rec: dict[str, Any]) -> set[str]:
    """Котушки самої теки, без дзеркал: одна, а в теки зі зсувом — і друга плівка."""
    return _rec_reels(real, {**rec, "mirror": []})


def _rank(real: str, rec: dict[str, Any]) -> int:
    """Пріоритет читання плівки (D4): 0 — власна тека DGS, 1 — інша тека того
    самого DGS, 2 — дзеркало чи MF. Ім'я теки тут лише впорядковує рівних, а не
    визначає котушку."""
    reel = str(rec.get("reel") or "")
    if rec.get("mirror") or reel.startswith("MF:"):
        return 2
    if reel.startswith("DGS:"):
        dgs = reel[4:]
        base = os.path.basename(real).casefold()
        return 0 if base in (dgs, f"film-{dgs}") else 1
    return 1


_INDEX: Index | None = None


def forget() -> None:
    """Скинути пам'ять процесу (після запису епохи чи в тестах)."""
    global _INDEX, _RUNS, _LIVE_MEMO
    _INDEX = None
    _RUNS = None
    _LIVE_MEMO = None


def index(*, fresh: bool = False) -> Index:
    """Індекс тек за поточною епохою: з пам'яті, з диска, з журналом змінених
    тек (`owners.dirty`) або обходом `data/raw`.

    `fresh` — обхід навіть за тієї самої епохи (аудит, `--sync`, `--drop-run`):
    паспорт могли переписати поза ядром. Незмінені за підписом файлів теки
    й тоді не перечитуються."""
    global _INDEX
    from nyshporka.utils.atomic import atomic_write_text

    s = sig()
    if not fresh and _INDEX is not None and _INDEX.sig == s:
        return _INDEX
    path = _derived() / INDEX_NAME
    raw = str(_raw_root())
    data = _read_json(path)
    ok = data.get("version") == INDEX_VERSION and str(data.get("raw") or "") == raw
    head, size = _dirty_state()
    if ok and not fresh and data.get("sig") == s:
        pass
    elif ok and not fresh and head and data.get("gen") == head and not _epoch_full() \
            and not _full_pending() \
            and 0 < int(data.get("off") or 0) <= size:
        # Лише теки з журналу: розкладка в пачці коштує мілісекунди, не обхід.
        _apply_dirty(data, int(data["off"]), size)
        data["off"], data["sig"] = size, s
        _index_save(path, data, atomic_write_text)
    else:
        if not head and not _READ_ONLY.get():
            with contextlib.suppress(OSError):
                path.parent.mkdir(parents=True, exist_ok=True)
                head = _new_generation()
            head, size = _dirty_state()
        pending = _full_pending()
        data = _build_index(data if ok else None)
        data.update({"sig": s, "raw": raw, "gen": head, "off": size})
        _index_save(path, data, atomic_write_text)
        # знімається лише та позначка, яку обхід застав: поставлену під час
        # обходу (новий токен) лишаємо до наступного
        if pending and not _READ_ONLY.get() and _full_pending() == pending:
            with contextlib.suppress(OSError):
                full_path().unlink()
    _INDEX = _classify(data, load_reels())
    _INDEX.sig = s
    with contextlib.suppress(OSError, ValueError):
        _INDEX.roots = tuple(dict.fromkeys(
            os.path.join(os.path.normcase(x), "") for x in (raw, os.path.realpath(raw))))
    return _INDEX


def _index_save(path: Path, data: dict[str, Any], writer: Any) -> None:
    if _READ_ONLY.get():
        return
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        writer(path, json.dumps(data, ensure_ascii=False) + "\n")


def verify_index() -> list[str]:
    """Звірити індекс із диском обходом (`cases build`): паспорт чи журнал теки
    могли переписати поза ядром (скрипт, рука). Незмінені за підписом файлів
    теки не перечитуються; змінені йдуть у журнал і торкають епоху — тоді кеш
    сховного перераховує лише їхні котушки. → змінені теки (справжні шляхи)."""
    path = _derived() / INDEX_NAME
    was = _read_json(path)
    old: dict[str, Any] = (was.get("folders") or {}) if was.get("version") == INDEX_VERSION else {}
    idx = index(fresh=True)
    if not old:
        return []
    new = idx.folders
    changed = sorted(r for r in set(old) | set(new)
                     if (old.get(r) or {}).get("fsig") != (new.get(r) or {}).get("fsig"))
    if changed:
        touch("cases build: паспорти змінено поза ядром",
              folders=[str((new.get(r) or old.get(r) or {}).get("path") or r) for r in changed])
    return changed


def _raw_root() -> Path:
    from nyshporka import library as L

    return Path(os.path.abspath(L.raw_dir()))


def folder_of(case_dir: str, idx: Index | None = None, *, base: str = "") -> str | None:
    """Справжня тека індексу для `case_dir` мети прогону; `None` — індекс її не знає."""
    from nyshporka import htr_store as S

    if not case_dir:
        return None
    idx = idx or index()
    base = base or str(S.case_base())
    key = _KEY_MEMO.get((base, case_dir))
    if key is None:
        p = Path(case_dir)
        key = _norm(p if p.is_absolute() else Path(base) / p)
        _KEY_MEMO[(base, case_dir)] = key
    got = idx.aliases.get(key)
    if got:
        return got
    if idx.roots and key.startswith(idx.roots):
        # Під коренем `data/raw` (чи його справжнім шляхом) кожна тека індексу
        # має псевдонім: немає його — немає й теки. `realpath` тут — 1 мс на
        # прогін (junction), ~5 с на живому за перелік.
        return None
    hit = _REAL_MEMO.get(key)
    if hit is None:
        try:
            hit = os.path.normcase(os.path.realpath(key))
        except (OSError, ValueError):
            hit = ""
        _REAL_MEMO[key] = hit
    return hit if hit in idx.folders else None


_REAL_MEMO: dict[str, str] = {}
#: (корінь справ, `case_dir` мети) → нормований шлях: 48,5 тис. прогонів на
#: живому — 3,8 с на `Path`-операції в кожній новій епосі без цієї пам'яті.
_KEY_MEMO: dict[tuple[str, str], str] = {}


# ── відображення кадрів на котушку ───────────────────────────────────────────
def to_reel(idx: Index, real: str, name: str) -> tuple[str, Any]:
    """Кадр `name` теки `real` → (котушка, номер кадру котушки).

    Тека зі зсувом (`shift`, `cases.filmno`): файли після зсуву — кадри плівки
    завдання, лічені з першого. Файли до зсуву належать котушці паспорта; коли
    паспорт називає ту саму плівку, їхня котушка невідома, і вони лишаються у
    власному просторі теки (`DIR:`) — хибної заяви на чужі кадри не буде."""
    rec = idx.folders.get(real) or {}
    reel = str(rec.get("reel") or "")
    no = frame_no(name)
    sh = rec.get("shift")
    if reel and no is not None and sh:
        if no > sh["offset"]:
            return sh["reel"], no - sh["offset"]
        if sh["reel"] == reel:
            return "DIR:" + real, stem_of(name).casefold()
    if reel and no is not None:
        for m in rec.get("mirror") or []:
            if m["from"] <= no <= m["to"]:
                return m["dgs"], no + m["offset"]
        return reel, no
    return "DIR:" + real, stem_of(name).casefold()


def _in(first: str, last: str, name: str) -> bool:
    return (not first or first <= name) and (not last or name <= last)


def _src_coord(idx: Index, src: str, name: str, depth: int = 0) -> tuple[str, Any]:
    """Кадр котушки для кадру `name` теки-джерела склейки.

    Джерело — тека справи (частина розкладки, зведена в більшу справу) — кадр
    іде крізь ЇЇ заяву до котушки плівки (транзитивно): інакше склейка частини
    без власного DGS забирала б кадри в просторі `DIR:<частина>`, а плівка,
    з якої частину розкладено, лишалась би живою поруч зі склейкою."""
    rec = idx.folders.get(src) or {}
    if rec.get("kind") in (KIND_CASE, KIND_REELCASE) and depth < _CHAIN_MAX:
        got = claim_of(idx, src, name, _depth=depth + 1)
        if got is not None:
            return got
    return to_reel(idx, src, name)


#: Найдовший ланцюг заяв (плівка → частина → склейка → …), який іде транзитивно.
_CHAIN_MAX = 6


def _closure(idx: Index, start: Iterable[str]) -> set[str]:
    """Теки, що забирають кадри зі `start` — прямо чи через проміжну справу."""
    out: set[str] = set()
    todo = list(start)
    seen = set(todo)
    while todo:
        f = todo.pop()
        for c in idx.claimants_of.get(f, []):
            if c not in out:
                out.add(c)
            if c not in seen:
                seen.add(c)
                todo.append(c)
    return out


def is_joined_case(idx: Index, real: str | None) -> bool:
    """Тека справи, з якої кадри забрала інша справа (частина розкладки,
    зведена склейкою, цілою чи шматком). Її читання живі там, де склейка кадру
    не несе (рецензія 07.12, B2); справою вона лишається — ключ і решта сторінок."""
    return bool(_takers(idx, real))


def _takers(idx: Index, real: str | None) -> set[str]:
    """Теки справ, що забрали кадри теки справи `real`: прямо (`join_from` на неї,
    транзитивно) або склейка під ключем її `joined_into`, яка взяла ті самі кадри
    з плівки напряму (на живому — `anrm_3/op1-spr-295` → `op1-spr-295-joined`)."""
    if not real:
        return set()
    rec = idx.folders.get(real) or {}
    if rec.get("kind") not in (KIND_CASE, KIND_REELCASE):
        return set()
    out = _closure(idx, [real])
    into = str(rec.get("joined_into") or "")
    if into:
        dests = [d for d in _join_dests(idx).get(_canon_key(into), []) if d != real]
        out |= set(dests) | _closure(idx, dests)
    out.discard(real)
    return out


def _canon_key(value: str) -> str:
    from nyshporka import htr_store as S

    try:
        return S._canon_case_key(value) or value
    except Exception:
        return value


def _join_dests(idx: Index) -> dict[str, list[str]]:
    if idx.join_dests is None:
        got: dict[str, list[str]] = {}
        for real, rec in idx.folders.items():
            if rec.get("join_from") and rec.get("shifra"):
                got.setdefault(_canon_key(str(rec["shifra"])), []).append(real)
        idx.join_dests = got
    return idx.join_dests


def _piece_name(tail: str, jf: dict[str, Any]) -> str:
    """Ім'я файла в теці плівки за хвостом імені кадру склейки.

    Частина зі зсувом (`offset`) носить у справі номер кадру плівки, а не файла
    (`join._plan`): `…_0001.jpg` → `0156.jpg`."""
    off = jf.get("offset")
    stem, ext = os.path.splitext(tail)
    if not off or not stem.isdigit():
        return tail
    return f"{int(stem) + off:0{len(stem_of(jf['first']))}d}{ext}"


def claim_of(idx: Index, real: str, name: str, *, _depth: int = 0) -> tuple[str, Any] | None:
    """Кадр котушки, який забирає кадр `name` теки справи `real`; `None` — не заява."""
    rec = idx.folders.get(real) or {}
    kind = rec.get("kind")
    if kind == KIND_CASE:
        sf = rec.get("split_from")
        if sf and sf.get("real") in idx.folders and _in(sf["first"], sf["last"], name):
            return to_reel(idx, sf["real"], name)
        for jf in rec.get("join_from") or []:
            label = re.escape(jf.get("film") or "")
            m = re.match(rf"^(?:\d+_)?{label}_(.+)$", name) if label else None
            if not m:
                continue
            src = _piece_name(m.group(1), jf)
            if jf.get("real") in idx.folders and _in(jf["first"], jf["last"], src):
                return _src_coord(idx, jf["real"], src, _depth)
        if rec.get("reel") and not sf and not rec.get("join_from"):
            return to_reel(idx, real, name)
        if sf and sf.get("real") not in idx.folders and rec.get("reel"):
            return to_reel(idx, real, name)
        return None
    if kind == KIND_REELCASE:
        return to_reel(idx, real, name)
    return None


# ── прогони ──────────────────────────────────────────────────────────────────
@dataclass
class RunInfo:
    name: str
    folder: str | None
    families: frozenset[str]
    superseded: bool
    updated: str
    key: str
    shared: bool
    #: лінія й версія голосу (`voice_of`)
    voice: tuple[str, int | None] = ("?", None)


@dataclass
class Runs:
    """Прогони простору, розкладені по теках індексу (без читання мет)."""

    by_name: dict[str, RunInfo]
    by_folder: dict[str, list[str]]
    by_key: dict[str, list[str]]
    marker: Any
    #: прогін → котушки записів `align`, де він читач (R) чи частина під ключем (P)
    align_roles: dict[str, set[str]] | None = None
    #: теки справ, що мають на котушці іншу теку тієї самої справи (`_contested`)
    contested: set[str] | None = None


_RUNS: Runs | None = None


def _runs_from_rows(rows: list[dict[str, Any]], idx: Index, marker: Any) -> Runs:
    from nyshporka import htr_store as S

    bound = S._bound_runs()
    base = str(S.case_base())
    out = Runs(by_name={}, by_folder={}, by_key={}, marker=marker)
    for r in rows:
        name = str(r.get("name") or "")
        if not name:
            continue
        folder = folder_of(str(r.get("case_dir") or ""), idx, base=base)
        if name in bound:
            key = S._canon_case_key(bound[name] or "")
        else:
            key = str(r.get("case_canon") or "") or str(r.get("case_key") or "").strip()
        info = RunInfo(name=name, folder=folder, families=families_of(str(r.get("model") or "")),
                       superseded=bool(r.get("superseded")), updated=str(r.get("updated") or ""),
                       key=key, shared=bool(r.get("shared")),
                       voice=voice_of(str(r.get("model") or "")))
        out.by_name[name] = info
        if folder:
            out.by_folder.setdefault(folder, []).append(name)
        if key:
            out.by_key.setdefault(key, []).append(name)
    return out


def runs(idx: Index | None = None) -> Runs:
    """Прогони простору за сирим переліком (`htr_store.raw_rows`)."""
    global _RUNS
    from nyshporka import htr_store as S

    idx = idx or index()
    # Маркер — штамп обходу кореня прогонів (без епохи) і епоха індексу, а не
    # `id(rows)`: адресу звільненого списку CPython видає повторно.
    marker = (S.raw_stamp(*S._scan()), idx.sig, id(idx), _ovr_sig())
    if _RUNS is not None and _RUNS.marker == marker:
        return _RUNS
    _RUNS = _runs_from_rows(S.raw_rows(), idx, marker)
    return _RUNS


# ── сховане ──────────────────────────────────────────────────────────────────
def _meta_stamp(run: str) -> str:
    from nyshporka import htr_store as S

    d = S._case_dir(run)
    if d is None:
        return "-"
    return _file_sig(d / "_htr_meta.json")


def _pages(run: str) -> list[str]:
    from nyshporka import htr_store as S

    meta = S.load_meta(run) or {}
    pages = meta.get("pages")
    return [str(k) for k in pages] if isinstance(pages, dict) else []


def _text_pages(run: str) -> list[str]:
    """Сторінки прогону, що мають непорожній `.txt`, — один перелік теки прогону.

    🔴 Лише такі сторінки справи заявляють кадр (рецензія 2, N3): прогін справи,
    що впав на сторінці, лишає її в меті без тексту, і вона ховала б непорожню
    сторінку плівки."""
    from nyshporka import htr_store as S

    d = S._case_dir(run)
    if d is None:
        return []
    full: set[str] = set()
    try:
        with os.scandir(d) as it:
            for e in it:
                if e.name.endswith(".txt") and e.is_file() and e.stat().st_size > 0:
                    full.add(e.name[:-4])
    except OSError:
        return []
    return [p for p in _pages(run) if stem_of(p) in full]


@dataclass
class _Reel:
    """Розрахунок однієї котушки: хто читає кожен кадр."""

    cover: dict[Any, set[str]] = field(default_factory=dict)        # кадр → родини справ
    #: кадр → [(прогін справи, основа сторінки)]
    case_runs: dict[Any, list[tuple[str, str]]] = field(default_factory=dict)
    #: (кадр, родина) → теки справ, що його несуть
    cover_by: dict[tuple[Any, str], set[str]] = field(default_factory=dict)
    film: dict[tuple[Any, str], tuple[Any, ...]] = field(default_factory=dict)  # (кадр,родина)→кращий
    deps: dict[str, str] = field(default_factory=dict)
    film_runs: list[str] = field(default_factory=list)
    #: декларації покриття: (від, до, родина → голоси читача, прогони читача, prefer)
    decl: list[tuple[int, int, dict[str, list[tuple[str, int | None]]], list[str], str]] = \
        field(default_factory=list)
    #: крок Б: (кадр, лінія) → (читач, його сторінка, частина, її сторінка, рішення)
    align: dict[tuple[Any, str], tuple[str, str, str, str, str]] = field(default_factory=dict)
    #: крок Б: сховані сторінки (прогін, основа) — читача чи частини
    align_hide: set[tuple[str, str]] = field(default_factory=set)
    #: крок Б: (кадр, лінія) → чому живуть обидва (`AL_BOTH`)
    align_why: dict[tuple[Any, str], str] = field(default_factory=dict)
    #: крок Б: (кадр, родина) проміжку запису поза таблицею, де є сторінка частини,
    #: а читач має родину (декларацією він читає й цей кадр) → чи сховано частину
    align_off: dict[tuple[Any, str], bool] = field(default_factory=dict)
    #: дві справи на тих самих кадрах: сховані сторінки (прогін, основа) того, хто
    #: поступився (`_case_contest`)
    case_hide: set[tuple[str, str]] = field(default_factory=set)


def _updated_ts(info: RunInfo) -> str:
    return info.updated or ""


def _compute_reel(reel: str, idx: Index, rs: Runs) -> _Reel:
    STATS["compute_reel"] += 1
    out = _Reel()
    folders = _reel_folders(idx, reel)
    claimants = _reel_claimants(idx, reel)
    # справи, що забирають кадри котушки
    for c in sorted(claimants):
        for run in rs.by_folder.get(c, []):
            info = rs.by_name[run]
            if info.superseded:
                continue
            out.deps[run] = _meta_stamp(run)
            for page in _text_pages(run):
                rf = claim_of(idx, c, page)
                if rf is None or rf[0] != reel:
                    continue
                out.cover.setdefault(rf[1], set()).update(info.families)
                out.case_runs.setdefault(rf[1], []).append((run, stem_of(page)))
                for v in info.families:
                    out.cover_by.setdefault((rf[1], v), set()).add(c)
    out.case_hide = _case_contest(out, idx, rs, claimants)
    # покриття рівня справи — лише декларацією (D2)
    if reel.startswith("DGS:"):
        for c in idx.reels.get("coverage") or []:
            if f"DGS:{c.get('dgs')}" != reel:
                continue
            if not _iak_deklaratsiia(c):
                # Крок Б: запис із таблицею без `prefer` плівку не ховає — текст
                # плівки йде під ключ справи частиною розкладки, а читача й частину
                # розводить `_align_reel` посторінково. Частини ще немає — живуть
                # обидва. З `prefer: reader` — як стара декларація (плівку ховає
                # читач у своїх родинах), частину розводить `_align_reel`.
                continue
            key = str(c.get("key") or "")
            voices: dict[str, list[tuple[str, int | None]]] = {}
            names: list[str] = []
            for run in rs.by_key.get(key, []):
                info = rs.by_name[run]
                # 🔴 Тека на цій самій котушці (частина розкладки під тим самим
                # ключем) — не читач декларації: її кадри — справжня заява вище,
                # а своєю родиною вона ховала б плівку в чужому проміжку (P3).
                if info.superseded or info.folder in claimants or info.folder in folders:
                    continue
                for v in info.families:
                    voices.setdefault(v, []).append(info.voice)
                names.append(run)
                out.deps[run] = _meta_stamp(run)
            if voices:
                out.decl.append((int(c["from"]), int(c["to"]), voices, names,
                                 str(c.get("prefer") or "")))
        _align_reel(reel, out, idx, rs)
    # читання плівки: хто кращий для (кадр, родина)
    for f in folders:
        rec = idx.folders[f]
        if rec.get("kind") != KIND_FILM:
            continue
        cards = set(rec.get("cards") or [])
        for run in rs.by_folder.get(f, []):
            info = rs.by_name[run]
            out.deps[run] = _meta_stamp(run)
            out.film_runs.append(run)
            if info.superseded:
                continue
            rank = (rec.get("rank", 1), _neg(_updated_ts(info)), run)
            for page in _pages(run):
                if page in cards:
                    continue
                rf = to_reel(idx, f, page)
                if rf[0] != reel:
                    continue
                for v in info.families:
                    cur = out.film.get((rf[1], v))
                    if cur is None or rank < cur:
                        out.film[(rf[1], v)] = rank
    return out


def _iak_deklaratsiia(c: dict[str, Any]) -> bool:
    """Чи запис `coverage` ховає плівку прогонами ключа (`_compute_reel`): без
    таблиці — завжди, з таблицею `align` — лише з `prefer: reader`.

    🔴 Одна умова на обчислення й на звірку кешу (`_deps_only`). Доти звірка
    пропускала кожен запис із таблицею, а обчислення з `prefer: reader` — ні:
    прогони ключа лягали в залежності запису, яких звірка не чекала, і 80
    записів були «застарілі» завжди — 14 с марного перерахунку на кожну зміну
    простору (замір 22.12.2026)."""
    return not c.get("align") or str(c.get("prefer") or "") == "reader"


def _contest_rank(run: str, idx: Index, rs: Runs) -> tuple[Any, ...]:
    """Порядок «хто лишається» серед читань однієї лінії з різних тек справ:
    новіша версія; за рівних — тека із заявою (`split_from`/`join_from`) над
    досилкою котушки; далі повніше читання (сторінок прогону); далі ім'я."""
    info = rs.by_name[run]
    kind = (idx.folders.get(info.folder or "") or {}).get("kind")
    return (info.voice[1] or -1, 1 if kind == KIND_CASE else 0, len(_pages(run)), run)


def _case_contest(r: _Reel, idx: Index, rs: Runs, claimants: set[str]) -> set[tuple[str, str]]:
    """Дві й більше тек ОДНІЄЇ справи (той самий ключ) читають той самий кадр
    котушки тією самою лінією моделі (аудит 08.12: вирізки обходу Фузовки
    `sektor_fuz1831` поруч зі справами, розкладеними з плівки; двійники
    `…-joined`; дві теки справи ЦДІАК): у пошуку лишається одне читання
    (`_contest_rank`), решта ховаються.

    Різні ключі на одному кадрі — спір, ЧИЯ це сторінка: тут не вирішується,
    аудит лишає його парою «справа + справа» для виправлення даних.

    🔴 Не ховається: сторінка, про яку щось знає сховище сторінок її справи
    (`_protected`); сторінка, якої переможець не покриває не біднішою
    (`NOT_POORER`); читання з нерозібраною версією; частина, з якої кадри
    забрала склейка (її розводить правило склейки). Різні лінії однієї родини
    (Писар x18 і cyr — голоси за рішенням 18.11) не змагаються."""
    hide: set[tuple[str, str]] = set()
    # Захист — наперед, на всі ключі спірних тек котушки: залежності кешу мусять
    # збігатися з `_contest_dep_names` (інакше запис кешу щоразу невалідний).
    prot_of: dict[str, set[str]] = {}
    for k in _contest_keys(idx, rs, claimants):
        names, pdeps = _protected(k)
        prot_of[k] = names
        r.deps.update(pdeps)
    joined: dict[str, bool] = {}
    for _f, crs in r.case_runs.items():
        if len({rs.by_name[n].folder for n, _st in crs}) < 2:
            continue
        by_line: dict[str, list[tuple[str, str]]] = {}
        for n, st in crs:
            info = rs.by_name[n]
            fol = info.folder or ""
            if fol not in joined:
                joined[fol] = is_joined_case(idx, fol)
            if joined[fol] or not info.key:
                continue
            if isinstance(_f, int) and not _in_name_span(fol, _f):
                # Кадр, якого назва теки не обіцяє (`…_0020-0026` зі сторінками
                # 0001–0003): номер сторінки — не номер кадру котушки, заява
                # непевна — у змаганні не бере участі (рецензія 08.12, п. 6).
                continue
            by_line.setdefault(f"{info.voice[0]}|{info.key}", []).append((n, st))
        for ents in by_line.values():
            if len({rs.by_name[n].folder for n, _st in ents}) < 2:
                continue
            if any(rs.by_name[n].voice[1] is None for n, _st in ents):
                continue
            win, wst = max(ents, key=lambda e: _contest_rank(e[0], idx, rs))
            wfol = rs.by_name[win].folder
            tw = _tokens(win, wst)
            for n, st in ents:
                info = rs.by_name[n]
                if info.folder == wfol:
                    continue
                if st.casefold() in prot_of.get(info.key, set()):
                    continue
                if not not_poorer(tw, _tokens(n, st)):
                    continue
                hide.add((n, st))
    return hide


_NAME_SPAN = re.compile(r"_(\d{3,5})-(\d{3,5})$")


def _in_name_span(folder: str, frame: int) -> bool:
    """Чи кадр котушки лежить у проміжку кадрів з назви теки (`<плівка>_<a>-<b>`).
    Теки без такого проміжку в назві — так."""
    m = _NAME_SPAN.search(Path(folder).name)
    if not m:
        return True
    a, b = int(m.group(1)), int(m.group(2))
    return a <= frame <= b if a <= b else True


def _contest_keys(idx: Index, rs: Runs, claimants: set[str]) -> list[str]:
    """Ключі справ спірних тек серед заявників котушки (`_contested`)."""
    cont = _contested(idx, rs)
    return sorted({rs.by_name[n].key for c in claimants & cont for n in rs.by_folder.get(c, [])
                   if not rs.by_name[n].superseded and rs.by_name[n].key})


def _protected_dep_names(key: str) -> list[str]:
    """Імена залежностей `_protected(key)` без читання файлів (для `_deps_only`)."""
    pf = _pagestore_file(key)
    return [f"file:{pf}" if pf is not None else "file:-", f"{_CANON_DEP}{key}"]


def _contested(idx: Index, rs: Runs) -> set[str]:
    """Теки справ, що мають на котушці іншу теку з тим самим ключем справи
    (не частину, з якої кадри забрала склейка): лише їхні прогони можуть
    поступитися в `_case_contest`. Сестри однієї розкладки (різні ключі) сюди
    не йдуть — інакше кожна частина кожної плівки ставала б прогоном, чиє
    сховане рахується й кешується."""
    if rs.contested is None:
        got: set[str] = set()
        for reel in list(idx.by_reel):
            cl = _reel_claimants(idx, reel)
            if len(cl) < 2:
                continue
            by_key: dict[str, set[str]] = {}
            for c in cl:
                if is_joined_case(idx, c):
                    continue
                for n in rs.by_folder.get(c, []):
                    info = rs.by_name[n]
                    if info.key and not info.superseded:
                        by_key.setdefault(info.key, set()).add(c)
            for fols in by_key.values():
                if len(fols) >= 2:
                    got |= fols
        rs.contested = got
    return rs.contested


def _reel_folders(idx: Index, reel: str) -> list[str]:
    got = idx.by_reel.get(reel)
    if got:
        return got
    if reel.startswith("DIR:") and reel[4:] in idx.folders:
        return [reel[4:]]
    return []


def _reel_claimants(idx: Index, reel: str) -> set[str]:
    """Теки справ, що можуть забрати кадри котушки: справи на ній самій і всі,
    хто забирає з її тек — прямо чи через проміжну справу (склейка частини)."""
    folders = _reel_folders(idx, reel)
    out = {f for f in folders
           if (idx.folders.get(f) or {}).get("kind") in (KIND_CASE, KIND_REELCASE)}
    return out | _closure(idx, list(folders) + sorted(out))


def _run_reels(idx: Index, real: str) -> set[str]:
    """Котушки, від яких залежить живість прогонів теки (без читання мет):
    своя й дзеркала; для справи — ще котушки джерел її заяв (транзитивно)."""
    out: set[str] = set()
    todo, seen = [real], {real}
    while todo:
        f = todo.pop()
        rec = idx.folders.get(f) or {}
        out |= _rec_reels(f, rec)
        if rec.get("kind") in (KIND_CASE, KIND_REELCASE):
            if rec.get("reel"):
                out.add(str(rec["reel"]))
            srcs = [(rec.get("split_from") or {}).get("real")]
            srcs += [jf.get("real") for jf in rec.get("join_from") or []]
            for s in srcs:
                if s and s in idx.folders and s not in seen:
                    seen.add(s)
                    todo.append(s)
            if not rec.get("reel"):
                out.add("DIR:" + f)
    return out - {""}


def _neg(s: str) -> tuple[int, ...]:
    """Новіше — менше: для сортування «новіше першим» рядком дати ISO."""
    return tuple(-ord(ch) for ch in s)


def _decl_hides(r: _Reel, no: Any, fam: str, voice: tuple[str, int | None]) -> bool:
    """Чи декларація покриття ховає сторінку плівки (кадр, родина) з голосом `voice`.

    Крок А (рецензія 2): ховає, лише коли читач має голос тієї самої лінії й не
    старшої версії, або коли запис несе `prefer: "reader"`. `prefer: "film"`,
    різні лінії, нерозібрана версія — живуть обидва читання: старіше читання
    справи не закріплюється над новішим читанням плівки."""
    if not isinstance(no, int):
        return False
    for a, b, voices, _names, prefer in r.decl:
        if not a <= no <= b or fam not in voices or prefer == "film":
            continue
        if prefer == "reader" or any(not_older(rv, voice) for rv in voices[fam]):
            return True
    return False


# ── крок Б: кадр плівки ↔ сторінка читача (`align`) ──────────────────────────
#: Сторінка частини (текст плівки під ключем справи) «не бідніша» за сторінку
#: читача тієї самої лінії, коли має слів (≥ 2 літер) щонайменше `NOT_POORER`
#: від читача. Замір 08.12.2026 (рецензія): 35 пар таблиць `align`, 24 427 пар
#: сторінок «кадр × лінія» з непорожнім читачем. Частка слів плівки до читача:
#: Писар v31/v28 (6 570) медіана 0,963, 1-й перцентиль 0,871 (новіший Писар
#: пише менше дрібних слів — зсув стилю, не втрата); Дяк v16/v10 (6 570)
#: медіана 1,00, p1 0,939; Дяк v10/v6 (1 051) p1 0,917; Логофет v11/v10 (4 818)
#: p1 0,959. Нижче 0,85 — 374 пари (1,5 %), з них 247 — одна пара 005681794 ↔
#: CDIAK 127/1012/1351 (рівні версії, p1 0,14: таблиця зсунута — розворот проти
#: сторінки, у спірних), решта 127 (0,5 %) — у плівки бракує рядків.
NOT_POORER = 0.85
_TOK2 = re.compile(r"[^\W\d_]{2,}")

#: рішення кроку Б на кадрі таблиці (для аудиту)
AL_READER = "chytach_skhovano"      # читача сховано: частина новіша й не бідніша
AL_PART = "chastyna_skhovano"       # частину сховано: читач лишається й не бідніший
AL_BOTH = "oba_zhyvi"               # живуть обидва: жодна не доведена (рівні, захищені, бідніші)
AL_UNPARSED = "versiia_nevidoma"    # версію не розібрано — порядку немає
AL_OFF = "poza_skhovano"            # поза таблицею: частину сховано (`prefer: reader`)
#: чому живуть обидва на кадрі таблиці
WHY_NO_PREFER = "bez_prefer"        # запис без `prefer: reader` (була жива частина)
WHY_PROTECTED = "skhovyshche"       # сторінка частини має запис сховища сторінок


@dataclass
class AlignRec:
    """Запис `coverage` з таблицею `align`: кадр котушки → основа сторінки читача."""

    reel: str
    key: str
    reader: str
    lo: int
    hi: int
    table: dict[int, str]
    #: `prefer: "reader"` — недоведена частина поступається читачеві
    prefer: bool = False


def _align_recs(idx: Index) -> list[AlignRec]:
    """Записи `align` декларацій, розібрані й звірені 1:1 захисно (рука могла
    поправити `reels.json` повз `declare`): сторінка читача, на яку лягли два
    кадри, і кадр котушки, якого торкаються два записи, з таблиць знято."""
    if idx.align_recs is not None:
        return idx.align_recs
    out: list[AlignRec] = []
    for c in idx.reels.get("coverage") or []:
        al = c.get("align")
        reader = str(c.get("reader") or "").strip()
        if not isinstance(al, dict) or not reader:
            continue
        try:
            lo, hi = int(c["from"]), int(c["to"])
            table = {int(k): str(v).strip() for k, v in al.items()}
        except (KeyError, TypeError, ValueError):
            continue
        out.append(AlignRec(reel=f"DGS:{c.get('dgs')}", key=str(c.get("key") or ""),
                            reader=reader, lo=lo, hi=hi,
                            table={f: s for f, s in table.items() if s and lo <= f <= hi},
                            prefer=str(c.get("prefer") or "") == "reader"))
    pages: dict[tuple[str, str, str], int] = {}
    frames_: dict[tuple[str, int], int] = {}
    for r in out:
        for f, s in r.table.items():
            pages[(r.key, r.reader, s)] = pages.get((r.key, r.reader, s), 0) + 1
            frames_[(r.reel, f)] = frames_.get((r.reel, f), 0) + 1
    for r in out:
        r.table = {f: s for f, s in r.table.items()
                   if pages[(r.key, r.reader, s)] == 1 and frames_[(r.reel, f)] == 1}
    idx.align_recs = out
    return out


def _in_group(name: str, reader: str) -> bool:
    """Прогін належить читачеві: основний прогін або його голос (`<основа>-diak_v10`)."""
    return name == reader or name.startswith(reader + "-")


def _align_runs(rec: AlignRec, idx: Index, rs: Runs) -> tuple[list[str], list[str]]:
    """(прогони читача R, прогони справ під тим самим ключем на цій котушці P).

    P — читання справи, що заявляє кадри котушки (частина розкладки чи склейка
    з ключем запису): лише тоді текст плівки лежить під ключем справи. Читач —
    прогони названого читача під ключем, не на цій котушці (теки котушки й
    заявники — не читачі)."""
    fol = set(_reel_folders(idx, rec.reel))
    claim = _reel_claimants(idx, rec.reel)
    readers: list[str] = []
    parts: list[str] = []
    for n in rs.by_key.get(rec.key, []):
        info = rs.by_name[n]
        if info.superseded:
            continue
        if info.folder and info.folder in claim:
            if (idx.folders.get(info.folder) or {}).get("kind") == KIND_CASE:
                parts.append(n)
        elif info.folder in fol:
            continue
        elif _in_group(n, rec.reader):
            readers.append(n)
    return sorted(readers), sorted(parts)


def _align_roles(idx: Index, rs: Runs) -> dict[str, set[str]]:
    """Прогін → котушки записів `align`, на яких він читач чи частина під ключем."""
    if rs.align_roles is None:
        roles: dict[str, set[str]] = {}
        for rec in _align_recs(idx):
            if not rec.table:
                continue
            readers, parts = _align_runs(rec, idx, rs)
            if not readers:
                continue
            for n in readers + parts:
                roles.setdefault(n, set()).add(rec.reel)
        rs.align_roles = roles
    return rs.align_roles


def _pagestore_file(key: str) -> Path | None:
    """Файл сховища сторінок справи (`data/pages/<REPO>/<stem>.json`) без бібліотеки."""
    from nyshporka.core import casekey
    from nyshporka.pagestore import store as PS

    ck = casekey.parse(key)
    if ck is None:
        return None
    try:
        return PS.pages_root() / ck.repo / f"{casekey.stem(ck)}.json"
    except Exception:
        return None


#: Кропи канону з походженням: (файл маніфесту, підпис) → ключ справи → основи
_CANON_MEMO: tuple[str, str, dict[str, set[str]]] | None = None
#: Залежність запису кешу від кропів канону ОДНІЄЇ справи: `canon:<ключ>`.
_CANON_DEP = "canon:"


def _canon_pages() -> dict[str, set[str]]:
    """Сторінки, з яких вирізано кроп канону з походженням (`evidence add --from`,
    картка на нього посилається): ключ справи → основи сторінок."""
    global _CANON_MEMO
    try:
        from nyshporka.canon import evidence as E
        from nyshporka.core import workspace as W

        man = W.workspace().citations / "MANIFEST_citations.json"
    except Exception:
        return {}
    sig = _file_sig(man)
    if _CANON_MEMO is not None and _CANON_MEMO[0] == str(man) and _CANON_MEMO[1] == sig:
        return _CANON_MEMO[2]
    got: dict[str, set[str]] = {}
    try:
        for (case, page, _line) in E.origins(man):
            got.setdefault(_canon_key(case), set()).add(page)
    except Exception:
        got = {}
    _CANON_MEMO = (str(man), sig, got)
    return got


def _canon_stamp_of(key: str) -> str:
    """Відбиток кропів канону цієї справи; «-» — жодного.

    🔴 Саме справи, а не файла маніфесту. Він один на весь простір і міняється з
    кожним доказом, доданим у канон, — а залежав від його часу 1351 запис із
    3953: один кроп будь-якої справи перераховував третину обліку, хвилини
    роботи (замір 22.12.2026)."""
    pages = _canon_pages().get(_canon_key(key))
    if not pages:
        return "-"
    return hashlib.blake2b("\n".join(sorted(pages)).encode("utf-8"), digest_size=6).hexdigest()


def _protected(key: str) -> tuple[set[str], dict[str, str]]:
    """Основи сторінок, про які сховище сторінок справи щось знає (сторінка,
    запис, читання рядка — сюди ж лягають вердикти гортача) або з яких вирізано
    кроп канону (`evidence add --from`), і залежності кешу.

    🔴 Сторінка з таким записом не ховається НІКОЛИ, з будь-якого боку: робота
    лишається на своїх координатах. Імена порівнюються основою без регістру —
    у пулі й у частині вони можуть збігтися (`0181.jpg`): тоді живуть обидві."""
    cited = set(_canon_pages().get(_canon_key(key), set()))
    canon = {f"{_CANON_DEP}{key}": _canon_stamp_of(key)}
    p = _pagestore_file(key)
    if p is None:
        return cited, {"file:-": "-", **canon}
    raw = _read_json(p)
    names: set[str] = set()
    for k in (raw.get("pages") or {}):
        names.add(stem_of(str(k)).casefold())
    for r in raw.get("records") or []:
        if isinstance(r, dict):
            names |= {stem_of(str(x)).casefold() for x in r.get("scans") or []}
    for n in raw.get("notes") or []:
        if isinstance(n, dict) and n.get("page"):
            names.add(stem_of(str(n["page"])).casefold())
    return names | cited, {f"file:{p}": _file_sig(p), **canon}


def _tokens(run: str, stem: str) -> int:
    from nyshporka import htr_store as S

    d = S._case_dir(run)
    if d is None:
        return 0
    try:
        return len(_TOK2.findall((d / f"{stem}.txt").read_text(encoding="utf-8")))
    except OSError:
        return 0


def not_poorer(a: int, b: int) -> bool:
    """Сторінка з `a` словами не бідніша за сторінку з `b` (`NOT_POORER`)."""
    return a >= NOT_POORER * b


def _align_reel(reel: str, out: _Reel, idx: Index, rs: Runs) -> None:
    """Рішення кроку Б на кадрах записів `align` цієї котушки (після заяв справ).

    Кадр таблиці *f* (1:1), лінія моделі *L*: сторінку читача ховає сторінка
    частини P під ключем справи, коли версія P новіша, P не бідніша
    (`NOT_POORER`) і про сторінку читача сховище сторінок нічого не знає
    (`AL_READER`). Інакше:
    - запис із `prefer: "reader"` (до кроку Б плівку тут ховав читач): ховається
      сторінка P (`AL_PART`), крім сторінки з власним записом сховища (ім'я,
      якого немає в читача) — тоді обидві;
    - запис без `prefer` (під ключем уже жила частина): живуть обидві (`AL_BOTH`).
    Нерозібрана версія — обидві (`AL_UNPARSED`); інші лінії не чіпаються.

    Кадри проміжку запису ПОЗА таблицею, де лежить сторінка частини: читач
    декларацією читає й їх (його сторінку кадру не зіставлено). З `prefer:
    "reader"` сторінка частини ховається в родинах, які має читач (як стара
    декларація ховала плівку), крім сторінки з записом сховища; без `prefer`
    — жива. Ці кадри аудит лічить окремо (`align_off`)."""
    for rec in _align_recs(idx):
        if rec.reel != reel or not rec.table:
            continue
        readers, parts = _align_runs(rec, idx, rs)
        if not readers:
            continue
        prot, pdeps = _protected(rec.key)
        out.deps.update(pdeps)
        for n in readers + parts:
            out.deps[n] = _meta_stamp(n)
        pset = set(parts)
        rpages = {n: {stem_of(p) for p in _pages(n)} for n in readers}
        # Запис сховища — за іменем сторінки під ключем справи. Читач і частина
        # під тим самим ключем часто мають ті самі імена («0434»): такий запис
        # не розрізняє сторінок і належить читачеві (він жив тут до частини).
        # Частину він не захищає (рецензія кроку Б, п. 2: 005783105 ↔ 134/2/745).
        rst = {x.casefold() for n in readers for x in rpages[n]}

        def part_prot(st: str, prot: frozenset[str] | set[str] = prot,
                      rst: set[str] = rst) -> bool:
            return st.casefold() in prot and st.casefold() not in rst
        for f, s in sorted(rec.table.items()):
            cands = [(p, st) for p, st in out.case_runs.get(f, []) if p in pset]
            for r in readers:
                if s not in rpages[r]:
                    continue
                line, vr = rs.by_name[r].voice
                same = [(p, st) for p, st in cands if rs.by_name[p].voice[0] == line]
                if not same:
                    continue
                p, pst = max(same, key=lambda x: (rs.by_name[x[0]].voice[1] or -1, x[0]))
                vp = rs.by_name[p].voice[1]
                if vr is None or vp is None:
                    out.align[(f, line)] = (r, s, p, pst, AL_UNPARSED)
                    continue
                tp, tr = _tokens(p, pst), _tokens(r, s)
                if vp > vr and s.casefold() not in prot and not_poorer(tp, tr):
                    verdict = AL_READER
                    out.align_hide.add((r, s))
                elif rec.prefer and not part_prot(pst):
                    verdict = AL_PART
                    out.align_hide.add((p, pst))
                else:
                    verdict = AL_BOTH
                    out.align_why[(f, line)] = WHY_PROTECTED if rec.prefer else WHY_NO_PREFER
                out.align[(f, line)] = (r, s, p, pst, verdict)
        rfam: set[str] = set()
        for r in readers:
            rfam |= rs.by_name[r].families
        for f, crs in out.case_runs.items():
            if f in rec.table or not (isinstance(f, int) and rec.lo <= f <= rec.hi):
                continue
            for p, pst in crs:
                if p not in pset:
                    continue
                fams = rs.by_name[p].families & rfam
                if not fams:
                    continue
                hide = rec.prefer and not part_prot(pst)
                if hide:
                    out.align_hide.add((p, pst))
                for v in fams:
                    out.align_off[(f, v)] = out.align_off.get((f, v), True) and hide


def _stub_key(info: RunInfo, rec: dict[str, Any]) -> str:
    """Ключ заглушки для захисту: ключ прогону, а без нього — з шифри теки
    (голос без `case_key` у меті — та сама тека, той самий захист)."""
    return info.key or (_canon_key(str(rec.get("shifra") or "")) if rec.get("shifra") else "")


def _cover_not_older(r: _Reel, no: Any, info: RunInfo, rs: Runs) -> set[str]:
    """Родини кадру, які несе читання справи не старше за голос плівки `info`
    (та сама лінія, версія ≥) — для плівки-заглушки (`stub_film`)."""
    out: set[str] = set()
    for c, _st in r.case_runs.get(no, []):
        ci = rs.by_name[c]
        if not_older(ci.voice, info.voice):
            out |= ci.families
    return out


def _hidden_of(run: str, idx: Index, rs: Runs, cache: dict[str, _Reel]
               ) -> tuple[frozenset[str], dict[str, str]] | None:
    """(сховані основи сторінок, залежності) прогону плівки чи зведеної справи;
    `None` — прогін, чиї сторінки живі завжди."""
    got = _hidden_full(run, idx, rs, cache)
    return None if got is None else (got[0], got[1])


def _hidden_full(run: str, idx: Index, rs: Runs, cache: dict[str, _Reel]
                 ) -> tuple[frozenset[str], dict[str, str], set[str]] | None:
    """`_hidden_of` + котушки, на яких відповідь порахована (для відбитка кешу).

    Крок Б: читач і частина записів `align` (`_align_roles`) — теж прогони, чиї
    сторінки ховаються; читач без теки (прийнятий із пулу) — лише так."""
    base = _hidden_base(run, idx, rs, cache)
    roles = _align_roles(idx, rs).get(run)
    if not roles:
        return base
    hidden: set[str] = set(base[0]) if base else set()
    deps: dict[str, str] = dict(base[1]) if base else {run: _meta_stamp(run)}
    used: set[str] = set(base[2]) if base else set()
    for reel in sorted(roles):
        r = cache.get(reel)
        if r is None:
            r = cache[reel] = _compute_reel(reel, idx, rs)
        deps.update(r.deps)
        used.add(reel)
        hidden |= {st for n, st in r.align_hide if n == run}
    return frozenset(hidden), deps, used


def _is_contested(info: RunInfo, idx: Index, rs: Runs) -> bool:
    """Чи прогін — справи, що змагається за кадри з іншою текою того самого ключа."""
    folder = info.folder or ""
    return ((idx.folders.get(folder) or {}).get("kind") in (KIND_CASE, KIND_REELCASE)
            and not is_joined_case(idx, folder)
            and not info.superseded and folder in _contested(idx, rs))


def _za_zaiavamy(info: RunInfo, idx: Index, rs: Runs) -> bool:
    """Чи сховане прогону рахується за заявами (`_hidden_base`): плівка, зведена
    справа або справа, що змагається за кадри."""
    folder = info.folder or ""
    return bool(folder) and ((idx.folders.get(folder) or {}).get("kind") == KIND_FILM
                             or is_joined_case(idx, folder)
                             or _is_contested(info, idx, rs))


def _entry_reels(info: RunInfo, idx: Index, rs: Runs) -> set[str]:
    """Котушки, від яких залежить запис кешу прогону, — ті самі, що їх бере
    `_hidden_full`: за заявами — котушки теки, за кроком Б — котушки ролей.

    🔴 Читач запису `align` з власної теки (не плівка, не склейка, не в спорі)
    заяв не має: рахуються лише його ролі. Звірка ж чекала ще й котушку його
    теки, якої запис ніколи не ніс, і 23 такі прогони були «застарілі» завжди
    (замір 22.12.2026)."""
    base = _run_reels(idx, info.folder or "") if _za_zaiavamy(info, idx, rs) else set()
    return base | _align_roles(idx, rs).get(info.name, set())


def _hidden_base(run: str, idx: Index, rs: Runs, cache: dict[str, _Reel]
                 ) -> tuple[frozenset[str], dict[str, str], set[str]] | None:
    """Сховане прогону плівки чи зведеної справи за заявами (без кроку Б)."""
    info = rs.by_name.get(run)
    if info is None or not info.folder:
        return None
    rec = idx.folders.get(info.folder) or {}
    joined = is_joined_case(idx, info.folder)
    contested = _is_contested(info, idx, rs)
    if not _za_zaiavamy(info, idx, rs):
        return None
    reels = _run_reels(idx, info.folder)
    for reel in reels:
        if reel not in cache:
            cache[reel] = _compute_reel(reel, idx, rs)
    cards = set(rec.get("cards") or []) if not joined else set()
    hidden: set[str] = set()
    deps: dict[str, str] = {run: _meta_stamp(run)}
    for reel in reels:
        deps.update(cache[reel].deps)
    if info.superseded:
        # Застаріла позначка `superseded` (до обліку власників) ховає прогін
        # цілим, доки `nysh cases owners --sync` її не зніме: до декларацій
        # дзеркал зняття воскресило б тисячі дублів (DEVIATIONS, п. 1).
        from nyshporka import htr_store as S

        stems = {stem_of(p) for p in _pages(run)} | _txt_stems(S._case_dir(run))
        return frozenset(stems), deps, set(reels)
    used = set(reels)
    if contested:
        # Справа, що поступилася іншій справі на тих самих кадрах (`_case_contest`).
        for reel in reels:
            hidden |= {st for n, st in cache[reel].case_hide if n == run}
        return frozenset(hidden), deps, used
    if joined:
        # Читання справи, з якої кадри забрала інша справа: сторінка ховається
        # лише там, де кадр (цієї родини) несе справа, що забрала саме з неї.
        down = _takers(idx, info.folder)
        for page in _pages(run):
            rf = claim_of(idx, info.folder, page) or to_reel(idx, info.folder, page)
            r = cache.get(rf[0])
            if r is None:
                r = cache[rf[0]] = _compute_reel(rf[0], idx, rs)
            if rf[0] not in used:
                used.add(rf[0])
                deps.update(r.deps)
            if all(r.cover_by.get((rf[1], v), set()) & down for v in info.families):
                hidden.add(stem_of(page))
        return frozenset(hidden), deps, used
    rank = (rec.get("rank", 1), _neg(_updated_ts(info)), run)
    stub = bool(rec.get("stub_film"))
    prot: set[str] = set()
    skey = _stub_key(info, rec) if stub else ""
    if skey:
        # Заглушка була досилкою й жила цілою: сторінка, про яку щось знає
        # сховище сторінок чи канон під її ключем, не ховається (`_protected`).
        prot, pdeps = _protected(skey)
        deps.update(pdeps)
    for page in _pages(run):
        if page in cards:
            hidden.add(stem_of(page))
            continue
        if stub and stem_of(page).casefold() in prot:
            continue
        rf = to_reel(idx, info.folder, page)
        r = cache.get(rf[0])
        if r is None:
            continue
        covered = r.cover.get(rf[1], set())
        if stub and covered:
            covered = _cover_not_older(r, rf[1], info, rs)
        live = False
        for v in info.families:
            if v in covered or _decl_hides(r, rf[1], v, info.voice):
                continue
            best = r.film.get((rf[1], v))
            if best is None or best == rank:
                live = True
                break
            win = rs.by_name.get(best[2])
            if win is not None and (stub or (idx.folders.get(win.folder or "") or {}).get(
                    "stub_film")) and not not_older(win.voice, info.voice):
                # Заглушка не поступається старшій плівці тієї самої котушки, і
                # плівка — старшій заглушці: ранг плівок версії не знає
                # (рецензія 08.12, п. 1) — живуть обидві.
                live = True
                break
        if not live:
            hidden.add(stem_of(page))
    return frozenset(hidden), deps, used


# ── кеш сховного ─────────────────────────────────────────────────────────────
#: Пам'ять процесу: кеш сховного, як на диску.
_LIVE_MEMO: dict[str, Any] | None = None

#: Поля запису теки, від яких залежить живість сторінок на її котушці.
_FP_FIELDS = ("kind", "rank", "reel", "reel_key", "mirror", "cards", "split_from",
              "join_from", "joined_into", "shifra", "stub_film")


def _fields(rec: dict[str, Any], names: tuple[str, ...]) -> dict[str, Any]:
    """Поля запису для відбитка. Зсув — лише там, де він є: порожній ключ змінив би
    відбиток кожної котушки, і сховане перерахувалось би наново для всіх."""
    out = {k: rec.get(k) for k in names}
    if rec.get("shift"):
        out["shift"] = rec["shift"]
    return out


def _reel_fp(idx: Index, reel: str) -> str:
    """Відбиток котушки: записи її тек і заявників (транзитивно) та декларації.

    🔴 Запис кешу сховного валідний, поки відбитки ЙОГО котушок ті самі, — нова
    епоха кешу не скидає. Доти кожна розкладка перераховувала сховане всіх
    2359 прогонів плівок (132 с на живому, рецензія 07.12)."""
    memo = idx.fp_memo
    got = memo.get(reel)
    if got is not None:
        return got
    keys = sorted(set(_reel_folders(idx, reel)) | _reel_claimants(idx, reel))
    payload = [reel,
               [[f, _fields(idx.folders.get(f) or {}, _FP_FIELDS)] for f in keys],
               [c for c in idx.reels.get("coverage") or [] if f"DGS:{c.get('dgs')}" == reel],
               [m for m in idx.reels.get("mirrors") or []
                if f"DGS:{m.get('dgs')}" == reel or f"MF:{m.get('mf')}" == reel]]
    got = hashlib.blake2b(json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
                          .encode("utf-8"), digest_size=8).hexdigest()
    memo[reel] = got
    return got


#: Останній штамп `overrides.json`, який бачив цей процес.
_OVR_SEEN: str | None = None


def _ovr_sig() -> str:
    """Штамп ручних прив'язок (`overrides.json`): `cases bind` міняє ключ прогону.

    Файл змінився (зокрема `cases bind` з ІНШОГО процесу) — кеші прив'язок цього
    процесу скидаються: вони тримаються за шлях, не за вміст, і `runs()` узяв би
    старі ключі під новим штампом (рецензія 08.12, коло 2, п. 1)."""
    global _OVR_SEEN
    from nyshporka.cases import resolve as R

    sig = _file_sig(R.overrides_path())
    if _OVR_SEEN is not None and sig != _OVR_SEEN:
        R.load_overrides.cache_clear()
        R._run_overrides.cache_clear()
    _OVR_SEEN = sig
    return sig


def _root_sig() -> str:
    from nyshporka import htr_store as S

    try:
        return f"{os.stat(S.htr_root()).st_mtime_ns:x}"
    except OSError:
        return "-"


def _scan_stamps() -> dict[str, str]:
    """Штампи мет усіх прогонів одним обходом кореня (`htr_store._scan`)."""
    from nyshporka import htr_store as S

    return {name: f"{ms.st_mtime_ns:x}-{ms.st_size:x}" for name, ms in S._scan()[1]}


def _live_load() -> dict[str, Any]:
    """Кеш сховного. Не за епохою: записи звіряються кожен своїми котушками."""
    global _LIVE_MEMO
    from nyshporka import htr_store as S

    here = str(S.htr_root())
    if _LIVE_MEMO is not None and _LIVE_MEMO.get("htr") == here:
        return _LIVE_MEMO
    data = _read_json(_derived() / LIVE_NAME)
    if data.get("version") != LIVE_VERSION or data.get("htr") != here:
        data = {"sig": "", "version": LIVE_VERSION, "htr": here, "root": "",
                "film": [], "parts": [], "runs": {}}
    _LIVE_MEMO = data
    return data


def _live_save(data: dict[str, Any]) -> None:
    from nyshporka.utils.atomic import atomic_write_text

    if _READ_ONLY.get():
        return
    with contextlib.suppress(OSError):
        p = _derived() / LIVE_NAME
        p.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(p, json.dumps(data, ensure_ascii=False) + "\n")


def _fp(hidden: Iterable[str]) -> str:
    h = hashlib.blake2b("\n".join(sorted(hidden)).encode("utf-8"), digest_size=6).hexdigest()
    return h


def _dep_stamp(dep: str) -> str:
    """Штамп залежності: мета прогону, файл (`file:<шлях>` — сховище сторінок) або
    кропи канону справи (`canon:<ключ>`)."""
    if dep.startswith(_CANON_DEP):
        return _canon_stamp_of(dep[len(_CANON_DEP):])
    if dep.startswith("file:"):
        return "-" if dep == "file:-" else _file_sig(Path(dep[5:]))
    return _meta_stamp(dep)


def _entry_valid(ent: dict[str, Any], stamps: dict[str, str] | None) -> bool:
    for dep, st in (ent.get("deps") or {}).items():
        now = stamps.get(dep) if stamps is not None else None
        if now is None:
            now = _dep_stamp(dep)
        if now != st:
            return False
    return True


def _refresh(data: dict[str, Any], idx: Index, *, only: Iterable[str] | None = None,
             stamps: dict[str, str] | None = None) -> bool:
    """Звірити записи з переліком прогонів і порахувати застарілі. → чи змінилось.

    🔴 Пораховане пишеться частинами (`core.dovha`): на просторі з тисячами плівок
    повний перерахунок — десятки хвилин, і процес, обірваний до кінця, інакше
    щоразу починав би з нуля (відгук порталу 58)."""
    from nyshporka.core.dovha import Dovha

    rs = runs(idx)
    film, parts = _hidable(idx, rs)
    changed = data.get("film") != film or data.get("parts") != parts
    data["film"] = film
    data["parts"] = parts
    ents: dict[str, Any] = data.setdefault("runs", {})
    for gone in [n for n in ents if n not in rs.by_name]:
        ents.pop(gone)
        changed = True
    every = set(film) | set(parts)
    for gone in [n for n in ents if n not in every]:
        ents.pop(gone)
        changed = True
    want = sorted(every) if only is None else [n for n in only if n in every]
    cache: dict[str, _Reel] = {}
    khid = Dovha("звіряю, які сторінки плівок уже належать справам", len(want),
                 None if _READ_ONLY.get() else lambda: _live_save(data))
    for nomer, run in enumerate(want):
        if nomer:
            khid.krok()
        ent = ents.get(run)
        if ent is not None and _entry_fresh(ent, run, idx, rs, stamps):
            continue
        got = _hidden_full(run, idx, rs, cache)
        if got is None:
            ents.pop(run, None)
            changed = True
            continue
        hidden, deps, used = got
        ents[run] = {"deps": deps, "hidden": sorted(hidden), "fp": _fp(hidden),
                     "folder": rs.by_name[run].folder,
                     "reels": {r: _reel_fp(idx, r) for r in sorted(used)}}
        # крок Б: скільки сховано таблицею `align` — кожну таку сторінку заміняє
        # жива сторінка тієї самої лінії на тому самому кадрі під тим самим
        # ключем (знаменник пошуку справи їх не втрачає, `replaced_bulk`)
        repl = {st for reel in _align_roles(idx, rs).get(run, set())
                for n, st in cache[reel].align_hide if n == run} if run in _align_roles(
                    idx, rs) else set()
        # спірна справа (`_case_contest`): сторінку заміняє жива сторінка тієї
        # самої лінії й того самого ключа на тому самому кадрі — так само
        # (рецензія 08.12, п. 5: інакше знаменник справи падав)
        repl |= {st for reel in used for n, st in cache[reel].case_hide if n == run}
        if repl:
            ents[run]["replaced"] = len(repl)
        ents[run]["kfp"] = _keys_fp(deps, rs)
        changed = True
    return changed


def _keys_fp(deps: Iterable[str], rs: Runs) -> str:
    """Відбиток ключів справ прогонів-залежностей: ключ міняє `cases bind`
    (`overrides.json`) без жодної зміни мети, а за ключем змагаються справи
    й розводить крок Б (рецензія 08.12, п. 3)."""
    rows = sorted(f"{d}\t{rs.by_name[d].key}" for d in deps if d in rs.by_name)
    return hashlib.blake2b("\n".join(rows).encode("utf-8"), digest_size=6).hexdigest()


def _entry_fresh(ent: dict[str, Any], run: str, idx: Index, rs: Runs,
                 stamps: dict[str, str] | None) -> bool:
    """Чи запис кешу ще правдивий: та сама тека, ті самі відбитки котушок, мети
    залежностей не змінились і набір залежностей той самий (з'явився прогін
    справи — набір інший)."""
    info = rs.by_name.get(run)
    if info is None or ent.get("folder") != info.folder:
        return False
    fps = ent.get("reels")
    want = _entry_reels(info, idx, rs)
    if not isinstance(fps, dict) or not want <= set(fps):
        return False
    if any(_reel_fp(idx, r) != fp for r, fp in fps.items()):
        return False
    if not _entry_valid(ent, stamps):
        return False
    got_deps = _deps_only(run, idx, rs)
    if got_deps is None or set(got_deps) != set(ent.get("deps") or {}):
        return False
    return ent.get("kfp") == _keys_fp(got_deps, rs)


def _hidable(idx: Index, rs: Runs) -> tuple[list[str], list[str]]:
    """(прогони плівок, прогони зведених справ) — ті, чиї сторінки ховаються."""
    film: list[str] = []
    parts: list[str] = []
    for n, i in rs.by_name.items():
        if not i.folder:
            continue
        if (idx.folders.get(i.folder) or {}).get("kind") == KIND_FILM:
            film.append(n)
        elif is_joined_case(idx, i.folder):
            parts.append(n)
        elif not i.superseded and i.folder in _contested(idx, rs):
            # дві справи на тих самих кадрах: та, що поступилась, ховає сторінки
            parts.append(n)
    # крок Б: читач і частина записів `align` — як зведена справа (ключ лишається)
    seen = set(film) | set(parts)
    parts += [n for n in _align_roles(idx, rs) if n not in seen]
    return sorted(film), sorted(parts)


def _deps_only(run: str, idx: Index, rs: Runs) -> dict[str, None] | None:
    """Імена залежностей прогону плівки без читання мет (для звірки набору)."""
    info = rs.by_name.get(run)
    if info is None:
        return None
    reels = _entry_reels(info, idx, rs)
    if not reels:
        return None
    out: dict[str, None] = {run: None}
    frec = (idx.folders.get(info.folder) or {}) if info.folder else {}
    if frec.get("stub_film") and not info.superseded:
        skey = _stub_key(info, frec)
        if skey:
            for dn in _protected_dep_names(skey):
                out[dn] = None
    for reel in sorted(reels):
        for f in _reel_folders(idx, reel):
            if (idx.folders.get(f) or {}).get("kind") == KIND_FILM:
                for n in rs.by_folder.get(f, []):
                    out[n] = None
        cl = _reel_claimants(idx, reel)
        for c in cl:
            for n in rs.by_folder.get(c, []):
                if not rs.by_name[n].superseded:
                    out[n] = None
        for k in _contest_keys(idx, rs, cl):
            for dn in _protected_dep_names(k):
                out[dn] = None
        if reel.startswith("DGS:"):
            for c in idx.reels.get("coverage") or []:
                if f"DGS:{c.get('dgs')}" == reel and _iak_deklaratsiia(c):
                    for n in rs.by_key.get(str(c.get("key") or ""), []):
                        if not rs.by_name[n].superseded:
                            out[n] = None
            for rec in _align_recs(idx):
                if rec.reel != reel or not rec.table:
                    continue
                readers, parts = _align_runs(rec, idx, rs)
                if readers:
                    for dn in _protected_dep_names(rec.key):
                        out[dn] = None
                    for n in readers + parts:
                        out[n] = None
    return out


@dataclass
class _Tochka:
    runs: frozenset[str]
    zvireno: bool = False


_TOCHKA: ContextVar[_Tochka | None] = ContextVar("nysh_owners_tochka", default=None)


@contextlib.contextmanager
def tochkovo(names: Iterable[str]) -> Iterator[None]:
    """У цій рамці сховане рахується ЛИШЕ для названих прогонів.

    Для дій над однією-двома справами: взяти з пулу, внести прийняте в пошук. Нова тека
    прогону міняє корінь, і будь-яке питання про сховане тягло за собою звірку ВСІХ
    плівок — хвилини й десятки хвилин заради прогону, який плівкою не є (відгук 58).
    Штамп кореня тут не оновлюється: повна звірка лишається боргом першого, кому треба все.
    """
    token = _TOCHKA.set(_Tochka(frozenset(names)))
    try:
        yield
    finally:
        _TOCHKA.reset(token)


def tochka_dlia(names: Iterable[str]) -> bool:
    """Чи рамка `tochkovo` покриває всі ці прогони."""
    t = _TOCHKA.get()
    return t is not None and t.runs.issuperset(names)


def _state(*, runs_hint: Iterable[str] | None = None,
           stamps: dict[str, str] | None = None) -> dict[str, Any]:
    """Кеш сховного, звірений із поточним станом диска.

    Один обхід кореня прогонів на виклик (`read_scope`): перелік прогонів,
    штампи мет і маркер `runs()` брали його тричі — 7 с із 16 на живому."""
    from nyshporka.core.scope import read_scope

    with read_scope():
        return _state_in(runs_hint=runs_hint, stamps=stamps)


def _state_in(*, runs_hint: Iterable[str] | None = None,
              stamps: dict[str, str] | None = None) -> dict[str, Any]:
    idx = index()
    data = _live_load()
    root = _root_sig()
    ovr = _ovr_sig()
    zastarile = (data.get("root") != root or data.get("sig") != idx.sig
                 or data.get("ovr") != ovr)
    tochka = _TOCHKA.get()
    if zastarile and tochka is not None and runs_hint is not None and tochka_dlia(runs_hint):
        if not tochka.zvireno:
            if _refresh(data, idx, only=tochka.runs, stamps=stamps):
                _live_save(data)
            tochka.zvireno = True
    elif zastarile:
        # Нова епоха чи тека прогону з'явилась/зникла: перелік плівок і записи
        # звіряються наново, а перераховуються лише ті, чиї котушки чи
        # залежності змінились. Штампи мет — з того самого обходу кореня.
        if stamps is None:
            stamps = _scan_stamps()
        # Доки не звірено все, кеш лишається застарілим: недороблене, що його
        # `_refresh` пише частинами, наступний процес продовжить, а не прийме за повне.
        data["root"] = ""
        _refresh(data, idx, stamps=stamps)
        data["root"] = root
        data["sig"] = idx.sig
        data["ovr"] = ovr
        _live_save(data)
        return data
    if runs_hint is not None:
        film = _every(data)
        todo = [r for r in runs_hint if r in film]
        stale = [r for r in todo
                 if r not in data["runs"] or not _entry_valid(data["runs"][r], stamps)]
        if stale:
            _refresh(data, idx, only=stale, stamps=stamps)
            _live_save(data)
    return data


def is_film_run(run: str) -> bool:
    """Чи прогін — читання котушки (його сторінки ховаються посторінково)."""
    try:
        data = _state(runs_hint=[run])
    except Exception:
        return False
    return run in set(data.get("film") or [])


def hidden(run: str) -> frozenset[str] | None:
    """Основи сторінок прогону плівки, що в пошуку не живуть; `None` — не прогін плівки.

    🔴 Помилка — `None` (живе все): дубль видно, сховане — ні."""
    try:
        data = _state(runs_hint=[run])
    except Exception:
        return None
    ent = (data.get("runs") or {}).get(run)
    if run not in _every(data) or ent is None:
        return None
    return frozenset(ent.get("hidden") or [])


def _every(data: dict[str, Any]) -> set[str]:
    """Прогони, чиї сторінки ховаються: плівки й зведені справи."""
    return set(data.get("film") or []) | set(data.get("parts") or [])


def film_names() -> set[str]:
    """Прогони плівок (без зведених справ) — з того самого стану, що `hidden_bulk`."""
    try:
        return set(_state(runs_hint=()).get("film") or [])
    except Exception:
        return set()


def hidden_bulk(names: Iterable[str], stamps: dict[str, str] | None = None
                ) -> dict[str, frozenset[str]]:
    """`hidden` для багатьох прогонів — один прохід (лише прогони плівок у відповіді)."""
    names = list(names)
    try:
        data = _state(runs_hint=names, stamps=stamps)
    except Exception:
        return {}
    film = _every(data)
    ents = data.get("runs") or {}
    return {n: frozenset(ents[n].get("hidden") or []) for n in names
            if n in film and n in ents}


def replaced_bulk(names: Iterable[str], stamps: dict[str, str] | None = None
                  ) -> dict[str, int]:
    """Скільки сторінок кожного прогону сховано таблицею `align` (крок Б): їх
    заміняє жива сторінка тієї самої лінії на тому самому кадрі під тим самим
    ключем. Для знаменника пошуку справи (`htr_store.unique_pages`)."""
    names = list(names)
    try:
        data = _state(runs_hint=names, stamps=stamps)
    except Exception:
        return {}
    ents = data.get("runs") or {}
    return {n: int(ents[n].get("replaced") or 0) for n in names
            if n in ents and ents[n].get("replaced")}


def live_pages(run: str) -> frozenset[str] | None:
    """Живі основи сторінок прогону плівки; `None` — не читання котушки (живе все)."""
    from nyshporka import htr_store as S

    h = hidden(run)
    if h is None:
        return None
    stems = _txt_stems(S._case_dir(run))
    stems |= {stem_of(p) for p in _pages(run)}
    return frozenset(stems - h)


def stamp_suffix(run: str) -> str:
    """Частина штампа свіжості від власників: `|o:<відбиток сховного>` або порожньо."""
    return suffix_of(hidden(run))


def suffix_of(h: frozenset[str] | None) -> str:
    """`|o:<відбиток>` для схованого; нічого не сховано — порожньо.

    Порожньо й тоді, коли прогін плівки нічого не ховає: його штамп той самий,
    що до обліку власників, і він не застаріває в сторі без потреби (рецензія
    07.12: 54 таких прогони переіндексувались би даремно)."""
    return f"|o:{_fp(h)}" if h else ""


def stamp_suffixes(names: list[str], stamps: dict[str, str] | None = None) -> dict[str, str]:
    """`stamp_suffix` для багатьох прогонів — той самий рядок, що поштучно."""
    got = hidden_bulk(names, stamps)
    return {n: suffix_of(h) for n, h in got.items() if h}


def o_part(stamp: str) -> str:
    """Частина `o:` штампа (порожньо — штамп не прогону плівки)."""
    _, sep, tail = str(stamp or "").partition("|o:")
    return tail if sep else ""


# ── заяви для операцій ───────────────────────────────────────────────────────
def same_key_claimants(folder: str | Path, names: list[str], key: str) -> list[str]:
    """Теки справ під ключем `key`, що вже заявляють хоч один із кадрів `names`
    теки `folder` — і тоді, коли їхні прогони ще з позначкою `superseded`
    (`split.add_part`: друга частина того самого тексту під тим самим ключем
    дала б дубль, щойно `--sync` зніме позначку)."""
    idx = index()
    real = folder_of(str(folder), idx) or _real(folder)
    if real not in idx.folders:
        return []
    want = {to_reel(idx, real, n) for n in names}
    ck = _canon_key(key)
    out: list[str] = []
    for reel in {rf[0] for rf in want}:
        for c in sorted(_reel_claimants(idx, reel)):
            crec = idx.folders.get(c) or {}
            if crec.get("kind") != KIND_CASE:
                continue
            sh = _PART_TAIL.sub("", str(crec.get("shifra") or "")).strip()
            if not sh or _canon_key(sh) != ck:
                continue
            # імена кадрів плівки (заява розкладки — проміжком імен плівки) і самої
            # теки (склейка — своїми іменами)
            if any(claim_of(idx, c, n) in want for n in [*names, *_frame_names(c)])                     and c not in out:
                out.append(c)
    return out


def claims_on(folder: str | Path, names: list[str], *, exclude: Iterable[str] = ()
              ) -> dict[str, list[dict[str, Any]]]:
    """Хто з тек справ забирає кадри `names` теки `folder`: кадр → [{dir, runs}].

    `runs` — прогони справи, що справді мають цю сторінку (читання справи)."""
    idx = index()
    real = folder_of(str(folder), idx) or _real(folder)
    if real not in idx.folders:
        return {}
    rs = runs(idx)
    skip = {_real(e) for e in exclude}
    want: dict[Any, list[str]] = {}
    reel_of_name: dict[str, tuple[str, Any]] = {}
    for n in names:
        # кадр теки справи — крізь її заяву до котушки (частина розкладки)
        rf = _src_coord(idx, real, n)
        reel_of_name[n] = rf
        want.setdefault(rf, []).append(n)
    reels = {rf[0] for rf in want}
    claimants: set[str] = set()
    for reel in reels:
        claimants |= _reel_claimants(idx, reel)
    claimants |= _closure(idx, [real])
    claimants -= skip | {real}
    out: dict[str, list[dict[str, Any]]] = {}
    for c in sorted(claimants):
        crec = idx.folders.get(c) or {}
        pages: dict[str, list[str]] = {}
        for run in rs.by_folder.get(c, []):
            if rs.by_name[run].superseded:
                continue
            for p in _pages(run):
                pages.setdefault(p, []).append(run)
        for p, rlist in pages.items():
            claim = claim_of(idx, c, p)
            for n in want.get(claim, []) if claim is not None else []:
                out.setdefault(n, []).append({"dir": crec.get("path") or c, "runs": rlist,
                                              "real": c})
        # заява без прогону — теж заява (для `rest_only`): кадри за межами
        for n, rf in reel_of_name.items():
            if n in out and any(x["dir"] == (crec.get("path") or c) for x in out[n]):
                continue
            if _claims_frame(idx, c, rf):
                out.setdefault(n, []).append({"dir": crec.get("path") or c, "runs": [],
                                              "real": c})
    return out


def _shift_covers(idx: Index, piece: dict[str, Any], rf: tuple[str, Any]) -> bool:
    """Чи шматок теки зі зсувом охоплює кадр `rf`, коли тека несе дві плівки.

    Краї шматка тоді лежать на різних котушках, і порівняння номерів країв кадру не
    бачить. Тож кадр переводиться назад у номер файла: файли теки йдуть підряд."""
    rec = idx.folders.get(piece["real"]) or {}
    sh = rec.get("shift")
    if not sh:
        return False
    if rf[0] == sh["reel"]:
        no = rf[1] + sh["offset"]
    elif rf[0] == "DIR:" + piece["real"]:
        no = frame_no(rf[1])
    elif rf[0] == rec.get("reel") and rf[1] <= sh["offset"]:
        no = rf[1]
    else:
        return False
    return _between(frame_no(piece["first"]), no, frame_no(piece["last"]))


def _claims_frame(idx: Index, c: str, rf: tuple[str, Any]) -> bool:
    """Чи тека справи `c` за паспортом забирає кадр котушки `rf` (без прогонів)."""
    rec = idx.folders.get(c) or {}
    sf = rec.get("split_from")
    if sf and sf.get("real") in idx.folders:
        if sf["first"] and sf["last"] and _shift_covers(idx, sf, rf):
            return True
        a = to_reel(idx, sf["real"], sf["first"]) if sf["first"] else None
        b = to_reel(idx, sf["real"], sf["last"]) if sf["last"] else None
        if a and b and a[0] == rf[0] == b[0]:
            return _between(a[1], rf[1], b[1])
    for jf in rec.get("join_from") or []:
        if jf.get("real") in idx.folders and jf["first"] and jf["last"]:
            if _shift_covers(idx, jf, rf):
                return True
            a = _src_coord(idx, jf["real"], jf["first"])
            b = _src_coord(idx, jf["real"], jf["last"])
            if a[0] == rf[0] == b[0] and _between(a[1], rf[1], b[1]):
                return True
    return False


def _between(a: Any, x: Any, b: Any) -> bool:
    try:
        return bool(a <= x <= b)
    except TypeError:
        return False


def claimed_names(folder: str | Path, names: list[str]) -> set[str]:
    """Кадри теки, які за паспортами забрали теки справ (з прогоном чи без)."""
    return set(claims_on(folder, names))


def touched_runs(*folders: str | Path) -> list[str]:
    """Прогони, чия живість могла змінитись від заяв на кадри цих тек.

    Прогони самих тек, прогони плівок тих самих котушок (інша тека того самого
    DGS, задеклароване дзеркало) і зведених справ на них (частина, яку забрала
    склейка): їх стор переписує цілими (`ensure_all(force)`)."""
    idx = index()
    rs = runs(idx)
    out: set[str] = set()
    for f in folders:
        real = folder_of(str(f), idx) or _real(f)
        out |= set(rs.by_folder.get(real, []))
        for reel in _run_reels(idx, real):
            for x in _reel_folders(idx, reel):
                if (idx.folders.get(x) or {}).get("kind") == KIND_FILM:
                    out |= set(rs.by_folder.get(x, []))
            for c in _reel_claimants(idx, reel):
                if is_joined_case(idx, c):
                    out |= set(rs.by_folder.get(c, []))
            # крок Б: читач і частини записів `align` цієї котушки — їхні сторінки
            # ховаються одне одним, тож стор переписує й їх
            out |= {n for n, reels in _align_roles(idx, rs).items() if reel in reels}
    return sorted(out)


def refuse_overlap(folder: str | Path, names: list[str], *, exclude: Iterable[str | Path] = (),
                   key_of: dict[str, str] | None = None) -> list[str]:
    """Відмова, коли кадр уже має читання ІНШОЇ справи (`split.plan`, `join._spans`).

    Інакше з'являється пара «справа + справа»: обидва читання справ живі
    завжди, і хіт приходить двічі під двома шифрами. Індекс — за епохою:
    її торкають split, join і обидва undo — ті, хто пише заяви.

    Відмова — лише на частині розкладки чи склейки (тека з заявою) або на теці
    справи з ІНШИМ ключем. Тека справи з тим самим ключем, що й нова справа
    кадру (`key_of`: кадр → ключ), — холдаут-кадри чи вирізка тієї самої справи
    (`cdiak_127/127-1014-178…`, `sektor_fuz1831`): попередження, не відмова
    (рецензія 07.12: інакше блокувалась розкладка 89 котушок). → попередження."""
    idx = index()
    got = claims_on(folder, names, exclude=[str(e) for e in exclude])
    busy: dict[str, dict[str, Any]] = {}
    same: dict[str, dict[str, Any]] = {}
    for n, claims in got.items():
        for x in claims:
            if not x["runs"]:
                continue
            rec = idx.folders.get(x.get("real") or "") or {}
            theirs = _canon_key(str(rec.get("shifra") or "")) if rec.get("shifra") else ""
            mine = _canon_key((key_of or {}).get(n) or "") if (key_of or {}).get(n) else ""
            if rec.get("kind") == KIND_CASE or not theirs or not mine or theirs != mine:
                busy.setdefault(n, x)
            else:
                same.setdefault(n, x)
    if busy:
        first = sorted(busy)[0]
        who = busy[first]
        raise OwnersError(
            f"{len(busy)} кадрів уже має читання іншої справи (напр. «{first}» — "
            f"{who['dir']}, прогін {who['runs'][0]}). Дві справи на тих самих кадрах "
            f"шукались би двічі: назвіть ці кадри «поза справами» («-») або спершу "
            f"зніміть ту справу")
    out: list[str] = []
    by_dir: dict[str, list[str]] = {}
    for n, x in same.items():
        by_dir.setdefault(str(x["dir"]), []).append(n)
    for d, ns in sorted(by_dir.items()):
        ns.sort()
        out.append(f"{len(ns)} кадрів ({ns[0]}…{ns[-1]}) уже читано в теці тієї самої "
                   f"справи {d}: обидва читання житимуть під одним ключем — "
                   f"перевірте, чи це не та сама зйомка")
    return out


def film_runs() -> set[str]:
    """Імена прогонів, що читають котушку (теку `film`), — без читання мет."""
    idx = index()
    rs = runs(idx)
    return {n for n, i in rs.by_name.items()
            if i.folder and (idx.folders.get(i.folder) or {}).get("kind") == KIND_FILM}


# ── аудит, синхронізація, зняття прогону ─────────────────────────────────────
#: класи аудиту: що відбувається з (кадр котушки, родина голосу)
A_ODYN = "odyn"                       # одне живе читання
A_NONE = "zhodnoho_tekst_ye"          # текст є, живого читання немає
A_TWO = "dva_plius"                   # два й більше живих читань
A_CASES = "sprava_sprava"             # дві справи на тих самих кадрах
A_OTHER = "inshe_chytannia"           # точного власника немає; шифра проміжку веде до справи без повного живого читання
A_EMPTY = "nema_tekstu"               # кадр забрала справа без прогону, плівка не читала
A_CARD = "kartka"                     # картка зйомки / крайовий «-» (D3)
#: крок Б: кадр проміжку запису `align` поза таблицею — живе лише читач
#: декларацією (сторінку частини сховано, бо читач її має; яка саме його
#: сторінка — не зіставлено)
A_POZA = "chytach_poza_tablytsi"
AUDIT_NAME = "owners_audit.json"
#: база червоного рядка: класи аудиту, прийняті людиною (`--audit --baseline`)
BASELINE_NAME = "owners_baseline.json"


def _starsha_mapa(pairs: Any) -> dict[str, int]:
    """Пари `sprava_starsha` → сторінок плівки, схованих під старшим читанням
    справи; ключ пари — «ключ справи ← тека плівки» (так їх друкує `cases build`).
    Ним база й свіжий аудит звіряються попарно."""
    out: dict[str, int] = {}
    for e in pairs or []:
        pg = e.get("pages")
        n = len(pg) if isinstance(pg, (set, list, tuple)) else int(e.get("frames") or 0)
        nm = f"{e.get('key')} ← {Path(str(e.get('path') or e.get('film') or '')).name}"
        out[nm] = out.get(nm, 0) + n
    return out


def _reels_of(idx: Index, *, reel: str = "", series: str = "") -> list[str]:
    """Котушки, на яких є читання плівки (тека `film`), — з фільтром."""
    out: set[str] = set()
    want: set[str] = set()
    if reel:
        r = reel.strip()
        if r.isdigit() and len(r) == 9:
            want = {f"DGS:{r}"}
        elif r.isdigit() and len(r) == 7:
            want = {f"MF:{r}"}
        elif r.startswith(("DGS:", "MF:", "DIR:")):
            want = {r}
        else:
            real = folder_of(r, idx) or _real(r)
            want = own_reels(real, idx.folders.get(real) or {})
            if not want:
                raise OwnersError(f"«{reel}»: це не котушка й не тека котушки в індексі")
    ser = re.sub(r"[\s_/]+", "-", series.strip().casefold()) if series else ""
    for real, rec in idx.folders.items():
        if rec.get("kind") != KIND_FILM:
            continue
        for r in _rec_reels(real, rec):
            if want and r not in want:
                continue
            if ser:
                texts = [real, str(rec.get("shifra") or "")]
                for f in idx.by_reel.get(r, []):
                    fr = idx.folders.get(f) or {}
                    texts += [f, str(fr.get("shifra") or "")]
                norm = [re.sub(r"[\s_/]+", "-", t.casefold()) for t in texts]
                if not any(ser in t for t in norm):
                    continue
            out.add(r)
    return sorted(out)


_IMG = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp")


def _image_names(folder: str) -> list[str]:
    try:
        return sorted(e.name for e in os.scandir(folder)
                      if e.is_file() and e.name.lower().endswith(_IMG))
    except OSError:
        return []


def _frame_names(folder: str) -> list[str]:
    """Кадри теки: локальні зображення й маніфест хмари (`_r2_frames.json`).

    Плівку, взяту «лише прогнати», тримають архіви R2, і локальних кадрів у
    теці немає: без маніфесту її непрочитані кадри випадали б з `nema_tekstu`."""
    names = set(_image_names(folder))
    man = _read_json(Path(folder) / "_r2_frames.json")
    for fr in man.get("frames") or []:
        if isinstance(fr, dict) and fr.get("name"):
            names.add(str(fr["name"]))
    return sorted(names)


_SPR_RE = re.compile(r"[0-9A-Za-zА-Яа-яІіЇїЄє]+-[0-9A-Za-zА-Яа-яІіЇїЄє]+-\d+[A-Za-zА-Яа-я]?")


def _gap_keys(idx: Index, real: str, names: list[str]) -> dict[str, str]:
    """Кадр теки плівки → ключ справи за шифрою проміжку: рядок карти карток
    зйомки (`map`) чи група каталогу FS з рівно однією справою.

    🔴 Лише для аудиту (класи `riven_spravy`, `inshe_chytannia`): шифра
    проміжку — підказка, де ще може лежати читання, а не заява на кадри, і
    сховане від неї не залежить."""
    from nyshporka.cases import cardread as CR
    from nyshporka.cases import filmno as FN

    rec = idx.folders.get(real) or {}
    repo = str(rec.get("repo") or "") or str(rec.get("shifra") or "").split(" ")[0]
    out: dict[str, str] = {}
    if not repo:
        return out
    pos = {n: i for i, n in enumerate(names)}
    for row in rec.get("map") or []:
        spr = str(row.get("spr") or "")
        a, b = pos.get(str(row.get("first") or "")), pos.get(str(row.get("last") or ""))
        if a is None or b is None or b < a or not _SPR_RE.fullmatch(spr):
            continue
        key = _canon_key(f"{repo} {spr}")
        for n in names[a:b + 1]:
            out.setdefault(n, key)
    # Група каталогу лічить кадри ПЛІВКИ, а тека буває її шматком (кадри 501–700) чи
    # лежить зі зсувом: місце файла в переліку теки кадром плівки не є.
    groups = [g for g in rec.get("catalog") or [] if isinstance(g, dict)]
    nos = {n: FN.film_no(frame_no(n), rec.get("shift")) for n in names} if groups else {}
    for g in groups:
        refs = CR.parse_group_ref(str(g.get("ref") or ""))
        a, b = int(g.get("first") or 0), int(g.get("last") or 0)
        if len(refs) != 1 or a < 1 or b < a:
            continue
        key = _canon_key(f"{repo} {refs[0][0]}")
        for n, no in nos.items():
            if no is not None and a <= no <= b:
                out.setdefault(n, key)
    return out


def _case_older(r: _Reel, rs: Runs, no: Any, fam: str, voice: tuple[str, int | None]) -> bool:
    """Чи кадр (родина) несуть лише прогони справи тієї самої лінії, що й плівка
    (`voice`), і всі вони старшої версії — клас аудиту `sprava_starsha` (R4)."""
    if voice[1] is None:
        return False
    got = [rs.by_name[c].voice for c, _s in r.case_runs.get(no, [])
           if c in rs.by_name and fam in rs.by_name[c].families]
    return bool(got) and all(g[0] == voice[0] and g[1] is not None and g[1] < voice[1]
                             for g in got)


#: DGS у назві сторінки прогону (`0010_005608571_0435.jpg` — склейка частин плівок)
_DGS_IN_NAME = re.compile(r"(?<!\d)(\d{9})(?!\d)")
#: походження читання справи за шифрою проміжку відносно котушки
PROV_TSEI, PROV_INSHYI, PROV_NEVIDOMO = "tsei", "inshyi", "nevidomo"


def _provenance(idx: Index, rs: Runs, run: str, reel: str) -> str:
    """Чи сторінки прогону справи — з котушки `reel` (рецензія 2, N4).

    - `tsei`: тека справи стоїть на цій котушці чи забирає з неї (паспорт,
      `_split`/`_join`), або назва сторінки несе DGS котушки;
    - `inshyi`: тека чи назви сторінок ведуть лише до ІНШИХ котушок — справа
      читала інший ролик (продовження справи на сусідній плівці);
    - `nevidomo`: походження не записано (прогін із пулу без `case_dir`,
      кадри `frame_NNNN`, вирівнювання лише текстом)."""
    info = rs.by_name.get(run)
    if info is None:
        return PROV_NEVIDOMO
    if info.folder:
        got = {x for x in _run_reels(idx, info.folder) if not x.startswith("DIR:")}
        if reel in got:
            return PROV_TSEI
        if got and reel.startswith("DGS:") and all(x.startswith("MF:") for x in got):
            # Котушка мікрофільма (7 цифр) — часто та сама плівка за давньою
            # нумерацією FS (Молдова: 2328630 ↔ 005610498): без декларації
            # дзеркала «інший ролик» не доведено. Аудит 08.12: склейки
            # `op19-spr-*` з мікрофільмів, щойно отримавши заяву, зникли з дублів
            # (2 649 кадрів 005610498), хоча обидва читання в пошуку живі.
            return PROV_NEVIDOMO
        if got:
            return PROV_INSHYI
    named = {f"DGS:{m}" for p in _pages(run) for m in _DGS_IN_NAME.findall(p)}
    if reel in named:
        return PROV_TSEI
    return PROV_INSHYI if named else PROV_NEVIDOMO


def _store_pages(runs_: Iterable[str]) -> dict[str, set[str]] | None:
    """Основи сторінок прогонів у сторі (лише читання, без блобів); `None` — стору немає."""
    from nyshporka.search import store as ST

    names = list(runs_)
    if not ST.exists():
        return None
    # 🔴 `mode=ro`: з даних простору аудит пише лише `owners_audit.json`;
    # SQLite може лишити `-wal`/`-shm` поруч зі стором — слід читача, не запис.
    conn = ST.connect_ro()
    try:
        out: dict[str, set[str]] = {}
        for run in names:
            row = conn.execute("select id from runs where run=?", (run,)).fetchone()
            if row is None:
                continue
            out[run] = {str(r[0]) for r in conn.execute(
                "select stem from pages where run_id=?", (row[0],))}
        return out
    finally:
        conn.close()


def audit(*, reel: str = "", series: str = "", examples: int = 20,
          baseline: bool = False) -> dict[str, Any]:
    """Посторінковий звіт: хто читає кожен кадр котушок, де є читання плівки.

    Нічого не пише, крім `owners_audit.json` (підсумок для червоного рядка
    `cases build`): ні індекс, ні кеш сховного, ні `runs_cache` (`read_only`).
    Стор питається лише на читання, без блобів.

    `baseline` — прийняти класи цього аудиту (усі котушки) базою червоного
    рядка (`owners_baseline.json`): далі `cases build` кричить лише про
    приріст дублів і тексту без живого читання понад неї, а з пар «новіше
    читання плівки сховане під старшим читанням справи» — лише про нові пари
    чи ті, де схованих сторінок побільшало. Це рішення людини — само собою
    база не пишеться."""
    if baseline and (reel or series):
        raise OwnersError("--baseline — лише з аудитом усіх котушок (без --reel/--series)")
    with read_only():
        out = _audit(reel=reel, series=series, examples=examples)
    if baseline:
        from nyshporka.utils.atomic import atomic_write_text

        atomic_write_text(_derived() / BASELINE_NAME, json.dumps(
            {"classes": out["classes"], "sig": out["sig"],
             "sprava_starsha": _starsha_mapa((out.get("sprava_starsha") or {}).get("pary")),
             "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}, ensure_ascii=False) + "\n")
        out["baseline"] = True
    return out


def _audit(*, reel: str, series: str, examples: int) -> dict[str, Any]:
    from nyshporka import htr_store as S

    idx = index(fresh=True)
    rs = runs(idx)
    cache: dict[str, _Reel] = {}
    counts = {k: 0 for k in (A_ODYN, A_NONE, A_TWO, A_CASES, A_OTHER, A_EMPTY, A_CARD, A_POZA)}
    riven = 0
    older_pages = older_sup = 0
    older_runs: set[str] = set()
    #: (тека плівки, ключ справи) → сторінки плівки, сховані під старшим читанням
    #: цієї справи (`sprava_starsha` попарно: робота для `cases split --refresh`)
    older_pairs: dict[tuple[str, str], dict[str, Any]] = {}
    texts: dict[str, set[str]] = {}
    riven_unknown = 0
    riven_other = 0
    odyn_case = 0
    odyn_decl = 0
    odyn_zamina = 0
    hidden_better = 0
    part_runs: set[str] = set()
    pairs: dict[tuple[str, ...], dict[str, Any]] = {}
    none_ex: list[dict[str, Any]] = []
    # крок Б: рішення на кадрах таблиць `align` (кадр × лінія) і прогони читачів
    al_counts = {k: 0 for k in (AL_READER, AL_PART, AL_BOTH, AL_UNPARSED, AL_OFF)}
    al_why: dict[str, int] = {}
    al_both_ex: list[dict[str, Any]] = []
    al_frames = 0
    al_offtable = 0
    align_runs: set[str] = set()
    reels = _reels_of(idx, reel=reel, series=series)
    film_runs: set[str] = set()
    for r in reels:
        cache[r] = _compute_reel(r, idx, rs)
    # плівки, чий журнал розбивки обіцяє прогони, яких на диску немає: чи лишився
    # без жодного читання хоч один кадр решти «-» (не картка) — справжня втрата
    gone_split = {f: rec for f, rec in idx.folders.items()
                  if any(run not in rs.by_name
                         for run in (rec.get("split_journal") or {}).get("runs") or [])}
    gone_lossy: dict[str, int] = {}
    for r in reels:
        data = cache[r]
        hidden_of: dict[str, frozenset[str]] = {}
        for run in data.film_runs:
            got = _hidden_of(run, idx, rs, cache)
            if got is not None:
                hidden_of[run] = got[0]
                film_runs.add(run)
        # живі читання (кадр, родина) → [(прогін, тека, справа?)]
        live: dict[tuple[Any, str], list[tuple[str, str, bool | str | None]]] = {}
        none_frames: set[Any] = set()   # кадри з текстом без живого читача
        has_text: dict[tuple[Any, str], bool] = {}
        # (кадр, родина), сховані декларацією `coverage`, де читач має цю родину
        decl_read: set[tuple[Any, str]] = set()
        card_frames: set[Any] = set()
        for f in idx.by_reel.get(r, []):
            rec = idx.folders[f]
            if rec.get("kind") != KIND_FILM:
                continue
            cards = set(rec.get("cards") or [])
            for run in rs.by_folder.get(f, []):
                info = rs.by_name[run]
                hid = hidden_of.get(run, frozenset())
                for page in _pages(run):
                    rf = to_reel(idx, f, page)
                    if rf[0] != r:
                        continue
                    if page in cards:
                        card_frames.add(rf[1])
                        continue
                    for v in info.families:
                        k = (rf[1], v)
                        has_text[k] = True
                        # (плівка-заглушка під старішою справою не схована — не лічиться)
                        if v in data.cover.get(rf[1], set()) and stem_of(page) in hid \
                                and _case_older(data, rs, rf[1], v, info.voice) and stem_of(page) in (
                                    texts.setdefault(run, {stem_of(p) for p in _text_pages(run)})):
                            older_pages += 1
                            older_sup += info.superseded
                            older_runs.add(run)
                            for c, _s in data.case_runs.get(rf[1], []):
                                ci = rs.by_name.get(c)
                                if ci is None or v not in ci.families or not ci.key:
                                    continue
                                ent = older_pairs.setdefault((f, ci.key), {
                                    "film": f, "path": str(rec.get("path") or f),
                                    "key": ci.key, "reel": r, "pages": set(),
                                    "runs": set(), "case_dirs": set()})
                                ent["pages"].add(page)
                                ent["runs"].add(run)
                                ent["case_dirs"].add(ci.folder or "")
                        if stem_of(page) not in hid:
                            live.setdefault(k, []).append((run, f, False))
                        elif v not in data.cover.get(rf[1], set()) and _decl_hides(
                                data, rf[1], v, info.voice):
                            decl_read.add(k)
                        elif not info.superseded and v not in data.cover.get(rf[1], set()) \
                                and not _decl_hides(data, rf[1], v, info.voice):
                            # сховане кращим читанням плівки (побічний лік)
                            hidden_better += 1
        # (кадр, родина), де сторінку читача кроку Б сховано, бо її заміняє частина
        # на ІНШІЙ нумерації тієї самої котушки (MF ↔ DGS, аудит 08.12: справи
        # `op19-spr-*`, склеєні з мікрофільмів): текст живий, лише під DGS
        zamina: set[tuple[Any, str]] = set()
        for no, case_runs in data.case_runs.items():
            for run, stem in case_runs:
                info = rs.by_name[run]
                if run not in hidden_of and is_joined_case(idx, info.folder):
                    got = _hidden_of(run, idx, rs, cache)
                    hidden_of[run] = got[0] if got is not None else frozenset()
                    part_runs.add(run)
                if run not in hidden_of and run in _align_roles(idx, rs):
                    got = _hidden_of(run, idx, rs, cache)
                    hidden_of[run] = got[0] if got is not None else frozenset()
                    align_runs.add(run)
                if run not in hidden_of and info.folder in _contested(idx, rs):
                    got = _hidden_of(run, idx, rs, cache)
                    hidden_of[run] = got[0] if got is not None else frozenset()
                    part_runs.add(run)
                live_here = stem not in hidden_of.get(run, frozenset())
                replaced = not live_here and any(
                    (run, stem) in cache[ar].align_hide
                    for ar in _align_roles(idx, rs).get(run, ()) if ar != r and ar in cache)
                for v in info.families:
                    k = (no, v)
                    has_text[k] = True
                    if live_here:
                        live.setdefault(k, []).append((run, info.folder or "", True))
                    elif replaced:
                        zamina.add(k)
        # Крок Б: читач під ключем справи на кадрі таблиці `align` — читання
        # цього кадру (живе чи сховане частиною). Позначка "align": не тека
        # справи, тож дубль читач+частина — `dva_plius`, не `sprava_sprava`.
        for arec in _align_recs(idx):
            if arec.reel != r or not arec.table:
                continue
            readers_, _parts = _align_runs(arec, idx, rs)
            if not readers_:
                continue
            al_frames += len(arec.table)
            for rr in readers_:
                if rr not in hidden_of:
                    got = _hidden_of(rr, idx, rs, cache)
                    hidden_of[rr] = got[0] if got is not None else frozenset()
                align_runs.add(rr)
                rinfo = rs.by_name[rr]
                have = {stem_of(pg) for pg in _pages(rr)}
                for fno, st in arec.table.items():
                    if st not in have:
                        continue
                    for v in rinfo.families:
                        k = (fno, v)
                        has_text[k] = True
                        if st not in hidden_of[rr]:
                            live.setdefault(k, []).append((rr, "", "align"))
        for _k, (_r, _s, _p, _ps, verdict) in data.align.items():
            al_counts[verdict] += 1
            if verdict == AL_BOTH:
                why = data.align_why.get(_k, "")
                al_why[why] = al_why.get(why, 0) + 1
                if len(al_both_ex) < examples:
                    al_both_ex.append({"reel": r, "frame": _k[0], "line": _k[1], "reader": _r,
                                       "page": _s, "part": _p, "part_page": _ps, "why": why})
        # поза таблицею: читач декларацією читає й ці кадри (у родинах, які має)
        for k, hid_ in data.align_off.items():
            has_text[k] = True
            live.setdefault(k, []).append(("", "", "poza"))
            al_counts[AL_OFF] += hid_
        # кадри частини під ключем запису поза таблицею: читач теж живий (його
        # сторінку цьому кадру не зіставлено) — можливий дубль, лічиться окремо
        tabled: dict[str, set[Any]] = {}
        pset_of: dict[str, set[str]] = {}
        for arec in _align_recs(idx):
            if arec.reel != r:
                continue
            readers_, parts_ = _align_runs(arec, idx, rs)
            if readers_ and parts_:
                tabled.setdefault(arec.key, set()).update(arec.table)
                pset_of.setdefault(arec.key, set()).update(parts_)
        apart = {p: _canon_key(akey) for akey, pset in pset_of.items() for p in pset}
        tabled_c = {_canon_key(akey): fr for akey, fr in tabled.items()}
        for akey, pset in pset_of.items():
            for fno, crs in data.case_runs.items():
                if fno not in tabled[akey] and any(
                        p in pset and st not in hidden_of.get(p, frozenset()) for p, st in crs):
                    al_offtable += 1
        counts[A_CARD] += len(card_frames)
        # Шифра проміжку (карта карток, каталог FS) → ключ → читання справи
        # деінде (з пулу, інша зйомка): лише для кадрів без точного власника.
        film_dirs = [f for f in idx.by_reel.get(r, [])
                     if (idx.folders.get(f) or {}).get("kind") == KIND_FILM]
        frames_of = {f: _frame_names(f) for f in film_dirs}
        gap: dict[Any, str] = {}
        for f in film_dirs:
            for name, gk in _gap_keys(idx, f, frames_of[f]).items():
                rf = to_reel(idx, f, name)
                if rf[0] == r:
                    gap.setdefault(rf[1], gk)
        here = set(idx.by_reel.get(r, [])) | _reel_claimants(idx, r)
        span: dict[str, int] = {}
        for gkey in gap.values():
            span[gkey] = span.get(gkey, 0) + 1
        key_fam: dict[str, dict[str, str]] = {}
        prov: dict[str, str] = {}
        for gkey, n_frames in span.items():
            fam: dict[str, str] = {}
            for run in rs.by_key.get(gkey, []):
                info = rs.by_name[run]
                if info.superseded or info.folder in here or len(_pages(run)) < n_frames:
                    continue       # неповне читання справи — не власник
                # 🔴 Сторінки справи мусять бути з цієї котушки (N4): справа, що
                # читала сусідній ролик (продовження), за число сторінок «повною»
                # ставала власником кадрів, яких не читала.
                prov[run] = _provenance(idx, rs, run, r)
                if prov[run] == PROV_INSHYI:
                    riven_other += 1
                    continue
                for v in info.families:
                    cur = fam.get(v)
                    if cur is None or (prov[run] == PROV_TSEI and prov[cur] != PROV_TSEI):
                        fam[v] = run
            key_fam[gkey] = fam
        for k in set(has_text) | set(live):
            if k[0] in card_frames:
                continue
            readers: list[tuple[str, str, bool | str | None]] = [*live.get(k, [])]
            # Читач із декларації `coverage` — читач (рецензія 3): його кадр
            # не «текст без живого читання».
            # (той самий читач запису `align` уже стоїть сторінкою кадру таблиці
            # чи кадром поза нею — удруге декларацією його не лічити)
            if k in decl_read and not any(c in ("align", "poza") for _r, _f, c in readers):
                readers.append(("", "", "decl"))
            # Власний текст без живого читання лишається `zhodnoho_tekst_ye` і
            # тоді, коли шифра проміжку веде до справи без повного читання:
            # цей клас каже «текст є, а пошук його не бачить» (`--sync`).
            # `inshe_chytannia` — лише кадри без власного тексту (нижче).
            # Читач `align` (кадр таблиці, поза таблицею) — теж читач: шифра
            # проміжку не додає його вдруге (рецензія кроку Б, п. 3).
            # Частина запису `align` під ТИМ САМИМ ключем, що й шифра проміжку, на
            # кадрі поза таблицею — не власник «замість» читача: це той самий текст
            # під ключем справи, а читач справи живий поруч (кадр поза проміжками
            # записів) — дубль. На кадрі таблиці сторінку читача вже розведено.
            gk_ = _canon_key(gap[k[0]]) if k[0] in gap else ""
            if k[0] in gap and not any(
                    (c is True and not (apart.get(rn) == gk_
                                        and k[0] not in tabled_c.get(gk_, set())))
                    or c in ("decl", "align", "poza") for rn, _f, c in readers):
                got_run = key_fam[gap[k[0]]].get(k[1])
                if got_run and not any(rn == got_run for rn, _f, _c in readers):
                    readers = [*readers, (got_run, "", None)]
            case_dirs = {f for _run, f, is_case in readers if is_case is True}
            if len(case_dirs) >= 2:
                counts[A_CASES] += 1
                key = (r, *sorted(case_dirs))
                ent = pairs.setdefault(key, {"reel": r, "dirs": sorted(
                    (idx.folders.get(d) or {}).get("path") or d for d in case_dirs),
                    "pages": 0, "runs": {}})
                ent["pages"] += 1
                for run, _f, is_case in readers:
                    if is_case is True:
                        info = rs.by_name[run]
                        ent["runs"][run] = {"families": sorted(info.families),
                                            "updated": info.updated}
            elif len(readers) >= 2:
                counts[A_TWO] += 1
            elif len(readers) == 1 and readers[0][2] == "poza":
                counts[A_POZA] += 1
            elif len(readers) == 1:
                counts[A_ODYN] += 1
                if readers[0][2] is None:
                    riven += 1
                    riven_unknown += prov.get(readers[0][0]) == PROV_NEVIDOMO
                elif readers[0][2] == "decl":
                    odyn_decl += 1
                elif readers[0][2]:
                    odyn_case += 1
            elif has_text.get(k) and k in zamina:
                counts[A_ODYN] += 1
                odyn_zamina += 1
            elif has_text.get(k):
                counts[A_NONE] += 1
                none_frames.add(k[0])
                if len(none_ex) < examples:
                    none_ex.append({"reel": r, "frame": k[0], "family": k[1]})
        # кадри котушки, яких не читав ніхто (ні плівка, ні справа)
        read = {k[0] for k in has_text} | card_frames
        seen: set[Any] = set()
        for f in film_dirs:
            for name in frames_of[f]:
                rf = to_reel(idx, f, name)
                if rf[0] == r and rf[1] not in read and rf[1] not in seen:
                    seen.add(rf[1])
        for f in film_dirs:
            if f not in gone_split:
                continue
            lost = {rf[1] for rf in (to_reel(idx, f, n)
                                     for n in _rest_frames(gone_split[f], frames_of[f]))
                    if rf[0] == r and (rf[1] in none_frames or (
                        rf[1] in seen and not (rf[1] in gap and key_fam.get(gap[rf[1]]))))}
            key_ = str(gone_split[f].get("path") or f)
            gone_lossy[key_] = gone_lossy.get(key_, 0) + len(lost)
        for no in seen:
            gfam = key_fam.get(gap[no]) if no in gap else None
            if gfam:
                counts[A_ODYN] += len(gfam)
                riven += len(gfam)
                riven_unknown += sum(1 for g in gfam.values() if prov.get(g) == PROV_NEVIDOMO)
            elif no in gap:
                counts[A_OTHER] += 1
            else:
                counts[A_EMPTY] += 1
    # стор: задумане проти покладеного
    mismatch: list[dict[str, Any]] = []
    checked = sorted(film_runs | align_runs)
    stored = _store_pages(checked)
    if stored is not None:
        for run in checked:
            want = set(live_pages(run) or ())
            have = stored.get(run, set())
            if want != have:
                mismatch.append({"run": run, "live": len(want), "in_store": len(have),
                                 "extra": len(have - want), "missing": len(want - have)})
    missing_runs = journal_runs_missing(idx, rs)
    orphans = journal_runs_orphaned(idx, rs, S.raw_rows())
    # стара позначка: що `--sync` зніме, а що утримає захистом (та сама логіка)
    leg_all = sorted(n for n in film_runs | part_runs if rs.by_name[n].superseded)
    leg_reels_of = {n: _run_reels(idx, rs.by_name[n].folder or "") for n in leg_all}
    leg_strip, leg_held, _lg, _ls = _legacy_split(idx, rs, leg_all, leg_reels_of, set(reels))
    out = {
        "reels": len(reels), "film_runs": len(film_runs), "classes": counts,
        "riven_spravy": riven,
        # Сторінки плівки з текстом, сховані справжньою заявою справи, чиє читання тієї
        # самої лінії старіше за плівку (R4). Ядро їх не відкриває: лікування — даними
        # (перечитати справу чи зняти розкладку), не правилом власника.
        "sprava_starsha": {"pages": older_pages, "superseded": older_sup,
                           "film_runs": len(older_runs),
                           "pary": [{**{k: v for k, v in e.items()
                                        if k not in ("pages", "runs", "case_dirs")},
                                     "frames": len(e["pages"]),
                                     "pages": sorted(e["pages"]),
                                     "runs": sorted(e["runs"]),
                                     "case_dirs": sorted(x for x in e["case_dirs"] if x)}
                                    for e in sorted(older_pairs.values(),
                                                    key=lambda e: (-len(e["pages"]), e["key"]))]},
        "side": {"odyn_sprava": odyn_case, "skhovano_krashchym": hidden_better,
                 # з `odyn`: кадр схований декларацією `coverage`, читач має родину
                 "odyn_decl": odyn_decl, "odyn_zamina": odyn_zamina,
                 # з `riven_spravy`: читач без записаного походження (пул, `frame_NNNN`)
                 "riven_nevidomo": riven_unknown,
                 # читання справи за шифрою проміжку з ІНШОЇ котушки — не власник (N4)
                 "riven_inshyi_rolyk_prohony": riven_other},
        # Крок Б: кадри таблиць `align` і рішення (кадр × лінія моделі) — читача
        # сховано / частину сховано / живуть обидва / версію не розібрано
        "align": {"frames": al_frames, "runs": len(align_runs), **al_counts,
                  # кадри проміжку записів із живою частиною, яких немає в таблиці
                  "poza_tablytseiu": al_offtable,
                  # чому живуть обидва на кадрі таблиці (з прикладами)
                  "oba_zhyvi_chomu": al_why, "oba_zhyvi_pryklady": al_both_ex},
        "journal_runs_orphaned": orphans[:examples],
        "journal_runs_orphaned_n": len(orphans),
        "sprava_sprava": sorted(pairs.values(), key=lambda e: -e["pages"])[:examples],
        "sprava_sprava_pairs": len(pairs),
        "zhodnoho_examples": none_ex,
        "store_mismatch": len(mismatch), "store_mismatch_examples": mismatch[:examples],
        "journal_runs_missing": missing_runs[:examples],
        "journal_runs_missing_n": len(missing_runs),
        # з них — на плівках, де кадри решти «-» без читання (справжня втрата):
        # тека → скільки таких кадрів; 0 — текст тих прогонів читають інші
        "journal_runs_missing_lossy": gone_lossy,
        "legacy_superseded": len(leg_strip), "legacy_held": len(leg_held),
        "store": stored is not None, "sig": idx.sig,
        "filter": {"reel": reel, "series": series},
    }
    if not reel and not series:
        from nyshporka.utils.atomic import atomic_write_text

        with contextlib.suppress(OSError):
            atomic_write_text(_derived() / AUDIT_NAME, json.dumps(
                {**{k: out[k] for k in ("sig", "sprava_sprava_pairs", "classes",
                                        "store_mismatch", "legacy_superseded")},
                 # новіше читання плівки, сховане під старшим читанням справи
                 "sprava_starsha": {"pages": older_pages, "pary": len(older_pairs),
                                    "mapa": _starsha_mapa(older_pairs.values()),
                                    "pryklady": [f"{e['key']} ← {Path(e['path']).name}"
                                                 for e in sorted(older_pairs.values(),
                                                                 key=lambda e: -len(e["pages"]))[:5]]},
                 # набір, про який цей аудит (`health` порівнює його, а не епоху),
                 # і пари шифри проміжку, які він бачив (нові — червоний рядок)
                 "shape": shape(idx, rs), "gap_pairs": [list(p) for p in gap_pairs(idx, rs)],
                 "journal_runs_missing_lossy": gone_lossy,
                 "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")},
                ensure_ascii=False) + "\n")
    return out


#: Текст картки GSU, який OCR покалічив («CONTINUED FRC)M ANOTIHER», «CONTINUED
#: ANOTHER ROI-L»): `cardread.kind_of` такого не впізнає, а картка — та сама.
_CARD_TEXT = re.compile(r"CONT[I1L]NUED.{0,12}ANOT|ANOT\S{0,2}HER\S{0,2}R[O0C]")


def _blank_or_card(path: str) -> set[str]:
    """Кадри-кандидати детектора карток (`_cards/_ocr.jsonl`), на яких немає чого
    читати: OCR не дав жодного знака (порожній аркуш, чорне поле) або дав текст
    картки, покалічений так, що `kind_of` його не впізнав. Кандидатом кадр стає
    лише тоном (майже однорідний) чи короткими рядками прогону.

    🔴 Лише для підрахунку втрати решти плівки (`journal_runs_missing_lossy`),
    не для власників кадрів: порожній OCR рукопису не доводить."""
    from nyshporka.cases import cardread as CR

    ocr = Path(path) / _CARDS_DIR / CR.OCR_CACHE
    out: set[str] = set()
    try:
        lines = ocr.read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict) or not row.get("name"):
            continue
        en, ru = str(row.get("en") or ""), str(row.get("ru") or "")
        squeezed = re.sub(r"\s+", "", f"{en} {ru}").upper()
        if not squeezed or _CARD_TEXT.search(re.sub(r"\s+", " ", en.upper())) or "ANOTH" in squeezed:
            out.add(str(row["name"]))
    return out


def _rest_frames(rec: dict[str, Any], names: Iterable[str]) -> list[str]:
    """Кадри решти «-» журналу розбивки плівки, крім карток: шматок біля краю
    котушки до `EDGE_CARDS_MAX` кадрів, кадри, які індекс знає картками, і
    кадри-кандидати детектора без тексту чи з покаліченим текстом картки."""
    parts = list((rec.get("split_journal") or {}).get("parts") or [])
    cards = set(rec.get("cards") or []) | _blank_or_card(str(rec.get("path") or ""))
    allnames = sorted(names)
    out: list[str] = []
    for i, p in enumerate(parts):
        if str(p.get("spr") or "") != "-" or p.get("key"):
            continue
        a, b = str(p.get("first") or ""), str(p.get("last") or "")
        got = [n for n in allnames if a <= n <= b]
        if (i == 0 or i == len(parts) - 1) and len(got) <= EDGE_CARDS_MAX:
            continue
        out += [n for n in got if n not in cards]
    return out


def journal_runs_orphaned(idx: Index, rs: Runs, rows: list[dict[str, Any]]
                          ) -> list[dict[str, str]]:
    """Прогони, чия тека (`case_dir`) зникла з диска, а ключ є в журналах і
    паспортах розкладки чи склейки: дубль після зняття й перечитування —
    той самий ключ читається двічі, і один із прогонів ні до чого не прив'язаний."""
    keys: set[str] = set()
    for rec in idx.folders.values():
        for p in (rec.get("split_journal") or {}).get("parts") or []:
            keys.add(str(p.get("key") or ""))
        keys.add(str((rec.get("join_journal") or {}).get("key") or ""))
        keys |= {str(k) for k in rec.get("split_into") or []}
        keys |= {str(p.get("key") or "") for p in rec.get("joined_parts") or []}
    from nyshporka import htr_store as S

    canon = {_canon_key(k) for k in keys if k}
    base = S.case_base()
    gone: set[str] = set()
    for r in rows:
        cd = str(r.get("case_dir") or "")
        name = str(r.get("name") or "")
        info = rs.by_name.get(name)
        if not cd or info is None or info.folder is not None or info.key not in canon:
            continue
        p = Path(cd)
        if not (p if p.is_absolute() else base / p).is_dir():   # тека справді зникла
            gone.add(name)
    return [{"run": n, "key": rs.by_name[n].key} for n in sorted(gone)]


def journal_runs_missing(idx: Index, rs: Runs) -> list[dict[str, str]]:
    """Прогони, які журнали розбивки й склейки обіцяли, а на диску їх немає."""
    out: list[dict[str, str]] = []
    for rec in idx.folders.values():
        sj = rec.get("split_journal") or {}
        for run in sj.get("runs") or []:
            if run not in rs.by_name:
                out.append({"dir": rec["path"], "run": run, "journal": "split"})
        jj = rec.get("join_journal") or {}
        for run in (jj.get("runs") or {}).values():
            if run not in rs.by_name:
                out.append({"dir": rec["path"], "run": run, "journal": "join"})
    return out


#: Поля запису теки, що описують заяву на кадри (для `shape`).
_SHAPE_FIELDS = ("kind", "reel", "split_from", "join_from", "mirror")


def _audit_outdated(why: str) -> None:
    """Висновки останнього аудиту більше не про цей стан: `cases build` скаже «аудит
    застарів», а не друкуватиме класи до зміни.

    🔴 `--sync` знімає `superseded`, а набір заяв на кадри (`shape`) лишає тим самим —
    і аудит, знятий ДО нього, вважався свіжим: `cases build` показував «тексту без
    живого читання 24» і радив прийняти це базою (`--baseline`), хоча після `--sync`
    таких кадрів 0 (репетиція оновлення 0.52 → 0.53, 09.12)."""
    from nyshporka.utils.atomic import atomic_write_text

    path = _derived() / AUDIT_NAME
    last = _read_json(path)
    if not last:
        return
    last.update(sig=None, shape=None, outdated_by=why)
    with contextlib.suppress(OSError):
        atomic_write_text(path, json.dumps(last, ensure_ascii=False) + "\n")


def shape(idx: Index, rs: Runs) -> str:
    """Відбиток НАБОРУ, від якого залежать висновки аудиту: заяви тек на кадри
    (плівки й їхні котушки, частини, склейки, досилки) і декларації. Епоха
    (`sig`) змінюється від кожного торкання — розкладки іншого фонду,
    перейменування, `--sync`; цей відбиток — лише коли змінився сам набір.
    Імена прогонів сюди НЕ входять (рецензія кроку Б, п. 4): новий прогін
    плівки на відомій теці — щоденна подія, і «аудит про іншу епоху» на кожен
    такий вчив би ігнорувати червоний рядок; нова тека плівки (нова котушка) —
    нова заява, вона рядок запалює."""
    del rs
    claims = []
    for real in sorted(idx.folders):
        rec = idx.folders[real]
        if rec.get("kind") in (KIND_CASE, KIND_REELCASE, KIND_FILM):
            claims.append([real, _fields(rec, _SHAPE_FIELDS)])
    payload = [claims, idx.reels.get("coverage") or [], idx.reels.get("mirrors") or []]
    return hashlib.blake2b(json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
                           .encode("utf-8"), digest_size=8).hexdigest()


def gap_pairs(idx: Index, rs: Runs) -> list[tuple[str, str]]:
    """(котушка, ключ), де шифра проміжку плівки (рядок карти карток, група
    каталогу FS з однією справою) чи частина без власного прогону веде до
    живого читання справи деінде, а декларації `coverage` на цю пару немає —
    та сама логіка, що `_gap_held`, але без обходу кадрів (лише записи індексу:
    позиції кадрів для «чи є пара» не потрібні). Для червоного рядка `cases
    build`: пара, якої не було в останньому аудиті, — нова невирішена пара з
    іншої зйомки (дубль у пошуку), про яку ще ніхто не питав."""
    from nyshporka.cases import cardread as CR

    declared = {(f"DGS:{c.get('dgs')}", _canon_key(str(c.get("key") or "")))
                for c in idx.reels.get("coverage") or []}
    keys_of: dict[str, set[str]] = {}
    for rec in idx.folders.values():
        if rec.get("kind") != KIND_FILM:
            continue
        reel = str(rec.get("reel_key") or "")
        if not reel:
            continue
        got = keys_of.setdefault(reel, set())
        repo = str(rec.get("repo") or "") or str(rec.get("shifra") or "").split(" ")[0]
        if not repo:
            continue
        for row in rec.get("map") or []:
            spr = str(row.get("spr") or "")
            if _SPR_RE.fullmatch(spr):
                got.add(_canon_key(f"{repo} {spr}"))
        if rec.get("shift"):
            # каталог у паспорті — тієї плівки, яку качали зі зсувом
            got = keys_of.setdefault(str(rec["shift"]["reel"]), set())
        for g in rec.get("catalog") or []:
            refs = CR.parse_group_ref(str(g.get("ref") or ""))
            if len(refs) == 1:
                got.add(_canon_key(f"{repo} {refs[0][0]}"))
    for reel in list(keys_of):
        for c in _reel_claimants(idx, reel):
            if (idx.folders.get(c) or {}).get("kind") == KIND_FILM or any(
                    not rs.by_name[n].superseded for n in rs.by_folder.get(c, [])):
                continue
            ck = _canon_key(_PART_TAIL.sub("", str((idx.folders.get(c) or {}).get("shifra")
                                                   or "")).strip())
            if ck:
                keys_of[reel].add(ck)
    out: list[tuple[str, str]] = []
    for reel in sorted(keys_of):
        here: set[str] | None = None
        for gk in sorted(keys_of[reel]):
            if (reel, gk) in declared or not rs.by_key.get(gk):
                continue
            if here is None:
                here = set(idx.by_reel.get(reel, [])) | _reel_claimants(idx, reel)
            if any(not rs.by_name[n].superseded and rs.by_name[n].folder not in here
                   and _provenance(idx, rs, n, reel) != PROV_INSHYI
                   for n in rs.by_key.get(gk, [])):
                out.append((reel, gk))
    return out


def health(*, verify: bool = False) -> dict[str, Any]:
    """Дешевий стан для `cases build`: розходження стору зі штампами прогонів
    плівок, обіцяні журналами прогони, яких немає, і з останнього аудиту — пари
    «справа + справа», дублі й текст без живого читання (якщо аудит ще про цей
    НАБІР прогонів плівок і заяв — `shape`); інакше — ознака «аудит застарів».
    Ще — нові пари шифри проміжку без декларації (`gap_pairs`), яких аудит не
    бачив.

    `verify` — спершу звірити індекс із диском (`verify_index`): паспорт,
    переписаний поза ядром, інакше лишився б невидимим до наступної епохи.
    Коштує обхід тек зі `stat` (~10 с на живому, 16,9 тис. тек)."""
    from nyshporka.search import decode as D
    from nyshporka.search import store as ST

    out_v: list[str] = verify_index() if verify else []
    idx = index()
    rs = runs(idx)
    film_l, parts_l = _hidable(idx, rs)
    film = sorted(set(film_l) | set(parts_l))
    out: dict[str, Any] = {"film_runs": len(film_l), "joined_case_runs": len(parts_l)}
    # побиті декларації облік терпить як порожні — тож мовчати про них не можна
    if bad := reels_problem():
        out["reels_unreadable"] = bad
    if verify:
        out["folders_changed_outside"] = len(out_v)
    if ST.exists() and film:
        conn = ST.connect(readonly=True)
        try:
            known = ST.stamps(conn)
        finally:
            conn.close()
        now = D.stamps_of(film)
        # 🔴 Прогін із позначкою `superseded` (утриманий `--sync`) пошук не бере
        # (`htr_store._list_cases`), а `nysh text index` не переписує: рядок про
        # нього не знімався б нічим і вчив би ігнорувати тривогу (07.12.2026:
        # 39 утриманих прогонів після міграції).
        stale = [r for r in film
                 if not rs.by_name[r].superseded
                 and now.get(r) and o_part(known.get(r, "")) != o_part(now[r])
                 and (r in known or (live_pages(r) or frozenset()))]
        out["o_stale"] = len(stale)
        out["o_stale_examples"] = stale[:5]
    miss = journal_runs_missing(idx, rs)
    last = _read_json(_derived() / AUDIT_NAME)
    classes: dict[str, Any] = last["classes"] if isinstance(last.get("classes"), dict) else {}
    fresh = bool(last) and (last.get("sig") == idx.sig
                            or bool(last.get("shape") and last.get("shape") == shape(idx, rs)))
    # Прогін, обіцяний журналом розбивки, без втрати: свіжий аудит бачив, що
    # кадри решти «-» його плівки читає хтось інший (12.12.2026: 134 прибрані
    # прогони 44 плівок кричали червоним, хоч без читання — лише картки).
    lossy = last.get("journal_runs_missing_lossy") if fresh else None
    quiet = [m for m in miss if isinstance(lossy, dict) and m["journal"] == "split"
             and lossy.get(m["dir"]) == 0]
    loud = [m for m in miss if m not in quiet]
    out["journal_runs_missing"] = len(loud)
    out["journal_runs_missing_examples"] = [m["run"] for m in loud[:5]]
    out["journal_runs_missing_quiet"] = len(quiet)
    if fresh:
        out["audit"] = "fresh"
        out["sprava_sprava_pairs"] = int(last.get("sprava_sprava_pairs") or 0)
        rst = last.get("sprava_starsha")
        st: dict[str, Any] = rst if isinstance(rst, dict) else {}
        out["sprava_starsha"] = int(st.get("pages") or 0)
        out["sprava_starsha_pary"] = int(st.get("pary") or 0)
        out["sprava_starsha_pryklady"] = list(st.get("pryklady") or [])
        out["dva_plius"] = int(classes.get(A_TWO) or 0)
        out["zhodnoho_tekst_ye"] = int(classes.get(A_NONE) or 0)
        out[A_POZA] = int(classes.get(A_POZA) or 0)
        # База (прийнята людиною): червоний рядок — лише приріст понад неї
        base = _read_json(_derived() / BASELINE_NAME)
        bst, mapa = base.get("sprava_starsha"), st.get("mapa")
        if isinstance(bst, dict) and isinstance(mapa, dict):
            # Пари, прийняті базою, мовчать, доки схованих сторінок не побільшало;
            # нова пара чи приріст — червоний рядок про них самих.
            nove = {p: int(n or 0) for p, n in mapa.items() if int(n or 0) > int(bst.get(p) or 0)}
            out["sprava_starsha"] = sum(nove.values())
            out["sprava_starsha_pary"] = len(nove)
            out["sprava_starsha_pryklady"] = [p for p, _n in sorted(nove.items(),
                                                                     key=lambda x: -x[1])[:5]]
            out["sprava_starsha_baza"] = len(mapa) - len(nove)
            out["sprava_starsha_baza_at"] = str(base.get("at") or "")
        bcl = base.get("classes") if isinstance(base.get("classes"), dict) else None
        if bcl is not None:
            out["baseline_at"] = str(base.get("at") or "")
            out["dva_plius_new"] = max(0, out["dva_plius"] - int(bcl.get(A_TWO) or 0))
            out["zhodnoho_new"] = max(0, out["zhodnoho_tekst_ye"] - int(bcl.get(A_NONE) or 0))
        else:
            out["baseline_at"] = None
    else:
        # Аудит про інший набір прогонів плівок чи заяв (або його не було, а
        # плівки є): його числа вже нічого не кажуть — і мовчати не можна.
        out["audit"] = "stale" if last else ("none" if film else "fresh")
        out["audit_at"] = str(last.get("at") or "")
        out["sprava_sprava_pairs"] = None
    if last.get("gap_pairs") is not None:
        seen_gap = {(str(a), str(b)) for a, b in last.get("gap_pairs") or []}
        new = [p for p in gap_pairs(idx, rs) if p not in seen_gap]
        out["gap_new"] = len(new)
        out["gap_new_examples"] = [f"{a.removeprefix('DGS:')} ↔ {b}" for a, b in new[:5]]
    # Стара позначка: тривожить лише те, що `--sync` справді зніме; утримане
    # захистом (`held_gap`, `held_same_key`) — довідкою з причиною, без поради.
    legacy_all = [n for n in film if rs.by_name[n].superseded]
    if legacy_all:
        reels = set(_reels_of(idx))
        reels_of = {n: _run_reels(idx, rs.by_name[n].folder or "") for n in legacy_all}
        legacy_all = [n for n in legacy_all if reels_of[n] & reels]
        strip, held, _gap, _same = _legacy_split(idx, rs, legacy_all, reels_of, reels)
    else:
        strip, held = [], []
    out["legacy_superseded"] = len(strip)
    out["legacy_superseded_examples"] = strip[:5]
    out["legacy_held"] = len(held)
    why: dict[str, int] = {}
    for h_ in held:
        why[h_["reason"]] = why.get(h_["reason"], 0) + 1
    out["legacy_held_why"] = why
    return out


#: хвіст шифри теки-шматка: «(частина A)», «(ч. 2)», «ч.2»
_PART_TAIL = re.compile(r"\s*(?:\(\s*(?:частина|част\.|ч\.)\s*[^)]*\)|,?\s+ч\.\s*\d+[A-Za-zА-Яа-я]?)\s*$",
                        re.IGNORECASE)


def _gap_held(idx: Index, rs: Runs, reels: set[str]) -> list[dict[str, Any]]:
    """Пари (котушка, ключ) для `--sync`: шифра проміжку плівки (чи частина
    розкладки без власного прогону) веде до читання справи деінде (будь-якої
    повноти, не з іншого ролика), а декларації `coverage` на цю пару немає. Зняття `superseded` повернуло б у пошук
    читання плівки поруч із читанням справи — дубль (30 пар пропозиції
    `reels_proposal.json`, ≈9,1 тис. кадрів, рецензія 2)."""
    declared = {(f"DGS:{c.get('dgs')}", _canon_key(str(c.get("key") or "")))
                for c in idx.reels.get("coverage") or []}
    out: list[dict[str, Any]] = []
    for r in sorted(reels):
        film_dirs = [f for f in idx.by_reel.get(r, [])
                     if (idx.folders.get(f) or {}).get("kind") == KIND_FILM]
        here = set(idx.by_reel.get(r, [])) | _reel_claimants(idx, r)
        frames: dict[str, set[Any]] = {}
        for f in film_dirs:
            for name, gk in _gap_keys(idx, f, _frame_names(f)).items():
                rf = to_reel(idx, f, name)
                if rf[0] == r:
                    frames.setdefault(gk, set()).add(rf[1])
        # Частина (заявник) без власного прогону, чию справу живо читано деінде
        # (прийнята з пулу, інша зйомка): кадри частини пошук бере з плівки, і
        # після зняття позначки — ще й з того читання (пари `coverage`, знайдені
        # текстом: шифри проміжку на плівці немає).
        for c in sorted(_reel_claimants(idx, r) - set(film_dirs)):
            crec = idx.folders.get(c) or {}
            if any(not rs.by_name[n].superseded for n in rs.by_folder.get(c, [])):
                continue
            ck = _canon_key(_PART_TAIL.sub("", str(crec.get("shifra") or "")).strip())
            if not ck:
                continue
            for name in _frame_names(c):
                got = claim_of(idx, c, name)
                if got is not None and got[0] == r:
                    frames.setdefault(ck, set()).add(got[1])
        for gk, nos in sorted(frames.items()):
            if (r, gk) in declared:
                continue
            readers = sorted(n for n in rs.by_key.get(gk, [])
                             if not rs.by_name[n].superseded and rs.by_name[n].folder not in here
                             and _provenance(idx, rs, n, r) != PROV_INSHYI)
            if readers:
                out.append({"reel": r, "key": gk, "frames": len(nos), "readers": readers})
    return out


def _elsewhere(idx: Index, folder: str | None, own: str | None, reels: set[str]) -> bool:
    """Читання в іншій теці, що не лежить на котушках `reels` (прогін пулу — деінде)."""
    return folder != own and not (folder and _run_reels(idx, folder) & reels)


def _same_key_held(idx: Index, rs: Runs, cand: list[str]) -> list[dict[str, Any]]:
    """Прогони тек для `--sync`, під чиїм ключем (шифра теки без хвоста
    «(частина X)» чи «ч.N») є живе читання в іншій теці не на цій котушці:
    зняття `superseded` дало б дві книги під тим самим ключем
    (`cdiak_127/127-1012-1351_f005681794`, `127-1012-1071_a`, координатор 07.12).
    Це та сама справа з іншої зйомки АБО інші сторінки під тим самим номером
    (рецензія 3: 7 з 8 тек `anrm_211` — інші сторінки): вирішує звірка, не ядро.

    Крок Б: пара (котушка, ключ) з таблицею `align` — звірку зроблено, сторінки
    розводить облік власників посторінково, тож прогін не утримується."""
    out: list[dict[str, Any]] = []
    aligned = {(rec.reel, _canon_key(rec.key)) for rec in _align_recs(idx) if rec.table}
    for n in cand:
        info = rs.by_name[n]
        rec = idx.folders.get(info.folder or "") or {}
        shifra = _PART_TAIL.sub("", str(rec.get("shifra") or "")).strip()
        if not shifra:
            continue
        key = _canon_key(shifra)
        mine = _run_reels(idx, info.folder or "")
        if any((r, key) in aligned for r in mine):
            continue
        readers = sorted(m for m in rs.by_key.get(key, [])
                         if not rs.by_name[m].superseded
                         and _elsewhere(idx, rs.by_name[m].folder, info.folder, mine))
        if readers:
            out.append({"run": n, "dir": rec.get("path") or info.folder, "key": key,
                        "frames": len(_pages(n)), "readers": readers})
    return out


def _legacy_split(idx: Index, rs: Runs, legacy: list[str], reels_of: dict[str, set[str]],
                  reels: set[str], *, with_gap_readers: bool = False,
                  with_same_key: bool = False,
                  ) -> tuple[list[str], list[dict[str, Any]], list[dict[str, Any]],
                             list[dict[str, Any]]]:
    """Прогони зі старою позначкою `superseded` → (що `--sync` зніме, утримані з
    причиною, пари `held_gap`, записи `held_same_key`). Одна логіка для `sync` і
    `health`: тривога `cases build` мусить лічити лише те, що прибере її ж порада
    (12.12.2026: 52 утримані прогони кричали «перехід» після кожного `--sync`)."""
    # Лише котушки, де `--sync` справді щось зніме: решта вже живі.
    gap = [] if with_gap_readers or not legacy else _gap_held(
        idx, rs, reels & set().union(*(reels_of[n] for n in legacy)))
    gap_reels = {g["reel"] for g in gap}
    held: list[dict[str, Any]] = [
        {"run": n, "reason": "held_gap", "reels": sorted(reels_of[n] & gap_reels)}
        for n in legacy if reels_of[n] & gap_reels]
    legacy = [n for n in legacy if not reels_of[n] & gap_reels]
    same = [] if with_same_key else _same_key_held(idx, rs, legacy)
    same_runs = {s["run"] for s in same}
    held += [{"run": s["run"], "reason": "held_same_key", "key": s["key"],
              "readers": s["readers"]} for s in same]
    legacy = [n for n in legacy if n not in same_runs]
    return legacy, held, gap, same


def sync(*, reel: str = "", series: str = "", dry_run: bool = False,
         with_gap_readers: bool = False, with_same_key: bool = False,
         exclude_reels: Iterable[str] = ()) -> dict[str, Any]:
    """Перевести облік на власників: зняти застарілий `superseded` з прогонів
    плівок, торкнути епоху й переписати прогони плівок у стор цілими.

    🔴 Декларації дзеркал (`--declare`) — ДО цього кроку: зняття позначки без
    них воскресило б читання MF поруч із DGS.
    🔴 Типово пропускає (і друкує переліком з числом кадрів):
    - котушки, де шифра проміжку веде до читання справи деінде без декларації
      `coverage` (`held_gap`; обхід — `with_gap_readers`);
    - прогони тек, під чиїм ключем є живе читання в іншій теці не на цій
      котушці (`held_same_key`; обхід — `with_same_key`).
    `exclude_reels` — котушки, яких не чіпати зовсім (поки не вирішено їхні
    дані): прогін, що стоїть на такій котушці хоч одним кадром, лишається як є."""
    from nyshporka import htr_store as S
    from nyshporka.cloud.verify import META_NAME

    idx = index(fresh=True)
    rs = runs(idx)
    reels = set(_reels_of(idx, reel=reel, series=series))
    excluded: set[str] = set()
    for x in exclude_reels:
        got = set(_reels_of(idx, reel=x))
        if not got:
            raise OwnersError(f"--exclude-reel «{x}»: такої котушки з читанням плівки немає")
        excluded |= got
    reels -= excluded
    film_l, parts_l = _hidable(idx, rs)
    # прогони плівок і зведених справ (частин, які забрала склейка) цих котушок
    film = sorted(n for n in set(film_l) | set(parts_l)
                  if _run_reels(idx, rs.by_name[n].folder or "") & reels
                  and not _run_reels(idx, rs.by_name[n].folder or "") & excluded)
    reels_of = {n: _run_reels(idx, rs.by_name[n].folder or "") for n in film}
    legacy, held, gap, same = _legacy_split(
        idx, rs, [n for n in film if rs.by_name[n].superseded], reels_of, reels,
        with_gap_readers=with_gap_readers, with_same_key=with_same_key)
    # утримані прогони лишаються як є: ні зняття позначки, ні переписування
    film = [n for n in film if not (rs.by_name[n].superseded and n not in legacy)]
    out: dict[str, Any] = {"dry_run": dry_run, "reels": len(reels), "film_runs": len(film),
                           "excluded_reels": sorted(excluded),
                           "superseded_stripped": len(legacy), "indexed": 0,
                           "examples": legacy[:10],
                           # повні переліки (`--json`): з чого знімається позначка й що
                           # утримано з причиною; у звичайному виводі — 10 прикладів
                           "stripped": legacy, "held": held,
                           "held_gap": gap, "held_gap_frames": sum(g["frames"] for g in gap),
                           "held_same_key": same,
                           "held_same_key_frames": sum(s["frames"] for s in same)}
    if dry_run:
        aligned = _align_on(idx, rs, reels, film)
        stored = _store_pages(film + aligned)
        if stored is not None:
            out["store_rewrite"] = sum(
                1 for n in film + aligned
                if set(stored.get(n, set())) != set(live_pages(n) or ()) or n in legacy)
        return out
    for run in legacy:
        f = S.htr_root() / run / META_NAME
        m = _read_json(f)
        if m.pop("superseded", None) is not None:
            from nyshporka.utils.atomic import atomic_write_text

            atomic_write_text(f, json.dumps(m, ensure_ascii=False, indent=1) + "\n")
    touch("owners --sync", folders=[])
    if legacy:
        _audit_outdated("owners --sync")
    S._RUNS_CACHE = None
    S._META_MEMO.clear()
    from nyshporka.search import store as ST

    # крок Б: читачі й частини таблиць `align` цих котушок — їхні сховані сторінки
    # залежать від позначок, щойно знятих, і від декларації (`--declare` стор не
    # переписує), тож стор переписує й їх (за свіжим індексом після `touch`)
    idx2 = index()
    film = film + _align_on(idx2, runs(idx2), reels, film)
    if ST.exists() and film:
        # Лише застарілі (штамп разом із `|o:` не той, що в сторі): повтор
        # `--sync` після обриву не переписує вже покладене (рецензія 07.12).
        from nyshporka.search import decode as D

        conn = ST.connect(readonly=True)
        try:
            known = ST.stamps(conn)
        finally:
            conn.close()
        now = D.stamps_of(film)
        stale = [n for n in film if not now.get(n) or known.get(n) != now[n]]
        out["fresh"] = len(film) - len(stale)
        out["indexed"] = sum(1 for _ in ST.ensure_all(stale, optimize=False)) if stale else 0
    return out


def _align_on(idx: Index, rs: Runs, reels: set[str], have: list[str]) -> list[str]:
    """Прогони записів `align` (читачі й частини) на котушках `reels`, яких
    немає в `have`."""
    seen = set(have)
    return sorted(n for n, rr in _align_roles(idx, rs).items() if rr & reels and n not in seen)


def _held(r: _Reel, rs: Runs, no: Any, fam: str, voice: tuple[str, int | None]) -> bool:
    """Чи кадр (родина) несе сторінка справи з непорожнім `.txt` того самого голосу
    — тієї самої лінії й не старшої версії (`--drop-run`, рецензія 2, N2).

    Різні лінії однієї родини, нерозібрана версія, порожня сторінка — ні.
    Покриття з декларації (`coverage`) сюди не входить: без зсуву кадрів не
    довести, що читач має текст саме цього кадру."""
    from nyshporka import htr_store as S

    root = S.htr_root()
    for c, stem in r.case_runs.get(no, []):
        try:
            if (root / c / f"{stem}.txt").stat().st_size <= 0:
                continue
        except OSError:
            continue
        info = rs.by_name.get(c)
        if info is not None and fam in info.families and not_older(info.voice, voice):
            return True
    return False


def _is_align_reader(run: str, idx: Index, rs: Runs) -> bool:
    """Чи прогін — читач запису `align` (не частина під ключем на котушці)."""
    for reel in _align_roles(idx, rs).get(run, set()):
        for rec in _align_recs(idx):
            if rec.reel == reel and run in _align_runs(rec, idx, rs)[0]:
                return True
    return False


def _drop_reader(run: str, *, dry_run: bool) -> dict[str, Any]:
    """Зняти прогін читача кроку Б — лише коли КОЖНУ його сторінку сховала
    новіша не бідніша сторінка частини тієї самої лінії під ключем справи на
    кадрі таблиці `align` (той самий доказ, що ховає сторінку). Сторінка поза
    таблицею, захищена сховищем сторінок чи рівна за версією — відмова."""
    from nyshporka import htr_store as S

    forget()
    live = live_pages(run)
    if live is None:
        raise OwnersError(f"облік власників не знає «{run}» — нічого не знімаю")
    if live:
        raise OwnersError(
            f"у читача «{run}» живих сторінок {len(live)} (напр. «{sorted(live)[0]}»): їх "
            f"не замінила новіша не бідніша сторінка тієї самої лінії під ключем справи "
            f"(поза таблицею align, рівна версія, бідніша плівка чи запис сховища сторінок)")
    d = S._case_dir(run)
    pages = _txt_stems(d) | {stem_of(p) for p in _pages(run)}
    out = {"run": run, "dry_run": dry_run, "pages": len(pages), "reader": True,
           "warning": "текст читача зникне з диска; його сторінки вже замінено частиною "
                      "під ключем справи"}
    if dry_run:
        return out
    from nyshporka.cases import split as SPL

    out["store"] = SPL._drop_from_store([run])
    if d is not None:
        shutil.rmtree(d)
    touch(f"owners --drop-run {run}", folders=[])
    SPL._forget_caches()
    return out


def drop_run(run: str, *, dry_run: bool = False) -> dict[str, Any]:
    """Прибрати прогін плівки з диска й стору — лише коли він нічого не несе.

    Відмова, поки в прогоні є живі сторінки, і поки хоч одна його сторінка з
    текстом (крім карток) не має читання справи, що існує. 🔴 `undo` розбивки
    чи склейки цього тексту потім не поверне."""
    from nyshporka import htr_store as S

    idx = index(fresh=True)
    rs = runs(idx)
    info = rs.by_name.get(run)
    if info is None:
        raise OwnersError(f"прогону «{run}» немає")
    rec = idx.folders.get(info.folder or "") or {}
    if rec.get("kind") != KIND_FILM:
        if _is_align_reader(run, idx, rs):
            return _drop_reader(run, dry_run=dry_run)
        raise OwnersError(f"«{run}» — не читання плівки: прогони справ так не знімаються")
    if info.superseded:
        raise OwnersError(f"«{run}» ще має застарілу позначку superseded — спершу "
                          f"nysh cases owners --sync, потім знімати")
    forget()
    live = live_pages(run)
    if live is None:
        raise OwnersError(f"облік власників не знає «{run}» — нічого не знімаю")
    if live:
        raise OwnersError(f"у «{run}» живих сторінок {len(live)} (напр. «{sorted(live)[0]}»): "
                          f"їх не несе жодна справа")
    cache: dict[str, _Reel] = {}
    cards = set(rec.get("cards") or [])
    bare: list[str] = []
    d = S._case_dir(run)
    texts = {t.stem for t in d.glob("*.txt")} if d is not None else set()
    by_stem = {stem_of(p): p for p in _pages(run)}
    for stem in sorted(texts | set(by_stem)):
        page = by_stem.get(stem, stem)
        if page in cards:
            continue
        rf = to_reel(idx, info.folder or "", page)
        if rf[0] not in cache:
            cache[rf[0]] = _compute_reel(rf[0], idx, rs)
        r = cache[rf[0]]
        if not all(_held(r, rs, rf[1], v, info.voice) for v in info.families):
            bare.append(stem)
    if bare:
        raise OwnersError(
            f"{len(bare)} сторінок «{run}» не мають читання справи з непорожнім текстом "
            f"тієї самої лінії моделі й не старшої версії ({info.voice[0]} "
            f"v{info.voice[1] if info.voice[1] is not None else '?'}; напр. «{bare[0]}»): "
            f"зняття стерло б новіше чи єдине читання. Декларація покриття без зсуву "
            f"доказом не є")
    out = {"run": run, "dry_run": dry_run, "pages": len(texts | set(by_stem)),
           "warning": "зняття розбивки чи склейки цього тексту вже не поверне"}
    if dry_run:
        return out
    from nyshporka.cases import split as SPL

    out["store"] = SPL._drop_from_store([run])
    if d is not None:
        shutil.rmtree(d)
    touch(f"owners --drop-run {run}", folders=[])
    SPL._forget_caches()
    return out
