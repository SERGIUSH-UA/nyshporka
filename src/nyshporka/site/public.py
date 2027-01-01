"""🔓 Відкрита версія сайту: роду без живих.

Приватна збірка показує живих із датами до десятиліття. Відкрита — окрема,
де прихованих немає взагалі:

* їхніх сторінок, рядків у покажчиках, імен у дереві й на мапі немає
  (`render.build(hidden=…)`);
* посилання на них у чужих сторінках стають «_приватна особа_»;
* рядок, що й далі називає прихованого (ID у тексті, повне ім'я), викидається
  цілком: у рукописних текстах пишуть «[[ID]] **Ім'я**», і заміна одного
  посилання лишила б ім'я поруч.

🔴 Приймач — не лічильник викинутих рядків, а `guard_site()` по ГОТОВОМУ сайту.

Хто прихований: `private: true`, помер від `died_after`, без дати смерті й
народився від `born_after`, без жодного року — за родиною, плюс поіменно
`extra_hide`; `extra_show` повертає історичних осіб без дат.
"""
from __future__ import annotations

import contextlib
import html
import json
import re
from collections.abc import Iterable
from math import inf
from pathlib import Path

from nyshporka.canon.check import Span, span_of
from nyshporka.models import Family, Person, kin
from nyshporka.models.fact import AFTER_DEATH, CHILDHOOD
from nyshporka.site.config import SiteConfig

#: «Приватна», а не «жива»: прихованим буває й той, про кого нічого не відомо.
LIVING = "_приватна особа_"

#: Межа слова для кирилиці й латинки (`\b` у Python не знає кириличних літер
#: у всіх режимах однаково).
BOUNDARY = r"(?<![0-9A-Za-zА-Яа-яЇїІіЄєҐґЀ-ӿ])"


_APOSTROPHES = str.maketrans({"\u2019": "'", "\u02bc": "'", "`": "'", "\u00b4": "'",
                              "\u2018": "'"})
_MARKUP = re.compile(r"<[^>]+>|\*\*|__|(?<!\w)[*_](?!\s)|(?<!\s)[*_](?!\w)|\[|\]\([^)]*\)")


def normalize(text: str) -> str:
    """Текст для пошуку імен: без HTML і markdown-розмітки, з одним апострофом.

    🪤 Ім'я, яке людина бачить однаково, у файлі буває різним: `**Оксана**
    Тестова`, `[Оксана](…) Тестова`, `Мар&#39;яна`, «Мар’яна». Порівнювати треба
    те, що побачить читач, а не байти.
    """
    text = html.unescape(text).translate(_APOSTROPHES)
    text = _MARKUP.sub("", text)
    return re.sub(r"\s+", " ", text)


def _probe(form: str, shown: dict[str, str]) -> str:
    """Проба на форму прихованого, що не спрацьовує всередині імені опублікованого.

    🪤 «Іван Коваль» — початок «Іван Ковальчук» (#103). Межа слова після форми
    прибрала б і це, і дописані закінчення («Іван Бондар» → «Іван Бондаря»), а для
    тезок основи вимкнені, тож відмінок не ловив би вже ніхто. Тому винятком є
    лише ціле ім'я опублікованого на цьому самому місці, а не будь-яке
    продовження слова.
    """
    rx = re.escape(form)
    skip = ""
    low = form.lower()
    for name, name_low in shown.items():
        if low not in name_low or low == name_low:
            continue
        for m in re.finditer(BOUNDARY + rx, name, re.IGNORECASE):
            before = f"(?<={BOUNDARY}{re.escape(name[:m.start()])})" if m.start() else ""
            skip += rf"(?!{before}{re.escape(name[m.start():])}(?!\w))"
    return skip + rx


class Scrubber:
    """Чи згадує текст когось із прихованих — за дослівними формами імен.

    `shown` — імена опублікованих (`shown_names`): форма прихованого всередині
    такого імені згадкою не є."""

    def __init__(self, probes: dict[str, list[str]] | None = None,
                 shown: Iterable[str] = ()) -> None:
        names = {n: n.lower() for n in map(normalize, shown) if n}
        parts = [_probe(normalize(text), names) for values in (probes or {}).values()
                 for text in values if text]
        self._re = (re.compile(BOUNDARY + "(?:" + "|".join(parts) + ")", re.IGNORECASE)
                    if parts else None)

    def hits(self, text: str | None) -> bool:
        return self.first(text) is not None

    def first(self, text: str | None) -> str | None:
        m = self._re.search(normalize(text)) if (text and self._re) else None
        return m.group(0) if m else None


