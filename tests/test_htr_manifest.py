"""🖋 Маніфест рушіїв, середовище й ізоляція від пакета.

Головне тут — не «читається YAML», а три речі, кожна з яких коштувала часу:
рушій має відповідати письму, а не лише розширенню; середовище має ставити те,
без чого рушій не запуститься; і код, який їде під чужим інтерпретатором, не
сміє імпортувати пакет.
"""
from __future__ import annotations

import ast
import os
from pathlib import Path

import pytest

from nyshporka.htr import env
from nyshporka.htr import manifest as M

PATCHES_DIR = Path(env.__file__).resolve().parent / "patches"


@pytest.fixture(scope="module")
def man() -> M.Manifest:
    return M.load()


# ── маніфест ─────────────────────────────────────────────────────────────────
def test_engines_with_distinct_roles(man):
    ids = {e.id for e in man.engines}
    assert ids == {"skryba", "pysar", "diak", "melamed"}
    kinds = {e.id: e.kind for e in man.engines}
    scripts = {e.id: e.script for e in man.engines}
    assert kinds == {"skryba": "kraken", "pysar": "parseq", "diak": "kraken", "melamed": "kraken"}
    assert scripts == {"skryba": "latin", "pysar": "cyrillic", "diak": "cyrillic", "melamed": "hebrew"}


def test_same_suffix_can_mean_two_scripts(man):
    """🔴 `.mlmodel` буває латинкою і кирилицею.

    Тому вибір рушія за самим лише розширенням поставив би на латинську справу
    кириличну модель. Помилка не падає й не просаджує впевненість — текст
    виходить сміттям, схожим на погані скани.
    """
    by_suffix = [e for e in man.engines if any(g.endswith(".mlmodel") for g in e.globs())]
    assert {e.script for e in by_suffix} == {"latin", "cyrillic"}


@pytest.mark.parametrize("filename, engine_id", [
    ("skryba_f792_v6.mlmodel", "skryba"),
    ("skryba_pp_v3.safetensors", "skryba"),
    ("pysar_cyr_v17.pt", "pysar"),
    ("diak_cyr_v4.mlmodel", "diak"),
    ("diak_cyr_v6.safetensors", "diak"),
    ("logofet_ro_v2.safetensors", "diak"),
    ("regent_v1.safetensors", "diak"),
    ("melamed_v1.safetensors", "melamed"),
])
def test_model_name_resolves_to_engine(man, filename, engine_id):
    e = man.engine_for_model(filename)
    assert e is not None and e.id == engine_id


def test_unknown_model_name_is_silent_not_guessed(man):
    """Невідоме ім'я краще лишити без рушія, ніж вгадати письмо."""
    assert man.engine_for_model("something_else.mlmodel") is None
    # але розширення саме по собі рушій називає — це інше питання
    assert man.kind_for_suffix(".mlmodel") == "kraken"
    assert man.kind_for_suffix(".safetensors") == "kraken"
    assert man.kind_for_suffix(".pt") == "parseq"
    assert man.kind_for_suffix(".bin") is None
    # але `.safetensors` без відомого префікса письма не називає
    assert man.engine_for_model("litopysets_cyr_v1.safetensors") is None


def test_parseq_dependencies_are_declared(man):
    """🔴 Саме тут була діра: сетап ставив kraken і torch, але не залежності
    PARSeq — і на чистій машині головний кириличний рушій не запускався."""
    specs = " ".join(man.pip_specs())
    for need in ("timm", "nltk", "pytorch-lightning", "parseq"):
        assert need in specs, f"без {need} Писар не завантажиться"


def test_kraken_is_pinned_exactly(man):
    """Пін критичний: патчі підмінюють приватні функції саме цієї версії."""
    pins = [s for s in man.packages if s.startswith("kraken")]
    assert pins == ["kraken==7.1.1"]


def test_every_patch_has_a_verifier(man):
    """Патч чужої бібліотеки без верифікатора — це надія, а не інженерія."""
    assert {p.id for p in man.patches} == {
        "gpu_sato", "fast_geom", "seg_resize", "fast_order", "fast_seam", "fast_clahe",
        "pp_fuse", "pp_fp16"}, (
        "маніфест мусить перелічувати ВСІ патчі швидкості, а не частину")
    pin = next(s for s in man.packages if s.startswith("kraken=="))
    for p in man.patches:
        assert p.tested_on == pin, f"{p.id}: звірено на {p.tested_on}, а пін — {pin}"
    for p in man.patches:
        assert p.verify, f"{p.id}: немає верифікатора"
        assert p.tested_on, f"{p.id}: не сказано, на якій версії звірено"
        mod = PATCHES_DIR / f"{p.module.rsplit('.', 1)[-1]}.py"
        ver = PATCHES_DIR / f"{p.verify.rsplit('.', 1)[-1]}.py"
        assert mod.is_file(), f"немає модуля патча: {mod}"
        assert ver.is_file(), f"немає верифікатора: {ver}"


