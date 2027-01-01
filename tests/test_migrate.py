"""🧭 Міграція агента: непройдене видно, застаріле знаходиться, цитата — не теза,
новий простір мігрувати не мусить, перевірки кроків живі."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from nyshporka import migrate as M
from nyshporka import ops as O
from nyshporka.core import workspace as W


@pytest.fixture
def space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "простір"
    root.mkdir()
    (root / W.MARKER).write_text('[workspace]\nschema = 1\nname = "t"\n', encoding="utf-8")
    W.use(W.Workspace(root=root, name="t", origin="test"))
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.chdir(root)
    return root


def test_every_shipped_migration_parses_and_checks_exist() -> None:
    migs = M.load_all()
    assert migs, "жодної міграції в пакеті"
    for m in migs:
        assert m.title and m.body and m.stale and m.steps, m.version
        for s in m.steps:
            assert not s.check or s.check in M.CHECKS, f"{m.version}/{s.id}: {s.check}"


def test_an_old_workspace_has_the_migration_pending_until_done(space: Path) -> None:
    assert [m.version for m in M.pending(space, "0.19.0")] == ["0.19"]
    assert [m.version for m in M.pending(space, "0.20.0")] == ["0.19", "0.20"]
    assert [m.version for m in M.pending(space, "0.21.0")] == ["0.19", "0.20", "0.21"]
    assert [m.version for m in M.pending(space, "0.22.0")] == ["0.19", "0.20", "0.21", "0.22"]
    assert [m.version for m in M.pending(space, "0.23.0")] == ["0.19", "0.20", "0.21", "0.22", "0.23"]
    assert [m.version for m in M.pending(space, "0.23.3")] == ["0.19", "0.20", "0.21", "0.22", "0.23",
                                                               "0.23.3"]
    assert [m.version for m in M.pending(space, "0.23.4")][-2:] == ["0.23.3", "0.23.4"]
    assert [m.version for m in M.pending(space, "0.23.5")][-1] == "0.23.5"
    assert [m.version for m in M.pending(space, "0.24.0")][-1] == "0.24"
    assert [m.version for m in M.pending(space, "0.24.1")][-2:] == ["0.24", "0.24.1"]
    assert [m.version for m in M.pending(space, "0.24.3")][-2:] == ["0.24.1", "0.24.3"]
    assert [m.version for m in M.pending(space, "0.25.0")][-2:] == ["0.24.3", "0.25"]
    assert [m.version for m in M.pending(space, "0.26.0")][-2:] == ["0.25", "0.26"]
    assert [m.version for m in M.pending(space, "0.26.1")][-2:] == ["0.26", "0.26.1"]
    assert [m.version for m in M.pending(space, "0.27.0")][-2:] == ["0.26.1", "0.27"]
    assert [m.version for m in M.pending(space, "0.27.1")][-2:] == ["0.27", "0.27.1"]
    assert [m.version for m in M.pending(space, "0.27.2")][-2:] == ["0.27.1", "0.27.2"]
    assert [m.version for m in M.pending(space, "0.28.0")][-2:] == ["0.27.2", "0.28"]
    assert [m.version for m in M.pending(space, "0.28.1")][-2:] == ["0.28", "0.28.1"]
    assert [m.version for m in M.pending(space, "0.28.2")][-2:] == ["0.28.1", "0.28.2"]
    assert [m.version for m in M.pending(space, "0.28.3")][-2:] == ["0.28.2", "0.28.3"]
    assert [m.version for m in M.pending(space, "0.28.4")][-2:] == ["0.28.3", "0.28.4"]
    assert [m.version for m in M.pending(space, "0.28.5")][-2:] == ["0.28.4", "0.28.5"]
    assert [m.version for m in M.pending(space, "0.28.6")][-2:] == ["0.28.5", "0.28.6"]
    assert [m.version for m in M.pending(space, "0.28.7")][-2:] == ["0.28.6", "0.28.7"]
    assert [m.version for m in M.pending(space, "0.28.8")][-2:] == ["0.28.7", "0.28.8"]
    assert [m.version for m in M.pending(space, "0.29.0")][-2:] == ["0.28.8", "0.29.0"]
    assert [m.version for m in M.pending(space, "0.29.1")][-2:] == ["0.29.0", "0.29.1"]
    assert [m.version for m in M.pending(space, "0.30.0")][-2:] == ["0.29.1", "0.30.0"]
    assert [m.version for m in M.pending(space, "0.30.1")][-2:] == ["0.30.0", "0.30.1"]
    assert [m.version for m in M.pending(space, "0.30.2")][-2:] == ["0.30.1", "0.30.2"]
    assert [m.version for m in M.pending(space, "0.30.4")][-2:] == ["0.30.2", "0.30.4"]
    assert [m.version for m in M.pending(space, "0.31.0")][-2:] == ["0.30.4", "0.31.0"]
    assert [m.version for m in M.pending(space, "0.32.0")][-2:] == ["0.31.0", "0.32.0"]
    assert [m.version for m in M.pending(space, "0.33.0")][-2:] == ["0.32.0", "0.33.0"]
    assert [m.version for m in M.pending(space, "0.34.0")][-2:] == ["0.33.0", "0.34.0"]
    assert [m.version for m in M.pending(space, "0.36.1")][-2:] == ["0.36.0", "0.36.1"]
    assert [m.version for m in M.pending(space, "0.38.0")][-2:] == ["0.37.7", "0.38.0"]
    assert [m.version for m in M.pending(space, "0.38.2")][-2:] == ["0.38.0", "0.38.2"]
    assert [m.version for m in M.pending(space, "0.38.3")][-2:] == ["0.38.2", "0.38.3"]
    assert [m.version for m in M.pending(space, "0.38.4")][-2:] == ["0.38.3", "0.38.4"]
    assert [m.version for m in M.pending(space, "0.38.5")][-2:] == ["0.38.4", "0.38.5"]
    assert [m.version for m in M.pending(space, "0.38.6")][-2:] == ["0.38.5", "0.38.6"]
    assert [m.version for m in M.pending(space, "0.39.2")][-2:] == ["0.39.1", "0.39.2"]
    assert [m.version for m in M.pending(space, "0.40.0")][-2:] == ["0.39.2", "0.40.0"]
    assert [m.version for m in M.pending(space, "0.40.1")][-2:] == ["0.40.0", "0.40.1"]
    assert [m.version for m in M.pending(space, "0.41.0")][-2:] == ["0.40.1", "0.41.0"]
    assert [m.version for m in M.pending(space, "0.42.0")][-2:] == ["0.41.0", "0.42.0"]
    assert [m.version for m in M.pending(space, "0.42.1")][-2:] == ["0.42.0", "0.42.1"]
    assert [m.version for m in M.pending(space, "0.43.0")][-2:] == ["0.42.1", "0.43.0"]
    assert [m.version for m in M.pending(space, "0.43.1")][-2:] == ["0.43.0", "0.43.1"]
    assert [m.version for m in M.pending(space, "0.44.0")][-2:] == ["0.43.1", "0.44.0"]
    assert [m.version for m in M.pending(space, "0.45.0")][-2:] == ["0.44.0", "0.45.0"]
    assert [m.version for m in M.pending(space, "0.46.0")][-2:] == ["0.45.0", "0.46.0"]
    assert [m.version for m in M.pending(space, "0.46.4")][-2:] == ["0.46.2", "0.46.4"]
    assert [m.version for m in M.pending(space, "0.48.1")][-2:] == ["0.46.4", "0.48.1"]
    assert [m.version for m in M.pending(space, "0.49.0")][-2:] == ["0.48.2", "0.49.0"]
    assert [m.version for m in M.pending(space, "0.49.2")][-2:] == ["0.49.0", "0.49.2"]
    assert [m.version for m in M.pending(space, "0.49.6")][-2:] == ["0.49.2", "0.49.6"]
    assert [m.version for m in M.pending(space, "0.49.7")][-2:] == ["0.49.6", "0.49.7"]
    assert [m.version for m in M.pending(space, "0.49.8")][-2:] == ["0.49.7", "0.49.8"]
    assert [m.version for m in M.pending(space, "0.49.9")][-2:] == ["0.49.8", "0.49.9"]
    assert [m.version for m in M.pending(space, "0.49.12")][-2:] == ["0.49.9", "0.49.12"]
    assert [m.version for m in M.pending(space, "0.49.14")][-2:] == ["0.49.12", "0.49.14"]
    assert [m.version for m in M.pending(space, "0.50.0")][-2:] == ["0.49.14", "0.50.0"]
    assert [m.version for m in M.pending(space, "0.51.0")][-2:] == ["0.50.0", "0.51.0"]
    assert [m.version for m in M.pending(space, "0.52.0")][-2:] == ["0.51.0", "0.52.0"]
    assert [m.version for m in M.pending(space, "0.53.0")][-2:] == ["0.52.0", "0.53.0"]
    assert [m.version for m in M.pending(space, "0.53.3")][-2:] == ["0.53.0", "0.53.3"]
    assert [m.version for m in M.pending(space, "0.53.4")][-2:] == ["0.53.3", "0.53.4"]
    assert [m.version for m in M.pending(space, "0.54.0")][-2:] == ["0.53.4", "0.54.0"]
    assert [m.version for m in M.pending(space, "0.54.1")][-2:] == ["0.54.0", "0.54.1"]
    assert [m.version for m in M.pending(space, "0.54.2")][-2:] == ["0.54.1", "0.54.2"]
    assert [m.version for m in M.pending(space, "0.55.0")][-2:] == ["0.54.2", "0.55.0"]
    assert [m.version for m in M.pending(space, "0.56.0")][-2:] == ["0.55.0", "0.56.0"]
    assert [m.version for m in M.pending(space, "0.56.1")][-2:] == ["0.56.0", "0.56.1"]
    assert [m.version for m in M.pending(space, "0.57.0")][-2:] == ["0.56.1", "0.57.0"]
    assert [m.version for m in M.pending(space, "0.59.0")][-2:] == ["0.57.0", "0.59.0"]
    assert [m.version for m in M.pending(space, "0.60.0")][-2:] == ["0.59.0", "0.60.0"]
    assert [m.version for m in M.pending(space, "0.66.0")][-2:] == ["0.65.3", "0.66.0"]
    assert [m.version for m in M.pending(space, "0.66.1")][-2:] == ["0.66.0", "0.66.1"]
    assert [m.version for m in M.pending(space, "0.67.0")][-2:] == ["0.66.1", "0.67.0"]
    assert [m.version for m in M.pending(space, "0.67.1")][-2:] == ["0.67.0", "0.67.1"]
    assert [m.version for m in M.pending(space, "0.68.0")][-2:] == ["0.67.1", "0.68.0"]
    assert [m.version for m in M.pending(space, "0.68.1")][-2:] == ["0.68.0", "0.68.1"]
    assert [m.version for m in M.pending(space, "0.68.2")][-2:] == ["0.68.1", "0.68.2"]
    assert M.pending(space, "0.18.14") == [], "новіша за пакет міграція не показується"
    env = O.call("workspace.info", {})
    assert any(w.code == "agent_migration" for w in env.warnings)
    done = O.call("migrate.done", {})
    assert done.ok and done.data["marked"] == ["0.19", "0.20", "0.21", "0.22", "0.23", "0.23.3",
                                               "0.23.4", "0.23.5", "0.24", "0.24.1", "0.24.3",
                                               "0.25", "0.26", "0.26.1", "0.27",
                                               "0.27.1", "0.27.2", "0.28", "0.28.1",
                                               "0.28.2", "0.28.3", "0.28.4", "0.28.5",
                                               "0.28.6", "0.28.7", "0.28.8", "0.29.0",
                                               "0.29.1", "0.30.0", "0.30.1", "0.30.2",
                                               "0.30.4", "0.31.0", "0.32.0", "0.33.0",
                                               "0.34.0", "0.35.0", "0.36.0", "0.36.1", "0.36.2",
                                               "0.37.0", "0.37.1", "0.37.2", "0.37.3", "0.37.4", "0.37.5", "0.37.6",
                                               "0.37.7", "0.38.0", "0.38.2", "0.38.3", "0.38.4", "0.38.5", "0.38.6", "0.39.0", "0.39.1", "0.39.2",
                                               "0.40.0", "0.40.1", "0.41.0", "0.42.0", "0.42.1",
                                               "0.43.0", "0.43.1", "0.44.0", "0.45.0", "0.46.0", "0.46.1", "0.46.2", "0.46.4",
                                               "0.48.1", "0.48.2", "0.49.0", "0.49.2", "0.49.6", "0.49.7", "0.49.8", "0.49.9", "0.49.12", "0.49.14",
                                               "0.50.0", "0.51.0", "0.52.0", "0.53.0", "0.53.3", "0.53.4", "0.54.0",
                                               "0.54.1", "0.54.2", "0.55.0", "0.56.0", "0.56.1",
                                               "0.57.0", "0.59.0", "0.60.0", "0.61.0",
                                               "0.62.0", "0.63.0", "0.64.0", "0.64.1",
                                               "0.65.0", "0.65.1", "0.65.3", "0.66.0",
                                               "0.66.1", "0.67.0", "0.67.1", "0.68.0", "0.68.1",
                                               "0.68.2"]
    assert M.pending(space, "0.19.0") == [] and M.pending(space, "0.20.0") == []
    assert not any(w.code == "agent_migration" for w in O.call("workspace.info", {}).warnings)


def test_a_new_workspace_is_stamped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka import __version__
    from nyshporka.setup import wizard

    monkeypatch.setattr(W, "remember", lambda ws: None)
    root = wizard.create(tmp_path / "новий", name="н")
    assert M.pending(root, __version__) == []
    assert M.record(root)["history"][0]["how"] == "new-workspace"


def test_the_record_lives_on_the_machine_not_in_the_workspace(space: Path, tmp_path: Path) -> None:
    """🔴 Копія простору на новій машині мусить нагадати знову: кроки про конфіг
    агента, скіли й пам'ять — про машину, а не про теку."""
    O.call("migrate.done", {})
    assert not list(space.rglob("*migrat*.json")), "запис не має жити в теці простору"
    import shutil

    copy = tmp_path / "копія"
    shutil.copytree(space, copy)
    assert [m.version for m in M.pending(copy, "0.19.0")] == ["0.19"]


