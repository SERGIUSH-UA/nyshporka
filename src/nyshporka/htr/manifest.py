"""🖋 Маніфест рушіїв читання — читання `engines.yaml`.

Тут лише розбір і питання до маніфесту. Створення середовища — `htr/env.py`,
сам прогін — `htr/runner.py` (той їде під іншим інтерпретатором і не імпортує
нічого з пакета).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

BUILTIN = Path(__file__).resolve().parent / "data" / "engines.yaml"

#: Розширення ваг за рушієм. `.safetensors` — PP-OCRv6 (kraken ≥ 7.1).
#: 🔴 Єдине місце, де перелічено розширення моделей: досі `.pt`/`.mlmodel`
#: стояли копіями в п'яти модулях, і нове розширення там мовчки не бачилось.
MODEL_SUFFIXES_KRAKEN = (".mlmodel", ".safetensors")
MODEL_SUFFIXES_PARSEQ = (".pt", ".ckpt", ".pth")
MODEL_SUFFIXES = MODEL_SUFFIXES_KRAKEN + MODEL_SUFFIXES_PARSEQ

#: Межа між іменем пакета й рештою pip-специфікації.
#: `@` тут перший навмисно: у формі PEP 508 (`strhub @ git+https://…`) ім'я
#: стоїть ЛІВОРУЧ від нього, і різати спершу за версією означало б віддати
#: цілий рядок разом з URL.
_SPEC_BREAK = ("@", "==", ">=", "<=", "~=", "!=", ">", "<", "[", ";")


def _version(text: str) -> tuple[int, ...]:
    """Версія драйвера в порівнюваний вигляд: `"527.41"` → `(527, 41)`.

    ⚠ Не `float`: за ним `527.9` вийшло б СТАРШИМ за `527.41`, і guard відсіяв
    би робочу машину.
    """
    parts = str(text or "").strip().split(".")
    out: list[int] = []
    for p in parts:
        if not p.isdigit():
            break
        out.append(int(p))
    return tuple(out)


def dist_name(spec: str) -> str:
    """Ім'я пакета з pip-специфікації: `kraken==7.1.1` → `kraken`.

    🔴 Різати мусить ОДНА функція. Доти цей вираз стояв копією в
    `env.inspect`, а `env.setup` замість нього шукав ім'я підрядком — і саме
    розбіжність двох способів відповісти на одне питання дала тиху ваду:
    пакет, названий у звіті, не знаходився у власній специфікації.

    ⚠ Для git-специфікації БЕЗ форми PEP 508 (`git+https://…` без `ім'я @`)
    імені в рядку немає взагалі, і функція чесно поверне сам рядок: вигадати
    його нема з чого. Такі записи мають ім'я окремим полем у `vcs_packages`.
    """
    out = str(spec).strip()
    for mark in _SPEC_BREAK:
        out = out.split(mark)[0]
    return out.strip()


_BOUND = re.compile(r"(<=|>=|==|!=|<|>)\s*(\d+(?:\.\d+)*)")


def _release(v: str) -> tuple[int, ...]:
    m = re.match(r"\s*(\d+(?:\.\d+)*)", v.split("+", 1)[0])
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def spec_allows(spec: str, version: str) -> bool | None:
    """Чи лежить версія в межах специфікації: `torchvision<=0.29.1` і `0.29.2` → False.

    Локальна мітка (`+cu126`, `+cpu`) не рахується — як у PEP 440. `None` — меж
    немає або їх не розібрати (`~=`, git, нерозбірна версія): тоді судити не
    беремось, і пакет не вважається застарілим.
    """
    have = _release(version)
    bounds = _BOUND.findall(str(spec)[len(dist_name(spec)):])
    if not have or not bounds:
        return None
    for op, raw in bounds:
        want = tuple(int(x) for x in raw.split("."))
        n = max(len(have), len(want))
        a, b = have + (0,) * (n - len(have)), want + (0,) * (n - len(want))
        ok = {"<=": a <= b, ">=": a >= b, "==": a == b, "!=": a != b,
              "<": a < b, ">": a > b}[op]
        if not ok:
            return False
    return True


@dataclass(frozen=True)
class Engine:
    id: str
    label: str
    kind: str          # kraken | parseq
    script: str        # latin | cyrillic | hebrew (лише явно названою моделлю)
    model_glob: str    # перший із `model_globs` — для контракту й старих читачів
    note: str = ""
    #: Усі шаблони імені. Рушій kraken має два формати ваг (`.mlmodel` і
    #: `.safetensors`), а письмо однакове — тому шаблонів кілька, а не рушіїв.
    model_globs: tuple[str, ...] = ()

    def globs(self) -> tuple[str, ...]:
        return self.model_globs or ((self.model_glob,) if self.model_glob else ())


@dataclass(frozen=True)
class Patch:
    id: str
    module: str
    verify: str
    tested_on: str
    requires_cuda: bool = False
    gain: str = ""


@dataclass(frozen=True)
class BaseModel:
    id: str
    doi: str
    filename: str
    note: str = ""


@dataclass(frozen=True)
class Manifest:
    python: str
    packages: tuple[str, ...]
    vcs_packages: tuple[dict[str, str], ...]
    torch_default: tuple[str, ...]
    cuda_index: str
    cuda_matrix: tuple[dict[str, str], ...]
    engines: tuple[Engine, ...] = ()
    patches: tuple[Patch, ...] = ()
    base_models: tuple[BaseModel, ...] = ()
    #: Intel Mac: звідки брати інтерпретатор і torch, коли PyPI їх не має.
    conda_channel: str = ""
    conda_packages: tuple[str, ...] = ()
    #: Еталонні піни torch (те, що резолвить kraken) — для хмарного боксу.
    torch_reference: tuple[str, ...] = ()

    # ── питання до маніфесту ─────────────────────────────────────────────────
    def engine_for_model(self, filename: str) -> Engine | None:
        """Модель → рушій, за іменем файлу.

        🔴 Розширення каже рушій (`.mlmodel` → kraken, `.pt` → parseq), а
        префікс імені — письмо. Тобто `.mlmodel` буває двох письм, і вибір «за
        розширенням» без префікса поставив би на латинську справу кириличну
        модель. Невідповідність рушія письму дає тихе сміття: текст виходить,
        впевненість не падає, і виглядає це як погана якість сканів.
        """
        from fnmatch import fnmatch

        name = Path(filename).name
        for e in self.engines:
            if any(fnmatch(name, g) for g in e.globs()):
                return e
        return None

    def kind_for_suffix(self, suffix: str) -> str | None:
        """Рушій за самим лише розширенням — коли ім'я нічого не каже."""
        s = suffix.lower()
        if s in MODEL_SUFFIXES_KRAKEN:
            return "kraken"
        if s in MODEL_SUFFIXES_PARSEQ:
            return "parseq"
        return None

    def engines_for_script(self, script: str) -> tuple[Engine, ...]:
        return tuple(e for e in self.engines if e.script == script)

    def cuda_pick(self, capability: str, driver: str = "") -> tuple[str | None, str]:
        """Карта → (тег колеса, причина). Причина потрібна не менше за тег.

        🔴 Тег без причини — це рівно та відмова, яку доводилось пояснювати в
        issue #7: одне «не вийшло» на три різні стани («capability не прочиталась»,
        «карта поза межами», «драйвер застарий»), з яких лише один справді про
        карту. Причини: `ok` · `no_capability` · `out_of_range` · `driver_old:<версія>`.

        Порожній тег означає CPU-збірку, і це не аварія: краще лишити повільне,
        але робоче, ніж поставити колесо, яке не запуститься взагалі.
        """
        try:
            cap = float(capability)
        except (TypeError, ValueError):
            return None, "no_capability"
        have = _version(driver)
        for row in self.cuda_matrix:
            lo, hi = float(row["min_capability"]), float(row["max_capability"])
            if not lo <= cap <= hi:
                continue
            need_s = str(row.get("min_driver") or "")
            need = _version(need_s)
            # ⚠ Драйвер перевіряється, лише коли ВІДОМИЙ. Невідомий — не привід
            # відмовляти: колесо або поїде, або скаже про це своєю помилкою.
            if need and have and have < need:
                return None, f"driver_old:{need_s}"
            return str(row["tag"]), "ok"
        return None, "out_of_range"

    def rent_floor(self) -> float | None:
        """Найстаріша карта, яку варто ОРЕНДУВАТИ під читання.

        Рядки з `rent: "no"` (Maxwell, Pascal) читають на власній карті, але
        на ринку така машина повільніша за дешевшу новішу.
        """
        floors = [float(r["min_capability"]) for r in self.cuda_matrix
                  if str(r.get("rent", "")).lower() != "no"]
        return min(floors) if floors else None

    def cuda_tag(self, capability: str) -> str | None:
        """Compute capability картки → тег колеса torch (`cu126`), без причини."""
        return self.cuda_pick(capability)[0]

    def cuda_index_url(self, tag: str) -> str:
        return self.cuda_index.format(tag=tag)

    def pip_specs(self) -> list[str]:
        """Усе, що ставиться в середовище, крім torch.

        Плаский перелік — для того, хто ставить УСЕ підряд і не вибирає
        (`cloud.run`). Тому, хто вибирає, потрібен `install_specs()`: тут
        зв'язок «ім'я ↔ специфікація» втрачено за побудовою.
        """
        return [*self.packages, *(v["spec"] for v in self.vcs_packages)]

    def install_specs(self) -> dict[str, str]:
        """Ім'я, яким пакет названо у звіті → чим саме його ставити.

        🔴 Існує тому, що відновлювати цей зв'язок здогадом НЕ МОЖНА, а саме це
        й робив `env.setup`: він шукав ім'я пакета підрядком у pip-специфікації.
        Для PyPI-рядків збігалося випадково (`kraken` ⊂ `kraken==7.0.2`), а для
        git-залежності специфікація — URL, у якому імені пакета немає взагалі:
        `strhub` проти `git+https://github.com/baudm/parseq.git`. Наслідок був
        мовчазний — PARSeq випадав зі списку встановлення, `pip` виходив з нуля,
        і `doctor` слав по колу назад у ту саму команду.

        ⚠ Ключі двох половин живуть у РІЗНИХ просторах імен, і це не деталь:
        для `packages` ключ — ім'я дистрибутиву (ним питають
        `importlib.metadata`), для `vcs_packages` — ім'я імпорту (ним питають
        сам `import`). Обидва мусять збігатися з тим, що `env.inspect` кладе в
        `missing`, інакше вибір знову промахнеться.
        """
        out = {dist_name(spec): spec for spec in self.packages}
        out.update({v["name"]: v["spec"] for v in self.vcs_packages})
        return out


