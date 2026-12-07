"""🕯 Arolsen Archives — іменний покажчик документів про переслідуваних і переміщених.

Онлайн-колекції Arolsen Archives (`collections.arolsen-archives.org`): понад
40 млн рядків про людей, що пройшли нацистські табори, примусову працю в
Райху, табори переміщених осіб (DP), еміграцію після війни; серед колекцій —
картки, отримані 1994 р. від Російського Червоного Хреста (картки
«Arbeitsbuch für Ausländer» остарбайтерів), реєстри DP, списки еміграції.
Рядок покажчика — це особа в документі: прізвище, ім'я, дата й місце
народження (коли їх записано), колекція. Сам документ — кадри, які віддає
той самий сервер.

🔑 Навіщо в Нишпорці. Людина, яка «під час війни потрапила до Німеччини», а
потім осіла в іншій країні, у метриках села зникає саме тоді, коли рідні її
шукають. Картка праці чи реєстрація DP часто має те, чого немає ніде: дату й
місце народження з повітом, найближчого родича з адресою в селі, господаря й
місце праці.

🔑 Пошук — один рядок на сервері, і він ловить і ПРІЗВИЩА, і МІСЦЯ народження
(«Brzezany» знаходить людей, народжених там). До того ж сервер розширює
запит фонетично (`synSearch`): польське написання дає й угорські та німецькі
схожі прізвища. Тому:
- запит — по одному написанню; варіанти перебирати окремими запитами;
- місце народження писали на слух німецькі писарі, і написання не вгадати:
  спершу прізвище, потім повторний запит місцем У НАПИСАННІ з картки;
- у загальне віяло `nysh find` джерело не входить (`explicit_only`): назва
  села, підставлена як прізвище, принесла б сотні чужих людей.

🛡 Пошук тримається на сесії сервера: запит будується одним викликом, а
лічильник і рядки беруться наступними — з тим самим `uniqueId` і кукою
`ASP.NET_SessionId`. Без куки сервер мовчки відповідає НЕфільтрованим
лічильником (усі ~43 млн) і порожнім переліком; заміряно 07.12.2026. Порожній
перелік у такому разі — не нуль, тому лічильник понад `UNFILTERED_FLOOR`
відмовляє гучно.

⚠ Програмного інтерфейсу Arolsen не документує: виклики ті самі, що робить
їхня сторінка пошуку. Темп — спільний на машину й помірний.

Адресація (`ref`): `doc:<ObjId>` — документ (кадри картки чи списку).
"""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from nyshporka.sources.base import (
    FetchResult,
    Hit,
    Hits,
    Manifest,
    ProgressFn,
    SourceAbout,
    SourceError,
    SourceScope,
)
from nyshporka.sources.http import Fetcher, HttpError, offline

SITE = "https://collections.arolsen-archives.org"
API = "https://collections-server.arolsen-archives.org/ITS-WS.asmx/"

#: Лічильник, вищий за цей, — ознака, що сервер запиту не застосував (уся
#: база ~43 млн рядків). Справжній запит по одному прізвищу дає тисячі.
UNFILTERED_FLOOR = 5_000_000

#: Скільки рядків покажчика забирати найбільше: фонетичне розширення дає
#: тисячі рядків на поширене прізвище, а кожна сторінка — окремий запит.
MAX_ROWS = 500

RATE_KEY = "arolsen"
RATE_MAX = 10
RATE_WINDOW = 10.0

_HEADERS = {"Origin": SITE, "Referer": f"{SITE}/",
            "Accept": "application/json, text/plain, */*"}


def iso_dob(raw: str) -> str:
    """«03/14/1931» → «1931-03-14»; рік лишається роком; сміття — порожньо.

    Сервер віддає дату американським порядком (місяць/день/рік): так стоїть і
    на самій картці, звірено з кадром 07.12.2026.
    """
    s = (raw or "").strip()
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        mo, d, y = (int(x) for x in m.groups())
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
        return str(y)
    m = re.fullmatch(r"(\d{4})", s)
    return m.group(1) if m else ""


