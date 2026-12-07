"""🇵🇱 AGAD — метричні книги з-за Бугу: покажчик місцевостей і іменні покажчики парафій.

Головний архів давніх актів (Варшава) тримає метричні книги парафій, що
лишились по той бік кордону 1945 р.: римо-католицькі Львівської
архідієцезії (зесп. 301, 303), греко-католицькі (298), євангелицькі (299),
юдейські (300), православні (302) та ін. — 19 зесполів. Книги прийшли двома
шляхами: старі — з архівів, новіші — з «Archiwum Akt Zabużańskich» Управління
цивільного стану Варшави (USC), коли минав строк закриття.

Два джерела, бо питання два:

- `agad-metryki` — «які книги мого села є в AGAD і за які роки»: зведений
  покажчик місцевостей (`indemetr.html`, 19 зесполів) → одиниці → назва, роки
  й примітки одиниці з інвентаря зеспола (XML). Примітки важать: там написано,
  з якого року село мало власну парафію і куди перейшли його книги.
- `agad-osoby` — «чи є прізвище в проіндексованих книгах парафії»: іменні
  покажчики, які працівники AGAD укладають з 2020 р. по зесп. 301 (народження,
  шлюби, смерті), парафія за парафією (`indmet.html`). Тут збіг дає саме
  людину: ім'я, дату, будинок, батьків, а прізвище роду трапляється й у
  материнських графах — його шукає підрядок по всьому рядку.

🔑 Обидва — ПОЛЬСЬКИМИ назвами: «Brzeżany», а не «Бережани». Запит
кирилицею — відмова з поясненням, а не нуль.

🔴 Закриття за польським законом про акти цивільного стану: народження молодші
за 100 років, шлюби й смерті молодші за 80 років в AGAD не передаються —
вони лишаються в USC Варшави. Нуль AGAD для 1930 р. — не «книги немає».

Кеш сторінок — `data/raw/agad/_cache` простору, `CACHE_TTL_DAYS` днів:
покажчик місцевостей ~0,6 МБ, інвентар 301 ~3 МБ, покажчик народжень
парафії — мегабайти.

Адресація (`ref`): `unit:<зеспол>/<сигнатура>`; рядок покажчика — `row:<код
парафії>/<тип>/<номер рядка>`.
"""
from __future__ import annotations

import html as _html
import re
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from nyshporka.sources.base import Hit, Hits, SourceAbout, SourceError, SourceScope
from nyshporka.sources.http import Fetcher, HttpError, offline

HOST = "https://www.agad.gov.pl/inwentarze/"
LOCALITY_INDEX = "indemetr.html"
NAME_INDEX = "indmet.html"
CACHE_REL = Path("data") / "raw" / "agad" / "_cache"
CACHE_TTL_DAYS = 30
MAX_BYTES = 40 << 20

RATE_KEY = "agad"
RATE_MAX = 6
RATE_WINDOW = 10.0

KINDS = {"B": "народження", "M": "шлюби", "D": "смерті"}

_CYR = re.compile(r"[Ѐ-ӿ]")


def fold(s: str) -> str:
    """Порівняльна форма польської назви: без діакритики й регістру (ł → l)."""
    s = (s or "").replace("ł", "l").replace("Ł", "L")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return " ".join(s.casefold().split())


def decode(raw: bytes) -> str:
    """Сторінка AGAD → текст. Без `charset` у шапці — ISO-8859-2, не cp1250.

    Різниця не косметична: «ś» в ISO-8859-2 — 0xB6, а cp1250 читає той самий
    байт як «¶», і «wś» стає «w¶» (так сторінки й показує браузер без шапки).
    """
    head = raw[:4000].decode("ascii", "ignore")
    m = re.search(r"charset=([\w-]+)", head, re.I)
    enc = m.group(1).lower() if m else ""
    for e in ([enc] if enc else []) + ["utf-8", "iso-8859-2"]:
        try:
            return raw.decode(e)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("iso-8859-2", "replace")


def _cells(row_html: str) -> list[str]:
    return [" ".join(_html.unescape(re.sub(r"<[^>]+>", " ", c)).split())
            for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row_html, re.S | re.I)]


def expand_units(spec: str) -> list[str]:
    """«3-12, 1397, 1903» → ['3', …, '12', '1397', '1903']; сміття пропускається."""
    out: list[str] = []
    for part in re.split(r"[,;]\s*", spec or ""):
        part = part.strip()
        m = re.fullmatch(r"(\d+)\s*-\s*(\d+)", part)
        if m:
            lo, hi = int(m.group(1)), int(m.group(2))
            if lo <= hi and hi - lo <= 500:
                out += [str(n) for n in range(lo, hi + 1)]
            continue
        if re.fullmatch(r"\d+[a-zA-Z]?", part):
            out.append(part)
    return out


