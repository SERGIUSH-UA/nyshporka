"""🛰 Наглядацький шлях: справу веде відчеплений наглядач `gpurunner`.

Тонкий шлях (`cloud.run`) сам тримає SSH-з'єднання з машиною від оренди до
гасіння — і тому живе рівно доти, доки живий термінал. Тут інакше: Нишпорка
готує захід, віддає його наглядачеві й виходить. Наглядач орендує машину,
регулює флот під заміряний темп, доганяє пропуски, звіряє повноту, гасить
оренду й кличе облік — усе це вже після того, як наша команда завершилась.

    справа → кадри цілі? → завеликі — стиснути → архів ассетів за хешем →
    план → передполіт → кошторис вилкою → рішення → наглядач у фон

🔴 Ця схема НЕ нова. Вона возить справи дослідницького конвеєра сотнями
оплачених прогонів, і кожен її запобіжник куплений за гроші:
архів ассетів іменується за хешем вмісту, бо старий раннер на боксі
одного разу зробив флот утричі повільнішим; `case_dir` у плані підмінюється
оригінальною текою, бо інакше кроп ріжеться зі стиснутої копії; кошторис
береться в того самого наглядача, який потім спиниться на бюджеті, — інакше
бюджет рахувала б одна модель, а виконувала інша. Переносячи це сюди, нічого
з переліченого не «спрощувати».

Межа відповідальності: наглядач знає про ХМАРУ (ринок, оренда, доставка,
забір, гасіння), Нишпорка — про РОБОТУ (яка модель бойова, що таке справа, чия
вона, куди лягає текст). Тому стик — командний рядок `gpurunner htr …` з
машинним `--json`, а не спільний код.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import time
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from nyshporka.cloud import money as M
from nyshporka.cloud import state as ST
from nyshporka.core import projects as P

if TYPE_CHECKING:  # pragma: no cover — лише для перевірки типів
    from collections.abc import Callable, Iterable, Sequence

    from nyshporka.cloud.convoy import Convoy
    from nyshporka.cloud.go import GoResult

#: Ім'я, під яким раннер лежить в архіві ассетів і на машині. Наглядач
#: запускає саме його, тож перейменування тут — це зміна контракту з машиною.
RUNNER_ARCNAME = "htr_case_run.py"
#: Теки ВСЕРЕДИНІ архіву ассетів. Окремими константами, бо це не шляхи в
#: пакеті й не поради людині: так розкладає вміст машина, коли розпаковує
#: архів, і саме такої розкладки чекає раннер.
ARC_MODELS = "models"
ARC_SCRIPTS = "scripts"
#: Модуль читання рядків, який раннер підвантажує поруч із собою.
LINES_MODULE = "pysar_lines_infer.py"

#: Стеля годин заходу: більше не дозволяють посилання плану (`url_hours` 24 ≥
#: H·1.5 + 2). Не «очікуваний час» — саме допустимий.
MAX_HOURS_CAP = M.MAX_HOURS_CAP

#: Кадри ×2 (архів + розпаковане) плюс стільки ГБ на моделі, середовище й вихід.
DISK_OVERHEAD_GB = 5
DISK_MIN_GB = 15

#: Скільки ядер ХОЧЕТЬСЯ від машини. 🔴 Шістнадцять, а не шістдесят чотири:
#: ядра темпу не купують (дуель двох машин це показала), зате машини на 64
#: ядра на ринку може просто не бути — і захід стоїть у безкоштовному, але
#: марному чеканні, поки регулятор сам не опустить планку.
PREFER_CORES = 16.0


#: Чому захід їде без засіву сегментації — і скільки це коштує. 🔴 Ціна
#: називається завжди: мовчазний відкат виглядає як «усе гаразд», а рахунок
#: приходить удвічі більший.
_NO_SEED_WHY = ("засів сегментації їде першим чекпоінтом у сховище, а його "
                "тут немає — читаємо БЕЗ засіву: сторінка коштуватиме ще й "
                "сегментацію (замір 9.1 → 18.4 с/стор)")
_NO_SEED_NOTE = "перечитування пішло без засіву сегментації: сховища немає"


class SupervisorMissing(RuntimeError):
    """Наглядача немає на цій машині. Текст — для людини, дослівно."""


# ── наглядач ────────────────────────────────────────────────────────────────
def gpurunner_cmd() -> list[str]:
    """Чим кликати наглядача: модуль у цьому ж середовищі або програма в PATH.

    🔴 Спершу модуль (`python -m gpurunner`), а не програма: пакет оренди
    ставить наглядача поруч із нами, і саме його версія звірена з цим кодом.
    Програма з PATH може виявитись чужою збіркою з іншого середовища — а
    відчеплений процес успадковує її на весь захід.

    ⚙ `NYSH_GPURUNNER` сильніша за обидва здогади: коли Нишпорку кличуть із
    чужого простору, де наглядач живе у власному середовищі поруч, адресу знає
    лише той, хто кличе. Явно названий шлях не перевіряємо на існування тут —
    нехай відмовить сам виклик із зрозумілою причиною.
    """
    from importlib.util import find_spec

    named = os.environ.get("NYSH_GPURUNNER", "").strip()
    if named:
        return [named]
    try:
        if find_spec("gpurunner") is not None:
            return [sys.executable, "-m", "gpurunner"]
    except (ImportError, ValueError):
        pass
    found = shutil.which("gpurunner")
    if found:
        return [found]
    raise SupervisorMissing(
        "наглядача хмарних прогонів немає: `nysh cloud go` на орендованій "
        "машині веде його. Поставте: `pip install \"nyshporka[rent]\"`, "
        "далі `nysh cloud rent login` (акаунта в провайдера ще немає — "
        "`nysh cloud rent signup`). Читати на СВОЇЙ "
        "машині по SSH можна й без нього: `nysh cloud go --thin` або "
        "`nysh cloud start <тека> --host <машина>`.")


def _env(session: str, exe: str) -> dict[str, str]:
    """Оточення викликів наглядача.

    `PATH` з текою програми — бо відчеплений процес першим ділом шукає себе
    через PATH. `GPURUNNER_REPO_DATA_DIR` — лише якщо простір справді тримає
    реєстр машин: без адреси наглядач заведе порожній реєстр у профілі
    користувача й піде орендувати машини, які цей простір уже забракував.
    `GPURUNNER_DATA_DIR` — у теку даних, обрану в інсталяторі
    (`appdirs.gpurunner_data_dir`), а не на C:.
    """
    from nyshporka.core.appdirs import gpurunner_env
    from nyshporka.core.workspace import WorkspaceError, workspace

    env = {"PYTHONIOENCODING": "utf-8", "GPURUNNER_OWNER": session,
           **gpurunner_env()}
    # Власник, що прийшов ззовні (обхід: `GPURUNNER_OWNER=htr-<обхід>`), лишається
    # «батьком» машин партії. Сам власник — сесія: на ньому тримається підхоплення
    # живої машини, і спільний власник кількох партій підхоплював би чуже. Без
    # батька `gpurunner cancel` від імені обходу відмовляв («інстанс сесії
    # htr-film-…»), і гасити доводилось під чужим іменем (10.12.2026).
    parent = os.environ.get("GPURUNNER_OWNER", "").strip()
    if parent and parent != session:
        env["GPURUNNER_PARENT_OWNER"] = parent
    folder = Path(exe).parent
    if folder.is_dir():
        env["PATH"] = str(folder) + os.pathsep + os.environ.get("PATH", "")
    if not os.environ.get("GPURUNNER_REPO_DATA_DIR"):
        try:
            # Реєстр машин — про машину, а не про рід: один на Майстерню.
            data = workspace().hub_data / "gpurunner"
        except WorkspaceError:
            data = None
        if data is not None and data.is_dir():
            env["GPURUNNER_REPO_DATA_DIR"] = str(data)
    return env


#: Змінні, якими наш інтерпретатор прив'язує дочірній Python до СВОЄЇ бібліотеки.
_OWN_PYTHON_ENV = ("PYTHONHOME", "PYTHONPATH", "UV_INTERNAL__PYTHONHOME")


def _child_env(cmd: list[str], env: dict[str, str]) -> dict[str, str]:
    """Оточення дочірньої програми.

    🔴 Лаунчер середовища, зібраного uv, виставляє `PYTHONHOME` на свій
    інтерпретатор. Програма наглядача з ІНШОГО середовища (`NYSH_GPURUNNER`)
    успадковувала його й падала на `import re` («SRE module mismatch») — а
    Нишпорка читала порожню відповідь як «наглядач мовчить». Через це жоден
    запис відчепленого заходу не закривався з `nysh`, запущеного з чужого середовища
    (22.10.2026: 4336 записів «читає»). Свій інтерпретатор (`-m gpurunner`)
    оточення отримує як є.
    """
    full = {**os.environ, **env}
    exe = cmd[0] if cmd else ""
    try:
        own = bool(exe) and Path(exe).resolve() == Path(sys.executable).resolve()
    except OSError:
        own = False
    if not own:
        for k in _OWN_PYTHON_ENV:
            if k not in env:
                full.pop(k, None)
    return full


def _run(cmd: list[str], *, env: dict[str, str], capture: bool = False,
         timeout: float | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, env=_child_env(cmd, env), text=True,
                          encoding="utf-8", errors="replace",
                          capture_output=capture, check=False, timeout=timeout)


# ── ассети ──────────────────────────────────────────────────────────────────
def assets_inputs(models: Sequence[Path]) -> list[tuple[str, Path]]:
    """Що їде на машину: ваги й скрипти ПОТОЧНОГО раннера.

    Розкладка всередині архіву та сама, що в перевірених заходах: ваги в теці
    моделей, раннер і модуль читання рядків — у теці скриптів, поруч патчі
    рушія. Машина зсипає всі модулі в одну теку, а раннер іде як скрипт, тож
    його тека стоїть першою в шляху пошуку модулів.
    """
    runner = runner_path()
    htr = runner.parent
    items = [(f"{ARC_MODELS}/{p.name}", p) for p in models]
    items.append((f"{ARC_SCRIPTS}/{RUNNER_ARCNAME}", runner))
    items.append((f"{ARC_SCRIPTS}/{LINES_MODULE}", htr / LINES_MODULE))
    # 📋 бланк поклітинно (`-p form_cells=1`): раннер імпортує їх лише з прапорцем,
    # але їдуть завжди — наглядач перевіряє їх наявність перед тим, як його дати
    items += [(f"{ARC_SCRIPTS}/{m}", htr / m) for m in FORM_MODULES]
    items += [(f"{ARC_SCRIPTS}/patches/{p.name}", p)
              for p in sorted((htr / "patches").glob("*.py"))]
    items.append((f"{ARC_SCRIPTS}/{ENGINE_REQUIREMENTS}", engine_requirements_file()))
    return items


#: Модулі бланка поклітинно поруч із раннером (`htr.form_cells`, `htr.cells_read`).
FORM_MODULES = ("form_cells.py", "cells_read.py", "form_text.py")

#: Вимоги середовища рушіїв у архіві ассетів (читає `gpurunner htr plan`).
ENGINE_REQUIREMENTS = "engine_requirements.txt"


def _plan_carries_engine(plan_path: Path) -> bool:
    """Чи склав наглядач план, що везе на бокс середовище рушіїв з маніфесту."""
    try:
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    params = plan.get("params") or {}
    if isinstance(params, dict):
        reqs = str(params.get("engine_requirements") or "")
    else:   # перелік `ключ=значення` — так план пишуть і прості збірки наглядача
        reqs = next((str(p).split("=", 1)[1] for p in params
                     if str(p).startswith("engine_requirements=")), "")
    return any(line.strip().startswith("kraken==") for line in reqs.splitlines())


def _plan_is_print(plan_path: Path) -> bool:
    """Чи це план друку (`-p engine=paddle_vl`)."""
    try:
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    params = plan.get("params") or {}
    if isinstance(params, dict):
        return str(params.get("engine") or "") == "paddle_vl"
    return any(str(p) == "engine=paddle_vl" for p in params)


def _plan_carries_print(plan_path: Path) -> bool:
    """Чи склав план наглядач, що вміє друк (позначка `print_engine`)."""
    try:
        return bool(json.loads(plan_path.read_text(encoding="utf-8")).get("print_engine"))
    except (OSError, ValueError):
        return False


def print_fetch_hooks() -> list[dict[str, Any]]:
    """Облік після забору заходу друку: роки видань, потім реєстр.

    Номери лягають поза `reports/htr` (`cloud.printed.out_root`), тож
    індексувати кожен окремо нема чого: `nysh print assemble` збирає з них роки
    `VYD/<код>/<рік>` і сам кладе їх у текстовий стор.
    """
    from nyshporka.core.workspace import WorkspaceError, workspace

    exe = nysh_exe()
    if not exe:
        return []
    try:
        root = str(workspace().hub)
    except WorkspaceError:
        return []
    return [{"cmd": [exe, "print", "assemble"], "cwd": root, "timeout_sec": 3600},
            {"cmd": [exe, "cases", "build"], "cwd": root, "timeout_sec": 3600}]


def engine_requirements_file() -> Path:
    """Вимоги середовища рушіїв із маніфесту — файлом, що їде поруч із раннером.

    🔴 Одне джерело пінів. Доти бокс ставив власний перелік наглядача
    (`kraken==7.0.2`, PARSeq без коміту) — тобто хмара читала іншим
    середовищем, ніж машина людини, і розходження ловилось лише текстом
    (0.42% CER між хмарою й домом). Тепер раннер їде разом із тим, чим його
    рахувати, і архів, узятий через місяці, ставить саме свої піни.
    Ім'я файлу на диску — за хешем вмісту, тож хеш архіву змінюється лише
    тоді, коли змінились самі піни.
    """
    import tempfile

    from nyshporka.htr import manifest as HM

    man = HM.active()
    # torch — еталонні піни: бокс поставить їх колесом з індексу під свою карту
    lines = ["# середовище рушіїв Нишпорки — з htr/data/engines.yaml",
             *man.pip_specs(), *man.torch_reference]
    text = "\n".join(lines) + "\n"
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
    out = Path(tempfile.gettempdir()) / "nyshporka-engine" / f"requirements_{digest}.txt"
    if not out.is_file():
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
    return out


def runner_path() -> Path:
    """Файл раннера — шлях, а не модуль.

    На боксі раннер запускає python СЕРЕДОВИЩА РУШІЇВ, де Нишпорки немає й не
    буде (там свій `kraken` під патчі). Саме тому в самому раннері немає жодного
    імпорту пакета, а знайти файл треба звідси — і без виконання модуля.
    """
    from importlib.util import find_spec

    spec = find_spec("nyshporka.htr.runner")
    origin = getattr(spec, "origin", None) if spec is not None else None
    if not origin:
        raise SupervisorMissing("не знайшов файл раннера `nyshporka.htr.runner` "
                                "— перевстановіть Нишпорку")
    return Path(origin).resolve()


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def assets_name(items: Sequence[tuple[str, Path]], *, stem: str) -> str:
    """Ім'я архіву за ХЕШЕМ вмісту: інший раннер — інше ім'я.

    🔴 Не за версією моделі. Одного разу на боксі лежав старий раннер без
    ліміту потоків, і флот ішов утричі повільніше; іншого разу план узагалі не
    звіряв скриптів. Сплутати архіви за побудовою неможливо лише так.
    """
    h = hashlib.sha256()
    for arc, p in sorted(items):
        h.update(arc.encode("utf-8"))
        h.update(_sha256(p).encode("ascii"))
    return f"assets_{stem}_{h.hexdigest()[:10]}.tgz"


def build_assets(items: Sequence[tuple[str, Path]], dest_dir: Path, *,
                 stem: str) -> Path:
    """Зібрати архів (або взяти готовий з тим самим іменем)."""
    missing = [str(p) for _, p in items if not p.is_file()]
    if missing:
        raise SupervisorMissing("для архіву ассетів бракує файлів: "
                                + ", ".join(missing))
    out = dest_dir / assets_name(items, stem=stem)
    if out.is_file():
        return out
    dest_dir.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".part")
    with tarfile.open(tmp, "w:gz") as tf:
        for arc, p in sorted(items):
            tf.add(p, arcname=arc)
    tmp.replace(out)
    return out


# ── дрібні рахунки ──────────────────────────────────────────────────────────
def disk_for(total_mb: float) -> int:
    """Скільки ГБ диску просити. Завищена вимога відсікає здорові машини."""
    return max(DISK_MIN_GB,
               math.ceil(total_mb * 2 / 1024 + DISK_OVERHEAD_GB))


def session_name(run_name: str, *, extra: int = 0) -> str:
    """Ім'я сесії наглядача: справа плюс час ДО СЕКУНД.

    🔴 Час тут не робить імені унікальним, і хвіст із чотирьох випадкових
    знаків — не прикраса. Повторний захід тієї самої справи (звична дія після
    збою) інакше дістав би ім'я вже зайнятої сесії: стан, журнал і вирок двох
    різних оренд змішалися б в один запис.
    """
    safe = "".join(c if c.isalnum() or c in "-_" else "-"
                   for c in run_name.lower()).strip("-")
    tail = secrets.token_hex(2)
    # `q3` у імені каже, що в черзі три справи: у переліку сесій видно розмір
    # заходу, не відкриваючи плану.
    queue = f"-q{extra + 1}" if extra else ""
    return f"htr-{safe or 'case'}{queue}-{datetime.now():%m%d-%H%M}-{tail}"


def nysh_exe() -> str:
    """Програма `nysh` цього середовища — для гачків обліку.

    Абсолютним шляхом: відчеплений наглядач не має нашого PATH, і «nysh» у
    його оточенні може не існувати або бути чужим.
    """
    exe = Path(sys.executable).parent / ("nysh.exe" if os.name == "nt" else "nysh")
    if exe.is_file():
        return str(exe)
    return shutil.which("nysh") or ""


def post_fetch_hooks(run_names: Sequence[str] | str) -> list[dict[str, Any]]:
    """Облік після ПОВНОГО забору — те саме, що робить тонкий шлях сам.

    Наглядач виконає їх лише при вердикті `ok`. Без цього реєстр казав би
    «декоду немає» про справу, яку щойно прочитано.

    🔴 Реєстр перебудовується ОДИН раз на захід, а текст індексується для
    КОЖНОЇ справи: пропущена справа партії — це рівно той хибний нуль, проти
    якого гачки й написані.

    🔴🔴 `cwd` — КОРІНЬ ПРОСТОРУ, і це не дрібниця. Простір Нишпорка визначає
    за робочою текою, а відчеплений наглядач живе своєю: без цього рядка
    `nysh text index --case <справа>` шукав справу в ЧУЖОМУ просторі й падав
    із порадою про формат шифри. Спіймано живим заходом 21.09.2026: реєстр
    перебудувався, а індекс тексту не дістав жодної з двох справ — тобто
    пошук по щойно прочитаному давав би нуль.
    """
    from nyshporka.core.workspace import WorkspaceError, workspace

    exe = nysh_exe()
    if not exe:
        return []
    try:
        root = str(workspace().hub)
    except WorkspaceError:
        return []
    names = [run_names] if isinstance(run_names, str) else list(run_names)
    # Стиснуті кадри прочитаних справ — останнім: облік спершу, а місце на
    # диску потім (20 ГБ у `cloud/frames` за кілька днів, відгук 18.10.2026).
    return [{"cmd": [exe, "cases", "build"], "cwd": root, "timeout_sec": 3600},
            *({"cmd": [exe, "text", "index", "--case", name], "cwd": root,
               "timeout_sec": 3600}
              for name in names),
            {"cmd": [exe, "cloud", "drop-frames", *names], "cwd": root,
             "timeout_sec": 600}]


def _rent_floor() -> float | None:
    """Найстаріша архітектура карти, яку маніфест рушіїв дозволяє орендувати."""
    try:
        from nyshporka.htr import manifest as HM

        return HM.active().rent_floor()
    except Exception:
        return None


def pinned_machine(params: Sequence[str]) -> int:
    """Закріплена машина заходу (`-p machine_id=…`, останнє входження); 0 — ринок."""
    value = ""
    for item in params:
        key, _, raw = item.partition("=")
        if key.strip() == "machine_id":
            value = raw.strip()
    return int(value) if value.isdigit() else 0


def wants_datacenter(params: Sequence[str]) -> bool:
    """Чи просить захід лише датацентри (`-p datacenter_only=…`, останнє входження)."""
    value = ""
    for item in params:
        key, _, raw = item.partition("=")
        if key.strip() == "datacenter_only":
            value = raw.strip().lower()
    return value in ("1", "true", "yes", "on", "так")


def estimate_from(payload: dict[str, Any]) -> M.Estimate:
    """Кошторис наглядача (`htr supervise --dry-run --json`) → наш `Estimate`."""
    raw_best = payload.get("best")
    best: dict[str, Any] = raw_best if isinstance(raw_best, dict) else {}
    return M.parse_estimate({
        "empty": payload.get("empty"),
        "reason": payload.get("reason"),
        "candidates": payload.get("candidates"),
        "gpu": best.get("gpu"),
        "num_gpus": best.get("num_gpus"),
        "price_usd_h": best.get("dph"),
        "pages_per_hour": best.get("pages_per_hour"),
        "hours": best.get("hours"),
        "cost_usd": best.get("cost"),
        "usd_per_1000": best.get("usd_per_1000"),
        "balance_usd": payload.get("credit"),
        "lines_per_page": payload.get("lines_per_page"),
        "quota": payload.get("quota"),
        "target_pph": best.get("target_pph"),
        "target_here": best.get("target_here"),
    })


def slow_delivery_refusal(delivery: dict[str, Any]) -> str:
    """Відмова, коли кадри їхали б з дому на машину понад межу оренди.

    🔴 Година перевезення коштує стільки ж, скільки година читання, а сторінок
    не дає. Без сховища кадри їдуть на вже орендовану машину, і на каналі
    ~1 МБ/с вона годинами лише приймає дані (10.10.2026: сторонній користувач,
    машина за машиною). Тому без явної згоди захід не стартує, а людина бачить
    години, гроші й три виходи.
    """
    share = float(delivery.get("max_share") or 0.25)
    fits = int(delivery.get("fits_bytes") or 0)
    portion = (f"менші порції — за цього каналу в межу вкладається "
               f"~{fits / 1e9:.1f} ГБ на захід; " if fits > 0 else "менші порції; ")
    return (f"{delivery.get('human') or 'доставка кадрів на машину'} — понад "
            f"{share:.0%} оренди: машина стояла б і платилась, приймаючи кадри, а "
            f"не читаючи. Оренди не було. Варіанти: сховище R2 (`nysh cloud rent "
            f"storage --account <Account ID> --bucket <бакет>`) — кадри "
            f"заливаються туди до оренди, і машина бере їх швидко; {portion}або "
            f"свідомо заплатити за перевезення: той самий запуск із "
            f"`--accept-slow-delivery`.")


#: Розфарбування rich у захопленому виводі. Без TTY його зазвичай немає, але
#: «зазвичай» тут недостатньо: один escape-байт робить JSON нерозбірним, а
#: нерозбірний кошторис читається як «наглядач мовчить».
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _json_out(text: str) -> dict[str, Any]:
    """JSON із виводу наглядача: цілий вивід або останній рядок-об'єкт.

    Обидва способи потрібні: кошторис друкується одним рядком (`json.dumps`), а
    стан — уже відформатованим на кілька рядків (`print_json`).
    """
    clean = _ANSI_RE.sub("", text).strip()
    if clean.startswith("{"):
        try:
            got = json.loads(clean)
        except ValueError:
            got = None
        if isinstance(got, dict):
            return got
    return _json_line(clean)


def _json_line(text: str) -> dict[str, Any]:
    """Останній рядок-об'єкт із виводу. Немає — порожньо."""
    for line in reversed(text.splitlines()):
        stripped = line.strip()
        if stripped.startswith("{"):
            try:
                got = json.loads(stripped)
            except ValueError:
                continue
            if isinstance(got, dict):
                return got
    return {}


