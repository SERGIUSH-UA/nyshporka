"""📦 Формат `.nyshtext` — переносний пакет прочитаного.

Звичайний `tar.gz` стандартною бібліотекою. Ні `zstandard`, ні `zstd` у ядрі
пакета немає, а виграш стиску на справі в чотири мегабайти не вартий залежності,
яку доведеться ставити кожному, хто просто хоче прочитати чужий текст.

Що важить пакет. Замір на реальному сторі: текст плюс паспорт — **≈1.1 КБ на
сторінку стиснуто**, тобто справа на 3772 аркуші виходить у 3–4 МБ. Геометрія
рядків (`*.lines.json`) додає ×10 і лежить лише під 45% сторінок, тому вона
їде ОКРЕМИМ пакетом (`GEOM_SUFFIX`) і лише тому, у кого ті самі кадри: рамка
рядка прив'язана до пікселів конкретної зйомки, і на чужих кадрах вона ріже
кроп не там. Кропи рятунку (6.8 ГБ із 19.4 на цій машині) не їдуть ніколи.

🔴 Білий список, а не глоб-виключення. Тека прогону сусідить із дослідженням,
і правило «беремо все, крім переліченого» помиляється в один бік: новий
службовий файл поїде в пакет сам, без жодного рішення. `PACKED` перелічує те,
що їде, і все інше лишається вдома за замовчуванням.

🔴 `case_dir` вирізається з мети. Це шлях машини, на якій читали, і на Windows
у ньому стоїть домашня тека з іменем користувача — тобто публікація декоду інакше
публікує ім'я автора й розкладку його диска. Поле й так мертве після переносу:
приймач ставить своє (`cloud.run.stamp_case_dir`).
"""
from __future__ import annotations

import hashlib
import io
import json
import lzma
import os
import re
import tarfile
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Final

from nyshporka.htr import layout as HL
from nyshporka.share import geomcodec
from nyshporka.utils import tarsafe

#: Розширення пакета. Одне слово, щоб його впізнавали й ті, хто Нишпорки не має.
SUFFIX = ".nyshtext"

#: Розширення пакета геометрії — другого файлу тієї самої справи.
#:
#: 🔴 Константа, а не рядкова заміна на місці. Ім'я geom-файла будують троє:
#: пакувальник (пише), той, хто віддає в пул (шукає поруч із текстом), і той,
#: хто приймає (впізнає). Три однакові заміни `.nyshtext` → `.geom.nyshtext`
#: розійшлися б мовчки, і розбіжність вилізла б як «геометрія не доїхала»
#: без жодної помилки.
GEOM_SUFFIX = ".geom" + SUFFIX
MANIFEST_NAME = "manifest.json"
FRAMES_NAME = "frames.jsonl"
README_NAME = "README.md"
RUNS_SUB = "runs"
#: Рівень gzip пакета — див. `write`.
GZ_LEVEL = 6
META_NAME = "_htr_meta.json"

#: Версія формату. Читач старшої версії відмовляє явно, а не розбирає наосліп.
#:
#: 1 — геометрія лежала ВСЕРЕДИНІ текстового пакета, і `Voice.geometry`
#:     означав «пакувальник поклав її туди».
#: 2 — геометрія їде окремим файлом (`GEOM_SUFFIX`), а `Voice.geometry`
#:     означає «рамки є на диску пакувальника», тобто «сервер має видати
#:     посилання на другий об'єкт».
#:
#: 🔴 Число росте з КОЖНОЮ зміною розкладки, доки формат не заморожено. Два
#: різні пакети під одним номером роблять поле версії марним рівно тоді, коли
#: воно потрібне: читач не може відмовити явно, бо йому нічим відрізнити, а
#: «те саме поле означає інше» — це розбіжність, якої не видно ніде.
#: Заморозиться число перед запуском пулу; доти піднімати його коштує рядок,
#: а не розбір, чий `schema: 1` який.
#: 3 — сегмент справи, якої один пакет не вміщує (`case.segment`,
#:     `share/segment.py`). Пишеться ЛИШЕ в сегменти: звичайний пакет лишається
#:     на `SCHEMA_PLAIN`, і старі клієнти беруть його без оновлення, а сегмент
#:     відкидають явно — інакше поклали б його як цілу справу.
#: 4 — сегмент-вирізка з плівки (`case.segment.mode = "extract"`): місце села
#:     на плівці (`extract`), межі справи на плівках (`case_range`), номер
#:     кадру на плівці в `frames.jsonl` (`film`, `film_frame`) і пакет рамок
#:     рядків поруч, з іменами `<частина>__<сторінка>`. Алфавітні сегменти
#:     лишаються на 3.
SCHEMA = 4
#: Схема звичайного (несегментованого) пакета.
SCHEMA_PLAIN = 2

#: Що взагалі їде в пакет. Решта — ні, і це рішення, а не недогляд.
PACKED_TEXT = "*.txt"
PACKED_GEOMETRY = "*.lines.json"
#: 🗜 Геометрія на диску з 0.40.0 стиснута (`nyshporka.htr.layout`), а в пакет
#: їде розтиснутою під ім'ям `*.lines.json`: формат пулу не міняється, бо
#: старі клієнти учасників інакше пакета не приймуть. Сам пакет і так tar.gz.
PACKED_GEOMETRY_GZ = "*.lines.json.gz"

#: 🗜 Щільний пакет геометрії: tar під xz, сторінка — щільним записом
#: (`share.geomcodec`) під іменем `*.lines.bin`. Проти tar.gz із JSON це 39 % обсягу
#: (замір 15.11.2026 на 12 пакетах пулу). Читач (`_open`) розгортає його в ту саму
#: розкладку `*.lines.json`, тож решта коду різниці не бачить.
#:
#: 🔴 Пишеться лише на явну вимогу (`write(compact=True)` або змінна
#: `NYSH_GEOM_PACK=xz`): клієнти до цієї версії відкривають пакет як tar.gz і щільний
#: відкинуть як «не пакет обміну». Типовим він стане, коли читати його вмітимуть
#: і сервер порталу, і більшість клієнтів.
GEOM_BIN_SUFFIX = ".lines.bin"
GEOM_JSON_SUFFIX = ".lines.json"
XZ_PRESET: Final = 6
ENV_GEOM_PACK = "NYSH_GEOM_PACK"
_XZ_MAGIC = b"\xfd7zXZ\x00"


def compact_wanted() -> bool:
    """Чи писати пакет геометрії щільним за замовчуванням на цій машині."""
    return (os.environ.get(ENV_GEOM_PACK) or "").strip().lower() == "xz"


#: Два ВЗАЄМОВИКЛЮЧНІ набори: текстовий пакет і пакет геометрії.
#:
#: 🔴 Геометрія їде окремим файлом, а не прапорцем усередині текстового. Вона
#: важить ×10 від тексту й лягає лише тому, у кого ті самі кадри, — тобто
#: всередині спільного пакета вона була б платою, яку вносять усі, а
#: користуються нею одиниці.
PACKED = (PACKED_TEXT, META_NAME)

