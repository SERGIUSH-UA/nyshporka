"""📋 Що прочитано, але ще не віддано.

У режимі `pytaty` після прогону не питається НІЧОГО. Замість цього клієнт
веде список і раз на тиждень друкує один рядок: «7 прочитаних справ ще не в
Супрязі — `nysh share suggest`». Команда показує перелік і віддає все одним
підтвердженням.

Чому дайджест, а не питання після кожного прогону: питання дратує на третій
раз, а на п'ятий його клацають не читаючи. Дайджест іще й ефективніший —
людина віддає пачкою, коли сама до цього готова.

🔴 Відмова запам'ятовується ПОШТУЧНО. Сказав «цю не віддам» — більше про неї
не питають ніколи. Без цього список щотижня показував би те саме, і людина
перестала б його читати — тобто механізм зламався б тихо, лишаючись
формально справним.

🔴 Рахунок суто локальний. `PRIVACY.md` обіцяє, що фонової активності в
мережі немає, і ця обіцянка дорожча за зручність: у пул `suggest` іде лише
на явну дію людини.
"""
from __future__ import annotations

import threading
import time
from typing import Any

from nyshporka.share import journal

#: Подія журналу: «цю справу віддавати не буду».
DECLINED = "decline"

#: Ключ у стані користувача: коли востаннє показували рядок-нагадування.
#: 🔴 У стані, а не в просторі: «коли я бачив підказку» — факт про цю
#: машину, а простір їздить між машинами.
STATE_NUDGED = "share_nudged"

#: Як часто нагадувати. Тиждень — не менше: рядок, який зʼявляється щодня,
#: перестають читати, і тоді він не працює й тоді, коли справді потрібен.
NUDGE_DAYS = 7

#: Скільки неподіленого треба, щоб нагадати раніше строку.
NUDGE_THRESHOLD = 10


def _kliuch(row: dict[str, Any]) -> str:
    """Чим ототожнюємо справу в журналі.

    Той самий порядок, що в `journal.stats`: шифра, потім локальний ключ.
    Розійтись вони не можуть, бо обидва беруться з одного маніфесту.
    """
    return str(row.get("shifra") or row.get("case_key") or "")


def vidmovleni() -> set[str]:
    """Справи, про які більше не питають."""
    return {_kliuch(e) for e in journal.read(DECLINED) if _kliuch(e)}


def viddani() -> set[str]:
    """Справи, які вже пакували."""
    return {_kliuch(e) for e in journal.read(journal.PACKED) if _kliuch(e)}


def vidmovyty(case_key: str, shifra: str = "", why: str = "") -> dict[str, Any]:
    """Запамʼятати відмову.

    🔴 `why` не косметика: рішення людини сильніше за будь-який автомат, і
    через півроку має бути видно, на чому воно стояло. Те саме правило, що
    в `cases.resolve.bind_run` — прив'язка без підстави є вигадкою.
    """
    return journal.record(DECLINED, case_key=case_key, shifra=shifra,
                          why=why or "без пояснення")


#: Частка прочитаних сторінок від кадрів, з якої справа «готова» до
#: віддачі без `--partial` — той самий поріг, що у воротах знаменника
#: здебільшого перевищують із запасом.
GOTOVA_CHASTKA = 0.8

#: Статуси рядка переліку — у порядку, в якому їх варто віддавати.
GOTOVA = "готова"
BEZ_RAMOK = "у пулі без рамок"
NEPOVNA = "неповна"
BEZ_KADRIV = "без кадрів"
#: Тека кількох справ під ключем першої: віддавати її однією справою не можна.
ZBIRNA = "збірна"
#: Прочитана, але назва картки — заглушка: пакування відмовить без назви з
#: титулки (`share card --title`) чи рішення автора (`--stub-title-ok`).
BEZ_NAZVY = "без назви"
#: Паспорт позначає справу `private`: з машини вона йде лише рішенням автора
#: (`--private-ok` на названу справу), тож готовою її не рахує жоден перелік
#: (відгук 49, 16.12.2026: `suggest --ready` подавав приватні готовими, а проба
#: `push --ready` мішала їх зі справжніми збоями пакування).
PRYVATNA = "приватна"
STATUSY = (GOTOVA, BEZ_RAMOK, BEZ_NAZVY, NEPOVNA, BEZ_KADRIV, ZBIRNA, PRYVATNA)
#: Що можна віддати без `--partial` і без ручної роботи.
READY_STATUSES = (GOTOVA, BEZ_RAMOK)


