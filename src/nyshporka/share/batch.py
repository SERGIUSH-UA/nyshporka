"""📦 Пачка справ у Супрягу: пакування й заливка кількох справ одночасно.

🔴 Не процес на справу. Сто справ, віддані циклом `nysh share pack` +
`nysh share publish`, платять за запуск інтерпретатора на кожен крок (на
Windows ~2,5 с), а самі справи йдуть строго одна за одною. Хоча пакування
впирається в диск і процесор, а заливка — в мережу й сервер, і одне на друге
не чекає. Замір 11.10.2026 (ф.224, 1 400 справ, дві такі петлі поруч): ~20 с
на справу в петлі, третина з них — запуски; ~6 справ за хвилину.

Тут кожен воркер — довгоживучий процес: пакет імпортується один раз, далі
справа за справою `share.pack` → `share.publish`. Це ті самі операції, що
кличе CLI, тож ворота, журнал і відповіді пулу ті самі, що й у ручній віддачі.

🔴 Процеси, а не потоки: пакування — це обхід тисяч файлів прогону й gzip
геометрії, і під одним GIL чотири потоки пакували б заледве швидше за один.

Модуль навмисно не імпортує доменного коду на рівні модуля: воркер мусить
узяти простір (`_init`) раніше, ніж щось візьме корінь.
"""
from __future__ import annotations

import contextlib
import io
import os
import sys
import time
from collections.abc import Callable
from concurrent.futures import BrokenExecutor, Executor, Future, as_completed
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from nyshporka.share.znimok import Novi, Znimok

#: Скільки справ іде одночасно, коли не сказано інакше.
JOBS = 4
#: Стеля паралелі пакування: кожен воркер — процес із довідниками в пам'яті, а
#: пакування — диск і процесор тієї самої машини.
MAX_JOBS = 8
#: Скільки справ одночасно ЗАЛИВАЄТЬСЯ, хоч би скільки пакувалось.
#:
#: 🔴 Пул тримає на людину не більше трьох незавершених заливань (від реєстрації
#: до перевірки) і четверту відбиває 429 «Завершіть попередні заливання» з
#: Retry-After 20 хв. Шість воркерів без цієї межі зупинили першу пачку на
#: тридцятій справі з тисячі (11.10.2026). Межа тут — та сама, що на сервері:
#: якщо слот займе ще хтось (черга, друга сесія), справа перечекає (`CHEKATY`).
PUBLISH_SLOTS = 3
#: Стеля слотів заливки, яку людина може попросити (`share push --slots`).
#: Пул дає більше трьох незавершених заливань лише адміну, довіреним і тим,
#: кому знято ліміт; іншим зайві слоти обернуться 429 і паузами.
MAX_SLOTS = 8
#: Паузи між спробами заливки після 429, секунди (~2,5 хв разом). Незавершене
#: заливання сусіда закінчується за секунди; якщо 429 тримається довше — це
#: справжня стеля (година, доба), і пачка зупиняється.
CHEKATY: tuple[float, ...] = (5, 10, 20, 30, 30, 30, 30)
#: Найкоротший `Retry-After`, який слот заливки перечікує сам, замість кроку
#: `CHEKATY`. Довше — рішення пачки (`viddaty_dochekuiuchys`), а не воркера.
CHEKATY_SAM = 60.0
#: Найдовше, скільки `share push --wait` чекає на стелю пулу за раз. Денна норма
#: ковзна, тож довше за добу (і запас на годинники) пул не просить.
CHEKATY_NAIDOVSHE = 26 * 3600.0
#: Як часто пачка, що спить на стелі пулу, нагадує про себе. Один рядок на дві
#: години сну не відрізнити від зависання (звіт користувача, 22.12.2026).
PULS_WAIT_S = 600.0

#: Скільки секунд воркер бере той самий обхід кореня прогонів, замість свіжого
#: на кожну справу (`htr_store.reuse_scan`): ~1 с на справу.
SCAN_REUSE_SEC = 30.0

#: Скільки разів пачка знімає простір: удруге — для справ, чиї прогони змінились
#: посеред неї (`znimok.Znimok.zastarilo`). Удруге застаріла — рядок із причиною:
#: справу міняють просто зараз, і ганятися за нею пачка не має.
ZAKHODIV = 2

#: Службове поле справи пачки: лише проба (`share push --dry-run`) — спакувати
#: без запису й без заливки, віддати картку. У `share.pack` їде як `dry_run`.
DRY = "_dry"
#: `outcome` справи, яку лише спробували спакувати.
PROBNO = "probno"
#: Попередження проби, з якими справжнє пакування відмовить (кадрів не названо тощо).
PACK_REFUSAL = "pack_refusal"

#: `refusal` рядка: справа позначена private, рішення автора не було. У
#: підсумку — `private_skipped`, а не `pack_failed`.
PRIVATE = "private"

