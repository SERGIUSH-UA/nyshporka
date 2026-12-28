"""Нормалізація церковнослов'янських імен — щоб «Іоаннъ» і «Иван» були однією особою.

`utils.translit.normalize_archival` вирівнює писемності й діакритику, але не
знає, що Ѳеодоръ = Федор, а Онисимъ = Анисим. Для зводу осіб це критично: у
метриках одну людину пишуть канонічною церковною формою в одному акті й
побутовою в іншому, а по батькові взагалі коливається (Онисимовъ / Анисимовъ).

Мапа свідомо неповна — тільки форми, що реально трапляються в подільських
метриках XVIII–XIX ст. Невідоме ім'я просто лишається нормалізованим рядком,
а не зникає.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from nyshporka.utils.translit import normalize_archival

# канонічна форма → варіанти, які до неї зводяться
_ALIASES: dict[str, tuple[str, ...]] = {
    "иван": ("иоанн", "ивань", "иван", "ян", "jan", "joannes", "ioannes"),
    "федор": ("феодор", "фёдор", "теодор", "todor", "theodor", "федир", "theodorus"),
    "иосиф": ("осип", "йосип", "josef", "jozef"),
    "григорий": ("григорей", "григор", "hryhorij", "grzegorz", "гринь", "гриць",
                 "gregorius", "hryć"),
    "василий": ("василей", "васил", "bazyli", "basilius"),
    "дмитрий": ("димитрий", "дмитро", "дмитр", "demetrius"),
    "анисим": ("онисим", "анисим", "онисимь"),
    "афанасий": ("афанасей", "опанас", "панас"),
    "евдокия": ("евдокея", "явдоха", "овдотья", "авдотья", "евдоха", "eudoxia"),
    "екатерина": ("катерина", "катарина", "katarzyna", "кася", "catharina"),
    "елена": ("олена", "helena", "гелена"),
    "ксения": ("оксана", "аксиния", "аксинья"),
    "мария": ("марья", "маря", "marianna", "марианна"),
    "матфей": ("матвей", "матфий", "мацей", "maciej", "матвій", "matthaeus",
               "mathaeus", "matheus", "mateusz"),
    "михаил": ("михайло", "михал", "michal", "michael", "michaël"),
    "николай": ("никола", "мыкола", "микола", "nicolaus"),
    "павел": ("павло", "pawel"),
    "петр": ("петро", "piotr", "petrus"),
    "стефан": ("степан", "szczepan", "stefan", "stephanus"),
    "татьяна": ("татиана", "тетяна", "tatianna"),
    "ульяна": ("иулиания", "юлиания", "улиана", "юлия"),
    "яков": ("иаков", "якiв", "jakub"),
    "андрей": ("андрий", "андрiй"),
    "александр": ("алексадр", "олександр"),
    "алексей": ("алексий", "олексий", "олекса", "alexius"),
    "антон": ("антоний", "антин"),
    "гавриил": ("гаврило", "гавриил", "гаврил"),
    "даниил": ("данило", "данил"),
    "евгений": ("евгеней", "евген"),
    "ефрем": ("эфрем", "охрим"),
    "илья": ("илия", "илля", "ілько", "elias"),
    "константин": ("костантин", "кость"),
    "лука": ("лукиан", "лукьян", "lucas"),
    "никифор": ("ныкифор", "нечипор"),
    "онуфрий": ("онуфрей", "онопрій", "оноприй"),
    "прокоп": ("прокопий", "прокофий", "прокип", "procopius"),
    "роман": (),
    "савва": ("сава", "савва"),
    "семен": ("симеон", "симон"),
    "сильвестр": ("селивестр",),
    "тимофей": ("тимофий", "тимош"),
    "фома": ("хома",),
    "харитон": ("харытон",),
    "анна": ("ганна", "гана"),
    "агафья": ("агафия", "агапия"),
    "анастасия": ("настасия", "настя"),
    "варвара": ("варка",),
    "вера": ("вира",),
    "domicela": ("домицела", "домицеля"),
    "феодосий": ("феодосей", "тодос"),
    "параскева": ("параска", "прасковья", "параскевия", "параня", "parasceva",
                 "parascevia"),
    "пелагея": ("пелагия", "палажка"),
    "софия": ("софья", "зофия", "sophia"),
    "наталия": ("наталья", "наталка"),
    "иустин": ("устин", "юстин"),
    "викторья": ("виктория", "викторiя"),
    # Галицькі пестливі й латинські форми запису (метрики римо- й греко-
    # католицьких парафій): «Georgius» у латинському акті — це «Юрко» у запиті.
    "георгий": ("юрий", "юрко", "georgius", "jurko", "jerzy"),
    "феодосия": ("теодозия", "феся", "theodosia"),
    "пантелеймон": ("пантелеймонъ", "пантелимон", "пантелей", "pantaleon", "pantelemon",
                    "panteleimon"),
    "иоаким": ("яким", "аким", "joachim", "joachimus", "joakim"),
    "кирилл": ("кирило", "кирил", "cyrillus", "cyryl"),
    "игнатий": ("ігнатій", "гнат", "игнат", "ignatius", "ignacy"),
    "захария": ("захарий", "захар", "zacharias"),
    "исидор": ("сидір", "сидор", "isidorus", "izydor"),
    "корнилий": ("корній", "корнилій", "cornelius", "korneli"),
    "евстафий": ("євстахій", "евстахий", "остап", "eustachius", "eustachy"),
    "иеремия": ("ярема", "єремія", "jeremias", "jeremiasz"),
    "феврония": ("февронія", "хівря", "febronia", "fevronia"),
    "розалия": ("розалія", "rosalia", "rozalia"),
    "ева": ("єва", "eva", "ewa"),
    # Єврейські імена, як їх пишуть рабинатські книги. Лише написання ОДНОГО імені:
    # «Гершон» — окреме ім'я й сюди не входить, «Лейб» не зводиться з «Лев», а
    # радянські заміни (Гирш → Григорій) — у побутовому шарі нижче.
    "моисей": ("мойсей", "мойше", "мовша", "мошко", "мошка"),
    "гирш": ("герш", "гершко"),
    "исаак": ("ицхок", "ицко", "айзик"),
    "авраам": ("абрам", "аврум"),
    "соломон": ("шлема", "шлойма"),
    "лейб": ("лейба", "лейбуш"),
    "ревекка": ("ревека", "ривка"),
}

# Ключі й значення тримаємо ВЖЕ нормалізованими: пошук іде по виходу
# normalize_archival (латиниця), і кирилична форма в мапі просто ніколи б не
# збіглася — саме на цьому звід спершу розводив «Онисимовъ» і «Анисимовъ»
# у двох різних людей, а за ними розпадався і двір.
_TO_CANON: dict[str, str] = {}
for _canon, _vars in _ALIASES.items():
    _c = normalize_archival(_canon)
    _TO_CANON[_c] = _c
    for _v in _vars:
        _TO_CANON[normalize_archival(_v)] = _c

# Суфікси теж у латиниці — рядок сюди приходить уже після normalize_archival.
_PATR_SUFFIX = re.compile(r"(ovic|evic|ovna|evna|icna|ova|eva|ina|ov|ev|in|a)$")
# Хвостові -i/-e лишаються від «-ієвъ»/«-ьевъ»: afanasiev→afanasi, afanasev→afanas.
# Без цього зрізу дві законні форми одного по батькові не сходяться.
_PATR_TAIL = re.compile(r"[ie]+$")


_GIVEN_MEMO: dict[str, str] = {}
_PATR_MEMO: dict[str, str] = {}


def norm_given(value: str | None) -> str:
    """Канонічна форма особового імені; невідоме — просто нормалізований рядок.

    Пам'ять на токен: канал якорів нормалізує мільйони токенів за один прохід
    справи, і саме тут ішло 20 із 27 с пошуку (замір 08.09).
    """
    key = value or ""
    got = _GIVEN_MEMO.get(key)
    if got is None:
        n = normalize_archival(key)
        got = _TO_CANON.get(n, n)
        if len(_GIVEN_MEMO) < 300_000:
            _GIVEN_MEMO[key] = got
    return got


def _norm_patronymic_raw(value: str | None) -> str:
    """«Онисимовъ» / «Анисимовна» → 'anisim'; «Аѳанасіевъ» / «Афанасьевъ» → 'afanas'.

    Стать по батькові свідомо не розрізняємо: вона й так відома з ролі, а
    об'єднана основа дає збіг чоловічої й жіночої форм одного роду.
    """
    n = normalize_archival(value or "")
    if not n:
        return ""
    base = _PATR_SUFFIX.sub("", n) or n
    base = _PATR_TAIL.sub("", base) or base
    return _TO_CANON.get(base, base)


def norm_surname(value: str | None) -> str:
    """Прізвище: тільки писемність і діакритика — форми не канонізуємо,
    бо «Гончаръ» і «Ганчаръ» можуть бути різними родами; їх зближує fuzzy."""
    return normalize_archival(value or "")


# ── те саме гніздо, але прочитане для ПОШУКУ ─────────────────────────────────
#
# 🔴 Зворотний бік `_TO_CANON`, і це інша задача, а не та сама навиворіт.
# Зводу осіб треба ОДНА канонічна форма, щоб дві згадки злились в одну людину.
# Пошукові — навпаки, УСІ написання гнізда: у документі стоїть якесь одне, а
# людина набрала інше, і жодна з форм не привілейована.
#
# Доти обидві потреби обслуговував самий `_TO_CANON`, тобто пошук довідника не
# бачив узагалі (звіт користувача 05.09.2026). Ціна названа заміром на живому
# rapidfuzz: «Явдоха» проти «Євдокія» дає 61.5 при порозі 80, «Осип» проти
# «Іосиф» — 66.7, «Оксана» проти «Ксенія» — 66.7. Тобто це не «трохи нижче
# порога», а мовчазний нуль, який читається як відповідь.
#
# ⚠ І навпаки: «Ганна» проти «Анна» дає 88.9, тобто fuzzy бере цю пару й без
# довідника. Приклад із неї — поганий приймач: він проходив би й до правки.
_NEST: dict[str, tuple[str, ...]] = {}
for _cn in _ALIASES:
    _cc = normalize_archival(_cn)
    _forms = {_cc} | {normalize_archival(_v) for _v in _ALIASES[_cn]}
    _NEST[_cc] = tuple(sorted(f for f in _forms if f))


def expand_given(value: str | None) -> list[str]:
    """Усі написання гнізда, до якого належить ім'я; невідоме — саме воно."""
    n = normalize_archival(value or "")
    if not n:
        return []
    return list(_NEST.get(_TO_CANON.get(n, n), (n,)))


