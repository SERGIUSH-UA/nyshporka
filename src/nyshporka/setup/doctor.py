"""🩺 Доктор: чи справді працює те, що виглядає працюючим.

Кожна перевірка тут існує тому, що відповідна поломка **тиха**. Гучні поломки
доктора не потребують: людина бачить traceback і йде читати. Тихі виглядають як
«у мене просто повільно» або «нічого не знайшлось», і живуть місяцями.

Що саме стережеться:

* **CPU замість карти.** torch без CUDA не падає — він рахує. Просто вп'ятеро
  довше, і виглядає це як «сьогодні гальмує». Тому друкується
  `torch.version.cuda` і `is_available()`, а не «torch встановлено».
* **Простір у хмарній синхронізації.** OneDrive із «файлами на вимогу» робить
  `is_file()` мережевим викликом: обхід 2000 сторінок «зависає» без жодної
  помилки. Ловиться reparse-point'ом на теці простору.
* **Простір у ризикованому корені.** Корінь диска чи домівка як простір
  означають, що гард шляхів накриває півмашини.
* **Немає місця.** Одна справа буває 30 ГБ. «Скінчилось на 80%» посеред ночі —
  найдорожчий спосіб про це дізнатись.
* **Середовище рушіїв.** Це окремий інтерпретатор, і «Нишпорка встановлена» про
  нього не каже нічого.
"""
from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from nyshporka.htr.env import EnvReport
    from nyshporka.htr.gpu import Card

Level = Literal["ok", "warn", "fail"]


@dataclass(frozen=True)
class Check:
    name: str
    level: Level
    detail: str
    fix: str = ""
    #: 🔴 Операція, якою це лагодиться З ЕКРАНА. Без неї колонка «чим це
    #: ставиться» лишалась суцільним терміналом: дев'ять рядків `<code>` і
    #: жодної кнопки — під написом «нижче — чого бракує і ЧИМ ЦЕ СТАВИТЬСЯ».
    #: Людина, яка ставила застосунок майстром, командного рядка не має в полі
    #: зору взагалі, тож порада виконувалась рівно ніким.
    #: ⚠ Порожньо означає «дії немає», а не «дія та сама, що в `fix`»: частина
    #: порад — це справді робота в терміналі, і вдавати кнопку там гірше, ніж
    #: чесно показати команду.
    op: str = ""

    @property
    def mark(self) -> str:
        return {"ok": "✅", "warn": "⚠", "fail": "🔴"}[self.level]


def _python() -> Check:
    """Версія, ЗВІДКИ взято інтерпретатор — і чи лишила невдала спроба слід.

    🔴 os error 448 (14.10.2026): uv клав Python у `%APPDATA%\\uv\\python`, і
    Windows відмовлявся проходити його junction. Інсталятор тепер ставить у
    теку Нишпорки (`python_dir`), а невдала спроба лишає в Roaming недороблену
    теку. Про неї кажемо, але не видаляємо: там можуть бути й інтерпретатори
    інших програм людини.
    """
    from nyshporka.setup.update import install_info

    v = sys.version_info
    if v < (3, 11):
        return Check("Python", "fail", f"{v.major}.{v.minor} — потрібен 3.11+",
                     "інсталятор приносить свій інтерпретатор")
    base = Path(sys.base_prefix)
    pydir = install_info().get("python_dir", "").strip()
    managed = bool(pydir) and _under(base, Path(pydir))
    detail = (f"{v.major}.{v.minor}.{v.micro} · {base}"
              + (" · керована тека Нишпорки" if managed else ""))
    roaming = _roaming_uv_pythons() if pydir else []
    if roaming:
        return Check("Python", "warn",
                     detail + f" · у {roaming[0].parent} лежать інтерпретатори uv "
                     f"({', '.join(p.name for p in roaming)}) — імовірно, слід "
                     "невдалої спроби з os error 448",
                     "не видаляю сам: там можуть бути інтерпретатори інших програм. "
                     "Якщо не ваші — `uv python uninstall <версія>` або видаліть теку "
                     "руками")
    return Check("Python", "ok", detail)