#: 🔴 Мети тут НЕМАЄ, хоч у текстовому наборі вона є. Геометрія доїжджає в
#: теку, яку щойно створив текстовий імпорт, а там у меті вже лежить позначка
#: `shared` — доказ, чий це текст. Поклали б мету в geom-пакет, і розпакування
#: перетерло б цей доказ іменем geom-файла: прогін тихо став би «прийнятим із
#: geom.nyshtext», тобто джерело тексту зникло б. Та сама причина, через яку
#: приймач геометрії не кличе `_stamp_shared`.
PACKED_GEOM = (PACKED_GEOMETRY_GZ, PACKED_GEOMETRY)

#: Поля мети, які не переживають переїзд: шлях чужої машини й сліди її диска.
#: Ворота (`gates._gate_payload`) шукають їх у маніфесті як ознаку того, що
#: чистку обійшли.
META_STRIPPED = ("case_dir", "case_dir_cloud", "logs", "review")

#: Що з мети прогону ЇДЕ в пакет. Решта — ні.
#:
#: 🔴 Білий список, а не перелік забороненого, з тієї самої причини, що й
#: `PACKED`. Мета — робочий файл: на живому просторі в ній лежали
#: `case_dir_note`, `case_key_note`, `_note`, `orphan_note`, `control_why`
#: («прогін зроблено ЯК ВИМІР…»), `merged_from`, `rescued` із поясненнями
#: дослідника — і жодне з них не було в чорному списку. Отримувачу потрібне
#: інше: чим і як читали та скільки зроблено.
META_KEPT = ("version", "case_key", "frames_total", "model", "engine", "script",
             "enhance", "merge_split_lines", "voice_batch", "pp_fp16", "pp_bucket",
             "started", "updated",
             "done", "failed", "missing", "quarantined", "pages")

#: Поля запису сторінки в `pages` мети, які їдуть. Решта (пам'ять процесу,
#: відеопам'ять) описує машину читача, а не сторінку.
PAGE_KEPT = ("orient", "detector", "retried", "guarded", "lines", "chars", "conf",
             "sec", "contrast", "enhanced", "ceiling_lifted")


class BundleError(RuntimeError):
    """Пакет не зібрати або не прочитати — з названою причиною."""


# ── маніфест ─────────────────────────────────────────────────────────────────

def as_count(value: Any) -> int:
    """Лічильник із чужого маніфесту: невід'ємне ціле або нуль.

    🔴 Не `int(...)`. Маніфест приходить від незнайомця, і `"abc"`, `[1]`,
    `1e400` у полі сторінок валили `inspect` сирою трасою замість названої
    причини. Нуль тут безпечний: ворота на нулі сторінок відмовляють.
    """
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return max(0, value)
    if isinstance(value, float):
        return max(0, int(value)) if value == value and abs(value) < 1e12 else 0
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return 0


@dataclass
class Voice:
    """Один прогін-голос усередині справи."""

    run: str
    engine: str = ""
    model: str = ""
    script: str = ""
    pages: int = 0
    lines: int = 0
    chars: int = 0
    conf_mean: float | None = None
    #: 🔴 «Геометрія ІСНУЄ на диску», а не «пакую її зараз». Це поле читає
    #: сервер пулу, щоб вирішити, чи видавати підписане посилання на другий
    #: об'єкт. Означало б воно намір пакувальника — і той, хто зібрав пакет
    #: без геометрії, ніколи б її не віддав, навіть маючи на диску.
    geometry: bool = False
    content_sha256: str = ""
    #: Частка дореформених слів (ѣ ѳ ѵ, кінцевий ъ) — `gates._gate_era`.
    prereform: float | None = None

    def as_json(self) -> dict[str, Any]:
        out = {"run": self.run, "engine": self.engine, "model": self.model,
               "script": self.script, "pages": self.pages, "lines": self.lines,
               "chars": self.chars, "geometry": self.geometry}
        if self.conf_mean is not None:
            out["conf_mean"] = round(self.conf_mean, 3)
        if self.prereform is not None:
            out["prereform"] = round(self.prereform, 4)
        if self.content_sha256:
            out["content_sha256"] = self.content_sha256
        return out


@dataclass
class Manifest:
    """Заяви пакета про себе: чия це справа, скільки прочитано і ким зібрано.

    🔴 Блок `decode` — не оздоба, а знаменник, перенесений разом із текстом.
    Без нього чужий декод виробляє хибні нулі оптом: людина грепне три
    сторінки, прийняті за три тисячі, і чесно доповість «роду тут немає».
    Ворота (`gates`) не випускають пакет, у якому цього блоку немає.
    """

    case: dict[str, Any] = field(default_factory=dict)
    refs: list[dict[str, str]] = field(default_factory=list)
    frames: dict[str, Any] = field(default_factory=dict)
    decode: dict[str, Any] = field(default_factory=dict)
    publisher: dict[str, str] = field(default_factory=dict)
    note: str = ""
    links: list[dict[str, str]] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)
    license: dict[str, str] = field(default_factory=dict)
    tool: str = ""
    created: str = ""
    schema: int = SCHEMA_PLAIN

    # ── читання ──
    @property
    def shifra(self) -> str:
        return str(self.case.get("shifra") or "")

    @property
    def voices(self) -> list[dict[str, Any]]:
        v = self.decode.get("voices")
        return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []

    @property
    def pages(self) -> int:
        return as_count(self.decode.get("pages"))

    @property
    def frames_total(self) -> int:
        return as_count(self.frames.get("total"))

    def models(self) -> list[str]:
        seen: list[str] = []
        for v in self.voices:
            m = str(v.get("model") or "").strip()
            if m and m not in seen:
                seen.append(m)
        return seen

    def as_json(self) -> dict[str, Any]:
        return {"schema": self.schema, "case": self.case, "refs": self.refs,
                "frames": self.frames, "decode": self.decode,
                "publisher": self.publisher, "note": self.note,
                "links": self.links, "extra": self.extra,
                "license": self.license, "tool": self.tool,
                "created": self.created}

    @classmethod
    def from_json(cls, raw: Any) -> Manifest:
        if not isinstance(raw, dict):
            raise BundleError("маніфест не є об'єктом JSON")
        schema = raw.get("schema")
        if schema is not None and (isinstance(schema, bool)
                                   or not isinstance(schema, int)):
            raise BundleError(f"поле schema маніфесту — не ціле число: {schema!r}")
        got = int(schema or 0)
        if got > SCHEMA:
            raise BundleError(
                f"пакет зібрано схемою {got}, ця Нишпорка знає {SCHEMA} — "
                f"оновити: nysh update")
        def _d(k: str) -> dict[str, Any]:
            v = raw.get(k)
            return dict(v) if isinstance(v, dict) else {}
        def _l(k: str) -> list[Any]:
            v = raw.get(k)
            return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []
        return cls(case=_d("case"), refs=_l("refs"), frames=_d("frames"),
                   decode=_d("decode"), publisher=_d("publisher"),
                   note=str(raw.get("note") or ""), links=_l("links"),
                   extra=_d("extra"), license=_d("license"),
                   tool=str(raw.get("tool") or ""),
                   created=str(raw.get("created") or ""), schema=got or SCHEMA_PLAIN)