@dataclass(frozen=True)
class LocRow:
    """Рядок зведеного покажчика: місцевість у зеспол → його одиниці."""

    name: str
    zesp: str
    units: tuple[str, ...]


def parse_locality_index(page: str) -> tuple[list[LocRow], dict[str, str]]:
    """Зведений покажчик → рядки й адреси інвентарів за номером зеспола.

    🔴 Сторінка без жодного рядка «назва [номер]» — не порожній покажчик, а
    змінена розмітка: нуль із неї був би вигаданим.
    """
    rows: list[LocRow] = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S | re.I):
        c = _cells(tr)
        if len(c) < 2:
            continue
        m = re.match(r"^(.*?)\s*\[(\d{3})\]\s*$", c[0])
        if not m:
            continue
        rows.append(LocRow(name=m.group(1).strip(), zesp=m.group(2),
                           units=tuple(expand_units(c[1]))))
    if not rows:
        raise SourceError("покажчик місцевостей AGAD без жодного рядка «назва [зеспол]» — "
                          "розмітка змінилась, і нуль із неї був би вигаданим")
    links: dict[str, str] = {}
    for href in re.findall(r'href="([^"]+\.xml)"', page, re.I):
        m = re.search(r"(\d{3})[a-z]*\.xml$", href, re.I)
        if m:
            links.setdefault(m.group(1), href.replace("http://", "https://"))
    return rows, links


@dataclass(frozen=True)
class Unit:
    """Одиниця інвентаря: назва, роки, опис і примітки дослівно."""

    sygn: str
    title: str
    years: str
    desc: str = ""
    notes: str = ""
    scans: bool = False


def parse_inventory(page: str) -> dict[str, Unit]:
    """Інвентар зеспола → одиниці за сигнатурою.

    Тіло інвентаря — суцільний текст полів «Sygn.: … Tytuł: … Daty: … Opis: …
    Dawna Sygn.: … Skan: … Język: …», після мови — примітки без підпису.
    """
    body = page.split("</head>", 1)[-1]
    text = " ".join(_html.unescape(re.sub(r"<[^>]+>", " ", body)).split())
    out: dict[str, Unit] = {}
    # 🔴 «Dawna Sygn.:» (давня сигнатура) — поле всередині одиниці, а не її
    # початок: розріз по ньому губив примітки, де стоїть найцінніше.
    parts = re.split(r"(?<!Dawna )\bSygn\.:\s*", text)
    for part in parts[1:]:
        m = re.match(r"(\d+[a-zA-Z]?)\s+(.*)", part)
        if not m:
            continue
        sygn, rest = m.group(1), m.group(2)
        rest = re.split(r"\bMikrofilm:\s", rest, maxsplit=1)[0]

        def field_(name: str, nxt: str, src: str = rest) -> str:
            mm = re.search(rf"{name}:\s*(.*?)\s*(?:{nxt}|$)", src)
            return mm.group(1).strip() if mm else ""

        title = field_("Tytuł", r"Daty:|Opis:")
        years = field_("Daty", r"Opis:|Dawna Sygn\.:|Skan:|Język:")
        desc = field_("Opis", r"Dawna Sygn\.:|Skan:|Język:")
        lang = re.search(r"Język:\s*([a-ząćęłńóśźż]{2,6}\.?(?:,\s*[a-ząćęłńóśźż]{2,6}\.?)*)"
                         r"\s*(.*)$", rest)
        notes = lang.group(2).strip() if lang else ""
        out[sygn] = Unit(sygn=sygn, title=title, years=years, desc=desc,
                         notes=notes, scans="galeria ze skanami" in rest)
    return out


@dataclass(frozen=True)
class Parish:
    """Парафія з іменним покажчиком: код сторінок і які покажчики є."""

    name: str
    code: str
    kinds: tuple[str, ...]


def parse_name_index_list(page: str) -> list[Parish]:
    """Перелік парафій з іменними покажчиками (`indmet.html`)."""
    out: list[Parish] = []
    for li in re.findall(r"<li>(.*?)</li>", page, re.S | re.I):
        name = " ".join(_html.unescape(re.sub(r"<[^>]+>", " ", li.split(":", 1)[0])).split())
        hrefs = re.findall(r'href="[^"]*/([A-Za-z]+[^"/]*?)_([BMD])\.html"', li)
        if not hrefs:
            continue
        code = hrefs[0][0]
        name = re.sub(r"\s*\([A-Z]+\)\s*$", "", name)
        out.append(Parish(name=name, code=code, kinds=tuple(k for _c, k in hrefs)))
    if not out:
        raise SourceError("перелік іменних покажчиків AGAD без жодної парафії — розмітка "
                          "змінилась")
    return out