def image_url(raw: str) -> str:
    """Адреса кадру з відповіді сервера: там зворотні скісні замість прямих."""
    u = (raw or "").replace("\\", "/")
    u = re.sub(r"^https?:/+", "https://", u)
    return u if u.startswith("https://") else ""


@dataclass(frozen=True)
class Person:
    """Рядок покажчика: особа в документі."""

    obj_id: str
    last: str
    first: str
    dob: str
    place: str
    collection: str
    father: str = ""
    mother: str = ""
    nationality: str = ""
    residence: str = ""

    @property
    def richness(self) -> int:
        return sum(bool(x) for x in (self.dob, self.place, self.father, self.mother,
                                     self.nationality, self.residence))


def parse_person(row: dict[str, Any]) -> Person:
    """Рядок відповіді `GetPersonList` → `Person`. Без `ObjId` — не рядок покажчика."""
    oid = str(row.get("ObjId") or "").strip()
    if not oid:
        raise SourceError("рядок покажчика без ObjId — відповідь сервера змінилась, "
                          "і перелік із неї був би вигаданим")

    def g(k: str) -> str:
        return " ".join(str(row.get(k) or "").split())

    res = " ".join(x for x in (g("Last_residence"), g("Last_residence_town"),
                               g("Last_residence_country")) if x)
    return Person(obj_id=oid, last=g("LastName"), first=g("FirstName"),
                  dob=iso_dob(g("Dob")) or g("Year"), place=g("PlaceBirth"),
                  collection=g("Signature"), father=g("Father"), mother=g("Mother"),
                  nationality=g("Nationality"), residence=res)


def group_documents(rows: list[Person]) -> list[list[Person]]:
    """Рядки → документи: один документ буває кількома рядками (написання, родина).

    Порядок — як у видачі сервера; перший рядок документа — найповніший.
    """
    order: list[str] = []
    docs: dict[str, list[Person]] = {}
    for p in rows:
        if p.obj_id not in docs:
            order.append(p.obj_id)
            docs[p.obj_id] = []
        docs[p.obj_id].append(p)
    return [sorted(docs[o], key=lambda p: -p.richness) for o in order]


