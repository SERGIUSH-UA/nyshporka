"""🗺🏛 Операції довідників: газетир, реєстр опису фонду, стан каталогу.

Три вкладки дослідницької консолі, яких у продуктовому застосунку не було:
«🗺 Газетир», «🏛 Фонди» і стан довідників. Тут вони з'являються так, як
належить у цьому пакеті, — **операціями, а не роутами**: один опис живить
браузер, командний рядок і агента, тож три обличчя не можуть розійтись у
відповідях.

Чому це окремий модуль, а не хвіст `ops_builtin`: домен у них спільний і
самостійний (довідники про архів, а не про нашу роботу), і читаються вони разом.

🔑 **Головна відмінність від решти операцій — покриття.** Кожна відповідь тут
несе `coverage`: у чому саме шукали і якого воно зрізу. Без цього «нічого не
знайдено» не відрізнити від «ніде не шукали», а в генеалогії ця плутанина
найдорожча — «немає» закриває напрям пошуку.
"""
from __future__ import annotations

import contextlib
import re
from typing import Any

from pydantic import BaseModel, Field

from nyshporka.core import casekey
from nyshporka.core.envelope import ALERT, CoverageItem, Envelope, fail, ok
from nyshporka.core.ops import NoArgs, op

# 🔴 усі операції цього модуля — `agent=False`, і це не забудькуватість.
#
# Стартовий перелік агента (`nysh ops --agent`) тримається коротким: далі
# модель перестає дочитувати описи й починає вгадувати.
#
# Тому довідники з'являються в браузері й командному рядку (де переліку ніхто не
# «дочитує», і зайвий пункт нічого не псує), а агентська поверхня лишається
# незмінною. Це свідома неповнота, а не недогляд.
#
# ⚠ Питання «що саме має бути серед вісімнадцяти» — не моє: газетир, можливо,
# цінніший для агента за котрийсь із наявних tool'ів, але вирішувати, кого
# посунути, має власник. Природний кандидат на злиття — наявний
# `catalog.search` («де взагалі є щось про моє село»): він відповідає на ТЕ саме
# питання, тільки не заглядаючи в газетир, тобто сьогодні мовчить про найкращу
# доступну відповідь.


def _coverage_of(answer: Any) -> list[CoverageItem]:
    """`catalog.query.Answer.coverage` → покриття конверта."""
    return [CoverageItem(source=c.pack_id, taken=c.taken, rows=c.rows,
                         scope=c.scope) for c in answer.coverage]


def _outside(domain: str, dim: str, value: str) -> list[str] | None:
    """Задекларовані значення виміру, якщо `value` серед них немає; інакше `None`.

    `None` і тоді, коли пак цього виміру не декларує: порівнювати ні з чим, і
    назвати запит «поза покриттям» означало б вигадати межу.
    """
    from nyshporka.catalog.store import scope_values

    if not value:
        return None
    declared = scope_values(domain, dim)
    if declared is None or value in declared:
        return None
    return declared


#: Скільки фондів збирач газетира кладе в `coverage_scope` (`LIMIT 200`). Коли
#: їх стільки, перелік обрізаний, і відсутність фонду в ньому нічого не значить.
_GEOG_FOND_SCOPE_LIMIT = 200


def _warn_geog_scope(env: Envelope, a: GeogFindArgs) -> None:
    """Нуль газетира, що вийшов за межі пака, мусить це назвати.

    🔴 Фільтри звіряються з тим, що пак сам про себе декларує, і лише там, де
    звірка чесна: розділ — завжди; фонд — лише коли перелік фондів у паку не
    обрізаний збирачем; повіт — наявністю хоч одного поселення, бо виміру
    «повіт» у `coverage_scope` немає. Вільна назва села не звіряється: регіону
    в ній немає.
    """
    from nyshporka.catalog.query import uezd_known
    from nyshporka.catalog.store import scope_values

    outside = _outside("geog", "section", a.section)
    if outside is not None:
        env.warn("outside_pack_scope",
                 f"розділу «{a.section}» у паках газетира немає — є: "
                 f"{', '.join(outside)}; нуль тут про фільтр, а не про село")
    if a.fond:
        fonds = scope_values("geog", "fond")
        if (fonds is not None and len(fonds) < _GEOG_FOND_SCOPE_LIMIT
                and a.fond not in fonds):
            env.warn("outside_pack_scope",
                     f"фонду {a.fond} у паках газетира немає — нуль тут про фільтр, "
                     f"а не про село")
    if a.uezd and not uezd_known(a.uezd):
        env.warn("outside_pack_scope",
                 f"повіту чи губернії «{a.uezd}» газетир не знає жодним поселенням — "
                 f"це межа довідника, а не відповідь про село; шукати в каталогах, "
                 f"що накривають цей регіон (`nysh find`)")


# ── 🗺 газетир: від села до справ по всіх фондах ─────────────────────────────
#
# 🔑 Зворотний напрям до реєстру опису, і найчастіше починають саме з нього:
# людина знає село, а не фонд. Реєстр опису на це відповісти не може — він знає
# один фонд і мовчить про сусідні.

class GeogFindArgs(BaseModel):
    q: str = Field(default="", description="назва села: укр, рос або латинкою")
    uezd: str = Field(default="", description="повіт або губернія")
    fond: str = Field(default="", description="лише де є справи цього фонду")
    section: str = Field(default="",
                         description="church | decanats | rabbinate; "
                                     "порожньо — усі конфесії")
    limit: int = Field(default=40, ge=1, le=200)


@op("geog.find", summary="Де взагалі є метрики цього села — по всіх фондах архіву",
    args=GeogFindArgs, mutates=False, section="material",
    skill="find-parish",
    when="де є метрики цього села — по всіх фондах архіву")
def geog_find(a: GeogFindArgs) -> Envelope:
    """Пошук поселення в довідниках.

    🕍 Конфесія — фільтр, а не три окремі газетири. Метрики православної
    громади, костелу й рабинату одного містечка лежать у різних фондах
    (Бердичів — 283, 95 і 1), тож шукати лише в православному розділі означає
    систематично не бачити двох третин. Дефолт — усі розділи.
    """
    from nyshporka.catalog.query import CatalogMissing, find_places

    try:
        ans = find_places(a.q, limit=a.limit, uezd=a.uezd, fond=a.fond,
                          section=a.section)
    except CatalogMissing as exc:
        # 🔴 Відмова, а не порожній список. Джерело, яке не може шукати, не
        # додає нуль до суми: «такого села немає в жодному фонді» закрило б
        # напрям назавжди, тоді як насправді просто не поставлено довідник.
        return fail(str(exc))
    env = ok({"places": ans.rows, "shown": len(ans.rows)})
    env.covered_by(_coverage_of(ans))
    if not ans.rows:
        env.warn("nothing_found",
                 "у переглянутих довідниках такого поселення немає — це їхня "
                 "межа, а не відповідь про архів у цілому")
        _warn_geog_scope(env, a)
    else:
        env.suggest("geog.card",
                    "подивитись усі справи поселення й що з них у нас є")
    return env


class GeogCardArgs(BaseModel):
    card: str = Field(description="ідентифікатор картки або назва села")
    confusers: bool = Field(default=True,
                            description="показати схожі назви, які плутає фаззі")


#: Тип поселення в кінці рядка газетира: «с.», «сл.», «м-ко», «м.», «х.», «мст.»
#: — із зірочкою чи без, бо зріз несе позначки укладача («Чайківка, с.*»).
_SETTLEMENT_TAIL = re.compile(r"\s+(с|c|сл|м|м-ко|мст|х)\.?\*?$")


def _place_word(place: dict[str, Any]) -> str:
    """Назва села для пошуку в чужих каталогах — без типу й без варіантів.

    🔴 Газетир пише «Вірмени (Армяни), с.», а каталоги шукають підрядком
    заголовка: з типом і дужками такий запит не збігся б ні з чим, і порада
    «пошукати, де їх узяти» привела б до нуля, якого ніхто не шукав.
    """
    raw = str(place.get("village_uk") or "")
    word = re.split(r"[,(]", raw, maxsplit=1)[0]
    return _SETTLEMENT_TAIL.sub("", word.strip().rstrip("*").strip())


@op("geog.card", summary="Картка поселення: церква, усі справи, що з них у нас є",
    args=GeogCardArgs, mutates=False, section="material",
    skill="find-parish",
    when="картка села: церква, усі справи про нього, що з них у нас")
def geog_card(a: GeogCardArgs) -> Envelope:
    from nyshporka.catalog.query import (
        CatalogMissing,
        confusers,
        find_places,
        place_card,
    )

    card = a.card
    try:
        if not card.endswith(".xml"):
            found = find_places(card, limit=1)
            if not found.rows:
                env = ok({"place": None})
                env.covered_by(_coverage_of(found))
                env.warn("not_found", f"поселення «{a.card}» у довідниках немає")
                return env
            card = found.rows[0]["card"]
        ans = place_card(card)
    except CatalogMissing as exc:
        return fail(str(exc))

    if not ans.rows:
        env = ok({"place": None})
        env.covered_by(_coverage_of(ans))
        env.warn("not_found", "; ".join(ans.partial) or "картки немає")
        return env

    place = ans.rows[0]
    if a.confusers:
        # ⚠ Не прикраса: у каталозі поруч стоять М'ястківка, М'яколовичі й
        # М'якохід — усі з метриками XVIII ст. Побачити цей список до пошуку
        # дешевше, ніж потім розбирати, чому «знайшлось» не те село.
        place["confusers"] = confusers(card).rows
    env = ok({"place": place})
    env.covered_by(_coverage_of(ans))
    n_all = len(place.get("cases") or [])
    if n_all and not int(place.get("n_on_disk") or 0):
        env.suggest("catalog.search",
                    f"жодної з {n_all} справ цього поселення в нас немає — "
                    f"пошукати, де їх узяти",
                    args={"q": _place_word(place)})
    loc = place.get("location")
    if loc and loc.get("lat") is not None:
        if loc.get("how") == "ambiguous":
            env.warn("location_ambiguous",
                     f"однойменних поселень в області кілька ({len(loc.get('candidates') or [])}), "
                     "точку взято від першого — звірити район")
        env.suggest("geog.near", "сусідні села газетира в колі навколо цієї точки")
        env.suggest("church.near", "церкви ~1772 навколо цієї точки")
    return env


class GeogNearArgs(BaseModel):
    at: str = Field(description="центр кола: картка газетира (…xml), назва села "
                                "або «широта,довгота»")
    km: float = Field(default=15.0, gt=0, le=200, description="радіус, км")
    section: str = Field(default="",
                         description="church | decanats | rabbinate; порожньо — усі")
    limit: int = Field(default=100, ge=1, le=1000)


@op("geog.near", summary="Сусідні села газетира в колі — одразу з числом справ",
    args=GeogNearArgs, mutates=False, section="material",
    skill="find-parish",
    when="сусідні села в колі — одразу з числом справ")
