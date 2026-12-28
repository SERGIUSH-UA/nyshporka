"""Читання реєстру опису фонду: нормалізація схем, фільтри, покриття, стан диска.

🔴 **Один фільтр на два входи.** Ця логіка була приватною всередині
`nyshporka.cases.cli` (замикання `keep()` у тілі команди), тож консоль не могла її
взяти. Копія в роутері зробила б `nysh cases fond --todo` і вкладку «🏛 Фонди»
двома реалізаціями одного питання — і перше ж розходження дало б два різні числа
«скільки качати», жодне з яких не видно як помилку.

🔴 **`None` ≠ `""`.** Фонди лежать у двох схемах:

    f230_opys_merged.tsv  25 колонок  merged_v2 (з `commons_title`, `surnames`)
    f481_opys_merged.tsv  23 колонки  merged_v2 без них
    f315_opys_merged.tsv   8 колонок  стара схема `dahmo_315_opys_merge.py`

Стара схема не знає ні `commons_url`, ні `on_disk`, ні `truncated_mirror`, ні
`num_src`. `None` означає «схема цього фонду такого поля не має», `""` — «поле є,
значення порожнє». Якщо їх злити, ф.315 виглядатиме як фонд, де немає жодного
обрізаного дзеркала, — а це неправда за замовчуванням, і мовчазна.
"""
from __future__ import annotations

import csv
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from nyshporka.core.casekey import norm_opys, norm_part, show_opys
from nyshporka.core.workspace import workspace
from nyshporka.utils.fsname import safe_filename

#: 🔴 Обидва коди Вінницького архіву ведуть в ОДИН slug. Реєстр опису лежить
#: файлом `<slug>_<фонд>.json`, і два різні slug'и означали б два файли на той
#: самий фонд: один шлях писав би `davio_904`, другий читав `davo_904`, а
#: покриття рахувалось би по половині. Канонічний код тепер `DAVIO`, але slug
#: лишається давній — під ним уже лежать зібрані реєстри на диску.
REPO_SLUG = {"DAHMO": "dahmo", "CDIAK": "cdiak", "DAVO": "davo", "DAVIO": "davo",
             "DAOO": "daoo", "ANRM": "anrm", "DAZHO": "dazho"}
# ⚠ `DAVO` тут підписаний «ДАВіО», а не «ДАВО»: скорочення «ДАВО» не існує
# в природі, і копія цього словника вже одного разу розійшлася з паком саме на
# ньому. Сам код лишається задля давніх ключів — див. `archives.yaml`.
REPO_LABEL = {"DAHMO": "ДАХмО", "CDIAK": "ЦДІАК", "DAVO": "ДАВіО", "DAVIO": "ДАВіО",
              "DAOO": "ДАОО", "ANRM": "ANRM", "DAZHO": "ДАЖО"}
#: ⚠ Зворотний бік будується так, щоб `davo` вів у КАНОНІЧНИЙ код, а не в той,
#: що трапився в словнику останнім.
_SLUG_REPO = {v: k for k, v in REPO_SLUG.items()}
_SLUG_REPO["davo"] = "DAVIO"

#: канонічний набір полів нормалізованого рядка
FIELDS = ("opys", "spr_int", "spr_letter", "spr", "shifra", "title", "title_src",
          "title_alt", "commons_title", "year_from", "year_to", "years_src",
          "folios", "folios_src", "dv_no", "commons_url", "commons_size",
          "commons_pages",
          # 🔴 Одна справа буває кількома файлами на Commons — витягом парафії
          # («…села Побірка», 30 стор. при томі на 3291) або томами («Частина 1..3»).
          # `commons_size/pages` — сума всіх, `commons_size_max` — найбільший
          # (за ним міряють обрізаність дзеркала), `commons_parts` — склад JSON'ом.
          "commons_files", "commons_kind", "commons_size_max", "commons_parts",
          "mirror_url", "mirror_size", "truncated_mirror",
          "on_disk", "src_page", "page_quality", "num_src", "surnames",
          # 🎞 FamilySearch: окремий канал доступу до справи. `fs_dgs` — те, за
          # чим плівку відкривають; для фондів без оцифровки на Commons це
          # єдиний спосіб побачити документ, не замовляючи його в архіві.
          # 👁 прочитане оком з обкладинки: село книги і діапазон абетки збірного тому
          "cover_place", "cover_letters", "cover_note",
          # 📕 друкований каталог архіву — єдине джерело про те, що існує В
          # природі (решта описує лише вже оцифроване), і єдине, яке називає
          # парафію та тип запису справи. `record_types` — Н/Ш/Р/С/Д/СП.
          "cat_place", "cat_attached", "cat_uezd", "cat_confession",
          "cat_district", "cat_parishes_n", "record_types",
          "fs_dgs", "fs_film", "fs_url", "fs_record_type", "fs_place", "fs_frames",
          # 🏛 ARCHIUM — переглядач самого архіву (ЦДІАК, ДАХмО). `archium_file`
          # — адреса посторінкових JPG, тобто найшвидший канал: справа береться
          # за секунди, без Commons-файла на сотні МБ і без обходу дзеркала
          # плівок. Поки цього поля не було, ф.224 виглядала фондом без сканів.
          "archium_file", "archium_url",
          # 🕯 Онлайн-архів «Бабин Яр»: `babynyar_scans` — скільки кадрів справи
          # ВЖЕ викладено безкоштовно, `babynyar_url` — сторінка справи.
          # 🔴 Каналом завантаження справу робить саме число кадрів, а не адреса:
          # адресу має КОЖЕН рядок опису, зокрема неоцифрований, і по ній черга
          # рахувала б завантажуваним те, чого завантажити не можна.
          "babynyar_case", "babynyar_url", "babynyar_scans",
          # 🦆 Зведений покажчик: `duck_url` — сторінка справи в ньому (саме
          # вона, а не пряме посилання на копію: адреси копій переїжджають і
          # ламаються без попередження). `duck_online` каже, що копія десь є,
          # `duck_copy_url` — де саме.
          # 🔴 Колонок бракувало, і наслідок був вимірний: 2954 з 2955 рядків
          # ф.224 і 4261 з 4391 ф.904 несуть `duck_url`, а читалка мовчки їх
          # відкидала — покажчик збирали, він доїжджав до реєстру, і застосунок
          # про нього не знав. Той самий клас, що з `archium_*` у 0.2.1.
          # ⚠ Каналом завантаження це не робить: покажчик сам нічого не віддає,
          # а копія лежить у чужому сховищі, качати з якого ми не вміємо.
          "duck_url", "duck_online", "duck_copy_url",
          "sources",
          # 📚 Кінець групи справ одним рядком опису («29-35», аркуші на всю
          # групу). Рядок один і ключ за першим номером: розгорнути його в сім
          # означало б вигадати кожній справі назву й аркуші, яких опис окремо
          # не дає. ⚠ Останнім навмисно: за цим порядком реєстр пишуть і
          # сторонні експортери, і давні колонки в них не мусять зсунутись.
          "spr_to",
          # 🎞 Інші групи FamilySearch тієї самої справи, DGS через «;». `fs_dgs` —
          # перша, і саме вона в картці й у плані завантаження. Справа на кількох
          # групах — томи або плівки: ДАІФО 631-3-5 — т.II 1866–1900 (116959441)
          # і т.I 1901–1931 (116959390). Поки колонки не було, збирач копій знав
          # друге число, а реєстр — ні: другий том справи 906 справ ф.631 і
          # 2164 ф.127 не мав де лягти, і картка виглядала повною на пів справи.
          # Останнім — з тієї самої причини, що й `spr_to`.
          "fs_more",
          # 🗂 Справа на сторінці «оцифровані справи» сайту архіву (ДАОО, ДАДнО,
          # ДАХО, ДАМО, ДАХеО): `site_ref` — адреса для `nysh get <site_source>`,
          # тобто вільний канал нарівні з ARCHIUM. Без цих колонок такі справи
          # стояли в черзі замовлення.
          "site_source", "site_ref", "site_url", "site_kind")

