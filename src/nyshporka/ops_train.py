"""🧪 Операції лабораторії — розмітка й навчання Писаря.

🔴 Усі — `section="lab"`, `agent=False`: у стартовий перелік агента (`nysh ops --agent`) лабораторні дії
не йдуть ніколи (`core/ops.py`). Агентові вистачає командного рядка:
`nysh train …` і `nysh op train.<ім'я> --describe`.
"""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from nyshporka.core.envelope import Envelope, fail, ok
from nyshporka.core.ops import NoArgs, op

SECTION = "lab"


def _registry() -> Any:
    from nyshporka.train import sets as S

    return S.registry()


def _csv(s: str) -> list[str]:
    return [x.strip() for x in s.split(",") if x.strip()]


# ── реєстр наборів ───────────────────────────────────────────────────────────
class SetsArgs(BaseModel):
    name: str = Field(default="", description="один набір; порожньо — усі")
    all: bool = Field(default=False, description="показати й приховані набори")


@op("train.sets", summary="Набори для розмітки й трену: сторінки, кропи, мітки, злиття",
    args=SetsArgs, section=SECTION,
    skill="label-lines",
    when="набори для розмітки й трену: сторінки, кропи, мітки")
def train_sets(a: SetsArgs) -> Envelope:
    """Що є на машині і в якому стані — зі знаменниками, а не самозвітом.

    🔴 Це приймач видимості для всього конвеєра. Число кропів береться З
    ДИСКА, число міток — із `lines.jsonl`, покриття злиття — з `_meta.json`
    теки `merge`. Набір, який тут не показує злиття, у корпус не потрапить,
    хоч би скільки рядків для нього звели.
    """
    from nyshporka.train import sets as S

    reg = _registry()
    broken: list[str] = []
    if a.name:
        try:
            rows = [reg.stats(a.name)]
        except S.SetError as exc:
            return fail(str(exc))
    else:
        rows = []
        for n in reg.names(hidden=a.all):
            try:
                rows.append(reg.stats(n))
            except S.SetError as exc:
                broken.append(f"{n}: {exc}")
    env = ok({"sets": rows, "root": str(reg.root), "n": len(rows)})
    for b in broken:
        env.warn("set_broken", b)
    lost = [r["name"] for r in rows if r["n_marked"] and not r["crops_present"]]
    if lost:
        # 🔴 Мітки без картинок — саме те, що сталося з 49 наборами в
        # дослідницькому конвеєрі. Мовчати про це означає дати збірнику корпусу
        # тихо пропустити набір, а людині — думати, що він у трені.
        env.warn("crops_missing",
                 f"мітки є, а кропів на диску немає: {', '.join(lost)} — "
                 f"перерізати з прогону (`nysh train cut`), інакше в корпус не ввійдуть")
    if not rows:
        env.suggest("train.cut", "наборів ще немає — нарізати перший із прогону")
    return env


# ── доктор лабораторії ───────────────────────────────────────────────────────
@op("train.doctor", summary="Що на цій машині є для розмітки й трену",
    args=NoArgs, section=SECTION,
    skill="train-model",
    when="що на цій машині є для розмітки й трену")
def train_doctor(_: NoArgs) -> Envelope:
    """Середовище рушіїв, карта, шляхи обчислень, набори — одним поглядом.

    Загальну готовність каже `nysh doctor`; тут — те, що потрібно саме
    трену: середовище рушіїв, карта, `gpurunner` на шляху, SSH-хости, і чи не
    розійшлися мітки з кропами.
    """
    from nyshporka.core.workspace import WorkspaceError
    from nyshporka.htr import gpu as G
    from nyshporka.setup import doctor as doc
    from nyshporka.train import sets as S

    d: dict[str, Any] = {}
    env = ok(d)
    try:
        venv = doc.engine_venv()
        d["engine_venv"] = str(venv)
        d["engine_present"] = venv.is_dir()
    except WorkspaceError as exc:
        return fail(str(exc))
    if not d["engine_present"]:
        env.warn("engine_missing",
                 "середовища рушіїв немає — трен локально неможливий: nysh htr install")
    try:
        card = G.detect_card()
    except Exception:
        card = None
    d["gpu"] = None if card is None else {
        "name": card.name, "capability": card.capability, "driver": card.driver}
    if card is None:
        env.warn("no_gpu", "відеокарти NVIDIA не видно — локальний трен піде на "
                           "процесорі й буде непрактично довгим; лишаються свій "
                           "сервер (--host) або gpurunner (--backend)")
    d["gpurunner"] = shutil.which("gpurunner")
    hosts: list[str] = []
    try:
        from nyshporka.cloud import ssh as C

        hosts = [h.name for h in C.load_hosts()]
    except Exception:
        hosts = []
    d["ssh_hosts"] = hosts
    reg = _registry()
    rows = []
    for n in reg.names(hidden=True):
        try:
            rows.append(reg.stats(n))
        except S.SetError as exc:
            env.warn("set_broken", f"{n}: {exc}")
    d["sets"] = {"n": len(rows),
                 "marked": sum(r["n_marked"] for r in rows),
                 "ok": sum(r["by_status"].get("ok", 0) for r in rows),
                 "crops": sum(r["n_crops"] for r in rows),
                 "holdout": [r["name"] for r in rows if r["role"] == "holdout"],
                 "without_crops": [r["name"] for r in rows
                                   if r["n_marked"] and not r["crops_present"]]}
    d["root"] = str(reg.root)
    if not rows:
        env.suggest("train.cut", "наборів немає — почати з нарізки прогону")
    elif not d["sets"]["holdout"]:
        env.warn("no_holdout",
                 "жоден набір не має ролі holdout — епоху не буде чим обирати, "
                 "а покращення val на тих самих справах не доказ")
    return env