def _engine(e: dict[str, Any]) -> Engine:
    raw_glob = e.get("model_glob") or ""
    globs = tuple(str(g) for g in raw_glob) if isinstance(raw_glob, list) else (
        (str(raw_glob),) if raw_glob else ())
    return Engine(id=str(e.get("id") or ""), label=str(e.get("label") or ""),
                  kind=str(e.get("kind") or ""), script=str(e.get("script") or ""),
                  model_glob=globs[0] if globs else "", note=str(e.get("note") or ""),
                  model_globs=globs)


def _build(raw: dict[str, Any]) -> Manifest:
    rt = raw.get("runtime") or {}
    torch = rt.get("torch") or {}
    conda = torch.get("conda") or {}
    return Manifest(
        conda_channel=str(conda.get("channel") or ""),
        conda_packages=tuple(str(p) for p in (conda.get("packages") or [])),
        python=str(rt.get("python") or "3.11"),
        packages=tuple(str(p) for p in (rt.get("packages") or [])),
        vcs_packages=tuple({"name": str(v.get("name") or ""),
                            "spec": str(v.get("spec") or ""),
                            "note": str(v.get("note") or ""),
                            # модуль, наявність якого доводить, що пакет цілий;
                            # порожньо — саме ім'я пакета
                            "probe": str(v.get("probe") or "")}
                           for v in (rt.get("vcs_packages") or [])),
        torch_default=tuple(str(p) for p in (torch.get("default") or [])),
        torch_reference=tuple(str(p) for p in (torch.get("reference") or [])),
        cuda_index=str(torch.get("cuda_index") or ""),
        cuda_matrix=tuple({str(k): str(v) for k, v in (row or {}).items()}
                          for row in (torch.get("cuda_matrix") or [])),
        engines=tuple(_engine(e) for e in (raw.get("engines") or [])),
        patches=tuple(Patch(
            id=str(p.get("id") or ""), module=str(p.get("module") or ""),
            verify=str(p.get("verify") or ""), tested_on=str(p.get("tested_on") or ""),
            requires_cuda=bool(p.get("requires_cuda")), gain=str(p.get("gain") or ""))
            for p in (raw.get("patches") or [])),
        base_models=tuple(BaseModel(
            id=str(b.get("id") or ""), doi=str(b.get("doi") or ""),
            filename=str(b.get("filename") or ""), note=str(b.get("note") or ""))
            for b in (raw.get("base_models") or [])),
    )


def load(path: Path | None = None) -> Manifest:
    src = path or BUILTIN
    return _build(yaml.safe_load(src.read_text(encoding="utf-8")) or {})


@lru_cache(maxsize=1)
def active() -> Manifest:
    return load()