# ── збірка ───────────────────────────────────────────────────────────────────

def _tool_version() -> str:
    from nyshporka import __version__

    return f"nyshporka {__version__}"


def clean_meta(meta: dict[str, Any]) -> dict[str, Any]:
    """Мета лише з полів `META_KEPT`, сторінки — лише з `PAGE_KEPT`.

    Та сама чистка стоїть на ОБОХ кінцях: пакувальник пише чисте, а приймач
    чистить чужу мету ще раз, бо пакет міг зібрати не наш пакувальник.
    """
    out: dict[str, Any] = {}
    for k in META_KEPT:
        if k not in meta:
            continue
        v = meta[k]
        if k == "pages" and isinstance(v, dict):
            v = {str(name): ({f: p[f] for f in PAGE_KEPT if f in p}
                             if isinstance(p, dict) else {})
                 for name, p in v.items()}
        out[k] = v
    return out


def _run_stats(run_dir: Path) -> tuple[int, int, int, float | None]:
    """Сторінок, рядків, символів у теці прогону — рахуючи по ДИСКУ.

    🔴 Не з `meta.pages`. Мета каже, що прогін вважає зробленим, а пакет несе
    те, що справді лежить: розбіжність між цими числами і є найчастіший спосіб
    віддати неповний декод під виглядом повного.

    Четверте — частка дореформених слів (`records.anketa.doreformenist`) по
    всьому прогону, або None, коли кириличних слів немає.
    """
    from nyshporka.records.anketa import doreformeni_slova

    pages = lines = chars = 0
    old = words = 0
    for txt in sorted(run_dir.glob(PACKED_TEXT)):
        try:
            body = txt.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        pages += 1
        rows = [r for r in body.splitlines() if r.strip()]
        lines += len(rows)
        chars += sum(len(r) for r in rows)
        o, w = doreformeni_slova(body)
        old += o
        words += w
    return pages, lines, chars, (old / words if words else None)


#: Рукописний нуль таблиці рушій читає літерою «o» — латинською чи кириличною.
_NUL_LITEROIU = frozenset("oOоО")


def _slovesnyi(riadok: str) -> bool:
    """Чи є в рядку слово, а не лише числа: літера, що не є прочитаним нулем.

    🔴 Подвірний опис на 11 колонок (сини, коні, воли…) — це здебільшого нулі. Рушій
    пише їх «o», і з 14 478 рядків ANK 637-1.2-520 таких було 6 942: імена прочитано,
    а середнє падало до 4,3, і ворота відмовляли справі як «сміттю сегментації».
    """
    return any(c.isalpha() and c not in _NUL_LITEROIU for c in riadok)


def tally(pages: Mapping[str, Mapping[str, str]],
          models: Mapping[str, str]) -> dict[str, int]:
    """Знаменник пакета з САМИХ текстів: `{прогін: {сторінка: текст}}`.

    Один підрахунок на обидва кінці — пакувальник рахує з диска, приймач із
    вмісту tar, — щоб ворота приймача звіряли з тим самим правилом, а не зі
    своїм.

    🔴 Сторінки — об'єднання в межах МОДЕЛІ, максимум між моделями. Справу,
    прочитану двома частинами тією самою моделлю, `max` по голосах рахував
    би половиною; два прочитання різними моделями, складені сумою, —
    подвійною.

    `text_lines` і `text_chars` — ті самі рядки, але лише ті, де є слово
    (`_slovesnyi`). У таблиці кожна клітинка з числом стає окремим рядком, і за
    середнім по всіх рядках добрий список не відрізнити від сміття сегментації.
    """
    per_model: dict[str, set[str]] = {}
    lines = chars = text_lines = text_chars = 0
    blank_by_model: dict[str, set[str]] = {}
    for run, texts in pages.items():
        model = models.get(run) or run
        got = per_model.setdefault(model, set())
        empty = blank_by_model.setdefault(model, set())
        for name, body in texts.items():
            got.add(name)
            rows = [r for r in body.splitlines() if r.strip()]
            lines += len(rows)
            chars += sum(len(r) for r in rows)
            slovesni = [r for r in rows if _slovesnyi(r)]
            text_lines += len(slovesni)
            text_chars += sum(len(r) for r in slovesni)
            if not rows:
                empty.add(name)
    best = max(per_model, key=lambda m: len(per_model[m]), default="")
    return {"pages": len(per_model.get(best, set())), "lines": lines,
            "chars": chars, "text_lines": text_lines, "text_chars": text_chars,
            "blank_pages": len(blank_by_model.get(best, set()))}


def _conf_mean(meta: dict[str, Any]) -> float | None:
    vals = []
    pages = meta.get("pages")
    if isinstance(pages, dict):
        for p in pages.values():
            if isinstance(p, dict) and isinstance(p.get("conf"), (int, float)):
                vals.append(float(p["conf"]))
    return sum(vals) / len(vals) if vals else None


#: Розділювач у хеші змісту. Нульовий байт: у назві файлу його не буває, а
#: в тексті рушія — тим паче.
_SEP = bytes([0])


def content_sha256(run_dir: Path) -> str:
    """Хеш ЗМІСТУ прогону: над парами (ім'я сторінки, байти тексту).

    🔴 Це не те саме, що sha256 файла пакета, і потрібні вони для різного.
    Хеш файла відповідає на питання «чи доїхали байти цілими» — і більше ні
    на що: той самий прогін, спакований двічі, дає РІЗНІ байти, бо в
    маніфесті стоїть час пакування, у членах tar — `mtime`, а в заголовку
    gzip — час створення.

    Хеш змісту відповідає на питання «це вже віддавали». Без нього
    найчастіший повтор — «залив удруге, бо перший раз обірвалось» — на
    боці пулу виглядає як новий внесок, і та сама робота лягає двічі.

    Рахується по відсортованих іменах, тож порядок обходу теки на нього не
    впливає; геометрія не входить — вона похідна від кадрів, а не від
    прочитаного.
    """
    h = hashlib.sha256()
    for f in sorted(run_dir.glob(PACKED_TEXT), key=lambda x: x.name):
        # Ім'я й текст розділені байтом, якого в жодному з них бути не може:
        # інакше «0001.txt» + «abc» і «0001.txtabc» + «» дали б один хеш.
        h.update(f.name.encode("utf-8"))
        h.update(_SEP)
        h.update(f.read_bytes())
        h.update(_SEP)
    return h.hexdigest()


def has_geometry(run_dir: Path) -> bool:
    """Чи лежить у теці прогону геометрія рядків."""
    return bool(HL.geometry_stems(Path(run_dir)))