# ── кропи з прогону ──────────────────────────────────────────────────────────
class CutArgs(BaseModel):
    run: str = Field(description="прогін, з якого різати (тека в reports/htr)")
    name: str = Field(description="ім'я набору — стане текою")
    pages: str = Field(default="", description="кома-список сторінок; порожньо — авто")
    pick: int = Field(default=0, description="скільки сторінок відібрати автоматично")
    title: str = Field(default="", description="людська назва набору")
    domain: str = Field(default="", description="жанр для арбітрів: «сповідний розпис», «метрика»")
    case: str = Field(default="", description="шифра справи, якщо прогін її не знає")
    no_engine: bool = Field(default=False,
                            description="різати полігоном пакетом, не кешем сегментації")
    lift: float | None = Field(default=None,
                               description="запас угору кропа, частка висоти рядка; без значення — "
                                           "той, з яким читав прогін (мета pp_line_lift); явне "
                                           "значення ріжеться лише з кешу сегментації")


@op("train.cut", summary="Нарізати кропи рядків із прогону в набір для розмітки",
    args=CutArgs, mutates=True, long=True, section=SECTION,
    skill="label-lines",
    when="нарізати кропи рядків із прогону в набір для розмітки")
def train_cut(a: CutArgs) -> Envelope:
    """Набір із прогону: кропи = рядки прогону, текст прогону = перший голос.

    🔴 Без окремої сегментації навмисно: геометрію рядків прогін уже записав,
    і кроп, вирізаний з неї, — це рівно той рядок, який дав текст. Нова
    сегментація дала б інші індекси, і голос прогону перестав би відповідати
    кропам.
    """
    from nyshporka.train import cut as C
    from nyshporka.train import sets as S

    try:
        rep = C.make_set(a.run, a.name, pages=_csv(a.pages) or None, pick=a.pick,
                         title=a.title, domain=a.domain, case=a.case,
                         prefer_engine=not a.no_engine, lift=a.lift)
    except C.CutError as exc:
        return fail(str(exc))
    st = S.registry().stats(a.name)
    env = ok({"set": a.name, "lines": rep.n_lines,
              "pages": [{"page": p.page, "n": p.n, "source": p.source,
                         "error": p.error} for p in rep.pages],
              "stats": st})
    for w in rep.warnings:
        env.warn("cut", w)
    if rep.n_lines:
        env.suggest("train.voices", "додати другий голос: без нього черга й злиття сліпі")
    return env


# ── голоси ───────────────────────────────────────────────────────────────────
class VoicesArgs(BaseModel):
    name: str = Field(description="набір")
    from_run: str = Field(default="", description="сусідній прогін тієї самої справи")
    models: str = Field(default="", description="кома-список ваг Писаря (.pt) для інферу")
    device: str = Field(default="cuda:0", description="пристрій для інферу")


@op("train.voices", summary="Додати голос рушія до набору: з сусіднього прогону або інфером",
    args=VoicesArgs, mutates=True, long=True, section=SECTION,
    skill="label-lines",
    when="додати голос рушія до набору розмітки")
def train_voices(a: VoicesArgs) -> Envelope:
    """Другий голос — умова і для черги розмітки, і для злиття арбітрами.

    🔴 Голос із прогону береться лише після звірки: число рядків на кожній
    сторінці мусить збігтися з числом рамок набору. Інакше рядок N чужого
    прогону ліг би під кроп M — і цю помилку не видно, бо текст правдоподібний.
    """
    from nyshporka.train import sets as S
    from nyshporka.train import voices as V

    if not a.from_run and not a.models:
        return fail("вкажіть --from-run або --models")
    got: list[dict[str, Any]] = []
    try:
        if a.from_run:
            r = V.add_from_run(a.name, a.from_run)
            got.append({"voice": r.voice, "pages": r.pages, "lines": r.lines, "how": "run"})
        for m in _csv(a.models):
            r = V.run_model(a.name, m, device=a.device)
            got.append({"voice": r.voice, "pages": r.pages, "lines": r.lines, "how": "infer"})
    except (S.SetError, V.VoiceError) as exc:
        return fail(str(exc))
    st = S.registry().stats(a.name)
    env = ok({"set": a.name, "added": got, "voices": st["voices"]})
    if len(st["voices"]) >= 2:
        env.suggest("train.export", "голосів досить — можна експортувати завдання арбітрам")
    return env


# ── словник справи ───────────────────────────────────────────────────────────
class GlossaryArgs(BaseModel):
    name: str = Field(description="набір")
    add: str = Field(default="", description="кома-список власних назв, звірених оком")
    why: str = Field(default="", description="звідки взято (титул справи, реєстр…)")
    remove: str = Field(default="", description="кома-список назв, які прибрати")


@op("train.glossary", summary="Словник справи: власні назви для арбітрів, звірені оком",
    args=GlossaryArgs, mutates=True, section=SECTION,
    skill="label-lines",
    when="словник власних назв справи для арбітрів")
def train_glossary(a: GlossaryArgs) -> Envelope:
    """Причт, село, установа — те, що рушій калічить у кожному рядку по-новому.

    🔴 Словник — обмеження, не підказка «підставляй частіше»: у завдання він
    іде з формулюванням «не перебиває голоси». І гейт тут людський: назви
    беруться з ТЕКСТУ (титул, реєстр, облік сторінок), і людина їх бачить
    перед тим, як арбітри почнуть на них спиратись.
    """
    from nyshporka.train import sets as S

    reg = _registry()
    try:
        spec = reg.load(a.name)
    except S.SetError as exc:
        return fail(str(exc))
    added, removed = _csv(a.add), _csv(a.remove)
    if added or removed:
        for term in added:
            spec.glossary[term] = a.why
        for term in removed:
            spec.glossary.pop(term, None)
        reg.save(spec)
    env = ok({"set": a.name, "glossary": spec.glossary, "added": added, "removed": removed})
    if not spec.glossary:
        env.warn("glossary_empty", "словник порожній — арбітри зводитимуть власні назви "
                                   "наосліп; це нормально лише для справи без причту й "
                                   "сталих імен")
    return env