#: На якому кроці зупинилась справа.
PACK = "pack"
PUBLISH = "publish"
WORKER = "worker"
#: Причина для справ, яких не довів до кінця зламаний пул процесів.
POOL_BROKEN_TEXT = ("пул процесів пачки зламався, поки ця справа ще чекала чи "
                    "йшла (найчастіше — брак пам'яті на іншій справі): її не "
                    "віддано, сама справа тут ні до чого — повторіть, уже віддане "
                    "пул упізнає; менше --jobs — менше пам'яті")

#: Що сталося з нотатником справи (`--notes`); решта значень — текст відмови.
NOTES_OK = "ok"
NOTES_NONE = "none"

Item = dict[str, Any]
Row = dict[str, Any]


def jobs_in_range(jobs: int) -> int:
    return max(1, min(MAX_JOBS, int(jobs or JOBS)))


def stderr(text: str) -> None:
    """Рядок ходу — у stderr: stdout у `--json` читає програма.

    🔴 У пайпі агента на Windows stderr буває cp1251/cp1252, а «✓» і «…» там
    немає: голий print валив би пачку на рядку про її хід.
    """
    enc = getattr(sys.stderr, "encoding", None) or "utf-8"
    sys.stderr.write(text.encode(enc, "replace").decode(enc) + "\n")
    sys.stderr.flush()


def _nezlamnyi(say: Callable[[str], None] | None) -> Callable[[str], None] | None:
    """Рядок ходу, який не може обірвати пачку (`upload._tykhyi`).

    🔴 Пачка на ніч друкує годинами, і читач її виводу встигає закритись: на Windows
    запис у такий пайп — `OSError [Errno 22]`, і рядок «сплю до 06:46» коштував би
    всіх справ, що лишились."""
    from nyshporka.share.upload import _tykhyi

    return None if say is None else _tykhyi(say)


#: Слоти заливки цього процесу (`PUBLISH_SLOTS`); `None` — справи йдуть по одній.
_SLOTY: Any = None
#: Знімок простору цього воркера (`share/znimok.py`); `None` — поза пачкою.
_ZNIMOK: Znimok | None = None
#: Прогони, що з'явились після знімка, — пам'ять цього процесу.
_NOVI: Novi | None = None


def _init(ws: Any, sloty: Any = None, zn: Znimok | None = None) -> None:
    """Воркер працює в тому самому просторі, що й той, хто покликав пачку.

    🔴 Простір передається явно, а не шукається драбиною заново: людина могла
    назвати його прапорцем `--workspace`, а прапорець живе лише в батьківському
    процесі. Без цього воркер пакував би справи з іншого простору.

    `sloty` — спільний на всі воркери семафор заливки: межу пулу тримають усі
    процеси разом, а не кожен свою. `zn` — знімок простору: які прогони в кожної
    справи пачки, щоб воркер не тримав переліку всіх прогонів.
    """
    global _SLOTY, _ZNIMOK
    from nyshporka import htr_store
    from nyshporka.core.tls import use_system_trust
    from nyshporka.core.workspace import use

    # Воркер `spawn` не проходить через `cli.main`, а заливає саме він.
    use_system_trust()
    use(ws)
    _SLOTY = sloty
    _ZNIMOK = zn
    # Воркер прогонів не пише, а справи пачки вирішено до її початку.
    htr_store.reuse_scan(SCAN_REUSE_SEC)


def slots_in_range(slots: int) -> int:
    return max(1, min(MAX_SLOTS, int(slots)))


def _protsesy(jobs: int, slots: int = PUBLISH_SLOTS, zn: Znimok | None = None) -> Executor:
    import multiprocessing as mp
    from concurrent.futures import ProcessPoolExecutor

    from nyshporka.core.workspace import workspace

    # `spawn` і на POSIX: `fork` процесу з живими потоками (httpx, логування)
    # успадковує їхні замки в довільному стані.
    ctx = mp.get_context("spawn")
    return ProcessPoolExecutor(max_workers=jobs, mp_context=ctx, initializer=_init,
                               initargs=(workspace(), ctx.BoundedSemaphore(slots), zn))


def _zniaty(items: list[Item], *, okremo: bool) -> tuple[Znimok | None, str]:
    """Знімок простору для справ пачки; `okremo` — окремим процесом.

    🔴 Окремим, бо перелік усіх прогонів — це гігабайт, який після знімка не
    потрібен: процес завершується й віддає пам'ять, а не тримає її всю пачку.

    Простір не читається (побиті прив'язки тощо) і з другої спроби — `None` і
    причина: справи підуть без знімка, і кожна назве ту саму ваду у своєму рядку.
    🔴 Причину показують одразу: без знімка кожен воркер читає весь простір сам,
    тобто бере гігабайт. Убитий процес — не вада простору, а брак пам'яті, і йде
    вгору (`BrokenExecutor`).
    """
    from nyshporka.share import znimok as Z

    spravy = [str(it.get("case") or "") for it in items]
    why = ""
    for _ in range(2):                  # файл міг саме переписувати сусідній процес
        try:
            if not okremo:
                return Z.zniaty(spravy), ""
            with _protsesy(1) as ex:
                return ex.submit(Z.zniaty, spravy).result(), ""
        except BrokenExecutor:
            raise
        except Exception as exc:
            why = f"{type(exc).__name__}: {exc}"
    return None, why