# ── вибір колеса torch ───────────────────────────────────────────────────────
@pytest.mark.parametrize("cap, tag", [
    ("5.2", "cu126"),   # GTX 9xx
    ("6.1", "cu126"),   # GTX 10xx: колесо cu126 несе sm_61
    ("7.5", "cu126"),   # GTX 16xx / RTX 20xx
    ("8.6", "cu126"),   # RTX 30xx
    ("8.9", "cu126"),   # RTX 40xx
    ("9.0", "cu128"),
    ("12.0", "cu128"),  # RTX 50xx
])
def test_cuda_tag_follows_the_card(man, cap, tag):
    assert man.cuda_tag(cap) == tag


@pytest.mark.parametrize("cap", ["", "3.5", "99.9", None, "abc"])
def test_unknown_card_stays_on_cpu(man, cap):
    """🔴 Карта поза межами → лишаємось на CPU, а не ставимо навмання.

    Повільно, але робочо. Неправильне колесо не запускається взагалі, і
    користувач бачить це вже після півгодини установки.
    """
    assert man.cuda_tag(cap) is None


def test_rent_floor_skips_own_card_only_rows(man):
    """Pascal читає на власній карті, але орендувати його наглядач не має."""
    assert man.rent_floor() == 7.0


def test_cuda_index_is_built_from_the_tag(man):
    assert man.cuda_index_url("cu126").endswith("/cu126")


@pytest.mark.parametrize("cap, driver, expect", [
    ("8.6", "581.15", ("cu126", "ok")),        # RTX 3050 з репорту issue #7
    ("8.6", "", ("cu126", "ok")),              # драйвер невідомий — не привід відмовляти
    ("", "581.15", (None, "no_capability")),
    ("6.1", "561.09", ("cu126", "ok")),        # GTX 1050 Ti з чату
    ("3.5", "581.15", (None, "out_of_range")),
    ("8.6", "460.89", (None, "driver_old:527.41")),
])
def test_cuda_pick_says_not_only_what_but_why(man, cap, driver, expect):
    """🔴 Причина потрібна не менше за тег.

    Одне «не вийшло» на три стани й довелось розплутувати в issue #7: людина з
    робочою RTX 3050 читала «карта поза відомими межами» там, де насправді її
    просто не спитали. Далі за цією причиною будується текст поради, а вони
    різні: оновити драйвер, поставити колесо вручну, лишитись на CPU.
    """
    assert man.cuda_pick(cap, driver) == expect


def test_driver_is_compared_by_parts_not_as_a_number(man):
    """🔴 Версія драйвера — не число: на Linux вона з ТРЬОХ частин.

    `float("550.54.15")` кидає помилку, тобто порівняння числом відсіяло б
    кожну Linux-машину як «драйвер невідомий» — рівно там, де він новіший за
    потрібний.
    """
    assert man.cuda_pick("8.6", "550.54.15")[0] == "cu126"
    assert man.cuda_pick("8.6", "470.223.02")[0] is None


# ── ізоляція від пакета ──────────────────────────────────────────────────────
def _toplevel_imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.add(node.module.split(".")[0])
    return out


@pytest.mark.parametrize("name", sorted(
    p.name for p in PATCHES_DIR.glob("*.py") if p.name != "__init__.py"))
def test_patches_do_not_import_the_package(name):
    """🔴 Патчі виконує інший інтерпретатор — той, де стоїть kraken.

    Якби вони імпортували `nyshporka`, у середовищі рушіїв довелося б тримати
    всі залежності застосунку. Умова тримається тестом, а не домовленістю:
    один випадковий `from nyshporka...` зламав би прогін у користувача, а не тут.
    """
    assert "nyshporka" not in _toplevel_imports(PATCHES_DIR / name)


def test_patches_readme_travelled_with_them():
    """Три пастки кожного патча описані поруч із кодом, а не в чужому репо."""
    readme = PATCHES_DIR / "README.md"
    assert readme.is_file()
    assert "7.1.1" in readme.read_text(encoding="utf-8")


