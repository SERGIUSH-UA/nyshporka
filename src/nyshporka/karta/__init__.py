"""🗺 Карта: книга → сучасні поселення з координатами. Один рушій для клієнта й Супряги.

Чи ляже книга на карту покриття Супряги, вирішує цей модуль — і пакувальник
клієнта (`share pack` показує точку до заливки), і сервер (`app.heo`
перераховує пул). Так само, як ворота `share.gates`: правила однієї копії не
розходяться між кінцями. Перенесено з `nyshporka-online/app/heo.py` 28.10.2026.

Звідки точки — з офлайн-паків каталогу (`NYSHPORKA_CATALOG`): `places`
(поселення Wikidata з координатами й усіма адмінодиницями P131, зокрема
районами до 2020) і газетир ЦДІАК `geog` (історичне село → район і область
«нині»). Немає паків — немає й точок, і це не помилка. Сучасна область точки —
з контурів `oblasti.json` (Україна — OCHA COD-AB, як і райони карти; Молдова —
Natural Earth).

🔴 Губернія чи повіт на картці — це РАЙОН ПОШУКУ, а не покриття (рішення
дослідника 19.10.2026): справа «про вбивство в містечку Мястківка» з шапкою
«Подільська губ.» покриває Мястківку, а не губернію.

🔴 Повіт — жорсткий фільтр. Замір 19.10.2026 на 8203 книгах: без нього
єдиний однойменний у паку бравсь з іншого кінця країни («Васьківці
Летичівського повіту» лягли на Чернігівщину, бо справжніх у паку немає).

🔴 Дві ролі точки — і вони не змішуються на карті:
- `tytul` — село з назви книги чи з місця на картці: покриття справи.
  Точність на вибірці ~95 %.
- `tekst` — згадка з тексту (`places` після збагачення): у метриках це
  здебільшого «звідки люди», у судовій справі — сам предмет. Точність помітно
  нижча, тож карта бере її лише на вимогу.

Слабкі способи (`nechitko` — одна літера різниці; `kvalifikator` —
«Радуляны» → «Старые Радуляны»; `latynka_slabko`) позначені низькою певністю:
на вибірці ~90 %.

Ручний довідник зниклих і перейменованих сіл (`heo_ruchni.yaml`) веде сервер;
сюди він приходить параметром `dovidnyk(ruchni=…)`.
"""
from __future__ import annotations

import functools
import hashlib
import json
import logging
import math
import re
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from nyshporka.catalog.schema import MISTSEVI_NAZVY

log = logging.getLogger("nyshporka.karta")

#: Номер правил прив'язки. Сервер додає його до відбитка книги (`app.heo.vidbytok`):
#: зміна правил тут перераховує весь пул без окремого кроку на сервері.
PRAVYLA = 19

POD = ["вінниц", "хмельниц", "одес"]
VOL = ["волин", "рівнен", "житомир", "тернопіл", "хмельниц"]

#: Архів → області його губернії. Не сучасна область архіву: ДАЖО зберігає
#: усю Волинську губернію (Малий Жолудськ — нині Рівненщина), ДАХмО — Поділля.
ARKHIV: dict[str, list[str]] = {
    "DAHMO": POD, "DAVIO": POD, "DAZHO": VOL, "DAVOO": ["волин", "рівнен"],
    "DARO": ["рівнен", "волин"], "DAPO": ["полтав", "черкас", "сум"],
    "DAOO": ["одес", "миколаїв", "херсон", "кіровоград", "молдова"],
    "IZMAIL": ["одес", "молдова"], "DAZPO": ["запоріз"], "DADNO": ["дніпропетров"],
    "DACHO": ["чернігів"], "DASO": ["сум", "харків"], "DAHO": ["харків", "сум"],
    "DAKO": ["київ", "черкас", "житомир"], "DAK": ["київ"], "DAKRO": ["кіровоград"],
    "DACHKO": ["черкас"], "DACHVO": ["чернівец"], "DAHEO": ["херсон"],
    "ANRM": ["молдова", "одес", "чернівец"], "GAKO": ["сум", "курськ"],
    # Галичина й південь — архіви, яких таблиця не знала (28.10.2026): їхні книги
    # прив'язувались без звуження областю, і однойменні села йшли «двозначно».
    "CDIAL": ["львів", "тернопіл", "івано-франків"], "DAIFO": ["івано-франків"],
    "DATO": ["тернопіл"], "DALO": ["львів"], "DAMO": ["миколаїв"],
}
#: Архів → області, куди його губернія чи нинішні фонди сягають краєм. Лише коли у своїх
#: областях однойменного немає: Старобільськ у харківських справах, Красний Колядин у сумських
#: єдині на весь довідник, а рушій відкидав їх як чужі (27.12.2026).
ARKHIV_KRAI: dict[str, list[str]] = {
    "DAHO": ["луган", "донец", "полтав"], "DASO": ["чернігів", "полтав"],
    "DACHO": ["сум", "київ", "полтав"], "DAPO": ["київ", "чернігів", "харків"],
    "DAKO": ["вінниц", "кіровоград"], "DACHKO": ["київ", "полтав", "кіровоград"],
    "DAKRO": ["дніпропетров", "полтав", "одес", "миколаїв", "черкас"],
    "DADNO": ["запоріз", "донец", "луган"], "DAZPO": ["херсон", "донец", "дніпропетров"],
    "DAHEO": ["миколаїв", "одес", "кіровоград", "запоріз"],
    "DAMO": ["херсон", "одес", "кіровоград"], "DAVOO": ["тернопіл", "житомир"],
    "DARO": ["житомир", "тернопіл", "хмельниц"], "DATO": ["рівнен", "хмельниц"],
    "DACHVO": ["молдова", "хмельниц"], "GABO": ["чернігів", "сум"],
}
#: Намісництва 1781–1796 років — не пізніші губернії: Миргород і Говтва були в Київському,
#: Лохвиця й Ромни — у Чернігівському.
NAMISNYTSTVA: dict[str, list[str]] = {
    "київ": ["полтав", "чернігів", "черкас"], "чернігів": ["полтав", "сум", "київ"],
}
#: Губернія (корінь, як пишуть у назвах справ) → сучасні області. З запасом:
#: це звуження пошуку, а не відповідь.
@functools.lru_cache(maxsize=256)
def oblasti_arkhivu(repo: str) -> tuple[str, ...]:
    """Області архіву за будь-яким його кодом — через довідник архівів ядра.

    🔴 Код ДАВіО в маніфесті буває двома: канонічний `DAVIO` і давній `DAVO`
    (`archives.yaml`, `same_as`), а простір може перевернути канон накладкою —
    простір із накладкою пише `DAVO`, сервер без неї — `DAVIO`. Тож таблиця `ARKHIV` тримає
    один код на архів, а відповідність шукається `same_archive`, не дублем кодів.
    Волинський ДАВоО (`DAVOO`) — окремий архів: «ДАВО» йому навмисно не синонім.
    """
    if repo in ARKHIV:
        return tuple(ARKHIV[repo])
    try:
        from nyshporka.archives import active

        pak = active()
        for kod, obl in ARKHIV.items():
            if pak.same_archive(kod, repo):
                return tuple(obl)
    except Exception:   # довідник архівів не прочитався — лише без звуження областю
        pass
    return ()


HUBERNIIA: dict[str, list[str]] = {
    "поділ": POD, "подол": POD, "волин": VOL, "волын": VOL,
    "київ": ["київ", "черкас", "житомир", "вінниц", "кіровоград"],
    "киев": ["київ", "черкас", "житомир", "вінниц", "кіровоград"],
    "херсон": ["херсон", "миколаїв", "одес", "кіровоград", "дніпропетров"],
    "таврій": ["херсон", "запоріз", "крим"], "таврич": ["херсон", "запоріз", "крим"],
    "катеринослав": ["дніпропетров", "запоріз", "донец", "луган"],
    "екатеринослав": ["дніпропетров", "запоріз", "донец", "луган"],
    "полтав": ["полтав", "черкас", "сум"],
    "чернігів": ["чернігів", "сум", "київ"], "чернигов": ["чернігів", "сум", "київ"],
    "харків": ["харків", "сум", "донец", "луган"], "харьков": ["харків", "сум", "донец", "луган"],
    "бессараб": ["молдова", "одес", "чернівец"],
    # Курщина й північ Чернігівщини — нині Росія: області в паку немає,
    # тож губернія лише впізнається (ручні записи Бочківки, Лопазни).
    "курськ": ["курськ"], "курск": ["курськ"],
}
ADMIN_RE = re.compile(
    r"(губ\b|губ\.|губерн|пов\.|повіт|уезд|уѣзд|волост|район|р-н|обл\.|област|окру[гж]|"
    r"деканат|намісництв|воєводств|імперія|союз|щина$|^поділля$|^волинь$|^україна$|"
    r"^украина$|^молдова$|^бессарабія$|^румунія$|^польща$|^russia|^ukraine|podolia|сільрад|"
    r"міськрад|\bполк\b|канцеляр|протопоп|колоні[їй]\b|сотн[яі]\b)", re.I)
PREFIKS_RE = re.compile(
    r"^(?:с\.|c\.|м\.|смт\.?|сел\.|сл\.|х\.|д\.|м-ко|м-ка|мст\.|село|містечко|місто|деревня|"
    r"деревні|хутір|хутора|слобода|кол\.|колонія|selo|sat(?:ul)?|com\.)\s*", re.I)
#: Дореформений правопис і ru/uk-літери → одна форма для порівняння.
STARE = str.maketrans({"ѣ": "е", "ѳ": "ф", "і": "и", "ї": "и", "ы": "и", "ъ": "", "є": "е",
                       "э": "е", "ь": "", "ґ": "г"})
#: «Большая Бѣлозерка» → «Великая Белозерка»: норма ru у паку — сучасна.
KVAL_ZAMINA = [(r"\bбольш(ая|ой|ое|ие)\b", "велик\\1"), (r"\bбольша\b", "велика")]
KVALIFIKATORY = {
    "велика", "великий", "велике", "великі", "мала", "малий", "мале", "малі", "стара", "старий",
    "старе", "старі", "нова", "новий", "нове", "нові", "верхня", "верхній", "нижня", "нижній",
    "великая", "малая", "малый", "старая", "старый", "новая", "новый", "старые",
    "новые", "верхняя", "нижняя", "veche", "noua", "mare", "mic", "vechi", "noi",
}
#: Друге слово назви міста — прикметник краю: «Подільський», «Волынский».
PRYKMETNYK = ("ський", "цький", "ский", "цкий")
#: Відмінки й старі закінчення: «Полонномъ», «Каплинецъ», «Килій», «Луцкѣ».
KINTSI = [("ого", "е"), ("ом", "е"), ("ом", "ое"), ("ой", "а"), ("ки", "ка"),
          ("ец", "ци"), ("ок", "ки"), ("ий", "ия"), ("ий", "ія"), ("ій", "ія"),
          ("ева", "ив"), ("ова", "ив"), ("ова", "ов"), ("ева", "ев"), ("ина", "ин"),
          ("ци", "ця"), ("и", "а"), ("а", "о"), ("а", ""), ("е", "а"),
          ("у", "а"), ("ах", "и"), ("ов", "и"), ("ев", "и"), ("е", ""), ("и", ""),
          ("у", ""), ("ах", ""), ("ня", "ни"), ("ни", "ня"),
          # орудний: «благочиння з Клокушною, Окницею, Єдинцями»
          ("ями", "і"), ("ами", "и"), ("ею", "я"), ("ою", "а")]
SLOVO = r"[А-ЯІЇЄҐ][а-яіїєґ'’ʼ]+(?:-[А-ЯІЇЄҐа-яіїєґ][а-яіїєґ'’ʼ]+)*"
#: «… с. Сивороги Ушицького повіту», «села Біловоди», «м-ка Джурин (Журилов)».
TYTUL_SELO = re.compile(
    r"(?:\bс\.|\bc\.|\bм\.|м-ка|м-ко|\bсмт|\bсела|\bсело|містечка|\bміста|селища|слободи|хутора|"
    r"\bсел\.|\bд\.|села\b)\s*(" + SLOVO + r"(?: " + SLOVO + r"){0,2})")
#: «по церквах сіл: Половенкове, Пряжів» і «Лебединський повіт, 1906 р. (Будилки, Буймер)».
#: «сіл», «селах», «селеній», «сільради», «сельсовета» — за ними перелік поселень.
TYTUL_PERELIK = re.compile(r"(?:\bсіл\b:?|\bсел\w*:?|\bсільрад\w*:?|\bсельсовет\w*:?|"
                           r"\(\s*(?=[А-ЯІЇЄҐ][^)]*,))\s*([^.;)]+)")
#: Роздільники переліку сіл: кома й сполучник.
SPOLUCH_RE = re.compile(r",|\s(?:й|і|та)\s")
#: «Іванівка й Благовіщенка»: друге село після сполучника.
DRUHE_RE = re.compile(r"(" + SLOVO + r"(?: " + SLOVO + r")?)\s+(?:й|і|та)\s+(?:с\.\s*|села\s+)?("
                      + SLOVO + r"(?: " + SLOVO + r")?)")
#: «(тепер Шевченкове)», «(Владичень)», «(с. Переможне)» — назва в дужках.
DUZHKY_RE = re.compile(r"\((?:тепер|нині|суч\.)?\s*(?:с\.|м\.|смт)?\s*(" + SLOVO + r"(?:[ -]"
                       + SLOVO + r")?)\)")
DUZHKY_KOMA_RE = re.compile(r",\s*(?:с\.|м\.|смт)?\s*(" + SLOVO + r"(?: " + SLOVO + r")?)\)")
#: «Рені й села», «Сквира та інші» — хвіст переліку не частина назви.
I_SELA_RE = re.compile(r"\s+(?:й|і|та|и)\s+(?:села|сіл|селища|околиці|інші|ін\.|"
                       r"[\w-]*\s*колоні\w*).*$")
#: «передмістя Чернівців-Ленківці», «передмістя Нікополь-Довгалівка»: частина міста.
PEREDMISTIA_RE = re.compile(r"^передмістя\s+(" + SLOVO + r")$")
TEPER_RE = re.compile(r"^(?:тепер|нині|суч\.)\s*(?:с\.|м\.|смт)?\s*")
#: Місце прикметником при установі, яка стоїть у самому місці. Церкви тут
#: немає свідомо: «Миколаївська церква» — присвята, а не Миколаїв.
_PRYKM = r"[А-ЯІЇЄҐа-яіїєґ][\w'’ʼ]+(?:ськ|цьк|зьк)(?:ого|ої|ий|а|ій|і|ому)"
USTANOVA_RE = re.compile(
    r"((?:" + _PRYKM + r"\s*(?:,|-|\bй\b|\bі\b|\bта\b)\s*)*" + _PRYKM + r")\s+"
    r"(?:(?:міськ|римо-католицьк|парафіяльн|гродськ|земськ|повітов|магістратськ)\w*\s+)*"
    r"(?:костел|сільрад|примар|громад|виконком|волост|гродськ\w* суд|духовн\w* суд|"
    r"земськ\w* суд|магістрат|ратуш|кагал|синагог|общин)")
