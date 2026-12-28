"""Зібрати справу з частин кількох плівок: `nysh cases join`.

Справа буває розірвана між котушками: на одній плівці її голова й картка
«CONTINUED ON ANOTHER ROLL», на наступній — «CONTINUED FROM ANOTHER ROLL» і
хвіст. `nysh cases split` працює з однією текою, тож такі частини лишаються в
карті поза справами (`-`), а тут їх зводять в одну теку справи.

Кадри не копіюються. Ім'я кадру в справі — `<№>_<плівка>_<кадр>`
(`0001_007810475_0672.jpg`): конвеєр далі скрізь сортує кадри за іменами, тож
порядок «голова → хвіст» тримає наскрізний номер на початку, а не номер плівки
(номери DGS не йдуть у порядку котушок). З імені видно, звідки кадр: останнє
число — кадр плівки, навіть коли файли частини лежали зі зсувом (друга котушка
під номерами, що продовжують першу, `cases.filmno`). Теки
старого зразка `<плівка>_<кадр>` лишаються чинними, а повторний виклик на такій
теці доробляє її в тому самому зразку.

* Кадри на диску — у теці справи жорсткі посилання на файли плівок.
* Кадри в бакеті (`_r2_frames.json`, плівку взяли «лише прогнати») — у теці
  справи маніфест із новими іменами, `names_in_archive` і позначкою `joined`.
  Архіви ті самі, що в плівок; хмара таку справу не перечитує (`cloud go`
  відмовляє), бо в архівах кадри лежать під іменами плівки.
* Плівку вже прочитано — з шифрою (`shifra`) у справу переїжджає й текст: кожен
  голос стає прогоном справи зі сторінками під новими іменами, нотатки
  сховища сторінок, ідентифікатори кадрів FamilySearch і кеш сегментації — теж.
  Повторне читання не потрібне (29.10.2026: 12 справ ф.127, 2 355 кадрів).

Повтор доробляє те саме: журнал `_join.json` тримає порядок кадрів і прогони.
"""
from __future__ import annotations

import contextlib
import glob
import json
import os
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from nyshporka.htr import layout as HL

JOURNAL = "_join.json"
#: Сторінка прогону — ці файли на кадр.
#: Текст і геометрія в обох формах (стиснута з 0.40.0, проста — старі прогони).
_PAGE_FILES = (".txt", *HL.GEOMETRY_SUFFIXES)


class JoinError(RuntimeError):
    """Зібрати не можна — з причиною для людини."""


@dataclass
class Piece:
    src: Path          # тека плівки
    first: str
    last: str
    label: str = ""    # початок імені файлу в справі; порожньо — з паспорта або імені теки


@dataclass
class _Span:
    piece: Piece
    label: str
    frames_dir: Path
    names: list[str]                       # кадри частини, у порядку плівки
    remote: dict[str, Any] | None = None   # маніфест бакета плівки
    runs: list[str] = field(default_factory=list)
    whole: bool = False                    # частина — уся тека, а не шматок плівки
    all_names: list[str] = field(default_factory=list)   # усі кадри теки плівки
    offset: int = 0                        # номер файла − кадр плівки (`cases.filmno`)

    def tail(self, name: str) -> str:
        """Хвіст імені кадру в справі: кадр плівки, а не номер файла теки."""
        p = Path(name)
        if not self.offset or not p.stem.isdigit():
            return name
        return f"{int(p.stem) - self.offset:0{len(p.stem)}d}{p.suffix}"


def parse_piece(spec: str) -> Piece:
    """`"<тека>=0821.jpg..0973.jpg"` → частина."""
    where, sep, span = str(spec).rpartition("=")
    first, dots, last = span.partition("..")
    if not (sep and dots and where.strip() and first.strip() and last.strip()):
        raise JoinError(f"частина «{spec}»: чекаю «<тека плівки>=<перший файл>..<останній файл>»")
    return Piece(Path(where.strip()), first.strip(), last.strip())


def _label(src: Path) -> str:
    """Плівка з паспорта теки (`film`/`dgs`/`fetched_ref`), інакше — перше число в імені."""
    for name in ("_source.json", "meta.json", "_fs_meta.json"):
        p = src / name
        if p.is_file():
            try:
                meta = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            for key in ("film", "dgs", "fetched_ref"):
                val = str(meta.get(key) or "").strip()
                if val.isdigit():
                    return val
    m = re.match(r"(\d{5,})", src.name)
    return m.group(1) if m else src.name


def _passport_json(path: Path) -> dict[str, Any]:
    """Паспорт, який склейка ПЕРЕПИСУЄ: немає — `{}`, побитий — відмова з назвою файла.

    🔴 Не `_read_json`: той на помилці дає `{}`, і запис поверх клав на місце
    паспорта заглушку — шифра, DGS і `private` зникали (рецензія 13.12.2026, B1)."""
    from nyshporka.utils.atomic import CorruptFileError, read_json_object

    try:
        return read_json_object(path)
    except CorruptFileError as exc:
        from nyshporka.cases.register import passport_refusal

        raise JoinError(passport_refusal(exc)) from None


def _check_sidecar(d: Path) -> None:
    """Кожен наявний сайдкар теки читається — інакше відмова до першого запису."""
    from nyshporka.cases.chain import sidecar_of
    from nyshporka.utils.atomic import CorruptFileError

    try:
        sidecar_of(d, strict=True)
    except CorruptFileError as exc:
        from nyshporka.cases.register import passport_refusal

        raise JoinError(passport_refusal(exc)) from None


def _read_json(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _write_json(path: Path, data: Any) -> None:
    from nyshporka.utils.atomic import atomic_write_text

    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=1) + "\n")


def _piece_runs(src: Path, frames_dir: Path) -> list[str]:
    """Прогони теки плівки разом із голосами.

    Названі журналом розбивки чи паспортом плівки, що ввійшла в справу цілою, — навіть коли
    на диску їх уже немає: про прибраний відмова скаже прямо. І всі, що є в теці тепер,
    зокрема ті, чиї сторінки забрали справи (`all_runs`), і дочитані після склейки.
    """
    from nyshporka import htr_store as S
    from nyshporka.cases import split as SPL
    from nyshporka.cloud.verify import own_voice_dirs

    named = _read_json(src / SPL.JOURNAL).get("runs")
    if not named:
        # Тека, що ввійшла в справу цілою: повтор бере її прогони з паспорта.
        joined = _read_json(src / "_source.json").get("joined_runs")
        named = joined if isinstance(joined, list) else None
    by_dir = S.runs_by_case_dir(all_runs=True)
    mains = {str(r.get("name") or "") for key in SPL._dir_keys(frames_dir, src)
             for r in by_dir.get(key) or []} - {""}
    runs = mains | {str(r) for r in named or []}
    for name in sorted(mains):
        runs |= {v.name for v in own_voice_dirs(S.htr_root() / name)}
    return sorted(runs)


def _shifted(piece: Piece, first: str) -> tuple[str, int]:
    """(плівка, зсув) частини, що вся лежить після зсуву теки; інакше («», 0).

    Шматок, який починається до зсуву, несе кадри двох плівок — одного номера плівки
    на нього немає, і імена лишаються за файлами. Чужу мітку (`label` людини) з
    кадрами цієї плівки не змішуємо."""
    from nyshporka.cases import filmno as FN

    sh = FN.shift_of(piece.src)
    stem = Path(first).stem
    if not sh or not stem.isdigit() or FN.film_no(int(stem), sh) is None:
        return "", 0
    if piece.label and piece.label != sh["dgs"]:
        return "", 0
    return str(sh["dgs"]), int(sh["offset"])


