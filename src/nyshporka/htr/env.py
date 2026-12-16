"""🖋 Середовище рушіїв читання: створення, перевірка, контракт.

Рушії живуть в окремому venv (kraken конфліктує резолвером з основним пакетом,
а torch ставиться під конкретну карту). Застосунок говорить із ним лише через
підпроцес, тож єдине, що їх пов'язує, — файл-контракт `htr_env.json`.

🔴 Три речі, які тут виправлено проти попереднього сетапу:

1. **Ставиться те, що справді потрібно.** Попередній ставив kraken і torch, але
   не `strhub`/`timm`/`nltk` — і на чистій машині kraken-рушії працювали, а
   PARSeq не запускався взагалі. Перелік тепер у маніфесті, де дірку видно.
2. **Шляхи крос-платформні.** Було зашито `Scripts/python.exe`, тобто на Linux
   і macOS сетап не працював у принципі.
3. **CUDA обирається за картою, а не зашивається.** Індекс `cu126` підібраний
   під sm_75; на новіших картах таке колесо не працює. Карта поза відомими
   межами лишається на CPU: повільно, але робочо — краще, ніж колесо, яке не
   запускається. ⚠ Про карту питається ДРАЙВЕР (`htr/gpu.py` → `nvidia-smi`), а
   не torch: у CPU-колеса, яке ставиться кроком вище, CUDA немає за побудовою,
   тож його відповідь «карти немає» нічого не означає (issue #7).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from nyshporka.htr import gpu
from nyshporka.htr import manifest as M

#: Версія контракту. Піднімається, коли міняється склад файлу, щоб застосунок
#: міг відрізнити «середовища немає» від «середовище зі старої версії».
ENV_SCHEMA = 2
ENV_FILENAME = "htr_env.json"


def venv_python(venv: Path) -> Path:
    """Інтерпретатор усередині venv — там, де його кладе платформа."""
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def venv_bin(venv: Path, name: str) -> Path:
    exe = f"{name}.exe" if os.name == "nt" else name
    return venv / ("Scripts" if os.name == "nt" else "bin") / exe


@dataclass(frozen=True)
class EnvReport:
    """Що вдалося з'ясувати про середовище. Порожні поля — це теж відповідь."""

    ok: bool
    python: Path | None = None
    kraken: str = ""
    torch: str = ""
    cuda: bool = False
    capability: str = ""
    #: Карта Apple (MPS) у torch рушіїв справді рахує — питається лише на macOS.
    mps: bool = False
    missing: tuple[str, ...] = ()
    problems: tuple[str, ...] = ()
    #: Стоїть, але не тієї версії, що закріплена в маніфесті (`==`). Не
    #: «зламано», а «застаріло»: `setup()` оновлює це на місці.
    stale: tuple[str, ...] = ()
    #: torch стоїть (метадані є), а `import torch` падає — чому саме. Порожньо,
    #: коли torch вантажиться або його немає зовсім.
    torch_broken: str = ""
    #: HIP у збірці torch; cuda тут означає працездатність спільного API torch.cuda.
    hip: str = ""


#: Змінні, якими батьківський Python каже дитині, ДЕ її стандартна бібліотека.
#: Для чужого інтерпретатора вони брехня.
_PARENT_PYTHON_VARS = ("PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONEXECUTABLE",
                       "__PYVENV_LAUNCHER__", "VIRTUAL_ENV", "UV_INTERNAL__PYTHONHOME")