#: «-сько» — ліва половина складеного прикметника: «Гайсинсько-Ольгопільського».
PRYKM_OSNOVA_RE = re.compile(r"([\w'’ʼ]+?)(янськ|анськ|ськ|цьк|зьк)(?:ого|ої|ий|а|ій|і|ому|о)$")
#: Слово перед дефісом, за яким регулярка установи підхопила лише хвіст:
#: «Новоград-|Волинського», «Буда-|Орловецька», «Чернецько-|слободського».
SKLADENA_RE = re.compile(r"([\w'’ʼ]+)-$")
#: Установа міста чи містечка: її місце може зватися «Полонне», «Голованівськ»,
#: «Дубно» — форми, яких серед сільрад і волостей не буває.
USTANOVA_MISTA_RE = re.compile(r"костел|суд|магістрат|ратуш|кагал|синагог|примар")
#: Суд, магістрат, ратуша — лише в місті, і місто не «-ка»: «Володимирський
#: гродський суд» — Володимир, а не село Володимирка Вінниччини.
LYSHE_MISTO_RE = re.compile(r"суд|магістрат|ратуш")
#: FamilySearch: «Церковні записи · Pylyava, Litin (каталог FamilySearch)».
TYTUL_FS = re.compile(r"·\s*([A-Za-z'’ -]+?),\s*([A-Za-z'’ -]+?)\s*(?:,|\(|$)")
TYTUL_POVIT = re.compile(r"([А-ЯІЇЄҐ][а-яіїєґ'’ʼ-]+?)"
                         r"(?:ського|ський|цького|цький|зького|зький|ского|скаго|ский|цкого|зкого)\s+"
                         r"(?:пов|уезд|уѣзд|р-н|район|округ)", re.I)
#: «Переяславський полк», «Ніжинського козацького полку», «Полтавського п.»: до 1782 року полк — той самий край
#: довкола міста, що пізніше повіт.
TYTUL_POLK = re.compile(r"([А-ЯІЇЄҐ][а-яіїєґ'’ʼ-]+?)(?:ського|ський|цького|цький)\s+"
                        r"(?:козацьк\w+\s+|слобідськ\w+\s+)?(?:полк|п\.)")
#: Полки-краї: решта («Азовський», «Ізмайлівський») — військові частини.
POLKY = ("Переяслав", "Миргород", "Полтав", "Лубен", "Прилу", "Ніжин", "Чернігів", "Стародуб",
         "Гадя", "Київ", "Сум", "Харків", "Охтир", "Ізюм", "Уман", "Канів", "Черкас",
         "Чигирин", "Брацлав", "Корсун")
#: «Ямпільського пов. Подільської губ.» → корінь повіту й губернія.
POVIT_HUB_RE = re.compile(
    r"([А-ЯІЇЄҐ][а-яіїєґ'’ʼ-]+?)(?:ського|цького|зького|ского|цкого|зкого)\s+пов.*?"
    r"([А-ЯІЇЄҐ][а-яіїєґ'’ʼ-]+?)(?:ської|ськой|ской)\s+губ")
#: Повіт у картці газетира; губернія й воєводство там стоять у жіночому чи середньому роді.
POVIT_KARTKY = re.compile(r"([А-ЯІЇЄҐ][\w'’ʼ-]+?)(?:ського|цького|зького)\b(?!\s+(?:воєв|наміс))")
PRYKM = re.compile(r"(ського|цького|зького|ского|скаго|цкого|зкого|ської|ской|ський|зький|ский"
                   r"|ська|цька|зька|ская)$")

#: Як далеко від повітового міста ще «в повіті». Повіти XIX ст. — до 100 км.
POVIT_KM = 100
#: Степові повіти Бессарабії, Таврії, Херсонщини й Катеринославщини ширші:
#: Аккерманський сягав Болграда (Кубей, Пандаклія — за 130 км від Білгорода),
#: Дніпровський — від Олешок до Кам'янки (Менчикури — за 170 км), Мелітопольський —
#: моря (05.11.2026: ~280 книг відкидались «поза повітом» за 100–200 км). Межа —
#: за областю центру повіту, і лише запасна: коли ближче за `POVIT_KM` нічого.
POVIT_KM_STEP = 200
#: Козацький полк, ширший за повіт: Глухів Ніжинського — за 157 км від Ніжина, Кременчук і
#: Крилів Миргородського — за 102 від Миргорода.
POLK_KM = {"Ніжин": 165, "Миргород": 110}
STEP = ("одес", "миколаїв", "херсон", "запоріз", "дніпропетров", "донец", "луган", "крим",
        "молдова", "кіровоград")
#: Той самий повіт у різних книгах: російською, старим правописом, іншою голосною.
_FORMY_POVITU = tuple((re.compile(a), b) for a, b in (
    ("констант", "костянт"), ("^александр", "олександр"), ("^екатерин", "катерин"),
    ("^елизавет", "елисавет"), ("^владимир", "володимир"), ("^николаев", "миколаив"),
    ("^славян", "словян"), ("^ахтир", "охтир"), ("^ровен$", "ривнен"),
    ("^радомишл$", "радомисл"), ("пил$", "пол"), ("-подил$", "-подол"),
    ("(?:ов|ев)$", "ив")))


#: Той самий повіт під іншим словом, якого правилом не зведеш.
_TOI_SAMYI_POVIT = {
    "борзнян": "борзен", "гадяч": "гадя", "говтвян": "голтвян", "острож": "остро",
    "остроз": "остро", "овруч": "овру", "золотонош": "золотони", "изяслав": "заслав",
    "камене": "камяне", "камянец-подол": "камяне", "каменец-подол": "камяне",
    "копичин": "копичине", "володимир-волин": "володимир",
    "могилив-подол": "могилив", "могилев-подол": "могилив", "новгородсивер": "новгород-сивер", "оргеив": "оргиив",
    "орхей": "оргиив", "соро": "сорок", "станиславив": "станислав", "акерман": "аккерман",
    "бродив": "брод", "черкас": "черка", "ново-уши": "уши", "новоуши": "уши"}


def osnova_povitu(slovo: str) -> str:
    """Прикметник повіту без закінчення → одна форма для порівняння.

    Повна, а не перші шість літер: за шістьма Кременецький і Кременчуцький, Олександрівський
    та Олександрійський, Новгород-Сіверський і Новгород-Волинський були одним повітом, і
    картка газетира чужого повіту ставила книгу за сотні кілометрів (27.12.2026: 797 книг)."""
    slovo = _norm(slovo).translate(STARE)
    for forma, na in _FORMY_POVITU:
        slovo = forma.sub(na, slovo)
    return _TOI_SAMYI_POVIT.get(slovo, slovo)


#: Повіти, центр яких зветься не як повіт: повна основа з назви книги (як у
#: `_kontekst`) → назва центру в паку. Ключ «основа район» — лише для району: Чернігівський
#: повіт — Чернігів, а Чернігівський район Запоріжжя — Чернігівка. Без цього «Дніпровський повіт» брав
#: за центр Дніпрорудне (центр — Олешки), «Олександрівський» — Олександрівку
#: (центр — Олександрівськ, нині Запоріжжя).
POVIT_TSENTR = {
    "днипров": "Олешки",
    "олександрив": "Запоріжжя",
    "заслав": "Ізяслав",
    "проскурив": "Хмельницький",
    "елисаветград": "Кропивницький",
    "новомосков": "Самар",
    "ровен": "Рівне",
    "ривнен": "Рівне",
}
#: Сусіди однієї книги: однойменних розводить відстань до вже поставлених.
SUSID_KM = 40
#: Коли сіл у книзі вже досить (`MIN_SUSIDIV`), з однойменних береться ближче до них —
#: друге має бути далі хоч на стільки (24.12.2026: на 10–15 км — правильне в 91 %).
MIN_SUSIDIV = 3
VIDRYV_KM = 10
#: Назва «на одну літеру» — лише поруч із рештою книги чи опису.
LITERA_KM = 20
#: Види поселень, де стоїть повітова установа, костел, примарія.
MISTA = frozenset({"місто", "смт", "селище міського типу"})
#: Те, чим пак зве колишні смт, а часом і міста (Шостка, Калуш).
SELYSHCHA = frozenset({"селище", "населений пункт"})
#: Однойменні ближче за це — один населений пункт, записаний двічі.
DUBL_KM = 5

#: Способи з низькою певністю (на вибірці ~90 %).
NYZKA = frozenset({"nechitko", "kvalifikator", "prykmetnyk", "latynka_slabko"})


#: Контури сучасних областей: Україна — OCHA COD-AB (джерело районів карти) з
#: допуском ~200 м, Молдова — Natural Earth. Файл збирає сервер Супряги (збирач
#: контурів `build-heo-kontury.py --codab … --kliient` у його репо), у пакет він
#: приходить готовим. Київ і Севастополь — першими: кільця без
#: дірок, і Київська область інакше накрила б місто.
KONTURY = Path(__file__).resolve().parent / "oblasti.json"


@functools.cache
def _kontury() -> list[tuple[str, tuple[float, float, float, float], list[list[list[float]]]]]:
    """Сучасні області з `oblasti.json`: (назва, рамка, кільця)."""
    dani = json.loads(KONTURY.read_text(encoding="utf-8"))
    out = []
    for o in dani["oblasti"]:
        xs = [x for k in o["kiltsia"] for x, _ in k]
        ys = [y for k in o["kiltsia"] for _, y in k]
        out.append((o["nazva"], (min(xs), min(ys), max(xs), max(ys)), o["kiltsia"]))
    return out


def v_kiltsi(lng: float, lat: float, kiltse: list[list[float]]) -> bool:
    vseredyni = False
    j = len(kiltse) - 1
    for i in range(len(kiltse)):
        xi, yi = kiltse[i]
        xj, yj = kiltse[j]
        if (yi > lat) != (yj > lat) and lng < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            vseredyni = not vseredyni
        j = i
    return vseredyni


def oblast_tochky(lat: float, lng: float, zapasna: str) -> str:
    """Сучасна область за геометрією, а не за P131 Wikidata.

    P131 несе й колишні області: Ярмолинці (Хмельниччина) мали серед них
    Вінницьку, і фільтр «Вінницька область» малював їх за межею області.
    Контури ті самі, що на карті, тож фільтр і малюнок збігаються. Точка поза
    всіма контурами (узбережжя, спрощене до ~1 км) — перша область з паку.
    """
    for nazva, (x0, y0, x1, y1), kiltsia in _kontury():
        if x0 <= lng <= x1 and y0 <= lat <= y1 and any(v_kiltsi(lng, lat, k) for k in kiltsia):
            return nazva
    return zapasna.split("|")[0].strip()


def _km(a: dict[str, Any], b: dict[str, Any]) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (a["lat"], a["lng"], b["lat"], b["lng"]))
    h = (math.sin((la2 - la1) / 2) ** 2
         + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2)
    return 6371 * 2 * math.asin(math.sqrt(h))


def _norm(s: str) -> str:
    from nyshporka.geog.gazetteer import norm_name

    return norm_name(s)


def _lat(s: str) -> str:
    """Латинка й кирилиця → одна форма: «Pylyava» і «Пилява» → «pilava».

    `normalize_for_matching` клієнта їх не зводить (`piliava` проти `pilava`,
    `kh` проти `h`), а назви FamilySearch пишуть саме так.
    """
    from nyshporka.utils.translit import normalize_for_matching

    t = normalize_for_matching(s)
    for a, b in (("kh", "h"), ("'", ""), ("’", ""), ("ʼ", ""), ("ia", "a"), ("iu", "u"),
                 ("io", "o"), ("ie", "e"), ("yo", "o"), ("ya", "a"), ("yu", "u"), ("y", "i"),
                 ("-", ""), (" ", ""), ("w", "v"), ("ă", "e"), ("î", "i"), ("â", "i")):
        t = t.replace(a, b)
    return t


def _kliuch_vyboru(nazva: str) -> str:
    # Для введення «Lodz» літера ó має бути o. Фонетичний пошук _lat дає u.
    import unicodedata

    s = _chystyty(nazva).replace("ł", "l")
    return "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c))


def nazva_poselennia(d: dict[str, Any]) -> str:
    """Підпис на мапі. Місцеву назву зберігаємо у власному полі."""
    pole = MISTSEVI_NAZVY.get(d.get("country", ""))
    mistseva = str(d.get(pole) or "").strip() if pole else ""
    return mistseva or str(d.get("name_uk") or "")


