"""🌐 Відомі джерела сканів без власного модуля: адреса → зйомка пулу → адреса.

Кожне джерело тут — лише розбір адреси: хост, шлях і стабільний ідентифікатор
одиниці (книги, файла, тому). Ні мережі, ні завантажувачів: модуль кличуть і
клієнт (`share.publish._ref_z_adresy` — `--link` і паспорт справи), і сервер
Супряги (зйомка з посилань старих клієнтів, адреса сканів на картці). Одне
правило на обох кінцях — бо розійдуться, і та сама адреса з клієнта стане
зйомкою, а з сервера ні.

Формати звірено з живими сайтами 30.11.2026 (приклади — у тестах):

- **OpenHeritage** (`openheritage.online/<мова>/sources/<uuid>`): зйомка —
  джерело за UUID. Без мовного префікса й `ru` сайт переводить на `/en/`;
  сторінка `/documents/<uuid>` — інший UUID, джерела без запиту не назве.
- **Google Drive**: `/file/d/<id>` — файл (зйомка). Тека (`/drive/folders/<id>`)
  і `open?id=` — лише посилання: сайт відкриває `/file/d/<id теки>` теж, тож за
  шляхом файл від теки напевно не відрізнити, а тека тримає багато справ.
- **Flickr**: альбом `/photos/<власник>/albums|sets/<id>`. Канонічна адреса
  потребує власника (чужий дає 403), тож він іде в ідентифікатор.
- **Internet Archive** (`archive.org/details|download|stream|embed/<id>`): запис.
  Колекцію з адреси не відрізнити (лише API) — зйомкою вона стає однаково, але
  склеюються лише зйомки однієї книги, тож шкода обмежена.
- **Matricula** (`data.matricula-online.eu/<мова>/<країна>/<дієцезія>/<парафія>/<книга>/`):
  книга — увесь шлях після мови (номер книги повторюється між парафіями).
  Регістр шляху значущий, коми бувають закодовані двічі.
- **epaveldas.lt**: `preview?id=<id>` і стара `object/recordDescription/<постачальник>/<id>`.
  Ідентифікатор непрозорий (`1307/1/18`, `LVIA_669_1_191`).
- **Raduraksti** (`raduraksti.arhivi.lv/objects/<шлях через :>:<id>`): об'єкт — останнє
  число; середина шляху — лише хлібні крихти.

🔴 Нове джерело — і тут, і в `REF_SOURCES` сервера (`app/gates.py`), інакше пул
його `refs` мовчки відкидає.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import ParseResult, parse_qs, quote, unquote, urlparse


@dataclass(frozen=True)
class Ziomka:
    """Зйомка з адреси: джерело, ідентифікатор для пулу й канонічна адреса."""

    source: str
    ref: str
    url: str
    #: Чи доводить ідентифікатор «та сама зйомка». Тека Google Drive — ні.
    identity: bool = True


#: Людські назви джерел цього модуля (власні назви — без перекладу).
NAMES = {
    "openheritage": "OpenHeritage",
    "gdrive": "Google Drive",
    "flickr": "Flickr",
    "ia": "Internet Archive",
    "matricula": "Matricula",
    "epaveldas": "epaveldas.lt",
    "raduraksti": "Raduraksti",
}
SOURCES = tuple(NAMES)

#: Види ідентифікаторів, що зйомки НЕ доводять: на одну теку посилаються різні справи.
NOT_IDENTITY = ("gdrive:folder", "gdrive:item")

_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_UUID_RE = re.compile(rf"^{_UUID}$")
_OH_HOST = re.compile(r"^(?:www\.)?openheritage\.online$", re.I)
_OH_PATH = re.compile(rf"^/(?:[a-z]{{2}}/)?sources/({_UUID})(?:/|$)", re.I)

_GD_HOST = re.compile(r"^(?:drive|docs)\.google\.com$", re.I)
_GD_ID = r"[A-Za-z0-9_-]{25,}"
_GD_ID_RE = re.compile(rf"^{_GD_ID}$")
_GD_FILE = re.compile(rf"^/file/(?:u/\d+/)?d/({_GD_ID})(?:/|$)")
_GD_FOLDER = re.compile(rf"^/drive/(?:u/\d+/|mobile/)?folders/({_GD_ID})(?:/|$)")

_FL_HOST = re.compile(r"^(?:www\.)?flickr\.com$", re.I)
_FL_OWNER = r"[A-Za-z0-9_.@-]+"
_FL_OWNER_RE = re.compile(rf"^{_FL_OWNER}$")
_FL_PATH = re.compile(rf"^/photos/({_FL_OWNER})/(?:albums|sets)/(\d{{6,25}})(?:/|$)")

_IA_HOST = re.compile(r"^(?:www\.)?archive\.org$", re.I)
_IA_ID = r"[A-Za-z0-9][A-Za-z0-9._-]{4,99}"
_IA_ID_RE = re.compile(rf"^{_IA_ID}$")
_IA_PATH = re.compile(rf"^/(?:details|download|stream|embed)/({_IA_ID})(?:/|$)")

_MA_HOST = re.compile(r"^data\.matricula-online\.eu$", re.I)
_MA_SEG = r"[^/?#\s]+"
_MA_SEG_RE = re.compile(r"^[A-Za-z0-9_,.\-]+$")

_EP_HOST = re.compile(r"^(?:www\.)?epaveldas\.lt$", re.I)
_EP_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_./-]{0,99}$")
_EP_LEGACY = re.compile(r"^/object/recordDescription/[A-Za-z0-9_-]+/(.+?)/?$")

_RA_HOST = re.compile(r"^raduraksti\.arhivi\.lv$", re.I)
_RA_PATH = re.compile(r"^/objects/(?:\d+:)*?(\d+)/?$")


def _parse(url: str) -> ParseResult | None:
    raw = str(url or "").strip()
    if not raw:
        return None
    try:
        p = urlparse(raw if "://" in raw else "https://" + raw)
    except ValueError:
        return None
    if p.scheme not in ("http", "https") or p.username or p.password:
        return None
    return p


def openheritage(uuid: str) -> Ziomka:
    u = uuid.lower()
    return Ziomka("openheritage", f"source:{u}", f"https://openheritage.online/uk/sources/{u}")


def gdrive(kind: str, ident: str) -> Ziomka:
    url = {"file": f"https://drive.google.com/file/d/{ident}/view",
           "folder": f"https://drive.google.com/drive/folders/{ident}",
           "item": f"https://drive.google.com/open?id={ident}"}[kind]
    return Ziomka("gdrive", f"{kind}:{ident}", url, identity=f"gdrive:{kind}" not in NOT_IDENTITY)


def flickr(owner: str, album: str) -> Ziomka:
    return Ziomka("flickr", f"album:{owner}/{album}",
                  f"https://www.flickr.com/photos/{owner}/albums/{album}")


def ia(ident: str) -> Ziomka:
    return Ziomka("ia", f"item:{ident}", f"https://archive.org/details/{ident}")


def matricula(path: str) -> Ziomka:
    url = "https://data.matricula-online.eu/de/" + "/".join(
        quote(s, safe=",._-") for s in path.split("/")) + "/"
    return Ziomka("matricula", f"book:{path}", url)


def epaveldas(ident: str) -> Ziomka:
    return Ziomka("epaveldas", f"id:{ident}",
                  f"https://www.epaveldas.lt/preview?id={quote(ident, safe='')}")


def raduraksti(obj: str) -> Ziomka:
    return Ziomka("raduraksti", f"object:{obj}", f"https://raduraksti.arhivi.lv/objects/1:{obj}")


def _decode(s: str) -> str:
    """Розкодувати до кінця: Matricula буває з `%252C` (кома, закодована двічі)."""
    for _ in range(3):
        nove = unquote(s)
        if nove == s:
            break
        s = nove
    return s


def from_url(url: str) -> Ziomka | None:
    """Зйомка з адреси одного з джерел модуля; чужий хост чи інша форма — None."""
    p = _parse(url)
    if p is None:
        return None
    host = (p.hostname or "").lower()
    if _OH_HOST.match(host):
        m = _OH_PATH.match(p.path)
        return openheritage(m.group(1)) if m else None
    if _GD_HOST.match(host):
        if m := _GD_FILE.match(p.path):
            return gdrive("file", m.group(1))
        if m := _GD_FOLDER.match(p.path):
            return gdrive("folder", m.group(1))
        ident = (parse_qs(p.query).get("id") or [""])[0]
        if _GD_ID_RE.match(ident):
            # `uc?id=` — завантаження, тобто файл; `open?id=` веде і на теку.
            return gdrive("file" if p.path.rstrip("/") == "/uc" else "item", ident)
        return None
    if _FL_HOST.match(host):
        m = _FL_PATH.match(unquote(p.path))
        return flickr(m.group(1), m.group(2)) if m else None
    if _IA_HOST.match(host):
        m = _IA_PATH.match(p.path)
        return ia(m.group(1)) if m else None
    if _MA_HOST.match(host):
        seg = [_decode(s) for s in p.path.split("/") if s]
        # Мова + країна, дієцезія, парафія, книга. Три після мови — парафія, не книга.
        if len(seg) == 5 and re.fullmatch(r"[a-z]{2}", seg[0]) and all(
                _MA_SEG_RE.match(s) for s in seg[1:]):
            return matricula("/".join(seg[1:]))
        return None
    if _EP_HOST.match(host):
        if p.path.rstrip("/") == "/preview":
            ident = _decode((parse_qs(p.query).get("id") or [""])[0])
        elif m := _EP_LEGACY.match(p.path):
            ident = _decode(m.group(1))
        else:
            return None
        return epaveldas(ident) if _EP_ID_RE.match(ident) and ".." not in ident else None
    if _RA_HOST.match(host):
        m = _RA_PATH.match(p.path)
        return raduraksti(m.group(1)) if m else None
    return None


def from_ref(ref: str) -> Ziomka | None:
    """Назад з `<джерело>:<вид>:<ідентифікатор>` — лише перевірені форми."""
    source, _, body = str(ref or "").strip().partition(":")
    kind, _, ident = body.partition(":")
    if not ident:
        return None
    if source == "openheritage" and kind == "source" and _UUID_RE.match(ident):
        return openheritage(ident)
    if source == "gdrive" and kind in ("file", "folder", "item") and _GD_ID_RE.match(ident):
        return gdrive(kind, ident)
    if source == "flickr" and kind == "album":
        owner, _, album = ident.partition("/")
        if _FL_OWNER_RE.match(owner) and album.isdigit():
            return flickr(owner, album)
        return None
    if source == "ia" and kind == "item" and _IA_ID_RE.match(ident):
        return ia(ident)
    if source == "matricula" and kind == "book":
        seg = ident.split("/")
        if len(seg) == 4 and all(_MA_SEG_RE.match(s) for s in seg):
            return matricula(ident)
        return None
    if source == "epaveldas" and kind == "id" and _EP_ID_RE.match(ident) and ".." not in ident:
        return epaveldas(ident)
    if source == "raduraksti" and kind == "object" and ident.isdigit():
        return raduraksti(ident)
    return None


def commons_name(url: str) -> str | None:
    """Назва файла Commons із прямої адреси `upload.wikimedia.org` (і мініатюри).

    Назва — сегмент одразу після тек хеша (`<h>/<hh>/`), а не останній: у мініатюри
    останнім стоїть похідна картинка (`page1-330px-<назва>.jpg`).
    """
    p = _parse(url)
    if p is None or (p.hostname or "").lower() not in ("upload.wikimedia.org",
                                                        "thumb.wikimedia.org"):
        return None
    m = re.match(r"^/wikipedia/commons/(?:thumb/)?[0-9a-f]/[0-9a-f]{2}/([^/]+)", p.path)
    if not m:
        return None
    imia = unquote(m.group(1))
    return imia if imia and "/" not in imia else None
