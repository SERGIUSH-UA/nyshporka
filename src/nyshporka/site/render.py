"""Рендер канону в сторінки сайту через Jinja2-шаблони.

Кожен запуск чистить `{persons,families,places,sources}/` у теці сирців і
генерує сторінки наново; решту теки (рукописні сторінки) не чіпає.

Шаблони — пакетні (`site/data/templates`), але тека з однойменними файлами в
просторі (`SiteConfig.templates`) їх перекриває: так рід із власним оформленням
не мусить копіювати весь генератор.
"""

from __future__ import annotations

import contextvars
import json
import re
import shutil
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jinja2 import BytecodeCache, ChoiceLoader, Environment, FileSystemLoader, StrictUndefined
from jinja2.bccache import Bucket

from nyshporka.models import (
    Citation,
    Fact,
    Family,
    Hypothesis,
    MediaRef,
    Person,
    Place,
    Source,
    kin,
)
from nyshporka.models.common import is_family_media, is_own_media
from nyshporka.site import i18n as I18N
from nyshporka.site import public as PUB
from nyshporka.site.config import GENERATIONS, SOURCE_TYPES, SiteConfig
from nyshporka.site.filters import hypothesis_status
from nyshporka.site.filters import register as register_filters
from nyshporka.site.privacy import (
    STRICT,
    URL_RE,
    PrivateView,
    family_circles,
    file_less,
    public_source,
    redact_family,
    redact_person,
    strip_notes,
    tree_refs,
    without_tree_ids,
)
from nyshporka.storage.files import (
    read_entity,
    read_family,
    read_person,
    read_place,
    read_source,
)

#: Пакетні шаблони сторінок.
TEMPLATES = Path(__file__).resolve().parent / "data" / "templates"

#: Перша літера латинкою → кирилицею для покажчика: той самий рід у різних
#: транслітераціях стоїть під однією літерою.
_LATIN_TO_CYR = {
    "A": "А", "B": "Б", "V": "В", "G": "Г", "D": "Д", "E": "Е", "Z": "З",
    "I": "І", "Y": "Й", "K": "К", "L": "Л", "M": "М", "N": "Н", "O": "О",
    "P": "П", "R": "Р", "S": "С", "T": "Т", "U": "У", "F": "Ф", "H": "Х",
    "C": "Ц", "J": "Ж",
}


#: Мова збірки, що йде зараз. Ставить її `build` на час рендеру: так рядки
#: допоміжних функцій (роки, «приватна особа», стани гіпотез) беруть ту саму
#: мову, що й шаблони, без параметра в кожній із них.
_LANG: contextvars.ContextVar[str] = contextvars.ContextVar("site_lang", default=I18N.DEFAULT)


#: Що приватна збірка показує про живих (`site.yml` → `private:`). Відкрита
#: збірка завжди редагує за `STRICT`: живих там немає, а спільні з приватною
#: частини (нотатки родин) мусять лишатись строгими.
_VIEW: contextvars.ContextVar[PrivateView] = contextvars.ContextVar("site_private_view",
                                                                    default=STRICT)


@contextmanager
def using_view(view: PrivateView) -> Iterator[None]:
    """Правила живих на час збірки: рендер, сторінки й шаблони беруть їх звідси."""
    token = _VIEW.set(view)
    try:
        yield
    finally:
        _VIEW.reset(token)


def _t(key: str, **kw: Any) -> str:
    return I18N.t(_LANG.get(), key, **kw)


class _MemoryBytecode(BytecodeCache):
    """Скомпільовані шаблони — спільні для всіх оточень процесу.

    🔴 Оточення створюється на кожну мову й кожен виклик, а свій кеш шаблонів
    Jinja тримає в оточенні: сайт сімома мовами компілював ті самі шаблони
    14 разів за збірку — 5,7 с із 7,7 (замір 19.10.2026). Байткод від мови не
    залежить (фільтри мови беруться з оточення під час рендеру), а за
    контрольною сумою джерела Jinja сама бачить правлений шаблон.

    ⚠ Доки шаблон не застосовує мовний фільтр до КОНСТАНТИ: `"birth"|fact_label`
    Jinja згорнула б при компіляції, і переклад першої мови прилип би до всіх
    (рецензія 20.10.2026). Сторож — `test_no_language_filter_on_a_literal`.
    """

    def __init__(self) -> None:
        self._store: dict[str, bytes] = {}

    def load_bytecode(self, bucket: Bucket) -> None:
        code = self._store.get(bucket.key)
        if code is not None:
            bucket.bytecode_from_string(code)

    def dump_bytecode(self, bucket: Bucket) -> None:
        self._store[bucket.key] = bucket.bytecode_to_string()


_BYTECODE = _MemoryBytecode()