#: 🔴 Поля, які їдуть у Супрягу (`nysh registry push`). Білий список, а не «усе,
#: крім»: колонка, дописана в реєстр через місяць, не поїде до людей сама.
#: `on_disk` — стан диска Майстерні на момент злиття, людям він чужий і зламав би
#: в них позначку «реєстр розходиться з бібліотекою». `spr` і `shifra`
#: складаються з інших полів при читанні.
PUBLIC_FIELDS = tuple(k for k in FIELDS if k not in ("on_disk", "spr", "shifra"))


def public_data(row: dict[str, Any]) -> dict[str, Any]:
    """Рядок реєстру → дані для Супряги.

    Порожній рядок не їде (при читанні відсутнє поле стає `""`), а `None` їде
    як є: він означає «схема цього фонду такого поля не має», і зливати його з
    порожнім не можна — див. шапку модуля.
    """
    out: dict[str, Any] = {}
    for k in PUBLIC_FIELDS:
        if k not in row:
            continue
        v = row[k]
        if v is None:
            out[k] = None
        elif isinstance(v, str):
            if v.strip():
                out[k] = v.strip()
        else:
            out[k] = v
    if row.get("commons_flag") and not row.get("commons_url"):
        # Стара схема ф.315: «скан десь є», а адреси немає (`_norm_legacy`).
        out["commons_flag"] = True
    return out


def fs_head(row: dict[str, Any] | dict[str, str]) -> str:
    """Одна група FamilySearch справи — та, що в картці й у плані завантаження.

    🔴 `fs_film` справи на кількох плівках — DGS через «;» (так пише майстер-індекс
    плівок), і взятий як є він давав картці «DGS a;b» з битим посиланням, а
    завантаженню — неіснуючий номер. Решта груп — у `fs_more`.
    """
    dgs = str(row.get("fs_dgs") or "").strip()
    parts = [p.strip() for p in str(row.get("fs_film") or "").split(";") if p.strip()]
    if dgs and (not parts or dgs in parts or len(parts) > 1):
        return dgs
    # Інший DGS у `fs_film` — друга група справи, і вона вже лежить у `fs_more`
    # (злиття лишає першою `fs_dgs`): картка показала б її двічі, а `fs_dgs` загубила б.
    # Пункт тієї самої плівки (`007803695_002_…`) і номер мікроплівки — як були.
    if dgs and _DGS_LIKE.match(parts[0]) and parts[0].split("_")[0] != dgs.split("_")[0]:
        return dgs
    return parts[0] if parts else dgs


_DGS_LIKE = re.compile(r"^\d{9}(?:_|$)")


def babynyar_online(row: dict[str, Any] | dict[str, str]) -> bool:
    """Чи справді є що качати з «Бабиного Яру».

    🔴 Не `bool(row["babynyar_scans"])`. Поле приходить РЯДКОМ, і рядок «0»
    істинний — тобто наївна перевірка оголошувала завантажуваною справу, копій
    якої немає. Ціна не косметична: така справа зникає з черги замовлення в
    архіві, тобто з єдиного місця, де її ще можна дістати.
    """
    return (str(row.get("babynyar_scans") or "").strip() or "0") != "0"


def site_online(row: dict[str, Any] | dict[str, str]) -> bool:
    """Чи лежить справа на сторінці «оцифровані справи» сайту архіву.

    Ознака — адреса для завантаження (`site_ref`) разом із джерелом, а не
    сторінка: без джерела адресу нема чим узяти.
    """
    return bool(str(row.get("site_ref") or "").strip()
                and str(row.get("site_source") or "").strip())


#: поля, яких стара схема не має → `None`
_LEGACY_UNKNOWN = ("spr_to", "title_alt", "commons_title", "years_src", "folios", "folios_src",
                   "dv_no", "commons_url", "commons_size", "commons_pages",
                   "commons_files", "commons_kind", "commons_size_max", "commons_parts",
                   "mirror_url", "mirror_size", "truncated_mirror", "on_disk",
                   "src_page", "page_quality", "num_src", "surnames",
                   "fs_dgs", "fs_url", "fs_record_type", "fs_place", "fs_frames",
                   "cover_place", "cover_letters", "cover_note")

_SPR_RE = re.compile(r"^(\d+)\s*([а-яіїєґa-z]?)$", re.IGNORECASE)


def disk_key(opys: object, spr_int: object, letter: object) -> tuple[str, str, str]:
    """Ключ живого стану диска: (опис, номер, літера), літера — латинкою.

    🔴 Літерний індекс приходить обома письмами: бібліотека — з теки `spr-5a`,
    реєстр опису — «5а» кирилицею. Без зведення справа на диску лишалась «не
    взятою», і `cases take` 28.10.2026 викачав 230-2-5а вдруге в нову теку
    `spr-5а` поруч із прочитаною `spr-5a`, а `--todo` ставив у чергу 2а, 2б,
    40а–д, давно прочитані.
    """
    from nyshporka.core.casekey import norm_letter

    # Опис теж: бібліотека віддає `1d` (латинкою), реєстр опису — `1д`.
    return (norm_opys(opys) or "", str(spr_int or ""), norm_letter(letter))
@lru_cache(maxsize=1)
def _key_re() -> re.Pattern[str]:
    """Ключ справи для реєстру опису.

    🔴 Фонд — спільна цеглина `library.FOND_TOKEN`: радянський фонд «R-6129» тут
    брався лише як число, і ключ із літерним фондом відмовлявся (issue #21).
    ⚠ Імпорт відкладений: `library` на рівні модуля кличе `workspace()`, а цей
    модуль вантажить CLI ще до того, як простір знайдено.
    """
    from nyshporka.core.casekey import LETTERS, OPYS_VOL_TOKEN
    from nyshporka.library import FOND_TOKEN

    return re.compile(rf"^([A-Za-zА-Яа-яІЇЄҐіїєґ]+)[/\s-]+({FOND_TOKEN})[/\s-]+"
                      rf"(?:({OPYS_VOL_TOKEN}|\d+[{LETTERS}]*)[/\s-]+)?(\d+)\s*([{LETTERS}]?)$",
                      re.IGNORECASE)