def geog_near(a: GeogNearArgs) -> Envelope:
    """Коло по газетиру: які поселення з книгами в архіві лежать поруч.

    🔑 Відмінність від `parish.near` (покажчик) і `church.near` (1772):
    тут рядки — картки газетира ЦДІАК, тобто села, у яких книги ВЦІЛІЛИ й
    відомо де. Точки беруться з пака `places`; село без точки (немає в
    Wikidata або не зшилось за областю) у коло не потрапляє — знаменник
    каналу саме такий, і він названий у покритті.
    """
    import re as _re

    from nyshporka.catalog.query import (
        CatalogMissing,
        find_places,
        locate,
        places_near,
    )

    center: dict[str, Any] = {}
    try:
        at = a.at.strip()
        m = _re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*[,;]\s*(-?\d+(?:\.\d+)?)\s*", at)
        if m:
            center = {"lat": float(m.group(1)), "lng": float(m.group(2)), "how": "точка"}
        else:
            card = at
            if not at.endswith(".xml"):
                found = find_places(at, limit=1).rows
                if not found:
                    return fail(f"поселення «{at}» у газетирі немає")
                card = found[0]["card"]
            loc = locate(card)
            if not loc or loc.get("lat") is None:
                return fail(f"у картки {card} немає точки: у паку `places` такого "
                            "села в цій області немає або воно неоднозначне — "
                            "задай центр як «широта,довгота»")
            center = {"lat": loc["lat"], "lng": loc["lng"], "card": card,
                      "how": f"{loc.get('name_uk') or card} ({loc['qid']}, {loc['how']})"}
        ans = places_near(center["lat"], center["lng"], km=a.km, limit=a.limit,
                          section=a.section)
    except CatalogMissing as exc:
        return fail(str(exc))
    rows = [r for r in ans.rows if r["card"] != center.get("card")]
    env = ok({"center": {**center, "km": a.km}, "places": rows,
              "n_cases": sum(int(r.get("n_cases") or 0) for r in rows)})
    env.covered_by(_coverage_of(ans))
    env.warn("geo_denominator",
             "у коло входять лише села газетира, що дістали точку з Wikidata "
             "за назвою й областю; село без точки тут не з'явиться")
    if any(r.get("how") == "ambiguous" for r in rows):
        env.warn("ambiguous",
                 "у частини сіл точка від першого з однойменних в області — "
                 "позначено `how=ambiguous`")
    if len(rows) >= a.limit:
        env.warn("ceiling", f"видача обрізана стелею {a.limit} — звузь радіус")
    env.suggest("church.near", "ті самі координати — церкви ~1772 в колі")
    env.suggest("parish.near", "ті самі координати — справи покажчика в колі")
    return env


# ── 📜 перейменування поселень за актами: geog.renamed ───────────────────────

class GeogRenamedArgs(BaseModel):
    q: str = Field(description="назва поселення — стара або нова (М'ястківка, Городківка)")
    oblast: str = Field(default="", description="область акта чи сучасна, початок назви "
                                                "(«Одеськ», «Ізмаїльськ»); порожньо — усі")
    limit: int = Field(default=50, ge=1, le=500)


@op("geog.renamed", summary="Як село звалось раніше і за яким актом його перейменовано",
    args=GeogRenamedArgs, mutates=False, section="material",
    skill="find-parish",
    when="стара чи нова назва села: коли й яким актом перейменовано")
def geog_renamed(a: GeogRenamedArgs) -> Envelope:
    """Перейменування за назвою — старою чи новою — з актом у кожному рядку.

    🔴 Джерело кожного рядка — документ: указ Президії ВР УРСР, постанова
    Верховної Ради України або каталог ЦДІАК. Другі назви Вікіданих сюди не йдуть.
    🔴 Нуль — межа набору, а не «село не перейменовували»: актів до 1945 року й
    окремих постанов 1947–2014 років у ньому немає.
    """
    from nyshporka.karta import pereimenuvannia as P

    def _v_oblasti(p: P.Pereimenuvannia) -> bool:
        return any(o.lower().startswith(a.oblast.strip().lower())
                   for o in (p.oblast, *P.nastupnytsi(p.oblast)))

    usi = [p for p in P.za_nazvoiu(a.q) if not a.oblast.strip() or _v_oblasti(p)]
    usi.sort(key=lambda p: (p.oblast, p.raion, p.data))
    rows = [{"stara": p.stara, "nova": p.nova, "typ": p.typ, "raion": p.raion,
             "oblast": p.oblast, "data": p.data, "vyd": p.vyd, "akt": p.akt,
             "drukovano": p.drukovano, "url": p.url, "qid": p.qid}
            for p in usi[:a.limit]]
    env = ok({"q": a.q, "renames": rows})
    env.covered_by([CoverageItem(source="pereimenuvannia", taken=P.ZRIZ,
                                 rows=len(P.usi()), scope=P.OBSIAH)])
    if not rows:
        env.warn("nothing_found",
                 "у зібраних актах такої назви немає — це не означає, що село не "
                 "перейменовували: " + P.OBSIAH)
    else:
        if len({(r["oblast"], r["raion"]) for r in rows}) > 1:
            env.warn("namesakes",
                     "однойменні села різних районів — звір район і область акта зі своїм")
        if any(not r["qid"] for r in rows):
            env.warn("no_place",
                     "рядок без `qid`: сучасного поселення не знайдено однозначно "
                     "(село зникло, перейменоване вдруге або має тезок у районі)")
        env.suggest("geog.find", "метрики села шукати й за старою назвою з акта")
    if len(usi) > a.limit:
        env.warn("ceiling", f"видача обрізана стелею {a.limit} — додай область")
    return env


# ── 🗂 стан довідників ───────────────────────────────────────────────────────
@op("catalog.packs", summary="Які довідники встановлено і якого вони зрізу",
    mutates=False, section="material",
    tier="rare")
def catalog_packs(_: NoArgs) -> Envelope:
    """Стан каталогу — щоб «нічого не знайдено» можна було пояснити.

    ⚠ Зіпсовані паки не ховаються: «немає» і «зіпсоване» лікуються по-різному
    (перше встановленням, друге — повторним), і плутати їх означає радити не те.
    """
    from nyshporka.catalog import store
    from nyshporka.catalog.query import pack_archive

    packs = store.installed()
    rows = [{"pack_id": p.pack_id, "domain": p.domain, "taken": p.taken,
             "rows": p.rows, "size": p.size, "note": p.note,
             "archive_label": pack_archive(p.pack_id)[1],
             "state": "ok" if p.ok else "broken", "problem": p.problem}
            for p in packs]
    env = ok({"packs": rows, "dir": str(store.catalog_dir()),
              "domains": sorted({p.domain for p in packs if p.ok})})
    if not packs:
        env.warn("no_catalog",
                 "довідників немає — пошук по каталогах архівів недоступний")
    for p in packs:
        if not p.ok:
            env.warn("pack_broken", f"{p.pack_id}: {p.problem}")
    return env


# ── 🏛 реєстр опису фонду: «що взагалі існує в архіві» ───────────────────────
#
# Третє сховище поруч із бібліотекою («що ми маємо») і реєстром справ («що ми
# зробили»). Плутати їх не можна: «справи немає» з бібліотеки означає «не
# завантажено», а з реєстру опису — «в архіві не існує».

class FondRowsArgs(BaseModel):
    fond: str = Field(description="ідентифікатор фонду зі `fond.list`")
    opys: str = ""
    q: str = Field(default="", description="підрядок у заголовку справи")
    surname: str = Field(default="",
                         description="прізвище з алфавітки архіву — зворотний "
                                     "напрям «від прізвища до справи»")
    year: str = Field(default="", description="рік або діапазон «1840-1860»")
    uezd: str = ""
    state: str = Field(default="",
                       description="disk | todo | film | mirror_only | order | scan; `film` = вільна плівка FS (качається за DGS), `order` = каналу немає зовсім")
    spr: str = Field(default="", description="номер справи — точковий вхід із "
                                             "бібліотеки чи газетира")
    limit: int = Field(default=50, ge=1, le=500,
                       description="скільки рядків віддати; `page_size` сильніший")
    page: int = Field(default=0, ge=0, le=10_000, description="сторінка видачі")
    page_size: int = Field(default=0, ge=0, le=200,
                           description="розмір сторінки; 0 — узяти `limit`")


@op("fond.list", summary="Які фонди описано: скільки справ, скільки вже в нас",
    mutates=False, section="material",
    skill="keep-fond",
    when="які фонди описано і скільки їхніх справ уже в нас")
def fond_list(_: NoArgs) -> Envelope:
    from nyshporka.fonds import registry as R

    try:
        found = R.discover_fonds()
    except Exception as exc:
        return fail(f"реєстри описів недоступні ({type(exc).__name__}: {exc})")
    out = []
    for f in found:
        rows = R.load_rows(f["id"])
        live = R.live_on_disk(f["repo"], f["fond"])
        s = R.summarize(rows, live)
        out.append({"id": f["id"], "label": f["label"], "repo": f["repo"],
                    "fond": f["fond"], "rows": s["rows"],
                    "on_disk": s["on_disk_live"], "todo": s["todo"],
                    "scans": s["commons"] + s["mirror_only"],
                    # 🔴 Зведення цілком. `summarize` рахує вісімнадцять
                    # показників в одному проході, а віддавалось чотири — тож
                    # екран не міг сказати ні скільки справ обрізає дзеркало,
                    # ні скільки номерів відновлено між якорями, ні скільки
                    # справ має прізвища з алфавітки. Це не «додаткові дані»:
                    # саме ними вирішують, чи має сенс замовляти документ.
                    "summary": s,
                    "schema": f.get("schema") or "",
                    # Чи є супутні файли — щоб екран не обіцяв того, чого немає.
                    "has_coverage": bool(f.get("has_coverage")),
                    "has_conflicts": bool(f.get("has_conflicts")),
                    "has_alfavitka": bool(f.get("has_alfavitka")),
                    # 🗂 Звідки реєстр: зібраний тут чи взятий із Супряги, і
                    # станом на коли — щоб узяте не читалось як своє свіже.
                    "source": f.get("source") or "disk",
                    "pushed_at": f.get("pushed_at")})
    env = ok({"fonds": out, "shown": len(out)})
    if not out:
        env.warn("no_registries",
                 "жодного реєстру опису немає")
        # 🔴 Порада мусить вести туди, де це лікується. Доти вона кликала
        # `catalog.packs` — довідники газетира, які до опису фонду стосунку не
        # мають: відповідь була не на те питання, а виглядала як відповідь.
        env.suggest("registry.remote",
                    "які реєстри опису вже є в Супрязі — узяти готовий")
        env.suggest("registry.collectors",
                    "чим збирати опис фонду на цій машині")
    return env


@op("fond.rows", summary="Справи фонду за описом: що існує, що вже завантажено",
    args=FondRowsArgs, mutates=False, section="material",
    skill="keep-fond",
    when="справи фонду за описом: що існує, що вже завантажено")