@dataclass
class Dovidnyk:
    """Поселення паку з індексами під усі способи пошуку."""

    idx: dict[str, dict[str, dict[str, Any]]] = field(default_factory=lambda: defaultdict(dict))
    trl: dict[str, dict[str, dict[str, Any]]] = field(default_factory=lambda: defaultdict(dict))
    kval: dict[str, dict[str, dict[str, Any]]] = field(default_factory=lambda: defaultdict(dict))
    vsi: list[dict[str, Any]] = field(default_factory=list)
    mista: list[dict[str, Any]] = field(default_factory=list)
    haz: dict[str, list[dict[str, Any]]] = field(default_factory=lambda: defaultdict(list))
    # Нові країни доступні для явного вибору. Вони не потрапляють у автоматичний
    # пошук за назвою, повітом чи відстанню, доки не перевірено його якість.
    za_vyborom: dict[str, dict[str, Any]] = field(default_factory=dict)
    alternate: dict[str, str] = field(default_factory=dict)
    vybir_nazvy: dict[str, dict[str, dict[str, Any]]] = field(
        default_factory=lambda: defaultdict(dict))
    #: Корінь повіту → губернії, де такий повіт був (з карток газетира).
    povit_hub: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    #: Латинка (`z_latynky`): пул поселень на повіт чи область і вибір на пару
    #: «село + пул». Книг обходу FS — тисячі, а пар «село, повіт» — сотні: без
    #: пам'яті кожна книга заново перебирала 33 тис. поселень.
    lat_pul: dict[tuple[str, tuple[str, ...]], list[dict[str, Any]]] = field(default_factory=dict)
    lat_vybir: dict[tuple[str, str, tuple[str, ...]], Any] = field(default_factory=dict)
    #: Ручні записи з повітом: назва → [(корінь повіту, поселення)] (`_z_ruchnoho`).
    ruchni_povit: dict[str, list[tuple[str, dict[str, Any]]]] = field(
        default_factory=lambda: defaultdict(list))
    #: Старий ключ іншого паку → місце, яке його заступило (`place_replaces`).
    #: Сервер бере звідси, які точки старого ключа вже не рахувати.
    pereneseni: dict[str, str] = field(default_factory=dict)
    #: Перебори всіх поселень, уже пораховані для того самого повіту чи району (`pamiat`).
    _pamiat: dict[Any, Any] = field(default_factory=dict)

    def pamiat(self, kliuch: tuple[Any, ...], porakhuvaty: Callable[[], Any]) -> Any:
        """Вислід перебору — раз на повіт, а не раз на книгу.

        Повітів сотні, а книг десятки тисяч, і кожна заново мірила відстань до 34 тисяч
        поселень: замір 27.12.2026 — чотири п'ятих часу перерахунку. Склад довідника в
        ключі: сервер додає до нього міста й села вже після побудови.
        """
        kliuch = (len(self.vsi), len(self.mista), len(POVIT_TSENTR), *kliuch)
        if kliuch not in self._pamiat:
            self._pamiat[kliuch] = porakhuvaty()
        return self._pamiat[kliuch]

    def dodaty(self, d: dict[str, Any]) -> None:
        d["obl"] = ((d["top"] or "") + " " + ("молдова" if d["country"] == "MD" else "")).lower()
        d["adm"] = (d["admin"] or "").lower().translate(STARE)
        kliuchi = {d["norm_uk"], d["norm_ru"], *(d["norm_alias"] or "").split(" | ")} - {None, ""}
        d["kl"] = {k.translate(STARE) for k in kliuchi}
        if d["country"] in MISTSEVI_NAZVY and not d["qid"].startswith("r:"):
            # Один підпис і набір ключів для картки та індексу Супряги.
            d["nazva"] = nazva_poselennia(d)
            d["manual_only"] = True
            self.za_vyborom[d["qid"]] = d
            for nazva in (*kliuchi, d["nazva"], d.get("name_en")):
                if nazva and (k := _kliuch_vyboru(nazva)):
                    d["kl"].update((_norm(nazva), k))
                    self.vybir_nazvy[k][d["qid"]] = d
            return
        korotki: set[str] = set()
        mistse_osnovy: set[int] = set()
        for k in kliuchi:
            self.idx[k][d["qid"]] = d
            self.idx[k.translate(STARE)][d["qid"]] = d
            self.trl[_lat(k)][d["qid"]] = d
            slova = k.replace("-", " ").split()
            if len(slova) == 2 and (slova[0] in KVALIFIKATORY) != (slova[1] in KVALIFIKATORY):
                osnova = slova[1] if slova[0] in KVALIFIKATORY else slova[0]
                self.kval[osnova.translate(STARE)][d["qid"]] = d
                korotki.add(osnova)
                mistse_osnovy.add(slova.index(osnova))
            elif len(slova) == 2 and d["kind"] in MISTA and slova[1].endswith(PRYKMETNYK):
                korotki.add(slova[0])
                mistse_osnovy.add(0)
        # 🔴 Латинські форми — ЦІЛИМИ назвами, не словами колонки `translit`.
        # Колонка зшиває форми пробілом, і назва з двох слів у ній не
        # відрізняється від двох назв: «Мушина Гребля» Полтавщини знаходилась
        # за самим «Muszyna», а закордонний архів областю вибір не звужує, тож
        # польське містечко ставало «однозначно, висока» (відгук 12.11.2026).
        # Форми ключів уже лягли вище; тут — польська й англійська назви.
        # Коротка форма лишається лише там, де її справді пишуть: основа назви
        # з уточненням («Motowidłówka» — Велика Мотовилівка) і місто з
        # прикметником краю («Kamieniec» — Кам'янець-Подільський).
        d["latynkoiu"] = {_lat(k) for k in kliuchi}
        for k in korotki:
            self.trl[_lat(k)][d["qid"]] = d
        for syra in (d.get("name_pl"), d.get("name_en")):
            nazva = _norm(_bez_utochnennia(str(syra or "")).split(",")[0])
            forma = _lat(nazva)
            if forma:
                d["latynkoiu"].add(forma)
                self.trl[forma][d["qid"]] = d
                # та сама основа в польській формі: «Mohylów» з «Mohylów Podolski»
                slova = nazva.replace("-", " ").split()
                if len(slova) == 2 and len(mistse_osnovy) == 1:
                    self.trl[_lat(slova[next(iter(mistse_osnovy))])][d["qid"]] = d
        self.vsi.append(d)
        if d["kind"] in MISTA:
            self.mista.append(d)

    def dodaty_nazvy(self, d: dict[str, Any], nazvy: list[str], povit: str) -> None:
        """Старі назви поселення паку (ручний довідник, запис з `qid`)."""
        for nazva in nazvy:
            k = _norm(str(nazva))
            if not k:
                continue
            d["kl"].add(k.translate(STARE))
            self.idx[k][d["qid"]] = d
            self.idx[k.translate(STARE)][d["qid"]] = d
            self.trl[_lat(k)][d["qid"]] = d
        # Повіт — у адмінодиницю: за ним `_vybraty` розводить однойменні.
        if povit:
            d["adm"] += " | " + f"{povit} повіт".lower().translate(STARE)

    def dodaty_hazetyr(self, d: dict[str, Any]) -> None:
        m_o = re.search(r"([\w'’-]+)\s+обл", d["modern_place"])
        m_r = re.search(r"([\w'’-]+)\s+р-н", d["modern_place"])
        d["o"] = _norm(m_o.group(1))[:6] if m_o else ""
        # корінь коротший за прикметник: «Барського» → «барск» ловить і «Барський»
        d["r"] = _norm(m_r.group(1)).translate(STARE)[:5] if m_r else ""
        for k in {d["norm_uk"], d["norm_ru"]}:
            if k:
                self.haz[k.translate(STARE)].append(d)
        # «Махнівського, з 1846 р. Бердичівського пов. Київської губ.» — обидва повіти
        d["povity"] = {osnova_povitu(x) for x in POVIT_KARTKY.findall(d.get("uezd_gub") or "")}
        m = POVIT_HUB_RE.search(d.get("uezd_gub") or "")
        if m:
            hub = _norm(m.group(2))
            for kluch in HUBERNIIA:
                if hub.startswith(kluch):
                    self.povit_hub[osnova_povitu(m.group(1))].add(kluch)


_STANY = {"зникле", "злите", "перейменоване", "існує"}
_TOCHNIST = {"точно", "приблизно"}


def pereviryty_ruchni(sela: list[dict[str, Any]]) -> list[str]:
    """Вади ручного довідника — порожньо, якщо все гаразд.

    Тест (`tests/test_heo.py`) ганяє це по справжньому файлу: помилка в
    записі має валити CI, а не тихо випадати з карти.
    """
    vady: list[str] = []
    bachyly: set[str] = set()
    for i, s in enumerate(sela, 1):
        imia = f"запис {i} ({s.get('id') or s.get('nazva') or '?'})"
        id_ = str(s.get("id") or "")
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,37}", id_):
            vady.append(f"{imia}: id — латинка a-z, цифри, дефіс, 3–38 знаків")
        elif id_ in bachyly:
            vady.append(f"{imia}: id повторюється")
        bachyly.add(id_)
        if not str(s.get("nazva") or "").strip():
            vady.append(f"{imia}: немає назви")
        if s.get("qid"):
            # Стара назва села, яке є в паку під сучасною: точка — з паку.
            if not re.fullmatch(r"Q\d+", str(s["qid"])):
                vady.append(f"{imia}: qid — Q-ідентифікатор Wikidata")
            if "lat" in s or "lng" in s:
                vady.append(f"{imia}: з qid координати беруться з паку — lat/lng зайві")
        else:
            try:
                lat, lng = float(s["lat"]), float(s["lng"])
                # Україна й Молдова з сусідніми губерніями: північ Чернігівської (нині
                # Брянщина), Царство Польське (Кельці, архів APK); поза цим —
                # переплутані lat/lng
                if not (44.0 <= lat <= 55.0 and 14.0 <= lng <= 40.5):
                    vady.append(f"{imia}: координати поза Україною, Молдовою й сусідніми "
                                "губерніями — lat/lng переплутані?")
            except (KeyError, TypeError, ValueError):
                vady.append(f"{imia}: немає координат lat/lng числами")
            if s.get("tochnist") not in _TOCHNIST:
                vady.append(f"{imia}: tochnist — {' | '.join(sorted(_TOCHNIST))}")
        if s.get("qid") and s.get("tochnist") and s["tochnist"] not in _TOCHNIST:
            vady.append(f"{imia}: tochnist — {' | '.join(sorted(_TOCHNIST))}")
        if s.get("stan") not in _STANY:
            vady.append(f"{imia}: stan — {' | '.join(sorted(_STANY))}")
        if not str(s.get("dzherelo") or "").strip():
            vady.append(f"{imia}: без джерела точка на карту не йде")
        if s.get("zlyte_z") and not re.fullmatch(r"Q\d+", str(s["zlyte_z"])):
            vady.append(f"{imia}: zlyte_z — Q-ідентифікатор Wikidata")
        if not isinstance(s.get("inshi_nazvy") or [], list):
            vady.append(f"{imia}: inshi_nazvy — перелік у квадратних дужках")
        if "country" in s and not re.fullmatch("[A-Z]{2}", str(s["country"])):
            vady.append(f"{imia}: country — дволітерний код країни, як UA чи PL")
        if s.get("krai") is not None and not str(s["krai"]).strip():
            vady.append(f"{imia}: krai — назва країни («Польща») або без поля")
    return vady


def _ruchnyi_zapys(s: dict[str, Any]) -> dict[str, Any]:
    """Запис довідника → рядок того самого виду, що й поселення паку."""
    lat, lng = float(s["lat"]), float(s["lng"])
    # Поза контурами областей — країна запису («Польща»): без неї точка в переліку
    # сіл під картою стояла без краю, а край людини (`app.krai`) — порожній.
    krai = str(s.get("krai") or "").strip()
    oblast = oblast_tochky(lat, lng, krai)
    # Для старих ручних записів без коду зберігаємо відомі відповідності.
    # Невідомий закордонний край не стає Україною.
    country = s.get("country") or {"Молдова": "MD", "Польща": "PL"}.get(
        oblast, "" if krai and oblast == krai else "UA")
    inshi = [str(x) for x in (s.get("inshi_nazvy") or []) if str(x).strip()]
    # Повіт — у адмінодиниці: за ним `_vybraty` розводить однойменні.
    admin = " | ".join(x for x in (f"{s['povit']} повіт" if s.get("povit") else "",
                                   f"{s['huberniia']} губернія" if s.get("huberniia") else "")
                       if x)
    return {"qid": f"r:{s['id']}", "name_uk": str(s["nazva"]), "kind": str(s["stan"]),
            "top": oblast, "admin": admin, "country": country,
            "lat": lat, "lng": lng, "norm_uk": _norm(str(s["nazva"])), "norm_ru": "",
            "norm_alias": " | ".join(_norm(x) for x in inshi)}


#: Зібрані довідники: (тека каталогу, відбиток ручних записів) → довідник.
_DOVIDNYKY: dict[tuple[str, str], Dovidnyk] = {}


def dovidnyk(ruchni: list[dict[str, Any]] | None = None, *,
             pamiat: bool = True) -> Dovidnyk | None:
    """Довідник із паків каталогу; None — паку поселень немає.

    `ruchni` — записи ручного довідника сервера (`app.heo.ruchni()`); клієнт
    живе без них. Збирання — секунди (33 тис. поселень), тож довідник один на
    процес для тієї самої теки каталогу й тих самих записів; `pamiat=False` —
    зібрати наново (сервер тримає свою пам'ять, тести міняють каталог).
    """
    sela_vkhid = [dict(x) for x in (ruchni or [])]
    from nyshporka.catalog import store

    root = store.catalog_dir()
    kliuch = (str(root),
              hashlib.sha256(json.dumps([sela_vkhid, store._stamps(root)], ensure_ascii=False, sort_keys=True,
                                        default=str).encode()).hexdigest()[:16])
    if pamiat and kliuch in _DOVIDNYKY:
        return _DOVIDNYKY[kliuch]
    from nyshporka.catalog.store import CatalogMissing, close_all, open_packs

    dov = Dovidnyk()
    try:
        paky = open_packs("places", with_own=False)
    except CatalogMissing:
        return None
    try:
        seen: set[str] = set()
        # Заміни старих ключів (`place_replaces`) — з паку, що несе нове місце:
        # QID, який пак Wikidata записав за Україною, хоч місце в Польщі
        # (Олешичі, Чесанів). Старий рядок не стає окремим місцем, а його ключ і
        # назви ведуть до нового. Читаються наперед: пак України йде раніше.
        zaminy: dict[str, str] = {}
        for _pid, con in paky:
            if con.execute("SELECT 1 FROM sqlite_master WHERE name='place_replaces'").fetchone():
                for old, key in con.execute("SELECT old, qid FROM place_replaces"):
                    if zaminy.setdefault(old, key) != key:
                        raise ValueError(f"Конфлікт ключа поселення {old}")
        old_rows: dict[str, dict[str, Any]] = {}
        for _pid, con in paky:
            pole = "name_local" if any(c[1] == "name_local" for c in con.execute(
                "PRAGMA table_info(modern)")) else "NULL AS name_local"
            for r in con.execute("SELECT qid, name_uk, kind, top, admin, country, lat, lng, "
                                 "norm_uk, norm_ru, norm_alias, name_pl, name_en, " + pole
                                 + " FROM modern "
                                 "WHERE lat IS NOT NULL"):
                row = dict(r)
                key = row["qid"]
                if key in zaminy:
                    old_rows[key] = row
                    continue
                if (key in dov.za_vyborom or key in dov.alternate
                        or (row["country"] in MISTSEVI_NAZVY and key in seen)):
                    raise ValueError(f"Повтор ключа поселення {key}")
                seen.add(key)
                dov.dodaty(row)
            if con.execute("SELECT 1 FROM sqlite_master WHERE name='place_alias'").fetchone():
                for alias, key in con.execute("SELECT alias, qid FROM place_alias"):
                    if alias in seen or alias in dov.alternate or key not in dov.za_vyborom:
                        raise ValueError(f"Конфлікт ключа поселення {alias}")
                    dov.alternate[alias] = key
                    dov.za_vyborom[key]["alias"] = alias
        for old, key in zaminy.items():
            previous = old_rows.get(old)
            target = dov.za_vyborom.get(key)
            if target is None:
                if previous:
                    dov.dodaty(previous)
                continue
            if (target.get("alias") not in (None, old) or old in seen
                    or dov.alternate.get(old, key) != key):
                raise ValueError(f"Конфлікт ключа поселення {old}")
            dov.alternate[old] = key
            dov.pereneseni[old] = key
            target["alias"] = old
            if previous is None:
                continue
            for name in (previous["norm_uk"], previous["norm_ru"],
                         *(previous["norm_alias"] or "").split(" | ")):
                if name and (k := _kliuch_vyboru(name)):
                    target["kl"].update((name, k))
                    dov.vybir_nazvy[k][key] = target
    finally:
        close_all(paky)
    # газетир — підмога для перейменованих; без нього розбір просто слабший
    try:
        haz = open_packs("geog", with_own=False)
    except CatalogMissing:
        haz = []
    try:
        for _pid, con in haz:
            try:
                for r in con.execute("SELECT norm_uk, norm_ru, uezd_gub, modern_place FROM places "
                                     "WHERE modern_place <> ''"):
                    dov.dodaty_hazetyr(dict(r))
            except sqlite3.Error:
                log.warning("газетир %s не читається", _pid)
    finally:
        close_all(haz)
    # Ручні записи — після паку: запис із вадою йде в журнал і пропускається,
    # а не гасить усю карту (тест сервера ловить вади раніше).
    sela = sela_vkhid
    za_qid = {d["qid"]: d for d in dov.vsi}
    for s in sela:
        if pereviryty_ruchni([s]):
            log.warning("ручний запис пропущено: %s", "; ".join(pereviryty_ruchni([s])))
            continue
        if not s.get("qid"):
            d = _ruchnyi_zapys(s)
            dov.dodaty(d)
        elif s["qid"] in za_qid:
            d = za_qid[s["qid"]]
            dov.dodaty_nazvy(d, [str(s["nazva"]), *(s.get("inshi_nazvy") or [])],
                             str(s.get("povit") or ""))
        else:
            log.warning("ручний запис %s: %s немає в паку", s["id"], s["qid"])
            continue
        if s.get("povit"):
            korin = _povit_korin(str(s["povit"]))
            for nazva in [str(s["nazva"]), *(str(x) for x in s.get("inshi_nazvy") or [])]:
                if n := _chystyty(nazva).translate(STARE):
                    dov.ruchni_povit[n].append((korin, d))
        # Губернія запису — теж «область» для фільтра: Лопазна нині в Брянській
        # області, якої пак не знає, а Молокіш — у Молдові, хоч книга подільська.
        hub = _norm(str(s.get("huberniia") or "")).translate(STARE)
        d["obl"] += "".join(" " + " ".join([k, *v]) for k, v in HUBERNIIA.items()
                            if hub.startswith(k.translate(STARE)))
    if pamiat:
        _DOVIDNYKY.clear()
        _DOVIDNYKY[kliuch] = dov
    return dov


# ── розбір однієї книги ─────────────────────────────────────────────────────

@dataclass
class Tochka:
    qid: str
    nazva: str
    oblast: str
    lat: float
    lng: float
    rol: str          # tytul | tekst
    sposib: str       # odnoznachno | oblast | povit | vidstan | seriia | varianty | hazetyr |
    #                   ruchnyi | nechitko | kvalifikator | prykmetnyk | latynka |
    #                   latynka_slabko | lyudyna
    dzherelo: str     # як місце стоїть у книзі
    country: str = ""
    manual_only: bool = False

    @property
    def pevnist(self) -> str:
        return "nyzka" if self.sposib in NYZKA else "vysoka"


