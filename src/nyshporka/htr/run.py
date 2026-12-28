"""▶️ Запуск читання справи: зібрати команду й повести підпроцес.

Раннер живе в іншому інтерпретаторі, тож «запустити читання» — це не виклик
функції, а побудова командного рядка. Усе, що для цього треба знати, зібрано
тут, а не розсіяно по консолі, CLI й агенту: три місця, де рядок команди
збирають окремо, розходяться від першої ж нової опції.

🔴 Модель обирається за письмом, і письмо каже префікс імені, а не розширення.
`.mlmodel` буває двох письм: `skryba_*` — латинка, `diak_*` — кирилиця.
Невідповідність рушія письму дає тихе сміття: текст виходить, впевненість не
падає, і виглядає це як погані скани. Тому вибір моделі не вгадується з теки.

🔴 Тека справи має бути пласкою. `--case-dir` не рекурсивний: тека з підтеками
читається як порожня («у теці немає сторінок jpg»). Це коштувало прогонів, тому
перевіряється до запуску, а не після.
"""
from __future__ import annotations

import contextlib
import os
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from nyshporka.htr.pick import ScriptGuess

_IMG_EXT = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}


#: Запас угору для кропів рядка, частка висоти рядка — за префіксом імені основної моделі.
#: Регент: шов між рядками проходить під виносними літерами скоропису XVI–XVII ст.; із запасом 10 % на власних
#: назвах із друкованих видань бойове читання 53 сторінок дало 69,9 → 75,8 % назв, прочитаних точно (пошуком
#: 95,8 → 95,6 %), і так само для попередньої версії (63,9 → 70,3 %). Для інших моделей не міряно — не вмикати.
PP_LINE_LIFT: dict[str, float] = {"regent_": 0.1}


def pp_line_lift(model: str | Path) -> float:
    """Запас угору для основної моделі читання (0 — без запасу)."""
    name = Path(str(model)).name.lower()
    return next((v for k, v in PP_LINE_LIFT.items() if name.startswith(k)), 0.0)


#: Моделі, що читають лише власні кропи (раннер: `PP_SIDE_PAD_BY_PREFIX`): ні голосом поруч з
#: іншою моделлю, ні основою для голосів. Відмова тут — до оренди машини, у раннері — друга.
OWN_CROPS_PREFIXES = ("melamed_",)


def own_crops(model: str | Path) -> bool:
    """Чи модель ріже рядки інакше за решту, тож читає лише окремим прогоном."""
    return Path(str(model)).name.lower().startswith(OWN_CROPS_PREFIXES)


class ReadError(RuntimeError):
    """Прогін не можна почати — з поясненням, що саме заважає."""


class EngineMissing(ReadError):
    """Середовища рушіїв на цій машині немає або воно неповне — лагодиться `htr.install`."""