class ArolsenSource:
    """Arolsen Archives: особи в документах війни й переміщення. Живий запит."""

    id = "arolsen"
    label = "Arolsen Archives (примусова праця, табори, DP, еміграція)"
    caps = frozenset({"search", "manifest", "fetch"})
    #: База ОСІБ і місць народження: загальний `catalog.search` її не питає.
    explicit_only = True
    about = SourceAbout(
        answers="чи потрапила людина на примусові роботи, до табору чи в табір "
                "переміщених осіб і що про неї записано: дата й місце народження, "
                "родич, місце праці, виїзд після війни",
        gives="особу в документі (прізвище, ім'я, дата й місце народження, колекція) "
              "з адресою документа; кадри документа — `nysh get arolsen doc:<id>`",
        not_gives="метрик і документів, що лишились в Україні; людей, чиї документи "
                  "до Arolsen не дійшли; живих родичів — лише слід, від якого шукати",
        where_class="іменна база війни й переміщення",
        scope=SourceScope(years=(1933, 1960),
                          genres=("картки примусової праці", "табірні документи",
                                  "реєстрація переміщених осіб", "еміграція"),
                          note="документи нацистських установ, союзних адміністрацій "
                               "і IRO; рядків понад 40 млн, покриття за колекціями "
                               "нерівне"),
        match_on=("person_name", "settlement"), match_how="server",
        zero_means="цього написання немає в покажчику Arolsen серед записаних "
                   "рядків; писарі записували прізвище й місце на слух, тож нуль "
                   "одного написання не закриває інших, а документ без "
                   "проіндексованого імені пошук не бачить",
        pitfalls=("пошук фонетичний: польське написання дає й угорські — читати рядки, а не "
                  "лічильник",
                  "запит ловить і місце народження: назва села як запит дає "
                  "народжених там, а не прізвище",
                  "місце народження німецькою на слух («Bereschany» для "
                  "«Brzeżany»): шукати повторно написанням зі знайденої картки",
                  "дата — місяць/день/рік; на картці й у сімейних переказах "
                  "день і місяць часто розходяться — звіряти з кадром",
                  "загальний `nysh find` цю базу не питає — лише `--source arolsen`"))

    def __init__(self, workspace: Path | None = None, *, client: Any = None) -> None:
        self.workspace = Path(workspace) if workspace else None
        self._client = client
        self._http: Fetcher | None = None
        self._total: int | None = None

    # ── транспорт ────────────────────────────────────────────────────────────

    def _fetcher(self) -> Fetcher:
        if self._http is None:
            limiter = None
            if self._client is None:
                from nyshporka.core.xrate import CrossProcessLimiter

                limiter = CrossProcessLimiter(RATE_KEY, max_events=RATE_MAX,
                                              window=RATE_WINDOW)
            self._http = Fetcher(base=SITE, client=self._client, delay=0.0,
                                 headers=_HEADERS, limiter=limiter)
        return self._http

    def _call(self, client: Any, method: str, body: dict[str, Any]) -> Any:
        """Один виклик сервера в межах сесії (`client` тримає куку)."""
        try:
            r = self._fetcher().post(API + method, json_body=body, client=client)
        except HttpError as exc:
            raise SourceError(f"Arolsen не відповів на {method}: {exc}") from exc
        except OSError as exc:
            raise SourceError(f"Arolsen не відповів на {method}: {exc}") from exc
        try:
            payload = r.json()
        except ValueError as exc:
            raise SourceError(f"Arolsen на {method} відповів не JSON — інтерфейс "
                              f"змінився, і нуль із цього був би вигаданим") from exc
        if not isinstance(payload, dict) or "d" not in payload:
            raise SourceError(f"Arolsen на {method} відповів без поля `d` — "
                              f"інтерфейс змінився")
        return payload["d"]

    def _session(self) -> Any:
        """Клієнт із кукою на весь пошук; у тестах — двійник."""
        if offline() and self._client is None:
            raise SourceError("мережу вимкнено в цьому середовищі — Arolsen не опитано")
        return self._fetcher().client()

    # ── пошук ────────────────────────────────────────────────────────────────

    def rows(self, q: str, *, limit: int = MAX_ROWS) -> tuple[int, list[Person]]:
        """Скільки рядків знайшов сервер і перші `limit` із них."""
        q = " ".join((q or "").split())
        if not q:
            return 0, []
        uid = str(uuid.uuid4())
        with self._session() as c:
            built = self._call(c, "BuildQueryGlobalForAngular",
                               {"uniqueId": uid, "lang": "en", "archiveIds": [],
                                "strSearch": q, "synSearch": True})
            if built is not True:
                raise SourceError("Arolsen не прийняв запит (BuildQuery повернув "
                                  f"{built!r}) — це відмова, а не нуль")
            raw = self._call(c, "GetCount", {"uniqueId": uid, "lang": "en",
                                             "searchType": "person", "useFilter": False})
            try:
                total = int(str(raw))
            except ValueError as exc:
                raise SourceError(f"Arolsen назвав лічильник {raw!r} — інтерфейс "
                                  f"змінився") from exc
            if total >= UNFILTERED_FLOOR:
                raise SourceError(
                    f"Arolsen повернув лічильник усієї бази ({total}) — запит не "
                    f"застосовано (сесія не втрималась); це відмова, а не нуль")
            out: list[Person] = []
            want = min(total, max(0, limit))
            while len(out) < want:
                page = self._call(c, "GetPersonList",
                                  {"uniqueId": uid, "lang": "en", "rowNum": len(out),
                                   "orderBy": "LastName", "orderType": "asc"})
                if not isinstance(page, list):
                    raise SourceError("Arolsen віддав перелік не списком — інтерфейс "
                                      "змінився")
                if not page:
                    if not out:
                        raise SourceError(
                            f"Arolsen назвав {total} рядків, а перелік порожній — "
                            f"сесія не втрималась; це відмова, а не нуль")
                    break
                out += [parse_person(r) for r in page]
        self._total = total
        return total, out[:want]

    def search(self, q: str, *, limit: int = 30) -> list[Hit]:
        """Документи за прізвищем або місцем народження (одне написання).

        `limit` — скільки ДОКУМЕНТІВ показати; рядків береться до `MAX_ROWS`.
        🔴 Скільки рядків знайшов сервер — у `Hits.truncated`, коли показано не
        всі: «показано 20» без «з 830» читалось би як повний перелік.
        """
        total, rows = self.rows(q, limit=MAX_ROWS)
        out = Hits()
        docs = group_documents(rows)
        for doc in docs[:max(0, limit)]:
            p = doc[0]
            names = sorted({f"{x.last} {x.first}".strip() for x in doc})
            note = " · ".join(x for x in (
                f"батько: {p.father}" if p.father else "",
                f"мати: {p.mother}" if p.mother else "",
                p.nationality,
                f"останнє місце: {p.residence}" if p.residence else "",
                ("у документі: " + "; ".join(names)) if len(names) > 1 else "") if x)
            out.append(Hit(source=self.id, ref=f"doc:{p.obj_id}",
                           title=f"{p.last} {p.first}".strip(), years=p.dob,
                           place=p.place, shifra=p.collection, archive="Arolsen Archives",
                           acquirable=True, url=f"{SITE}/en/document/{p.obj_id}",
                           note=note[:600]))
        if total > len(rows) or len(docs) > len(out):
            out.truncated = (f"показано {len(out)} документів із {len(docs)} у перших "
                             f"{len(rows)} рядках; сервер знайшов {total} рядків "
                             f"(пошук фонетичний) — уточни написання або візьми "
                             f"місце народження")
        return out

    def catalog_source(self) -> tuple[str, dict[str, Any]]:
        return "live", {"taken": "", "rows": self._total, "host": SITE,
                        "scope": "особи в документах 1933–1960-х: табори, примусова "
                                 "праця, DP, еміграція"}

    # ── документ ─────────────────────────────────────────────────────────────

    @staticmethod
    def _obj(ref: str) -> str:
        oid = (ref or "").removeprefix("doc:").strip()
        if not oid.isdigit():
            raise SourceError(f"адреса документа Arolsen — `doc:<число>`, а не «{ref}»")
        return oid

    def images(self, ref: str) -> list[str]:
        """Адреси кадрів документа в порядку сервера."""
        oid = self._obj(ref)
        with self._session() as c:
            got = self._call(c, "GetFileByObj", {"objId": oid, "lang": "en"})
        if not isinstance(got, list):
            raise SourceError("Arolsen віддав кадри не списком — інтерфейс змінився")
        urls = [image_url(str(x.get("image") or "")) for x in got if isinstance(x, dict)]
        return [u for u in urls if u]

    def manifest(self, ref: str) -> Manifest:
        imgs = self.images(ref)
        oid = self._obj(ref)
        return Manifest(source=self.id, ref=f"doc:{oid}", title=f"Arolsen {oid}",
                        frames=len(imgs),
                        meta={"url": f"{SITE}/en/document/{oid}", "images": imgs})

    def fetch(self, ref: str, dest: Path, *, frames: tuple[int, int] | None = None,
              on_progress: ProgressFn | None = None) -> FetchResult:
        """Кадри документа в теку: `001.jpg`, `002.jpg`… у порядку сервера."""
        imgs = self.images(ref)
        dest = Path(dest)
        dest.mkdir(parents=True, exist_ok=True)
        res = FetchResult(dest=dest)
        lo, hi = frames or (1, len(imgs))
        for i, url in enumerate(imgs, start=1):
            if i < lo or i > hi:
                continue
            out = dest / f"{i:03d}.jpg"
            if out.exists() and out.stat().st_size > 0:
                res.skipped += 1
                continue
            try:
                res.bytes += self._fetcher().download(url, out)
                res.frames += 1
            except (HttpError, OSError) as exc:
                res.blame(exc)
                res.errors.append(f"кадр {i}: {exc}")
            if on_progress is not None:
                on_progress(done=i, total=len(imgs), unit="кадр", note=out.name)
        return res
