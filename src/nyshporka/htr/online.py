"""🌐 Сторінка справи з онлайн-оригіналу, коли ні скану, ні PDF на цій машині немає.

Третій шлях після «скан прогону на диску» (`htr_store.resolve_scan_how`) і «PDF у
теці справи» (`htr.view.pdf_page`). Ідея й замір — відгук №32 (30.11.2026): на 56
справах `frames_total` прогону дорівнював `pagecount` файлу Commons, а рендер
сторінки N з Commons збігався з локальним PDF. Людина прибрала локальні PDF, і
гортач на цих справах осліп; так само сліпі справи, узяті з Супряги текстом.

🔴 Відповідність доводиться тим самим правилом, що й для PDF у теці
(`pdfpage.expected_frames` + `check_counts`): кадри прогону лягають на сторінки
файлів Commons лише тоді, коли сума сторінок дорівнює кадрам справи. Archium
називає кадр власним id, і цей id записано в імені кадру (`0037_f351120`). Після
завантаження кадр ще раз звіряється пропорціями з тим, що бачив рушій. Показати
не той аркуш гірше, ніж не показати нічого.

Звідки посилання: прийнята з пулу справа — `shared.refs` і `shared.page_src` у
меті прогону; своя — паспорт теки справи (`share.publish.refs_from_sidecar`,
плюс `fetched_from`/`fetched_ref` завантажувача).

FamilySearch кадр тут не бере: для нього потрібен вхід людини. Відмова називає
адресу, де аркуш видно.

Кеш — `appdirs.cache_dir()/online_frames`: відтворюваний, зі стелею обсягу. У
`data/raw` нічого не пишеться: кеш показу не стає копією справи.

Лише для показу людині (перегляд сторінки, кроп, гортач). Нарізка навчальних
даних мережею не ходить: мініатюра 1920 px не той кадр, який читав рушій.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

#: Вимикач: `off` — онлайн-оригінал не питається зовсім.
ENV_SWITCH = "NYSH_ONLINE_FRAMES"
_OFF = frozenset({"off", "0", "no", "false", "ні"})

CACHE_SUB = "online_frames"
#: Стеля кешу кадрів. Сторінка 1920 px — ~350 КБ, тож це кілька тисяч сторінок.
CACHE_MAX_BYTES = 1 << 30
#: Скільки вірити запам'ятаній кількості сторінок і SHA-1 файла Commons.
INFO_TTL_S = 7 * 86400
#: Стеля одного кадру з мережі.
MAX_IMAGE_BYTES = 40 << 20
#: Допуск пропорцій кадру проти геометрії рушія — відносний.
ASPECT_TOL = 0.02

COMMONS = "commons"
ARCHIUM = "archium"


class OnlineError(RuntimeError):
    """Онлайн-оригіналу немає або відповідність не доведено — з причиною."""


@dataclass(frozen=True)
class Page:
    """Сторінка з онлайн-оригіналу, НЕПОВЕРНУТА (як `view.pdf_page`)."""

    image: Any
    orient: int
    source: str
    #: Для людини й у поле `frame` кропа: «Commons: File:… · с.5».
    label: str
    #: Де цю сторінку видно в джерелі.
    url: str

    def scan_link(self) -> dict[str, str]:
        """Посилання у формі `skanoteka.page_link` — для картки гортача."""
        return {"source": self.source, "scan": self.label.rsplit("· ", 1)[-1],
                "url": self.url, "cite": self.label}


def enabled() -> bool:
    return os.environ.get(ENV_SWITCH, "").strip().lower() not in _OFF


# ── звідки ────────────────────────────────────────────────────────────────


def refs_of(run: str, meta: dict[str, Any]) -> list[dict[str, str]]:
    """Посилання на онлайн-оригінал справи: з картки пулу й з паспорта теки."""
    out: list[dict[str, str]] = []

    def add(r: Any) -> None:
        if not isinstance(r, dict):
            return
        src, ref = str(r.get("source") or ""), str(r.get("ref") or "").strip()
        if not src or not ref:
            return
        if any(x["source"] == src and x["ref"] == ref for x in out):
            return
        out.append({"source": src, "ref": ref, "url": str(r.get("url") or "")})

    shared = _shared(meta)
    for r in shared.get("refs") or []:
        add(r)

    from nyshporka.cases.register import read_sidecar
    from nyshporka.htr.view import _case_dirs
    from nyshporka.share.publish import refs_from_sidecar

    for d in _case_dirs(run, meta):
        with contextlib.suppress(Exception):
            for r in refs_from_sidecar(d):
                add(r)
        side = read_sidecar(d)
        # Паспорт `nysh get`: джерело й адреса в ньому, але `refs_from_sidecar`
        # читає лише поля, які несуть посилання для пулу.
        add({"source": side.get("fetched_from"), "ref": side.get("fetched_ref"),
             "url": side.get("viewer_url") or side.get("fetched_url") or ""})
    return out


def _shared(meta: dict[str, Any]) -> dict[str, Any]:
    """Позначка справи з пулу (`shared` у меті) — або порожньо."""
    got = meta.get("shared")
    return got if isinstance(got, dict) else {}


def _kind(source: str) -> str:
    s = source.lower()
    if s == COMMONS:
        return COMMONS
    if s.startswith(ARCHIUM):
        return ARCHIUM
    if s == "fs" or s.startswith("familysearch"):
        return "fs"
    return ""


# ── головне ──────────────────────────────────────────────────────────────


def page_image(run: str, page: str, *, width: int | None = None) -> Page:
    """Сторінка `page` прогону `run` з онлайн-оригіналу — або `OnlineError`.

    `width` — ширина геометрії рушія до повороту: за нею вибирається ширина
    мініатюри Commons (з тих, які Commons віддає). Рамки масштабує викликач.
    """
    from nyshporka import htr_store as S

    if not enabled():
        raise OnlineError(f"онлайн-оригінал вимкнено ({ENV_SWITCH}=off)")
    meta = S.load_meta(run) or {}
    orient = int(((meta.get("pages") or {}).get(page) or {}).get("orient") or 0)
    refs = refs_of(run, meta)
    by: dict[str, list[dict[str, str]]] = {}
    for r in refs:
        k = _kind(r["source"])
        if k:
            by.setdefault(k, []).append(r)
    if not by:
        raise OnlineError("у паспорті справи й у картці Супряги немає посилання на "
                          "онлайн-оригінал (Commons чи Archium)")
    why: list[str] = []
    # Archium першим: там кадр названо власним id, тобто збіг точний.
    for kind, take in ((ARCHIUM, _archium), (COMMONS, _commons)):
        if kind in by:
            try:
                got = take(run, page, meta, by[kind], orient, width)
            except OnlineError as exc:
                why.append(str(exc))
                continue
            _check_aspect(run, page, got)
            return got
    if "fs" in by:
        why.append(_fs_note(by["fs"], meta, page))
    raise OnlineError("; ".join(why))


# ── Commons ──────────────────────────────────────────────────────────────


#: Спроб на запит. Людина чекає на картинку, тож не шість із відступом, як у
#: завантажувача: друга спроба — і чесна відмова.
ATTEMPTS = 2

_SOURCES: dict[str, Any] = {}

#: Скільки пам'ятати, що джерело не відповідає (мережа, 429, 5xx). Гортач кропить
#: картку за карткою, і без пам'яті кожна чекала б своїх спроб наново. Не на
#: весь процес: `nysh serve` живе днями, і разова відмова вимкнула б онлайн до
#: перезапуску.
DOWN_TTL_S = 120.0
_DOWN: dict[str, tuple[float, str]] = {}


def _guard_down(key: str, label: str) -> None:
    got = _DOWN.get(key)
    if got is not None and time.monotonic() - got[0] < DOWN_TTL_S:
        raise OnlineError(f"{label} щойно не відповів ({got[1]}) — {int(DOWN_TTL_S)} с "
                          f"не питаю знову")


def _note_down(key: str, exc: BaseException) -> bool:
    """Запам'ятати відмову джерела, якщо це збій мережі чи сервера, а не цього запиту."""
    from nyshporka.sources.http import HttpError, TooLarge

    cause: BaseException | None = exc
    while cause is not None and not isinstance(cause, HttpError):
        cause = cause.__cause__
    if (isinstance(cause, HttpError) and not isinstance(cause, TooLarge)
            and (cause.status is None or cause.status == 429 or cause.status >= 500)):
        _DOWN[key] = (time.monotonic(), str(cause))
        return True
    return False


