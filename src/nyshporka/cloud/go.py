"""🛫 Захід однією командою: від справи до тексту на диску й погашеної машини.

Решта пакета `cloud` — дрібні повторювані кроки, і кожен із них лишає рішення
людині. Тут ті самі кроки зібрані в один захід для випадку, де людини поруч
немає: справа читається на орендованій машині, а дослідник дав лише ключ
провайдера й має баланс.

    справа → кадри цілі? → завеликі — стиснути → план → кошторис вилкою →
    рішення → оренда → середовище рушіїв → заливка → прогін під наглядом двох
    стель → забір → звірка по диску → догін хвоста → гасіння → облік

Автономність тут купується трьома запобіжниками, і всі три — про гроші:

* **стеля автозапуску.** Без людини захід стартує, лише коли ВЕРХ вилки
  кошторису не перевищує стелі простору (типово два долари). Понад неї —
  відмова з кодом 10, доки людина не скаже `--confirm`;
* **дві стелі в роботі** — годинник і гроші. На будь-якій із них роботу
  зупинено, прочитане забрано й звірено, машину погашено. Вердикт
  (`deadline` / `budget_stop`) окремий від збою: текст на диску справжній, і
  повторний захід дочитає решту, а не почне заново;
* **`release` у `finally`.** Машина гаситься на кожному шляху виходу — успіх,
  відмова, виняток, Ctrl+C. Єдине, що стоїть перед гасінням, — спроба забрати
  те, що на ній лежить.

🔴 Порядок `fetch → verify → release` тут той самий, що й у ручних команд, і
перевіряється тим самим кодом (`run.release` відмовляє без вироку). Автономний
захід не обходить це правило, а виконує його сам.

🔴 Обрив термінала — штатна подія. Робота живе на машині відчеплено, стан
заходу — на диску, тож повторний `nysh cloud go` тієї самої справи ПІДХОПЛЮЄ
живий захід разом із його стелями, а не орендує другу машину.
"""
from __future__ import annotations

import contextlib
import json
import statistics
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from nyshporka.cloud import convoy as CV
from nyshporka.cloud import frames as F
from nyshporka.cloud import money as M
from nyshporka.cloud import run as RUN
from nyshporka.cloud import state as ST
from nyshporka.cloud import verify as V
from nyshporka.cloud.base import (
    BoxGone,
    BoxNotReady,
    ChannelDropped,
    CloudError,
    bills,
)

#: Код виходу на кожен вердикт. Частина публічного інтерфейсу: на нього
#: дивиться агент, який пустив захід і пішов.
EXIT_CODES: dict[str, int] = {
    # `detached` — робота ПОЧАЛАСЬ і йде без нас: наглядач орендує машину,
    # читає, забирає й гасить оренду сам. Нуль тут означає «захід пущено», а
    # не «текст на диску»; про готовність питають `nysh cloud state`.
    "ok": 0, "dry_run": 0, "detached": 0, "refused": 2, "failed": 3, "incomplete": 4,
    "budget_stop": 5, "market_empty": 6, "deadline": 7, "no_credit": 8,
    # 🔴 Окремий код, а не «той самий, що у вердикту»: робота могла вдатись, а
    # машина — лишитись живою. Нуль тут означав би «все гаразд» при лічильнику,
    # який іде.
    "release_failed": 9,
    # Машину лишено живою навмисно: на ній прочитане, яке не вдалось забрати.
    "unfetched": 9,
    "needs_confirm": 10,
    # Партія на кілька машин пустила НЕ всі черги: пущені йдуть і підзвітні
    # (`nysh cloud state --batch`), решта — у `queues[].why`.
    "partial_start": 11,
    # 🔴 Не `market_empty`: провайдер відмовив у ПОШУКУ до скидання денної
    # квоти рядків (06.10.2026), ринок ніхто не дивився. Лікується часом.
    "search_quota": 12,
    # Машини є й гроші є, але кадри їхали б з дому на машину понад чверть
    # оренди — платили б за перевезення, а не за читання. Рішення за людиною.
    "slow_uplink": 13,
    "cancelled": 130}

#: Скільки опитувань поспіль машина може мовчати, перш ніж це збій. Свіжий бокс
#: і тихий канал мовчать хвилинами, і гасити на першому ж — рівно той рефлекс,
#: яким уже брали чотири оренди по хвилині поспіль.
POLL_FAILURES_MAX = 10

#: Скільки чекати, поки облік іншого заходу відпустить замок. Перша збірка
#: індексу тексту триває десятки хвилин, звичайна догонка — секунди.
BOOKKEEPING_WAIT_SEC = 1800.0

EventFn = Callable[..., None]


def _now() -> float:
    """Годинник нагляду. Окремою функцією — щоб стелі перевірялись тестом."""
    return time.time()


def _sleep(sec: float) -> None:
    time.sleep(sec)


class GoRefused(CloudError):
    """Причина не починати. Текст — для людини, дослівно."""

    def __init__(self, message: str, *, verdict: str = "refused") -> None:
        super().__init__(message)
        self.verdict = verdict


