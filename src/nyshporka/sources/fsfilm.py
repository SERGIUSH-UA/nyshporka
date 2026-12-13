"""🎞 Дзеркало плівок FamilySearch — і поаркушевий покажчик до них.

Фронтенд (`fsfiles.ru`) — статичний переглядач над чужими файловими сховищами:
сам він нічого не віддає, а тягне з GitHub стиснуте дерево тек регіону й будує
прямі URL на сховище. Кадри там — готові цілі JPEG, без авторизації, cookies й
Referer, тобто на відміну від самого FamilySearch не треба ні сесії, ні
розширення, ні склейки тайлів.

🔑 Але головна цінність не в кадрах, а в `folder_meta`: дерево несе поаркушевий
покажчик плівки — «Л. 6-51 — Киркаешты», «Л. 52-74 — Калфа». Він відповідає
«де метрики мого села» без жодного завантаження, і саме тому `search` тут
шукає по покажчику, а не по назвах тек.

Три пастки, кожна коштувала прогону:

1. 🔴 **`imageBaseUrl` у дереві веде в нікуди.** Поле є, виглядає авторитетно —
   і дає 404 (перевірено запитом: воно лишає `/media/mihailo` у шляху). Робочу
   адресу треба лічити: `rootId` без префікса `/media/mihailo`, приклеєний до
   `/storage`. Довіритись полю означало б порожню теку без пояснення.
2. 🔴 **Форма `folder_meta` різна по регіонах.** У Молдові це список словників
   (покажчик), у Пскові — голий рядок-підпис теки, тобто покажчика немає
   взагалі. Різниця тиха: `.get()` по рядку їде по символах. Тому все йде через
   `meta_entries`, а лічильники рахують окремо записи з «Л.» — інакше
   «з покажчиком 1645» брехало б там, де шукати нічим.
3. 🔴 **`delo` й `soderzhanie` заповнені лише в першому записі блоку** — далі
   порожньо означає «та сама справа». Без протягування 90% записів лишились би
   без шифру.

`ref`: `<регіон>` або `<регіон>/<шлях у дереві>` (остання складова — плівка).
"""
from __future__ import annotations

import csv
import gzip
import io
import json
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any

from nyshporka.sources.base import (
    REDIRECT_LOOP,
    FetchResult,
    Hit,
    Manifest,
    Node,
    NotAnImage,
    ProgressFn,
    Sheet,
    SourceAbout,
    SourceError,
    SourceScope,
    check_frame,
    frame_on_disk_ok,
)
from nyshporka.sources.http import Fetcher, HttpError, TooLarge
from nyshporka.utils.atomic import atomic_write_bytes
from nyshporka.utils.fsname import UnsafeName, safe_filename

SPA_URL = "https://fsfiles.ru/"

#: Стелі дерева регіону: стиснутого блоба з мережі й розпакованого JSON.
#: 🔴 Адресу блоба дає розмітка дзеркала, а не ми, тож за нею може лежати що
#: завгодно — зокрема gzip-бомба, де кілобайти розпаковуються в гігабайти й
#: кладуть процес разом із пам'яттю машини (аудит 29.09.2026). Стелі з
#: великим запасом над справжніми деревами — вони про атаку, не про норму.
MAX_TREE_GZ_BYTES = 256 * 1024 * 1024
MAX_TREE_JSON_BYTES = 1024 * 1024 * 1024


def _gunzip_capped(blob: bytes, cap: int) -> bytes:
    """Розпакувати gzip, але не більше `cap` байтів — інакше `SourceError`."""
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=io.BytesIO(blob)) as gz:
        while True:
            block = gz.read(1 << 20)
            if not block:
                break
            if out.tell() + len(block) > cap:
                raise SourceError(f"дерево регіону розпаковується понад {cap} байт — "
                                  f"це не дерево, а підкинутий файл; кеш не беру")
            out.write(block)
    return out.getvalue()
STORAGE_BASE = "https://geno-dbase.ru/storage"
MEDIA_PREFIX = "/media/mihailo"
SOURCES_TTL = 24 * 3600
#: тайм-аут єдиної спроби оновити СТАРИЙ перелік регіонів — див. `sources`
STALE_REFRESH_S = 15.0
#: Стеля одного кадру: розворот 4000×3000 у JPEG — 1–4 МБ; більше — не кадр.
MAX_FRAME_BYTES = 64 * 1024 * 1024
#: Стеля часу на одну спробу кадру. Типово кадр іде 1–10 с; сервер, що віддає
#: його по краплі довше, тримав процес десятки хвилин (15.10.2026).
FRAME_DEADLINE_S = 120.0

