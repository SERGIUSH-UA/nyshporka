"""🧪 `nysh train …` — командний рядок лабораторії.

Кожна команда — тонка обгортка над операцією реєстру (`ops_train`): CLI не
має власної логіки, лише друкує конверт людині. Це та сама угода, що й для
решти `nysh`, і її перевіряє `test_triptych_parity`.
"""
from __future__ import annotations

import typer

from nyshporka import brand
from nyshporka.cli_emit import answer as _answer
from nyshporka.cli_emit import notes as _notes

console = brand.console()

app = typer.Typer(help="Лабораторія: розмітка рядків і навчання Писаря.",
                  no_args_is_help=True)


@app.command("sets")
def sets_cmd(
    name: str = typer.Option("", "--set", metavar="НАБІР", help="лише цей набір"),
    show_all: bool = typer.Option(False, "--all", help="і приховані"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Набори: сторінки, кропи на диску, мітки, покриття злиття.

    Числа тут — з диска, а не з самозвіту: саме ця команда каже, чи набір
    узагалі потрапить у корпус.
    """
    from nyshporka import ops as O

    env = O.call("train.sets", {"name": name, "all": show_all})
    if _answer(env, as_json):
        return
    rows = env.data["sets"]
    if not rows:
        console.print(f"[muted]наборів немає — {env.data['root']}[/muted]")
    for r in rows:
        role = "🎯 holdout" if r["role"] == "holdout" else "трен"
        crops = (f"{r['n_crops']} кропів / {r['n_pages']} стор." if r["crops_present"]
                 else "[err]кропів немає[/err]")
        st = r["by_status"]
        merged = (f" · злиття {r['n_merged']} "
                  f"(h{r['merge']['high']}/m{r['merge']['med']}/l{r['merge']['low']})"
                  if r["merge"] else "")
        voices = ", ".join(r["voices"]) or "—"
        console.print(f"  [bold]{r['name']}[/bold] [muted]{role}[/muted] {crops} · "
                      f"мітки {r['n_marked']} (ok {st['ok']}, ? {st['unsure']}, "
                      f"skip {st['skip']}){merged} · голоси: {voices}")
        if r["title"]:
            console.print(f"    [muted]{r['title']}[/muted]")
    _notes(env)


@app.command("doctor")
def doctor_cmd(as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)")) -> None:
    """Що на цій машині є для розмітки й трену.

    Середовище рушіїв, карта, gpurunner на шляху, SSH-хости, набори зі
    знаменниками. Загальну готовність машини каже `nysh doctor`.
    """
    from nyshporka import ops as O

    env = O.call("train.doctor", {})
    if _answer(env, as_json):
        return
    d = env.data
    console.print(f"{'✅' if d['engine_present'] else '▫️'} середовище рушіїв: {d['engine_venv']}")
    gpu = d.get("gpu")
    console.print(f"{'✅' if gpu else '▫️'} карта: {(gpu or {}).get('name') or '—'}"
                  + (f" · compute {gpu['capability']}" if gpu and gpu.get("capability") else ""))
    console.print(f"{'✅' if d['gpurunner'] else '▫️'} gpurunner: {d['gpurunner'] or '—'}")
    hosts = d["ssh_hosts"]
    console.print(f"{'✅' if hosts else '▫️'} SSH-хости: {', '.join(hosts) or '—'}")
    s = d["sets"]
    console.print(f"🗃 наборів {s['n']} · міток {s['marked']} (ok {s['ok']}) · "
                  f"кропів {s['crops']} · holdout: {', '.join(s['holdout']) or '—'}")
    if s["without_crops"]:
        console.print(f"  [err]мітки без кропів: {', '.join(s['without_crops'])}[/err]")
    console.print(f"[muted]тека: {d['root']}[/muted]")
    _notes(env)


@app.command("cut")
def cut_cmd(
    run: str = typer.Argument(..., help="прогін (тека в reports/htr)"),
    name: str = typer.Option(..., "--name", metavar="НАБІР", help="ім'я набору"),
    pages: str = typer.Option("", "--pages", help="кома-список сторінок"),
    pick: int = typer.Option(0, "--pick", help="скільки сторінок відібрати автоматично"),
    title: str = typer.Option("", "--title", help="назва набору для людини"),
    domain: str = typer.Option("", "--domain", help="жанр: «сповідний розпис», «метрика»"),
    case: str = typer.Option("", "--case", help="шифра справи"),
    no_engine: bool = typer.Option(False, "--no-engine",
                                   help="різати полігоном, не кешем сегментації"),
    lift: float | None = typer.Option(None, "--lift",
                                      help="запас угору кропа, частка висоти рядка; без значення — "
                                           "той, з яким читав прогін"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Нарізати кропи рядків із прогону в набір для розмітки.

    Кроп = рядок прогону; текст прогону стає першим голосом задарма.
    Кеш сегментації дає ті самі кропи, що бачив рушій; без нього — полігон.
    Запас угору — той, з яким читав прогін; явний `--lift` ріжеться лише з кешу.
    """
    from nyshporka import ops as O

    env = O.call("train.cut", {"run": run, "name": name, "pages": pages, "pick": pick,
                               "title": title, "domain": domain, "case": case,
                               "no_engine": no_engine, "lift": lift})
    if _answer(env, as_json):
        return
    d = env.data
    for p in d["pages"]:
        mark = "✗" if p["error"] else ("✅" if p["source"] == "seg_cache" else "▫️")
        console.print(f"  {mark} {p['page']}: {p['n']} рядків "
                      f"[muted]{p['source'] or p['error']}[/muted]")
    console.print(f"набір [bold]{d['set']}[/bold]: {d['lines']} кропів у "
                  f"{d['stats']['n_pages']} сторінках")
    _notes(env)


@app.command("voices")
def voices_cmd(
    name: str = typer.Option(..., "--set", metavar="НАБІР", help="ім'я набору"),
    from_run: str = typer.Option("", "--from-run", help="сусідній прогін тієї самої справи"),
    models: str = typer.Option("", "--models", help="кома-список ваг Писаря (.pt)"),
    device: str = typer.Option("cuda:0", "--device", help="пристрій: cuda:0 або cpu"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Додати голос: текст сусіднього прогону або інфер вагами по кропах.

    Голос із прогону береться лише коли рядки збігаються з рамками набору на
    кожній сторінці — інакше арбітр читав би не той рядок.
    """
    from nyshporka import ops as O

    env = O.call("train.voices", {"name": name, "from_run": from_run,
                                  "models": models, "device": device})
    if _answer(env, as_json):
        return
    for g in env.data["added"]:
        console.print(f"  🎙 {g['voice']}: {g['lines']} рядків на {g['pages']} стор. "
                      f"[muted]({g['how']})[/muted]")
    console.print(f"голоси набору: {', '.join(env.data['voices'])}")
    _notes(env)


@app.command("glossary")
def glossary_cmd(
    name: str = typer.Option(..., "--set", metavar="НАБІР", help="ім'я набору"),
    add: str = typer.Option("", "--add", help="кома-список власних назв"),
    why: str = typer.Option("", "--why", help="звідки взято"),
    remove: str = typer.Option("", "--remove", help="кома-список назв, які прибрати"),
    show: bool = typer.Option(False, "--show", help="лише показати"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Словник справи для арбітрів: власні назви, звірені оком.

    Словник обмежує, а не підказує: у завдання він іде з правилом «не
    перебиває голоси». Показати людині перед експортом — `--show`.
    """
    from nyshporka import ops as O

    env = O.call("train.glossary", {"name": name, "add": "" if show else add,
                                    "why": why, "remove": "" if show else remove})
    if _answer(env, as_json):
        return
    for term, note in env.data["glossary"].items():
        console.print(f"  • {term}" + (f"  [muted]{note}[/muted]" if note else ""))
    if not env.data["glossary"]:
        console.print("[muted]словник порожній[/muted]")
    _notes(env)


@app.command("hint")
def hint_cmd(
    name: str = typer.Option(..., "--set", metavar="НАБІР", help="ім'я набору"),
    file: str = typer.Option("", "--from", help="JSONL: page, text, kind, part, trust, source"),
    page: str = typer.Option("", "--page", help="сторінка набору"),
    text: str = typer.Option("", "--text", help="що прочитано"),
    kind: str = typer.Option("literal", "--kind",
                             help="literal | normalized | translation | interpretation"),
    part: str = typer.Option("", "--part", help="яке місце сторінки"),
    trust: str = typer.Option("single", "--trust", help="confirmed | agreed | single | disputed"),
    clear: bool = typer.Option(False, "--clear", help="спершу зняти всі прочитання набору"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Стороннє прочитання сторінки: контекст арбітрам, не мітка.

    Людина вже прочитала сторінку (форум, власник документа) — у завданні
    арбітр бачить це з видом прочитання й довірою, але орфографію бере з
    голосів.
    """
    from nyshporka import ops as O

    env = O.call("train.hint", {"name": name, "file": file, "page": page, "text": text,
                                "kind": kind, "part": part, "trust": trust, "clear": clear})
    if _answer(env, as_json):
        return
    d = env.data
    console.print(f"додано {d['added']}; у наборі {d['hints']} прочитань на {d['pages']} стор.")
    _notes(env)


@app.command("twin")
def twin_cmd(
    name: str = typer.Option(..., "--set", metavar="НАБІР", help="ім'я набору"),
    twin_run: str = typer.Option("", "--twin-run", help="прогін іншого письма (ті самі рамки)"),
    twin_set: str = typer.Option("", "--twin-set", help="набір із голосом двійника"),
    twin_draft: str = typer.Option("", "--twin-draft", help="голос двійника в наборі"),
    own_draft: str = typer.Option("", "--own-draft", help="голос свого письма"),
    layout: str = typer.Option("auto", "--layout", help="auto | spread | pages"),
    script: str = typer.Option("", "--script",
                               help="письмо свого набору, коли прогін мішаний: cyrillic | latin"),
    dry_run: bool = typer.Option(False, "--dry-run", help="лише заміряти пари"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Двійник: той самий запис іншим письмом (кирилиця ↔ польська) — підказка арбітрам.

    Розворот двомовного бланка — половини одного кадру; книга з чергуванням
    через аркуш — сусідній кадр. Друга половина каже арбітрові, ХТО стоїть у
    рядку, а ворота імпорту понижують ім'я, якого в ній немає.
    """
    from nyshporka import ops as O

    env = O.call("train.twin", {"name": name, "twin_run": twin_run, "twin_set": twin_set,
                                "twin_draft": twin_draft, "own_draft": own_draft,
                                "layout": layout, "script": script, "dry_run": dry_run})
    if _answer(env, as_json):
        return
    d = env.data
    console.print(f"{d['set']}: двійник на {d['with_twin']} з {d['pages']} стор. "
                  f"(розворот {d['spread']}, сусідній аркуш {d['pages_layout']}); "
                  f"певна пара в {d['paired_sure']} з {d['main_lines']} рядків записів "
                  f"({d['paired']:.0%})" + (" — сухий прогін" if d["dry_run"] else ""))
    _notes(env)


@app.command("side")
def side_cmd(
    name: str = typer.Option(..., "--set", metavar="НАБІР", help="ім'я набору"),
    side: str = typer.Option("left", "--side", help="left | right; порожньо — кадр цілим"),
    pages: str = typer.Option("", "--pages", help="кома-список сторінок; порожньо — усі"),
    dry_run: bool = typer.Option(False, "--dry-run", help="лише показати межу"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Сторінка розвороту: набір зводить одну сторінку кадру — та сама рука, удвічі дешевше."""
    from nyshporka import ops as O

    env = O.call("train.side", {"name": name, "side": side, "pages": pages, "dry_run": dry_run})
    if _answer(env, as_json):
        return
    d = env.data
    for pg, v in sorted(d["pages"].items()):
        console.print(f"  {pg}: {v['lines']} з {v['of']} рядків · корінець x={v['gutter']} "
                      f"(смуга {v['gap']} px)")
    console.print(f"{d['set']}: сторінка «{d['side'] or 'кадр цілим'}»"
                  + (" — сухий прогін" if d["dry_run"] else ""))
    _notes(env)


@app.command("roster")
def roster_cmd(
    name: str = typer.Option(..., "--set", metavar="НАБІР", help="ім'я набору"),
    file: str = typer.Option(..., "--from", help="JSON переліку осіб по сторінках"),
    dry_run: bool = typer.Option(False, "--dry-run", help="лише заміряти прив'язку"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Поіменний індекс сторінки (FamilySearch, Geneteka, покажчик): хто й скільки років —
    підказка арбітрам біля рядка й ворота імпорту."""
    from nyshporka import ops as O

    env = O.call("train.roster", {"name": name, "file": file, "dry_run": dry_run})
    if _answer(env, as_json):
        return
    d = env.data
    for p in d["per_page"]:
        console.print(f"  {p['page']}: осіб {p['persons']}, прив'язано {p['matched']} "
                      f"(рядків імені {p['name_lines']}), вік {p['ages']}"
                      + ("" if p["reliable"] else " · ворота не діють"))
    console.print(f"{d['set']}: прив'язано {d['matched']} з {d['persons']} осіб, вік {d['ages']} "
                  f"на {d['pages']} стор." + (" — сухий прогін" if d["dry_run"] else ""))
    _notes(env)


@app.command("export")
def export_cmd(
    name: str = typer.Option(..., "--set", metavar="НАБІР", help="ім'я набору"),
    pages: str = typer.Option("", "--pages", help="кома-список сторінок"),
    pages_per_file: int = typer.Option(3, "--pages-per-file", help="сторінок на файл"),
    only_missing: bool = typer.Option(False, "--only-missing", help="лише рядки без злиття"),
    drafts: str = typer.Option("", "--drafts", help="кома-список голосів"),
    out: str = typer.Option("", "--out", help="куди класти завдання"),
    no_sheets: bool = typer.Option(False, "--no-sheets", help="без аркушів із рамками"),
    no_hints: bool = typer.Option(False, "--no-hints",
                                  help="без стороннього прочитання (контроль для порівняння)"),
    procedure: str = typer.Option("arbiter", "--procedure",
                                  help="arbiter | crop-read (кожен рядок по кропу)"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Завдання арбітрам: голоси по сторінках + аркуші з рамками.

    Ріже по МЕЖАХ СТОРІНОК: розірваний між двома арбітрами аркуш дає два
    написання одного прізвища.
    """
    from nyshporka import ops as O

    env = O.call("train.export", {"name": name, "pages": pages,
                                  "pages_per_file": pages_per_file,
                                  "only_missing": only_missing, "drafts": drafts,
                                  "out": out, "no_sheets": no_sheets,
                                  "no_hints": no_hints, "procedure": procedure})
    if _answer(env, as_json):
        return
    d = env.data
    for f in d["files"]:
        console.print(f"  📄 {f}")
    console.print(f"{d['rows']} рядків на {len(d['pages'])} стор. → {len(d['files'])} файлів "
                  f"у {d['out']}")
    _notes(env)


@app.command("import")
def import_cmd(
    name: str = typer.Option(..., "--set", metavar="НАБІР", help="ім'я набору"),
    tasks: str = typer.Option("", "--tasks", help="тека з *.answer.json"),
    keep_old: bool = typer.Option(False, "--keep-old", help="попереднє злиття → merge_old"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Забрати відповіді арбітрів у злиття і прогнати ворота.

    Часткові файли законні. Понижене до low лишається видимим — у корпус не йде.
    """
    from nyshporka import ops as O

    env = O.call("train.import", {"name": name, "tasks": tasks, "keep_old": keep_old})
    if _answer(env, as_json):
        return
    d = env.data
    c = d["conf"]
    console.print(f"імпортовано {d['rows']} рядків із {d['files']} файлів "
                  f"(high {c['high']} · med {c['med']} · low {c['low']}); "
                  f"сторінки: {', '.join(d['pages'])}")
    _notes(env)


@app.command("gates")
def gates_cmd(
    name: str = typer.Option(..., "--set", metavar="НАБІР", help="ім'я набору"),
    suspects: bool = typer.Option(False, "--suspects", help="рядки на очі людині"),
    gt: bool = typer.Option(False, "--gt", help="якір ручних міток"),
    lower: bool = typer.Option(False, "--lower", help="підозрілі без опори → low і повторний "
                                                      "імпорт (людина їх свідомо не дивиться)"),
    dry_run: bool = typer.Option(False, "--dry-run", help="з --lower: лише порахувати"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Ворота окремо: підозрілі рядки злиття, якір ручних міток."""
    from nyshporka import ops as O

    env = O.call("train.gates", {"name": name, "suspects": suspects, "gt": gt,
                                 "lower": lower, "dry_run": dry_run})
    if _answer(env, as_json):
        return
    if lower:
        lw = env.data.get("lowered") or []
        console.print(f"у low {'було б ' if dry_run else ''}{len(lw)} рядків"
                      + (f": {', '.join(lw[:12])}{' …' if len(lw) > 12 else ''}" if lw else ""))
        if env.data.get("merge_conf"):
            mc = env.data["merge_conf"]
            console.print(f"злиття після імпорту: h{mc.get('high', 0)}/m{mc.get('med', 0)}/"
                          f"l{mc.get('low', 0)}")
    for s in env.data.get("suspects", [])[:60]:
        console.print(f"  ? {s['page']}:{s['idx']}  {s['text']}  [muted]{s['why']}[/muted]")
    for s in env.data.get("gt_shifted", []):
        console.print(f"  🔴 {s['page']}:{s['idx']} якір на {s['shift']:+d} | {s['draft']}")
    _notes(env)


@app.command("sheets")
def sheets_cmd(
    name: str = typer.Option(..., "--set", metavar="НАБІР", help="ім'я набору"),
    pages: str = typer.Option("", "--pages", help="кома-список сторінок"),
    out: str = typer.Option("", "--out", help="куди класти аркуші"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Аркуші сторінок із пронумерованими рамками рядків."""
    from nyshporka import ops as O

    env = O.call("train.sheets", {"name": name, "pages": pages, "out": out})
    if _answer(env, as_json):
        return
    for pg, files in env.data["pages"].items():
        console.print(f"  🗺 {pg}: {', '.join(files)}  "
                      f"[muted]{env.data['notes'].get(pg, '')}[/muted]")
    console.print(f"[muted]тека: {env.data['out']}[/muted]")
    _notes(env)


@app.command("view")
def view_cmd(
    mode: str = typer.Argument("strip", help="strip | zoom | ctx"),
    name: str = typer.Option(..., "--set", metavar="НАБІР", help="ім'я набору"),
    page: str = typer.Option(..., "--page", help="сторінка набору"),
    lines: str = typer.Option("", "--lines", help="strip: «6-10,15»"),
    line: int = typer.Option(0, "--line", help="zoom/ctx: індекс рядка"),
    frm: float = typer.Option(0.0, "--from", help="zoom: початок, частка ширини"),
    to: float = typer.Option(1.0, "--to", help="zoom: кінець, частка ширини"),
    k: float = typer.Option(1.0, "--k", help="кратність збільшення (zoom типово 4)"),
    pad: int = typer.Option(200, "--pad", help="ctx: поле навколо рамки"),
    out: str = typer.Option(..., "--out", help="куди записати PNG"),
) -> None:
    """Картинка кропів для ока: смужка кількох, зум на слово, рядок зі сторінки з полями."""
    from nyshporka import ops as O

    env = O.call("train.view", {"name": name, "page": page, "mode": mode, "lines": lines,
                                "line": line, "frm": frm, "to": to, "k": k, "pad": pad,
                                "out": out})
    if _answer(env, False):
        return
    console.print(f"{env.data['file']} {env.data['width']}×{env.data['height']} — "
                  f"{env.data['note']}")


@app.command("stats")
def stats_cmd(
    name: str = typer.Option(..., "--set", metavar="НАБІР", help="ім'я набору"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Поступ розмітки набору й CER голосу проти ручних міток.

    Число рядків «ok» — знаменник, без якого CER нічого не доводить.
    """
    from nyshporka import ops as O

    env = O.call("train.stats", {"name": name})
    if _answer(env, as_json):
        return
    d = env.data
    st = d["by_status"]
    console.print(f"розмічено {d['n_done']} з {d['n_total']} рядків на {d['n_pages']} стор. "
                  f"(ok {st.get('ok', 0)}, ? {st.get('unsure', 0)}, skip {st.get('skip', 0)}) · "
                  f"лишилось {d['n_left']}")
    if d["median_secs"]:
        console.print(f"темп: медіана {d['median_secs']} с/рядок · ще ~{d['eta_min']} хв")
    by_voice = d.get("cer_by_voice") or {}
    if by_voice:
        console.print(f"CER проти людини (ok-рядків {d['cer_lines']}):")
        for vid, v in by_voice.items():
            console.print(f"  {vid:<14} {v['cer']:.3f} на {v.get('lines', '?')} рядках"
                          + ("  ← злиття" if vid == "merge" else ""))
    elif d["cer_draft"] is not None:
        console.print(f"CER голосу проти людини: {d['cer_draft']:.3f} на {d['cer_lines']} рядках")
    _notes(env)


# ── корпус і трен ────────────────────────────────────────────────────────────
def _print_plan(d: dict) -> None:  # type: ignore[type-arg]
    for s in d["sources"]:
        console.print(f"  \\[{s['id']}] {s['n_unique']:6} рядків ×{s['rep']} = {s['rows']:6} "
                      f"батч-рядків  [muted]замовлено {s['share_ordered']}, фактично "
                      f"{s['share_actual'] * 100:.1f}%[/muted]")
        for n in s["notes"]:
            console.print(f"      [muted]{n}[/muted]")
    console.print(f"усього батч-рядків: {d['total_rows']} · holdout: "
                  f"{', '.join(d['holdout']) or '—'}")


@app.command("plan")
def plan_cmd(
    recipe: str = typer.Option("own", "--recipe", help="рецепт із recipes.yaml"),
    only: str = typer.Option("", "--only", help="лише ці джерела, через кому"),
    include_unsure: bool = typer.Option(False, "--include-unsure",
                                        help="брати й рядки з позначкою «непевно»"),
    seed: int = typer.Option(42, "--seed", help="зерно випадкового відбору"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Що піде в корпус: джерела, кратності, частки, алфавіт — без запису.

    Звіряти `rep`, не відсоток: частка перераховується в ціле число копій.
    """
    from nyshporka import ops as O

    env = O.call("train.plan", {"recipe": recipe, "only": only,
                                "include_unsure": include_unsure, "seed": seed})
    if _answer(env, as_json):
        return
    _print_plan(env.data)
    hist = env.data["hist"]
    console.print("літери: " + "  ".join(f"{c}:{v['n']}" for c, v in hist.items() if v["n"]))
    _notes(env)


@app.command("build")
def build_cmd(
    name: str = typer.Option(..., "--name", metavar="КОРПУС", help="ім'я корпусу"),
    recipe: str = typer.Option("own", "--recipe", help="рецепт із recipes.yaml"),
    only: str = typer.Option("", "--only", help="лише ці джерела, через кому"),
    include_unsure: bool = typer.Option(False, "--include-unsure",
                                        help="брати й рядки з позначкою «непевно»"),
    prune: bool = typer.Option(False, "--prune", help="прибрати кропи поза маніфестом"),
    force: bool = typer.Option(False, "--force", help="перезібрати наявний"),
    seed: int = typer.Option(42, "--seed", help="зерно випадкового відбору"),
    workers: int = typer.Option(8, "--workers", help="паралельних процесів"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Зібрати корпус: кропи, маніфести, corpus.json, tgz — один артефакт на всі шляхи."""
    from nyshporka import ops as O

    env = O.call("train.build", {"name": name, "recipe": recipe, "only": only,
                                 "include_unsure": include_unsure, "prune": prune,
                                 "force": force, "seed": seed, "workers": workers})
    if _answer(env, as_json):
        return
    d = env.data
    _print_plan(d["plan"])
    console.print(f"[bold]{d['name']}[/bold]: train {d['rows_train']} · val {d['rows_val']} "
                  f"· кропів {d['copied']} (збоїв {d['failed']}) → {d['tgz']}")
    _notes(env)


@app.command("start")
def start_cmd(
    corpus: str = typer.Option(..., "--corpus", metavar="КОРПУС",
                                help="корпус із `nysh train build`"),
    recipe: str = typer.Option("", "--recipe", help="порожньо — рецепт корпусу"),
    compute: str = typer.Option("auto", "--compute", help="auto | local | ssh | gpurunner"),
    host: str = typer.Option("", "--host", help="ssh: хост із nysh cloud hosts"),
    backend: str = typer.Option("", "--backend", help="gpurunner: modal | vast | kaggle …"),
    gpu: str = typer.Option("", "--gpu", help="бажана карта (gpurunner)"),
    epochs: int = typer.Option(0, "--epochs", help="перекрити число епох"),
    params: str = typer.Option("", "-p", "--params", help="перекриття: lr=1e-4,batch=32"),
    smoke: bool = typer.Option(False, "--smoke", help="одна коротка епоха — перевірити конвеєр"),
    base: str = typer.Option("", "--base", help="базові ваги: id репозиторію HF або шлях до .pt"),
    dry_run: bool = typer.Option(False, "--dry-run", help="лише план"),
    yes: bool = typer.Option(False, "--yes", help="запустити без підтвердження"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Запустити трен за корпусом. План друкується завжди; старт — з `--yes`.

    Локальна карта, свій сервер по SSH або gpurunner — той самий params.json.
    """
    from nyshporka import ops as O

    p = params
    if epochs:
        p = f"epochs={epochs}" + (f",{p}" if p else "")
    env = O.call("train.start", {"corpus": corpus, "recipe": recipe, "compute": compute,
                                 "host": host, "backend": backend, "gpu": gpu, "params": p,
                                 "smoke": smoke, "base": base, "dry_run": dry_run, "yes": yes})
    if _answer(env, as_json):
        return
    d = env.data
    pl = d["plan"]
    console.print(f"прогін [bold]{d['run_id']}[/bold] · {d['compute']}"
                  + (f" · {pl['gpu']}" if pl.get("gpu") else ""))
    console.print(f"оцінка: ~{pl['hours']:.1f} год" + (f" · ~${pl['usd']:.2f}" if pl["usd"] else ""))
    for n in pl["notes"]:
        console.print(f"  [muted]{n}[/muted]")
    console.print("  [muted]" + " ".join(pl["command"]) + "[/muted]")
    if d["started"]:
        console.print("[bold]запущено[/bold] — стежити: nysh train status")
    _notes(env)


@app.command("status")
def status_cmd(
    run: str = typer.Argument("", help="прогін; порожньо — останній"),
    show_all: bool = typer.Option(False, "--all", help="усі прогони"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Пульс прогону з диска: жива карта, епоха, чекпойнти, підсумок."""
    from nyshporka import ops as O

    env = O.call("train.status", {"run": run, "all": show_all})
    if _answer(env, as_json):
        return
    if show_all:
        for r in env.data["runs"]:
            console.print(f"  {r['run_id']}  [muted]{r['phase']} · {r['updated']}[/muted]")
        return
    st, pu = env.data["state"], env.data["pulse"]
    mark = "✅" if pu["finished"] else ("🟢" if pu["alive"] else "⏸")
    console.print(f"{mark} {st['run_id']} · {st['phase']} · епоха {pu['epoch']}/{pu['epochs']} "
                  f"· чекпойнтів {pu['ckpts']}")
    if pu["note"]:
        console.print(f"  [muted]{pu['note']}[/muted]")
    _notes(env)


@app.command("fetch")
def fetch_cmd(
    run: str = typer.Argument("", help="прогін; порожньо — останній"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Забрати ваги з машини, де йшов трен (для ssh і gpurunner)."""
    from nyshporka import ops as O

    env = O.call("train.fetch", {"run": run})
    if _answer(env, as_json):
        return
    console.print(f"{env.data['out']}: чекпойнтів {env.data['ckpts']}, "
                  f"підсумок {'є' if env.data['summary'] else 'немає'}")
    _notes(env)


@app.command("stop")
def stop_cmd(
    run: str = typer.Argument("", help="прогін; порожньо — останній"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Зупинити прогін: локальний процес або оренду (vast тарифікує до cancel)."""
    from nyshporka import ops as O

    env = O.call("train.stop", {"run": run})
    if _answer(env, as_json):
        return
    console.print(f"{env.data['run_id']}: {env.data['phase']}")


@app.command("eval")
def eval_cmd(
    run: str = typer.Argument("", help="прогін; порожньо — останній"),
    sets: str = typer.Option("", "--sets", help="holdout-набори через кому"),
    models: str = typer.Option("", "--models", help="чинні моделі для порівняння"),
    also: str = typer.Option("", "--also", help="інші файли ваг через кому"),
    thresh: int = typer.Option(80, "--thresh", help="поріг схожості для recall назв"),
    mode: str = typer.Option("strip", "--mode", help="strip | loose"),
    device: str = typer.Option("cuda:0", "--device", help="пристрій: cuda:0 або cpu"),
    refresh: bool = typer.Option(False, "--refresh", help="ігнорувати кеш прогнозів"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Обрати епоху по holdout: recall назв і CER усіх чекпойнтів одним прогоном.

    Епоху обирає holdout, не val трену: val узято з тих самих справ, що й train.
    """
    from nyshporka import ops as O

    env = O.call("train.eval", {"run": run, "sets": sets, "models": models, "also": also,
                                "thresh": thresh, "mode": mode, "device": device,
                                "refresh": refresh})
    if _answer(env, as_json):
        return
    d = env.data
    console.print(f"{'модель':>10} | {'recall':>7} {'дослівно':>9} {'CER':>6}")
    for lb in sorted(d["labels"], key=lambda x: -d["micro"][x]["recall"]):
        m = d["micro"][lb]
        console.print(f"{lb:>10} | {m['recall'] * 100:6.1f}% {m['exact'] * 100:8.1f}% "
                      f"{m['cer'] * 100:5.1f}%")
    den = d["denominators"]
    console.print("знаменники: " + "  ".join(
        f"{s}={v['n_ok']}р/{v['n_names']}назв" for s, v in den.items()))
    console.print(f"переможець за recall: [bold]{d['winner_recall']}[/bold]")
    _notes(env)


@app.command("promote")
def promote_cmd(
    run: str = typer.Argument(..., help="прогін"),
    as_name: str = typer.Option(..., "--as", metavar="ІМ'Я", help="pysar_cyr_v18.pt"),
    why: str = typer.Option(..., "--why", help="чим краща і на чому виміряно"),
    epoch: int = typer.Option(-1, "--epoch", help="номер епохи; типово — переможець за recall"),
    label: str = typer.Option("", "--label", help="або мітка: best | epNN"),
    force: bool = typer.Option(False, "--force",
                               help="без заміру на holdout або поверх наявного файла"),
    license_: str = typer.Option("", "--license",
                                 help="ліцензія в картці; типово CC BY-NC-SA 4.0, від ваг "
                                      "під CC BY-SA 4.0 — CC BY-SA 4.0 (ShareAlike)"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Зробити чекпойнт бойовою моделлю: копія у data/spotter/models, картка, PRODUCTION.json."""
    from nyshporka import ops as O

    env = O.call("train.promote", {"run": run, "as_name": as_name, "why": why, "epoch": epoch,
                                   "label": label, "force": force, "license": license_})
    if _answer(env, as_json):
        return
    console.print(f"🏆 {env.data['model']}  [muted]{env.data['production']}[/muted]")
    _notes(env)


@app.command("from-notes")
def from_notes_cmd(
    case: str = typer.Argument(..., help="справа, чиї звірені оком рядки взяти"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Набір із звірених оком рядків нотатника справи: кроп ↔ звірене.

    Корпус бере такі набори окремим джерелом `notes` (рецепт, `nysh train plan`).
    """
    from nyshporka import ops as O

    env = O.call("train.from_notes", {"case": case})
    if _answer(env, as_json):
        return
    d = env.data
    console.print(f"набір [bold]{d['set']}[/bold]: звірених рядків {d['readings']}, "
                  f"з рамкою {d['with_box']}, вирізано {d['cut']}, нових міток {d['marked']}, "
                  f"без полігона {len(d['no_poly'])}, непевних (unsure) {len(d['low'])}")
    _notes(env)


@app.command("from-pool")
def from_pool_cmd(
    since: int = typer.Option(-1, "--since", help="id пулу, після якого брати; "
                                                  "типово — з курсора наборів"),
    base: str = typer.Option("", "--base", help="інша домівка пулу"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Набори з рядків, поширених іншими в Супрягу. Лише для власника проєкту."""
    from nyshporka import ops as O

    env = O.call("train.from_pool", {"since": since, "base": base})
    if _answer(env, as_json):
        return
    d = env.data
    console.print(f"з пулу записів {d['rows']}, вирізано {d['cut']}, нових міток {d['marked']}")
    for name, s in d["sets"].items():
        console.print(f"  {name}: {s['rows']} (нових {s['new']}), курсор {s['cursor']}")
    _notes(env)