def _stem(form: str) -> str:
    return form.rstrip("aeiou") or form


#: Основа імені без кінцевих голосних → основи всього гнізда: «matv» → «matf», «matv».
_PATR_NEST: dict[str, tuple[str, ...]] = {}
for _forms_all in _NEST.values():
    _stems = tuple(sorted({_stem(_f) for _f in _forms_all if len(_stem(_f)) >= 3}))
    for _s in _stems:
        _PATR_NEST[_s] = tuple(sorted({*_PATR_NEST.get(_s, ()), *_stems}))


#: «-івна» й «-ич» — форми сучасної картки канону: «Матвіївна», «Никитич».
_PATR_MODERN = re.compile(r"(?<!ov)(?<!ev)(ivna|ic)$")


def search_patronymic(value: str | None) -> str:
    """Основа по батькові для ПОШУКУ: як `norm_patronymic`, і «-івна», «-ич» теж.

    🔴 `norm_patronymic` лишає від «Матвіївна» `matviivn`, а від «Матвѣева» з книги
    — `matv`: жінка, записана в каноні українською, збігу не давала (22.12.2026).
    Саму `norm_patronymic` не змінено: на ній стоять уже зведені особи.
    """
    n = normalize_archival(value or "")
    base = _PATR_MODERN.sub("", n)
    if base == n or not base or n.endswith(("ovic", "evic")):
        return norm_patronymic(value)
    base = _PATR_TAIL.sub("", base) or base
    return _TO_CANON.get(base, base)


