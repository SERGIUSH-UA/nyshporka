"""🧳 `nysh project adopt`: корінь старого типу → Майстерня + проєкт, і назад.

Помилка тут дорога й тиха. Переїзд, що загубив картку, лишив коментар
сторінки в корені чи зламав посилання на доказ, видно лише тоді, коли
наступна сесія не знайде того, що рід уже знав. Тому тут перевіряється не
«команда відпрацювала», а що після переїзду все на місці й перевіряється, а
відкат повертає дерево побайтно.

Рід і ID вигадані (`I9…`, «Сидорук»): ворота приватних даних шукають справжні.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from nyshporka.core import projects as P
from nyshporka.core import workspace as W
from nyshporka.models import Citation, Fact, Family, GedDate, NameVariant, Person, Source
from nyshporka.pagestore import store as S
from nyshporka.pagestore.models import PageNote
from nyshporka.project import adopt as A
from nyshporka.storage.files import write_entity

pytestmark = pytest.mark.real_paths

SRC = "S_TEST_BOOK"
REF = S.CaseRef(key="DAHMO/315/1/8433", repo="DAHMO", fond="315", spr="8433", opys="1")


def _person(pid: str, name: str, sex: str = "M", born: str = "1800", **kw: object) -> Person:
    fact = Fact(type="birth", date=GedDate(value=born), status="confirmed",
                citations=[Citation(source_id=SRC, confidence="direct",
                                    accessed=date(2026, 1, 1))])
    return Person(id=pid, names=[NameVariant(form=name, lang="uk", primary=True)],
                  sex=sex, facts=[fact], **kw)  # type: ignore[arg-type]


def _write(root: Path, kind: str, entity: object) -> Path:
    path = root / "data" / "canonical" / kind / f"{entity.id}.md"  # type: ignore[attr-defined]
    path.parent.mkdir(parents=True, exist_ok=True)
    write_entity(path, entity)  # type: ignore[arg-type]
    return path


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, check=True,
                          capture_output=True).stdout.decode("utf-8")


def _tree(root: Path) -> dict[str, str]:
    """Відбиток дерева без службового: git, журнали переїзду й переносу поглядів."""
    skip = (".git/", "data/cases/adopt/", "data/cases/pages-split/")
    out: dict[str, str] = {}
    for f in sorted(root.rglob("*")):
        rel = f.relative_to(root).as_posix()
        if f.is_file() and not rel.startswith(skip):
            out[rel] = hashlib.sha256(f.read_bytes()).hexdigest()
    return out


@pytest.fixture(autouse=True)
def _clean() -> object:
    W.reset()
    yield
    W.reset()


def _age(root: Path, seconds: float = 3600) -> None:
    """Файли «записано годину тому»: інакше ворота свіжих записів спрацюють на фікстурі."""
    old = time.time() - seconds
    for f in root.rglob("*"):
        if f.is_file() and ".git" not in f.parts:
            os.utime(f, (old, old))


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Своя «домашня» тека: копія пам'яті агента не має лягти в справжню."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    return home


@pytest.fixture
def legacy(tmp_path: Path) -> Path:
    """Корінь старого типу: канон, профіль, вердикти, коментар сторінки, прогін, git."""
    if shutil.which("git") is None:
        pytest.skip("git недоступний")
    hub = tmp_path / "hub"
    hub.mkdir()
    (hub / W.MARKER).write_text(
        '[workspace]\nname = "Тест"\nkeys = 2\n\n[adopt]\nextra = ["data/source/letters"]\n',
        encoding="utf-8")
    W.use(W._build(hub, "test"))
    _write(hub, "sources", Source(id=SRC, type="book", title="Тестова книга"))
    _write(hub, "persons", _person("I9001", "Іван", spouse_families=["F9001"]))
    _write(hub, "persons", _person("I9002", "Марія", "F", spouse_families=["F9001"],
                                   notes="Лист: `data/source/letters/l1.txt`"))
    _write(hub, "families", Family(id="F9001", husband="I9001", wife="I9002"))
    (hub / "data" / "source" / "letters").mkdir(parents=True)
    (hub / "data" / "source" / "letters" / "l1.txt").write_text("лист", encoding="utf-8")
    (hub / "config").mkdir()
    (hub / "config" / "research_profile.yaml").write_text("surname: Сидорук\n", encoding="utf-8")
    (hub / "config" / "archives.yaml").write_text("{}\n", encoding="utf-8")   # хабове
    (hub / "data" / "derived").mkdir(parents=True)
    (hub / "data" / "derived" / "verdicts.json").write_text("{}", encoding="utf-8")
    cit = hub / "data" / "source" / "citations"
    cit.mkdir(parents=True)
    (cit / "a.jpg").write_bytes(bytes([0xFF, 0xD8, 0xFF, 0xD9]))
    (cit / "MANIFEST_citations.json").write_text(json.dumps(
        {"data/source/citations/a.jpg": {"cited_by": ["I9001.md"]}}), encoding="utf-8")
    S.annotate_pages(REF, [PageNote(scan="0001.jpg", page_type="birth",
                                    surnames=["Сидорук"], comment="портал: шукали",
                                    agent="test")])
    _git(hub, "init", "-q")
    _git(hub, "config", "user.email", "t")
    _git(hub, "config", "user.name", "t")
    _git(hub, "add", "-A")
    _git(hub, "commit", "-qm", "base")
    _age(hub)
    return hub


def test_plan_names_what_moves_and_what_would_dangle(legacy: Path) -> None:
    pl = A.plan(legacy, "rid")
    moved = {m.path for m in pl.moves}
    assert {"data/canonical", "config/research_profile.yaml", "data/derived/verdicts.json",
            "data/source/letters"} <= moved
    assert "config/archives.yaml" not in moved, "пак архівів — Майстерні"
    assert pl.problems == []
    assert pl.views["with_view"] == 1 and pl.views["marks"] == {"портал": 1}

    # Без `extra` тека з листом, на який посилається картка, їде сама.
    (legacy / W.MARKER).write_text('[workspace]\nname = "Тест"\nkeys = 2\n', encoding="utf-8")
    _age(legacy)
    pl = A.plan(legacy, "rid")
    assert "data/source/letters" in {m.path for m in pl.moves} and pl.problems == []

    # Лишена свідомо (`stay`) — посилання провисло б, і план про це каже.
    (legacy / W.MARKER).write_text('[workspace]\nname = "Тест"\nkeys = 2\n'
                                   '[adopt]\nstay = ["data/source/letters"]\n', encoding="utf-8")
    _age(legacy)
    pl = A.plan(legacy, "rid")
    assert any("data/source/letters/l1.txt" in p and "stay" in p for p in pl.problems)


def test_plan_refuses_uncommitted_work(legacy: Path) -> None:
    (legacy / "data" / "canonical" / "persons" / "I9001.md").write_text("правка",
                                                                         encoding="utf-8")
    assert any("незакомічене" in p for p in A.plan(legacy, "rid").problems)


def test_archive_must_live_outside_the_hub(legacy: Path) -> None:
    with pytest.raises(A.AdoptError, match="поза Майстернею"):
        A.apply(legacy, "rid", archive=legacy / "backup")
    assert not (legacy / "projects").exists()


def test_apply_moves_everything_and_rollback_restores_bytes(legacy: Path,
                                                            tmp_path: Path) -> None:
    from nyshporka import project as PR
    from nyshporka.canon import hook as H
    from nyshporka.canon.check import check

    hub_mem = PR.memory_dir(legacy)
    hub_mem.mkdir(parents=True)
    (hub_mem / "MEMORY.md").write_text("- [Рід](rid.md)\n", encoding="utf-8")
    before = _tree(legacy)
    got = A.apply(legacy, "rid", archive=tmp_path / "arch")
    rid = legacy / "projects" / "rid"

    # Пам'ять агента — копія в проєкт; у хабі лишилась.
    assert (PR.memory_dir(rid) / "MEMORY.md").read_text(encoding="utf-8").startswith("- [Рід]")
    assert (hub_mem / "MEMORY.md").is_file()
    assert got["after"] and got["memory"] == str(PR.memory_dir(rid))

    # Архів: усе, що поїхало, з переліком sha256.
    with zipfile.ZipFile(got["archive"]["zip"]) as z:
        names = set(z.namelist())
    assert "data/canonical/persons/I9001.md" in names and "_sha256.json" in names

    # Проєктне — у проєкті, хабове — на місці.
    assert (rid / "data" / "canonical" / "persons" / "I9001.md").is_file()
    assert not (legacy / "data" / "canonical").exists()
    assert (rid / "config" / "research_profile.yaml").is_file()
    assert (legacy / "config" / "archives.yaml").is_file()
    assert (rid / "data" / "source" / "letters" / "l1.txt").is_file()
    marker = W._read_marker(legacy / W.MARKER)
    assert marker["hub_only"] is True and marker["legacy_project"] == "rid"

    # Погляд на сторінку — у проєкті; перелік чужого — у журналі.
    W.reset()
    W.use(W._build(rid, "test"))
    assert S.load_case(REF).pages["0001.jpg"].comment == "портал: шукали"  # type: ignore[union-attr]
    journal = legacy / A.ADOPT_DIR / got["stamp"]
    assert "портал" in (journal / "foreign.tsv").read_text(encoding="utf-8")

    # Канон проєкту зелений, `cited_by` — з ім'ям проєкту, старі записи — «мої».
    assert [i for i in check(rid).issues if i.severity == "ERROR"] == []
    man = json.loads((legacy / "data" / "source" / "citations" / "MANIFEST_citations.json")
                     .read_text(encoding="utf-8"))
    assert man["data/source/citations/a.jpg"]["cited_by"] == ["rid:I9001.md"]
    assert P.tag_of(None) == "rid" and P.tag_of(".") == "rid"
    assert P.is_mine(None)

    # Хук канону бачить картку в підтеці.
    _write(rid, "persons", _person("I9003", "Петро", parent_family="F9404"))
    _git(legacy, "add", "-A")
    assert any("projects/rid" in p and "I9003" in p and "F9404" in p
               for p in H.problems(legacy))
    _git(legacy, "reset", "-q", "--", "projects/rid/data/canonical/persons/I9003.md")
    (rid / "data" / "canonical" / "persons" / "I9003.md").unlink()

    # Відкат — дерево побайтно як до.
    W.reset()
    W.use(W._build(legacy, "test"))
    A.rollback(legacy)
    W.reset()
    assert _tree(legacy) == before
    assert not (legacy / "projects").exists()
    assert not PR.memory_dir(rid).exists() and (hub_mem / "MEMORY.md").is_file()


def test_legacy_tag_without_move_stays_root(tmp_path: Path) -> None:
    hub = tmp_path / "hub"
    hub.mkdir()
    (hub / W.MARKER).write_text('[workspace]\nname = "Тест"\n', encoding="utf-8")
    W.use(W._build(hub, "test"))
    assert P.tag_of(None) == "." and P.tag() == "."


def test_machine_settings_live_in_the_hub_even_without_a_project(tmp_path: Path) -> None:
    """Хмара, Супряга, пак архівів, трен — не рід: чиста Майстерня мусить їх мати."""
    from nyshporka.archives import pack
    from nyshporka.catalog import store
    from nyshporka.cloud import ssh
    from nyshporka.share import profile
    from nyshporka.train import layout

    hub = tmp_path / "hub"
    hub.mkdir()
    (hub / W.MARKER).write_text('[workspace]\nname = "М"\nhub_only = true\n', encoding="utf-8")
    W.use(W._build(hub, "test"))
    assert ssh.hosts_path().parent == hub / "config"
    assert profile.config_path().parent == hub / "config"
    assert pack.overlay_path().parent == hub / "config"
    assert layout.config_root() == hub / "config" / "train"
    assert layout.train_root() == hub / "data" / "train"
    assert store.own_path() == hub / "data" / "catalog" / "own.sqlite"


def test_project_pack_overlays_the_hub_pack(tmp_path: Path) -> None:
    from nyshporka.archives import pack

    hub = tmp_path / "hub"
    (hub / "config").mkdir(parents=True)
    (hub / W.MARKER).write_text('[workspace]\nname = "М"\n', encoding="utf-8")
    (hub / "config" / pack.WORKSPACE_PACK).write_text("{}\n", encoding="utf-8")
    rid = hub / W.PROJECTS_DIR / "rid"
    (rid / "config").mkdir(parents=True)
    (rid / W.MARKER).write_text('[project]\nname = "Рід"\n', encoding="utf-8")
    (rid / "config" / pack.WORKSPACE_PACK).write_text("{}\n", encoding="utf-8")
    W.use(W._build(rid, "test"))
    assert pack._overlay_paths() == [rid / "config" / pack.WORKSPACE_PACK,
                                     hub / "config" / pack.WORKSPACE_PACK]


def test_archive_that_does_not_verify_stops_before_any_move(
        legacy: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Архів, що не звірився, — не копія: переїзд не починається."""
    monkeypatch.setattr(A, "_sha_member", lambda z, name: "0" * 64)   # в архіві «інше»
    with pytest.raises(A.AdoptError, match="не звірився"):
        A.apply(legacy, "rid", archive=tmp_path / "arch")
    assert (legacy / "data" / "canonical" / "persons" / "I9001.md").is_file()
    assert not (legacy / "projects").exists()
    assert "hub_only" not in W._read_marker(legacy / W.MARKER)