# ── контракт середовища ──────────────────────────────────────────────────────
def test_venv_paths_are_platform_correct(tmp_path):
    """Було зашито `Scripts/python.exe` — на Linux і macOS сетап не працював."""
    py = env.venv_python(tmp_path)
    assert py.parent.name == ("Scripts" if os.name == "nt" else "bin")
    assert py.parent.parent == tmp_path


def test_missing_venv_is_reported_not_crashed(tmp_path):
    rep = env.inspect(tmp_path / "nema")
    assert not rep.ok and rep.problems and "немає інтерпретатора" in rep.problems[0]


def test_inspector_names_the_missing_engine_dependency(tmp_path, monkeypatch):
    """🔴 Приймач головного виправлення цього кроку.

    Попередній сетап ставив kraken і torch, але не залежності PARSeq — і на
    чистій машині Скриба з Дяком працювали, а Писар не запускався. Помітити це
    можна було лише на реальному прогоні, бо ніщо не питало «а чи все на місці».

    Тут середовище підроблене: інтерпретатор існує, `kraken` є, `strhub` немає.
    Інспектор мусить назвати саме те, чого бракує, — не «щось не так».
    """
    py = env.venv_python(tmp_path)
    py.parent.mkdir(parents=True, exist_ok=True)
    py.write_text("", encoding="utf-8")

    def fake_probe(_py, code, timeout=120):
        if "version('kraken')" in code:
            return "7.0.2"
        if "import strhub" in code:
            return None                    # саме та діра
        if code.startswith("import importlib.metadata"):
            return "1.0"
        if "cuda.is_available" in code:
            return "False"
        return ""

    monkeypatch.setattr(env, "_probe", fake_probe)
    rep = env.inspect(tmp_path)
    assert not rep.ok
    assert "strhub" in rep.missing, rep.missing
    assert rep.kraken == "7.0.2", "решта середовища мала лишитись справною"


def test_inspector_flags_wrong_kraken_version_as_a_silent_risk(tmp_path, monkeypatch):
    """Невідповідність версії kraken — не «попередження», а тиха зміна тексту."""
    py = env.venv_python(tmp_path)
    py.parent.mkdir(parents=True, exist_ok=True)
    py.write_text("", encoding="utf-8")
    monkeypatch.setattr(env, "_probe", lambda *a, **k: "7.1.0")
    rep = env.inspect(tmp_path)
    assert not rep.ok
    assert any("тихою" in p for p in rep.problems), rep.problems
    # і не лише діагноз: середовище позначене як те, що оновлюється на місці
    assert "kraken" in rep.stale, rep.stale
    assert any("nysh htr install" in p for p in rep.problems), rep.problems


def test_contract_roundtrip_and_schema_guard(tmp_path):
    """🔴 Контракт старої схеми читається як відсутній.

    Мовчки працювати за версією, де поля могли змінити зміст, гірше, ніж чесно
    сказати «перестворіть середовище».
    """
    path = tmp_path / env.ENV_FILENAME
    env.write_contract(path, tmp_path / "venv")
    data = env.read_contract(path)
    assert data and data["schema"] == env.ENV_SCHEMA
    assert [e["id"] for e in data["engines"]] == ["skryba", "pysar", "diak", "melamed"]

    import json
    stale = json.loads(path.read_text(encoding="utf-8"))
    stale["schema"] = env.ENV_SCHEMA - 1
    path.write_text(json.dumps(stale), encoding="utf-8")
    assert env.read_contract(path) is None


def test_broken_contract_reads_as_absent(tmp_path):
    path = tmp_path / env.ENV_FILENAME
    path.write_text("{не json", encoding="utf-8")
    assert env.read_contract(path) is None


def test_setup_names_the_missing_tool_instead_of_a_traceback(tmp_path, monkeypatch):
    """🔴 `uv` і `git` — не залежності пакета, тож у того, хто ставив pip-ом, їх
    може не бути зовсім, і саме він найімовірніше запустить `nysh htr install`.

    Досі це давало `FileNotFoundError` із надр `subprocess`, текстом ОС мовою
    системи і без назви інструмента — тобто трасу стека замість одного рядка.
    """
    import shutil

    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(env.ToolMissing) as exc:
        env.setup(tmp_path / "venv")
    assert "uv" in str(exc.value)
    # Не лише діагноз, а й ліки: рядок мусить казати, як це полагодити.
    assert "astral.sh" in str(exc.value)

    # git перевіряється теж — для специфікацій `git+…`.
    monkeypatch.setattr(shutil, "which", lambda name: None if name == "git" else "/usr/bin/uv")
    via_git = M.Manifest(python="3.11", packages=("kraken==7.1.1",),
                         vcs_packages=({"name": "strhub", "note": "",
                                        "spec": "strhub @ git+https://github.com/baudm/parseq.git"},),
                         torch_default=(), cuda_index="", cuda_matrix=())
    with pytest.raises(env.ToolMissing) as exc:
        env.setup(tmp_path / "venv", man=via_git)
    assert "git" in str(exc.value) and "strhub" in str(exc.value)