_YEAR_RE = re.compile(r"^(\d{4})(?:\s*[-–]\s*(\d{4}))?$")

#: memo: fond_id → (stamp, rows). stamp = (path, mtime_ns, size) — перезбірка реєстру
#: змінює mtime, тож кеш протухає сам і його не треба скидати руками.
_CACHE: dict[str, tuple[tuple[Any, ...], list[dict[str, Any]]]] = {}

#: memo супутніх файлів реєстру за тим самим штампом: fond_id → (stamp, значення).
#: Кожен із них парсився наново на кожен запит вкладки: `alfavitka.tsv` — 220 КБ,
#: `conflicts.tsv` — 157 КБ, а `facets` ще й ганяв regex по заголовку кожного з
#: 12 824 рядків (137 мс, найдорожча одинична операція запиту).
_ALF_CACHE: dict[str, tuple[tuple[Any, ...], list[dict[str, Any]] | None]] = {}
_CONF_CACHE: dict[str, tuple[tuple[Any, ...], list[dict[str, Any]] | None]] = {}
_FACETS_CACHE: dict[str, tuple[tuple[Any, ...], dict[str, Any]]] = {}

#: memo живого стану диска: (repo, fond) → (штамп бібліотеки, мапа).
#: (repo, fond) → (штамп бібліотеки, шляхи, кадри) — один запис на обидві мапи
_LIVE_CACHE: dict[tuple[str, str], tuple[Any, ...]] = {}


# ── дискавері ─────────────────────────────────────────────────────────────────

def _stamp(p: Path) -> tuple[Any, ...]:
    st = p.stat()
    return (str(p), st.st_mtime_ns, st.st_size)


def _stamp_or_none(p: Path) -> tuple[Any, ...]:
    """Штамп файла, який може не існувати. Відсутність — теж стан, і його треба
    кешувати: інакше кожен запит по фонду без алфавітки платив би `stat()`."""
    try:
        return _stamp(p)
    except OSError:
        return (str(p), -1, -1)


def _facets_stamp(fond_id: str, rows: list[dict[str, Any]]) -> tuple[Any, ...]:
    """Штамп для memo фасетів: файл реєстру + скільки рядків насправді дали."""
    return (*_rows_stamp(fond_id), len(rows))


def _rows_stamp(fond_id: str) -> tuple[Any, ...]:
    """Штамп того, звідки читаються рядки фонду: свій TSV або стор Супряги."""
    p = fond_path(fond_id)
    if p.exists():
        return _stamp(p)
    from nyshporka.fonds import remote

    return ("supriaha", *remote.stamp())


def _library_stamp() -> tuple[Any, ...]:
    """Штамп `case_library.json` — по ньому протухає кеш живого стану диска.

    🔴 Шлях береться з `library.library_path()`, а не складається тут наново:
    якби дві сторони рахували його кожна по-своєму, штамп міг би дивитись на
    інший файл, ніж той, який читає `load_library()`. Кеш тоді ніколи не
    протухав би — і вкладка показувала б стан диска чужого простору, мовчки.
    """
    try:
        from nyshporka.library import library_path
        return _stamp_or_none(library_path())
    except Exception:
        # бібліотеки не дістати — кешувати нічого, кожен виклик рахує наново
        return ("<no-library>", -1, -1)


def _fond_dir(fond_id: str) -> Path:
    """Тека фонду в `data/raw` — лише як ОДИН безпечний компонент шляху.

    🔴 Аудит 29.09.2026: `fond_id` (і номер фонду, з якого його складають)
    приходить з аргументів команди й форми застосунку і йшов у шлях як є:
    `registry.merge --fond-id ../../x` писав реєстр поза `data/raw`. Відмова
    (`UnsafeName`), а не «полагоджене» ім'я: інакше реєстр ліг би в теку, якої
    людина не називала.
    """
    return workspace().raw / safe_filename(fond_id)


def fond_path(fond_id: str) -> Path:
    """`dahmo_230` → `data/raw/dahmo_230/f230_opys_merged.tsv`."""
    fond = fond_id.rsplit("_", 1)[-1]
    return _fond_dir(fond_id) / f"f{fond}_opys_merged.tsv"


def registry_dir(fond_id: str) -> Path:
    return _fond_dir(fond_id) / "registry"


def discover_fonds() -> list[dict[str, Any]]:
    """Усі реєстри описів: свої на диску й узяті з Супряги. Без хардкоду переліку.

    `source` — `disk` (зібраний тут) або `supriaha` (узятий `nysh registry
    pull`). Фонд, що є і там, і там, видно один раз — свій.
    """
    out = _discover_disk()
    have = {f["id"] for f in out}
    from nyshporka.fonds import remote

    for t in remote.taken():
        if t["fond_id"] in have:
            continue
        repo = str(t["repo"])
        out.append({
            "id": t["fond_id"], "repo": repo,
            "repo_label": REPO_LABEL.get(repo, repo), "fond": str(t["fond"]),
            "label": str(t.get("label") or f"{REPO_LABEL.get(repo, repo)} ф.{t['fond']}"),
            "path": str(remote.store_path()), "mtime": 0.0,
            "has_coverage": False, "has_conflicts": False, "has_alfavitka": False,
            "source": "supriaha", "pushed_at": t.get("pushed_at"),
            "refreshed_at": t.get("refreshed_at"),
        })
    return out


def has_registry(fond_id: str) -> bool:
    """Чи є реєстр фонду: свій TSV або взятий із Супряги."""
    if fond_path(fond_id).exists():
        return True
    from nyshporka.fonds import remote

    return remote.taken_one(fond_id) is not None


def registry_where(fond_id: str) -> Path:
    """Звідки читається реєстр фонду — для повідомлень «шукали тут»."""
    p = fond_path(fond_id)
    if p.exists():
        return p
    from nyshporka.fonds import remote

    return remote.store_path() if remote.taken_one(fond_id) else p


def _repo_label(repo: str) -> str:
    """Людська назва архіву: словник вище, а для решти — пак архівів.

    Словник знає сім архівів; без паку реєстр ЦДІАЛ чи ДАЧкО підписувався
    латинським кодом («CDIAL ф.201») — і так їхав у Супрягу.
    """
    if repo in REPO_LABEL:
        return REPO_LABEL[repo]
    try:
        from nyshporka.archives import active

        return str(active().repo_label(repo) or repo)
    except Exception:  # пака архівів немає — лишається код
        return repo