# ── захід ───────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Prepared:
    """Захід, складений і порахований, але ще не пущений.

    🔴 Окремо від старту, бо в партії рішення про гроші одне на всі черги: його
    можна винести лише тоді, коли кошторис кожної черги вже на руках.
    """

    session: str
    plan_path: Path
    env: dict[str, str]
    gr: list[str]
    est: M.Estimate
    #: Прогноз вартості; `None` — наглядач його не назвав.
    cost: float | None
    fork_low: float | None
    fork_high: float | None
    #: Стеля часу з прогнозу (або явна). Без прогнозу — `MAX_HOURS_CAP`.
    hours: float
    #: Архів ассетів, з яким складено план, — партія везе той самий на всі черги.
    assets: Path
    #: Команда складача плану (з рішенням про засів), якою план ДОСТАВЛЯЄТЬСЯ.
    plan_cmd: tuple[str, ...] = ()
    #: Чи залиті кадри й ассети. `False` — план складено для кошторису
    #: (`htr plan --no-upload`); `start` доставить його сам.
    staged: bool = True


def launch(convoy: Convoy, res: GoResult, say: Callable[..., None], *,
           budget: float | None = None, max_hours: float | None = None,
           max_rents: int = 0,
           confirm: bool = False, dry_run: bool = False, stage: bool = False,
           transport: str = "auto", max_usd_per_1000: float = 0.0,
           params: Sequence[str] = (), pack_dir: str = "",
           upload_jobs: int = 0) -> None:
    """Підготувати захід і віддати його відчепленому наглядачеві.

    `convoy` — справи, що їдуть разом: у кожної своя тека для машини (оригінал
    або стиснута копія), свій оригінал для кропів, своя шифра, своє ім'я
    прогону й, можливо, свій засів сегментації. Наглядач приймає це списками,
    і ПОРЯДОК — єдине, що зв'язує ключ, ім'я та засів зі справою.
    """
    from nyshporka.cloud.go import GoRefused

    # 🔴 Кошторис — ДО заливки: на ньому вирішується, чи стартувати взагалі, а
    # заливка партії — гігабайти аплінка (`stage`). Сухий прогін не заливає
    # нічого, якщо людина не попросила доставити план наперед (`--stage`).
    p = prepare(convoy, res, say, budget=budget, max_hours=max_hours,
                transport=transport, max_usd_per_1000=max_usd_per_1000,
                params=params, stage=dry_run and stage, pack_dir=pack_dir,
                upload_jobs=upload_jobs)
    if p.cost is None and budget is None:
        raise GoRefused("кошторису немає: наглядач не назвав ні вартості, ні "
                        "ціни з годинами. Назвіть стелю витрат самі: `--budget`.")
    res.fork_low, res.fork_high = p.fork_low, p.fork_high
    high = budget if budget is not None else res.fork_high
    assert high is not None
    res.budget_usd, res.max_hours = round(high, 2), p.hours

    ceiling = M.autostart_ceiling()
    decision = M.decide_launch(high, p.est.balance_usd, ceiling, confirm)
    # `launch` — рішення словом для консолі: без нього вікно «У хмару»
    # писало «сервер не назвав рішення» й не давало запустити (22.10.2026).
    res.decision, res.launch = decision.why, decision.kind
    fork = (f"${res.fork_low:.2f}–${res.fork_high:.2f}"
            if res.fork_high is not None else "вилки немає (кошторис невідомий)")
    say("money", f"вилка {fork} · бюджет заходу ${high:.2f} · стеля часу "
                 f"{p.hours:g} год · рішення: {decision.why}")
    if dry_run:
        res.verdict = "dry_run"
        res.why = (f"сухий прогін: оренди не було; план {p.plan_path}" if p.staged else
                   f"сухий прогін: оренди не було, кадри не заливались "
                   f"({convoy.total_mb / 1000:.1f} ГБ поїдуть на старті); план для "
                   f"кошторису {p.plan_path}")
        return
    if not decision.launch:
        raise GoRefused(decision.why, verdict=decision.kind)
    start(p, convoy, res, say, budget=high, max_hours=p.hours, max_rents=max_rents)


