"""💍 Канал подружжя: чоловік і дружина з канону в одному записі.

🔴 **Навіщо.** Запис про народження рушії прочитали, а пошук роду не показав:
прізвище розірвано переносом, після його початку в тому ж рядку стоїть кум із
сусідньої колонки. Канал прізвища дав би 75 балів за порога 78, у каналі імен
рядок загубився серед двох тисяч, у каналі запису став п'ятисотим (22.12.2026).

🔴 **Чотири слова замість двох.** «Тимоѳей Митрофановъ» трапляється в книзі
щокілька аркушів, «Ѳекла Харитонова» — теж; удвох в одному записі — майже завжди
та сама родина. Тому пороги тут нижчі, ніж у каналі імен, а хітів — одиниці.

⚠ Канал знає лише подружжя з канону. Нову гілку він не відкриє, і порожня
видача про неї нічого не каже.
"""
from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from nyshporka.records.names import (
    _PATR_SUFFIX,
    expand_patronymic,
    norm_given,
    search_patronymic,
)
from nyshporka.search.anchors import MIN_TOK, WIN, Person
from nyshporka.utils.translit import normalize_archival

#: Пороги кожного слова — ті самі, що в каналі запису (`record.THR_GIVEN`, `THR_PATR`).
THR_GIVEN, THR_PATR = 80.0, 76.0
#: Скільки висот рядка між чоловіком і дружиною — як смуга запису (`record.BAND`).
BAND = 6.0
#: Те саме без рамок: скільки рядків одного читання.
BAND_LINES = 5
#: Скільки років подружжя трапляється в актах: діти, їхні шлюби, смерті.
ACTIVE = 60
#: Найкоротша основа по батькові: «Фомівна» — три літери, і поруч стоять ще три слова.
MIN_PATR = 3
#: Найменший вік у шлюбі — коли року шлюбу в каноні немає.
ADULT = 14

_TOKEN = re.compile(r"[^\W\d_]+", re.UNICODE)


@dataclass(frozen=True)
class Couple:
    """Подружжя канону: дві людини, кожна з іменем і по батькові."""

    family: str
    he: Person
    she: Person
    #: З якого року їх шукати: шлюб або доросле життя молодшого. None — невідомо.
    since: int | None = None

    def fits(self, y1: int | None, y2: int | None) -> bool:
        if self.since is None or y1 is None or y2 is None:
            return True
        return self.since <= y2 and self.since + ACTIVE >= y1

    @property
    def label(self) -> str:
        return " + ".join(f"{p.given} {p.patronymic}" for p in (self.he, self.she))


@dataclass(frozen=True)
class Seen:
    """Людина подружжя, прочитана в рядку."""

    score: float
    text: str
    run: str
    line_no: int
    line: str
    y: float | None


def from_canon(prof: Any = None) -> list[Couple]:
    """Подружжя з канону простору, де в обох є ім'я й по батькові."""
    from nyshporka.core.workspace import NoProjectError, workspace
    from nyshporka.search.anchors import (
        _canon_person,
        _carries_any,
        _family_keys,
        _home,
        _surname_substrings,
    )
    from nyshporka.search.selfcheck import _person
    from nyshporka.storage.files import read_family, read_person

    try:
        root = workspace().canonical
    except NoProjectError:
        return []
    if not (root / "families").is_dir():
        return []
    subs, fam = _surname_substrings(prof), _family_keys(prof)
    # Канон — рід самого простору; іншому профілеві — лише пари з ЙОГО прізвищем.
    want = () if prof is None or _home(prof) else fam or ("",)
    out: list[Couple] = []
    for path in sorted((root / "families").glob("*.md")):
        family = _person(path, read_family)
        if family is None or not (family.husband and family.wife):
            continue
        both = []
        for pid in (family.husband, family.wife):
            card = _person(root / "persons" / f"{pid}.md", read_person)
            both.append(_canon_person(card, subs, fam) if card is not None else None)
        he, she = both
        if he is None or she is None or not all(_usable(p) for p in (he, she)):
            continue
        if want and not any(_carries_any(p, want) for p in (he, she)):
            continue
        out.append(Couple(family.id, he, she, _since(family, he, she)))
    return out


def _usable(p: Person) -> bool:
    return (len(norm_given(p.given)) >= MIN_TOK
            and any(len(f) >= MIN_PATR for f in expand_patronymic(p.patronymic)))


def _since(family: Any, he: Person, she: Person) -> int | None:
    from nyshporka.search.anchors import _life

    wed = _life(family, "marr")
    if wed is not None:
        return wed
    born = [p.born for p in (he, she) if p.born is not None]
    return max(born) + ADULT if born else None