# ── міграція без переліку руками ─────────────────────────────────────────────
def _commit(root: Path) -> None:
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "ще")
    _age(root)


def test_reports_and_site_move_by_schema_htr_and_stay_remain(legacy: Path) -> None:
    """`reports/*` (крім `htr`) і сайт MkDocs їдуть самі; `stay` лишає своє, і всередині теки."""
    for rel in ("reports/research/a.md", "reports/research/chuzhe/b.md", "reports/htr/run/x.txt",
                "reports/delivery/z.md", "reports/llm_bench.json", "docs/index.md",
                "mkdocs.yml", "mkdocs.public.yml"):
        (legacy / rel).parent.mkdir(parents=True, exist_ok=True)
        (legacy / rel).write_text("x", encoding="utf-8")
    with (legacy / W.MARKER).open("a", encoding="utf-8") as fh:
        fh.write('stay = ["reports/delivery", "reports/llm_*", "reports/research/chuzhe"]\n')
    _commit(legacy)
    moved = {m.path for m in A.plan(legacy, "rid").moves}
    assert {"reports/research/a.md", "docs", "mkdocs.yml", "mkdocs.public.yml"} <= moved
    assert not any(m.startswith(("reports/htr", "reports/delivery", "reports/llm_",
                                 "reports/research/chuzhe")) for m in moved)
    assert "reports/research" not in moved, "тека з лишеним усередині їде поелементно"


