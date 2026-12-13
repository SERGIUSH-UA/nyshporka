"""🚀 Контур заходу: підхопити своє, забрати, звірити, і лише тоді відпустити.

Машина тут фейкова — тека в `tmp_path` і кілька впізнаваних команд. Цього
досить, бо перевіряються не рушії, а рішення контуру, і кожне з них колись
коштувало грошей або роботи:

* повторний `start` брав другу машину при живій першій;
* стан заходу писався після оренди, тож машина, що вже тарифікується,
  лишалась невидимою;
* `stop` гасив машину до звірки — разом із тим, що на ній ще лежало;
* голоси розпаковувались в одну теку й тихо перетирали один одного.
"""
from __future__ import annotations

import json
import tarfile
from pathlib import Path

import pytest

from nyshporka.cloud import run as RUN
from nyshporka.cloud import state as ST
from nyshporka.cloud.base import Box, Completed, Need

PROBE_OUT = "\n".join([
    "nproc=16", "nproc_all=16", "mem_total_kb=33000000",
    "gpu=8192,8000", "disk_free_gb=100.0", "python=Python 3.12.3",
])


class FakeSession:
    """Тека на диску, яка вдає чужу машину."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.alive_flag = False
        self.killed = False
        self.spawned: list[str] = []
        self.closed = False

    # ── шляхи ────────────────────────────────────────────────────────────────
    HOME = "/opt/nysh-home"

    def resolve(self, remote: str) -> str:
        return (f"{self.HOME}/{remote[2:]}" if remote.startswith("~/")
                else remote)

    def _local(self, remote: str) -> Path:
        return self.root / remote.lstrip("/").replace("~/", "")

    # ── команди ──────────────────────────────────────────────────────────────
    def run(self, cmd: str, *, timeout=None, on_line=None) -> Completed:
        if "nproc=" in cmd and "cgroup" in cmd:
            return Completed(rc=0, out=PROBE_OUT)
        if "import kraken" in cmd:
            return Completed(rc=0, out="OK 7.1.1 2.4.0 True")
        if "tar -xf" in cmd:
            self._extract()
            return Completed(rc=0, out=f"landed={self._count('case', '.jpg')}")
        if "landed=" in cmd:
            return Completed(rc=0, out=f"landed={self._count('case', '.jpg')}")
        if "tar -cf result.tar" in cmd:
            self._pack_result()
            return Completed(rc=0, out="")
        if "echo pages=" in cmd:
            done = 1 if (self._run_dir() / RUN.DONE_FLAG).exists() else 0
            return Completed(rc=0, out=(
                f"pages={self._count('out', '.txt')}\ndone={done}\nrc=0"))
        return Completed(rc=0, out="")

    def _run_dir(self) -> Path:
        for p in sorted(self.root.rglob("runner.py")):
            return p.parent
        return self.root

    def _count(self, sub: str, suffix: str) -> int:
        d = self._run_dir() / sub
        return len([p for p in d.glob(f"*{suffix}")]) if d.is_dir() else 0

    def _extract(self) -> None:
        for tar_path in self._run_dir().glob("*.tar"):
            with tarfile.open(tar_path) as tar:
                tar.extractall(self._run_dir(), filter="data")

    def _pack_result(self) -> None:
        d = self._run_dir()
        with tarfile.open(d / "result.tar", "w") as tar:
            for sub in sorted(d.iterdir()):
                if sub.is_dir() and sub.name.startswith(RUN.OUT_SUB):
                    for f in sorted(sub.rglob("*")):
                        if f.is_file():
                            tar.add(f, arcname=f"{sub.name}/{f.name}")

    # ── роботи ───────────────────────────────────────────────────────────────
    def spawn(self, cmd: str, *, log: str, pidfile: str) -> int:
        self.spawned.append(cmd)
        self.alive_flag = True
        return 4242

    def alive(self, pid: int) -> bool:
        return self.alive_flag

    def kill(self, pid: int) -> None:
        self.killed = True
        self.alive_flag = False

    # ── файли ────────────────────────────────────────────────────────────────
    def put(self, local: Path, remote: str) -> int:
        dest = self._local(remote)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(Path(local).read_bytes())
        return dest.stat().st_size

    def get(self, remote: str, local: Path) -> int:
        src = self._local(remote)
        Path(local).parent.mkdir(parents=True, exist_ok=True)
        Path(local).write_bytes(src.read_bytes())
        return src.stat().st_size

    def listdir(self, remote: str) -> list[str]:
        d = self._local(remote)
        return [p.name for p in d.iterdir()] if d.is_dir() else []

    def exists(self, remote: str) -> bool:
        return self._local(remote).exists()

    def read_text(self, remote: str, *, limit: int = 1 << 20) -> str:
        p = self._local(remote)
        return p.read_text(encoding="utf-8") if p.is_file() else ""

    def mkdirs(self, remote: str) -> None:
        self._local(remote).mkdir(parents=True, exist_ok=True)

    def close(self) -> None:
        self.closed = True

    # ── те, що робив би раннер ───────────────────────────────────────────────
    def pretend_read(self, names: list[str], *, finished: bool = True) -> None:
        out = self._run_dir() / RUN.OUT_SUB
        out.mkdir(parents=True, exist_ok=True)
        for n in names:
            (out / f"{n}.txt").write_text("текст", encoding="utf-8")
        (out / "_htr_meta.json").write_text(
            json.dumps({"frames_total": len(names)}), encoding="utf-8")
        if finished:
            (self._run_dir() / RUN.DONE_FLAG).write_text("")
            self.alive_flag = False


class FakeBackend:
    """Бекенд, який рахує, скільки разів у нього просили машину."""

    id = "fake"
    label = "Фейкова машина"
    caps = frozenset({"rent", "cancel"})

    def __init__(self, root: Path) -> None:
        self.root = root
        self.session = FakeSession(root)
        self.acquired = 0
        self.released: list[str] = []

    def acquire(self, need: Need, *, target: str = "") -> Box:
        self.acquired += 1
        return Box(id="box-1", backend=self.id, label="фейк", cores=16,
                   vram_gb=8, gpus=1, price_usd_h=0.10,
                   meta={"host": {"host": "fake", "user": "root",
                                  "workdir": str(self.root / "work")}})

    def connect(self, box: Box) -> FakeSession:
        return self.session

    def release(self, box: Box, *, why: str = "") -> None:
        self.released.append(why)

    def find(self, box_id: str) -> Box | None:
        return self.acquire(Need(pages=0))


@pytest.fixture
def space(tmp_path: Path, monkeypatch):
    from nyshporka.core import workspace as W
    from nyshporka.setup import packs

    monkeypatch.setattr(W, "_override",
                        W.Workspace(root=tmp_path, name="тест", origin="test"))
    monkeypatch.setattr(packs, "target_dir", lambda kind: tmp_path / "_cache")
    return tmp_path


@pytest.fixture
def wired(space: Path, monkeypatch):
    """Справа, ваги й фейковий бекенд, підставлений у реєстр."""
    from nyshporka.cloud import plan as PL
    from nyshporka.htr import run as R

    case = space / "case"
    case.mkdir()
    for i in range(3):
        (case / f"{i:04d}.jpg").write_bytes(b"\0" * 64)
    model = space / "data" / "spotter" / "models" / "model_v1.pt"
    model.parent.mkdir(parents=True, exist_ok=True)
    model.write_bytes(b"\0" * 16)

    monkeypatch.setattr(R, "pick_model",
                        lambda script, second_voice=True: (model, None))
    monkeypatch.setattr(R, "case_key_for", lambda d: ("ARCH/1/2", "тест"))

    backend = FakeBackend(space / "box")
    monkeypatch.setattr(RUN, "_backend", lambda name: backend)
    # Письмо задаємо явно: без опису справи воно чесно лишається невідомим, а
    # хмарний план на «не знаю» відмовляється — це перевіряє окремий тест.
    plan = PL.build(case, backend="fake", target="fake-host", script="cyrillic")
    return plan, backend


def test_upload_needs_no_numpy_and_ships_pysar_infer(wired, monkeypatch) -> None:
    """🔴 Регресія, заміряна живцем на `gpu3060` (14.09.2026).

    `_upload_assets` раніше робила `import nyshporka.htr.runner`, щоб дістати
    шлях до файлу — а той модуль (виконується python-ом СЕРЕДОВИЩА РУШІЇВ, за
    власним docstring) тягне `numpy` top-level. `cloud`-екстра ставить лише
    `paramiko`/`boto3`, тому оркестрація падала ще до підключення до машини.
    Тут те саме моделюється блокуванням `numpy` у `sys.modules`.

    Другий інцидент у тій самій команді: без `pysar_lines_infer.py` поруч із
    `runner.py` кожна кирилична (`.pt`) сторінка йде в карантин з
    `ModuleNotFoundError`, а GPU показує 0% навантаження — мовчки, без
    жодної помилки на старті заходу.
    """
    import sys

    monkeypatch.setitem(sys.modules, "numpy", None)
    plan, backend = wired
    RUN.start(plan)
    run_dir = backend.session._run_dir()
    assert (run_dir / "runner.py").exists()
    assert (run_dir / "pysar_lines_infer.py").exists()


# ── ідемпотентність ──────────────────────────────────────────────────────────
def test_second_start_adopts_instead_of_renting_again(wired) -> None:
    """🔴 Головний тест ідемпотентності.

    Без підхоплення повторний `start` після обриву зв'язку брав би другу
    машину при живій першій — два прогони на ту саму справу, які б'ються за ті
    самі сторінки, і жодної помилки при цьому.
    """
    plan, backend = wired
    first = RUN.start(plan)
    assert backend.acquired == 1
    assert first.pid == 4242
    assert first.phase == "running"

    second = RUN.start(plan)
    assert backend.acquired == 1, "другої машини не беремо"
    assert second.run_id == first.run_id


def test_run_id_is_the_same_for_the_same_work(wired) -> None:
    """Той самий захід — те саме ім'я. Випадкове ім'я не знаходило б свого."""
    plan, _ = wired
    again = ST.run_id_for(plan.case_dir, model=plan.model.name,
                          script=plan.script, backend="fake")
    assert again == plan.run_id


def test_another_model_is_another_run(wired) -> None:
    """🔴 Читання іншою моделлю — інша робота.

    Складене в один захід, воно тихо продовжило б попереднє й видало суміш
    двох моделей за результат.
    """
    plan, _ = wired
    other = ST.run_id_for(plan.case_dir, model="інша_v9.pt",
                          script=plan.script, backend="fake")
    assert other != plan.run_id


def test_the_box_is_recorded_before_it_exists(wired, monkeypatch) -> None:
    """🔴 Намір пишеться до оренди — інакше машина стає сиротою.

    Машина, створена після запису, знайдеться навіть якщо процес помре
    наступної секунди. Створена до нього — лишається живою, невидимою й
    оплачуваною: так уже згоріло 4.4 години після смерті наглядача.
    """
    plan, backend = wired
    seen: list[str] = []

    original = backend.acquire

    def watched(need, *, target=""):
        st = ST.load(plan.run_id)
        seen.append(st.phase if st else "нічого не записано")
        return original(need, target=target)

    monkeypatch.setattr(backend, "acquire", watched)
    RUN.start(plan)
    assert seen == ["acquiring"], "фаза мусить бути на диску ДО оренди"


def test_the_tilde_is_expanded_before_anything_uses_it(wired) -> None:
    """🔴 `~/nysh-run` мусить стати справжнім шляхом до першої команди.

    Типова тека роботи задається з тильдою, а до оболонки шлях їде в лапках —
    інакше пробіл в імені теки розірвав би команду. У лапках тильда не
    розкривається: `mkdir -p '~/nysh-run'` створює теку з іменем `~` поруч із
    домівкою. Помилки при цьому немає — робота йде, файли пишуться, і
    виявляється це аж тоді, коли по них приходять руками.
    """
    plan, backend = wired
    backend.acquire = lambda need, *, target="": Box(   # type: ignore[method-assign]
        id="box-1", backend="fake", label="фейк", cores=16, vram_gb=8, gpus=1,
        meta={"host": {"host": "fake", "user": "root", "workdir": "~/nysh-run"}})
    st = RUN.start(plan)
    assert "~" not in st.remote_dir, "тильда доїхала до команд нерозкритою"
    assert st.remote_dir.startswith(FakeSession.HOME)


def test_ssh_resolve_is_pure_arithmetic_over_home() -> None:
    """Розкриття шляху перевіряється без жодної машини."""
    from nyshporka.cloud.ssh import Host, SshSession

    # ⚠ Домівка навмисно не схожа на `/home/<ім'я>`: ворота проти приватних
    # даних ловлять такий зразок як шлях із чужої машини, і вони мають рацію —
    # послаблювати їх заради зручності тесту не можна.
    session = SshSession(client=None, host=Host(name="x", user="u", host="h"))
    session._home = "/opt/nysh-home"
    assert session.resolve("~/nysh-run/справа") == "/opt/nysh-home/nysh-run/справа"
    assert session.resolve("~") == "/opt/nysh-home"
    assert session.resolve("/mnt/data/nysh") == "/mnt/data/nysh", "абсолютний — як є"


# ── порядок: забрати → звірити → відпустити ──────────────────────────────────
def test_release_refuses_before_verification(wired) -> None:
    """🔴 Гасити до звірки не можна.

    Забрати й погасити виглядає як одна дія, але між ними лежить єдина точка,
    у якій ще можна врятувати роботу: одного разу так забрали 203 сторінки з
    323 і погасили ту, на якій лежали решта 120.
    """
    plan, backend = wired
    st = RUN.start(plan)
    with pytest.raises(RUN.CloudError, match="не звірено"):
        RUN.release(st)
    assert backend.released == [], "машину не чіпали"


def test_release_goes_through_after_a_verdict(wired) -> None:
    plan, backend = wired
    st = RUN.start(plan)
    st.settle("ok")
    RUN.release(st)
    assert backend.released, "після звірки — можна"
    assert st.released is True
    assert backend.session.killed is True, "роботу зупиняють за pid"


def test_force_is_the_only_way_to_abandon(wired) -> None:
    """Кинути захід можна — але лише сказавши це вголос."""
    plan, backend = wired
    st = RUN.start(plan)
    RUN.release(st, force=True, why="кинуто свідомо")
    assert backend.released == ["кинуто свідомо"]


def test_a_finished_run_with_a_live_box_is_visible(wired) -> None:
    """🔴 Найдорожчий стан — завершена робота при живій машині.

    Тому питання ставиться саме як «чи лишилось що відпускати», а не «чи
    завершився захід».
    """
    plan, _ = wired
    st = RUN.start(plan)
    st.settle("ok")
    assert st.needs_release is True
    with pytest.raises(RuntimeError, match="тримає машину"):
        ST.remove(st.run_id)


# ── повний прохід ────────────────────────────────────────────────────────────
def test_full_pass_reads_fetches_and_verifies(wired) -> None:
    """Захід від початку до вердикту — без жодної справжньої машини."""
    from nyshporka.cloud import verify as V

    plan, backend = wired
    st = RUN.start(plan)

    pulse = RUN.poll(st)
    assert pulse.alive is True and pulse.finished is False

    backend.session.pretend_read(["0000", "0001", "0002"])
    pulse = RUN.poll(st)
    assert (pulse.pages_done, pulse.finished) == (3, True)

    RUN.fetch(st)
    got = V.verify(st.out_dir, case_dir=st.case_dir, expected_hint=st.frames_total)
    assert got.complete is True, got.detail

    meta = json.loads((Path(st.out_dir) / "_htr_meta.json").read_text("utf-8"))
    assert meta["case_key"] == "ARCH/1/2", "шифра штампується після забору"


def test_incomplete_result_is_not_called_done(wired) -> None:
    """Дві сторінки з трьох — це не «прочитано», хоч би що казав прогін."""
    from nyshporka.cloud import verify as V

    plan, backend = wired
    st = RUN.start(plan)
    backend.session.pretend_read(["0000", "0001"])
    RUN.fetch(st)
    got = V.verify(st.out_dir, case_dir=st.case_dir)
    assert got.complete is False
    assert got.missing == ["0002.jpg"]


# ── розкладка привезеного ────────────────────────────────────────────────────
def test_unpack_puts_voices_in_sibling_folders(tmp_path: Path) -> None:
    """🔴 `out-<тег>` лягає поруч, а не всередину.

    Складені в одну теку голоси перетирають один одного за іменем файла — і
    пошук потім віддає нуль знахідок без жодної помилки.
    """
    src = tmp_path / "src"
    (src / "out").mkdir(parents=True)
    (src / "out-diak_v4").mkdir()
    (src / "out" / "0001.txt").write_text("перший", encoding="utf-8")
    (src / "out-diak_v4" / "0001.txt").write_text("другий", encoding="utf-8")
    tar_path = tmp_path / "r.tar"
    with tarfile.open(tar_path, "w") as tar:
        tar.add(src / "out" / "0001.txt", arcname="out/0001.txt")
        tar.add(src / "out-diak_v4" / "0001.txt", arcname="out-diak_v4/0001.txt")

    out_dir = tmp_path / "reports" / "sprava"
    RUN.unpack(tar_path, out_dir)
    assert (out_dir / "0001.txt").read_text(encoding="utf-8") == "перший"
    sibling = out_dir.with_name("sprava-diak_v4")
    assert sibling.is_dir(), "голос мусить бути сестринською текою"
    assert (sibling / "0001.txt").read_text(encoding="utf-8") == "другий"


def test_unpack_refuses_to_escape_the_folder(tmp_path: Path) -> None:
    """🔴 Архів прийшов із чужої машини — довіряти іменам у ньому підстав немає."""
    payload = tmp_path / "evil.txt"
    payload.write_text("шкода", encoding="utf-8")
    tar_path = tmp_path / "r.tar"
    with tarfile.open(tar_path, "w") as tar:
        tar.add(payload, arcname="out/../../стороннє.txt")

    out_dir = tmp_path / "reports" / "sprava"
    RUN.unpack(tar_path, out_dir)
    assert not (tmp_path / "стороннє.txt").exists()


def test_fetch_can_be_repeated(wired) -> None:
    """Повторний забір безпечний: він перезаписує, а не падає на наявному."""
    plan, backend = wired
    st = RUN.start(plan)
    backend.session.pretend_read(["0000", "0001", "0002"])
    RUN.fetch(st)
    RUN.fetch(st)
    assert len(list(Path(st.out_dir).glob("*.txt"))) == 3


# ── реєстр бекендів ──────────────────────────────────────────────────────────
def test_a_broken_plugin_does_not_kill_the_registry(monkeypatch) -> None:
    """🔴 Чужий недописаний пакет не має забирати з собою вбудований SSH.

    Інакше один зламаний плагін відрізає головний шлях користувача — роботу зі
    своєю ж машиною.
    """
    from nyshporka.cloud import registry as REG

    def broken():
        raise RuntimeError("не зібрався")

    class FakeEP:
        name = "zzz-broken"

        def load(self):
            return broken

    monkeypatch.setattr(REG, "_from_entry_points",
                        lambda: ([], [("zzz-broken", "RuntimeError: не зібрався")]))
    reg = REG.load()
    assert reg.get("ssh") is not None, "вбудований бекенд лишається"
    assert reg.broken == [("zzz-broken", "RuntimeError: не зібрався")]


def test_a_plugin_cannot_shadow_the_builtin(monkeypatch) -> None:
    """Підмінити `ssh` стороннім пакетом не можна — це шлях до своєї машини."""
    from nyshporka.cloud import registry as REG

    class Impostor:
        id = "ssh"
        label = "чужий"
        caps = frozenset()

        def acquire(self, need, *, target=""): ...
        def connect(self, box): ...
        def release(self, box, *, why=""): ...
        def find(self, box_id): ...

    monkeypatch.setattr(REG, "_from_entry_points", lambda: ([Impostor()], []))
    reg = REG.load()
    assert reg.get("ssh").label != "чужий"
    assert any("вбудован" in why for _, why in reg.broken)


def test_a_plugin_without_release_is_refused_up_front(monkeypatch) -> None:
    """🔴 Форма перевіряється одразу, а не при першому виклику.

    Плагін без `release` виявився б інакше в найгіршу мить — коли машина вже
    орендована й тарифікується, а звільнити її нічим.
    """
    from nyshporka.cloud import registry as REG

    class Half:
        id = "half"
        label = "недороблений"
        caps = frozenset({"rent"})

        def acquire(self, need, *, target=""): ...
        def connect(self, box): ...

    class EP:
        name = "half"

        def load(self):
            return Half()

    import importlib.metadata as md

    monkeypatch.setattr(md, "entry_points", lambda group=None: [EP()])
    got, broken = REG._from_entry_points()
    assert got == [], "недороблений плагін до реєстру не потрапляє"
    assert broken and "release" in broken[0][1], "причина називається вголос"


def test_start_takes_the_owner_lock(wired) -> None:
    """Аудит 29.09.2026: `start` не брав замка власника (брав лише `go`), тож
    паралельний `start` тієї самої справи вважав чужий бокс у підготовці
    сиротою й гасив його. Зайнято — відмова без жодної дії над машинами."""
    import threading

    plan, backend = wired
    held, done = threading.Event(), threading.Event()

    def owner() -> None:
        with ST.owned(plan.run_id):
            held.set()
            done.wait(10)

    t = threading.Thread(target=owner, daemon=True)
    t.start()
    try:
        assert held.wait(10)
        with pytest.raises(RUN.RunError, match="інший процес"):
            RUN.start(plan)
        assert backend.acquired == 0 and backend.released == []
    finally:
        done.set()
        t.join(10)


def test_start_inside_go_does_not_lock_itself_out(wired) -> None:
    """Замок повторно-вхідний: `go` тримає його й кличе `start`."""
    plan, backend = wired
    with ST.owned(plan.run_id):
        st = RUN.start(plan)
    assert st.pid and backend.acquired == 1


# ── аудит 29.09.2026: код `tar` на машині й лічильник без ARG_MAX ──────────
def _tar_says(session: FakeSession, monkeypatch, rc: int, err: str = "") -> None:
    real = session.run

    def run(cmd: str, *, timeout=None, on_line=None) -> Completed:
        got = real(cmd, timeout=timeout, on_line=on_line)
        if "tar -cf result.tar" in cmd:
            return Completed(rc=rc, out="", err=err)
        return got

    monkeypatch.setattr(session, "run", run)


def test_a_failed_tar_on_the_box_is_not_taken_for_a_result(wired, monkeypatch) -> None:
    """Повний диск: `result.tar` існує, але обрізаний. Доти він їхав додому,
    а далі — «неповно» і гасіння разом із текстами на машині."""
    plan, backend = wired
    st = RUN.start(plan)
    backend.session.pretend_read(["0000", "0001", "0002"])
    _tar_says(backend.session, monkeypatch, 2,
              "tar: out/0002.txt: Cannot write: No space left on device")
    with pytest.raises(RUN.ResultNotPacked, match="No space left"):
        RUN.fetch(st)
    assert not list(Path(st.out_dir).glob("*.txt")), "обрізаний архів не розпаковано"


def test_tar_rc_1_is_only_a_warning(wired, monkeypatch) -> None:
    """GNU tar: 1 — «файл змінився під час читання», архів цілий."""
    plan, backend = wired
    st = RUN.start(plan)
    backend.session.pretend_read(["0000", "0001", "0002"])
    _tar_says(backend.session, monkeypatch, 1, "tar: out: file changed as we read it")
    RUN.fetch(st)
    assert len(list(Path(st.out_dir).glob("*.txt"))) == 3


def test_the_page_counter_does_not_expand_a_glob(wired, monkeypatch) -> None:
    """`ls out/*.txt` на десятках тисяч сторінок упирається в ARG_MAX."""
    import re

    plan, backend = wired
    st = RUN.start(plan)
    seen: list[str] = []
    real = backend.session.run

    def run(cmd: str, *, timeout=None, on_line=None) -> Completed:
        seen.append(cmd)
        return real(cmd, timeout=timeout, on_line=on_line)

    monkeypatch.setattr(backend.session, "run", run)
    RUN.poll(st)
    cmd = next(c for c in seen if "echo pages=" in c)
    assert re.search(r"\S*\*\.txt(?!')", cmd) is None, cmd
    assert "find " in cmd and "-name '*.txt'" in cmd


def test_a_host_built_for_an_old_kraken_is_rebuilt_not_trusted() -> None:
    """🔴 «Імпортується» ≠ «готове»: хост, зібраний під старий пін kraken,
    імпортується так само, і без звірки версії `nysh cloud run` пішов би на ньому
    читати — а раннер там не стартує."""
    from nyshporka.cloud import run as CR

    class _Sess:
        def resolve(self, p: str) -> str:
            return p

        def run(self, cmd: str, timeout: float = 0.0):
            class _R:
                out = "OK 7.0.2 2.10.0 True"
            return _R()

    got = CR.engine_state(_Sess(), "work/run")  # type: ignore[arg-type]
    assert not got.ready and "7.0.2" in got.detail


# ── забір кадрів машиною: стелі curl і звірка розміру ───────────────────────
class _CurlBox:
    def __init__(self, size: int) -> None:
        self.size, self.cmds = size, []

    def run(self, cmd: str, *, timeout=None, on_line=None) -> Completed:
        self.cmds.append((cmd, timeout))
        return Completed(rc=28 if self.size < 1000 else 0, out=str(self.size))


def test_curl_on_the_box_has_its_own_ceilings() -> None:
    """🔴 Без `--max-time` curl, що завис, жив на машині й після того, як ми
    перестали чекати; без порогу застою — їв оплачену годину по краплі."""
    from nyshporka.cloud import transfer as T

    box = _CurlBox(1000)
    T.fetch_to_box(box, "https://r2.example/case.tar?sig=x", "/w", timeout=600,  # type: ignore[arg-type]
                   expect_bytes=1000)
    cmd, timeout = box.cmds[0]
    assert "timeout -k 10 540 curl " in cmd, "стеля на весь curl із повторами"
    assert "--max-time 540" in cmd and "--retry-max-time 540" in cmd and timeout == 600
    assert f"--speed-limit {T.STALL_BPS} --speed-time {T.STALL_SEC}" in cmd


def test_a_truncated_download_on_the_box_is_refused() -> None:
    from nyshporka.cloud import transfer as T

    with pytest.raises(T.TransferError, match="не цілим: 400 байт із 1000"):
        T.fetch_to_box(_CurlBox(400), "https://r2.example/case.tar", "/w",  # type: ignore[arg-type]
                       expect_bytes=1000)


def test_a_failure_right_after_acquire_still_releases(wired, monkeypatch) -> None:
    """🔴 Між орендою й `connect` теж є кроки (запис стану, попередження про
    ціну). Виняток там раніше виходив повз `release`: машина тарифікувалась."""
    plan, backend = wired
    real = ST.RunState.note

    def note(self, kind, detail):
        if kind == "acquired":
            raise KeyboardInterrupt
        return real(self, kind, detail)

    monkeypatch.setattr(ST.RunState, "note", note)
    with pytest.raises(KeyboardInterrupt):
        RUN.start(plan)
    assert backend.acquired == 1 and backend.released == ["cancelled"]
    st = ST.load(plan.run_id)
    assert st is not None and st.box.get("id") == "box-1" and st.released


def test_retry_failure_before_state_reset_still_releases(wired, monkeypatch) -> None:
    """Повтор заходу: запис ще каже `released=True` про попередню машину. Збій
    до того, як стан скинуто, не має зробити нову машину невидимою для гасіння."""
    from nyshporka.cloud.base import Box

    plan, backend = wired
    monkeypatch.setattr(backend, "connect", lambda box: (_ for _ in ()).throw(OSError("ssh")))
    with pytest.raises(OSError):
        RUN.start(plan)
    st = ST.load(plan.run_id)
    assert st is not None and st.released and backend.released == ["failed:acquiring"]

    real = Box.as_dict
    calls = {"n": 0}

    def as_dict(self):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        if calls["n"] == 1:
            raise KeyboardInterrupt
        return real(self)

    monkeypatch.setattr(Box, "as_dict", as_dict)
    with pytest.raises(KeyboardInterrupt):
        RUN.start(plan)
    assert backend.acquired == 2 and backend.released == ["failed:acquiring", "cancelled"]