def _chystyty(nazva: str) -> str:
    n = _norm(PREFIKS_RE.sub("", nazva.strip()))
    for a, b in KVAL_ZAMINA:
        n = re.sub(a, b, n)
    return n


def _kandydaty(dov: Dovidnyk, nazva: str) -> dict[str, dict[str, Any]]:
    n = _chystyty(nazva)
    if not n:
        return {}
    if re.fullmatch(r"[a-zăâîșțşţąćęłńóśźżüéöő' -]+", n):
        return dov.trl.get(_lat(n), {})
    slova = n.replace("-", " ").split()
    dod = ([" ".join(reversed(slova)), "-".join(slova), "-".join(reversed(slova))]
           if len(slova) == 2 else [])
    for k in (n, n.translate(STARE), *dod):
        if k in dov.idx:
            return dov.idx[k]
    for k in (n, n.translate(STARE)):
        for suf, zam in KINTSI:
            if k.endswith(suf) and len(k) - len(suf) >= 3 and k[: -len(suf)] + zam in dov.idx:
                return dov.idx[k[: -len(suf)] + zam]
    return {}


def _varianty(s: str) -> list[str]:
    """«Мінжир (Mingir), Бессарабія» → [«Мінжир», «Mingir»]; «суч. Bulboaca» теж."""
    # Пробіл зрізати ДО перевірки: « Бессарабія» з «Аккерманський повіт, Бессарабія»
    # не ловилась `^бессарабія$` і йшла назвою села (13 книг ДАОО, 25.10.2026).
    # Частина з самих прикметників («Бендерський») — повіт, а не село;
    # «Варшава / Краків / Львів» — де засідала канцелярія, а не одне місце.
    nazva = [c for c in (I_SELA_RE.sub("", x.strip()) for x in s.split(","))
             if c and not ADMIN_RE.search(c) and _obrizaty(c) and " / " not in c]
    if not nazva:
        return []
    v = nazva[0]
    # «Рені й села (за користувачем…)» — 95 книг ДАОО 914 не лягали, бо назвою
    # села бралось «Рені й села», а другою — «за користувачем» (25.10.2026).
    out = [I_SELA_RE.sub("", re.sub(r"\(.*?\)|\(.*$", "", v)).strip()]
    dodatkovi = [TEPER_RE.sub("", x).strip() for x in re.findall(r"\(([^);]*)", v)]
    # «Дракула (Ізмаїльщина)»: край у дужках — не друга назва села.
    out += [x for x in dodatkovi if PREFIKS_RE.sub("", x)[:1].isupper() and not ADMIN_RE.search(x)]
    out += [x.strip() for x in re.findall(r"суч\.\s*([^);,]+)", v)]
    return [x for x in dict.fromkeys(y for x in out for y in _peredmistia(x)) if x]


def _peredmistia(x: str) -> list[str]:
    """«передмістя Чернівців-Ленківці» → [частина, місто]: пак знає місто, а
    передмістя — не завжди. Решта назв — як є."""
    m = PEREDMISTIA_RE.match(x)
    if not m or "-" not in m.group(1):
        return [x]
    misto, chastyna = m.group(1).split("-", 1)
    # «Чернівців» — родовий: місто в називному (Чернівці).
    return [m.group(1), chastyna, re.sub(r"ів$", "і", misto)]


def _obrizaty(s: str) -> str:
    """«Пирятина Пирятинського» → «Пирятина»: повіт не частина назви села."""
    slova = s.strip().split()
    # «м. Літин Державний архів Хмельницької області» — назва архіву за селом.
    if "Державний" in slova:
        slova = slova[: slova.index("Державний")]
    # «Кам'янець-Подільський, Подільська губ.» — саме місто, а не прикметник за ним.
    while slova and PRYKM.search(slova[-1]) and not (len(slova) == 1 and "-" in slova[0]):
        slova.pop()
    return " ".join(slova)


def _selo(x: str) -> bool:
    """Схоже на назву поселення, а не на повіт чи присвяту храму."""
    return (bool(re.fullmatch(SLOVO + r"(?: " + SLOVO + r")?", x)) and not ADMIN_RE.search(x)
            and not PRYKM.search(x))


def z_nazvy(title: str) -> list[str]:
    """Села, названі в назві книги."""
    out = [_obrizaty(m) for m in TYTUL_SELO.findall(title)]
    for perelik in TYTUL_PERELIK.findall(title):
        for x in SPOLUCH_RE.split(perelik):
            x = _obrizaty(x.strip())
            if re.fullmatch(SLOVO + r"(?: " + SLOVO + r")?", x) and not ADMIN_RE.search(x):
                out.append(x)
    # «с. Іванівка й Благовіщенка», «по селах Лапинка і Довгалівка»: друге
    # село після сполучника (25.10.2026 — такі книги лягали лише першим).
    for m in DRUHE_RE.finditer(title):
        if _obrizaty(m.group(1)) in out and _selo(_obrizaty(m.group(2))):
            out.append(_obrizaty(m.group(2)))
    # «Карамахмет (тепер Шевченкове)», «Імпуцита (Владичень)»: сучасна чи друга
    # назва в дужках — пак знає саме її.
    for m in DUZHKY_RE.finditer(title):
        if _selo(m.group(1)):
            out.append(m.group(1))
    # «(нотаріус Калужський, Новоархангельськ)» — місце останнім у дужках.
    for m in DUZHKY_KOMA_RE.finditer(title):
        if _selo(m.group(1)):
            out.append(m.group(1))
    fs = TYTUL_FS.search(title)
    if fs:
        out.append(fs.group(1))
    return [x for x in dict.fromkeys(out) if x]


def z_prykmetnyka(title: str) -> list[tuple[str, list[str]]]:
    """Місця, названі прикметником при установі: «Деражнянського костелу»,
    «Саксаганська й Новочигринівська сільради», «Ізмаїльської міської примарії».

    Повертає (прикметник, можливі назви): прикметник однозначно назву не
    відновлює (Деражня, Славута, Острожець, Іллінці), тож пробуються кілька.

    Прикметник у складеній назві («Новоград-Волинського костелу») — частина
    назви, а не окреме місце: 05.11.2026 «Волинського» само по собі дало
    село Волинка Чернігівщини 28 книгам Новоград-Волинського (Звягеля).
    """
    out: list[tuple[str, list[str]]] = []
    for m in USTANOVA_RE.finditer(title):
        ustanova = m.group(0)[m.end(1) - m.start(0):]
        mistechko = bool(USTANOVA_MISTA_RE.search(ustanova))
        lyshe_misto = bool(LYSHE_MISTO_RE.search(ustanova))
        chastyny = [x.strip() for x in re.split(r"\s*(?:,|-|\bй\b|\bі\b|\bта\b)\s*", m.group(1))]
        liva = SKLADENA_RE.search(title[:m.start(1)])
        if liva:
            slovo = liva.group(1)
            persha = chastyny.pop(0)
            if not persha[:1].isupper():
                # «Чернецько-слободського»: одна назва з малої, з прикметника
                # її не відновити — краще без точки, ніж Слобідка навмання.
                pass
            elif PRYKM_OSNOVA_RE.match(slovo):
                # «Гайсинсько-Ольгопільського» — два місця.
                chastyny[:0] = [slovo, persha]
            else:
                # «Новоград-Волинського», «Буда-Орловецька» — одна назва.
                o = PRYKM_OSNOVA_RE.match(persha)
                if o:
                    osnova = slovo + "-" + o.group(1) + o.group(2)
                    out.append((slovo + "-" + persha,
                                [osnova + "ий", osnova + "а", osnova + "е", osnova + "і"]))
        for x in chastyny:
            o = PRYKM_OSNOVA_RE.match(x)
            if not o or len(o.group(1)) < 3:
                continue
            os_, suf = o.group(1), o.group(2)
            if suf == "цьк":
                formy = [os_ + "ць", os_[:-1] + "ці", os_ + "ці", os_ + "ця", os_]
            elif suf == "янськ":
                formy = [os_ + "я", os_ + "яни", os_ + "янка", os_ + "ян"]
            elif suf == "анськ":
                # «Саксаганська сільрада» — Саксагань
                formy = [os_ + "а", os_ + "ани", os_ + "анка", os_ + "ань"]
            else:
                formy = [os_, os_ + "а", os_ + "я", os_ + "е", os_ + "и", os_ + "о", os_ + "ь",
                         os_ + "ка"]
                if os_.endswith("й"):
                    formy.append(os_[:-1] + "я")
                # Випадне «е»: «Дубенський» — Дубно, «Верховенська волость» — Верховня.
                vypadne = re.fullmatch(r"(.+[^аеєиіїоуюя'’ʼ])е([^аеєиіїоуюяй'’ʼ])", os_)
                if vypadne:
                    formy += [vypadne[1] + vypadne[2] + k for k in ("о", "е", "я")]
                if mistechko:
                    # «Полонського» — Полонне, «Голованівського» — Голованівськ.
                    # Без цих форм єдиним кандидатом лишалось чуже село: Полонка
                    # Волині, Голованівка Криму.
                    if os_.endswith("н"):
                        formy.append(os_ + "не")
                    formy.append(os_ + suf)
            if lyshe_misto:
                formy = [f for f in formy if not f.endswith("ка")]
            out.append((x, formy))
    return out


def _z_prykmetnyka(dov: Dovidnyk, formy: list[str], kt: _Kontekst) -> dict[str, Any] | None:
    """Поселення за можливими назвами — лише в області справи й лише єдине."""
    c: dict[str, dict[str, Any]] = {}
    for f in formy:
        n = _norm(f)
        c.update(dov.idx.get(n, {}))
        c.update(dov.idx.get(n.translate(STARE), {}))
    if not c:
        return None
    # Консисторія чи деканат могли сягати за губернію архіву (римо-католицька
    # консисторія в ДАЖО — і Тетіїв, і Кодима): одне поселення на весь пак — воно,
    # але поза областю справи — лише місто. Село-одинак звідти — однойменне з
    # іншого кінця країни, а не парафія (05.11.2026: Волинка Чернігівщини для
    # Новоград-Волинського, Голованівка в Криму, Дубенка для Дубна). Повіт
    # одинака не відсіює: повіт у назві буває хибним (Вчорайше «Новоград-
    # Волинського повіту»), а центр повіту — не тим Городищем.
    if len({d["qid"] for d in c.values()}) == 1:
        d1 = next(iter(c.values()))
        if d1["kind"] in MISTA or any(o in d1["obl"] for o in kt.obl):
            return d1
        return None
    if not kt.obl:
        # Справа ЦДІАК без губернії: установа стоїть у місті, тож із кількох
        # однойменних — єдине місто («Дубенський гродський суд» — Дубно, а не
        # однойменні села Рівненщини й Молдови).
        mista_ = [d for d in c.values() if d["kind"] in MISTA]
        return mista_[0] if len(mista_) == 1 or _odne(mista_) else None
    d, rez = _vybraty(c, kt)
    if d is None and rez == "dvoznachno":
        # Костел, примарія, суд стоять у місті: Славутський костел — місто
        # Славута, а не однойменне село Віньковеччини.
        mista = {q: x for q, x in c.items() if x["kind"] in MISTA
                 and (not kt.obl or any(o in x["obl"] for o in kt.obl))}
        if len(mista) == 1:
            return next(iter(mista.values()))
    return d


@dataclass
class _Kontekst:
    obl: list[str]
    #: Області краєм губернії: лише коли в `obl` такого села немає.
    krai: tuple[str, ...] = ()
    #: Повіти книги (`osnova_povitu`) і їхні міста.
    povit: list[str] = field(default_factory=list)
    tsentry: list[dict[str, Any]] = field(default_factory=list)
    tochky: list[dict[str, Any]] = field(default_factory=list)
    #: Точки сусідніх книг того самого опису — останній доказ для однойменних.
    seriia: list[dict[str, Any]] = field(default_factory=list)
    _pul: list[dict[str, Any]] | None = None


def _kontekst(dov: Dovidnyk, repo: str, title: str, place: str, places: list[str]) -> _Kontekst:
    tekst = " ".join([title, place, *places])
    low = tekst.lower()
    obl = list(oblasti_arkhivu(repo))
    for k, v in HUBERNIIA.items():
        if (re.search(k + r"\w*\s*(губ|намісн|воєв|епарх|єпарх|$)", low)
                or k + "ськ" in low or k + "ская" in low):
            obl += v
    for m in re.findall(r"([а-яіїєґ'’-]+?)(?:ська|ской|ської)\s+обл", low):
        obl.append(m[:6])
    povity = _povity_tekstu(tekst)
    # FamilySearch: повіт латинкою («Litin») → повітове місто → корінь кирилицею
    fs = TYTUL_FS.search(title)
    if fs:
        shukane = _lat(fs.group(2))
        for m in dov.mista:
            if shukane in m["latynkoiu"] or shukane in {_lat(k) for k in m["kl"]}:
                povity.append(_Povit(osnova_povitu(sorted(m["kl"])[0])))
    # Справа ЦДІАК без губернії в назві: губернія повіту з газетира звужує й
    # самі села («Демівка Ольгопільського повіту» — не Львівщина).
    krai = ARKHIV_KRAI.get(repo, []) + [
        o for k, v in NAMISNYTSTVA.items() if re.search(k + r"\w*\s+нам", low) for o in v]
    kt = _Kontekst(obl=obl or [o for p in povity for o in _obl_povitu(dov, p)],
                   krai=tuple(krai))
    return _z_povitamy(dov, kt, povity)


@dataclass(frozen=True)
class _Povit:
    """Повіт чи район, названий у книзі: `osnova` — одною формою (`osnova_povitu`)."""

    osnova: str
    #: Назви повітового міста, якими його шукати: спершу «липовец», тоді «липове».
    #: Основа на «-ець» — першою: «Липовецького» ліниво ріжеться на «Липове» + «цького», і
    #: точна назва знаходила село Липове, а не Липовець (25.10.2026: Іллінці, Гуменці,
    #: Гринчук «поза повітом»).
    mista: tuple[str, ...] = ()
    raion: bool = False
    #: Козацький полк — своя межа, км; повіт — нуль.
    polk: int = 0


#: Луцький і Ясський: коротші за три літери основи — зазвичай уламки слів.
KOROTKI_POVITY = frozenset({"лу", "яс"})


#: Район самого міста — не край: «м. Камянське, Заводський район» лягало до Заводського
#: Полтавщини, «Київ, Подільський район» — до Подільська на Одещині.
_MISTO_RAIONY = re.compile(r"\b(?:Київ|Києв|Кам['’ʼ]?янськ|Дніпродзержинськ|Кривий Ріг|Кривого Рогу"
                           r"|Запоріжж|Дніпро\b|Дніпропетровськ|Харків\b|Харков|Одес|Донецьк)")
_RAIONY_MISTA = frozenset({"подил", "завод", "ленин", "дзержин", "печер", "жовтнев",
                           "амур-нижнодниприв", "шевченкив", "комунар"})


def _povity_tekstu(tekst: str) -> list[_Povit]:
    out = []
    for m in TYTUL_POVIT.finditer(tekst):
        povne = _norm(m.group(1)).translate(STARE)
        if len(povne) >= 3 or povne in KOROTKI_POVITY:
            ts = (povne + "ц",) if tekst[m.end(1)] in "цЦ" else ()
            p = _Povit(osnova_povitu(povne), (*ts, povne), m.group(0)[-1] in "нН")
            if not (p.raion and p.osnova in _RAIONY_MISTA and _MISTO_RAIONY.search(tekst)):
                out.append(p)
    if not out:
        out = [_Povit(osnova_povitu(povne), (povne,), polk=POLK_KM.get(m.group(1), POVIT_KM)) for m in TYTUL_POLK.finditer(tekst)
               if m.group(1) in POLKY and (povne := _norm(m.group(1)).translate(STARE))]
    return list(dict.fromkeys(out))


