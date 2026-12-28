"""🌐 Один HTTP-клієнт на всі мережеві джерела.

Архіви, з якими тут говорять, — не CDN. Це відомчі сайти й приватні дзеркала на
одному сервері, і поводитись із ними треба відповідно: помірний темп, пауза між
запитами, відступ на 429 і 5xx. Спокуса зробити «швидше» тут коштує доступу —
не нашого особисто, а взагалі: сайт архіву лягає від десятка паралельних сесій.

🔴 Недоступність ≠ бан, і сплутати їх легко. `geno-dbase.ru` 2026-08-10
перестав відповідати на все, включно з головною, тоді як фронтенд лишався
живим; після інтенсивного качання це природно читається як відсічка за темпом.
Проба з іншого IP (SOCKS5 через VPS) дала той самий таймаут — сервер просто
лежав. Тому проксі тут не «обхід», а прилад: він розрізняє «нас відсікли» і
«хост упав», і без цієї відповіді решта дій — здогади.
"""
from __future__ import annotations

import os
import ssl
import threading
import time
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from nyshporka.core.xrate import CrossProcessLimiter

#: Спільна змінна на всі джерела: тунель один, і друга назва для нього лише
#: створювала б стан, коли частина трафіку йде повз прилад.
ENV_PROXY = "NYSHPORKA_PROXY_URL"
_LEGACY_ENV_PROXY = "MEGEN_PROXY_URL"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126 Safari/537.36")

#: Куди людина може вписати свій контакт для ввічливих API.
#: 🔴 Порожньо за замовчуванням, і автозаповнення не буває. Спокуса взяти пошту
#: з `git config user.email` виглядає турботою, а насправді це витік: адреса
#: поїхала б у кожен запит до чужого сайту, і людина дізналась би про це з
#: чужих логів. Хто хоче назватись — називається сам.
ENV_CONTACT = "NYSHPORKA_CONTACT"
HOMEPAGE = "https://github.com/SERGIUSH-UA/nyshporka"


def app_ua() -> str:
    """User-Agent для API, які вимагають, щоб клієнт назвався.

    Wikimedia і подібні відмовляють браузерному рядку від скрипта (403) — і
    мають рацію: інакше в їхніх логах усі однакові. Тут ідентифікує себе
    застосунок, а не людина: назва, версія, посилання на проєкт. Контакт
    додається, лише якщо його вписали в `NYSHPORKA_CONTACT`.

    ⚠ Попередник цього рядка ніс прізвище роду дослідника й особисту пошту, і
    їхав із ними в кожен запит до чужого сайту.
    """
    from nyshporka import __version__

    contact = os.environ.get(ENV_CONTACT, "").strip()
    ua = f"nyshporka/{__version__} (+{HOMEPAGE})"
    return f"{ua} {contact}" if contact else ua

#: Скільки чекати на з'єднання по IPv4, перш ніж спробувати звичайний шлях.
IPV4_CONNECT_S = 15.0

#: Процес уже бачив, що IPv4 не з'єднується, а звичайний шлях — так. Далі
#: IPv4 першим не пробується: кожна спроба коштувала б зайвого відмовлення.
_IPV4_NE_PRATSIUIE = False


def _sertyfikat(exc: Exception) -> bool:
    nyzh = str(exc).lower()
    return "certificate_verify_failed" in nyzh or "certificate verify failed" in nyzh


#: Готові контексти TLS потоку: ключ — чим їх зібрано.
_TLS_POTOKU = threading.local()


def tls_kontekst() -> ssl.SSLContext:
    """Контекст TLS, зібраний один раз на потік, а не на кожен запит.

    ⚡ Збірка — це розбір усього списку `certifi` (~0,5 с на зайнятій машині), а
    заливка справи робить кілька окремих клієнтів: 26.12.2026 на це йшла чверть
    часу `nysh share push`.

    Ключ — чинний клас `ssl.SSLContext` (`core.tls` підміняє його системним) і
    змінні, з яких `httpx` бере власний список: змінилось щось із них — контекст
    збирається наново.

    🔴 На потік, а не на процес: `truststore` на час рукостискання вимикає в
    контексті перевірку й вертає її назад. Старіші його версії роблять це без
    замка, і два потоки з одним контекстом могли б лишити перевірку вимкненою.
    """
    import httpx

    kliuch = (ssl.SSLContext, os.environ.get("SSL_CERT_FILE") or "",
              os.environ.get("SSL_CERT_DIR") or "")
    if getattr(_TLS_POTOKU, "kliuch", None) != kliuch:
        _TLS_POTOKU.kontekst = httpx.create_ssl_context()
        _TLS_POTOKU.kliuch = kliuch
    gotovyi: ssl.SSLContext = _TLS_POTOKU.kontekst
    return gotovyi