def arc_name(f: Path) -> str:
    """Ім'я файлу в пакеті: стиснута геометрія їде під простим ім'ям."""
    name = f.name
    if name.endswith(HL.GZ_SUFFIX):
        return name[: -len(".gz")]
    return name


def geom_path(text_path: Path) -> Path:
    """Ім'я пакета геометрії поруч із текстовим — єдине місце, де воно будується."""
    text_path = Path(text_path)
    name = text_path.name
    if name.endswith(GEOM_SUFFIX):     # уже він — не подвоювати розширення
        return text_path
    stem = name[: -len(SUFFIX)] if name.endswith(SUFFIX) else name
    return text_path.with_name(stem + GEOM_SUFFIX)


def voice_of(run_dir: Path) -> Voice:
    """Описати одну теку прогону так, як її побачить отримувач."""
    from nyshporka import htr_store as S
    from nyshporka.utils.atomic import CorruptFileError, read_json

    try:
        meta = read_json(run_dir / META_NAME, default={})
    except CorruptFileError:
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    pages, lines, chars, prereform = _run_stats(run_dir)
    has_geo = has_geometry(run_dir)
    model, engine = str(meta.get("model") or ""), S.run_engine(meta)
    # 🔴 Побічна тека голосу (`<прогін>-diak_v7`) пише в мету «основна+голос»
    # (`pysar_cyr_v21.pt+diak_v7`): рядки нарізала основна модель, а текст —
    # голос. `run_engine` бере першу частину, і Дяк-Літописець їхав у Супрягу
    # Писарем: картка й ворота (`prereform_voice`) приписували його текст іншій
    # моделі. Тека, чиє ім'я закінчується тегом після `+`, — це голос.
    parts = [x.strip() for x in model.split("+") if x.strip()]
    if len(parts) > 1 and run_dir.name.endswith(f"-{parts[-1]}"):
        model = parts[-1]
        eng = S.engine_of_model(model)
        engine = eng.kind if eng is not None else engine
    return Voice(run=run_dir.name, engine=engine,
                 model=model,
                 script=str(meta.get("script") or ""),
                 pages=pages, lines=lines, chars=chars,
                 conf_mean=_conf_mean(meta), geometry=bool(has_geo),
                 content_sha256=content_sha256(run_dir), prereform=prereform)


def _members(run_dir: Path, patterns: tuple[str, ...]) -> list[Path]:
    """Файли теки прогону, які їдуть. Білий список, див. шапку.

    🔴 Набір передається, а не вгадується з прапорця. Текст і геометрія —
    два окремі пакети, і набори в них взаємовиключні: спільний прапорець
    описував би стан «і те, й те», якого більше немає.
    """
    seen: dict[str, Path] = {}
    for pat in patterns:
        for f in sorted(run_dir.glob(pat)):
            # Сторінка з обома формами (обірване стиснення) їде один раз —
            # стиснутою, вона первинна (`htr.layout.GEOMETRY_SUFFIXES`).
            if f.is_file() and arc_name(f) not in seen:
                seen[arc_name(f)] = f
    return list(seen.values())


def plan(run_dirs: list[Path], *, patterns: tuple[str, ...] = PACKED) -> dict[str, Any]:
    """Що саме ляже в пакет — до того, як його зібрано.

    Окрема функція, бо `--dry-run` мусить показувати ТОЙ САМИЙ перелік, який
    потім поїде, а не свій власний здогад про нього.
    """
    files: list[dict[str, Any]] = []
    voices: list[Voice] = []
    for d in run_dirs:
        voices.append(voice_of(d))
        for f in _members(d, patterns):
            try:
                size = f.stat().st_size
            except OSError:
                continue
            files.append({"arc": f"{RUNS_SUB}/{d.name}/{arc_name(f)}",
                          "src": str(f), "bytes": size})
    return {"files": files, "voices": [v.as_json() for v in voices],
            "bytes": sum(int(f["bytes"]) for f in files),
            "pages": sum(v.pages for v in voices),
            "lines": sum(v.lines for v in voices),
            "chars": sum(v.chars for v in voices)}


def _writer(tmp: Path, compact: bool) -> tarfile.TarFile:
    """Відкрити пакет на запис: щільний — tar під xz, звичайний — tar.gz."""
    if compact:
        return tarfile.open(tmp, "w:xz", preset=XZ_PRESET)
    return tarfile.open(tmp, "w:gz", compresslevel=GZ_LEVEL)


def write(dest: Path, manifest: Manifest, run_dirs: list[Path], *,
          frames: list[dict[str, Any]] | None = None,
          patterns: tuple[str, ...] = PACKED,
          compact: bool | None = None) -> dict[str, Any]:
    """Зібрати пакет. Повертає шлях, розмір і sha256 — рядок для каталогу.

    `compact` — щільний пакет геометрії (`GEOM_BIN_SUFFIX`); лише для набору
    `PACKED_GEOM`, текстовий пакет лишається tar.gz завжди. `None` — як велить
    `compact_wanted()`.

    Пишеться в `.part` і перейменовується: обірвана збірка не лишає файлу, що
    виглядає як готовий пакет.

    `patterns` — `PACKED` для тексту або `PACKED_GEOM` для геометрії. Маніфест
    в обох однаковий, і це навмисно: geom-пакет мусить називати ту саму справу
    й ті самі прогони, інакше приймач не знає, до чого його класти.
    """
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    body = json.dumps(manifest.as_json(), ensure_ascii=False, indent=2)
    # 🔴 Рівень 6, а не типовий для tarfile 9: на геометрії справи (24 МБ сирого)
    # 9 жме 6 с, 6 — 1,7 с, а пакет більший на 1 % (замір 21.10.2026). Стиснення
    # було найдовшим кроком пакування, тож пачка в Супрягу впиралась саме в нього.
    # Пул упізнає повтор за хешем змісту, а не байтами пакета — рівень на це не впливає.
    if compact is None:
        compact = compact_wanted()
    compact = bool(compact) and patterns == PACKED_GEOM
    opened = _writer(tmp, compact)
    with opened as tar:
        _add_bytes(tar, MANIFEST_NAME, body.encode("utf-8"))
        _add_bytes(tar, README_NAME, readme(manifest).encode("utf-8"))
        if frames:
            rows = "\n".join(json.dumps(f, ensure_ascii=False) for f in frames)
            _add_bytes(tar, FRAMES_NAME, (rows + "\n").encode("utf-8"))
        for d in run_dirs:
            for f in _members(d, patterns):
                arc = f"{RUNS_SUB}/{d.name}/{arc_name(f)}"
                if f.name == META_NAME:
                    _add_bytes(tar, arc, _clean_meta_bytes(f))
                elif compact and arc.endswith(GEOM_JSON_SUFFIX):
                    _add_bytes(tar, arc[: -len(GEOM_JSON_SUFFIX)] + GEOM_BIN_SUFFIX,
                               _compact_page(HL.geometry_bytes(f)))
                elif f.name.endswith(HL.GZ_SUFFIX):
                    _add_bytes(tar, arc, HL.geometry_bytes(f))
                else:
                    tar.add(f, arcname=arc)
    tmp.replace(dest)
    return {"path": str(dest), "bytes": dest.stat().st_size,
            "sha256": sha256_of(dest)}


