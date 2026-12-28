r"""`nysh cases` — центральний реєстр справ: збірка, фільтри, картка, зведення."""
from __future__ import annotations

import json as _json
from pathlib import Path
from typing import Any

import typer
from rich.console import JustifyMethod
from rich.table import Table

from nyshporka import brand
from nyshporka.cases import db
from nyshporka.fonds import registry as _fonds

app = typer.Typer(help="Реєстр справ: що є, що декодовано, що прошукано, що бачило око.")
# Поза терміналом (пайп, лог, виклик з агента) Rich припускає 80 колонок і стискає
# праву частину таблиці — а саме там стан обробки, заради якого реєстр і потрібен.
console = brand.console()

_HTR_MARK = {"none": "—", "partial": "◐", "pysar": "П", "diak": "Д",
             "skryba": "С", "both": "П+Д"}
_FUZZY_MARK = {"none": "—", "scanned": "скан", "swept": "прочесано", "reviewed": "розібрано"}


def _warn_stale() -> None:
    """Попередити, якщо реєстр відстав від джерел.

    Друкуємо перед відповіддю, а не після: застарілий зріз читається як факт
    («декоду немає»), і побачити застереження треба до того, як число піде в
    рішення. Мовчазна відповідь на старих даних — те саме, що мовчазний нуль
    у пошуку.
    """
    try:
        st = db.staleness()
    except Exception:
        return
    if not st.get("stale"):
        return
    console.print(f"[warn]⚠ реєстр застарів[/warn] "
                  f"({'; '.join(st['reasons'][:3])}) — [bold]nysh cases build[/bold]")


def print_store_debt(res: dict[str, Any]) -> None:
    """🔴 Прочитане, якого пошук не бачить (`db.store_debt`): нуль по цих справах хибний.

    Друкується після КОЖНОЇ збірки реєстру — а її роблять після кожної дії, тож
    борг стору не може лишатись непоміченим тижнями, як цілий опис у жовтні 2026."""
    print_owners(res.get("owners") or {})
    debt = res.get("store_debt") or {}
    if debt.get("restamped"):
        console.print(f"[muted]стор пошуку: змінилась лише мета {debt['restamped']} прогонів — "
                      f"штамп поновлено без перечитування тексту[/muted]")
    if not debt.get("runs"):
        return
    ex = ", ".join(debt.get("examples") or [])
    stale = int(debt.get("stale") or 0)
    how = f", з них зі зміненим текстом {stale}" if stale else ""
    console.print(f"[err]🔴 поза стором пошуку: {debt['runs']} прогонів у {debt['cases']} "
                  f"справах{how} — їхнього тексту пошук не бачить, нуль по них хибний "
                  f"(найбільше: {ex}). Догнати: nysh text index[/err]")


def print_owners(h: dict[str, Any]) -> None:
    """🔴 Облік власників кадрів (`cases.owners.health`): стор розійшовся з обліком,
    журнали обіцяють прогони, яких немає, пари «справа + справа»."""
    if not h:
        return
    if h.get("error"):
        # Облік власників не зібрався — тоді й дедуплікація плівок у пошуку вимкнена.
        console.print(f"[err]🔴 облік власників кадрів не зібрався: {h['error']} — пошук може "
                      f"давати хіти плівок двічі. Подробиці: nysh cases owners --audit[/err]")
        return
    if h.get("reels_unreadable"):
        # облік іде так, ніби декларацій немає: дзеркала й покриття не діють
        console.print(f"[err]🔴 декларації плівок (reels.json) не читаються, облік іде без "
                      f"них: {h['reels_unreadable']}[/err]")
    if h.get("o_stale"):
        ex = ", ".join(h.get("o_stale_examples") or [])
        console.print(f"[err]🔴 прогони плівок у сторі не відповідають власникам кадрів: "
                      f"{h['o_stale']} (напр. {ex}) — хіт може йти двічі. "
                      f"Догнати: nysh text index[/err]")
    if h.get("journal_runs_missing"):
        ex = ", ".join(h.get("journal_runs_missing_examples") or [])
        console.print(f"[err]🔴 журнали розбивки й склейки обіцяють прогони, яких на диску "
                      f"немає: {h['journal_runs_missing']} (напр. {ex}) — "
                      f"nysh cases owners --audit[/err]")
    if h.get("journal_runs_missing_quiet"):
        console.print(f"[muted]журнали розбивки згадують {h['journal_runs_missing_quiet']} "
                      f"прибраних прогонів плівок — кадри їхньої решти читають інші "
                      f"(аудит), утрати тексту немає[/muted]")
    if h.get("audit") in ("stale", "none"):
        when = f" (останній — {h['audit_at'][:16]})" if h.get("audit_at") else ""
        what = ("аудиту власників кадрів ще не було" if h["audit"] == "none" else
                f"аудит власників кадрів про іншу епоху{when}: відтоді змінився набір "
                f"прогонів плівок чи заяв кадрів")
        console.print(f"[err]🔴 {what} — дублів і тексту без живого читання не видно. "
                      f"nysh cases owners --audit[/err]")
    baza = int(h.get("sprava_starsha_baza") or 0)
    if h.get("sprava_starsha"):
        ex = "; ".join(h.get("sprava_starsha_pryklady") or [])
        ponad = (f" понад базу ({str(h.get('sprava_starsha_baza_at') or '')[:10]}, "
                 f"прийнято {baza} пар)" if baza else "")
        console.print(f"[err]🔴 новіше читання плівки сховане під старшим читанням справи"
                      f"{ponad}: {h['sprava_starsha']} стор. у {h.get('sprava_starsha_pary', 0)} "
                      f"парах (напр. {ex}) — пошук бачить старший текст. Освіжити: "
                      f"nysh cases refresh (план), тоді nysh cases refresh --apply[/err]")
    elif baza:
        console.print(f"[muted]новіше читання плівки під старшим читанням справи: {baza} пар "
                      f"прийнято базою ({str(h.get('sprava_starsha_baza_at') or '')[:10]}) — "
                      f"нових немає[/muted]")
    if h.get("sprava_sprava_pairs"):
        console.print(f"[err]🔴 дві справи на тих самих кадрах: {h['sprava_sprava_pairs']} пар — "
                      f"хіт іде двічі під двома шифрами; вирішує людина "
                      f"(nysh cases owners --audit)[/err]")
    if h.get("baseline_at"):
        # база прийнята: червоний — лише приріст понад неї
        if h.get("dva_plius_new") or h.get("zhodnoho_new"):
            console.print(f"[err]🔴 аудит власників понад базу ({h['baseline_at'][:10]}): дублів "
                          f"(кадр, родина) +{h.get('dva_plius_new', 0)} (усього "
                          f"{h.get('dva_plius', 0)}), тексту без живого читання "
                          f"+{h.get('zhodnoho_new', 0)} (усього {h.get('zhodnoho_tekst_ye', 0)}) "
                          f"— nysh cases owners --audit[/err]")
    elif h.get("dva_plius") or h.get("zhodnoho_tekst_ye"):
        console.print(f"[warn]⚠ з останнього аудиту власників: дублів (кадр, родина) "
                      f"{h.get('dva_plius', 0)}, тексту без живого читання "
                      f"{h.get('zhodnoho_tekst_ye', 0)}; бази немає — прийняти це як відомий "
                      f"стан: nysh cases owners --audit --baseline[/warn]")
    if h.get("chytach_poza_tablytsi"):
        console.print(f"[muted]читач поза таблицею align (кадр, родина): "
                      f"{h['chytach_poza_tablytsi']} — сторінку частини сховано, яка сторінка "
                      f"читача несе кадр, не зіставлено[/muted]")
    if h.get("gap_new"):
        ex = ", ".join(h.get("gap_new_examples") or [])
        console.print(f"[err]🔴 нові пари з іншої зйомки без декларації: {h['gap_new']} "
                      f"(котушка ↔ справа, напр. {ex}) — шифра проміжку веде до читання "
                      f"справи деінде, кадри можуть шукатись двічі. nysh cases owners "
                      f"--audit, рішення — --declare[/err]")
    if h.get("legacy_superseded"):
        ex = ", ".join(h.get("legacy_superseded_examples") or [])
        console.print(f"[warn]⚠ застарілий superseded на {h['legacy_superseded']} прогонах "
                      f"плівок (напр. {ex}) — перехід: nysh cases owners --audit → --declare → "
                      f"--sync --all[/warn]")
    if h.get("legacy_held"):
        console.print(f"[muted]superseded утримано свідомо на {h['legacy_held']} прогонах "
                      f"плівок ({_held_why(h.get('legacy_held_why') or {})}) — зняття дало б "
                      f"дубль у пошуку; --sync їх не чіпає[/muted]")