def transport(proxy: str | None = None) -> Any:
    """Транспорт httpx: спершу IPv4, звичайний шлях — запасний.

    🔴 28.09.2026 у людини кожне нове з'єднання Нишпорки висіло ~43 с: DNS
    віддає Cloudflare (і пул, і сховище) по дві IPv6-адреси, Windows пробує
    їх першими, а IPv6 у тій мережі мертвий — дві адреси по ~21 с таймауту
    SYN, і лише тоді IPv4. Три з'єднання на внесок (PUT тексту, PUT
    геометрії, `complete`) давали 129 с на справу будь-якого розміру, хоча
    сам пул відповідав за секунду. Браузер цього не бачить — він перемикається
    за частки секунди (Happy Eyeballs), httpx — ні.

    IPv4 першим, бо без нього нині не живе жоден сайт, з яким говорить
    Нишпорка. Запасний шлях — для мережі лише з IPv6: там прив'язка до
    0.0.0.0 відмовляє одразу (`getaddrinfo`), а не таймаутом.
    """
    import urllib.request

    import httpx

    # Проксі з оточення чи з налаштувань системи httpx підхоплює лише тоді,
    # коли транспорт не задано. Тоді й не задаємо: з'єднання однаково йде до
    # проксі, а не до IPv6-адрес сховища.
    if proxy is None and {"https", "http", "all"} & set(urllib.request.getproxies()):
        return None

    class _SpershuIpv4(httpx.BaseTransport):
        def __init__(self) -> None:
            self._v4: httpx.HTTPTransport | None = None
            self._zvychainyi: httpx.HTTPTransport | None = None

        def handle_request(self, request: httpx.Request) -> httpx.Response:
            global _IPV4_NE_PRATSIUIE
            if not _IPV4_NE_PRATSIUIE:
                if self._v4 is None:
                    self._v4 = httpx.HTTPTransport(verify=tls_kontekst(),
                                                   local_address="0.0.0.0", proxy=proxy)
                # Коротший ліміт на з'єднання лише для IPv4-спроби: мертвий
                # IPv4 не мусить тримати людину всі п'ять хвилин PUT.
                orig = request.extensions.get("timeout")
                if orig is not None:
                    limit_z = orig.get("connect")
                    if limit_z is None or limit_z > IPV4_CONNECT_S:
                        request.extensions["timeout"] = {**orig, "connect": IPV4_CONNECT_S}
                try:
                    return self._v4.handle_request(request)
                except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                    # Перехоплений HTTPS однаковий на будь-якому шляху —
                    # запасний лише затримав би людину й сховав причину.
                    if _sertyfikat(exc):
                        raise
                finally:
                    if orig is not None:
                        request.extensions["timeout"] = orig
                # До з'єднання не пішло жодного байта, тож повтор безпечний.
                if self._zvychainyi is None:
                    self._zvychainyi = httpx.HTTPTransport(verify=tls_kontekst(), proxy=proxy)
                # Упав і він — віддаємо його помилку: саме її дав би httpx без
                # цієї обгортки, і за нею класифікують збій (`_klas_obryvu`).
                resp = self._zvychainyi.handle_request(request)
                _IPV4_NE_PRATSIUIE = True
                return resp
            if self._zvychainyi is None:
                self._zvychainyi = httpx.HTTPTransport(verify=tls_kontekst(), proxy=proxy)
            return self._zvychainyi.handle_request(request)

        def close(self) -> None:
            for t in (self._v4, self._zvychainyi):
                if t is not None:
                    t.close()

    return _SpershuIpv4()


#: Пауза між запитами до одного хоста. Не оптимізується.
DEFAULT_DELAY = 0.35
DEFAULT_TIMEOUT = 60.0
MAX_ATTEMPTS = 6


def proxy_url() -> str | None:
    return os.environ.get(ENV_PROXY) or os.environ.get(_LEGACY_ENV_PROXY) or None


#: Заборона ходити в мережу. Ставиться середовищем, а не людиною.
ENV_OFFLINE = "NYSHPORKA_NO_NETWORK"