def _compact_page(raw: bytes) -> bytes:
    """JSON сторінки геометрії → щільний запис. Сторінка, що не розбирається, — помилка
    пакування: покладену «як є» під щільним іменем читач не розбере."""
    try:
        page = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        raise BundleError(f"сторінка геометрії не розбирається: {exc}") from exc
    try:
        return geomcodec.encode_page(page)
    except geomcodec.GeomCodecError as exc:
        raise BundleError(f"сторінка геометрії не лягає в щільний запис: {exc}") from exc


def _clean_meta_bytes(path: Path) -> bytes:
    from nyshporka.utils.atomic import CorruptFileError, read_json

    try:
        meta = read_json(path, default={})
    except CorruptFileError:
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    return json.dumps(clean_meta(meta), ensure_ascii=False,
                      indent=2).encode("utf-8")


def _add_bytes(tar: tarfile.TarFile, name: str, blob: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(blob)
    info.mtime = int(time.time())
    tar.addfile(info, io.BytesIO(blob))


def recode(src: Path, dest: Path, *, compact: bool) -> dict[str, Any]:
    """Перекодувати готовий пакет геометрії між звичайним і щільним виглядом.

    Члени, їхній порядок і час лишаються; рамки ті самі до числа (кодек звіряє
    кожну сторінку з оригіналом на записі).
    Потрібне серверу пулу: старі пакети стають щільними без участі авторів, а
    клієнтові, що щільного ще не читає, можна віддати звичайний.
    """
    src, dest = Path(src), Path(dest)
    tmp = dest.with_name(dest.name + ".part")
    opened = _writer(tmp, compact)
    pages = 0
    try:
        with _open(src) as tar, opened as out:
            for member in tar.getmembers():
                if not member.isfile():
                    continue
                fh = tar.extractfile(member)
                blob = fh.read() if fh is not None else b""
                name = member.name
                if compact and name.endswith(GEOM_JSON_SUFFIX):
                    # звірка з оригіналом — усередині `geomcodec.encode_page`
                    blob = _compact_page(blob)
                    name = name[: -len(GEOM_JSON_SUFFIX)] + GEOM_BIN_SUFFIX
                    pages += 1
                info = tarfile.TarInfo(name)
                info.size = len(blob)
                info.mtime = member.mtime
                out.addfile(info, io.BytesIO(blob))
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    tmp.replace(dest)
    return {"path": str(dest), "bytes": dest.stat().st_size, "sha256": sha256_of(dest),
            "pages": pages}


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ── читання ──────────────────────────────────────────────────────────────────

#: Стелі для пакета від незнайомця. 🔴 Пакет стискається в рази, і tar на
#: кілька мегабайтів може розгорнутись у гігабайти (маніфест із нулів
#: стискається в тисячу разів). Числа з запасом: справа на 3772 аркуші — це
#: ~8 тисяч членів і десятки мегабайтів тексту; геометрія — ×10.
MAX_MEMBERS = 200_000
MAX_MEMBER_BYTES = 64 << 20
MAX_TOTAL_BYTES = 4 << 30
MAX_MANIFEST_BYTES = 16 << 20
#: Стеля ТЕКСТУ, який ворота тримають у пам'яті (`read_texts`).
#:
#: 🔴 Окрема від `MAX_TOTAL_BYTES`, бо та міряна під ДИСК: 4 ГіБ на диску —
#: дрібниця, а 4 ГіБ байтів у пам'яті плюс їхня копія рядками — це вже понад
#: 8 ГБ ОЗП. Аудит 29.09.2026: tar.gz із нулів на ~4 МБ (64 файли по 64 МБ,
#: у межах усіх старих стель) клав `nysh share inspect` на машині з 16 ГБ.
#: 256 МБ — із запасом ×5 на найбільшу справу, яку ми бачили (3772 аркуші,
#: два голоси — десятки мегабайтів тексту), і водночас сума, яку витримає
#: будь-який ноутбук, де запускають Нишпорку.
MAX_TEXT_BYTES = 256 << 20
#: Стеля завантаження пакета за адресою.
MAX_DOWNLOAD_BYTES = 2 << 30

#: Файли в корені пакета, які взагалі можуть там лежати.
TOP_LEVEL = frozenset({MANIFEST_NAME, FRAMES_NAME, README_NAME})


def is_compact(path: Path) -> bool:
    """Чи це щільний пакет геометрії (tar під xz)."""
    try:
        with Path(path).open("rb") as fh:
            return fh.read(len(_XZ_MAGIC)) == _XZ_MAGIC
    except OSError:
        return False


def _open(path: Path, raw: bytes | None = None) -> tarfile.TarFile:
    """Відкрити пакет; битий чи чужий файл — `BundleError` з причиною.

    Єдині двері читання: щільний пакет геометрії звідси виходить уже розгорнутим
    у звичну розкладку (`_expand_compact`), і жоден читач далі про нього не знає.
    """
    try:
        if raw is not None:
            return tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz")
        if is_compact(path):
            return _expand_compact(Path(path))
        return tarfile.open(path, "r:gz")
    except (tarfile.TarError, lzma.LZMAError, EOFError, OSError, ValueError) as exc:
        raise BundleError(f"{Path(path).name} — не пакет обміну (не tar.gz або "
                          f"обрізаний): {exc}") from exc


def _expand_compact(path: Path) -> tarfile.TarFile:
    """Щільний пакет → тимчасовий нестиснутий tar зі сторінками `*.lines.json`.

    🔴 Стелі діють уже тут, а не лише в читачів: xz жме сильніше за gzip, і пакет
    на кілька мегабайтів від незнайомця інакше розгорнувся б на весь диск ще до
    першої перевірки. Тимчасовий файл зникає разом із поверненим об'єктом.
    """
    tmp = tempfile.TemporaryFile(prefix="nyshgeom-")  # noqa: SIM115 — живе, доки живий tar
    try:
        count = total = 0
        with tarfile.open(path, "r:xz") as src, tarfile.open(fileobj=tmp, mode="w:") as dst:
            for member in src:
                count += 1
                total += member.size
                if count > MAX_MEMBERS or total > MAX_TOTAL_BYTES:
                    raise BundleError(f"{path.name}: пакет більший за стелю розпакування")
                if not member.isfile():
                    continue
                if member.size > MAX_MEMBER_BYTES:
                    raise BundleError(f"{path.name}: {member.name} більший за стелю файла")
                fh = src.extractfile(member)
                blob = fh.read() if fh is not None else b""
                name = member.name
                if name.endswith(GEOM_BIN_SUFFIX):
                    try:
                        page = geomcodec.decode_page(blob)
                    except geomcodec.GeomCodecError as exc:
                        raise BundleError(f"{path.name}: {name} — {exc}") from exc
                    blob = json.dumps(page, ensure_ascii=False).encode("utf-8")
                    name = name[: -len(GEOM_BIN_SUFFIX)] + GEOM_JSON_SUFFIX
                    total += len(blob)
                    if len(blob) > MAX_MEMBER_BYTES or total > MAX_TOTAL_BYTES:
                        raise BundleError(f"{path.name}: {name} більший за стелю розпакування")
                info = tarfile.TarInfo(name)
                info.size = len(blob)
                info.mtime = member.mtime
                dst.addfile(info, io.BytesIO(blob))
        tmp.seek(0)
        return tarfile.open(fileobj=tmp, mode="r:")
    except BaseException:
        tmp.close()
        raise


def _member_bytes(tar: tarfile.TarFile, name: str, cap: int) -> bytes | None:
    """Вміст члена за іменем, зі стелею. Немає члена — `None`.

    ⚡ Член шукається проходом до першого збігу, а не `getmember`: той
    розбирає заголовки ВСЬОГО архіву, хоча маніфест і кадри пакувальник
    кладе першими. Бібліотека читає маніфест кожного прийнятого пакета заради
    назви, і на 2 172 пакетах це було ~130 с на кожен прийом (замір
    21.11.2026). Дубль імені — вада, яку ловить `inventory` перед прийомом.
    """
    info = next((m for m in tar if m.name == name), None)
    if info is None:
        return None
    if not info.isfile():
        return None
    if info.size > cap:
        raise BundleError(f"{name} у пакеті важить {info.size} байт — більше "
                          f"за стелю {cap}")
    src = tar.extractfile(info)
    if src is None:
        return None
    try:
        return src.read(info.size + 1)  # не стелю: буфер виділяється під запит
    except (tarfile.TarError, EOFError, OSError, zlib_error()) as exc:
        raise BundleError(f"{name} не прочитався: {exc}") from exc


def zlib_error() -> type[Exception]:
    import zlib

    return zlib.error


def read_manifest(path: Path, *, raw: bytes | None = None) -> Manifest:
    """Маніфест без розпакування пакета — для `inspect` і для воріт.

    Будь-яка вада пакета — `BundleError` з причиною, а не сирий виняток:
    битий gzip, маніфест не в UTF-8, не JSON, поле не того типу.

    `raw` — уже прочитані байти текстового пакета `path`: маніфест береться з них,
    а не з файлу, який інше пакування тим часом могло замінити.
    """
    try:
        with _open(path, raw) as tar:
            blob = _member_bytes(tar, MANIFEST_NAME, MAX_MANIFEST_BYTES)
    except (tarfile.TarError, EOFError, OSError) as exc:
        raise BundleError(f"пакет не прочитався: {exc}") from exc
    if blob is None:
        raise BundleError(
            f"у пакеті немає {MANIFEST_NAME} — це не пакет обміну Нишпорки")
    try:
        raw = json.loads(blob.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise BundleError(f"{MANIFEST_NAME} не розібрано: {exc}") from exc
    return Manifest.from_json(raw)


def read_frames(path: Path) -> list[dict[str, Any]]:
    """Перелік кадрів пакета. Його може не бути — це не помилка."""
    out: list[dict[str, Any]] = []
    try:
        with _open(path) as tar:
            blob = _member_bytes(tar, FRAMES_NAME, MAX_MEMBER_BYTES)
    except (tarfile.TarError, EOFError, OSError) as exc:
        raise BundleError(f"пакет не прочитався: {exc}") from exc
    if blob is None:
        return out
    try:
        text = blob.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise BundleError(f"{FRAMES_NAME} не в UTF-8: {exc}") from exc
    for row in text.splitlines():
        row = row.strip()
        if not row:
            continue
        try:
            got = json.loads(row)
        except ValueError:
            continue
        if isinstance(got, dict):
            out.append(got)
    return out


@dataclass
class Inventory:
    """Що лежить у пакеті — до того, як бодай байт ляг на диск."""

    #: прогін → ім'я файлу → член tar
    runs: dict[str, dict[str, tarfile.TarInfo]] = field(default_factory=dict)
    #: Вади, через які пакет не приймається цілком. Не «пропустити файл»:
    #: пакет, у якому є підкинутий шлях, не варто розкладати й наполовину.
    problems: list[str] = field(default_factory=list)
    total_bytes: int = 0


def inventory(path: Path) -> Inventory:
    """Перелічити вміст пакета й знайти вади ДО розпакування.

    🔴 Відмова — на весь пакет і ДО запису. Доти непридатне ім'я (`0002?.txt`
    на Windows) обривало розпакування посередині: половина прогону вже
    лежала на диску без позначки «чуже», тобто виглядала власною роботою,
    а журналу й доказу не було.
    """
    inv = Inventory()
    seen: dict[str, str] = {}
    n = 0
    try:
        with _open(path) as tar:
            for member in tar:
                n += 1
                if n > MAX_MEMBERS:
                    inv.problems.append(f"у пакеті понад {MAX_MEMBERS} файлів")
                    break
                name = member.name
                parts = PurePosixPath(name).parts
                if member.isdir():
                    continue
                if not member.isfile():
                    inv.problems.append(f"{name}: посилання чи спецфайл — у пакеті "
                                        f"обміну таких не буває")
                    continue
                if member.size > MAX_MEMBER_BYTES:
                    inv.problems.append(f"{name}: {member.size} байт — більше за "
                                        f"стелю {MAX_MEMBER_BYTES}")
                    continue
                inv.total_bytes += member.size
                if len(parts) == 1 and parts[0] in TOP_LEVEL:
                    continue
                if len(parts) != 3 or parts[0] != RUNS_SUB:
                    inv.problems.append(f"{name}: зайвий файл поза "
                                        f"{RUNS_SUB}/<прогін>/<файл>")
                    continue
                if not tarsafe.safe_member_parts(parts[1:]):
                    inv.problems.append(f"{name}: ім'я, яке не можна покласти на "
                                        f"диск безпечно")
                    continue
                low = "/".join(parts[1:]).casefold()
                if low in seen:
                    inv.problems.append(f"{name}: двічі в пакеті (з {seen[low]})")
                    continue
                seen[low] = name
                inv.runs.setdefault(parts[1], {})[parts[2]] = member
    except (tarfile.TarError, EOFError, OSError, zlib_error()) as exc:
        raise BundleError(f"пакет не прочитався: {exc}") from exc
    if inv.total_bytes > MAX_TOTAL_BYTES:
        inv.problems.append(f"розпакований пакет важив би {inv.total_bytes} байт — "
                            f"більше за стелю {MAX_TOTAL_BYTES}")
    return inv


def read_texts(path: Path, inv: Inventory,
               runs: list[str] | None = None) -> dict[str, dict[str, bytes]]:
    """Сирі байти сторінок пакета: `{прогін: {сторінка: байти}}` — для воріт.

    🔴 Сумарно не більше `MAX_TEXT_BYTES`, і стеля рахується ПО ПРОЧИТАНОМУ,
    а не по заяві заголовка: відмова — `BundleError` до того, як зайвий
    байт ліг у пам'ять (аудит 29.09.2026).

    🔴 Один прохід у порядку АРХІВУ, а не прогонів. Члени шукаються за
    зсувом у tar; обхід «прогін за прогоном» на пакеті, де сторінки двох
    голосів перемежані, стрибав назад, а стрибок назад у gzip — це
    розпакування з початку файлу, тобто квадратичний час на чужому пакеті.
    """
    cap = MAX_TEXT_BYTES
    want = set(runs) if runs is not None else set(inv.runs)
    out: dict[str, dict[str, bytes]] = {r: {} for r in inv.runs if r in want}
    todo: dict[int, tuple[str, str]] = {
        member.offset: (run, fname)
        for run, files in inv.runs.items() if run in want
        for fname, member in files.items() if fname.endswith(".txt")}
    if not todo:
        return out
    held = 0
    try:
        with _open(path) as tar:
            for member in tar:
                slot = todo.pop(member.offset, None)
                if slot is None or not member.isfile():
                    continue
                if held + member.size > cap:
                    raise BundleError(_text_cap_why(cap))
                src = tar.extractfile(member)
                # ⚡ Читати не більше за член (+1 — побачити, що заголовок збрехав
                # про розмір). `read(cap - held + 1)` просив до 256 МБ на кожну
                # сторінку, і `BufferedReader` під кожне таке читання виділяв
                # буфер на всю стелю: 1236 сторінок — 2–5 с і пікові гігабайти
                # пам'яті на пакеті 0,9 МБ (замір 21.11.2026).
                n_read = min(member.size, cap - held) + 1
                blob = src.read(n_read) if src is not None else b""
                held += len(blob)
                if held > cap:
                    raise BundleError(_text_cap_why(cap))
                run, fname = slot
                out[run][fname] = blob
                if not todo:
                    break
    except (tarfile.TarError, EOFError, OSError, zlib_error()) as exc:
        raise BundleError(f"пакет не прочитався: {exc}") from exc
    return out


def _text_cap_why(cap: int) -> str:
    return (f"текст голосів у пакеті понад {cap >> 20} МБ — більше, ніж ворота "
            f"тримають у пам'яті; справжня справа важить у рази менше")


def text_hash(texts: dict[str, bytes]) -> str:
    """Хеш змісту прогону з байтів у пам'яті — те саме правило, що й
    `content_sha256` над текою, щоб приймач міг звірити заяву пакета."""
    h = hashlib.sha256()
    for name in sorted(texts):
        h.update(name.encode("utf-8"))
        h.update(_SEP)
        h.update(texts[name])
        h.update(_SEP)
    return h.hexdigest()


class _Decoded(Mapping[str, str]):
    """Сторінки прогону як текст — декодуються при зверненні, по одній."""

    def __init__(self, raw: dict[str, bytes]) -> None:
        self._raw = raw

    def __getitem__(self, name: str) -> str:
        return self._raw[name].decode("utf-8", errors="replace")

    def __iter__(self) -> Iterator[str]:
        return iter(self._raw)

    def __len__(self) -> int:
        return len(self._raw)


def decoded(texts: dict[str, dict[str, bytes]]) -> dict[str, Mapping[str, str]]:
    """Тексти для `tally` — без другої копії всього пакета рядками.

    🔴 Лінивий перегляд, а не словник рядків: повна копія подвоювала пам'ять
    воріт (аудит 29.09.2026), хоча `tally` дивиться на сторінку раз і далі
    її не тримає.
    """
    return {run: _Decoded(pages) for run, pages in texts.items()}


def members(path: Path) -> list[tuple[str, str]]:
    """Пари «прогін, ім'я файлу» в пакеті — у порядку, у якому їх клали.

    Потрібне приймачеві геометрії: він мусить знати, які саме `*.lines.json`
    ляжуть, ЩЕ ДО розпакування, щоб спитати про перезапис наявних, а не
    повідомити про нього постфактум.
    """
    out: list[tuple[str, str]] = []
    with _open(path) as tar:
        for name in tar.getnames():
            parts = PurePosixPath(name).parts
            if len(parts) >= 3 and parts[0] == RUNS_SUB:
                out.append((parts[1], parts[-1]))
    return out


def run_names(path: Path) -> list[str]:
    """Імена прогонів у пакеті — у порядку, у якому їх клали."""
    seen: list[str] = []
    for run, _ in members(path):
        if run not in seen:
            seen.append(run)
    return seen


def extract(path: Path, htr_root: Path,
            keep: Callable[[str], bool] | None = None,
            runs: set[str] | None = None) -> list[Path]:
    """Розкласти прогони пакета в теки прочитаного. Повертає теки, що лягли.

    🔴 Гард шляхів той самий, що й у хмарного забору (`utils.tarsafe`): пакет
    приїхав від людини, якої ми не знаємо, і довіряти іменам у ньому підстав
    рівно стільки ж, скільки орендованому боксу.

    🔴 `keep` — другий білий список, уже на прийманні. Пакувальник кладе в
    geom-пакет лише геометрію, але приймач не зобов'язаний вірити тому, що
    лежить у чужому tar: один підкинутий `_htr_meta.json` перетер би позначку
    походження тексту. Правило «беремо назване» дешевше за перелік того, чого
    не можна.

    `runs` — які прогони розкладати; решта пакета лишається в ньому.
    Лише файли рівно на глибині `runs/<прогін>/<файл>`: вкладені теки в
    пакеті обміну не бувають, і `a/b/c/deep.txt` не лягає нікуди.
    """
    import shutil

    htr_root = Path(htr_root)
    htr_root.mkdir(parents=True, exist_ok=True)
    touched: dict[str, Path] = {}
    with _open(path) as tar:
        for member in tar.getmembers():
            if not member.isfile() or member.size > MAX_MEMBER_BYTES:
                continue
            parts = PurePosixPath(member.name).parts
            if len(parts) != 3 or parts[0] != RUNS_SUB:
                continue
            rest = parts[1:]
            if not tarsafe.safe_member_parts(rest):
                continue
            if runs is not None and rest[0] not in runs:
                continue
            if keep is not None and not keep(rest[-1]):
                continue
            base = htr_root / rest[0]
            dest = base.joinpath(*rest[1:])
            # Другий рубіж — уже на побудованому шляху.
            if not tarsafe.under(dest, base):
                continue
            src = tar.extractfile(member)
            if src is None:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_name(dest.name + ".part")
            with tmp.open("wb") as fh:
                shutil.copyfileobj(src, fh, 1 << 20)
            tmp.replace(dest)
            touched[rest[0]] = base
    return list(touched.values())


# ── ім'я файлу ───────────────────────────────────────────────────────────────

_UNSAFE_NAME = re.compile(r"[^0-9A-Za-zА-Яа-яЁёІіЇїЄєҐґ._-]+")


def safe_name(raw: str, default: str = "case") -> str:
    """Рядок, придатний бути іменем файлу на будь-якій із трьох систем."""
    return _UNSAFE_NAME.sub("_", raw).strip("_") or default


def suggest_name(manifest: Manifest) -> str:
    """Ім'я файлу пакета з шифри: `ДАХмО_315-1-8433.nyshtext`."""
    c = manifest.case
    parts = [str(c.get("repo") or ""), str(c.get("fond") or ""),
             str(c.get("opys") or ""), str(c.get("spr") or "")]
    stem = "-".join(p for p in parts[1:] if p)
    head = parts[0] or "case"
    raw = f"{head}_{stem}" if stem else (manifest.shifra or "case")
    return safe_name(raw) + SUFFIX


def readme(manifest: Manifest) -> str:
    """Сторінка для того, хто відкрив пакет без Нишпорки.

    Такий читач — не крайній випадок, а половина адресатів: у тредах люди
    ганяють чужий текст через ChatGPT і Codex, і пакет має лишатись корисним
    без жодного встановленого інструмента.
    """
    d = manifest.decode
    models = ", ".join(manifest.models()) or "не названо"
    pub = (manifest.extra or {}).get("publication")
    if isinstance(pub, dict):
        return _readme_print(manifest, pub)
    lines = [
        f"# {manifest.shifra or 'Прочитане'}",
        "",
        "Машинно прочитаний текст архівної справи. Зображень тут немає — лише",
        "те, що рушій побачив на аркушах, і паспорт того, як це читали.",
        "",
        "## Що в теках",
        "",
        f"- `{RUNS_SUB}/<прогін>/NNNN.txt` — сторінка. Один рядок файлу = один",
        "  рядок тексту на аркуші, зверху вниз.",
        f"- `{RUNS_SUB}/<прогін>/{META_NAME}` — паспорт прогону: модель, рушій,",
        "  письмо, скільки сторінок зроблено.",
        f"- `{FRAMES_NAME}` — перелік кадрів справи (номер, ім'я файлу, хеш).",
        f"- `{MANIFEST_NAME}` — шифра, посилання на джерело сканів, знаменник.",
        "",
        "Тек прогонів буває кілька: одну книгу читають двома моделями, і їхні",
        "прочитання лежать поруч, аркуш до аркуша.",
        "",
        "## Знаменник — читати перед тим, як казати «тут цього немає»",
        "",
        f"- кадрів у справі: {manifest.frames_total or 'невідомо'}",
        f"- сторінок прочитано: {manifest.pages}",
        f"- рядків: {d.get('lines') or 0}, символів: {d.get('chars') or 0}",
        f"- моделі: {models}",
        "",
        "Текст машинний і скалічений: середина довгого слова спотворюється",
        "найчастіше. Прізвище шукають нечітким пошуком і за іменами теж, а",
        "знайдене звіряють із зображенням у джерелі — не приймають як факт.",
        "",
        "## Звідки взяти самі скани",
        "",
    ]
    if manifest.refs:
        for r in manifest.refs:
            url = r.get("url") or ""
            tail = f" — {url}" if url else ""
            lines.append(f"- {r.get('source', '')}: `{r.get('ref', '')}`{tail}")
    else:
        lines.append("- джерело не вказане; шукати за шифрою в каталозі архіву")
    lines += ["", "## Покласти в Нишпорку", "",
              "```", f"nysh share import <цей файл{SUFFIX}>", "```", ""]
    if manifest.note:
        lines += ["## Від того, хто зібрав", "", manifest.note, ""]
    pub = manifest.publisher
    if pub.get("handle") or pub.get("contact"):
        who = pub.get("handle") or ""
        contact = f" · {pub['contact']}" if pub.get("contact") else ""
        lines += [f"Зібрав: {who}{contact}", ""]
    if manifest.links:
        lines += ["## Посилання", ""]
        lines += [f"- [{x.get('label') or x.get('url')}]({x.get('url')})"
                  for x in manifest.links]
        lines.append("")
    tryma = [x for x in manifest.links if x.get("role") == "scans"]
    if tryma:
        x = tryma[0]
        lines += [f"Кадри, з яких читано, тримає: [{x.get('label') or x.get('url')}]"
                  f"({x.get('url')}) — по зображення туди.", ""]
    lic = manifest.license.get("text") or "не вказано"
    lines += [f"Ліцензія тексту: {lic}. Зображення в пакет не входять.",
              f"Зібрано: {manifest.tool or 'Нишпорка'}, {manifest.created}."]
    return "\n".join(lines) + "\n"


def _readme_print(manifest: Manifest, pub: dict[str, Any]) -> str:
    """README пакета друкованого видання: номери з адресами першоджерела."""
    raw_ocr = pub.get("ocr")
    ocr: dict[str, Any] = raw_ocr if isinstance(raw_ocr, dict) else {}
    unit = "номер цілком" if pub.get("page_unit") == "issue" else "друкована сторінка"
    lines = [
        f"# {manifest.case.get('title') or manifest.shifra}",
        "",
        "Текстовий шар друкованого видання. Зображень тут немає: сторінки",
        "звіряють із першоджерелом за адресами нижче.",
        "",
        "## Що в теках",
        "",
        f"- `{RUNS_SUB}/<прогін>/NNNN.txt` — одиниця тексту: {unit}, у порядку видання.",
        f"- `{MANIFEST_NAME}` — ключ видання, перелік номерів (`extra.publication`).",
        "",
        "## Звідки текст",
        "",
        f"- текстовий шар: {ocr.get('by') or 'не названо'}"
        + (f" ({ocr['layer']})" if ocr.get("layer") else ""),
        f"- одиниць тексту: {manifest.pages}, рядків: {manifest.decode.get('lines') or 0}",
        "",
        "Текст машинний: цифри, дати й прізвища звіряють із зображенням у",
        "першоджерелі, а не приймають як факт.",
        "",
    ]
    issues = [r for r in pub.get("issues") or [] if isinstance(r, dict)]
    if issues:
        lines += ["## Номери", ""]
        for r in issues:
            where = f" — {r['source_url']}" if r.get("source_url") else ""
            first = f", з одиниці {r['first_page']}" if r.get("first_page") else ""
            lines.append(f"- №{r.get('no', '?')}{first}{where}")
        lines.append("")
    lines += ["## Покласти в Нишпорку", "",
              "```", f"nysh share import <цей файл{SUFFIX}>", "```", ""]
    if manifest.note:
        lines += ["## Від того, хто зібрав", "", manifest.note, ""]
    if manifest.links:
        lines += ["## Посилання", ""]
        lines += [f"- [{x.get('label') or x.get('url')}]({x.get('url')})"
                  for x in manifest.links]
        lines.append("")
    lic = manifest.license.get("text") or "не вказано"
    terms = manifest.license.get("source_terms")
    lines += [f"Ліцензія: {lic}." + (f" Умови джерела: {terms}." if terms else ""),
              f"Зібрано: {manifest.tool or 'Нишпорка'}, {manifest.created}."]
    return "\n".join(lines) + "\n"