def expand_patronymic(value: str | None) -> list[str]:
    """Основи по батькові від усіх написань імені батька: «Матвіївна» → matv, matf.

    У документі стоїть одне написання, у картці інше («Матѳеева», «Матвѣева»).
    """
    base = search_patronymic(value)
    if not base:
        return []
    out = [base, *_PATR_NEST.get(_stem(base), ())]
    # «Яківна», «Левівна»: «-ів» тут належить імені, а не суфіксові.
    whole = re.sub(r"(na|ic)$", "", normalize_archival(value or ""))
    out += _PATR_NEST.get(_stem(whole), ())
    return list(dict.fromkeys(out))


def known_given(value: str | None) -> bool:
    """Чи є ім'я в довіднику гнізд (після нормалізації)."""
    n = normalize_archival(value or "")
    return bool(n) and _TO_CANON.get(n, n) in _NEST


# ── шар побутових імен ───────────────────────────────────────────────────────
#
# 🔴 Це НЕ варіанти написання, і два шари плутати не можна. `_ALIASES` зводить
# ОДНЕ ім'я, записане по-різному («Явдоха» = «Євдокія»). Тут стоять РІЗНІ
# імена, які носила та сама людина: хрестильне за святцями й побутове, яким її
# звали й записували далі. Васса й Анна — дві різні святі (замір: 44.4), і
# жодна фонетика їх не зблизить; зв'язок тут біографічний, а не орфографічний.
#
# 🔴 Саме тому шар вимкнений за замовчуванням. На чужому матеріалі він злипає
# двох різних жінок, а хибний позитив коштує дорожче за пропущений: пропущене
# шукають далі, а зліплене вважають знайденим і закривають напрям.
#
# ⚠ Таблиця свідомо мала: сюди йде лише те, що трапляється в документах (бачене
# самими або повідомлене дослідниками), а не зведене зі святців. Своє додається накладкою простору — тим самим механізмом,
# що й `archives.yaml`.
_FOLK_BUILTIN: dict[str, tuple[str, ...]] = {
    # Метрика народження називає Вассу, всі пізніші документи того самого села —
    # Анну (звіт користувача, Сквирський повіт, 1873-1892).
    "васса": ("анна",),
    # Радянські заміни єврейських імен: у пізніх документах людина стоїть під іншим
    # іменем, ніж у рабинатській книзі. Зв'язок доводить документ з обома формами.
    "гиля": ("илья",),
    "гилель": ("илья",),
    "бася": ("берта",),
    "гирш": ("григорий",),
}