class NameGuard:
    """Дослівні форми плюс основи «ім'я … прізвище».

    🪤 Дослівна форма не бачить відмінка: «…і Марію Коваль» при формі «Марія
    Коваль». Тому ще й основа імені + основа прізвища (між ними дозволене по
    батькові). Основа, під яку підпадає ім'я ОПУБЛІКОВАНОЇ особи, пробою не
    стає — це тезка, такі видно в `ambiguous`.
    """

    def __init__(self, literal: dict[str, list[str]], stems: re.Pattern[str] | None,
                 shown: Iterable[str] = ()) -> None:
        self._literal = Scrubber(literal, shown)
        self._stems = stems

    def first(self, text: str | None) -> str | None:
        if not text:
            return None
        hit = self._literal.first(text)
        if hit:
            return hit
        m = self._stems.search(normalize(text)) if self._stems else None
        return m.group(0) if m else None

    def hits(self, text: str | None) -> bool:
        return self.first(text) is not None


def _stem(word: str) -> str:
    word = word.strip()
    return word[:-1] if len(word) <= 5 else word[:-2]


def stem_probes(persons: list[Person], hidden: set[str]) -> tuple[re.Pattern[str] | None, list[str]]:
    """Одна скомпільована альтернатива основ «ім'я … прізвище» + перелік тезок."""
    shown_forms = [n.form for p in persons if p.id not in hidden for n in p.names if n.form]
    parts: list[str] = []
    ambiguous: list[str] = []
    for p in persons:
        if p.id not in hidden:
            continue
        for n in p.names:
            if not (n.given and n.surname) or len(n.given.strip()) < 3 or len(n.surname.strip()) < 4:
                continue
            given = re.escape(_stem(normalize(n.given)))
            surname = re.escape(_stem(normalize(n.surname)))
            # Лише «Ім'я [по батькові] Прізвище». Зворотний порядок основами
            # ловив «(родина) <Прізвище>-их» із заголовка + ім'я опублікованої особи;
            # його покриває дослівна форма в `literal_probes`.
            part = given + r"\w*\s+(?:\w+\s+)?" + surname + r"\w*"
            if any(re.compile(BOUNDARY + part, re.IGNORECASE).search(normalize(f))
                   for f in shown_forms):
                ambiguous.append(f"{n.given} {n.surname}")
                continue
            parts.append(part)
    rx = (re.compile(BOUNDARY + "(?:" + "|".join(dict.fromkeys(parts)) + ")", re.IGNORECASE)
          if parts else None)
    return rx, sorted(set(ambiguous))


def literal_probes(persons: list[Person], hidden: set[str]) -> tuple[dict[str, list[str]], list[str]]:
    """Повні форми імен прихованих (з пробілом) — без тих, що є в опублікованих.

    Саме прізвище пробою не стає: воно стоїть на кожній сторінці роду. Форма,
    ТАК САМО записана в опублікованої особи, — тезка, і пробою бути не може:
    інакше скрабер вирізав би її власну сторінку аж до заголовка.
    """
    shown = {n.form.strip() for p in persons if p.id not in hidden for n in p.names if n.form}
    probes: dict[str, list[str]] = {}
    ambiguous: set[str] = set()
    for p in persons:
        if p.id not in hidden:
            continue
        forms = [n.form for n in p.names if n.form and " " in n.form.strip()]
        # «Прізвище Ім'я» — лише коли ім'я справжнє (з великої): «жена», «сын»
        # у картці — опис, а не ім'я, і проба з ним ловила б чужі рядки.
        forms += [f"{n.surname} {n.given}" for n in p.names
                  if n.given and n.surname and n.given[:1].isupper()]
        ambiguous.update(f for f in forms if f.strip() in shown)
        probes[p.id] = list(dict.fromkeys(f for f in forms if f.strip() not in shown))
    return probes, sorted(ambiguous)


def shown_names(persons: list[Person], hidden: set[str]) -> list[str]:
    """Імена опублікованих у тих самих видах, у яких шукають прихованих:
    форма, «Ім'я Прізвище» і «Прізвище Ім'я»."""
    out: dict[str, None] = {}
    for p in persons:
        if p.id in hidden:
            continue
        for n in p.names:
            if n.form:
                out[n.form.strip()] = None
            if n.given and n.surname:
                out[f"{n.given} {n.surname}"] = None
                out[f"{n.surname} {n.given}"] = None
    return list(out)