def prepare(convoy: Convoy, res: GoResult, say: Callable[..., None], *,
            budget: float | None = None, max_hours: float | None = None,
            transport: str = "auto",
            max_usd_per_1000: float = 0.0, params: Sequence[str] = (),
            assets: Path | None = None, stage: bool = False,
            pack_dir: str = "", upload_jobs: int = 0) -> Prepared:
    """Скласти план заходу й спитати кошторис — нічого не орендуючи.

    `assets` — уже зібраний архів (партія збирає його один раз на всі черги).

    🔴 `budget` і `max_hours` людини йдуть у САМ ПЛАН, а не лише в `start`:
    кошторис (`supervise --dry-run`) міряє ринок стелями плану, і без них
    машини оцінювались за типовими $3 і `MAX_HOURS_CAP` — придатні під
    названий бюджет відкидались ще до оренди («ринок порожній»).

    `stage=False` (типово) — план лише для кошторису: кадри й ассети НЕ
    заливаються, передполіт не йде (посилання ще нікуди не ведуть). Доставляє
    план `start` → `stage()`. 🔴 Доти кошторис стояв ПІСЛЯ заливки: партія
    ДАЖО 1-78 (три справи, 2 ГБ) 95 с везла кадри в сховище, перш ніж назвати
    ціну, — і везла б так само, якби рішенням було «не стартувати»
    (05.10.2026). `stage=True` — як доти: план одразу доставлений, придатний
    для `gpurunner htr supervise --plan … --machine …`.
    """
    from nyshporka.cloud.go import GoRefused

    try:
        gr = gpurunner_cmd()
    except SupervisorMissing as exc:
        raise GoRefused(str(exc)) from None
    plan = convoy.legs[0].plan
    session = session_name(convoy.legs[0].name, extra=len(convoy.legs) - 1)
    env = _env(session, gr[0] if len(gr) == 1 else sys.executable)
    from nyshporka.cloud import printed as PR

    printing = PR.is_print(plan.script)

    # 1. ассети: бойові ваги + скрипти цього раннера. 🖨 Друк ваг не везе: його
    # рушій і модель живуть на машині (пакет оренди), а не в Нишпорці.
    models = [] if printing else [plan.model, *([plan.voice] if plan.voice else []),
                                  *list(plan.extra_voices or ())]
    if assets is None:
        items = assets_inputs(models)
        stem = "_".join(p.stem for p in models) or "print"
        try:
            assets = build_assets(items, _workdir() / "assets", stem=stem)
        except SupervisorMissing as exc:
            raise GoRefused(str(exc)) from None
        say("assets", f"ассети: {assets.name}")

    # 2. план наглядача
    work = _workdir() / "runs" / session
    work.mkdir(parents=True, exist_ok=True)
    plan_path = work / "plan.json"
    voices = ",".join(p.name for p in models[1:])
    # 🔴 Засів сегментації їде ПЕРШИМ ЧЕКПОІНТОМ, а чекпоінти живуть у
    # сховищі — на самій машині їх ще немає, бо машини ще немає. Тому засів
    # можливий лише зі сховищем, і транспорт при ньому називається явно.
    seeded = any(leg.seed is not None for leg in convoy.legs)

    def make_cmd(*, seeded: bool) -> list[str]:
        """Команда складача плану — ціла, під заданий засів.

        🔴 Команда збирається ОДНІЄЮ функцією, а не латається на місці. Засів
        і щільніший флот — це одне рішення у двох місцях команди
        (`--seed-seg` і `-p cores_per_shard=…`), і рознісши їх, ми дістали б
        найдорожчу з можливих помилок: машина читає з повною сегментацією, а
        флот їй дали як для готової — тобто шарди душаться на вдвічі менших
        ядрах, і платимо ми за це погодинно. (Знайдено рев'ю 21.09.2026 на
        двох шляхах одразу: `--transport box` і відкат без сховища.)
        """
        out = [*gr, "htr", "plan"]
        # 🔴 Справи йдуть трьома паралельними списками, і порядок у них той
        # самий: наглядач зв'язує ключ, ім'я та засів зі справою ЛИШЕ за
        # позицією. Порожній елемент теж передається — пропуск зсунув би
        # решту на одну позицію, і справа дістала б чужу шифру.
        reuse = any(leg.reuse_key for leg in convoy.legs)
        for leg in convoy.legs:
            out += ["--case", str(leg.pack), "--case-key", leg.plan.case_key,
                    "--name", leg.name]
            if seeded:
                out += ["--seed-seg", str(leg.seed) if leg.seed else ""]
            if reuse:
                # 🖨 Давніша адреса кадрів номера газети (`print_edition.legacy_frames`):
                # наглядач бере її, лише коли там рівно цей архів.
                out += ["--reuse-key", leg.reuse_key]
        if printing:
            # Друк читається лише конвеєром наглядача, а справа частинами туди
            # не йде: межа частини — понад будь-який номер чи том.
            out += ["--part-pages", str(PR.PART_PAGES)]
        out += ["--out-root", str(convoy.out_root),
                "--model", plan.model.name, "--voices", voices,
                "--assets", str(assets),
                "--expect-script", f"{RUNNER_ARCNAME}={runner_path()}",
                "--disk", str(convoy.disk_gb()),
                "--max-hours", repr(float(max_hours if max_hours is not None
                                          else MAX_HOURS_CAP)),
                "--prefer-cores", str(PREFER_CORES),
                # Чим везти дані: об'єктне сховище (якщо воно в людини є) або
                # сама машина. Вирішує наглядач — він єдиний знає, що
                # налаштовано; при засіві сховище обов'язкове.
                "--transport", "r2" if seeded else transport,
                "--out", str(plan_path)]
        if budget is not None:
            out += ["--budget", repr(float(budget))]
        if any(not leg.plan.case_key for leg in convoy.legs):
            # Шифри немає бодай у однієї справи — наглядач інакше відмовиться
            # від порожнього ключа. Прапорець заходовий, тож одна безіменна
            # тека знімає перевірку з усіх; це свідомо: сама перевірка — про
            # бібліотеку, а рішення «ця тека не архівна справа» вже ухвалила
            # людина.
            out.append("--key-not-in-library")
        # 🔴 Обчислені нами параметри йдуть ПЕРШИМИ, людські — після, бо
        # наглядач збирає їх у словник і останнє входження перемагає. Людина,
        # що набрала `-p lines_per_page=…`, мусить перекрити наш здогад.
        computed = PR.plan_params() if printing else [f"script={plan.script}"]
        # 🔴 ТИПОВА щільність, а не максимальна: це число йде у ВИБІР МАШИНИ
        # (темп, стеля часу, ціна тисячі сторінок). Максимум по черзі означав
        # би міряти ринок по найгустішій сторінці — 23.09.2026 саме так три
        # заходи поспіль дістали «ринок порожній», хоч машин було 87 зі 142.
        # Гроші так само лишаються на максимумі: вилку бюджету завищувати
        # безпечно, а стелю часу — ні.
        typical = convoy.lines_per_page_typical or convoy.lines_per_page
        if typical and not printing:
            computed.append(f"lines_per_page={typical}")
        # 🔴 Мінімум архітектури карти з маніфесту рушіїв (`rent_floor`). Тонкий
        # шлях ніс його в `Need`, а керований наглядачеві не передавав зовсім —
        # і 06.10.2026 той узяв два GTX 1080 (6.1) при мінімумі 7.0: інстанси
        # висіли в loading, OCR не почався. Наглядач читає ручку з `-p`.
        floor = None if printing else _rent_floor()
        if floor:
            computed.append(f"min_compute_cap={floor:g}")
        if seeded and convoy.dense_fleet and not printing:
            # 🔴 Флот один на всю чергу, тож щільніший ставимо лише коли
            # засіяні ВСІ справи й засів справді їде: сторінка без кешу рахує
            # геометрію повністю й задушила б шарди, яким дали вдвічі менше ядер.
            from nyshporka.htr.seg import CORES_PER_SHARD_SEEDED, GB_PER_SHARD_SEEDED

            computed += [f"cores_per_shard={CORES_PER_SHARD_SEEDED}",
                         f"vram_gb_per_shard={GB_PER_SHARD_SEEDED}"]
        given = {item.split("=", 1)[0] for item in params if "=" in item}
        for item in [*(c for c in computed if c.split("=", 1)[0] not in given), *params]:
            out += ["-p", item]
        if plan.max_price_usd_h:
            out += ["--max-price", str(plan.max_price_usd_h)]
        if pack_dir:
            # Де складач пакує архіви кадрів (типово — системний TEMP). Без
            # цього при повному диску TEMP відмова складача радить `--pack-dir`,
            # якого в нас не було.
            out += ["--pack-dir", str(pack_dir)]
        if upload_jobs:
            out += ["--upload-jobs", str(int(upload_jobs))]
        if max_usd_per_1000:
            # 🔴 Головний поріг вибору машини. Дефолт наглядача калібрований на
            # МЕТРИКАХ; щільний аркуш (сповідка, клірова) читається вдвічі
            # довше, і на ньому той поріг або відсікає весь ринок, або спиняє
            # захід на ціні посеред роботи — тобто виглядає як «машин немає»
            # там, де насправді замалий дозвіл.
            out += ["--max-usd-per-1000", str(max_usd_per_1000)]
        return out

    def no_seed(why_said: bool = True) -> None:
        if why_said:
            say("warning", _NO_SEED_WHY)
        res.notes.append(_NO_SEED_NOTE)

    if seeded and transport == "box":
        # Людина сказала «вези на машину» — її вибір сильніший за нашу
        # економію. Але ціна мусить бути названа, інакше мовчазна відмова від
        # засіву виглядає як безплатна.
        no_seed()
        seeded = False
    upload_known = [True]

    def run_plan(base: list[str]) -> bool:
        """Скласти план командою `base` — доставленим (`stage`) або для кошторису."""
        plan_path.unlink(missing_ok=True)
        if stage or not upload_known[0]:
            return not _run(base, env=env).returncode and plan_path.is_file()
        got = _run([*base, "--no-upload"], env=env, capture=True)
        out = f"{got.stderr or ''}\n{got.stdout or ''}"
        if got.returncode and "--no-upload" in out:
            # Наглядач старший за план без заливки — їдемо як доти, але кажемо,
            # чому кошторис знову чекає на аплінк.
            upload_known[0] = False
            say("warning", "⚠ наглядач не вміє складати план без заливки (gpuhire "
                           "застарий) — кадри заливаються ДО кошторису. Оновіть: "
                           "`nysh update`")
            return not _run(base, env=env).returncode and plan_path.is_file()
        if got.returncode:
            say("warning", out.strip()[-1500:])
        return not got.returncode and plan_path.is_file()

    cmd = make_cmd(seeded=seeded)
    say("plan", "складаємо план і веземо кадри в сховище наглядача" if stage else
                f"складаємо план для кошторису — кадри ({convoy.total_mb / 1000:.1f} ГБ) "
                f"не заливаємо, поїдуть на старті")
    if not run_plan(cmd):
        if not seeded or transport != "auto":
            raise GoRefused(f"план заходу не склався — див. вивід вище; тека {work}")
        # Сховища немає, а транспорт людина не називала — не відмовляємо, а
        # їдемо без засіву й кажемо ЦІНУ: сторінка коштуватиме ще й
        # сегментацію (замір 9.1 → 18.4 с/стор). Повтор безплатний: перевірка
        # транспорту в наглядача стоїть до будь-якої заливки.
        no_seed()
        cmd = make_cmd(seeded=False)
        if not run_plan(cmd):
            raise GoRefused(f"план заходу не склався — див. вивід вище; тека {work}")
    staged = stage or not upload_known[0]
    _check_engine(plan_path)

    # 3. правки, яких наглядач знати не може
    def cells_note(w: str) -> None:
        res.notes.append(w)
        say("warning", f"⚠ {w}")

    _patch_plan(plan_path, convoy, cells_note)
    if line := _auto_cells_line(plan_path, convoy):
        say("plan", line)

    # 4. передполіт: живі посилання й доступне сховище — ДО оренди. План для
    # кошторису його не проходить за побудовою: посилання ведуть у порожнечу.
    if staged:
        _preflight(gr, plan_path, env, say)

    # 5. кошторис — у того самого наглядача, який потім спиниться на бюджеті
    dry = _run([*gr, "htr", "supervise", "--plan", str(plan_path),
                "--dry-run", "--json"], env=env, capture=True)
    payload = _json_out(dry.stdout or "")
    if not payload:
        tail = (dry.stderr or dry.stdout or "").strip()[-300:]
        raise GoRefused(f"сухий прогін не дав кошторису (код {dry.returncode}): "
                        f"{tail}")
    pinned = pinned_machine(params)
    if pinned and payload.get("machine_id") != pinned:
        raise GoRefused(
            f"наглядач хмарних прогонів не закріплює машину {pinned} — оновіть пакет "
            f"оренди: `nysh update` (gpuhire ≥ 0.6.3) і повторіть, або приберіть "
            f"`--machine`. Оренди не було.")
    if wants_datacenter(params) and payload.get("datacenter_only") is not True:
        # Можливість, а не номер версії (як `_check_engine`): наглядач, що ручки
        # не знає, мовчки орендував би саме той домашній хост, від якого людина
        # відгороджувалась. Оренди ще не було.
        raise GoRefused(
            "наглядач хмарних прогонів не знає вибору лише датацентрів — оновіть "
            "пакет оренди: `nysh update` (gpuhire ≥ 0.6.3) і повторіть, або "
            "приберіть `--datacenter-only`.")
    est = estimate_from(payload)
    res.estimate = est.as_dict()
    say("estimate", est.human(), **est.as_dict())
    if est.quota:
        raise GoRefused(est.human(), verdict="search_quota")
    if est.empty:
        hint = ""
        if printing and not plan.max_price_usd_h:
            # 🖨 Друк уже пробує й домашні хости; лишається стеля ціни картки,
            # яку знімає лише явне число людини (рішення дослідника 22.10.2026).
            hint = (" Друк шукав і в датацентрах, і серед домашніх хостів. Підняти "
                    "стелю ціни картки: `--max-price 0.6` (за замовчуванням $0.365/год).")
        raise GoRefused(est.human() + hint, verdict="market_empty")
    delivery = payload.get("delivery")
    if isinstance(delivery, dict) and delivery.get("bytes"):
        res.estimate["delivery"] = delivery
        say("warning" if delivery.get("too_costly") else "delivery",
            str(delivery.get("human") or ""))
        if delivery.get("too_costly") and not delivery.get("accepted"):
            raise GoRefused(slow_delivery_refusal(delivery), verdict="slow_uplink")

    cost = est.cost
    carry_h = 0.0
    if isinstance(delivery, dict) and delivery.get("bytes"):
        # 🔴 Доставка — теж оренда: у вилку грошей і в стелю годин. Інакше
        # захід, що свідомо платить за перевезення, спинився б на бюджеті чи
        # дедлайні посеред читання — заплативши за кадри в дорозі й не
        # діставши сторінок. Години доставки не множаться на запас прогнозу:
        # вони заміряні, а не передбачені.
        if cost is not None:
            cost += float(delivery.get("usd") or 0.0)
        carry_h = float(delivery.get("hours") or 0.0)
    low = high = None
    if cost is not None:
        low, high = M.budget_fork(cost, density_known=est.lines_per_page is not None)
    hours = max_hours if max_hours is not None else (
        M.max_hours_for(est.hours) + math.ceil(carry_h) if est.hours is not None
        else MAX_HOURS_CAP)
    return Prepared(session=session, plan_path=plan_path, env=env, gr=list(gr),
                    est=est, cost=cost, fork_low=low, fork_high=high, hours=hours,
                    assets=assets, plan_cmd=tuple(cmd), staged=staged)