def _spans(pieces: list[Piece]) -> list[_Span]:
    from nyshporka.cloud.verify import remote_manifest
    from nyshporka.share import align

    spans: list[_Span] = []
    for piece in pieces:
        if not piece.src.is_dir():
            raise JoinError(f"теки {piece.src} немає")
        _check_sidecar(piece.src)
        frames_dir = align._frames_dir(piece.src)
        local = [p.name for p in align.frames_sorted(frames_dir)] if frames_dir else []
        try:
            remote = remote_manifest(piece.src, local)
        except ValueError as exc:
            raise JoinError(str(exc)) from None
        if remote is not None:
            frames_dir, names = piece.src, sorted(str(f["name"]) for f in remote["frames"])
        elif frames_dir is None:
            raise JoinError(f"у теці {piece.src} немає кадрів")
        else:
            names = local
        for name in (piece.first, piece.last):
            if name not in names:
                raise JoinError(f"частина {piece.src.name}: файла «{name}» у теці немає")
        a, b = names.index(piece.first), names.index(piece.last)
        if a > b:
            raise JoinError(f"частина {piece.src.name}: «{piece.first}» стоїть після «{piece.last}»")
        film, offset = _shifted(piece, names[a])
        spans.append(_Span(piece, piece.label or film or _label(piece.src), frames_dir,
                           names[a:b + 1], remote, _piece_runs(piece.src, frames_dir),
                           whole=a == 0 and b == len(names) - 1, all_names=list(names),
                           offset=offset))
    if len({s.remote is None for s in spans}) > 1:
        raise JoinError("частини змішано: одна плівка з кадрами на диску, інша — в бакеті "
                        "(`_r2_frames.json`). Зберіть однаково: докачайте кадри бакетної плівки")
    buckets = {str(s.remote.get("bucket") or "") for s in spans if s.remote is not None}
    if len(buckets) > 1:
        raise JoinError(f"кадри плівок у різних бакетах ({', '.join(sorted(buckets))})")
    return spans


def plan(dest: str | Path, pieces: list[Piece], *, shifra: str = "") -> list[dict[str, Any]]:
    """Що ляже в теку справи: [{src, dst, name, piece}], у порядку частин. Нічого не пише."""
    if not pieces:
        raise JoinError("жодної частини — нема що збирати")
    spans = _spans(pieces)
    _refuse_overlap(dest, spans, shifra=shifra)
    _need_shifra(spans, shifra)
    rows = _plan(dest, spans)
    if shifra:
        from nyshporka.core.workspace import workspace

        _voice_plan(Path(dest), spans, _typed(shifra)[1], rows, workspace().hub)
    return rows


def _refuse_overlap(dest: str | Path, spans: list[_Span], *, shifra: str = "") -> list[str]:
    """Кадр шматка вже має читання іншої справи — відмова (`owners.refuse_overlap`).

    Повтор склейки в ту саму теку — не перетин: тека справи виключена. Тека
    справи з тим самим ключем — попередження (→ перелік)."""
    from nyshporka.cases import owners as OW

    # паспорт справи склейка далі переписує: побитий — відмова тут, до кадрів
    # (і паспорт завантажувача теж: `nysh case` за ним відмовив би вже після них)
    _check_sidecar(_here(dest))
    passport = _passport_json(_here(dest) / "_source.json")
    want = shifra or str(passport.get("shifra") or "")
    out: list[str] = []
    for s in spans:
        try:
            out += OW.refuse_overlap(s.piece.src, s.names, exclude=[dest],
                                     key_of={n: want for n in s.names} if want else None)
        except OW.OwnersError as exc:
            raise JoinError(f"частина {s.piece.src.name}: {exc}") from None
    return out


def _plan(dest: str | Path, spans: list[_Span]) -> list[dict[str, Any]]:
    from nyshporka.cloud.verify import REMOTE_FRAMES
    from nyshporka.share import align

    total = sum(len(s.names) for s in spans)
    width = max(4, len(str(total)))
    d = Path(dest)
    legacy = False
    have: set[str] = set()
    laid: set[str] = set()
    if d.is_dir():
        have = {p.name for p in align.frames_sorted(align._frames_dir(d) or d)}
        have |= {str(f.get("name")) for f in _read_json(d / REMOTE_FRAMES).get("frames") or []}
        # Кадри з теки могли прибрати, а прогони справи тримаються старих імен сторінок:
        # інший порядок частин поклав би ті самі сторінки вдруге, під новими номерами.
        laid = {str(r.get("dst")) for r in _read_json(d / JOURNAL).get("order") or []}
        have |= laid
        legacy_names = {f"{s.label}_{name}" for s in spans for name in s.names}
        # тека старого зразка (без номера): доробляємо в тому самому зразку
        legacy = bool(have) and have <= legacy_names
        flat = [(s, name) for s in spans for name in s.names]
        if legacy or any(s.offset and f"{i:0{width}d}_{s.label}_{n}" in have
                         for i, (s, n) in enumerate(flat, 1)):
            # Склейка, зроблена до обліку зсуву (чи старого зразка): імена в ній — за
            # файлами плівки. Повтор доробляє її в тому самому зразку, без поля `offset`.
            # Видно це лише з кадрів зсунутої частини: сама голова має ті самі імена.
            for s in spans:
                s.offset = 0
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    seq = 0
    for i, s in enumerate(spans):
        for name in s.names:
            seq += 1
            key = f"{s.label}_{s.tail(name)}"
            dst = f"{s.label}_{name}" if legacy else f"{seq:0{width}d}_{key}"
            if key in seen:
                raise JoinError(f"кадр «{key}» потрапив би в справу двічі — частини перетинаються")
            seen.add(key)
            out.append({"src": s.frames_dir / name, "dst": dst, "name": name, "piece": i})
    order = [row["dst"] for row in out]
    if legacy and order != sorted(order):
        raise JoinError("тека зібрана за старим зразком (<плівка>_<кадр>), а за іменами кадри "
                        "стали б не в порядку частин; зберіть справу заново в порожню теку")
    alien = have - set(order)
    if alien and alien <= laid:
        raise JoinError(f"справу в теці {d} вже зібрано, і частини в ній стоять інакше (напр. кадр "
                        f"«{sorted(alien)[0]}»): її прочитане лягло б удруге під новими номерами. "
                        f"Повторіть із тими самими частинами в тому самому порядку (вони в "
                        f"{JOURNAL}, поле `pieces`), а нову додавайте в кінець. "
                        f"{_rebuild_hint(d)}")
    if alien:
        raise JoinError(f"у теці {d} уже є інші кадри ({len(alien)}, напр. «{sorted(alien)[0]}») — "
                        f"збирати справу поверх чужих кадрів не можна")
    return out


