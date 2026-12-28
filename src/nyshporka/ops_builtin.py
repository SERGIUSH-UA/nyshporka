"""⚙️ Операції, доступні зараз.

Перелік навмисно короткий: сюди потрапляє лише те, чий домен уже в пакеті.
Дописувати операції «на майбутнє» не можна — tool, який відповідає «ще не
реалізовано», гірший за відсутній: агент витрачає на нього хід і довіру.

Імпорт цього модуля наповнює `core.ops.REGISTRY`, тож він має статись до
першого звернення до реєстру (див. `nyshporka.ops`).
"""
from __future__ import annotations

import contextlib
import contextvars
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

from pydantic import BaseModel, Field

from nyshporka.core import morph
from nyshporka.core.envelope import ALERT, NOTE, Envelope, fail, ok
from nyshporka.core.ops import NoArgs, op

if TYPE_CHECKING:
    from nyshporka.sources.base import Source
    from nyshporka.sources.registry import Registry


# ── простір ──────────────────────────────────────────────────────────────────
@op("workspace.info", summary="Де лежить дослідження і що в ньому є",
    scope="mixed",
    when="де лежить дослідження і що в ньому є")
def workspace_info(_: NoArgs) -> Envelope:
    from nyshporka.core import lock
    from nyshporka.core import workspace as W
    from nyshporka.core.workspace import WorkspaceError, workspace

    try:
        ws = workspace()
    except WorkspaceError as exc:
        return fail(str(exc))
    holder = lock.read(ws.root)
    env = ok({
        "root": str(ws.root),
        "name": ws.name,
        "origin": ws.origin,
        "case_roots": [str(p) for p in ws.case_roots()],
        "hub": str(ws.hub),
        "project": ws.project,
        "mode": W.mode_label(ws),
        "readonly": ws.readonly,
        "exists": {"data": ws.hub_data.is_dir(),
                   "reports": (not (ws.hub_only and ws.project is None)
                               and ws.reports.is_dir())},
        "locked_by": holder.as_dict() if holder else None,
    })
    if not ws.hub_data.is_dir():
        env.warn("empty_workspace",
                 "у просторі ще немає теки data — це новий простір")
    from nyshporka import migrate

    migrate.nag(env, ws.hub)
    return env


# ── корені справ ─────────────────────────────────────────────────────────────
class RootArgs(BaseModel):
    path: str = Field(description="тека зі сканами: справа або контейнер справ")


# `agent=False`: оголошення кореня розширює зону, у якій застосунок читає диск.
# Це рішення людини про власний архів, а не крок конвеєра; агент може порадити,
# але не зробити.
@op("roots.list", summary="Де застосунок шукає справи", private=True,
    when="де застосунок шукає справи")
def roots_list(_: NoArgs) -> Envelope:
    """Перелік місць, звідки беруться справи, — з оголошеного, а не з наявного.

    🔴 Різниця не косметична. Перелік «що зараз існує» мовчки губить корінь на
    від'єднаному диску: людина бачить порожнє місце рівно там, де їй потрібна
    причина, чому справи зникли з переліків, — і читає це як поламку. Тому
    оголошене показуємо завжди, а недосяжне позначаємо.
    """
    from nyshporka.core.workspace import WorkspaceError, workspace

    try:
        ws = workspace()
    except WorkspaceError as exc:
        return fail(str(exc))
    rows = [{"path": str(ws.raw), "kind": "space", "gone": not ws.raw.is_dir()}]
    rows += [{"path": str(p), "kind": "declared", "gone": not p.is_dir()}
             for p in ws.extra_case_roots]
    env = ok({"roots": rows, "declared": len(ws.extra_case_roots)})
    gone = [r["path"] for r in rows if r["gone"]]
    if gone:
        env.warn("root_gone",
                 f"цих тек зараз немає на місці: {', '.join(str(g) for g in gone)} — "
                 f"справи звідти зникнуть із переліків до наступної збірки")
    return env


@op("roots.add", summary="Оголосити теку зі сканами поза простором",
    args=RootArgs, mutates=True,
    when="скани лежать поза простором — оголосити їхню теку")
def roots_add(a: RootArgs) -> Envelope:
    """Обхід бачитиме теку там, ДЕ вона лежить. Файли не переносяться.

    ⚠ Шифра тут, на відміну від заведення справи, не потрібна: контейнер із
    десятками книг справою не є, і дати йому шифру означало б оголосити їх усі
    однією справою.
    """
    from nyshporka.core.workspace import WorkspaceError, add_case_root

    try:
        root = add_case_root(a.path)
    except WorkspaceError as exc:
        return fail(str(exc))
    env = ok({"path": str(root)})
    env.warn("rebuild_needed",
             "теку оголошено, але в переліках справи звідти з'являться після "
             "перезбірки реєстру")
    env.suggest("cases.build", "зібрати реєстр, щоб побачити справи з нового кореня")
    return env


@op("roots.remove", summary="Зняти оголошений корінь; файли лишаються",
    args=RootArgs, mutates=True,
    tier="rare")
def roots_remove(a: RootArgs) -> Envelope:
    """Зникає лише видимість. Скани лишаються на місці — жодного файлу не чіпаємо.

    🔴 Зворотна дія обов'язкова саме тому, що пряма робиться одним рухом і легко
    помиляється: не та тека, тимчасовий диск, флешка колеги. Доки зняти корінь
    було нічим, єдиним виходом лишалось правити маркер простору руками.
    """
    from nyshporka.core.workspace import WorkspaceError, remove_case_root

    try:
        gone = remove_case_root(a.path)
    except WorkspaceError as exc:
        return fail(str(exc))
    if not gone:
        return fail(f"такого кореня не оголошено: {a.path}")
    env = ok({"path": a.path})
    env.warn("rebuild_needed",
             "файли не чіпались; справи з цієї теки зникнуть із реєстру після "
             "перезбірки")
    env.suggest("cases.build", "перезібрати реєстр без цього кореня")
    return env


# ── дашборд головної ─────────────────────────────────────────────────────────
class PulseArgs(BaseModel):
    history_days: int = Field(default=365, ge=0, le=3650,
                              description="скільки днів історії віддати; 0 — усю")
    backfill: bool = Field(
        default=True,
        description="добудувати минуле з міток на диску, якщо журнал порожній")


# 🔴 `agent=False`. Це розкладка одного екрана, а не окреме знання: усе, що
# вона зводить, агент уже дістає точнішими операціями (`cases.list`,
# `runs.list`, `search.state`, `pages.status`). Другий tool із тими самими
# числами в іншій формі лише з'їдав би місце в переліку, який модель мусить
# дочитати до кінця, і додавав би привід звітувати зведенням замість знаменника.
@op("home.pulse", summary="Стан дослідження одним зрізом: реєстр, канон, "
                          "читання, пошук, історія",
    args=PulseArgs,
    scope="mixed",
    when="стан дослідження одним зрізом: реєстр, канон, читання, пошук")
def home_pulse(a: PulseArgs) -> Envelope:
    """Усе, що показує головна, — одним викликом.

    🔴 Одна операція, а не сім із браузера. Кожна з них самостійно перевіряє
    свіжість реєстру й читає ті самі бази, тож сім викликів означали б сім
    перевірок і — головне — сім різних зрізів на одному екрані: реєстр міг
    перезібратись між першим і сьомим запитом, і плитки почали б суперечити
    одна одній, не давши читачеві жодного натяку, котрій вірити.

    🔴 Блоки гейтяться активними секціями. Вимкнена частина застосунку не
    рахується й не приходить порожньою: нуль прочитаних сторінок у просторі, де
    читання вимкнено, — це не «нічого не прочитано», а «питання не стояло», і
    дашборд не має права видавати одне за інше.

    🔴 Останній зріз — одразу, свіжий — у фоні. Холодний зріз великого
    простору — це 82 тис. `stat` і 1 859 прочитаних файлів прогонів, 10 с
    (замір 17.10.2026, простір із 12 803 прогонами), і стільки ж після кожного перезапуску
    консолі. Тепер відповідь — останній знімок (з пам'яті, а після
    перезапуску — з диска) з `refreshing: true`, і головна сама перепитує,
    доки не прийде свіжий. Перший зріз на новій машині рахується чесно.
    """
    import time

    if not PULSE_SNAPSHOT:
        return _pulse_compute(a)
    from nyshporka.core import projects as P

    # 🔴 Проєкт — у ключі: файл знімка лежить у Майстерні, а блок канону в ньому
    # проєктний, і без цього два проєкти показували б пульс одне одного.
    key = f"{P.tag()}|{a.model_dump_json()}"
    now = time.monotonic()
    hit = _PULSE_MEM.get(key)
    if hit is None:
        snap = _pulse_from_disk(key)
        if snap is not None:
            hit = _PULSE_MEM[key] = (now - _PULSE_TTL, snap)
    if hit is not None:
        at, env = hit
        stale = now - at >= _PULSE_TTL
        bg = f"pulse|{P.tag()}"
        if stale:
            _in_background(bg, lambda: _pulse_now(a, key))
        busy = stale or bg in _REFRESHING
        if isinstance(env.data, dict):
            env.data["refreshing"] = busy
        return env
    return _pulse_now(a, key)


#: Знімок головної вмикає лише жива консоль (`daemon.serve`): тестам і
#: разовим викликам потрібен свіжий зріз щоразу.
PULSE_SNAPSHOT = False
#: Скільки секунд зріз головної вважається свіжим.
_PULSE_TTL = 15.0
_PULSE_MEM: dict[str, tuple[float, Envelope]] = {}


def _pulse_file() -> Path:
    from nyshporka.core.workspace import workspace

    return workspace().derived / "home_pulse.json"


def _pulse_from_disk(key: str) -> Envelope | None:
    """Останній зріз із диска — тієї самої версії й з тими самими аргументами."""
    import json

    from nyshporka import __version__

    try:
        got = json.loads(_pulse_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(got, dict) or got.get("version") != __version__ or got.get("key") != key:
        return None
    raw = got.get("env") or {}
    if not raw.get("ok") or not isinstance(raw.get("data"), dict):
        return None
    env = ok(raw["data"])
    for w in raw.get("warnings") or []:
        env.warn(str(w.get("code", "")), str(w.get("text", "")), str(w.get("level", "")))
    for n in raw.get("next") or []:
        env.suggest(str(n.get("op", "")), str(n.get("why", "")), str(n.get("level", "")),
                    n.get("args"))
    return env


def _pulse_now(a: PulseArgs, key: str) -> Envelope:
    """Порахувати зріз наново, покласти в пам'ять і на диск."""
    import json
    import time

    from nyshporka import __version__

    env = _pulse_compute(a)
    if env.ok:
        if isinstance(env.data, dict):
            env.data["refreshing"] = False
        _PULSE_MEM[key] = (time.monotonic(), env)
        with contextlib.suppress(OSError, TypeError, ValueError):
            f = _pulse_file()
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({"version": __version__, "key": key, "env": env.as_dict()},
                                    ensure_ascii=False, default=str), encoding="utf-8")
    return env


def _pulse_compute(a: PulseArgs) -> Envelope:
    """Сам зріз головної — без кешу (його кладе `_pulse_now`)."""
    from nyshporka.core import history, pulse
    from nyshporka.core.workspace import WorkspaceError, workspace

    try:
        ws = workspace()
    except WorkspaceError as exc:
        return fail(str(exc))
    on = set(ws.sections)

    data: dict[str, Any] = {
        "workspace": {"root": str(ws.root), "name": ws.name,
                      "origin": ws.origin},
        # Огляд проєкту малюється інакше, ніж Огляд Майстерні.
        "project": ws.project,
        "sections": {"active": sorted(on), "preset": ws.preset or ""},
        "pulse": pulse.snapshot(),
    }
    env = ok(data)

    registry = _pulse_registry(env)
    data["registry"] = registry
    # 🔴 Канон і профіль — шар проєкту. У чистій Майстерні їх немає: блок
    # мовчить (`None`), а не валить увесь Огляд відмовою «вкажіть проєкт» і не
    # показує стару базу роду, що лишилась у корені з часів до Майстерні
    # (обидва — на живому просторі 22.10.2026).
    pure_hub = ws.hub_only and ws.project is None
    data["canon"] = None if pure_hub else _pulse_canon(env)
    from nyshporka import migrate

    migrate.nag(env, ws.hub)
    data["profile"] = None if pure_hub else _pulse_profile(env)
    data["agent"] = _pulse_agent(ws.root)
    # Перелік прогонів — один на зріз: його питають і читання, і пошук, а
    # кожне питання — це обхід кореня прогонів заради штампа кешу.
    runs = None
    if on & {"htr", "research"}:
        from nyshporka import htr_store

        try:
            runs = htr_store.list_cases()
        except Exception:
            runs = None      # `_pulse_reading` спитає сам і назве причину
    data["reading"] = _pulse_reading(env, runs) if "htr" in on else None
    data["search"] = (_pulse_search([str(r["name"]) for r in runs] if runs is not None
                                    else None)
                      if "research" in on else None)
    data["eye"] = _pulse_eye(registry, env) if "research" in on else None
    data["jobs"] = _pulse_jobs()
    # 🔴 Перевірки машини в зрізі НЕМАЄ — по неї головна ходить окремо
    # (`home.machine`), уже намалювавши дашборд. Доктор запускає інтерпретатор
    # рушіїв з torch з десяток разів: на великому просторі це 12 с із 14 холодного зрізу,
    # і стільки ж знову щоп'ять хвилин, коли спливає кеш. Усі ці секунди
    # людина дивилась на сірі смуги заради одного рядка чекліста, який до
    # того ж прихований, коли все зелене. `pending`, а не `ok: False`: «ще не
    # перевірено» не має права виглядати як «машина не готова».
    data["machine"] = {"pending": True}

    # 🔴 Журнал поповнюється тут, а не в диспетчері мутацій: зріз щойно
    # порахований, тож рядок коштує нуль додаткових запитів. Умова —
    # пульс зрушив із часу останнього спостереження: без неї файл ріс би на
    # кожне відкриття вкладки, а графік перетворився б на пряму з тисячі
    # однакових точок.
    data["history"] = _pulse_history(data, history, a)
    return env


#: Один огляд машини за раз. Дві вкладки, відкриті поспіль, інакше запустили б
#: два доктори паралельно — удвічі більше процесів torch на тому самому
#: питанні; другий запит чекає першого й бере вже покладене в кеш.
_MACHINE_GATE = threading.Lock()


@op("home.machine", summary="Чи ця машина готова читати рукопис — крок чекліста головної",
    tier="rare")
def home_machine(_: NoArgs) -> Envelope:
    """Крок «Машина читає рукопис» — окремо від зрізу `home.pulse`.

    🔴 Окремо, бо це єдина частина головної, що коштує секунди (доктор питає
    інтерпретатор рушіїв), а показує вона один рядок. Доки вона сиділа в зрізі,
    дашборд чекав на неї цілком. Тепер екран малюється одразу, а цей рядок
    доїжджає, коли готовий; кеш на процес (`_pulse_machine`) лишається тим
    самим, тож теплий виклик коштує мілісекунди.

    `agent=False` з тієї ж причини, що й у `home.pulse`: агентові це питання
    точніше відповідає `setup.check`.
    """
    with _MACHINE_GATE:
        return ok(_pulse_machine())


def _pulse_registry(env: Envelope) -> dict[str, Any]:
    """Зведення реєстру + чесний стан «його ще не збирали»."""
    from nyshporka.cases import db

    try:
        s = db.stats()
    except Exception:
        # 🔴 `built: False`, а не нулі. «0 справ» читається як перевірений
        # результат і закриває питання; «реєстру ще немає» — як робота, яку
        # треба зробити, і поруч із ним у конверті стоїть, чим саме.
        env.warn("no_registry_yet",
                 "реєстру справ ще немає — зведення нема з чого показати")
        env.stale_because(["реєстр ще не збирали"], fix="nysh cases build")
        env.suggest("cases.build", "зібрати реєстр справ")
        return {"built": False}
    out: dict[str, Any] = {"built": True, **s}
    try:
        meta = db.index_meta()
        out["at"] = meta.get("built", "")
    except Exception:
        out["at"] = ""
    try:
        st = db.staleness()
    except Exception:
        st = {}
    if st.get("stale"):
        env.stale_because(st.get("reasons") or [], fix="nysh cases build")
    return out


def _pulse_canon(env: Envelope) -> dict[str, Any]:
    from nyshporka.storage import canon_stats

    try:
        canon = canon_stats.summary()
    except Exception as exc:
        return {"present": False, "why": f"{type(exc).__name__}: {exc}"}
    if not canon.get("present"):
        # ⚠ Банера нема: у свіжому просторі канону ще немає, і попередження
        # висіло б угорі дашборда постійно й на другий день перестало б
        # читатись разом із тими, що поруч. Секція каже це на місці, там, де
        # число мало б стояти.
        return canon
    # Картки правлять файлами, а дашборд читає базу, зібрану з них. Картка,
    # новіша за базу, означає, що числа нижче — вчорашні.
    try:
        from nyshporka.core.workspace import workspace

        cards = workspace().canonical
        db = canon_stats.canon_db()
        newest = max((p.stat().st_mtime for p in cards.rglob("*.md")), default=0.0)
        if newest > db.stat().st_mtime:
            # Попередження, а не `stale_because`: застарілість конверта вже
            # зайнята реєстром справ, і друга її перетерла б.
            env.warn("canon_stale", "картки канону правлено після збірки бази роду — "
                                    "числа роду нижче вчорашні")
            env.suggest("canon.index", "перебудувати базу роду з карток")
            canon["stale"] = True
    except OSError:
        pass
    # ⚠ Недоведений факт виглядає в дереві так само, як доведений, тож про
    # частку без цитат мусить сказати конверт, а не лише дрібний рядок на
    # плитці: інакше вона роками лишається непоміченою.
    uncited = int(canon.get("facts_uncited") or 0)
    if uncited:
        env.warn("facts_uncited",
                 f"{uncited} фактів канону не мають жодної цитати — "
                 f"у дереві вони виглядають так само, як доведені")
    return canon


def _pulse_profile(_env: Envelope) -> dict[str, Any]:
    """Чий рід шукаємо — для кроку онбордингу на головній.

    ⚠ Банера тут БІЛЬШЕ НЕМАЄ. Він казав про відсутній профіль угорі екрана, а
    крок чекліста каже те саме на місці — і, на відміну від банера, з кнопкою.
    Два повідомлення про одне читаються як дві різні проблеми, і людина шукає
    другу.
    """
    from nyshporka.core.profile import ProfileError, active
    from nyshporka.core.workspace import WorkspaceError

    try:
        p = active()
    except (ProfileError, WorkspaceError) as exc:
        return {"present": False, "why": str(exc)}
    return {"present": True, "name": p.name, "display": p.display,
            "paradigm": p.paradigm_id, "stems": p.stems,
            "roots": [r for r, _ in p.roots],
            "spellings": len(p.all_spellings())}


def _pulse_agent(root: Path) -> dict[str, Any]:
    """Чи підключено помічника — для першої картки й кроку чекліста.

    🔴 Основний режим роботи — з помічником (Claude, Codex): консоль показує
    зроблене, а веде дослідження він. Свіжа установка цього не казала ніде, і
    людина дивилась на порожній екран, не знаючи, що далі (відеоурок,
    16.10.2026). Ознака — скіли, покладені `nysh skills install`: у теці
    користувача, у cwd сервера чи в корені простору.
    """
    from nyshporka import skills as S

    got = S.installed(root)
    return {"connected": bool(got), "where": [str(p) for p, _ in got],
            "codex": S.codex_present()}


#: Скільки секунд вірити попередній перевірці машини. Вона імпортує torch і
#: ходить на диск — платити цим за кожне відкриття головної не можна, а
#: змінюється вона від встановлення драйвера, не щохвилини.
_MACHINE_TTL = 300.0
_MACHINE: dict[str, Any] = {"at": 0.0, "data": None}
#: Перевірка з диска старіша за це — не показується й рахується наново.
_MACHINE_DISK_MAX = 7 * 24 * 3600.0
_REFRESHING: set[str] = set()
_REFRESH_LOCK = threading.Lock()


def _in_background(key: str, fn: Any) -> None:
    """Перерахувати у фоні, один раз на ключ: друга вкладка не запускає другого."""
    with _REFRESH_LOCK:
        if key in _REFRESHING:
            return
        _REFRESHING.add(key)

    def run() -> None:
        try:
            fn()
        except Exception:  # фон: наступне відкриття спробує знову
            pass
        finally:
            with _REFRESH_LOCK:
                _REFRESHING.discard(key)

    # Контекст — з собою: фон рахує пульс того проєкту, з якого прийшов запит.
    ctx = contextvars.copy_context()
    threading.Thread(target=ctx.run, args=(run,), name=f"nysh-refresh-{key}",
                     daemon=True).start()


def _machine_file() -> Path:
    from nyshporka.core.workspace import workspace

    return workspace().derived / "home_machine.json"


def _pulse_machine() -> dict[str, Any]:
    """Чи ця машина готова читати рукопис — коротко, для кроку чекліста.

    🔴 Останнє відоме — одразу, свіже — у фоні. `doctor.run()` питає
    інтерпретатор рушіїв десятком окремих процесів (~1 с кожен): на просторі
    з рушіями це 14 с на кожне відкриття «Огляду» після старту консолі й
    щоп'ять хвилин (замір 17.10.2026). Відповідь змінюється від встановлення
    драйвера чи рушія, тож показати перевірку п'ятихвилинної давності й тихо
    оновити — чесно, а чекати її — ні. Результат лягає й на диск: перезапуск
    консолі теж не платить знову.
    """
    import time

    now = time.monotonic()
    if _MACHINE["data"] is not None:
        if now - _MACHINE["at"] < _MACHINE_TTL:
            return cast("dict[str, Any]", _MACHINE["data"])
        # Поза живою консоллю (CLI, тести) — як було: застаріле рахується наново.
        if not PULSE_SNAPSHOT:
            return _check_machine()
        _in_background("machine", _check_machine)
        return cast("dict[str, Any]", _MACHINE["data"])
    disk = _machine_from_disk() if PULSE_SNAPSHOT else None
    if disk is not None:
        _MACHINE.update(at=now - _MACHINE_TTL, data=disk)
        _in_background("machine", _check_machine)
        return disk
    return _check_machine()


def _machine_from_disk() -> dict[str, Any] | None:
    import json
    import time

    from nyshporka import __version__

    try:
        got = json.loads(_machine_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if (not isinstance(got, dict) or got.get("version") != __version__
            or time.time() - float(got.get("at") or 0) > _MACHINE_DISK_MAX):
        return None
    data = got.get("data")
    return data if isinstance(data, dict) else None


def _check_machine() -> dict[str, Any]:
    """Сама перевірка машини — те, що кешують `_pulse_machine` і диск."""
    import json
    import time

    from nyshporka import __version__

    now = time.monotonic()
    try:
        from nyshporka.setup.doctor import ENGINES, run

        checks = list(run())
    except Exception as exc:
        return {"ok": False, "why": f"{type(exc).__name__}: {exc}"}
    # ⚠ Профіль сюди НЕ входить: у чекліста він окремий крок. Порахований
    # двічі, він показував би той самий недолік у двох рядках — а другий рядок
    # читається як друга проблема, і людина шукає її окремо.
    checks = [c for c in checks if not c.name.startswith("Профіль")]
    worst = ("fail" if any(c.level == "fail" for c in checks)
             else "warn" if any(c.level == "warn" for c in checks) else "ok")
    # 🔴 «Готова» — коли нічого не зламано, а не коли все зелене. Жовтий пункт
    # («про новішу версію не питали») ставив ⚠ на «Машина читає рукопис» тій
    # машині, яка щойно читала справу; подробиці лишаються в «Перевірці».
    # Крім рушіїв: без них читання не запуститься, і ✅ у чеклісті суперечило
    # «Перевірці машини» поруч (прохід консолі 22.10.2026).
    no_engines = [c.name for c in checks if c.name == ENGINES and c.level != "ok"]
    out = {"ok": True, "level": worst, "ready": worst != "fail" and not no_engines,
           "bad": [c.name for c in checks if c.level == "fail"] + no_engines}
    _MACHINE.update(at=now, data=out)
    if not PULSE_SNAPSHOT:
        return out
    with contextlib.suppress(OSError):
        f = _machine_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"version": __version__, "at": time.time(), "data": out},
                                ensure_ascii=False), encoding="utf-8")
    return out


