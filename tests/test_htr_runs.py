"""🚦 Реєстр живих прогонів: чи стає друга справа в чергу.

Скарга, з якої це написано: «запустив дві справи — вони почались паралельно, а
не стали чергою». У застосунку черга була, у командному рядку — ні, і саме
командний рядок несе довгу роботу: прогін ставлять на ніч, часто по ssh.

🔴 Головне, що тут доводиться, — реєстр розрізняє ЧУЖУ справу й ШАРД своєї.
Якби він цього не робив, лікування було б гіршим за хворобу: шардинг однієї
справи (штатний спосіб її прочитати) перестав би працювати взагалі.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest


@pytest.fixture
def space(tmp_path: Path):
    from nyshporka.core import workspace as W

    (tmp_path / "nyshporka.toml").write_text("[workspace]\nschema = 1\n",
                                             encoding="utf-8")
    W.reset()
    W.use(W.Workspace(root=tmp_path, name="тест", origin="test"))
    yield tmp_path
    W.reset()


def test_a_foreign_case_is_seen_as_busy(space) -> None:
    from nyshporka.htr import runs as R

    R.register(os.getpid(), case="spr-100", case_key="DAHMO/315/100")
    assert [r.case for r in R.others("spr-200")] == ["spr-100"]


def test_another_shard_of_the_same_case_is_not_a_conflict(space) -> None:
    """🔴 Інакше правка вбила б шардинг — те, чим прогін і прискорюють."""
    from nyshporka.htr import runs as R

    R.register(os.getpid(), case="spr-100", shard="1/3")
    assert R.others("spr-100") == []


def test_a_dead_entry_is_reaped_by_start_time(space) -> None:
    """🔴 PID перевикористовується, тож сама наявність номера нічого не варта.

    Запис із ЖИВИМ pid, але чужим часом старту, мусить зникнути: інакше через
    тиждень мертвий прогін блокував би справу, бо його номер дістався комусь
    іншому.
    """
    from nyshporka.htr import runs as R

    R.register(os.getpid(), case="spr-100", created=1.0)
    assert R.alive() == []
    assert R.others("spr-200") == []


def test_the_registry_file_is_cleaned_not_just_filtered(space) -> None:
    """Реап пише на диск, а не лише ховає рядок із відповіді."""
    import json

    from nyshporka.htr import runs as R

    R.register(os.getpid(), case="spr-100", created=1.0)
    R.alive()
    assert json.loads(R.path().read_text(encoding="utf-8")) == []


def test_dropping_frees_the_case(space) -> None:
    from nyshporka.htr import runs as R

    R.register(os.getpid(), case="spr-100")
    assert R.others("spr-200")
    R.drop(os.getpid())
    assert R.others("spr-200") == []


def test_one_pid_holds_one_row(space) -> None:
    """Повторна реєстрація того самого процесу не множить рядків."""
    from nyshporka.htr import runs as R

    R.register(os.getpid(), case="spr-100")
    R.register(os.getpid(), case="spr-101")
    assert [r.case for r in R.alive()] == ["spr-101"]


def test_a_broken_row_does_not_kill_the_registry(space) -> None:
    """⚠ Битий рядок мусить зникнути мовчки, а не завалити прогін.

    Реєстр — службовий файл; якби його пошкодження спиняло читання, він став би
    новим джерелом відмов замість запобіжника.
    """
    from nyshporka.htr import runs as R

    R.path().parent.mkdir(parents=True, exist_ok=True)
    R.path().write_text('[{"pid": "хто"}, {"нема": 1}]', encoding="utf-8")
    assert R.alive() == []


def test_no_registry_means_nothing_is_running(space) -> None:
    from nyshporka.htr import runs as R

    assert R.alive() == []
    assert R.others("spr-1") == []


def test_the_label_names_the_case_for_a_human(space) -> None:
    """Відмова мусить називати, ЧИМ зайнято, а не просто «зайнято»."""
    from nyshporka.htr import runs as R

    R.register(os.getpid(), case="spr-100", case_key="ДАХмО 315-1-100",
               shard="2/3")
    got = R.others("spr-200")[0].label()
    assert "ДАХмО 315-1-100" in got
    assert "2/3" in got
    assert str(os.getpid()) in got


_HAMMER = r"""
import json, os, sys
from pathlib import Path
from nyshporka.core import workspace as W
W.use(W.Workspace(root=Path(sys.argv[1]), name="t", origin="test"))
from nyshporka.htr import runs as R
me, errors, lost = os.getpid(), [], 0
for _ in range(int(sys.argv[2])):
    for step in (lambda: R.register(me, case="spr-1", shard="1/2"),
                 R.alive,
                 lambda: R.register(2**22 + 7, case="dead", created=1.0),
                 R.alive):
        try:
            step()
        except Exception as e:
            errors.append(repr(e))
    try:
        if me not in [r.pid for r in R.alive()]:
            lost += 1
    except Exception as e:
        errors.append(repr(e))