def fond_rows(a: FondRowsArgs) -> Envelope:
    from nyshporka.fonds import registry as R

    found = {f["id"]: f for f in R.discover_fonds()}
    f = found.get(a.fond)
    if f is None:
        known = ", ".join(sorted(found)) or "(жодного)"
        return fail(f"фонду «{a.fond}» немає серед реєстрів опису. Є: {known}")

    rows = R.load_rows(a.fond)
    live = R.live_on_disk(f["repo"], f["fond"])
    conf = R.conflicts_index(a.fond)
    # 🔴 Кадри на диску — четвертим аргументом `row_status`. Без них прапорець
    # `partial` («завантажено меншу частину справи») не виставлявся ніколи:
    # гілка в `registry.row_status` є, поріг `_PARTIAL_RATIO` є, CLI цей
    # аргумент передає — а операція мовчала, тобто недовантажена справа
    # виглядала так само, як повна.
    frames = R.live_frames(f["repo"], f["fond"])
    sel = R.filter_rows(rows, opys=a.opys, q=a.q, surname=a.surname, year=a.year,
                        uezd=a.uezd, state=a.state, live=live)
    if a.spr:
        # Точковий вхід із бібліотеки чи газетира: там уже знають номер справи,
        # і шукати його підрядком у заголовку означало б не знайти нічого.
        want = a.spr.strip().lower()
        sel = [r for r in sel if str(r.get("spr") or "").strip().lower() == want]
    size = a.page_size or a.limit
    start = max(0, a.page) * size
    out = []
    for r in sel[start:start + size]:
        st = R.row_status(r, live, conf, frames)
        out.append({"shifra": r.get("shifra"), "opys": r.get("opys"),
                    "spr": r.get("spr"), "title": r.get("title"),
                    # 🔴 Номер і літера — різні поля, і зводити їх в одне
                    # не можна: «40» і «40е» це різні книги, а реєстр
                    # шукає рядок саме за парою. Доти наверх ішов лише
                    # склеєний `spr`, і будь-який споживач, якому треба
                    # знайти рядок, розбирав його рядковими операціями
                    # заново — тобто з певною ймовірністю не знаходив.
                    "spr_int": r.get("spr_int"),
                    "spr_letter": r.get("spr_letter") or "",
                    # 🔴 Спільний ключ трьох реєстрів. Складається тут, поруч
                    # із джерелом `repo`/`fond`, а не в браузері: складений на
                    # тому боці, він розійшовся б із бібліотечним тихо, і
                    # кнопка «показати в бібліотеці» відкривала б порожньо.
                    "key": casekey.make(f["repo"], f["fond"], r.get("opys"), r.get("spr")) or "",
                    "repo": f["repo"], "fond": f["fond"],
                    "year_from": r.get("year_from"), "year_to": r.get("year_to"),
                    "folios": r.get("folios"), "fs_film": r.get("fs_film"),
                    # 🔴 Плівка — окремий канал, не позначка. Наверх ішов
                    # самий номер, тобто його можна було прочитати й не
                    # можна було ним скористатись: ні адреси, ні числа
                    # кадрів, ні того, що саме на плівці знято. Для
                    # справи, якої немає ні на Commons, ні в переглядачі
                    # архіву, це буває єдиний спосіб її побачити.
                    "fs_url": r.get("fs_url"), "fs_dgs": r.get("fs_dgs"),
                    "fs_frames": r.get("fs_frames"),
                    "fs_place": r.get("fs_place"),
                    "fs_record_type": r.get("fs_record_type"),
                    "commons_url": r.get("commons_url"),
                    "on_disk": st["on_disk_live"], "state": st["disk_state"],
                    # 🔴 Чи можна взяти одним кліком — рахується тут, де видно
                    # самі адреси. Браузер бачить лише `commons_url`, а качає
                    # застосунок за `archium_url`/`commons_title`; вгадування на
                    # тому боці дало б кнопку, яка відмовляє після кліку.
                    "takeable": bool(r.get("archium_url") or r.get("commons_title")
                                     or (r.get("site_ref") and r.get("site_source"))),
                    "flags": st["flags"], "conflicts": st["conflicts"],
                    # 🔴 Розходження порядково, а не лише числом у зведенні.
                    # «17 справ розходяться» не каже, які саме, — і людина
                    # мусила вгадувати, котрому рядку не вірити.
                    "disk_mismatch": st["disk_mismatch"],
                    # Скільки важить скан і скільки в ньому сторінок. Це не
                    # прикраса: 25 МБ проти 771 МБ на тій самій справі означає
                    # обрізане дзеркало, і качати з нього — змарнувати ніч.
                    "commons_size": r.get("commons_size"),
                    "commons_pages": r.get("commons_pages"),
                    "commons_files": r.get("commons_files"),
                    "mirror_size": r.get("mirror_size"),
                    "truncated_mirror": r.get("truncated_mirror"),
                    "archium_url": r.get("archium_url"),
                    "site_url": r.get("site_url"),
                    # ⚠ `None` тут означає «схема цього фонду такого поля не
                    # знає», а `""` — «знає, порожньо». Зводити їх до одного
                    # означало б показати прочерк там, де насправді незнання.
                    "dv_no": r.get("dv_no"),
                    # Наскільки можна вірити самому номеру справи й рядку опису.
                    "num_src": r.get("num_src"),
                    "page_quality": r.get("page_quality"),
                    "src_page": r.get("src_page"),
                    # Альтернативні прочитання заголовка: OCR опису б'ється з
                    # назвою на Commons частіше, ніж здається.
                    "title_alt": r.get("title_alt"),
                    "commons_title": r.get("commons_title"),
                    "surnames": r.get("surnames"),
                    # Скільки кадрів лежить проти скількох мало б бути.
                    # `row_status` рахує з них лише прапорець `partial`; самі
                    # числа потрібні, щоб сказати «завантажено 100 з 207», а не
                    # просто «неповно».
                    "frames_disk": frames.get(
                        R.disk_key(r.get("opys"), r.get("spr_int"),
                                   r.get("spr_letter"))) or None,
                    "frames_expected": R.expected_frames(r) or None})
    # 🔴 Знаменник рахується по всьому фонду, а не по фільтру: інакше «5 справ»
    # читалось би як «у фонді п'ять справ», а не «п'ять із семи тисяч».
    summary = R.summarize(rows, live)
    pages = (len(sel) + size - 1) // size if size else 0
    env = ok({"fond": f["label"], "fond_id": f["id"], "rows": out,
              "shown": len(out), "matched": len(sel), "total": len(sel),
              "page": a.page, "page_size": size, "pages": pages,
              "summary": summary,
              "schema": f.get("schema") or "",
              # 🔴 Фасети рахувались і не виходили нікуди. Без них фільтр
              # «опис» і «повіт» довелося б набирати наосліп, не знаючи ні
              # переліку, ні того, скільки справ за кожним, — а лічильник тут
              # і є відповіддю на «чи варто туди дивитись».
              # ⚠ По всьому фонду, а не по видачі: інакше перелік звужувався б
              # разом із фільтром і перестав би бути мапою фонду.
              "facets": R.facets(rows, f["id"]),
              # Прізвища з алфавітки архіву. Порожньо — законний стан
              # («алфавітки для цього фонду немає»), а не поломка.
              "surnames": R.surname_list(f["id"]),
              # Покриття по описах: скільки номерів в описі взагалі є і
              # скількох ми не бачимо. `None` = не рахувалось.
              "coverage": R.load_coverage(f["id"]),
              "source": f.get("source") or "disk",
              "pushed_at": f.get("pushed_at")})
    if f.get("source") == "supriaha":
        # Узятий реєстр свіжий станом на заливку в Супрязі: скан, який архів
        # виклав після неї, тут ще «не оцифрований».
        env.warn("from_supriaha",
                 f"реєстр узято з Супряги, станом на "
                 f"{str(f.get('pushed_at') or '')[:10] or '?'}; дотягнути — "
                 f"nysh registry pull")
    if summary.get("disk_mismatch"):
        env.warn("disk_mismatch",
                 f"колонка «на диску» в реєстрі розходиться з бібліотекою у "
                 f"{summary['disk_mismatch']} справах — показано живий стан")
    if not sel:
        env.warn("nothing_matched",
                 f"під фільтр не підпало нічого з {summary['rows']} справ опису")
    return env



class FondCaseArgs(BaseModel):
    fond: str = Field(description="id фонду: dahmo_230")
    opys: str = Field(description="номер опису")
    spr: str = Field(description="номер справи")
    letter: str = Field("", description="літера справи, якщо є: 24а")


@op("fond.case", summary="Картка справи з реєстру опису: усе, що про неї відомо",
    args=FondCaseArgs, mutates=False, section="material",
    skill="keep-fond",
    when="картка справи з реєстру опису: усе, що про неї відомо")
def fond_case(a: FondCaseArgs) -> Envelope:
    """Повний розбір одного рядка опису.

    🔴 Рядок таблиці показує сім полів із п'ятдесяти двох. Решта — не дрібниця:
    саме там лежить, звідки взято заголовок, чи є альтернативне прочитання, з
    яких файлів складається скан, чи ріже його дзеркало, чому номер справи
    вважається відновленим і на якій сторінці опису його звіряти. Без цього
    рядок є твердженням без доказу, а перевірити його нічим.
    """
    from nyshporka.fonds import registry as R

    found = {f["id"]: f for f in R.discover_fonds()}
    f = found.get(a.fond)
    if f is None:
        known = ", ".join(sorted(found)) or "(жодного)"
        return fail(f"фонду «{a.fond}» немає серед реєстрів опису. Є: {known}")

    row, path = R.registry_row(f["repo"], f["fond"], a.opys, a.spr, a.letter)
    if row is None:
        return fail(f"справи {a.opys}-{a.spr}{a.letter} немає в {path.name}")

    live = R.live_on_disk(f["repo"], f["fond"])
    frames = R.live_frames(f["repo"], f["fond"])
    st = R.row_status(row, live, R.conflicts_index(a.fond), frames)
    env = ok({"row": row, "status": st, "registry": str(path),
              "fond": f["label"], "repo": f["repo"],
              "key": casekey.make(f["repo"], f["fond"], row.get("opys"), row.get("spr")) or "",
              "expected_frames": R.expected_frames(row) or None})
    if st.get("disk_mismatch"):
        env.warn("disk_mismatch",
                 "реєстр каже одне, бібліотека інше — показано живий стан диска")
    if row.get("num_src") == "interp":
        env.warn("interp_number",
                 f"номер справи відновлено між якорями, не прочитано — звірити "
                 f"оком сторінку опису {row.get('src_page') or '?'}")
    if row.get("truncated_mirror"):
        env.warn("truncated",
                 "дзеркало віддає цю справу обрізаною — качати з нього марно")
    return env


class FondTakeArgs(BaseModel):
    key: str = Field(description="ключ справи: DAHMO/230/43 або DAHMO/230/1/43")
    force: bool = Field(default=False, description="перезаписати вже завантажене")


@op("fond.take", summary="Узяти справу з опису: завантажити й зареєструвати",
    args=FondTakeArgs, mutates=True, long=True, section="material",
    skill="keep-fond",
    when="узяти справу з реєстру опису: завантажити й зареєструвати")
def fond_take(a: FondTakeArgs) -> Envelope:
    """Від рядка опису до теки на диску — одним кроком.

    🔴 Досі цей крок жив лише в командному рядку дослідницького конвеєра, тож
    рядок опису в браузері був тупиком: «скан є, не взято» — і нічим узяти.
    Логіка не була відокремлена від друку в консоль; тепер вона в
    `cases.take`, і обидва входи кличуть одне й те саме.

    🔴 Приймач — бібліотека, а не код завершення: тека без паспорта невидима
    для всього, що йде далі, і прогін по ній ляже нічиїм.
    """
    from nyshporka.cases import take as T

    try:
        got = T.take(a.key, force=a.force)
    except T.TakeError as exc:
        return fail(str(exc))
    env = ok(got)
    if got.get("opys_assumed"):
        env.warn("opys_assumed", T.OPYS_ASSUMED.format(**got))
    if got.get("shifra_needs_eye"):
        # ⚠ Узяти можна, вірити шифрі — ні. Номер відновлено інтерполяцією за
        # сусідами в опису, і помилка тут дає правдоподібну шифру на чужій
        # справі — найдорожчий рід помилки в обліку.
        env.warn("shifra_needs_eye",
                 "номер справи в описі відновлено, а не прочитано — звірте "
                 "шифру оком по титулу, перш ніж на неї посилатись")
    if got.get("in_library") is False:
        env.warn("not_in_library",
                 "справи не видно в бібліотеці — перевірте теку й `meta.json`")
    else:
        env.suggest("library.list", "справа в бібліотеці — можна читати")
    return env

# ── 🧾 збирачі реєстру опису ─────────────────────────────────────────────────
# Той самий домен, що й решта цього модуля: знання про архів, а не про нашу
# роботу. І та сама стеля агентських tool'ів — тому `agent=False`.
class CollectorsArgs(BaseModel):
    pass


class CollectArgs(BaseModel):
    collector: str = Field(..., description="id збирача: archium | babynyar | catagrafii | commons | duck | site | wikisource")
    repo: str = Field(..., description="код архіву: CDIAK, ДАХмО…")
    fond: str = Field(..., description="номер фонду")
    opys: str = Field("", description="описи через кому; порожньо — всі")
    refresh: bool = Field(False, description="не читати кеш")
    dry_run: bool = Field(False, description="лише порахувати, нічого не писати")
    fond_id: str = Field("", description="внутрішній номер фонду на сайті архіву")
    # ⚠ Вимикається лише тим, хто збирає кількома джерелами поспіль:
    # зводити після кожного означало б перезводити той самий реєстр
    # стільки разів, скільки джерел.
    merge: bool = Field(True, description="звести зібране в реєстр опису")


def _target(repo_raw: str, fond: str, opys: str = "") -> Any:
    from nyshporka.archives import active
    from nyshporka.fonds.collect import Target

    repo = repo_raw.strip()
    # Архів можна назвати і кодом (`CDIAK`), і як його пишуть люди (`ЦДІАК`).
    pack = active()
    if repo.upper() not in pack.repositories:
        for code, r in pack.repositories.items():
            if r.label.casefold() == repo.casefold():
                repo = code
                break
    return Target(repo=repo.upper(), fond=fond.strip(),
                  opys=tuple(o.strip() for o in opys.split(",") if o.strip()))


