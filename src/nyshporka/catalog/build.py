"""🏗 Збірка паків каталогу з джерельних TSV.

Це бік видавця, а не користувача: паки збираються там, де лежать зібрані з
архівних сайтів TSV (дослідницький репозиторій), і виїжджають релізним ассетом.
Користувач їх лише ставить і читає.

🔴 **TSV лишаються джерелом істини під git — це ланцюг доказів.** Пак —
артефакт збірки, і в `meta` він несе `built_from`, тобто відбиток джерела, з
якого зібраний. Без цього «звідки це число» не має відповіді.
"""
from __future__ import annotations

import csv
import hashlib
import sqlite3
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from nyshporka.catalog import schema

#: TSV бувають із дуже довгими полями (перелік парафій у картці поселення).
csv.field_size_limit(min(sys.maxsize, 2**31 - 1))


def _norm_name(s: str) -> str:
    """Назва → форма для порівняння (та сама, що в газетирі)."""
    from nyshporka.geog.gazetteer import norm_name

    return norm_name(s)


def _translit(*names: str) -> str:
    """Кириличні назви → латинська нормалізована форма (обидві в одному полі).

    🔑 Саме ця колонка робить можливим пошук латинкою, якого газетир не вмів
    ніколи: `Miastkowka` віддавала нуль — найгірший вид нуля, бо його читають
    як «такого села немає». А писали так усе: польські акти, костельні книги,
    анотації FamilySearch, закордонні дослідники.

    Точний збіг тут неможливий за побудовою (`М'ястківка` → `mastkivka`, а
    `Miastkowka` → `miastkovka`), тож порівняння лишається фаззі — але тепер є
    З чим порівнювати.
    """
    from nyshporka.utils.translit import normalize_for_matching

    parts = []
    for n in names:
        v = normalize_for_matching(_norm_name(n))
        if v and v not in parts:
            parts.append(v)
    return " ".join(parts)


def _digest(paths: Iterable[Path]) -> str:
    """Відбиток джерел: sha256 по (ім'я, розмір, вміст) кожного файла."""
    h = hashlib.sha256()
    for p in sorted(paths, key=lambda q: q.name):
        if not p.is_file():
            continue
        h.update(p.name.encode("utf-8"))
        with p.open("rb") as fh:
            while block := fh.read(1 << 20):
                h.update(block)
    return h.hexdigest()


def _open_fresh(out: Path, domain: str) -> tuple[sqlite3.Connection, Path]:
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".building")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    schema.apply(con, domain)
    return con, tmp


def finalize(con: sqlite3.Connection, tmp: Path, out: Path, *,
             domain: str, pack_id: str, taken: str, source: str,
             built_from: str, rows: int,
             coverage: Iterable[tuple[str, str, int, int | None, str]] = (),
             note: str = "") -> dict[str, Any]:
    """Дописати `meta` й `coverage_scope`, стиснути базу, покласти на місце.

    `VACUUM` і `ANALYZE` тут не косметика: перший знімає порожні сторінки після
    масових вставок, другий дає планувальнику статистику, без якої запити з
    `JOIN` по словниках ідуть не тим індексом.
    """
    con.executemany("INSERT OR REPLACE INTO meta VALUES(?,?)", [
        ("schema", str(schema.SCHEMA_VERSION)),
        ("domain", domain),
        ("pack_id", pack_id),
        ("taken", taken),          # дата зрізу — не дата збірки пака
        ("rows", str(rows)),
        ("source", source),
        ("built_from", built_from),  # відбиток джерельних TSV
        ("note", note),
    ])
    con.executemany(
        "INSERT INTO coverage_scope (dim, value, n, denom, note) VALUES(?,?,?,?,?)",
        list(coverage))
    con.commit()
    con.execute("ANALYZE")
    con.commit()
    con.execute("VACUUM")
    con.close()
    # 🔴 Заміна поверх, а не «видалити, тоді перейменувати»: між двома кроками
    # пака не було зовсім, а на Windows `unlink` відкритої бази (пошук саме
    # читає каталог) падав, і збірка обривалась (рецензія 13.12.2026, B12).
    from nyshporka.utils.atomic import replace_retrying

    try:
        replace_retrying(tmp, out, keep_tmp=True)
    except PermissionError as exc:
        # На Windows пак, відкритий пошуком (`sqlite3`), не замінити, хоч скільки
        # чекай: чесна відмова, зібране лишається поруч, старий пак цілий.
        raise PermissionError(
            f"пак {out} зайнятий іншим процесом (найчастіше — пошуком, що його читає): "
            f"закрийте його й повторіть збірку. Старий пак цілий; щойно зібраний "
            f"лежить у {tmp} — його можна покласти на місце руками") from exc
    size = out.stat().st_size
    return {"path": str(out), "pack_id": pack_id, "rows": rows, "size": size}


