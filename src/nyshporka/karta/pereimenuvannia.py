"""📜 Перейменування поселень за офіційними актами: «стара назва → нова» з посиланням.

Метрики села шукають за назвою, якою воно звалось тоді: М'ястківка, Карагач,
Вайсал. Сучасна карта знає Городківку, Нагірне й Василівку. Цей модуль тримає
пари, в яких кожну назву засвідчує ДОКУМЕНТ, а не здогад:

- укази Президії Верховної Ради УРСР 1945–1946 років «Про збереження історичних
  найменувань та уточнення і впорядкування існуючих назв сільрад і населених
  пунктів … області», надруковані у «Відомостях Верховної Ради УРСР» (1947);
  тексти взято з Вікіджерел — вони носій, джерело — сам акт;
- постанови Верховної Ради України 2015–2024 років про перейменування
  (декомунізація й дерусифікація) — з офіційного сайту zakon.rada.gov.ua;
- другі назви з зведеного каталогу метричних книг ЦДІАК України — «Вірмени
  (Армяни)»: архів сам пише село двома назвами. Це не перейменування з датою, а
  `vyd = "друга назва"`: котра з двох старша, каталог не каже.

Ланцюжок (Жовтневе 1945 року → Каракурт 2016-го) складається лише з двох актів:
рядок, чия нова назва вже не сучасна, дістає поселення від пізнішого акта з тією
самою областю й районом (`dobuduvaty_lantsiuzhky`).

🔴 Джерело правди — лише акт. Другі назви Вікіданих і прив'язки книг, які
поставив автомат карти, сюди не йдуть: перші не мають свідка, другі зроблені за
першими (рішення дослідника 16.12.2026). Тому в кожному рядку стоять дата акта,
номер і сторінки «Відомостей» та адреса тексту.

🔴 Пара без сучасного поселення — теж запис. Хутір, якого вже немає, чи село,
перейменоване вдруге, лишаються в наборі з порожнім `qid`: для архівного пошуку
«хутір Кундук 1945 року став хутором Долинка» корисне й без точки на карті.

🔴 До сучасного поселення (`qid`) пара прив'язується, лише коли сходяться
назва, область і район акта. Устрій 1945–46 років не збігається з нинішнім
(Ізмаїльська область — тепер Одеська, Черкаської не було), тож область акта
розгортається в області-наступниці (`NASTUPNYTSI`). «Єдине в області, але район
не підтверджено» не береться: села з указу може не бути в довіднику, і пара
лягла б на тезку.

Набір — `pereimenuvannia.tsv` поруч; збирає його `tools/pereimenuvannia.py`.
"""
from __future__ import annotations

import csv
import difflib
import html as _html
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from nyshporka.geog.gazetteer import norm_name

NABIR = Path(__file__).resolve().parent / "pereimenuvannia.tsv"
#: Коли набір зібрано з текстів актів — «вік» відповіді для покриття.
ZRIZ = "2026-12-16"
#: Що в наборі є — і чого немає: нуль за назвою означає лише «не в цих актах».
OBSIAH = ("укази Президії ВР УРСР 1945–1946, постанови Верховної Ради України 2015–2024, "
          "другі назви з каталогу метричних книг ЦДІАК; перейменувань до 1945 року й "
          "окремих актів 1947–2014 років тут немає")

POLIA = ("stara", "nova", "typ", "raion", "oblast", "data", "vyd", "akt", "drukovano",
         "url", "revid", "qid")


@dataclass(frozen=True)
class Pereimenuvannia:
    """Один рядок акта. `qid` порожній — сучасного поселення не знайдено однозначно."""

    stara: str
    nova: str
    typ: str          # село | хутір | селище | місто …  — як названо в акті
    raion: str        # район за актом (устрій року акта)
    oblast: str       # область за актом
    data: str         # дата акта, РРРР-ММ-ДД
    vyd: str          # перейменування | уточнення (той самий корінь, інший правопис)
    #                   | друга назва (каталог ЦДІАК: stara — назва в дужках, nova — гасло)
    akt: str          # назва акта
    drukovano: str    # де надруковано: «Відомості Верховної Ради УРСР, 1947, № 3–4, с. …»
    url: str          # адреса тексту
    revid: str        # версія сторінки-носія, з якої взято текст
    qid: str = ""     # сучасне поселення довідника карти


