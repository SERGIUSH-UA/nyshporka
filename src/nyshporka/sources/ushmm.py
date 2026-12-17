"""🏛 USHMM — мікрофільми з колекцій Меморіального музею Голокосту США (IIIF).

Навіщо
──────
Музей скопіював на мікрофільм частину фондів обласних архівів України
(колекції RG-31.xxxM «Selected records from …»): метрики й списки єврейських
громад, рабинати, справи міських управ. Частину плівок викладено в каталозі
collections.ushmm.org переглядачем IIIF без входу. Кадр — сторінка повної
роздільності (≈ 2 860 × 4 160), а не зменшена копія.

Адресація (`ref`): маніфест IIIF — `2002.40/114358` або повна адреса
`https://collections.ushmm.org/iiif-otmm/manifest/2002.40/114358`. Номер
маніфеста стоїть у блоці переглядача на сторінці запису каталогу
(`search/catalog/irn…`). Один запис буває на кілька плівок, тобто кілька
маніфестів. Номер кадру — номер полотна в маніфесті, від 1. Ім'я файла —
`ushmm<маніфест>_<кадр>.jpg`: справа буває розкидана на дві плівки, і дві
плівки в одній теці не перетнуться іменами.

🔴 Кадр із чужим початком (замір 17.12.2026)
──────────────────────────────────────────────
Частина файлів на сервері музею починається з 4 096 байт іншого запису того
самого JPEG, а повний кадр іде за ними, від другого маркера SOI. Розмір кадру
за заголовком збігається з полотном маніфеста. Адресу `full/full` сервер
віддає файлом як є, тож декодер ламається вже на перших рядках. Зменшений
рендер сервер перекодовує сам, і з такого файла виходить сірий аркуш (8 221
байт на будь-якій ширині), бо цілої картинки на тій адресі вже немає. Тому:

- кадр береться лише як `full/full`;
- кадр, що не декодується з початку, декодується від наступного SOI. Якщо
  вийшло й розмір збігся з полотном, кадр лягає відрізаним, а в паспорт
  пишуться номери відрізаних кадрів;
- якщо не вийшло, кадр на диск не лягає: перевірка «вже є» читає лише
  початок файла, тож битий кадр під справжнім іменем більше ніколи не
  перекачався б. Повторний `nysh get` бере лише відсутні.

Замір перепису 17.12.2026: плівка 114358 мала 107 таких кадрів із 276,
плівка 114350 — 425 із 595. Відрізаний кадр розкривається цілим: 4 з 4
перевірених оком, розмір збігся з полотном у кожному.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, Any

from nyshporka.sources.base import (
    DamagedImage,
    FetchResult,
    Manifest,
    NotAnImage,
    SourceAbout,
    SourceError,
    SourceScope,
    check_frame,
    frame_on_disk_ok,
)
from nyshporka.sources.http import Fetcher, HttpError, app_ua, offline

if TYPE_CHECKING:
    from nyshporka.sources.base import ProgressFn

HOST = "https://collections.ushmm.org"
MANIFEST = f"{HOST}/iiif-otmm/manifest"

#: Спільна на машину черга до музею. Кадр важить близько мегабайта, тож темп
#: тримає ввічливість, а не швидкість.
RATE_KEY = "collections.ushmm.org"
RATE_MAX = 2
RATE_WINDOW = 1.0

#: Стеля тіла одного кадру. Найбільший кадр перепису 17.12 — 1,4 МБ.
FRAME_MAX_BYTES = 64 * 1024 * 1024
#: Стеля тіла маніфеста: плівка на тисячу кадрів — близько 1 МБ JSON.
MANIFEST_MAX_BYTES = 16 * 1024 * 1024

#: Скільки збоїв хоста поспіль зупиняють прохід. Пошкоджені кадри сюди не
#: рахуються: це вада файла, а не відмова сервера.
MISS_MAX = 10

#: Скільки пізніших SOI пробувати. Чесний JPEG має один, кадр із чужим
#: початком — два; більше означає щось інше, і вгадувати там нічого.
SOI_TRIES = 4

_SOI = b"\xff\xd8\xff"
_REF_RX = re.compile(r"^(?:ushmm:)?(\d{4}\.\d+)/(\d+)/?$")
_URL_RX = re.compile(
    r"^https?://collections\.ushmm\.org/iiif-otmm/manifest/(\d{4}\.\d+)/(\d+)/?(?:[?#].*)?$",
    re.IGNORECASE)


def address_of(ref: str) -> tuple[str, str]:
    """`ref` → (запис, маніфест): `2002.40/114358` → `("2002.40", "114358")`."""
    ref = (ref or "").strip()
    m = _REF_RX.match(ref) or _URL_RX.match(ref)
    if not m:
        raise SourceError(
            f"адреса плівки USHMM — номер маніфеста `<запис>/<маніфест>` "
            f"(`2002.40/114358`) або адреса `{MANIFEST}/…`, а не «{ref}». Номер "
            f"маніфеста стоїть у переглядачі на сторінці запису каталогу")
    return m.group(1), m.group(2)


def manifest_url(acc: str, num: str) -> str:
    return f"{MANIFEST}/{acc}/{num}"


def frame_name(num: str, n: int) -> str:
    return f"ushmm{num}_{n:04d}.jpg"


def canvases_of(doc: Any) -> list[dict[str, Any]]:
    """Полотна маніфеста IIIF Presentation 2: `{"service", "w", "h"}` по порядку.

    🔴 Полотно без адреси служби зображень — відмова цілого маніфеста, а не
    пропуск: номер кадру — позиція в цьому переліку, і викинуте полотно зсунуло
    б нумерацію всіх наступних.
    """
    if not isinstance(doc, dict):
        raise SourceError("маніфест USHMM прийшов не об'єктом — формат змінився")
    seqs = doc.get("sequences") or []
    if not seqs or not isinstance(seqs[0], dict):
        raise SourceError("у маніфесті USHMM немає послідовності кадрів (`sequences`)")
    out: list[dict[str, Any]] = []
    for i, cv in enumerate(seqs[0].get("canvases") or [], 1):
        try:
            res = cv["images"][0]["resource"]
            svc = res.get("service") or {}
            sid = str(svc.get("@id") or svc.get("id") or "").rstrip("/")
        except (KeyError, IndexError, TypeError, AttributeError):
            sid = ""
        if not sid.startswith(f"{HOST}/"):
            raise SourceError(f"полотно {i} маніфеста USHMM без адреси зображення на "
                              f"{HOST} — нумерацію кадрів не довести")
        w, h = cv.get("width"), cv.get("height")
        out.append({"service": sid,
                    "w": int(w) if isinstance(w, int) else None,
                    "h": int(h) if isinstance(h, int) else None})
    return out


@contextmanager
def _strict_pil() -> Iterator[None]:
    """Декодер, що не мовчить про обрізаний кадр, хоч би хто вмикав інше.

    🔴 `ImageFile.LOAD_TRUNCATED_IMAGES` — глобальний прапорець PIL. Увімкнений
    будь-яким сусіднім модулем, він зробив би битий кадр «цілим»: сірий аркуш
    декодується без жодного винятку.
    """
    from PIL import ImageFile

    was = ImageFile.LOAD_TRUNCATED_IMAGES
    ImageFile.LOAD_TRUNCATED_IMAGES = False
    try:
        yield
    finally:
        ImageFile.LOAD_TRUNCATED_IMAGES = was


def _decoded_size(blob: bytes) -> tuple[int, int] | None:
    """Розмір кадру, якщо він декодується ЦІЛКОМ; інакше `None`.

    ⚠ `Image.verify()` тут не годиться: для JPEG він не розкодовує даних скану
    й пропускає саме ту ваду, заради якої ця перевірка є.

    ⚠ Межа перевірки: кадр, обрізаний посеред скану й закритий маркером кінця
    (EOI), libjpeg розкодовує лише з попередженням, а низ заливає сірим, і PIL
    цього не бачить. На USHMM такої вади не заміряно: там обрізаний без EOI
    (PIL відмовляє) або з чужим початком.
    """
    from PIL import Image

    try:
        with _strict_pil(), Image.open(BytesIO(blob)) as im:
            im.load()
            return im.size
    except Exception:  # PIL кидає різне на різні пошкодження
        return None


def repair_jpeg(blob: bytes, *, want: tuple[int | None, int | None] = (None, None)
                ) -> tuple[bytes, int]:
    """Цілий кадр із тіла відповіді: `(кадр, скільки байт відрізано спереду)`.

    Спершу — тіло як є; не декодується — від кожного пізнішого SOI. Кадр
    приймається, лише коли його розмір збігся з полотном маніфеста (`want`):
    інакше від чужого SOI міг би лягти чужий кадр під цим номером. `DamagedImage`,
    якщо цілого кадру потрібного розміру в тілі немає.
    """
    w, h = want

    def fits(size: tuple[int, int] | None) -> bool:
        return size is not None and (w is None or h is None or size == (w, h))

    first = _decoded_size(blob)
    if fits(first):
        return blob, 0
    seen: list[str] = []
    if first is not None:
        seen.append(f"з початку {first[0]}×{first[1]}")
    at = blob.find(_SOI, 1)
    tried = 0
    while at != -1 and tried < SOI_TRIES:
        tried += 1
        size = _decoded_size(blob[at:])
        if fits(size):
            return blob[at:], at
        if size is not None:
            seen.append(f"від байта {at} {size[0]}×{size[1]}")
        at = blob.find(_SOI, at + 1)
    if seen:
        raise DamagedImage(f"цілий кадр у тілі є, але не того розміру ({'; '.join(seen)} "
                           f"замість {w}×{h} за маніфестом) — чужий кадр не беру")
    raise DamagedImage("кадр не декодується ні з початку, ні від жодного пізнішого "
                       "маркера SOI — на сервері він битий")


def _spans(nums: list[int]) -> str:
    """`[1, 2, 3, 7]` → «1–3, 7»."""
    out: list[str] = []
    for n in sorted(set(nums)):
        if out and out[-1].rsplit("–", 1)[-1] == str(n - 1):
            out[-1] = f"{out[-1].split('–')[0]}–{n}"
        else:
            out.append(str(n))
    return ", ".join(out)


class UshmmSource:
    """Кадри плівок USHMM за маніфестом IIIF, з ремонтом кадрів із чужим початком."""

    id = "ushmm"
    label = "USHMM: мікрофільми колекцій (IIIF)"
    caps = frozenset({"manifest", "fetch"})
    about = SourceAbout(
        answers="забрати кадри плівки USHMM (копії фондів обласних архівів), коли "
                "номер маніфеста вже відомий зі сторінки запису каталогу",
        gives="кадри мікрофільму повної роздільності, по сторінці на кадр; назву "
              "плівки з маніфеста",
        not_gives="пошуку по каталогу музею й описів справ — номер маніфеста береться "
                  "зі сторінки запису (`search/catalog/irn…`); меж справ на плівці — "
                  "їх показують мішені на самих кадрах",
        where_class="дзеркало плівок",
        scope=SourceScope(note="мікрофільми USHMM (RG-31.xxxM та інші) — копії частини "
                               "фондів обласних архівів України; лише записи, які "
                               "музей виклав із переглядачем"),
        match_on=(), match_how=None,
        zero_means="джерело не шукає, тож нуля в нього немає; маніфест без кадрів "
                   "означає, що музей не виклав зображень цього запису",
        pitfalls=("частину файлів сервер віддає з 4 КБ чужого JPEG попереду — "
                  "завантажувач відрізає їх; зменшений рендер такого кадру сірий",
                  "підпис плівки в каталозі буває неточним (ф.272 ДАРО підписано "
                  "громадою Березного) — шифру справи брати з мішені на кадрі"))

    def __init__(self, workspace: Path | None = None, *,
                 fetcher: Fetcher | None = None) -> None:
        self.workspace = Path(workspace) if workspace else None
        self._fetcher = fetcher
        self._docs: dict[str, Any] = {}

    def _http(self) -> Fetcher:
        if self._fetcher is not None:
            return self._fetcher
        from nyshporka.core.xrate import CrossProcessLimiter

        lim = CrossProcessLimiter(RATE_KEY, max_events=RATE_MAX, window=RATE_WINDOW)
        return Fetcher(base=HOST, delay=0.0, limiter=lim,
                       headers={"User-Agent": app_ua()})

    def _online(self) -> None:
        # 🔴 Вимкнена мережа — відмова, а не порожня плівка.
        if offline() and self._fetcher is None:
            raise SourceError("мережу вимкнено в цьому середовищі — USHMM не опитано")

    def _doc(self, acc: str, num: str) -> Any:
        url = manifest_url(acc, num)
        if url in self._docs:
            return self._docs[url]
        self._online()
        try:
            r = self._http().get(url, max_bytes=MANIFEST_MAX_BYTES)
        except HttpError as exc:
            if getattr(exc, "status", None) == 404:
                raise SourceError(f"маніфеста {acc}/{num} у USHMM немає (404)") from exc
            raise SourceError(f"USHMM не віддав маніфест {acc}/{num}: {exc}") from exc
        except OSError as exc:
            raise SourceError(f"USHMM не відповів (маніфест {acc}/{num}): {exc}") from exc
        try:
            doc = json.loads(getattr(r, "text", "") or "")
        except ValueError:
            raise SourceError(f"USHMM відповів на маніфест {acc}/{num} не JSON — "
                              f"сторінка-заглушка або формат змінився") from None
        self._docs[url] = doc
        return doc

    def manifest(self, ref: str) -> Manifest:
        """Скільки кадрів на плівці й як вона підписана — до початку качання."""
        acc, num = address_of(ref)
        doc = self._doc(acc, num)
        canv = canvases_of(doc)
        return Manifest(
            source=self.id, ref=f"{acc}/{num}",
            title=str(doc.get("label") or f"USHMM {acc}/{num}"),
            frames=len(canv),
            meta={"url": manifest_url(acc, num), "accession": acc, "manifest": num,
                  "frames_numbering": "номер кадру = номер полотна в маніфесті IIIF, від 1"})

    def fetch(self, ref: str, dest: Path, *, frames: tuple[int, int] | None = None,
              on_progress: ProgressFn | None = None) -> FetchResult:
        """Кадри плівки в теку: `ushmm<маніфест>_<кадр>.jpg`."""
        from nyshporka.cases.acquire import patch_meta
        from nyshporka.utils.atomic import atomic_write_bytes, read_json

        acc, num = address_of(ref)
        canv = canvases_of(self._doc(acc, num))
        dest = Path(dest)
        dest.mkdir(parents=True, exist_ok=True)
        res = FetchResult(dest=dest)
        lo, hi = frames or (1, len(canv))
        todo = list(range(lo, min(hi, len(canv)) + 1))
        repaired: list[int] = []
        damaged: list[int] = []
        misses = 0
        http = self._http()
        self._online()
        with http.client() as c:
            for i, n in enumerate(todo, 1):
                if on_progress is not None:
                    on_progress(done=i - 1, total=len(todo), unit="кадр", note=str(n))
                out = dest / frame_name(num, n)
                if frame_on_disk_ok(out):
                    res.skipped += 1
                    continue
                cv = canv[n - 1]
                url = f"{cv['service']}/full/full/0/default.jpg"
                try:
                    r = http.get(url, client=c, max_bytes=FRAME_MAX_BYTES)
                    blob = bytes(getattr(r, "content", b"") or b"")
                    check_frame(blob)
                    good, cut = repair_jpeg(blob, want=(cv["w"], cv["h"]))
                    atomic_write_bytes(out, good)
                except DamagedImage as exc:
                    res.blame(exc)
                    res.errors.append(f"кадр {n}: {exc}")
                    damaged.append(n)
                    continue
                except (HttpError, OSError, NotAnImage) as exc:
                    res.blame(exc)
                    res.errors.append(f"кадр {n}: {exc}")
                    misses += 1
                    if misses >= MISS_MAX:
                        res.notes.append(f"{MISS_MAX} збоїв поспіль — прохід зупинено; "
                                         f"повтор докачає решту")
                        break
                    continue
                misses = 0
                if cut:
                    repaired.append(n)
                res.frames += 1
                res.bytes += len(good)
        if on_progress is not None:
            on_progress(done=len(todo), total=len(todo), unit="кадр")
        if repaired:
            res.notes.append(f"{len(repaired)} кадрів сервер віддав із чужим початком "
                             f"(4 КБ іншого JPEG) — відрізано, кадр цілий: "
                             f"{_spans(repaired)}")
        # Відрізані кадри — накопичено між проходами: другий прохід бере лише
        # відсутні, і перезаписаний перелік загубив би, що зроблено першим.
        # Тека буває на дві плівки, тож обидва переліки — за маніфестом.
        old = read_json(dest / "meta.json", default={})
        mine = ((old.get("ushmm") or {}) if isinstance(old, dict) else {})
        fixed = dict(mine.get("repaired_prefix") or {})
        was = [int(x) for x in (fixed.get(num) or []) if str(x).isdigit()]
        if was or repaired:
            fixed[num] = sorted(set(was) | set(repaired))
        broken = dict(mine.get("damaged_last_pass") or {})
        broken.pop(num, None)
        if damaged:
            broken[num] = damaged
        manifests = sorted(set(mine.get("manifests") or []) | {manifest_url(acc, num)})
        patch_meta(dest, {"ushmm": {
            "manifests": manifests,
            "frames_numbering": "ushmm<маніфест>_<кадр>.jpg; кадр = номер полотна "
                                "маніфесту IIIF, від 1",
            "repaired_prefix": fixed,
            "damaged_last_pass": broken,
            "checked_at": _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds"),
        }})
        return res