@op("registry.collectors", summary="Які збирачі реєстру опису є і що кожен уміє",
    mutates=False, section="material",
    skill="keep-fond",
    when="які збирачі реєстру опису є і що кожен уміє")
def registry_collectors(_: NoArgs) -> Envelope:
    """Перелік збирачів.

    ⚠ Порожній перелік — це стан, а не поломка: збирачі тягнуть extras
    `archives`, і без них пакет усе одно вміє читати вже зібраний реєстр.
    """
    from nyshporka.fonds import collect

    reg = collect.load()
    env = ok({"collectors": [
        {"id": c.id, "label": c.label, "file": c.filename,
         "source": c.source_id, "caps": sorted(c.caps)} for c in reg.all()]})
    for name, why in reg.broken:
        env.warn("collector_broken", f"{name}: {why}")
    if not reg.all():
        env.warn("no_collectors",
                 "жодного збирача — реєстр опису можна читати, але не складати. "
                 "Це стан, а не помилка: збирачі описів — окрема частина застосунку")
    return env


@op("registry.plan", summary="Скільки коштуватиме збирання й чого для нього бракує",
    args=CollectArgs, mutates=False, section="material",
    skill="keep-fond",
    when="скільки коштуватиме зібрати реєстр опису і чого бракує")
def registry_plan(a: CollectArgs) -> Envelope:
    """Що принесе збирання — до того, як воно почалось.

    Те саме, чим маніфест є для завантаження: фонд на три тисячі справ при
    п'яти запитах на десять секунд збирається десятки хвилин, і питання
    «скільки це» мусить мати відповідь до старту.
    """
    from nyshporka.fonds import collect

    c = collect.load().get(a.collector)
    if c is None:
        return fail(f"збирача «{a.collector}» немає — див. `nysh registry sources`")
    return ok(c.plan(_target(a.repo, a.fond, a.opys)).as_dict())


class MergeArgs(BaseModel):
    repo: str = Field(..., description="код архіву: CDIAK, ДАХмО…")
    fond: str = Field(..., description="номер фонду")
    dry_run: bool = Field(False, description="лише порахувати, нічого не писати")
    fond_id: str = Field("", description="тека фонду, якщо вона не збігається з кодом архіву й номером")


@op("registry.merge",
    summary="Звести джерела опису в реєстр фонду, чергу розбіжностей і покриття",
    args=MergeArgs, mutates=True, long=True, section="material",
    skill="keep-fond",
    when="звести джерела опису в реєстр фонду й чергу розбіжностей")
def registry_merge(a: MergeArgs) -> Envelope:
    """Останній крок конвеєра реєстру: з багатьох джерел — один реєстр.

    🔴 Покриття рахується лише там, де відомі межі описів. Без них частка була б
    вигадана, а «0/0 · немає 0» читається як «усе на місці» — тому знаменника
    немає і в конверті, а не підставлено нуль.
    """
    from nyshporka.core.workspace import WorkspaceError, workspace
    from nyshporka.fonds.merge.run import MergeError, merge_fond
    from nyshporka.fonds.registry import fond_path, registry_dir
    from nyshporka.utils.fsname import UnsafeName

    try:
        ws = workspace()
    except WorkspaceError as exc:
        return fail(str(exc))

    target = _target(a.repo, a.fond)
    # ⚠ Тека фонду виводиться з коду архіву й номера (`cdiak_224`), але на диску
    # вона могла з'явитись раніше й під іншим кодом того самого архіву. Хто вже
    # знає точну теку — називає її, і тоді реєстр не роздвоюється.
    fond_id = a.fond_id.strip() or target.fond_id
    try:
        dest, out = registry_dir(fond_id), fond_path(fond_id)
    except UnsafeName as exc:
        return fail(f"тека фонду «{fond_id}» не годиться: {exc}")
    try:
        res = merge_fond(
            target, dest=ws.hub / dest, out=ws.hub / out,
            library=ws.derived / "case_library.json",
            dry_run=a.dry_run)
    except MergeError as exc:
        return fail(str(exc))

    env = ok(res.as_dict())
    for b in res.blind:
        env.warn(f"blind_{b.kind}", b.why)
    # Покриття джерел: одне на кожне ім'я, включно З нулем. «Джерела не було» і
    # «джерело дало нуль» — різні відповіді, і плутати їх означає ховати
    # прогалину.
    for name, n in res.sources:
        env.coverage.append(CoverageItem(source=name, rows=n, scope=target.fond_id))
    if not a.dry_run:
        # 🗂 Самозаливка в Супрягу, якщо її ввімкнено в `[registry.push]`
        # маркера Майстерні (рішення дослідника 04.11.2026): свіжість реєстру
        # в людей — від цього кроку, окремого обходу немає.
        from nyshporka.fonds import remote

        pushed = remote.auto_push(fond_id)
        if pushed is not None:
            env.data["pushed"] = pushed
            _push_note(env, pushed)
    return env


def _push_note(env: Envelope, pushed: Any) -> None:
    """Збій самозаливки — попередження, а не відмова: злиття вже відбулося."""
    if isinstance(pushed, dict) and pushed.get("error"):
        env.warn("push_failed",
                 f"реєстр зведено, але в Супрягу не залито: {pushed['error']}")
        env.suggest("registry.push", "залити ще раз")


@op("registry.collect", summary="Зібрати перелік справ фонду в registry/*.tsv",
    args=CollectArgs, mutates=True, long=True, section="material",
    skill="keep-fond",
    when="зібрати перелік справ фонду з одного джерела")
def registry_collect(a: CollectArgs) -> Envelope:
    """Скласти те, що досі можна було лише прочитати.

    🔴 Відповідь несе не лише число рядків. Позиційний розбір таблиці опису вже
    одного разу віддав 2944 справи з однаковим заголовком і нулем аркушів — за
    числом рядків це виглядало повним успіхом. Тому поруч їдуть `quality`
    (скільки рядків мають роки, аркуші, заголовок) і `blind` (чого джерело не
    бачить або не вважає справою).
    """
    from nyshporka.core.workspace import WorkspaceError, workspace
    from nyshporka.fonds import collect
    from nyshporka.fonds.registry import registry_dir
    from nyshporka.utils.fsname import UnsafeName

    try:
        ws = workspace()
    except WorkspaceError as exc:
        return fail(str(exc))

    reg = collect.load(ws.hub)
    c = reg.get(a.collector)
    if c is None:
        return fail(f"збирача «{a.collector}» немає — див. `nysh registry sources`")

    target = _target(a.repo, a.fond, a.opys)
    plan = c.plan(target)
    if not plan.ready and not a.fond_id:
        return fail(plan.why or f"{c.label}: збирати нічим")

    try:
        dest = ws.hub / registry_dir(target.fond_id)
    except UnsafeName as exc:
        return fail(f"тека фонду «{target.fond_id}» не годиться: {exc}")
    kw: dict[str, Any] = {"refresh": a.refresh, "dry_run": a.dry_run}
    # Внутрішній номер фонду розуміє не кожен збирач — передаємо лише тому, хто
    # його просить, інакше решта падала б на несподіваному аргументі.
    if a.fond_id and "fond_id" in getattr(c.collect, "__annotations__", {}):
        kw["fond_id"] = a.fond_id
    res = c.collect(target, dest=dest, **kw)
    env = ok(res.as_dict())
    for b in res.blind:
        env.warn(f"blind_{b.kind}", f"{b.count}: {b.why}")
    if res.kept:
        env.warn("kept_untouched",
                 f"збережено {res.kept} рядків описів, яких цей запуск не чіпав")
    # 🔴 Зібране саме по собі реєстру не міняє: воно лягло окремим файлом
    # джерела. Сказати наступний крок треба тут, інакше `collect` виглядає
    # обіцянкою без виходу — файли з'явились, а реєстр опису той самий.
    if a.dry_run or not a.merge:
        env.warn("merge_next",
                 "проба: зібране нікуди не лягло, тож і зводити нема чого"
                 if a.dry_run else
                 "зібране лягло окремим файлом; реєстр зведеться після "
                 "решти джерел")
        return env

    # 🔴 Зведення — частина збирання, а не наступна дія людини.
    #
    # Обхід кладе свій файл у `registry/<фонд>/`, а реєстр опису читається з
    # іншого файла — зведеного. Доти, доки ці кроки були розділені, «Зібрати
    # опис» закінчувалось так: робота «готово», 229 справ у файлі — і екран
    # описів, який каже «реєстру опису ще не збирали». Людина зробила все
    # правильно й дістала порожнечу, а порада звести лежала текстом у черзі.
    #
    # ⚠ Зводяться всі джерела фонду, не лише щойно зібране, — саме тому це
    # безпечно робити щоразу: другий збирач не загубиться, а повторний запуск
    # просто перезведе те саме.
    # ⚠ `fond_id` не передається: у збирача це внутрішній номер фонду на сайті
    # архіву, а в зведенні — тека фонду на диску. Однакове ім'я, різні речі;
    # передавши одне замість іншого, реєстр роздвоївся б у теку з чужим ім'ям.
    merged = registry_merge(MergeArgs(repo=a.repo, fond=a.fond, dry_run=False,
                                      fond_id=""))
    if not merged.ok:
        env.warn("merge_failed",
                 f"зібране лягло у файл джерела, але звести його в реєстр не "
                 f"вийшло: {merged.error}")
        env.suggest("registry.merge", "спробувати звести ще раз")
        return env
    data = merged.data or {}
    env.data["merged"] = data
    _push_note(env, data.get("pushed"))
    env.warn("merged_into_registry",
             f"зібране зведено в реєстр опису: "
             f"{data.get('rows') or 0} справ у фонді {a.repo} {a.fond}")
    env.suggest("fond.list", "подивитись опис фонду")
    return env


class BuildArgs(BaseModel):
    repo: str = Field(..., description="код архіву: CDIAK, ДАХмО…")
    fond: str = Field(..., description="номер фонду")
    opys: str = Field("", description="описи через кому; порожньо — всі")
    refresh: bool = Field(False, description="не читати кеш")
    fond_id: str = Field("", description="внутрішній номер фонду на сайті "
                                         "архіву — потрібен не всім збирачам")


@op("registry.build",
    summary="Зібрати опис фонду всіма доступними джерелами і звести в реєстр",
    args=BuildArgs, mutates=True, long=True, section="material",
    skill="keep-fond",
    when="зібрати реєстр опису фонду всіма доступними джерелами")
