"""📤 Віддати пакет у пул: реєстрація → байти в сховище → підтвердження.

Три кроки, а не один, і це не ускладнення заради ускладнення. Байти йдуть
у сховище НАПРЯМУ, повз сервер пулу: пакет на сорок мегабайтів через
застосунок означав би, що один повільний канал тримає всіх інших. Сервер
бачить лише маніфест — кілька кілобайтів JSON, — а тоді забирає залитий
файл сам і перевіряє його своїми воротами.

🔴 Ворота стоять на ОБОХ кінцях і це той самий код. Пакувальник перевіряє
до запису файлу, пул — після заливання, по тому, що справді лежить у
сховищі. Друга перевірка не зайва: між ними лежить мережа.
"""
from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from nyshporka.share import catalog

#: Токен CLI. Береться з оточення, а якщо його там немає — зі сховища
#: ключів операційної системи.
#:
#: 🔴 У файл простору не кладеться. Простір люди пакують і пересилають
#: одне одному (теки справ, звіти, вигрузки) — і токен поїхав би разом із
#: ним. Той самий висновок уже зроблено для ключів хмари в `cloud/transfer`.
#: Ім'я змінної, а не саме значення. Назване `ENV_NAME`, бо сканер секретів
#: репозиторію читає `ENV_TOKEN = "…"` як захардкоджений токен — і має рацію
#: в усіх інших випадках, тож обходити його правило не варто.
ENV_NAME = "NYSHPORKA_SUPRIAHA_TOKEN"
KEYRING_SERVICE = "nyshporka.supriaha"
KEYRING_USER = "token"