def _span(p: Person, kind: str) -> Span | None:
    return next((s for f in p.facts if f.type == kind and (s := span_of(f.date))), None)


def _since(s: Span | None, year: int) -> bool | None:
    """Чи подія могла статись від `year` — за найпізнішим роком дати.

    `None` — дата цього не вирішує: її немає або «після» раніше за `year`.
    """
    if s is None or (s.hi is None and s.year < year):
        return None
    return (s.hi or s.year) >= year


def hidden_ids(persons: list[Person], cfg: SiteConfig,
               lived_from: dict[str, int | None] | None = None,
               families: list[Family] | None = None) -> set[str]:
    """Кого на відкритому сайті немає.

    * `private: true`;
    * помер від `died_after` — у нього найближчі живі;
    * без дати смерті й народився від `born_after`;
    * рік дати — найпізніший можливий: «між 1900 і 1990» — 1990; «після» раніше
      за поріг нічого не вирішує, як і відсутня дата;
    * без жодного власного року — вирішує РОДИНА: батько чи мати від
      `born_after − 20`, чоловік/дружина серед прихованих, дитина від
      `born_after + 25` → прихований. 🪤 Оцінка життя з індексу тут бреше на
      десятиліття, тож вона лише останній засіб: коли родина мовчить —
      найраніший факт (доросла роль: мінус 15 років) і оцінка життя; не знає
      ніхто — прихований.
    """
    lived_from = lived_from or {}
    fams = {f.id: f for f in (families or [])}
    by_id = {p.id: p for p in persons}
    # Шлюб буває записаний лише в картці родини, без `spouse_families` особи.
    spouse_of: dict[str, list[str]] = {}
    for f in families or []:
        for x in (f.husband, f.wife):
            if x:
                spouse_of.setdefault(x, []).append(f.id)
    show = set(cfg.extra_show)
    out = set(cfg.extra_hide) - show

    def born(p: Person) -> Span | None:
        return _span(p, "birth") or _span(p, "baptism")

    undated: list[Person] = []
    for p in persons:
        if p.id in show:
            continue
        if p.private:
            out.add(p.id)
            continue
        # Поховання, кремація чи спадкова справа без запису смерті — та сама
        # смерть: недавня означає живих найближчих, як і `died_after`. Береться
        # найраніша: вона найближча до самої смерті.
        ended = min((s for k in AFTER_DEATH if (s := _span(p, k))), default=None,
                    key=lambda s: inf if s.hi is None else s.hi)
        decided = next((d for d in (_since(_span(p, "death"), cfg.died_after),
                                    _since(ended, cfg.died_after),
                                    _since(born(p), cfg.born_after)) if d is not None), None)
        if decided is None:
            undated.append(p)
        elif decided:
            out.add(p.id)

    def near_living(p: Person) -> bool:
        # Нерідні батьки теж (#43): живий вітчим чи опікун робить пасинка
        # «близьким до живих» так само, як рідний батько.
        for fid in kin.parent_families(p):
            fam = fams.get(fid)
            for par in (fam.husband, fam.wife) if fam else ():
                if par and (par in out or _since(born(by_id[par]), cfg.born_after - 20)
                            if par in by_id else False):
                    return True
        for sf in dict.fromkeys([*p.spouse_families, *spouse_of.get(p.id, ())]):
            fm = fams.get(sf)
            for sp in (fm.husband, fm.wife) if fm else ():
                if sp and sp != p.id and (sp in out or _since(born(by_id[sp]), cfg.born_after - 10)
                                          if sp in by_id else False):
                    return True
            for ch in fm.children if fm else ():
                if ch in by_id and _since(born(by_id[ch]), cfg.born_after + 25):
                    return True
        return False

    changed = True
    while changed:
        changed = False
        for p in undated:
            if p.id not in out and near_living(p):
                out.add(p.id)
                changed = True

    for p in undated:
        if p.id in out:
            continue
        # Найпізніший рік кожного факту: особа вже жила тоді; «після» цього не каже.
        # Доросла роль — мінус 15 років; подія дитинства (усиновлення, опіка) —
        # без відступу: дитину ховаємо так, ніби вона народилась того року.
        years = [s.hi - (0 if f.type in CHILDHOOD else 15) for f in p.facts
                 if (s := span_of(f.date)) and s.hi is not None]
        if years and min(years) < cfg.born_after:
            continue
        est = lived_from.get(p.id)
        if est is None or est >= cfg.born_after:
            out.add(p.id)
    return out


