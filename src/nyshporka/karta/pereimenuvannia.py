"""📜 Перейменування поселень за офіційними актами: «стара назва → нова» з посиланням.

Метрики села шукають за назвою, якою воно звалось тоді: М'ястківка, Карагач,
Вайсал. Сучасна карта знає Городківку, Нагірне й Василівку. Цей модуль тримає
пари, в яких кожну назву засвідчує ДОКУМЕНТ, а не здогад:

- укази Президії Верховної Ради УРСР 1945–1946 років «Про збереження історичних
  найменувань та уточнення і впорядкування існуючих назв сільрад і населених
  пунктів … області», надруковані у «Відомостях Верховної Ради УРСР» (1947);
  тексти взято з Вікіджерел — вони носій, джерело — сам акт.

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