def _offline_guard(what: str) -> None:
    from nyshporka.sources.http import offline

    if offline():
        raise OnlineError(f"мережу вимкнено (NYSHPORKA_NO_NETWORK) — {what} не питається")


def _commons_source() -> Any:
    """Одне джерело на процес: спільна пауза між запитами гортача на 40 кропів."""
    _offline_guard("Commons")
    got = _SOURCES.get(COMMONS)
    if got is None:
        from nyshporka.sources.commons import BASE, CommonsSource
        from nyshporka.sources.http import Fetcher, app_ua

        got = _SOURCES[COMMONS] = CommonsSource(fetcher=Fetcher(
            base=BASE, headers={"User-Agent": app_ua()}, attempts=ATTEMPTS))
    return got


def _disk_name(name: str) -> str:
    """Ім'я, під яким `nysh get` поклав би файл: у такому порядку рендерили PDF."""
    from nyshporka.utils.fsname import safe_filename

    try:
        return safe_filename(name.replace("/", "_"))
    except Exception:
        return name


def _commons_key(name: str) -> str:
    """Назва файла Commons так, як її розрізняє сам Commons."""
    for prefix in ("File:", "Файл:", "file:"):
        name = name.removeprefix(prefix)
    name = " ".join(name.replace("_", " ").split())
    return name[:1].upper() + name[1:]