def _obl_povitu(dov: Dovidnyk, p: _Povit) -> list[str]:
    """Області губернії, де такий повіт був. Районові — ні: Білопільський район Сумщини не
    в губернії Білопільського повіту."""
    return [] if p.raion else [o for h in sorted(dov.povit_hub.get(p.osnova, ()))
                               for o in HUBERNIIA[h]]


def _z_povitamy(dov: Dovidnyk, kt: _Kontekst, povity: list[_Povit]) -> _Kontekst:
    """Контекст `kt`, звужений до цих повітів. Точки книги — спільні з `kt`."""
    tsentry: dict[tuple[Any, float, float], dict[str, Any]] = {}
    for p in povity:
        obl_povitu = _obl_povitu(dov, p)
        for t in dov.pamiat(("tsentry", p, *obl_povitu, "|", *kt.obl),
                            functools.partial(_tsentry_povitu, dov, p, obl_povitu, kt.obl)):
            tsentry.setdefault((t.get("qid"), t["lat"], t["lng"]),
                               {**t, "km": p.polk} if p.polk else t)
    return replace(kt, povit=list(dict.fromkeys(p.osnova for p in povity)),
                   tsentry=list(tsentry.values()), _pul=None)


def _tsentry_povitu(dov: Dovidnyk, p: _Povit, obl_povitu: list[str],
                    obl: list[str]) -> list[dict[str, Any]]:
    """Повітове місто; кілька — коли однойменних не розвести."""
    zvuzhennia = obl_povitu or obl

    def v_zoni(m: dict[str, Any]) -> bool:
        return not zvuzhennia or any(o in m["obl"] for o in zvuzhennia)

    # Спершу — точна назва серед усіх поселень (Ольгопіль нині село, і серед
    # міст його немає), лише в губернії повіту; немає — початок назви серед міст.
    # Точну назву звужує лише губернія повіту, не архів: Катеринославський
    # повіт у справі Запорізького архіву — повітове місто в Дніпрі.
    def tochno(misto: str) -> list[dict[str, Any]]:
        pochatky = dov.pamiat(("pochatky",), lambda: _pochatky(dov.vsi))
        return [m for m in (dov.vsi[i] for i in pochatky.get(misto, ()))
                if not obl_povitu or any(o in m["obl"] for o in obl_povitu)]

    nazvy = ((f"{p.osnova} район",) if p.raion else ()) + (p.osnova, *p.mista)
    tabl = next((_norm(POVIT_TSENTR[n]).translate(STARE) for n in nazvy if n in POVIT_TSENTR), "")
    if tabl and (tsentry := [m for m in dov.mista if tabl in m["kl"]]):
        # Таблиця певна й тоді, коли справа лежить в архіві сусідньої області: Пирятинський
        # повіт у Чернігові — той самий, полтавський.
        return [m for m in tsentry if v_zoni(m)] or tsentry
    tsentry = []
    for misto in p.mista:
        if tsentry := tochno(misto):
            break
    # Точна назва лише поза краєм справи — однойменні села, а не центр: для
    # «Білопільського району» Сумщини — Білопіль Кіровоградщини й Хмельниччини,
    # а місто — Білопілля; 33 книги ДАСО Р-7720 лишались без жодної точки
    # як «поза повітом» (05.11.2026). Тоді — як без точної назви, серед міст.
    if zvuzhennia and tsentry:
        tsentry = [m for m in tsentry if v_zoni(m)]
    if tsentry:
        return tsentry
    # Місто з тим самим початком: «Городищенський» — Городище, «Вільшанський» — Вільшана.
    # Найдовший спільний початок, а не перші шість літер: за шістьма Городищенському
    # району підходили ще Градизьк і Гребінка.
    # Повітове місто — лише в губернії, де такий повіт був: Ямпільський повіт — Поділля, а
    # Ямпіль із Ямпільським районом є й на Сумщині («Антонівка Ямпільського повіту» лягала
    # туди). Губернію повіту знає газетир; не знає — звужує область архіву чи губернії з назви.
    poza: list[dict[str, Any]] = []
    for pochatok in _pochatky_osnovy(p):
        usi = [m for m in dov.mista if any(k.startswith(pochatok) for k in m["kl"])]
        if v := [m for m in usi if v_zoni(m)]:
            return v
        poza = poza or usi
    # Районний центр буває й селищем: «Бородянський», «Народицький», «Шосткинський».
    for pochatok in _pochatky_osnovy(p) if zvuzhennia else ():
        v = [m for m in dov.vsi if m["kind"] in SELYSHCHA and v_zoni(m)
             and any(k.startswith(pochatok) for k in m["kl"])]
        if v:
            return v if len(v) == 1 or _odne(v) else poza
    return poza


def _pochatky_osnovy(p: _Povit) -> list[str]:
    """Основа повіту від найдовшого початку до п'яти літер; коротша — лише цілою."""
    osnovy = [o for o in dict.fromkeys((*p.mista[-1:], p.osnova)) if len(o) > 3]
    return list(dict.fromkeys(
        o[:n] for n in range(max(map(len, osnovy), default=0), 3, -1) for o in osnovy
        if n == len(o) or (5 <= n < len(o))))


def _pochatky(vsi: list[dict[str, Any]]) -> dict[str, list[int]]:
    """Назва або її початок до дефіса чи пробілу → номери поселень: «новоград» веде й на
    «новоград-волинський»."""
    out: dict[str, list[int]] = defaultdict(list)
    for i, m in enumerate(vsi):
        for p in {k[:j] for k in m["kl"]
                  for j in (len(k), *(x.start() for x in re.finditer("[- ]", k)))}:
            out[p].append(i)
    return out


def _povit_km(t: dict[str, Any]) -> int:
    """Межа повіту від цього центру: степові повіти ширші (`POVIT_KM_STEP`); місту поза
    довідником межу дає той, хто його додав (`km`)."""
    return int(t["km"]) if t.get("km") else POVIT_KM_STEP if any(o in t.get("obl", "") for o in STEP) else POVIT_KM


def _v_poviti(d: dict[str, Any], tsentry: list[dict[str, Any]], *, step: bool = False) -> bool:
    """У межах повіту: `POVIT_KM`, а зі `step` — ширша межа степових повітів."""
    return any(_km(d, t) <= (_povit_km(t) if step else min(POVIT_KM, _povit_km(t)))
               for t in tsentry)


def _pul(dov: Dovidnyk, kt: _Kontekst) -> list[dict[str, Any]]:
    """Поселення в межах повіту — простір для слабких способів (без степової межі:
    у ширшому колі «на одну літеру» знаходить більше чужого)."""
    if kt._pul is None:
        kt._pul = dov.pamiat(("pul", *_mitka(kt)), lambda: [
            dov.vsi[i] for i in sorted(set().union(*(_kolo(dov, *t) for t in _mitka(kt))))
        ]) if kt.tsentry else []
    return kt._pul


#: Градус широти, км, із запасом: коротше не буває ніде.
_GRADUS_KM = 110.0


def _kolo(dov: Dovidnyk, lat: float, lng: float, mezha: int) -> set[int]:
    """Номери поселень у межах повіту від міста."""
    t = {"lat": lat, "lng": lng}
    v: set[int] = dov.pamiat(("kolo", lat, lng, mezha), lambda: {
        i for i, d in enumerate(dov.vsi)
        if abs(d["lat"] - lat) * _GRADUS_KM <= mezha and _km(d, t) <= mezha})
    return v


def _mitka(kt: _Kontekst) -> tuple[tuple[float, float, int], ...]:
    """Повіти книги як ключ пам'яті: їхні міста й межі."""
    return tuple(sorted({(t["lat"], t["lng"], min(POVIT_KM, _povit_km(t))) for t in kt.tsentry}))


def _blyzhche(rows: list[dict[str, Any]], tochky: list[dict[str, Any]]) -> dict[str, Any] | None:
    """З однойменних — те, що поруч із `tochky`; два однаково близькі — жодного."""
    if not tochky:
        return None
    km = [(min(_km(d, t) for t in tochky), i) for i, d in enumerate(rows)]
    km.sort()
    pershe = rows[km[0][1]]
    druhe = next((k for k, i in km if _km(rows[i], pershe) > DUBL_KM), math.inf)
    if km[0][0] > SUSID_KM:
        return None
    dosyt = len(tochky) >= MIN_SUSIDIV and druhe - km[0][0] >= VIDRYV_KM
    return pershe if druhe > SUSID_KM or dosyt else None


def _vybraty(c: dict[str, dict[str, Any]], kt: _Kontekst,
             prokhid: int = 2) -> tuple[dict[str, Any] | None, str]:
    """Один кандидат або (None, причина). Порядок: область → повіт → сусіди → середина повіту.

    Сусідні села книги кажуть більше за відстань до повітового міста: «Шабельники,
    Чигиринський пов.» лягали ближче до міста й за 62 км від решти парафій (27.12.2026: з
    розсуджених оком точок «до 60 км від міста» хибних було 58 %). Тож у першому проході —
    лише єдині в повіті, у другому — сусіди, а місто — в останньому, коли сусіди мовчать."""
    rows = sorted(c.values(), key=osnovnyi_zapys)
    if not rows:
        return None, "nema"
    svoi = rows
    if kt.obl:
        svoi = ([d for d in rows if any(o in d["obl"] for o in kt.obl)]
                or [d for d in rows if any(o in d["obl"] for o in kt.krai)])
        if len(rows) == 1 and not svoi and not _v_poviti(rows[0], kt.tsentry, step=True):
            return None, "poza_oblastiu"
    if kt.tsentry:
        # Межа повіту — відстань, а не назва району: Ямпільський район є й на
        # Сумщині, і за назвою туди йшли села Ямпільського повіту Поділля.
        # Степова межа — лише коли в 100 км нічого: інакше друге однойменне за
        # 150 км робило двозначною точку, яка стояла правильно (Костянтинівка
        # Бердянського, Грушка Балтського повіту — звірка 05.11.2026).
        # Повіт сягає й за область архіву, тож за нею шукаємо, коли в області немає.
        for zona in (svoi, rows):
            v = ([d for d in zona if _v_poviti(d, kt.tsentry)]
                 or [d for d in zona if _v_poviti(d, kt.tsentry, step=True)])
            if v:
                break
        if not v:
            return None, "poza_povitom"
        rows = v
    else:
        rows = svoi or rows
    if len(rows) == 1:
        return rows[0], "odnoznachno" if len(c) == 1 else "oblast"
    # Дубль Wikidata: те саме місто двома записами за кілька кілометрів (Славута).
    if _odne(rows):
        return rows[0], "oblast"
    if prokhid and (d := _blyzhche(rows, kt.tochky)):
        return d, "vidstan"
    if prokhid < 2:
        return None, "dvoznachno"
    if kt.povit:
        v = [d for d in rows if v_raioni(d, kt.povit)]
        if len(v) == 1 or _odne(v):
            return v[0], "povit"
        v2 = [d for d in (v or rows)
              if kt.tsentry and min(_km(d, t) for t in kt.tsentry) <= 60]
        if len(v2) == 1 or _odne(v2):
            return v2[0], "povit"
    # Сусіди за описом: опис архіву — одна парафія, повіт чи благочиння, тож із
    # кількох однойменних справжнє те, що поруч із уже прив'язаними справами
    # серії (25.10.2026: Фузовка, Томай, Здовбиця, Василівка — 351 книга).
    if kt.seriia:
        v = [d for d in rows if min(_km(d, t) for t in kt.seriia) <= SUSID_KM]
        if len(v) == 1 or _odne(v):
            return v[0], "seriia"
    return None, "dvoznachno"


#: Район чи повіт самого поселення: «приазовский район | мелитополский район».
_ADM_PRYKMETNYK = re.compile(r"([\w'-]+?)(?:ск|цк|зк)(?:ий|ого)\b")


def v_raioni(d: dict[str, Any], povity: Iterable[str]) -> bool:
    """Чи зветься район поселення як один із повітів книги. Основи — однією формою:
    «Приазовський» у довіднику й у назві книги різнились на «о»/«і»."""
    svoi = {osnova_povitu(m) for m in _ADM_PRYKMETNYK.findall(d["adm"])}
    return any(p in svoi or re.search(rf"\b{re.escape(p)}", d["adm"]) for p in povity)


def _nazvano_mistom(nazva: str, title: str, place: str) -> bool:
    """«м. Васильків»: з кількох однойменних — місто, а не села."""
    return any(re.search(rf"\b(?:м\.|міст[оаі]\b|г\.|город[аъ]?\b)\s*{re.escape(nazva)}(?![\w-])", t)
               for t in (title, place))


def osnovnyi_zapys(d: dict[str, Any]) -> tuple[bool, int, str]:
    """Порядок записів того самого поселення: спершу той, що знає свій район. Чорнорудка в паку
    двічі за 400 метрів, і книги ділились між обома."""
    return "район" not in d["adm"], len(d["qid"]), d["qid"]


def _odne(rows: list[dict[str, Any]]) -> bool:
    """Кілька записів — одне поселення: та сама назва в межах `DUBL_KM`.

    🔴 На кожному кроці вибору, а не лише першому: Яланець Бершадського району
    стоїть у паку двічі за 2 км, а третій Яланець — за 77 км. Перший крок дублі
    не зводив (три записи), а крок «до 60 км від повітового міста» лишав два
    записи того самого села й казав «двозначно» (28.10.2026).
    """
    # Для ручного вибору сусідні однойменні місця залишаються окремими.
    return (len(rows) > 1 and not any(d.get("country") in MISTSEVI_NAZVY for d in rows)
            and len({d["name_uk"] for d in rows}) == 1
            and max(_km(rows[0], d) for d in rows) <= DUBL_KM)


#: Найдовша частина переліку місць, слів. «с. Мала Киріївка, Ольгопільський пов.,
#: Подільська губ.» — сім. Була межа 4, і одне таке село робило з переліку збірної
#: книги один рядок: 27 сіл давали на мапі 3 точки, ДАХмО 315-1-7357а — 5 замість 7
#: (22.11.2026). Опис із «;» у дужках однаково лишається цілим.
MAX_SLIV_MISTSIA = 8


def _perelik_mists(s: str) -> list[str]:
    """«Березне; Казимирка» → два місця. Лише простий перелік: крапка з комою в
    дужках чи довгому описі («с. Озерна (… до 1793 — …; нині …)») — частина опису."""
    if ";" not in s or "(" in s:
        return [s] if s.strip() else []
    chastyny = [p.strip() for p in s.split(";") if p.strip()]
    return chastyny if all(len(p.split()) <= MAX_SLIV_MISTSIA for p in chastyny) else [s]


def _povit_korin(povit: str) -> str:
    """«Лебединський» → «лебедин»: та сама основа, що `_kontekst` бере з назви книги."""
    m = re.fullmatch(r"([А-ЯІЇЄҐа-яіїєґ'’ʼ-]+?)(?:ський|цький|зький|ский|цкий|зкий)?",
                     povit.strip())
    return osnova_povitu(m.group(1) if m else povit)


def _z_ruchnoho(dov: Dovidnyk, nazva: str, kt: _Kontekst) -> dict[str, Any] | None:
    """Ручний запис для повіту справи — сильніший за газетир.

    Запис у `heo_ruchni.yaml` модератор робить свідомо, з джерелом, а картка
    газетира буває хибною в полі «нині» (05.11.2026: «Будки Лебединського пов.»
    у газетирі ЦДІАК — «нині Білопільського р-ну», а це Великі Будки
    Вільшанської громади; 11 книг ДАСО 743-1 лягли за 45 км від сусідів).
    """
    n = _chystyty(nazva).translate(STARE)
    v = {d["qid"]: d for p, d in dov.ruchni_povit.get(n, []) if p in kt.povit}
    return next(iter(v.values())) if len(v) == 1 else None


