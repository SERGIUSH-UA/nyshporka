"""📥 Джерело матеріалу — один контракт на архіви, дзеркала й локальні теки.

Досі кожен архів мав власний скрипт із власними прапорцями, і жоден із них не
було видно з застосунку: вкладка «звідки взяти справу» не існувала, бо не
існувало спільної форми. Тут ця форма з'являється.

Одне джерело відповідає на чотири питання, і кожне з них опційне:

    search    «де взагалі є щось про моє село» — пошук по каталогу
    browse    «що лежить у цьому фонді» — дерево
    manifest  «що саме принесе завантаження» — скільки кадрів, який покажчик
    fetch     власне завантаження, з прогресом

🔴 Чому `manifest` окремо від `fetch`. Справа буває на кілька гігабайтів, і
питання «скільки це» мусить мати відповідь до того, як почалось качання. Без
цього єдиний спосіб дізнатись обсяг — почати й подивитись, а перервана закачка
лишає теку в невизначеному стані.

🔴 Чому `ref` непрозорий. У кожного архіву своя адресація: у ARCHIUM це номер
справи, у дзеркала плівок — ідентифікатор теки, у локальної теки — шлях.
Спроба звести їх до спільного «ключа справи» ламається на першому ж архіві з
іншою нумерацією, тож `ref` лишається рядком, який розуміє тільки те джерело,
що його видало.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol, runtime_checkable

#: `address` — знайти справу за ШИФРОЮ, а не за текстом заголовка. Здатність
#: окрема від `search` навмисно: каталог часто вміє одне й не вміє друге —
#: зведений покажчик шукає живим запитом лише по назві, тож спитати його
#: «що це за 127-1078-1662» нічим, хоч сам він цю шифру в кожному хіті й
#: друкує. Без окремої здатності нуль такого джерела читався б як «справи
#: немає», а він означає «його про це не питали».
Capability = Literal["search", "browse", "manifest", "fetch", "address"]

#: Куди джерело звітує про поступ. Сигнатура навмисно збігається з
#: `core.progress.emit`, щоб завантаження, читання й трен виглядали однаково.
ProgressFn = Callable[..., None]


class Hits(list["Hit"]):
    """Видача пошуку, яка знає, що вона НЕПОВНА.

    Звичайний список знахідок плюс `truncated` — чому перелік обрізано
    (порожньо — не обрізано). 🔴 Для джерел, у яких обрізка не зводиться до
    сталої стелі (`search_ceiling`): живий пошук archium гортає обмежене
    число сторінок, а відсів за фондом робиться вже після них, тож нуль по
    фонду може бути нулем перших сторінок, а не архіву. Мовчки така обрізка
    читалась би як повний перелік — знаменник для негативу (аудит 29.09.2026).
    """

    truncated: str = ""


@dataclass(frozen=True)
class Hit:
    """Знахідка в каталозі — те, що показують у списку результатів."""

    source: str
    ref: str
    title: str = ""
    years: str = ""
    place: str = ""
    shifra: str = ""
    frames: int | None = None
    #: Чи можна це завантажити прямо звідси. Каталог часто знає про справу
    #: більше, ніж уміє дати: опис є, а сканів немає. Показати таку справу
    #: корисно (це відповідь «де шукати»), але обіцяти завантаження — ні.
    acquirable: bool = False
    note: str = ""
    #: Сторінка знахідки у джерела — там, де читати про неї далі.
    #: 🔴 Потрібна саме тим джерелам, які не віддають файлів: покажчик знає про
    #: справу все, крім самої справи, і без адреси його знахідка перетворюється
    #: на рядок, з яким нічого не зробиш.
    url: str = ""
    #: Архів і фонд знахідки — нашими кодами, коли джерело їх знає.
    #: 🔴 Розібрані поля, а не самий рядок шифри. Пошук по каталогах — перший
    #: крок циклу «знайти фонд → оцінити → зібрати його реєстр», і другий крок
    #: неможливий, поки фонд лишається шматком тексту всередині шифри: з десяти
    #: знахідок не видно, чи вони з одного фонду, чи з шести різних, і спитати
    #: покажчик про сам фонд теж нема чим.
    repo: str = ""
    fond: str = ""
    #: Код архіву так, як його зве саме джерело («ДАЖО», «ЦДІАК»).
    #: 🔴 Окремо від `repo`, і обидва потрібні. `repo` — наш канонічний код, і
    #: він порожній для архіву, якого немає в паку: підставлений туди чужий код
    #: завів би архів, якого ми не тримаємо, і звірка «чи є цей фонд у нас»
    #: порівнювала б його сам із собою. Але гасити через це саму назву не можна
    #: — покажчик її назвав, і «? ф.118» замість «ДАЖО ф.118» приховує рівно те,
    #: заради чого до зведеного покажчика й ідуть: архів, якого ми ще не знаємо.
    archive: str = ""
    #: Лист документа, на якому стоїть збіг, — для джерел, що шукають у ТЕКСТІ.
    #: 🔴 Окремо від `frames`: там обсяг справи, а тут місце слова в ній. Злиті
    #: в одне поле, «1252» читалось би то як «у справі 1252 кадри», то як
    #: «слово на 1252-му», і гортати довелось би навмання.
    page: int | None = None
    #: Адреса вирізки навколо слова (http/https). Картинку тягне браузер чи
    #: людина за посиланням, не ми: знахідка без кропа вимагає завантаження
    #: цілої справи лише для того, щоб побачити, чи це взагалі прізвище.
    crop_url: str = ""


@dataclass(frozen=True)
class Node:
    """Вузол дерева при перегляді джерела."""

    ref: str
    label: str
    kind: Literal["folder", "case", "file"] = "folder"
    frames: int | None = None
    size: int | None = None


@dataclass(frozen=True)
class Sheet:
    """Рядок поаркушевого покажчика: які кадри що накривають.

    🔴 Це найцінніше, що може дати джерело, і воно рідко буває. Покажчик
    відповідає «де метрики мого села» без жодного завантаження — тобто закриває
    найбільшу аудиторію одним запитом.
    """

    frm: int
    to: int
    label: str = ""


@dataclass(frozen=True)
class Manifest:
    """Що саме принесе завантаження."""

    source: str
    ref: str
    title: str = ""
    #: 🔴 `None` — «джерело не назвало числа», і це не те саме, що нуль.
    #: Поки поле було просто `int`, обидва стани злипались, і завантаження
    #: нічого не могло довести: звірка з нулем або мовчить завжди, або лається
    #: завжди. Різницю породжують самі джерела — Commons знає `pagecount` лише
    #: для багатосторінкових, локальна тека не знає сторінок PDF без читача, —
    #: тож сховати її тут означало б вигадати знаменник за них.
    #: Сусідні `Hit.frames` і `Node.frames` це вміли давно.
    frames: int | None = 0
    bytes_estimate: int | None = None
    sheets: tuple[Sheet, ...] = ()
    #: Довільні поля джерела — потраплять у сайдкар теки як є.
    meta: dict[str, object] = field(default_factory=dict)

    def frames_for(self, label_part: str) -> tuple[int, int] | None:
        """Діапазон кадрів за фрагментом підпису покажчика."""
        needle = label_part.casefold()
        for s in self.sheets:
            if needle in s.label.casefold():
                return (s.frm, s.to)
        return None


@dataclass
class FetchResult:
    """Що справді лягло на диск.

    ⚠ Тут немає властивості «успішно», і це навмисно. Вона була — `frames > 0
    and not errors`, — не мала жодного викликача й відповідала на питання, на
    яке результат сам по собі відповісти не може: повнота доводиться звіркою зі
    знаменником (`Manifest.frames`), а не відсутністю помилок. Дзеркало, що
    віддало сорок кадрів із трьохсот без жодного збою, проходило її як успіх.
    До того ж повторне завантаження вже готової теки (усе в `skipped`,
    `frames == 0`) вона оголошувала невдалим.
    """

    dest: Path
    frames: int = 0
    bytes: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)
    #: Те, що людина мусить знати про взяте, але що не є збоєм завантаження:
    #: «у книги немає текстового шару», «шар битий». 🔴 Окремо від `errors`,
    #: бо помилка робить теку неповною й код виходу ненульовим — а тут файл
    #: ліг цілим, просто шукати в ньому регексом не вийде.
    notes: list[str] = field(default_factory=list)
    #: Чому не взялись кадри — причина → скільки (`cause_of`). 🔴 Окремо від
    #: текстів `errors`: «кадру там немає», «відмовлено в доступі», «відсікає за
    #: темпом» і «хост лежить» вимагають різних дій, а з рядка «HTTP 403» це
    #: мусив вичитувати той, хто щойно поставив застосунок.
    causes: dict[str, int] = field(default_factory=dict)

    def blame(self, exc: BaseException) -> str:
        """Записати причину збою одного кадру; повертає її код."""
        cause = cause_of(exc)
        self.causes[cause] = self.causes.get(cause, 0) + 1
        return cause

    def why(self) -> str:
        """Причини одним рядком для людини — від найчастішої. Порожньо, якщо збоїв не було."""
        rows = sorted(self.causes.items(), key=lambda kv: -kv[1])
        return "; ".join(f"{CAUSE_TEXT.get(c, c)} — {n}" for c, n in rows)


#: Причини, які джерело справді може відрізнити за відповіддю.
NOT_FOUND = "not_found"
DENIED = "denied"
HUMAN_CHECK = "human_check"
RATE_LIMITED = "rate_limited"
HOST_DOWN = "host_down"
REDIRECT_LOOP = "redirect_loop"
NOT_IMAGE = "not_image"
DAMAGED = "damaged"
LOCAL = "local"
OTHER = "other"

CAUSE_TEXT = {
    NOT_FOUND: "джерело таких кадрів не має (404): адреса застаріла або кадр прибрано",
    DENIED: "джерело відмовило в доступі (401/403): без входу чи з цієї мережі не віддає",
    HUMAN_CHECK: "сайт пускає лише людину в браузері (перевірка Cloudflare): повтор не "
                 "допоможе — збережіть кадри з браузера й додайте теку",
    RATE_LIMITED: "джерело відсікає за темпом (429): зачекати й повторити",
    HOST_DOWN: "хост не відповідає (обрив, тайм-аут, 5xx): лежить або відсік за адресою",
    REDIRECT_LOOP: "джерело переадресовує запит по колу (301 сам на себе): зламане "
                   "налаштування сервера, не відсічка й не мережа — повтор не допоможе, "
                   "доки його не виправлять",
    NOT_IMAGE: "джерело віддало замість кадру не зображення (сторінку помилки чи "
               "перевірки): кадр не записано, повтор докачає його",
    DAMAGED: "джерело віддало пошкоджений кадр (зображення не декодується цілком): "
             "кадр не записано — повтор пізніше, а якщо не мине, то копія з іншого "
             "джерела",
    LOCAL: "не записалось на диск",
    OTHER: "інша відмова джерела",
}


def cause_of(exc: BaseException) -> str:
    """Причина збою завантаження за тим, що відповіло джерело."""
    if getattr(exc, "redirect_loop", False):
        return REDIRECT_LOOP
    if isinstance(exc, NotAnImage):
        return NOT_IMAGE
    if isinstance(exc, DamagedImage):
        return DAMAGED
    status = getattr(exc, "status", None)
    if isinstance(exc, OSError) and status is None and not hasattr(exc, "body"):
        return LOCAL
    from nyshporka.sources.http import human_check

    if human_check(exc):
        return HUMAN_CHECK
    if status is None or int(status) >= 500:
        return HOST_DOWN
    if int(status) == 404:
        return NOT_FOUND
    if int(status) in (401, 403):
        return DENIED
    if int(status) == 429:
        return RATE_LIMITED
    return OTHER


class NotAnImage(Exception):
    """Тіло відповіді з кодом 200, яке не є кадром (`check_frame`)."""


class DamagedImage(Exception):
    """Тіло — зображення, але не декодується цілком: файл на сервері битий.

    🔴 Окремо від `NotAnImage`: там сервер віддав не той вміст (сторінку
    помилки), і повтор зазвичай допомагає; тут той самий битий файл прийде
    й завтра. `frame_problem` такого не бачить — він читає лише початок тіла,
    а заголовок битого JPEG бездоганний.
    """


#: Сигнатури форматів, якими справді приходять кадри: JPEG, PNG, TIFF (обидва
#: порядки байтів), JPEG 2000 (контейнер і голий потік), GIF, BMP.
_IMAGE_MAGIC = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"II*\x00", b"MM\x00*",
                b"\x00\x00\x00\x0cjP  ", b"\xffO\xffQ", b"GIF87a", b"GIF89a", b"BM")


def frame_problem(head: bytes) -> str:
    """Чому ці байти (початок тіла чи файла) — не кадр; порожньо, якщо кадр.

    🔴 Відкидається лише те, що напевно НЕ зображення: порожнеча, розмітка чи
    JSON, чистий текст. Невідомий ДВІЙКОВИЙ формат пропускається — справжній
    кадр у рідкісному форматі дорожчий за рідкісне сміття, яке однаково
    спіткнеться на рушії.
    """
    if not head:
        return "порожня відповідь замість кадру"
    if head.startswith(_IMAGE_MAGIC) or (head[:4] == b"RIFF" and head[8:12] == b"WEBP"):
        return ""
    body = head[:512].lstrip(b"\xef\xbb\xbf \t\r\n")
    if body[:1] in (b"<", b"{", b"["):
        return "сервер віддав сторінку (HTML чи JSON), а не зображення"
    sample = head[:512]
    for cut in range(4):                      # обрізаний посеред літери UTF-8
        try:
            text = sample[:len(sample) - cut].decode("utf-8")
        except UnicodeDecodeError:
            continue
        if text and all(ch.isprintable() or ch in "\t\r\n" for ch in text):
            return "сервер віддав текст, а не зображення"
        break
    return ""


def check_frame(blob: bytes) -> None:
    """`NotAnImage`, якщо тіло з кодом 200 — не кадр.

    🔴 Кадр без цієї перевірки лягав на диск будь-яким тілом: сторінка
    перевірки чи помилки CDN ставала `00123.jpg`, рахувалась у «взято N із N»,
    а перевірка «вже є» (розмір > 0) більше ніколи її не перекачувала.
    """
    problem = frame_problem(blob[:512])
    if problem:
        raise NotAnImage(problem)


def frame_on_disk_ok(path: Path) -> bool:
    """Кадр уже лежить і він справді кадр — тоді його не качаємо вдруге."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(512)
    except OSError:
        return False
    return not frame_problem(head)


