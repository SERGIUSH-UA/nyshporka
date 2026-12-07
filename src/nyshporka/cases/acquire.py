"""📥 Покласти завантажене в теку справи — з паспортом і перевірками.

🔴 Навіщо окремий модуль, коли є `nysh get`. Той віддає файли в довільну теку й
на цьому закінчує. Справа ж мусить стати облікованою: без `meta.json` вона
невидима для бібліотеки, а отже для всього далі — прогін по ній ляже «нічиїм»,
і знайти його потім не буде як.

Досі це робив зовнішній скрипт, і пакет запускав його підпроцесом за шляхом
усередині робочого простору. Тобто публічний пакет залежав від приватного
репозиторію за файловим шляхом: на чужій машині тієї теки немає, і команда
падала з «файл не знайдено» — виглядала поламаною, а не відсутньою.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from nyshporka.sources.base import ProgressFn


class AcquireError(RuntimeError):
    """Класти не можна, і причина сформульована для людини."""


@dataclass
class Acquired:
    """Що саме лягло в теку справи."""

    case_dir: Path
    files: list[dict[str, Any]] = field(default_factory=list)
    skipped: int = 0

    @property
    def pages(self) -> int:
        return sum(int(f.get("pagecount") or 0) for f in self.files)

    @property
    def bytes(self) -> int:
        return sum(int(f.get("size") or 0) for f in self.files)


def sha256_of(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while block := fh.read(chunk):
            h.update(block)
    return h.hexdigest()


def page_count(path: Path) -> int:
    """Скільки сторінок у PDF — з файла, а не з обіцянки каталогу.

    Рахується тим самим читачем, що й усюди в пакеті (`pypdfium2`): тягнути
    заради одного числа важчу бібліотеку немає підстав.
    """
    if path.suffix.lower() != ".pdf":
        return 0
    from nyshporka.htr.pdfpage import page_counts

    try:
        return page_counts([path])[0]
    except Exception:
        return 0


def guard_inventory(case_dir: Path, opys: str) -> None:
    """🔴 Тека справи належить одному опису, і це не формальність.

    Номери справ між описами повторюються: у ДАВіО ф.904 «спр.33» є і в описі
    30, і в описі 24. Якщо покласти другу поверх першої, тека виглядатиме
    справною — файли на місці, паспорт на місці, — а насправді в ній лежатимуть
    дві різні справи під однією шифрою. Помітять це не тоді, коли клали, а коли
    шукатимуть у ній запис і не знайдуть.
    """
    meta_path = case_dir / "meta.json"
    if not meta_path.is_file():
        return
    try:
        was = str(json.loads(meta_path.read_text(encoding="utf-8")).get("inv") or "")
    except (OSError, ValueError):
        return
    if was and was != str(opys):
        raise AcquireError(
            f"у теці {case_dir.name} уже лежить справа опису {was}, а кладеться "
            f"опис {opys}. Номери справ між описами повторюються, тож це різні "
            f"справи — покладіть нову в окрему теку або приберіть стару.")


def patch_meta(case_dir: Path, patch: dict[str, Any]) -> Path:
    """Дописати поля в паспорт теки. Доповнює наявний, а не заміщає його.

    ⚠ Заміщення стерло б те, що дописала людина (нотатку про звірку шифри,
    власний заголовок), — а дізналась би вона про це, лише не знайшовши їх.
    """
    from nyshporka.utils.atomic import read_json, write_json

    path = case_dir / "meta.json"
    # 🔴 Побитий паспорт — виняток, а не `{}`: інакше наступний запис затирав
    # би нотатки людини, які в обрізаному файлі ще читаються очима. Запис —
    # атомарний, щоб Ctrl+C посеред нього такого файла й не лишав.
    fresh = not path.is_file() and not (case_dir / "_source.json").is_file()
    got = read_json(path, default={})
    meta: dict[str, Any] = dict(got) if isinstance(got, dict) else {}
    meta.update(patch)
    # 🔒 Новий паспорт у проєкті-замовленні — приватний одразу, як і в
    # `case register`: справу клієнта завантажувач створює частіше, ніж людина
    # реєструє руками, і позначка лише в одному вході не діяла б.
    if fresh and "private" not in patch:
        from nyshporka.cases import privacy

        try:
            if privacy.project_default():
                meta[privacy.FIELD] = True
        except Exception:
            pass  # простір не резолвиться — проєкту немає, то й позначки
    case_dir.mkdir(parents=True, exist_ok=True)
    write_json(path, meta)
    return path


def provenance(*, source: str, ref: str = "", url: str = "",
               promised: int | None = None, got: int | None = None,
               why: str = "") -> dict[str, Any]:
    """Звідки, коли, чим і чи повно — те, чого в теці не було ніколи.

    🔴 Тека кадрів без цього — тека невідомого походження. Джерело, адресу,
    час і звірку «обіцяно / взято» знає рівно та мить, коли качали: маніфест
    друкувався на екран і гинув разом із сесією, а наступна сесія бачила лише
    пікселі й мусила вгадувати, звідки вони й чи всі.

    🔴 `why` не виводиться нізвідки й не лежить у метаданих архіву за
    визначенням: причину взяття знає тільки той, хто качав. Тека переїжджає між
    дисками й потрапляє до колег — причина мусить їхати з нею.
    """
    from nyshporka import __version__

    # 🔴 Адреса, прочитана з файла з кінцями рядків Windows, несе `\r`: джерело
    # його прощає, а паспорт зберігав — і наступний запит за `fetched_ref`
    # Commons відкидав як «недопустимі символи в назві» (23 паспорти, 05.10.2026).
    out: dict[str, Any] = {
        "fetched": datetime.now(UTC).isoformat(timespec="seconds"),
        "fetched_by": f"nyshporka/{__version__}",
        "fetched_from": source, "fetched_ref": ref.strip()}
    if url:
        out["fetched_url"] = url
    if promised is not None:
        out["frames_promised"] = promised
    if got is not None:
        out["frames_got"] = got
    if promised is not None and got is not None:
        # Приймач повноти лягає в паспорт числом, а не словом: «40 з 300» і
        # «40 з 40» на екрані виглядають однаково успішно.
        out["complete"] = promised == got
    if why:
        out["why"] = why
    return out


#: Скільки збоїв завантаження класти в паспорт поіменно. Решта — числом.
FETCH_ERRORS_KEPT = 50
_KADR = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".pdf", ".djvu")


def frame_files(case_dir: Path, dest: Path, *, source: str = "") -> list[dict[str, Any]]:
    """Файли кадрів у `dest` — шляхом від теки справи, з розміром і `sha256`.

    Порядок — за іменем: саме так його бачать раннер і пакувальник.

    `n` — номер кадру у справі, `src` — id того самого кадру в джерелі; обидва
    лише там, де ім'я їх несе (`core.framename`). 🔴 Окремими полями, бо це
    різні числа: «кадр 37» і «кадр 351120 на сайті архіву» — і ще третє,
    `pagecount`: кадр не дорівнює сторінці PDF, а сторінка — аркушу справи.
    """
    from nyshporka.core import framename

    out: list[dict[str, Any]] = []
    for p in sorted(dest.iterdir()) if dest.is_dir() else []:
        if not p.is_file() or p.suffix.lower() not in _KADR:
            continue
        rel = p.relative_to(case_dir).as_posix() if p.is_relative_to(case_dir) else p.name
        many = p.suffix.lower() in (".pdf", ".djvu")
        row: dict[str, Any] = {"file": rel, "pagecount": page_count(p) if many else 1,
                               "size": p.stat().st_size, "sha256": sha256_of(p)}
        kadr = framename.parse(p.name, source)
        if kadr.n is not None:
            row["n"] = kadr.n
        if kadr.src:
            row["src"] = kadr.src
        out.append(row)
    return out


def record_fetch(case_dir: Path, res: Any, *, source: str, ref: str, url: str = "",
                 want: int | None = None, why: str = "",
                 extra: dict[str, Any] | None = None,
                 shifra_from_title: bool = True) -> Any:
    """Один паспорт завантаження для всіх входів: `nysh get`, `cases take`, демон.

    🔴 Доти кожен вхід писав своє: `nysh get` — «обіцяно / взято» без хешів і
    збоїв, `cases take` — хеші без знаменника, а при збої не писав нічого,
    демон — нічого взагалі. Повнота теки залежала від того, якою командою її
    качали, а частково взяті кадри лишались без жодного паспорта (звіт
    користувача 29.09.2026).

    🔴 Пишеться ДО рішення «успіх чи збій»: неповна тека з паспортом, що
    каже «неповна, ось збої», — корисна; без паспорта — невідомого походження.

    Повертає вердикт `completeness`, щоб викликач вирішив сам.

    `shifra_from_title=False` — шифру знає викликач (`cases take` бере її з
    реєстру опису й пише `write_meta`), і розбір назви файла не потрібен.
    """
    from nyshporka.sources.base import completeness

    verdict = completeness(res, want)
    passport = provenance(source=source, ref=ref, url=url, promised=want,
                          got=verdict.got, why=why)
    passport.update({
        # «повна» — лише коли число зійшлося І джерело не звітувало збоїв
        "complete": verdict.state == "complete" and not res.errors,
        "fetch_state": verdict.state,
        "frames_new": res.frames, "frames_reused": res.skipped,
        "fetch_errors": list(res.errors[:FETCH_ERRORS_KEPT]),
        "fetch_errors_n": len(res.errors),
        # Причина → скільки кадрів: «хост лежить» і «кадрів там немає» — різні
        # відповіді на «чому тека неповна».
        "fetch_causes": dict(getattr(res, "causes", None) or {}),
        "files": frame_files(case_dir, Path(res.dest), source=source),
    })
    # 🔴 Шифра з назви файла — щоб бібліотека прив'язала теку до справи без
    # дописування руками. ОДИН рядок `shifra` (саме його читає бібліотека,
    # `library._sidecar_case`), і лише в теку, де шифри немає ЗОВСІМ: часткова
    # шифра людини чи `cases take` + решта з назви файла складали б справу з
    # двох різних (паспорт ф.230 + назва «227-2д-905» = «230-2д-905»).
    # Назва файла Commons — транскрипція опису архіву, тобто те саме джерело,
    # з якого реєстр опису дає шифру для `cases take`; тому це `shifra`, а не
    # `shifra_claimed` (той — для плівок FS, де маніфест накриває кілька справ).
    if shifra_from_title and not has_shifra(case_dir):
        from nyshporka.sources.commons import shifra_of_ref

        line = shifra_of_ref(source, ref)
        if line:
            passport.update({"shifra": line, "shifra_src": "назва файла Commons"})
    # 📚 Том справи (Commons «… т. 3.pdf»): кілька томів в одну теку — кожен
    # дописується, а не перетирає знаменник і посилання попереднього (відгук №43).
    from nyshporka.fonds.merge.scans import volume_number

    vol = volume_number(ref) if source == "commons" else None
    if vol is not None:
        from nyshporka.utils.atomic import read_json

        got_old = read_json(case_dir / "meta.json", default={})
        old = got_old if isinstance(got_old, dict) else {}
        parts = [p for p in (old.get("fetched_parts") or []) if isinstance(p, dict)
                 and p.get("ref") != ref]
        parts.append({"ref": ref, "volume": vol, "promised": want, "got": verdict.got})
        passport["fetched_parts"] = sorted(parts, key=lambda p: int(p.get("volume") or 0))
        passport["volumes"] = sorted({int(p["volume"]) for p in parts if p.get("volume")})
        if len(parts) > 1:
            # Знаменник теки — сума томів, а не останній узятий.
            proms = [p.get("promised") for p in parts]
            nums = [x for x in proms if isinstance(x, int)]
            if len(nums) == len(proms):
                passport["frames_promised"] = sum(nums)
    passport.update(extra or {})
    patch_meta(case_dir, passport)
    return verdict


#: Поля паспорта, будь-яке з яких означає «шифру вже хтось назвав»: рядок
#: (`shifra`, `delo` з покажчика плівки), поля `cases take` і їхні синоніми
#: (`inv`/`opys`/`opis` — три імена опису, `repo`/`archive`).
SHIFRA_FIELDS = ("shifra", "delo", "archive", "repo", "fond", "inv", "opys", "opis", "spr")


def has_shifra(case_dir: Path) -> bool:
    """Чи паспорт теки (`meta.json` або `_source.json`) уже несе хоч частину шифри.

    `"archive": "?"` — теж відповідь (людина сказала «архів невідомий»), тож
    і вона перекривати себе не дає. Побитий файл — так само «є»: не знаємо, що
    в ньому, то й не дописуємо поверх.
    """
    import json

    for name in ("meta.json", "_source.json"):
        f = case_dir / name
        if not f.is_file():
            continue
        try:
            m = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return True
        if isinstance(m, dict) and any(str(m.get(k) or "").strip() for k in SHIFRA_FIELDS):
            return True
    return False


def write_meta(case_dir: Path, *, archive: str, fond: str, opys: str, spr: str,
               files: list[dict[str, Any]], source: str, title: str = "",
               year: str = "", extra: dict[str, Any] | None = None) -> Path:
    """Паспорт справи з шифрою. Доповнює наявний, а не заміщає його.

    🔴 `year_source` пишеться завжди. Порожній рік доти не відрізнявся від
    забутого — а для цілих описів ARCHIUM поле дат порожнє ЗА ПОБУДОВОЮ, і
    наступна сесія йшла добувати те, чого в джерелі немає.
    """
    from nyshporka.core.casekey import show_part

    patch: dict[str, Any] = {
        "archive": archive, "fond": fond, "inv": opys, "spr": show_part(spr),
        "title": title, "year": year, "files": files, "source": source,
        "year_source": "реєстр опису" if year else "джерело року не дає"}
    patch.update(extra or {})
    return patch_meta(case_dir, patch)


def from_commons(case_dir: Path, file_name: str | list[str], *, archive: str,
                 fond: str, opys: str, spr: str, title: str = "", year: str = "",
                 why: str = "", on_progress: ProgressFn | None = None,
                 source: Any = None) -> Acquired:
    """Завантажити справу з Commons у теку справи й описати її.

    Приймач — не «файл є», а виміряне: розмір звіряє саме джерело, а сторінки
    й `sha256` рахуються з диска. Обіцянка каталогу тут не доказ: обірвана
    закачка під правильним іменем лягла б в облік як повна справа.

    Справа в кількох томах (`file_name` — перелік) лягає в ОДНУ теку: кожен том
    качається й звіряється окремо, паспорт перелічує всі файли, а знаменник
    «обіцяно / взято» — сума томів. Том, що не взявся, валить справу цілком:
    половина справи з паспортом «повна» гірша за явну відмову.
    """
    from nyshporka.sources.commons import CommonsSource

    names = [file_name] if isinstance(file_name, str) else list(file_name)
    if not names:
        raise AcquireError("не названо жодного файла Commons")
    src = source or CommonsSource()
    guard_inventory(case_dir, opys)
    case_dir.mkdir(parents=True, exist_ok=True)

    files: list[dict[str, Any]] = []
    skipped = 0
    promised: int | None = 0
    got_n = 0
    for name in names:
        ref = f"file:{name}"
        url = f"https://commons.wikimedia.org/wiki/File:{name}"
        res = src.fetch(ref, case_dir, on_progress=on_progress)
        want = _want_of(src, ref)
        verdict = record_fetch(case_dir, res, source="commons", ref=ref, url=url,
                               want=want, why=why, shifra_from_title=False)
        if res.errors or verdict.state in ("partial", "empty"):
            raise AcquireError("; ".join(
                [f"том «{name}»" if len(names) > 1 else ""]
                + [x for x in (verdict.message(res),) if x] + res.errors).lstrip("; "))
        got = case_dir / name.replace("/", "_")
        if not got.is_file():
            raise AcquireError(f"після завантаження файла немає: {got}")
        files.append({"file": got.name, "pagecount": page_count(got),
                      "size": got.stat().st_size, "sha256": sha256_of(got),
                      "source_url": url})
        skipped += res.skipped
        promised = None if (promised is None or want is None) else promised + want
        got_n += int(getattr(verdict, "got", 0) or 0)

    extra: dict[str, Any] | None = None
    if len(names) > 1:
        # `record_fetch` писав паспорт тому; справа — це сума томів.
        extra = {"frames_promised": promised, "frames_got": got_n,
                 "fetched_parts": [f"file:{n}" for n in names]}
    write_meta(case_dir, archive=archive, fond=fond, opys=opys, spr=spr,
               files=files, source="Wikimedia Commons", title=title, year=year,
               extra=extra)
    return Acquired(case_dir=case_dir, files=files, skipped=skipped)


def from_archium(case_dir: Path, viewer: str, *, archive: str, fond: str,
                 opys: str, spr: str, repo: str = "", title: str = "",
                 year: str = "", why: str = "",
                 on_progress: ProgressFn | None = None,
                 source: Any = None) -> Acquired:
    """Завантажити справу з переглядача архіву — посторінковими кадрами.

    🔴 Найшвидший канал: кадри приходять готовими JPG, тоді як Commons віддає
    один файл на сотні мегабайтів. Тому в `cases take` він перевіряється
    першим — колонка каналу має радити найшвидший шлях, а не найдавніше
    реалізований.

    ⚠ Паспорт тут описує саме кадри, а не один файл, і `sha256` рахується по
    кожному: обірваний набір інакше не відрізнити від повного — файлів просто
    менше, і за іменами це не видно.
    """
    from nyshporka.archives import active
    from nyshporka.sources.archium import ArchiumSource

    ident = viewer.rstrip("/").rsplit("/", 1)[-1] if "/" in viewer else viewer
    if not ident.isdigit():
        raise AcquireError(
            f"з адреси «{viewer}» не видно номера справи в переглядачі — "
            f"очікується `.../file-viewer/<номер>/` або сам номер")

    repo = (repo or archive).upper()
    src = source or ArchiumSource(site=active().site(repo, "archium"), repo=repo)
    guard_inventory(case_dir, opys)
    pages_dir = case_dir / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)

    ref = f"file:{ident}"
    res = src.fetch(ref, pages_dir, on_progress=on_progress)
    verdict = record_fetch(case_dir, res, source=getattr(src, "id", "archium"), ref=ref,
                           url=viewer, want=_want_of(src, ref), why=why,
                           extra={"viewer_id": ident, "viewer_url": viewer})
    if res.errors or verdict.state in ("partial", "empty"):
        raise AcquireError("; ".join([x for x in (verdict.message(res),) if x]
                                     + res.errors[:3]))

    files = frame_files(case_dir, pages_dir)
    write_meta(case_dir, archive=archive, fond=fond, opys=opys, spr=spr,
               files=files, source="ARCHIUM", title=title, year=year,
               extra={"n_pages": len(files)})
    return Acquired(case_dir=case_dir, files=files, skipped=res.skipped)


def from_site(case_dir: Path, source_id: str, ref: str, *, archive: str, fond: str,
              opys: str, spr: str, title: str = "", year: str = "", why: str = "",
              on_progress: ProgressFn | None = None,
              source: Any = None) -> Acquired:
    """Завантажити справу зі сторінки «оцифровані справи» сайту архіву.

    Джерело — `site-<архів>` з каталогом обходу в просторі. Файли (PDF, DjVu)
    чи кадри з ZIP і галерей лягають у теку справи; знаменник — маніфест
    джерела (файли або кадри), тож неповна справа не пройде як повна.
    """
    if source is None:
        from nyshporka.core.workspace import WorkspaceError, workspace
        from nyshporka.sources import load

        try:
            root: Path | None = workspace().hub
        except WorkspaceError:
            root = None
        source = load(root).get(source_id)
        if source is None:
            raise AcquireError(f"джерела {source_id} немає — сторінки сайту для цього "
                               f"архіву в паку не описано")
    guard_inventory(case_dir, opys)
    case_dir.mkdir(parents=True, exist_ok=True)
    try:
        man = source.manifest(ref)
        res = source.fetch(ref, case_dir, on_progress=on_progress)
    except Exception as exc:          # SourceError і мережа — людською мовою
        raise AcquireError(f"{source_id} {ref}: {exc}") from None
    want = int(man.frames) if man.frames is not None else None
    verdict = record_fetch(case_dir, res, source=source_id, ref=ref,
                           url=str(man.meta.get("page") or ""), want=want, why=why,
                           shifra_from_title=False)
    if res.errors or verdict.state in ("partial", "empty"):
        raise AcquireError("; ".join([x for x in (verdict.message(res),) if x]
                                     + res.errors[:3]))
    files = frame_files(case_dir, case_dir, source=source_id)
    write_meta(case_dir, archive=archive, fond=fond, opys=opys, spr=spr,
               files=files, source=f"сайт архіву ({source_id})", title=title, year=year)
    return Acquired(case_dir=case_dir, files=files, skipped=res.skipped)


def _want_of(src: Any, ref: str) -> int | None:
    """Знаменник із маніфесту джерела; не вдалося — `None` («не знаємо»).

    Окремий запит, бо `fetch` числа не повертає. Збій маніфесту не валить
    уже зроблене завантаження: паспорт тоді чесно скаже `unknown`.
    """
    try:
        frames = src.manifest(ref).frames
    except Exception:
        return None
    return int(frames) if frames is not None else None
