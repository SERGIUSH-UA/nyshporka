r"""SQLite-індекс реєстру справ: схема, запис, запити з фільтрами.

База **derived** — перебудовується з тих самих файлів, що читає конвеєр, і не є
джерелом істини ні для чого. Ручні рішення (прив'язки прогонів) лежать у
`data/cases/overrides.json` під git, тож перебудова їх не змиває.
"""
from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import asdict, fields
from datetime import UTC, datetime, timedelta, timezone  # noqa: F401  (timezone — у staleness)
from pathlib import Path
from typing import Any

from nyshporka.cases.collect import collect_rows
from nyshporka.cases.model import CaseRow
from nyshporka.cases.resolve import LibraryIndex
from nyshporka.core.workspace import workspace
from nyshporka.utils.atomic import replace_retrying


def index_path() -> Path:
    """Реєстр справ — Майстерня."""
    return workspace().derived / "case_index.sqlite"

#: Поля, які зберігаються як JSON-текст (списки).
_JSON_FIELDS = {"record_types", "extra_paths", "htr_runs", "fuzzy_runs",
                "settlements", "uezds"}
#: Поля-прапорці — у SQLite як 0/1.
_BOOL_FIELDS = {"htr_pysar", "htr_diak", "htr_skryba", "fuzzy_swept", "curated", "private"}

_SCHEMA = """
CREATE TABLE cases (
    key TEXT PRIMARY KEY, kind TEXT, shifra TEXT, repo TEXT, repo_label TEXT,
    fond TEXT, opys TEXT, spr TEXT, title TEXT, doc_type TEXT,
    record_types TEXT, year_from INTEGER, year_to INTEGER,
    place_raw TEXT, settlement TEXT, settlements TEXT, uezd TEXT, uezds TEXT,
    guberniya TEXT, place_id TEXT, geo_blob TEXT,
    parish TEXT, script TEXT, desc_source TEXT,
    path TEXT, extra_paths TEXT, state TEXT, frames INTEGER, expected INTEGER,
    archived_to TEXT,
    htr_pysar INTEGER, htr_pysar_model TEXT, htr_pysar_pages INTEGER,
    htr_diak INTEGER, htr_diak_model TEXT, htr_diak_pages INTEGER,
    htr_skryba INTEGER, htr_skryba_model TEXT, htr_skryba_pages INTEGER,
    htr_runs TEXT, htr_pages_max INTEGER, htr_updated TEXT,
    htr_pysar_chars INTEGER, htr_diak_chars INTEGER, htr_skryba_chars INTEGER,
    htr_pages_all INTEGER, htr_chars_all INTEGER,
    htr_chars_max INTEGER, htr_lines_max INTEGER, htr_pages_blank INTEGER,
    fuzzy_scanned TEXT, fuzzy_model TEXT, fuzzy_pages INTEGER, fuzzy_hits INTEGER,
    fuzzy_reviewed INTEGER, fuzzy_swept INTEGER, fuzzy_runs TEXT,
    canon_source_id TEXT, canon_facts INTEGER, canon_persons INTEGER,
    canon_scans INTEGER, pages_noted INTEGER, pages_full INTEGER,
    verdict TEXT, verdict_note TEXT, curated INTEGER, private INTEGER, "group" TEXT, why TEXT,
    htr_stage TEXT, fuzzy_stage TEXT, htr_coverage REAL
);
CREATE INDEX idx_cases_repo ON cases(repo);
CREATE INDEX idx_cases_state ON cases(state);
CREATE INDEX idx_cases_htr ON cases(htr_stage);
CREATE INDEX idx_cases_fuzzy ON cases(fuzzy_stage);
CREATE INDEX idx_cases_years ON cases(year_from, year_to);
CREATE INDEX idx_cases_uezd ON cases(uezd);
CREATE INDEX idx_cases_place ON cases(place_id);

-- Прогони, які не прив'язались до жодної справи. Тримаємо в базі, а не викидаємо:
-- мовчазний фільтр дав би хибне «все прив'язано».
CREATE TABLE orphan_runs (
    run TEXT PRIMARY KEY, case_dir TEXT, pages INTEGER, chars INTEGER, model TEXT,
    source TEXT, resolved_by TEXT, note TEXT
);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
"""


def _row_values(row: CaseRow) -> dict[str, Any]:
    d = asdict(row)
    for f in _JSON_FIELDS:
        d[f] = json.dumps(d.get(f) or [], ensure_ascii=False)
    for f in _BOOL_FIELDS:
        d[f] = int(bool(d.get(f)))
    d["htr_coverage"] = round(row.htr_coverage, 4)
    return d


def _pulse_seq() -> int:
    """Мітка пульсу простору; 0, якщо пульсу немає (це теж дійсний стан)."""
    try:
        from nyshporka.core import pulse

        return pulse.seq()
    except Exception:
        return 0