@dataclass(frozen=True)
class Completeness:
    """Вердикт завантаження: обіцяне проти взятого.

    `state`: `complete` — сходиться; `unknown` — джерело не назвало числа, тож
    повноту не доведено, але й не спростовано; `partial` — взято не стільки,
    скільки обіцяно; `empty` — не взято нічого. `ok` — чи тека годиться як
    результат: збої джерела її теж не пускають, навіть коли число зійшлося.
    """

    want: int | None
    got: int
    state: Literal["complete", "unknown", "partial", "empty"]
    errors: int = 0

    @property
    def ok(self) -> bool:
        return self.state in ("complete", "unknown") and not self.errors

    def message(self, res: FetchResult) -> str:
        if self.state == "empty":
            return "джерело не віддало жодного кадру — тека порожня"
        if self.state == "partial":
            return (f"маніфест обіцяв {self.want}, узято {self.got} "
                    f"({res.frames} завантажено, {res.skipped} уже були на диску) — "
                    f"тека неповна")
        if self.state == "unknown":
            return ("джерело не назвало числа кадрів, тож повноту не звірено — "
                    "звірте з описом справи вручну")
        return ""


def completeness(res: FetchResult, want: int | None) -> Completeness:
    """Один приймач повноти для термінала (`nysh get`) і черги демона.

    `want` — знаменник: діапазон кадрів, якщо його просили, інакше
    `Manifest.frames`. Узято — завантажене плюс те, що вже лежало.

    🔴 Спільна функція, а не два переписи (аудит 29.09.2026): термінал звіряв
    зі знаменником, а демон ставив DONE усьому, крім «самі збої й жодного
    кадру», — тож нуль кадрів без збою чи 10 кадрів із 300 показувались
    завершеною роботою.
    """
    got = res.frames + res.skipped
    state: Literal["complete", "unknown", "partial", "empty"]
    if got == 0:
        state = "empty"
    elif want is None:
        state = "unknown"
    elif got != want:
        state = "partial"
    else:
        state = "complete"
    return Completeness(want=want, got=got, state=state, errors=len(res.errors))


