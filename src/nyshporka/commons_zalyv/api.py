"""🌐 MediaWiki API Commons: вхід ботпаролем, пошук за SHA-1, заливка частинами.

Заливка завжди частинами (stash → publish): одним POST Commons приймає ~100 МБ, а справа — це
сотні мегабайтів. Після publish файл перечитується з Commons, і його SHA-1 мусить збігтися з
локальним: «Success» у відповіді ще не означає, що там лежать саме наші байти.

🔴 `ignorewarnings` не шлеться ніколи. Файл із такою назвою вже є, такий самий уміст уже є під
іншою назвою, назва погана — усе це рішення людини, а не обхід машини.
"""
from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

API = "https://commons.wikimedia.org/w/api.php"
#: Розмір частини. Commons приймає від 1 КБ до ~100 МБ на запит; 16 МБ переживають слабкий канал.
CHUNK = 16 << 20
#: Стеля файла на Commons (`maxuploadsize`, звірено 01.12.2026).
MAX_FILE = 5 << 30
#: Скільки разів повторити частину, що впала на мережі.
SPROB = 3
#: Скільки чекати збирання частин чи публікації у фоні Commons.
POLL_S = 30 * 60
#: `maxlag`: коли база Commons відстає, бот мусить почекати (правила ботів Wikimedia).
MAXLAG = 5


class ZalyvError(RuntimeError):
    """Commons відмовив або відповів незрозуміло; текст — для людини."""


class Poperedzhennia(ZalyvError):
    """Commons попередив (файл уже є, дублікат, погана назва) — заливку зупинено."""

    def __init__(self, warnings: dict[str, Any]) -> None:
        self.warnings = dict(warnings or {})
        super().__init__(opysaty_poperedzhennia(self.warnings))


_POPEREDZHENNIA = {
    "exists": "файл із такою назвою на Commons уже є",
    "exists-normalized": "на Commons уже є файл із назвою, що відрізняється лише регістром розширення",
    "duplicate": "такий самий файл на Commons уже лежить під іншою назвою",
    "duplicate-archive": "такий самий файл на Commons колись лежав і його видалено",
    "was-deleted": "файл із такою назвою на Commons колись видалили",
    "badfilename": "Commons не приймає таку назву файла",
    "filetype-unwanted-type": "Commons не хоче файлів такого типу",
    "large-file": "файл більший за рекомендований розмір",
    "emptyfile": "файл порожній",
    "nochange": "на Commons уже лежить саме цей файл під цією назвою",
}


def opysaty_poperedzhennia(warnings: dict[str, Any]) -> str:
    out = []
    for k, v in warnings.items():
        tekst = _POPEREDZHENNIA.get(k, k)
        if isinstance(v, list):
            v = ", ".join(str(x) for x in v)
        out.append(f"{tekst} ({v})" if v and not isinstance(v, bool) else tekst)
    return "Commons попередив: " + "; ".join(out) if out else "Commons попередив без пояснення"


def sha1_faila(path: Path) -> str:
    h = hashlib.sha1()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclass(frozen=True)
class Zalyto:
    """Файл на Commons: назва з `File:`, сторінка файла, SHA-1 того, що там лежить."""

    nazva: str
    url: str
    sha1: str
    nove: bool = True