def _check_engine(plan_path: Path) -> None:
    """🔴 Наглядач мусить везти на бокс середовище рушіїв з нашого маніфесту.

    Старий (gpuhire < 0.6) файла вимог в ассетах не бачить, бокс поставив би
    власний пін kraken, і раннер там не стартував би — після оплаченого
    холодного старту. Перевіряється сама можливість, а не номер версії:
    наглядач буває й чужою збіркою з PATH.
    """
    from nyshporka.cloud.go import GoRefused

    if _plan_is_print(plan_path):
        if not _plan_carries_print(plan_path):
            # 🖨 Старий наглядач параметр `engine` пропустив би мовчки й прогнав
            # газети рукописним рушієм — тобто заплатили б за склеєні колонки.
            raise GoRefused(
                "наглядач хмарних прогонів не вміє друк: план не несе рушія друку. "
                "Оновіть: `nysh update` (пакет оренди `gpuhire` з рушієм друку) і "
                "повторіть. Оренди не було.")
        return
    if not _plan_carries_engine(plan_path):
        raise GoRefused(
            "наглядач хмарних прогонів застарий: план не везе на машину середовище "
            "рушіїв (kraken з маніфесту), і раннер на боксі не стартував би. "
            "Оновіть: `nysh update` (пакет оренди `gpuhire` ≥ 0.6.1) і повторіть.")