def _commons(run: str, page: str, meta: dict[str, Any], refs: list[dict[str, str]],
             orient: int, width: int | None) -> Page:
    from nyshporka.htr import pdfpage as P
    from nyshporka.sources.base import SourceError
    from nyshporka.sources.commons import THUMB_WIDTHS
    from nyshporka.sources.http import HttpError

    src = _commons_source()
    _guard_down(COMMONS, "Commons")
    # 🔴 Одна назва Commons у двох написаннях — через «_» і через пробіл — це
    # той самий файл. Паспорт часто несе обидва (назва й адреса файла), і без
    # зведення сторінок рахувалось удвічі: 476 замість 238 (ЦДІАК 127-1014-73).
    by_key: dict[str, str] = {}
    try:
        for r in refs:
            name = src._name(r["ref"])
            by_key.setdefault(_commons_key(name), name)
    except SourceError as exc:
        raise OnlineError(f"Commons: {exc}") from exc
    names = sorted(by_key.values(), key=lambda n: _disk_name(n.replace("_", " ")))
    infos = [_info(src, n) for n in names]
    frames = list(meta.get("pages") or {})
    total = meta.get("frames_total")
    total = int(total) if isinstance(total, (int, float, str)) and str(total).isdigit() else None
    try:
        expect = P.expected_frames(frames, total)
        P.check_counts([i["pages"] for i in infos], expect,
                       what="у файл" + ("і" if len(infos) == 1 else "ах") + " Commons")
        i, index = P.locate_in([x["pages"] for x in infos], P.frame_number(page) or 0)
    except P.PdfPageError as exc:
        raise OnlineError(f"Commons: {exc}") from exc
    info = infos[i]
    widths = sorted(THUMB_WIDTHS) if width and width <= min(THUMB_WIDTHS) else list(THUMB_WIDTHS)
    errors: list[str] = []
    for w in widths:
        url = src.page_thumb_url(info, index, w)
        key = f"commons|{info['sha1'] or info['name']}|{index}|{w}"
        try:
            im = _image(key, lambda u=url: src.http.get(u, max_bytes=MAX_IMAGE_BYTES).content)
        except (HttpError, OSError, OnlineError) as exc:
            if _note_down(COMMONS, exc):
                raise OnlineError(f"Commons не відповідає: {exc}") from exc
            errors.append(f"{w}px: {exc}")
            continue
        human = (f"https://commons.wikimedia.org/w/index.php?title="
                 f"{quote('File:' + info['name'])}&page={index + 1}")
        return Page(image=im, orient=orient, source=COMMONS,
                    label=f"Commons: File:{info['name']} · с.{index + 1}", url=human)
    raise OnlineError(f"Commons не віддав сторінку {index + 1} файла «{info['name']}»: "
                      + "; ".join(errors))