def test_stay_inside_a_moving_dir_survives_apply_and_rollback(legacy: Path,
                                                               tmp_path: Path) -> None:
    for rel in ("reports/research/a.md", "reports/research/chuzhe/b.md"):
        (legacy / rel).parent.mkdir(parents=True, exist_ok=True)
        (legacy / rel).write_text("x", encoding="utf-8")
    with (legacy / W.MARKER).open("a", encoding="utf-8") as fh:
        fh.write('stay = ["reports/research/chuzhe"]\n')
    _commit(legacy)
    before = _tree(legacy)
    A.apply(legacy, "rid", archive=tmp_path / "arch")
    rid = legacy / "projects" / "rid"
    assert (rid / "reports" / "research" / "a.md").is_file()
    assert (legacy / "reports" / "research" / "chuzhe" / "b.md").is_file()
    assert not (rid / "reports" / "research" / "chuzhe").exists()
    W.reset()
    W.use(W._build(legacy, "test"))
    A.rollback(legacy)
    W.reset()
    assert _tree(legacy) == before


def test_someone_writing_right_now_stops_the_plan(legacy: Path) -> None:
    """Свіжий файл у шляхах переїзду — інша сесія пише; переносити з-під неї не можна."""
    f = legacy / "data" / "clan_hunt" / "state.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("{}", encoding="utf-8")
    _git(legacy, "add", "-A")
    _git(legacy, "commit", "-qm", "стан")          # закомічено, але щойно записано
    probs = A.plan(legacy, "rid").problems
    assert any("пишуть просто зараз" in p and "data/clan_hunt/state.json" in p for p in probs)
    _age(legacy)
    assert A.plan(legacy, "rid").problems == []


