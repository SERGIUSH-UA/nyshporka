"""CLI хмарного прогону: `nysh cloud hosts | plan | prepare | start | state |
fetch | verify | stop`, а для оренди — `nysh cloud go` і `nysh cloud rent`.

`go` — ті самі кроки одним заходом, для випадку, де людини поруч немає: машина
орендується, тож між «почали» й «погасили» не має лишитись жодного кроку, який
хтось мусить згадати зробити.

Решта команд навмисно дрібні й повторювані. Захід триває годинами, і єдиний спосіб
пережити обрив, закритий ноутбук і Ctrl+C — щоб кожен крок можна було просто
викликати ще раз: `start` підхопить свою роботу, `fetch` докачає, `verify`
нічого не змінить.

🔴 Порядок `fetch → verify → stop` тут не рекомендація, а перевірка в коді:
`stop` відмовляється гасити машину, поки роботу не звірено.

🔴 Секції «Читання» ці команди не вимагають — і це рішення, а не недогляд.
`nysh read` вимагає її законно: без локального рушія читати нічим. Але хмарний
прогін існує рівно для тих, у кого рушія немає й не буде — ноутбук на два ядра,
машина без карти, небажання тягнути 2.5 ГБ `torch` заради роботи, яка все одно
поїде кудись. Вимагати тут `nysh sections enable htr` означало б замкнути двері,
до яких людина прийшла. Ваги при цьому потрібні (їх і везуть) — але вони не
рушій і не важать гігабайтів.
"""
from __future__ import annotations

import subprocess
import time
from typing import Any

import typer
from rich.markup import escape

from nyshporka import brand
from nyshporka.cloud.base import Box, CloudError
from nyshporka.cloud.plan import CloudPlan
from nyshporka.cloud.state import RunState
from nyshporka.core.routes import route

app = typer.Typer(help="Прогін справи на іншій машині.", no_args_is_help=True)
hosts_app = typer.Typer(help="Машини, на яких можна читати.", no_args_is_help=True)
app.add_typer(hosts_app, name="hosts")
rent_app = typer.Typer(
    help="Оренда машини: ключ провайдера, баланс і що зараз тарифікується.",
    no_args_is_help=True)
app.add_typer(rent_app, name="rent")

console = brand.console()

#: `rent status`: стеля на одне питання наглядачеві й на всі разом, с. Наглядач,
#: що не відповів, — «спитати не вдалось», а не причина висіти.
ASK_ONE_SUPERVISOR_SEC = 20.0
ASK_SUPERVISORS_SEC = 60.0
#: Скільки заходів назвати поіменно в «чиї машини — неповно».
OWNER_UNKNOWN_SHOWN = 5


def _say(text: str) -> None:
    console.print(text)


def _plural(n: int, one: str, few: str, many: str) -> str:
    """«1 процес · 2 процеси · 5 процесів» (`utils.plural`)."""
    from nyshporka.utils.plural import plural

    return plural(n, one, few, many)


def _size(nbytes: int) -> str:
    """Обсяг у тих одиницях, у яких він читається.

    «0.00 ГБ» на дрібній справі — не число, а шум: воно не відрізняє двадцяти
    кадрів від двохсот, а саме за обсягом обирається канал передачі.
    """
    if nbytes >= 1_000_000_000:
        return f"{nbytes / 1e9:.2f} ГБ"
    if nbytes >= 1_000_000:
        return f"{nbytes / 1e6:.0f} МБ"
    return f"{nbytes / 1e3:.0f} КБ"


def _need_run(run_id: str) -> RunState:
    """Захід за іменем, або єдиний незавершений (`control.need_run`)."""
    from nyshporka.cloud import control as CTL

    try:
        return CTL.need_run(run_id)
    except CTL.NoRun as exc:
        if run_id:
            raise typer.BadParameter(str(exc)) from None
        console.print(f"[err]{escape(str(exc))}[/err]")
        raise typer.Exit(code=exc.code) from None


# ── машини ───────────────────────────────────────────────────────────────────
@hosts_app.command("list")
@route("cloud hosts list", tier="rare", skill="run-case-remote")
def hosts_list(as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)")) -> None:
    """Які машини записані й які бекенди доступні."""
    from nyshporka.cloud import registry as REG
    from nyshporka.cloud.ssh import load_hosts
    from nyshporka.cloud.transfer import load_storage

    reg = REG.load()
    rows = load_hosts()
    storage = load_storage()
    if as_json:
        console.print_json(data={
            "backends": [{"id": b.id, "label": b.label, "caps": sorted(b.caps)}
                         for b in reg.all()],
            "broken": [{"name": n, "why": w} for n, w in reg.broken],
            "hosts": [h.as_dict() for h in rows],
            "storage": storage.bucket if storage else ""})
        return

    console.print("[bold]бекенди[/bold]")
    for b in reg.all():
        caps = ", ".join(sorted(b.caps)) or "без оренди"
        console.print(f"  ✅ {b.id} — {b.label} [muted]({caps})[/muted]")
    for name, why in reg.broken:
        # Ховати зламані плагіни не можна: «мого способу немає в списку» інакше
        # не має пояснення.
        console.print(f"  [err]🔴 {name} — не завантажився: {why}[/err]")

    console.print("\n[bold]машини[/bold]")
    if not rows:
        console.print("  [muted]жодної. Додати: "
                      "nysh cloud hosts add <ім'я> <user@host[:порт]>[/muted]")
    for h in rows:
        iron = (f" · {h.cores:g} ядер, {h.vram_gb:g} ГБ карти"
                if h.cores or h.vram_gb else "")
        console.print(f"  {h.name} → {h.target}{iron}")
    if storage:
        console.print(f"\nсховище: {storage.bucket} "
                      f"[muted]{storage.endpoint_url or ''}[/muted]")
    else:
        console.print("\n[muted]об'єктне сховище не налаштоване — великі справи "
                      "їхатимуть напряму й повільно (nysh cloud hosts storage)[/muted]")


@hosts_app.command("add")
@route("cloud hosts add", tier="rare", skill="run-case-remote", mutates=True)
def hosts_add(
    name: str = typer.Argument(..., help="коротке ім'я машини"),
    target: str = typer.Argument(..., help="user@host[:порт]"),
    key: str = typer.Option("", "--key", help="шлях до приватного ключа"),
    workdir: str = typer.Option("", "--workdir", help="тека роботи на машині"),
    python: str = typer.Option("", "--python",
                                help="інтерпретатор на машині; типово python3"),
    cores: float = typer.Option(0.0, "--cores", help="заявлені ядра (для плану)"),
    vram: float = typer.Option(0.0, "--vram", help="заявлена пам'ять карти, ГБ"),
    gpus: int = typer.Option(1, "--gpus", help="скільки карт на машині"),
) -> None:
    """Записати машину. 🔴 Ключ — шляхом, ніколи не вмістом і не паролем."""
    from nyshporka.cloud.ssh import DEFAULT_WORKDIR, Host, load_hosts, parse_target, save_hosts

    parsed = parse_target(target)
    if parsed is None:
        raise typer.BadParameter(
            f"«{target}» не схоже на адресу. Треба `user@host` або "
            f"`user@host:порт`")
    rows = [h for h in load_hosts() if h.name != name]
    rows.append(Host(name=name, user=parsed.user, host=parsed.host,
                     port=parsed.port, key=key,
                     workdir=workdir or DEFAULT_WORKDIR,
                     python=python or "python3", cores=cores, vram_gb=vram,
                     gpus=max(1, gpus)))
    path = save_hosts(rows)
    console.print(f"✅ {name} → {parsed.user}@{parsed.host}:{parsed.port} "
                  f"[muted]({path})[/muted]")


@hosts_app.command("rm")
@route("cloud hosts rm", tier="rare", skill="run-case-remote", mutates=True)
def hosts_rm(name: str = typer.Argument(..., help="коротке ім'я машини")) -> None:
    """Прибрати машину з переліку."""
    from nyshporka.cloud.ssh import load_hosts, save_hosts

    rows = load_hosts()
    left = [h for h in rows if h.name != name]
    if len(left) == len(rows):
        console.print(f"[err]немає машини «{name}»[/err]")
        raise typer.Exit(code=1)
    save_hosts(left)
    console.print(f"✅ прибрано {name}")


@hosts_app.command("storage")
@route("cloud hosts storage", tier="rare", skill="run-case-remote", mutates=True)
def hosts_storage(
    bucket: str = typer.Argument("", help="назва сегмента; порожньо — показати"),
    endpoint: str = typer.Option("", "--endpoint", help="адреса S3-сумісного API"),
    region: str = typer.Option("auto", "--region", help="регіон сховища"),
) -> None:
    """Об'єктне сховище простору — те, що прискорює передачу в рази.

    🔴 Ключі сюди не пишуться. Вони живуть у середовищі
    (`NYSHPORKA_S3_KEY` / `NYSHPORKA_S3_SECRET`) або в `keyring`: цей файл
    кладуть у git і в хмарну синхронізацію, і секрет, покладений у нього один
    раз, витікає назавжди й тихо.
    """
    from nyshporka.cloud.ssh import update_config
    from nyshporka.cloud.transfer import load_storage

    if not bucket:
        got = load_storage()
        if got is None:
            console.print("[muted]сховище не налаштоване[/muted]")
            return
        console.print(f"{got.bucket} · {got.endpoint_url or 'типовий S3'} "
                      f"· регіон {got.region}")
        return
    row = {"bucket": bucket, "endpoint_url": endpoint, "region": region,
           "prefix": "nysh"}
    update_config(lambda data: data.__setitem__("storage", row))
    console.print(f"✅ сховище {bucket}. Ключі покладіть у середовище: "
                  f"NYSHPORKA_S3_KEY / NYSHPORKA_S3_SECRET")


# ── план ─────────────────────────────────────────────────────────────────────
def _print_plan(p: CloudPlan) -> None:
    console.print(f"[bold]{p.case_dir.name}[/bold] · {p.frames} кадрів · "
                  f"{_size(p.bytes_in)}")
    console.print(f"  письмо : {p.script}")
    console.print(f"  модель : {p.model.name}"
                  + ("".join(f" + {v.name}" for v in p.voices) or " (один голос)"))
    console.print(f"  шифра  : {p.case_key or '—'}"
                  + (f" [muted]({p.case_key_why})[/muted]" if p.case_key else ""))
    console.print(f"  вихід  : {p.out_dir}")
    if p.sizing is not None:
        s = p.sizing
        console.print(
            f"  машина : {s.cores:g} {_plural(int(s.cores), 'ядро', 'ядра', 'ядер')}"
            f" · {s.shards} {_plural(s.shards, 'процес', 'процеси', 'процесів')}"
            f" [muted](більше не дає: {s.capped_by or '—'})[/muted]")
        console.print(f"  темп   : ~{s.pages_per_hour:.0f} стор/год "
                      f"[muted](тисне: {s.limited_by})[/muted]")
        console.print(f"  час    : ~{p.hours:.1f} год"
                      + (f" · ~${p.cost:.2f}" if p.cost else ""))
    if p.channel:
        console.print(f"  канал  : {p.channel} — {p.channel_why}")
    for w in p.warnings:
        console.print(f"[warn]⚠ {w}[/warn]")