def _by_label(head: list[str], cells: list[str], label: str) -> str:
    """Перша непорожня клітинка, чия графа в шапці починається з `label`."""
    for h, v in zip(head, cells, strict=False):
        if fold(h).startswith(label) and v:
            return v
    return ""


def parse_name_table(page: str) -> tuple[list[str], list[list[str]]]:
    """Іменний покажчик парафії → шапка й рядки."""
    """Іменний покажчик парафії → шапка й рядки.

    🔴 Шапка шлюбів дворівнева: верхній рядок — групи («дані нареченого»,
    «дані нареченої»), нижній — графи. Підписом береться рядок шапки, у якому
    стільки ж клітинок, скільки в рядку даних; інакше «прізвище нареченої»
    підписувалось би групою нареченого.
    """
    thead = re.search(r"<thead[^>]*>(.*?)</thead>", page, re.S | re.I)
    body = page[thead.end():] if thead else page
    rows = [c for c in (_cells(t) for t in re.findall(r"<tr[^>]*>(.*?)</tr>", body,
                                                        re.S | re.I)) if c]
    heads = ([_cells(t) for t in re.findall(r"<tr[^>]*>(.*?)</tr>", thead.group(1),
                                            re.S | re.I)] if thead else [])
    if not thead and rows:
        heads, rows = [rows[0]], rows[1:]
    if not heads:
        raise SourceError("іменний покажчик AGAD без таблиці — розмітка змінилась")
    width = max((len(r) for r in rows[:50]), default=0)
    head = next((h for h in reversed(heads) if len(h) == width), heads[-1])
    return head, rows


class _Cache:
    """Сторінки AGAD на диску простору; без простору — лише в пам'яті."""

    def __init__(self, workspace: Path | None, client: Any = None) -> None:
        self.dir = (Path(workspace) / CACHE_REL) if workspace else None
        self._client = client
        self._http: Fetcher | None = None
        self._mem: dict[str, str] = {}

    def _fetcher(self) -> Fetcher:
        if self._http is None:
            limiter = None
            if self._client is None:
                from nyshporka.core.xrate import CrossProcessLimiter

                limiter = CrossProcessLimiter(RATE_KEY, max_events=RATE_MAX,
                                              window=RATE_WINDOW)
            self._http = Fetcher(base=HOST.rstrip("/"), client=self._client, delay=0.0,
                                 limiter=limiter)
        return self._http

    def page(self, name: str) -> str:
        if name in self._mem:
            return self._mem[name]
        leaf = name.rsplit("/", 1)[-1]
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", leaf):
            raise SourceError(f"адреса AGAD «{name}» не схожа на сторінку інвентаря")
        path = (self.dir / leaf) if self.dir else None
        if path is not None and path.is_file():
            age = (time.time() - path.stat().st_mtime) / 86400
            if age <= CACHE_TTL_DAYS:
                txt = decode(path.read_bytes())
                self._mem[name] = txt
                return txt
        if offline() and self._client is None:
            raise SourceError("мережу вимкнено в цьому середовищі — AGAD не опитано")
        url = name if name.startswith("http") else HOST + name
        try:
            r = self._fetcher().get(url, max_bytes=MAX_BYTES)
        except (HttpError, OSError) as exc:
            raise SourceError(f"AGAD не віддав {name}: {exc}") from exc
        blob = getattr(r, "content", None)
        raw = bytes(blob) if blob is not None else str(getattr(r, "text", "")).encode()
        if path is not None:
            from nyshporka.utils.atomic import atomic_write_bytes

            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_bytes(path, raw)
        txt = decode(raw)
        self._mem[name] = txt
        return txt


def _refuse_cyrillic(q: str, what: str) -> None:
    if _CYR.search(q or ""):
        raise SourceError(f"{what} AGAD — польськими назвами: спитай «Brzeżany», а не "
                          f"«Бережани»; кирилиця тут дала б вигаданий нуль")


_SCOPE = SourceScope(years=(1604, 1951),
                     genres=("метричні книги",),
                     note="парафії з-за Бугу: римо-католицькі Львівської архідієцезії, "
                          "греко-католицькі, євангелицькі, юдейські, православні; "
                          "народження новіші за 100 років, шлюби й смерті — за 80 "
                          "років — у USC Варшави, не в AGAD")