def test_parseq_comes_from_git_not_from_a_commit_archive(man):
    """🔴 0.28.4: PARSeq брався архівом коміту — і ставився порожнім.

    У parseq `packages = ["strhub"]`, а підпакети в колесо додає setuptools-scm
    зі списку файлів git. З `…/archive/<sha>.zip` ставився `strhub` з одним
    `__init__.py`; Писар падав «No module named 'strhub.models.parseq'»
    (Docker CI, 11.10.2026).
    """
    strhub = next(v for v in man.vcs_packages if v["name"] == "strhub")
    assert strhub["spec"].startswith("strhub @ git+https://"), strhub["spec"]
    assert "@1902db0" in strhub["spec"], "збірка рушіїв мусить лишатись закріпленою за комітом"
    assert strhub["probe"] == "strhub.models.parseq"


def test_hollow_strhub_is_reported_missing(tmp_path, monkeypatch):
    """Обгортка `strhub` імпортується, а модуля Писаря в ній немає — це «бракує»."""
    py = env.venv_python(tmp_path)
    py.parent.mkdir(parents=True, exist_ok=True)
    py.write_text("", encoding="utf-8")

    def probe(_py, code, timeout=120):
        if code == "import strhub.models.parseq":
            return None                       # саме та діра
        if code.startswith("import importlib.metadata"):
            return "7.1.1"
        return ""                             # голе `import strhub` проходить

    monkeypatch.setattr(env, "_probe", probe)
    rep = env.inspect(tmp_path)
    assert "strhub" in rep.missing, rep.missing


def test_broken_strhub_is_reinstalled_not_left_in_place(tmp_path, monkeypatch):
    """Метадані порожнього strhub на місці — без примусу uv його не чіпав би."""
    venv, calls = _fake_env(tmp_path, monkeypatch, ["strhub"])

    env.setup(venv, with_cuda=False)

    pip = [c for c in calls if "install" in c]
    assert pip and "--reinstall-package" in pip[0], pip
    assert pip[0][pip[0].index("--reinstall-package") + 1] == "strhub"


# ── що саме доїжджає в pip ───────────────────────────────────────────────────
def test_the_package_name_is_cut_by_one_function_only():
    """🔴 Вираз, що ріже ім'я зі специфікації, жив копією у двох місцях.

    І копії розійшлись: `inspect` різала за `==`/`>=`, а `setup` не різала
    взагалі — шукала ім'я підрядком. Дві відповіді на одне питання, і саме на
    їхній розбіжності PARSeq тихо не ставився.
    """
    assert M.dist_name("kraken==7.0.2") == "kraken"
    assert M.dist_name("pytorch-lightning>=2.0") == "pytorch-lightning"
    assert M.dist_name("foo[extra]>=1") == "foo", "екстри старий вираз не знав"
    assert M.dist_name("bar~=1.2") == "bar", "і `~=` не знав теж"
    # 🔴 Головне: у формі PEP 508 ім'я стоїть ЛІВОРУЧ від «@», і різати спершу
    # за версією означало б віддати цілий URL замість імені.
    assert M.dist_name("strhub @ git+https://github.com/baudm/parseq.git") == "strhub"


def test_every_missing_name_can_be_installed_by_something(man):
    """🔴 Інваріант, якого бракувало: кожне ім'я, яке пакет здатен назвати
    відсутнім, мусить мати чим ставитись.

    Саме його порушення й було вадою — `strhub` потрапляв у «бракує», але не
    мав відповідної специфікації, бо її шукали підрядком в URL. Тепер це
    перевіряється для ВСЬОГО маніфесту, тож наступна git-залежність не повторить
    історію мовчки.
    """
    plan = man.install_specs()
    for spec in man.packages:
        assert M.dist_name(spec) in plan, f"{spec}: ім'я не веде до специфікації"
    for v in man.vcs_packages:
        assert v["name"] in plan, f"{v['name']}: git-залежність без специфікації"
        assert plan[v["name"]] == v["spec"]
    # Стільки ж ключів, скільки пакетів: жоден не з'їв сусіда збігом імені.
    assert len(plan) == len(man.packages) + len(man.vcs_packages)