print(json.dumps({"errors": errors[:3], "n_errors": len(errors), "lost": lost}))
"""


def test_parallel_shards_neither_crash_nor_lose_each_other(space) -> None:
    """🔴 Два шарди однієї справи стартують разом і обидва пишуть реєстр.

    Без замка на всю операцію «прочитав → змінив → записав» на Windows другий
    падав на `replace()` з WinError 5 (звіт користувача 28.09.2026, справа
    127-1015-473), а там, де не падав, затирав запис першого: живий прогін
    зникав з реєстру, і чужа справа могла стати поруч. Мертвий запис у циклі —
    щоб `alive()` теж писав, як у бою.
    """
    import json
    import subprocess
    import sys

    procs = [subprocess.Popen([sys.executable, "-c", _HAMMER, str(space), "60"],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, encoding="utf-8")
             for _ in range(3)]
    got = []
    for p in procs:
        out, err = p.communicate(timeout=120)
        assert p.returncode == 0, err
        got.append(json.loads(out.strip().splitlines()[-1]))
    assert [g["n_errors"] for g in got] == [0, 0, 0], [g["errors"] for g in got]
    assert [g["lost"] for g in got] == [0, 0, 0]


def test_same_folder_name_in_two_archives_is_two_cases(space) -> None:
    """🔴 Ім'я теки неунікальне: `spr-145` двох архівів — дві справи (саме тому
    `htr.runname` дописує архів до імені прогону). Реєстр живих розрізняв їх лише
    за іменем: друга справа вважалась шардом першої й стартувала поруч на тій
    самій карті."""
    from nyshporka.htr import runs as R

    R.register(os.getpid(), case="spr-145", case_dir="D:/raw/cdiak_2/spr-145")
    busy = R.others("spr-145", "D:/raw/cdiak_224/spr-145")
    assert [r.case_dir for r in busy] == ["D:/raw/cdiak_2/spr-145"]
    # шард тієї самої справи — і з іншим записом шляху (регістр, роздільники, /pages)
    assert R.others("spr-145", r"d:\RAW\cdiak_2\spr-145\pages") == []


def test_rows_written_before_the_path_field_still_match_by_name(space) -> None:
    """Реєстр, записаний старою версією (без `case_dir`), не ламається: такий рядок
    розрізняє справу за іменем теки, як і було."""
    import json

    from nyshporka.htr import runs as R

    R.path().parent.mkdir(parents=True, exist_ok=True)
    R.path().write_text(json.dumps([{"pid": os.getpid(), "created": R.process_started(),
                                     "case": "spr-100", "case_key": "", "shard": "",
                                     "since": 0.0}]), encoding="utf-8")
    assert len(R.alive()) == 1
    assert R.others("spr-100", "D:/raw/x/spr-100") == []
    assert [r.case for r in R.others("spr-200", "D:/raw/x/spr-200")] == ["spr-100"]


def test_read_stop_does_not_stop_a_namesake_case(space, monkeypatch) -> None:
    """🔴 `read.stop spr-145` гасив читання обох однойменних справ."""
    from nyshporka import ops_reading as O
    from nyshporka.htr import runs as R
    from nyshporka.htr import session as SS

    R.register(os.getpid(), case="spr-145", case_dir="D:/raw/cdiak_2/spr-145")
    R.register(os.getpid() + 100000, case="spr-145", case_dir="D:/raw/cdiak_224/spr-145",
               created=0.0)
    monkeypatch.setattr(R, "alive", lambda: [r for r in (R._row(d) for d in R._read(R.path()))
                                             if r is not None])
    killed: list[int] = []
    monkeypatch.setattr(SS, "kill_tree", lambda pid: killed.append(pid) or [])
    monkeypatch.setattr("nyshporka.core.lock.process_alive", lambda pid, created: True)

    env = O.read_stop(O.ReadStopArgs(case="spr-145"))
    assert not env.ok and killed == [], "однойменні справи не розрізнено"
    env = O.read_stop(O.ReadStopArgs(case="D:/raw/cdiak_224/spr-145"))
    assert env.ok and killed == [os.getpid() + 100000]


def test_a_relative_path_of_the_same_case_is_the_same_case(space, monkeypatch) -> None:
    """Той самий шард, названий відносним шляхом, — не чужа справа."""
    from nyshporka.htr import runs as R

    (space / "raw" / "spr-7").mkdir(parents=True)
    R.register(os.getpid(), case="spr-7", case_dir=space / "raw" / "spr-7")
    monkeypatch.chdir(space)
    assert R.others("spr-7", "raw/spr-7") == []