#: Що сказати, коли бекенда оренди немає в реєстрі. Оренду дає окремий пакет:
#: свій SDK, свій акаунт і своя тарифікація в ядрі не живуть.
_RENT_HINT = ("бекенда оренди немає. Його дає окремий пакет-плагін: "
              "`pip install \"nyshporka[rent]\"`, далі — "
              "`nysh cloud rent login` (акаунта в провайдера ще немає — "
              "`nysh cloud rent signup`). Що є зараз: `nysh cloud hosts list`")


def _usd(value: float | None, digits: int = 2) -> str:
    """Гроші або чесне «невідомо». Нуль замість невідомого тут — брехня."""
    return "невідомо" if value is None else f"${value:.{digits}f}"


def _print_money(p: CloudPlan, est: object) -> None:
    """Кошторис ринку й вилка — числами бекенда, без жодного власного."""
    from nyshporka.cloud import money as M

    console.print("\n[bold]оренда[/bold]")
    if not isinstance(est, M.Estimate):
        console.print("  кошторис: [muted]невідомо — цей бекенд кошторисів не "
                      "дає. Стелю витрат назвіть самі: --budget[/muted]")
    elif est.empty:
        console.print(f"  [warn]⚠ {est.human()}[/warn]")
    else:
        console.print(f"  ринок  : {est.human()}")
        if est.usd_per_1000 is not None:
            console.print(f"  ціна   : {_usd(est.usd_per_1000)} за тисячу сторінок")
        if est.cost is not None:
            low, high = M.budget_fork(est.cost, density_known=(
                p.lines_per_page is not None and est.lines_per_page is not None))
            console.print(f"  вилка  : {_usd(low)}–{_usd(high)} "
                          f"[muted](верх — бюджет заходу; щільність письма "
                          f"невідома до першого читання)[/muted]")
    stated = [f"бюджет {_usd(p.budget_usd)}" if p.budget_usd is not None else "",
              f"до {p.max_hours:g} год" if p.max_hours is not None else "",
              f"машина до {_usd(p.max_price_usd_h, 3)}/год"
              if p.max_price_usd_h is not None else ""]
    if any(stated):
        console.print("  стелі  : " + " · ".join(s for s in stated if s))
    console.print(f"  [muted]автозапуск без людини — до "
                  f"{_usd(M.autostart_ceiling())} (nysh cloud rent ceiling)[/muted]")


@app.command("plan")
@route("cloud plan", skill="run-case-remote",
       when="що поїде на машину й скільки коштуватиме — без оренди")