# ── стороннє прочитання сторінки ─────────────────────────────────────────────
class HintArgs(BaseModel):
    name: str = Field(description="набір")
    file: str = Field(default="", description="JSONL: page, text, kind, part, trust, source")
    page: str = Field(default="", description="сторінка набору (для одного прочитання)")
    text: str = Field(default="", description="що прочитано")
    kind: str = Field(default="literal",
                      description="literal | normalized | translation | interpretation")
    part: str = Field(default="", description="яке місце сторінки прочитано")
    trust: str = Field(default="single", description="confirmed | agreed | single | disputed")
    source: str = Field(default="", description="звідки (без особистих даних)")
    clear: bool = Field(default=False, description="спершу зняти всі прочитання набору")


@op("train.hint", summary="Стороннє прочитання сторінки — контекст арбітрам, не мітка",
    args=HintArgs, mutates=True, section=SECTION,
    skill="label-lines",
    when="стороннє прочитання сторінки — контекст арбітрам")
def train_hint(a: HintArgs) -> Envelope:
    """Людина вже прочитала сторінку (форум, власник документа) — арбітр це бачить.

    🔴 Це не GT: прочитання часто нормалізоване чи перекладене, буває хибне.
    У завдання воно йде з правилом «орфографію бери з голосів, невидиме не
    вписуй». Сторінки, якої в наборі немає, не приймаємо — інакше підказка
    тихо не дійде до арбітра.
    """
    from nyshporka.train import sets as S
    from nyshporka.train import tasks as T

    reg = _registry()
    try:
        spec = reg.load(a.name)
    except S.SetError as exc:
        return fail(str(exc))
    rows: list[dict[str, Any]] = []
    if a.file:
        import json

        for line in Path(a.file).read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    elif a.page and a.text:
        rows.append({"page": a.page, "text": a.text, "kind": a.kind, "part": a.part,
                     "trust": a.trust, "source": a.source})
    have = set(reg.crop_pages(spec))
    if a.clear:
        spec.page_hints = {}
    added, unknown, bad = 0, [], []
    for r in rows:
        pg, text = str(r.get("page") or ""), str(r.get("text") or "").strip()
        kind, trust = str(r.get("kind") or "literal"), str(r.get("trust") or "single")
        if pg not in have:
            unknown.append(pg)
            continue
        if not text or kind not in T.HINT_KINDS or trust not in T.HINT_TRUST:
            bad.append(pg)
            continue
        h = {"text": text, "kind": kind, "trust": trust,
             **{k: str(r[k]) for k in ("part", "source") if r.get(k)}}
        cur = spec.page_hints.setdefault(pg, [])
        if h not in cur:
            cur.append(h)
            added += 1
    if rows or a.clear:
        reg.save(spec)
    env = ok({"set": a.name, "added": added,
              "pages": len(spec.page_hints),
              "hints": sum(len(v) for v in spec.page_hints.values())})
    if unknown:
        env.warn("hint_unknown_page", f"сторінок немає в наборі ({len(set(unknown))}): "
                                      f"{', '.join(sorted(set(unknown))[:8])}")
    if bad:
        env.warn("hint_bad_row", f"порожній текст або невідомий kind/trust ({len(bad)} рядків): "
                                 f"{', '.join(sorted(set(bad))[:8])}")
    return env


# ── двійник: той самий запис іншим письмом ───────────────────────────────────
class TwinArgs(BaseModel):
    name: str = Field(description="набір")
    twin_run: str = Field(default="", description="прогін іншого письма з тими самими рамками "
                                                  "(гілка голосу того самого прогону)")
    twin_set: str = Field(default="", description="набір, з голосу якого брати текст двійника; "
                                                  "порожньо — цей самий")
    twin_draft: str = Field(default="", description="голос двійника (іншого письма) у наборі")
    own_draft: str = Field(default="", description="голос свого письма; порожньо — перший")
    layout: str = Field(default="auto", description="auto | spread | pages")
    script: str = Field(default="", description="письмо свого набору, коли прогін мішаний: "
                                                "cyrillic | latin")
    dry_run: bool = Field(default=False, description="лише заміряти пари, нічого не писати")


@op("train.twin", summary="Двійник сторінок: той самий запис іншим письмом — підказка арбітрам",
    args=TwinArgs, mutates=True, section=SECTION,
    skill="label-lines",
    when="двомовна книга (кирилиця + польська паралельно): друга половина — підказка")
def train_twin(a: TwinArgs) -> Envelope:
    """Знайти для кожної сторінки набору її двійника іншим письмом.

    Розворот двомовного бланка (`spread`) — половини одного кадру; книга, де
    письмо чергується через аркуш (`pages`), — сусідній кадр. Пари рядків
    лягають джерелом підказок (`kind=twin`), рядки іншого письма розвороту
    виходять із завдань, а ворота імпорту понижують власну назву, якої в
    двійнику немає.
    """
    from nyshporka.train import sets as S
    from nyshporka.train import twin as TW

    try:
        rep = TW.build(a.name, twin_run=a.twin_run, twin_set=a.twin_set,
                       twin_draft=a.twin_draft, own_draft=a.own_draft, layout=a.layout,
                       script=a.script, dry_run=a.dry_run)
    except (S.SetError, TW.TwinError, ValueError) as exc:
        return fail(str(exc))
    d = rep.summary()
    d["dry_run"] = a.dry_run
    d["per_page"] = [{"page": p.page, "twin_page": p.twin_page, "layout": p.note,
                      "main": p.own_main, "paired": round(p.paired, 3)} for p in rep.pages]
    env = ok(d)
    for w_ in rep.warnings:
        env.warn("twin_page", w_)
    if rep.missing:
        env.warn("twin_missing", f"без двійника {len(rep.missing)} стор.: "
                                 f"{', '.join(rep.missing[:10])}"
                                 f"{' …' if len(rep.missing) > 10 else ''}")
    low = [p.page for p in rep.pages if p.paired < TW.PAGE_PAIRED_MIN]
    if low:
        env.warn("twin_weak", f"пари слабкі (< {TW.PAGE_PAIRED_MIN:.0%}) на {len(low)} стор.: "
                              f"{', '.join(low[:10])} — ворота там не діють")
    return env