# ── розбір тексту акта ───────────────────────────────────────────────────────

_TYP = (r"(?i:село|селище міського типу|селище|хутір|місто|містечко|смт|висілок|виселок|"
        r"роз'їзд|станцію|станція|радгосп|колонію|колонія|слободу|слобода|присілок)")
_SL = r"[А-ЯІЇЄҐа-яіїєґ0-9][А-ЯІЇЄҐа-яіїєґ0-9'’ʼ\-]*"
_NAZVA = rf"({_SL}(?: {_SL}){{0,3}}?)"
#: «Село Скопці іменувати село Веселинівка» · «хутір Кундук іменувати хутір Долинка» ·
#: «Хутір Лернера, Мироцької сільської Ради, іменувати хутір Підмироцький».
PARA = re.compile(
    rf"({_TYP}) {_NAZVA},? (?:[А-ЯІЇЄҐ][^—;.]{{0,60}}? (?:сільради|сільської Ради),? )?"
    rf"(?:іменувати|перейменувати(?: в| на)?) ({_TYP}) {_NAZVA}(?= і | та |[,.;]|$| —)")
_RAION = re.compile(
    r"(?:^|\. |\d\. )(?:\d+\. )?([А-ЯІЇЄҐ][а-яіїєґ'’ʼ\-]+(?:-[А-ЯІЇЄҐ][а-яіїєґ'’ʼ]+)?"
    r"(?: [А-ЯІЇЄҐ][а-яіїєґ'’ʼ\-]+)?) (?:сільський )?район(?= )")
_OBL_ROD = re.compile(r"([А-ЯІЇЄҐ][а-яіїєґ'’ʼ\-]+(?:-[А-ЯІЇЄҐ][а-яіїєґ'’ʼ]+)?ьк)ої(?=,| та| і| област)")
_OBL_ROZDIL = re.compile(r"(?:^|\. )([А-ЯІЇЄҐ][а-яіїєґ'’ʼ\-]+(?:-[А-ЯІЇЄҐ][а-яіїєґ'’ʼ]+)?ьк)а область(?= )")
_TYPY_ZVEDENI = {"станцію": "станція", "колонію": "колонія", "слободу": "слобода",
                 "виселок": "висілок", "селище міського типу": "смт"}


def chystyi_tekst(html: str) -> str:
    """HTML сторінки Вікіджерел → рядок без розмітки, невидимих знаків і підвалу ліцензії."""
    t = re.sub(r"<style.*?</style>", "", html, flags=re.S)
    t = _html.unescape(re.sub(r"<[^>]+>", " ", t)).replace("​", "").replace("\xa0", " ")
    t = re.sub(r"\s+", " ", t)
    kin = t.find("Цей твір")
    return t[:kin] if kin > 0 else t


def _skhozhi(a: str, b: str) -> bool:
    """Той самий корінь іншим правописом: Ново-Попівка → Новопопівка, Янів → Янов."""
    x, y = (re.sub(r"[ \-]", "", norm_name(s)) for s in (a, b))
    return x == y or difflib.SequenceMatcher(None, x, y).ratio() >= 0.8


def oblasti_aktu(nazva_aktu: str) -> list[str]:
    """Області, названі в заголовку акта, у називному: «Ізмаїльська»."""
    return [m.group(1) + "а" for m in _OBL_ROD.finditer(nazva_aktu)]


def rozibraty(tekst: str, nazva_aktu: str) -> list[dict[str, str]]:
    """Пари акта: `stara`, `nova`, `typ`, `raion`, `oblast`, `vyd`.

    Район — останній заголовок «N. Такий-то район» перед парою. Область — із
    заголовка акта; коли їх у заголовку кілька, акт ділить текст розділами
    «Запорізька область», і береться останній розділ перед парою.
    """
    oblasti = oblasti_aktu(nazva_aktu)
    rozdily = ([(m.start(1), m.group(1) + "а") for m in _OBL_ROZDIL.finditer(tekst)]
               if len(oblasti) > 1 else [])
    raiony = [(m.start(1), m.group(1)) for m in _RAION.finditer(tekst)]
    out: list[dict[str, str]] = []
    for m in PARA.finditer(tekst):
        raion = next((r for p, r in reversed(raiony) if p <= m.start()), "")
        if len(oblasti) == 1:
            oblast = oblasti[0]
        else:
            oblast = next((o for p, o in reversed(rozdily) if p <= m.start()), "")
        stara, nova = m.group(2).strip(), m.group(4).strip()
        typ = m.group(1).lower()
        out.append({"stara": stara, "nova": nova, "typ": _TYPY_ZVEDENI.get(typ, typ),
                    "raion": raion, "oblast": oblast,
                    "vyd": "уточнення" if _skhozhi(stara, nova) else "перейменування"})
    return out