def registry_build(a: BuildArgs) -> Envelope:
    """Одна дія замість вибору джерела.

    🔴 Який саме сайт віддав рядок — наша механіка, а не рішення дослідника.
    Доти людина мусила обрати збирача зі списку, зібрати ним, потім (можливо)
    згадати про другий і зібрати ще раз, і аж тоді звести. Кожен із цих кроків
    вона робила, не маючи чим відповісти на питання «а котрий з них знає мій
    фонд» — відповідь знає план, і питати про неї треба не людину.

    🔴 Джерело, яке не готове, пропускається з поясненням, а не валить дію.
    Причини різні й нормальні: archium адресує фонд власним внутрішнім
    номером, Commons знає лише те, що хтось виклав. Один невдалий збирач не
    привід не взяти те, що дають інші, — але й мовчати про нього не можна:
    тоді реєстр виглядав би повнішим, ніж він є.

    ⚠ Зведення робиться один раз, після всіх обходів. Тому кожен збирач тут
    викликається з `merge=False`: інакше той самий реєстр перезводився б
    стільки разів, скільки джерел.
    """
    from nyshporka.core import progress
    from nyshporka.fonds import collect as C

    if not (a.repo.strip() and a.fond.strip()):
        # Порожні поля проходили всі збирачі «пропущено» й завершувались
        # «готово» з порожнім реєстром (прохід консолі 22.10.2026).
        return fail("назвіть архів і фонд — без них опису нема чого збирати")
    reg = C.load()
    all_collectors = list(reg.all())
    if not all_collectors:
        env = fail("жодного збирача — реєстр опису нема чим складати")
        env.warn("no_collectors",
                 "це стан, а не поломка: pip install 'nyshporka[archives]'")
        return env

    took: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    total = len(all_collectors)
    for i, c in enumerate(all_collectors, 1):
        progress.report(i - 1, total, f"джерел: {c.id}")
        args = CollectArgs(collector=c.id, repo=a.repo, fond=a.fond,
                           opys=a.opys, refresh=a.refresh, dry_run=False,
                           fond_id=a.fond_id, merge=False)
        # 🔴 Функції, а не `ops.call`: виняток одного збирача (мережа впала
        # посеред плану) летів би крізь увесь `build` — файли попередніх
        # джерел уже записані, а зведення не відбувалось.
        try:
            plan = registry_plan(args)
        except Exception as exc:
            skipped.append({"collector": c.id, "why": f"{type(exc).__name__}: {exc}"})
            continue
        if not plan.ok:
            skipped.append({"collector": c.id, "why": plan.error})
            continue
        pd = plan.data or {}
        if not pd.get("ready"):
            # `why` збирача пояснює причину людською мовою — саме її й треба
            # показати, а не «не вийшло».
            skipped.append({"collector": c.id,
                            "why": pd.get("why") or "джерело не готове"})
            continue
        try:
            got = registry_collect(args)
        except Exception as exc:
            skipped.append({"collector": c.id, "why": f"{type(exc).__name__}: {exc}"})
            continue
        if not got.ok:
            skipped.append({"collector": c.id, "why": got.error})
            continue
        gd = got.data or {}
        if not gd.get("rows"):
            # Нуль рядків — не «зібрано з джерела»: у знаменнику «опис
            # зібрано з N джерел» таке джерело означало б, що воно опис бачило.
            blind = "; ".join(str(b.get("why") or "") for b in gd.get("blind") or []
                              if isinstance(b, dict))
            skipped.append({"collector": c.id,
                            "why": "0 рядків" + (f": {blind}" if blind else "")})
            continue
        # 🔴 Сліпі місця джерела їдуть разом із ним: «описів 999 у
        # Вікіджерелах немає» чи «опис без таблиці» інакше лишались у
        # конверті окремого `collect`, а `build` казав лише «зібрано».
        took.append({"collector": c.id, "rows": gd.get("rows") or 0,
                     "out": str(gd.get("out") or ""),
                     "blind": [b for b in gd.get("blind") or [] if isinstance(b, dict)]})
    progress.report(total, total, "джерел")

    data: dict[str, Any] = {"took": took, "skipped": skipped,
                            "collectors": total}
    if not took:
        env = ok(data)
        for s in skipped:
            env.warn("source_skipped", f"{s['collector']}: {s['why']}")
        env.warn("nothing_collected",
                 f"жодне з {total} джерел не змогло зібрати цей фонд — "
                 f"реєстр лишився таким, як був")
        return env

    merged = registry_merge(MergeArgs(repo=a.repo, fond=a.fond, dry_run=False,
                                      fond_id=""))
    if not merged.ok:
        env = ok(data)
        env.warn("merge_failed",
                 f"джерела зібрано, але звести їх у реєстр не вийшло: "
                 f"{merged.error}")
        env.suggest("registry.merge", "спробувати звести ще раз")
        return env

    md = merged.data or {}
    data["merged"] = md
    env = ok(data)
    _push_note(env, md.get("pushed"))
    # 🔴 Пропущені джерела називаються завжди, навіть коли решта дала багато:
    # реєстр із двох джерел і реєстр із трьох — різні знаменники для майбутнього
    # «такої справи в архіві не існує».
    for s in skipped:
        env.warn("source_skipped", f"{s['collector']}: {s['why']}")
    for t in took:
        for b in t["blind"]:
            env.warn(f"blind_{b.get('kind')}",
                     f"{t['collector']}: {b.get('count')}: {b.get('why')}")
    env.warn("built",
             f"опис зібрано з {len(took)} джерел ({', '.join(x['collector'] for x in took)})"
             + (f", пропущено {len(skipped)}" if skipped else "")
             + f" — у реєстрі {md.get('rows') or 0} справ фонду {a.repo} {a.fond}")
    env.suggest("fond.list", "подивитись опис фонду")
    return env


class RegistryPullArgs(BaseModel):
    repo: str = Field("", description="код архіву: DAHMO, CDIAK…; порожньо разом із "
                                      "фондом — дотягнути всі вже взяті")
    fond: str = Field("", description="номер фонду")
    full: bool = Field(False, description="узяти фонд цілком, а не лише змінене")


@op("registry.remote", summary="Які реєстри опису фондів є в Супрязі і станом на коли",
    mutates=False, section="material", skill="keep-fond", tier="situational",
    when="чи є в Супрязі готовий реєстр опису фонду, щоб не збирати самому")
def registry_remote(_: NoArgs) -> Envelope:
    """Перелік реєстрів Супряги й позначка, які з них уже взято сюди."""
    from nyshporka.fonds import remote
    from nyshporka.share.catalog import PoolError

    try:
        got = remote.remote_list()
    except PoolError as exc:
        return fail(str(exc))
    have = {(str(t["repo"]), str(t["fond"])): t for t in remote.taken()}
    for f in got:
        t = have.get((str(f.get("repo")), str(f.get("fond"))))
        f["taken"] = t is not None
        f["taken_rev"] = t["rev"] if t else None
    env = ok({"fonds": got, "shown": len(got)})
    if not got:
        env.warn("no_remote", "у Супрязі ще немає жодного реєстру опису")
    env.suggest("registry.pull", "узяти реєстр фонду")
    return env


@op("registry.pull",
    summary="Узяти реєстр опису фонду із Супряги; далі — дотягувати лише змінене",
    args=RegistryPullArgs, mutates=True, section="material", skill="keep-fond",
    tier="situational",
    when="реєстру опису фонду немає — узяти готовий із Супряги, а не збирати самому")
def registry_pull(a: RegistryPullArgs) -> Envelope:
    """Узяти фонд або дотягнути всі взяті.

    🔴 Свій реєстр на диску сильніший за взятий: узятий лягає в стор поруч і
    читається лише там, де свого немає.
    """
    from nyshporka.fonds import registry as R
    from nyshporka.fonds import remote
    from nyshporka.share.catalog import PoolError

    repo, fond = a.repo.strip(), a.fond.strip()
    if bool(repo) != bool(fond):
        return fail("назвіть і архів, і фонд (--repo DAHMO --fond 315) або жодного — "
                    "тоді дотягнуться всі вже взяті")
    if not fond:
        many = remote.pull_taken()
        R.invalidate()
        env = ok({"fonds": many, "shown": len(many)})
        if not many:
            env.warn("nothing_taken", "жодного реєстру з Супряги ще не взято")
            env.suggest("registry.remote", "подивитись, що є в Супрязі")
        for g in many:
            if g.get("error"):
                env.warn("pull_failed", f"{g['repo']} ф.{g['fond']}: {g['error']}")
        return env
    try:
        got = remote.pull(repo, fond, full=a.full)
    except (remote.RegistryRemoteError, PoolError) as exc:
        return fail(str(exc))
    R.invalidate(got["fond_id"])
    env = ok(got)
    if R.fond_path(got["fond_id"]).exists():
        env.warn("own_registry_wins",
                 "на диску є свій реєстр цього фонду — читається він; узяте з "
                 "Супряги лежить про запас")
    env.suggest("fond.rows", "подивитись справи фонду")
    return env


class RegistryPushArgs(BaseModel):
    fond_id: str = Field("", description="тека фонду: dahmo_315; порожньо — усі свої")
    force: bool = Field(False, description="заливати й незмінені від минулої заливки")


@op("registry.push", summary="Залити свої реєстри опису в Супрягу (лише власник Супряги)",
    args=RegistryPushArgs, mutates=True, long=True, section="material",
    skill="keep-fond", tier="rare",
    when="залити реєстр опису фонду в Супрягу, щоб люди не збирали його самі")
def registry_push(a: RegistryPushArgs) -> Envelope:
    """Лише змінене від того, що вже лежить у Супрязі; виключені фонди — `[registry.push]`."""
    from nyshporka.fonds import remote
    from nyshporka.share.catalog import PoolError

    if a.fond_id.strip():
        try:
            return ok(remote.push(a.fond_id.strip()))
        except (remote.RegistryRemoteError, PoolError) as exc:
            return fail(str(exc))
    many = remote.push_all(force=a.force)
    env = ok({"fonds": many, "shown": len(many)})
    for g in many:
        if g.get("error"):
            env.warn("push_failed", f"{g['id']}: {g['error']}")
    return env


# ── ⛪ парафія: те, чого немає в описі ───────────────────────────────────────
#
# 🔑 Опис знає справу, але не знає, чия вона парафія. Зведений покажчик знає —
# і це відповідь на два питання, які інакше коштують днів: «де книги мого
# села» (від парафії до справ) і «чи є моє село в цій книзі повіту» (від
# справи до парафій). Друге питання ставиться ПЕРЕД читанням рушієм, бо після
# нього відповідь уже оплачена.

def _duck_coverage() -> list[CoverageItem]:
    """Живий запит, а не зріз на диску: нуль тут означає «немає зараз».

    Окремий стан важливий тим, що саме означає порожньо. У знятому каталозі —
    «не було на дату зняття», у живому запиті — «немає в покажчику сьогодні».
    Звести їх в один рядок означало б приписати живій відповіді чужу давність.
    """
    from nyshporka.sources.duck import HOST

    # `rows=0` тут — «перелічувати нічого», а не «нуль знайдено»: у живого
    # запиту немає зрізу, розмір якого можна назвати. Розмір відповіді
    # лежить у самих даних.
    return [CoverageItem(source="duck", taken="", rows=0,
                         scope=f"зведений покажчик, живий запит ({HOST})")]


def _duck() -> Any:
    from nyshporka.sources.duck import DuckSource

    return DuckSource()


def _parish_row(p: Any) -> dict[str, Any]:
    return {"id": p.id, "title": p.title, "info": p.info, "lat": p.lat,
            "lng": p.lng, "tags": list(p.tags), "cases": p.cases}


def _hit_rows(hits: list[Any]) -> list[dict[str, Any]]:
    return [{"shifra": h.shifra, "title": h.title, "years": h.years,
             "info": h.place, "repo": h.repo, "archive": h.archive,
             "fond": h.fond, "online": "копія онлайн" in (h.note or ""),
             "note": h.note, "ref": h.ref, "url": h.url} for h in hits]


class ParishFindArgs(BaseModel):
    q: str = Field(description="назва села або містечка")
    also: list[str] = Field(default_factory=list,
                            description="додаткові написання, яких немає в "
                                        "газетирах: історична назва, форма мови "
                                        "діловодства. Форми сучасної назви, "
                                        "російська й польська назви й "
                                        "перейменування з газетирів додаються самі")
    books: bool = Field(default=True,
                        description="одразу взяти перелік книг кожної парафії")


#: Латинська літера — покажчик таку форму відкидає відмовою.
_LATIN = re.compile(r"[A-Za-zÀ-ɏ]")


#: Скільки парафій Шадих показувати поруч із парафіями покажчика.
SZADY_SHOWN = 5
#: Найнижчий бал збігу назви в базі Шади (кирилиця проти польської латинки
#: дає ~75 на тій самій назві: «Липовеньке» → Lipoweńkie).
SZADY_MIN_SCORE = 70