def _scores(words: list[str], keys: list[str], cut: float) -> dict[str, dict[int, float]]:
    """Слово → {номер ключа: бал}, лише від порога."""
    from rapidfuzz import fuzz

    out: dict[str, dict[int, float]] = {}
    index: dict[str, list[int]] = defaultdict(list)
    for i, k in enumerate(keys):
        index[k].append(i)
    try:
        import numpy as np
        from rapidfuzz.process import cdist

        uniq = list(index)
        m = cdist(words, uniq, scorer=fuzz.ratio, dtype=np.float32, workers=-1, score_cutoff=cut)
        for a, b in zip(*np.nonzero(m), strict=True):
            for i in index[uniq[b]]:
                out.setdefault(words[a], {})[i] = float(m[a, b])
    except ImportError:
        for w in words:
            for k, ids in index.items():
                if (s := fuzz.ratio(w, k, score_cutoff=cut)):
                    out.setdefault(w, {}).update(dict.fromkeys(ids, float(s)))
    return out


def _by_person(words: Iterable[str], forms: list[list[str]], cut: float, short: int,
               ) -> dict[str, dict[int, float]]:
    """Слово → {номер людини: найкращий бал за всіма її написаннями}."""
    owned = [(f, who) for who, fs in enumerate(forms) for f in sorted(set(fs)) if len(f) >= short]
    out: dict[str, dict[int, float]] = {}
    for w, got in _scores(sorted({w for w in words if w}), [f for f, _ in owned], cut).items():
        best = out.setdefault(w, {})
        for k, s in got.items():
            best[owned[k][1]] = max(s, best.get(owned[k][1], 0.0))
    return out


def _units(toks: list[str]) -> Iterator[tuple[int, int, str]]:
    """Слова рядка і сусідні пари, злиті в одне: рушій рве імена («Алек сандръ»)."""
    for i, t in enumerate(toks):
        if len(t) >= MIN_TOK:
            yield i, 1, t
        if i + 1 < len(toks) and len(t) + len(toks[i + 1]) >= MIN_TOK + 2:
            yield i, 2, t + toks[i + 1]


def _whole(scores: dict[str, dict[int, float]], norm: dict[str, str], toks: list[str],
           i: int, n: int, word: str) -> dict[int, float]:
    """Бали слова; склейка двох — лише де вона краща за кожну свою частину.

    «Хари тонова» — одне слово, а «Митрофанъ Ильинъ» — два: злиті, вони теж схожі
    на «Митрофанов».
    """
    got = scores.get(norm[word], {})
    if n == 1:
        return got
    parts = [scores.get(norm.get(t, ""), {}) for t in toks[i:i + n]]
    return {who: s for who, s in got.items() if all(s > p.get(who, 0.0) for p in parts)}


def _has_suffix(word: str) -> bool:
    n = normalize_archival(word)
    return len(n) - len(_PATR_SUFFIX.sub("", n)) >= 2


def _streams(raw: list[str], below: dict[int, int]) -> Iterator[tuple[int, list[str], int]]:
    """Рядок і початок наступного: (номер, слова, скільки з них свої).

    Ім'я в кінці рядка, а по батькові на початку наступного — звичайний перенос.
    Наступний за файлом і наступний за аркушем бувають різні рядки — пробуються обидва.
    """
    toks = {no: _TOKEN.findall(s) for no, s in enumerate(raw, 1)}
    for no, own in toks.items():
        if own:
            for nxt in {no + 1, below.get(no, no + 1)}:
                yield no, own + toks.get(nxt, [])[:WIN], len(own)