#: Означення в назві («Велика», «Старі»), яке саме села не називає.
_OZNAKY = frozenset(k.translate(STARE) for k in KVALIFIKATORY)
#: Назва поселення, що несе й назву громади: «Лісове (Вчорайшенська сільська громада)» —
#: корінь «вчора» там чужий (Вчорайше Ружинського району, 24.12.2026).
_HROMADA = re.compile(r"громад|рад[аи]\b|район|област")


#: Поселення без району в довіднику — у районі, якщо так близько до його села.
POSERED_KM = 5.0


def _z_hazetyra(dov: Dovidnyk, nazva: str, kt: _Kontekst) -> dict[str, Any] | None:
    """Історична назва → район і область «нині» → поселення там зі спільним коренем.

    Ловить перейменування: «Чемериси Волоські» Могилівського повіту — нині
    Чемериси-Барські Барського району.
    """
    n = _chystyty(nazva).translate(STARE)
    karty = dov.haz.get(n, [])
    if kt.povit:
        # Картка іншого повіту — інше село («Кам'яне Лебединського» не Савранське).
        karty = [k for k in karty if not k["povity"].isdisjoint(kt.povit)]
    rai = {(k["o"], k["r"]) for k in karty if k["r"]}
    if len(rai) != 1 or not n:
        return None
    o, r = rai.pop()
    slova = [w for w in n.split() if w not in _OZNAKY] or n.split()
    korin = slova[0][:5]
    # Корінь — на початку слова: «янів» усередині «мар'янівки» — інше село
    # (Янів Вінницького повіту — нині Іванів, а лягав на Мар'янівку, 21.10.2026).
    raion = dov.pamiat(("raion", o, r), lambda: [
        d for d in dov.vsi if o in d["obl"] and r in d["adm"]])
    # Та сама назва сильніша за спільний початок; а «Велик…» спільним початком не є:
    # «Великий Чернятин» лягав на Великі Кутища (27.12.2026).
    # І без району в довіднику: селище Корнин його не має, а сусіднє Корнинське має.
    v = ([d for d in raion if n in d["kl"]]
         or [d for d in dov.idx.get(n, {}).values()
             if o in d["obl"] and "район" not in d["adm"] and any(_km(d, s) <= POSERED_KM for s in raion)]
         or [d for d in raion if any(w.startswith(korin) for k in d["kl"] if not _HROMADA.search(k)
                                     for w in re.split(r"[\s-]+", k))])
    return v[0] if len(v) == 1 or _odne(v) else None


def _poruch(d: dict[str, Any], kt: _Kontekst) -> bool:
    """Поселення поруч із рештою книги: її точками, а коли їх ще немає — в області
    справи. Сусідів за описом тут не беремо: опис фонду протопопії чи полку
    розкиданий на сотні кілометрів, і звірка з ним відкидала правильні точки
    (Нехвороща, Біляки, Лазки — звірка на пулі 02.12.2026)."""
    if kt.tochky:
        return min(_km(d, t) for t in kt.tochky) <= SUSID_KM
    return not kt.obl or any(o in d["obl"] for o in kt.obl)


def _z_kvalifikatorom(dov: Dovidnyk, nazva: str, kt: _Kontekst) -> dict[str, Any] | None:
    """«Радуляны» → «Старые Радуляны», лише якщо в повіті такий один."""
    n = _chystyty(nazva).translate(STARE)
    c = dov.kval.get(n) or {}
    if not c:
        for suf, zam in KINTSI:
            if n.endswith(suf) and n[: -len(suf)] + zam in dov.kval:
                c = dov.kval[n[: -len(suf)] + zam]
                break
    if not c or not _pul(dov, kt):
        return None
    qid = dov.pamiat(("pul qid", *_mitka(kt)), lambda: {d["qid"] for d in _pul(dov, kt)})
    v = [d for d in c.values() if d["qid"] in qid]
    return v[0] if len(v) == 1 else None


def _nechitko(dov: Dovidnyk, nazva: str, kt: _Kontekst) -> dict[str, Any] | None:
    """Одна літера різниці (шум читання) — лише в повіті й лише єдиний.

    По кількох областях одна літера вже дає чуже село: «Юльківка Сумського
    повіту» без повіту лягала на донецьку Юрківку.
    """
    n = _chystyty(nazva).translate(STARE)
    d: dict[str, Any] | None = dov.pamiat(("litera", n, *_mitka(kt)),
                                          lambda: _na_literu(n, _pul(dov, kt)))
    return d


def _osnova_nazvy(nazva: str) -> str:
    """Назва без подвоєнь і закінчення: «Топорищі» — Топорище, «з Янушполя» — Янушпіль."""
    nazva = re.sub(r"([^аеиоуюя])\1+", r"\1", nazva)
    nazva = re.sub(r"п[ои]л[яюиеі]?$", "пол", nazva)
    return re.sub(r"(?:ив|ов|[аеиоуюяй])$", "", nazva)


def _litera_pevna(d: dict[str, Any], nazva: str, kt: _Kontekst) -> bool:
    """Чи є в одної літери різниці другий доказ: поруч решта книги чи опису, це саме повітове
    місто або назва з двох слів («Мечетна Велика» — Велика Мечетня). Без нього вона хибна
    частіше, ніж правильна: «Великі» — Велике, «Собятин» — Боб'ятин (27.12.2026: з 15
    розсуджених оком правильних не було). Подвоєна літера чи інше закінчення — те саме слово:
    «Хриники» — Хрінники, «Топорищі» — Топорище."""
    n = _chystyty(nazva).translate(STARE)
    odne = _osnova_nazvy(n)
    return (re.search(r"[ -]", n) is not None
            or (n not in _OZNAKY and any(_osnova_nazvy(k) == odne for k in d["kl"]))
            or any(_km(d, t) <= DUBL_KM for t in kt.tsentry)
            or any(_km(d, t) <= LITERA_KM for t in kt.tochky or kt.seriia))


def _na_literu(n: str, pul: list[dict[str, Any]]) -> dict[str, Any] | None:
    from rapidfuzz.distance import Levenshtein

    if len(n) < 6 or not re.fullmatch(r"[а-яґ' -]+", n) or not pul:
        return None
    # «Мечетна Велика» — у паку «Велика Мечетня»: порядок слів і літера.
    slova = n.split()
    formy = [n, " ".join(reversed(slova))] if len(slova) == 2 else [n]
    naikrashchi: dict[str, tuple[int, dict[str, Any]]] = {}
    for d in pul:
        for k, f in ((k, f) for k in d["kl"] for f in formy):
            if abs(len(k) - len(f)) <= 1:
                dist = Levenshtein.distance(f, k, score_cutoff=1)
                if dist <= 1 and (d["qid"] not in naikrashchi or dist < naikrashchi[d["qid"]][0]):
                    naikrashchi[d["qid"]] = (dist, d)
    if not naikrashchi:
        return None
    best = min(x[0] for x in naikrashchi.values())
    v = [d for dist, d in naikrashchi.values() if dist == best]
    return v[0] if len(v) == 1 else None


# ── латинка: села FamilySearch і польські назви костелів ────────────────────
#
# Пак знає поселення кирилицею, а книги з обходу FamilySearch несуть село
# латинкою: «Religious Records — taujna, Balta, Podolia», місце
# «rudnytske, Olgopol, Podolia, Russian Empire». FS пише то з української
# транслітерації, то з російської (`taujna` — Таужне, `romanovka` — Романівка),
# і `_lat` такі форми не зводить. Метрики костелів — польською:
# «Метрична книга костелу (Pohrebyszcze)». Звідси — порівняння «скелетів»
# назв у межах повіту (чи областей архіву, коли повіту немає) і лише
# однозначне. Перевірено 28.10.2026 на обході ДАХмО: 5 563 точки з 9 083
# записів FS, що доти не лягали жодним.

#: Поріг схожості скелетів і відрив від наступної назви.
LAT_MIN = 0.90
LAT_VIDRYV = 0.06
#: Штраф збігу з псевдонімом Wikidata («Мала Багачівка» має псевдонім «Багачівка»)
#: і з «серцевиною» назви (без кінцевих голосних, о=і: `Puzhaykiv` — Пужайкове).
LAT_SHTRAF_PSEVDO = 0.08
LAT_SHTRAF_SERTSE = 0.04

_SK_KYR = str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "ґ": "g", "д": "d", "е": "e", "є": "e",
    "ё": "o", "ж": "z", "з": "z", "и": "i", "і": "i", "ї": "i", "й": "i", "к": "k",
    "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t",
    "у": "u", "ф": "f", "х": "x", "ц": "c", "ч": "c", "ш": "s", "щ": "s", "ь": "",
    "ъ": "", "ы": "i", "э": "e", "ю": "u", "я": "a", "ѣ": "e", "ѳ": "f",
})
_SK_LAT = [("shch", "s"), ("sch", "s"), ("zh", "z"), ("kh", "x"), ("ch", "c"), ("sh", "s"),
           ("ts", "c"), ("tz", "c"), ("ya", "a"), ("ia", "a"), ("yu", "u"), ("iu", "u"),
           ("ye", "e"), ("ie", "e"), ("yo", "o"), ("io", "o"), ("yi", "i"), ("ii", "i"),
           ("j", "z"), ("y", "i"), ("h", "g"), ("w", "v"), ("ă", "a"), ("â", "i"),
           ("î", "i"), ("ş", "s"), ("ș", "s"), ("ţ", "c"), ("ț", "c")]
#: Польська графіка: «ch» тут — х, а не ч, як у транслітерації FS.
_SK_POL = [("szcz", "s"), ("rz", "z"), ("sz", "s"), ("cz", "c"), ("ch", "x"), ("ł", "l"),
           ("ń", "n"), ("ś", "s"), ("ć", "c"), ("ź", "z"), ("ż", "z"), ("ó", "o"),
           ("ę", "e"), ("ą", "a"), ("w", "v")]
_KYRYLYTSIA = re.compile(r"[а-яіїєґёѣѳ]")

#: Місце FS: «село, Повіт, Губернія[, Russian Empire]» латинкою.
FS_MISTSE = re.compile(r"^\s*([^,А-Яа-яІіЇїЄєҐґ]+?),\s*([^,А-Яа-яІіЇїЄєҐґ]+?),\s*[A-Za-z][^,]*"
                       r"(?:,\s*Russian Empire)?\s*$")
#: Назва з обходу FS: «Religious Records — taujna, Balta, Podolia».
TYTUL_FS_TYRE = re.compile(r"—\s*([^,—А-Яа-яІіЇїЄєҐґ]+?),\s*([^,—А-Яа-яІіЇїЄєҐґ]+?),\s*[A-Za-z]")
#: Польська чи латинська назва в дужках: «костелу (Pohrebyszcze)».
LAT_DUZHKY = re.compile(r"\(([A-ZŁŚŻŹĆ][A-Za-ząćęłńóśźżĄĆĘŁŃÓŚŹŻ'’-]{2,}"
                        r"(?:[ -][A-Za-ząćęłńóśźżĄĆĘŁŃÓŚŹŻ'’-]+)?)\)")


@functools.lru_cache(maxsize=1 << 16)
def skeleton(nazva: str) -> str:
    """Назва латинкою чи кирилицею → одна форма для порівняння."""
    s = re.sub(r"['’ʼ`\-\s.]", "", nazva.lower().strip())
    if _KYRYLYTSIA.search(s):
        s = s.translate(_SK_KYR)
    else:
        if re.search(r"[łńśćźżóęą]|sz|cz|rz|w", s):
            for a, b in _SK_POL:
                s = s.replace(a, b)
        for a, b in _SK_LAT:
            s = s.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", s)


def _sertse(s: str) -> str:
    return re.sub(r"[aeiou]+$", "", s).replace("o", "i")


def map_skeleton(nazva: str) -> str:
    """Кістяк назви для пошуку по газетирах старих карт: `skeleton` без
    пробілів і з чергуванням о/і (`Kamienny brod` ↔ `Кам'яний Брід` ↔
    `Кам'янобрід`). Звичайна нормалізація тут програє: «brod» проти «брід» і
    «Kamienny» проти «Кам'яний» дають 70–82 при порозі 84."""
    sk = skeleton(nazva or "")
    return _sertse(sk) if sk else ""


def _skeleti(d: dict[str, Any]) -> tuple[frozenset[str], frozenset[str]]:
    """(назва, псевдоніми) поселення скелетами; рахується раз на поселення."""
    got = d.get("_sk")
    if got is None:
        holovni = frozenset(skeleton(d.get(k) or "")
                            for k in ("name_uk", "norm_uk", "norm_ru")) - {""}
        psevdo = frozenset(skeleton(k) for k in d["kl"] if k) - holovni - {""}
        got = d["_sk"] = (holovni, psevdo)
    return got


def _lat_otsinka(shukane: str, d: dict[str, Any]) -> tuple[float, bool]:
    """Схожість і чи це збіг із самою назвою (а не псевдонімом чи серцевиною).

    ⚡ Повна схожість — лише там, де дешева верхня межа (`real_quick_ratio`,
    `quick_ratio`) дотягує до порогу: нижче за `LAT_MIN - LAT_VIDRYV` оцінка
    на вибір не впливає, а пул повіту — тисяча-дві поселень (0,44 с на пару
    без відсікання, замір 28.10.2026).
    """
    holovni, psevdo = _skeleti(d)
    naikr, nazva = 0.0, False
    for k in holovni:
        r = _shozhist(shukane, k)
        if r > naikr:
            naikr, nazva = r, True
    for k in psevdo:
        r = _shozhist(shukane, k) - LAT_SHTRAF_PSEVDO
        if r > naikr:
            naikr, nazva = r, False
    sertse = _sertse(shukane)
    for k in holovni:
        r = _shozhist(sertse, _sertse(k)) - LAT_SHTRAF_SERTSE
        if r > naikr:
            naikr, nazva = r, False
    return naikr, nazva


def _shozhist(a: str, b: str) -> float:
    from difflib import SequenceMatcher

    porih = LAT_MIN - LAT_VIDRYV
    sm = SequenceMatcher(None, a, b)
    if sm.real_quick_ratio() < porih or sm.quick_ratio() < porih:
        return 0.0
    return sm.ratio()


def _bez_utochnennia(nazva: str) -> str:
    """«Будей (Оргіївський район)» → «Будей»: уточнення Wikidata — не назва."""
    return re.sub(r"\s*\(.*?\)\s*$", "", nazva or "").strip()


def _lat_vybraty(selo: str, pul: list[dict[str, Any]],
                 chomu: list[tuple[str, list[str]]] | None = None,
                 ) -> tuple[dict[str, Any], str] | None:
    """Одне поселення пулу під назву латинкою — або None, коли непевно чи двозначно.

    `chomu` отримує (причина, кандидати), коли поселення не вибрано.
    """
    def ni(prychyna: str, kand: list[str] | None = None) -> None:
        if chomu is not None:
            chomu.append((prychyna, kand or []))

    shukane = skeleton(selo)
    if len(shukane) < 3 or not pul:
        ni("poza_povitom" if not pul else "nema")
        return None
    ots = sorted(((*_lat_otsinka(shukane, d), d) for d in pul), key=lambda x: -x[0])
    r1 = ots[0][0]
    if r1 < LAT_MIN:
        ni("nema")
        return None
    blyzki = [x for x in ots if x[0] >= r1 - LAT_VIDRYV]
    # Точний збіг назви одного села перемагає серцевини й псевдоніми інших.
    tochni = [x for x in blyzki if x[0] >= 0.999 and x[1]]
    if tochni and len({_bez_utochnennia(d["name_uk"]) for _, _, d in tochni}) == 1:
        blyzki = tochni
    if len({_bez_utochnennia(d["name_uk"]) for _, _, d in blyzki}) > 1:
        ni("dvoznachno", sorted({_z_raionom(d) for _, _, d in blyzki})[:6])
        return None
    sela = [d for _, _, d in blyzki]
    # Однойменні села в пулі за межами дубля — двозначно, а не «перше-ліпше».
    if len(sela) > 1 and not _odne(sela):
        ni("dvoznachno", sorted({_z_raionom(d) for d in sela})[:6])
        return None
    sposib = "latynka" if r1 >= 0.999 and blyzki[0][1] else "latynka_slabko"
    return sela[0], sposib