def _szady(q: str) -> tuple[list[dict[str, Any]], bool]:
    """Парафії ~1772 з газетира Шади за назвою села — і чи є сам газетир.

    Польські й уніатські парафії XVIII ст. лежать у базі Шади польською назвою
    з варіантами й деканатом. Покажчику ці назви не віддаються (латинку він
    відкидає), але людині й агентові вони — окремий канал книг (`church.card`).
    """
    try:
        from nyshporka.catalog.query import CatalogMissing, find_churches

        rows = find_churches(q, limit=SZADY_SHOWN * 2).rows
    except CatalogMissing:
        return [], False
    except Exception:            # битий пак не валить пошук парафії
        return [], False
    keep = [r for r in rows if int(r.get("score") or 0) >= SZADY_MIN_SCORE]
    return [{"ob_id": r.get("ob_id"), "name": r.get("name") or "",
             "name_v": r.get("name_v") or "", "deanery": r.get("deanery") or "",
             "confession": r.get("confession") or "",
             "voivodeship": r.get("voivodeship_uk") or r.get("voivodeship") or ""}
            for r in keep[:SZADY_SHOWN]], True


#: Скільки РК-парафій показувати: село буває в складі двох сусідніх (перехід
#: між парафіями, однойменні села), більше — уже шум фаззі.
RK_SHOWN = 5


def _rk(q: str, also: list[str]) -> tuple[list[dict[str, Any]], list[CoverageItem], bool | None]:
    """РК-парафії, до складу яких входить село — і чи є сам пак.

    🔑 Покажчик знає костел лише в містечку, де він стоїть; до якого костелу
    ходило село, каже тільки склад парафії з таблиць укладача.
    """
    try:
        from nyshporka.catalog.query import CatalogMissing, find_rk_parishes

        ans = find_rk_parishes(q, also=also, limit=RK_SHOWN)
    except CatalogMissing:
        return [], [], False
    except Exception:            # битий пак не валить пошук парафії, але й не «немає»
        return [], [], None
    return ans.rows, _coverage_of(ans), True


#: Скільки згадок села в гродських книгах показувати: однойменні села різних
#: повітів ідуть поруч, рішення — за описом місця, тож обрізати рано не можна.
COURT_SHOWN = 12


def _court(q: str, also: list[str]
           ) -> tuple[list[dict[str, Any]], list[CoverageItem], bool | None]:
    """Згадки села в покажчиках гродських книг XVII–XVIII ст. — і чи є сам пак."""
    try:
        from nyshporka.catalog.query import CatalogMissing, find_court_places

        ans = find_court_places(q, also=also, limit=COURT_SHOWN)
    except CatalogMissing:
        return [], [], False
    except Exception:            # битий пак не валить пошук парафії, але й не «немає»
        return [], [], None
    return ans.rows, _coverage_of(ans), True


#: Скільки записів покажчика метрик показувати в `parish find`: решта — `parish metrics`.
METRICS_SHOWN = 8

#: Скорочення архіву в покажчику метрик → як його читає сховище сторінок.
#: 🔴 «ДАВО» Зведеного каталогу — Волинь; у просторі зі старим кодом `DAVO` для
#: Вінниці голе «ДАВО» підставило б нотатки вінницьких справ волинським.
_METRIC_NOTES_LABEL = {"ДАВО": "ДАВоО"}


def _metric_case_notes(row: dict[str, Any]) -> list[dict[str, str]]:
    """Нотатник справ запису: прогалини, знайдені в самій книзі, помилки опису, копії.

    🔴 Опис дає рамку книги, нотатник — те, що в ній насправді: «село лише з
    1879 р., 1881–1885 відсутні». Без нього рядок шифру підштовхує до хибного
    «шукали — немає». Особисте (`note`) сюди не йде.
    """
    try:
        from nyshporka.pagestore.notebook import live
        from nyshporka.pagestore.store import load_case, resolve_case
    except ImportError:
        return []
    out: list[dict[str, str]] = []
    label = _METRIC_NOTES_LABEL.get(row.get("archive") or "", row.get("archive") or "")
    for x in row.get("refs") or []:
        fond = re.sub(r"^Р(\d)", r"Р-\1", x.get("fond") or "")
        shifra = f"{label} {fond}-{x.get('opys')}-{x.get('spr')}"
        try:
            cf = load_case(resolve_case(shifra))
        except Exception:        # шифра, якої сховище не розбирає, — без нотаток
            continue
        for n in live(cf.notes) if cf else []:
            if n.kind in ("about", "catalog-error", "copy"):
                item = {"shifra": shifra, "kind": n.kind, "text": n.text or ""}
                if item not in out:
                    out.append(item)
    return out


def _metrics(q: str, also: list[str], limit: int = 0
             ) -> tuple[dict[str, Any], list[CoverageItem], bool | None]:
    """Покажчик метрик за селом — і чи є сам пак."""
    try:
        from nyshporka.catalog.query import CatalogMissing, find_metrics

        ans = find_metrics(q, also=also, limit=limit)
    except CatalogMissing:
        return {}, [], False
    except Exception:            # битий пак не валить пошук, але й не «немає»
        return {}, [], None
    rows = ans.rows
    for r in rows:
        r["case_notes"] = _metric_case_notes(r)
    return ({"rows": rows, "other_povit": ans.other_povit, "alt_names": ans.alt_names,
             "similar": ans.similar}, _coverage_of(ans), True)


class ParishMetricsArgs(BaseModel):
    q: str = Field(description="«село» або «село, повіт» (повіт чи губернія звужують "
                               "однойменні села; запис без повіту не відсіюється)")
    also: list[str] = Field(default_factory=list,
                            description="інші написання: історична назва, польська форма")
    limit: int = Field(default=0, description="скільки записів (0 — усі)")


@op("parish.metrics", summary="Які метричні книги є про село — за каталогами архівів",
    args=ParishMetricsArgs, mutates=False, section="material",
    tier="core", skill="find-parish",
    when="де метрики села, які книги РАЦС, у якому фонді — без мережі, з пака")
def parish_metrics(a: ParishMetricsArgs) -> Envelope:
    """Покажчик метрик (пак `metrics`): церкви, костели, синагоги, сільради й групи
    сіл РАЦС, до яких належало село, і справи за типом запису й роками.

    Перший канал для метрик села. Джерела — Зведений каталог метричних книг
    т.1–10, власні каталоги й описи архівів. Адрес копій і плівок у паку немає:
    копію справи дає `nysh parish in-case <АРХІВ-фонд-опис-справа>`.

    🔴 Рядок справи — рамка книги з опису, а не вміст. Прогалини всередині книги
    видно лише з нотатника справи (`nysh note add --kind about`), і вони
    показуються поруч із шифром.
    """
    data, cov, installed = _metrics(a.q, a.also, a.limit)
    if installed is None:
        return fail("пак покажчика метрик є, але не читається (`nysh catalog verify`)")
    if not installed:
        from nyshporka.catalog.store import install_hint

        return fail(f"покажчика метрик (пак `metrics`) на машині немає: {install_hint()}")
    env = ok({"q": a.q, **data})
    if cov:
        env.covered_by(cov)
    return env


def _place_forms(q: str, also: list[str]) -> tuple[list[str], list[str], list[str]]:
    """Форми назви для покажчика: правила, довідники, людина.

    (усі форми, форми з газетирів, які газетири відповіли). Покажчик звіряє
    назву буквально, тож кожне написання — окремий запит; форми з газетирів
    проходять ті самі правила (`name_forms`), що й назва людини.
    """
    from nyshporka.sources.duck import name_forms

    try:
        from nyshporka.catalog.query import name_variants

        extra, asked = name_variants(q)
    except Exception:            # битий пак не валить пошук парафії
        extra, asked = [], []
    # 🔴 Покажчик приймає лише кирилицю: латинська форма (польська назва з
    # газетира) дає 400 на весь запит. Тож латинські форми газетира сюди не
    # йдуть — вони лишаються в `extra` для людини й інших каталогів.
    cyr = [e for e in extra if not _LATIN.search(e)]
    forms: list[str] = []
    for f in [*name_forms(q), *(x for e in cyr for x in name_forms(e)),
              *(f.strip() for f in also if f.strip())]:
        if f.casefold() not in {x.casefold() for x in forms}:
            forms.append(f)
    return forms, extra, asked


@op("parish.find", summary="Чиї парафії в цьому селі — і які книги кожної з них",
    args=ParishFindArgs, mutates=False, section="material",
    tier="core", skill="find-parish",
    when="які парафії й метрики має село, у яких книгах")
def parish_find(a: ParishFindArgs) -> Envelope:
    """Парафії села всіма конфесіями, і за потреби — книги кожної.

    🕍 **Три конфесії — три окремі парафії.** Метрики православної громади,
    костелу й рабинату одного містечка лежать у різних справах, тож питати про
    «церкву села» означає систематично не бачити двох третин книг.

    🔴 Нуль тут найчастіше означає не «парафії немає», а «назва записана
    інакше»: підрядок звіряється буквально, тож написання з апострофом не
    збігається з написанням без нього, а сучасна назва — з історичною.
    Тому форми будуються самі, а історичну назву подають через `also`.
    """
    from nyshporka.sources.base import SourceError
    from nyshporka.sources.duck import AUTHORS_CEILING

    forms, from_books, asked = _place_forms(a.q, a.also)
    src = _duck()
    found: dict[str, Any] = {}
    try:
        for form in forms:
            rows = src.parishes(form)
            if len(rows) >= AUTHORS_CEILING:
                env = fail(f"«{form}» надто широке: покажчик віддав стелю "
                           f"{AUTHORS_CEILING} парафій, тобто перелік обрізано")
                return env
            for p in rows:
                found[p.id] = p
    except SourceError as exc:
        return fail(str(exc))

    szady, szady_ok = _szady(a.q)
    if szady_ok:
        asked = [*asked, "churches"]
    # латинські форми газетира (польська назва) тут якраз доречні: склад
    # парафії записаний польською
    rk, rk_cov, rk_ok = _rk(a.q, [*from_books, *a.also])
    if rk_ok:
        asked = [*asked, "rkparishes"]
    court, court_cov, court_ok = _court(a.q, [*from_books, *a.also])
    if court_ok:
        asked = [*asked, "courtbooks"]
    # покажчик метрик — офлайн, з пака
    metrics, metrics_cov, metrics_ok = _metrics(a.q, [*from_books, *a.also], METRICS_SHOWN)
    if metrics_ok:
        asked = [*asked, "metrics"]
    data: dict[str, Any] = {"forms": forms, "forms_from_gazetteer": from_books,
                            "gazetteers": asked,
                            "parishes": [_parish_row(p) for p in found.values()],
                            "szady": szady,
                            "rk_parishes": rk, "rk_installed": rk_ok,
                            "court_places": court, "court_installed": court_ok,
                            "metrics": metrics, "metrics_installed": metrics_ok,
                            "books": {}}
    cut_books: dict[str, tuple[str, ...]] = {}
    if a.books:
        try:
            for p in found.values():
                # 🔴 Перелік книг парафії теж має стелю 50: рівно 50 — це
                # обрізка, а не всі книги, тож запит розбивається роками.
                hits, cut = src.find_files_split(author=p.title)
                data["books"][p.title] = _hit_rows(hits)
                if cut:
                    cut_books[p.title] = cut
        except SourceError as exc:
            return fail(str(exc))

    env = ok(data)
    for title, cut in cut_books.items():
        env.warn("books_truncated",
                 f"книги парафії «{title}» впираються в стелю покажчика навіть "
                 f"вікнами років ({', '.join(cut)}): перелік неповний, а справи "
                 f"без років понад перші 50 не видно — звужувати тегом чи роками",
                 ALERT)
    env.covered_by(_duck_coverage())
    if rk_cov:
        env.covered_by(rk_cov)
    if court_cov:
        env.covered_by(court_cov)
    if metrics_cov:
        env.covered_by(metrics_cov)
    if not found:
        env.warn("nothing_found",
                 f"парафій під назвами {', '.join(forms)} у покажчику немає — "
                 "спробуй історичну назву через `also`; це межа покажчика, а не "
                 "відповідь про архів"
                 + ("" if asked else ". Газетирів на машині немає, тож форми "
                    "назви з довідників не додано (`nysh catalog install`)"))
    elif len(found) > 1:
        env.warn("many_confessions",
                 f"парафій {len(found)} — це РІЗНІ конфесії одного поселення, і "
                 "книги їхні лежать у різних справах; тег конфесії буває хибний, "
                 "тож вір назві парафії")
    if szady:
        env.suggest("church.card", f"парафія ~1772 з бази Шади "
                                   f"({szady[0]['name']}, ob_id {szady[0]['ob_id']}): "
                                   f"присвята, сусіди й де її книги")
    env.suggest("parish.near", "подивитись, що є по сусідніх селах кола")
    return env