@dataclass(frozen=True)
class Plan:
    """Що саме буде запущено. Показується до старту."""

    case_dir: Path
    out_dir: Path
    model: Path
    script: str
    frames: int
    python: Path
    runner: Path
    voice: Path | None = None
    #: Голоси понад другий (`--with latin`): читають ті самі кропи рядків
    #: основної моделі, кожен у свою сестринську теку `<прогін>-<тег>`.
    #: Для мішаного письма це один прохід замість двох прогонів, бо
    #: сегментація — найдорожча частина сторінки — рахується один раз.
    extra_voices: tuple[Path, ...] = ()

    #: Спільний кеш сегментації простору. 🔴 Ставиться звідси, бо простір знає
    #: лише ця сторона: раннер їде в чужому інтерпретаторі й, не отримавши
    #: шляху, кладе кеш поруч із виходом. Тоді другий прогін тієї самої справи
    #: (інша модель, другий голос) не бачить готової сегментації й рахує її
    #: заново — а це найдорожча частина сторінки.
    seg_cache: Path | None = None

    #: Що знайдено про готову сегментацію й чому їй (не) вірять. Порожньо —
    #: кешу не шукали (звичайний прогін). 🔴 Причина мусить дійти до людини:
    #: «кеш є, але з кадрів іншого розміру» і «кешу немає» — різні новини, і
    #: перша означає, що десь поруч лежить прогін по інших кадрах.
    seg_why: str = ""
    #: Чи знайдений кеш визнано придатним. Окремим полем, а не розбором
    #: `seg_why`: текст пишеться для людини й змінюватиметься, а рішення
    #: «сторінка коштує вдвічі дешевше» має триматись на прапорці.
    seg_ready: bool = False

    #: Чим доведене письмо: `fixed` · `genre` · `epoch` · `folder` · `unknown`.
    #: 🔴 Їде в плані, а не лишається в голові того, хто рахував: «кирилиця»
    #: без цього поля читається однаково і як факт з опису справи, і як
    #: здогад з імені теки — а це різниця між прочитаною книгою й текою
    #: правдоподібного сміття.
    script_trust: str = "unknown"
    #: Бокові кадри PDF (`htr.bokovi`): що знайдено (план) чи зроблено
    #: (запуск) — рядок для людини, порожньо — нічого. 🔴 Мусить дійти до людини й агента: без нього
    #: виправлення йшло мовчки, і ніхто не знав, яку справу дочитувати.
    bokovi: str = ""
    script_why: str = ""

    #: 🔴 Файл-лок GPU — властивість теки виходу, а не аргумент виклику.
    #: Дозволити викликачеві передати його означало б дозволити двом шардам
    #: узяти два різні локи, а саме цього лок і не має допустити: два
    #: одночасні проходи сегментації не влазять у пам'ять типової карти, і
    #: прогін не сповільнюється, а завалюється.
    gpu_lock: Path | None = None
    #: 📋 Бланк поклітинно (`--form-cells` раннера): голос `<out>-cells`. Звідки
    #: рішення — `form_why` (прапорець людини чи паспорт справи).
    form_cells: bool = False
    form_why: str = ""
    #: Про клітинки ніхто не сказав ні «так», ні «ні»: якщо прочитане виявиться бланками,
    #: читання дочитує їх саме (`session.read_case`). `form_hint` — підказка до старту.
    form_open: bool = False
    form_hint: str = ""
    #: ↕ Письмо боком (`--vertical` раннера): голос `<out>-vert`, ще прохід по сторінці,
    #: повернутій на 90°. Вмикає людина або поле `vertical` паспорта справи.
    vertical: bool = False
    #: 🧩 «Готові рядки» (`--whole-line` раннера): кожен кадр — уже рядок, без сегментації. Для
    #: кропів, нарізаних пакетом: номери справ у колонці описів (`opysy.dochyt`), клітинки. Один
    #: голос — основна модель: другий на коротких кропах лише подвоїв би час.
    whole_line: bool = False

    @property
    def form_auto(self) -> bool:
        """Клітинки ввімкнув опис справи, а не людина (`cells_auto_warning`)."""
        return self.form_cells and self.form_why.startswith(AUTO_PREFIX)

    @property
    def form_warning(self) -> str:
        return cells_auto_warning(self.form_why) if self.form_auto else ""

    @property
    def voices(self) -> tuple[Path, ...]:
        return tuple(v for v in (self.voice, *self.extra_voices) if v is not None)

    def command(self, *, progress_json: bool = True, case_key: str = "",
                limit: int = 0, pages: str = "", shard: str = "",
                gpu_lock: str = "", gpu_sato: bool = True,
                seg_height: int = 0, voice_batch: int = 0,
                claim: bool = False) -> list[str]:
        """Команда раннера.

        🔴 Важелі ресурсів приймаються звідси, а не зашиті. Раннер має їх
        десятками, але машина в читача одна й невідома нам: 4 ГБ відеопам'яті
        чи 24, шість ядер чи два, справа на 30 аркушів чи на три тисячі. Без
        цих ручок єдиною відповіддю на «не тягне» лишалось би «купіть іншу
        карту», і саме так найдовша робота ставала найкрихкішою.
        """
        cmd = [str(self.python), str(self.runner),
               "--case-dir", str(self.case_dir),
               "--out-dir", str(self.out_dir),
               "--model", str(self.model),
               "--script", self.script]
        lift = pp_line_lift(self.model)
        if lift:
            # ⬆ Запас угору для виносних літер: вмикає модель, а не людина.
            cmd += ["--pp-line-lift", f"{lift:g}"]
        if self.seg_cache is not None:
            cmd += ["--seg-cache-dir", str(self.seg_cache)]
        if self.voices:
            cmd += ["--models", ",".join(str(v) for v in self.voices)]
        if case_key:
            cmd += ["--case-key", case_key]
        if limit:
            cmd += ["--limit", str(limit)]
        if pages:
            cmd += ["--pages", pages]
        if shard:
            cmd += ["--shard", shard]
            if claim:
                # 🧲 Лише разом із шардом: без `--shard` прапорець у раннері
                # не діє, і тиха «динаміка» без ефекту була б невимовною.
                cmd.append("--claim")
        if gpu_lock:
            cmd += ["--gpu-lock", gpu_lock]
        if not gpu_sato:
            # ⚠ Прапорець знімає sato З карти, а не з розрахунку: вихід
            # еквівалентний, змінюється лише те, чим він рахується. Це має
            # значення при шардингу — на карті найдорожча фаза йде під локом,
            # і три процеси стають у чергу замість паралельної роботи.
            cmd.append("--no-gpu-sato")
        if seg_height:
            cmd += ["--seg-height", str(seg_height)]
        if voice_batch > 1:
            # 🎙 Батч другого голосу: удвічі дешевший Дяк ціною ~1% символів у
            # його теці (замір на 233 рядках — див. `kraken_decode_crops`).
            # 0/1 = не передавати: дефолт вирішує раннер, і звірка з еталоном
            # лишається доступною.
            cmd += ["--voice-batch", str(voice_batch)]
        if self.form_cells:
            cmd.append("--form-cells")
        if self.vertical:
            cmd.append("--vertical")
        if self.whole_line:
            cmd.append("--whole-line")
        if progress_json:
            cmd.append("--progress-json")
        return cmd

    def as_dict(self) -> dict[str, object]:
        return {"case_dir": str(self.case_dir), "out_dir": str(self.out_dir),
                "model": self.model.name, "voice": self.voice.name if self.voice else "",
                "voices": [v.name for v in self.voices],
                "script": self.script, "frames": self.frames,
                "script_trust": self.script_trust, "script_why": self.script_why,
                "bokovi": self.bokovi, "form_cells": self.form_cells,
                "form_why": self.form_why, "form_auto": self.form_auto,
                "form_warning": self.form_warning, "form_hint": self.form_hint,
                "vertical": self.vertical, "whole_line": self.whole_line}

    # ── шарди ────────────────────────────────────────────────────────────────
    def shards(self, workers: int = 1, *, device: str = "", dynamic: bool = True,
               **kw: object) -> tuple[list[list[str]], list[str]]:
        """Команди N процесів і застереження до них.

        🔴🔴 Три прапорці народжуються й помирають разом, і саме тому вони тут,
        а не в руках викликача. `--shard` без спільного `--gpu-lock` на одній
        карті не сповільнює прогін — він його завалює: два одночасні проходи
        сегментації не влазять у пам'ять типової карти. А без `--no-gpu-sato`
        шардинг здебільшого не дає нічого: найдорожча фаза сторінки йде під
        локом, і процеси стають у чергу замість паралельної роботи.

        Доти ці три важелі можна було подати поодинці, і найпоширеніша помилка
        була виразною — застереження в командному рядку її лише називало.
        Приймаючи одне число, ми робимо її невимовною.

        ⚠ На процесорі шарди згортаються до одного: там вони не діляться
        картою, а б'ються за ті самі ядра, тобто платять переключенням
        контексту й не виграють нічого.

        🍎 На карті Apple (`mps`) шарди мають сенс, як на CUDA: мережі йдуть на
        карті, а процесорна геометрія сторінки (~0.7 с) молотиться паралельно.
        Замір 17.11.2026, M5 Pro, 16 кадрів, Писар + Дяк голосом: 1 процес
        106 с, 2 — 63 с, 3 — 55 с, 4 — 56 с; тексти 1685/1685 рядків тотожні.
        Sato тут лишається НА карті (75 с проти 79 без неї при двох шардах): на
        MPS він не під локом і коштує сотні мілісекунд на процесорі.
        """
        notes: list[str] = []
        n = max(1, int(workers or 1))
        dev = str(device or "")
        on_card = dev.startswith("cuda") or dev == "mps"
        if n > 1 and not on_card:
            notes.append(
                f"шарди згорнуто до одного: на «{device or 'cpu'}» вони не "
                f"діляться карткою, а змагаються за ті самі ядра")
            n = 1
        # 🔴 Лок карти ставиться Й ОДИНОЧНОМУ прогону.
        #
        # Доти гілка `n == 1` віддавала команду БЕЗ `--gpu-lock` — тобто саме
        # той випадок, з якого прийшов звіт («запустив 2 справи, вони почались
        # паралельно»), лишався незахищеним: `workers.ReadArgs.workers` типово
        # дорівнює одиниці. Черга в застосунку сюди не дістає взагалі — вона не
        # бачить прогонів, запущених із командного рядка, а карта в них спільна.
        lock = str(self.gpu_lock or (self.out_dir / "_gpu.lock"))
        if n == 1:
            return [self.command(gpu_lock=lock, **kw)], notes  # type: ignore[arg-type]
        # 🧲 `dynamic` — сторінки розбираються клеймами, а не зрізом `[k::n]`:
        # хвіст статичного зрізу — 12–20% роботи (std160 05.09.2026). Вимикач
        # лишається для відкату й для звірок зі старими прогонами.
        apple = dev == "mps"
        cmds = [self.command(shard=f"{k + 1}/{n}", gpu_lock=lock,
                             gpu_sato=apple, claim=dynamic, **kw)  # type: ignore[arg-type]
                for k in range(n)]
        notes.append(
            f"{n} процеси під одним локом карти Apple; sato лишається на карті"
            if apple else
            f"{n} процеси під одним локом карти; sato знято з карти — виграш "
            f"дає саме поєднання, не шардинг сам собою")
        return cmds, notes


def count_frames(case_dir: Path) -> int:
    """Кадри прямо в теці. Підтеки не рахуються — їх не бачить і раннер."""
    if not case_dir.is_dir():
        return 0
    return sum(1 for p in case_dir.iterdir()
               if p.is_file() and p.suffix.lower() in _IMG_EXT)