# ── газетир ──────────────────────────────────────────────────────────────────

def build_geog(places_tsv: Path, cases_tsv: Path, out: Path, *,
               pack_id: str, taken: str,
               source: str = "https://cdiak.archives.gov.ua/baza_geog_pok",
               verbose: bool = False) -> dict[str, Any]:
    """Пак газетира: поселення + справи по всіх фондах архіву."""
    con, tmp = _open_fresh(out, "geog")

    n_pl = 0
    with places_tsv.open(encoding="utf-8", newline="") as fh:
        batch: list[tuple[Any, ...]] = []
        for r in csv.DictReader(fh, delimiter="\t"):
            uk, ru = r.get("village_uk", ""), r.get("village_ru", "")
            batch.append((
                r["card"], r.get("section") or "church",
                r.get("institution") or "православна церква",
                uk, ru, r.get("hist_place", ""), r.get("uezd_gub", ""),
                r.get("modern_place", ""), r.get("church", ""),
                r.get("eparchy", ""), r.get("parishes", ""), r.get("note", ""),
                _norm_name(uk), _norm_name(ru), _translit(uk, ru)))
            n_pl += 1
        con.executemany(
            "INSERT OR REPLACE INTO places(card,section,institution,village_uk,"
            "village_ru,hist_place,uezd_gub,modern_place,church,eparchy,parishes,"
            "note,norm_uk,norm_ru,translit) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            batch)

    # словники: `doc_type` ≈20 значень, `parish` дублює назви поселень — саме
    # їхнє повторення й давало більшу частину ваги старого індексу
    doc_ids: dict[str, int] = {}
    par_ids: dict[str, int] = {}

    def _id(name: str, store: dict[str, int]) -> int | None:
        name = (name or "").strip()
        if not name:
            return None
        got = store.get(name)
        if got is None:
            got = len(store) + 1
            store[name] = got
        return got

    n_cs = 0
    if cases_tsv.is_file():
        with cases_tsv.open(encoding="utf-8", newline="") as fh:
            batch = []
            for r in csv.DictReader(fh, delimiter="\t"):
                spr = (r.get("spr") or "").strip()
                digits = "".join(ch for ch in spr if ch.isdigit())
                batch.append((
                    r["card"], r.get("fond", ""), r.get("opys", ""), spr,
                    int(digits) if digits else None,
                    int(r.get("year_from") or 0), int(r.get("year_to") or 0),
                    _id(r.get("doc_type", ""), doc_ids),
                    _id(r.get("case_church", ""), par_ids)))
                n_cs += 1
                if len(batch) >= 20000:
                    con.executemany(
                        "INSERT INTO cases VALUES(?,?,?,?,?,?,?,?,?)", batch)
                    batch = []
            if batch:
                con.executemany("INSERT INTO cases VALUES(?,?,?,?,?,?,?,?,?)", batch)

    con.executemany("INSERT INTO doc_types(id,name) VALUES(?,?)",
                    [(v, k) for k, v in doc_ids.items()])
    con.executemany("INSERT INTO parishes(id,name) VALUES(?,?)",
                    [(v, k) for k, v in par_ids.items()])
    con.execute("UPDATE places SET n_cases = "
                "(SELECT COUNT(*) FROM cases WHERE cases.card = places.card)")

    coverage = [("section", sec, n, None, "")
                for sec, n in con.execute(
                    "SELECT section, COUNT(*) FROM places GROUP BY section")]
    coverage += [("fond", f, n, None, "")
                 for f, n in con.execute(
                     "SELECT fond, COUNT(*) FROM cases GROUP BY fond "
                     "ORDER BY COUNT(*) DESC LIMIT 200")]

    res = finalize(con, tmp, out, domain="geog", pack_id=pack_id, taken=taken,
                   source=source, built_from=_digest([places_tsv, cases_tsv]),
                   rows=n_cs, coverage=coverage,
                   note=f"{n_pl} поселень · {n_cs} справ")
    if verbose:
        print(f"✅ {out.name} — {n_pl} поселень · {n_cs} справ · "
              f"{res['size'] / 1e6:.1f} МБ")
    return {**res, "places": n_pl, "cases": n_cs}


# ── церкви ~1772 (база Шади) ─────────────────────────────────────────────────

def build_churches(dump_json: Path, out: Path, *, pack_id: str, taken: str,
                   source: str = ("https://services5.arcgis.com/feZdCwP2DrNxyL6T/"
                                  "arcgis/rest/services/Szady_1772/FeatureServer"),
                   verbose: bool = False) -> dict[str, Any]:
    """Пак церков Речі Посполитої ~1772 з дампу бази Шади.

    Джерело — збережений JSON шарів FeatureServer (`geog.szady.iter_features`
    приймає три форми дампу). Нормалізована назва рахується тут, як `translit`
    у газетирі: саме нею кириличний запит («Липовеньке») зустрічається з
    польським записом («Lipoweńkie») без повного скану з `rapidfuzz` на кожен
    LIKE.
    """
    import json

    from nyshporka.geog.szady import records
    from nyshporka.utils.translit import normalize_for_matching

    con, tmp = _open_fresh(out, "churches")
    dump = json.loads(dump_json.read_text(encoding="utf-8"))

    cols = ["ob_id", "name", "name_v", "place_type", "confession", "role",
            "parish_of", "title", "title_uk", "material", "patronage", "monastery",
            "voivodeship", "deanery", "adeaconry", "diocese", "source",
            "lat", "lng", "norm", "norm_alt", "norm_v"]

    def _alt(src_name: str) -> str:
        """🔑 Польське «-ów-» відповідає українському «-ів-» у закритому складі
        (Rakówka ↔ Раківка, Wójtówka ↔ Війтівка), а транслітерація зводить ó
        до u. Без цієї форми «Раківка» набирала лише 85 і йшла після
        «Ракулового» (87, за варіантом Rakułowa) — тобто основна назва
        програвала варіантові через регулярне чергування. Це форма-здогад для
        пошуку, як `name_forms` у покажчику; у `name` вона не потрапляє."""
        if "ów" not in src_name.casefold():
            return ""
        return normalize_for_matching(
            _norm_name(src_name.replace("ów", "iw").replace("Ów", "Iw")))

    n = 0
    batch: list[tuple[Any, ...]] = []
    for r in records(dump):
        r["norm"] = normalize_for_matching(_norm_name(r["name"]))
        # 🔴 Чергування ОСНОВНОЇ назви — окрема колонка, бо це та сама назва, і
        # збіг по ній важить стільки ж, скільки по `norm`. Варіанти ж за
        # Socjografia — інша форма з іншого джерела: за ними шукають нарівні,
        # але в зшивці вони йдуть після основної назви — інакше Lipoweńkie з
        # варіантом «Lipówka» зшивалось із Липівкою на 100 поперед власного
        # Липовенького на 94.
        alt = _alt(r["name"])
        r["norm_alt"] = alt if alt and alt != r["norm"] else ""
        variants = [v.strip() for v in r["name_v"].replace(";", ",").split(",")
                    if v.strip()]
        forms: list[str] = []
        for v in variants:
            forms.append(normalize_for_matching(_norm_name(v)))
            forms.append(_alt(v))
        r["norm_v"] = " | ".join(dict.fromkeys(
            f for f in forms if f and f not in (r["norm"], r["norm_alt"])))
        batch.append(tuple(r.get(c) for c in cols))
        n += 1
        if len(batch) >= 5000:
            con.executemany(
                f"INSERT OR REPLACE INTO churches ({','.join(cols)}) "
                f"VALUES ({','.join('?' * len(cols))})", batch)
            batch = []
    if batch:
        con.executemany(
            f"INSERT OR REPLACE INTO churches ({','.join(cols)}) "
            f"VALUES ({','.join('?' * len(cols))})", batch)

    coverage = [("confession", c, k, None, "")
                for c, k in con.execute(
                    "SELECT confession, COUNT(*) FROM churches GROUP BY confession")]
    coverage += [("voivodeship", v, k, None, "")
                 for v, k in con.execute(
                     "SELECT voivodeship, COUNT(*) FROM churches "
                     "GROUP BY voivodeship ORDER BY COUNT(*) DESC")]
    res = finalize(con, tmp, out, domain="churches", pack_id=pack_id, taken=taken,
                   source=source, built_from=_digest([dump_json]), rows=n,
                   coverage=coverage, note=f"{n} церков ~1772 (Кольбук 1998, "
                                           f"Socjografia 1782; база Б. Шади)")
    if verbose:
        print(f"✅ {out.name} — {n} церков · {res['size'] / 1e6:.1f} МБ")
    return {**res, "churches": n}


# ── газетири старих карт ─────────────────────────────────────────────────────

#: Колонки `gazetteer.tsv` карти — джерела під git, з якого збирається пак.
MAP_COLS = ["key", "name", "kind", "x", "y", "lat", "lng", "reading", "readings",
            "modern_qid", "modern_name", "modern_admin", "modern_km", "modern_score",
            "ident", "church_ob_id", "church_name"]


def build_maps(map_dirs: list[Path], out: Path, *, pack_id: str, taken: str,
               source: str = "", verbose: bool = False) -> dict[str, Any]:
    """Пак газетирів карт: кожна тека — `map.json` (опис і прив'язка) +
    `gazetteer.tsv` (підписи аркуша).

    🔴 Пак лише переносить те, що звірено в TSV: читання, прив'язку й
    ототожнення робить видавець, а тут додаються тільки форми для пошуку.
    """
    import json

    from nyshporka.utils.translit import normalize_for_matching

    def nm(s: str) -> str:
        # 🔑 Без пробілів і дефісів: картограф пише складену назву то разом,
        # то окремо («Kamiennybrod» і «Kamienny brod» на одному аркуші).
        v = normalize_for_matching(_norm_name(s)) if s else ""
        return v.replace(" ", "").replace("-", "")

    from nyshporka.karta import map_skeleton

    con, tmp = _open_fresh(out, "maps")
    files: list[Path] = []
    n = 0
    cov: list[tuple[str, str, int, int | None, str]] = []
    for d in map_dirs:
        meta = json.loads((d / "map.json").read_text(encoding="utf-8"))
        tsv = d / "gazetteer.tsv"
        files += [d / "map.json", tsv]
        con.execute(
            "INSERT INTO maps (map_id,title,year,region,holder,authors,scale,width,"
            "height,georef,method,note) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (meta["map_id"], meta["title"], meta.get("year"), meta.get("region", ""),
             meta.get("holder", ""), meta.get("authors", ""), meta.get("scale", ""),
             meta.get("width"), meta.get("height"),
             json.dumps(meta.get("georef") or {}, ensure_ascii=False),
             meta.get("method", ""), meta.get("note", "")))
        k = 0
        with tsv.open(encoding="utf-8", newline="") as fh:
            batch = []
            for r in csv.DictReader(fh, delimiter="\t"):
                name = r["name"]
                alt = ""
                if "ów" in name.casefold():
                    alt = nm(name.replace("ów", "iw").replace("Ów", "Iw"))
                norm = nm(name)

                def num(v: str | None, f: type = float) -> Any:
                    return f(v) if v not in ("", None) else None

                batch.append((
                    meta["map_id"], r["key"], name, r.get("kind") or "",
                    num(r.get("x"), int), num(r.get("y"), int),
                    num(r.get("lat")), num(r.get("lng")),
                    r.get("reading") or "", r.get("readings") or "",
                    r.get("modern_qid") or "", r.get("modern_name") or "",
                    r.get("modern_admin") or "", num(r.get("modern_km")),
                    num(r.get("modern_score")), r.get("ident") or "none",
                    num(r.get("church_ob_id"), int), r.get("church_name") or "",
                    norm, alt if alt != norm else "", nm(r.get("modern_name") or ""),
                    map_skeleton(name), map_skeleton(r.get("modern_name") or "")))
            con.executemany(
                "INSERT INTO map_places (map_id,key,name,kind,x,y,lat,lng,reading,"
                "readings,modern_qid,modern_name,modern_admin,modern_km,modern_score,"
                "ident,church_ob_id,church_name,norm,norm_alt,norm_modern,skel,skel_modern) "
                "VALUES (" + ",".join("?" * 23) + ")", batch)
            k = len(batch)
        n += k
        cov.append(("map", meta["map_id"], k, None, meta["title"][:120]))
    cov += [("ident", v, c, None, "") for v, c in con.execute(
        "SELECT ident, COUNT(*) FROM map_places GROUP BY ident")]
    res = finalize(con, tmp, out, domain="maps", pack_id=pack_id, taken=taken,
                   source=source, built_from=_digest(files), rows=n, coverage=cov,
                   note=f"{len(map_dirs)} карт · {n} підписів поселень")
    if verbose:
        print(f"✅ {out.name} — {len(map_dirs)} карт · {n} підписів · "
              f"{res['size'] / 1e6:.2f} МБ")
    return {**res, "map_places": n}