#: причини утримання `--sync` людською мовою
_HELD_WHY = {"held_gap": "шифра проміжку веде до читання справи деінде",
             "held_same_key": "той самий ключ читано в іншій теці"}


def _held_why(why: dict[str, int]) -> str:
    return "; ".join(f"{_HELD_WHY.get(k, k)} — {v}" for k, v in sorted(why.items()))


def _place(row: dict[str, Any]) -> str:
    """Місце для списку: розібране, а якщо розбору не вийшло — сире, з міткою `?`.

    Мітка потрібна, бо порожня клітинка читалась би як «місце невідоме», хоч воно
    записане — просто в формі, якої парсер не знає.
    """
    sett, uezd = row.get("settlement") or "", row.get("uezd") or ""
    if sett and uezd:
        return f"{sett} · {uezd[:9]}"
    if sett or uezd:
        return sett or f"{uezd} пов."
    raw = (row.get("place_raw") or "").strip()
    return f"[muted]?[/muted] {raw}" if raw else ""


def _years(row: dict[str, Any]) -> str:
    yf, yt = row.get("year_from"), row.get("year_to")
    if yf and yt and yf != yt:
        return f"{yf}–{yt}"
    return str(yf or yt or "")


@app.command("build")
def cmd_build(
    rescan: bool = typer.Option(True, "--rescan/--no-rescan",
                                help="Повна збірка (типово, як і `nysh cases build`): "
                                     "опис справ на диску, тоді реєстр. Прапорець лишено "
                                     "для сумісності — збірка завжди повна"),
) -> None:
    """Зібрати реєстр у `data/derived/case_index.sqlite`.

    🔴 Через `db.rebuild` — ту саму чергу, що й `nysh cases build`: одночасні
    запити кількох сесій зливаються в одну збірку (09.12.2026: два виклики цієї
    команди з різницею 37 с і `nysh cases build` ішли разом по ~5 хв, бо цей
    виклик бив у `build_index` напряму, повз чергу й замок)."""
    from nyshporka.library import renamed_report

    res = db.rebuild()
    if res.get("coalesced"):
        console.print("[muted]реєстр зібрав інший процес уже після цього запиту — "
                      "своєї збірки не запускали[/muted]")
    elif res.get("entries"):
        console.print(f"[muted]бібліотеку перебудовано: {res['entries']} справ[/muted]")
    for line in renamed_report():
        console.print(f"[warn]{line}[/warn]")
    from nyshporka.cases import opys_numbering as ON

    try:
        keys = [str(r.get("key") or "") for r in db.query_rows()]
    except FileNotFoundError:      # реєстр зібрав інший процес, а файла ще немає
        keys = []
    for line in ON.build_report(keys):
        console.print(f"[warn]{line}[/warn]")
    tail = (f" · свідомо нічиїх: {res['decided']}" if res.get("decided") else "")
    bad = res.get("unreadable") or []
    mark = "⚠" if bad else "✅"
    from nyshporka.utils.plural import plural

    word = plural(int(res["cases"] or 0), "справа", "справи", "справ")
    console.print(f"{mark} реєстр: [bold]{res['cases']}[/bold] {word} · "
                  f"нерозв'язаних прогонів: {res['orphans']}{tail} · {res['path']}")
    print_store_debt(res)
    if bad:
        # 🔴 Аудит 29.09.2026: битий файл шару раніше зникав мовчки, і реєстр
        # казав «пошуку не було» там, де він був. Кажемо вголос і поіменно.
        console.print(f"[warn]⚠ реєстр НЕПОВНИЙ: не прочитано файлів — {len(bad)}. "
                      f"Справи з них стоять як необроблені.[/warn]")
        for b in bad[:10]:
            console.print(f"   [warn]·[/warn] {b.get('path')} — {b.get('why')}")
        if len(bad) > 10:
            console.print(f"   [muted]… і ще {len(bad) - 10}[/muted]")