def test_scan_finds_a_stale_thesis_but_not_a_quoted_one(tmp_path: Path) -> None:
    note = tmp_path / "memory" / "note.md"
    note.parent.mkdir()
    note.write_text(
        "Канону в пакеті немає, родовід веде людина.\n"
        "Не повторювати тезу «канону в пакеті немає».\n"
        "Агент кличе nysh_search_run.\n"
        "Запусти `nysh mcp serve` на старті.\n"
        "Змінна NYSH_NO_CATALOG=1 вимикає каталог.\n"
        "Без --status аркуш лягає partial за замовчуванням, а не full.\n"
        "Канону немає в пакеті.\n", encoding="utf-8")
    hits = M.scan([tmp_path / "memory"], M.load_all())
    assert [(h.line, h.stale) for h in hits] == [
        (1, "no-canon"), (3, "mcp"), (4, "mcp"), (7, "no-canon")], (
        "цитата в «» — не теза; команда в бектиках — теза; змінна оточення й нова "
        "правда про partial — не тези")
    assert all(h.now for h in hits)


def test_scan_does_not_flag_unrelated_lines(tmp_path: Path) -> None:
    """🔴 20.10.2026 «застарілі тези у рядках, що до них не стосуються»: корінь
    ловився всередині чужого слова, а умови `(?=.*A)(?=.*B)` складались із
    різних речень одного довгого рядка. Рядки — справжні, з пам'яті агента."""
    note = tmp_path / "memory" / "note.md"
    note.parent.mkdir()
    clean = [
        "Плюс `_reap_stale()`: шарди помирають слідом за консоллю (їхній stdout — "
        "її pipe), але з затримкою ~15 с. Тому гард ставить паузу лише раз.",
        "- Висновок: FP давити лише ДАНИМИ (hard-neg class1 → ретрейн), рев'ю = "
        "чистий YOLO + око в консолі.",
        "«вирізки Коваля зливай» — 31 справа Сміли, Умані, Звенигородки й Лисянки "
        "в пулі (сегменти-вирізки, кожна під своєю шифрою).",
        "Крім теки ф.230 (`1TNYT…`): `FONDY/0230/0230-02/` — Коваль виклав для нас 230-2-85.",
        "- **НЕ приймати номер книги за парафію без читання посвяти.** У М'ястковці "
        "1802 (спр.6809) було ДВІ церкви.",
        "Вручну качати vc_redist не треба.",
    ]
    stale = [
        "Консоль говорить лише двома мовами, uk/en.",
        "Ключ справи — DAHMO/315/8433.",
        "Резолвер справи не приймає шифру з позначками ф. 315 оп. 1 спр. 8433.",
    ]
    note.write_text("\n".join(clean + stale) + "\n", encoding="utf-8")
    hits = M.scan([tmp_path / "memory"], M.load_all())
    got = {(h.line, h.stale) for h in hits}
    assert not [g for g in got if g[0] <= len(clean)], sorted(got)
    n = len(clean)
    assert {(n + 1, "console-two-languages"), (n + 2, "key-without-opys"),
            (n + 3, "shifra-field-labels")} <= got, sorted(got)