#: Куди стукати, щоб дізнатись, чи є в машини мережа взагалі (TCP, без HTTP).
NET_PROBE = ("1.1.1.1", 443)
#: Скільки чекати, поки мережа повернеться, перед повтором кроку, с.
NET_WAIT_SEC = 600.0
NET_POLL_SEC = 15.0
#: Спроб кроку доставки разом із першою.
STAGE_ATTEMPTS = 3


def _net_up(timeout: float = 5.0) -> bool:
    """Чи є в цієї машини вихід у мережу. Лише TCP-з'єднання, без даних."""
    import socket

    try:
        with socket.create_connection(NET_PROBE, timeout=timeout):
            return True
    except OSError:
        return False


def _wait_net(say: Callable[..., None]) -> bool:
    """Дочекатись мережі (до `NET_WAIT_SEC`). True — є; False — не повернулась."""
    if _net_up():
        return True
    say("plan", f"мережі немає — чекаю до {int(NET_WAIT_SEC // 60)} хв, поки повернеться; "
                f"оренди ще не було")
    deadline = time.monotonic() + NET_WAIT_SEC
    while time.monotonic() < deadline:
        time.sleep(NET_POLL_SEC)
        if _net_up():
            say("plan", "мережа є — повторюю")
            return True
    return False


def _with_net_retry(step: Callable[[], bool], what: str,
                    say: Callable[..., None]) -> bool:
    """Крок доставки, що ходить у мережу, — з повтором на обрив.

    🔴 20.10.2026: ноутбук вийшов з мережі, і друга черга партії не стартувала
    з «план заходу не доставився», хоча повтор тієї самої команди все
    дочитав. Повтор безпечний: план перебудовується, а залите раніше вдруге
    не їде (`already_in_bucket`). Причину збою з виводу складача не вгадуємо —
    питаємо саму мережу: її немає — чекаємо й повторюємо; є — ще одна спроба
    на короткий обрив, а далі справжня відмова відмовляє, як і була.
    Там, де мережу заборонено (`NYSHPORKA_NO_NETWORK`), — одна спроба.
    """
    from nyshporka.sources.http import offline

    attempts = 1 if offline() else STAGE_ATTEMPTS
    for attempt in range(1, attempts + 1):
        if step():
            return True
        if attempt == attempts:
            break
        if not _wait_net(say):
            say("plan", f"мережа не повернулась за {int(NET_WAIT_SEC // 60)} хв")
            return False
        say("plan", f"{what}: спроба {attempt + 1} з {STAGE_ATTEMPTS}")
    return False


def _preflight(gr: Sequence[str], plan_path: Path, env: dict[str, str],
               say: Callable[..., None] | None = None) -> None:
    from nyshporka.cloud.go import GoRefused

    def step() -> bool:
        return not _run([*gr, "htr", "preflight", str(plan_path)], env=env).returncode

    if not _with_net_retry(step, "передполіт", say or (lambda *_: None)):
        raise GoRefused("передполіт не пройшов (посилання або сховище) — "
                        "див. вивід вище; оренди не було. Якщо зникала мережа — "
                        "повторіть ту саму команду: залите вдруге не їде")


def stage(p: Prepared, convoy: Convoy, say: Callable[..., None]) -> Prepared:
    """Доставити план, складений для кошторису: залити кадри й ассети, передполіт.

    Тією самою командою складача, що й план для кошторису (рішення про засів
    уже ухвалене), тож справи, імена й засів ті самі. Залитого раніше
    наглядач не заливає вдруге (`already_in_bucket`): повторний старт тієї
    самої справи везе лише змінене.
    """
    from nyshporka.cloud.go import GoRefused

    if p.staged:
        return p
    say("plan", f"заливаємо кадри ({convoy.total_mb / 1000:.1f} ГБ) і ассети в "
                f"сховище наглядача; залите раніше вдруге не їде")
    def deliver() -> bool:
        p.plan_path.unlink(missing_ok=True)
        return not _run(list(p.plan_cmd), env=p.env).returncode and p.plan_path.is_file()

    if not _with_net_retry(deliver, "доставка плану", say):
        raise GoRefused(f"план заходу не доставився — див. вивід вище; тека "
                        f"{p.plan_path.parent}; оренди не було. Якщо зникала мережа — "
                        f"повторіть ту саму команду: залите вдруге не їде")
    _check_engine(p.plan_path)
    _patch_plan(p.plan_path, convoy)
    _preflight(p.gr, p.plan_path, p.env, say)
    return replace(p, staged=True)