# ── РК-парафії: склад сіл і книги за роками ──────────────────────────────────

def build_rkparishes(parishes_json: Path, out: Path, *, pack_id: str, taken: str,
                     source: str, note: str = "",
                     verbose: bool = False) -> dict[str, Any]:
    """Пак `rkparishes` з розбору таблиць парафій (`parishes.json`).

    Форми назв сіл рахуються тут (`geog.rkparish.forms`), як `norm` у паку
    церков: запит кирилицею зустрічається з польським записом без перебору
    всіх правил на кожен запит.
    """
    import json

    from nyshporka.geog.rkparish import records

    con, tmp = _open_fresh(out, "rkparishes")
    rows = json.loads(parishes_json.read_text(encoding="utf-8"))
    if isinstance(rows, dict):
        rows = rows.get("parishes") or []
    pcols = ["slug", "name", "gubernia", "dekanat", "url", "overview", "links"]
    vcols = ["slug", "name", "lang", "forms"]
    bcols = ["slug", "years", "year_from", "year_to", "archive", "shifra",
             "shifry", "types", "raw"]
    n_p = n_v = n_b = 0
    for parish, villages, books in records(rows):
        con.execute(f"INSERT OR REPLACE INTO parishes ({','.join(pcols)}) "
                    f"VALUES ({','.join('?' * len(pcols))})",
                    [parish[c] for c in pcols])
        con.executemany(f"INSERT INTO villages ({','.join(vcols)}) "
                        f"VALUES ({','.join('?' * len(vcols))})",
                        [[v[c] for c in vcols] for v in villages])
        con.executemany(f"INSERT INTO books ({','.join(bcols)}) "
                        f"VALUES ({','.join('?' * len(bcols))})",
                        [[b[c] for c in bcols] for b in books])
        n_p += 1
        n_v += len(villages)
        n_b += len(books)
    coverage = [("gubernia", g, k, None, "")
                for g, k in con.execute("SELECT gubernia, COUNT(*) FROM parishes "
                                        "WHERE overview = 0 GROUP BY gubernia")]
    res = finalize(con, tmp, out, domain="rkparishes", pack_id=pack_id, taken=taken,
                   source=source, built_from=_digest([parishes_json]), rows=n_p,
                   coverage=coverage,
                   note=note or (f"Marcin Kowal, genealogie-kresowe.pl — {n_p} РК-парафій · "
                                 f"{n_v} назв сіл · {n_b} рядків книг"))
    if verbose:
        print(f"✅ {out.name} — {n_p} парафій · {n_v} назв сіл · {n_b} книг · "
              f"{res['size'] / 1e6:.1f} МБ")
    return {**res, "parishes": n_p, "villages": n_v, "books": n_b}