#: Ім'я файлу накладки в конфігу простору. Формат — `васса: [анна]`.
WORKSPACE_FOLK = "folk_names.yaml"

#: Пари за накладкою: (шлях, mtime) → пари. Ключ — файл, а не процес: демон
#: один на Майстерню, і накладка проєкту А не мусить діяти в проєкті Б.
_folk_pairs: dict[tuple[str, int], dict[str, tuple[str, ...]]] = {}


def _folk_path() -> Path | None:
    try:
        from nyshporka.core.workspace import workspace
        return workspace().config / WORKSPACE_FOLK
    except Exception:  # простір ще не визначено — це не привід падати
        return None


def _folk_key(path: Path | None) -> tuple[str, int]:
    if path is None:
        return ("", 0)
    try:
        return (str(path), path.stat().st_mtime_ns)
    except OSError:
        return (str(path), 0)


def _folk_overlay(path: Path | None) -> dict[str, Any]:
    """Пари з простору. Простору чи файла немає — порожньо, і це не помилка."""
    if path is None or not path.is_file():
        return {}
    try:
        import yaml
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return {}


def folk_pairs(*, refresh: bool = False) -> dict[str, tuple[str, ...]]:
    """Побутові пари: вбудовані плюс накладка простору, обидва боки симетрично.

    🔴 Симетрія будується тут, а не покладається на автора таблиці. Пара, задана
    в один бік, працювала б лише при запиті з того боку — тобто «Васса» шукала б
    Анну, а «Анна» Вассу ні, і людина діставала б різні відповіді на те саме
    питання залежно від того, з якого документа почала.
    """
    path = _folk_path()
    key_ = _folk_key(path)
    if key_ in _folk_pairs and not refresh:
        return _folk_pairs[key_]
    raw: dict[str, list[str]] = {k: list(v) for k, v in _FOLK_BUILTIN.items()}
    for key, val in (_folk_overlay(path) or {}).items():
        vals = [val] if isinstance(val, str) else list(val or [])
        raw.setdefault(str(key), []).extend(str(v) for v in vals)
    sym: dict[str, set[str]] = {}
    for key, vals in raw.items():
        nk = normalize_archival(key)
        for v in vals:
            nv = normalize_archival(v)
            if not nk or not nv or nk == nv:
                continue
            sym.setdefault(nk, set()).add(nv)
            sym.setdefault(nv, set()).add(nk)
    pairs = {k: tuple(sorted(v)) for k, v in sym.items()}
    _folk_pairs[key_] = pairs
    return pairs


