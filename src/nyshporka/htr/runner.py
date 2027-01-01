"""HTR-прогін однієї справи: Kraken або PARSeq → грепабельний текст посторінково.

⚠ Виконується python-ом середовища рушіїв (
yshporka.htr.env), не тим, у якому
стоїть пакет — тому тут немає імпортів `nyshporka`. Префікс прогрес-каналу
продубльовано літерально (дзеркало `nyshporka/core/progress.py`): злити їх
означало б імпортувати пакет там, де його немає.

## Два рушії, одна обв'язка (2026-07-30)

Рушій визначається розширенням моделі, окремого прапорця не треба:

  · `.mlmodel` → **kraken/CTC** («Скриба», McCATMuS) — латинка ф.792;
  · `.pt`      → **PARSeq** («Писар») — кирилиця (ревізії, метрики, судові справи).

Сегментація в обох випадках та сама (`kraken.blla`), різниться лише крок
розпізнавання: kraken веде його сам через `rpred`, для PARSeq ми ріжемо рядки
`extract_polygons` і гонимо батчем. Саме тому Писар отримав усе, що доти мала
лише Скриба: детект орієнтації, resume, карантин, шардинг, sato-прискорення,
вотчдог консолі. Раніше для нього був лише двокроковий ручний шлях
(`kraken_lines_cut.py` + `pysar_lines_infer.py`) без жодного з цих запобіжників —
і на пробі ф.474 одна патологічна сторінка з'їла 602 с із 664.

🔴 **Пороги conf не спільні між рушіями.** У kraken conf калібрований (справжня
сторінка 0.87–0.90, перевернута ~0.76 — звідси 180°-гард). PARSeq автогресивний:
він упевнений і в маренні, тож його conf не є сигналом якості й гардити ним
сторінку не можна. Тому для parseq 180°-гард за conf вимкнено (`sure_conf=0`), а
орієнтацію вирішують детектор профілю і CNN — вони працюють на пікселях. Хто
захоче ризикнути — `--sure-conf` задається вручну.

🔴 **Рушії не затирають одне одного.** Обидва пишуть `<stem>.txt` у теку прогону,
тож прогін Писаря по теці Скриби змішав би два різні декоди в один корпус, і
жоден пошук уже не сказав би, що чим прочитане. Тому мета несе `engine`, і
невідповідність = відмова на старті з підказкою (`--force` щоб свідомо
перезаписати). Правильний спосіб мати обидва — окремі теки прогонів на одну
справу: `htr_store.runs_by_case_dir()` і так тримає список, а `search()` без
`name` ходить по всіх — тобто тримовна справа читається двома рушіями, і хіт
знаходиться незалежно від того, яким письмом написаний аркуш.

Що робить по кожній сторінці (jpg/jpeg/png, сортовані):
  1. resume: якщо `<out>/<stem>.txt` вже є і сторінка в меті — скіп;
  2. детект орієнтації (осциляція похідної ink-профілю: рядки тексту дають
     періодичність поперек себе; поля/бліди — ні). Валідовано на ф.792-1-55;
  3. OCR з retry за конфіденсом: детектор лише пропонує порядок кандидатів
     повороту (0/90/270 CCW), фінальне слово за avg_conf розпізнавання — бо
     детектор евристичний (~9/100 хибних на bleed-through сторінках);
  4. NFC-нормалізація (McCATMuS = NFD-модель, combining diacritics ламали б
     fuzzy-пошук і показ);
  5. `<stem>.txt` + інкрементальний `_htr_meta.json` (tmp+replace — не рветься).

Одна проблемна сторінка (OOM/крах сегментера) не валить прогін — пишеться у
`failed`, йдемо далі. Моделі (розпізнавання + сегментація) вантажаться один раз.
Сторінка, яка не падає, а вішає процес, виняток не кине — її ловить вотчдог
консолі й пише у `<out>/_htr_quarantine.json`; звідти ми її читаємо на старті й
пропускаємо як збій (інакше нічний прогін бився б у неї до ранку).

🔴 **Третій, найгірший клас відмови: сторінка вбиває процес.** Ні виняток, ні
вотчдог тут не спрацьовують — інтерпретатор помирає нативно, лог обривається
без traceback, `failed` лишається порожнім, і прогін виглядає завершеним.
Виміряно на ДАХмО 241-1-886 (2026-08-11): 14 сторінок із 18, `rc=1` без жодного
рядка діагностики, у мозаїці не видно нічого підозрілого. Тому:
  • **приймач повноти — диск** (`missing_pages`: кадр ↔ `<stem>.txt`, і в
    побічних теках голосів теж), а не лічильники `done/skipped/failed`;
  • неповний прогін виходить із **rc=3** і рядком «⚠ неповно: …» — мовчазний
    успіх при втрачених сторінках заборонений за побудовою;
  • `--supervise N` (дефолт 2) вмикає **наглядача**: він сам нічого не вантажить,
    лише перезапускає воркер, поки на диску є кадри без тексту; кадр, який двічі
    не дав прогресу при ненульовому rc, іде в карантин із причиною — так справа
    дочитується без нього, замість помирати на ньому щоразу.
  🔴 Фінальну подію `done` для консолі емітить наглядач із чисел диска: у
  дитини останньої спроби майже все — resume-скіп, і `HtrManager`, який тримає
  один результат на воркер, показав би «0 сторінок» на повністю прочитаній справі.

⚡ профіль вузького місця (py-spy на живому прогоні, 2026-07-24): прогін не
GPU-bound — карта простоює на 92% часу (0% util, 3.4 Вт). 43% часу з'їдає
`skimage.filters.sato` (→ `scipy.ndimage.correlate1d`) всередині
`kraken.lib.segmentation.vectorize_lines`, ще ~20% — CPU-геометрія Kraken
(`_calc_roi`, `moore_neighborhood`, `boundary_tracing`). Звідси три важелі:
  · `--sato-sigmas 1,3` замість дефолтних (1,3,5,7,9) — 1.30x, метрики якості
    не просідають (виміряно: рядків 36.2 vs 35.2, conf 0.823 vs 0.822);
  · `--seg-height` — сегментер за замовчуванням ресайзить сторінку до 1800 px;
    менша висота дає квадратичну економію, але коштує якістю (h1440 ≈ −4%
    слів, h1200 ≈ −10% fuzzy-recall довгих слів) — тому не вмикається само;
  · `--shard k/n` — прогін CPU-bound на ~1.6 ядра, тож N воркерів по сторінках
    масштабуються майже лінійно. GPU-фаза (2.2 ГБ VRAM piku при h1800) береться
    під міжпроцесний лок `--gpu-lock` + `empty_cache`, інакше 4 ГБ GTX 1650 не
    витримує двох одночасних forward'ів.

Smoke-запуск руками (звичайний шлях — `nysh read <тека>`):
    <інтерпретатор рушіїв> -m nyshporka.htr.runner \
        --case-dir "<тека справи>" --out-dir "<тека виходу>" \
        --model <шлях до ваг> --limit 3
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime
from glob import escape as glob_escape
from pathlib import Path
from typing import Any

#: Змінні, якими BLAS/OpenMP визначають ширину своїх пулів. Читаються ОДИН РАЗ
#: при завантаженні бібліотеки, тож виставляти їх треба до `import numpy`.
_THREAD_VARS = ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS",
                "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS")


def cgroup_quota_cores(root: Path | str = "/sys/fs/cgroup") -> float | None:
    """Квота cgroup у ядрах, або ``None`` якщо ліміту немає.

    ``root`` параметром не для гнучкості, а щоб перевірку можна було написати:
    на Windows цих файлів немає, і без параметра тест довів би лише те, що
    функція не падає на їх відсутності.
    """
    root = Path(root)
    try:  # cgroup v2: "<квота> <період>" або "max <період>"
        raw = (root / "cpu.max").read_text().split()
        if raw and raw[0] != "max":
            period = float(raw[1]) if len(raw) > 1 else 100000.0
            if period > 0:
                return float(raw[0]) / period
    except (OSError, ValueError, IndexError):
        pass
    try:  # cgroup v1
        quota = float((root / "cpu" / "cpu.cfs_quota_us").read_text().strip())
        period = float((root / "cpu" / "cpu.cfs_period_us").read_text().strip())
        if quota > 0 and period > 0:
            return quota / period
    except (OSError, ValueError):
        pass
    return None


def usable_cores() -> int:
    """Ядра, продані НАМ, а не наявні в хоста.

    `os.cpu_count()` показує машину цілком: на орендованому боксі 04.09.2026 —
    96 видимих проти квоти 46.08.
    """
    cores = float(os.cpu_count() or 1)
    try:
        allowed = len(os.sched_getaffinity(0))  # type: ignore[attr-defined]
        if allowed:
            cores = min(cores, float(allowed))
    except (AttributeError, OSError):
        pass
    quota = cgroup_quota_cores()
    if quota and quota > 0:
        cores = min(cores, quota)
    return max(1, int(cores))


def _shards_from_argv(argv: list[str]) -> int:
    """Скільки нас усього — з власного ``--shard k/n``. Свій зріз раннер знає
    ще до розбору аргументів, і саме він каже, на скільки ділити машину."""
    for i, arg in enumerate(argv):
        raw = ""
        if arg == "--shard" and i + 1 < len(argv):
            raw = argv[i + 1]
        elif arg.startswith("--shard="):
            raw = arg.split("=", 1)[1]
        if "/" in raw:
            try:
                total = int(raw.split("/", 1)[1])
            except ValueError:
                return 1
            return total if total > 0 else 1
    return 1


def _limit_own_threads(argv: list[str] | None = None) -> int | None:
    """🔴🔴 Шард обмежує себе САМ, хоч би хто його запустив.

    Без цього кожен шард бачить ядра хоста й розгортає на них BLAS/OpenMP,
    тимчасом як квота вдвічі менша. Вісім таких шардів дають не флот, а
    контекст-світчі: замір 04.09.2026 на Tesla V100 (96 видимих ядер, квота
    46.08) дав 208 стор/год проти 1579 на тому самому боксі й тій самій справі
    — тобто рівно темп ОДНОГО шарда.

    Батьківський раннер ці змінні виставляє, але покладатись на нього не можна:
    шарди штатно запускають і руками по SSH, і тоді ваду видно лише як «щось
    повільно». Тому знання живе тут, у місці, яке не обійти.

    Явне рішення запускача поважається: виставлені змінні не чіпаємо.
    """
    if any(os.environ.get(var) for var in _THREAD_VARS):
        return None
    shards = _shards_from_argv(sys.argv[1:] if argv is None else argv)
    threads = max(1, usable_cores() // shards)
    for var in _THREAD_VARS:
        os.environ[var] = str(threads)
    return threads


_SELF_LIMITED_TO = _limit_own_threads()

#: 🔴 Власні ядра torch на triton (`torch._native`, з torch 2.14) — вимкнено, і
#: саме тут, до першого `import torch`: вимикач читається, коли torch реєструє
#: операції. На Linux із triton torch 2.14 підміняє `bmm` зовнішнього добутку
#: своїм triton-ядром, а triton перед першим запуском збирає C-модуль драйвера.
#: Без gcc падала КОЖНА сторінка — «Failed to find C compiler» (Vast V100, образ
#: pytorch runtime, 04.10.2026); `TORCHDYNAMO_DISABLE` не рятує, бо це не
#: `torch.compile`. На Windows і macOS triton немає, і там і так іде звичайне
#: ядро CUDA — вимикач робить Linux таким самим. Явне рішення запускача
#: поважається.
os.environ.setdefault("TORCH_DISABLE_NATIVE_JIT", "1")

#: AMD: ядро згортки — з готової бази або за оцінкою (`FAST`), а не заміром усіх варіантів.
#: Типовий режим міряє їх заново на кожну нову ширину рядка, а ширин у читанні сотні: перші
#: п'ять сторінок ішли понад дві хвилини, у `FAST` уся книга на 30 сторінок — 81 с (RX 7900 XTX,
#: ROCm 7.2, #102). Змінну читає лише MIOpen, на CUDA й процесорі вона нічого не робить.
#: Явне рішення запускача поважається.
os.environ.setdefault("MIOPEN_FIND_MODE", "2")

import numpy as np  # noqa: E402  — лише ПІСЛЯ ліміту потоків
from PIL import Image  # noqa: E402

#: Дзеркало `nyshporka/core/progress.py`. Дублювати доводиться: раннер їде під
#: інтерпретатором середовища рушіїв, де пакета немає. Рівність двох описів
#: доводить `tests/test_progress_mirror.py`, а не домовленість.
PROGRESS_PREFIX = "@@PROGRESS@@ "
PROGRESS_SCHEMA = 1

#: Патчі гарячих функцій kraken (`gpu_sato`, `fast_geom`, `seg_ceiling`,
#: `seg_resize`) лежать
#: у підтеці поруч і вантажаться за шляхом, а не імпортом пакета: раннер їде під
#: інтерпретатором середовища рушіїв, де `nyshporka` не встановлено.
_PATCHES_DIR = Path(__file__).resolve().parent / "patches"

# Пороги прийняття кандидата повороту. Нижче min_conf або менше min_chars —
# пробуємо наступний кандидат (сторінка могла лежати на боці / бути порожньою).
DEF_MIN_CONF = 0.35
DEF_MIN_CHARS = 20
# 180°-гард: McCATMuS читає перевернутий догори ногами скоропис з conf ~0.76 на
# повній сторінці (виміряно на ф.792-1-55!) — далеко вище за min_conf, тож без
# гарда 180°-кадр тихо приймався б зі сміттям. Справжні сторінки дають 0.87-0.90 →
# все, що нижче SURE_CONF, довіряємо лише після очної ставки з +180° (гард
# порівняльний: беремо кращий conf). Профіль-детектор 180° не бачить принципово.
DEF_SURE_CONF = 0.82
# адаптивність (2026-07-21, кейс спр.17: писар зі стабільним conf ~0.79 → гард
# бив кожну сторінку → 55 с/стор замість 26): перші GUARD_WARMUP очних ставок у
# справі — розвідка; якщо жодна не перевернула результат, далі гардимо лише
# аномалії (conf нижче середнього по справі на GUARD_MARGIN — перевернута сторінка
# просідає відносно сусідів на ~0.13).
DEF_GUARD_WARMUP = 15
GUARD_MARGIN = 0.10
# 🐞 фікс 2026-07-24 (справа 010792-01-00016): умовою «повний гард до кінця» був
# бінарний `flips > 0` — і одна помилка CNN-детектора орієнтації (`cnn180` на
# 1 сторінці з 265) назавжди вмикала дорогий режим: 115 з 265 сторінок пішли по
# два OCR-проходи (45.6 с проти 22.0 с) при нулі реально перевернутих сторінок,
# тобто +32% часу в нікуди. Гард виправляв не перевернутий скан, а хибний
# кандидат від CNN — це рутинна робота гарда, а не доказ що у справі є 180°.
# Тепер повний режим вмикається лише за систематичною ознакою: щонайменше
# GUARD_MIN_FLIPS фліпів І частка фліпів ≥ GUARD_FLIP_RATE.
GUARD_MIN_FLIPS = 2
GUARD_FLIP_RATE = 0.05
# 🐞 фікс-2 2026-07-25: warmup-розвідка переживає рестарт. `guard_state` жив лише
# у пам'яті процесу, тож кожен перезапуск (а з шардингом — ще й ×3 воркери)
# починав 15 очних ставок наново. Заміряно на 010792-01-00016 після 5 рестартів:
# 147 гардів із 243 сторінок (60%!) при нулі реальних фліпів (жодного orient
# 90/180) — тобто 40.2 с/стор замість 20.3 і ETA 10 год замість 5.5. Тепер стан
# гарда лежить у меті шарда (`guard`) і відновлюється при resume: розвідка
# робиться один раз на справу, а не один раз на запуск.
#
# ⚠ Спокуса, якої слід уникати: робити SURE_CONF відносним до медіани справи.
# Перевірено симуляцією на 256 реальних сторінках цієї справи — дає 11% гардів
# проти 6% у чинної логіки, тобто гірше. Абсолютний поріг + `anomaly` відносно
# середнього вже покривають обидва випадки.


# ── рушії ────────────────────────────────────────────────────────────────────
#: Розширення моделі → рушій. Окремого `--engine` свідомо немає: модель і рушій
#: нерозривні, а зайвий прапорець дав би змогу зібрати неможливу комбінацію.
_ENGINE_BY_SUFFIX = {".mlmodel": "kraken", ".safetensors": "ppocr",
                     ".pt": "parseq", ".ckpt": "parseq", ".pth": "parseq"}

#: Рушій у меті прогону. PP-OCRv6 (`.safetensors`) — це той самий kraken з
#: іншим форматом ваг, і споживачі мети (стор, реєстр справ, гард змішування)
#: знають лише `kraken` і `parseq`. Окремий маршрут `ppocr` живе тільки тут:
#: старій `.mlmodel` шлях `kraken.tasks` псує текст (CER 43.3% замість 20.1%
#: на тих самих кропах), а PP-моделі шлях `load_any` не відкриває зовсім.
_META_ENGINE = {"ppocr": "kraken"}

#: Письмо, яке модель реально вміє. Потрібне для мети прогону й для попередження
#: в консолі: kraken-Скриба на кирилиці дає тихе сміття без падіння conf
#: (ф.726-1-16, 2026-07-22), тобто помилку видно лише оком.
#: Спеціалісти на PP-OCRv6 у імені письма не несуть, і без рядка тут падали в запасне
#: «ppocr → латинка»: Логофет (румунська мова кирилицею) записувався `latin`, а з ним
#: журнал знаменника звітував про латинський голос, якого не було, і пул позначав голос
#: латинкою.
_SCRIPT_BY_PREFIX = (("melamed", "hebrew"), ("skryba", "latin"), ("pysar", "cyrillic"),
                     ("mccatmus", "latin"), ("cyr", "cyrillic"),
                     ("logofet", "cyrillic"), ("regent", "cyrillic"), ("diak", "cyrillic"))

# PARSeq: conf ненадійний (див. докстрінг), тому 180°-гард за ним вимкнено, а
# retry по поворотах спирається на кількість символів, не на conf.
DEF_SURE_CONF_PARSEQ = 0.0
DEF_MIN_CONF_PARSEQ = 0.0
#: Вужчі за 8 px кропи — артефакт сегментації, PARSeq на них видає шум.
PARSEQ_MIN_CROP_W = 8
#: Наскільки більше символів має дати альтернативний поворот, щоб його взяли
#: (гард орієнтації для parseq). 10% — вище рівня шуму, нижче реальної різниці
#: правильна/перевернута (виміряно 37-88% на ф.196-1-5953).
ORIENT_CHARS_MARGIN = 0.10
#: 🐞 фікс 2026-08-07 (ДАВО 904-24-24): скільки символів має дати сторінка, щоб
#: рішення про її орієнтацію взагалі мало сенс. На майже порожньому аркуші —
#: роздільнику частин книги, чистому розвороті — жоден кандидат не проходить
#: `min_chars`, тому пробуються всі чотири повороти, і переможець обирається за
#: `conf`, який для PARSeq сигналом не є. Так дві нормально орієнтовані сторінки
#: (0123 «часть третія О УМЕРШИХЪ» — 64 символи, 0239 — 36) лягли догори ногами:
#: 64 проти ~55 на порожньому аркуші це шум, а не доказ. Нижче цього порога
#: орієнтація не змінюється — лишається 0°, бо це типова орієнтація сканування.
ORIENT_MIN_EVIDENCE = 150


def detect_engine(model: str) -> str:
    suf = Path(model).suffix.lower()
    engine = _ENGINE_BY_SUFFIX.get(suf)
    if engine is None:
        raise SystemExit(
            f"[htr-run] невідомий тип моделі «{suf}» ({Path(model).name}). "
            f"Очікую .mlmodel (kraken: Скриба, Дяк), .safetensors (PP-OCRv6: "
            f"Дяк-Літописець, Скриба-PP) або .pt (PARSeq/Писар)")
    return engine


def model_script(model: str, engine: str) -> str:
    """Письмо моделі за іменем файлу; невідоме — за рушієм (kraken у нас лише латинка)."""
    low = Path(model).name.lower()
    for prefix, script in _SCRIPT_BY_PREFIX:
        if prefix in low:
            return script
    return "latin" if engine in ("kraken", "ppocr") else "unknown"


def emit(enabled: bool, phase: str, **kw) -> None:
    """Подія прогресу в машинний канал.

    🔴 `"v"` обов'язкове. Читач (`nyshporka.core.progress.parse`) відкидає
    подію з чужою версією схеми — і правильно робить: поле, що змінило сенс,
    гірше за відсутнє. Але доти, доки раннер версії не слав, читач відкидав
    кожну його подію: прогрес завмирав на нулі, а вотчдог за десять хвилин
    тиші вбивав живий прогін. Зовні це виглядало як «завис».

    Ось чому дзеркало протоколу тут дозволене, а розходження — ні: раннер їде
    в середовищі рушіїв і читача імпортувати не може, тож рівність двох
    описів доводить тест (`test_progress_mirror`), а не домовленість.
    """
    if enabled:
        print(PROGRESS_PREFIX + json.dumps(
            {"v": PROGRESS_SCHEMA, "phase": phase, **_EMIT_EXTRA, **kw},
            ensure_ascii=False),
            flush=True)


#: Поля, які режим черги (`--queue`) додає до КОЖНОЇ події: номер справи в
#: черзі. Без нього події різних справ одного процесу нерозрізненні — шард, що
#: дочитав свою частину справи i, уже читає i+1, поки сусіди закінчують i.
_EMIT_EXTRA: dict = {}


# ── підняття контрасту (вицвіле чорнило) ─────────────────────────────────────
# Не для всіх справ: на нормальному чорнилі CLAHE лише підсилює текстуру паперу.
# Мірило потреби — контраст «фон p90 мінус чорнило p3» у сірому: <70 = блідо.
# Замір по ф.792-1-43 (2026-07-30): скани 1–1270 дають 73–93, скани 1300–1550 —
# 51–66, і саме там декод падає з ~800 до ~250 символів на сторінку.
ENHANCE_MODES = ("auto", "none", "clahe", "clahew", "clahesmooth")

#: Нижче цього контрасту сторінка вважається вицвілою і йде через `clahesmooth`.
#: Калібровано вимірами по чотирьох справах (2026-07-31):
#:   ф.792-1-43 здорові          76 … 112 (медіана 90)
#:   ф.792-1-43 вицвілий блок    50 …  79 (медіана 69)
#:   ф.792-1-39                  89 … 129
#:   ф.468-1-749 (кирилиця)      65 … 133 (медіана 105)
#: Поріг свідомо консервативний: перекриття 76-79 віддається здоровим, бо CLAHE
#: на нормальному чорнилі лише підсилює зерно паперу, і сегментація починає
#: різати волокна як рядки. Краще не підняти бліду, ніж зіпсувати добру.
AUTO_CONTRAST_THRESHOLD = 72.0
AUTO_ENHANCE_MODE = "clahesmooth"


def page_contrast(im: Image.Image) -> float:
    """Контраст «фон p90 − чорнило p3» у центрі аркуша.

    Краї відрізаються: там палітурка, стіл і пальці фотографа — вони дають
    і найтемніші, і найсвітліші пікселі кадру, тобто перцентилі рахувались би
    по чому завгодно, крім тексту. Крок 2 по обох осях — вимір і так статистичний,
    а на 2272×1704 це вчетверо дешевше.
    """
    a = np.asarray(im.convert("L"), dtype=np.float32)
    h, w = a.shape
    a = a[int(h * 0.15):int(h * 0.85):2, int(w * 0.12):int(w * 0.88):2]
    return float(np.percentile(a, 90) - np.percentile(a, 3))


def enhance_image(im: Image.Image, mode: str) -> Image.Image:
    """CLAHE поверх сірого + опційне вибілювання фону.

    `clahe`       — локальне вирівнювання гістограми (вікно 1/8 сторони);
    `clahew`      — те саме + фон світліший за p75 стає чистим білим;
    `clahesmooth` — `clahew` + gaussian 0.8 проти зерна паперу, яке CLAHE
                    неминуче підсилює разом із чорнилом (сегментація kraken
                    ловить ridge-фільтром і волокна теж).
    Повертає RGB — далі по конвеєру йде звичайний шлях сторінки.
    """
    if mode in ("", "none", "auto"):
        # `auto` вирішується вище, у process_page: там видно контраст сторінки і
        # є куди порахувати статистику по справі
        return im
    from skimage.exposure import equalize_adapthist

    # `fast_clahe` (патч, `--fast-clahe`) — та сама функція з інтерполяцією на
    # карті, результат до біта той самий; без патча — skimage
    fc = sys.modules.get("fast_clahe")
    if fc is not None and fc.STATE.get("device"):
        equalize_adapthist = fc.equalize_adapthist_fast
    g = np.asarray(im.convert("L"), dtype=np.float32) / 255.0
    g = equalize_adapthist(g, kernel_size=(g.shape[0] // 8, g.shape[1] // 8),
                           clip_limit=0.02)
    if mode != "clahe":
        lo, hi = np.percentile(g, 1.0), np.percentile(g, 75.0)
        g = np.clip((g - lo) / max(hi - lo, 1e-6), 0, 1)
    if mode == "clahesmooth":
        from skimage.filters import gaussian
        g = gaussian(g, sigma=0.8, preserve_range=True)
    out = (np.clip(g, 0, 1) * 255).astype(np.uint8)
    return Image.fromarray(out).convert("RGB")


# ── орієнтація ───────────────────────────────────────────────────────────────
def detect_orientation(im: Image.Image) -> str:
    """'UPRIGHT' | 'ROT' | 'AMBIG' — чи лежать рядки тексту горизонтально.

    Похідна ink-профілю гасить повільні тренди (поля, палітурку) і лишає
    осциляцію рядків; порівнюємо енергію по рядках vs по колонках.
    180° цим не ловиться (рядки лишаються горизонтальними) — його добиває
    conf-retry, якщо трапиться.
    """
    g = np.asarray(im.convert("L"), dtype=np.float32)
    h, w = g.shape
    g = g[int(h * 0.15):int(h * 0.85), int(w * 0.15):int(w * 0.85)]
    ink = np.clip(g.mean() - g, 0, None)
    k = np.ones(5) / 5
    rows = np.convolve(ink.sum(axis=1), k, mode="valid")
    cols = np.convolve(ink.sum(axis=0), k, mode="valid")

    def osc(profile: np.ndarray) -> float:
        p = profile / (profile.sum() + 1e-9)
        d = np.diff(p)
        return float((d * d).sum() * len(p))

    re_, ce = osc(rows), osc(cols)
    if re_ > ce * 1.3:
        return "UPRIGHT"
    if ce > re_ * 1.3:
        return "ROT"
    return "AMBIG"


def rotated(im: Image.Image, orient: int) -> Image.Image:
    """Поворот на orient градусів проти годинникової (CCW), як Image.ROTATE_*."""
    if orient == 90:
        return im.transpose(Image.ROTATE_90)
    if orient == 180:
        return im.transpose(Image.ROTATE_180)
    if orient == 270:
        return im.transpose(Image.ROTATE_270)
    return im


def orient_candidates(verdict: str) -> list[int]:
    """Порядок спроб повороту за вердиктом детектора (макс 3 кандидати)."""
    if verdict == "ROT":
        # лежить на боці, але CW чи CCW — невідомо (у ф.792 був CCW=90, буває всяко)
        return [90, 270, 0]
    if verdict == "AMBIG":
        return [0, 90, 270]
    return [0, 90, 270]  # UPRIGHT: retry піде далі по списку лише якщо conf провальний


# ── CNN-класифікатор орієнтації (опційний; тренер у цей пакет не входить) ──
def load_orient_net(path: str, device: str):
    """TorchScript MobileNetV3 (4 класи). None, якщо не вдалось — фолбек на профіль."""
    try:
        import torch
        net = torch.jit.load(path, map_location=device)
        net.eval()
        return net
    except Exception as exc:
        print(f"[htr-run] ⚠ orient-модель не завантажилась ({exc}) — профіль-детектор",
              flush=True)
        return None


def cnn_fix(net, im: Image.Image, device: str) -> int:
    """Передбачений фікс-поворот (CCW), конвенція тренера: class k → fix=(360-k)%360."""
    import torch
    w, h = im.size
    s = 224 / max(w, h)
    small = im.resize((max(1, round(w * s)), max(1, round(h * s))), Image.BILINEAR)
    canvas = Image.new("RGB", (224, 224), (128, 128, 128))
    canvas.paste(small, ((224 - small.width) // 2, (224 - small.height) // 2))
    arr = np.asarray(canvas, dtype=np.float32) / 255.0
    t = (torch.from_numpy(arr).permute(2, 0, 1) - 0.5) / 0.25
    with torch.no_grad():
        k = int(net(t.unsqueeze(0).to(device)).argmax(1))
    return (360 - (0, 90, 180, 270)[k]) % 360


# ── прискорення: sato / висота сегментації / GPU-лок ─────────────────────────
def install_sato_sigmas(spec: str) -> tuple | None:
    """Звузити масштаби ridge-фільтра `sato` — найдорожчий крок сегментації.

    `vectorize_lines` кличе `filters.sato(bl_map, black_ridges=False)` з
    дефолтними sigmas=(1,3,5,7,9): п'ять масштабів Hessian'а по всій хітмапі,
    43% часу прогону (виміряно py-spy). Baseline-хітмапа — вже тонкі лінії, і
    великі масштаби нічого не додають: на (1,3) якість не змінилась (рядків
    36.2 vs 35.2, conf 0.823 vs 0.822 на 5 сторінках ф.792-1-16), час −30%.

    Патч глобальний на `skimage.filters.sato` — у цьому процесі його кличе лише
    Kraken. Повертає застосовані sigmas (None = лишили дефолт).
    """
    parts = [p.strip() for p in (spec or "").split(",") if p.strip()]
    if not parts:
        return None
    sigmas = tuple(float(p) if "." in p else int(p) for p in parts)
    from skimage import filters as skf

    orig = skf.sato

    def patched(image, sigmas=sigmas, black_ridges=True, mode=None, cval=0):
        # дефолт параметра — саме наші sigmas; Kraken кличе sato без sigmas,
        # тож підміна дефолту і є весь патч
        return orig(image, sigmas=sigmas, black_ridges=black_ridges,
                    mode=mode, cval=cval)

    skf.sato = patched
    return sigmas


def _file_lock_ctx(path: Path):
    """Міжпроцесний ексклюзивний лок на файл (Windows: msvcrt, інші: fcntl)."""
    import contextlib

    @contextlib.contextmanager
    def _ctx():
        path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(path, "a+b")  # noqa: SIM115 — дескриптор і Є локом до yield'а
        try:
            if sys.platform == "win32":
                import msvcrt
                while True:
                    try:
                        fh.seek(0)
                        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                        break
                    except OSError:
                        time.sleep(0.05)
                try:
                    yield
                finally:
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        finally:
            fh.close()

    return _ctx


def _device_slug(device: str) -> str:
    """`cuda:0` → `cuda0`. Ім'я файла лока мусить розрізняти карти: спільний лок
    на всі серіалізував би їх між собою."""
    return re.sub(r"[^A-Za-z0-9]+", "", device) or "cuda"


# ── пристрій прогону ──────────────────────────────────────────────────────────
#: Змінна середовища, якою машина обирає пристрій для всіх прогонів одразу —
#: з командного рядка, застосунку й черги. Явний `--device` її перекриває.
#: 🔴 Змінна, а не прапорець `nysh read`: прогони стартують із трьох облич і
#: черги демона, і прапорець, доданий одному, лишив би решту на старому шляху —
#: «на Mac читає картою» залежало б від того, яку кнопку натиснуто.
DEVICE_ENV = "NYSH_HTR_DEVICE"

#: Пристрій → версії torch (`major.minor`), на яких сегментацію ДОВЕДЕНО тією самою,
#: що на процесорі й CUDA: `kraken_lineage_verify --device cpu --device-b <пристрій>`
#: на справжніх кадрах, полігони, рамки й тексти побайтово. Поки пристрою для
#: torch цього процесу тут немає, (а) `auto` його не обирає, (б) його сегментація
#: лягає в кеш під власним ключем (`Segmenter._full_key`): не доведена тотожність
#: не має права ні брати чужий кеш, ні псувати його іншим машинам, що ділять
#: простір чи Супрягу.
#: 🔴 Версія torch у парі не для краси: ядра MPS — частина збірки torch, і нова
#: збірка — нова реалізація. Доведене на одній версії на іншу не переноситься;
#: новий рядок — лише після нового «✓ ТОТОЖНО».
#:
#: MPS на torch 2.14 — 17.11.2026, Apple M5 Pro, macOS 27.2, kraken 7.1.1: три звірки
#: `--device cpu --device-b mps` на 16 кадрах із відкритих фондів (метрична книга
#: 1882 р.; латинські, чеські й англійські книги, французький реєстр XV–XVI ст.,
#: розворот 24 Мпікс, кадр 369×897; на двох піднято контраст): сегментація 24/24,
#: рамки 24/24, тексти 3921/3921 рядків — Писар v31, Скриба-PP v3 і Дяк v16
#: голосом. Не перевірено: перепуск зі стелею (щільних таблиць у вибірці не було).
#: ROCm — до звірки `--device cpu --device-b rocm` на AMD жодної доведеної версії.
SEG_DEVICE_PROVEN_ON: dict[str, tuple[str, ...]] = {"mps": ("2.14",), "rocm": ()}

#: Доведені пристрої для torch ЦЬОГО процесу. Виставляє `main` одразу після
#: імпорту torch (`proven_devices`); до того — порожньо, тобто нічого не доведено.
SEG_DEVICE_PROVEN: frozenset[str] = frozenset()


def proven_devices(torch_version: str,
                   table: dict[str, tuple[str, ...]] | None = None) -> frozenset[str]:
    """Пристрої, доведені для цієї версії torch (`2.14.0+cpu` → `2.14`)."""
    mm = ".".join(str(torch_version or "").split("+")[0].split(".")[:2])
    rows = SEG_DEVICE_PROVEN_ON if table is None else table
    return frozenset(d for d, versions in rows.items() if mm and mm in versions)

#: Що приймає `--device`.
_DEVICE_RE = re.compile(r"^(auto|cpu|mps|rocm|cuda(:\d+)?)$")


def resolve_device(requested: str, *, cuda_ok: bool, mps_ok: bool,
                   cuda_backend: str = "cuda",
                   proven: frozenset[str] | None = None) -> tuple[str, str]:
    """Запитаний пристрій → `(пристрій, пояснення для лога або '')`.

    NVIDIA й AMD мають спільний API torch.cuda, але різні ядра. До імені
    пристрою torch переходимо лише після вибору за доведеною тотожністю.
    Явно названий недоступний пристрій падає на процесор із поясненням.
    """
    proven = SEG_DEVICE_PROVEN if proven is None else proven
    req = (requested or "auto").strip().lower()
    if not _DEVICE_RE.match(req):
        raise ValueError(f"невідомий пристрій {requested!r}: auto · cpu · mps · cuda[:N] · rocm")
    if req == "auto":
        if cuda_ok and (cuda_backend == "cuda" or cuda_backend in proven):
            return "cuda:0", ""
        if mps_ok and "mps" in proven:
            return "mps", ""
        return "cpu", ""
    if req.startswith("cuda") and (not cuda_ok or cuda_backend != "cuda"):
        return "cpu", "CUDA недоступна — падаю на cpu (~20 с – 1 хв/стор)"
    if req == "mps" and not mps_ok:
        return "cpu", "MPS недоступний (не Apple Silicon або torch без MPS) — падаю на cpu"
    if req == "rocm":
        if not cuda_ok or cuda_backend != "rocm":
            return "cpu", "ROCm недоступний — падаю на cpu"
        why = "" if req in proven else "експериментальний ROCm (AMD): тотожність ще не доведено"
        return "cuda:0", why
    return req, ""


def hip_version(torch: Any) -> str:
    """Версія HIP із самого torch, а не назва API torch.cuda."""
    return str(getattr(getattr(torch, "version", None), "hip", None) or "")


def rocm_available(torch: Any) -> bool:
    """Карта мусить виконати ядро, а не лише з'явитися у списку."""
    try:
        return bool(hip_version(torch) and torch.cuda.is_available()
                    and float((torch.ones(4, device="cuda:0") * 2).sum()) == 8.0)
    except Exception:
        return False


def device_backend(device: str) -> str:
    """Назва для таблиці доведеності, ключа кешу й походження сегментації."""
    if device.startswith("cuda") and hip_version(sys.modules.get("torch")):
        return "rocm"
    return device.split(":")[0]


def mps_available(torch: Any) -> bool:
    """Чи є в цьому torch робочий MPS. Старі збірки не мають `backends.mps` зовсім."""
    mps = getattr(getattr(torch, "backends", None), "mps", None)
    try:
        return bool(mps is not None and mps.is_available())
    except Exception:
        return False


def on_accelerator(device: str) -> bool:
    """Чи йде прогін на карті — NVIDIA чи Apple. Для того, що «рахується на карті»;
    усе, що кличе `torch.cuda.*`, і далі питає саме `cuda`."""
    return device.startswith("cuda") or device == "mps"


#: Секунди поточної сторінки за етапами; скидаються перед кожною сторінкою.
#: 🔴 Навіщо: «карта ледь зайнята» людина читала як «читає процесором», хоча
#: на карті йшли і мережа сегментації, і sato, і розпізнавання — просто
#: недовго (звіт користувача 29.09.2026). Час по етапах із позначкою, де
#: кожен рахується, відповідає на це числом, а не здогадом.
#: Етапи вкладені: `segment` містить `seg_net` (а той — `gpu_wait`), `sato` і
#: `polygon`; `ocr` містить `segment` і `crops` (нарізка рядків `_line_crops`).
#: Кеш сегментації дає `segment` ≈ 0.
STAGES: dict[str, float] = {}


def _timed(fn: Any, name: str) -> Any:
    def call(*a: Any, **kw: Any) -> Any:
        t = time.perf_counter()
        try:
            return fn(*a, **kw)
        finally:
            STAGES[name] = STAGES.get(name, 0.0) + time.perf_counter() - t

    # 🔴 Спільний словник атрибутів: `ocr_page` пише собі `boxes`/`polys`, а
    # `_geom_of` читає їх через глобальне ім'я — тобто з обгортки.
    if hasattr(fn, "__dict__"):
        call.__dict__ = fn.__dict__
    call.__name__ = getattr(fn, "__name__", name)
    call.__doc__ = getattr(fn, "__doc__", None)
    return call


def install_stage_timers() -> None:
    """Обгорнути етапи сторінки таймерами. Ставиться ПІСЛЯ решти патчів,
    щоб міряти те, що справді виконується (sato на карті, лок, fast_geom)."""
    from kraken import blla
    from skimage import filters as skf

    if getattr(blla, "_stage_timers", False):
        return
    blla.compute_segmentation_map = _timed(blla.compute_segmentation_map, "seg_net")
    blla.calculate_polygonal_environment = _timed(blla.calculate_polygonal_environment,
                                                  "polygon")
    if hasattr(blla, "polygonize_page"):
        # fast_seam полігонізує сторінку пакетом, минаючи функцію вище
        blla.polygonize_page = _timed(blla.polygonize_page, "polygon")
    skf.sato = _timed(skf.sato, "sato")
    Segmenter.segment = _timed(Segmenter.segment, "segment")
    g = globals()
    g["ocr_page"] = _timed(g["ocr_page"], "ocr")
    # Нарізка рядків сидить усередині `ocr` і без свого таймера рахувалась би як
    # розпізнавання (замір 19.12.2026: 0.32 с на сторінку, 3 мс на рядок, —
    # той самий порядок, що й CPU-частина полігонів). `_line_crops.boxes`/`.polys`
    # читаються через глобальне ім'я — `_timed` ділить словник атрибутів.
    g["_line_crops"] = _timed(g["_line_crops"], "crops")
    blla._stage_timers = True


def page_stages(sec: float) -> dict[str, float]:
    """Етапи сторінки для мети: виміряні плюс похідні `recognize` і `other`.

    `recognize` = `ocr` − `segment` − `crops` (розпізнавання рядків моделлю);
    `other` = час сторінки − `ocr` (відкриття, контраст, орієнтація, запис).
    ⚠ До 19.12.2026 `crops` у мету не писався, і `recognize` містив нарізку.
    """
    out = {k: round(v, 2) for k, v in STAGES.items()}
    if "ocr" in STAGES:
        out["recognize"] = round(max(0.0, STAGES["ocr"] - STAGES.get("segment", 0.0)
                                     - STAGES.get("crops", 0.0)), 2)
        out["other"] = round(max(0.0, sec - STAGES["ocr"]), 2)
    return out


#: Пік VRAM поточної сторінки за етапами, МБ (`max_memory_allocated` під час
#: етапу, разом із вагами моделей у пам'яті). Скидається перед сторінкою.
#: 🔴 Навіщо: мета знала лише пік ВСІЄЇ сторінки, і він на 1 018 сторінках
#: DAZHO 1-78-1037 (05.10.2026) стояв 2 115–2 199 МБ — однаково для сторінки на
#: 5 рядків і на 183. Чий це пік, сегментатора чи розпізнавання, з такого числа
#: не видно, а саме від цього залежить, скільки шардів уміщає карта: пік під
#: локом карти буває один на всіх, пік без лока складається з сусідніми.
STAGE_VRAM: dict[str, int] = {}
#: Пік сторінки поза вікнами етапів (байти): етап скидає лічильник піку torch,
#: і без цього накопичувача пік сторінки зводився б до піку останнього етапу.
_PAGE_VRAM: dict[str, int] = {"alloc": 0, "reserved": 0}
#: Пристрій, на якому міряти пам'ять етапів; порожньо — не міряти (процесор).
_VRAM_DEVICE: list[str] = [""]
#: Віддавати кеш алокатора після КОЖНОГО етапу на карті (`--keep-cache` — ні).
#: 🔴 05.10.2026, 1×V100, 8 шардів: після мережі сегментації виділено лише
#: ваги (sato бачить 351 МБ), але звільнене лишалось у кеші процесу до кінця
#: сторінки — ще ~8 с полігонів і розпізнавання. nvidia-smi показував 3–4
#: процеси одночасно по 2.2–2.7 ГБ, і регулятор, бачачи 95% карти, звужував
#: флот 8 → 6, хоча реально виділеного там не було.
_EMPTY_AFTER_STAGE: list[bool] = [True]
#: Сторінка в роботі — для рядка `[htr-oom]`.
CURRENT_PAGE: list[str] = [""]
#: Пауза перед повтором після OOM, с: пік сусіднього шарда за цей час минає.
OOM_RETRY_SLEEP = 1.0
#: Рядкові кропи поточної сторінки: найширший і найвищий, пікселі кропа.
PAGE_LINES: dict[str, int] = {}


def is_cuda_oom(exc: BaseException) -> bool:
    """Чи це нестача пам'яті КАРТИ. `MemoryError` процесора сюди не входить:
    повтор його не лікує, і регулятор флоту рахує його інакше."""
    if type(exc).__name__ == "OutOfMemoryError":
        return True
    msg = str(exc)
    return ("CUDA out of memory" in msg or "CUBLAS_STATUS_ALLOC_FAILED" in msg
            or "CUDNN_STATUS_ALLOC_FAILED" in msg)


def _oom_stage(exc: BaseException) -> str:
    return str(getattr(exc, "_htr_stage", "") or "page")


def oom_line(stage: str, outcome: str) -> str:
    """Рядок про OOM для наглядача флоту: етап, сторінка, пам'ять процесу й карти.

    🔴 Формат розбирає регулятор (`_pump` у gpurunner): `ключ=значення` через
    пробіл. Слів «out of memory» тут навмисно немає — за ними старий регулятор
    рахує OOM і назавжди стискає флот, а відновлений пік (`outcome=retry`)
    сторінку не губить. `outcome=fail` — повтор не допоміг, сторінка впала.
    """
    bits = [f"stage={stage}", f"page={CURRENT_PAGE[0] or '?'}", f"outcome={outcome}"]
    dev = _VRAM_DEVICE[0]
    if dev:
        try:
            import torch

            free, total = torch.cuda.mem_get_info(torch.device(dev))
            bits += [f"alloc_mb={int(torch.cuda.memory_allocated(dev) / 2**20)}",
                     f"reserved_mb={int(torch.cuda.memory_reserved(dev) / 2**20)}",
                     f"free_mb={int(free / 2**20)}", f"total_mb={int(total / 2**20)}"]
        except Exception:
            pass
    if PAGE_LINES:
        bits.append(f"wmax={PAGE_LINES.get('wmax', 0)}")
    return "[htr-oom] " + " ".join(bits)


def vram_rest(device: str) -> dict[str, int]:
    """Скільки процес тримає на карті у спокої — після сторінки, кеш уже віддано.

    Без контексту CUDA (його регулятор додає сам). За цим числом регулятор
    флоту рахує, скільки процесів кожної ролі влізе: сегментатор без моделей
    розпізнавання тримає менше за читача, а nvidia-smi у контейнері Vast не
    каже, котрий процес чий.
    """
    if not device.startswith("cuda"):
        return {}
    try:
        import torch

        return {"vram_rest_mb": int(torch.cuda.memory_reserved(device) / 2**20)}
    except Exception:
        return {}


def _vram_fold(dev: str) -> None:
    import torch

    _PAGE_VRAM["alloc"] = max(_PAGE_VRAM["alloc"], int(torch.cuda.max_memory_allocated(dev)))
    _PAGE_VRAM["reserved"] = max(_PAGE_VRAM["reserved"],
                                 int(torch.cuda.max_memory_reserved(dev)))


def _vram_stage(fn: Any, name: str, retry: bool = False) -> Any:
    """Обгортка етапу на карті: пік VRAM етапу в `STAGE_VRAM`, етап — на OOM.

    `retry` — на OOM віддати кеш, перечекати пік сусіда й повторити етап ОДИН
    раз. Лише для етапів, чий вхід — готовий масив і повтор нічого не псує
    (мережа сегментації, sato, CLAHE). Під локом карти обгортка стоїть
    ВСЕРЕДИНІ лока, тож повтор теж іде під ним. Другий OOM летить далі, до
    повтору сторінки в циклі.
    """
    def call(*a: Any, **kw: Any) -> Any:
        dev = _VRAM_DEVICE[0]
        if not dev:
            return fn(*a, **kw)
        import torch

        _vram_fold(dev)
        torch.cuda.reset_peak_memory_stats(dev)
        try:
            try:
                return fn(*a, **kw)
            except Exception as exc:
                if not is_cuda_oom(exc):
                    raise
                if not hasattr(exc, "_htr_stage"):
                    exc._htr_stage = name
                if not retry:
                    raise
                print(oom_line(name, "retry"), flush=True)
                torch.cuda.empty_cache()
                time.sleep(OOM_RETRY_SLEEP)
                try:
                    return fn(*a, **kw)
                except Exception as exc2:
                    if is_cuda_oom(exc2) and not hasattr(exc2, "_htr_stage"):
                        exc2._htr_stage = name
                    raise
        finally:
            STAGE_VRAM[name] = max(STAGE_VRAM.get(name, 0),
                                   int(torch.cuda.max_memory_allocated(dev) / 2**20))
            # скільки етап лишив у кеші процесу — те, що бачить nvidia-smi
            STAGE_VRAM[name + "_resv"] = max(STAGE_VRAM.get(name + "_resv", 0),
                                             int(torch.cuda.memory_reserved(dev) / 2**20))
            # і скільки кеш сягав ПОСЕРЕДИНІ етапу: пачки голосу різної ширини
            # роздувають його вище за виділене (05.10.2026: читачі по 1.9–2.9 ГБ
            # у nvidia-smi при 745 МБ виділеного на PP-голосі)
            STAGE_VRAM[name + "_resv_peak"] = max(
                STAGE_VRAM.get(name + "_resv_peak", 0),
                int(torch.cuda.max_memory_reserved(dev) / 2**20))
            _vram_fold(dev)
            if _EMPTY_AFTER_STAGE[0]:
                torch.cuda.empty_cache()

    if hasattr(fn, "__dict__"):
        call.__dict__ = fn.__dict__
    call.__name__ = getattr(fn, "__name__", name)
    call.__doc__ = getattr(fn, "__doc__", None)
    return call


def call_with_oom_retry(run: Any, device: str) -> Any:
    """Сторінка, що впала на OOM карти, читається ще раз — один.

    Пік сусіднього шарда минає за секунду, і сторінка, яку він «задавив», на
    повторі проходить. Доти вона йшла у `failed` до догону, а наглядач рахував
    її OOM як привід назавжди зменшити флот (05.10.2026: один такий рядок
    зупинив 1×V100 на 6 шардах при 11 вільних ядрах).
    """
    try:
        return run()
    except Exception as exc:
        if not (device.startswith("cuda") and is_cuda_oom(exc)):
            raise
        print(oom_line(_oom_stage(exc), "retry"), flush=True)
        import torch

        torch.cuda.empty_cache()
        time.sleep(OOM_RETRY_SLEEP)
        try:
            return run()
        except Exception as exc2:
            if is_cuda_oom(exc2):
                print(oom_line(_oom_stage(exc2), "fail"), flush=True)
            raise


def install_vram_stages(device: str, keep_cache: bool = False) -> None:
    """Пік VRAM по етапах + повтор після OOM там, де він безпечний.

    Ставиться ПІСЛЯ патчів етапів (sato на карті, `seg_resize`) і ДО лока
    карти й таймерів: обгортка має опинитись під локом, а міряти те, що справді
    виконується.
    """
    if not device.startswith("cuda"):
        return
    from kraken import blla
    from skimage import filters as skf

    _VRAM_DEVICE[0] = device
    _EMPTY_AFTER_STAGE[0] = not keep_cache
    if getattr(blla, "_vram_stages", False):
        return
    blla.compute_segmentation_map = _vram_stage(blla.compute_segmentation_map,
                                                "seg_net", retry=True)
    skf.sato = _vram_stage(skf.sato, "sato", retry=True)
    fc = sys.modules.get("fast_clahe")
    if fc is not None and fc.STATE.get("device"):
        fc.equalize_adapthist_fast = _vram_stage(fc.equalize_adapthist_fast, "clahe",
                                                 retry=True)
    g = globals()
    g["kraken_decode_crops"] = _vram_stage(g["kraken_decode_crops"], "recog_kraken")
    g["pp_read_crops"] = _vram_stage(g["pp_read_crops"], "recog_pp")
    g["_parseq_decode"] = _vram_stage(g["_parseq_decode"], "recog_pysar")
    blla._vram_stages = True


def stages_summary(total: dict[str, float], pages: int, device: str,
                   gpu_sato: bool) -> str:
    """Середня сторінка за етапами з позначкою, де кожен рахується."""
    if not pages or not total:
        return ""
    on_card = on_accelerator(device)
    dev = "карта" if on_card else "процесор"
    # Без карти патч sato рахує torch на процесорі — процесор і є місцем
    # рахунку; прапорець без карти не переносить sato нікуди.
    sato_where = "карта" if gpu_sato and on_card else "процесор"

    def s(k: str) -> str:
        return f"{total.get(k, 0.0) / pages:.1f} с"

    bits = [f"сегментація {s('segment')} (мережа {s('seg_net')} · {dev}"]
    if "gpu_wait" in total:
        bits[-1] += f", з неї чекання карти {s('gpu_wait')}"
    bits[-1] += (f"; sato {s('sato')} · {sato_where}"
                 f"; полігони {s('polygon')} · процесор)")
    if "crops" in total:
        bits.append(f"нарізка рядків {s('crops')} · процесор")
    bits.append(f"розпізнавання {s('recognize')} · {dev}")
    bits.append(f"решта {s('other')} · процесор")
    return "середня сторінка: " + " · ".join(bits)


def _cpu_name() -> str:
    """Модель процесора тим ім'ям, яке людина впізнає («Intel(R) Core(TM) i7-…»)."""
    import platform
    import subprocess

    try:
        if sys.platform.startswith("linux"):
            for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
                if line.lower().startswith("model name"):
                    return line.split(":", 1)[1].strip()
        elif sys.platform == "darwin":
            got = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"],
                                 capture_output=True, text=True, timeout=5)
            if got.stdout.strip():
                return got.stdout.strip()
        elif sys.platform == "win32":
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                return str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).strip()
    except Exception:
        pass
    # ⚠ Linux на arm (Docker на Mac) моделі в /proc/cpuinfo не пише — тоді
    # лишається архітектура, і разом із числом потоків це вже щось.
    return platform.processor() or platform.machine() or "процесор"


def machine_label(device: str) -> str:
    """На чому йшло читання — для рядка підсумку.

    🔴 Без цього «19 с/стор» від однієї людини й «14 с» від іншої нема з чим
    порівняти: невідомо, карта це чи процесор, і який. Так 01.10.2026 заміри з
    чату не лягли поруч ні між собою, ні з нашими.
    """
    if device.startswith("cuda"):
        try:
            import torch

            name = torch.cuda.get_device_name(torch.device(device))
            return f"{name} (ROCm {hip_version(torch)})" if device_backend(device) == "rocm" else name
        except Exception:
            return device
    if device == "mps":
        # Карта Apple своєї назви в torch не має: вона частина того самого чипа.
        return f"{_cpu_name()} · карта Apple (MPS)"
    return f"{_cpu_name()}, {os.cpu_count() or '?'} потоків"


def install_gpu_lock(lock_path: Path, device: str, keep_cache: bool = False) -> None:
    """Серіалізувати між воркерами лише GPU-фазу сегментації — forward мережі.

    `blla.segment` = короткий forward сегментера на GPU (пік 2.2 ГБ VRAM при
    висоті 1800) + довга CPU-геометрія (векторизація, полігони, seam-carving).
    Накриваємо локом тільки forward і одразу віддаємо кеш алокатора: тоді
    паралельні шарди молотять CPU-частину одночасно, а піки VRAM не збігаються
    і в 4 ГБ GTX 1650 вміщається 3 воркери замість одного. Без лока три
    одночасні forward'и = 6.6 ГБ = OOM.

    ⚠ Лише forward, і це заміряно, а не за звичкою (05.10.2026, 1×V100, 56
    сторінок DAZHO 1-78-1037, пік етапу разом із вагами): мережа сегментації
    2134 МБ, CLAHE 901, PP-голос 745, sato 351, Писар 348. sato піку не має
    взагалі (рівень ваг), а заведений під лок разом із CLAHE підняв чекання
    карти з 0.2 до 1.2 с на сторінку вже на п'яти шардах — на більшому флоті лок
    став би стелею темпу. Середні піки (CLAHE, голоси) враховує регулятор флоту
    часткою процесів, що в піку одночасно.
    """
    from kraken import blla

    ctx = _file_lock_ctx(lock_path)

    def under_lock(orig):
        def locked(*a, **kw):
            t = time.perf_counter()
            with ctx():
                STAGES["gpu_wait"] = STAGES.get("gpu_wait", 0.0) + time.perf_counter() - t
                try:
                    return orig(*a, **kw)
                finally:
                    # empty_cache віддає пам'ять ОС — це і тримає піки шардів
                    # роз'єднаними, і водночас змушує наступну алокацію йти в
                    # драйвер замість кешу. `--keep-cache` дає зміряти, що з двох
                    # дорожче.
                    if device.startswith("cuda") and not keep_cache:
                        import torch
                        torch.cuda.empty_cache()
                    elif device == "mps" and not keep_cache:
                        # Пам'ять Apple-карти — пам'ять машини: кеш алокатора
                        # Metal, не відданий після forward, тримав би її
                        # гігабайтами в кожному шарді одночасно.
                        import torch
                        torch.mps.empty_cache()
        return locked

    blla.compute_segmentation_map = under_lock(blla.compute_segmentation_map)


# ── OCR ──────────────────────────────────────────────────────────────────────
def load_recognizer(model: str, engine: str, device: str, half: bool = False,
                    *, pp_vram_mb: int | None = None):
    """Розпізнавач для рушія. Для parseq — та сама завантажувалка, що в
    `pysar_lines_infer.load_pysar` (гіперпараметри беруться з чекпойнта, інакше
    `load_state_dict` тихо лишає половину ваг випадковими), імпортована, а не
    скопійована — щоб формат чекпойнта описувався в одному місці.

    `half` — ваги PARSeq у fp16 (див. `--pysar-fp16`); вхід батча приводиться
    до типу ваг у місці декоду (`_weights_dtype`)."""
    if engine == "kraken":
        from kraken.lib import models as kmodels
        return kmodels.load_any(model, device=device)
    if engine == "ppocr":
        return load_pp(model, device, vram_mb=pp_vram_mb)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from pysar_lines_infer import load_pysar
    net, hw = load_pysar(Path(model), device)
    return (net.half() if half else net), hw


def _weights_dtype(model):
    """Тип ваг моделі — до нього приводиться вхідний батч."""
    return next(model.parameters()).dtype


def pysar_fp16_wanted(mode: str, device: str) -> tuple[bool, str]:
    """Чи читати Писаря в fp16 на цій карті: (так/ні, причина для лога).

    `auto` вмикає лише там, де є тензорні ядра: Volta і новіші (compute
    capability ≥ 7.0), крім GTX 16xx — це Turing без тензорних ядер. Заміряно
    30.09.2026: RTX 3060 fp32 → fp16 ×2.7 (52 → 141 рядок/с на всю карту),
    GTX 1650 — утричі ПОВІЛЬНІШЕ. Pascal (GTX 10xx) у fp16 ще гірший.
    """
    if mode == "off" or not device.startswith("cuda"):
        return False, "вимкнено" if mode == "off" else "не cuda"
    if mode == "on":
        return True, "примусово"
    if device_backend(device) == "rocm":
        return False, "ROCm: fp16 auto ще не доведено"
    import torch
    idx = int(device.split(":")[1]) if ":" in device else 0
    name = torch.cuda.get_device_name(idx)
    major, minor = torch.cuda.get_device_capability(idx)
    if major < 7:
        return False, f"{name}: sm_{major}{minor} без тензорних ядер"
    if "GTX 16" in name:
        return False, f"{name}: Turing без тензорних ядер"
    return True, f"{name}: sm_{major}{minor}"


#: Паддінг кропа для kraken-голосу. 16 — рідний дефолт `rpred`, і саме він
#: робить голос тотожним окремому прогону тієї ж моделі. Число не косметичне:
#: заміряно на 233 рядках ДАВО 904-24-24 проти еталонного `rpred.rpred`
#:   pad=(16,0)  CER 0.0000, дослівно 233/233   ← беремо
#:   pad=0       CER 0.1307, дослівно  63/233   ← так декодував рятувальний прохід
#: Тобто без паддінгу другий рушій читає замітно гірше, ніж уміє, і мовчки:
#: текст лишається схожим на текст, тому в очі це не впадає.
KRAKEN_VOICE_PAD = 16
#: Розмір батча kraken-голосу; 1 = тотожність окремому прогону (див.
#: `kraken_decode_crops`). Виставляється один раз із `main` за `--voice-batch`.
#:
#: 🔴 Дефолт 8 — за заміром 06.09.2026 на 661 рядку ДАВО 904-24-24 (10 стор.,
#: еталон = по одному):
#:
#:   батч   CER     дослівно   с/стор   VRAM
#:      1   0.0000  661/661    1.28     0.09 ГБ
#:      8   0.0080  569/661    0.60     0.55  ← беремо
#:     16   0.0084  565/661    0.57     1.07
#:     32   0.0087  562/661    0.74     2.12
#:
#: 8 дає той самий виграш у часі, що 16 і 32 (удвічі), при +0.46 ГБ на шард;
#: 16 і 32 лише дорожчі за пам'яттю. Ціна — ~0.8% символів у теці голосу
#: (14% рядків відрізняються хоч одним символом); факт батча пишеться в мету
#: (`voice_batch`), щоб теки Дяка різних прогонів були порівнянні свідомо.
VOICE_BATCH = 8


def load_kraken_voice(model: str, device: str) -> tuple:
    """kraken-модель як голос: декодує вже нарізані кропи, без своєї сегментації.

    Повертає `(net, transforms, channels)`. Трансформи будуються з входу самої
    мережі (`net.nn.input`), як це робить `rpred`, — висота й кількість каналів
    у Дяка і Скриби різні від PARSeq-івських, і брати їх «за домовленістю» не
    можна.
    """
    from kraken.lib import models as kmodels
    from kraken.lib.dataset import ImageInputTransforms

    net = kmodels.load_any(model, device=device)
    _b, ch, h, w = net.nn.input
    tr = ImageInputTransforms(batch=1, height=h, width=w, channels=ch,
                              pad=(KRAKEN_VOICE_PAD, 0), valid_norm=False,
                              force_binarization=False)
    return net, tr, ch


#: Пачка PP-моделі — стеля РЯДКІВ за прохід мережі. Понад 8 темп майже не
#: росте (замір 04.10.2026, GTX 1650, найширші рядки 224-1-1112: пачка 1 —
#: 0.56 с/рядок, 8 — 0.26, 16 — 0.27), а пам'ять росте лінійно. Виставляється з
#: `main` за `--pp-batch`.
PP_BATCH = 16
#: Пік VRAM PP-OCRv6 на 1000 px сумарної ширини пачки в масштабі моделі (рядок
#: доповнюється до найширшого в пачці): той самий замір — 44…53 МБ.
PP_MB_PER_KPX = 0.055 * 1000
#: Скільки VRAM дати одній пачці PP, МБ — стала, а не частка карти. 🔴 Частка
#: (була 20%) — це 20% НА КОЖЕН шард: на V100 16 ГБ пачка могла брати 3.2 ГБ у
#: кожному з шардів, і регулятор флоту садив менше шардів. Замір 04.10.2026
#: (V100, 10 сторінок, три моделі): 1 шард — пік 3385 → 3025 МБ, 4 шарди разом —
#: 7561 → 6535 МБ, розпізнавання 3.94 → 4.08 с/стор, стіна 4 шардів та сама.
#: На 4-ГБ домашній карті 768 ≈ колишні 20% (820 МБ). Ручка — `--pp-vram-mb`.
PP_VRAM_MB = 768
#: На RX 7900 XT ліміт 768 МіБ змінював склад пачок Дяка (PR #54).
#: Більший бюджет зменшує дроблення, але не гарантує збігу з CPU.
PP_ROCM_VRAM_MB = 4096
#: 🔴 Чому бюджет пам'яті, а не лише число рядків. Пачка з 16 найширших рядків
#: коштує +1.57 ГБ, і на 4 ГБ поруч із Писарем `reserved` росло до 5.5 ГБ:
#: Windows пускає CUDA у спільну системну пам'ять, і прохід мережі сповзав у
#: RAM — та сама сторінка читалась то 9, то 96 с (224-1-1112, 04.10.2026).
#: Помилки при цьому немає, є лише час, тому межа мусить стояти до проходу.
PP_CANVAS_MPX = 40.0
#: Злиття BatchNorm і гілок RepDWConv у PP-моделі (`patches/pp_fuse.py`): текст
#: побітово той самий, розпізнавання −7% (V100, 10 сторінок). Вимикач — `--no-pp-fuse`.
PP_FUSE = True
#: Точність основи PP-моделі на карті (`patches/pp_fp16.py`), `--pp-precision`.
#: `auto` (дефолт з 18.11.2026) — fp16 з кошиками форм там, де є тензорні ядра
#: (те саме правило, що для Писаря, `pysar_fp16_wanted`), інакше fp32.
#: Без кошиків fp16 на справжніх сторінках у 5.5 раза ПОВІЛЬНІШИЙ: кожна нова
#: форма пачки — новий вибір ядер cuDNN (V100, 04.10.2026). З кошиками 64 px форм
#: кілька десятків, і розпізнавання на V100 швидше на 59 % (бенч 240 сторінок
#: ДАХмО 315-1-7709, три голоси, 18.11.2026). Якість не гірша: «індекс FS» (178 рук,
#: Дяк v16) прізвища 59.0 → 60.8 %, мірило назв Регента 95.7 → 95.9 % пошуком;
#: на GTX 1650 той самий fp16 учетверо повільніший — тому `auto`, а не fp16 скрізь.
PP_PRECISION = "auto"
#: Як часто віддавати кеш алокатора після PP-читання сторінки (1 — щоразу, як
#: було). Ручка заміру: `NYSH_PP_EMPTY_EVERY`.
PP_EMPTY_EVERY = max(1, int(os.environ.get("NYSH_PP_EMPTY_EVERY", "1") or 1))
_PP_EMPTY_N: list[int] = [0]

#: Крок кошика ширини, px (`patches/pp_bucket.py`, `--pp-bucket`); діє лише з fp16.
#: 64 замість 256: той самий приріст темпу (+59 % проти +47 %) і вдвічі менша зміна
#: тексту голосу. 0 — без кошиків.
PP_BUCKET = 64


def _pp_half(rec, why: str = "") -> None:  # type: ignore[no-untyped-def]
    """Увімкнути fp16 основи PP-моделі; збій — лише попередження."""
    try:
        if str(_PATCHES_DIR) not in sys.path:
            sys.path.insert(0, str(_PATCHES_DIR))
        import pp_fp16

        pp_fp16.enable_fp16(rec)
        print(f"[htr-run] PP-точність: fp16 основа ({why})", flush=True)
    except Exception as exc:  # прискорювач, а не умова роботи
        print(f"[htr-run] ⚠ fp16 для PP-моделі не ввімкнено ({type(exc).__name__}: "
              f"{exc}) — читаю у fp32", flush=True)



#: ⬅ Моделі письма справа наліво, за префіксом імені ваг. Мережа читає смужку зліва направо,
#: тож текст іде з неї у порядку екрана; kraken перекладає його в порядок читання (BiDi), і
#: основа рядка мусить бути та сама, що в трені (`base_dir="R"`). Типове вгадування за першою
#: літерою ставить не на місце число чи крапку на краю рядка.
PP_RTL_PREFIXES = ("melamed_",)


def pp_bidi(model: str) -> str:
    """Напрямок рядка для BiDi: `R` — модель письма справа наліво, `` — як вирішить kraken."""
    return "R" if Path(model).name.lower().startswith(PP_RTL_PREFIXES) else ""


#: 📏 Поле трену, px у масштабі моделі: читання рахує стільки ж порожнього праворуч від рядка, скільки
#: бачив трен (kraken доповнює кожен рядок до `max_width` = 2560). Як і чому — `patches/pp_pole.py`.
#: Діє на всі PP-моделі прогону: основну, голоси, рятунок, клітинки. 0 — читати без поля, як до 23.12.2026.
PP_TRAIN_WIDTH = [2560]
#: Порожній хвіст, який поле додає до входу (`pp_pole.TAIL`): за ним рахується пам'ять пачки.
PP_POLE_TAIL = 128


def _pp_budget_px(device: str, total_mb: float, requested_mb: int | None) -> float:
    if requested_mb is None:
        requested_mb = PP_ROCM_VRAM_MB if device_backend(device) == "rocm" else PP_VRAM_MB
    mb = max(256.0, min(float(requested_mb), 0.5 * total_mb))
    return mb / PP_MB_PER_KPX * 1000


def load_pp(model: str, device: str, *, vram_mb: int | None = None) -> tuple:
    """PP-OCRv6 (`.safetensors`, kraken ≥ 7.1) → `(модель, конфіг, бюджет px)`.

    🔴 `num_line_workers=0` обов'язковий. Дефолт kraken — 2 процеси-нарізувачі,
    і кожен отримує кадр на кожен виклик: заміряно 05.09.2026 — учетверо
    ПОВІЛЬНІШЕ, а не швидше. Нарізати тут нічого: кропи вже готові.

    🔴 Підготовка — ОДИН раз. `RecognitionTaskModel.predict` кличе
    `prepare_for_inference` на кожен виклик, а та щоразу будує новий Lightning
    `Fabric` і переносить модель на пристрій. Тому тут вона кличеться сама, а
    читання йде через `predict` самої мережі, де підготовки немає.
    """
    from kraken.configs import RecognitionInferenceConfig
    from kraken.tasks import RecognitionTaskModel

    task = RecognitionTaskModel.load_model(model)
    budget_px = float("inf")
    if device.startswith("cuda"):
        import torch

        idx = int(device.split(":")[1]) if ":" in device else 0
        cfg = RecognitionInferenceConfig(accelerator="gpu", device=[idx],
                                         batch_size=PP_BATCH, num_line_workers=0)
        total_mb = torch.cuda.get_device_properties(idx).total_memory / 2**20
        budget_px = _pp_budget_px(device, total_mb, vram_mb)
    elif device == "mps":
        # Lightning Fabric знає Apple-карту як окремий акселератор, і пристрій
        # там один.
        # 🔴 Стелі пікселів пачки тут НЕМАЄ — як на процесорі, і це не недогляд.
        # PP-модель без поля трену не інваріантна до пачки: ті самі 120 рядків Дяка, читані
        # пачками й по одному, збіглись лише в 41 (17.11.2026). З полем (`pp_pole`, з 23.12.2026)
        # різниться 5 рядків із 1215, і то на знак-два (28.12.2026, Дяк v19). Перша редакція
        # рахувала стелю від `torch.mps.recommended_max_memory()`, і пачки
        # складались інакше, ніж на процесорі: 72 з 376 рядків голосу розійшлись.
        # З тією самою розкладкою MPS і процесор дали 120/120 тотожних — пачками
        # і по одному. Пам'ять пачки й так обмежена `PP_BATCH` рядками, а
        # пам'ять Apple-карти — це пам'ять машини.
        cfg = RecognitionInferenceConfig(accelerator="mps", device=1,
                                         batch_size=PP_BATCH, num_line_workers=0)
    else:
        cfg = RecognitionInferenceConfig(accelerator="cpu", batch_size=PP_BATCH,
                                         num_line_workers=0)
    if pp_bidi(model):
        cfg.bidi_reordering = pp_bidi(model)
    task.net.prepare_for_inference(cfg)
    if PP_FUSE:
        try:
            if str(_PATCHES_DIR) not in sys.path:
                sys.path.insert(0, str(_PATCHES_DIR))
            import pp_fuse
            pp_fuse.fuse_ppocr(task.net.nn)
        except Exception as exc:  # прискорювач, а не умова роботи
            print(f"[htr-run] ⚠ злиття BN у PP-моделі не вдалося ({type(exc).__name__}: "
                  f"{exc}) — читаю без нього", flush=True)
    half, why = pp_fp16_wanted(PP_PRECISION, device)
    if half:
        _pp_half(task.net.nn, why)
        if PP_BUCKET > 0:
            _pp_bucket(task.net.nn, PP_BUCKET)
    # не прискорювач, а умова якості: збій тут мусить зупинити прогін, а не промовчати
    if str(_PATCHES_DIR) not in sys.path:
        sys.path.insert(0, str(_PATCHES_DIR))
    import pp_pole

    pp_pole.enable_train_width(task.net.nn, PP_BUCKET if half and PP_BUCKET > 0 else 32)
    if device == "mps":
        _mps_contiguous(task.net.nn)
    return task.net, cfg, budget_px


def _mps_contiguous(rec) -> None:  # type: ignore[no-untyped-def]
    """Логіти PP-моделі на карті Apple — суцільною копією, а не переставленим видом.

    🔴 kraken віддає їх як `permute(0, 2, 1).unsqueeze(2)`, тобто несуміжним видом. На macOS 14
    наступна операція з ним валила весь процес: «'mps.reshape' op the result shape is not
    compatible», rc=-6, жодної прочитаної сторінки (#99; Скриба PPv7 і Дяк v19, M2, torch 2.14).
    На macOS 27 того самого збою немає. Послідовність — рівно та, яку перевірено на машині, де
    падало: коротша не перевірена. Значення ті самі, міняється лише розкладка в пам'яті.
    Ставиться останньою, поверх поля трену, щоб стояти одразу перед softmax.
    """
    import torch

    inner = rec.forward

    def forward(*a, **k):  # type: ignore[no-untyped-def]
        logits, *rest = inner(*a, **k)
        logits = (logits.squeeze(2).contiguous().unsqueeze(2)
                  .clone(memory_format=torch.contiguous_format))
        return (logits, *rest)

    rec.forward = forward


def pp_fp16_wanted(mode: str, device: str) -> tuple[bool, str]:
    """Чи читати PP-модель у fp16: (так/ні, причина). `auto` — за картою, як Писар."""
    if mode == "fp32" or not device.startswith("cuda"):
        return False, "fp32" if mode == "fp32" else "не cuda"
    if mode == "fp16":
        return True, "примусово"
    return pysar_fp16_wanted("auto", device)


def _pp_bucket(rec, step: int) -> None:  # type: ignore[no-untyped-def]
    """Кошики форм пачки для PP (`patches/pp_bucket.py`); збій — лише попередження."""
    try:
        if str(_PATCHES_DIR) not in sys.path:
            sys.path.insert(0, str(_PATCHES_DIR))
        import pp_bucket

        pp_bucket.enable_bucket(rec, step)
        print(f"[htr-run] PP: кошики форм, крок {step} px", flush=True)
    except Exception as exc:  # прискорювач, а не умова роботи
        print(f"[htr-run] ⚠ кошики форм для PP не ввімкнено ({type(exc).__name__}: "
              f"{exc})", flush=True)


def _pp_scaled_width(crop, height: int) -> float:
    """Ширина рядка в масштабі моделі: рядок масштабується до її висоти."""
    w, h = crop.size
    return w * height / max(1, h)


def _pp_groups(crops: list, order: list[int], height: int,
               budget_px: float, train_width: int = 0) -> list[list[int]]:
    """Кропи (у порядку `order`, за зростанням ширини) → пачки, по прогону мережі.

    Пачка закривається, коли б наступний рядок перевищив стелю рядків
    (`PP_BATCH`), бюджет пам'яті (рядків × найширший у масштабі моделі —
    доповнення йде до найширшого) або стелю полотна (найширший × сума висот).
    Рядок, що сам по собі за бюджетом, іде окремою пачкою, а не губиться.
    `train_width` — поле трену (`PP_TRAIN_WIDTH`): пам'ять рахується разом із хвостом.
    """
    cap_px = PP_CANVAS_MPX * 1e6
    groups: list[list[int]] = []
    cur: list[int] = []
    sum_h = 0
    wmax = 0.0
    wraw = 0
    for i in order:
        w, h = crops[i].size
        sw = _pp_scaled_width(crops[i], height)
        if train_width and sw < train_width:
            sw = min(float(train_width), sw + PP_POLE_TAIL)
        nw, nraw = max(wmax, sw), max(wraw, w)
        if cur and (len(cur) >= PP_BATCH or nw * (len(cur) + 1) > budget_px
                    or nraw * (sum_h + h) > cap_px):
            groups.append(cur)
            cur, sum_h, wmax, wraw = [], 0, 0.0, 0
            nw, nraw = sw, w
        cur.append(i)
        sum_h += h
        wmax, wraw = nw, nraw
    if cur:
        groups.append(cur)
    return groups


def pp_read_crops(pp: tuple, crops: list) -> list[tuple[str, float]]:
    """Прочитати готові кропи PP-моделлю → `(текст, conf)` у порядку `crops`.

    Кропи складаються в стовпчик на полотно, кожен — своїм bbox-рядком; kraken
    вирізає bbox точним `im.crop` (7.1.1, `extract_polygons`, гілка bbox), тож
    модель бачить рівно ті пікселі, що й Писар. Так само ріже корпус трену
    (`train/cut.py`: `extract_polygons` з випрямленням рядка). Для RGB-моделі
    bbox і baselines готуються однаково (центрова нормалізація — лише для
    одноканальних), тож рядок іде тим самим шляхом, що в трені.

    Пачки — за шириною в масштабі моделі (рішення 04.10.2026 «оптимізувати»,
    п.1): рядок доповнюється до найширшого в пачці, тож одна шапка таблиці
    робила дорогою всю пачку. Одне полотно = одна пачка = один прохід мережі.
    Вихід повертається у вихідний порядок. Збій пачки (OOM) не гасить її
    рядки: вона перечитується по одному кропу — та сама засада, що в
    `_decode_in_batches`.
    """
    import torch
    from kraken.containers import BBoxLine, Segmentation

    net, cfg, budget_px = pp
    height = int(net.input[2]) or 96
    _pp_clock = [0.0]
    _t_all = time.perf_counter()
    out: list[tuple[str, float]] = [("", 0.0)] * len(crops)
    order = sorted((i for i, c in enumerate(crops) if c.width > 0 and c.height > 0),
                   key=lambda i: _pp_scaled_width(crops[i], height))

    def read(idxs: list[int]) -> list[tuple[str, float]]:
        w = max(crops[i].width for i in idxs)
        cv = Image.new("RGB", (w, sum(crops[i].height for i in idxs)), (0, 0, 0))
        lines, y = [], 0
        for k, i in enumerate(idxs):
            c = crops[i]
            cv.paste(c.convert("RGB"), (0, y))
            lines.append(BBoxLine(id=f"l{k}", bbox=(0, y, c.width, y + c.height)))
            y += c.height
        seg = Segmentation(type="bbox", imagename="crops", text_direction="horizontal-lr",
                           script_detection=False, lines=lines)
        cfg.batch_size = len(idxs)            # уся пачка — один прохід мережі
        t0 = time.perf_counter()
        recs = list(net.predict(im=cv, segmentation=seg))
        _pp_clock[0] += time.perf_counter() - t0
        if len(recs) != len(idxs):
            raise RuntimeError(f"PP віддав {len(recs)} рядків із {len(idxs)}")
        res = []
        for r in recs:
            text = unicodedata.normalize("NFC", str(r.prediction or "")).strip()
            cs = [float(x) for x in (r.confidences or [])]
            res.append((text, float(np.mean(cs)) if cs else 0.0))
        return res

    cuda = torch.cuda.is_available()
    pole = getattr(getattr(net, "nn", None), "_nysh_pole", None)
    width = int(PP_TRAIN_WIDTH[0] or 0) if pole is not None else 0
    if pole is not None:
        pole["width"] = width                 # одна модель у черзі читає справи з полем і без нього
    for grp in _pp_groups(crops, order, height, budget_px, width):
        try:
            got = read(grp)
        except Exception as exc:
            if cuda and is_cuda_oom(exc):
                print(oom_line("recog_pp", "split"), flush=True)
            if cuda:
                torch.cuda.empty_cache()
            got = []
            for i in grp:
                try:
                    got += read([i])
                except Exception:
                    got.append(("", 0.0))
        for i, r in zip(grp, got, strict=True):
            out[i] = r
    if cuda:
        # пачки різної форми фрагментують кеш алокатора; без цього `reserved`
        # росте від сторінки до сторінки, доки не вилізе за фізичну VRAM.
        # `NYSH_PP_EMPTY_EVERY=N` — віддавати кеш раз на N викликів (замір
        # 19.11.2026: чи не з'їдають синхронізації драйвера час трьох голосів).
        _PP_EMPTY_N[0] += 1
        if _PP_EMPTY_N[0] % PP_EMPTY_EVERY == 0:
            t_e = time.perf_counter()
            torch.cuda.empty_cache()
            STAGES["pp_empty_cache"] = STAGES.get("pp_empty_cache", 0.0) + time.perf_counter() - t_e
    # Час PP-читання: увесь виклик і прохід kraken `predict` (вирізання рядка з
    # полотна, масштаб, мережа, CTC). Різниця — склеювання полотна й пачок.
    STAGES["pp_total"] = STAGES.get("pp_total", 0.0) + time.perf_counter() - _t_all
    STAGES["pp_predict"] = STAGES.get("pp_predict", 0.0) + _pp_clock[0]
    return out


def pp_decode_crops(pp: tuple, crops: list) -> list[str]:
    """Голос PP-моделі: лише тексти, порядок і довжина = як у `crops`."""
    return [t for t, _ in pp_read_crops(pp, crops)]


def _decode_in_batches(items: list, batch: int, run_batch, run_one,
                       on_batch_error=None) -> list[str]:
    """Чиста схема батчевого декоду: кошики по `batch`, а при збої кошика —
    фолбек по одному. Порядок і довжина результату = як у `items`.

    🔴 Винесено з `kraken_decode_crops` заради єдиного правила: **один битий
    кроп не сміє знулити кошик.** До 05.09.2026 гілка батча робила
    `out += [""] * len(chunk)` — тобто при батчі 32 одна зіпсована стрічка
    мовчки стирала 32 рядки другого голосу, а на 75-рядковій сторінці це 40%
    голосу, і виглядало це як «Дяк тут нічого не прочитав». Тепер збій кошика
    → кожен його кроп читається окремо, і порожнім лишається лише той, що
    падає сам.

    Без torch — щоб схему можна було довести тестом там, де рушіїв немає.
    `on_batch_error` кличеться перед фолбеком (для `torch.cuda.empty_cache`
    після OOM: без нього наступний кошик впаде так само).
    """
    out: list[str] = []
    if batch <= 1:
        for it in items:
            try:
                out.append(run_one(it))
            except Exception:
                out.append("")
        return out
    for j in range(0, len(items), batch):
        chunk = items[j:j + batch]
        try:
            res = list(run_batch(chunk))
            if len(res) != len(chunk):
                raise RuntimeError(f"кошик віддав {len(res)} рядків із {len(chunk)}")
            out += res
        except Exception:
            if on_batch_error is not None:
                on_batch_error()
            for it in chunk:
                try:
                    out.append(run_one(it))
                except Exception:
                    out.append("")
    return out


def kraken_decode_crops(voice: tuple, crops: list, batch: int = 1) -> list[str]:
    """Прочитати готові кропи kraken-моделлю. Порядок і довжина = як у `crops`.

    Батч і тотожність (заміряно на 233 рядках ДАВО 904-24-24 проти еталонного
    `rpred.rpred`, повний протокол — HTR_HISTORY.md «Паддінг: ціна тотожності»):

        по одному, pad=(16,0)        CER 0.0000  дослівно 233/233  1.4–3.3 с/стор
        батч 16, той самий pad       CER 0.0095  дослівно 193/233  0.7–1.6 с/стор
        батч + сортування за шириною CER 0.0068–0.0135  196/233   1.7 с/стор
        по одному, pad=0             CER 0.1307  дослівно  63/233

    Тобто батч робить голос удвічі дешевшим ціною ~1% символів; паддінг тут ні
    до чого (нулями / «папером» / краєм — той самий CER): різницю дають самі
    згортки по довшій стрічці й округлення `seq_len` у kraken. Сортування за
    шириною ВЖЕ пробували — дослівності не повертає і час не покращує, тому
    кошиків тут немає навмисно. `batch=1` лишається як режим звірки з еталоном.

    ⚠ Раніше в цьому докстрінгу стояло «1.4 → 3.3 с/стор» як ціна точності —
    хибне прочитання таблиці: 1.4–3.3 це розкид методу «по одному», а не
    перехід.
    """
    import torch

    net, tr, ch = voice
    mode = "L" if ch == 1 else "RGB"

    def _norm(s) -> str:
        return unicodedata.normalize("NFC", str(s or "")).strip()

    def run_one(c) -> str:
        t = tr(c.convert(mode))
        with torch.no_grad():
            pr = net.predict_string(t.unsqueeze(0))
        return _norm(pr[0] if pr else "")

    def run_batch(chunk) -> list[str]:
        tt = [tr(c.convert(mode)) for c in chunk]
        wmax = max(x.shape[-1] for x in tt)
        lens = torch.tensor([x.shape[-1] for x in tt])
        padded = torch.stack([
            torch.nn.functional.pad(x, (0, wmax - x.shape[-1])) for x in tt])
        try:
            with torch.no_grad():
                res = net.predict_string(padded, lens)
        except Exception as exc:
            # кошик перечитається по одному (`_decode_in_batches`) — для
            # наглядача це відновлений пік, а не загублена сторінка
            if is_cuda_oom(exc):
                print(oom_line("recog_kraken", "split"), flush=True)
            raise
        return [_norm(s) for s in res]

    def after_batch_error() -> None:
        # OOM у кошику лишає алокатор у тому самому стані — без цього фолбек
        # по одному впаде на першому ж кропі
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

    return _decode_in_batches(crops, batch, run_batch, run_one, after_batch_error)


#: Запас угору для кропів PP-моделей, частка висоти рядка (`--pp-line-lift`).
#: 0 — вимкнено, кроп тотожний попередньому.
PP_LINE_LIFT = [0.0]

#: ↔ Боковий запас кропів PP-моделі, частка медіанної висоти рядка (`--pp-side-pad`).
#: 0 — вимкнено, кроп тотожний попередньому.
#:
#: Навіщо. Базова лінія `blla` на бланках рабинатських книг закінчується на 10–40 px раніше за
#: край слова. В івриті рядок починається справа, тож у кропі бракує першої літери імені.
PP_SIDE_PAD = [0.0]
#: Запас, з яким модель училась, — за префіксом імені ваг. Вмикає модель, а не людина: на інших
#: кропах вона читає не те, на чому натренована, і помітити це можна лише оком.
PP_SIDE_PAD_BY_PREFIX = (("melamed_", 0.5),)


def pp_side_pad(model: str, asked: float | None = None) -> float:
    """Боковий запас для основної моделі: сказане явно (`--pp-side-pad`), інакше — за моделлю."""
    if asked is not None:
        return max(0.0, float(asked))
    name = Path(model).name.lower()
    return next((v for k, v in PP_SIDE_PAD_BY_PREFIX if name.startswith(k)), 0.0)


#: 🔆 Кропи — із сирого кадру, навіть коли сторінку сегментовано на посиленому (`--enhance`).
#: Меламед учився на сирих кропах, і контраст йому шкодить: дві бліді контрольні сторінки
#: (44 рядки) — 33 % похибки літер на сирих проти 60 % на `clahesmooth` (23.12.2026). Рядки
#: шукаються на посиленому, як і для трену: там їх знаходиться більше.
PP_RAW_CROPS_PREFIXES = ("melamed_",)
PP_RAW_CROPS = [False]


def pp_raw_crops(model: str) -> bool:
    """Чи модель читає сирі кропи незалежно від посилення сторінки."""
    return Path(model).name.lower().startswith(PP_RAW_CROPS_PREFIXES)


def side_pad_voices_refusal(model: str, voices: list[str], pad: float) -> str:
    """Чому прогін із такими голосами не можна починати; "" — можна.

    Голоси читають кропи основної моделі. Модель із боковим запасом поруч з іншою означає, що
    одна з двох читає чужі кропи, а текст при цьому виглядає звичайно.
    """
    if not voices:
        return ""
    if pad > 0:
        return (f"{Path(model).name} читає кропи з боковим запасом {pad:g}, голоси поруч читали б їх "
                f"теж: окремий прогін без --models")
    own = [Path(v).name for v in voices if pp_side_pad(v) > 0]
    if own:
        return (f"{', '.join(own)} читає лише кропи з боковим запасом, а тут їх ріже "
                f"{Path(model).name}: окремий прогін `--model {own[0]}`")
    return ""


#: 🔢 Вузький рядок (рамка вища за ширину): ширина кропа, у висотах рамки (`--narrow-widen`).
#: 0 — вимкнено. Рамка «вузька», коли ширина / висота < `NARROW_RATIO`.
#:
#: Навіщо. На цифровій графі таблиці (вік, лічильник сповідки, номер двору) `blla` дає
#: рамку вужчу за саму цифру: пляма під однією цифрою коротка, і полігон обтискає її
#: смужкою. Модель отримує половину знака. Замір на золоті сповідки 1886 (ДАХмО ф.18
#: спр.800, 1167 чисел, звірених двома розмітниками, Писар v31): вузьку рамку мають
#: 74 % однозначних чисел і 23 % двозначних; вірно з бойовою рамкою 64 % і 83 %, з
#: кропом завширшки з висоту рамки — 86 % і 94 %; разом 88.5 % → 92.9 %. Кроп ширший
#: (1.3) дає менше (92.1 %): у нього заходить лінійка графи. Розширювати ВСІ рамки
#: однаковим запасом гірше — нормальні двозначні падають 96 → 93 %.
#: Текстовий рядок завжди ширший за висоту, тож правило його не зачіпає.
#: Геометрія рядка (рамка, полігон у `.lines.json`) лишається вихідною — як із `lift`.
NARROW_WIDEN = [1.0]
NARROW_RATIO = 0.8


def _widen_narrow(im: Image.Image, box: list | None, top: int | None = None,
                  baseline: list | None = None) -> tuple[Image.Image, tuple[int, int, int, int]] | None:
    """Кроп вузького рядка — прямокутником завширшки `NARROW_WIDEN` висот рамки, по центру.

    None — рядок не вузький (або правило вимкнене), і кроп лишається з полігона. Інакше —
    (кроп, прямокутник кропу): з прямокутника береться рамка рядка у виході (див. `_add`).
    🔴 Кличеться ДО фільтра `PARSEQ_MIN_CROP_W`: полігон одиниці буває вужчий за 8 px,
    і без цього порядку саме найвужчі цифри відсіювались би раніше, ніж їх розширено.
    `top` — верх кропу з межі, піднятої `PP_LINE_LIFT` (Регент): без нього розширений кроп
    різав би по сирій рамці й губив запас угору, який дають усім іншим рядкам. Чи рядок
    вузький і яка ширина — рахується за вихідною рамкою, щоб запас не міняв саме рішення.
    `baseline` — базова лінія рядка: вертикальний рядок (примітка на полі) теж «вужчий за
    висоту», але це не цифра — його лишаємо випрямленим кропом полігона (рецензія 09.12).
    """
    k = float(NARROW_WIDEN[0] or 0)
    if k <= 0 or not box:
        return None
    if baseline and len(baseline) >= 2:
        dx = abs(float(baseline[-1][0]) - float(baseline[0][0]))
        dy = abs(float(baseline[-1][1]) - float(baseline[0][1]))
        if dy > dx:
            return None
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    if h <= 0 or w / h >= NARROW_RATIO:
        return None
    W, H = im.size
    nw = max(w, k * h)
    cx = (x0 + x1) / 2
    r = (max(0, round(cx - nw / 2)), max(0, int(min(y0, top) if top is not None else y0)),
         min(W, round(cx + nw / 2)), min(H, int(y1)))
    if r[2] <= r[0] or r[3] <= r[1]:
        return None
    PAGE_LINES["widened"] = PAGE_LINES.get("widened", 0) + 1
    return im.crop(r), r


def _lift_lines(seg, lift: float):
    """Сегментація, у якій межа кожного рядка піднята вгору на `lift` медіанної висоти рядка.

    Шов kraken між сусідніми рядками тулиться до тіла рядка (штраф за віддалення від базової
    лінії) і проходить ПІД виносними літерами скоропису XVI–XVII ст.: у кропі їх немає, хоча
    модель їх знає. Замір на власних назвах із друкованих видань (Регент, 15.11.2026, 10,5 тис.
    назв): запас 10 % під час читання дає +5 пп назв, прочитаних точно, будь-якій версії, без
    трену. Піднімаються лише точки межі над базовою лінією; низ і сама лінія не рухаються, тож
    випрямлення рядка лишається тим самим. Геометрія рядка у виході (рамки, полігони) — вихідна.
    """
    import dataclasses

    hs = []
    for ln in seg.lines:
        pts = list(getattr(ln, "boundary", None) or [])
        if pts:
            ys = [p[1] for p in pts]
            hs.append(max(ys) - min(ys))
    if not hs:
        return seg
    d = round(lift * float(np.median(hs)))
    if d <= 0:
        return seg
    out = []
    for ln in seg.lines:
        pts = list(getattr(ln, "boundary", None) or [])
        base = sorted((float(x), float(y)) for x, y in (getattr(ln, "baseline", None) or []))
        if not pts or len(base) < 2:
            out.append(ln)
            continue
        bx = [x for x, _ in base]
        by = [y for _, y in base]
        new = [(x, max(0, int(y) - d)) if y < float(np.interp(x, bx, by)) else (x, y) for x, y in pts]
        out.append(dataclasses.replace(ln, boundary=new))
    return dataclasses.replace(seg, lines=out)


def _pad_lines(seg, pad: float, size: tuple[int, int]):
    """Сегментація, у якій обидва кінці кожного рядка продовжено вбік на `pad` медіанної висоти.

    Продовжуються і базова лінія (за її ж нахилом), і межа (прямокутником заввишки з край
    полігона), тож випрямлення рядка лишається тим самим. Продовження зупиняється біля
    сусіднього рядка тієї самої висоти: у таблиці сусідня графа не заходить у кроп.
    Вертикальні рядки (примітка на полі) лишаються як були.
    🔴 Той самий алгоритм нарізав трен моделі: будь-яка зміна тут — це інші кропи, ніж ті, на
    яких вона вчилась.
    """
    import dataclasses

    from shapely.geometry import MultiPolygon, Polygon
    from shapely.geometry import box as rect
    from shapely.ops import unary_union

    def bbox(pts):
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return min(xs), min(ys), max(xs), max(ys)

    W, H = size
    bx = [bbox(ln.boundary) if getattr(ln, "boundary", None) else None for ln in seg.lines]
    hs = [b[3] - b[1] for b in bx if b]
    d = round(pad * float(np.median(hs))) if hs else 0
    if d <= 0:
        return seg

    def clip(p):
        return (int(min(max(round(p[0]), 0), W - 1)), int(min(max(round(p[1]), 0), H - 1)))

    out = []
    for i, ln in enumerate(seg.lines):
        b = bx[i]
        base = [(float(x), float(y)) for x, y in (getattr(ln, "baseline", None) or [])]
        if not b or len(base) < 2 or abs(base[-1][0] - base[0][0]) < abs(base[-1][1] - base[0][1]):
            out.append(ln)
            continue
        x0, y0, x1, y1 = b
        left, right = max(0, x0 - d), min(W - 1, x1 + d)
        for j, o in enumerate(bx):
            if j == i or not o:
                continue
            ov = min(y1, o[3]) - max(y0, o[1])
            if ov < 0.5 * min(y1 - y0, o[3] - o[1]):
                continue
            if o[0] >= x1 - 0.3 * (x1 - x0) and o[0] > x0:
                right = min(right, max(x1, o[0]))
            if o[2] <= x0 + 0.3 * (x1 - x0) and o[2] < x1:
                left = max(left, min(x0, o[2]))
        poly = Polygon(ln.boundary)
        if not poly.is_valid:
            poly = poly.buffer(0)
        parts = [poly]
        for a, c, near in ((left, x0, (x0, x0 + 12)), (x1, right, (x1 - 12, x1))):
            if c - a < 1:
                continue
            cut = poly.intersection(rect(near[0], y0 - 1, near[1], y1 + 1))
            if cut.is_empty:
                continue
            _, ya, _, yb = cut.bounds
            parts.append(rect(a - 0.5, ya, c + 0.5, yb))
        u = unary_union(parts)
        if isinstance(u, MultiPolygon):
            u = max(u.geoms, key=lambda g: g.area)
        if base[0][0] > base[-1][0]:
            base = base[::-1]
        (ax, ay), (cx, cy) = base[0], base[-1]
        k = (cy - ay) / (cx - ax) if cx != ax else 0.0
        if left < ax:
            base.insert(0, (left, ay - k * (ax - left)))
        if right > cx:
            base.append((right, cy + k * (right - cx)))
        out.append(dataclasses.replace(ln, boundary=[clip(p) for p in u.exterior.coords[:-1]],
                                       baseline=[clip(p) for p in base]))
    return dataclasses.replace(seg, lines=out)


#: Мітка сегментації «кадр — це рядок» (`WholeLineSegmenter`), за нею `_line_crops`
#: віддає кадр як є.
WHOLE_LINE_TAG = "nysh-whole-line"


class WholeLineSegmenter:
    """`--whole-line`: сегментації немає — кадр і є рядок.

    Навіщо. Кроп номера справи чи короткої клітинки опису (кілька символів, 60–200 px)
    kraken не сегментує: `blla` на ньому рядків не знаходить, і текст порожній
    (опис 558 ф.442, 20.11.2026). Локально такі кропи читає `pysar_lines_infer.py`
    одним рядком; цей режим робить те саме в хмарному конвеєрі, тобто з чергою,
    шардами, чекпоінтами й наглядачем.

    Інтерфейс — той, яким раннер користується в `Segmenter`: без кешу (`dir` —
    None), без моделі, рамка рядка — увесь кадр.
    """

    dir = None
    page_cap = None
    _model = None

    def __init__(self) -> None:
        self.hits = self.misses = self.written = 0
        self.merged_lines = self.merged_pages = 0

    def _file(self, stem: str, orient: int):
        return None

    def segment(self, im: Image.Image, stem: str = "", orient: int = 0, enhanced: str = ""):
        from kraken.containers import BBoxLine, Segmentation

        w, h = im.size
        return Segmentation(type="bbox", imagename=WHOLE_LINE_TAG, text_direction="horizontal-lr",
                            script_detection=False, lines=[BBoxLine(id="l0", bbox=(0, 0, w, h))])


def _line_crops(im: Image.Image, seg, lift: float = 0.0, pad: float = 0.0) -> list:
    """Кропи рядків із сегментації.

    `lift` > 0 — кропи вирізаються з межею, піднятою вгору (`_lift_lines`), `pad` > 0 — з
    кінцями рядка, продовженими вбік (`_pad_lines`); рамки й полігони, що лягають поруч із
    кропом, лишаються вихідними.

    Спершу одним проходом по всій сегментації, і лише при збої — порядково.
    Чому саме так (заміряно на ф.196 спр.14536 кадр 0002, 72-74 рядки, кадр
    5811×4777): порядковий виклик `extract_polygons` коштує `dataclasses.replace`
    + новий генератор на кожен рядок, і сторінка виходила 141 с проти 43.5 с у
    kraken на тій самій сторінці. Пакетний прохід знімає цю різницю, а фолбек
    зберігає стійкість: `extract_polygons` валиться цілим генератором, якщо хоч
    один полігон вироджений, і тоді порядковий шлях дає решту рядків (та сама
    тактика, що в `kraken_lines_cut.py`).

    ⚠ При фолбеку кропи збираються З нуля, а не доливаються до частково зібраних:
    інакше рядки, зібрані до винятку, продублювались би.
    """
    if getattr(seg, "imagename", "") == WHOLE_LINE_TAG:
        # 🧩 кадр — рядок: у модель іде сам кадр, без `extract_polygons` (той
        # вирізає за рамкою й пересемплює — на кропі в кілька символів це зайвий шум)
        w, h = im.size
        _line_crops.boxes = [[0, 0, int(w), int(h)]]
        _line_crops.polys = [[[0, 0], [int(w), 0], [int(w), int(h)], [0, int(h)]]]
        if w < PARSEQ_MIN_CROP_W:
            _line_crops.boxes, _line_crops.polys = [], []
            return []
        return [im]

    import dataclasses

    from kraken.lib.segmentation import extract_polygons

    # 🔴 Рамки збираються тут, а не окремим проходом по `seg.lines`: список
    # кропів фільтруєтся за `PARSEQ_MIN_CROP_W`, тож `seg.lines[i]` і `lines[i]`
    # це різні рядки. Окремий прохід дав би зсув індексів, і він був би тихим —
    # рамка малювалась би не там, де текст. Тому рамка кладеться поруч зі своїм
    # кропом, у тому самому фільтрі. Забирає `ocr_page_parseq` (та сама ідіома,
    # що `ocr_page_parseq.side`).
    # 🖼 Разом із рамкою береться і сам полігон рядка: рядок скоропису йде
    # похило й вигинається, тож його bbox накриває шматки сусідніх рядків —
    # для підсвітки в UI прямокутник показує «десь тут», а полігон показує
    # рівно той рядок. Bbox лишається окремо, бо його читають вирізальники
    # черги на звірку, яким потрібна саме прямокутна вирізка.
    def _geom(ln):
        pts = list(getattr(ln, "boundary", None) or getattr(ln, "baseline", None) or [])
        if not pts:
            return None, None
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return ([int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))],
                [[int(x), int(y)] for x, y in pts])

    def _top(cln):
        # верх піднятої межі; без запасу `cut` — це сам `seg`, і верх той самий
        b = _geom(cln)[0] if lift > 0 else None
        return b[1] if b else None

    def _side(w, cln):
        # вузька рамка — це й цифра, і коротке ім'я: запас додається до розширеного прямокутника
        b = _geom(cln)[0]
        x0, y0, x1, y1 = w[1]
        return im.crop((min(x0, b[0]), y0, max(x1, b[2] + 1), y1)) if b else w[0]

    def _reset():
        _line_crops.boxes = []
        _line_crops.polys = []

    def _add(ln, rect=None):
        b, p = _geom(ln)
        if rect is not None and b:
            # 🔢 Розширений рядок: рамка й полігон у виході — той прямокутник, який бачила
            # модель (ширина з кропу, висота вихідна, як у всіх рядків). Інакше кроп для ока й
            # нарізка трену різали б рамку, а маска вузького полігона чорнила б усе довкола.
            b = [int(rect[0]), b[1], int(rect[2]), b[3]]
            p = [[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]]
        _line_crops.boxes.append(b)
        _line_crops.polys.append(p)

    _reset()
    cut = _lift_lines(seg, lift) if lift > 0 else seg     # ріжемо з `cut`, геометрію беремо з `seg`
    if pad > 0:
        cut = _pad_lines(cut, pad, im.size)
    # лічильник розширених — на цю нарізку (пробні повороти сторінки не накопичуються)
    PAGE_LINES["widened"] = 0
    try:
        crops = []
        # 🔴 `strict=False` тут свідомий, а не забутий. `extract_polygons` —
        # чужа функція kraken, і чи може вона віддати менше вирізок, ніж рядків
        # (вироджений полігон), ми не міряли. Впасти означало б утратити
        # сторінку через припущення; мовчки обрізати — прив'язати кроп до чужої
        # геометрії рядка, а це вже спотворення тексту, якого не видно.
        # Тому: не падаємо, але розбіжність називаємо вголос.
        _polys = list(extract_polygons(im, cut))
        if len(_polys) != len(seg.lines):
            print(f"[htr-run] ⚠ сегментація віддала {len(_polys)} вирізок на "
                  f"{len(seg.lines)} рядків — прив'язка геометрії на цій "
                  f"сторінці ненадійна", flush=True)
        for (c, _), ln, cln in zip(_polys, seg.lines, cut.lines, strict=False):
            w = _widen_narrow(im, _geom(ln)[0], _top(cln), getattr(ln, "baseline", None))
            c = w[0] if w else c
            if c.width >= PARSEQ_MIN_CROP_W:
                crops.append(_side(w, cln) if w and pad > 0 else c)
                _add(ln, w[1] if w else None)
        return crops
    except Exception:
        # лічильник розширених — лише зі шляху, що дав кропи
        PAGE_LINES["widened"] = 0
    crops = []
    _reset()
    for ln, cln in zip(seg.lines, cut.lines, strict=True):
        try:
            one = dataclasses.replace(seg, lines=[cln])
            crop, _ = next(extract_polygons(im, one))
        except Exception:
            continue
        w = _widen_narrow(im, _geom(ln)[0], _top(cln), getattr(ln, "baseline", None))
        crop = w[0] if w else crop
        if crop.width >= PARSEQ_MIN_CROP_W:
            crops.append(_side(w, cln) if w and pad > 0 else crop)
            _add(ln, w[1] if w else None)
    return crops


#: 🔴 Поріг якоря 82, а не 85: на сповідці 1846 рядок «Антонъ Якимовъ Поліщукъ»
#: не відбирався, бо «Антонъ» проти «Антоній» дає 83. Кожен такий недобір — це
#: рядок, який ніхто вже не перечитає.
RESCUE_ANCHOR_MIN = 82.0
#: Скільки сусідніх рядків брати навколо відібраного (див. `rescue_pick`).
RESCUE_NEIGHBOURS = 1
_RESCUE_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)

#: Шлях до файлу-специфікації рятунку; ставить викликач через `--rescue-spec`.
_RESCUE_SPEC_PATH: Path | None = None
_RESCUE_SPEC: dict | None = None


def best_ratio(norm: str, targets: list[str],
               partial: bool = True) -> tuple[float, str]:
    """Найкращий бал токена серед цілей. Generic, тому живе тут.

    `partial` дозволяє відмінкові хвости, але лише коли токен не коротший за
    ціль: інакше уламок на дві літери давав би сто балів будь-чому.
    """
    from rapidfuzz import fuzz

    best, bt = 0.0, ""
    for t in targets:
        sc = float(fuzz.ratio(norm, t))
        if partial and len(norm) >= len(t):
            sc = max(sc, float(fuzz.partial_ratio(norm, t)))
        if sc > best:
            best, bt = sc, t
    return best, bt


def _load_normalizer():
    """Архівна нормалізація — одна реалізація, завантажена за шляхом.

    🔴 Не `from nyshporka.utils…`: раннер їде під інтерпретатором середовища
    рушіїв, де пакета немає. Але й копіювати сюди нормалізатор не можна — це
    єдине місце, де визначено, що дореформене, сучасне й латинізоване написання
    одного прізвища вважаються тим самим словом. Дві копії розійдуться, і
    пошук почне бачити не те, що бачив декод.

    Тому модуль вантажиться за файлом, як і патчі kraken: одна реалізація, без
    вимоги мати встановлений пакет.
    """
    import importlib.util

    path = Path(__file__).resolve().parent.parent / "utils" / "translit.py"
    spec = importlib.util.spec_from_file_location("_nysh_translit", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"не знайдено нормалізатор: {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod.normalize_archival


def rescue_spec() -> dict:
    """Цілі рятувального відбору — дані від викликача, а не константи тут.

    🔴 Раніше цей блок містив імена й по батькові конкретного роду, а цілі
    підтягувались імпортом сусіднього скрипта пошуку. Для будь-якого іншого
    дослідника це означало б рятунок рядків, схожих на чуже прізвище — тобто
    гірше, ніж відсутність рятунку: витрачений час і хибна впевненість.

    Файл (`--rescue-spec`) містить уже нормалізовані цілі й конфузери плюс
    якорі у вигляді, як у джерелі:

        {"full": ["kovalsk"], "confusers": ["kovalcuk"], "anchors": ["Petrov"]}

    Якорі беруться з канону під роки справи (ім'я корисне, поки людина жива;
    по батькові — поки живі її діти), і збирає їх викликач, у якого канон є.
    """
    global _RESCUE_SPEC
    if _RESCUE_SPEC is not None:
        return _RESCUE_SPEC
    if _RESCUE_SPEC_PATH is None:
        raise RuntimeError(
            "рятувальний прохід потребує --rescue-spec: перелік цілей і якорів. "
            "Без нього довелось би рятувати рядки за чужим прізвищем.")
    data = json.loads(Path(_RESCUE_SPEC_PATH).read_text(encoding="utf-8"))
    norm = _load_normalizer()
    _RESCUE_SPEC = {
        "full": [str(x) for x in (data.get("full") or [])],
        "confusers": [str(x) for x in (data.get("confusers") or [])],
        "anchors": [str(x) for x in (data.get("anchors") or [])],
        "norm": norm,
    }
    if not _RESCUE_SPEC["full"]:
        raise RuntimeError(f"{_RESCUE_SPEC_PATH}: порожній перелік `full` — "
                           f"рятувати нема за чим")
    return _RESCUE_SPEC


def rescue_anchors(years: str = "") -> list[str]:
    """Якорі відбору. Роки лишились у сигнатурі для сумісності виклику.

    Збирає їх викликач і кладе у специфікацію: канон живе в пакеті, а раннер —
    в іншому середовищі.
    """
    return list(rescue_spec()["anchors"])


def rescue_pick(lines: list[str], eye: float, grey: float,
                anchor_keys: list[str] | None = None) -> list[int]:
    """Індекси рядків, які варто перечитати другим рушієм.

    ## Яку діру це закриває

    Писар проходить справу на 500 сторінок за 1-1.5 год, далі фаззі-пошук, далі
    **оком дивляться лише хіти вище ≈78**. Нижче 60 — шум. Між ними на велику
    справу набирається понад тисяча рядків, і **їх не подивиться ніхто**.
    Справжня згадка роду сидить саме там, бо PARSeq має внутрішню мовну модель і
    **підставляє правдоподібне слово** замість написаного.

    CTC (Дяк) судить кадри умовно незалежно — здогадуватись йому нічим, тому він
    калічить локально, зберігаючи корінь. Саме та властивість, щоб витягти хіт
    із смітника. Заміряно 2026-08-08 на метричних книгах, два рятунки З нуля,
    обидва підтверджені записом у родоводі:

        Писар підставив правдоподібне чуже слово   бал 0.0 → Дяк 90.0
        Писар підставив правдоподібне чуже слово   бал 0.0 → Дяк 87.0

    Хибних спрацювань на сусідньому прізвищі зі спільним коренем — нуль; саме
    воно тут головна загроза, бо різниця буває в одну літеру.

    ## Чому фільтр саме об'єднання, а не «сіра смуга»

    🔴 Обидва золоті рятунки мали в Писаря бал **нуль**, тобто лежали в шумі, а
    не в сірій смузі — мовна модель підставила зовсім інше слово. Фільтр «60-78»
    їх би пропустив. Але в обох рядках Писар **дослівно** прочитав по батькові:
    формулярні слова PARSeq бере точно, прізвища — ні. Тому:

        1. сіра смуга `grey`..`eye` за балом роду;
        2. або якір: ім'я чи по батькові роду (fuzzy ≥85).

    ⚠ Саме або, не І: пара «ім'я + по батькові» виглядає точнішою, а ловить
    один рятунок із трьох — бо HTR калічить то одне, то інше («Григорій» →
    «благочектаріи», «Іосифовъ» → «Осафовъ»).

    ## Ціна (заміряно на справжніх справах)

        метрика ф.904-24      9.2% рядків
        суд ф.474-174         2.9%   (395 рядків на 364 стор.)
        суд ф.474-176         2.2%   (700 на 407)
        суд ф.794-9           2.1%   (228 на 259)

    Тобто сотні рядків, не десятки тисяч: декод Дяком — менше хвилини на справу
    проти 1-1.5 год самого прогону. 🔴 Для порівняння, `--beam` лікує ту саму
    хворобу, але платить за кожен рядок і коштує ×5-6 часу.
    """
    from rapidfuzz import fuzz

    spec = rescue_spec()
    FULL_N, CONF_N = spec["full"], spec["confusers"]
    _norm = spec["norm"]

    keys = [_norm(x) for x in (anchor_keys if anchor_keys is not None
                                else spec["anchors"])]
    seed: set[int] = set()
    for i, ln in enumerate(lines):
        if not ln.strip():
            continue
        toks = [_norm(t) for t in _RESCUE_TOKEN.findall(ln)]
        # якір: формулярне ім'я або по батькові
        # ⚠ len ≥ 5, а не 6: «Антонъ» це рівно п'ять нормалізованих літер
        # (`anton`), і на сповідці 1846 рядок «Антонъ Якимовъ Поліщукъ»
        # відпадав саме на довжині, а не на схожості.
        # 🔴 `keys` бувають порожні — і це законно: якорі збираються з родоводу
        # під роки справи, а на початку дослідження родоводу ще немає. Доти
        # канал якорів просто мовчить, і працює сам прізвищний. Перевірка тут,
        # бо без неї `max()` по порожньому падає ValueError на першому Ж рядку —
        # тобто справа гине посеред прогону через відсутні дані, а не через
        # помилку. Раніше цього не траплялось лише тому, що запасний список імен
        # був зашитий у код.
        if keys and any(len(t) >= 5
                        and max(fuzz.ratio(t, k) for k in keys) >= RESCUE_ANCHOR_MIN
                        for t in toks):
            seed.add(i)
            continue
        # сіра смуга за балом самого прізвища
        for t in toks:
            if len(t) < 7:
                continue
            f, _ = best_ratio(t, FULL_N)
            c, _ = best_ratio(t, CONF_N, partial=False)
            if c >= f:                      # конфузер пояснює токен краще
                continue
            if grey <= f < eye:
                seed.add(i)
                break

    # 🔴🔴 сусіди обов'язкові, і це не «про запас». Фільтр судить рядок, а в
    # щільній графі прізвище переноситься, тож доказ живе на двох рядках — і
    # хвіст переносу не має чим себе видати: у ньому нема ні імені, ні по
    # батькові, ні достатнього балу.
    # Виміряно на сповідці 1846 (ДАХмО 315-1-7864, парафія №56): «Ѳеодоръ
    # Антоніевъ Доли|щинскій» — рядок 38 відібрався за іменем, а рядок 39
    # («щинскій») НІ, тож другий рушій перечитував лише голову й склеїти пару
    # не міг у принципі. У цій справі 5% рядків обриваються посеред прізвища,
    # тобто це норма жанру, а не виняток.
    out = set()
    for i in seed:
        for j in range(i - RESCUE_NEIGHBOURS, i + RESCUE_NEIGHBOURS + 1):
            if 0 <= j < len(lines) and lines[j].strip():
                out.add(j)
    return sorted(out)


def _beam_hypotheses(model, tensors, device: str, beam: int,
                     batch: int, max_steps: int = 100) -> list[list[str]]:
    """n-best кожного кропа: beam search над AR-декодером PARSeq.

    Навіщо. Правильне прочитання буває в моделі, але не першим: на ДАВО
    904-24-24 скан 0106 прізвище роду не взяла жодна з чотирьох моделей
    (шукане прізвище підмінялось іншим, теж правдоподібним), а в решітці гіпотез воно є —
    з beam-3 береться. Тобто це інший механізм, ніж ансамбль: ансамбль ловить
    там, де моделі розходяться між собою, beam — де одна модель вагається
    всередині себе. Виміряно, що вони складаються (канон 88.1% → 91.5%).

    У strhub beam search немає — декодер віддає greedy + refine_iters, тому
    цикл нижче свій. `refine_iters` тут не застосовується: він переписує весь
    рядок під готову гіпотезу, а нам потрібні саме різні шляхи.

    🔴 чому це не ввімкнено В жодному З 102 прогонів на диску: **beam коштує
    ×5-6 до часу прогону** (заміряно дослідником). Для справи на 500 сторінок це
    7-9 годин замість 1-1.5, тобто механізм правильний, але неоплатний на потік.
    Він платить за кожен рядок справи, хоч рятує одиниці.

    ⚖ Дешевша альтернатива на ТУ саму хворобу («правильне прочитання не є
    топ-1») — другий рушій на відібраних рядках: Дяк (CTC) по 2-3% рядків, що
    впали у сіру смугу або мають якір по імені/по батькові, це <1 хв на справу
    проти годин. Заміряно 2026-08-08: два рятунки З нуля там, де Писар підставив
    правдоподібне чуже слово (бал 0.0 → 90.0 у Дяка), нуль хибних на сусідньому
    прізвищі зі спільним коренем.
    🔴 Beam і Дяк не взаємозамінні: beam ловить,
    де модель вагалась усередині себе, Дяк — де вона була впевнено неправа.
    """
    import torch

    core, tok = model.model, model.tokenizer
    eos, bos, pad = tok.eos_id, tok.bos_id, tok.pad_id
    out: list[list[str]] = []
    for j in range(0, len(tensors), batch):
      with torch.no_grad():
        x = torch.stack(tensors[j:j + batch]).to(device, dtype=_weights_dtype(model))
        n = x.shape[0]
        mem0 = core.encode(x)
        dim = mem0.shape[-1]
        mem = mem0.unsqueeze(1).expand(n, beam, *mem0.shape[1:]).reshape(n * beam, -1, dim)
        ns = max_steps + 1
        pq = core.pos_queries[:, :ns].expand(n * beam, -1, -1)
        msk = torch.triu(torch.ones((ns, ns), dtype=torch.bool, device=device), 1)
        tgt = torch.full((n * beam, ns), pad, dtype=torch.long, device=device)
        tgt[:, 0] = bos
        sc = torch.full((n, beam), -1e9, device=device)
        sc[:, 0] = 0
        done = torch.zeros(n * beam, dtype=torch.bool, device=device)
        for i in range(max_steps):
            k = i + 1
            dec = core.decode(tgt[:, :k], mem, msk[:k, :k],
                              tgt_query=pq[:, i:k], tgt_query_mask=msk[i:k, :k])
            # `.float()`: у fp16 `-1e9` нижче переповнюється в -inf
            lp = core.head(dec).squeeze(1).float().log_softmax(-1)
            # завершена гіпотеза далі тягне лише EOS із нульовою ціною — інакше
            # короткі рядки штрафувались би за кожен зайвий крок і витіснялись
            frozen = torch.full_like(lp, -1e9)
            frozen[:, eos] = 0.0
            lp = torch.where(done.unsqueeze(1), frozen, lp)
            cand = (sc.reshape(-1, 1) + lp).reshape(n, beam * lp.shape[-1])
            sc, idx = cand.topk(beam, dim=-1)
            src = (idx // lp.shape[-1]) + torch.arange(n, device=device).unsqueeze(1) * beam
            chosen = (idx % lp.shape[-1]).reshape(-1)
            tgt = tgt[src.reshape(-1)]
            done = done[src.reshape(-1)]
            tgt[:, k] = chosen
            done = done | (chosen == eos)
            if bool(done.all()):
                break
        ids = tgt[:, 1:].reshape(n, beam, -1)
        for a in range(n):
            hyps = []
            for b in range(beam):
                row = ids[a, b].tolist()
                if eos in row:
                    row = row[:row.index(eos)]
                hyps.append("".join(tok._itos[t] for t in row))
            out.append(hyps)
    return out


# ── 💾 кеш сегментації ───────────────────────────────────────────────────────
# Сегментація — 60% вартості сторінки (заміряно: 7.3 с із 12.3 на кадрі з 78
# рядками) і при цьому вона не залежить від моделі розпізнавання: `blla` ріже
# аркуш на рядки, а хто їх потім читає — Писар, Дяк чи модель, якої ще немає, —
# сегментеру байдуже. Доти кожен новий прогін платив за неї заново, тобто вихід
# нової версії моделі коштував повного переганяння всіх справ.
#
# Круговий тест (ДАВО 904-24-24, кадр 0012, 78 рядків): `Segmentation` лягає в
# 53.5 КБ JSON, відновлюється за 0.23 с, і кропи з відновленої сегментації
# побітово ті самі, рамки теж. Тобто повторний прогін іншою моделлю коштує
# рівно декод.
#
# 🔴 Кеш валідний лише за тих самих параметрів нарізки, і мовчазний промах тут
# був би найгіршого сорту — інші рядки, тобто інший текст, без сліду в лозі.
# Тому ключ несе все, що змінює полігони: підняття контрасту (воно йде ДО
# сегментації), висота сегментера, стеля endpoint'ів, сигми sato і версія
# kraken. Кут повороту І стеля — ще й в імені файлу: одна сторінка законно має
# по сегментації на кожен випробуваний поворот, а `--ceiling-retry` законно
# рахує ту саму сторінку двічі з різними стелями. Спільне ім'я на два законні
# результати = вічний промах для обох (див. `Segmenter._file`).
SEG_CACHE_VERSION = 1

#: Висота входу бойової моделі сегментації kraken (`blla.mlmodel`).
SEG_NET_HEIGHT = 1800
#: Нижче цієї висоти стеля входу не стискає: далі рядки зливаються.
SEG_MIN_HEIGHT = 900

#: Встановлена версія kraken.
try:
    from importlib.metadata import version as _pkg_version

    KRAKEN_PIN_VERSION = _pkg_version("kraken")
except Exception:
    KRAKEN_PIN_VERSION = "?"

#: Версії kraken, на яких раннер працює взагалі. Патчі підмінюють приватні
#: функції бібліотеки, і на неперевіреній версії розбіжність була б тихою —
#: інші полігони рядків, тобто інший текст. Оновлення на місці: `nysh htr install`.
SUPPORTED_KRAKEN = ("7.1.1",)

#: Родовід сегментації: версія kraken → найстаріша версія з ПОБАЙТОВО тією самою
#: сегментацією. У поле `kraken` ключа кешу йде родовід, а не сира версія:
#: інакше кожне оновлення kraken знецінювало б увесь кеш (понад сто тисяч
#: кадрів), навіть коли сегментація не змінилась. І навпаки — запис нової
#: версії влучає в раннер старої (бокс зі старим наглядачем, друга машина).
#:
#: 🔴 Пара потрапляє сюди ЛИШЕ після `patches/kraken_lineage_verify`: той
#: самий раннер у двох середовищах, побайтово полігони, рамки й тексти.
#: 7.0.2 ↔ 7.1.1 (torch 2.13 ↔ 2.14, 04.10.2026): 28 кеш-блобів із 28 і 5719
#: рядків трьох моделей (Писар v18 і Дяк v4 по 2811, Скриба v6 — 97) тотожні:
#: таблиці зі стелею й перепуском, розвороти 30 Мпікс, CLAHE, `--no-gpu-sato`, CPU.
#: Невідома версія — сама собою: промах кешу безпечний, хибне влучання — ні.
SEG_LINEAGE = {"7.0.2": "7.0.2", "7.1.1": "7.0.2"}
SEG_KRAKEN = SEG_LINEAGE.get(KRAKEN_PIN_VERSION, KRAKEN_PIN_VERSION)


def _made_by(device: str = "") -> dict:
    """Чим справді порахована сегментація — поза ключем, для слідства.

    Пристрій — теж сюди: коли MPS доведений, його сегментація ділить ключ із
    процесорною, і без цього поля вже не сказати, де її порахували."""
    t = sys.modules.get("torch")
    out = {"kraken": KRAKEN_PIN_VERSION, "torch": str(getattr(t, "__version__", ""))}
    if device:
        out["device"] = device_backend(device)
    return out


def _seg_to_blob(seg) -> dict:
    """Segmentation → JSON-придатний dict (те, з чого відновлюються кропи)."""
    def _pts(v):
        return [[int(x), int(y)] for x, y in (v or [])]

    return {
        "type": seg.type, "imagename": str(seg.imagename or ""),
        "text_direction": seg.text_direction,
        "script_detection": bool(seg.script_detection),
        "language": seg.language, "line_orders": seg.line_orders,
        "lines": [{"id": ln.id, "baseline": _pts(ln.baseline),
                   "boundary": _pts(ln.boundary), "tags": ln.tags,
                   "type": ln.type, "base_dir": ln.base_dir,
                   "regions": list(ln.regions or []), "split": ln.split,
                   "language": ln.language} for ln in seg.lines],
        "regions": {k: [{"id": r.id, "boundary": _pts(r.boundary),
                         "tags": r.tags, "language": r.language}
                        for r in v] for k, v in (seg.regions or {}).items()},
    }


def _seg_from_blob(b: dict):
    from kraken.containers import BaselineLine, Region, Segmentation

    return Segmentation(
        type=b["type"], imagename=b["imagename"],
        text_direction=b["text_direction"],
        script_detection=b["script_detection"],
        language=b.get("language"), line_orders=b.get("line_orders"),
        lines=[BaselineLine(
            id=l["id"], baseline=[tuple(p) for p in l["baseline"]],
            boundary=[tuple(p) for p in l["boundary"]], tags=l.get("tags"),
            type=l.get("type") or "baselines", base_dir=l.get("base_dir"),
            regions=l.get("regions") or [], split=l.get("split"),
            language=l.get("language")) for l in b["lines"]],
        regions={k: [Region(id=r["id"],
                            boundary=[tuple(p) for p in r["boundary"]],
                            tags=r.get("tags"), language=r.get("language"))
                     for r in v] for k, v in (b.get("regions") or {}).items()})


#: Дефолти злиття розсічених baseline (частки медіанної висоти рядка). Підібрані
#: на ЦДІАК ф.224 спр.864/865 і перевірені на регресії XIX ст. — див.
#: `merge_split_lines`.
MERGE_GAP = 1.2
MERGE_VTOL = 0.35
#: Скільки дозволено роздутись площі полігона проти суми площ учасників. Це і є
#: захисник від злиття різних рядків: два сегменти одного рядка стоять майже на
#: одній прямій, і їхня опукла оболонка майже дорівнює сумі; два рядки під кутом
#: (сусідні стовпці, крива нижня строчка) дають оболонку вдвічі більшу.
MERGE_HULL_SLACK = 1.6
#: Стеля видовженості злитого рядка (ширина / висота). НЕ естетика, а межа
#: рушія: Писар має жорсткий вхід 48×512, тобто все, що довше за 10.7 висоти,
#: він стискає по горизонталі — і на скорописі це коштує деталі, якої потім не
#: повернути. Виміряно на ЦДІАК 224 (медіанний рядок 814×80 = 10.2:1, уже на
#: межі): без стелі злиття роздувало рядки до ~14:1, і виграш контексту
#: з'їдався стисненням — формульних влучань стало на 4 менше, не більше.
#: Тому зшиваємо уламки, але не робимо з двох повних рядків один довгий.
MERGE_MAX_ASPECT = 12.0


def merge_split_lines(seg, gap: float = MERGE_GAP, vtol: float = MERGE_VTOL,
                      hull_slack: float = MERGE_HULL_SLACK,
                      aspect: float = MERGE_MAX_ASPECT):
    """Зшити baseline, які `blla` розсік посеред рядка, у цілий рядок.

    Навіщо. Сегментер веде baseline по чорнилу, і там, де воно вицвіло або де
    рядок розриває виносна літера, він просто обриває лінію й починає нову.
    Виміряно на ЦДІАК 224-1-864 кадр 0005 (скоропис 1752): **79 боксів на ~57
    рядків, 22 уламки**, і `Азъ і[ерей] Іліа Скварчушъ мясковски церкве`
    приїжджає трьома окремими «рядками» — `Азъ 9.` / `нію въ` / `Марѣдовъ темъ`.
    Рушій при цьому не винен: він чесно читає те, що йому нарізали.

    🔴 Ціна помилки не симетрична, і саме тому пороги тісні. Не злити розсічене —
    втратити контекст мовної моделі на трьох коротких уламках (погано, але текст
    лишається). Злити два різні рядки — отримати рядок, якого в книзі немає, і
    він виглядатиме як звичайний текст. Тому кожна пара має пройти три
    незалежні перевірки (зазор, вертикаль з урахуванням нахилу, роздування
    полігона), і будь-яка з них накладає вето.

    Чому пороги в частках висоти рядка, а не в пікселях: та сама книга
    приїжджає то прев'ю 1500×2400, то плівкою 5900×4700, і піксельний поріг
    означав би різну поведінку на тому самому матеріалі.

    Що не робиться: розворот на дві сторінки не ділиться, порядок читання не
    чіпається (злитий рядок стає на місце свого лівого учасника), рядки без
    baseline не торкаються взагалі.

    Повертає `(seg, скільки_рядків_зникло)`; при `0` віддає той самий об'єкт.
    """
    import dataclasses

    lines = list(getattr(seg, "lines", None) or [])
    if len(lines) < 2:
        return seg, 0

    def _bl(ln):
        return [(float(x), float(y)) for x, y in (getattr(ln, "baseline", None) or [])]

    def _h_of(ln):
        pts = getattr(ln, "boundary", None) or getattr(ln, "baseline", None) or []
        ys = [p[1] for p in pts]
        return (max(ys) - min(ys)) if len(ys) > 1 else 0.0

    bl = [_bl(ln) for ln in lines]
    hs = [h for h in (_h_of(ln) for ln in lines) if h > 0]
    if not hs:
        return seg, 0
    hs.sort()
    h_med = hs[len(hs) // 2]
    if h_med <= 0:
        return seg, 0

    max_gap = gap * h_med
    max_overlap = 0.3 * h_med          # трохи налазити один на одного — нормально
    max_dy = vtol * h_med

    # кандидати: індекси з непорожньою baseline, зліва направо
    idx = [i for i, b in enumerate(bl) if len(b) >= 2]
    idx.sort(key=lambda i: bl[i][0][0])

    def _slope(b):
        dx = b[-1][0] - b[0][0]
        if abs(dx) < 1e-6:
            return 0.0
        return max(-0.5, min(0.5, (b[-1][1] - b[0][1]) / dx))

    # для кожного правого сегмента — найкращий лівий сусід (найменший зазор).
    # Парування 1-до-1: один хвіст не може дістатись двом головам.
    #
    # 🔴 Перебір повний, без вікна «N найближчих за x», і це не марнотратство, а
    # виправлення вади. Сортування за x перемішує аркуш: рядки з різних місць
    # сторінки починаються з тієї самої абсциси, тож продовження рядка стоїть у
    # цьому порядку не поруч, а через десятки позицій. З вікном 12 злиття
    # спрацьовувало на 5 парах із 22 очевидних уламків — і виглядало це як
    # «пороги тісні», хоча пороги проходили із запасом (dy 0.00-0.13 при 0.35).
    # Ціна повного перебору мізерна: сторінка на 200 рядків це 40 тис. дешевих
    # перевірок проти секунд декоду.
    best: dict[int, tuple[float, int]] = {}
    for pos, j in enumerate(idx):
        bj = bl[j]
        for i in idx[:pos]:
            bi = bl[i]
            g = bj[0][0] - bi[-1][0]
            if g < -max_overlap or g > max_gap:
                continue
            want_y = bi[-1][1] + _slope(bi) * max(g, 0.0)
            if abs(bj[0][1] - want_y) > max_dy:
                continue
            cur = best.get(j)
            if cur is None or g < cur[0]:
                best[j] = (g, i)

    taken: set[int] = set()                     # лівий уже віддав свій хвіст
    parent = list(range(len(lines)))

    def _find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for j in sorted(best, key=lambda j: best[j][0]):
        _, i = best[j]
        if i in taken or _find(i) == _find(j):
            continue
        taken.add(i)
        parent[_find(j)] = _find(i)

    groups: dict[int, list[int]] = {}
    for i in range(len(lines)):
        groups.setdefault(_find(i), []).append(i)
    if all(len(v) == 1 for v in groups.values()):
        return seg, 0

    def _hull(members):
        """Полігон злитого рядка + вето, якщо він роздувся."""
        try:
            from shapely.geometry import Polygon
            from shapely.ops import unary_union
            polys, area = [], 0.0
            for m in members:
                pts = getattr(lines[m], "boundary", None) or bl[m]
                if len(pts) < 3:
                    return None
                p = Polygon([(float(x), float(y)) for x, y in pts])
                if not p.is_valid:
                    p = p.buffer(0)
                if p.is_empty:
                    return None
                polys.append(p)
                area += p.area
            hull = unary_union(polys).convex_hull
            if area <= 0 or hull.area > hull_slack * area:
                return None
            return [(int(x), int(y)) for x, y in hull.exterior.coords]
        except Exception:
            return None

    out, merged = [], 0
    for i in range(len(lines)):
        if _find(i) != i:
            continue                            # не голова групи — вже влитий
        members = sorted(groups[i], key=lambda m: bl[m][0][0] if bl[m] else 0.0)
        if len(members) == 1:
            out.append((i, lines[i]))
            continue
        # стеля видовженості — перед дорогим полігоном
        span = max(bl[m][-1][0] for m in members) - min(bl[m][0][0] for m in members)
        if aspect > 0 and span > aspect * h_med:
            for m in members:
                out.append((m, lines[m]))
            continue
        poly = _hull(members)
        if poly is None:                        # вето роздування — лишаємо як було
            for m in members:
                out.append((m, lines[m]))
            continue
        base: list[tuple[int, int]] = []
        for m in members:
            base += [(int(x), int(y)) for x, y in bl[m]]
        out.append((i, dataclasses.replace(lines[i], baseline=base, boundary=poly)))
        merged += len(members) - 1

    if not merged:
        return seg, 0
    out.sort(key=lambda t: t[0])                # порядок читання — за лівим учасником
    return dataclasses.replace(seg, lines=[ln for _, ln in out]), merged


def _read_seg_blob(path: Path) -> dict | None:
    """Запис кешу сегментації; None — битий чи нечитабельний (кеш — прискорювач)."""
    try:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            blob = json.load(fh)
    except Exception:
        return None
    return blob if isinstance(blob, dict) else None


def _ceiling_watch():
    """Модуль `seg_ceiling`, якщо його детектор фільтра стоїть; інакше None."""
    try:
        import seg_ceiling
    except Exception:
        return None
    watching = getattr(seg_ceiling, "watching", None)
    return seg_ceiling if callable(watching) and watching() else None


class Segmenter:
    """Сегментація сторінки з кешем на диску і ледачою моделлю.

    Ледача модель — не мікрооптимізація: коли справа вже сегментована, `blla`
    не вантажиться взагалі, а це і пікова VRAM сторінки, і плюс воркер на
    4-гігабайтній карті. Прогін «ще одним голосом по вже пройденій справі» стає
    декодом у чистому вигляді.
    """

    def __init__(self, model_path: str, device: str, seg_height: int = 0,
                 cache_dir: Path | None = None, key: dict | None = None,
                 write: bool = True, merge: dict | None = None,
                 autocast: bool = False, max_mpx: float = 0.0):
        self._path, self._device, self._h = model_path, device, seg_height
        #: Стеля входу мережі, Мп (0 — без стелі); див. `_page_height`.
        self._max_mpx = float(max_mpx or 0)
        #: Висота входу саме цієї сторінки, коли її зменшила стеля (0 — ні).
        self._page_h = 0
        #: Що зробила стеля з останньою сторінкою — для мети (None — нічого).
        self.page_cap: dict | None = None
        self.dir, self._key, self._write = cache_dir, key or {}, write
        # Половинна точність на форварді сегментера (`torch.autocast`). Kraken
        # приймає її параметром `blla.segment(autocast=…)`, а ми досі передавали
        # лише модель і пристрій, тобто рахували все у 32 бітах.
        self._autocast = autocast
        self._model = None
        self.hits = self.misses = self.written = 0
        #: Скільки сторінок узято з нарізки під нижчою стелею (`_lower`).
        self.lower_hits = 0
        #: Чи заходив фільтр kraken у ОСТАННІЙ сегментації (None — детектора немає).
        self._filtered: bool | None = None
        # 🔴 Злиття розсічених baseline йде після кешу, а не до нього, і в ключ
        # кешу не входить. Так і задумано: кеш зберігає сиру нарізку `blla`, а
        # злиття — постпроцес поверх неї. Наслідок практичний: одну й ту саму
        # сегментацію можна перечитати і з `--merge-split-lines`, і без, не
        # платячи вдруге за 60% вартості сторінки. Клади злиття В кеш — і
        # порівняти два режими можна було б тільки повним переганянням справи.
        self._merge = merge or {}
        self.merged_lines = 0
        self.merged_pages = 0

    def _page_height(self, im: Image.Image) -> int:
        """Висота входу мережі для цієї сторінки, коли стеля її зменшує; 0 — ні.

        Kraken зводить кадр до висоти входу моделі (1800), зберігаючи пропорції,
        тож пам'ять сегментатора росте з ШИРИНОЮ кадру, а не з числом рядків:
        ~0.5 ГБ на мегапіксель входу. Кадр-смуга 7461×1802 (корінець, ANRM
        134-249, 01.10.2026) з вісьмома рядками взяв 6.8 ГБ проти 2.2 ГБ
        звичайної сторінки — і регулятор флоту тримав під нього запас увесь
        захід. Понад стелю висота входу зменшується так, щоб площа дорівнювала
        стелі; сторінки під стелею не змінюються ні на біт.
        """
        if not self._max_mpx:
            return 0
        base = self._h or SEG_NET_HEIGHT
        w, h = im.size
        if not h or base * base * w / h <= self._max_mpx * 1e6:
            return 0
        return max(SEG_MIN_HEIGHT, min(base, int((self._max_mpx * 1e6 * h / w) ** 0.5)))

    # модель вантажиться на першому промаху, не на старті
    def _net(self):
        if self._model is None:
            from kraken.lib import vgsl
            self._model = vgsl.TorchVGSLModel.load_model(self._path)
            if self._h:
                b, c, h0, w = self._model.input
                self._model.input = (b, c, self._h, w)
                print(f"[htr-run] висота сегментації {h0} → {self._h}", flush=True)
        return self._model

    def _file(self, stem: str, orient: int) -> Path | None:
        # 🔴 Стеля — В імені, а не лише в ключі. Доти сторінка, що спрацювала на
        # `--ceiling-retry`, писалась двічі під одним іменем (стеля 400, потім
        # 1600) з різними ключами: у файлі лишався останній, і на наступному
        # прогоні обидва проходи давали промах ключа. Тобто саме на щільних
        # формулярах, де перепуск і потрібен (ДАЖО 178-51-418: 141 з 244
        # сторінок у стелі), кеш не працював узагалі — мовчки, бо промах ключа
        # виглядає як «сторінки ще не було».
        if not self.dir:
            return None
        c = self._full_key().get("ceiling")
        suf = f".c{c}" if c is not None else ""
        return self.dir / f"{stem}.o{orient}{suf}.seg.json.gz"

    def _full_key(self) -> dict:
        # стеля читається на кожному виклику: `--ceiling-retry` піднімає її на
        # час перепуску сторінки, і сегментація з піднятою стелею — інший
        # результат, який не має права лягти під тим самим ключем
        k = dict(self._key)
        try:
            import seg_ceiling
            k["ceiling"] = seg_ceiling.ceiling()
        except Exception:
            pass
        # стеля входу — інша нарізка, тож і ключ інший; сторінки під стелею
        # лишаються під старим ключем, і наявний кеш не знецінюється
        k["seg_height"] = self._page_h or self._h
        # 🔴 Ключ дописується ЛИШЕ коли autocast увімкнено. Безумовний рядок
        # змінив би ключ усім наявним записам — а їх понад сто тисяч, і жоден
        # більше не влучив би. Половинна точність дає інший форвард, тож свій
        # ключ їй потрібен; але платити за це знеціненням усього кешу не можна.
        if self._autocast:
            k["autocast"] = True
        # 🔴 Той самий принцип для пристрою: поле з'являється ЛИШЕ на пристрої,
        # тотожність якого ще не доведено (`SEG_DEVICE_PROVEN`). Ключі CUDA й
        # процесора лишаються байт у байт тими самими.
        backend = device_backend(self._device)
        if backend in SEG_DEVICE_PROVEN_ON and backend not in SEG_DEVICE_PROVEN:
            k["device"] = backend
        k["v"] = SEG_CACHE_VERSION
        return k

    def load(self, stem: str, orient: int, enhanced: str):
        f = self._file(stem, orient)
        if not f:
            return None
        blob = None
        if not f.is_file():
            # кеш до 2026-08-09 писався без стелі в імені — читаємо, але не
            # пишемо: ключ однаково звіряється нижче, тож помилитись нічим, а
            # інакше фікс імені викинув би вже пораховані справи
            legacy = f.parent / f"{stem}.o{orient}.seg.json.gz"
            if legacy.is_file():
                blob = _read_seg_blob(legacy)
        else:
            blob = _read_seg_blob(f)
        if blob is not None and blob.get("key") != {**self._full_key(), "enhanced": enhanced}:
            blob = None            # інші параметри нарізки — не наш кеш
        if blob is not None:
            # своя нарізка з входом у фільтр: перепуск за точним слідом
            # (`--ceiling-retry-precise`) має бачити його так само, як на свіжій
            if blob.get("ceiling_hit") is True:
                sc = _ceiling_watch()
                if sc is not None and hasattr(sc, "mark_page_entered"):
                    sc.mark_page_entered()
        else:
            got = self._lower(stem, orient, enhanced)
            if got is None:
                return None
            blob = got
            self.lower_hits += 1
        try:
            return _seg_from_blob(blob["seg"])
        except Exception:
            return None

    def _lower(self, stem: str, orient: int, enhanced: str | None) -> dict | None:
        """Нарізка цієї сторінки під НИЖЧОЮ стелею, якщо фільтр kraken там не різав.

        🔴 Навіщо (19.12.2026, сповідка ЦДІАК 127-1017-3): читач після 20 сторінок
        піднімає стелю 200 → 275 рядків (`adapt_ceiling`), а сегментатори на той
        час уже нарізали наперед усю справу під 200. Стеля стоїть в імені й ключі
        файла, тож уся заготовка ставала чужою, і читач різав с. 23–48 сам.

        Чому це законно: `max_endpoints` у `vectorize_lines` kraken 7.1.1 стоїть
        в одній умові входу у фільтр (`seg_ceiling.take_filtered`). Не зайшла
        сторінка в блок під нижчою стелею — не зайде й під вищою, а решта коду
        від стелі не залежить: нарізка побітово та сама. Береться лише запис із
        явним `ceiling_hit: false`; запис без прапорця (кеш до цього фіксу, або
        прогін без детектора) — чужий. З вищої стелі на нижчу не беремо: там
        фільтр міг би спрацювати.

        `enhanced=None` — без звірки контрасту й висоти входу (лише «чи є
        заготовка», як `ready`); для читання нарізки ключ звіряється повністю.
        """
        f = self._file(stem, orient)
        cur = self._full_key().get("ceiling")
        if f is None or not isinstance(cur, int):
            return None
        want = dict(self._full_key())
        loose = enhanced is None
        if not loose:
            want["enhanced"] = enhanced
        # стеля в ключі двічі: базова (`max_endpoints`) і та, з якою різали (`ceiling`)
        drop = (("ceiling", "max_endpoints", "enhanced", "seg_height") if loose
                else ("ceiling", "max_endpoints"))
        want = {k: v for k, v in want.items() if k not in drop}
        found: list[tuple[int, Path]] = []
        pat = re.compile(rf"{re.escape(stem)}\.o{orient}\.c(\d+)\.seg\.json\.gz")
        for p in f.parent.glob(f"{glob_escape(stem)}.o{orient}.c*.seg.json.gz"):
            m = pat.fullmatch(p.name)
            if m and int(m.group(1)) < cur:
                found.append((int(m.group(1)), p))
        for _c, p in sorted(found, reverse=True):
            blob = _read_seg_blob(p)
            if blob is None or blob.get("ceiling_hit") is not False:
                continue
            key = {k: v for k, v in (blob.get("key") or {}).items() if k not in drop}
            if key == want:
                return blob
        return None

    def ready(self, stem: str, orient: int) -> bool:
        """Чи лежить готова нарізка сторінки: під цією стелею або придатна з нижчої.

        Для черги сегментаторів і читача (`seg_in_progress`): ключ під поточною
        стелею не звіряється, як і досі, — промах ключа читач однаково виявить
        у `load` і поріже сам.
        """
        f = self._file(stem, orient)
        if f is None:
            return False
        return f.is_file() or self._lower(stem, orient, None) is not None

    def save(self, stem: str, orient: int, enhanced: str, seg) -> None:
        f = self._file(stem, orient)
        if not f or not self._write:
            return
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(f".{os.getpid()}.tmp")
            with gzip.open(tmp, "wt", encoding="utf-8") as fh:
                blob = {"key": {**self._full_key(), "enhanced": enhanced},
                        "seg": _seg_to_blob(seg), "made_by": _made_by(self._device)}
                # чи заходив фільтр стелі саме в ЦІЙ сегментації — без цього
                # прапорця запис не годиться під вищу стелю (`_lower`)
                if self._filtered is not None:
                    blob["ceiling_hit"] = self._filtered
                json.dump(blob, fh, ensure_ascii=False)
            os.replace(tmp, f)
            self.written += 1
        except Exception:
            pass                   # кеш — прискорювач, а не умова роботи

    def _post(self, seg):
        """Постпроцес нарізки. Спільний для гілки кешу і гілки рахунку — інакше
        режим залежав би від того, чи сторінка вже лежала в кеші."""
        if not self._merge:
            return seg
        seg, n = merge_split_lines(seg, **self._merge)
        if n:
            self.merged_lines += n
            self.merged_pages += 1
        return seg

    def segment(self, im: Image.Image, stem: str = "", orient: int = 0,
                enhanced: str = ""):
        self._page_h = self._page_height(im)
        self.page_cap = ({"from": [int(im.size[0]), int(im.size[1])],
                          "height": self._page_h, "max_mpx": self._max_mpx}
                         if self._page_h else None)
        try:
            if stem:
                got = self.load(stem, orient, enhanced)
                if got is not None:
                    self.hits += 1
                    return self._post(got)
            from kraken import blla
            net = self._net()
            spec = net.input
            if self._page_h:
                net.input = (spec[0], spec[1], self._page_h, spec[3])
            # слід фільтра — окремо для ЦІЄЇ сегментації: на сторінці їх буває
            # кілька (перевірка орієнтації, перепуск стелі), а в кеш має лягти
            # правда саме про цю нарізку
            sc = _ceiling_watch()
            if sc is not None:
                sc.take_filtered()
            self._filtered = None
            try:
                seg = blla.segment(im, model=net, device=self._device,
                                   autocast=self._autocast)
            finally:
                net.input = spec
                if sc is not None:
                    self._filtered = sc.take_filtered()
            self.misses += 1
            if stem:
                self.save(stem, orient, enhanced, seg)
            return self._post(seg)
        finally:
            self._page_h = 0
            # буфери нарізки звільняються лише тут, після геометрії — без цього
            # вони висіли б у кеші процесу всю фазу розпізнавання
            if _VRAM_DEVICE[0] and _EMPTY_AFTER_STAGE[0]:
                import torch
                torch.cuda.empty_cache()


def resolve_case_key(case_dir: Path, run_name: str = "",
                     given: str = "") -> str:
    """Ключ справи (`архів/фонд/справа`) для мети прогону.

    🔴 Ключ передає викликач (`--case-key`), а не рахує раннер. Раннер їде під
    інтерпретатором середовища рушіїв, де пакета з резолвером немає, і спроба
    імпортувати його звідси провалювалась мовчки — `except Exception: return ""`.

    Ціна виміряна прямо на диску: **0 із 412** мет мали `case_key`, при тому що
    він числився робочим і на нього спирався реєстр справ. Провал був невидимий
    рівно тому, що виглядав як «ключ не вдалось визначити», а не як «код не
    виконався».

    Рахувати ключ мусить той, у кого є каталог і тека справи під рукою — у
    хмарі мета отримує шлях орендованого боксу, з якого справу вже не відновити.
    """
    if given:
        return given
    # Фолбек без каталогу: шифра просто з імені теки. Реєстр звіряє такий ключ
    # зі своїм списком і мовчки ігнорує неспівпадіння, тож помилитись безпечно.
    m = re.match(r"^0?(\d{3,6})[-_](\d{1,3})[-_]0*(\d{1,6})",
                 (run_name or Path(case_dir).name).strip())
    return f"?/{m.group(1)}/{m.group(3)}" if m else ""


#: Маркер робочого простору. Дублюється тут літерально — як і префікс
#: прогрес-каналу: прочитати його з пакета звідси нічим.
WORKSPACE_MARKER = "nyshporka.toml"


def workspace_root(*hints: Path) -> Path:
    """Корінь робочого простору — підйомом угору від того, що дали, до маркера.

    🔴 Не від `__file__`. Доки раннер лежав у `scripts/` дослідницького репо,
    «два рівні вгору від себе» випадково збігалося з коренем даних — і саме тому
    формула прожила стільки років. Після переїзду в пакет вона мовчки поклала б
    кеш сегментації в дерево коду: помилки немає, прогін іде, просто влучань у
    кеш завжди 0%. Дізнатись про це можна лише за рахунком за нічний прогін.

    Фолбек — батько виходу; він гірший, але явний і надрукований.

    Маркер проєкту (`[project]`) пропускається: кеш сегментації — Майстерні,
    один на справу, хоч би з якого проєкту її читали.
    """
    for hint in hints:
        cur = Path(hint).resolve()
        for cand in (cur, *cur.parents):
            marker = cand / WORKSPACE_MARKER
            if marker.is_file() and not _is_project_marker(marker):
                return cand
    return Path(hints[0]).resolve().parent


def _is_project_marker(marker: Path) -> bool:
    """Чи це маркер проєкту в Майстерні (таблиця `[project]`), а не самого хаба."""
    try:
        text = marker.read_text(encoding="utf-8")
    except OSError:
        return False
    return re.search(r"(?m)^\s*\[project\]\s*$", text) is not None


def seg_cache_dir_for(case_dir: Path, root: Path) -> Path:
    """Тека кешу справи. Кеш спільний для всіх прогонів цієї справи — інакше
    він не мав би сенсу: економія з'являється саме тоді, коли справу читає
    друга модель, тобто інший прогін в іншій теці."""
    h = hashlib.blake2b(str(case_dir.resolve()).lower().encode("utf-8"),
                        digest_size=4).hexdigest()
    return root / "data" / "derived" / "htr_seg" / f"{_SAFE_SLUG.sub('_', case_dir.name)}__{h}"


_SAFE_SLUG = __import__("re").compile(r"[^\w.\-]+", __import__("re").UNICODE)


#: Пачки PARSeq — з рядків близької ширини (`--no-width-sort` вимикає). AR-цикл
#: декодера чекає, доки EOS дадуть УСІ рядки пачки, тож пачка в порядку читання
#: (довгий рядок поруч із цифрою графи) платить за найдовший. Вхід PARSeq одного
#: розміру, ширина кропа — лише ключ сортування; результат повертається в порядку
#: рядків сторінки.
WIDTH_SORT = [True]


def _parseq_decode(model, tensors: list, device: str, batch: int,
                   widths: list[int] | None = None) -> list[tuple]:
    """PARSeq пачками → `[(текст, ймовірності токенів)]` у порядку `tensors`.

    `widths` — ширини кропів у порядку `tensors`: пачки складаються з рядків
    близької ширини (`WIDTH_SORT`), відповідь — у вихідному порядку.

    OOM пачки — пачка навпіл, аж до одного рядка; лише OOM на одному рядку
    летить далі (до повтору сторінки). Вхід PARSeq фіксованого розміру, тож пам'ять
    пачки від ширини рядка не залежить — OOM тут дає лише чужий пік на карті,
    і половина пачки його переживає.
    """
    import torch

    def run(chunk: list) -> list[tuple]:
        x = torch.stack(chunk).to(device, dtype=_weights_dtype(model))
        with torch.no_grad():
            probs = model(x).float().softmax(-1)
        preds, per_tok = model.tokenizer.decode(probs)
        # Обидва з одного `decode` — різна довжина означала б ваду рушія, і
        # тихо обрізати її не можна: сторінка мовчки лишилась би без хвоста.
        return list(zip(preds, per_tok, strict=True))

    def run_split(chunk: list) -> list[tuple]:
        try:
            return run(chunk)
        except Exception as exc:
            if not is_cuda_oom(exc) or len(chunk) <= 1:
                raise
            print(oom_line("recog_pysar", "split"), flush=True)
            torch.cuda.empty_cache()
            half = len(chunk) // 2
            return run_split(chunk[:half]) + run_split(chunk[half:])

    order = list(range(len(tensors)))
    if WIDTH_SORT[0] and widths is not None and len(widths) == len(tensors):
        order.sort(key=lambda i: widths[i])          # стабільне: рівні — у порядку читання
    seq = [tensors[i] for i in order]
    got: list[tuple] = []
    for j in range(0, len(seq), batch):
        got += run_split(seq[j:j + batch])
    out: list[tuple] = [()] * len(tensors)
    for k, i in enumerate(order):
        out[i] = got[k]
    return out


def _note_line_extent(crops: list) -> None:
    """Найширший і найвищий кроп сторінки — у `PAGE_LINES` (мета й рядок OOM)."""
    ws = [int(c.width) for c in crops if c is not None]
    hs = [int(c.height) for c in crops if c is not None]
    if ws:
        PAGE_LINES["wmax"] = max(PAGE_LINES.get("wmax", 0), max(ws))
        PAGE_LINES["hmax"] = max(PAGE_LINES.get("hmax", 0), max(hs))


def ocr_page_parseq(im: Image.Image, segmenter, rec, device: str,
                    batch: int = 32, seg_ctx: dict | None = None
                    ) -> tuple[list[str], float]:
    """Сегментація kraken'ом → рядкові кропи → PARSeq батчем.

    ⚠ Повернений `conf` — середня ймовірність токена від автогресивного декодера.
    Вона майже не корелює з правильністю (модель однаково впевнена в марення), тож
    годиться лише як діагностика в UI; порогові рішення на ній не будуються —
    див. `DEF_SURE_CONF_PARSEQ`.
    """
    import torch

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from pysar_lines_infer import clean_pysar_text

    # `rec` — або одна модель, або (основна, [(тег, рушій, модель), …], beam):
    # сегментація коштує 60% сторінки, тож усі додаткові голоси декодуються
    # з одного її проходу. Інакше кожна зайва модель = ще один повний прогін.
    extra_recs: list = []
    beam = 0
    if isinstance(rec, tuple) and len(rec) == 3 and isinstance(rec[1], list):
        rec, extra_recs, beam = rec
    model, (h, w) = rec
    # 🔴 Скидаємо одразу: ранній вихід «кропів немає» інакше лишив би голоси
    # попереднього повороту цієї ж сторінки.
    ocr_page_parseq.side = {}
    ocr_page_parseq.side_lost = {}
    ctx = seg_ctx or {}
    seg = segmenter.segment(im, ctx.get("stem", ""), ctx.get("orient", 0),
                            ctx.get("enhanced", ""))
    crops = _line_crops(im, seg)
    _note_line_extent(crops)
    # рамки — з того самого фільтра, що й кропи (див. `_line_crops`)
    ocr_page_parseq.boxes = list(getattr(_line_crops, "boxes", []) or [])
    ocr_page_parseq.polys = list(getattr(_line_crops, "polys", []) or [])
    # 🖼 Розмір зображення, у координатах якого лежать рамки — тобто вже
    # повернутого (`rotated`) і, можливо, посиленого (`enhance` геометрії не
    # міняє). Без нього рамка — числа без системи відліку: споживач не знає, від
    # чого масштабувати, а мета розміру не зберігає.
    ocr_page_parseq.size = [int(im.width), int(im.height)]
    if not crops:
        return [], 0.0

    tensors = []
    for crop in crops:
        arr = np.asarray(crop.convert("RGB").resize((w, h), Image.LANCZOS),
                         dtype="float32") / 255.0
        tensors.append(torch.from_numpy((arr - 0.5) / 0.5).permute(2, 0, 1))

    lines: list[str] = []
    confs: list[float] = []
    # 🔴 Рамки вирівнюються по фінальному списку рядків, а не по кропах: нижче
    # стоїть `if text:`, тобто порожні прочитання випадають, і `lines[i]` уже не
    # відповідає `crops[i]`. Рамка за індексом кропа показувала б не той рядок —
    # і показувала б мовчки.
    # 🔴🔴 І оголошення, і індекс мусять бути поза батч-циклом: декод іде
    # батчами по `batch` кропів, тож `enumerate` дає індекс У межах батча, а не
    # глобальний. Перша редакція цього коду скидала список на кожному батчі й
    # брала рамку за локальним індексом — вижили б рамки лише останнього батча,
    # ще й не тих рядків. Саме той клас тихого зсуву, від якого застерігає
    # коментар вище; спіймано на пробному прогоні (файл просто не записався,
    # бо довжини не збіглися).
    _all_boxes = list(getattr(_line_crops, "boxes", []) or [])
    _all_polys = list(getattr(_line_crops, "polys", []) or [])
    _kept_boxes: list = []
    _kept_polys: list = []
    # Кропи теж лишаємо вирівняними з рядками — їх забирає рятувальний прохід
    # (`--rescue`), щоб перечитати відібрані рядки другим рушієм без повторної
    # сегментації. Пам'ять не додається: кропи вже живі, тут лише посилання.
    _kept_crops: list = []
    kept: list[int] = []                      # глобальні індекси кропів, що вижили
    widths = [int(c.width) for c in crops]
    for g, (text, p) in enumerate(_parseq_decode(model, tensors, device, batch, widths)):
        # NFC — щоб combining-діакритика не ламала fuzzy-пошук (як у kraken-гілці);
        # clean_pysar_text прибирає маркери конфлікту ‹|›, які модель v5b
        # успадкувала з забрудненого корпусу і вставляє прямо в текст справи
        text = clean_pysar_text(unicodedata.normalize("NFC", str(text or "")))
        if text:
            lines.append(text)
            kept.append(g)
            _kept_boxes.append(_all_boxes[g] if g < len(_all_boxes) else None)
            _kept_polys.append(_all_polys[g] if g < len(_all_polys) else None)
            _kept_crops.append(crops[g] if g < len(crops) else None)
            if p is not None and getattr(p, "numel", lambda: 0)():
                confs.append(float(p.mean()))
    ocr_page_parseq.boxes = _kept_boxes
    ocr_page_parseq.polys = _kept_polys
    ocr_page_parseq.crops = _kept_crops

    # ── голоси: ті самі кропи, жодної повторної сегментації ──────────────────
    # Основний текст лишається greedy однією моделлю: n-best у ньому зробив би
    # сторінку нечитабельною (10 гіпотез на рядок), а він потрібен людині.
    #
    # 🔴 Голос вирівнюється по масці основного тексту (`kept`), а не фільтрує
    # порожні самостійно. Доти кожна тека відкидала свої порожні прочитання
    # незалежно — і щойно голоси розходились хоч на одному рядку, `<out>-v12`
    # з'їжджав відносно `<out>` на решту сторінки. Зсув був тихий: обидві теки
    # виглядають нормальним текстом, а рамка з `.lines.json` показує вже не той
    # рядок. Рядки, які голос прочитав там, ДЕ основна модель замовчала,
    # рахуються і друкуються в підсумку — мовчазна втрата була б гіршою за саму
    # втрату (на пробі Писар давав 0 порожніх на 233 рядки, Дяк 1-3).
    side, lost = _side_voices(extra_recs, crops, kept, device, batch,
                              tensors=tensors, hw=(h, w))
    if beam > 1:
        # ⚠ beam-тека вирівнюванню не піддається за побудовою: гіпотез на рядок
        # кілька, і рядків у ній більше, ніж у справі. Вона для пошуку, не для
        # показу поруч із основним текстом.
        hyps = _beam_hypotheses(model, tensors, device, beam, batch)
        side[f"beam{beam}"] = [clean_pysar_text(unicodedata.normalize("NFC", h_))
                               for hs in hyps for h_ in hs
                               if clean_pysar_text(h_).strip()]
    if side:
        ocr_page_parseq.side = side          # забирає `process_page`
    ocr_page_parseq.side_lost = lost

    avg = float(np.mean(confs)) if confs else 0.0
    return lines, avg


def _side_voices(extra_recs: list, crops: list, kept: list[int], device: str,
                 batch: int, *, tensors: list | None = None,
                 hw: tuple[int, int] | None = None
                 ) -> tuple[dict[str, list[str]], dict[str, int]]:
    """Голоси ансамблю на ТИХ САМИХ кропах → (тег → рядки, тег → загублено).

    Спільне для PARSeq- і PP-основи: обидві ріжуть рядки `_line_crops`, тож
    голос читає рівно ті пікселі, що й основна модель, без другої сегментації.

    🔴 Голос вирівнюється по масці основного тексту (`kept`), а не фільтрує
    порожні самостійно. Доти кожна тека відкидала свої порожні прочитання
    незалежно — і щойно голоси розходились хоч на одному рядку, `<out>-v12`
    з'їжджав відносно `<out>` на решту сторінки. Зсув був тихий: обидві теки
    виглядають нормальним текстом, а рамка з `.lines.json` показує вже не той
    рядок. Рядки, які голос прочитав там, ДЕ основна модель замовчала,
    рахуються і друкуються в підсумку — мовчазна втрата була б гіршою за саму
    втрату (на пробі Писар давав 0 порожніх на 233 рядки, Дяк 1-3).

    `tensors`/`hw` — уже готові входи PARSeq-основи: PARSeq-голос того самого
    розміру бере їх без повторного масштабування.
    """
    side: dict[str, list[str]] = {}
    lost: dict[str, int] = {}
    if not extra_recs:
        return side, lost
    kept_set = set(kept)
    for tag, eengine, erec in extra_recs:
        t_v = time.perf_counter()
        _voice_read(side, lost, tag, eengine, erec, crops, kept, kept_set, device, batch,
                    tensors, hw)
        STAGES[f"voice:{tag}"] = STAGES.get(f"voice:{tag}", 0.0) + time.perf_counter() - t_v
    return side, lost


def _voice_read(side: dict, lost: dict, tag: str, eengine: str, erec: Any, crops: list,
                kept: list[int], kept_set: set, device: str, batch: int,
                tensors: list | None, hw: tuple[int, int] | None) -> None:
    """Один голос ансамблю на готових кропах (тіло `_side_voices`, винесене під таймер)."""
    if eengine == "kraken":
        full = kraken_decode_crops(erec, crops, VOICE_BATCH)
    elif eengine == "ppocr":
        full = pp_decode_crops(erec, crops)
    else:
        import torch
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from pysar_lines_infer import clean_pysar_text

        emodel, (eh, ew) = erec
        etens = tensors if (tensors is not None and hw == (eh, ew)) else [
            torch.from_numpy(
                (np.asarray(c.convert("RGB").resize((ew, eh), Image.LANCZOS),
                            dtype="float32") / 255.0 - 0.5) / 0.5).permute(2, 0, 1)
            for c in crops]
        full = [clean_pysar_text(unicodedata.normalize("NFC", str(t or "")))
                for t, _ in _parseq_decode(emodel, etens, device, batch,
                                           [int(c.width) for c in crops])]
    side[tag] = [full[g] if g < len(full) else "" for g in kept]
    n_lost = sum(1 for i, t in enumerate(full)
                 if t.strip() and i not in kept_set)
    if n_lost:
        lost[tag] = n_lost


def ocr_page_pp(im: Image.Image, segmenter, rec, seg_ctx: dict | None = None
                ) -> tuple[list[str], float]:
    """Сегментація kraken'ом → кропи Писаря → PP-OCRv6 пачками.

    🔴 Не `rpred`: PP-модель училась на кропах `extract_polygons` — тих самих,
    що бере Писар, — і саме на них заміряна (holdout ф.792: CER 13.6% через цю
    функцію при 13.5% на машині трену). Швидкості це не купує: модель більша
    за Скрибу v6, і на 792-1-43 (51 рядок/стор, GTX 1650, кеш сегментації)
    розпізнавання 3.7 с/стор проти 2.0 у Скриби v6 через `rpred`.
    Рамки, полігони й кропи вирівняні з рядками так само, як у PARSeq-гілці:
    порожні прочитання випадають, і рамка йде разом зі своїм рядком.
    """
    # `rec` — або PP-модель `(net, cfg, budget)`, або ансамбль
    # `(основна, [(тег, рушій, модель), …], beam)`, як у PARSeq-гілці: Регент і
    # Скриба PPv4 — одна база PP-OCRv6, тож другий читає ті самі кропи.
    extra_recs: list = []
    if isinstance(rec, tuple) and len(rec) == 3 and isinstance(rec[1], list):
        rec, extra_recs, _beam = rec
    # 🔴 Скидаємо одразу: сторінка без кропів (ранній вихід нижче) інакше
    # віддала б голоси попереднього повороту чи сторінки.
    ocr_page_parseq.side = {}
    ocr_page_parseq.side_lost = {}
    ctx = seg_ctx or {}
    seg = segmenter.segment(im, ctx.get("stem", ""), ctx.get("orient", 0),
                            ctx.get("enhanced", ""))
    # посилення міняє пікселі, а не геометрію, тож та сама сегментація лягає на сирий кадр
    raw = ctx.get("raw")
    src = rotated(raw, ctx.get("orient", 0)) if raw is not None else im
    crops = _line_crops(src, seg, PP_LINE_LIFT[0], PP_SIDE_PAD[0])
    _note_line_extent(crops)
    boxes = list(getattr(_line_crops, "boxes", []) or [])
    polys = list(getattr(_line_crops, "polys", []) or [])
    ocr_page_pp.size = [int(im.width), int(im.height)]
    lines: list[str] = []
    confs: list[float] = []
    kb: list = []
    kp: list = []
    kc: list = []
    kept: list[int] = []
    for g, (text, conf) in enumerate(pp_read_crops(rec, crops)):
        if text:
            lines.append(text)
            confs.append(conf)
            kept.append(g)
            kb.append(boxes[g] if g < len(boxes) else None)
            kp.append(polys[g] if g < len(polys) else None)
            kc.append(crops[g])
    ocr_page_pp.boxes = kb
    ocr_page_pp.polys = kp
    ocr_page_pp.crops = kc
    if extra_recs and crops:
        side, lost = _side_voices(extra_recs, crops, kept, "", 0)
        # ту саму ідіому атрибута читає `process_page`, хоч би яка основа
        ocr_page_parseq.side = side
        ocr_page_parseq.side_lost = lost
    return lines, (float(np.mean(confs)) if confs else 0.0)


def ocr_page(im: Image.Image, segmenter, rec_model, device: str,
             engine: str = "kraken", batch: int = 32,
             seg_ctx: dict | None = None) -> tuple[list[str], float]:
    """Розпізнати сторінку → (рядки NFC, середній посимвольний conf)."""
    if SEGMENT_ONLY[0]:
        # сегментатор: нарізка лягає в кеш (`Segmenter.save`), розпізнавання
        # робить читач. Шлях до нарізки — той самий, що в читача (`process_page`:
        # контраст, поворот), інакше ключ кешу розійшовся б і читач різав би сам
        ctx = seg_ctx or {}
        segmenter.segment(im, ctx.get("stem", ""), ctx.get("orient", 0),
                          ctx.get("enhanced", ""))
        return [], 0.0
    if engine == "parseq":
        return ocr_page_parseq(im, segmenter, rec_model, device, batch, seg_ctx)
    if engine == "ppocr":
        return ocr_page_pp(im, segmenter, rec_model, seg_ctx)
    from kraken import rpred

    ctx = seg_ctx or {}
    seg = segmenter.segment(im, ctx.get("stem", ""), ctx.get("orient", 0),
                            ctx.get("enhanced", ""))
    lines: list[str] = []
    confs: list[float] = []
    # 🖼 Рамки kraken-гілки. Раніше їх тут не збирали свідомо: «краще без рамок,
    # ніж із рамками не тих рядків» — бо `lines` фільтрується (`if text`), і
    # зіставлення з `seg.lines` за індексом дало б тихий зсув. Тепер причини
    # немає: `BaselineOCRRecord` успадковує `BaselineLine`, тобто сам несе свою
    # геометрію, і рамка береться з того ж об'єкта, що й текст.
    # 🔴 Все або нічого: якщо хоч на одному записі геометрії немає — рамок за
    # сторінку немає взагалі. Частковий список мовчки з'їхав би на решту.
    boxes: list | None = []
    polys: list | None = []
    for rec in rpred.rpred(rec_model, im, seg):
        text = unicodedata.normalize("NFC", str(rec.prediction or "")).strip()
        if text:
            lines.append(text)
            confs.extend(float(c) for c in (rec.confidences or []))
            pts = list(getattr(rec, "boundary", None)
                       or getattr(rec, "baseline", None) or [])
            if not pts or boxes is None:
                boxes = polys = None
                continue
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            boxes.append([int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))])
            polys.append([[int(x), int(y)] for x, y in pts])
    ocr_page.boxes = boxes
    ocr_page.polys = polys
    ocr_page.size = [int(im.width), int(im.height)]
    avg = float(np.mean(confs)) if confs else 0.0
    return lines, avg


def _geom_of(engine: str) -> dict:
    """Геометрія рядків щойно прочитаної сторінки → у результат цього прочитання.

    🔴 Знімається одразу після `ocr_page`, а не в кінці: рамки лежать атрибутом
    функції, а `process_page` пробує кілька поворотів і бере не обов'язково
    останній (`run()` кешує кандидатів, гард може повернутись до `run(0)`).
    Прочитавши атрибут у кінці, можна взяти рамки іншого повороту — з тією ж
    кількістю рядків, тобто повз гард довжин, і мовчки.
    """
    src_fn = {"parseq": ocr_page_parseq, "ppocr": ocr_page_pp}.get(engine, ocr_page)
    # Голоси ансамблю — так само: вони вирівняні з рядками саме ЦЬОГО повороту.
    voiced = engine in ("parseq", "ppocr")
    return {"boxes": getattr(src_fn, "boxes", None),
            "polys": getattr(src_fn, "polys", None),
            "size": getattr(src_fn, "size", None),
            "side": dict(getattr(ocr_page_parseq, "side", {}) or {}) if voiced else {},
            "side_lost": (dict(getattr(ocr_page_parseq, "side_lost", {}) or {})
                          if voiced else {})}


def process_page(src: Path, segmenter, rec_model, device: str,
                 min_conf: float, min_chars: float,
                 sure_conf: float = DEF_SURE_CONF, orient_net=None,
                 guard_state: dict | None = None,
                 guard_warmup: int = DEF_GUARD_WARMUP,
                 engine: str = "kraken", batch: int = 32,
                 force_orient: int = -1, enhance: str = "none") -> dict:
    """Сторінка з retry по кандидатах повороту + адаптивний 180°-гард.

    Порядок кандидатів: CNN-фікс (якщо модель є) → профіль-детектор. Обидва лише
    пропонують порядок — фінальне слово завжди за conf-гейтом і 180°-гардом.
    `guard_state` = {"checks","flips","conf_sum","conf_n"} — накопичується по
    справі в межах процесу (після resume розвідка почнеться заново — це ок).

    Кожен кандидат повороту сегментується окремо і кешується окремо (кут — у
    імені файла кешу): при повторному прогоні справи іншою моделлю безкоштовними
    стають не лише прийняті сторінки, а й очні ставки гарда.
    """
    with Image.open(src) as raw:
        im0 = raw.convert("RGB")
    # контраст піднімається до детекторів орієнтації: і профіль-детектор, і CNN
    # дивляться на ink-профіль, а на вицвілому аркуші його майже немає
    applied, contrast = enhance, None
    if enhance == "auto":
        # посторінково, а не на справу: у ф.792-1-43 вицвів блок (скани
        # 1290-1550), а решта 1290 аркушів здорові — вмикати CLAHE на всю справу
        # означало б зіпсувати 5/6 її обсягу
        contrast = page_contrast(im0)
        applied = AUTO_ENHANCE_MODE if contrast < AUTO_CONTRAST_THRESHOLD else "none"
    raw0 = im0
    im0 = enhance_image(im0, applied)
    # що саме застосовано до цієї сторінки — у кожен вихід: інакше в справі з
    # `auto` неможливо сказати, чи бліду сторінку підняли, чи вона просто така
    enh = {"enhanced": applied if applied != "none" else "",
           "contrast": round(contrast, 1) if contrast is not None else None}
    # контекст кешу сегментації: кадр + що з ним зробили до нарізки
    sctx = {"stem": src.stem, "enhanced": enh["enhanced"]}
    if PP_RAW_CROPS[0] and enh["enhanced"]:
        sctx["raw"] = raw0
    if force_orient >= 0:
        # Око дослідника > будь-який детектор. Ні профіль, ні CNN, ні 180°-гард не
        # запускаються: одна дорога сегментація на сторінку, нуль шансів на фліп.
        lines, conf = ocr_page(rotated(im0, force_orient), segmenter, rec_model,
                               device, engine, batch,
                               {**sctx, "orient": force_orient})
        return {"orient": force_orient, "lines": lines, "conf": round(conf, 4),
                "chars": sum(len(ln) for ln in lines),
                "detector": f"forced{force_orient}", "retried": False,
                "guarded": False, **_geom_of(engine), **enh}
    verdict = detect_orientation(im0)
    cands = orient_candidates(verdict)
    if orient_net is not None:
        try:
            fix = cnn_fix(orient_net, im0, device)
            verdict = f"cnn{fix}|{verdict}"
            cands = [fix] + [o for o in (0, 90, 180, 270) if o != fix]
        except Exception:
            pass  # CNN упав на цій сторінці → лишаємось на профілі
    tried: dict[int, dict] = {}   # orient → результат (кожен поворот OCR-иться раз)

    def run(orient: int) -> dict:
        if orient not in tried:
            lines, conf = ocr_page(rotated(im0, orient), segmenter, rec_model,
                                   device, engine, batch, {**sctx, "orient": orient})
            tried[orient] = {"orient": orient, "lines": lines,
                             "conf": round(conf, 4),
                             "chars": sum(len(ln) for ln in lines),
                             **_geom_of(engine)}
        return tried[orient]

    pick: dict | None = None
    for idx, orient in enumerate(cands):
        cand = run(orient)
        if cand["conf"] >= min_conf and cand["chars"] >= min_chars:
            pick = cand
            break
        # Перший кандидат від CNN/UPRIGHT-вердикту з хоч якимось текстом не
        # ганяємо по всіх поворотах: це майже завжди бліда сторінка, а не
        # лежача — а 180°-гард нижче все одно зробить очну ставку
        if idx == 0 and cand["chars"] >= min_chars and \
                (verdict.startswith("cnn") or verdict == "UPRIGHT"):
            break
    if pick is None:
        # 🐞 фікс 2026-08-07: для PARSeq переможець — за символами, не за conf.
        # Тут була пряма суперечність із власним правилом проєкту («conf PARSeq
        # сигналом якості не є», §2.5): гейт вище й гард нижче спираються на
        # chars, а цей fallback — на conf. Спрацьовує він саме на сторінках, які
        # не пройшли жодного порога, тобто на найненадійніших, і там conf —
        # чистий шум. На ДАВО 904-24-24 саме він перевернув 0123 і 0239.
        key = (lambda c: c["chars"]) if engine == "parseq" else (lambda c: c["conf"])
        pick = max(tried.values(), key=key) if tried else \
            {"orient": 0, "lines": [], "conf": 0.0, "chars": 0}
    # Мізерний текст = немає підстав узагалі щось вирішувати про орієнтацію.
    # Повертаємось до 0° (типова орієнтація сканування), не витрачаючи ще один
    # прохід на очну ставку: різниця в кілька десятків символів на порожньому
    # аркуші не відрізняє правильну сторінку від перевернутої.
    if pick["orient"] != 0 and pick["chars"] < ORIENT_MIN_EVIDENCE:
        pick = run(0)
        return {**pick, "detector": verdict + "|low-evidence",
                "retried": len(tried) > 1, "guarded": False, **enh}
    # ── гард орієнтації для parseq: критерій — CHARS, не conf ────────────────
    # 🐞 Інцидент ф.196-1-5953 (2026-07-30): CNN-детектор дав `cnn180` на 8
    # нормально орієнтованих сторінках із 46, прогін їх перевернув, і декод став
    # суцільним сміттям («мастутник / раслена праналъ вип стапу») — а conf при
    # цьому 0.8511, вище середнього по справі. Тобто conf для parseq не рятує
    # (тому conf-гард нижче для нього й вимкнений), і хибний вердикт CNN не
    # ловився нічим. Причина хибності CNN: кадри — розвороти з порожньою
    # половиною, а він тренований на одиночних сторінках.
    #
    # Робочий сигнал знайдено виміром: при правильній орієнтації PARSeq видає
    # значно більше символів при тій самій кількості рядків (0003: 886→1218,
    # 0004: 700→964, 0025: 463→869, тобто +37…88%). На перевернутому тексті
    # модель «здається» рано, не бачачи знайомих форм літер. Критерій працює в
    # обидва боки: якщо сторінка справді перевернута, більше символів дасть
    # поворот, і гард візьме його.
    if engine == "parseq" and pick["orient"] != 0 and pick["chars"] > 0:
        alt = run(0)
        if alt["chars"] > pick["chars"] * (1 + ORIENT_CHARS_MARGIN):
            pick = alt
        elif pick["chars"] > alt["chars"] * (1 + ORIENT_CHARS_MARGIN):
            pass                      # поворот справді кращий — лишаємо
        else:
            pick = alt                # різниці немає → 0 як типова орієнтація
        return {**pick, "detector": verdict + "|chars",
                "retried": len(tried) > 1, "guarded": True, **enh}

    # 180°-гард: непевний результат звіряємо з протилежним поворотом (адаптивно)
    gs = guard_state if guard_state is not None else \
        {"checks": 0, "flips": 0, "conf_sum": 0.0, "conf_n": 0}
    avg = gs["conf_sum"] / gs["conf_n"] if gs["conf_n"] else None
    flip_rate = gs["flips"] / gs["checks"] if gs["checks"] else 0.0
    systematic = gs["flips"] >= GUARD_MIN_FLIPS and flip_rate >= GUARD_FLIP_RATE
    routine = systematic or gs["checks"] < guard_warmup
    anomaly = avg is not None and pick["conf"] < avg - GUARD_MARGIN
    guarded = False
    if pick["conf"] < sure_conf and pick["chars"] > 0 and (routine or anomaly):
        guarded = True
        alt = run((pick["orient"] + 180) % 360)
        gs["checks"] += 1
        if alt["conf"] > pick["conf"]:
            gs["flips"] += 1
            pick = alt
    if pick["chars"] > 0:
        gs["conf_sum"] += pick["conf"]
        gs["conf_n"] += 1
    return {**pick, "detector": verdict, "retried": len(tried) > 1,
            "guarded": guarded, **enh}


# ── meta / io ────────────────────────────────────────────────────────────────
def atomic_write(path: Path, text: str) -> None:
    # tmp з pid — інакше паралельні шарди перетирають tmp один одному
    tmp = path.with_suffix(f"{path.suffix}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    # на Windows os.replace падає з PermissionError, якщо ціль саме читає
    # в'ювер консолі — мета велика (тисячі сторінок), тож це реально буває.
    # 🔴 Паузи наростають до ~10 с разом: антивірус, що сканує щойно записаний
    # tmp, тримає його довше за секунду, і чотири спроби по 0.2 с здавались
    # раніше, ніж він відпускав (відгук №4 з порталу, 27.10.2026: tmp лишався
    # поруч із txt, а шард падав посеред справи)
    for pause in _REPLACE_PAUSES:
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if pause is None:
                raise
            time.sleep(pause)


#: Паузи між спробами `os.replace` в `atomic_write`; `None` — здатись.
_REPLACE_PAUSES = (0.2, 0.3, 0.5, 1.0, 2.0, 3.0, 3.0, None)

#: 🗜 Геометрія сторінки пишеться стиснутою — дзеркало `nyshporka.htr.layout`
#: (`GZ_SUFFIX`, `GZ_LEVEL`): раннер їде без пакета, тож імпортувати не може.
#: Збіг сторожить `tests/test_geometry_one_door.py`.
GEOMETRY_GZ_SUFFIX = ".lines.json.gz"
GEOMETRY_PLAIN_SUFFIX = ".lines.json"
GEOMETRY_GZ_LEVEL = 6


def _geom_redundant(a, b, c) -> bool:
    """Дзеркало `geom_simplify._redundant`: b строго між a і c на осьовому чи 45°
    відрізку (лише там растр маски той самий за побудовою)."""
    dx, dy = c[0] - a[0], c[1] - a[1]
    if not (dx == 0 or dy == 0 or abs(dx) == abs(dy)):
        return False
    if (b[0] - a[0]) * dy - (b[1] - a[1]) * dx != 0:
        return False
    return ((b[0] - a[0]) * (c[0] - b[0]) + (b[1] - a[1]) * (c[1] - b[1]) > 0
            and (b[0], b[1]) != (a[0], a[1]) and (b[0], b[1]) != (c[0], c[1]))


def drop_collinear(poly):
    """Дзеркало `nyshporka.htr.geom_simplify.drop_collinear` (раннер їде без пакета):
    геть точки полігона, що лежать на прямій між сусідами, — контур і маска ті самі.
    Збіг сторожить `tests/test_geometry_gz.py`."""
    if not isinstance(poly, list) or len(poly) < 4:
        return poly
    pts = list(poly)
    changed = True
    while changed and len(pts) > 3:
        changed = False
        i = 0
        while i < len(pts) and len(pts) > 3:
            if _geom_redundant(pts[i - 1], pts[i], pts[(i + 1) % len(pts)]):
                del pts[i]
                changed = True
                if i > 0:
                    i -= 1
            else:
                i += 1
    return pts


def write_geometry(out_dir: Path, stem: str, payload: dict) -> None:
    """`<стем>.lines.json.gz` атомарно; проста копія сторінки (старий прогін) — геть,
    інакше на диску лишились би дві різні правди про ті самі рамки. Полігони —
    без точок на прямій (`drop_collinear`)."""
    if isinstance(payload.get("polys"), list):
        payload = {**payload, "polys": [drop_collinear(p) if p else p
                                        for p in payload["polys"]]}
    path = out_dir / f"{stem}{GEOMETRY_GZ_SUFFIX}"
    blob = gzip.compress(json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                         compresslevel=GEOMETRY_GZ_LEVEL, mtime=0)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(blob)
    for pause in _REPLACE_PAUSES:
        try:
            os.replace(tmp, path)
            break
        except PermissionError:
            if pause is None:
                raise
            time.sleep(pause)
    (out_dir / f"{stem}{GEOMETRY_PLAIN_SUFFIX}").unlink(missing_ok=True)


def parse_shard(spec: str) -> tuple[int, int]:
    """'2/3' → (1, 3): 0-based індекс воркера і скільки їх усього."""
    if not spec.strip():
        return 0, 1
    a, _, b = spec.partition("/")
    k, n = int(a), int(b or 1)
    if n < 1 or not (1 <= k <= n):
        raise ValueError(f"--shard {spec}: очікую k/n, 1 ≤ k ≤ n")
    return k - 1, n


#: Скільки разів перечитати спільну мету, яку саме тримає читач (Windows).
_META_READ_TRIES = 4


def _read_prev_meta(path: Path) -> dict | None:
    """Наявна спільна мета для злиття: `{}` — її немає, `None` — злиття пропустити.

    🔴 Аудит 29.09.2026: тут стояло `except (OSError, JSONDecodeError): pass`,
    тобто «не прочиталась» = «немає». Злита мета тоді писалась з самих партів
    і назавжди губила сторінки до-шардингових прогонів разом із дописаними
    полями (`case_key`, `case_dir_cloud`) — прогін знову ставав нічиїм.
    Тепер три випадки розведено:
      · файла немає — нормальний перший запуск, `{}`;
      · файл тимчасово не читається (в'ювер тримає, антивірус) — кілька
        повторів, а якщо не минуло — `None`: злиття цього разу пропускається,
        наступний шард перезбере, і нічого не втрачено;
      · файл є, але побитий — його копія лягає поруч як `.corrupt-<час>` і про
        це кажемо вголос; далі злиття йде з партів, бо лишити справу без
        спільної мети гірше, а старий вміст збережено для ручного ремонту.
    """
    raw = None
    for attempt in range(_META_READ_TRIES):
        try:
            raw = path.read_text(encoding="utf-8")
            break
        except FileNotFoundError:
            return {}
        except OSError as exc:
            if attempt == _META_READ_TRIES - 1:
                print(f"[htr-run] ⚠ спільна мета {path.name} не читається ({exc}) — "
                      f"злиття пропущено, його повторить наступний шард", flush=True)
                return None
            time.sleep(0.2)
    if raw is None or not raw.strip():
        return {}
    try:
        prev = json.loads(raw)
    except json.JSONDecodeError as exc:
        prev = None
        why = f"рядок {exc.lineno}: {exc.msg}"
    else:
        why = "не JSON-об'єкт"
    if isinstance(prev, dict):
        return prev
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    keep = path.with_name(f"{path.name}.corrupt-{stamp}")
    try:
        keep.write_text(raw, encoding="utf-8")
        where = f"копія — {keep.name}"
    except OSError as exc:
        where = f"копію зберегти не вдалось ({exc})"
    print(f"[htr-run] 🔴 спільна мета {path.name} побита ({why}); {where}. "
          f"Зливаю з партів: сторінки й поля попередніх прогонів, яких немає "
          f"в партах, лишились лише в копії.", flush=True)
    return {}


def run_config(args: Any, device: str, shard_n: int) -> dict[str, Any]:
    """З чим ішов цей процес: шард, пачки, пристрій, ядра й потоки.

    🔴 Час за етапами (`stages_total`) без цього нічого не каже: «сегментація
    чекала карту 40% часу» — це про три шарди на одній карті чи про один? Заміри
    з різних машин і різних запусків можна зіставити лише тоді, коли поруч із
    ними лежить конфігурація (звіт користувача 29.09.2026: виграш від двох
    шардів у нього лишився невиміряним саме через це).
    """
    return {
        "shard": str(getattr(args, "shard", "") or ""),
        "shards": int(shard_n),
        "batch": int(getattr(args, "batch", 0) or 0),
        "voice_batch": int(getattr(args, "voice_batch", 0) or 0),
        "device": str(device),
        "gpu_sato": bool(getattr(args, "gpu_sato", False)),
        "cores": usable_cores(),
        "cores_seen": int(os.cpu_count() or 0),
        "threads": str(_SELF_LIMITED_TO if _SELF_LIMITED_TO is not None
                       else os.environ.get("OMP_NUM_THREADS") or ""),
    }


#: Поля мети, які процес завжди виставляє сам: зріз моменту, а не дописане після.
_META_VOLATILE = ("pages", "failed", "done", "updated", "started",
                  "missing", "quarantined")
#: Заміри й стан одного запуску: одиночний резюм рахує їх наново, як і було.
_META_RUN_MEASURES = ("guard", "stages_total", "stages_pages", "geom_lost_pages",
                      "rescue", "ceiling_adapted", "run_config")


def carry_post_run(prev: dict, base: dict, skip: tuple[str, ...] = ()) -> dict:
    """Поля старої мети, дописані після прогону, яких цей процес не знає.

    Порожнє поле процесу поступається непорожньому попередньому, непорожнє —
    виграє (див. коментар у `merge_meta`).
    """
    drop = set(_META_VOLATILE) | set(skip)
    return {k: v for k, v in prev.items()
            if k not in drop and v not in ("", None) and base.get(k) in ("", None)}


def resume_single_meta(meta: dict, old: dict) -> dict:
    """Мета одиночного (не шардованого) резюму поверх старої `_htr_meta.json`.

    🔴 Доти звідси переносились лише `pages`/`failed`/`started`, а решта мети
    писалась із білого списку процесу. Тобто дочитування без шардів (типове, а
    на CPU — єдине) мовчки знімало все, що дописали після прогону: `case_key`
    з ремонту, `project`, `case_dir_cloud`, `shared`, `case_dir_was`. Шардова
    перезбірка (`merge_meta`) їх уже переносила — тепер обидва шляхи однакові.

    Поля, які процес виставив сам (конфігурація прогону), лишаються його, навіть
    порожні: `merge_split_lines: None` цього запуску не має ставати чужим
    словником старого. Виняток — `case_key`: порожній ключ без `--case-key`
    поступається проставленому раніше, як і в `merge_meta`.
    """
    meta["pages"] = old.get("pages") or {}
    meta["failed"] = old.get("failed") or []
    meta["started"] = old.get("started") or meta.get("started")
    own = tuple(k for k in meta if k != "case_key")
    meta.update(carry_post_run(old, meta, skip=_META_RUN_MEASURES + own))
    return meta


def merge_meta(out_dir: Path, base: dict) -> None:
    """Звести `_htr_meta.part*.json` шардів у спільний `_htr_meta.json`.

    Кожен воркер пише тільки свій парт (тож гонки за записом немає), а спільну
    мету — яку читає в'ювер і сховище прогонів — перезбирає будь-який із них
    після своїх сторінок, під локом `_htr_meta.lock`. Union: базовий шар —
    наявна спільна мета (там лежать сторінки до-шардингових прогонів, їх не
    можна загубити), поверх — парти. Відставання на пів-сторінки некритичне.
    """
    merged_path = out_dir / "_htr_meta.json"
    with _file_lock_ctx(out_dir / "_htr_meta.lock")():
        pages: dict = {}
        failed: list[str] = []
        started = base.get("started")
        prev = _read_prev_meta(merged_path)
        if prev is None:
            return                       # не прочиталась — не переписуємо наосліп
        pages.update(prev.get("pages") or {})
        started = prev.get("started") or started
        done_all = True
        # Час за етапами й конфігурація живуть у партах: кожен шард міряє свої
        # сторінки. У спільну мету вони йдуть сумою — інакше прогін шардами
        # лишався б без замірів узагалі.
        stages: dict[str, float] = {}
        stages_pages = 0
        configs: list[dict] = []
        parts = sorted(out_dir.glob("_htr_meta.part*.json"))
        for part in parts:
            try:
                d = json.loads(part.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                done_all = False
                continue
            pages.update(d.get("pages") or {})
            if isinstance(d.get("stages_total"), dict):
                for k, v in d["stages_total"].items():
                    stages[k] = stages.get(k, 0.0) + float(v or 0)
                stages_pages += int(d.get("stages_pages") or 0)
            if isinstance(d.get("run_config"), dict):
                configs.append(d["run_config"])
            for f in d.get("failed") or []:
                if f not in failed:
                    failed.append(f)
            if d.get("started") and (not started or d["started"] < started):
                started = d["started"]
            done_all = done_all and bool(d.get("done"))
        failed = [f for f in failed if f not in pages]
        # 🔴 Дописане до мети після прогону мусить пережити перезбірку. `base` —
        # білий список полів цього процесу, і все, чого він не знає, тут зникало:
        # `case_key`, проставлений ремонтом, і `case_dir_cloud` від забору
        # чекпоінтів. Тобто резюм справи без `--case-key` мовчки знімав шифру, і
        # прогін знову ставав нічиїм — рівно та розсинхронізація, заради якої
        # ключ і заводили.
        # ⚠ «Не знає» означає і порожнє: `base` завжди несе `case_key`, і без
        # `--case-key` це порожній рядок — саме він і затирав. Тому порожнє поле
        # процесу поступається непорожньому попередньому, а непорожнє — виграє.
        # `missing`/`quarantined` — теж зріз моменту: перенесені зі старої мети,
        # вони переживали б догін шардами й казали «без тексту 0042» про
        # сторінку, яку щойно дочитали. Обидва поля процес виставляє сам після
        # злиття, з диска.
        carried = carry_post_run(prev, base)
        merged = {**base, **carried, "started": started, "pages": pages,
                  "failed": failed, "done": done_all and bool(parts),
                  "updated": datetime.now().isoformat(timespec="seconds")}
        if stages_pages:
            merged["stages_total"] = {k: round(v, 1) for k, v in stages.items()}
            merged["stages_pages"] = stages_pages
        if configs:
            merged["run_config"] = {**configs[0], "shard": "",
                                    "parts": sorted(c.get("shard") or "" for c in configs)}
        atomic_write(merged_path,
                     json.dumps(merged, ensure_ascii=False, indent=1) + "\n")


def sync_guard(shared_path: Path, gs: dict, pushed: dict) -> None:
    """Звести стан 180°-гарда між шардами через спільний файл (in-place у `gs`).

    Шарди йдуть однією справою — той самий писар, та сама якість сканів, — тож
    вести три окремі розвідки безглуздо: квота стає 15×N замість 15, і кожна
    зайва очна ставка коштує подвійного OCR-проходу. Гірше: фліп, знайдений одним
    шардом, не вмикав посилений режим у двох інших, хоча перевернуті сторінки
    розкидані по всій справі.

    Синхронізація дельтами: у спільний файл доливаємо те, що наросло локально з
    минулого разу, і забираємо звідти агрегат. Гонка двох шардів на одному
    лічильнику дає похибку ±1 перевірку — на тлі 15 це неважливо, тому лок лише
    навколо read-modify-write, без глобальної серіалізації сторінок.
    """
    keys = ("checks", "flips", "conf_sum", "conf_n")
    delta = {k: gs[k] - pushed.get(k, 0) for k in keys}
    try:
        with _file_lock_ctx(shared_path.with_suffix(".lock"))():
            try:
                cur = json.loads(shared_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                cur = {}
            merged = {k: (cur.get(k) or 0) + delta[k] for k in keys}
            atomic_write(shared_path, json.dumps(merged, ensure_ascii=False) + "\n")
    except OSError as exc:
        # стан гарда — оптимізація, а не критичний шлях: якщо файл раптом
        # недоступний (антивірус тримає, диск зайнятий), шард має доїхати на
        # власному лічильнику, а не впасти посеред багатогодинного прогону
        print(f"[htr-run] ⚠ синк гарда не вдався ({exc}) — працюю локально",
              flush=True)
        return
    gs.update(merged)          # локальний стан = загальний по справі
    pushed.update({k: gs[k] for k in keys})


#: Сторінка голосу клітинок опрацьована, коли є хоч один із цих файлів
#: (дзеркало `cells_read.page_done`: текст, «сітки немає», «клітинки впали»).
CELLS_DONE = (".txt", ".nogrid", ".cellsfail")


def cells_page_done(cells_dir: Path, stem: str) -> bool:
    return any((cells_dir / f"{stem}{suf}").exists() for suf in CELLS_DONE)


#: 📋 Прохання ввімкнути клітинки ЖИВОМУ прогону: файл у теці виходу. Шард дивиться на
#: нього після кожної сторінки (як на злив, `DRAIN_DIR`) і перед виходом зі справи.
CELLS_ON = "_cells.on"
#: Прогін упізнав друкований бланк, а клітинок не читає: {"hits", "looked"}.
FORM_HINT = "_form_hint.json"
#: Скільки сторінок прочитати, перш ніж судити посеред справи.
FORM_HINT_PAGES = 12


def form_hint(out_dir: Path, *, final: bool = False, auto: bool = False) -> dict | None:
    """Чи прочитане — бланки актів (`form_text`); знахідку кладе у `FORM_HINT`.

    Посеред справи судить від `FORM_HINT_PAGES` сторінок, наприкінці (`final`) — від
    мінімуму самого `form_text`. Збій тут читання не зупиняє: це лише підказка.

    `auto` — одразу ввімкнути клітинки (`CELLS_ON`). Прапорець лягає ПЕРШИМ: бокс, що
    побачив би знахідку без нього, сказав би людині вмикати те, що вже ввімкнено."""
    path = out_dir / FORM_HINT
    if path.is_file():
        return None
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import form_text
        hits, looked = form_text.blank_share(out_dir)
        if looked < (form_text.MIN_PAGES if final else FORM_HINT_PAGES) \
                or hits / looked < (form_text.MIN_SHARE if final
                                    else form_text.MIN_SHARE_EARLY):
            return None
        got = {"hits": hits, "looked": looked}
        if auto:
            (out_dir / CELLS_ON).touch()
        atomic_write(path, json.dumps(got))
    except Exception as exc:
        print(f"[htr-run] ⚠ перевірка бланка не вдалась: {exc!r}", flush=True)
        return None
    return got


def page_orients(out_dir: Path) -> dict[str, int]:
    """Кут кожної прочитаної сторінки з мети прогону й мет шардів."""
    out: dict[str, int] = {}
    for p in [out_dir / "_htr_meta.json", *out_dir.glob("_htr_meta.part*.json")]:
        try:
            pages = json.loads(p.read_text(encoding="utf-8")).get("pages") or {}
        except (OSError, json.JSONDecodeError):
            continue
        for name, info in pages.items():
            if isinstance(info, dict):
                out[name] = int(info.get("orient") or 0)
    return out


# ── ↕ письмо боком: голос `<out>-vert` ─────────────────────────────────────
#: Суфікс теки голосу й мітка в `model` мети (`<ваги>+vert`), як `+cells`.
VERT_TAG = "vert"
#: Сторінка, на якій другий прохід упав: текст порожній, причина — у цьому файлі.
VERT_FAILED = ".vertfail"
#: Рядок голосу — справжній рядок руки, а не уламок горизонтального письма, повернутого
#: разом зі сторінкою. Замір 25.12.2026 на шести сторінках румунських актів: зі 111 слів,
#: писаних боком, з фільтром і без нього знайдено ті самі 93 (звичайним читанням — 13), а
#: на сторінках без такого письма лишаються поодинокі рядки.
VERT_MIN_LETTERS = 4
VERT_MIN_ASPECT = 2.5


def vertical_orient(orient: int) -> int:
    """Кут, за якого письмо, що йде знизу вгору, стає звичайним рядком."""
    return (int(orient) + 270) % 360


def vertical_lines(res: dict) -> dict:
    """Рядки повернутої сторінки без уламків; рамки й полігони — тими самими індексами.

    🔴 Рамок немає або їх не стільки, скільки рядків, — збій, а не «все підходить»: без
    рамки уламок від рядка не відрізнити, і кроп показував би не те місце."""
    lines = list(res.get("lines") or [])
    boxes = list(res.get("boxes") or [])
    polys = list(res.get("polys") or [])
    if len(boxes) != len(lines):
        raise RuntimeError(f"рядків {len(lines)}, а рамок {len(boxes)}")
    keep = [i for i, (text, b) in enumerate(zip(lines, boxes, strict=True))
            if b and sum(ch.isalpha() for ch in text) >= VERT_MIN_LETTERS
            and (b[2] - b[0]) >= VERT_MIN_ASPECT * max(1, b[3] - b[1])]
    out = {**res, "lines": [lines[i] for i in keep], "boxes": [boxes[i] for i in keep]}
    out["polys"] = [polys[i] for i in keep] if len(polys) == len(lines) else []
    return out


def vert_page_done(vert_dir: Path, stem: str) -> bool:
    """Голос сторінку прочитав. Збій готовим не вважається — наступний запуск повторить."""
    return ((vert_dir / f"{stem}.txt").exists()
            and not (vert_dir / f"{stem}{VERT_FAILED}").exists())


def drop_vert_page(vert_dir: Path, stem: str) -> None:
    for suf in (".txt", VERT_FAILED, GEOMETRY_GZ_SUFFIX, GEOMETRY_PLAIN_SUFFIX):
        (vert_dir / f"{stem}{suf}").unlink(missing_ok=True)


def write_vert_page(vert_dir: Path, stem: str, res: dict) -> int:
    """Сторінка голосу: рамки, потім текст. Письма боком немає — текст порожній."""
    drop_vert_page(vert_dir, stem)
    lines = res["lines"]
    if lines:
        payload = {"size": res.get("size") or None, "boxes": res["boxes"],
                   "orient": int(res["orient"])}
        if res.get("polys"):
            payload["polys"] = res["polys"]
        write_geometry(vert_dir, stem, payload)
    atomic_write(vert_dir / f"{stem}.txt", "\n".join(lines) + ("\n" if lines else ""))
    return len(lines)


def write_vert_failed(vert_dir: Path, stem: str, reason: str) -> None:
    """Збій другого проходу сторінки не валить: порожній текст, а причина — поруч і в меті."""
    drop_vert_page(vert_dir, stem)
    atomic_write(vert_dir / f"{stem}{VERT_FAILED}", reason + "\n")
    atomic_write(vert_dir / f"{stem}.txt", "")


def finish_vert(vert_dir: Path, out_dir: Path, *, names: dict[str, str],
                base: dict) -> dict:
    """Мета голосу — з диска; кут сторінки — від кута основного читання.

    🔴 Кут справжній, а не 0, як у голосів `--with`: ті читають ті самі кропи, а тут
    рамки лежать на повернутій сторінці, і кроп за нульовим кутом різав би інше місце."""
    orients = page_orients(out_dir)
    pages: dict[str, dict] = {}
    failed: list[str] = []
    for f in sorted(vert_dir.glob("*.txt")):
        name = names.get(f.stem, f"{f.stem}.jpg")
        body = f.read_text(encoding="utf-8").splitlines()
        if (vert_dir / f"{f.stem}{VERT_FAILED}").exists():
            failed.append(name)
        pages[name] = {"orient": vertical_orient(orients.get(name, 0)),
                       "detector": "vertical", "retried": False, "guarded": False,
                       "lines": len(body), "chars": sum(len(x) for x in body),
                       "conf": None, "sec": None}
    meta = {**{k: v for k, v in base.items()
               if k not in ("pages", "failed", "done", "model", "shared", "stages_total",
                            "stages_pages", "geom_lost_pages")},
            "model": f"{base['model']}+{VERT_TAG}", "voice": VERT_TAG,
            "vertical_of": out_dir.name,
            "updated": datetime.now().isoformat(timespec="seconds"),
            "pages": pages, "done": len(pages), "failed": failed}
    atomic_write(vert_dir / "_htr_meta.json", json.dumps(meta, ensure_ascii=False, indent=1))
    return meta


def known_pages(out_dir: Path) -> set[str]:
    """Усі вже розпізнані сторінки (свій парт + чужі + доshard-ова мета)."""
    seen: set[str] = set()
    for p in [out_dir / "_htr_meta.json", *out_dir.glob("_htr_meta.part*.json")]:
        try:
            seen.update(json.loads(p.read_text(encoding="utf-8")).get("pages") or {})
        except (OSError, json.JSONDecodeError):
            continue
    return seen


def load_quarantine(out_dir: Path) -> dict[str, dict]:
    """Сторінки, на яких прогін уже вішався — їх пропускаємо не читаючи.

    Файл пише консоль (`HtrManager`), коли вотчдог другий раз добиває шард на
    тому самому файлі: сторінка, яка кладе сегментер намертво, інакше з'їдала б
    по 10 хв тиші на кожному нічному рестарті й не давала справі дочитатись.
    Формат: `{"pages": {"0042.jpg": {"reason": …, "at": …}}}`.
    """
    try:
        data = json.loads((out_dir / "_htr_quarantine.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    pages = data.get("pages")
    return pages if isinstance(pages, dict) else {}


def add_quarantine(out_dir: Path, page: str, reason: str) -> None:
    """Дописати сторінку в `_htr_quarantine.json` (той самий формат, що в HtrManager).

    Потрібно не лише консолі: при ручному запуску вотчдога немає, а сторінка,
    яка вбиває процес (не виняток), інакше кладе кожну наступну спробу на тому
    самому кадрі — і справа не дочитується ніколи.
    """
    path = out_dir / "_htr_quarantine.json"
    # 🔴 Під локом: із клеймами сторінка-вбивця може покласти шард A, а потім
    # дістатись шардові B — два наглядачі пишуть карантин одночасно, і без лока
    # read-modify-write губить один із записів. Статичний зріз цього не бачив
    # лише тому, що сторінка завжди била той самий шард.
    with _file_lock_ctx(out_dir / "_htr_quarantine.lock")():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        known = data.get("pages") if isinstance(data.get("pages"), dict) else {}
        known[page] = {"reason": reason,
                       "at": datetime.now().isoformat(timespec="seconds")}
        try:
            # Атомарно: обірваний запис карантину читався б усіма як «порожній»,
            # і сторінка-вбивця знову клала б кожну наступну спробу.
            atomic_write(path, json.dumps({"version": 1, "pages": known},
                                          ensure_ascii=False, indent=1) + "\n")
        except OSError as exc:
            print(f"[htr-run] ⚠ карантин не записався ({exc})", flush=True)


#: Кадри, які читає раннер. 🔴 Дзеркало `nyshporka.cases.walk.READ_EXT`
#: (імпортувати пакет раннерові не можна — див. `test_htr_runner_isolated`);
#: рівність двох множин звіряє `test_frame_ext_parity`. TIFF/WebP Pillow
#: відкрив би, але 16-бітний TIFF після `convert("RGB")` стає білим аркушем, а
#: хмарний захід їх не везе взагалі (`cloud.frames.alien`) — тож такі кадри
#: перед прогоном переганяють у JPEG, а не читають як є (аудит 29.09.2026).
FRAME_EXT = frozenset({".jpg", ".jpeg", ".png"})


class StemCollision(ValueError):
    """Два кадри з одним стемом: текст обох ліг би в один `<стем>.txt`."""


def check_stem_collisions(pages: list[Path]) -> None:
    """Відмовити, якщо два кадри мають один стем (`0001.jpg` і `0001.png`).

    🔴 Аудит 29.09.2026: вихід сторінки — `<стем>.txt`, і приймач повноти теж
    звіряє кадр за стемом. Другий кадр із тим самим стемом або перетирав текст
    першого, або рахувався прочитаним, хоча його не читали ніколи — справа
    виглядала повною з половиною сторінок. Регістр теж зливається: на Windows
    `0001.txt` і `0001.TXT` — один файл. Відмова на старті нічого не коштує;
    кадри треба перейменувати або розвести по теках.
    """
    by_stem: dict[str, list[str]] = {}
    for p in pages:
        by_stem.setdefault(p.stem.casefold(), []).append(p.name)
    clashes = [names for names in by_stem.values() if len(names) > 1]
    if clashes:
        shown = "; ".join(" + ".join(n) for n in clashes[:5])
        more = f" і ще {len(clashes) - 5}" if len(clashes) > 5 else ""
        raise StemCollision(
            f"у теці справи {len(clashes)} груп кадрів з одним ім'ям без розширення "
            f"({shown}{more}): текст обох ліг би в один .txt, і другий кадр "
            f"рахувався б прочитаним. Перейменуйте кадри або розведіть по теках.")


def select_pages(case_dir: Path, pages_arg: str, limit: int,
                 shard_k: int, shard_n: int, claim: bool = False) -> list[Path]:
    """Кадри, які цей процес мусить пройти (з урахуванням --pages/--limit/--shard).

    Винесено з main, бо той самий набір потрібен наглядачеві (`supervise`): без
    нього він не знає знаменника і не може сказати, чи прогін повний.

    `claim=True` (динамічний розподіл, `--claim`): зріз `[k::n]` не робиться —
    кожен шард бачить ПОВНИЙ список і бере лише ті кадри, які встиг заклеймити
    (`claim_page`). Мета-парт і лок карти далі беруться з `k/n`.
    """
    pages_all = sorted(p for p in case_dir.iterdir()
                       if p.is_file() and p.suffix.lower() in FRAME_EXT)
    check_stem_collisions(pages_all)
    wanted = parse_pages(pages_arg, len(pages_all))
    if wanted is not None:
        pages_all = [p for i, p in enumerate(pages_all, 1) if i in wanted]
    if limit:
        pages_all = pages_all[:limit]
    if shard_n > 1 and not claim:
        # round-robin, а не блоками: сторінки нерівні за вартістю (порожні vs
        # щільні), тож чергування вирівнює воркери самé по собі
        pages_all = pages_all[shard_k::shard_n]
    return pages_all


# ── клейми: динамічний розподіл сторінок між шардами ─────────────────────────
# 🔴 Статичний зріз `[k::n]` дає хвіст: шарди фінішують не разом, і карта
# стоїть, поки останній дочитує свою частку. Замір std160 05.09.2026 (RTX 3090,
# 8 шардів по 20 стор.): фініші в вікні 110–125 с = 12% роботи; на довгих
# справах записано ~20%. Клейм — файл `<out>/_claims/<stem>.claim`, створений
# `O_CREAT|O_EXCL`: рівно один власник на сторінку за побудовою ОС, а не за
# формулою. Усе, що пише сторінку (txt, lines.json, теки голосів, кропи
# рятунку), лишається без локів — власник один.

CLAIMS_DIR = "_claims"

#: Файл `<out>/_drain/<k>` просить шард k дочитати поточну сторінку й не брати
#: нових. Так регулятор флоту на боксі звужує флот без убивства посеред
#: сторінки: убитий шард лишав би заклеймлену сторінку до кінця справи.
DRAIN_DIR = "_drain"


def drain_requested(out_dir: Path, shard_k: int) -> bool:
    """Чи просили злити шард `shard_k` (0-based, як з `parse_shard`).

    У режимі черги злив приходить на рівні ЧЕРГИ (`<тека черги>/_drain/<k>`):
    регулятор не знає, у якій справі шард зараз, а злиття стосується процесу,
    а не справи.
    """
    name = str(shard_k + 1)
    if (out_dir / DRAIN_DIR / name).exists():
        return True
    return _QUEUE_DIR is not None and (_QUEUE_DIR / DRAIN_DIR / name).exists()


#: Тека файла черги (`--queue`); None — звичайний режим однієї справи.
_QUEUE_DIR: Path | None = None


# ── сегментатори: геометрія сторінки окремими процесами ──────────────────────
# 🔴 Шард рахує сторінку суто послідовно: сегментація (мережа на карті 0.8 с +
# геометрія на процесорі ~5 с, здебільшого пітонівські цикли під GIL) → потім
# розпізнавання. На 1×V100 (05.10.2026, DAZHO 1-78-1037) флот із 6 шардів тримав
# 6 ядер із 17: більше шардів не вміщала пам'ять карти, а кожен шард несе в ній
# усі моделі розпізнавання. Сегментатор (`--segment-only`) несе лише мережу
# сегментації, рахує геометрію наперед і кладе нарізку в кеш сегментації, а
# читач бере її звідти готовою — вільні ядра стають темпом.
#: Заявки сегментаторів: `<out>/_segq/_claims/<stem>.claim` (той самий `O_EXCL`).
SEGQ_DIR = "_segq"
#: Скільки читач чекає на сторінку, яку зараз ріже живий сегментатор, с.
#: Далі бере її сам: завислий сегментатор не сміє зупинити читання.
SEGQ_WAIT_S = 120.0
#: Процес лише сегментує (`--segment-only`): `ocr_page` повертається після нарізки.
SEGMENT_ONLY: list[bool] = [False]


def page_feed(pages_all: list[Path], deferred: list[tuple[int, Path]],
              pause: float = 0.5):
    """Сторінки читача: спершу весь список, потім відкладені — доки є такі.

    Тіло циклу саме вирішує, чи відкласти сторінку ще раз (`deferred`). Між
    кругами відкладених — пауза: нарізка, на яку чекаємо, приходить за секунди.
    """
    yield from enumerate(pages_all, 1)
    while deferred:
        batch = list(deferred)
        deferred.clear()
        yield from batch
        if deferred:
            time.sleep(pause)


def segment_only_refusal(args: argparse.Namespace, claim_mode: bool) -> str:
    """Чому сегментатор не може працювати з цими ручками; порожньо — може.

    Кожна відмова — про тихий холостий хід: без кешу нарізку нема куди класти,
    без клеймів сегментатор і читачі ділили б сторінки наосліп, а з перевіркою
    орієнтації читач ріже кілька поворотів, яких сегментатор не вгадає.
    """
    if not args.seg_cache:
        return "--segment-only без кешу сегментації: нарізку нема куди класти"
    if not claim_mode:
        return "--segment-only потребує --shard k/n і --claim (спільні з читачами клейми)"
    if args.orient_check:
        return ("--segment-only з --orient-check: читач перебирає повороти, "
                "сегментатор їх не вгадає")
    return ""


def seg_in_progress(out_dir: Path, stem: str, cached) -> bool:
    """Чи ріже цю сторінку ЗАРАЗ живий сегментатор (нарізки ще немає).

    `cached(stem)` — чи лежить нарізка в кеші. Сторінка, на якій сегментатор
    упав (`<stem>.failed`), чекання не варта: читач ріже її сам.
    """
    d = out_dir / SEGQ_DIR
    c = d / CLAIMS_DIR / f"{stem}.claim"
    if not c.exists() or (d / f"{stem}.failed").exists():
        return False
    if cached(stem) or (out_dir / f"{stem}.txt").exists():
        return False
    return _claim_held(c)


# ── адаптивна стеля сегментації ──────────────────────────────────────────────
# 🔴 Сторінка, що вперлась у стелю (дефолт 200 рядків), читається ДВІЧІ:
# сегментація й обидва голоси наново з піднятою стелею. На сповіді 1802 р.
# (ДАХмО 316-1-39, 10.09.2026) так пішло 94 сторінки з 435 — 62 с проти 20,
# і темп хмари впав на третину. Коли таких сторінок у справі багато, дешевше
# одразу читати решту з піднятою стелею: один прохід замість двох.
#: Файл із базовою стелею для всіх шардів справи: {"max_endpoints": N}.
CEILING_FILE = "_seg_ceiling.json"
#: Судити після стількох власних сторінок шарда …
CEILING_ADAPT_MIN_PAGES = 8
#: … якщо в стелю вперлась хоча б така частка (і не менше двох сторінок).
CEILING_ADAPT_SHARE = 0.10


def adapt_ceiling(pages: int, hits: int, lifted_lines: list[int],
                  current: int, retry: int) -> int:
    """Нова базова стеля (max_endpoints) для решти справи, або 0 — лишити як є.

    Стеля — за найгустішою сторінкою, що впиралась: рядки ×2 кінці ×1.25
    запасу, округлено вгору до 50, не вище стелі перепуску. Вищу не беремо:
    стеля роздуває пам'ять шарда (1600 колись дало 62% сторінок в OOM).
    """
    if not retry or retry <= current or pages < CEILING_ADAPT_MIN_PAGES:
        return 0
    if hits < 2 or hits / pages < CEILING_ADAPT_SHARE:
        return 0
    densest = max(lifted_lines) if lifted_lines else current // 2
    need = -(-(densest * 5 // 2) // 50) * 50
    if need <= current:
        # 🔴 Лічильники накопичуються за всю справу: після підйому частка «в
        # стелі» лишається тією самою, і без цієї межі стеля повзла б на +100
        # за кожну наступну сторінку аж до стелі перепуску — без жодної нової
        # сторінки, що впиралась. Найгустіша вже влазить — доказу немає.
        return 0
    new = min(retry, max(need, current + 100))
    return new if new > current else 0


def shared_ceiling(out_dir: Path) -> int:
    """Базова стеля, яку вже підняв котрийсь шард справи (0 — ніхто)."""
    try:
        data = json.loads((out_dir / CEILING_FILE).read_text(encoding="utf-8"))
        return int(data.get("max_endpoints") or 0)
    except (OSError, ValueError, TypeError, AttributeError):
        return 0


def publish_ceiling(out_dir: Path, max_endpoints: int) -> None:
    """Сказати сусідам нову стелю. Лише вгору: знижувати її шардові не дано."""
    if max_endpoints <= shared_ceiling(out_dir):
        return
    atomic_write(out_dir / CEILING_FILE, json.dumps(
        {"max_endpoints": int(max_endpoints),
         "at": datetime.now().isoformat(timespec="seconds")}))


def _rss_mb() -> tuple[float | None, float | None]:
    """(поточний, піковий) RSS цього процесу в МБ; None — не вдалось дізнатись.

    Лише `/proc` (Linux, тобто хмарний бокс). ⚠ Без `psutil`: у середовищі
    рушіїв його немає, і лінивий імпорт мовчки вимикав би гілку — див.
    `test_htr_runner_isolated`. Локально на Windows поля просто не буде.
    """
    try:
        cur = peak = None
        with open("/proc/self/status", encoding="ascii", errors="replace") as fh:
            for line in fh:
                if line.startswith("VmRSS:"):
                    cur = int(line.split()[1]) / 1024.0
                elif line.startswith("VmHWM:"):
                    peak = int(line.split()[1]) / 1024.0
        return cur, peak
    except (OSError, ValueError, IndexError):
        return None, None


def _reset_vram_peak(device: str) -> None:
    STAGE_VRAM.clear()
    PAGE_LINES.clear()
    _PAGE_VRAM["alloc"] = _PAGE_VRAM["reserved"] = 0
    if not device.startswith("cuda"):
        return
    try:
        import torch

        torch.cuda.reset_peak_memory_stats(device)
    except Exception:
        pass


class GeomWatch:
    """Рядки, які kraken викинув на сторінці: «Polygonizer failed».

    🔴 Це не косметичне попередження, а втрачений рядок: `blla.py` кладе
    рядок у сторінку лише з полігоном, і базова лінія без нього зникає разом
    із текстом. У лозі ж стояло «failed on line 0» без кадру — лінії
    полігонізуються поодинці, тож індекс завжди нуль, — і зіставити 90 таких
    подій зі сторінками було нічим (звіт користувача 29.09.2026). Тут вони
    збираються на час сторінки й лягають у її мету з назвою кадру.
    """

    PREFIX = "Polygonizer failed"

    def __init__(self) -> None:
        import logging

        class _H(logging.Handler):
            def emit(h, rec: logging.LogRecord) -> None:
                msg = rec.getMessage()
                if msg.startswith(self.PREFIX):
                    self.why.append(msg.split(": ", 1)[-1][:160])

        self.why: list[str] = []
        self.rescued = 0
        self._fb0 = 0
        logging.getLogger("kraken").addHandler(_H(logging.WARNING))

    @staticmethod
    def _fallbacks() -> int:
        # fast_seam відступає на оригінальний `vec_lines` цілою сторінкою —
        # це теж рятунок патчем геометрії, і мовчати про нього не можна
        return sum(sum(getattr(sys.modules.get(m), "FALLBACKS", {}).values())
                   for m in ("fast_geom", "fast_seam"))

    def start(self) -> None:
        self.why = []
        self._fb0 = self._fallbacks()

    def page(self) -> dict[str, Any]:
        """Поля мети сторінки. Порожньо, коли втрат і рятунків немає.

        Лічба — за всі проходи сторінки (орієнтації, перепуск стелі), тож це
        верхня межа втрачених рядків фінального проходу, а не точне число.
        """
        rescued = self._fallbacks() - self._fb0
        out: dict[str, Any] = {}
        if self.why:
            out["geom_lost"] = len(self.why)
            out["geom_why"] = list(dict.fromkeys(self.why))[:3]
            out["needs_review"] = True
        if rescued:
            out["geom_rescued"] = rescued
        return out


def page_memory(device: str) -> dict[str, int]:
    """Скільки пам'яті сторінка реально взяла: пік VRAM і RSS процесу, МБ.

    🔴 Щільність справи (рядків на сторінку, розмір кадру) наперед не
    вгадується, і планувальник хмари три дні поспіль брав число шардів із
    формули, яку нічим було звірити: пам'ять на процес не міряв НІХТО. Звідси
    три джерела й три числа (1.95 / 3.3 / 1.8 ГБ на шард) для тієї самої речі.
    Тепер кожна сторінка каже сама; регулятор флоту читає це з події `htr`.

    🔴🔴 VRAM — `max_memory_ALLOCATED` сторінки, тобто скільки їй СПРАВДІ
    треба, без CUDA-контексту процесу (~0.3–0.5 ГБ). Доти тут стояв
    `max_memory_reserved` — те, що алокатор ТРИМАВ, — і воно не спадало ніколи:
    після однієї густої сторінки (437 рядків) кожна наступна, навіть на 27
    рядків, «брала» 5.2 ГБ (живий захід 23.09.2026). Регулятор на цих числах
    зливав шарди, хоча свіжий процес на типовій сторінці бере 1.3–2.3 ГБ.
    Утримане алокатором — окремим полем, для діагностики.
    """
    out: dict[str, int] = {}
    if device.startswith("cuda"):
        try:
            import torch

            # етапи скидають лічильник піку torch (`_vram_stage`), тож пік
            # сторінки — більший із накопиченого між етапами й поточного
            alloc = max(_PAGE_VRAM["alloc"], int(torch.cuda.max_memory_allocated(device)))
            resv = max(_PAGE_VRAM["reserved"], int(torch.cuda.max_memory_reserved(device)))
            out["vram_peak_mb"] = int(alloc / 2**20)
            out["vram_reserved_mb"] = int(resv / 2**20)
        except Exception:
            pass
        if STAGE_VRAM:
            out["vram_stages"] = dict(STAGE_VRAM)
    if PAGE_LINES:
        out["line_wmax_px"] = PAGE_LINES.get("wmax", 0)
        out["line_hmax_px"] = PAGE_LINES.get("hmax", 0)
        if PAGE_LINES.get("widened"):
            out["widened"] = PAGE_LINES["widened"]
    rss, peak = _rss_mb()
    if rss is not None:
        out["rss_mb"] = int(rss)
    if peak is not None:
        out["rss_peak_mb"] = int(peak)
    return out


_KERNEL32 = None


def _win_kernel32():
    """kernel32 з `use_last_error`: інакше код відмови `OpenProcess` не прочитати."""
    global _KERNEL32
    if _KERNEL32 is None:
        import ctypes

        _KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    return _KERNEL32


def _win_last_error() -> int:
    import ctypes

    return int(ctypes.get_last_error())  # type: ignore[attr-defined]


def _pid_alive(pid: int) -> bool:
    """Чи живий процес. ⚠ На Windows `os.kill(pid, 0)` УБИВАЄ процес (сигнал
    там — код виходу), тому там лише запит стану через kernel32."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        kernel32 = _win_kernel32()
        handle = kernel32.OpenProcess(0x1000, False, pid)   # QUERY_LIMITED_INFORMATION
        if not handle:
            # 🔴 Аудит 29.09.2026: будь-яка відмова тут означала «мертвий». Але
            # ERROR_ACCESS_DENIED (5) — це процес, який Є, просто не наш за
            # правами (інша сесія, підвищений наглядач). Його клейм знімався як
            # сирітський, і сторінку читали двічі. Мертвим вважаємо лише
            # відсутній pid (ERROR_INVALID_PARAMETER та інше).
            return _win_last_error() == 5
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True          # процес відкрився, отже існує; стану не знаємо
            return code.value == 259                        # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def claim_page(out_dir: Path, stem: str, shard: str = "") -> bool:
    """Узяти сторінку собі. False = її вже тримає хтось інший (або вона зроблена)."""
    d = out_dir / CLAIMS_DIR
    d.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(d / f"{stem}.claim", os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(f"{os.getpid()} {shard} {datetime.now().isoformat(timespec='seconds')}\n")
    return True


def _claim_owner(path: Path) -> int:
    try:
        return int(path.read_text(encoding="utf-8").split()[0])
    except (OSError, ValueError, IndexError):
        return 0


#: Клейм без власника, молодший за стільки секунд, вважається живим.
CLAIM_GRACE_S = 10.0


def _claim_held(path: Path) -> bool:
    """Чи тримає клейм живий процес.

    🔴 Аудит 29.09.2026: файл клейма створюється `O_EXCL`, а pid пишеться в
    нього ПІСЛЯ. Сусід, що читав клейм у цьому проміжку, бачив власника 0,
    вважав його мертвим, знімав клейм — і сторінку читали двоє. Порожній чи
    нерозбірний клейм у перші секунди — це власник, який ще пише своє ім'я;
    мертвим він стає лише коли постарів без імені (процес помер між
    `O_EXCL` і записом).
    """
    owner = _claim_owner(path)
    if owner > 0:
        return _pid_alive(owner)
    try:
        age = time.time() - path.stat().st_mtime
    except OSError:
        return True              # клейм щойно зник — знімати вже нічого
    return age < CLAIM_GRACE_S


def orphan_claims(out_dir: Path) -> list[str]:
    """Стеми з клеймом без `<stem>.txt`, чий власник уже мертвий."""
    d = out_dir / CLAIMS_DIR
    if not d.is_dir():
        return []
    out = []
    # 🔴 «Зроблена» — це txt І запис у меті, як у резюмі. Сама наявність txt не
    # доказ: шард пише txt ДО мети й тек голосів, і смерть між ними лишала
    # клейм мертвого власника на сторінці, якої немає в жодній меті, — її не
    # брав уже ніхто.
    # ⚡ Множина стемів, а не `any(...)` по всіх сторінках мети на кожен клейм:
    # те було квадратом (5000 сторінок — 29 с на виклик), а кличеться на
    # старті кожного шарда й на кожному колі наглядача.
    done = {Path(p).stem for p in known_pages(out_dir)}
    for c in sorted(d.glob("*.claim")):
        stem = c.name[:-len(".claim")]
        if stem in done and (out_dir / f"{stem}.txt").exists():
            continue
        if not _claim_held(c):
            out.append(stem)
    return out


def release_orphan_claims(out_dir: Path) -> int:
    """Зняти клейми мертвих власників без тексту — сторінку візьме живий шард.

    Двоє можуть чистити одночасно: `FileNotFoundError` тут не помилка, а знак,
    що сусід уже зняв; хто візьме сторінку далі — розсудить `O_EXCL`.
    """
    n = 0
    for stem in orphan_claims(out_dir):
        try:
            (out_dir / CLAIMS_DIR / f"{stem}.claim").unlink()
            n += 1
        except FileNotFoundError:
            continue
        except OSError as exc:
            print(f"[htr-run] ⚠ клейм {stem} не знявся ({exc})", flush=True)
    return n


def held_by_live_stranger(out_dir: Path) -> set[str]:
    """Стеми без тексту, які зараз тримає ЖИВИЙ чужий процес.

    📋 Клейм `<стор>.cells` — сусід дочитує клітинки цієї сторінки: вона теж зайнята,
    а не пропущена (`cells_page` знімає його, щойно дочитав). Так само `<стор>.vert`."""
    d = out_dir / CLAIMS_DIR
    if not d.is_dir():
        return set()
    me = os.getpid()
    out: set[str] = set()
    for c in d.glob("*.claim"):
        stem = c.name[:-len(".claim")]
        if (out_dir / f"{stem}.txt").exists():
            continue
        owner = _claim_owner(c)
        if owner != me and _claim_held(c):
            out.add(stem.removesuffix(".cells").removesuffix(f".{VERT_TAG}"))
    return out


def claimable_missing(pages_all: list[Path], out_dir: Path,
                      side_dirs: tuple[Path, ...] = ()) -> list[str]:
    """`missing_pages` мінус сторінки, що їх зараз читає живий сусід.

    🔴 Без цього в claim-режимі кожен шард бачив би чужі недочитані сторінки
    як свої пропуски: наглядач перезапускав би його, поки сусіди працюють, і
    карантинував би чужу сторінку.
    """
    busy = held_by_live_stranger(out_dir)
    return [p for p in missing_pages(pages_all, out_dir, side_dirs)
            if Path(p).stem not in busy]


def missing_pages(pages_all: list[Path], out_dir: Path,
                  side_dirs: tuple[Path, ...] = ()) -> list[str]:
    """Кадри без тексту на диску — головний приймач повноти прогону.

    🔴 Знаменник беремо з диска (кадр ↔ `<stem>.txt`), а не з лічильників і не з
    коду повернення: сторінка може загубитись без жодного винятку. Замір, що це
    купив (ДАХмО 241-1-886, 2026-08-11): процес помер нативно на 15-й із 18
    сторінок — лог обірвався без traceback, `rc=1` без діагностики, у меті
    `failed: []`, і прогін виглядав завершеним. Пор. `htr-cloud-shard-ceiling…`,
    де CUDA OOM з'їв 16 сторінок при `rc=0` і порожньому `failed_shards`.

    Голос клітинок (`<out>-cells`) — теж побічна тека, але сторінка бланка без
    сітки має там позначку, а не текст (`CELLS_DONE`).

    Побічні теки голосів перевіряються теж: ансамбль пише їх у тому самому
    проході, тож `<out>/0007.txt` без `<out>-diak_v4/0007.txt` = недороблена
    сторінка, а не «модель промовчала».
    """
    gone: list[str] = []
    for p in pages_all:
        if not (out_dir / f"{p.stem}.txt").exists():
            gone.append(p.name)
            continue
        for d in side_dirs:
            # голос клітинок: сторінка бланка без сітки має позначку, а не текст
            done = CELLS_DONE if d.name.endswith("-cells") else (".txt",)
            if not any((d / f"{p.stem}{suf}").exists() for suf in done):
                gone.append(p.name)
                break
    return gone


def supervise(args: argparse.Namespace, case_dir: Path, out_dir: Path) -> int:
    """Перезапускати воркер, поки на диску лишаються нерозпізнані кадри.

    Питання не в тому, чи впаде процес, а в тому, чи справа дочитається. Python-
    рівень уже захищений (`except Exception` на сторінку не валить справу), але
    сегментер вміє вбивати процес нативно — без винятку, без traceback, з `rc=1`
    і без жодного рядка в лозі. Тоді сторінки просто немає, і дізнатись про це
    можна лише звіркою з диском.

    Алгоритм: спроба → звірка → якщо прогресу не було (та сама кількість
    пропусків) і воркер упав, перший пропущений кадр іде в карантин із причиною,
    щоб наступна спроба дійшла до решти. Якщо прогрес був — просто повторюємо.
    """
    shard_k, shard_n = parse_shard(args.shard)
    claim_mode = bool(getattr(args, "claim", False)) and shard_n > 1
    try:
        pages_all = select_pages(case_dir, args.pages, args.limit, shard_k, shard_n,
                                 claim=claim_mode)
    except StemCollision as exc:
        print(f"[htr-run] 🔴 {exc}", flush=True)
        return 2
    except OSError as exc:
        print(f"[htr-run] наглядач: не читається тека справи ({exc})", flush=True)
        return 1
    # побічні теки наглядач не звіряє: їх пише той самий прохід, що й головну,
    # а перелік тегів залежить від розв'язання імен моделей — це робота воркера,
    # і дублювати її тут означало б два джерела правди про склад ансамблю
    # 🔴 викидати треба пару: при формі «--supervise 3» фільтр лише по префіксу
    # лишав дитині голе «3», і argparse падав на невідомому позиційному аргументі
    child_argv: list[str] = []
    skip_next = False
    for a in sys.argv[1:]:
        if skip_next:
            skip_next = False
            continue
        if a == "--supervise":
            skip_next = True
            continue
        if a.startswith("--supervise="):
            continue
        child_argv.append(a)
    env = {**os.environ, "NYSHPORKA_HTR_CHILD": "1"}
    rc = 0
    prev_missing: int | None = None
    for attempt in range(1, args.supervise + 2):
        import subprocess
        rc = subprocess.run([sys.executable, str(Path(__file__).resolve()), *child_argv],
                            env=env).returncode
        # 🚰 Злитий шард вийшов СВІДОМО: недочитане доберуть сусіди. Без цього
        # наглядач бачив би їхні сторінки як свої пропуски й піднімав дитину
        # знову — тобто злив, яким регулятор звужує флот, не діяв би.
        if claim_mode and drain_requested(out_dir, shard_k):
            print(f"[htr-run] 🚰 наглядач: шард {shard_k + 1} злито (rc={rc}) — "
                  f"решту доберуть сусіди", flush=True)
            emit(args.progress_json, "done", pages=0, skipped=0, failed=0,
                 supervised=True, drained=True)
            # 🔴 Нуль, а не rc дитини: злитий воркер до 12.09.2026 звітував
            # rc=3 («неповно» — сусіди ще читали), і бокс-раннер валив справу з
            # «шарди впали» (904-24-70, 11.09.2026). Злив — не збій.
            return 0
        # 🔴 У claim-режимі знаменник наглядача — лише те, що можна взяти:
        # сторінки, які зараз читає живий сусід, не є нашими пропусками.
        # Інакше кожен шард перезапускався б, поки інші працюють, і клав би
        # в карантин чужі сторінки.
        orphans = orphan_claims(out_dir) if claim_mode else []
        finder = claimable_missing if claim_mode else missing_pages
        gone = [p for p in finder(pages_all, out_dir)
                if p not in load_quarantine(out_dir)]
        if not gone:
            # 🔴 Порожній перелік пропусків ще не означає «прочитано». Порожня
            # тека справи (rc=1), відмова гарда рушія при чужих `*.txt` у теці
            # (rc=2), неповні теки голосів (rc=3) — усе це давало `gone=[]` і
            # наглядач повертав 0 з подією `done`. Тому при ненульовому rc
            # дитина йде ще раз: якщо справа справді повна, резюм пропустить
            # усе за секунди й вийде нулем; якщо ні — відмова повториться і
            # піде нагору як є.
            if rc == 0 or not pages_all or attempt > args.supervise:
                break
            # 🔴🔴 Під клеймами «неповно» (rc=3) без жодної ДОСТУПНОЇ пропущеної
            # сторінки означає одне: решту зараз читають ЖИВІ сусіди. Це не
            # відмова цього шарда, і повторний воркер тут лише платить за моделі:
            # 23.09.2026 кожен шард на кожній справі черги піднімав другого
            # воркера (7 с моделей + прохід по 15 зайнятих сторінках, «0
            # розпізнано · 15 скіп») — ~10–15 с на справу при читанні ~15 с.
            # Сторінку, чий клейм лишив померлий воркер, `claimable_missing`
            # бачить як доступну, тож справжня смерть сюди не потрапляє.
            if claim_mode and rc == 3:
                rc = 0
                break
            print(f"[htr-run] 🔁 наглядач: пропусків немає, але rc={rc} — "
                  f"перевіряю ще раз", flush=True)
            continue
        stuck = prev_missing is not None and len(gone) >= prev_missing
        prev_missing = len(gone)
        if attempt > args.supervise:
            break
        print(f"[htr-run] 🔁 наглядач: спроба {attempt} дала rc={rc}, "
              f"без тексту {len(gone)} з {len(pages_all)} "
              f"({', '.join(gone[:5])}{'…' if len(gone) > 5 else ''})", flush=True)
        if rc != 0 and stuck:
            # rc=3 — воркер вижив і сам доповів про неповноту (сторінка падає з
            # винятком); будь-який інший ненульовий rc при обірваному лозі —
            # процес помер. Причину пишемо різну, бо лікуються вони по-різному
            why = ("падає з винятком двічі" if rc == 3
                   else f"двічі поклала процес (rc={rc})")
            # З клеймами винуватець відомий точно: сторінка, чий клейм лишила
            # щойно померла дитина. Без них — перша пропущена, як і раніше.
            dead_stems = set(orphans)
            culprit = next((p for p in gone if Path(p).stem in dead_stems), gone[0])
            add_quarantine(out_dir, culprit, f"{why} — наглядач htr_case_run")
            print(f"[htr-run] ☠ {culprit}: {why} → карантин, іду далі без неї",
                  flush=True)
    quar = load_quarantine(out_dir)
    if quar:
        # карантин ≠ «усе гаразд»: сторінки не прочитані, і це має бути видно в
        # кінці, а не тільки у файлі, який ніхто не відкриває
        print(f"[htr-run] ☠ у карантині {len(quar)} стор. — не прочитані: "
              f"{', '.join(sorted(quar))}", flush=True)
    # 🔴 Фінальний `done` для консолі мусить іти від наглядача і рахуватись із
    # диска. Інакше в UI черги лишається подія останньої спроби, де всі сторінки
    # пішли в resume-скіп: `pages: 0` при повністю прочитаній справі (HtrManager
    # тримає один результат на воркер і перезаписує його останнім).
    emit(args.progress_json, "done",
         pages=len(pages_all) - len(gone), skipped=0, failed=len(gone),
         quarantined=len(quar), supervised=True)
    if gone:
        print(f"[htr-run] ⚠ неповно після {args.supervise + 1} спроб: без тексту "
              f"{len(gone)} з {len(pages_all)} — {', '.join(gone)}", flush=True)
        return 3
    # Пропусків немає — але rc ОСТАННЬОЇ спроби ще важить: якщо й повторний
    # прохід по повній теці вийшов ненульовим, це не «полагоджена» спроба, а
    # відмова (порожня тека, гард рушія, неповні голоси), і ховати її за нулем
    # означало б оголосити прочитаним те, чого ніхто не читав.
    return rc if rc else 0


def guard_ok(out_dir: Path, engine: str, model: str, force: bool) -> bool:
    """Не дати другому рушієві затерти тексти першого в одній теці прогону.

    Обидва рушії пишуть `<stem>.txt`, тож Писар по теці Скриби перезаписав би
    частину сторінок кириличним декодом, лишивши решту латинським — і жоден
    пошук уже не сказав би, що чим прочитане. Ловимо це до завантаження моделей.

    Рушій попереднього прогону беремо з `engine`, а якщо поля немає (усі мети до
    2026-07-30 і прогони старого `pysar_lines_infer.py`) — вгадуємо з розширення
    імені моделі в меті. Немає й того — вважаємо сумісним: тека або порожня, або
    настільки давня, що судити нема з чого.

    Зміна моделі в межах рушія (skryba v4 → v6) не блокується: змішаний корпус
    двох версій одного письма лишається шукабельним, а перечитувати справу
    заново щоразу занадто дорого. Але це видно в логу й в історії `models`.
    """
    prev_model = prev_engine = None
    for p in [out_dir / "_htr_meta.json", *out_dir.glob("_htr_meta.part*.json")]:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not (d.get("pages") or {}):
            continue
        prev_model = d.get("model") or prev_model
        prev_engine = d.get("engine") or prev_engine
    if prev_engine is None and prev_model:
        prev_engine = _ENGINE_BY_SUFFIX.get(Path(prev_model).suffix.lower())
    prev_engine = _META_ENGINE.get(prev_engine, prev_engine) if prev_engine else prev_engine
    engine = _META_ENGINE.get(engine, engine)
    if prev_engine is None or prev_engine == engine:
        if prev_model and Path(prev_model).name != Path(model).name:
            print(f"[htr-run] ⚠ у теці вже є сторінки від «{prev_model}», "
                  f"доганяю «{Path(model).name}» — корпус буде змішаний "
                  f"(той самий рушій {engine}, пошук не ламається)", flush=True)
        return True
    if force:
        print(f"[htr-run] ⚠ --force: затираю прогін рушія {prev_engine} "
              f"(«{prev_model}») рушієм {engine}", flush=True)
        return True
    print(f"[htr-run] ✖ у теці вже лежить прогін іншого рушія: {prev_engine} "
          f"(«{prev_model}»), а зараз {engine} («{Path(model).name}»).\n"
          f"          Тексти б змішались. Дай окрему теку "
          f"(напр. `<ім'я>-{engine}`) — обидва прогони однієї справи це нормально, "
          f"пошук бачить їх разом. `--force` щоб таки затерти.", flush=True)
    return False


def parse_pages(spec: str | None, n: int) -> set[int] | None:
    """'1-50,60' → множина 1-based індексів; None = усі."""
    if not spec:
        return None
    out: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            out.update(range(max(1, int(a)), min(n, int(b)) + 1))
        else:
            i = int(part)
            if 1 <= i <= n:
                out.add(i)
    return out


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--case-dir", default="")
    ap.add_argument("--out-dir", default="")
    ap.add_argument("--model", required=True,
                    help="модель розпізнавання: .mlmodel (kraken/Скриба) "
                         "або .pt (PARSeq/Писар) — рушій визначається розширенням")
    ap.add_argument("--device", default=os.environ.get(DEVICE_ENV) or "auto",
                    help="auto · cpu · mps · cuda[:N] · rocm (експериментально); auto = NVIDIA, далі "
                         "доведений ROCm або MPS, інакше процесор. Дефолт машини — змінна "
                         f"{DEVICE_ENV}")
    ap.add_argument("--limit", type=int, default=0, help="перші N сторінок")
    ap.add_argument("--pages", default="", help="діапазони 1-based: '1-50,60'")
    # None = «не задано» → розв'язується за рушієм (kraken і parseq мають різні
    # шкали conf, спільний дефолт був би тихо неправильним для одного з них)
    ap.add_argument("--min-conf", type=float, default=None)
    ap.add_argument("--min-chars", type=int, default=DEF_MIN_CHARS)
    ap.add_argument("--sure-conf", type=float, default=None,
                    help="нижче цього conf результат звіряється з +180° (гард); "
                         "0 = вимкнути. Для parseq вимкнено за замовчуванням — "
                         "його conf не корелює з правильністю")
    ap.add_argument("--batch", type=int, default=32,
                    help="розмір батча рядків (лише parseq)")
    ap.add_argument("--script", default="auto",
                    choices=("auto", "latin", "cyrillic", "mixed", "hebrew"),
                    help="письмо справи — лягає в мету прогону; auto = з імені моделі")
    ap.add_argument("--force", action="store_true",
                    help="дозволити прогін у теку, де вже є прогін іншим рушієм "
                         "(тексти змішаються — майже завжди потрібна окрема тека)")
    ap.add_argument("--guard-warmup", type=int, default=DEF_GUARD_WARMUP,
                    help="скільки перших очних ставок 180°-гарда робити завжди "
                         "(розвідка); 0 фліпів після — гард лише для аномалій")
    ap.add_argument("--orient-model", default="",
                    help="TorchScript CNN орієнтації (htr_orient_train.py); "
                         "порожньо/нема файлу → профіль-детектор")
    ap.add_argument("--enhance", default="auto", choices=list(ENHANCE_MODES),
                    help=f"підняти контраст вицвілого чорнила перед сегментацією. "
                         f"auto (дефолт) — посторінково, лише де контраст "
                         f"< {AUTO_CONTRAST_THRESHOLD:.0f}; none — ніколи; "
                         f"clahe / clahew (вибілений фон) / clahesmooth "
                         f"(+ згладжування зерна) — примусово на всіх сторінках")
    ap.add_argument("--force-orient", type=int, default=-1,
                    choices=(-1, 0, 90, 180, 270),
                    help="примусовий кут повороту для всіх сторінок (CCW), "
                         "детектори вимикаються. -1 = автовизначення. Потрібно "
                         "коли око вже бачить орієнтацію справи, а детектор "
                         "хибить: на ф.196-1-5953 CNN перевернув 8 нормальних "
                         "сторінок на 180° і декод став сміттям")
    ap.add_argument("--models", default="",
                    help="додаткові моделі через кому (шлях або ім'я з "
                         "data/spotter/models) — ансамбль. Декодуються з одного "
                         "проходу сегментації, кожна у свою теку "
                         "<out>-<тег>; пошук зводить теки разом. Сегментація "
                         "коштує ~80%% сторінки, тому друга модель додає ~20%%, "
                         "а не 100%%, як окремий прогін")
    ap.add_argument("--form-cells", action="store_true",
                    help="📋 бланк поклітинно: після сторінки — сітка друкованого бланка, "
                         "кожна клітинка (чи рядок руки у високій клітинці) читається "
                         "основною моделлю; голос <out>-cells. Уже прочитані сторінки "
                         "дістають лише клітинки")
    ap.add_argument("--form-watch", choices=("", "hint", "auto"), default="",
                    help="📋 про бланк ніхто не сказав: упізнати його за прочитаним. hint — "
                         "лише повідомити (`_form_hint.json`), auto — і ввімкнути клітинки. "
                         "Увімкнути живому прогону рукою — файл `_cells.on` у теці виходу")
    ap.add_argument("--vertical", action="store_true",
                    help="↕ письмо боком: після сторінки — ще прохід по ній, повернутій на "
                         "90°, основною моделлю; голос <out>-vert. Для бланків, де частину "
                         "граф заповнено знизу вгору. Уже прочитані сторінки дістають лише "
                         "його")
    ap.add_argument("--whole-line", action="store_true",
                    help="🧩 кадр — це вже рядок: без сегментації, без пошуку орієнтації "
                         "й без посилення; модель читає кадр цілим (кропи номерів і "
                         "коротких клітинок описів фонду)")
    ap.add_argument("--rescue", default="",
                    help="🛟 рятувальний прохід: шлях до .mlmodel другого рушія "
                         "(Дяк). Відібрані рядки (сіра смуга або якір по "
                         "імені/по батькові роду — див. `rescue_pick`) "
                         "перечитуються ним у теку <out>-rescue. Кропи беруться "
                         "З цього Ж прогону, тобто повторної сегментації нема: "
                         "на суді це 2-3%% рядків, менше хвилини на справу проти "
                         "×5-6 часу в --beam. Порожньо = вимкнено.")
    ap.add_argument("--rescue-spec", default="",
                    help="🎯 ЩО саме рятувати: JSON із `full` (нормалізовані "
                         "форми прізвища), `confusers` (слова, що на нього "
                         "схожі, але ним не є) і `anchors` (імена й по батькові "
                         "під роки справи). обов'язковий для --rescue: без "
                         "нього прохід рятував би рядки за чужим прізвищем, а це "
                         "гірше за відсутність рятунку — витрачений час і хибна "
                         "впевненість. Збирає файл викликач, у якого є канон.")
    ap.add_argument("--rescue-years", default="",
                    help="роки справи (1846 або 1865-1875) — довідково в меті. "
                         "Самі якорі під ці роки збирає викликач і кладе у "
                         "--rescue-spec: ім'я корисне, поки людина жива, "
                         "по батькові — поки живі її діти.")
    ap.add_argument("--case-key", default="",
                    help="шифра справи (`DAHMO/315/1/8433`) у мету прогону. "
                         "🔴 Рахує її машина, де тека справи ще під рукою: у "
                         "хмарі `case_dir` — це шлях орендованого боксу, і "
                         "реєстр потім не може прив'язати прогін до справи.")
    ap.add_argument("--rescue-eye", type=float, default=78.0,
                    help="поріг, вище якого хіт і так дивляться оком")
    ap.add_argument("--rescue-grey", type=float, default=60.0,
                    help="низ сірої смуги: нижче — шум")
    ap.add_argument("--beam", type=int, default=0,
                    help="beam search для parseq: N гіпотез на рядок у теку "
                         "<out>-beamN (основний текст лишається greedy). 0/1 = "
                         "вимкнено. Дістає прочитання, яке модель бачила, але не "
                         "поставила першим — на 904-24-24 так знайшовся єдиний "
                         "запис роду, що не брався жодною з чотирьох моделей")
    ap.add_argument("--voice-batch", type=int, default=VOICE_BATCH,
                    help="розмір батча для kraken-голосу (--models з .mlmodel). "
                         "8 (дефолт) = удвічі дешевший голос ціною ~0.8%% "
                         "символів у його теці (замір 06.09.2026 на 661 рядку: "
                         "CER 0.0080, дослівно 569/661, +0.46 ГБ VRAM); "
                         "1 = текст тотожний окремому прогону тієї моделі "
                         "(режим звірки з rpred); 16/32 — той самий час, "
                         "лише більше пам'яті")
    ap.add_argument("--pp-batch", type=int, default=PP_BATCH,
                    help="розмір пачки PP-OCRv6 (`.safetensors`: Дяк-Літописець, "
                         "Скриба-PP); рядки в пачці сортуються за шириною")
    ap.add_argument("--pp-fuse", action=argparse.BooleanOptionalAction, default=PP_FUSE,
                    help="злиття BatchNorm і гілок RepDWConv у PP-моделі перед читанням "
                         "(текст той самий, на 11–13%% швидше)")
    ap.add_argument("--pp-precision", choices=("auto", "fp32", "fp16"), default=PP_PRECISION,
                    help="точність основи PP-моделі на карті: auto — fp16 з кошиками форм "
                         "там, де є тензорні ядра (Volta і новіші, крім GTX 16xx), інакше fp32")
    ap.add_argument("--pp-bucket", type=int, default=PP_BUCKET,
                    help="крок кошика ширини пачки PP у fp16, px (0 — без кошиків; без них "
                         "fp16 повільніший за fp32)")
    ap.add_argument("--pp-vram-mb", type=int, default=None,
                    help=f"бюджет пачки PP-OCRv6 у шарді, МіБ (ROCm {PP_ROCM_VRAM_MB}, "
                         f"CUDA {PP_VRAM_MB}, до половини пам'яті карти)")
    ap.add_argument("--allow-any-kraken", action="store_true",
                    help=argparse.SUPPRESS)   # лише для `kraken_lineage_verify`
    ap.add_argument("--seg-cache", action=argparse.BooleanOptionalAction,
                    default=True,
                    help="💾 кеш сегментації у data/derived/htr_seg (дефолт ON). "
                         "Сегментація — 60%% сторінки і від моделі не залежить, "
                         "тож наступний прогін тієї ж справи іншою моделлю "
                         "коштує лише декод: 0.23 с замість 7.3 на кадр. "
                         "Кропи з кешу побітово ті самі; ключ несе enhance, "
                         "seg-height, стелю, sato й версію kraken")
    ap.add_argument("--seg-cache-dir", default="",
                    help="де тримати кеш сегментації (дефолт — "
                         "data/derived/htr_seg/<справа>)")
    ap.add_argument("--orient-check", action=argparse.BooleanOptionalAction,
                    default=False,
                    help="допускати перевернуті сторінки у справі. За "
                         "замовчуванням вимкнено: сторінки вважаються рівними, "
                         "працює один прохід на аркуш і весь ресурс іде на "
                         "розпізнавання. Вмикати лише коли справа справді має "
                         "перевернуті кадри — інакше детектори лише марнують "
                         "час і псують аркуші (ДАВО 904-24-24: 53 спрацювання "
                         "CNN на 476 сторінок, усі 53 хибні, 11%% часу в нікуди "
                         "і 2 нормальні сторінки перевернуто)")
    ap.add_argument("--sato-sigmas", default="1,3",
                    help="масштаби ridge-фільтра сегментації (43%% часу прогону); "
                         "'1,3' — дефолт, якість не просідає; порожньо — рідні "
                         "kraken'івські (1,3,5,7,9)")
    ap.add_argument("--keep-cache", action="store_true",
                    help="не звільняти кеш CUDA після кожної сегментації "
                         "(швидше, але піки VRAM шардів збігаються)")
    # 🔴 Обидва прискорення — дефолт ON, і саме тут, а не в консолі. До
    # 2026-07-30 вони були `store_true` (тобто off), а `True` їм ставив лише
    # `htr_manager._build_cmd` — і ручний запуск скрипта мовчки їхав старим
    # CPU-шляхом: 30-43 с/стор проти ~15 і `nvidia-smi` util 0% при повній VRAM.
    # Виглядало як зламана карта. Вихід обох перевірено на рівність оригіналу
    # (gpu_sato_verify / fast_geom_verify), тож бути «за згодою» їм нема підстав.
    ap.add_argument("--fast-geom", action=argparse.BooleanOptionalAction,
                    default=True,
                    help="_calc_roi через STRtree + векторизований shapely "
                         "(вихід побітово той самий — див. fast_geom_verify.py). "
                         "Дефолт ON, вимикач --no-fast-geom")
    ap.add_argument("--fast-order", action=argparse.BooleanOptionalAction,
                    default=True,
                    help="порядок читання kraken матрицею numpy замість кубічного "
                         "циклу Python (матриця порядку та сама — див. "
                         "fast_order_verify.py). Дефолт ON, вимикач --no-fast-order")
    ap.add_argument("--fast-clahe", action=argparse.BooleanOptionalAction,
                    default=True,
                    help="CLAHE блідих сторінок з інтерполяцією на карті (результат "
                         "той самий до біта — див. fast_clahe_verify.py). Дефолт "
                         "ON на cuda, вимикач --no-fast-clahe")
    ap.add_argument("--fast-seam", action=argparse.BooleanOptionalAction,
                    default=True,
                    help="шви рядків kraken пакетом на сторінку (контури ті "
                         "самі до пікселя — див. fast_seam_verify.py). Дефолт "
                         "ON, вимикач --no-fast-seam")
    ap.add_argument("--seg-resize", action=argparse.BooleanOptionalAction,
                    default=True,
                    help="один LANCZOS-ресайз кадру в compute_segmentation_map "
                         "замість двох (scal_im і тензор — з того самого PIL; "
                         "побайтно те саме — див. seg_resize_verify.py). "
                         "Дефолт ON, вимикач --no-seg-resize")
    ap.add_argument("--gpu-sato", action=argparse.BooleanOptionalAction,
                    default=True,
                    help="рахувати sato через torch на пристрої прогону (43%% "
                         "часу сторінки; вихід еквівалентний skimage — див. "
                         "gpu_sato_verify.py). Без карти — на процесорі, і там "
                         "теж швидше за skimage. Дефолт ON, вимикач --no-gpu-sato")
    # 🔴 Стеля рядків у сегментації. kraken ріже при >400 кінців скелета, тобто
    # ~200 рядків на сторінку, і робить це мовчки: помилки немає, декод виглядає
    # повним, у меті лишається рівне `lines: 200`. Викидає найдрібніші
    # компоненти — номери актів, дати, короткі рядки на кінцях граф. Тому
    # ретрай дефолтом ON: на нормальній справі він не вмикається жодного разу
    # (ф.792 — 36-59 рядків/стор, костел ф.685 — 112-156), а на щільному
    # формулярі рятує сторінку ціною одного зайвого проходу. Замір на ДАЖО
    # 178-51-418: 141 з 244 сторінок у стелі, підняття дає +20 рядків за +1.6 с.
    ap.add_argument("--max-endpoints", type=int, default=400,
                    help="стеля кінців скелета в сегментації (400 = рідні "
                         "kraken ≈ 200 рядків на сторінку)")
    ap.add_argument("--pp-line-lift", type=float, default=0.0,
                    help="запас угору для кропів PP-моделей, частка висоти рядка "
                         "(0.1 для Регента: виносні літери; 0 = вимкнено)")
    ap.add_argument("--pp-side-pad", type=float, default=None,
                    help="боковий запас кропів PP-моделі, частка висоти рядка (0 = вимкнено; "
                         "типово — той, з яким модель училась, див. PP_SIDE_PAD_BY_PREFIX)")
    ap.add_argument("--pp-train-width", type=int, default=PP_TRAIN_WIDTH[0],
                    help="поле трену PP-моделей, px у масштабі моделі (0 = читати без нього; див. "
                         "PP_TRAIN_WIDTH). Дочитування тримає те, з яким справу почато")
    ap.add_argument("--width-sort", action=argparse.BooleanOptionalAction,
                    default=WIDTH_SORT[0],
                    help="пачки PARSeq з рядків близької ширини (див. WIDTH_SORT); "
                         "--no-width-sort — у порядку читання")
    ap.add_argument("--narrow-widen", type=float, default=NARROW_WIDEN[0],
                    help="кроп рядка, вищого за ширину (цифрова графа таблиці), — "
                         "прямокутником завширшки стільки висот рамки (0 = вимкнено; "
                         "див. NARROW_WIDEN)")
    ap.add_argument("--ceiling-retry", type=int, default=1600,
                    help="якщо стеля різала — перепустити саме ЦЮ сторінку з "
                         "такою стелею (0 = не перепускати)")
    ap.add_argument("--ceiling-retry-precise", action=argparse.BooleanOptionalAction,
                    default=False,
                    help="перепускати й сторінку, що зайшла у фільтр kraken (лог "
                         "Filtered), а не лише ту, що дала стелю рядків. Міняє текст "
                         "на таких сторінках і читає їх двічі; типово вимкнено до "
                         "заміру (відома вада, patches/README.md)")
    # Розсічений baseline — дефект нарізки, не моделі, тож і лікується тут, а не
    # корпусом. Вимкнено за замовчуванням: на фондах, де воно не потрібне, це
    # зайвий ризик злити два рядки в один, а такий рядок виглядає як звичайний
    # текст. Вмикати після заміру на своєму матеріалі (число злитих друкується в
    # підсумку прогону і лягає в мету).
    ap.add_argument("--merge-split-lines", action="store_true",
                    help="зшивати baseline, розсічені посеред рядка (вицвіле "
                         "чорнило, виносні літери). Дає менше рядків, довших і "
                         "з цілим контекстом; на скорописі XVIII ст. уламків "
                         "буває чверть сторінки")
    ap.add_argument("--merge-gap", type=float, default=MERGE_GAP,
                    help="максимальний зазор між сегментами, у частках висоти "
                         f"рядка (дефолт {MERGE_GAP})")
    ap.add_argument("--merge-vtol", type=float, default=MERGE_VTOL,
                    help="максимальне вертикальне розходження кінців baseline "
                         f"з поправкою на нахил (дефолт {MERGE_VTOL})")
    ap.add_argument("--merge-max-aspect", type=float, default=MERGE_MAX_ASPECT,
                    help="не зливати, якщо рядок стане довшим за N висот "
                         f"(дефолт {MERGE_MAX_ASPECT}; вхід Писаря 48×512 = "
                         "10.7, довше він стискає). 0 — без стелі")
    ap.add_argument("--seg-autocast", action="store_true",
                    help="половинна точність на форварді сегментера "
                         "(`torch.autocast`). 🔴 ЗАМІРЯНО 05.09.2026 на V100: "
                         "приросту НЕМАЄ (-0.6%% при розкиді 0.6%%), а нарізка "
                         "змінюється — 7 сторінок із 9 дали інший текст, тоді "
                         "як два базові прогони збіглися 9 з 9. Ручка лишена "
                         "вимкненою й задокументована, щоб цей висновок не "
                         "виводили заново")
    ap.add_argument("--pysar-fp16", choices=("auto", "on", "off"), default="auto",
                    help="Писар (PARSeq) у половинній точності. auto — лише на "
                         "картах із тензорними ядрами (sm ≥ 7.0, не GTX 16xx). "
                         "Заміряно 30.09.2026: RTX 3060 ×2.7 на розпізнаванні, "
                         "GTX 1650 утричі повільніше. Якість: 3151 з 3152 "
                         "рядків корпусу дослівно як у fp32; на таблиці "
                         "оцінок 792 з 800 — різняться лише клітинки з "
                         "цифрами (1-5 симв.). Точність пишеться в мету")
    ap.add_argument("--seg-max-mpx", type=float, default=8.0,
                    help="стеля входу сегментатора, Мп (0 — без стелі). Ширший "
                         "кадр (смуга, корінець; при висоті 1800 — ширше 2.5:1) "
                         "сегментується зі зменшеною висотою: пам'ять росте з "
                         "площею входу, ~0.5 ГБ/Мп. Сторінки під стелею — без змін")
    ap.add_argument("--seg-height", type=int, default=0,
                    help="висота ресайзу сторінки для сегментера (0 = рідна "
                         "1800). 🔴 ПЕРЕЗАМІРЯНО 05.09.2026 на Tesla V100, "
                         "8 сторінок медіанної щільності (944 рядки), розкид "
                         "між повторами 0.1%%: 1440 дає 1.19x, 1200 — 1.35x "
                         "(а не 1.35x/1.7x, як стояло тут раніше). Ціна: фузі-"
                         "збіг довгих слів із великої (носіїв прізвищ) 90.6%% "
                         "при 1440 і 90.1%% при 1200. Тобто втрата та сама, а "
                         "виграш удвічі більший — між цими двома брати 1200. "
                         "⚠ Лічильник символів тут БРЕШЕ: при 1440 їх менше "
                         "лише на 0.8%%, а точний збіг слів — 71%%; нижча "
                         "висота не обрізає текст, вона його ПЕРЕПИСУЄ")
    ap.add_argument("--shard", default="",
                    help="'k/n' — цей воркер бере кожну n-ту сторінку зі "
                         "зсувом k (round-robin). Мета пишеться у "
                         "_htr_meta.part<k>.json і зводиться у спільну")
    ap.add_argument("--claim", action="store_true",
                    help="динамічний розподіл сторінок: разом із --shard k/n "
                         "шард іде по ВСЬОМУ списку й бере лише кадри, які "
                         "встиг заклеймити (<out>/_claims/<stem>.claim, "
                         "O_EXCL). Знімає хвіст статичного зрізу (12–20%% "
                         "роботи, замір std160 05.09.2026). Без --shard не діє")
    ap.add_argument("--gpu-lock", default="",
                    help="файл міжпроцесного лока GPU-фази сегментації; "
                         "обов'язковий при --shard на одній карті")
    ap.add_argument("--segment-only", action="store_true",
                    help="сегментатор: лише нарізка сторінок у кеш сегментації "
                         "(<out>/_segq/_claims), без моделей розпізнавання й без "
                         "тексту. Читачі тієї самої справи беруть нарізку готовою. "
                         "Потребує кешу сегментації і --shard k/n з --claim")
    ap.add_argument("--supervise", type=int, default=2,
                    help="скільки додаткових спроб робити, якщо після прогону на "
                         "диску лишились кадри без тексту (дефолт 2, 0 — вимкнути). "
                         "Лікує не виняток, а нативну смерть процесу: сегментер "
                         "здатен убити інтерпретатор без traceback, і тоді "
                         "сторінка просто зникає при rc=1 і порожньому failed. "
                         "Кадр, що двічі поклав процес, іде в карантин, щоб "
                         "справа дочиталась без нього")
    ap.add_argument("--progress-json", action="store_true")
    ap.add_argument("--queue", default="",
                    help="файл черги (JSON-рядки {case_dir, out_dir, case_key?, "
                         "seg_cache_dir?, index?}; рядок {\"end\": true} — кінець). "
                         "Моделі вантажаться ОДИН раз, справи йдуть по черзі; файл "
                         "може дописуватись під час роботи")
    args = ap.parse_args()
    PP_LINE_LIFT[0] = max(0.0, float(args.pp_line_lift))
    NARROW_WIDEN[0] = max(0.0, float(args.narrow_widen))
    WIDTH_SORT[0] = bool(args.width_sort)
    PP_TRAIN_WIDTH[0] = max(0, int(args.pp_train_width))
    if PP_LINE_LIFT[0]:
        print(f"[htr-run] кропи PP-моделей із запасом угору {PP_LINE_LIFT[0]:.0%} висоти рядка", flush=True)
    why = side_pad_voices_refusal(args.model, [v.strip() for v in args.models.split(",") if v.strip()],
                                  pp_side_pad(args.model, args.pp_side_pad))
    if why:
        ap.error(why)

    # Дані, яких раннер не має знати сам: чиє прізвище рятуємо, яка шифра справи,
    # що робити після прогону. Усе приходить ззовні, тож модуль лишається
    # придатним для будь-якого дослідження, а не лише для того, у якому він виріс.
    global _RESCUE_SPEC_PATH
    if args.rescue_spec:
        _RESCUE_SPEC_PATH = Path(args.rescue_spec)
    if args.rescue and not args.rescue_spec:
        # 🔴 Падати зараз, а не за годину посеред прогону: без цілей рятунок
        # мовчки нічого не відбере, і виглядатиме це як «нема чого рятувати».
        ap.error("--rescue без --rescue-spec: рятувальний прохід не знає, "
                 "які рядки відбирати")

    if args.queue:
        return run_queue(args)
    if not args.case_dir or not args.out_dir:
        ap.error("потрібні --case-dir і --out-dir (або --queue)")
    return _main_case(args)


def run_queue(args: argparse.Namespace) -> int:
    """Пройти справи з файла черги ОДНИМ процесом: моделі вантажаться раз.

    🔴🔴 Навіщо. Бокс-раннер піднімав шарди заново на КОЖНУ справу: 23.09.2026
    на черзі 194 справ по ~15 сторінок шард жив 20 с, із них 7 с — моделі, а
    флот простоював на хвості кожної справи, поки останній шард дочитував свою
    сторінку. Тут шард, що дочитав свою частину справи i, одразу бере сторінки
    справи i+1 — клеймами, як і в межах однієї справи.

    Файл черги дописує бокс-раннер у міру того, як справи готові (кадри
    розпаковано, стан відновлено). Рядок `{"end": true}` — кінець; доти, доки
    його немає, шард чекає на нові рядки. Злитий регулятором шард виходить із
    черги зовсім.
    """
    import copy

    global _QUEUE_DIR
    qfile = Path(args.queue)
    _QUEUE_DIR = qfile.parent
    shard_k, _ = parse_shard(args.shard)
    cache: dict = {}
    pos = 0
    worst = 0
    last_beat = 0.0
    while True:
        try:
            lines = [ln for ln in qfile.read_text(encoding="utf-8").splitlines() if ln.strip()]
        except OSError:
            lines = []
        if pos >= len(lines):
            if drain_requested(qfile.parent, shard_k):
                cache["drained"] = True
                break
            # Серцебиття: вотчдог бокс-раннера рахує тишу шарда, а чекання
            # наступної справи (кадри ще качаються) — не зависання.
            if time.time() - last_beat >= 20:
                emit(args.progress_json, "queue_wait", done_cases=pos)
                last_beat = time.time()
            time.sleep(0.5)
            continue
        try:
            entry = json.loads(lines[pos])
        except json.JSONDecodeError:
            # рядок ще дописується — перечитати за мить
            time.sleep(0.2)
            continue
        pos += 1
        if entry.get("end"):
            break
        if not Path(str(entry["case_dir"])).is_dir():
            # Справу вже закрито й прибрано (цей процес — піднятий заново і йде
            # чергою з початку): кадрів немає, і читати тут нічого.
            emit(args.progress_json, "case_done", qi=int(entry.get("index") or pos), rc=0)
            continue
        a = copy.copy(args)
        a.queue = ""
        a.case_dir = str(entry["case_dir"])
        a.out_dir = str(entry["out_dir"])
        if entry.get("case_key"):
            a.case_key = str(entry["case_key"])
        if entry.get("seg_cache_dir"):
            a.seg_cache_dir = str(entry["seg_cache_dir"])
        if "form_cells" in entry:
            # 📋 Бланк поклітинно — рішення справи, не процесу: у мішаній черзі акти
            # цивільного стану читаються з клітинками, метрики — без.
            a.form_cells = bool(entry["form_cells"])
        if "vertical" in entry:
            a.vertical = bool(entry["vertical"])
        if "form_watch" in entry:
            a.form_watch = str(entry["form_watch"] or "")
        _EMIT_EXTRA.clear()
        _EMIT_EXTRA["qi"] = int(entry.get("index") or pos)
        rc = _main_case(a, cache)
        _EMIT_EXTRA.clear()
        # Шард ВИЙШОВ зі справи: її мета й побічні виходи дописані. Лише після
        # цього бокс-раннер має право закривати справу (чекпоінт, прибирання).
        emit(args.progress_json, "case_done", qi=int(entry.get("index") or pos), rc=rc)
        # 3 — «неповно» з погляду цього шарда (решту читають сусіди або вона в
        # карантині); повноту справи доводить бокс-раннер із диска.
        if rc not in (0, 3):
            worst = rc
        if cache.get("drained"):
            break
    emit(args.progress_json, "queue_done", cases=pos, drained=bool(cache.get("drained")))
    return worst


def _cached(cache: dict | None, key: tuple, make):
    """Модель із кешу черги або щойно завантажена (і покладена в кеш)."""
    if cache is None:
        return make()
    if key not in cache:
        cache[key] = make()
    return cache[key]


def segment_only_loop(args: argparse.Namespace, pages_all: list[Path], out_dir: Path,
                      segmenter, device: str, engine: str, shard_k: int, prog,
                      guard_state: dict, seg_ceiling, cache: dict | None = None) -> int:
    """Сегментатор: один прохід по справі, нарізка кожної вільної сторінки в кеш.

    Сторінку бере лише тоді, коли в неї немає тексту, нарізки й клейма читача.
    Між своєю заявкою і клеймом читача є вікно: читач, що встиг заклеймити
    сторінку першим, ріже її сам, а сегментатор свою заявку знімає — інакше
    читач, який прийшов пізніше, чекав би на нарізку, якої ніхто не робить.
    Тексту, мети й подій `htr` сегментатор не пише: облік сторінок веде читач.
    """
    segq = out_dir / SEGQ_DIR
    reader_claims = out_dir / CLAIMS_DIR

    def cached(stem: str) -> bool:
        # нарізка під нижчою стелею без спрацювання фільтра — теж готова (`_lower`)
        return bool(segmenter.ready(stem, max(0, args.force_orient)))

    n = len(pages_all)
    cut = failed = 0
    drained = False
    t_all = time.time()
    print(f"[seg-only] сегментатор шард {shard_k + 1}: {n} кадрів, нарізка в "
          f"{segmenter.dir}", flush=True)
    for i, src in enumerate(pages_all, 1):
        stem = src.stem
        if drain_requested(out_dir, shard_k):
            print(f"[seg-only] 🚰 шард {shard_k + 1}: злив — нових сторінок не беру",
                  flush=True)
            drained = True
            break
        if ((out_dir / f"{stem}.txt").exists() or cached(stem)
                or (reader_claims / f"{stem}.claim").exists()
                or (segq / f"{stem}.failed").exists()):
            continue
        if not claim_page(segq, stem, args.shard):
            continue
        if (reader_claims / f"{stem}.claim").exists():
            (segq / CLAIMS_DIR / f"{stem}.claim").unlink(missing_ok=True)
            continue
        shared = shared_ceiling(out_dir)
        if shared > args.max_endpoints:
            args.max_endpoints = shared
            seg_ceiling.set_ceiling(shared)
        t = time.time()
        _reset_vram_peak(device)
        CURRENT_PAGE[0] = src.name
        STAGES.clear()
        try:
            seg_ceiling.reset()
            call_with_oom_retry(
                lambda src=src: process_page(src, segmenter, None, device, args.min_conf,
                                     args.min_chars, args.sure_conf, None, guard_state,
                                     args.guard_warmup, engine, args.batch,
                                     args.force_orient, args.enhance),
                device)
        except KeyboardInterrupt:
            raise
        except Exception as exc:
            failed += 1
            # читач не чекатиме на цю сторінку (`seg_in_progress`) і поріже сам
            atomic_write(segq / f"{stem}.failed", f"{type(exc).__name__}: {exc}\n")
            print(f"[seg-only] ✗ {src.name}: {type(exc).__name__}: {exc}", flush=True)
            if device.startswith("cuda"):
                import torch
                torch.cuda.empty_cache()
            continue
        cut += 1
        sec = round(time.time() - t, 1)
        mem = page_memory(device)
        if device.startswith("cuda") and not args.keep_cache:
            import torch
            torch.cuda.empty_cache()
        emit(prog, "seg", i=i, n=n, page=src.name, sec=sec,
             stages=page_stages(sec), **vram_rest(device), **mem)
    took = time.time() - t_all
    print(f"[seg-only] шард {shard_k + 1}: нарізано {cut}, збоїв {failed} за "
          f"{took:.0f} с", flush=True)
    emit(prog, "seg_done", pages=cut, failed=failed, sec=round(took, 1))
    if cache is not None:
        cache["seg_model"] = segmenter._model
        if drained:
            cache["drained"] = True
    return 0


def _main_case(args: argparse.Namespace, cache: dict | None = None) -> int:
    """Одна справа. `cache` — моделі й патчі, спільні для черги (`run_queue`)."""
    case_dir = Path(args.case_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    prog = args.progress_json

    # наглядач сам нічого не вантажить (ні моделей, ні GPU) — лише перезапускає
    # воркер, поки на диску є кадри без тексту. `NYSHPORKA_HTR_CHILD` розриває
    # рекурсію: воркер бачить прапорець, але вже не делегує
    # У черзі голови немає: процес живе через справи, а його смерть і завислі
    # сторінки веде бокс-раннер (вотчдог, карантин, догін по диску).
    # ✂ Сегментатор — без голови: голова перезапускає воркер, поки на диску є
    # кадри без ТЕКСТУ, а сегментатор тексту не пише — він крутився б до стелі
    # перезапусків і виходив із «неповно» (05.10.2026: наглядач прочитав п'ять
    # таких виходів як смерть флоту й погасив робочий бокс).
    if (args.supervise > 0 and not os.environ.get("NYSHPORKA_HTR_CHILD")
            and cache is None and not getattr(args, "segment_only", False)):
        return supervise(args, case_dir, out_dir)

    if getattr(args, "whole_line", False):
        # 🧩 Кадр — рядок. Поворот і посилення тут лише шкодять: детектор
        # орієнтації на кропі «21» бачить шум і пропонує 180°, а гард тоді
        # читає ще й перевернутий кроп; CLAHE на маленькому кропі роздуває папір.
        args.force_orient, args.enhance, args.orient_check = 0, "none", False
        if getattr(args, "segment_only", False):
            print("[htr-run] ✖ --whole-line без сегментації — сегментатору тут нічого різати",
                  flush=True)
            emit(prog, "done", pages=0, skipped=0, failed=0, error="whole-line + segment-only")
            return 2
    if KRAKEN_PIN_VERSION not in SUPPORTED_KRAKEN and not args.allow_any_kraken:
        print(f"[htr-run] ✖ kraken {KRAKEN_PIN_VERSION}: раннер і його патчі звірено "
              f"лише на {', '.join(SUPPORTED_KRAKEN)} — на іншій версії рядки "
              f"могли б нарізатись інакше без жодної помилки. Оновити середовище "
              f"рушіїв на місці: `nysh htr install`", flush=True)
        return 2
    engine = detect_engine(args.model)
    # 🔢 Правило — на кожну справу з її аргументів: у черзі (`run_queue`) справи йдуть в одному
    # процесі, і значення, яке дочитування попередньої справи взяло з її мети, інакше перейшло б
    # на наступну (рецензія 09.12: свіжа справа після старого прогону читалась без правила).
    NARROW_WIDEN[0] = max(0.0, float(getattr(args, "narrow_widen", NARROW_WIDEN[0]) or 0.0))
    # 🔢 Розширення вузьких рядків живе в `_line_crops`, тобто лише на шляху Писаря й PP-основи.
    # kraken-основа ріже рядки сама, `--whole-line` рядків не має: там правило не діє, і мета
    # не має казати, що діяло.
    if engine not in ("parseq", "ppocr") or getattr(args, "whole_line", False):
        NARROW_WIDEN[0] = 0.0
    # 📏 Поле трену — так само на кожну справу. Діє на PP-основу й на PP-голоси Писаря.
    PP_TRAIN_WIDTH[0] = max(0, int(getattr(args, "pp_train_width", PP_TRAIN_WIDTH[0]) or 0))
    if engine not in ("parseq", "ppocr"):
        PP_TRAIN_WIDTH[0] = 0
    # ⬆ Запас угору — так само на кожну справу: дочитування бере його зі своєї мети. Діє лише
    # в `ocr_page_pp` (PP-основа); з іншою основою мета не має казати, що діяв: за нею ріже
    # нарізка трену.
    PP_LINE_LIFT[0] = max(0.0, float(getattr(args, "pp_line_lift", PP_LINE_LIFT[0]) or 0.0))
    if engine != "ppocr":
        PP_LINE_LIFT[0] = 0.0
    # ↔ Боковий запас — так само на кожну справу; за моделлю, якщо не сказано явно.
    PP_SIDE_PAD[0] = pp_side_pad(args.model, getattr(args, "pp_side_pad", None))
    if engine != "ppocr" or getattr(args, "whole_line", False):
        PP_SIDE_PAD[0] = 0.0
    PP_RAW_CROPS[0] = engine == "ppocr" and pp_raw_crops(args.model)
    if PP_SIDE_PAD[0]:
        print(f"[htr-run] ↔ кропи з боковим запасом {PP_SIDE_PAD[0]:g} висоти рядка", flush=True)
    script = args.script if args.script != "auto" else model_script(args.model, engine)
    if args.min_conf is None:
        args.min_conf = DEF_MIN_CONF_PARSEQ if engine == "parseq" else DEF_MIN_CONF
    if args.sure_conf is None:
        args.sure_conf = DEF_SURE_CONF_PARSEQ if engine == "parseq" else DEF_SURE_CONF
    if not guard_ok(out_dir, engine, args.model, args.force):
        return 2

    import torch
    globals()["SEG_DEVICE_PROVEN"] = proven_devices(str(getattr(torch, "__version__", "")))
    try:
        device, why = resolve_device(args.device, cuda_ok=torch.cuda.is_available(),
                                     cuda_backend=device_backend("cuda"),
                                     mps_ok=mps_available(torch))
        if device_backend(device) == "rocm" and not rocm_available(torch):
            device, why = "cpu", "ROCm: проба ядра не пройшла — падаю на cpu"
    except ValueError as exc:
        print(f"[htr-run] ✖ {exc}", flush=True)
        emit(prog, "done", pages=0, skipped=0, failed=0, error=str(exc))
        return 2
    if why:
        print(f"[htr-run] {why}", flush=True)

    shard_k, shard_n = parse_shard(args.shard)
    claim_mode = bool(args.claim) and shard_n > 1
    if args.segment_only:
        why = segment_only_refusal(args, claim_mode)
        if why:
            print(f"[seg-only] ✖ {why}", flush=True)
            emit(prog, "done", pages=0, skipped=0, failed=0, error=why)
            return 2
        SEGMENT_ONLY[0] = True
    try:
        pages_all = select_pages(case_dir, args.pages, args.limit, shard_k, shard_n,
                                 claim=claim_mode)
    except StemCollision as exc:
        print(f"[htr-run] 🔴 {exc}", flush=True)
        emit(prog, "done", pages=0, skipped=0, failed=0, error=str(exc))
        return 2
    if claim_mode:
        freed = release_orphan_claims(out_dir)
        busy = len(held_by_live_stranger(out_dir))
        print(f"[htr-run] 🧲 клейми: динамічний розподіл, знято сирітських {freed}, "
              f"зайнято живими сусідами {busy}", flush=True)
    if not pages_all:
        print("[htr-run] у теці немає сторінок jpg/jpeg/png", flush=True)
        emit(prog, "done", pages=0, skipped=0, failed=0, error="немає сторінок")
        return 1

    meta_path = out_dir / (f"_htr_meta.part{shard_k + 1}.json" if shard_n > 1
                           else "_htr_meta.json")
    meta: dict = {"version": 1, "case_dir": str(case_dir).replace("\\", "/"),
                  # 🔴 Шифра справи, а не лише шлях. `case_dir` у хмарі вказує на
                  # теку орендованого боксу (`/tmp/htrcase/pages_dl`), якої на
                  # домашній машині не існує — і 66 зі 189 прогонів через це
                  # не зводились до жодної справи, тобто третина декоду проєкту
                  # була «нічия». Записуємо ключ тут, поки справа ще відома.
                  "case_key": resolve_case_key(case_dir, out_dir.name,
                                               args.case_key),
                  # 🔴 Скільки кадрів мала справа — знаменник, а не лічильник
                  # зробленого. Без нього гортач не може довести відповідність
                  # «кадр → сторінка PDF» для часткового прогону (обірваного,
                  # точкового, шардованого з утратою сторінки): доказ будується
                  # на щільності 1..N, а прочитаних кадрів менше за сторінки в
                  # PDF. Через це аркуш не показувався навіть тоді, коли PDF
                  # справи лежить поруч. Рахуємо до --pages/--limit/--shard.
                  "frames_total": len(sorted(
                      p for p in case_dir.iterdir()
                      if p.is_file() and p.suffix.lower() in FRAME_EXT)),
                  "model": Path(args.model).name, "device": device,
                  # рушій і письмо — щоб пошук/консоль могли сказати, чим
                  # прочитана сторінка, коли на одну справу є кілька прогонів
                  "engine": _META_ENGINE.get(engine, engine), "script": script,
                  # прогін із піднятим контрастом — окремий артефакт; без цього
                  # поля неможливо сказати, чому в двох теках різний декод
                  "enhance": args.enhance,
                  # висота сегментації — теж інше читання: великий почерк із
                  # рідною висотою рветься на шматки по 3–5 літер. Хмара за
                  # цим полем не везе старий текст у перечитування з іншою
                  # висотою (`cloud.go`); 0 — рідна
                  "seg_height": int(getattr(args, "seg_height", 0) or 0),
                  # 🎙 розмір батча kraken-голосу — теж артефакт: батч >1 дає
                  # ~1% інших символів у теці голосу (див. kraken_decode_crops),
                  # і без цього поля два прогони Дяка по одній справі були б
                  # непорівнянними мовчки
                  "voice_batch": max(1, int(args.voice_batch)),
                  # точність Писаря — з тієї ж причини: fp16 дає інший текст
                  # на частці рядків (див. `pysar_fp16_wanted`)
                  "pysar_fp16": (engine == "parseq"
                                 and pysar_fp16_wanted(args.pysar_fp16, device)[0]),
                  # точність PP-голосів/основи — та сама причина: fp16 з кошиками
                  # змінює ~7 % символів PP-тексту (див. `PP_PRECISION`)
                  "pp_fp16": pp_fp16_wanted(args.pp_precision, device)[0],
                  "pp_bucket": (max(0, int(args.pp_bucket))
                                if pp_fp16_wanted(args.pp_precision, device)[0] else 0),
                  # стеля рядків у пачці: з полем трену міняє знак-два на сотні рядків,
                  # без нього — помітно більше (ішью #60)
                  "pp_batch": max(1, int(args.pp_batch)),
                  # 🧵 те саме міркування, що й з контрастом: злиття міняє самі
                  # рядки, тож два прогони однією моделлю по одній справі дадуть
                  # різний текст і різну їх кількість. Без запису в меті
                  # порівняти дві теки означало б гадати, чим вони різні.
                  "merge_split_lines": ({"gap": args.merge_gap,
                                         "vtol": args.merge_vtol,
                                         "aspect": args.merge_max_aspect}
                                        if args.merge_split_lines else None),
                  # 🔢 кроп вузьких рядків міняє текст цифрових граф — та сама причина
                  "narrow_widen": NARROW_WIDEN[0] or None,
                  # ⬆ запас угору — геометрія кропа; ключ є завжди (None — без запасу), бо
                  # нарізка трену (`train.cut.run_lift`) без нього бере 0 і попереджає про Регента
                  "pp_line_lift": PP_LINE_LIFT[0] or None,
                  # ↔ боковий запас і напрямок — теж геометрія кропа й порядок літер тексту
                  "pp_side_pad": PP_SIDE_PAD[0] or None,
                  "pp_bidi": (pp_bidi(args.model) if engine == "ppocr" else "") or None,
                  "pp_raw_crops": PP_RAW_CROPS[0] or None,
                  # 📏 поле трену міняє текст PP-моделей прогону, основної й голосів
                  "pp_train_width": PP_TRAIN_WIDTH[0] or None,
                  "started": datetime.now().isoformat(timespec="seconds"),
                  "done": False, "failed": [], "pages": {}}
    old_meta: dict = {}
    if meta_path.exists():
        try:
            old_meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if not isinstance(old_meta, dict):
                raise json.JSONDecodeError("мета не словник", "", 0)
            if shard_n > 1:
                # парт шарду: дописане після прогону переносить `merge_meta`
                meta["pages"] = old_meta.get("pages") or {}
                meta["failed"] = old_meta.get("failed") or []
                meta["started"] = old_meta.get("started") or meta["started"]
            else:
                resume_single_meta(meta, old_meta)
        except (json.JSONDecodeError, OSError):
            old_meta = {}
    # 🔢 Дочитування прогону — з тим самим правилом кропів вузьких рядків, з яким його почато.
    # Інакше сторінки однієї теки різали б цифрові графи по-різному, а мета казала б одне на
    # всіх. Прогін до правила (поля немає) дочитується без нього.
    resumed: dict = old_meta
    if not old_meta.get("pages") and shard_n > 1 and (out_dir / "_htr_meta.json").is_file():
        # свіжий парт шарду: прогін міг бути почато раніше без шардів
        try:
            resumed = json.loads((out_dir / "_htr_meta.json").read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            resumed = {}
    if isinstance(resumed, dict) and resumed.get("pages"):
        was = float(resumed.get("narrow_widen") or 0.0)
        if was != float(NARROW_WIDEN[0] or 0.0):
            print(f"[htr-run] 🔢 прогін почато з кропом вузьких рядків {was or 'вимкнено'} — "
                  f"так і дочитую (запитано {NARROW_WIDEN[0] or 'вимкнено'})", flush=True)
            NARROW_WIDEN[0] = was
            meta["narrow_widen"] = was or None
        # 📏 поле трену — так само; прогін до правила дочитується без поля, а початий зі справжнім
        # полем (`pp_min_width`, Меламед до цього правила) — з полем тієї самої ширини: текст той самий
        was_w = int(resumed.get("pp_train_width") or resumed.get("pp_min_width") or 0)
        if was_w != PP_TRAIN_WIDTH[0]:
            print(f"[htr-run] 📏 прогін почато з полем трену {was_w or 'вимкнено'} — "
                  f"так і дочитую (запитано {PP_TRAIN_WIDTH[0] or 'вимкнено'})", flush=True)
            PP_TRAIN_WIDTH[0] = was_w
            meta["pp_train_width"] = was_w or None
        # ⬆ запас — так само; прогін без поля (до 17.12.2026) дочитується з тим, що запитано:
        # тоді запас вмикала лише маска моделі, тобто той самий, з яким його почато
        if "pp_line_lift" in resumed:
            was_lift = float(resumed.get("pp_line_lift") or 0.0)
            if was_lift != float(PP_LINE_LIFT[0] or 0.0):
                print(f"[htr-run] ⬆ прогін почато із запасом угору {was_lift or 'без запасу'} — "
                      f"так і дочитую (запитано {PP_LINE_LIFT[0] or 'без запасу'})", flush=True)
                PP_LINE_LIFT[0] = was_lift
                meta["pp_line_lift"] = was_lift or None
        # ↔ боковий запас — так само; прогін без поля почато до правила, без запасу
        was_pad = float(resumed.get("pp_side_pad") or 0.0)
        if was_pad != float(PP_SIDE_PAD[0] or 0.0):
            print(f"[htr-run] ↔ прогін почато з боковим запасом {was_pad or 'вимкнено'} — "
                  f"так і дочитую (запитано {PP_SIDE_PAD[0] or 'вимкнено'})", flush=True)
            PP_SIDE_PAD[0] = was_pad
            meta["pp_side_pad"] = was_pad or None
    # resume дивиться ширше за власний парт: сторінку міг зробити прогін до
    # шардингу або воркер з іншою розкладкою k/n
    already = known_pages(out_dir) if shard_n > 1 else set(meta["pages"])
    # ⚠ білий список, а не «усе, крім pages»: поле, якого тут немає, тихо
    # зникає при шардингу — бо зведення бере шапку з part-файла. Саме так
    # одного разу вже загубились плівки FS у реєстрі опису. `frames_total`
    # мусить бути тут: без нього гортач на шардованому прогоні втрачав
    # знаменник і відмовлявся показувати аркуш.
    meta_base = {k: v for k, v in meta.items()
                 if k in ("version", "case_dir", "case_key", "frames_total",
                          "model", "device", "engine", "script", "enhance",
                          "voice_batch", "merge_split_lines", "pp_fp16", "pp_bucket", "pp_batch",
                          "pp_side_pad", "pp_bidi", "pp_raw_crops", "pp_train_width",
                          "narrow_widen", "pp_line_lift")}
    saves = 0
    # стан гарда переживає рестарт: без цього кожен запуск (×N шардів) починав
    # 15 очних ставок наново — на 5 рестартах це дало 60% гардованих сторінок
    # замість 6%. Ініціалізуємо до save_meta, який його серіалізує.
    guard_state = {"checks": 0, "flips": 0, "conf_sum": 0.0, "conf_n": 0}
    # спільний на всі шарди (одна справа = один писар): без нього кожен шард вів
    # власну розвідку, тобто 15×N очних ставок замість 15, а знайдений одним
    # шардом фліп не вмикав посилений режим в інших
    guard_shared = (out_dir / "_guard.json") if shard_n > 1 else None
    guard_pushed: dict = {}
    if guard_shared is not None:
        sync_guard(guard_shared, guard_state, guard_pushed)
    else:
        # саме з old_meta, а не з meta: у `meta` вище переносяться лише pages/
        # failed/started, тож `meta["guard"]` на старті порожній завжди (на цьому
        # персист і не спрацював з першого разу)
        og = old_meta.get("guard")
        if isinstance(og, dict):
            for k in guard_state:
                if isinstance(og.get(k), int | float):
                    guard_state[k] = og[k]
    old_guard = guard_state["checks"] > 0

    def save_meta(force: bool = False) -> None:
        nonlocal saves
        meta["updated"] = datetime.now().isoformat(timespec="seconds")
        meta["guard"] = dict(guard_state)   # щоб resume не починав розвідку заново
        atomic_write(meta_path, json.dumps(meta, ensure_ascii=False, indent=1) + "\n")
        saves += 1
        # спільну мету (її читає в'ювер) зводимо рідше — вона важча за парт
        if shard_n > 1 and (force or saves % 5 == 0):
            merge_meta(out_dir, meta_base)

    meta["run_config"] = run_config(args, device, shard_n)
    n = len(pages_all)
    shard_note = f" · шард {shard_k + 1}/{shard_n}" if shard_n > 1 else ""
    script_note = {"latin": "латинка", "cyrillic": "кирилиця", "hebrew": "іврит",
                   "mixed": "мішане", "unknown": "письмо ?"}.get(script, script)
    print(f"[htr-run] {n} стор. · device={device} · рушій={engine} "
          f"({script_note}) · модель={Path(args.model).name}{shard_note}", flush=True)
    # Приймач до ліміту потоків: без цього рядка не видно, чи шард поділив
    # машину, чи забрав її всю — а на око це видно лише як «повільно».
    if _SELF_LIMITED_TO is not None:
        print(f"[htr-run] потоків собі: {_SELF_LIMITED_TO} · ядер "
              f"{usable_cores()} із {os.cpu_count()} видимих", flush=True)
    else:
        print(f"[htr-run] потоків: {os.environ.get('OMP_NUM_THREADS')} "
              f"(задано запускачем)", flush=True)
    if engine == "parseq" and args.sure_conf <= 0 and args.orient_check \
            and args.force_orient < 0:
        # друкуємо лише коли детектори справді працюють — інакше рядок описував
        # би неіснуючу поведінку, а мовчазна неточність у лозі коштує дорожче
        # за відсутній рядок: саме за ним годину шукали, чому сторінки крутить
        print("[htr-run] 180°-гард за conf вимкнено (PARSeq: conf не корелює з "
              "правильністю) — орієнтацію вирішують детектор профілю і CNN",
              flush=True)
    t0 = time.time()
    warm = cache is not None and bool(cache.get("patched"))
    if not warm:
        sigmas = install_sato_sigmas(args.sato_sigmas)
        if sigmas:
            print(f"[htr-run] sato sigmas={list(sigmas)} (рідні kraken — 1,3,5,7,9)",
                  flush=True)
        if args.gpu_sato:
            # ставиться поверх звуження sigmas — той самий патч skimage.filters.sato,
            # але згортки рахує torch на пристрої прогону. Вихід звірено з
            # skimage до float32-епсилону (`nyshporka.htr.patches.gpu_sato_verify`),
            # тож полігони не змінюються.
            #
            # 🔴 Без карти патч теж ставиться — на процесор. Доти умова була
            # `device.startswith("cuda")`, і машина без NVIDIA (Mac, ноутбук,
            # CPU-образ Docker) рахувала найдорожчий крок сторінки повільним
            # шляхом skimage, хоча та сама математика на torch швидша й там.
            # Замір 17.11.2026, Apple M5 Pro, кадр 1800×2800, sigmas (1,3),
            # mode=constant (як кличе kraken): skimage 1.79 с; torch на 1 потоці
            # 1.06 с (×1.7), на 4 — 0.53 с (×3.4); max|Δ| 1.5e-07 при діапазоні 0.40.
            # Виграш є й на одному потоці, тож шард із урізаними потоками не програє.
            sys.path.insert(0, str(_PATCHES_DIR))
            from gpu_sato import install_gpu_sato
            used = install_gpu_sato(sigmas or (1, 3, 5, 7, 9), device=device)
            where = "GPU" if device.startswith("cuda") else device
            print(f"[htr-run] sato через torch НА {where}, sigmas={list(used)}", flush=True)
        elif not args.gpu_sato:
            # вимкнення прискорення має бути гучним: різниця ×2 у часі сторінки, і
            # найдешевший спосіб її діагностувати — побачити причину в шапці логу
            print("[htr-run] ⚠ sato НА CPU (--no-gpu-sato) — сторінка коштує вдвічі",
                  flush=True)
        sys.path.insert(0, str(_PATCHES_DIR))
        import seg_ceiling
        seg_ceiling.install(args.max_endpoints)
        seg_ceiling.set_precise(bool(args.ceiling_retry_precise))
        if args.ceiling_retry_precise:
            print("[seg-ceiling] перепуск і за входом у фільтр kraken, не лише за рядками",
                  flush=True)
        if args.ceiling_retry and args.ceiling_retry > args.max_endpoints:
            print(f"[seg-ceiling] сторінку, що впреться у стелю, перепускаю з "
                  f"{args.ceiling_retry // 2} рядками", flush=True)
        if args.fast_geom:
            sys.path.insert(0, str(_PATCHES_DIR))
            from fast_geom import install as install_fast_geom
            install_fast_geom(verbose=True)
        else:
            print("[htr-run] ⚠ геометрія kraken без прискорення (--no-fast-geom)",
                  flush=True)
        if args.fast_order:
            # 🔴 Щільна таблиця на 800 рядків — ~340 с сторінки в `_reading_order`
            # (ДАКрО ф.60 спр.32, 30.09.2026): кубічний перебір на чистому Python.
            sys.path.insert(0, str(_PATCHES_DIR))
            from fast_order import install as install_fast_order
            install_fast_order(verbose=True)
        else:
            print("[htr-run] ⚠ порядок читання kraken без прискорення (--no-fast-order)",
                  flush=True)
        if args.fast_clahe and device_backend(device) == "cuda":
            # CLAHE вицвілих сторінок: інтерполяція на карті (01.10.2026: 15 %
            # часу шарда на блідих справах; результат до біта той самий)
            sys.path.insert(0, str(_PATCHES_DIR))
            from fast_clahe import install as install_fast_clahe
            install_fast_clahe(device, verbose=True)
        if args.fast_seam:
            # Шви рядків пакетом на сторінку: цикл по стовпчиках один на всі
            # рядки замість одного на кожен (01.10.2026: ×4 на шві, 4–15%
            # усього `vec_lines`; контури ті самі до пікселя).
            sys.path.insert(0, str(_PATCHES_DIR))
            from fast_seam import install as install_fast_seam
            install_fast_seam(verbose=True)
        else:
            print("[htr-run] ⚠ шви рядків kraken без прискорення (--no-fast-seam)",
                  flush=True)
        if args.seg_resize:
            # ⚠ ДО `install_gpu_lock` нижче: лок обгортає те, що лежить у
            # `blla.compute_segmentation_map` на момент установки, і патч мусить
            # опинитись ПІД локом, а не над ним.
            sys.path.insert(0, str(_PATCHES_DIR))
            from seg_resize import install as install_seg_resize
            install_seg_resize(verbose=True)
        if cache is not None:
            cache["patched"] = True
    sys.path.insert(0, str(_PATCHES_DIR))
    import seg_ceiling
    if warm:
        # стеля рядків — своя в кожної справи (сусід міг підняти її на попередній)
        seg_ceiling.set_ceiling(args.max_endpoints)
    from kraken.kraken import SEGMENTATION_DEFAULT_MODEL
    half = False
    if engine == "parseq":
        half, why = pysar_fp16_wanted(args.pysar_fp16, device)
        if not warm:
            print(f"[htr-run] Писар у {'fp16' if half else 'fp32'} ({why})", flush=True)
    if args.segment_only:
        # сегментатор не тримає в карті жодної моделі розпізнавання — у цьому
        # й весь сенс: спокій процесу = контекст CUDA + мережа сегментації
        args.models, args.beam = "", 1
        rec_model = None
    else:
        rec_model = _cached(cache, ("rec", args.model, device, half),
                            lambda: load_recognizer(args.model, engine, device, half,
                                                    pp_vram_mb=args.pp_vram_mb))
    globals()["VOICE_BATCH"] = max(1, int(args.voice_batch))
    globals()["PP_BATCH"] = max(1, int(args.pp_batch))
    globals()["PP_FUSE"] = bool(args.pp_fuse)
    globals()["PP_PRECISION"] = str(args.pp_precision)
    globals()["PP_BUCKET"] = max(0, int(args.pp_bucket))
    if engine == "ppocr" and not warm:
        print(f"[htr-run] PP-OCRv6: кропи пачками до {PP_BATCH} рядків у межах бюджету "
              f"VRAM, за шириною, без процесів-нарізувачів", flush=True)
    # ── ансамбль і beam: додаткові виходи з однієї сегментації ───────────────
    # 🤝 Голос може бути іншого рушія, ніж основна модель: `.mlmodel` (Дяк,
    # Скриба) декодується з тих самих кропів через `kraken_decode_crops`. Це не
    # дрібниця розширення — саме різнорушійний голос і купує найбільше:
    # заміряно, що Дяк на готових кропах коштує 1.4 с/стор проти 10.0 с
    # окремим прогоном, а знаходить те, чого PARSeq не бачить принципово
    # (PRODUCTION.json: 6 сканів із 62, яких не дав жоден Писар).
    side_dirs: dict[str, Path] = {}
    # письмо побічної теки — за вагами голосу, а не за прогоном: Скриба поруч
    # із Писарем інакше лягає в реєстр кирилицею, і латинський свіп її не бачить
    side_scripts: dict[str, str] = {}
    extra_recs: list = []
    # PP-основа (Регент, Скриба PPv4) — лише голоси: beam є тільки в PARSeq
    if (engine == "parseq" and (args.models.strip() or args.beam > 1)) or (
            engine == "ppocr" and args.models.strip()):
        for spec in [s.strip() for s in args.models.split(",") if s.strip()]:
            mdir = Path(__file__).resolve().parents[1] / "data" / "spotter" / "models"
            p = Path(spec)
            if not p.is_file():
                # ім'я без розширення: пробуємо обидва рушії, .pt першим
                for cand in (mdir / spec, mdir / f"{spec}.pt", mdir / f"{spec}.mlmodel",
                             mdir / f"{spec}.safetensors"):
                    if cand.is_file():
                        p = cand
                        break
            if not p.is_file():
                raise SystemExit(f"[htr-run] нема моделі: {spec}")
            vengine = detect_engine(str(p))
            if engine == "ppocr" and vengine == "parseq":
                # PP-гілка не тримає тензорів PARSeq і не знає пристрою для
                # нього; голос мовчки випав би — тож відмова вголос
                raise SystemExit(f"[htr-run] голос {p.name} (PARSeq) за PP-основою "
                                 f"не підтримано: лише PP-OCRv6 і kraken-голоси")
            tag = (p.stem.replace("pysar_cyr_", "").replace("diak_cyr_", "diak_")
                   .replace("skryba_f792_", "skryba_"))
            if vengine == "kraken":
                extra_recs.append((tag, "kraken", _cached(
                    cache, ("voice", str(p), device),
                    lambda p=p: load_kraken_voice(str(p), device))))
            elif vengine == "ppocr":
                extra_recs.append((tag, "ppocr", _cached(
                    cache, ("pp", str(p), device),
                    lambda p=p: load_pp(str(p), device, vram_mb=args.pp_vram_mb))))
            else:
                extra_recs.append((tag, "parseq", _cached(
                    cache, ("rec", str(p), device, half),
                    lambda p=p: load_recognizer(str(p), "parseq", device, half))))
            side_dirs[tag] = out_dir.parent / f"{out_dir.name}-{tag}"
            side_scripts[tag] = model_script(str(p), vengine)
        if engine == "parseq" and args.beam > 1:
            side_dirs[f"beam{args.beam}"] = out_dir.parent / f"{out_dir.name}-beam{args.beam}"
        for d in side_dirs.values():
            d.mkdir(parents=True, exist_ok=True)
        rec_model = (rec_model, extra_recs, args.beam)
        voices = ", ".join(f"{t} [{e}]" for t, e, _ in extra_recs) or "—"
        print(f"[htr-run] додаткові виходи з тієї самої сегментації: {voices}"
              f"{f' + beam{args.beam}' if args.beam > 1 else ''} → "
              f"{', '.join(d.name for d in side_dirs.values())}", flush=True)
        if any(e == "ppocr" for _, e, _ in extra_recs):
            budget = next(e[2] for _, k, e in extra_recs if k == "ppocr")
            print(f"[htr-run] 🤝 PP-голос: пачки до {PP_BATCH} рядків · бюджет "
                  f"{budget * PP_MB_PER_KPX / 1000:.0f} МБ VRAM · за шириною, "
                  f"без процесів-нарізувачів", flush=True)
        if any(e == "kraken" for _, e, _ in extra_recs):
            print(f"[htr-run] 🤝 kraken-голос: pad={KRAKEN_VOICE_PAD}, батч="
                  f"{VOICE_BATCH}"
                  f"{' (тотожно окремому прогону)' if VOICE_BATCH <= 1 else ' (удвічі дешевше, CER ~0.8% проти окремого прогону)'}",
                  flush=True)
    elif args.models.strip():
        # мовчазне ігнорування тут коштувало б цілого прогону: людина чекає на
        # другий голос, а на диску його немає
        print(f"[htr-run] ⚠ --models проігноровано: ансамбль реалізований у "
              f"PARSeq-гілці, а основна модель цього прогону — {engine}",
              flush=True)
    # ── бланк поклітинно: голос <out>-cells тією самою основною моделлю ─────
    # Кропи клітинок дає сітка друкованого бланка (`form_cells`), а не
    # сегментація: на бланку kraken рве й губить рукописні значення. Модель та
    # сама, що читає сторінку, — без другого завантаження.
    cells_dir: Path | None = None
    cells_decode = None
    CR = None
    cells_ahead = None
    cells_pending: dict[str, tuple[int, Any]] = {}

    def cells_open() -> None:
        """Увімкнути голос клітинок — на старті справи або посеред неї (`CELLS_ON`)."""
        nonlocal cells_dir, cells_decode, CR, cells_ahead
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import cells_read
        CR = cells_read
        cells_dir = out_dir.parent / f"{out_dir.name}-{CR.VOICE_TAG}"
        cells_dir.mkdir(parents=True, exist_ok=True)
        # ⏩ Сітку, чорнило й кропи рахує фоновий потік, поки карта читає сторінку:
        # послідовно після сторінки це коштувало 4–5 с процесора на розворот, і карта
        # стояла (ДАВО Р-6129-24-5, 06.11.2026). Після сторінки лишається прочитати
        # записані клітинки. Кут береться припущенням (`--force-orient` або 0); якщо
        # сторінку повернуто інакше, підготовка переробляється вже з її кутом.
        from concurrent.futures import ThreadPoolExecutor
        cells_ahead = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cells")
        base_rec = (rec_model[0] if isinstance(rec_model, tuple) and len(rec_model) == 3
                    and isinstance(rec_model[1], list) else rec_model)
        this = sys.modules[__name__]
        cells_decode = lambda crops, _r=base_rec: CR._decode(  # noqa: E731
            _r, engine, crops, device, args.batch, this)
        print(f"[htr-run] 📋 бланк поклітинно → {cells_dir.name}", flush=True)

    if args.form_cells:
        cells_open()

    def cells_prepare(src: Path, orient: int):
        """Процесорна половина клітинок: кадр → сітка → записані кропи (або `None`)."""
        with Image.open(src) as raw:
            im = rotated(raw.convert("RGB"), orient)
        return CR.prepare_page(im)

    #: Кадри, яких на диску вже немає (порожня заглушка прочитаної частини справи):
    #: клітинки їм не прочитати, і вдавати збій сторінки не можна.
    cells_no_frame: set[str] = set()

    def cells_wanted_now() -> bool:
        """Увімкнути клітинки, якщо про це щойно попросили (`CELLS_ON`)."""
        if cells_dir is None and not args.whole_line and (out_dir / CELLS_ON).is_file():
            print("[htr-run] 📋 клітинки ввімкнено на ходу", flush=True)
            cells_open()
        return cells_dir is not None

    def form_check(final: bool = False) -> None:
        """Упізнати бланк за прочитаним; у режимі `auto` — одразу ввімкнути клітинки."""
        if cells_dir is not None or not args.form_watch or args.whole_line:
            return
        auto = args.form_watch == "auto"
        got = form_hint(out_dir, final=final, auto=auto)
        if got is not None:
            print(f"[htr-run] 📋 друковані бланки актів на {got['hits']} з {got['looked']} "
                  f"сторінок, а клітинки не читаються"
                  + (" — вмикаю їх" if auto else ""), flush=True)

    def cells_start(src: Path) -> None:
        if cells_ahead is None:
            return
        guess = max(0, int(args.force_orient))
        # підготовка сторінки, що впала до клітинок, лишилась би в пам'яті до кінця справи
        cells_pending.clear()
        cells_pending[src.stem] = (guess, cells_ahead.submit(cells_prepare, src, guess))

    def cells_pass(src: Path, orient: int) -> int:
        """Клітинки сторінки в голос `-cells`. Збій клітинок сторінки не валить:
        він лягає позначкою `.cellsfail` і в мету голосу."""
        if not src.stat().st_size:
            cells_no_frame.add(src.name)
            return 0
        guess, fut = cells_pending.pop(src.stem, (None, None))
        try:
            prep = fut.result() if fut is not None and guess == orient else \
                cells_prepare(src, orient)
            return CR.write_page(cells_dir, src.stem, CR.finish_page(prep, cells_decode),
                                 orient=orient)
        except Exception as exc:
            CR.write_failed(cells_dir, src.stem, f"{type(exc).__name__}: {exc}")
            print(f"[htr-run] ⚠ {src.name}: клітинки не прочитались ({type(exc).__name__}: "
                  f"{exc})", flush=True)
            return 0

    def cells_page(src: Path, orient: int) -> int | None:
        """`cells_pass` під клеймом сторінки; `None` — її вже взяв сусід або прочитано.

        🔴 Клейм знімається одразу: процес шарда живе всю чергу, а бокс вважає справу
        зайнятою, доки в ній є клейм живого процесу без готової сторінки."""
        stem = src.stem
        if claim_mode and not claim_page(out_dir, f"{stem}.cells", args.shard):
            return None
        try:
            return None if cells_page_done(cells_dir, stem) else cells_pass(src, orient)
        finally:
            if claim_mode:
                (out_dir / CLAIMS_DIR / f"{stem}.cells.claim").unlink(missing_ok=True)

    # ── ↕ письмо боком: голос <out>-vert тією самою основною моделлю ─────────
    # Сегментація рівної сторінки таких рядків не дає зовсім, тож потрібен власний
    # прохід по повернутій: інша нарізка, інші рамки, рядки з основними не вирівняні.
    vert_dir: Path | None = None
    if args.vertical and (args.whole_line or SEGMENT_ONLY[0]):
        if args.whole_line:
            print("[htr-run] ⚠ --vertical проігноровано: кадр — уже рядок (--whole-line)",
                  flush=True)
    elif args.vertical:
        vert_dir = out_dir.parent / f"{out_dir.name}-{VERT_TAG}"
        vert_dir.mkdir(parents=True, exist_ok=True)
        print(f"[htr-run] ↕ письмо боком → {vert_dir.name}", flush=True)

    def vert_pass(src: Path, orient: int) -> int:
        base_rec = (rec_model[0] if isinstance(rec_model, tuple) and len(rec_model) == 3
                    and isinstance(rec_model[1], list) else rec_model)
        try:
            res = call_with_oom_retry(
                lambda: process_page(src, segmenter, base_rec, device, args.min_conf,
                                     args.min_chars, args.sure_conf, None, None, 0, engine,
                                     args.batch, vertical_orient(orient), args.enhance),
                device)
            return write_vert_page(vert_dir, src.stem, vertical_lines(res))
        except Exception as exc:
            write_vert_failed(vert_dir, src.stem, f"{type(exc).__name__}: {exc}")
            print(f"[htr-run] ⚠ {src.name}: письмо боком не прочиталось "
                  f"({type(exc).__name__}: {exc})", flush=True)
            return 0

    def vert_page(src: Path, orient: int) -> int | None:
        """`vert_pass` під клеймом сторінки; `None` — читає сусід, прочитано або кадру немає."""
        stem = src.stem
        if not src.stat().st_size:
            cells_no_frame.add(src.name)
            return None
        if claim_mode and not claim_page(out_dir, f"{stem}.{VERT_TAG}", args.shard):
            return None
        try:
            return None if vert_page_done(vert_dir, stem) else vert_pass(src, orient)
        finally:
            if claim_mode:
                (out_dir / CLAIMS_DIR / f"{stem}.{VERT_TAG}.claim").unlink(missing_ok=True)

    # ── сегментер: спільний для обох рушіїв, з кешем і ледачою моделлю ───────
    seg_cache = None
    if args.seg_cache:
        # 🔴 Корінь кешу — від виходу, не від `__file__`. Доки раннер лежав у
        # `scripts/` дослідницького репо, `parents[1]` випадково збігався з
        # коренем даних; після переїзду в пакет та сама формула поклала б кеш
        # у дерево коду (`…/site-packages/nyshporka/data/derived/htr_seg`) —
        # без жодної помилки, просто повз workspace. Помітити це можна лише за
        # тим, що влучань завжди 0%, тобто по нічному прогону, який коштував
        # удвічі більше, ніж мав.
        # Явний `--seg-cache-dir` лишається головним каналом: його ставить
        # викликач, який знає workspace.
        seg_cache = (Path(args.seg_cache_dir) if args.seg_cache_dir.strip()
                     else seg_cache_dir_for(case_dir, workspace_root(out_dir, case_dir)))
    merge_cfg = ({"gap": args.merge_gap, "vtol": args.merge_vtol,
                  "aspect": args.merge_max_aspect}
                 if args.merge_split_lines else None)
    segmenter = Segmenter(
        SEGMENTATION_DEFAULT_MODEL, device, seg_height=args.seg_height,
        cache_dir=seg_cache,
        key={"sato": args.sato_sigmas, "kraken": SEG_KRAKEN,
             "max_endpoints": args.max_endpoints},
        merge=merge_cfg, autocast=args.seg_autocast, max_mpx=args.seg_max_mpx)
    if getattr(args, "whole_line", False):
        segmenter = WholeLineSegmenter()
        print("[htr-run] 🧩 готові рядки: кадр читається цілим, без сегментації", flush=True)
    elif cache is not None and cache.get("seg_model") is not None:
        # модель сегментації — та сама на всю чергу; тека кешу — своя в справи
        segmenter._model = cache["seg_model"]
    if merge_cfg:
        print(f"[htr-run] 🧵 злиття розсічених baseline увімкнено "
              f"(зазор ≤{args.merge_gap}×висоти, вертикаль ≤{args.merge_vtol}×) "
              f"— у кеш сегментації не пишеться", flush=True)
    if seg_cache is not None:
        have = len(list(seg_cache.glob("*.seg.json.gz"))) if seg_cache.is_dir() else 0
        print(f"[htr-run] 💾 кеш сегментації: {seg_cache} ({have} кадрів готово)",
              flush=True)
    # 🔴 Лок GPU-фази ставиться САМ, коли шардів більше одного на одній карті.
    # Тут стояло лише попередження, а попередження не запобіжник: воно тоне в
    # лозі, і кожен, хто запускає шарди руками, іде без лока. Хмарний раннер
    # передає його завжди — тобто бойовий шлях і ручний розходяться саме там,
    # де ручний найлегше зіпсувати.
    #
    # ⚠ Лок купує НЕ швидкість, а піки VRAM: замір 05.09.2026 (2 шарди, 8
    # густих сторінок, повтори) дав 21.8 с/стор із локом і 21.9 без — різниці
    # немає. Сенс у тому, що без нього піки forward'ів збігаються, і флот
    # вичерпує карту тим імовірніше, чим більше шардів.
    #
    # Ім'я включає ПРИСТРІЙ: на багатокартковому боксі шарди розкладені по
    # cuda:0..N, і спільний лок на всіх серіалізував би карти між собою, тобто
    # зводив би багатокартковість нанівець.
    # пік VRAM по етапах і повтор після OOM — ДО лока: обгортка має лягти
    # під нього, щоб повтор пікового етапу теж ішов під локом
    install_vram_stages(device, keep_cache=args.keep_cache)
    if not args.gpu_lock and shard_n > 1 and on_accelerator(device):
        args.gpu_lock = str(out_dir / f"_gpu.{_device_slug(device)}.lock")
        print(f"[htr-run] лок GPU-фази виведено сам: {Path(args.gpu_lock).name} "
              f"(шардів {shard_n} на {device})", flush=True)
    if args.gpu_lock and on_accelerator(device) and not (
            cache is not None and cache.get("gpu_lock")):
        install_gpu_lock(Path(args.gpu_lock), device, keep_cache=args.keep_cache)
        print(f"[htr-run] GPU-фаза під локом {Path(args.gpu_lock).name}", flush=True)
        if cache is not None:
            cache["gpu_lock"] = True
    install_stage_timers()
    # Орієнтація перевіряється лише на явну вимогу. Дефолт «сторінки рівні»
    # обраний заміром, а не з обережності: на ДАВО 904-24-24 детектори дали 53
    # спрацювання з 476 сторінок і жодного правильного — 51 спростував
    # chars-гард другим проходом, а 2 пройшли й перевернули нормальні аркуші.
    # Тобто ціна ~11% часу прогону і два зіпсовані аркуші за нульової користі.
    if not args.orient_check and args.force_orient < 0:
        args.force_orient = 0
        print("[htr-run] орієнтація не перевіряється: сторінки вважаються "
              "рівними, один прохід на аркуш (галочка «можливі перевернуті "
              "сторінки» / --orient-check вмикає детектори)", flush=True)
    orient_net = None
    if args.orient_check and args.orient_model and Path(args.orient_model).is_file():
        orient_net = _cached(cache, ("orient", args.orient_model, device),
                             lambda: load_orient_net(args.orient_model, device))
        if orient_net is not None:
            print("[htr-run] орієнтація: CNN-класифікатор", flush=True)
    print(f"[htr-run] моделі завантажено за {time.time() - t0:.0f} с", flush=True)

    if args.segment_only:
        return segment_only_loop(args, pages_all, out_dir, segmenter, device, engine,
                                 shard_k, prog, guard_state, seg_ceiling, cache)

    done = skipped = failed = enhanced_n = ceiling_n = 0
    lines_done = 0
    hw = machine_label(device)
    voices_n = 1 + len(extra_recs)
    geom_watch = GeomWatch()
    geom_lost_pages = 0
    stages_total: dict[str, float] = {}
    stages_pages = 0
    # скільки рядків голосу впало через маску основного тексту (див. side у
    # `ocr_page_parseq`) — друкується в підсумку, бо тиха втрата гірша за втрату
    side_lost: dict[str, int] = {}
    # 🛟 тека для кропів рятувального проходу (див. `rescue_pick`)
    rescue_dir = None
    rescue_n = 0
    rescue_keys: list[str] = []
    if args.rescue.strip() and engine == "parseq":
        rescue_dir = out_dir / "_rescue_crops"
        rescue_dir.mkdir(parents=True, exist_ok=True)
        rescue_keys = rescue_anchors(args.rescue_years)
        spec = rescue_spec()
        # 🔴 Порожні якорі проговорюються вголос. Це законний стан (родоводу ще
        # може не бути), але вузький відбір без другого каналу зовні не
        # відрізнити від «нема кого рятувати», а різниця між ними — знайдений
        # рядок і незнайдений.
        anchor_note = (f" (роки справи {args.rescue_years})" if args.rescue_years
                       else "")
        if not rescue_keys:
            anchor_note = " ⚠ канал якорів мовчить — у специфікації їх немає"
        print(f"[htr-run] 🛟 рятувальний прохід: {Path(args.rescue).name}, "
              f"сіра смуга {args.rescue_grey:.0f}-{args.rescue_eye:.0f}, "
              f"форм прізвища {len(spec['full'])}, конфузерів "
              f"{len(spec['confusers'])}, якорів {len(rescue_keys)}"
              + anchor_note, flush=True)
    elif args.rescue.strip():
        # ⚠ Мовчки не вимикаємо: рятунок тримається на кропах PARSeq-гілки, і
        # користувач має знати, що прапорець не подіяв, а не гадати про нуль.
        print(f"[htr-run] ⚠ --rescue проігноровано: працює лише з parseq "
              f"(рушій цього прогону — {engine})", flush=True)
    if old_guard:
        print(f"[htr-run] гард відновлено: {guard_state['checks']} перевірок, "
              f"{guard_state['flips']} фліпів (розвідку не повторюю)", flush=True)
    quarantined = load_quarantine(out_dir)
    if quarantined:
        print(f"[htr-run] карантин: {len(quarantined)} стор. пропускаю "
              f"({', '.join(sorted(quarantined)[:5])}{'…' if len(quarantined) > 5 else ''})",
              flush=True)
    # адаптивна стеля: власні сторінки шарда, скільки впирались, їхні рядки
    own_pages = 0
    ceiling_hits = 0
    ceiling_lines: list[int] = []
    # 🚰 Злитий шард виходить свідомо, а недочитане доберуть сусіди. Тому
    # вердикт повноти в кінці виносить не він (див. `drained` нижче).
    drained = False
    # ✂ Сторінки, які зараз ріже сегментатор (`--segment-only`), відкладаються:
    # читач бере наступну, а до відкладеної вертається, коли нарізка ляже в кеш.
    deferred: list[tuple[int, Path]] = []
    deferred_since: dict[str, float] = {}

    def seg_cached(stem: str) -> bool:
        # нарізка під нижчою стелею без спрацювання фільтра — теж готова (`_lower`)
        return bool(segmenter.ready(stem, max(0, args.force_orient)))

    own_since_check = 0
    cells_wanted_now()
    orients: dict[str, int] | None = None
    for i, src in page_feed(pages_all, deferred):
        stem = src.stem
        txt_path = out_dir / f"{stem}.txt"
        if txt_path.exists() and src.name in already:
            # прочитану сторінку бланка дочитуємо клітинками (і перечитаний
            # раніше прогін, і догін після обриву) — сам текст не чіпаємо
            if cells_dir is not None and not cells_page_done(cells_dir, stem):
                if orients is None:
                    orients = page_orients(out_dir)
                k = cells_page(src, orients.get(src.name, 0))
                if k is not None:
                    print(f"[htr-run] 📋 {src.name}: клітинок {k}", flush=True)
            if vert_dir is not None and not vert_page_done(vert_dir, stem):
                if orients is None:
                    orients = page_orients(out_dir)
                k = vert_page(src, orients.get(src.name, 0))
                if k is not None:
                    print(f"[htr-run] ↕ {src.name}: рядків боком {k}", flush=True)
            skipped += 1
            emit(prog, "htr", i=i, n=n, page=src.name, skipped=True)
            continue
        if src.name in quarantined:
            # не «скіп», а саме збій: сторінка лишилась нерозпізнаною, і це має
            # бути видно в лічильнику, а не розчинитись серед resume-скіпів
            failed += 1
            if src.name not in meta["failed"]:
                meta["failed"].append(src.name)
                save_meta()
            reason = (quarantined[src.name] or {}).get("reason") or "вішала прогін"
            print(f"[htr-run] ⏭ {src.name}: карантин ({reason})", flush=True)
            emit(prog, "htr", i=i, n=n, page=src.name, error=f"карантин: {reason}")
            continue
        # 🧲 Динамічний розподіл: сторінку бере той, хто перший створив клейм.
        # Чужа сторінка — не подія цього шарда, тож без emit: лічильники
        # наглядача рахують done/failed/skipped, а не пройдені індекси.
        # 🚰 Злив: регулятор флоту просить цей шард не брати нових сторінок.
        # Перевірка ПЕРЕД клеймом, тобто вже після дочитаної сторінки.
        if claim_mode and drain_requested(out_dir, shard_k):
            print(f"[htr-run] 🚰 шард {shard_k + 1}: злив — нових сторінок не беру",
                  flush=True)
            drained = True
            break
        if claim_mode and seg_in_progress(out_dir, stem, seg_cached):
            first = deferred_since.setdefault(stem, time.time())
            if time.time() - first < SEGQ_WAIT_S:
                deferred.append((i, src))
                continue
            print(f"[htr-run] ✂ {src.name}: сегментатор ріже її понад "
                  f"{SEGQ_WAIT_S:.0f} с — ріжу сам", flush=True)
        if claim_mode and not claim_page(out_dir, stem, args.shard):
            continue
        # консоль має знати, на чому саме шард завис: вотчдог бачить лише тишу,
        # а карантинувати треба конкретний файл (див. HtrManager._note_stall)
        emit(prog, "page_start", i=i, n=n, page=src.name)
        t = time.time()
        _reset_vram_peak(device)
        CURRENT_PAGE[0] = src.name
        seg_hits0 = segmenter.hits
        # стелю міг уже підняти сусідній шард — читаємо з нею, а не вдвічі
        shared = shared_ceiling(out_dir)
        if shared > args.max_endpoints:
            args.max_endpoints = shared
            seg_ceiling.set_ceiling(shared)
            meta["ceiling_adapted"] = shared
            print(f"[seg-ceiling] ⇪ стеля від сусіда: {shared // 2} рядків", flush=True)
        # 🔴 скидаємо перед сторінкою: інакше сторінка, де сегментація не дала
        # жодного кропа, мовчки успадкувала б побічні виходи попередньої
        if side_dirs:
            ocr_page_parseq.side = {}
            ocr_page_parseq.side_lost = {}
        # те саме для рамок, і безумовно: сторінка без кропів успадкувала б рамки
        # попередньої, а вони збіглися б за довжиною з її рядками лише випадково —
        # тобто помилка була б рідкою й тихою, найгіршого сорту
        ocr_page_parseq.boxes = []
        cells_start(src)
        geom_watch.start()
        STAGES.clear()
        try:
            seg_ceiling.reset()
            res = call_with_oom_retry(
                lambda src=src: process_page(src, segmenter, rec_model, device,
                                     args.min_conf, args.min_chars, args.sure_conf,
                                     orient_net, guard_state, args.guard_warmup,
                                     engine, args.batch, args.force_orient,
                                     args.enhance),
                device)
            # 🔴 Побічні голоси й кропи знімаються ЗАРАЗ, разом із результатом:
            # перепуск стелі нижче кличе `process_page` удруге й перезаписує
            # атрибути функції, а якщо другий результат відкинуто — тека голосу
            # писалась би з рядків ІНШОЇ нарізки поруч із текстом першої.
            _side_snap = (dict(getattr(ocr_page_parseq, "side", {}) or {}),
                          dict(getattr(ocr_page_parseq, "side_lost", {}) or {}),
                          list(getattr(ocr_page_parseq, "crops", None) or []))
            # сторінка вперлась у стелю — переганяємо тільки її, з піднятою.
            # Беремо новий результат лише якщо рядків справді побільшало:
            # інакше зайвий прохід не має права зіпсувати вже здобуте.
            if (args.ceiling_retry and args.ceiling_retry > args.max_endpoints
                    and seg_ceiling.hit(len(res["lines"]))):
                ceiling_hits += 1
                seg_ceiling.set_ceiling(args.ceiling_retry)
                try:
                    res2 = call_with_oom_retry(
                        lambda src=src: process_page(src, segmenter, rec_model, device,
                                             args.min_conf, args.min_chars,
                                             args.sure_conf, orient_net, guard_state,
                                             args.guard_warmup, engine, args.batch,
                                             args.force_orient, args.enhance),
                        device)
                except Exception as exc:
                    print(f"[seg-ceiling] ✗ {src.name}: перепуск не вдався "
                          f"({type(exc).__name__}) — лишаю перший результат",
                          flush=True)
                    res2 = None
                finally:
                    seg_ceiling.set_ceiling(args.max_endpoints)
                if res2 and len(res2["lines"]) > len(res["lines"]):
                    print(f"[seg-ceiling] ◆ {src.name}: {len(res['lines'])} → "
                          f"{len(res2['lines'])} рядків "
                          f"(стеля {args.ceiling_retry // 2})", flush=True)
                    res2["ceiling_lifted"] = args.ceiling_retry
                    res = res2
                    ceiling_n += 1
                else:
                    # перший результат лишається — повертаємо і його голоси
                    (ocr_page_parseq.side, ocr_page_parseq.side_lost,
                     ocr_page_parseq.crops) = _side_snap
                ceiling_lines.append(len(res["lines"]))
            own_pages += 1
            raised = adapt_ceiling(own_pages, ceiling_hits, ceiling_lines,
                                   args.max_endpoints, args.ceiling_retry)
            if raised:
                publish_ceiling(out_dir, raised)
                print(f"[seg-ceiling] ⇪ {ceiling_hits} з {own_pages} сторінок у стелі — "
                      f"решту справи читаю зі стелею {raised // 2} рядків "
                      f"(один прохід замість двох)", flush=True)
                args.max_endpoints = raised
                seg_ceiling.set_ceiling(raised)
                meta["ceiling_adapted"] = raised
        except KeyboardInterrupt:
            raise
        except Exception as exc:  # одна сторінка не валить справу
            failed += 1
            if src.name not in meta["failed"]:
                meta["failed"].append(src.name)
            save_meta()
            print(f"[htr-run] ✗ {src.name}: {type(exc).__name__}: {exc}", flush=True)
            emit(prog, "htr", i=i, n=n, page=src.name, error=str(exc))
            if device.startswith("cuda"):
                import torch
                torch.cuda.empty_cache()
            continue
        sec = round(time.time() - t, 1)
        mem = page_memory(device)
        geom = geom_watch.page()
        stages = page_stages(sec)
        if stages:
            stages_pages += 1
            for k, v in stages.items():
                stages_total[k] = stages_total.get(k, 0.0) + v
        if device.startswith("cuda") and not args.keep_cache:
            # 🔴 Віддати кеш карті після КОЖНОЇ сторінки, а не лише після
            # сегментації під локом: із засівом сегментації (готовий кеш) ту
            # гілку не проходить жодна сторінка, і алокатор тримав буфери
            # розпізнавання найгустішої сторінки до кінця процесу — карта
            # «повна», регулятор зливає шарди, хоча типовій сторінці треба
            # утричі менше. Коштує мілісекунди.
            import torch
            torch.cuda.empty_cache()
        if guard_shared is not None:
            # після кожної сторінки: віддати свою дельту і забрати агрегат по
            # справі — так квота розвідки одна на всіх, а чужий фліп видно одразу
            sync_guard(guard_shared, guard_state, guard_pushed)
        atomic_write(txt_path, "\n".join(res["lines"]) + ("\n" if res["lines"] else ""))
        # 🖼🛟🔒 рамки рядків — окремим файлом поруч із текстом. Три причини, і
        # кожної окремо досить:
        #  1. UI має показувати, звідки текст. Доти прогін клав лише `.txt`, і
        #     рамку доводилось добувати пошуком кропа на скані — пунктиром, ~80%
        #     рядків (CLAUDE.md, кнопка 📄). Тепер координати точні.
        #  2. Другий рушій на відібраних рядках стає майже безкоштовним: без
        #     рамок перечитати «сіру смугу» можна лише через повторну сегментацію
        #     (заміряно на ф.474-174: кандидати розсіяні по 62% сторінок, 56 хв
        #     проти <1 хв самого декоду). З рамками — `extract_polygons` і все.
        #  3. Доказ-файли цитат: вирізка для `data/source/citations/` стає точною
        #     операцією, а не пошуком на око.
        # 🔴 окремий файл, а не `_htr_meta.json`: мета справи на 1377 сторінок уже
        # 308 КБ, шардована на три частини й перезаписується на кожній сторінці
        # трьома воркерами — 55 тис. рамок роздули б її вшестеро й платили б цим
        # на кожному кадрі. Тут ~1.2 КБ на сторінку, пишеться раз.
        # Схема: {"size": [w,h], "boxes": [[x0,y0,x1,y1]|null, …],
        #         "polys": [[[x,y], …]|null, …]}. `boxes` лишається як був —
        # його читають вирізальники черги на звірку, і зміна схеми там була б
        # мовчазною поломкою. `polys` — полігон рядка для підсвітки в UI,
        # `size` — система координат (повернуте зображення), без якої рамка не
        # масштабується ні до чого.
        # ⚠ Рамки дає та гілка, яка їх зібрала: PARSeq — у своєму фільтрі
        # (`_line_crops`), kraken — з самих записів `rpred` (`ocr_page`). Беруться
        # вони з результату сторінки (`_geom_of` знімає їх одразу після читання),
        # а не з атрибута функції в кінці — інакше при кількох випробуваних
        # поворотах можна взяти рамки не того прочитання.
        _boxes = res.get("boxes")
        if _boxes and len(_boxes) == len(res["lines"]):
            _polys = res.get("polys") or []
            payload = {"size": res.get("size") or None, "boxes": _boxes}
            if len(_polys) == len(_boxes):
                payload["polys"] = _polys
            write_geometry(out_dir, stem, payload)
        # 🛟 Кропи відібраних рядків — на диск, а Дяк пройде ними одним заходом у
        # кінці справи. Чому не тут-і-зараз: карта одна, 4 ГБ, а черга крутить
        # прогін трьома воркерами й сама тримає ~3.7 ГБ — друга модель у пам'яті
        # означала б той самий OOM, що ловився 08-08 (memory
        # `gpu-4gb-shared-with-queue`). Кропи вже дешифровані й вирівняні, тож
        # відкласти їх на диск нічого не коштує: 2-3% рядків справи, ~10-20 МБ.
        if rescue_dir is not None:
            _crops = getattr(ocr_page_parseq, "crops", None) or []
            picks = rescue_pick(res["lines"], args.rescue_eye, args.rescue_grey,
                                anchor_keys=rescue_keys)
            saved = 0
            for idx in picks:
                if idx >= len(_crops) or _crops[idx] is None:
                    continue
                pd = rescue_dir / stem
                pd.mkdir(parents=True, exist_ok=True)
                try:
                    _crops[idx].save(pd / f"line_{idx:04d}.png")
                    saved += 1
                except Exception:
                    pass
            if saved:
                rescue_n += saved
                atomic_write(rescue_dir / stem / "_n_lines.txt",
                             str(len(res["lines"])))
        # побічні виходи (ансамбль / beam) — тими самими кропами І вирівняні по
        # масці основного тексту (див. `ocr_page_parseq`), тому рядок N теки
        # голосу — це рядок N основної теки й рамка N з `.lines.json`
        # 🔴 Голоси — з результату сторінки (`_geom_of` знімає їх разом із
        # рамками того повороту, що переміг), а не з атрибута функції: гард
        # орієнтації міг прочитати ще один поворот уже після переможця.
        _side = res.get("side")
        if _side is None:
            _side = getattr(ocr_page_parseq, "side", {}) or {}
        _side_lost = res.get("side_lost")
        if _side_lost is None:
            _side_lost = getattr(ocr_page_parseq, "side_lost", {}) or {}
        for tag, d in side_dirs.items():
            body = _side.get(tag) or []
            atomic_write(d / f"{stem}.txt", "\n".join(body) + ("\n" if body else ""))
        for tag, k in _side_lost.items():
            side_lost[tag] = side_lost.get(tag, 0) + k
        own_since_check += 1
        if own_since_check >= 4:
            own_since_check = 0
            form_check()
        if cells_wanted_now():
            # сторінку, перечитану наново, клітинки читають теж: стара позначка чужа
            for suf in CELLS_DONE:
                (cells_dir / f"{stem}{suf}").unlink(missing_ok=True)
            cells_page(src, int(res["orient"] or 0))
        meta["pages"][src.name] = {
            "orient": res["orient"], "detector": res["detector"],
            "retried": res["retried"], "guarded": res.get("guarded", False),
            "lines": len(res["lines"]),
            "chars": res["chars"], "conf": res["conf"], "sec": sec,
            # лише коли контраст справді піднято: у нормальній справі поле не
            # з'являється взагалі й мети не роздуває
            **({"enhanced": res["enhanced"]} if res.get("enhanced") else {}),
            # сторінка була в стелі й пішла другим проходом — без цього поля
            # «чому вона 2× довша за сусідню» не пояснити нічим, крім здогадів
            **({"ceiling_lifted": res["ceiling_lifted"]}
               if res.get("ceiling_lifted") else {}),
            **({"contrast": res["contrast"]} if res.get("contrast") is not None else {}),
            # пам'ять сторінки — щільність справи, виміряна, а не вгадана
            **mem,
            # рядки, викинуті полігонізатором kraken, і врятовані запасним шляхом
            **geom,
            # секунди сторінки за етапами (див. `STAGES`)
            **({"stages": stages} if stages else {}),
            # 🔴 Коли сторінку дочитано (epoch, с). Без цього етапи не зіставити
            # з тим, скільки шардів тоді працювало: на RTX 3060 темп упав після
            # п'ятого шарда (30.09.2026), і з мети не видно, який етап подорожчав.
            "at": round(time.time(), 1),
            # сегментатор читав сторінку зі зменшеною висотою входу (стеля Мп)
            **({"seg_capped": segmenter.page_cap} if segmenter.page_cap else {}),
            # 🔴 Порожня сторінка має причину: «рядки знайдено, але kraken їх
            # викинув» — це збій і привід перечитати, «рядків не знайдено» —
            # імовірно чистий аркуш, але це ще не підтвердження людиною
            # (підтверджене — `pages note --type blank`). Без поля три порожні
            # txt у справі не відрізнити одне від одного (звіт 29.09.2026).
            **({"empty": "geom_lost" if geom.get("geom_lost") else "no_lines"}
               if not res["lines"] else {}),
        }
        if geom.get("geom_lost"):
            geom_lost_pages += 1
            print(f"[geom] ⚠ {src.name}: kraken не взяв до {geom['geom_lost']} рядк. "
                  f"({geom['geom_why'][0]})", flush=True)
        if res.get("enhanced"):
            enhanced_n += 1
        if src.name in meta["failed"]:
            meta["failed"].remove(src.name)
        done += 1
        save_meta()
        lines_done += len(res["lines"])
        emit(prog, "htr", i=i, n=n, page=src.name, lines=len(res["lines"]),
             hw=hw, voices=voices_n,
             orient=res["orient"], conf=res["conf"], sec=sec,
             guarded=res.get("guarded", False),
             # стан 180°-гарда в UI: без нього «чому сторінка 48 с, а сусідня 21»
             # і «чому темп упаде згодом» не пояснити нічим, крім читання меты
             guard={"checks": guard_state["checks"], "flips": guard_state["flips"],
                    "warmup": args.guard_warmup},
             # ✂ нарізка взялась із кешу (сегментатор чи засів) — з частки таких
             # сторінок регулятор вирішує, чи бракує сегментаторів
             **({"seg_hit": segmenter.hits > seg_hits0} if segmenter.dir else {}),
             **vram_rest(device), **mem)
        if vert_dir is not None:
            # 🔴 Останнім на сторінці: другий прохід перезаписує атрибути `ocr_page_*`
            # (рамки, голоси, кропи) і лічильники сегментатора, а мета й подія сторінки
            # вже на місці. Сторінку перечитано наново — старий голос їй чужий.
            drop_vert_page(vert_dir, stem)
            vert_page(src, int(res["orient"] or 0))

    meta["done"] = True
    # Сторінки, де kraken викинув рядки, — до ока (поле `needs_review` у мети
    # сторінки); у підсумку — число, щоб не вичитувати його з логу.
    meta["geom_lost_pages"] = geom_lost_pages
    if stages_pages:
        meta["stages_total"] = {k: round(v, 1) for k, v in stages_total.items()}
        meta["stages_pages"] = stages_pages
        print(f"[stages] {stages_summary(stages_total, stages_pages, device, bool(args.gpu_sato))}",
              flush=True)
    if geom_lost_pages:
        print(f"[geom] ⚠ на {geom_lost_pages} сторінках kraken викинув рядки "
              f"(needs_review у мети)", flush=True)
    save_meta(force=True)
    total_min = (time.time() - t0) / 60
    per = f" · {60 * total_min / done:.1f} с/стор" if done else ""
    # скільки сторінок пішло через підняття контрасту — голосно, бо це єдина
    # ознака, що прогін чіпав вхід сегментації. Мовчазний auto означав би, що
    # хибно підібраний поріг псує справу непомітно
    enh_note = ""
    if args.enhance == "auto" and done:
        enh_note = (f" · контраст піднято на {enhanced_n} з {done} "
                    f"(поріг {AUTO_CONTRAST_THRESHOLD:.0f})")
    elif args.enhance not in ("auto", "none"):
        enh_note = f" · контраст: {args.enhance} на всіх"
    # те саме міркування, що й для контрасту: мовчазна стеля означала б, що
    # справа тихо втратила частину рядків, і в меті це виглядало б нормою
    ceil_note = (f" · стеля піднята на {ceiling_n} з {done}"
                 if ceiling_n else "")
    # 🔴 На чому й на чому саме — у тому ж рядку: цей рядок люди пересилають
    # як замір, і без пристрою, голосів і щільності він ні з чим не порівнюється.
    # Темп машини при кількох шардах тут НЕ видно (кожен шард пише свій) —
    # його друкує `nysh read` наприкінці.
    shard_note = f"шард {args.shard} · " if args.shard else ""
    dens = f" · {lines_done / done:.0f} рядк/стор" if done else ""
    print(f"[htr-run] ✓ готово: {done} розпізнано · {skipped} скіп · {failed} збоїв "
          f"· {total_min:.1f} хв{per}{enh_note}{ceil_note}", flush=True)
    print(f"[htr-run]   {shard_note}{hw} · голосів {voices_n}{dens}", flush=True)
    # 💾 що дав кеш — числом, а не «десь швидше»: без цього рядка неможливо
    # відрізнити «кеш працює» від «кеш мовчки промахується на кожному кадрі»
    if segmenter.dir is not None:
        tot = segmenter.hits + segmenter.misses
        if tot:
            print(f"[htr-run] 💾 сегментація: {segmenter.hits} з кешу · "
                  f"{segmenter.misses} пораховано · {segmenter.written} записано "
                  f"({100 * segmenter.hits / tot:.0f}% влучань)", flush=True)
    # 🧵 злиття — теж числом: «увімкнув і нічого не змінилось» і «увімкнув, а
    # воно зшило пів сторінки» ззовні виглядають однаково
    if merge_cfg:
        print(f"[htr-run] 🧵 злито розсічених baseline: {segmenter.merged_lines} "
              f"на {segmenter.merged_pages} стор.", flush=True)
    # рядки голосів, які основна модель замовчала (див. маску в ocr_page_parseq)
    if side_lost:
        print("[htr-run] ⚠ поза маскою основного тексту: "
              + " · ".join(f"{t} {k} ряд." for t, k in sorted(side_lost.items())),
              flush=True)

    # ── 🛟 рятувальний прохід ────────────────────────────────────────────────
    # Одним заходом, після прогону: одне завантаження моделі, нуль конкуренції
    # за 4-гігабайтну карту. Вихід — `<out>-rescue/<стор>.txt` тієї самої
    # довжини, що основний текст: перечитані рядки на своїх місцях, решта
    # порожні. Так пошук і UI зводять дві теки без зсуву — та сама конвенція,
    # що в побічних теках ансамблю й beam.
    if rescue_dir is not None and rescue_n:
        rout = out_dir.parent / f"{out_dir.name}-rescue"
        rout.mkdir(parents=True, exist_ok=True)
        t_r = time.time()
        try:
            # 🐞 фікс 2026-08-08: доти рятунок будував трансформи з `pad=0`, і
            # другий рушій читав гірше, ніж уміє, — мовчки. Замір проти
            # еталонного `rpred` на 233 рядках ДАВО 904-24-24: pad=0 дає CER
            # 0.1307 і дослівний збіг 63/233, рідний kraken'івський pad=16 —
            # CER 0.0000 і 233/233. Тобто рятувальні рядки, які потім читає око,
            # були зіпсовані на порожньому місці. Тепер шлях спільний із
            # kraken-голосом ансамблю (`load_kraken_voice`), тож розійтись їм
            # більше нема де.
            rescue_engine = detect_engine(args.rescue)
            voice = (load_pp(args.rescue, device, vram_mb=args.pp_vram_mb)
                     if rescue_engine == "ppocr"
                     else load_kraken_voice(args.rescue, device))
            n_read = n_pg = 0
            for pd in sorted(p for p in rescue_dir.iterdir() if p.is_dir()):
                nl_f = pd / "_n_lines.txt"
                if not nl_f.is_file():
                    continue
                total_lines = int(nl_f.read_text(encoding="utf-8").strip() or 0)
                body = [""] * total_lines
                files, idxs, crops_ = [], [], []
                for cf in sorted(pd.glob("line_*.png")):
                    idx = int(cf.stem.split("_")[1])
                    if idx >= total_lines:
                        continue
                    try:
                        with Image.open(cf) as cim:
                            crops_.append(cim.convert("RGB"))
                        idxs.append(idx)
                        files.append(cf)
                    except Exception:
                        continue
                # `idxs` і `crops_` наповнюються парою, тож розбіжність тут
                # означала б, що текст ляже на чужий номер рядка — саме та
                # тиха підміна, від якої рятувальний прохід і рятує.
                read = (pp_decode_crops(voice, crops_) if rescue_engine == "ppocr"
                        else kraken_decode_crops(voice, crops_, VOICE_BATCH))
                for idx, txt in zip(idxs, read, strict=True):
                    body[idx] = txt.replace("\n", " ").strip()
                    if body[idx]:
                        n_read += 1
                atomic_write(rout / f"{pd.name}.txt", "\n".join(body) + "\n")
                n_pg += 1
            # мета побічної теки обов'язкова — без неї htr_store.list_cases()
            # прогону не бачить і пошук мовчки віддає нуль (та сама пастка, що
            # з ансамблем і beam)
            atomic_write(rout / "_htr_meta.json", json.dumps({
                "version": 1, "case_dir": str(case_dir),
                "case_key": meta.get("case_key") or "",
                "model": Path(args.rescue).name,
                "engine": "kraken", "script": args.script, "done": True,
                "rescue_of": out_dir.name,
                "rescue": {"lines": rescue_n, "read": n_read, "pages": n_pg,
                           "eye": args.rescue_eye, "grey": args.rescue_grey},
                "pages": {}}, ensure_ascii=False))
            print(f"[htr-run] 🛟 рятунок: перечитано {n_read} рядків на {n_pg} стор. "
                  f"за {(time.time() - t_r)/60:.1f} хв → {rout.name}", flush=True)
            meta["rescue"] = {"lines": rescue_n, "read": n_read, "pages": n_pg,
                              "model": Path(args.rescue).name}
            save_meta()
        except Exception as exc:
            # Не валити прогін: основний текст уже на диску, а кропи лишаються —
            # прохід можна повторити окремо, не переганяючи справу.
            print(f"[htr-run] ⚠ рятувальний прохід не вдався "
                  f"({type(exc).__name__}: {exc}); кропи лишаю в "
                  f"{rescue_dir.name}", flush=True)

    # ── 🧾 черга на звірку — не тут ──────────────────────────────────────────
    # Раніше прогін будував її сам, імпортом скрипта з теки поруч. Працювало це
    # лише тому, що той скрипт сам дописував корінь коду в `sys.path`, — і коли
    # він почав залежати від пакета, побудова черги мовчки припинилась: імпорт
    # ліниво падав у `except`, а в лозі стояло одне попередження серед сотень
    # рядків прогону.
    #
    # 🔴 Полагодити це гачком не можна, і це не смак. Черга знає, чиє прізвище
    # шукають, тобто спирається на родовід і на цілі пошуку — а вони живуть у
    # пакеті, якого в середовищі рушіїв немає за побудовою. Будь-який гачок,
    # завантажений звідси, вперся б у ту саму стіну.
    #
    # Тому крок віддано викликачеві: він працює у своєму інтерпретаторі, вже
    # після виходу процесу, і йому для цього потрібен лише `<out>` на диску —
    # ні карти, ні моделей. Раннер лишає все, що для цього треба: `<стор>.txt`,
    # `<стор>.lines.json` (рамки рядків) і теки голосів.
    # 🔴 Мета побічних тек обов'язкова: без `_htr_meta.json` htr_store.list_cases()
    # прогону не бачить, і пошук по ансамблю мовчки віддає нуль хітів, хоча
    # тексти на диску є. Та сама пастка, що коштувала 20 хв у pysar_lines_infer.
    # ключі мети — імена файлів справи (з розширенням), як в основній теці:
    # в'ювер шукає сторінку саме за ним, а не за stem
    stem2name = {Path(k).stem: k for k in meta.get("pages", {})}
    for tag, d in side_dirs.items():
        pages_meta = {}
        for f in sorted(d.glob("*.txt")):
            body = f.read_text(encoding="utf-8").splitlines()
            pages_meta[stem2name.get(f.stem, f"{f.stem}.jpg")] = {
                "orient": 0, "detector": f"side:{tag}", "retried": False,
                "guarded": False, "lines": len(body),
                "chars": sum(len(x) for x in body), "conf": None, "sec": None}
        atomic_write(d / "_htr_meta.json", json.dumps({
            "version": 1, "case_dir": str(case_dir).replace("\\", "/"),
            # 🔴 Шифра — і в побічну теку теж. Голосів у прогоні два, тек теж
            # дві, і реєстр бачить їх як окремі прогони; доки ключ стояв лише в
            # головній, половина всього декоду лишалась без координати й висіла
            # на розборі імені теки.
            "case_key": meta.get("case_key") or "",
            "model": f"{Path(args.model).name}+{tag}", "device": device,
            "script": side_scripts.get(tag, script), "started": meta.get("started"),
            # саме цю мету бачить пошук; батч голосу — властивість тексту в теці
            "voice_batch": max(1, int(args.voice_batch)),
            # точність PP — властивість тексту голосу (fp16 + кошики міняють ~7 % символів)
            "pp_fp16": pp_fp16_wanted(args.pp_precision, device)[0],
            "pp_bucket": (max(0, int(args.pp_bucket))
                          if pp_fp16_wanted(args.pp_precision, device)[0] else 0),
            "pp_batch": max(1, int(args.pp_batch)),
            # голос читає ті самі кропи, тож і розширення вузьких — його властивість
            "narrow_widen": NARROW_WIDEN[0] or None,
            "pp_line_lift": PP_LINE_LIFT[0] or None,
            "pp_train_width": PP_TRAIN_WIDTH[0] or None,
            "updated": datetime.now().isoformat(timespec="seconds"),
            "pages": pages_meta, "done": len(pages_meta), "failed": []},
            ensure_ascii=False, indent=1))
        print(f"[htr-run] побічний вихід {d.name}: {len(pages_meta)} стор.", flush=True)
    # 📋 Клітинки попросили посеред справи: сторінки, прочитані до того, ще без них.
    # Доки шард тут, справу за ним не закрито, тож кадри на місці.
    if not drained:
        form_check(final=True)
        if cells_wanted_now():
            angles = page_orients(out_dir)
            for src in pages_all:
                if src.name not in angles or cells_page_done(cells_dir, src.stem):
                    continue
                k = cells_page(src, angles[src.name])
                if k is not None:
                    print(f"[htr-run] 📋 {src.name}: клітинок {k}", flush=True)
            if cells_no_frame:
                print(f"[htr-run] ⚠ клітинки: {len(cells_no_frame)} кадрів уже немає на диску "
                      f"— їхніх клітинок не прочитано", flush=True)
    if cells_ahead is not None:
        # підготовка сторінок, що впали чи пішли в карантин, уже нікому не потрібна
        cells_ahead.shutdown(wait=True, cancel_futures=True)
        cells_pending.clear()
    if cells_dir is not None:
        cm = CR.finish(cells_dir, names={p.stem: p.name for p in pages_all},
                       started=meta.get("started") or "", case_dir=case_dir,
                       case_key=meta.get("case_key") or "", model=Path(args.model).name,
                       engine=engine, script=script, device=device, base_run=out_dir.name)
        fc = cm["form_cells"]
        print(f"[htr-run] 📋 {cells_dir.name}: із сіткою {fc['pages_with_grid']}, без сітки "
              f"{fc['pages_without_grid']}"
              + (f", збій {len(fc['failed'])}" if fc.get("failed") else ""), flush=True)
    if vert_dir is not None:
        vm = finish_vert(vert_dir, out_dir, names={p.stem: p.name for p in pages_all},
                         base=meta)
        some = sum(1 for p in vm["pages"].values() if p["lines"])
        print(f"[htr-run] ↕ {vert_dir.name}: письмо боком на {some} з {vm['done']} сторінок"
              + (f", збій {len(vm['failed'])}" if vm["failed"] else ""), flush=True)
    if cache is not None:
        cache["seg_model"] = segmenter._model
        if drained:
            cache["drained"] = True
    # 🔴 приймач повноти — з диска, а не з лічильників: `done/skipped/failed`
    # рахує лише те, до чого дійшов цей процес, тож сторінка, загублена без
    # винятку, у них не видна взагалі. Неповний прогін не має права вийти нулем:
    # саме мовчазний нуль (точніше — rc=1 без жодного рядка) видав справу 241-1-886
    # за завершену, маючи 14 сторінок із 18.
    quar = load_quarantine(out_dir)
    finder = claimable_missing if claim_mode else missing_pages
    gone = [p for p in finder(pages_all, out_dir,
                              (*side_dirs.values(),
                               *(d for d in (cells_dir, vert_dir) if d is not None)))
            if p not in quar and p not in cells_no_frame]
    if drained:
        # 🚰 Злитий шард не бачить кінця справи: `claimable_missing` рахує
        # пропусками всі сторінки, яких ще ніхто не взяв, і шард виходив із
        # rc=3 — бокс-раннер читав звуження флоту як «шарди впали» (904-24-70,
        # 11.09.2026). Повноту доводять сусіди й ворота з диска, а не він.
        gone = []
    meta["missing"] = gone
    # карантин у меті теж потрібен: інакше після нього `missing` порожній, rc=0,
    # і слід про непрочитані сторінки лишається лише в окремому файлі
    meta["quarantined"] = sorted(quar)
    save_meta()
    emit(prog, "done", pages=done, skipped=skipped, failed=failed,
         enhanced=enhanced_n, ceiling=ceiling_n, missing=len(gone))
    if gone:
        print(f"[htr-run] ⚠ неповно: без тексту {len(gone)} з {len(pages_all)} "
              f"кадрів — {', '.join(gone[:10])}{'…' if len(gone) > 10 else ''}. "
              f"Догнати: --pages <номери> (кеш сегментації вже теплий)", flush=True)
        return 3
    return 0


def _exit_hard(run: Any) -> None:
    """Виконати `run()` і вийти через `os._exit`, минаючи фіналізацію інтерпретатора.

    🔴 На Windows шард, що вже все записав (`done` у парті), лишався живим із
    ~2.4 ГБ пам'яті й нулем CPU, і `nysh read` чекав його вічно (відгук №3–4 з
    порталу, 27.10.2026). Після `main()` уся робота вже на диску — кожен запис
    іде через `atomic_write` і закритий файл, — тож розвантаження CUDA й модулів
    нічого не додає, а повиснути може. Виняток друкується, як друкував би
    Python, і дає той самий код: 1, а для Ctrl+C — 130.
    """
    import contextlib
    import traceback

    try:
        rc = run()
    except SystemExit as exc:
        code = exc.code
        if code is None or isinstance(code, int):
            rc = code or 0
        else:
            print(code, file=sys.stderr)
            rc = 1
    except KeyboardInterrupt:
        rc = 130
    except BaseException:
        traceback.print_exc()
        rc = 1
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(Exception):
            stream.flush()
    os._exit(int(rc or 0))


if __name__ == "__main__":
    _exit_hard(main)