# ── постанови Верховної Ради України (zakon.rada.gov.ua) ─────────────────────

_ROD = r"[А-ЯІЇЄҐ][А-ЯІЇЄҐа-яіїєґ'’ʼ\-]*"
#: «село Радянське Русавської сільської ради Ямпільського району на село Нечуївка» ·
#: «село Болгарка Бердянського району Запорізької області на село Софіївка».
PARA_RADA = re.compile(
    rf"({_TYP}) {_NAZVA}"
    # «… сільської ради», з 2024 року «… сільської територіальної громади»; у містах —
    # «… районної в місті Макіївка ради»; при однойменних у громаді — код КАТОТТГ.
    rf"(?: {_ROD}ої (?:сільської|селищної|міської) (?:ради|територіальної громади)){{0,2}}"
    rf"(?: {_ROD}ої районної [ув] місті {_ROD} ради)?"
    rf"(?: (?P<raion>{_ROD}ого) району)?(?: \(код КАТОТТГ \w+\))?"
    rf"(?: (?:(?P<oblast>{_ROD}ої) області|Автономної Республіки Крим))?"
    rf" на ({_TYP}) {_NAZVA}(?=[;.]| \{{|$)")
_ROZDIL_RADA = re.compile(
    rf"\d+\) (?:у|в) (?:(?P<obl>{_ROD})ій області|(?P<krym>Автономній Республіці Крим)|"
    rf"місті (?P<misto>Севастополі|Києві))")
_SHAPKA_RADA = re.compile(
    r"Постанова Верховної Ради України від (\d\d)\.(\d\d)\.(\d{4}) № (\S+)")


def chystyi_tekst_rady(html: str) -> str:
    t = re.sub(r"<(script|style).*?</\1>", "", html, flags=re.S)
    t = _html.unescape(re.sub(r"<[^>]+>", " ", t)).replace("\xa0", " ")
    return re.sub(r"\s+", " ", t)


def shapka_postanovy(tekst: str) -> dict[str, str]:
    """Дата, номер, назва й місце друку постанови — з тексту сторінки для друку."""
    m = _SHAPKA_RADA.search(tekst)
    if not m:
        return {}
    nazva = re.search(r"ПОСТАНОВА Верховної Ради України (.+?)(?= \(Відомості| Верховна Рада"
                      r"| Відповідно| \{)", tekst)
    vvr = re.search(r"\(Відомості Верховної Ради \(ВВР\), ([^)]*)\)", tekst)
    ov = re.search(r"Офіційний вісник України від [\d.]+ — ([^,]*, № \d+)", tekst)
    drukovano = (f"Відомості Верховної Ради України, {vvr.group(1)}" if vvr
                 else f"Офіційний вісник України, {ov.group(1)}" if ov else "")
    return {"data": f"{m.group(3)}-{m.group(2)}-{m.group(1)}", "nomer": m.group(4),
            "akt": (f"Постанова Верховної Ради України від {m.group(1)}.{m.group(2)}."
                    f"{m.group(3)} № {m.group(4)} «{nazva.group(1) if nazva else ''}»"),
            "drukovano": drukovano}


def _naz(rod: str, kin: str) -> str:
    """«Ямпільського» → «Ямпільський», «Тернопільської» → «Тернопільська»."""
    return rod[:-3 if rod.endswith("ого") else -2] + kin if rod else ""