_INFO: dict[str, dict[str, Any]] = {}


def _info(src: Any, name: str) -> dict[str, Any]:
    """`page_info` файла Commons, з кешем у пам'яті й на диску (`INFO_TTL_S`)."""
    from nyshporka.sources.base import SourceError

    hit = _INFO.get(name)
    if hit is not None:
        return hit
    f = _cache_root() / "info" / (hashlib.sha256(name.encode("utf-8")).hexdigest()[:32] + ".json")
    with contextlib.suppress(OSError, ValueError):
        data = json.loads(f.read_text(encoding="utf-8"))
        if (isinstance(data, dict) and data.get("name") == name
                and time.time() - float(data.get("at") or 0) < INFO_TTL_S):
            _INFO[name] = data
            return data
    try:
        data = dict(src.page_info(f"file:{name}"))
    except SourceError as exc:
        _note_down(COMMONS, exc)
        raise OnlineError(f"Commons: {exc}") from exc
    data["at"] = time.time()
    with contextlib.suppress(OSError):
        from nyshporka.utils.atomic import write_json

        f.parent.mkdir(parents=True, exist_ok=True)
        write_json(f, data)
    _INFO[name] = data
    return data


# ── Archium ──────────────────────────────────────────────────────────────


def _archium_source(code: str, site: Any) -> Any:
    """Джерело Archium сайту архіву `code` — одне на процес, як у `nysh get`."""
    _offline_guard("Archium")
    key = f"{ARCHIUM}|{code}"
    got = _SOURCES.get(key)
    if got is None:
        from nyshporka.sources.archium import ArchiumSource
        from nyshporka.sources.http import Fetcher

        base = site.url.rstrip("/")
        got = _SOURCES[key] = ArchiumSource(site=site, repo=code, fetcher=Fetcher(
            base=base, headers={"Referer": f"{base}/fonds/"}, attempts=ATTEMPTS))
    return got


def _host(url: str) -> str:
    return (urlparse(str(url or "")).hostname or "").lower()


def _archium_site(refs: list[dict[str, str]]) -> tuple[str, Any]:
    """Сайт Archium справи — лише з реєстру майданчиків пакета.

    🔴 Хост із посилання не береться на віру: `shared.refs` приносить чужий пакет
    пулу, і адреса звідти водила б клієнт на будь-який хост, зокрема в локальну
    мережу, на кожен перегляд сторінки. Посилання лише вказує, ЯКИЙ із відомих
    сайтів, — за id джерела або за хостом (з його псевдонімами).
    """
    from nyshporka.archives import active

    sites = active().sites(ARCHIUM)
    for r in refs:
        src = r["source"].lower()
        host = _host(r.get("url") or "")
        for code, site in sites:
            ident = (site.source_id or f"archium-{code.lower()}").lower()
            hosts = {_host(site.url), *(_host(a) if "/" in a else a.lower()
                                        for a in site.aliases)}
            if src == ident or (host and host in hosts):
                return code, site
    raise OnlineError("Archium: сайт справи не серед відомих Нишпорці майданчиків "
                      "(ні id джерела, ні хост посилання не збігаються) — кадр не беру")


def _archium(run: str, page: str, meta: dict[str, Any], refs: list[dict[str, str]],
             orient: int, width: int | None) -> Page:
    from nyshporka.core import framename
    from nyshporka.sources.archium import image_url
    from nyshporka.sources.http import HttpError

    shared = _shared(meta)
    ident = str((shared.get("page_src") or {}).get(page) or "") or framename.parse(page).src
    if not ident.isdigit():
        raise OnlineError(f"Archium: в імені сторінки «{page}» немає id кадру на сайті "
                          f"(форма 0037_f351120), тож кадр там не знайти")
    code, site = _archium_site(refs)
    src = _archium_source(code, site)
    down = f"{ARCHIUM}|{code}"
    _guard_down(down, f"Archium ({code})")
    url = image_url(int(ident), src.base)
    try:
        im = _image(f"archium|{src.base}|{ident}",
                    lambda: src.http.get(url, max_bytes=MAX_IMAGE_BYTES).content)
    except (HttpError, OSError) as exc:
        _note_down(down, exc)
        raise OnlineError(f"Archium не віддав кадр {ident}: {exc}") from exc
    return Page(image=im, orient=orient, source=ARCHIUM,
                label=f"Archium: кадр {ident} · {page}", url=url)


