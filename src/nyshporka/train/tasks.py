"""📨 Завдання арбітрам і зворотний імпорт: файли замість API.

Зводить голоси рушія не чужий сервіс, а сесія агента користувача та її
підагенти: завдання лягає файлом, арбітр ДИВИТЬСЯ на аркуш і кропи, пише
відповідь поруч, `import` забирає її в `drafts/merge/` і одразу проганяє
ворота. Зовнішній LLM-API у цьому каналі не викликається: платить той, чий
агент читає, і він бачить, за що.

Формат завдання (усе, що міняє читання, — ПЕРЕД рядками):

    <!-- ЗАВДАННЯ 1 з 3 · набір demo · рядків 212 · сторінки 0001, 0012 -->
    …шапка: куди писати відповідь і що запустити далі…
    Джерело: <domain>
    Правила: …
    ★ АРКУШІ З РАМКАМИ · ★ ЗГОРТКА ОДНОСТАЙНИХ · ★ СЛОВНИК СПРАВИ
    Поверни ЛИШЕ JSON …
    Рядки:
    0001:0
      A: …
      B: …
    0001:1
      = …

Відповідь — `<стем>.answer.json`: `{"0001:0": {"m": "текст", "c": "high|med|low"}}`.
Частковий файл законний: арбітр пише порціями, `import` бере, що є.

🔴 Завдання ріжеться ПО МЕЖАХ СТОРІНОК, і прапорця «по N рядків» немає.
Розірваний між двома арбітрами аркуш коштує двічі й дає два написання одного
прізвища — причт розколюється рівно по межі агента.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from nyshporka.core.workspace import Workspace, workspace
from nyshporka.train import gate as G
from nyshporka.train import sets as S
from nyshporka.utils.atomic import CorruptFileError, atomic_write_text, read_json, write_json

TASKS_DIR = "_tasks"
SHEETS_DIR = "_sheets"
VOICES = "ABCDEF"
DEFAULT_DOMAIN = "архівний рукопис XIX — початку XX ст., дореформена орфографія"

HEAD = """<!-- ЗАВДАННЯ {n} з {total} · набір {set} · рядків {rows} · сторінки {pages} -->
Відповідь — файл {stem}.answer.json поруч із цим. Пиши його порціями (кожні 25 рядків),
щоразу цілком тим, що вже зведено. Далі: {next_cmd}
─────────────────────────────────────────────────────────────────────────────
"""

#: Як зводиться рядок. `arbiter` — голоси сильні, арбітр обирає між ними й
#: дивиться кроп на власних назвах. `crop-read` — голоси слабкі (рука, якої
#: модель не знає): сліпий арбітр на скорописі XVII ст. дав CER 32% проти
#: палеографа, а читання кожного рядка по кропу з людським виданням поруч —
#: 693 рядки med (пак 6 Регента, 12.10.2026). Формат відповіді той самий.
PROCEDURES = ("arbiter", "crop-read")

RULES = """Ти зводиш {k} машинних транскрипцій ОДНОГО рукописного рядка в один найкращий варіант.

Джерело: {domain}