def rozibraty_postanovu(tekst: str) -> list[dict[str, str]]:
    """Пари постанови Ради. Область — із самого рядка або з розділу «N) у … області:»."""
    kin = tekst.find("Голова Верховної Ради")
    tilo = tekst[:kin] if kin > 0 else tekst
    rozdily = [(m.start(), (m.group("obl") + "а") if m.group("obl")
                else "Автономна Республіка Крим" if m.group("krym")
                else {"Севастополі": "Севастополь", "Києві": "Київ"}[m.group("misto")])
               for m in _ROZDIL_RADA.finditer(tilo)]
    out: list[dict[str, str]] = []
    for m in PARA_RADA.finditer(tilo):
        if m.group("oblast"):
            oblast = _naz(m.group("oblast"), "а")
        elif "Автономної Республіки Крим" in m.group(0):
            oblast = "Автономна Республіка Крим"
        else:
            oblast = next((o for p, o in reversed(rozdily) if p <= m.start()), "")
        stara, nova = m.group(2).strip(), m.group(6).strip()
        typ = m.group(1).lower()
        out.append({"stara": stara, "nova": nova, "typ": _TYPY_ZVEDENI.get(typ, typ),
                    "raion": _naz(m.group("raion") or "", "ий"), "oblast": oblast,
                    "vyd": "уточнення" if _skhozhi(stara, nova) else "перейменування"})
    return out


# ── друга назва з каталогу ЦДІАК ─────────────────────────────────────────────

_DRUHA = re.compile(r"^([А-ЯІЇЄҐ][^()]*?)\s*\(([А-ЯІЇЄҐ][а-яіїєґ'’ʼ\-]+(?: [А-ЯІЇЄҐ][а-яіїєґ'’ʼ\-]+)?)\)"
                    r"[\s,;.]*(м-ко|м\.|с\.|сл\.|х\.|хут\.)?")
_SUCHASNE = re.compile(rf"({_ROD}(?:ого|ий)) р-н\w*\.? ({_ROD}ої) обл")
_TYP_CDIAK = {"м-ко": "містечко", "м.": "місто", "с.": "село", "сл.": "слобода",
              "х.": "хутір", "хут.": "хутір"}


def druha_nazva_cdiak(village_uk: str, modern_place: str) -> dict[str, str] | None:
    """«Вірмени (Армяни), с.» + «Кам'янець-Подільського р-ну Хмельницької обл.» → пара.

    Лише коли в дужках одна власна назва, не схожа на гасло: «Березівка (Березове)» —
    варіант написання, «Бандурове (Старе і Нове)» — не назва.
    """
    m = _DRUHA.match(village_uk.strip())
    if not m or _skhozhi(m.group(1), m.group(2)):
        return None
    de = _SUCHASNE.search(modern_place or "")
    return {"stara": m.group(2).strip(), "nova": m.group(1).strip(" ,;."),
            "typ": _TYP_CDIAK.get(m.group(3) or "", ""),
            "raion": (de.group(1) if de.group(1).endswith("ий") else _naz(de.group(1), "ий")) if de else "",
            "oblast": _naz(de.group(2), "а") if de else "", "vyd": "друга назва"}


# ── прив'язка до сучасного поселення ─────────────────────────────────────────

#: Область акта → сучасні області, між якими її землі розійшлись. Без цього
#: черкаське село з київського указу 1946 року шукалось би лише на Київщині.
NASTUPNYTSI: dict[str, tuple[str, ...]] = {
    "Ізмаїльська": ("Одеська",), "Дрогобицька": ("Львівська",),
    "Станіславська": ("Івано-Франківська",), "Ровенська": ("Рівненська",),
    "Сталінська": ("Донецька",), "Ворошиловградська": ("Луганська",),
    "Кам'янець-Подільська": ("Хмельницька",),
    "Київська": ("Київська", "Черкаська", "Київ"),
    "Полтавська": ("Полтавська", "Черкаська", "Київська"),
    "Кіровоградська": ("Кіровоградська", "Черкаська"),
    "Вінницька": ("Вінницька", "Черкаська"),
    "Одеська": ("Одеська", "Миколаївська", "Кіровоградська"),
    "Миколаївська": ("Миколаївська", "Кіровоградська", "Херсонська"),
    "Харківська": ("Харківська", "Сумська"), "Чернігівська": ("Чернігівська", "Сумська"),
    "Запорізька": ("Запорізька", "Херсонська"),
}


def nastupnytsi(oblast: str) -> tuple[str, ...]:
    return NASTUPNYTSI.get(oblast, (oblast,) if oblast else ())