def expand_folk(value: str | None) -> list[str]:
    """Побутові двійники імені. Порожньо — значить пари не записано."""
    n = normalize_archival(value or "")
    if not n:
        return []
    out: list[str] = []
    for twin in folk_pairs().get(n, ()):
        out += expand_given(twin)
    return out


#: Звідки взявся стем: набране людиною, гніздо написань, побутовий двійник,
#: написання прізвища з профілю простору.
ORIGIN_QUERY = "q"
ORIGIN_GIVEN = "given"
ORIGIN_FOLK = "folk"
ORIGIN_PROFILE = "profile"


#: Гнізда, чиї короткі форми стоять на початку чужих прізвищ: «Мошко» — у «Московский» і
#: «Москва», «Герш» — у «Гершон». Додана довідником форма тут збігається лише цілим словом.
_KOROTKI = [tuple(normalize_archival(f) for f in (k, *_ALIASES[k]))
            for k in ("моисей", "гирш", "исаак", "авраам", "соломон", "лейб", "ревекка")]
_LYSHE_SLOVOM = frozenset(f for hnizdo in _KOROTKI for f in hnizdo)
#: Форма → основи всіх коротких форм її гнізда: для «Мошко» — і «Мовша», і «Моисей».
_OSNOVY_HNIZDA = {f: tuple(sorted({_stem(x) for x in hnizdo})) for hnizdo in _KOROTKI for f in hnizdo}
#: Що може стояти після основи короткої форми: відмінок, присвійна форма, по батькові —
#: Мошка, Мошкомъ, Мовшевой, Моисеемъ, Мошкова, Гершковичъ, Моисеевна.
_VIDMINOK = re.compile(
    r"[aeiou]?|[aeiou]{0,2}[mj]|[aeo]i|e[aeiu]|[eo]i?u|[eo]iu|e?[eo]v(?:[aeiou]|oi|oiu|om|ym|ic[aeiou]?|icem|n[aeiou]|noi)?|k[aou]?")


def fits_nest(norm: str, stem: str) -> bool:
    """Чи слово — та сама форма імені, а не прізвище, що з неї починається (#71).

    Відкидається лише слово, що починається з основи якоїсь форми гнізда й має чужий хвіст:
    «Московский» для «Мошко», «Гершон» для «Гершко». Слово з іншою основою («Ицхакъ» для
    «Ицко») судить звичайний поріг схожості — крім форм на чотири літери: там зайва літера
    вже інше слово («Герус» для «Герш», але «Hersz» — те саме). Складений запис («Мошко-Лейба», «Шаргородскій Мошко»)
    годиться, коли годиться одне з його слів."""
    if stem not in _LYSHE_SLOVOM or norm == stem:
        return True
    slova = re.split(r"[^a-z0-9]+", norm)
    svoi = [(w, o) for w in slova for o in _OSNOVY_HNIZDA[stem] if w.startswith(o)]
    if not svoi:
        return len(stem) > 4 or any(len(w) == len(stem) for w in slova)
    return any(_VIDMINOK.fullmatch(w[len(o):]) for w, o in svoi)