def _has_subdirs_with_frames(case_dir: Path) -> list[str]:
    out = []
    for d in case_dir.iterdir():
        if d.is_dir() and any(p.suffix.lower() in _IMG_EXT
                              for p in d.iterdir() if p.is_file()):
            out.append(d.name)
    return out


def model_dirs() -> list[Path]:
    """Де шукати ваги — за спаданням довіри.

    1. **Кеш паків** — те, що завантажив застосунок і звірив за sha256.
    2. **Тека простору** (`data/spotter/models`) — те, що людина поклала сама:
       власний файн-тюн, ваги з чужого релізу, модель, натренована вчора.

    🔴 Друге джерело обов'язкове, і це не поступка. Дослідник, у якого ваги вже
    лежать, інакше мусив би або качати те саме вдруге, або відмовитись від
    застосунку — при тому, що його власна модель нерідко краща за роздавану.
    Звірку хешем це не послаблює: пак, який приніс застосунок, перевіряється
    завжди, а про модель, покладену вручну, ми чесно кажемо, звідки вона.
    """
    from nyshporka.core.workspace import WorkspaceError, workspace
    from nyshporka.setup import packs

    out = [packs.target_dir("model")]
    with contextlib.suppress(WorkspaceError):
        out.append(workspace().spotter / "models")
    return [d for d in out if d.is_dir()]


#: Файл, у якому дослідник називає бойові ваги за письмом.
PRODUCTION_NAME = "PRODUCTION.json"

#: Хвіст версії в імені: `pysar_cyr_v17.pt`, `skryba_f792_v6.mlmodel`,
#: `diak_cyr_v6.safetensors`.
_VER_RE = re.compile(r"_v(\d+)[a-z]*\.(?:pt|mlmodel|safetensors)$", re.IGNORECASE)


def production_choice() -> dict[str, str]:
    """Письмо → ім'я бойової моделі, як його назвав дослідник.

    🔴 Без цього файлу вибір падає на «найновішу за іменем», а «найновіша» ≠
    «найкраща»: у дослідницькому конвеєрі бойовою двічі лишалась не остання
    версія, бо пізніші програвали на голдовому зрізі. Мовчки взяти останню
    означає читати справу гіршою моделлю й не знати про це.
    """
    import json

    for d in model_dirs():
        p = d / PRODUCTION_NAME
        if not p.is_file():
            continue
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out = {}
        for script, row in (raw.get("production") or {}).items():
            name = (row or {}).get("model") if isinstance(row, dict) else row
            if name:
                out[str(script)] = str(name)
        if out:
            return out
    return {}


def production_voice() -> dict[str, str]:
    """Письмо → ім'я другого голосу, як його назвав дослідник (`voice`).

    Поле необов'язкове: без нього голосом стає найвища версія kraken-моделі
    того самого письма. Його поява — це рішення про Дяка-Літописця: він
    випущений як нове покоління Дяка (`diak_cyr_v6`), і «найвища версія» його й
    так обере, але рішення людини має бути записане, а не випливати з номера.
    """
    import json

    for d in model_dirs():
        p = d / PRODUCTION_NAME
        if not p.is_file():
            continue
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out = {str(script): str(row["voice"])
               for script, row in (raw.get("production") or {}).items()
               if isinstance(row, dict) and row.get("voice")}
        if out:
            return out
    return {}


def _version_of(path: Path) -> int:
    m = _VER_RE.search(path.name)
    return int(m.group(1)) if m else -1


def local_models() -> list[Path]:
    """Ваги, покладені людиною поруч із дослідженням.

    🔴 Збіг імені з паком не виключає файл. Спершу тут стояв такий фільтр — і
    він робив невидимими саме бойові ваги: `pysar_cyr_v17.pt` є в переліку
    паків, але сам пак не завантажений (реліз ще не складено), тож модель, яка
    лежить у людини на диску, зникала з вибору, а читання тихо падало на
    старішу версію. Дублікати прибираються потім, за шляхом.
    """
    from nyshporka.core.workspace import WorkspaceError, workspace

    try:
        d = workspace().spotter / "models"
    except WorkspaceError:
        return []
    if not d.is_dir():
        return []
    from nyshporka.htr import manifest as M

    return sorted(p for p in d.iterdir() if p.suffix.lower() in M.MODEL_SUFFIXES)


def pick_model(script: str, *, second_voice: bool = False) -> tuple[Path, Path | None]:
    """Модель під письмо (+ другий голос, якщо просять і якщо він є).

    Другий голос — не «краще про всяк випадок»: CTC (Дяк) прив'язаний до
    пікселів і калічить локально, зберігаючи корінь, тоді як PARSeq має
    внутрішню мовну модель і підставляє правдоподібне слово. Тобто вони
    помиляються ПО-різному, і саме тому другий голос витягує те, чого перший
    не бачить.
    """
    from nyshporka.htr import manifest as M
    from nyshporka.setup import packs

    man = M.active()
    # (шлях, письмо, рушій, замінений) — паки й локальні ваги в одному переліку.
    cands: list[tuple[Path, str, str, bool]] = []
    for pack in packs.catalog():
        # Спеціаліста автомат не бере: його вмикає людина (`--model`, `--with`).
        if not pack.specialist and packs.verify(pack):
            cands.append((packs.path_of(pack), pack.script, pack.engine, pack.superseded))
    seen = {c[0] for c in cands}
    named_files = {*production_choice().values(), *production_voice().values()}
    for path in local_models():
        if path in seen:
            continue
        if packs.is_specialist_file(path.name) and path.name not in named_files:
            continue
        eng = man.engine_for_model(path.name)
        if eng is not None:
            cands.append((path, eng.script, eng.kind, False))

    if not cands:
        raise ReadError(
            "жодної моделі письма не знайдено — `nysh models get`, або покладіть "
            "власні ваги у `<простір>/data/spotter/models`. Без ваг читати "
            "нічим: рушій є, моделі немає.")

    # Порядок вибору: назване дослідником → не замінений пак → найвища версія.
    # Сортуємо спадно, тож перший підхожий кандидат і є найкращий із наявних.
    # 🔴 «Не замінений» стоїть ПЕРЕД версією, бо номер між родинами не
    # порівнюється: `skryba_pp_v3` — нове покоління, а за номером програвала б
    # `skryba_f792_v6`.
    named = production_choice()
    named_voice = production_voice()
    cands.sort(key=lambda c: (c[0].name in (named.get(c[1], ""), named_voice.get(c[1], "")),
                              not c[3], _version_of(c[0])),
               reverse=True)

    main: Path | None = None
    voice: Path | None = None
    for path, scr, kind, _old in cands:
        if scr != script:
            continue
        if kind == "parseq" and main is None:
            main = path
        elif kind == "kraken" and voice is None:
            voice = path
    # Для латинки основний рушій — kraken (Скриба), другого голосу немає.
    if main is None:
        main, voice = voice, None
    if main is None:
        have_str = ", ".join(sorted({f"{c[0].name} ({c[1]})" for c in cands}))
        raise ReadError(
            f"немає моделі для письма «{script}». Є: {have_str}. "
            f"Довантажити: `nysh models get`.")
    return main, (voice if second_voice else None)