def _u_puli(case_key: str) -> str | None:
    """Стан справи в зрізі пулу: `none | text | text+geom`; `None` — зрізу немає.

    🔴 Зріз — єдина правда про «опубліковано». Журнал знає лише «пакували»,
    а спакований пакет міг і не доїхати: так 22.09 десять справ стояли
    «відданими», хоч геометрія їхня в пул не пішла.
    """
    from nyshporka.share import pool

    if pool.meta() is None:
        return None
    key = _pool_key(case_key)
    # 🔴 «Не розібрали шифру» — це «не знаємо», а не «у пулі немає»:
    # друге рахувало б справу готовою до віддачі наосліп.
    return None if key is None else pool.known(key)


def _pool_key(case_key: str) -> str | None:
    """Ключ пулу справи; `None` — шифра не розібралась."""
    from nyshporka.share import pool

    try:
        from nyshporka.pagestore import resolve_case

        ref = resolve_case(case_key)
    except Exception:
        return None
    return pool.quad_key(ref.repo, ref.fond, ref.opys or "", ref.spr)


def _komirka(case_key: str, pool_key: str | None = None) -> Any:
    """Що пул знає про книгу незалежно від того, чия вона (`PoolCell | None`)."""
    from nyshporka.share import pool

    key = pool_key or _pool_key(case_key)
    return None if key is None else pool.by_key(key)


def _shifry_zhurnalu() -> dict[str, set[str]]:
    """Ключ справи → шифри, під якими її пакували й віддавали (журнал обміну).

    🔴 Пакет іде в пул під шифрою маніфесту, а не під локальним ключем: справа
    простору `KOSTEL/685/855` лежить у пулі як `DAHMO/685/2/855`, `DAVO/172/4/112`
    — як `DAVIO/Д-172/4/112`, `ANRM/208/938` (опису в ключі немає) — як
    `ANRM/208/6/938`. Пошук лише за ключем показував 80 своїх внесків
    «невіддані» (замір 24.11.2026), і перелік брехав людині, що все віддає.
    """
    out: dict[str, set[str]] = {}
    for event in (journal.PACKED, journal.PUBLISHED):
        for e in journal.read(event):
            k, s = str(e.get("case_key") or ""), str(e.get("shifra") or "")
            if k and s:
                out.setdefault(k, set()).add(s)
    return out


def _kliuchi_shifry(shifra: str) -> list[str]:
    """Ключі пулу, під якими могла лягти справа з цією шифрою.

    Два розбори, бо вони розходяться саме там, де ламалось: `resolve_case`
    зводить фонд до написання бібліотеки (`Д-172` → `172`), а пул тримає
    фонд так, як його назвала шифра пакета.
    """
    from nyshporka.share import pool

    out: list[str] = []
    k = _pool_key(shifra)
    if k:
        out.append(k)
    try:
        from nyshporka.library import parse_address

        a = parse_address(shifra)
    except Exception:
        a = None
    if a:
        q = pool.quad_key(a.repo, a.fond, "" if a.opys == "_" else (a.opys or ""), a.spr)
        if q:
            out.append(q)
    return list(dict.fromkeys(out))


def _u_puli_za_zhurnalom(shifry: set[str]) -> tuple[str, str] | None:
    """Свій внесок у пулі під однією з шифр журналу: `(стан, ключ пулу)`.

    Лише `text`/`text+geom`: «немає» за іншою шифрою нічого не каже, а
    `pool.known` чужий внесок і так рахує «немає» — тож тут лише своє.
    """
    from nyshporka.share import pool

    for shifra in sorted(shifry):
        for q in _kliuchi_shifry(shifra):
            try:
                stan = pool.known(q)
            except Exception:
                continue
            if stan in ("text", "text+geom"):
                return stan, q
    return None


def _u_puli_poruch(case_key: str, stan: str | None,
                   pool_key: str | None = None) -> dict[str, Any]:
    """Присутність книги в пулі — поруч зі `pool`, а не замість нього.

    🔴 `pool` відповідає на «чи віддавати своє», і чужий внесок там — `none`.
    Для «чи читати взагалі» цього мало: чужа книга в пулі виглядала б
    відсутньою. Тому окремо: скільки внесків і сторінок, чиї, чи є серед них
    ваш. `None` у полях — зрізу немає або шифра не розібралась: не питали.
    Присутність ≠ повне покриття: сторінки пулу порівнюються з кадрами.
    """
    if stan is None:
        return {"pool_n": None, "pool_pages": None, "pool_mine": None,
                "pool_publishers": None, "pool_frames": None, "pool_coverage": None}
    cell = _komirka(case_key, pool_key) if pool_key else _komirka(case_key)
    if cell is None:
        return {"pool_n": 0, "pool_pages": 0, "pool_mine": None, "pool_publishers": [],
                "pool_frames": None, "pool_coverage": None}
    return {"pool_n": cell.n, "pool_pages": cell.pages, "pool_mine": cell.mine,
            "pool_publishers": list(cell.publishers),
            "pool_frames": cell.frames, "pool_coverage": cell.coverage}