@app.command("list")
def cmd_list(
    q: str = typer.Option("", "--q", help="Підрядок: шифра, назва, місце, шлях"),
    repo: str = typer.Option("", "--repo", help="Архів: DAHMO / DAVO / ANRM …"),
    state: str = typer.Option("", "--state", help="ordered | archived | partial | on_disk"),
    htr: str = typer.Option("", "--htr", help="none | partial | pysar | diak | both"),
    fuzzy: str = typer.Option("", "--fuzzy", help="none | scanned | swept | reviewed"),
    year: str = typer.Option("", "--year", help="Рік або діапазон: 1846 / 1840-1860"),
    place: str = typer.Option("", "--place", help="Будь-яке місце: село, повіт, губернія"),
    uezd: str = typer.Option("", "--uezd", help="Повіт: Ольгопільський / Olgopol"),
    settlement: str = typer.Option("", "--settlement", "--село",
                                   help="Поселення: М'ястківка / Miastkowka"),
    doc: str = typer.Option("", "--doc", help="Тип: метричні / сповідн / ревіз …"),
    verdict: str = typer.Option("", "--verdict", help="no_clan | clan_found | recheck"),
    curated: bool = typer.Option(False, "--curated", help="Лише курована черга"),
    kind: str = typer.Option("", "--kind",
                             help="case | bundle | unfiled (матеріал без шифри)"),
    limit: int = typer.Option(60, "--limit", help="0 — без обмеження"),
    as_json: bool = typer.Option(False, "--json", help="Машинний вивід"),
) -> None:
    """Перелік справ за фільтрами."""
    if not as_json:
        _warn_stale()
    rows = db.query_rows(q=q, repo=repo, state=state, htr=htr, fuzzy=fuzzy, year=year,
                         place=place, doc=doc, verdict=verdict, curated=curated,
                         kind=kind, uezd=uezd, settlement=settlement, limit=limit)
    if as_json:
        typer.echo(_json.dumps(rows, ensure_ascii=False, indent=1))
        return
    if not rows:
        console.print("[warn]нічого не знайшлось за цими фільтрами[/warn]")
        return
    t = Table(show_lines=False, header_style="bold")
    # Ширини фіксовані, `no_wrap`: без цього довга назва справи розсипає рядок на
    # шість візуальних, і таблиця на 60 рядків перестає читатись.
    widths = {"шифра": 22, "назва": 38, "роки": 9, "місце": 18, "кадрів": 6,
              "HTR": 7, "стор.": 6, "пошук": 12, "канон": 5, "око": 4}
    for col, w in widths.items():
        t.add_column(col, max_width=w, no_wrap=True, overflow="ellipsis",
                     justify="right" if col in ("кадрів", "стор.", "канон", "око") else "left")
    for r in rows:
        cov = r.get("htr_coverage") or 0
        pages = str(r.get("htr_pages_max") or "")
        if r.get("htr_stage") == "partial" and pages:
            pages = f"[warn]{pages}[/warn]"
        # У матеріалу без шифри назви нема за визначенням — показуємо шлях,
        # інакше рядок порожній і незрозуміло, про яку теку йдеться.
        name = r.get("title") or ""
        if not name and r.get("kind") != "case":
            name = r.get("path") or ""
        t.add_row(
            r.get("shifra") or r.get("key"),
            name or "[muted]без назви[/muted]",
            _years(r), _place(r),
            str(r.get("frames") or 0),
            _HTR_MARK.get(r.get("htr_stage") or "none", "?")
            + (f" {cov:.0%}" if 0 < cov < 0.95 else ""),
            pages,
            _FUZZY_MARK.get(r.get("fuzzy_stage") or "none", "?")
            + (f" {r.get('fuzzy_hits')}" if r.get("fuzzy_hits") else ""),
            str(r.get("canon_facts") or ""),
            str(r.get("pages_noted") or ""),
        )
    console.print(t)
    console.print(f"[muted]показано {len(rows)}[/muted]")


def _canon_key(case: str) -> str:
    """Канонічний ключ шифри чи ключа, написаних будь-яким письмом; «» — не шифра."""
    from nyshporka.pagestore import resolve_case

    try:
        return resolve_case(case).key
    except Exception:  # підрядок назви, а не шифра
        return ""