def join(dest: str | Path, pieces: list[Piece], *, copy: bool = False, shifra: str = "",
         title: str = "", years: tuple[int | None, int | None] = (None, None),
         rebuild: bool = True) -> dict[str, Any]:
    """Покласти частини в теку справи. Повтор доробляє те саме.

    З `shifra` справа отримує паспорт, а прочитане плівок — прогони справи
    (`rebuild=False` — каталог справ не перебудовувати, лише стор тексту).
    """
    if not pieces:
        raise JoinError("жодної частини — нема що збирати")
    spans = _spans(pieces)
    same = _refuse_overlap(dest, spans, shifra=shifra)
    rows = _plan(dest, spans)
    _need_shifra(spans, shifra)
    d = Path(dest)
    key = ""
    voices = _VoicePlan()
    if shifra:      # далі йде зведена шифра: паспорт, нотатки й ключ — про ту саму справу
        from nyshporka.core.workspace import workspace

        shifra, key = _typed(shifra)
        root = workspace().hub
        voices = _voice_plan(d, spans, key, rows, root)
    d.mkdir(parents=True, exist_ok=True)
    remote = spans[0].remote is not None
    made = _remote_frames(d, spans, rows) if remote else _link_frames(d, rows, copy=copy)
    out: dict[str, Any] = {"dest": str(d), "frames": len(rows), "made": made,
                           "first": rows[0]["dst"], "last": rows[-1]["dst"], "remote": remote,
                           "warnings": same}
    journal = _read_json(d / JOURNAL)
    journal.update({"pieces": [{"src": str(s.piece.src), "first": s.piece.first,
                                "last": s.piece.last, "label": s.label, **_offset(s)}
                               for s in spans],
                    "frames": len(rows),
                    "order": [{"dst": r["dst"], "src": str(r["src"])} for r in rows]})
    if shifra:
        _passport(d, spans, rows, shifra=shifra, title=title, years=years, root=root)
        from nyshporka.cases import owners as OW

        # 🔴 Епоха одразу за паспортом справи (`join_from`): обрив далі не лишає
        # заяви, якої облік власників не бачить. Теку — в журнал індексу.
        OW.touch("cases join: паспорт", folders=[d])
        runs = _carry_runs(voices, d, spans, rows, key, root)
        _fs_meta(d, spans, rows)
        _seg_cache(d, spans, rows)
        out["runs"] = runs
        out["voices_skipped"] = voices.skipped
        out["voices_why"] = voices.why
        out["notes_moved"] = _move_notes(spans, rows, shifra)
        out["key"] = key
        out["retired"] = _retire(spans, runs, key)
        # Паспорти джерел (`joined_into`, `joined_parts`, `split_into`) переписано:
        # нова епоха — і прогони плівок переписуються в стор цілими, лише живими
        # сторінками.
        OW.touch("cases join", folders=[d, *(s.piece.src for s in spans)])
        _forget_caches()
        film = set(OW.touched_runs(*(s.piece.src for s in spans)))
        film |= {r for s in spans for r in s.runs}
        out["index"] = _reindex(sorted(set(runs.values()) | film), rebuild=rebuild)
        # Голос, якого в новому зведенні вже немає, лишається в журналі, поки є його тека:
        # інакше `--undo` його не прибрав би.
        was = {str(k): str(v) for k, v in (journal.get("runs") or {}).items()
               if _run_meta(str(v)).get("join_from")}
        journal.update({"shifra": shifra, "key": key, "runs": {**was, **runs}})
    _write_json(d / JOURNAL, journal)
    return out


def _retire(spans: list[_Span], runs: dict[str, str], key: str) -> list[str]:
    """Тека, що ввійшла в справу ЦІЛОЮ, справою більше не є.

    🔴 Частина справи на окремій плівці («д. 502-2» у каталозі FS) — це тека з
    власним паспортом і прогонами. Без цього кроку після збирання вона лишалась
    би в бібліотеці окремою «справою» поруч із цілою, і в Супрягу пішли б обидві
    (29.10.2026: 12 частин справ ДАОО ф.37). Так само, як `cases split` знімає
    розкладену теку: `joined_into` у паспорті ховає її з бібліотеки
    (`library.split_into`). Прогони теки позначок не мають: сторінки, які
    забрала справа (`join_from` її паспорта), ховає облік власників.
    Шматок плівки знімає теку, лише коли склейки разом забрали всі її кадри
    (`joined_parts` у паспорті плівки, `retire_if_covered`).
    """
    from nyshporka.cases import split as SPL

    done: list[str] = []
    by = sorted(runs.values())
    for s in spans:
        src = s.piece.src
        if (src / SPL.JOURNAL).exists():
            continue        # розкладена тека: її вже зняла `cases split`
        side = src / "_source.json"
        meta = _passport_json(side)
        if s.whole:
            if meta.get("joined_into") != key or meta.get("joined_runs") != s.runs:
                _write_json(side, {**meta, "joined_into": key, "joined_runs": s.runs})
            done.append(str(src))
            continue
        # 🔴 Шматок плівки. Плівка, що ВСЯ розійшлась по кількох склейках (кінець
        # однієї справи й початок наступної), лишалась у бібліотеці «справою» під
        # своїм ключем поруч зі склеєними — і її теж віддали б у пул (04.11.2026:
        # шість плівок ANRM ф.211/134, відмітку ставили руками). Тож кожна склейка
        # записує свій шматок у паспорт плівки, а коли шматки покрили всі кадри,
        # плівка знімається, як розкладена `cases split`. Решту кадрів (хвіст
        # чужої справи) оголошує `cases split <плівка> --part "-=…"`.
        pieces = [p for p in meta.get(JOINED_PARTS) or [] if p.get("key") != key]
        pieces.append({"key": key, "first": s.names[0], "last": s.names[-1],
                       "runs": by})
        pieces.sort(key=lambda p: str(p.get("first")))
        meta[JOINED_PARTS] = pieces
        _write_json(side, meta)
        if retire_if_covered(src, s.all_names, s.runs):
            done.append(str(src))
    return done


#: поле паспорта плівки: шматки, які забрали склейки (`cases join`)
JOINED_PARTS = "joined_parts"


def claimed(meta: dict[str, Any], names: list[str]) -> set[str]:
    """Кадри плівки, які забрали склейки, — за `joined_parts` паспорта.

    ⚠ Поле неповне: склейка шматка РОЗКЛАДЕНОЇ плівки в її паспорт нічого не
    пише. Повний облік — з боку справ, `cases.owners.claimed_names`."""
    out: set[str] = set()
    pos = {n: i for i, n in enumerate(names)}
    for p in meta.get(JOINED_PARTS) or []:
        a, b = pos.get(str(p.get("first"))), pos.get(str(p.get("last")))
        if a is not None and b is not None:
            out.update(names[a:b + 1])
    return out


def retire_if_covered(src: Path, names: list[str], film_runs: list[str],
                      outside: set[str] | None = None) -> bool:
    """Зняти плівку, коли кожен її кадр забрала склейка або названо «поза справами».

    Позначка та сама, що ставить `cases split`: `split_into` у паспорті ховає
    теку з бібліотеки. Прогони плівки позначок не мають — їхні сторінки, які
    забрали справи, ховає облік власників (`cases.owners`)."""
    from nyshporka.cases import owners as OW
    from nyshporka.cases import split as SPL

    side = src / "_source.json"
    meta = _passport_json(side)
    taken = claimed(meta, names) | OW.claimed_names(src, names)
    if not taken or set(names) - taken - (outside or set()):
        return False
    parts = meta.get(JOINED_PARTS) or []
    keys = list(dict.fromkeys(str(p["key"]) for p in parts))
    if meta.get("split_into") != keys or meta.get("joined_runs") != film_runs:
        meta["split_into"] = keys
        meta["split_at"] = SPL._now()
        # прогони плівки — повтор склейки бере їх звідси (`_piece_runs`)
        meta["joined_runs"] = list(film_runs)
        _write_json(side, meta)
    return True


def _typed(shifra: str) -> tuple[str, str]:
    """Шифра, яку назвала людина, → (зведена шифра, ключ справи)."""
    from nyshporka import library as L
    from nyshporka.cases import register as REG

    try:
        sh = REG.parse_shifra(shifra, typed=True)
    except REG.RegisterError as exc:
        raise JoinError(f"шифра «{shifra}»: {exc}") from None
    return sh.as_text(), str(L._mk_key(sh.repo, sh.fond, sh.spr, sh.opys) or "")


def _link_frames(d: Path, rows: list[dict[str, Any]], *, copy: bool) -> int:
    made = 0
    for row in rows:
        target = d / row["dst"]
        if target.exists():
            continue
        try:
            os.link(row["src"], target)
        except OSError as exc:
            if not copy:
                raise JoinError(f"жорстке посилання не створюється ({exc}): тека справи на іншому "
                                f"томі, ніж плівка; --copy скопіює кадри") from None
            shutil.copy2(row["src"], target)
        made += 1
    return made