# ── сторінка розвороту ───────────────────────────────────────────────────────
class SideArgs(BaseModel):
    name: str = Field(description="набір")
    side: str = Field(default="left", description="left | right — яку сторінку розвороту "
                                                  "зводити; порожньо — знову кадр цілим")
    pages: str = Field(default="", description="кома-список сторінок; порожньо — усі")
    dry_run: bool = Field(default=False, description="лише показати межу, нічого не писати")


@op("train.side", summary="Сторінка розвороту: набір зводить одну сторінку кадру",
    args=SideArgs, mutates=True, section=SECTION,
    skill="label-lines",
    when="кадр знято розворотом, а мітки потрібні з однієї сторінки — та сама рука, "
         "удвічі дешевше")
def train_side(a: SideArgs) -> Envelope:
    """Записати в набір рядки однієї сторінки розвороту.

    Експорт, черга розмітки й ворота далі працюють лише з ними; аркуш із
    рамками показує кадр цілим. Межа — найширша смуга кадру без рамок у
    середній частині (`train/spread.py`).
    """
    from nyshporka.train import sets as S
    from nyshporka.train import spread as SP

    try:
        rep = SP.mark_side(a.name, a.side, pages=_csv(a.pages) or None, dry_run=a.dry_run)
    except (S.SetError, SP.SpreadError, ValueError) as exc:
        return fail(str(exc))
    env = ok({"set": a.name, "side": a.side, "dry_run": a.dry_run, "pages": rep.pages})
    for w_ in rep.warnings:
        env.warn("side_gutter", w_)
    return env


# ── поіменний індекс сторінки ────────────────────────────────────────────────
class RosterArgs(BaseModel):
    name: str = Field(description="набір")
    file: str = Field(description="JSON переліку осіб: {\"source\": {...}, \"pages\": "
                                  "{сторінка: [{name|given,patronymic,surname, relation, age, "
                                  "household}]}}")
    dry_run: bool = Field(default=False, description="лише заміряти прив'язку, нічого не писати")


@op("train.roster", summary="Поіменний індекс сторінки — підказка арбітрам і ворота злиття",
    args=RosterArgs, mutates=True, section=SECTION,
    skill="label-lines",
    when="до кадрів є поіменний індекс (FamilySearch, Geneteka): хто в рядку й скільки "
         "йому років")
def train_roster(a: RosterArgs) -> Envelope:
    """Прив'язати осіб індексу до рядків імені й смужок віку кожної сторінки.

    Пари лягають джерелом підказок (`ІНДЕКС` біля рядка, `ІНДЕКС-СТОР` — увесь
    перелік), а ворота імпорту понижують власну назву, якої в індексі сторінки
    немає, і вік, що розходиться з індексом без опори в голосах.
    """
    from nyshporka.train import roster as RO
    from nyshporka.train import sets as S

    try:
        rep = RO.build(a.name, Path(a.file), dry_run=a.dry_run)
    except (S.SetError, RO.RosterError, ValueError) as exc:
        return fail(str(exc))
    d = rep.summary()
    d["dry_run"] = a.dry_run
    d["per_page"] = [{"page": p.page, "persons": p.persons, "matched": p.matched,
                      "ages": len(p.ages), "name_lines": p.name_lines,
                      "reliable": p.reliable} for p in rep.pages]
    env = ok(d)
    for w_ in rep.warnings:
        env.warn("roster_page", w_)
    if rep.missing:
        env.warn("roster_missing", f"сторінок переліку немає в наборі: "
                                   f"{', '.join(rep.missing[:10])}"
                                   f"{' …' if len(rep.missing) > 10 else ''}")
    return env


# ── завдання арбітрам ────────────────────────────────────────────────────────
class ExportArgs(BaseModel):
    name: str = Field(description="набір")
    pages: str = Field(default="", description="кома-список сторінок; порожньо — усі")
    pages_per_file: int = Field(default=3, description="сторінок на файл-завдання")
    only_missing: bool = Field(default=False, description="лише рядки без злиття")
    drafts: str = Field(default="", description="кома-список голосів; порожньо — усі")
    out: str = Field(default="", description="куди класти; порожньо — _tasks у наборі")
    no_sheets: bool = Field(default=False, description="без аркушів із рамками")
    no_hints: bool = Field(default=False, description="без стороннього прочитання сторінок "
                                                      "(контрольний захід для порівняння)")
    procedure: str = Field(default="arbiter",
                           description="arbiter — обрати між голосами; crop-read — читати "
                                       "кожен рядок по кропу з людським джерелом поруч")


@op("train.export", summary="Завдання арбітрам: голоси по сторінках + аркуші з рамками",
    args=ExportArgs, mutates=True, long=True, section=SECTION,
    skill="label-lines",
    when="завдання арбітрам: голоси по сторінках і аркуші з рамками")