def cmd_plan(
    case_dir: str = typer.Argument(..., help="тека зі сканами (пласка)"),
    host: str = typer.Option("", "--host", "-h", help="машина: ім'я або user@host"),
    backend: str = typer.Option("ssh", "--backend", "-b",
                                 help="де читати: ssh — своя машина; інші — `nysh cloud hosts list`"),
    script: str = typer.Option("", "--script",
                                help="письмо: latin | cyrillic; порожньо — визначити самому"),
    case_key: str = typer.Option("", "--case-key", help="шифра справи для мети прогону"),
    one_voice: bool = typer.Option(False, "--one-voice",
                                   help="без другого рушія (швидше, але сліпіше)"),
    with_: list[str] = typer.Option(
        [], "--with",
        help="ще голос тим самим проходом: `latin` (Скриба) або ім'я ваг"),
    budget: float | None = typer.Option(
        None, "--budget", help="стеля витрат на захід, $ (для оренди)"),
    max_hours: float | None = typer.Option(
        None, "--max-hours", help="стеля тривалості заходу, годин"),
    max_price: float | None = typer.Option(
        None, "--max-price", help="стеля ціни машини, $/год"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Що поїде на машину — без жодних витрат і без оренди.

    Той самий поділ, що `nysh read --dry-run`: дізнатись «модель не та» або
    «кадрів три тисячі» після старту означає втратити ніч, а на орендованій
    машині — ще й гроші. Для бекенда з орендою показує ще й кошторис ринку —
    🔴 план не орендує ніколи, з `--host` чи без.
    """
    from nyshporka.cloud import money as M
    from nyshporka.cloud import plan as PL
    from nyshporka.cloud.base import bills

    try:
        p = PL.build(case_dir, backend=backend, target=host, script=script,
                     case_key=case_key, second_voice=not one_voice, also=with_,
                     budget_usd=budget, max_hours=max_hours,
                     max_price_usd_h=max_price)
    except PL.PlanError as exc:
        console.print(f"[err]{exc}[/err]")
        raise typer.Exit(code=1) from None
    known_host = True
    rents = False
    estimate: M.Estimate | None = None
    if host or backend != "ssh":
        from nyshporka.cloud.run import _backend

        try:
            b = _backend(backend)
            rents = bills(b)
            if rents:
                # 🔴 `acquire` у бекенда з орендою — це й Є оренда. Доти план із
                # `--host` кликав його заради опису заліза, тобто «безплатна»
                # команда брала б машину. Кошторис — окремим необов'язковим
                # методом, який нічого не бере.
                estimate = M.ask_estimate(b, p.need)
            elif host:
                p = PL.with_box(p, b.acquire(p.need, target=host))
        except Exception as exc:
            known_host = False
            console.print(f"[err]🔴 {exc}[/err]")
    # 🔴 Канал називається вже тут. Дізнатись, що заливка триватиме дев'ять
    # годин, після того як почалась оренда, — це те саме, що не дізнатись.
    # Швидкості напряму без з'єднання не заміряти, але сказати, чи є швидкий
    # шлях і чого він вартий, можна й без жодного пакета в мережі.
    from nyshporka.cloud.transfer import load_storage

    p = PL.with_channel(p, storage=load_storage(), speed=None)
    if as_json:
        data = p.as_dict()
        data["host_known"] = known_host
        data["estimate"] = estimate.as_dict() if estimate is not None else None
        console.print_json(data=data)
        return
    _print_plan(p)
    if rents:
        _print_money(p, estimate)
        console.print(f"\n[muted]сухий прогін із рішенням: nysh cloud go "
                      f"{case_dir} --backend {backend} --dry-run[/muted]")
        return
    # 🔴 Не радимо запуск на машині, якої немає. Порада, яка не спрацює,
    # гірша за її відсутність: людина виконає її, дістане ту саму відмову й
    # шукатиме причину в справі, а не в переліку машин.
    if not known_host:
        if backend != "ssh":
            console.print(f"\n[warn]⚠ {escape(_RENT_HINT)}[/warn]")
            return
        console.print("\n[warn]⚠ план порахований без машини. Спершу додайте "
                      "її: nysh cloud hosts add <ім'я> <user@host>[/warn]")
        return
    console.print(f"\n[muted]запустити: nysh cloud start {case_dir}"
                  + (f" --host {host}" if host else "") + "[/muted]")


# ── машина ───────────────────────────────────────────────────────────────────
@app.command("prepare")
@route("cloud prepare", tier="rare", skill="run-case-remote", mutates=True)
def cmd_prepare(
    host: str = typer.Argument(..., help="машина: ім'я або user@host"),
    backend: str = typer.Option("ssh", "--backend", "-b",
                                 help="де читати: ssh — своя машина; інші — `nysh cloud hosts list`"),
) -> None:
    """Зібрати середовище рушіїв на машині. Робиться один раз на машину.

    Довга команда: ставиться рушій сегментації, torch і колесо під карту.
    Повторний виклик безпечний — наявне не чіпається.
    """
    from nyshporka.cloud.base import Need, bills
    from nyshporka.cloud.probe import measure
    from nyshporka.cloud.run import _backend, prepare

    b = _backend(backend)
    if bills(b):
        # 🔴 `acquire` на орендному бекенді — це ОРЕНДА, і гасити її тут нічим:
        # команда закінчується, а лічильник іде. Але й сенсу в ній немає:
        # орендована машина щоразу нова, тож готувати її наперед означає
        # платити за середовище, яке зникне разом із нею. Усередині заходу це
        # робиться саме собою.
        console.print(
            f"[err]«{backend}» орендує машини, а `prepare` готує ТУ, що вже є. "
            f"Орендована машина щоразу нова: середовище на ній ставиться "
            f"всередині заходу, і платити за нього окремо нема за що.[/err]")
        console.print("[muted]прочитати справу: nysh cloud go <тека> "
                      f"--backend {backend}[/muted]")
        raise typer.Exit(code=2)
    box = b.acquire(Need(pages=0), target=host)
    session = b.connect(box)
    try:
        probe = measure(session)
        console.print(f"машина: {probe.human()}")
        state = prepare(session, f"{_workdir_of(box)}/_prepare",
                        on_line=lambda s: console.print(f"[muted]  {s}[/muted]"))
    finally:
        session.close()
    if state.ready:
        console.print(f"✅ середовище готове: {state.detail}")
    else:
        console.print(f"[err]🔴 не вийшло: {state.detail}[/err]")
        raise typer.Exit(code=1)


def _workdir_of(box: Box) -> str:
    raw = box.meta.get("host") if isinstance(box.meta, dict) else None
    if isinstance(raw, dict) and raw.get("workdir"):
        return str(raw["workdir"]).rstrip("/")
    return "~/nysh-run"


# ── захід ────────────────────────────────────────────────────────────────────
@app.command("start")
@route("cloud start", skill="run-case-remote", mutates=True,
       when="почати хмарний захід на вже записаній машині")
def cmd_start(
    case_dir: str = typer.Argument(..., help="тека зі сканами (пласка)"),
    host: str = typer.Option("", "--host", "-h", help="машина: ім'я або user@host"),
    backend: str = typer.Option("ssh", "--backend", "-b",
                                 help="де читати: ssh — своя машина; інші — `nysh cloud hosts list`"),
    script: str = typer.Option("", "--script",
                                help="письмо: latin | cyrillic; порожньо — визначити самому"),
    case_key: str = typer.Option("", "--case-key", help="шифра справи для мети прогону"),
    one_voice: bool = typer.Option(False, "--one-voice",
                                   help="без другого рушія (швидше, але сліпіше)"),
    with_: list[str] = typer.Option(
        [], "--with",
        help="ще голос тим самим проходом: `latin` (Скриба) або ім'я ваг"),
    shards: int = typer.Option(0, "--shards", help="скільки процесів; 0 = порахувати"),
    seg_height: int = typer.Option(0, "--seg-height",
                                    help="висота сегментації (0 = рідна 1800)"),
    budget: float | None = typer.Option(
        None, "--budget", help="стеля витрат на захід, $ (для оренди)"),
    max_hours: float | None = typer.Option(
        None, "--max-hours", help="стеля тривалості заходу, годин"),
    max_price: float | None = typer.Option(
        None, "--max-price", help="стеля ціни машини, $/год"),
    wait: bool = typer.Option(False, "--wait", help="чекати завершення"),
) -> None:
    """Почати захід. Повертається одразу — робота лишається жити на машині.

    🔴 Повторний виклик на живому заході не бере другої машини, а підхоплює
    свою. Тому після обриву зв'язку правильна дія — просто повторити команду.
    """
    from nyshporka.cloud import plan as PL
    from nyshporka.cloud import run as RUN
    from nyshporka.cloud.base import bills
    from nyshporka.cloud.run import _backend

    try:
        billed = bills(_backend(backend))
    except CloudError as exc:
        console.print(f"[err]{exc}[/err]")
        raise typer.Exit(code=1) from None
    if billed:
        # 🔴 `start` на орендному бекенді брав машину в обхід усіх грошових
        # запобіжників: ні кошторису, ні стелі автозапуску, ні `--confirm`, а
        # `--wait` не гасив її й не дивився на бюджет. Межею лишався лише
        # таймер самознищення — до дев'яти оплачених годин (аудит 29.09.2026).
        # Оренду веде `go`: там і рішення людини, і гасіння.
        console.print(
            f"[err]«{backend}» орендує машини, а `start` запускає захід на ТІЙ, "
            f"що вже є, — без кошторису, стелі й гасіння. Оренду веде "
            f"`go`.[/err]")
        console.print(f"[muted]прочитати справу: nysh cloud go {case_dir} "
                      f"--backend {backend}[/muted]")
        raise typer.Exit(code=2)
    try:
        p = PL.build(case_dir, backend=backend, target=host, script=script,
                     case_key=case_key, second_voice=not one_voice, also=with_,
                     budget_usd=budget, max_hours=max_hours,
                     max_price_usd_h=max_price)
    except PL.PlanError as exc:
        console.print(f"[err]{exc}[/err]")
        raise typer.Exit(code=1) from None
    try:
        st = RUN.start(p, workers=shards, seg_height=seg_height, on_line=_say)
    except CloudError as exc:
        console.print(f"[err]{exc}[/err]")
        raise typer.Exit(code=1) from None
    console.print(f"\nзахід [bold]{st.run_id}[/bold] · {st.human_phase()}")
    console.print(f"[muted]стежити: nysh cloud state {st.run_id}[/muted]")
    if wait:
        RUN.wait(st, on_pulse=lambda pl: console.print(
            f"  {pl.pages_done}/{pl.frames_total} ({pl.pct}%)"))
        console.print("[muted]забрати: nysh cloud fetch " + st.run_id + "[/muted]")


def _settle_open_quietly(*, as_json: bool = False) -> None:
    """Закрити записи завершених відчеплених заходів; людині — один рядок."""
    from nyshporka.cloud import state as ST
    from nyshporka.cloud import supervised as SUP

    # Відкриті записи — підмножина живих: перебирати тисячі закритих не треба.
    res = SUP.settle_open(ST.live())
    if as_json:
        return
    if res["settled"] or res["aged"]:
        console.print(f"[muted]закрито заходів: {res['settled']} за словом наглядача"
                      + (f", {res['aged']} за віком (наглядач мовчить, понад "
                         f"{SUP.AGE_CLOSE_SEC // 3600} год)" if res["aged"] else "")
                      + "[/muted]")
    if res["reindex_error"]:
        console.print(f"[warn]⚠ стор тексту не догнано після закриття: "
                      f"{escape(res['reindex_error'])} — nysh text index[/warn]", highlight=False)
    still = res["open"] - res["settled"] - res["aged"]
    if res["unreachable"] and still:
        console.print(f"[warn]⚠ {still} відчеплених заходів записано як «читає», але "
                      f"наглядача спитати нічим: {escape(res['unreachable'])}[/warn]",
                      highlight=False)


@app.command("state")
@route("cloud state", op="cloud.state", tier="core", skill="run-case-remote",
       when="що крутиться в хмарі, скільки витрачено, чи забрано результат")
def cmd_state(
    run_id: str = typer.Argument("", help="ім'я заходу; порожньо — незавершений"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
    all_runs: bool = typer.Option(False, "--all", help="усі заходи простору"),
    batch: str = typer.Option("", "--batch",
                              help="партія (`go --boxes`): стан кожної черги й підсумок"),
) -> None:
    """Що зараз із заходом. Дані беруться з диска машини, не з лога."""
    from nyshporka.cloud import run as RUN
    from nyshporka.cloud import state as ST

    if batch:
        _state_batch(batch, as_json=as_json)
        return

    if all_runs or not run_id:
        # 🔴 Перелік спершу питає наглядачів: інакше завершені відчеплені
        # заходи лишаються «читає» назавжди, а без аргументу `_need_run`
        # відмовляє переліком «незавершених кілька» (24.11.2026 таких було
        # 2277). Не в `_need_run`: `stop` і `fetch` його ділять, і тихо
        # міняти, який захід для них «єдиний незавершений», не можна.
        _settle_open_quietly(as_json=as_json)

    if all_runs:
        rows = ST.all_runs()
        if as_json:
            console.print_json(data=[s.as_dict() for s in rows])
            return
        if not rows:
            console.print("[muted]жодного заходу ще не було. Почати: "
                          "nysh cloud plan <тека> --host <машина>[/muted]")
            return
        from nyshporka.core import projects as P

        spent: dict[str, float] = {}
        unknown: dict[str, int] = {}
        # 🔴 Сума наглядача — за всю його чергу, а `absorb` кладе її в запис
        # КОЖНОЇ справи черги. Складена по записах, вона множилась на число
        # справ: черга з 21 справи за $0.86 показувала $18.06 (01.2027).
        # Тож суму наглядача рахуємо раз на сесію.
        billed: set[str] = set()
        for s in rows:
            mark = "🔴" if s.needs_release else ("✅" if s.verdict == "ok" else "·")
            # 🔴 У відчепленого заходу наша фаза заморожена на хвилині, коли ми
            # від нього відійшли, — показувати її означало б упевнено назвати
            # «читає» те, що годину як скінчилось. Правду про нього знає
            # наглядач, і питають його окремою командою на один захід.
            where = (f"веде наглядач {s.supervisor}" if s.supervisor
                     else s.human_phase())
            who = P.tag_of(s.project) or "Майстерня"
            console.print(f"{mark} {s.run_id} · {where} · "
                          f"{s.pages_done}/{s.frames_total} · {who}"
                          + (" · машина жива" if s.needs_release else ""))
            # Відчеплений захід несе суму наглядача, а не ціну × години.
            usd = s.box.get("spent_usd") if "spent_usd" in s.box else s.spent_usd()
            if usd is not None and s.supervisor and "spent_usd" in s.box:
                if s.supervisor in billed:
                    continue
                billed.add(s.supervisor)
            if usd is None:
                unknown[who] = unknown.get(who, 0) + 1
            else:
                spent[who] = spent.get(who, 0.0) + float(usd)
        # Захід замовляє проєкт, а платить дослідник: підсумок — по проєктах.
        # Ціна невідома — так і кажемо, а не додаємо нуль.
        if spent or unknown:
            console.print("[muted]витрати за проєктами: " + ", ".join(
                f"{who} ${spent.get(who, 0.0):.2f}"
                + (f" (+{unknown[who]} без ціни)" if unknown.get(who) else "")
                for who in sorted({*spent, *unknown})) + "[/muted]")
        return

    st = _need_run(run_id)
    if st.supervisor:
        _state_detached(st, as_json=as_json)
        return
    pulse = None
    if st.phase in ("running", "uploading") and st.box:
        try:
            pulse = RUN.poll(st)
            st.pages_done = pulse.pages_done
            ST.save(st)
        except CloudError as exc:
            console.print(f"[warn]⚠ машина не відповідає: {exc}[/warn]")
    if as_json:
        data = st.as_dict()
        data["pulse"] = (
            {"alive": pulse.alive, "finished": pulse.finished,
             "pages_done": pulse.pages_done, "pct": pulse.pct, "rc": pulse.rc}
            if pulse else None)
        console.print_json(data=data)
        return
    console.print(f"[bold]{st.run_id}[/bold] · {st.human_phase()}"
                  + (f" · {st.verdict}" if st.verdict else ""))
    console.print(f"  справа : {st.case_dir}")
    console.print(f"  машина : {st.box.get('label') or st.box.get('id') or '—'}"
                  + (" [err](жива, не звільнена)[/err]" if st.needs_release else ""))
    if pulse:
        console.print(f"  поступ : {pulse.pages_done}/{pulse.frames_total} "
                      f"({pulse.pct}%)"
                      + (" · робота йде" if pulse.alive else
                         " · процесу немає"))
        if pulse.finished:
            console.print(f"  вийшло : rc={pulse.rc}"
                          + " [muted](код повернення повноти не доводить — "
                            "звірка окремо)[/muted]")
    for inc in st.incidents[-5:]:
        console.print(f"  [muted]· {inc.get('kind')}: {inc.get('detail')}[/muted]")
    if st.why:
        # 🔴 Екрануємо: у причині стоять квадратні дужки набору
        # (`nyshporka[rent]`), і rich зжер би їх як розмітку — порада
        # перетворилась би на `pip install "nyshporka"`, тобто на команду,
        # яка ставить усе, крім потрібного.
        console.print(f"  [muted]{escape(st.why)}[/muted]", highlight=False)


def _need_batch(batch_id: str) -> Any:
    from nyshporka.cloud import batch as BT

    rec = BT.load(batch_id)
    if rec is None:
        known = ", ".join(r.batch_id for r in BT.all_batches()[:5]) or "жодної"
        console.print(f"[err]партії «{escape(batch_id)}» немає; останні: "
                      f"{escape(known)}[/err]")
        raise typer.Exit(code=2)
    return rec


def _state_batch(batch_id: str, *, as_json: bool) -> None:
    """Стан партії: кожну чергу питаємо в її наглядача, гроші сумуємо."""
    from nyshporka.cloud import batch as BT
    from nyshporka.cloud import supervised as SUP

    rec = _need_batch(batch_id)
    try:
        rows = BT.queue_states(rec)
    except SUP.SupervisorMissing as exc:
        console.print(f"[err]спитати наглядачів нічим: {escape(str(exc))}[/err]")
        raise typer.Exit(code=2) from None
    total = BT.summary(rows)
    if as_json:
        console.print_json(data={**rec.as_dict(), "summary": total,
                                 "states": [d for _q, d in rows]})
        return
    console.print(f"[bold]{rec.batch_id}[/bold] · стеля ${rec.budget_total or 0:.2f} · "
                  f"витрачено ${total['spent_usd']:.2f} (по {total['spent_known']} з "
                  f"{total['queues']} черг) · живих машин {total['live']}")
    for q, data in rows:
        if not q.get("started"):
            console.print(f"  ✗ черга {q['queue']}: не стартувала — "
                          f"{escape(str(q.get('why') or ''))}", highlight=False)
            continue
        done = sum(int(c.get("pages_done") or 0) for c in data.get("cases") or []
                   if isinstance(c, dict))
        verdict = data.get("verdict") or data.get("phase") or "наглядач мовчить"
        again = (f" · справи потім перечитала {data['retried_by']}"
                 if data.get("retried_by") else "")
        console.print(f"  · черга {q['queue']} · {q['session']} · {verdict} · "
                      f"{done}/{q.get('pages')} стор · справ {len(q.get('cases') or [])}"
                      f"{escape(again)}", highlight=False)
    console.print(f"[muted]згорнути всю партію: nysh cloud stop --batch "
                  f"{rec.batch_id}[/muted]")


def _state_detached(st: RunState, *, as_json: bool) -> None:
    """Стан заходу, який веде відчеплений наглядач: питаємо його, не свій запис.

    🔴 Свій запис — знімок хвилини відчеплення, і він однаково каже «читає» і
    про живу роботу, і про ту, що скінчилась уночі. Наглядач знає, де машина,
    скільки витрачено й чи забрано результат; ми — ні.
    """
    from nyshporka.cloud import supervised as SUP

    #: Чому стану немає. Порожньо — наглядача спитали й він не відповів;
    #: непорожньо — спитати не було чим, і це зовсім інша причина.
    cannot_ask = ""
    try:
        data = SUP.state_of(st)
    except SUP.SupervisorMissing as exc:
        data, cannot_ask = {}, str(exc)
    if data and SUP.finished(data):
        # Наглядач доповів підсумок — запис заходу оновлюємо зараз, а не
        # лишаємо назавжди на хвилині, коли ми від нього відчепились.
        st = SUP.absorb(st, data)
    if as_json:
        out = st.as_dict()
        out["supervisor_state"] = data or None
        if cannot_ask:
            out["supervisor_unreachable"] = cannot_ask
        console.print_json(data=out)
        raise typer.Exit(code=0 if data else 1)
    console.print(f"[bold]{st.run_id}[/bold] · наглядач {st.supervisor}")
    console.print(f"  справа : {st.case_dir}")
    if cannot_ask:
        # 🔴 Не «наглядач не відповідає»: він може цієї миті читати справу.
        # Мовчить не він, а це середовище — у ньому немає пакета оренди, тобто
        # програми, якою наглядача питають. Хибна тривога тут дорожча за
        # відсутню: людина вирішує, чи перезапускати захід за гроші.
        console.print(f"[warn]⚠ спитати наглядача нічим: "
                      f"{escape(cannot_ask)}[/warn]", highlight=False)
        console.print("[muted]  стан заходу живий — його знає сам наглядач. "
                      "Спитати його там, де він стоїть:[/muted]")
        console.print(f"[muted]  gpurunner htr state --session "
                      f"{st.supervisor}[/muted]")
        raise typer.Exit(code=1)
    if not data:
        console.print("[warn]⚠ наглядач не відповідає: стану немає. Він міг "
                      "завершитись або впасти до того, як завів журнал[/warn]")
        console.print(f"[muted]  перевірити руками: gpurunner htr state "
                      f"--session {st.supervisor}[/muted]")
        raise typer.Exit(code=1)
    budget = data.get("budget") if isinstance(data.get("budget"), dict) else {}
    box = data.get("box") if isinstance(data.get("box"), dict) else {}
    console.print(f"  фаза   : {data.get('phase') or '?'}"
                  + (f" · {data.get('verdict')}" if data.get("verdict") else ""))
    if data.get("detached_how"):
        how = str(data["detached_how"])
        # setsid не переживає пісочницю агента (14.10.2026) — це видно тут же.
        style = "warn" if "setsid" in how else "muted"
        console.print(f"  [{style}]відчеплено: {escape(how)}[/{style}]")
    if data.get("why"):
        console.print(f"  [muted]{escape(str(data['why']))}[/muted]")
    for line in SUP.cells_lines(data, st.run_id):
        console.print(f"  [warn]{escape(line)}[/warn]" if line.startswith("⚠")
                      else f"  {escape(line)}", highlight=False)
    for case in data.get("cases") or []:
        if not isinstance(case, dict):
            continue
        done, want = case.get("pages_done") or 0, case.get("n_pages_expected") or 0
        pph = _num(case.get("pages_per_hour")) or 0
        console.print(f"  сторінок: {done} з {want}"
                      + (f" · ~{pph:.0f} стор/год" if pph else "")
                      + (f" · {case.get('status')}" if case.get("status") else ""))
    if box:
        console.print(f"  машина : {box.get('gpu') or '?'} "
                      f"{box.get('label') or box.get('id') or ''}".rstrip())
    if budget:
        console.print(f"  гроші  : {_usd(_num(budget.get('spent_usd')))} з "
                      f"{_usd(_num(budget.get('cap_usd')))} · "
                      f"{_num(budget.get('elapsed_h')) or 0:.2f} з "
                      f"{_num(budget.get('max_hours')) or 0:g} год")
    console.print(f"  вихід  : {st.out_dir}")
    if data.get("human_action_required"):
        # 🔴 Наглядач працює сам, і єдиний стан, у якому він чогось чекає від
        # людини, мусить бути видно одразу — інакше машина тарифікується, поки
        # прохання лежить у журналі.
        console.print(f"[err]🔴 потрібна людина: "
                      f"{escape(str(data.get('human_action') or '—'))}[/err]")
    if data.get("postmortem"):
        # 🔴 Розтин друкується РАЗОМ із «обірвано», а не лежить у файлі. Двічі
        # 22.09.2026 наглядач зникав без сліду, і на питання «чому» не було чим
        # відповісти; тепер відповідь приходить тим самим викликом, що й новина.
        console.print(f"  розтин : {escape(str(data.get('postmortem')))}")


def _num(value: object) -> float | None:
    from nyshporka.cloud.money import as_number

    return as_number(value)


def _detached_only(st: RunState, what: str) -> None:
    """Відмовити командам, які в відчепленому заході нічого не означають."""
    from nyshporka.cloud import control as CTL

    why = CTL.detached_refusal(st, what)
    if why is None:
        return
    console.print(f"[err]{escape(why)}[/err]")
    console.print(f"[muted]як справи: nysh cloud state {st.run_id} · "
                  f"згорнути: nysh cloud stop {st.run_id}[/muted]")
    raise typer.Exit(code=2)


def _stop_detached(st: RunState, *, force: bool, quiet_siblings: bool = False) -> None:
    """Згорнути відчеплений захід — і сказати правду про машину.

    🔴 Типово ми просимо зупинити РОБОТУ, а не вбиваємо наглядача: побачивши,
    що робота скінчилась, він забирає прочитане, звіряє повноту й гасить
    оренду. Убити його — означає лишити машину горіти без нікого, хто її
    погасить: гасити її нам нічим, бо в нашому записі її немає.
    """
    from nyshporka.cloud import control as CTL

    if st.siblings and not quiet_siblings:
        # 🔴 Наглядач і машина в партії одні на всіх. Не сказавши цього, ми
        # дали б людині погасити роботу, про яку вона зараз не думає.
        console.print(f"[warn]⚠ цей захід везе ще {len(st.siblings)} "
                      f"{_plural(len(st.siblings), 'справу', 'справи', 'справ')}: "
                      f"{escape(', '.join(st.siblings))}. Наглядач один на всю "
                      f"чергу, тож згортається ВЕСЬ захід[/warn]",
                      highlight=False)
    res = CTL.stop(st, force=force)
    if res.ok and not res.killed:
        console.print(f"✅ {st.run_id}: наглядач {st.supervisor} згортає захід "
                      f"— забере прочитане, звірить і погасить машину сам")
        console.print(f"[muted]стежити: nysh cloud state {st.run_id}[/muted]")
    elif res.ok:
        console.print(f"[warn]⚠ наглядача {st.supervisor} вбито (--force). "
                      f"МАШИНУ НІКОМУ ГАСИТИ: забору й звірки не було, "
                      f"прочитане лишилось на ній[/warn]")
    else:
        console.print(f"[err]наглядача {st.supervisor} спинити не вдалось[/err]")
    if res.said:
        console.print(f"[muted]{escape(res.said)}[/muted]", highlight=False)
    if res.killed or not res.ok:
        # 🔴 Єдине, що стоїть між живою машиною й рахунком, — людина. Мовчання
        # тут коштує стільки, скільки машина горітиме до свого таймера.
        machine = f" (інстанс {res.machine})" if res.machine else ""
        console.print(f"[err]🔴 машина могла лишитись живою{escape(machine)}. "
                      f"Перевірте ПРОСТО ЗАРАЗ: `nysh cloud rent status` — він "
                      f"питає провайдера напряму й бачить навіть те, про що ми "
                      f"не знаємо; погасити можна там-таки в кабінеті[/err]")
    raise typer.Exit(code=0 if res.ok else 2)


def _stop_batch(batch_id: str, *, force: bool) -> None:
    """Згорнути кожну пущену чергу партії — тим самим шляхом, що й одну."""
    from nyshporka.cloud import state as ST

    rec = _need_batch(batch_id)
    failed = 0
    for q in rec.queues:
        if not q.get("started") or not q.get("run_ids"):
            continue
        st = ST.load(q["run_ids"][0])
        if st is None or not st.supervisor:
            continue
        console.print(f"черга {q['queue']} · {st.supervisor}")
        try:
            _stop_detached(st, force=force, quiet_siblings=True)
        except typer.Exit as exc:
            failed += int(bool(exc.exit_code))
    raise typer.Exit(code=2 if failed else 0)


@app.command("fetch")
@route("cloud fetch", op="cloud.fetch", skill="run-case-remote", mutates=True,
       when="забрати результат хмарного прогону; повтор докачує")
def cmd_fetch(run_id: str = typer.Argument(
        "", help="ім'я заходу; порожньо — незавершений")) -> None:
    """Забрати результат. Повторний виклик безпечний і докачує."""
    from nyshporka.cloud import run as RUN

    st = _need_run(run_id)
    _detached_only(st, "забір")
    try:
        out = RUN.fetch(st, on_line=_say)
    except CloudError as exc:
        console.print(f"[err]{exc}[/err]")
        raise typer.Exit(code=1) from None
    console.print(f"✅ у {out}")
    console.print(f"[muted]тепер звірка: nysh cloud verify {st.run_id}[/muted]")


@app.command("verify")
@route("cloud verify", skill="run-case-remote",
       when="скільки сторінок хмарного прогону справді прочитано")
def cmd_verify(
    run_id: str = typer.Argument("", help="ім'я заходу; порожньо — незавершений"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Скільки сторінок дійсно прочитано — і чим це доведено.

    🔴 Приймач — диск, а не код повернення прогону: є клас відмов, за якого
    лог обривається, перелік збоїв порожній, а прогін виглядає успішним.
    """
    from nyshporka.cloud import verify as V

    st = _need_run(run_id)
    _detached_only(st, "звірка")
    st.enter("verifying")
    got = V.verify(st.out_dir, case_dir=st.case_dir,
                   expected_hint=st.frames_total)
    st.pages_done = got.got
    st.settle("ok" if got.complete else "incomplete", why=got.detail)
    if as_json:
        console.print_json(data=got.as_dict())
        # 🔴 Той самий вирок, що й людині. Поки вихід стояв лише в кінці
        # людської гілки, машинний читач діставав на неповному прогоні код 0 —
        # тобто «успіх» там, де людина читає «машину ще не гасіть», і оренда
        # гасилась на недороблену роботу.
        raise typer.Exit(code=0 if got.complete else 4)
    console.print(got.human())
    if got.detail:
        console.print(f"  [muted]{got.detail}[/muted]")
    if got.complete:
        console.print(f"[muted]можна відпускати машину: "
                      f"nysh cloud stop {st.run_id}[/muted]")
        return
    if V.tail_is_small(got):
        console.print("[warn]⚠ хвіст малий — доганяти його вдома дешевше: "
                      "холодний старт чужої машини коштує близько восьми "
                      "хвилин незалежно від обсягу[/warn]")
        console.print(f"[muted]  nysh read {st.case_dir}[/muted]")
    else:
        console.print("[warn]⚠ машину ще не гасіть: недороблене лежить "
                      "на ній[/warn]")
    raise typer.Exit(code=4)


@app.command("stop")
@route("cloud stop", op="cloud.stop", skill="run-case-remote", mutates=True,
       when="зупинити хмарний прогін: погасити оренду, відпустити машину")
def cmd_stop(
    run_id: str = typer.Argument("", help="ім'я заходу; порожньо — незавершений"),
    force: bool = typer.Option(False, "--force",
                               help="кинути захід, не звіряючи"),
    batch: str = typer.Option("", "--batch",
                              help="згорнути ВСІ черги партії (`go --boxes`)"),
) -> None:
    """Зупинити роботу й відпустити машину.

    🔴 Відмовляє, поки роботу не звірено. Забрати й погасити виглядає як одна
    дія, але між ними лежить єдина точка, у якій ще можна врятувати роботу.
    """
    from nyshporka.cloud import control as CTL

    if batch:
        _stop_batch(batch, force=force)
        return

    st = _need_run(run_id)
    if st.supervisor:
        _stop_detached(st, force=force)
        return
    try:
        CTL.stop(st, force=force, on_line=_say)
    except CloudError as exc:
        console.print(f"[err]{exc}[/err]")
        raise typer.Exit(code=2) from None
    console.print(f"✅ {st.run_id} закрито")


@app.command("cells")
@route("cloud cells", skill="run-case-remote", mutates=True,
       when="бланки актів читаються без клітинок — додати клітинки живому заходу")
def cmd_cells(
    run_id: str = typer.Argument("", help="ім'я заходу; порожньо — незавершений"),
    case: list[str] = typer.Option([], "--case", help="справа заходу (можна кілька); без "
                                   "неї — усі, де впізнано бланк"),
) -> None:
    """Увімкнути клітинки бланка ЖИВОМУ хмарному заходу, без нової оренди.

    Прочитані сторінки дістають лише клітинки, решта читається з ними одразу. Справу,
    яку вже закрито, так не дочитати: для неї — `cloud go --form-cells --rerun`.
    """
    from nyshporka.cloud import supervised as SUP

    st = _need_run(run_id)
    if not st.supervisor:
        console.print("[err]клітинки на ходу вмикає лише відчеплений наглядач; цей захід "
                      "ведеться без нього[/err]")
        raise typer.Exit(code=2)
    try:
        done, said = SUP.ask_cells(st, list(case))
    except SUP.SupervisorMissing as exc:
        console.print(f"[err]{escape(str(exc))}[/err]", highlight=False)
        raise typer.Exit(code=2) from None
    console.print(escape(said), highlight=False)
    if not done:
        raise typer.Exit(code=2)
    console.print(f"[muted]стежити: nysh cloud state {st.run_id}[/muted]")


@app.command("drop-frames")
@route("cloud drop-frames", skill="run-case-remote", mutates=True,
       when="прибрати стиснуті кадри прочитаних справ із хмарної теки")
def cmd_drop_frames(
    names: list[str] = typer.Argument(..., help="імена прогонів (теки в `cloud/frames`)"),
) -> None:
    """Прибрати стиснуті кадри прочитаних справ із `cloud/frames`.

    Наглядач кличе це сам після повного забору. Руками — для старих заходів;
    усе відтворюване разом (асети, тимчасове) — `nysh disk clean`.
    """
    from nyshporka.cloud import frames as F

    total = 0
    for name in names:
        n = F.drop_cache(name)
        total += n
        if n:
            console.print(f"🧹 {escape(name)}: прибрано {n} стиснутих кадрів",
                          highlight=False)
    if not total:
        console.print("[muted]стиснутих копій цих справ немає[/muted]")


@app.command("settle")
@route("cloud settle", skill="run-case-remote", mutates=True,
       when="закрити записи завершеного відчепленого заходу за словом наглядача")
def cmd_settle(
    session: str = typer.Option("", "--session",
                                help="сесія наглядача; порожньо — усі незавершені"),
    gpurunner: str = typer.Option("", "--gpurunner",
                                  help="програма наглядача (те саме, що NYSH_GPURUNNER)"),
) -> None:
    """Закрити записи заходу за словом наглядача.

    Наглядач кличе це сам на виході (`on_exit` плану), тож завершений захід
    не лишається «читає». Руками без `--session` — те саме, що робить перелік
    `nysh cloud state`, разом із закриттям за віком мовчазних заходів.
    """
    import os

    from nyshporka.cloud import state as ST
    from nyshporka.cloud import supervised as SUP

    if gpurunner:
        os.environ["NYSH_GPURUNNER"] = gpurunner
    res = (SUP.settle_session(session) if session
           else SUP.settle_open(ST.live()))
    console.print(f"закрито: {res['settled']} за словом наглядача, {res['aged']} за віком; "
                  f"ще працюють: {res['running']}; без стану в наглядача: "
                  f"{res['silent'] - res['aged']}; не відповіли: {res['failed']}",
                  highlight=False)
    if res["reindex_error"]:
        console.print(f"[warn]⚠ стор тексту не догнано: {escape(res['reindex_error'])} — "
                      f"nysh text index[/warn]", highlight=False)
    if res["unreachable"]:
        console.print(f"[warn]⚠ наглядача спитати нічим: {escape(res['unreachable'])}[/warn]",
                      highlight=False)
        raise typer.Exit(code=3)


def _print_batch(res: Any) -> None:
    """Партія поіменно: людина бачить, яка машина що везе й за скільки."""
    for q in res.queues:
        low, high = (q.get("fork_usd") or [None, None])[:2]
        fork = f"${low:.2f}–${high:.2f}" if low is not None and high is not None else "—"
        state = ("▶" if q.get("started") else
                 ("·" if res.verdict == "dry_run" else "✗"))
        console.print(f"  {state} черга {q['queue']}: {len(q['cases'])} справ · "
                      f"{q['pages']} стор · вилка {fork} · бюджет "
                      f"{_usd(q.get('budget_usd'))} · стеля {q['max_hours']:g} год",
                      highlight=False)
        if q.get("why"):
            console.print(f"    [err]{escape(str(q['why']))}[/err]", highlight=False)
    console.print(f"  партія   : вилка {_usd(res.fork_low)}–{_usd(res.fork_high)} · "
                  f"стеля {_usd(res.budget_usd)}")
    for note in res.notes:
        console.print(f"[warn]⚠ {escape(note)}[/warn]", highlight=False)
    if res.batch_id:
        console.print(f"[muted]стан: nysh cloud state --batch {res.batch_id} · "
                      f"згорнути: nysh cloud stop --batch {res.batch_id}[/muted]")


# ── захід однією командою ────────────────────────────────────────────────────
@app.command("go")
@route("cloud go", op="cloud.go", tier="core", skill="run-case-remote", mutates=True,
       when="хмарний прогін: велика справа (понад ~500 сторінок) на орендованій карті")
def cmd_go(
    case: list[str] = typer.Argument(
        ..., help="справа або кілька: теки кадрів чи шифри з бібліотеки. Кілька "
                  "справ їдуть ОДНІЄЮ чергою на одну машину"),
    backend: str = typer.Option("vast", "--backend", "-b",
                                 help="бекенд оренди; які є — `nysh cloud hosts list`"),
    budget: float | None = typer.Option(
        None, "--budget", help="стеля витрат, $; без неї — верх вилки кошторису"),
    max_hours: float | None = typer.Option(
        None, "--max-hours", help="стеля тривалості, годин; без неї — утричі від прогнозу"),
    max_price: float | None = typer.Option(
        None, "--max-price", help="стеля ціни машини, $/год"),
    max_rents: int = typer.Option(
        0, "--max-rents",
        help="скільки невдалих оренд дозволено на захід (типово в наглядача 3); "
             "на ринку, де хости часто не пускають по SSH, — 6-8"),
    confirm: bool = typer.Option(
        False, "--confirm",
        help="дозвіл ЛЮДИНИ на захід понад стелю автозапуску"),
    dry_run: bool = typer.Option(
        False, "--dry-run",
        help="усе, крім оренди й заливки: кадри, стискання, план, кошторис, рішення"),
    stage: bool = typer.Option(
        False, "--stage",
        help="з --dry-run: ще й залити кадри й ассети та пройти передполіт — план "
             "стане придатним для `gpurunner htr supervise --plan … --machine …`"),
    rerun: bool = typer.Option(
        False, "--rerun",
        help="справу вже прочитано цією моделлю — перечитати. ⚠ У хмарі це "
             "знімає НАШУ відмову, але машина однаково підніме точки "
             "відновлення того самого прогону, якщо вони лишились у сховищі: "
             "ключ точок несе модель, тож начисто перечитує інша МОДЕЛЬ "
             "(`--model`)"),
    allow_partial: bool = typer.Option(
        False, "--allow-partial",
        help="кадрів менше, ніж знає бібліотека, або тека ще пишеться — однаково їхати"),
    rotate_landscape: bool = typer.Option(
        False, "--rotate-landscape",
        help="при стисканні повернути кадри, де ширина більша за висоту, на 90° "
             "за годинниковою (зйомка з книгою на боці; НЕ для розворотів)"),
    script: str = typer.Option("", "--script",
                                help="письмо: latin | cyrillic; порожньо — визначити самому"),
    model: str = typer.Option(
        "", "--model",
        help="перечитати справу ІНШОЮ моделлю (файл або ім'я ваг): письмо від "
             "моделі, вихід `<справа>-<тег>`, готова сегментація першого "
             "прогону їде на машину — сторінка коштує лише розпізнавання"),
    with_: list[str] = typer.Option(
        [], "--with",
        help="ще голос тим самим проходом: `latin` (Скриба) або ім'я ваг"),
    one_voice: bool = typer.Option(False, "--one-voice",
                                   help="без другого рушія (швидше, але сліпіше)"),
    form_cells: bool | None = typer.Option(
        None, "--form-cells/--no-form-cells",
        help="бланк поклітинно: ще голос `<прогін>-cells` (див. `nysh read --form-cells`); "
             "без прапорця — як каже паспорт справи (поле `form`), а акти цивільного стану "
             "(ЗАГС, РАГС, РАЦС) — самі, за описом справи; `--no-form-cells` знімає й "
             "автоматичне для всієї черги"),
    vertical: bool | None = typer.Option(
        None, "--vertical/--no-vertical",
        help="письмо боком: ще прохід по повернутій сторінці, голос `<прогін>-vert` (див. "
             "`nysh read --vertical`); час подвоюється. Без прапорця — як каже паспорт "
             "справи (поле `vertical`)"),
    auto_cells: bool | None = typer.Option(
        None, "--cells-auto/--no-cells-auto",
        help="упізнала хмара друкований бланк, поки читає, — додати клітинки самій (типово); "
             "`--no-cells-auto` — лише попередити в `cloud state`. Назавжди — "
             "`[cloud] cells_auto = false` у nyshporka.toml"),
    case_key: str = typer.Option("", "--case-key", help="шифра справи для мети прогону"),
    transport: str = typer.Option(
        "auto", "--transport",
        help="чим везти дані на машину: `auto` — об'єктним сховищем, якщо воно "
             "налаштоване, інакше на саму машину; `box` — завжди на машину "
             "(сховища не потрібно); `store` — лише сховищем"),
    max_usd_per_1000: float = typer.Option(
        0.0, "--max-usd-per-1000",
        help="скільки ви згодні платити за тисячу сторінок, $ (0 = типове "
             "значення провайдера). Щільний аркуш — сповідний розпис, клірова "
             "відомість — читається вдвічі довше за метрику, і на типовому "
             "порозі захід виглядає як «машин немає»: беріть 0.30-0.35"),
    pack_dir: str = typer.Option(
        "", "--pack-dir",
        help="де складач пакує архіви кадрів перед заливкою (типово — системний "
             "TEMP). Потрібна, коли на диску TEMP бракує місця під архів"),
    upload_jobs: int = typer.Option(
        0, "--upload-jobs", min=0,
        help="скільки справ складач пакує й заливає одночасно (0 = типове "
             "значення складача, 2). `1` — менше місця під пакування"),
    thin: bool = typer.Option(
        False, "--thin",
        help="вести захід самому, не віддаючи наглядачеві: команда триматиме "
             "з'єднання з орендованою машиною до кінця прогону й помре разом "
             "із терміналом. Для дрібної справи; своя машина по SSH — це не "
             "`go`, а `nysh cloud start`"),
    param: list[str] = typer.Option(
        [], "-p", "--param",
        help="параметр роботи для машини, `ключ=значення` (напр. "
             "`shards=6`, `max_endpoints=600`). Наш обчислений параметр "
             "ваш перекриває"),
    book: int = typer.Option(
        0, "--book",
        help="з `--print`: тека — разова друкована книга (книга пам'яті, список виборців), "
             "значення — рік видання. Номерів і дат у книги немає; том — окремий код"),
    seg_height: int = typer.Option(
        0, "--seg-height",
        help="висота сегментації (0 = рідна 1800). Великий почерк (довідки, бланки, "
             "покажчики), який рідна висота ріже на шматки по 3–5 літер, — 900. "
             "Інша висота — окреме читання: старе піде в `_prev_`"),
    pace: str = typer.Option(
        "", "--pace",
        help="`fast` (типово) — лише машина, що дає ціль темпу, інакше захід чекає "
             "ринку; `cheap` — без цілі: найдешевший захід у межах стелі тисячі "
             "сторінок і годин"),
    min_pph: float = typer.Option(
        0.0, "--min-pph",
        help="підлога темпу, стор/год; діє з `--pace cheap`"),
    machine: int = typer.Option(
        0, "--machine",
        help="орендувати саме цю машину (machine_id з `gpurunner vast offers` або "
             "з реєстру машин): порівняти два прогони на тому самому залізі, взяти "
             "перевірений хост. Ціль темпу на неї не діє, гроші й години — діють"),
    datacenter_only: bool = typer.Option(
        False, "--datacenter-only",
        help="орендувати лише машини датацентрів, без домашніх хостів: менше "
             "обривів посеред заходу, але й машин на ринку в рази менше — "
             "частіше доведеться чекати"),
    any_host: bool = typer.Option(
        False, "--any-host",
        help="брати й домашні хости одразу, без спроби датацентрів. Друк і без "
             "цього переходить на домашні з воротами, коли датацентрів немає"),
    accept_slow_delivery: bool = typer.Option(
        False, "--accept-slow-delivery",
        help="свідомо заплатити за перевезення: без сховища кадри їдуть з дому на "
             "вже орендовану машину, і на повільному каналі вона годинами "
             "приймає дані, а не читає. Понад чверть оренди захід без цього "
             "прапорця не стартує — кошторис назве години й долари"),
    boxes: int = typer.Option(
        1, "--boxes",
        help="партія: розкласти справи на стільки черг, по машині на чергу, з "
             "ОДНИМ рішенням про гроші на всю партію. Машина — на ~10–15 тис. "
             "сторінок (3–4 год роботи)"),
    tick: float = typer.Option(60.0, "--tick", help="як часто питати машину, секунд"),
    as_json: bool = typer.Option(
        False, "--json", help="останнім рядком — один JSON-об'єкт із підсумком"),
    printed: bool = typer.Option(
        False, "--print",
        help="друковане видання (газета, журнал, довідник): читає рушій друку на "
             "орендованій машині; можна назвати теку видання — "
             "`<Назва>/<РІК>/<N (НАСКРІЗНИЙ) РРРР-ММ-ДД>`"),
    vydannia: str = typer.Option(
        "", "--vydannia", help="код видання латинкою (з --print): KOLSELO_PYR — ключ "
                               "VYD/<код>/<рік> назавжди"),
    title: str = typer.Option("", "--title", help="назва видання (з --print); "
                                                  "порожньо — з імені теки"),
    city: str = typer.Option("", "--city", help="місто видання (з --print)"),
    not_an_edition: bool = typer.Option(
        False, "--not-an-edition",
        help="з `--print`: друк, що НЕ є виданням (машинописний опис фонду, робоча "
             "збірка, проба рушія) — без коду видання й без реєстру видань; кожна тека "
             "— окремий прогін, текст у `<--out-root>/<ім'я теки>`"),
    out_root: str = typer.Option(
        "", "--out-root",
        help="з `--not-an-edition`: куди класти текст (типово `derived/print/plain`)"),
) -> None:
    """Прочитати справу на орендованій машині — від кадрів до погашеної оренди.

    Звіряє кадри, стискає завеликі, збирає ваги й раннер в архів, складає план,
    рахує кошторис вилкою й вирішує, чи можна стартувати без людини. Далі захід
    веде ВІДЧЕПЛЕНИЙ наглядач: орендує машину, регулює флот під заміряний темп,
    доганяє пропуски, забирає результат, звіряє повноту по диску, гасить оренду
    й оновлює облік — уже без цієї команди, тож термінал можна закрити одразу.
    Питати про нього — `nysh cloud state`, спиняти — `nysh cloud stop`.

    `--thin` веде захід самотужки, з'єднанням із машиною: воно живе рівно
    стільки, скільки живий термінал, зате не потребує наглядача.

    Після обриву термінала правильна дія — повторити ту саму команду: живий
    захід буде підхоплено, другої машини не візьмуть.

    Коди виходу: 0 готово (або пущено відчеплено) · 2 відмова до оренди ·
    3 збій · 4 неповно · 5 стеля грошей · 6 ринок порожній · 7 стеля годин ·
    8 бракує балансу · 9 машину НЕ погашено · 10 потрібен --confirm ·
    11 партія пущена не вся · 12 квота пошуку ринку · 13 доставка кадрів з'їла
    б понад чверть оренди · 130 перервано.

    `--boxes N` — партія на N машин: вилка й рішення одні на всю партію,
    стан — `nysh cloud state --batch <id>`, згорнути — `nysh cloud stop --batch`.
    """
    import json as _json

    from nyshporka.cloud import go as GO

    def on_event(kind: str, text: str, **_data: object) -> None:
        # Поступ — рядками для людини; у режимі `--json` вони йдуть так само, а
        # машинний читач бере ОСТАННІЙ рядок.
        # `escape`: у тексті подій бувають шляхи й `pip install "пакет[extra]"`,
        # а rich читає квадратні дужки як розмітку й мовчки їх з'їдає.
        style = {"warning": "warn", "failed": "err", "ceiling": "warn"}.get(kind)
        safe = escape(text)
        console.print(f"[{style}]{safe}[/{style}]" if style else safe,
                      highlight=False)

    # 🔴 Форму параметра перевіряємо ТУТ, а не мовчки віддаємо машині: наглядач
    # відкидає елемент без «=» без жодного слова, і людина дізнавалась би про
    # помилку з того, що ручка «не подіяла» — після оренди.
    if bad := [item for item in param if "=" not in item or not item.split("=", 1)[0].strip()]:
        console.print(f"[err]параметр мусить бути `ключ=значення`: "
                      f"{escape(', '.join(bad))}[/err]")
        raise typer.Exit(code=2)

    if printed and script and script != "print":
        console.print("[err]`--print` читає друк — `--script` з ним не йде[/err]")
        raise typer.Exit(code=2)
    if any_host and datacenter_only:
        console.print("[err]`--any-host` і `--datacenter-only` — одне з двох[/err]")
        raise typer.Exit(code=2)
    if any_host and not any(p.split("=", 1)[0].strip() == "datacenter_only" for p in param):
        param = [*param, "datacenter_only=false"]
    res = GO.go(case, backend=backend, budget=budget, max_hours=max_hours,
                max_price=max_price, max_rents=max_rents, confirm=confirm, dry_run=dry_run,
                stage=stage, with_voices=with_, second_voice=not one_voice,
                script="print" if printed else script,
                vydannia=vydannia, title=title, city=city,
                model=model,
                case_key=case_key, rerun=rerun, allow_partial=allow_partial,
                rotate_landscape=rotate_landscape, thin=thin,
                transport={"store": "r2"}.get(transport, transport),
                max_usd_per_1000=max_usd_per_1000, params=param,
                pack_dir=pack_dir, upload_jobs=upload_jobs,
                boxes=boxes, datacenter_only=datacenter_only, pace=pace,
                min_pph=min_pph, machine=machine,
                accept_slow_delivery=accept_slow_delivery, on_event=on_event,
                seg_height=seg_height, book=book, form_cells=form_cells,
                auto_cells=auto_cells, vertical=vertical,
                not_an_edition=not_an_edition, out_root=out_root,
                tick_sec=max(1.0, tick))
    if as_json:
        # `print`, а не rich: один рядок без переносів і розфарбування — його
        # розбирають `json.loads` від останнього рядка виводу.
        print(_json.dumps(res.as_dict(), ensure_ascii=False))
        raise typer.Exit(code=res.exit_code)
    mark = {"ok": "✅", "dry_run": "·", "detached": "▶"}.get(res.verdict, "🔴")
    console.print(f"\n{mark} [bold]{res.verdict}[/bold]"
                  + (f" — {escape(res.why)}" if res.why else ""), highlight=False)
    if res.queues:
        _print_batch(res)
        raise typer.Exit(code=res.exit_code)
    if res.verdict == "detached":
        # Тут «витрачено» ще не існує: наглядач тільки пішов по машину. Замість
        # нулів, які читаються як «безплатно», — чим питати й чим спиняти.
        console.print(f"  сторінок : {res.pages_total}")
        console.print(f"  бюджет   : {_usd(res.budget_usd)} · стеля часу "
                      f"{res.max_hours:g} год" if res.max_hours else "")
        if len(res.cases) > 1:
            # 🔴 Черга друкується поіменно. Одного рядка «вихід» на партію не
            # буває: справи лягають у різні теки, і людина мусить бачити, за що
            # саме вона зараз заплатить.
            console.print(f"  черга    : {len(res.cases)} "
                          f"{_plural(len(res.cases), 'справа', 'справи', 'справ')}")
            for c in res.cases:
                console.print(f"    · {c.pages_total:>5} стор · {c.out_dir}")
            console.print(f"[muted]стан: nysh cloud state {res.cases[0].run_id} · "
                          f"спинити (ВСЮ чергу): nysh cloud stop "
                          f"{res.cases[0].run_id}[/muted]")
        else:
            console.print(f"  вихід    : {res.out_dir}")
            console.print(f"[muted]стан: nysh cloud state {res.run_id} · "
                          f"спинити: nysh cloud stop {res.run_id}[/muted]")
        for note in res.notes:
            console.print(f"[warn]⚠ {escape(note)}[/warn]", highlight=False)
        raise typer.Exit(code=res.exit_code)
    if res.rented:
        console.print(f"  сторінок : {res.pages_done} з {res.pages_total}")
        console.print(f"  витрачено: {_usd(res.spent_usd)} за {res.rent_hours:.2f} год")
        # 🔴 Три стани, а не два. `None` — «не знаємо»: наглядач, що не доповів
        # про старт, міг не взяти нічого, і червоне «НЕ ПОГАШЕНА» тут посилало
        # людину гасити машину, якої не було (звіт 10.10.2026, тричі поспіль).
        console.print("  машина   : " + (
            "погашена" if res.released
            else "[err]НЕ ПОГАШЕНА[/err]" if res.released is False
            else "[warn]невідомо[/warn] — тарифікується зараз: `nysh cloud rent status`"))
    if res.out_dir and res.verdict != "dry_run":
        console.print(f"  вихід    : {res.out_dir}")
    for note in res.notes:
        console.print(f"[warn]⚠ {escape(note)}[/warn]", highlight=False)
    if res.verdict == "needs_confirm":
        console.print("[muted]дозволити цей захід: та сама команда з --confirm; "
                      "підняти стелю назавжди: nysh cloud rent ceiling[/muted]")
    if res.verdict in ("budget_stop", "deadline", "incomplete"):
        console.print("[muted]прочитане збережено; повторна команда дочитає "
                      "решту — готове поїде на машину й не читатиметься вдруге[/muted]")
    raise typer.Exit(code=res.exit_code)


# ── оренда ───────────────────────────────────────────────────────────────────
def _rent_backend(name: str) -> object:
    """Бекенд з орендою за іменем — або чесна підказка, як його поставити."""
    from nyshporka.cloud import registry as REG
    from nyshporka.cloud.base import bills

    reg = REG.load()
    got = reg.get(name)
    if got is None:
        console.print(f"[err]немає бекенда «{name}»: {escape(_RENT_HINT)}[/err]")
        for bad, why in reg.broken:
            console.print(f"[err]  🔴 {bad} — не завантажився: {why}[/err]")
        raise typer.Exit(code=1)
    if not bills(got):
        console.print(f"[err]«{name}» нічого не орендує — ключ і баланс йому "
                      f"не потрібні[/err]")
        raise typer.Exit(code=1)
    return got


@rent_app.command("status")
@route("cloud rent status", skill="run-case-remote",
       when="що зараз тарифікується на акаунті оренди, баланс")
def rent_status(
    backend: str = typer.Option("vast", "--backend", "-b", help="бекенд оренди"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Ключ, баланс і 🔴 що ЗАРАЗ тарифікується на акаунті.

    Головний запобіжник грошей: машина, про яку забули, коштує більше за всі
    прочитані справи разом. Перелік береться в провайдера, а не з нашого
    стану, — саме тому він бачить і те, чого Нишпорка не орендувала.

    Коди виходу: 0 чисто · 1 увійти не можна · 3 щось тарифікується поза
    заходами цього простору, або спитати про це не вдалось.
    """
    b = _rent_backend(backend)
    fn = getattr(b, "status", None)
    if not callable(fn):
        console.print(f"[warn]⚠ бекенд «{backend}» не вміє звітувати про акаунт "
                      f"(немає `status`). Що тарифікується — дивіться в кабінеті "
                      f"провайдера.[/warn]")
        raise typer.Exit(code=1)
    try:
        raw = fn()
    except CloudError as exc:
        console.print(f"[err]{exc}[/err]")
        raise typer.Exit(code=1) from None
    view = _account(raw if isinstance(raw, dict) else {})
    if as_json:
        console.print_json(data={"backend": backend, **view.as_dict()})
        raise typer.Exit(code=view.exit_code)
    console.print(f"[bold]{backend}[/bold]")
    _print_account(view)
    store = getattr(b, "storage_status", None)
    if callable(store):
        got = store()
        console.print(
            f"сховище: бакет «{escape(str(got.get('bucket')))}»" if got.get("configured")
            else "сховище: немає — кадри їдуть прямо на машину "
                 "(`nysh cloud rent storage`)", highlight=False)
    raise typer.Exit(code=view.exit_code)


class _Account:
    """Відповідь `status()` бекенда оренди — розібрана, без жодної домислу.

    🔴 `burning` має ТРИ стани, і зводити їх до двох не можна: перелік машин,
    порожній перелік («нічого не горить») і `None` («спитати не вдалось»).
    Показане як «нічого» невдале питання — це рівно та відповідь, після якої
    забута машина тарифікується тиждень.
    """

    def __init__(self, data: dict[str, object]) -> None:
        from nyshporka.cloud import money as M
        from nyshporka.cloud import state as ST

        self.api_key: bool | None = (bool(data["api_key"])
                                     if "api_key" in data else None)
        self.ssh_key = str(data.get("ssh_key") or "")
        self.balance = M.as_number(data.get("balance_usd"))
        raw_problems = data.get("problems")
        self.problems = ([str(p) for p in raw_problems if str(p).strip()]
                         if isinstance(raw_problems, list) else [])
        self.ready: bool | None = bool(data["ready"]) if "ready" in data else None
        self.ceiling = M.autostart_ceiling()
        burning = data.get("burning")
        self.burning_known = isinstance(burning, list)
        # Чиї це машини: звіряємо з власними живими заходами. Чужа — не помилка
        # (людина могла орендувати щось сама), але сказати про неї треба вголос.
        #
        # 🔴 Відчеплений захід машини в нашому записі НЕ має — її бере й тримає
        # наглядач. Доти кожна така машина виглядала «не з заходів цього
        # простору», тобто власний живий захід звітував як чужа забута оренда:
        # найгірша з можливих неправд у команді, яку читають саме для того, щоб
        # вирішити, що гасити. Тому для них питаємо наглядача — він знає, який
        # інстанс узяв.
        ours = {str(s.box.get("id")): s.run_id for s in ST.live() if s.box}
        #: Заходи, про власника машини яких спитати не вдалось. Без цього
        #: рядка їхні машини мовчки лягають у «НЕ з заходів цього простору» —
        #: тобто команда радить гасити власний живий захід.
        self.owner_unknown: list[str] = []
        stranger = {str(r.get("instance_id") or "") for r in (burning or [])
                    if isinstance(r, dict)} - set(ours) - {""} \
            if isinstance(burning, list) else set()
        if stranger:
            self._ask_supervisors(ST, ours, stranger)
        self.rows: list[dict[str, object]] = []
        for r in (burning if isinstance(burning, list) else []):
            if not isinstance(r, dict):
                continue
            iid = str(r.get("instance_id") or "")
            self.rows.append({
                "instance_id": iid, "label": str(r.get("label") or ""),
                "gpu_name": str(r.get("gpu_name") or ""),
                "status": str(r.get("status") or ""),
                "price_usd_h": M.as_number(r.get("dph_total")),
                "run_id": ours.get(iid, "")})

    def _ask_supervisors(self, ST: Any, ours: dict[str, str], stranger: set[str]) -> None:
        """Чиї машини `stranger` — спитати наглядачів, новіші першими.

        🔴 Питати лише тоді, коли горить машина, якої ми не впізнали, і лише
        доки її не впізнали. Колись команда питала КОЖЕН незакритий захід
        простору, по процесу `gpurunner` на кожен: після 130 тис. сторінок
        це тисячі записів по ~1 с, тобто година без жодного рядка виводу, і
        людина бачила «зависло» (лист 20.10.2026). Одна сесія наглядача веде
        цілу чергу заходів — її питаємо один раз.
        """
        from nyshporka.cloud import supervised as SUP

        deadline = time.monotonic() + ASK_SUPERVISORS_SEC
        asked: dict[str, str] = {}
        for st in ST.live():
            if not stranger:
                return
            if not st.supervisor or st.phase in ("done", "failed"):
                continue
            if st.supervisor in asked:
                continue
            left = deadline - time.monotonic()
            if left <= 0:
                self.owner_unknown.append(st.run_id)
                continue
            asked[st.supervisor] = st.run_id
            try:
                box = SUP.state_of_session(
                    st.supervisor, timeout=min(ASK_ONE_SUPERVISOR_SEC, left)).get("box")
            except (SUP.SupervisorMissing, subprocess.TimeoutExpired):
                self.owner_unknown.append(st.run_id)
                continue
            iid = str((box or {}).get("instance_id") or "") if isinstance(box, dict) else ""
            if iid:
                ours.setdefault(iid, st.run_id)
                stranger.discard(iid)

    @property
    def exit_code(self) -> int:
        """0 — чисто; 1 — увійти не можна (ключ, проблеми); 3 — щось
        тарифікується ПОЗА заходами цього простору або спитати не вдалось.

        Трійка — для агента, який питає «чи не горить щось забуте»: на це
        питання «не знаю» не може виглядати як «ні».
        """
        if self.api_key is False or self.problems:
            return 1
        if not self.burning_known or any(not r["run_id"] for r in self.rows):
            return 3
        return 0

    def as_dict(self) -> dict[str, object]:
        return {"ready": self.ready, "problems": self.problems,
                "api_key": self.api_key, "ssh_key": self.ssh_key or None,
                "balance_usd": self.balance,
                "autostart_max_usd": self.ceiling,
                "burning": self.rows if self.burning_known else None,
                # Порожній список — карта власників повна; непорожній — ці
                # заходи спитати не було чим, і «не з заходів цього простору»
                # про їхні машини читати не можна.
                "owner_unknown": self.owner_unknown}


def _account(data: dict[str, object]) -> _Account:
    return _Account(data)


def _print_account(view: _Account) -> None:
    key = {True: "✅ є", False: "[err]🔴 немає — nysh cloud rent login[/err]",
           None: "невідомо"}[view.api_key]
    console.print(f"  ключ API : {key}")
    # Відсутній SSH-ключ — не проблема: пару згенерує перша оренда.
    console.print(f"  ключ SSH : {view.ssh_key or 'ще немає — зʼявиться з першою орендою'}",
                  highlight=False)
    console.print(f"  баланс   : {_usd(view.balance)}")
    console.print(f"  автозапуск без людини — до {_usd(view.ceiling)}")
    for p in view.problems:
        console.print(f"  [err]🔴 {p}[/err]", highlight=False)
    if view.owner_unknown:
        # 🔴 Машину відчепленого заходу знає лише наглядач. Не спитавши його,
        # ми не маємо права називати її чужою — а нижче саме так і написано.
        named = ", ".join(view.owner_unknown[:OWNER_UNKNOWN_SHOWN])
        more = len(view.owner_unknown) - OWNER_UNKNOWN_SHOWN
        if more > 0:
            named += f" і ще {more}"
        console.print(f"  [warn]⚠ чиї машини — неповно: наглядачів заходів {named} "
                      f"спитати не вдалось (у середовищі немає пакета оренди або "
                      f"наглядач не відповів). Їхня машина нижче може виглядати "
                      f"чужою.[/warn]")
    if not view.burning_known:
        console.print("  [warn]⚠ що тарифікується — НЕВІДОМО: спитати в провайдера "
                      "не вдалось. Це не «нічого»: повторіть або звірте в його "
                      "кабінеті.[/warn]")
    elif not view.rows:
        console.print("  тарифікується: нічого ✅")
    else:
        prices = [r["price_usd_h"] for r in view.rows]
        known = [p for p in prices if isinstance(p, float)]
        total = (f"разом {_usd(sum(known), 3)}/год"
                 if len(known) == len(prices) else "сума невідома")
        console.print(f"  [err]🔴 тарифікується зараз: {len(view.rows)} · {total}[/err]")
        for r in view.rows:
            whose = (f"захід {r['run_id']}" if r["run_id"]
                     else "[warn]НЕ з заходів цього простору[/warn]")
            price = r["price_usd_h"]
            console.print(
                f"    {r['instance_id']} {r['label']} {r['gpu_name']} · "
                f"{_usd(price if isinstance(price, float) else None, 3)}/год · "
                f"{r['status'] or 'стан невідомий'} · {whose}", highlight=False)


#: Адреса РЕЄСТРАЦІЇ у провайдера — для того, хто акаунта ще не має. Першим
#: питаємо сам бекенд (`signup_url()`); таблиця — на випадок старішого пакета
#: оренди, який цього методу ще не знає. Адреса Vast реферальна: проєкт дістає
#: від провайдера частку з поповнень, людині це нічого не коштує. 🔴 Чіпляється
#: реферал лише в мить реєстрації, тому голу адресу провайдера новачкові не
#: показуємо ніде — ні тут, ні в документації, ні в скілі помічника.
SIGNUP_URLS = {"vast": "https://cloud.vast.ai/?ref_id=623398"}


def signup_url(backend: str, b: object | None = None) -> str:
    """Адреса реєстрації для бекенда або `""`, коли її ніхто не знає."""
    fn = getattr(b, "signup_url", None)
    if callable(fn):
        try:
            got = str(fn() or "").strip()
        except Exception:
            got = ""
        if got.startswith("https://"):
            return got
    return SIGNUP_URLS.get(backend, "")


@rent_app.command("signup")
@route("cloud rent signup", tier="rare", skill="run-case-remote",
       when="у людини ще немає акаунта в провайдера оренди — сторінка "
            "реєстрації; іншої адреси не давати")
def rent_signup(
    backend: str = typer.Option("vast", "--backend", "-b", help="бекенд оренди"),
    no_open: bool = typer.Option(
        False, "--no-open", help="лише надрукувати адресу, браузера не відкривати"),
) -> None:
    """Завести акаунт у провайдера оренди: відкрити сторінку реєстрації.

    Крок для того, хто провайдером ще не користувався. Працює й без пакета
    оренди. Після реєстрації — поповнити баланс на кілька доларів, узяти ключ
    API в кабінеті й віддати його: `nysh cloud rent login`.
    """
    from nyshporka.cloud import registry as REG

    url = signup_url(backend, REG.load().get(backend))
    if not url:
        console.print(f"[err]адреси реєстрації для «{backend}» немає — дивіться "
                      f"документацію цього бекенда[/err]")
        raise typer.Exit(code=1)
    opened = False
    if not no_open:
        import webbrowser

        try:
            opened = bool(webbrowser.open(url))
        except Exception:
            opened = False
    console.print(("сторінку реєстрації відкрито в браузері: " if opened
                   else "сторінка реєстрації: ") + url, highlight=False,
                  soft_wrap=True)
    console.print("  1. зареєструйтесь за цим посиланням і поповніть баланс "
                  "на кілька доларів\n"
                  "  2. у кабінеті: Account → API Keys → створіть ключ\n"
                  "  3. віддайте ключ: nysh cloud rent login")
    console.print("[muted]посилання реферальне: вам воно нічого не коштує, а "
                  "Нишпорка дістає від провайдера невелику частку з ваших "
                  "поповнень[/muted]")


#: Звідки взяти ключ, якщо його не дали прапорцем. Загальне ім'я — перше; друге
#: складається з імені бекенда (`VAST_API_KEY`), бо саме так його вже тримають
#: ті, хто користувався провайдером раніше.
ENV_RENT_KEY = "NYSHPORKA_RENT_KEY"


@rent_app.command("login")
@route("cloud rent login", tier="rare", skill="run-case-remote", mutates=True)
def rent_login(
    backend: str = typer.Option("vast", "--backend", "-b", help="бекенд оренди"),
    key: str = typer.Option(
        "", "--key",
        help="ключ API провайдера. ⚠ З прапорця він лишається в історії "
             "оболонки — без прапорця ключ питається прихованим запитом"),
) -> None:
    """Віддати ключ API провайдера бекенду оренди.

    🔴 Нишпорка ключа не зберігає й не друкує: він іде в `login` бекенда, і де
    лежати — вирішує той (зазвичай там само, де його тримає власний клієнт
    провайдера). У просторі дослідження ключа немає й не буде: простір кладуть
    у git і в хмарну синхронізацію.
    """
    import os

    b = _rent_backend(backend)
    fn = getattr(b, "login", None)
    if not callable(fn):
        console.print(f"[err]бекенд «{backend}» не приймає ключ командою (немає "
                      f"`login`) — налаштуйте його так, як каже його документація[/err]")
        raise typer.Exit(code=1)
    secret = (key or os.environ.get(ENV_RENT_KEY, "")
              or os.environ.get(f"{backend.upper()}_API_KEY", "")).strip()
    if not secret:
        url = signup_url(backend, b)
        if url:
            # Ключ питаємо в людини, яка, можливо, акаунта ще не має: адреса
            # реєстрації мусить бути в неї перед очима саме тут.
            console.print(f"[muted]акаунта ще немає? реєстрація: {url} "
                          f"(або: nysh cloud rent signup)[/muted]",
                          highlight=False, soft_wrap=True)
        secret = str(typer.prompt(f"ключ API «{backend}»", hide_input=True)).strip()
    if not secret:
        console.print("[err]ключ порожній[/err]")
        raise typer.Exit(code=1)
    try:
        raw = fn(secret)
    except CloudError as exc:
        # 🔴 Текст чужого винятку може нести ключ (бекенди люблять цитувати
        # запит) — вирізаємо його перед друком.
        console.print(f"[err]{str(exc).replace(secret, '***')}[/err]",
                      highlight=False)
        raise typer.Exit(code=1) from None
    # `login` повертає той самий звіт, що й `status`. 🔴 Ключ, який провайдер
    # ВІДХИЛИВ, бекенд однаково зберігає — і каже про це рядком у `problems`.
    # Тож «метод не кинув» ще не означає «увійшли»: відмова читається звідти.
    view = _account(raw if isinstance(raw, dict) else {})
    view.problems = [p.replace(secret, "***") for p in view.problems]
    if view.problems or view.api_key is False:
        console.print(f"[err]🔴 увійти не вдалось — бекенд «{backend}» ключ "
                      f"зберіг, але працювати з ним не може:[/err]")
        _print_account(view)
        raise typer.Exit(code=1)
    console.print(f"✅ ключ прийнято бекендом «{backend}»")
    _print_account(view)
    console.print("[muted]далі — сухий прогін без оренди: nysh cloud go "
                  "<справа> із прапорцем сухого прогону[/muted]")


@rent_app.command("storage")
@route("cloud rent storage", tier="rare", skill="run-case-remote", mutates=True)
def rent_storage(
    backend: str = typer.Option("vast", "--backend", "-b", help="бекенд оренди"),
    account: str = typer.Option(
        "", "--account", help="ідентифікатор акаунта Cloudflare (32 знаки, видно "
                              "в кабінеті праворуч, «Account ID»)"),
    endpoint: str = typer.Option(
        "", "--endpoint", help="повна адреса S3-сховища замість --account"),
    bucket: str = typer.Option("", "--bucket", help="бакет (типово `gpurunner-htr`)"),
    check: bool = typer.Option(
        False, "--check", help="лише перевірити вже збережений доступ"),
) -> None:
    """Проміжне сховище (Cloudflare R2) для хмарних заходів — за бажанням.

    Без сховища кадри їдуть з дому прямо на машину, і кожна переоренда
    (машина впала, хост відвалився) везе їх з дому вдруге, а свіжі чекпоінти
    приходять додому раз на 5 хв. Зі сховищем кадри заливаються один раз,
    чекпоінти лягають туди кожні 2 хв, а нова машина підхоплює роботу з них
    сама — навіть коли ваш комп'ютер вимкнено.

    Ключі (`R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`) беруться з середовища,
    а немає — питаються прихованим запитом. 🔴 Нишпорка їх не зберігає й не
    друкує: вони йдуть бекенду оренди. Без параметрів — показати, що налаштовано.
    """
    import os

    b = _rent_backend(backend)
    show = getattr(b, "storage_status", None)
    login = getattr(b, "storage_login", None)
    if not callable(show) or not callable(login):
        console.print(f"[err]бекенд «{backend}» не вміє налаштовувати сховище — оновіть "
                      f"пакет оренди: `nysh update` (gpuhire ≥ 0.6.3)[/err]")
        raise typer.Exit(code=1)
    if not (account or endpoint or bucket or check):
        view = show()
        if view.get("configured"):
            console.print(f"✅ сховище: бакет «{escape(str(view.get('bucket')))}» · "
                          f"{escape(str(view.get('endpoint')))}", highlight=False)
            console.print("[muted]перевірити доступ — `nysh cloud rent storage "
                          "--check`[/muted]")
        else:
            console.print("сховища немає — кадри їдуть прямо на машину. Налаштувати: "
                          "`nysh cloud rent storage --account <Account ID> "
                          "--bucket <бакет>`")
        return
    from nyshporka.cloud.base import CloudError

    key = secret = ""
    if not check:
        key = (os.environ.get("R2_ACCESS_KEY_ID", "").strip()
               or str(typer.prompt("ключ доступу токена R2 (Access Key ID)",
                                   hide_input=True)).strip())
        secret = (os.environ.get("R2_SECRET_ACCESS_KEY", "").strip()
                  or str(typer.prompt("секрет токена R2 (Secret Access Key)",
                                      hide_input=True)).strip())
    verify = getattr(b, "storage_check", None)
    try:
        if check and callable(verify):
            raw = verify()
        elif check:
            console.print("[err]бекенд не вміє перевіряти сховище окремо — оновіть "
                          "`nysh update`[/err]")
            raise typer.Exit(code=1)
        else:
            raw = login(key, secret, account=account, endpoint=endpoint, bucket=bucket)
    except CloudError as exc:
        text = str(exc)
        for s in (key, secret):
            if s:
                text = text.replace(s, "***")
        console.print(f"[err]{escape(text)}[/err]", highlight=False)
        raise typer.Exit(code=1) from None
    problems = [str(p) for p in (raw.get("problems") or [])]
    for s in (key, secret):
        if s:
            problems = [p.replace(s, "***") for p in problems]
    where = f"бакет «{raw.get('bucket')}» · {raw.get('endpoint')}"
    if problems:
        console.print(f"[err]🔴 доступ збережено, але захід ним скористатись не "
                      f"зможе ({escape(where)}):[/err]", highlight=False)
        for p in problems:
            console.print(f"[err]  · {escape(p)}[/err]", highlight=False)
        raise typer.Exit(code=1)
    console.print(f"✅ сховище працює: {escape(where)}", highlight=False)
    console.print("[muted]наступний `nysh cloud go` повезе кадри через нього сам "
                  "(`--transport auto`)[/muted]")


@rent_app.command("ceiling")
@route("cloud rent ceiling", skill="run-case-remote", mutates=True,
       when="стеля автозапуску хмарного прогону без людини")
def rent_ceiling(
    usd: float | None = typer.Argument(
        None, help="нова стеля, $; порожньо — показати чинну"),
) -> None:
    """Стеля автозапуску: до якої суми `nysh cloud go` стартує без людини.

    Порівнюється з ВЕРХОМ вилки кошторису, а не з прогнозом: захід, який
    «мав коштувати долар», на щільному письмі коштує два з половиною.
    """
    from nyshporka.cloud import money as M

    if usd is None:
        console.print(f"стеля автозапуску: {_usd(M.autostart_ceiling())}")
        return
    try:
        got = M.set_autostart_ceiling(usd)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from None
    console.print(f"✅ стеля автозапуску: {_usd(got)}")