def build_index(db_path: Path | None = None,
                index: LibraryIndex | None = None) -> dict[str, Any]:
    """Зібрати реєстр і перезаписати базу. Повертає підсумок для друку."""
    path = Path(db_path or index_path())
    path.parent.mkdir(parents=True, exist_ok=True)
    # 💓 Мітку пульсу знімаємо перед збором, а не після. Збірка триває секунди, і
    # удар, що стався в цей час, описує зміну, якої ми ще не прочитали. Записавши
    # мітку «після», ми оголосили б реєстр свіжим саме тоді, коли він уже ні —
    # помилка в небезпечному напрямку. «До» дає щонайбільше зайву перезбірку.
    pulse_at_start = _pulse_seq()
    sources_at_start = _sources_snapshot()
    # 🔴 Нечитані файли шарів збираються й віддаються вгору (аудит 29.09.2026):
    # збірка на них не падає, але реєстр без них неповний, і мовчати про це
    # означало б видати неповний зріз за відповідь.
    unreadable: list[dict[str, str]] = []
    rows, orphans = collect_rows(index, unreadable=unreadable)
    debt = store_debt(rows)
    owners = owners_health()
    # 🔴 Аудит 29.09.2026: tmp мав одне ім'я на всіх (`case_index.sqlite.tmp`),
    # а заміна йшла без повтору. Дві паралельні `cases build` (дві сесії, демон
    # після пульсу) видаляли чи підміняли проміжну базу одна одній, а на
    # Windows падали з PermissionError, поки реєстр читав в'ювер. Тепер tmp під
    # pid і заміна з перечікуванням; зріз останнього писаря просто перемагає.
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    try:
        con.executescript(_SCHEMA)
        cols = [f.name for f in fields(CaseRow)] + ["htr_coverage"]
        placeholders = ", ".join(f":{c}" for c in cols)
        quoted = ", ".join(f'"{c}"' for c in cols)
        con.executemany(f"INSERT INTO cases ({quoted}) VALUES ({placeholders})",
                        [_row_values(r) for r in rows])
        con.executemany(
            "INSERT OR REPLACE INTO orphan_runs (run, case_dir, pages, chars, model,"
            " source, resolved_by, note) VALUES (:run, :case_dir, :pages, :chars,"
            " :model, :source, :resolved_by, :note)",
            [{"run": o.get("run"), "case_dir": o.get("case_dir") or "",
              "pages": o.get("pages") or 0, "chars": o.get("chars") or 0,
              "model": o.get("model") or "",
              "source": o.get("source") or "htr",
              "resolved_by": o.get("resolved_by") or "", "note": o.get("note") or ""}
             for o in orphans])
        # «нема до чого прив'язати» (override з `key: null`) — рішення людини, а не
        # діра в реєстрі; у таблиці лишається, але з числа нерозв'язаних виходить,
        # інакше приймач «нуль нічиїх» недосяжний за побудовою.
        decided = sum(1 for o in orphans if (o.get("resolved_by") or "") == "override")
        con.executemany("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", [
            ("built", datetime.now(UTC).isoformat(timespec="seconds")),
            ("cases", str(len(rows))),
            ("orphan_runs", str(len(orphans) - decided)),
            ("decided_none_runs", str(decided)),
            # 💓 Мітка пульсу (знята до збору — див. вище). По ній
            # `staleness(quick=True)` за один `stat` каже «точно застарів»,
            # не обходячи 840 файлів.
            ("pulse", str(pulse_at_start)),
            # Нечитані файли — у мету, щоб про неповний зріз казав не лише
            # вивід збірки, а й кожне читання реєстру (`staleness`).
            ("unreadable", json.dumps(unreadable, ensure_ascii=False)),
            # Скільки тек прогонів бачила збірка: перевірка свіжості порівнює
            # з цим числом, а не з кількістю прив'язаних прогонів (див. там).
            ("htr_dirs", str(sources_at_start["htr_dirs"])),
            # 🔴 Знімок джерел ДО збору (дати файлів самої ФС): свіжість
            # порівнює з ним, а не з часом кінця збірки. Інакше зміна, що
            # сталася, поки збірка читала диск, мала дату раніше за `built` і
            # вважалась урахованою (рецензія 13.12.2026, B6).
            ("sources", json.dumps(sources_at_start, ensure_ascii=False)),
            # Борг стору пошуку на момент збірки (`store_debt`).
            ("store_debt", json.dumps(debt, ensure_ascii=False)),
        ])
        con.commit()
    except BaseException:
        con.close()
        tmp.unlink(missing_ok=True)
        raise
    con.close()
    replace_retrying(tmp, path)
    return {"cases": len(rows), "orphans": len(orphans) - decided,
            "decided": decided, "path": str(path), "unreadable": unreadable,
            "store_debt": debt, "owners": owners}


def owners_health() -> dict[str, Any]:
    """Стан обліку власників кадрів для червоного рядка (`cases.owners.health`).

    Помилка — порожньо: облік не сміє зірвати збірку реєстру."""
    try:
        from nyshporka.cases import owners as OW

        return OW.health(verify=True)
    except Exception as exc:
        return {"error": str(exc)}


def store_debt(rows: list[Any]) -> dict[str, Any]:
    """Прочитані прогони справ, яких немає в сторі пошуку: їхнього тексту пошук не бачить.

    🔴 04.11.2026: 319 із 328 прогонів одного опису (хмарні партії жовтня) не були
    внесені в стор, і жодна зведена перевірка цього не казала; 28.10.2026 так само
    лежали 909 справ іншого фонду. Реєстр перебудовується після кожної дії — тож борг
    стору рахується тут і друкується в підсумку збірки. Лише множинна різниця імен
    (без `stat` тек), тому дешево й на 12 тис. справ. Стору немає — боргу не
    рахуємо (`None`): тоді пошук і так відмовляє з порадою зібрати стор.
    """
    per_row: list[tuple[Any, list[str]]] = []
    for r in rows:
        names = getattr(r, "htr_runs", None) or []
        if isinstance(names, str):
            try:
                names = json.loads(names)
            except ValueError:
                names = [names]
        per_row.append((r, [str(n) for n in names if n]))
    try:
        from nyshporka.search import decode as D
        from nyshporka.search import store as ST

        if not ST.exists():
            return {"runs": None, "cases": 0, "examples": []}
        conn = ST.connect(readonly=True)
        try:
            have = {str(run): str(stamp) for run, stamp in conn.execute("select run, stamp from runs")}
        finally:
            conn.close()
        # 🔴 Не лише відсутні, а й ПРОСТРОЧЕНІ: пошук бере прогін лише зі свіжим штампом
        # (`store._run_ids(fresh_only=True)`), а штамп міняє будь-який перезапис мети.
        # 03.11.2026 перенесення кадрів у архів переписало `case_dir` у меті прогонів
        # одного опису — текст той самий, а пошук їх більше не бачив.
        listed = [n for _, names in per_row for n in names if n in have]
        fresh = D.stamps_of(listed) if listed else {}
        # Змінилась лише мета (`ST.restamp_meta_only`: текст той самий) — штамп поновлюється
        # тут же, одним переліком теки на прогін: боргом лишається лише відсутнє й справді
        # змінений текст, і переіндексувати 10 тис. справ через перезапис мети не доводиться.
        prostr = [n for n in listed if fresh.get(n, "") != have[n]]
        restamped = 0
        if prostr:
            try:
                restamped = ST.restamp_meta_only(prostr)
            except Exception:   # стор зайнятий чи інша біда — борг лишається боргом
                restamped = 0
            if restamped:
                conn = ST.connect(readonly=True)
                try:
                    have = {str(run): str(stamp)
                            for run, stamp in conn.execute("select run, stamp from runs")}
                finally:
                    conn.close()
    except Exception as exc:          # борг — підказка; збірку реєстру він не валить
        return {"runs": None, "cases": 0, "examples": [], "error": f"{type(exc).__name__}: {exc}"}
    # 🔴 Прогін, усі сторінки якого сховано (частину цілком забрала склейка чи
    # розкладка), у стор не кладеться зовсім: його текст пошук бачить через
    # справу-власника. Боргом він не є — інакше рядок не знімав би жоден
    # `nysh text index` (07.12.2026: 71 прогін у 29 справах після міграції).
    absent = {n for _, names in per_row for n in names if n not in have}
    empty: set[str] = set()
    if absent:
        try:
            from nyshporka.cases import owners as OW

            hid = OW.hidden_bulk(absent)
            empty = {n for n, h in hid.items() if h and OW.live_pages(n) == frozenset()}
        except Exception:     # облік власників недоступний — борг лишається боргом
            empty = set()
        # Тека без жодного `.txt` у стор не лягає за задумом (`ST.textless`):
        # шукати в ній нічого, і `nysh text index` рядка не зніме (08.12.2026).
        try:
            from nyshporka.search import store as ST

            empty |= ST.textless(sorted(absent - empty))
        except Exception:
            pass
    runs = stale = 0
    cases: list[tuple[str, int]] = []
    for r, names in per_row:
        miss = [n for n in names if n not in have and n not in empty]
        old = [n for n in names if n in have and fresh.get(n, "") != have[n]]
        if miss or old:
            runs += len(miss) + len(old)
            stale += len(old)
            cases.append((getattr(r, "shifra", "") or getattr(r, "key", "") or names[0],
                          len(miss) + len(old)))
    cases.sort(key=lambda x: -x[1])
    return {"runs": runs, "stale": stale, "cases": len(cases),
            "examples": [c for c, _ in cases[:5]], "restamped": restamped}


