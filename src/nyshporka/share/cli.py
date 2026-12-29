"""`nysh share` — обмін прочитаним: спакувати своє, прийняти чуже.

Одну книгу сьогодні розпізнає кожен окремо, і текст, який у сусіда вже лежить,
щоразу купують заново — годинами машинного часу. Пакет тут коштує кілька
мегабайтів на справу: їде текст рушія й паспорт того, як його отримали.

🔴 Усе, що друкується тут, крім наших власних слів, — дані від сторонніх
людей: псевдоніми, нотатки, назви справ, рядки каталогу. Вони йдуть у друк
лише через `_e` (екранування розмітки rich).
"""
from __future__ import annotations

import os
from typing import Any

import typer

from nyshporka import brand
from nyshporka.cli_emit import answer as _answer
from nyshporka.cli_emit import notes as _notes
from nyshporka.cli_emit import untrusted
from nyshporka.core.routes import route

app = typer.Typer(help="Обмін прочитаним (Супряга): спакувати свій декод, прийняти чужий.",
                  no_args_is_help=True)
console = brand.console()


def _e(value: Any) -> str:
    """Чужий текст для друку через rich — з екранованою розміткою.

    🔴 Псевдонім, нотатка, назва справи й рядки каталогу приходять від
    сторонніх людей. Без екранування `[/i]` у псевдонімі валив `share pull`
    і `share list` у кожного, чий пошук знаходив цей пакет (`MarkupError`),
    `[link=…]` ховав справжню адресу, а `[sic]` у назві просто зникав.

    🔴 І без керівних символів (`cli_emit.untrusted`): екранування розмітки
    ESC не чіпає, а ним чужа нотатка перемальовувала термінал (аудит
    29.09.2026).
    """
    return untrusted(value)


def _mb(n: int) -> str:
    n = int(n or 0)
    if n < 1_000_000:
        return f"{n / 1e3:.0f} КБ"
    return f"{n / 1e6:.1f} МБ" if n < 2e9 else f"{n / 1e9:.2f} ГБ"


def _show_gates(g: dict[str, Any]) -> None:
    for w in g.get("warnings") or []:
        console.print(f"  [warn]⚠ {_e(w.get('text'))}[/warn]")
    for r in g.get("refusals") or []:
        console.print(f"  [bad]✗ {_e(r)}[/bad]")


def _polska_kartka() -> bool:
    """Явна мова клієнта має перевагу. Не вгадуємо мову за архівом справи."""
    for key in ("NYSHPORKA_LANG", "LC_ALL", "LC_MESSAGES", "LANG"):
        if value := os.getenv(key):
            return value.lower().replace("-", "_").split(".")[0].split("_")[0] == "pl"
    return False


def _show_card(card: dict[str, Any], indent: str = "  ", *, pl: bool = False) -> None:
    if not card:
        return
    def pole(uk: str, pol: str, value: Any) -> None:
        console.print(f"{indent}{pol if pl else uk}: {_e(value)}")

    if card.get("title"):
        pole("назва", "tytuł", card["title"])
    if card.get("years"):
        y = card["years"]
        pole("роки", "lata", y[0] if y[0] == y[-1] else f"{y[0]}–{y[-1]}")
    if card.get("places"):
        pole("місця", "miejscowości", "; ".join(card["places"]))
    if card.get("doc_type"):
        pole("жанр", "rodzaj", card["doc_type"])
    if card.get("frames"):
        pole("кадрів", "liczba skanów", card["frames"])
    if card.get("frames_unknown"):
        pole("кадрів не названо", "liczba skanów nieznana", card["frames_unknown"])
    scans = card.get("scans")
    if isinstance(scans, dict) and scans.get("url"):
        label = f"{scans['label']} — " if scans.get("label") else ""
        pole("кадри", "skany", label + str(scans["url"]))
    selected = card.get("selo")
    for selo in (selected if isinstance(selected, list) else [selected]):
        if not isinstance(selo, dict) or not selo.get("qid"):
            continue
        oblast = f" ({selo['oblast']})" if selo.get("oblast") else ""
        opis = "wybór ręczny" if pl else "назвали ви"
        pole("на карті", "na mapie", f"{selo.get('nazva') or selo['qid']}{oblast} — {opis}")
    if card.get("konfesiia"):
        from nyshporka.share import card as K

        kod = str(card["konfesiia"])
        pidpys = ("невідомо — каталог не вгадуватиме" if kod == K.NEVIDOMO
                  else K.KONFESII.get(kod, kod))
        if pl:
            pidpys = "nieznane" if kod == K.NEVIDOMO else kod
        pole("конфесія", "wyznanie", pidpys)


# Прапорці картки однакові в `pack`, `suggest` і `card` — одна довідка.
_TITLE_HELP = "назва справи для картки в пулі (запам'ятовується для наступних пакувань)"
_YEARS_HELP = "роки справи: «1795» або «1795-1797»"
_PLACE_HELP = ("місце, яке охоплює справа: кілька разів або перелік через «;» "
               "(до 200 місць)")
_GENRE_HELP = "жанр: birth, marriage, death, confession, revision, clergy_list, other…"
_FRAMES_HELP = ("скільки кадрів має справа, коли на диску їх немає (PDF, прибрані "
                "після читання): число з каталогу чи опису; 0 — стерти")
_FRAMES_UNKNOWN_HELP = ("чому число кадрів справи невідоме — коли --frames назвати "
                        "нема з чого; «» — стерти")
_SCANS_HELP = ("хто тримає кадри, з яких читано: «підпис=адреса» (приватна колекція, "
               "сайт дослідника); «» — стерти")
_SELO_HELP = ("село справи на карті Супряги, коли машина не розбирає його сама: "
              "«Назва[, район]», «Ślizów, Syców, osada, PL» або ключ реєстру p:…; «» — стерти")
_KONFESIIA_HELP = ("конфесія книги в каталозі Супряги, коли ви знаєте певніше за каталог: "
                   "pravoslavna, rymo_katolytska, hreko_katolytska, yudeiska, liuteranska, "
                   "staroobriadnytska, tsyvilna (цивільні акти)…; «-» — невідомо; «» — стерти")