def _under(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return False
    return True


def _roaming_uv_pythons() -> list[Path]:
    """Інтерпретатори uv у типовій теці Windows (Roaming) — лише на Windows."""
    if sys.platform != "win32" or not os.environ.get("APPDATA"):
        return []
    root = Path(os.environ["APPDATA"]) / "uv" / "python"
    try:
        return sorted(p for p in root.iterdir() if p.name.startswith("cpython-"))
    except OSError:
        return []


def _workspace() -> Check:
    from nyshporka.core.workspace import WorkspaceError, workspace

    try:
        ws = workspace()
    except WorkspaceError as exc:
        return Check("Робочий простір", "fail", str(exc).splitlines()[0],
                     "nysh init")
    bits = [str(ws.root), f"джерело: {ws.origin}"]
    if not ws.hub_data.is_dir():
        return Check("Робочий простір", "warn", " · ".join(bits) + " — ще порожній",
                     "покладіть скани й запустіть `nysh look <тека>`",
                     op="material.look")
    return Check("Робочий простір", "ok", " · ".join(bits))


def _cloud_sync() -> Check:
    """🔴 Хмарна синхронізація перетворює читання диска на мережу.

    OneDrive/Dropbox із «файлами на вимогу» лишають на диску заглушки-
    reparse-point'и. `is_file()` на такій заглушці тягне файл із мережі — і
    сканування справи на 2000 сторінок «зависає» без жодної помилки, бо
    формально нічого не зламалось.
    """
    from nyshporka.core.workspace import WorkspaceError, workspace

    try:
        root = workspace().hub
    except WorkspaceError:
        return Check("Хмарна синхронізація", "warn", "простір не визначено")
    marks = ("onedrive", "dropbox", "google drive", "яндекс", "icloud")
    low = str(root).lower()
    hit = next((m for m in marks if m in low), "")
    if hit:
        return Check("Хмарна синхронізація", "warn",
                     f"простір лежить у «{hit}»",
                     "перенесіть простір поза теку синхронізації — інакше "
                     "обхід справ буде мережевим і виглядатиме як зависання")
    if os.name == "nt":
        try:
            import stat as _stat
            # `st_file_attributes` існує лише на Windows — звідси подвійна
            # позначка: на Linux потрібен `attr-defined`, на Windows вона зайва,
            # а CI ганяє обидві платформи.
            attrs = root.stat().st_file_attributes  # type: ignore[attr-defined, unused-ignore]
            if bool(attrs & _stat.FILE_ATTRIBUTE_REPARSE_POINT):
                return Check("Хмарна синхронізація", "warn",
                             "тека простору — reparse-point (синхронізація "
                             "або junction)",
                             "перевірте, що це не «файли на вимогу»")
        except (OSError, AttributeError):
            pass
    return Check("Хмарна синхронізація", "ok", "простір лежить на локальному диску")


def _disk() -> Check:
    """Одна справа буває 30 ГБ; дізнатись про брак місця на 80% — найдорожче."""
    from nyshporka.core.workspace import WorkspaceError, workspace

    try:
        root = workspace().hub
    except WorkspaceError:
        return Check("Місце на диску", "warn", "простір не визначено")
    try:
        free_gb = shutil.disk_usage(root).free / 2**30
    except OSError as exc:
        return Check("Місце на диску", "warn", str(exc))
    # 🔴 Програма з рушіями й кешем uv (2.5–4 ГБ) може лежати на іншому диску,
    # ніж простір: до 0.32 інсталятор клав її в профіль на C:, і саме C:
    # закінчувався першим (відеоурок, 16.10.2026). Тому дивимось обидва диски й
    # радимо переїзд, а не лише «звільніть місце».
    where = f"вільно {free_gb:.0f} ГБ"
    hint = ""
    try:
        from nyshporka.setup.update import install_home

        home = install_home()
        if home.exists() and home.anchor.lower() != root.anchor.lower():
            home_gb = shutil.disk_usage(home).free / 2**30
            where = (f"простір {root.anchor} — {free_gb:.0f} ГБ, "
                     f"програма {home.anchor} — {home_gb:.1f} ГБ")
            if home_gb < free_gb:
                free_gb = home_gb
            if home_gb < 30:
                hint = (f"перенести все в одну теку на диск простору: "
                        f"`nysh relocate {root}` (спершу --dry-run)")
    except OSError:
        pass
    if free_gb < 5:
        return Check("Місце на диску", "fail", where,
                     hint or "одна справа архіву буває 10-30 ГБ; перенести на інший "
                             "диск — `nysh relocate <тека>`")
    if free_gb < 30:
        return Check("Місце на диску", "warn", where,
                     hint or "на велику справу може не вистачити")
    return Check("Місце на диску", "ok", where)


def _torch() -> Check:
    """🔴 CPU-torch не падає — він просто рахує вп'ятеро довше.

    Тому перевіряється не наявність, а `is_available()`: «встановлено» тут
    нічого не означає.

    🔴 І питається torch СЕРЕДОВИЩА РУШІЇВ, а не той, що поруч із самим
    застосунком. Доти перевірка дивилась `find_spec("torch")` у власному
    процесі, а радила `nysh htr install`, який ставить torch в ІНШИЙ
    інтерпретатор — тобто порада поверталась у себе: виконавши її, людина бачила
    той самий рядок. Читання йде в `.venv_htr`, і осмислене питання лише про
    нього; torch поруч із застосунком у читанні не бере участі взагалі.
    """
    from nyshporka.htr import gpu

    rep = _engine_report()
    if rep is None:
        return Check("Прискорення (GPU)", "warn", "простір не визначено")
    if not rep.torch and rep.torch_broken:
        # torch стоїть, але не вантажиться: «немає» тут було б неправдою, а
        # причину й ліки вже назвав рядок про рушії — не дублюємо.
        return Check("Прискорення (GPU)", "warn",
                     "torch у середовищі рушіїв не вантажиться — див. «Рушії читання»")
    if not rep.torch:
        # ⚠ Шлях тут не називається: його вже назвав рядок про рушії, і той
        # самий шлях двічі поспіль читається як дві різні поломки.
        return Check("Прискорення (GPU)", "warn",
                     "torch у середовищі рушіїв немає",
                     "nysh htr install — читання працюватиме й на процесорі, "
                     "просто ~20 с – 1 хв на сторінку замість ~10–15 с", op="htr.install")

    hip = getattr(rep, "hip", "")
    chosen = os.environ.get(gpu.DEVICE_ENV, "").strip().lower() or "auto"
    if hip or chosen == "rocm":
        if (hip and rep.cuda and chosen in ("auto", "rocm")
                and "rocm" in gpu.proven_devices(rep.torch)):
            return Check("Прискорення (GPU)", "ok",
                         f"torch {rep.torch} · ROCm {hip} · проба ядра пройшла")
        if hip and rep.cuda and chosen == "rocm":
            return Check("Прискорення (GPU)", "warn",
                         f"torch {rep.torch} · ROCm {hip} · проба ядра пройшла",
                         "AMD: експериментально, тотожність сегментації ще не доведено")
        if hip and rep.cuda:
            return Check("Прискорення (GPU)", "warn",
                         f"torch {rep.torch} · ROCm {hip} · читання процесором",
                         f"Для проби задайте {gpu.DEVICE_ENV}=rocm")
        return Check("Прискорення (GPU)", "warn",
                     f"torch {rep.torch} · ROCm: проба не пройшла",
                     "Звірте підтримку GPU, драйвер і колесо PyTorch для ROCm")
    if not rep.cuda and rep.mps:
        return _apple_card(rep.torch)
    if not rep.cuda:
        # 🔴 Карту питає драйвер, а не цей torch. На CPU-збірці він про CUDA не
        # знає за побудовою, тож «карти немає» від нього — не відповідь, а тиша.
        from nyshporka.htr import manifest as _M

        card = gpu.detect_card()
        image = os.environ.get(ENV_DOCKER_IMAGE, "")
        if image:
            return _torch_in_docker(image, card, rep.torch, rep.python)
        tag, reason = _M.active().cuda_pick(card.capability if card else "",
                                            card.driver if card else "")
        seen = card.label() if card else "карти драйвер не показує"
        hint = (f"nysh htr install — доставить колесо {tag} під цю карту" if tag
                else gpu.explain(card, reason))
        return Check("Прискорення (GPU)", "warn",
                     f"torch {rep.torch} у рушіях, CUDA недоступна · {seen}", hint)
    card = gpu.detect_card()
    bits = [card.name if card else "", f"torch {rep.torch}",
            f"sm_{rep.capability}" if rep.capability else ""]
    return Check("Прискорення (GPU)", "ok", " · ".join(b for b in bits if b))


#: Варіант Docker-образу (`cpu`, `cu126`, `cu128`); ставить `docker/Dockerfile`.
ENV_DOCKER_IMAGE = "NYSH_DOCKER_IMAGE"

#: Підпис відмови CUDA, коли Docker Desktop старший за 4.31 не прокидає
#: `libnvdxgdmal.so.1`, без якої драйвер NVIDIA від 555 у WSL2 не працює.
_WSL_OLD_TOOLKIT = ("named symbol not found", "Error 500")


def _apple_card(torch_v: str) -> Check:
    """Mac на Apple Silicon: карта є в самому чипі, питання — чи нею читає прогін.

    🔴 «Читає» вирішує не доступність, а доведена тотожність сегментації для
    цієї версії torch (`gpu.SEG_DEVICE_PROVEN_ON`, дзеркало раннера): лише тоді `auto` бере
    MPS. Інакше карта є, а читання йде процесором, і рядок мусить сказати саме
    це — разом із тим, як обрати карту свідомо.
    """
    from nyshporka.htr.gpu import DEVICE_ENV, proven_devices

    chosen = os.environ.get(DEVICE_ENV, "").strip().lower()
    if chosen == "cpu":
        return Check("Прискорення (GPU)", "warn",
                     f"карта Apple (MPS) є, але {DEVICE_ENV}=cpu — читає процесор",
                     f"прибрати змінну {DEVICE_ENV}, щоб читала карта")
    if "mps" in proven_devices(torch_v):
        return Check("Прискорення (GPU)", "ok", f"карта Apple (MPS) · torch {torch_v}")
    if chosen == "mps":
        return Check("Прискорення (GPU)", "ok",
                     f"карта Apple (MPS) · torch {torch_v} · обрано {DEVICE_ENV}=mps; "
                     f"для цієї версії torch тотожність не звірено — сегментація "
                     f"ляже в кеш окремо")
    return Check("Прискорення (GPU)", "warn",
                 f"карта Apple (MPS) є, але для torch {torch_v} тотожність читання "
                 f"не звірено — читає процесор",
                 f"{DEVICE_ENV}=mps — читати картою свідомо (сегментація ляже в кеш окремо)")


def _cuda_init_error(python: Path | None) -> str:
    """Останній рядок відмови `torch.cuda.init()` у середовищі рушіїв, або ''."""
    import subprocess

    if not python:
        return ""
    try:
        r = subprocess.run([str(python), "-c", "import torch; torch.cuda.init()"],
                           capture_output=True, text=True, timeout=120,
                           encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError):
        return ""
    lines = [ln.strip() for ln in (r.stderr or "").splitlines() if ln.strip()]
    return lines[-1] if r.returncode and lines else ""


def _torch_in_docker(image: str, card: Card | None, torch_v: str,
                     python: Path | None) -> Check:
    """CUDA недоступна в контейнері: порада про КОМАНДУ ЗАПУСКУ, а не про пакет.

    🔴 Звичайна порада тут хибна: `nysh htr install` переставив би torch у
    шарі контейнера, який зникне з `--rm`, а причина завжди зовні — тег образу,
    прапорець `--gpus all` чи сам Docker. Чат 02.10.2026: людина з GTX 1050 Ti
    пройшла всі три по черзі, і doctor жодного разу не назвав, котра з них.
    """
    name = "Прискорення (GPU)"
    seen = card.label() if card is not None else "карти контейнер не бачить"
    detail = f"torch {torch_v} у рушіях, CUDA недоступна · {seen}"
    if image == "cpu":
        if card is not None:
            return Check(name, "warn", detail,
                         "цей образ процесорний — для карти беріть "
                         "ghcr.io/sergiush-ua/nyshporka:cuda (RTX 50xx — :cuda128) "
                         "і запускайте з --gpus all")
        return Check(name, "warn", detail,
                     "образ процесорний; якщо на машині є карта NVIDIA — образ :cuda "
                     "з --gpus all (на Mac карта Docker недоступна взагалі)")
    if card is None:
        return Check(name, "warn", detail,
                     "додайте до docker run --gpus all (Windows — Docker Desktop на "
                     "WSL 2; Linux — NVIDIA Container Toolkit)")
    err = _cuda_init_error(python)
    if any(sig in err for sig in _WSL_OLD_TOOLKIT):
        return Check(name, "warn", f"{detail} · {err}",
                     "Docker Desktop старший за 4.31 несумісний із драйвером NVIDIA "
                     "від 555 — оновіть Docker Desktop (або драйвер не новіший за 552.44)")
    return Check(name, "warn", f"{detail} · {err}" if err else detail,
                 "карту видно, а CUDA не стартує — оновіть Docker Desktop і драйвер "
                 "NVIDIA; не допомогло — issue з виводом цього рядка")


#: Змінна середовища для тих, хто тримає рушії деінде.
ENV_ENGINE_VENV = "NYSHPORKA_HTR_VENV"

#: Імена, під якими середовище рушіїв уже могло бути зібране. Перше — наше;
#: решта — те, що реально трапляється на машинах, де конвеєр збирали руками.
_ENGINE_VENV_NAMES = (".venv_htr", ".venv_kraken")


def engine_venv() -> Path:
    """Тека середовища рушіїв.

    🔴 Шукається серед наявних, а не назначається одна. Збірка цього середовища
    коштує кількох гігабайтів і довгого встановлення; вимагати другої копії
    лише тому, що тека зветься інакше, — це змусити людину або ставити те саме
    вдруге, або відмовитись від застосунку. Тому: спершу змінна середовища,
    далі відома тека, яка справді існує, і лише як дефолт — наша назва.
    """
    from nyshporka.core.workspace import workspace

    override = os.environ.get(ENV_ENGINE_VENV)
    if override:
        return Path(override)
    return engine_venv_in(workspace().hub)


def engine_venv_in(root: Path) -> Path:
    """Те саме, що `engine_venv`, для простору за коренем (без активного простору)."""
    override = os.environ.get(ENV_ENGINE_VENV)
    if override:
        return Path(override)
    for name in _ENGINE_VENV_NAMES:
        if (root / name).is_dir():
            return root / name
    return root / _ENGINE_VENV_NAMES[0]


@lru_cache(maxsize=1)
def _engine_report() -> EnvReport | None:
    """Один огляд середовища рушіїв на прогін доктора; `None` — простору немає.

    ⚠ Кеш не косметичний: `inspect()` це десяток запусків чужого інтерпретатора
    (на Windows — секунди), а питають його ДВІ перевірки — рушії й прискорення.
    Доктор живе один прогін, тож кеш на процес нічого не встигає застарити.
    """
    from nyshporka.core.workspace import WorkspaceError
    from nyshporka.htr import env as henv

    try:
        return henv.inspect(engine_venv())
    except WorkspaceError:
        return None


#: ім'я перевірки рушіїв: без них читання на цій машині не запуститься
ENGINES = "Рушії читання"


def _engines() -> Check:
    """Середовище рушіїв — окремий інтерпретатор.

    Те, що встановлена сама Нишпорка, про нього не каже нічого: там свій пін
    `kraken==7.1.1` під патчі й свій torch.
    """
    rep = _engine_report()
    if rep is None:
        return Check(ENGINES, "warn", "простір не визначено")
    if not rep.ok:
        from nyshporka.htr import env as henv

        why = "; ".join(rep.problems) or (
            f"бракує: {', '.join(rep.missing)}" if rep.missing else "не зібране")
        # ⚠ Сказано прямо, що середовище живе В ПРОСТОРІ. Інакше в людини з
        # другим дослідженням це читається як «ви ще не ставили», хоч поруч усе
        # стоїть, — а ваги при цьому спільні на машину, тобто розкладка
        # непослідовна, і мовчати про це дорожче, ніж визнати.
        venv = engine_venv()
        if str(venv) not in why:      # «немає інтерпретатора» шлях уже назвав
            why = f"{why} ({venv})"
        hint = ("nysh htr install — рушій ставиться окремо для КОЖНОГО "
                "простору (~2.5 ГБ); ваги при цьому спільні на машину")
        if rep.torch_broken and not rep.missing:
            # Середовище ціле, бракує системного компонента: «~2.5 ГБ» тут
            # налякало б даремно — качатиметься ~25 МБ інсталятора Microsoft.
            hint = ("nysh htr install — поставить Microsoft Visual C++ Redistributable "
                    "(Windows попросить дозволу адміністратора)"
                    if henv.vc_runtime_missing() else
                    "nysh htr install — перевірить і доставить середовище")
        if henv.intel_mac():
            # Intel Mac: PyPI без колес torch, тож команда збирає інакше — і
            # людині варто знати, звідки візьметься інтерпретатор і чому.
            hint += " · Intel Mac: python і torch беруться з conda-forge (micromamba приїде сам)"
        return Check(ENGINES, "warn", why, hint, op="htr.install")
    bits = [f"kraken {rep.kraken}" if rep.kraken else "",
            f"torch {rep.torch}" if rep.torch else "",
            "CUDA" if rep.cuda else ("MPS" if rep.mps else "CPU")]
    return Check(ENGINES, "ok", " · ".join(b for b in bits if b))


def _models() -> Check:
    """⚠ Шлях названо навмисно: ваги лежать ГЛОБАЛЬНО, одні на машину.

    Поруч стоїть рядок про рушії, які ставляться в кожен простір окремо. Доки
    жоден із двох не каже, де саме він шукає, ця різниця виглядає як випадковість
    («моделі є, а рушія немає»), і людина шукає ваду там, де її нема.
    """
    from nyshporka.setup import packs

    where = packs.target_dir("model").parent
    have = packs.installed()
    if not have:
        return Check("Моделі письма", "warn", f"жодної не завантажено ({where})",
                     "nysh models get", op="models.get")
    return Check("Моделі письма", "ok", f"{', '.join(sorted(have))} · {where}")


def _profile() -> Check:
    """Чи названо, чий рід шукаємо.

    🔴 Рівень `warn`, а не `fail`: на свіжій установці профілю немає ніде — ні
    `nysh init`, ні майстер його не створюють, шаблону в комплекті теж немає.
    Червоне тут читалось би як поламка щойно поставленого застосунку.

    🔴 Тут стояло «пошук працює на прізвищі чужого дослідження, яке приїхало зі
    зразком». Це неправда: зразок конфігу не несе, `q` у пошуку обов'язкове, а
    дефолтного прізвища в пакеті немає ніде. Фраза лишилась від конвеєра, де рід
    жив константами в модулях, — і лякала вигаданим ризиком, заразом ховаючи
    справжній: без профілю всі написання доводиться пригадувати самому, а рушій
    калічить саме середину слова.
    """
    from nyshporka.core.profile import ProfileError, active
    from nyshporka.core.workspace import WorkspaceError

    try:
        p = active()
    except WorkspaceError as exc:
        return Check("Профіль дослідження", "warn", str(exc).splitlines()[0],
                     "nysh profile init <Прізвище>", op="profile.set")
    except ProfileError as exc:
        if not _has_material():
            # 🔴 Порожній простір не має народжуватись поламаним. `nysh init`
            # профілю не створює (і не може: прізвища ніхто ще не називав), тож
            # ⚠ з'являлось у КОЖНОГО в першу хвилину життя простору — а
            # попередження, яке видає щойно зроблена дія, вчить не читати
            # попереджень. У браузері це вже крок чекліста, а не поломка.
            return Check("Профіль дослідження", "ok",
                         "ще не задано — наступний крок, а не поламка",
                         "nysh profile init <Прізвище>", op="profile.set")
        # А от коли матеріал уже є, мовчати не можна: без профілю всі написання
        # доводиться пригадувати самому, а рушій калічить саме середину слова.
        return Check("Профіль дослідження", "warn", str(exc).splitlines()[0],
                     "nysh profile init <Прізвище>", op="profile.set")
    return Check("Профіль дослідження", "ok",
                 f"{p.display or p.name} · написань: {len(p.all_spellings())}")


def _has_material() -> bool:
    """Чи є в просторі бодай щось, до чого профіль стосується.

    Дивиться на диск, а не в реєстр справ: реєстр з'являється лише після
    `nysh cases build`, тобто щойно завантажена справа для нього не існує — і
    відповідь «порожньо» була б неправдою рівно там, де робота вже почалась.
    """
    from nyshporka.core.workspace import WorkspaceError, workspace

    try:
        root = workspace().hub
    except WorkspaceError:
        return False
    for rel in ("data/raw", "data/pages", "reports/htr"):
        p = root / rel
        try:
            if p.is_dir() and any(p.iterdir()):
                return True
        except OSError:
            continue
    return False



def _decode_visible() -> Check:
    """Чи видно декоди звичайному пошуку по файлах.

    🔴 Простір, розгорнутий усередині git-репо, ховає прочитане від `rg`:
    `/reports/` і `/data/` стоять у `.gitignore` пакета, а ripgrep його
    поважає. Пошук Нишпорки це не зачіпає — він ходить по диску, — але людина
    (і агент) частіше тягнеться до `rg`, і дістає хибний нуль по всій справі,
    не отримавши жодного натяку, що теку просто не читали.
    """
    from nyshporka.core.workspace import WorkspaceError, workspace

    try:
        root = workspace().hub
    except WorkspaceError:
        return Check("Декоди видимі для grep", "warn", "простір не визначено")
    for base in (root, *root.parents):
        if not (base / ".git").exists():
            continue
        ignore = base / ".gitignore"
        try:
            text = ignore.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return Check("Декоди видимі для grep", "ok",
                         f"простір у репозиторії {base.name}, .gitignore нечитний")
        hidden = [ln.strip() for ln in text.splitlines()
                  if ln.strip().strip("/") in ("reports", "data")]
        if hidden:
            return Check(
                "Декоди видимі для grep", "warn",
                f"простір лежить у git-репозиторії {base.name}, а "
                f"{', '.join(sorted(set(hidden)))} під .gitignore — `rg` туди "
                f"не зайде й віддасть порожньо",
                "шукати через `nysh search`, а голим ripgrep — лише з --no-ignore")
        break
    return Check("Декоди видимі для grep", "ok", "простір поза git-репозиторієм")


def _history() -> Check:
    """Історія простору: чи є git і чи веде простір у ньому історію канону."""
    from nyshporka.core import vcs as V
    from nyshporka.core.workspace import WorkspaceError, workspace

    name = "Історія канону (git)"
    if not V.git_available():
        return Check(name, "warn", "git не встановлено — зіпсовану картку нічим повернути",
                     "поставити git (git-scm.com) і виконати `nysh history setup`")
    try:
        hub = workspace().hub
    except WorkspaceError:
        return Check(name, "ok", "git є; простору ще немає")
    top = V.repo_top(hub)
    if top is None:
        return Check(name, "warn", "git є, а простір не в репозиторії",
                     "`nysh history setup` — локальна історія без GitHub")
    auto = "автозбереження так" if V.auto_enabled(hub) else "коміти ведете ви"
    return Check(name, "ok", f"репозиторій {top.name} · {auto}")


def _case_keys() -> Check:
    """Ключі справ: простір переїхав на опис у ключі, і в яких справ опис невідомий.

    🔴 Невідомий опис (`_` у ключі) — не помилка, а незнання, але з наслідком:
    така справа не пакується в Супрягу, а дві книги того самого номера з різних
    описів, обидві без опису, лягли б під один ключ. Тож їх видно поіменно.
    """
    from nyshporka.core import casekey
    from nyshporka.library import load_library

    name = "Ключі справ"
    if not casekey.keys_current():
        return Check(name, "warn",
                     "простір ще на старих ключах справ (без опису) — запис у сховище "
                     "сторінок відкладено",
                     "`nysh cases rekey` покаже, що зміниться; `nysh cases rekey "
                     "--apply` перенесе облік з архівом для відкату")
    try:
        lib = load_library()
    except Exception as exc:
        return Check(name, "warn", f"бібліотека не читається: {exc}")
    if not lib:
        return Check(name, "ok", "бібліотеку ще не зібрано")
    unknown = [e for e in lib if (ck := casekey.parse(e.get("key"))) is not None
               and not ck.bundle and not ck.opys_known]
    if not unknown:
        from nyshporka.utils.plural import cases

        return Check(name, "ok", f"{cases(len(lib))} — опис відомий у кожної")
    head = ", ".join(str(e.get("shifra") or e.get("key")) for e in unknown[:3])
    more = f" і ще {len(unknown) - 3}" if len(unknown) > 3 else ""
    return Check(
        name, "warn",
        f"{len(unknown)} справ без опису ({head}{more})",
        "допишіть опис у паспорт (`nysh case <тека> --shifra \"<шифра з описом>\"`), "
        "потім `nysh cases rekey --apply` перенесе облік під ключ з описом")


def _version() -> Check:
    """Яка версія стоїть — і де подивитись, чи є новіша.

    🔴 Мережі тут немає навмисно. `doctor` кличе інсталятор наприкінці
    встановлення й агент у скриптах, а `PRIVACY.md` обіцяє «фонової активності
    в мережі немає» — тож питати pypi.org звідси означало б порушити обіцянку
    рівно там, де людина нічого не просила. Рядок називає версію й дає кнопку;
    у мережу йде вже вона.
    """
    from nyshporka import __version__
    from nyshporka.setup import update as U

    days = U.days_since_check()
    fix = "перевірити, чи вийшла новіша: `nysh update --check`"
    # 🔴 «Не питали» — окремий стан, а не «все свіже». Мовчазний зелений рядок
    # тут показував би спокій там, де його ніхто не перевіряв: людина зі
    # збіркою піврічної давнини бачила б рівно те саме, що людина, яка щойно
    # оновилась. Це та сама вада, що нуль без знаменника, лише про версію.
    #
    # ⚠ Мережі тут немає й не буде: `PRIVACY.md` обіцяє, що фонової активності
    # немає, а `doctor` кличе інсталятор і агент у скриптах. Рядок читає лише
    # ВЛАСНИЙ запис про те, коли питали востаннє; у мережу йде кнопка.
    if days is None:
        return Check("Версія", "warn", f"{__version__} · чи є новіша — не питали",
                     fix, op="update.check")
    if days >= 30:
        return Check("Версія", "warn",
                     f"{__version__} · востаннє питали {days} дн. тому",
                     fix, op="update.check")
    return Check("Версія", "ok", f"{__version__} · питали {days} дн. тому",
                 fix, op="update.check")


def _skills() -> Check:
    """Чи не старші скіли агента за сам пакет.

    🔴 Оновлення пакета скіли не чіпає: вони копіюються разово в теку агента.
    Тобто після `nysh update` людина працює за КАРТКОЮ ПОПЕРЕДНЬОЇ ВЕРСІЇ, і
    помітити це нема як — застарілий скіл виглядає точно так само, як свіжий.
    Дані для перевірки лежали в обліку `.nysh-skills.json` від першого дня;
    бракувало рівно того, щоб їх спитати.
    """
    from nyshporka import __version__
    from nyshporka import skills as S

    got = S.installed()
    # 🔴 Codex читає `.agents/skills`, а не теки Claude: 14.10.2026 doctor казав
    # «все гаразд» про скіли в `~/.claude/skills`, а агент Codex не бачив жодного
    # і запустив `cloud go` з пісочниці. Тож коли Codex на машині є, його теку
    # перевіряємо окремо — і застарілу, і порожню.
    codex = S.codex_present()
    codex_fix = "покласти для Codex: `nysh skills install --user --agent codex`"
    codex_rel = S.AGENT_DIRS["codex"]
    codex_got = [(d, v) for d, v in got if d.parts[-len(codex_rel.parts):] == codex_rel.parts]
    if not got:
        return Check("Скіли агента", "warn" if codex else "ok",
                     "не встановлені" + (" (є Codex — і йому теж)" if codex else ""),
                     "покласти туди, де їх бачить агент: `nysh skills install --user`")
    if codex and not codex_got:
        return Check("Скіли агента", "warn",
                     "Codex на машині є, а в `.agents/skills` і `~/.agents/skills` "
                     "скілів немає — він їх не бачить", codex_fix)
    stale = [(d, v) for d, v in got if v != __version__]
    if not stale:
        where = ", ".join(str(d) for d, _ in got)
        return Check("Скіли агента", "ok", f"{__version__} · {where}")
    detail = " · ".join(f"{v} у {d}" for d, v in stale)
    return Check("Скіли агента", "warn",
                 f"старші за пакет ({__version__}): {detail}",
                 "покласти наново: `nysh skills install` — правлене руками "
                 "лишиться як є")


def _skill_listing() -> Check:
    """Чи бачить агент описи скілів Нишпорки — чи їх відкинув бюджет переліку.

    🔴 Скіл без опису агент сам не обирає, а Claude Code відкидає описи
    найрідше вживаних скілів, коли перелік більший за бюджет (1% вікна). Щойно
    оновлені скіли Нишпорки — саме найрідше вживані. Деталі й джерела —
    `skills.listing`. Налаштувань людини не правимо: лише кажемо, що змінити.
    """
    from nyshporka.skills import listing as L

    lst = L.measure()
    if not any(e.ours for e in lst.entries):
        return Check("Перелік скілів", "ok", "скілів Нишпорки в переліку немає")
    total, ours = lst.total, lst.ours

    def n(x: int) -> str:
        return f"{x:,}".replace(",", " ")

    head = f"≈ {n(total)} симв. описів у {len(lst.entries)} скілах, з них Нишпорки ≈ {n(ours)}"
    top = lst.foreign_top()
    names = ", ".join(f"{e.name} ({n(e.chars)})" for e in top)
    raise_budget = ("`\"skillListingBudgetFraction\": 0.03` у ~/.claude/settings.json "
                    "(більше вікна під перелік)")
    fix = ("у Claude Code: `/skills` → непотрібним Space до `name-only` чи `off`"
           + (f" (найбільші сторонні: {names})" if names else "")
           + f"; або {raise_budget}. Точно бачить `/context` (рядок Skills) і "
           "`/doctor` Claude Code")
    why = ("Тоді Claude Code відкидає описи найрідше вживаних скілів — нові скіли "
           "Нишпорки першими, і агент не бачить, коли їх кликати")
    if lst.fixed_budget:
        b = lst.fixed_budget
        if total <= b:
            return Check("Перелік скілів", "ok",
                         f"{head} — у бюджеті {n(b)} (SLASH_COMMAND_TOOL_CHAR_BUDGET)")
        return Check("Перелік скілів", "warn",
                     f"{head} — більше за бюджет {n(b)} "
                     f"(SLASH_COMMAND_TOOL_CHAR_BUDGET). {why}", fix)
    small, big = lst.budgets()[L.WINDOWS[0]], lst.budgets()[L.WINDOWS[-1]]
    if total <= small:
        return Check("Перелік скілів", "ok",
                     f"{head} — вміщається навіть у вікні 200K (бюджет ≈ {n(small)})")
    tail = (f"у вікні 1M (≈ {n(big)}) вміщається" if total <= big
            else f"не вміщається й у вікні 1M (≈ {n(big)})")
    if ours > small:
        # Самі скіли Нишпорки більші за бюджет: сторонні тут ні до чого, і
        # вимикати їх — не порада. Лишається більше вікна під перелік.
        return Check("Перелік скілів", "warn",
                     f"{head} — самі скіли Нишпорки більші за бюджет переліку "
                     f"моделі з вікном 200K (≈ {n(small)}); {tail}. {why}. "
                     f"Оцінка: вбудовані скіли Claude Code не враховано",
                     f"для моделі з вікном 200K — {raise_budget}; "
                     f"точно бачить `/context` (рядок Skills)")
    return Check("Перелік скілів", "warn",
                 f"{head} — більше за бюджет переліку для вікна 200K (≈ {n(small)}); "
                 f"{tail}. {why}. Оцінка: вбудовані скіли Claude Code не враховано",
                 fix)


#: Бекенд оренди, про який доктор каже окремим словом: на нього веде типове
#: `nysh cloud go`, тож «його немає» — це відповідь на питання, яке поставлять.
RENT_DEFAULT = "vast"


def _rent() -> Check:
    """Чи є чим орендувати машину під читання — без жодного запиту в мережу.

    🔴 Лише реєстр плагінів і те, що плагін знає локально. Баланс і перелік
    машин, що тарифікуються, сюди не потрапляють навмисно: доктора гукають
    часто й офлайн, а перевірка, яка висить на чужому API, робить повільним і
    крихким увесь звіт. Для них є `nysh cloud rent status`.
    """
    from nyshporka.cloud import registry as REG
    from nyshporka.cloud.base import bills

    reg = REG.load()
    renters = [b for b in reg.all() if bills(b)]
    head = f"бекенди {len(reg.all())}, зламані {len(reg.broken)}"
    broken = "; ".join(f"{n} ({why})" for n, why in reg.broken)
    install = ("поставити плагін оренди: "
               "`pip install \"nyshporka[rent]\"`")
    got = reg.get(RENT_DEFAULT)
    if got is None:
        if any(n == RENT_DEFAULT for n, _ in reg.broken):
            return Check("Оренда", "warn",
                         f"{head}; {RENT_DEFAULT} — плагін зламаний: {broken}",
                         install)
        others = ", ".join(b.id for b in renters)
        # Не `warn`: оренда — необов'язковий шлях, і докоряти нею людині, яка
        # читає на своїй машині, означало б привчити її не читати доктора.
        return Check("Оренда", "ok",
                     f"{head}; {RENT_DEFAULT} — немає плагіна"
                     + (f"; з орендою є: {others}" if others else ""),
                     install)
    # Необов'язковий метод плагіна: чи лежить ключ ЛОКАЛЬНО. Без мережі.
    # Сам `status()` сюди не годиться — він питає баланс і машини в мережі.
    import os

    fn = getattr(got, "configured", None)
    state = None
    if callable(fn):
        try:
            state = bool(fn())
        except Exception:
            state = None
    if state is None and os.environ.get(f"{RENT_DEFAULT.upper()}_API_KEY", "").strip():
        state = True        # ключ у змінній середовища — його бачимо й самі
    tail = f"; зламані: {broken}" if broken else ""
    if state is True:
        return Check("Оренда", "ok", f"{head}; {RENT_DEFAULT} — готовий{tail}")
    if state is False:
        return Check("Оренда", "warn", f"{head}; {RENT_DEFAULT} — немає ключа{tail}",
                     "дати ключ провайдера: `nysh cloud rent login`; акаунта "
                     "ще немає — `nysh cloud rent signup`")
    return Check("Оренда", "ok",
                 f"{head}; {RENT_DEFAULT} — плагін є, чи є ключ — невідомо{tail}",
                 "перевірити ключ і баланс: `nysh cloud rent status`")


def _library() -> Check:
    """Чи не суперечить архів запису в каталозі справ його ж шифрі.

    🔴 Такий запис лишився від давнього правила тек, що вгадувало архів за
    номером (до 0.18.13), і нічим себе не видає: облік справи лежить під
    ключем чужого архіву, а пул про неї питають під чужим ключем.
    """
    from nyshporka.core.workspace import WorkspaceError, workspace
    from nyshporka.pagestore.store import library_conflicts

    try:
        workspace()
    except WorkspaceError:
        return Check("Каталог справ", "warn", "простір не визначено")
    bad = library_conflicts()
    if not bad:
        return Check("Каталог справ", "ok", "архів кожного запису збігається з його шифрою")
    pryklady = "; ".join(f"{c['key']} ↔ «{c['shifra']}»" for c in bad[:3])
    tail = f" і ще {len(bad) - 3}" if len(bad) > 3 else ""
    return Check("Каталог справ", "warn",
                 f"{len(bad)} записів, де архів ключа суперечить шифрі: {pryklady}{tail}",
                 "перезібрати каталог: `nysh cases build`; що лишилось — виправити "
                 "паспорт справи: `nysh case <тека> --shifra \"<архів фонд-опис-справа>\"`. "
                 "Облік, записаний під старим ключем, перенести в новий файл")


def _cloud_pdfs() -> Check:
    """Чи є PDF справ, сторінок яких остання перебудова не порахувала.

    🔴 Такий файл вивантажено в хмару (OneDrive / iCloud «лише онлайн»), і
    реєстр його не відкриває: відкриття стягнуло б його цілком (сторонній
    користувач, жовтень 2026: 15 PDF, 2,9 ГБ, перебудова висіла годинами).
    Знаменник справи тоді неточний, а людина цього не бачить. Читається
    перелік, записаний перебудовою: обходу диска тут немає.
    """
    from nyshporka import pdfcount
    from nyshporka.core.workspace import WorkspaceError, workspace

    name = "PDF справ у хмарі"
    try:
        workspace()
    except WorkspaceError:
        return Check(name, "ok", "простір не визначено")
    got = pdfcount.cloud_report()
    if got is None:
        return Check(name, "ok", "реєстр ще не перебудовувався з цією перевіркою")
    if not got["files"]:
        return Check(name, "ok", f"усі PDF пораховано (перебудова {got['at']})")
    return Check(name, "warn",
                 f"{pdfcount.describe(got['files'])} (перебудова {got['at']})",
                 "позначити теки «Always Keep on This Device» або "
                 "`nysh cases build --fetch-cloud`")


def _case_depth() -> Check:
    """Чи не лишились справи під стелею глибини обходу тек.

    🔴 Пропущена справа нічим не відрізняється від справи, якої немає: її не
    ловить ні звірка кількостей, ні реєстр (відгук №6 з порталу, 28.10.2026).
    Читається перелік, записаний перебудовою: обходу диска тут немає.
    """
    from nyshporka.cases.walk import cut_report, describe_cut
    from nyshporka.core.workspace import WorkspaceError, workspace

    name = "Глибина обходу тек"
    try:
        workspace()
    except WorkspaceError:
        return Check(name, "ok", "простір не визначено")
    got = cut_report()
    if got is None:
        return Check(name, "ok", "реєстр ще не перебудовувався з цією перевіркою")
    depth, cut = int(got.get("depth") or 0), list(got.get("cut") or [])
    if not cut:
        return Check(name, "ok", f"глибина {depth}, нічого не обрізано (перебудова {got['at']})")
    return Check(name, "warn", describe_cut(depth, cut), "після правки маркера — `nysh cases build`")


def _chain() -> Check:
    """Чи не лежать завантажені теки без реєстрації.

    🔴 Завантажувач лишає в теці `meta.json` — запис про завантаження. Паспорт
    справи (`_source.json`) пише лише реєстрація, і без шифри тека не
    потрапляє ні в каталог, ні в читання, ні у віддачу. Це рівно те, на чому
    спіткнувся сторонній користувач із двадцятьма справами (29.09.2026), і
    жодна перевірка цього не казала.

    Диск тут не обходиться: доктора гукають часто, зокрема головна застосунку.
    Береться те, що реєстр справ уже знає як матеріал без справи. Решта тек без
    шифри й нічиї прогони — довідкою, не попередженням: у дослідницькому
    просторі це звичайний стан, а не поломка.
    """
    from nyshporka.cases import chain as C

    name = "Ланцюг справи"
    rows = C.quick()
    if rows is None:
        return Check(name, "ok", "реєстр справ ще не зібрано",
                     "зібрати: `nysh cases build`")
    lich = C.summary(rows)
    dovidka = (f"тек без шифри: {lich[C.NO_PASSPORT]}, прогонів без справи: "
               f"{lich[C.ORPHAN_RUN]}")
    zavantazheni = [r for r in rows if r.link == C.LOADER_ONLY]
    if not zavantazheni:
        return Check(name, "ok", f"завантажених тек без реєстрації немає · {dovidka}",
                     "перелік по теках: `nysh cases chain`")
    pryklady = "; ".join(r.path for r in zavantazheni[:3])
    tail = f" і ще {len(zavantazheni) - 3}" if len(zavantazheni) > 3 else ""
    return Check(
        name, "warn",
        f"{len(zavantazheni)} завантажених тек без реєстрації — у каталог і в "
        f"читання вони не потраплять: {pryklady}{tail} · {dovidka}",
        "дати кожній шифру: `nysh case <тека> --shifra \"<архів фонд-опис-справа>\"` "
        "(`meta.json` у теці — запис про завантаження, не паспорт справи); "
        "перелік із готовими командами: `nysh cases chain`")


def _queue() -> Check:
    """Чи не стоїть черга справ: обірваний виконавець або справи, що чекають людину.

    Черга нічого не каже сама — її ставлять на ніч. Уранці перше, що людина
    відкриває, — доктор або головна застосунку, і «три справи чекають вашого
    рішення» мусить бути видно там, а не лише в `nysh queue`.
    """
    from nyshporka.queue import state as Q

    name = "Черга справ"
    try:
        q = Q.load()
    except Q.QueueError as exc:
        return Check(name, "warn", str(exc))
    items = [it for it in q["items"] if it.get("state") != Q.DROPPED]
    if not items:
        return Check(name, "ok", "черга порожня")
    alive = Q.runner_alive()
    skilky = {s: sum(1 for it in items if it.get("state") == s) for s in Q.NAZVY}
    live = sum(skilky[s] for s in Q.LIVE)
    pidsumok = f"у черзі {live}, зроблено {skilky[Q.DONE]}"
    obirvani = [str(it["id"]) for it in items if it.get("state") == Q.RUNNING]
    if obirvani and not alive:
        return Check(name, "warn",
                     f"виконавця обірвано на справі «{obirvani[0]}» · {pidsumok}",
                     "продовжити з того самого етапу: `nysh queue run`")
    chekaie = skilky[Q.BLOCKED] + skilky[Q.FAILED]
    if chekaie:
        return Check(name, "warn",
                     f"справ чекає вашого рішення: {chekaie} · {pidsumok}",
                     "причина й команда для кожної: `nysh queue`")
    if live and not alive:
        return Check(name, "ok", f"{pidsumok} · виконавець не запущений",
                     "вести чергу: `nysh queue run`")
    return Check(name, "ok", pidsumok + (" · виконавець працює" if alive else ""))


CHECKS = (_version, _skills, _skill_listing, _python, _workspace, _cloud_sync, _disk, _profile,
          _library, _cloud_pdfs, _case_depth, _chain, _queue, _decode_visible, _history, _case_keys, _torch,
          _engines, _models, _rent)

#: Перевірки, які мають сенс лише при ввімкненій секції. 🔴 Не косметика:
#: «⚠ рушії не встановлені» на машині того, хто прийшов подивитись каталог
#: справ, — це порада полагодити те, чого він не ставив і не збирався. Доктор
#: мусить казати про готовність до тієї роботи, яку тут справді роблять.
SECTION_OF_CHECK = {_torch: "htr", _engines: "htr", _models: "htr",
                    _rent: "htr", _profile: "research", _queue: "htr"}


def _active_sections() -> frozenset[str] | None:
    """Ввімкнені секції або `None`, якщо простору ще немає.

    `None` означає «не звужувати»: доктора часто гукають до `nysh init`, саме
    щоб дізнатись, чого бракує, — і мовчати там про рушії було б найгіршим
    моментом для мовчання.
    """
    from nyshporka.core.workspace import WorkspaceError, workspace

    try:
        return workspace().sections
    except WorkspaceError:
        return None


def run() -> list[Check]:
    # 🔴 Кеш огляду рушіїв живе рівно один прогін. У демоні процес не вмирає
    # тижнями, і без цього рядка доктор показував би стан, який був на першому
    # відкритті сторінки, — тобто відповідав би «рушіїв немає» тому, хто щойно
    # їх поставив і натиснув «перевірити ще раз».
    _engine_report.cache_clear()
    out: list[Check] = []
    active = _active_sections()
    for fn in CHECKS:
        need = SECTION_OF_CHECK.get(fn)
        if need and active is not None and need not in active:
            continue
        try:
            out.append(fn())
        except Exception as exc:  # перевірка не має валити доктора
            out.append(Check(fn.__name__.strip("_"), "warn",
                             f"перевірка не пройшла: {type(exc).__name__}: {exc}"))
    return out


def cuda_tag(capability: str) -> str | None:
    """Compute capability карти → тег колеса torch.

    🔴 Матриця живе в маніфесті рушіїв, а не в коді: cu126 під sm_75
    (GTX 16xx / RTX 20xx) на новіших картах не працює взагалі, і зашитий тег
    зробив би застосунок непрацездатним на половині заліза — мовчки, бо
    встановиться воно однаково. Тут лише тонка обгортка: одне джерело правди
    про залізо мусить лишатись одним.
    """
    from nyshporka.htr import manifest as M

    return M.active().cuda_tag(capability)