def start(p: Prepared, convoy: Convoy, res: GoResult, say: Callable[..., None], *,
          budget: float, max_hours: float, max_rents: int = 0,
          batch: str = "") -> None:
    """Віддати складений захід відчепленому наглядачеві.

    `res` несе вилку й бюджет, які ляжуть у запис кожної справи; `batch` — id
    партії, якщо черга їде в ній.
    """
    from nyshporka.cloud.go import GoRefused

    # План для кошторису доставляється тут, ПІСЛЯ рішення про гроші й до запису
    # заходу: збій заливки — відмова без оренди, і записувати нема що.
    p = stage(p, convoy, say)
    session, plan_path, env, gr = p.session, p.plan_path, p.env, p.gr
    high, hours = budget, max_hours
    # 6. наглядач у фон
    res.rented = True
    # 🔴 Запис ПЕРЕД стартом, а не після. Між пуском наглядача й записом стану
    # ми можемо померти (Ctrl+C, обрив, повний диск) — і тоді захід іде, а для
    # нас його не існує: наступна команда тієї самої справи чесно візьме ДРУГУ
    # машину під ту саму роботу. Невдалий старт прибирає запис за собою.
    _remember(convoy, res, session=session, plan_path=plan_path, batch=batch)
    launched = _run([*gr, "htr", "supervise", "--plan", str(plan_path),
                     "--detach", "--session", session,
                     # 🔴 Повна точність, а не `:.2f`/`:.0f` (аудит 29.09.2026):
                     # наглядач читає float і вважає 0 «не перекривати», тож
                     # `--max-hours 0.4` їхав як «0» і захід жив 14 год плану.
                     "--budget", repr(float(high)), "--max-hours", repr(float(hours)),
                     *(["--max-rents", str(int(max_rents))] if max_rents else [])],
                    env=env)
    if launched.returncode:
        # 🔴 Запис НЕ видаляємо. «Не стартував» тут означає лише те, що
        # наглядач не показав свого стану за відведений час, — а процес при
        # цьому може бути живий і піти орендувати машину. Видалений запис
        # зробив би таку оренду невидимою для `state`, `stop` і наступного
        # `go`, тобто нікому не підзвітною; лишений — щонайгірше зайвий рядок
        # у переліку, який людина закриє `stop --force`.
        #
        # 🔴 І фаза лишається «running», а не «failed». Закрита фаза робила
        # запис невидимим для `find_live` і `ST.live()` — тобто рівно для
        # наступного `go`, який брав другу машину під ту саму справу, поки
        # перший наглядач міг уже орендувати свою (аудит 29.09.2026). Відкрита
        # фаза веде `go` питати наглядача, а його мовчання — це відмова.
        for run_id in convoy.run_ids:
            st = ST.load(run_id)
            if st is None:
                continue
            st.why = (f"наглядач {session} не доповів про старт (код "
                      f"{launched.returncode}); якщо він усе-таки живий — "
                      f"машина на ньому")
            st.note("detach_unclear", st.why)
            ST.save(st)
        raise GoRefused(
            f"наглядач не доповів про старт (код {launched.returncode}). "
            f"Найімовірніше машини не брали — але переконайтесь: "
            f"`nysh cloud rent status`. Якщо там щось тарифікується, захід "
            f"живий: `nysh cloud state {convoy.run_ids[0]}`.")
    res.verdict = "detached"
    queue = (f" черга з {len(convoy.legs)} справ: {convoy.label()}."
             if len(convoy.legs) > 1 else "")
    res.why = (f"наглядач {session} пішов у фон: орендує машину, читає, забирає "
               f"результат і гасить оренду сам.{queue}")
    for case in res.cases:
        case.verdict = "detached"
    first = convoy.run_ids[0]
    say("detached", f"▶ {session} — стан: `nysh cloud state {first}`, "
                    f"спинити: `nysh cloud stop {first}`")
    _tell_how_detached(session, convoy, res, say)


#: Ознаки способу, що НЕ переживе пісочницю агента (gpurunner ≥ 0.8.1 пише
#: спосіб у стан наглядача, `detached_how`).
_FRAGILE_DETACH = ("setsid",)


def _tell_how_detached(session: str, convoy: Convoy, res: GoResult,
                       say: Callable[..., None]) -> None:
    """Сказати, ЯК наглядача відчепили, — і чи переживе він пісочницю агента.

    🔴 14.10.2026: агент Codex запустив `cloud go` з пісочниці, вердикт був
    `detached`, а пісочниця після виклику вбила наглядача разом із собою —
    бокси горіли без нагляду. Старт це не ловить і не може зловити: наглядач
    живий рівно до кінця виклику. Тому спосіб відчеплення стоїть у рядку
    `detached` і в записі заходу: setsid тут — пряме попередження. Старий
    наглядач способу не пише — тоді мовчимо, а не вгадуємо.
    """
    try:
        how = str(state_of_session(session).get("detached_how") or "")
    except Exception:
        return
    if not how:
        return
    for run_id in convoy.run_ids:
        st = ST.load(run_id)
        if st is not None:
            st.note("detached_how", how)
            ST.save(st)
    say("detached", f"  відчеплено: {how}")
    if any(mark in how for mark in _FRAGILE_DETACH):
        warn = ("⚠ наглядач відчеплений setsid: якщо цей виклик ішов із пісочниці "
                "агента, він загине разом із нею, а машина лишиться горіти. "
                f"Перевірте ОКРЕМИМ викликом `nysh cloud state {convoy.run_ids[0]}`; "
                "`cloud go` запускають поза пісочницею.")
        say("detached", warn)
        res.why += " " + warn


def _workdir() -> Path:
    from nyshporka.core.workspace import workspace

    return workspace().derived / "cloud" / "supervised"


def _auto_cells_line(plan_path: Path, convoy: Convoy) -> str:
    """Що хмара зробить, упізнавши бланк, — за тим, що справді лягло у ПЛАН.

    Старий пакет оренди `form_watch` не везе, і обіцянка за самим рішенням (`Leg.watch`)
    була б хибною."""
    if not any(leg.watch == "auto" for leg in convoy.legs):
        return ""
    cases = json.loads(plan_path.read_text(encoding="utf-8")).get("cases") or []
    if any((c.get("params") or {}).get("form_watch") == "auto" for c in cases):
        return ("📋 упізнає хмара друкований бланк актів, поки читає, — додасть клітинки сама "
                "(+30–40 % часу на щільних сторінках такої справи); вимкнути — "
                "`--no-cells-auto`")
    return ("📋 цей пакет оренди не вміє додавати клітинки сам: є в справі друкований бланк "
            "актів — `--form-cells`")


def _patch_plan(plan_path: Path, convoy: Convoy,
                note: Callable[[str], None] | None = None) -> None:
    """Правки, яких складач плану зробити не може.

    🔴 `case_dir` — ОРИГІНАЛЬНА тека кадрів КОЖНОЇ справи: у мету прогону має
    лягти вона, бо кроп зі стиснутої копії вдвічі дрібніший, а дивиться на
    нього око. Підставити один оригінал усім справам не можна — на партії це
    означало б, що кропи ріжуться з чужої книги.
    `post_fetch` — облік цього простору абсолютними шляхами: відчеплений
    процес не має ні нашого PATH, ні нашої робочої теки.
    📋 `form_cells` у `params` КОЖНОЇ справи — голос клітинок для неї (`Leg.cells`),
    коли наглядач це вміє (позначка `form_cells_case`). Інакше лишається один
    перемикач на захід, і `note` каже, що мішана черга читатиме клітинки всюди.
    """
    data = json.loads(plan_path.read_text(encoding="utf-8"))
    cases = data.get("cases") or []
    by_name = {leg.name: leg for leg in convoy.legs}
    per_case = bool(data.get("form_cells_case"))
    watch = bool(data.get("form_watch_case"))
    if any(getattr(leg, "vertical", False) for leg in convoy.legs) and not data.get(
            "vertical_case"):
        from nyshporka.cloud.go import GoRefused

        # Старий пакет оренди параметр мовчки пропустив би: гроші пішли б, а голосу немає.
        raise GoRefused("пакет оренди не вміє письма боком (`--vertical`): оновіть його "
                        "(`nysh update`) або запустіть із `--no-vertical`")
    for i, case in enumerate(cases):
        leg = by_name.get(str(case.get("name") or ""))
        if leg is None and i < len(convoy.legs):
            # Наглядач лишає порядок справ таким, яким ми його дали, тож
            # позиція — надійний запасний ключ.
            leg = convoy.legs[i]
        if leg is not None:
            from nyshporka.cloud.verify import frames_in
            from nyshporka.htr_store import lasting_case_dir

            # Тимчасова тека (стейджинг агента) помре — у мету йде тека справи.
            case["case_dir"] = lasting_case_dir(
                leg.source, leg.plan.case_key, [f.name for f in frames_in(leg.source)])
            cells = getattr(leg, "cells", None)
            if per_case and cells is not None:
                own = case.get("params")
                own = dict(own) if isinstance(own, dict) else {}
                own["form_cells"] = "1" if cells else "0"
                if watch and leg.watch:
                    own["form_watch"] = leg.watch
                case["params"] = own
            if getattr(leg, "vertical", False):
                own = case.get("params")
                case["params"] = {**(own if isinstance(own, dict) else {}), "vertical": "1"}
    decided = [c for c in (getattr(leg, "cells", None) for leg in convoy.legs)
               if c is not None]
    if note is not None and not per_case and any(decided) and not all(decided):
        # Старий наглядач рішення справи не довезе: заходовий перемикач увімкне
        # клітинки й тим справам черги, де їх ніхто не просив.
        note(f"наглядач не везе рішення про клітинки по справах — їх дістануть усі "
             f"{len(convoy.legs)} справ черги, хоча просили {sum(decided)}. Оновіть "
             f"пакет оренди (`nysh update`), розділіть чергу або зніміть `--no-form-cells`")
    from nyshporka.cloud import printed as PR

    printing = PR.is_print(convoy.legs[0].plan.script)
    # 🖨 Друк поза виданнями (`--not-an-edition`) обліку видань не має: ні
    # перепризначення тек номерів, ні збирання років після забору.
    plain = printing and all(PR.is_plain(leg.plan.case_key) for leg in convoy.legs)
    if printing and not plain:
        # Видання знає номери за іменем прогону, а теку виходу дає лише план:
        # наглядач кладе текст за власним slug-ім'ям справи.
        from nyshporka import print_edition as PE

        PE.repoint({leg.name: str(case.get("out_dir") or "")
                    for leg, case in zip(convoy.legs, data.get("cases") or [], strict=False)
                    if case.get("out_dir")})
    hooks = ([] if plain else print_fetch_hooks() if printing
             else post_fetch_hooks([leg.name for leg in convoy.legs]))
    if hooks:
        data["post_fetch"] = hooks
    if data.get("on_exit_hooks"):
        exit_hooks = on_exit_hooks()
        if exit_hooks:
            data["on_exit"] = exit_hooks
    plan_path.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                         encoding="utf-8")