#: «Л. 132-223», «Л. 457-…», «Л. 137».
RANGE_RE = re.compile(r"Л\.\s*(\d+)\s*(?:[-–]\s*(\d+|…|\.\.\.)?)?")


# ── дерево регіону ───────────────────────────────────────────────────────────

def norm_path(path: str) -> str:
    """Ключі дерева — відносні шляхи зі скісною в кінці; корінь = ''."""
    path = path.strip().strip("/")
    return f"{path}/" if path else ""


def parse_sources(spa_html: str) -> list[dict[str, str]]:
    """Реєстр регіонів із живої сторінки переглядача.

    Парситься сторінка, а не зашитий список: регіони там додають, і знімок у
    коді протухав би мовчки — новий архів просто не з'являвся б у застосунку,
    без жодної ознаки, що щось не так.
    """
    consts = dict(re.findall(r"const\s+(\w+)\s*=\s*'([^']*)'\s*;", spa_html))
    block = re.search(r"const GENODB_SOURCES\s*=\s*\[(.*?)\n\s*\];", spa_html, re.S)
    if not block:
        raise SourceError(
            "на сторінці дзеркала немає переліку регіонів — розмітка змінилась")
    out: list[dict[str, str]] = []
    for entry in re.findall(r"\{([^{}]*)\}", block.group(1)):
        def field(key: str, _e: str = entry) -> str | None:
            m = re.search(rf"\b{key}\s*:\s*'([^']*)'", _e)
            if m:
                return m.group(1)
            m = re.search(rf"\b{key}\s*:\s*([A-Z_][A-Z0-9_]*)", _e)
            return consts.get(m.group(1)) if m else None

        name, root_id = field("name"), field("id")
        url, slug = field("url"), field("slug")
        if name and root_id and url and slug:
            out.append({"name": name, "root_id": root_id, "url": url, "slug": slug})
    return out


def meta_entries(raw: Any) -> list[dict[str, str]]:
    """Вміст `folder_meta[<тека>]` → однорідний список записів (див. пастку 2)."""
    if not raw:
        return []
    if isinstance(raw, str):
        # Рядок трактується як `listy`: далі в ньому не знайдеться «Л.», і запис
        # просто не потрапить у відбір кадрів — саме те, що треба.
        return [{"listy": raw}]
    if isinstance(raw, dict):
        return [raw]
    out: list[dict[str, str]] = []
    for e in raw:
        if isinstance(e, dict):
            out.append(e)
        elif e:
            out.append({"listy": str(e)})
    return out


def entry_name(listy: str) -> str:
    """«Л. 132-223 - Резина» → «Резина»."""
    parts = re.split(r"\s+-\s+", listy, maxsplit=1)
    return parts[1].strip() if len(parts) > 1 else ""


def entry_range(listy: str) -> tuple[int, int | None] | None:
    """«Л. 132-223» → (132, 223); «Л. 457-…» → (457, None); «Л. 137» → (137, 137)."""
    m = RANGE_RE.search(listy)
    if not m:
        return None
    start, tail = int(m.group(1)), m.group(2)
    if tail is None:
        return (start, start) if "-" not in listy.split(" - ")[0] else (start, None)
    if tail.isdigit():
        return start, int(tail)
    return start, None


def film_entries(tree: dict[str, Any], path: str, film: str) -> list[dict[str, Any]]:
    """Записи покажчика плівки: протягнутий шифр і закриті межі.

    Відкриту межу («Л. 457-…») закриваємо сусідом по цій же плівці, а не «до
    кінця плівки»: інакше один запис тягнув би пів справи чужих сіл — тобто
    відповідь «метрики вашого села на кадрах 457-991» була б хибною на 400
    аркушів, і хибною правдоподібно.
    """
    parent = tree.get(norm_path(path), {})
    meta = meta_entries((parent.get("folder_meta") or {}).get(film))
    frames = len((tree.get(norm_path(path) + film + "/") or {}).get("files") or [])
    out: list[dict[str, Any]] = []
    delo = soder = ""
    for e in meta:
        delo = (e.get("delo") or "").strip() or delo
        soder = (e.get("soderzhanie") or "").strip() or soder
        listy = (e.get("listy") or "").strip()
        rng = entry_range(listy)
        out.append({"film": film, "path": norm_path(path) + film, "frames": frames,
                    "delo": delo, "soder": soder, "listy": listy,
                    "name": entry_name(listy),
                    "start": rng[0] if rng else None,
                    "end": rng[1] if rng else None,
                    "end_inferred": False})
    for i, r in enumerate(out):
        if r["start"] is not None and r["end"] is None:
            nxt = next((o["start"] for o in out[i + 1:]
                        if o["start"] and o["start"] > r["start"]), None)
            r["end"] = (nxt - 1) if nxt else frames
            r["end_inferred"] = True
    return out