def _remote_frames(d: Path, spans: list[_Span], rows: list[dict[str, Any]]) -> int:
    """Маніфест справи з кадрів у бакеті: нові імена, архіви плівок, відповідність імен."""
    from nyshporka.cloud.verify import REMOTE_FRAMES

    frames: list[dict[str, Any]] = []
    parts: list[dict[str, Any]] = []
    for i, s in enumerate(spans):
        assert s.remote is not None
        mine = {r["name"]: r["dst"] for r in rows if r["piece"] == i}
        by_name = {str(f["name"]): f for f in s.remote["frames"]}
        for name, dst in mine.items():
            frames.append({**by_name[name], "name": dst, "src": {"film": s.label, "name": name}})
        for part in s.remote["parts"]:
            got = [n for n in part["frames"] if n in mine]
            if got:
                parts.append({**{k: v for k, v in part.items() if k != "frames"},
                              "frames": [mine[n] for n in got],
                              "names_in_archive": {mine[n]: n for n in got},
                              "frames_in_archive": len(part["frames"])})
    first = spans[0].remote or {}
    data = {k: v for k, v in first.items() if k not in ("frames", "parts", "dgs", "split_from")}
    data.update(frames=frames, parts=parts, joined=True,
                films=[{"film": s.label, "first": s.piece.first, "last": s.piece.last,
                        "frames": len(s.names)} for s in spans])
    path = d / REMOTE_FRAMES
    had = _read_json(path)
    _write_json(path, data)
    return 0 if had.get("frames") == frames else len(frames)


def _passport(d: Path, spans: list[_Span], rows: list[dict[str, Any]], *, shifra: str,
              title: str, years: tuple[int | None, int | None], root: Path) -> None:
    from nyshporka.cases import register as REG

    REG.describe(d, shifra=shifra, title=title, year_from=years[0], year_to=years[1],
                 one_case=True)
    side = d / "_source.json"
    meta = _passport_json(side)
    meta["join_from"] = [{"dir": _rel(s.piece.src, root), "film": s.label, "first": s.piece.first,
                          "last": s.piece.last, "frames": len(s.names), **_offset(s)}
                         for s in spans]
    if spans[0].remote is not None:
        meta["frames_remote"] = True
        bucket = spans[0].remote.get("bucket")
        if bucket:
            meta["r2_bucket"] = bucket
        meta["r2_keys"] = sorted({str(p["key"]) for s in spans for p in (s.remote or {})["parts"]
                                  if set(p["frames"]) & set(s.names)})
    old = _passport_json(spans[0].piece.src / "_source.json")
    if old.get("fetched_from") and "fetched_from" not in meta:
        meta["fetched_from"] = old["fetched_from"]
    if old.get("private") and "private" not in meta:
        # 🔒 частина приватної плівки лишається приватною
        meta["private"] = old["private"]
    _write_json(side, meta)


def _offset(s: _Span) -> dict[str, int]:
    """Зсув частини для паспорта: за ним облік власників знаходить файл за іменем кадру."""
    return {"offset": s.offset} if s.offset else {}


def _rel(p: Path, root: Path) -> str:
    try:
        return str(Path(os.path.abspath(p)).relative_to(Path(os.path.abspath(root)))).replace("\\", "/")
    except ValueError:
        return str(p)


def _voices(runs: list[str], base: str = "") -> dict[str, str]:
    """Суфікс голосу відносно базового прогону → прогін: «» — сам базовий."""
    if not runs:
        return {}
    base = base or min(runs, key=len)
    return {r[len(base):]: r for r in runs if r.startswith(base)}


def _run_meta(run: str) -> dict[str, Any]:
    from nyshporka import htr_store as S
    from nyshporka.cloud.verify import META_NAME

    return _read_json(S.htr_root() / run / META_NAME)


def _family_of(model: Any) -> str:
    """Чий це голос (`pysar`, `diak`, `skryba`…) за іменем моделі; невідомо — «?».

    Клітинки бланка й письмо боком — додаток того самого читача: `pysar+cells`."""
    from nyshporka.cases.owners import families_of
    from nyshporka.search.textops import OWN_CUT

    head, _, last = str(model or "").rpartition("+")
    if head and last.strip() in OWN_CUT:
        return f"{_family_of(head)}+{last.strip()}"
    return next(iter(families_of(str(model or ""))))


def _family(run: str) -> str:
    return _family_of(_run_meta(run).get("model"))


@dataclass
class _Voice:
    """Один голос справи. `suf` — суфікс його прогону (`None` — ім'я без спільного початку);
    `pinned` — з чого його вже зібрано: частина → прогін."""
    suf: str | None
    family: str
    runs: list[str] = field(default_factory=list)
    pinned: dict[int, str] = field(default_factory=dict)


def _pair_voices(parts: list[list[str]], known: list[_Voice] | None = None,
                 framed: Callable[[int, str], bool] | None = None,
                 ) -> tuple[dict[str, list[str]], list[str]]:
    """(суфікс голосу → його прогін у кожній частині, прогони без пари).

    Пара — той самий читач (родина моделі). Ім'я прогону цього не доводить: основним прогоном
    однієї частини буває Писар, а іншої — Дяк, і сторінки двох читачів лягали в один прогін під
    іменем першого (ДАСО 1191-4-55, PR #97, 28.12.2026). Різні версії однієї моделі — той самий
    голос. Порядок вибору в частині:

    1. прогін, з якого цей голос уже зібрано (`known`), — повтор джерел не міняє;
    2. той самий читач і той самий суфікс;
    3. той самий читач: та сама лінія моделі, новіша версія, коротше ім'я;
    4. модель невідома з котрогось боку — лише за тим самим суфіксом.

    Основного прогону немає в усіх частинах — ним стає інший спільний голос, але не в справі,
    яку вже зібрано: там основний уже є, і під його ім'я чужого читача не кладуть."""
    from nyshporka.cases.owners import voice_of

    everything = {r for runs in parts for r in runs}
    if not parts or not all(parts):
        return {}, sorted(everything)
    known = known or []
    framed = framed or (lambda i, run: False)
    fam = {r: _family(r) for r in everything}
    ver = {r: voice_of(str(_run_meta(r).get("model") or "")) for r in everything}
    main = next((v for v in known if v.suf == ""), None)
    voices = list(known)

    def rank(v: _Voice, run: str) -> tuple[Any, ...]:
        line, num = ver[run]
        same = bool(v.runs) and ver[v.runs[-1]][0] == line
        return same, (-1 if num is None else num) if same or not v.runs else -1, -len(run), run

    for n, runs in enumerate(parts):
        pin = main.pinned.get(n, "") if main else ""
        named, free = _voices(runs, pin if pin in runs else ""), set(runs)

        def take(v: _Voice, run: str | None, free: set[str] = free, n: int = n) -> None:
            if run is not None and run in free and len(v.runs) == n:
                v.runs.append(run)
                free.discard(run)
                v.family = fam[run] if v.family == "?" else v.family

        for v in voices:
            run = v.pinned.get(n)
            if run in fam and (fam[run] == v.family or "?" in (fam[run], v.family)):
                take(v, run)
        for v in voices:
            run = named.get(v.suf) if v.suf is not None else None
            if run and fam[run] == v.family != "?":
                take(v, run)
        for v in voices:
            same = [r for r in free if fam[r] == v.family != "?"]
            take(v, max((rank(v, r) for r in same), default=(None,))[-1])
        for v in voices:
            run = named.get(v.suf) if v.suf is not None else None
            if run and "?" in (v.family, fam[run]):
                take(v, run)
        if n == 0:
            sufs = {v.suf for v in voices}
            back = {r: suf for suf, r in named.items() if suf not in sufs}
            for r in sorted(free, key=lambda r: (r not in back, len(back.get(r) or ""), r)):
                voices.append(_Voice(back.get(r), fam[r], [r]))

    whole = [v for v in voices if len(v.runs) == len(parts)]
    base = next((v for v in whole if v.suf == ""), None)
    if main is None:
        # Клітинки й письмо боком — не читання справи: основними вони не стають.
        own = [v for v in whole if "+" not in v.family]
        if not own:
            return {}, sorted(everything)

        def with_frames(v: _Voice) -> bool:
            """Чи матиме справа рамки рядків усюди, де їх має бодай один прогін частини."""
            return all(any(r == v.runs[i] or fam[r] == v.family for r in have)
                       for i, runs in enumerate(parts) if (have := [r for r in runs if framed(i, r)]))

        best = max(own, key=lambda v: (with_frames(v), v.suf == ""))
        if best is not base:
            if base is not None:        # спільний, але без рамок — побічний, під іменем моделі
                line, num = ver[base.runs[0]]
                name = f"-{line}" + ("" if num is None else f"_v{num}")
                ok = re.fullmatch(r"[\w.-]+", name) and name not in {v.suf for v in whole}
                base.suf = name if ok else None      # модель невідома — голос лише в переліку
            best.suf, base = "", best
    if base is not None:
        # Рамки рядків справі дає основний прогін: є вони в іншого прогону того самого читача —
        # беремо його, а голос, якому він дістався, бере натомість цей.
        for i, run in enumerate(base.runs):
            if framed(i, run) or base.pinned.get(i) == run:
                continue
            locked = {v.pinned.get(i) for v in whole}
            better = [r for r in parts[i] if framed(i, r) and fam[r] == base.family != "?"
                      and r not in locked]
            if better:
                got = max(better, key=lambda r: rank(base, r))
                for v in whole:
                    if v is not base and v.runs[i] == got:
                        v.runs[i] = run
                base.runs[i] = got
    used = {r for v in whole if v.suf is not None for r in v.runs}
    return {v.suf: v.runs for v in whole if v.suf is not None}, sorted(everything - used)