def _discover_disk() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    raw = workspace().raw
    if not raw.exists():
        return out
    for p in sorted(raw.glob("*/f*_opys_merged.tsv")):
        fond_id = p.parent.name
        # 🔴 Номер фонду буває літерним: радянські «R-6380» (ДАХмО) і «Р-2521»
        # (ДАІФО, кирилицею). Під `\d+` такі реєстри не бачила ні вкладка
        # «Фонди», ні заливка в Супрягу, хоча `load_rows` їх читає.
        m = re.match(r"^f([0-9A-Za-zА-Яа-яІЇЄҐіїєґ][0-9A-Za-zА-Яа-яІЇЄҐіїєґ-]*)"
                     r"_opys_merged\.tsv$", p.name)
        if not m:
            continue
        fond = m.group(1)
        slug_repo = fond_id.rsplit("_", 1)[0]
        repo = _SLUG_REPO.get(slug_repo, slug_repo.upper())
        st = p.stat()
        lbl = _repo_label(repo)
        out.append({
            "id": fond_id, "repo": repo,
            "repo_label": lbl, "fond": fond,
            "label": f"{lbl} ф.{fond}",
            "path": str(p), "mtime": st.st_mtime,
            "has_coverage": (registry_dir(fond_id) / "coverage.json").exists(),
            "has_conflicts": (registry_dir(fond_id) / "conflicts.tsv").exists(),
            "has_alfavitka": (registry_dir(fond_id) / "alfavitka.tsv").exists(),
            "source": "disk",
        })
    return out


# ── читання й нормалізація ────────────────────────────────────────────────────

def _norm_legacy(r: dict[str, Any]) -> dict[str, Any]:
    """Стара схема ф.315 → канонічна форма.

    `has_commons` (0/1) не стає `commons_url`: прапорець каже «скан десь є», а
    URL-а в цій схемі немає, тобто качати нічим. Плутати їх означало б показати
    кнопку ⬇, яка нічого не може зробити.
    """
    out: dict[str, Any] = {k: None for k in _LEGACY_UNKNOWN}
    spr_raw = (r.get("spr") or "").strip()
    m = _SPR_RE.match(spr_raw)
    out["opys"] = (r.get("opys") or "").strip()
    out["spr_int"] = m.group(1) if m else spr_raw
    out["spr_letter"] = (m.group(2).lower() if m else "")
    out["title"] = (r.get("title") or "").strip()
    out["title_src"] = (r.get("source") or "").strip()
    out["year_from"] = (r.get("year_from") or "").strip()
    out["year_to"] = (r.get("year_to") or "").strip()
    out["sources"] = (r.get("source") or "").strip()
    out["commons_flag"] = str(r.get("has_commons") or "").strip() in {"1", "true", "yes"}
    out["fs_film"] = (r.get("fs_film") or "").strip()
    return out


#: Поля рядка merged-реєстру, які беруться з файла (`spr` і `shifra` складаються).
_MERGED_FIELDS = tuple(k for k in FIELDS if k not in ("spr", "shifra"))


def _norm_merged(r: dict[str, Any]) -> dict[str, Any]:
    # Один `get` на поле: на 100 тис. рядків реєстрів перевірка `k in r` плюс
    # повторні звертання коштували першому відкриттю «Описів фондів» секунди.
    out: dict[str, Any] = {}
    for k in _MERGED_FIELDS:
        v = r.get(k)
        out[k] = v.strip() if isinstance(v, str) else v
    out["commons_flag"] = bool(out.get("commons_url"))
    # ⚠ Тут стояло `out["fs_film"] = ""` — залишок часів, коли merged-схема поля
    # не мала. Після міграції майстер-індексу FS у реєстр воно затирало живі
    # дані: 12 794 справи з плівкою читались як «плівки немає».
    out["fs_film"] = (out.get("fs_film") or "")
    return out


def _norm_remote(d: dict[str, Any]) -> dict[str, Any]:
    """Рядок зі стору Супряги → та сама форма, що з TSV.

    Порожніх полів Супряга не везе (відсутнє = `""`), а `None` везе як є
    (`public_data`). `on_disk` — завжди `None`: стану чужого диска тут немає, і
    позначка розбіжності з бібліотекою не мусить спрацьовувати на ньому.
    """
    out: dict[str, Any] = {}
    for k in _MERGED_FIELDS:
        v = d.get(k, "")
        out[k] = v.strip() if isinstance(v, str) else v
    out["on_disk"] = None
    out["commons_flag"] = bool(d.get("commons_flag") or out.get("commons_url"))
    out["fs_film"] = out.get("fs_film") or ""
    return out


def _remote_order(r: dict[str, Any]) -> tuple[Any, ...]:
    from nyshporka.fonds.merge.text import opys_sort

    n = str(r.get("spr_int") or "")
    return (opys_sort(str(r.get("opys") or "")), int(n) if n.isdigit() else 1 << 30,
            n, str(r.get("spr_letter") or ""))


def _load_remote(fond_id: str) -> list[dict[str, Any]]:
    from nyshporka.fonds import remote

    stamp = ("supriaha", *remote.stamp())
    hit = _CACHE.get(fond_id)
    if hit and hit[0] == stamp:
        return hit[1]
    got = remote.rows_of(fond_id)
    if got is None:
        return []
    info = remote.taken_one(fond_id) or {}
    schema = str(info.get("schema") or "merged_v2")
    fond = fond_id.rsplit("_", 1)[-1]
    rows: list[dict[str, Any]] = []
    for d in got:
        n = _norm_remote(d)
        n["spr"] = f"{n.get('spr_int') or ''}{n.get('spr_letter') or ''}"
        n["shifra"] = f"{fond}-{n.get('opys') or ''}-{n['spr']}"
        n["schema"] = schema
        rows.append(n)
    rows.sort(key=_remote_order)
    _CACHE[fond_id] = (stamp, rows)
    return rows


def load_rows(fond_id: str) -> list[dict[str, Any]]:
    """Нормалізовані рядки реєстру опису; memo за (path, mtime, size).

    Свого TSV немає — рядки фонду, узятого з Супряги (`nysh registry pull`).
    """
    p = fond_path(fond_id)
    if not p.exists():
        return _load_remote(fond_id)
    stamp = _stamp(p)
    hit = _CACHE.get(fond_id)
    if hit and hit[0] == stamp:
        return hit[1]

    with p.open(encoding="utf-8", newline="") as fh:
        rd = csv.DictReader(fh, delimiter="\t")
        cols = set(rd.fieldnames or [])
        legacy = "spr_int" not in cols
        raw = list(rd)

    fond = fond_id.rsplit("_", 1)[-1]
    rows: list[dict[str, Any]] = []
    for r in raw:
        n = _norm_legacy(r) if legacy else _norm_merged(r)
        n["spr"] = f"{n.get('spr_int') or ''}{n.get('spr_letter') or ''}"
        n["shifra"] = f"{fond}-{n.get('opys') or ''}-{n['spr']}"
        n["schema"] = "legacy" if legacy else "merged_v2"
        rows.append(n)
    _CACHE[fond_id] = (stamp, rows)
    return rows