def parse_frames(spec: str) -> tuple[int, int] | None:
    """`--frames «12-80»` (або одне число) → `(12, 80)`; порожньо — `None`.

    🔴 Один розбір на термінал і чергу демона. Доти кожен розбирав сам, і обидва
    мовчки приймали нісенітницю: `«5-»` ставало `(5, 5)` (людина просила
    «з п'ятого до кінця», а отримувала один кадр), а `«80-12»` — діапазоном, у
    якому немає жодного кадру, тобто вироком «справа порожня».
    """
    spec = (spec or "").strip()
    if not spec:
        return None
    lo, sep, hi = spec.partition("-")
    try:
        a = int(lo)
        b = int(hi) if sep else a
    except ValueError:
        raise ValueError(f"діапазон кадрів «{spec}» очікується як «12-80» "
                         f"або одне число") from None
    if a < 1:
        raise ValueError(f"діапазон кадрів «{spec}»: кадри рахуються від 1")
    if b < a:
        raise ValueError(f"діапазон кадрів «{spec}»: кінець менший за початок — "
                         f"мабуть, «{b}-{a}»")
    return a, b


def frames_wanted(rng: tuple[int, int] | None, total: int | None) -> int | None:
    """Знаменник повноти для `rng` у справі з `total` кадрів.

    🔴 Діапазон ОБРІЗАЄТЬСЯ до справи. Джерела беруть зріз (`files[a-1:b]`), тож
    `--frames 900-1200` на плівці з 991 кадру дає 92 кадри — усе, що є. Без
    обрізання знаменником ставало 301, і повне взяття записувалось у паспорт
    теки як `partial` з кодом виходу 1.

    Початок поза справою — `ValueError`: такого діапазону немає взагалі, і
    відповідь мусить прийти до мережі, а не вироком «порожньо» після неї.
    """
    if rng is None:
        return total
    a, b = rng
    if total is None:
        return b - a + 1
    if a > total:
        raise ValueError(f"діапазон кадрів {a}-{b} поза справою: у ній {total} "
                         f"кадрів")
    return min(b, total) - a + 1