# ── покажчик метрик за селом ─────────────────────────────────────────────────

def build_metrics(records_jsonl: Path, out: Path, *, pack_id: str, taken: str,
                  source: str, note: str = "",
                  coverage: Iterable[tuple[str, str, int, int | None, str]] = (),
                  verbose: bool = False) -> dict[str, Any]:
    """Пак `metrics` із записів розбору каталогів (`records.jsonl`, запис на рядок).

    Запис: поля `parishes` (`vol`, `source`, `page`, `archive`, `church`, `place`,
    `povit`…), списки `attached`, `page_mentions`, `sr_keys` і `refs`
    (`kinds` — список, `years`, `fond`, `opys`, `spr`). Розбір джерел лежить у
    дослідницькому репозиторії: він тягне PDF, Word і сайти архівів; сюди
    приходить уже рівний перелік.
    """
    import json

    from nyshporka.geog.metrics import name_rows

    pcols = ["vol", "source", "page", "archive", "conf", "gub", "eparchy", "church",
             "settl_type", "place", "place_alt", "volost", "povit", "sotnya",
             "attached_raw", "note"]
    con, tmp = _open_fresh(out, "metrics")
    n_p = n_r = 0
    with records_jsonl.open(encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            rec = json.loads(line)
            n_p += 1
            con.execute(f"INSERT INTO parishes (id, {','.join(pcols)}) "
                        f"VALUES ({','.join('?' * (len(pcols) + 1))})",
                        [n_p, *[rec.get(c) or (0 if c == "page" else "") for c in pcols]])
            con.executemany("INSERT INTO names VALUES (?,?,?,?,?,?,?,?)",
                            [(n_p, *row) for row in name_rows(rec)])
            refs = rec.get("refs") or []
            con.executemany("INSERT INTO refs VALUES (?,?,?,?,?,?)",
                            [(n_p, " + ".join(x.get("kinds") or []), x.get("years") or "",
                              x.get("fond") or "", x.get("opys") or "", x.get("spr") or "")
                             for x in refs])
            n_r += len(refs)
    cov = list(coverage) or [
        ("source", s, k, None, "") for s, k in con.execute(
            "SELECT source, COUNT(*) FROM parishes GROUP BY source ORDER BY 2 DESC")]
    res = finalize(con, tmp, out, domain="metrics", pack_id=pack_id, taken=taken,
                   source=source, built_from=_digest([records_jsonl]), rows=n_p,
                   coverage=cov, note=note or f"{n_p} церков · {n_r} посилань на справи")
    if verbose:
        print(f"✅ {out.name} — {n_p} церков · {n_r} посилань · {res['size'] / 1e6:.1f} МБ")
    return {**res, "parishes": n_p, "refs": n_r}


# ── гродські книги: покажчики осіб і місць ───────────────────────────────────

def build_courtbooks(src_dir: Path, out: Path, *, pack_id: str, taken: str,
                     source: str, note: str = "",
                     verbose: bool = False) -> dict[str, Any]:
    """Пак `courtbooks` з теки збирача (`books.json`, `acts.tsv`, `osoby.csv`,
    `miejsca.csv`). Форми прізвищ і назв рахуються тут (`sources.sks`), як у
    паку РК-парафій: запит кирилицею зустрічає польське гасло без перебору
    правил на кожен запит.
    """
    from nyshporka.sources.sks import records

    con, tmp = _open_fresh(out, "courtbooks")
    cols = {"book": ("books", ["sig", "kind", "title", "genre", "office", "voivodeship",
                               "years", "year_from", "year_to", "about", "url"]),
            "act": ("acts", ["sig", "akt", "url"]),
            "person": ("persons", ["sig", "name", "descr", "acts", "forms", "given"]),
            "place": ("places", ["sig", "name", "descr", "acts", "forms"])}
    n: dict[str, int] = dict.fromkeys(cols, 0)
    for kind, row in records(src_dir):
        table, cs = cols[kind]
        verb = "INSERT OR REPLACE" if kind in ("book", "act") else "INSERT"
        con.execute(f"{verb} INTO {table} ({','.join(cs)}) VALUES ({','.join('?' * len(cs))})",
                    [row[c] for c in cs])
        n[kind] += 1
    coverage = [("book", sig, k, None, kind)
                for sig, kind, k in con.execute(
                    "SELECT b.sig, b.kind, COUNT(p.rowid) FROM books b "
                    "LEFT JOIN persons p ON p.sig = b.sig GROUP BY b.sig ORDER BY b.rowid")]
    res = finalize(con, tmp, out, domain="courtbooks", pack_id=pack_id, taken=taken,
                   source=source,
                   built_from=_digest([*sorted(src_dir.glob("*.csv")), src_dir / "books.json",
                                       src_dir / "acts.tsv"]),
                   rows=n["person"] + n["place"], coverage=coverage,
                   note=note or (f"Marcin Kowal, genealogie-kresowe.pl — покажчик "
                                 f"{n['person']} осіб · {n['place']} місць · {n['book']} книг; "
                                 f"транскрипції з мовною моделлю, [?] — невпевнене"))
    if verbose:
        print(f"✅ {out.name} — {n['book']} книг · {n['act']} актів · {n['person']} осіб · "
              f"{n['place']} місць · {res['size'] / 1e6:.1f} МБ")
    return {**res, "books": n["book"], "acts": n["act"], "persons": n["person"],
            "places": n["place"]}


# ── сучасні поселення з координатами (Wikidata) ──────────────────────────────

def build_places(dump_json: Path, out: Path, *, pack_id: str, taken: str,
                 source: str = "https://query.wikidata.org/sparql",
                 verbose: bool = False) -> dict[str, Any]:
    """Пак `places`: поселення з координатами, назвами й усіма адмінодиницями.

    Джерело — `places.json`, знятий збирачем дослідницького репозиторію
    (перелік записів із полями qid, name_*, aliases, kind, admin, top,
    country, lat, lng). Необов'язкові: `name_ro` — румунська назва (молдовські
    й бессарабські села пишуть саме нею: «Mingir»), `aliases_extra` — другі
    назви з інших довідників (GeoNames: «Doluchioi» → Багате), через `|`.
    `replaces` — список QID іншого паку, які це місце заступає (таблиця
    `place_replaces`, лише в паку, де такі є).

    🔴 Схема пака не змінюється: румунська й другі назви їдуть у `aliases`,
    `norm_alias` і `translit`. Нова колонка підняла б версію схеми, а
    `schema.check` старих клієнтів відкинув би такий пак цілком.
    """
    import json

    rows = json.loads(dump_json.read_text(encoding="utf-8"))
    if isinstance(rows, dict):
        rows = rows.get("places") or rows.get("rows") or []
    # Перевірити до відкриття SQLite. INSERT OR REPLACE злив би дві місцевості
    # з однаковим кодом, а порожній qid пропав би при завантаженні карти.
    starshe = {r.get("qid") for r in rows if r.get("country") not in schema.MISTSEVI_NAZVY}
    pilot: set[str] = set()
    alternate: dict[str, str] = {}
    zaminy: dict[str, str] = {}
    for r in rows:
        country = r.get("country", "")
        pole = schema.MISTSEVI_NAZVY.get(country)
        if str(r.get("qid")).startswith("p:") and not (
                pole and r["qid"].startswith(schema.PREFIKSY[country])):
            raise ValueError(f"Ключ поселення {r['qid']} не відповідає країні {country}")
        if not pole:
            continue
        if not (r.get(pole) or "").strip():
            raise ValueError(f"{r.get('qid')}: бракує місцевої назви {pole}")
        reiestr, dovzhyna, _ = schema.REIESTRY[country]
        if reiestr in r:
            kod = r[reiestr]
            primary = schema.PREFIKSY[country] + str(kod)
            if not isinstance(kod, str) or not schema.KLIUCH_MISTSIA.fullmatch(primary):
                raise ValueError(f"{reiestr.upper()} має бути рядком із {dovzhyna} цифр")
            other = r.get("qid")
            if other and other != primary:
                if (not isinstance(other, str) or not other.startswith("Q")
                        or not schema.KLIUCH_MISTSIA.fullmatch(other)):
                    raise ValueError(f"Некоректний QID {other}")
                if other in starshe or other in pilot:
                    raise ValueError(f"Повтор ключа поселення {other}")
                alternate[other] = primary
                pilot.add(other)
            r["qid"] = primary
        key = r.get("qid") or ""
        if (not isinstance(key, str) or key.startswith("r:")
                or not schema.KLIUCH_MISTSIA.fullmatch(key)):
            raise ValueError(f"{r[pole]}: потрібен QID або код {reiestr.upper()}")
        if key in pilot or key in starshe:
            raise ValueError(f"Повтор ключа поселення {key}")
        pilot.add(key)
        # `replaces` — QID іншого паку, записаний там за чужою країною, хоч це
        # саме це місце (Олешичі в паку Wikidata — у Львівській області). У
        # `place_alias` його не можна: клієнт до 0.61 упав би на повторі ключа
        # з паком України. Окрема таблиця старим клієнтам невидима.
        stari = r.get("replaces") or []
        if not isinstance(stari, list):
            raise ValueError(f"{key}: replaces має бути списком QID")
        for old in stari:
            if (not isinstance(old, str) or not old.startswith("Q")
                    or not schema.KLIUCH_MISTSIA.fullmatch(old)):
                raise ValueError(f"Некоректний QID {old}")
            if old in pilot or old in starshe:
                raise ValueError(f"Повтор ключа поселення {old}")
            pilot.add(old)
            zaminy[old] = key
    con, tmp = _open_fresh(out, "places")
    # Таблиця лише для паків із двома ключами. Старі паки читаються без неї.
    if alternate:
        con.execute("CREATE TABLE place_alias (alias TEXT PRIMARY KEY, qid TEXT NOT NULL)")
    if zaminy:
        con.execute("CREATE TABLE place_replaces (old TEXT PRIMARY KEY, qid TEXT NOT NULL)")
    missing_coordinates = 0
    cols = ["qid", "name_uk", "name_ru", "name_pl", "name_en", "aliases", "kind",
            "admin", "top", "country", "lat", "lng", "norm_uk", "norm_ru",
            "norm_alias", "translit"]
    n = 0
    # Старі паки UA/MD/PL лишаються без змін. Одна спільна додаткова колонка.
    local = any(schema.MISTSEVI_NAZVY.get(r.get("country", "")) == "name_local" for r in rows)
    if local:
        con.execute("ALTER TABLE modern ADD COLUMN name_local TEXT")
        cols.append("name_local")
    z_dodatkovymy = 0
    batch: list[tuple[Any, ...]] = []
    for r in rows:
        if r.get("lat") is None or r.get("lng") is None:
            missing_coordinates += 1
            continue
        if not (r.get("name_uk") or r.get("name_ru") or r.get("country") in schema.MISTSEVI_NAZVY):
            continue
        uk, ru = r.get("name_uk") or "", r.get("name_ru") or ""
        ro, en = r.get("name_ro") or "", r.get("name_en") or ""
        extra = [a.strip() for a in (r.get("aliases_extra") or "").split("|") if a.strip()]
        z_dodatkovymy += bool(extra)
        aliases = list(dict.fromkeys(
            a for a in ([a.strip() for a in (r.get("aliases") or "").split("|")]
                        + ([ro] if ro else []) + extra)
            if a and a not in (uk, ru)))
        norm_alias = dict.fromkeys(x for x in (_norm_name(a) for a in aliases) if x)
        # «Дзиґівка» в Wikidata, «Дзигівка» в архівному описі. Варіант без «ґ»
        # іде в псевдоніми, а не в `norm_name`: норми записані в паки газетира
        # й церков, і зміна нормалізатора розвела б старі паки з новими клієнтами.
        for forma in (uk, *aliases):
            if "ґ" in forma.lower():
                bez = _norm_name(forma.replace("ґ", "г").replace("Ґ", "Г"))
                if bez:
                    norm_alias.setdefault(bez, None)
        norm_alias.pop(_norm_name(uk), None)
        norm_alias.pop(_norm_name(ru), None)
        batch.append((
            r["qid"], uk, ru, r.get("name_pl") or "", en,
            " | ".join(aliases), r.get("kind") or "", r.get("admin") or "",
            r.get("top") or "", r.get("country") or "", float(r["lat"]),
            float(r["lng"]), _norm_name(uk), _norm_name(ru), " | ".join(norm_alias),
            # англійська — лише в латинку: назви FamilySearch пишуть нею
            _translit(uk, ru, r.get("name_pl") or "", ro, en),
            *((r.get("name_local") or "",) if local else ())))
        n += 1
        if len(batch) >= 5000:
            con.executemany(f"INSERT OR REPLACE INTO modern ({','.join(cols)}) "
                            f"VALUES ({','.join('?' * len(cols))})", batch)
            batch = []
    if batch:
        con.executemany(f"INSERT OR REPLACE INTO modern ({','.join(cols)}) "
                        f"VALUES ({','.join('?' * len(cols))})", batch)
    if alternate:
        con.executemany("INSERT INTO place_alias SELECT ?, qid FROM modern WHERE qid=?",
                        alternate.items())
    if zaminy:
        con.executemany("INSERT INTO place_replaces SELECT ?, qid FROM modern WHERE qid=?",
                        zaminy.items())
    coverage = [("region", t, k, None, "")
                for t, k in con.execute("SELECT top, COUNT(*) FROM modern "
                                        "GROUP BY top ORDER BY COUNT(*) DESC")]
    res = finalize(con, tmp, out, domain="places", pack_id=pack_id, taken=taken,
                   source=source, built_from=_digest([dump_json]), rows=n,
                   coverage=coverage,
                   note=f"{n} поселень із координатами, без координат пропущено {missing_coordinates}"
                   + (f"; другі назви GeoNames — у {z_dodatkovymy}" if z_dodatkovymy else ""))
    if verbose:
        print(f"✅ {out.name} — {n} поселень · {res['size'] / 1e6:.1f} МБ")
    return {**res, "places": n, "missing_coordinates": missing_coordinates}