Правила:
1. Вихід має бути якнайближчим до того, що РЕАЛЬНО написано на аркуші. {voices} — незалежні зашумлені спостереження одного тексту.
2. Зберігай орфографію джерела як є, за письмом справи (кирилиця XIX ст.: ѣ, ъ у кінці слів, і, ѳ; латинка: ł, ń, ś, ż, ó). Не модернізуй і не перекладай на інше письмо.
3. НЕ вигадуй слів, яких не підказує жоден варіант. Якщо всі нерозбірливі — віддай правдоподібніший і постав низьку впевненість. Власна назва (прізвище, ім'я, топонім) береться лише з голосів і словника; підписант кожного запису — не формула.
4. Знання формуляра застосовуй, але не підставляй формулу там, де варіанти їй явно суперечать.
5. 🔴 МАРКЕРІВ РОЗБІЖНОСТІ НЕ СТАВ. Жодних ‹A|B›, дужок, слешів, знаків питання, приміток «або». Де голоси розходяться — обери найправдоподібніший варіант і постав "c":"low". Такі маркери одного разу протекли в тренувальний корпус і осіли в алфавіті моделі.
6. 🔴 РЯДОК — ЦЕ СМУЖКА, А НЕ РЕЧЕННЯ. Він може починатися і закінчуватися на півслові. НЕ добудовуй обірване слово до повної форми — лишай рівно стільки, скільки прочитали голоси.
7. 🔴🔴 НІЧОГО НЕ ВИКИДАЙ. Довжина відповіді ≈ як у найдовшого голосу. Якщо початок або середина нерозбірливі — все одно дай найкращий здогад і постав "c":"low". Пропуск гірший за помилку: спотворене слово знайдеться нечітким пошуком, відсутнє — ніколи.
8. Смужка без тексту (лінійка графи, згин, просвічування) → "m": "" — порожня мітка, а не найкоротший здогад.
9. Впевненість: "high" — практично певен, "med" — основа зрозуміла або власна назва не звірена на збільшенні, "low" — здогад. Збіг більшості голосів — доказ, але не механічне правило: моделі споріднені й помиляються схоже.
"""

CROP_RULES = """Ти читаєш КОЖЕН рядок сам, на його кропі. Голоси {voices} — машинні прочитання цього рядка ({k} шт.), рушій цієї руки знає погано. Рядки з позначкою джерела (див. ★ ДЖЕРЕЛА) — людський текст. Усе це підказки; мітка — те, що написано на кропі.

Джерело: {domain}

Правила:
1. Мітка — рівно те, що видно на смужці, в орфографії рукопису. Умовності правопису (як писати виносні, ъ/ь, скорочення) — з розділу контексту справи й з опису джерела; без них — як у рукописі.
2. Людське джерело дає ПРОЧИТАННЯ СЛІВ, але не межі й не написання: видання розкриває скорочення, нормалізує, ставить свою пунктуацію, а межа рядка в ньому підібрана автоматично і буває зсунута на слово-два (позначка ⚠ — дивись першими). Що з джерела не видно на кропі — у мітку НЕ вписуй; що видно на кропі, а в джерелі немає — вписуй.
3. Джерело розходиться з кропом (інший варіант акту, пропуск видавця, інше ім'я) — вирішує кроп. Імена й числа звіряй на збільшенні (`zoom`): ширина слова в пікселях на літеру проти сусідніх слів — об'єктивний арбітр.
4. Ініціал чи розчерк великої літери, що стоїть на полі ПОЗА кропом, у мітку не входить: мітка — те, що всередині смужки.
5. 🔴 РЯДОК — ЦЕ СМУЖКА, А НЕ РЕЧЕННЯ. Обірване слово лишай обірваним, навіть якщо джерело дає його повністю.
6. 🔴 МАРКЕРІВ РОЗБІЖНОСТІ НЕ СТАВ. Жодних ‹A|B›, дужок, слешів, знаків питання. Не впевнений — обери найправдоподібніше і постав "c":"low".
7. Рядок іншим письмом (латинка в кириличній книзі) чи нечитабельний без людського тексту — найкращий здогад і "c":"low". Смужка без тексту → "m": "".
8. Впевненість: "high" — кожне слово звірене на кропі й збігається з людським джерелом або очевидне; "med" — текст певний, окремі літери чи виносні не звірені на збільшенні; "low" — здогад.
9. "low" — лише коли сам текст рядка вгадується: нечитабельно, джерело розходиться з кропом і кроп не дається, інше письмо. Сумнів тільки в обірваному слові на краю смужки, у кінцевому ъ/ь чи в одній виносній літері — це "med", не "low": такий рядок корисний для навчання, а "low" його викидає.
"""

#: Чому правило 9 окремо. Перший пакет Зводу з ноутбука (24.10.2026): на
#: контрольній сторінці агент поставив "low" 27 рядкам із 35, хоча CER саме
#: цих рядків — 4,4% (розбіжності на краях рядка й у кінцевому ь). Без
#: правила обережний агент викидає з корпусу добрі рядки.

SOURCES_NOTE = """
★ ДЖЕРЕЛА — текст поруч із голосами, не від рушія цього рядка. Позначка в рядку — ліворуч:
{items}
   🔴 Джерело — не голос рушія і не готова мітка: скільки б разів воно не
   збіглося з голосом, мітку вирішує смужка.
"""

PAGE_SOURCE_NOTE = """
★ ТЕКСТ ДЖЕРЕЛА ДО СТОРІНКИ {page} — {tag} («{title}»), ширше за рядки сторінки.
   Для контексту: звідки почався акт, хто сторони, де зсунулась межа рядка.
   «{text}»
"""

FOLD_NOTE = """
★ ЗГОРТКА ОДНОСТАЙНИХ. Рядок, позначений «=», — це місце, де ВСІ голоси дали
   однаковий текст. Переписуй його як є. 🔴 Але одностайність НЕ доводить
   правильність: моделі споріднені й помиляються схоже. Якщо в такому рядку
   стоїть ВЛАСНА НАЗВА — прізвище, ім'я, топонім, число, дата — він проходить
   очну звірку нарівні з рештою. Згортка економить твій вхід, а не твою увагу.
"""

SHEETS_NOTE = """
★ АРКУШІ З РАМКАМИ — `{path}`, сторінки: {pages}. Там зображення, де КОЖЕН
   рядок обведено рамкою з його номером (тим самим, що в id); великий аркуш
   порізаний сіткою на тайли `<скан>_t1.png`, `_t2.png`… із перекриттям. Дивись
   СПЕРШУ туди: аркуш дає формуляр, графи, підписантів і межі колонок одразу.
   Окремий кроп (`{crops}/<скан>/line_<NNN>.png`) бери лише на ВЛАСНИХ
   НАЗВАХ — сторінковий масштаб їх систематично псує.{clean}{gap}
"""

#: Для `crop-read` аркуш — лише карта: правило «кроп тільки на власних назвах»
#: суперечило б «кожен рядок на кропі» в тому самому завданні (сухий прогін Зводу 24.10).
SHEETS_NOTE_CROP = """
★ АРКУШІ З РАМКАМИ — `{path}`, сторінки: {pages}. Там зображення, де КОЖЕН
   рядок обведено рамкою з його номером (тим самим, що в id). Це КАРТА: де
   який акт, заголовок, поле, які рядки йдуть не по порядку. Читаєш кожен
   рядок на його кропі (`{crops}/<скан>/line_<NNN>.png` або `train view strip`
   по 6–8 рядків), імена й числа — на збільшенні (`train view zoom`).{clean}{gap}
"""

#: Рамки закривають текст, а смужка не бачить сусідньої графи: місяць у
#: графі «Луна», шапка колонки, кінець акту в сусідньому рядку (Логофет, 30.10).
CLEAN_NOTE = """
   Поруч лежать ті самі тайли БЕЗ рамок — `<скан>_c1.png`, `_c2.png`… (одним
   аркушем — `<скан>_c.png`): сторінка, як вона є. Дивись їх, коли треба
   зрозуміти рядок: у якій він графі, що в сусідній (місяць, число, ім'я),
   де продовження акту. Рядок разом із сусідніми графами крупно —
   `nysh train view ctx --set <набір> --page <скан> --line N --pad 800 --out <png>`.
   Сусіднє дає РОЗУМІННЯ, а не текст: у мітку йде лише те, що всередині смужки."""

GAP_NOTE = """
   ⚠ Для сторінок {gap_pages} аркуша НЕМА — там працюй із кропами."""

GLOSSARY_NOTE = """
★ СЛОВНИК СПРАВИ — власні назви, звірені оком на аркуші:
   {items}
   Коли голоси розходяться на слові, схожому на словникове, бери форму зі
   словника. 🔴 Але словник НЕ перебиває голоси: якщо всі читають щось інше
   (інший корінь, інша кількість складів) — це ІНША назва, і словникову
   підставляти ЗАБОРОНЕНО, навіть якщо вона в цій справі найчастіша.
"""

HINTS_NOTE = """
★ СТОРОННЄ ПРОЧИТАННЯ СТОРІНКИ — що про цю сторінку прочитали люди поза рушієм
   (форум, власник документа, опис). Це КОНТЕКСТ, а не мітка:
{items}
   Користуйся ним, щоб упізнати власну назву, яку голоси калічать, і щоб знати,
   де на аркуші шукати. 🔴 Але: «переклад» і «нормалізовано» — НЕ текст рядка,
   орфографію й скорочення бери з голосів і аркуша; читання бувають хибні й
   суперечливі; слово, якого не видно на смужці, у рядок НЕ вписуй.
"""

HINT_KINDS = {"literal": "дослівно", "normalized": "нормалізовано",
              "translation": "переклад", "interpretation": "тлумачення",
              "twin": "той самий запис іншим письмом"}
HINT_TRUST = {"published": "друковане наукове видання",
              "confirmed": "підтверджено власником документа",
              "agreed": "кілька людей згодні", "single": "одна відповідь",
              "disputed": "є суперечка"}


def source_items(spec: S.SetSpec) -> list[str]:
    """Опис кожного людського джерела — щоб агент знав, ЩО це і як ним брати."""
    out = []
    for h in spec.hint_sources:
        tags = [HINT_KINDS.get(h.kind, h.kind), HINT_TRUST.get(h.trust, h.trust),
                "по рядках" if h.level == "line" else "до сторінки"]
        head = f"   {h.tag} — «{h.title or h.id}»" + (f", {h.by}" if h.by else "")
        out.append(head + f" [{', '.join(t for t in tags if t)}]")
        if h.how:
            out.append(f"      як брати: {h.how}")
        out += [f"      ⚠ {c}" for c in h.caveats]
    return out


def page_source_blocks(reg: S.Registry, spec: S.SetSpec, pages: list[str]) -> list[str]:
    out = []
    for src in spec.hint_sources:
        if src.level != "page":
            continue
        data = reg.hint_data(spec, src)
        for pg in pages:
            v = data.get(pg)
            if v:
                out.append(PAGE_SOURCE_NOTE.format(page=pg, tag=src.tag,
                                                   title=src.title or src.id, text=v["text"]))
    return out


def hint_lines(spec: S.SetSpec, pages: list[str]) -> list[str]:
    out = []
    for pg in pages:
        for h in spec.page_hints.get(pg, []):
            tags = [HINT_KINDS.get(h.get("kind", ""), h.get("kind", "")),
                    HINT_TRUST.get(h.get("trust", ""), h.get("trust", ""))]
            part = f" ({h['part']})" if h.get("part") else ""
            tag = ", ".join(t for t in tags if t)
            out.append(f"   {pg}{part}: «{h.get('text', '')}»" + (f" [{tag}]" if tag else ""))
    return out


TAIL = """
Поверни ЛИШЕ JSON-об'єкт {{"<id>": {{"m": "<злитий рядок>", "c": "high|med|low"}}}} — рівно {n} ключів, ті самі id, у тому ж порядку.

Рядки:
{rows}"""

_PAIR_RE = re.compile(
    r'"([^"]+?)"\s*:\s*\{\s*"m"\s*:\s*"((?:[^"\\]|\\.)*)"\s*,\s*"c"\s*:\s*"(\w+)"')
_ID_RE = re.compile(r"^([^:\s]+):(\d+)$")


class TaskError(ValueError):
    """Немає голосів, сторінок або відповідей."""


# ── рядки завдання ───────────────────────────────────────────────────────────
def page_rows(reg: S.Registry, spec: S.SetSpec, page: str,
              voices: list[S.Draft]) -> list[dict[str, Any]]:
    """Рядки сторінки як N паралельних прочитань; порожні смужки пропущено."""
    cols = [reg.draft_lines(spec, d, page) or [] for d in voices]
    hints = reg.line_hints(spec, page) if spec.hint_sources else {}
    rows: list[dict[str, Any]] = []
    for i in range(max((len(c) for c in cols), default=0)):
        vals = [(c[i].strip() if i < len(c) else "") for c in cols]
        h = [(src.tag, v["text"], v.get("doubt", "")) for src, v in hints.get(i, [])]
        # Рядок, якого рушії не прочитали, а людина прочитала, — не порожній.
        if all(len(v) < 3 for v in vals) and not h:
            continue
        rows.append({"id": f"{page}:{i}", "page": page, "idx": i, "v": vals, "h": h})
    return rows


def pending_rows(reg: S.Registry, spec: S.SetSpec) -> dict[str, list[int]]:
    """Рядки, які пішли б у завдання й ще не зведені: {сторінка: [індекси]}.

    Той самий відбір, що в `export_tasks(only_missing=True)`: смужки без
    прочитання й без чорнила в завдання не йдуть, тож і незведеними не є.
    """
    conf = reg.merge_conf(spec)
    voices = spec.voices()
    own = spec.own_lines()
    out: dict[str, list[int]] = {}
    for pg in sorted(reg.crop_pages(spec)):
        for r in page_rows(reg, spec, pg, voices):
            if str(r["idx"]) in conf.get(pg, {}):
                continue
            if pg in own and r["idx"] not in own[pg]:
                continue
            png = reg.crop_path(spec, pg, r["idx"])
            if png is not None and G.ink_fraction(png) < G.INK_MIN:
                continue
            out.setdefault(pg, []).append(r["idx"])
    return out


def row_block(r: dict[str, Any], fold: bool) -> str:
    vs = r["v"]
    tail = [f"  {tag}: {text}" + (f"  ⚠ {doubt}" if doubt else "")
            for tag, text, doubt in r.get("h", [])]
    if fold and all(vs) and len(set(vs)) == 1:
        return "\n".join([f'{r["id"]}\n  = {vs[0]}', *tail])
    return "\n".join([r["id"]] + [f"  {VOICES[k]}: {v}" for k, v in enumerate(vs)] + tail)


def chunk_by_pages(rows: list[dict[str, Any]], pages_per_file: int) -> list[list[dict[str, Any]]]:
    by_page: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_page.setdefault(r["page"], []).append(r)
    pages = list(by_page)
    n = max(1, pages_per_file)
    return [[r for pg in pages[i:i + n] for r in by_page[pg]]
            for i in range(0, len(pages), n)]


def glossary_items(spec: S.SetSpec) -> list[str]:
    return [str(k) for k in spec.glossary if str(k).strip()]


# ── експорт ──────────────────────────────────────────────────────────────────
@dataclass
class ExportReport:
    set: str
    out: Path
    files: list[Path] = field(default_factory=list)
    rows: int = 0
    pages: list[str] = field(default_factory=list)
    dropped_blank: list[str] = field(default_factory=list)
    sheets: dict[str, list[str]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def export_tasks(name: str, *, pages: list[str] | None = None, pages_per_file: int = 3,
                 only_missing: bool = False, drafts: list[str] | None = None,
                 out: Path | None = None, sheets: bool = True, fold: bool = True,
                 skip_blank: bool = True, hints: bool = True, ws: Workspace | None = None,
                 image_of: Any = None, procedure: str = "arbiter",
                 next_cmd: str = "",
                 only: dict[str, list[int]] | None = None) -> ExportReport:
    """Завдання набору. `only` — {сторінка: [рядки]}: лише ці (решта пакета Зводу)."""
    if procedure not in PROCEDURES:
        raise TaskError(f"процедура «{procedure}» невідома: {' | '.join(PROCEDURES)}")
    w = ws if ws is not None else workspace()
    reg = S.registry(w)
    spec = reg.load(name)
    voices = spec.voices()
    if drafts:
        want = [d.strip() for d in drafts if d.strip()]
        by_id = {d.id: d for d in voices}
        missing = [d for d in want if d not in by_id]
        if missing:
            raise TaskError(f"голосів немає в наборі: {', '.join(missing)}; "
                            f"є: {', '.join(by_id) or '—'}")
        voices = [by_id[d] for d in want]
    if len(voices) < 2:
        raise TaskError(f"набору «{name}» потрібні щонайменше ДВА голоси, є "
                        f"{len(voices)} — `nysh train voices`")
    have = reg.crop_pages(spec)
    all_pages = sorted(have)
    if pages:
        unknown = [p for p in pages if p not in have]
        if unknown:
            raise TaskError(f"у наборі немає сторінок: {', '.join(unknown)}")
        all_pages = [p for p in all_pages if p in set(pages)]
    rows = [r for pg in all_pages for r in page_rows(reg, spec, pg, voices)]
    rep = ExportReport(set=name, out=out or reg.set_dir(name) / TASKS_DIR)
    # 🔴 Розворот двомовного бланка: половина кадру іншим письмом — двійник,
    # а не рядки набору. Арбітр бачить її підказкою, а зводити її тут — платити
    # за мітки, яких набір цього письма не прийме.
    own = spec.twin_own()
    if own:
        before = len(rows)
        rows = [r for r in rows if r["page"] not in own or r["idx"] in own[r["page"]]]
        if before != len(rows):
            rep.warnings.append(f"{before - len(rows)} рядків іншого письма (двійник) "
                                f"не експортовано")
    # Кадр-розворот, а набір зводить одну сторінку (`train side`): друга —
    # та сама рука за подвійну ціну. На аркуші вона лишається для контексту.
    sided = {pg: set(v) for pg, v in ((spec.side or {}).get("pages") or {}).items()}
    if sided:
        before = len(rows)
        rows = [r for r in rows if r["page"] not in sided or r["idx"] in sided[r["page"]]]
        if before != len(rows):
            rep.warnings.append(f"{before - len(rows)} рядків іншої сторінки розвороту "
                                f"не експортовано (набір зводить «{spec.side.get('side')}»)")

    if only is not None:
        rows = [r for r in rows if r["idx"] in set(only.get(r["page"]) or ())]
    if only_missing:
        # 🔴 «Зведено» — це наявність conf у меті, а не непорожній текст: арбітр
        # має право лишити смужку порожньою (`"m": ""`), і такий рядок не має
        # тягтися в кожен наступний захід як «ще не зроблений».
        conf = reg.merge_conf(spec)
        rows = [r for r in rows if str(r["idx"]) not in conf.get(r["page"], {})]
    if skip_blank:
        keep = []
        for r in rows:
            png = reg.crop_path(spec, r["page"], r["idx"])
            if png is not None and G.ink_fraction(png) < G.INK_MIN:
                rep.dropped_blank.append(r["id"])
            else:
                keep.append(r)
        rows = keep
    if not rows:
        rep.warnings.append("нічого експортувати: усі рядки вже зведені або порожні")
        return rep

    rep.out.mkdir(parents=True, exist_ok=True)
    chunks = chunk_by_pages(rows, pages_per_file)
    rep.rows = len(rows)
    rep.pages = sorted({r["page"] for r in rows})
    sheet_dir: Path | None = None
    if sheets:
        from nyshporka.train import sheets as SH

        sheet_dir = reg.set_dir(name) / SHEETS_DIR
        try:
            got = SH.make_sheets(name, rep.pages, sheet_dir, ws=w, image_of=image_of)
            rep.sheets = {pg: [p.name for p in files] for pg, files in got.pages.items()}
            rep.warnings += got.warnings
        except SH.SheetError as exc:
            rep.warnings.append(f"аркуші не зроблено: {exc}")
    domain = spec.domain or DEFAULT_DOMAIN
    k = len(voices)
    rules = CROP_RULES if procedure == "crop-read" else RULES
    sources = source_items(spec) if hints else []
    for n, ch in enumerate(chunks, 1):
        stem = f"{name}_part{n:02d}"
        ch_pages = sorted({r["page"] for r in ch})
        txt = HEAD.format(n=n, total=len(chunks), set=name, rows=len(ch), stem=stem,
                          pages=", ".join(ch_pages),
                          next_cmd=next_cmd or f"nysh train import --set {name}")
        txt += rules.format(k=k, domain=domain, voices=", ".join(VOICES[:k]))
        if sources:
            txt += SOURCES_NOTE.format(items="\n".join(sources))
            txt += "".join(page_source_blocks(reg, spec, ch_pages))
        if rep.sheets:
            have_sh = [p for p in ch_pages if rep.sheets.get(p)]
            gap = [p for p in ch_pages if not rep.sheets.get(p)]
            if have_sh:
                note = SHEETS_NOTE_CROP if procedure == "crop-read" else SHEETS_NOTE
                txt += note.format(
                    path=sheet_dir, pages=", ".join(have_sh), crops=reg.crops_of(spec),
                    clean=CLEAN_NOTE,
                    gap=GAP_NOTE.format(gap_pages=", ".join(gap)) if gap else "")
        if fold:
            txt += FOLD_NOTE
        items = glossary_items(spec)
        if items:
            txt += GLOSSARY_NOTE.format(items="; ".join(items))
        page_hints = hint_lines(spec, ch_pages) if hints else []
        if page_hints:
            txt += HINTS_NOTE.format(items="\n".join(page_hints))
        txt += TAIL.format(n=len(ch), rows="\n".join(row_block(r, fold) for r in ch))
        f = rep.out / f"{stem}.txt"
        f.write_text(txt, encoding="utf-8")
        rep.files.append(f)
    return rep


# ── відповіді ────────────────────────────────────────────────────────────────
def parse_answer(raw: str) -> dict[str, dict[str, str]]:
    """JSON відповіді — з фолбеком на регекс для обірваного файлу.

    Строгого `json.loads` замало: обірвана на ліміті відповідь не закриває
    об'єкт, і суворий парсер дає НУЛЬ там, де зведено 59 рядків із 60.
    """
    s = raw.strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-z]*\s*|\s*```$", "", s, flags=re.S)
    i, j = s.find("{"), s.rfind("}")
    if i >= 0 and j > i:
        try:
            got = json.loads(s[i:j + 1])
            if isinstance(got, dict):
                return {str(k): v for k, v in got.items() if isinstance(v, dict)}
        except json.JSONDecodeError:
            pass
    out: dict[str, dict[str, str]] = {}
    for k, m, c in _PAIR_RE.findall(s):
        try:
            out[k] = {"m": json.loads(f'"{m}"'), "c": c}
        except json.JSONDecodeError:
            out[k] = {"m": m, "c": c}
    return out


@dataclass
class ImportReport:
    set: str
    files: int = 0
    rows: int = 0
    pages: list[str] = field(default_factory=list)
    conf: dict[str, int] = field(default_factory=lambda: {"high": 0, "med": 0, "low": 0})
    rejected: list[str] = field(default_factory=list)
    gates: list[G.PageGate] = field(default_factory=list)
    splits: list[dict[str, Any]] = field(default_factory=list)
    twin_demoted: list[str] = field(default_factory=list)
    roster_demoted: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


_META_EVERY = 25  # сторінок між проміжними записами мети прийому


def import_answers(name: str, *, tasks_dir: Path | None = None, keep_old: bool = False,
                   ws: Workspace | None = None,
                   source: dict[str, Any] | None = None) -> ImportReport:
    """Забрати `*.answer.json` у `drafts/merge/` і прогнати ворота.

    `source` — звідки ці рядки (пакет Зводу, модель, помічник): лягає в мету
    злиття кожної зачепленої сторінки (`pages.<стор>.source`). Без нього
    походження рядків знала лише книга пакетів власника, а не сам набір, і
    збирач корпусу не міг відрізнити зведене чужою моделлю від свого.
    """
    w = ws if ws is not None else workspace()
    reg = S.registry(w)
    spec = reg.load(name)
    src = tasks_dir or reg.set_dir(name) / TASKS_DIR
    answers = sorted(src.glob("*.answer.json"))
    if not answers:
        raise TaskError(f"немає файлів *.answer.json у {src}")
    have = reg.crop_pages(spec)
    rep = ImportReport(set=name, files=len(answers))

    by_file: dict[str, dict[str, str]] = {}
    merged: dict[str, dict[str, str]] = {}
    for f in answers:
        got = parse_answer(f.read_text(encoding="utf-8", errors="replace"))
        ok_rows: dict[str, str] = {}
        for key, v in got.items():
            m = _ID_RE.match(key)
            if not m or m.group(1) not in have or "m" not in v:
                rep.rejected.append(f"{f.name}: {key}")
                continue
            merged[key] = v
            ok_rows[key] = str(v.get("m") or "")
        by_file[f.name] = ok_rows
        if len(got) and not ok_rows:
            rep.warnings.append(f"{f.name}: жоден ключ не належить набору")

    out = reg.merge_dir(spec)
    if keep_old and out.is_dir():
        old = out.parent / f"{S.MERGE_ID}_old"
        if old.exists():
            import shutil

            shutil.rmtree(old)
        out.rename(old)
    out.mkdir(parents=True, exist_ok=True)

    by_page: dict[str, dict[int, str]] = {}
    by_conf: dict[str, dict[int, str]] = {}
    for key, v in merged.items():
        pg, idx = key.rsplit(":", 1)
        i = int(idx)
        by_page.setdefault(pg, {})[i] = str(v["m"]).replace("\n", " ").strip()
        c = str(v.get("c", "")).strip().lower()
        by_conf.setdefault(pg, {})[i] = c if c in S.CONFS else "low"

    meta = read_json(out / S.META_FILE, default=None)
    if not isinstance(meta, dict):
        meta = {"version": 1, "model": "arbiters", "pages": {}}
    meta.setdefault("pages", {})
    meta["set"] = name
    voices = spec.voices()
    from nyshporka.train import roster as RO

    roster_st = RO.state(reg, spec)
    own_all = spec.own_lines()
    # 🔴 Обрив посеред прийому не сміє пустити в трен рядок без вироку воріт.
    # Доти мітки сторінок писались по одній, а `conf` — у мету лише після циклу;
    # рядок без `conf` корпус бере (так поводяться старі набори без поля), тож
    # обрив лишав нові мітки «прийнятими» в обхід воріт. Тепер спершу всі
    # торкнуті рядки йдуть у мету як `low` (з трену випадають), далі кожна
    # сторінка: мітки атомарно, і одразу її вирок воріт у мету.
    for pg, lines in by_page.items():
        pm = meta["pages"].setdefault(pg, {})
        pend = {str(k): str(v) for k, v in (pm.get("conf") or {}).items()}
        pend.update({str(i): "low" for i in lines})
        pm["conf"] = dict(sorted(pend.items(), key=lambda kv: int(kv[0])))
    if by_page:
        write_json(out / S.META_FILE, meta)
    try:
        for pg, lines in by_page.items():
            f = out / f"{pg}.txt"
            # 🔴 Дописуємо В НАЯВНЕ, а не перезаписуємо: другий захід доливає те,
            # чого бракувало, і затирання коштувало б усього першого.
            cur = f.read_text(encoding="utf-8").splitlines() if f.is_file() else []
            n = max([*lines, len(cur) - 1]) + 1
            cur += [""] * (n - len(cur))
            for i, t in lines.items():
                cur[i] = t
                rep.rows += 1
            page_meta = meta["pages"].setdefault(pg, {})
            conf_all = {int(k): str(v) for k, v in (page_meta.get("conf") or {}).items()}
            conf_all.update(by_conf.get(pg, {}))
            vlines = [reg.draft_lines(spec, d, pg) or [] for d in voices]

            def _ink(i: int, _pg: str = pg) -> float | None:
                p = reg.crop_path(spec, _pg, i)
                return G.ink_fraction(p) if p is not None else None

            gate = G.gate_page(pg, cur, vlines, conf_all, ink_of=_ink,
                               crop_of=lambda i, _pg=pg: reg.crop_path(spec, _pg, i),
                               support=literal_support(reg, spec, pg))
            rep.gates.append(gate)
            rep.twin_demoted += twin_gate(reg, spec, pg, cur, conf_all, set(lines))
            if roster_st:
                rep.roster_demoted += RO.gate_page(roster_st, pg, cur, conf_all, set(lines), vlines,
                                                   own_all.get(pg))
            atomic_write_text(f, "\n".join(cur) + "\n")
            page_meta["conf"] = {str(k): v for k, v in sorted(conf_all.items())}
            if source:
                page_meta["source"] = dict(source)
            if gate.shift_blocks:
                page_meta["shift_blocks"] = [list(b) for b in gate.shift_blocks]
            rep.pages.append(pg)
            # Мета росте з набором (`conf` на кожен рядок), і запис на кожній сторінці
            # робив прийом O(сторінок²) за байтами (повторна рецензія 13.12.2026).
            # Раз на пачку досить: сторінка, чий вирок не встиг у мету, після обриву
            # лишається `low` з попереднього запису — з трену випадає, а не проходить.
            if len(rep.pages) % _META_EVERY == 0:
                write_json(out / S.META_FILE, meta)
            for i in by_conf.get(pg, {}):
                rep.conf[conf_all.get(i, "low")] = rep.conf.get(conf_all.get(i, "low"), 0) + 1
    except BaseException:
        # Обрив (Ctrl+C, збій воріт) — вироки вже пройдених сторінок не губляться:
        # проміжний запис іде лише раз на пачку.
        if rep.pages:
            write_json(out / S.META_FILE, meta)
        raise
    meta["gate"] = {"demoted": sum(len(g.demoted) for g in rep.gates),
                    "marks_stripped": sum(len(g.marks_stripped) for g in rep.gates),
                    "shift_pages": [g.page for g in rep.gates if g.shift_blocks],
                    **({"twin_demoted": len(rep.twin_demoted)} if rep.twin_demoted else {}),
                    **({"roster_demoted": len(rep.roster_demoted)}
                       if rep.roster_demoted else {})}
    write_json(out / S.META_FILE, meta)
    if spec.merge() is None:
        spec.drafts.append(S.Draft(id=S.MERGE_ID, dir=f"{S.DRAFTS_DIR}/{S.MERGE_ID}"))
        reg.save(spec)
    rep.splits = G.spelling_splits(glossary_items(spec), by_file)
    for g in rep.gates:
        if g.marks_stripped:
            rep.warnings.append(f"{g.page}: маркери розбіжності зняті, рядки → low: "
                                f"{', '.join(map(str, g.marks_stripped[:10]))}")
        dense = {i for i, _ in g.dense}
        babble = [i for i in g.demoted if i not in dense]
        if babble:
            rep.warnings.append(f"{g.page}: понижено до low як белькіт/порожнє: "
                                f"{', '.join(map(str, babble[:10]))}"
                                f"{' …' if len(babble) > 10 else ''}")
        if g.dense:
            rep.warnings.append(f"{g.page}: понижено до low — мітка задовга для кропа: "
                                + ", ".join(f"{i} (×{r:.0f})" for i, r in g.dense[:10]))
        for a, b, off in g.shift_blocks:
            rep.warnings.append(f"{g.page}: рядки {a}–{b} зсунуті на {off:+d} відносно "
                                f"голосів — блок понижено до low, перевірити аркуш")
    if rep.twin_demoted:
        rep.warnings.append(f"власна назва без опори в двійнику → low: "
                            f"{len(rep.twin_demoted)} рядків (перші: "
                            f"{'; '.join(rep.twin_demoted[:6])})")
    if rep.roster_demoted:
        rep.warnings.append(f"за індексом осіб → low: {len(rep.roster_demoted)} рядків "
                            f"(перші: {'; '.join(rep.roster_demoted[:6])})")
    for sp in rep.splits:
        rep.warnings.append(f"словникове «{sp['term']}» має різні написання в різних "
                            f"файлах: {', '.join(sp['forms'])}")
    if rep.rejected:
        rep.warnings.append(f"відкинуто {len(rep.rejected)} ключів не з набору "
                            f"(перші: {', '.join(rep.rejected[:4])})")
    return rep


def twin_gate(reg: S.Registry, spec: S.SetSpec, page: str, merged: list[str],
              conf: dict[int, str], touched: set[int]) -> list[str]:
    """Власна назва мітки, якої немає в двійнику навіть віддалено, → `low`.

    Діє лише на рядки цього імпорту (`touched`) свого письма й лише там, де
    пари сторінки надійні (`twin.PAGE_PAIRED_MIN`): двійник із каші не суддя.
    ПРАВИТЬ `conf` на місці; повертає «сторінка:рядок «назва»» понижених.
    """
    from nyshporka.train import twin as TW

    text = TW.page_gate_text(reg, spec, page)
    if not text:
        return []
    own = spec.own_lines().get(page)
    out = []
    for i in sorted(touched):
        if own is not None and i not in own:
            continue
        if conf.get(i) == "low" or i >= len(merged) or not merged[i].strip():
            continue
        bad = TW.unsupported(merged[i], text)
        if bad:
            conf[i] = "low"
            out.append(f"{page}:{i} «{', '.join(bad[:3])}»")
    return out


def literal_support(reg: S.Registry, spec: S.SetSpec, page: str) -> dict[int, list[str]]:
    """Дослівний людський текст рядків сторінки — опора для воріт.

    Лише `kind=literal`: переклад чи нормалізоване прочитання з міткою не
    збігаються за побудовою, і «опора» на них нічого б не доводила. І лише
    без сумніву (`doubt`): підказку, позначену як можливо зсунуту, мітка не
    може «підтвердити», збігаючись із нею.
    """
    out: dict[int, list[str]] = {}
    for i, got in reg.line_hints(spec, page).items():
        texts = [v["text"] for src, v in got if src.kind == "literal" and not v.get("doubt")]
        if texts:
            out[i] = texts
    return out


def suspects_of(name: str, ws: Workspace | None = None) -> list[dict[str, Any]]:
    """Рядки злиття на очі людині: розбіжність голосів або неопертість."""
    w = ws if ws is not None else workspace()
    reg = S.registry(w)
    spec = reg.load(name)
    m = spec.merge()
    if m is None:
        return []
    voices = spec.voices()
    from nyshporka.train import roster as RO

    roster_st = RO.state(reg, spec)
    out: list[dict[str, Any]] = []
    for pg in sorted(reg.crop_pages(spec)):
        merged = reg.draft_lines(spec, m, pg)
        if not merged:
            continue
        vlines = [reg.draft_lines(spec, d, pg) or [] for d in voices]
        conf = reg.merge_conf(spec).get(pg, {})
        dens = {}
        for i, text in enumerate(merged):
            png = reg.crop_path(spec, pg, i) if text.strip() else None
            d = G.label_density(text, png) if png is not None else None
            if d is not None:
                dens[i] = d
        ratios = G.density_ratios(dens)
        support = literal_support(reg, spec, pg)
        from nyshporka.train import cut as C
        from nyshporka.train import roster as RO
        from nyshporka.train import twin as TW

        twins = TW.line_twins(reg, spec, pg)
        listed = RO.line_entries(roster_st, pg) if roster_st else {}
        try:
            geo = C.page_geometry(spec.source_run, pg, w) if spec.source_run else None
        except CorruptFileError:
            geo = None              # битий файл рамок сторінки: без ряду лічильника, не без воріт
        series = G.series_support(merged, (geo or {}).get("boxes") or [],
                                  int((geo or {}).get("size", [0])[0] or 0)) if geo else set()
        for i, text in enumerate(merged):
            if not text.strip() or conf.get(str(i)) == "low":
                continue
            vs = [v[i] if i < len(v) else "" for v in vlines]
            sig = G.signals(text, vs, None)
            why = ""
            if ratios.get(i, 0) >= G.DENSITY_SUSPECT:
                why = G.dense_why(ratios[i])
            elif G.supported(text, vs, support.get(i)):
                continue
            elif i in twins and TW.grounds(text, twins[i]):
                # Той самий запис іншим письмом — незалежне спостереження:
                # число чи ім'я, яке голоси розсипали, а двійник дав.
                continue
            elif i in listed and RO.grounds(text, *listed[i]):
                # Поіменний індекс дав ту саму особу чи той самий вік.
                continue
            elif i in series:
                # Число лягає в ряд лічильника своєї графи: сусіди згори й знизу
                # обрамлюють його з кроком не більше трьох.
                continue
            elif G.suspect(sig, text):
                why = "голоси розходяться"
            elif G.grounded(text, vs) < G.GROUNDED_MIN and len(text) >= 6:
                why = "не спирається на жоден голос"
            if why:
                out.append({"page": pg, "idx": i, "text": text, "voices": vs, "why": why})
    return out


@dataclass
class LowerReport:
    set: str
    lowered: list[str] = field(default_factory=list)   # «сторінка:рядок»
    missing: list[str] = field(default_factory=list)   # підозрілі без ключа у відповідях
    unreadable: list[str] = field(default_factory=list)  # файли відповідей, які не розібрано
    files: int = 0
    imported: ImportReport | None = None


def lower_suspects(name: str, *, dry_run: bool = False,
                   ws: Workspace | None = None) -> LowerReport:
    """Підозрілі рядки злиття без опори → `low` у відповідях арбітрів і повторний імпорт.

    Для набору, де людина підозрілих свідомо не дивиться: `low` у корпус не
    йде, тож сумнівний рядок, знятий у `low`, нічого не псує. Опора рахується
    тією самою `suspects_of` — голоси, людське джерело, двійник, індекс осіб,
    ряд лічильника; без неї рядок і є підозрілим.
    """
    w = ws if ws is not None else workspace()
    reg = S.registry(w)
    rep = LowerReport(set=name)
    # Хоч один голос дає ту саму мітку — це опора, хай би решта голосів і
    # розходилась: «Евдокія» при голосах «Евдокія / омота / Евдокія» не вигадана.
    want = {f"{s['page']}:{s['idx']}" for s in suspects_of(name, w)
            if not any(_squash(v) == _squash(s["text"]) for v in s["voices"] if v)}
    if not want:
        return rep
    src = reg.set_dir(name) / TASKS_DIR
    side = src / LOWERED_FILE
    before = read_json(side, default={}) if side.is_file() else {}
    if not isinstance(before, dict):
        before = {}
    seen: set[str] = set()
    to_write: list[tuple[Path, dict[str, Any]]] = []
    for f in sorted(src.glob("*.answer.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            # Імпорт розбирає такий файл поблажливо, а переписати його тут не можна,
            # не зіпсувавши: рядки з нього лишаються як є, і про це видно у звіті.
            rep.unreadable.append(f.name)
            continue
        if not isinstance(d, dict):
            rep.unreadable.append(f.name)
            continue
        hit = [k for k in want & set(d) if isinstance(d[k], dict)]
        seen.update(hit)
        changed = False
        for k in hit:
            if d[k].get("c") != "low":
                # Попередня оцінка арбітра — у бічний файл: правило опори може
                # змінитись, і без неї пониження не переглянути.
                if before.get(k) is None:
                    before[k] = d[k].get("c")
                d[k]["c"] = "low"
                rep.lowered.append(k)
                changed = True
        if changed:
            rep.files += 1
            to_write.append((f, d))
    rep.missing = sorted(want - seen)
    if rep.lowered and not dry_run:
        # Спершу попередні оцінки, потім відповіді, і обидва атомарно: обрив посередині
        # не лишає ні відповіді, з якої пропала оцінка, ні напівзаписаного файлу.
        write_json(side, before)
        for f, d in to_write:
            write_json(f, d, indent=1)
        rep.imported = import_answers(name, ws=w)
    return rep


#: Попередні оцінки рядків, понижених `lower_suspects`: {ключ: conf арбітра}.
LOWERED_FILE = "_lowered.json"
_SQUASH = re.compile(r"[\s.,:;\-—()\"'«»]")


def _squash(s: str) -> str:
    return _SQUASH.sub("", s or "").lower()