def guess_script(case_dir: Path, hint: str = "") -> str:
    """Письмо справи одним словом. Підказка від людини сильніша за здогад.

    Сам висновок робить `htr.pick`: він дивиться спершу в опис справи, потім у
    жанр і роки, і лише в останню чергу — в ім'я теки. Доти тут стояв самий
    розбір імені, тобто найслабша з чотирьох ознак працювала як єдина.

    🔴 Коли не сказати нічого, повертається `cyrillic` — але це не «письмо
    визначено». Це остання підстава читати хоч чимось, і саме тому повний
    висновок разом із рівнем довіри везе `guess_script_full()`: план мусить
    сказати людині, що письмо вгадано, бо помилка тут дає не збій, а
    правдоподібне сміття.
    """
    return guess_script_full(case_dir, hint).script or "cyrillic"


def guess_script_full(case_dir: Path, hint: str = "") -> ScriptGuess:
    """Письмо + рівень довіри + причина. `unknown` лишається `unknown`."""
    from nyshporka.htr import pick

    return pick.guess_script_for_dir(case_dir, hint)


def model_tag(model: str | Path) -> str:
    """Суфікс теки прогону іншою моделлю: `skryba_f792_v6.mlmodel` → `skryba_v6`.

    Те саме правило, за яким раннер називає теки голосів (`<вихід>-diak_v4`),
    тож перечитування Скрибою й голос Скриби лягають під одне ім'я.
    """
    return (Path(model).stem.replace("pysar_cyr_", "").replace("diak_cyr_", "diak_")
            .replace("skryba_f792_", "skryba_"))


def resolve_model(spec: str) -> tuple[Path, str]:
    """Явно названа модель → (шлях до ваг, письмо).

    `spec` — шлях до файла, ім'я ваг у теках моделей (`model_dirs`) або письмо
    (`latin`, `cyrillic`) — тоді це бойова модель письма, як у `--with`. Доти
    `--model latin` відмовляв «модель не знайдена», хоч `--with latin` і
    довідка обгортки хмарного заходу це слово приймали (05.10.2026). Письмо бере
    маніфест рушіїв за префіксом імені, а не здогад із теки справи: для
    перечитування іншою моделлю саме модель і є рішенням людини про письмо.
    """
    from nyshporka.htr import manifest as M

    if spec.strip().lower() in ("latin", "cyrillic"):
        path, _voice = pick_model(spec.strip().lower())
        return path.resolve(), spec.strip().lower()
    path = Path(spec).expanduser()
    if not path.is_file():
        hits = [d / spec for d in model_dirs() if (d / spec).is_file()]
        if not hits:
            raise ReadError(f"модель «{spec}» не знайдена ні як файл, ні в теках моделей "
                            f"({', '.join(str(d) for d in model_dirs())})")
        path = hits[0]
    eng = M.active().engine_for_model(path.name)
    if eng is None:
        raise ReadError(f"{path.name}: маніфест рушіїв не знає такої моделі — письмо невідоме")
    return path.resolve(), eng.script


def foreign_reading(out_dir: Path, weights: Path) -> str:
    """Модель ІНШОГО письма, чиє читання вже лежить у `out_dir`; "" — немає.

    🔴 Головна тека справи належить її першому читанню. Доти теку обирало
    лише питання «чи названа модель відрізняється від бойової», а вміст теки
    ніхто не питав: `--model skryba_pp_v3 --script latin` — бойова латинка,
    отже «звичайний прогін», — ліг у головну теку `op6-spr-79` поверх
    кириличного Писаря, і раннер мовчки відклав його в `_prev_`, де той
    випав із реєстру (05.10.2026). Нова версія моделі ТОГО САМОГО письма —
    звичайне перечитування в ту саму теку, як і було.
    """
    from nyshporka.cloud.verify import read_meta
    from nyshporka.htr import manifest as M

    name = Path(str(read_meta(Path(out_dir)).get("model") or "")).name
    if not name or name == Path(weights).name:
        return ""
    man = M.active()
    have = man.engine_for_model(name)
    want = man.engine_for_model(Path(weights).name)
    if have is not None and want is not None and have.script == want.script:
        return ""
    return name


def resolve_voices(specs: Sequence[str], *, main: Path,
                   have: Sequence[Path] = ()) -> tuple[Path, ...]:
    """Додаткові голоси з `--with`: письмо (`latin`) або ім'я ваг.

    Письмо дає бойову модель цього письма — для латинки це Скриба. Голос, що
    збігся з основною моделлю чи вже взятим голосом, пропускається.

    🔴 Лише за PARSeq- чи PP-основою (`.safetensors`: Регент, Скриба PPv4):
    ансамбль у раннері живе в цих двох гілках, а за класичною kraken-основою
    (`.mlmodel`) `--models` він ігнорує з попередженням у лозі — тобто людина
    чекала б теку голосу, а на диску її не було б. За PP-основою голос —
    PP-OCRv6 або kraken (PARSeq-голосу PP-гілка не тримає).
    """
    specs = [s.strip() for s in specs if s and s.strip()]
    if not specs:
        return ()
    from nyshporka.htr import manifest as M

    man = M.active()

    def _kind(p: Path) -> str | None:
        # Маніфест зараховує `.safetensors` до kraken (той самий пакет, ≥ 7.1),
        # а раннер читає їх своєю PP-гілкою — і саме вона вміє голоси.
        return "ppocr" if p.suffix.lower() == ".safetensors" else \
            man.kind_for_suffix(p.suffix)

    if own_crops(main):
        raise ReadError(f"{main.name} ріже рядки інакше за інші моделі, тож голосів поруч не тримає: "
                        f"решту моделей — окремим прогоном")
    base = _kind(main)
    if base not in ("parseq", "ppocr"):
        raise ReadError(
            f"додатковий голос можна дати лише прогону з основою PARSeq (Писар) чи "
            f"PP-OCRv6 (Регент, Скриба PPv4, Літописець), а основна модель тут — "
            f"{main.name}. Для неї це окремий прогін `--model`.")
    out: list[Path] = []
    taken = {main.resolve(), *(Path(h).resolve() for h in have)}
    for spec in specs:
        if spec in ("latin", "cyrillic"):
            path, _ = pick_model(spec)
        else:
            path, _ = resolve_model(spec)
        if path.resolve() in taken:
            continue
        if own_crops(path):
            raise ReadError(f"{path.name} ріже рядки інакше за {main.name}, тож голосом поруч не "
                            f"читає: окремий прогін `--model {path.name}`")
        if base == "ppocr" and _kind(path) == "parseq":
            # PP-гілка раннера читає голоси PP-OCRv6 і kraken; PARSeq-голосу за
            # нею немає — раннер відмовив би вже на машині, після оренди
            raise ReadError(
                f"голос {path.name} (PARSeq) за PP-основою {main.name} не "
                f"підтримано: лише PP-OCRv6 і kraken-голоси")
        taken.add(path.resolve())
        out.append(path)
    return tuple(out)


def seg_cache_dir(case_dir: Path, derived: Path) -> Path:
    """Тека кешу сегментації справи.

    Кеш спільний на простір і на справу, а не на прогін: сенс він має рівно
    тоді, коли ту саму справу читає друга модель — або коли з неї ріжуть кропи
    для трену (`train.cut`), і ті мусять бути тими самими, що бачив рушій.
    Формула одна й тут: другий екземпляр у лабораторії розійшовся б із цим
    мовчки, і кеш «не знаходився б».
    """
    import hashlib

    case = Path(case_dir)
    slug = re.sub(r"[^\w.\-]+", "_", case.name)[:60]
    stamp = hashlib.blake2b(str(case).lower().encode("utf-8"),
                            digest_size=4).hexdigest()
    return derived / "htr_seg" / f"{slug}__{stamp}"