def on_exit_hooks() -> list[dict[str, Any]]:
    """Закриття НАШИХ записів заходу самим наглядачем — на його виході.

    🔴 Запис заходу — знімок хвилини відчеплення, і доти його закривав лише
    той, хто питав наглядача (24.11.2026 — 2277 завершених заходів «читає»).
    Наглядач, що вміє `on_exit` (позначка `on_exit_hooks` у плані), кличе цю
    команду за будь-якого вердикту, після останнього запису свого стану;
    `{session}` він підставляє сам. Одна команда на сесію, не на справу:
    кожен старт `nysh` — секунди, а в черзі сотні справ.

    `--gpurunner` — коли адресу наглядача нам дали ззовні (`NYSH_GPURUNNER`):
    відчеплений процес її не успадковує, і без неї команда спитати не мала б
    чим, тобто мовчки нічого б не закрила.
    """
    from nyshporka.core.workspace import WorkspaceError, workspace

    exe = nysh_exe()
    if not exe:
        return []
    try:
        root = str(workspace().hub)
    except WorkspaceError:
        return []
    cmd = [exe, "cloud", "settle", "--session", "{session}"]
    named = os.environ.get("NYSH_GPURUNNER", "").strip()
    if named:
        cmd += ["--gpurunner", named]
    return [{"cmd": cmd, "cwd": root, "timeout_sec": 300}]


def settle_session(session: str) -> dict[str, Any]:
    """Закрити записи заходу однієї сесії за словом її наглядача.

    Без закриття за віком: кличе сам наглядач на виході, і відповідь у нього є.
    """
    # Закриваються лише відкриті записи, а вони — підмножина живих.
    runs = [s for s in ST.live() if s.supervisor == session]
    return settle_open(runs, age_close_sec=None)


def _remember(convoy: Convoy, res: GoResult, *, session: str,
              plan_path: Path, batch: str = "") -> None:
    """Записати захід так, щоб `nysh cloud state|stop` знали, кого питати.

    🔴 Запис на КОЖНУ справу, а не один на захід. Ідентифікатор справи
    детермінований, і саме за ним повторна команда тієї самої справи знаходить
    свою роботу; сховавши партію під спільним іменем, ми зробили б так, що
    `nysh cloud go <справа з партії>` не бачить живого заходу й бере ДРУГУ
    машину під те, що вже читається.

    🔴 `box` лишається порожнім навмисно: машину бере й гасить наглядач, і
    вигаданий запис про неї означав би, що Нишпорка спробує погасити чужу
    оренду, про яку знає лише з чуток.
    """
    ids = list(convoy.run_ids)
    for leg in convoy.legs:
        plan = leg.plan
        st = ST.RunState(
            run_id=plan.run_id, case_dir=str(plan.case_dir), case_key=plan.case_key,
            out_dir=str(plan.out_dir), backend=plan.backend,
            supervisor=session, supervisor_plan=str(plan_path),
            frames_total=plan.frames, phase="running", bills=False,
            source_dir=str(plan.source_dir or ""),
            siblings=[i for i in ids if i != plan.run_id],
            fork_low=res.fork_low, fork_high=res.fork_high,
            budget_usd=res.budget_usd, max_hours=res.max_hours, batch=batch,
            project=P.tag())
        st.note("detach", f"наглядач {session}"
                          + (f", разом із {len(ids) - 1} іншими справами"
                             if len(ids) > 1 else ""))
        ST.save(st)


# ── стан і зупинка відчепленого заходу ──────────────────────────────────────
def find_live(run_ids: Iterable[str]) -> tuple[ST.RunState, dict[str, Any]] | None:
    """Відчеплений захід цієї ж роботи, який ЩЕ ЙДЕ, — разом зі станом наглядача.

    🔴 Питається наглядач, а не наш запис. Наш запис — знімок хвилини, коли ми
    відчепились, і він однаково каже «running» і про живу роботу, і про ту, що
    скінчилась три години тому. Друга машина під ту саму справу коштує рівно
    стільки ж, скільки перша.
    """
    for run_id in sorted(run_ids):
        try:
            st = ST.load(run_id)
        except Exception:
            continue
        if st is None or not st.supervisor or st.phase in ("done", "failed"):
            continue
        data = state_of(st)
        if not data:
            # 🔴 Мовчання — не «заходу немає». Наглядач міг саме перезаписувати
            # свій стан, його програма могла не знайтись, вивід міг зіпсуватись
            # — а машина при цьому працює. Розв'язувати цю неоднозначність на
            # користь оренди означає платити за ту саму справу двічі, тож
            # вважаємо захід живим і віддаємо рішення людині.
            return st, {}
        if not finished(data):
            return st, data
        if data:
            # Наглядач завершився, а наш запис лишився відкритим — закриваємо
            # його зараз, інакше він мулятиме очі в кожному `nysh cloud state`.
            absorb(st, data)
    return None


#: Фази наглядача, після яких він уже нічого не робить.
DONE_PHASES = ("done", "failed", "finished", "stopped")


def finished(data: dict[str, Any]) -> bool:
    """Чи наглядач уже все — за його власним словом."""
    phase = str(data.get("phase") or "")
    return bool(data.get("verdict")) or (phase in DONE_PHASES and phase != "")


def _my_case(st: ST.RunState, data: dict[str, Any]) -> dict[str, Any] | None:
    """Рядок ЦІЄЇ справи у стані наглядача.

    🔴 Шукається за іменем прогону чи текою виходу, а не береться найбільший.
    Доти тут стояв `max(pages_done)` по всіх справах — на одній справі це те
    саме число, а на черзі запис справи A показував би сторінки справи C: люди
    й агенти читали б чужий поступ як свій і вирішували б за ним, коли забирати
    результат.
    """
    rows = [c for c in (data.get("cases") or []) if isinstance(c, dict)]
    if not rows:
        return None
    name = Path(st.out_dir).name if st.out_dir else ""
    for row in rows:
        if name and str(row.get("case") or row.get("name") or "") == name:
            return row
        out = str(row.get("out_dir") or "")
        if out and st.out_dir and Path(out) == Path(st.out_dir):
            return row
    # Захід на одну справу: ім'я могло змінитись (перейменована тека), але
    # плутати нема з чим.
    return rows[0] if len(rows) == 1 else None


def _epoch(value: object) -> float:
    """ISO-час наглядача → епоха; не час — 0."""
    from datetime import datetime

    if not isinstance(value, str) or not value:
        return 0.0
    try:
        return datetime.fromisoformat(value).timestamp()
    except ValueError:
        return 0.0


def absorb(st: ST.RunState, data: dict[str, Any], *,
           stamped: list[Path] | None = None) -> ST.RunState:
    """Перенести підсумок наглядача в наш запис заходу.

    🔴 Без цього завершений захід назавжди лишається в переліку як «читає з
    нуля сторінок»: наш запис — знімок хвилини відчеплення, і сам себе він не
    оновить ніколи, бо роботу вів не наш процес.
    """
    verdict = str(data.get("verdict") or "")
    mine = _my_case(st, data)
    if mine is not None:
        st.pages_done = max(st.pages_done, int(mine.get("pages_done") or 0))
    raw_budget = data.get("budget")
    budget: dict[str, Any] = raw_budget if isinstance(raw_budget, dict) else {}
    spent = M.as_number(budget.get("spent_usd"))
    # 🔴 Часи оренди — з наглядача (gpuhire ≥ 0.7 віддає `budget.rent_started`
    # і `rent_ended`, UTC). Доти тут стояли мить відчеплення й мить забору, а
    # без `spent_usd` — нулі: тривалість оренди з запису справи не читалась.
    started_at = _epoch(budget.get("rent_started"))
    ended_at = _epoch(budget.get("rent_ended"))
    if started_at:
        st.rent_started = started_at
        st.run_started = st.run_started or started_at
    if ended_at:
        st.rent_ended = ended_at
    if spent is not None:
        # Лічильник оренди веде наглядач, і його число — єдине справжнє: своєї
        # машини ми тут не бачили жодної секунди. Старий наглядач часів не
        # віддає — тоді лишається наближення: відчеплення й забір.
        st.rent_started = st.rent_started or st.started
        st.rent_ended = st.rent_ended or time.time()
        st.box = {**st.box, "price_usd_h": 0.0, "spent_usd": spent}
    st.why = str(data.get("why") or verdict or "наглядач завершився")
    # 🔴 «Погашено» — лише коли наглядач сам так каже. Вердикт `orphaned` і
    # прохання до людини означають протилежне: машина могла лишитись живою, і
    # саме тоді запис мусить світитись у переліку, а не виглядати закритим.
    st.released = not (verdict == "orphaned"
                       or bool(data.get("human_action_required")))
    st.verdict = verdict if verdict in ST.VERDICTS else (
        "ok" if verdict == "ok" else "failed")
    st.phase = "done" if st.verdict in ("ok", "cancelled") else "failed"
    # Прочитане приїхало з машини — підписуємо прогін тим, хто замовив захід.
    if st.out_dir:
        from nyshporka.htr_store import stamp_project

        with contextlib.suppress(Exception):
            if stamp_project(Path(st.out_dir), P.tag_of(st.project)) and stamped is not None:
                # Мета змінилась — штамп свіжості в сторі тексту теж: хто
                # закриває записи пачкою, той і доганяє стор (`settle_open`).
                stamped.append(Path(st.out_dir))
    return ST.save(st)


def _restore_freshness(out_dirs: list[Path]) -> int:
    """Догнати стор тексту по прогонах, чию мету підписав `absorb`.

    🔴 Підпис проєкту дописує поле в мету прогону, а штамп свіжості стору
    рахується з її розміру й часу: прогін, щойно проіндексований обліком
    наглядача (`post_fetch`), ставав «застарілим». 24.11.2026 закриття 852
    записів дало 1224 застарілі прогони описів ф.442. Прогонів тут небагато й
    вони щойно читані — догін точковий, без злиття сегментів.
    """
    if not out_dirs:
        return 0
    from nyshporka.cloud.verify import voice_dirs
    from nyshporka.search import store as TS

    if not TS.exists():
        return 0
    names = sorted({d.name for o in out_dirs for d in (o, *voice_dirs(o)) if d.is_dir()})
    return sum(1 for _ in TS.ensure_all(names, optimize=False))


#: Відчеплений захід, старший за це і без жодної відповіді наглядача, —
#: завершений (рішення дослідника 03.11.2026: «все що більше 72 год це все
#: закінчено»). Рахується від `started`: `updated` рухає кожен `save`.
AGE_CLOSE_SEC = 72 * 3600