def _pulse_reading(env: Envelope,
                   runs: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Прогони: скільки, чим, як швидко — і скільки різних сторінок прочитано."""
    from nyshporka import htr_store

    if runs is None:
        try:
            runs = htr_store.list_cases()
        except Exception as exc:
            return {"ok": False, "why": f"{type(exc).__name__}: {exc}"}
    orphans = sum(1 for r in runs if not r.get("case_key"))
    by_engine: dict[str, int] = {}
    by_model: dict[str, int] = {}
    for r in runs:
        for eid in r.get("engine_ids") or []:
            by_engine[str(eid)] = by_engine.get(str(eid), 0) + 1
        model = str(r.get("model") or "")
        if model:
            by_model[model] = by_model.get(model, 0) + 1
    speeds = [float(r["sec_median"]) for r in runs
              if isinstance(r.get("sec_median"), int | float)]
    if orphans:
        env.warn("orphan_runs",
                 f"{orphans} прогонів без справи — їхнього тексту не видно "
                 f"на жодному екрані про справу")
    return {
        "ok": True,
        "runs": len(runs),
        # 🔴 `unique_pages`, а не сума `pages_done`: два голоси проходять ТІ
        # самі аркуші, тож сума показала б удвічі більше прочитаного на кожній
        # справі, гнаній обома, — знаменник, більший за наявне.
        "pages": htr_store.unique_pages(runs),
        "orphans": orphans,
        "by_engine": _tally(by_engine),
        "by_model": _tally(by_model),
        "sec_median": round(sorted(speeds)[len(speeds) // 2], 2) if speeds else None,
        "last": _last_runs(runs[:5]),
    }


def _last_runs(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Останні прогони для «Огляду» — зі станом і знаменником.

    🔴 Без стану спинений прогін на «Огляді» виглядав так само, як дочитаний:
    шифра, сторінки, модель, час (холодний прохід 07.10.2026).
    """
    from nyshporka import htr_store

    last = [dict(r) for r in rows]
    htr_store.mark_run_states(last)
    return [{"name": r.get("name"), "shifra": r.get("shifra"),
             "case_key": r.get("case_key"), "case_dir": r.get("case_dir"),
             "pages": r.get("pages_done"), "frames": r.get("frames"),
             "state": r.get("state"), "model": r.get("model"),
             "updated": r.get("updated")} for r in last]


#: Стан індексу для «Огляду»: останній порахований і коли.
_SEARCH_PULSE: dict[str, Any] = {"at": 0.0, "data": None}
#: Скільки секунд показувати порахований стан індексу без перерахунку у фоні.
_SEARCH_PULSE_TTL = 60.0


def _pulse_search(runs: list[str] | None = None) -> dict[str, Any]:
    """Стан індексу для «Огляду»: останній відомий одразу, свіжий — у фоні.

    🔴 Рахунок обходить штамп кожного прогону (12 тис. `stat` на великому
    просторі — секунди), а показує одне число. Перелік прогонів, переданий
    явно (`runs`), рахується одразу: так його питають тести й `search.state`.
    """
    import time

    if runs is not None:
        return _count_search(runs)
    now = time.monotonic()
    cached = _SEARCH_PULSE["data"]
    if cached is not None:
        if now - _SEARCH_PULSE["at"] >= _SEARCH_PULSE_TTL:
            def refresh() -> None:
                got = _count_search(None)
                if got.get("ok"):
                    _SEARCH_PULSE.update(at=time.monotonic(), data=got)
            _in_background("search", refresh)
        return cast("dict[str, Any]", cached)
    got = _count_search(None)
    if got.get("ok"):
        _SEARCH_PULSE.update(at=now, data=got)
    return got


def _count_search(runs: list[str] | None = None) -> dict[str, Any]:
    """Індекс пошуку для «Огляду» — той самий, що на екрані «Пошук».

    🔴 Тут рахувався старий погонний індекс, а пошук іде текстовим стором:
    «Огляд» писав «індекс 87 / 4860», крок «Зібрати індекс» лишався червоним
    назавжди, бо кнопка збирає стор (`search.state` виправили раніше, сюди
    виправлення не дійшло).
    """
    from nyshporka.search import decode as D
    from nyshporka.search import store as ST

    try:
        if ST.exists():
            if runs is None:
                from nyshporka import htr_store

                runs = [str(c["name"]) for c in htr_store.list_cases()]
            stale = ST.stale_count(runs)
            return {"ok": True, "runs": len(runs), "indexed": len(runs) - stale,
                    "stale": stale, "backend": "store"}
        return {"ok": True, **D.stats(runs), "backend": "decode"}
    except Exception as exc:
        return {"ok": False, "why": f"{type(exc).__name__}: {exc}"}


def _pulse_eye(registry: dict[str, Any], env: Envelope) -> dict[str, Any]:
    """Облік ока: скільки аркушів у сховищі й скільки з них дійшло до реєстру.

    🔴 Два числа, а не одне. Сховище рахує всі замітки на диску; реєстр —
    лише ті, чию справу він упізнав. Різниця це не похибка округлення, а
    занесені аркуші, яких не покаже жоден екран про справу: облік зроблено,
    роботу зроблено, а знайти її можна тільки грепом по файлах.
    """
    from nyshporka.pagestore import store

    try:
        got = store.totals()
    except Exception as exc:
        return {"built": False, "why": f"{type(exc).__name__}: {exc}"}
    out: dict[str, Any] = {
        "built": True,
        "pages": got["pages"], "pages_full": got["full"],
        "files": got["files"], "records": got["records"],
        "by_status": got["by_status"],
    }
    if registry.get("built"):
        out["cases"] = registry.get("eye_cases")
        out["in_registry"] = registry.get("eye_pages")
        out["hits_open"] = registry.get("fuzzy_hits_open")
        out["no_fuzzy"] = registry.get("fuzzy_none")
        lost = got["pages"] - int(registry.get("eye_pages") or 0)
        if lost > 0:
            env.warn("notes_off_registry",
                     f"{lost} занесених аркушів стоять на справах, яких реєстр "
                     f"не знає — на екранах про справу їх не видно")
    return out


def _pulse_jobs() -> dict[str, Any]:
    """Черга робіт — лише коли застосунок піднято.

    ⚠ Порожній список у командному рядку означав би «нічого не запущено», тоді
    як черги там немає взагалі: довга робота йде синхронно й друкує прогрес
    сама. Тому тут `running: None`, а не нуль.
    """
    from nyshporka.runtime import current_bus

    bus = current_bus()
    if bus is None:
        return {"queue": False}
    jobs = [j.as_dict() for j in bus.jobs()]
    live = [j for j in jobs if j.get("state") in ("running", "queued")]
    return {"queue": True, "running": len(live), "total": len(jobs),
            "failed": sum(1 for j in jobs if j.get("state") == "error"),
            "last": jobs[-6:]}


def _pulse_history(data: dict[str, Any], history: Any,
                   a: PulseArgs) -> list[dict[str, Any]]:
    reg = data.get("registry") or {}
    canon = data.get("canon") or {}
    reading = data.get("reading") or {}
    eye = data.get("eye") or {}
    rows: list[dict[str, Any]] = history.read()
    if not rows and a.backfill:
        # Разово: без цього графік починався б у день, коли модуль з'явився, —
        # тобто нове вміння показувало б порожнечу саме тому, що воно нове.
        try:
            history.backfill()
            rows = history.read()
        except Exception:
            rows = []
    if reg.get("built"):
        # 🔴 Пишемо безумовно, а відсіює однакове сам журнал — за числами.
        # Спокуса звірятися тут із пульсом є, але пульс б'є й на операціях, які
        # жодного з цих чисел не міняють (перейменували справу, зняли вердикт),
        # тож він дав би точку там, де на графіку нічого не зрушило. Числа —
        # єдиний чесний привід поставити крапку на кривій про числа.
        # 🔴 Кожне поле журналу має рівно одне джерело — те саме, з якого його
        # бере бекфіл. Інакше крива падає на 33 тисячі сторінок у день, коли
        # почались живі спостереження, і виглядає це не як зміна лінійки, а як
        # утрачена робота. Тому `htr_pages` тут із прогонів (`unique_pages`), а
        # не з реєстру, а `pages_noted` — зі сховища, а не з його розкладки по
        # справах. Числа реєстру лишаються на плитках, де вони й означають
        # рівно те, що написано.
        snap = {
            "cases": reg.get("cases"), "frames": reg.get("frames"),
            "ordered": reg.get("ordered"),
            "htr_pages": reading.get("pages"),
            "htr_none": reg.get("htr_none"),
            "no_fuzzy": reg.get("fuzzy_none"),
            "hits_open": reg.get("fuzzy_hits_open"),
            "pages_noted": eye.get("pages"),
            "runs": reading.get("runs"),
            "canon_persons": canon.get("persons"),
            "canon_facts": canon.get("facts"),
            "canon_sources": canon.get("sources"),
        }
        if history.record(snap, by="home.pulse"):
            rows = history.read()
    if a.history_days:
        import time as _t

        cutoff = _t.strftime("%Y-%m-%d",
                             _t.localtime(_t.time() - a.history_days * 86400))
        rows = [r for r in rows if str(r.get("at") or "")[:10] >= cutoff]
    return rows


def _tally(got: dict[str, int]) -> list[dict[str, Any]]:
    return [{"code": k, "n": n}
            for k, n in sorted(got.items(), key=lambda x: (-x[1], x[0]))]


# ── джерела ──────────────────────────────────────────────────────────────────
def _registry() -> Registry:
    """Реєстр джерел, прив'язаний до простору (там кеші й зібрані каталоги)."""
    from nyshporka.core.workspace import WorkspaceError, workspace
    from nyshporka.sources import load

    try:
        root = workspace().hub
    except WorkspaceError:
        # Без простору мережеві джерела працюють обмежено (кешу немає), але
        # реєстр мусить збиратись: інакше `sources.list` мовчав би про них.
        root = None
    return load(root)


def _source(source_id: str) -> Source:
    from nyshporka.sources.base import SourceError

    reg = _registry()
    src = reg.get(source_id)
    if src is None:
        known = ", ".join(s.id for s in reg.all())
        raise SourceError(f"джерела {source_id!r} немає. Є: {known}")
    return src


def _catalog_basis(src: Any) -> dict[str, Any]:
    """На чому це джерело шукає — і чи є на чому взагалі.

    🔴 Стан каталогу мусить бути видимим до пошуку, а не після. «Нічого не
    знайшлось» у джерелі без каталогу і «нічого не знайшлось» у зрізі на дев'ять
    тисяч справ — це різні відповіді, і друга закриває напрям, якого ніхто не
    перевіряв. Доти перелік джерел казав лише, що джерело існує.

    ⚠ Метод береться через `getattr`: `Source` — це `Protocol`, а не базовий
    клас, тож дефолту успадкувати нізвідки. Джерело без каталогу (локальна тека)
    чесно віддає `kind: "none"` і `rows: None` — не нуль.
    """
    fn = getattr(src, "catalog_source", None)
    searchable = "search" in getattr(src, "caps", ())
    out: dict[str, Any] = {"searchable": searchable, "kind": "none",
                           "taken": "", "rows": None, "scope": "", "fix": "",
                           # Без каталогу шукає живим запитом сайту, а не
                           # відмовляє — тож «нема на чому» про нього неправда.
                           "live": bool(getattr(src, "live_fallback", False)),
                           # Каталог збирається кнопкою (`catalog.crawl`): обхід
                           # є, а файла від автора списку не треба.
                           "crawlable": (hasattr(src, "crawl")
                                         and not hasattr(src, "import_list"))}
    if fn is None:
        return out
    try:
        kind, info = fn()
    except Exception as exc:
        out["fix"] = f"каталог не читається: {type(exc).__name__}: {exc}"
        return out
    out["kind"] = kind
    out["taken"] = str(info.get("taken") or "")
    # Обхід спинили чи він обірвався — каталог неповний (`base.crawl_complete`).
    out["partial"] = info.get("complete") is False
    rows = info.get("rows")
    out["rows"] = int(rows) if isinstance(rows, int) else None
    regions = info.get("regions") or []
    if regions:
        out["scope"] = ", ".join(str(x) for x in regions)
    elif info.get("scope"):
        # Джерело без каталогу на диску теж має межі: покажчик накриває свій
        # перелік архівів, і поза ним його нуль нічого не означає.
        out["scope"] = str(info["scope"])
    if kind == "none" and searchable:
        # Порада мусить бути виконуваною. Обхід збирається однією командою, і
        # саме її бракувало тому, хто діставав `source_unavailable` після
        # одинадцяти секунд очікування.
        out["fix"] = f"nysh crawl {src.id}"
    return out


@op("sources.list", summary="Звідки можна брати матеріал", section="material",
    skill="where-to-dig",
    when="звідки можна брати матеріал і що доводить нуль у джерелі")
def sources_list(_: NoArgs) -> Envelope:
    from nyshporka.sources.base import about_of

    reg = _registry()
    rows: list[dict[str, Any]] = []
    undeclared: list[str] = []
    for s in reg.all():
        about = about_of(s)
        if about is None:
            undeclared.append(s.id)
        rows.append({"id": s.id, "label": s.label, "caps": sorted(s.caps),
                     "catalog": _catalog_basis(s),
                     # Іменна база загальним пошуком не питається — лише
                     # `--source`. Без позначки агент, що йде за переліком
                     # джерел, чекав би її в загальному `find`.
                     "explicit_only": bool(getattr(s, "explicit_only", False)),
                     # 🔴 Про що джерело, де його межі й що доводить його нуль.
                     # Доти маршрут складався з таблиці класів у тексті, і
                     # джерело без картки випадало з нього мовчки.
                     "about": about.as_dict() if about else None})
    env = ok({"sources": rows, "shown": len(rows),
              # 🔴 Скільки джерел уміють шукати й скільки з них мають на чому.
              # Друге число і є знаменником кожного нуля на цьому екрані.
              "searchable": sum(1 for r in rows if r["catalog"]["searchable"]),
              "with_catalog": sum(1 for r in rows
                                  if r["catalog"]["searchable"]
                                  and r["catalog"]["kind"] != "none"),
              # Джерела без самоопису не ховаються, а називаються: у плані вони
              # стоять рядком «без опису — перевірити руками».
              "undeclared": undeclared})
    if undeclared:
        env.warn("source_undeclared",
                 "джерела без самоопису — межі й сенс нуля невідомі, перевірити "
                 "руками: " + ", ".join(undeclared))
    # ⚠ Джерело без обходу тут більше не попереджає. Це не втрата: сам перелік
    # і є відповіддю на питання «де шукали» — у рядку такого джерела стоїть і
    # «шукати нема на чому», і команда, якою це лікується, поіменно. Жовтий
    # рядок згори повторював те саме іншими словами й горів при кожному
    # відкритті екрана; попередження, яке горить завжди, перестають читати —
    # разом із тим єдиним, що означає зіпсований нуль.
    for name, why in reg.broken:
        # Зламаний плагін називається поіменно: «мого архіву немає в списку»
        # інакше не має пояснення, і причину шукатимуть у своїх налаштуваннях.
        env.warn("broken_source", f"джерело «{name}» не завантажилось: {why}")
    return env


class LookArgs(BaseModel):
    path: str = Field(description="тека зі сканами, PDF або тека з PDF")


@op("material.look", summary="Що це за матеріал: скільки кадрів, одна справа чи багато",
    args=LookArgs, private=True,
    skill="take-delivery",
    when="що це за матеріал у теці: скільки кадрів, одна справа чи багато")
def material_look(a: LookArgs) -> Envelope:
    from nyshporka.sources.local import LocalSource, inspect

    shape = inspect(a.path)
    data = {"kind": shape.kind, "path": str(shape.path), "usable": shape.usable,
            "explain": shape.explain(), "images": shape.images,
            "pdfs": shape.pdfs, "pages": shape.pages,
            "cases": [{"ref": c.ref, "label": c.label, "frames": c.frames}
                      for c in shape.cases]}
    env = ok(data)
    if shape.kind == "cases":
        # 🔴 Це не помилка й не успіх: тека містить багато справ. Мовчазне
        # «усе гаразд» призвело б до прогону на нуль сторінок.
        env.warn("many_cases",
                 f"це не одна справа, а {len(shape.cases)} — оберіть потрібну")
        return env
    if not shape.usable:
        env.warn("not_usable", shape.explain())
        return env
    m = LocalSource().manifest(str(shape.path))
    data["frames"] = m.frames
    data["bytes"] = m.bytes_estimate
    return env


class CatalogSearchArgs(BaseModel):
    q: str = Field(description="назва села, прізвище чи слово із заголовка справи; "
                               "для іменної бази — «прізвище [ім'я [по батькові]]»")
    source: str = Field(default="", description=(
        "одне джерело; порожньо = усі, що вміють шукати, КРІМ іменних баз "
        "(`explicit_only`, напр. `martyrolog`) — ті лише явно"))
    limit: int = Field(default=30, ge=1, le=200)
    by_address: bool = Field(
        default=True,
        description="якщо запит ЦІЛКОМ є шифрою («127-1078-1662»), відповідати "
                    "про цю справу, а не шукати її текстом заголовка")


def _address_answer(a: CatalogSearchArgs, addr: Any) -> Envelope | None:
    """Відповідь про КОНКРЕТНУ справу — коли запит є її адресою.

    🔴 Пошук по тексту заголовка на шифру не відповідає ніколи: три числа
    поспіль не трапляються в жодному заголовку, тож «127-1078-1662» давало
    рівний нуль. Гірше: нуль давала й «ДАВіО-172-4-112» — рядок, який сам
    застосунок друкує в кожному хіті як адресу справи. Показане не можна було
    набрати назад.

    Щаблі йдуть від найточнішого до найглухішого: бібліотека (справа може вже
    лежати на диску) → реєстр опису (заголовок, роки, аркуші) → каталоги, які
    вміють шукати за шифрою.

    🔴 Тут безархівна шифра — законне питання, хоч у сховищі сторінок вона
    відмова: пошук нічого не пише, тож неоднозначність для нього це відповідь
    («ось два кандидати»), а не ризик дописати аркуші в чужу справу.

    `None` — не знайшлось нічого, і тоді запит іде звичайним текстовим
    маршрутом. Інакше рядок, який лише СХОЖИЙ на шифру (дата «1858-03-14»),
    діставав би замість пошуку відповідь «такої справи немає».
    """
    from nyshporka.library import find_by_address, load_library
    from nyshporka.pagestore import store
    from nyshporka.sources.base import CaseFinder, SourceError, supports

    hits: list[dict[str, Any]] = []
    searched: list[str] = []
    basis: list[dict[str, Any]] = []
    unavailable: list[dict[str, str]] = []

    # ── щабель 1: те, що вже лежить на цій машині ────────────────────────────
    local: list[dict[str, Any]] = []
    store_failed: list[str] = []
    try:
        found = find_by_address(addr)
        searched.append("library")
        basis.append({"source": "library", "kind": "локальна бібліотека",
                      "rows": len(load_library())})
    except Exception as exc:
        found = []
        unavailable.append({"source": "library", "why": f"{type(exc).__name__}: {exc}"})
    for e in found:
        row = {"key": e.get("key") or "", "shifra": e.get("shifra") or "",
               "title": e.get("title") or "", "path": e.get("path") or "",
               "frames": e.get("frames"), "noted": 0, "records": 0}
        try:
            ref = store.resolve_case(str(e.get("key") or ""))
            cf = store.load_case(ref)
            if cf is not None:
                row["noted"] = len(cf.pages)
                row["records"] = len(cf.records)
        except Exception as exc:
            # Сховище не критичне для відповіді про адресу — але й «0» тут
            # неправда: облік не прочитався, тож «невідомо», а не «не дивились».
            row["noted"] = row["records"] = None
            store_failed.append(f"{row['key'] or row['shifra']}: {exc}")
        local.append(row)
        hits.append({"source": "library", "ref": row["path"] or row["key"],
                     "title": row["title"], "years": "", "place": "",
                     "shifra": row["shifra"], "frames": row["frames"],
                     "acquirable": False, "note": "уже на цій машині", "url": "",
                     "repo": e.get("repo") or "", "archive": e.get("repo") or "",
                     "fond": str(e.get("fond") or "")})

    # ── щабель 2: реєстр опису ──────────────────────────────────────────────
    registry: dict[str, Any] | None = None
    try:
        from nyshporka.fonds import registry as R

        fonds = [f for f in R.discover_fonds()
                 if str(f.get("fond")) == addr.fond
                 and (not addr.repo or f.get("repo") == addr.repo)]
    except Exception as exc:
        fonds = []
        unavailable.append({"source": "registry", "why": f"{type(exc).__name__}: {exc}"})
    if not fonds:
        # 🔴 Не нуль, а «не питали»: реєстру цього фонду на машині немає, і
        # мовчазний нуль тут читався б як «такої справи не існує».
        unavailable.append({
            "source": f"registry:{addr.repo or '?'}-{addr.fond}",
            "why": f"реєстру опису ф.{addr.fond} на цій машині немає — узяти з "
                   f"Супряги: nysh registry pull --repo {addr.repo or '<архів>'} "
                   f"--fond {addr.fond}; або зібрати: nysh registry build"})
    for f in fonds:
        searched.append(f"registry:{f['id']}")
        try:
            # ⚠ Не `row`: тим іменем вище названо рядок БІБЛІОТЕКИ (:650), і
            # спільне ім'я на дві різні структури — це не лише плутанина в
            # читанні, а й розбіжність типів, на якій падала перевірка.
            reg_row, path = R.registry_row(f["repo"], f["fond"], addr.opys, addr.spr, "")
        except Exception as exc:
            unavailable.append({"source": f"registry:{f['id']}",
                                "why": f"{type(exc).__name__}: {exc}"})
            continue
        basis.append({"source": f"registry:{f['id']}", "kind": "реєстр опису",
                      "taken": _mtime_day(path)})
        if reg_row is None:
            continue
        registry = {"fond_id": f["id"], "label": f.get("label") or "",
                    "row": reg_row, "registry": str(path)}
        # ⚠ Імена полів беруться з реєстру, а не вгадуються: роки лежать двома
        # колонками, а адреса — трьома різними (дзеркало, Commons, покажчик).
        y1 = str(reg_row.get("year_from") or "")
        y2 = str(reg_row.get("year_to") or "")
        years = y1 if y1 == y2 else "-".join(x for x in (y1, y2) if x)
        url = str(reg_row.get("archium_url") or reg_row.get("commons_url")
                  or reg_row.get("site_url") or reg_row.get("duck_url") or "")
        hits.append({"source": f"registry:{f['id']}", "ref": f"case:{addr.as_text()}",
                     "title": str(reg_row.get("title") or ""),
                     "years": years, "place": str(reg_row.get("cat_place") or ""),
                     "shifra": addr.as_text(),
                     "frames": R.expected_frames(reg_row) or None,
                     "acquirable": bool(url), "note": "рядок опису", "url": url,
                     "repo": f["repo"], "archive": f["repo"], "fond": addr.fond})

    # ── щабель 3: каталоги, які вміють по шифрі ─────────────────────────────
    reg = _registry()
    picked = [reg.get(a.source)] if a.source else list(reg.all())
    for src in picked:
        if src is None:
            continue
        if not a.source and getattr(src, "explicit_only", False):
            # Іменна база про справи за шифрою не знає й загальним пошуком не
            # питається — її відсутність тут не прогалина знаменника.
            continue
        if not supports(src, "address"):
            # 🔴 Названо причину, а не пропущено мовчки. Покажчик шукає живим
            # запитом лише по назві справи, тож спитати його про шифру нічим —
            # і його нуль не є нулем про цю справу.
            if supports(src, "search"):
                unavailable.append({
                    "source": src.id,
                    "why": "шукає лише за текстом заголовка — за шифрою його "
                           "спитати нічим"})
            continue
        if not isinstance(src, CaseFinder):
            # Джерело заявило `address`, а методу не має. Мовчазний пропуск
            # зробив би його нуль невидимим, а виклик — впав би `AttributeError`
            # посеред пошуку; тут воно просто називається невідповіддю.
            unavailable.append({
                "source": src.id,
                "why": "заявляє пошук за шифрою, але не вміє його виконати — "
                       "це вада джерела, а не відповідь про справу"})
            continue
        try:
            got = src.find_case(addr.fond, addr.opys, addr.spr, repo=addr.repo)
        except SourceError as exc:
            unavailable.append({"source": src.id, "why": str(exc)})
            continue
        except Exception as exc:
            unavailable.append({"source": src.id, "why": f"{type(exc).__name__}: {exc}"})
            continue
        searched.append(src.id)
        hits.extend({"source": h.source, "ref": h.ref, "title": h.title,
                     "years": h.years, "place": h.place, "shifra": h.shifra,
                     "frames": h.frames, "acquirable": h.acquirable,
                     "note": h.note, "url": h.url,
                     "repo": h.repo, "archive": h.archive, "fond": h.fond,
                     "page": h.page, "crop_url": h.crop_url}
                    for h in got)

    if not hits:
        return None

    shown = hits[:a.limit]
    env = ok({"q": a.q, "hits": shown, "fonds": _by_fond(shown),
              "address": {"query": a.q, "repo": addr.repo, "fond": addr.fond,
                          "opys": addr.opys, "spr": addr.spr,
                          "shifra": addr.as_text(),
                          "local": local, "registry": registry},
              "coverage": {"searched": searched, "unavailable": unavailable,
                           "basis": basis, "truncated": []}})
    # 🔴 Заборона вдавати, що прочесали каталоги. Маршрут інший, знаменник
    # інший — і сказати про це мусить сама відповідь, а не здогад читача.
    env.warn("address_route",
             f"«{a.q}» — адреса справи, тож шукали ЇЇ. Повнотекстового пошуку "
             f"по каталогах НЕ було; щоб текстом — додай --text")
    if store_failed:
        env.warn("pages_unreadable",
                 "облік переглянутого не прочитався, тож скільки аркушів уже "
                 "дивились — невідомо: " + " · ".join(store_failed))
    if local:
        env.suggest("pages.status", "що в цій справі вже дивились оком")
    if registry:
        env.suggest("fond.case", "повний розбір рядка опису: звідки заголовок, "
                                 "чи ріже дзеркало, чи відновлений номер")
    return env


def _mtime_day(path: Any) -> str:
    """Дата файла реєстру — частина знаменника: зріз старіє."""
    try:
        import datetime as _dt

        return _dt.date.fromtimestamp(Path(path).stat().st_mtime).isoformat()
    except Exception:
        return ""


@op("catalog.search", summary="Де взагалі є щось про моє село",
    args=CatalogSearchArgs, mutates=False, section="material",
    tier="core", skill="start-research",
    when="чи є справа, фонд, опис чи книга онлайн і де лежать кадри")
def catalog_search(a: CatalogSearchArgs) -> Envelope:
    """Пошук по каталогах джерел — архівних і друкованого: бібліотека Чтиво
    (книги, статті, збірники документів, краєзнавство; `--source chtyvo`).

    🔴 Нуль тут завжди зі знаменником. Джерело, яке не може шукати (каталог не
    зібрано, дерево не завантажене), не додає нуль до суми — воно потрапляє в
    `unavailable` з причиною й готовою командою. Інакше «0 знахідок у трьох
    архівах» означало б «дивились у трьох», хоча дивились в одному, і напрям
    пошуку закрився б висновком, якого ніхто не робив.
    """
    from nyshporka.library import parse_address
    from nyshporka.sources.base import SourceError, about_of, supports

    reg = _registry()
    picked = [reg.get(a.source)] if a.source else reg.with_cap("search")
    if a.source and picked[0] is None:
        return fail(f"джерела {a.source!r} немає")
    #: Джерела, які загальний пошук не питає (`explicit_only`): іменна база
    #: відповідає про ЛЮДЕЙ, і назва села, підставлена як прізвище, ловила б
    #: чужих. Вони не в знаменнику й не в нулях — лише названі тут.
    not_asked: list[dict[str, str]] = []
    if not a.source:
        not_asked = [{"source": s.id, "why": f"лише явно: --source {s.id}"}
                     for s in picked
                     if s is not None and getattr(s, "explicit_only", False)]
        picked = [s for s in picked if not getattr(s, "explicit_only", False)]
    # Адреса справи — інше питання, ніж слово із заголовка, і відповідь на нього
    # знають інші місця. Якщо там порожньо, запит іде текстом як і раніше: рядок
    # може бути лише СХОЖИЙ на шифру (дата «1858-03-14»), і відповідати на нього
    # «такої справи немає» означало б не шукати там, де просили.
    addr = parse_address(a.q) if a.by_address else None
    if addr is not None:
        answered = _address_answer(a, addr)
        if answered is not None:
            return answered
    if a.source and picked and picked[0] is not None and not supports(picked[0], "search"):
        # 🔴 Назване явно джерело без пошуку не питалось би взагалі, а відповідь
        # «знайдено 0 · шукали в: —» читалась би як нуль. Тут відмова з тим, що
        # джерело вміє (прогін 25.10.2026: `find "Cerkowna" --source skanoteka`).
        caps = ", ".join(sorted(getattr(picked[0], "caps", ()))) or "нічого"
        return fail(f"джерело «{a.source}» не вміє пошук за текстом (уміє: {caps}) — "
                    f"питати його нічим, і нуль тут не відповідь; шукати можна в: "
                    + ", ".join(s.id for s in reg.with_cap("search")))
    hits: list[dict[str, object]] = []
    searched: list[str] = []
    unavailable: list[dict[str, str]] = []
    #: Джерела, чия видача вперлась у власну стелю: їхній перелік неповний.
    truncated: list[dict[str, Any]] = []
    #: На чому саме шукали — вкладений зріз чи зібраний обходом, і від якої дати.
    basis: list[dict[str, Any]] = []
    #: Хто дав нуль і що саме цей нуль доводить.
    zeros: list[dict[str, str]] = []
    #: Джерела з каталогом, зібраним не до кінця (обхід спинили чи обірвався).
    partial: list[str] = []
    asked = [s for s in picked if s is not None and supports(s, "search")]
    answers = _ask_sources(asked, a.q, a.limit)
    stopped = False
    for src, got in zip(asked, answers, strict=True):
        if got is None:
            # Спинили раніше, ніж джерело відповіло. Це не нуль і не відмова
            # джерела — його просто не дочекались, і знаменник мусить це знати.
            stopped = True
            unavailable.append({"source": src.id,
                                "why": "пошук спинено раніше, ніж джерело відповіло"})
            continue
        found, exc = got
        if isinstance(exc, SourceError):
            unavailable.append({"source": src.id, "why": str(exc)})
            continue
        if exc is not None:  # мережа, розмітка, побитий кеш
            unavailable.append({"source": src.id, "why": f"{type(exc).__name__}: {exc}"})
            continue
        searched.append(src.id)
        # 🔴 Стеля видачі — це обрізка, а не результат. Джерело з пагінацією в
        # пошуку (Duck: 50 без продовження) віддає рівно стелю і на слові, під
        # яке підпадають тисячі справ; узятий за повний, такий перелік стає
        # знаменником негативу, якого ніхто не міряв.
        ceiling = int(getattr(src, "search_ceiling", 0) or 0)
        # Друга форма тієї самої вади: джерело саме каже, що видача неповна
        # (`sources.base.Hits`), — стеля в нього не стала, а залежить від
        # сторінок і відсіву (аудит 29.09.2026).
        cut = str(getattr(found, "truncated", "") or "")
        if cut:
            truncated.append({"source": src.id, "ceiling": ceiling or len(found),
                              "why": cut})
        elif ceiling and len(found) >= ceiling:
            truncated.append({"source": src.id, "ceiling": ceiling})
        # 🔴 Чим саме шукали — частина знаменника. Вкладений зріз каталогу
        # старіє: «не знайшлось» у ньому означає «не було на дату зрізу», а не
        # «не існує», і без дати ці два висновки не відрізнити. Саме тому дата
        # їде в `basis` — його показують до пошуку, коли на нього ще дивляться.
        entry: dict[str, Any] = {"source": src.id, "kind": "не задекларовано",
                                 "taken": "", "rows": None, "regions": None}
        note = getattr(src, "catalog_source", None)
        if callable(note):
            kind, meta = note()
            if kind == "bundled":
                entry.update(kind="вкладений зріз", taken=str(meta.get("taken") or ""),
                             rows=meta.get("rows"), regions=meta.get("regions") or None)
            elif kind == "workspace":
                # 🔴 Дата, обсяг і регіони власного обходу — теж знаменник. Гілка
                # писала самий лише вид, і дзеркало плівок із кешованими деревами
                # губило рівно той перелік регіонів, яким обмежено його нуль.
                entry.update(kind="зібраний на місці", taken=str(meta.get("taken") or ""),
                             rows=meta.get("rows"), regions=meta.get("regions") or None)
                if meta.get("complete") is False:
                    entry["partial"] = True
                    partial.append(src.id)
            elif kind == "live":
                # Обсяг живої бази — теж знаменник, коли джерело його знає; для
                # іменної бази — ще й по архівах (`by_archive`), бо покриття
                # нерівне, і нуль у різних архівах доводить різне.
                entry.update(kind="живий запит", rows=meta.get("rows"))
                if meta.get("by_archive"):
                    entry["by_archive"] = dict(meta["by_archive"])
            else:
                # Каталогу немає, а джерело все одно шукало: ARCHIUM без зрізу йде
                # живим пошуком сайту. Мовчання про це ховало, на чому стоїть нуль.
                entry.update(kind="без каталогу — живий запит")
        about = about_of(src)
        # 🔴 Тип нуля — поруч із його знаменником. «Шукали в назвах альбомів» і
        # «шукали в тексті книг» дають однаковий 0, а доводять різне.
        entry.update(match=list(about.match_on) if about else None,
                     match_how=about.match_how if about else None,
                     zero_means=about.zero_means if about else None)
        basis.append(entry)
        if not found:
            zeros.append({"source": src.id,
                          "means": about.zero_means if about
                          else "джерело не задекларувало, що доводить його нуль"})
        hits.extend({"source": h.source, "ref": h.ref, "title": h.title,
                     "years": h.years, "place": h.place, "shifra": h.shifra,
                     "frames": h.frames, "acquirable": h.acquirable,
                     "note": h.note, "url": h.url,
                     "repo": h.repo, "archive": h.archive, "fond": h.fond,
                     "page": h.page, "crop_url": h.crop_url}
                    for h in found)
    shown = _interleave(hits)[:a.limit]
    env = ok({"q": a.q, "hits": shown, "fonds": _by_fond(shown),
              "coverage": {"searched": searched, "unavailable": unavailable,
                           "basis": basis, "truncated": truncated,
                           "zeros": zeros, "not_asked": not_asked}})
    if addr is not None:
        # Запит читається як шифра, але такої справи не знайшлось ні в
        # бібліотеці, ні в реєстрі опису, ні в каталогах, які вміють по шифрі.
        # Сказати це прямо дешевше, ніж лишити читача гадати, чому пошук
        # «за номером справи» повернувся з текстовим знаменником.
        env.warn("address_not_found",
                 f"«{a.q}» схоже на шифру, але такої справи немає ні в "
                 f"бібліотеці, ні в реєстрі опису — шукали текстом")
    if stopped:
        env.data["stopped"] = True
        env.warn("catalog_stopped",
                 "пошук спинено: джерела, що не встигли відповісти, не опитано — "
                 "їхнього нуля тут немає", level=ALERT)
    if partial:
        # 🔴 Неповний каталог — та сама вада, що обрізана видача: перелік і нуль
        # із нього нічого не доводять про те, чого обхід не дійшов.
        env.warn("partial_catalog",
                 "каталог зібрано не до кінця (обхід спинили чи він обірвався): "
                 + ", ".join(partial) + " — знахідки звідти неповні, а нуль нічого "
                 "не доводить; «Оновити каталог» докінчить обхід", level=ALERT)
    labels = {s.id: getattr(s, "label", "") or s.id for s in asked}
    _warn_once(env, hits=hits, searched=searched,
               unavailable=unavailable, truncated=truncated, labels=labels)
    env.data["coverage"]["labels"] = labels
    return env


def _interleave(hits: list[dict[str, object]]) -> list[dict[str, object]]:
    """Знахідки джерел по черзі, у межах джерела — як віддало.

    🔴 Доти видача йшла джерело за джерелом і різалась на стелі: на «Меджибіж»
    23 радянські книги ДРАЦС ДАХмО займали верх, метрики XVIII ст. ЦДІАК — низ, а
    Duck Inspector із 50 знахідками не потрапив у перші 40 жодним рядком
    (прохід новачка 23.10.2026).
    """
    groups: dict[object, list[dict[str, object]]] = {}
    for h in hits:
        groups.setdefault(h.get("source"), []).append(h)
    out: list[dict[str, object]] = []
    queues = list(groups.values())
    while queues:
        for q in queues:
            out.append(q.pop(0))
        queues = [q for q in queues if q]
    return out


#: Скільки секунд пошук чекає на найповільніше джерело, перш ніж віддати решту.
SEARCH_DEADLINE_S = 90.0


def _ask_sources(srcs: list[Any], q: str,
                 limit: int) -> list[tuple[Any, BaseException | None] | None]:
    """Спитати всі джерела ОДНОЧАСНО; відповіді — у порядку `srcs`.

    🔴 Поспіль пошук тривав суму всіх джерел: 55 с на «Липовеньке», з них 38 —
    Internet Archive, який навмисно ходить чергою (три запити на три секунди
    на всю машину), і 14 — перше читання дерев плівок FS. Разом він триває
    стільки, скільки найповільніше джерело, а черги до сайтів лишаються
    своїми: обмежувач запитів міжпроцесний, файловим замком, тож потоки його
    не обходять.

    🔴 Порядок відповіді — порядок джерел, а не порядок, у якому вони
    відповіли. Видача ріжеться стелею `limit`, і інакше той самий запит давав
    би різні знахідки залежно від того, чий сервер сьогодні швидший.

    ⚠ Кожне джерело — у власній копії контексту: простір, приймач поступу й
    знімки переліків живуть у контекстних змінних, а голий потік їх не бачить.
    Поступ звітує лише цей потік, бо приймач черги чекає саме його.

    `None` у відповіді — джерело, якого не дочекались, бо пошук спинили.
    """
    import concurrent.futures as cf
    import contextvars
    import time

    from nyshporka.core import progress as P
    from nyshporka.sources.base import SourceError

    if not srcs:
        return []
    t0 = time.monotonic()
    out: list[tuple[Any, BaseException | None] | None] = [None] * len(srcs)
    pool = cf.ThreadPoolExecutor(max_workers=len(srcs),
                                 thread_name_prefix="catalog-search")
    futs = {pool.submit(contextvars.copy_context().run, s.search, q, limit=limit): i
            for i, s in enumerate(srcs)}
    pending = set(futs)
    try:
        while pending:
            done, pending = cf.wait(pending, timeout=0.5,
                                    return_when=cf.FIRST_COMPLETED)
            for f in done:
                exc = f.exception()
                out[futs[f]] = (None, exc) if exc is not None else (f.result(), None)
            if pending:
                # Хто ще не відповів — поіменно: «7 із 9» без імен не каже,
                # чого саме чекаємо, і хвилина Internet Archive виглядає як
                # зависання всього пошуку.
                waiting = sorted(str(getattr(srcs[futs[f]], "label", "") or srcs[futs[f]].id)
                                 for f in pending)
                P.report(len(srcs) - len(pending), len(srcs),
                         "чекаємо: " + ", ".join(waiting))
                if P.stopped():
                    break
                if time.monotonic() - t0 > SEARCH_DEADLINE_S:
                    # 🔴 Лежачий хост (Cloudflare 522 на ridni.org 25.10.2026) тримав
                    # увесь пошук хвилинами без жодного рядка виводу. Не дочекане
                    # джерело — «не відповіло», а не нуль: воно йде в `unavailable`.
                    for f in pending:
                        i = futs[f]
                        out[i] = (None, SourceError(
                            f"не відповіло за {SEARCH_DEADLINE_S:.0f} с — пошук його не "
                            f"дочекався; його нуля тут немає"))
                    break
    finally:
        # Не чекати недоопитаних: спинене джерело доробить у фоні, і його
        # відповідь просто нікуди не піде.
        pool.shutdown(wait=False, cancel_futures=True)
    return out


# `agent=False`, як у `search.sweep`: черга живе в процесі застосунку, а агент
# має той самий пошук синхронно — `catalog.search`.
@op("catalog.sweep", summary="Де взагалі є щось про моє село — робота в черзі",
    args=CatalogSearchArgs, mutates=False, long=True, section="material",
    tier="rare")
def catalog_sweep(a: CatalogSearchArgs) -> Envelope:
    """Той самий пошук по каталогах, але роботою з поступом по джерелах.

    🔴 Навіщо друга операція. Пошук триває стільки, скільки найповільніше
    джерело, а Internet Archive ходить чергою до archive.org — пів хвилини й
    довше. Синхронний запит усі ці секунди показував «Хвилинку…», і відрізнити
    повільне джерело від зависання було нічим. Робота каже, кого ще чекаємо, і
    її можна спинити.

    ⚠ Тіло — той самий `catalog_search`: дві реалізації одного пошуку давали б
    різні відповіді залежно від того, звідки спитали.
    """
    return catalog_search(a)


class CrawlArgs(BaseModel):
    source: str = Field(description="id джерела, чий каталог зібрати обходом")
    fresh: bool = Field(default=False, description="почати наново, а не продовжити")


class _CrawlStopped(Exception):
    """Обхід спинено між кроками — після того, як джерело записало свій стан."""


@op("catalog.crawl", summary="Зібрати каталог джерела — робота в черзі",
    args=CrawlArgs, mutates=True, long=True, section="material",
    skill="start-research",
    when="зібрати каталог справ джерела, по якому потім шукає nysh find")
def catalog_crawl(a: CrawlArgs) -> Envelope:
    """Зібрати каталог обходом сайту — те саме, що `nysh crawl`, але кнопкою.

    🔴 Доти перелік джерел казав людині з браузера «обходу немає — пошук
    недоступний» і показував команду терміналу. Набирати її нема куди, тож
    джерело лишалось сліпим назавжди — рівно для того, хто терміналом не
    користується.

    🔴 Спинити можна, і це безпечно: джерело кличе приймач поступу ПІСЛЯ того,
    як записало пройдений фонд чи опис, тож зупинка з приймача не рве
    недописаний рядок. Наступний запуск продовжує з місця зупинки.

    ⚠ Каталог, що приходить файлом від автора списку (`import_list`), кнопкою
    не збирається: файл лежить у людини, а не на сайті.
    """
    from nyshporka.core import progress as P
    from nyshporka.sources.base import SourceError
    from nyshporka.sources.http import HttpError, explain

    src = _registry().get(a.source)
    if src is None:
        return fail(f"джерела {a.source!r} немає")
    if hasattr(src, "import_list"):
        return fail(f"каталог «{src.label}» не обходиться, а кладеться файлом від "
                    f"автора списку: `nysh crawl {src.id} --from <файл>`")
    if not hasattr(src, "crawl"):
        return fail(f"джерело «{src.label}» обходу не потребує — шукає одразу")

    def tick(done: int = 0, total: int = 0, note: str = "", unit: str = "",
             **_: Any) -> None:
        P.report(done, total, " · ".join(x for x in (unit, note) if x))
        if P.stopped():
            raise _CrawlStopped

    try:
        stats = src.crawl(None, on_progress=tick, resume=not a.fresh)
    except _CrawlStopped:
        env = ok({"source": src.id, "stopped": True})
        env.warn("crawl_stopped",
                 "обхід спинено — каталог зібрано не до кінця; «Оновити каталог» "
                 "докінчить його", level=ALERT)
        return env
    except SourceError as exc:
        return fail(str(exc))
    except HttpError as exc:
        return fail(explain(exc))
    env = ok({"source": src.id, **stats})
    if stats.get("short"):
        # Неповний опис — частина відповіді: без цього рядка каталог виглядав
        # би повним, і нуль пошуку по ньому читався б як «справи немає».
        env.warn("crawl_short",
                 f"описів, що віддали менше справ, ніж обіцяє сам сайт: "
                 f"{stats['short']}; наступне «Оновити каталог» перечитає лише їх",
                 level=ALERT)
    return env


def _by_fond(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Знахідки, зведені у фонди — те, про що насправді приймають рішення.

    🔴 Пошук по каталогах не самоціль, а перший крок циклу: знайти фонд за
    словом → оцінити, чи він вартий уваги → зібрати його реєстр. Список
    окремих справ другого кроку не витримує: три томи одного фонду й три
    випадкові збіги з трьох різних архівів виглядають однаково, а звідки саме
    прийшла знахідка, доводиться вичитувати з шифри очима.

    Роки беруться з самих знахідок і чесно означають «у знайденому», а не «у
    фонді»: межі фонду знає його картка (`catalog.fond`), і вигадувати їх тут
    із випадкової вибірки означало б назвати фонд вужчим, ніж він є.
    """
    out: dict[tuple[str, str, str], dict[str, Any]] = {}
    for h in hits:
        repo = str(h.get("repo") or "")
        archive = str(h.get("archive") or "")
        fond = str(h.get("fond") or "")
        if not fond:
            # Джерело, яке не знає фондів (дзеркало плівок адресує плівки), —
            # не привід вигадати йому фонд: такий рядок просто не бере участі
            # в оцінці, і це видно з того, що сума по фондах менша за видачу.
            continue
        # 🔴 Архів у ключі, а не лише фонд. Номери фондів між архівами
        # колізують, і два невідомі паку архіви з фондом 118 злилися б в один
        # рядок — вагу однієї знахідки приписало б іншій.
        row = out.setdefault((repo, archive, fond), {
            "repo": repo, "archive": archive, "fond": fond, "hits": 0,
            # Чим підписати рядок: наш код, якщо архів нам відомий, інакше — як
            # його зве покажчик. Порожньо лишається лише там, де назви не дав
            # ніхто, і тоді це справді «невідомо», а не стерте нами.
            "label": repo or archive,
            "sources": [], "years": [], "sample": str(h.get("title") or "")[:120]})
        row["hits"] += 1
        src = str(h.get("source") or "")
        if src and src not in row["sources"]:
            row["sources"].append(src)
        for part in str(h.get("years") or "").replace("—", "-").split("-"):
            digits = "".join(c for c in part if c.isdigit())
            if len(digits) == 4:
                row["years"].append(int(digits))
    rows = []
    for row in out.values():
        years = row.pop("years")
        row["year_from"] = min(years) if years else None
        row["year_to"] = max(years) if years else None
        rows.append(row)
    rows.sort(key=lambda r: (-int(r["hits"]), r["label"], r["fond"]))
    return rows


def _warn_once(env: Envelope, *, hits: list[dict[str, object]],
               searched: list[str], unavailable: list[dict[str, str]],
               truncated: list[dict[str, Any]],
               labels: dict[str, str] | None = None) -> None:
    """Одне попередження на пошук — і тільки там, де знаменник пошкоджено.

    🔴 Чому не по попередженню на джерело. Раніше кожне джерело з вкладеним
    зрізом додавало своє «шукали у зрізі від такої дати», і звичайний пошук
    двома джерелами відкривався трьома жовтими рядками щоразу — при тому, що
    ті самі дати стоять у переліку джерел просто нижче, з обсягом і станом
    кожного. Попередження, яке горить завжди, перестають читати; разом із ним
    перестають читати й те єдине, що означає зіпсований нуль.

    Лишається рівно чотири приводи, і кожен змінює висновок, а не оформлення:

    - шукати не було де взагалі — нуль не означає нічого;
    - видача вперлась у стелю джерела — перелік неповний, і негатив по ньому
      неможливий;
    - джерело відпало, і при цьому не знайшлось нічого — нуль без частини
      знаменника. Коли знахідки є, той самий факт лишається в `coverage`:
      він більше не міняє відповіді, тож не варте жовтого рядка;
    - повний нуль — і тоді текст називає, що доводить нуль кожного джерела.
      «Немає в назвах альбомів на дату списку» і «немає на перших сторінках
      PDF» у лічильнику однакові, а у звіті мусять звучати по-різному.
    """
    parts: list[str] = []
    code = ""
    if not searched:
        code = "no_denominator"
        parts.append("жодне джерело не змогло шукати — цей нуль нічого не означає")
    if truncated:
        code = code or "search_truncated"
        name = (labels or {}).get
        where = "; ".join(
            f"{name(t['source'], t['source'])} "
            f"({t.get('why') or 'не більше ' + str(t['ceiling']) + ' знахідок'})"
            for t in truncated)
        # Порада про фонд — лише для обрізки за стелею: джерело, що саме
        # пояснило обрізку (`why`), уже сказало, як звузити, і «бери фонд
        # цілком» для бази осіб безглузде.
        own = all(t.get("why") for t in truncated)
        parts.append(f"видача обрізана — перелік неповний: {where}"
                     + ("" if own else ". Звузьте запит або візьміть фонд цілком"))
    if unavailable and not hits:
        code = code or "partial_denominator"
        where = "; ".join(f"{(labels or {}).get(u['source'], u['source'])}: {u['why']}"
                          for u in unavailable)
        parts.append(f"нуль неповний — не шукали в {where}")
    if searched and not hits:
        data = env.data if isinstance(env.data, dict) else {}
        zeros = (data.get("coverage") or {}).get("zeros") or []
        code = code or "zero_with_denominator"
        means = "; ".join(f"{z['source']}: {z['means']}" for z in zeros)
        parts.append(f"нуль у {len(searched)} джерелах, і кожен доводить своє — "
                     f"{means}")
    if parts:
        # Обрізана видача й нуль без частини знаменника міняють висновок —
        # це тривога. Повний нуль зі знаменником — відповідь, а не поламка.
        env.warn(code, " · ".join(parts),
                 ALERT if code != "zero_with_denominator" else NOTE)


class FondCardArgs(BaseModel):
    repo: str = Field(description="код архіву: DAHMO, CDIAK, ДАХмО…")
    fond: str = Field(description="номер фонду")


# ⚠ `agent=False` навмисно: перелік tool'ів тримається під стелею, і картка
# фонду належить до тієї ж родини, що `fond.list` і `registry.*`, — усі вони
# живуть у застосунку й командному рядку, а не в переліку агента.
@op("catalog.fond", summary="Що це за фонд і чи варто збирати його реєстр",
    args=FondCardArgs, mutates=False, section="material",
    skill="keep-fond",
    when="що це за фонд і чи варто збирати його реєстр опису")
def catalog_fond(a: FondCardArgs) -> Envelope:
    """Картка фонду з зовнішнього покажчика плюс наш власний стан по ньому.

    🔴 Ця операція — пропущена ланка циклу. Пошук по каталогах відповідає «де
    взагалі щось є» і віддає окремі справи; збирання реєстру опису коштує
    десятків хвилин під лімітом сервісу. Між ними стояло рішення «чи вартий
    цей фонд того, щоб його збирати», і приймали його наосліп: назви фонду
    видача не несе, меж років не знає, скільки в ньому описів — теж, а чи не
    зібрано його в нас уже — питали в іншому місці й іншими словами.

    Тут обидві половини відповіді разом: що це за фонд у покажчику (назва,
    роки, описи) і що по ньому є в нас (реєстр, скільки справ, скільки вже на
    диску). Порожня друга половина — не помилка, а найчастіша причина сюди
    зайти: фонд бачать уперше.
    """
    from nyshporka.archives import active
    from nyshporka.sources.base import SourceError

    pack = active()
    raw = str(a.repo or "").strip()
    # Сюди приходить і наш код («DAHMO»), і той, яким архів зве покажчик
    # («ДАЖО») — саме він стоїть у знахідці, коли архіву немає в паку. Спершу
    # пробуємо перекласти чужий на наш: інакше той самий архів, названий двома
    # способами, дав би дві різні відповіді про те, що в нас уже є.
    repo = pack.repo_for_code("duck", raw) or pack.canon_repo(raw)
    codes = pack.codes_for(repo, "duck")
    # ⚠ Невідомий паку архів не є глухим кутом: у покажчику 43 архіви, і його
    # власний код можна передати сюди як є. Мовчазна відмова тут закрила б
    # рівно той випадок, заради якого зведений покажчик і додано, — «архів,
    # якого ми ще не знаємо».
    archive_code = codes[0] if codes else raw
    src = _registry().get("duck")
    card: dict[str, Any] = {}
    why = ""
    if src is None:
        why = "джерела «duck» немає в реєстрі"
    else:
        try:
            # Картку фонду вміє один покажчик, і протокол `Source` її не
            # оголошує навмисно: це не спільна можливість, а заглушок контракт
            # не приймає. Реєстр повертає джерело за id, тобто тип тут ширший
            # за те, що насправді прийшло.
            card = src.fond_card(archive_code, a.fond)  # type: ignore[attr-defined]
        except SourceError as exc:
            why = str(exc)
        except Exception as exc:  # мережа, розмітка
            why = f"{type(exc).__name__}: {exc}"
    ours = _our_fond(repo, a.fond)
    env = ok({"repo": repo, "fond": str(a.fond), "archive_code": archive_code,
              "card": card, "ours": ours})
    if why:
        # 🔴 Порожня картка мусить мати причину. Без неї «покажчик про цей фонд
        # не знає» і «покажчик не відповів» виглядають однаково — а це різниця
        # між «фонду немає» і «спитай ще раз».
        env.warn("card_unavailable", f"покажчик не дав картки: {why}")
    if not ours["has_registry"]:
        env.suggest("registry.plan",
                    "скільки коштуватиме зібрати опис цього фонду")
    return env


def _our_fond(repo: str, fond: str) -> dict[str, Any]:
    """Що по цьому фонду вже є в нас: реєстр, справи, кадри на диску.

    Друга половина оцінки, і без неї перша веде до подвійної роботи: фонд, що
    виглядає цікавим, регулярно виявляється вже зібраним.
    """
    out: dict[str, Any] = {"has_registry": False, "rows": 0, "on_disk": 0}
    try:
        from nyshporka.fonds import registry as R

        for f in R.discover_fonds():
            if not (str(f.get("fond")) == str(fond)
                    and str(f.get("repo", "")).upper() == str(repo).upper()):
                continue
            rows = R.load_rows(f["id"])
            s = R.summarize(rows, R.live_on_disk(f["repo"], f["fond"]))
            out.update(has_registry=True, id=f["id"], label=f.get("label", ""),
                       rows=s["rows"], on_disk=s["on_disk_live"],
                       todo=s["todo"])
            break
    except Exception as exc:  # реєстри недоступні — це не привід валити картку
        out["why"] = f"{type(exc).__name__}: {exc}"
    return out


class BrowseArgs(BaseModel):
    source: str = Field(description="id джерела (`sources.list`)")
    ref: str = Field(default="", description="вузол; порожньо = верхній рівень")


# `private=True`: з джерелом `local` `ref` — будь-яка тека диска, і відповідь
# розкриває її вміст.
@op("catalog.browse", summary="Що лежить у фонді, описі, теці", args=BrowseArgs,
    mutates=False, section="material", private=True,
    skill="start-research",
    when="погортати фонд, опис, теку дзеркала архіву")
def catalog_browse(a: BrowseArgs) -> Envelope:
    from nyshporka.sources.base import SourceError, need
    from nyshporka.sources.http import HttpError, explain

    try:
        src = _source(a.source)
        need(src, "browse")
        nodes = src.browse(a.ref or None)
    except SourceError as exc:
        return fail(str(exc))
    except HttpError as exc:
        return fail(explain(exc))
    return ok({"source": a.source, "ref": a.ref,
               "nodes": [{"ref": n.ref, "label": n.label, "kind": n.kind,
                          "frames": n.frames, "size": n.size} for n in nodes]})


class ManifestArgs(BaseModel):
    source: str = Field(description="id джерела")
    ref: str = Field(description="адреса справи чи плівки в цьому джерелі")


# `private=True`: як `catalog.browse` — з `local` читає будь-яку теку.
@op("catalog.manifest", summary="Що саме принесе завантаження — ДО того, як почалось",
    args=ManifestArgs, mutates=False, section="material", private=True,
    skill="start-research",
    when="що саме принесе завантаження — до того, як воно почалось")
def catalog_manifest(a: ManifestArgs) -> Envelope:
    from nyshporka.sources.base import SourceError, need
    from nyshporka.sources.http import HttpError, explain

    try:
        src = _source(a.source)
        need(src, "manifest")
        m = src.manifest(a.ref)
    except SourceError as exc:
        return fail(str(exc))
    except HttpError as exc:
        return fail(explain(exc))
    env = ok({"source": m.source, "ref": m.ref, "title": m.title,
              "frames": m.frames, "bytes_estimate": m.bytes_estimate,
              "sheets": [{"from": s.frm, "to": s.to, "label": s.label}
                         for s in m.sheets],
              "meta": {k: v for k, v in m.meta.items() if k != "files"}})
    if not m.sheets and m.meta.get("meta_rows"):
        # Підписи теки є, а поаркушевого покажчика немає — і це різні речі.
        env.warn("no_sheet_index",
                 "покажчика аркушів у цій плівці немає, лише підпис теки — "
                 "яке село на якому кадрі, звідси не видно")
    return env


# ── мої справи ───────────────────────────────────────────────────────────────
class CasesArgs(BaseModel):
    q: str = Field(default="", description="підрядок: шифра, назва, місце")
    repo: str = ""
    htr: str = Field(default="", description="none | partial | pysar | diak | both; "
                                             "read — прочитано хоч частково")
    year: str = Field(default="", description="рік або діапазон «1840-1860»")
    place: str = ""
    # ⚠ Прокинуто, бо `cases stats` радить `nysh cases list --kind unfiled` —
    # а фільтр був лише в дослідницькому CLI, тобто скопійована порада не
    # працювала. Шар даних (`db.query_rows`) `kind` приймав від початку.
    kind: str = Field(default="",
                      description="case | bundle | unfiled (матеріал без шифри)")
    private: bool = Field(default=False,
                          description="лише справи з позначкою private у паспорті")
    limit: int = Field(default=60, ge=1, le=500,
                       description="скільки рядків віддати; `page_size` сильніший")
    page: int = Field(default=0, ge=0, le=10_000, description="сторінка видачі")
    page_size: int = Field(default=0, ge=0, le=200,
                           description="розмір сторінки; 0 — узяти `limit`")
    searched: Literal["", "here", "not_here"] = Field(
        default="", description="here — лише прошукані цим проєктом, not_here — ще ні "
                                "(разом з htr: прочитані, але не прошукані тут)")


@op("cases.list", summary="Мої справи: що є, що прочитано, що прошукано",
    args=CasesArgs, mutates=False,
    tier="core", scope="mixed",
    when="що вже є в реєстрі справ: прочитано, прошукано, стан")
def cases_list(a: CasesArgs) -> Envelope:
    """Реєстр справ із застереженням про свіжість.

    🔴 Застереження — не косметика. Реєстр це зріз п'яти сховищ, і будь-який
    прогін робить його старим за хвилини. Застарілий зріз небезпечніший за
    відсутній: він виглядає як відповідь («декоду немає») там, де декод зробили
    годину тому, — і саме по ньому вирішують, що гнати далі.
    """
    from nyshporka.cases import db

    # 🔴 Знаменник рахується завжди, навіть коли сторінок не просили. Доти
    # видача казала лише «показано N», і 60 рядків із півтори тисячі виглядали
    # як уся відповідь — обрізаний список без знаменника нічим не кращий за
    # нуль без нього.
    size = a.page_size or a.limit
    # Слід пошуку — проєктний: «прошукано» означає «шукали ЦЕЙ рід». У чистій
    # Майстерні роду немає, і фільтр без нього відповідав би про нікого.
    here = _searched_here()
    if a.searched and here is None:
        return fail("«прошукано тут» — про рід проєкту: оберіть проєкт "
                    "(nysh --project <ім'я> або тека проєкту)")
    keys = sorted(here) if here is not None and a.searched else None
    try:
        rows, total = db.query_page(page=a.page, page_size=size, q=a.q,
                                    repo=a.repo, htr=a.htr, year=a.year,
                                    place=a.place, kind=a.kind, private=a.private,
                                    keys_in=keys if a.searched == "here" else None,
                                    keys_out=keys if a.searched == "not_here" else None)
    except FileNotFoundError:
        # 🔴 «Реєстру ще немає» — це нормальний стан щойно створеного простору,
        # а не поламка. Відмова тут була першим, що бачив новачок, відкривши
        # «Мої справи»: червоне «Не вийшло» замість порожнього переліку. Гірше
        # того, екран на відмові не малювався взагалі — разом із кнопкою 🔄,
        # якою це й лікується, тобто вихід зникав саме тоді, коли був потрібен.
        # `shown`/`total` — `None`, а не `0`: нуль тут означав би «перевірили,
        # справ немає», тоді як реєстру просто не збирали.
        env = ok({"cases": [], "shown": None, "total": None, "registry": False,
                  "page": a.page, "page_size": size, "pages": 0})
        env.warn("no_registry_yet",
                 "реєстру справ ще немає — його збирають після того, як у "
                 "просторі з'явиться перша справа")
        env.stale_because(["реєстр ще не збирали"], fix="nysh cases build")
        return env
    except Exception as exc:
        return fail(f"реєстр справ недоступний ({type(exc).__name__}: {exc})"
                    ).suggest("cases.build", "зібрати реєстр справ")
    pages = (total + size - 1) // size if size else 0
    _bundle_subdirs(rows)
    if here is not None:
        for r in rows:
            r["searched_here"] = here.get(r.get("key") or "")
    by = _searched_by()
    for r in rows:
        r["searched_by"] = by.get(r.get("key") or "", {})
    try:
        counts = db.kind_counts()
    except Exception:
        counts = {}
    env = ok({"cases": rows, "shown": len(rows), "total": total,
              "page": a.page, "page_size": size, "pages": pages,
              "counts": counts, "registry": True})
    if a.page and a.page >= pages:
        env.warn("page_past_end",
                 f"сторінки {a.page + 1} немає: сторінок під цим фільтром — {pages}")
    try:
        st = db.staleness()
    except Exception:
        st = {}
    if st.get("stale"):
        env.stale_because(st.get("reasons") or [], fix="nysh cases build")
    return env


def _searched_here() -> dict[str, str] | None:
    """Ключ → дата останнього свіпу цього проєкту; `None` — проєкту немає."""
    from nyshporka.core import projects as P
    from nyshporka.core import workspace as W
    from nyshporka.search import trace

    if P.current_id(W.workspace()) is None:
        return None
    return trace.searched()


def _searched_by() -> dict[str, dict[str, str]]:
    """Ключ → {проєкт: дата свіпу} по всіх проєктах; без простору — порожньо."""
    from nyshporka.core import projects as P
    from nyshporka.core import workspace as W

    try:
        return P.searched_by(W.workspace())
    except Exception:  # слід — зріз для показу, а не умова видачі
        return {}


#: Чим підписано рядок теки без шифри, коли паспорт про неї мовчить.
_NO_SHIFRA_PREFIX = "без шифри"


def _case_roots_rel() -> set[str]:
    """Корені справ відносно простору: їх цілими не відкладають."""
    import os

    from nyshporka import library as L
    from nyshporka.core.workspace import workspace

    out = {"data/raw"}
    try:
        for r in workspace().case_roots():
            rel = os.path.relpath(r, L.case_base()).replace("\\", "/")
            if not rel.startswith(".."):
                out.add(rel)
    except Exception:
        pass
    return out


def _intake_root(path: str, roots: set[str]) -> str:
    """Найглибший корінь справ, під яким лежить тека, або порожньо."""
    under = [r for r in roots if path.startswith(r + "/")]
    return max(under, key=len) if under else ""


def _intake_group(path: str, roots: set[str]) -> str:
    """Група нової теки — перша тека під коренем справ: «звідки цей матеріал».

    🔴 Не найближча батьківська тека. Нею групувались би лише випуски одного
    року газети, а «звідки» (`bov` — «Бессарабские областные ведомости») так і
    розсипалось би десятком груп по одній теці.
    """
    root = _intake_root(path, roots)
    if not root:
        return path.rsplit("/", 1)[0] if "/" in path else path
    return f"{root}/{path[len(root) + 1:].split('/', 1)[0]}"


def _intake_label(group: str, roots: set[str]) -> str:
    """Підпис групи без кореня справ: «bov», а не «data/raw/bov»."""
    root = _intake_root(group, roots)
    return group[len(root) + 1:] if root and root == "data/raw" else group


@op("intake.list", summary="Нові теки: матеріал на диску без шифри — групами",
    mutates=False,
    skill="take-delivery",
    when="нові теки на диску без шифри — що розібрати")
def intake_list(_: NoArgs) -> Envelope:
    """Що на диску ще не стало справою — згруповано за батьківською текою.

    🔴 Екран звався «Приймальня», і що на ньому, не розумів навіть той, хто
    працює із застосунком від початку (дослідник, 07.10.2026). Причин три, і
    всі в даних: поруч із неописаними теками стояли збірки — уже описані
    групування, до яких прив'язано прогони, — і з ними там не було чого
    робити; випуски однієї газети йшли сотнею окремих рядків; а книгу чи
    корпус, яким шифри не буде ніколи, не було як прибрати. Тепер тут лише
    теки без опису, групами, а «не справа» відкладається (`intake.aside`) і
    стоїть окремо, згорнуто, з можливістю повернути.
    """
    from nyshporka.cases import db
    from nyshporka.cases import resolve as R

    try:
        rows = db.query_rows(kind="unfiled,material")
        counts = db.kind_counts()
    except FileNotFoundError:
        env = ok({"waiting": [], "aside": [], "counts": {}, "registry": False})
        env.warn("no_registry_yet",
                 "реєстру справ ще немає — його збирають після того, як у "
                 "просторі з'явиться перша тека")
        env.stale_because(["реєстр ще не збирали"], fix="nysh cases build")
        return env
    # Рішення з `overrides.json` накладаються й на зріз, зібраний ДО них: так
    # щойно відкладене не повертається в перелік, якщо реєстр перезбирали
    # раніше, ніж людина натиснула.
    aside = R.set_aside()
    roots = _case_roots_rel()
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for r in rows:
        path = str(r.get("path") or "")
        if not path:
            continue
        hit = R.aside_for(path, aside)
        state = "aside" if hit else "waiting"
        parent = hit[0] if hit else _intake_group(path, roots)
        g = groups.setdefault((state, parent), {
            "parent": parent, "label": _intake_label(parent, roots),
            "folders": [], "frames": 0, "why": hit[1] if hit else ""})
        note = str(r.get("shifra") or "")
        g["folders"].append({
            "path": path, "name": path.rsplit("/", 1)[-1],
            "frames": int(r.get("frames") or 0),
            "title": str(r.get("title") or ""),
            # «плівка 2086525» чи «шифру ще не встановлено» — рішення з паспорта
            # теки; «без шифри · <ім'я>» нічого не додає до імені теки поруч.
            "note": "" if note.startswith(_NO_SHIFRA_PREFIX) else note})
        g["frames"] += int(r.get("frames") or 0)
    waiting: list[dict[str, Any]] = []
    put: list[dict[str, Any]] = []
    for (state, _key), g in sorted(groups.items(), key=lambda kv: kv[0][1]):
        g["folders"].sort(key=lambda f: f["path"])
        # Група — тека під коренем справ, тож відкласти її цілком безпечно;
        # корінь цілком не відкладається ніколи (див. `intake.aside`).
        g["aside_key"] = g["parent"] if g["parent"] not in roots else None
        (put if state == "aside" else waiting).append(g)
    env = ok({"waiting": waiting, "aside": put, "registry": True,
              "counts": {"waiting": sum(len(g["folders"]) for g in waiting),
                         "waiting_frames": sum(g["frames"] for g in waiting),
                         "aside": sum(len(g["folders"]) for g in put),
                         "described": int(counts.get("case") or 0)}})
    try:
        st = db.staleness()
    except Exception:
        st = {}
    if st.get("stale"):
        env.stale_because(st.get("reasons") or [], fix="nysh cases build")
    return env


class IntakeAsideArgs(BaseModel):
    paths: list[str] = Field(description="теки (відносно простору), які відкласти чи повернути")
    why: str = Field(default="", description="що це: книга, газета, набір для навчання…")
    undo: bool = Field(default=False, description="повернути до нових тек")


@op("intake.aside", summary="Відкласти теку як «не справа» — або повернути до нових тек",
    args=IntakeAsideArgs, mutates=True,
    skill="take-delivery",
    when="тека — не справа: відкласти з переліку нових тек")
def intake_aside(a: IntakeAsideArgs) -> Envelope:
    """Рішення дослідника: ця тека — не архівна справа й опису не чекає.

    🔴 Записується в ручні рішення реєстру (`overrides.json`), а не в теку:
    чужий паспорт справи (`_source.json`) від цього не змінюється, а збірка
    реєстру виводить із того самого запису те саме. Рядки реєстру правляться
    одразу (`db.mark_kind`) — перезбірка тривала б 13 с.
    """
    from pathlib import PurePosixPath

    from nyshporka import library as L
    from nyshporka.cases import db
    from nyshporka.cases import resolve as R

    paths: list[str] = []
    for raw in a.paths:
        p = str(raw or "").replace("\\", "/").strip().rstrip("/")
        pp = PurePosixPath(p)
        if not p or pp.is_absolute() or ":" in p or ".." in pp.parts:
            return fail(f"тека «{raw}» — не шлях усередині простору")
        if p in _case_roots_rel():
            return fail(f"«{p}» — корінь справ; відкласти його цілком означало б "
                        f"сховати весь неописаний матеріал")
        if not a.undo and not (L.case_base() / p).is_dir():
            return fail(f"теки «{p}» на диску немає")
        paths.append(p)
    if not paths:
        return fail("не названо жодної теки")
    why = " ".join(a.why.split())
    R.put_aside(paths, why, undo=a.undo)
    if a.undo:
        n = db.mark_kind(paths, frm="material", to="unfiled",
                         why="матеріал на диску без шифри справи")
    else:
        n = db.mark_kind(paths, frm="unfiled", to="material",
                         why=f"відкладено як не справа{': ' + why if why else ''}")
    return ok({"paths": paths, "undo": a.undo, "folders": n})


def _bundle_subdirs(rows: list[dict[str, Any]]) -> None:
    """Збірці без кадрів — скільки в ній тек.

    🔴 Збірка тримає не кадри, а підтеки (фрагменти плівок, справи), і реєстр
    рахує кадри лише верхнього рівня. «0 кадрів» на десятках рядків
    «Приймальні» читалось як «порожня тека», хоча в одній лежало 97 фрагментів.
    Один перелік однієї теки на рядок сторінки — не обхід: вглиб не йдемо.
    """
    from nyshporka.core.workspace import workspace

    root = None
    for r in rows:
        if r.get("kind") != "bundle" or r.get("frames") or not r.get("path"):
            continue
        if root is None:
            try:
                root = workspace().hub
            except Exception:
                return
        d = Path(str(r["path"]))
        d = d if d.is_absolute() else Path(root) / d
        if not d.is_dir():
            # Збірка записана, а теки немає (знята з диска чи не завантажена):
            # «0» сказав би «порожня», а не «відсутня».
            r["missing"] = True
            continue
        try:
            r["subdirs"] = sum(1 for p in d.iterdir() if p.is_dir())
        except OSError:
            continue


# ── пошук по прочитаному ─────────────────────────────────────────────────────
@op("search.state", summary="Чи зібрано індекс прочитаного",
    mutates=False, section="core",
    tier="rare")
def search_state(_: NoArgs) -> Envelope:
    """Знаменник екрана пошуку — до запиту, а не після.

    🔴 Пошук чеше лише зібране, і «не знайшлось» при повному й частковому
    індексі — різні відповіді. Показати це можна лише тут: у самій видачі це
    вже застереження, тобто після того, як людина зачекала й повірила нулю.
    """
    from nyshporka.search import decode as D
    from nyshporka.search import store as ST

    # 🔴 Звітувати про той індекс, яким пошук СПРАВДІ користується. Доти тут
    # рахувався старий погонний індекс (`decode_index`), а пошук давно йшов
    # через текстовий стор: екран писав «поза пошуком 4 745 прогонів із 4 832»
    # (холодний прохід 07.10.2026: «індекс 2 % прогонів») при свіжих 4 830 у
    # сторі — і пропонував годинами збирати індекс, яким пошук не користується.
    try:
        if ST.exists():
            st = {**ST.stats(), "backend": "store"}
        else:
            st = {**D.stats(), "backend": "decode"}
    except Exception as exc:
        return fail(f"стан індексу недоступний ({type(exc).__name__}: {exc})")
    env = ok(st)
    if st["stale"]:
        env.suggest("search.index", "зібрати індекс решти прогонів")
    return env


class IndexArgs(BaseModel):
    rebuild: bool = Field(default=False,
                          description="перебудувати навіть свіже (після зміни "
                                      "правил склейки)")


@op("search.index", summary="Зібрати індекс прочитаного — щоб пошук був швидким",
    args=IndexArgs, mutates=True, long=True, section="core",
    tier="rare")
def search_index(a: IndexArgs) -> Envelope:
    """Індекс декоду: один раз довго, далі щоразу швидко.

    🔴 Навіщо окрема операція, а не «саме зробиться при пошуку». Зібрати
    індекс усього прочитаного коштує чверть години на великому корпусі, і
    робити це мовчки всередині запиту з браузера означає повісити застосунок
    без жодного слова про те, чим він зайнятий. Тому збирання — робота в
    черзі: її видно, її можна спинити, і вона робиться раз.

    ⚠ Індекс — похідне. Його можна видалити будь-коли; наступний пошук просто
    скаже, скільки прогонів лишилось поза ним.
    """
    from nyshporka import htr_store
    from nyshporka.search import decode as D
    from nyshporka.search import store as ST

    runs = [c["name"] for c in htr_store.list_cases()]
    # 🔴 Збирається текстовий стор — той, яким шукає `text.find` (і агент, і
    # консоль). Лише прогони, яких у ньому бракує: перебудова правил склейки
    # для всього корпусу — години, і це рішення агента (`nysh text index
    # --rebuild`), а не кнопки.
    if ST.exists() or not D.stats()["indexed"]:
        built = sum(1 for _ in ST.ensure_all(runs, force=a.rebuild))
        st = {**ST.stats(), "backend": "store"}
        env = ok({"built": built, **st})
        if st["stale"]:
            env.warn("some_not_indexed",
                     f"{st['stale']} прогонів лишились поза пошуком — найчастіше "
                     f"це теки без жодного `.txt`")
        if ST.LOCKED_SKIPPED:
            env.warn("locked_skipped",
                     f"{len(ST.LOCKED_SKIPPED)} прогонів пропущено: індекс зайнятий "
                     f"іншою роботою — спробуйте пізніше")
        return env
    if a.rebuild:
        for r in runs:
            try:
                D.index_path(r).unlink(missing_ok=True)
            except OSError:
                # Не змогли прибрати — індекс просто лишиться старим, і
                # наступний прохід звірить його штампом. Валити перезбірку
                # через один недоступний файл немає підстав.
                continue
    built = sum(1 for _ in D.ensure_all(runs))
    st = D.stats()
    env = ok({"built": built, **st})
    if st["stale"]:
        # Не помилка: прогін без жодного тексту індексувати нема з чого.
        env.warn("some_not_indexed",
                 f"{st['stale']} прогонів лишились без індексу — найчастіше це "
                 f"теки без жодного `.txt`")
    return env


def _warn_search(env: Envelope, res: dict[str, Any]) -> None:
    """Сказати вголос усе, що пошук зробив понад набране: розширив запит і
    переставив порядок.

    🔴 Мовчазне розширення запиту — та сама вада, що мовчазний фільтр, лише в
    інший бік: фільтр звужує вибірку непомітно, розширення додає в неї хіти, за
    які людина не просила. І перше, і друге читається як відповідь на своє
    питання, а нею не є.
    """
    # 🔴 Мертве правило рангу називається ГУЧНО. Регекс, написаний кирилицею,
    # порівнюється з нормалізованим (латинізованим) текстом і не спрацює
    # ніколи — а на вигляд профіль виглядає налаштованим. Це рівно той клас
    # мовчазної вади, проти якого написано решту застосунку.
    if res.get("rank_dead"):
        env.warn("rank_rule_dead",
                 f"правила рангу написані кирилицею й не спрацюють ніколи: "
                 f"{', '.join(res['rank_dead'])} — порівняння йде з "
                 f"нормалізованим текстом (щ→sc, ч→c, и/і→i)")
    if res.get("rank_broken"):
        env.warn("rank_rule_broken",
                 f"правила рангу не читаються як регекс: "
                 f"{', '.join(res['rank_broken'])}")
    ranked = res.get("ranked") or {}
    if any(ranked.values()):
        env.warn("ranked_down",
                 f"частину збігів опущено в кінець видачі: схожих на інше слово — "
                 f"{ranked.get('confuser', 0)}, під правилом профілю роду — "
                 f"{ranked.get('rank_down', 0)}. Вони не зникли: стоять унизу, і "
                 f"біля кожного написано, чому опущено (`rank_why`)")
    added = list(res.get("stems_added") or [])
    if not added:
        return
    whose = str(res.get("profile_of") or "")
    where = (f"написаннями профілю «{whose}» і довідника імен" if whose
             else "написаннями з довідника імен")
    env.warn("stems_expanded", f"шукали ще й {where}: {', '.join(added)}")
    if res.get("folk"):
        env.warn("folk_names_on",
                 "увімкнено побутові двійники імені: зв'язок там біографічний, "
                 "а не орфографічний, тож кожен такий хіт доводиться окремо — "
                 "дивись поле stem_origin=folk")


def _add_selfcheck(env: Envelope, a: Any) -> None:
    """🎯 Чи бачить пошук те, що око вже знайшло — і сказати це поруч із нулем.

    🔴 Відповідь може бути «не виміряно», і це не поламка. Порожній recall і
    нульовий recall означають протилежне: перший каже «нема чим міряти»,
    другий — «пошук сліпий». Зводити їх в одне число заборонено.
    """
    from nyshporka.search import selfcheck as SC

    rep = SC.run(a.case, a.q, thresh=a.thresh, limit=a.limit)
    env.data["selfcheck"] = SC.as_dict(rep)
    if rep.why:
        env.warn("recall_not_measured", rep.why)
        env.suggest("pages.note", "занести аркуш, де прізвище видно оком")
        return
    env.warn("recall_measured",
             f"знайдено {len(rep.found)} з {len(rep.denom)} "
             f"({rep.pct(rep.found)}%), подано на око {len(rep.shown)} "
             f"({rep.pct(rep.shown)}%)")
    if rep.missed:
        env.warn("recall_missed",
                 f"пошук НЕ бачить аркушів, де прізвище виписане оком: "
                 f"{', '.join(rep.missed[:12])}"
                 f"{'…' if len(rep.missed) > 12 else ''}. Нуль по решті справи "
                 f"на цьому не будується")
    if rep.found_not_shown:
        # 🔴 Найтихіший розрив із двох: сторінка знайдена, але не показана —
        # вимірювач звітує про здоров'я, а на око вона не поїхала.
        env.warn("found_not_shown",
                 f"знайдено, але не подано на око: "
                 f"{', '.join(rep.found_not_shown[:12])} — підніміть limit")


def _warn_shown(env: Envelope, res: dict[str, Any], limit: int) -> None:
    """Обрізану видачу — в конверт: прізвище, якорі й запис, кожен зі своїм «N із M»,
    а коли запис ганяли з `--with` — ще й звідки його ознаки."""
    from nyshporka.search import textops as T

    anc, rec = res.get("anchor") or {}, res.get("record") or {}
    cut = T.truncation_note(
        [("прізвище", len(res.get("hits") or []), int(res.get("total") or 0)),
         ("якорі", len(anc.get("hits") or []), int(anc.get("total") or 0)),
         ("запис", len(rec.get("hits") or []), int(rec.get("total") or 0))],
        limit, cap=500)
    if cut:
        env.warn("shown_truncated", cut)
    if rec.get("on") and rec.get("terms"):
        srcs = T._sign_sources(rec)
        if any(x["source"] == "--with" for x in srcs):
            env.warn("record_signs", "ознаки запису: " + "; ".join(
                f"{x['source']}: {', '.join(x['terms'])}" for x in srcs))
    if rec.get("as_surname"):
        env.warn("with_as_surname", T.as_surname_note(rec["as_surname"]))
    if rec.get("on") and not rec.get("terms"):
        env.warn("record_empty",
                 "канал запису не спрацював: менше двох ознак. Додайте `--with` "
                 "(ім'я чи прізвище поруч) або `kin` профілю"
                 + (f"; закороткі й пропущені: {', '.join(rec['ignored'])}"
                    if rec.get("ignored") else ""))


def _warn_anchors(env: Envelope, got: dict[str, Any]) -> None:
    """Сказати, що дав канал імен — і, головне, чого він НЕ мав.

    🔴 Канал без даних мовчить, і мовчання тут читалось би як «наших імен у
    справі немає». Тому кожен стан називається: немає `kin` — це не нуль; є
    люди без дат — вікно не звужене; вікна немає зовсім — звужувати нема чим.
    """
    if not got.get("on"):
        return
    given, patr = got.get("given") or [], got.get("patronymic") or []
    if not given or not patr:
        env.warn("anchors_empty",
                 f"канал імен мовчить: у профілі {got.get('people', 0)} осіб, "
                 f"з них у вікно справи потрапило імен {len(given)}, "
                 f"по батькові {len(patr)}. Пара потрібна обов'язково — "
                 f"одиночне по батькові стоїть у метриці на кожному аркуші")
        env.suggest("profile.source", "дописати `kin` — імена й роки роду")
        return
    years = got.get("years") or []
    where = f"вікно {years[0]}-{years[1]}" if len(years) == 2 else "вікна років немає"
    env.warn("anchors_on",
             f"канал імен: {len(given)} імен × {len(patr)} по батькові, "
             f"{where}, знайдено рядків: {got.get('total', 0)}")
    if got.get("undated"):
        env.warn("anchors_undated",
                 f"{got['undated']} осіб профілю без дат — вони вікно НЕ "
                 f"звужують і в якорі не пішли. Без років якір вироджується "
                 f"до чверті рядків книги, тобто перестає щось відрізняти")


class SearchArgs(BaseModel):
    q: str = Field(description="прізвище або слово")
    # 🔴 Слово `where` означає РІЗНЕ у двох сусідніх командах, і це не
    # недогляд, а різні задачі: тут нечіткий пошук прізвища по трьох областях
    # свого простору, у `text.grep` — регекс по текстових шарах (канон, описи,
    # нотатки). Зводити множини в одну не можна: це обіцяло б fuzzy по канону,
    # якого немає. Але й падати валідацією на `--where all` не можна — саме
    # так воно поводилось, і читач не діставав жодної підказки, куди йти.
    # Тому чужі шари приймаються й ВІДМОВЛЯЮТЬСЯ по імені, з адресою.
    where: Literal["decode", "pages", "records", "all",
                   "canon", "opys", "notes"] = Field(
        default="decode",
        description="decode — тексти прогонів; pages — виписані прізвища; "
                    "records — учасники розібраних записів; all — усі три, "
                    "кожна зі своїм знаменником")
    case: str = Field(
        default="",
        description="обмежити однією справою: ключ «DAHMO/315/1/8433», шифра "
                    "«ДАХмО 315-1-8433», шлях теки або ім'я прогону")
    year: str = Field(default="",
                      description="рік «1858» або вікно «1795..1858» з опису справи; справа "
                                  "без року лишається в пошуку. Порожньо — без обмеження")
    archive: str = Field(default="",
                         description="архів кодом чи міткою («ДАХмО», «DAHMO»). Порожньо — "
                                     "усі архіви")
    thresh: int = Field(default=80, ge=50, le=100)
    # 🔴 Вікно, а не рядок. Рядок-хіт не розрізняє прізвищ зі спільним коренем,
    # а в одній парафії їх буває кілька: заміряно на метриках одного села — 78
    # кандидатів верхівки розклались на три різні роди з тим самим коренем плюс
    # причт, і за самим рядком вони зливаються в купу однаково правдоподібних
    # хітів. Розрізняє їх сусідство: перенесена половина слова читається лише
    # разом із наступним рядком, а стан і роль стоять у сусідньому.
    context: int = Field(default=1, ge=0, le=3,
                         description="рядків сусідства до кожного хіта "
                                     "(0 — лише сам рядок)")
    limit: int = Field(default=100, ge=0, le=500,
                       description="скільки показати; 0 — усе, без стелі")
    sweep: bool = Field(default=False,
                        description="дозволити повільний свіп, коли швидкий індекс "
                                    "відмовив на великій області. Без нього пошук "
                                    "повертається з причиною й виходом")
    # 🗺 Вісь, а не булеве. Питання «хто з цього села трапляється в ЧУЖИХ
    # книгах» не є підмножиною прізвищевого: село стоїть в іншому полі й
    # приходить іншою формулою («мѣстечка Мястковки крестьянинъ»), тож хіт
    # віддає інше `matched`. Одне поле замість двох булевих ховає ще й
    # асиметрію імен у шарі даних (`places=` для сторінок, `place=` для
    # записів) — переплутати їх означає фільтр, який мовчки не спрацював.
    axis: Literal["name", "place"] = Field(
        default="name",
        description="по чому шукати: name — прізвище, place — місце. "
                    "Лише where=pages|records")
    # 🔴 Перелік, а не вільний рядок, і причина та сама, що в `pages.note`:
    # вільний рядок приймає «батько», не матчить нічого й віддає НУЛЬ, а нуль
    # читається як відповідь. Відмова переліком коштує одного ходу, тихий нуль
    # закриває напрям.
    role: Literal[
        "", "child", "father", "mother", "godfather", "godmother",
        "groom", "bride", "groom_father", "groom_mother", "bride_father",
        "bride_mother", "deceased", "spouse", "witness", "priest", "midwife",
        "head", "member", "convert", "sponsor", "informant", "other"] = Field(
        default="",
        description="лише where=records: «хто був БАТЬКОМ із цим прізвищем» — "
                    "інше питання, ніж «хто був восприємником»")
    rtype: Literal[
        "", "birth", "marriage", "death", "conversion", "confession_entry",
        "revision_entry", "tally", "other"] = Field(
        default="", description="лише where=records: тип акту")
    # 🔴 Увімкнено за замовчуванням, і це не «зручність». Замір на живому
    # rapidfuzz: «Явдоха» проти «Євдокія» дає 61.5 при порозі 80, «Осип» проти
    # «Іосиф» — 66.7. Тобто без довідника ці пари не знаходяться НІКОЛИ, а нуль
    # у відповідь читається як «такої людини в книзі немає».
    given: bool = Field(
        default=True,
        description="розкривати гніздо написань імені з довідника "
                    "(Явдоха=Євдокія, Осип=Іосиф)")
    # 🔴 А цей — вимкнений, і теж не випадково. Тут не варіанти написання, а
    # РІЗНІ імена однієї людини (хрестильне й побутове), тож на чужому матеріалі
    # шар злипає двох різних осіб. Хибний позитив коштує дорожче за пропущений:
    # пропущене шукають далі, а зліплене вважають знайденим.
    folk: bool = Field(
        default=False,
        description="додати побутових двійників імені (Васса=Анна). Зв'язок "
                    "біографічний, не орфографічний — кожен такий хіт звіряти")
    # 🔴 Опускає, а не викидає. Правило вже стоїть в інструкції агентові
    # («ранжуй і подавай людині з кропом, а не відкидай»), а механізму під нього
    # не було: сортування йшло за самим балом, і найгучніші хіти справи
    # регулярно виявлялись службовим формуляром чи сусіднім родом.
    rank: bool = Field(
        default=True,
        description="опускати вниз те, що профіль пояснює чужим словом "
                    "(confusers, rank_down). Жоден кандидат не зникає")
    # 🔴 Профіль знає 10-13 написань, людина набирає одне. Два з семи реальних
    # спотворень декоду переходять поріг ЛИШЕ завдяки відмінковим формам.
    profile: bool = Field(
        default=True,
        description="шукати всіма написаннями прізвища з профілю простору, "
                    "коли запит саме про це прізвище")
    # ⚓ Другий канал: рід шукається не прізвищем, а іменами. Вимкнений, бо без
    # `kin` у профілі йому нема з чим працювати, а вікно років він бере зі
    # справи — тобто поза справою канал не має сенсу за побудовою.
    anchors: bool = Field(
        default=False,
        description="ще й канал імен: рядки, де ім'я й по батькові роду стоять "
                    "поруч. Потребує `kin` у профілі й обов'язково --case")
    # 🏠 Третій канал: ознаки родини в межах одного запису, через колонки. Теж
    # вимкнений і теж лише в справі — з тих самих причин, що й якорі.
    record: bool = Field(
        default=False,
        description="ще й канал запису: ім'я, по батькові й прізвище людей роду "
                    "в межах одного запису, з різних колонок. Потребує `kin` у "
                    "профілі й обов'язково --case")
    # 🏠 Будь-яка родина з файла профілів, а не лише активна.
    family: str = Field(
        default="",
        description="чий рід: ім'я профілю з `config/research_profile.yaml`. "
                    "Порожньо — рід, написанням якого є запит")
    # 🏠 Ознаки від людини: домінантне прізвище саме запису не виокремлює.
    with_terms: list[str] = Field(
        default_factory=list,
        description="слова-ознаки каналу запису (`--with`): ім'я («Юрко») чи прізвище "
                    "поруч із прізвищем запиту; вмикає канал запису. Лише "
                    "where=decode і обов'язково --case")
    # 🎯 Третє число знаменника. Прапорцем, а не окремою операцією: агентних
    # інструментів у пакеті стеля, і правило пакета — групувати дії полем, а не
    # плодити tool на кожну. Заразом число опиняється в тому самому конверті,
    # де друкується нуль, — тобто рівно там, де ним нехтують.
    selfcheck: bool = Field(
        default=False,
        description="поміряти, чи бачить пошук аркуші, де прізвище вже виписане "
                    "оком у сховищі сторінок. Потребує --case")


# ⚠ Тут жила `search.sweep` — той самий `search.run` по всьому корпусу роботою
# в черзі. Консоль тепер шукає `search.find` (= `text.find`, команда агента),
# тож друга обгортка над тим самим двигуном лише розходилась би з першою.


#: Області пошуку прізвища — і порядок, у якому їх обходить `where=all`.
#: Декод перший, бо він найбільший і найдешевший на нуль; виписане й розібране
#: після нього, бо там знаходиться те, що ОКО вже бачило.
SEARCH_AREAS = ("decode", "pages", "records")

#: Шари `text.grep`, які помилково просять у `nysh search`. Приймаються, щоб
#: відмовити по імені й дати адресу, а не впасти валідацією.
TEXT_LAYERS = ("canon", "opys", "notes")


def _search_every_area(a: SearchArgs) -> Envelope:
    """`where=all`: три області поспіль, кожна зі СВОЇМ знаменником.

    🔴 Знаменники не складаються. «Переглянуто 1328 прогонів» і «переглянуто
    403 справи виписаного» — відповіді на різні питання, і одне число замість
    двох робить нуль недоказовим рівно там, де він найдорожчий. Тому хіти
    зливаються в один список (кожен із міткою `area`), а покриття лишається
    окремим по кожній області.

    Фільтри, що діють лише в одній області (`role`, `rtype`, `anchors`,
    `record`, `selfcheck`), тут не пропускаються: вони змусили б дві інші
    області відмовити, і `all` перетворився б на найдовший спосіб дістати помилку.
    """
    narrow = [n for n, v in (("role", a.role), ("rtype", a.rtype),
                             ("anchors", a.anchors), ("record", a.record),
                             ("selfcheck", a.selfcheck))
              if v]
    if narrow:
        return fail(f"{', '.join(narrow)} діє лише в своїй області, а where=all "
                    f"обходить три. Постав ту область явно")
    hits: list[dict[str, Any]] = []
    areas: dict[str, Any] = {}
    env = ok({})
    for area in SEARCH_AREAS:
        sub = search_run(a.model_copy(update={"where": area}))
        # ⚠ Гілка декоду `total` не віддає взагалі — там показано стільки,
        # скільки влізло в `limit`. Підставити 0 означало б надрукувати
        # «decode: 0» під самими ж хітами декоду.
        got = sub.data.get("hits") or []
        tot = sub.data.get("total")
        areas[area] = {"ok": sub.ok, "total": len(got) if tot is None else tot,
                       "coverage": sub.data.get("coverage") or {}}
        if not sub.ok:
            areas[area]["error"] = sub.error
            continue
        for h in sub.data.get("hits") or []:
            hits.append({**h, "area": area})
        # Попередження області несуть її знаменник і застереження (застарілий
        # стор, звужений профіль) — загубити їх означає віддати хіти без того,
        # чим вони обмежені.
        env.warnings.extend(sub.warnings)
        env.next.extend(sub.next)
    env.data = {"hits": hits, "total": sum(v["total"] for v in areas.values()),
                "coverage": {"areas": areas, "scope": "all"}}
    if not hits:
        env.warn("zero_with_denominator",
                 "не знайшлось у жодній із трьох областей — знаменник кожної "
                 "окремо в coverage.areas")
    return env


@op("search.run", summary="Знайти прізвище в тому, що вже прочитано",
    args=SearchArgs, mutates=False, section="core",
    scope="mixed", skill="find-surname",
    when="знайти прізвище в прочитаному простим пошуком")
def search_run(a: SearchArgs) -> Envelope:
    """Знайти прізвище в прочитаному, виписаному чи розібраному — див. `_search_run`.

    Пошук по прочитаному машиною бере ОДИН перелік прогонів на весь запит
    (`htr_store.one_listing`): доти він питав його 34 рази, по секунді кожен.
    """
    from nyshporka import htr_store

    snapshot = htr_store.one_listing() if a.where == "decode" else contextlib.nullcontext()
    with snapshot:
        return _search_run(a)


def _search_run(a: SearchArgs) -> Envelope:
    """🔴 Нуль завжди зі знаменником.

    Порожній результат від пошуку по декоду означає «в цих N прогонах не
    знайшлось», а не «цього немає»: декодовано завжди меншу частину того, що є
    на диску. Тому у відповіді йде `coverage` — по скількох прогонах і скількох
    сторінках шукали. Без цього числа нуль читається як доведений.

    🔴 Фільтр, який не діє в цій області, ВІДМОВЛЯЄТЬСЯ, а не ігнорується.
    Проігнорований `role` віддає ШИРШУ вибірку, ніж просили, — і читач бере її
    за звужену: «серед батьків не знайшлось» замість «не знайшлось узагалі».
    Це та сама форма хибної відповіді, через яку відмовляє нерозпізнана область
    пошуку нижче, тільки тихіша: там видно хоч якийсь текст, тут — правдоподібні
    хіти не з тієї графи.
    """
    if a.where in TEXT_LAYERS:
        env = fail(f"«{a.where}» — це текстовий шар, а не область пошуку "
                   f"прізвища: тут нечіткий збіг по прочитаному, виписаному й "
                   f"розібраному, а канон, описи й нотатки читаються регексом")
        env.suggest("text.grep", f"регекс по шару {a.where} (і по всіх одразу "
                                 f"— `nysh text grep <регекс> --where all`)")
        return env
    if a.where == "all":
        return _search_every_area(a)
    if a.role and a.where != "records":
        return fail(f"role фільтрує учасників розібраних записів, а шукаємо в "
                    f"«{a.where}». Постав where=records або прибери role")
    if a.rtype and a.where != "records":
        return fail(f"rtype фільтрує розібрані записи, а шукаємо в "
                    f"«{a.where}». Постав where=records або прибери rtype")
    if a.anchors and a.where != "decode":
        return fail(f"канал імен читає текст прогонів, а шукаємо в «{a.where}». "
                    f"Постав where=decode або прибери anchors")
    if (a.record or a.with_terms) and a.where != "decode":
        return fail(f"канал запису читає текст і геометрію прогонів, а шукаємо в "
                    f"«{a.where}». Постав where=decode або прибери record/with")
    if (a.record or a.with_terms) and not a.case:
        return fail("канал запису працює в межах справи: ознаки людей звужуються "
                    "її роками. Дай --case (ключ, шифру або ім'я прогону)")
    if a.selfcheck and not a.case:
        return fail("самоперевірка міряє recall у межах справи: дай --case")
    if a.selfcheck and a.where != "decode":
        return fail(f"самоперевірка міряє пошук по декоду, а шукаємо в "
                    f"«{a.where}». Постав where=decode або прибери selfcheck")
    if a.anchors and not a.case:
        # 🔴 Не зручність, а побудова: вікно якорів береться з РОКІВ СПРАВИ
        # (ім'я корисне, поки людина жива; по батькові — поки живі її діти).
        # Без справи вікна немає, тобто канал або мовчить, або бере всіх — а це
        # рівно те виродження, від якого прив'язка до років і рятує.
        return fail("канал імен працює в межах справи: вікно якорів береться з "
                    "її років. Дай --case (ключ, шифру або ім'я прогону)")
    from nyshporka.search import narrow as NR

    try:
        nar = NR.parse(a.year, a.archive)
    except ValueError as exc:
        return fail(str(exc))
    if nar is not None and (a.anchors or a.record or a.with_terms or a.selfcheck):
        # Ці канали живуть у межах ОДНІЄЇ справи (вікно років, ознаки запису,
        # аркуші ока), а фільтр дає перелік справ. `text.find` розкладає його
        # на справи й ганяє кожен канал по кожній.
        return fail("канали імен, запису й самоперевірка разом із year/archive — у "
                    "text.find: він розкладає відбір на справи й шукає кожну окремо")
    if a.axis == "place" and a.where == "decode":
        return fail("вісь місця живе у виписаному й розібраному, а не в тексті "
                    "прогонів: постав where=pages або where=records. По декоду "
                    "село шукається звичайним запитом його назвою")
    if a.where == "decode":
        from nyshporka import htr_store
        from nyshporka.search import store as ST

        try:
            with ST.allow_slow(a.sweep):
                res = htr_store.search(a.q, name=a.case or None, thresh=a.thresh,
                                       limit=a.limit or 10**9, context=a.context,
                                       given=a.given, folk=a.folk, rank=a.rank,
                                       profile=a.profile, anchors=a.anchors,
                                       family=a.family,
                                       record=a.record or bool(a.with_terms),
                                       with_terms=a.with_terms, narrow=nar)
        except ST.SlowRefused as exc:
            return exc.envelope()
        except ValueError as exc:
            # Область пошуку не впізнано. Відмова тут нормативна (перелік
            # прийнятних форм), і вона краща за мовчазний пошук по всьому
            # корпусу: людина просила одну справу, і відповідь «шукали
            # скрізь» на це питання не відповідає.
            return fail(str(exc))
        # 🔴 Знаменник береться з тієї самої відповіді, що й хіти. Поки він
        # рахувався тут окремим `list_cases()`, він ігнорував `--case`: на
        # просторі з 506 прогонами пошук по одній справі звітував «не
        # знайшлось у 1 прогонах (320 669 сторінок)» — чисельник від справи,
        # знаменник від усього простору. Раніше той самий рядок брав ключ
        # `pages` замість `pages_done` і давав знаменник, тотожно рівний
        # нулю. Обидва рази вада була тиха й читалась як відповідь.
        pages = int(res.get("pages") or 0)
        scanned = res.get("cases") or 0
        blind = int(res.get("unindexed") or 0)
        scope_kind = str(res.get("scope") or "all")
        env = ok({"hits": res.get("hits") or [],
                  # Скільки знайшлось усього, до зрізу за `limit`: «показано 100
                  # із 2 300» і «знайшлось 100» — різні відповіді.
                  "total": int(res.get("total") or len(res.get("hits") or [])),
                  # Розклад «знайдено» за видом збігу (`rank.MATCH_KINDS`).
                  "matches": res.get("matches") or {},
                  "coverage": {"runs": scanned, "pages": pages,
                               "thresh": a.thresh,
                               # Чим саме звужено пошук — щоб знаменник можна
                               # було прочитати, не здогадуючись про область.
                               "scope": scope_kind,
                               "case": res.get("scope_key") or "",
                               "shifra": res.get("scope_shifra") or "",
                               # 🔴 Скільки прогонів лишилось поза пошуком.
                               # Це не деталь реалізації індексу, а знаменник:
                               # «не знайшлось у 400 з 1142» і «не знайшлось у
                               # 1142» — різні відповіді, і за другою закривають
                               # напрям, якого не перевіряли.
                               "unindexed": blind,
                               "backend": res.get("backend") or "gzip",
                               # 🔴 Чим шукали НАСПРАВДІ. Після розкриття
                               # гнізда імен «шукали Євдокію» перестає бути
                               # правдою — шукали ще й Явдоху з Овдотьєю, і
                               # знаменник мусить це показувати.
                               "stems": res.get("stems") or [],
                               "stems_asked": res.get("stems_asked") or [],
                               "stems_added": res.get("stems_added") or [],
                               "folk": bool(res.get("folk")),
                               # Скільки правил рангу було чинних і скільки
                               # хітів вони опустили. «Нічого не позначено» і
                               # «правил немає» — різні відповіді.
                               "rank_rules": res.get("rank_rules") or 0,
                               "rank_confusers": res.get("rank_confusers") or 0,
                               "ranked": res.get("ranked") or {},
                               # ⚓ Другий канал рахується ОКРЕМО: «прізвища
                               # немає, зате поруч стоять наші імена» — це інша
                               # відповідь, ніж «немає нічого».
                               "anchor": res.get("anchor") or {"on": False},
                               # 🏠 Третій канал — так само окремо.
                               "record": res.get("record") or {"on": False},
                               "family": res.get("family"),
                               "narrow": res.get("narrow") or {}}})
        for code, text in NR.notes(res.get("narrow") or {}):
            env.warn(code, text)
        if scope_kind == "all" or not (res.get("hits") or []):
            # Звідки взято область: без цього «прочесано N прогонів» не каже,
            # що лишилось поза пошуком (`search.reach`).
            from nyshporka import htr_store as _S
            from nyshporka.search import reach as _R

            env.data["coverage"]["reach"] = _R.reach(len(_S.list_cases()))
        _warn_anchors(env, res.get("anchor") or {})
        _warn_shown(env, res, a.limit)
        # 🧾 Чим цю справу вже шукали. Мовчати про це означає давати людині
        # починати з нуля там, де робота зроблена, — або, гірше, вважати
        # зробленим те, що робив ГІРШИЙ рушій.
        old = res.get("searched_stale") or []
        if old:
            was = "; ".join(f"«{x.get('q')}» {x.get('when')}" for x in old[:3])
            env.warn("searched_by_older_model",
                     f"цю справу вже шукали, але ІНШИМИ моделями: {was}. "
                     f"Той самий запит новішим рушієм дає інші аркуші, тож той "
                     f"нуль сюди не переноситься")
        if a.selfcheck:
            _add_selfcheck(env, a)
        if res.get("error"):
            env.warn("bad_query", str(res["error"]))
        _warn_search(env, res)
        if res.get("stopped"):
            # 🔴 Спинений свіп — неповна відповідь, і нуль із нього нічого не
            # доводить. Мовчки він виглядав би так само, як повний.
            env.warn("search_stopped",
                     f"пошук спинено посеред роботи: прочесано {scanned} прогонів "
                     f"із {res.get('runs_total') or '?'} — перелік неповний, і нуль "
                     f"із нього нічого не доводить", ALERT)
        if blind:
            from nyshporka.ops_text import partial_store_alert

            # Код лишається `partial_index` — на нього спираються агенти й тести.
            if res.get("backend") == "store":
                partial_store_alert(env, blind, scanned + blind, a.case,
                                    zero=not (res.get("hits") or []), code="partial_index")
            else:
                env.warn("partial_index",
                         f"{blind} прогонів поза пошуком: їхній текст ще не "
                         f"проіндексовано. Прочесано {scanned}.", ALERT)
                env.suggest("search.index", "зібрати індекс решти прогонів", level=ALERT)
        if scope_kind == "case" and not int(res.get("runs_scoped") or 0):
            # Справу впізнано, але прочитаного в ній немає. Це зовсім інша
            # відповідь, ніж «шукали й не знайшли», і зливати їх в одну —
            # означає видати непрочитану справу за перевірену.
            env.warn("case_not_read",
                     f"справу {res.get('scope_shifra') or a.case} впізнано, але "
                     f"жодного прогону в ній немає — шукати нема в чому.")
            env.suggest("read.plan", "прочитати цю справу рушієм")
        elif not (res.get("hits") or []) and not res.get("error"):
            # ⚠ Числа йдуть після двокрапки, а не в узгодженні з іменником:
            # «у 2 прогонах (3 сторінок)» доводилось би відмінювати під кожне
            # число, і на «1 прогонах» це щоразу вилазило.
            if scope_kind == "case":
                where = f"у справі {res.get('scope_shifra') or res.get('scope_key')}"
            elif scope_kind == "run":
                where = f"у прогоні {a.case}"
            else:
                where = "у прочитаному"
            env.warn("zero_with_denominator",
                     f"не знайшлось {where} — прочесано прогонів: {scanned}, "
                     f"сторінок: {pages}")
        return env

    from nyshporka.pagestore import query

    # 🔴 Той самий `--case` мусить означати ту саму справу в усіх трьох гілках.
    # Сховище сторінок звіряє ключ точним рівнянням, тож шифра, шлях чи ім'я
    # прогону давали тут тихий нуль — при тому, що в довідці прапорець один і
    # обіцяє «лише в цій справі».
    case_key = a.case or None
    if case_key:
        from nyshporka import htr_store

        try:
            scope = htr_store.runs_for_scope(case_key)
        except ValueError as exc:
            return fail(str(exc))
        if scope["kind"] == "cases":
            # Серія ключа справи не має, і порада «прив'яжи прогін» тут
            # посилала людину робити те, що нічого не змінить.
            return fail(
                f"«{a.case}» — фонд чи опис, а виписане шукається в межах однієї "
                f"справи або по всьому виписаному. Для фонду чи опису шукай у "
                f"прочитаному (where=decode) або прибери межу")
        if not scope["key"]:
            return fail(
                f"«{a.case}» — прогін без ключа справи, а виписане ключується "
                f"справою. Дай ключ або шифру справи, або прив'яжи прогін: "
                f"nysh cases bind")
        case_key = scope["key"]

    # ⚠ Іменованими, і саме тому, що імена РІЗНІ: вісь місця у сторінках
    # зветься `places`, у записах `place`. Прокид «як є» тут дав би фільтр,
    # який мовчки не спрацював, — а мовчазний фільтр гірший за відсутній.
    by_place = a.axis == "place"
    keep = None
    unknown: set[str] = set()
    if nar is not None:
        def keep(key: str) -> bool:
            got = nar.keep_key(key)
            if got is None:
                unknown.add(key)
            return got is not False
    if a.where == "pages":
        res = query.grep_surnames(a.q, thresh=a.thresh, case_key=case_key,
                                  places=by_place, limit=a.limit or 10**9,
                                  given=a.given, folk=a.folk, rank_hits=a.rank,
                                  profile=a.profile, keep=keep)
    else:
        res = query.grep_records(a.q, thresh=a.thresh, case_key=case_key,
                                 role=a.role or None, rtype=a.rtype or None,
                                 place=by_place, limit=a.limit or 10**9,
                                 given=a.given, folk=a.folk, rank_hits=a.rank,
                                 profile=a.profile, keep=keep)
    # 🔴 Знаменник тут такий самий обов'язковий, як у пошуку по декоду, — і
    # довго його не було саме тут, у гілці, найближчій до людини. «Не
    # знайшлось у виписаному» означає лише «серед того, що вже занесли оком»:
    # занесена завжди менша частина того, що на диску. Без цього числа нуль
    # читається як доведений нуль, хоч він про обсяг роботи.
    hits = res.get("hits") or []
    # 🔴 Застосований фільтр — частина знаменника, а не оформлення. «Не
    # знайшлось серед БАТЬКІВ» і «не знайшлось» — різні відповіді, і за другою
    # закривають напрям, якого не перевіряли. Тому і в `coverage`, і в тексті
    # нуля стоїть саме те звуження, з яким шукали.
    env = ok({"hits": hits, "total": res.get("total", len(hits)),
              "coverage": {"cases": res.get("cases") or 0,
                           "thresh": res.get("thresh", a.thresh),
                           "stems": res.get("stems") or [],
                           "stems_asked": res.get("stems_asked") or [],
                           "stems_added": res.get("stems_added") or [],
                           "folk": bool(res.get("folk")),
                           "rank_rules": res.get("rank_rules") or 0,
                           "rank_confusers": res.get("rank_confusers") or 0,
                           "ranked": res.get("ranked") or {},
                           "axis": a.axis, "role": a.role, "rtype": a.rtype,
                           "narrow": ({**nar.as_json(), "cases_kept": res.get("cases") or 0,
                                       "year_unknown": len(unknown),
                                       "year_unknown_cases": sorted(unknown)[:20]}
                                      if nar is not None else {})}})
    if nar is not None:
        for code, text in NR.notes(env.data["coverage"]["narrow"]):
            if code != "narrowed":
                env.warn(code, text)
    if res.get("error"):
        env.warn("bad_query", str(res["error"]))
    _warn_search(env, res)
    if not res.get("error") and not hits:
        if a.axis == "place":
            where = ("виписаних місцях" if a.where == "pages"
                     else "місцях розібраних записів")
        else:
            where = ("виписаних прізвищах" if a.where == "pages"
                     else "учасниках розібраних записів")
        narrowed = ""
        if a.role:
            narrowed += f", роль «{a.role}»"
        if a.rtype:
            narrowed += f", тип запису «{a.rtype}»"
        if nar is not None:
            narrowed += f", фільтр «{nar.label}»"
        env.warn("zero_with_denominator",
                 f"не знайшлось у {where}{narrowed}: переглянуто "
                 f"{res.get('cases') or 0} справ")
    return env


# ── гортач ───────────────────────────────────────────────────────────────────
class PageArgs(BaseModel):
    run: str = Field(description="ім'я прогону (тека в reports/htr)")
    page: str = Field(default="", description="скан; порожньо = перелік сторінок")


@op("page.text", summary="Що прочитано на сторінці й де саме лежить кожен рядок",
    args=PageArgs, mutates=False, section="htr",
    skill="read-case",
    when="що прочитано на сторінці і де лежить кожен рядок")
def page_text(a: PageArgs) -> Envelope:
    from nyshporka import htr_store as S

    if not a.page:
        pages = S.case_pages(a.run)
        if pages is None:
            return fail(f"немає прогону «{a.run}»")
        return ok(pages)
    txt = S.read_page_text(a.run, a.page)
    if txt is None:
        return fail(f"немає сторінки «{a.page}» у прогоні «{a.run}»")
    geo = S.page_lines(a.run, a.page) or {}
    # 🔴 Текст і геометрія — під різними ключами. `read_page_text` віддає рядки
    # тексту саме як `lines`, і накладання геометрії тим самим ім'ям знищувало
    # прочитане: відповідь лишалась `ok`, але тексту в ній не було зовсім.
    # Гортач через це показував порожню сторінку — тобто головний екран
    # «подивитись, що прочитала машина» мовчки не показував нічого.
    text_lines = list(txt.get("lines") or [])
    env = ok({**txt, "lines": text_lines, "text": "\n".join(text_lines),
              "geometry": geo})
    if not geo.get("has"):
        # Рамок немає — гортач покаже сторінку цілком. Це не помилка, але
        # мовчати не можна: перегляд рядка й перегляд сторінки коштують по-різному.
        env.warn("no_line_boxes",
                 "прогін не зберіг рамок рядків — показати окремий рядок "
                 "не вийде, лише сторінку цілком")
    return env


class ViewArgs(BaseModel):
    run: str = Field(description="ім'я прогону")
    page: str = Field(description="скан сторінки")
    line: int | None = Field(default=None, description="номер рядка з нуля")
    region: Literal["line", "page"] = Field(
        default="line",
        description="line — вирізка рядка (дешево); page — уся сторінка (дорого)")
    pad: int = Field(default=24, ge=0, le=200,
                     description="запас навколо рядка в пікселях")
    annotate: bool = Field(
        default=True,
        description="домалювати рамку рядка — без неї видно кілька рядків "
                    "і незрозуміло, який оцінюють")


# 🔴 `agent=False`: агентові перелік прогонів нічого не додає — він і так
# приходить із назвою справи, а зайвий tool росте в переліку, який модель мусить
# читати цілком при кожному виклику. Тут він потрібен вікну: імена прогонів
# довгі й схожі, і набирати їх руками означає помилятись у назві саме тоді, коли
# шукаєш конкретну сторінку.
class RunsArgs(BaseModel):
    q: str = Field(default="", description="підрядок: ім'я прогону, шифра, назва")
    case: str = Field(default="", description="ключ справи `repo/fond/spr`")
    engine: str = Field(default="", description="рушій: pysar | diak | skryba")
    orphan: bool = Field(default=False, description="лише прогони без справи")
    mine: bool = Field(default=False, description="лише прогони, замовлені з цього проєкту")
    page: int = Field(default=0, ge=0, le=10_000)
    page_size: int = Field(default=0, ge=0, le=200,
                           description="розмір сторінки; 0 — усі прогони")
    grouped: bool = Field(default=False,
                          description="групи за справою (для екрана «Прогони»): сторінка — "
                                      "це групи, нічиї окремо; пошук `q` — ще й модель і тека")
    state: str = Field(default="", description="з `grouped`: done | going | orphan")


#: Скільки нічиїх груп показати під сторінкою справ; решта — фільтром «без справи».
RUNS_ORPHANS_SHOWN = 3


@op("runs.list", summary="Прогони читання: що вже прочитано і чим",
    args=RunsArgs, mutates=False, section="htr",
    skill="read-case",
    when="чи був уже прогін справи: які прогони є і якими моделями")
def runs_list(a: RunsArgs) -> Envelope:
    """Перелік прочитаного — для вибору в гортачі.

    ⚠ Рушій тут частина відповіді, а не прикраса: на одну справу прогонів
    буває кілька (латинку читає один, кирилицю інший), і без нього два рядки
    з однаковою назвою нічим не відрізнити.
    """
    from nyshporka import htr_store

    try:
        runs = htr_store.list_cases()
    except Exception as exc:
        return fail(f"перелік прогонів недоступний ({type(exc).__name__}: {exc})")
    if a.grouped:
        return _runs_grouped(runs, a)
    everything = len(runs)
    orphans = sum(1 for r in runs if not r.get("case_key"))
    if a.orphan:
        runs = [r for r in runs if not r.get("case_key")]
    if a.case:
        runs = [r for r in runs if r.get("case_key") == a.case]
    if a.engine:
        runs = [r for r in runs if a.engine in (r.get("engine_ids") or [])]
    if a.mine:
        from nyshporka.core import projects as P

        runs = [r for r in runs if P.is_mine(r.get("project"))]
    if a.q:
        needle = a.q.casefold()
        runs = [r for r in runs if needle in " ".join(
            str(r.get(k) or "") for k in ("name", "shifra", "title", "case_key")
        ).casefold()]
    total = len(runs)
    # 🔴 Сторінка ріже після фільтрів і не чіпає знаменників: `total` — скільки
    # підпало, `everything` — скільки їх узагалі. Без другого числа фільтр
    # «без справи» читався б як «прогонів усього 123».
    size = a.page_size
    if size:
        start = a.page * size
        runs = runs[start:start + size]
    # Стан — лише показаним: реєстр живих читань питається раз на сторінку.
    runs = [dict(r) for r in runs]
    htr_store.mark_run_states(runs)
    env = ok({"runs": runs, "shown": len(runs), "total": total,
              "everything": everything, "orphans": orphans,
              "page": a.page, "page_size": size,
              "pages": ((total + size - 1) // size) if size else 0})
    if not everything:
        env.warn("nothing_read_yet",
                 "жодної справи ще не прочитано — гортати нема чого")
        env.suggest("read.plan", "порахувати, чим і скільки читати")
    elif not total:
        env.warn("nothing_matched",
                 f"під фільтр не підпало нічого з {everything} прогонів")
    if orphans and not a.orphan:
        # 🔴 Нічийний прогін — текст, чия справа невідома. Він не загублений, а
        # невидимий: жоден екран про справу його не покаже, і зшивати
        # доводиться правкою файлу руками.
        env.warn("orphan_runs",
                 f"{orphans} прогонів без справи — їхнього тексту не видно "
                 f"з жодної картки")
        env.suggest("cases.bind", "прив'язати нічийний прогін до справи")
    return env


def _runs_grouped(runs: list[dict[str, Any]], a: RunsArgs) -> Envelope:
    """Групи прогонів за справою — сторінкою, а не 16 тис. рядків одним шматком.

    Доти екран «Прогони» тягнув увесь перелік (~10 МБ) і групував у браузері,
    а нічиї групи малював усі (249 блоків, кожен із вибором справи) — 3 с на
    відкриття (замір 23.10.2026). Порядок груп — за свіжістю найновішого
    прогону; нічиї — окремо: перші `RUNS_ORPHANS_SHOWN` під сторінкою справ,
    усі — сторінками з `state=orphan`.
    """
    from nyshporka import htr_store

    everything = len(runs)
    engines = sorted({e for r in runs for e in (r.get("engine_ids") or [r.get("engine_id")]) if e})
    all_cases = len({r.get("case_key") or r.get("case_dir") for r in runs})
    rows = [dict(r) for r in runs]
    if a.engine:
        rows = [r for r in rows if a.engine in (r.get("engine_ids") or [r.get("engine_id")])]
    if a.mine:
        from nyshporka.core import projects as P

        rows = [r for r in rows if P.is_mine(r.get("project"))]
    if a.q:
        needle = a.q.casefold()
        rows = [r for r in rows if needle in " ".join(
            str(r.get(k) or "") for k in ("name", "shifra", "title", "model", "case_dir", "case_key")
        ).casefold()]
    htr_store.mark_run_states(rows)
    done = htr_store.RUN_DONE
    if a.state == "done":
        rows = [r for r in rows if r.get("state") == done]
    elif a.state == "going":
        rows = [r for r in rows if r.get("state") != done]
    elif a.state == "orphan":
        rows = [r for r in rows if not r.get("case_key")]

    by: dict[str, dict[str, Any]] = {}
    for r in rows:
        key = str(r.get("case_key") or "")
        gid = key or f"dir:{r.get('case_dir') or r.get('name')}"
        g = by.setdefault(gid, {"key": key, "id": gid, "shifra": r.get("shifra") or key,
                                "title": r.get("title") or "", "case_dir": r.get("case_dir") or "",
                                "frames": 0, "runs": [], "updated": ""})
        g["runs"].append(r)
        g["updated"] = max(g["updated"], str(r.get("updated") or ""))
        g["shifra"] = g["shifra"] or r.get("shifra") or ""
        g["title"] = g["title"] or r.get("title") or ""
        g["frames"] = g["frames"] or int(r.get("frames") or 0)
    groups = sorted(by.values(), key=lambda g: g["updated"], reverse=True)
    orphan_groups = [g for g in groups if not g["key"]]
    paged = orphan_groups if a.state == "orphan" else [g for g in groups if g["key"]]
    size = a.page_size or 25
    pages = max(1, (len(paged) + size - 1) // size)
    page = a.page if a.page < pages else 0
    env = ok({"groups": paged[page * size:(page + 1) * size],
              "orphan_groups": [] if a.state == "orphan" else orphan_groups[:RUNS_ORPHANS_SHOWN],
              "orphan_groups_total": len(orphan_groups), "groups_total": len(paged),
              "runs_total": len(rows), "page": page, "page_size": size, "pages": pages,
              "engines": engines, "everything": everything, "all_cases": all_cases})
    if not everything:
        env.warn("nothing_read_yet", "жодної справи ще не прочитано — гортати нема чого")
        env.suggest("read.plan", "порахувати, чим і скільки читати")
    return env


class LinesArgs(BaseModel):
    run: str = Field(description="ім'я прогону")
    page: str = Field(description="скан сторінки")


# 🔴 `agent=False`: це геометрія для ока. Агентові рамки нічого не кажуть — він
# читає текст, а не дивиться на пікселі; tool, який віддає координати, лише
# росте в переліку.
@op("page.lines", summary="Рамки рядків сторінки — щоб клікати по знімку",
    args=LinesArgs, mutates=False, section="htr",
    tier="rare")
def page_lines(a: LinesArgs) -> Envelope:
    """Геометрія рядків у координатах того самого зображення, що показують.

    ⚠ Відсутність рамок — не помилка: старі прогони їх не писали зовсім. Тоді
    відповідь чесно каже `has: false` з причиною, і гортач лишається без
    оверлея замість того, щоб виглядати зламаним.
    """
    from nyshporka import htr_store

    try:
        geo = htr_store.page_lines(a.run, a.page)
    except Exception as exc:
        return fail(f"{type(exc).__name__}: {exc}")
    # 🔴 «Прогону чи сторінки немає» і «рамок не записано» — різні відповіді.
    # `page_lines` віддає `None` на обидва, і зведення їх до одного застереження
    # каже людині лагодити не те: вона шукала б старий прогін, тоді як насправді
    # помилилась у назві. Порожня відповідь тут ще й іншої форми — без `has`, —
    # тож фронт мовчки лишався б без оверлея й без пояснення.
    if geo is None:
        return fail(f"немає сторінки «{a.page}» у прогоні «{a.run}» — "
                    f"звірте назву прогону (`runs.list`) і скан")
    env = ok(geo)
    if not geo.get("has"):
        env.warn("no_boxes", str(geo.get("why")
                 or "цей прогін не записав рамок рядків — клікати по знімку нічим"))
    return env


@op("page.view", summary="Подивитись на рядок чи сторінку оком", args=ViewArgs,
    mutates=False, section="htr",
    when="подивитись на рядок чи сторінку оком")
def page_view(a: ViewArgs) -> Envelope:
    """🔴 Центральна операція звірки: виявити ≠ перевірити.

    Машина подає кандидата, вирішує око — і другий рушій тут не суддя, бо
    ознака в пікселях. Дефолт — рядок: ціла сторінка коштує моделі вчетверо
    дорожче, а звірок за сеанс бувають десятки.
    """
    from nyshporka.htr.view import ViewError, shot

    try:
        s = shot(a.run, a.page, line=a.line, region=a.region, pad=a.pad,
                 annotate=a.annotate)
    except ViewError as exc:
        return fail(str(exc))
    except Exception as exc:
        return fail(f"{type(exc).__name__}: {exc}")
    env = ok({**s.as_dict(), "image": s.data_url})
    if s.note:
        env.warn("view_fallback", s.note)
    return env


def _volume_note(env: Envelope, case_dir: str, sidecar: dict[str, Any], shifra: str) -> None:
    """Том у шифрі (`… т. 3`) — сказати, що томи однієї справи живуть в одній теці.

    🔴 Ключ справи у томів спільний, тож теки `…_t1 … _t6` реєстр зводить в
    одну справу (решта — «додаткові теки»), облік сторінок плутає однакові
    імена кадрів, черга бачить справу вже прочитаною (відгук порталу №43).
    """
    from nyshporka.cases.register import volume_of_shifra

    vol = volume_of_shifra(shifra) if shifra else None
    if vol is None:
        return
    from nyshporka.library import _mk_key, load_library

    key = _mk_key(sidecar.get("repo"), sidecar.get("fond"), sidecar.get("spr"),
                  sidecar.get("opys")) or ""
    here = str(case_dir).replace("\\", "/").rstrip("/")
    others: list[str] = []
    try:
        for e in load_library():
            if isinstance(e, dict) and e.get("key") == key:
                for p in (e.get("path"), *(e.get("extra_paths") or [])):
                    if p and not here.endswith(str(p).replace("\\", "/").rstrip("/")):
                        others.append(str(p))
    except Exception:
        others = []
    tail = (f" Під цим ключем уже є: {', '.join(others[:6])} — складіть томи "
            f"в одну теку (PDF томів поруч нумеруються наскрізно) і приберіть зайві."
            if others else "")
    env.warn("volume",
             f"том {vol} записано окремим полем (volumes), ключ справи — спільний "
             f"для всіх томів: {key}. Томи однієї справи читають і обліковують однією "
             f"текою.{tail}")


def _local_fs_copy(env: Envelope, case_dir: str, sidecar: dict[str, Any]) -> None:
    """Що лежить у теці, яку назвали локальною копією плівки FamilySearch.

    🔴 Завантажувача з FamilySearch у пакеті немає й не буде — але кадри,
    скачані людиною раніше, лежать у неї на диску, і взяти їх під облік треба
    так, щоб було видно, наскільки копія повна й чи впізнають її кадри в
    чужій зйомці тієї самої плівки (звіт користувача 29.09.2026).
    """
    from nyshporka.cases.register import case_path
    from nyshporka.share import align

    d = case_path(case_dir)
    teka = align._frames_dir(d) or d
    frames = align.frames_of(teka)
    with_apid = sum(1 for f in frames if f.get("apid"))
    fs_meta = (teka / align.FS_META).is_file()
    expected = 0
    try:
        from nyshporka.fonds.registry import expected_frames
        from nyshporka.share.opys import registry_row

        row = registry_row(str(sidecar.get("shifra") or ""))
        expected = int(expected_frames(row) or 0) if row else 0
    except Exception:
        expected = 0
    env.data["local_copy"] = {"dgs": str(sidecar["dgs"]), "frames": len(frames),
                              "fs_meta": fs_meta, "with_apid": with_apid,
                              "expected": expected}
    if not frames:
        env.warn("no_frames", "у теці немає кадрів — брати під облік нічого", ALERT)
    elif expected and len(frames) < expected:
        env.warn("local_copy_partial",
                 f"у теці {len(frames)} кадрів, а реєстр опису чекає {expected} — "
                 f"копія неповна; при віддачі в Супрягу це уривок")
    if frames and not with_apid:
        env.warn("no_frame_ids",
                 "id кадрів FamilySearch у теці немає (`_fs_meta.json`), тож чужий "
                 "текст тієї самої плівки ляже на ці кадри лише за відбитком "
                 "зйомки або за іменами файлів")


# ── завести справу руками ────────────────────────────────────────────────────
class CaseRegisterArgs(BaseModel):
    case_dir: str = Field(description="тека зі сканами")
    shifra: str = Field(default="",
                        description="«ДАХмО 315-1-8433», «ф.315 оп.1 спр.8433», "
                                    "«Ф. 211 Оп. 3 Д. 140»")
    # 🔴 Досі відмова «не видно архіву» радила «вкажіть окремо» — про параметр,
    # якого не було ні тут, ні у формі, ні в CLI. Порада була нездійсненна, і
    # людина лишалась без виходу (звіт 29.08.2026). Тепер поле є й справді
    # рятує шифру, набрану без назви архіву («705-1-1»).
    repo: str = Field(default="",
                      description="архів окремо, коли його немає в шифрі: "
                                  "код (DAKO) або скорочення (ДАКО)")
    title: str = Field(default="", description="назва справи, як в описі архіву")
    doc_type: str = Field(default="", description="метрична / сповідна / ревізька…")
    # ⚠ `str` поруч із `int` — щоб роки теж можна було СТЕРТИ. Форма обіцяє
    # «тире стирає поле», і мовчазний виняток для двох полів робив би обіцянку
    # напівправдою: помилковий рік лишався б назавжди.
    year_from: int | str | None = Field(default=None, description="рік або «-», щоб стерти")
    year_to: int | str | None = Field(default=None, description="рік або «-», щоб стерти")
    place: str = Field(default="", description="село, повіт, губернія")
    note: str = Field(default="", description="звідки взято, що незрозуміло")
    film: str = Field(
        default="",
        description="номер плівки (DGS), коли шифру ще не встановлено: тека "
                    "опишеться тим, що відомо, і не вигадуватиме шифри")
    dgs: str = Field(
        default="",
        description="номер групи зображень FamilySearch (DGS), якщо кадри в теці "
                    "взято з неї — локальна копія, скачана раніше: лягає в "
                    "паспорт як джерело сканів. «-» — стерти")
    one_case: bool = Field(
        default=False,
        description="тека — одна справа, хоч шифра чи ім'я схожі на діапазон "
                    "справ («…926-929»): зняти позначку збірної теки")
    private: bool | None = Field(
        default=None,
        description="позначка «нікуди з машини»: true — поставити, false — зняти, "
                    "порожньо — як є (у проєкті-замовленні нова справа приватна сама)")
    adopt: bool = Field(
        default=False,
        description="взяти теку під облік, якщо вона лежить поза простором: "
                    "оголосити її коренем справ у nyshporka.toml")
    reindex: bool = Field(
        default=True,
        description="перезібрати бібліотеку, щоб справа одразу з'явилась у переліках")


@op("case.register", summary="Завести або виправити справу: шифра, назва, роки",
    args=CaseRegisterArgs, mutates=True,
    tier="core", skill="start-research",
    when="завести справу: паспорт для теки з кадрами (шифра, назва, роки)")
def case_register(a: CaseRegisterArgs) -> Envelope:
    """Зробити теку зі сканами справою.

    🔴 Без шифри тека лишається купою файлів: у неї немає ключа, а отже ні
    обліку прочитаного, ні місця в реєстрі, ні можливості послатись на
    знахідку. Опис пишеться В теку — вона переїжджає між дисками й потрапляє
    до колег, і опис мусить їхати з нею.

    🔴 Бібліотека перезбирається одразу. Інакше людина заводить справу, іде в
    «Мої справи» — і не бачить її там; виглядає це як «нічого не спрацювало»,
    хоча опис записаний. На великому просторі це коштує секунд двадцять, і це
    чесна ціна: система щойно дізналась про нову справу.
    """
    from nyshporka.cases.register import RegisterError, describe

    try:
        out = describe(a.case_dir, shifra=a.shifra, title=a.title,
                       doc_type=a.doc_type, year_from=a.year_from,
                       year_to=a.year_to, place=a.place, note=a.note,
                       repo_hint=a.repo, film=a.film, dgs=a.dgs,
                       one_case=a.one_case, private=a.private, typed=True)
    except RegisterError as exc:
        return fail(str(exc))
    from nyshporka.library import _mk_key

    # Ключ — для кнопки «до Бібліотеки» після збереження: рядок справи там шукають за ним.
    env = ok({"case_dir": a.case_dir, "sidecar": out,
              "key": _mk_key(out.get("repo"), out.get("fond"), out.get("spr"),
                             out.get("opys")) or ""})
    _volume_note(env, a.case_dir, out, a.shifra)
    if out.get("private"):
        env.warn("private", "справа позначена private (нікуди з машини: Супряга, "
                            "відкритий сайт — лише рішенням автора). Зняти: "
                            "nysh case <тека> --public")
    from nyshporka.cases import span as SP
    from nyshporka.cases.register import case_path as _case_path

    zbirna = SP.of_dir(_case_path(a.case_dir))
    if zbirna is not None:
        env.data["span"] = zbirna.as_json()
        env.warn("span", f"{zbirna.why}. Ключ справи — за першою з них, тож "
                         f"віддавати й читати таку теку як одну справу не можна. "
                         f"{SP.fix(a.case_dir)}")
    if out.get("dgs") and a.dgs:
        _local_fs_copy(env, a.case_dir, out)
    # 🔴 Тека поза простором — мовчазна поразка всього подальшого. Опис у ній
    # запишеться, ✅ покажеться, а збірка бібліотеки її не побачить: сканується
    # лише `data/raw` (і оголошені корені справ). Далі кожен крок падав окремо
    # й не називав справжньої причини. Тому кажемо одразу і кажемо, куди класти.
    from nyshporka.cases.register import case_path, reachable

    here = case_path(a.case_dir)
    env.data["reachable"] = True
    if not reachable(here):
        from nyshporka.core.workspace import WorkspaceError, add_case_root

        if a.adopt:
            try:
                root = add_case_root(here)
            except WorkspaceError as exc:
                env.data["reachable"] = False
                env.warn("adopt_refused",
                         f"взяти теку під облік не вийшло: {exc}")
            else:
                env.data["adopted"] = str(root)
                env.warn("adopted",
                         f"теку взято під облік: {root}. Її оголошено в "
                         f"nyshporka.toml, тож вона лишиться видимою й після "
                         f"перезапуску — і поїде разом із простором.")
        else:
            env.data["reachable"] = False
            env.warn("outside_workspace",
                     "тека лежить поза простором, тож у переліках справа не "
                     "з'явиться. Поставте позначку «Показувати цю теку в переліках "
                     "там, де вона лежить» — і вона буде видима там, де лежить, без перенесення "
                     "файлів.")
    if not out.get("title"):
        env.warn("no_title",
                 "назви немає — у переліках справа буде «без назви», і впізнати "
                 "її за рік стане важко")
    if env.data["reachable"]:
        from nyshporka.cases.register import key_mismatch

        why = key_mismatch(here, out)
        if why:
            env.warn("key_mismatch", why)
    if a.reindex:
        try:
            from nyshporka import pdfcount
            from nyshporka.library import _sidecar_case, build_library, write_library

            # паспорт щойно переписано, а розбір шляху кешує прочитаний
            _sidecar_case.cache_clear()
            # 🔴 Перезбірка тут цілком, а не «дописати одну справу»: окремий
            # шлях дублював би правила бібліотеки, і два місця розійшлися б у
            # тому, що таке справа. Чекати мережу вона більше не може: PDF
            # рахуються з кешу, а хмарні без числа не відкриваються (`pdfcount`).
            with pdfcount.session() as sess:
                entries = build_library()
            write_library(entries)
            env.data["library"] = len(entries)
            if sess.skipped:
                env.warn("cloud_pdf", pdfcount.describe(sess.skipped))
        except Exception as exc:
            env.warn("reindex_failed",
                     f"опис записано, але бібліотеку не перезібрано "
                     f"({type(exc).__name__}: {exc}) — справа з'явиться в "
                     f"переліках після наступної перезбірки")
    return env


# 🔴 `agent=False`. Запит іде до pypi.org, тобто в мережу, а `PRIVACY.md`
# обіцяє «фонової активності в мережі немає». Тут — рівно тоді, коли попросили
# кнопкою чи командою; фонова перевірка живе в `setup/notices.py` і йде лише з
# вимикачем, який людина ввімкнула сама.
@op("update.check", summary="Чи є новіша версія застосунку",
    when="чи є новіша версія Нишпорки")
def update_check(_: NoArgs) -> Envelope:
    """⬆️ Що стоїть, що є на pypi.org і чим оновитись.

    🔴 Шляху оновлення не було зовсім: ні команди, ні перевірки версії, ні
    рядка в `doctor`. Людина з `.exe`-установленням не мала звідки дізнатись про
    нову збірку, тож вада, полагоджена вчора, лишалась у неї назавжди — і
    питання про неї йшло у спільноту замість того, щоб зникнути оновленням.
    """
    from nyshporka.setup.update import how_to_update, install_info, latest

    # ⚠ Людина натиснула «перевірити» й чекає ВІДПОВІДІ, а не рядка в переліку
    # робіт, тому `long=True` тут не варто, а стеля очікування в `latest()`
    # навмисно коротка. Демон крутить коротку операцію в потоці (аудит
    # 29.09.2026), тож решта запитів на неї вже не чекає — але вкладка чекає.
    rel = latest()
    env = ok({"installed": rel.installed, "latest": rel.latest,
              "newer": rel.newer, "known": rel.known,
              "how": how_to_update(),
              "preset": install_info().get("preset", "")})
    if not rel.known:
        # 🔴 Третій стан називається вголос. «Не питали» й «свіжа» — різні
        # відповіді, і зводити їх в одну означає показати спокій там, де його
        # ніхто не перевіряв.
        env.warn("not_asked",
                 f"версію на pypi.org не дізнались: {rel.why}. Це не означає, "
                 f"що оновлень немає — означає, що ми не питали.")
    elif rel.newer:
        env.warn("outdated",
                 f"стоїть {rel.installed}, вийшла {rel.latest}. Оновлення "
                 f"робиться в терміналі й ПРИ ЗАКРИТОМУ застосунку: воно міняє "
                 f"те саме середовище, з якого зараз запущено «nysh», а "
                 f"працюючий файл на Windows заблокований.")
    return env


# `agent=False` — це питання про машину, а не про дослідження: агентові
# середовище описує `htr.env`, а решту він бачить у відмовах операцій.
@op("setup.check", summary="Чи готова ця машина читати рукопис",
    when="чи готова ця машина читати рукопис")
def setup_check(_: NoArgs) -> Envelope:
    """🔴 Найважливіше питання аматора — і до нього не було входу з екрана.

    Людина, яка щойно поставила застосунок, має дізнатись, чи все складеться,
    до того, як вкладе три тисячі сканів і чекатиме ніч. Ця перевірка була
    лише в командному рядку (`nysh doctor`), а на екрані картка «показати на
    прикладі» віддавала сирий JSON про середовище рушіїв — тобто відповідала
    не на те питання й не тими словами.
    """
    from nyshporka.core.ops import REGISTRY
    from nyshporka.core.workspace import workspace
    from nyshporka.setup import sample as S
    from nyshporka.setup.doctor import ENGINES, run

    # 🔴 Кнопка віддається лише тоді, коли операція справді зареєстрована.
    # Обіцяна в перевірці, але відсутня дія — це та сама порада, якої не
    # виконати, лише тепер вона ще й виглядає натискальною.
    known = set(REGISTRY.ops)
    checks = [{"name": c.name, "level": c.level, "detail": c.detail,
               "fix": c.fix, "op": c.op if c.op in known else ""}
              for c in run()]
    engines_missing = any(c["name"] == ENGINES and c["level"] != "ok" for c in checks)
    worst = ("fail" if any(c["level"] == "fail" for c in checks)
             else "warn" if any(c["level"] == "warn" for c in checks) else "ok")
    # 🔴 Названо окремим полем, бо це не поламка машини: зразок або вже
    # розгорнутий у просторі, або його треба розгорнути однією командою — і
    # плутати це з «машина не готова» означало б посилати людину лагодити те,
    # що справне.
    try:
        has_sample = S.installed(workspace())
    except Exception:
        has_sample = False          # простору ще немає — питання передчасне
    env = ok({"checks": checks, "level": worst,
              # Готова — коли нічого не зламано; жовте видно в переліку нижче.
              # Крім рушіїв: без них «можна читати» брехало — план читання
              # відмовляв «середовище рушіїв не готове» (22.10.2026).
              "ready": worst != "fail" and not engines_missing,
              "sample_case": has_sample,
              "sample_available": S.sample_dir() is not None})
    # 🔴 Лише справжня поламка. Доти будь-який жовтий пункт («про новішу
    # версію не питали») давав «читання не запуститься» — на машині, яка
    # щойно читала справу.
    if worst == "fail" or engines_missing:
        env.warn("not_ready",
                 "читання рукопису на цій машині поки не запуститься — нижче "
                 "написано, чого бракує і чим це ставиться", ALERT)
    if not has_sample and env.data["sample_available"]:
        env.warn("no_sample",
                 "зразкову справу ще не розгорнуто — `nysh sample` покладе в "
                 "простір три аркуші ДАХмО 315-1-159 з готовим декодом, і "
                 "застосунок можна буде пройти наскрізь без власних сканів")
    return env


class SampleArgs(BaseModel):
    force: bool = Field(default=False,
                        description="перезаписати вже розгорнуті файли — "
                                    "потрібно лише якщо зразок зіпсовано")


# `agent=False`, як і в сусіднього `setup.check`: зразок розгортає людина, яка
# щойно поставила застосунок і хоче побачити, що він робить. Агент застосунку не
# ставить, а місце в переліку tool'ів коштує — там стеля читабельності.
@op("sample.install", summary="Розгорнути зразкову справу в просторі",
    args=SampleArgs, mutates=True,
    tier="rare")
def sample_install(a: SampleArgs) -> Envelope:
    """📖 Три аркуші справжньої архівної справи з готовим декодом.

    🔴 Зразок не вимагає рушіїв. Усе, що йде ПІСЛЯ читання, працює одразу:
    гортач із рамкою рядка, пошук у декоді, реєстр, сховище прочитаного. Саме
    цей ланцюг людина й має побачити до того, як поставить рушії, вкладе три
    тисячі власних сканів і чекатиме ніч. Прочитати ці аркуші заново — після
    `nysh htr install` і `nysh models get`.
    """
    from nyshporka.core.workspace import workspace
    from nyshporka.setup import sample as S

    try:
        got = S.install(workspace(), force=a.force)
    except FileNotFoundError as exc:
        return fail(str(exc))
    env = ok(got)
    if not got["runs"]:
        env.warn("no_decode",
                 "кадри розгорнуто, але декоду до них немає — гортач покаже "
                 "аркуш, а пошуку в тексті не буде")
    if not got.get("registry_built"):
        env.warn("registry_stale",
                 "реєстр справ не перезібрався — «Бібліотека справ» покаже "
                 "нуль при розгорнутій справі; полагодити: `nysh cases build`")
    return env


class BindArgs(BaseModel):
    run: str = Field(description="ім'я теки прогону в reports/htr")
    key: str = Field(description="ключ справи: DAHMO/315/1/159 або шифра з архівом: "
                                 "«ДАХмО 315-1-159»")
    why: str = Field(default="", description="на чому стоїть рішення")
    force: bool = Field(default=False,
                        description="прив'язати до справи, якої ще немає в бібліотеці")


# 🔴 `agent=False` — і це не економія місця в переліку, а суть операції. Вона
# вписує рішення людини, найсильніше в реєстрі: воно перебиває всі п'ять
# автоматичних каналів резолвера. Агент, якому дати цю ручку, замість «не знаю»
# видасть правдоподібну прив'язку — а помилка тут тиха й довговічна: чужий
# декод під правильною шифрою, з якого потім цитують знахідки. Побачити нічиї
# прогони агент може (`cases.list`, `cases orphans`); вирішувати — ні.
@op("cases.bind", summary="Прив'язати прогін до справи руками",
    args=BindArgs, mutates=True,
    skill="read-case",
    when="прив'язати прогін до справи руками, коли реєстр їх не зв'язав")
def cases_bind(a: BindArgs) -> Envelope:
    """🔗 Ремонт «нічиїх» прогонів — той, що досі вимагав текстового редактора.

    Хмарний прогін пише в мету теку орендованого боксу; на цій машині її немає,
    і прогін не зводиться до жодної справи. Декод при цьому є, рамки є, а
    подивитись оком нічим — гортач не знає, де лежать кадри. Автомат тут
    безсилий за побудовою, тому рішення ухвалює людина, і воно найсильніше.
    """
    from nyshporka.cases.resolve import bind_run

    try:
        got = bind_run(a.run, a.key, a.why, force=a.force)
    except ValueError as exc:
        return fail(str(exc))
    env = ok(got)
    if got.get("normalized"):
        env.warn("key_normalized",
                 f"«{got['asked']}» записано ключем {got['key']} — перевірте, що це "
                 f"та сама справа")
    if not got.get("in_library", True):
        env.warn("not_in_library",
                 f"справи {got['key']} у бібліотеці немає — прив'язано на слово (--force)")
    try:
        from nyshporka.cases import owners as OW

        film_run = a.run in OW.film_names()
    except Exception:
        film_run = False
    if film_run:
        env.warn("film_run",
                 f"«{a.run}» — прогін плівки: з неї вже забирали справи, і його "
                 f"сторінки, які читають справи, сховані. Прив'язка до ключа {got['key']} "
                 f"не робить його справою — для справи розкладіть плівку "
                 f"(nysh cases split)")
    if not a.why:
        env.warn("no_reason",
                 "підстава не записана — через півроку буде видно прив'язку, "
                 "але не те, на чому вона стоїть")
    env.stale_because(["ручні прив'язки змінено"], fix="nysh cases build")
    return env


class CasesSplitArgs(BaseModel):
    case_dir: str = Field(description="збірна тека — кадри кількох справ")
    parts: list[str] = Field(
        default_factory=list,
        description="частини: «<справа>=<перший файл>..<останній файл>», справа — "
                    "номер у тому самому описі або повна шифра; кадри поза "
                    "справами — «-=…»")
    map_file: str = Field(default="", description="файл карти JSON замість parts: "
                                                  "[{\"spr\", \"first\", \"last\"}, …]")
    dry_run: bool = Field(default=False, description="лише показати, що буде зроблено")
    copy_frames: bool = Field(
        default=False,
        description="копіювати кадри, якщо жорстке посилання не створюється (інший "
                    "том): місце на диску подвоїться")
    undo: bool = Field(default=False, description="зняти розбивку цієї теки")
    add_part: str = Field(
        default="",
        description="додати до плівки (розкладеної чи ні) ОДНУ частину «<справа>=<перший "
                    "файл>..<останній файл>»: текст плівки цих кадрів — під ключ справи, "
                    "яку читано деінде (крок Б обліку власників, `align` у reels.json); "
                    "старі частини не чіпаються")
    undo_part: str = Field(
        default="",
        description="зняти ЛИШЕ додану (add_part) частину — ключ чи номер справи; старі "
                    "частини й решта «-» лишаються як були")
    rebuild: bool = Field(
        default=True,
        description="перебудувати каталог справ після розбивки чи її зняття; false — "
                    "для пачки тек: каталог перебудовується один раз у кінці "
                    "(nysh cases build)")


@op("cases.split", summary="Розкласти збірну теку на справи",
    args=CasesSplitArgs, mutates=True,
    skill="take-delivery",
    when="збірна тека чи плівка з кількома справами — розкласти на справи")
def cases_split(a: CasesSplitArgs) -> Envelope:
    """Зробити з теки, де кадри кількох справ, кілька справ — кожну зі своєю
    текою, паспортом, прогонами й нотатками.

    🔴 Межі справ називає людина — іменами файлів. Машина їх не вгадує: текст,
    покладений під сусідню справу, гірший за збірну теку.

    Нічого не видаляється: теки частин — жорсткі посилання на ті самі файли,
    стара тека лишається з позначкою `split_into`, а прогін плівки — живим на
    кадрах, яких не забрала жодна справа (`cases owners`). Зняти — `undo`.
    """
    from nyshporka.cases import split as SPL
    from nyshporka.core.workspace import workspace

    try:
        if a.undo:
            # `--dry-run` важить і тут: проба зняття не знімає (04.11.2026 знімала)
            return ok(SPL.undo_plan(a.case_dir) if a.dry_run
                      else SPL.undo(a.case_dir, rebuild=a.rebuild))
        if a.undo_part:
            return ok(SPL.undo_part(a.case_dir, a.undo_part, dry_run=a.dry_run,
                                    rebuild=a.rebuild))
        if a.add_part:
            spec = SPL.parse_part(a.add_part)
            pl = SPL.add_plan(a.case_dir, spec)
            if a.dry_run:
                env = ok({**pl.as_json(workspace().hub), "dry_run": True, "add_part": True})
                for code, text in pl.warnings:
                    env.warn(code, text)
                return env
            got = SPL.add_part(a.case_dir, spec, copy=a.copy_frames, rebuild=a.rebuild)
            env = ok(got)
            for code, text in pl.warnings:
                env.warn(code, text)
            return env
        specs = ([SPL.parse_part(p) for p in a.parts] if a.parts
                 else SPL.load_map(a.map_file) if a.map_file else [])
        rest = SPL.rest_only(a.case_dir, specs, dry_run=a.dry_run)
        if rest is not None:
            return ok(rest)
        if a.dry_run:
            pl = SPL.plan(a.case_dir, specs)
            env = ok({**pl.as_json(workspace().hub), "dry_run": True})
            for code, text in pl.warnings:
                env.warn(code, text)
            return env
        pl = SPL.plan(a.case_dir, specs)
        got = SPL.split(a.case_dir, specs, copy=a.copy_frames, rebuild=a.rebuild)
    except SPL.SplitError as exc:
        return fail(str(exc))
    env = ok(got)
    for code, text in pl.warnings:
        env.warn(code, text)
    for note in (got.get("index") or {}).get("notes") or []:
        env.warn("index", note)
    return env


class CasesRefreshArgs(BaseModel):
    reel: str = Field(default="", description="лише ця котушка (DGS чи MF)")
    series: str = Field(default="", description="лише ця серія (архів/фонд/опис)")
    keys: list[str] = Field(default_factory=list, description="лише ці ключі справ")
    dry_run: bool = Field(default=True, description="лише план (типово); false — застосувати")


@op("cases.refresh", summary="Новіше читання плівки — під ключ справи, де справа читана старшою версією",
    args=CasesRefreshArgs, mutates=True,
    when="cases build: «новіше читання плівки сховане під старшим»; перечитана розкладена плівка")
def cases_refresh(a: CasesRefreshArgs) -> Envelope:
    """Освіжити частини (`split.refresh`): плівку перечитали новішою моделлю, а її
    кадри заявляє справа зі старшим читанням тієї самої лінії — новий текст
    лежить схованим, пошук бачить старий. Кожна пара — `add_part` поряд зі
    старшою текою; змагання тек справи ховає старше. Нічого не стирається."""
    from nyshporka.cases import split as SPL

    try:
        got = SPL.refresh(reel=a.reel, series=a.series, dry_run=a.dry_run, only=a.keys or None)
    except SPL.SplitError as exc:
        return fail(str(exc))
    env = ok(got)
    bad = [r for r in got.get("rows") or [] if not r.get("ok")]
    if bad:
        env.warn("not_refreshed", f"{len(bad)} пар не освіжено — причина в rows[].error "
                                  f"(склейка, рівна версія, кадри іншої справи): рішення людини")
    for n in got.get("notes") or []:
        env.warn("index", n)
    return env


class CasesCardsArgs(BaseModel):
    case_dir: str = Field(description="тека плівки: кадри кількох справ підряд")
    sheet_dir: str = Field(default="", description="куди покласти листи карток на око; "
                                                   "порожньо — тимчасова тека системи")
    map_out: str = Field(default="", description="куди записати чернетку карти для "
                                                 "cases.split; порожньо — поруч із листами")
    numbers: list[str] = Field(
        default_factory=list,
        description="номери справ з карток у порядку плівки — тоді карта виходить "
                    "заповненою, без «?»; кількість мусить збігтися зі справами")
    prefix: str = Field(default="", description="початок шифри до номерів, напр. "
                                                "«ДАЧкО 931-1-»; порожньо — номери як є")
    ocr: bool = Field(default=True, description="прочитати картки (Windows OCR): тип, шифра, роки, "
                                                "«ВЫБОРОЧНО»; без нього — лише тон кадру й лист на око")
    accept_ocr: bool = Field(default=False, description="вписати в карту й одиночні прочитання OCR "
                                                        "(слово людини після звірки з листом)")


@op("cases.cards", summary="Знайти на плівці картки-мішені й запропонувати межі справ",
    args=CasesCardsArgs,
    skill="take-delivery",
    when="плівка з кількома справами чи в бакеті: картки зйомки, межі справ, продовження")
def cases_cards(a: CasesCardsArgs) -> Envelope:
    """Плівка FamilySearch несе кілька справ, і кожну обрамляють чорні картки
    зйомки: початкова з шифрою й кінцева «END OF ITEM». Операція знаходить
    кадри-кандидати (тон кадру; для плівки в бакеті — байти на піксель з
    маніфесту й короткі рядки прогону), читає картки Windows OCR і складає
    карту плівки для `cases.split` з перевірками: продовження на іншому
    ролику, вибіркова зйомка, кілька справ у теці «однієї справи».

    🔴 У карту шифра йде лише підтвердженою: картка називає шифру самої теки,
    або дві картки справи прочитано однаково й англійський текст не
    суперечить. Решта — «?» з підказкою `ocr`: людина звіряє з листом карток.
    Плівка в бакеті, а кадрів-кандидатів у `<тека>/_cards/` немає — операція
    називає їх (`missing`), і споживач кладе їх туди сам.
    """
    import tempfile

    from nyshporka.cases import cardread as CR
    from nyshporka.cases import cards as CRD

    d = Path(a.case_dir)
    try:
        rd = CR.read(d, run_ocr=a.ocr, accept_ocr=a.accept_ocr)
    except CRD.CardsError as exc:
        return fail(str(exc))
    sheets_at = Path(a.sheet_dir) if a.sheet_dir else (
        Path(tempfile.gettempdir()) / "nyshporka" / "cards" / d.name)
    if rd.missing:
        env = ok({"case_dir": str(d), "frames": len(rd.names), "remote": rd.remote, "dgs": rd.dgs,
                  "want": len(rd.want), "missing": rd.missing,
                  "cards_dir": str(d / CR.CARDS_DIR)})
        env.warn("need_frames",
                 f"бракує {len(rd.missing)} з {len(rd.want)} кадрів-кандидатів: покладіть їх у "
                 f"{d / CR.CARDS_DIR} під іменами кадрів плівки (досить ширини 600 px) і "
                 f"повторіть; межі за половиною карток зліплять сусідні справи")
        return env
    if rd.cards or rd.remote:
        if a.numbers:
            cases = rd.cases
            if len(a.numbers) != len(cases):
                return fail(f"справ на плівці {len(cases)}, а номерів {len(a.numbers)}")
            for row, num in zip(cases, a.numbers, strict=True):
                row.spr, row.confirmed = a.prefix + num.strip(), "numbers"
            rd.warnings = [w for w in rd.warnings if w[0] != "fill_numbers"]
        saved = CR.save(rd, Path(a.map_out) if a.map_out else None)
        sheets = CR.sheet(rd, sheets_at)
        env = ok({**rd.as_json(), "map": str(saved.get("map") or ""),
                  "result": str(saved["result"]), "sheets": [str(p) for p in sheets]})
        for code, text in rd.warnings:
            if code == "fill_numbers" and saved.get("map"):
                text += f"; далі nysh cases split {d} --map {saved['map']}"
            env.warn(code, text)
        return env
    # Розпізнавання немає (не Windows, вимкнено) — межі за тоном кадрів на диску, номери — оком.
    try:
        film = CRD.scan(a.case_dir)
        if a.numbers:
            CRD.apply_numbers(film, [a.prefix + n.strip() for n in a.numbers])
    except CRD.CardsError as exc:
        return fail(str(exc))
    sheets = CRD.sheet(film, sheets_at)
    map_path = CRD.write_map(film, a.map_out or sheets_at / "map.json")
    env = ok({**film.as_json(), "sheets": [str(p) for p in sheets],
              "map": str(map_path)})
    if rd.ocr_state.startswith("unavailable"):
        env.warn("ocr_unavailable", rd.ocr_state.split(":", 1)[-1].strip()
                 + " — межі за тоном кадру, шифри читаєте з листа")
    if film.loose:
        env.warn("cards_loose",
                 "картки на цій плівці сірі, не чорні (інша зйомка) — межі знайдено м'якшим "
                 "порогом, тож темна обкладинка чи чорний аркуш теж могли стати межею: "
                 "звірте кожну групу на листі")
    gaps = CRD.numbering_gaps([t.name for t in film.tones])
    if gaps:
        env.warn("frames_missing",
                 f"у нумерації кадрів пропущено {len(gaps)} (перший — {gaps[0]}): плівку "
                 f"не докачано, і пропущеною може бути саме картка. Межі — після догону")
    if not film.runs:
        env.warn("no_cards", "карток-мішеней не знайдено: тека — одна справа або "
                             "зйомка не FamilySearch; межі назвіть самі (cases.split)")
    lone = film.lone_inside
    if lone:
        env.warn("lone_card",
                 "одиночний темний кадр посеред плівки: " + ", ".join(s.names[0] for s in lone)
                 + " — це або початкова картка без кінцевої, або чорний аркуш книги; "
                   "подивіться на листі й, якщо це аркуш, злийте сусідні частини в карті")
    if film.cases and not a.numbers:
        env.warn("fill_numbers",
                 f"у карті {len(film.cases)} справ із номером «?»: впишіть шифру з "
                 f"початкової картки кожної (на листі — друга картка в парі), далі "
                 f"nysh cases split <тека> --map {map_path}")
    return env


class CasesJoinArgs(BaseModel):
    dest: str = Field(description="тека справи, куди зібрати кадри")
    parts: list[str] = Field(default_factory=list,
                             description="частини в порядку плівок: «<тека плівки>=<перший "
                                         "файл>..<останній файл>», голова — першою")
    dry_run: bool = Field(default=False, description="лише показати, що ляже")
    undo: bool = Field(default=False, description="зняти склейку цієї теки: частини стають, "
                                                  "як були до неї")
    copy_frames: bool = Field(default=False, description="копіювати, якщо жорстке посилання "
                                                         "не створюється (інший том)")
    shifra: str = Field(default="", description="шифра справи; плівки вже прочитано — з нею "
                                                "текст переїжджає в справу")
    title: str = Field(default="", description="назва справи для паспорта")
    years: str = Field(default="", description="роки справи: «1795» або «1795-1797»")
    rebuild: bool = Field(default=True, description="перебудувати каталог справ після збирання")


@op("cases.join", summary="Зібрати справу, розірвану між плівками", args=CasesJoinArgs,
    mutates=True,
    skill="take-delivery",
    when="справа розірвана між плівками — зібрати в одну")
def cases_join(a: CasesJoinArgs) -> Envelope:
    """Справа на двох котушках («CONTINUED ON / FROM ANOTHER ROLL»): частини з
    тек плівок лягають в одну теку справи під іменами `<№>_<плівка>_<кадр>`
    (номер — за порядком частин): кадри на диску — жорсткими посиланнями, кадри
    в бакеті — маніфестом. З `shifra` справа отримує паспорт, а прочитане плівок
    — прогони справи з усіма голосами й нотатки сховища сторінок.
    """
    from nyshporka.cases import join as J
    from nyshporka.share.card import CardError, parse_years

    try:
        if a.undo:
            got = J.undo_plan(a.dest) if a.dry_run else J.undo(a.dest, rebuild=a.rebuild)
            env = ok(got)
            for why in got.get("kept") or []:
                env.warn("kept", why)
            for note in got.get("notes") or []:
                env.warn("index", note)
            return env
        if not a.parts:
            return fail("назвіть частини: --part «<тека плівки>=<перший файл>..<останній файл>»")
        pieces = [J.parse_piece(p) for p in a.parts]
        ys = parse_years(a.years) if a.years.strip() else []
        if a.dry_run:
            rows = J.plan(a.dest, pieces, shifra=a.shifra)
            return ok({"dest": a.dest, "frames": len(rows), "dry_run": True,
                       "first": rows[0]["dst"], "last": rows[-1]["dst"]})
        got = J.join(a.dest, pieces, copy=a.copy_frames, shifra=a.shifra, title=a.title,
                     years=(ys[0], ys[-1]) if ys else (None, None), rebuild=a.rebuild)
    except (J.JoinError, CardError) as exc:
        return fail(str(exc))
    env = ok(got)
    if not a.shifra:
        env.warn("passport", f"кадри зібрано; паспорт справи — nysh case {a.dest} --shifra … "
                             f"--one-case, далі nysh cases build")
    for run in got.get("voices_skipped") or []:
        why = (got.get("voices_why") or {}).get(run) or "є не в усіх частинах"
        env.warn("voice_skipped", f"голос «{run}» у справу не зведено: {why}")
    for text in got.get("warnings") or []:
        env.warn("same_case_reading", text)
    for note in (got.get("index") or {}).get("notes") or []:
        env.warn("index", note)
    return env


class CasesOwnersArgs(BaseModel):
    audit: bool = Field(default=False, description="звіт: хто читає кожен кадр котушок "
                                                   "(типова дія, коли інших не названо)")
    sync: bool = Field(default=False, description="перевести облік на власників: зняти "
                                                  "застарілий superseded, переписати прогони "
                                                  "плівок у стор лише живими сторінками")
    all: bool = Field(default=False, description="для --sync: усі котушки (без --reel/--series)")
    reel: str = Field(default="", description="лише ця котушка: DGS (9 цифр), MF (7 цифр) "
                                              "або тека котушки")
    series: str = Field(default="", description="лише котушки, чиї теки чи шифри містять "
                                                "цей фонд/опис («ANRM 211-3», «anrm_211»)")
    drop_run: str = Field(default="", description="прибрати прогін плівки з диска й стору — "
                                                  "лише коли всі його сторінки несуть справи")
    declare: str = Field(default="", description="файл декларацій JSON: дзеркала MF↔DGS і "
                                                 "покриття рівня справи (reels.json)")
    with_gap_readers: bool = Field(
        default=False, description="для --sync: не пропускати котушки, де шифра проміжку веде до "
                                   "читання справи деінде без декларації coverage (дубль)")
    with_same_key: bool = Field(
        default=False, description="для --sync: знімати superseded і з тек, під чиїм ключем є "
                                   "живе читання в іншій теці не на цій котушці")
    exclude_reels: list[str] = Field(
        default_factory=list, description="для --sync: котушки (DGS, MF чи тека), яких не "
                                          "чіпати зовсім, поки не вирішено їхні дані")
    dry_run: bool = Field(default=False, description="лише показати, що буде зроблено")
    baseline: bool = Field(
        default=False, description="для аудиту всіх котушок: прийняти його класи й пари "
                                   "«сховане під старшим» базою червоного рядка cases build "
                                   "(далі — лише приріст понад неї)")

    def only_shows(self) -> bool:
        """Аудит (жодної дії) даних не міняє: пульс простору не б'ється."""
        return not (self.sync or self.drop_run or self.declare)


@op("cases.owners", summary="Власники кадрів котушок: хто з читань кадру живе в пошуку",
    args=CasesOwnersArgs, mutates=True, long=True,
    skill="take-delivery",
    when="дублі чи кадри без читання після розкладок; дзеркала MF↔DGS; зняти прогін плівки")
def cases_owners(a: CasesOwnersArgs) -> Envelope:
    """Облік власника кадру (`cases.owners`): читання справи живе завжди,
    читання плівки — лише там, де справи цього кадру немає.

    🔴 Порядок переходу живого простору: `--audit` → `--declare` (дзеркала) →
    `--sync --dry-run` → `--sync --all`. Без декларацій `--sync` поверне в пошук
    читання MF поруч із DGS.
    """
    from nyshporka.cases import owners as OW

    acts = [n for n, on in (("sync", a.sync), ("drop_run", bool(a.drop_run)),
                            ("declare", bool(a.declare))) if on]
    if len(acts) > 1:
        return fail("одна дія за раз: --sync, --drop-run або --declare")
    try:
        if a.declare:
            return ok(OW.declare(a.declare, dry_run=a.dry_run))
        if a.drop_run:
            return ok(OW.drop_run(a.drop_run, dry_run=a.dry_run))
        if a.sync:
            if not (a.all or a.reel or a.series):
                return fail("назвіть, що переводити: --reel, --series або --all")
            got = OW.sync(reel=a.reel, series=a.series, dry_run=a.dry_run,
                          with_gap_readers=a.with_gap_readers, with_same_key=a.with_same_key,
                          exclude_reels=a.exclude_reels)
            env = ok(got)
            for g in got["held_gap"][:10]:
                env.warn("held_gap", f"{g['reel']} → {g['key']}: {g['frames']} кадрів, читач "
                                     f"{', '.join(g['readers'][:3])} — пропущено: немає "
                                     f"декларації coverage (--with-gap-readers — обхід)")
            for h in got["held_same_key"][:10]:
                env.warn("held_same_key", f"{h['dir']} ({h['run']}): {h['frames']} кадрів — "
                                          f"під тим самим ключем {h['key']} є живе читання "
                                          f"в іншій теці ({', '.join(h['readers'][:3])}): "
                                          f"та сама справа з іншої зйомки або інші сторінки "
                                          f"під тим самим номером — звірити; пропущено "
                                          f"(--with-same-key — обхід)")
            more = max(0, len(got["held_gap"]) - 10) + max(0, len(got["held_same_key"]) - 10)
            if more:
                env.warn("held_more", f"ще утримано {more} — повний перелік: --json "
                                      f"(held_gap, held_same_key, held)")
            return env
        return ok(OW.audit(reel=a.reel, series=a.series, baseline=a.baseline))
    except OW.OwnersError as exc:
        return fail(str(exc))


class CasesBatchArgs(BaseModel):
    steps_file: str = Field(
        description="файл JSON: перелік кроків, кожен — об'єкт з «op» (split | join | rozklasty) "
                    "і аргументами тієї операції: split — case_dir, map_file або parts, undo; "
                    "join — dest, parts, shifra, title, years, undo; rozklasty — teka, arkhiv")
    rebuild: bool = Field(default=True,
                          description="перебудувати каталог справ один раз у кінці пачки")


#: Крок пачки → операція й модель її аргументів.
_BATCH_OPS = {"split": "cases.split", "join": "cases.join", "rozklasty": "share.rozklasty"}


@op("cases.batch", summary="Пачка розкладок і склейок: каталог і стор — один раз на пачку",
    args=CasesBatchArgs, mutates=True,
    skill="take-delivery",
    when="розкласти чи склеїти багато тек підряд — каталог і стор раз на пачку")
def cases_batch(a: CasesBatchArgs) -> Envelope:
    """Кроки `cases.split`, `cases.join` і `share.rozklasty` по черзі, а каталог справ і
    текстовий стор — ОДИН раз у кінці (`cases.split.batch`).

    ⏱ Мірило дослідника (30.11.2026): віддача обходу (~100 плівок, ~90 справ) —
    ~30 хв. По теці кожна розкладка платила свою перебудову каталогу й свій прохід
    стору (з'єднання, перелік прогонів, робітники розбору) — ~3 хв на плівку.

    Крок, що відмовив, не зупиняє решти: його причина — у звіті, а зроблене до
    нього й після потрапляє в каталог і пошук звичайним кінцем пачки.
    """
    import json

    from nyshporka import ops as O
    from nyshporka.cases import split as SPL

    try:
        raw = json.loads(Path(a.steps_file).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return fail(f"файл кроків не читається: {exc}")
    steps = raw.get("steps") if isinstance(raw, dict) else raw
    if not isinstance(steps, list) or not steps:
        return fail("у файлі кроків немає переліку кроків (JSON-масив або {\"steps\": [...]})")
    bad = [i for i, s in enumerate(steps, 1)
           if not isinstance(s, dict) or s.get("op") not in _BATCH_OPS]
    if bad:
        return fail(f"крок(и) {bad}: «op» мусить бути одним із {sorted(_BATCH_OPS)}")
    done: list[dict[str, Any]] = []
    with SPL.batch(rebuild=a.rebuild) as kinets:
        for i, step in enumerate(steps, 1):
            name = _BATCH_OPS[str(step["op"])]
            args = {k: v for k, v in step.items() if k != "op"}
            args.pop("rebuild", None)
            if args.get("dry_run"):
                done.append({"step": i, "op": name, "ok": False,
                             "error": "проба (dry_run) у пачці не робиться — кличте операцію окремо"})
                continue
            env = O.call(name, args)
            done.append({"step": i, "op": name, "ok": env.ok, "error": env.error or "",
                         "warnings": [w.code for w in env.warnings], "data": env.data})
    failed = [d for d in done if not d["ok"]]
    out = {"steps": done, "done": len(done) - len(failed), "failed": len(failed),
           "index": kinets}
    env = ok(out) if not failed else Envelope(
        ok=False, data=out, error=f"кроків не вдалось: {len(failed)} з {len(done)}")
    for d in failed:
        env.warn("step", f"крок {d['step']} ({d['op']}): {d['error']}")
    for note in kinets.get("notes") or []:
        env.warn("index", note)
    return env


class CasesChainArgs(BaseModel):
    all: bool = Field(default=False,
                      description="показати й теки без обриву: не читані, "
                                  "прочитані частково, прочитані")
    walk: bool = Field(default=True,
                       description="обійти диск (бачить теки, покладені після "
                                   "збірки реєстру); без обходу — лише те, що "
                                   "реєстр уже знає")


# `agent=False`: стартовий перелік агента має стелю, а сюди він приходить за
# порадою — з `nysh get`, з доктора чи зі скіла — і кличе `nysh cases chain`.
@op("cases.chain", summary="Де обірвано ланцюг «скани → паспорт → каталог → прогін»",
    args=CasesChainArgs, mutates=False,
    when="де обірвано ланцюг «скани → паспорт → каталог → прогін»")
def cases_chain(a: CasesChainArgs) -> Envelope:
    """Для кожної теки зі сканами — ланка, на якій вона стоїть, і команда.

    🔴 Навіщо окрема операція: кожна ланка мовчить про сусідню. Завантажена
    тека без шифри не потрапляє в каталог, прогін по ній стає нічиїм, віддати
    її нічим — і жодне з цих місць не каже, що причина одна й лежить на початку.
    """
    from nyshporka.cases import chain as C

    if a.walk:
        rows = C.walk()
    else:
        got = C.quick()
        if got is None:
            return fail("реєстру справ ще немає — зберіть його: `nysh cases build`")
        rows = got
    lich = C.summary(rows)
    pokaz = rows if a.all else [r for r in rows if r.broken]
    env = ok({"rows": [r.as_json() for r in pokaz], "summary": lich,
              "folders": sum(1 for r in rows if r.link != C.ORPHAN_RUN),
              "broken": sum(1 for r in rows if r.broken),
              "walked": a.walk, "names": C.NAZVY})
    if lich[C.LOADER_ONLY] or lich[C.OUTSIDE_ROOTS]:
        env.warn("unregistered_downloads",
                 f"завантажених тек без реєстрації: "
                 f"{lich[C.LOADER_ONLY] + lich[C.OUTSIDE_ROOTS]} — у каталог і в "
                 "читання вони не потраплять, доки справі не дати шифру")
    return env


class CasesBuildArgs(BaseModel):
    rescan: bool = Field(default=True,
                         description="перечитати ще й диск — потрібно, коли "
                                     "з'явились нові теки, а не лише новий декод")


# `agent=False`: агент дізнається про застарілий зріз із поля `stale` в конверті
# й має пораду в ньому ж; окремий tool на це з'їдав би місце в переліку.
@op("cases.build", summary="Перезібрати реєстр справ", args=CasesBuildArgs,
    mutates=True, long=True,
    tier="core",
    when="оновити реєстр справ після будь-якої дії зі справою")
def cases_build(a: CasesBuildArgs) -> Envelope:
    """🔴 Кнопка, на яку посилались тексти, якої не було.

    Реєстр — зріз п'яти сховищ, і будь-який прогін робить його старим за
    хвилини. Про це чесно попереджав кожен перелік — і відсилав по виправлення
    в командний рядок. Для того, хто працює формами, це те саме, що не мати
    виправлення взагалі.

    Виконує роботу застосунок: на просторі в тисячу справ перезбірка триває
    десятки секунд, і синхронна відповідь означала б завислу вкладку.

    Шлях без застосунку — команда `nysh cases build`: ті самі десятки секунд,
    але в терміналі вони видимі, а не виглядають як зависання.
    """
    return fail("перезбірку веде застосунок — підніміть його командою "
                "`nysh serve` або скористайтесь `nysh cases build`")


class CaseShowArgs(BaseModel):
    case_dir: str = Field(description="тека зі сканами")


class CaseCheckArgs(BaseModel):
    case_dir: str = Field(default="", description="тека зі сканами; порожньо — не перевіряти")
    shifra: str = Field(default="", description="шифра, як її набрала людина")
    repo: str = Field(default="", description="архів окремо, коли його немає в шифрі")


# `agent=False`, `private=True` — з тієї самої причини, що в `case.show`: це
# підживлення форми, а `case_dir` береться як є.
@op("case.check", summary="Як прочиталась шифра і де лежить тека — до збереження",
    args=CaseCheckArgs, private=True,
    skill="start-research",
    when="як прочиталась шифра і куди ляже тека — до збереження паспорта")
def case_check(a: CaseCheckArgs) -> Envelope:
    """Розібрати шифру й теку, нічого не записуючи.

    🔴 Форма показувала шифру лише так, як її набрали. Чи впізнано архів, де
    фонд, а де справа — людина дізнавалась після «Зберегти», з відмови, або не
    дізнавалась зовсім: «ANRM 2-1-1741» і «2-1-1741» з архівом у селекті
    виглядали однаково правильними (холодний прохід 07.10.2026).

    🔴 Позначка «взяти теку під облік» має сенс лише для теки поза простором,
    і показувати її завжди означало пропонувати всім дію, потрібну одиницям, —
    вона читалась як «завести справу». Тож форма питає тут, де лежить тека.
    """
    from nyshporka.archives.pack import active
    from nyshporka.cases.register import RegisterError, case_path, parse_shifra, reachable

    out: dict[str, Any] = {"shifra": None, "shifra_error": "", "dir": None}
    if a.shifra.strip():
        try:
            sh = parse_shifra(a.shifra, repo_hint=a.repo, typed=True)
        except RegisterError as exc:
            out["shifra_error"] = str(exc)
        else:
            repo = active().repositories.get(sh.repo)
            out["shifra"] = {"repo": sh.repo,
                             "label": active().repo_label(sh.repo),
                             "name": getattr(repo, "name", "") or "",
                             "fond": sh.fond, "opys": sh.opys, "spr": sh.spr,
                             "text": sh.as_text()}
    if a.case_dir.strip():
        d = case_path(a.case_dir)
        exists = d.is_dir()
        out["dir"] = {"path": str(d), "exists": exists,
                      "outside": bool(exists and not reachable(d)),
                      "described": _described(d) if exists else None}
    return ok(out)


def _described(d: Path) -> dict[str, str] | None:
    """Шифра й назва з паспорта теки, якщо її вже описували.

    🔴 Форма, відкрита на вже описаній теці, була порожньою, ніби теку бачать
    уперше: людина набирала шифру вдруге і не знала, що опис уже є і що
    «Зберегти» його перепише (прохід новачка 23.10.2026).
    """
    import json

    from nyshporka.cases.register import SIDECAR

    f = d / SIDECAR
    if not f.is_file():
        return None
    try:
        m = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(m, dict) or not m.get("shifra"):
        return None
    return {"shifra": str(m.get("shifra") or ""), "title": str(m.get("title") or "")}


# `agent=False` — це підживлення форми, а не дія дослідження: агент читає опис
# через `cases.list` і `pages.status`, де він іде разом зі станом обробки.
# `private=True`: `case_dir` береться як є, тож без токена це читання опису з
# будь-якої теки диска.
@op("case.show", summary="Поточний опис теки — щоб правити, а не передруковувати",
    args=CaseShowArgs, private=True,
    skill="start-research",
    when="поточний паспорт теки — щоб виправити справу, а не передруковувати")
def case_show(a: CaseShowArgs) -> Envelope:
    """🔴 Правити наосліп — не правка.

    Форма без поточних значень змушує передруковувати весь опис заново, аби
    змінити одне слово; напівзаповнена форма при цьому виглядає як повний опис.
    Тому «змінити» починається з показу того, що вже записано.
    """
    import json

    from nyshporka.cases.register import SIDECAR, case_path

    d = case_path(a.case_dir)
    if not d.is_dir():
        return fail(f"теки немає: {d}")
    sc: dict[str, Any] = {}
    path = d / SIDECAR
    if path.is_file():
        try:
            sc = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            return fail(f"опис пошкоджено ({exc}) — виправте {path} або "
                        f"видаліть його й заведіть справу наново")
    scans = sum(1 for p in d.iterdir()
                if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".tif", ".tiff"})
    env = ok({"case_dir": str(d), "described": bool(sc), "scans": scans,
              "sidecar": sc})
    if not sc:
        env.warn("not_described",
                 "тека ще не справа: без шифри в неї немає ключа, а отже ні "
                 "обліку прочитаного, ні місця в реєстрі")
    elif not scans:
        env.warn("no_scans",
                 "опис є, а зображень у теці немає — можливо, скани лежать "
                 "у підтеці, і читання їх не побачить")
    return env


# ── облік прочитаного ────────────────────────────────────────────────────────
class PagesRecentArgs(BaseModel):
    limit: int = Field(default=9, ge=1, le=60, description="скільки справ")


@op("pages.recent", summary="Справи, де аркуші помічали оком останніми",
    args=PagesRecentArgs, mutates=False, section="research",
    when="що ми останнім дивились оком — повернутись до справи")
def pages_recent(a: PagesRecentArgs) -> Envelope:
    """Останні справи сховища сторінок — за часом зміни файлу справи.

    Екран «Переглянуте оком» був полем на порожній сторінці: щоб повернутись до
    справи, яку дивились учора, треба було пам'ятати її шифру. Читаються лише
    `limit` найсвіжіших файлів, не все сховище.
    """
    import json as _json
    import os as _os
    from datetime import datetime as _dt

    from nyshporka.pagestore import store

    root = store.pages_root()
    found: list[tuple[int, str]] = []
    if root.is_dir():
        with _os.scandir(root) as repos:
            for r in repos:
                if not r.is_dir():
                    continue
                with _os.scandir(r.path) as files:
                    for f in files:
                        if f.name.endswith(".json") and f.is_file():
                            found.append((f.stat().st_mtime_ns, f.path))
    found.sort(reverse=True)
    rows: list[dict[str, Any]] = []
    for mtime, path in found[:a.limit]:
        try:
            d = _json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        pages = d.get("pages") or {}
        rows.append({
            "key": d.get("key", ""), "shifra": d.get("shifra", ""), "title": d.get("title", ""),
            "pages": len(pages),
            "full": sum(1 for v in pages.values() if isinstance(v, dict) and v.get("status") == "full"),
            "updated": _dt.fromtimestamp(mtime / 1e9).isoformat(timespec="seconds"),
        })
    return ok({"rows": rows, "total": len(found)})


class PagesStatusArgs(BaseModel):
    case: str = Field(description="справа у будь-якому форматі")
    scans: str = Field(default="", description="кома-список сканів для точкової перевірки")


@op("pages.status", summary="Що в цій справі вже дивились оком, а що ні",
    args=PagesStatusArgs, mutates=False, section="research",
    tier="core", scope="mixed", skill="keep-records",
    when="перед відкриттям кадру — чи вже дивились цю сторінку")
def pages_status(a: PagesStatusArgs) -> Envelope:
    """🔴 Гейт перед переглядом, а не звіт після.

    Найдорожча помилка в довгій справі — передивитись ті самі аркуші вдруге:
    тисяча сторінок коштує вечора, і другий вечір на них не додає нічого. Тому
    питання «що вже бачили» ставиться до того, як щось відкривати.
    """
    from nyshporka.pagestore import store

    try:
        ref = store.resolve_case(a.case)
    except ValueError as exc:
        return fail(str(exc))
    scans = [s.strip() for s in a.scans.split(",") if s.strip()]
    st = store.case_status(ref, scans or None)
    env = ok(st)
    if not st.get("case_dir_known", True):
        # 🔴 «0 на диску» тут читалось би як «скани зникли». Насправді реєстр
        # просто ще не знає, де лежить справа, — і це лікується одним кроком.
        env.warn("case_dir_unknown",
                 "теки зі сканами цієї справи реєстр не знає, тож «на диску» "
                 "нижче — не нуль, а «невідомо»")
        # Кнопка, а не команда: обидві дії в застосунку є, і саме вони тут
        # потрібні. Текст із `nysh case …` називав крок тому, кому набирати
        # його нема де.
        env.suggest("case.register", "описати теку зі сканами цієї справи")
        env.suggest("cases.build", "або перезібрати реєстр, якщо опис уже є")
    left = st.get("unnoted_count")
    if left:
        env.suggest("pages.note",
                    f"{left} сторінок ще ніхто не заносив — переглянуте без "
                    f"запису наступна сесія перегляне заново")
    _views_elsewhere(env, ref)
    return env


def _views_elsewhere(env: Envelope, ref: Any) -> None:
    """Чужі погляди на справу — лише скільки сторінок, з міткою проєкту.

    🔴 Вміст не показується: коментар іншого проєкту — висновок під його ціль.
    Що він є, агент мусить знати й сказати людині; відкрити — лише на її
    прохання (`nysh --project …`, лише читання).
    """
    from nyshporka.pagestore import store

    try:
        found = store.views_elsewhere(ref)
    except Exception:
        return          # підсвітка — підказка, а не умова відповіді
    if not found:
        return
    if isinstance(env.data, dict):
        env.data["elsewhere"] = found
    for f in found:
        env.warn("elsewhere",
                 f"ще в проєкті «{f['project']}» ({f['name']}): коментарі до "
                 f"{f['pages']} сторінок цієї справи — не завантажено. Відкрити "
                 f"лише на прохання людини: nysh --project {f['project']} pages show …")


class PagesShowArgs(BaseModel):
    case: str = Field(description="справа у будь-якому форматі")
    scan: str = Field(default="", description="одна сторінка: голе ім'я файлу")
    rid: str = Field(default="", description="один запис за id з `records grep`")


# ⚠ `agent=False`, і це не приниження операції. Агентові ті самі дані вже
# доступні пласко (`export.case`), а `rid` він бере з `search.run` — сирий дамп
# додає йому не знання, а рядок у переліку, який модель дочитує щоразу. Форма
# «як воно лежить у сховищі» потрібна людині: коли готують звіт і треба
# показати запис цілком — із провенансом (`agent`, `noted`), якого пласка
# виписка не несе, і з підсумками книги (`tally`), які вона виключає.
@op("pages.show", summary="Показати занесене про справу як воно лежить у сховищі",
    args=PagesShowArgs, mutates=False, section="research",
    scope="mixed", skill="keep-records",
    when="що занесено про справу в сховище сторінок")
def pages_show(a: PagesShowArgs) -> Envelope:
    """Сховище справи сирим виглядом: уся справа, одна сторінка або один запис."""
    from nyshporka.pagestore import store

    if a.scan and a.rid:
        return fail("scan і rid — два різні питання: сторінка чи запис. "
                    "Постав щось одне")
    try:
        ref = store.resolve_case(a.case)
    except ValueError as exc:
        return fail(str(exc))
    cf = store.load_case(ref)
    if cf is None:
        env = ok({"case": ref.key, "shifra": ref.shifra,
                  "pages": {}, "records": []})
        env.warn("nothing_noted",
                 f"про {ref.shifra} у сховищі ще нічого немає")
        env.suggest("pages.status", "що в цій справі є на диску")
        return env
    if a.scan:
        note = cf.pages.get(a.scan)
        if note is None:
            # 🔴 Перелік сусідів, а не голе «немає». Ключ сторінки різниться
            # регістром розширення частіше, ніж здається (0030.JPG проти
            # 0030.jpg), і без переліку відмову читають як «аркуш не дивились»,
            # тобто йдуть його передивлятись.
            known = sorted(cf.pages)[:10]
            return fail(
                f"сторінку «{a.scan}» у {ref.shifra} не заносили. "
                f"Занесені: {', '.join(known) or '—'}"
                f"{'…' if len(cf.pages) > 10 else ''}")
        env = ok({"case": ref.key, "shifra": ref.shifra,
                  "page": note.model_dump(mode="json")})
        _views_elsewhere(env, ref)
        return env
    if a.rid:
        found = [r for r in cf.records if r.rid == a.rid]
        if not found:
            known = [r.rid for r in cf.records[:10]]
            return fail(
                f"запису rid={a.rid} у {ref.shifra} немає. "
                f"Наявні: {', '.join(known) or '—'}"
                f"{'…' if len(cf.records) > 10 else ''}")
        return ok({"case": ref.key, "shifra": ref.shifra,
                   "record": found[0].model_dump(mode="json")})
    env = ok(cf.model_dump(mode="json"))
    size = len(cf.pages) + len(cf.records)
    if size > 500:
        env.warn("big_dump",
                 f"{len(cf.pages)} сторінок і {len(cf.records)} записів одним "
                 f"шматком — для перегляду це забагато")
        env.suggest("export.case", "ті самі дані таблицею, колонками")
    _views_elsewhere(env, ref)
    return env


class PageNoteArgs(BaseModel):
    case: str = Field(description="справа у будь-якому форматі")
    scan: str = Field(description="голе ім'я файлу скана: 0030.JPG")
    # 🔴 Перелік значень, а не вільний рядок з «…» у поясненні. Приймається
    # рівно чотирнадцять слів, і поки схема мовчала про це, форма показувала
    # порожнє поле: людина писала «метрична» й діставала відмову переліком
    # англійських літералів. Оголошений перелік доїжджає в `/api/ops`, тож
    # вибір будується сам — і в консолі, і в будь-якого читача схеми.
    page_type: Literal[
        "birth", "marriage", "death", "confession", "revision", "census",
        "index", "title", "cover", "flyleaf", "blank", "illegible", "mixed",
        "other"] = Field(description="що це за сторінка")
    surnames: str = Field(default="", description="кома-список ЯК написано в джерелі")
    places: str = Field(default="")
    years: str = Field(default="", description="кома-список років: 1858,1859")
    sheet: str = Field(default="", description="архівний аркуш: 31зв-32")
    # Без значення — `partial` (для blank/cover/flyleaf — `full`): «повний»
    # має бути свідомим твердженням, а не тим, що лягло само.
    status: Literal["full", "partial", "skipped", "unreadable"] | None = Field(
        default=None, description="наскільки повно виписано; без значення — "
                                  "partial (blank/cover/flyleaf — full)")
    method: Literal["visual", "htr", "ocr", "hybrid", "text"] = Field(
        default="visual", description="чим читали")
    comment: str = Field(default="")
    agent: str = Field(default="", description="хто заносив")


@op("pages.note", summary="Занести переглянуту сторінку в облік", args=PageNoteArgs,
    mutates=True, section="research",
    tier="core", scope="mixed", skill="keep-records",
    when="записати переглянуту сторінку, навіть пустишку")
def pages_note(a: PageNoteArgs) -> Envelope:
    """🔴 без винятків: кожен скан, який реально відкривали, заноситься.

    Навіть якщо він виявився пустишкою. Негативний результат коштує тих самих
    очей, що й позитивний, і без запису наступна сесія перегляне той самий
    аркуш ще раз. У коментарі варто писати, чому це не те.

    ⚠ `status=full` ставиться, лише якщо виписано всі прізвища сторінки —
    інакше `partial`. Від цього залежить, чи можна довіряти нулю по цій справі.
    """
    from pydantic import ValidationError

    from nyshporka.pagestore import store
    from nyshporka.pagestore.models import NO_NAMES_TYPES, PageNote

    def _csv(v: str) -> list[str]:
        return [x.strip() for x in v.split(",") if x.strip()]

    try:
        ref = store.resolve_case(a.case)
        note = PageNote.model_validate({
            "scan": a.scan, "page_type": a.page_type,
            "surnames": _csv(a.surnames), "places": _csv(a.places),
            "years": [int(y) for y in _csv(a.years)], "sheet": a.sheet,
            "status": a.status, "method": a.method,
            "comment": a.comment, "agent": a.agent})
    except (ValidationError, ValueError) as exc:
        return fail(str(exc))
    report = store.annotate_pages(ref, [note])
    env = ok({"case": ref.key, "shifra": ref.shifra, **report.as_dict()})
    if note.status == "full" and not note.surnames             and note.page_type not in NO_NAMES_TYPES:
        env.warn("full_without_surnames",
                 "status=full означає «виписано всі прізвища сторінки», а їх "
                 "тут жодного. Якщо сторінка не порожня — це має бути partial")
    if a.method in ("htr", "text"):
        env.warn("not_eye_verified",
                 "метод каже, що читали декод, а не зображення — така гілка "
                 "успадковує чужі помилки; у коментарі варто позначити «оком не звірено»")
    from nyshporka.core import vcs as V

    V.autosave_env(env, f"Облік сторінок: {ref.key}, {note.scan}")
    return env


class PageNoteBatchArgs(BaseModel):
    case: str = Field(description="справа у будь-якому форматі")
    notes: str = Field(description="JSON-масив анотацій (PageNote) або JSON-lines")
    replace: bool = Field(default=False,
                          description="замінити наявні анотації, а не домержити")


# ⚠ `agent=False`, і це не приниження операції. Стеля агентських інструментів
# у 18 — свідомий приймач: перелік, який модель мусить дочитати до кінця, не
# росте безкарно, а два інструменти на ту саму дію («занеси сторінку» й «занеси
# сторінки») — рівно та бавовна, від якої стеля й стереже. Агент має
# `pages.note`, а масовий шлях скіли ведуть командним рядком
# (`nysh pages note-batch`), як і `records add`.
@op("pages.note_batch", summary="Занести переглянуті сторінки пачкою",
    args=PageNoteBatchArgs, mutates=True, section="research",
    scope="mixed", skill="keep-records",
    when="записати переглянуті сторінки пачкою")
def pages_note_batch(a: PageNoteBatchArgs) -> Envelope:
    """Головний масовий шлях: аркуші заносять десятками за один перегляд.

    🔴 Крива анотація НЕ забирає з собою решту. Валідні лягають, невалідні
    вертаються переліком із номером і сканом: втратити сорок сторінок через
    одну одруківку — гірше, ніж занести тридцять дев'ять і назвати сорокову.

    🔴 Ключ сторінки звіряється з ІМЕНАМИ ФАЙЛІВ на диску. Ключ без розширення
    («0106» замість «0106.jpg») проходить валідацію моделі й зі сканом не
    матчиться — сторінка, яку вже дивились оком, лишається в черзі на рендер.
    Саме так 16.08.2026 розійшлись 62 ключі у 23 справах, і побачити це можна
    лише звіркою з диском. Тека без зображень (справа з PDF) дає порожній
    перелік — там звіряти нема з чим, і мовчання правильне.
    """
    import json as _json

    from pydantic import ValidationError

    from nyshporka.pagestore import store
    from nyshporka.pagestore.models import NO_NAMES_TYPES, PageNote

    try:
        ref = store.resolve_case(a.case)
    except ValueError as exc:
        return fail(str(exc))

    raw = (a.notes or "").strip()
    items: list[Any] = []
    if raw:
        try:
            got = _json.loads(raw)
            items = got if isinstance(got, list) else [got]
        except _json.JSONDecodeError:
            # JSON-lines — агенти пишуть і так, і так, і вимагати одного
            # формату означало б завести глухий кут на рівному місці.
            try:
                items = [_json.loads(ln) for ln in raw.splitlines() if ln.strip()]
            except _json.JSONDecodeError as exc:
                return fail(f"не JSON: {exc}")

    notes: list[Any] = []
    errors: list[dict[str, Any]] = []
    for i, item in enumerate(items):
        try:
            notes.append(PageNote.model_validate(item))
        except ValidationError as exc:
            errors.append({"index": i,
                           "scan": item.get("scan") if isinstance(item, dict) else None,
                           "error": str(exc)})
    report = (store.annotate_pages(ref, notes, replace=a.replace) if notes
              else store.MergeReport(path=""))
    disk = set(store._disk_scans(ref))
    off_disk = [n.scan for n in notes if n.scan not in disk] if disk else []

    env = ok({"case": ref.key, "shifra": ref.shifra, **report.as_dict(),
              "ok": len(notes), "failed": len(errors), "errors": errors,
              "off_disk": off_disk})
    if errors:
        env.warn("some_notes_refused",
                 f"{len(errors)} анотацій не прийнято — решта {len(notes)} лягла")
    if off_disk:
        env.warn("off_disk",
                 f"{len(off_disk)} сканів немає на диску теки справи "
                 f"({', '.join(off_disk[:5])}{'…' if len(off_disk) > 5 else ''}). "
                 f"Ключ мусить збігатися з іменем файлу, інакше сторінка "
                 f"лишиться в черзі на перегляд")
    full_blank = [n.scan for n in notes if n.status == "full" and not n.surnames
                  and n.page_type not in NO_NAMES_TYPES]
    if full_blank:
        env.warn("full_without_surnames",
                 f"{len(full_blank)} сторінок занесено як «виписано всі "
                 f"прізвища» з порожнім переліком — якщо вони не порожні, це "
                 f"partial, і від цього залежить, чи можна вірити нулю по справі")
    return env


class RecordsAddArgs(BaseModel):
    case: str = Field(description="справа у будь-якому форматі")
    records: str = Field(description="JSON-масив записів (Record)")
    replace: bool = Field(
        default=False,
        description="🔴 стерти ВСІ наявні записи справи перед внесенням")
    # 🔴 Підтвердження числом, а не другим булевим. Запит «так, я певен» поруч
    # із «так, замінити» відповідається тим самим рухом і нічого не додає, а
    # питати згоди тут нема як: та сама операція йде і в браузер, і в перелік
    # агента, де діалогу немає взагалі. Число ж є в ЛИШЕ відмові — щоб його
    # підставити, треба її прочитати, а прочитавши, побачити, скільки саме
    # зникне. Сліпий повтор тієї самої команди не проходить.
    confirm: int = Field(
        default=-1,
        description="скільки записів дозволено стерти — число беруть із "
                    "відмови на replace")


@op("records.add", summary="Занести розібрані записи джерела", args=RecordsAddArgs,
    mutates=True, section="research",
    skill="keep-records",
    when="занести розібрані записи джерела з ролями")
def records_add(a: RecordsAddArgs) -> Envelope:
    """Хто/коли/батьки/восприємники — структурою, а не прозою.

    Невалідні елементи пропускаються зі звітом, валідні лягають: не втрачати
    сорок розібраних актів через одну одруківку в сорок першому.
    """
    import json as _json

    from pydantic import ValidationError

    from nyshporka.pagestore import store
    from nyshporka.pagestore.models import Record

    try:
        raw = _json.loads(a.records)
    except ValueError as exc:
        return fail(f"records не є JSON: {exc}")
    if not isinstance(raw, list):
        raw = [raw]
    try:
        ref = store.resolve_case(a.case)
    except ValueError as exc:
        return fail(str(exc))
    recs, errors = [], []
    for i, item in enumerate(raw):
        try:
            recs.append(Record.model_validate(item))
        except ValidationError as exc:
            errors.append({"index": i, "error": str(exc)[:400]})
    had = 0
    if a.replace:
        cf = store.load_case(ref)
        had = len(cf.records if cf else [])
        if a.confirm != had:
            return fail(
                f"замінення зітре {had} наявних записів справи {ref.shifra} — "
                f"повтори з confirm={had}, якщо саме цього хочеш")
    report = (store.add_records(ref, recs, replace=a.replace) if recs
              else store.MergeReport(path=""))
    env = ok({"case": ref.key, "shifra": ref.shifra, **report.as_dict(),
              "ok": len(recs), "failed": len(errors), "errors": errors,
              "erased": had if a.replace else 0})
    if a.replace and had:
        # Стерте називається числом і в успішній відповіді теж: підтвердження
        # дає згоду, а не звіт, і читач мусить побачити, що саме сталось.
        env.warn("records_replaced",
                 f"стерто {had} наявних записів справи {ref.shifra}, "
                 f"занесено натомість {len(recs)}")
    if errors:
        env.warn("some_records_refused",
                 f"{len(errors)} записів не пройшли перевірку — решта {len(recs)} "
                 f"занесені; виправте й додайте окремо")
    return env


# ── експорт ──────────────────────────────────────────────────────────────────
class ExportArgs(BaseModel):
    case: str = Field(description="справа у будь-якому форматі")
    what: Literal["acts", "records", "pages", "tally"] = Field(
        default="acts",
        description="acts — рядок=акт, ролі в колонки · records — рядок=учасник "
                    "(тут фільтрується прізвище, стан, вік) · pages · tally")


def _export_case_file(case: str) -> tuple[Any, Any] | Envelope:
    """Справа зі сховища або готовий конверт відмови — спільне для обох операцій."""
    from nyshporka.pagestore import store

    try:
        ref = store.resolve_case(case)
    except ValueError as exc:
        return fail(str(exc))
    cf = store.load_case(ref)
    if cf is None:
        return fail(f"по справі {ref.shifra} ще нічого не занесено")
    return ref, cf


def _empty_export_note(env: Envelope, shifra: str, what: str,
                       cf: Any = None) -> Envelope:
    """🔴 Порожня таблиця мусить сказати, ЧОМУ вона порожня.

    Без цього рядка вона читається як «у книзі цього немає», хоча означає
    «цього ще не вичитували»: аркуші могли бути прочитані машиною, а акти в
    поля не розібрані. Різниця тут та сама, що між нулем і відсутнім
    знаменником.

    І якщо в справі є хоч щось інше, це називається: інакше людина вирішує, що
    по справі немає нічого, маючи в сховищі перелік прізвищ по аркушах.
    """
    env.warn(
        "empty_export",
        f"у справі {shifra} немає нічого типу «{what}» — це стан обліку, а не "
        f"властивість справи: акти в поля, схоже, ще не розбирали")
    if cf is not None and what != "pages" and cf.pages:
        env.warn("pages_are_there",
                 f"але аркушів у сховищі {len(cf.pages)} — виписка «pages» "
                 f"віддасть їхні прізвища й географію вже зараз")
    return env


@op("export.case", summary="Викласти прочитане зі справи таблицею", args=ExportArgs,
    mutates=False, section="research",
    when="прочитане зі справи таблицею — для людини чи Excel")
def export_case(a: ExportArgs) -> Envelope:
    """Прочитане зі справи — у плаский вигляд, придатний до таблиці.

    🔴 Кожен рядок несе скан, а не лише текст. Виписка без посилання на аркуш —
    це переказ: перевірити його можна тільки перечитавши всю справу, тобто
    ніяк. Саме тому тут немає режиму «лише імена».

    Віддає дані; файл пише `export.write`. Самі вигляди й правила їх побудови —
    у `nyshporka.tabular`.
    """
    from nyshporka import tabular

    got = _export_case_file(a.case)
    if isinstance(got, Envelope):
        return got
    ref, cf = got

    columns, rows = tabular.build(cf, a.what)
    # Шапки їдуть разом із даними, а не складаються на боці читача: інакше
    # браузер і командний рядок називали б ті самі колонки по-різному, і
    # розійшлись би вони тихо.
    env = ok({"case": ref.key, "shifra": ref.shifra, "what": a.what,
              "columns": columns, "rows": rows,
              "labels": {c: tabular.label_for(c, a.what) for c in columns}})
    if not rows:
        _empty_export_note(env, ref.shifra, a.what, cf)
    return env


class ExportWriteArgs(BaseModel):
    case: str = Field(description="справа у будь-якому форматі")
    out: str = Field(description="куди писати файл; шлях обовʼязковий і явний")
    what: Literal["acts", "records", "pages", "tally", "all"] = Field(
        default="acts", description="«all» — усі вигляди аркушами, лише для xlsx")
    format: Literal["csv", "tsv", "xlsx"] = Field(
        default="xlsx", description="xlsx потребує openpyxl; csv/tsv — ні")
    headers: Literal["uk", "raw"] = Field(
        default="uk", description="uk — людські шапки, raw — машинні ключі полів")
    overwrite: bool = Field(
        default=False, description="дозволити перезапис наявного файлу")


# `agent=False`: файл лягає ЗА МЕЖІ простору, у теку, яку називає людина. Це
# рішення про власний архів, а не крок конвеєра, — той самий випадок, що й
# `roots.add`. Агентові лишається `export.case`: ті самі дані, без запису на
# чужий диск. Плюс стеля переліку tool'ів насичена, і місце в ній коштує
# дорожче за зручність.
# 🔴 `mutates=True`: операція пише файл за шляхом із запиту (з `overwrite`),
# і з `mutates=False` демон не вимагав токена — чужа вкладка могла затерти
# будь-який файл користувача CSV-вмістом.
@op("export.write", summary="Записати таблицю справи файлом (XLSX/CSV/TSV)",
    args=ExportWriteArgs, mutates=True, section="research",
    when="записати таблицю справи файлом XLSX, CSV чи TSV")
def export_write(a: ExportWriteArgs) -> Envelope:
    """Виписка зі справи файлом — щоб віднести її в Ексель чи чужу програму.

    🔴 Шлях обовʼязковий і нікуди не підставляється сам. Людина вивантажує, щоб
    забрати дані за МЕЖІ застосунку, і застосунок не має права вирішувати за
    неї, у якій теці вони опиняться. З тієї самої причини наявний файл не
    перезаписується мовчки.

    `mutates=False`: сховище не змінюється — файл лягає назовні.
    """
    from nyshporka import tabular

    got = _export_case_file(a.case)
    if isinstance(got, Envelope):
        return got
    ref, cf = got

    if a.what == "all" and a.format != "xlsx":
        return fail("«all» кладе кілька виглядів аркушами, а це вміє лише xlsx; "
                    f"для csv/tsv назвіть один вигляд: {', '.join(tabular.VIEWS)}")

    dest = Path(a.out).expanduser()
    if dest.exists() and not a.overwrite:
        return fail(f"{dest} уже існує; додайте overwrite, щоб перезаписати")

    views = list(tabular.VIEWS) if a.what == "all" else [a.what]
    built = [(v, *tabular.build(cf, v)) for v in views]
    human = a.headers == "uk"

    try:
        if a.format == "xlsx":
            # 🔴 Порожній вигляд аркушем не стає: аркуш «Підсумки» з самою
            # шапкою читається як «підсумків у книзі немає», хоча означає, що їх
            # не вичитували. Що саме пропущено — сказано попередженням нижче.
            # Якщо порожні всі, лишається один аркуш: файл без жодного аркуша
            # Ексель не відкриє взагалі.
            sheets = [(v, c, r) for v, c, r in built if r] or built[:1]
            report = tabular.write_xlsx(dest, sheets, human=human)
        else:
            _, columns, rows = built[0]
            report = tabular.write_delimited(
                dest, columns, rows, view=built[0][0],
                sep=tabular.SEPARATOR[a.format], human=human)
    except tabular.ExportError as exc:
        return fail(str(exc))
    except OSError as exc:
        return fail(f"не вдалося записати {dest}: {exc}")

    env = ok({"case": ref.key, "shifra": ref.shifra, "what": a.what,
              "format": a.format, **report,
              "views": [v for v, _, r in built if r]})
    if not report["rows"]:
        _empty_export_note(env, ref.shifra, a.what, cf)
    skipped = [v for v, _, r in built if not r]
    if skipped and a.what == "all" and report["rows"]:
        env.warn("views_skipped",
                 "порожні вигляди аркушами не стали: " + ", ".join(skipped))
    if report["truncated"]:
        env.warn("cells_truncated",
                 f"{report['truncated']} комірок обрізано на межі формату "
                 f"(32767 символів) — повний текст лишається у сховищі")
    if report["cleaned"]:
        env.warn("chars_stripped",
                 f"{report['cleaned']} комірок містили керівні символи, яких "
                 f"Ексель не приймає, — їх прибрано з ФАЙЛУ, не зі сховища")
    return env


# ── завантаження як довга робота ─────────────────────────────────────────────
class AcquireArgs(BaseModel):
    source: str = Field(description="id джерела")
    ref: str = Field(description="адреса справи чи плівки")
    dest: str = Field(default="", description="куди класти; порожньо = у простір")
    frames: str = Field(default="", description="діапазон «12-80»; порожньо = всі")


class CaseInfoArgs(BaseModel):
    case_dir: str = Field(description="тека зі сканами")
    script: Literal["", "latin", "cyrillic", "mixed"] = Field(
        default="", description="письмо, якщо вирішили самі")


# `agent=False`: це картка для ока перед довгою роботою. Агент не витрачає ніч
# карти й не звіряє письмо по перших сторінках — йому вистачає `read.plan`.
@op("htr.case_info", summary="Що це за справа й чим її читати — ДО прогону",
    args=CaseInfoArgs, mutates=False, section="htr",
    skill="read-case",
    when="що це за справа й якою моделлю її читати — до прогону")
def htr_case_info(a: CaseInfoArgs) -> Envelope:
    """Опис справи, письмо з причиною, покриття рушіями й розриви.

    🔴 письмо йде З причиною, і причина важить більше за саме письмо. Здогад
    із назви теки й запис у паспорті справи — різні за надійністю на порядок,
    а на екрані виглядали б однаково. Помилка тут не дає збою: вона дає
    осмислене на вигляд сміття через годину роботи.

    🔴 «Прогін є» мовчки читається як «справу прочитано». Для тримовної книги
    це неправда: один рушій закриває лише своє письмо, і половина сторінок
    лишається непрочитаною при зеленому статусі. Тому розриви називаються
    окремо від прогонів.
    """
    from nyshporka.htr import pick

    try:
        card = pick.case_info(a.case_dir, script_hint=a.script)
    except Exception as exc:
        return fail(f"картка справи недоступна ({type(exc).__name__}: {exc})")
    env = ok(card)
    if not card.get("frames"):
        env.warn("no_frames",
                 "у теці немає жодного кадру — читати нема чого. Перевірте "
                 "шлях: перегляд і читання не рекурсивні", ALERT)
    if card.get("script") == "unknown":
        env.warn("script_unknown",
                 "письмо невідоме, і це повна відповідь, а не порожня: "
                 "мовчазний здогад «кирилиця» дав би сміття, схоже на текст", ALERT)
    elif card.get("script_trust") == "folder":
        env.warn("script_guessed", card.get("script_why") or "")
    if card.get("script") == "mixed":
        env.warn("mixed_script",
                 "у справі два письма, а один рушій закриє лише своє. Обидва "
                 "закриває один прохід: кириличний прогін із латинською моделлю "
                 "третім голосом (`also: [\"latin\"]`, у формі — «латинкою теж»); "
                 "її текст ляже в сусідню теку")
    # 🔴 Розрив несе пояснення в `why` і рушій в `engine`; поля `text` у нього
    # немає, і картка показувала порожні жовті плашки «⚠» без жодного слова.
    # «Цим рушієм ще не читали» для справи, яку не читали зовсім, лише
    # повторює рядок «уже прочитано: ще не читали» — по плашці на рушій.
    names = {str(e.get("id")): str(e.get("label") or e.get("id"))
             for e in card.get("engines") or []}
    for gap in card.get("gaps") or []:
        # Рушія бракує, а модель для нього є — на картці стоїть кнопка
        # «Додати голос», і примітка поруч лише повторювала б її.
        if gap.get("kind") == "missing" and (
                not card.get("covered")
                or str(gap.get("engine") or "") in (card.get("models") or {})):
            continue
        eid = str(gap.get("engine") or "")
        why = str(gap.get("why") or gap.get("text") or "")
        # Рушій не того письма дає тихе сміття — тривога; бракує рушія — примітка.
        env.warn(str(gap.get("kind") or "gap"),
                 f"{names.get(eid, eid)}: {why}" if eid else why,
                 ALERT if gap.get("kind") == "mismatch" else NOTE)
    if not card.get("found"):
        env.suggest("case.register",
                    "описати теку — без шифри прогін не прив'яжеться до справи")
    return env


class ReadArgs(BaseModel):
    case_dir: str = Field(description="тека зі сканами (пласка, без підтек)")
    out_dir: str = Field(default="", description="куди класти текст; порожньо = у простір")
    script: Literal["", "latin", "cyrillic"] = Field(
        default="", description="письмо; порожньо = вгадати з імені теки")
    second_voice: bool = Field(
        default=True,
        description="читати ще й другим рушієм — він помиляється інакше")
    also: list[str] = Field(
        default_factory=list,
        description="ще голоси тим самим проходом: `latin` (латинська модель) "
                    "або ім'я ваг; лише для кириличного прогону. Мішане письмо "
                    "так закривається одним проходом, а не двома прогонами")
    case_key: str = Field(default="", description="шифра справи у мету прогону")
    for_project: str | None = Field(
        default=None, description="для кого прогін (підпис у меті): ім'я проєкту, "
                                  "порожньо — сама Майстерня; без поля — поточний проєкт")
    # ── важелі для досвідчених ───────────────────────────────────────────────
    # 🔴 Прокинуто рівно ті, у яких є зміряне правило користування. Ручка без
    # такого правила — пастка: її крутять навмання, а ціна помилки тут ніч
    # роботи й текст, який виглядає осмисленим.
    model: str = Field(default="", description="ваги замість добраних самим")
    limit: int = Field(default=0, ge=0, le=100_000,
                       description="лише перші N кадрів — спершу спробувати")
    pages: str = Field(default="", pattern=r"^$|^\d+(-\d+)?(,\d+(-\d+)?)*$",
                       description="діапазони кадрів: 1-50,60")
    workers: int = Field(default=1, ge=1, le=8,
                         description="скільки процесів ділять карту; "
                                     "вирішує вільна VRAM, а не ядра")
    seg_height: int = Field(default=0, ge=0, le=4000,
                            description="висота сегментації; єдиний важіль, "
                                        "що коштує якістю пошуку")
    device: str = Field(default="", description="cuda:0 · mps · cpu")


# `agent=False`: план рахує й сам `read.start`, а людині він потрібен окремо —
# щоб побачити його до того, як натисне «читати». Агентові двох tool'ів на
# одну дію не треба.
# `private=True`: `case_dir` і `out_dir` — будь-які шляхи; відповідь каже, чи тека
# існує і скільки в ній кадрів.
@op("read.plan", summary="Чим і як читатимемо цю справу — ДО запуску",
    args=ReadArgs, mutates=False, section="htr", private=True,
    skill="read-case",
    when="чим і як читатимемо справу — план прогону до запуску")
def read_plan(a: ReadArgs) -> Envelope:
    """Скільки кадрів, яке письмо, яка модель, куди ляже текст.

    🔴 Окрема операція, а не крок усередині запуску. Справа читається годинами;
    дізнатись «модель не та» або «кадрів не двадцять, а три тисячі» після
    старту означає втратити ніч. Той самий поділ, що `manifest` перед `fetch`.
    """
    from nyshporka.htr.run import EngineMissing, ReadError, plan

    try:
        # `zone`: операцію кличе застосунок, і план мусить казати те саме, що
        # скаже черга (`read.start`), — термінал має свій `nysh read` без гарду.
        p = plan(a.case_dir, out_dir=a.out_dir, script=a.script,
                 second_voice=a.second_voice, model=a.model, also=a.also, zone=True)
    except EngineMissing as exc:
        # Консоль малює з поради кнопку «Поставити рушії» поруч із відмовою.
        return fail(str(exc)).suggest("htr.install", "поставити рушії читання (~2.5 ГБ, довго)")
    except ReadError as exc:
        return fail(str(exc))
    env = ok({"plan": p.as_dict()})
    if getattr(p, "bokovi", ""):
        # Кадри PDF лежать боком: план нічого не змінює, а запуск читання
        # розгорне їх і відкладе прочитане з них (`htr.bokovi`).
        env.warn("pdf_sideways", p.bokovi, ALERT)
    if getattr(p, "form_warning", ""):
        # Клітинки ввімкнув опис справи; кадри бачить той, хто запускає, тож
        # рішення за ним (`htr.run.cells_auto_warning`)
        env.warn("cells_auto", p.form_warning)
    if getattr(p, "form_hint", ""):
        env.warn("cells_hint", p.form_hint)
    _plan_existing(env, p)
    if not a.script:
        # Здогад про письмо слабкий за побудовою — з імені теки нічого не
        # видно. Мовчазний здогад тут дав би тихе сміття.
        env.warn("script_guessed",
                 f"письмо «{p.script}» вгадано з імені теки. Помилка тут дає "
                 f"не збій, а осмислене на вигляд сміття — звірте перші "
                 f"сторінки або вкажіть письмо явно")
    if a.seg_height:
        # 🔴 Єдиний важіль, що коштує якістю, а не лише часом, — і мовчати про
        # це не можна: збій він дає не одразу, а через місяць, коли по декоду
        # шукають прізвище й не знаходять.
        env.warn("seg_height_costs_quality",
                 f"висота сегментації {a.seg_height} px: 1440 ≈ −4% слів, "
                 f"1200 ≈ −10% повноти пошуку. Це не швидкість задарма")
    if a.workers > 1:
        env.warn("workers_share_the_card",
                 f"{a.workers} процеси ділять одну карту: виграш дає вільна "
                 f"VRAM, а не ядра. Приймач — симптом (чи не впало все), а не "
                 f"секунди")
    if p.voice is None and p.script == "cyrillic":
        env.warn("single_voice",
                 "другого голосу немає — читатиме один рушій. Другий помиляється "
                 "інакше й витягує те, де перший підставив правдоподібне слово")
    return env


def _plan_existing(env: Envelope, p: Any) -> None:
    """Що вже лежить у теці, куди ляже текст, — і що з цим зробить запуск.

    🔴 Раннер у теці з текстом не перечитує, а доганяє: нова версія моделі того
    самого рушія дочитує лише відсутні сторінки (корпус змішаний, пошук не
    ламається), бо перечитувати справу щоразу задорого. Рішення свідоме, але
    його не було видно: «Читати» на повністю прочитаній справі не робило
    нічого й нічого не казало. Тепер план називає число сторінок із текстом і
    модель, що їх дала, а екран пропонує перечитати новою моделлю окремою
    текою, якщо саме цього хочуть.
    """
    from nyshporka.cloud.verify import read_meta
    from nyshporka.htr.run import completeness

    try:
        comp = completeness(p.case_dir, p.out_dir)
        prev = Path(str(read_meta(Path(p.out_dir)).get("model") or "")).name
    except Exception:
        return
    done, frames = int(str(comp["pages"])), int(str(comp["frames"]))
    model = p.model.name
    env.data.update(done_pages=done, prev_model=prev)
    if not done:
        return
    if frames and done >= frames:
        tail = (f" Перечитати моделлю {model} можна окремою текою."
                if prev and prev != model else "")
        env.warn("nothing_to_read",
                 f"усі {frames} сторінок уже мають текст ({prev or 'модель невідома'}) — "
                 f"цей запуск нічого не прочитає.{tail}", ALERT)
    elif prev and prev != model:
        env.warn("catch_up_mixed",
                 f"уже є {done} сторінок моделлю {prev}: {model} дочитає лише решту "
                 f"({frames - done}), тож корпус буде змішаний — той самий рушій, "
                 f"пошук не ламається")
    else:
        env.warn("catch_up",
                 f"уже прочитано {done} з {frames} — запуск дочитає решту")


@op("read.start", summary="Прочитати справу рукописним рушієм", args=ReadArgs,
    mutates=True, long=True, section="htr",
    tier="core", skill="read-case",
    when="прогін справи рушієм на цій машині (до ~500 сторінок)")
def read_start(a: ReadArgs) -> Envelope:
    """Ставить читання в чергу; саму роботу веде застосунок.

    Викликана поза застосунком, операція чесно каже, що черги немає, — замість
    того щоб тихо нічого не зробити.

    🔴 Синхронний шлях, який працює завжди: `nysh read <тека>`. Він читає прямо
    в процесі й друкує прогрес — так і задумано, бо прогін ставлять на ніч,
    часто по ssh. Черга ж потрібна там, де роботу замовляють з іншого вікна:
    `nysh serve`, далі `job.query`. Ця відповідь навмисно називає обидва шляхи
    до виклику (`nysh op read.start --describe`), бо дізнатись про режим
    постфактум означає витратити хід на відмову.

    ⚠ `nysh read` не ідемпотентний: другий запуск по тій самій теці б'ється з
    першим за карту. Перед стартом перевірте, чи читання вже не йде.
    """
    return fail("читання веде застосунок — підніміть його командою "
                "`nysh serve` або запустіть `nysh read <тека>`")


@op("acquire.start", summary="Завантажити справу або плівку", args=AcquireArgs,
    mutates=True, long=True, section="material",
    tier="core", skill="start-research",
    when="завантажити кадри справи чи плівки з архіву або FamilySearch")
def acquire_start(a: AcquireArgs) -> Envelope:
    """Ставить у чергу; сама робота йде у застосунку.

    🔴 Синхронно цього робити не можна навіть у CLI-подібному вигляді: справа
    буває на кілька гігабайтів, тобто на годину. Відповідь мусить бути
    посиланням на завдання, а не очікуванням.

    Шлях без черги — команда `nysh get <джерело> <ref> --out <тека>`: вона
    друкує маніфест до завантаження, тож обсяг видно перед тим, як його брати.
    Черга ж є лише в піднятому застосунку (`nysh serve`), і саме тому режим
    названо тут — щоб він був відомий до виклику, а не з відмови.
    """
    return fail("завантаження виконує застосунок — підніміть його командою "
                "`nysh serve` або скористайтесь `nysh get`")


# ── завдання ─────────────────────────────────────────────────────────────────
class JobArgs(BaseModel):
    action: Literal["list", "status", "wait", "cancel"] = "list"
    job_id: str = ""
    timeout_s: int = Field(default=30, ge=0, le=120,
                           description="скільки чекати зміни (для action=wait)")
    since: int = Field(default=0, description="курсор: віддати лише новіше за нього")
    mine: bool = Field(default=False,
                       description="лише роботи, поставлені з цього проєкту (для action=list)")


@op("job.query", summary="Стан довгих робіт: перелік, очікування, скасування",
    args=JobArgs, mutates=False,
    when="стан довгих робіт застосунку: перелік, очікування, скасування")
def job_query(a: JobArgs) -> Envelope:
    """Стан завдань — рівно там, де є черга, тобто в піднятому застосунку.

    🔴 Поза ним відповіді немає й бути не може, і це не половина функції: у
    командному рядку довга робота йде синхронно (`nysh read`, `nysh get`,
    `nysh cases build`) і сама друкує прогрес, тож питати про стан нема кого —
    він перед очима. Порожній список тут був би гіршим за відмову: «жодного
    завдання» читається як «нічого не запущено», а запущене могло крутитись у
    сусідньому вікні.
    """
    # Черга живе в демоні; без нього відповідаємо чесно, а не порожнім списком.
    from nyshporka.runtime import current_bus

    bus = current_bus()
    if bus is None:
        return fail("черга недоступна: застосунок не запущено. "
                    "Підніміть його командою `nysh serve`")
    if a.action == "list":
        from nyshporka.core import projects as P

        return ok({"jobs": [j.as_dict() for j in bus.jobs()
                            if not a.mine or P.is_mine(j.project)], "seq": bus.seq})
    if a.action in ("status", "cancel") and not a.job_id:
        return fail(f"для action={a.action} потрібен job_id")
    if a.action == "status":
        job = bus.get(a.job_id)
        return ok(job.as_dict()) if job else fail(f"немає завдання {a.job_id}")
    return fail(f"дія «{a.action}» доступна лише в запущеному застосунку")


# ── профіль дослідження ──────────────────────────────────────────────────────
#: Що саме людина втрачає без профілю. Формулювання спільне для всіх трьох
#: облич, і воно навмисно каже правду про СЬОГОДНІШНІЙ код.
#:
#: 🔴 Тут стояло «пошук працюватиме на прізвище чужого дослідження». Це було
#: не так: `q` у `search.run` обов'язкове, дефолтного прізвища в пакеті немає
#: ніде, і взятись чужому не було звідки. Фраза лишилась від конвеєра, де рід
#: жив константами в модулях (`htr/runner.py`), і лякала вигаданим ризиком —
#: заразом ховаючи справжній: без профілю всі написання прізвища доводиться
#: пригадувати щоразу самому.
NO_PROFILE = ("рід не названо: прізвище й усі його написання доведеться "
              "набирати щоразу руками — а рушій калічить саме середину слова, "
              "тож пригадати їх усі важче, ніж здається")


def _profile_payload(p: Any) -> dict[str, Any]:
    from nyshporka.core import morph

    return {"present": True,
            "name": p.name, "display": p.display, "paradigm": p.paradigm_id,
            "stems": p.stems, "roots": [r for r, _ in p.roots],
            "substrings": list(p.substrings),
            "spellings": p.all_spellings(),
            # ⚠ `ALL_`, а не `ORTHOGRAPHIES`: `spellings` нижче рахуються з
            # УСІХ основ профілю, і віддати таблиці лише з питаних означало б
            # показати перелік написань, якого таблиці під ним не пояснюють.
            "forms": {o: p.forms(o) for o in p.stems if o in morph.ALL_ORTHOGRAPHIES},
            "selftest_mode": (p.selftest or {}).get("mode", "strict"),
            # 🧭 Регіон дослідження — те, з чого маршрутизатор джерел (скіл
            # `where-to-dig`) починає, не питаючи людину щоразу: село,
            # історична назва, повіт, єпархія, конфесія; і архіви, де рід
            # уже шукали. Профіль ці поля читав давно, але назовні не віддавав —
            # тож агент ішов питати те, що вже записане.
            "places": [dict(x) for x in p.places if isinstance(x, dict)],
            "archives": [dict(x) for x in p.archives if isinstance(x, dict)],
            "years": {"from": p.years[0], "to": p.years[1]} if p.years else None}


def _profile_shell(env: Envelope) -> dict[str, Any]:
    """Довідка, потрібна формі незалежно від того, чи профіль є.

    Віддається й у порожньому стані — саме там вона й потрібна: без переліку
    парадигм і орфографій форму заведення нема з чого намалювати.
    """
    from nyshporka.core import morph
    from nyshporka.core.profile import (
        ProfileError,
        available,
        config_path,
        paradigm_choices,
        read_source,
    )

    out: dict[str, Any] = {"paradigms": paradigm_choices(),
                           "orthographies": list(morph.ORTHOGRAPHIES)}
    try:
        out["path"] = str(config_path())
        out["available"] = available()
        out["source"] = read_source()["text"]
    except ProfileError as exc:
        # Побитий файл — окремий стан, і його не можна плутати з «профілю
        # немає»: перше лікується правкою тексту, друге — заведенням.
        out["broken"] = str(exc)
        out["available"] = []
        out["source"] = _raw_text()
    return out


def _active_name() -> str:
    """Ім'я профілю, який шукається зараз. Порожньо — жодного."""
    from nyshporka.core.profile import ProfileError, active
    from nyshporka.core.workspace import WorkspaceError

    try:
        return active().name
    except (ProfileError, WorkspaceError):
        return ""


def _raw_text() -> str:
    """Текст конфігу повз розбір — щоб редактор показав те, що не парситься."""
    from nyshporka.core.profile import config_path

    try:
        path = config_path()
        return path.read_text(encoding="utf-8") if path.is_file() else ""
    except Exception:
        return ""


# `agent=False` — це конфіг дослідження, а не дія. Читається файлом.
@op("profile.show", summary="Чий рід шукаємо: форми, корені, парадигма",
    scope="project",
    when="чий рід шукаємо: форми, корені, парадигма")
def profile_show(_: NoArgs) -> Envelope:
    """Профіль або чесна відповідь, що його ще немає.

    🔴 «Профілю ще немає» — НОРМАЛЬНИЙ стан щойно створеного простору, а не
    відмова: `nysh init` його не створює, шаблону в комплекті теж немає. Доти
    операція повертала `fail`, а конверт відмови не має `data` — тобто саме
    тоді, коли треба намалювати форму заведення, екран не діставав ні переліку
    парадигм, ні шляху до файла, ні кнопки. Та сама вада вже виправлена в
    `cases.list` («реєстру ще немає»), і формулювання там записане дослівно:
    вихід зникав саме тоді, коли був потрібен.

    Відмовою лишається тільки те, що справді відмова: немає простору.
    """
    from nyshporka.core.profile import ProfileError, active
    from nyshporka.core.workspace import WorkspaceError

    try:
        shell = _profile_shell(ok())
    except WorkspaceError as exc:
        return fail(str(exc))
    try:
        p = active()
    except ProfileError as exc:
        env = ok({"present": False, "why": str(exc), **shell})
        env.warn("no_profile", NO_PROFILE)
        env.suggest("profile.set", "назвати рід — прізвище й написання")
        return env
    except WorkspaceError as exc:
        return fail(str(exc))
    return _warn_uncovered(ok({**_profile_payload(p), **shell}), p)


def _warn_uncovered(env: Envelope, p: Any) -> Envelope:
    """Сказати вголос, що частина написань не породжується.

    🔴 Без цього втрата не має ЖОДНОЇ ознаки: список написань виглядає повним,
    бо коротшим він і мав би бути — просто в ньому немає цілої орфографії.
    """
    gap = p.uncovered_orthographies()
    if gap:
        env.warn("paradigm_gap",
                 f"парадигма «{p.paradigm_id}» не має таблиці для: "
                 f"{', '.join(gap)} — основа задана, а написання цими "
                 f"орфографіями не породжуються й не шукаються")
    return env


def _warn_stems(env: Envelope, p: Any) -> Envelope:
    """Яких основ бракує — і що саме через це не шукається.

    🔴 Дореформена орфографія відділена від решти навмисно. Доти вона стояла
    поруч із польською в одному списку й з одним текстом («цими написаннями
    прізвище не шукатиметься»), тобто подавалась як ще одна необов'язкова
    орфографія. Насправді для справ Російської імперії до 1918 року вона
    ЄДИНА орфографія джерела: метрики, сповідки, ревізії писані нею суцільно.
    Профіль без цієї основи покриває весь той матеріал на нуль — і саме це
    речення в попередженні мусить стояти, бо інакше людина відкладає крок,
    ціна якого — всі знахідки XIX століття.
    """
    from nyshporka.core.profile import prereform_hint

    stems = dict(env.data.get("stems") or {})
    if not stems.get("ru_prereform"):
        hint, doubt = prereform_hint(stems.get("uk") or stems.get("ru_modern") or "")
        how = (f" Основа тут схожа на «{hint}» — задати: "
               f"`nysh profile init {p.display or p.name} --orth ru_prereform "
               f"--paradigm {p.paradigm_id}`."
               + (f" Увага: {doubt}." if doubt else "") if hint else
               " Основу треба взяти з самого документа: перенести її правилом "
               "не можна (ѣ, и/і, ъ ставились не за сучасним написанням).")
        env.warn("stem_prereform",
                 "основи «рос. до 1918» (ru_prereform) немає — а це основна орфографія "
                 "джерел до 1918 року: метрики, сповідки й ревізії писані нею "
                 "суцільно, тобто по них пошук не працюватиме зовсім." + how)
    if not stems.get("pl"):
        # ⚠ Окремо й тихіше: латинка потрібна не в кожному дослідженні —
        # римо-католицькі метрики, шляхетські виводи, польські архіви.
        env.warn("stems_partial",
                 "основи «лат.» (pl) немає — латинські написання (костельні книги, "
                 "шляхетські справи) не шукатимуться")
    return _warn_uncovered(env, p)


class ProfileSetArgs(BaseModel):
    display: str = Field(description="прізвище, як воно пишеться: Сікорський")
    name: str = Field(default="", description="ключ профілю; типово — з прізвища")
    # 🔴 Перелік будується з реєстру, а не переписується. Доти він стояв
    # літералом і тут, і в довідці CLI, і в шаблоні скіла — три копії, які при
    # додаванні парадигми мовчки застарівають, причому третя їде в дистрибутиві.
    paradigm: str = Field(default="adj_skyi", description=morph.paradigm_ids())
    orth: str = Field(default="uk",
                      description="якою орфографією подано прізвище: "
                                  "uk | ru_modern | ru_prereform | pl")
    stems: dict[str, str] = Field(
        default_factory=dict,
        description="орфографія → ОСНОВА без закінчення: {'pl': 'Liszczyn'}")
    roots: list[str] = Field(default_factory=list,
                             description="корені для фаззі-пошуку")
    substrings: list[str] = Field(
        default_factory=list, description="куски, за якими прізвище впізнається")


# 🔴 `agent=False`, як і в `profile.show`. Прізвище й написання питаються в
# людини, а не виводяться з назви теки чи з першої знайденої справи — це
# записано в скілі окремим 🛑. Агентові лишається командний рядок, де той самий
# запис іде через цю саму операцію.
@op("profile.set", summary="Назвати рід: прізвище, парадигма, основи",
    args=ProfileSetArgs, mutates=True,
    scope="project", skill="start-research",
    when="назвати рід: прізвище, форми, основи для пошуку")
def profile_set(a: ProfileSetArgs) -> Envelope:
    """Завести профіль або оновити поля, які показує форма.

    🔴 Не переписує файл, писаний рукою. Подробиці й приймач — у `core.profile.save`.
    """
    from nyshporka.core.profile import ProfileError, resolve, save
    from nyshporka.core.workspace import WorkspaceError

    try:
        # 🔴 «Поля не було» ≠ «поле порожнє». Форма надсилає `stems` завжди й
        # тому авторитетна; командний рядок його не надсилає взагалі — і саме
        # там мовчазне «порожньо» стирало основу, задану попереднім прогоном.
        sent = "stems" in a.model_fields_set
        res = save(a.name, a.display, paradigm=a.paradigm, orth=a.orth,
                   stems=dict(a.stems) if sent else None, roots=list(a.roots),
                   substrings=list(a.substrings))
    except (ProfileError, WorkspaceError) as exc:
        env = fail(str(exc))
        env.suggest("profile.source", "правити текстом — форма тут не пройде")
        return env
    # 🔴 Показуємо ТОЙ профіль, який щойно записали, а не активний. Другий
    # профіль у файлі активним не стає (`fallback` уже стоїть), і віддавати
    # замість нього чужий означало б показати людині чуже прізвище рівно в
    # мить, коли вона зберегла своє.
    try:
        wrote = resolve(res["name"])
    except ProfileError as exc:
        return fail(str(exc))
    env = ok({**res, **_profile_payload(wrote)})
    from nyshporka.core.workspace import name_after_clan

    renamed = name_after_clan(wrote.display or wrote.name)
    if renamed:
        env.data["workspace_name"] = renamed
    if wrote.name != _active_name():
        env.warn("not_active",
                 f"профіль «{wrote.name}» записано, але шукається зараз інший — "
                 f"активний задає `fallback` у файлі")
    return _warn_stems(env, wrote)


class ProfileWhereArgs(BaseModel):
    name: str = Field(default="", description="ключ профілю; типово — активний")
    places: list[dict[str, Any]] | None = Field(
        default=None, max_length=60,
        description="села: [{name, also: [інші назви], uezd: повіт}]; не передано — не чіпати, [] — прибрати всі")
    archives: list[dict[str, Any]] | None = Field(
        default=None, max_length=60, description="архіви й фонди: [{repo: DAHMO, fond: 315}]")
    years_from: int | None = Field(default=None, description="роки пошуку: від")
    years_to: int | None = Field(default=None, description="роки пошуку: до")

    def only_shows(self) -> bool:
        return self.places is None and self.archives is None and self.years_from is None \
            and self.years_to is None


@op("profile.where", summary="Де шукати рід: села, роки, архіви",
    args=ProfileWhereArgs, mutates=True,
    scope="project", skill="start-research",
    when="записати села роду, роки пошуку й архіви з фондами")
def profile_where(a: ProfileWhereArgs) -> Envelope:
    """Регіон дослідження у профіль роду — лише передані поля, решта як була."""
    from nyshporka.core.profile import ProfileError, resolve, save_where
    from nyshporka.core.workspace import WorkspaceError

    years = None
    if a.years_from is not None or a.years_to is not None:
        years = (a.years_from, a.years_to)
    try:
        res = save_where(a.name, places=a.places, archives=a.archives, years=years)
        wrote = resolve(res["name"])
    except (ProfileError, WorkspaceError) as exc:
        env = fail(str(exc))
        env.suggest("profile.source", "правити текстом")
        return env
    return ok({**res, **_profile_payload(wrote)})


class ProfileSourceArgs(BaseModel):
    text: str = Field(default="",
                      description="новий текст конфігу; порожньо — лише прочитати")


@op("profile.source", summary="Конфіг роду як текст: прочитати або записати",
    args=ProfileSourceArgs, mutates=True,
    tier="rare", scope="project")
def profile_source(a: ProfileSourceArgs) -> Envelope:
    """Сирий YAML — для полів, яких форма не знає.

    ⚠ `mutates=True` навіть на читанні: одна операція з двома режимами інакше
    оминала б перевірку токена в тому режимі, який пише. Дешевше оголосити її
    мутувальною, ніж розводити на дві й пояснювати, чим вони різняться.

    🔴 Порожній `text` НЕ означає «стерти файл». Стерти конфіг випадковою
    відправкою порожньої форми — саме той клас втрати, після якого не лишається
    ні даних, ні сліду; порожнеча тут читається як «покажи, що там».
    """
    from nyshporka.core.profile import ProfileError, read_source, write_source
    from nyshporka.core.workspace import WorkspaceError

    try:
        if not a.text.strip():
            env = ok({"written": False, **read_source()})
            env.warn("read_only", "показано як є — записано нічого не було")
            return env
        res = write_source(a.text)
    except (ProfileError, WorkspaceError) as exc:
        return fail(str(exc))
    env = ok({"written": True, **res, **read_source()})
    env.suggest("profile.show", "звірити написання, які з цього вийшли")
    return env


# ── архіви ───────────────────────────────────────────────────────────────────
class FondArgs(BaseModel):
    repo: str = Field(description="код архіву, напр. DAHMO")
    fond: str = Field(description="номер фонду")


# `agent=False` — довідка про фонд: потрібна раз на дослідження й читається
# з паку архівів. У переліку tool'ів вона з'їдала б місце, яке модель мусить
# дочитати до кінця.
@op("archive.fond", summary="Що відомо про фонд: губернія, опис за замовчуванням",
    args=FondArgs, section="material",
    skill="keep-fond",
    when="що відомо про фонд: губернія, опис за замовчуванням, ключ справи")
def archive_fond(a: FondArgs) -> Envelope:
    from nyshporka.archives import active
    from nyshporka.library import default_opys

    pk = active()
    f = pk.fonds.get((a.repo.upper(), a.fond))
    data = {"repo": a.repo.upper(), "repo_label": pk.repo_label(a.repo),
            "fond": a.fond, "known": f is not None,
            "name": f.name if f else "", "guberniya": pk.guberniya(a.repo, a.fond),
            "default_opys": default_opys(a.repo.upper(), a.fond),
            "note": f.note if f else ""}
    env = ok(data)
    if f is None:
        env.warn("unknown_fond",
                 f"фонд {a.repo.upper()} {a.fond} невідомий паку — правила за "
                 f"замовчуванням можуть не підійти")
    return env


class ArchiveAddArgs(BaseModel):
    code: str = Field(description="внутрішній код: латиниця й цифри (DAKO)")
    label: str = Field(description="скорочення, яким його пишуть у шифрі (ДАКО)")
    name: str = Field(default="", description="повна назва архіву")
    country: str = Field(default="UA", description="код країни")


# `agent=False` — перелік архівів агент бачить у відмовах операцій і в довідці
# про фонд; окремим tool'ом він з'їдав би місце в переліку, який модель мусить
# дочитати до кінця. А от екранові він потрібен: без нього форма заведення
# справи вимагає значення зі списку, якого ніде не показано.
@op("archives.list", summary="Які архіви застосунок знає",
    section="material",
    skill="start-research",
    when="які архіви знає застосунок і що в кожному можна взяти")
def archives_list(_: NoArgs) -> Envelope:
    """Склад паку архівів — для селекта у формі й для довідки.

    🔴 Список був закритий і невидимий одночасно: валідатор шифри вимагав
    назву саме звідси, а показати його не було де. Дослідник із незнайомим
    архівом упирався в глухий кут і не мав як зрозуміти, що взагалі приймається.
    """
    from nyshporka.archives import active

    pk = active()
    rows = [{"code": code, "label": r.label, "name": r.name,
             "country": r.country,
             # Канонічний код: два записи одного архіву («ДАВіО») мусять
             # показуватись як один вибір, а не як два однакові рядки.
             "canon": pk.canon_repo(code)}
            for code, r in sorted(pk.repositories.items(),
                                  key=lambda kv: kv[1].label)]
    # ⚠ Звичайний цикл, а не `or seen.add(...)` у включенні: той ідіом
    # спирається на те, що `add` віддає `None`, тобто читається як побічний
    # ефект, замаскований під умову. Тут це ще й не проходить перевірку типів.
    seen: set[str] = set()
    uniq: list[dict[str, Any]] = []
    for r in rows:
        if r["canon"] not in seen:
            seen.add(str(r["canon"]))
            uniq.append(r)
    return ok({"archives": uniq, "total": len(uniq),
               "overlay": str(_overlay_or_empty())})


def _overlay_or_empty() -> str:
    from nyshporka.archives import pack as PK

    try:
        p = PK.overlay_path()
    except Exception:
        return ""
    return str(p) if p.is_file() else ""


@op("archive.add", summary="Додати архів, якого застосунок ще не знає",
    args=ArchiveAddArgs, mutates=True, section="material",
    tier="rare")
def archive_add(a: ArchiveAddArgs) -> Envelope:
    """Дописати архів у накладку простору.

    🔴 Досі це вміла лише правка YAML руками, і застосунок про неї не казав
    ніде. Дослідник із польським чи білоруським архівом не заводив справу через
    інтерфейс узагалі — валідатор шифри вимагав назву зі списку, поповнити який
    з екрана було нічим.
    """
    from nyshporka.archives.pack import PackError, add_repository

    try:
        path = add_repository(a.code, a.label, a.name, a.country)
    except PackError as exc:
        return fail(str(exc))
    except Exception as exc:
        return fail(f"не вдалося дописати архів ({type(exc).__name__}: {exc})")
    env = ok({"code": a.code.upper(), "label": a.label, "path": str(path)})
    env.warn("local_only",
             f"архів записано у ваш простір ({path}), а не у вбудований пак. "
             f"Він поїде разом із простором, але колезі, який працює у своєму, "
             f"буде невідомий — там його треба додати так само.")
    return env


# ── рушії читання ────────────────────────────────────────────────────────────
class EnvArgs(BaseModel):
    venv: str = Field(default="", description="тека середовища рушіїв; "
                                              "порожньо — узяти з простору")


# 🔴 `agent=False` — діагностика. У агента для неї є `nysh doctor`, який каже
# більше й одним викликом; тримати її ще й окремим tool'ом означає з'їдати
# місце в переліку, який модель мусить дочитати до кінця.
# `private`: `venv` із запиту стає шляхом до інтерпретатора, який ЗАПУСКАЄТЬСЯ
# для проби — таке без токена чужій вкладці давати не можна.
@op("htr.env", summary="Чи готове середовище рушіїв читання", args=EnvArgs, private=True, section="htr",
    skill="read-case",
    when="чи готове середовище рушіїв читання на цій машині")
def htr_env(a: EnvArgs) -> Envelope:
    from nyshporka.core.workspace import WorkspaceError
    from nyshporka.htr import env as E
    from nyshporka.setup import doctor as doc

    if a.venv:
        venv = Path(a.venv)
    else:
        try:
            # 🔴 Шлях до рушіїв рахує `doctor.engine_venv()`, і лише вона.
            # Власна арифметика тут ігнорувала і `NYSHPORKA_HTR_VENV`, і наявну
            # `.venv_kraken` — тобто та сама машина відповідала по-різному
            # залежно від того, спитали `nysh doctor` чи цей tool, і розбіжність
            # виглядала як «в агента зламано середовище».
            venv = doc.engine_venv()
        except WorkspaceError as exc:
            return fail(str(exc))
    rep = E.inspect(venv)
    env = ok({"ok": rep.ok, "python": str(rep.python or ""), "kraken": rep.kraken,
              "torch": rep.torch, "cuda": rep.cuda, "capability": rep.capability,
              "mps": rep.mps, "missing": list(rep.missing)})
    for p in rep.problems:
        env.warn("engine_problem", p)
    if rep.missing:
        env.warn("engine_incomplete",
                 f"бракує: {', '.join(rep.missing)} — рушій із цими залежностями "
                 f"не запуститься")
    return env


# 🔴 Рушії ставились лише командою терміналу. Перевірка машини, помилка
# «середовище рушіїв не готове» й «Що зробити?» відсилали до `nysh htr install`,
# а кнопка «Форма» в палітрі відкривала вікно з тією самою командою (прохід
# новачка 23.10.2026). Довга робота, бо torch під карту — це гігабайти.
@op("htr.install", summary="Поставити рушії читання на цю машину (~2.5 ГБ)",
    mutates=True, long=True, section="htr", skill="read-case",
    when="поставити рушії читання на цю машину")
def htr_install(_: NoArgs) -> Envelope:
    """Те саме, що `nysh htr install`: окреме середовище рушіїв поруч із простором."""
    from nyshporka.core import progress
    from nyshporka.core.workspace import WorkspaceError
    from nyshporka.htr import env as E
    from nyshporka.setup import doctor as doc

    try:
        venv = doc.engine_venv()
    except WorkspaceError as exc:
        return fail(str(exc))
    progress.report(0, 1, "збираю середовище рушіїв — це довго")
    try:
        rep = E.setup(venv)
    except (E.ToolMissing, E.UntrustedMount) as exc:
        return fail(str(exc))
    progress.report(1, 1, "")
    env = ok({"ok": rep.ok, "python": str(rep.python or ""), "kraken": rep.kraken,
              "torch": rep.torch, "cuda": rep.cuda, "mps": rep.mps,
              "missing": list(rep.missing)})
    for p in rep.problems:
        env.warn("engine_problem", p)
    if rep.missing:
        env.warn("engine_incomplete", f"бракує: {', '.join(rep.missing)}")
    return env if rep.ok else fail(
        "рушії не зібрались: " + ("; ".join(rep.problems) or ", ".join(rep.missing)
                                  or "причини не названо"))


# ── секції застосунку ────────────────────────────────────────────────────────
# 🔴 Обидві `agent=False`, і це рішення, а не недогляд. Перелік агентських
# tool'ів має стелю (див. `tests/test_reference_tabs`): далі модель перестає
# дочитувати описи й починає вгадувати. Переналаштування самого застосунку —
# не та річ, заради якої її рухати; для цього в агента є командний рядок.
class SectionsSetArgs(BaseModel):
    preset: str = Field("", description="пресет: catalog | amateur | researcher | lab")
    enable: list[str] = Field(default_factory=list, description="увімкнути секції")
    disable: list[str] = Field(default_factory=list, description="вимкнути секції")


def _sections_payload() -> dict[str, Any]:
    from nyshporka.core import sections as S
    from nyshporka.core.ops import REGISTRY
    from nyshporka.core.workspace import workspace

    active = workspace().sections
    in_use = REGISTRY.sections_in_use()
    rows = []
    for sec in S.all_sections():
        n = sum(1 for o in REGISTRY.all() if o.section == sec.id)
        rows.append({
            "id": sec.id, "label": sec.label(), "label_en": sec.label_en,
            "why": sec.why(), "why_en": sec.why_en,
            "required": sec.required, "active": sec.id in active,
            "ops": n,
            # Порожня секція не показується: вкладка без вмісту — обіцянка без входу.
            "visible": sec.id in in_use,
            "screens": list(S.screens_of(sec.id)),
        })
    # 🔴 Знаки їдуть звідси, а не з переліку у фронті. Кнопки навігації будує
    # браузер, і другий список іконок у ньому розходився б із `brand.yaml`
    # тихо: додався б екран — і кнопка виявилась би без знака поряд з
    # оформленими, тобто виглядала б зламаною.
    from nyshporka.brand import active as _brand

    b = _brand()
    ws = workspace()
    return {"sections": rows, "preset": S.preset_of(active),
            # Бічне меню консолі — блоки й групи (`core.sections.NAV_GROUPS`).
            "nav": [{"id": g.id, "label": g.label(), "label_en": g.label_en,
                     "block": g.block, "fold": g.fold, "screens": list(g.screens)}
                    for g in S.NAV_GROUPS],
            "blocks": list(S.BLOCKS),
            # Шар даних екрана — мітка «де я» в заголовку сторінки.
            "layers": dict(S.LAYERS),
            "project_screens": sorted(S.PROJECT_SCREENS),
            "screen_action": dict(S.SCREEN_ACTION),
            # Майстерня без проєкту: проєктних вкладок немає, а перехід на
            # проєктний екран пропонує вибрати проєкт.
            "hub_only": bool(ws.hub_only and ws.project is None),
            "presets": {n: sorted(s) for n, s in S.PRESETS.items()},
            "screens": dict(S.SCREENS),
            # Куди вести з поради «→ далі: <операція>». Конверт називає
            # операцію, а людині треба екран — без цієї мапи браузер може лише
            # надрукувати ім'я, тобто сказати те, чого не натиснеш.
            "op_screen": dict(S.OP_SCREEN),
            "glyphs": {"screens": dict(b.screen_glyphs),
                       "sections": dict(b.section_glyphs)},
            # Значок спрайта поруч із емодзі, а не замість нього: емодзі
            # лишається для терміналу й README, де спрайта немає, а у вікні
            # малюється лінійний знак — він бере `currentColor` і тому не
            # лишається різнобарвною плямою на пофарбованій активній вкладці.
            "icons": {"screens": dict(b.screen_icons),
                      "sections": dict(b.section_icons)}}


# 🔴 `mixed`, а не `project`: у Майстерні без проєкту консоль теж будує шапку з
# цієї довідки, і відмова «оберіть проєкт» лишала її взагалі без навігації (смок
# хвилі 7а). Без проєкту діє набір Майстерні, у проєкті — свій.
@op("sections.show", summary="Які частини застосунку ввімкнено",
    scope="mixed",
    when="які частини застосунку ввімкнено")
def sections_show(_: NoArgs) -> Envelope:
    from nyshporka.core.workspace import WorkspaceError, workspace

    try:
        ws = workspace()
    except WorkspaceError as exc:
        return fail(str(exc))
    env = ok(_sections_payload())
    problem = ws.profile[2]
    if problem:
        env.warn("sections_profile",
                 f"профіль секцій у {ws.marker.name} не прочитано "
                 f"({problem}) — діє набір за замовчуванням")
    return env


@op("sections.set", summary="Увімкнути або вимкнути частини застосунку",
    args=SectionsSetArgs, mutates=True,
    scope="mixed",
    when="увімкнути чи вимкнути частини застосунку")
def sections_set(a: SectionsSetArgs) -> Envelope:
    from nyshporka.core import sections as S
    from nyshporka.core.workspace import WorkspaceError, set_sections, workspace

    try:
        current = workspace().sections
    except WorkspaceError as exc:
        return fail(str(exc))

    if a.preset:
        try:
            target = set(S.preset_sections(a.preset))
        except S.SectionError as exc:
            return fail(str(exc))
    else:
        target = set(current)
    bad = S.unknown([*a.enable, *a.disable])
    if bad:
        return fail(f"невідомі секції: {', '.join(bad)}. "
                    f"Є: {', '.join(sorted(S.ids()))}")
    target |= set(a.enable)
    # 🔴 Обов'язкову секцію не знімаємо навіть на пряме прохання: без неї
    # лишається шапка без жодного екрана, до якого можна дійти.
    refused = sorted(set(a.disable) & S.required_ids())
    target -= set(a.disable) - S.required_ids()

    try:
        active = set_sections(target)
    except (S.SectionError, WorkspaceError, OSError) as exc:
        return fail(f"не вдалось записати профіль: {exc}")

    env = ok(_sections_payload())
    for sid in refused:
        sec = S.get(sid)
        env.warn("section_required",
                 f"секцію «{sec.label() if sec else sid}» вимкнути не можна — "
                 f"без неї застосунок лишається без жодного екрана")
    # Порожню секцію вмикати не заборонено — але сказати про це треба, інакше
    # людина ввімкне «Лабораторію» й шукатиме, чому в шапці нічого не додалось.
    from nyshporka.core.ops import REGISTRY

    for sid in sorted((active - S.required_ids()) - REGISTRY.sections_in_use()):
        sec = S.get(sid)
        env.warn("section_empty",
                 f"секція «{sec.label() if sec else sid}» ще порожня — "
                 f"операцій у ній немає, тож в UI вона не з'явиться")
    return env