def _unreadable_reason(meta: dict[str, Any]) -> str:
    """Причина «зріз неповний» з мети збірки; порожньо, якщо все прочитано.

    Перебудова цього не лікує — лікує виправлення файла, тому порада в тексті
    називає файл, а не лише команду (аудит 29.09.2026).
    """
    try:
        bad = json.loads(meta.get("unreadable") or "[]")
    except ValueError:
        return "перелік нечитаних файлів збірки пошкоджено"
    if not bad:
        return ""
    first = bad[0].get("path", "?") if isinstance(bad[0], dict) else str(bad[0])
    more = f" і ще {len(bad) - 1}" if len(bad) > 1 else ""
    return (f"при збірці не прочитано файлів: {len(bad)} ({first}{more}) — "
            f"реєстр неповний, виправте файл і перезберіть")


#: Поріг гео-фільтра (`rapidfuzz.ratio` по коренях нормалізованих форм).
#: Калібровано заміром: правильні збіги — 80…100 (`Miastkowka`↔«М'ястківка» 80,
#: `Tsarevka`↔«Царёвка» 80, «Ольгопіль»↔«Ольгопільський» 100 після обрізання),
#: чужі — до 77 («Ямпільський»↔«Ольгопільський» 77).
_GEO_MIN = 80
#: Суфікси прикметника-повіту в нормалізованій формі: «Ольгопільський» → `olgopilskii`.
_GEO_SUFFIXES = ("skogo", "skomu", "skoi", "skii", "skij", "skiy", "ska", "skoy", "sk")


def geo_root(value: str) -> str:
    """Нормалізована форма без суфікса прикметника: `olgopilskii` → `olgopil`."""
    # Беремо з першоджерела, а не через `cases.geo`: там воно лише реекспорт,
    # і імпорт «крізь» модуль ховає справжню залежність.
    from nyshporka.utils.translit import normalize_for_matching
    v = normalize_for_matching(value or "")
    for suf in _GEO_SUFFIXES:
        if v.endswith(suf) and len(v) - len(suf) >= 4:
            return v[: -len(suf)]
    return v


def geo_hit(query: str, values: list[str]) -> bool:
    """Чи згадує рядок це місце — з урахуванням відмінка, суфікса й латинки.

    🔴 Чому не SQL LIKE: «Miastkowka» нормалізується в `miastkovka`, а
    «М'ястківка» — в `m'astkivka`; підрядком вони не збігаються ніколи, тож
    пошук латинкою по кириличному каталогу мовчки давав нуль.
    🔴 Чому не `partial_ratio`: у наших повітів спільний хвіст «-ільський», і
    «Ямпільський» діставав «Ольгопільський» на 80+. Порівнюємо корені.
    """
    q = geo_root(query)
    if len(q) < 3:
        return False
    roots = [geo_root(v) for v in values if v]
    if any(r and (q.startswith(r) or r.startswith(q)) for r in roots):
        return True
    try:
        from rapidfuzz import fuzz
    except Exception:
        return False
    return any(fuzz.ratio(q, r) >= _GEO_MIN for r in roots if len(r) > 2)


def _connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = Path(db_path or index_path())
    if not path.is_file():
        raise FileNotFoundError(
            f"реєстру ще немає ({path.name}) — зберіть його: nysh cases build")
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _where(q: str = "", repo: str = "", state: str = "", htr: str = "",
           fuzzy: str = "", year: str = "", doc: str = "", verdict: str = "",
           curated: bool = False, kind: str = "", place_id: str = "",
           private: bool = False, keys_in: list[str] | None = None,
           keys_out: list[str] | None = None,
           ) -> tuple[str, dict[str, object]]:
    """Умова SQL і її аргументи — спільні для видачі й для лічби.

    🔴 Один конструктор на обидва запити. Друга копія умови розходиться тихо, і
    розходження виглядає як знаменник, який не дорівнює сумі сторінок, — тобто
    як хибне число, а не як помилка.
    """
    where: list[str] = []
    args: dict[str, object] = {}
    if kind:
        # Кілька родів через кому — щоб приймальня («неописане») бралась одним
        # запитом. Два запити дали б два знаменники, які треба складати руками,
        # а складений руками знаменник рано чи пізно розходиться з даними.
        kinds = [k.strip() for k in kind.split(",") if k.strip()]
        if len(kinds) == 1:
            where.append("kind = :kind")
            args["kind"] = kinds[0]
        else:
            names = [f":kind{i}" for i, _ in enumerate(kinds)]
            where.append(f"kind IN ({', '.join(names)})")
            args.update({f"kind{i}": k for i, k in enumerate(kinds)})
    if repo:
        where.append("upper(repo) = upper(:repo)")
        args["repo"] = repo
    if state:
        where.append("state = :state")
        args["state"] = state
    if htr == "read":
        # Прочитано хоч частково — будь-яка стадія, крім «none».
        where.append("coalesce(htr_stage, 'none') != 'none'")
    elif htr:
        where.append("htr_stage = :htr")
        args["htr"] = htr
    if fuzzy:
        where.append("fuzzy_stage = :fuzzy")
        args["fuzzy"] = fuzzy
    if verdict:
        where.append("verdict = :verdict")
        args["verdict"] = verdict
    if curated:
        where.append("curated = 1")
    if private:
        where.append("private = 1")
    # Множина ключів — одним параметром через `json_each`: слід пошуку проєкту
    # буває на тисячі справ, а перелік `?` уперся б у ліміт параметрів SQLite.
    if keys_in is not None:
        where.append("key IN (SELECT value FROM json_each(:keys_in))")
        args["keys_in"] = json.dumps(list(keys_in), ensure_ascii=False)
    if keys_out is not None:
        where.append("key NOT IN (SELECT value FROM json_each(:keys_out))")
        args["keys_out"] = json.dumps(list(keys_out), ensure_ascii=False)
    if place_id:
        where.append("place_id = :place_id")
        args["place_id"] = place_id
    if doc:
        where.append("(lower(doc_type) LIKE :doc OR lower(record_types) LIKE :doc)")
        args["doc"] = f"%{doc.lower()}%"
    if year:
        lo, _, hi = year.partition("-")
        lo_i = int(lo) if lo.strip().isdigit() else None
        hi_i = int(hi) if hi.strip().isdigit() else lo_i
        if lo_i is not None:
            # перетин діапазонів: справа торкається запитаного вікна
            where.append("(coalesce(year_to, year_from) >= :ylo "
                         "AND coalesce(year_from, year_to) <= :yhi)")
            args["ylo"], args["yhi"] = lo_i, hi_i
    if q:
        # `key` теж шукаємо: ним оперують скрипти й агенти («DAHMO/315/7864»),
        # і без нього `show` за ключем не знаходив нічого.
        where.append("(lower(key) LIKE :q OR lower(shifra) LIKE :q OR lower(title) LIKE :q "
                     "OR lower(place_raw) LIKE :q OR lower(coalesce(path, '')) LIKE :q "
                     "OR lower(coalesce(\"group\", '')) LIKE :q)")
        args["q"] = f"%{q.lower()}%"
    return (" WHERE " + " AND ".join(where)) if where else "", args