def _synonimy(repo: str) -> list[str]:
    """Синоніми коду архіву — див. `pool.synonyms`, де живе правило."""
    from nyshporka.share import pool

    return pool.synonyms(repo)


def _ye_ramky(run_name: str) -> bool:
    """Чи лежать рамки рядків у теці прогону. Один `glob` до першого збігу."""
    from nyshporka.core.workspace import workspace
    from nyshporka.share.bundle import has_geometry

    if not run_name:
        return False
    d = workspace().htr_reports / run_name
    return d.is_dir() and has_geometry(d)


def _zbirna(row: dict[str, Any], runs: list[str]) -> Any:
    """Діапазон справ у теці цього прогону — за паспортом теки й іменами."""
    from nyshporka.cases import span as SP
    from nyshporka.core.workspace import workspace

    rel = str(row.get("case_dir") or "")
    names = (str(row.get("case_key") or ""), *runs)
    if rel:
        return SP.of_dir(workspace().hub / rel, *names)
    return SP.of_passport({}, *names)


def _status(pages: int, frames: int) -> str:
    if not frames:
        return BEZ_KADRIV
    return GOTOVA if pages >= GOTOVA_CHASTKA * frames else NEPOVNA


#: Перелік неподіленого за ключем «простір + пульс + відбиток тек прогонів».
#: Пульс б'є на кожну операцію, що пише (віддача, зріз пулу, картка, бібліотека),
#: а відбиток тек ловить прогін, що закінчився поза операціями. Доти перелік
#: рахувався наново на кожне відкриття «Віддати» — 3–8 с (замір 23.10.2026).
_MEMO: tuple[tuple[Any, ...], list[dict[str, Any]]] | None = None


def _memo_key() -> tuple[Any, ...]:
    """Простір, пульс, теки прогонів — і самі файли, з яких складається перелік.

    Файли окремо, бо журнал, картки чи зріз пише не лише операція (пульс), а й
    код напряму — тоді пульс мовчить, а перелік мусить змінитись.
    """
    from nyshporka import htr_store
    from nyshporka.core import pulse
    from nyshporka.core.workspace import workspace
    from nyshporka.library import library_path
    from nyshporka.share import card, journal, pool

    def stamp(path: Any) -> tuple[int, int]:
        try:
            st = path.stat()
            return (st.st_mtime_ns, st.st_size)
        except Exception:
            return (-1, -1)

    files = tuple(stamp(f()) for f in (journal.journal_path, card.cards_path,
                                       pool.snapshot_path, library_path))
    return (str(workspace().hub), pulse.seq(), htr_store._runs_stamp(), files)


def nepodileni() -> list[dict[str, Any]]:
    """Перелік неподіленого — з пам'яті, поки ні дані, ні прогони не змінились.

    Копія, а не спільний список: рядки переліку далі доповнюються на місці.
    """
    import copy

    global _MEMO
    key = _memo_key()
    if _MEMO is not None and _MEMO[0] == key:
        return copy.deepcopy(_MEMO[1])
    rows = _nepodileni_now()
    _MEMO = (key, rows)
    return copy.deepcopy(rows)


#: Фоновий перерахунок — не більше одного водночас.
_REFRESH = threading.Lock()


def nepodileni_fast() -> tuple[list[dict[str, Any]], bool]:
    """Перелік без очікування: `(рядки, застарілі)`.

    Дані змінились (новий прогін, віддача) — віддаємо МИНУЛИЙ перелік того самого
    простору одразу й рахуємо свіжий у фоні; екран показує «Оновлюю…» і дотягує
    свіже сам. Холодний перерахунок триває секунди, поки поруч іде читання, і
    перше відкриття «Віддати» в новій вкладці чекало саме на нього.
    Першого разу (пам'яті ще немає) — рахуємо як завжди.
    """
    import copy

    key = _memo_key()
    memo = _MEMO
    if memo is not None and memo[0] == key:
        return copy.deepcopy(memo[1]), False
    if memo is not None and memo[0][0] == key[0]:
        _refresh_later()
        return copy.deepcopy(memo[1]), True
    return nepodileni(), False