@app.command("show")
def cmd_show(
    case: str = typer.Argument(..., help="Шифра, ключ або підрядок назви"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Картка справи: усі шари обробки разом."""
    if not as_json:
        _warn_stale()
    rows = db.query_rows(q=case, limit=0)
    exact = [r for r in rows if case.strip() in (r.get("key"), r.get("shifra"))]
    if not exact:
        # Ключ у реєстрі канонічний (`5dop`), а людина пише, як архів (`5доп`):
        # підрядок тоді не збігається, тож шифру зводимо через той самий розбір.
        key = _canon_key(case)
        if key:
            exact = db.query_rows(q=key, limit=0)
            exact = [r for r in exact if r.get("key") == key]
    rows = exact or rows
    if not rows:
        console.print(f"[warn]не знайшов справу: {case}[/warn]")
        raise typer.Exit(1)
    if len(rows) > 1 and not exact:
        console.print(f"[warn]знайшлось {len(rows)}, показую першу:[/warn] "
                      + ", ".join(r.get("shifra") or "" for r in rows[:6]))
    r = rows[0]
    if as_json:
        typer.echo(_json.dumps(r, ensure_ascii=False, indent=1))
        return
    console.print(f"[bold]{r.get('shifra')}[/bold] · {r.get('title') or 'без назви'}")
    console.print(f"  роки: {_years(r) or '—'} · тип: {r.get('doc_type') or '—'}")
    geo = " · ".join(x for x in (
        ", ".join(r.get("settlements") or []),
        ", ".join(f"{u} пов." for u in (r.get("uezds") or [])),
        f"{r.get('guberniya')} губ." if r.get("guberniya") else "",
        f"[muted]{r.get('place_id')}[/muted]" if r.get("place_id") else "") if x)
    console.print(f"  місце: {geo or '—'}")
    if r.get("place_raw") and (r.get("place_raw") or "").strip() != geo:
        console.print(f"         [muted]як записано: {r.get('place_raw')}[/muted]")
    console.print(f"  диск: {r.get('state')} · кадрів {r.get('frames')} · {r.get('path') or '—'}")
    if r.get("extra_paths"):
        console.print(f"        + {len(r['extra_paths'])} додаткових тек")
    if r.get("state") == "archived":
        # rich-розмітку не пускаємо: у команді відновлення бувають `[`
        console.print("  кадри на копії: " + (r.get("archived_to")
                      or "[err]куди знято — не записано[/err]"), markup=not r.get("archived_to"))
    voices = []
    for voice, label in (("pysar", "Писар"), ("diak", "Дяк"), ("skryba", "Скриба")):
        if r.get(f"htr_{voice}"):
            voices.append(f"{label} {r.get(f'htr_{voice}_model')} "
                          f"({r.get(f'htr_{voice}_pages')} стор.)")
    console.print(f"  HTR: {'; '.join(voices) if voices else '—'}")
    if r.get("htr_runs"):
        cov = r.get("htr_coverage") or 0
        console.print(f"       покриття {cov:.0%} · прогони: {', '.join(r['htr_runs'])}")
    if r.get("fuzzy_scanned"):
        console.print(f"  пошук роду: {r.get('fuzzy_scanned')} ({r.get('fuzzy_model')}) · "
                      f"кандидатів {r.get('fuzzy_hits')}, розібрано {r.get('fuzzy_reviewed')}"
                      + (" · прочесано суцільно" if r.get("fuzzy_swept") else ""))
    else:
        console.print("  пошук роду: —")
    console.print(f"  канон: фактів {r.get('canon_facts')}, осіб {r.get('canon_persons')}, "
                  f"аркушів {r.get('canon_scans')}"
                  + (f" · {r.get('canon_source_id')}" if r.get("canon_source_id") else ""))
    console.print(f"  око: сторінок у сховищі {r.get('pages_noted')} "
                  f"(повних {r.get('pages_full')})")
    if r.get("verdict"):
        console.print(f"  вердикт: {r.get('verdict')} — {r.get('verdict_note') or ''}")
    if r.get("why"):
        console.print(f"  нащо: {r.get('why')}")


@app.command("orphans")
def cmd_orphans(as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)")) -> None:
    """Прогони, які не прив'язались до жодної справи (їх декод «нічий»)."""
    rows = db.orphan_runs()
    if as_json:
        typer.echo(_json.dumps(rows, ensure_ascii=False, indent=1))
        return
    # 🔴 «Нема до чого прив'язати» — теж рішення людини, і воно мусить виглядати
    # інакше за «ще не розібрались»: доти єдиний прогін зі свідомим `key: null`
    # (проба моделі по справі, якої немає ні на диску, ні в бібліотеці) лежав у
    # тому самому списку, тож нуль тут був недосяжний — а саме нуль і є приймачем.
    decided = [r for r in rows if (r.get("resolved_by") or "") == "override"]
    unresolved = [r for r in rows if (r.get("resolved_by") or "") != "override"]

    def _table(items: list[dict[str, Any]]) -> Table:
        t = Table(header_style="bold")
        for col in ("прогін", "сторінок", "модель", "звідки", "case_dir у меті"):
            t.add_column(col, overflow="fold",
                         justify="right" if col == "сторінок" else "left")
        for r in items:
            t.add_row(r["run"], str(r["pages"] or ""), r["model"] or "",
                      r["source"] or "", r["case_dir"] or "[muted]—[/muted]")
        return t

    if unresolved:
        console.print(_table(unresolved))
        console.print(f"[warn]нічиїх прогонів: {len(unresolved)}[/warn] — "
                      "прив'язати вручну можна у data/cases/overrides.json")
    else:
        console.print("✅ нерозв'язаних прогонів немає")
    if decided:
        console.print(f"\n[muted]свідомо нічиї (рішення людини у overrides, `key: null`): "
                      f"{len(decided)}[/muted]")
        for r in decided:
            console.print(f"  [muted]{r['run']} · {r['pages'] or 0} стор. — "
                          f"{r.get('note') or 'без пояснення'}[/muted]")


def _n(v: int) -> str:
    """Число з нерозривним пробілом між тисячами."""
    return f"{v:,}".replace(",", " ")


def _chars(v: int) -> str:
    """Обсяг тексту: мільйони на око, точне число лишається в `--json`."""
    if v >= 1_000_000:
        return f"{v / 1_000_000:.1f} млн"
    if v >= 10_000:
        return f"{v / 1000:.0f} тис."
    return _n(v)


def _pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.1f}%" if whole else "—"


def _ratio(part: int, whole: int) -> str:
    return f"{part / whole:.2f}" if whole else "—"


def _print_voices(s: dict[str, Any]) -> None:
    """Розріз за голосами й скільки справ читав лише один із них.

    🔴 Окремим блоком, а не колонкою в таблиці архівів: голоси не діляться між
    справами так, як діляться кадри. Ансамбль `Писар+Дяк` — один прогін, чиї
    сторінки належать обом голосам, тож стовпчик у спільній таблиці не сходився
    б із підсумком і читався б як помилка обліку.
    """
    voices = [v for v in (s.get("voices") or []) if v.get("cases")]
    if not voices:
        return
    tv = Table(header_style="bold", title="За голосами (участь у прогоні)")
    cols: tuple[tuple[str, JustifyMethod], ...] = (
        ("голос", "left"), ("справ", "right"),
        ("сторінок", "right"), ("тексту", "right"))
    for col, just in cols:
        tv.add_column(col, justify=just)
    for v in voices:
        tv.add_row(v["label"], str(v["cases"]), _n(v["pages"]), _chars(v["chars"]))
    console.print(tv)
    mix = {int(r["voices"]): r for r in (s.get("voice_mix") or [])}
    if mix:
        word = {1: "одним", 2: "двома", 3: "трьома"}
        console.print("  голосів на справу — " + " · ".join(
            f"{word.get(k, k)}: {mix[k]['n']} ({_n(mix[k]['pages'])} стор.)"
            for k in sorted(mix)))
    one = mix.get(1)
    if one and one["n"]:
        console.print(f"  [warn]одноголосих справ: {one['n']} ({_n(one['pages'])} стор.)"
                      f" — другого рушія по них не було, тож нуль по такій справі"
                      f" ще нічого не означає[/warn]")


@app.command("stats")
def cmd_stats(as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)")) -> None:
    """Зведення: скільки завантажено, декодовано, прошукано, переглянуто."""
    s = db.stats()
    if as_json:
        typer.echo(_json.dumps(s, ensure_ascii=False, indent=1))
        return
    meta = db.index_meta()
    console.print(f"[bold]Реєстр справ[/bold] · зібрано {meta.get('built', '?')}")
    _warn_stale()
    console.print(f"  справ: {s['cases']} · кадрів на диску: {s['frames']:,}"
                  .replace(",", " "))
    console.print(f"  замовлено (картка без кадрів): {s['ordered']} · "
                  f"архівовано (кадри на копії): {s.get('archived', 0)} · "
                  f"декод обірвано: {s['partial']}")
    console.print(f"  без декоду: {s['htr_none']} справ / "
                  f"{s['htr_frames_left']:,} кадрів".replace(",", " "))
    # 🔴 Три рядки замість колишнього одного «декодовано сторінок». Одна цифра
    # тут відповідала на три різні питання одразу і в двох випадках із трьох
    # брехала: 199 тисяч кадрів — це 372 тисячі сторінко-декодів роботи рушіїв
    # і 348 мільйонів символів матеріалу, і жодне з чисел не виводиться з решти.
    console.print(f"  прочитано кадрів: {_n(s['htr_pages'])}"
                  f" · тексту: {_chars(s['htr_chars'])}"
                  f" · рядків: {_chars(s['htr_lines'])}")
    if s.get("htr_pages_all"):
        console.print(f"  [muted]роботи рушіїв: {_n(s['htr_pages_all'])} сторінко-декодів"
                      f" ({_ratio(s['htr_pages_all'], s['htr_pages'])} голосу на кадр)"
                      f" · {_chars(s['htr_chars_all'])}[/muted]")
    if s.get("htr_blank"):
        console.print(f"  [muted]рушій не дав нічого: {_n(s['htr_blank'])} стор."
                      f" ({_pct(s['htr_blank'], s['htr_pages'])})[/muted]")
    console.print(f"  без пошуку роду: {s['fuzzy_none']} справ · "
                  f"кандидатів чекає ока: {s['fuzzy_hits_open']}")
    console.print(f"  цитує канон: {s['canon_cases']} справ · "
                  f"сторінки заносив око: {s['eye_cases']}")
    if s.get("unfiled"):
        console.print(f"  [warn]без шифри справи: {s['unfiled']} тек / "
                      f"{s['unfiled_frames']:,} кадрів[/warn]".replace(",", " ")
                      + "  (nysh cases list --kind unfiled)")
    if s.get("bundles"):
        console.print(f"  збірки (не справи): {s['bundles']} · "
                      f"кадрів {s['bundle_frames']:,} · "
                      f"декодовано {s['bundle_pages']:,}".replace(",", " "))
    if s.get("orphan_runs"):
        console.print(f"  [warn]прогонів без справи: {s['orphan_runs']} "
                      f"({s['orphan_pages']:,} стор.)[/warn]".replace(",", " "))
    if s.get("decided_none_runs"):
        console.print(f"  [muted]свідомо нічиї (рішення людини): "
                      f"{s['decided_none_runs']}[/muted]")
    console.print(f"  географія: повіт розібрано у {s['geo_uezd']}, "
                  f"поселення у {s['geo_settlement']}, прив'язано до канону "
                  f"{s['geo_place_id']}"
                  + (f" · [warn]не розібрано: {s['geo_unparsed']}[/warn]"
                     if s.get("geo_unparsed") else "")
                  + f" · без місця взагалі: {s['geo_empty']}")
    if s.get("by_uezd"):
        tu = Table(header_style="bold", title="За повітами")
        for col in ("повіт", "справ", "кадрів", "без декоду"):
            tu.add_column(col, justify="right" if col != "повіт" else "left")
        for r in s["by_uezd"]:
            tu.add_row(r["uezd"], str(r["n"]), f"{r['frames']:,}".replace(",", " "),
                       str(r["no_htr"]))
        console.print(tu)
    t = Table(header_style="bold", title="За архівами")
    for col in ("архів", "справ", "кадрів", "без декоду", "кадрів без декоду"):
        t.add_column(col, justify="right" if col != "архів" else "left")
    for r in s["by_repo"]:
        t.add_row(r["repo"] or "?", str(r["n"]), f"{r['frames']:,}".replace(",", " "),
                  str(r["no_htr"]), f"{r['frames_left']:,}".replace(",", " "))
    console.print(t)
    _print_voices(s)


# ── реєстр опису фонду (що існує) ↔ реєстр справ (що ми з цим зробили) ────────
# Це різні сховища, і плутати їх не можна: опис знає 4885 справ ф.230, з яких на
# диску 11. `opys` дивиться в перший, решта команд — у другий.

# 🔴 Читання реєстру опису живе в `nyshporka.fonds.registry` — один фільтр на два
# входи (CLI і веб-консоль). Копія тут зробила б `cases fond --todo` і вкладку
# «🏛 Фонди» двома реалізаціями одного питання: перше ж розходження дало б два
# різні числа «скільки качати», і жодне не читалося б як помилка.
_REPO_SLUG = _fonds.REPO_SLUG


def _parse_key(key: str) -> tuple[str, str, str, str, str]:
    """`DAHMO/230/43` або `ДАХмО 230-1-43` → (repo, fond, opys, spr_int, letter)."""
    try:
        got = _fonds.parse_key(key)
    except ValueError as e:
        raise typer.BadParameter(str(e)) from e
    if not got[2]:
        raise typer.BadParameter(
            f"у «{key}» немає опису, а фонд {got[0]} {got[1]} опису за замовчуванням "
            f"не має — назвіть опис: {got[0]}/{got[1]}/<опис>/{got[3]}{got[4]}")
    return got


def _registry_missing_hint(repo: str, fond: str) -> None:
    """Куди йти, коли реєстру фонду немає ні свого, ні взятого.

    ⚠ Порада в порожнє гірша за відсутність поради: людина виконує її, бачить
    «немає такого файлу» й вирішує, що зламався застосунок. Тому обидва шляхи
    названо, і саме в цьому порядку: взяти готовий реєстр із Супряги дешевше,
    ніж зібрати фонд самому. 🔴 Довідники каталогу (`nysh catalog install`)
    реєстрів опису не містять — колись порада вела туди, і нічого не давала.
    """
    console.print(f"  взяти з Супряги: [bold]nysh registry pull --repo {repo} --fond {fond}"
                  "[/bold]  [muted](що там є — nysh registry remote)[/muted]")
    console.print(f"  або зібрати самому: [bold]nysh registry build --repo {repo} "
                  f"--fond {fond}[/bold]  [muted](джерела — nysh registry sources)[/muted]")


def _remote_age_note(fond_id: str) -> None:
    """Реєстр узято з Супряги — сказати, станом на коли, і як дотягнути."""
    from nyshporka.fonds import remote

    if _fonds.fond_path(fond_id).exists():
        return
    t = remote.taken_one(fond_id)
    if t is None:
        return
    when = str(t.get("pushed_at") or "")[:10] or "?"
    age = remote.age_days(t)
    stale = age is not None and age >= remote.SVIZHYI_DNIV
    console.print(f"[muted]реєстр із Супряги станом на {when}"
                  + (f"; дотягнуто {age} дн. тому — [bold]nysh registry pull[/bold]"
                     if stale else "") + "[/muted]")


def _opys_registry_row(repo: str, fond: str, opys: str, spr: str,
                       letter: str) -> tuple[dict[str, Any] | None, Path]:
    """Рядок реєстру опису плюс шлях реєстру — шлях потрібен у повідомленні.

    ⚠ Пара, а не самий рядок: коли справи в реєстрі немає, користувачу треба
    сказати, ДЕ саме її шукали, інакше «немає» не відрізнити від «реєстр
    цього фонду не зібраний».
    """
    return _fonds.registry_row(repo, fond, opys, spr, letter)


@app.command("opys")
def cmd_opys(key: str = typer.Argument(..., help="DAHMO/230/43 або DAHMO/230/1/43"),
             as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)")) -> None:
    """Що реєстр опису знає про справу — перший крок перед будь-якою роботою.

    Відповідає на три питання, кожне з яких змінює дію: звідки качати (Commons чи
    обрізане дзеркало), чи можна вірити номеру справи, і наскільки надійний заголовок.
    """
    repo, fond, opys, spr, letter = _parse_key(key)
    row, path = _opys_registry_row(repo, fond, opys, spr, letter)
    if row is None:
        console.print(f"[warn]у реєстрі опису немає {repo} {fond}-{opys}-{spr}{letter}"
                      f"[/warn]  ({path})")
        if not _fonds.has_registry(_fonds.fond_id_of(repo, fond)):
            _registry_missing_hint(repo, fond)
        raise typer.Exit(1)
    if as_json:
        typer.echo(_json.dumps(row, ensure_ascii=False, indent=1))
        return

    console.print(f"[bold]{repo} {fond}-{opys}-{spr}{letter}[/bold]  "
                  f"{row.get('title') or '[muted](без заголовка)[/muted]'}")
    if row.get("title_src"):
        console.print(f"  заголовок з: {row['title_src']}"
                      + (f"  [warn]альт.: {row['title_alt']}[/warn]"
                         if row.get("title_alt") else ""))
    if row.get("commons_title"):
        console.print(f"  [muted]назва на Commons:[/muted] {row['commons_title']}")
    yrs = "–".join(x for x in (row.get("year_from"), row.get("year_to")) if x)
    console.print(f"  роки: {yrs or '?'} · аркушів: {row.get('folios') or '?'}"
                  + (f" · д/в №: {row['dv_no']}" if row.get("dv_no") else ""))

    # 🔴 те, заради чого команда існує: чи можна вірити номеру й звідки качати
    if row.get("num_src") == "interp":
        console.print("[err]  🔴 номер справи відновлено між якорями, а не прочитано[/err]"
                      f" — звірити оком сторінку опису {row.get('src_page') or '?'}")
    if row.get("page_quality") == "lo":
        console.print("[warn]  ⚠ рядок опису зі сторінки ~100 dpi — дані слабкі"
                      "[/warn]")
    cs = row.get("commons_size")
    ms = row.get("mirror_size")
    # 🏛 ARCHIUM першим, бо саме ним справу й візьмуть: переглядач архіву віддає
    # готові посторінкові JPG (спр.1056 ф.224 — 54 кадри за 4 с), тоді як решта
    # каналів вимагає або файла на сотні МБ, або обходу дзеркала плівок.
    arch = (row.get("archium_url") or "").strip()
    if arch:
        console.print(f"  [ok]ARCHIUM:[/ok] посторінкові скани — {arch}")
    if cs and str(cs).isdigit():
        console.print(f"  [ok]Commons:[/ok] {int(cs) / 2**20:.0f} МБ, "
                      f"{row.get('commons_pages') or '?'} стор.")
    if ms and str(ms).isdigit():
        mark = " [err](обрізано — не качати звідси)[/err]" if row.get(
            "truncated_mirror") else ""
        console.print(f"  дзеркало: {int(ms) / 2**20:.0f} МБ{mark}")
    # 🎞 FS — третій канал доступу, і для метричних фондів головний. Без цієї
    # гілки картка радила «замовлення в архіві» про справи з живою плівкою:
    # ЦДІАК ф.224 має DGS у 1827 справах (колонка «Посилання на FamilySearch»
    # у таблиці опису), а Commons — лише в 42. Саме так метрики с. Слюсарева
    # (224-1-1190, DGS 110032617) числились недоступними.
    film = _fonds.fs_head(row)
    if film:
        console.print(f"  [ok]FamilySearch:[/ok] DGS {film}"
                      + (f" · {row['fs_frames']} кадрів" if row.get("fs_frames") else ""))
        console.print("    https://www.familysearch.org/records/images/"
                      f"search-results?imageGroupNumbers={film}")
    # 🎞 Справа на кількох групах FS — томи або плівки. Без цього рядка картка
    # виглядала повною на пів справи: ДАІФО 631-3-5 показувала т.II, а т.I
    # (116959390) лишався поза карткою.
    more = [d for d in str(row.get("fs_more") or "").split(";") if d.strip()]
    if more:
        console.print(f"  [ok]ще групи FS:[/ok] {len(more)} — справа не на одній групі")
        for d in more:
            console.print("    https://www.familysearch.org/records/images/"
                          f"search-results?imageGroupNumbers={d.strip()}")
    if not cs and not ms and not film and not arch and not more:
        console.print("  [warn]сканів онлайн немає — замовлення в архіві[/warn]")
    console.print(f"  на диску: {row.get('on_disk') or '[muted]—[/muted]'}")

    # 🤝 Третій крок тієї самої думки: де взяти → чи маю → чи вже прочитано.
    # 🔴 «Не знаємо» й «немає» тут мусять звучати по-різному. Сказати «немає»
    # там, де зрізу не брали, означає послати людину купувати годину прогону на
    # текст, який лежить готовий, — а це рівно те, проти чого Супряга й є.
    from nyshporka.share import pool as _pool

    _pk = _pool.quad_key(repo, fond, str(opys), f"{spr}{letter}")
    _cell = _pool.by_key(_pk) if _pk else None
    _pm = _pool.meta()
    if _pm is None:
        console.print("  у Супрязі: [muted]не знаємо — зрізу пулу не брали[/muted]")
    elif not any(_pool.covers(k, fond) for k in _pool.synonyms(repo)):
        console.print("  у Супрязі: [muted]не знаємо — зріз пулу цей фонд не "
                      f"охоплює (nysh share sync --repo {repo.upper()} --fond {fond})"
                      "[/muted]")
    else:
        _koly = f"[muted](зріз {str(_pm.get('taken_at') or '')[:10]})[/muted]"
        if _cell is None:
            console.print(f"  у Супрязі: [muted]немає[/muted]  {_koly}")
        else:
            _chastyny = [f"{_cell.n} " + ("внесок" if _cell.n == 1 else "внески")]
            if _cell.pages:
                _chastyny.append(f"{_cell.pages} стор.")
            _chastyny.append("геометрія є" if _cell.geom else "без геометрії")
            if _cell.mine:
                _chastyny.append("один із них ваш")
            console.print(f"  [ok]у Супрязі:[/ok] {' · '.join(_chastyny)}  {_koly}")

    # 🔴 розбіжності джерел — тут, а не «десь у TSV». Ця команда названа першим
    # кроком перед будь-якою роботою, тож саме вона мусить сказати, що голоси
    # про справу не сходяться, і що з цього приводу вже вирішила людина.
    # Заміряно на ДАВіО 904-24-178: каталог архіву каже «Вільшанка, 1908-1909»,
    # а файл на Commons — «євреї М'ясківка» і виявився дублем справи 174; без
    # цього блоку картка мовчки радила б працювати з чужою книгою.
    try:
        fid = _fonds.fond_id_of(repo, fond)
        confl = [c for c in (_fonds.load_conflicts(fid) or [])
                 if (c.get("opys") or "") == str(opys)
                 and (c.get("spr") or "") == f"{spr}{letter}"]
    except Exception:
        confl = []
    for c in confl:
        verdict = (c.get("verdict") or "").strip()
        head = (f"[ok]✔ вердикт: {verdict}[/ok]" if verdict
                else "[warn]⚠ розбіжність джерел, вердикту ще немає[/warn]")
        console.print(f"  {head}  [muted]({c.get('field')})[/muted]")
        console.print(f"    {c.get('src_a')}: {c.get('value_a')}")
        console.print(f"    {c.get('src_b')}: {c.get('value_b')}")
        if c.get("note"):
            console.print(f"    [muted]{c['note']}[/muted]")

    console.print(f"  [muted]джерела рядка: {row.get('sources')}[/muted]")
    if not row.get("on_disk") and cs:
        # 🔴 `take` і `show` живуть лише в megen CLI (`nysh cases` має build/list),
        # тож підказка з `nysh` обривала роботу на «No such command 'take'».
        console.print(f"\n  взяти в роботу: [bold]uv run megen cases take "
                      f"{repo}/{fond}/{opys}/{spr}{letter}[/bold]")


@app.command("fond")
def cmd_fond(
    fond: str = typer.Option(..., "--fond", help="номер фонду, напр. 230"),
    repo: str = typer.Option("DAHMO", "--repo"),
    opys: str = typer.Option(None, "--opys", help="лише цей опис"),
    q: str = typer.Option(None, "--q", help="підрядок у заголовку (без регістру)"),
    surname: str = typer.Option(None, "--surname",
                                help="прізвище роду з алфавітки фонду (корінь)"),
    year: str = typer.Option(None, "--year", help="рік або діапазон 1800-1810"),
    uezd: str = typer.Option(None, "--uezd", help="повіт у заголовку"),
    scan: bool = typer.Option(False, "--scan", help="лише ті, що мають скан онлайн"),
    on_disk: bool = typer.Option(False, "--on-disk", help="лише завантажені"),
    todo: bool = typer.Option(False, "--todo", help="скан є, а на диску немає"),
    order: bool = typer.Option(False, "--order",
                               help="існує за каталогом, вільного каналу нема — замовлення"),
    village: str = typer.Option("", "--village", "--село",
                                help="поселення: своє село парафії або приписне"),
    fs: bool = typer.Option(False, "--fs", help="лише ті, що мають плівку FamilySearch"),
    limit: int = typer.Option(40, "--limit", help="скільки показати"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Список справ із реєстру опису фонду — «що взагалі існує», з фільтрами.

    🔴 Це не реєстр справ. Реєстр справ (`nysh cases list`) означає «що ми
    зробили», і 4885 рядків опису без кадрів зіпсували б там кожен знаменник —
    насамперед чергу завантаження. Тому реєстр опису лишається окремим сховищем,
    а сюди виведений лише читальний доступ.
    """
    fond_id = _fonds.fond_id_of(repo, fond)
    if not _fonds.has_registry(fond_id):
        console.print(f"[warn]реєстру опису немає: {_fonds.fond_path(fond_id)}[/warn]")
        _registry_missing_hint(repo, fond)
        raise typer.Exit(1)
    _remote_age_note(fond_id)
    rows = _fonds.load_rows(fond_id)
    live = _fonds.live_on_disk(repo.upper(), fond)
    frames_live = _fonds.live_frames(repo.upper(), fond)
    # 🤝 Третій шар: що з цього вже прочитано в Супрязі. Читається з локального
    # зрізу — жодного запиту в мережу на малюванні таблиці. `None` тут означає
    # «зрізу не брали», і колонка мусить сказати саме це, а не «немає».
    from nyshporka.share import pool as _pool

    pool_map = _pool.by_fond(repo.upper(), fond)
    sel = _fonds.filter_rows(rows, opys=opys or "", q=q or "", surname=surname or "",
                             year=year or "", uezd=uezd or "", scan=scan,
                             on_disk=on_disk, todo=todo, fs=fs, live=live,
                             village=village or "", order=order)
    if as_json:
        # 🔴 `--limit 0` означає «без обмеження» (як в інших командах), а не
        # «нуль рядків»: доти `sel[:0]` віддавав порожній масив, і машинний
        # споживач читав повний реєстр як «нічого не знайдено».
        typer.echo(_json.dumps(sel if limit <= 0 else sel[:limit],
                               ensure_ascii=False, indent=1))
        return

    # 🔴 Вік зрізу — у заголовку, поруч із числами. «Є / немає в пулі» це
    # твердження НА ДАТУ: показане без неї, воно через півроку бреше в обидва
    # боки — справу могли додати або внесок могли зняти скаргою.
    pm = _pool.meta()
    if pm is None:
        pool_pidpys = " · [muted]пул: зрізу немає[/muted]"
    elif pool_map is None:
        pool_pidpys = " · [muted]пул: зріз цей фонд не охоплює[/muted]"
    else:
        vik = _pool.age_days()
        koly = str(pm.get("taken_at") or "")[:10]
        dniv = f", {vik:.0f} дн." if vik is not None else ""
        style = "warn" if _pool.stale() else "muted"
        pool_pidpys = f" · [{style}]пул: зріз {koly}{dniv}[/{style}]"
    t = Table(header_style="bold",
              title=f"{repo.upper()} ф.{fond} — реєстр опису "
                    f"({len(sel)} з {len(rows)}){pool_pidpys}")
    cols: tuple[tuple[str, JustifyMethod], ...] = (
        ("шифра", "left"), ("назва", "left"), ("роки", "left"),
        ("арк.", "right"), ("скан", "left"), ("FS", "left"),
        ("село / літери", "left"), ("тип", "left"), ("диск", "left"),
        ("пул", "left"), ("№", "left"))
    for col, just in cols:
        t.add_column(col, justify=just)
    for r in sel[:limit]:
        # Розмір із Commons приходить і числом, і рядком, і None — тому спершу
        # зводимо до рядка, і лише перевіривши, беремо число. Порядок важливий:
        # `int(None)` тут упав би посеред друку таблиці.
        cs = str(r.get("commons_size") or "")
        scan_mark = ""
        # 🏛 ARCHIUM попереду Commons, бо це той канал, яким справу візьмуть:
        # готові посторінкові JPG проти файла на сотні МБ. Колонка має радити
        # найшвидший шлях, а не найдавніше реалізований.
        if r.get("archium_file"):
            scan_mark = "[ok]A[/ok]"
        elif cs.isdigit() and int(cs):
            scan_mark = f"C {int(cs) / 2**20:.0f}М"
        elif r.get("site_ref"):
            # 🗂 сторінка «оцифровані справи» сайту архіву — `cases take` візьме
            scan_mark = "[ok]S[/ok]"
        elif r.get("mirror_url"):
            scan_mark = "[warn]дзерк.[/warn]"
        if r.get("truncated_mirror"):
            scan_mark += " ✂"
        # для іменних справ роду заголовок в описі — саме прізвище, і воно з
        # алфавітки надійніше, ніж з OCR («тоже Гродецких» → `TONE`, `TCEE`)
        title = (r.get("title") or "")[:52]
        if surname or (not title and r.get("surnames")):
            title = (r.get("surnames") or title)[:52]
        # диск — живий стан бібліотеки, не колонка TSV: та рахувалась на момент
        # останнього merge і після завантаження справи хибний
        st = _fonds.row_status(r, live, {}, frames_live, pool=pool_map)
        disk = "✓" if st["on_disk_live"] else ("✓?" if r.get("on_disk") else "")
        if st["disk_mismatch"]:
            disk += " [warn]⚠[/warn]"
        # 🔴 Обірване завантаження виглядає точно як ціле, якщо не сказати
        # інакше: показуємо частку взятих кадрів, а не саму галочку.
        if "partial" in st["flags"]:
            key = _fonds.disk_key(r.get("opys"), r.get("spr_int"), r.get("spr_letter"))
            disk = (f"[err]{frames_live.get(key, 0)}/"
                    f"{_fonds.expected_frames(r)}[/err]")
        # 🎞 плівка: показуємо DGS — саме його вводять у FamilySearch, щоб
        # відкрити справу; кадри поруч кажуть, чи том узагалі підйомний
        dgs = str(r.get("fs_dgs") or "").strip()
        frames = str(r.get("fs_frames") or "").strip()
        fs_mark = (f"{dgs}" + (f" ·{frames}" if frames else "")) if dgs else ""
        # 👁 прочитане оком з обкладинки: для збірного тому — діапазон абетки,
        # для книги одного села — сама назва. Це те, чого немає в каталогах.
        cov = (r.get("cover_place") or "").strip()
        letters = (r.get("cover_letters") or "").strip()
        cover_mark = f"[bold]{letters}[/bold]" if letters else cov[:26]
        # …а де оком не дивились (а це переважна більшість справ), село бере
        # друкований каталог архіву. Позначаємо 👁 проти прочитаного, щоб два
        # джерела різної сили не злилися в одну колонку без сліду.
        if cover_mark:
            cover_mark = f"👁 {cover_mark}"
        elif r.get("cat_place"):
            cover_mark = f"[muted]{str(r.get('cat_place'))[:26]}[/muted]"
        # 🤝 пул: «·» це «не питали», порожньо — «немає». Різниця носиться
        # ЗНАКОМ, а не кольором: за NO_COLOR і в логах колір зникає, а сказати
        # треба однаково. ◆ — геометрія, як у `share list`; * — мій внесок.
        pool_mark = "[muted]·[/muted]"
        if st["pool"] is not None:
            pool_mark = ""
            if st["pool"] != "none":
                n = st["pool_n"] or 1
                pool_mark = "[ok]🤝" + (f"{n}" if n > 1 else "") + "[/ok]"
                if st["pool"] == "text+geom":
                    pool_mark += "[muted]◆[/muted]"
                if st["pool_mine"]:
                    pool_mark += "[bold]*[/bold]"
        t.add_row(r.get("shifra") or f"{fond}-{r.get('opys')}-{r.get('spr')}",
                  title,
                  "–".join(x for x in (r.get("year_from"), r.get("year_to")) if x)[:9],
                  r.get("folios") or "",
                  scan_mark,
                  fs_mark,
                  cover_mark,
                  str(r.get("record_types") or ""),
                  disk,
                  pool_mark,
                  "[err]~[/err]" if r.get("num_src") == "interp" else "")
    console.print(t)
    if len(sel) > limit:
        console.print(f"[muted]показано {limit} з {len(sel)} — --limit більше[/muted]")
    console.print("[muted]скан: A = ARCHIUM, переглядач архіву (найшвидший канал) · "
                  "C = Commons (повний) · ✂ дзеркало обрізане · "
                  "FS = DGS плівки FamilySearch ·кадрів · "
                  "село: 👁 = прочитане оком з обкладинки (жирним — діапазон абетки "
                  "збірного тому), сірим — з друкованого каталогу архіву · "
                  "тип: Н народження · Ш шлюб · Р розлучення · С смерть · "
                  "Д дошлюбні · СП сповідальні · "
                  "пул: 🤝 текст у Супрязі (число — скільки прогонів), "
                  "◆ з геометрією рядків, * ваш внесок, «·» зрізу не брали · "
                  "№ «~» = номер справи відновлено, звіряти оком[/muted]")


@app.command("take")
def cmd_take(key: str = typer.Argument(..., help="DAHMO/230/43 або DAHMO/230/1/43"),
             dry_run: bool = typer.Option(False, "--dry-run"),
             force: bool = typer.Option(False, "--force"),
             skip_build: bool = typer.Option(False, "--skip-build",
                                             help="не перебудовувати реєстри"),
             commons_file: str = typer.Option(
                 "", "--commons-file",
                 help="файл Commons, коли під шифрою лежать різні книги "
                      "(назва або її унікальна частина)")) -> None:
    """Взяти справу в роботу: завантажити з повного джерела й зареєструвати.

    Один крок замість чотирьох ручних, бо саме тут народжуються теки без
    `meta.json` — а така справа невидима для бібліотеки, тобто для всього
    конвеєра. Рахує sha256 і кількість сторінок із файла, пише `meta.json`,
    перебудовує бібліотеку й реєстр.

    🔴 канал вибирається за швидкістю, а не за тим, який перевіряється першим у
    коді. ARCHIUM — переглядач самого архіву — віддає готові посторінкові JPG
    (спр.1056 ф.224: 54 кадри за 4 с), Commons — один файл на сотні МБ,
    дзеркало обрізає великі справи, плівка FS вимагає обходу дзеркала. Доки
    перевірявся лише Commons, ЦДІАК ф.224 виглядав фондом майже без сканів
    (42 справи з 2950) і 1058 справ стояли в черзі «замовлення в архіві»,
    лежачи при цьому онлайн.
    """
    from nyshporka.cases import take as T
    from nyshporka.cases.register import dgs_why

    # 🔴 Одна реалізація на два входи. Вибір каналу, завантаження й перебудова
    # реєстрів живуть у `cases.take`, а тут лишається лише друк: доти все це
    # було написано всередині команди, тож із браузера дістатись до нього було
    # неможливо, і рядок опису в консолі лишався тупиком.
    try:
        plan = T.plan(key, commons_file)
    except T.TakeError as exc:
        console.print(f"[err]{exc}[/err]")
        raise typer.Exit(1) from None

    label = f"{plan['repo']} {plan['fond']}-{plan['opys']}-{plan['spr']}"
    if plan.get("conflict"):
        console.print(f"[err]{label}: {plan['conflict']}[/err]")
        raise typer.Exit(1)
    if not plan["channel"]:
        console.print(f"[warn]{label}: {plan['why']}[/warn]")
        if plan["mirror"]:
            console.print(f"  {plan['mirror']}")
        if plan["film"]:
            # 🔴 Дзеркало плівок адресується шляхом у дереві регіону, а не
            # номером: `nysh get fsfilm <номер>` відповідав «регіону немає».
            console.print("  [muted]шлях у дзеркалі плівок: nysh browse fsfilm → регіон → тека; "
                          "далі nysh get fsfilm <регіон>/<шлях> --out <тека>[/muted]")
            # У реєстрі на місці DGS буває й номер мікрофільму: `--dgs` його не прийме.
            chym = (f"--dgs {plan['dgs']}" if plan.get("dgs") and not dgs_why(plan["dgs"])
                    else f"--film {plan['film']}")
            console.print(f"  [muted]кадри цієї плівки вже на диску: nysh case <тека> "
                          f"--shifra \"{label}\" {chym}[/muted]")
        raise typer.Exit(2)

    console.print(f"[muted]канал: {plan['channel']} — {plan['why']}[/muted]")
    if plan.get("opys_assumed"):
        console.print(f"[warn]⚠ {T.OPYS_ASSUMED.format(**plan)}[/warn]")
    if dry_run:
        console.print(f"[muted]узяв би: {plan['ref']}[/muted]")
        console.print(f"[muted]у теку : {plan['case_dir']}[/muted]")
        return

    try:
        got = T.take(key, force=force, reindex=not skip_build,
                     commons_file=commons_file)
    except T.TakeError as exc:
        console.print(f"[err]{exc}[/err]")
        raise typer.Exit(1) from None

    console.print(f"[ok]✓[/ok] {got['pages']} стор., "
                  f"{got['bytes'] / 2**20:.0f} МБ → {got['case_dir']}")
    if got["in_library"] is False:
        console.print("[warn]⚠ справи не видно в бібліотеці — перевір теку й "
                      "meta.json[/warn]")
    elif got["in_library"]:
        console.print(f"[muted]бібліотека бачить {label}[/muted]")

    console.print("")
    console.print(f"[ok]✅ {label} у роботі.[/ok] Далі:")
    if got["shifra_needs_eye"]:
        console.print("  [err]звірити шифру оком[/err] — номер відновлено, "
                      "див. meta.json → shifra_needs_eye")
    # 🔴 Письмо не вгадується тут з жанру: незмінний рядок «родовідні 1802 —
    # латинка/Скриба» друкувався під кожною справою, зокрема під кириличними
    # книгами РАЦС 1930-х, і радив не той рушій.
    script = got.get("script") or ""
    if script in ("cyrillic", "latin"):
        console.print(f"  HTR-прогін: nysh read {got['case_dir']} --script {script} "
                      f"(письмо з паспорта справи)")
    elif script == "mixed":
        console.print(f"  HTR-прогін: письмо мішане — nysh read {got['case_dir']} "
                      f"--script cyrillic --with latin")
    else:
        console.print("  HTR-прогін: письма паспорт не називає — подивитись кадр і "
                      "задати --script cyrillic (Писар+Дяк) або latin (Скриба); "
                      "не певні — --with latin третім голосом")