def _fake_env(tmp_path, monkeypatch, missing):
    """Середовище, у якому бракує рівно `missing`, а інструменти на місці."""
    import shutil

    venv = tmp_path / "venv"
    py = env.venv_python(venv)
    py.parent.mkdir(parents=True, exist_ok=True)
    py.write_text("", encoding="utf-8")
    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}")
    # Системний компонент Windows тут ні до чого — і не мусить качатись із тесту.
    monkeypatch.setattr(env, "_ensure_vc_runtime", lambda: None)
    monkeypatch.setattr(env, "inspect",
                        lambda *a, **k: env.EnvReport(ok=False, missing=tuple(missing)))
    calls: list[list[str]] = []
    monkeypatch.setattr(env, "_run", lambda cmd, **k: calls.append([str(c) for c in cmd]))
    return venv, calls


def test_a_git_dependency_actually_reaches_pip(tmp_path, monkeypatch):
    """🔴 Приймач самої вади (issue #1), і він мусить падати на старому коді.

    ⚠ Маніфест тут ПІДРОБЛЕНИЙ, із голим git-URL без форми PEP 508. Це навмисно:
    у справжньому маніфесті специфікацію вже переписано як `strhub @ git+…`, і
    старий підрядковий фільтр на ній випадково спрацював би — тобто тест на
    реальних даних доводив би сам себе, а не правку.

    Тут ім'я пакета (`strhub`) у специфікації не зустрічається взагалі: у ній є
    лише ім'я репозиторію (`parseq`). Рівно так воно й було, коли PARSeq не
    ставився жодного разу.
    """
    venv, calls = _fake_env(tmp_path, monkeypatch, ["strhub"])
    url = "git+https://github.com/baudm/parseq.git"
    fake = M.Manifest(python="3.11", packages=("kraken==7.0.2",),
                      vcs_packages=({"name": "strhub", "spec": url, "note": ""},),
                      torch_default=(), cuda_index="", cuda_matrix=())

    env.setup(venv, man=fake, with_cuda=False)

    pip = [c for c in calls if "install" in c]
    assert pip, "pip не викликано взагалі"
    assert url in pip[0], (
        f"git-залежність не доїхала в pip: {pip[0]}. Саме так PARSeq і зникав")
    # Наявне не переставляється: у запиті весь маніфест (щоб резолвер бачив
    # обмеження вже встановленого), але без `--reinstall` — задоволене uv не чіпає.
    assert "--reinstall" not in pip[0], pip[0]


def test_nothing_installable_does_not_run_pip_empty_handed(tmp_path, monkeypatch):
    """⚠ `uv pip install` без жодного пакета виходить ненульовим кодом, а `_run`
    іде з `check=True`.

    Тобто порожній список ронив команду трасуванням саме там, де насправді
    просто нема чого ставити, — і це був другий наслідок тієї самої вади: коли
    бракувало ЛИШЕ `strhub`, після фільтра не лишалось нічого.
    """
    venv, calls = _fake_env(tmp_path, monkeypatch, ["чогось-такого-немає"])
    fake = M.Manifest(python="3.11", packages=("kraken==7.0.2",), vcs_packages=(),
                      torch_default=(), cuda_index="", cuda_matrix=())

    env.setup(venv, man=fake, with_cuda=False)

    assert not [c for c in calls if "install" in c], "pip покликано ні з чим"


def test_the_real_manifest_installs_parseq_by_its_own_name(tmp_path, monkeypatch):
    """Той самий шлях, але на справжньому маніфесті: те, що назвали відсутнім,
    те й ставиться."""
    venv, calls = _fake_env(tmp_path, monkeypatch, ["strhub"])

    env.setup(venv, with_cuda=False)

    pip = [c for c in calls if "install" in c]
    assert pip and any("parseq" in a for a in pip[0]), pip