def pryviazaty(para: Mapping[str, str],
               za_nazvoiu: Mapping[str, Iterable[Mapping[str, Any]]]) -> tuple[str, str]:
    """(qid, причина). `za_nazvoiu` — поселення довідника за `norm_name(name_uk)`,
    кожне з `qid`, `admin` (райони, зокрема до 2020 року) і `top` (область).

    qid порожній, а причина каже чому: пропуск має лічитись, а не зникати.
    """
    oblasti = nastupnytsi(para.get("oblast", ""))
    if not oblasti:
        return "", "область акта не названа"
    kand = [r for r in za_nazvoiu.get(norm_name(para["nova"]), ())
            if any(str(r["top"]).startswith(o) for o in oblasti)]
    if not kand:
        return "", "сучасної назви в області немає"
    # «Баришівський» → «баришівськ»: у довіднику район стоїть у називному.
    korin = norm_name(para.get("raion", ""))[:-2]
    u_raioni = [r for r in kand if korin and korin in norm_name(str(r["admin"]))]
    if len(u_raioni) == 1:
        return str(u_raioni[0]["qid"]), "назва, область і район"
    if len(u_raioni) > 1:
        return "", "кілька в тому самому районі"
    return "", ("єдине в області, район не підтверджено" if len(kand) == 1
                else "кілька в області, район не підтверджено")


def dobuduvaty_lantsiuzhky(riadky: list[dict[str, str]]) -> int:
    """Рядкам без поселення дати `qid` пізнішого акта про те саме село: нова назва
    1945 року — стара назва 2016-го, область-наступниця й район ті самі. Скільки добудовано.

    Район мусить зійтись дослівно: «Жовтневе» 1946 року в області — десятки.
    """
    za_staroiu: dict[str, list[dict[str, str]]] = defaultdict(list)
    for r in riadky:
        if r.get("qid") and r["vyd"] != "друга назва":
            za_staroiu[norm_name(r["stara"])].append(r)
    n = 0
    for r in riadky:
        if r.get("qid") or r["vyd"] == "друга назва" or not r["raion"]:
            continue
        dali = {p["qid"] for p in za_staroiu.get(norm_name(r["nova"]), ())
                if p["data"] > r["data"] and p["oblast"] in nastupnytsi(r["oblast"])
                and norm_name(p["raion"]) == norm_name(r["raion"])}
        if len(dali) == 1:
            r["qid"] = dali.pop()
            n += 1
    return n


# ── читання набору ───────────────────────────────────────────────────────────

@cache
def usi(shliakh: Path = NABIR) -> tuple[Pereimenuvannia, ...]:
    """Усі рядки набору. Файла немає — порожньо: набір їде з пакетом, але його
    відсутність не помилка для тих, хто карти не питає."""
    if not shliakh.is_file():
        return ()
    with shliakh.open(encoding="utf-8", newline="") as f:
        return tuple(Pereimenuvannia(**{k: r.get(k) or "" for k in POLIA})
                     for r in csv.DictReader(f, delimiter="\t"))


@cache
def _za_qid(shliakh: Path) -> dict[str, tuple[Pereimenuvannia, ...]]:
    d: dict[str, list[Pereimenuvannia]] = defaultdict(list)
    for p in usi(shliakh):
        if p.qid:
            d[p.qid].append(p)
    return {k: tuple(v) for k, v in d.items()}


@cache
def _za_nazvoiu(shliakh: Path) -> dict[str, tuple[Pereimenuvannia, ...]]:
    d: dict[str, list[Pereimenuvannia]] = defaultdict(list)
    for p in usi(shliakh):
        for n in {norm_name(p.stara), norm_name(p.nova)}:
            d[n].append(p)
    return {k: tuple(v) for k, v in d.items()}


def za_qid(qid: str, *, shliakh: Path = NABIR) -> tuple[Pereimenuvannia, ...]:
    """Акти про це сучасне поселення: якими назвами воно звалось і коли змінило."""
    return _za_qid(shliakh).get(qid, ())


def za_nazvoiu(nazva: str, *, shliakh: Path = NABIR) -> tuple[Pereimenuvannia, ...]:
    """Усі рядки, де назва стоїть старою або новою, — разом із тими, що без `qid`.

    Однойменних багато (Янівка, Мар'янівка): розрізняти за районом і областю
    акта — справа того, хто питає.
    """
    return _za_nazvoiu(shliakh).get(norm_name(nazva), ())