def train_export(a: ExportArgs) -> Envelope:
    """Файли-завдання для агентів-арбітрів — по межах сторінок, з аркушами.

    🔴 Зводить не чужий API, а сесія користувача: платить той, чий агент читає.
    Порожні смужки відсіює скрипт за часткою чорнила, не око арбітра.
    """
    from nyshporka.train import sets as S
    from nyshporka.train import tasks as T

    try:
        rep = T.export_tasks(a.name, pages=_csv(a.pages), pages_per_file=a.pages_per_file,
                             only_missing=a.only_missing, drafts=_csv(a.drafts) or None,
                             out=Path(a.out) if a.out else None, sheets=not a.no_sheets,
                             hints=not a.no_hints, procedure=a.procedure)
    except (S.SetError, T.TaskError) as exc:
        return fail(str(exc))
    env = ok({"set": a.name, "out": str(rep.out), "files": [str(f) for f in rep.files],
              "rows": rep.rows, "pages": rep.pages, "dropped_blank": rep.dropped_blank,
              "sheets": rep.sheets})
    for w in rep.warnings:
        env.warn("export", w)
    if rep.dropped_blank:
        env.warn("blank_dropped", f"порожніх смужок відсіяно: {len(rep.dropped_blank)}")
    if rep.files:
        env.suggest("train.import", "коли арбітри напишуть *.answer.json — забрати їх")
    return env


class ImportArgs(BaseModel):
    name: str = Field(description="набір")
    tasks: str = Field(default="", description="тека з відповідями; порожньо — _tasks у наборі")
    keep_old: bool = Field(default=False, description="попереднє злиття лишити як merge_old")


@op("train.import", summary="Забрати відповіді арбітрів у злиття і прогнати ворота",
    args=ImportArgs, mutates=True, section=SECTION,
    skill="label-lines",
    when="забрати відповіді арбітрів у злиття і прогнати ворота")
def train_import(a: ImportArgs) -> Envelope:
    """Відповіді → `drafts/merge/`, і одразу ворота: маркери, белькіт, зсув.

    Часткові файли законні: арбітр пише порціями, а другий захід доливає.
    Понижене до `low` лишається видимим — у корпус воно не йде.
    """
    from nyshporka.train import sets as S
    from nyshporka.train import tasks as T

    try:
        rep = T.import_answers(a.name, tasks_dir=Path(a.tasks) if a.tasks else None,
                               keep_old=a.keep_old)
    except (S.SetError, T.TaskError) as exc:
        return fail(str(exc))
    st = _registry().stats(a.name)
    env = ok({"set": a.name, "files": rep.files, "rows": rep.rows, "pages": rep.pages,
              "conf": rep.conf, "rejected": rep.rejected,
              "gates": [g.as_dict() for g in rep.gates], "splits": rep.splits,
              "stats": st})
    for w in rep.warnings:
        env.warn("gate", w)
    n_susp = sum(len(g.suspects) for g in rep.gates)
    if n_susp:
        env.warn("suspects", f"{n_susp} рядків на очі людині (розбіжність або домисел): "
                             f"nysh train gates --set {a.name} --suspects")
    if st["merge"]:
        env.suggest("train.sets", f"злиття набору: {st['n_merged']} рядків "
                                  f"(h{st['merge']['high']}/m{st['merge']['med']}/"
                                  f"l{st['merge']['low']})")
    return env


class GatesArgs(BaseModel):
    name: str = Field(description="набір")
    suspects: bool = Field(default=False, description="показати рядки на очі людині")
    gt: bool = Field(default=False, description="звірити якір ручних міток із голосами")
    lower: bool = Field(default=False, description="підозрілі без опори → low у відповідях "
                                                   "арбітрів і повторний імпорт (коли "
                                                   "людина їх свідомо не дивиться)")
    dry_run: bool = Field(default=False, description="з --lower: лише порахувати")


@op("train.gates", summary="Ворота злиття окремо: підозрілі рядки, якір ручних міток",
    args=GatesArgs, section=SECTION,
    skill="label-lines",
    when="ворота злиття: підозрілі рядки, якір ручних міток")
def train_gates(a: GatesArgs) -> Envelope:
    """Те, що ворота не понижують самі, а лише показують.

    Розбіжність голосів і неопертість злиття — сигнали «тут важко», а не
    «тут не текст»; вирок виносить людина, дивлячись на кроп.
    """
    from nyshporka.train import gate as G
    from nyshporka.train import sets as S
    from nyshporka.train import tasks as T

    reg = _registry()
    try:
        spec = reg.load(a.name)
    except S.SetError as exc:
        return fail(str(exc))
    d: dict[str, Any] = {"set": a.name}
    if a.lower:
        lr = T.lower_suspects(a.name, dry_run=a.dry_run)
        d["lowered"] = lr.lowered
        d["lower_missing"] = lr.missing
        d["dry_run"] = a.dry_run
        if lr.imported is not None:
            d["merge_conf"] = dict(lr.imported.conf)
    if a.suspects or (not a.gt and not a.lower):
        d["suspects"] = T.suspects_of(a.name)
    if a.gt:
        voices = spec.voices()

        def _vl(pg: str) -> list[list[str]]:
            return [reg.draft_lines(spec, v, pg) or [] for v in voices]

        d["gt_shifted"] = G.audit_marks(reg.marks(a.name), _vl)
    env = ok(d)
    if a.lower and lr.unreadable:
        env.warn("lower_unreadable", f"файли відповідей не розібрано — рядки в них не понижено: "
                                     f"{', '.join(lr.unreadable[:10])}"
                                     f"{' …' if len(lr.unreadable) > 10 else ''}")
    if d.get("gt_shifted"):
        env.warn("gt_shift", f"{len(d['gt_shifted'])} ручних міток мають якір на іншому "
                             f"індексі — перевірити, чи не з'їхала нумерація кропів")
    if not spec.merge() and not a.gt:
        env.warn("no_merge", "злиття ще немає — нема що перевіряти")
    return env