class UploadError(RuntimeError):
    """Не вдалося віддати пакет. Текст призначений людині.

    `status` — код відповіді пулу, коли відмовив саме він. Порожній — до
    сервера не дійшло або відмовило сховище.

    `klas` — чи допоможе повтор (`TYMCHASOVYI`) чи ні (решта); `chomu` —
    людське пояснення сталого збою.
    """

    def __init__(self, message: str, *, status: int | None = None,
                 klas: str = "", chomu: str = "",
                 retry_after: float | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.klas = klas
        self.chomu = chomu
        #: Секунди, які пул просив зачекати (429). `None` — не казав.
        self.retry_after = retry_after
        #: Хронометраж етапів до збою (див. `_Etapy`).
        self.etapy: list[dict[str, Any]] = []
        #: Відмови воріт пулу з кодом правила й полем маніфесту, і номер
        #: політики воріт — коли пул їх назвав. Текст для людини — у повідомленні.
        self.details: list[dict[str, Any]] = []
        self.policy: str = ""
        #: На якому кроці впала заливка (`register`, `put_text`, `complete`…).
        #: Порожньо — до першого запиту не дійшло.
        self.krok: str = ""
        #: Стеля пулу числами, коли він їх назвав: скільки взято й межа.
        self.norma: dict[str, Any] = {}


class _Etapy:
    """Хронометраж заливки: етап, секунди, байти, код відмови.

    🔴 Навіщо: інтервал між прийнятими справами (176 с проти 3,5 с раніше,
    звіт користувача 29.09.2026) не каже, ДЕ пішов час — у пакуванні, у
    реєстрації, у байтах чи в перевірці пулом. Без поетапного заміру
    «повільно» не має адреси. Підписаних посилань тут немає — лише назви
    етапів, числа й адреси без параметрів (`kroky.adresa`), тож рядок можна
    показувати й копіювати.

    Кожен крок, щойно скінчився, лягає й на диск (`share/kroky.py`): вбитий чи
    завислий процес інакше не лишав сліду, де саме він зупинився.
    """

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []
        #: Чия це заливка — для рядка на диску: файл, справа, номер внеску.
        self.pro: dict[str, Any] = {}

    @contextmanager
    def __call__(self, etap: str, nbytes: int = 0, *, method: str = "",
                 url: str = "") -> Iterator[dict[str, Any]]:
        import time

        from nyshporka.share import kroky

        row: dict[str, Any] = {"etap": etap}
        if method:
            row["method"] = method
        if url:
            row["url"] = url
        if nbytes:
            row["bytes"] = nbytes
        chomu, klas = "", ""
        start = time.monotonic()
        try:
            yield row
        except UploadError as exc:
            row["status"] = exc.status
            row["failed"] = True
            if exc.retry_after is not None:
                row["retry_after"] = round(exc.retry_after)
            chomu, klas = kroky.tekst(str(exc)), exc.klas
            raise
        except BaseException as exc:
            row["failed"] = True
            # Лише тип і код: текст помилки ОС несе шлях з ім'ям користувача.
            chomu = _kod_os(exc) if isinstance(exc, OSError) else type(exc).__name__
            raise
        finally:
            row["sec"] = round(time.monotonic() - start, 2)
            self.rows.append(row)
            kroky.record(kroky.STEP, **self.pro, ok=not row.get("failed"),
                         **{("step" if k == "etap" else k): v for k, v in row.items()
                            if k != "failed"}, klas=klas, error=chomu)

    def zbii(self) -> str:
        """Крок, на якому заливка впала, — останній із невдалих.

        Останній, а не перший: коли пряме сховище не пустило, а запасний шлях через
        сервер спрацював, невдалий `put_text` лишається в переліку, але впало не на
        ньому."""
        return next((str(r["etap"]) for r in reversed(self.rows) if r.get("failed")), "")

    def summary(self) -> str:
        """«реєстрація 0.4 с · текст 1.2 с · …» — один рядок для людини."""
        return " · ".join(f"{_ETAP_NAZVY.get(r['etap'], r['etap'])} {r['sec']:.1f} с"
                          for r in self.rows)


_ETAP_NAZVY = {"manifest": "читання пакета", "register": "реєстрація",
               "put_text": "текст", "put_text_server": "текст через сервер",
               "put_geom": "геометрія", "complete": "перевірка пулом",
               "attach_geom": "довезення геометрії",
               "complete_again": "завершення після перезапуску порталу",
               "check_state": "звірка стану"}


def nazva_kroku(krok: str) -> str:
    """Крок заливки словами для людини; незнайомий — як є."""
    return _ETAP_NAZVY.get(krok, krok)


#: Класи збою заливки. 🔴 Розрізняються, бо порада різна: «повторіть» на
#: сталому збої веде людину й агента по колу — кожна спроба заводить сигнал,
#: результату нуль.
TYMCHASOVYI = "tymchasovyi"      # обрив, тайм-аут, 5xx — повтор допоможе
SERTYFIKAT = "sertyfikat"        # HTTPS перехоплено (антивірус, корпоративна мережа)
BLOKUVANNIA = "blokuvannia"      # адреса сховища недосяжна з цієї мережі
PROKSI = "proksi"                # заданий проксі не пускає
VIDMOVA = "vidmova"              # сховище відмовило 4xx — вада на нашому боці

#: Куди писати про сталий збій.
ISSUES = "https://github.com/SERGIUSH-UA/nyshporka/issues"


#: Спроби PUT у сховище й паузи між ними. Решта запитів до пулу вже мала
#: відступ на обрив, а заливання — найдовший і найкрихкіший із них — ні:
#: один скинутий конект кидав зареєстрований внесок.
PUT_PAUZY = (2.0, 5.0)


def token() -> str:
    """Токен або порожньо, якщо його ніде немає."""
    got = os.environ.get(ENV_NAME, "").strip()
    if got:
        return got
    try:
        import keyring

        return (keyring.get_password(KEYRING_SERVICE, KEYRING_USER) or "").strip()
    except Exception:
        # Сховища ключів може не бути взагалі (сервер без сесії, контейнер),
        # і це не привід падати: відсутній токен — звичайний стан для того,
        # хто лише качає.
        return ""


def _request(method: str, url: str, *, body: Any = None, auth: str = "",
             timeout: float | None = None, attempts: int | None = None) -> dict[str, Any]:
    from nyshporka.sources.http import HttpError

    # 🔴 Свій User-Agent, а не браузерний за замовчуванням: пул пише подію на
    # КОЖЕН запит, і клієнт мусить бути в ній відрізнимий від людини у
    # вкладці. Ключ — лише на довірену адресу, 429 («денна норма») — без
    # повторів: шість спроб на відповідь «завтра» лише тримали б людину.
    strok: dict[str, Any] = {}
    if timeout is not None:
        strok["timeout"] = timeout
    if attempts is not None:
        strok["attempts"] = attempts
    try:
        fetcher = catalog._fetcher(url, auth=auth, accept_json=True, **strok)
        if method == "POST":
            resp = fetcher.post(url, json_body=body if body is not None else {})
        else:
            resp = fetcher.get(url)
    except HttpError as exc:
        # Причина — з тіла відповіді: пул називає, котрі ворота не пустили
        # пакет, і голе «HTTP 400» людині нічого не каже.
        vidmova = UploadError(_z_chekanniam(catalog.reason(exc), exc.retry_after),
                              status=exc.status, retry_after=exc.retry_after)
        mashynne = catalog.refusal(exc)
        vidmova.details = mashynne.get("details") or []
        vidmova.policy = mashynne.get("policy") or ""
        vidmova.norma = mashynne.get("norma") or {}
        raise vidmova from exc
    except catalog.PoolError as exc:
        raise UploadError(str(exc)) from exc
    text = resp.text if hasattr(resp, "text") else str(resp)
    try:
        got = json.loads(text)
    except ValueError as exc:
        raise UploadError(f"пул відповів не JSON: {text[:200]}") from exc
    if not isinstance(got, dict):
        raise UploadError("пул відповів не тим, чого чекали")
    return got


#: Скільки чекати відповіді `complete`. Пул на ньому читає текст і геометрію зі
#: сховища, ганяє ворота й переписує підпис у пакетах — на великій справі це
#: десятки секунд, а коли сховище цідить байти, і хвилини.
COMPLETE_TIMEOUT = 300.0

#: Звірка стану після обриву `complete`: скільки разів питати й з якою паузою.
#: 23.10.2026 одна звірка о 18:26:29.9 сказала «не прийнято», а пул прийняв
#: внесок 11435 о 18:26:34 — і людині пішов хибний збій.
STAN_SPROB = 12
STAN_PAUZA = 10.0


def _complete(home: str, vnesok: Any, tok: str) -> dict[str, Any]:
    """`POST …/complete` — одна спроба з довгим строком.

    🔴 Не повторювати сліпо: `complete` не ідемпотентний, поки виконується.
    23.10.2026 клієнт за 30 с повторив його (`POOL_ATTEMPTS = 2`), пул ганяв
    обидва разом, підпис першого прибрав зі сховища старий ключ тексту, і
    другий відповів 409 «у сховищі немає обʼєкта text» про прийнятий внесок
    11437. Обрив тут розв'язує звірка стану (`_dochekatysia`), а не повтор.
    """
    return _request("POST", f"{home}/contributions/{vnesok}/complete", auth=tok,
                    timeout=COMPLETE_TIMEOUT, attempts=1)


def _dochekatysia(home: str, tok: str, vnesok: Any, kazhy: Any = None) -> dict[str, Any] | None:
    """Після обриву `complete` — дочекатися, доки пул скаже, чим скінчилось.

    Повертає стан, щойно внесок прийнято (`ready`) або відхилено воротами;
    `None` — за `STAN_SPROB` звірок відповіді не було.
    """
    import time

    stan: dict[str, Any] | None = None
    for sproba in range(STAN_SPROB):
        if sproba:
            time.sleep(STAN_PAUZA)
        stan = _stan_vnesku(home, tok, vnesok)
        if stan is None:
            continue
        if stan.get("ready") or stan.get("status") == "vidkhyleno":
            return stan
        if kazhy is not None and sproba == 0:
            kazhy("пул ще перевіряє пакет — чекаю на його відповідь…")
    return stan


#: 502/503 на `complete` — портал перезапускається (деплой, 10–30 с): nginx не
#: достукався до застосунку, або той упав разом із запитом.
RESTART_STATUSY = (502, 503)
#: Скільки дати порталу піднятись і з якою паузою питати про внесок.
POVTOR_COMPLETE_S = 150.0
POVTOR_COMPLETE_PAUZA = 10.0
#: Довше за паузу пулу між двома `complete` одного внеску (30 с) чекати на 429 марно.
POVTOR_429_MAKS = 35.0


def _ne_diishlo(exc: BaseException) -> bool:
    """З'єднання з порталом не встановилось (DNS, відкинуто, обрив рукостискання TLS), тобто
    запиту сервер не бачив, — на відміну від обриву, коли загубилась відповідь."""
    import httpx

    e: BaseException | None = exc
    while e is not None:
        if isinstance(e, httpx.ConnectError | httpx.ConnectTimeout):
            return True
        e = e.__cause__
    return False


def _complete_pislia_restartu(home: str, tok: str, vnesok: Any,
                              kazhy: Any = None) -> dict[str, Any] | None:
    """502/503 на `complete` чи з'єднання, що не встановилось: дочекатися порталу й завершити ще раз.

    Цей повтор безпечний, на відміну від того, що зламав 11437 (див. `_complete`).
    Запит, якому не вдалось і з'єднатися (`_ne_diishlo`), пул не бачив: доти клієнт дві хвилини
    чекав, доки пул «перевірить» пакет, якого ніхто не просив перевіряти, і здавався.
    502/503 означає, що застосунок запиту не обробляв або впав разом із ним,
    тож другого заходу поруч немає. А якщо й є, пул пускає один `complete` на
    внесок за 30 с, а решті відповідає 429 з `Retry-After`; його тут і чекаємо.
    Щоразу спершу питаємо стан: прийнятий внесок удруге не завершуємо.

    05.11.2026 деплой порталу доводилось втискати в паузи між порціями
    таймерної заливки: на `complete` клієнт робив одну спробу, і внесок під
    рестартом зависав (02.11.2026 — №20072).

    Повертає відповідь `complete` або стан прийнятого внеску. `None` — портал не
    піднявся за `POVTOR_COMPLETE_S` чи відповів інакше; далі звірка `_dochekatysia`.
    """
    import time

    kinets = time.monotonic() + POVTOR_COMPLETE_S
    pauza = POVTOR_COMPLETE_PAUZA
    skazano = False
    while time.monotonic() < kinets:
        time.sleep(pauza)
        pauza = POVTOR_COMPLETE_PAUZA
        stan = _stan_vnesku(home, tok, vnesok)
        if stan is None:
            continue                    # портал ще не піднявся
        if stan.get("ready"):
            return stan
        if stan.get("status") == "vidkhyleno":
            return None
        if not skazano and kazhy is not None:
            kazhy("портал не відповідав — завершую заливку ще раз…")
            skazano = True
        try:
            return _complete(home, vnesok, tok)
        except UploadError as exc:
            if exc.status == 429:
                pauza = min(max(float(exc.retry_after or 0.0), 1.0) + 1.0, POVTOR_429_MAKS)
                continue
            if exc.status in RESTART_STATUSY or _ne_diishlo(exc):
                continue
            if exc.status is not None and exc.status < 500 and exc.status != 409:
                raise                   # вердикт пулу (ворота, стеля) — як і без рестарту
            return None
    return None


def _adresa_reiestratsii(home: str, replaces: int | None, why: str,
                         replace_own: bool = False) -> str:
    """Адреса реєстрації; заміна власного внеску — параметрами запиту.

    Параметри, а не поле маніфесту: маніфест — знімок того, що приїхало, і
    сервер зберігає його доказом, а заміна — намір видавця на цей раз.
    `replace_own` — номер свого чинного внеску в тій самій книзі знаходить пул.
    """
    from urllib.parse import urlencode

    if replace_own:
        return f"{home}/contributions?" + urlencode({"replace_own": "true", "why": why})
    if replaces is None:
        return f"{home}/contributions"
    return f"{home}/contributions?" + urlencode({"replaces": int(replaces), "why": why})


def _tok_i_dim(base: str) -> tuple[str, str]:
    tok = token()
    if not tok:
        raise UploadError(
            "немає ключа Супряги. Увійдіть: `nysh share login` — або покладіть "
            f"ключ у {ENV_NAME} (видається в кабінеті на nyshporka.online)")
    home = catalog.base_url(base)
    if not catalog.may_send_key(home, explicit=False):
        raise UploadError(
            f"ключ Супряги не надсилається на {home}: довірена лише "
            f"https://…{catalog.TRUSTED_DOMAIN}. Для свого сервера назвіть його "
            f"явно: {catalog.ENV_TRUST}=https://хост[:порт] (лише HTTPS)")
    return tok, home


def _merezha_dozvolena() -> None:
    # 🔴 Заборона мережі (`NYSHPORKA_NO_NETWORK`, тести й закриті машини): запит про умови
    # йде зі справжнім ключем зі сховища ключів, а другий ще й просить сервер надіслати
    # людині лист — у прогоні тестів цього статись не сміє.
    from nyshporka.sources.http import offline

    if offline():
        raise UploadError("мережу вимкнено (NYSHPORKA_NO_NETWORK) — пул про умови не питається")


def umovy(*, base: str = "") -> dict[str, Any]:
    """Умови Супряги для цього акаунта: чи візьме сервер внесок і під якою ліцензією
    його пакувати (`share.umovy`). Один короткий запит перед віддачею."""
    _merezha_dozvolena()
    tok, home = _tok_i_dim(base)
    return _request("GET", f"{home}/contributions/umovy", auth=tok, timeout=20, attempts=2)


def withdraw(contribution: int, why: str, *, base: str = "") -> dict[str, Any]:
    """Забрати власний внесок із каталогу Супряги.

    Поки внеском ніхто не скористався, пул ховає його одразу; взяли (перевірено,
    інші пишуть до справи нотатки) — ставить запит модерації. Нічого не
    видаляється: байти лишаються, і посилання, що вже пішло людям, працює.
    """
    tok, home = _tok_i_dim(base)
    return _request("POST", f"{home}/contributions/{int(contribution)}/withdraw",
                    body={"why": why}, auth=tok)


def stany(ids: list[int], *, base: str = "") -> list[dict[str, Any]]:
    """Чи чинні внески, які ця машина колись узяла з пулу."""
    if not ids:
        return []
    tok, home = _tok_i_dim(base)
    got = _request("POST", f"{home}/contributions/stan", body={"ids": ids}, auth=tok)
    return [i for i in got.get("items") or [] if isinstance(i, dict)]


def _z_chekanniam(tekst: str, retry_after: float | None) -> str:
    """Додати до відмови, КОЛИ пробувати знову, якщо пул це сказав.

    🔴 «Зачекайте чверть години» без годинника змушує людину пам'ятати
    момент відмови; агент і сценарій черги не пам'ятають його взагалі й
    повторюють одразу — і дістають ту саму відмову.
    """
    if retry_after is None:
        return tekst
    import time

    koly = time.strftime("%H:%M", time.localtime(time.time() + retry_after))
    return f"{tekst}\nпул просить зачекати {retry_after / 60:.0f} хв — повторіть після {koly}"


def publish(path: Path, *, base: str = "", auth: str = "",
            say: Callable[[str], None] | None = None,
            replaces: int | None = None, why: str = "",
            private_ok: bool = False, replace_own: bool = False) -> dict[str, Any]:
    """Див. `_publish`; тут — хронометраж етапів у відповіді й у відмові."""
    etapy = _Etapy()
    try:
        got = _publish(path, base=base, auth=auth, say=say, etapy=etapy,
                       replaces=replaces, why=why, private_ok=private_ok,
                       replace_own=replace_own)
    except UploadError as exc:
        exc.etapy = etapy.rows
        exc.krok = etapy.zbii()
        raise
    if etapy.rows:
        _tykhyi(say)(f"етапи: {etapy.summary()}")
    _zapamiataty(Path(path), got)
    return {**got, "etapy": etapy.rows}


def _zapamiataty(path: Path, got: dict[str, Any]) -> None:
    """Номер внеску — у журнал обміну, щоб `--replaces` було звідки взяти.

    🔴 Доти номер друкувався один раз і зникав разом із терміналом: людина,
    що перечитала справи, не мала де його знайти й віддала перечитане новими
    внесками поруч зі старими (лист 20.10.2026). Журнал — не стан пулу
    (`share list --mine` питає пул), а слід того, що віддала ця машина.
    """
    vnesok = got.get("contribution")
    if not vnesok or got.get("outcome") not in (VIDDANO, VZHE_Ye):
        return
    import contextlib

    from nyshporka.share import bundle, journal

    case: dict[str, Any] = {}
    with contextlib.suppress(Exception):
        case = dict(getattr(bundle.read_manifest(path), "case", None) or {})
    # Журнал — слід, а не умова заливки: внесок уже в пулі.
    with contextlib.suppress(Exception):
        journal.record(journal.PUBLISHED, contribution=int(vnesok),
                       outcome=got.get("outcome"), book=got.get("book"),
                       shifra=got.get("shifra") or case.get("shifra"),
                       case_key=case.get("key_local"), replaces=got.get("replaces"),
                       file=path.name)


def mine(*, base: str = "") -> list[dict[str, Any]]:
    """Власні внески людини в пулі, новіші першими (`GET /contributions/mine`)."""
    tok, home = _tok_i_dim(base)
    out: list[dict[str, Any]] = []
    before: int | None = None
    while True:
        url = f"{home}/contributions/mine" + (f"?before={before}" if before else "")
        got = _request("GET", url, auth=tok)
        out += [i for i in got.get("items") or [] if isinstance(i, dict)]
        before = got.get("next_before")
        if not before:
            return out


def _publish(path: Path, *, base: str, auth: str,
             say: Callable[[str], None] | None, etapy: _Etapy,
             replaces: int | None = None, why: str = "",
             private_ok: bool = False, replace_own: bool = False) -> dict[str, Any]:
    """Віддати зібраний пакет у пул.

    Повертає відповідь сервера. Повторний виклик із тим самим змістом
    безпечний: пул упізнає його за хешем змісту й скаже `duplicate`, а не
    заведе другий внесок.

    `say` — куди казати хід заливки. 🔴 Не прикраса: мовчазна заливка на
    повільному каналі триває хвилини, і агент-помічник убивав її за
    тайм-аутом свого інструмента як завислу — внесок лишався без байтів.
    """
    from nyshporka.share import bundle, kroky

    path = Path(path)
    if not path.exists():
        raise UploadError(f"немає файлу {path}")
    etapy.pro["file"] = path.name
    # 🔴 Файл геометрії — не пакет. `geom_path` від нього повертає його ж, тож
    # він їхав і на місце тексту, і на місце геометрії: 28.09.2026 так 31
    # внесок ліг у пул без жодної сторінки тексту, коли `publish` кликали
    # циклом по всіх `*.nyshtext` теки. Геометрія їде разом зі своїм текстом.
    if path.name.endswith(bundle.GEOM_SUFFIX):
        tekstovyi = path.with_name(path.name[: -len(bundle.GEOM_SUFFIX)] + bundle.SUFFIX)
        raise UploadError(
            f"{path.name} — файл геометрії, а не пакет. Заливайте текстовий пакет "
            f"{tekstovyi.name}: геометрія поїде разом із ним.")
    tok = auth or token()
    if not tok:
        raise UploadError(
            "немає ключа Супряги. Увійдіть: `nysh share login` — або покладіть "
            f"ключ у {ENV_NAME} (видається в кабінеті на nyshporka.online)"
        )

    home = catalog.base_url(base)
    if not catalog.may_send_key(home, explicit=bool(auth)):
        # 🔴 Ключ зі сховища — обліковий запис людини. На чужу адресу він не
        # їде навіть тоді, коли її задала змінна оточення: так його не
        # виманити підміною `NYSHPORKA_TOLOKA`.
        raise UploadError(
            f"ключ Супряги не надсилається на {home}: довірена лише "
            f"https://…{catalog.TRUSTED_DOMAIN}. Для свого сервера назвіть його "
            f"явно: {catalog.ENV_TRUST}=https://хост[:порт] (лише HTTPS)")
    try:
        with etapy("manifest"):
            # 🔴 Заявка й залиті байти — з одного читання файлу. Доти файл читався двічі, і
            # коли між ними його переписало інше пакування, внесок частини 1 привіз
            # текст частини 2 (26.12.2026).
            tekst = path.read_bytes()
            manifest = bundle.read_manifest(path, raw=tekst)
    except (OSError, ValueError, bundle.BundleError, EOFError) as exc:
        raise UploadError(f"не прочитати пакет {path.name}: {exc}") from exc
    pro_spravu = getattr(manifest, "case", None) or {}
    etapy.pro.update(case_key=pro_spravu.get("key_local"), shifra=pro_spravu.get("shifra"))
    # 🔒 Остання лінія: пакет міг зібратись до того, як справу позначили private.
    if not private_ok:
        from nyshporka.cases import privacy

        key = str(pro_spravu.get("key_local") or "")
        passport = privacy.is_private(key) if key else None
        if passport is not None:
            raise UploadError(privacy.refusal(key, passport, "віддача в Супрягу"),
                              klas="private")

    reiestratsiia = _adresa_reiestratsii(home, replaces, why, replace_own)
    with etapy("register", method="POST", url=kroky.adresa(reiestratsiia)):
        got = _request("POST", reiestratsiia, body=manifest.as_json(), auth=tok)
    etapy.pro["contribution"] = got.get("contribution")
    pro_vnesok = f"{kroky.adresa(home)}/contributions/{got.get('contribution')}"
    if got.get("duplicate"):
        if got.get("rejudge") and got.get("contribution"):
            # 🔴 Пул відхиляв цей текст ІНШИМИ воротами, ніж має зараз, і
            # байти в нього лежать. Без цього кроку пакет, відхилений через
            # ваду воріт, лишався відхиленим і після її виправлення: дубль
            # посилань не видає, а вердикт ніхто не переглядав.
            _tykhyi(say)("пул відхиляв цей текст старими воротами — перевіряє наново…")
            with etapy("complete", method="POST", url=f"{pro_vnesok}/complete"):
                done = _complete(home, got["contribution"], tok)
            return _public({**got, **done, "duplicate": False, "rejudged": True})
        # Без методу й адреси: найчастіше це «геометрія вже там», і запиту немає.
        with etapy("attach_geom"):
            return _public(_attach_geometry(got, path, home=home, tok=tok,
                                            manifest=manifest))

    upload = got.get("upload") or {}
    if not upload.get("text") or not got.get("contribution"):
        raise UploadError("пул не видав посилання на заливання")

    # 🔴 Від цього місця внесок уже зареєстровано, і будь-який збій лишає в
    # пулі оболонку без байтів — ні в черзі, ні в каталозі. Байти йдуть у
    # сховище повз сервер, тож сам він про обрив не дізнається ніколи: про
    # це мусить сказати клієнт (`_zvit_pro_zbii`).
    vnesok = got["contribution"]
    kazhy = _tykhyi(say)
    etap = "put_text"
    cherez_server = False
    try:
        try:
            with etapy("put_text", len(tekst), method="PUT",
                       url=kroky.adresa(upload["text"], lyshe_host=True)):
                _zalyty(upload["text"], tekst, "текст", kazhy)
        except UploadError as exc:
            if exc.klas not in _ZAPASNYI_KLASY:
                raise
            # 🔴 Сталий збій прямого шляху — пробуємо через сервер. Первинний
            # збій звітується однаково: саме його код (403 і `<Message>`)
            # каже, що зламано на шляху людини до сховища.
            kazhy("пряме сховище недоступне — заливаю текст через сервер Супряги…")
            try:
                with etapy("put_text_server", len(tekst), method="PUT",
                           url=f"{pro_vnesok}/text"):
                    prijniato = _zalyty(f"{home}/contributions/{vnesok}/text", tekst,
                                        "текст через сервер", kazhy,
                                        put=lambda url, blob: _zapasnyi_put(url, blob, tok))
            except UploadError as zapas:
                raise UploadError(f"{exc}\nзапасний шлях через сервер теж не вдався: "
                                  f"{zapas}", status=exc.status, klas=exc.klas,
                                  chomu=exc.chomu) from exc
            if not prijniato:
                raise           # старий пул без запасного маршруту
            _zvit_pro_zbii(home, tok, vnesok, etap, f"[{exc.klas}] {exc} → через сервер")
            cherez_server = True

        # Геометрія їде окремим об'єктом, і лише якщо пул її попросив: вона
        # важить ×10 від тексту й лягає тільки тому, у кого ті самі кадри.
        # 🔴 І лише свіжа: geom-файл від ПОПЕРЕДНЬОГО пакування цієї справи
        # (див. `_geom_fresh`) прив'язаний до іншого тексту.
        # 🔴 Запасним шляхом геометрія не їде: вона в десятки разів важча, і
        # пряме сховище їй однаково недоступне.
        geom = bundle.geom_path(path)
        if upload.get("geom") and _geom_fresh(path, geom, manifest) and not cherez_server:
            etap = "put_geom"
            blob = geom.read_bytes()
            with etapy("put_geom", len(blob), method="PUT",
                       url=kroky.adresa(upload["geom"], lyshe_host=True)):
                _zalyty(upload["geom"], blob, "геометрію", kazhy)

        etap = "complete"
        kazhy("пул перевіряє пакет…")
        with etapy("complete", method="POST", url=f"{pro_vnesok}/complete"):
            done = _complete(home, vnesok, tok)
    except UploadError as exc:
        # 🔴 429 і 409 на `complete` — не завжди відмова: так відповідає пул,
        # коли той самий внесок у цю мить перевіряє інший запит (див.
        # `_complete`). Їх розв'язує стан, як і обрив.
        sumnivnyi = etap == "complete" and exc.status in (409, 429)
        # Відмову самого пулу (ворота, стеля) сервер уже знає й записав, і
        # повтор тут не допоможе — тому й підказки повторити немає.
        if exc.status is not None and exc.status < 500 and not sumnivnyi:
            raise
        if etap == "complete" and (exc.status in RESTART_STATUSY or _ne_diishlo(exc)):
            # Окремим кроком: без нього прийнята справа лишалась би на диску з
            # останнім рядком «complete — відмова 502».
            with etapy("complete_again", method="POST", url=f"{pro_vnesok}/complete") as krok:
                pislia = _complete_pislia_restartu(home, tok, vnesok, kazhy)
                krok["result"] = _vyrok_stanu(pislia)
            if pislia is not None:
                return _public({**got, **pislia, "after_restart": True,
                                **({"via_server": True} if cherez_server else {})})
        if etap == "complete":
            # 🔴 Обрив на `complete` не каже, чи пул устиг прийняти внесок:
            # відповідь могла загубитись уже після прийняття. Звіт про збій і
            # «повторіть» на прийнятий внесок — неправда, тож спершу питаємо.
            with etapy("check_state", method="GET", url=pro_vnesok) as krok:
                stan = _dochekatysia(home, tok, vnesok, kazhy)
                krok["result"] = _vyrok_stanu(stan)
            if sumnivnyi and not (stan is not None and stan.get("ready")):
                raise
            if stan is not None and stan.get("ready"):
                kazhy("відповідь пулу загубилась, але внесок прийнято")
                return _public({**got, **stan, "confirmed_by_state": True,
                                **({"via_server": True} if cherez_server else {})})
        # Обрив до пулу чи його 5xx — тимчасове; сховище клас назвало саме.
        klas = exc.klas or TYMCHASOVYI
        _zvit_pro_zbii(home, tok, vnesok, etap, f"[{klas}] {exc}")
        porada = (_POVTORYTY.format(vnesok=vnesok) if klas == TYMCHASOVYI
                  else _NE_POVTORYTY.format(vnesok=vnesok, chomu=exc.chomu,
                                            issues=ISSUES))
        raise UploadError(f"{exc}\n{porada}", status=exc.status, klas=klas,
                          chomu=exc.chomu) from exc
    except OSError as exc:
        # Шлях до файлу в причину не йде: у ньому ім'я користувача машини.
        # Код помилки ОС іде — без нього «OSError» не відрізнити «файл
        # зайнятий антивірусом» (winerror 32) від «файлу немає» (errno 2).
        # 🔴 Але не кожен OSError тут — файл: мережеві збої (обрив сокета,
        # `URLError` з-під `_request`) теж його підкласи, і 27.09.2026 три
        # звіти «не прочитався файл пакета» прийшли на заливки, що через
        # 15 хвилин пройшли з тих самих файлів. Файлова помилка несе ім'я
        # файлу; немає його — це не читання пакета.
        if exc.filename is not None:
            _zvit_pro_zbii(home, tok, vnesok, etap,
                           f"не прочитався файл пакета: {_kod_os(exc)}")
            raise UploadError(f"не прочитати пакет: {exc}", klas=VIDMOVA) from exc
        _zvit_pro_zbii(home, tok, vnesok, etap, f"[{TYMCHASOVYI}] збій ОС чи мережі: "
                       f"{_kod_os(exc)}")
        raise UploadError(f"{exc}\n{_POVTORYTY.format(vnesok=vnesok)}",
                          klas=TYMCHASOVYI) from exc
    except KeyboardInterrupt:
        _zvit_pro_zbii(home, tok, vnesok, etap, "перервано (Ctrl+C)")
        raise
    if cherez_server:
        return _public({**got, **done, "via_server": True})
    return _public({**got, **done})


#: Класи прямого збою, на які є сенс пробувати сервер: сталі, пов'язані з
#: дорогою до сховища. Тимчасовий обрив — ні: його лікує повтор.
_ZAPASNYI_KLASY = frozenset({"vidmova", "blokuvannia", "sertyfikat", "proksi"})


def _zapasnyi_put(url: str, blob: bytes, tok: str) -> bool:
    """PUT тексту на сервер пулу. `False` — старий пул маршруту не знає.

    Три спроби на обрив, як у прямого PUT; відмову сервера не повторюємо.
    """
    import time

    import httpx

    from nyshporka.sources.http import app_ua, proxy_url

    headers = {"Authorization": f"Bearer {tok}", "User-Agent": app_ua(),
               "Content-Type": "application/octet-stream"}
    ostannia = ""
    for sproba in range(len(PUT_PAUZY) + 1):
        if sproba:
            time.sleep(PUT_PAUZY[sproba - 1])
        try:
            resp = _syrovyi_put(url, content=blob, headers=headers, timeout=300.0,
                                proxy=proxy_url())
        except httpx.TransportError as exc:
            ostannia = f"{type(exc).__name__}: {exc}"
            continue
        if resp.status_code in (404, 405):
            return False
        if resp.status_code >= 500:
            ostannia = f"HTTP {resp.status_code}"
            continue
        if resp.status_code >= 400:
            try:
                detail = str(resp.json().get("detail") or "")
            except Exception:
                detail = ""
            raise UploadError(f"сервер не прийняв текст: HTTP {resp.status_code}"
                              + (f" — {detail}" if detail else ""),
                              status=resp.status_code)
        return True
    raise UploadError(f"сервер не прийняв текст після {len(PUT_PAUZY) + 1} спроб: "
                      f"{ostannia}")


#: Що робити після збою заливки — прямо в тексті помилки. 🔴 Вивід команди —
#: єдине, що гарантовано читає будь-який агент: скіли стоять не в кожного.
_POVTORYTY = ("Внесок {vnesok} уже заведено в пулі. Повторіть ту саму команду "
              "пізніше — пул підхопить цей внесок, другого не створить.")
_NE_POVTORYTY = ("Повтор тієї самої команди цього не виправить: {chomu}. "
                 "Внесок {vnesok} заведено, звіт про збій уже надіслано "
                 "розробникові. Напишіть, будь ласка, на {issues}, додавши цей "
                 "текст дослівно.")

#: Як часто казати «ще заливаю», поки PUT іде.
PULS_S = 15.0


def _tykhyi(say: Callable[[str], None] | None) -> Callable[[str], None]:
    """Хід заливки, який не може її обірвати.

    🔴 Рядок ходу — прикраса, а байти — робота. 28.09.2026 три внески ДАОО 37-2
    лягли в пул без тексту: вивід `publish` ішов у пайп, читач якого вже
    закрився, і запис першого ж рядка «заливаю текст…» у stderr на Windows дав
    `OSError [Errno 22]` — заливку обірвано до PUT, а звіт назвав це збоєм
    мережі. Після першої відмови виводу рядки просто більше не пишуться.
    """
    if say is None:
        return lambda _t: None
    zlamano = False

    def _say(tekst: str) -> None:
        nonlocal zlamano
        if zlamano:
            return
        try:
            say(tekst)
        except (OSError, ValueError):   # закритий пайп / закритий потік
            zlamano = True

    return _say


def _zalyty(url: str, blob: bytes, shcho: str, say: Callable[[str], None],
            put: Callable[[str, bytes], Any] | None = None) -> bool:
    """PUT із ходом: розмір до, пульс під час, час після.

    `put` повертає `False`, коли адресат шляху не знає (старий пул) — тоді й
    тут `False`, і рядка «✓» немає.
    """
    import threading
    import time

    say(f"заливаю {shcho}: {len(blob) / (1 << 20):.1f} МБ…")
    start = time.monotonic()
    stop = threading.Event()

    def _puls() -> None:
        while not stop.wait(PULS_S):
            say(f"…ще заливаю {shcho}, {time.monotonic() - start:.0f} с")

    # Демон: убитий чи перерваний процес не мусить чекати на пульс.
    puls = threading.Thread(target=_puls, daemon=True)
    puls.start()
    try:
        prijniato = (put or _put)(url, blob) is not False
    finally:
        stop.set()
        puls.join(timeout=1.0)
    if prijniato:
        say(f"✓ {shcho} за {time.monotonic() - start:.0f} с")
    return prijniato


def _zvit_pro_zbii(home: str, tok: str, vnesok: Any, etap: str, prychyna: str) -> None:
    """Сказати пулу, що заливання впало. Навмання: одна спроба, без помилок.

    🔴 Звіт не має права зробити збій гіршим — ні затримати людину на
    повторах, ні підмінити справжню причину своєю. Старий пул цього маршруту
    не знає (404), і це теж мовчки.
    """
    from nyshporka.sources.http import app_ua

    try:
        fetcher = catalog._fetcher(home, timeout=10.0, attempts=1, auth=tok,
                                   accept_json=True)
        fetcher.post(f"{home}/contributions/{vnesok}/failed", json_body={
            "stage": etap, "error": prychyna[:500], "client": app_ua()})
    except Exception:
        # Звіт про збій сам не падає.
        pass


def _vyrok_stanu(stan: dict[str, Any] | None) -> str:
    """Чим скінчилась звірка після обриву — словом для рядка кроку."""
    if stan is None:
        return "no_answer"
    if stan.get("ready"):
        return "accepted"
    return "rejected" if stan.get("status") == "vidkhyleno" else "not_accepted"


def _stan_vnesku(home: str, tok: str, vnesok: Any) -> dict[str, Any] | None:
    """Спитати пул, що сталося з внеском. `None` — не вдалося дізнатись.

    Одна коротка спроба: це звірка після обриву, і вона не має права тримати
    людину довше за сам обрив. Старий пул маршруту не знає (404/405) — тоді
    теж `None`, і все йде, як ішло до появи цієї звірки.
    """
    try:
        fetcher = catalog._fetcher(home, timeout=10.0, attempts=1, auth=tok,
                                   accept_json=True)
        got = json.loads(fetcher.get(f"{home}/contributions/{vnesok}").text)
    except Exception:
        return None
    return got if isinstance(got, dict) else None


def _kod_os(exc: OSError) -> str:
    """`PermissionError errno=13 winerror=32` — тип і коди, без шляху й тексту.

    Текст помилки Windows несе шлях до файлу, а в ньому ім'я користувача.
    """
    out = [type(exc).__name__]
    if exc.errno is not None:
        out.append(f"errno={exc.errno}")
    winerror = getattr(exc, "winerror", None)
    if winerror is not None:
        out.append(f"winerror={winerror}")
    return " ".join(out)


#: Чим закінчилась віддача — одне слово на всі обличчя.
VIDDANO = "viddano"          # новий внесок прийнято
VZHE_Ye = "vzhe_ye"          # такий самий текст уже в каталозі
VIDKHYLENO = "vidkhyleno"    # такий самий текст подавали, і пул його відхилив
NE_HOTOVO = "ne_hotovo"      # такий самий текст заведено, але не прийнято


def outcome(got: dict[str, Any]) -> str:
    """Що насправді сталося з віддачею.

    🔴 `duplicate` сам по собі НЕ означає «текст у Супрязі». Сервер каже
    `duplicate` і на свій ВІДХИЛЕНИЙ внесок, і на чужий незавершений — тож
    «цей текст уже в Супрязі» на такій відповіді означав би, що людина
    вважає справу відданою, а в каталозі її немає.
    """
    if got.get("duplicate"):
        if str(got.get("status") or "") == "vidkhyleno":
            return VIDKHYLENO
        if got.get("ready") is False:
            return NE_HOTOVO
        return VZHE_Ye
    if str(got.get("status") or "") == "vidkhyleno":
        return VIDKHYLENO
    return VIDDANO if got.get("ready", True) else NE_HOTOVO


OUTCOME_TEXT = {
    VIDDANO: "віддано в Супрягу",
    VZHE_Ye: "цей текст уже в Супрязі",
    VIDKHYLENO: "такий самий текст пул уже відхиляв — у каталозі його немає",
    NE_HOTOVO: "такий самий текст заведено в пулі, але ще не прийнято — "
               "у каталозі його поки немає",
}


def _public(got: dict[str, Any]) -> dict[str, Any]:
    """Відповідь пулу без підписаних посилань на заливання.

    🔴 Посилання на двадцять хвилин дає право писати в сховище від імені
    внеску. Потрібне воно лише тут, а далі потрапляло б у `--json`, у
    результат завдання демона й у журнали — тобто в місця, які люди
    копіюють у чати.
    """
    out = {k: v for k, v in got.items() if k not in ("upload", "expires")}
    out["outcome"] = outcome(out)
    return out


def _geom_fresh(text_path: Path, geom: Path, manifest: Any = None) -> bool:
    """Чи geom-файл зібрано разом із цим текстовим, а не колись раніше.

    Ім'я geom-пакета детерміноване, тож `pack --no-geometry` після давнього
    пакування з геометрією лишав поруч чужі рамки — і віддача підхоплювала
    їх до нового тексту. Свіжий — той, чий маніфест несе той самий хеш
    змісту, що й текстовий. `manifest` — маніфест уже залитого тексту: сам файл
    інше пакування могло тим часом замінити.
    """
    from nyshporka.share import bundle

    if not geom.is_file():
        return False
    try:
        a = manifest if manifest is not None else bundle.read_manifest(text_path)
        b = bundle.read_manifest(geom)
    except Exception:
        return False
    ha, hb = a.decode.get("content_sha256"), b.decode.get("content_sha256")
    if ha or hb:
        return bool(ha) and ha == hb
    # Пакет без хеша змісту (старий голос): тоді «той самий захід пакування» —
    # однаковий час збірки маніфесту, який пишеться в обидва файли разом.
    return bool(a.created) and a.created == b.created and a.shifra == b.shifra


def _attach_geometry(got: dict[str, Any], path: Path, *, home: str, tok: str,
                     manifest: Any) -> dict[str, Any]:
    """Текст уже в пулі, геометрії при ньому немає — довезти її окремо.

    🔴 Без цього кроку геометрію до залитого тексту не додати НІЯК: той самий
    текст пул упізнає за хешем змісту й відповідає `duplicate`, не видаючи
    посилань. Саме так перші десять засіяних справ лишились без рамок.
    """
    from nyshporka.share import bundle

    geom = bundle.geom_path(path)
    # Старий пул полів `geometry`/`mine` не віддає — тоді нічого не робимо.
    if (got.get("geometry") is not False or not got.get("mine")
            or got.get("ready") is False or not _geom_fresh(path, geom)):
        return got
    attach = _request(
        "POST", f"{home}/contributions/{got['contribution']}/geometry",
        body=manifest.as_json(), auth=tok)
    url = (attach.get("upload") or {}).get("geom")
    if not url:
        return {**got, "geometry_attach": attach}
    _put(url, geom.read_bytes())
    done = _complete(home, got["contribution"], tok)
    return {**got, **done, "geometry_attached": True}


def _syrovyi_put(url: str, *, content: bytes, headers: dict[str, str],
                 timeout: float, proxy: str | None) -> Any:
    """Один PUT через транспорт «спершу IPv4» (`sources.http.transport`).

    Не `httpx.put`: той транспорту не приймає, а саме на з'єднанні зі
    сховищем 28.09.2026 губилось по ~43 с на кожен файл.
    """
    import httpx

    from nyshporka.sources.http import transport

    with httpx.Client(transport=transport(proxy), timeout=timeout) as c:
        return c.put(url, content=content, headers=headers)


def _put_bytes(url: str, blob: bytes, *, auth: str,
               content_type: str = "application/octet-stream") -> int:
    """PUT малих байтів на сервер пулу з ключем (кроп звіреного рядка).

    Повертає код відповіді; відмову (4xx/5xx) показує `UploadError` з текстом
    пулу. Без повторів: кроп — десятки кілобайтів, і повтор зробить `note push`.
    """
    from nyshporka.sources.http import app_ua, proxy_url

    headers = {"Authorization": f"Bearer {auth}", "User-Agent": app_ua(),
               "Content-Type": content_type}
    try:
        resp = _syrovyi_put(url, content=blob, headers=headers, timeout=60.0,
                            proxy=proxy_url())
    except Exception as exc:  # обрив мережі: OSError або httpx.HTTPError
        raise UploadError(f"кроп не відправився: {exc}") from exc
    if resp.status_code >= 400:
        raise UploadError(f"пул не прийняв кроп: {resp.status_code} {resp.text[:200]}",
                          status=resp.status_code)
    return int(resp.status_code)


def _get_bytes(url: str, *, auth: str, max_bytes: int = 1 << 20) -> bytes:
    """Байти з пулу з ключем (кроп для трену власника)."""
    from nyshporka.sources.http import HttpError

    try:
        resp = catalog._fetcher(url, auth=auth).get(url, max_bytes=max_bytes)
    except HttpError as exc:
        raise UploadError(catalog.reason(exc), status=exc.status) from exc
    except catalog.PoolError as exc:
        raise UploadError(str(exc)) from exc
    return bytes(resp.content)


def _signed_headers(url: str) -> set[str]:
    """Заголовки, які накриває підпис presigned-посилання (`X-Amz-SignedHeaders`)."""
    from urllib.parse import parse_qs, urlsplit

    q = {k.lower(): v for k, v in parse_qs(urlsplit(url).query).items()}
    raw = (q.get("x-amz-signedheaders") or [""])[0]
    return {h.strip().lower() for h in raw.split(";") if h.strip()}


def _put(url: str, blob: bytes) -> None:
    """Покласти байти за підписаним посиланням.

    ⚠️ Жодного зайвого заголовка: підпис накриває рівно те, що в ньому
    перелічено, і дописаний параметр чи заголовок дає `SignatureDoesNotMatch`
    — помилку, яка читається як «сховище зламалось».

    🔴 `If-None-Match: *` — лише коли його вписав у підпис сервер. Умовний
    PUT закриває вікно підміни: після прийняття внеску власник посилання ще
    хвилини мав би право перезалити файл, і качали б не те, що пройшло
    ворота. Захищає він, лише коли заголовок ПІДПИСАНИЙ (нечесний клієнт
    свого просто не пошле), тож рішення за сервером, а клієнт іде за
    підписом: підписано — шле, ні — не шле, і нічого не ламається.

    412 на такому PUT означає «об'єкт уже лежить» — найчастіше це повтор
    після обриву, коли перша спроба встигла дописати. Тоді далі йде
    `complete`, і сервер сам звірить те, що лежить, своїми воротами.
    """
    import time

    import httpx

    from nyshporka.sources.http import proxy_url

    headers: dict[str, str] = {}
    conditional = "if-none-match" in _signed_headers(url)
    if conditional:
        headers["If-None-Match"] = "*"
    ostannia = ""
    klas, chomu = TYMCHASOVYI, ""
    for sproba in range(len(PUT_PAUZY) + 1):
        if sproba:
            time.sleep(PUT_PAUZY[sproba - 1])
        try:
            # 🔴 Через той самий проксі, що й решта запитів Нишпорки. Без
            # нього в людини, якій мережа доступна лише тунелем, реєстрація
            # проходила, а байти — ні.
            resp = _syrovyi_put(url, content=blob, headers=headers, timeout=300.0,
                                proxy=proxy_url())
        except httpx.TransportError as exc:
            ostannia = f"{type(exc).__name__}: {_bez_posylannia(str(exc), url)}"
            klas, chomu = _klas_obryvu(exc)
            # 🔴 Відкинуте з'єднання — блокування лише з другого разу. 04.10.2026
            # у внеску 2198 одне-єдине 10061 упало між двома прямими заливками
            # з тієї ж адреси за ті самі пів хвилини; без повтору текст пішов
            # через сервер, а людина дістала пораду шукати фаєрвол.
            povtoryty = klas == TYMCHASOVYI or (
                klas == BLOKUVANNIA and not sproba and _vidkynuto(exc))
            if not povtoryty:
                # Сталий збій повтор не виправить — не тримаємо людину.
                break
            continue
        except httpx.HTTPError as exc:
            raise UploadError(f"сховище не прийняло байти: {type(exc).__name__}: "
                              f"{_bez_posylannia(str(exc), url)}", klas=VIDMOVA,
                              chomu="клієнт не зміг сформувати запит") from None
        # 412 на повторі після обриву — перша спроба встигла дописати.
        if conditional and resp.status_code == 412:
            return
        if resp.status_code >= 500:
            ostannia = f"HTTP {resp.status_code}"
            klas, chomu = TYMCHASOVYI, ""
            continue
        if resp.status_code >= 400:
            raise UploadError(
                f"сховище не прийняло байти: HTTP {resp.status_code}" + _kod_s3(resp),
                klas=VIDMOVA,
                chomu="сховище відхилило заливку — це вада на нашому боці, а не у вас")
        return
    skilky = f" після {sproba + 1} спроб" if sproba else ""
    raise UploadError(f"сховище не прийняло байти{skilky}: {ostannia}",
                      klas=klas, chomu=chomu)


def _klas_obryvu(exc: Exception) -> tuple[str, str]:
    """Чи допоможе повтор: клас і людське «чому» — з тексту винятку httpx.

    🔴 Реєстрація в пул щойно пройшла, тобто інтернет на машині є. Тож
    нерозв'язна чи відкинута адреса сховища — це не «мережа моргнула», а
    щось між людиною й сховищем, і воно не зникне за п'ять секунд.
    """
    import httpx

    from nyshporka.sources.http import proxy_url

    tekst = str(exc)
    nyzh = tekst.lower()
    if "certificate_verify_failed" in nyzh or "certificate verify failed" in nyzh:
        return SERTYFIKAT, ("з'єднання зі сховищем перехоплює програма на цій "
                            "машині чи в мережі (найчастіше антивірус із перевіркою "
                            "HTTPS), і сертифікат не сходиться")
    zadano_proksi = bool(proxy_url() or os.environ.get("HTTPS_PROXY")
                         or os.environ.get("https_proxy"))
    if isinstance(exc, httpx.ProxyError) or (
            zadano_proksi and isinstance(exc, httpx.ConnectError)):
        return PROKSI, ("проксі, заданий на цій машині, не пускає до сховища; "
                        "перевірте NYSHPORKA_PROXY_URL чи HTTPS_PROXY")
    if isinstance(exc, httpx.ConnectError) and (_vidkynuto(exc) or any(m in nyzh for m in (
            "getaddrinfo", "11001", "name or service not known",
            "nodename nor servname", "10013"))):
        return BLOKUVANNIA, ("адреса сховища (r2.cloudflarestorage.com) недосяжна з "
                             "цієї мережі, хоча сайт Супряги відповідає — схоже на "
                             "блокування фаєрволом, батьківським контролем чи "
                             "провайдером")
    return TYMCHASOVYI, ""


def _vidkynuto(exc: Exception) -> bool:
    """Чи адреса відкинула з'єднання (RST), а не просто не знайшлась.

    Нерозв'язне ім'я тримається, доки його ріже фільтр, а одиночний RST
    дає й перепідключення VPN чи антивірус, що перезапускає мережевий
    захист, — тому на ньому `_put` пробує вдруге, перш ніж кликати блокування.
    """
    import httpx

    nyzh = str(exc).lower()
    return isinstance(exc, httpx.ConnectError) and (
        "10061" in nyzh or "connection refused" in nyzh)


def _bez_posylannia(tekst: str, url: str) -> str:
    """Причина збою без підписаного посилання.

    🔴 Посилання дає право писати в сховище, а причина їде в журнали, у
    `--json` і на сервер. Вирізається будь-яка адреса, а не лише ця: httpx
    буває цитує її з іншими параметрами.
    """
    import re

    return re.sub(r"https?://\S+", "<посилання>", tekst.replace(url, "<посилання>"))[:300]


def _kod_s3(resp: Any) -> str:
    """Код і пояснення відмови S3 із тіла.

    🔴 Лише коду мало: «підпис не зійшовся» (`SignatureDoesNotMatch` — щось
    змінило запит), «доступ заборонено» (`AccessDenied` — умова токена,
    яким підписано посилання, напр. фільтр IP) і «термін минув» дають той
    самий 403 і розрізняються лише `<Code>`/`<Message>`. 26–27.09.2026 саме
    `AccessDenied` у сторонньої людини вказав на IP-фільтр токена Супряги.
    """
    import re

    try:
        tilo = resp.text or ""
    except Exception:
        return ""
    kod = re.search(r"<Code>([^<]{1,64})</Code>", tilo)
    poiasnennia = re.search(r"<Message>([^<]{1,300})</Message>", tilo)
    chastyny = [c.group(1).strip() for c in (kod, poiasnennia) if c]
    return f" ({': '.join(chastyny)})" if chastyny else ""