def test_a_root_inside_another_word_is_not_a_thesis() -> None:
    import re

    rule = re.compile(r"руш\w*[^.\n]{0,20}(?:ламає|падає)", re.IGNORECASE)
    assert M._claims("Рушій ламає рядки.", rule)
    assert not M._claims("Це порушити ламає все.", rule)
    look = M._compile_stale(r"^(?=.*руш\w*)(?=.*ламає).+")
    assert look.search("Рушій ламає рядки.")
    assert not look.search("Це порушити ламає все.")


def test_default_scan_reads_only_this_projects_memory(space: Path) -> None:
    import re

    projects = Path.home() / ".claude" / "projects"
    mine = projects / re.sub(r"[^A-Za-z0-9]", "-", str(space.resolve())) / "memory"
    other = projects / "E--Projects-Other" / "memory"
    for d in (mine, other):
        d.mkdir(parents=True)
        (d / "n.md").write_text("кличе nysh mcp serve\n", encoding="utf-8")
    paths = M.default_scan_paths(space)
    assert mine in paths and other not in paths


def test_status_runs_live_checks(space: Path) -> None:
    (space / ".mcp.json").write_text(json.dumps(
        {"mcpServers": {"nyshporka": {"command": "nysh", "args": ["mcp", "serve"]}}}),
        encoding="utf-8")
    env = O.call("migrate.status", {})
    steps = {s["id"]: s for s in env.data["pending"][0]["steps"]}
    assert steps["mcp-config"]["state"] == "todo" and ".mcp.json" in steps["mcp-config"]["detail"]
    assert steps["canon"]["state"] == "todo" and steps["canon"]["human"]
    assert steps["hook"]["state"] == "n/a"
    (space / ".mcp.json").write_text(json.dumps({"mcpServers": {}}), encoding="utf-8")
    steps = {s["id"]: s for s in O.call("migrate.status", {}).data["pending"][0]["steps"]}
    assert steps["mcp-config"]["state"] == "ok"