def test_old_kraken_is_upgraded_in_place_not_beside(tmp_path, monkeypatch):
    """🔴 Підняття піна kraken без цього лишало людей у циклі.

    `setup()` ставив лише ВІДСУТНЄ, а kraken 7.0.2 — присутній, тож `nysh htr
    install` казав «пакети на місці», `doctor` — «kraken не той», і людина
    ходила по колу. Тепер застаріле оновлюється в тому самому venv: нового
    середовища поруч немає (це був би другий torch на 2.5–4 ГБ).
    """
    import shutil

    venv = tmp_path / "venv"
    py = env.venv_python(venv)
    py.parent.mkdir(parents=True, exist_ok=True)
    py.write_text("", encoding="utf-8")
    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(env, "inspect", lambda *a, **k: env.EnvReport(
        ok=False, kraken="7.0.2", stale=("kraken",)))
    calls: list[list[str]] = []
    monkeypatch.setattr(env, "_run", lambda cmd, **k: calls.append([str(c) for c in cmd]))

    env.setup(venv, with_cuda=False)

    assert not [c for c in calls if "venv" in c], "створено нове середовище поруч зі старим"
    pip = [c for c in calls if "install" in c]
    assert pip, "застарілий kraken не оновлено"
    pin = next(s for s in M.active().packages if s.startswith("kraken=="))
    assert pin in pip[0], pip[0]
    assert "--reinstall" not in pip[0], "torch і решта не мають переставлятись"
    # 🔴 Увесь маніфест у запиті: доставлений окремо пакет інакше підтягнув би
    # залежність поза межами вже встановленого kraken (так `nltk` піднімав
    # `click` до 8.5 при `click<8.3` у kraken 7.1.1).
    for spec in M.active().install_specs().values():
        assert spec in pip[0], f"{spec} не потрапив у резолвер"


def test_torchvision_ceiling_is_the_newest_verified_version(man):
    """Стеля torchvision у маніфесті = найновіша звірена патчем сегментації й
    = еталон для хмари. Розійдуться — свіже середовище знову візьме незвірену
    версію, якої може не бути на CUDA-індексі (відгук №12)."""
    from nyshporka.htr.patches import seg_resize as SR

    ceiling = man.install_specs()["torchvision"]
    newest = max(SR.TESTED_TORCHVISION, key=lambda v: tuple(int(x) for x in v.split(".")))
    assert ceiling == f"torchvision<={newest}", ceiling
    ref = next(s for s in man.torch_reference if s.startswith("torchvision=="))
    assert ref == f"torchvision=={newest}", ref


@pytest.mark.parametrize(("spec", "have", "ok"), [
    ("torchvision<=0.29.1", "0.29.2", False),
    ("torchvision<=0.29.1", "0.29.1+cu126", True),
    ("torchvision<=0.29.1", "0.25.0+cpu", True),
    ("rapidfuzz>=3.10", "3.9.7", False),
    ("rapidfuzz>=3.10", "3.10", True),
    ("timm>=1.0,<2", "2.0.1", False),
    ("timm>=1.0", "", None),
    ("strhub @ git+https://x/y.git@abc", "1.0", None),
])
def test_spec_allows_reads_bounds(spec, have, ok):
    assert M.spec_allows(spec, have) is ok


def test_installed_torchvision_above_the_ceiling_is_updated_in_place(tmp_path, monkeypatch):
    """0.29.2, поставлений на 0.39–0.40.0, стелі не задовольняє — `htr install`
    оновлює його на місці, а не лишає незвірену версію назавжди."""
    py = env.venv_python(tmp_path)
    py.parent.mkdir(parents=True, exist_ok=True)
    py.write_text("", encoding="utf-8")
    pins = {s.split("==")[0]: s.split("==")[1] for s in M.active().packages if "==" in s}

    def fake_probe(_py, code, timeout=120):
        if "version('torchvision')" in code:
            return "0.29.2"
        for dist, ver in pins.items():
            if f"version({dist!r})" in code:
                return ver
        if code.startswith("import importlib.metadata"):
            return "99.0"
        if "cuda.is_available" in code:
            return "False"
        return ""

    monkeypatch.setattr(env, "_probe", fake_probe)
    rep = env.inspect(tmp_path)
    assert rep.stale == ("torchvision",), rep.stale


def test_the_cloud_box_gets_the_reference_torch(man):
    """Хмарний бокс ставить рівно ту збірку torch, що резолвить kraken на свіжій
    машині, — інакше хмара й дім рахували б різними torch. Індекс під карту бокс
    обирає сам; піни везе файл вимог в архіві ассетів."""
    from nyshporka.cloud import supervised as SV

    assert [s.split("==")[0] for s in man.torch_reference] == ["torch", "torchvision"]
    text = SV.engine_requirements_file().read_text(encoding="utf-8")
    for spec in (*man.pip_specs(), *man.torch_reference):
        assert spec in text.splitlines(), spec