# ── FamilySearch ─────────────────────────────────────────────────────────


def _fs_note(refs: list[dict[str, str]], meta: dict[str, Any], page: str) -> str:
    from nyshporka.share.publish import _fs_link

    r = refs[0]
    kind, _, ident = r["ref"].partition(":")
    link = _fs_link(ident if kind == "dgs" else "", ident if kind == "film" else "")
    shared = _shared(meta)
    n = (shared.get("page_film") or {}).get(Path(page).stem)
    where = f", кадр {n} плівки" if isinstance(n, int) else ""
    url = (link or {}).get("url") or r.get("url") or ""
    return (f"FamilySearch: кадр видно лише після входу у ваш обліковий запис FS, "
            f"тут він не береться — {url}{where}").rstrip(" —")


# ── перевірка й кеш ──────────────────────────────────────────────────────


def _check_aspect(run: str, page: str, got: Page) -> None:
    """Пропорції кадру проти розміру, у якому його бачив рушій (з `orient`)."""
    from nyshporka import htr_store as S

    size = (S.page_lines(run, page) or {}).get("size")
    if not size or len(size) < 2 or not size[0] or not size[1]:
        return
    im = got.image
    want, here = size[0] / size[1], im.width / max(1, im.height)
    off = min(abs(want - here) / want, abs(want - 1 / here) / want)
    if off > ASPECT_TOL:
        msg = (f"{got.label}: пропорції {im.width}×{im.height} не сходяться з кадром, "
               f"який читав рушій ({size[0]}×{size[1]}) — це інший аркуш; показувати не буду")
        im.close()
        raise OnlineError(msg)


def _cache_root() -> Path:
    from nyshporka.core.appdirs import cache_dir

    return cache_dir() / CACHE_SUB


_WRITES = 0


def _image(key: str, fetch: Any) -> Any:
    """Зображення з кешу або з мережі; у кеш лягає лише те, що відкрилось як картинка."""
    from PIL import Image, UnidentifiedImageError

    from nyshporka.utils.atomic import atomic_write_bytes
    from nyshporka.utils.exif import is_upside_down, upright

    global _WRITES
    f = _cache_root() / (hashlib.sha256(key.encode("utf-8")).hexdigest()[:40] + ".img")
    blob: bytes | None = None
    with contextlib.suppress(OSError):
        blob = f.read_bytes()
        os.utime(f)
    fresh = blob is None
    if blob is None:
        blob = bytes(fetch())
    try:
        with Image.open(io.BytesIO(blob)) as raw:
            # Кадр із міткою «догори ногами» рушій бачив повернутим — так само,
            # як локальний скан у `textops.engine_frame`. Archium віддає ті самі
            # байти, що лежали на диску, разом із міткою.
            im = upright(raw.convert("RGB"), is_upside_down(raw))
    except (UnidentifiedImageError, OSError) as exc:
        if not fresh:
            f.unlink(missing_ok=True)
        raise OnlineError("відповідь не є зображенням") from exc
    if fresh:
        with contextlib.suppress(OSError):
            f.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_bytes(f, blob)
            _WRITES += 1
            if _WRITES % 50 == 1:
                _prune(f.parent)
    return im


def _prune(root: Path, cap: int = CACHE_MAX_BYTES) -> None:
    """Найстаріші кадри геть, коли кеш перейшов стелю (до 80 % від неї)."""
    files = []
    for p in root.glob("*.img"):
        with contextlib.suppress(OSError):
            st = p.stat()
            files.append((st.st_mtime, st.st_size, p))
    used = sum(s for _, s, _ in files)
    if used <= cap:
        return
    for _, size, p in sorted(files):
        with contextlib.suppress(OSError):
            p.unlink()
            used -= size
        if used <= cap * 0.8:
            break