#: Службове поле справи пачки: причина заміни свого чинного внеску
#: (`share push --replace-own`). У `share.pack` не їде — лише в заливку.
REPLACE_WHY = "_replace_why"


def _zalyty(path: str, row: Row, private_ok: bool = False, replace_why: str = "") -> Any:
    """`share.publish` у слоті заливки; на 429 — пауза й ще раз (`CHEKATY`).

    🔴 Покроковий хід заливки («заливаю текст…», «етапи: …») тут глушиться:
    від кількох воркерів одразу це шість перемішаних рядків на справу. Живість
    пачки показує рядок на справу (`riadok`), етапи лишаються в `etapy`.
    """
    from nyshporka import ops as O

    for pauza in (*CHEKATY, None):
        with _SLOTY if _SLOTY is not None else contextlib.nullcontext(),                 contextlib.redirect_stderr(io.StringIO()):
            viddano = O.call("share.publish", {
                "path": path, "private_ok": private_ok,
                **({"replace_own": True, "why": replace_why} if replace_why else {})})
        if viddano.ok or not (viddano.data or {}).get("rate_limited") or pauza is None:
            return viddano
        # Повтор безпечний: пул упізнає той самий зміст і не заведе другий внесок.
        row["retries"] = int(row.get("retries") or 0) + 1
        # Пул сам сказав, коли звільниться слот, і це скоро — чекати саме стільки.
        prosyt = (viddano.data or {}).get("retry_after")
        if isinstance(prosyt, (int, float)) and prosyt <= CHEKATY_SAM:
            pauza = max(pauza, float(prosyt))
        time.sleep(pauza)
    return viddano


def _etap(etapy: Any, name: str) -> float | None:
    for row in etapy or []:
        if isinstance(row, dict) and row.get("etap") == name:
            return row.get("sec")
    return None


def _notatnyk(case: str, private_ok: bool = False) -> str:
    """`note.push` справи: `ok`, `none` (сховища сторінок немає) або текст відмови.

    🔴 Справа без сховища сторінок — не збій нотатника: віддавати нема чого, і
    в підсумку пачки вона не має стояти поруч зі справжніми відмовами.
    """
    from nyshporka import ops as O
    from nyshporka.pagestore import store

    try:
        if store.load_case(store.resolve_case(case)) is None:
            return NOTES_NONE
    except Exception:
        pass  # шифру розбере сама операція й назве причину
    env = O.call("note.push", {"case": case, "private_ok": private_ok})
    return NOTES_OK if env.ok else (env.error or "note.push відмовив")