#: Порядок рядків реєстру. Один на всі запити — інакше сторінка 2 могла б
#: показати те саме, що сторінка 1.
_ORDER = " ORDER BY repo_label, CAST(fond AS INTEGER), CAST(spr AS INTEGER)"


def _hydrate(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Розібрати JSON-поля рядка. Побите поле стає порожнім списком, не падінням."""
    for r in rows:
        for f in _JSON_FIELDS:
            try:
                r[f] = json.loads(r.get(f) or "[]")
            except Exception:
                r[f] = []
    return rows


def query_rows(q: str = "", repo: str = "", state: str = "", htr: str = "",
               fuzzy: str = "", year: str = "", place: str = "", doc: str = "",
               verdict: str = "", curated: bool = False, kind: str = "",
               uezd: str = "", settlement: str = "", place_id: str = "",
               private: bool = False,
               limit: int = 0, db_path: Path | None = None) -> list[dict[str, Any]]:
    """Рядки реєстру за фільтрами. Порожній фільтр не звужує вибірку."""
    cond, args = _where(q=q, repo=repo, state=state, htr=htr, fuzzy=fuzzy,
                        year=year, doc=doc, verdict=verdict, curated=curated,
                        kind=kind, place_id=place_id, private=private)
    sql = "SELECT * FROM cases" + cond + _ORDER
    # LIMIT ставимо після гео-фільтра (він у Python), інакше «перші 60» відсіклись
    # би до фільтрації і половина повіту зникла б без сліду.
    geo_filter = bool(uezd or settlement or place)
    if limit and not geo_filter:
        sql += f" LIMIT {int(limit)}"
    con = _connect(db_path)
    try:
        rows = [dict(r) for r in con.execute(sql, args)]
    finally:
        con.close()
    rows = _geo(_hydrate(rows), uezd=uezd, settlement=settlement, place=place)
    if limit and geo_filter:
        rows = rows[:limit]
    return rows


def _geo(rows: list[dict[str, Any]], *, uezd: str = "", settlement: str = "",
         place: str = "") -> list[dict[str, Any]]:
    """Гео-фільтри — у Python, бо порівнюються корені форм, а не підрядки."""
    if uezd:
        rows = [r for r in rows if geo_hit(uezd, [r.get("uezd") or "", *(r.get("uezds") or [])])]
    if settlement:
        rows = [r for r in rows
                if geo_hit(settlement, [r.get("settlement") or "",
                                         *(r.get("settlements") or [])])]
    if place:
        rows = [r for r in rows
                if geo_hit(place, [r.get("place_raw") or "", r.get("guberniya") or "",
                                    *(r.get("settlements") or []), *(r.get("uezds") or [])])]
    return rows


def query_page(*, page: int = 0, page_size: int = 50, uezd: str = "",
               settlement: str = "", place: str = "",
               db_path: Path | None = None, **flt: Any,
               ) -> tuple[list[dict[str, Any]], int]:
    """Сторінка рядків реєстру + скільки їх усього під цим фільтром.

    🔴 Знаменник віддається разом зі сторінкою, а не рахується у викликача з
    довжини видачі: `len(rows)` на сторінці дорівнює розміру сторінки, тож із
    нього виходило б «50 справ» незалежно від того, п'ятдесят їх чи півтори
    тисячі. Обрізаний список без знаменника — та сама вада, що й нуль без
    знаменника: він виглядає як повна відповідь.

    ⚠ Гео-фільтри порівнюють корені форм і живуть у Python, тож при них
    сторінка ріжеться вже після фільтрації — інакше «перші 50» відсіклись би до
    неї, і половина повіту зникла б без сліду.
    """
    cond, args = _where(**flt)
    geo = bool(uezd or settlement or place)
    off = max(0, int(page)) * max(1, int(page_size))
    con = _connect(db_path)
    try:
        if geo:
            rows = _geo(_hydrate([dict(r) for r in
                                  con.execute("SELECT * FROM cases" + cond + _ORDER, args)]),
                        uezd=uezd, settlement=settlement, place=place)
            return rows[off:off + int(page_size)], len(rows)
        total = int(con.execute("SELECT count(*) FROM cases" + cond, args).fetchone()[0])
        sql = ("SELECT * FROM cases" + cond + _ORDER
               + f" LIMIT {int(page_size)} OFFSET {off}")
        return _hydrate([dict(r) for r in con.execute(sql, args)]), total
    finally:
        con.close()


def mark_kind(paths: list[str], *, frm: str, to: str, why: str,
              db_path: Path | None = None) -> int:
    """Перевести теки (і все під ними) з виду `frm` у `to` — без перезбірки.

    🔴 Рішення людини мусить бути видно одразу: перезбірка реєстру — це
    13 с на просторі на 2500 справ, і після «відкласти» тека висіла б у
    переліку, ніби натискання не спрацювало. Тож рядки правляться на місці, а
    наступна збірка виводить те саме з `overrides.json` (`resolve.set_aside`).

    ⚠ Префікс звіряється `substr`, а не `LIKE`: у іменах тек повно `_`, а для
    `LIKE` це будь-який символ — `book_olds/%` зачепив би й сусідню теку.
    """
    path = Path(db_path or index_path())
    if not path.is_file():
        return 0
    con = sqlite3.connect(path)
    try:
        n = 0
        for p in paths:
            base = str(p).rstrip("/")
            cur = con.execute(
                "UPDATE cases SET kind = ?, why = ? WHERE kind = ? AND "
                "(path = ? OR substr(path, 1, ?) = ?)",
                (to, why, frm, base, len(base) + 1, base + "/"))
            n += cur.rowcount
        con.commit()
    finally:
        con.close()
    return n


def kind_counts(db_path: Path | None = None) -> dict[str, int]:
    """Скільки чого в реєстрі: `case` / `bundle` / `unfiled`.

    🔴 Знаменник для обох боків межі. Приймальня показує неописане, бібліотека —
    описане, і кожна з них без числа сусідки виглядає як увесь простір. Саме на
    цьому дослідник і спитав, чим одна закладка відрізняється від другої.
    """
    con = _connect(db_path)
    try:
        return {str(r[0] or ""): int(r[1]) for r in
                con.execute("SELECT kind, count(*) FROM cases GROUP BY kind")}
    finally:
        con.close()


def read_counts(db_path: Path | None = None) -> dict[str, int]:
    """Скільки справ у реєстрі й скільки з них без жодного прогону."""
    con = _connect(db_path)
    try:
        row = con.execute(
            "SELECT count(*), coalesce(sum(CASE WHEN coalesce(htr_stage, 'none') = 'none' "
            "THEN 1 ELSE 0 END), 0) FROM cases WHERE kind = 'case'").fetchone()
    finally:
        con.close()
    return {"cases": int(row[0] or 0), "unread": int(row[1] or 0)}


def orphan_runs(db_path: Path | None = None) -> list[dict[str, Any]]:
    con = _connect(db_path)
    try:
        return [dict(r) for r in con.execute(
            "SELECT * FROM orphan_runs ORDER BY pages DESC, run")]
    finally:
        con.close()


def _newest_dir(root: Path) -> tuple[int, float]:
    """Скільки підтек і найновіша дата зміни серед них — одним переліком теки.

    🔴 Дата теки, а не файлів у ній: прогін і облік сторінок пишуть атомарно
    (тимчасовий файл + заміна), тож кожен запис міняє дату самої теки. На
    Windows дата підтеки приходить разом із переліком (`DirEntry.stat` без
    окремого звернення до диска) — 16 тис. прогонів коштують один перелік, а
    не 16 тис. читань `_htr_meta.json` (50 с холодного старту, 22.10.2026).
    """
    n, newest = 0, 0.0
    try:
        with os.scandir(root) as it:
            for e in it:
                if e.name.startswith(".") or not e.is_dir(follow_symlinks=False):
                    continue
                n += 1
                try:
                    newest = max(newest, e.stat(follow_symlinks=False).st_mtime)
                except OSError:
                    continue
    except OSError:
        return 0, 0.0
    return n, newest


def _newest_note(pages: Path) -> float:
    """Найновіший файл обліку сторінок (`<архів>/<справа>.json`).

    Тут — дата самих файлів, а не тек: облік пишуть і скрипти простору, не
    лише сховище з його атомарною заміною. Тек архівів — десятки, і дата файла
    приходить разом із переліком, тож це теж перелік, а не обхід.
    """
    newest = 0.0
    try:
        with os.scandir(pages) as repos:
            for r in repos:
                if not r.is_dir(follow_symlinks=False):
                    continue
                try:
                    with os.scandir(r.path) as it:
                        for e in it:
                            if e.name.endswith(".json"):
                                try:
                                    newest = max(newest, e.stat(follow_symlinks=False).st_mtime)
                                except OSError:
                                    continue
                except OSError:
                    continue
    except OSError:
        return 0.0
    return newest


def _targets() -> list[tuple[str, Path]]:
    """Файли-джерела реєстру, чию дату зміни звіряє перевірка свіжості."""
    ws = workspace()
    out = [("каталог справ", ws.derived / "case_library.json"),
           ("ручні прив'язки", ws.cases / "overrides.json")]
    # Пошук роду й канон — шар проєкту: у чистій Майстерні їх немає, і
    # перевірка не має права падати «вкажіть проєкт» (так падав `cases.list`
    # з кореня Майстерні, 22.10.2026).
    if ws.project is not None or not ws.hub_only:
        out += [("пошук роду", ws.clan_hunt / "state.json"),
                ("канон", ws.project_derived / "nyshporka.sqlite")]
    return out


def _mtime(p: Path) -> float | None:
    try:
        return p.stat().st_mtime
    except OSError:
        return None


def _file_key(p: Path) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def _sources_snapshot() -> dict[str, Any]:
    """Дати джерел реєстру. Ключ файлів — шлях, а не назва: реєстр один на
    Майстерню, а набір джерел залежить від того, звідки питають (у проєкті —
    ще канон і пошук роду саме цього проєкту).

    Дата з майбутнього (збитий годинник, архів з чужої машини) обрізається:
    інакше вона стала б точкою відліку й сховала б наступні зміни. Запас у
    хвилину — щоб частки секунди, на які дата ФС буває попереду годинника
    процесу, не робили щойно записаний каталог справ «зміненим після збірки»."""
    import time

    ws = workspace()
    now = time.time() + 60
    n, newest = _newest_dir(ws.htr_reports)
    files = {}
    for _label, f in _targets():
        m = _mtime(f)
        files[_file_key(f)] = None if m is None else min(m, now)
    return {"htr_dirs": n, "htr_newest": min(newest, now),
            "pages_newest": min(_newest_note(ws.pages), now), "files": files}


def staleness(db_path: Path | None = None, *, quick: bool = False) -> dict[str, Any]:
    """Чи відстав реєстр від своїх джерел — і від яких саме.

    ⏱ `quick=True` — дешевий шар на 💓 пульсі (`core.pulse`): якщо мітка простору
    змінилась після збірки, реєстр застарів точно, і повну перевірку робити
    нема сенсу. Коштує один `stat` замість двох `glob` і ~840 `stat`.

    🔴 Зворотне не виконується, і на цьому тримається вся чесність механізму:
    збіг мітки означає лише «через застосунок нічого не міняли». Файл, покладений
    у `data/raw` Провідником, пульсу не б'є. Тому `quick` при збігу мітки чесно
    каже «не знаю» (`unknown=True`), а не «свіжий», і викликач мусить або зробити
    повну перевірку, або показати це станом — але не видавати за відповідь.

    🔴 Навіщо це в коді, а не лише в інструкції. Реєстр — derived-зріз п'яти
    сховищ, і будь-який прогін, пошук чи внесення факту робить його старим за
    хвилини. Застарілий зріз небезпечніший за відсутній: він виглядає як відповідь
    («декоду немає») там, де декод зроблено годину тому, і рішення «що гнати далі»
    ухвалюють по ньому. Тому свіжість перевіряється **приймачем** — часом зміни
    самих файлів, а не обіцянкою перебудувати.

    Порівнюємо дати джерел зі знімком, який збірка зняла ДО збору (`sources` у
    меті; реєстр без нього — з часом збірки); `reports/htr` рахуємо ще й
    кількістю тек, бо новий прогін може бути старішим за файлом, ніж перебудова
    (розпакований архів зберігає час створення).
    """
    path = Path(db_path or index_path())
    if not path.is_file():
        return {"built": None, "stale": True, "reasons": ["реєстру ще немає"]}
    meta = index_meta(path)
    built_raw = meta.get("built") or ""
    try:
        built = datetime.fromisoformat(built_raw)
    except ValueError:
        return {"built": built_raw, "stale": True, "reasons": ["час збірки не читається"]}
    if built.tzinfo is None:
        built = built.replace(tzinfo=UTC)
    incomplete = _unreadable_reason(meta)

    if quick:
        try:
            from nyshporka.core import pulse

            now, at_build = pulse.seq(), int(meta.get("pulse") or 0)
        except Exception:
            now, at_build = 0, 0
        # 🔴 Проста нерівність, а не `now and at_build and now != at_build`.
        # Нуль тут — значуще значення («пульсу не було»), а не «немає даних»:
        # збірка на просторі без пульсу записує 0, і перший же удар дає 0 → N,
        # тобто справжню зміну. Вимога «обидві ненульові» робила саме цей
        # перехід невидимим — і найчастіший випадок (перша збірка, потім робота)
        # мовчки читався б як «нічого не міняли».
        if now != at_build:
            return {"built": built_raw, "stale": True, "unknown": False,
                    "reasons": ["у просторі щось міняли після збірки",
                                *([incomplete] if incomplete else [])]}
        if incomplete:
            # Неповний зріз — не «не знаю», а відома вада, і каже про неї
            # мета, а не час файлів.
            return {"built": built_raw, "stale": True, "unknown": False,
                    "reasons": [incomplete]}
        # мітки збіглись — це не доказ свіжості, а лише «через застосунок
        # нічого не міняли»
        return {"built": built_raw, "stale": False, "unknown": True, "reasons": []}

    reasons: list[str] = [incomplete] if incomplete else []
    snap = _sources_snapshot()
    try:
        then = json.loads(meta.get("sources") or "null")
    except ValueError:
        then = None
    if isinstance(then, dict):
        reasons += _changed_since(then, snap, built)
    else:
        reasons += _changed_since_built(built, snap)
    # 🔴 Порівнюємо з числом тек, яке бачила САМА збірка, а не з кількістю
    # прив'язаних прогонів. Частину тек збірка свідомо не бере (порожні,
    # перервані, службові), і «на диску 15922, у реєстрі 15884» висіло навіть
    # одразу після збірки — ворота, що завжди червоні, перестають читати
    # (дослідник, 22.10.2026). Старий реєстр без мітки — лише дата.
    seen = meta.get("htr_dirs")
    if seen not in (None, "") and snap["htr_dirs"] > int(seen):
        reasons.append(f"нових тек прогонів: {snap['htr_dirs'] - int(seen)}")
    return {"built": built_raw, "stale": bool(reasons), "unknown": False,
            "reasons": reasons}


def _when(ts: float) -> str:
    # Місцевий час і день.місяць, як усюди в консолі (доти «10-23 00:27» у UTC).
    return f"{datetime.fromtimestamp(ts, tz=UTC).astimezone():%d.%m %H:%M}"


def _changed_since(then: dict[str, Any], now: dict[str, Any], built: datetime) -> list[str]:
    """Що змінилось після знімка, який збірка зняла ДО збору.

    Дати ФС порівнюються з датами ФС: без годинника процесу, без допуску на
    обрізані секунди мітки й без вікна «поки збірка читала диск». Каталог справ,
    який `cases build --rescan` пише сам, записано до знімка — він не червоніє.

    Файл, якого знімок не знає (збирали з кореня Майстерні, а питає проєкт, або
    інший проєкт), звіряється з часом збірки, як до знімків. `null` у знімку —
    інше: файла тоді не було, і його поява — зміна."""
    out: list[str] = []
    raw = then.get("files")
    files: dict[str, Any] = raw if isinstance(raw, dict) else {}
    edge = built + timedelta(seconds=1)
    for label, f in _targets():
        cur = _mtime(f)
        if cur is None:
            continue
        key = _file_key(f)
        if key not in files:
            changed = datetime.fromtimestamp(cur, tz=UTC) > edge
        else:
            was = files[key]
            changed = was is None or cur > float(was)
        if changed:
            out.append(f"{label} змінено {_when(cur)}")
    if now["htr_newest"] and now["htr_newest"] > float(then.get("htr_newest") or 0):
        out.append(f"є прогін, оновлений {_when(now['htr_newest'])}")
    if now["pages_newest"] and now["pages_newest"] > float(then.get("pages_newest") or 0):
        out.append("сховище сторінок оновлено")
    return out


def _changed_since_built(built: datetime, now: dict[str, Any]) -> list[str]:
    """Реєстр, зібраний до знімка джерел у меті (до 0.53.5), — за часом збірки."""
    # 🔴 Допуск в одну секунду, і він не «про всяк випадок». Мітка збірки
    # пишеться з `timespec="seconds"`, тобто обрізається вниз, а mtime
    # порівнюється з мікросекундами. `cases build --rescan` сам перезаписує
    # `case_library.json` — і той опиняється на частку секунди «пізніше» за
    # власну збірку: щойно зібраний реєстр одразу звітував «зріз застарів».
    # Заміряно на чистому просторі: built 13:47:16, mtime 13:47:16.745.
    built = built + timedelta(seconds=1)
    out: list[str] = []
    for label, target in _targets():
        try:
            mtime = datetime.fromtimestamp(target.stat().st_mtime, tz=UTC)
        except OSError:
            continue
        if mtime > built:
            out.append(f"{label} змінено {mtime.astimezone():%d.%m %H:%M}")
    if now["htr_newest"] and datetime.fromtimestamp(now["htr_newest"], tz=UTC) > built:
        out.append(f"є прогін, оновлений {_when(now['htr_newest'])}")
    if now["pages_newest"] and datetime.fromtimestamp(now["pages_newest"], tz=UTC) > built:
        out.append("сховище сторінок оновлено")
    return out


def index_meta(db_path: Path | None = None) -> dict[str, Any]:
    con = _connect(db_path)
    try:
        return {r["key"]: r["value"] for r in con.execute("SELECT key, value FROM meta")}
    finally:
        con.close()


def stats(db_path: Path | None = None) -> dict[str, Any]:
    """Зведення реєстру — те, що вчора збиралося вручну шістьма запитами."""
    con = _connect(db_path)
    try:
        def one(sql: str) -> int:
            return int(con.execute(sql).fetchone()[0])

        # 🔴 Скрізь `kind='case'`: кадри збірки — ті самі файли, що й у її справах,
        # тож в одному підсумку вони подвоїли б сторінки. Збірки рахуються окремо.
        c = "WHERE kind = 'case'"
        # Зведення неоднорідне за побудовою: числа плюс розрізи списками.
        out: dict[str, Any] = {
            "cases": one(f"SELECT count(*) FROM cases {c}"),
            "frames": one(f"SELECT coalesce(sum(frames), 0) FROM cases {c}"),
            "ordered": one(f"SELECT count(*) FROM cases {c} AND state = 'ordered'"),
            "archived": one(f"SELECT count(*) FROM cases {c} AND state = 'archived'"),
            "partial": one(f"SELECT count(*) FROM cases {c} AND state = 'partial'"),
            "htr_none": one(f"SELECT count(*) FROM cases {c} AND htr_stage = 'none'"),
            "htr_frames_left": one(
                f"SELECT coalesce(sum(frames), 0) FROM cases {c} AND htr_stage = 'none'"),
            "htr_pages": one(f"SELECT coalesce(sum(htr_pages_max), 0) FROM cases {c}"),
            # 🔴 Три різні числа про одне й те саме читання, і кожне відповідає на
            # своє питання. `htr_pages` — КАДРІВ прочитано (кожен раз один).
            # `htr_pages_all` — СТОРІНКО-ДЕКОДІВ, тобто роботи рушіїв: кадр,
            # прочитаний Писарем і Дяком, тут двічі. `htr_chars` — скільки з
            # цього вийшло ТЕКСТУ, бо кадр кадрові не рівня: щільний переписний
            # розворот дає втричі більше за метричний.
            "htr_pages_all": one(f"SELECT coalesce(sum(htr_pages_all), 0) FROM cases {c}"),
            "htr_chars": one(f"SELECT coalesce(sum(htr_chars_max), 0) FROM cases {c}"),
            "htr_chars_all": one(f"SELECT coalesce(sum(htr_chars_all), 0) FROM cases {c}"),
            "htr_lines": one(f"SELECT coalesce(sum(htr_lines_max), 0) FROM cases {c}"),
            "htr_blank": one(f"SELECT coalesce(sum(htr_pages_blank), 0) FROM cases {c}"),
            "fuzzy_none": one(f"SELECT count(*) FROM cases {c} AND fuzzy_stage = 'none'"),
            "fuzzy_hits_open": one(
                "SELECT coalesce(sum(max(fuzzy_hits - fuzzy_reviewed, 0)), 0) FROM cases"),
            "canon_cases": one(f"SELECT count(*) FROM cases {c} AND canon_facts > 0"),
            "eye_cases": one(f"SELECT count(*) FROM cases {c} AND pages_noted > 0"),
            # Скільки самих аркушів заносило око — не скільки справ їх мають.
            # Без цього числа «око бачило 40 справ» нічого не каже про обсяг:
            # за ним може стояти і сорок аркушів, і чотири тисячі.
            "eye_pages": one(f"SELECT coalesce(sum(pages_noted), 0) FROM cases {c}"),
            "eye_pages_full": one(
                f"SELECT coalesce(sum(pages_full), 0) FROM cases {c}"),
            "unfiled": one("SELECT count(*) FROM cases WHERE kind = 'unfiled'"),
            "unfiled_frames": one(
                "SELECT coalesce(sum(frames), 0) FROM cases WHERE kind = 'unfiled'"),
            "bundles": one("SELECT count(*) FROM cases WHERE kind = 'bundle'"),
            "bundle_frames": one(
                "SELECT coalesce(sum(frames), 0) FROM cases WHERE kind = 'bundle'"),
            "bundle_pages": one(
                "SELECT coalesce(sum(htr_pages_max), 0) FROM cases WHERE kind = 'bundle'"),
            "bundle_chars": one(
                "SELECT coalesce(sum(htr_chars_max), 0) FROM cases WHERE kind = 'bundle'"),
            # свідоме «нема до чого прив'язати» (override `key: null`) сюди не йде —
            # це рішення, а не діра; воно рахується окремо як decided_none_runs
            "orphan_runs": one(
                "SELECT count(*) FROM orphan_runs WHERE resolved_by <> 'override'"),
            "orphan_pages": one(
                "SELECT coalesce(sum(pages), 0) FROM orphan_runs"
                " WHERE resolved_by <> 'override'"),
            "orphan_chars": one(
                "SELECT coalesce(sum(chars), 0) FROM orphan_runs"
                " WHERE resolved_by <> 'override'"),
            "decided_none_runs": one(
                "SELECT count(*) FROM orphan_runs WHERE resolved_by = 'override'"),
            "decided_none_pages": one(
                "SELECT coalesce(sum(pages), 0) FROM orphan_runs"
                " WHERE resolved_by = 'override'"),
        }
        # ── голоси ──────────────────────────────────────────────────────────
        # 🔴 «За участю голосу», а не «цим голосом»: ансамбль пишеться одним
        # прогоном (`pysar_cyr_v17.pt+diak_v4`) і його сторінки належать обом
        # голосам одразу. Тому сума по голосах ПЕРЕВИЩУЄ число кадрів, і це не
        # помилка — просто відповідь на інше питання: скільки матеріалу цей
        # рушій узагалі бачив.
        out["voices"] = [
            {"voice": v, "label": lbl,
             "cases": one(f"SELECT count(*) FROM cases {c} AND htr_{v}"),
             "pages": one(f"SELECT coalesce(sum(htr_{v}_pages), 0) FROM cases {c}"),
             "chars": one(f"SELECT coalesce(sum(htr_{v}_chars), 0) FROM cases {c}")}
            for v, lbl in (("pysar", "Писар"), ("diak", "Дяк"), ("skryba", "Скриба"))]
        # 🔴 Скільки справ прочитано ОДНИМ голосом — головна прогалина, яку це
        # зведення має показувати саме тут. Одноголоса справа не «читана трохи
        # гірше»: якщо єдиний голос кириличний, а справа польська, свіпу
        # латинкою по ній не було зовсім, і нуль по ній нічого не означає.
        out["voice_mix"] = [dict(r) for r in con.execute(
            "SELECT (htr_pysar > 0) + (htr_diak > 0) + (htr_skryba > 0) AS voices,"
            " count(*) AS n, coalesce(sum(htr_pages_max), 0) AS pages"
            " FROM cases WHERE kind = 'case' AND htr_stage <> 'none'"
            " GROUP BY voices ORDER BY voices")]
        # Гео-покриття: скільки справ мають розібране місце. Показуємо чесно, бо
        # фільтр за повітом мовчки пропускає все, що не розібралось.
        out["geo_uezd"] = one(f"SELECT count(*) FROM cases {c} AND uezd <> ''")
        out["geo_settlement"] = one(f"SELECT count(*) FROM cases {c} AND settlement <> ''")
        out["geo_place_id"] = one(f"SELECT count(*) FROM cases {c} AND place_id IS NOT NULL")
        out["geo_unparsed"] = one(
            f"SELECT count(*) FROM cases {c} AND place_raw <> '' "
            "AND uezd = '' AND settlement = ''")
        out["geo_empty"] = one(f"SELECT count(*) FROM cases {c} AND place_raw = ''")
        out["by_uezd"] = [dict(r) for r in con.execute(
            "SELECT uezd, count(*) AS n, coalesce(sum(frames),0) AS frames,"
            " sum(CASE WHEN htr_stage='none' THEN 1 ELSE 0 END) AS no_htr"
            " FROM cases WHERE kind='case' AND uezd <> ''"
            " GROUP BY uezd ORDER BY n DESC LIMIT 12")]
        out["by_repo"] = [dict(r) for r in con.execute(
            "SELECT repo_label AS repo, count(*) AS n, coalesce(sum(frames),0) AS frames,"
            " sum(CASE WHEN htr_stage='none' THEN 1 ELSE 0 END) AS no_htr,"
            " coalesce(sum(CASE WHEN htr_stage='none' THEN frames ELSE 0 END),0) AS frames_left"
            " FROM cases WHERE kind='case' GROUP BY repo_label ORDER BY frames DESC")]
        return out
    finally:
        con.close()


#: Скільки виклик чекає чужу збірку, перш ніж визнати замок завислим. Повна
#: збірка поруч із важким пошуком ішла до 16 хв (13.10.2026).
BUILD_WAIT_SEC = 3600.0


def _build_paths() -> tuple[Path, Path, Path]:
    """(замок збірки, замок лічильника, лічильник) — поруч із реєстром."""
    base = Path(index_path())
    return (base.with_name(base.name + ".build.lock"),
            base.with_name(base.name + ".queue.lock"),
            base.with_name(base.name + ".queue.json"))


def _queue(mutate: Any = None) -> dict[str, Any]:
    """Лічильник запитів на збірку: прочитати (і змінити) під коротким замком."""
    from nyshporka.core.xrate import _locked
    from nyshporka.utils.atomic import read_json, write_json

    _build_lock, qlock, qfile = _build_paths()
    with _locked(qlock, timeout=30.0):
        raw = read_json(qfile, default={})
        q = dict(raw) if isinstance(raw, dict) else {}
        q.setdefault("asked", 0)
        q.setdefault("done", 0)
        if mutate is not None:
            mutate(q)
            write_json(qfile, q)
        return q


def rebuild(*, rescan: bool = True, fetch_cloud: bool = False,
            wait: float = BUILD_WAIT_SEC) -> dict[str, Any]:
    """Перезібрати реєстр — один раз на всіх, хто попросив одночасно.

    🔴 Збірку просять звідусіль: наглядач хмари після кожної справи, кожна
    сесія агента після кожної дії, демон. 13.10.2026 три `cases build`
    стартували разом і йшли по ~16 хв, ділячи диск між собою й із пошуком, хоча
    корисною була лише остання. Збірка ідемпотентна, тож запити зливаються:

    * кожен виклик бере номер запиту;
    * збирає той, хто взяв замок збірки, — і ПЕРЕД читанням диска запам'ятовує
      найбільший номер, тобто покриває всіх, хто попросив до старту;
    * решта чекає й повертається, щойно скінчилась збірка, що СТАРТУВАЛА після
      їхнього запиту, — з її підсумком і позначкою `coalesced`.

    Чотири запити разом і десять під час збірки — дві збірки, а не чотирнадцять.
    І жоден виклик не повертає реєстр, старіший за власний запит: збірка, що
    вже йшла, коли його попросили, цей запит не закриває.

    Зливаються лише повні збірки (`rescan`, без `fetch_cloud`): вужча збірка
    ширшого запиту не закриває, тож вона йде, як ішла.
    """
    if not rescan or fetch_cloud:
        return _rebuild_now(rescan=rescan, fetch_cloud=fetch_cloud)
    import contextlib
    import time

    from nyshporka.core.xrate import LockTimeout, _locked

    def ask(q: dict[str, Any]) -> None:
        q["asked"] = int(q["asked"]) + 1

    mine = int(_queue(ask)["asked"])
    build_lock = _build_paths()[0]
    deadline = time.monotonic() + wait
    while True:
        q = _queue()
        if int(q["done"]) >= mine and isinstance(q.get("result"), dict):
            return {**q["result"], "coalesced": True}
        stack = contextlib.ExitStack()
        try:
            stack.enter_context(_locked(build_lock, timeout=0))
        except LockTimeout:
            stack.close()
            if time.monotonic() > deadline:
                raise LockTimeout(
                    f"збірка реєстру зайнята іншим процесом понад {wait:.0f} с — "
                    f"замок {build_lock}") from None
            time.sleep(1.0)
            continue
        with stack:
            # Перечитати під замком: поки ми його брали, збірку міг закінчити
            # інший процес — тоді наш запит уже закрито.
            q = _queue()
            if int(q["done"]) >= mine and isinstance(q.get("result"), dict):
                return {**q["result"], "coalesced": True}
            upto = int(q["asked"])
            res = _rebuild_now(rescan=rescan, fetch_cloud=fetch_cloud)

            def finish(q: dict[str, Any], upto: int = upto,
                       res: dict[str, Any] = res) -> None:
                q["done"] = max(int(q["done"]), upto)
                q["result"] = res

            _queue(finish)
            return res


def _rebuild_now(*, rescan: bool = True, fetch_cloud: bool = False) -> dict[str, Any]:
    """Перезібрати реєстр цілком: опис справ на диску, тоді сам зріз.

    🔴 Два кроки, а не один, і саме тому вони тут разом. `build_index()` лише
    читає опис справ (`case_library.json`); зібрати індекс, не перечитавши диск,
    означає побудувати зріз на бібліотеці, якої ще немає, — і він виходить не
    порожній, а неправильний: справа без шифри, прогони нічиї. Тобто гірший за
    відсутній, бо виглядає як відповідь. Перший виклик у обхід цієї функції вже
    дав рівно таку картину, тож окремих «зберу лише індекс» бути не повинно.

    `rescan=False` лишається для випадку, коли диск щойно перечитали.

    `fetch_cloud` дозволяє стягнути PDF, які хмара вивантажила («лише
    онлайн»): без нього їх сторінки беруться лише з кешу, а непораховані йдуть
    у `cloud` відповіді (див. `pdfcount`).
    """
    from nyshporka import pdfcount

    entries = 0
    with pdfcount.session(fetch=fetch_cloud) as sess:
        if rescan:
            from nyshporka.library import build_library, write_library

            rows = build_library()
            write_library(rows)
            entries = len(rows)
        res = build_index()
    _note_history()
    from nyshporka.cases.walk import cut_report

    # Що обрізала стеля глибини обходу (`cases.walk`) — лише щойно обійдене.
    cut = (cut_report() or {}) if rescan else {}
    return {"entries": entries, "rescanned": rescan, **res,
            "depth_cut": {"depth": int(cut.get("depth") or 0),
                          "cut": list(cut.get("cut") or [])},
            "cloud": {"files": len(sess.skipped), "bytes": sess.nbytes,
                      "skipped": dict(sess.skipped)}}


def _note_history() -> None:
    """Покласти зріз у журнал спостережень (`core.history`).

    🔴 Саме тут, а не в диспетчері операцій: числа щойно пораховані й лежать у
    базі, тож зріз коштує один запит. Вішати його на кожну мутацію означало б
    ходити в реєстр, канон і перелік прогонів там, де на графік ніхто не
    дивиться.

    Невдача ковтається: журнал — надбудова над реєстром, і перезбірка не має
    падати через те, що на диск не вдалося дописати рядок.
    """
    try:
        from nyshporka.core import history

        s = stats()
        # 🔴 `htr_pages` і `pages_noted` беруться з тих самих джерел, що й у
        # бекфілі та в дашборді, а не з реєстру. Реєстр рахує ті самі речі
        # вужче — лише те, що розклалось по справах, — і підмішати його число
        # в ту саму криву означало б намалювати падіння там, де просто змінився
        # вимірювач.
        history.record({
            "cases": s.get("cases"), "frames": s.get("frames"),
            "ordered": s.get("ordered"),
            "htr_none": s.get("htr_none"), "no_fuzzy": s.get("fuzzy_none"),
            "hits_open": s.get("fuzzy_hits_open"),
            **_journal_measures(),
        }, by="cases.build")
    except Exception:
        pass


def _journal_measures() -> dict[str, Any]:
    """Лічильники, чиє джерело спільне для журналу, бекфілу й дашборда."""
    out: dict[str, Any] = {}
    try:
        from nyshporka import htr_store

        runs = htr_store.list_cases()
        out["runs"] = len(runs)
        out["htr_pages"] = htr_store.unique_pages(runs)
    except Exception:
        pass
    try:
        from nyshporka.pagestore import store

        out["pages_noted"] = store.totals()["pages"]
    except Exception:
        pass
    try:
        from nyshporka.storage import canon_stats

        canon = canon_stats.summary()
        if canon.get("present"):
            out["canon_persons"] = canon["persons"]
            out["canon_facts"] = canon["facts"]
            out["canon_sources"] = canon["sources"]
    except Exception:
        pass
    return out