def joined_remote(frames_dir: Path) -> bool:
    """Маніфест бакета справи, зібраної з плівок: імена кадрів — не ті, що в архівах."""
    from nyshporka.cloud.verify import REMOTE_FRAMES

    try:
        data = json.loads((Path(frames_dir) / REMOTE_FRAMES).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and bool(data.get("joined"))


class Busy(GoRefused):
    """Справу вже веде інший захід.

    Одна справа — відмова (код 2): друга машина під ту саму роботу коштує
    стільки ж, скільки перша. У черзі зайнята справа ВИПАДАЄ, а решта їде:
    її машина вже оплачується, і нова її не бере. Доти одна зайнята справа
    валила всю чергу, і що довша черга, то вірогідніше вона не їхала
    взагалі — тобто довгу чергу, найдешевшу форму заходу, карали найбільше.
    Якщо зайняті ВСІ справи, відмова лишається.
    """


@dataclass
class GoResult:
    """Чим скінчився захід — для людини й для машини одним об'єктом."""

    verdict: str = "failed"
    why: str = ""
    run_id: str = ""
    case_key: str = ""
    case_dir: str = ""
    out_dir: str = ""
    backend: str = ""
    pages_done: int = 0
    pages_total: int = 0
    missing: int = 0
    quarantined: int = 0
    #: Скільки пішло на оренду. `None` — бекенд не назвав ціни машини.
    spent_usd: float | None = None
    rent_hours: float = 0.0
    fork_low: float | None = None
    fork_high: float | None = None
    budget_usd: float | None = None
    max_hours: float | None = None
    estimate: dict[str, Any] = field(default_factory=dict)
    decision: str = ""
    #: Рід рішення про запуск: `ok` — можна без людини, `needs_confirm` — понад
    #: стелю автозапуску, `no_credit` — бракує балансу. Порожньо — до рішення
    #: не дійшли. Консоль за ним вирішує, чи питати дозволу перед орендою.
    launch: str = ""
    #: `None` — машини не брали; `False` — брали й НЕ погасили.
    released: bool | None = None
    #: Чи дійшов цей виклик до оренди (або підхопив уже орендовану машину).
    rented: bool = False
    adopted: bool = False
    dry_run: bool = False
    notes: list[str] = field(default_factory=list)
    #: Справи заходу. Одна справа — рівно одна позиція, і верхні поля дублюють
    #: її значення; кілька — верхні `run_id`/`case_dir`/`out_dir` порожні, бо
    #: «перша справа» на їхньому місці читалась би як відповідь про весь захід.
    cases: list[CaseResult] = field(default_factory=list)
    #: Справи, названі людиною, що НЕ поїхали: `{"case": …, "why": …}`.
    #: 🔴 Окремо від `cases[]`, але завжди поруч: 23.09.2026 захід отримав 12
    #: справ і спланував 8, а читач `cases[]` бачив вісім і не знав, що чотири
    #: випали (реєстр ніс старі лічильники кадрів перерізаних книг).
    dropped: list[dict[str, str]] = field(default_factory=list)
    #: Партія на кілька машин (`--boxes`): її id і черги — по наглядачу на
    #: машину. Порожньо — захід на одну машину.
    batch_id: str = ""
    queues: list[dict[str, Any]] = field(default_factory=list)

    @property
    def exit_code(self) -> int:
        if self.released is False:
            return EXIT_CODES["release_failed"]
        return EXIT_CODES.get(self.verdict, EXIT_CODES["failed"])

    def as_dict(self) -> dict[str, Any]:
        return {"verdict": self.verdict, "exit_code": self.exit_code,
                "why": self.why, "run_id": self.run_id,
                "case_key": self.case_key, "case_dir": self.case_dir,
                "out_dir": self.out_dir, "backend": self.backend,
                "pages_done": self.pages_done, "pages_total": self.pages_total,
                "missing": self.missing, "quarantined": self.quarantined,
                "spent_usd": self.spent_usd,
                "rent_hours": round(self.rent_hours, 3),
                "fork_usd": [self.fork_low, self.fork_high],
                "budget_usd": self.budget_usd, "max_hours": self.max_hours,
                "estimate": dict(self.estimate), "decision": self.decision,
                "launch": self.launch, "rented": self.rented, "released": self.released,
                "adopted": self.adopted,
                "dry_run": self.dry_run, "notes": list(self.notes),
                "cases": [c.as_dict() for c in self.cases],
                "run_ids": [c.run_id for c in self.cases if c.run_id],
                "dropped": [dict(d) for d in self.dropped],
                "batch_id": self.batch_id,
                "queues": [dict(q) for q in self.queues]}


@dataclass
class CaseResult:
    """Що сталося з ОДНІЄЮ справою заходу.

    🔴 Існує навіть тоді, коли справа одна: інакше читач мусив би розбирати два
    різні формати відповіді залежно від того, скільки справ він назвав.
    """

    run_id: str = ""
    case_key: str = ""
    case_dir: str = ""
    out_dir: str = ""
    verdict: str = ""
    why: str = ""
    pages_done: int = 0
    pages_total: int = 0
    missing: int = 0
    quarantined: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {"run_id": self.run_id, "case_key": self.case_key,
                "case_dir": self.case_dir, "out_dir": self.out_dir,
                "verdict": self.verdict, "why": self.why,
                "pages_done": self.pages_done, "pages_total": self.pages_total,
                "missing": self.missing, "quarantined": self.quarantined}


def _fill_cases(res: GoResult, convoy: CV.Convoy) -> None:
    """Перенести склад заходу в результат.

    🔴 Одна справа лишає верхні поля рівно такими, як були до появи партій:
    на них спирається і скіл, і пам'ять агентів, і `nysh cloud state <run_id>`.
    Кілька — верхні поля порожніють, а правда живе в `cases[]`. Мовчазне
    «беремо першу» привело б читача дивитись в одну теку й вирішити, що решта
    загубилась.
    """
    res.cases = [CaseResult(run_id=leg.plan.run_id, case_key=leg.plan.case_key,
                            case_dir=str(leg.source), out_dir=str(leg.plan.out_dir),
                            pages_total=leg.plan.frames)
                 for leg in convoy.legs]
    # 🔴 Сторінок — СКІЛЬКИ ПРОЧИТАЄ МАШИНА, а не скільки лишилось за нашим
    # обліком. На наглядацькому шляху прочитане локально на машину не їде
    # (захід відновлюється зі СВОЇХ точок), тож «лишилось 50» на справі в 3000
    # аркушів було б обіцянкою, за якою прийде рахунок на всі три тисячі.
    res.pages_total = sum(c.pages_total for c in res.cases)
    if len(convoy.legs) == 1:
        one = convoy.one
        res.run_id, res.out_dir = one.plan.run_id, str(one.plan.out_dir)
        res.case_dir, res.case_key = str(one.source), one.plan.case_key
    else:
        res.run_id = res.out_dir = res.case_dir = res.case_key = ""


def _case_of(res: GoResult, run_id: str) -> CaseResult | None:
    return next((c for c in res.cases if c.run_id == run_id), None)


def _sync_case(res: GoResult) -> None:
    """Звести підсумок заходу на одну справу в її запис у `cases[]`.

    🔴 `cases[]` мусить існувати ЗАВЖДИ й бути правдою: скіл учить агента
    читати саме його. Доти запис заповнювався один раз, до роботи, — і після
    завершеного заходу казав «0 сторінок, вердикту немає», поки верхні поля
    казали `ok`. Знайдено рев'ю 21.09.2026.
    """
    if len(res.cases) != 1:
        return
    one = res.cases[0]
    one.verdict, one.why = res.verdict, res.why
    one.pages_done, one.missing = res.pages_done, res.missing
    one.quarantined = res.quarantined
    if res.run_id:
        one.run_id = res.run_id
    if res.out_dir:
        one.out_dir = res.out_dir

# ── справа ───────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class CaseRef:
    """Що саме читаємо: тека кадрів, шифра (якщо відома) і скільки кадрів чекати."""

    frames_dir: Path
    key: str = ""
    #: Скільки кадрів знає бібліотека. `0` — не знає.
    frames_expected: int = 0


def case_name(frames_dir: Path, case_key: str = "") -> str:
    """Ім'я прогону справи (тека результату). Кадри в `pages/` — батьківська тека.

    🔴 Не просто ім'я теки: `CDIAK/2/145` і `CDIAK/224/145` обидві лежать у
    `spr-145`, і друга писала б поверх першої. Правило — `htr.runname.run_name`.
    """
    from nyshporka.htr.runname import run_name

    return run_name(frames_dir, case_key)


def _shrink_dir(frames_dir: Path, case_key: str = "") -> Path:
    """Куди стискати кадри справи — за ТИМ САМИМ іменем, що й результат."""
    return F.shrink_dir_for(frames_dir, name=case_name(frames_dir, case_key))


def _index() -> Any:
    """Індекс бібліотеки або `None`.

    🔴 Порожня чи ще не зібрана бібліотека — звичайний стан, а не відмова:
    людина, яка щойно поставила застосунок і показала теку зі сканами,
    бібліотеки не має, і вимагати її заради читання означало б замкнути двері,
    до яких вона прийшла. Без індексу не працює лише вхід за шифрою.
    """
    try:
        from nyshporka.cases.resolve import LibraryIndex

        return LibraryIndex()
    except Exception:
        return None


def _kadry_z_pdf(d: Path, on_line: Any = None, *, dry: bool = False) -> None:
    """Справа-PDF: розгорнути в кадри тут, а не аж у плані.

    План (`plan.py`) розгортає PDF і сам, але до нього справа не доходила:
    тека, де лежить лише PDF, для воріт нижче — «кадрів на диску немає», і
    захід відмовляв, не дійшовши до плану. Розгортання те саме, тож нумерація
    кадрів збігається з тією, яку доводить переглядач.
    """
    from nyshporka.cloud.verify import frames_in
    from nyshporka.htr import pdfpage

    if not pdfpage.case_pdfs(d):
        return
    if frames_in(d):
        # Кадри є — лише бокові з версії до 0.27 і прочитане з них.
        from nyshporka.htr import bokovi

        rep = bokovi.rozvernuty(d, on_line=None if dry else on_line, plan=dry)
        if dry and on_line is not None and rep.message():
            on_line(f"⚠ {rep.message()}")
        return
    pdfpage.vytiahnuty_kadry(d, on_line=on_line)


def _passport_key(frames_dir: Path) -> str:
    """Ключ із паспорта теки (`_source.json`: шифра, далі `case_key`) або ""."""
    from nyshporka.cases.resolve import normalize_key

    bases = (frames_dir, frames_dir.parent) if frames_dir.name == "pages" else (frames_dir,)
    for base in bases:
        p = base / "_source.json"
        if not p.is_file():
            continue
        try:
            src = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ""
        if not isinstance(src, dict):
            return ""
        for raw in (src.get("shifra"), src.get("case_key")):
            if raw:
                made, _why = normalize_key(str(raw))
                if made:
                    return str(made)
        return ""
    return ""


def resolve_case(arg: str, on_line: Any = None, *, dry: bool = False) -> CaseRef:
    """Тека кадрів або шифра → `CaseRef`. `on_line` — рядки розгортання PDF.

    `dry` (`--dry-run`): бокові кадри PDF лише назвати, не розгортати.
    """
    from nyshporka.cloud.verify import frames_in, remote_frames

    given = Path(arg).expanduser()
    if given.is_dir():
        d = given.resolve()
        if not frames_in(d) and (d / "pages").is_dir():
            d = d / "pages"
        _kadry_z_pdf(d, on_line, dry=dry)
        key, expected = "", 0
        index = _index()
        if index is not None:
            from nyshporka.cases.resolve import _from_path, known_path

            # Батьківська тека — лише для розкладки `<справа>/pages`. Питати її
            # завжди означало б приписати прогін сусідній справі, щойно тека
            # кадрів лежить усередині чужої: текст під чужою шифрою гірший за
            # текст без шифри.
            by_library = False
            for cand in ((d, d.parent) if d.name == "pages" else (d,)):
                try:
                    by_library = bool(known_path(str(cand), index))
                    key = _from_path(str(cand), index) or ""
                except Exception:
                    key = ""
                if key:
                    break
            # 🔴 Ключ, угаданий з імені теки, може прийти з ЧУЖОГО архіву: коли
            # справи паспорта бібліотека ще не знає (паспорт щойно записано),
            # `_pick` бере кандидата будь-якого архіву з тим самим фондом і
            # номером. ЦДІАК 2-1-31 і 2-1-33 (19.11.2026) так поїхали в хмару
            # під ключами ANRM/2/2/31 і /33, і текст ліг під молдовську справу.
            # Паспорт теки називає архів сам — йому й вирішувати.
            # Те саме з описом того ж архіву: 25.12.2026 тека `op77-spr-116` з
            # паспортом «ДАЖО 1-77-116», якої бібліотека ще не бачила, дістала
            # ключ DAZHO/1/76/116. Тож угаданий ключ мусить збігтися з паспортом
            # цілим; теці, яку бібліотека знає саме за шляхом, досить архіву.
            pas = _passport_key(d)
            if key and pas:
                canon = index.canonical(pas) or ""
                foreign = key.split("/")[0] != pas.split("/")[0]
                if foreign or (not by_library and key != canon):
                    key = canon
            expected = int((index.by_key.get(key) or {}).get("frames") or 0)
        return CaseRef(frames_dir=d, key=key, frames_expected=expected)

    index = _index()
    found = str((index.canonical(arg) if index is not None else "") or "")
    if not found and index is not None:
        # Людська шифра («ДАДнО R-1234-15-20», «ДАХмО ф.315 оп.1 спр.8433») —
        # тим самим розбором, що й `nysh cases list`: `canonical` знає лише
        # ключ, і справа, яку реєстр бачить, тут лишалась «невідомою».
        from nyshporka.cases.resolve import normalize_key

        made, _why = normalize_key(arg)
        found = str((index.canonical(made) if made else "") or "")
    if not found:
        raise GoRefused(
            f"«{arg}»: ні теки з таким шляхом, ні справи з такою шифрою в "
            f"бібліотеці. Покажіть теку з кадрами або зберіть бібліотеку: "
            f"`nysh cases build`.")
    from nyshporka.cases.register import case_path

    key = found
    entry = index.by_key[key]
    best: tuple[int, Path] | None = None
    for raw in (entry.get("path"), entry.get("raw_path"),
                *(entry.get("extra_paths") or [])):
        if not raw:
            continue
        base = case_path(str(raw))
        for d in (base, base / "pages"):
            if d.is_dir():
                _kadry_z_pdf(d, on_line, dry=dry)
                # кадри в бакеті — тека з маніфестом `_r2_frames.json` теж справа
                n = len(frames_in(d)) or len(remote_frames(d))
                # Найбільша тека, а не перша: зменшені копії та уривки лежать
                # під тією самою шифрою, і читати треба повну.
                if n and (best is None or n > best[0]):
                    best = (n, d)
    if best is None:
        raise GoRefused(f"{key}: справу бібліотека знає, але теки з кадрами на "
                        f"диску немає")
    return CaseRef(frames_dir=best[1], key=key,
                   frames_expected=int(entry.get("frames") or 0))


def already_read(out_dir: Path, *, model: str, frames: int) -> str:
    """Чи справу вже прочитано ЦІЄЮ моделлю повністю — текст причини або "".

    🔴 Судить мета поруч із текстом, а не реєстр справ: реєстр — зріз, і
    прогін, який паралельна сесія дочитала хвилину тому, він ще не бачить.
    Орендувати машину під уже прочитану справу — найдурніший спосіб витратити
    гроші, і саме він уже траплявся.
    """
    meta = V.read_meta(out_dir)
    if not meta:
        return ""
    if Path(str(meta.get("model") or "")).name != Path(model).name:
        return ""
    pages = meta.get("pages")
    n = len(pages) if isinstance(pages, dict) else 0
    if frames and n >= frames:
        return (f"{out_dir.name}: уже прочитано {n} з {frames} сторінок моделлю "
                f"{Path(model).name} ({meta.get('started') or 'дата невідома'})")
    return ""


def _run_ids(plan: Any, frames_dir: Path, case_key: str = "",
             shrink: Path | None = None) -> set[str]:
    """Ідентифікатори, під якими міг лягти цей самий захід.

    Їх два, бо на машину їде або сама тека кадрів, або її стиснута копія, — а
    котра саме, стає відомо лише після звірки кадрів. `shrink` — тека копії,
    коли її ім'я не з бібліотеки (номер друкованого видання).
    """
    copy = shrink or _shrink_dir(frames_dir, case_key or plan.case_key)
    return {plan.run_id,
            ST.run_id_for(copy.resolve(), model=plan.model.name, script=plan.script,
                          backend=plan.backend)}


def _find_live(plan: Any, frames_dir: Path, shrink: Path | None = None
               ) -> tuple[ST.RunState | None, ST.RunState | None]:
    """(свій живий захід, чужий захід у ту саму теку виходу) — або `None`.

    🔴 Свій — лише за `run_id`, тобто за справою, моделлю, письмом і бекендом,
    а не «останній живий»: заходи різних справ ідуть одночасно з різних
    терміналів, і підхопити чужий означало б забрати його результат і
    погасити його машину. Ідентифікаторів-кандидатів два, бо на машину їде
    або сама тека кадрів, або її стиснута копія, — а котра, стане відомо лише
    після звірки кадрів.

    Чужий захід заважає тільки тоді, коли пише в ТУ САМУ теку виходу (та сама
    справа іншим письмом): два прогони в одну теку перетирають тексти один
    одного без жодної помилки.
    """
    ids = _run_ids(plan, frames_dir, shrink=shrink)
    own: ST.RunState | None = None
    for run_id in sorted(ids):
        st = ST.load(run_id)
        if st is not None and st.needs_release:
            own = st
            break
    out = str(plan.out_dir).replace("\\", "/").rstrip("/").lower()
    clash = None
    for s in ST.live():
        if (s.run_id in ids or not s.out_dir
                or str(s.out_dir).replace("\\", "/").rstrip("/").lower() != out):
            continue
        s = _settled(s)
        if s.phase in ("done", "failed") and not s.needs_release:
            continue
        clash = s
        break
    return own, clash


def _settled(st: ST.RunState) -> ST.RunState:
    """Запис від'єднаного заходу — з підсумком наглядача, якщо той уже доповів.

    🔴 Від'єднаний захід свій запис не оновлює: він лишається знімком хвилини
    відчеплення й каже «running» і про роботу, що скінчилась годину тому.
    Оновлював його лише `nysh cloud state`, тож новий захід тієї самої справи
    іншою моделлю відмовляв: «у теку вже пише інший захід» — хоча машину давно
    погашено (01.10.2026: 12 таких записів, повторне читання ДАВіО 474-103
    Писарем не стартувало). Тут питаємо наглядача так само, як `cloud state`.
    """
    if not st.supervisor or st.phase in ("done", "failed"):
        return st
    from nyshporka.cloud import supervised as SUP

    try:
        data = SUP.state_of(st)
    except SUP.SupervisorMissing:
        return st
    return SUP.absorb(st, data) if data and SUP.finished(data) else st


# ── захід ────────────────────────────────────────────────────────────────────
def go(case: str | Sequence[str], *, backend: str = "vast",
       budget: float | None = None,
       max_hours: float | None = None, max_price: float | None = None,
       max_rents: int = 0,
       confirm: bool = False, dry_run: bool = False, stage: bool = False,
       with_voices: list[str] | tuple[str, ...] = (), second_voice: bool = True,
       script: str = "", model: str = "", case_key: str = "", rerun: bool = False,
       allow_partial: bool = False, rotate_landscape: bool = False,
       thin: bool = False, transport: str = "auto",
       max_usd_per_1000: float = 0.0, params: Sequence[str] = (),
       pack_dir: str = "", upload_jobs: int = 0,
       boxes: int = 1, datacenter_only: bool = False, pace: str = "",
       min_pph: float = 0.0, machine: int = 0, accept_slow_delivery: bool = False,
       vydannia: str = "", title: str = "", city: str = "",
       seg_height: int = 0, book: int = 0, form_cells: bool | None = None,
       vertical: bool | None = None,
       auto_cells: bool | None = None,
       not_an_edition: bool = False, out_root: str = "",
       on_event: EventFn | None = None, tick_sec: float = 60.0) -> GoResult:
    """Прочитати справу (або кілька) на орендованій машині від початку до кінця.

    Кілька справ їдуть ОДНІЄЮ чергою на одну машину: холодний старт коштує
    ~5 хвилин оренди плюс час на ринку, і платити його за кожну справу окремо
    немає за що. Тонкий шлях (`thin`) веде лише одну.

    `boxes` > 1 — партія: справи діляться на стільки черг, по машині на чергу,
    з ОДНИМ рішенням про гроші на всю партію (`cloud.batch`).

    Не кидає: відмови, збої й Ctrl+C лягають у `GoResult.verdict`, бо викликач
    (командний рядок, агент) мусить дістати ОДИН підсумок на будь-якому шляху —
    зокрема відповідь на питання «чи погашено машину».
    """
    cases = (case,) if isinstance(case, str) else tuple(case)
    res = GoResult(backend=backend, dry_run=dry_run)
    if not seg_height:
        # `-p seg_height=…` — та сама ручка: без неї тут план вважав би
        # перечитування з іншою висотою «вже прочитаним» і віз би старий текст.
        for p in params:
            k, _, v = p.partition("=")
            if k.strip() == "seg_height" and v.strip().isdigit():
                seg_height = int(v.strip())
    if not cases:
        res.verdict, res.why = "refused", "не названо жодної справи"
        return res
    edition: dict[str, Any] | None = None
    if book and script != "print":
        res.verdict, res.why = "refused", ("`--book` — для друкованої книги, разом із "
                                           "`--print`")
        return res
    if not_an_edition and script != "print":
        res.verdict, res.why = "refused", "`--not-an-edition` — лише разом із `--print`"
        return res
    if out_root and not not_an_edition:
        res.verdict, res.why = "refused", ("`--out-root` — лише для друку поза виданнями "
                                           "(`--print --not-an-edition`)")
        return res
    if script == "print" and not_an_edition:
        try:
            cases, edition = _plain_cases(cases, vydannia=vydannia, book=book,
                                          case_key=case_key, out_root=out_root)
        except GoRefused as exc:
            res.verdict, res.why = exc.verdict, str(exc)
            return res
    elif script == "print":
        try:
            if case_key:
                raise GoRefused("ключ номера газети — ключ видання `VYD/<код>/<рік>`, "
                                "його дає `--vydannia`; приберіть `--case-key`")
            cases, edition = (_book_case(cases, vydannia=vydannia, title=title, city=city,
                                         year=book) if book else
                              _print_cases(cases, vydannia=vydannia, title=title,
                                           city=city, dry_run=dry_run))
        except GoRefused as exc:
            res.verdict, res.why = exc.verdict, str(exc)
            return res

    def say(kind: str, text: str, **data: Any) -> None:
        if on_event is not None:
            on_event(kind, text, **data)

    # Замок власника заходу: бере `_go`, щойно знає `run_id`; відпускаємо тут —
    # після останньої лінії оборони, бо й вона гасить машину.
    owner = contextlib.ExitStack()
    try:
        _go(res, cases, say, owner, backend=backend, budget=budget,
            max_hours=max_hours, max_rents=max_rents,
            max_price=max_price, confirm=confirm, dry_run=dry_run, stage=stage,
            with_voices=tuple(with_voices), second_voice=second_voice,
            script=script, model=model, case_key=case_key, rerun=rerun,
            allow_partial=allow_partial, rotate_landscape=rotate_landscape,
            thin=thin, transport=transport,
            max_usd_per_1000=max_usd_per_1000, params=tuple(params),
            seg_height=seg_height, form_cells=form_cells, auto_cells=auto_cells,
            vertical=vertical,
            pack_dir=pack_dir, upload_jobs=upload_jobs,
            boxes=boxes, datacenter_only=datacenter_only, pace=pace,
            min_pph=min_pph, machine=machine,
            accept_slow_delivery=accept_slow_delivery, tick_sec=tick_sec,
            edition=edition)
    except GoRefused as exc:
        res.verdict, res.why = exc.verdict, str(exc)
    except RUN.CeilingHit as exc:
        # Стеля спрацювала ще в підготовці (аудит 29.09.2026): це не збій, а
        # той самий вирок, що й у нагляді; машину `start` уже погасив.
        res.verdict, res.why = exc.kind, str(exc)
    except KeyboardInterrupt:
        res.verdict, res.why = "cancelled", "перервано з клавіатури"
    except CloudError as exc:
        # `market_empty` і `no_credit` виносяться з кошторису ДО оренди, а не
        # розбором тексту чужої помилки: усе, що впало вже в оренді, — збій.
        res.verdict, res.why = "failed", str(exc)
    except Exception as exc:
        res.verdict, res.why = "failed", f"{type(exc).__name__}: {exc}"
    try:
        _last_line_of_defence(res, say)
    finally:
        owner.close()
    _sync_case(res)
    return res


def _whole_line(params: Sequence[str]) -> bool:
    """`-p whole_line=1` — режим «готові рядки» (кадр — це вже рядок)."""
    for item in params:
        k, _, v = item.partition("=")
        if k.strip() == "whole_line":
            return v.strip().lower() in ("1", "true", "yes", "on")
    return False


def _param_float(params: Sequence[str], key: str) -> float | None:
    for item in params:
        k, _, v = item.partition("=")
        if k.strip() == key:
            try:
                return float(v)
            except ValueError:
                return None
    return None


class _Fixed:
    """`-p lines_per_page=N` — щільність названа людиною, вибірки сегментацією немає.

    Вибірка ганяє kraken на ЛОКАЛЬНІЙ карті (20–40 кадрів на справу); коли машина
    зайнята чи карту віддано іншому, щільність відома наперед (смуги колонок описів
    ф.442: 10–30 рядк/смугу, 21.11.2026)."""

    def __init__(self, lines: float) -> None:
        self.lines = lines

    def of(self, out_dir: Path, pack: Path, key: str, say: EventFn) -> float | None:
        say("density", f"щільність {self.lines:g} рядк/стор — задано `-p lines_per_page`, без вибірки")
        return self.lines

    def close(self) -> None:
        return None


class _WholeLine:
    """Щільність «готових рядків»: рівно рядок на кадр, без вибірки.

    🔴 Вибірка сегментацією тут не просто зайва: вона ганяла б kraken на ЛОКАЛЬНІЙ
    карті по кропах, де рядків вона не знаходить (0.5 рядк/стор на кропах номерів
    ф.442, 21.11.2026), і кошторис рахувався б від нуля рядків."""

    def of(self, out_dir: Path, pack: Path, key: str, say: EventFn) -> float | None:
        say("density", "щільність 1 рядк/стор — готові рядки (`whole_line`), вибірки не треба")
        return 1.0

    def close(self) -> None:
        return None


class _Density:
    """Щільність справ ОДНОГО заходу: власне читання → сусіди → вибірка.

    🔴 Вибірка — ~85 с карти на справу, і партія з 25 нечитаних метрик ДАРО
    Р-740 стояла на ній 35 хв із 50 підготовки (03.10.2026), хоча 22 книги
    того самого опису вже були прочитані. Тому в партії спершу питаються
    сусіди по опису, а серія без сусідів міряється не далі
    `PROBES_PER_SERIES` разів — решта справ серії бере медіану виміряного.

    Одиночна справа сусідів НЕ питає: її щільність іде в кошторис напряму, а
    нетипова тонка книга в густому описі отримала б від сусідів учетверо
    завищений бюджет. Півтори хвилини вибірки там дешевші.

    ⚡ У партії вибірка — 20 кадрів одним гостем на всі справи
    (`F.ProbeSession`), і серія зупиняється вже на ДВОХ вибірках, якщо вони
    розходяться не більше ніж на `SERIES_AGREE`. Партія ДАЖО 1-78 з трьох
    однотипних книг (75.8 / 83 / 86.5 рядк/стор) міряла всі три по 40 кадрів
    окремими процесами — 4.3 хв на те, що дві вибірки по 20 кажуть за ~45 с
    (05.10.2026). Після заходу гостя треба закрити: `close()`.
    """

    PROBES_PER_SERIES = 3
    #: Дві вибірки серії, що розходяться не більше ніж на стільки (від більшої),
    #: — серія однорідна, третя нічого не додасть.
    SERIES_AGREE = 0.15

    def __init__(self, batch: bool) -> None:
        self.batch = batch
        self.probed: dict[tuple[str, str, str], list[float]] = {}
        self.session: F.ProbeSession | None = None

    def close(self) -> None:
        if self.session is not None:
            self.session.close()
            self.session = None

    def _settled(self, seen: list[float]) -> bool:
        if len(seen) >= self.PROBES_PER_SERIES:
            return True
        return len(seen) >= 2 and (max(seen) - min(seen)) <= self.SERIES_AGREE * max(seen)

    def of(self, out_dir: Path, pack: Path, key: str, say: EventFn) -> float | None:
        own = F.lines_per_page(out_dir)
        if own is not None:
            return own

        def probe() -> float | None:
            on_line = lambda s: say("density", s)   # noqa: E731
            if not self.batch:
                return F.lines_per_page_probe(pack, on_line=on_line)
            if self.session is None:
                self.session = F.ProbeSession()
            return F.lines_per_page_probe(pack, sample=F.DENSITY_BATCH_SAMPLE,
                                          on_line=on_line, session=self.session)

        series = F.series_of(key) if self.batch else None
        if series is None:
            got = probe()
            if got is not None:
                return got
            # 🔴 Вибірці нема з чого міряти (кадри лише в R2 — маніфест без jpg):
            # без цього наглядач брав типові 60 рядк/стор і вдвічі занижував
            # темп. ЦДІАК 2-1-22 (19.11.2026): припущено 60, сусіди опису — 38,
            # прогноз 4 962 стор/год проти факту 7 716. Сусіди хибять на
            # нетиповій справі, але менше за сліпе типове число.
            near = F.neighbour_lines_per_page(key)
            if near is None:
                return None
            lines, n = near
            say("density", f"щільність {lines:g} рядк/стор — вибірки зробити не вдалось, "
                           f"медіана {n} прочитаних справ того самого опису")
            return lines
        near = F.neighbour_lines_per_page(key)
        if near is not None:
            lines, n = near
            say("density", f"щільність {lines:g} рядк/стор — медіана {n} прочитаних "
                           f"справ опису {'/'.join(series)}, вибірки не треба")
            return lines
        seen = self.probed.setdefault(series, [])
        if self._settled(seen):
            lines = round(statistics.median(seen), 1)
            say("density", f"щільність {lines:g} рядк/стор — медіана {len(seen)} "
                           f"вибірок цього заходу з опису {'/'.join(series)}")
            return lines
        got = probe()
        if got is not None:
            seen.append(got)
        return got


def _print_cases(cases: tuple[str, ...], *, vydannia: str, title: str, city: str,
                 dry_run: bool) -> tuple[tuple[str, ...], dict[str, Any]]:
    """🖨 Теки видання → теки номерів і запис видання для збирання років.

    Людина показує теку підшивки (`<Назва>/<РІК>/<номер>`), а не тисячу тек
    номерів. Код видання обов'язковий: він іде в ключ `VYD/<код>/<рік>`
    назавжди, тож його не вгадують, а пропонують і просять підтвердити.

    🔴 Номер їде під іменем і ключем ВИДАННЯ (`print_edition.IssueRun`), а не
    архівної справи: шифра зі шляху давала різним газетам одного дня одну
    справу (`CASES/1934/2/12`).
    """
    from nyshporka import print_edition as PE
    from nyshporka import vydannia_issues as VI

    got = PE.expand(cases)
    if got.many:
        where, roots = got.many[0]
        lines = [f"  nysh cloud go --print --vydannia "
                 f"{VI.suggest_code(Path(r).name, city)} \"{r}\"" for r in roots]
        raise GoRefused(
            f"у {where} {len(roots)} видань — у кожного свій код, тож женіть їх "
            f"окремо (коди — пропозиції, місто краще додати `--city`):\n"
            + "\n".join(lines))
    if not got.cases:
        raise GoRefused("у названих теках немає жодного номера видання")
    if len(got.titles) > 1:
        raise GoRefused(
            f"номери з різних видань ({', '.join(got.titles)}) — один код видання "
            f"на захід; пустіть кожне видання окремо")
    if got.dupes:
        a, b = got.dupes[0]
        raise GoRefused(
            f"той самий номер двічі ({len(got.dupes)}): «{a}» і «{b}» — та сама "
            f"дата й номер. Лишіть одну теку або позначте додаток словом «Додаток».")
    head = got.editions[0] if got.editions else None
    title = title or (head.title if head else got.titles[0])
    code = (vydannia or "").strip().upper()
    if not code:
        hint = VI.suggest_code(title, city)
        raise GoRefused(
            f"назвіть код видання: `--vydannia {hint}` (запропоновано з назви"
            f"{' й міста' if city else '; місто краще додати — `--city`'}). Код іде в "
            f"ключ `VYD/<код>/<рік>` назавжди, тому його підтверджує людина.")
    from nyshporka import vydannia as V

    if not V.is_code(code):
        raise GoRefused(f"код видання «{code}» — лише латинка, цифри й `_`, від двох знаків")
    if got.unparsed and not dry_run:
        raise GoRefused(
            f"теки, що не розібрались як номер ({len(got.unparsed)}): "
            + "; ".join(got.unparsed[:3]) + (" …" if len(got.unparsed) > 3 else "")
            + ". Назва номера — «N (НАСКРІЗНИЙ) РРРР-ММ-ДД», «N РРРР-ММ-ДД», "
              "«N (РРРР-ММ-ДД)» або «Додаток … РРРР-ММ-ДД». Перейменуйте або приберіть їх.")
    runs = PE.issue_runs(code, got.issues)
    strays = [c for c in got.cases if PE.run_for(runs, c) is None]
    if strays:
        raise GoRefused(f"не номер видання: {strays[0]}"
                        + (f" (і ще {len(strays) - 1})" if len(strays) > 1 else "")
                        + " — друк читає лише теки номерів і видань")
    return tuple(got.cases), {"code": code, "title": title, "city": city, "runs": runs}


def _book_case(cases: tuple[str, ...], *, vydannia: str, title: str, city: str,
               year: int) -> tuple[tuple[str, ...], dict[str, Any]]:
    """📕 Разова друкована книга: одна тека кадрів = рік її видання.

    Книга пам'яті чи список виборців — не підшивка: номерів і дат випуску в
    неї немає, і вигадувати їх, щоб вкласти книгу в дерево газети, не можна
    (відгук 18.10.2026). Том — окремий код видання (`REABILIT_T1`).
    """
    from nyshporka import print_edition as PE
    from nyshporka import vydannia as V
    from nyshporka import vydannia_issues as VI

    if len(cases) != 1:
        raise GoRefused("книга — одна тека на захід; кожен том — окремий код "
                        "видання (`--vydannia REABILIT_T1`)")
    if not 1450 <= int(year) <= 2100:
        raise GoRefused(f"`--book` — рік видання книги, а не {year}")
    folder = Path(cases[0]).expanduser().resolve()
    if not folder.is_dir() or not VI.frames_of(folder):
        raise GoRefused(f"у «{cases[0]}» немає кадрів книги (jpg/png у самій теці)")
    code = (vydannia or "").strip().upper()
    if not code:
        raise GoRefused(
            f"назвіть код книги: `--vydannia {VI.suggest_code(title or folder.name, city)}`. "
            f"Він іде в ключ `VYD/<код>/{year}` назавжди, тому його підтверджує людина.")
    if not V.is_code(code):
        raise GoRefused(f"код видання «{code}» — лише латинка, цифри й `_`, від двох знаків")
    iss = VI.book_issue(folder, int(year))
    return (str(folder),), {"code": code, "title": title or folder.name, "city": city,
                            "runs": PE.issue_runs(code, [iss]), "book": int(year)}


def _plain_cases(cases: tuple[str, ...], *, vydannia: str, book: int, case_key: str,
                 out_root: str) -> tuple[tuple[str, ...], dict[str, Any]]:
    """🖨 Друк поза реєстром видань: кожна тека — окремий прогін із власним іменем.

    Ключа немає й не вигадується: такий матеріал (опис фонду, робоча збірка,
    проба рушія) у пошук під `VYD/…` не йде. Текст лягає в `<out_root>/<ім'я теки>`,
    а що з ним робити далі, вирішує той, хто пустив захід.
    """
    from nyshporka.cloud import printed as PR
    from nyshporka.cloud.verify import frames_in

    if vydannia or book or case_key:
        raise GoRefused("`--not-an-edition` — без коду видання: приберіть `--vydannia`, "
                        "`--book` і `--case-key`")
    root = Path(out_root).expanduser().resolve() if out_root else PR.plain_root()
    runs: dict[str, Any] = {}
    seen: dict[str, str] = {}
    for arg in cases:
        folder = Path(arg).expanduser().resolve()
        if not folder.is_dir() or not frames_in(folder):
            raise GoRefused(f"у «{arg}» немає кадрів (jpg/png у самій теці)")
        name = folder.name
        if name in seen:
            # Ім'я теки — це і тека результату, і ключ архіву кадрів у сховищі:
            # дві однойменні теки писали б одна поверх одної.
            raise GoRefused(f"дві теки з однаковим іменем «{name}»: {seen[name]} і {folder}")
        seen[name] = str(folder)
        runs[arg] = PR.PlainRun(name=name, out_dir=root / name)
    return cases, {"plain": True, "out_root": str(root), "runs": runs}


def _issue_run(edition: dict[str, Any] | None, case: str) -> Any:
    """`print_edition.IssueRun` номера заходу друку; None — це не друк."""
    if not edition:
        return None
    if edition.get("plain"):
        return (edition.get("runs") or {}).get(case)
    from nyshporka import print_edition as PE

    return PE.run_for(edition.get("runs") or {}, case)


def _prepare(res: GoResult, case: str, say: EventFn, owner: contextlib.ExitStack, *,
             backend: str, script: str, model: str, case_key: str,
             second_voice: bool, with_voices: tuple[str, ...],
             max_price: float | None, rerun: bool, allow_partial: bool,
             rotate_landscape: bool, dry_run: bool, thin: bool,
             batch: bool, density: _Density | _Fixed | _WholeLine | None = None,
             printed: Any = None,
             seg_height: int = 0
             ) -> tuple[CV.Leg | None, ST.RunState | None]:
    """Підготувати ОДНУ справу заходу: від теки кадрів до готового до відправки.

    Повертає `(справа заходу, живий захід)`. Другий елемент непорожній лише
    тоді, коли цю саму роботу вже веде наш власний захід і його можна
    підхопити — рішення про підхоплення ухвалює викликач, бо в партії воно
    неможливе.

    Кидає `Busy`, коли справу веде хтось інший: така відмова стосується всього
    заходу, бо машина одна.

    `printed` — номер друкованого видання (`print_edition.IssueRun`): ім'я й
    ключ беруться з нього, а не з бібліотеки, і давніша стиснута копія та
    адреса кадрів у сховищі — теж.
    """
    from nyshporka.cloud import plan as PL

    ref = resolve_case(case, on_line=lambda s: say("frames", s), dry=dry_run)
    key = printed.key if printed is not None else (case_key or ref.key)
    name = printed.name if printed is not None else case_name(ref.frames_dir, key)
    # 🖨 Номер газети, уже стиснутий давнішим заходом, стискається в ТУ САМУ
    # теку: свіжі кадри новіші за архів у сховищі, і заливка пішла б удруге.
    shrink_to = (((printed.stage or F.shrink_dir_for(ref.frames_dir, name=name)))
                 if printed is not None else _shrink_dir(ref.frames_dir, key))
    if not batch:
        res.case_dir, res.case_key = str(ref.frames_dir), key
    say("case", f"{key or name} · {ref.frames_dir}")

    def build(frames_dir: Path, **kw: Any) -> PL.CloudPlan:
        kw.setdefault("script", script)
        try:
            if printed is not None and getattr(printed, "out_dir", None):
                # 🖨 друк поза виданнями: тека результату названа людиною
                kw.setdefault("out_dir", printed.out_dir)
                kw.setdefault("plain", True)
            return PL.build(
                frames_dir, backend=backend, case_key=key,
                second_voice=second_voice, also=list(with_voices), model=model,
                out_name=name, max_price_usd_h=max_price, **kw)
        except PL.PlanError as exc:
            raise GoRefused(str(exc)) from None

    # 1а. живий захід ЦІЄЇ роботи — підхопити, а не орендувати вдруге
    plan = build(ref.frames_dir)
    # 🔴 Власник — ПЕРЕД читанням стану. Без замка другий `go` тієї самої справи
    # (зокрема `--dry-run` заради кошторису) бачив «машина є, pid немає» —
    # штатний стан перших 10-20 хвилин підготовки — і гасив бокс, який перший
    # саме готував. Зайнято — відмова без жодної дії над машиною. Ключ — від
    # теки оригіналів: котра тека поїде на машину, стане відомо пізніше.
    try:
        owner.enter_context(ST.owned(plan.run_id))
    except ST.OwnerBusy as exc:
        import os

        if dry_run and exc.pid == os.getpid():
            # Той самий застосунок ще рахує кошторис цієї справи: людина
            # закрила вікно «У хмару» й одразу відкрила нове (22.10.2026).
            raise Busy("кошторис цієї справи ще рахується з попереднього вікна — "
                       "зачекайте кілька секунд і відкрийте ще раз") from None
        raise Busy(
            f"{exc} — другий наглядач забрав би його результат і погасив би його "
            f"машину. Стан: `nysh cloud state {exc.run_id}`.") from None
    # 🔴 Відчеплений захід тієї самої роботи живе БЕЗ нашого процесу, і його
    # машини в нашому записі немає — питати треба наглядача. Без цієї перевірки
    # повторна команда (звична дія після обриву термінала) брала б другу машину
    # під справу, яку вже читає перша.
    if not thin:
        from nyshporka.cloud import supervised as SUP

        found = SUP.find_live(_run_ids(plan, ref.frames_dir, shrink=shrink_to))
        if found is not None:
            st, data = found
            if not batch:
                res.run_id, res.out_dir = st.run_id, st.out_dir
            if not data:
                raise Busy(
                    f"цю справу веде наглядач {st.supervisor}, але він мовчить "
                    f"— стану немає. Мовчання не означає, що заходу немає: "
                    f"машина може працювати, і друга оренда коштувала б стільки "
                    f"ж. Погляньте самі (`nysh cloud state {st.run_id}`) і "
                    f"перевірте, чи щось тарифікується (`nysh cloud rent "
                    f"status`); якщо захід справді мертвий — згорніть його "
                    f"(`nysh cloud stop {st.run_id} --force`) і повторіть.")
            raise Busy(
                f"цю справу вже читає відчеплений наглядач {st.supervisor} "
                f"(фаза {data.get('phase') or '?'}): {data.get('why') or ''}. "
                f"Стан: `nysh cloud state {st.run_id}`; спинити: "
                f"`nysh cloud stop {st.run_id}`.".replace("  ", " "))

    live, clash = _find_live(plan, ref.frames_dir, shrink=shrink_to)
    if clash is not None:
        raise Busy(
            f"у теку {plan.out_dir} уже пише інший захід — {clash.run_id} (та "
            f"сама справа іншою моделлю чи письмом). Два прогони в одну теку "
            f"перетирають тексти один одного. Дочекайтесь його або киньте: "
            f"`nysh cloud stop {clash.run_id} --force`.")
    if live is not None and not live.pid:
        # Машина є, роботи на ній немає: попередній процес убито посеред
        # підготовки. Забирати нічого, а лічильник іде — гасимо ДО кошторису,
        # бо відмова на ньому (брак балансу, потрібен `--confirm`) лишила б
        # сироту тарифікуватись далі.
        say("release", f"машина попередньої спроби ({live.run_id}) жива, а "
                       f"роботи на ній немає — гасимо")
        _release(live, res, say, why="failed:orphaned")
        if res.released is False:
            raise Busy(f"машину попередньої спроби ({live.run_id}) погасити "
                       f"не вдалось — нову поверх неї не беремо")
        res.released = None     # те було про чужу спробу, не про цей захід
        live = None
    if live is not None:
        if dry_run:
            raise Busy(f"захід {live.run_id} уже йде — сухий прогін нічого "
                       f"не покаже. Стан: `nysh cloud state {live.run_id}`.")
        return None, live

    # 2. уже прочитано?
    # Висота сегментації — інше читання тією самою моделлю (великий почерк
    # рідною висотою рветься на шматки по 3–5 літер): перечитування з
    # `--seg-height` не «вже прочитано», старий текст на машину не їде, а при
    # заборі він відкладається в `_prev_` (відгук 18.10.2026).
    old_height = int(V.read_meta(plan.out_dir).get("seg_height") or 0)
    same_reading = old_height == int(seg_height or 0)
    if not same_reading and V.read_meta(plan.out_dir).get("model"):
        say("plan", f"у {plan.out_dir.name} читання з висотою сегментації "
                    f"{old_height or 'рідною'}, а зараз {seg_height or 'рідна'} — це "
                    f"окреме читання: старе піде в `_prev_`, нове ляже начисто")
    if not rerun and same_reading:
        done = already_read(plan.out_dir, model=plan.model.name, frames=plan.frames)
        if done:
            raise GoRefused(f"{done}. Перечитати — `--rerun`; спершу "
                            f"`nysh cases build` і пошук по готовому.")

    # 3. кадри
    rep = F.check_frames(ref.frames_dir)
    remote = V.remote_frames(ref.frames_dir)
    if remote:
        # Кадри вже в бакеті: їх перевірив і стиснув той, хто пакував; тут їх немає.
        # Повороту на місці не зробити — його мусив зробити той, хто пакував.
        say("frames", f"{len(remote)} кадрів у бакеті (маніфест) — локальної перевірки "
                      f"й стискання немає")
        if rotate_landscape:
            raise GoRefused("кадри лежать у бакеті (`_r2_frames.json`) — `--rotate-landscape` "
                            "їх не поверне; докачайте кадри в теку або поверніть до заливки")
        if joined_remote(ref.frames_dir):
            raise GoRefused("справу зібрано з кількох плівок (`nysh cases join`): у бакеті кадри "
                            "лежать в архівах плівок під іншими іменами, і хмара їх не розпакує. "
                            "Перечитати можна, лише докачавши кадри в теку (`nysh get`)")
    say("frames", f"{rep.n} кадрів · {rep.total_mb:.0f} МБ "
                  f"(медіана {rep.median_mb:.1f} МБ)", **rep.as_dict())
    # кадри в бакеті: записи `_fs_meta.json` без файлів на диску — норма, не биті кадри
    if rep.bad and not remote:
        raise GoRefused(
            f"битих кадрів {len(rep.bad)}: " + "; ".join(rep.bad[:5])
            + (" …" if len(rep.bad) > 5 else "")
            + ". Докачайте чи виправте їх (причина — біля кожного кадру) і повторіть.")
    if rep.still_writing_min is not None and not allow_partial:
        raise GoRefused(
            f"останній кадр записано {rep.still_writing_min} хв тому — тека ще "
            f"качається. Дочекайтесь кінця завантаження (частину справи — "
            f"лише з `--allow-partial`).")
    if ref.frames_expected and (rep.n or len(remote)) < ref.frames_expected and not allow_partial:
        raise GoRefused(
            f"кадрів {rep.n}, а бібліотека знає {ref.frames_expected} — "
            f"завантаження не дійшло? Або книгу перерізали після завантаження, а "
            f"реєстр несе старе число — тоді `nysh cases build` і повторити. "
            f"Частину справи — лише з `--allow-partial`.")

    notes: list[str] = []
    pack = ref.frames_dir
    # 🔴 Поворот просили — копія потрібна й легким кадрам: доти `--rotate-landscape`
    # діяв лише всередині стискання важких, і легкі альбомні кадри їхали на
    # машину боком без жодного слова.
    if rep.heavy or rotate_landscape:
        dst = shrink_to
        if not rep.heavy:
            why = "поворот альбомних кадрів (`--rotate-landscape`)"
        elif rep.median_mb > F.SHRINK_MEDIAN_MB:
            why = f"кадри завеликі (медіана {rep.median_mb:.1f} МБ)"
        elif rep.alien:
            why = (f"{len(rep.alien)} кадрів у форматі, якого читач на машині не "
                   f"бере (напр. {rep.alien[0]})")
        else:
            turned = rep.upside_down + rep.sideways
            why = (f"{len(turned)} кадрів лежать догори ногами чи на боці (мітка "
                   f"EXIF, напр. {turned[0]}) — копія з поворотом")
        say("shrink", f"{why} — переводимо в сірий JPEG висотою "
                      f"{F.TARGET_HEIGHT} у {dst}; оригінали не чіпаються")
        got = F.shrink(ref.frames_dir, dst, rotate_landscape=rotate_landscape,
                       on_line=lambda s: say("shrink", s))
        if got.landscape and not rotate_landscape:
            note = (f"{got.landscape} із {got.total} кадрів ширші за висоту. Якщо "
                    f"це зйомка з книгою на боці — повторіть із "
                    f"`--rotate-landscape`: без повороту висота рядка падає "
                    f"вдвічі. Якщо кадр — розворот на два аркуші, усе правильно.")
            notes.append(note)
            res.notes.append(note)
            say("warning", f"⚠ {note}")
        say("shrink", f"стиснуто {got.done}, уже було {got.skipped}"
                      + (f", ×{got.ratio:g} за обсягом" if got.ratio else "")
                      + (f", повернуто догори {got.flipped} кадрів (EXIF)"
                         if got.flipped else "")
                      + (f", повернуто з боку {got.turned} кадрів (EXIF)"
                         if got.turned else ""))
        pack = dst

    # 4. план і кошторис
    # Уже прочитане ЦІЄЮ моделлю їде на машину, і вона читає лише решту. З
    # `--rerun` — ні: людина просить перечитати, а привезений текст раннер
    # чесно пропустив би. Текст іншої моделі не їде теж: раннер відмовляється
    # писати в теку з чужим читанням, і захід скінчився б на першій сторінці.
    before = V.verify(plan.out_dir, case_dir=ref.frames_dir)
    meta_model = Path(str(V.read_meta(plan.out_dir).get("model") or "")).name
    seed = (not rerun and same_reading and before.got > 0
            and meta_model == plan.model.name)
    # Множиною, а не сумою: відкладена сторінка зазвичай і без тексту, тож у
    # двох переліках вона та сама.
    left = len(set(before.missing) | set(before.quarantined)) if seed else None
    # 🔴 Письмо БЕРЕТЬСЯ З ПЕРШОГО плану, а не вгадується вдруге. Здогад
    # дивиться на опис справи поруч із кадрами, а стиснута копія лежить у
    # робочій теці, де опису немає, — тож другий здогад чесно каже «не знаю» і
    # валить справу вже ПІСЛЯ стискання. Спіймано 21.09.2026 на живому заході:
    # `DAHMO/196-8/22` випала з черги, хоч письмо було визначене з першого разу.
    # Щільність — із прочитаного, а нечитана справа — із сусідів по опису чи
    # сегментації вибірки кадрів: від неї темп, вибір машини й ціна, і
    # припущені 60 рядків помилялись удвічі в обидва боки (сповідки 18,
    # формуляри 250).
    # 🖨 Друк щільності рядків не має: рушій читає блоки, а не рядки kraken, і
    # проба сегментації вибірки тут лише змарнувала б час цієї машини.
    printing = plan.script == "print"
    lines = None if printing else (density or _Density(batch)).of(
        plan.out_dir, pack, key, say)
    plan = build(pack, script=plan.script,
                 source_dir=ref.frames_dir if pack != ref.frames_dir else "",
                 lines_per_page=lines, pages_left=left)
    for w in plan.warnings:
        notes.append(w)
        res.notes.append(w)
        say("warning", f"⚠ {w}")
    if left is not None and thin:
        say("plan", f"уже прочитано {before.got} з {plan.frames} — на машину "
                    f"поїде готове, читатиметься решта ({left})")
    elif left is not None:
        # 🔴 Кажемо правду, а не те, що звучить краще: готове на машину везе
        # лише тонкий шлях (`RUN.start(seed=…)`). Відчеплений захід відновиться
        # з точок відновлення попереднього ЗАХОДУ, якщо вони є, — а прочитане
        # локально їх не лишає, і тоді ці сторінки читатимуться (й оплатяться)
        # наново. Обіцяти тут економію означало б брехати про гроші.
        say("plan", f"уже прочитано {before.got} з {plan.frames} локально, але "
                    f"на машину готове НЕ їде: відчеплений захід відновлюється "
                    f"лише зі своїх точок. Дочитати вдома — `nysh read "
                    f"{ref.frames_dir}`; везти все — просто далі")

    # 5. готова сегментація попереднього прогону їде на машину
    # 🔴 Не лише при перечитуванні ІНШОЮ моделлю. Догін, повтор після обриву,
    # перечитування новою БОЙОВОЮ моделлю в ту саму теку — це той самий прогін
    # за планом (`base_out` порожній), а кадри й нарізка ті самі. Доти засів
    # стояв під `base_out`, і всі ці заходи сегментували справу вдруге, тобто
    # коштували вдвічі (23.09.2026: п'ять перезапусків, поки обхід знайшовся в
    # `gpurunner htr plan --seed-seg`).
    from nyshporka.htr import seg as SEG

    seg_seed: Path | None = None
    coverage = 0.0
    seg_base = plan.base_out or plan.out_dir
    # 🔴 Кеш адресується текою ОРИГІНАЛІВ, а на машину може їхати стиснута
    # копія. Тоді геометрію мусить підтвердити хоча б один звірений кадр:
    # «нема з чим звірити» тут не «придатно», а рядки не з тих місць (рев'ю
    # 04.10.2026). Ті самі кадри — геометрія та сама за побудовою.
    cache = SEG.inspect(ref.frames_dir, SEG.frames_of(pack), base_out=seg_base,
                        require_geometry=pack != ref.frames_dir,
                        seg_height=seg_height)
    # Нова справа без жодного читання — звичайний стан, а не втрата: про неї
    # мовчимо. Говоримо, коли попереднє читання БУЛО або кеш знайшовся.
    # Друк сегментації kraken не має, тож і говорити про її ціну нема чого.
    read_before = not printing and (plan.base_out is not None or before.got > 0)
    if thin and cache.usable and not printing:
        # Тонкий шлях везе на машину текст, а не кеш сегментації: «✓» тут
        # обіцяв би економію, якої не буде.
        note = (f"готова сегментація є ({cache.why}), але тонкий шлях її не везе "
                f"— захід приблизно вдвічі дорожчий. Із засівом — без `--thin`")
        notes.append(note)
        res.notes.append(note)
        say("warning", f"⚠ {note}")
    elif read_before or (cache.path is not None and not printing):
        say("plan", f"{'✓' if cache.usable else '⚠'} сегментація: {cache.why}")
        if cache.usable and cache.path is not None:
            seg_seed, coverage = cache.path, cache.coverage
        else:
            # 🔴 Тут мало стояти не «⚠», а ЦІНА. Сегментація — 74% процесора
            # сторінки, тож без неї захід коштує приблизно вдвічі (замір
            # 18.4 проти 9.1 с/стор). Повідомлення без цього числа читається як
            # дрібниця, і 23.09.2026 саме так і прочиталось: прогін 237 справ
            # поїхав без засіву й мав тривати три години замість півтори.
            #
            # Друге, чого бракувало, — ЩО РОБИТИ. Кеш першого прогону лежить у
            # чекпоінтах сховища, і рятунок тепер приносить його додому разом із
            # текстом; доти він його викидав, тому шукати на диску було марно.
            price = _SEG_PRICE.format(where=seg_base)
            notes.append(price)
            res.notes.append(price)
            say("warning", price)

    # 🔴 Тека поза сховищем справ (стейджинг агента) помре після прибирання, а з
    # нею — шлях у меті. Тоді мета бере теку справи з бібліотеки; якщо й там
    # таких кадрів немає, кажемо про це ДО оренди, а не після.
    from nyshporka.cloud.printed import PlainRun
    from nyshporka.cloud.verify import frames_in
    from nyshporka.htr_store import lasting_case_dir, under_raw

    # 🖨 Друк поза виданнями свідомо живе поза сховищем справ: тека — робоча збірка.
    if not isinstance(printed, PlainRun) and under_raw(ref.frames_dir) is None and lasting_case_dir(
            ref.frames_dir, plan.case_key or ref.key,
            [f.name for f in frames_in(ref.frames_dir)]) == str(ref.frames_dir):
        note = (f"кадри лежать поза сховищем справ ({ref.frames_dir}), і в "
                f"бібліотеці тих самих кадрів немає: коли цю теку приберуть, мета "
                f"прогону вестиме в нікуди. Заведіть справу (`nysh case`) і "
                f"читайте з неї")
        notes.append(note)
        res.notes.append(note)
        say("warning", f"⚠ {note}")

    return CV.Leg(ref=ref, plan=plan, pack=pack, source=ref.frames_dir,
                  frames=rep, seed=seg_seed, coverage=coverage, resume=seed,
                  notes=tuple(notes),
                  reuse_key=printed.reuse_key if printed is not None else ""), None


#: Що сказати, коли перечитування не знайшло готової сегментації.
#:
#: 🔴 Число тут головне. Сегментація коштує 74% процесора сторінки
#: (`htr/patches/README.md`), і замір на тому самому матеріалі дає 18.4 с/стор
#: без кешу проти 9.1 з ним. Тобто «сегментації немає» — це не попередження про
#: дрібницю, а подвійний рахунок за весь захід.
_SEG_PRICE = (
    "готової сегментації немає — сторінка коштуватиме ~18.4 с замість ~9.1, "
    "тобто захід приблизно ВДВІЧІ дорожчий і довший. Кеш першого прогону лежить "
    "у чекпоінтах сховища: `gpurunner htr fetch-ckpt --plan <план того прогону>` "
    "принесе його в {where} разом із текстом, і наступний захід поїде із "
    "засівом."
)


def _last_line_of_defence(res: GoResult, say: EventFn) -> None:
    """Якщо цей виклик брав машину — переконатись, що вона погашена.

    Оренда й заливка живуть у `run.start`, і він гасить машину на власному
    збої сам. Тут те саме питання ставиться ще раз, уже по запису на диску: шлях,
    яким виняток оминув обидва `finally`, дешевше перекрити, ніж довести, що
    його не існує.
    """
    if not res.rented or not res.run_id or res.released is not None:
        return
    try:
        st = ST.load(res.run_id)
    except Exception:
        return
    if st is None or not st.box or not st.bills:
        return
    if st.released:
        res.released = True
        res.spent_usd, res.rent_hours = st.spent_usd(), st.rent_hours()
        return
    _release(st, res, say, why=f"failed:{res.verdict}")
    res.spent_usd, res.rent_hours = st.spent_usd(), st.rent_hours()


def _go(res: GoResult, cases: tuple[str, ...], say: EventFn,
        owner: contextlib.ExitStack, *,
        backend: str, budget: float | None, max_hours: float | None, max_price: float | None,
        max_rents: int, confirm: bool, dry_run: bool, with_voices: tuple[str, ...],
        stage: bool = False,
        second_voice: bool, script: str, model: str, case_key: str, rerun: bool,
        allow_partial: bool, rotate_landscape: bool, thin: bool,
        transport: str, max_usd_per_1000: float, params: tuple[str, ...],
        boxes: int, tick_sec: float, datacenter_only: bool = False,
        pace: str = "", min_pph: float = 0.0, machine: int = 0,
        accept_slow_delivery: bool = False,
        edition: dict[str, Any] | None = None,
        seg_height: int = 0, form_cells: bool | None = None,
        auto_cells: bool | None = None, vertical: bool | None = None,
        pack_dir: str = "", upload_jobs: int = 0) -> None:
    from nyshporka.cloud import plan as PL

    # 0. стелі. 🔴 Нуль і від'ємне — відмова ДО всього (аудит 29.09.2026).
    # Наглядач читає 0 як «не перекривати» і бере стелю плану, а рішення про
    # автозапуск бачить `$0 ≤ стелі` і пускає без `--confirm`: `--budget 0`
    # означав оренду з бюджетом плану без жодного питання людині. `plan.build`
    # таке вже відкидає, але `go` передає стелі в обхід нього.
    for flag, value in (("--budget", budget), ("--max-hours", max_hours),
                        ("--max-price", max_price)):
        if value is not None and not value > 0:
            raise GoRefused(f"{flag} мусить бути додатним числом, а не {value:g}. "
                            f"Без стелі — просто не передавайте прапорець.")
    if boxes < 1:
        raise GoRefused(f"--boxes мусить бути від 1, а не {boxes}")
    if thin and boxes > 1:
        raise GoRefused("тонкий шлях веде одну справу на одній машині — "
                        "`--boxes` лише на наглядацькому шляху, без `--thin`")
    if thin and script == "print":
        # 🖨 Тонкий шлях везе на машину раннер Нишпорки, а рушія друку в ньому
        # немає — він живе лише в наглядача (пакет оренди).
        raise GoRefused("друк читається лише наглядацьким шляхом — приберіть `--thin`")

    # 0. бекенд
    try:
        b = RUN._backend(backend)
    except RUN.RunError as exc:
        raise GoRefused(
            f"{exc}. Оренду дає окремий пакет-плагін: "
            f"`pip install \"nyshporka[rent]\"`, далі "
            f"`nysh cloud rent login` (акаунта в провайдера ще немає — "
            f"`nysh cloud rent signup`).") from None
    if not bills(b):
        raise GoRefused(
            f"«{backend}» нічого не орендує — `nysh cloud go` веде захід з "
            f"орендою від початку до гасіння. Для своєї машини: "
            f"`nysh cloud start <тека> --host <машина>`.")

    def build_for(live: ST.RunState) -> PL.CloudPlan:
        """План для заходу, який ми підхоплюємо: тека й шифра — з його запису."""
        origin = Path(live.source_dir or live.case_dir)
        try:
            return PL.build(
                Path(live.case_dir), backend=backend, script=script,
                case_key=case_key or live.case_key, second_voice=second_voice,
                also=list(with_voices), model=model,
                out_name=case_name(origin, case_key or live.case_key),
                source_dir=live.source_dir or "", max_price_usd_h=max_price)
        except PL.PlanError as exc:
            raise GoRefused(str(exc)) from None

    # 1. справи: кожна готується окремо, і кожна може випасти зі свого приводу
    if case_key and len(cases) > 1:
        # 🔴 Відмова, а не мовчазне відкидання. Шифра — властивість ОДНІЄЇ
        # справи, і прийнявши її для черги, ми або підписали б чужу книгу
        # чужим шифром, або тихо викинули б те, що людина щойно набрала
        # (знайдено рев'ю 21.09.2026).
        raise GoRefused(
            "`--case-key` стосується однієї справи, а названо "
            f"{len(cases)}. Пустіть їх окремо або покладіть `_source.json` "
            f"у теки — шифру візьме бібліотека.")
    legs: list[CV.Leg] = []
    dropped: list[tuple[str, str]] = []
    busy: list[str] = []
    fixed = _param_float(params, "lines_per_page")
    density = (_WholeLine() if _whole_line(params)
               else _Fixed(fixed) if fixed else _Density(batch=len(cases) > 1))
    owner.callback(density.close)
    for arg in cases:
        try:
            leg, live = _prepare(res, arg, say, owner, backend=backend,
                                 script=script, model=model,
                                 case_key=case_key,
                                 second_voice=second_voice, with_voices=with_voices,
                                 max_price=max_price, rerun=rerun,
                                 allow_partial=allow_partial,
                                 rotate_landscape=rotate_landscape,
                                 dry_run=dry_run, thin=thin, batch=len(cases) > 1,
                                 density=density, seg_height=seg_height,
                                 printed=_issue_run(edition, arg))
        except GoRefused as exc:
            if len(cases) == 1:
                raise
            if isinstance(exc, Busy):
                busy.append(str(exc))
            dropped.append((arg, str(exc)))
            say("warning", f"⚠ {arg}: {exc} — справа випадає, решта їде")
            continue
        if live is not None:
            if len(cases) > 1:
                # Підхоплення — дія над ОДНІЄЮ машиною; у черзі зайнята справа
                # просто випадає: її машина вже оплачується, нова її не бере.
                why = (f"захід {live.run_id} уже йде — справа випадає; "
                       f"підхопити його: окрема команда для цієї справи")
                busy.append(why)
                dropped.append((arg, why))
                say("warning", f"⚠ {arg}: {why}")
                continue
            plan = build_for(live)
            res.adopted = True
            # Підхоплений захід теж мусить мати запис справи: агент читає
            # `cases[]` незалежно від того, як робота почалась.
            res.cases = [CaseResult(run_id=live.run_id, case_key=live.case_key,
                                    case_dir=live.source_dir or live.case_dir,
                                    out_dir=live.out_dir,
                                    pages_total=live.frames_total)]
            say("adopt", f"захід {live.run_id} уже йде — підхоплено разом зі "
                         f"стелями, другої машини не беремо")
            _supervise(live, plan, res, say, tick_sec=tick_sec)
            return
        if leg is not None:
            legs.append(leg)
    # Гість вибірки тримає модель на карті — далі він не потрібен.
    density.close()
    for arg, why in dropped:
        res.notes.append(f"{arg}: {why}")
    res.dropped = [{"case": arg, "why": why} for arg, why in dropped]
    if dropped and legs:
        # Попередження по справі тонуть серед рядків підготовки дванадцяти
        # справ, тож підсумок — окремим рядком перед кошторисом.
        pages = sum(leg.plan.frames for leg in legs)
        say("warning", f"⚠ поїде {len(legs)} з {len(cases)} справ ({pages} стор.); "
                       f"випали: {', '.join(arg for arg, _ in dropped)}")
    if not legs:
        cls = Busy if busy else GoRefused
        raise cls("жодна справа заходу не поїхала: "
                  + "; ".join(f"{arg} — {why}" for arg, why in dropped))
    try:
        convoy = CV.of(legs, dropped)
    except CV.ConvoyError as exc:
        # Дві справи з однаковим іменем теки — помилка людини, яку ми вміємо
        # назвати, а не наш збій: вердикт `refused`, а не `failed` із класом
        # винятку, приклеєним до ретельно написаного тексту.
        raise GoRefused(str(exc)) from None
    if thin and params:
        # 🔴 Відмова, а не мовчазне ігнорування: тонкий шлях складає команду
        # раннера сам і каналу для параметрів роботи не має. Прийняти прапорець
        # і не передати його означало б дати людині думати, що вона керує
        # прогоном, який іде з дефолтами (знайдено рев'ю 21.09.2026).
        raise GoRefused(
            "`-p` працює лише на наглядацькому шляху: тонкий складає команду "
            "раннера сам і параметрів роботи не передає. Приберіть `--thin` "
            "або `-p`.")
    if thin and vertical:
        raise GoRefused("`--vertical` працює лише на наглядацькому шляху — приберіть "
                        "`--thin` або `--vertical`.")
    pace = (pace or "").strip().lower()
    if pace and pace not in ("fast", "cheap"):
        raise GoRefused(f"`--pace {pace}`: можна лише fast або cheap")
    if thin and (pace or min_pph or accept_slow_delivery):
        # Тонкий шлях вибирає машину плагіном за ціллю за замовчуванням, підлоги
        # темпу й ціни доставки не знає — мовчки прийняти ручку означало б дати
        # людині думати, що вона діє.
        raise GoRefused("`--pace`, `--min-pph` і `--accept-slow-delivery` діють лише "
                        "на наглядацькому шляху — приберіть `--thin` або ці ручки.")
    if machine and boxes > 1:
        raise GoRefused("`--machine` закріплює ОДНУ машину, а партія на кілька "
                        "машин (`--boxes`) їх потребує кілька.")
    if thin and len(convoy.legs) > 1:
        # 🔴 Відмова, а не мовчазне «візьму першу»: тонкий шлях тримає ОДНЕ
        # з'єднання, один віддалений каталог і один pid. Оренди ще не було,
        # тож це безплатно.
        raise GoRefused(
            f"тонкий шлях веде одну справу, а названо {len(convoy.legs)}. "
            f"Черга справ їде наглядацьким шляхом — просто без `--thin`.")
    if edition and not edition.get("plain") and not dry_run:
        # Видання записується ДО старту: гачок наглядача після забору
        # (`nysh print assemble`) знаходить номери саме за цим записом.
        from nyshporka import print_edition as PE

        PE.record(edition["code"], title=edition["title"], city=edition["city"],
                  issues=[(leg.name, leg.source, leg.plan.out_dir) for leg in convoy.legs],
                  book=int(edition.get("book") or 0))
    _fill_cases(res, convoy)

    # 4а. наглядацький шлях: далі захід веде відчеплений наглядач, а ми виходимо
    if not thin:
        from nyshporka.cloud import supervised as SUP

        # Ручки оренди наглядач читає з `-p`; людське `-p …` того самого ключа
        # перемагає (наші йдуть лише туди, де людина нічого не задала).
        from nyshporka.htr.run import (
            AUTO_PREFIX,
            _form_choice,
            cells_auto,
            cells_auto_warning,
            cells_hint,
            form_watch,
            vertical_choice,
        )

        # 📋 бланк поклітинно: слово людини (`--form-cells` / `--no-form-cells`),
        # інакше `form` у паспорті або опис справи (акти цивільного стану — сам,
        # `htr.run.civil_acts_why`) хоч однієї справи черги. Ручка — на весь захід.
        # Рішення — ПО СПРАВІ (`Leg.cells`): наглядач, що вміє, везе його на бокс
        # кожній справі окремо (`supervised._patch_plan`), і мішана черга — акти
        # разом із метриками — читає клітинки лише в актах. Заходовий перемикач
        # нижче — «хоч одна справа»: на ньому стоїть старий наглядач.
        watch = "auto" if cells_auto(auto_cells) else "hint"
        chosen = [(leg, *(_form_choice(Path(leg.source), None) if form_cells is None
                          else (form_cells, "слово людини"))) for leg in convoy.legs]
        convoy = replace(convoy, legs=tuple(
            replace(leg, cells=on, watch=watch if not on and form_watch(
                Path(leg.source), form_cells) else "")
            for leg, on, _ in chosen))
        # ↕ письмо боком — теж по справі: час читання воно подвоює лише там
        if script != "print":
            convoy = replace(convoy, legs=tuple(
                replace(leg, vertical=vertical_choice(Path(leg.source), vertical))
                for leg in convoy.legs))
        if with_vert := [leg.name for leg in convoy.legs if leg.vertical]:
            w = (f"↕ письмо боком — у {len(with_vert)} з {len(convoy.legs)} справ черги: голос "
                 f"`<прогін>-vert`, час їхнього читання подвоюється; зняти — `--no-vertical`")
            res.notes.append(w)
            say("plan", w)
        cells_on = any(on for _leg, on, _why in chosen)
        for leg, on, why in chosen:
            if on and why.startswith(AUTO_PREFIX):
                w = f"{leg.name}: {cells_auto_warning(why)}"
                res.notes.append(w)
                say("warning", f"⚠ {w}")
            elif not on and (hint := cells_hint(Path(leg.source), form_cells)):
                w = f"{leg.name}: {hint}"
                res.notes.append(w)
                say("warning", f"⚠ {w}")
        with_cells = [leg.name for leg, on, _why in chosen if on]
        if with_cells and len(with_cells) < len(chosen):
            # Мікс видно одним рядком: попередження вище називають лише справи з
            # клітинками, і що решта йде без них, агент мусив би вивести сам.
            shown = ", ".join(with_cells[:5]) + (f" і ще {len(with_cells) - 5}"
                                                 if len(with_cells) > 5 else "")
            w = (f"📋 клітинки — у {len(with_cells)} з {len(chosen)} справ черги "
                 f"({shown}); решта читається без них")
            res.notes.append(w)
            say("plan", w)

        given = {p.split("=", 1)[0].strip() for p in params}
        for knob, setting in (("datacenter_only", "true" if datacenter_only else ""),
                              ("pace", pace),
                              ("min_pages_per_hour", f"{min_pph:g}" if min_pph else ""),
                              ("machine_id", str(int(machine)) if machine else ""),
                              ("accept_slow_delivery",
                               "true" if accept_slow_delivery else ""),
                              ("seg_height", str(int(seg_height)) if seg_height else ""),
                              # на сторінці без сітки раннер лише лишає позначку
                              ("form_cells", "1" if cells_on else "")):
            if setting and knob not in given:
                params = (*params, f"{knob}={setting}")

        if boxes > 1 and len(convoy.legs) > 1:
            from nyshporka.cloud import batch as BT

            BT.launch(convoy, res, say, boxes=boxes, budget=budget,
                      max_hours=max_hours, max_rents=max_rents, confirm=confirm,
                      dry_run=dry_run, stage=stage, transport=transport,
                      max_usd_per_1000=max_usd_per_1000, params=params,
                      pack_dir=pack_dir, upload_jobs=upload_jobs)
            return
        SUP.launch(convoy, res, say, budget=budget, max_hours=max_hours,
                   max_rents=max_rents, confirm=confirm, dry_run=dry_run, stage=stage,
                   transport=transport,
                   max_usd_per_1000=max_usd_per_1000, params=params,
                   pack_dir=pack_dir, upload_jobs=upload_jobs)
        return

    # 4б. тонкий шлях веде ОДНУ справу: одне з'єднання, один віддалений
    # каталог, один pid. Партія сюди не заходить — її спинили ще в `go`.
    leg = convoy.one
    plan, seed = leg.plan, leg.resume
    if datacenter_only:
        plan = replace(plan, datacenter_only=True)
    if machine:
        # Плагін оренди розуміє адресу `machine:<id>` — лише ця машина.
        plan = replace(plan, target=f"machine:{int(machine)}")

    est = M.ask_estimate(b, plan.need, target=plan.target)
    if est is not None:
        res.estimate = est.as_dict()
        say("estimate", est.human(), **est.as_dict())
        if est.quota:
            raise GoRefused(est.human(), verdict="search_quota")
        if est.empty:
            raise GoRefused(est.human(), verdict="market_empty")
    cost = est.cost if est is not None else None
    if cost is None and budget is None:
        raise GoRefused(
            "кошторису немає: бекенд не назвав ні вартості, ні ціни з годинами. "
            "Вгадувати суму не станемо — назвіть стелю витрат самі: `--budget`.")
    if cost is not None:
        # Вилку звужує лише щільність, яку бекенд справді врахував (відлуння
        # `lines_per_page` у кошторисі), а не та, яку ми йому лише передали.
        known = (plan.lines_per_page is not None and est is not None
                 and est.lines_per_page is not None)
        res.fork_low, res.fork_high = M.budget_fork(cost, density_known=known)
    high = budget if budget is not None else res.fork_high
    assert high is not None
    hours = max_hours if max_hours is not None else (
        M.max_hours_for(est.hours) if est is not None and est.hours is not None
        else M.MAX_HOURS_CAP)
    res.budget_usd, res.max_hours = round(high, 2), hours

    ceiling = M.autostart_ceiling()
    decision = M.decide_launch(high, est.balance_usd if est is not None else None,
                               ceiling, confirm)
    res.decision, res.launch = decision.why, decision.kind
    fork = (f"${res.fork_low:.2f}–${res.fork_high:.2f}"
            if res.fork_high is not None else "вилки немає (кошторис невідомий)")
    say("money", f"вилка {fork} · бюджет заходу ${high:.2f} · стеля часу "
                 f"{hours:g} год · рішення: {decision.why}")
    _say_burning(b, say)
    if dry_run:
        res.verdict, res.why = "dry_run", "сухий прогін: оренди не було"
        return
    if not decision.launch:
        raise GoRefused(decision.why, verdict=decision.kind)

    # 5. оренда → середовище → заливка → пуск
    plan = replace(plan, budget_usd=round(high, 2), max_hours=hours)
    res.rented = True
    st = RUN.start(plan, auto_prepare=True, seed=seed, seg_height=seg_height,
                   on_line=lambda s: say("start", s))
    st.fork_low, st.fork_high = res.fork_low, res.fork_high
    ST.save(st)
    if st.budget_usd is not None and st.price_usd_h is None:
        # Попередження `start` про невідому ціну — ще й у підсумок: агент
        # читає `GoResult`, а не рядки поступу (аудит 29.09.2026).
        res.notes.append(
            f"ціни машини бекенд не назвав — бюджет ${st.budget_usd:.2f} не "
            f"стежився; захід обмежувала лише стеля часу"
            + (f" {st.max_hours:g} год" if st.max_hours is not None else ""))
    raw_meta = st.box.get("meta")
    doom = raw_meta.get("autodestroy_at") if isinstance(raw_meta, dict) else None
    if doom:
        # Страховка бекенда, не наша: бокс знищить себе сам, навіть якщо ця
        # машина помре. Кажемо вголос — забір мусить устигнути до цієї миті.
        say("start", f"машина сама знищиться не пізніше {doom}")

    # 6–9. нагляд, забір, звірка, догін, гасіння, облік
    _supervise(st, plan, res, say, tick_sec=tick_sec)


def _say_burning(backend: object, say: EventFn) -> None:
    """Сказати, що на акаунті вже тарифікується, — і не відмовляти через це.

    Паралельні заходи штатні, тож чужий бокс не привід зупинятись. Але рядок
    мусить бути: це єдине місце, де людина, яка пускає третій захід, бачить
    забуту машину від учорашнього. Необов'язковий `status()` бекенда; його
    відмова нічого не ламає.
    """
    fn = getattr(backend, "status", None)
    if not callable(fn):
        return
    try:
        raw = fn()
    except Exception as exc:
        say("burning", f"що вже тарифікується на акаунті — невідомо ({exc})")
        return
    burning = raw.get("burning") if isinstance(raw, dict) else None
    if burning is None:
        say("burning", "що вже тарифікується на акаунті — невідомо: спитати в "
                       "провайдера не вдалось")
        return
    rows = [r for r in burning if isinstance(r, dict)] if isinstance(burning, list) else []
    if not rows:
        return
    prices = [M.as_number(r.get("dph_total")) for r in rows]
    total = (f"${sum(p for p in prices if p is not None):.3f}/год"
             if all(p is not None for p in prices) else "сума невідома")
    say("burning", f"на акаунті вже тарифікується {len(rows)} боксів ({total}) — "
                   f"паралельні заходи штатні; чужі видно в `nysh cloud rent status`")


def _ceiling_hit(st: ST.RunState, now: float) -> tuple[str, str]:
    """Яка стеля спрацювала: (`budget_stop` | `deadline` | "", пояснення)."""
    return RUN.ceiling_hit(st, now)


#: Коротший прогін темпу не називає: крок опитування (хвилина) на ньому — це
#: вже десятки відсотків похибки, а число піде в реєстр машин як факт.
PPH_MIN_RUN_SEC = 600.0


def measured_pph(st: ST.RunState, now: float) -> int | None:
    """Виміряний темп машини, сторінок за годину. `None` — міряти нема з чого.

    Рахується лише з того, що ця машина прочитала сама (без привезеного
    готовим), і лише за час роботи, без завантаження боксу й заливки.
    """
    if not st.run_started:
        return None
    sec = now - st.run_started
    pages = st.pages_done - st.pages_seeded
    if sec < PPH_MIN_RUN_SEC or pages <= 0:
        return None
    return max(1, round(pages / (sec / 3600.0)))


def _progress(st: ST.RunState, pulse: RUN.Pulse, now: float) -> str:
    spent = st.spent_usd(now)
    money = "витрати невідомі (бекенд не назвав ціни)" if spent is None else (
        f"витрачено ${spent:.2f}"
        + (f", до стелі ${max(0.0, st.budget_usd - spent):.2f}"
           if st.budget_usd is not None else ""))
    clock = (f" · {st.rent_hours(now):.1f} з {st.max_hours:g} год"
             if st.max_hours is not None else "")
    return (f"{st.human_phase()} · {pulse.pages_done} з {pulse.frames_total} "
            f"({pulse.pct}%) · {money}{clock}")


def _wait(st: ST.RunState, say: EventFn, *,
          tick_sec: float) -> tuple[str, str, bool]:
    """Чекати кінця роботи під двома стелями.

    Повертає (стеля, пояснення, чи бачили роботу живою). Третє потрібне
    виміряному темпу: захід, підхоплений після ночі без термінала, застає
    роботу давно скінченою, і «сторінки ÷ час до цієї миті» було б числом ні
    про що.
    """
    failures = 0
    saw_alive = False
    while True:
        now = _now()
        try:
            pulse = RUN.poll(st)
            failures = 0
        except BoxGone:
            raise
        except (CloudError, OSError, EOFError) as exc:
            # 🔴 Разом із `CloudError` — сирі винятки транспорту. Вбудований SSH
            # обгортає їх сам (`ChannelDropped`), але сесію дає й сторонній
            # бекенд, а ціна промаху тут — здорова робота, вбита аварійним
            # обробником через хвилинний обрив. Кожне опитування відкриває нове
            # з'єднання, тож повтор — це й є перепідключення.
            failures += 1
            say("warning", f"⚠ машина не відповідає ({failures} з "
                           f"{POLL_FAILURES_MAX}): {exc}")
            if failures >= POLL_FAILURES_MAX:
                raise
            pulse = None
        if pulse is not None:
            st.pages_done = pulse.pages_done
            ST.save(st)
            say("progress", _progress(st, pulse, now),
                pages_done=pulse.pages_done, pages_total=pulse.frames_total,
                spent_usd=st.spent_usd(now))
            if pulse.finished or not pulse.alive:
                return "", "", saw_alive
            saw_alive = True
        # 🔴 Стелі перевіряються й тоді, коли машина мовчить: лічильник від
        # нашого зв'язку з нею не залежить.
        hit, why = _ceiling_hit(st, now)
        if hit:
            return hit, why, saw_alive
        _sleep(tick_sec)


#: Паузи між спробами забору, секунд; остання повторюється, доки не стеля.
FETCH_RETRY_PAUSES: tuple[float, ...] = (15.0, 30.0, 60.0, 120.0, 300.0)

#: Скільки спроб забору лишається, коли стеля ВЖЕ спрацювала. Нуль означав би,
#: що зупинений на бюджеті захід втрачає все прочитане через один збій мережі;
#: без ліку — що стеля перестає бути стелею.
FETCH_TRIES_PAST_CEILING = 3


def _fetch_with_retries(st: ST.RunState, say: EventFn) -> None:
    """Забрати результат, переживаючи обриви зв'язку.

    🔴 Один збій мережі в мить забору раніше означав погашену машину з
    неперевезеним текстом: виняток ішов в аварійний обробник, той пробував ще
    раз тим самим каналом у ту саму секунду — і далі стояло гасіння. Машина при
    цьому жива, робота на ній скінчена, а результат лежить на її диску; чекати
    тут коштує центи, а не чекати — всю оплачену справу.

    Повторюються лише відмови ЗВ'ЯЗКУ (`BoxNotReady`, `ChannelDropped`). Решта —
    «машини більше немає», «нема чого забирати», відмова ключа — від повтору не
    зміниться. Межа повторів — ті самі дві стелі, що й у роботи: годинник і
    гроші. Після стелі лишається кілька спроб, і далі гасимо без забору.
    """
    attempt = past_ceiling = 0
    while True:
        try:
            RUN.fetch(st, on_line=lambda s: say("fetch", s))
            return
        except (BoxNotReady, ChannelDropped) as exc:
            attempt += 1
            hit, hit_why = _ceiling_hit(st, _now())
            if hit:
                past_ceiling += 1
                if past_ceiling >= FETCH_TRIES_PAST_CEILING:
                    say("warning", f"⚠ забрати не вдалось і стеля спрацювала "
                                   f"({hit_why}) — далі не чекаємо")
                    raise
            if not FETCH_RETRY_PAUSES:
                raise
            pause = FETCH_RETRY_PAUSES[min(attempt, len(FETCH_RETRY_PAUSES)) - 1]
            st.note("fetch_retry", f"{type(exc).__name__}: {exc}")
            say("warning", f"⚠ забір не вдався (спроба {attempt}): {exc} — машина "
                           f"жива, результат на ній; повтор за {pause:g} с")
            _sleep(pause)


def _fetch_and_verify(st: ST.RunState, res: GoResult, say: EventFn) -> V.Completeness:
    _fetch_with_retries(st, say)
    st.enter("verifying")
    # Звіряємо з ОРИГІНАЛАМИ, коли їхала стиснута копія: правда про те, що мало
    # бути прочитано, лежить там, а імена кадрів у копії ті самі.
    got = V.verify(st.out_dir, case_dir=st.source_dir or st.case_dir,
                   expected_hint=st.frames_total)
    st.pages_done = got.got
    ST.save(st)
    res.pages_done, res.pages_total = got.got, got.expected or st.frames_total
    res.missing, res.quarantined = got.missing_count, len(got.quarantined)
    say("verify", got.human() + (f" · {got.detail}" if got.detail else ""))
    return got


def _release(st: ST.RunState, res: GoResult, say: EventFn, *, why: str) -> None:
    """Погасити машину й записати, чи вдалось. Не кидає ніколи."""
    try:
        try:
            # Спершу — за правилом: із вироком `run.release` пускає сам.
            RUN.release(st, why=why, on_line=lambda s: say("release", s))
        except RUN.RunError:
            # Вирок «неповно» (або його не вдалось записати): забрано все, що
            # на машині було, догін уже зроблено — тримати її далі означає
            # платити за машину, з якої більше нема чого взяти.
            RUN.release(st, why=why, force=True,
                        on_line=lambda s: say("release", s))
        res.released = True
    except Exception as exc:
        res.released = False
        st.note("release_failed", f"{type(exc).__name__}: {exc}")
        ST.save(st)
        # 🔴 Єдиний випадок, коли гроші горять без нагляду, — тому великими
        # літерами і з усіма трьома способами це перевірити й зупинити.
        note = (f"🔴 МАШИНУ НЕ ВДАЛОСЬ ПОГАСИТИ — ЛІЧИЛЬНИК ІДЕ ({exc}). "
                f"Повторіть гасіння: `nysh cloud stop {st.run_id} --force`; "
                f"звірте, що тарифікується: `nysh cloud rent status`; якщо "
                f"машина лишилась — погасіть її в кабінеті провайдера оренди.")
        res.notes.append(note)
        say("release", note)


def _supervise(st: ST.RunState, plan: Any, res: GoResult, say: EventFn, *,
               tick_sec: float) -> None:
    """Від живої роботи до погашеної машини й обліку."""
    res.run_id, res.out_dir = st.run_id, st.out_dir
    res.case_key = res.case_key or st.case_key
    res.pages_total = res.pages_total or st.frames_total
    res.budget_usd, res.max_hours = st.budget_usd, st.max_hours
    res.fork_low, res.fork_high = st.fork_low, st.fork_high
    res.rented = True
    verdict, why, release_why = "failed", "захід обірвано", "failed:interrupted"
    fetched = False
    #: Чому прочитане лишилось на машині (архів не зібрався) — див. `finally`.
    stranded: list[str] = []
    pph: int | None = None
    try:
        try:
            while True:
                hit, hit_why, saw_alive = _wait(st, say, tick_sec=tick_sec)
                if pph is None and saw_alive and not hit and st.catchups == 0:
                    pph = measured_pph(st, _now())
                if hit:
                    say("ceiling", f"стеля: {hit_why} — зупиняємо роботу й "
                                   f"забираємо прочитане")
                    RUN.stop_job(st)
                got = _fetch_and_verify(st, res, say)
                fetched = True
                if hit:
                    verdict, why, release_why = hit, f"{hit_why}; {got.human()}", hit
                    break
                if got.complete:
                    # Виміряний темп їде бекенду разом із вироком: він пише його
                    # у свій реєстр машин. Невідомий — просто `ok`, без числа.
                    verdict, why = "ok", got.detail
                    release_why = f"ok pph={pph}" if pph else "ok"
                    break
                if V.tail_is_small(got) and st.catchups < 1:
                    say("catchup",
                        f"бракує {got.missing_count + len(got.quarantined)} "
                        f"сторінок — доганяємо на живій машині одним процесом")
                    RUN.catch_up(st, plan, on_line=lambda s: say("catchup", s))
                    continue
                verdict, why = "incomplete", got.human()
                release_why = "failed:incomplete"
                break
        except KeyboardInterrupt:
            verdict, why, release_why = ("cancelled", "перервано з клавіатури",
                                         "cancelled")
            say("cancel", "перервано — забираємо прочитане й гасимо машину "
                          "(ще один Ctrl+C пропустить забір, але не гасіння)")
            fetched = _salvage(st, res, say, stranded) or fetched
        except RUN.ResultNotPacked as exc:
            # Повторний забір зібрав би той самий обрізаний архів — не пробуємо.
            stranded.append(str(exc))
        except Exception as exc:
            verdict, why = "failed", f"{type(exc).__name__}: {exc}"
            release_why = f"failed:{type(exc).__name__}"
            say("failed", f"🔴 {why} — забираємо, що є, і гасимо машину")
            fetched = _salvage(st, res, say, stranded) or fetched
    finally:
        if stranded:
            # 🔴 Архів результату не зібрався (аудит 29.09.2026): тексти лежать
            # лише на диску машини, і гасіння знищило б їх разом з оплаченою
            # роботою. Лишаємо її живою й кажемо вголос; вирок `unfetched`
            # `run.release` без `--force` не пускає, тож і `nysh cloud stop` не
            # погасить її мимохідь. Страховка від вічного лічильника — таймер
            # самознищення бекенда.
            verdict, why = "unfetched", f"{stranded[-1]}; попередній вирок: {verdict}"
            _settle(st, verdict, why)
            res.released = False
            note = (f"🔴 МАШИНУ НЕ ПОГАШЕНО НАВМИСНО — ЛІЧИЛЬНИК ІДЕ: {stranded[-1]}. "
                    f"Звільніть місце на машині й заберіть: `nysh cloud fetch "
                    f"{st.run_id}`, `nysh cloud verify {st.run_id}`; тоді "
                    f"`nysh cloud stop {st.run_id} --force`.")
            st.note("kept_alive", note)
            ST.save(st)
            res.notes.append(note)
            say("release", note)
        else:
            # 🔴 Гасіння — у `finally` зовнішнього блока, тож його не обходить
            # ні виняток із аварійного забору, ні другий Ctrl+C посеред нього.
            # Вирок пишеться ДО гасіння: `run.release` без нього відмовляє, і
            # це правило автономний захід виконує, а не обходить.
            _settle(st, verdict, why)
            _release(st, res, say, why=release_why)
    _finish(st, res, verdict, why, fetched, say)


def _salvage(st: ST.RunState, res: GoResult, say: EventFn,
             stranded: list[str] | None = None) -> bool:
    """Аварійний забір: зупинити роботу й привезти, що є. Не кидає.

    `stranded` дістає причину, коли архів результату на машині не зібрався:
    тоді машину гасити не можна (див. `_supervise`).
    """
    try:
        RUN.stop_job(st)
    except Exception as exc:
        st.note("stop_failed", f"{type(exc).__name__}: {exc}")
    try:
        _fetch_and_verify(st, res, say)
        return True
    except Exception as exc:
        if isinstance(exc, RUN.ResultNotPacked) and stranded is not None:
            stranded.append(str(exc))
        st.note("salvage_failed", f"{type(exc).__name__}: {exc}")
        res.notes.append(f"забрати прочитане не вдалось: {exc}")
        return False


def _settle(st: ST.RunState, verdict: str, why: str) -> None:
    # Запис вироку не має стати між нами й гасінням машини.
    with contextlib.suppress(Exception):
        st.settle(verdict, why=why)


def _finish(st: ST.RunState, res: GoResult, verdict: str, why: str,
            fetched: bool, say: EventFn) -> None:
    res.verdict, res.why = verdict, why
    res.spent_usd = st.spent_usd()
    res.rent_hours = st.rent_hours()
    if fetched:
        # 🔴 Облік — ПІСЛЯ гасіння: індексація тексту триває хвилини, і робити
        # її при живій машині означало б платити оренду за роботу власного диска.
        for note in bookkeeping(Path(st.out_dir).name):
            res.notes.append(note)
            say("books", f"⚠ {note}")
    spent = "невідомо" if res.spent_usd is None else f"${res.spent_usd:.2f}"
    say("done", f"{verdict} · сторінок {res.pages_done} з {res.pages_total} · "
                f"витрачено {spent} за {res.rent_hours:.2f} год · {st.out_dir}")


def bookkeeping(run_name: str) -> list[str]:
    """Реєстр справ і індекс тексту — те саме, що `nysh cases build` і
    `nysh text index`. Повертає нотатки про збої; порожньо — усе пройшло.

    🔴 Збій обліку не валить захід. Текст уже на диску, машина погашена, і
    «захід не вдався» через зайнятий файл індексу було б неправдою, яка ще й
    спонукає перечитати справу за гроші. Але й мовчати не можна: без
    перебудови реєстр казатиме «декоду немає» про щойно прочитану справу.
    """
    # 🔴 Один облік на простір за раз. Заходи різних справ ідуть паралельно й
    # нерідко кінчаються в одну хвилину; дві перебудови реєстру в той самий файл
    # дали б зріз, у якому бракує справи того, хто писав першим. Замок із
    # ОЧІКУВАННЯМ, а не відмовою: другий просто стає в чергу. Не дочекався —
    # нотатка, і облік однаково пробуємо: пропущена перебудова гірша за ризик.
    from nyshporka.core.workspace import workspace
    from nyshporka.core.xrate import LockTimeout, _locked

    notes: list[str] = []
    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(_locked(
                workspace().derived / "cloud" / "_bookkeeping.lock",
                timeout=BOOKKEEPING_WAIT_SEC))
        except (LockTimeout, OSError) as exc:
            notes.append(f"облік іншого заходу не скінчився за "
                         f"{BOOKKEEPING_WAIT_SEC:.0f} с ({exc}) — перевірте: "
                         f"`nysh cases build`, `nysh text index`")
        notes += _bookkeeping(run_name)
    return notes


def _bookkeeping(run_name: str) -> list[str]:
    notes: list[str] = []
    try:
        from nyshporka.cases import db

        db.rebuild(rescan=True)
    except Exception as exc:
        notes.append(f"реєстр справ не перебудувався ({type(exc).__name__}: "
                     f"{exc}) — виконайте `nysh cases build`")
    try:
        from nyshporka import ops as O

        env = O.call("text.index", {"case": run_name, "rebuild": False,
                                    "accept_rules": False})
        if not env.ok:
            notes.append(f"індекс тексту не догнано ({env.error}) — виконайте "
                         f"`nysh text index`")
        # 🔴 Голоси — сестринські теки `<прогін>-<тег>`, і область «справа за
        # іменем прогону» їх не дає: Дяк лишався поза пошуком (живий прогін
        # черги 30.09.2026 — обидві справи без другого голосу в сторі).
        if run_name:
            from nyshporka import htr_store as S
            from nyshporka.cloud.verify import voice_dirs
            from nyshporka.search import store as ST

            if ST.exists():
                voices = [d.name for d in voice_dirs(S.htr_root() / run_name)]
                if voices:
                    list(ST.ensure_all(voices))
    except Exception as exc:
        notes.append(f"індекс тексту не догнано ({type(exc).__name__}: {exc}) "
                     f"— виконайте `nysh text index`")
    return notes