def _refresh_later() -> None:
    if not _REFRESH.acquire(blocking=False):
        return
    from nyshporka.core.scope import read_scope
    from nyshporka.core.workspace import using, workspace

    ws = workspace()

    def run() -> None:
        # Рамка `read_scope` — своя: потік не успадковує контексту запиту, а
        # без неї перерахунок знову рахує відбитки на кожну справу (5–8 с).
        try:
            with using(ws), read_scope():
                nepodileni()
        except Exception:
            pass
        finally:
            _REFRESH.release()

    threading.Thread(target=run, name="nysh-suggest-refresh", daemon=True).start()


def _nepodileni_now() -> list[dict[str, Any]]:
    """Прочитане своїми руками, чого ще немає в Супрязі.

    Чотири відсіви, і кожен має причину:

    * **без `case_key`** — прогін нічий: шифри немає, пакувати нема чого;
    * **`shared`** — чужий прогін, прийнятий від когось. Перепаковувати
      чуже не можна: людина віддала його один раз, і другий раз за неї
      ніхто не вирішує;
    * **без сторінок** — прогін, який нічого не прочитав;
    * **зразок з інсталятора** — три кадри навчальної справи, що вже є в Супрязі.

    Що вже віддано, вирішує зріз пулу (`nysh share sync`), коли він покриває
    справу; інакше — журнал пакувань, і рядок `pool` тоді `None`: «не
    питали». 🔴 Рішення ПОШТУЧНЕ: зріз одного фонду не має вимикати журнал
    для решти, інакше вже спаковане поза ним знову лізло б у перелік.
    """
    from nyshporka import htr_store as S
    from nyshporka.cases import privacy

    vzhe = vidmovleni()
    from nyshporka.setup import sample as zrazok

    spakovani = viddani()
    shifry = _shifry_zhurnalu()
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    # Прогін плівки (`plivka`) — не справа: його живі сторінки — кадри поза
    # справами, і віддати їх під чиїмось ключем означало б чужий текст у пулі.
    vsi = [r for r in S.list_cases() if not r.get("plivka")]
    # Ключ — рішення реєстру (прив'язка людини, ключ бібліотеки), а не сирий
    # `case_key` мети: інакше прив'язаний прогін пропонувався «справою без
    # кадрів» зі старим ключем (відгук 18.10.2026).
    bound = S._bound_runs()
    vsi = [{**r, "case_key": S.proven_key(r, bound)} for r in vsi]
    # Голоси однієї справи — окремі прогони, і рамки бувають не в кожному.
    progony: dict[str, list[str]] = {}
    # 🔴 Сторінки справи — найповніший голос, а не перший-ліпший: Дяк читає
    # не всі аркуші, і справа з повним Писарем ставала «неповною».
    naibilshe: dict[str, int] = {}
    for row in vsi:
        k = str(row.get("case_key") or "")
        progony.setdefault(k, []).append(str(row.get("name") or ""))
        if not row.get("shared"):
            naibilshe[k] = max(naibilshe.get(k, 0), int(row.get("pages_done") or 0))
    for row in vsi:
        key = str(row.get("case_key") or "")
        if not key or row.get("shared") or not row.get("pages_done"):
            continue
        shifra = str(row.get("shifra") or "")
        if key in vzhe or shifra in vzhe or key in seen:
            continue
        seen.add(key)
        if zrazok.tse_zrazok(key, progony.get(key, [])):
            continue
        stan = _u_puli(key)
        kliuch_puli: str | None = None
        if stan in (None, "none") and key in shifry:
            zhurnal = _u_puli_za_zhurnalom(shifry[key])
            if zhurnal is not None:
                stan, kliuch_puli = zhurnal
        if stan is None and (key in spakovani or shifra in spakovani):
            continue
        if stan == "text+geom":
            continue
        if stan == "text" and not any(_ye_ramky(n) for n in progony.get(key, [])):
            # Текст у пулі, а рамок на диску немає (старі прогони без
            # рамок) — довозити нічого, і рядок висів би тут вічно.
            continue
        pages = naibilshe.get(key, int(row.get("pages_done") or 0))
        frames = int(row.get("frames") or 0)
        nevidomo = ""
        if frames and pages >= GOTOVA_CHASTKA * frames:
            # 🔴 Кадри бібліотеки — це кадри теки, а справа з кадрами в R2
            # тримає в теці один-три: «прочитано 3 з 3» — ще не готова, коли
            # паспорт знає плівку на 1229 кадрів (28.10.2026, ДАХмО ф.315).
            from nyshporka.share.publish import kadriv_pasporta

            frames = max(frames, kadriv_pasporta(key))
        if not frames:
            # 🔴 Те саме число, що візьме пакування (`publish.znamennyk_spravy`),
            # а не лише бібліотека: справа з числом у паспорті чи в картці
            # стояла тут «без кадрів» і в чергу готових не потрапляла.
            from nyshporka.share.publish import znamennyk_spravy

            kadry = znamennyk_spravy(key, shifra)
            frames, nevidomo = int(kadry["total"] or 0), str(kadry["unknown"] or "")
        out.append({
            "case_key": key,
            "shifra": shifra,
            "title": row.get("title") or "",
            "pages": pages,
            "frames": frames,
            # Причина з картки, чому числа кадрів немає: така справа пакується,
            # але «готовою» не вважається — покриття не порахувати.
            "frames_unknown": nevidomo,
            "model": row.get("model") or "",
            "updated": row.get("updated") or "",
            "pool": stan,
            **_u_puli_poruch(key, stan, kliuch_puli),
            "status": BEZ_RAMOK if stan == "text" else _status(pages, frames),
        })
        if out[-1]["status"] == GOTOVA:
            # Та сама відповідь, що відмова пакування: прочитана повністю
            # частина плівки — ще не прочитана справа.
            from nyshporka.share.publish import chastyna_spravy

            chastyna = chastyna_spravy(key, shifra, frames)
            if chastyna:
                out[-1]["status"] = NEPOVNA
                out[-1]["chastyna"] = chastyna
        if out[-1]["status"] in READY_STATUSES:
            # Та сама відповідь, що відмова пакування: заглушка замість назви.
            from nyshporka.share import opys

            zahl = opys.zahlushka_spravy(key, shifra, str(row.get("title") or ""))
            if zahl:
                out[-1]["status"] = BEZ_NAZVY
                out[-1]["title_stub"] = zahl
        zbirna = _zbirna(row, progony.get(key, []))
        if zbirna is not None:
            # 🔴 «Не пропонувати як одну справу за першим числом» (звіт
            # користувача 29.09.2026): текст кількох книг ліг би в пул під
            # шифрою однієї.
            out[-1]["status"] = ZBIRNA
            out[-1]["span"] = zbirna.as_json()
            out[-1]["span_why"] = zbirna.why
        pasport = privacy.is_private(key)
        if pasport is not None:
            # Сильніше за решту статусів: «неповна» чи «без назви» виправляє
            # картка, а приватну — лише рішення автора.
            out[-1]["status"] = PRYVATNA
            out[-1]["private"] = str(pasport)
    out.sort(key=lambda r: str(r["updated"]), reverse=True)
    out.sort(key=lambda r: STATUSY.index(r["status"]))
    return out