def _tsentry_lat(dov: Dovidnyk, povit: str, obl: list[str]) -> list[dict[str, Any]]:
    """Повітове місто за назвою повіту латинкою («Balta», «Olgopol»).

    Не лише серед міст: Ольгопіль нині село. Однойменні — звужує область архіву.
    """
    shukane = skeleton(povit)
    if len(shukane) < 3:
        return []
    v = [d for d in dov.vsi if shukane in _skeleti(d)[0]]
    if obl:
        v = [d for d in v if any(o in d["obl"] for o in obl)] or ([] if v else v)
    mista = [d for d in v if d["kind"] in MISTA]
    return mista or v


def z_latynky(dov: Dovidnyk, kt: _Kontekst, title: str, place: str,
              places: list[str], chomu: list[dict[str, Any]] | None = None,
              ) -> list[tuple[dict[str, Any], str, str]]:
    """Села латинкою з назви й місць книги → (поселення, спосіб, як стоїть у книзі)."""
    out: list[tuple[dict[str, Any], str, str]] = []
    pary: list[tuple[str, str, str]] = []
    for s in (place, *places):
        m = FS_MISTSE.match(s or "")
        if m:
            pary.append((m.group(1).strip(), m.group(2).strip(), s))
    for m in TYTUL_FS_TYRE.finditer(title or ""):
        pary.append((m.group(1).strip(), m.group(2).strip(), m.group(0)))
    fs = TYTUL_FS.search(title or "")
    if fs:
        pary.append((fs.group(1).strip(), fs.group(2).strip(), fs.group(0)))
    obl = tuple(kt.obl)
    for selo, povit, dzherelo in dict.fromkeys(pary):
        kp = (skeleton(povit), obl)
        if kp not in dov.lat_pul:
            tsentry = _tsentry_lat(dov, povit, kt.obl)
            dov.lat_pul[kp] = [d for d in dov.vsi if _v_poviti(d, tsentry)] if tsentry else []
        got = _lat_z_pamiati(dov, selo, kp, chomu, dzherelo)
        if got:
            out.append((got[0], got[1], dzherelo))
    if obl:
        kp = ("", obl)
        if kp not in dov.lat_pul:
            dov.lat_pul[kp] = [d for d in dov.vsi if any(o in d["obl"] for o in obl)]
        for m in LAT_DUZHKY.finditer(title or ""):
            got = _lat_z_pamiati(dov, m.group(1), kp, chomu, m.group(0))
            if got:
                out.append((got[0], got[1], m.group(0)))
    return out


def _lat_z_pamiati(dov: Dovidnyk, selo: str, kp: tuple[str, tuple[str, ...]],
                   chomu: list[dict[str, Any]] | None = None,
                   dzherelo: str = "") -> tuple[dict[str, Any], str] | None:
    kv = (skeleton(selo), *kp)
    if kv not in dov.lat_vybir:
        prychyny: list[tuple[str, list[str]]] = []
        dov.lat_vybir[kv] = (_lat_vybraty(selo, dov.lat_pul[kp], prychyny), prychyny)
    got: tuple[dict[str, Any], str] | None
    got, prychyny = dov.lat_vybir[kv]
    if got is None and chomu is not None:
        for prychyna, kand in prychyny or [("nema", [])]:
            chomu.append({"dzherelo": dzherelo[:160], "chomu": prychyna, "kandydaty": kand})
    return got


def pryviazaty(dov: Dovidnyk, *, repo: str, title: str, place: str,
               places: list[str], seriia: list[dict[str, Any]] | None = None,
               chomu: list[dict[str, Any]] | None = None,
               selo_lyudyny: str = "") -> list[Tochka]:
    """Точки однієї книги. Не знайдене чи двозначне — просто без точки.

    `seriia` — точки (lat, lng) інших книг того самого опису.

    `selo_lyudyny` — `qid` поселення, яке назвала людина (`nysh share card
    --selo`): воно й є покриттям справи (`tytul`, спосіб `lyudyna`), а розбір
    назви лишає лише згадки з тексту. Невідомий ключ чекає на оновлення.

    `chomu` — куди дописати, чому точки з назви чи місця немає (для людини перед
    заливкою): `{"dzherelo", "chomu", "kandydaty"}`, де `chomu` — `nema` (такого
    поселення в довіднику немає), `dvoznachno` (кілька однойменних; `kandydaty` —
    які), `poza_povitom` / `poza_oblastiu`, або `bez_sela` — у назві й місці села
    не названо зовсім (лише губернія чи повіт).
    """
    lyudyna = poselennia(dov, selo_lyudyny) if selo_lyudyny else None
    if lyudyna is None and selo_lyudyny:
        # Без паку країни не вгадувати українського тезку замість явного вибору.
        if chomu is not None:
            chomu.append({"dzherelo": selo_lyudyny, "chomu": "nevidomyi_kliuch", "kandydaty": []})
        return []
    if lyudyna is not None:
        if lyudyna.get("manual_only"):
            # Збагачення картки скорочує «Kruhel Pełkiński» до «Kruhel».
            # Самотній перший складник не доводить згадку українського Кругеля.
            # Зберігаємо обидва написи в картці, відсіюємо тільки підказку для геокодування.
            pochatky = {p.split()[0].casefold() for p in places if len(p.split()) > 1
                        and p.casefold() in title.casefold() and re.match(r"[A-Za-z]", p)}
            places = [p for p in places if p.casefold() not in pochatky]
        zvychaini = pryviazaty(dov, repo=repo, title=title, place=place, places=places,
                               seriia=seriia)
        return [_tochka(lyudyna, "tytul", "lyudyna", "людина"),
                *[t for t in zvychaini if t.rol == "tekst" and t.qid != lyudyna["qid"]]]
    # «Березне; Казимирка» — два головні місця одним рядком (ДАРО 171, 19 книг
    # 05.11.2026 цілим рядком не знаходились): кожне — місце з назви.
    holovni = _perelik_mists(place)
    if len(holovni) > 1:
        place = holovni[0]
    else:
        holovni = []
    places = [p for s in places for p in _perelik_mists(s)]
    kt = _kontekst(dov, repo, title, place, places)
    kt.seriia = list(seriia or [])
    tyt = z_nazvy(title)
    # Друга назва місця з дужок («Фузовка (Fuzăuca)») — запасний варіант того
    # самого села: розводить однойменних, яких перша назва не розводить.
    var_mistsia = _varianty(place) if place else []
    if var_mistsia:
        tyt.append(var_mistsia[0])
    for p in holovni[1:]:
        if v := _varianty(p):
            tyt.append(v[0])
    zapysy: list[dict[str, Any]] = [
        {"s": s, "rol": "tytul", "var": var_mistsia if var_mistsia and s == var_mistsia[0] else [s]}
        for s in dict.fromkeys(tyt)]
    zapysy += [{"s": s, "rol": "tytul", "var": [], "prykm": formy}
               for s, formy in z_prykmetnyka(title) if s not in tyt]
    for s in places:
        var = _varianty(s)
        if var and s != place and s not in holovni:
            # «Вінниця, Подільська губ.» без головного місця — перелік парафій, який
            # видавець склав сам (збірні книги деканату), а не слово з тексту рушія.
            # Як згадка такі книги не видно на мапі без галочки (21.10.2026: ~70
            # книг Вінницького деканату, у Вінниці показувало три).
            rol = "tytul" if not place and "," in s and ADMIN_RE.search(s) else "tekst"
            zapysy.append({"s": s, "rol": rol, "var": var})
    # Три проходи: другий бачить точки першого (сусіди), слабкі способи —
    # лише в останньому, щоб не перебити сильніший доказ.
    kontekst_knyhy = kt
    for prokhid in (0, 1, 2):
        for z in zapysy:
            if z.get("d"):
                continue
            # «Красне, Луцький пов.» у томі двох повітів — луцьке, а не будь-яке з обох.
            svoi = z.setdefault("povity", _povity_tekstu(z["s"]))
            kt = z.setdefault("kt", _z_povitamy(dov, kontekst_knyhy, svoi)
                              if svoi else kontekst_knyhy)
            d: dict[str, Any] | None = None
            rez = "nema"
            if z.get("prykm"):
                d = _z_prykmetnyka(dov, z["prykm"], kt)
                if d:
                    z["d"], z["rez"] = d, "prykmetnyk"
                    kt.tochky.append(d)
                continue
            # Газетир ЦДІАК знає село разом із повітом і сучасний район — це
            # сильніше за будь-яке правило вибору серед однойменних паку
            # (аудит 19.10: «Бобрик Лебединського повіту» — Лебединий Бобрик).
            if kt.povit:
                for v in z["var"]:
                    dr = _z_ruchnoho(dov, v, kt)
                    if dr:
                        d, rez = dr, "ruchnyi"
                        break
                for v in z["var"] if d is None else []:
                    dh = _z_hazetyra(dov, v, kt)
                    if dh:
                        d, rez = dh, "hazetyr"
                        break
            for v in z["var"] if d is None else []:
                c = _kandydaty(dov, v)
                if c:
                    d, rez = _vybraty(c, kt, prokhid)
                    if d is None and rez == "dvoznachno" and prokhid == 2 and _nazvano_mistom(
                            z["s"], title, place):
                        d, rez = _vybraty({q: x for q, x in c.items() if x["kind"] == "місто"},
                                          kt, prokhid)
                        rez = rez if d is not None else "dvoznachno"
                    if d is None and rez == "dvoznachno":
                        z["kand"] = sorted({_z_raionom(x) for x in c.values()})[:6]
                    if d is not None or rez != "dvoznachno":
                        break
                    # Двозначно — наступний варіант назви може розвести:
                    # спільний кандидат обох назв або єдиний у другої.
                    for v2 in z["var"][z["var"].index(v) + 1:]:
                        c2 = _kandydaty(dov, v2)
                        spilni = {q: c[q] for q in c if q in c2}
                        d2, _rez2 = _vybraty(spilni or c2, kt, prokhid) if (spilni or c2) else (None, "")
                        if d2 is not None:
                            d, rez = d2, "varianty"
                            break
                    break
            # Двозначне газетир розводить лише поруч із рештою книги: картка
            # газетира знає одне з однойменних сіл, а не обов'язково те, про яке
            # книга. 02.12.2026 «Мостище» київських метрик (поруч Жуляни, Гореничі)
            # лягало б на Козелеччину, бо картка ЦДІАК є лише в козелецького.
            if d is None and rez in ("nema", "dvoznachno"):
                for v in z["var"]:
                    dh = _z_hazetyra(dov, v, kt)
                    if dh and (rez == "nema" or _poruch(dh, kt)):
                        d, rez = dh, "hazetyr"
                        break
            if d is None and rez == "nema" and prokhid == 2:
                for v in z["var"]:
                    dk = _z_kvalifikatorom(dov, v, kt)
                    if dk:
                        d, rez = dk, "kvalifikator"
                        break
                    dn = _nechitko(dov, v, kt)
                    if dn and _litera_pevna(dn, v, kt):
                        d, rez = dn, "nechitko"
                        break
            if d:
                z["d"], z["rez"] = d, rez
                kt.tochky.append(d)
            else:
                z["chomu"] = rez
    kt = kontekst_knyhy
    out: dict[tuple[str, str], Tochka] = {}
    for z in zapysy:
        d = z.get("d")
        if d and (d["qid"], z["rol"]) not in out:
            out[(d["qid"], z["rol"])] = _tochka(d, z["rol"], z["rez"], z["s"])
    # Латинка — лише коли кирилицею села з назви й місця не знайшлось: FS-місце
    # чи польська назва в дужках тоді єдине, що каже, де книга.
    chomu_lat: list[dict[str, Any]] = []
    if not any(r == "tytul" for _, r in out):
        for d, sposib, dzherelo in z_latynky(dov, kt, title, place, places, chomu_lat):
            if (d["qid"], "tytul") not in out:
                out[(d["qid"], "tytul")] = _tochka(d, "tytul", sposib, dzherelo)
    tyt_qid = {q for q, r in out if r == "tytul"}
    if chomu is not None and not tyt_qid:
        bez = [z for z in zapysy if z["rol"] == "tytul" and not z.get("d")]
        for z in bez:
            chomu.append({"dzherelo": str(z["s"])[:160], "chomu": z.get("chomu") or "nema",
                          "kandydaty": list(z.get("kand") or [])})
        chomu.extend(chomu_lat)
        if not bez and not chomu_lat:
            chomu.append({"dzherelo": "", "chomu": "bez_sela", "kandydaty": []})
    return [t for (q, r), t in out.items() if r == "tytul" or q not in tyt_qid]


def _z_raionom(d: dict[str, Any]) -> str:
    """«Капітанка (Голованівський район)» — щоб людина могла назвати, яке з однойменних."""
    adm = str(d.get("admin") or "").split(" | ")[0].strip()
    nazva = nazva_poselennia(d) or "?"
    return f"{nazva} ({adm})" if adm else nazva


def dlia_spravy(repo: str, title: str, place: str, places: list[str],
                selo_lyudyny: str = "", dodatkovi: list[str] | None = None) -> dict[str, Any]:
    """Куди ляже книга на карті Супряги — для людини до заливки.

    `{"tochky": [...], "chomu": [...]}` або `{"bez_kataloga": True}`, коли паку
    поселень немає. Точки — лише роль `tytul` (покриття справи): згадки з тексту
    картка не показує.
    """
    dov = dovidnyk()
    if dov is None:
        return {"bez_kataloga": True}
    chomu: list[dict[str, Any]] = []
    tochky = [t for t in pryviazaty(dov, repo=repo, title=title, place=place,
                                    places=list(places), chomu=chomu,
                                    selo_lyudyny=selo_lyudyny) if t.rol == "tytul"]
    if dodatkovi:
        for key in dodatkovi:
            tochky.extend(pryviazaty(dov, repo=repo, title="", place="", places=[],
                                     chomu=chomu, selo_lyudyny=key))
        tochky = list({t.qid: t for t in tochky if t.rol == "tytul"}.values())
    return {"tochky": [{"qid": t.qid, "nazva": t.nazva, "oblast": t.oblast,
                        "sposib": t.sposib, "pevnist": t.pevnist,
                        "dzherelo": t.dzherelo} for t in tochky],
            "chomu": [] if tochky and not dodatkovi else chomu}


def poiasnennia(info: dict[str, Any]) -> str:
    """Рядок для людини: де книга на карті, або чому її там не буде й що зробити."""
    if info.get("bez_kataloga"):
        return ("карту не перевірено: паку поселень немає в каталозі — "
                "`nysh catalog update`")
    tochky = info.get("tochky") or []
    if tochky:
        return "на карті: " + "; ".join(
            f"{t['nazva']} ({t['oblast']}"
            + (", непевно" if t.get("pevnist") == "nyzka" else "")
            + (", назвали ви" if t.get("sposib") == "lyudyna" else "") + ")" for t in tochky)
    prychyny = []
    for c in info.get("chomu") or []:
        if c.get("chomu") == "nevidomyi_kliuch":
            return (f"вибране місце {c['dzherelo']} відсутнє в довіднику. "
                    "Перевірте пак поселень. Вибір збережено без автоматичної заміни.")
        dzh = f"«{c['dzherelo']}» " if c.get("dzherelo") else ""
        kod = c.get("chomu")
        if kod == "bez_sela":
            prychyny.append("у назві й місці села не названо — лише губернія чи повіт")
        elif kod == "dvoznachno":
            kand = "; ".join(c.get("kandydaty") or [])
            prychyny.append(f"{dzh}— кілька однойменних ({kand}); назвіть район у місці")
        elif kod in ("poza_povitom", "poza_oblastiu"):
            prychyny.append(f"{dzh}— таке село є лише за межами повіту чи області архіву")
        else:
            prychyny.append(f"{dzh}— такого поселення в довіднику немає (написання?)")
    return ("на карту не ляже: " + "; ".join(dict.fromkeys(prychyny))
            + ". Назвіть село: `nysh share card <справа> --selo \"Назва, район\"`")