def invalidate(fond_id: str | None = None) -> None:
    """Скинути memo.

    🔴 Чистить усі кеші фонду разом. Кожен із них має власний штамп і протухає
    сам, але часткова інвалідація давала б стан, у якому рядки нові, а фасети до
    них старі — розбіжність усередині однієї відповіді, яку неможливо пояснити з
    екрана. `_LIVE_CACHE` чиститься цілком: він ключований парою (архів, фонд), а
    не `fond_id`, і зайва повторна збірка мапи коштує 20 мс.
    """
    caches: tuple[dict[str, Any], ...] = (_CACHE, _ALF_CACHE, _CONF_CACHE,
                                          _FACETS_CACHE)
    if fond_id:
        for c in caches:
            c.pop(fond_id, None)
    else:
        for c in caches:
            c.clear()
    _LIVE_CACHE.clear()


def schema_of(fond_id: str) -> str:
    rows = load_rows(fond_id)
    return rows[0]["schema"] if rows else "unknown"


# ── супутні файли ─────────────────────────────────────────────────────────────

def load_coverage(fond_id: str) -> dict[str, Any] | None:
    p = registry_dir(fond_id) / "coverage.json"
    if not p.exists():
        return None
    try:
        return dict(json.loads(p.read_text(encoding="utf-8")))
    except Exception:
        return None


def load_conflicts(fond_id: str) -> list[dict[str, Any]] | None:
    p = registry_dir(fond_id) / "conflicts.tsv"
    stamp = _stamp_or_none(p)
    hit = _CONF_CACHE.get(fond_id)
    if hit is not None and hit[0] == stamp:
        return hit[1]
    rows: list[dict[str, Any]] | None
    if not p.exists():
        rows = None
    else:
        with p.open(encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh, delimiter="\t"))
    _CONF_CACHE[fond_id] = (stamp, rows)
    return rows


def load_alfavitka(fond_id: str) -> list[dict[str, Any]] | None:
    p = registry_dir(fond_id) / "alfavitka.tsv"
    stamp = _stamp_or_none(p)
    hit = _ALF_CACHE.get(fond_id)
    if hit is not None and hit[0] == stamp:
        return hit[1]
    rows: list[dict[str, Any]] | None
    if not p.exists():
        rows = None
    else:
        with p.open(encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh, delimiter="\t"))
    _ALF_CACHE[fond_id] = (stamp, rows)
    return rows


def conflicts_index(fond_id: str) -> dict[tuple[str, str], int]:
    """(опис, справа) → скільки рядків розбіжностей."""
    rows = load_conflicts(fond_id)
    if rows is None:
        return {}
    idx: dict[tuple[str, str], int] = {}
    for r in rows:
        k = (norm_opys(r.get("opys")) or "", norm_part(r.get("spr")) or "")
        idx[k] = idx.get(k, 0) + 1
    return idx


# ── живий стан диска ──────────────────────────────────────────────────────────

def live_on_disk(repo: str, fond: str) -> dict[tuple[str, str, str], str]:
    """(опис, номер, літера) → шлях; живий стан із бібліотеки.

    🔴 Колонка `on_disk` у TSV — не з диска: `fond_registry_merge.py` бере її з
    `case_library.json` на момент останнього merge. Одразу після завантаження
    справи вона хибна, доки merge не перезапустять. Тому UI показує обидва
    значення й називає розбіжність, замість підмінити одне іншим мовчки.

    Ключ несе опис і літеру: номер справи неунікальний між описами, а «24» і
    «24а» — різні книги (без цього 11 справ на диску показувались як 16).

    ⏱ Мемо за штампом файла бібліотеки. Без нього кожен виклик перечитував і
    перепарсював `case_library.json` (1.25 МБ) — а на один запит вкладки «Фонди»
    він викликався двічі, і ще раз на кожен фонд у картці газетира
    (`geog.gazetteer.place_card`). Штамп той самий, що в `load_rows`: перезбірка
    бібліотеки міняє mtime, тож кеш протухає сам і скидати його руками не треба.
    """
    return _live_maps(repo, fond)[0]


def _live_maps(repo: str, fond: str
               ) -> tuple[dict[tuple[str, str, str], str],
                          dict[tuple[str, str, str], int]]:
    """Шляхи І кадри одним проходом по бібліотеці, під одним кешем.

    🔴 Двома функціями з власними кешами це коштувало б два читання
    `case_library.json` (1.25 МБ) за один запит вкладки — рівно та регресія,
    яку стереже `test_library_is_read_once_per_request`. Мапи потрібні завжди
    разом (стан диска + чи повністю взято), тож і будуються разом.
    """
    stamp = _library_stamp()
    hit = _LIVE_CACHE.get((repo.upper(), str(fond)))
    if hit is not None and hit[0] == stamp:
        return hit[1], hit[2]

    paths: dict[tuple[str, str, str], str] = {}
    frames: dict[tuple[str, str, str], int] = {}
    try:
        # Кешований індекс бібліотеки: `load_library` розбирав той самий JSON
        # на кожен із 38 фондів першого відкриття «Описів фондів» (3,4 с).
        from nyshporka.library import library_lookup
        cases = library_lookup().entries
    except Exception:
        return paths, frames
    for c in cases:
        if str(c.get("fond") or "") != str(fond):
            continue
        if (str(c.get("repo") or "").upper() or repo) != repo.upper():
            continue
        m = _SPR_RE.match(str(c.get("spr") or ""))
        if not m:
            continue
        key = disk_key(c.get("opys") or "1", m.group(1), m.group(2))
        paths[key] = c.get("path") or ""
        try:
            frames[key] = int(c.get("frames") or 0)
        except (TypeError, ValueError):
            frames[key] = 0
    _LIVE_CACHE[(repo.upper(), str(fond))] = (stamp, paths, frames)
    return paths, frames


# ── похідні для UI ────────────────────────────────────────────────────────────

def live_frames(repo: str, fond: str) -> dict[tuple[str, str, str], int]:
    """(опис, номер, літера) → скільки кадрів реально лежить на диску.

    🔴 Потрібно рівно для одного: відрізнити завантажену справу від початої.
    Без цього обірване завантаження виглядає точно як ціле — «✓ на диску» — і
    справа тихо випадає з черги. Заміряно 2026-08-19 на ЦДІАК 224-1-1220:
    1 кадр із 91, а реєстр показував її нарівні з повністю взятими сусідами.
    """
    return _live_maps(repo, fond)[1]


#: нижче якої частки очікуваних кадрів справа вважається недовантаженою.
#: Не 100%: завантажувач пропускає технічні кадри, а `commons_pages` рахує
#: сторінки PDF, тож дрібний недобір — норма, а не обрив.
_PARTIAL_RATIO = 0.9


def expected_frames(row: dict[str, Any]) -> int:
    """Скільки кадрів має бути у справі — 0, якщо жодне джерело не каже.

    🔴 `folios` (аркуші опису) сюди не входить, хоч і є майже скрізь: зв'язок
    аркуш↔кадр не сталий. На тій самій плівці 224-1-247 має 90 арк. на 95
    кадрів (кадр = розворот), а 224-1-248 — 38 арк. на 85 (кадр = сторінка),
    тобто різниця в 2.2 раза. Поріг на такій основі кричав би на цілі справи.
    """
    for col in ("fs_frames", "commons_pages"):
        v = str(row.get(col) or "").strip()
        if v.isdigit() and int(v) > 0:
            return int(v)
    return 0