def close_by_age(st: ST.RunState, *, age_h: float) -> ST.RunState:
    """Закрити запис, про який наглядач уже нічого не каже.

    Вердикт не вигадується: його немає, і «ok» тут було б неправдою.
    """
    st.note("closed_by_age", f"наглядач {st.supervisor} мовчить, захід старший "
                             f"за {age_h:.0f} год — закрито за віком")
    st.why = st.why or "закрито за віком: наглядач про захід нічого не каже"
    st.phase = "done"
    return ST.save(st)


def settle_open(runs: Iterable[ST.RunState], *,
                timeout: float = 20.0,
                age_close_sec: float | None = AGE_CLOSE_SEC,
                now: float | None = None) -> dict[str, Any]:
    """Закрити записи відчеплених заходів, чиї наглядачі вже доповіли підсумок.

    🔴 Запис заходу — знімок хвилини відчеплення, і сам себе він не оновить.
    Закривали його лише `cloud state <захід>` та повторний запуск тієї самої
    справи, а перелік (`cloud state`, екран «Хмара») наглядачів не питав. Тож
    кожен захід, результат якого забрали іншим шляхом, лишався «читає» назавжди:
    22.10.2026 таких було 4336 із 4685, найстаріші з 21.09, хоча всі 478
    наглядачів давно доповіли «прогнано повністю». 24.11.2026 — знову 2277:
    консольний `cloud state` цієї функції не кликав.

    Питається кожна сесія один раз, на всі її справи. Наглядач, що ВІДПОВІВ
    «ще працюю», лишає запис відкритим за будь-якого віку: черга на сотні справ
    законно йде понад три доби. Наглядач, що відповів порожньо (стану сесії в
    нього немає), лишає запис відкритим, поки той молодший за `age_close_sec`;
    старший — закривається за віком (`closed_by_age`). Таймаут і зіпсований
    вивід — не відповідь: такий запис лишається відкритим за будь-якого віку. Коли
    наглядача спитати нічим (`unreachable`), за віком не закривається нічого:
    тоді мовчання — наша вада, а не його.
    """
    now = time.time() if now is None else now
    open_ = [s for s in runs if s.supervisor and s.phase not in ("done", "failed")]
    by_session: dict[str, list[ST.RunState]] = {}
    for s in open_:
        by_session.setdefault(s.supervisor, []).append(s)
    asked = settled = running = silent = aged = failed = 0
    unreachable = ""
    stamped: list[Path] = []
    for session, recs in by_session.items():
        try:
            data = state_of_session(session, timeout=timeout)
        except SupervisorMissing as exc:
            unreachable = str(exc)
            break
        except Exception:
            # 🔴 Таймаут чи зіпсований вивід — НЕ мовчання: на завантаженій
            # машині живий наглядач відповідає повільно, а закритий за віком
            # запис `find_live` уже не бачить — повторний `cloud go` узяв би
            # другу машину під ту саму справу. Запис лишається відкритим.
            failed += len(recs)
            continue
        asked += 1
        if data and finished(data):
            for st in recs:
                absorb(st, data, stamped=stamped)
                settled += 1
            continue
        if data:
            running += len(recs)
            continue
        silent += len(recs)
        if age_close_sec is None:
            continue
        for st in recs:
            age = now - (st.started or st.updated or now)
            if not st.needs_release and age > age_close_sec:
                close_by_age(st, age_h=age / 3600)
                aged += 1
    reindexed, reindex_error = 0, ""
    try:
        reindexed = _restore_freshness(stamped)
    except Exception as exc:  # стор зайнятий чи битий — записи однаково закрито
        reindex_error = f"{type(exc).__name__}: {exc}"
    return {"open": len(open_), "sessions": len(by_session), "asked": asked,
            "settled": settled, "running": running, "silent": silent,
            "failed": failed, "aged": aged, "unreachable": unreachable,
            "reindexed": reindexed, "reindex_error": reindex_error}


def state_of(st: ST.RunState) -> dict[str, Any]:
    """Стан заходу в наглядача. Порожньо — спитали, а відповіді немає.

    🔴 «Наглядач мовчить» і «нема чим його спитати» — різні речі, і зводити їх
    до одного порожнього словника не можна. Тут це коштувало пів години:
    `nysh` із середовища, де пакета оренди немає (наприклад `.venv` чужого
    проєкту, який кличе Нишпорку обгорткою), не міг навіть спитати — а команда
    казала «наглядач не відповідає: він міг завершитись або впасти», поки
    наглядач читав справу. Тому причина «спитати нічим» іде нагору винятком, і
    вирішує викликач: він знає, чи є в нього що сказати людині натомість.
    """
    if not st.supervisor:
        return {}
    return state_of_session(st.supervisor)


def state_of_session(session: str, *, timeout: float | None = None) -> dict[str, Any]:
    """Стан наглядача за ІМЕНЕМ сесії — незалежно від того, куди тепер вказує
    запис справи (див. `batch.queue_states`).

    `timeout` — для того, хто питає багатьох (`rent status`): вичерпаний дає
    `subprocess.TimeoutExpired`, і викликач кладе захід у «спитати не вдалось».
    """
    gr = gpurunner_cmd()
    done = _run([*gr, "htr", "state", "--session", session, "--json"],
                env=_env(session, gr[0] if len(gr) == 1 else sys.executable),
                capture=True, timeout=timeout)
    return _json_out(done.stdout or "")


@dataclass(frozen=True)
class StopResult:
    """Чим скінчилась спроба спинити відчеплений захід."""

    ok: bool
    #: Що сказав наглядач — ЦІЛКОМ, не останній рядок.
    said: str
    #: Чи вбито самого наглядача (тоді машину нікому гасити).
    killed: bool = False
    #: Машина, про яку знав наглядач, — щоб людині було що шукати в кабінеті.
    machine: str = ""


def ask_cells(st: ST.RunState, cases: list[str]) -> tuple[bool, str]:
    """Попросити наглядача ввімкнути клітинки бланка живому заходу: (вдалось, що сказав).

    Без `cases` — усі справи заходу, де бокс упізнав бланк."""
    gr = gpurunner_cmd()
    done = _run([*gr, "htr", "cells", "--session", st.supervisor,
                 *(x for c in cases for x in ("--case", c))],
                env=_env(st.supervisor, gr[0] if len(gr) == 1 else sys.executable),
                capture=True)
    said = "\n".join(t.strip() for t in (done.stdout, done.stderr) if t and t.strip())
    if done.returncode and "No such command" in said:
        said = "пакет оренди клітинок на ходу ще не вміє — оновіть його: nysh update"
    return done.returncode == 0, said


def cells_lines(data: dict[str, Any], run_id: str) -> list[str]:
    """Рядки про клітинки бланка зі стану наглядача — для `nysh cloud state`."""
    rows = (data.get("cells") or {}).get("cases") if isinstance(data.get("cells"), dict) else None
    out: list[str] = []
    for name, row in (rows or {}).items():
        state, hint = row.get("state"), row.get("hint") or []
        read, pages = int(row.get("read") or 0), int(row.get("pages") or 0)
        if state == "on" and data.get("verdict") and read < pages:
            state = "partial"       # захід скінчено, дочитувати вже нікому
        if state == "on":
            why = "бланк упізнано під час читання, клітинки" if hint else "клітинки бланка"
            out.append(f"📋 {name}: {why} — {row.get('read') or 0} з "
                       f"{row.get('pages') or '?'} сторінок")
        elif state == "partial":
            out.append(f"⚠ {name}: клітинки є лише на {row.get('read') or 0} з "
                       f"{row.get('pages') or '?'} сторінок, справу вже закрито. "
                       f"Дочитати: nysh cloud go <справа> --form-cells --rerun")
        elif state == "unsupported":
            out.append(f"⚠ {name}: читач цього заходу клітинок на ходу не вміє")
        elif state == "late" or (len(hint) == 2 and (row.get("closed") or data.get("verdict"))):
            out.append(f"⚠ {name}: бланки прочитано без клітинок, справу вже закрито. "
                       f"Дочитати: nysh cloud go <справа> --form-cells --rerun")
        elif len(hint) == 2:
            out.append(f"⚠ {name}: друковані бланки актів на {hint[0]} з {hint[1]} сторінок, "
                       f"а клітинки не читаються. Додати зараз: nysh cloud cells {run_id}")
    return out


def stop(st: ST.RunState, *, force: bool = False) -> StopResult:
    """Спинити відчеплений захід.

    🔴 За замовчуванням — ГРАЦІЙНО: ми просимо наглядача ЗГОРНУТИ захід, і він
    робить це тим самим шляхом, яким завершує роботу на стелі грошей: спиняє
    читання, забирає прочитане, звіряє повноту, гасить оренду. Убити його —
    означає лишити машину живою без нікого, хто її погасить, бо гасити її нам
    нічим: у нашому записі її немає й бути не може.

    ⚠ Просити «спинити раннер» (`quiesce`) для цього не годиться: раннер
    справді спиняється, але наглядач про це не знає й далі чекає прогресу —
    виміряно на живому заході 20.09.2026, машина тарифікувалась далі.

    `force` лишає саме цей — дорогий — шлях, і викликач мусить сказати про
    наслідки людині. Порядок «забрати → звірити → погасити» тут не обходиться,
    а делегується тому, хто його й виконує.
    """
    if not st.supervisor:
        return StopResult(False, "це не відчеплений захід")
    try:
        gr = gpurunner_cmd()
    except SupervisorMissing as exc:
        return StopResult(False, str(exc))
    box = state_of(st).get("box")
    machine = str((box or {}).get("instance_id") or "") if isinstance(box, dict) else ""
    verb = "stop" if force else "wrap-up"
    done = _run([*gr, "htr", verb, "--session", st.supervisor],
                env=_env(st.supervisor, gr[0] if len(gr) == 1 else sys.executable),
                capture=True)
    # 🔴 Увесь вивід, а не останній рядок: попередження «бокс міг лишитись
    # живим» у наглядача багаторядкове, і останнім рядком у ньому йде порада
    # про забір чекпоінтів — тобто зрізання хвоста викидало саме те єдине
    # речення, заради якого людина цю команду й читає.
    said = (done.stdout or "").strip() or (done.stderr or "").strip()
    return StopResult(not done.returncode, said[-1500:], killed=force,
                      machine=machine)