class ParishInCaseArgs(BaseModel):
    case: str = Field(description="повний код справи покажчика: "
                                  "архів-фонд-опис-справа")
    match: list[str] = Field(default_factory=list,
                             description="назви сіл, які шукаємо в переліку")


@op("parish.in_case", summary="Які села всередині цієї книги — до того, як її читати",
    args=ParishInCaseArgs, mutates=False, section="material",
    skill="find-parish",
    when="які села всередині книги — до того, як її читати")
def parish_in_case(a: ParishInCaseArgs) -> Envelope:
    """Перелік парафій зведеної книги — один запит замість прогону рушієм.

    🔥 Заголовок «Метричні книги церков повіту» не каже нічого про те, чиї саме
    це церкви, а книга — це сотні сторінок і повний прогін. Покажчик віддає
    перелік поіменно (заміряно 157 і 186 парафій у двох справах), тож черга
    справ на читання шикується за збігом, а не за номером справи.

    ⚠ Три різні відповіді, і плутати їх дорого:
    **збіг є** — книга вгору черги; **збігу немає, але парафії перелічені** —
    вниз черги; **парафій нуль** — покажчик цю справу не розбирав, тобто
    знаменника немає й висновку теж.
    """
    from nyshporka.sources.base import SourceError

    try:
        card = _duck().case_card(a.case)
    except SourceError as exc:
        return fail(str(exc))

    parishes = card.get("parishes") or []
    needles = [m.strip().casefold() for m in a.match if m.strip()]
    hits = [p for p in parishes
            if any(n in p.title.casefold() for n in needles)] if needles else []
    data = {"case": {k: v for k, v in card.items()
                     if k not in ("parishes", "copies")},
            "parishes": [_parish_row(p) for p in parishes],
            "matched": [_parish_row(p) for p in hits],
            "copies": card.get("copies") or []}
    env = ok(data)
    env.covered_by(_duck_coverage())
    if not parishes:
        env.warn("no_parishes",
                 "покажчик не розбирав цю справу на парафії — це НЕ означає, "
                 "що села в ній немає: знаменника тут просто немає")
    elif needles and not hits:
        env.warn("no_match",
                 f"серед {len(parishes)} парафій книги названих сіл немає — "
                 "підстава відкласти книгу, а не вердикт: прив'язку роблять "
                 "руками й вона буває неповна")
    elif hits:
        env.suggest("read", "прочитати справу рушієм — село в ній є")
    if not (card.get("copies") or []):
        env.warn("not_online",
                 "онлайн-копій у покажчика немає: справа існує в описі, тобто "
                 "це позиція для черги ЗАМОВЛЕННЯ, а не завантаження")
    return env


class ParishNearArgs(BaseModel):
    lat: float = Field(description="широта центра кола")
    lng: float = Field(description="довгота центра кола")
    km: float = Field(default=15.0, gt=0, le=200, description="радіус, км")
    tags: list[str] = Field(default_factory=list,
                            description="тип документа: метрична книга, "
                                        "сповідальні відомості, народження, "
                                        "шлюб, смерть, конфесія")
    year_from: str = Field(default="")
    year_to: str = Field(default="")
    offline_only: bool = Field(default=False,
                              description="лише неоцифровані — черга замовлення")


@op("parish.near", summary="Що є по сусідніх селах — коло одразу справами",
    args=ParishNearArgs, mutates=False, section="material",
    skill="find-parish",
    when="що є по сусідніх селах — коло одразу справами")
def parish_near(a: ParishNearArgs) -> Envelope:
    """Справи в колі навколо точки, зі свідомим ставленням до стелі.

    🔴 Стеля видачі — 50, пагінації немає, тож рівно 50 означає «обрізано», а
    не «знайдено 50». Взята як є, така видача стає хибним знаменником. Тому
    запит, який упирається в стелю, розбивається по вікнах років: замір на колі
    25 км — 50 справ суцільним запитом проти 172 розбитим.

    🔴 Знаменник каналу — не «скільки справ у радіусі», а «скільки парафій кола
    взагалі прив'язано»: справа без прив'язки до церкви з координатами в
    гео-пошук не потрапляє ніколи.
    """
    from nyshporka.sources.base import SourceError
    from nyshporka.sources.duck import CEILING

    src = _duck()
    try:
        hits = src.near(str(a.lat), str(a.lng), radius_m=int(a.km * 1000),
                            split_years=True, tags=tuple(a.tags),
                            year_from=a.year_from, year_to=a.year_to)
    except SourceError as exc:
        return fail(str(exc))

    rows = _hit_rows(hits)
    if a.offline_only:
        # 🔴 Фільтр рахується тут, а не запитом: серверний `is_online: false`
        # не строгий — у видачі трапляються оцифровані (замір: 46 і 4).
        rows = [r for r in rows if not r["online"]]
    fonds: dict[str, int] = {}
    for r in rows:
        key = f"{r['archive']}-{r['fond']}" if r["archive"] else "—"
        fonds[key] = fonds.get(key, 0) + 1
    env = ok({"center": {"lat": a.lat, "lng": a.lng, "km": a.km},
              "cases": rows, "by_fond": fonds})
    env.covered_by(_duck_coverage())
    env.warn("geo_denominator",
             "гео-пошук бачить лише справи, прив'язані до парафії з "
             "координатами: нуль тут не є нулем архіву")
    cut = tuple(getattr(src, "last_cut", ()) or ())
    if cut:
        env.warn("ceiling",
                 f"навіть із розбиттям по роках видача впирається в стелю "
                 f"{CEILING} у вікнах {', '.join(cut)} — звужуй радіус або роки, "
                 f"перелік неповний", ALERT)
    return env


class ParishMentionsArgs(BaseModel):
    q: str = Field(description="назва села; російська форма теж будується сама")
    also: list[str] = Field(default_factory=list,
                            description="додаткові написання")


@op("parish.mentions", summary="Справи, де село згадане в анотації, а не в назві",
    args=ParishMentionsArgs, mutates=False, section="material",
    skill="find-parish",
    when="справи, де село згадане лише в анотації, а не в назві")
def parish_mentions(a: ParishMentionsArgs) -> Envelope:
    """Світські фонди: суд, поліція, адміністрація.

    🔑 Цей пошук іде по **анотації** справи, а не по заголовку, — тобто
    знаходить те, чого пошук по назві не знайде ніколи: заголовок каже «Дело о
    самоубийстве крестьянина», а село й прізвища учасників сидять в описі
    події. Для роду, який шукається поза метриками, це окремий вхід.

    ⚠ Анотації писані мовою свого часу, тож форма назви має бути відповідна —
    вона будується сама, історична подається через `also`.
    """
    from nyshporka.sources.base import SourceError
    from nyshporka.sources.duck import CEILING

    forms, from_books, asked = _place_forms(a.q, a.also)
    src = _duck()
    seen: dict[str, Any] = {}
    capped: list[str] = []
    try:
        for form in forms:
            # Стеля 50 і тут: вікна років добирають решту, а що й вікнами
            # лишилось обрізаним — названо.
            rows, cut = src.find_files_split(place=form)
            if cut:
                capped.append(f"{form} ({', '.join(cut)})")
            for h in rows:
                seen.setdefault(h.ref, h)
    except SourceError as exc:
        return fail(str(exc))

    env = ok({"forms": forms, "forms_from_gazetteer": from_books,
              "gazetteers": asked, "cases": _hit_rows(list(seen.values()))})
    env.covered_by(_duck_coverage())
    if capped:
        env.warn("ceiling",
                 f"видача обрізана стелею {CEILING} на формах: "
                 f"{', '.join(capped)} — перелік неповний")
    if not seen:
        env.warn("nothing_found",
                 f"згадок під назвами {', '.join(forms)} у покажчику немає")
    return env


# ── ⛪ церкви ~1772: чи була парафія, чия, і де тепер її книги ───────────────
#
# 🔑 Третє питання поруч із газетиром і покажчиком: ті кажуть, де лежать книги
# села; база Шади (Кольбук 1998 + Socjografia 1782) каже, чи БУЛА в селі
# церква до поділів, якого деканату, з якою присвятою й чиїм патронатом. Для
# роду, який на 1802 «духовні при церквах», це не довідка, а канал: парафії
# одного деканату — це коло, де переходили з церкви на церкву.
#
# Гібрид тут — зшивка за назвою (`link_churches_to_places`): церква 1772 →
# поселення газетира → справи по фондах. Газетира може не бути — тоді церква
# без книг лишається відповіддю про церкву, а не відмовою.

_COORDS_NOTE = ("координати — прив'язка укладача бази, не джерела: у Кольбука й "
                "Socjografia точок немає; для записів лише з Socjografia місце "
                "перевіряти окремо")


def _church_rows_with_places(rows: list[dict[str, Any]], link: bool
                             ) -> tuple[list[dict[str, Any]], list[str], list[CoverageItem]]:
    """Дописати кожній церкві її поселення газетира (якщо просили й він є)."""
    from nyshporka.catalog import store as _store
    from nyshporka.catalog.query import link_churches_to_places

    notes: list[str] = []
    cov: list[CoverageItem] = []
    if link and rows:
        links, partial = link_churches_to_places(rows)
        notes += list(partial)
        for r in rows:
            r["places"] = links.get(int(r["ob_id"]), [])
        if not partial:
            cov = [CoverageItem(source=c.pack_id, taken=c.taken, rows=c.rows,
                                scope=c.scope) for c in _store.coverage("geog")]
    else:
        for r in rows:
            r.setdefault("places", [])
    return rows, notes, cov


class ChurchFindArgs(BaseModel):
    q: str = Field(default="", description="назва села — кирилицею або польською "
                                           "латинкою; варіанти назви теж шукаються")
    voivodeship: str = Field(default="",
                             description="код воєводства: brac | kij | pod | rus | "
                                         "woł | beł …; порожньо — усі")
    deanery: str = Field(default="", description="деканат (підрядок)")
    confession: str = Field(default="",
                            description="uniate | orthodox | latin; порожньо — усі")
    link: bool = Field(default=True,
                       description="зшити з газетиром: поселення й число справ")
    limit: int = Field(default=20, ge=1, le=200)


@op("church.find", summary="Чи була в селі церква ~1772, чия — і де тепер її книги",
    args=ChurchFindArgs, mutates=False, section="material",
    skill="find-parish",
    when="чи була в селі церква ~1772, чия, і де тепер її метричні книги")