class SheetsArgs(BaseModel):
    name: str = Field(description="набір")
    pages: str = Field(default="", description="кома-список сторінок; порожньо — усі")
    out: str = Field(default="", description="куди; порожньо — _sheets у наборі")


@op("train.sheets", summary="Аркуші сторінок із пронумерованими рамками рядків",
    args=SheetsArgs, mutates=True, long=True, section=SECTION,
    skill="label-lines",
    when="аркуші сторінок із пронумерованими рамками рядків")
def train_sheets(a: SheetsArgs) -> Envelope:
    """Аркуш для арбітра окремо від експорту — для дозаходу чи очного проходу."""
    from nyshporka.train import sets as S
    from nyshporka.train import sheets as SH
    from nyshporka.train import tasks as T

    reg = _registry()
    try:
        spec = reg.load(a.name)
    except S.SetError as exc:
        return fail(str(exc))
    pages = _csv(a.pages) or sorted(reg.crop_pages(spec))
    if not pages:
        return fail(f"у наборі «{a.name}» немає кропів — спершу `nysh train cut`")
    out = Path(a.out) if a.out else reg.set_dir(a.name) / T.SHEETS_DIR
    rep = SH.make_sheets(a.name, pages, out)
    env = ok({"set": a.name, "out": str(out),
              "pages": {pg: [f.name for f in files] for pg, files in rep.pages.items()},
              "notes": rep.notes})
    for w in rep.warnings:
        env.warn("sheet", w)
    return env


class ViewArgs(BaseModel):
    name: str = Field(description="набір")
    page: str = Field(description="сторінка")
    mode: str = Field(default="strip", description="strip | zoom | ctx")
    lines: str = Field(default="", description="strip: «6-10,15»")
    line: int = Field(default=0, description="zoom/ctx: індекс рядка")
    frm: float = Field(default=0.0, description="zoom: початок фрагмента, частка ширини")
    to: float = Field(default=1.0, description="zoom: кінець фрагмента, частка ширини")
    k: float = Field(default=1.0, description="кратність збільшення (zoom типово 4)")
    pad: int = Field(default=200, description="ctx: поле навколо рамки, px")
    out: str = Field(default="", description="записати PNG сюди (порожньо — лише data URL)")


# `private=True`: `out` пише файл за шляхом від клієнта.
@op("train.view", summary="Показати кропи набору: смужка, зум, контекст на сторінці",
    args=ViewArgs, section=SECTION, private=True,
    skill="label-lines",
    when="показати кропи набору для розмітки: смужка, зум, контекст")
def train_view(a: ViewArgs) -> Envelope:
    """Картинка для ока — арбітра чи людини. У конверті — data URL і примітка."""
    from nyshporka.train import sets as S
    from nyshporka.train import view as V

    try:
        if a.mode == "strip":
            lines = V.parse_lines(a.lines) if a.lines else [a.line]
            shot = V.strip(a.name, a.page, lines)
        elif a.mode == "zoom":
            shot = V.zoom(a.name, a.page, a.line, frm=a.frm, to=a.to,
                          k=a.k if a.k != 1.0 else 4.0)
        elif a.mode == "ctx":
            shot = V.ctx(a.name, a.page, a.line, pad=a.pad, k=a.k)
        else:
            return fail(f"режим «{a.mode}» невідомий: strip | zoom | ctx")
    except (S.SetError, V.ViewError, ValueError) as exc:
        return fail(str(exc))
    written = ""
    if a.out:
        Path(a.out).write_bytes(shot.png)
        written = str(Path(a.out))
    return ok({"set": a.name, "page": a.page, "mode": a.mode, "width": shot.width,
               "height": shot.height, "note": shot.note, "file": written,
               "image": shot.data_url})


# ── вкладка «Розмітка» ───────────────────────────────────────────────────────
def _store(name: str) -> Any:
    from nyshporka.train import store as ST

    return ST.Store(name)


class QueueArgs(BaseModel):
    name: str = Field(default="", description="набір")
    pack: str = Field(default="", description="пакет розмітки — одна черга з усіх його наборів (замість name)")
    mode: str = Field(default="spread", description="spread | useful | page | sequential | names")
    page: str = Field(default="", description="сторінка для режиму page")
    limit: int = Field(default=400, description="стеля рядків у черзі")
    include_blank: bool = Field(default=False, description="показувати порожні смужки")
    min_chars: int = Field(default=2, description="коротші рядки (за чернеткою) не показувати")
    fresh: bool = Field(default=False, description="пропускати рядки, які вже звели арбітри (злиття high/med)")
    merged_only: bool = Field(default=False, description="лише рядки, які вже звели арбітри (перевірка злиття); не разом з fresh")


@op("train.queue", summary="Черга рядків на розмітку — за розбіжністю голосів",
    args=QueueArgs, section=SECTION,
    tier="rare", skill="label-lines")
def train_queue(a: QueueArgs) -> Envelope:
    """Що показати людині першим: рядки, де голоси розійшлись, блоками з різних сторінок.

    🔴 `spread` — дефолт: модель, навчена на одному писарі, вміє читати одного
    писаря, а «найкорисніші» й «підряд» віддають сторінку цілком.
    """
    from nyshporka.train import sets as S

    if a.pack:
        from nyshporka.train import store as ST
        try:
            got = ST.pack_queue(a.pack, mode=a.mode, limit=max(1, min(2000, a.limit)),
                                include_blank=a.include_blank, min_chars=a.min_chars, fresh=a.fresh,
                                merged_only=a.merged_only)
        except S.SetError as exc:
            return fail(str(exc))
        env = ok(got)
        if not got["items"]:
            env.warn("queue_empty", "у пакеті рядків не лишилось — усі розмічені, короткі або вже зведені")
        return env
    try:
        st = _store(a.name)
        got = st.queue(a.mode, a.page, max(1, min(2000, a.limit)), a.include_blank,
                       min_chars=a.min_chars, fresh=a.fresh, merged_only=a.merged_only)
    except S.SetError as exc:
        return fail(str(exc))
    env = ok(got)
    if len(st.spec.drafts) < 2:
        env.warn("one_voice", "у наборі лише один голос — черга не бачить розбіжності "
                              "й іде підряд; додайте другий: nysh train voices")
    if not got["items"]:
        env.warn("queue_empty", "у цьому режимі рядків не лишилось — усі розмічені "
                                "або порожні (увімкніть «показувати порожні»)")
    return env



