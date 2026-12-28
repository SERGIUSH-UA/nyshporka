"""`nysh opys` — Засіки: прочитати опис фонду й віддати в Супрягу, шукати по описах.

🔴 Монтується в `nysh` лише з увімкненим флагом `NYSH_OPYSY`
(`nyshporka.features`); без нього команди немає взагалі.

🔴 Назви справ і рядки опису — чужий текст: у друк лише через `untrusted`.
"""
from __future__ import annotations

from typing import Any

import typer

from nyshporka import brand
from nyshporka.cli_emit import answer as _answer
from nyshporka.cli_emit import notes, untrusted
from nyshporka.core.routes import route

app = typer.Typer(help="Засіки — описи фондів у Супрязі: прочитати опис (`read`), віддати (`push`), "
                           "шукати по описах (`search`).",
                  no_args_is_help=True)
console = brand.console()


def _e(value: Any) -> str:
    return untrusted(value)


def _print_verdict(d: dict[str, Any]) -> None:
    s = d.get("summary") or {}
    if s:
        console.print(f"сторінок прочитано [bold]{_e(s.get('pages_read'))}[/bold] з "
                      f"{_e(s.get('pages_total'))} · справ {_e(s.get('rows'))}, "
                      f"нормалізовано {_e(s.get('rows_normalized'))} · "
                      f"№: {_e(s.get('no_status'))}")
    v = d.get("verdict") or {}
    for r in v.get("refusals") or []:
        console.print(f"[red]✗[/red] {_e(r)}")
    for w in v.get("warnings") or []:
        console.print(f"[yellow]•[/yellow] {_e(w.get('text'))}")
    if v.get("passed"):
        console.print("[green]ворота пройдено[/green]")