def foreign_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Оточення для процесу в ІНШОМУ інтерпретаторі — середовищі рушіїв.

    🔴 `uv run` ставить `PYTHONHOME` на свій Python, і дитина його успадковує.
    Інтерпретатор рушіїв іншої версії (3.11 проти 3.13) тоді бере чужу
    стандартну бібліотеку й падає ще на `import re` («SRE module mismatch»).
    Назовні це виглядало як «середовище рушіїв не готове (бракує: kraken…)» —
    при тому, що все стояло (знайдено живим прогоном черги 30.09.2026).
    """
    import os

    env = {k: v for k, v in os.environ.items() if k not in _PARENT_PYTHON_VARS}
    env.setdefault("PYTHONIOENCODING", "utf-8")
    # власні triton-ядра torch 2.14 без gcc роняють читання — див. `runner.py`
    env.setdefault("TORCH_DISABLE_NATIVE_JIT", "1")
    env.update(extra or {})
    return env


def _probe(py: Path, code: str, timeout: int = 120) -> str | None:
    """Виконати рядок у чужому інтерпретаторі; None — якщо не вийшло."""
    try:
        r = subprocess.run([str(py), "-c", code], capture_output=True, text=True,
                           timeout=timeout, encoding="utf-8", errors="replace",
                           env=foreign_env())
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def _version_of(py: Path, dist: str) -> str:
    return _probe(py, f"import importlib.metadata as m; print(m.version({dist!r}))") or ""


def _import_failure(py: Path, module: str, timeout: int = 120) -> str:
    """Чому `import <module>` падає в чужому інтерпретаторі — весь stderr, або ''."""
    try:
        r = subprocess.run([str(py), "-c", f"import {module}"], capture_output=True,
                           text=True, timeout=timeout, encoding="utf-8",
                           errors="replace", env=foreign_env())
    except (OSError, subprocess.SubprocessError):
        return ""
    return (r.stderr or "").strip() if r.returncode else ""


#: Бібліотеки Visual C++, без яких torch на Windows не вантажить власних DLL.
#: `vcruntime140_1.dll` є лише в x64-збірці середовища виконання.
_VC_DLLS = ("msvcp140.dll", "vcruntime140.dll")
_VC_DLLS_X64 = ("vcruntime140_1.dll",)
#: Офіційний інсталятор Microsoft; `{arch}` — x64 або arm64.
VC_REDIST_URL = "https://aka.ms/vs/17/release/vc_redist.{arch}.exe"


def _vc_arch() -> str:
    import platform

    return "arm64" if platform.machine().upper() == "ARM64" else "x64"


def vc_runtime_missing() -> tuple[str, ...]:
    """Яких бібліотек Visual C++ бракує в системі; на не-Windows — нічого.

    🔴 Без них `import torch` падає «Error loading c10.dll», а пакет при цьому
    стоїть: метадані на місці, і огляд, що питав лише метадані, казав «рушії
    готові». Так було в чистій Windows Sandbox 11.10.2026 — `doctor` зелений,
    читання не запускається. Звичайна машина отримує ці бібліотеки з першою ж
    грою чи офісом, тож вада тиха: ловиться лише на свіжій системі.
    """
    if os.name != "nt":
        return ()
    sysdir = Path(os.environ.get("SYSTEMROOT") or r"C:\Windows") / "System32"
    want = _VC_DLLS + (_VC_DLLS_X64 if _vc_arch() == "x64" else ())
    return tuple(d for d in want if not (sysdir / d).is_file())


def _torch_load_error(py: Path) -> str:
    """torch стоїть, а не вантажиться: причина й ліки одним рядком."""
    err = _import_failure(py, "torch")
    missing = vc_runtime_missing()
    if missing or "c10.dll" in err or "Visual C++" in err:
        what = ", ".join(missing) or "бібліотек Visual C++"
        return (f"torch стоїть, але не вантажиться: бракує Microsoft Visual C++ "
                f"Redistributable ({what}). `nysh htr install` поставить його — "
                f"Windows попросить дозволу адміністратора")
    lines = [ln.strip() for ln in err.splitlines() if ln.strip()]
    why = next((ln for ln in reversed(lines) if "Error" in ln), lines[-1] if lines else "")
    return (f"torch стоїть, але не вантажиться: {why or 'причини інтерпретатор не назвав'}. "
            f"`nysh htr install` перевірить і доставить середовище")


#: «torch рахує на карті» — справжнім ядром, а не `is_available()`.
#: 🔴 `is_available()` каже True і тоді, коли в колесі немає ядер під цю карту:
#: колесо torch 2.14 з PyPI на Linux зібране під CUDA 13 (cu130), де найдавніша
#: архітектура — sm_75: V100 (sm_70) і GTX 10xx (sm_61) лишаються без ядер.
#: Тоді крок під карту пропускався, а читання падало аж на прогоні з «no kernel
#: image is available» (Vast V100, 04.10.2026: torch 2.14.0+cu130, усі `nysh
#: read` — rc=1 при GPU 0%).
CUDA_WORKS = ("import torch; print(torch.cuda.is_available() and "
              "float((torch.ones(4, device='cuda') * 2).sum()) == 8.0)")
#: Те саме для карти Apple: «доступний» і «рахує» — різні відповіді, і питається
#: друга. На не-macOS проба не запускається зовсім — там MPS немає за побудовою.
ROCM_WORKS = ("import torch; print(bool(getattr(torch.version, 'hip', None)) and "
              "torch.cuda.is_available() and "
              "float((torch.ones(4, device='cuda:0') * 2).sum()) == 8.0)")
MPS_WORKS = ("import torch; m = getattr(torch.backends, 'mps', None); "
             "print(bool(m and m.is_available()) and "
             "float((torch.ones(4, device='mps') * 2).sum()) == 8.0)")


def inspect(venv: Path, man: M.Manifest | None = None) -> EnvReport:
    """Що є в середовищі — без спроб щось лагодити. Огляди йдуть по одному."""
    with _INSPECT_LOCK:
        return _inspect(venv, man)


def _inspect(venv: Path, man: M.Manifest | None = None) -> EnvReport:
    """Що є в середовищі — без спроб щось лагодити.

    Розділення огляду й полагодження тут не косметичне: `doctor` мусить уміти
    сказати правду, не змінюючи стану, інакше діагностика й лікування зливаються
    в одну дію, яку страшно запускати.
    """
    man = man or M.active()
    py = venv_python(venv)
    if not py.exists():
        return EnvReport(ok=False, problems=(f"немає інтерпретатора: {py}",))

    missing: list[str] = []
    #: Версії пакетів маніфесту — одна проба на пакет на весь огляд.
    versions: dict[str, str] = {}
    for spec in man.packages:
        # 🔴 Ріже `manifest.dist_name`, а не власний вираз. Доти тут стояла
        # копія, і саме розбіжність між нею і тим, як ім'я шукав `setup`,
        # давала тиху ваду. Копія до того ж не знала ні `~=`, ні екстр.
        dist = M.dist_name(spec)
        versions[dist] = _version_of(py, dist)
        if not versions[dist]:
            missing.append(dist)
    for v in man.vcs_packages:
        # 🔴 Модуль із `probe`, а не голе ім'я: порожній `strhub` (з архіву
        # коміту, 0.28.4) імпортувався, а Писар падав без `strhub.models.parseq`.
        if _probe(py, f"import {v.get('probe') or v['name']}") is None:
            missing.append(v["name"])

    kraken = _version_of(py, "kraken")
    torch_v = _probe(py, "import torch; print(torch.__version__)") or ""
    # 🔴 Метадані torch є, а імпорт — ні: пакет стоїть, але не вантажиться.
    # Доти цей випадок не потрапляв ні в «бракує», ні в проблеми, і звіт казав
    # «рушії готові» там, де читання не запускалось (Windows без Visual C++).
    torch_broken = _torch_load_error(py) if not torch_v and _version_of(py, "torch") else ""
    cuda = _probe(py, CUDA_WORKS) == "True"
    hip_probe = (_probe(py, "import torch; print('HIP=' + str(torch.version.hip or ''))")
                 if torch_v else None)
    hip = hip_probe[4:] if hip_probe and hip_probe.startswith("HIP=") else ""
    cap = _probe(py, "import torch; print('%d.%d' % torch.cuda.get_device_capability(0))") \
        if cuda and not hip else ""
    mps = (sys.platform == "darwin" and bool(torch_v) and not cuda
           and _probe(py, MPS_WORKS) == "True")

    problems: list[str] = []
    stale: list[str] = []
    for spec in man.packages:
        dist = M.dist_name(spec)
        if "==" not in spec:
            # Межі (`torchvision<=0.29.1`): версія поза ними оновлюється на місці.
            # Без цього стеля діяла б лише на свіже середовище, а вже поставлений
            # незвірений torchvision 0.29.2 лишався б назавжди (відгук №12).
            have = versions.get(dist, "")
            if have and M.spec_allows(spec, have) is False:
                stale.append(dist)
            continue
        want = spec.split("==", 1)[1].strip()
        have = kraken if dist == "kraken" else versions.get(dist, "")
        if have and have != want:
            stale.append(dist)
    want_k = next((s.split("==")[1] for s in man.packages
                   if s.startswith("kraken==")), "")
    if kraken and want_k and kraken != want_k:
        problems.append(
            f"kraken {kraken}, а патчі сегментації звірені на {want_k} — "
            f"розбіжність буде тихою: інші полігони рядків, тобто інший текст. "
            f"`nysh htr install` оновить середовище на місці")
    if torch_broken:
        problems.append(torch_broken)

    rep = EnvReport(ok=not missing and not problems, python=py, kraken=kraken,
                    torch=torch_v, cuda=cuda, capability=cap or "", mps=mps,
                    missing=tuple(missing), problems=tuple(problems),
                    stale=tuple(stale), torch_broken=torch_broken, hip=hip)
    # Свіжий вдалий огляд — найкраща відповідь і для плану читання: діагностика
    # головної (`home.machine`) так заздалегідь прогріває `inspect_cached`, і
    # перше «Що робитимемо» за сесію не чекає десяти процесів.
    if rep.ok:
        import time

        _INSPECTED[str(venv)] = ((*_venv_stamp(venv), hash(tuple(man.packages))),
                                 time.monotonic(), rep)
    return rep


#: Один огляд середовища за раз на процес — див. `inspect_cached`.
_INSPECT_LOCK = threading.RLock()
#: Огляди середовища для плану читання: venv → (штамп, коли знято, звіт).
_INSPECTED: dict[str, tuple[tuple[int, ...], float, EnvReport]] = {}
#: Скільки живе огляд навіть за незмінного штампа: карта чи драйвер можуть
#: змінитись без жодного файлу в середовищі.
INSPECT_TTL_SEC = 600.0


def _venv_stamp(venv: Path) -> tuple[int, ...]:
    """Час зміни інтерпретатора, теки пакетів і `pyvenv.cfg`.

    Встановлення, оновлення чи видалення пакета міняє теку пакетів (там
    з'являються й зникають теки `*.dist-info`), тож штамп ловить саме те, що
    перевіряє огляд.
    """
    site = venv / "Lib" / "site-packages"
    if not site.is_dir():
        site = next(iter(sorted((venv / "lib").glob("python*/site-packages"))), site)
    out: list[int] = []
    for p in (venv_python(venv), site, venv / "pyvenv.cfg"):
        try:
            out.append(p.stat().st_mtime_ns)
        except OSError:
            out.append(0)
    return tuple(out)


def inspect_cached(venv: Path, man: M.Manifest | None = None) -> EnvReport:
    """Той самий огляд, що `inspect`, але раз на стан середовища.

    🔴 Огляд — десять окремих процесів чужого інтерпретатора (імпорт torch,
    спроба ядра на карті): 11 с із 13.6, які коштувала кнопка «Що робитимемо»,
    і ще стільки ж — «Читати» (холодний прохід 07.10.2026: картка 15 с стояла
    на «Хвилинку…», і людина не бачила, що читання пішло). План питає одне й
    те саме щоразу; відповідь міняється, лише коли міняється середовище.

    ⚠ Тільки для плану. Діагностика (`nysh doctor`, `nysh htr env`) кличе
    `inspect` напряму: там питання саме в тому, яке середовище ЗАРАЗ.
    """
    import time

    asked = man
    man = man or M.active()
    key = str(venv)
    stamp = (*_venv_stamp(venv), hash(tuple(man.packages)))

    def _hit() -> EnvReport | None:
        got = _INSPECTED.get(key)
        if got is not None and got[0] == stamp and time.monotonic() - got[1] < INSPECT_TTL_SEC:
            return got[2]
        return None

    rep = _hit()
    if rep is not None:
        return rep
    # 🔴 Під замком: огляд, що вже йде (діагностика головної прогріває кеш у
    # фоні), треба дочекатись і взяти, а не запускати поруч другий — це
    # подвійні десять процесів torch і ті самі 11 с для людини.
    with _INSPECT_LOCK:
        rep = _hit()
        if rep is not None:
            return rep
        # Невдалий огляд не кешується (див. `inspect`): людина лагодить
        # середовище й тисне знову, і відповідь мусить бути свіжою. Замок
        # повторно входимий — `inspect` бере той самий.
        return inspect(venv, asked) if asked is not None else inspect(venv)


class ToolMissing(RuntimeError):
    """Зовнішнього інструмента немає на машині — з назвою і що з цим робити.

    🔴 Окремий тип, а не голий `FileNotFoundError` із надр `subprocess`. Той
    приходить із текстом ОС мовою системи («Не удается найти указанный файл»),
    без назви інструмента й без жодної підказки — тобто на найчастішому шляху
    («поставив pip-ом, запустив `nysh htr install`») людина отримує трасу стека
    замість одного рядка про те, чого бракує.
    """


def intel_mac() -> bool:
    """Mac з процесором Intel — або Python під Rosetta на Apple Silicon.

    🔴 Issue #10. PyTorch перестав випускати колеса для macOS x86_64 після
    torch 2.2.2 / torchvision 0.17.2, а `kraken==7.1.1` — пін під патчі, який
    знімати не можна, — вимагає torch ≥ 2.9. З PyPI цю пару не скласти ніколи,
    тож тут середовище створюється інакше: інтерпретатор і torch беруться з
    conda-forge (`Manifest.conda_*`), а решта ставиться pip'ом, як усюди.

    ⚠ Питається ІНТЕРПРЕТАТОР, а не залізо: Python під Rosetta теж каже
    `x86_64`, і йому теж потрібні x86-колеса.
    """
    import platform

    return sys.platform == "darwin" and platform.machine() == "x86_64"


#: Статичний micromamba для Intel Mac — один файл, без Python і без установки.
MICROMAMBA_URL = "https://micro.mamba.pm/api/micromamba/osx-64/latest"


def _conda_tool() -> str:
    """Чим створювати conda-середовище: те, що вже є, або власний micromamba.

    Порядок: `micromamba` → `mamba` → `conda` з PATH; далі — той micromamba, що
    його вже приносили сюди; далі — завантажити. 🔴 Приносити самим, а не
    радити «поставте conda»: uv інсталятор теж приносить сам, і людина, яка
    щойно поставила застосунок одним рядком, не мусить на другому кроці йти
    по інший пакетний менеджер. Лягає в теку застосунку поруч із uv, і
    `nysh uninstall` знімає її разом з рештою.
    """
    for name in ("micromamba", "mamba", "conda"):
        found = _resolve_tool(name)
        if found:
            return found
    own = _micromamba_home() / "bin" / "micromamba"
    if own.is_file():
        return str(own)
    return _fetch_micromamba(own)


def _micromamba_home() -> Path:
    from nyshporka.setup.update import install_home

    return install_home() / "micromamba"


def _fetch_micromamba(target: Path) -> str:
    """Завантажити статичний micromamba у теку застосунку; шлях до бінарника."""
    import tarfile
    import tempfile

    import httpx

    print(f"⬇ micromamba ({MICROMAMBA_URL})…")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "micromamba.tar.bz2"
        with httpx.stream("GET", MICROMAMBA_URL, follow_redirects=True, timeout=120) as r:
            r.raise_for_status()
            with archive.open("wb") as fh:
                for chunk in r.iter_bytes():
                    fh.write(chunk)
        with tarfile.open(archive, "r:bz2") as tar:
            member = next((m for m in tar.getmembers()
                           if m.name.endswith("bin/micromamba")), None)
            if member is None:
                raise ToolMissing("micromamba: в архіві немає bin/micromamba — "
                                  "формат роздачі змінився; поставте вручну: "
                                  "brew install micromamba")
            src = tar.extractfile(member)
            assert src is not None
            target.write_bytes(src.read())
    target.chmod(0o755)
    print(f"✓ micromamba: {target}")
    return str(target)


def _create_conda_env(venv: Path, man: M.Manifest, tool: str) -> None:
    """Середовище з conda-forge: інтерпретатор і torch звідти, решта — pip.

    ⚠ `MAMBA_ROOT_PREFIX` показує в теку застосунку: інакше micromamba завів
    би `~/micromamba` з кешем пакетів у домівці людини — рівно те, чого
    інсталятор навчився не робити 07.09.2026.
    """
    if not man.conda_packages:
        raise ToolMissing("у маніфесті рушіїв немає блоку conda — на цій машині "
                          "torch не поставити: PyPI не має колес для macOS x86_64")
    env = {**os.environ, "MAMBA_ROOT_PREFIX": str(_micromamba_home() / "root")}
    _run([tool, "create", "--yes", "-p", str(venv), "--override-channels",
          "-c", man.conda_channel or "conda-forge",
          f"python={man.python}", *man.conda_packages], env=env)


def _need_tool(name: str, why: str, how: str) -> None:
    """Перевірити перед запуском, а не впасти всередині.

    Обидві перевірки тут не про педантизм: `uv` і `git` у цьому пакеті — не
    залежності збірки, тож у людини, яка ставила `pip install`, їх може не бути
    зовсім. Збірка середовища рушіїв — єдине місце, де вони потрібні, і саме там
    їхня відсутність досі виглядала як поломка застосунку.
    """
    if _resolve_tool(name):
        return
    raise ToolMissing(f"{name} не знайдено — {why}\n"
                      f"  {how}")


def _resolve_tool(name: str) -> str:
    """Голе ім'я інструмента → абсолютний шлях, і НЕ з поточної теки.

    🔴 На Windows і `shutil.which`, і `CreateProcess` для імені без шляху
    дивляться спершу в cwd. Людина, що стоїть у теці щойно розпакованої чужої
    зйомки і запускає `nysh htr install`, виконала б `uv.exe` звідти. Знайдене
    під cwd відкидається, решта повертається абсолютним шляхом — саме він і
    йде в `subprocess`.
    """
    if os.path.sep in name or (os.path.altsep and os.path.altsep in name):
        return name                        # уже шлях — людина знає, що робить
    found = shutil.which(name)
    if not found:
        # 🔴 `uv` може бути й НЕ в PATH — і це не збій, а норма з 07.09.2026:
        # інсталятор кладе його у власну теку застосунку саме для того, щоб не
        # чіпати чуже середовище, і сам кличе повним шляхом. Без цього рядка
        # `nysh htr install` відмовляв би «uv не знайдено» на машині, де uv
        # щойно поставили ми, і порада «поставте uv» вела б на другу копію.
        return _from_install_info(name)
    try:
        if Path(found).resolve().parent == Path.cwd().resolve():
            return ""
    except OSError:
        return ""
    return found


def _from_install_info(name: str) -> str:
    """Інструмент за слідом інсталятора: `uv=` в `install-info.ini`.

    ⚠ Тільки `uv`: більше інсталятор нічого не приносить, а вгадувати шляхи
    решти означало б підсунути чужий бінарник під знайомим іменем.
    """
    if name != "uv":
        return ""
    try:
        from nyshporka.setup.update import install_info

        got = install_info().get("uv", "")
    except Exception:
        return ""
    return got if got and Path(got).is_file() else ""


def _ensure_vc_runtime() -> None:
    """Доставити Microsoft Visual C++ Redistributable, якщо його бракує (Windows).

    Без нього torch не вантажиться взагалі (див. `vc_runtime_missing`), тобто
    середовище рушіїв стоїть, а читання не працює. Ставиться офіційний
    інсталятор Microsoft — після звірки підпису. Права адміністратора просить
    сама Windows: це системний компонент, у теку застосунку його не покласти.

    ⚠ Відмова тут не валить `setup`: пакети ставляться далі, а підсумковий
    огляд назве проблему й ліки. Приймач — НЕ код інсталятора, а повторна
    перевірка бібліотек: «поставилось» без файлів нічого не означає.
    """
    missing = vc_runtime_missing()
    if not missing:
        return
    url = VC_REDIST_URL.format(arch=_vc_arch())
    print(f"② бракує Microsoft Visual C++ Redistributable ({', '.join(missing)}) — "
          f"без нього torch не вантажиться.\n"
          f"   Ставлю з {url}; Windows попросить дозволу адміністратора…")
    import tempfile

    exe = Path(tempfile.gettempdir()) / f"nysh-vc_redist.{_vc_arch()}.exe"
    why = ""
    try:
        _download(url, exe)
        rc = _run_signed_elevated(exe, ["/install", "/passive", "/norestart"])
        if rc not in (0, 1638, 3010):    # 1638 — новіша версія вже стоїть; 3010 — просить перезапуск
            why = f"інсталятор повернув {rc}"
    except Exception as exc:  # мережа, підпис, відмова у вікні Windows
        why = str(exc).strip().splitlines()[-1] if str(exc).strip() else type(exc).__name__
    finally:
        exe.unlink(missing_ok=True)
    if vc_runtime_missing():
        print(f"⚠ Visual C++ Redistributable не поставився{f' ({why})' if why else ''}.\n"
              f"  Поставте вручну: {url} — і повторіть `nysh htr install`")
    else:
        print("✓ Visual C++ Redistributable на місці")


def _download(url: str, target: Path) -> None:
    import httpx

    with httpx.stream("GET", url, follow_redirects=True, timeout=120) as r:
        r.raise_for_status()
        with target.open("wb") as fh:
            for chunk in r.iter_bytes():
                fh.write(chunk)


def _run_signed_elevated(exe: Path, args: list[str]) -> int:
    """Запустити інсталятор Microsoft від адміністратора — лише з дійсним підписом.

    🔴 `PSModulePath` прибирається: Windows PowerShell 5.1, запущений із
    PowerShell 7, успадковує його шляхи й не вантажить власний модуль безпеки —
    `Get-AuthenticodeSignature` тоді «не знайдено», і звірка підпису падала б
    на машині, де все гаразд (спіймано 11.10.2026).
    """
    q = str(exe).replace("'", "''")
    arglist = ",".join("'" + a.replace("'", "''") + "'" for a in args)
    script = (
        "$ErrorActionPreference = 'Stop'; "
        f"$s = Get-AuthenticodeSignature -LiteralPath '{q}'; "
        "if ($s.Status -ne 'Valid' -or $s.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation') "
        "{ [Console]::Error.WriteLine('підпис інсталятора не Microsoft: ' + $s.Status); exit 2 }; "
        f"$p = Start-Process -FilePath '{q}' -ArgumentList {arglist} -Verb RunAs -Wait -PassThru; "
        "exit $p.ExitCode")
    env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=env, timeout=1800)
    if r.returncode == 2 or (r.returncode and r.stderr.strip()):
        raise RuntimeError((r.stderr or "").strip() or f"код {r.returncode}")
    return r.returncode


class UntrustedMount(RuntimeError):
    """Windows відмовився проходити junction, який uv робить для Python (448)."""


def _uv_env() -> dict[str, str]:
    """Тека інтерпретаторів інсталятора — щоб venv рушіїв (інша мінорна версія,
    `engines.yaml`) не пішов по Python у Roaming і не впав там на 448."""
    from nyshporka.setup.update import uv_python_env

    return foreign_env(uv_python_env())


def _run_watching_448(cmd: list[str]) -> None:
    """`uv venv` — єдиний виклик, що КАЧАЄ інтерпретатор: його stderr читаємо.

    Решту (`uv pip install` на гігабайти torch) не перехоплюємо: там людина
    дивиться на поступ наживо, а Python уже стоїть.
    """
    print("  $ " + " ".join(cmd))
    r = subprocess.run(cmd, env=_uv_env(), stderr=subprocess.PIPE, text=True,
                       encoding="utf-8", errors="replace", check=False)
    if r.stderr:
        sys.stderr.write(r.stderr)
    if r.returncode:
        from nyshporka.setup.update import untrusted_mount_hint

        hint = untrusted_mount_hint(r.stderr)
        if hint:
            raise UntrustedMount(hint)
        raise subprocess.CalledProcessError(r.returncode, cmd, stderr=r.stderr)


def _run(cmd: list[str], env: dict[str, str] | None = None) -> None:
    """Команда установки — в оточенні без змінних батьківського Python.

    🔴 Python у venv, створеному uv на Windows, сам ставить собі `PYTHONHOME`.
    `uv pip install` передає його далі, і пакет без колеса під Windows
    (`coremltools`, залежність kraken) збирався інтерпретатором 3.11 зі
    стандартною бібліотекою 3.12/3.13 застосунку: `SyntaxError` у `typing.py`,
    і свіже `nysh htr install` падало (пісочниця оновлення, 04.10.2026).
    """
    print("  $ " + " ".join(cmd))
    subprocess.run(cmd, check=True, env=env if env is not None else _uv_env())


def setup(venv: Path, *, man: M.Manifest | None = None, with_cuda: bool = True,
          uv: str = "uv", force_tag: str = "") -> EnvReport:
    """Створити, доповнити або оновити на місці. Ідемпотентно.

    Наявне й правильне не чіпається; відсутнє ставиться; закріплене (`==`)
    іншої версії — оновлюється в тому самому venv. Нового середовища поруч зі
    старим не з'являється ніколи: це був би другий torch на 2.5–4 ГБ.
    """
    man = man or M.active()
    _need_tool(uv, "ним створюється й наповнюється середовище рушіїв",
               "Windows: winget install astral-sh.uv · "
               "Linux/macOS: curl -LsSf https://astral.sh/uv/install.sh | sh")
    uv = _resolve_tool(uv) or uv
    # git потрібен специфікаціям `git+…` — зокрема PARSeq: архів коміту ставить
    # порожній `strhub` (див. `engines.yaml`).
    via_git = [v["name"] for v in man.vcs_packages if "git+" in v["spec"]]
    if via_git:
        _need_tool("git", "з нього ставиться " + ", ".join(via_git),
                   "https://git-scm.com/downloads")
    # До довгого завантаження torch, а не після: вікно дозволу Windows людина
    # побачить одразу, а не через десять хвилин.
    _ensure_vc_runtime()
    py = venv_python(venv)

    if py.exists():
        print(f"✓ середовище є: {venv}")
    elif intel_mac():
        # 🔴 Intel Mac: `uv venv` + pip дали б відмову резолвера на torch уже
        # після того, як усе інше стало. Інтерпретатор і torch — з conda-forge.
        print(f"① створюю {venv.name} з conda-forge (python {man.python} + torch: "
              f"PyPI не має колес torch для macOS x86_64)…")
        _create_conda_env(venv, man, _conda_tool())
    else:
        print(f"① створюю {venv.name} (python {man.python})…")
        # Інтерпретатор — окремим кроком: `uv venv` сам качає його й падає на
        # junction мінорної версії (448), а `ensure_python` такий збій обходить.
        from nyshporka.setup.update import UNTRUSTED_MOUNT_HINT, PythonInstallFailed, ensure_python

        try:
            python = ensure_python(uv, man.python, _uv_env())
        except PythonInstallFailed as e:
            if str(e) == UNTRUSTED_MOUNT_HINT:
                raise UntrustedMount(str(e)) from None
            raise
        _run_watching_448([uv, "venv", str(venv), "--python", python])

    rep = inspect(venv, man)
    need = [*rep.missing, *rep.stale]
    if need:
        if rep.stale:
            print(f"② оновлюю на місці: {', '.join(rep.stale)}"
                  + (f"; ставлю: {', '.join(rep.missing)}" if rep.missing else ""))
        else:
            print(f"② ставлю: {', '.join(rep.missing)}")
        # 🔴 За КЛЮЧЕМ, а не підрядком. Доти рядок звучав
        # `if any(m in s for m in rep.missing)` і мовчки викидав усе, чиє ім'я
        # не є підрядком власної специфікації, — тобто рівно git-залежності:
        # `strhub` проти `git+https://github.com/baudm/parseq.git`. PARSeq не
        # ставився ніколи, `pip` виходив із нуля, а `doctor` слав по колу назад
        # у цю саму команду.
        plan = man.install_specs()
        unknown = [m for m in need if m not in plan]
        if unknown:
            # Пакет, якого бракує, але ставити його нема чим. Мовчати про це
            # найгірше: далі буде «поставив» і те саме «бракує» — без причини.
            print(f"⚠ у маніфесті немає, чим ставити: {', '.join(unknown)}")
        if any(m in plan for m in need):
            # 🔴 У резолвер іде ВЕСЬ маніфест, а не лише відсутнє. `uv pip install`
            # не зважає на обмеження вже встановлених пакетів, яких немає в
            # запиті: доставлений окремо `nltk` підняв `click` до 8.5, хоча
            # kraken 7.1.1 тримає `click<8.3` (спіймано 04.10.2026 сухим прогоном).
            # Задоволене uv не чіпає, тож зайвого це не ставить — зокрема torch:
            # якщо наявний у межах kraken, він лишається, і оновлення kraken
            # коштує десятки МБ, а не 2.5 ГБ нового колеса.
            # 🔴 Пакет «не з PyPI», якого бракує, може стояти зламаним (порожній
            # `strhub` з 0.28.4): метадані є, і без примусу uv лишив би його як є.
            again = [a for v in man.vcs_packages if v["name"] in rep.missing
                     for a in ("--reinstall-package", v["name"])]
            _run([uv, "pip", "install", "--python", str(venv_python(venv)),
                  *again, *plan.values()])
        else:
            # ⚠ `uv pip install` без жодного пакета виходить ненульовим кодом,
            # а `_run` іде з `check=True` — тобто порожній список ронив команду
            # трасуванням там, де насправді просто нема чого ставити.
            print("⚠ ставити нема чого — жодної специфікації не знайшлось")
    else:
        print("✓ пакети на місці")

    if with_cuda:
        _ensure_cuda(venv, man, uv=uv, force_tag=force_tag)

    return inspect(venv, man)


def _pinned_torch(py: Path, man: M.Manifest) -> list[str]:
    """torch і torchvision під карту — ТИХ САМИХ версій, що вже стоять.

    🔴 Без піну `--reinstall torch torchvision` з CUDA-індексу бере найновіше, і
    обмеження kraken (`torch<=2.14` у 7.1.1) резолвер уже не бачить: заміряно
    02.10.2026 — на місце версії, яку поставив крок ②, приїхала 2.14.1+cu126,
    `uv pip check` — «incompatible». Патчі сегментації звірені на тому, що
    резолвить kraken, тож колесо під карту має бути тією самою версією.
    Локальна мітка (`+cpu`) відкидається: `==2.10.0` бере й `2.10.0+cu126`.

    🔴 Пінується лише torch. torchvision кожного випуску вимагає рівно свій torch,
    тож при піні torch резолвер сам бере torchvision, зібраний під нього на ЦЬОМУ
    індексі, у межах стелі маніфесту (`torchvision<=…`). Пін torchvision на версію
    з PyPI ламав крок: 03.11.2026 крок ② поставив 0.29.2, а на cu126 і cu130 є лише
    0.29.1 — «there is no version of torchvision==0.29.2», лишалась CPU-збірка
    (відгук №12 порталу).
    """
    specs = man.install_specs()
    out: list[str] = []
    for dist in man.torch_default:
        if dist == "torch":
            have = _version_of(py, dist).split("+", 1)[0]
            out.append(f"{dist}=={have}" if have else dist)
        else:
            out.append(specs.get(dist, dist))
    return out


def _ensure_rocm(py: Path, man: M.Manifest, uv: str, tag: str) -> None:
    """Експериментальний індекс PyTorch, обраний користувачем, лише Linux."""
    if sys.platform != "linux" or not re.fullmatch(r"rocm\d+\.\d+(?:\.\d+)?", tag):
        print("⚠ ROCm: потрібні Linux і тег rocmX.Y (або rocmX.Y.Z); torch не змінено")
        return
    if _probe(py, ROCM_WORKS) == "True":
        print("✓ torch уже бачить карту AMD (ROCm; експериментально)")
        return
    print(f"③ доставляю torch під AMD (ROCm → {tag})…")
    try:
        _run([uv, "pip", "install", "--python", str(py), "--reinstall",
              *_pinned_torch(py, man), "--index-url", man.cuda_index_url(tag)])
    except subprocess.CalledProcessError:
        print(f"⚠ ROCm: колесо {tag} не встало; звірте версії torch, ROCm і драйвер")
        return
    if _probe(py, ROCM_WORKS) == "True":
        print(f"✓ ROCm рахує; для проби задайте {gpu.DEVICE_ENV}=rocm")
    else:
        print("⚠ ROCm: проба ядра не пройшла; підтримку карти не підтверджено")


def _ensure_cuda(venv: Path, man: M.Manifest, uv: str = "uv", force_tag: str = "") -> None:
    """Доставити CUDA-збірку torch за карткою, яку показує ДРАЙВЕР, не torch.

    🔴 Доти capability питали в самого torch — щойно поставленого кроком вище з
    PyPI, тобто на Windows у CPU-колесі, де CUDA немає взагалі. `device_count()`
    віддавав 0, карта «зникала», і людина з робочою RTX 3050 читала «карти не
    видно» (issue #7). На Linux це працювало випадково: там дефолтне колесо
    тягне бандл `nvidia-*-cu12`. Питає тепер `htr/gpu.py` — через `nvidia-smi`,
    який приїжджає з драйвером і про torch не знає.

    ⚠ Приймач кроку — НЕ код повернення `uv`, а повторна проба: колесо може
    стати без помилки й усе одно не побачити карту.
    """
    py = venv_python(venv)
    if force_tag.startswith("rocm"):
        _ensure_rocm(py, man, uv, force_tag)
        return
    if not force_tag and os.environ.get(gpu.DEVICE_ENV, "").strip().lower() == "rocm":
        if _probe(py, ROCM_WORKS) != "True":
            print("⚠ ROCm не рахує: потрібне сумісне колесо torch; CUDA не доставляю")
        return
    if sys.platform == "darwin":
        # CUDA на macOS немає за побудовою — ні колеса, ні драйвера; питати
        # `nvidia-smi` тут означало б друкувати «карти не видно» на кожному Mac.
        # Колесо torch для Apple Silicon уже несе MPS — доставляти нічого, і
        # пробувати torch тут теж нічого: чи читає карта, скаже `nysh doctor`.
        import platform

        if platform.machine() == "arm64":
            print("✓ macOS (Apple Silicon): колесо torch уже несе MPS — читання піде "
                  "картою чипа, окремого кроку не треба")
        else:
            print(f"✓ macOS: {gpu.CPU_NOTE}")
        return
    if _probe(py, CUDA_WORKS) == "True":
        print("✓ torch уже бачить карту")
        return

    if force_tag:
        tag, what = force_tag, "вибрано вручну"
    else:
        card = gpu.detect_card()
        picked, reason = man.cuda_pick(card.capability if card else "",
                                       card.driver if card else "")
        if not picked:
            # Не помилка. Задача впирається в ядра, не в карту: на CPU все
            # працює, просто повільніше. Неправильне колесо не працювало б
            # узагалі, тому навмання не ставимо — але й не мовчимо про причину.
            print("⚠ " + gpu.explain(card, reason))
            return
        tag, what = picked, card.label() if card else "карта"

    print(f"③ доставляю torch під карту ({what} → {tag})…")
    try:
        _run([uv, "pip", "install", "--python", str(py), "--reinstall",
              *_pinned_torch(py, man), "--index-url", man.cuda_index_url(tag)])
    except subprocess.CalledProcessError:
        # ⚠ Не трасою назовні: набір CUDA-індексів PyTorch зсувається від релізу
        # до релізу, а матриця з версією torch ніяк не звірена — тобто колеса
        # `tag` під ту версію, яку резолвнув `uv`, на індексі може вже не бути.
        # CPU-збірка при цьому лишається робочою, і команда це має сказати.
        print(f"⚠ колесо {tag} не встало з {man.cuda_index_url(tag)} — {gpu.CPU_NOTE}.\n"
              f"  Ймовірно, під цю версію torch колеса {tag} на індексі вже немає: "
              f"спробуйте інший тег через `nysh htr install --cuda …`")
        return
    if _probe(py, CUDA_WORKS) == "True":
        print(f"✓ карта підхопилась ({tag})")
    else:
        print(f"⚠ колесо {tag} стало, але torch усе одно не бачить карту — {gpu.CPU_NOTE}.\n"
              f"  Це вже не детект: пишіть в issue разом із виводом `nysh doctor`")


def write_contract(path: Path, venv: Path, *, model_path: Path | None = None,
                   man: M.Manifest | None = None) -> dict[str, object]:
    """Записати `htr_env.json` — єдине, що пов'язує застосунок із середовищем.

    🔴 Шляхи тут абсолютні за потребою (їх виконує підпроцес), але сам файл
    належить робочому простору, а не пакету: у різних дослідників різні
    середовища, і спільний файл був би брехнею для одного з них.
    """
    man = man or M.active()
    rep = inspect(venv, man)
    payload = {
        "schema": ENV_SCHEMA,
        "python": str(venv_python(venv)),
        "venv": str(venv),
        "kraken": rep.kraken,
        "torch": rep.torch,
        "cuda": rep.cuda,
        "hip": rep.hip,
        "capability": rep.capability,
        "model_path": str(model_path) if model_path else "",
        "engines": [{"id": e.id, "kind": e.kind, "script": e.script,
                     "model_glob": e.model_glob, "model_globs": list(e.globs())}
                    for e in man.engines],
        "patches": [{"id": p.id, "tested_on": p.tested_on} for p in man.patches],
        "missing": list(rep.missing),
        "problems": list(rep.problems),
        "created": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
    return payload


def read_contract(path: Path) -> dict[str, object] | None:
    """Контракт або None. Стара схема — теж None, і це навмисно.

    Мовчки працювати за контрактом іншої версії гірше, ніж чесно сказати
    «перестворіть середовище»: поля могли змінити зміст.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if int(data.get("schema") or 0) == ENV_SCHEMA else None


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="середовище рушіїв читання")
    ap.add_argument("--venv", required=True, help="тека venv рушіїв")
    ap.add_argument("--contract", help=f"куди писати {ENV_FILENAME}")
    ap.add_argument("--check", action="store_true", help="лише огляд, нічого не ставити")
    ap.add_argument("--no-cuda", action="store_true", help="не чіпати torch")
    ap.add_argument("--cuda", default="", metavar="ТЕГ",
                    help="поставити колесо вручну: cu126 або rocmX.Y (Linux, експериментально)")
    a = ap.parse_args(argv)

    venv = Path(a.venv)
    rep = inspect(venv) if a.check else setup(venv, with_cuda=not a.no_cuda,
                                              force_tag=a.cuda)
    print(f"\npython     : {rep.python or '—'}")
    print(f"kraken     : {rep.kraken or '—'}")
    print(f"torch      : {rep.torch or '—'}  cuda={rep.cuda} capability={rep.capability or '—'}")
    if rep.missing:
        print(f"🔴 бракує  : {', '.join(rep.missing)}")
    for p in rep.problems:
        print(f"⚠ {p}")
    if a.contract:
        write_contract(Path(a.contract), venv)
        print(f"✓ контракт : {a.contract}")
    return 0 if rep.ok else 1


if __name__ == "__main__":
    sys.exit(main())
