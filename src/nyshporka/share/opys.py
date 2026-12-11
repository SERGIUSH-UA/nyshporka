"""🗂 Опис справи для картки каталогу: паспорт, реєстр опису, сховище сторінок.

Картка книги в пулі має кілька полів (назва, жанр, роки, місця, прізвища), і
без опису її заповнює агент модерації з вибірки тексту. Тут те саме
збирається з того, що дослідник уже встановив: паспорт теки справи, рядок
реєстру опису фонду, аркуші, вичитані оком.

🔴 Лише БІЛИМ СПИСКОМ полів. Паспорт і сховище сторінок — робочі файли
дослідження: у `note`, `clan_relevance`, `comment` лежать нотатки про рід,
посилання на осіб дерева й міркування, які не призначались нікому. Прибрати
з пакета «відомо приватне» означало б пропустити наступне приватне поле,
яке хтось допише в паспорт через місяць.

Мовчить у будь-якій халепі, як і `publish._links_from_registry`: немає
реєстру чи сховища — немає й відповідного ключа, пакування не падає.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

# Стеля переліку місць — та сама, що й у картки: одна межа на пакет і сервер.
from nyshporka.share.card import MAX_PLACES

#: Поля паспорта, які їдуть у `case` як є. Решта паспорта не їде НІКОЛИ.
SIDECAR_FIELDS = ("repository", "collection", "sheets", "langs", "script")

#: Поля рядка реєстру опису, які їдуть у `case.details.registry`.
REGISTRY_FIELDS = ("title", "title_src", "folios", "num_src", "year_from", "year_to")

MAX_SURNAMES = 300

_YEAR_MIN, _YEAR_MAX = 1400, 2100
#: Слово-прізвище: перше слово запису до пробілу, коми чи дужки.
_FIRST_WORD = re.compile(r"^[^\s,;()\[\]]+")


def genre(side: dict[str, Any], title: str = "") -> tuple[str, list[str]]:
    """Код жанру для картки й повний перелік типів записів.

    Картка тримає ОДИН код зі словника жанрів пакета (`record_type_labels`),
    а метрична книга дає три — народження, шлюби, смерті. Вибрати з них
    один означало б записати зведену метрику як «народження», тож для
    повної трійки є свій код `metric`, для двох частин із трьох —
    `metric_partial`; інша суміш коду не дає. Перелік типів їде окремо.
    """
    from nyshporka.library import _infer_record_types

    raw = str(side.get("doc_type") or side.get("record_type") or "")
    types = [str(t) for t in _infer_record_types(raw, str(side.get("title") or ""), title)]
    if set(types) == METRIC_TYPES:
        return "metric", types
    if len(types) == 2 and set(types) <= METRIC_TYPES:
        return "metric_partial", types
    return (types[0] if len(types) == 1 else ""), types


#: Три частини метричної книги. Разом вони — жанр `metric`.
METRIC_TYPES = frozenset({"birth", "marriage", "death"})


#: Ознаки того, що в полі `title` паспорта стоїть робоча нотатка, а не назва
#: справи: паспорти пишуться для себе, і рендер чи індекс FamilySearch
#: підписують тим, що важливо в ту мить.
#: ⚠ Без «черг»: він стирав справжню назву «…наряд 1-ї черги 1929 р.», а
#: нотатку «рендер із PDF для HTR-черги» й так ловлять «рендер» і «htr».
_NOTE_MARKERS = ("рендер", "htr", "не звірено", "немає", "fs-індекс")

#: Нотатка дослідника, вписана ВСЕРЕДИНУ справжньої назви. Вирізається лише
#: вона, назва лишається: «Метрична книга Н+Ш+С (титулка звірена 2026-07-09)»
#: → «Метрична книга Н+Ш+С».
#:
#: * дужки з датою роботи або словом звірки;
#: * хвіст від службової позначки — «FS-тег: …», «FS-місце: …», «⚠ У справі…»;
#: * жирне з Markdown (`**Петренка А.**`) — розмітка, не текст.
_NOTE_PARENS = re.compile(
    r"\s*\((?=[^()]*(?:звір|\b20\d\d-\d\d-\d\d\b|fs-|htr|рендер|перевір))[^()]*\)",
    re.IGNORECASE)
_NOTE_TAIL = re.compile(r"\s*[.;,]?\s*(?:\bFS-[\wА-Яа-яіїєґІЇЄҐ]+\s*:|⚠).*$",
                        re.IGNORECASE | re.DOTALL)
_MD_BOLD = re.compile(r"\*\*(.+?)\*\*")


def _strip_notes(raw: str) -> str:
    text = _MD_BOLD.sub(r"\1", raw)
    text = _NOTE_PARENS.sub("", text)
    text = _NOTE_TAIL.sub("", text)
    return " ".join(text.split()).strip(" ;,—-")
_WORKING_TITLE = re.compile(r"^\s*(spr-\S+|\d+(-\d+)*-?\S*)\s+—\s+")
#: «ДАХмО ф.315 оп.1 спр.203г: …» — шифра, яку картка вже показує окремо.
_SHIFRA_PREFIX = re.compile(r"^.{0,40}?спр\.\s*\S+\s*:\s*", re.IGNORECASE)


def _working(title: str) -> bool:
    low = title.casefold()
    # «[[File:ДАХмО 315-1-7195. 1823. Сповід» — обрізана вікірозмітка, не назва.
    return (bool(_WORKING_TITLE.match(title)) or any(m in low for m in _NOTE_MARKERS)
            or bool(_FS_STUB.search(title)) or "[[" in title
            or bool(_STUB_OBKHODU.search(title.strip())))


def title(side_title: str, row: dict[str, Any] | None, library: str = "") -> str:
    """Назва для картки: паспорт → реєстр опису → бібліотека справ.

    🔴 Картка — перше, що бачить людина й пошуковик, тож «spr-655 — рендер
    із PDF для HTR-черги» там гірше за порожнечу. Реєстр опису вичитаний із
    друкованого опису фонду й таких нотаток не має.
    """
    return (_clean(_ne_zahlushka_reiestru(side_title, row)) or _registry_title(row)
            or _clean(library))


def _ne_zahlushka_reiestru(side_title: str, row: dict[str, Any] | None) -> str:
    """Назва паспорта, якщо це не переписана туди заглушка реєстру.

    🔴 Обходи кладуть у паспорт назву з реєстру опису як є. Заглушку реєстру
    («Церковні записи, Подільська духовна консисторія (ф. 315)» на сотнях
    справ) `_registry_title` відкидає, а та сама назва з паспорта йшла в
    картку як справжня: 11.11.2026 так стояли 46 з 51 справи ф.315 партії.
    """
    side = str(side_title or "").strip()
    if not side or not row:
        return side
    if side == str(row.get("title") or "").strip() and not _registry_title(row):
        return ""
    return side


#: «spr-2462 — рендер із PDF для HTR-черги (Dekanat Bialocerkowski, 1750–1750)»:
#: справжня назва в дужках, роки після неї картка показує окремо.
_RENDER_TITLE = re.compile(r"\(([^()]+?)(?:,\s*\d{3,4}\s*[–-]\s*\d{3,4})?\)\s*$")


#: Позначки дослідника на початку назви («🔥 Подільська палата…») — не назва.
_LEADING_MARKS = re.compile(r"^[^\w«\"'(\[]+")


def clean_text(raw: str) -> str:
    """Вільний текст паспорта для картки — назва чи жанр без нотаток."""
    return _clean(raw)


def _clean(raw: str) -> str:
    own = _strip_notes(_LEADING_MARKS.sub("", str(raw or "")).strip())
    if own and _working(own):
        inner = _RENDER_TITLE.search(own)
        stripped = _WORKING_TITLE.sub("", own).strip()
        if inner and not _working(inner.group(1)):
            own = inner.group(1).strip()
        else:
            own = "" if _working(stripped) else stripped
    return _SHIFRA_PREFIX.sub("", own).strip() if own else ""


def sidecar_extras(side: dict[str, Any]) -> dict[str, Any]:
    """Опис справи з паспорта — лише поля з білого списку."""
    out: dict[str, Any] = {}
    for key in SIDECAR_FIELDS:
        val = side.get(key)
        if val not in (None, "", [], {}):
            out[key] = val
    # 🔴 Жанр із паспорта — вільний текст дослідника, і чиститься так само,
    # як назва: «Метрична книга Н+Ш+С (титулка звірена 2026-07-09)» їхала
    # у маніфест сирою.
    raw_type = _clean(str(side.get("record_type") or ""))
    if raw_type:
        out["record_type"] = raw_type
    dates = [str(side.get(k) or "").strip() for k in ("date_started", "date_ended")]
    if any(dates):
        out["dates"] = dates
    return out


def registry_row(shifra: str) -> dict[str, Any] | None:
    """Рядок реєстру опису для шифри; письмо літери зводить `registry_row`."""
    if not shifra.strip():
        return None
    try:
        from nyshporka.fonds.registry import registry_row as _row
        from nyshporka.pagestore import resolve_case

        ref = resolve_case(shifra)
        spr = str(ref.spr or "")
        i = len(spr)
        while i and not spr[i - 1].isdigit():
            i -= 1
        number, letter = spr[:i], spr[i:]
        row, _ = _row(ref.repo, ref.fond, ref.opys or "", number, letter)
        if row:
            return {**row, "_title_repeats": _povtory(ref.repo, ref.fond,
                                                      str(row.get("title") or ""))}
    except Exception:
        # Широко й навмисно: реєстр не обов'язковий, а падінь у нього багато
        # різних — немає простору, немає фонду, битий TSV.
        return None
    return None


#: Скільки справ фонду з тією самою назвою робить її заглушкою каталогу, а
#: не назвою справи: «Церковні записи, Подільська духовна консисторія
#: (ф. 315)» стоїть у реєстрі на сотнях справ.
STUB_REPEATS = 5
#: Заглушка каталогу FamilySearch: «f. 315-1-3574 Church Records Delo».
_FS_STUB = re.compile(r"church records|\bdelo\b", re.IGNORECASE)
#: Заглушки, які пишуть інструменти, а не опис: англійський підпис обходу FS
#: («Religious Records — taujna, Balta, Podolia»), загальник покажчика
#: («Церковні документи»), ім'я теки колекції («0230-01-1943 Gnatowscy»).
#: 28.10.2026 так стояли тисячі паспортів обходу ДАХмО.
_STUB_OBKHODU = re.compile(r"^[A-Za-z][A-Za-z ]+\s—\s|^церковні документи$|^\d{4}-\d{2}-\d+\s",
                           re.IGNORECASE)


def _povtory(repo: str, fond: str, title: str) -> int:
    """Скільки справ фонду в реєстрі мають саме цю назву."""
    if not title.strip():
        return 0
    try:
        from nyshporka.fonds.registry import fond_id_of, load_rows

        return sum(1 for r in load_rows(fond_id_of(repo, fond))
                   if str(r.get("title") or "") == title)
    except Exception:
        return 0


#: Джерела назви в реєстрі, яким картка не вірить: сирий OCR опису дає
#: «Саокт дворян по Баптскому» — у картці це гірше за порожнечу.
_UNTRUSTED_TITLE_SRC = frozenset({"ocr"})


def _registry_title(row: dict[str, Any] | None) -> str:
    """Назва з реєстру, якщо це назва справи, а не OCR і не заглушка каталогу.

    🔴 Заглушка гірша за порожнечу: «Церковні записи … (ф. 315)» на картці
    виглядає як назва, а називає фонд. Порожня картка чесно каже «без назви».
    """
    if not row or str(row.get("title_src") or "") in _UNTRUSTED_TITLE_SRC:
        return ""
    title = str(row.get("title") or "").strip()
    if _FS_STUB.search(title) or int(row.get("_title_repeats") or 0) >= STUB_REPEATS:
        return ""
    return title


def from_registry(row: dict[str, Any] | None) -> dict[str, Any]:
    if not row:
        return {}
    out = {k: row[k] for k in REGISTRY_FIELDS if row.get(k) not in (None, "")}
    if not trusted_registry_years(row):
        out.pop("year_from", None)
        out.pop("year_to", None)
    if not _registry_title(row):
        out.pop("title", None)
        out.pop("title_src", None)
    return out


#: Джерела років, яким картка не вірить. Рік каталогу FamilySearch — нижня
#: межа (найраніший документ у справі), а не роки справи: звірка з текстом
#: на 42 справах ф.315 розійшлася в 28, і «1795» виявлялось 1842–1886.
_UNTRUSTED_YEARS_SRC = frozenset({"fs"})


def trusted_registry_years(row: dict[str, Any] | None) -> list[int]:
    """Роки з реєстру опису — лише коли джерело не FamilySearch."""
    if not row or str(row.get("years_src") or "") in _UNTRUSTED_YEARS_SRC:
        return []
    ys = [int(row[k]) for k in ("year_from", "year_to") if str(row.get(k) or "").isdigit()]
    return [min(ys), max(ys)] if ys else []


#: Рік у тексті рушія — чотири цифри XVII–XX ст. окремим словом.
_RIK_TEKSTU = re.compile(r"(?<!\d)(1[6-9]\d\d)(?!\d)")
#: Найширший проміжок FS, який ще може бути роками однієї справи: «1795–1920» —
#: межі серії каталогу, а не справа.
FS_PROMIZHOK_MAX = 10
#: Скільки років має знайтись у тексті, щоб він щось підтверджував.
ROKIV_U_TEKSTI_MIN = 3


def roky_tekstu(storinky: dict[str, str]) -> Counter[int]:
    """Скільки разів кожен рік трапляється в тексті голосу."""
    out: Counter[int] = Counter()
    for t in storinky.values():
        out.update(int(y) for y in _RIK_TEKSTU.findall(t))
    return out


def roky_z_fs(side: dict[str, Any]) -> bool:
    """Роки паспорта — з каталогу FamilySearch: справа звідти, а джерела років не названо."""
    if str(side.get("years_src") or "") not in ("", "fs"):
        return False
    return bool(side.get("dgs") or side.get("fetched_from") == "familysearch"
                or str(side.get("years_src") or "") == "fs")


def fs_roky_pidtverdzheno(roky: list[int], tekst: Counter[int]) -> bool:
    """Роки FS — роки справи, коли найчастіший рік тексту лежить у їхніх межах.

    🔴 Рік каталогу FS — нижня межа серії, а не роки справи: звірка на 42
    справах ф.315 розійшлася в 28. Але рік, який повторюється в самому тексті
    справи, — підтвердження: на обході ДАХмО 28.10.2026 так лишилось 2 390 із
    ~3 200 років FS, а «1851» при найчастішому в тексті «1833» пішло геть.
    """
    if len(roky) != 2 or roky[1] - roky[0] > FS_PROMIZHOK_MAX:
        return False
    if sum(tekst.values()) < ROKIV_U_TEKSTI_MIN:
        return False
    naichastishyi = tekst.most_common(1)[0][0]
    return roky[0] <= naichastishyi <= roky[1]


def sidecar_years_from_fs(side: dict[str, Any]) -> bool:
    """Паспорт, чиї роки взято з індексу FamilySearch («FS-індекс (не звірено…)»)."""
    if str(side.get("years_src") or "") in _UNTRUSTED_YEARS_SRC:
        return True
    low = str(side.get("title") or "").casefold()
    return "fs-індекс" in low or "каталогу fs" in low


#: Вид документа з каталогу FamilySearch — українською для картки.
FS_TYPES = {
    "Religious Records": "Церковні записи",
    "Religious Marriage Records": "Метричні записи про шлюб",
    "Religious Birth Records": "Метричні записи про народження",
    "Religious Death Records": "Метричні записи про смерть",
    "Baptism Records": "Метричні записи про хрещення",
    "Metrical Books": "Метричні книги",
    "Parish Registers": "Парафіяльні книги",
    "Clergy Records": "Клірові відомості",
    "Confession Lists": "Сповідні розписи",
    "Court Records": "Судові записи",
    "Legal Records": "Судові записи",
    "Genealogies": "Родоводи",
    "Census Records": "Переписи",
    "Land Records": "Земельні записи",
    "Military Records": "Військові записи",
    "Individual Summary From Parish Registers": "Витяги з парафіяльних книг",
}
_FS_REGION_TAIL = re.compile(r",\s*(Podolia|Russian Empire)\b.*$", re.IGNORECASE)
#: Підпис обходу FS: «вид — місце».
_FS_PIDPYS = re.compile(r"^\s*([A-Za-z][A-Za-z ]+?)\s+—\s+(.+?)\s*$")


def fs_stub_title(raw: str) -> str:
    """«Religious Records — taujna, Balta, Podolia» → «Церковні записи · taujna, Balta
    (каталог FamilySearch)»: той самий вид і місце каталогу, але не англійською.

    Місце лишається латинкою, як у каталозі: перекласти його на село — справа
    прив'язки карти Супряги (`app.heo`), яка знає довідник поселень.
    """
    m = _FS_PIDPYS.match(str(raw or ""))
    if not m:
        return ""
    kind = FS_TYPES.get(m.group(1).strip(), "")
    if not kind:
        return ""
    place = _FS_REGION_TAIL.sub("", m.group(2)).strip(" ,")
    if place.casefold() in ("podolia", ""):
        place = "Поділля"
    return f"{kind} · {place} (каталог FamilySearch)"


def catalog_title(row: dict[str, Any] | None) -> str:
    """Назва з каталогу FamilySearch, коли в описі фонду назви немає.

    Лише вид документа й місце, обидва з рядка каталогу цієї справи, і з
    позначкою джерела: це опис каталогу, а не назва справи. Рік не береться —
    у FS це нижня межа, а не роки справи. Місце лишається так, як записане в
    каталозі: перекладати сотні сіл з латинки означало б вигадувати написання.
    """
    if not row:
        return ""
    kind = str(row.get("fs_record_type") or "").strip()
    place = _FS_REGION_TAIL.sub("", str(row.get("fs_place") or "").strip()).strip(" ,")
    if place.casefold() in ("podolia", ""):
        place = "Поділля" if str(row.get("fs_place") or "").strip() else ""
    kind_uk = FS_TYPES.get(kind, kind)
    if not (kind_uk or place):
        return ""
    body = " · ".join(x for x in (kind_uk, place) if x)
    return f"{body} (каталог FamilySearch)"


def passport_title(side: dict[str, Any], doc_type: str = "") -> str:
    """Назва з паспорта теки, коли іншої немає: вид запису й місце, як їх записав дослідник."""
    from nyshporka.archives import active

    try:
        labels = dict(active().record_type_labels)
    except Exception:
        labels = {}
    kind = labels.get(doc_type, "") if doc_type else ""
    place = str(side.get("place") or "").strip()
    if not place:
        return ""
    if not kind:
        # 🔴 Саме місце — не назва: картка «Подільська губ.» виглядає як назва,
        # а не каже, що це за справа (11.11.2026, п'ять справ ф.315).
        return ""
    if doc_type in ("birth", "marriage", "death"):
        kind = f"метрична книга ({kind})"
    return f"{kind[:1].upper()}{kind[1:]} · {place}"


#: Звідки назва, коли це не назва справи, а здогад пакувальника з каталогу
#: FamilySearch чи з паспорта (вид документа й місце).
ZAHLUSHKA_SRC = frozenset({"catalog", "pasport"})


def zahlushka(case: dict[str, Any], kartka: dict[str, Any] | None = None) -> str:
    """Чому назва картки — не назва справи; порожньо — назва справжня.

    Назва, задана людиною в картці (`share card --title`), — рішення, а не
    заглушка, навіть коли збіглась із текстом каталогу.
    """
    if (kartka or {}).get("title"):
        return ""
    nazva = str(case.get("title") or "").strip()
    if not nazva:
        return "назви немає: ні паспорт, ні опис архіву її не дали"
    if str(case.get("title_src") or "") in ZAHLUSHKA_SRC:
        return f"назву «{nazva}» складено з каталогу чи паспорта — це вид документа, а не назва справи"
    if _working(nazva):
        return f"«{nazva}» — заглушка каталогу чи робоча нотатка, а не назва справи"
    return ""


def zahlushka_spravy(key: str, shifra: str, library: str = "") -> str:
    """Те саме, що `zahlushka`, без збирання пакета — для переліку `suggest`.

    Назву рахує той самий ланцюг, що й пакування: картка → паспорт →
    реєстр опису → бібліотека; запасна назва з каталогу — заглушка.
    """
    from nyshporka.share import card as K

    try:
        kartka = K.get(key) if key else {}
    except Exception:
        kartka = {}
    if kartka.get("title"):
        return ""
    side: dict[str, Any] = {}
    try:
        from nyshporka.cases.register import read_sidecar
        from nyshporka.share import align

        home = align.case_home_for(key) if key else None
        side = read_sidecar(home) if home is not None else {}
    except Exception:
        side = {}
    row = registry_row(shifra) if shifra else None
    return zahlushka({"title": title(str(side.get("title") or ""), row, library)})


def zahlushka_vidmova(why: str) -> str:
    """Текст відмови пакування для назви-заглушки — однаковий для pack і suggest."""
    return (f"{why}. Генеалог, що кадрів не бачив, за такою карткою справи не "
            f"знайде. Назву з титулки чи першої сторінки: `nysh share card <справа> "
            f"--title \"…\"` (і --place «с. …, …ський пов.»). Віддати як є, з "
            f"заглушкою: --stub-title-ok \"чому\"")


def _surname(entry: str) -> str:
    """Прізвище з запису сховища: «Ковальський Іван (дяк, 40)» → «Ковальський».

    Записи зі знаком сумніву не беруться: картка показує встановлене, а не
    здогад, який дослідник сам позначив як непевний.
    """
    entry = entry.strip()
    if not entry or "?" in entry or "…" in entry:
        return ""
    m = _FIRST_WORD.match(entry)
    word = m.group(0).strip(".:-") if m else ""
    if len(word) < 3 or not word[0].isupper():
        return ""
    return word


def from_pagestore(shifra: str, frames_total: int = 0) -> dict[str, Any]:
    """Що вичитано оком: типи аркушів, прізвища, місця, роки — зі знаменником.

    🔴 Прізвища, місця й роки — лише з аркушів `status=full`. `partial`
    означає «дивились під іншим кутом», і перелік там неповний за
    визначенням; у картці він читався б як повний.
    """
    try:
        from nyshporka.pagestore import load_case, resolve_case

        cf = load_case(resolve_case(shifra))
    except Exception:
        return {}
    if cf is None or not cf.pages:
        return {}
    notes = list(cf.pages.values())
    full = [n for n in notes if n.status == "full"]
    surnames = list(dict.fromkeys(
        s for n in full for s in (_surname(x) for x in n.surnames) if s))
    places = list(dict.fromkeys(
        p.strip() for n in full for p in n.places if p.strip() and "?" not in p))
    years = sorted({y for n in full for y in n.years if _YEAR_MIN <= y <= _YEAR_MAX})
    out: dict[str, Any] = {
        "pages_noted": len(notes),
        "pages_full": len(full),
        "page_types": dict(Counter(str(n.page_type) for n in notes).most_common()),
    }
    if frames_total:
        out["frames_total"] = int(frames_total)
    if surnames:
        out["surnames"] = surnames[:MAX_SURNAMES]
    if places:
        out["places"] = places[:MAX_PLACES]
    if years:
        out["years"] = [years[0], years[-1]]
    return out


def build(shifra: str, *, row: dict[str, Any] | None, frames_total: int,
          geometry_pages: int, text_pages: int) -> dict[str, Any]:
    """Блок `case.details`. Порожні частини не пишуться.

    ⚠ Не `case.opys`: там уже лежить номер опису фонду.
    """
    out: dict[str, Any] = {}
    reg = from_registry(row)
    if reg:
        out["registry"] = reg
    pages = from_pagestore(shifra, frames_total)
    if pages:
        out["pagestore"] = pages
    if text_pages:
        out["geometry"] = {"pages": int(geometry_pages), "of": int(text_pages)}
    return out