def _mixed(run: str) -> str:
    """Прогін справи, у якому змішано двох читачів: з чого його зібрано. Порожньо — ні."""
    meta = _run_meta(run)
    src = [(str(j.get("run") or ""), str(j.get("model") or ""))
           for j in meta.get("join_from") or [] if isinstance(j, dict)]
    src = [(r, m or str(_run_meta(r).get("model") or "")) for r, m in src]
    if src and not src[0][1]:
        src[0] = (src[0][0], str(meta.get("model") or ""))    # мета зведеного — з першої частини
    if len({_family_of(m) for _, m in src} - {"?"}) < 2:
        return ""
    return ", ".join(f"{r} ({m or 'модель невідома'})" for r, m in src)


def _has_geometry(run: str, names: list[str]) -> bool:
    from nyshporka import htr_store as S

    d = S.htr_root() / run
    return any((d / f"{Path(n).stem}{suf}").is_file() for n in names for suf in HL.GEOMETRY_SUFFIXES)


def _need_shifra(spans: list[_Span], shifra: str) -> None:
    if any(s.runs for s in spans) and not shifra:
        raise JoinError("плівки вже прочитано: щоб текст переїхав у справу, назвіть її шифру "
                        "(--shifra «ЦДІАК 127-1012-535»); без неї прогону нема до якої справи лягти")


@dataclass
class _VoicePlan:
    """Що стане прогонами справи — вирішене до першого запису на диск."""
    runs: dict[str, tuple[str, list[tuple[int, str]]]] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)
    why: dict[str, str] = field(default_factory=dict)     # прогін → чому його не зведено


def _was_from(target: str, spans: list[_Span], root: Path) -> dict[int, str]:
    """З яких прогонів уже зібрано `target`: частина → прогін."""
    old = {(str(j.get("dir")), str(j.get("first")), str(j.get("last"))): str(j.get("run") or "")
           for j in _run_meta(target).get("join_from") or [] if isinstance(j, dict)}
    out = {i: old.get((_rel(s.piece.src, root), s.piece.first, s.piece.last), "")
           for i, s in enumerate(spans)}
    return {i: r for i, r in out.items() if r}


#: Скільки сторінок частини звіряти: чужий текст видно з вибірки, а справа буває на тисячі.
_SAMPLE = 60