def plan(case_dir: str | Path, *, out_dir: str | Path = "", script: str = "",
         second_voice: bool = True, model: str = "",
         seg_cache: str | Path = "", also: Sequence[str] = (),
         zone: bool = False, fix_sideways: bool = False,
         form_cells: bool | None = None, whole_line: bool = False,
         vertical: bool | None = None) -> Plan:
    """Зібрати план прогону або пояснити, чого бракує.

    `model` — перечитати справу ЯВНО названою моделлю (напр. Скрибою, коли
    кирилична справа виявилась наполовину латинкою). Тоді письмо — від моделі,
    другого голосу немає, а вихід за замовчуванням — `<справа>-<тег>`: раннер
    відмовляється мішати рушії в одній теці.

    `seg_cache` — тека готової сегментації (напр. забраної з хмари разом із
    першим прогоном). Без неї береться спільний кеш простору.

    `also` — додаткові голоси тим самим проходом (`latin` → Скриба поруч із
    Писарем і Дяком), див. `resolve_voices`.

    `zone` — тека лише з коренів справ простору (`htr_store.under_raw`). Так
    кличе застосунок (`read.plan`, `read.start` у черзі демона): шлях там
    приходить із браузера, а план не лише читає теку, а й пише в неї (PDF
    розгортається в кадри). Командний рядок (`nysh read <тека>`) гарду не
    ставить навмисно: там теку називає сама людина у своєму терміналі
    (аудит 29.09.2026 — доти гард, описаний у `under_raw`, на черзі не стояв).

    `form_cells` — бланк поклітинно. `None` — як каже паспорт справи (поле
    `form` у `_source.json`); `True`/`False` — явне слово людини.

    `vertical` — ще голос письма боком; `None` — як каже поле `vertical` паспорта.

    `fix_sideways` — розгорнути бокові кадри PDF і відкласти прочитане з них
    (`htr.bokovi`). Лише для запуску: без нього план тільки каже, скільки
    кадрів лежить боком, — `--dry-run` і `read.plan` нічого не змінюють.
    """
    from nyshporka.core.workspace import workspace
    from nyshporka.htr import env as E
    from nyshporka.setup import doctor as doc

    if zone:
        from nyshporka import htr_store as S

        raw = str(case_dir or "").strip()
        inside = S.under_raw(raw) if raw else None
        if inside is None:
            raise ReadError(
                f"теки «{raw}» немає серед матеріалів простору. Читати із "
                f"застосунку можна лише те, що лежить у `data/raw` або в "
                f"оголошених коренях — додати корінь можна в «Налаштування → "
                f"Корені справ»")
        case_dir = inside
    case = Path(case_dir).expanduser().resolve()
    if not case.is_dir():
        raise ReadError(f"теки немає: {case}")
    frames = count_frames(case)
    bokom = ""
    if frames:
        # Кадри, які версія до 0.27 розгорнула з повернутих сторінок PDF боком,
        # і прочитане з них: на запуску відкладається, і читання дочитує ці
        # сторінки; план лише каже про них.
        from nyshporka.htr import bokovi

        bokom = bokovi.rozvernuty(case, plan=not fix_sideways).message()
    if not frames:
        # 🔴 Справа з Commons приходить одним PDF, і `look` бачив «один PDF, 321
        # стор.», а `read` казав «зображень немає» — людині лишалось розбирати
        # PDF самій. Розгортаємо тут, у нумерації, яку доводить переглядач.
        from nyshporka.htr import pdfpage

        if pdfpage.case_pdfs(case):
            pdfpage.vytiahnuty_kadry(case)
            frames = count_frames(case)
    if not frames:
        nested = _has_subdirs_with_frames(case)
        if nested:
            raise ReadError(
                f"у самій теці кадрів немає, вони в підтеках "
                f"({', '.join(nested[:4])}). Читання не рекурсивне — вкажіть "
                f"підтеку або зберіть кадри в одну пласку теку.")
        raise ReadError(f"у теці {case} немає зображень сторінок")

    venv = doc.engine_venv()
    rep = E.inspect_cached(venv)
    if not rep.ok or rep.python is None:
        why = "; ".join(rep.problems) or (
            f"бракує: {', '.join(rep.missing)}" if rep.missing else "не зібране")
        raise EngineMissing(f"середовище рушіїв не готове ({why}) — `nysh htr install`")

    ws = workspace()
    # 🔴 Не `case.name`: у двох фондах є `spr-145`, і друга писала б поверх першої.
    from nyshporka.htr.runname import run_name

    stem = run_name(case, case_key_for(case)[0])
    if model:
        weights, scr = resolve_model(model)
        voice = None
        trust, why = "fixed", f"письмо моделі {weights.name}"
        default_out = ws.htr_reports / f"{stem}-{model_tag(weights)}"
    else:
        if script.strip().lower() == "hebrew":
            # 🔴 Без цього підказка, якої `pick` не знає, мовчки ставала здогадом, і книгу
            # читала кирилична пара: правдоподібне сміття замість відмови.
            raise ReadError("івритське письмо читає лише явно названа модель: `--model <ваги Меламеда>`; "
                            "без неї сюди пішла б кирилична пара")
        guess = guess_script_full(case, script)
        scr = guess.script if guess.script in ("latin", "cyrillic") else "cyrillic"
        weights, voice = pick_model(scr, second_voice=second_voice)
        trust, why = guess.trust, guess.why
        default_out = ws.htr_reports / stem
        if foreign_reading(default_out, weights):
            # Головна тека вже зайнята читанням іншого письма — не чіпаємо її.
            default_out = ws.htr_reports / f"{stem}-{model_tag(weights)}"
    extra = resolve_voices(also, main=weights, have=[voice] if voice else [])
    runner = Path(__file__).resolve().parent / "runner.py"
    out = Path(out_dir) if out_dir else default_out
    seg = Path(seg_cache).expanduser() if seg_cache else seg_cache_dir(case, ws.derived)
    seg_why, seg_ready = "", False
    if model and not seg_cache:
        # 🔴 Перечитування — єдиний випадок, коли готова сегментація справді є
        # і справді варта пошуку: на ній сторінка коштує лише розпізнавання
        # (18.4 → 9.1 с/стор). Шукаємо ОБИДВА місця — привезене з хмари й
        # локальний кеш простору — і беремо повніший.
        #
        # 🔴 Непридатний кеш НЕ підставляється: кеш, знятий із кадрів іншого
        # розміру, дає кропи не з тих місць без жодної помилки. Тоді лишаємо
        # звичайну адресу кешу простору — раннер сегментує наново й запише
        # туди своє.
        from nyshporka.htr import seg as SEG

        found = SEG.inspect(case, base_out=ws.htr_reports / stem,
                            derived=ws.derived)
        seg_why, seg_ready = found.why, found.usable
        if found.usable and found.path is not None:
            seg = found.path
    # 🔴🔴 Лок карти — НА ПРОСТІР, а не на прогін.
    #
    # Доти він лежав у теці виходу (`out/_gpu.lock`), тобто в кожного прогону
    # був СВІЙ файл — і два прогони не виключали одне одного взагалі. Правило,
    # яке цей лок утілює, сформульоване поруч, у `Plan.shards`: два одночасні
    # проходи сегментації не влазять у пам'ять типової карти й ЗАВАЛЮЮТЬ прогін.
    # Всередині одного прогону воно діяло, між двома — ні (звіт користувача
    # 29.08.2026: дві справи почались паралельно замість того, щоб стати чергою).
    #
    # ⚠ Лок один на простір, без розрізнення карт. Дві карти в машині цієї
    # авдиторії — рідкість, а ціна помилки несиметрична: зайва серіалізація
    # коштує часу, брак її — завалений прогін на годину роботи.
    # ⚠ Черга в застосунку (`daemon.workers._READ_GATE`) цього не заміняє: вона
    # не бачить прогонів, запущених із командного рядка, а карта в них спільна.
    lock_dir = ws.derived / "htr_lock"
    lock_dir.mkdir(parents=True, exist_ok=True)
    form_on, form_why = _form_choice(case, form_cells)
    return Plan(case_dir=case, out_dir=out, model=weights, script=scr,
                frames=frames, python=rep.python, runner=runner, voice=voice,
                extra_voices=extra, seg_cache=seg, gpu_lock=lock_dir / "gpu.lock",
                script_trust=trust, script_why=why, seg_why=seg_why,
                seg_ready=seg_ready, bokovi=bokom,
                form_cells=form_on, form_why=form_why,
                form_open=(form_cells is None and not form_on and not whole_line
                           and form_of_case(case) != "false"),
                form_hint="" if whole_line else cells_hint(case, form_cells),
                vertical=not whole_line and vertical_choice(case, vertical),
                whole_line=whole_line)