def environment(templates_dirs: list[Path], lang: str | None = None) -> Environment:
    env = Environment(
        loader=ChoiceLoader([FileSystemLoader(str(d)) for d in [*templates_dirs, TEMPLATES]]),
        bytecode_cache=_BYTECODE,
        autoescape=False,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
    register_filters(env, lang or _LANG.get())
    # Позначка живого й примітка головної кажуть «до десятиліття, без фото й
    # нотаток» лише тоді, коли так і є; інакше — нейтрально (#49, R6).
    env.globals["private_default"] = _VIEW.get().default
    return env


def _generations(title_no_date: str) -> list[tuple[str, Any]]:
    out: list[tuple[str, Any]] = []
    for title, lo, hi in GENERATIONS:
        out.append((title, lambda y, lo=lo, hi=hi: bool(y) and (lo is None or int(y) >= lo)
                    and (hi is None or int(y) <= hi)))
    out.append((title_no_date, lambda y: not y))
    return out


@dataclass
class RenderReport:
    persons: int = 0
    families: int = 0
    places: int = 0
    sources: int = 0
    hypotheses: int = 0
    withheld_sources: list[str] = field(default_factory=list)
    #: 🔒 Джерела з приватних справ (паспорт `private`), утримані відкритою версією.
    private_sources: list[str] = field(default_factory=list)


def build(
    project_root: Path,
    *,
    docs_dir: Path,
    cfg: SiteConfig | None = None,
    templates_dirs: list[Path] | None = None,
    hidden: set[str] | frozenset[str] = frozenset(),
    drop_source_types: set[str] | frozenset[str] = frozenset(),
    source_filter: Callable[[Source], bool] | None = None,
    public: bool | None = None,
    gallery: str = "refs",
    lang: str = I18N.DEFAULT,
    private_filter: Callable[[Source], bool] | None = None,
    living: set[str] | frozenset[str] | None = None,
    view: PrivateView | None = None,
) -> RenderReport:
    """Сторінки канону мовою `lang` (оболонка; дані канону — як є).

    `living` — кого приватна збірка вважає живим (типово — `private: true`);
    `view` — що вона про них показує (типово — `cfg.private`)."""
    is_public = bool(hidden) if public is None else public
    v = STRICT if is_public else (view or (cfg.private if cfg else STRICT))
    token = _LANG.set(lang if lang in I18N.LANGS else I18N.DEFAULT)
    try:
        with using_view(v):
            return _build(project_root, docs_dir=docs_dir, cfg=cfg,
                          templates_dirs=templates_dirs, hidden=hidden,
                          drop_source_types=drop_source_types, source_filter=source_filter,
                          public=public, gallery=gallery, private_filter=private_filter,
                          living=None if is_public else living)
    finally:
        _LANG.reset(token)


def _build(
    project_root: Path,
    *,
    docs_dir: Path,
    cfg: SiteConfig | None = None,
    templates_dirs: list[Path] | None = None,
    hidden: set[str] | frozenset[str] = frozenset(),
    drop_source_types: set[str] | frozenset[str] = frozenset(),
    source_filter: Callable[[Source], bool] | None = None,
    public: bool | None = None,
    gallery: str = "refs",
    private_filter: Callable[[Source], bool] | None = None,
    living: set[str] | frozenset[str] | None = None,
) -> RenderReport:
    """`public` (або непорожній `hidden`) вмикає відкриту збірку (report/public.py): цих осіб на сайті немає
    зовсім — ні сторінки, ні рядка в індексах, ні імені у вузлі дерева, ні сканів.
    Джерела, які цитують лише вони, і типи з `drop_source_types` (усні свідчення)
    не публікуються. Посилання на прихованих у ЧУЖИХ сторінках прибирає вже
    постобробка `site.public` — тут вони ще лишаються звичайними лінками."""
    cfg = cfg or SiteConfig()
    canonical = project_root / "data" / "canonical"
    hidden = frozenset(hidden)
    public = bool(hidden) if public is None else public
    env = environment(templates_dirs or [])
    citing: dict[str, set[str]] = {}

    view = _VIEW.get()
    persons_raw = sorted(
        (read_person(p) for p in (canonical / "persons").glob("*.md")),
        key=lambda x: x.id,
    )
    families = sorted(
        (read_family(p) for p in (canonical / "families").glob("*.md")),
        key=lambda x: x.id,
    )
    # Живий за порогами (`who: thresholds`) — той самий живий, що й з прапорцем:
    # усі перевірки `p.private` нижче, шаблони й позначка «Приватна особа» беруть
    # його без окремої гілки. Канон не міняється. Рахує сам рендер: є проєкти,
    # що збирають сайт роду, кличучи його напряму, без `site.build`.
    living = frozenset(living or ()) | {p.id for p in persons_raw if p.private}
    if not public and view.who == "thresholds":
        living |= PUB.hidden_ids(persons_raw, cfg, PUB.lived_from(project_root), families)
    persons_raw = [p.model_copy(update={"private": True}) if p.id in living and not p.private
                   else p for p in persons_raw]
    if public:
        # Зовнішні ID (`aliases`: xref, UID чужої програми) — зв'язок із деревом
        # дослідника, а не для публікації (#44).
        persons_raw = [p.model_copy(update={"aliases": [], "notes": without_tree_ids(p.notes)})
                       for p in persons_raw]
        families = [f.model_copy(update={"aliases": [], "notes": without_tree_ids(f.notes)})
                    for f in families]
    show_pages = cfg.shows_pages(public)
    if public or not show_pages:
        persons_raw = [p.model_copy(update={
            "notes": tree_refs(p.notes, pages=show_pages, public=public)}) for p in persons_raw]
        families = [f.model_copy(update={
            "notes": tree_refs(f.notes, pages=show_pages, public=public)}) for f in families]
    circles = family_circles(families, persons_raw)
    places = sorted(
        (read_place(p) for p in (canonical / "places").glob("*.md")),
        key=lambda x: x.id,
    )
    sources = sorted(
        (read_source(p) for p in (canonical / "sources").glob("*.md")),
        key=lambda x: x.id,
    )
    hypotheses = sorted(
        (read_entity(p, Hypothesis) for p in (canonical / "hypotheses").glob("*.md")),
        key=lambda x: x.id,
    )
    if public:
        sources = [public_source(s) for s in sources]
        # 🔴 Гіпотеза про прихованого не публікується цілком: її твердження й
        # підстави описують саме його, і вирізати рядки означало б лишити
        # сторінку без суті.
        hypotheses = [h for h in hypotheses if not set(h.about) & hidden]
    hyp_by_about: dict[str, list[Hypothesis]] = {}
    for h in hypotheses:
        for x in h.about:
            hyp_by_about.setdefault(x, []).append(h)
    hyp_ids = {h.id for h in hypotheses}

    place_names = {pl.id: pl.name for pl in places}
    # Імена осіб для перехресних посилань — берем primary з canonical (не редакт).
    person_names = {p.id: p.primary_name for p in persons_raw}
    sources_by_id = {s.id: s for s in sources}

    # Відкрита збірка: хто й що взагалі потрапляє на сайт.
    shown = [p for p in persons_raw if p.id not in hidden]
    withheld: list[str] = []
    private: list[str] = []
    #: Картки, що цитують приватне джерело: їхні кропи на відкритий сайт не йдуть.
    private_cards: set[str] = set()
    if public:
        families = [
            f for f in families
            if not circles[f.id] or circles[f.id] - hidden
        ]
        # 🔴 Родина, де прихований хоч один член, лишається (опублікований член
        # на неї посилається), але без подій: точна дата шлюбу прихованої
        # людини — те саме, що її рік народження.
        families = [f.model_copy(update={"facts": []}) if circles[f.id] & hidden else f
                    for f in families]
        citing = _citing_ids(persons_raw, families)
        kept: list[Source] = []
        for s in sources:
            by = citing.get(s.id, set())
            # 🔒 Приватна справа («нікуди з машини») на відкритий сайт не йде:
            # ні шифра, ні кроп. Приватний сайт показує все.
            if private_filter is not None and private_filter(s):
                private.append(s.id)
                private_cards |= by
                withheld.append(s.id)
            elif (
                s.type in drop_source_types
                or (by and by <= hidden)
                or (source_filter is not None and source_filter(s))
            ):
                withheld.append(s.id)
            else:
                kept.append(s)
        sources = kept
    elif not view.exact_years:
        # 🔴 Приватна збірка: джерело, яке цитують лише живі, — без назви й без
        # сторінки. Назва часто сама несе рік («Школа 1967», «1940 Census»), і
        # тоді «живі лише десятиліттями» стає неправдою. `dates: full` вертає їх.
        closed_ids = set(living) | {f.id for f in families if circles[f.id] & set(living)}
        citing = _citing_ids(persons_raw, families)
        kept = []
        for s in sources:
            by = citing.get(s.id, set())
            if by and by <= closed_ids:
                withheld.append(s.id)
            else:
                kept.append(s)
        sources = kept
    published_sources = {s.id for s in sources}
    if public:
        # Місце, яке згадують лише приховані (адреса живої людини), не
        # публікується зовсім.
        used_places = {f.place_id for p in shown for f in p.facts if f.place_id}
        used_places |= {f.place_id for fam in families for f in fam.facts if f.place_id}
        places = [pl for pl in places if pl.id in used_places]
        place_names = {pl.id: pl.name for pl in places}

    # Очистити автогенеровані каталоги.
    for sub in ("persons", "families", "places", "sources", "hypotheses"):
        target = docs_dir / sub
        if target.exists():
            shutil.rmtree(target)
        target.mkdir(parents=True, exist_ok=True)

    # Доказ-вирізки документів (data/source/citations) → map page_id -> [docs]
    # + копія файлів у docs/assets/citations/, щоб сайт їх віддавав.
    if public:
        # 🔴 Відкрита версія бере скани лише з ЖИВИХ посилань карток і лише ті,
        # на які не посилається жодна прихована картка. `cited_by` маніфесту
        # тут не важить: його дописують, але ніщо не прибирає, і застарілий
        # запис уже виносив назовні метрику живої людини.
        published = ({p.id for p in shown} | {f.id for f in families
                                              if not circles[f.id] & hidden}
                     | {pl.id for pl in places} | published_sources)
        citation_docs = _public_citation_docs(project_root, docs_dir, published,
                                              blocked=private_cards)
    elif gallery == "refs":
        everyone = ({p.id for p in persons_raw} | {f.id for f in families}
                    | {pl.id for pl in places} | published_sources)
        citation_docs = _public_citation_docs(project_root, docs_dir, everyone)
    else:
        citation_docs = _load_citation_docs(project_root, docs_dir)

    # 🔴 Нотатки родини, де є живий (private) чи прихований, — і картки, і
    # `note` фактів — не друкуються в жодній збірці: «вінчались на вулиці Ринок,
    # 5» — адреса живої людини, як і нотатки її власної картки
    # (`privacy.redact_person`). Тут, а не в шаблоні, бо ті самі факти йдуть і в
    # «Життя» кожного з подружжя.
    closed = set(living) | hidden
    families = [_withhold_family_notes(f, set(hidden) if view.notes else closed,
                                       hidden if public else frozenset(), circles[f.id])
                for f in families]
    # 🔴 Далі всім виходам — лише редаговане: родини з живими з датами до
    # десятиліття, особи через `redact_person`. Точна дата живого більше не має
    # звідки взятись ні покажчику, ні сторінці місця, ні шлюбу в картці (#50).
    families = [redact_family(f, closed, view, circles[f.id]) for f in families]

    # Persons.
    persons = [redact_person(p, view) for p in shown]
    families_by_id = {f.id: f for f in families}
    # Картки родичів — з редагованих: рік у картці живого не точніший за його сторінку.
    viewed_by_id = {p.id: redact_person(p, view) for p in persons_raw}
    card = _card_factory(viewed_by_id, hidden)
    siblings_of = kin.SiblingIndex(persons_raw, families)
    person_tpl = env.get_template("person.md.j2")
    rodyny = _families_of(persons, families, circles)
    for p in persons:
        near_hidden = public and _touches_hidden(p.id, rodyny, hidden)
        if near_hidden:
            p = p.model_copy(update={"notes": _notes_withheld(), "facts": strip_notes(p.facts)})
        life = _life(p, families_by_id, person_names,
                     hidden if public else set())
        used = _used_sources_for(life, sources_by_id, published_sources,
                                 pages=show_pages and not near_hidden, public=public)
        relations = _person_relations(p, families_by_id, person_names)
        if _touches_hidden(p.id, rodyny, closed):
            # 🔴 Медіа шлюбу, де живий другий із подружжя чи дитина, — за правилами
            # живих, хоч сам власник картки помер: так само, як дата шлюбу (#47).
            p = p.model_copy(update={"media": [
                x for m in p.media for x in (_family_media(m, view) if is_family_media(m) else [m])]})
        if near_hidden:
            # Підпис — та сама нотатка: називає живих рідних, дати й адреси.
            p = p.model_copy(update={"media": [m.model_copy(update={"caption": None})
                                               for m in p.media]})
        media_lines = _media_lines(p.media, public)
        out = docs_dir / "persons" / f"{p.id}.md"
        out.write_text(
            person_tpl.render(
                person=p,
                me=card(p.id),
                kin=_kin(p, families_by_id, card, viewed_by_id, siblings_of),
                life=life,
                life_crops=_fact_crops(
                    life, project_root, docs_dir,
                    {d["url"] for d in citation_docs.get(p.id, [])} if public else None,
                    pages=show_pages and not near_hidden, published=published_sources),
                hypotheses=hyp_by_about.get(p.id, []),
                hyp_ids=hyp_ids,
                place_names=place_names,
                all_sources=used,
                relations=relations,
                media_lines=media_lines,
                documents=citation_docs.get(p.id, []),
            ),
            encoding="utf-8",
        )
    assets_dir = docs_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    (assets_dir / "search.json").write_text(
        json.dumps(_search_index(persons, place_names, hyp_by_about), ensure_ascii=False),
        encoding="utf-8")

    # Persons index — alphabet jump-bar + cards, групування за літерою прізвища.
    index_persons: list[dict[str, Any]] = []
    for p in persons:
        surname = _primary_surname(p)
        given = _primary_given(p)
        birth_pid = _first_place_id(p, "birth")
        first = surname[0].upper() if surname else ""
        letter = _LATIN_TO_CYR.get(first, first) if first else "—"
        index_persons.append({
            "id": p.id,
            "primary_name": p.primary_name,
            "surname": surname,
            "given": given,
            "letter": letter,
            "birth": _first_year(p, "birth"),
            "death": _first_year(p, "death"),
            "birth_place_id": birth_pid,
            "birth_place_name": place_names.get(birth_pid) if birth_pid else None,
            "sex": p.sex,
            "private": p.private,
            "years": _years_label(p),
        })
    # Сортуємо за letter (нормалізована кирилиця) → surname → given → birth_year.
    index_persons.sort(key=lambda d: (
        d["letter"] if d["letter"] != "—" else "ЯЯЯ",
        d["surname"].lower() if d["surname"] else "яяя",
        d["given"].lower() if d["given"] else "яяя",
        d["birth"] or "9999",
    ))
    # Групування для шаблону.
    letters: list[str] = []
    grouped: dict[str, list[dict[str, Any]]] = {}
    for ip in index_persons:
        lt = ip["letter"]
        if lt not in grouped:
            grouped[lt] = []
            letters.append(lt)
        grouped[lt].append(ip)
    # Групування за поколінням (для accordion-секції).
    generations = _generations("Без дати народження")
    by_generation = []
    for gen_title, gen_filter in generations:
        members = [ip for ip in index_persons if gen_filter(ip["birth"])]
        if members:
            by_generation.append({"title": gen_title, "members": members})
    (docs_dir / "persons" / "index.md").write_text(
        env.get_template("_index_persons.md.j2").render(
            persons=index_persons,
            letters=letters,
            grouped=grouped,
            by_generation=by_generation,
        ),
        encoding="utf-8",
    )

    # Families.
    family_tpl = env.get_template("family.md.j2")
    for f in families:
        used = _used_sources_for(f.facts, sources_by_id, published_sources,
                                 pages=show_pages, public=public)
        out = docs_dir / "families" / f"{f.id}.md"
        out.write_text(
            family_tpl.render(
                family=f,
                card=card,
                hypotheses=hyp_by_about.get(f.id, []),
                hyp_ids=hyp_ids,
                person_names=person_names,
                place_names=place_names,
                all_sources=used,
                documents=citation_docs.get(f.id, []),
                life_crops=_fact_crops(
                    f.facts, project_root, docs_dir,
                    {d["url"] for d in citation_docs.get(f.id, [])} if public else None,
                    pages=show_pages, published=published_sources),
            ),
            encoding="utf-8",
        )

    # Families index — cards + jump-bar за літерою husband (або wife якщо husband порожній).
    persons_by_id = viewed_by_id

    def _pers(pid: str | None) -> Person | None:
        return persons_by_id.get(pid) if pid else None

    def _birth_year(pid: str | None) -> str | None:
        if pid in hidden:
            return None
        p = _pers(pid)
        return _first_year(p, "birth") if p else None

    def _shown_name(pid: str | None) -> str | None:
        if not pid:
            return None
        return _t("private.person") if pid in hidden else person_names.get(pid)

    index_fams: list[dict[str, Any]] = []
    for f in families:
        husband = _pers(f.husband)
        wife = _pers(f.wife)
        hyp_husband = _pers(f.hypothetical_husband)
        hyp_wife = _pers(f.hypothetical_wife)
        # Літера сортування: husband.surname → wife.surname → hyp.surname → "—"
        pivot = husband or wife or hyp_husband or hyp_wife
        surname = _primary_surname(pivot) if pivot else ""
        first = surname[0].upper() if surname else ""
        letter = _LATIN_TO_CYR.get(first, first) if first else "—"
        # Рік для покоління — найперший рік народження подружжя.
        years = [
            y for y in [
                _birth_year(f.husband), _birth_year(f.wife),
                _birth_year(f.hypothetical_husband), _birth_year(f.hypothetical_wife),
            ] if y
        ]
        pivot_year = min(years) if years else None
        pivot_private = any(
            _birth_year(x) == pivot_year and bool(getattr(_pers(x), "private", False))
            for x in (f.husband, f.wife, f.hypothetical_husband, f.hypothetical_wife))
        pivot_label = (_t("decade", y=pivot_year)
                       if pivot_year and pivot_private and view.dates == "decade" else pivot_year)
        index_fams.append({
            "id": f.id,
            "husband_name": _shown_name(f.husband),
            "husband_id": f.husband,
            "husband_year": _birth_year(f.husband),
            "wife_name": _shown_name(f.wife),
            "wife_id": f.wife,
            "wife_year": _birth_year(f.wife),
            "hypothetical_husband_name": _shown_name(f.hypothetical_husband),
            "hypothetical_husband_id": f.hypothetical_husband,
            "hypothetical_wife_name": _shown_name(f.hypothetical_wife),
            "hypothetical_wife_id": f.hypothetical_wife,
            "children_count": len(f.children),
            "hypothetical_children_count": len(f.hypothetical_children),
            "letter": letter,
            "surname": surname,
            "pivot_year": pivot_year,
            "pivot_label": pivot_label,
            "is_hypothetical": not (f.husband or f.wife) and bool(f.hypothetical_husband or f.hypothetical_wife),
        })
    index_fams.sort(key=lambda d: (
        d["letter"] if d["letter"] != "—" else "ЯЯЯ",
        d["surname"].lower() if d["surname"] else "яяя",
        d["pivot_year"] or "9999",
        d["id"],
    ))
    fam_letters: list[str] = []
    fam_grouped: dict[str, list[dict[str, Any]]] = {}
    for fi in index_fams:
        lt = fi["letter"]
        if lt not in fam_grouped:
            fam_grouped[lt] = []
            fam_letters.append(lt)
        fam_grouped[lt].append(fi)
    fam_generations_def = _generations("Без дати")
    fam_by_generation = []
    for title, flt in fam_generations_def:
        members = [fi for fi in index_fams if flt(fi["pivot_year"])]
        if members:
            fam_by_generation.append({"title": title, "members": members})
    (docs_dir / "families" / "index.md").write_text(
        env.get_template("_index_families.md.j2").render(
            families=index_fams,
            letters=fam_letters,
            grouped=fam_grouped,
            by_generation=fam_by_generation,
        ),
        encoding="utf-8",
    )

    # Places.
    related_by_place = _places_related(places, persons)
    place_tpl = env.get_template("place.md.j2")
    for pl in places:
        out = docs_dir / "places" / f"{pl.id}.md"
        out.write_text(
            place_tpl.render(
                place=pl,
                related_persons=related_by_place.get(pl.id, []),
                documents=citation_docs.get(pl.id, []),
                media_lines=_media_lines(pl.media, public),
            ),
            encoding="utf-8",
        )

    # Places index — cards з jump-bar за групою місць із налаштувань сайту.
    groups = cfg.ordered_groups()
    REGION_LABELS = {g.id: (_t("group.other") if g.id == "other" else g.label) for g in groups}
    REGION_ORDER = [g.id for g in groups]
    index_places: list[dict[str, Any]] = []
    for pl in places:
        region = cfg.place_group(pl.admin).id
        rel_persons = related_by_place.get(pl.id, [])
        unique_pids = {ip["id"] for ip in rel_persons} if rel_persons else set()
        index_places.append({
            "id": pl.id,
            "name": pl.name,
            "admin": pl.admin,
            "has_coords": pl.coords is not None,
            "region": region,
            "region_label": REGION_LABELS.get(region, region),
            "persons_count": len(unique_pids),
        })
    # Сортування: за регіоном (наш порядок) → за назвою.
    region_idx = {r: i for i, r in enumerate(REGION_ORDER)}
    index_places.sort(key=lambda d: (
        region_idx.get(d["region"], 99),
        d["name"].lower(),
    ))
    pl_grouped: dict[str, list[dict[str, Any]]] = {r: [] for r in REGION_ORDER}
    for ip in index_places:
        pl_grouped[ip["region"]].append(ip)
    pl_groups = [
        {"id": r, "label": REGION_LABELS[r], "members": pl_grouped[r]}
        for r in REGION_ORDER if pl_grouped[r]
    ]
    (docs_dir / "places" / "index.md").write_text(
        env.get_template("_index_places.md.j2").render(
            places=index_places,
            groups=pl_groups,
        ),
        encoding="utf-8",
    )

    # Sources.
    from nyshporka.models import load_regions
    from nyshporka.storage.reindex import _COVERAGE_RECORD_TYPES, _COVERAGE_STATUSES

    region_names = (load_regions(project_root).names()
                    if (canonical / "regions.yml").is_file() else {})
    cov_status_labels = {st["id"]: st["label"] for st in _COVERAGE_STATUSES}
    cov_rt_labels = {rt["id"]: rt["label"] for rt in _COVERAGE_RECORD_TYPES}

    referenced_by_source = _sources_referenced(sources, persons, person_names)
    source_tpl = env.get_template("source.md.j2")
    for s in sources:
        if public and citing.get(s.id, set()) & hidden:
            s = s.model_copy(update={"notes": _notes_withheld()})
        out = docs_dir / "sources" / f"{s.id}.md"
        out.write_text(
            source_tpl.render(
                source=s,
                referenced_facts=referenced_by_source.get(s.id, []),
                documents=citation_docs.get(s.id, []),
                region_names=region_names,
                cov_status_labels=cov_status_labels,
                cov_rt_labels=cov_rt_labels,
            ),
            encoding="utf-8",
        )

    # Sources index — cards з jump-bar за типом + кількість фактів-цитат.
    SOURCE_TYPE_LABELS = {k: _t(f"st.{k}") for k, _v in SOURCE_TYPES}
    SOURCE_TYPE_ORDER = [t for t, _ in SOURCE_TYPES]
    # Підрахунок цитувань: скільки фактів у persons вказують на конкретний source_id.
    citations_count: dict[str, int] = {}
    for pr in persons_raw:
        for fact in pr.facts:
            for c in fact.citations:
                citations_count[c.source_id] = citations_count.get(c.source_id, 0) + 1
    index_sources: list[dict[str, Any]] = []
    for src in sources:
        index_sources.append({
            "id": src.id,
            "title": src.title,
            "type": src.type,
            "type_label": SOURCE_TYPE_LABELS.get(src.type, src.type),
            "authority": src.authority,
            "url": src.url,
            "citations_count": citations_count.get(src.id, 0),
        })
    # Сортуємо: за type → citations_count DESC → title.
    type_idx = {t: i for i, t in enumerate(SOURCE_TYPE_ORDER)}
    index_sources.sort(key=lambda d: (
        type_idx.get(d["type"], 99),
        -d["citations_count"],
        d["title"].lower(),
    ))
    src_grouped: dict[str, list[dict[str, Any]]] = {t: [] for t in SOURCE_TYPE_ORDER}
    for row in index_sources:
        src_grouped.setdefault(row["type"], []).append(row)
    src_groups = [
        {"id": t, "label": SOURCE_TYPE_LABELS.get(t, t), "members": src_grouped[t]}
        for t in SOURCE_TYPE_ORDER if src_grouped.get(t)
    ]
    # Топ-10 найцитованіших — для «Найважливіші» секції зверху.
    src_top = sorted(index_sources, key=lambda d: -d["citations_count"])[:10]

    (docs_dir / "sources" / "index.md").write_text(
        env.get_template("_index_sources.md.j2").render(
            sources=index_sources,
            groups=src_groups,
            top=src_top,
        ),
        encoding="utf-8",
    )

    # Гіпотези: що не доведено, на чому тримається, що розв'яже.
    _render_hypotheses(env, docs_dir, hypotheses, card, families_by_id, place_names,
                       sources_by_id, published_sources)

    # Скопіювати places.geojson у docs/assets/, щоб Leaflet-мапа його бачила.
    geojson_src = project_root / "data" / "derived" / "places.geojson"
    if geojson_src.exists():
        assets_dir.mkdir(parents=True, exist_ok=True)
        gj = json.loads(geojson_src.read_text(encoding="utf-8"))
        if public:
            # Кожна точка мапи несе ПОІМЕННИЙ список осіб — прихованих звідти геть.
            kept_places = {pl.id for pl in places}
            gj["features"] = [f for f in gj.get("features", [])
                              if (f.get("properties") or {}).get("id") in kept_places]
            for feat in gj.get("features", []):
                props = feat.get("properties") or {}
                if isinstance(props.get("persons"), list):
                    props["persons"] = [
                        x for x in props["persons"] if x.get("id") not in hidden
                    ]
        # 🔴 Рік події живого — до десятиліття, як на його сторінці: reindex
        # округлює `lived_*`, а `fact_year` ні (#50). Тут, а не лише в reindex,
        # бо похідний файл може бути старішим за пакет.
        _living_geojson(gj, set(living), view)
        (assets_dir / "places.geojson").write_text(
            json.dumps(gj, ensure_ascii=False), encoding="utf-8"
        )

    # Родини з живим чи прихованим: їхні події не йдуть у дерево й граф, навіть
    # коли подія висить на тому з подружжя, хто не живий (#50).
    closed_fams = {f.id: circles[f.id] for f in families if circles[f.id] & closed}
    # Безпечна копія graph.json: приватні особи без імен і точних років.
    # 🔴 Повних `*.full.json` у docs немає: жоден скрипт сайту їх не читав, а
    # в приватній збірці вони несли точні роки живих (#50). Старі — геть.
    for name in ("graph.full.json", "tree.full.json"):
        (assets_dir / name).unlink(missing_ok=True)
    graph_src = project_root / "data" / "derived" / "graph.json"
    if graph_src.exists():
        assets_dir.mkdir(parents=True, exist_ok=True)
        raw_graph = json.loads(graph_src.read_text(encoding="utf-8"))
        safe = _redact_graph(raw_graph, hidden, public=public, closed_families=closed_fams,
                             living=living, view=view)
        (assets_dir / "graph.json").write_text(
            json.dumps(safe, ensure_ascii=False), encoding="utf-8"
        )

    # Те саме для tree.json (нова multi-pane візуалізація).
    tree_src = project_root / "data" / "derived" / "tree.json"
    if tree_src.exists():
        assets_dir.mkdir(parents=True, exist_ok=True)
        raw_tree = json.loads(tree_src.read_text(encoding="utf-8"))
        _site_photos(raw_tree, project_root, assets_dir, public,
                     set() if view.media else set(living))
        safe_tree = _redact_tree_graph(raw_tree, hidden, public=public,
                                       closed_families=closed_fams, living=living, view=view)
        (assets_dir / "tree.json").write_text(
            json.dumps(safe_tree, ensure_ascii=False), encoding="utf-8"
        )

    # coverage.json для карти покриття джерел — публічний як є (без raw_path,
    # приватних осіб там немає).
    coverage_src = project_root / "data" / "derived" / "coverage.json"
    if coverage_src.exists():
        assets_dir.mkdir(parents=True, exist_ok=True)
        if public:
            cov = json.loads(coverage_src.read_text(encoding="utf-8"))
            cov["sources"] = [s for s in cov.get("sources", [])
                              if s.get("id") in published_sources]
            (assets_dir / "coverage.json").write_text(json.dumps(cov, ensure_ascii=False),
                                                     encoding="utf-8")
        else:
            shutil.copy2(coverage_src, assets_dir / "coverage.json")

    return RenderReport(
        persons=len(persons),
        families=len(families),
        places=len(places),
        sources=len(sources),
        hypotheses=len(hypotheses),
        withheld_sources=withheld,
        private_sources=private,
    )


# Нотатки на межі з живими описують їх прозою — ім'я, адреса,
# вулиця й хата — без ID і часто у відмінку, тож ні заміна посилань, ні проби
# імен їх не ловлять. На відкритому сайті такі нотатки не публікуються цілком.
def _notes_withheld() -> str:
    return f"_{_t('notes.withheld')}_"


def _withhold_family_notes(f: Family, closed: set[str], hidden: frozenset[str],
                           members: set[str]) -> Family:
    """Родина з живим чи прихованим (`closed`) — без нотаток картки й `note` фактів.

    Маркер «приховано» — коли нотатки були; у відкритій збірці родина з
    прихованим (`hidden`) дістає його завжди.
    """
    if not members & closed:
        return f
    marker = bool(f.notes) or bool(members & hidden)
    return f.model_copy(update={"facts": strip_notes(f.facts),
                                "notes": _notes_withheld() if marker else ""})


def _families_of(persons: list[Person], families: list[Family],
                 circles: dict[str, set[str]]) -> dict[str, list[set[str]]]:
    """Особа → склади родин, де вона чоловік чи дружина — за карткою родини чи власною."""
    own: dict[str, set[str]] = {
        p.id: {*p.spouse_families, *p.hypothetical_spouse_families} & circles.keys()
        for p in persons}
    for f in families:
        for pid in (f.husband, f.wife, f.hypothetical_husband, f.hypothetical_wife):
            if pid:
                own.setdefault(pid, set()).add(f.id)
    return {pid: [circles[fid] for fid in fids] for pid, fids in own.items()}


def _touches_hidden(pid: str, rodyny: dict[str, list[set[str]]],
                    hidden: set[str] | frozenset[str]) -> bool:
    """Чи є серед подружжя або дітей особи прихований."""
    return any((circle - {pid}) & hidden for circle in rodyny.get(pid, ()))


#: `[[ID]]` у тілі картки — як у `canon.check.WIKILINK`.
_WIKILINK = re.compile(r"\[\[([A-Za-z0-9_]+)\]\]")


def _citing_ids(persons: list[Person], families: list[Family]) -> dict[str, set[str]]:
    """source_id → хто його цитує (ID особи або родини).

    `[[S_…]]` у тілі картки — теж цитування: так засів із GEDCOM перелічує джерела
    імені, статі й самої особи (#46). Без цього джерело, яке згадує лише живий,
    лишалось би на сайті з назвою, а назва часто несе рік."""
    out: dict[str, set[str]] = {}
    cards: list[Person | Family] = [*persons, *families]
    for card in cards:
        for f in card.facts:
            for c in f.citations:
                out.setdefault(c.source_id, set()).add(card.id)
        for sid in _WIKILINK.findall(card.notes or ""):
            out.setdefault(sid, set()).add(card.id)
    return out




def _leaf(c: Citation, *, pages: bool, public: bool) -> str:
    """Аркуш цитати так, як його каже сайт, — одне правило для виноски й підпису під вирізкою.
    Порожньо, коли ця версія аркушів не пише; адрес відкритий сайт не показує."""
    if not (pages and c.page):
        return ""
    return " ".join((URL_RE.sub("", c.page) if public else c.page).split()).strip(" ,;·")


def _doc_label() -> str:
    """Підпис скана на відкритому сайті: ім'я файлу часто називає людину."""
    return _t("media.document").capitalize()


def _used_sources_for(
    facts: list[Fact], sources_by_id: dict[str, Source], published: set[str] | None = None,
    *, pages: bool = False, public: bool = False,
) -> list[dict[str, Any]]:
    """Зібрати тільки ті джерела, що реально цитуються у фактах сторінки.

    Джерело поза `published` (відкрита збірка) лишає зноску, але без назви й
    посилання: назва усного свідчення часто сама називає живу людину.

    `pages` — додати аркуші, на які ці факти посилаються (#46). У живих їх уже
    прибрала редакція (`PrivateView.fact`). Кожен аркуш — окремий рядок виноски:
    чистка відкритої збірки викидає рядок з іменем прихованого, а не всю виноску."""
    seen: dict[str, dict[str, None]] = {}
    for f in facts:
        for c in f.citations:
            if c.source_id not in sources_by_id:
                continue
            leaves = seen.setdefault(c.source_id, {})
            if text := _leaf(c, pages=pages, public=public):
                leaves[text] = None
    out: list[dict[str, Any]] = []
    for sid, leaves in seen.items():
        if published is not None and sid not in published:
            out.append({"id": sid, "title": _t('source.withheld'), "withheld": True, "pages": []})
        else:
            out.append({"id": sid, "title": sources_by_id[sid].title, "withheld": False,
                        "pages": list(leaves)})
    return out


def _year_text(date: Any) -> str:
    """Рік дати для підпису; дата, округлена редакцією, — десятиліттям («1990-х»)."""
    if date is None or not date.value[:4].isdigit():
        return ""
    if date.precision == "decade":
        return _t("decade", y=int(date.value[:4]) // 10 * 10)
    return str(date.value[:4])


def _living_geojson(gj: dict[str, Any], living: set[str], view: PrivateView) -> None:
    """Живі в точках мапи — за правилами `view`: рік події й життя, місце, тип факту.

    Без місць (`places: false`) чи з неперелеченим типом факту запису живого в
    точці немає зовсім: сама точка — це місце його події."""
    for feat in gj.get("features", []):
        props = feat.get("properties") or {}
        rows = props.get("persons")
        if not isinstance(rows, list):
            continue
        kept = []
        for x in rows:
            if isinstance(x, dict) and (x.get("private") or x.get("id") in living):
                if not view.places or not view.fact_allowed(x.get("fact_type")):
                    continue
                x["fact_year"] = view.year(x.get("fact_year"))
                x["fact_year_end"] = view.year(x.get("fact_year_end")) if view.exact_years else None
                for k in ("lived_from", "lived_to"):
                    if k in x:
                        x[k] = view.year(x[k])
            kept.append(x)
        props["persons"] = kept


def _first_year(p: Person, fact_type: str) -> str | None:
    for f in p.facts:
        if f.type == fact_type and f.date and f.date.value[:4].isdigit():
            return f.date.value[:4]
    return None


def _first_place_id(p: Person, fact_type: str) -> str | None:
    for f in p.facts:
        if f.type == fact_type and f.place_id:
            return f.place_id
    return None


def _primary_surname(p: Person) -> str:
    for n in p.names:
        if n.primary and n.surname:
            return n.surname
    for n in p.names:
        if n.surname:
            return n.surname
    return ""


def _primary_given(p: Person) -> str:
    for n in p.names:
        if n.primary and n.given:
            return n.given
    for n in p.names:
        if n.given:
            return n.given
    return ""


_DOC_IMG_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
#: ID картки гіпотези: власник доказу в маніфесті, але без сторінки на сайті.
_HYPOTHESIS_ID = re.compile(r"^H\d{4,}$")


def _humanize_doc_name(stem: str) -> str:
    """`d199_0016_dmytrij_birth_1914` → `d199 0016 dmytrij birth 1914`."""
    return stem.replace("_", " ").replace("-", " ").strip()


def _load_citation_docs(
    project_root: Path, docs_dir: Path, allowed: set[str] | None = None
) -> dict[str, list[dict[str, Any]]]:
    """Читає MANIFEST_citations.json, копіює доказ-файли у docs/assets/citations/
    і повертає map page_id (без .md) -> [ {url, caption, is_pdf, is_img, filename} ].

    Показуємо ВСЕ (і PDF, і на сторінках живих) — за рішенням користувача;
    docs/assets/citations/ під .gitignore (відтворювана копія з data/source/citations).
    `allowed` (відкрита збірка) — лише сторінки, що публікуються: файл, який цитують
    тільки приховані, не копіюється взагалі."""
    from nyshporka.canon import refs

    citations_root = refs.citations_dir(project_root)
    manifest_path = citations_root / "MANIFEST_citations.json"
    by_page: dict[str, list[dict[str, Any]]] = {}
    if not manifest_path.exists():
        return by_page

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    records = manifest.values() if isinstance(manifest, dict) else manifest
    assets_cit = docs_dir / "assets" / "citations"
    copied: set[str] = set()

    for rec in records:
        if not isinstance(rec, dict):
            continue
        path = rec.get("secured_to")
        # Маніфест спільний на Майстерню — галерея бере лише картки свого проєкту.
        cited_by = refs.own_cited(project_root, rec.get("cited_by") or [])
        if allowed is not None:
            cited_by = [
                cb for cb in cited_by
                if isinstance(cb, str) and (cb[:-3] if cb.endswith(".md") else cb) in allowed
            ]
        if not path or not cited_by:
            continue
        src = refs.resolve(project_root, path)
        if not src.exists():
            continue
        ext = src.suffix.lower()
        is_pdf = ext == ".pdf"
        is_img = ext in _DOC_IMG_EXT
        if not (is_pdf or is_img):
            continue
        try:
            rel = src.relative_to(citations_root)
        except ValueError:
            rel = Path(src.name)
        dest = assets_cit / rel
        key = str(dest)
        if key not in copied:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            copied.add(key)
        entry = {
            "url": "../assets/citations/" + rel.as_posix(),
            "caption": _humanize_doc_name(src.stem),
            "is_pdf": is_pdf,
            "is_img": is_img,
            "filename": src.name,
        }
        for cb in cited_by:
            pid = cb[:-3] if isinstance(cb, str) and cb.endswith(".md") else cb
            # Картка гіпотези тримає доказ від прибирання, але сторінки на
            # сайті не має — галерея для неї не збирається.
            if isinstance(pid, str) and _HYPOTHESIS_ID.match(pid):
                continue
            by_page.setdefault(pid, []).append(entry)

    # Дедуп за url + стабільне сортування за іменем файлу.
    for pid, lst in by_page.items():
        seen: set[str] = set()
        uniq: list[dict[str, Any]] = []
        for e in lst:
            if e["url"] in seen:
                continue
            seen.add(e["url"])
            uniq.append(e)
        by_page[pid] = sorted(uniq, key=lambda e: e["filename"])
    return by_page


def _public_citation_docs(project_root: Path, docs_dir: Path,
                          published: set[str], *,
                          blocked: set[str] | frozenset[str] = frozenset(),
                          ) -> dict[str, list[dict[str, Any]]]:
    """Галерея відкритої версії: скан → сторінки, чиї КАРТКИ на нього посилаються.

    Скан публікується, лише якщо всі картки, що на нього посилаються,
    опубліковані. Одна прихована серед них — і скан лишається вдома: на ньому
    та сама людина, яку сторінка ховає.

    🔒 `blocked` — картки, що цитують приватну справу. Кроп не каже, з якої він
    справи, тож їхні скани лишаються вдома всі: грубо, але приватне не втече.
    """
    from nyshporka.canon.check import evidence_refs

    canonical = project_root / "data" / "canonical"
    owners: dict[str, set[str]] = {}
    for card in canonical.glob("*/*.md"):
        # Гіпотези на сайт не йдуть: згадка доказу в картці гіпотези не має
        # ховати скан, який публікує картка особи.
        if card.parent.name == "hypotheses":
            continue
        for ref in evidence_refs(card.read_text(encoding="utf-8")):
            owners.setdefault(ref, set()).add(card.stem)
    from nyshporka.canon import refs

    citations_root = refs.citations_dir(project_root)
    by_page: dict[str, list[dict[str, Any]]] = {}
    for ref, who in sorted(owners.items()):
        if not who <= published or who & blocked:
            continue
        src = refs.resolve(project_root, ref)
        ext = src.suffix.lower()
        if not src.is_file() or not (ext == ".pdf" or ext in _DOC_IMG_EXT):
            continue
        try:
            rel = src.relative_to(citations_root)
        except ValueError:
            continue          # першоджерело з data/raw на сайт не копіюється
        dest = docs_dir / "assets" / "citations" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        entry = {"url": "../assets/citations/" + rel.as_posix(),
                 "caption": _doc_label(), "is_pdf": ext == ".pdf",
                 "is_img": ext in _DOC_IMG_EXT, "filename": src.name}
        for page in who:
            by_page.setdefault(page, []).append(entry)
    for page, lst in by_page.items():
        by_page[page] = sorted(lst, key=lambda e: e["filename"])
    return by_page


def _family_media(m: MediaRef, view: PrivateView) -> list[MediaRef]:
    """Медіа родини з живим — за правилами живих; те, що воно ж і власне медіа померлого, лишається,
    але без підпису: у ньому дата й місце події родини."""
    if not is_own_media(m):
        return view.media_of([m])
    return [m if view.notes else m.model_copy(update={"caption": None})]


def _media_lines(media: list[MediaRef], public: bool) -> list[str]:
    """Рядки медіа особи чи місця — одним правилом. Живих уже редаговано
    (`PrivateView.media_of`)."""
    return [_media_line(m) for m in media if not public or not file_less(m)]


def _media_line(m: MediaRef) -> str:
    """«підпис — документ · [оригінал](…)»: оболонка мовою збірки, підпис — як у картці."""
    parts: list[str] = ["- "]
    if m.caption:
        parts.append(f"{m.caption} — ")
    kind = _t(f"media.{m.type}")
    if m.url:
        parts.append(f"{kind} · [{_t('media.original')}]({m.url})")
    elif file_less(m):
        # Медіа з дерева без файлу (#47). У живих ID немає: його прибрала редакція.
        parts.append(f"{kind} · {_t('media.tree_only')}")
        if m.external_id:
            parts.append(f" `{m.external_id}` ({_t('media.login')})")
    else:
        parts.append(_t(f"media.local.{m.type}"))
    if m.sha256:
        parts.append(f" `{m.sha256[:12]}…`")
    return "".join(parts)


def _person_relations(
    person: Person,
    families_by_id: dict[str, Family],
    person_names: dict[str, str],
) -> dict[str, Any]:
    """Готова структура родинних зв'язків для шаблону person.md.j2.

    Резолвить parent_family/spouse_families у конкретні імена батьків,
    братів/сестер, подружжя й дітей — щоб шаблон не виводив самі IDs.
    Гіпотетичні зв'язки — окремим блоком."""

    def _name(pid: str) -> str:
        return person_names.get(pid, pid)

    def _resolve_family(fid: str | None) -> dict[str, Any] | None:
        if not fid or fid not in families_by_id:
            return None
        fam = families_by_id[fid]
        return {
            "id": fid,
            "husband": (
                {"id": fam.husband, "name": _name(fam.husband)} if fam.husband else None
            ),
            "wife": (
                {"id": fam.wife, "name": _name(fam.wife)} if fam.wife else None
            ),
            "children": [{"id": c, "name": _name(c)} for c in fam.children],
            "hypothetical_husband": (
                {"id": fam.hypothetical_husband, "name": _name(fam.hypothetical_husband)}
                if fam.hypothetical_husband
                else None
            ),
            "hypothetical_wife": (
                {"id": fam.hypothetical_wife, "name": _name(fam.hypothetical_wife)}
                if fam.hypothetical_wife
                else None
            ),
            "hypothetical_children": [
                {"id": c, "name": _name(c)} for c in fam.hypothetical_children
            ],
        }

    def _md_link_person(item: dict[str, Any]) -> str:
        return f'[{item["name"]}](../persons/{item["id"]}.md)'

    def _md_link_family(fid: str) -> str:
        return f'[{fid}](../families/{fid}.md)'

    def _build_branch(parent_fid: str | None, spouse_fids: list[str], hypothetical: bool) -> dict[str, Any]:
        parent_fam = _resolve_family(parent_fid)
        parents: list[dict[str, Any]] = []
        siblings: list[dict[str, Any]] = []
        if parent_fam:
            for slot in ("husband", "wife"):
                if parent_fam[slot]:
                    parents.append(parent_fam[slot])
            if hypothetical:
                for slot in ("hypothetical_husband", "hypothetical_wife"):
                    if parent_fam[slot]:
                        parents.append(parent_fam[slot])
            for ch in parent_fam["children"]:
                if ch["id"] != person.id:
                    siblings.append(ch)
            if hypothetical:
                for ch in parent_fam["hypothetical_children"]:
                    if ch["id"] != person.id and not any(s["id"] == ch["id"] for s in siblings):
                        siblings.append(ch)

        spouses: list[dict[str, Any]] = []
        for fid in spouse_fids:
            fam = _resolve_family(fid)
            if not fam:
                continue
            # Партнер = той з husband/wife, хто не я.
            partner = None
            for slot in ("husband", "wife"):
                p = fam[slot]
                if p and p["id"] != person.id:
                    partner = p
                    break
            if not partner and hypothetical:
                for slot in ("hypothetical_husband", "hypothetical_wife"):
                    p = fam[slot]
                    if p and p["id"] != person.id:
                        partner = p
                        break
            children = list(fam["children"])
            # Гіпотетичні діти — у окрему гілку: для confirmed spouse-родин
            # їх теж треба бачити, але з позначкою.
            hyp_children = [
                c for c in fam["hypothetical_children"]
                if not any(cc["id"] == c["id"] for cc in children)
            ]
            if hypothetical:
                # У гіпотетичному режимі склеюємо все разом — гіп. шлюб, всі діти однаково непідтверджені.
                for c in hyp_children:
                    children.append(c)
                hyp_children = []
            spouses.append(
                {
                    "id": fid,
                    "family_md": _md_link_family(fid),
                    "partner_md": _md_link_person(partner) if partner else "_невідомо_",
                    "children_md": ", ".join(_md_link_person(c) for c in children),
                    "has_children": bool(children),
                    "hypothetical_children_md": ", ".join(_md_link_person(c) for c in hyp_children),
                    "has_hypothetical_children": bool(hyp_children),
                }
            )

        return {
            "parent_family_id": parent_fid,
            "parent_family_md": _md_link_family(parent_fid) if parent_fid else "",
            "parents_md": " і ".join(_md_link_person(p) for p in parents),
            "has_parents": bool(parents),
            "siblings_md": ", ".join(_md_link_person(s) for s in siblings),
            "has_siblings": bool(siblings),
            "spouses": spouses,
            "has_spouses": bool(spouses),
        }

    return {
        "confirmed": _build_branch(
            person.parent_family, person.spouse_families, hypothetical=False
        ),
        "hypothetical": _build_branch(
            person.hypothetical_parent_family,
            person.hypothetical_spouse_families,
            hypothetical=True,
        ),
    }


def _years_label(p: Person) -> str:
    """«1802–1871», «н. 1802», «† 1871»; живому — за правилами `private:`
    (типово десятиліття народження, `dates: none` — нічого)."""
    b, d = _first_year(p, "birth") or _first_year(p, "baptism"), _first_year(p, "death")
    if p.private and not _VIEW.get().exact_years:
        return _t("years.decade", y=int(b) // 10 * 10) if b else ""
    if b and d:
        return f"{b}–{d}"
    if b:
        return _t("years.born", y=b)
    return _t("years.died", y=d) if d else ""


def _card_factory(raw_by_id: dict[str, Person],
                  hidden: frozenset[str]) -> Callable[..., dict[str, Any]]:
    """Картка особи для шаблонів: ім'я, роки, стать, чи є сторінка.

    🔴 Прихований на відкритому сайті — «приватна особа» без ID і років: так
    рядок картки не несе нічого, що чистка чи сторож мусили б вирізати."""
    def card(pid: str | None, hyp: bool = False) -> dict[str, Any]:
        p = raw_by_id.get(pid) if pid else None
        if p is None or pid in hidden:
            return {"id": None, "name": _t("private.person"), "years": "", "sex": "U",
                    "private": True, "hyp": hyp}
        return {"id": p.id, "name": p.primary_name, "years": _years_label(p), "sex": p.sex,
                "private": p.private, "hyp": hyp}
    return card


#: Нерідні зв'язки, що мають підпис за статтю (вітчим/мачуха, пасинок/падчерка).
_GENDERED_REL = frozenset({"step", "adopted", "foster", "guardian"})


def sibling_key(kind: str, sex: str) -> str:
    """Ключ підпису брата чи сестри; стать невідома — підпис без роду."""
    if kind == "other" or (kind == "step" and sex not in ("M", "F")):
        return "rel.other"
    if kind.startswith("half_") and sex not in ("M", "F"):
        kind = kind.removeprefix("half_")
    return f"sib.{kind}" if kind in ("father", "mother") else f"sib.{kind}.{sex}"


def _kin(person: Person, families_by_id: dict[str, Family],
         card: Callable[..., dict[str, Any]],
         raw_by_id: dict[str, Person], siblings_of: kin.SiblingIndex) -> dict[str, Any]:
    """Родина особи картками: батьки, брати й сестри, кожен шлюб із дітьми.

    Підтверджене й гіпотетичне — окремо: гіпотетичний батько не стає поруч із
    підтвердженим, а йде в блок «не верифіковано джерелом»."""

    def birth_key(c: dict[str, Any]) -> tuple[int, str]:
        m = re.search(r"\d{4}", c["years"])
        return (int(m.group(0)) if m else 9999, c["name"])

    def labelled(c: dict[str, Any], fam: Family, child: str, parent: str,
                 as_parent: bool) -> dict[str, Any]:
        """Картка з підписом нерідного зв'язку (#43): «мачуха», «пасинок»."""
        kid = raw_by_id.get(child)
        rel = kin.parent_relation(fam, child, parent, kid)
        # Прихована дитина на відкритому сайті — без «усиновлений»: це відомість
        # про живу людину, а батьків поруч названо на ім'я.
        if rel == "birth" or (c["id"] is None and not as_parent):
            return c
        side = kin.side_of(fam, parent)
        if as_parent:
            key = (f"rel.{rel}.{'M' if side == 'father' else 'F'}"
                   if rel in _GENDERED_REL else f"rel.{rel}")
        else:
            sex = kid.sex if kid else "U"
            key = (f"kid.{rel}.{sex}" if rel in _GENDERED_REL and sex in ("M", "F")
                   else "kid.other")
        return {**c, "rel": _t(key)}

    def parents_of(fid: str | None, hyp_only: bool) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        fam = families_by_id.get(fid) if fid else None
        if not fam:
            return [], []
        if hyp_only:
            parents = [labelled(card(x, True), fam, person.id, x, True)
                       for x in (fam.husband, fam.wife,
                                 fam.hypothetical_husband, fam.hypothetical_wife) if x]
        else:
            parents = [labelled(card(x), fam, person.id, x, True)
                       for x in (fam.husband, fam.wife) if x]
        kids = [*fam.children, *(c for c in fam.hypothetical_children if c not in fam.children)]
        siblings = [card(c, hyp_only or (c in fam.hypothetical_children and c not in fam.children))
                    for c in kids if c != person.id]
        return parents, sorted(siblings, key=birth_key)

    def marriages(fids: list[str], hyp: bool) -> list[dict[str, Any]]:
        out = []
        for fid in fids:
            fam = families_by_id.get(fid)
            if not fam:
                continue
            partner = next((x for x in (fam.husband, fam.wife) if x and x != person.id), None)
            partner_hyp = hyp
            if partner is None:
                partner = next((x for x in (fam.hypothetical_husband, fam.hypothetical_wife)
                                if x and x != person.id), None)
                partner_hyp = partner is not None
            children = [labelled(card(c, hyp), fam, c, person.id, False) for c in fam.children]
            children += [labelled(card(c, True), fam, c, person.id, False)
                         for c in fam.hypothetical_children if c not in fam.children]
            marriage = next((f for f in fam.facts if f.type == "marriage"), None)
            out.append({
                "id": fid,
                "partner": card(partner, partner_hyp) if partner else None,
                "children": sorted(children, key=birth_key),
                "year": _year_text(marriage.date) if marriage else "",
            })
        return out

    def sibling(s: kin.Sibling) -> dict[str, Any]:
        c = card(s.id, s.hypothetical)
        if s.kind == "full" or c["id"] is None:
            return c
        return {**c, "rel": _t(sibling_key(s.kind, c["sex"]))}

    parents, _ = parents_of(person.parent_family, False)
    # Інші батьківські родини (#43): мачуха, вітчим, опікуни — поруч із рідними,
    # кожен із підписом.
    for fid in person.other_parent_families:
        parents += [p for p in parents_of(fid, False)[0]
                    if all(p["id"] != q["id"] or not p["id"] for q in parents)]
    siblings = sorted((sibling(s) for s in siblings_of.of(person.id)), key=birth_key)
    hyp_parents, hyp_siblings = ([], []) if person.hypothetical_parent_family == person.parent_family \
        else parents_of(person.hypothetical_parent_family, True)
    for fid in person.hypothetical_other_parent_families:
        hyp_parents += [p for p in parents_of(fid, True)[0]
                        if all(p["id"] != q["id"] or not p["id"]
                               for q in (*parents, *hyp_parents))]
    return {
        "parents": parents, "siblings": siblings,
        "families": marriages(list(person.spouse_families), False),
        "hyp_parents": hyp_parents, "hyp_siblings": hyp_siblings,
        "hyp_families": marriages([f for f in person.hypothetical_spouse_families
                                   if f not in person.spouse_families], True),
    }


def _life(p: Person, families_by_id: dict[str, Family] | None = None,
          names: dict[str, str] | None = None,
          hidden: set[str] | frozenset[str] = frozenset()) -> list[Fact]:
    """Факти за часом: датовані за датою, без дати — у кінці в порядку картки.

    🔴 Шлюб записано в картці РОДИНИ, а не особи: без цього подія шлюбу з її
    джерелом і доказом була видна лише на сторінці родини, і в «Житті» людини
    шлюбу не було взагалі. Факти власних родин (шлюб, розлучення) додаються
    сюди зі знаком ⚭ та ім'ям другого з подружжя (без відмінка: сайт
    семимовний); родина з прихованим (відкрита збірка) — ні.
    """
    facts = list(p.facts)
    for fid in p.spouse_families if families_by_id else []:
        fam = families_by_id.get(fid) if families_by_id else None
        if fam is None or not fam.facts:
            continue
        partner = fam.wife if fam.husband == p.id else fam.husband
        if partner and partner in hidden:
            continue
        who = (names or {}).get(partner) if partner else None
        for f in fam.facts:
            lead = f"⚭ {who}" if who else ""
            value = "; ".join(x for x in (lead, f.value or "") if x) or None
            facts.append(f.model_copy(update={"value": value}))
    return sorted(facts, key=lambda f: (f.date is None, f.date.value if f.date else ""))


def _fact_crops(facts: list[Fact], project_root: Path, docs_dir: Path,
                allowed: set[str] | None = None, *, pages: bool = True,
                published: set[str] | None = None) -> list[list[dict[str, Any]]]:
    """Вирізка-доказ кожного факту — поруч із самим фактом, а не лише в галереї.

    🔴 Факт зі зноскою на джерело без вирізки змушував читача йти на сайт
    архіву й шукати кадр самому; доказ уже лежить у сторі, тож він стоїть під
    фактом: мініатюра, по кліку — на весь екран. Шлях береться з `note` цитати
    («Доказ: `data/source/citations/…`»). `allowed` (відкрита збірка) — лише
    файли, які галерея сторінки вже публікує: власних правил оприлюднення тут
    немає, щоб не розійтися з ними. Аркуш у підписі — за тими самими правилами, що й у
    виносці (`pages`, `published`): інакше сховане у виносці читалося б під вирізкою.
    """
    from nyshporka.canon import refs
    from nyshporka.canon.check import evidence_refs

    root = refs.citations_dir(project_root)
    out: list[list[dict[str, Any]]] = []
    for f in facts:
        crops: list[dict[str, Any]] = []
        seen: set[str] = set()
        for c in f.citations:
            for ref in sorted(evidence_refs(c.note or "")):
                src = refs.resolve(project_root, ref)
                ext = src.suffix.lower()
                if not src.is_file() or not (ext in _DOC_IMG_EXT or ext == ".pdf"):
                    continue
                try:
                    rel = src.relative_to(root)
                except ValueError:
                    continue      # першоджерело з data/raw на сайт не копіюється
                url = "../assets/citations/" + rel.as_posix()
                if url in seen or (allowed is not None and url not in allowed):
                    continue
                seen.add(url)
                dest = docs_dir / "assets" / "citations" / rel
                if not dest.exists():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dest)
                public = allowed is not None
                leaf = _leaf(c, public=public,
                             pages=pages and (published is None or c.source_id in published))
                crops.append({"url": url, "caption": leaf or (
                                  _doc_label() if public else _humanize_doc_name(src.stem)),
                              "is_img": ext in _DOC_IMG_EXT, "is_pdf": ext == ".pdf"})
        out.append(crops)
    return out


def _search_index(persons: list[Person], place_names: dict[str, str],
                  hyp_by_about: dict[str, list[Hypothesis]] | None = None) -> list[dict[str, Any]]:
    """Покажчик для пошуку осіб на сайті: лише ті, хто має сторінку.

    Приватному (у приватній збірці) — десятиліття, як на його сторінці."""
    out = []
    for p in persons:
        primary = p.primary_name
        alt = sorted({n.form for n in p.names if n.form and n.form != primary})
        place = _first_place_id(p, "birth") or _first_place_id(p, "baptism")
        entry: dict[str, Any] = {"id": p.id, "n": primary, "a": alt, "y": _years_label(p),
                                 "s": p.sex, "p": place_names.get(place, "") if place else ""}
        open_h = [h for h in (hyp_by_about or {}).get(p.id, []) if h.status != "closed"]
        if open_h:
            entry["h"] = len(open_h)
        out.append(entry)
    return out


def _render_hypotheses(env: Environment, docs_dir: Path, hypotheses: list[Hypothesis],
                       card: Callable[..., dict[str, Any]], families_by_id: dict[str, Family],
                       place_names: dict[str, str], sources_by_id: dict[str, Source],
                       published: set[str]) -> None:
    """Сторінка на кожну гіпотезу і покажчик за станом."""
    out_dir = docs_dir / "hypotheses"
    known = {h.id for h in hypotheses}
    tpl = env.get_template("hypothesis.md.j2")

    def family_name(fid: str) -> str:
        f = families_by_id.get(fid)
        names = [card(x)["name"] for x in (f.husband, f.wife) if x] if f else []
        return " × ".join(names) or _t("family.of", id=fid)

    for h in hypotheses:
        about: dict[str, list[dict[str, Any]]] = {"persons": [], "families": [], "places": []}
        for x in h.about:
            if x in families_by_id:
                about["families"].append({"id": x, "name": family_name(x)})
            elif x in place_names:
                about["places"].append({"id": x, "name": place_names[x]})
            elif not x.startswith(("F", "PL")):
                about["persons"].append(card(x))
        used = []
        for sid in dict.fromkeys(c.source_id for c in h.citations):
            if sid in sources_by_id:
                used.append({"id": sid, "withheld": sid not in published,
                             "title": _t('source.withheld') if sid not in published
                             else sources_by_id[sid].title})
        (out_dir / f"{h.id}.md").write_text(
            tpl.render(h=h, about=about, status_label=hypothesis_status(_LANG.get())[h.status],
                       versus=[v for v in h.versus if v in known], all_sources=used),
            encoding="utf-8")
    groups = [{"status": st, "label": label,
               "members": [h for h in hypotheses if h.status == st]}
              for st, label in hypothesis_status(_LANG.get()).items()]
    (out_dir / "index.md").write_text(
        env.get_template("_index_hypotheses.md.j2").render(
            hypotheses=hypotheses, groups=[g for g in groups if g["members"]]),
        encoding="utf-8")


def _site_photos(raw_tree: dict[str, Any], project_root: Path, assets_dir: Path,
                 public: bool, drop: set[str] | None = None) -> None:
    """Фото вузлів дерева, придатні для сайту.

    Відкрита версія — без фото взагалі: родинні знімки й так не публікуються, а
    підписані посилання MyHeritage протухають. Приватна — локальний файл
    копіюється в `assets/photos/`, зовнішнє посилання лишається як є."""
    for n in raw_tree.get("nodes", []):
        url = n.get("photo_url")
        keep: str | None = None
        # Приватному дерево фото не покаже (`_anon`), тож і файла поруч бути
        # не мусить: консоль віддала б його за прямою адресою.
        # `drop` — чиїх фото не показувати (живі без `media: true`); без нього —
        # усіх приватних, як завжди.
        no_photo = n.get("private") if drop is None else n.get("id") in drop
        if url and not public and not no_photo:
            if url.startswith(("http://", "https://")):
                keep = url
            else:
                src = (project_root / url).resolve()
                if src.is_file() and src.suffix.lower() in _DOC_IMG_EXT:
                    dest = assets_dir / "photos" / f"{n['id']}{src.suffix.lower()}"
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dest)
                    keep = f"assets/photos/{dest.name}"
        n["photo_url"] = keep
        n["has_photo"] = keep is not None


def _places_related(places: list[Place], persons: list[Person]) -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = {pl.id: [] for pl in places}
    for p in persons:
        for f in p.facts:
            if f.place_id and f.place_id in result:
                ctx_date = _year_text(f.date) or "—"
                result[f.place_id].append(
                    {
                        "id": p.id,
                        "name": p.primary_name,
                        "context": f"{_fact_context(f.type)} ({ctx_date})",
                    }
                )
    return result


def _sources_referenced(
    sources: list[Source], persons: list[Person], names: dict[str, str]
) -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = {s.id: [] for s in sources}
    for p in persons:
        for f in p.facts:
            for c in f.citations:
                if c.source_id in result:
                    result[c.source_id].append(
                        {
                            "person_id": p.id,
                            "person_name": names.get(p.id, p.id),
                            "fact_type": f.type,
                        }
                    )
    return result


def _fact_context(fact_type: str) -> str:
    key = f"ctx.{fact_type}"
    return _t(key) if key in I18N.S[I18N.DEFAULT] else fact_type

#: Що лишається у вузлі прихованої чи приватної особи: лише структура дерева.
#: Білий перелік, а не чорний: нове поле вузла, додане колись у reindex, не
#: витече само — його треба буде дозволити тут явно.
_NODE_KEEP = {"id", "parent_ids", "child_ids", "spouse_ids", "sibling_ids", "parent_family_id",
              "spouse_family_ids", "generation", "branch_id", "era_index", "is_root",
              "private", "ancestor_count", "descendant_count"}


def _redact_kin(nodes: list[dict[str, Any]], links: list[dict[str, Any]],
                closed: set[str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Без типу споріднення закритих людей: «усиновлений», «єдинокровний» — теж
    відомість про них, хоч вузол і без імені. Топологія лишається."""
    out = []
    for n in nodes:
        if "sibling_rel" in n:
            rel = {k: v for k, v in n["sibling_rel"].items() if k not in closed}
            n = {k: v for k, v in n.items() if k != "sibling_rel"}
            if rel and n.get("id") not in closed:
                n["sibling_rel"] = rel
        out.append(n)
    return out, [{k: v for k, v in x.items() if k != "relation"}
                 if x.get("relation") and x.get("target") in closed else x for x in links]


_PRIVATE_NAME = "(приватна особа)"


def _anon(n: dict[str, Any], hidden: set[str] | frozenset[str]) -> dict[str, Any]:
    """Приватний у приватній версії — з десятиліттям; прихований — без жодного року."""
    out = {k: v for k, v in n.items() if k in _NODE_KEEP}
    keep_decade = n.get("id") not in hidden
    out.update({"name": _PRIVATE_NAME, "anon": True, "initials": "?", "photo_url": None, "has_photo": False,
                "photo_stale_risk": False, "fact_count": 0,
                "birth": n.get("birth_decade") if keep_decade else None,
                "death": n.get("death_decade") if keep_decade else None})
    return out


def _living_view(n: dict[str, Any], view: PrivateView = STRICT) -> dict[str, Any]:
    """Живий у приватній збірці: ім'я, стать, зв'язки, роки за правилами `view`
    (типово до десятиліття).

    Білий перелік, як і в `_anon`: нове поле вузла саме не потрапить на сайт.
    Без кількості фактів; фото — лише з `media: true`."""
    out = {k: v for k, v in n.items() if k in _NODE_KEEP | {"name", "sex", "initials", "sibling_rel"}}
    keep_photo = view.media and bool(n.get("has_photo"))
    no_dates = view.dates == "none"
    out.update({"photo_url": n.get("photo_url") if keep_photo else None,
                "has_photo": keep_photo, "photo_stale_risk": False, "fact_count": 0,
                # Підпис вузла: «1970s» з reindex для десятиліття, точний рік — для full/year.
                "birth": _node_year(n, "birth", view), "death": _node_year(n, "death", view),
                "birth_decade": None if no_dates else n.get("birth_decade"),
                "death_decade": None if no_dates else n.get("death_decade")})
    if no_dates:
        # Епоха мапи — теж рік, лише грубіший.
        out["era_index"] = None
    return out


_decade_view = _living_view


def _node_year(n: dict[str, Any], key: str, view: PrivateView) -> Any:
    if view.dates == "none":
        return None
    return n.get(f"{key}_decade") if view.dates == "decade" else n.get(key)


def _redact_node(n: dict[str, Any], hidden: set[str] | frozenset[str], public: bool,
                 living: set[str] | frozenset[str] = frozenset(),
                 view: PrivateView = STRICT) -> dict[str, Any]:
    """Прихований — завжди анонім; живий — анонім у відкритій збірці, а в
    приватній видимий за правилами `view` (контракт приватної версії)."""
    if n.get("id") in hidden or (public and n.get("private")):
        return _anon(n, hidden)
    if n.get("private") or n.get("id") in living:
        return _living_view(n, STRICT if public else view)
    return n


def _closed_event(e: Any, private: set[str],
                  closed_families: dict[str, set[str]], view: PrivateView = STRICT) -> bool:
    """Подія живого чи прихованого — або шлюб родини, де такий є.

    Подія шлюбу висить на чоловікові (`husband or wife`), тож за `person_id` її
    не впізнати, коли живою є дружина. Старий похідний файл без `family_id` —
    шлюб кожного з подружжя закритої родини: грубо, але точна дата не втече."""
    if not isinstance(e, dict):
        return False
    if view.exact_years and view.fact_allowed(e.get("fact_type")):
        # Приватна збірка з точними роками живих (`dates: full|year`) подію
        # показує: рік у ній не точніший за сторінку.
        return False
    if e.get("person_id") in private:
        return True
    if e.get("fact_type") != "marriage":
        return False
    fid = e.get("family_id")
    if fid is not None:
        return fid in closed_families
    return any(e.get("person_id") in m for m in closed_families.values())


def closed_families_with(closed_families: dict[str, set[str]] | None,
                         who: set[str] | frozenset[str]) -> dict[str, set[str]]:
    """Ті з закритих родин, де є хтось із `who`."""
    return {fid: m for fid, m in (closed_families or {}).items() if m & set(who)}


def _redact_graph(raw: dict[str, Any], hidden: set[str] | frozenset[str] = frozenset(),
                  public: bool = True,
                  closed_families: dict[str, set[str]] | None = None,
                  living: set[str] | frozenset[str] = frozenset(),
                  view: PrivateView = STRICT) -> dict[str, Any]:
    """graph.json для сайту: у відкритій збірці приватні й приховані — вузли без
    імені й років; у приватній — лише приховані (живі за правилами `view`)."""
    view = STRICT if public else view
    private = ({n["id"] for n in raw.get("nodes", []) if n.get("private")} | set(hidden)
               | set(living))
    nodes = [_redact_node(n, hidden, public, living, view) for n in raw.get("nodes", [])]
    # Прихованого не показує жоден `view`: його подія відкидається завжди.
    events = [e for e in raw.get("events", [])
              if not _closed_event(e, set(hidden), closed_families_with(closed_families, hidden))
              and not _closed_event(e, private, closed_families or {}, view)]
    nodes, links = _redact_kin(nodes, raw.get("links", []), private if public else set(hidden))
    return {"nodes": nodes, "links": links, "events": events}


def _redact_tree_graph(raw: dict[str, Any], hidden: set[str] | frozenset[str] = frozenset(),
                       public: bool = True,
                       closed_families: dict[str, set[str]] | None = None,
                       living: set[str] | frozenset[str] = frozenset(),
                       view: PrivateView = STRICT) -> dict[str, Any]:
    """tree.json для сайту: приватні й приховані — вузли без імені й років,
    родини з ними — без року шлюбу, їхні події — геть. Топологія лишається,
    інакше дерево розривається."""
    view = STRICT if public else view
    private = ({n["id"] for n in raw.get("nodes", []) if n.get("private")} | set(hidden)
               | set(living))
    nodes = [_redact_node(n, hidden, public, living, view) for n in raw.get("nodes", [])]
    show_year = view.exact_years and view.fact_allowed("marriage")
    families = []
    for f in raw.get("families", []):
        members = {f.get(k) for k in ("husband_id", "wife_id", "hypothetical_husband_id",
                                      "hypothetical_wife_id")}
        members |= set(f.get("children_ids") or []) | set(f.get("hypothetical_children_ids") or [])
        families.append({**f, "marriage_year": None}
                        if members & set(hidden) or (members & private and not show_year) else f)
    events = [e for e in raw.get("events", [])
              if not _closed_event(e, set(hidden), closed_families_with(closed_families, hidden))
              and not _closed_event(e, private, closed_families or {}, view)]
    nodes, links = _redact_kin(nodes, raw.get("links", []), private if public else set(hidden))
    meta = dict(raw.get("meta") or {})
    meta["redacted"] = True
    return {"meta": meta, "generations": raw.get("generations", {"min": 0, "max": 0}),
            "nodes": nodes, "links": links, "families": families,
            "events": events}