def scan(rows: list[dict[str, Any]], couples: list[Couple], *, limit: int = 40) -> dict[str, Any]:
    """Записи справи, де названо обох. `rows` — прогони справи, усі голоси разом."""
    from nyshporka.search import store as ST
    from nyshporka.search.record import _frame_key

    empty = {"on": bool(couples), "hits": [], "total": 0, "couples": len(couples), "pages": 0}
    if not couples or not ST.exists():
        return empty
    people = [p for c in couples for p in (c.he, c.she)]
    pages: dict[str, dict[str, Any]] = {}
    seen: list[tuple[str, str, int, str, float | None, list[str], int]] = []
    conn = ST.connect(readonly=True)
    try:
        for row in rows:
            run = str(row["name"])
            rid = conn.execute("select id from runs where run=?", (run,)).fetchone()
            if not rid:
                continue
            for pid, page in conn.execute(
                    "select id, page from pages where run_id=? order by id", (rid[0],)):
                key = _frame_key(str(page))
                pg = pages.setdefault(key, {"page": str(page), "heights": []})
                raw = ST._raw_lines(conn, int(pid))
                boxes, below = _geometry(conn, int(pid))
                pg["heights"] += [max(1, b[3] - b[1]) for b in boxes.values()]
                for no, toks, own in _streams(raw, below):
                    b = boxes.get(no)
                    seen.append((key, run, no, raw[no - 1], (b[1] + b[3]) / 2 if b else None,
                                 toks, own))
    finally:
        conn.close()
    words = {u for *_x, toks, _own in seen for _i, _n, u in _units(toks)}
    given, patr = {t: norm_given(t) for t in words}, {t: search_patronymic(t) for t in words}
    by_g = _by_person(given.values(), [[norm_given(g) for g in (p.given, *p.alt_given)]
                                       for p in people], THR_GIVEN, MIN_TOK)
    by_p = _by_person(patr.values(), [expand_patronymic(p.patronymic) for p in people],
                      THR_PATR, MIN_PATR)
    found: dict[str, dict[int, list[Seen]]] = defaultdict(lambda: defaultdict(list))
    for key, run, no, text, y, toks, own in seen:
        best_here: dict[int, Seen] = {}
        units = list(_units(toks))
        for i, n, t in units:
            names = _whole(by_g, given, toks, i, n, t) if i < own else None
            if not names:
                continue
            for j, m, nxt in units:
                if not i + n <= j < i + n + WIN:
                    continue
                # Далі за сусіднє слово по батькові мусить мати свій суфікс: інакше це
                # ім'я наступної людини («Тимоѳей Ивановъ Митрофанъ»).
                if j > i + n and not _has_suffix(nxt):
                    continue
                fathers = _whole(by_p, patr, toks, j, m, nxt)
                for who in names.keys() & fathers.keys():
                    s = (names[who] + fathers[who]) / 2
                    if who not in best_here or s > best_here[who].score:
                        best_here[who] = Seen(s, f"{t} {nxt}", run, no, text, y)
        for who, s_ in best_here.items():
            found[key][who].append(s_)
    frames = max(1, len(pages))
    common: dict[int, int] = defaultdict(int)
    for per in found.values():
        for who in per:
            common[who] += 1
    hits: list[dict[str, Any]] = []
    for key, per in found.items():
        hs = sorted(pages[key]["heights"])
        reach = BAND * hs[len(hs) // 2] if hs else 0.0
        for n, c in enumerate(couples):
            pair = _nearest(per.get(2 * n, []), per.get(2 * n + 1, []), reach)
            if pair is None:
                continue
            he, she = pair
            # Скільки таких пар дав би випадок: обидва імені часті — пара важить менше.
            chance = common[2 * n] * common[2 * n + 1] / frames
            hits.append({"name": he.run, "page": pages[key]["page"], "line_no": he.line_no,
                         "line_index": he.line_no - 1, "channel": "couple", "line": he.line,
                         "family": c.family, "couple": c.label,
                         "score": round((he.score + she.score) / 2, 1),
                         "chance": round(chance, 2), "dated": c.since is not None,
                         "he": he.text, "she": she.text, "she_run": she.run,
                         "she_line_no": she.line_no, "she_line": she.line})
    hits.sort(key=sort_key)
    return {**empty, "hits": hits[:limit] if limit else hits, "total": len(hits), "pages": frames}


def sort_key(h: dict[str, Any]) -> tuple[float, str]:
    """Спершу добре прочитані пари з рідкісними іменами; часті — нижче."""
    return -(h["score"] - 10 * math.log10(max(h["chance"], 0.01))), str(h["page"])


def _geometry(conn: Any, pid: int) -> tuple[dict[int, tuple[int, int, int, int]], dict[int, int]]:
    """Рамки рядків сторінки й наступник рядка на аркуші, де він не сусід за файлом."""
    from nyshporka.search import store as ST

    row = conn.execute("select boxes from pages where id=?", (pid,)).fetchone()
    got = ST._boxes_unpack(row[0] if row else None)
    return ({no: box for no, (box, _s) in got.items() if box},
            {no: succ for no, (_b, succ) in got.items() if succ})


def _nearest(he: list[Seen], she: list[Seen], reach: float) -> tuple[Seen, Seen] | None:
    """Найкраща пара в межах одного запису: за рамками, а без них — за рядками."""
    best: tuple[float, Seen, Seen] | None = None
    for a in he:
        for b in she:
            if a.y is not None and b.y is not None:
                near = abs(a.y - b.y) <= reach
            else:
                near = a.run == b.run and abs(a.line_no - b.line_no) <= BAND_LINES
            if near and (a.run, a.line_no, a.text) != (b.run, b.line_no, b.text):
                s = a.score + b.score
                if best is None or s > best[0]:
                    best = (s, a, b)
    return (best[1], best[2]) if best else None