class SourceError(RuntimeError):
    """Джерело не змогло виконати запит — із поясненням для людини."""


# ── завершеність обходу ──────────────────────────────────────────────────────
#
# 🔴 Каталог, зібраний обходом, виглядав повним, навіть коли обхід спинили чи
# він обірвався: файл є, справи в ньому є — «власний обхід, N справ». Пошук по
# ньому мовчав про пропущені фонди, а нуль читався як «справи немає». Тому
# обхід пише позначку поруч із каталогом: на старті «не завершено», після
# останнього кроку — «завершено». Зупинка, Ctrl-C чи збій лишають першу.
#
# ⚠ Каталог без позначки (зібраний до неї) — «невідомо», а не «неповний»:
# назвати неповним те, про що не знаємо, означало б зіпсувати знаменник у
# протилежний бік.

def crawl_marker(catalog: Path) -> Path:
    """Файл позначки поруч із каталогом обходу."""
    return Path(catalog).with_name("crawl.json")


def mark_crawl(catalog: Path, *, complete: bool) -> None:
    """Записати, завершено обхід чи ні — атомарно."""
    import datetime as _dt
    import json

    from nyshporka.utils.atomic import atomic_write_bytes

    payload = {"complete": complete,
               "at": _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds")}
    atomic_write_bytes(crawl_marker(catalog), json.dumps(payload).encode("utf-8"))


def crawl_complete(catalog: Path) -> bool | None:
    """Чи дійшов обхід до кінця: `True`, `False` або `None` — невідомо."""
    import json

    try:
        got = json.loads(crawl_marker(catalog).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    v = got.get("complete") if isinstance(got, dict) else None
    return v if isinstance(v, bool) else None


@runtime_checkable
class Source(Protocol):
    """Контракт джерела. Реалізація оголошує, що вміє, через `caps`.

    Незаявлена можливість не викликається; реалізовувати заглушки, які кидають
    «не підтримується», не треба — застосунок питає `caps` і не пропонує
    користувачу того, чого джерело не вміє.
    """

    id: str
    label: str
    caps: frozenset[str]

    def search(self, q: str, *, limit: int = 30) -> list[Hit]: ...

    def browse(self, ref: str | None = None) -> list[Node]: ...

    def manifest(self, ref: str) -> Manifest: ...

    def fetch(self, ref: str, dest: Path, *, frames: tuple[int, int] | None = None,
              on_progress: ProgressFn | None = None) -> FetchResult: ...


@runtime_checkable
class CaseFinder(Protocol):
    """Джерело, яке вміє `address` — знайти справу за самою лише шифрою.

    🔴 Окремо від `Source`, і це та сама домовленість, що вище: можливість
    оголошується через `caps`. Доти `find_case` стояв у спільному контракті й
    вимагав методу від УСІХ, хоч уміє його одне джерело з п'яти — тобто змушував
    писати рівно ті заглушки, яких контракт просить не писати. Мовчки це не
    минулось: чотири джерела перестали проходити перевірку типів.
    """

    def find_case(self, fond: str, opys: str, spr: str, *,
                  repo: str = "") -> list[Hit]: ...


def supports(src: object, cap: Capability) -> bool:
    return cap in getattr(src, "caps", frozenset())


def need(src: object, cap: Capability) -> None:
    """Відмова, а не `AttributeError`, коли джерело цієї здатності не має.

    🔴 `nysh browse skanoteka` падав трасуванням `no attribute 'browse'`:
    здатності оголошені в `caps`, але виклик ішов напряму в метод. Тут людина
    дістає те, що джерело ВМІЄ, і куди йти по решту.
    """
    if cap in getattr(src, "caps", frozenset()):
        return
    have = ", ".join(sorted(getattr(src, "caps", ()))) or "нічого"
    raise SourceError(f"джерело «{getattr(src, 'id', '?')}» не вміє {cap} (уміє: {have})")


#: На чому джерело шукає збіг.
#:
#:     title        заголовок справи чи назва альбому
#:     annotation   опис події, анотація справи чи твору
#:     fond_title   назва фонду
#:     fulltext     текст самого документа (OCR, текстовий шар)
#:     sheet_place  місце в поаркушевому покажчику плівки
#:     settlement   село, до якого каталог прив'язав книгу
#:     person_name  прізвище й ім'я особи в іменній базі
MatchOn = Literal["title", "annotation", "fond_title", "fulltext", "sheet_place",
                  "settlement", "person_name"]

#: Як звіряється слово.
#:
#:     substring   підрядок після регістру й апострофів — відмінків не знає
#:     normalized  підрядок після зведення написань (рос./укр., ё/е)
#:     exact_word  лише точне слово: інша форма, зірка чи OR — не збіг
#:     server      правило збігу тримає чужий сервер, і ми його не бачимо
MatchHow = Literal["substring", "normalized", "exact_word", "server"]


def _opt_list(v: tuple[str, ...] | None) -> list[str] | None:
    return list(v) if v is not None else None


@dataclass(frozen=True)
class SourceScope:
    """ДЕ і КОЛИ джерело взагалі може щось знати.

    🔴 `None` і `()` — різні відповіді, як у `Manifest.frames`: `None` — «джерело
    не задекларувало», `()` — «явно порожньо» (Чтиво не архівне, архівів у нього
    немає). Злиті в одне, «не сказали» читалось би як «накриває все» — і нуль
    джерела поза його регіоном виглядав би звичайним нулем.
    """

    #: Коди архівів нашого паку (`DAHMO`, `CDIAK`).
    archives: tuple[str, ...] | None = None
    #: Країни кодами паку (`UA`, `MD`).
    countries: tuple[str, ...] | None = None
    #: Роки документів (від, до); край `None` — відкритий.
    years: tuple[int | None, int | None] | None = None
    #: Жанри документів словами довідника «Куди копати».
    genres: tuple[str, ...] | None = None
    #: Межа словами — там, де числом не виходить.
    note: str = ""

    def as_dict(self) -> dict[str, object]:
        return {"archives": _opt_list(self.archives),
                "countries": _opt_list(self.countries),
                "years": list(self.years) if self.years is not None else None,
                "genres": _opt_list(self.genres), "note": self.note}


@dataclass(frozen=True)
class SourceAbout:
    """Самоопис джерела: про що воно, де його межі, що доводить його нуль.

    🔴 Навіщо в коді, а не лише в картці довідника. Агент складав маршрут із
    таблиці класів у тексті, а перелік джерел жив у реєстрі, і два списки
    розійшлись мовчки: фотоархів Волока був підключений, але без картки, тож
    правило «канал без картки в маршрут не ставиться» викинуло його з плану про
    Донеччину (симуляція 15.09.2026). Опис, що їде разом із джерелом у
    `sources.list`, від реєстру не відстане, а з карткою його звіряє тест
    `tests/test_source_cards.py`.
    """

    #: Питання, на яке відповідає, — як його ставить людина.
    answers: str
    gives: str
    not_gives: str
    #: Рядок таблиці «Класи каналів» у `where-to-dig.md` — дослівно.
    where_class: str
    scope: SourceScope
    #: Де шукає збіг. `()` — не шукає зовсім.
    match_on: tuple[MatchOn, ...]
    match_how: MatchHow | None
    #: Що доводить нуль цього джерела — одним реченням, для звіту.
    zero_means: str
    pitfalls: tuple[str, ...] = ()
    #: Ключ картки в `where-to-dig-channels.md`, коли `id` інстансний
    #: (`archium-cdiak` описаний карткою `archium`). Порожньо — сам `id`.
    card: str = ""

    def as_dict(self) -> dict[str, object]:
        return {"answers": self.answers, "gives": self.gives,
                "not_gives": self.not_gives, "where_class": self.where_class,
                "scope": self.scope.as_dict(), "match_on": list(self.match_on),
                "match_how": self.match_how, "zero_means": self.zero_means,
                "pitfalls": list(self.pitfalls), "card": self.card}


def about_of(src: object) -> SourceAbout | None:
    """Самоопис джерела або `None`, якщо його не задекларовано.

    🔴 Не поле `Source`. Протокол не має дефолтів, тож нове поле стало б
    обов'язковим для кожного стороннього плагіна, який про нього не знає. Тому
    той самий прийом, що з `catalog_source` і `search_ceiling`: `getattr`, а
    відсутність видима (`sources.list` → `undeclared`), а не мовчазна.
    """
    try:
        got = getattr(src, "about", None)
    except Exception:
        # 🔴 Властивість `about` (ARCHIUM, «Бабин Яр») читає пак архівів, а
        # `getattr` із дефолтом ловить лише `AttributeError`. Збій паку не має
        # валити пошук по ВСІХ джерелах: джерело стає «без опису» — видимо, в
        # `undeclared`, а не мовчки.
        return None
    return got if isinstance(got, SourceAbout) else None
