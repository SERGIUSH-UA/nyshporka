r"""`nysh text` — текстовий стор: стан, збірка, регекс по прочитаному.

🔴 Замість `rg` по теці прогонів. Та тека лежить у `.gitignore` (ripgrep мовчки
віддає нуль) і тримає понад мільйон дрібних файлів (обхід — хвилини). Стор
відповідає на те саме питання з одного файлу.
"""
from __future__ import annotations

import contextlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import typer

from nyshporka import brand
from nyshporka.cli_emit import answer as _answer
from nyshporka.cli_emit import notes as _notes
from nyshporka.cli_emit import waiting as _waiting

app = typer.Typer(help="Прочитаний текст в одному сховищі: стан, збірка, пошук регексом.",
                  no_args_is_help=True)
console = brand.console()


def _mb(n: int) -> str:
    return f"{n / 1e6:.0f} МБ" if n < 2e9 else f"{n / 1e9:.1f} ГБ"


def _scope(case: list[str]) -> str | list[str]:
    """Повторений `--case` → перелік; один чи жодного — рядок, як досі."""
    got = [c for c in case if c.strip()]
    return got if len(got) > 1 else (got[0] if got else "")


@app.command("state")
def state_cmd(
    verify: bool = typer.Option(False, "--verify",
                                help="звірити блоби кандидатів із чинним кодом "
                                     "(приймач після обірваної перебудови)"),
    sample: int = typer.Option(3, "--sample", help="сторінок на прогін для --verify; 0 — усі"),
    case: list[str] = typer.Option([], "--case",
                                   help="звіряти лише цю справу або прогін; можна кілька разів або серію («RGIA 592-25»)"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Скільки прогонів у сторі, скільки застаріло, скільки важить.

    З `--verify` — ще й доказ однорідності: код виходу 1, якщо кандидати хоч
    однієї звіреної сторінки розійшлись із чинним кодом.
    """
    from nyshporka import ops as O

    env = O.call("text.state", {"verify": verify, "sample": sample, "case": _scope(case)})
    v = (env.data or {}).get("verify") if env.ok else None
    bad = bool(v and v["differ"])
    if _answer(env, as_json):
        if bad:
            raise typer.Exit(code=1)
        return
    d = env.data
    console.print(f"стор: {d['file']}")
    mixed = (f" · [warn]іншим правилом склейки {d['rules_other']}[/warn]"
             if d.get("rules_other") else "")
    console.print(f"прогонів у сторі [bold]{d['indexed']}[/bold] із {d['runs']} · "
                  f"застаріло [bold]{d['stale']}[/bold]{mixed} · сторінок {d['pages']} "
                  f"(з геометрією {d['geo']}) · рядків {d['lines']} · {_mb(d['bytes'])}")
    if v is not None:
        per = "усі" if not v["sample"] else f"до {v['sample']} на прогін"
        n_bad = sum(len(x["pages"]) for x in v["differ"])
        console.print(f"звірено блобів: прогонів {v['runs_checked']} · сторінок "
                      f"{v['pages_checked']} ({per}) · розбіжностей [bold]{n_bad}[/bold]")
        for x in v["differ"][:20]:
            pages = ", ".join(f"{p['page']} ({'/'.join(p['what'])})" for p in x["pages"])
            console.print(f"  [warn]{x['run']}[/warn]: {pages}")
    _notes(env)
    if bad:
        raise typer.Exit(code=1)


@app.command("index")
def index_cmd(
    case: list[str] = typer.Option([], "--case",
                                   help="лише ця справа або прогін; можна кілька разів або серію («RGIA 592-25»)"),
    rebuild: bool = typer.Option(False, "--rebuild", help="перебудувати й свіже"),
    accept_rules: bool = typer.Option(False, "--accept-rules",
                                      help="прийняти чинний відбиток правил без перебудови"),
    fast: bool = typer.Option(False, "--fast",
                              help="зібрати або догнати швидкий індекс Tantivy (nyshporka[fast])"),
    prune: bool = typer.Option(False, "--prune",
                               help="прибрати рядки зниклих прогонів, навіть коли їх більшість"),
    vacuum: bool = typer.Option(False, "--vacuum",
                                help="стиснути файл стору після збірки (довго, місце зі стор)"),
    no_refresh: bool = typer.Option(False, "--no-refresh",
                                    help="з --case: не освіжати частини (новіше читання плівки "
                                         "під старшою справою лишиться схованим)"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Догнати стор по прогонах. Перша збірка корпусу — десятки хвилин, далі
    лише те, що перечитали. З --case новіше читання плівки, сховане під старшою
    частиною чи склейкою, одразу лягає під ключ справи (nysh cases refresh)."""
    from nyshporka import ops as O

    env = O.call("text.index", {"case": _scope(case), "rebuild": rebuild,
                                "accept_rules": accept_rules, "fast": fast,
                                "prune": prune, "vacuum": vacuum, "refresh": not no_refresh})
    if _answer(env, as_json):
        return
    d = env.data
    console.print(f"пройдено прогонів {d['asked']}, у сторі свіжих {d['indexed']} із "
                  f"{d['runs']} · сторінок {d['pages']} · {_mb(d['bytes'])}")
    if d.get("pruned_runs"):
        console.print(f"🧹 прибрано зниклих прогонів: {d['pruned_runs']}")
    if d.get("vacuum"):
        v = d["vacuum"]
        console.print(f"🗜 файл стору: {_mb(v['before'])} → {_mb(v['after'])}")
    rf = d.get("refresh") or {}
    if rf.get("done"):
        console.print(f"🔄 новіше читання плівки — під ключ справи: {', '.join(rf['done'])}")
    fx = d.get("fast")
    if fx and not fx.get("busy") and not fx.get("error"):
        extra = f" (з них {fx['catchup']} — доганяння пропущених)" if fx.get("catchup") else ""
        console.print(f"⚡ швидкий індекс: додано прогонів {fx['added']}{extra}, прибрано "
                      f"{fx['removed']}, рядків {fx['lines']}")
    _notes(env)


@app.command("grep")
def grep_cmd(
    pattern: str = typer.Argument(..., help="регекс Python, кирилиця як у тексті"),
    case: list[str] = typer.Option([], "--case",
                                   help="лише ця справа або прогін; можна кілька разів або серію («RGIA 592-25»)"),
    context: int = typer.Option(1, "--context", help="рядків сусідства"),
    limit: int = typer.Option(100, "--limit", help="скільки показати (понад 2000 — лише з --do)"),
    offset: int = typer.Option(0, "--offset", help="пропустити стільки збігів — наступна сторінка видачі"),
    cursor: str = typer.Option("", "--cursor",
                               help="продовжити з курсора попередньої видачі — без переобходу початку"),
    count_all: bool = typer.Option(False, "--count-all",
                                   help="дорахувати всі збіги (точне число; повний обхід, повільніше)"),
    do: str = typer.Option("", "--do",
                           help="файл JSONL: шапка, збіги рядками по ходу обходу (кожна "
                                "складена пачка — одразу на диск), підсумок останнім — "
                                "знайдене переживає обрив. Файл переписується: для "
                                "продовження (--cursor) — новий файл"),
    case_sensitive: bool = typer.Option(False, "--case-sensitive",
                                        help="розрізняти великі й малі літери"),
    where: str = typer.Option("decode", "--where",
                              help="decode | canon | opys | notes | pages (сховище сторінок і нотатник справи) | all, або через кому"),
    extra: list[str] = typer.Option([], "--dir",
                                    help="ще тека або файл — окремим шаром «dir»"),
    fold: bool = typer.Option(False, "--fold",
                              help="регекс по НОРМАЛІЗОВАНОМУ рядку (ѳ=ф, ъ/ь відкинуто, і=и; "
                                   "норма індексу), вивід — сирий рядок; без регістру, нечіткіше"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Регекс по прочитаному, канону, описах і нотатках — один запит замість
    грепу по чотирьох схованках.

    Декод іде через стор (літерали регексу звужують корпус через індекс); канон,
    описи й нотатки — файлами, їх сотні. Нуль друкується зі знаменником.

    За замовчуванням регекс іде по СИРОМУ тексту: «Тимофей Петров» не знайде
    «Тимоѳей Петровъ». `--fold` ганяє той самий регекс по нормалізованому рядку
    (літерали й класи нормалізуються, метасимволи лишаються), а показує сирий.

    Видача впорядкована й гортається: обхід спиняється, щойно набрано
    `--limit`, і каже, як узяти далі (`--offset N` або `--cursor C`). Ctrl+C
    посеред довгого обходу віддає знайдене до обриву. `--do` пише кожен збіг у
    файл одразу: без підсумкового рядка файл неповний.
    """
    from nyshporka import ops as O

    payload = {"pattern": pattern, "case": _scope(case), "context": context,
               "limit": limit, "offset": offset, "cursor": cursor, "count_all": count_all,
               "ignore_case": not case_sensitive,
               "where": where, "extra": ";".join(extra), "fold": fold}
    with _soft_signals(), _waiting():
        env = _grep_to_file(payload, do) if do else O.call("text.grep", payload)
    if _answer(env, as_json):
        return
    if do:
        d = env.data or {}
        console.print(f"у файлі {d.get('do')}: збігів {d.get('streamed')}")
        _grep_tail(d)
        _notes(env)
        return
    layered = env.data.get("layers")
    if env.data.get("coverage", {}).get("scope") == "layers":
        layered = {"hits": env.data.get("hits") or [], "total": env.data.get("total"),
                   "coverage": env.data["coverage"]["layers"]}
        env.data["hits"] = []
    if layered:
        for h in layered["hits"]:
            console.print(f"[bold]{h['layer']}[/bold] · {h['file']}:{h['line_no']}")
            for b in h.get("before") or []:
                console.print(f"      [muted]↑ {b}[/muted]")
            console.print(f"    [warn]»[/warn] {h['line']}")
            for a in h.get("after") or []:
                console.print(f"      [muted]↓ {a}[/muted]")
        cov = layered["coverage"]
        console.print("[muted]шари: " + " · ".join(
            f"{k}: {v['hits']} хітів у {v['files']} файлах" for k, v in cov.items()) + "[/muted]")
    hits = env.data.get("hits") or []
    for h in hits:
        head = f"{h.get('name')} · {h.get('page')} · рядок {h.get('line_no')}"
        if h.get("shifra"):
            head = f"{h['shifra']} · {head}"
        console.print(f"[bold]{head}[/bold]")
        for b in h.get("before") or []:
            console.print(f"      [muted]↑ {b}[/muted]")
        console.print(f"    [warn]»[/warn] {h.get('line')}")
        for a in h.get("after") or []:
            console.print(f"      [muted]↓ {a}[/muted]")
    cov = env.data.get("coverage") or {}
    _notes(env)
    if cov.get("scope") != "layers":
        _grep_tail(env.data)
    _reach_line(cov)


def _grep_tail(d: dict[str, Any]) -> None:
    """Рядок «декод: …» і, коли видача неповна, — як узяти далі.

    ⚠ Рядок починається з «декод:» — його розбирають зовнішні скрипти,
    формат голови не міняти.
    """
    from rich.markup import escape

    cov = d.get("coverage") or {}
    # Із літералом FTS звужує до сторінок-кандидатів, і регекс іде лише по
    # них; без нього регекс проходить усі сторінки області.
    how = ("сторінок-кандидатів за літералом (решта відсіяна індексом)"
           if cov.get("literals") else "сторінок прочесано регексом")
    n = int(d.get("returned") or len(d.get("hits") or []))
    off = int(d.get("offset") or 0)
    total = d.get("total")
    of = str(total) if total is not None else f"щонайменше {d.get('total_at_least')}"
    shown = f"{off + 1}–{off + n}" if (off or d.get("more")) and n else str(n)
    console.print(f"[muted]декод: показано {shown} із {of} · "
                  f"прогонів {cov.get('runs')} · {how} "
                  f"{cov.get('pages_scanned')} із {cov.get('pages')}[/muted]")
    if not d.get("more"):
        return
    nxt = f"--offset {d.get('next_offset')}"
    fast = f"--cursor {d.get('next_cursor')}"
    if d.get("interrupted"):
        at = cov.get("stopped_at") or {}
        where = " · ".join(str(x) for x in (at.get("name"), at.get("page")) if x) or "початку"
        console.print(f"[warn]перервано на {escape(where)} — продовжити: {nxt} "
                      f"(або {fast} — без переобходу початку)[/warn]")
        return
    console.print(f"[muted]є ще: {nxt}  (або {fast} — без переобходу початку)[/muted]")


@contextlib.contextmanager
def _soft_signals() -> Iterator[None]:
    """SIGTERM і SIGBREAK (Ctrl+Break на Windows) — як Ctrl+C: пошук віддає знайдене.

    Лише в головному потоці процесу CLI: у потоках демона `signal.signal` не діє.
    """
    import signal
    import threading

    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def soft(_sig: int, _frame: Any) -> None:
        raise KeyboardInterrupt

    old: dict[int, Any] = {}
    for name in ("SIGTERM", "SIGBREAK"):
        sig = getattr(signal, name, None)
        if sig is None:
            continue
        with contextlib.suppress(ValueError, OSError):
            old[sig] = signal.signal(sig, soft)
    try:
        yield
    finally:
        for sig, h in old.items():
            with contextlib.suppress(ValueError, OSError):
                signal.signal(sig, h)


def _grep_to_file(payload: dict[str, Any], do: str) -> Any:
    """`text.grep` з потоковим записом у JSONL — формат `share vyklyk-rezultat --do`.

    Перший рядок — `{"header": …}` (запит), далі по рядку на збіг, останній —
    `{"summary": …}` (знаменник, `more`, `next_offset`, `next_cursor`). На
    відміну від `vyklyk-rezultat` файл пишеться наживо, без `.part`: збіги
    скидаються на диск, щойно складено їхню пачку (у процесі — до 2000 сторінок,
    воркером — 20 тис.), тож після kill чи браку пам'яті знайдене до того
    лишається, а відсутність підсумку сама каже, що файл неповний.
    """
    import json
    from datetime import datetime

    from nyshporka import ops as O
    from nyshporka import ops_text as OT
    from nyshporka.core.envelope import fail

    path = Path(do).expanduser()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        f = path.open("w", encoding="utf-8", newline="\n")
    except OSError as exc:
        return fail(f"--do: файл не відкривається: {exc}")
    with f:
        head = {k: payload[k] for k in ("pattern", "case", "fold", "offset", "cursor",
                                        "limit", "count_all", "ignore_case")}
        f.write(json.dumps({"header": {"op": "text.grep", **head,
                                       "started": datetime.now().isoformat(timespec="seconds")}},
                           ensure_ascii=False) + "\n")
        f.flush()

        def sink(h: dict[str, Any]) -> None:
            f.write(json.dumps(h, ensure_ascii=False) + "\n")
            f.flush()

        tok = OT.GREP_SINK.set(sink)
        try:
            env = O.call("text.grep", payload)
        finally:
            OT.GREP_SINK.reset(tok)
        if env.ok and isinstance(env.data, dict):
            env.data["do"] = str(path)
            summary = {k: v for k, v in env.data.items() if k not in ("hits", "layers")}
            f.write(json.dumps({"summary": summary}, ensure_ascii=False, default=str) + "\n")
            f.flush()
    return env


def _reach_line(block: dict[str, Any]) -> None:
    """Рядок «охоплено: …» — звідки взято область пошуку (`search.reach`)."""
    from rich.markup import escape

    from nyshporka.search import reach as R

    text = R.line(block.get("reach") or {})
    if text:
        console.print(f"[muted]{escape(text)}[/muted]")


# ── етап 2: контекст, кроп, голоси, покриття, картка ─────────────────────────
@app.command("ctx")
def ctx_cmd(
    case: str = typer.Argument(..., help="справа, шифра або назва прогону"),
    page: str = typer.Argument(..., help="скан: «73», «0073», «Image00073.jpg»"),
    line: int = typer.Option(0, "--line", help="рядок з одиниці; 0 — уся сторінка"),
    window: int = typer.Option(4, "--window", help="рядків з кожного боку"),
    full: bool = typer.Option(False, "--full", help="уся сторінка"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Контекст рядка: сторінка, усі голоси, сусіди за геометрією, роки, око."""
    from rich.markup import escape

    from nyshporka import ops as O

    env = O.call("text.ctx", {"case": case, "page": page, "line": line or None,
                              "window": window, "full": full})
    if _answer(env, as_json):
        return
    d = env.data
    head = f"{d.get('shifra') or d.get('case_key') or case} · {d['page']} · рядків {d['lines_total']}"
    if d.get("years") and any(d["years"]):
        head += f" · роки {d['years'][0] or '?'}–{d['years'][1] or '?'}"
    console.print(f"[bold]{head}[/bold]")
    console.print(f"[muted]голоси: {', '.join(v['voice'] for v in d['voices'])}[/muted]")
    if d.get("eye"):
        e = d["eye"]
        console.print(f"[muted]око: {'дивилось' if e.get('noted') else 'не дивилось'}"
                      f"{' · ' + str(e.get('status')) if e.get('noted') else ''}[/muted]")
    if d.get("scan_link"):
        console.print(f"[muted]скан у джерелі: {escape(d['scan_link']['cite'])}[/muted]")
    for it in d["window"]:
        mark = "[warn]»[/warn]" if it.get("mark") else " "
        geo = ""
        if it.get("geo_next"):
            geo += f" [accent]⇣{it['geo_next']}[/accent]"
        if it.get("geo_prev"):
            geo += f" [accent]⇡{it['geo_prev']}[/accent]"
        console.print(f"{mark} {it['no']:3}  {it['text']}{geo}")
        for voice, text in (it.get("voices") or {}).items():
            console.print(f"       [muted]{voice}: {text}[/muted]")
        for r in it.get("notebook") or []:
            console.print(f"       [ok]👁 нотатник: {escape(r['text'])}[/ok]"
                          f" [muted]{escape(_who(r))}[/muted]")
    shown = {r["uid"] for it in d["window"] for r in it.get("notebook") or []}
    rest = [r for r in d.get("notebook") or [] if r["uid"] not in shown]
    if rest:
        console.print("[muted]нотатник сторінки (інша нарізка або поза вікном):[/muted]")
        for r in rest:
            console.print(f"  👁 {r.get('run') or '?'} р.{r.get('line_no') or '?'}: "
                          f"{escape(r['text'])} [muted]{escape(_who(r))}[/muted]")
    _notes(env)


def _who(r: dict[str, Any]) -> str:
    """Хто звіряв: чужий дослідник із пулу, модель або людина."""
    if r.get("by"):
        return f"з пулу: {r['by']}"
    return r.get("model") or r.get("reader") or ""


@app.command("crop")
def crop_cmd(
    case: str = typer.Argument(..., help="справа, шифра або назва прогону"),
    page: str = typer.Argument(..., help="скан"),
    line: int = typer.Argument(..., help="рядок з одиниці"),
    with_next: bool = typer.Option(True, "--next/--no-next", help="разом із наступним рядком"),
    with_prev: bool = typer.Option(False, "--prev", help="разом із попереднім рядком "
                                                       "(хвіст після переносу)"),
    wide: bool = typer.Option(False, "--wide", help="на всю ширину сторінки"),
    pad: int = typer.Option(12, "--pad", help="поле навколо рамки, пікселів"),
    scale: float = typer.Option(1.0, "--scale", help="множник масштабу кропу"),
    out: str = typer.Option("", "--out", help="куди зберегти PNG"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Кроп рядка з кадру за рамкою рушія — з поворотом і масштабом, як бачив рушій."""
    from rich.markup import escape

    from nyshporka import ops as O

    env = O.call("text.crop", {"case": case, "page": page, "line": line,
                               "with_next": with_next, "with_prev": with_prev,
                               "wide": wide, "pad": pad, "scale": scale, "out": out})
    if _answer(env, as_json):
        return
    d = env.data
    console.print(f"[bold]{d['out']}[/bold]  {d['width']}×{d['height']}")
    zoom = f" · збільшення ×{d['scale']}" if d.get("scale") not in (None, 1, 1.0) else ""
    console.print(f"[muted]{d['run']} · {d['page']} · рядок "
                  f"{str(d['prev']) + ' + ' if d.get('prev') else ''}{d['line']}"
                  f"{' + ' + str(d['next']) if d.get('next') else ''} · кадр {d['frame']} · "
                  f"поворот {d['orient']} · масштаб кадру до рамок {d['scale_k']}{zoom}[/muted]")
    if d.get("prev_text"):
        console.print(f"      [muted]↑ {d['prev_text']}[/muted]")
    console.print(f"    [warn]»[/warn] {d['text']}")
    if d.get("next_text"):
        console.print(f"      [muted]↓ {d['next_text']}[/muted]")
    if d.get("scan_link"):
        console.print(f"[muted]скан у джерелі: {escape(d['scan_link']['cite'])}[/muted]")
    _notes(env)


@app.command("voices")
def voices_cmd(
    case: str = typer.Argument(..., help="справа, шифра або назва прогону"),
    page: str = typer.Argument(..., help="скан"),
    lines: str = typer.Option("", "--lines", help="діапазон «10-30»"),
    only_diff: bool = typer.Option(False, "--diff", help="лише рядки, де голоси розійшлись"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Два голоси рядок до рядка: де зійшлись, де ні."""
    from nyshporka import ops as O

    env = O.call("text.voices", {"case": case, "page": page, "lines": lines})
    if _answer(env, as_json):
        return
    d = env.data
    console.print(f"[bold]{d.get('case_key') or case} · {d['page']}[/bold] · голоси "
                  f"{' / '.join(d['voices'])} · зійшлись {d['agree']} · розійшлись {d['disagree']}")
    for it in d["lines"]:
        if only_diff and it.get("agree"):
            continue
        sim = f"{it['sim']:5.1f}" if it.get("sim") is not None else "  —  "
        flag = "[muted]=[/muted]" if it.get("agree") else "[warn]≠[/warn]"
        console.print(f"{flag} {it['no']:3} {sim}")
        for v in d["voices"]:
            console.print(f"        [muted]{v}:[/muted] {it.get(v, '')}")
    _notes(env)


@app.command("coverage")
def coverage_cmd(
    case: str = typer.Option("", "--case", help="справа, фонд або порожньо — усе"),
    unsearched: bool = typer.Option(False, "--unsearched", help="лише прочитані, але не шукані"),
    vyrizky: bool = typer.Option(False, "--vyrizky",
                                 help="лише вирізки: прочитано не цілком за розміром справи на FS"),
    limit: int = typer.Option(300, "--limit", help="скільки показати"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Кадри → прочитано → у сторі → чим шукали → скільки бачило око.

    Колонка «за FS» — прочитано з розміру справи на FamilySearch (реєстр опису,
    знімок каталогу простору, групи на плівках): ✂ — вирізка, «?» — розміру не знає
    жодне джерело."""
    from rich.table import Table

    from nyshporka import ops as O

    env = O.call("text.coverage", {"case": case, "unsearched": unsearched, "vyrizky": vyrizky,
                                    "limit": limit})
    if _answer(env, as_json):
        return
    d = env.data
    t = Table(show_header=True, header_style="bold")
    for col in ("справа", "кадрів", "прочитано", "за FS", "у сторі", "шукали", "око"):
        t.add_column(col, justify="right" if col != "справа" else "left")

    from nyshporka.search.povnota import cell as fs_cell

    for c in d["cases"]:
        searched = c["searched"][0]["when"] if c["searched"] else (c["fuzzy_stage"] or "—")
        t.add_row(c["shifra"] or c["key"], str(c["frames"]), str(c["decoded"]),
                  fs_cell(c.get("fs")),
                  f"{c['in_store']}/{c['runs']}", str(searched),
                  f"{c['eye_noted']}" + (f" ({c['eye_full']} повн.)" if c["eye_full"] else ""))
    console.print(t)
    tot = d["total"]
    console.print(f"[muted]справ {tot['cases']} · кадрів {tot['frames']} · прочитано "
                  f"{tot['decoded']} стор. · з прогонами {tot['with_runs']} · у сторі повністю "
                  f"{tot['in_store']} · шукали {tot['searched']} · око торкалось "
                  f"{tot['eye_touched']}"
                  + (f" · ✂ вирізок {tot['vyrizky']} · розмір на FS невідомий {tot['fs_unknown']}"
                     if (tot.get("vyrizky") or tot.get("fs_unknown")) else "") + "[/muted]")
    _notes(env)


@app.command("rename-run")
def rename_run_cmd(
    old: str = typer.Argument(..., help="нинішнє ім'я прогону (тека в reports/htr)"),
    new: str = typer.Argument(..., help="нове ім'я прогону"),
    dry_run: bool = typer.Option(False, "--dry-run", help="лише показати, що буде перейменовано"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Перейменувати прогін разом із голосами, ручною прив'язкою і стором пошуку."""
    from nyshporka import ops as O

    env = O.call("text.rename_run", {"old": old, "new": new, "dry_run": dry_run})
    if _answer(env, as_json):
        return
    d = env.data
    for p in d.get("pairs") or []:
        console.print(f"  {p['from']} → {p['to']}")
    if d.get("dry_run"):
        console.print("[muted]нічого не змінено (--dry-run)[/muted]")
    else:
        console.print(f"[muted]прив'язок перенесено {len(d.get('binds') or [])} · "
                      f"у сторі перейменовано {d.get('in_store', 0)}[/muted]")
    _notes(env)


@app.command("whatis")
def whatis_cmd(
    case: str = typer.Argument(..., help="справа, шифра або назва прогону"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Картка справи: реєстр, паспорт, прогони, слід пошуку, око, найчастіші слова."""
    from nyshporka import ops as O

    env = O.call("text.whatis", {"case": case})
    if _answer(env, as_json):
        return
    d = env.data
    console.print(f"[bold]{d.get('shifra') or d.get('case_key') or case}[/bold]  {d.get('title') or ''}")
    yrs = d.get("years") or [None, None]
    console.print(f"[muted]роки {yrs[0] or '?'}–{yrs[1] or '?'} · {d.get('place') or '—'} · "
                  f"{d.get('doc_type') or '—'} · кадрів {d.get('frames') or '?'}[/muted]")
    src = d.get("source") or {}
    if src:
        console.print("[muted]паспорт: " + " · ".join(
            f"{k}={v}" for k, v in src.items()
            if k in ("archive", "record_type", "place", "script", "downloaded_via")) + "[/muted]")
    for r in d.get("runs") or []:
        if r.get("in_store"):
            console.print(f"  прогін {r['run']}: {r['model']} · {r['script'] or '?'} · "
                          f"стор. {r['pages']} · рядків {r['lines']} · з геометрією {r['geo']}"
                          f" · фантомів {d['phantom_pages'].get(r['run'], 0)}")
        else:
            console.print(f"  прогін {r['run']}: [warn]поза стором[/warn]")
    for s in (d.get("searched") or [])[:3]:
        console.print(f"  шукали: «{s.get('q')}» {s.get('when')} · {', '.join(s.get('channels') or [])}")
    eye = d.get("eye") or {}
    if eye:
        console.print(f"  око: занотовано {eye.get('noted', 0)} · {eye.get('by_status') or {}}")
    if d.get("top_words"):
        console.print("  слова: " + ", ".join(f"{w} ({n})" for w, n in d["top_words"]))
    _notes(env)



def print_records(hits: list[dict[str, Any]], *, series: bool = False) -> None:
    """🏠 Записи окремим блоком: кожен — бал, сторінка, смуга й ознаки з рядками.

    Ознаки друкуються поіменно, з рядком, звідки кожна: запис складено з
    різних колонок, і око має бачити, що саме зійшлося, а не лише бал.
    """
    for h in hits:
        head = f"{h.get('name')} · {h.get('page')}"
        if series and (h.get("shifra") or h.get("case_key")):
            head = f"{h.get('shifra') or h['case_key']} · {head}"
        where = (f"смуга y {h['band'][0]}–{h['band'][1]}" if h.get("by_geometry")
                 else "[warn]по сторінці — геометрії немає[/warn]")
        console.print(f"[accent]🏠[/accent] [bold]{h.get('score')}[/bold]  {head} · {where}")
        for m in h.get("marks") or []:
            console.print(f"      [warn]{m.get('term')}[/warn] ← {m.get('token')} · "
                          f"рядок {m.get('line_no')} · [muted]{m.get('line')}[/muted]")


def print_couples(hits: list[dict[str, Any]], *, series: bool = False) -> None:
    """💍 Подружжя канону — першими: чоловік, дружина і рядок, де прочитано кожного."""
    for h in hits:
        head = f"{h.get('name')} · {h.get('page')}"
        if series and (h.get("shifra") or h.get("case_key")):
            head = f"{h.get('shifra') or h['case_key']} · {head}"
        known = " · [muted]уже в каноні[/muted]" if h.get("in_canon") else ""
        console.print(f"[accent]💍[/accent] [bold]{h.get('score')}[/bold]  {head} · "
                      f"{h.get('family')} {h.get('couple')}{known}")
        for who, no, line in ((h.get("he"), h.get("line_no"), h.get("line")),
                              (h.get("she"), h.get("she_line_no"), h.get("she_line"))):
            console.print(f"      [warn]{who}[/warn] · рядок {no} · [muted]{line}[/muted]")


# ── етап 3: find ─────────────────────────────────────────────────────────────
@app.command("near")
def near_cmd(
    q: str = typer.Argument(..., help="перше слово: прізвище, ім'я, село"),
    other: str = typer.Argument(..., help="друге слово, яке має стояти поруч"),
    case: list[str] = typer.Option([], "--case",
                                   help="справа, шифра або прогін; можна кілька разів або серію; "
                                        "порожньо — усе"),
    window: int = typer.Option(1, "--window",
                               help="рядків між словами: 0 — той самий рядок, 1 — ще й сусідні"),
    thresh: int = typer.Option(78, "--thresh", help="поріг схожості 50-100"),
    limit: int = typer.Option(40, "--limit", help="скільки показати"),
    follow: bool = typer.Option(False, "--follow",
                                help="друге слово одразу після першого, у набраному порядку: "
                                     "ім'я + по батькові («Іосиф» «Кирил»)"),
    sweep: bool = typer.Option(False, "--sweep",
                               help="дозволити повільний свіп, коли швидкий індекс відмовив"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Два слова поруч: ім'я + прізвище, прізвище + село, ім'я + по батькові."""
    from nyshporka import ops as O

    with _waiting():
        env = O.call("text.near", {"q": q, "other": other, "case": _scope(case), "window": window,
                                   "thresh": thresh, "limit": limit, "follow": follow,
                                   "sweep": sweep})
    if _answer(env, as_json):
        return
    d = env.data
    for h in d.get("hits") or []:
        n = h["near"]
        head = f"{h.get('name')} · {h.get('page')} · рядок {h.get('line_no')}"
        if h.get("shifra") or h.get("case_key"):
            head = f"{h.get('shifra') or h['case_key']} · {head}"
        console.print(f"[bold]{h.get('score')}+{n.get('score')}[/bold]  {head} · "
                      f"[warn]{h.get('matched')}[/warn] … [warn]{n.get('matched')}[/warn]")
        console.print(f"    [warn]»[/warn] {h.get('line')}")
        if n.get("line_no") != h.get("line_no"):
            console.print(f"    [muted]{n.get('line_no')}:[/muted] {n.get('line')}")
    console.print("")
    rel = "сусіднім словом" if d.get("follow") else f"±{d['window']}"
    console.print(f"[bold]знаменник:[/bold] «{d['q']}» — {d['first_total']} рядків на "
                  f"{d['first_pages']} стор.; пар з «{d['other']}» ({rel}) — "
                  f"{d['total']} на {d['pages_hit']} стор. · прогонів {d['runs']} · "
                  f"сторінок {d['pages']}")


@app.command("find")
def find_cmd(
    q: str = typer.Argument(..., help="прізвище або слово"),
    case: list[str] = typer.Option([], "--case",
                                   help="справа, шифра або прогін (тоді — уся його справа); можна "
                                        "кілька разів або серію («RGIA 592-25»); порожньо — усе"),
    run: str = typer.Option("", "--run",
                            help="лише цей прогін (голос), без решти голосів справи"),
    year: str = typer.Option("", "--year",
                             help="рік «1858» або вікно «1795..1858» з опису справи; "
                                  "справа без року лишається"),
    archive: str = typer.Option("", "--archive", help="архів: «ДАХмО» чи «DAHMO»"),
    thresh: int = typer.Option(78, "--thresh", help="поріг схожості 50-100"),
    limit: int = typer.Option(40, "--limit", help="скільки показати; 0 — усе, без стелі (кожен "
                                                  "показаний хіт ~10 мс: 150 тис. — пів години)"),
    context: int = typer.Option(1, "--context", help="рядків сусідства"),
    family: str = typer.Option("", "--family",
                               help="чий рід: ім'я профілю (`nysh profile`); порожньо — "
                                    "рід, написанням якого є запит"),
    with_terms: list[str] = typer.Option([], "--with",
                                         help="слово-ознака запису: ім'я («Юрко») чи "
                                              "прізвище поруч із прізвищем запиту; можна "
                                              "кілька разів. Запис, де зійшлись прізвище й "
                                              "ці слова, іде окремим блоком 🏠; потребує --case"),
    since: str = typer.Option("", "--since",
                              help="лише прочитане з дати «2026-11-30» (прогони, що лягли "
                                   "в стор від неї); з --case — перетин"),
    sweep: bool = typer.Option(False, "--sweep",
                               help="дозволити повільний свіп, коли швидкий індекс відмовив "
                                    "на великій області; без нього — відмова з причиною"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Знайти рід усіма каналами разом. Нуль друкується лише з журналом заходу.

    Перелік понад 60 справ (повторений --case, серія, --since) шукається одним
    проходом каналом прізвища — журнал каже, які канали не ганялись."""
    from nyshporka import ops as O

    with _waiting():
        env = O.call("text.find", {"q": q, "case": _scope(case), "thresh": thresh, "limit": limit,
                                   "context": context, "family": family,
                                   "with_terms": list(with_terms), "run": run,
                                   "year": year, "archive": archive, "since": since,
                                   "sweep": sweep})
    if _answer(env, as_json):
        return
    d = env.data
    print_couples((d.get("couple") or {}).get("hits") or [], series=d.get("scope") == "cases")
    for h in d.get("hits") or []:
        head = f"{h.get('name')} · {h.get('page')} · рядок {h.get('line_no')}"
        if d.get("scope") == "cases" and (h.get("shifra") or h.get("case_key")):
            head = f"{h.get('shifra') or h['case_key']} · {head}"
        why = str(h.get("stem_origin") or "q")
        if why != "q":
            label = {"folk": "побутове", "given": "довідник імен",
                     "profile": "профіль"}.get(why, why)
            head += f" · [warn]{label}: {h.get('stem')}[/warn]"
        if h.get("rank_why"):
            head += f" · [muted]↓ {h['rank_why']}[/muted]"
        console.print(f"[bold]{h.get('score')}[/bold]  {head}")
        for b in (h.get("context") or {}).get("before") or []:
            console.print(f"      [muted]↑ {b}[/muted]")
        console.print(f"    [warn]»[/warn] {h.get('line')}")
        for a in (h.get("context") or {}).get("after") or []:
            console.print(f"      [muted]↓ {a}[/muted]")
        if h.get("alt"):
            console.print(f"      [accent]2-й голос:[/accent] [muted]{h['alt']['line']}[/muted]")
    for h in (d.get("anchor") or {}).get("hits") or []:
        console.print(f"[accent]⚓[/accent]  {h.get('name')} · {h.get('page')} · рядок "
                      f"{h.get('line_no')} · [warn]{h.get('matched')}[/warn]")
        console.print(f"    [muted]{h.get('line')}[/muted]")
    print_records((d.get("record") or {}).get("hits") or [], series=d.get("scope") == "cases")
    for h in (d.get("notebook") or {}).get("hits") or []:
        was = f" [muted](рушій: {h['was']})[/muted]" if h.get("was") else ""
        console.print(f"[ok]👁[/ok]  нотатник · {h.get('page')} · рядок {h.get('line_no') or '?'}"
                      f" · {h.get('text')}{was} [muted]{_who(h)}[/muted]")
    fam = d.get("family") or {}
    led = d["ledger"]
    console.print("")
    console.print(f"[bold]знаменник:[/bold] кадрів {led.get('frames') if led.get('frames') is not None else '?'} · "
                  f"прочитано {led.get('decoded') if led.get('decoded') is not None else '?'} · "
                  f"у сторі прогонів {led['in_store']} із {led['runs']} · "
                  f"сторінок без дублів голосів {led.get('pages_scoped')} · "
                  f"голоси: {', '.join(led.get('voices') or []) or '—'} · письмо: "
                  f"{', '.join(led.get('scripts') or []) or '?'}")
    _reach_line(led)
    if fam:
        console.print(f"[bold]рід:[/bold] {fam.get('display')} · профіль «{fam.get('name')}»")
    sh = led.get("shared")
    if sh:
        console.print(f"[warn]з них чужий декод:[/warn] прогонів {sh['runs']} із "
                      f"{sh['of_runs']} · сторінок {sh['pages']} · від "
                      f"{', '.join(sh['from'])} — читала інша модель, за повноту "
                      f"тут ніхто не відповідає")
    cache = led.get("cache") or {}
    if cache:
        console.print(f"[muted]свіп: з кешу стору {cache.get('runs', 0)} прогонів, "
                      f"пораховано зараз {cache.get('computed', 0)}[/muted]")
    parts = []
    for ch in led["channels"]:
        if ch["ran"]:
            nums = ""
            if "hits" in ch:
                nums = f" {ch['hits']}"
                if ch.get("pages"):
                    nums += f"/{ch['pages']} стор."
                elif ch["id"] == "surname" and ch["hits"]:
                    nums += " (сторінок не лічено: показ обрізаний)"
            if ch["id"] == "selfcheck":
                nums = f" око {ch['eye']} · знайдено {ch['found']} · подано {ch['shown']}"
                if ch.get("missed"):
                    nums += f" · [warn]пропущено {len(ch['missed'])}[/warn]"
            if ch["id"] == "record" and ch.get("eye_denom"):
                nums += f" · око {len(ch.get('eye_found') or [])}/{ch['eye_denom']}"
            if ch["id"] == "record" and ch.get("sources"):
                nums += " · ознаки " + "; ".join(
                    f"{x['source']}: {', '.join(x['terms'])}" for x in ch["sources"])
            if ch.get("of_cases") and ch.get("ran_cases") != ch["of_cases"]:
                nums += f" (у {ch['ran_cases']} із {ch['of_cases']} справ)"
            parts.append(f"[bold]{ch['id']}[/bold] ✓{nums}")
        else:
            parts.append(f"[muted]{ch['id']} ✗[/muted]")
    console.print("[bold]канали:[/bold] " + " · ".join(parts))
    cases = led.get("cases") or []
    if cases:
        # Серія — це перелік справ, а не одна велика: знаменник і нуль
        # називаються по кожній, інакше справа без прочитаного ховається в сумі.
        with_hits = [c for c in cases if c["total"] or c["anchor"] or c.get("couple") or c.get("record")]
        console.print(f"[bold]справ:[/bold] {len(cases)} · з хітами {len(with_hits)} · "
                      f"без жодного {len(cases) - len(with_hits)}")
        ser = led.get("series") or {}
        if ser:
            listed = ser.get("listed")
            unread = len(ser.get("unread") or [])
            console.print(f"[bold]серія[/bold] {ser.get('label') or ser['repo']} "
                          f"{ser['fond']}-{ser['opys']}: "
                          f"прочитаних тут {ser['read']} · у реєстрі опису "
                          f"{listed if listed is not None else '? (реєстру немає)'}"
                          + (f" · [warn]не прочитано {unread}[/warn]" if unread else ""))
        for c in sorted(with_hits, key=lambda c: -(c["total"] + c["anchor"])):
            console.print(f"  {c['shifra'] or c['key'] or c['scope']}: прізвище {c['total']}"
                          f" · якорі {c['anchor']} · подружжя {c.get('couple', 0)} · записи {c.get('record', 0)}"
                          f" · сторінок {c['pages'] if c['pages'] is not None else '?'}"
                          f" · кадрів {c['frames'] if c['frames'] is not None else '?'}")
    if d.get("stems_dropped"):
        console.print(f"[muted]фрагменти профілю не шукались окремо (склейки в кандидатах): "
                      f"{', '.join(d['stems_dropped'])}[/muted]")
    before = led.get("searched_before") or []
    if before:
        console.print("[muted]раніше: " + "; ".join(
            f"«{x.get('q')}» {x.get('when')} ({', '.join(x.get('channels') or [])})"
            for x in before[:3]) + "[/muted]")
    _notes(env)
    console.print(f"[muted]показано {len(d.get('hits') or [])} із {d.get('total')}[/muted]")



# ── етап 4: гортач і вердикти ────────────────────────────────────────────────
@app.command("sheet")
def sheet_cmd(
    q: str = typer.Argument(..., help="прізвище або слово"),
    case: str = typer.Option("", "--case",
                             help="справа, шифра або прогін (тоді — уся його справа, всі голоси)"),
    run: str = typer.Option("", "--run",
                            help="лише цей прогін (голос), без решти голосів справи"),
    thresh: int = typer.Option(78, "--thresh", help="поріг схожості 50-100"),
    limit: int = typer.Option(60, "--limit", help="кандидатів у гортачі"),
    crops: int = typer.Option(40, "--crops", help="скільком верхнім дати кроп"),
    out: str = typer.Option("", "--out", help="куди покласти HTML"),
    serve_port: int = typer.Option(8788, "--serve-port",
                                   help="порт `nysh serve` для «сторінка цілком»"),
    no_triage: bool = typer.Option(False, "--no-triage",
                                   help="без відсіву: усі картки підряд, кроп за рангом"),
    sweep: bool = typer.Option(False, "--sweep",
                               help="дозволити повільний свіп великої області без "
                                    "швидкого індексу"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """HTML-гортач: кандидати з контекстом, другим голосом, кропом і полем вердикту.

    Вердикт «наш рід» виносить людина. Кнопка в гортачі збирає вердикти в JSON;
    далі `nysh text verdicts <файл> --case <справа>`.
    """
    from nyshporka import ops as O

    with _waiting():
        env = O.call("text.sheet", {"q": q, "case": case, "run": run, "thresh": thresh,
                                    "limit": limit,
                                    "crops": crops, "out": out, "serve_port": serve_port,
                                    "triage": not no_triage, "sweep": sweep})
    if _answer(env, as_json):
        return
    d = env.data
    console.print(f"[bold]{d['out']}[/bold]")
    console.print(f"[muted]карток {d['cards']} із {d.get('total')} · кропів {d['crops']} · "
                  f"уже з вердиктом {d.get('known_verdicts', 0)}[/muted]")
    tri = d.get("triage") or {}
    if any(tri.values()):
        console.print(f"[muted]відсів: слабких {tri.get('weak', 0)} · відомих "
                      f"{tri.get('known', 0)} · закрито як не прізвище {tri.get('closed', 0)} "
                      f"(згорнуто в гортачі з причиною)[/muted]")
    _notes(env)


@app.command("verdicts")
def verdicts_cmd(
    path: str = typer.Argument(..., help="JSON із гортача"),
    case: str = typer.Option(..., "--case", help="справа, шифра або прогін"),
    q: str = typer.Option("", "--q", help="який запит судили"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Занести вердикти гортача у сховище сторінок — і негативні теж."""
    from nyshporka import ops as O

    env = O.call("text.verdicts", {"path": path, "case": case, "q": q})
    if _answer(env, as_json):
        return
    d = env.data
    console.print(f"[bold]{d.get('shifra') or d['case_key']}[/bold]: занесено {d['imported']} "
                  f"вердиктів · аркушів додано {d['pages_added']}, домержено {d['pages_merged']}")
    console.print(f"[muted]{d.get('by_verdict')}[/muted]")
    _notes(env)