def vertical_choice(case_dir: Path, asked: bool | None) -> bool:
    """Чи читати письмо боком: слово людини, а без нього — поле `vertical` паспорта."""
    return _passport(case_dir).get("vertical") is True if asked is None else asked


def _passport(case_dir: Path) -> dict[str, Any]:
    """Опис справи (`_source.json`; для теки `pages/` — рівнем вище) або порожньо."""
    try:
        from nyshporka.cases.register import read_sidecar

        got = read_sidecar(Path(case_dir))
    except Exception:
        return {}
    return got if isinstance(got, dict) else {}


def form_of_case(case_dir: Path) -> str:
    """Поле `form` паспорта справи: порожньо — не бланк; `true` чи ім'я шаблону;
    `false` — бланка тут немає, навіть якщо опис схожий на акти (`civil_acts_why`)."""
    got = _passport(case_dir).get("form")
    if got is True:
        return "true"
    if got is False:
        return "false"
    return str(got).strip() if isinstance(got, str) else ""


#: Акти цивільного стану — запис про подію на окремому бланку з полями (ЗАГС,
#: РАГС, РАЦС). Слова з назви чи типу справи, як їх пишуть описи фондів.
_CIVIL_ACTS = re.compile(
    r"(цивільн|громадянськ|гражданск)\w*\s+стан|\b[зр]агс|\bрацс|\bакт\w*\s+запис|"
    r"\bзапис\w*\s+акт", re.IGNORECASE)
#: Радянський фонд: шифра з «Р-»/«R-» (українські архіви так позначають фонди після 1917).
_SOVIET_FOND = re.compile(r"(^|[\s/.-])[RР]-?\d", re.IGNORECASE)
#: «Книга реєстрації актів про народження» — так радянські РАЦС звуться в описах без слів
#: «цивільного стану». Доказ лише разом із радянським фондом і роком: так само названо
#: й церковні метрики (ДАЧвО ф.1245, 1894).
_REGISTERED_ACTS = re.compile(
    r"(реєстрац|регистрац)\w*\s+((відновлен|поновлен|восстановлен)\w*\s+)?акт", re.IGNORECASE)
#: Книга подій людей — народжень, шлюбів, смертей (`cells_hint`).
_EVENTS = re.compile(r"народж|рожд|смерт|шлюб|\bбрак|розлуч|развод", re.IGNORECASE)
_EVENT_BOOK = re.compile(r"книг|реєстрац|регистрац|запис|\bакт|метрич", re.IGNORECASE)
#: Алфавітний покажчик чи журнал — список імен, а не бланки актів. «Книга актів із
#: алфавітом», «… та алфавітний покажчик» — бланки з покажчиком, їх це не стосується.
_INDEX = re.compile(r"\b(алфав|покажчик|указател)\w*", re.IGNORECASE)
_WITH_INDEX = re.compile(r"(\b(з|зі|із|с|со|та|і|и|є|есть|наявний|имеется)|&)\s+((іменн|именн|алфавітн|алфавитн)\w*\s+)?$",
                         re.IGNORECASE)
#: «Опис книг РАЦС», «перелік книг актових записів» — теж список. Саме «опис» не
#: годиться: це й частина шифри.
_LISTING = re.compile(r"\b(опис|перелік|перечень)\s+(книг|справ)", re.IGNORECASE)
#: Папери ПРО реєстрацію актів, а не самі бланки: листування, циркуляри, звіти РАЦС.
_PAPERS = re.compile(r"\b(листуван|переписк|циркуляр|інструкц|инструкц|розпорядж|распоряж"
                     r"|протокол|доповідн|докладн)\w*"
                     # «Наказне», «Приказчиковская с/р», «Звітний рік» — не папери
                     r"|\b(наказ|приказ|звіт|отч[её]т)(и|у|ів|ами|ом|ы|а|ов|ність|ності|ность|ности)?\b",
                     re.IGNORECASE)
#: Рік у назві справи. Не рік: частина шифри (`Р-5899-1-1924`, `315/1924`), номер після «ф.»,
#: «оп.», «спр.», «№», число аркушів і рік копії чи зйомки («копія 1925», «оцифровано 2019»).
_TITLE_YEAR = re.compile(
    r"(?<![\w/-])(1[4-9]\d\d|20\d\d)(?!\d|/|-\d+-\d|\s*(?:арк|л\.|лист(?!опад)|стор(?:\.|ін)|кадр"
    r"|(?-i:с\.(?!\s*[А-ЯІЇЄҐA-Z]))))", re.IGNORECASE)
_NUMBER_LABEL = re.compile(
    r"(№|\b(ф|оп|од|зб|спр|фонд|опис|справа|дело|д)\.?"
    r"|\b(?:копі[яїюй]|копи[яиюй]|(?:оциф|зйомк|съ[её]мк|(?:мікро|микро)?ф[іи]льм)\w*)\.?)\s*$", re.IGNORECASE)
_TITLE_KEYS = ("title", "title_uk", "title_ru")
CIVIL_ERA = 1919


def _joined(src: dict[str, Any], *keys: str) -> str:
    return " ".join(str(src.get(k) or "") for k in keys)


def _year_from(src: dict[str, Any]) -> int:
    """Перший рік справи: `year_from` паспорта, а без нього — перший рік у назві."""
    try:
        year = int(src.get("year_from") or 0)
    except (TypeError, ValueError):
        year = 0
    if year:
        return year
    for key in _TITLE_KEYS:
        title = str(src.get(key) or "")
        for m in _TITLE_YEAR.finditer(title):
            if not _NUMBER_LABEL.search(title[:m.start()]):
                return int(m.group(1))
    return 0


