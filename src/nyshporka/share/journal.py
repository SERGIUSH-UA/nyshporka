"""📒 Журнал обміну: що звідки прийшло і що куди пішло.

🔴 Не в `data/derived`. Критерій там сформульовано в `search/trace.py`: у
похідне кладуть те, що відтворюється повторним запитом і саме собою нічого не
доводить. Журнал обміну — протилежне. Він єдине, що доводить ПОХОДЖЕННЯ чужого
факту, і повторити його нема з чого: пакет міг зникнути з тієї адреси, звідки
приїхав, наступного дня.

З тієї ж причини поруч лежить і сам прийнятий пакет (`data/share/inbox`). Факт,
узятий із чужого декоду й унесений у канон, мусить спиратись на постійний
доказ-файл — інакше цитата провисає, щойно почистять кеш. Три-чотири мегабайти
на справу проти шістнадцяти посилань, які так уже провисли одного разу, —
невигідний обмін.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

JOURNAL = "journal.jsonl"
INBOX = "inbox"
OUTBOX = "outbox"

PACKED = "pack"
IMPORTED = "import"
#: Пакет ліг у пул: номер внеску. Не в `EXCHANGE` — та сама справа вже стоїть
#: у журналі подією `pack`, і рахувати її двічі не можна.
PUBLISHED = "publish"
#: Геометрія, докладена до вже прийнятого тексту, — своя подія.
#:
#: 🔴 Не `import`. Геометрія доїжджає другим об'єктом до того самого прогону,
#: і записана тим самим словом вона рахувалася б другим прийомом: «справ
#: прийнято» росло б удвічі проти зробленого.
GEOMETRY = "geometry"
#: Прийняте знято (`share drop`): прогони прибрано, справа знову не прочитана.
#: Подія не стирає `import` (журнал лише дописується), а гасить його: прийом
#: старший за зняття тієї самої справи вже не рахується (відгук №41).
DROPPED = "drop"
#: Авторові справи поставлено залізне серце (`share thanks`). Не обмін — слід,
#: щоб удруге про подяку за ту саму справу не нагадувати.
THANKED = "thanks"

#: Події обміну, які взагалі показуються в журналі. Відмова «цю не віддам»
#: (`suggest.DECLINED`) сюди не входить: це не обмін, а рішення про нього.
EXCHANGE = (PACKED, IMPORTED, GEOMETRY)


def share_dir() -> Path:
    from nyshporka.core.workspace import workspace

    return workspace().share


def journal_path() -> Path:
    return share_dir() / JOURNAL


def inbox() -> Path:
    return share_dir() / INBOX


#: Мітка часу в журналах обміну: місцевий час зі зсувом.
STAMP = "%Y-%m-%dT%H:%M:%S%z"


def _now() -> str:
    return time.strftime(STAMP)


def record(event: str, **fields: Any) -> dict[str, Any]:
    """Дописати подію. Дозапис рядком, щоб дві сесії не перетирали одна одну.

    🔴 Під замком. На Windows дозапис — це «перейти в кінець» і «писати» двома
    кроками, і два процеси, що влучили між ними, пишуть в одне місце: рядок
    одного зникає. Пачка (`share push`) пакує кількома процесами одразу, а
    журнал — єдиний доказ походження, повторити його нема з чого.

    Файл замка — у `data/derived`, а не поруч із журналом: журнал у просторі
    буває під git, і замок висів би там вічним невідстеженим файлом.
    """
    from nyshporka.core.workspace import workspace
    from nyshporka.core.xrate import _locked

    row: dict[str, Any] = {"at": _now(), "event": event}
    row.update({k: v for k, v in fields.items() if v not in (None, "", [], {})})
    path = journal_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _locked(workspace().derived / "share" / "journal.lock", timeout=60.0), \
            path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


#: Розібраний журнал за шляхом: (mtime_ns, розмір, зсув кінця останнього
#: цілого рядка, байти перед цим зсувом, рядки за порядком файла). Журнал лише
#: дописується, тож при зростанні розбирається тільки хвіст. Без цього кожен
#: `read` розбирав увесь файл (13 МБ, 38 тис. рядків — 0,26 с), а
#: `share suggest` кликав його чотири рази за виклик.
_CACHE: dict[str, tuple[int, int, int, bytes, list[dict[str, Any]]]] = {}
_SIG = 64


def _parse(blob: bytes) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for line in blob.decode("utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def _rows(path: Path) -> list[dict[str, Any]]:
    """Усі події файла за порядком запису — з кешу, дочитуючи лише хвіст.

    Хвіст дочитується, лише якщо файл ВИРІС і байти перед старим зсувом ті
    самі: переписаний чи підмінений журнал (відновлення з копії, інша гілка
    git) розбирається наново цілком.
    """
    st = path.stat()
    key = str(path)
    hit = _CACHE.get(key)
    if hit is not None and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
        return hit[4]
    with path.open("rb") as fh:
        start, rows = 0, []
        if hit is not None and st.st_size > hit[1] and hit[2] >= len(hit[3]):
            fh.seek(hit[2] - len(hit[3]))
            if fh.read(len(hit[3])) == hit[3]:
                start, rows = hit[2], list(hit[4])   # дописано — лише хвіст
        fh.seek(start)
        blob = fh.read()
    # Недописаний останній рядок (запис іде просто зараз) лишається на потім:
    # зсув кешу — кінець останнього ЦІЛОГО рядка.
    cut = blob.rfind(b"\n") + 1
    rows += _parse(blob[:cut])
    if cut >= _SIG or hit is None or start == 0:
        sig = blob[max(0, cut - _SIG):cut]
    else:                                   # коротке дописане — добрати зі старого
        sig = (hit[3] + blob[:cut])[-_SIG:]
    _CACHE[key] = (st.st_mtime_ns, st.st_size, start + cut, sig, rows)
    return rows + _parse(blob[cut:]) if cut < len(blob) else rows


def read(event: str = "") -> list[dict[str, Any]]:
    """Події журналу, найновіші спершу. Побитий рядок пропускається мовчки.

    Рядки — копії: викликач може їх правити, не псуючи кешу (`_rows`).
    """
    path = journal_path()
    if not path.is_file():
        return []
    out = [dict(r) for r in _rows(path) if not event or r.get("event") == event]
    out.reverse()
    return out


def _drop_key(r: dict[str, Any]) -> str:
    return str(r.get("case_key") or r.get("shifra") or r.get("path") or "")


def live_imports() -> list[dict[str, Any]]:
    """Події `import`, яких не погасило пізніше зняття (`drop`) тієї самої справи.

    Найновіші спершу, як `read`. Зняття гасить лише СТАРШІ прийоми: справу,
    прийняту знову після зняття, видно знову.
    """
    return _live(read())


def _live(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """`rows` — найновіші спершу (як `read`). Порядок — за файлом, не за `at`:
    мітка часу до секунди, і прийом-зняття-прийом в одну секунду злипались."""
    live: dict[str, list[dict[str, Any]]] = {}
    for r in reversed(rows):                      # від найстаршої
        k = _drop_key(r)
        if r.get("event") == DROPPED:
            live.pop(k, None)
        elif r.get("event") == IMPORTED:
            live.setdefault(k, []).append(r)
    keep_ids = {id(r) for rs in live.values() for r in rs}
    return [r for r in rows if id(r) in keep_ids]


def keep(src: Path, name: str, sha256: str = "") -> Path:
    """Покласти прийнятий пакет у постійне сховище. Повертає шлях доказу.

    🔴 Доказ не перезаписується ІНШИМ пакетом. Два локальні файли з тим
    самим іменем (`d1/text.nyshtext`, `d2/text.nyshtext`) лягали в один
    `inbox/text.nyshtext`, і запис журналу про першу справу вказував на
    байти другої — sha256 не сходився, доказ ставав хибним. Тепер зайняте
    ім'я з іншим вмістом дістає хвіст із хеша.

    Копія — через `.part` і перейменування: обірване копіювання не лишає
    файлу, що виглядає доказом.
    """
    import shutil

    from nyshporka.share.bundle import sha256_of

    src = Path(src)
    digest = sha256 or sha256_of(src)
    dest = inbox() / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    if src.resolve() == dest.resolve():
        return dest
    if dest.is_file() and sha256_of(dest) != digest:
        stem = name[: -len(".nyshtext")] if name.endswith(".nyshtext") else name
        tail = name[len(stem):]
        dest = dest.with_name(f"{stem}-{digest[:12]}{tail}")
        if dest.is_file() and sha256_of(dest) == digest:
            return dest
    elif dest.is_file():
        return dest
    part = dest.with_name(dest.name + ".part")
    shutil.copy2(src, part)
    part.replace(dest)
    return dest


def stats() -> dict[str, Any]:
    """Скільки віддано й скільки прийнято — і від кого саме.

    🔴 Рахуються СПРАВИ, не події. Один пакет можна прийняти двічі (повторний
    імпорт після оновлення), і рахунок за подіями показував би вдвічі більше
    роботи, ніж її було.

    🔴 Кошик — ключ справи, а не шифра: шифра лишається такою, як її набрали
    («ДАХО 40-110-502a» і «…502а», «РГАДА» і «РДАДА»), а ключ ці написання
    вже зводить в одне (відгук №7 з порталу, 28.10.2026).
    """
    rows = read()
    live = {id(r) for r in _live(rows)}
    rows = [r for r in rows if r.get("event") != IMPORTED or id(r) in live]
    packed: dict[str, dict[str, Any]] = {}
    taken: dict[str, dict[str, Any]] = {}
    people: dict[str, int] = {}
    for r in rows:
        key = str(r.get("case_key") or r.get("shifra") or r.get("path") or "")
        if not key:
            continue
        # 🔴 Кошик обирається ЗА НАЗВОЮ події, а не «пакування чи все решта».
        # Доти будь-яка нова подія в журналі — відмова «цю не віддам»,
        # докладена геометрія — мовчки ставала прийнятою справою, і зведення
        # росло на роботу, якої не було.
        if r.get("event") == PACKED:
            bucket = packed
        elif r.get("event") == IMPORTED:
            bucket = taken
        else:
            continue
        # Найновіша подія по справі виграє: журнал читається новими вперед.
        bucket.setdefault(key, r)
        if r.get("event") == IMPORTED:
            who = str(r.get("publisher") or "").strip() or "без імені"
            if key not in taken or taken[key] is r:
                people[who] = people.get(who, 0) + 1
    def _sum(b: dict[str, dict[str, Any]], f: str) -> int:
        return sum(int(x.get(f) or 0) for x in b.values())
    return {
        "packed": {"cases": len(packed), "pages": _sum(packed, "pages"),
                   "bytes": _sum(packed, "bytes")},
        "imported": {"cases": len(taken), "pages": _sum(taken, "pages"),
                     "bytes": _sum(taken, "bytes")},
        "from": sorted(({"publisher": k, "cases": v} for k, v in people.items()),
                       key=lambda x: -int(x["cases"])),
        "events": len(rows),
        "journal": str(journal_path()),
    }