def offline() -> bool:
    """Чи заборонено мережу в цьому середовищі.

    🔴 Потрібне тестам, і не з міркувань швидкості. Джерело, яке шукає живим
    запитом, перетворює кожен прогін набору на стук у чужий сервер: `catalog.
    search` кличуть і тест конверта, і той, що проходить усіма операціями
    реєстру підряд. Волонтерський покажчик просить п'ять запитів на десять
    секунд і блокує без попередження — тобто зелений набір на машині
    розробника оплачувався б чужою інфраструктурою й закінчився б баном.

    ⚠ Це не «режим офлайну» для людини: жодного інтерфейсу тут немає навмисно.
    Джерело, яке впирається в цей прапорець, мусить сказати про це вголос
    (`SourceError`), а не віддати порожній результат — інакше вимкнена мережа
    читалася б як «в архівах такого немає».
    """
    return bool(os.environ.get(ENV_OFFLINE, "").strip())


class HttpError(RuntimeError):
    """Запит не вдався після всіх спроб.

    `status` і `body` — що саме відповів сервер. 🔴 Тіло несе причину: пул
    пише в нього, котрі саме ворота не пропустили внесок чи що денна норма
    вичерпана, і без нього людина бачила б голе «HTTP 400».
    """

    def __init__(self, message: str, *, status: int | None = None,
                 body: str = "", retry_after: float | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.body = body
        #: Скільки секунд сервер просив зачекати (`Retry-After` на 429).
        #: `None` — не казав. Без цього «спробуйте пізніше» не має дати.
        self.retry_after = retry_after


class RedirectLoop(HttpError):
    """Сервер переадресовує запит без кінця — найчастіше 301 на ту саму адресу.

    🔴 httpx кидає тут `TooManyRedirects`, а він не `TransportError`: виняток
    пролітав повз `_send` сирим і валив `nysh get fsfilm` трасуванням на
    першому ж кадрі (04.11.2026: `geno-dbase.ru` з 03.11 відповідає на кожну
    адресу, включно з головною, 301 на неї ж). Повторювати такий запит
    безглуздо — це налаштування сервера, а не збій мережі й не темп.
    """

    redirect_loop = True

    def __init__(self, url: str) -> None:
        super().__init__(f"{url}: переадресація по колу")
        self.url = url


#: Ознаки сторінки перевірки. Вужче за `cfclient.CHALLENGE_MARKS`: скрипт
#: `challenge-platform` Cloudflare додає і в звичайні сторінки, зокрема в чужу 403.
HUMAN_CHECK_MARKS = ("Just a moment", "_cf_chl_opt")


def human_check(exc: BaseException) -> bool:
    """Чи відмова — сторінка «підтвердьте, що ви людина» (Cloudflare), а не 403 сайту.

    🔴 Різниця в тому, що робити далі. Таку перевірку виконує лише справжній
    браузер: ні заголовки, ні `curl_cffi` її не проходять (ЦДАМЛМ, замір
    22.12.2026), тож ані повтор, ані правка джерела тут не допоможуть. Обходити
    її Нишпорка не береться: сайт просить людину.
    """
    if getattr(exc, "status", None) not in (403, 503):
        return False
    body = str(getattr(exc, "body", "") or "")
    return any(m in body for m in HUMAN_CHECK_MARKS)


def explain(exc: HttpError) -> str:
    """Відмова чужого сайту — словами людини, з адресою в кінці.

    🔴 На екран ішло голе `…/file-viewer/51871: HTTP 403`, а в `nysh get` —
    трасування на пів екрана: що сталося і що з цим робити, не казало ніщо
    (прохід новачка 23.10.2026).
    """
    if isinstance(exc, RedirectLoop):
        return ("сайт переадресовує запит сам на себе по колу — зламане налаштування "
                "самого сайту, а не відсічка й не ваша мережа; повтор не допоможе, "
                f"доки сайт цього не виправить. Адреса: {exc.url}")
    where = str(exc).rsplit(": HTTP", 1)[0]
    code = exc.status or 0
    if human_check(exc):
        why = ("сайт архіву перевіряє, чи відкриває його людина (Cloudflare, HTTP {c}), і "
               "програму не пускає. Це налаштування самого сайту: повтор не допоможе, "
               "доки архів його не змінить. У вашому браузері сторінка відкриється — "
               "збережіть кадри справи звідти в теку й додайте її: "
               "nysh case <тека> --shifra \"…\" (тека поза простором — ще й --adopt)")
    elif code in (401, 403):
        why = ("сайт архіву не пустив програму (HTTP {c}). Так буває, коли сайт "
               "змінив правила доступу; у браузері сторінка може відкриватись. "
               "Повторюється — напишіть у «Відгук»: це лагодиться в застосунку")
    elif code == 404:
        why = "такої сторінки на сайті архіву немає (HTTP {c}) — адреса застаріла або справу прибрали"
    elif code == 429:
        why = "сайт архіву просить пригальмувати (HTTP {c}) — спробуйте за кілька хвилин"
    elif code >= 500:
        why = "сайт архіву зараз не відповідає як слід (HTTP {c}) — спробуйте пізніше"
    else:
        return str(exc)
    return f"{why.format(c=code)}. Адреса: {where}"


def _range_total(resp: Any) -> int:
    """Повний розмір із `Content-Range: bytes */N` відповіді 416; невідомо — -1."""
    raw = str(getattr(resp, "headers", {}).get("Content-Range") or "")
    head, _, total = raw.partition("/")
    if head.strip().lower().startswith("bytes") and total.strip().isdigit():
        return int(total.strip())
    return -1


def retry_after_of(r: Any) -> float | None:
    """`Retry-After` у секундах: число або HTTP-дата. Нечитне — `None`."""
    raw = str(getattr(r, "headers", {}).get("Retry-After") or "").strip()
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except ValueError:
        pass
    from email.utils import parsedate_to_datetime

    try:
        when = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        return None
    return max(0.0, when.timestamp() - time.time())


#: Найдовше, скільки клієнт сам чекає на `Retry-After`. Довше — `HttpError` із
#: цим числом: годинна пауза мусить бути видна людині, а не мовчазна.
RETRY_AFTER_MAX_S = 900.0
#: Запас понад `Retry-After`: годинники клієнта й сервера не збігаються до
#: секунди, а спроба на межі блоку його подовжує.
RETRY_AFTER_PAD_S = 15.0


def _range_start(raw: Any) -> int | None:
    """Початок діапазону з `Content-Range: bytes 100-199/1000`. Нечитне — `None`."""
    tekst = str(raw or "").strip()
    if not tekst.lower().startswith("bytes "):
        return None
    pochatok = tekst[6:].split("-", 1)[0].strip()
    return int(pochatok) if pochatok.isdigit() else None


def _body_of(r: Any, limit: int = 2000) -> str:
    """Тіло відповіді для звіту про помилку — обрізане й без падінь."""
    try:
        return str(r.text or "")[:limit]
    except Exception:
        return ""


class TooLarge(HttpError):
    """Відповідь більша за дозволену стелю — качання обірвано."""


def _capped_get(c: Any, url: str, max_bytes: int, deadline_s: float = 0.0) -> Any:
    """GET, що читає тіло потоком і не бере більше `max_bytes` (0 — без стелі).

    Повертає звичайну відповідь httpx із уже прочитаним тілом, тож далі з нею
    працюють як завжди (`.content`, `.text`, `.json()`). Двійник без `stream`
    (тести) віддає тіло цілком — тоді стеля звіряється вже по ньому.

    `deadline_s` — стеля часу на ВЕСЬ запит. 🔴 Таймаут httpx міряє паузу між
    порціями байтів, а не запит цілком: сервер, що віддає кадр по краплі,
    тримав одне з'єднання як завгодно довго, і кожна з шести спроб висіла так
    само (`nysh get fsfilm` простояв 35 хв на одному кадрі, 15.10.2026).
    Перевищення — `httpx.ReadTimeout`, тобто звичайний транспортний збій:
    `_send` повторить запит, і кожна спроба обмежена тим самим часом.
    """
    import httpx

    if not hasattr(c, "stream"):
        r = c.get(url)
        if max_bytes and len(getattr(r, "content", b"") or b"") > max_bytes:
            raise TooLarge(f"{url}: більше {max_bytes} байт — відповідь відкинуто")
        return r
    t0 = time.monotonic()
    with c.stream("GET", url) as r:
        declared = str(r.headers.get("content-length") or "")
        if max_bytes and declared.isdigit() and int(declared) > max_bytes:
            raise TooLarge(f"{url}: сервер заявляє {declared} байт — більше "
                           f"стелі {max_bytes}")
        got = 0
        chunks: list[bytes] = []
        for block in r.iter_bytes():
            got += len(block)
            if max_bytes and got > max_bytes:
                raise TooLarge(f"{url}: більше {max_bytes} байт — качання обірвано")
            if deadline_s and time.monotonic() - t0 > deadline_s:
                raise httpx.ReadTimeout(f"{url}: за {deadline_s:.0f} с взято лише {got} байт "
                                        f"— сервер віддає по краплі, запит обірвано")
            chunks.append(block)
        # Тіло вже розпаковане (`iter_bytes` знімає gzip транспорту), тож
        # заголовки кодування й довжини в нову відповідь не переносяться:
        # інакше httpx спробував би розпакувати його вдруге.
        # 🔴 Сирими байтами, коли вони є: httpx розкодовує значення заголовка в
        # рядок, а назад приймає лише ASCII. Мініатюра Commons несе заголовок із
        # байтами UTF-8, і пересбирання падало `UnicodeEncodeError` (04.12.2026).
        raw = getattr(r.headers, "raw", None)
        if raw is not None:
            headers: list[tuple[Any, Any]] = [
                (k, v) for k, v in raw
                if k.lower() not in (b"content-encoding", b"content-length",
                                     b"transfer-encoding")]
        else:
            headers = [(k, v) for k, v in r.headers.multi_items()
                       if k.lower() not in ("content-encoding", "content-length",
                                            "transfer-encoding")]
        return httpx.Response(r.status_code, headers=headers,
                              content=b"".join(chunks), request=r.request)


class Fetcher:
    """Тонка обгортка над `httpx.Client`: ввічливість і відступ в одному місці.

    Навмисно не приховує httpx: джерела працюють із його відповідями напряму.
    Ховається рівно те, що інакше довелось би повторювати в кожному джерелі й
    що там неминуче розійшлося б — заголовки, пауза, політика повторів.
    """

    def __init__(self, *, base: str = "", delay: float = DEFAULT_DELAY,
                 timeout: float = DEFAULT_TIMEOUT, headers: dict[str, str] | None = None,
                 client: Any = None,
                 limiter: CrossProcessLimiter | None = None,
                 attempts: int = MAX_ATTEMPTS, retry_429: bool = True,
                 tls: bool = False) -> None:
        self.base = base.rstrip("/")
        self.delay = delay
        self.timeout = timeout
        # 🔴 Шість спроб із відступом — для архівів, які лежать хвилинами.
        # Свій сервер, що відповідає «норму вичерпано» (429) або лежить, під
        # тим самим правилом тримав би людину пів хвилини перед кожним
        # прогоном; тому число спроб і повтор на 429 — ручки виклику.
        self.attempts = max(1, int(attempts))
        self.retry_429 = retry_429
        # 🔴 `tls=True` — явний режим «вдавати TLS-рукостискання Chrome» для хоста,
        # який ріже клієнта по відбитку (Akamai: `tsdial.archives.gov.ua`).
        # Вмикається джерелом за описом хоста в паку, а не здогадом на кожну
        # 403. Без `curl_cffi` — `ShieldError` із підказкою, без тихого переходу
        # на `httpx`, який такий хост однаково відсікає.
        self.tls = bool(tls)
        self._headers = {"User-Agent": UA, "Accept": "*/*", **(headers or {})}
        if base:
            self._headers.setdefault("Referer", f"{self.base}/")
        # Готовий клієнт — вхід для тестів: вони підставляють транспорт із
        # записаними відповідями. Тест мережевого джерела, що ходить у мережу,
        # перевіряє чужий сервер, а не наш розбір: він червонітиме від того, що
        # архів на профілактиці, і зеленітиме від того, що розмітка ще не
        # змінилась. Ні те, ні те не про наш код.
        self._client = client
        # 🔴 Ліміт, спільний на машину, — не те саме, що `delay`. Пауза стримує
        # один процес; сервіси на кшталт Duck рахують темп по клієнту (IP), тож
        # дві сесії з бездоганною паузою дають подвійний темп. Хто ставить
        # лімітер, той зазвичай ставить `delay=0`: два механізми темпу накладно
        # складаються, і час очікування в плані перестає збігатися з дійсністю.
        self.limiter = limiter

    @contextmanager
    def client(self) -> Iterator[Any]:
        if self._client is not None:
            yield self._client
            return
        if self.tls:
            from nyshporka.sources.cfclient import TlsClient

            tc = TlsClient(proxy=proxy_url(), timeout=self.timeout,
                           headers={k: v for k, v in self._headers.items()
                                    if k.lower() == "referer"})
            try:
                yield tc
            finally:
                tc.close()
            return
        import httpx

        c = httpx.Client(headers=self._headers, timeout=self.timeout,
                         follow_redirects=True, transport=transport(proxy_url()))
        try:
            yield c
        finally:
            c.close()

    def get(self, url: str, client: Any = None, *, max_bytes: int = 0,
            deadline_s: float = 0.0) -> Any:
        """GET із відступом. `url` може бути відносним, якщо задано `base`.

        Тип відповіді навмисно `Any`, а не `httpx.Response`: клієнтом буває
        двійник із записаними відповідями, і обіцяти тут конкретний клас httpx
        означало б збрехати рівно в тому місці, заради якого двійник існує.

        `max_bytes` — стеля тіла. 🔴 Без неї `get` читає відповідь цілком у
        пам'ять, скільки б сервер не прислав: адреса, взята з чужої сторінки
        (дзеркало плівок), могла вести на гігабайти (аудит 29.09.2026). Зі
        стелею тіло читається потоком і обривається `TooLarge`, щойно її
        перейдено, — ще до того, як зайвий байт ліг у пам'ять.

        `deadline_s` — стеля часу на одну спробу цілком (див. `_capped_get`):
        таймаут клієнта міряє лише паузи між порціями байтів.
        """
        full = url if url.startswith("http") else f"{self.base}{url}"
        if client is not None:
            return self._get_with(client, full, max_bytes, deadline_s)
        with self.client() as c:
            return self._get_with(c, full, max_bytes, deadline_s)

    def post(self, url: str, *, data: dict[str, Any] | None = None,
             json_body: Any = None, client: Any = None) -> Any:
        """POST із тією ж ввічливістю.

        Потрібен не для запису, а для читання: батч-запит до Commons на 50
        назв кирилицею не влазить у GET (сервер відповідає 414 на URL понад
        ~8 КБ), а пошук Duck приймає лише тіло.
        """
        full = url if url.startswith("http") else f"{self.base}{url}"
        if client is not None:
            return self._send(full, lambda: client.post(full, data=data, json=json_body))
        with self.client() as c:
            return self._send(full, lambda: c.post(full, data=data, json=json_body))

    def download(self, url: str, dest: Path, *, client: Any = None,
                 on_chunk: Callable[[int], None] | None = None,
                 chunk: int = 1 << 20, max_bytes: int = 0,
                 keep_partial: bool = True) -> int:
        """Завантажити у файл потоком. Повертає число байтів.

        🔴 Пишемо в сусідній `.part` і перейменовуємо в кінці. Справа архіву —
        це сотні мегабайтів; обірваний файл, що лежить під правильним іменем,
        наступний запуск порахує завантаженим, а виявиться це через тижні —
        коли по ньому вже щось вирішили.

        🔴 Обрив ДОЧИТУЄТЬСЯ, а не починається спочатку. Заміряно 04.10.2026 на
        Commons: справа 2.4 ГБ, швидкість окремого з'єднання від 0.8 до 26 МБ/с,
        і на такому файлі обрив посередині — звичайна подія. Доти будь-який збій
        стирав `.part`, тож гігабайт уже взятого пропадав, а повторний запуск
        починав з нуля. Тепер `.part` лишається, наступна спроба (і наступний
        запуск) просить сервер `Range: bytes=<взято>-`. Стирається він лише
        там, де дочитувати нічого: остаточна відмова (404, 403), перевищена
        стеля, або сервер `Range` не зрозумів і віддав файл з початку.

        🔴 На 429 пауза — рівно стільки, скільки сервер просив у `Retry-After`.
        Wikimedia на серію швидких повторів відповідає блоком на 600 с, і кожна
        спроба всередині блоку його продовжує: свої 1–60 с відступу тут лише
        поглиблюють яму. Просить довше за `RETRY_AFTER_MAX_S` — `HttpError` з
        цим числом у `retry_after`, а не годинне мовчазне очікування.

        ⚠ Повільне з'єднання тут не рветься заради швидшого. Це спокуса, і вона
        перевірена: перепідключення кожні кілька секунд Wikimedia читає як
        зловживання й дає той самий блок на 600 с.

        🔴 Будь-яка відмова виходить як `HttpError`, а не сирий виняток httpx:
        споживачі ловлять `(HttpError, OSError)`, і 404 на одному файлі інакше
        валив увесь цикл завантаження — та сама вада, що вже була в `_send`.

        `max_bytes` — стеля: файл від незнайомця (пакет обміну) не має права
        заповнити диск. Перевищення обриває качання й прибирає `.part`. Вона ж
        відсіює `.part`, довший за весь файл, — від іншої версії, дочитувати
        його не можна.

        `keep_partial=False` — для того, хто качає в одноразову теку
        (`share.accept`): дочитувати там нема кому, тож `.part` прибирається
        на будь-якій відмові, а текст помилки не обіцяє дочитування.
        """
        import httpx

        part = dest.with_name(dest.name + ".part")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if max_bytes and part.exists() and part.stat().st_size > max_bytes:
            part.unlink()
        last, status, body = "", None, ""
        for attempt in range(1, self.attempts + 1):
            if self.limiter is not None:
                self.limiter.acquire(url)
            wait = min(60.0, 2 ** (attempt - 1))
            try:
                if client is not None:
                    got = self._stream_into(client, url, part, on_chunk, chunk, max_bytes)
                else:
                    with self.client() as c:
                        got = self._stream_into(c, url, part, on_chunk, chunk, max_bytes)
            except httpx.HTTPStatusError as exc:
                resp = exc.response
                code = int(getattr(resp, "status_code", 0) or 0)
                have = part.stat().st_size if part.exists() else 0
                if code == 416 and have and have in (max_bytes, _range_total(resp)):
                    # Узяте вже ціле: попередній запуск обірвався між
                    # останнім байтом і перейменуванням. Розмір файла сервер
                    # каже в `Content-Range: bytes */N` (RFC 9110, 416), тож
                    # без стелі цілий `.part` теж не качається наново.
                    part.replace(dest)
                    return have
                if code == 416:
                    # Сервер не має такого діапазону — `.part` не від цього
                    # файла. Наступна спроба почне з нуля.
                    part.unlink(missing_ok=True)
                elif code != 429 and code < 500:
                    part.unlink(missing_ok=True)
                    raise HttpError(f"{url}: HTTP {code}", status=code,
                                    body=_body_of(resp)) from exc
                if code == 429:
                    ra = retry_after_of(resp)
                    if ra is not None and ra > RETRY_AFTER_MAX_S:
                        if not keep_partial:
                            part.unlink(missing_ok=True)
                        kept = (f" Узяте ({have} байт) лежить у {part.name} — повторний "
                                f"запуск після паузи дочитає" if keep_partial else "")
                        raise HttpError(
                            f"{url}: HTTP 429, сервер просить зачекати {ra:.0f} с.{kept}",
                            status=429, body=_body_of(resp), retry_after=ra) from exc
                    if ra is not None:
                        wait = ra + RETRY_AFTER_PAD_S
                last, status, body = f"HTTP {code}", code, _body_of(resp)
            except TooLarge:
                part.unlink(missing_ok=True)
                raise
            except httpx.TooManyRedirects as exc:
                # До тіла не дійшло, тож `.part` лишається для наступного запуску.
                if not keep_partial:
                    part.unlink(missing_ok=True)
                raise RedirectLoop(url) from exc
            except httpx.HTTPError as exc:
                # Обрив з'єднання посеред потоку — узяте лишається в `.part`.
                last = f"{type(exc).__name__}: {exc}"
            else:
                part.replace(dest)
                return got
            if attempt < self.attempts:
                time.sleep(wait)
        have = part.stat().st_size if part.exists() else 0
        if not keep_partial:
            part.unlink(missing_ok=True)
            raise HttpError(f"{url}: {last} після {self.attempts} спроб",
                            status=status, body=body)
        raise HttpError(
            f"{url}: {last} після {self.attempts} спроб. Узяте ({have} байт) "
            f"лежить у {part.name} — повторний запуск дочитає з того самого місця",
            status=status, body=body)

    def _stream_into(self, c: Any, url: str, part: Path,
                     on_chunk: Callable[[int], None] | None, chunk: int,
                     max_bytes: int = 0) -> int:
        import httpx

        have = part.stat().st_size if part.exists() else 0
        ctx = (c.stream("GET", url, headers={"Range": f"bytes={have}-"}) if have
               else c.stream("GET", url))
        with ctx as r:
            code = int(getattr(r, "status_code", 200) or 200)
            if code >= 400:
                # Тіло відмови — у звіт (`HttpError.body`): потокова відповідь
                # без `read()` його не віддає.
                r.read()
            r.raise_for_status()
            if have and code == 206:
                start = _range_start(getattr(r, "headers", {}).get("Content-Range"))
                if start != have:
                    # Діапазон не той, що просили, — дописувати його в кінець
                    # означало б склеїти файл зі шматків у хибному порядку.
                    part.unlink(missing_ok=True)
                    raise httpx.RemoteProtocolError(
                        f"Content-Range починається з {start}, а просили з {have}")
            elif have:
                # 200 на запит із `Range`: сервер віддає файл з початку.
                have = 0
            got = have
            with open(part, "ab" if have else "wb") as fh:
                for block in r.iter_bytes(chunk):
                    got += len(block)
                    if max_bytes and got > max_bytes:
                        raise TooLarge(f"{url}: більше {max_bytes} байт — "
                                       f"качання обірвано")
                    fh.write(block)
                    if on_chunk is not None:
                        on_chunk(got)
        return got

    def _get_with(self, c: Any, url: str, max_bytes: int = 0, deadline_s: float = 0.0) -> Any:
        if not max_bytes and not deadline_s:
            return self._send(url, lambda: c.get(url))
        return self._send(url, lambda: _capped_get(c, url, max_bytes, deadline_s))

    def _send(self, url: str, call: Callable[[], Any]) -> Any:
        """Спроби, відступ і ввічливість — в одному місці на GET і POST."""
        import httpx

        last = ""
        status: int | None = None
        body = ""
        obryv: Exception | None = None      # причина для `__cause__`: чи дійшов запит до сервера
        for attempt in range(1, self.attempts + 1):
            wait = min(60.0, 2 ** (attempt - 1))
            # 🔴 Тікет береться на кожну спробу, включно з повторами: для
            # сервера ретрай — такий самий запит, і саме серія повторів після
            # 429 найлегше перетворює ввічливого клієнта на заблокованого.
            if self.limiter is not None:
                self.limiter.acquire(url)
            try:
                r = call()
            except httpx.TooManyRedirects as exc:
                # Не повторюється: див. `RedirectLoop`.
                raise RedirectLoop(url) from exc
            except httpx.TransportError as exc:
                last, obryv = f"{type(exc).__name__}: {exc}", exc
            else:
                obryv = None
                # 🔴 Відступ рівно на 429 і 5xx. 404 повторювати немає сенсу —
                # це відповідь, а не збій, і шість спроб на неї лише
                # розтягують очікування там, де відповідь уже відома.
                if r.status_code == 429 and not self.retry_429:
                    raise HttpError(f"{url}: HTTP 429", status=429, body=_body_of(r),
                                    retry_after=retry_after_of(r))
                if r.status_code != 429 and r.status_code < 500:
                    # 🔴 Статусна помилка виходить звідси як `HttpError`, а не
                    # як `httpx.HTTPStatusError`. Усі споживачі ловлять
                    # `(HttpError, OSError)`, тож «голий» httpx-виняток
                    # пролітав крізь цикл завантаження плівки: один 404 на
                    # кадрі №300 із 991 валив увесь прогін, губив лічильники
                    # 299 уже взятих кадрів і навіть не давав спрацювати
                    # запобіжнику «10 промахів поспіль».
                    try:
                        r.raise_for_status()
                    except httpx.HTTPStatusError as exc:
                        raise HttpError(f"{url}: HTTP {r.status_code}",
                                        status=r.status_code, body=_body_of(r)) from exc
                    if self.delay:
                        time.sleep(self.delay)
                    return r
                last = f"HTTP {r.status_code}"
                status, body = r.status_code, _body_of(r)
                if r.status_code == 429:
                    # 🔴 Сервер сам сказав, скільки чекати. Свій відступ
                    # (1–60 с) коротший за блок, і кожна спроба всередині
                    # блоку його продовжує (Wikimedia, 04.10.2026: 600 с).
                    ra = retry_after_of(r)
                    if ra is not None and ra > RETRY_AFTER_MAX_S:
                        raise HttpError(
                            f"{url}: HTTP 429, сервер просить зачекати {ra:.0f} с",
                            status=429, body=body, retry_after=ra)
                    if ra is not None:
                        wait = ra + RETRY_AFTER_PAD_S
            if attempt < self.attempts:
                time.sleep(wait)
        raise HttpError(
            f"{url}: {last} після {self.attempts} спроб. "
            f"Це може бути і відсічка за темпом, і те, що хост лежить, — "
            f"розрізняє їх лише проба з іншого IP ({ENV_PROXY}).",
            status=status, body=body) from obryv