def _is_index(src: dict[str, Any]) -> bool:
    """Назва чи тип справи кажуть, що це не бланки: покажчик, опис чи перелік книг, листування."""
    for key in (*_TITLE_KEYS, "doc_type"):
        text = str(src.get(key) or "")
        if _LISTING.search(text) or _PAPERS.search(text) or any(not _WITH_INDEX.search(text[:m.start()]) for m in _INDEX.finditer(text)):
            return True
    return False


def _latin_book(src: dict[str, Any], *, soviet: bool) -> bool:
    """Книга латинкою з нерадянського фонду — клітинок не вмикати й не радити.

    «Акти гражданского состояния» 1920–1930-х у польських і румунських фондах — або
    книги з графами, де клітинки дають уламки слів, або румунський бланк, де вони не
    додають нічого до звичайного читання (заміри 25.12.2026 — `form_text`)."""
    return not soviet and str(src.get("script") or "").strip().lower() == "latin"


def civil_acts_why(src: dict[str, Any]) -> str:
    """Чому справа — книга радянських актів цивільного стану (порожньо — ні).

    На таких книгах (бланк акта з полями, заповнений від руки) книжкова
    сегментація губить більшість рукописних значень, а клітинки їх підбирають:
    ДАІФО Р-2521 (1940-ві, замір 26.10.2026) — 61 % слів звичайним читанням,
    67 % клітинками, 85 % обома голосами разом. Тому для них голос клітинок
    вмикається сам, і людині не треба знати, що такий режим є.

    🔴 Лише за описом справи, не за виглядом сторінки. Метрична книга XIX ст. —
    теж друкована таблиця, і сітка на ній знаходиться на кожній сторінці (замір
    06.11.2026, п'ять справ ДАЧО, ЦДІАЛ, ДАВО, ДАІФО: 10–170 клітинок), але графа
    там висока, на кілька рядків руки, і клітинки читають її гірше за звичайну
    сегментацію (галицька метрика: 38 % проти 81 %). Жодна ознака самої сітки —
    висота клітинки, число граф у рядку, довжина прочитаних рядків — актів від
    метрик не відділяє: на 1 700 сторінках актів і метрик хвости перекривались.
    """
    text = _joined(src, *_TITLE_KEYS, "doc_type")
    soviet = bool(_SOVIET_FOND.search(_joined(src, "fond", "shifra", "case_key")))
    year = _year_from(src)
    if not _CIVIL_ACTS.search(text) and not (
            soviet and year >= CIVIL_ERA and _REGISTERED_ACTS.search(text)):
        return ""
    if not soviet and year < CIVIL_ERA:
        return ""
    if _latin_book(src, soviet=soviet) or _is_index(src):
        return ""
    # «Метрическая книга записи актов гражданского состояния» 1919–1920 — ще книга
    # церкви з графами, а не бланк акта.
    # 🔴 Лише в НАЗВІ. Тип справи ставить той, хто її заводить, і «метрична» там —
    # звичне слово про будь-які народження: воно мовчки вимикало клітинки книзі
    # актів 1921 року з дорадянського фонду (25.12.2026).
    if "метрич" in _joined(src, *_TITLE_KEYS).lower() and not soviet:
        return ""
    label = str(src.get("shifra") or src.get("fond") or year or "за назвою")
    return f"акти цивільного стану ({label})"


#: Початок пояснення, коли клітинки ввімкнуто не людиною, а описом справи.
AUTO_PREFIX = "автоматично: "


def cells_auto_warning(why: str) -> str:
    """Попередження агентові й людині, що запускають справу: клітинки ввімкнулись
    самі — чому, що це коштує і як їх зняти.

    🔴 Правило `civil_acts_why` судить за описом справи, а опис буває хибним або
    загальним («акти цивільного стану» на книзі-реєстрі з графами). Той, хто
    запускає, бачить кадри, а правило — ні, тож рішення лишається за ним; це
    попередження лише каже, що воно є і як його змінити."""
    why = why.removeprefix(AUTO_PREFIX)
    return (f"голос клітинок увімкнено автоматично — {why}. Він читає кожну записану "
            f"клітинку бланка окремо, поруч зі звичайним читанням (пошук бере обидва), і "
            f"коштує ~+30–40 % часу на щільних сторінках. Якщо справа — не бланки актів "
            f"(книга-реєстр із графами, метрика, алфавітний покажчик), зніміть його: "
            f"`--no-form-cells` на цей запуск або `\"form\": false` у _source.json справи "
            f"назавжди")


def _form_choice(case: Path, asked: bool | None) -> tuple[bool, str]:
    """(читати клітинки, чому) — слово людини, `form` у паспорті справи або сам
    опис справи (`civil_acts_why`)."""
    if asked is not None:
        return asked, "слово людини" if asked else ""
    form = form_of_case(case)
    if form == "false":
        return False, ""
    if form:
        return True, f"паспорт справи: form={form}"
    why = civil_acts_why(_passport(case))
    return (True, f"{AUTO_PREFIX}{why}") if why else (False, "")


def form_watch(case: Path, asked: bool | None) -> bool:
    """Чи впізнавати бланк за прочитаним, поки справа читається (раннер, `--form-watch`).

    Лише коли про клітинки ніхто не вирішував: слово людини, `form` у паспорті й справа,
    що скінчилась до бланків актів, питання знімають."""
    from nyshporka.htr.form_text import before_forms

    return not (asked is not None or form_of_case(case) or before_forms(_passport(case))
                or _form_choice(case, None)[0])


def cells_auto(asked: bool | None = None) -> bool:
    """Чи вмикати клітинки самому, щойно хмара впізнала бланк за прочитаним.

    Типово — так. Вимкнути на один захід — `cloud go --no-cells-auto` (`asked`), назавжди —
    `[cloud] cells_auto = false` у nyshporka.toml Майстерні. Вимкнене лише попереджає."""
    from nyshporka.core.workspace import _read_toml, workspace

    if asked is not None:
        return asked
    table = _read_toml(workspace().hub_marker).get("cloud")
    got = table.get("cells_auto", True) if isinstance(table, dict) else True
    return str(got).strip().lower() not in ("false", "0", "no", "off")


def cells_hint(case: Path, asked: bool | None) -> str:
    """Підказка до старту: книга народжень, шлюбів чи смертей після 1919 року, а
    клітинок ніхто не вмикав — ні людина, ні паспорт, ні опис справи.

    За описом бланк від книги з графами тут не відрізнити, а той, хто запускає,
    бачить кадр: рядок лише просить глянути. Порожньо — питання немає."""
    src = _passport(case)
    if asked is not None or form_of_case(case) or civil_acts_why(src) or _is_index(src):
        return ""
    if _latin_book(src, soviet=bool(_SOVIET_FOND.search(
            _joined(src, "fond", "shifra", "case_key")))):
        return ""
    year, text = _year_from(src), _joined(src, *_TITLE_KEYS, "doc_type")
    if year < CIVIL_ERA or not _EVENTS.search(text) or not _EVENT_BOOK.search(text):
        return ""
    return cells_hint_text(str(year))


def cells_hint_text(year: str) -> str:
    return (f"книга народжень, шлюбів чи смертей {year} року читається без голосу клітинок. "
            f"Гляньте на кадр: якщо кожен запис — окремий друкований бланк із полями, "
            f"додайте `--form-cells`, інакше частину рукопису буде пропущено. Якщо це "
            f"книга з графами, нічого не міняйте; `\"form\": false` у _source.json прибере "
            f"цю підказку")