class PagesArgs(BaseModel):
    name: str = Field(description="набір")


@op("train.pages", summary="Сторінки набору зі станом: рядків, ручних міток, зведено арбітрами",
    args=PagesArgs, section=SECTION,
    tier="rare", skill="label-lines")
def train_pages(a: PagesArgs) -> Envelope:
    """Вибір сторінки на екрані «Розмітка»: людина бачить, де злиття є, а де ні."""
    from nyshporka.train import sets as S

    try:
        return ok({"name": a.name, "pages": _store(a.name).page_states()})
    except S.SetError as exc:
        return fail(str(exc))


class PacksArgs(BaseModel):
    pass


@op("train.packs", summary="Пакети розмітки: людські назви черг і їхні набори",
    args=PacksArgs, section=SECTION,
    tier="rare", skill="label-lines")
def train_packs(a: PacksArgs) -> Envelope:
    """Що показати людині у виборі черги. Порожньо — пакетів у просторі немає, екран показує набори."""
    packs = _registry().packs()
    return ok({"packs": [{"name": k, "sets": v, "n_sets": len(v)} for k, v in sorted(packs.items())]})

class LineArgs(BaseModel):
    name: str = Field(description="набір")
    page: str = Field(description="сторінка")
    idx: int = Field(description="індекс кропа")
    span: int = Field(default=2, description="сусідніх рядків з кожного боку")


@op("train.line", summary="Один рядок для розмітки: кроп, голоси, сусіди, збережене",
    args=LineArgs, section=SECTION,
    tier="rare", skill="label-lines")
def train_line(a: LineArgs) -> Envelope:
    """Кроп як data URL плюс усе, що людині треба бачити поруч із ним."""
    from nyshporka.train import sets as S

    try:
        return ok(_store(a.name).line(a.page, a.idx, max(1, min(5, a.span))))
    except S.SetError as exc:
        return fail(str(exc))


class PageArgs(BaseModel):
    name: str = Field(description="набір")
    page: str = Field(description="сторінка")
    max_px: int = Field(default=1800, description="довга сторона зображення")


@op("train.page", summary="Сторінка набору з рамками рядків — звідки ця смужка",
    args=PageArgs, section=SECTION,
    tier="rare", skill="label-lines")
def train_page(a: PageArgs) -> Envelope:
    """Зменшений скан із рамками з мети нарізки; на зумі — 3600 px."""
    from nyshporka.train import sets as S

    try:
        return ok(_store(a.name).page_image(a.page, a.max_px))
    except S.SetError as exc:
        return fail(str(exc))
    except Exception as exc:
        return fail(f"сторінку «{a.page}» показати нічим: {exc}")


class SaveArgs(BaseModel):
    name: str = Field(description="набір")
    page: str = Field(description="сторінка")
    idx: int = Field(description="індекс кропа")
    text: str = Field(default="", description="текст рядка як на аркуші")
    status: str = Field(default="ok", description="ok | skip | unsure")
    kind: str = Field(default="hand", description="hand | print | mixed")
    draft: str = Field(default="", description="чернетка, яку людина бачила")
    secs: float = Field(default=0.0, description="скільки секунд пішло")


@op("train.save", summary="Записати ручну мітку рядка",
    args=SaveArgs, mutates=True, section=SECTION,
    tier="rare", skill="label-lines")
def train_save(a: SaveArgs) -> Envelope:
    """Append-only: історія правок зберігається, останній запис виграє.

    Маркери розбіжності знімаються на вході — `lines.jsonl` є джерелом
    правди, і маркер, прийнятий одним Enter, лишився б у ньому назавжди.
    """
    from nyshporka.train import sets as S

    try:
        rec = _store(a.name).save(a.page, a.idx, a.text, a.status, kind=a.kind,
                                  draft=a.draft, secs=a.secs)
    except S.SetError as exc:
        return fail(str(exc))
    return ok({"rec": rec})


class StatsArgs(BaseModel):
    name: str = Field(description="набір")


@op("train.stats", summary="Поступ розмітки набору: зроблено, темп, CER голосу проти людини",
    args=StatsArgs, section=SECTION,
    skill="label-lines",
    when="поступ розмітки набору: зроблено, темп, CER")
def train_stats(a: StatsArgs) -> Envelope:
    """Знаменники розмітки, і вимірювач: наскільки кожен голос і злиття помиляються.

    `cer_merge` понад ~0.10 означає, що арбітри працювали погано і корпус із
    такого злиття гірший за відсутній. `cer_by_voice` — те саме по кожному
    голосу, з власним знаменником `lines` (на скількох рядках голос щось
    прочитав); `cer_draft` — перший непорожній голос (стара форма поля).
    """
    from nyshporka.train import sets as S

    try:
        d = _store(a.name).stats()
    except S.SetError as exc:
        return fail(str(exc))
    env = ok(d)
    if d["cer_draft"] is not None and d["cer_lines"] < 20:
        env.warn("cer_small", f"CER голосу міряно лише на {d['cer_lines']} рядках — "
                              f"на такому числі він ще нічого не доводить")
    merge = (d.get("cer_by_voice") or {}).get(S.MERGE_ID) or {}
    if merge and d["cer_lines"] >= 20 and int(merge.get("lines") or 0) < 20:
        env.warn("cer_small", f"CER злиття міряно лише на {merge.get('lines')} рядках з "
                              f"{d['cer_lines']} — на такому числі він ще нічого не доводить")
    return env