def lived_from(root: Path) -> dict[str, int | None]:
    tree = root / "data" / "derived" / "tree.json"
    if not tree.is_file():
        return {}
    nodes = json.loads(tree.read_text(encoding="utf-8")).get("nodes", [])
    return {n["id"]: n.get("lived_from") for n in nodes}


def scrub_markdown(text: str, persons: set[str], sources: set[str] | frozenset[str] = frozenset(),
                   scrubber: Scrubber | NameGuard | None = None,
                   aliases: dict[str, str] | None = None) -> tuple[str, int]:
    """Прибрати прихованих із markdown. Повертає (текст, скільки рядків викинуто).

    1. `[Ім'я](../persons/ID.md)` → «_приватна особа_», `` `ID` `` — геть;
    2. зноска на неопубліковане джерело `[^S_X]` → нейтральний ключ: ключ
       усного свідчення часто сам називає людину;
    3. рядок, де ID прихованої особи чи неопублікованого джерела лишився, або
       є повне ім'я прихованого, — викидається цілком.
    """
    if not persons and not sources:
        return text, 0
    pid = "|".join(sorted(persons)) or "(?!)"
    link = re.compile(r"\[[^\]\n]*\]\((?:\.\./)*(?:persons/)?(?:" + pid + r")\.md(?:#[^)\s]*)?\)")
    tick = re.compile(r"(?:\s+—\s+)?`(?:" + pid + r")`")
    src = "|".join(sorted(sources)) or "(?!)"
    note = re.compile(r"\[\^(" + src + r")\]")
    mention = re.compile(r"(?<!\w)(?:" + "|".join(sorted(persons | set(sources))) + r")(?!\w)")
    aliases = aliases if aliases is not None else {}

    def _alias(m: re.Match[str]) -> str:
        sid = m.group(1)
        if sid not in aliases:
            aliases[sid] = f"nd{len(aliases) + 1}"
        return f"[^{aliases[sid]}]"

    out: list[str] = []
    dropped = 0
    for line in text.splitlines(keepends=True):
        line2 = note.sub(_alias, tick.sub("", link.sub(LIVING, line)))
        if mention.search(line2) or (scrubber is not None and scrubber.hits(line2)):
            dropped += 1
            continue
        out.append(line2)
    return "".join(out), dropped


def scrub_events(path: Path, ids: set[str], scrubber: Scrubber | NameGuard) -> int:
    """Події дерева несуть повний текст факту — викинути ті, що називають прихованих."""
    if not path.is_file() or not ids:
        return 0
    data = json.loads(path.read_text(encoding="utf-8"))
    events = data.get("events")
    if not isinstance(events, list):
        return 0
    rx = re.compile(r"(?<!\w)(?:" + "|".join(sorted(ids)) + r")(?!\w)")
    kept = [e for e in events
            if not (rx.search(blob := json.dumps(e, ensure_ascii=False)) or scrubber.hits(blob))]
    data["events"] = kept
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return len(events) - len(kept)


def guard_site(site: Path, hidden: set[str], withheld: set[str],
               guard: NameGuard) -> list[str]:
    """Приймач по ГОТОВОМУ сайту: жодного імені прихованого — ніде; жодного ID
    прихованого чи неопублікованого джерела — у сторінках і пошуковому індексі.

    ID у tree.json/graph.json лишаються навмисно: там приховані — вузли без
    імені, і без них дерево розривається.
    """
    ids = hidden | withheld
    rx = re.compile(r"(?<!\w)(?:" + "|".join(sorted(ids)) + r")(?!\w)") if ids else None
    problems: list[str] = []
    for f in sorted(site.rglob("*")):
        if f.suffix not in (".html", ".json", ".geojson", ".xml"):
            continue
        text = f.read_text(encoding="utf-8", errors="ignore")
        if f.suffix in (".json", ".geojson"):
            # 🪤 Пошуковий індекс MkDocs пише кирилицю як `\uXXXX`: без
            # розкодування сторож не бачив у ньому жодного імені.
            with contextlib.suppress(ValueError):
                text = json.dumps(json.loads(text), ensure_ascii=False)
        rel = f.relative_to(site).as_posix()
        name = guard.first(text)
        if name:
            problems.append(f"{rel}: ім'я «{name}»")
        if rx and (f.suffix == ".html" or rel.startswith("search/")):
            m = rx.search(text)
            if m:
                problems.append(f"{rel}: ID {m.group(0)}")
    return problems