class AgadMetrykiSource:
    """Які метричні книги села є в AGAD: покажчик місцевостей 19 зесполів."""

    id = "agad-metryki"
    label = "AGAD: метричні книги з-за Бугу (покажчик місцевостей)"
    caps = frozenset({"search"})
    about = SourceAbout(
        answers="які метричні книги мого села (парафії) лежать в AGAD і за які роки",
        gives="одиниці всіх 19 зесполів метрик AGAD, де названо місцевість: "
              "назва книги, роки, примітки інвентаря (з якого року село мало "
              "свою парафію, де копія)",
        not_gives="самих записів (скани — у галереї AGAD і на Szukaj w Archiwach); "
                  "книг, що лишились в Україні чи в USC Варшави",
        where_class="каталог за селом",
        scope=_SCOPE,
        match_on=("settlement",), match_how="normalized",
        zero_means="у зведеному покажчику місцевостей AGAD (19 зесполів, тестова "
                   "версія) немає місцевості з цією польською назвою — книги "
                   "могли лишитись в Україні, у USC Варшави (молодші за строк "
                   "закриття) або загинути",
        pitfalls=("лише польська назва: «Brzeżany», не «Бережани»",
                  "покажчик місцевостей тестовий (з липня 2025, 19 зесполів) — "
                  "назва в самій одиниці буває, а в покажчику ні",
                  "народження новіші за 100 років, шлюби й смерті — за 80 — "
                  "лишаються в USC Варшави: нуль AGAD для них нічого не каже",
                  "примітку одиниці читати: «samodzielna parafia od 1912» каже, "
                  "що книги після цього року шукати під новою парафією"))

    def __init__(self, workspace: Path | None = None, *, client: Any = None) -> None:
        self.workspace = Path(workspace) if workspace else None
        self._cache = _Cache(self.workspace, client)
        self._rows: int | None = None

    def search(self, q: str, *, limit: int = 30) -> list[Hit]:
        q = " ".join((q or "").split())
        if not q:
            return Hits()
        _refuse_cyrillic(q, "покажчик місцевостей")
        rows, links = parse_locality_index(self._cache.page(LOCALITY_INDEX))
        self._rows = len(rows)
        needle = fold(q)
        picked = [r for r in rows if needle in fold(r.name.split(",")[0])]
        out = Hits()
        inventories: dict[str, dict[str, Unit]] = {}
        seen: set[tuple[str, str]] = set()
        for r in picked:
            if r.zesp not in inventories:
                url = links.get(r.zesp, "")
                try:
                    inventories[r.zesp] = parse_inventory(self._cache.page(url)) if url else {}
                except SourceError:
                    inventories[r.zesp] = {}
            inv = inventories[r.zesp]
            for sygn in r.units:
                if (r.zesp, sygn) in seen:
                    continue
                seen.add((r.zesp, sygn))
                u = inv.get(sygn)
                note = " · ".join(x for x in (
                    f"місцевість у покажчику: {r.name}",
                    u.desc if u else "",
                    "скани в галереї AGAD" if u and u.scans else "",
                    u.notes if u else "опис одиниці в інвентарі не розібрано") if x)
                out.append(Hit(source=self.id, ref=f"unit:{r.zesp}/{sygn}",
                               title=(u.title if u and u.title else f"AGAD {r.zesp}/{sygn}"),
                               years=u.years if u else "", place=r.name,
                               shifra=f"AGAD {r.zesp}/{sygn}", archive="AGAD",
                               fond=r.zesp, acquirable=False,
                               url=links.get(r.zesp, HOST + LOCALITY_INDEX),
                               note=note[:900]))
        if len(out) > limit:
            total = len(out)
            out = Hits(out[:limit])
            out.truncated = f"показано {limit} одиниць із {total} — звузь назву"
        return out

    def catalog_source(self) -> tuple[str, dict[str, Any]]:
        return "live", {"taken": "", "rows": self._rows, "host": HOST + LOCALITY_INDEX,
                        "scope": "19 зесполів метричних книг AGAD (тестовий покажчик)"}


def split_person_query(q: str) -> tuple[str, str]:
    """«Kowalski @ Brzeżany» → ('Kowalski', 'Brzeżany'). Без парафії — відмова."""
    if "@" not in (q or ""):
        raise SourceError("іменні покажчики AGAD — по парафіях: запит «<прізвище> @ "
                          "<парафія>», напр. «Kowalski @ Brzeżany»; парафію села дає "
                          "`nysh find \"<село>\" --source agad-metryki`")
    surname, parish = (x.strip() for x in q.split("@", 1))
    if not surname or not parish:
        raise SourceError("потрібні і прізвище, і парафія: «<прізвище> @ <парафія>»")
    return surname, parish