def _strangers(target: str, src: list[tuple[int, str]], was: dict[int, str],
               rows: list[dict[str, Any]]) -> list[str]:
    """Прогони, чий текст не той, що вже лежить у `target` на сторінках їхньої частини.

    Імена тут не доказ: прогін могли перечитати під тим самим іменем, а зведений — лишитись від
    знятої склейки. Той самий прогін тієї самої моделі — своє, скільки б сторінок людина не
    виправила. Стара склейка моделі не записала — чуже, коли збігається менше однієї сторінки з
    десяти; прогін чи модель інші — менше половини."""
    from nyshporka import htr_store as S

    d = S.htr_root() / target
    out: list[str] = []
    if not d.is_dir():
        return out
    named = {str(j.get("run")): str(j.get("model") or "")
             for j in _run_meta(target).get("join_from") or [] if isinstance(j, dict)}
    for i, run in src:
        before, now = named.get(run) or "", str(_run_meta(run).get("model") or "")
        known = was.get(i) == run
        if known and now and before == now:
            continue
        seen = same = 0
        its = [r for r in rows if r["piece"] == i]
        for r in its[::max(1, len(its) // _SAMPLE)]:
            f = d / f"{Path(r['dst']).stem}.txt"
            if not f.is_file() or not (text := f.read_bytes().strip()):
                continue
            g = S.htr_root() / run / f"{Path(r['name']).stem}.txt"
            if not g.is_file() and was.get(i) == run:
                continue
            seen += 1
            same += g.is_file() and g.read_bytes().strip() == text
        if same * (10 if known and not (before and now) else 2) < seen:
            out.append(run)
    return out


def _other_pages(target: str, rows: list[dict[str, Any]]) -> str:
    """Сторінка прогону `target`, якої в цьому складі справи немає. Прогін, що пережив зняту
    склейку, тримається старих номерів: зібрати справу в іншому порядку — і кожна сторінка
    лягла б у нього вдруге."""
    from nyshporka import htr_store as S

    ours = {Path(r["dst"]).stem for r in rows}
    return min((f.stem for f in (S.htr_root() / target).glob("*.txt")
                if not f.name.startswith("_") and f.stem not in ours), default="")


def _all_copies(d: Path) -> bool:
    """Чи кожен прогін зібраної справи — дослівна копія прогонів плівок."""
    from nyshporka import htr_store as S

    journal = _read_json(d / JOURNAL)
    rows = _undo_rows(journal)
    have = [r for r in map(str, (journal.get("runs") or {}).values()) if (S.htr_root() / r).is_dir()]
    return all(_carried_is_copy(S.htr_root() / r, _run_meta(r), rows) for r in have)


def _way_out(d: Path) -> str:
    """Що радити, коли в зібраній справі не той текст. Порада ніколи не веде до втрати:
    знімати склейку — лише коли кожен її прогін є дослівною копією прогонів плівок."""
    if _all_copies(d):
        return f"Спершу зніміть склейку — nysh cases join {d} --undo, тоді зберіть знову"
    return (f"Текст справи лишається як є, і склейки не знімайте: у ній є сторінки, яких прогони "
            f"плівок уже не мають (їх правили або прогін прибрано). Щоб виправити, прочитайте "
            f"справу наново однією моделлю в нову теку — nysh read {d} --out <нова тека>")


def _rebuild_hint(d: Path) -> str:
    """Як скласти справу інакше. Знімати склейку радимо, лише коли її текст є в прогонах плівок."""
    if _all_copies(d):
        return f"Скласти інакше: nysh cases join {d} --undo, тоді зберіть знову"
    return ("Текст справи лишається як є, і склейки не знімайте: у ній є сторінки, яких прогони "
            "плівок уже не мають")


def _leftover(target: str) -> str:
    from nyshporka import htr_store as S

    return (f"Винесіть теку {S.htr_root() / target} з reports/htr в інше місце, не стираючи (у ній "
            f"може бути єдиний текст чи правки), і зберіть знову")


def _voice_plan(d: Path, spans: list[_Span], key: str, rows: list[dict[str, Any]],
                root: Path) -> _VoicePlan:
    """Голоси справи й імена їхніх прогонів. Відмова — тут, поки теки справи ще не чіпали.

    Побічний голос збирання не спиняє: не зводиться — лишається як є й названий у `skipped`."""
    from nyshporka import htr_store as S
    from nyshporka.htr.runname import run_name

    if not any(s.runs for s in spans):
        return _VoicePlan()
    known = {str(k): str(v) for k, v in (_read_json(d / JOURNAL).get("runs") or {}).items()}
    for run in known.values():
        its = _was_from(run, spans, root)
        unsaid = any(not j.get("model") for j in _run_meta(run).get("join_from") or [])
        # Стара склейка моделі не записала, а плівку відтоді перечитано під тим самим іменем:
        # нинішня модель прогону про текст справи не каже нічого.
        if (made := _mixed(run)) and not (
                unsaid and _strangers(run, sorted(its.items()), its, rows)):
            raise JoinError(f"у справі змішано двох читачів: прогін «{run}» зібрано з {made}. "
                            f"{_way_out(d)}")
    was = {suf: _was_from(run, spans, root) for suf, run in known.items()}
    seeds = [_Voice(suf, _family(run), pinned=was[suf])
             for suf, run in sorted(known.items()) if was[suf]]

    def pair() -> tuple[dict[str, list[str]], list[str]]:
        # Журнал розбивки й паспорт плівки називають і прогони, яких на диску вже немає.
        return _pair_voices([[r for r in s.runs if (S.htr_root() / r).is_dir()] for s in spans],
                            [_Voice(v.suf, v.family, pinned=v.pinned) for v in seeds],
                            lambda i, run: _has_geometry(run, spans[i].names))

    pairs, skipped = pair()
    if "" not in pairs:
        gone = [r for r in was.get("", {}).values() if not (S.htr_root() / r).is_dir()]
        if gone:
            raise JoinError(f"прогону «{gone[0]}» на диску вже немає (його прибрано після "
                            f"збирання), тож зводити нема з чого. Текст справи лишається як є; "
                            f"склейки не знімайте: у ній може бути єдиний текст цих сторінок")
        seen = "; ".join(
            f"{s.piece.src.name} — " + (", ".join(
                f"{r} ({_run_meta(r).get('model') or 'модель невідома'})"
                for r in s.runs) or "не прочитано")
            for s in spans)
        raise JoinError(f"у частинах немає спільного прогону — текст не зводиться: {seen}. "
                        + ("Справу вже зібрано раніше, її текст лишається як є; щоб додати нову "
                           "частину, дочитайте її тією ж моделлю, що й решту" if known else
                           "Дочитайте частину тією ж моделлю, що й решту, і повторіть"))
    base = known.get("") or run_name(d, key)
    out = _VoicePlan(skipped=skipped)
    for suf in sorted(pairs):
        target, src = known.get(suf) or base + suf, list(enumerate(pairs[suf]))
        old = _run_meta(target)
        why = ""
        if old and not old.get("join_from"):
            why = (f"прогін «{target}» уже існує й не походить зі збирання — текст справи ліг би "
                   f"поверх чужого")
        elif bad := next((r for r in pairs[suf] if _mixed(r)), ""):
            why = (f"частину саму зібрано з двох читачів: прогін «{bad}» — з {_mixed(bad)}. Спершу "
                   f"виправте її")
        elif suf not in was and old and (made := _mixed(target) or (
                str(old.get("model")) if len({_family_of(old.get("model")), _family(pairs[suf][0])}
                                             - {"?"}) > 1 else "")):
            why = (f"прогін «{target}» лишився від знятої склейки, і в ньому інший читач: {made}. "
                   f"{_leftover(target)}")
        elif bad := _other_pages(target, rows):
            why = (f"у прогоні «{target}» є сторінка «{bad}», якої в цій справі немає: його зібрано "
                   f"з інших частин або в іншому порядку. {_leftover(target)}")
        elif bad := next(iter(_strangers(target, src, _was_from(target, spans, root), rows)), ""):
            why = (f"у прогоні «{target}» лежить не той текст, що нині в «{bad}»: прогін плівки "
                   f"відтоді перечитано чи замінено. {_leftover(target)}")
        if why and not suf:
            raise JoinError(why)
        if why:
            out.skipped = sorted({*out.skipped, *pairs[suf]})
            out.why.update({r: why for r in pairs[suf]})
            continue
        out.runs[suf] = (target, src)
    for i, run in out.runs[""][1]:
        sp = spans[i]
        if was.get("", {}).get(i) == run or _voices(sp.runs).get("") == run:
            continue
        inshi = [r for r in sp.runs if r != run and _has_geometry(r, sp.names)]
        if inshi and not _has_geometry(run, sp.names):
            raise JoinError(f"спільний голос частин — {_run_meta(run).get('model')}, але в "
                            f"{sp.piece.src.name} рамки рядків має лише «{inshi[0]}» "
                            f"({_run_meta(inshi[0]).get('model')}): вирізок у справі не було б. "
                            f"Дочитайте решту частин моделлю {_run_meta(inshi[0]).get('model')} "
                            f"або цю — спільною моделлю окремим прогоном, і повторіть")
    return out


def _carry_runs(voices: _VoicePlan, d: Path, spans: list[_Span], rows: list[dict[str, Any]],
                key: str, root: Path) -> dict[str, str]:
    """Кожен голос, що є в УСІХ частинах, — прогін справи (суфікс → прогін)."""
    for suf, (target, src) in voices.runs.items():
        _carry_run(target, src, d, spans, rows, key, root, main=not suf)
    return {suf: target for suf, (target, _) in voices.runs.items()}


def _carry_run(target: str, src: list[tuple[int, str]], d: Path, spans: list[_Span],
               rows: list[dict[str, Any]], key: str, root: Path, *, main: bool) -> None:
    from nyshporka import htr_store as S
    from nyshporka.cases.split import _RUN_AGGREGATES
    from nyshporka.cases.split import _now as now_iso
    from nyshporka.cloud.verify import META_NAME, QUARANTINE_NAME

    dst = S.htr_root() / target
    dst.mkdir(parents=True, exist_ok=True)
    first = _run_meta(src[0][1])
    new = {k: v for k, v in first.items() if k not in _RUN_AGGREGATES and k != "split_from"}
    pages: dict[str, Any] = {}
    lists: dict[str, list[str]] = {"failed": [], "quarantined": []}
    held: dict[str, Any] = {}
    done_flags: list[Any] = []
    for i, run in src:
        sdir = S.htr_root() / run
        meta = _read_json(sdir / META_NAME)
        done_flags.append(meta.get("done"))
        ren = {r["name"]: r["dst"] for r in rows if r["piece"] == i}
        for name, dname in ren.items():
            stem, dstem = Path(name).stem, Path(dname).stem
            for suffix in _PAGE_FILES:
                f = sdir / f"{stem}{suffix}"
                g = dst / f"{dstem}{suffix}"
                # Порожню сторінку, яку в плівці відтоді дочитано, заповнюємо.
                if f.is_file() and (not g.exists() or (not g.stat().st_size and f.stat().st_size)):
                    shutil.copy2(f, g)
        for k, v in (meta.get("pages") or {}).items():
            if k in ren:
                pages[ren[k]] = v
        for lk in lists:
            lists[lk] += [ren[n] for n in meta.get(lk) or [] if n in ren]
        quar = _read_json(sdir / QUARANTINE_NAME).get("pages")
        if isinstance(quar, dict):
            held.update({ren[k]: v for k, v in quar.items() if k in ren})
    names = [r["dst"] for r in rows]
    rel_style = not Path(str(first.get("case_dir") or "")).is_absolute()
    new.update(case_dir=_rel(d, root) if rel_style else str(Path(os.path.abspath(d))),
               case_key=key, frames_total=len(names), pages=pages,
               join_from=[{"run": run, "dir": _rel(spans[i].piece.src, root),
                           "first": spans[i].piece.first, "last": spans[i].piece.last,
                           "model": str(_run_meta(run).get("model") or "")}
                          for i, run in src],
               joined_at=now_iso())
    # 🔴 Чужа хоч одна частина — чужий і зведений прогін: інакше текст, узятий із Супряги,
    # поїхав би назад під іменем того, хто збирав.
    if not first.get("shared"):
        for _, run in src:
            meta = _run_meta(run)
            if who := S.shared_of(meta):
                new["shared"] = {"from": who, "shifra": str(meta["shared"].get("shifra") or "")}
                break
    for lk, vals in lists.items():
        if isinstance(first.get(lk), list) or vals:
            new[lk] = vals
    # У побічних теках голосів `done` — число сторінок, у головній — «дочитано». Основний
    # прогін справи буває зведений з головного однієї частини й побічного іншої.
    flags = [x for x in done_flags if isinstance(x, bool)]
    if main or len(flags) == len(done_flags):
        counts = [x for x in done_flags if not isinstance(x, bool)]
        new["done"] = (all(n in pages for n in names) and all(flags)
                       and all(isinstance(x, int) for x in counts))
    else:
        new["done"] = len(pages)
    _write_json(dst / META_NAME, new)
    if held:
        _write_json(dst / QUARANTINE_NAME, {"version": 1, "pages": held})


def _fs_meta(d: Path, spans: list[_Span], rows: list[dict[str, Any]]) -> None:
    """Ідентифікатори кадрів FamilySearch — під новими іменами."""
    from nyshporka.share import align

    out = _read_json(d / align.FS_META)
    for i, s in enumerate(spans):
        raw = _read_json(s.frames_dir / align.FS_META) or _read_json(s.piece.src / align.FS_META)
        for r in rows:
            if r["piece"] != i:
                continue
            stem, dstem = Path(r["name"]).stem, Path(r["dst"]).stem
            if r["name"] in raw:
                out[r["dst"]] = raw[r["name"]]
            elif stem in raw:
                out[dstem] = raw[stem]
    if out:
        _write_json(d / align.FS_META, out)


def _seg_cache(d: Path, spans: list[_Span], rows: list[dict[str, Any]]) -> None:
    """Готова сегментація — під новий шлях і нові імена."""
    from nyshporka.core.workspace import workspace
    from nyshporka.htr.run import seg_cache_dir

    derived = workspace().derived
    dst = seg_cache_dir(d, derived)
    for i, s in enumerate(spans):
        src = seg_cache_dir(s.frames_dir, derived)
        if not src.is_dir():
            continue
        for r in rows:
            if r["piece"] != i:
                continue
            stem, dstem = Path(r["name"]).stem, Path(r["dst"]).stem
            for f in src.glob(f"{glob.escape(stem)}.o*"):
                target = dst / (dstem + f.name[len(stem):])
                if target.exists():
                    continue
                dst.mkdir(parents=True, exist_ok=True)
                try:
                    os.link(f, target)
                except OSError:
                    shutil.copy2(f, target)


def _move_notes(spans: list[_Span], rows: list[dict[str, Any]], shifra: str) -> int:
    """Нотатки сховища сторінок — зі справ плівок у справу, під новими іменами."""
    from nyshporka.cases import split as SPL
    from nyshporka.cases.chain import sidecar_of
    from nyshporka.pagestore import store as PS

    dst = SPL._pagestore_ref(shifra)
    if dst is None:
        return 0
    moved = 0
    for i, s in enumerate(spans):
        _, meta = sidecar_of(s.piece.src)
        old_key = SPL._old_key(s.piece.src, meta)
        src = SPL._pagestore_ref(old_key) if old_key else None
        if src is None:
            continue
        ren = {r["name"]: r["dst"] for r in rows if r["piece"] == i}
        moved += PS.move_pages(src, dst, list(ren), rename=ren)["pages"]
    return moved


def _forget_caches() -> None:
    from nyshporka.cases import split as SPL

    SPL._forget_caches()


def _reindex(runs: list[str], *, rebuild: bool) -> dict[str, Any]:
    """Каталог справ і стор тексту: нова справа — пошуку, як після розбивки."""
    from nyshporka.cases import split as SPL

    SPL._forget_caches()
    out: dict[str, Any] = {"catalog": False, "store": 0, "notes": []}
    SPL._catalog(rebuild, out)
    if runs:
        SPL.sync_store([], runs, out)
    return out


# ── зняти ────────────────────────────────────────────────────────────────────
# Склейка, що взяла не ті кадри (10.11.2026, ANRM: десять справ узяли наступну
# плівку цілою, а справі на ній належав лише перший пункт — решта 73 справи
# пішли б у пул під чужою шифрою). Перезібрати поверх не можна (`alien`), а
# руками знімати позначки в паспортах і прогонах — помилятись. Тож `undo`
# прибирає рівно те, що зробила склейка, і повертає частинам їхній стан.


def _here(p: str | Path) -> Path:
    """Шлях частини з журналу: відносний — від робочої теки або від кореня простору."""
    from nyshporka.core.workspace import workspace

    q = Path(p)
    if q.is_absolute() or q.exists():
        return q
    return workspace().hub / q


def _norm(p: Path) -> str:
    return os.path.normcase(os.path.abspath(p))


def _undo_rows(journal: dict[str, Any]) -> list[list[tuple[str, str]]]:
    """Кадри кожної частини з журналу: [(ім'я в справі, ім'я в плівці)] за порядком частин."""
    pieces = journal.get("pieces") or []
    dirs = [_norm(_here(str(p.get("src") or ""))) for p in pieces]
    cur = -1
    out: list[list[tuple[str, str]]] = [[] for _ in pieces]
    for row in journal.get("order") or []:
        src = _here(str(row.get("src") or ""))
        home = {_norm(src.parent)}
        if src.parent.name == "pages":
            home.add(_norm(src.parent.parent))      # кадри в підтеці справи
        # Одна плівка буває двома частинами поспіль: другу починає її перший кадр.
        if cur + 1 < len(pieces) and dirs[cur + 1] in home and (
                cur < 0 or dirs[cur] not in home or src.name == str(pieces[cur + 1].get("first"))):
            cur += 1
        if cur >= 0 and dirs[cur] in home:
            out[cur].append((str(row.get("dst")), src.name))
    return out


def _carried_is_copy(run_dir: Path, meta: dict[str, Any],
                     rows: list[list[tuple[str, str]]]) -> bool:
    """Чи прогін справи досі дослівна вибірка з прогонів частин — тоді його можна прибрати."""
    import filecmp

    from nyshporka import htr_store as S

    src_runs = [str(j.get("run") or "") for j in meta.get("join_from") or []]
    back: dict[str, tuple[int, str]] = {}
    for i, piece in enumerate(rows):
        for dst, name in piece:
            back[Path(dst).stem] = (i, Path(name).stem)
    for f in run_dir.iterdir():
        if f.name.startswith("_") or f.is_dir():
            continue
        stem = f.name.split(".", 1)[0]
        if stem not in back:
            return False
        i, src_stem = back[stem]
        if i >= len(src_runs) or not src_runs[i]:
            return False
        src = S.htr_root() / src_runs[i] / (src_stem + f.name[len(stem):])
        try:
            if not filecmp.cmp(src, f, shallow=False):
                return False
        except OSError:
            return False
    return True


def _unsupersede(runs: list[str], ours: set[str]) -> list[str]:
    """Зняти застаріле «заміщено» (склейки до обліку власників), якщо заміщували
    прогони цієї склейки: інакше зняття склейки лишило б текст плівки схованим."""
    from nyshporka import htr_store as S
    from nyshporka.cloud.verify import META_NAME

    back: list[str] = []
    for run in runs:
        f = S.htr_root() / str(run) / META_NAME
        m = _read_json(f)
        sup = m.get("superseded")
        if isinstance(sup, dict) and set(map(str, sup.get("by") or [])) & ours:
            m.pop("superseded")
            _write_json(f, m)
            back.append(str(run))
    return back


def _undo(dest: str | Path, *, write: bool, rebuild: bool = True) -> dict[str, Any]:
    from nyshporka import htr_store as S
    from nyshporka.cases import split as SPL
    from nyshporka.cases.chain import sidecar_of
    from nyshporka.cloud.verify import META_NAME, REMOTE_FRAMES
    from nyshporka.core.workspace import workspace
    from nyshporka.share import align

    d = Path(dest)
    journal = _read_json(d / JOURNAL)
    if not journal.get("pieces"):
        raise JoinError(f"склейки в теці немає (файла {JOURNAL} не знайдено): {d}")
    key = str(journal.get("key") or "")
    runs = {str(k): str(v) for k, v in (journal.get("runs") or {}).items()}
    ours = set(runs.values())
    rows = _undo_rows(journal)
    pieces = [_here(str(p.get("src") or "")) for p in journal["pieces"]]
    kept: list[str] = []
    # паспорти частин — до першого кроку: побитий зупиняє зняття, а не лишає його навпіл
    for src in pieces:
        _passport_json(src / "_source.json")

    # 1. прогони справи — лише дослівні копії прогонів частин
    gone: list[str] = []
    for target in sorted(ours):
        run_dir = S.htr_root() / target
        if not run_dir.is_dir():
            continue
        meta = _read_json(run_dir / META_NAME)
        if not meta.get("join_from"):
            kept.append(f"прогін {target}: не зі склейки — лишаю")
            continue
        if not _carried_is_copy(run_dir, meta, rows):
            kept.append(f"прогін {target}: змінено після склейки — лишаю")
            continue
        gone.append(target)
        if write:
            shutil.rmtree(run_dir)

    # 2. позначки частин і заміщення їхніх прогонів
    restored: list[str] = []
    pieces_out: list[dict[str, Any]] = []
    for src in pieces:
        side = src / "_source.json"
        meta = _passport_json(side)
        did: list[str] = []
        film_runs: list[str] = []
        if key and meta.get("joined_into") == key:
            film_runs = [str(r) for r in meta.get("joined_runs") or []]
            meta.pop("joined_into", None)
            meta.pop("joined_runs", None)
            did.append("joined_into")
        parts = meta.get(JOINED_PARTS) or []
        if key and any(p.get("key") == key for p in parts):
            rest = [p for p in parts if p.get("key") != key]
            if meta.get("split_into") is not None and not (src / SPL.JOURNAL).exists():
                # плівку зняла сама склейка (`retire_if_covered`) — тепер покрита не вся
                film_runs = [str(r) for r in meta.get("joined_runs") or []]
                for k in ("split_into", "split_at", "joined_runs"):
                    meta.pop(k, None)
                did.append("split_into")
            if rest:
                meta[JOINED_PARTS] = rest
            else:
                meta.pop(JOINED_PARTS, None)
            did.append(JOINED_PARTS)
        if write and did:
            _write_json(side, meta)
        if film_runs:
            if write:
                _unsupersede(film_runs, ours)
            # Заяву знято — сторінки цих прогонів плівки знову живі.
            restored += film_runs
        pieces_out.append({"dir": str(src), "marks": did})

    # 3. нотатки сховища сторінок — назад у справи частин, під іменами плівок
    moved = 0
    shifra = str(journal.get("shifra") or "")
    dst_ref = SPL._pagestore_ref(shifra) if shifra else None
    if write and dst_ref is not None:
        from nyshporka.pagestore import store as PS

        for src, piece in zip(pieces, rows, strict=False):
            _, smeta = sidecar_of(src)
            old_key = SPL._old_key(src, smeta)
            src_ref = SPL._pagestore_ref(old_key) if old_key else None
            if src_ref is None or not piece:
                continue
            rev = dict(piece)
            moved += PS.move_pages(dst_ref, src_ref, list(rev), rename=rev)["pages"]

    # 4. тека справи: лише те, що поклала склейка
    removed: list[str] = []
    if d.is_dir():
        own = {JOURNAL, align.FS_META}
        if _read_json(d / REMOTE_FRAMES).get("joined"):
            own.add(REMOTE_FRAMES)
        if _read_json(d / "_source.json").get("join_from"):
            own.add("_source.json")
        frame_src = {str(r.get("dst")): _here(str(r.get("src") or ""))
                     for r in journal.get("order") or []}
        for f in sorted(d.iterdir()):
            if f.is_dir():
                continue
            if f.name in own or (f.name in frame_src and SPL._same(frame_src[f.name], f)):
                removed.append(f.name)
                if write:
                    f.unlink()
        if write:
            from nyshporka.htr.run import seg_cache_dir

            seg = seg_cache_dir(d, workspace().derived)
            stems = {Path(x).stem for x in frame_src}
            if seg.is_dir():
                for f in seg.iterdir():
                    if f.is_file() and f.name.split(".", 1)[0] in stems:
                        f.unlink()
                with contextlib.suppress(OSError):
                    seg.rmdir()
            with contextlib.suppress(OSError):
                d.rmdir()
            if d.is_dir():
                kept.append(f"тека {d}: у ній лишились файли не зі склейки")

    out: dict[str, Any] = {"dest": str(d), "key": key, "dry_run": not write,
                           "runs_removed": gone, "runs_restored": sorted(set(restored)),
                           "pieces": pieces_out, "files_removed": len(removed),
                           "notes_moved": moved, "kept": kept}
    if write:
        from nyshporka.cases import owners as OW

        # Заяви справи зникли — сторінки плівок знову живі: нова епоха, і стор
        # переписує прогони плівок цілими.
        OW.touch("cases join --undo", folders=[d, *pieces])
        SPL._forget_caches()
        index: dict[str, Any] = {"catalog": False, "store": 0, "notes": []}
        SPL._catalog(rebuild, index)
        fresh = set(restored) | set(OW.touched_runs(*pieces))
        SPL.sync_store(list(gone), sorted(fresh - set(gone)), index)
        out["notes"] = index["notes"]
    return out


def undo_plan(dest: str | Path) -> dict[str, Any]:
    """Що зняла б `undo`, — нічого не чіпаючи (`--undo --dry-run`)."""
    return _undo(dest, write=False)


def undo(dest: str | Path, *, rebuild: bool = True) -> dict[str, Any]:
    """Зняти склейку: прибрати лише те, що вона створила, і повернути частинам їхній стан.

    Прогони справи йдуть лише тоді, коли вони досі дослівні копії прогонів
    частин; змінене після склейки лишається з поясненням у `kept`."""
    return _undo(dest, write=True, rebuild=rebuild)