def is_name_surname(word: str | None) -> bool:
    """Чи слово — форма імені, що буває й прізвищем: Мошко, Моисей, Абрам, Лейба."""
    return normalize_archival(word or "") in _LYSHE_SLOVOM


def add_stems(stems: list[str], origin: dict[str, str], extra: list[str],
              why: str) -> tuple[list[str], dict[str, str]]:
    """Дописати стеми з іншого джерела, не чіпаючи вже набраних.

    ⚠ Набране людиною ніколи не витісняється й не перепідписується: якщо те
    саме написання прийшло з двох джерел, лишається перше — інакше хіт по
    набраному раптом починав би звітувати, що знайшовся «з профілю».
    """
    out, org = list(stems), dict(origin)
    for s in extra:
        if len(s) >= 3 and s not in org:
            out.append(s)
            org[s] = why
    return out, org


def expand_stems(stems: list[str], *, given: bool = True, folk: bool = False,
                 ) -> tuple[list[str], dict[str, str]]:
    """Стеми запиту + написання їхніх гнізд, і звідки кожен узявся.

    🔴 Розширюється ЗАПИТ, а не нормалізація індексу. Індекс на диску вже
    збудований виходом `normalize_archival`; підміна цієї функції означала б
    перебудову всіх індексів і зсув порогів, каліброваних замірами. Тут же
    ціна — кілька зайвих стемів на запит, а індекс лишається той самий.

    ⚠ Набране людиною йде ПЕРШИМ і ніколи не витісняється. Додане лише
    дописується в хвіст, тож наявні хіти зсунутись не можуть — вони знайдені
    тими самими стемами, що й до правки.
    """
    out: list[str] = []
    origin: dict[str, str] = {}

    def add(stem: str, why: str) -> None:
        if len(stem) < 3 or stem in origin:
            return
        out.append(stem)
        origin[stem] = why

    for s in stems:
        add(s, ORIGIN_QUERY)
    if given:
        # 🔴 Лише ВІДОМІ імена. Невідоме слово `expand_given` віддає «як є»,
        # але після повторної нормалізації, а вона не тотожна: «krzesovskii»
        # → «kresovskii», і прізвище губило саме ту літеру, що відрізняє його
        # від сусіднього роду, — 158 тис. хітів на «Кресовскій» під ярликом
        # «довідник імен» (перевірка на живому пошуку 08.09).
        for s in list(out):
            if not known_given(s):
                continue
            for form in expand_given(s):
                add(form, ORIGIN_GIVEN)
    if folk:
        for s in [x for x in out if origin[x] != ORIGIN_FOLK]:
            for form in expand_folk(s):
                add(form, ORIGIN_FOLK)
    return out, origin


def split_name(full: str) -> tuple[str, str, str]:
    """Груба розбивка сирого рядка «Стефанъ Онисимовъ Ревега» → (ім'я, по батькові, прізвище).

    Страховка на випадок, коли агент не заповнив окремі поля. Свідомо
    консервативна: два токени — це ім'я+по батькові без прізвища (найчастіший
    випадок для жінок), а не ім'я+прізвище.
    """
    toks = [t for t in re.split(r"\s+", (full or "").strip()) if t]
    if not toks:
        return "", "", ""
    if len(toks) == 1:
        return toks[0], "", ""
    if len(toks) == 2:
        return toks[0], toks[1], ""
    return toks[0], toks[1], " ".join(toks[2:])


def norm_patronymic(value: str | None) -> str:
    """Те саме, що `_norm_patronymic_raw`, з пам'яттю на токен (див. `norm_given`)."""
    key = value or ""
    got = _PATR_MEMO.get(key)
    if got is None:
        got = _norm_patronymic_raw(key)
        if len(_PATR_MEMO) < 300_000:
            _PATR_MEMO[key] = got
    return got