class Commons:
    """Сесія API Commons (куки входу живуть у клієнті)."""

    def __init__(self, *, api: str = API, client: httpx.Client | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.api = api
        self._sleep = sleep
        if client is None:
            from nyshporka.sources.http import app_ua, offline, proxy_url, transport

            # Заборона мережі (`NYSHPORKA_NO_NETWORK`) діє й тут: справжній
            # клієнт не будується, підставлений тестом — працює.
            if offline():
                raise ZalyvError("мережу вимкнено (NYSHPORKA_NO_NETWORK) — Commons не питається")
            client = httpx.Client(transport=transport(proxy_url()), timeout=300.0,
                                  headers={"User-Agent": app_ua()}, follow_redirects=True)
        self.c = client
        self.user = ""
        self._csrf = ""

    def close(self) -> None:
        self.c.close()

    def __enter__(self) -> Commons:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ── запит ────────────────────────────────────────────────────────────────

    def _zapyt(self, method: str, params: dict[str, Any],
               files: dict[str, Any] | None = None) -> dict[str, Any]:
        base: dict[str, Any] = {"format": "json", "formatversion": "2", "maxlag": MAXLAG}
        for sproba in range(SPROB + 1):
            try:
                if method == "GET":
                    r = self.c.get(self.api, params={**base, **params})
                else:
                    r = self.c.post(self.api, data={**base, **params}, files=files)
            except httpx.HTTPError as exc:
                if sproba == SPROB:
                    raise ZalyvError(f"Commons не відповів: {exc}") from exc
                self._sleep(5 * (sproba + 1))
                continue
            if r.status_code >= 500 and sproba < SPROB:
                self._sleep(5 * (sproba + 1))
                continue
            if r.status_code >= 400:
                raise ZalyvError(f"Commons відповів {r.status_code}")
            try:
                d = r.json()
            except ValueError as exc:
                raise ZalyvError("Commons відповів не JSON") from exc
            err = d.get("error") if isinstance(d, dict) else None
            if err:
                kod = str(err.get("code") or "")
                if kod == "maxlag" and sproba < SPROB:
                    self._sleep(float(r.headers.get("Retry-After") or 5))
                    continue
                if kod.startswith("abusefilter"):
                    raise ZalyvError(
                        "Commons відмовив фільтром зловживань: " + str(err.get("info") or kod) +
                        ". PDF від акаунтів, молодших за 4 дні на Commons, фільтр не пускає "
                        "(Commons:Autoconfirmed users)")
                raise ZalyvError(f"Commons відмовив ({kod}): {err.get('info') or ''}".strip())
            if not isinstance(d, dict):
                raise ZalyvError("Commons відповів не об'єктом JSON")
            return d
        raise ZalyvError("Commons не відповів")  # pragma: no cover — цикл завжди повертає вище

    # ── вхід ─────────────────────────────────────────────────────────────────

    def uviity(self, user: str, password: str) -> str:
        """Вхід ботпаролем (`Ім'я@бот` + пароль зі Special:BotPasswords). Повертає ім'я акаунта."""
        t = self._zapyt("GET", {"action": "query", "meta": "tokens", "type": "login"})
        token = ((t.get("query") or {}).get("tokens") or {}).get("logintoken") or ""
        d = self._zapyt("POST", {"action": "login", "lgname": user, "lgpassword": password,
                                 "lgtoken": token})
        lg = d.get("login") or {}
        if lg.get("result") != "Success":
            raise ZalyvError("Commons не впустив: " + str(lg.get("reason") or lg.get("result") or
                                                         "невідома причина") +
                             ". Ім'я — «Акаунт@НазваБота», пароль — зі Special:BotPasswords")
        self.user = str(lg.get("lgusername") or user.split("@", 1)[0])
        self._csrf = ""
        return self.user

    def prava(self) -> list[str]:
        """Права сесії — уже обрізані дозволами ботпароля: саме їх бачить фільтр зловживань."""
        d = self._zapyt("GET", {"action": "query", "meta": "userinfo", "uiprop": "rights"})
        return [str(x) for x in ((d.get("query") or {}).get("userinfo") or {}).get("rights") or []]

    def perevirka_prav(self) -> None:
        """Чи пустить Commons цю сесію залити PDF; ні — `ZalyvError` з тим, що зробити.

        🔴 Фільтр Commons 281 («Prevent uploads of PDF files by new users», `disallow`) пускає PDF
        лише з правом, що містить «confirmed»: autoconfirmed (акаунт на Commons старший за 4 дні)
        або confirmed (дають адміністратори). Звірено 01.12.2026."""
        prava = self.prava()
        if "upload" not in prava:
            raise ZalyvError("ботпароль не має права заливати: на Special:BotPasswords увімкніть "
                             "«Upload new files» (і «Basic rights»)")
        if not any("confirmed" in p for p in prava):
            raise ZalyvError("Commons поки не прийме від цього акаунта PDF: це дозволено лише "
                             "акаунтам, старшим за 4 дні на Commons (autoconfirmed). Спробуйте "
                             "пізніше або попросіть статус confirmed на Commons:Requests for rights. "
                             "Якщо акаунт старший — у ботпаролі ввімкніть «Basic rights»")

    def _token(self) -> str:
        if not self._csrf:
            d = self._zapyt("GET", {"action": "query", "meta": "tokens"})
            tok = ((d.get("query") or {}).get("tokens") or {}).get("csrftoken") or ""
            if not tok or tok == "+\\":
                raise ZalyvError("Commons не дав токена правки — вхід не вдався")
            self._csrf = tok
        return self._csrf

    # ── читання ──────────────────────────────────────────────────────────────

    def za_sha1(self, sha1: str) -> list[str]:
        """Назви файлів Commons із таким самим умістом (`File:` спереду)."""
        d = self._zapyt("GET", {"action": "query", "list": "allimages", "aisha1": sha1,
                                "ailimit": 10})
        return ["File:" + str(x.get("name") or "").replace("_", " ")
                for x in (d.get("query") or {}).get("allimages") or [] if x.get("name")]

    def fail(self, nazva: str) -> Zalyto | None:
        """Файл за назвою: сторінка й SHA-1; немає — None."""
        d = self._zapyt("GET", {"action": "query", "prop": "imageinfo", "iiprop": "sha1|url",
                                "titles": nazva})
        for page in (d.get("query") or {}).get("pages") or []:
            info = page.get("imageinfo") or []
            if page.get("missing") or not info:
                continue
            return Zalyto(nazva=str(page.get("title") or nazva),
                          url=str(info[0].get("descriptionurl") or ""),
                          sha1=str(info[0].get("sha1") or ""), nove=False)
        return None

    # ── заливка ──────────────────────────────────────────────────────────────

    def zalyty(self, path: Path, nazva: str, tekst: str, komentar: str, *,
               sha1: str = "", on_chunk: Callable[[int, int], None] | None = None) -> Zalyto:
        """Файл → stash частинами → publish → перевірка SHA-1 на Commons.

        `nazva` — з `File:` чи без. Повертає сторінку файла на Commons.
        """
        path = Path(path)
        rozmir = path.stat().st_size
        if not 0 < rozmir <= MAX_FILE:
            raise ZalyvError(f"файл {rozmir} байт: Commons приймає до {MAX_FILE >> 30} ГБ")
        imia = nazva[len("File:"):] if nazva.startswith("File:") else nazva
        sha1 = sha1 or sha1_faila(path)
        filekey = self._stash(path, imia, rozmir, on_chunk)
        try:
            d = self._zapyt("POST", {"action": "upload", "filename": imia, "filekey": filekey,
                                     "comment": komentar, "text": tekst, "async": "1",
                                     "token": self._token()})
            u = d.get("upload") or {}
            u = self._dochekatys(u, str(u.get("filekey") or filekey))
        except Poperedzhennia:
            raise
        except ZalyvError:
            # 🔴 Обрив після публікації: Commons файл уже опублікував, відповідь
            # загубилась, а повтор того самого ключа тимчасового файла дістає
            # відмову (ключ спожито). Перш ніж назвати заливку збоєм, глянути,
            # чи не лежить під цією назвою саме наш файл.
            zapys = self._yak_opublikovano(imia, sha1)
            if zapys is None:
                raise
            return zapys
        if u.get("result") == "Warning":
            raise Poperedzhennia(u.get("warnings") or {})
        if u.get("result") != "Success":
            raise ZalyvError(f"Commons не опублікував файл: {u.get('result') or u}")
        zapys = self.fail("File:" + str(u.get("filename") or imia))
        if zapys is None:
            raise ZalyvError(f"Commons сказав «Success», але файла File:{imia} не видно")
        if zapys.sha1 != sha1:
            raise ZalyvError(f"на Commons під {zapys.nazva} інший файл: SHA-1 не збігся з локальним")
        return Zalyto(nazva=zapys.nazva, url=zapys.url, sha1=zapys.sha1, nove=True)

    def _yak_opublikovano(self, imia: str, sha1: str) -> Zalyto | None:
        """Файл під цією назвою з тим самим SHA-1 — наша публікація, чию відповідь загублено."""
        try:
            zapys = self.fail("File:" + imia)
        except ZalyvError:
            return None
        if zapys is None or zapys.sha1 != sha1:
            return None
        return Zalyto(nazva=zapys.nazva, url=zapys.url, sha1=zapys.sha1, nove=True)

    def _stash(self, path: Path, imia: str, rozmir: int,
               on_chunk: Callable[[int, int], None] | None) -> str:
        filekey = ""
        offset = 0
        with path.open("rb") as fh:
            while offset < rozmir:
                fh.seek(offset)
                chunk = fh.read(CHUNK)
                ostannia = offset + len(chunk) >= rozmir
                params: dict[str, Any] = {"action": "upload", "stash": "1", "filename": imia,
                                          "filesize": rozmir, "offset": offset,
                                          "token": self._token()}
                if filekey:
                    params["filekey"] = filekey
                if ostannia:
                    params["async"] = "1"
                d = self._zapyt("POST", params,
                                files={"chunk": (imia, chunk, "application/octet-stream")})
                u = d.get("upload") or {}
                filekey = str(u.get("filekey") or filekey)
                rez = u.get("result")
                if rez == "Warning":
                    raise Poperedzhennia(u.get("warnings") or {})
                if rez == "Continue":
                    novyi = int(u.get("offset") or 0)
                    if novyi <= offset:
                        raise ZalyvError(f"Commons не просунув заливку (зміщення {novyi})")
                    offset = novyi
                elif rez in ("Success", "Poll"):
                    if rez == "Poll":
                        u = self._dochekatys(u, filekey)
                        if u.get("result") != "Success":
                            raise ZalyvError(f"Commons не зібрав частини: {u.get('result') or u}")
                        # Зібраний файл може лежати під НОВИМ ключем (API:Upload, chunked): публікувати
                        # треба його, а не ключ частин.
                        filekey = str(u.get("filekey") or filekey)
                    offset = rozmir
                else:
                    raise ZalyvError(f"Commons не прийняв частину: {rez or u}")
                if on_chunk is not None:
                    on_chunk(min(offset, rozmir), rozmir)
        if not filekey:
            raise ZalyvError("Commons не дав ключа тимчасового файла")
        return filekey

    def _dochekatys(self, u: dict[str, Any], filekey: str) -> dict[str, Any]:
        """Фонове збирання чи публікація: опитувати, доки результат не перестане бути «Poll»."""
        pochatok = time.monotonic()
        pauza = 3.0
        while u.get("result") == "Poll":
            if time.monotonic() - pochatok > POLL_S:
                raise ZalyvError(f"Commons за {POLL_S // 60} хв не закінчив обробку файла "
                                 f"(ключ {filekey}) — перевірте пізніше на Commons")
            self._sleep(pauza)
            pauza = min(pauza * 1.5, 30.0)
            d = self._zapyt("POST", {"action": "upload", "checkstatus": "1", "filekey": filekey,
                                     "token": self._token()})
            u = d.get("upload") or {}
        return u