def _oblast_vyboru(d: dict[str, Any]) -> str:
    # На прикордонні спрощений контур UA може накрити сусіднє воєводство.
    if d.get("manual_only"):
        return str(d["top"] or "")
    return oblast_tochky(float(d["lat"]), float(d["lng"]), d["top"] or "")


def _tochka(d: dict[str, Any], rol: str, sposib: str, dzherelo: str) -> Tochka:
    return Tochka(qid=d["qid"], nazva=nazva_poselennia(d)[:160],
                  oblast=_oblast_vyboru(d)[:80],
                  lat=float(d["lat"]), lng=float(d["lng"]), rol=rol, sposib=sposib,
                  dzherelo=dzherelo[:160], country=d["country"],
                  manual_only=bool(d.get("manual_only")))


def poselennia(dov: Dovidnyk, qid: str) -> dict[str, Any] | None:
    """Поселення за ключем Wikidata, ручного довідника чи реєстру країни."""
    za_qid = getattr(dov, "_za_qid", None)
    if za_qid is None:
        za_qid = {d["qid"]: d for d in dov.vsi}
        dov._za_qid = za_qid  # type: ignore[attr-defined]
    key = str(qid or "").strip()
    key = dov.alternate.get(key, key)
    got: dict[str, Any] | None = za_qid.get(key) or dov.za_vyborom.get(key)
    return got


class KartaError(ValueError):
    """Село не знайдено або назване неоднозначно — з переліком, що є."""


#: «Голованівський р-н», «Кіровоградська обл.», «громада» — підказка, де шукати.
_PIDKAZKA_SLUZHBOVI = re.compile(r"\b(р-н|район|районі|обл\.?|область|області|громада|"
                                 r"сільська|селищна|міська|рада)\b", re.IGNORECASE)


def _pidkazka(s: str) -> str:
    return _norm(_PIDKAZKA_SLUZHBOVI.sub(" ", s)).translate(STARE)


@functools.lru_cache(maxsize=1)
def _raiony_md() -> dict[str, str]:
    """Інше написання району Молдови → написання довідника, обидва як підказки."""
    from nyshporka.karta.raiony_md import INAKSHE_MD

    return {_pidkazka(x): _pidkazka(raion) for raion, inakshi in INAKSHE_MD.items()
            for x in inakshi}


def _bez_paku(dov: Dovidnyk, kod: str, nazva: str, mova: str) -> None:
    """Країну названо, а довідника її місць немає (чи є не всі регіони) — сказати саме це.

    «Перевірте написання» тут посилало шукати помилку в правильній назві.
    """
    if kod not in MISTSEVI_NAZVY:
        return
    if not any(d["country"] == kod for d in dov.za_vyborom.values()):
        raise KartaError(
            f"Brak wykazu miejscowości kraju {kod}. Regiony pokaże `nysh catalog places`, "
            "zainstaluje np. `nysh catalog places 18`." if mova == "pl" else
            f"довідника місць країни {kod} не встановлено: регіони покаже `nysh catalog places`, "
            "поставить, наприклад, `nysh catalog places 18`")
    from nyshporka.catalog.places import REGIONY, installed

    stoiat = [k for k in installed() if k.startswith(f"{kod.lower()}-")]
    if stoiat:
        perelik = ", ".join(REGIONY.get(k, (k, k))[1 if mova == "pl" else 0] for k in stoiat)
        raise KartaError(
            f"Nie znaleziono „{nazva}”. Zainstalowane regiony: {perelik}. Pozostałe pokaże "
            "`nysh catalog places`." if mova == "pl" else
            f"«{nazva}» немає серед установлених довідників місць ({perelik}): перевірте "
            "написання або поставте потрібний регіон — `nysh catalog places`")


def _lyshe_chastyna(d: dict[str, Any], nazva: str, mova: str) -> None:
    """Єдиний збіг, а стоять довідники не всіх регіонів: справжнє місце може бути в решті.

    🔴 З Люблінським і Підкарпатським «Kraków, PL» мовчки ставало хутором на Люблінщині,
    і картка йшла з ним у пул (22.12.2026).
    """
    from nyshporka.catalog.places import REGIONY, installed

    kod = d["country"].lower() + "-"
    usi = [k for k in REGIONY if k.startswith(kod)]
    stoiat = [k for k in installed() if k in usi]
    if not stoiat or len(stoiat) == len(usi):
        return
    de = _varianty_vyboru([d])[0]
    raise KartaError(
        f"„{nazva}” znaleziono tylko tu: {de}. Zainstalowano {len(stoiat)} z {len(usi)} regionów, "
        "w pozostałych może być inna miejscowość o tej nazwie. Podaj klucz lub gminę albo "
        "zainstaluj resztę: `nysh catalog places --all`." if mova == "pl" else
        f"«{nazva}» знайдено лише тут: {de}. Довідники стоять для {len(stoiat)} із {len(usi)} "
        "регіонів, у решті може бути інше місце з цією назвою. Якщо це воно — подайте ключ або "
        "ґміну; якщо ні — поставте решту: `nysh catalog places --all`")


def _varianty_vyboru(kand: list[dict[str, Any]]) -> list[str]:
    """У тій самій ґміні можуть збігтися й назва, й тип. Код лишається остаточним вибором."""
    # Та сама стара назва може вести до різних сучасних назв.
    adresy = [", ".join(x for x in (d.get("kind"), d["admin"], d["top"], d["country"]) if x)
              for d in kand]
    kilkist = Counter(adresy)
    result = []
    for adres, d in zip(adresy, kand, strict=True):
        opys = f"{nazva_poselennia(d)} ({adres})"
        if kilkist[adres] > 1:
            # Це посилання з координатами у фрагменті. Клієнт не робить запитів до мапи.
            opys += f" https://www.openstreetmap.org/#map=18/{d['lat']:.5f}/{d['lng']:.5f}"
        result.append(f"{opys} {d['qid']}")
    return sorted(result)


def _za_nazvoiu(dov: Dovidnyk, nazva: str) -> list[dict[str, Any]]:
    """Усі поселення з такою назвою — і ті, що доступні лише для явного вибору."""
    return list({**dov.vybir_nazvy.get(_kliuch_vyboru(nazva), {}),
                 **_kandydaty(dov, nazva)}.values())


def _z_pidkazkoiu(d: dict[str, Any], p: str, n: int, kod: str = "") -> bool:
    """Чи підходить поселенню підказка — район, громада, область."""
    # «gmina X» і «gmina Y» можуть мати ті самі перші шість літер.
    # Для ручного вибору звіряємо підказку цілком, також без діакритики.
    if d.get("manual_only"):
        hint = _kliuch_vyboru(p)
        if kod and hint and hint == _kliuch_vyboru(d.get("kind") or ""):
            return True
        return any(hint in (part, part.removeprefix("gmina ").removeprefix("powiat "))
                   for part in map(_kliuch_vyboru, [*d["adm"].split("|"), d["obl"]]))
    de = (d["adm"] + " " + d["obl"]).translate(STARE)
    # «Сорокський р-н» довідник пише «Сороцький». Лише для місць Молдови:
    # українські підказки звіряються, як і доти.
    md = _raiony_md().get(p, "") if d["country"] == "MD" else ""
    return p[:n] in de or (bool(md) and md[:n] in de)


def _pidkazky(chastyny: Iterable[str]) -> list[str]:
    return [p for p in map(_pidkazka, chastyny) if len(p) >= 3]


def kandydaty_mistsia(dov: Dovidnyk, nazvy: Iterable[str], *, adm: Iterable[str] = (),
                      kraina: str = "") -> list[dict[str, Any]]:
    """Поселення, які можуть бути місцем із такими назвами, — переліком, без вибору.

    Для картки місця канону (#51): вирішує людина, тож кілька однойменних — кілька рядків,
    а не помилка, як у `znaity_selo`. `adm` — адміністративний ланцюг картки, сучасний чи
    давній, `kraina` — код країни. 🔴 Вони лише звужують: одиниця, якої довідник не знає
    («2-й стан», губернія), справжнього села не викидає."""
    nazvy, adm = list(nazvy), list(adm)
    # Уточнення в дужках («Піщанка (Ольгопільський повіт)») — не назва, але край каже.
    holi = [v for n in nazvy for v in _varianty(re.sub(r"\(.*?\)", "", n))[:1]]
    rows = list({d["qid"]: d for n in holi for d in _za_nazvoiu(dov, n)}.values())
    if kraina:
        rows = [d for d in rows if d["country"] == kraina] or rows
    for p in _pidkazky(adm):
        rows = [d for d in rows if _z_pidkazkoiu(d, p, 6)] or rows
    kt = _kontekst(dov, "", ", ".join([*nazvy, *adm]), "", [])
    if kt.tsentry:
        rows = ([d for d in rows if _v_poviti(d, kt.tsentry)]
                or [d for d in rows if _v_poviti(d, kt.tsentry, step=True)] or rows)
    elif kt.obl:
        rows = [d for d in rows if any(o in d["obl"] for o in kt.obl)] or rows
    # Дубль Wikidata — одне поселення двома записами: лишається той, що знає свій район.
    out: list[dict[str, Any]] = []
    for d in sorted(rows, key=osnovnyi_zapys):
        if not any(_odne([d, x]) for x in out):
            out.append(d)
    return out


def vidstan_km(d: dict[str, Any], lat: float, lng: float) -> float:
    """Від поселення довідника до точки, км."""
    return _km(d, {"lat": lat, "lng": lng})


def znaity_selo(tekst: str, *, repo: str = "", dlia_kartky: bool = False,
                mova: str = "uk") -> dict[str, Any]:
    """«Капітанка, Голованівський р-н» → одне поселення довідника.

    Можна подати ключ реєстру («p:pl-simc-0972192»), назву з країною («Dolina, PL»)
    чи уточнити назву ґміною і типом («Ślizów, Syców, osada, PL»). Для старих паків підказки — район,
    громада, область (досить кореня: «Голованівськ»). Без підказки — серед
    областей архіву справи. Двозначно чи нічого — `KartaError` з переліком
    кандидатів і їхніх районів, щоб людина могла уточнити.
    """
    dov = dovidnyk()
    if dov is None:
        raise KartaError("Brak pakietu miejscowości. Uruchom `nysh catalog update`." if mova == "pl"
                         else "паку поселень немає в каталозі — `nysh catalog update`")
    chastyny = [c.strip() for c in str(tekst or "").split(",") if c.strip()]
    if not chastyny:
        raise KartaError("Podaj miejscowość." if mova == "pl" else "не названо села")
    nazva = chastyny[0]
    if nazva.startswith("p:") and len(chastyny) == 1:
        vybrane = dov.za_vyborom.get(nazva)
        if not vybrane:
            if m := re.match(r"p:([a-z]{2})-", nazva):
                _bez_paku(dov, m[1].upper(), nazva, mova)
            raise KartaError(f"Brak klucza „{nazva}” w wykazie miejscowości." if mova == "pl"
                             else f"«{nazva}» немає в довіднику поселень")
        return {"qid": nazva, "nazva": nazva_poselennia(vybrane), "oblast": _oblast_vyboru(vybrane)}
    kand = _za_nazvoiu(dov, nazva)
    # «Dolina, PL» — явне уточнення користувача, незалежне від архіву.
    kod = ""
    if len(chastyny) > 1 and re.fullmatch("[A-Z]{2}", chastyny[-1]):
        kod = chastyny.pop()
        kand = [d for d in kand if d["country"] == kod]
    if not kand:
        _bez_paku(dov, kod, nazva, mova)
        if mova == "pl":
            raise KartaError(f"Nie znaleziono „{nazva}”. Sprawdź pisownię i podaj obecną nazwę "
                             "w mianowniku.")
        raise KartaError(f"«{nazva}» немає в довіднику поселень — перевірте написання "
                         "(сучасна назва, називний відмінок)")
    pidkazky = _pidkazky(chastyny[1:])
    if pidkazky:
        def _z_koreniamy(rows: list[dict[str, Any]], n: int) -> list[dict[str, Any]]:
            return [d for d in rows
                    if all(_z_pidkazkoiu(d, p, n, kod) for p in pidkazky)]

        # Шість літер зводять українську й російську форму району («Голованівськ» і
        # «Голованевский» паку). 🔴 Але вони ж зливали сусідні райони з тим самим
        # початком: «корост» — і Коростишівський, і Коростенський, тож Слобідку
        # Коростишівського району назвати було неможливо (19.11.2026). Двозначно —
        # звужуємо довшим коренем підказки, доки лишається хоч один кандидат.
        kand = _z_koreniamy(kand, 6)
        n = 7
        while len(kand) > 1 and not _odne(kand) and n <= max(map(len, pidkazky)):
            vuzhche = _z_koreniamy(kand, n)
            if not vuzhche:
                break
            kand, n = vuzhche, n + 1
    else:
        obl = oblasti_arkhivu(repo) if repo else ()
        v = [d for d in kand if any(o in d["obl"] for o in obl)]
        kand = v or kand
    if len(kand) > 1 and _odne(kand):
        kand = kand[:1]
    if len(kand) != 1:
        if not kand:
            raise KartaError(f"Brak miejscowości „{nazva}” spełniającej podane kryteria."
                             if mova == "pl" else f"«{nazva}» з такою підказкою не знайдено")
        if any(d.get("manual_only") for d in kand):
            opysy = _varianty_vyboru(kand)
            if mova == "pl":
                raise KartaError(f"„{nazva}” — kilka miejscowości o tej nazwie ({len(opysy)}). "
                                 + "; ".join(opysy[:8])
                                 + ". Podaj gminę, rodzaj miejscowości i kraj lub klucz p:…")
            raise KartaError(f"«{nazva}» — кілька однойменних ({len(opysy)}): "
                             + "; ".join(opysy[:8])
                             + ". Уточніть місце, тип і країну або вкажіть ключ p:…")
        perelik = "; ".join(sorted({_z_raionom(d) for d in kand})[:8])
        if mova == "pl":
            raise KartaError(f"„{nazva}” — kilka miejscowości o tej nazwie. {perelik}. "
                             f"Podaj rejon, np. „{nazva}, <rejon>”.")
        raise KartaError(f"«{nazva}» — кілька однойменних: {perelik}. Додайте район: "
                         f"«{nazva}, <район> р-н»")
    d = kand[0]
    # У клієнті немає ручних назв сервера. Єдиний збіг (як Kazimierka)
    # може бути також історичною назвою українського села.
    if dlia_kartky and d.get("manual_only") and not (kod or pidkazky):
        if mova == "pl":
            raise KartaError(f"Podaj kraj, np. „{nazva}, {d['country']}”, lub jednostkę administracyjną.")
        raise KartaError(f"Уточніть країну для картки: «{nazva}, {d['country']}» "
                         "або вкажіть адміністративну одиницю")
    if dlia_kartky and d.get("manual_only") and not pidkazky:
        _lyshe_chastyna(d, nazva, mova)
    return {"qid": d["qid"], "nazva": nazva_poselennia(d), "oblast": _oblast_vyboru(d)}