def test_archive_defaults_next_to_the_hub(legacy: Path) -> None:
    got = A.apply(legacy, "rid")
    zpath = Path(got["archive"]["zip"])
    assert zpath.parent == legacy.parent / "hub-adopt" and zpath.is_file()
    with zipfile.ZipFile(zpath) as z:
        assert "data/canonical/persons/I9001.md" in z.namelist()


def test_no_room_for_the_archive_stops_before_anything(legacy: Path, tmp_path: Path,
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(A, "_free", lambda p: 10)
    probs = A.plan(legacy, "rid", archive=tmp_path / "arch").problems
    assert any("для архіву треба" in p and "--archive" in p for p in probs)
    with pytest.raises(A.AdoptError, match="для архіву треба"):
        A.apply(legacy, "rid", archive=tmp_path / "arch")
    assert not (legacy / "projects").exists()
    assert not (tmp_path / "arch").exists()


def test_existing_project_memory_is_not_overwritten(legacy: Path) -> None:
    from nyshporka import project as PR

    mem = PR.memory_dir(legacy / "projects" / "rid")
    mem.mkdir(parents=True)
    (mem / "x.md").write_text("чуже", encoding="utf-8")
    assert any("пам'ять агента" in p for p in A.plan(legacy, "rid").problems)


def test_hub_hooks_follow_into_the_project(tmp_path: Path) -> None:
    """Сторож команд Майстерні діє і в сесії проєкту — скриптом із хаба."""
    from nyshporka import project as PR

    hub = tmp_path / "hub"
    hub.mkdir()
    (hub / W.MARKER).write_text('[workspace]\nname = "М"\nhub_only = true\n', encoding="utf-8")
    (hub / ".claude").mkdir()
    guard = {"type": "command", "command": 'bash "$CLAUDE_PROJECT_DIR/.claude/hooks/g.sh"'}
    (hub / ".claude" / "settings.json").write_text(json.dumps({"hooks": {
        "SessionStart": [{"hooks": [{"type": "command", "command": "хабовий старт"}]}],
        "PreToolUse": [{"matcher": "Bash", "hooks": [guard]}]}}), encoding="utf-8")
    made = PR.create(hub, "rid")
    st = json.loads((made.root / ".claude" / "settings.json").read_text(encoding="utf-8"))
    cmd = st["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    assert cmd == 'bash "$CLAUDE_PROJECT_DIR/../../.claude/hooks/g.sh"'
    start = st["hooks"]["SessionStart"][0]["hooks"][0]["command"]
    assert start.endswith("project status --agent"), "старт у проєкту свій"
    assert any("PreToolUse" in w for w in made.warnings)


def test_legacy_root_check_asks_even_for_a_single_family(legacy: Path) -> None:
    """Перенос обов'язковий і для одного роду (рішення дослідника 23.10.2026)."""
    from nyshporka import migrate as M

    one = M.CHECKS["legacy_root"](legacy)
    assert one.state == "todo" and "project adopt" in one.detail and "Огляд" in one.detail
    (legacy / "projects" / "druzhyna").mkdir(parents=True)
    (legacy / "projects" / "druzhyna" / W.MARKER).write_text(
        '[project]\nname = "Рід дружини"\nkind = "family"\n', encoding="utf-8")
    got = M.CHECKS["legacy_root"](legacy)
    assert got.state == "todo" and "project adopt" in got.detail and "druzhyna" in got.detail
    A.apply(legacy, "rid")
    W.reset()
    assert M.CHECKS["legacy_root"](legacy).state == "n/a"


def test_ignored_file_on_the_way_does_not_break_git(legacy: Path, tmp_path: Path) -> None:
    """Шлях, якого git ніколи не бачив (`.gitignore`), не валить `git add` переїзду.

    Так упав перший переїзд живого кореня: `git add -A -- <шлях>` на файл, що
    ніколи не був в індексі, після переносу — фатальна «pathspec не знайдено».
    Шаблон, прив'язаний до кореня, у теці проєкту вже не діє — його переносить
    `.gitignore` проєкту.
    """
    (legacy / ".gitignore").write_text("/data/derived/search_log.json\n", encoding="utf-8")
    (legacy / "data" / "derived" / "search_log.json").write_text("{}", encoding="utf-8")
    _commit(legacy)
    before = _tree(legacy)
    got = A.apply(legacy, "rid", archive=tmp_path / "arch")
    rid = legacy / "projects" / "rid"
    assert (rid / "data" / "derived" / "search_log.json").is_file()
    # Шаблон, що ховав файл у корені, переїхав у .gitignore проєкту — файл знову схований.
    assert "projects/rid/data/derived/search_log.json" not in got["untracked"]
    assert "/data/derived/search_log.json" in (rid / ".gitignore").read_text(encoding="utf-8")
    staged = _git(legacy, "diff", "--cached", "--name-only")
    assert "projects/rid/data/canonical/persons/I9001.md" in staged
    W.reset()
    W.use(W._build(legacy, "test"))
    A.rollback(legacy)
    W.reset()
    assert _tree(legacy) == before
    assert _git(legacy, "diff", "--cached", "--name-only").strip() == "", "індекс чистий після відкату"


def test_retry_after_failure_reuses_the_verified_archive(legacy: Path, tmp_path: Path,
                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    """Повтор після збою не пакує ті самі гігабайти вдруге — якщо файли ті самі."""
    from nyshporka import project as PR

    real = PR.create

    def boom(*a: object, **k: object) -> object:
        raise RuntimeError("впало після архіву")

    monkeypatch.setattr(PR, "create", boom)
    with pytest.raises(A.AdoptError, match="впало після архіву"):
        A.apply(legacy, "rid", archive=tmp_path / "arch")
    first = sorted((tmp_path / "arch").glob("adopt-*.zip"))
    assert len(first) == 1

    monkeypatch.setattr(PR, "create", real)
    W.reset()
    W.use(W._build(legacy, "test"))
    got = A.apply(legacy, "rid", archive=tmp_path / "arch")
    assert got["archive"]["reused"] is True and got["archive"]["zip"] == str(first[0])
    assert sorted((tmp_path / "arch").glob("adopt-*.zip")) == first

    # Змінився хоч один файл — архів уже інша копія, пакується новий.
    W.reset()
    W.use(W._build(legacy, "test"))
    A.rollback(legacy)
    W.reset()
    W.use(W._build(legacy, "test"))
    card = legacy / "data" / "canonical" / "persons" / "I9001.md"
    card.write_text(card.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    _commit(legacy)
    time.sleep(1.1)                      # нове ім'я архіву — за секундами
    got = A.apply(legacy, "rid", archive=tmp_path / "arch")
    assert not got["archive"].get("reused")
    assert len(list((tmp_path / "arch").glob("adopt-*.zip"))) == 2


def test_tracked_file_under_an_ignore_pattern_moves_and_stays_tracked(legacy: Path,
                                                                    tmp_path: Path) -> None:
    """Відстежений файл під шаблоном `.gitignore` переїжджає відстеженим — і назад.

    Другий переїзд живого кореня: `data/site/site.yml` під шаблоном `site/` (для
    збірки сайту в корені). `git add -- <тека>` на новому місці git відкидав, і
    переїзд падав, а відкат спотикався об той самий шлях.
    """
    (legacy / ".gitignore").write_text("site/\n", encoding="utf-8")
    yml = legacy / "data" / "site" / "site.yml"
    yml.parent.mkdir(parents=True, exist_ok=True)
    yml.write_text("title: Рід\n", encoding="utf-8")
    _git(legacy, "add", "-f", "data/site/site.yml", ".gitignore")
    _git(legacy, "commit", "-qm", "сайт")
    _age(legacy)
    head = _git(legacy, "ls-files")
    before = _tree(legacy)
    A.apply(legacy, "rid", archive=tmp_path / "arch")
    tracked = _git(legacy, "ls-files").split()
    assert "projects/rid/data/site/site.yml" in tracked and "data/site/site.yml" not in tracked
    W.reset()
    W.use(W._build(legacy, "test"))
    A.rollback(legacy)
    W.reset()
    assert _tree(legacy) == before
    assert _git(legacy, "ls-files") == head
    assert _git(legacy, "diff", "--cached", "--name-only").strip() == ""


def test_carried_ignores_keep_their_exceptions_and_spare_the_template(legacy: Path,
                                                                     tmp_path: Path) -> None:
    """`.claude/*` Майстерні не ховає налаштувань проєкту; винятки `!…` їдуть разом із шаблоном."""
    (legacy / ".gitignore").write_text(
        ".claude/*\n!.claude/skills/\nreports/**/*.png\n!reports/**/keep.png\n"
        "reports/research/build.js\nreports/htr/scratch/\n",
        encoding="utf-8")
    shot = legacy / "reports" / "research" / "a.png"
    shot.parent.mkdir(parents=True, exist_ok=True)
    shot.write_bytes(b"png")
    _commit(legacy)
    A.apply(legacy, "rid", archive=tmp_path / "arch")
    rid = legacy / "projects" / "rid"
    gi = (rid / ".gitignore").read_text(encoding="utf-8")
    assert "reports/**/*.png" in gi and "!reports/**/keep.png" in gi
    assert ".claude/*" not in gi, "шаблон проєкту не переїжджав — його шаблонів не беремо"
    # Файла ще немає, але шаблон вказує всередину того, що переїхало, — їде теж.
    assert "reports/research/build.js" in gi
    assert "reports/htr/scratch/" not in gi, "htr лишається в Майстерні"
    assert _git(legacy, "check-ignore", "-q", "projects/rid/reports/research/a.png") == ""
    status = _git(legacy, "status", "--porcelain", "--untracked-files=all", "--", "projects/rid")
    # Налаштування агентів, створені переїздом, — у індексі, а не «невідстежені».
    assert "A  projects/rid/.claude/settings.json" in status
    assert "?? projects/rid/.claude/settings.json" not in status


def test_workspace_without_git_moves_and_rolls_back(legacy: Path, tmp_path: Path) -> None:
    """Простір без git: переїзд і відкат ті самі, страховка — архів і журнал."""
    shutil.rmtree(legacy / ".git", onerror=lambda f, p, e: (os.chmod(p, 0o700), f(p)))
    _age(legacy)
    assert A.plan(legacy, "rid").problems == []
    before = _tree(legacy)
    got = A.apply(legacy, "rid", archive=tmp_path / "arch")
    rid = legacy / "projects" / "rid"
    assert (rid / "data" / "canonical" / "persons" / "I9001.md").is_file()
    assert Path(got["archive"]["zip"]).is_file() and got["untracked"] == []
    assert not (rid / ".gitignore").exists(), "без git шаблонів не переносимо"
    W.reset()
    W.use(W._build(legacy, "test"))
    A.rollback(legacy)
    W.reset()
    assert _tree(legacy) == before
    assert not (legacy / "projects").exists()


# ── для консолі: коди перешкод, назва, звідки, останній результат ───────────
def test_every_problem_has_a_code_for_the_console(legacy: Path) -> None:
    (legacy / "data" / "canonical" / "persons" / "I9001.md").write_text("правка",
                                                                         encoding="utf-8")
    pl = A.plan(legacy, "rid")
    assert len(pl.codes) == len(pl.problems) and "dirty" in pl.codes
    assert set(pl.codes) <= set(A.PROBLEM_CODES)
    assert pl.as_dict()["codes"] == pl.codes


def test_legacy_and_last_result_follow_the_move(legacy: Path, tmp_path: Path) -> None:
    got = A.legacy(legacy)
    assert got["legacy"] is True and got["persons"] == 2
    assert A.last_result(legacy) is None

    A.apply(legacy, "rid", archive=tmp_path / "arch", title="Рід Сидоруків", via="console")
    W.reset()
    assert A.legacy(legacy)["legacy"] is False
    last = A.last_result(legacy)
    assert last is not None and last["state"] == "done" and last["via"] == "console"
    assert P._from_dir(legacy / "projects" / "rid").name == "Рід Сидоруків", \
        "проєкт одразу зветься людською назвою, а не ім'ям теки"

    A.rollback(legacy)
    W.reset()
    assert A.last_result(legacy)["state"] == "rolled_back"
    assert A.legacy(legacy)["legacy"] is True


@pytest.fixture
def console(legacy: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Консоль запущена над старим коренем; помічник і вихід консолі — підмінені."""
    import subprocess
    import sys
    import types

    from nyshporka.daemon import app as D
    from nyshporka.daemon import restart as RS

    monkeypatch.setattr(W, "_state_path", lambda: tmp_path / "state" / "state.json")
    monkeypatch.setattr(D, "LAUNCH", {"argv": [sys.executable, "serve", "--port", "8799"],
                                      "cwd": str(tmp_path), "pid": 4242})
    monkeypatch.setattr(D, "_BUSY", [lambda: 0])
    spawned: list[list[str]] = []
    exits: list[float] = []
    # Лише в модулі перезапуску: план переносу сам кличе git через subprocess.
    fake = types.SimpleNamespace(Popen=lambda argv, **kw: spawned.append(list(argv)),
                                 DEVNULL=subprocess.DEVNULL)
    monkeypatch.setattr(RS, "subprocess", fake)
    monkeypatch.setattr(D, "request_exit", lambda delay=1.5: exits.append(delay) or True)
    return {"spawned": spawned, "exits": exits, "hub": legacy}


def _task(console: dict[str, Any]) -> dict[str, Any]:
    (argv,) = console["spawned"]
    assert Path(argv[1]).name == "updater.py"
    return json.loads(Path(argv[2]).read_text(encoding="utf-8"))


def test_console_state_knows_the_legacy_root_and_the_surname(console: dict[str, Any]) -> None:
    from nyshporka import ops as O

    env = O.call("project.adopt_state", {})
    assert env.ok, env.error
    d = env.data
    assert d["legacy"] is True and d["persons"] == 2 and d["refusal"] == ""
    assert d["guide"].startswith("https://nyshporka.online/onovlennia/")
    assert d["archive"].endswith("hub-adopt") and d["last"] is None


def test_console_cannot_move_folders_from_under_itself(console: dict[str, Any]) -> None:
    from nyshporka import ops as O

    env = O.call("project.adopt", {"name": "rid", "apply": True})
    assert not env.ok and "Перенести" in env.error
    assert not (console["hub"] / "projects").exists()
    assert O.call("project.adopt", {"name": "rid"}).ok, "план з консолі — можна"


def test_console_move_closes_reruns_from_the_hub_and_reopens(console: dict[str, Any]) -> None:
    from nyshporka import ops as O

    env = O.call("project.adopt_restart", {"name": "rid", "title": "Рід Сидоруків"})
    assert env.ok, env.error
    assert console["exits"] == [1.5], "консоль просять завершитись: вона тримає Майстерню"
    t = _task(console)
    assert t["cmd"][-8:] == ["project", "adopt", "rid", "--apply", "--via", "console",
                             "--title", "Рід Сидоруків"]
    assert t["cmd_cwd"] == str(console["hub"]) and t["relaunch"][-1] == "--no-browser"
    assert t["log"].endswith("adopt.log") and t["done_text"][0].startswith("✅")


@pytest.mark.parametrize("why", ["busy", "outside", "problem"])
def test_console_move_refuses_before_closing_anything(console: dict[str, Any],
                                                      monkeypatch: pytest.MonkeyPatch,
                                                      why: str) -> None:
    from nyshporka import ops as O
    from nyshporka.daemon import app as D

    if why == "busy":
        monkeypatch.setattr(D, "_BUSY", [lambda: 2])
    elif why == "outside":
        monkeypatch.setattr(D, "LAUNCH", {})
    else:
        (console["hub"] / "data" / "canonical" / "persons" / "I9001.md").write_text(
            "правка", encoding="utf-8")
    env = O.call("project.adopt_restart", {"name": "rid"})
    assert not env.ok
    if why == "problem":
        assert "dirty" in env.data["codes"]
    assert console["spawned"] == [] and console["exits"] == []


def test_console_rollback_needs_a_finished_move(console: dict[str, Any], tmp_path: Path) -> None:
    from nyshporka import ops as O

    assert not O.call("project.adopt_restart", {"name": "rid", "rollback": True}).ok
    A.apply(console["hub"], "rid", archive=tmp_path / "arch", via="console")
    W.reset()
    W.use(W._build(console["hub"], "test"))
    env = O.call("project.adopt_restart", {"name": "rid", "rollback": True})
    assert env.ok, env.error
    t = _task(console)
    assert t["cmd"][-6:-1] == ["project", "adopt", "rid", "--rollback", "--stamp"]


def test_move_by_the_console_sends_the_assistant_back_to_migration(
        legacy: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Після переносу кнопкою пам'ять помічника ще не розкладено: міграція 0.37
    знову «не пройдена», і нагадування приведе його до кроку adopt-after."""
    from nyshporka import migrate as M
    from nyshporka import ops as O

    monkeypatch.setattr(W, "_state_path", lambda: tmp_path / "state" / "state.json")
    M.mark_done(legacy, ["0.36.0", "0.37.0"])
    env = O.call("project.adopt", {"name": "rid", "apply": True, "via": "console",
                                   "archive": str(tmp_path / "arch")})
    assert env.ok, env.error
    rec = M.record(legacy)
    assert "0.37.0" not in rec["done"] and "0.36.0" in rec["done"]
    assert rec["history"][-1]["how"] == "reopened"


def test_rollback_after_use_clears_the_project_and_allows_a_second_move(legacy: Path,
                                                                        tmp_path: Path) -> None:
    """Файл, що з'явився після переїзду, відкат зберігає в журналі й звільняє теку.

    🔴 Проба міграції 23.10.2026: перший пошук у проєкті записав
    `data/derived/search_log.json`, відкат лишив теку, і повторний переїзд
    відмовляв «тека projects/<ім'я> уже є».
    """
    _age(legacy)
    A.apply(legacy, "rid", archive=tmp_path / "arch")
    rid = legacy / "projects" / "rid"
    (rid / "data" / "derived").mkdir(parents=True, exist_ok=True)
    (rid / "data" / "derived" / "search_log.json").write_text("[]", encoding="utf-8")
    W.reset()
    W.use(W._build(legacy, "test"))
    got = A.rollback(legacy)
    assert not rid.exists(), "тека проєкту звільнена"
    kept = got["kept"]
    assert kept["files"] == ["data/derived/search_log.json"]
    assert (Path(kept["dir"]) / "data" / "derived" / "search_log.json").read_text(encoding="utf-8") == "[]",         "файл, що з'явився після переїзду, збережено, а не видалено"
    W.reset()
    W.use(W._build(legacy, "test"))
    _age(legacy)
    assert A.plan(legacy, "rid").problems == []
    A.apply(legacy, "rid", archive=tmp_path / "arch2")
    assert (rid / "data" / "canonical" / "persons" / "I9001.md").is_file()


def test_rollback_keeps_memory_written_after_adopt(legacy: Path, tmp_path: Path) -> None:
    """🔴 Рецензія 13.12.2026, B8: відкат зносив теку пам'яті проєкту цілком, разом
    із нотатками, які агент проєкту дописав уже після переїзду."""
    from nyshporka import project as PR

    hub_mem = PR.memory_dir(legacy)
    hub_mem.mkdir(parents=True)
    (hub_mem / "MEMORY.md").write_text("- [Рід](rid.md)\n", encoding="utf-8")
    (hub_mem / "rid.md").write_text("рід\n", encoding="utf-8")
    got = A.apply(legacy, "rid", archive=tmp_path / "arch")
    mem = PR.memory_dir(legacy / "projects" / "rid")
    (mem / "MEMORY.md").write_text("- [Рід](rid.md)\n- [Нове](nove.md)\n", encoding="utf-8")
    (mem / "nove.md").write_text("знахідка після переїзду\n", encoding="utf-8")

    W.reset()
    W.use(W._build(legacy, "test"))
    res = A.rollback(legacy)
    W.reset()
    aside = legacy / A.ADOPT_DIR / got["stamp"] / "after-rollback" / "memory"
    assert sorted(res["memory_kept"]["files"]) == ["MEMORY.md", "nove.md"]
    assert (aside / "nove.md").read_text(encoding="utf-8") == "знахідка після переїзду\n"
    assert "Нове" in (aside / "MEMORY.md").read_text(encoding="utf-8")
    assert not mem.exists(), "незмінна копія прибрана, тека пам'яті проєкту — теж"
    assert (hub_mem / "rid.md").is_file()


def _adopt_with_new_memory(legacy: Path, tmp_path: Path) -> tuple[dict, Path]:
    from nyshporka import project as PR

    hub_mem = PR.memory_dir(legacy)
    hub_mem.mkdir(parents=True)
    (hub_mem / "rid.md").write_text("рід\n", encoding="utf-8")
    got = A.apply(legacy, "rid", archive=tmp_path / "arch")
    mem = PR.memory_dir(legacy / "projects" / "rid")
    (mem / "nove.md").write_text("знахідка після переїзду\n", encoding="utf-8")
    W.reset()
    W.use(W._build(legacy, "test"))
    return got, mem


def test_rollback_memory_aside_across_volumes(legacy: Path, tmp_path: Path, monkeypatch) -> None:
    """🔴 Повторна рецензія 13.12.2026: копія пам'яті лежить у профілі (C:), а
    `after-rollback` — у хабі (E:); `os.replace` між томами кидає `WinError 17`,
    і відкат обривався на півдорозі. Між томами переїзд — лише копією."""
    got, mem = _adopt_with_new_memory(legacy, tmp_path)
    real_rename, real_replace = os.rename, os.replace

    def cross(a, b, *k, **kw):  # як між дисками: перейменування з копії пам'яті — ні
        if Path(a).is_relative_to(mem):
            raise OSError(17, "інший диск", str(a))
        return real_rename(a, b, *k, **kw)

    def cross_replace(a, b, *k, **kw):
        if Path(a).is_relative_to(mem):
            raise OSError(17, "інший диск", str(a))
        return real_replace(a, b, *k, **kw)

    monkeypatch.setattr(os, "rename", cross)
    monkeypatch.setattr(os, "replace", cross_replace)
    res = A.rollback(legacy)
    W.reset()
    aside = legacy / A.ADOPT_DIR / got["stamp"] / "after-rollback" / "memory"
    assert res["memory_kept"]["files"] == ["nove.md"]
    assert (aside / "nove.md").read_text(encoding="utf-8") == "знахідка після переїзду\n"
    assert not (legacy / "projects" / "rid").exists(), "відкат дійшов до кінця"
    journal = json.loads((legacy / A.ADOPT_DIR / got["stamp"] / "journal.json")
                         .read_text(encoding="utf-8"))
    assert journal.get("rolled_back")


def test_rollback_memory_stuck_file_does_not_abort(legacy: Path, tmp_path: Path,
                                                   monkeypatch) -> None:
    """Файл пам'яті, який не вдалося покласти вбік, лишається на місці з приміткою
    в журналі, а відкат іде далі: інакше повтор падав би на тому самому файлі."""
    got, mem = _adopt_with_new_memory(legacy, tmp_path)

    def busy(a, b, *k, **kw):
        raise PermissionError(32, "зайнятий", str(a))

    monkeypatch.setattr(A.shutil, "move", busy)
    res = A.rollback(legacy)
    W.reset()
    assert res["memory_left"]["files"] == ["nove.md"]
    assert (mem / "nove.md").read_text(encoding="utf-8") == "знахідка після переїзду\n"
    journal = json.loads((legacy / A.ADOPT_DIR / got["stamp"] / "journal.json")
                         .read_text(encoding="utf-8"))
    assert journal.get("rolled_back")
    assert journal["memory_left_in_place"]["files"] == ["nove.md"]