class SuggestArgs(BaseModel):
    name: str = Field(description="набір")
    q: str = Field(description="початок фрази")
    limit: int = Field(default=6, description="скільки підказок")


@op("train.suggest", summary="Автодоповнення з уже введених міток",
    args=SuggestArgs, section=SECTION,
    tier="rare", skill="label-lines")
def train_suggest(a: SuggestArgs) -> Envelope:
    """У метриці рядки повторюються: формула набирається один раз."""
    from nyshporka.train import sets as S

    try:
        return ok({"items": _store(a.name).suggest(a.q, max(1, min(20, a.limit)))})
    except S.SetError as exc:
        return fail(str(exc))


# ── навчальні пари з нотатника справи ────────────────────────────────────────
class FromNotesArgs(BaseModel):
    case: str = Field(description="справа, чиї звірені оком рядки взяти")


@op("train.from_notes", summary="Набір із звірених оком рядків нотатника справи",
    args=FromNotesArgs, mutates=True, section=SECTION,
    skill="label-lines",
    when="набір для розмітки зі звірених оком рядків нотатника")
def train_from_notes(a: FromNotesArgs) -> Envelope:
    """Свої записи `reading` справи → набір `notes-<справа>` (кроп ↔ звірене).

    🔴 Окреме джерело корпусу (`notes`), а не `gt`: рядки відібрані там, де
    модель помилилась. Кроп ріжеться з власного кадру тією самою нарізкою, що
    `train cut` (кеш сегментації або полігон рядка); кадру чи полігона немає —
    запис названо у відповіді (`no_frame`, `no_poly`), а не загублено. Читання
    з певністю `low` лягає міткою `unsure` (`low`).
    """
    from nyshporka.train import notes as N

    try:
        got = N.from_notes(a.case)
    except (ValueError, N.NotesError) as exc:
        return fail(str(exc))
    env = ok(got)
    if not got["readings"]:
        env.warn("no_readings", "у нотатнику справи звірених рядків немає — "
                                "nysh note read <справа> <сторінка> --line N --text …")
    if got["no_box"]:
        env.warn("no_box", f"{len(got['no_box'])} записів без рамки рядка (прогін без "
                           "геометрії) — у набір не пішли")
    if got["no_frame"]:
        env.warn("no_frame", f"{len(got['no_frame'])} записів без кадру на цій машині — "
                             "у набір не пішли")
    if got["no_poly"]:
        env.warn("no_poly", f"{len(got['no_poly'])} записів без полігона рядка в прогоні "
                            "(лише рамка або геометрія розійшлась) — у набір не пішли: "
                            "прямокутник захопив би сусідні рядки")
    if got["low"]:
        env.warn("low", f"{len(got['low'])} читань із певністю low лягли міткою unsure — "
                        "у корпус ідуть лише з --include-unsure")
    return env


class FromPoolArgs(BaseModel):
    base: str = Field(default="", description="інша домівка пулу")
    since: int = Field(default=-1, description="id, після якого брати; -1 — з курсора наборів")
    limit: int = Field(default=500, ge=1, le=2000, description="записів за один запит")


@op("train.from_pool", summary="Набори з рядків, поширених іншими в Супрягу (власник)",
    args=FromPoolArgs, mutates=True, long=True, section=SECTION,
    private=True,
    skill="label-lines",
    when="набори з рядків, поширених іншими в Супрягу")
def train_from_pool(a: FromPoolArgs) -> Envelope:
    """Звірені рядки з кропами з пулу → набори `pool-<книга>`. Лише власнику.

    Поширити звірений рядок у Супрягу = погодитись, що власник проєкту візьме
    його в трен; іншим пул кропів не віддає. Без адмінського ключа пул
    відповідає 404 — і команда каже це словами.
    """
    from nyshporka.share import catalog, upload
    from nyshporka.train import notes as N

    tok = upload.token()
    if not tok:
        return fail("немає ключа Супряги: nysh share login")
    base = catalog.base_url(a.base)
    after = N.pool_cursor() if a.since < 0 else a.since
    rows: list[dict[str, Any]] = []
    dead: list[str] = []
    while True:
        try:
            got = upload._request("GET", f"{base}/admin/notes/crops?after={after}"
                                         f"&limit={a.limit}", auth=tok)
        except upload.UploadError as exc:
            if exc.status == 404:
                return fail("пул не дає перелік кропів цьому ключу: він лише для "
                            "власника проєкту")
            return fail(str(exc))
        batch = [r for r in got.get("rows") or [] if isinstance(r, dict)]
        rows += batch
        dead = [str(u) for u in got.get("dead") or []]
        if len(batch) < a.limit:
            break
        after = max(int(r.get("cid") or r.get("id") or 0) for r in batch)

    def fetch(uid: str) -> bytes:
        return upload._get_bytes(f"{base}/admin/notes/crops/{uid}.jpg", auth=tok)

    rep = N.from_pool(rows, fetch, dead=dead)
    env = ok(rep)
    if rep["failed"]:
        env.warn("failed", f"{len(rep['failed'])} записів не взято — причини в `failed`; "
                           "курсор став перед першим із них, тож повтор їх візьме")
    if rep["low"]:
        env.warn("low", f"{len(rep['low'])} читань із певністю low лягли міткою unsure — "
                        "у корпус ідуть лише з --include-unsure")
    return env