def church_find(a: ChurchFindArgs) -> Envelope:
    """Церкви бази Шади за назвою села + поселення газетира з тією ж назвою.

    🔴 Назви в базі польські, а питають кирилицею — обидві зводяться до одного
    ASCII, тож «Липовеньке» знаходить Lipoweńkie. Але це фаззі, а не словник:
    оцінка нижче 80 означає «схоже», і село в іншому воєводстві з тією ж
    оцінкою — інше село. Дивитись на деканат, не лише на назву.

    🪤 Варіант назви (`name_v`) — форма за Socjografia, і вона часто ІНША за
    основну: три церкви з назвою Ozierna/Ezierna мають варіантом «Jezierany».
    Тому варіанти шукаються нарівні з назвою, з позначкою `via=variant`.
    """
    from nyshporka.catalog.query import CatalogMissing, find_churches, find_places

    try:
        ans = find_churches(a.q, limit=a.limit, voivodeship=a.voivodeship,
                            deanery=a.deanery, confession=a.confession)
    except CatalogMissing as exc:
        return fail(str(exc))
    rows, notes, geog_cov = _church_rows_with_places(ans.rows, a.link)

    places: list[dict[str, Any]] = []
    if a.link and a.q:
        # 🔗 Зворотний бік гібрида: поселення газетира за тим самим запитом —
        # щоб у відповіді було видно й те село, для якого церкви 1772 немає
        # (не було, або є під іншою назвою), а книги є.
        with contextlib.suppress(CatalogMissing):
            places = find_places(a.q, limit=10).rows

    env = ok({"q": a.q, "churches": rows, "places": places,
              "linked": sum(1 for r in rows if r.get("places"))})
    env.covered_by(_coverage_of(ans) + geog_cov)
    for n in notes:
        env.warn("geog_unavailable", n)
    # Два речення, а не одне з іменем виміру: інакше людина читала б посеред
    # фрази англійське `voivodeship`.
    outside = _outside("churches", "voivodeship", a.voivodeship)
    if outside is not None:
        env.warn("outside_pack_scope",
                 f"воєводства «{a.voivodeship}» у паку церков немає — є: "
                 f"{', '.join(outside)}; нуль тут про фільтр, а не про село")
    outside = _outside("churches", "confession", a.confession)
    if outside is not None:
        env.warn("outside_pack_scope",
                 f"конфесії «{a.confession}» у паку церков немає — є: "
                 f"{', '.join(outside)}; нуль тут про фільтр, а не про село")
    if not rows:
        from nyshporka.catalog.store import scope_values

        # 🔴 Межа пака — у самому нулі. База накриває воєводства Речі
        # Посполитої ~1772, і села поза ними тут немає за побудовою; без
        # переліку воєводств такий нуль читався як «церкви не було».
        voiv = scope_values("churches", "voivodeship")
        limit_txt = (f" Пак накриває воєводства: {', '.join(voiv)} — села поза ними "
                     f"тут немає за побудовою." if voiv else "")
        env.warn("nothing_found",
                 "у базі Шади такої назви немає — це межа реєстрів 1772-1782 "
                 "(Кольбук, Socjografia) і фаззі за транслітом, а не відповідь "
                 "«церкви не було»: спробуй польське написання або варіант назви."
                 + limit_txt)
    elif len(rows) > 1:
        env.warn("many",
                 f"церков із такою назвою {len(rows)} — розрізняти за деканатом "
                 "і воєводством, а не за оцінкою")
    if rows:
        env.suggest("church.near", "коло сусідніх церков того ж часу")
        if any(r.get("places") for r in rows):
            env.suggest("geog.card", "усі справи зшитого поселення й що з них у нас є")
    return env


class ChurchCardArgs(BaseModel):
    ob_id: int = Field(description="ob_id церкви в базі Шади")
    km: float = Field(default=10.0, gt=0, le=100,
                      description="радіус кола сусідів, км")


@op("church.card", summary="Картка церкви ~1772: присвята, патрон, сусіди, книги села",
    args=ChurchCardArgs, mutates=False, section="material",
    skill="find-parish",
    when="картка церкви ~1772: присвята, патрон, сусіди, книги села")
def church_card(a: ChurchCardArgs) -> Envelope:
    from nyshporka.catalog.query import CatalogMissing
    from nyshporka.catalog.query import church_card as _card

    try:
        ans = _card(a.ob_id, km=a.km)
    except CatalogMissing as exc:
        return fail(str(exc))
    env = ok({"church": ans.rows[0] if ans.rows else None})
    env.covered_by(_coverage_of(ans))
    for p in ans.partial:
        env.warn("partial", p)
    if not ans.rows:
        return env
    env.warn("coords", _COORDS_NOTE)
    row = ans.rows[0]
    if row.get("lat") is not None:
        env.suggest("parish.near",
                    f"справи покажчика в колі навколо цієї точки: "
                    f"{row['lat']:.4f}, {row['lng']:.4f}")
    if row.get("places"):
        env.suggest("geog.card", "справи зшитого поселення по всіх фондах")
    return env


class ChurchNearArgs(BaseModel):
    at: str = Field(description="центр кола: ob_id церкви, «широта,довгота» "
                                "або назва села (береться перша знайдена церква)")
    km: float = Field(default=15.0, gt=0, le=200, description="радіус, км")
    confession: str = Field(default="", description="uniate | orthodox | latin")
    link: bool = Field(default=True, description="зшити кожну церкву з газетиром")
    limit: int = Field(default=60, ge=1, le=500)


@op("church.near", summary="Коло церков ~1772 навколо села — з книгами кожного сусіда",
    args=ChurchNearArgs, mutates=False, section="material",
    skill="find-parish",
    when="церкви ~1772 навколо села — з книгами кожного сусіда")
def church_near(a: ChurchNearArgs) -> Envelope:
    """Сусідні парафії того ж часу, і де книги кожної.

    🔑 Це відповідь на «куди міг перейти піп» і «де хрестили, поки своєї
    церкви не було»: коло парафій одного деканату станом на 1772-1782, а не
    сучасна карта. Знаменник — сама база: сіл без церкви в ній немає взагалі.
    """
    import re as _re

    from nyshporka.catalog.query import CatalogMissing, churches_near, find_churches
    from nyshporka.catalog.query import church_card as _card

    center: dict[str, Any] = {}
    try:
        at = a.at.strip()
        m = _re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*[,;]\s*(-?\d+(?:\.\d+)?)\s*", at)
        if m:
            center = {"lat": float(m.group(1)), "lng": float(m.group(2)),
                      "how": "точка"}
        elif at.isdigit():
            got = _card(int(at), km=0.1).rows
            if not got:
                return fail(f"церкви ob_id={at} у базі немає")
            center = {"lat": got[0]["lat"], "lng": got[0]["lng"],
                      "how": f"церква {got[0]['name']} (ob_id {at})",
                      "ob_id": got[0]["ob_id"]}
        else:
            found = find_churches(at, limit=1).rows
            if not found:
                return fail(f"церкви з назвою «{at}» у базі немає — центр кола "
                            "можна задати як «широта,довгота»")
            center = {"lat": found[0]["lat"], "lng": found[0]["lng"],
                      "how": f"церква {found[0]['name']}, {found[0]['deanery'] or '—'} "
                             f"(ob_id {found[0]['ob_id']}, оцінка {found[0]['score']})",
                      "ob_id": found[0]["ob_id"]}
        if center.get("lat") is None:
            return fail("у центральної церкви немає координат у базі")
        ans = churches_near(center["lat"], center["lng"], km=a.km, limit=a.limit,
                            confession=a.confession)
    except CatalogMissing as exc:
        return fail(str(exc))
    rows, notes, geog_cov = _church_rows_with_places(ans.rows, a.link)
    by_deanery: dict[str, int] = {}
    for r in rows:
        key = r.get("deanery") or "—"
        by_deanery[key] = by_deanery.get(key, 0) + 1
    env = ok({"center": {**center, "km": a.km}, "churches": rows,
              "by_deanery": by_deanery,
              "linked": sum(1 for r in rows if r.get("places"))})
    env.covered_by(_coverage_of(ans) + geog_cov)
    for n in notes:
        env.warn("geog_unavailable", n)
    if "оцінка" in center["how"]:
        # центр узято за назвою, тобто за фаззі — людина мусить бачити, ЯКУ
        # саме церкву взято, бо однойменних у базі по три
        env.warn("center", f"центр кола: {center['how']}")
    env.warn("coords", _COORDS_NOTE)
    if len(rows) >= a.limit:
        env.warn("ceiling", f"видача обрізана стелею {a.limit} — звузь радіус")
    env.suggest("parish.near", "ті самі координати — справи покажчика в колі")
    return env


# ── 🗺 газетири старих карт: map.find | map.near | map.list ───────────────────

_MAP_NOTE = ("назва — як на аркуші; точка — прив'язка аркуша до місцевості з "
             "похибкою карти; сучасний відповідник — ототожнення видавця за "
             "схожістю назви поблизу (ident: confirmed / probable / none), не факт карти")


class MapFindArgs(BaseModel):
    q: str = Field(description="назва села — як на карті (польською) або сучасна, "
                               "кирилицею")
    map_id: str = Field(default="", description="лише ця карта (map.list); порожньо — усі")
    limit: int = Field(default=20, ge=1, le=200)


@op("map.find", summary="Чи є село на старій карті — як підписане, де, чим є тепер",
    args=MapFindArgs, mutates=False, section="material",
    skill="find-parish",
    when="чи є село на старій рукописній карті, під якою назвою, і що це тепер")
def map_find(a: MapFindArgs) -> Envelope:
    """Підписи газетирів карт за назвою — з точкою й сучасним відповідником.

    🔴 Нуль тут — межа карти й читання, а не «села не було»: картограф ставив
    не кожне село (на Брацлавській 1790 немає ~40 % парафій бази Шади), а
    частина підписів прочитана з сумнівом (`reading: disputed`).
    """
    from nyshporka.catalog.query import CatalogMissing, find_map_places

    try:
        ans = find_map_places(a.q, limit=a.limit, map_id=a.map_id)
    except CatalogMissing as exc:
        return fail(str(exc))
    env = ok({"q": a.q, "places": ans.rows})
    env.covered_by(_coverage_of(ans))
    env.warn("map_note", _MAP_NOTE)
    if not ans.rows:
        env.warn("nothing_found",
                 "на картах пака такої назви немає — картограф ставив не всі села, "
                 "а читання бувають спірні: спробуй польське написання або "
                 "`map.near` навколо сучасного села")
    else:
        env.suggest("map.near", "інші підписи карти навколо цієї точки")
        if any(r.get("church_ob_id") for r in ans.rows):
            env.suggest("church.card", "церква ~1772 цього села за базою Шади")
    return env


class MapNearArgs(BaseModel):
    at: str = Field(description="центр кола: «широта,довгота» або назва села "
                                "(береться перший підпис карти)")
    km: float = Field(default=10.0, gt=0, le=100, description="радіус, км")
    map_id: str = Field(default="", description="лише ця карта; порожньо — усі")
    limit: int = Field(default=100, ge=1, le=500)


@op("map.near", summary="Підписи старих карт у колі навколо села",
    args=MapNearArgs, mutates=False, section="material",
    skill="find-parish",
    when="які села стояли на старій карті навколо мого села")
def map_near(a: MapNearArgs) -> Envelope:
    import re as _re

    from nyshporka.catalog.query import CatalogMissing, find_map_places, map_places_near

    center: dict[str, Any]
    try:
        at = a.at.strip()
        m = _re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*[,;]\s*(-?\d+(?:\.\d+)?)\s*", at)
        if m:
            center = {"lat": float(m.group(1)), "lng": float(m.group(2)), "how": "точка"}
        else:
            found = [r for r in find_map_places(at, limit=5, map_id=a.map_id).rows
                     if r.get("lat") is not None]
            if not found:
                return fail(f"на картах пака немає «{at}» — центр кола можна задати "
                            "як «широта,довгота»")
            f0 = found[0]
            center = {"lat": f0["lat"], "lng": f0["lng"],
                      "how": f"{f0['name']} ({f0['map_id']}, оцінка {f0['score']})"}
        ans = map_places_near(center["lat"], center["lng"], km=a.km, limit=a.limit,
                              map_id=a.map_id)
    except CatalogMissing as exc:
        return fail(str(exc))
    env = ok({"center": {**center, "km": a.km}, "places": ans.rows})
    env.covered_by(_coverage_of(ans))
    if "оцінка" in center["how"]:
        env.warn("center", f"центр кола: {center['how']}")
    env.warn("map_note", _MAP_NOTE)
    if len(ans.rows) >= a.limit:
        env.warn("ceiling", f"видача обрізана стелею {a.limit} — звузь радіус")
    env.suggest("church.near", "ті самі координати — церкви ~1772 в колі")
    return env


class MapListArgs(BaseModel):
    pass


@op("map.list", summary="Які старі карти є в паках: рік, власник, похибка прив'язки",
    args=MapListArgs, mutates=False, section="material",
    skill="find-parish",
    when="які старі карти з газетирами є в Нишпорці")
def map_list(a: MapListArgs) -> Envelope:
    from nyshporka.catalog.query import CatalogMissing, maps_list

    try:
        ans = maps_list()
    except CatalogMissing as exc:
        return fail(str(exc))
    env = ok({"maps": ans.rows})
    env.covered_by(_coverage_of(ans))
    return env
