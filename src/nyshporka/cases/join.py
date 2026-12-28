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

    Розкладену плівку — з журналу розбивки: саме там названо прогони, чий
    текст шматків лишився поза справами (`-`). Інакше — усі прогони теки,
    зокрема ті, чиї сторінки забрали справи (`all_runs`).
    """
    from nyshporka import htr_store as S
    from nyshporka.cases import split as SPL
    from nyshporka.cloud.verify import own_voice_dirs

    journal = _read_json(src / SPL.JOURNAL)
    if journal.get("runs"):
        return sorted(str(r) for r in journal["runs"])
    # Тека, що ввійшла в справу цілою: повтор бере її прогони з паспорта.
    joined = _read_json(src / "_source.json").get("joined_runs")
    if isinstance(joined, list) and joined:
        return sorted(str(r) for r in joined)
    by_dir = S.runs_by_case_dir(all_runs=True)
    mains = {str(r.get("name") or "") for key in SPL._dir_keys(frames_dir, src)
             for r in by_dir.get(key) or []} - {""}
    runs = set(mains)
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
    if shifra:
        _voice_plan(Path(dest), spans, _typed(shifra)[1])
    return _plan(dest, spans)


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
    if d.is_dir():
        have = {p.name for p in align.frames_sorted(align._frames_dir(d) or d)}
        have |= {str(f.get("name")) for f in _read_json(d / REMOTE_FRAMES).get("frames") or []}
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
        voices = _voice_plan(d, spans, key)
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


def _voices(runs: list[str]) -> dict[str, str]:
    """Суфікс голосу відносно базового прогону → прогін: «» — сам базовий."""
    if not runs:
        return {}
    base = min(runs, key=len)
    return {r[len(base):]: r for r in runs if r.startswith(base)}


def _run_meta(run: str) -> dict[str, Any]:
    from nyshporka import htr_store as S
    from nyshporka.cloud.verify import META_NAME

    return _read_json(S.htr_root() / run / META_NAME)


def _family_of(model: Any) -> str:
    """Чий це голос (`pysar`, `diak`, `skryba`…) за іменем моделі; невідомо — «?»."""
    from nyshporka.cases.owners import families_of

    return next(iter(families_of(str(model or ""))))


def _family(run: str) -> str:
    return _family_of(_run_meta(run).get("model"))


def _version(run: str) -> int:
    from nyshporka.cases.owners import voice_of

    got = voice_of(str(_run_meta(run).get("model") or ""))[1]
    return -1 if got is None else got


@dataclass
class _Voice:
    """Один голос справи: суфікс у першій частині (`None` — ім'я без спільного початку)."""
    suf: str | None
    family: str
    runs: list[str]


def _pair_voices(parts: list[list[str]]) -> tuple[dict[str, list[str]], list[str]]:
    """(суфікс голосу → його прогін у кожній частині, прогони без пари).

    Пара — та сама родина моделі; суфікс лише каже, котрий із двох прогонів однієї родини
    брати. Сам він нічого не доводить: основним прогоном однієї частини буває Писар, а іншої —
    Дяк, і сторінки двох читачів лягали в один прогін під іменем першого (ДАСО 1191-4-55,
    PR #97, 28.12.2026). Різні версії однієї моделі — той самий голос. Основний прогін без пари
    поступається місцем першому голосу, що є в усіх частинах."""
    everything = {r for runs in parts for r in runs}
    if not all(parts):
        return {}, sorted(everything)
    fam = {r: _family(r) for r in everything}
    first = _voices(parts[0])
    voices = [_Voice(suf, fam[first[suf]], [first[suf]])
              for suf in sorted(first, key=lambda suf: (len(suf), suf))]
    voices += [_Voice(None, fam[r], [r]) for r in sorted(set(parts[0]) - set(first.values()))]
    for n, runs in enumerate(parts[1:], start=2):
        named, free = _voices(runs), set(runs)
        for v in voices:
            run = named.get(v.suf) if v.suf is not None else None
            if run in free and (v.family == fam[run] or "?" in (v.family, fam[run])):
                v.runs.append(run)
                free.discard(run)
                v.family = fam[run] if v.family == "?" else v.family
        for v in voices:
            same = [r for r in free if fam[r] == v.family != "?"] if len(v.runs) < n else []
            if same and len(v.runs) == n - 1:
                best = max(same, key=lambda r: (_version(r), -len(r), r))
                v.runs.append(best)
                free.discard(best)
    whole = [v for v in voices if len(v.runs) == len(parts)]
    if whole and all(v.suf != "" for v in whole):
        whole[0].suf = ""
    out = {v.suf: v.runs for v in whole if v.suf is not None}
    return out, sorted(everything - {r for runs in out.values() for r in runs})


def _mixed(run: str) -> str:
    """Прогін справи, у якому змішано двох читачів: з чого його зібрано. Порожньо — ні."""
    src = [(str(j.get("run") or ""), str(j.get("model") or ""))
           for j in _run_meta(run).get("join_from") or [] if isinstance(j, dict)]
    src = [(r, m or str(_run_meta(r).get("model") or "")) for r, m in src]
    if len({_family_of(m) for _, m in src} - {"?"}) < 2:
        return ""
    return ", ".join(f"{r} ({m or 'модель невідома'})" for r, m in src)


def _gone_sources(run: str) -> list[str]:
    """Прогони, з яких зібрано цей, але яких на диску вже немає (`cases owners --drop-run`).

    Поки такі є, зведений прогін може бути єдиним текстом цих сторінок: ні зняти склейку,
    ні прибрати його радити не можна — з джерел він уже не збереться."""
    from nyshporka import htr_store as S

    return [r for j in _run_meta(run).get("join_from") or [] if isinstance(j, dict)
            and (r := str(j.get("run") or "")) and not (S.htr_root() / r).is_dir()]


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


def _voice_plan(d: Path, spans: list[_Span], key: str) -> _VoicePlan:
    """Голоси справи й імена їхніх прогонів. Відмова — тут, поки теки справи ще не чіпали."""
    from nyshporka import htr_store as S
    from nyshporka.htr.runname import run_name

    if not any(s.runs for s in spans):
        return _VoicePlan()
    known = {str(k): str(v) for k, v in (_read_json(d / JOURNAL).get("runs") or {}).items()}
    for run in known.values():
        if (made := _mixed(run)) and (gone := _gone_sources(run)):
            raise JoinError(f"у справі змішано двох читачів: прогін «{run}» зібрано з {made}. "
                            f"Але прогону «{gone[0]}» на диску вже немає, тож зібрати знову нема "
                            f"з чого: склейки не знімайте, текст справи лишається як є. Щоб "
                            f"виправити, прочитайте справу наново однією моделлю")
        if made:
            raise JoinError(f"у справі змішано двох читачів: прогін «{run}» зібрано з {made}. "
                            f"Спершу зніміть склейку — nysh cases join {d} --undo, тоді зберіть "
                            f"знову")
    pairs, skipped = _pair_voices([s.runs for s in spans])
    if not pairs:
        rows = "; ".join(
            f"{s.piece.src.name} — " + (", ".join(
                f"{r} ({_run_meta(r).get('model') or 'модель невідома'})"
                for r in s.runs) or "не прочитано")
            for s in spans)
        raise JoinError(f"у частинах немає спільного прогону — текст не зводиться: {rows}. "
                        + ("Справу вже зібрано раніше, її текст цілий" if known else
                           "Дочитайте частину тією ж моделлю, що й решту, і повторіть"))
    base = known.get("") or run_name(d, key)
    out = _VoicePlan(skipped=skipped)
    for suf in sorted(pairs):
        target, src = known.get(suf) or base + suf, list(enumerate(pairs[suf]))
        gone = [r for r in pairs[suf] if not (S.htr_root() / r).is_dir()]
        if gone and not suf:
            raise JoinError(f"прогону «{gone[0]}» на диску вже немає (його прибрано після "
                            f"збирання), тож зводити нема з чого. Уже зібрана справа ціла")
        if gone:
            out.skipped += [r for r in pairs[suf] if r not in gone]
            continue
        old = _run_meta(target)
        if old and not old.get("join_from"):
            raise JoinError(f"прогін «{target}» уже існує й не походить зі збирання — "
                            f"текст справи ліг би поверх чужого")
        theirs = {_family_of(old.get("model")), *(_family(r) for r in pairs[suf])} - {"?"}
        made = _mixed(target) or (str(old.get("model") or "") if len(theirs) > 1 else "")
        if made:
            if gone := _gone_sources(target):
                raise JoinError(f"прогону «{gone[0]}» на диску вже немає (його прибрано після "
                                f"збирання), тож «{target}» знову зібрати нема з чого. Він лишається "
                                f"як є: у ньому може бути єдиний текст цих сторінок, не прибирайте "
                                f"його й не знімайте склейки")
            if known:
                how = f"Спершу зніміть склейку — nysh cases join {d} --undo, тоді зберіть знову"
            else:
                how = (f"Він лишився від знятої склейки, бо його після неї правили. Перенесіть "
                       f"правки, приберіть теку {S.htr_root() / target} і зберіть знову")
            raise JoinError(f"прогін «{target}» уже є, і в ньому інший читач: {made}. {how}")
        out.runs[suf] = (target, src)
    crossed = [i for i, run in out.runs[""][1] if _voices(spans[i].runs).get("") != run]
    for i in crossed:
        run, sp = out.runs[""][1][i][1], spans[i]
        inshi = [r for r in sp.runs if r != run and _has_geometry(r, sp.all_names)]
        if inshi and not _has_geometry(run, sp.all_names):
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
                if f.is_file() and not (dst / f"{dstem}{suffix}").exists():
                    shutil.copy2(f, dst / f"{dstem}{suffix}")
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
    where = {_norm(_here(str(p.get("src") or ""))): i for i, p in enumerate(pieces)}
    out: list[list[tuple[str, str]]] = [[] for _ in pieces]
    for row in journal.get("order") or []:
        src = _here(str(row.get("src") or ""))
        i = where.get(_norm(src.parent))
        if i is not None:
            out[i].append((str(row.get("dst")), src.name))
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
        frame_src = {dst: pieces[i] / name for i, piece in enumerate(rows) for dst, name in piece}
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