def odna(item: Item, notes: bool = False, zn: Znimok | None = None) -> Row:
    """Одна справа: `share.pack` → `share.publish` (→ `note.push`). Не кидає.

    Відповідь — рядок звіту. 🔴 Справа, що не спакувалась чи не залилась, не
    зупиняє решти: людина попросила віддати пачку, а не першу-ліпшу. Зупиняє
    лише стеля пулу (429), що не минула за `CHEKATY`, і вирішує це той, хто
    роздає справи (`viddaty`).
    Відмова нотатника справу невіддану не робить: текст у пулі вже лежить.

    `zn` — знімок простору (`share/znimok.py`); воркер-процес має свій (`_init`).
    Прогони справи змінились після знімка — рядок із `zastarilo`, нічого не
    спаковано: що з цим робити, вирішує той, хто роздає справи.
    """
    global _NOVI
    from nyshporka import ops as O
    from nyshporka.share import znimok as Z
    from nyshporka.share.upload import OUTCOME_TEXT, VIDDANO, VZHE_Ye

    zn = zn if zn is not None else _ZNIMOK
    pochatok = time.monotonic()
    row: Row = {"case": str(item.get("case") or ""), "ok": False, "stage": PACK,
                "warnings": []}
    try:
        args = {k: v for k, v in item.items() if k not in (REPLACE_WHY, DRY)}
        if item.get(DRY):
            args["dry_run"] = True
        if zn is not None:
            if _NOVI is None:
                _NOVI = Z.Novi()
            why = zn.zastarilo(row["case"].strip(), _NOVI)
            if why:
                row.update(zastarilo=why, error=f"{why} посеред пачки — справу не "
                                                f"віддано, повторіть її окремо")
                return row
        with Z.za_znimkom(zn):
            spakovano = O.call("share.pack", args)
        row["warnings"] += [w.as_dict() for w in spakovano.warnings]
        if not spakovano.ok:
            row["error"] = spakovano.error
            if (spakovano.data or {}).get("refusal") == PRIVATE:
                # Не збій пакування, а рішення автора, якого немає (відгук 49).
                row["refusal"] = PRIVATE
            return row
        d = spakovano.data or {}
        if item.get(DRY):
            return _proba(row, d)
        row["shifra"] = str(((d.get("manifest") or {}).get("case") or {}).get("shifra") or "")
        # Справа сегментами (вирізки по селах, картотека) пакується в теку, і
        # `share.publish` віддає її цілою, сегмент за сегментом.
        row["path"] = str(d.get("path") or d.get("dir") or "")
        row["stage"] = PUBLISH
        # Рішення автора про приватну справу, дане на пакування, діє й на заливку.
        viddano = _zalyty(row["path"], row, bool(item.get("private_ok")),
                          str(item.get(REPLACE_WHY) or ""))
        row["warnings"] += [w.as_dict() for w in viddano.warnings]
        v = viddano.data or {}
        if not viddano.ok:
            row.update(error=viddano.error, status=v.get("status"), klas=v.get("klas"),
                       rate_limited=bool(v.get("rate_limited")))
            # `stage` лишається «publish»: на нього дивляться чужі сценарії. Котрий
            # саме крок заливки відмовив — окремим полем.
            row.update({k: v[k] for k in ("step", "norma") if v.get(k)})
            if v.get("retry_after") is not None:
                row["retry_after"] = v.get("retry_after")
                row["next_attempt_at"] = v.get("next_attempt_at")
            return row
        vyhid = str(v.get("outcome") or "")
        if vyhid == "segments":
            segs = [x for x in v.get("segments") or [] if isinstance(x, dict)]
            vyhody = {str(x.get("outcome") or "") for x in segs}
            # Справа віддана, коли кожен сегмент або ліг, або вже був у пулі.
            vyhid = (VZHE_Ye if segs and vyhody <= {VZHE_Ye} else
                     VIDDANO if segs and vyhody <= {VIDDANO, VZHE_Ye} else
                     next(iter(vyhody - {VIDDANO, VZHE_Ye}), ""))
            row["segments"] = len(segs)
        row.update(outcome=vyhid, contribution=v.get("contribution"),
                   geometry_attached=bool(v.get("geometry_attached")),
                   complete_sec=_etap(v.get("etapy"), "complete"))
        # 🔴 «Пул відповів» ≠ «справа в каталозі»: відхилений чи не прийнятий
        # дубль у каталозі не лежить, і рахувати його відданим не можна.
        row["ok"] = vyhid in (VIDDANO, VZHE_Ye)
        if not row["ok"]:
            row["error"] = OUTCOME_TEXT.get(vyhid, vyhid or "пул не назвав, що сталося")
        elif notes:
            row["notes"] = _notatnyk(row["case"], bool(item.get("private_ok")))
    except Exception as exc:  # одна справа не має валити воркер і решту пачки
        row["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        row["sec"] = round(time.monotonic() - pochatok, 1)
    return row


def kartka(d: dict[str, Any]) -> dict[str, Any]:
    """Картка справи з відповіді пробного `share.pack`: те, що людина звіряє до заливки."""
    m = d.get("manifest") or {}
    case = m.get("case") or {}
    decode = m.get("decode") or {}
    gates = d.get("gates") or {}
    years = case.get("years") or []
    tochky = ((d.get("karta") or {}).get("tochky") or [])
    return {
        "shifra": str(case.get("shifra") or ""),
        "title": str(case.get("title") or ""),
        "years": (f"{years[0]}–{years[-1]}" if years and years[0] != years[-1]
                  else str(years[0]) if years else ""),
        "frames": (m.get("frames") or {}).get("total"),
        "pages": decode.get("pages") or m.get("pages"),
        "partial": str(decode.get("partial") or (m.get("extra") or {}).get("partial") or ""),
        "runs": list(d.get("runs") or []),
        "skipped_runs": [str(x.get("run") if isinstance(x, dict) else x)
                         for x in d.get("skipped_runs") or []],
        "gates_passed": bool(gates.get("passed")),
        "refusals": list(gates.get("refusals") or []),
        "opys": [str(x.get("text") or "") for x in d.get("opys_check") or []
                 if isinstance(x, dict)],
        "selo": ", ".join(str(x.get("nazva") or "") for x in tochky if isinstance(x, dict)),
    }


def _proba(row: Row, d: dict[str, Any]) -> Row:
    """Проба: картка замість заливки. Справа «готова», коли ворота пускають і
    справжнє пакування не відмовить (`pack_refusal`)."""
    k = kartka(d)
    row.update(shifra=k["shifra"], kartka=k, outcome=PROBNO)
    vidmova = [w for w in row["warnings"]
               if isinstance(w, dict) and w.get("code") == PACK_REFUSAL]
    if not k["gates_passed"]:
        row["error"] = "ворота: " + "; ".join(str(x) for x in k["refusals"])[:300]
    elif vidmova:
        row["error"] = str(vidmova[0].get("text") or "пакування відмовить")
    else:
        row["ok"] = True
    return row


#: Що ще сталося на повторі того самого тексту — рядком пачки (відгук 67).
PRO_DUBL = {"card_applied": "картку оновлено",
            "card_proposed": "правка картки чекає модерації",
            "card_refused": "картку змінено не всю, причина у відповіді (--json)",
            "replace_skipped": "заміну не застосовано: текст той самий"}


def riadok(row: Row, n: int, total: int) -> str:
    """Рядок ходу пачки: людина бачить кожну справу, а не мовчання на годину."""
    from nyshporka.share.upload import VZHE_Ye

    name = row.get("shifra") or row.get("case") or "?"
    head = f"{n}/{total} {name}"
    if row.get("outcome") == PROBNO and row.get("ok"):
        k = row.get("kartka") or {}
        bits = [f"роки {k.get('years') or '—'}", f"кадри {k.get('frames') or '—'}",
                f"голосів {len(k.get('runs') or [])}"]
        if k.get("partial"):
            bits.append("неповна")
        if k.get("opys"):
            bits.append(f"підказок опису {len(k['opys'])}")
        return f"✓ {head} · пробно · {' · '.join(bits)} · {row.get('sec')} с"
    if row.get("ok"):
        if row.get("geometry_attached"):
            tail = f"дозалито геометрію до внеску {row.get('contribution')}"
        elif row.get("outcome") == VZHE_Ye:
            kody = {w.get("code") for w in row.get("warnings") or []}
            tail = "уже в Супрязі" + "".join(
                f", {slova}" for kod, slova in PRO_DUBL.items() if kod in kody)
        else:
            tail = f"внесок {row.get('contribution')}"
        # Час перевірки на сервері — видно посеред пачки, чи пул не захлинається.
        server = (f" (сервер {row['complete_sec']} с)"
                  if row.get("complete_sec") is not None else "")
        return f"✓ {head} · {tail} · {row.get('sec')} с{server}"
    first = str(row.get("error") or "").strip().splitlines()
    return f"✗ {head} · {de_vpalo(row)}: {(first[0] if first else '?')[:200]}"


def de_vpalo(row: Row) -> str:
    """«пакування», «заливка, реєстрація» — де саме зупинилась справа."""
    from nyshporka.share.upload import nazva_kroku

    stage = {PACK: "пакування", PUBLISH: "заливка"}.get(str(row.get("stage")), "воркер")
    return f"{stage}, {nazva_kroku(str(row['step']))}" if row.get("step") else stage


def norma_slovamy(norma: Any) -> str:
    """ « (1000 із 1000 справ за 24 год)» — яка саме стеля; без чисел — порожньо.

    🔴 Лише вичерпане: «0,1 із 20 ГБ» поруч із «1000 із 1000 справ» знову лишало б
    людину вгадувати, у що вона вперлась.
    """
    if not isinstance(norma, dict):
        return ""
    vycherpano = norma.get("exceeded") or []
    bits: list[str] = []
    n, mezha = norma.get("contributions"), norma.get("contributions_cap")
    if "contributions" in vycherpano and n is not None and mezha is not None:
        bits.append(f"{n} із {mezha} справ")
    n, mezha = norma.get("bytes"), norma.get("bytes_cap")
    if "bytes" in vycherpano and n is not None and mezha is not None:
        bits.append(f"{n / (1 << 30):.1f} із {mezha / (1 << 30):.1f} ГБ")
    return f" ({', '.join(bits)} за 24 год)" if bits else ""


def viddaty(items: list[Item], *, jobs: int = JOBS, notes: bool = False,
            say: Callable[[str], None] | None = None,
            pool: Callable[[int], Executor] | None = None,
            slots: int = PUBLISH_SLOTS) -> dict[str, Any]:
    """Віддати пачку справ, `jobs` одночасно, у пул — не більше `slots` разом.

    `pool(n)` — фабрика виконавця; типово процеси (`_protsesy`), тести дають
    потоки. Порядок відповіді — порядок `items`, а не закінчення.

    🔴 Стеля пулу (429), що не минула за `CHEKATY`, зупиняє всю пачку: решта
    справ однаково отримала б ту саму відмову, і кожна — ще й пакування, яке
    нікуди не поїде. Справи, які вже йдуть, доходять до кінця; ще не початі
    лишаються в `not_started`.

    Поступ — `core.progress.report` після кожної справи (у консолі це смуга
    «справа i з n»; поза роботою в черзі — нічого). Прохання спинитись
    (`progress.stopped`, кнопка «Зупинити» консолі) зупиняє пачку так само, як
    стеля пулу: розпочаті справи доходять до кінця, решта — у `not_started`,
    і відповідь каже `stopped`.

    Перелік прогонів простору читається один раз на пачку (`_zniaty`), а не в
    кожному воркері. Справа, чиї прогони тим часом змінились, іде другим
    заходом за свіжим знімком (`ZAKHODIV`).
    """
    from nyshporka.core import progress

    say = _nezlamnyi(say)
    jobs = jobs_in_range(jobs)
    slots = slots_in_range(slots)
    total = len(items)
    pochatok = time.monotonic()
    rows: list[Row | None] = [None] * total
    stop: Row | None = None
    spyneno = False
    gotovo = 0
    bez_znimka = ""

    def _pryiniaty(i: int, row: Row) -> None:
        nonlocal stop, gotovo, spyneno
        rows[i] = row
        gotovo += 1
        if say is not None:
            say(riadok(row, gotovo, total))
        progress.report(gotovo, total, str(row.get("case") or ""))
        if row.get("rate_limited") and stop is None:
            stop = row
        if progress.stopped():
            spyneno = True

    def _zlamano(i: int) -> Row:
        return {"case": str(items[i].get("case") or ""), "ok": False,
                "stage": WORKER, "warnings": [], "pool_broken": True,
                "error": POOL_BROKEN_TEXT}

    def _zakhid(cherha: list[int], ostannii: bool) -> list[int]:
        """Один захід пачки за одним знімком → справи, що застаріли посеред нього."""
        global _SLOTY
        nonlocal spyneno, bez_znimka
        zastarili: list[int] = []

        def _vziaty(i: int, row: Row) -> None:
            if row.get("zastarilo") and not ostannii:
                zastarili.append(i)
            else:
                _pryiniaty(i, row)

        po_odnii = jobs == 1 or total <= 1
        protsesamy = pool is None and not po_odnii
        if protsesamy and say is not None:
            say("перелік прогонів простору — один раз на пачку…")
        zn = None
        if total > 1:                   # одній справі знімок нічого не заощадить
            try:
                zn, why = _zniaty([items[i] for i in cherha], okremo=protsesamy)
            except BrokenExecutor:
                for i in cherha:
                    _pryiniaty(i, _zlamano(i))
                return []
            if why:
                bez_znimka = why
                if say is not None:
                    say(f"⚠ перелік прогонів не прочитано ({why}) — кожна справа читатиме "
                        f"його сама, це довше й потребує більше пам'яті")
        if po_odnii:
            for i in cherha:
                if stop is not None or spyneno or progress.stopped():
                    spyneno = spyneno or progress.stopped()
                    break
                _vziaty(i, odna(items[i], notes, zn))
            return zastarili
        if progress.stopped():
            spyneno = True
            return []
        skilky = min(jobs, len(cherha))
        if pool is None:
            ex = _protsesy(skilky, slots, zn)
        else:
            import threading

            # Потоки цього процесу ділять один семафор так само, як процеси — свій.
            _SLOTY = threading.BoundedSemaphore(slots)
            ex = pool(skilky)
        # Процес дістав знімок при старті (`_init`), потокам він іде з рук у руки.
        svii = zn if pool is not None else None
        futs: dict[Future[Row], int] = {}
        try:
            futs = {ex.submit(odna, items[i], notes, svii): i for i in cherha}
            for f in as_completed(futs):
                if f.cancelled():
                    continue
                i = futs[f]
                try:
                    row = f.result()
                except BrokenExecutor:
                    # 🔴 Пул зламано (найчастіше — брак пам'яті на ОДНІЙ справі), і
                    # цей виняток дістають усі незавершені справи разом, зокрема ті,
                    # що ще й не починались. Доти кожна писалась «не віддано» з
                    # причиною «BrokenProcessPool» — двісті «вад справ» там, де вада
                    # одна й не в них. Позначка `pool_broken` і текст кажуть правду:
                    # справа не віддана через пул, і її досить повторити.
                    row = _zlamano(i)
                except Exception as exc:  # воркер упав посеред справи
                    row = {"case": str(items[i].get("case") or ""), "ok": False,
                           "stage": WORKER, "warnings": [],
                           "error": f"{type(exc).__name__}: {exc}"}
                _vziaty(i, row)
                if stop is not None or spyneno:
                    for g in futs:
                        g.cancel()
        finally:
            ex.shutdown(wait=True, cancel_futures=True)
            if pool is not None:
                _SLOTY = None
        return zastarili

    cherha = list(range(total))
    for zakhid in range(1, ZAKHODIV + 1):
        if not cherha or stop is not None or spyneno:
            break
        cherha = _zakhid(cherha, ostannii=zakhid == ZAKHODIV)

    done = [r for r in rows if r is not None]
    not_started = [str(items[i].get("case") or "") for i, r in enumerate(rows) if r is None]
    sec = round(time.monotonic() - pochatok, 1)
    return {
        "rows": done,
        "total": total,
        "jobs": jobs,
        "summary": pidsumok(done),
        "failed": [r["case"] for r in done if not r.get("ok")],
        "not_started": not_started,
        "stopped": spyneno,
        "bez_znimka": bez_znimka,
        "rate_limited": ({k: stop.get(k)
                          for k in ("error", "retry_after", "next_attempt_at", "norma")}
                         if stop is not None else None),
        "sec": sec,
        "per_min": round(len(done) / sec * 60, 1) if sec > 0 else None,
        "complete_sec_median": _mediana([r.get("complete_sec") for r in done]),
    }


def lichylnyk(rows: list[Row], total: int) -> dict[str, int]:
    """Де пачка зараз: віддано, вже було в Супрязі, не віддано, лишилось — разом `total`.

    🔴 Справа, що вперлась у стелю, — це «лишилось», а не «не віддано»: після паузи
    вона піде знову, і рахувати її збоєм означало б лякати тим, чого не сталось.
    """
    already = pidsumok(rows)["vzhe_ye"]
    ok = sum(1 for r in rows if r.get("ok"))
    failed = sum(1 for r in rows if not r.get("ok") and not r.get("rate_limited"))
    return {"given": ok - already, "already": already, "failed": failed,
            "left": total - ok - failed, "total": total}


def _lichylnyk_slovamy(ch: dict[str, int]) -> str:
    bits = [f"віддано {ch['given']}"]
    if ch["already"]:
        bits.append(f"уже в Супрязі {ch['already']}")
    if ch["failed"]:
        bits.append(f"не віддано {ch['failed']}")
    return " · ".join([*bits, f"лишилось {ch['left']} із {ch['total']}"])


def _o_kotrii(epoch: float) -> str:
    """«06:46», а не сьогодні — «23.12 06:46»: на добовій нормі година без дати бреше."""
    t = time.localtime(epoch)
    return time.strftime("%H:%M" if t[:3] == time.localtime()[:3] else "%d.%m %H:%M", t)


def _spaty(sekund: float, nahadaty: Callable[[float], None],
           sleep: Callable[[float], None]) -> tuple[float, bool]:
    """Проспати `sekund` шматками по `PULS_WAIT_S` → (скільки спали, чи спинили).

    `nahadaty(лишилось)` — після кожного шматка, крім останнього. Лишок рахується
    арифметикою, а годинник лише вкорочує його: машина, що засинала разом із
    пачкою, інакше доспала б своє вже після того, як пул звільнився.
    """
    from nyshporka.core import progress

    kinets = time.time() + sekund
    lyshylos, spano = sekund, 0.0
    while lyshylos > 0:
        shmat = min(PULS_WAIT_S, lyshylos)
        sleep(shmat)
        spano += shmat
        lyshylos = min(lyshylos - shmat, kinets - time.time())
        if progress.stopped():
            return spano, True
        if lyshylos >= 60:
            nahadaty(lyshylos)
    return spano, False


def viddaty_dochekuiuchys(items: list[Item], *, jobs: int = JOBS, notes: bool = False,
                          say: Callable[[str], None] | None = None,
                          pool: Callable[[int], Executor] | None = None,
                          sleep: Callable[[float], None] | None = None,
                          slots: int = PUBLISH_SLOTS) -> dict[str, Any]:
    """`viddaty`, яка на стелі пулу (429) чекає, скільки просить пул, і йде далі.

    Для `share push --wait`: заливка сотень справ за ніч, коли нікому
    перезапускати пачку щоранку. Знову йдуть справа, що вперлась у стелю, і ще
    не початі; уже віддане не чіпається.

    🔴 Чекає лише на число пулу (`retry_after`). 429 без нього — відповідь
    старого сервера, і тут він зупиняє пачку так само, як `viddaty`: вгадувати
    паузу означало б або стукати марно, або простояти ніч.

    Поки спить — каже про себе: рядок із годиною пробудження й лічильником на
    початку, кожні `PULS_WAIT_S` і після пробудження. Те саме без рядків ходу
    (`--json`, відкинутий stderr) видно на диску: події `wait` і `resume` у файлі
    кроків (`share/kroky.py`).
    """
    from nyshporka.core import progress
    from nyshporka.share import kroky
    from nyshporka.share.journal import STAMP
    from nyshporka.sources.http import RETRY_AFTER_PAD_S

    def _kazhy(text: str) -> None:
        if say is not None:
            say(text)

    def _nahadaty(sekund: float) -> None:
        koly = _o_kotrii(time.time() + sekund)
        _kazhy(f"⏳ стеля пулу: сплю до {koly}, ще {sekund / 60:.0f} хв · "
               f"{_lichylnyk_slovamy(ch)}")
        progress.report(total - ch["left"], total, f"стеля пулу: сплю до {koly}")

    say = _nezlamnyi(say)
    total = len(items)
    pochatok = time.monotonic()
    got = viddaty(items, jobs=jobs, notes=notes, say=say, pool=pool, slots=slots)
    po_spravi: dict[str, Row] = {r["case"]: r for r in got["rows"]}
    chekano = 0.0
    bez_znimka = got["bez_znimka"]
    while True:
        if got.get("stopped"):
            break                       # людина спинила — не чекаємо стелі й не тягнемо далі
        stop = got.get("rate_limited") or {}
        prosyt = stop.get("retry_after")
        if not isinstance(prosyt, (int, float)) or prosyt > CHEKATY_NAIDOVSHE:
            break
        vpersheni = {r["case"] for r in got["rows"] if r.get("rate_limited")}
        znovu = set(got["not_started"]) | vpersheni
        cherha = [it for it in items if str(it.get("case") or "") in znovu]
        if not cherha:
            break
        pauza = float(prosyt) + RETRY_AFTER_PAD_S
        prokynus = time.time() + pauza
        ch = lichylnyk(list(po_spravi.values()), total)
        chomu = kroky.tekst(str(stop.get("error") or "")) + norma_slovamy(stop.get("norma"))
        _kazhy(f"⏸ {chomu}")
        _kazhy(f"⏸ чекаю до {_o_kotrii(prokynus)} ({pauza / 60:.0f} хв) · "
               f"{_lichylnyk_slovamy(ch)}")
        progress.report(total - ch["left"], total,
                        f"стеля пулу: сплю до {_o_kotrii(prokynus)}")
        kroky.record(kroky.WAIT, until=time.strftime(STAMP, time.localtime(prokynus)),
                     sec=round(pauza), error=chomu, pid=os.getpid(), **ch)
        spano, spyneno = _spaty(pauza, _nahadaty, sleep or time.sleep)
        chekano += spano
        if spyneno:
            # Спинили посеред сну: решта так і лишилась не початою.
            got = {**got, "stopped": True}
            break
        _kazhy(f"▶ продовжую · {_lichylnyk_slovamy(ch)}")
        kroky.record(kroky.RESUME, pid=os.getpid(), **ch)
        got = viddaty(cherha, jobs=jobs, notes=notes, say=say, pool=pool, slots=slots)
        po_spravi.update({r["case"]: r for r in got["rows"]})
        bez_znimka = got["bez_znimka"] or bez_znimka

    rows = [po_spravi[c] for c in (str(it.get("case") or "") for it in items) if c in po_spravi]
    sec = round(time.monotonic() - pochatok, 1)
    pratsiuvalo = sec - chekano
    return {
        **got,
        "bez_znimka": bez_znimka,
        "rows": rows,
        "total": len(items),
        "summary": pidsumok(rows),
        "failed": [r["case"] for r in rows if not r.get("ok")],
        "sec": sec,
        "waited_sec": round(chekano, 1),
        "per_min": round(len(rows) / pratsiuvalo * 60, 1) if pratsiuvalo > 0 else None,
        "complete_sec_median": _mediana([r.get("complete_sec") for r in rows]),
    }


def pidsumok(rows: list[Row]) -> dict[str, int]:
    """Скільки чого сталося — у словах пулу, а не «успіх/невдача»."""
    from nyshporka.share.upload import VIDDANO, VZHE_Ye

    ok = [r for r in rows if r.get("ok")]
    return {
        "viddano": sum(1 for r in ok if r.get("outcome") == VIDDANO),
        "probno": sum(1 for r in ok if r.get("outcome") == PROBNO),
        "geometry_attached": sum(1 for r in ok if r.get("geometry_attached")),
        "vzhe_ye": sum(1 for r in ok if r.get("outcome") == VZHE_Ye
                       and not r.get("geometry_attached")),
        "pack_failed": sum(1 for r in rows if not r.get("ok") and r.get("stage") == PACK
                           and r.get("refusal") != PRIVATE),
        "private_skipped": sum(1 for r in rows if r.get("refusal") == PRIVATE),
        "publish_failed": sum(1 for r in rows if not r.get("ok") and r.get("stage") == PUBLISH),
        "worker_failed": sum(1 for r in rows if r.get("stage") == WORKER),
        "pool_broken": sum(1 for r in rows if r.get("pool_broken")),
        "publish_retries": sum(int(r.get("retries") or 0) for r in rows),
        "notes_sent": sum(1 for r in rows if r.get("notes") == NOTES_OK),
        "notes_failed": sum(1 for r in rows
                            if r.get("notes") not in (None, NOTES_OK, NOTES_NONE)),
    }


def _mediana(values: list[Any]) -> float | None:
    xs = sorted(float(v) for v in values if isinstance(v, (int, float)))
    if not xs:
        return None
    mid = len(xs) // 2
    return round(xs[mid] if len(xs) % 2 else (xs[mid - 1] + xs[mid]) / 2, 2)