def row_status(row: dict[str, Any],
               live: dict[tuple[str, str, str], str],
               conflicts: dict[tuple[str, str], int],
               frames: dict[tuple[str, str, str], int] | None = None,
               *, pool: dict[tuple[str, str, str], Any] | None = None) -> dict[str, Any]:
    """`disk_state`, `flags`, `on_disk_live`, `disk_mismatch`, `conflicts`, `pool*`.

    🔴 `pool` приходить аргументом, а не окремою функцією поруч, і це вибір
    форми ПОМИЛКИ. Хто забуде передати його — дістане `pool: None`, тобто
    видиме на екрані «не знаємо». Хто забув би покликати окрему функцію —
    дістав би порожньо, тобто мовчазне «в пулі немає», і людина пішла б
    платити за прогін готового тексту.

    Прецедент тут-таки: `frames` колись додали четвертим аргументом із `None`,
    і в `ops_catalog.fond_rows` досі стоїть коментар про те, як його забули
    передати — і `partial` не виставлявся ніколи.
    """
    key = disk_key(row.get("opys"), row.get("spr_int"), row.get("spr_letter"))
    on_live = live.get(key, "")
    on_tsv = row.get("on_disk")
    flags: list[str] = []
    have = (frames or {}).get(key, 0)
    want = expected_frames(row)
    if on_live and want and have and have < want * _PARTIAL_RATIO:
        flags.append("partial")
    if row.get("truncated_mirror"):
        flags.append("truncated")
    if row.get("num_src") == "interp":
        flags.append("interp")
    if row.get("page_quality") == "lo":
        flags.append("lo")
    if row.get("title_alt"):
        flags.append("title_conflict")
    if not (row.get("title") or "").strip():
        flags.append("no_title")
    if row.get("spr_letter"):
        flags.append("letter")

    if on_live:
        state = "disk"
    elif (row.get("archium_file") or babynyar_online(row) or site_online(row)
          or row.get("commons_url")):
        # 🔴 ARCHIUM і Commons — обидва «бери сам», і саме тому стоять в одній
        # гілці: черга `--todo` питає «чи можна завантажити», а не «звідки».
        # Порядок усередині вирішує `cases take` — там ARCHIUM перший, бо
        # віддає готові кадри за секунди.
        state = "todo"
    elif row.get("mirror_url"):
        state = "mirror_only"
    elif row.get("fs_dgs") or row.get("fs_film"):
        # 🎞 Плівка FS — теж вільний канал: справу з живим DGS качають самі, а не
        # замовляють. Без цієї гілки все, чого немає на Commons, падало в
        # «замовлення»: на ф.315 це 12 794 справи з плівкою, названі платними,
        # тобто черга замовлення роздувалась у 14 разів проти справжньої.
        state = "film"
    else:
        state = "order"

    # 🔴 Третій шар: чи цей текст уже прочитано в Супрязі. `pool is None`
    # означає «зрізу не брали», і це НЕ те саме, що «в пулі немає»: перше
    # правдиве на кожній машині, доки зріз не знято, а друге посилає людину
    # платити за прогін готового тексту. Той самий припис, що `layers.summary()`
    # тримає для реєстру справ: `None` ≠ `0`.
    #
    # ⚠ Пул свідомо НЕ входить ні в `disk_state`, ні у `flags`. `disk_state`
    # відповідає «чи можна взяти й звідки», пул — «що з нею вже зробили»; це
    # ортогональні речі, і п'ятим значенням того енуму пул зробив би його
    # брехливим. `flags` же означає «чому цьому рядку не варто вірити», а
    # наявність тексту — не пересторога.
    # 🪤 Ключ пулу — з ЛАТИНСЬКОЮ літерою індексу. Реєстр опису зберігає її
    # так, як надруковано в описі (кирилицею: `84а`), а пул зводить до канону
    # сховища сторінок (`84a`) — і без цього переводу колонка мовчки порожня
    # саме на літерних справах. Виміряно на ДАХмО 315-1-84а: у пулі текст є,
    # у таблиці не показувався.
    from nyshporka.core.casekey import norm_letter

    pool_key = (key[0], key[1], norm_letter(key[2]))
    cell = None if pool is None else pool.get(pool_key)
    return {
        "on_disk_live": on_live,
        # розходження лише там, де схема взагалі знає про `on_disk`
        "disk_mismatch": (on_tsv is not None and bool(on_tsv) != bool(on_live)),
        "disk_state": state,
        "flags": flags,
        "conflicts": conflicts.get((norm_opys(row.get("opys")) or "", norm_part(row.get("spr")) or ""), 0),
        "pool": None if pool is None else _pool_state(cell),
        "pool_n": None if pool is None else (cell.n if cell else 0),
        "pool_pages": None if pool is None else (cell.pages if cell else 0),
        "pool_mine": None if (pool is None or cell is None) else cell.mine,
        "pool_frames": None if (pool is None or cell is None) else cell.frames,
        "pool_coverage": None if (pool is None or cell is None) else cell.coverage,
    }


def _pool_state(cell: Any) -> str:
    """`none | text | text+geom` для однієї клітинки зрізу."""
    from nyshporka.share.pool import state_of

    return state_of(cell)


# ── фільтр (один на CLI і на UI) ──────────────────────────────────────────────

def _year_bounds(year: str | None) -> tuple[int | None, int | None]:
    if not year:
        return None, None
    m = _YEAR_RE.match(year.strip())
    if not m:
        return None, None
    a = int(m.group(1))
    return a, int(m.group(2) or a)


def _loose(s: Any) -> str:
    """Назва повіту → форма, стійка до різнобою транскрипції.

    🔴 Виміряно на ЦДІАК ф.224: заголовки описів пишуть повіт двома способами —
    «Ольгопільський» (73 справи) і «Ольгопільский» (42), — тож точний підрядок
    віддавав 73 зі 115 і мовчав про решту 42. Серед загублених були всі три
    метричні книги Старої Горячківки 1771-1802, тобто саме те село, звідки
    тягнеться відкрите питання роду. Пошук, який пропускає третину повіту й не
    каже про це, гірший за відсутній: його нуль читають як негатив.

    Зводимо м'який знак і взаємозамінні и/і/ї — цього досить на різнобій
    «-ський/-ский». Пари з різним коренем («Проскурівський» ↔ «Проскуровський»)
    так не зводяться; це інша вада, і вона тут свідомо не лікується.
    """
    out = str(s or "").lower().replace("ь", "")
    return out.replace("і", "и").replace("ї", "и")


