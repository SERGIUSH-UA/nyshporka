"""🧭 Міграція агента: коли пакет міняє парадигму, застаріває не код, а знання.

Оновлення пакета дотягується до коду й до встановлених скілів (`skills sync`),
але не до того, що агент уже ЗНАЄ: його пам'яті, нотаток, CLAUDE.md проєкту,
правлених руками скілів, конфігу MCP. Там теза «канону в пакеті немає» живе й
після того, як канон з'явився, — і агент чесно діє за нею.

Тому на кожну версію, що міняє поведінку агента, є файл міграції
`migrate/data/<версія>.md`:

* **застарілі тези** — регекси, за якими їх видно в тексті, і що правда тепер;
  `nysh migrate --scan` шукає їх у пам'яті агента й нотатках;
* **кроки** в просторі й на машині — кожен із живою перевіркою (не «позначено
  виконаним», а «зараз зелене»);
* **що вирішує людина.**

Пройдену міграцію запам'ятовує МАШИНА для кожного простору (стан користувача,
поле `agent_migrations`), а не сам простір: частина кроків — про цю машину
(конфіг агента, скіли, пам'ять), і копія простору на новій машині мусить
нагадати про них знову. Поки не позначено, нагадують `workspace.info`,
дашборд і кожна команда `nysh`. Новий простір позначається пройденим одразу:
переходити йому нема з чого.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import frontmatter

DATA = Path(__file__).resolve().parent / "data"
#: Поле стану користувача: {шлях простору: {"done": [...], "history": [...]}}.
STATE_KEY = "agent_migrations"
#: Вимикач нагадування в CLI — для тестів і скриптів, що розбирають вивід.
ENV_NO_NAG = "NYSHPORKA_NO_MIGRATION_NAG"
#: Файли, довші за це, на застарілі тези не скануються: пам'ять і нотатки —
#: кілобайти, а мегабайти — це дані, не знання агента.
MAX_SCAN_BYTES = 2 * 1024 * 1024


@dataclass(frozen=True)
class Stale:
    id: str
    pattern: re.Pattern[str]
    now: str


@dataclass(frozen=True)
class Step:
    id: str
    do: str
    check: str = ""
    human: bool = False


@dataclass
class Migration:
    version: str
    title: str
    body: str
    stale: list[Stale] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)

    @property
    def key(self) -> tuple[int, ...]:
        return version_key(self.version)


def version_key(v: str) -> tuple[int, ...]:
    """`0.19` і `0.19.0` — одна версія; хвости на кшталт `rc1` ігноруються."""
    parts = [int(m) for m in re.findall(r"\d+", v.split("+")[0])[:3]]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


#: Умова «з початку слова» всередині кожної умови рядка `(?=.*…)`.
_WORD_START_IN_LOOKAHEAD = r"(?=.*(?<!\w)"


def _compile_stale(pattern: str) -> re.Pattern[str]:
    r"""Шаблон тези: кожна умова `(?=.*…)` ловить лише з початку слова.

    🔴 Шаблони пишуться коренями (`руш\w*`, `образ\w*`, `пул\w*`), і без межі
    корінь ловився всередині чужого слова: «порушити», «зображення»,
    «популярний» (лист 20.10.2026 — «застарілі тези» в рядках, що до них не
    стосуються). Межу головного збігу перевіряє `scan`; умови рядка
    перевірити ззовні не можна, тож межа дописується в них тут.
    """
    return re.compile(pattern.replace("(?=.*", _WORD_START_IN_LOOKAHEAD), re.IGNORECASE)


def load_all() -> list[Migration]:
    out: list[Migration] = []
    for path in sorted(DATA.glob("*.md")):
        post = frontmatter.load(str(path))
        meta: dict[str, Any] = dict(post.metadata)
        out.append(Migration(
            version=str(meta["version"]),
            title=str(meta.get("title") or ""),
            body=post.content.strip(),
            stale=[Stale(id=s["id"], pattern=_compile_stale(s["pattern"]),
                         now=s["now"]) for s in meta.get("stale") or []],
            steps=[Step(id=s["id"], do=s["do"], check=s.get("check", ""),
                        human=bool(s.get("human"))) for s in meta.get("steps") or []],
        ))
    return sorted(out, key=lambda m: m.key)


def get(version: str) -> Migration | None:
    want = version_key(version)
    return next((m for m in load_all() if m.key == want), None)


# ── запис про пройдене ───────────────────────────────────────────────────────
def _key(root: Path) -> str:
    return str(root.resolve())


def record(root: Path) -> dict[str, Any]:
    from nyshporka.core.workspace import state_all

    all_ = state_all().get(STATE_KEY)
    got = all_.get(_key(root)) if isinstance(all_, dict) else None
    return got if isinstance(got, dict) else {"done": [], "history": []}


def mark_done(root: Path, versions: Iterable[str], *, how: str = "agent") -> list[str]:
    from nyshporka.core.workspace import state_all, state_set

    data = record(root)
    done = {version_key(v) for v in data.get("done") or []}
    added = []
    for v in versions:
        if version_key(v) not in done:
            data.setdefault("done", []).append(v)
            data.setdefault("history", []).append(
                {"version": v, "at": datetime.now(UTC).isoformat(timespec="seconds"),
                 "how": how})
            done.add(version_key(v))
            added.append(v)
    if added:
        all_ = state_all().get(STATE_KEY)
        all_ = dict(all_) if isinstance(all_, dict) else {}
        all_[_key(root)] = data
        state_set(**{STATE_KEY: all_})
    return added


def reopen(root: Path, version: str, *, why: str) -> bool:
    """Зняти позначку «пройдено» з міграції — помічник пройде її ще раз.

    Для того, що людина зробила без помічника, хоча після цього лишається крок
    саме для нього: рід перенесено в проєкт кнопкою консолі, а пам'ять і
    інструкції помічника ще не розкладено (крок `adopt-after` міграції 0.37).
    `True` — позначку знято; не було її — `False`.
    """
    from nyshporka.core.workspace import state_all, state_set

    data = record(root)
    left = [v for v in data.get("done") or [] if version_key(v) != version_key(version)]
    if len(left) == len(data.get("done") or []):
        return False
    data["done"] = left
    data.setdefault("history", []).append(
        {"version": version, "at": datetime.now(UTC).isoformat(timespec="seconds"),
         "how": "reopened", "why": why})
    all_ = state_all().get(STATE_KEY)
    all_ = dict(all_) if isinstance(all_, dict) else {}
    all_[_key(root)] = data
    state_set(**{STATE_KEY: all_})
    return True


def pending(root: Path, current: str) -> list[Migration]:
    """Міграції не новіші за пакет, яких цей простір ще не пройшов."""
    done = {version_key(v) for v in record(root).get("done") or []}
    top = version_key(current)
    return [m for m in load_all() if m.key <= top and m.key not in done]


def nag(env: Any, root: Path) -> None:
    """Нагадати в конверті, якщо простір не пройшов міграцію агента.

    Одне попередження й одна порада — у тих відповідях, з яких агент починає
    сесію (`workspace.info`, дашборд). Мовчить, коли все пройдено.
    """
    from nyshporka import __version__

    try:
        todo = pending(root, __version__)
    except Exception:
        return
    if todo:
        last = todo[-1].version
        env.warn("agent_migration",
                 f"пакет оновлено до {__version__}, а простір не пройшов міграцію агента "
                 f"({', '.join(m.version for m in todo)}): частина того, що ти знаєш про "
                 f"Нишпорку, могла застаріти — `nysh migrate`", "agent")
        env.suggest("migrate.status", f"що змінилось у {last} і що зробити", "agent")


def stamp_new(root: Path, current: str) -> None:
    """Новий простір: переходити йому нема з чого — усе до поточної версії пройдено."""
    top = version_key(current)
    mark_done(root, [m.version for m in load_all() if m.key <= top], how="new-workspace")


# ── живі перевірки кроків ────────────────────────────────────────────────────
@dataclass
class CheckResult:
    state: str          # ok · todo · n/a
    detail: str = ""

    def as_dict(self) -> dict[str, str]:
        return {"state": self.state, "detail": self.detail}


def _mcp_config(root: Path) -> CheckResult:
    """Чи прописаний ще десь сервер Нишпорки (після 0.19 він не підніметься)."""
    found: list[str] = []
    for cfg in dict.fromkeys([Path.cwd() / ".mcp.json", root / ".mcp.json",
                              Path.home() / ".claude.json"]):
        try:
            data = json.loads(cfg.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        blocks = [data.get("mcpServers") or {}]
        blocks += [(p or {}).get("mcpServers") or {}
                   for p in (data.get("projects") or {}).values() if isinstance(p, dict)]
        for block in blocks:
            for name, spec in block.items():
                blob = json.dumps(spec, ensure_ascii=False)
                if name == "nyshporka" or ("nysh" in blob and "mcp" in blob):
                    found.append(f"{cfg}: {name}")
    if found:
        return CheckResult("todo", "сервер ще прописаний: " + "; ".join(dict.fromkeys(found)))
    return CheckResult("ok", "сервера Нишпорки в конфігах агента немає")


def _skills_current(root: Path) -> CheckResult:
    from nyshporka import __version__
    from nyshporka import skills as S

    places = S.installed()
    if not places:
        return CheckResult("todo", "скіли пакета ніде не встановлені: nysh skills install --user")
    have = {s.name for s in S.available()}
    problems = []
    for dest, ver in places:
        if version_key(ver) < version_key(__version__):
            problems.append(f"{dest}: скіли з {ver}")
        ledger = S._ledger(dest)
        gone = sorted({rel.split("/", 1)[0] for rel in ledger} - have)
        if gone:
            problems.append(f"{dest}: зняті з пакета {gone}")
    if problems:
        return CheckResult("todo", "; ".join(problems))
    return CheckResult("ok", ", ".join(str(d) for d, _ in places))


_NO_PROJECT = ("канон живе в проєктах, а відкрито Майстерню без проєкту — "
               "nysh --project <ім'я> migrate")


def _canon_root(root: Path) -> Path | None:
    """Де шукати канон для перевірки: корінь відкритого проєкту.

    Міграція — справа Майстерні (`workspace().hub`: позначка `done`, стор, моделі,
    скіли), а канон — проєкту. Доти обидві перевірки канону дивились у
    `хаб/data/canonical`: у Майстерні з окремими проєктами там канону немає, і
    крок казав «канону ще немає» людині, у якої він є. `None` — Майстерня без
    проєкту: канону тут не буває.
    """
    try:
        from nyshporka.core.workspace import workspace

        ws = workspace()
    except Exception:
        return root
    try:
        same = ws.hub.resolve() == root.resolve()
    except OSError:
        same = False
    if not same:
        return root
    if ws.hub_only and ws.project is None:
        return None
    return ws.root


def _canon_present(root: Path) -> CheckResult:
    base = _canon_root(root)
    if base is None:
        return CheckResult("n/a", _NO_PROJECT)
    persons = base / "data" / "canonical" / "persons"
    n = len(list(persons.glob("*.md"))) if persons.is_dir() else 0
    if n:
        return CheckResult("ok", f"карток осіб: {n}")
    return CheckResult("todo", "канону ще немає — засівати з людиною")


def _hypotheses_linked(root: Path) -> CheckResult:
    """З 0.29.0 факт `disputed` без картки гіпотези — помилка канону."""
    base = _canon_root(root)
    if base is None:
        return CheckResult("n/a", _NO_PROJECT)
    if not (base / "data" / "canonical").is_dir():
        return CheckResult("n/a", "канону ще немає")
    from nyshporka.canon.check import check

    rep = check(base)
    bad = [i for i in rep.issues if i.code == "disputed_unlinked"]
    if bad:
        return CheckResult("todo", f"спірних фактів без гіпотези: {len(bad)} — завести "
                                   f"картки H… (скіл keep-canon, крок 2½)")
    return CheckResult("ok", f"гіпотез: {len(rep.canon.hypotheses)}, спірні факти прив'язані")


def _legacy_root(root: Path) -> CheckResult:
    """Рід у корені Майстерні (простір старого типу) — чи час переїжджати."""
    from nyshporka.core import projects as P
    from nyshporka.core import workspace as W

    cfg = W._read_marker(root / W.MARKER)
    if W.read_project_table(root) is not None or cfg.get("hub_only"):
        return CheckResult("n/a", "простір уже нового типу")
    persons = W.Workspace(root=root).canonical / "persons"
    if not persons.is_dir() or not any(persons.glob("*.md")):
        return CheckResult("n/a", "канону в корені немає — переїжджати нічому")
    others = [p.id for p in P.list_projects(root) if p.id != "."]
    if others:
        return CheckResult("todo", f"рід у корені, а поруч уже проєкти ({', '.join(others)}): "
                                   "nysh project adopt <ім'я> — план людині, тоді --apply")
    # Перенос обов'язковий і для одного роду (рішення дослідника 23.10.2026).
    return CheckResult("todo", "рід у корені — перенести в проєкт: nysh project adopt <ім'я> "
                               "(план людині, тоді --apply) або людина сама — Огляд → "
                               "«Перенести рід у проєкт»")


def _git_ready(root: Path) -> CheckResult:
    """Чи веде простір історію в git (канон можна повернути, хук канону діє)."""
    from nyshporka.core import vcs as V
    from nyshporka.core import workspace as W

    hub = W._hub_above(root) if W.read_project_table(root) is not None else root
    if not V.git_available():
        return CheckResult("n/a", "git не встановлено — історії канону немає; поставте git "
                                  "(як радить інструкція порталу) і `nysh history setup`")
    if V.repo_top(hub) is None:
        return CheckResult("todo", "git є, а простір не в репозиторії — `nysh history setup` "
                                   "заведе локальну історію (без GitHub)")
    auto = "автозбереження так" if V.auto_enabled(hub) else "коміти ведете ви"
    return CheckResult("ok", f"простір у git · {auto}")


def _hook_installed(root: Path) -> CheckResult:
    import subprocess

    from nyshporka.canon.hook import hooks_dir

    # Проєкт-підтека своєї `.git` не має — питаємо git, а не теку.
    try:
        hook = hooks_dir(root) / "pre-commit"
    except (subprocess.CalledProcessError, FileNotFoundError):
        return CheckResult("n/a", "простір не є git-репозиторієм або git недоступний")
    try:
        text = hook.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return CheckResult("todo", "pre-commit не стоїть: nysh canon hook --install")
    if "nyshporka canon precommit" in text:
        return CheckResult("ok", str(hook))
    return CheckResult("todo", f"{hook} є, але без перевірки канону")


def _stale_scan(root: Path) -> CheckResult:
    hits = scan(default_scan_paths(root), load_all())
    if hits:
        files = sorted({h.path for h in hits})
        return CheckResult("todo", f"застарілих тез: {len(hits)} у {len(files)} файлах "
                                   f"(nysh migrate --scan)")
    return CheckResult("ok", "у пам'яті й нотатках застарілих тез не знайдено")


def _keys_current(root: Path) -> CheckResult:
    """Чи простір переїхав на ключі справ з описом (`nysh cases rekey --apply`)."""
    import tomllib

    from nyshporka.core.casekey import KEYS_VERSION

    marker = root / "nyshporka.toml"
    try:
        with marker.open("rb") as fh:
            got = int(((tomllib.load(fh) or {}).get("workspace") or {}).get("keys") or 1)
    except (OSError, ValueError, tomllib.TOMLDecodeError):
        got = 1
    if got >= KEYS_VERSION:
        return CheckResult("ok", f"ключі справ версії {got}")
    return CheckResult("todo", "облік ще під старими ключами: nysh cases rekey, "
                               "потім nysh cases rekey --apply")


def _engines_current(root: Path) -> CheckResult:
    """Чи середовище рушіїв простору стоїть на піні маніфесту (kraken тощо)."""
    from nyshporka.htr import env as E
    from nyshporka.setup.doctor import engine_venv_in

    venv = engine_venv_in(root)
    if not E.venv_python(venv).is_file():
        return CheckResult("n/a", "середовища рушіїв у цьому просторі немає")
    rep = E.inspect(venv)
    if rep.stale or rep.missing:
        what = ", ".join([*rep.stale, *rep.missing])
        return CheckResult("todo", f"застаріло або бракує: {what} (kraken {rep.kraken or '?'}) "
                                   f"— nysh htr install оновить на місці")
    return CheckResult("ok", f"kraken {rep.kraken} · torch {rep.torch or '?'}")


def _models_current(root: Path) -> CheckResult:
    """Чи завантажені всі бойові паки ваг (замінені — не рахуються)."""
    from nyshporka.setup import packs

    need = packs.missing("model")
    if need:
        return CheckResult("todo", "бракує ваг: " + ", ".join(p.id for p in need)
                                   + " — nysh models get")
    return CheckResult("ok", "бойові ваги на місці")


#: Реєстр прогонів gpurunner, від якого наглядач уже хвилинами вибирає машину (21.11.2026: 1.9 ГБ).
CLOUD_REGISTRY_FAT_MB = 300


def _cloud_registry_slim(root: Path) -> CheckResult:
    """Реєстр прогонів плагіна оренди не роздутий посиланнями R2 (з 0.49.0; стискає gpuhire ≥ 0.12.0).

    Лише читає: стискає сам плагін при першому відкритті бази новою версією.
    """
    import sqlite3

    try:
        # плагін оренди — необов'язковий і без типів: імпорт за іменем, щоб mypy не залежав від того,
        # чи стоїть він у цьому середовищі
        import importlib

        manifest = importlib.import_module("gpurunner.core.manifest")
    except Exception:
        return CheckResult("n/a", "плагін оренди (gpuhire) не встановлено")
    path = manifest.db_path()
    if not path.exists():
        return CheckResult("n/a", "хмарних прогонів на цій машині не було")
    mb = path.stat().st_size / 1e6
    try:
        with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
    except sqlite3.Error as e:
        return CheckResult("todo", f"реєстр прогонів не прочитати ({e})")
    if version < 1:
        return CheckResult("todo", f"реєстр прогонів {mb:.0f} МБ, стара схема — оновити плагін: "
                                   "`nysh update` (тягне gpuhire ≥ 0.12.0); стиснеться сам при першому хмарному запуску")
    if mb > CLOUD_REGISTRY_FAT_MB:
        return CheckResult("todo", f"реєстр прогонів стиснуто, але файл ще {mb:.0f} МБ — повернути місце: "
                                   "`python -c \"from gpurunner.core import manifest; manifest.compact()\"`")
    return CheckResult("ok", f"реєстр прогонів {mb:.0f} МБ, без посилань R2")


def _owners_health() -> dict[str, Any] | None:
    """Стан обліку власників кадрів без обходу диска (`verify=False`); `None` — прогонів плівок немає."""
    from nyshporka.cases import owners as OW

    h = OW.health(verify=False)
    if not int(h.get("film_runs") or 0) and not int(h.get("joined_case_runs") or 0):
        return None
    return h


def _store_owners_fresh(root: Path) -> CheckResult:
    """Стор пошуку переписано за обліком власників кадрів (з 0.53.0): `o_stale` = 0."""
    h = _owners_health()
    if h is None:
        return CheckResult("ok", "прогонів плівок немає — переписувати нічого")
    n = int(h.get("o_stale") or 0)
    if n:
        ex = ", ".join(str(x) for x in (h.get("o_stale_examples") or [])[:3])
        return CheckResult("todo", f"прогонів плівок зі старим текстом у сторі: {n} ({ex}) — nysh text index")
    return CheckResult("ok", "стор пошуку відповідає обліку власників")


def _owners_transition(root: Path) -> CheckResult:
    """Перехід обліку власників (з 0.53.0): аудит був, старих позначок `superseded` на плівках немає."""
    h = _owners_health()
    if h is None:
        return CheckResult("ok", "прогонів плівок немає — переходу не треба")
    legacy = int(h.get("legacy_superseded") or 0)
    if h.get("audit") == "none":
        return CheckResult("todo", "аудиту власників ще не було — nysh cases owners --audit")
    if legacy:
        return CheckResult("todo", f"прогонів плівок зі старою позначкою superseded: {legacy} — "
                                   "nysh cases owners --sync --all --dry-run, далі без --dry-run")
    held = int(h.get("legacy_held") or 0)
    if held:
        return CheckResult("ok", f"аудит є; superseded утримано свідомо на {held} прогонах "
                                 "(зняття дало б дубль у пошуку)")
    return CheckResult("ok", "аудит є, старих позначок superseded немає")


def _skill_guard(root: Path) -> CheckResult:
    """Запобіжник скілів: поставлено й живе, або людина відмовилась (з 0.30.1).

    Читає контрольний файл `nysh skills hook`, а не конфіг навмання: «не
    стоїть» без запису означає «ще не питали», а не «не треба».
    """
    from nyshporka.skills import hook as H

    state, detail = H.verdict()
    return CheckResult(state, detail)


#: Домени довідників, яких бракувало опублікованому каталогу до 0.36.0: без них
#: `nysh church`, `geog near`, РК-парафії й гродські книги відмовляють.
#: З 0.45.0 — ще й газетири старих карт (`maps`): без них `nysh map` відмовляє.
CATALOG_DOMAINS = ("churches", "places", "rkparishes", "courtbooks", "maps")


def _catalog_current(root: Path) -> CheckResult:
    """Чи стоять на машині всі паки довідників, які везе каталог (з 0.36.0)."""
    from nyshporka.catalog import store as S

    have = {p.domain for p in S.installed() if p.ok}
    need = [d for d in CATALOG_DOMAINS if d not in have]
    if need:
        return CheckResult("todo", "бракує паків: " + ", ".join(need) + " — " + S.install_hint())
    return CheckResult("ok", "довідники на місці: " + ", ".join(CATALOG_DOMAINS))


CHECKS: dict[str, Callable[[Path], CheckResult]] = {
    "legacy_root": _legacy_root,
    "catalog_current": _catalog_current,
    "mcp_config": _mcp_config,
    "skills_current": _skills_current,
    "canon_present": _canon_present,
    "hook_installed": _hook_installed,
    "git_ready": _git_ready,
    "hypotheses_linked": _hypotheses_linked,
    "stale_scan": _stale_scan,
    "keys_current": _keys_current,
    "engines_current": _engines_current,
    "models_current": _models_current,
    "skill_guard": _skill_guard,
    "cloud_registry_slim": _cloud_registry_slim,
    "store_owners_fresh": _store_owners_fresh,
    "owners_transition": _owners_transition,
}


def check_runner(root: Path) -> Callable[[str], CheckResult]:
    """Перевірки кроків на один показ: кожна — раз, хоч би скільки кроків її називали.

    🔴 Ту саму перевірку (`stale_scan`) називають кроки трьох десятків
    міграцій, і кожен крок заново читав усі міграції й сканував ті самі
    тексти: `migrate --done` у порожньому просторі — 11,7 с (замір 19.10.2026).
    Простір за час одного показу не міняється, тож і відповідь та сама.
    """
    seen: dict[str, CheckResult] = {}

    def run(name: str) -> CheckResult:
        if name not in seen:
            seen[name] = run_check(name, root)
        return seen[name]

    return run


def run_check(name: str, root: Path) -> CheckResult:
    fn = CHECKS.get(name)
    if fn is None:
        return CheckResult("n/a", "перевірки немає — лише рішення людини")
    try:
        return fn(root)
    except Exception as exc:  # перевірка не має валити статус міграції
        return CheckResult("todo", f"перевірка не вдалась: {type(exc).__name__}: {exc}")


# ── застарілі тези в тексті ──────────────────────────────────────────────────
@dataclass(frozen=True)
class Hit:
    path: str
    line: int
    stale: str
    text: str
    now: str
    version: str

    def as_dict(self) -> dict[str, Any]:
        return {"path": self.path, "line": self.line, "stale": self.stale,
                "text": self.text, "now": self.now, "version": self.version}


def default_scan_paths(root: Path) -> list[Path]:
    """Де живе знання агента: пам'ять цього проєкту, CLAUDE.md/AGENTS.md,
    правлені руками скіли.

    Скіли, покладені пакетом і не правлені, не скануються: їх оновлює
    `nysh skills install`, і застаріле в них лікується оновленням, а не рукою.
    """
    home = Path.home() / ".claude"
    out: list[Path] = []
    # Пам'ять лише ЦЬОГО проєкту: теки Claude Code названі шляхом проєкту, де
    # кожен не-латинський знак став «-». Чужі проєкти — не наша справа.
    for base in dict.fromkeys([Path.cwd(), root]):
        slug = re.sub(r"[^A-Za-z0-9]", "-", str(base.resolve()))
        out.append(home / "projects" / slug / "memory")
    for base in dict.fromkeys([Path.cwd(), root]):
        out += [base / "CLAUDE.md", base / "AGENTS.md", base / ".claude" / "CLAUDE.md"]
    out.append(home / "CLAUDE.md")
    out += _hand_edited_skills(home / "skills")
    out += _hand_edited_skills(root / ".claude" / "skills")
    # Теки Codex (з 14.10.2026 `nysh skills install` кладе й туди).
    out += _hand_edited_skills(Path.home() / ".agents" / "skills")
    out += _hand_edited_skills(root / ".agents" / "skills")
    return [p for p in dict.fromkeys(out) if p.exists()]


def _hand_edited_skills(dest: Path) -> list[Path]:
    from nyshporka import skills as S

    if not dest.is_dir():
        return []
    ledger = S._ledger(dest)
    out = []
    for f in sorted(dest.rglob("*.md")):
        rel = f.relative_to(dest).as_posix()
        if rel in ledger and S.sha256(f) == ledger[rel]:
            continue          # поклав пакет і ніхто не правив — лікується оновленням
        out.append(f)
    return out


def _files(paths: Iterable[Path]) -> Iterable[Path]:
    for p in paths:
        if p.is_file():
            yield p
        elif p.is_dir():
            yield from sorted(x for x in p.rglob("*.md") if x.is_file())


#: Пари лапок, у яких теза ЦИТУЄТЬСЯ, а не стверджується.
#: ASCII-лапки й бектики — ні: непарна `"` глушила б решту рядка, а в
#: бектиках у нотатках стоїть команда, яку агент ВИКОНУЄ, тобто теза.
_QUOTES = (("«", "»"), ("“", "”"))


def _quoted(line: str, pos: int) -> bool:
    """Чи стоїть збіг усередині лапок.

    🪤 Нотатка, що попереджає «не повторювати тезу «канону в пакеті немає»»,
    містить ту саму тезу дослівно. Цитата — не твердження: інакше скан
    вимагав би прибрати саме ті рядки, які застерігають від помилки.
    """
    for opening, closing in _QUOTES:
        depth = 0
        for ch in line[:pos]:
            if opening == closing:
                if ch == opening:
                    depth ^= 1
            elif ch == opening:
                depth += 1
            elif ch == closing and depth:
                depth -= 1
        if depth:
            return True
    return False


def scan(paths: Iterable[Path], migrations: Iterable[Migration]) -> list[Hit]:
    """Застарілі тези у файлах.

    🔴 Теза з тим самим `id` у пізнішій міграції заміняє ранішу. Міграцію
    випущеної версії правити не можна (простір, що її пройшов, правки не
    побачить), а хибний шаблон у ній ловив би чинні рядки щоразу — тож
    виправлення живе в міграції наступної версії під тим самим `id`.
    """
    latest: dict[str, tuple[str, Stale]] = {}
    for m in sorted(migrations, key=lambda m: m.key):
        for s in m.stale:
            latest[s.id] = (m.version, s)
    rules = list(latest.values())
    hits: list[Hit] = []
    for f in dict.fromkeys(_files(paths)):
        try:
            if f.stat().st_size > MAX_SCAN_BYTES:
                continue
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for no, line in enumerate(text.splitlines(), 1):
            # Речення — раз на рядок, а не на кожне з сотень правил.
            sentences = _sentences(line)
            for version, rule in rules:
                if any(_claims(sentence, rule.pattern) for sentence in sentences):
                    hits.append(Hit(path=str(f), line=no, stale=rule.id,
                                    text=line.strip()[:200], now=rule.now, version=version))
    return hits


#: Кінець речення: розділовий знак і пробіл; між ними може стояти закриття
#: виділення чи лапки («…посвяти.** У…»). Крапка без пробілу («ф.315»,
#: `text_store.sqlite`) речення не кінчає.
_SENTENCE_END = re.compile(r"(?<=[.!?;])[*_»”\")\]]*\s+")


def _sentences(line: str) -> list[str]:
    """Рядок → речення. Теза — речення, а не рядок.

    🔴 Рядок пам'яті буває абзацом на пів екрана, і правило «у рядку є і A, і
    B» (`^(?=.*A)(?=.*B)`) спрацьовувало на A з першого речення й B з
    п'ятого, які між собою не пов'язані.
    """
    return [s for s in _SENTENCE_END.split(line) if s.strip()]


def _wordish(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def _claims(sentence: str, pattern: re.Pattern[str]) -> bool:
    """Чи речення стверджує тезу: збіг з початку слова й не в лапках."""
    for m in pattern.finditer(sentence):
        start = m.start()
        if start and _wordish(sentence[start - 1]) and _wordish(sentence[start]):
            continue
        if not _quoted(sentence, start):
            return True
    return False