#: Покажчик-супутник регіону поруч із його деревом (`<регіон>.json.gz`).
INDEX_SUFFIX = ".index.tsv.gz"
INDEX_COLS = ("region", "film", "path", "delo", "soder", "name", "listy",
              "start", "end", "end_inferred", "frames")


def _decode_tree(blob: Path) -> dict[str, Any]:
    """Дерево регіону з кешованого блоба — без запису в екземпляр."""
    data = json.loads(_gunzip_capped(blob.read_bytes(),
                                     MAX_TREE_JSON_BYTES).decode("utf-8"))
    tree: dict[str, Any] = data["tree"]
    tree["_rootId"] = data.get("rootId", "")
    return tree


def _flat(v: Any) -> str:
    """Табуляція й переводи рядка в полі розірвали б TSV — рядок зсунувся б."""
    return " ".join(str(v or "").split())


def _fold(s: str) -> str:
    return s.casefold().replace("ё", "е").replace("є", "е").replace("i", "и")


class FilmMirrorSource:
    """Дзеркало плівок FS. Дерева регіонів кешуються в робочому просторі."""

    id = "fsfilm"
    label = "Дзеркало плівок FamilySearch"
    caps = frozenset({"search", "browse", "manifest", "fetch"})
    about = SourceAbout(
        answers="де метрики мого села на плівках — і кадри плівки без входу в сервіс",
        gives="плівку й діапазон листів за поаркушевим покажчиком; кадри",
        not_gives="регіонів без покажчика; сіл, що стоять на плівці не першою "
                  "парафією; масового завантаження з самого сервісу",
        where_class="дзеркало плівок",
        scope=SourceScope(note="лише регіони з поаркушевим покажчиком — перелік у "
                               "`basis.regions`"),
        match_on=("sheet_place",), match_how="substring",
        zero_means="у покажчику оглянутих регіонів немає місця з таким підрядком; "
                   "для регіону без покажчика — «покажчика немає», а не «села немає»",
        pitfalls=("назва — як у покажчику плівки: однойменне село іншого регіону "
                  "приходить без попередження («Бахмут» дає молдовське)",
                  "покажчик тримає лише першу парафію плівки",
                  "дзеркало обрізає великі файли при збіжному розмірі"))

    CACHE_REL = Path("data") / "cache" / "fsfiles"

    def __init__(self, workspace: Path | None = None, *,
                 fetcher: Fetcher | None = None,
                 cache_dir: Path | None = None) -> None:
        self.workspace = Path(workspace) if workspace else None
        self.http = fetcher or Fetcher(delay=0.0)
        self._cache = Path(cache_dir) if cache_dir else None
        self._trees: dict[str, dict[str, Any]] = {}
        self._sources: list[dict[str, str]] | None = None

    @property
    def cache_dir(self) -> Path:
        if self._cache is not None:
            return self._cache
        if self.workspace is None:
            raise SourceError("дзеркалу плівок потрібен робочий простір для кешу дерев")
        return self.workspace / self.CACHE_REL

    # ── реєстр і дерева ──────────────────────────────────────────────────────

    def sources(self, *, refresh: bool = False) -> list[dict[str, str]]:
        if self._sources is not None and not refresh:
            return self._sources
        cached = self.cache_dir / "sources.json"
        have = cached.is_file()
        if not refresh and have and time.time() - cached.stat().st_mtime < SOURCES_TTL:
            self._sources = json.loads(cached.read_text(encoding="utf-8"))
            return self._sources
        # 🔴 Перелік регіонів — лише карта «регіон → сховище», і міняється він
        # рідко, а кадри йдуть з іншого хоста. Коли старий перелік є, сайт-каталог
        # питається ОДНІЄЮ короткою спробою: звичайний клієнт на мовчазному хості
        # робить кілька спроб по 15 + 60 с, і `nysh get fsfilm` висів десятки
        # хвилин, хоча сховище кадрів було живе (14.10.2026, fsfiles.ru мовчав).
        http = self.http
        if have and type(http) is Fetcher:
            http = Fetcher(delay=0.0, timeout=STALE_REFRESH_S, attempts=1)
        try:
            html = http.get(SPA_URL).text
        except HttpError as exc:
            if have:
                self._sources = json.loads(cached.read_text(encoding="utf-8"))
                return self._sources
            raise SourceError(_dzerkalo_movchyt("перелік регіонів", exc)) from exc
        self._sources = parse_sources(html)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        cached.write_text(json.dumps(self._sources, ensure_ascii=False),
                          encoding="utf-8")
        return self._sources

    def source(self, slug: str) -> dict[str, str]:
        for s in self.sources():
            if s["slug"] == slug:
                return s
        known = ", ".join(sorted(s["slug"] for s in self.sources()))
        raise SourceError(f"регіону {slug!r} немає. Є: {known}")

    def tree(self, slug: str, *, refresh: bool = False) -> dict[str, Any]:
        if slug in self._trees and not refresh:
            return self._trees[slug]
        blob = self.cache_dir / f"{slug}.json.gz"
        # 🔴 Нульовий блоб — слід обірваного запису (скінчився диск, Ctrl-C), і
        # він отруйний: `exists()` каже «є», докачки не буде ніколи, а регіон
        # тихо випадає з обходу під виглядом помилки. Порожній файл = кешу нема.
        if blob.exists() and blob.stat().st_size == 0:
            blob.unlink()
        if refresh or not blob.exists():
            src = self.source(slug)
            try:
                buf = io.BytesIO(self.http.get(src["url"],
                                               max_bytes=MAX_TREE_GZ_BYTES).content)
            except HttpError as exc:
                if isinstance(exc, TooLarge):
                    raise           # завеликий блоб — не мовчання дзеркала, а підкинутий файл
                raise SourceError(_dzerkalo_movchyt(f"дерево регіону {slug}", exc)) from exc
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            tmp = blob.with_name(blob.name + ".part")
            try:
                tmp.write_bytes(buf.getvalue())
                tmp.replace(blob)
            finally:
                tmp.unlink(missing_ok=True)
        tree = _decode_tree(blob)
        self._trees[slug] = tree
        return tree

    def _region_index(self, slug: str) -> Path | None:
        """Покажчик-супутник регіону: лише поаркушеві записи, стиснутим TSV.

        🔴 Пошук розгортав дерева всіх кешованих регіонів цілком: 28 дерев —
        40 МБ на диску, 4,4 ГБ у пам'яті процесу й 12 с на кожен пошук (замір
        07.10.2026). Шукає ж він лише назви з поаркушевого покажчика, а той є в
        одному регіоні з двадцяти восьми. Тож дерево розгортається ОДИН раз —
        коли воно новіше за супутника, — і зразу відпускається; далі пошук
        читає кілька мегабайтів рядків.

        Супутник лежить поруч із деревом і перебудовується сам, щойно дерево
        оновили (`tree(refresh=True)` пише новий файл). Регіону без кешованого
        дерева — `None`.
        """
        blob = self.cache_dir / f"{slug}.json.gz"
        if not blob.is_file() or not blob.stat().st_size:
            return None
        idx = self.cache_dir / f"{slug}{INDEX_SUFFIX}"
        if idx.is_file() and idx.stat().st_mtime_ns >= blob.stat().st_mtime_ns:
            return idx
        # ⚠ Не через `tree()`: той тримає дерево в екземплярі, і пошук по всіх
        # регіонах тримав би їх усі разом — рівно ті гігабайти.
        tree = self._trees.get(slug) or _decode_tree(blob)
        buf = io.StringIO()
        w = csv.writer(buf, delimiter="\t", lineterminator="\n")
        w.writerow(INDEX_COLS)
        for path, nd in tree.items():
            if not isinstance(nd, dict) or not nd.get("folder_meta"):
                continue
            for film in nd["folder_meta"]:
                for r in film_entries(tree, path.rstrip("/"), film):
                    if r["start"] is None or not r["name"]:
                        continue
                    w.writerow([slug, film, r["path"], _flat(r["delo"]), _flat(r["soder"]),
                                _flat(r["name"]), _flat(r["listy"]), r["start"],
                                "" if r["end"] is None else r["end"],
                                int(bool(r["end_inferred"])), r["frames"] or ""])
        del tree
        atomic_write_bytes(idx, gzip.compress(buf.getvalue().encode("utf-8")))
        return idx

    # ── адресація ────────────────────────────────────────────────────────────

    @staticmethod
    def split_ref(ref: str) -> tuple[str, str]:
        parts = [p for p in ref.replace("\\", "/").split("/") if p]
        if not parts:
            raise SourceError("порожня адреса")
        return parts[0], "/".join(parts[1:])

    @staticmethod
    def parse_url(url: str) -> str:
        """`https://fsfiles.ru/#moldova%2F…%2F2086525` → `moldova/…/2086525`."""
        frag = urllib.parse.urlparse(url).fragment or url.split("#", 1)[-1]
        parts = [p for p in urllib.parse.unquote(frag).split("/") if p]
        if not parts:
            raise SourceError(f"у посиланні немає шляху: {url!r}")
        return "/".join(parts)

    def frame_url(self, slug: str, path: str, name: str) -> str:
        """Робоча адреса кадру. НЕ `imageBaseUrl` із дерева — див. пастку 1."""
        root = self.source(slug)["root_id"]
        if not root.startswith(MEDIA_PREFIX):
            raise SourceError(
                f"несподіваний rootId {root!r} — правило /storage не діє, і "
                f"вгадувати адресу тут не можна")
        rel = root[len(MEDIA_PREFIX):] + norm_path(path) + name
        return STORAGE_BASE + urllib.parse.quote(rel)

    # ── контракт ─────────────────────────────────────────────────────────────

    def browse(self, ref: str | None = None) -> list[Node]:
        if not ref:
            return [Node(ref=s["slug"], label=s["name"]) for s in self.sources()]
        slug, path = self.split_ref(ref)
        tree = self.tree(slug)
        key = norm_path(path)
        nd = tree.get(key)
        if nd is None:
            raise SourceError(f"теки немає у дереві регіону {slug}: {path!r}")
        out: list[Node] = []
        for name in nd.get("folders") or []:
            sub = tree.get(key + name + "/") or {}
            n_files = len(sub.get("files") or [])
            out.append(Node(
                ref=f"{slug}/{key}{name}",
                label=name,
                # Тека з кадрами і без — різні речі для користувача: перша це
                # плівка, яку качають, друга — просто рівень дерева.
                kind="case" if n_files else "folder",
                frames=n_files or None))
        return out

    def search(self, q: str, *, limit: int = 30, regions: list[str] | None = None
               ) -> list[Hit]:
        """Пошук по поаркушевому покажчику — без жодного завантаження.

        🔴 Шукаються тільки регіони, чиї дерева вже в кеші. Тягнути всі (десятки
        мегабайтів) заради одного запиту не можна, але й мовчати про це не
        можна: інакше нуль означав би «немає», хоча дивились у трьох регіонах
        із двадцяти. Тому перелік оглянутого повертається у `note` кожної
        знахідки, а порожній кеш — це відмова, а не нуль.

        ⚠ Назва в покажчику — це те, що написав укладач плівки, а не звірений
        топонім. Спіймано на «Резині»: у Молдові два різні села з назвами, що в
        російській передачі збігаються, і покажчик веде не туди, куди читається.
        Приймач простий і дешевий — подивитись сусідні записи того самого тому:
        вони називають округу, і округа розрізняє те, чого не розрізняє назва.
        """
        needle = _fold(q).strip()
        if not needle:
            return []
        slugs = regions or [p.name[:-len(".json.gz")]
                            for p in sorted(self.cache_dir.glob("*.json.gz"))
                            if p.is_file() and p.stat().st_size]
        if not slugs:
            # Дерев немає — але покажчик є, він їде разом із пакетом.
            return self._search_bundled(needle, limit)
        out: list[Hit] = []
        for slug in slugs:
            try:
                idx = self._region_index(slug)
            except (SourceError, OSError, ValueError, KeyError):
                continue
            if idx is None:
                continue
            with gzip.open(idx, "rt", encoding="utf-8", newline="") as fh:
                for row in csv.DictReader(fh, delimiter="\t"):
                    if needle not in _fold(row["name"]):
                        continue
                    out.append(Hit(
                        source=self.id,
                        ref=f"{slug}/{row['path']}",
                        title=f"{row['name']} · {row['listy']}",
                        years=row["soder"],
                        place=row["name"],
                        shifra=row["delo"],
                        frames=int(row["frames"]) if row["frames"].isdigit() else None,
                        acquirable=True,
                        note=f"плівка {row['film']}, регіон {slug}"))
                    if len(out) >= limit:
                        return out
        return out

    # ── вкладений покажчик ───────────────────────────────────────────────────
    @staticmethod
    def bundled_index() -> tuple[Path, Path] | None:
        """(стиснений TSV, сайдкар) поаркушевого покажчика в пакеті."""
        d = Path(__file__).resolve().parent.parent / "archives" / "data"
        blob = d / "fsfilm_sheet_index.tsv.gz"
        meta = d / "fsfilm_sheet_index.json"
        return (blob, meta) if blob.is_file() else None

    def catalog_source(self) -> tuple[str, dict[str, Any]]:
        """Звідки береться покажчик: `workspace` (дерева регіонів) чи `bundled`.

        Ім'я спільне з ARCHIUM навмисно: «на чому шукали» — питання до будь-якого
        джерела з каталогом, і відповідь на нього збирає один код у `catalog.search`.
        Два різні імені означали б, що знаменник для одного джерела показують, а
        для другого мовчки ні.
        """
        cached = sorted(p.stem.replace(".json", "") for p in
                        self.cache_dir.glob("*.json.gz")
                        if p.is_file() and p.stat().st_size)
        if cached:
            # 🔴 Які саме регіони в кеші — і є знаменник цього джерела: пошук
            # дивиться тільки в них, і мовчання про це перетворює «не
            # знайшлось» на «не існує».
            return "workspace", {"regions": cached}
        got = self.bundled_index()
        if got is None:
            return "none", {}
        try:
            meta = json.loads(got[1].read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {}
        return "bundled", {"taken": meta.get("taken", ""),
                           "rows": meta.get("rows"),
                           "regions": list(meta.get("regions") or {}),
                           "places": meta.get("places")}

    def _search_bundled(self, needle: str, limit: int) -> list[Hit]:
        """Пошук по вкладеному покажчику — без жодного завантаження.

        🔴 Саме він робить відповідь «де метрики мого села» доступною одразу
        після встановлення. Дерево одного регіону важить від мегабайта до
        чотирнадцяти; тягнути їх усі заради одного запиту не можна, а без них
        покажчика не було б узагалі.
        """
        got = self.bundled_index()
        if got is None:
            raise SourceError(
                "покажчика немає ні в кеші, ні в пакеті — нуль тут нічого не "
                "означав би. Подивіться регіон: `nysh browse fsfilm`.")
        _, info = self.catalog_source()
        taken = info.get("taken") or ""
        out: list[Hit] = []
        with gzip.open(got[0], "rt", encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                if needle not in _fold(row["name"]):
                    continue
                lo, hi = row["start"], row["end"]
                # `listy` у зрізі немає — він відновлюється дослівно, і місця
                # в файлі не займає.
                listy = f"Л. {lo}-{hi} - {row['name']}"
                out.append(Hit(
                    source=self.id,
                    ref=f"{row['region']}/{row['path']}",
                    title=f"{row['name']} · {listy}",
                    years=row.get("soder") or "",
                    place=row["name"],
                    shifra=row.get("delo") or "",
                    frames=int(row["frames"]) if (row.get("frames") or "").isdigit() else None,
                    acquirable=True,
                    note=f"плівка {row['film']}, регіон {row['region']}"
                         + (f" · покажчик від {taken}" if taken else "")))
                if len(out) >= limit:
                    break
        return out

    def manifest(self, ref: str) -> Manifest:
        slug, path = self.split_ref(ref)
        tree = self.tree(slug)
        nd = tree.get(norm_path(path))
        if nd is None:
            raise SourceError(f"теки немає у дереві регіону {slug}: {path!r}")
        files = list(nd.get("files") or [])
        key = norm_path(path).rstrip("/")
        parent, _, film = key.rpartition("/")
        rows = film_entries(tree, parent, film) if film else []
        sheets = tuple(
            Sheet(frm=r["start"], to=r["end"] or r["start"],
                  label=" ".join(x for x in (r["name"], r["delo"], r["soder"]) if x)
                        + (" ~межа з сусіда" if r["end_inferred"] else ""))
            for r in rows if r["start"] is not None)
        return Manifest(
            source=self.id, ref=ref,
            title=f"плівка {film}" if film else path,
            frames=len(files), sheets=sheets,
            meta={"region": slug, "path": norm_path(path), "files": files,
                  # Скільки записів покажчика справді поаркушеві, а скільки —
                  # просто підписи теки. Без цього розрізнення «покажчик є»
                  # обіцяло б відповідь там, де її немає.
                  "sheet_rows": len(sheets), "meta_rows": len(rows)})

    def fetch(self, ref: str, dest: Path, *,
              frames: tuple[int, int] | None = None,
              on_progress: ProgressFn | None = None) -> FetchResult:
        slug, path = self.split_ref(ref)
        man = self.manifest(ref)
        raw = man.meta.get("files")
        files: list[str] = [str(x) for x in raw] if isinstance(raw, list) else []
        if frames:
            # Кадри рахуються з одиниці — так їх нумерує і покажчик аркушів, і
            # сам користувач; зсув на один тут означав би читати не те село.
            lo, hi = frames
            files = files[max(0, lo - 1):hi]
        dest = Path(dest)
        dest.mkdir(parents=True, exist_ok=True)
        res = FetchResult(dest=dest)
        total = len(files)
        # 🔴 Спинятись після серії невдач, а не молотити ретраями. Хост тут —
        # приватний одинак, і різниця між «нас відсікли» та «сервер ліг» ззовні
        # не видна; у обох випадках правильна дія одна — припинити.
        misses = 0
        with self.http.client() as c:
            for done, name in enumerate(files, 1):
                # 🔴 Ім'я з чужого JSON — не компонент шляху, доки не перевірене:
                # `..\\..\\x` у дереві регіону писало б тіло відповіді сервера
                # поза текою справи.
                try:
                    name = safe_filename(name)
                except UnsafeName as exc:
                    res.errors.append(str(exc))
                    continue
                dst = dest / name
                # Лежить і справді кадр — не качаємо. Сторінку помилки, що
                # лягла кадром до цієї перевірки, повтор перекачує.
                if dst.is_file() and frame_on_disk_ok(dst):
                    res.skipped += 1
                else:
                    try:
                        blob = self.http.get(self.frame_url(slug, path, name), client=c,
                                             max_bytes=MAX_FRAME_BYTES,
                                             deadline_s=FRAME_DEADLINE_S).content
                        check_frame(blob)
                        # 🔴 Через `.part`: обрив посеред запису лишав кадр
                        # ненульового розміру, і перевірка «вже є» вище
                        # рахувала його завантаженим назавжди — недокачаний
                        # аркуш виявлявся аж на HTR, через тижні.
                        atomic_write_bytes(dst, blob)
                        res.frames += 1
                        res.bytes += len(blob)
                        misses = 0
                    except (HttpError, OSError, NotAnImage) as exc:
                        res.errors.append(f"{name}: {exc}")
                        if res.blame(exc) == REDIRECT_LOOP:
                            # Петля — налаштування сховища, а не кадру: решта
                            # кадрів упреться в неї так само.
                            res.errors.append(
                                "сховище кадрів дзеркала переадресовує по колу — "
                                "зламане налаштування сервера дзеркала, решту кадрів "
                                "не питаю. Ті самі плівки є на самому FamilySearch.")
                            break
                        misses += 1
                        if misses >= 10:
                            res.errors.append(
                                "10 кадрів поспіль не взялись — спиняюсь. "
                                "Перевірити, чи хост живий, пробою з іншого IP.")
                            break
                if on_progress:
                    on_progress(done=done, total=total, unit="кадр")
        return res


def _dzerkalo_movchyt(shcho: str, exc: Exception) -> str:
    """Чому дзеркало не віддало перелік чи дерево — словами, з наступним кроком.

    🔴 Це стороннє дзеркало, а не FamilySearch: його відмова нічого не каже про
    доступність плівки на самому FamilySearch, і плутати їх — закривати
    напрям, якого не перевіряли.
    """
    from nyshporka.sources.base import CAUSE_TEXT, cause_of

    return (f"дзеркало плівок не віддало {shcho}: {CAUSE_TEXT[cause_of(exc)]}. "
            f"Це стороннє дзеркало, не FamilySearch — про саму плівку його відмова "
            f"нічого не каже. Перевірити з іншої мережі: NYSHPORKA_PROXY_URL")