def test_hand_edited_skills_are_scanned_and_package_ones_are_not(space: Path) -> None:
    from nyshporka import skills as S

    dest = Path.home() / ".claude" / "skills"
    S.install(dest, version="0.18")
    ours = next(dest.rglob("SKILL.md"))
    assert ours not in M.default_scan_paths(space)
    ours.write_text(ours.read_text(encoding="utf-8") + "\nкличе nysh mcp serve\n", encoding="utf-8")
    assert ours in M.default_scan_paths(space)


def test_cli_show_and_scan(space: Path) -> None:
    from typer.testing import CliRunner

    from nyshporka.cli import app

    runner = CliRunner()
    res = runner.invoke(app, ["migrate", "--show", "0.19"])
    assert res.exit_code == 0 and "Канон роду — твоя робота" in res.stdout
    res = runner.invoke(app, ["migrate", "--show", "9.9"])
    assert res.exit_code == 1
    res = runner.invoke(app, ["migrate", "--scan", str(space)])
    assert res.exit_code == 0


def test_engines_check_sees_an_outdated_engine(space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Крок `engines` 0.24: застарілий kraken — `todo` з командою, свіжий — `ok`."""
    from nyshporka.htr import env as E

    assert M.run_check("engines_current", space).state == "n/a"
    monkeypatch.setattr(E, "venv_python", lambda venv: Path(__file__))
    monkeypatch.setattr(E, "inspect", lambda venv, man=None: E.EnvReport(
        ok=False, kraken="7.0.2", stale=("kraken",)))
    got = M.run_check("engines_current", space)
    assert got.state == "todo" and "nysh htr install" in got.detail
    monkeypatch.setattr(E, "inspect", lambda venv, man=None: E.EnvReport(
        ok=True, kraken="7.1.1", torch="2.14.0"))
    assert M.run_check("engines_current", space).state == "ok"


def test_models_check_ignores_superseded_packs(space: Path, tmp_path: Path,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    """Крок `models` 0.24: бракує лише чинних ваг; замінених качати не треба."""
    from nyshporka.setup import packs

    monkeypatch.setattr(packs, "target_dir", lambda kind: tmp_path / "packs")
    got = M.run_check("models_current", space)
    assert got.state == "todo"
    current = {p.id for p in packs.catalog() if p.kind == "model" and not p.superseded and not p.specialist}
    old = {p.id for p in packs.catalog() if p.superseded or p.specialist}
    assert current and all(i in got.detail for i in current)
    assert not any(i in got.detail for i in old)


def test_cloud_registry_slim_reads_user_version(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Реєстр плагіна оренди: стара схема — todo; стиснутий і малий — ok; без реєстру — n/a."""
    import sqlite3

    manifest = pytest.importorskip("gpurunner.core.manifest")
    db = tmp_path / "runs.sqlite3"
    monkeypatch.setattr(manifest, "db_path", lambda: db)
    assert M.CHECKS["cloud_registry_slim"](tmp_path).state == "n/a"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE runs (id TEXT)")
    assert M.CHECKS["cloud_registry_slim"](tmp_path).state == "todo"
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA user_version=1")
    assert M.CHECKS["cloud_registry_slim"](tmp_path).state == "ok"


def test_migration_works_in_a_hub_without_projects(tmp_path: Path,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    """Міграція — справа Майстерні: у Майстерні без жодного проєкту вона не відмовляє
    («оберіть проєкт»), а кроки канону кажуть «канон живе в проєктах», а не «канону немає»."""
    hub = tmp_path / "хаб"
    hub.mkdir()
    (hub / W.MARKER).write_text('[workspace]\nschema = 1\nname = "х"\nhub_only = true\n',
                                encoding="utf-8")
    W.use(W._build(hub, "test"))
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.chdir(hub)
    assert W.workspace().hub_only and W.workspace().project is None
    env = O.call("migrate.status", {})
    assert env.ok, env.error
    assert env.data["pending"], "старий простір без позначки — міграції чекають"
    for name in ("canon_present", "hypotheses_linked"):
        res = M.run_check(name, hub)
        assert res.state == "n/a" and "проєкт" in res.detail
    assert O.call("migrate.done", {}).ok
    assert O.call("migrate.status", {}).data["pending"] == []


def test_canon_checks_look_into_the_open_project(tmp_path: Path,
                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    """Майстерня з окремим проєктом: канон шукається в корені проєкту, не в хабі."""
    hub = tmp_path / "хаб"
    proj = hub / "projects" / "рід"
    persons = proj / "data" / "canonical" / "persons"
    persons.mkdir(parents=True)
    (persons / "P0001.md").write_text("---\nid: P0001\n---\n", encoding="utf-8")
    W.use(W.Workspace(root=proj, name="х", origin="test", hub_root=hub, project="рід",
                      hub_only=True))
    res = M.run_check("canon_present", hub)
    assert res.state == "ok" and "1" in res.detail


@pytest.mark.parametrize(("line", "stale"), [
    ("one_sided на пасинкові лишаємо: він записаний і в родині мачухи", "one-sided-stepchild"),
    ("ID записів дерева вже не дописати, імпорт одноразовий", "seeded-canon-without-ids"),
    ("після хмари правлю _htr_meta: IMG_1.jpg → IMG_1.jpeg", "jpeg-rename-after-cloud"),
    ("one_sided на шлюбі виправлено в обох картках", ""),
])
def test_the_kin_migration_catches_only_its_own_theses(line: str, stale: str) -> None:
    mig = M.get("0.63.0")
    assert mig is not None
    assert [s.id for s in mig.stale if s.pattern.search(line)] == ([stale] if stale else [])
