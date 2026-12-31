"""🏷 Картка справи для пулу: назва, роки, місця, жанр і де кадри — задані людиною чи агентом.

`scans` — хто тримає кадри, з яких читано (приватна колекція, сайт
дослідника). Текст у пулі без цього поля не каже, куди йти по зображення,
коли зйомки немає ні в FamilySearch, ні в Commons.

Картку в пулі пакувальник складає сам — з паспорта теки, реєстру опису й
бібліотеки (`share/opys.py`). Цього не завжди досить: паспорт тримає робочу
назву, реєстр — OCR опису, а безіменна справа не має назви зовсім. Тоді її
пише той, хто заливає, — прапорцями `nysh share pack --title …` або наперед
командою `nysh share card <справа> --title …`.

🔴 Задане ЗАПАМ'ЯТОВУЄТЬСЯ, а не діє на одне пакування. Справу пакують
знову й знову — автовіддача після прогону, `suggest --all`, перепакування
після дочитування новою моделлю, — і назва, виправлена руками один раз,
інакше мовчки поверталась би до робочої нотатки паспорта при кожному
наступному пакуванні.

🔴 Лежить у `data/share/cards.json`, поруч із журналом обміну, а не в
паспорті теки. Паспорт — робочий файл дослідження, і писати в нього з
пакувальника означало б змішати опис для чужих з нотатками для себе. А в
`derived` картці не місце: вона нічим не відтворюється.

Ключ — ключ справи на ЦІЙ машині. Картка описує, що людина хоче показати
про свою справу, і за межі машини вона їде лише всередині маніфесту.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from nyshporka.catalog.schema import KLIUCH_MISTSIA

CARDS_NAME = "cards.json"

#: Поля картки, які можна задати. `frames` — знаменник у `frames.total`,
#: `frames_unknown` — чому його немає (`extra.frames_unknown`), `scans` — хто
#: тримає кадри цієї зйомки (першим у `links`, з `role: scans`); решта лягає в
#: `case` маніфесту.
FIELDS = ("title", "years", "places", "doc_type", "frames", "frames_unknown", "scans",
          "selo", "konfesiia")

#: Конфесія книги — коди каталогу Супряги (`app/konfesiia.KODY` порталу, рішення
#: дослідника 05.11.2026); у маніфест іде як `case.denomination`. Каталог рахує її
#: сам — з назви, опису справи й фонду, — а автор каже, коли знає певніше.
#: `tsyvilna` — цивільні акти (РАЦС, примарії), а не церковні книги.
KONFESII: dict[str, str] = {
    "pravoslavna": "православна", "staroobriadnytska": "старообрядницька",
    "hreko_katolytska": "греко-католицька", "rymo_katolytska": "римо-католицька",
    "virmenska": "вірменська", "liuteranska": "лютеранська",
    "reformatska": "реформатська", "menonitska": "менонітська",
    "yudeiska": "юдейська", "karaimska": "караїмська",
    "musulmanska": "мусульманська", "tsyvilna": "цивільні акти",
}
#: Автор каже «невідомо»: каталог тоді не вгадує й лишає поле порожнім.
NEVIDOMO = "-"

#: Позначка посилання «де кадри» серед `links` маніфесту — за нею пул показує
#: його окремо від реєстрових «справа є ще там».
SCANS_ROLE = "scans"

#: Стеля пояснення, чому число кадрів невідоме: речення, а не історія справи.
MAX_WHY = 200

#: Стеля знаменника. Звичайна справа — кілька тисяч кадрів, але картотеки
#: бувають на сотні тисяч (картки військовополонених — 272 288 кадрів, їдуть
#: сегментами, `share/segment.py`). Мільйон — уже помилка набору, а не справа.
MAX_FRAMES = 1_000_000

#: Стеля довжини назви: картка — не місце для абзацу.
MAX_TITLE = 300
#: Стеля переліку місць. Збірна книга несе десятки сіл (22.11.2026 — 27 в одній),
#: а зведена справа повіту — до ~150. Сервер Супряги бере 200 з 30.11.2026
#: (`models.MAX_MISTS` порталу); клієнт до 0.53.4 тримав 40 і відмовляв агентам.
MAX_PLACES = 200
MAX_PLACE = 120

_YEARS = re.compile(r"^\s*(\d{3,4})\s*(?:[-–—.]+\s*(\d{3,4}))?\s*$")


class CardError(ValueError):
    """Поле картки не прийнято — з названою причиною."""


def cards_path() -> Path:
    from nyshporka.share import journal

    return journal.share_dir() / CARDS_NAME


def _load_all() -> dict[str, dict[str, Any]]:
    from nyshporka.utils.atomic import CorruptFileError, read_json

    try:
        raw = read_json(cards_path(), default={})
    except CorruptFileError:
        return {}
    if not isinstance(raw, dict):
        return {}
    return {str(k): v for k, v in raw.items() if isinstance(v, dict)}


#: memo для читання: (штамп файла карток, усі картки). Пише лише `_load_all`.
_READ: tuple[tuple[Any, ...], dict[str, dict[str, Any]]] | None = None


def _read_all() -> dict[str, dict[str, Any]]:
    """Картки лише на читання; перечитуються, коли змінився файл.

    🔴 `get` кличуть на кожну справу переліку «Віддати», і файл карток
    розбирався 250 разів за прохід (22.10.2026). Запис іде через `_load_all`,
    тож спільний словник тут ніхто не змінює.
    """
    global _READ
    path = cards_path()
    try:
        st = path.stat()
        stamp: tuple[Any, ...] = (str(path), st.st_mtime_ns, st.st_size)
    except OSError:
        stamp = (str(path), -1, -1)
    if _READ is not None and _READ[0] == stamp:
        return _READ[1]
    got = _load_all()
    _READ = (stamp, got)
    return got


def get(case_key: str) -> dict[str, Any]:
    """Картка справи — або порожньо, якщо її не задавали."""
    if not case_key:
        return {}
    import copy

    from nyshporka.core import legacy_key

    return copy.deepcopy(dict(legacy_key.get(_read_all(), case_key) or {}))


def genres() -> dict[str, str]:
    """Коди жанрів картки з довідника архівів: `birth` → «народження»."""
    try:
        from nyshporka.archives import active

        return dict(active().record_type_labels or {})
    except Exception:
        return {}


def parse_years(raw: str) -> list[int]:
    """«1795-1797», «1795», «1795–1797» → `[1795, 1797]`."""
    m = _YEARS.match(str(raw or ""))
    if not m:
        raise CardError(f"роки «{raw}» не розібрано — пишіть «1795» або «1795-1797»")
    a = int(m.group(1))
    b = int(m.group(2) or a)
    lo, hi = min(a, b), max(a, b)
    if lo < 1300 or hi > 2100:
        raise CardError(f"роки «{raw}» поза межами 1300–2100")
    return [lo, hi]


def parse_scans(raw: str) -> dict[str, str]:
    """«Зйомка М. Коваля=https://…» → `{"label", "url"}`; голе посилання — без підпису.

    Підпис відділяється лише тоді, коли праворуч від першого `=` стоїть
    адреса: інакше запит у самій адресі (`?groupId=…`) різав би її навпіл.
    """
    text = " ".join(str(raw or "").split())
    if text.lower().startswith(("http://", "https://")):
        return {"label": "", "url": text}
    label, sep, url = text.partition("=")
    label, url = label.strip(), url.strip()
    if not sep or not url.lower().startswith(("http://", "https://")):
        raise CardError(f"кадри «{raw}»: потрібно «підпис=https://…» або саме посилання")
    if len(label) > MAX_PLACE:
        raise CardError(f"підпис до кадрів довший за {MAX_PLACE} символів")
    return {"label": label, "url": url}


def scans_link(card: dict[str, Any]) -> list[dict[str, str]]:
    """Посилання «де кадри» з картки — для `links` маніфесту, або порожньо."""
    s = card.get("scans")
    if not isinstance(s, dict) or not s.get("url"):
        return []
    return [{"label": str(s.get("label") or ""), "url": str(s["url"]), "role": SCANS_ROLE}]


def normalize(*, title: str | None = None, years: str | None = None,
              places: list[str] | None = None,
              doc_type: str | None = None,
              frames: int | None = None,
              frames_unknown: str | None = None,
              scans: str | None = None,
              selo: dict[str, Any] | list[dict[str, Any]] | str | None = None,
              konfesiia: str | None = None) -> dict[str, Any]:
    """Перевірити поля картки. `None` — поле не задавали; `""`/`[]` — стерти.

    `selo` — уже знайдене поселення (`karta.znaity_selo`): `{"qid", "nazva"}`.
    `konfesiia` — код із `KONFESII` або його підпис («римо-католицька»); `-` — невідомо.
    """
    out: dict[str, Any] = {}
    if title is not None:
        t = " ".join(str(title).split())
        if len(t) > MAX_TITLE:
            raise CardError(f"назва довша за {MAX_TITLE} символів")
        if "[[" in t:
            raise CardError("у назві посилання на особу дерева (`[[…]]`) — "
                            "це нотатка дослідження, а не назва справи")
        out["title"] = t
    if years is not None:
        out["years"] = parse_years(years) if str(years).strip() else []
    if places is not None:
        # Перелік одним рядком («Березне; Казимирка; …») ділиться тим самим
        # правилом, що й на сервері (`karta._perelik_mists`, `books.mistsia_manifestu`
        # порталу): інакше 150 сіл одним `--place` давали «назва місця довша за
        # 120 символів», і агент казав людині, що картка «не вміщає».
        from nyshporka.karta import _perelik_mists

        clean: list[str] = []
        for p in places:
            for m in _perelik_mists(" ".join(str(p).split())):
                if m and m not in clean:
                    clean.append(m)
        if len(clean) > MAX_PLACES:
            raise CardError(f"місць більше за {MAX_PLACES}")
        if any(len(p) > MAX_PLACE for p in clean):
            raise CardError(f"назва місця довша за {MAX_PLACE} символів")
        out["places"] = clean
    if doc_type is not None:
        code = str(doc_type).strip()
        known = genres()
        if code and known and code not in known:
            # Людина могла написати підпис замість коду: «сповідні».
            by_label = {v: k for k, v in known.items()}
            code = by_label.get(code, code)
            if code not in known:
                raise CardError(f"жанр «{doc_type}» невідомий; є: "
                                + ", ".join(f"{k} ({v})" for k, v in known.items()))
        out["doc_type"] = code
    if frames is not None:
        n = int(frames)
        if n < 0 or n > MAX_FRAMES:
            raise CardError(f"кадрів {n} — поза межами 0–{MAX_FRAMES}; 0 стирає поле")
        out["frames"] = n or ""
    if frames_unknown is not None:
        why = " ".join(str(frames_unknown).split())
        if len(why) > MAX_WHY:
            raise CardError(f"пояснення довше за {MAX_WHY} символів")
        out["frames_unknown"] = why
    if scans is not None:
        out["scans"] = parse_scans(scans) if str(scans).strip() else ""
    if selo is not None:
        selected: dict[str, dict[str, str]] = {}
        items = selo if isinstance(selo, list) else [selo] if selo else []
        if len(items) > 200:
            raise CardError("Картка підтримує до 200 підтверджених місць")
        for item in items:
            if not isinstance(item, dict) or not KLIUCH_MISTSIA.fullmatch(str(item.get("qid"))):
                raise CardError("село картки — поселення довідника з qid (`--selo «Назва, район»`)")
            key = str(item["qid"])
            selected[key] = {"qid": key, "nazva": str(item.get("nazva") or "")[:MAX_PLACE],
                             "oblast": str(item.get("oblast") or "")[:MAX_PLACE]}
        values = list(selected.values())
        out["selo"] = values if len(values) > 1 else values[0] if values else ""
    if konfesiia is not None:
        kod = " ".join(str(konfesiia).split()).lower()
        kod = {v: k for k, v in KONFESII.items()}.get(kod, kod)
        if kod and kod != NEVIDOMO and kod not in KONFESII:
            raise CardError(f"конфесія «{konfesiia}» невідома; є: "
                            + ", ".join(f"{k} ({v})" for k, v in KONFESII.items())
                            + f"; «{NEVIDOMO}» — невідомо")
        out["konfesiia"] = kod
    return out


def set_fields(case_key: str, fields: dict[str, Any]) -> dict[str, Any]:
    """Дописати поля в картку справи. Порожнє значення стирає поле."""
    from nyshporka.utils.atomic import write_json

    if not case_key:
        raise CardError("не названо справу")
    from nyshporka.core.casekey import require_current

    require_current("картка справи Супряги")
    allc = _load_all()
    card = dict(allc.get(case_key) or {})
    for k, v in fields.items():
        if k not in FIELDS:
            continue
        if v in ("", [], None):
            card.pop(k, None)
        else:
            card[k] = v
    if fields.get("frames") and "frames_unknown" not in fields:
        # Число названо — «кадрів не знаємо, бо…» більше не правда (відгук 67 порталу).
        card.pop("frames_unknown", None)
    if card:
        allc[case_key] = card
    else:
        allc.pop(case_key, None)
    path = cards_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, allc)
    return card


def clear(case_key: str) -> bool:
    """Прибрати картку справи цілком. Повертає, чи вона була."""
    from nyshporka.core.casekey import require_current
    from nyshporka.utils.atomic import write_json

    require_current("картка справи Супряги")
    allc = _load_all()
    if case_key not in allc:
        return False
    allc.pop(case_key)
    write_json(cards_path(), allc)
    return True


def apply(case: dict[str, Any], card: dict[str, Any]) -> dict[str, Any]:
    """Покласти картку поверх зібраного опису справи.

    Жанр, заданий людиною, витісняє здогад за назвою разом із переліком
    типів записів: інакше картка несла б код одного жанру й перелік іншого.
    """
    out = dict(case)
    if card.get("title"):
        out["title"] = card["title"]
    if card.get("years"):
        # Рядок із картки на диску: `list("1829")` розсипав би його на цифри (0.38.6).
        roky = card["years"]
        out["years"] = parse_years(roky) if isinstance(roky, str) else list(roky)
    if card.get("places"):
        out["places"] = list(card["places"])
    if card.get("doc_type"):
        out["doc_type"] = card["doc_type"]
        out["record_types"] = [card["doc_type"]]
    # Село, назване людиною, — покриття справи на карті Супряги (`case.karta`):
    # сильніше за будь-який розбір назви, бо розбирає його не машина.
    selo = card.get("selo")
    selected = selo if isinstance(selo, list) else [selo] if selo else []
    if selected:
        first = selected[0]
        out["karta"] = {"qid": str(first["qid"]), "nazva": str(first.get("nazva") or ""),
                        "dzherelo": "людина"}
        if len(selected) > 1:
            out["karta"]["dodatkovi"] = [str(item["qid"]) for item in selected[1:]]
    # Конфесія, названа автором, сильніша за висновок каталогу (`-` — «невідомо»).
    if card.get("konfesiia"):
        out["denomination"] = str(card["konfesiia"])
    return out