def missed_cells_by_case(rows: Iterable[tuple[str, Path]], *, limit: int = 40) -> list[str]:
    """`form_text.missed_cells` для багатьох прогонів: (тека справи, тека прогону).

    Справи без теки кадрів тут мовчать: текст узято з пулу, і дочитувати нема з чого."""
    from nyshporka.htr.form_text import missed_cells

    cases: dict[str, list[Path]] = {}
    for case_dir, run_dir in rows:
        if case_dir:
            cases.setdefault(case_dir, []).append(run_dir)
    out: list[str] = []
    for case_dir, dirs in list(cases.items())[:limit]:
        if not Path(case_dir).is_dir():
            continue
        if w := missed_cells(dirs, _passport(Path(case_dir))):
            out.append(w)
    return out


def cells_wanted(case: Path) -> bool:
    """Чи читати клітинки цієї справи без слова людини (план і хмарний захід)."""
    return _form_choice(case, None)[0]


def shard_env(workers: int, *, cores: int = 0) -> dict[str, str]:
    """Змінні середовища для шардів: скільки потоків бере кожен на BLAS.

    🔴 Без цього кожен шард бачить усі ядра машини й забирає їх під матричні
    операції — три процеси по вісім потоків на восьми ядрах душать одне одного
    рівно на тому місці, де прогін і впирається (найдорожче в сторінці рахує
    процесор, а не карта). Ділимо навпіл ще раз: половина ядер лишається на
    решту фаз і на саму систему.

    ⚠ Це середовище, а не аргументи, тож ним однаково користуються обидва
    запускачі — і командний рядок, і застосунок.

    🔴 `cores` передається, коли прогін іде не на цій машині. Без цього
    хмарний захід ділив би ядра чужої машини за числом наших: на ноутбуці з
    чотирма ядрами кожен із восьми шардів орендованої машини отримував би один
    потік замість шести — тобто найдорожча фаза сторінки лишалась би без
    процесора рівно там, де його вдосталь.
    """
    n = max(1, int(workers or 1))
    if n == 1:
        return {}
    if cores <= 0:
        try:
            cores = os.cpu_count() or 2
        except Exception:
            cores = 2
    per = max(1, int(cores) // (2 * n))
    return {"OMP_NUM_THREADS": str(per), "MKL_NUM_THREADS": str(per),
            "OPENBLAS_NUM_THREADS": str(per)}


def case_key_for(case_dir: str | Path) -> tuple[str, str]:
    """Шифра справи для мети прогону + звідки її взято.

    🔴 Прогін без шифри стає нічиїм: текст є, а до якої справи належить —
    невідомо. Замір перед ремонтом: із 909 прогонів ключ мали сім, і зшивати
    решту довелося правкою JSON руками. Тому ключ шукається сам, а не чекає,
    що людина набере його щоразу.

    Два канали, обидва стоять на факті:
      1. опис, що лежить У тій самій теці (`_source.json`) — подорожує разом
         із матеріалом, тому найнадійніший;
      2. резолвер бібліотеки за шляхом теки.

    🔴 Розбору імені теки тут немає навмисно. Приписаний не тій справі текст
    гірший за неприписаний: рік в імені прогону вже одного разу став номером
    подільської справи, і декод ліг під чужу книгу, виглядаючи як факт.
    """
    d = Path(str(case_dir))
    try:
        from nyshporka.cases.register import read_sidecar

        key = str(read_sidecar(d).get("shifra") or "").strip()
        if key:
            return key, "опис у теці справи"
    except Exception:
        pass
    try:
        from nyshporka.cases.resolve import LibraryIndex, _from_path

        got = _from_path(str(d), LibraryIndex())
        if got:
            return str(got), "резолвер за шляхом теки"
    except Exception:
        pass
    return "", ""


def completeness(case_dir: str | Path, out_dir: str | Path, *,
                 partial: bool = False) -> dict[str, object]:
    """Скільки сторінок дійсно має текст — приймач по диску, не по коду виходу.

    🔴 Є клас відмов, за якого сторінка вбиває процес: лог обривається, перелік
    збоїв порожній, код повернення успішний. Виміряний випадок — 14 сторінок із
    18. Єдине, що це ловить, — число готових текстів проти числа кадрів.

    ⚠ Для часткового прогону (`--limit`, `--pages`) повнота не міряється: там
    прочитано менше навмисно, і червоне на здоровому прогоні привчає
    відмахуватись від приймача.

    🔴 Шардинг часткового прогону не робить. У командному рядку один процес —
    це справді один шард із кількох, і там прогін частковий; у застосунку
    завдання володіє всіма шардами, тож їхнє об'єднання є повним прогоном.
    Переплутати означає або лякати червоним справний прогін, або тихо прийняти
    третину справи як прочитану.
    """
    out = Path(str(out_dir))
    pages = len(list(out.glob("*.txt"))) if out.is_dir() else 0
    frames = count_frames(Path(str(case_dir)))
    missing = 0 if partial else max(0, frames - pages)
    return {"pages": pages, "frames": frames, "missing": missing,
            "partial": bool(partial), "ok": missing == 0}


def model_candidates() -> list[dict[str, str]]:
    """Ваги, доступні для читання: пак чи власний файл, письмо, рушій, версія.

    🔴 Той самий перелік, з якого вибирає `pick_model()`. Другий перелік поруч
    розійшовся б із першим тихо: людина бачила б у списку одну модель, а
    прогін ішов би іншою — і пояснити різницю в тексті було б нічим.
    """
    from nyshporka.htr import manifest as M
    from nyshporka.setup import packs

    try:
        man = M.active()
    except Exception:
        return []
    named = production_choice()
    seen: set[Path] = set()
    out: list[dict[str, str]] = []

    for pack in packs.catalog():
        p = packs.path_of(pack)
        ready = False
        with contextlib.suppress(Exception):
            ready = packs.verify(pack)
        seen.add(p)
        out.append({"id": pack.id, "filename": p.name, "path": str(p),
                    "script": pack.script, "engine": pack.engine,
                    "source": "пак",
                    "state": ("ok" if ready else
                              "замінено новим поколінням" if pack.superseded else
                              "не завантажено"),
                    "version": str(_version_of(p)),
                    "specialist": str(pack.specialist),
                    "production": str(p.name == named.get(pack.script, ""))})
    for p in local_models():
        if p in seen:
            continue
        eng = man.engine_for_model(p.name)
        if eng is None:
            # 🔴 Чужі ваги без відомого префікса лишаються видимими, але без
            # письма: сховати їх означало б сказати «моделі немає» тому, у кого
            # вона лежить на диску. Вибрати таку модель можна лише свідомо.
            out.append({"id": p.stem, "filename": p.name, "path": str(p),
                        "script": "", "engine": "", "source": "власні ваги",
                        "state": "поза маніфестом", "version": str(_version_of(p)),
                        "production": "False"})
            continue
        out.append({"id": p.stem, "filename": p.name, "path": str(p),
                    "script": eng.script, "engine": eng.kind,
                    "source": "власні ваги", "state": "ok",
                    "version": str(_version_of(p)),
                    "production": str(p.name == named.get(eng.script, ""))})
    return out