@app.command("check")
def check_cmd(
    folder: str = typer.Argument(..., help="робоча тека опису"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Перевірити робочу теку опису воротами Супряги, нічого не пакуючи."""
    from nyshporka import ops as O

    env = O.call("opysy.check", {"dir": folder})
    if _answer(env, as_json):
        return
    _print_verdict(env.data or {})


@app.command("pack")
def pack_cmd(
    folder: str = typer.Argument(..., help="робоча тека опису"),
    out: str = typer.Option(..., "--out", help="файл .nyshopys або тека для нього"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Спакувати опис у `.nyshopys` — лише якщо ворота пропускають."""
    from nyshporka import ops as O

    env = O.call("opysy.pack", {"dir": folder, "out": out})
    if _answer(env, as_json):
        return
    d = env.data or {}
    _print_verdict(d)
    if d.get("file"):
        console.print(f"пакет: {_e(d['file'])} · {_e(d.get('bytes'))} байт · "
                      f"sha256 {_e(str(d.get('sha256'))[:16])}…")


@app.command("policy")
def policy_cmd(
    repo: str = typer.Argument(..., help="архів: ЦДІАК, ДАОО…"),
    fond: str = typer.Argument(..., help="фонд"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Чи приймає Супряга описи цього фонду — до прогону."""
    from nyshporka import ops as O

    env = O.call("opysy.policy", {"repo": repo, "fond": fond})
    if _answer(env, as_json):
        return
    d = env.data or {}
    if d.get("open"):
        console.print(f"{_e(d.get('repo'))} ф.{_e(d.get('fond'))}: описи приймаються")
    else:
        console.print(f"[red]{_e(d.get('repo'))} ф.{_e(d.get('fond'))}[/red]: {_e(d.get('why'))}")


@app.command("push")
def push_cmd(
    file: str = typer.Argument(..., help="робоча тека опису (`nysh opys read`) або пакет .nyshopys"),
    norm_model: str = typer.Option("", "--norm-model",
                                   help="модель, що нормалізувала назви (один раз; далі пам'ятається)"),
    znovu: bool = typer.Option(False, "--znovu", help="залити, навіть якщо цей самий пакет уже залито"),
    na_obmin: bool = typer.Option(False, "--na-obmin",
                                  help="віддати нормалізацію назв на обмін: опис приймається без неї"),
    bez_navchannia: bool = typer.Option(False, "--bez-navchannia",
                                        help="не віддавати матеріал для навчання (геометрія рядків, "
                                             "кропи колонки №)"),
    tom: str = typer.Option("", "--tom", help="том уже прочитаної теки, якщо опис видано кількома "
                                              "томами: 1, «ч. 2»"),
    opys: str = typer.Option("", "--opys", help="виправити номер опису в теці перед заливкою"),
    base: str = typer.Option("", "--base", help="адреса пулу; порожньо — типова"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Віддати опис у Супрягу. Тека — усе за раз: відповіді нормалізації, пакет, ворота, заливка,
    матеріал для навчання (за умовами Засік)."""
    from nyshporka import ops as O

    env = O.call("opysy.push", {"file": file, "norm_model": norm_model, "znovu": znovu,
                                "na_obmin": na_obmin, "bez_navchannia": bez_navchannia,
                                "tom": tom, "opys": opys,
                                "base": base})
    if _answer(env, as_json):
        return
    d = env.data or {}
    s = d.get("summary") or {}
    if d.get("duplicate"):
        console.print(f"{_e(d.get('shyfra'))}: той самий пакет уже в Супрязі "
                      f"(внесок {_e(d.get('vnesok'))})" + (f" — {_e(d['text'])}" if d.get("text") else ""))
    else:
        console.print(f"[green]прийнято[/green] {_e(d.get('shyfra'))} · внесок {_e(d.get('vnesok'))} · "
                      f"сторінок {_e(s.get('pages_read'))}/{_e(s.get('pages_total'))} · "
                      f"справ {_e(s.get('rows'))}")
        if d.get("obmin"):
            console.print("  нормалізацію назв віддано на обмін — її візьме інший учасник "
                          "(`nysh opys obmin`)")
        for w in d.get("warnings") or []:
            console.print(f"[yellow]•[/yellow] {_e(w.get('text'))}")
    nv = d.get("navchannia")
    if nv:
        console.print(f"  матеріал для навчання: сторінок {_e(nv.get('storinok'))} · кропів колонки № "
                      f"{_e(nv.get('kropiv'))} · {_e(round((nv.get('bytes') or 0) / 1048576, 1))} МБ")
    for w in env.warnings:
        if getattr(w, "code", "") in ("navchannia", "stara_shyfra"):
            console.print(f"[yellow]•[/yellow] {_e(w.text)}")


@app.command("search")
def search_cmd(
    q: list[str] = typer.Argument(..., help="що шукати"),
    repo: str = typer.Option("", "--repo", help="лише в цьому архіві"),
    fond: str = typer.Option("", "--fond", help="лише в цьому фонді"),
    limit: int = typer.Option(50, "--limit", help="скільки збігів показати"),
    base: str = typer.Option("", "--base", help="адреса пулу; порожньо — типова"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Нечіткий пошук по описах фондів у Супрязі: справа, сторінка, посилання на скан."""
    from nyshporka import ops as O

    env = O.call("opysy.search", {"q": " ".join(q), "repo": repo, "fond": fond,
                                  "limit": limit, "base": base})
    if _answer(env, as_json):
        return
    d = env.data or {}
    zbihy = d.get("zbihy")
    if zbihy is None:
        console.print(f"збігів {_skilky(d)}: "
                      + ", ".join(f"{_e(k)} — {_e(v)}" for k, v in (d.get("za_opysamy") or {}).items()))
        _nepovno(d)
        console.print(_e(d.get("uviity") or ""))
        return
    if not zbihy:
        _nepovno(d)
        bez = d.get("bez_zbihu") or []
        if bez:
            console.print(f"у описах Супряги не знайшлось (немає ніде: {_e(', '.join(bez))})")
        elif len(" ".join(q).split()) > 1:
            # Кожне слово десь є, але не разом: голе «не знайшлось» тут збрехало б, що
            # слів немає, і людина закрила б напрям (перевірка на проді 22.11.2026).
            console.print("у описах Супряги кожне слово трапляється, але не разом на одній "
                          "сторінці чи в одній справі — спробуйте слова окремо")
        else:
            console.print("у описах Супряги не знайшлось")
        return
    console.print(f"збігів {_skilky(d)} · сторінка {_e(d.get('storinka'))} з {_e(d.get('storinok'))}")
    _nepovno(d)
    for z in zbihy:
        mistse = f"кадр {_e(z.get('page'))}" + (
            "" if z.get("half") is None else (", ліва" if z.get("half") == 0 else ", права"))
        if z.get("riadok"):
            no = f"№ {_e(z.get('no'))}{_e(z.get('letter'))}" if z.get("no") is not None else "№ ?"
            zvir = " (звірити №)" if z.get("no_status") == "unconfirmed" else ""
            if z.get("no_span"):
                zvir = f" (рядок охоплює №{_e(z.get('no_span'))} — звірте номер)"
            nazva = z.get("title_norm") or z.get("title_raw")
            console.print(f"[bold]{_e(z.get('shyfra'))}[/bold] {no}{zvir} — {_e(nazva)}")
        else:
            console.print(f"[bold]{_e(z.get('shyfra'))}[/bold] — збіг у тексті сторінки")
        console.print(f"   {mistse} · {_e(z.get('posylannia'))}")
        for p in z.get("pravyla") or []:
            console.print(f"   [dim]за правилом: {_e(p)}[/dim]")
    inshi = d.get("inshi_chytannia") or {}
    if inshi:
        # Опис у видачі — одним читанням (найсвіжішим зі збігом); інші читання того самого
        # опису теж мають збіг, і людина має знати, що їх можна відкрити на картці опису.
        console.print("ще в інших читаннях того самого опису: "
                      + ", ".join(f"{_e(k)} — {_e(v)}" for k, v in inshi.items()))


def _skilky(d: dict[str, Any]) -> str:
    """Скільки збігів. Понад стелю сервер рахує лише перші знайдені, тож число — «понад N»,
    а не точне (1000 на частому слові читалось як «рівно тисяча»)."""
    if d.get("nepovno"):
        return f"понад {_e(d.get('stelia'))}"
    return _e(d.get("zbihiv"))


def _nepovno(d: dict[str, Any]) -> None:
    """Видача неповна: що саме неповне і що з цим робити. Плюс «ще індексується» — описи,
    яких пошук ще не бачить (індексація на сервері — у фоні після заливки)."""
    n = int(d.get("indeksuietsia") or 0)
    if n:
        console.print(f"[yellow]•[/yellow] ще індексується описів: {n} — їх у видачі немає, "
                      "повторіть пошук за хвилину")
    if not d.get("nepovno"):
        return
    de = d.get("nepovno_de")
    if de == "riadky":
        console.print("[yellow]•[/yellow] справ-збігів понад стелю: показано перші знайдені, а не "
                      "найближчі; видача не гортається, текст сторінок не шукався")
    elif de == "rozghortannia":
        console.print("[yellow]•[/yellow] коротке часте слово: узято лише найближчі написання, "
                      "далекі в видачу не ввійшли — обмежте --fond (у фонді пошук повний)")
    else:
        console.print("[yellow]•[/yellow] сторінок-збігів понад стелю: справи — усі, сторінки "
                      "не перелічено")
    chasti = d.get("chasti") or []
    if chasti:
        console.print(f"[yellow]•[/yellow] надто часті слова: {_e(', '.join(chasti))} — "
                      "уточніть запит (прізвище, село) або обмежте --repo / --fond")


@app.command("names")
def names_cmd(
    repo: str = typer.Argument(..., help="архів: ЦДІАК, ДАОО…"),
    fond: str = typer.Argument(..., help="фонд"),
    opys: str = typer.Option("", "--opys", help="лише цей опис"),
    q: str = typer.Option("", "--q", help="лише назви, що містять це"),
    page: int = typer.Option(1, "--page", help="сторінка словника"),
    base: str = typer.Option("", "--base", help="адреса пулу; порожньо — типова"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Словник власних назв фонду: написання, сусіди-підказки, правило, rk для доказу."""
    from nyshporka import ops as O

    env = O.call("opysy.names", {"repo": repo, "fond": fond, "opys": opys, "q": q,
                                 "page": page, "base": base})
    if _answer(env, as_json):
        return
    d = env.data or {}
    console.print(f"назв {_e(d.get('usioho'))} · сторінка {_e(d.get('storinka'))} з "
                  f"{_e(d.get('storinok'))}")
    for k in d.get("klastery") or []:
        napys = ", ".join(f"{_e(s)} ×{_e(n)}" for s, n in k.get("napysannia") or [])
        console.print(f"[bold]{_e(k.get('kliuch'))}[/bold] ({_e(k.get('usioho'))}): {napys}")
        if k.get("susidy"):
            console.print(f"   поруч: {_e(', '.join(k['susidy']))}")
        p = k.get("pravylo")
        if p:
            console.print(f"   правило №{_e(p.get('id'))} ({_e(p.get('stan'))}): "
                          f"{_e(', '.join(p.get('z') or []))} → {_e(p.get('na'))}")
        for x in k.get("pryklady") or []:
            console.print(f"   [dim]{_e(x.get('shyfra'))} № {_e(x.get('no'))} · кадр "
                          f"{_e(x.get('page'))} · rk {_e(x.get('rk'))}[/dim] "
                          f"{_e(x.get('title_norm'))}")


rule_app = typer.Typer(help="Правила підстановки власних назв в описах фонду.",
                       no_args_is_help=True)
app.add_typer(rule_app, name="rule")


def _print_rule(p: dict[str, Any]) -> None:
    mezha = f"{_e(p.get('repo'))} {_e(p.get('fond') or '*')}" + (
        f"-{_e(p.get('opys'))}" if p.get("opys") else "")
    # Стан — у круглих дужках: квадратні Rich читає як тег розмітки й мовчки ковтає
    # («[diie]» зникав із друку — живий прогін 23.11.2026).
    console.print(f"№{_e(p.get('id'))} ({_e(p.get('stan'))}) {mezha}: "
                  f"{_e(', '.join(p.get('z') or []))} → [bold]{_e(p.get('na'))}[/bold]")


@rule_app.command("add")
def rule_add_cmd(
    repo: str = typer.Argument(..., help="архів"),
    fond: str = typer.Argument(..., help="фонд"),
    variants: list[str] = typer.Option(..., "--from", help="спотворене написання (можна кілька)"),
    to: str = typer.Option(..., "--to", help="певне написання"),
    evidence: str = typer.Option(..., "--evidence", help="rk рядка з певним написанням"),
    opys: str = typer.Option("", "--opys", help="лише в цьому описі"),
    kind: str = typer.Option("prizvyshche", "--kind",
                             help="prizvyshche / mistse / posadovets / inshe"),
    reason: str = typer.Option("", "--reason", help="чому певно"),
    base: str = typer.Option("", "--base", help="адреса пулу; порожньо — типова"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Звести варіанти до певного написання. Сирий текст не змінюється — лише пошук."""
    from nyshporka import ops as O

    env = O.call("opysy.rule_add", {"repo": repo, "fond": fond, "variants": variants, "to": to,
                                    "evidence": evidence, "opys": opys, "kind": kind,
                                    "reason": reason, "base": base})
    if _answer(env, as_json):
        return
    p = env.data or {}
    _print_rule(p)
    if p.get("stan") == "zapyt":
        console.print("[yellow]•[/yellow] у межі є чужі внески — правило чекає рішення")


@rule_app.command("list")
def rule_list_cmd(
    repo: str = typer.Argument(..., help="архів"),
    fond: str = typer.Argument("", help="фонд; порожньо — усі правила архіву"),
    state: str = typer.Option("", "--state", help="diie / zapyt / vidkhyleno / vidkocheno"),
    base: str = typer.Option("", "--base", help="адреса пулу; порожньо — типова"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Правила підстановки фонду: що зведено, що чекає рішення."""
    from nyshporka import ops as O

    env = O.call("opysy.rules", {"repo": repo, "fond": fond, "state": state, "base": base})
    if _answer(env, as_json):
        return
    ps = (env.data or {}).get("pravyla") or []
    if not ps:
        console.print("правил немає")
    for p in ps:
        _print_rule(p)


@rule_app.command("undo")
def rule_undo_cmd(
    rule_id: int = typer.Argument(..., help="номер правила"),
    reason: str = typer.Option("", "--reason", help="чому скасовано"),
    base: str = typer.Option("", "--base", help="адреса пулу; порожньо — типова"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Скасувати правило: пошук знову без нього (сирий текст і не змінювався)."""
    from nyshporka import ops as O

    env = O.call("opysy.rule_undo", {"id": rule_id, "reason": reason, "base": base})
    if _answer(env, as_json):
        return
    _print_rule(env.data or {})


# ── Читання опису: init → pages → (nysh read) → table → norm → build → pack → push ─────────


def _next(d: dict[str, Any]) -> None:
    if d.get("next"):
        console.print(f"далі: [bold]{_e(d['next'])}[/bold]")


@app.command("read")
def read_cmd(
    folders: list[str] = typer.Argument(..., help="робоча тека опису (повтор — продовжує з місця); "
                                                   "кілька тек — одним заходом у хмару"),
    pdf: str = typer.Option("", "--pdf", help="PDF опису — той самий файл, що опубліковано"),
    repo: str = typer.Option("", "--repo", help="архів: ЦДІАК, ДАОО…"),
    fond: str = typer.Option("", "--fond", help="фонд"),
    opys: str = typer.Option("", "--opys", help="номер опису"),
    tom: str = typer.Option("", "--tom", help="том, якщо опис видано кількома томами: 1, «ч. 2»; "
                                              "кожен том — своя тека"),
    url: str = typer.Option("", "--url", help="де файл опубліковано: сайт архіву чи Commons"),
    published: str = typer.Option("", "--published", help="оригінал за адресою (напр. djvu), "
                                                          "якщо PDF — перетворення"),
    title: str = typer.Option("", "--title", help="установа фонду (для нормалізації)"),
    years: str = typer.Option("", "--years", help="роки фонду (для нормалізації)"),
    language: str = typer.Option("", "--language", help="мова опису; порожньо — з тексту"),
    script: str = typer.Option("", "--script", help="latin / cyrillic; порожньо — як вирішить читання"),
    form: str = typer.Option("hand_ruled", "--form", help="hand_ruled (рукопис) · typed (машинопис)"),
    de: str = typer.Option("auto", "--de", help="де читати: hmara (орендована карта) · lokalno (ця "
                                                "машина) · auto (хмара, якщо плагін оренди стоїть). "
                                                "Машинопис — лише хмара"),
    hmara_param: list[str] = typer.Option([], "--param", "-p", help="параметр хмарного заходу "
                                                                    "`ключ=значення`, як у `nysh cloud go`"),
    confirm: bool = typer.Option(False, "--confirm", help="дозвіл ЛЮДИНИ на хмарний захід понад стелю "
                                                          "автозапуску"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Прочитати опис фонду одним кроком: паспорт, сторінки, читання, таблиця справ, пачки
    нормалізації. Перервалось — та сама команда продовжить. Читання в хмарі відчеплене: команда
    ставить захід і виходить, повтор забирає результат. Кілька вже заведених тек — хмара читає їх
    ОДНИМ заходом (одна черга на одну машину), а не орендою на кожен опис."""
    from nyshporka import ops as O

    if len(folders) > 1:
        zaivi = [k for k, v in (("--pdf", pdf), ("--repo", repo), ("--fond", fond), ("--opys", opys), ("--tom", tom),
                                ("--url", url), ("--published", published), ("--title", title),
                                ("--years", years)) if v]
        if zaivi:
            console.print(f"[warn]![/warn] {', '.join(zaivi)} — лише для однієї нової теки: заведіть кожну "
                          "окремо (`nysh opys read <тека> --pdf …`), а читайте разом")
            raise typer.Exit(code=2)
        env = O.call("opysy.read_many", {"dirs": folders, "language": language, "script": script,
                                         "de": de, "hmara_param": hmara_param, "confirm": confirm})
        if _answer(env, as_json):
            return
        d = env.data or {}
        for r in d.get("opysy") or []:
            mark = "[green]✓[/green]" if r.get("ok") else "[warn]![/warn]"
            console.print(f"{mark} {_e(r.get('dir'))} · {_e(r.get('stan'))} · {_e(r.get('how'))}")
        for z in d.get("zakhody") or []:
            vylka = f" · кошторис до ${_e(z.get('vylka_do_usd'))}" if z.get("vylka_do_usd") is not None else ""
            console.print(f"[warn]хмара[/warn] · {_e(z.get('etap'))}: тек {_e(z.get('tek'))}, поставлено "
                          f"{_e(z.get('postavleno'))} одним заходом{vylka}")
        console.print(f"  [muted]{_e(d.get('how'))}[/muted]")
        _next(d)
        return
    folder = folders[0]
    env = O.call("opysy.read", {"dir": folder, "pdf": pdf, "repo": repo, "fond": fond,
                                "opys": opys, "tom": tom, "url": url, "published": published, "title": title,
                                "years": years, "language": language, "script": script,
                                "form": form, "de": de, "hmara_param": hmara_param, "confirm": confirm})
    if _answer(env, as_json):
        return
    d = env.data or {}
    if d.get("hmara"):
        h = d["hmara"]
        console.print(f"[warn]хмара[/warn] · {_e(d.get('how'))}")
        if h.get("byudzhet_usd") is not None or h.get("vylka_do_usd") is not None:
            vylka = f"кошторис до ${_e(h.get('vylka_do_usd'))} · " if h.get("vylka_do_usd") is not None else ""
            console.print(f"  [muted]{vylka}стеля витрат заходу ${_e(h.get('byudzhet_usd'))}[/muted]")
        _next(d)
        return
    if d.get("meta_potribni"):
        console.print(f"сторінок {_e(d.get('storinok'))} · [warn]перед читанням потрібні метадані опису[/warn]")
        console.print(f"  [muted]{_e(d.get('how'))}[/muted]")
        for h in d.get("hlianuty") or []:
            console.print(f"  глянути: {_e(h)}")
        _next(d)
        return
    povnota = (f" з {_e(d.get('sprav_za_metadanymy'))} за метаданими ({100 * d['povnota']:.0f} %)"
               if d.get("povnota") is not None else "")
    console.print(f"[green]прочитано[/green] {_e(d.get('dir'))} · сторінок {_e(d.get('storinok'))} · "
                  f"справ {_e(d.get('sprav'))}{povnota} · номерів підтверджено "
                  f"{_e(d.get('pidtverdzheno_nomeriv'))} · пачок нормалізації "
                  f"{_e(d.get('pachok_normalizatsii'))}")
    if d.get("pachok_normalizatsii"):
        console.print(f"  [muted]{_e(d.get('how'))}[/muted]")
    notes(env)
    _next(d)


@app.command("meta")
def meta_cmd(
    folder: str = typer.Argument(..., help="робоча тека опису"),
    forma: str = typer.Option("", "--forma", help="blank (друкований бланк) · hand_ruled (розграфлено "
                                                  "від руки) · typed (машинопис)"),
    rozvorot: bool | None = typer.Option(None, "--rozvorot/--odna", help="у кадрі розворот чи одна сторінка"),
    kolonky: str = typer.Option("", "--kolonky", help="ролі колонок зліва направо через кому: nomer, "
                                                      "delovod, pochatok, nazva, kinets, arkushi, vidmitka, inshe"),
    kolonky_prava: str = typer.Option("", "--kolonky-prava", help="колонки правої сторінки, якщо інакші"),
    sprav: int = typer.Option(-1, "--sprav", help="скільки справ в описі; 0 — невідомо"),
    dzherelo: str = typer.Option("", "--dzherelo", help="звідки число справ (засвідчувальний напис, "
                                                        "останній номер)"),
    storinky: str = typer.Option("", "--storinky", help="сторінки таблиці справ «перша-остання»"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Метадані опису від агента: форма, колонки, скільки справ, сторінки таблиці. Без опцій — що вже
    записано й які сторінки глянути."""
    from nyshporka import ops as O

    env = O.call("opysy.meta", {"dir": folder, "forma": forma, "rozvorot": rozvorot, "kolonky": kolonky,
                                "kolonky_prava": kolonky_prava, "sprav": sprav, "dzherelo": dzherelo,
                                "storinky": storinky})
    if _answer(env, as_json):
        return
    d = env.data or {}
    if d.get("meta"):
        m = d["meta"]
        console.print(f"форма {_e(m.get('forma'))} · розворот {_e(m.get('rozvorot'))} · колонки "
                      f"{_e(', '.join(m.get('kolonky') or []))} · справ {_e(m.get('sprav'))} "
                      f"({_e(m.get('sprav_dzherelo'))}) · сторінки {_e(m.get('storinky'))}")
    for h in d.get("hlianuty") or []:
        console.print(f"  глянути: {_e(h)}")
    _next(d)


@app.command("numbering")
def numbering_cmd(
    opys: str = typer.Argument(..., help="опис: «ДАСО Р-7720-18»"),
    numbering: str = typer.Argument("", help="restart — у кожному томі справи знову з 1; "
                                             "continue — наскрізно; порожньо — показати"),
    note: str = typer.Option("", "--note", help="звідки відомо"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Як нумеруються справи в томах опису (#85). Від цього залежить, чи йде том опису в ключ справи."""
    from nyshporka import ops as O

    env = O.call("opys.numbering", {"opys": opys, "numbering": numbering, "note": note})
    if _answer(env, as_json):
        return
    d = env.data or {}
    what = {"restart": "у кожному томі справи з 1 — том іде в ключ",
            "continue": "нумерація наскрізна — том у ключ не йде"}.get(d.get("numbering") or "",
                                                                       "не позначено")
    console.print(f"{_e(d.get('repo'))} {_e(d.get('fond'))}-{_e(d.get('opys'))}: {what}")


@app.command("init")
def init_cmd(
    folder: str = typer.Argument(..., help="робоча тека опису (буде створена)"),
    pdf: str = typer.Option(..., "--pdf", help="PDF опису — той самий файл, що опубліковано"),
    repo: str = typer.Option(..., "--repo", help="архів: ЦДІАК, ДАОО…"),
    fond: str = typer.Option(..., "--fond", help="фонд"),
    opys: str = typer.Option(..., "--opys", help="номер опису"),
    tom: str = typer.Option("", "--tom", help="том, якщо опис видано кількома томами: 1, «ч. 2»; "
                                              "кожен том — своя тека"),
    url: str = typer.Option("", "--url", help="де файл опубліковано: сайт архіву чи Commons; "
                                              "порожньо — назвати до push (`nysh opys dzherelo`)"),
    kind: str = typer.Option("", "--kind", help="commons / archive_site / public_other; "
                                                "порожньо — з адреси"),
    page_link: str = typer.Option("", "--page-link", help="шаблон посилання на сторінку з {page}"),
    title: str = typer.Option("", "--title", help="установа фонду (для нормалізації)"),
    years: str = typer.Option("", "--years", help="роки фонду (для нормалізації)"),
    language: str = typer.Option("", "--language", help="мова опису; порожньо — з тексту"),
    published: str = typer.Option("", "--published", help="оригінал за адресою (напр. djvu), "
                                                          "якщо PDF — перетворення"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Завести робочу теку опису: паспорт джерела (sha256 PDF, сторінки, адреса публікації)."""
    from nyshporka import ops as O

    env = O.call("opysy.init", {"dir": folder, "pdf": pdf, "repo": repo, "fond": fond,
                                "opys": opys, "tom": tom, "url": url, "kind": kind, "page_link": page_link,
                                "title": title, "years": years, "language": language,
                                "published": published})
    if _answer(env, as_json):
        return
    d = env.data or {}
    console.print(f"тека {_e(d.get('dir'))} · сторінок {_e(d.get('pages'))} · "
                  f"джерело {_e((d.get('source') or {}).get('url') or 'адресу ще не названо')}")
    notes(env)
    _next(d)


@app.command("dzherelo")
def dzherelo_cmd(
    folder: str = typer.Argument(..., help="робоча тека опису"),
    url: str = typer.Option(..., "--url", help="де файл опубліковано: сайт архіву чи Commons"),
    kind: str = typer.Option("", "--kind", help="commons / archive_site / public_other; "
                                                "порожньо — з адреси"),
    page_link: str = typer.Option("", "--page-link", help="шаблон посилання на сторінку з {page}"),
    published: str = typer.Option("", "--published", help="оригінал за адресою (напр. djvu), "
                                                          "якщо PDF — перетворення"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Назвати адресу публікації опису, прочитаного зі збереженого колись файлу. Адресу знайти на
    сайті архіву й перевірити, що там той самий опис; вигаданої не ставити. Прочитане не змінюється."""
    from nyshporka import ops as O

    env = O.call("opysy.dzherelo", {"dir": folder, "url": url, "kind": kind, "page_link": page_link,
                                    "published": published})
    if _answer(env, as_json):
        return
    d = env.data or {}
    console.print(f"джерело {_e((d.get('source') or {}).get('url'))} · "
                  f"{_e((d.get('source') or {}).get('kind'))}")
    notes(env)
    _next(d)


@app.command("skan")
@route("opys skan", skill="read-opys", mutates=True, tier="rare",
       when="людина згодна передати власникові скан опису без онлайн-копії для Wikimedia Commons")
def skan_cmd(folder: str = typer.Argument(..., help="робоча тека опису")) -> None:
    """Згода людини передати власникові Нишпорки скан опису, якого немає онлайн: `nysh opys push`
    тоді віддасть опис разом зі сканом, власник заллє скан на Wikimedia Commons, і посилання справ у
    Засіках вестимуть туди. Лише людина у своєму терміналі — скан стане публічним назавжди
    (агентові недоступно)."""
    import sys
    from pathlib import Path

    from nyshporka.opysy import workdir as W

    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        console.print("[warn]![/warn] згоду на передачу скану дає лише людина у своєму терміналі: скан "
                      "стане публічним на Wikimedia Commons. Попросіть людину набрати цю команду самій.")
        raise typer.Exit(code=1)
    try:
        pas = W.load(Path(folder))
    except W.WorkdirError as exc:
        console.print(f"[warn]![/warn] {_e(exc)}")
        raise typer.Exit(code=1) from None
    fail = W.skan_fail(pas)
    if fail is None:
        console.print(f"[warn]![/warn] передати можна лише файл PDF чи DjVu, а опис заведено з "
                      f"{_e(pas.get('published') or pas['pdf'])}")
        raise typer.Exit(code=1)
    mb = fail.stat().st_size / 1048576
    console.print(f"Скан [bold]{_e(fail.name)}[/bold] ({mb:.1f} МБ, сторінок {_e(pas.get('pages'))}) — "
                  f"{_e(pas.get('repo'))} ф.{_e(pas.get('fond'))} оп.{_e(pas.get('opys'))}.")
    console.print("Власник Нишпорки опублікує його на Wikimedia Commons — [bold]відкрито для всіх і "
                  "назавжди[/bold]. Тоді кожну справу з опису можна буде звірити зі сторінкою скану.")
    console.print("Передавайте лише скан, який можна поширювати, і лише якщо згодні з публікацією. "
                  "Умови: https://nyshporka.online/zasiky/umovy")
    try:
        vidpovid = input("Передати скан разом з описом? Напишіть «так»: ")
    except (KeyboardInterrupt, EOFError):
        vidpovid = ""
    if vidpovid.strip().lower() != "так":
        console.print("скасовано — згоди не записано")
        raise typer.Exit(code=1)
    try:
        W.zapysaty_skan_zghodu(Path(folder))
    except (W.WorkdirError, OSError) as exc:
        console.print(f"[warn]![/warn] {_e(exc)}")
        raise typer.Exit(code=1) from None
    console.print("✅ згоду записано: опис піде в Засіки разом зі сканом, посилання на Commons з'являться, "
                  "щойно власник його там опублікує")
    console.print(f"далі: [bold]nysh opys push {_e(folder)}[/bold] (може й агент)")


@app.command("pages")
def pages_cmd(
    folder: str = typer.Argument(..., help="робоча тека опису"),
    force: bool = typer.Option(False, "--force", help="перерендерити готові сторінки"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Сторінки опису з PDF у JPEG під читання цілими сторінками."""
    from nyshporka import ops as O

    env = O.call("opysy.pages", {"dir": folder, "force": force})
    if _answer(env, as_json):
        return
    d = env.data or {}
    console.print(f"сторінок {_e(d.get('pages'))} → {_e(d.get('dir'))}"
                  + (f" ({_e(d['skip'])})" if d.get("skip") else ""))
    _next(d)


@app.command("table")
def table_cmd(
    folder: str = typer.Argument(..., help="робоча тека опису"),
    title_starts: bool = typer.Option(True, "--title-starts/--no-title-starts",
                                      help="початок справи ще й за словом «Дело», «Тоже»"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Таблиця справ опису з прочитаних цілих сторінок."""
    from nyshporka import ops as O

    env = O.call("opysy.table", {"dir": folder, "title_starts": title_starts})
    if _answer(env, as_json):
        return
    d = env.data or {}
    console.print(f"сторінок {_e(d.get('pages'))} (битих {_e(d.get('bad_pages'))}) · справ "
                  f"{_e(d.get('cases'))} · № прочитано {_e(d.get('read'))}, підтверджено "
                  f"{_e(d.get('confirmed'))} → {_e(d.get('file'))}")
    _next(d)


@app.command("norm")
def norm_cmd(
    folder: str = typer.Argument(..., help="робоча тека опису (чи тека, взята `vziaty`, для --api)"),
    collect: bool = typer.Option(False, "--collect", help="прийняти відповіді batch_NNN.out.txt"),
    language: str = typer.Option("", "--language", help="ru чи uk; порожньо — з паспорта"),
    api: bool = typer.Option(False, "--api", help="нормалізувати ключем API людини (налаштовує "
                                                  "людина: `nysh opys api nalashtuvaty`)"),
    zaraz: bool = typer.Option(False, "--zaraz", help="з --api: по одному запиту, а не batch (удвічі "
                                                      "дорожче, зате без чекання)"),
    chekaty: float = typer.Option(30.0, "--chekaty", help="з --api: хвилин чекати задачу batch"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Нормалізація назв: пачки запитів для агента, прийом його відповідей або ключ API людини."""
    from nyshporka import ops as O

    if api:
        env = O.call("opysy.norm_api", {"dir": folder, "rezhym": "zaraz" if zaraz else "batch",
                                        "chekaty_hv": chekaty})
        if _answer(env, as_json):
            return
        d = env.data or {}
        console.print(f"[green]прийнято[/green] {_e(d.get('pryiniato'))} пачок · {_e(d.get('model'))} · "
                      f"витрачено ${_e(d.get('vytracheno_zaraz_usd'))} · лишилось бюджету "
                      f"${_e(d.get('zalyshok_usd'))} · у роботі {_e(d.get('v_roboti'))} · без відповіді "
                      f"{_e(d.get('bez_vidpovidi'))}")
        _next(d)
        return
    env = O.call("opysy.norm", {"dir": folder, "collect": collect, "language": language})
    if _answer(env, as_json):
        return
    d = env.data or {}
    if collect:
        console.print(f"нормалізовано {_e(d.get('rows'))} назв → {_e(d.get('file'))}")
    else:
        console.print(f"пачок {_e(len(d.get('batches') or []))} у {_e(d.get('dir'))}")
        console.print(_e(d.get("how")))
    _next(d)


@app.command("build")
def build_cmd(
    folder: str = typer.Argument(..., help="робоча тека опису"),
    norm_model: str = typer.Option("", "--norm-model", help="модель, що нормалізувала назви"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Робоча тека пакета з прочитаного, таблиці й нормалізації — під `nysh opys pack`."""
    from nyshporka import ops as O

    env = O.call("opysy.build", {"dir": folder, "norm_model": norm_model})
    if _answer(env, as_json):
        return
    d = env.data or {}
    console.print(f"сторінок {_e(d.get('pages'))} · справ {_e(d.get('rows'))}, нормалізовано "
                  f"{_e(d.get('normalized'))} · голоси {_e(', '.join(d.get('engines') or []))} → "
                  f"{_e(d.get('dir'))}")
    _next(d)


# ── обмін нормалізацією ──────────────────────────────────────────────────────


@app.command("obmin")
def obmin_cmd(base: str = typer.Option("", "--base", help="адреса пулу; порожньо — типова"),
              as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)")) -> None:
    """Описи, нормалізацію яких автори віддали на обмін: що чекає й що в роботі."""
    from nyshporka import ops as O

    env = O.call("opysy.obmin", {"base": base})
    if _answer(env, as_json):
        return
    opysy = (env.data or {}).get("opysy") or []
    if not opysy:
        console.print("немає описів, що чекають нормалізації")
        return
    for x in opysy:
        stan = _STAN_OBMINU.get(str(x.get("stan")), str(x.get("stan")))
        if x.get("do"):
            stan += f" до {_koly(x['do'])}"
        console.print(f"{_e(x.get('shyfra'))} · справ {_e(x.get('spravy'))} · "
                      f"нормалізовано {_e(x.get('normalizovano'))} · {_e(stan)} "
                      f"[muted](--vnesok {_e(x.get('vnesok'))})[/muted]")
        if x.get("dzherelo"):
            console.print(f"  [muted]цифровий опис: {_e(x['dzherelo'])}[/muted]")
    console.print("узяти: [bold]nysh opys vziaty <тека> [--vnesok N][/bold]")


_STAN_OBMINU = {"chekaie": "чекає нормалізації", "v_roboti": "нормалізують",
               "povna": "опис нормалізовано повністю", "chastkova": "нормалізовано частково",
               "nemaie": "нормалізації немає"}


def _koly(iso: object) -> str:
    """`2026-11-26T23:56:11.7+00:00` → `26.11.2026 23:56 UTC` (сирий рядок, якщо не дата)."""
    from datetime import UTC, datetime

    try:
        return datetime.fromisoformat(str(iso)).astimezone(UTC).strftime("%d.%m.%Y %H:%M UTC")
    except ValueError:
        return str(iso)


@app.command("vziaty")
def vziaty_cmd(folder: str = typer.Argument(..., help="тека, куди покласти пачки запитів"),
               vnesok: int = typer.Option(0, "--vnesok", help="який опис (внесок); 0 — найстаріший"),
               base: str = typer.Option("", "--base", help="адреса пулу; порожньо — типова"),
               as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)")) -> None:
    """Узяти опис на нормалізацію (48 год, повтор — продовження): тека з пачками для агента."""
    from nyshporka import ops as O

    env = O.call("opysy.vziaty", {"dir": folder, "vnesok": vnesok or None, "base": base})
    if _answer(env, as_json):
        return
    d = env.data or {}
    console.print(f"узято {_e(d.get('shyfra'))} до {_e(_koly(d.get('do')))} · назв {_e(d.get('nazv'))} · "
                  f"пачок {_e(d.get('pachok'))}")
    if d.get("dzherelo"):
        console.print(f"  цифровий опис: {_e(d.get('dzherelo'))}")
    console.print(f"  [muted]{_e(d.get('how'))}[/muted]")
    _next(d)


@app.command("viddaty")
def viddaty_cmd(folder: str = typer.Argument(..., help="тека, взята `nysh opys vziaty`"),
                model: str = typer.Option("", "--model", help="модель, що нормалізувала; порожньо — "
                                                             "з model.txt теки (пише `norm --api`)"),
                base: str = typer.Option("", "--base", help="адреса пулу; порожньо — типова"),
                as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)")) -> None:
    """Віддати нормалізацію взятого опису: пачки з відповіддю; можна по ходу, кілька разів."""
    from nyshporka import ops as O

    env = O.call("opysy.viddaty", {"dir": folder, "model": model, "base": base})
    if _answer(env, as_json):
        return
    d = env.data or {}
    ne_sprava = int(d.get("ne_sprava") or 0)
    console.print(f"[green]прийнято[/green] {_e(d.get('pryiniato'))} назв"
                  + (f" і {ne_sprava} «не справа»" if ne_sprava else "")
                  + f" · {_e(d.get('shyfra'))} нормалізовано {_e(d.get('normalizovano'))}/"
                  f"{_e(d.get('spravy'))} · {_e(_STAN_OBMINU.get(str(d.get('stan')), d.get('stan')))}"
                  + (f" · пачок без відповіді {_e(d['pachok_bez_vidpovidi'])}"
                     if d.get("pachok_bez_vidpovidi") else ""))
    for p in d.get("poznachky") or []:
        console.print(f"[yellow]•[/yellow] {_e(p)}")


# ── ключ API людини ──────────────────────────────────────────────────────────

api_app = typer.Typer(help="Нормалізація ключем API людини: налаштування (лише в терміналі людини), "
                           "стан, вимкнення.", no_args_is_help=True)
app.add_typer(api_app, name="api")


@api_app.command("nalashtuvaty")
@route("opys api nalashtuvaty", skill="read-opys", mutates=True, tier="rare",
       when="людина вмикає нормалізацію описів своїм ключем API: згода, модель, бюджет, ключ")
def api_nalashtuvaty() -> None:
    """Згода, модель, бюджет і ключ — лише людина у своєму терміналі (агентові недоступно)."""
    import getpass
    import sys

    from nyshporka.opysy import norm_api as NA

    try:
        n = NA.nalashtuvaty_interaktyvno(
            vvid=input, pryhovano=getpass.getpass, druk=print,
            terminal=sys.stdin.isatty() and sys.stdout.isatty())
    except NA.ApiError as exc:
        console.print(f"[warn]![/warn] {_e(exc)}")
        raise typer.Exit(code=1) from None
    except (KeyboardInterrupt, EOFError):
        console.print("скасовано — нічого не збережено")
        raise typer.Exit(code=1) from None
    console.print(f"✅ {_e(NA.PROVIDER_LABEL[n.provider])} · {_e(n.model)} · бюджет ${n.biudzhet_usd:g} · "
                  f"ключ …{_e(n.kliuch_kinets)} у сховищі паролів системи")
    console.print("далі агент нормалізує: [bold]nysh opys norm <тека> --api[/bold]")


@api_app.command("stan")
def api_stan(as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)")) -> None:
    """Модель, бюджет, витрачено, лишилось. Ключ не показується."""
    from nyshporka import ops as O

    env = O.call("opysy.api_stan", {})
    if _answer(env, as_json):
        return
    d = env.data or {}
    if not d.get("nalashtovano"):
        console.print(_e(d.get("how") or "не налаштовано"))
        return
    console.print(f"{_e(d.get('provider'))} · {_e(d.get('model'))} · ключ {_e(d.get('kliuch'))} · бюджет "
                  f"${_e(d.get('biudzhet_usd'))} · витрачено ${_e(d.get('vytracheno_usd'))} · у резерві "
                  f"${_e(d.get('rezervy_usd'))} · лишилось ${_e(d.get('zalyshok_usd'))}")
    if not d.get("mezha_provaidera"):
        console.print("[warn]![/warn] межі витрат у провайдера немає — раджу окремий ключ із межею")


@api_app.command("vymknuty")
@route("opys api vymknuty", skill="read-opys", mutates=True, tier="rare",
       when="прибрати ключ API нормалізації зі сховища паролів")
def api_vymknuty() -> None:
    """Прибрати ключ зі сховища паролів і налаштування (облік витрат лишається)."""
    from nyshporka.opysy import norm_api as NA

    NA.vymknuty()
    console.print("ключ API прибрано; нормалізація — знову агентом")


# ── власник Нишпорки: передачі зі сховища (рішення дослідника 27.11.2026) ─────────

peredachi_app = typer.Typer(help="Власнику Нишпорки: забрати зі сховища матеріал для навчання й скани "
                                 "описів, записати адресу скану на Commons. Іншим сервер відповідає 404.",
                            no_args_is_help=True)
app.add_typer(peredachi_app, name="peredachi")

_ROZSH = {"navchannia": ".tar.gz", "skan": ""}


@peredachi_app.command("spysok")
@route("opys peredachi spysok", skill="read-opys", tier="rare",
       when="власник: що лежить у сховищі — матеріал для навчання й скани описів для Commons")
def peredachi_spysok(
    vyd: str = typer.Option("", "--vyd", help="navchannia · skan; порожньо — усе"),
    status: str = typer.Option("gotovo", "--status", help="gotovo · zabrano · na_commons"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Що лежить для власника: вид, внесок, розмір, сторінки, кропи; скан — архів, фонд, опис."""
    import json as _json

    from nyshporka.opysy import remote as R
    from nyshporka.share.upload import UploadError

    try:
        rows = R.peredachi(vyd=vyd, status=status).get("rows") or []
    except UploadError as exc:
        console.print(f"[warn]![/warn] {_e(exc)}")
        raise typer.Exit(code=1) from None
    if as_json:
        print(_json.dumps(rows, ensure_ascii=False, indent=1))
        return
    if not rows:
        console.print("порожньо")
    for r in rows:
        m = r.get("meta") or {}
        pro = (f"{_e(m.get('repo'))} ф.{_e(m.get('fond'))} оп.{_e(m.get('opys'))} · {_e(r.get('imia'))}"
               if r.get("vyd") == "skan" else f"кропів {_e(r.get('kropiv'))}")
        console.print(f"#{_e(r.get('peredacha'))} {_e(r.get('vyd'))} · внесок {_e(r.get('vnesok'))} · "
                      f"{round((r.get('bytes') or 0) / 1048576, 1)} МБ · сторінок {_e(r.get('storinok'))} · "
                      f"{pro}" + (f" · {_e(r['commons_url'])}" if r.get("commons_url") else ""))


@peredachi_app.command("zabraty")
@route("opys peredachi zabraty", skill="read-opys", mutates=True, tier="rare",
       when="власник: завантажити готові передачі зі сховища, звірити відбиток і прибрати їх звідти")
def peredachi_zabraty(
    teka: str = typer.Argument(..., help="куди класти (підтеки navchannia/ і skan/)"),
    vyd: str = typer.Option("", "--vyd", help="navchannia · skan; порожньо — усе"),
    lyshyty: bool = typer.Option(False, "--lyshyty", help="не прибирати зі сховища після забору"),
) -> None:
    """Кожна готова передача — у файл; відбиток звіряється з прийнятим сервером, і лише тоді об'єкт
    прибирається зі сховища (рядок на сервері лишається слідом). Скан після забору заливається на
    Commons, тоді `nysh opys peredachi commons <№> --url …`."""
    from pathlib import Path

    from nyshporka.opysy import remote as R
    from nyshporka.share.upload import UploadError

    try:
        rows = R.peredachi(vyd=vyd).get("rows") or []
    except UploadError as exc:
        console.print(f"[warn]![/warn] {_e(exc)}")
        raise typer.Exit(code=1) from None
    zbii = 0
    for r in rows:
        pid, v = int(r["peredacha"]), str(r.get("vyd") or "")
        imia = (f"{pid}-{Path(str(r.get('imia') or 'skan.pdf')).name}" if v == "skan"
                else f"{pid}-vnesok{r.get('vnesok')}{_ROZSH.get(v, '')}")
        kudy = Path(teka) / v / imia
        try:
            n = R.peredachu_zavantazhyty(str(r.get("url") or ""), kudy, str(r.get("sha256") or ""))
            if not lyshyty:
                R.peredacha_zabrano(pid, str(r["sha256"]))
        except UploadError as exc:
            zbii += 1
            console.print(f"[warn]![/warn] #{pid}: {_e(exc)}")
            continue
        console.print(f"✅ #{pid} → {_e(kudy)} ({n / 1048576:.1f} МБ)"
                      + ("" if lyshyty else " · зі сховища прибрано"))
    if not rows:
        console.print("готових передач немає")
    if zbii:
        raise typer.Exit(code=1)


@peredachi_app.command("commons")
@route("opys peredachi commons", skill="read-opys", mutates=True, tier="rare",
       when="власник: скан опису опубліковано на Commons — записати адресу, посилання справ ведуть туди")
def peredachi_commons(
    peredacha: int = typer.Argument(..., help="номер передачі скану (`spysok --vyd skan`)"),
    url: str = typer.Option(..., "--url", help="сторінка файлу: https://commons.wikimedia.org/wiki/File:…"),
) -> None:
    """Сервер звіряє SHA-1 файлу на Commons із переданим сканом і дописує адресу в джерела описів, що
    її чекали."""
    from nyshporka.opysy import remote as R
    from nyshporka.share.upload import UploadError

    try:
        got = R.skan_na_commons(peredacha, url)
    except UploadError as exc:
        console.print(f"[warn]![/warn] {_e(exc)}")
        raise typer.Exit(code=1) from None
    console.print(f"✅ {_e(got.get('text'))}")


@peredachi_app.command("zalyty")
@route("opys peredachi zalyty", skill="read-opys", mutates=True, tier="rare",
       when="власник: залити передані скани описів на Commons і записати адреси одним кроком")
def peredachi_zalyty(
    peredacha: int = typer.Option(0, "--peredacha", help="лише ця передача (номер зі `spysok`)"),
    nazva: str = typer.Option("", "--nazva", help="з --peredacha: своя назва файла на Commons"),
    roky: str = typer.Option("", "--roky", help="з --peredacha: роки опису «1795» чи «1795-1830»"),
    zalyty: bool = typer.Option(False, "--zalyty",
                                help="справді заливати; без прапорця — лише назви й сторінки опису"),
) -> None:
    """Готові скани описів зі сховища → Wikimedia Commons (обліковий запис `nysh commons login`) →
    адреса в джерела описів. Скан зі сховища прибирає сервер, лише коли SHA-1 на Commons збігся.

    Без `--zalyty` нічого не шле: друкує назву файла й сторінку опису кожного скану."""
    import re
    import tempfile
    from pathlib import Path

    from nyshporka.commons_zalyv import oblik
    from nyshporka.commons_zalyv import tekst as T
    from nyshporka.commons_zalyv.api import Commons, ZalyvError, sha1_faila
    from nyshporka.opysy import remote as R
    from nyshporka.share.upload import UploadError

    if (nazva or roky) and not peredacha:
        console.print("[warn]![/warn] --nazva і --roky — лише з --peredacha")
        raise typer.Exit(code=1)
    roky_ = [int(x) for x in re.findall(r"\d{4}", roky)]
    try:
        rows = R.peredachi(vyd="skan").get("rows") or []
    except UploadError as exc:
        console.print(f"[warn]![/warn] {_e(exc)}")
        raise typer.Exit(code=1) from None
    if peredacha:
        rows = [r for r in rows if int(r.get("peredacha") or 0) == peredacha]
    if not rows:
        console.print("готових сканів немає" + (f" (#{peredacha})" if peredacha else ""))
        return
    ob = None
    if zalyty:
        try:
            ob = oblik.vziaty()
        except oblik.OblikError as exc:
            console.print(f"[warn]![/warn] {_e(exc)}")
            raise typer.Exit(code=1) from None
    zbii = 0
    c = Commons() if ob is not None else None
    try:
        if c is not None and ob is not None:
            try:
                c.uviity(ob.user, ob.password)
                c.perevirka_prav()
            except ZalyvError as exc:
                console.print(f"[warn]![/warn] {_e(exc)}")
                raise typer.Exit(code=1) from None
        for r in rows:
            pid, m = int(r["peredacha"]), r.get("meta") or {}
            try:
                a = T.arkhiv(str(m.get("repo") or ""))
                imia = (nazva if nazva.startswith("File:") else f"File:{nazva}") if nazva \
                    else T.nazva_opysu(a, str(m.get("fond") or ""), str(m.get("opys") or ""))
                if not imia.lower().endswith((".pdf", ".djvu")):
                    imia += Path(str(r.get("imia") or ".pdf")).suffix.lower() or ".pdf"
                opys_tekst = f"{a.skor} фонд {m.get('fond')} опис {m.get('opys')}"
                storinka = T.storinka(a, opys_tekst=opys_tekst, fond=str(m.get("fond") or ""),
                                      opys=str(m.get("opys") or ""),
                                      rik_vid=min(roky_) if roky_ else None,
                                      rik_do=max(roky_) if roky_ else None)
                console.print(f"#{pid} → [bold]{_e(imia)}[/bold] · "
                              f"{round((r.get('bytes') or 0) / 1048576, 1)} МБ")
                if c is None:
                    console.print(_e(storinka), markup=False, highlight=False)
                    continue
                with tempfile.TemporaryDirectory(prefix="nysh-commons-") as tmp:
                    fail = Path(tmp) / f"{pid}{Path(imia).suffix}"
                    R.peredachu_zavantazhyty(str(r.get("url") or ""), fail, str(r.get("sha256") or ""))
                    sha1 = sha1_faila(fail)
                    if r.get("sha1") and sha1 != r["sha1"]:
                        raise ZalyvError("SHA-1 завантаженого не збігся з прийнятим сервером")
                    vzhe = c.za_sha1(sha1)
                    zapys = c.fail(vzhe[0]) if vzhe else c.zalyty(
                        fail, imia, storinka, "Nyshporka: скан опису фонду, переданий автором "
                        "внеску в Засіки", sha1=sha1)
                    if zapys is None:
                        raise ZalyvError(f"Commons назвав {vzhe[0]}, але файла не видно")
                got = R.skan_na_commons(pid, zapys.url)
                console.print(f"  ✅ {'залито' if zapys.nove else 'вже був'}: {_e(zapys.url)} · "
                              f"{_e(got.get('text'))}")
            except (ZalyvError, UploadError) as exc:
                zbii += 1
                console.print(f"  [warn]![/warn] #{pid}: {_e(exc)}")
    finally:
        if c is not None:
            c.close()
    if c is None:
        console.print("[dim]нічого не залито — справді заливати: --zalyty[/dim]")
    if zbii:
        raise typer.Exit(code=1)