def _card_args(title: str | None, years: str | None, place: list[str] | None,
               genre: str | None, frames: int | None = None,
               frames_unknown: str | None = None,
               scans: str | None = None, selo: list[str] | None = None,
               konfesiia: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if title is not None:
        out["title"] = title
    if years is not None:
        out["years"] = years
    if place:
        out["place"] = list(place)
    if genre is not None:
        out["genre"] = genre
    if frames is not None:
        out["frames"] = frames
    if frames_unknown is not None:
        out["frames_unknown"] = frames_unknown
    if scans is not None:
        out["scans"] = scans
    if selo:
        out["selo"] = selo[0] if len(selo) == 1 else selo
    if konfesiia is not None:
        out["konfesiia"] = konfesiia
    return out


_PRIVATE_OK_HELP = ("віддати й справу з позначкою private у паспорті: рішення автора "
                    "(без прапорця приватна справа з машини не йде)")
_STUB_TITLE_OK_HELP = ("чому віддати з назвою-заглушкою (каталог FS, назви немає): "
                       "рішення автора, їде з пакетом; без нього така справа не пакується")


@app.command("pack")
def pack_cmd(
    case: str = typer.Argument(..., help="шифра справи або ім'я прогону"),
    out: str = typer.Option("", "--out", "-o", help="куди покласти файл"),
    geometry: bool = typer.Option(True, "--geometry/--no-geometry",
                                  help="зібрати ще й пакет геометрії рядків "
                                       "(окремий файл, ×10 до ваги тексту)"),
    hash_frames: bool = typer.Option(False, "--hash",
                                     help="порахувати sha256 кадрів: повільно, "
                                          "зате прив'язка стане точною"),
    partial: str = typer.Option("", "--partial",
                                help="чому прочитано не всю справу"),
    frames_unknown: str | None = typer.Option(None, "--frames-unknown",
                                              help=_FRAMES_UNKNOWN_HELP),
    dry_run: bool = typer.Option(False, "--dry-run",
                                 help="показати, що поїде, і не писати нічого"),
    publisher: str = typer.Option("", "--as", help="ваше ім'я або псевдонім"),
    contact: str = typer.Option("", "--contact",
                                help="як із вами зв'язатись (публічно); без "
                                     "прапорця — з профілю, «-» — не вказувати"),
    site: str = typer.Option("", "--site", help="сторінка автора"),
    note: str = typer.Option("", "--note", help="вільна нотатка до пакета"),
    link: list[str] = typer.Option([], "--link", help="«підпис=адреса» або голе посилання"),
    extra: list[str] = typer.Option([], "--extra", help="«ключ=значення»"),
    license_: str = typer.Option("", "--license",
                                 help="ліцензія тексту: одна, CC-BY-NC-SA-4.0; "
                                      "називати не треба"),
    source_terms: str = typer.Option("", "--source-terms",
                                     help="умови джерела сканів"),
    archive_name: str = typer.Option("", "--archive-name",
                                     help="повна назва архіву, якщо його немає "
                                          "в довіднику (шифра тоді — латинським "
                                          "кодом: KOD/фонд-опис/справа)"),
    title: str | None = typer.Option(None, "--title", help=_TITLE_HELP),
    years: str | None = typer.Option(None, "--years", help=_YEARS_HELP),
    place: list[str] = typer.Option([], "--place", help=_PLACE_HELP),
    genre: str | None = typer.Option(None, "--genre", help=_GENRE_HELP),
    frames: int | None = typer.Option(None, "--frames", help=_FRAMES_HELP),
    scans: str | None = typer.Option(None, "--scans", help=_SCANS_HELP),
    skip_run: list[str] = typer.Option([], "--skip-run",
                                       help="прогін, який НЕ пакувати (можна кілька)"),
    segments: bool = typer.Option(False, "--segments",
                                  help="справа завелика для одного пакета (пул: до "
                                       "20 000 файлів, 64 МБ): спакувати сегментами "
                                       "одного внеску — за теками кадрів"),
    segment_files: int = typer.Option(18_000, "--segment-files",
                                      help="файлів тексту в сегменті (усі голоси)"),
    by_part: bool | None = typer.Option(None, "--by-part/--alpha",
                                        help="з --segments: тека = вирізка з плівки "
                                             "(село), сегмент на кожну, місце на "
                                             "плівці з `nysh share part`; --alpha — "
                                             "частини картотеки. Без прапорця — само"),
    private_ok: bool = typer.Option(False, "--private-ok", help=_PRIVATE_OK_HELP),
    stub_title_ok: str = typer.Option("", "--stub-title-ok", help=_STUB_TITLE_OK_HELP),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Зібрати пакет прочитаного для обміну.

    Перед першою публікацією варто прогнати `--dry-run`: він друкує точний
    перелік файлів, які поїдуть, і маніфест — усе, що побачить сторонній.
    Назву, роки, місця й жанр картки можна задати тут же (`--title` …); вони
    запам'ятовуються й діють на всі наступні пакування цієї справи.
    """
    from nyshporka import ops as O

    env = O.call("share.pack", {
        "case": case, "out": out, "geometry": geometry,
        "hash_frames": hash_frames, "partial": partial, "dry_run": dry_run,
        "publisher": publisher, "contact": contact, "site": site, "note": note,
        "link": list(link), "extra": list(extra), "license": license_,
        "source_terms": source_terms, "archive_name": archive_name,
        "skip_run": list(skip_run), "segments": segments or by_part is True,
        "segment_files": segment_files, "by_part": by_part, "private_ok": private_ok,
        "stub_title_ok": stub_title_ok,
        **_card_args(title, years, place, genre, frames, frames_unknown, scans)})
    if _answer(env, as_json):
        return
    d = env.data or {}
    if segments or by_part is True:
        _show_segments(d)
        _notes(env)
        return
    m = d.get("manifest") or {}
    dec = m.get("decode") or {}
    mcase = m.get("case") or {}
    console.print(f"справа: [bold]{_e(mcase.get('shifra') or '—')}[/bold] · "
                  f"прогонів {len(d.get('runs') or [])} · сторінок {_e(dec.get('pages'))} · "
                  f"рядків {_e(dec.get('lines'))}")
    if mcase.get("title"):
        console.print(f"  назва в картці: {_e(mcase['title'])}")
    for s in d.get("skipped_runs") or []:
        console.print(f"  [muted]не їде: {_e(s.get('run'))} — {_e(s.get('why'))}[/muted]")
    _show_gates(d.get("gates") or {})
    if d.get("dry_run"):
        console.print(f"поїхало б: файлів {d['files']} · {_mb(d['bytes_raw'])} до стиску")
        for arc in (d.get("files_list") or [])[:12]:
            console.print(f"  {_e(arc)}")
        rest = len(d.get("files_list") or []) - 12
        if rest > 0:
            console.print(f"  … і ще {rest}")
        if d.get("geom_files_list"):
            console.print(f"  + геометрія окремим файлом: "
                          f"{len(d['geom_files_list'])} · "
                          f"{_mb(d.get('geom_bytes_raw') or 0)} до стиску")
        console.print("[dim]нічого не записано (--dry-run)[/dim]")
    else:
        console.print(f"пакет: [bold]{_e(d['path'])}[/bold] · {_mb(d['bytes'])} · "
                      f"sha256 {d['sha256'][:16]}…")
        geom = d.get("geom")
        if geom:
            console.print(f"геометрія: [bold]{_e(geom['path'])}[/bold] · "
                          f"{_mb(geom['bytes'])}")
        elif d.get("geometry_on_disk"):
            console.print("[dim]геометрія на диску є, але не пакувалась "
                          "(--no-geometry)[/dim]")
        if d.get("card_saved"):
            console.print("[dim]картку запам'ятовано для наступних пакувань "
                          "(nysh share card)[/dim]")
        console.print("\n[dim]віддати: nysh share publish <файл>[/dim]")
    _notes(env)


def _show_segments(d: dict[str, Any]) -> None:
    segs = d.get("segments") or []
    console.print(f"справа: [bold]{_e(d.get('key') or d.get('scope'))}[/bold] · "
                  f"частин {_e(d.get('parts'))} · сегментів {len(segs)} · кадрів "
                  f"{_e(d.get('frames_total'))} ({_e(d.get('frames_source') or '—')})")
    for s in d.get("skipped_runs") or []:
        console.print(f"  [muted]не їде: {_e(s.get('run'))} — {_e(s.get('why'))}[/muted]")
    if d.get("mode") == "extract":
        console.print("  поділ: [bold]вирізки з плівки[/bold] — сегмент на кожну теку")
        for r in d.get("case_range") or []:
            how = "" if r.get("certain") else " [warn](межі лише оцінено)[/warn]"
            console.print(f"  справа на плівці {_e(r.get('fs_film'))}: кадри "
                          f"{_e(r.get('from'))}-{_e(r.get('to'))} "
                          f"[muted]({_e(r.get('src'))})[/muted]{how}")
        if not d.get("case_range"):
            console.print("  [muted]меж справи на плівках не знайдено — перевірки, чи "
                          "вирізка не залазить у сусідню справу, не буде[/muted]")
    for s in segs:
        tail = (f"{_mb(s['bytes'])}" if s.get("bytes")
                else f"{_mb(s.get('bytes_raw') or 0)} до стиску")
        console.print(f"  {s.get('n'):>3}/{s.get('of')}  {_e(s.get('label'))} · "
                      f"стор. {_e(s.get('pages'))} · файлів {_e(s.get('files'))} · {tail}")
        x = s.get("extract") or {}
        if x:
            where = " · ".join(v for v in (
                f"плівка {x.get('fs_film') or x.get('dgs')}" if x.get("fs_film") or x.get("dgs") else "",
                f"кадри {x.get('frame_from')}-{x.get('frame_to')}" if x.get("frame_from") else "",
                f"арк. {x.get('folios')}" if x.get("folios") else "") if v)
            console.print(f"         [muted]{_e(where)}[/muted]")
    for label, h in (d.get("index_hints") or {}).items():
        console.print(f"  [muted]покажчик про «{_e(label)}»: " + _e(" · ".join(
            f"{k} {v}" for k, v in h.items())) + " — лише підказка[/muted]")
    if d.get("dry_run"):
        console.print("[dim]нічого не записано (--dry-run)[/dim]")
    else:
        console.print(f"\nтека: [bold]{_e(d.get('dir'))}[/bold]")
        console.print("[dim]віддати всі сегменти: nysh share publish <тека>[/dim]")


@app.command("part")
def part_cmd(
    folder: str = typer.Argument(..., help="тека кадрів однієї вирізки (село з плівки)"),
    film: str = typer.Option("", "--film", help="номер мікрофільму FamilySearch"),
    dgs: str = typer.Option("", "--dgs", help="група зображень FS (DGS), якщо відома"),
    frames_on_film: str = typer.Option("", "--frames-on-film",
                                       help="кадри вирізки на плівці (як у переглядачі "
                                            "FS): 670-709; «-» — стерти"),
    folios: str = typer.Option("", "--folios", help="аркуші справи: 35-55"),
    village: str = typer.Option("", "--village", help="село, як в описі справи"),
    cross_case: str = typer.Option("", "--cross-case",
                                   help="вирізка виходить за межі справи на плівці — чому"),
    from_index: bool = typer.Option(False, "--from-index",
                                    help="узяти плівку, кадри й аркуші з покажчика "
                                         "катаграфій (підписуються «за покажчиком»)"),
    clear: bool = typer.Option(False, "--clear", help="прибрати оголошену вирізку"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Вирізка з плівки: де ця тека на плівці FamilySearch і які аркуші справи.

    🔴 На одній плівці лежить кілька справ, а одна справа буває на двох
    плівках. Кадри — як їх нумерує переглядач FamilySearch, а не з 1 у теці.
    Записане діє на пакування справи сегментами (`share pack --segments
    --by-part`): село стає окремим сегментом зі сталим ключем.
    """
    from nyshporka import ops as O

    env = O.call("share.part", {"dir": folder, "film": film, "dgs": dgs,
                                "frames_on_film": frames_on_film, "folios": folios,
                                "village": village, "cross_case": cross_case,
                                "from_index": from_index, "clear": clear})
    if _answer(env, as_json):
        return
    d = env.data or {}
    x = d.get("extract") or {}
    console.print(f"тека: [bold]{_e(d.get('dir'))}[/bold] · справа "
                  f"{_e(d.get('shifra') or '—')} · кадрів у теці {_e(d.get('frames_on_disk'))}")
    if x:
        src = x.get("src") or {}
        for k, label in (("village", "село"), ("fs_film", "плівка"), ("dgs", "DGS"),
                         ("frame_from", "кадри на плівці"), ("folios", "аркуші"),
                         ("crosses", "за межами справи")):
            if not x.get(k):
                continue
            v = (f"{x['frame_from']}-{x.get('frame_to')}" if k == "frame_from" else x[k])
            mark = " [muted](за покажчиком)[/muted]" if src.get(k) == "index" else ""
            console.print(f"  {label}: {_e(v)}{mark}")
    else:
        console.print("  [muted]вирізку не оголошено[/muted]")
    h = d.get("index_hint") or {}
    if h:
        console.print("  [muted]покажчик катаграфій: " + _e(" · ".join(
            f"{k} {v}" for k, v in h.items())) + "[/muted]")
    _notes(env)


@app.command("pack-print")
def pack_print_cmd(
    src: str = typer.Argument(..., help="тека зі сторінками NNNN.txt у порядку видання"),
    vydannia: str = typer.Option(..., "--vydannia", help="код видання латинкою: PEV, BEV…"),
    year: int = typer.Option(..., "--year", help="рік випуску"),
    title: str = typer.Option(..., "--title", help="назва видання без року"),
    ocr_by: str = typer.Option(..., "--ocr-by",
                               help="звідки текстовий шар: archive.org, сайт, власний OCR"),
    ocr_layer: str = typer.Option("", "--ocr-layer", help="djvu, pdf-text, ocr"),
    page_unit: str = typer.Option("page", "--page-unit",
                                  help="page — файл = сторінка; issue — файл = номер"),
    place: list[str] = typer.Option([], "--place", help="край чи губернія (можна кілька)"),
    publisher_place: str = typer.Option("", "--city", help="місто видання"),
    issues: str = typer.Option("", "--issues", help="JSON-файл переліку номерів"),
    out: str = typer.Option("", "--out", "-o", help="куди покласти файл"),
    dry_run: bool = typer.Option(False, "--dry-run", help="показати й нічого не писати"),
    publisher: str = typer.Option("", "--as", help="ваше ім'я або псевдонім"),
    contact: str = typer.Option("", "--contact", help="контакт; «-» — не вказувати"),
    note: str = typer.Option("", "--note", help="вільна нотатка до пакета"),
    link: list[str] = typer.Option([], "--link", help="«підпис=адреса»"),
    license_: str = typer.Option("", "--license",
                                 help="ліцензія: одна, CC-BY-NC-SA-4.0; називати не треба"),
    source_terms: str = typer.Option("", "--source-terms",
                                     help="умови джерела текстового шару"),
    doc_type: str = typer.Option("", "--doc-type",
                                 help="жанр картки: newspaper | gazette | directory | book"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Спакувати рік друкованого видання (газета, довідник, книга) як книгу пулу.

    Ключ у пулі — `VYD/<код>/<рік>`; віддається тим самим `nysh share publish`.
    """
    from nyshporka import ops as O

    env = O.call("share.pack_print", {
        "src": src, "vydannia": vydannia, "year": year, "title": title,
        "ocr_by": ocr_by, "ocr_layer": ocr_layer, "page_unit": page_unit,
        "place": list(place), "publisher_place": publisher_place, "issues": issues,
        "out": out, "dry_run": dry_run, "publisher": publisher, "contact": contact,
        "note": note, "link": list(link), "license": license_,
        "source_terms": source_terms, "doc_type": doc_type})
    if _answer(env, as_json):
        return
    d = env.data or {}
    dec = (d.get("manifest") or {}).get("decode") or {}
    console.print(f"видання: [bold]{_e(d.get('case_key'))}[/bold] · одиниць "
                  f"{_e(dec.get('pages'))} · рядків {_e(dec.get('lines'))}")
    _show_gates(d.get("gates") or {})
    if d.get("dry_run"):
        console.print(f"поїхало б: файлів {d['files']} · {_mb(d['bytes_raw'])} до стиску")
        console.print("[dim]нічого не записано (--dry-run)[/dim]")
    else:
        console.print(f"пакет: [bold]{_e(d['path'])}[/bold] · {_mb(d['bytes'])}")
        console.print("\n[dim]віддати: nysh share publish <файл>[/dim]")
    _notes(env)


@app.command("card", help=("Karta jednostki archiwalnej. Bez opcji pokazuje zapisane dane. "
                           "Pusta wartość usuwa pole. Zmiany dotyczą kolejnych pakietów."
                           if _polska_kartka() else None))
def card_cmd(
    case: str = typer.Argument(..., help="sygnatura lub klucz" if _polska_kartka() else "шифра або ключ справи"),
    title: str | None = typer.Option(None, "--title", help="tytuł" if _polska_kartka() else _TITLE_HELP),
    years: str | None = typer.Option(None, "--years", help="rok lub lata" if _polska_kartka() else _YEARS_HELP),
    place: list[str] = typer.Option([], "--place", help="miejscowości" if _polska_kartka() else _PLACE_HELP),
    genre: str | None = typer.Option(None, "--genre", help="rodzaj" if _polska_kartka() else _GENRE_HELP),
    frames: int | None = typer.Option(None, "--frames", help="liczba skanów" if _polska_kartka() else _FRAMES_HELP),
    frames_unknown: str | None = typer.Option(None, "--frames-unknown",
                                              help="powód braku liczby skanów" if _polska_kartka() else _FRAMES_UNKNOWN_HELP),
    scans: str | None = typer.Option(None, "--scans", help="opis=adres" if _polska_kartka() else _SCANS_HELP),
    selo: list[str] | None = typer.Option(None, "--selo", help=(
        "Miejscowość na mapie, np. „Jarosław, powiat jarosławski, PL” lub klucz p:pl-simc-0972192."
        " Powtórz --selo dla każdej miejscowości."
        if _polska_kartka() else _SELO_HELP + " Повторіть --selo для кожного місця.")),
    konfesiia: str | None = typer.Option(None, "--konfesiia", "--denomination",
                                         help="wyznanie" if _polska_kartka() else _KONFESIIA_HELP),
    clear: bool = typer.Option(False, "--clear", help="usuń kartę" if _polska_kartka() else "прибрати картку цілком"),
    as_json: bool = typer.Option(False, "--json", help="format JSON" if _polska_kartka() else "машинний вивід (JSON)"),
) -> None:
    """Картка справи для пулу: назва, роки, місця, жанр, де кадри — задані вами.

    Без прапорців — показати, що задано. Порожнє значення (`--title ""`)
    стирає одне поле, `--clear` — усю картку. Задане діє на кожне наступне
    пакування: `pack`, `suggest --all`, автовіддачу після прогону.
    """
    from nyshporka import ops as O

    pl = not as_json and _polska_kartka()
    env = O.call("share.card", {"case": case, "clear": clear, **({"mova": "pl"} if pl else {}),
                                **_card_args(title, years, place, genre, frames,
                                             frames_unknown, scans, selo, konfesiia)})
    if _answer(env, as_json):
        return
    d = env.data or {}
    console.print(f"{'sygnatura' if pl else 'справа'}: [bold]{_e(d.get('shifra') or d.get('case_key'))}[/bold]")
    if d.get("card"):
        _show_card(d["card"], pl=pl)
    elif pl:
        console.print("  [muted]Brak karty. Przy pakowaniu zostaną użyte metadane folderu "
                      "i inwentarza.[/muted]")
    else:
        console.print("  [muted]картки немає — назву й решту пакувальник бере з "
                      "паспорта теки й реєстру опису[/muted]")
    kadry = d.get("frames") or {}
    opis = "liczba skanów" if pl else "кадрів справи"
    if kadry.get("total"):
        source = str(kadry.get("source") or "")
        if pl:
            source = {"кадри на диску": "pliki na dysku", "паспорт теки": "metadane folderu",
                      "бібліотека": "biblioteka", "реєстр опису": "inwentarz",
                      "картка": "karta"}.get(source, source)
        console.print(f"  {opis}: {_e(kadry['total'])} [muted]({_e(source)})[/muted]")
    elif kadry.get("unknown"):
        console.print(f"  {opis}: {'nieznana' if pl else 'невідомо'} — {_e(kadry['unknown'])}")
    _notes(env)


@app.command("setup")
def setup_cmd(
    as_who: str = typer.Option("", "--as", help="ваше ім'я або псевдонім"),
    contact: str = typer.Option("", "--contact",
                                help="як із вами зв'язатись (публічні дані); «-» — прибрати"),
    site: str = typer.Option("", "--site", help="сторінка автора; «-» — прибрати"),
    license_: str = typer.Option("", "--license",
                                 help="ліцензія тексту: одна, CC-BY-NC-SA-4.0; називати не треба"),
    consent: str = typer.Option("", "--consent", help="nikoly | zavzhdy | pytaty"),
    lookup: bool | None = typer.Option(None, "--lookup/--no-lookup",
                                       help="питати пул перед прогоном (шле шифру "
                                            "справи; типово — ні)"),
    geometry: bool | None = typer.Option(None, "--geometry/--no-geometry",
                                         help="геометрія рядків: тягнути при "
                                              "точній прив'язці й віддавати своєю"),
    accept_min: str = typer.Option("", "--accept-min",
                                   help="приймати з пулу лише пакети з прив'язкою не "
                                        "слабшою: exact | by-name | by-position; «-» — будь-які"),
    show: bool = typer.Option(False, "--show", help="лише показати профіль"),
    yes: bool = typer.Option(False, "--yes", "-y", help="без питань"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Профіль Супряги: заповнюється один раз, потім не питається.

    🔴 Токен сюди не кладеться: профіль їде разом із простором, а простір
    люди пересилають одне одному. Ключ бере `nysh share login`.
    """
    import sys

    from nyshporka import ops as O
    from nyshporka.share import profile as P

    args: dict[str, Any] = {
        "handle": as_who, "contact": contact, "site": site,
        "license": license_, "consent": consent, "show": show,
    }
    if lookup is not None:
        args["lookup"] = lookup
    if geometry is not None:
        args["geometry"] = geometry
    if accept_min:
        args["accept_min"] = accept_min

    # 🔴 Питання ставляться лише в діалозі й лише коли людина не задала
    # НІЧОГО. Будь-який прапорець — включно з `--no-lookup` і `--json` —
    # означає «зроби це й не питай»: доти `setup --no-lookup` у скрипті
    # закінчувався `Aborted`, і налаштування не зберігалось.
    zadano = any([as_who, contact, site, license_, consent, accept_min]) or \
        lookup is not None or geometry is not None
    if not (show or yes or as_json or zadano) and sys.stdin.isatty():
        bulo = P.load()
        console.print("[dim]Порожні відповіді лишають те, що вже стоїть; "
                      "«-» прибирає поле.[/dim]")
        args["handle"] = typer.prompt("Ім'я або псевдонім", default=bulo.handle or "")
        args["contact"] = typer.prompt(
            "Контакт (публічні дані; «-» — не вказувати)",
            default=bulo.contact or "")
        console.print("\nКоли віддавати прочитане в Супрягу:")
        for key, text in P.CONSENT_TEXT.items():
            console.print(f"  [bold]{key}[/bold] — {text}")
        obrane = typer.prompt("Режим", default=bulo.consent)
        while obrane not in P.CONSENT:
            console.print(f"[warn]є: {', '.join(P.CONSENT)}[/warn]")
            obrane = typer.prompt("Режим", default=bulo.consent)
        args["consent"] = obrane
        args["lookup"] = typer.confirm(
            "Питати пул перед кожним прогоном, чи справу вже прочитали? "
            "(сервер бачитиме шифру справи)", default=bulo.lookup)
    elif not (show or yes or as_json or zadano):
        args["show"] = True

    env = O.call("share.setup", args)
    if _answer(env, as_json):
        return
    d = env.data or {}
    prof = d.get("profile") or {}
    console.print(f"профіль: [bold]{_e(d.get('path'))}[/bold]")
    console.print(f"  ім'я: {_e(prof.get('handle')) or '[dim]без імені[/dim]'}"
                  f" · ліцензія: {_e(prof.get('license'))}")
    console.print(f"  контакт: {_e(prof.get('contact')) or '[dim]не вказано[/dim]'}")
    console.print(f"  згода: [bold]{_e(prof.get('consent'))}[/bold] — {_e(d.get('consent_text'))}")
    console.print(f"  питати пул перед прогоном: {'так' if prof.get('lookup') else 'ні'}"
                  f" · геометрія: {'так' if prof.get('geometry') else 'ні'}")
    console.print(f"  приймати з пулу: {_e(prof.get('accept_min')) or 'будь-яку прив' + chr(39) + 'язку'}")
    _notes(env)


@app.command("suggest")
def suggest_cmd(
    take: str = typer.Argument("", help="шифра справи — віддати саме її"),
    skip: str = typer.Option("", "--skip", help="більше не питати про цю справу"),
    why: str = typer.Option("", "--why", help="чому не віддаєте"),
    all_: bool = typer.Option(False, "--all", help="спакувати все з переліку"),
    ready: bool = typer.Option(False, "--ready",
                               help="лише готові до віддачі й ті, де в пулі бракує "
                                    "рамок (разом із --all пакує лише їх)"),
    title: str | None = typer.Option(None, "--title",
                                     help=_TITLE_HELP + " — лише разом зі справою"),
    years: str | None = typer.Option(None, "--years", help=_YEARS_HELP),
    place: list[str] = typer.Option([], "--place", help=_PLACE_HELP),
    genre: str | None = typer.Option(None, "--genre", help=_GENRE_HELP),
    limit: int = typer.Option(30, "--limit", help="скільки рядків показати"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Що прочитано, але ще не віддано.

    Без аргументів — перелік зі статусами: готова, у пулі без рамок,
    без назви, неповна, без кадрів, збірна, приватна. Що вже віддано, вирішує зріз пулу
    (`nysh share sync`); без зрізу — журнал пакувань. `--all` пакує все;
    далі кожен пакет віддається командою `publish`.
    """
    from nyshporka import ops as O

    env = O.call("share.suggest",
                 {"take": take, "skip": skip, "why": why, "all": all_, "ready": ready,
                  **_card_args(title, years, place, genre)})
    if _answer(env, as_json):
        return
    d = env.data or {}
    rows = d.get("rows") or []
    if skip:
        console.print(f"більше не питаю про «{_e(skip)}» · лишилось {d.get('left')}")
        _notes(env)
        return
    total = d.get("total", len(rows))
    if not rows and ready and total:
        pryv = f" · приватних пропущено {d['private']}" if d.get("private") else ""
        console.print(f"готових до віддачі немає · неподіленого {total}{pryv} "
                      "([dim]nysh share suggest[/dim] — усі зі статусами)")
        _notes(env)
        return
    if not rows:
        # 🔴 «Нічого не лишилось» — не те саме, що «усе в Супрязі»: справа
        # могла бути лише спакована локально або відкладена відмовою.
        console.print("неподіленого не лишилось: усе прочитане або віддане, або "
                      "спаковане, або ви відмовились його віддавати "
                      "([dim]nysh share list[/dim])")
        _notes(env)
        return

    zriz = d.get("pool_snapshot")
    pidsumok = " · ".join(f"{k} {v}" for k, v in (d.get("summary") or {}).items() if v)
    skilky = (f"[bold]{len(rows)}[/bold] готових до віддачі з {total} неподіленого"
              if ready else f"[bold]{len(rows)}[/bold] прочитаних справ ще не в Супрязі")
    console.print(f"{skilky} · {pidsumok}")
    if ready and d.get("private"):
        console.print(f"[dim]приватних пропущено: {d['private']} (готовими не рахуються; "
                      "віддати названу: nysh share push <справа> --private-ok)[/dim]")
    console.print("[dim]" + (f"звірено зі зрізом пулу від {_e(zriz)}" if zriz else
                             "зрізу пулу немає — звірено лише з журналом пакувань; "
                             "точніше: nysh share sync") + "[/dim]\n")
    for r in rows[:limit]:
        console.print(f"  {_e(r.get('status', '')):<17} "
                      f"{_e(r['shifra'] or r['case_key']):<28} "
                      f"{r['pages']:>5}/{r['frames'] or '—':<5} · {_e(r['model'] or '—')}")
        if r.get("title"):
            console.print(f"  {'':<17} [dim]{_e(r['title'])}[/dim]")
        if r.get("span_why"):
            console.print(f"  {'':<17} [warn]{_e(r['span_why'])}[/warn]")
        if r.get("pool_mine") is False and r.get("pool_pages"):
            chyi = ", ".join(r.get("pool_publishers") or []) or "без підпису"
            # Присутня — ще не повна: з кадрами видно, уривок це чи справа.
            obsiah = f"{r['pool_pages']} стор."
            if r.get("pool_frames"):
                obsiah += f" із {r['pool_frames']} кадрів"
                if r.get("pool_coverage") is not None:
                    obsiah += f" ({r['pool_coverage']:.0%})"
            console.print(f"  {'':<17} [dim]у пулі вже є чуже прочитання: "
                          f"{obsiah} ({_e(chyi)})[/dim]")
    if len(rows) > limit:
        console.print(f"[dim]… і ще {len(rows) - limit} (--limit N)[/dim]")

    packed = d.get("packed") or []
    if packed:
        console.print(f"\nспаковано: [bold]{len(packed)}[/bold]")
        for row in packed:
            console.print(f"  {_e(row['path'])}")
        console.print("\n[dim]віддати: nysh share publish <файл>[/dim]")
    else:
        console.print("\n[dim]спакувати й віддати все готове: nysh share push --ready[/dim]")
        console.print("[dim]лише спакувати: nysh share suggest --all[/dim]")
        console.print("[dim]назва для картки: nysh share card <шифра> --title …[/dim]")
        console.print("[dim]не віддавати одну: nysh share suggest --skip <шифра> "
                      "--why <причина>[/dim]")
    _notes(env)


@app.command("publish")
def publish_cmd(
    path: str = typer.Argument(..., help="зібраний пакет .nyshtext або тека "
                                         "сегментів (`pack --segments`)"),
    base: str = typer.Option("", "--base", help="інша адреса пулу"),
    replaces: int | None = typer.Option(
        None, "--replaces",
        help="номер СВОГО внеску в тій самій справі, який цей заступить"),
    why: str = typer.Option("", "--why", help="чому заміна (обов'язково з --replaces "
                                              "і --replace-own)"),
    replace_own: bool = typer.Option(
        False, "--replace-own",
        help="заступити свій чинний внесок у тій самій справі — номер знайде пул"),
    private_ok: bool = typer.Option(False, "--private-ok", help=_PRIVATE_OK_HELP),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Віддати зібраний пакет у пул.

    Повторний виклик із тим самим змістом безпечний: пул упізнає його за
    хешем змісту й нічого не заливає вдруге. Той самий текст із виправленою
    карткою (`share card`) оновлює картку: одразу, якщо справа лише ваша,
    або пропозицією модерації, якщо в неї є інші автори.

    `--replaces N` — нова версія власного внеску N (перечитано новою моделлю,
    виправлено): старий зникає з каталогу лише після того, як новий
    прийнято. Хибна шифра заміною не виправляється — `share withdraw`.
    Номер свого внеску — `nysh share list --mine`; `--replace-own` знаходить
    його сам.
    """
    from nyshporka import ops as O
    from nyshporka.share.upload import OUTCOME_TEXT, VIDDANO, VZHE_Ye

    _kliuch_abo_vkhid(as_json)
    env = O.call("share.publish", {"path": path, "base": base,
                                   "replaces": replaces, "why": why,
                                   "replace_own": replace_own,
                                   "private_ok": private_ok})
    if _answer(env, as_json):
        return
    d = env.data or {}
    vyhid = str(d.get("outcome") or "")
    if vyhid == "segments":
        for s in d.get("segments") or []:
            console.print(f"  {_e(s.get('file'))}: "
                          f"{_e(OUTCOME_TEXT.get(str(s.get('outcome')), s.get('outcome')))}"
                          + (f" · внесок {_e(s['contribution'])}" if s.get("contribution") else ""))
        console.print(f"віддано сегментів: [bold]{_e(d.get('count'))}[/bold]")
        _notes(env)
        return
    if d.get("geometry_attached"):
        console.print(f"текст уже в Супрязі — [bold]дозалито геометрію[/bold] "
                      f"до внеску {_e(d.get('contribution'))}")
    elif vyhid == VIDDANO:
        console.print(f"внесок [bold]{_e(d.get('contribution'))}[/bold] · "
                      f"книга {_e(d.get('shifra') or d.get('book'))}")
        if d.get("text"):
            console.print(_e(d["text"]))
    elif vyhid == VZHE_Ye:
        console.print(f"[muted]{OUTCOME_TEXT[vyhid]}[/muted] — нічого не заливалось")
    else:
        console.print(f"[warn]{OUTCOME_TEXT.get(vyhid, vyhid)}[/warn]")
    _notes(env)


@app.command("push")
def push_cmd(
    cases: list[str] = typer.Argument(None, help="шифри або ключі справ"),
    ready: bool = typer.Option(False, "--ready",
                               help="усе готове до віддачі (те, що показує suggest --ready)"),
    from_file: str = typer.Option("", "--from",
                                  help="файл переліку: справа на рядок або JSON-об'єкт "
                                       "аргументів pack на рядок ({\"case\": …, "
                                       "\"partial\": …, \"skip_run\": […]})"),
    jobs: int = typer.Option(4, "--jobs", "-j",
                             help="скільки справ пакувати одночасно, 1–8 (у пул — "
                                  "не більше --slots)"),
    slots: int = typer.Option(3, "--slots",
                              help="скільки справ одночасно заливається, 1–8; понад три "
                                   "пул пускає лише адміну й довіреним"),
    notes: bool = typer.Option(False, "--notes",
                               help="після заливки віддати й нотатник справи (note push)"),
    wait: bool = typer.Option(False, "--wait",
                              help="на стелі пулу чекати, скільки просить пул (до доби), "
                                   "і віддавати далі — для заливки сотень справ без нагляду; "
                                   "доки спить, кожні 10 хв каже в stderr, до котрої й "
                                   "скільки лишилось"),
    private_ok: bool = typer.Option(False, "--private-ok",
                                    help=_PRIVATE_OK_HELP + "; лише на названі справи "
                                         "(не на відібране --ready)"),
    stub_title_ok: str = typer.Option("", "--stub-title-ok",
                                      help=_STUB_TITLE_OK_HELP + "; на всю пачку"),
    replace_own: bool = typer.Option(
        False, "--replace-own",
        help="перечитане заступає свій чинний внесок у тій самій справі, а не стає "
             "поруч (з --why)"),
    why: str = typer.Option("", "--why", help="чому заміна (з --replace-own)"),
    dry_run: bool = typer.Option(False, "--dry-run",
                                 help="лише проба: картка кожної справи (шифра, назва, роки, "
                                      "кадри, голоси, ворота, підказки опису) без запису й "
                                      "заливки — перевірка партії перед віддачею"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Віддати пачку справ: кожну спакувати й залити, кілька одночасно.

    Для десятків і сотень справ — замість `pack` + `publish` по одній. Хід
    друкується рядком на справу; справа, що не спакувалась чи не залилась,
    решти не зупиняє, зупиняє лише стеля пулу. Повторити ту саму команду
    безпечно: уже віддане пул упізнає за хешем змісту й не заведе вдруге.

    Код виходу 1, якщо віддано не все: є справи, що не віддались
    (`failed`) або не почались через стелю пулу (`not_started`).
    """
    from nyshporka import ops as O
    from nyshporka.share.batch import de_vpalo

    if not dry_run:
        _kliuch_abo_vkhid(as_json)
    env = O.call("share.push", {"cases": list(cases or []), "ready": ready, "dry_run": dry_run,
                                "from_file": from_file, "jobs": jobs, "slots": slots,
                                "notes": notes,
                                "wait": wait, "private_ok": private_ok,
                                "stub_title_ok": stub_title_ok,
                                "replace_own": replace_own, "why": why})
    if _answer(env, as_json):
        _push_exit(env, dry_run=dry_run)
        return
    d = env.data or {}
    if not d.get("total"):
        console.print("готових до віддачі немає ([dim]nysh share suggest[/dim] — усі "
                      "зі статусами)")
        _notes(env)
        return
    if dry_run:
        _proba_tablytsia(d)
        _notes(env)
        return
    s = d.get("summary") or {}
    bits = [f"віддано [bold]{s.get('viddano', 0)}[/bold]"]
    if s.get("geometry_attached"):
        bits.append(f"дозалито геометрію {s['geometry_attached']}")
    if s.get("vzhe_ye"):
        bits.append(f"уже в Супрязі {s['vzhe_ye']}")
    if d.get("failed"):
        bits.append(f"[bad]не віддано {len(d['failed'])}[/bad]")
    if d.get("not_started"):
        bits.append(f"[warn]не почато {len(d['not_started'])}[/warn]")
    if notes:
        bits.append(f"нотатників {s.get('notes_sent', 0)}")
    console.print(" · ".join(bits))
    temp = f"{d.get('sec')} с, {d.get('jobs')} одночасно"
    if d.get("per_min"):
        temp += f", {d['per_min']} справ/хв"
    if d.get("complete_sec_median") is not None:
        temp += f"; перевірка на сервері ~{d['complete_sec_median']} с на справу"
    if d.get("waited_sec"):
        temp += f"; чекали на стелю пулу {d['waited_sec'] / 60:.0f} хв"
    console.print(f"[dim]{temp}[/dim]")
    for r in d.get("rows") or []:
        if r.get("ok"):
            continue
        first = (str(r.get("error") or "").strip().splitlines() or ["?"])[0]
        console.print(f"  [bad]✗[/bad] {_e(r.get('shifra') or r.get('case'))} · "
                      f"{_e(de_vpalo(r))}: {_e(first)}")
    if d.get("failed") and d.get("steps_log"):
        console.print(f"[dim]кожен крок заливки з кодом відповіді: {_e(d['steps_log'])}[/dim]")
    console.print("\n[dim]що справді в пулі: nysh share sync[/dim]")
    _notes(env)
    _push_exit(env, dry_run=dry_run)


def _push_exit(env: Any, *, dry_run: bool) -> None:
    """Код 1, якщо пачку віддано не всю.

    🔴 Справи, що не спакувались чи не залились, і непочаті через стелю пулу
    друкувались червоним рядком, а код виходу лишався 0: нічний
    `nysh share push --ready && …` вважав пачку відданою. `nysh get` і
    `share zabraty` на неповноті виходять з 1 — тут так само. Конверт не
    міняється: `ok` — команда відпрацювала, правда про справи — у `failed`
    і `not_started`.
    """
    d = env.data or {}
    if not dry_run and (d.get("failed") or d.get("not_started")):
        raise typer.Exit(code=1)


def _proba_tablytsia(d: dict[str, Any]) -> None:
    """Таблиця карток проби: шифра · назва · роки · кадри · голоси · що не так."""
    from rich.table import Table

    tab = Table(show_lines=False, pad_edge=False)
    for col in ("", "шифра", "назва", "роки", "кадри", "голоси", "примітки"):
        tab.add_column(col)
    for r in d.get("rows") or []:
        k = r.get("kartka") or {}
        prym = []
        if r.get("error"):
            prym.append(f"[bad]{_e(str(r['error']).splitlines()[0][:160])}[/bad]")
        if k.get("partial"):
            prym.append(f"неповна: {_e(k['partial'])}")
        if k.get("skipped_runs"):
            prym.append(f"без голосів: {_e(', '.join(k['skipped_runs']))}")
        prym += [f"[warn]{_e(x)}[/warn]" for x in k.get("opys") or []]
        tab.add_row("[ok]✓[/ok]" if r.get("ok") else "[bad]✗[/bad]",
                    _e(k.get("shifra") or r.get("shifra") or r.get("case")),
                    _e(k.get("title") or ""), _e(k.get("years") or "—"),
                    _e(str(k.get("frames") or "—")),
                    _e(", ".join(k.get("runs") or [])), "\n".join(prym))
    console.print(tab)
    gotovi = (d.get("summary") or {}).get("probno", 0)
    console.print(f"готові до віддачі [bold]{gotovi}[/bold] з {d.get('total')} · "
                  f"[dim]{d.get('sec')} с, {d.get('jobs')} одночасно · нічого не "
                  f"записано й не залито (--dry-run)[/dim]")


@app.command("withdraw")
def withdraw_cmd(
    contribution: int = typer.Argument(..., help="номер вашого внеску в Супрязі"),
    why: str = typer.Option(..., "--why", help="чому — побачить модератор"),
    base: str = typer.Option("", "--base", help="інша адреса пулу"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Забрати свій внесок із Супряги: не та справа, хибна шифра, віддавати не можна.

    Поки внеском ніхто не скористався — одразу. Перевірено чи до справи пишуть
    нотатки інші — запит модерації, рішення прийде сповіщенням. Нічого не
    видаляється. Хибну шифру після цього виправляє звичайний `share publish`
    під правильною.
    """
    from nyshporka import ops as O

    _kliuch_abo_vkhid(as_json)
    env = O.call("share.withdraw", {"contribution": contribution, "why": why, "base": base})
    if _answer(env, as_json):
        return
    d = env.data or {}
    if d.get("withdrawn"):
        console.print(f"[ok]внесок {_e(contribution)} відкликано[/ok] — {_e(d.get('text', ''))}")
    else:
        console.print(f"[warn]{_e(d.get('text') or 'запит чекає модерації')}[/warn]")


def _kliuch_abo_vkhid(as_json: bool) -> None:
    """Ключа ще немає — у діалозі одразу пропонуємо під'єднатись.

    Шукати, качати й віддавати пул пускає лише з ключем, тож без нього
    команда однаково впала б — краще спитати до, ніж показати помилку після.
    У скрипті (`--json`, не термінал) питати нікого: там лишається звичайна
    відмова з підказкою `nysh share login`.
    """
    import sys

    import click

    from nyshporka.share import upload

    # 🔴 Обидва потоки, а не лише stdin: на Windows пристрій `NUL` відповідає
    # `isatty() = True`, а саме його агенти дають командам на вхід. Питання
    # ішло в порожнечу, і команда обривалась голим «Aborted.» — агент читав
    # це як завгодно, зокрема як «Супряга ще в розробці».
    if upload.token() or as_json or not (sys.stdin.isatty() and sys.stdout.isatty()):
        return
    try:
        if typer.confirm("Нишпорка ще не під'єднана до Супряги. Під'єднати зараз?",
                         default=True):
            _login(base_site="", open_browser=True)
    except click.exceptions.Abort:
        # Відповіді немає (кінець вводу чи Ctrl+C). Не обриваємось мовчки:
        # далі операція сама скаже, що бракує ключа і як його дістати.
        console.print()


def _login(*, base_site: str, open_browser: bool) -> None:
    from nyshporka.share import login as L
    from nyshporka.share.upload import UploadError

    def _pokazaty(url: str) -> None:
        if open_browser:
            console.print("Відкриваю браузер. Якщо він не відкрився, перейдіть сюди:")
        else:
            console.print("Відкрийте в браузері на ЦІЙ машині:")
        console.print(f"  {_e(url)}")
        console.print("[dim]Чекаю на вхід… (Ctrl+C — скасувати)[/dim]")

    try:
        L.login(site=base_site, open_browser=open_browser, on_url=_pokazaty)
    except UploadError as exc:
        console.print(f"[bad]✗ {_e(exc)}[/bad]")
        raise typer.Exit(code=1) from exc
    console.print("[ok]✓ Ключ отримано й покладено у сховище ключів системи.[/ok]")


@app.command("login")
@route("share login", skill="share-case", mutates=True,
       when="увійти в Супрягу: ключ на цю машину")
def login_cmd(
    site: str = typer.Option("", "--site", help="інша адреса сайту Супряги"),
    no_browser: bool = typer.Option(False, "--no-browser",
                                    help="не відкривати браузер, лише надрукувати адресу"),
) -> None:
    """Увійти в Супрягу: браузер, одна кнопка — і ключ у Нишпорці.

    На сторінці можна увійти поштою чи Google або анонімно. Ключ Нишпорка
    забирає сама й кладе у сховище ключів системи — ні в простір, ні на екран.
    """
    _login(base_site=site, open_browser=not no_browser)


@app.command("logout")
@route("share logout", tier="rare", skill="share-case", mutates=True)
def logout_cmd() -> None:
    """Прибрати ключ Супряги з цієї машини."""
    from nyshporka.share import login as L
    from nyshporka.share.upload import UploadError

    try:
        was = L.forget()
    except UploadError as exc:
        console.print(f"[bad]✗ {_e(exc)}[/bad]")
        raise typer.Exit(code=1) from exc
    console.print("ключ прибрано" if was else "[dim]ключа на цій машині й не було[/dim]")


@app.command("inspect")
def inspect_cmd(
    src: str = typer.Argument(..., help="файл пакета або адреса"),
    hash_frames: bool = typer.Option(False, "--hash", help="звірити кадри хешем"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Що в пакеті — без розпакування: заява, ворота, прив'язка до кадрів."""
    from nyshporka import ops as O

    env = O.call("share.inspect", {"src": src, "hash_frames": hash_frames})
    if _answer(env, as_json):
        return
    d = env.data or {}
    console.print(f"[bold]{_e(d.get('shifra') or '—')}[/bold] · сторінок {_e(d.get('pages'))} "
                  f"з {_e(d.get('frames') or '?')} кадрів · "
                  f"{_e(', '.join(str(x) for x in d.get('models') or []))}")
    pub = d.get("publisher") or {}
    if pub:
        who = pub.get("handle") or "без імені"
        contact = f" · {pub['contact']}" if pub.get("contact") else ""
        console.print(f"зібрав: {_e(who)}{_e(contact)}")
    al = d.get("alignment") or {}
    console.print(f"прив'язка: [bold]{_e(al.get('label'))}[/bold] — {_e(al.get('why'))}")
    _show_gates(d.get("gates") or {})
    for r in d.get("refs") or []:
        console.print(f"  джерело: {_e(r.get('source'))} {_e(r.get('ref'))} "
                      f"{_e(r.get('url') or '')}")
    for x in d.get("links") or []:
        console.print(f"  посилання: {_e(x.get('label') or '')} {_e(x.get('url') or '')}")
    if d.get("note"):
        # 🔴 Нотатка чужа. Відбивається як цитата й ніколи не зливається з
        # нашими підказками: її писала стороння людина, а читає часто агент.
        console.print("\n[dim]нотатка автора пакета (сторонній текст):[/dim]")
        for line in str(d["note"]).splitlines():
            console.print(f"  │ {_e(line)}")
    _notes(env)


@app.command("import")
def import_cmd(
    src: str = typer.Argument(..., help="файл пакета або адреса"),
    hash_frames: bool = typer.Option(False, "--hash", help="звірити кадри хешем"),
    force: bool = typer.Option(False, "--force",
                               help="прийняти попри ворота або замінити раніше "
                                    "прийнятий пакет (своє прочитання не "
                                    "перезаписується ніколи)"),
    sha256: str = typer.Option("", "--sha256",
                               help="очікуваний sha256 (з рядка каталогу): "
                                    "підмінений файл не приймається"),
    require: str = typer.Option("", "--require",
                                help="найслабша прив'язка, яку приймати: exact | by-name | "
                                     "by-position | text-only; порожньо — з профілю"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Прийняти чужий пакет: прогони лягають туди ж, де своє прочитане."""
    from nyshporka import ops as O

    env = O.call("share.import", {"src": src, "hash_frames": hash_frames,
                                  "force": force, "sha256": sha256, "require": require})
    if _answer(env, as_json):
        return
    d = env.data or {}
    al = d.get("alignment") or {}
    console.print(f"прийнято: [bold]{_e(d.get('shifra') or '—')}[/bold] · "
                  f"сторінок {_e(d.get('pages'))} · прогонів {len(d.get('runs') or [])}")
    console.print(f"прив'язка до кадрів: [bold]{_e(al.get('label'))}[/bold] — "
                  f"{_e(al.get('why'))}")
    if d.get("proof"):
        console.print(f"пакет збережено як доказ: {_e(d['proof'])}")
    console.print("[dim]щоб пошук побачив прийняте: nysh text index[/dim]")
    _notes(env)


@app.command("drop")
def drop_cmd(
    target: str = typer.Argument(..., help="справа, шифра або прогін (прогін — уся справа)"),
    drop_inbox: bool = typer.Option(False, "--drop-inbox",
                                    help="прибрати й пакет-доказ з data/share/inbox"),
    confirm: bool = typer.Option(False, "--confirm", help="справді зняти; без нього — перегляд"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Зняти прийняте з Супряги: прогони пакета, текст у сторі, сліди в обліку.

    Без --confirm лише показує, що буде прибрано. Власні прогони не чіпаються.
    """
    from nyshporka import ops as O

    env = O.call("share.drop", {"target": target, "drop_inbox": drop_inbox,
                                "confirm": confirm})
    if _answer(env, as_json):
        return
    d = env.data or {}
    verb = "знято" if d.get("dropped") else "буде знято"
    console.print(f"{verb} прогонів [bold]{len(d.get('runs') or [])}[/bold]: "
                  f"{_e(', '.join((d.get('runs') or [])[:8]))}")
    for i in d.get("imports") or []:
        console.print(f"  прийом {_e(i.get('at'))}: {_e(i.get('shifra'))} · "
                      f"від {_e(i.get('publisher') or 'без імені')}")
    if d.get("dropped"):
        console.print(f"[dim]стор: −{d.get('store', 0)} прогонів · індекс декоду: "
                      f"−{d.get('decode_index', 0)} · Бібліотека "
                      f"{'перезібрана' if d.get('library') else 'без змін'}[/dim]")
    _notes(env)


@app.command("thanks")
def thanks_cmd(
    case: str = typer.Argument("", help="справа, взята з Супряги (шифра, ключ чи прогін); "
                                        "без неї — ваші поставлені й отримані серця"),
    reason: str = typer.Option("", "--za", help="за що: код із переліку, який друкує перегляд"),
    note: str = typer.Option("", "--note", help="слова авторові (за бажанням, до 1000 знаків)"),
    confirm: bool = typer.Option(False, "--confirm", help="справді поставити; без нього — перегляд"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Залізне серце: подякувати авторові справи, яку ви взяли з Супряги.

    Одна справа за раз. Без --confirm лише показує, кому дякуєте й за що можна.
    """
    from nyshporka import ops as O

    env = O.call("share.thanks", {"case": case, "reason": reason, "note": note,
                                  "confirm": confirm})
    if _answer(env, as_json):
        return
    d = env.data or {}
    if not case.strip():
        console.print(f"залізних сердець: поставлено [bold]{d.get('given', 0)}[/bold] · "
                      f"отримано [bold]{d.get('received', 0)}[/bold] · "
                      f"на сьогодні лишилось {d.get('left', 0)} з {d.get('per_day', 0)}")
        names = {r["code"]: r["name"] for r in d.get("reasons") or []}
        for title, rows in (("отримані", d.get("received_items")), ("поставлені", d.get("given_items"))):
            for r in rows or []:
                console.print(f"  {title} · {_e(str(r.get('at') or '')[:10])} · {_e(r.get('shifra'))}: "
                              f"{_e(names.get(str(r.get('reason')), ''))}"
                              + (f" — «{_e(r['note'])}»" if title == "отримані" and r.get("note") else ""))
        return
    who = ", ".join(d.get("authors") or [])
    if n := int(d.get("authors_unnamed") or 0):
        who = f"{who} і ще {n} без підпису" if who else "автор без підпису"
    if d.get("sent"):
        console.print(f"залізне серце поставлено: [bold]{_e(d.get('shifra'))}[/bold] · {_e(who)}")
        if d.get("note"):
            console.print("слова авторові підуть після перевірки")
        console.print(f"[dim]на сьогодні лишилось {d.get('left', 0)} з {d.get('per_day', 0)}[/dim]")
        return
    console.print(f"[bold]{_e(d.get('shifra'))}[/bold] {_e(d.get('title') or '')} · {_e(who)}")
    if d.get("state") == "mozhna":
        console.print("за що можна подякувати:")
        for r in d.get("reasons") or []:
            console.print(f"  [bold]{_e(r['code'])}[/bold] — {_e(r['name'])}")
        console.print("[dim]поставити: nysh share thanks <справа> --za <код> --confirm · лишилось "
                      f"{d.get('left', 0)} з {d.get('per_day', 0)}[/dim]")
    elif d.get("state") == "vzhe":
        console.print("за цю справу ви вже подякували залізним серцем")
    else:
        console.print(_e(d.get("text") or ""))
    _notes(env)


@app.command("geometry")
def geometry_cmd(
    src: str = typer.Argument(..., help="пакет .geom.nyshtext або адреса"),
    force: bool = typer.Option(False, "--force",
                               help="перезаписати наявну геометрію або покласти її "
                                    "попри неточну прив'язку кадрів"),
    reindex: bool = typer.Option(True, "--index/--no-index",
                                 help="одразу перебудувати стор"),
    sha256: str = typer.Option("", "--sha256", help="очікуваний sha256 пакета"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Докласти геометрію рядків до вже прийнятого тексту.

    Другий файл того самого внеску: рамки рядків на аркушах. Має сенс лише
    тому, у кого ті самі кадри — тоді кроп ріже саме той рядок.
    """
    from nyshporka import ops as O

    env = O.call("share.geometry", {"src": src, "force": force,
                                    "reindex": reindex, "sha256": sha256})
    if _answer(env, as_json):
        return
    d = env.data or {}
    console.print(f"геометрія: [bold]{_e(d.get('shifra') or '—')}[/bold] · "
                  f"сторінок {_e(d.get('pages'))} · прогонів {len(d.get('runs') or [])}")
    if d.get("indexed"):
        console.print(f"стор оновлено: {_e(', '.join(d['indexed']))}")
    else:
        console.print("[dim]щоб кроп побачив рамки: nysh text index[/dim]")
    _notes(env)


@app.command("pull")
def pull_cmd(
    query: str = typer.Argument("", help="шифра, номер справи або назва місця"),
    base: str = typer.Option("", "--base", help="інша адреса каталогу"),
    take: bool = typer.Option(False, "--take",
                              help="прийняти, якщо збіг рівно один; з --vydannia — "
                                   "усі знайдені роки"),
    vydannia: str = typer.Option("", "--vydannia",
                                 help="код друкованого видання (PEV, BEV, KHEV…): "
                                      "усі його роки одним викликом"),
    years: str = typer.Option("", "--years", help="роки видання: «1880» або «1862-1905»"),
    force: bool = typer.Option(False, "--force",
                               help="з --take: перекласти вже взяте новішим (одна "
                                    "справа, серія чи видання); своє прочитання не "
                                    "береться й так; ворота діють як завжди (прийняти "
                                    "попри них — share import <адреса> --force)"),
    repo: str = typer.Option("", "--repo", help="серія: архів («RGIA», «ДАХмО»)"),
    fond: str = typer.Option("", "--fond", help="серія: фонд; з --take — уся серія"),
    opys: str = typer.Option("", "--opys", help="серія: опис; порожньо — усі описи"),
    segment: str = typer.Option("", "--segment",
                                help="справа сегментами (картотека): лише сегмент, "
                                     "що покриває ці літери, напр. «Дал»"),
    z_fayla: str = typer.Option("", "--z-fayla",
                                help="файл зі списком (по рядку: шифра справи "
                                     "«ЦДІАК 127-1012-8» або серія «ЦДІАК 57-2» / "
                                     "«ЦДІАК 57»; # — коментар): знайти й з "
                                     "--take прийняти все одним процесом"),
    require: str = typer.Option("", "--require",
                                help="найслабша прив'язка, яку приймати: exact | by-name | "
                                     "by-position | text-only; порожньо — з профілю"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Знайти справу в каталозі пулу — і за потреби одразу прийняти.

    Без запиту — огляд пулу за серіями (архів · фонд · опис). Серія:
    `nysh share pull --repo RGIA --fond 592 --opys 25 --take` бере всі її
    справи одним викликом. Список шифр з різних фондів — `--z-fayla <файл>
    --take`: один процес на весь список, а не процес на кожну справу.
    Друковане видання: `--vydannia PEV --take`. Прийняте одразу йде в
    текстовий стор.
    """
    from pathlib import Path

    from nyshporka import ops as O

    _kliuch_abo_vkhid(as_json)
    shyfry: list[str] = []
    if z_fayla:
        p = Path(z_fayla)
        if not p.is_file():
            console.print(f"[red]немає файла зі списком: {_e(z_fayla)}[/red]")
            raise typer.Exit(2)
        shyfry = [s.strip() for s in p.read_text(encoding="utf-8-sig").splitlines()
                  if s.strip() and not s.lstrip().startswith("#")]
    env = O.call("share.pull", {"query": query, "base": base, "take": take,
                                "vydannia": vydannia, "years": years, "force": force,
                                "repo": repo, "fond": fond, "opys": opys,
                                "segment": segment, "shyfry": shyfry,
                                "require": require})
    if _answer(env, as_json):
        return
    d = env.data or {}
    if "list" in d:
        console.print(f"у списку шифр [bold]{d['list']}[/bold] · у пулі знайдено "
                      f"{d.get('found', 0)} · не взято зі списку {len(d.get('missing') or [])}")
        for q, n in (d.get("series_cases") or {}).items():
            console.print(f"  серія {_e(q)}: справ у пулі {n}")
        for m in d.get("missing") or []:
            console.print(f"  [dim]{_e(m.get('shifra'))} — {_e(m.get('why'))}[/dim]")
        imp = d.get("imported")
        if imp is not None:
            runs = sum(len(i.get("runs") or []) for i in imp)
            console.print(f"прийнято справ [bold]{len(imp)}[/bold] · прогонів {runs}"
                          + (f" · у сторі {d['indexed']}" if "indexed" in d else ""))
            skipped = d.get("skipped_local") or []
            if skipped:
                console.print(f"[dim]уже прочитано тут — не брав: {len(skipped)}[/dim]")
        _notes(env)
        return
    if "series" in d:
        console.print(f"каталог: {_e(d.get('catalog'))} · пакетів [bold]"
                      f"{_e(d.get('count'))}[/bold]")
        for g in d["series"]:
            opys_s = f"-{g['opys']}" if g.get("opys") else ""
            name = f"{g['repo']} {g['fond']}{opys_s}"
            console.print(f"  {_e(name):<18} "
                          f"справ {g['cases']:>4} · стор. {g['pages']:>7}"
                          + (f" · {_e(g['years'])}" if g.get("years") else "")
                          + f" · {_e(', '.join(g.get('publishers') or []) or '—')}")
        if d.get("local"):
            loc = d["local"]
            console.print(f"\nна цій машині вже прочитано справ {loc['have']}"
                          + (f" · можливо прочитано (прогін без ключа) {loc['maybe']}"
                             if loc.get("maybe") else "")
                          + (f" · бракує [bold]{loc['missing']}[/bold] — їх і візьме --take"
                             if loc.get("missing") else " · бракує 0 — брати нічого"))
        imp = d.get("imported") or []
        if imp:
            runs = sum(len(i.get("runs") or []) for i in imp)
            console.print(f"\nприйнято справ [bold]{len(imp)}[/bold] · прогонів {runs}"
                          + (f" · у сторі {d['indexed']}" if "indexed" in d else ""))
        _notes(env)
        return
    if vydannia:
        yrs = d.get("years") or []
        console.print(f"видання [bold]{_e(d.get('vydannia'))}[/bold] у пулі: "
                      f"років {len(yrs)}"
                      + (f" ({yrs[0]}–{yrs[-1]})" if yrs else ""))
        for i in d.get("imported") or []:
            console.print(f"  ← {_e(i.get('year'))}: {_e(i.get('pages'))} стор. · "
                          f"{_e(i.get('case_key'))}")
        _notes(env)
        return
    console.print(f"каталог: {_e(d.get('catalog'))} · пакетів {_e(d.get('of'))} · "
                  f"збігів [bold]{_e(d.get('count'))}[/bold]")
    for r in (d.get("found") or [])[:20]:
        console.print(f"  {_e(r.get('shifra')):<24} {_e(r.get('pages')):>6} стор. · "
                      f"{_e(r.get('models') or '—')} · {_e(r.get('publisher') or '—')}")
    imp = d.get("imported")
    if isinstance(imp, dict):
        console.print(f"\nприйнято: [bold]{_e(imp.get('shifra'))}[/bold] · "
                      f"прив'язка {_e((imp.get('alignment') or {}).get('label'))}")
    elif imp:
        # 🔴 Справа сегментами (`_take_segments`) і серія віддають СПИСОК пакетів,
        # одиночний прийом — словник. Доти друк чекав лише словник і падав
        # `'list' object has no attribute 'get'` уже ПІСЛЯ прийому (13 сегментів
        # ANRM 134-2-229, 02.12.2026): дані лягали, а команда казала «помилка».
        pages = sum(int(i.get("pages") or 0) for i in imp)
        console.print(f"\nприйнято пакетів [bold]{len(imp)}[/bold] · стор. {pages}")
        for i in imp:
            al = i.get("alignment")
            al = al.get("label") if isinstance(al, dict) else al
            console.print(f"  ← {_e(i.get('label') or i.get('case_key'))}: "
                          f"{_e(i.get('pages'))} стор. · прив'язка {_e(al)}")
    geo = d.get("geometry")
    for g in (geo if isinstance(geo, list) else [geo] if geo else []):
        console.print(f"геометрія: сторінок {_e(g.get('pages'))} · кроп готовий")
    _notes(env)


@app.command("list")
def list_cmd(
    mine: bool = typer.Option(False, "--mine",
                              help="мої внески в пулі: номери (для --replaces і "
                                   "withdraw), стан, дублі"),
    shared: bool = typer.Option(False, "--shared", help="лише прийняте"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Журнал обміну: що звідки прийшло і що куди пішло."""
    from nyshporka import ops as O

    what = "mine" if mine and not shared else "shared" if shared and not mine else "all"
    env = O.call("share.list", {"what": what})
    if _answer(env, as_json):
        return
    d = env.data or {}
    rows = d.get("rows") or []
    if d.get("source") == "pool":
        _list_mine(rows)
        _notes(env)
        return
    if not rows:
        console.print("журнал порожній — нічого ще не пакували й не приймали")
        _notes(env)
        return
    for r in rows[:40]:
        mark = {"pack": "→", "import": "←", "geometry": "◆"}.get(
            str(r.get("event") or ""), "·")
        who = r.get("publisher") or ""
        tail = f" від {_e(who)}" if who else ""
        console.print(f"{mark} {_e(str(r.get('at'))[:16])}  "
                      f"{_e(r.get('shifra') or '—'):<24} "
                      f"{_e(r.get('pages') or 0):>6} стор.{tail}")
    if len(rows) > 40:
        console.print(f"[dim]… і ще {len(rows) - 40}[/dim]")
    _notes(env)


#: Стан внеску в пулі — людськими словами.
_STAN_VNESKU = {"chynnyi": "у пулі", "zamineno": "замінено", "vidklykano": "забрано",
                "skhovano": "сховано", "nedolyto": "не долито"}


def _list_mine(rows: list[dict[str, Any]]) -> None:
    """Свої внески з пулу: номер першим — його беруть `--replaces` і `withdraw`."""
    if not rows:
        console.print("у пулі ваших внесків немає")
        return
    for r in rows:
        stan = _STAN_VNESKU.get(str(r.get("state") or ""), str(r.get("state") or "?"))
        if r.get("replaced_by"):
            stan += f" → {r['replaced_by']}"
        if r.get("duplicate_of"):
            stan = f"[warn]дубль: новіший {r['duplicate_of']}[/warn]"
        console.print(f"{_e(r.get('id')):>7}  {_e(str(r.get('created_at') or '')[:10])}  "
                      f"{_e(r.get('shifra') or '—'):<28} {_e(r.get('pages') or 0):>6} стор."
                      f"  {stan}", highlight=False)


@app.command("stats")
def stats_cmd(
    catalog: bool = typer.Option(False, "--catalog", help="ще й зведення по пулу"),
    base: str = typer.Option("", "--base", help="інша адреса каталогу"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Хто що коли: обмін цієї машини, а з `--catalog` — і весь пул."""
    from nyshporka import ops as O

    env = O.call("share.stats", {"catalog": catalog, "base": base})
    if _answer(env, as_json):
        return
    d = env.data or {}
    loc = d.get("local") or {}
    p, i = loc.get("packed") or {}, loc.get("imported") or {}
    console.print(f"спаковано: справ [bold]{p.get('cases', 0)}[/bold] · "
                  f"сторінок {p.get('pages', 0)} · {_mb(p.get('bytes', 0))}")
    console.print(f"прийнято:  справ [bold]{i.get('cases', 0)}[/bold] · "
                  f"сторінок {i.get('pages', 0)} · {_mb(i.get('bytes', 0))}")
    for row in loc.get("from") or []:
        console.print(f"  від {_e(row['publisher'])}: справ {row['cases']}")
    cat = d.get("catalog")
    if cat:
        console.print(f"\nпул ({_e(d.get('catalog_url'))}): справ "
                      f"[bold]{_e(cat.get('cases'))}[/bold] · сторінок {_e(cat.get('pages'))}")
        for row in (cat.get("publishers") or [])[:10]:
            console.print(f"  {_e(row.get('publisher')):<20} справ {_e(row.get('cases')):>4} · "
                          f"сторінок {_e(row.get('pages'))}")
        for row in (cat.get("fonds") or [])[:10]:
            console.print(f"  {_e(row.get('fond')):<20} справ {_e(row.get('cases'))}")
    _notes(env)


def _pidkazka(d: dict[str, Any]) -> None:
    """Підказка з паспорта, якщо сервер її дав; решти паспорта клієнт не читає."""
    pasport = d.get("pasport")
    if isinstance(pasport, dict) and pasport.get("pidkazka"):
        console.print(f"  {_e(pasport['pidkazka'])}", highlight=False)


def _stan_vyklyku(v: dict[str, Any]) -> None:
    """Стан словами сервера; код лише тоді, коли слів немає (старіший сервер)."""
    stan = v.get("povidomlennia") or v.get("stan")
    console.print(f"виклик [bold]{_e(v.get('id'))}[/bold] · {_e(stan)}", highlight=False)


@app.command("vyklyky")
@route("share vyklyky", skill="share-case",
       when="які операції пул виконує на сервері, що можна запустити")
def vyklyky_cmd(
    base: str = typer.Option("", "--base", help="інша адреса пулу"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Операції, які пул виконує на сервері: перелік і підписи дає сервер."""
    from nyshporka import ops as O

    env = O.call("share.vyklyky", {"base": base})
    if _answer(env, as_json):
        return
    d = env.data or {}
    if d.get("tekst"):
        console.print(_e(d["tekst"]), highlight=False)
    for o in d.get("operatsii") or []:
        znak = "[ok]✓[/ok]" if o.get("dozvoleno") else "[dim]✗[/dim]"
        console.print(f"{znak} [bold]{_e(o.get('kod'))}[/bold] — {_e(o.get('nazva'))}",
                      highlight=False)
        if o.get("opys"):
            console.print(f"    {_e(o['opys'])}", highlight=False)
        if o.get("povidomlennia"):
            console.print(f"    {_e(o['povidomlennia'])}", highlight=False)
    _notes(env)


@app.command("vyklyk")
@route("share vyklyk", skill="share-case",
       when="запустити операцію пулу на сервері, стежити за нею й забрати файли")
def vyklyk_cmd(
    operatsiia: str = typer.Argument(..., help="код операції з `share vyklyky`"),
    param: list[str] = typer.Option([], "--param", help="параметр ключ=значення (можна повторювати)"),
    kliuch: str = typer.Option("", "--kliuch", help="ключ повторності (типово — свій, новий)"),
    stezhyty: bool = typer.Option(False, "--stezhyty", help="дочекатись кінця й забрати файли"),
    do: str = typer.Option("", "--do", help="тека для файлів з --stezhyty (типово supriaha-<номер>)"),
    base: str = typer.Option("", "--base", help="інша адреса пулу"),
    arkhiv: str = typer.Option("", "--arkhiv", help="архів для шифрів плівки, якщо джерело його не назвало"),
    bez_rozkladky: bool = typer.Option(False, "--bez-rozkladky", help="лишити плівку цілою текою"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Запустити іменовану операцію на сервері; друкує номер виклику й стан."""
    from nyshporka import ops as O

    env = O.call("share.vyklyk", {"operatsiia": operatsiia, "param": param, "kliuch": kliuch,
                                  "stezhyty": stezhyty, "do": do, "base": base,
                                  "arkhiv": arkhiv, "bez_rozkladky": bez_rozkladky})
    if _answer(env, as_json):
        return
    d = env.data or {}
    v = d.get("vyklyk") if stezhyty else d
    _stan_vyklyku(v or {})
    if stezhyty:
        z = d.get("zabrano") or {}
        console.print(f"забрано архівів [bold]{_e(z.get('arkhiviv', 0))}[/bold] · файлів "
                      f"{_e(z.get('fayliv', 0))} (нових {_e(z.get('novykh', 0))}) → {_e(z.get('teka'))}",
                      highlight=False)
        _pidkazka(z)
        _druk_rozkladky(z.get("rozkladka"))
    _notes(env)


@app.command("vyklyk-stan")
@route("share vyklyk-stan", skill="share-case", when="як там мій виклик на сервері Супряги")
def vyklyk_stan_cmd(
    vyklyk: int = typer.Argument(..., help="номер виклику"),
    base: str = typer.Option("", "--base", help="інша адреса пулу"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Стан свого виклику."""
    from nyshporka import ops as O

    env = O.call("share.vyklyk_stan", {"vyklyk": vyklyk, "base": base})
    if _answer(env, as_json):
        return
    _stan_vyklyku({"id": vyklyk, **(env.data or {})})
    _notes(env)


#: Блоки результату, що їх клієнт уміє друкувати рядками: (ключ, підпис).
BLOKY_REZULTATU = (("repeated", "кілька разів або кількома голосами"), ("single", "поодинокі"),
                   ("weak", "слабкі"), ("noise", "шум"), ("rejected", "позначені вами"))


def _druk_kartok(r: dict[str, Any]) -> None:
    """Картки (`items` з `book` і `lines`): книга рядком, під нею рядки з номерами груп."""
    console.print(f"[bold]{_e(r.get('surname'))}[/bold] · {_e(r.get('status'))} · книг "
                  f"{_e(r.get('books_total'))} · переглянуто до проходу "
                  f"{_e(r.get('reviewed_upto') or '—')}, останній {_e(r.get('last_pass'))}",
                  highlight=False)
    for kr in r.get("items") or []:
        kn = kr.get("book") or {}
        roky = "–".join(str(x) for x in dict.fromkeys(kn.get("years") or []) if x)
        mitky = "".join(f" · {m}" for m, tak in (("нове", kr.get("new")), ("ваша", kr.get("own")))
                        if tak)
        console.print(f"\n[bold]{_e(kn.get('shifra'))}[/bold] {_e(roky)} ×{_e(kr.get('times'))}"
                      f"{mitky} · {_e(kn.get('title'))}", highlight=False)
        for rd in kr.get("lines") or []:
            ids = rd.get("group_ids") or []
            nomery = ",".join(map(str, ids[:5])) + (f",…+{len(ids) - 5}" if len(ids) > 5 else "")
            console.print(f"  #{_e(nomery)} ×{_e(rd.get('times'))} стор. {_e(rd.get('page'))} · "
                          f"{_e(rd.get('line'))}", highlight=False)
        if kr.get("more_lines"):
            console.print(f"  [dim]ще рядків: {_e(kr['more_lines'])}[/dim]", highlight=False)
    if r.get("next") is not None:
        console.print(f"\n[dim]далі: --param from={_e(r['next'])}, або все у файл: "
                      f"--vse --do <файл.jsonl>[/dim]", highlight=False)


@app.command("vyklyk-rezultat")
@route("share vyklyk-rezultat", skill="share-case",
       when="весь результат готового виклику; велику видачу — у файл сторінками, щоб розібрати")
def vyklyk_rezultat_cmd(
    vyklyk: int = typer.Argument(..., help="номер виклику"),
    param: list[str] = typer.Option([], "--param", help="параметр видачі ключ=значення (view=books, new=1)"),
    vse: bool = typer.Option(False, "--vse", help="усі сторінки результату, у файл (--do)"),
    do: str = typer.Option("", "--do", help="файл JSONL: шапка й по рядку на книгу чи групу"),
    base: str = typer.Option("", "--base", help="інша адреса пулу"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Повний результат готового виклику. Групи друкуються рядками з номером для вердикту;
    велика видача — у файл (`--vse --do`), щоб розбирати порціями."""
    import json

    from nyshporka import ops as O

    env = O.call("share.vyklyk_rezultat", {"vyklyk": vyklyk, "param": param, "vse": vse,
                                           "do": do, "base": base})
    if _answer(env, as_json):
        return
    if do:
        d = env.data or {}
        sh = d.get("header") or {}
        console.print(f"у файлі {_e(d.get('fayl'))}: {_e(d.get('elementiv'))} рядків за "
                      f"{_e(d.get('storinok'))} сторінок"
                      + (f" · останній прохід {_e(sh['last_pass'])}" if sh.get("last_pass") else ""),
                      highlight=False)
        _notes(env)
        return
    r = (env.data or {}).get("rezultat") or {}
    if isinstance(r.get("items"), list) and r.get("view") == "books":
        _druk_kartok(r)
        _notes(env)
        return
    if not any(k in r for k, _ in BLOKY_REZULTATU):
        console.print(_e(json.dumps(r, ensure_ascii=False, indent=1)), highlight=False)
        _notes(env)
        return
    console.print(f"[bold]{_e(r.get('surname'))}[/bold] · {_e(r.get('status'))}", highlight=False)
    for kliuch, pidpys in BLOKY_REZULTATU:
        hrupy = r.get(kliuch) or []
        if not hrupy:
            continue
        console.print(f"\n[bold]{_e(pidpys)}[/bold] ({len(hrupy)})", highlight=False)
        for g in hrupy:
            kn = g.get("book") or {}
            st = g.get("pages") or [None, None]
            vyrok = f" · [ok]{_e(g['verdict'])}[/ok]" if g.get("verdict") else ""
            console.print(f"  #{_e(g.get('group_id'))} {_e(kn.get('shifra'))} · "
                          f"[bold]{_e(g.get('word'))}[/bold] ×{_e(g.get('times'))} · "
                          f"голосів {_e(g.get('voices'))} · стор. {_e(st[0])}–{_e(st[1])}{vyrok}",
                          highlight=False)
            pr = (g.get("example") or {}).get("line")
            if pr:
                console.print(f"    [dim]{_e(pr)}[/dim]", highlight=False)
    if r.get("noise_total", 0) > len(r.get("noise") or []):
        console.print(f"\nшуму всього {_e(r['noise_total'])}", highlight=False)
    d = r.get("denominator")
    if d:
        console.print(f"\nпройдено пакетів {_e(d.get('packages_searched'))} з "
                      f"{_e(d.get('packages_in_pool'))}, сторінок {_e(d.get('pages_searched'))}",
                      highlight=False)
    _notes(env)


@app.command("kartky")
@route("share kartky", skill="share-case",
       when="розібрати вивантажену видачу: картки текстом порціями, які справи канон уже знає")
def kartky_cmd(
    fayl: str = typer.Argument(..., help="файл вивантаження (vyklyk-rezultat --param view=books --vse --do)"),
    porciia: int = typer.Option(300, "--porciia", help="карток у порції"),
    vid: int = typer.Option(0, "--vid", help="з якої картки (без --do)"),
    do: str = typer.Option("", "--do", help="тека: усі порції файлами porciia_<n>.md"),
    bez_kanonu: bool = typer.Option(False, "--bez-kanonu", help="не звіряти справи з каноном"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Картки великої видачі текстом: книга, роки, рядки з номером групи; справа, яку канон
    уже згадує, — з позначкою CANON. Порціями — щоб читати самому чи роздати помічникам."""
    from nyshporka import ops as O

    env = O.call("share.kartky", {"fayl": fayl, "porciia": porciia, "vid": vid, "do": do,
                                  "bez_kanonu": bez_kanonu})
    if _answer(env, as_json):
        return
    d = env.data or {}
    if d.get("fayly"):
        console.print(f"карток {_e(d.get('kartok'))}, справа в каноні — {_e(d.get('v_kanoni'))}, "
                      f"рядків зі сторінкою в каноні — {_e(d.get('riadkiv_storinka_v_kanoni'))}, "
                      f"з аркушем в обліку — {_e(d.get('riadkiv_arkush_v_obliku'))}; "
                      f"порцій {len(d['fayly'])}:", highlight=False)
        for f in d["fayly"]:
            console.print(f"  {_e(f['fayl'])} · K{_e(f['kartky'][0])}–K{_e(f['kartky'][1])}",
                          highlight=False)
        if d.get("osoby"):
            console.print(f"особи канону для помічників ({_e(d['osoby']['osib'])}): "
                          f"{_e(d['osoby']['fayl'])}", highlight=False)
    else:
        console.print(_e(d.get("tekst") or ""), highlight=False)
        if d.get("dali") is not None:
            console.print(f"\n[dim]далі: --vid {_e(d['dali'])}[/dim]", highlight=False)
    _notes(env)


@app.command("filtr")
@route("share filtr", skill="share-case",
       when="розібрати велику видачу Дзеркала: вгору групи, де слово стоїть як прізвище, вниз мотлох")
def filtr_cmd(
    fayl: str = typer.Argument("", help="файл вивантаження (vyklyk-rezultat --param view=groups --vse --do)"),
    do: str = typer.Option("", "--do", help="куди записати впорядкований файл (типово <файл>.filtr.jsonl)"),
    prizvyshche: str = typer.Option("", "--prizvyshche", help="прізвище запиту; типово — з шапки файла"),
    napysannia: list[str] = typer.Option([], "--napysannia", help="написання прізвища (можна кілька, до шести)"),
    potoky: int = typer.Option(2, "--potoky", help="потоків процесора"),
    vahy: bool = typer.Option(False, "--vahy", help="лише завантажити ваги фільтра (~470 МБ)"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Бал кожній групі видачі Дзеркала — «прізвище тут чи ні» — і файл, упорядкований за балом.
    Нічого не прибирає: внизу найімовірніший мотлох, дивитись його останнім."""
    from nyshporka import ops as O

    env = O.call("share.filtr", {"fayl": fayl, "do": do, "prizvyshche": prizvyshche,
                                 "napysannia": napysannia, "potoky": potoky, "vahy": vahy})
    if _answer(env, as_json):
        return
    d = env.data or {}
    if d.get("vahy"):
        console.print(f"ваги фільтра на місці: {_e(d['vahy'].get('teka'))}", highlight=False)
        return
    console.print(f"оцінено {_e(d.get('otsineno'))} ({_e(d.get('vyd'))}) за {_e(d.get('sekund'))} с "
                  f"→ {_e(d.get('fayl'))}", highlight=False)
    if d.get("porozhnikh_vikon"):
        console.print(f"[warn]без рядка прикладу: {_e(d['porozhnikh_vikon'])} — не оцінено, "
                      f"вони в кінці файла[/warn]", highlight=False)
    for pidpys, kl in (("найвищі", "naivyshchi"), ("найнижчі", "naynyzhchi")):
        console.print(f"\n[bold]{pidpys}[/bold]", highlight=False)
        for g in d.get(kl) or []:
            console.print(f"  #{_e(g.get('group_id'))} {_e(g.get('bal'))} "
                          f"[bold]{_e(g.get('word'))}[/bold] [dim]{_e(g.get('line'))}[/dim]",
                          highlight=False)
    _notes(env)


@app.command("vyklyk-dia")
@route("share vyklyk-dia", skill="share-case",
       when="слово людини про рядки результату (шум, сховати), кінець розбору чи закрити виклик")
def vyklyk_dia_cmd(
    vyklyk: int = typer.Argument(..., help="номер виклику"),
    hrupa: list[int] = typer.Option([], "--hrupa", help="номер групи з vyklyk-rezultat (можна кілька)"),
    vyrok: str = typer.Option("", "--vyrok", help="shum (на скані інше слово) · skhovaty (не той) · znyaty"),
    obsiah: str = typer.Option("", "--obsiah", help="riadok — увесь рядок картки, knyha — уся книга"),
    z_fayla: str = typer.Option("", "--z-fayla", help="позначки файлом JSON: [{group_ids, verdict, scope}]"),
    perehlianuto: int | None = typer.Option(None, "--perehlianuto",
                                            help="розбір закінчено до проходу (last_pass)"),
    zakryty: bool = typer.Option(False, "--zakryty", help="закрити виклик: сервер більше його не веде"),
    base: str = typer.Option("", "--base", help="інша адреса пулу"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Позначка групам результату (слово людини, не агента): одній, кільком чи файлом;
    «переглянуто до проходу»; або закрити свій виклик."""
    from nyshporka import ops as O

    env = O.call("share.vyklyk_dia", {"vyklyk": vyklyk, "hrupa": hrupa, "vyrok": vyrok,
                                      "obsiah": obsiah, "z_fayla": z_fayla,
                                      "perehlianuto": perehlianuto,
                                      "zakryty": zakryty, "base": base})
    if _answer(env, as_json):
        return
    d = env.data or {}
    if d.get("closed"):
        console.print(f"виклик {_e(vyklyk)} закрито", highlight=False)
    elif d.get("reviewed_upto") is not None:
        console.print(f"переглянуто до проходу {_e(d['reviewed_upto'])}: далі --param new=1 "
                      "дає лише нове", highlight=False)
    elif d.get("poznacheno"):
        console.print("позначено: " + ", ".join(f"{_e(k)} {_e(v)}" for k, v in d["poznacheno"].items()),
                      highlight=False)
    else:
        console.print(f"група {_e(d.get('group_id'))} · {_e(d.get('verdict') or 'позначку знято')}",
                      highlight=False)
    _notes(env)


@app.command("vyklyk-ramky")
@route("share vyklyk-ramky", skill="share-case",
       when="кропи кандидатів Дзеркала: сторінка, рядок, рамка рядка й кадр джерела")
def vyklyk_ramky_cmd(
    vyklyk: int = typer.Argument(..., help="номер виклику"),
    hrupa: list[int] = typer.Option([], "--hrupa", help="номер групи (можна кілька)"),
    z_kartok: str = typer.Option("", "--z-kartok",
                                 help="файл вивантаження (vyklyk-rezultat … --do): усі групи карток"),
    do: str = typer.Option(..., "--do", help="куди: JSONL, рядок на групу"),
    base: str = typer.Option("", "--base", help="інша адреса пулу"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Рамки рядків груп для кропу. Кадрів сервер не віддає: кадр — з джерела зйомки
    (`source_ref`, `frame`), рамка — у координатах кадру донора (`size`)."""
    from nyshporka import ops as O

    env = O.call("share.vyklyk_ramky", {"vyklyk": vyklyk, "hrupa": hrupa, "z_kartok": z_kartok,
                                        "do": do, "base": base})
    if _answer(env, as_json):
        return
    d = env.data or {}
    console.print(f"рамок {_e(d.get('hrup'))}: з рамкою рядка {_e(d.get('z_ramkoiu'))}, з адресою "
                  f"кадру {_e(d.get('z_kadrom'))}, з помилкою {_e(d.get('pomylok'))} → "
                  f"{_e(d.get('fayl'))}", highlight=False)
    _notes(env)


@app.command("vyklyk-pochaty")
@route("share vyklyk-pochaty", skill="share-case",
       when="людина побачила перелік виклику й згодна його почати")
def vyklyk_pochaty_cmd(
    vyklyk: int = typer.Argument(..., help="номер свого виклику"),
    base: str = typer.Option("", "--base", help="інша адреса пулу"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Почати виклик, що чекав на згоду людини."""
    from nyshporka import ops as O

    env = O.call("share.vyklyk_pochaty", {"vyklyk": vyklyk, "base": base})
    if _answer(env, as_json):
        return
    d = env.data or {}
    console.print(f"виклик {_e(d.get('id'))} · {_e(d.get('povidomlennia') or d.get('stan'))}",
                  highlight=False)
    _notes(env)


@app.command("hotove")
@route("share hotove", skill="share-case",
       when="на старті сесії: чи є незабрані файли зі своїх викликів на сервері Супряги")
def hotove_cmd(
    base: str = typer.Option("", "--base", help="інша адреса пулу"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Що чекає на вас: готове до забору й те, що ще йде."""
    from nyshporka import ops as O

    env = O.call("share.hotove", {"base": base})
    if _answer(env, as_json):
        return
    d = env.data or {}
    hotovo, zhyvi = d.get("hotovo", []), d.get("zhyvi", [])
    if not hotovo and not zhyvi:
        console.print("усе забрано, нічого не чекає", highlight=False)
    for r in hotovo:
        kvapno = " · [warn]строк спливає[/warn]" if r.get("kvapno") else ""
        console.print(f"✓ виклик {_e(r['id'])} · плівка {_e(r.get('plivka'))} · кадрів "
                      f"{_e(r.get('kadriv'))} · забрати до {_e(str(r.get('do'))[:10])}{kvapno}",
                      highlight=False)
    for r in zhyvi:
        console.print(f"… виклик {_e(r['id'])} · {_e(r.get('povidomlennia') or r.get('operatsiia'))}",
                      highlight=False)
    if hotovo:
        console.print("Забрати все: nysh share zabraty --usi --do <тека>", highlight=False)
    _notes(env)


@app.command("vyklyk-skasuvaty")
@route("share vyklyk-skasuvaty", skill="share-case", when="скасувати свій виклик на сервері Супряги")
def vyklyk_skasuvaty_cmd(
    vyklyk: int = typer.Argument(..., help="номер виклику"),
    base: str = typer.Option("", "--base", help="інша адреса пулу"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Скасувати свій виклик."""
    from nyshporka import ops as O

    env = O.call("share.vyklyk_skasuvaty", {"vyklyk": vyklyk, "base": base})
    if _answer(env, as_json):
        return
    _stan_vyklyku({"id": vyklyk, **(env.data or {})})
    _notes(env)


@app.command("dovidka")
@route("share dovidka", skill="share-case",
       when="інструкція сервера Супряги для агента: як користуватись операціями пулу")
def dovidka_cmd(
    base: str = typer.Option("", "--base", help="інша адреса пулу"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Інструкція від сервера для агента."""
    from nyshporka import ops as O

    env = O.call("share.dovidka", {"base": base})
    if _answer(env, as_json):
        return
    console.print(_e((env.data or {}).get("tekst", "")), highlight=False)
    _notes(env)


@app.command("zabraty")
@route("share zabraty", skill="share-case",
       when="забрати готові файли свого виклику з Супряги в теку, зі звіркою кожного файла")
def zabraty_cmd(
    vyklyk: int = typer.Argument(0, help="номер свого виклику"),
    do: str = typer.Option("", "--do", help="тека для файлів (типово supriaha-<номер>)"),
    usi: bool = typer.Option(False, "--usi", help="усе готове, кожен виклик у свою підтеку --do"),
    stezhyty: bool = typer.Option(False, "--stezhyty", help="чекати, доки виклик не скінчиться"),
    base: str = typer.Option("", "--base", help="інша адреса пулу"),
    arkhiv: str = typer.Option("", "--arkhiv", help="архів для шифрів плівки, якщо джерело його не назвало"),
    bez_rozkladky: bool = typer.Option(False, "--bez-rozkladky", help="лишити плівку цілою текою"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Забрати результат свого виклику: архіви, звірка sha256 кожного файла, «забрано».

    Файл ляже в теку лише тоді, коли збігся з переліком сервера; після цього
    сервер прибирає архів зі сховища. Повторний запуск бере лише нове.
    """
    from nyshporka import ops as O

    if usi:
        env = O.call("share.zabraty_usi", {"do": do, "stezhyty": stezhyty, "base": base,
                                           "arkhiv": arkhiv, "bez_rozkladky": bez_rozkladky})
        if _answer(env, as_json):
            return
        d = env.data or {}
        for r in d.get("zabrano", []):
            console.print(f"✓ {_e(r.get('plivka'))} · файлів {_e(r.get('fayliv'))} → {_e(r.get('teka'))}",
                          highlight=False)
        console.print(f"забрано викликів {len(d.get('zabrano', []))} · ще йде {len(d.get('zhyvi', []))}",
                      highlight=False)
        _notes(env)
        return
    if not vyklyk:
        console.print("назвіть номер виклику або додайте --usi", highlight=False)
        raise typer.Exit(2)
    env = O.call("share.zabraty", {"vyklyk": vyklyk, "do": do, "stezhyty": stezhyty, "base": base,
                                   "arkhiv": arkhiv, "bez_rozkladky": bez_rozkladky})
    if _answer(env, as_json):
        return
    d = env.data or {}
    console.print(f"забрано архівів [bold]{_e(d.get('arkhiviv', 0))}[/bold] · файлів "
                  f"{_e(d.get('fayliv', 0))} (нових {_e(d.get('novykh', 0))}) → {_e(d.get('teka'))}",
                  highlight=False)
    if d.get("povidomlennia"):
        console.print(_e(d["povidomlennia"]), highlight=False)
    _pidkazka(d)
    _druk_rozkladky(d.get("rozkladka"))
    _notes(env)


def _druk_rozkladky(r: dict[str, Any] | None) -> None:
    if not r or r.get("stan") not in ("rozkladeno", "odna", "plan"):
        return
    spravy = r.get("spravy") or []
    console.print(f"справ: [bold]{len(spravy)}[/bold]", highlight=False)
    for s in spravy:
        napys = f"{s.get('shifra')} · {s.get('kadriv')} кадрів → {s.get('teka')}" if isinstance(s, dict) else s
        console.print(f"  {_e(napys)}", highlight=False)


@app.command("rozklasty")
@route("share rozklasty", skill="share-case",
       when="плівка забрана цілою текою, а сервер назвав справи на ній")
def rozklasty_cmd(
    teka: str = typer.Argument(..., help="тека забраного виклику"),
    arkhiv: str = typer.Option("", "--arkhiv", help="архів, якщо джерело його не назвало"),
    dry_run: bool = typer.Option(False, "--dry-run", help="лише показати, які справи вийдуть"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Розкласти забрану плівку на справи за межами, які назвав сервер.

    Кадри не рухаються: справи дістають жорсткі посилання на ті самі файли, а
    зняти розкладку можна `nysh cases split <тека> --undo`.
    """
    from nyshporka import ops as O

    env = O.call("share.rozklasty", {"teka": teka, "arkhiv": arkhiv, "dry_run": dry_run})
    if _answer(env, as_json):
        return
    d = env.data or {}
    if d.get("prychyna"):
        console.print(_e(d["prychyna"]), highlight=False)
    _druk_rozkladky(d)
    _notes(env)


@app.command("sync")
def sync_cmd(
    fond: str = typer.Option("", "--fond", help="лише цей фонд (швидше)"),
    repo: str = typer.Option("", "--repo", help="лише цей архів"),
    base: str = typer.Option("", "--base", help="інша адреса пулу"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Зняти зріз пулу, щоб реєстр опису показував, що вже прочитано.

    🔴 Це ЄДИНЕ місце, яким зріз потрапляє на диск, і єдине, що ходить у мережу
    заради колонки «пул». Самі таблиці (`cases fond`, `cases opys`) читають уже
    знятий зріз і не роблять жодного запиту — на цьому стоїть обіцянка, що
    Нишпорка не має фонової мережевої активності.

    Зріз одного фонду (`--fond`, `--repo`) дописується до наявного, а не
    замінює його: решта фондів лишається такою, як була знята.
    """
    from nyshporka import ops as O

    _kliuch_abo_vkhid(as_json)
    env = O.call("share.sync", {"fond": fond, "repo": repo, "base": base})
    if as_json:
        _answer(env, as_json)
        return
    if not env.ok:
        console.print(f"[err]зріз не знято:[/err] {_e(env.error)}")
        console.print("[muted]наявний зріз лишився недоторканим[/muted]")
        raise typer.Exit(code=1)
    got = env.data or {}
    console.print(f"[ok]зріз пулу знято:[/ok] книг [bold]{got['of']}[/bold] "
                  f"· {_e(got['scope'])} · у зрізі всього {got.get('total', got['of'])}")
    if got["via"] == "search":
        # Повільний шлях має називатись: інакше він виглядає як поломка.
        console.print("[muted]через пошук — сервер ще не знає /keys[/muted]")
    console.print("[muted]колонка «пул» у `nysh cases fond` тепер має що "
                  "показувати[/muted]")
    _notes(env)


@app.command("row")
def row_cmd(
    path: str = typer.Argument(..., help="зібраний пакет"),
    url: str = typer.Option("", "--url", help="адреса, за якою пакет лежатиме"),
    as_json: bool = typer.Option(False, "--json", help="машинний вивід (JSON)"),
) -> None:
    """Рядок каталогу для пулу — для свого дзеркала чи офлайн-копії."""
    from nyshporka import ops as O

    env = O.call("share.row", {"path": path, "url": url})
    if _answer(env, as_json):
        return
    d = env.data or {}
    console.print(f"[dim]{_e(d.get('header'))}[/dim]")
    console.print(_e(d.get("row") or ""))
    _notes(env)