def filter_rows(rows: list[dict[str, Any]], *, opys: str = "", q: str = "", surname: str = "",
                year: str = "", uezd: str = "", scan: bool = False,
                on_disk: bool = False, todo: bool = False, fs: bool = False,
                state: str = "", village: str = "", order: bool = False,
                flag: str = "", live: dict[tuple[str, str, str], str] | None = None,
                status: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Єдиний фільтр реєстру опису.

    `scan`/`on_disk`/`todo`/`order` — булеві прапорці CLI; `state` — те саме
    одним значенням для UI. Обидва входи дають той самий результат.

    🔴 `todo` і `order` — дві різні черги, і зливати їх дорого. `todo` = скан
    онлайн є, треба лише завантажити; `order` = справа існує за каталогом
    архіву, але жодного вільного каналу немає — тільки замовлення за гроші.
    На ДАВіО ф.904 це 1051 проти 3214: різниця між вечором качання і бюджетом.
    """
    yf, yt = _year_bounds(year)
    ql, sl = q.lower().strip(), surname.lower().strip()
    ul = _loose(uezd)
    want_flags = {x.strip() for x in (flag or "").split(",") if x.strip()}
    live = live if live is not None else {}
    status = status or {}
    vl = _loose(village)
    #: чи взагалі питають про стан справи — див. гілку в `keep()`
    _needs_status = bool(on_disk or todo or order or state or want_flags)

    def keep(r: dict[str, Any]) -> bool:
        if opys and norm_opys(r.get("opys")) != norm_opys(opys):
            return False
        if ql:
            hay = " ".join(str(r.get(k) or "") for k in
                           ("title", "title_alt", "commons_title", "surnames"))
            if ql not in hay.lower():
                return False
        if sl and sl not in str(r.get("surnames") or "").lower():
            return False
        if ul and ul not in _loose(r.get("title")):
            return False
        # 🏘 Поселення шукається по всіх голосах про нього, а не лише в заголовку:
        # своє село каталогу, приписні села (в них рід теж вінчався і кумував),
        # прочитане оком з обкладинки і сам заголовок. Приписні тут не розкіш —
        # у ф.904 парафія Джугастри веде ще Леонівку й частину Шляхетної, і
        # пошук по заголовку про них мовчить.
        if vl and not any(vl in _loose(r.get(k)) for k in
                          ("cat_place", "cat_attached", "cover_place", "title")):
            return False
        # 🎞 FS — окремий канал доступу, а не різновид «скану»: плівка не лежить
        # файлом на Commons, її дивляться/качають за DGS. Для ф.315 це 12 794
        # справи проти 882 зі сканом, тобто головний спосіб дістати документ.
        if fs and not (r.get("fs_dgs") or r.get("fs_film")):
            return False
        if scan and not (r.get("commons_url") or r.get("mirror_url")
                         or r.get("archium_file") or babynyar_online(r)
                         or site_online(r)):
            return False
        # ⏱ `row_status` рахується лише якщо про нього справді питають. Раніше він
        # будувався для кожного рядка беззастережно — тобто повний зайвий прохід
        # по фонду на кожному запиті вкладки, включно з тим, де жодного фільтра
        # стану немає. Перелік умов нижче й перелік у `_needs_status` мусять
        # лишатись одним і тим самим набором.
        if _needs_status:
            st = status.get(r["shifra"]) or row_status(r, live, {})
            if on_disk and not (r.get("on_disk") or st["on_disk_live"]):
                return False
            if todo and st["disk_state"] != "todo":
                return False
            # 💰 Черга замовлення: існує, але взяти самому нічим. Перевіряємо всі
            # три канали доступу разом — Commons, дзеркало і плівку FS: справа з
            # живим DGS у цю чергу не належить, скільки б її не бракувало на
            # Commons (ф.315: 12 794 плівки проти 882 сканів).
            if order and ((r.get("on_disk") or st["on_disk_live"])
                          or r.get("archium_file") or babynyar_online(r)
                          or site_online(r)
                          or r.get("commons_url") or r.get("mirror_url")
                          or r.get("fs_dgs") or r.get("fs_film")):
                return False
            # `state=scan` — не стан диска, а «десь є оцифроване»: справа може бути
            # ще не завантаженою, але вже мати скан на Commons чи дзеркалі. Тому
            # умова читається як одне ціле, а не як виняток усередині фільтра.
            if (state and st["disk_state"] != state
                    and not (state == "scan"
                             and (r.get("archium_file") or r.get("commons_url")
                                  or r.get("mirror_url") or site_online(r)))):
                return False
            if want_flags and not want_flags.issubset(set(st["flags"])):
                return False
        # Обидві межі перевіряються разом: `_year_bounds` віддає їх парою —
        # або обидві, або жодної. Перевіряти лише нижню означало б лишити
        # порівняння з None на випадок, якого сьогодні немає, але який
        # зʼявиться від першої ж зміни в тій функції.
        if yf is not None and yt is not None:
            a = str(r.get("year_from") or "")
            b = str(r.get("year_to") or a)
            if not a.isdigit():
                return False
            if int(b or a) < yf or int(a) > yt:
                return False
        return True

    return [r for r in rows if keep(r)]


# ── зведення й фасети ─────────────────────────────────────────────────────────

def summarize(rows: list[dict[str, Any]],
              live: dict[tuple[str, str, str], str] | None = None) -> dict[str, Any]:
    live = live if live is not None else {}
    # `archium` — переглядач самого архіву: найшвидший канал, і рахується
    # окремо від Commons, бо дія інша (`cdiak_download.py` за `file_id`).
    s = {"rows": len(rows), "archium": 0, "site": 0, "commons": 0, "mirror_only": 0,
         "truncated": 0,
         # `film` — вільний канал нарівні з `todo`, лише інший (плівка FS за
         # DGS, а не файл на Commons). Рахується окремо, бо дія інша: не
         # завантажувач Commons, а `familysearch_film_download.py`.
         "on_disk": 0, "on_disk_live": 0, "todo": 0, "film": 0, "order": 0,
         "interp": 0, "lo": 0, "no_title": 0, "title_conflict": 0,
         "with_title": 0, "with_surnames": 0, "letters": 0,
         # ⏱ рахується тут, а не окремим проходом. Роутер вкладки «Фонди» мав на
         # це власний цикл `sum(1 for r in rows if row_status(...))` — третій
         # повний прохід по фонду за один запит заради одного числа.
         "disk_mismatch": 0}
    for r in rows:
        st = row_status(r, live, {})
        if st["disk_mismatch"]:
            s["disk_mismatch"] += 1
        if r.get("archium_file"):
            s["archium"] += 1
        if site_online(r):
            s["site"] += 1
        if r.get("commons_url"):
            s["commons"] += 1
        elif r.get("mirror_url"):
            s["mirror_only"] += 1
        if r.get("truncated_mirror"):
            s["truncated"] += 1
        if r.get("on_disk"):
            s["on_disk"] += 1
        if st["on_disk_live"]:
            s["on_disk_live"] += 1
        if st["disk_state"] == "todo":
            s["todo"] += 1
        if st["disk_state"] == "film":
            s["film"] += 1
        if st["disk_state"] == "order":
            s["order"] += 1
        if "interp" in st["flags"]:
            s["interp"] += 1
        if "lo" in st["flags"]:
            s["lo"] += 1
        if "no_title" in st["flags"]:
            s["no_title"] += 1
        else:
            s["with_title"] += 1
        if "title_conflict" in st["flags"]:
            s["title_conflict"] += 1
        if r.get("surnames"):
            s["with_surnames"] += 1
        if r.get("spr_letter"):
            s["letters"] += 1
    return s


_UEZD_RE = re.compile(
    r"(Балтск|Ольгопольск|Каменецк|Проскуровск|Летичевск|Литинск|Винницк|"
    r"Брацлавск|Гайсинск|Ямпольск|Могилевск|Ушицк)", re.IGNORECASE)
_UEZD_LABEL = {"балтск": "Балтський", "ольгопольск": "Ольгопільський",
               "каменецк": "Кам'янецький", "проскуровск": "Проскурівський",
               "летичевск": "Летичівський", "литинск": "Літинський",
               "винницк": "Вінницький", "брацлавск": "Брацлавський",
               "гайсинск": "Гайсинський", "ямпольск": "Ямпільський",
               "могилевск": "Могилівський", "ушицк": "Ушицький"}


def facets(rows: list[dict[str, Any]], fond_id: str | None = None) -> dict[str, Any]:
    """Фасети «опис» і «повіт» по всіх рядках фонду.

    ⏱ `fond_id` — лише ключ кеша; без нього рахується як раніше. Regex повіту по
    заголовку кожного з 12 824 рядків коштує 137 мс, тобто третину запиту, а
    відповідь залежить рівно від файла реєстру — тож штамп той самий, що в
    `load_rows`.

    🔴 У штамп входить і довжина списку. Без неї виклик із відфільтрованими
    рядками отримав би фасети всього фонду (або навпаки) — а фасети саме тому й
    рахуються по всіх рядках, що знаменник не має зникати разом із фільтром.
    Помилка була б тиха: числа правдоподібні, просто не ті.
    """
    key = _facets_stamp(fond_id, rows) if fond_id else None
    if key is not None:
        hit = _FACETS_CACHE.get(fond_id or "")
        if hit is not None and hit[0] == key:
            return hit[1]

    opys_c: dict[str, int] = {}
    uezd_c: dict[str, int] = {}
    for r in rows:
        o = show_opys(r.get("opys") or "")
        if o:
            opys_c[o] = opys_c.get(o, 0) + 1
        m = _UEZD_RE.search(r.get("title") or "")
        if m:
            lbl = _UEZD_LABEL.get(m.group(1).lower(), m.group(1))
            uezd_c[lbl] = uezd_c.get(lbl, 0) + 1
    out = {
        "opys": [{"code": k, "n": v} for k, v in
                 sorted(opys_c.items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 0)],
        "uezd": [{"code": k, "n": v} for k, v in
                 sorted(uezd_c.items(), key=lambda kv: -kv[1])],
    }
    if key is not None:
        _FACETS_CACHE[fond_id or ""] = (key, out)
    return out


def surname_list(fond_id: str, limit: int = 400) -> list[str]:
    """Найчастіші прізвища з алфавітки — для `<datalist>` у фільтрі."""
    rows = load_alfavitka(fond_id)
    if not rows:
        return []
    seen: dict[str, int] = {}
    for r in rows:
        n = (r.get("surname") or "").strip()
        if n:
            seen[n] = seen.get(n, 0) + 1
    return [k for k, _ in sorted(seen.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]]


# ── одна справа ───────────────────────────────────────────────────────────────

def parse_key(key: str) -> tuple[str, str, str, str, str]:
    """`DAHMO/230/1/43` або `ДАХмО 230-1-43` → (repo, fond, opys, spr_int, letter).

    Опису не названо (`DAHMO/230/43`) — опис за замовчуванням фонду з паку;
    без нього опис порожній, і вирішує той, хто питав.
    """
    from nyshporka.library import _norm_fond, default_opys

    m = _key_re().match(key.strip())
    if not m:
        raise ValueError(f"не розумію ключ «{key}». Приклади: DAHMO/230/43, "
                         "DAHMO/230/1/43")
    repo = m.group(1).upper()
    # ⚠ «ДАВО» веде на КАНОНІЧНИЙ код архіву, як і скрізь у пакеті. Доти ця
    # копія віддавала давній `DAVO`, тобто той самий ключ, набраний кирилицею,
    # розходився з тим, що дає бібліотека, — і фонд лягав у два різні файли
    # реєстру залежно від того, звідки прийшов виклик.
    repo = {"ДАХМО": "DAHMO", "ЦДІАК": "CDIAK", "ДАВІО": "DAVIO",
            "ДАВО": "DAVIO"}.get(repo, repo)
    fond = str(_norm_fond(m.group(2)))
    # 🔴 Опис буває літерним (`1д`, `5доп`); латинська `d` у ньому — це `д`
    # (та сама нормалізація, що в розборі назв Commons).
    from nyshporka.core.casekey import show_letter

    opys = show_opys(m.group(3)) if m.group(3) else (default_opys(repo, fond) or "")
    # Літера справи — у тому ж показовому письмі, що й опис: від неї будується
    # ім'я теки (`op2д-spr-355а`), а латинська `a` дала б іншу теку.
    return (repo, fond, opys, m.group(4), show_letter(m.group(5)))


def fond_id_of(repo: str, fond: str) -> str:
    return f"{REPO_SLUG.get(repo.upper(), repo.lower())}_{fond}"


def opys_keys(repo: str, fond: str, opys: str) -> list[str] | None:
    """Ключі справ опису за реєстром опису; `None` — реєстру фонду на диску немає.

    `None` і `[]` різні відповіді: перше — «скільки справ в описі, не знаємо»,
    друге — реєстр є, а цього опису в ньому немає.
    """
    from nyshporka.core import casekey

    fond_id = fond_id_of(repo, fond)
    if not has_registry(fond_id):
        return None
    want = casekey._norm_opys(opys)
    out: list[str] = []
    for r in load_rows(fond_id):
        if casekey._norm_opys(r.get("opys")) != want:
            continue
        k = casekey.make(repo, fond, r.get("opys"), r.get("spr") or r.get("spr_int"))
        if k and k not in out:
            out.append(k)
    return out


def registry_row(repo: str, fond: str, opys: str, spr: str,
                 letter: str = "") -> tuple[dict[str, Any] | None, Path]:
    """Нормалізований рядок однієї справи + шлях реєстру (для повідомлень)."""
    fond_id = fond_id_of(repo, fond)
    path = registry_where(fond_id)
    if not has_registry(fond_id):
        return None, path
    # 🔴 Порівняння в каноні письма (`casekey`): `355a` = `355а`, `1d` = `1д`.
    want = disk_key(opys, spr, letter)
    for r in load_rows(fond_id):
        if disk_key(r.get("opys"), r.get("spr_int"), r.get("spr_letter")) == want:
            return r, path
    return None, path