class AgadOsobySource:
    """Іменні покажчики метрик AGAD (зесп. 301) — прізвище в книгах парафії."""

    id = "agad-osoby"
    label = "AGAD: іменні покажчики метрик парафій (зесп. 301)"
    caps = frozenset({"search"})
    #: Покажчик ОСІБ по парафії: загальний `catalog.search` його не питає.
    explicit_only = True
    about = SourceAbout(
        answers="чи є прізвище в проіндексованих метриках парафії — і хто саме: "
                "дата, будинок, батьки, звідки",
        gives="рядки іменних покажчиків AGAD (народження, шлюби, смерті) з "
              "прізвищем у будь-якій графі — і в материнських — з сигнатурою й "
              "сторінкою книги",
        not_gives="парафій, ще не проіндексованих (проєкт іде за абеткою); книг "
                  "новіших за строк закриття",
        where_class="індекс метрик",
        scope=SourceScope(years=(1604, 1945), genres=("метричні книги",),
                          note="лише парафії зесп. 301 з готовим покажчиком "
                               "(перелік — indmet.html, поповнюється)"),
        match_on=("person_name",), match_how="normalized",
        zero_means="у покажчиках цієї парафії (народження, шлюби, смерті — які є) "
                   "немає рядка з цим написанням ні в одній графі; покажчик "
                   "укладено з книг AGAD, і роки поза ними він не бачить",
        pitfalls=("запит — «<прізвище> @ <парафія>» польськими назвами",
                  "прізвище дівоче стоїть у графах матері й бабусь: рід трапляється "
                  "там частіше, ніж у графі дитини",
                  "написання різні («Kowalczuk» / «Kowalczyk») — перебирати кожне",
                  "загальний `nysh find` ці покажчики не питає — лише "
                  "`--source agad-osoby`"))

    def __init__(self, workspace: Path | None = None, *, client: Any = None) -> None:
        self.workspace = Path(workspace) if workspace else None
        self._cache = _Cache(self.workspace, client)

    def parishes(self) -> list[Parish]:
        return parse_name_index_list(self._cache.page(NAME_INDEX))

    def search(self, q: str, *, limit: int = 30) -> list[Hit]:
        surname, parish = split_person_query(q)
        _refuse_cyrillic(surname + parish, "іменні покажчики")
        want = fold(parish)
        all_p = self.parishes()
        matched = [p for p in all_p if fold(p.name) == want] or \
                  [p for p in all_p if want in fold(p.name)]
        if not matched:
            raise SourceError(f"парафії «{parish}» немає серед {len(all_p)} з іменним "
                              f"покажчиком AGAD — це не нуль прізвища, а покажчика "
                              f"ще немає")
        needle = fold(surname)
        out = Hits()
        scanned: list[str] = []
        for p in matched:
            for kind in p.kinds:
                head, rows = parse_name_table(self._cache.page(f"{p.code}_{kind}.html"))
                scanned.append(f"{p.name} {KINDS.get(kind, kind)} {len(rows)}")
                for n, cells in enumerate(rows, start=1):
                    if not any(needle in fold(c) for c in cells):
                        continue
                    pairs = [f"{h}: {v}" for h, v in zip(head, cells, strict=False) if v]
                    out.append(Hit(source=self.id, ref=f"row:{p.code}/{kind}/{n}",
                                   title=" ".join(x for x in cells[:3] if x and x != "[brak]"),
                                   years=(_by_label(head, cells, "data slubu")
                                          or _by_label(head, cells, "data zgonu")
                                          or _by_label(head, cells, "data")),
                                   place=_by_label(head, cells, "miejsce"),
                                   shifra=f"AGAD 301/{cells[-1]}" if cells else "",
                                   archive="AGAD", fond="301", acquirable=False,
                                   url=f"{HOST}{p.code}_{kind}.html",
                                   note=(f"{KINDS.get(kind, kind)} · " + " · ".join(pairs))[:900]))
        total = len(out)
        if total > limit:
            out = Hits(out[:limit])
        if total > limit:
            out.truncated = (f"показано {limit} рядків із {total}; прошукано: "
                             + "; ".join(scanned))
        return out

    def catalog_source(self) -> tuple[str, dict[str, Any]]:
        return "live", {"taken": "", "rows": None, "host": HOST + NAME_INDEX,
                        "scope": "іменні покажчики парафій зесп. 301"}


__all__ = ["AgadMetrykiSource", "AgadOsobySource", "decode", "expand_units", "fold",
           "parse_inventory", "parse_locality_index", "parse_name_index_list",
           "parse_name_table", "split_person_query"]