def pidsumok(rows: list[dict[str, Any]]) -> dict[str, int]:
    """Скільки чого в переліку — по статусах, у порядку `STATUSY`."""
    return {s: sum(1 for r in rows if r["status"] == s) for s in STATUSY}


def _days_since_nudge() -> int | None:
    """Скільки днів тому нагадували; `None` — не нагадували жодного разу.

    🔴 Третій стан обовʼязковий, і це той самий висновок, що в
    `setup/update.days_since_check`: «не нагадували» і «нагадували, все
    віддано» — різні відповіді, і звести їх в одну означає показати спокій
    там, де його ніхто не перевіряв.
    """
    from nyshporka.core.workspace import state_all

    got = state_all().get(STATE_NUDGED)
    try:
        when = float(got)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return max(0, int((time.time() - when) / 86400))


def mark_nudged() -> None:
    from nyshporka.core.workspace import state_set

    state_set(**{STATE_NUDGED: time.time()})


def nudge() -> str:
    """Рядок-нагадування або порожньо.

    Викликається перед командами й мусить бути дешевим і мовчазним: усе, що
    він робить, — читає журнал і перелік прогонів із кеша. У мережу не
    ходить ніколи.
    """
    from nyshporka.share.profile import PYTATY, load

    if load().consent != PYTATY:
        return ""

    days = _days_since_nudge()
    try:
        skilky = len(nepodileni())
    except Exception:
        # Нагадування — зручність, а не умова роботи. Якщо перелік прогонів
        # не прочитався, команда людини має виконатись однаково.
        return ""
    if not skilky:
        return ""
    # Нагадуємо за строком або коли назбиралось помітно багато — щоб
    # людина, яка читає щодня, не чекала тижня.
    if days is not None and days < NUDGE_DAYS and skilky < NUDGE_THRESHOLD:
        return ""

    mark_nudged()
    slovo = "справа" if skilky == 1 else ("справи" if 2 <= skilky <= 4 else "справ")
    return (f"{skilky} прочитаних {slovo} ще не в Супрязі — "
            f"подивитись: nysh share suggest")
