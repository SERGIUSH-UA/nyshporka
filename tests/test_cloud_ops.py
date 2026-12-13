"""☁️ Хмара як операції консолі — без мережі, без наглядача і без грошей.

🔴 `GO.go` тут ніде не викликається по-справжньому: навіть сухий прогін
відчепленого шляху ходить до наглядача. Операцію перевіряємо шпигуном на місці
`GO.go` — що вона йому передає, — а сам захід покривають `test_cloud_go` і
`test_cloud_supervised`. Головне: без `run=true` оренди не буває.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from test_cloud_go import space  # noqa: F401  (фікстура простору)

from nyshporka import ops as O
from nyshporka.cloud import control as CTL
from nyshporka.cloud import go as GO
from nyshporka.cloud import state as ST


def _spy_go(monkeypatch: pytest.MonkeyPatch, **res: Any) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    def fake(case: Any, **kw: Any) -> GO.GoResult:
        calls.append({"case": case, **kw})
        return GO.GoResult(**{"verdict": "dry_run", **res})

    monkeypatch.setattr(GO, "go", fake)
    return calls


def _run(run_id: str, **kw: Any) -> ST.RunState:
    st = ST.RunState(run_id=run_id, case_dir="/x/sprava", backend="fake", **kw)
    ST.save(st)
    return st


def test_go_without_run_is_only_a_dry_run(space: Path, monkeypatch) -> None:  # noqa: F811
    calls = _spy_go(monkeypatch, launch="needs_confirm", fork_low=0.4, fork_high=1.1)
    env = O.call("cloud.go", {"case": ["TEST/1/1/1"]})
    assert env.ok and env.data["verdict"] == "dry_run"
    assert calls[0]["dry_run"] is True and calls[0]["confirm"] is False
    assert env.data["launch"] == "needs_confirm"
    assert "confirm=true" in env.next[0].why


def test_go_with_run_rents_and_passes_the_human_permission(space: Path,  # noqa: F811
                                                           monkeypatch) -> None:
    calls = _spy_go(monkeypatch, verdict="detached")
    env = O.call("cloud.go", {"case": ["TEST/1/1/1"], "run": True, "confirm": True,
                              "budget": 2.5})
    assert env.ok
    assert (calls[0]["dry_run"], calls[0]["confirm"], calls[0]["budget"]) == (False, True, 2.5)


def test_go_refusal_is_a_failed_envelope_with_the_result(space: Path,  # noqa: F811
                                                         monkeypatch) -> None:
    _spy_go(monkeypatch, verdict="no_credit", why="бракує балансу")
    env = O.call("cloud.go", {"case": ["TEST/1/1/1"], "run": True})
    assert not env.ok and "бракує балансу" in env.error
    assert env.data["verdict"] == "no_credit"


def test_state_lists_live_first_and_counts_money(space: Path) -> None:  # noqa: F811
    now = time.time()
    _run("old", phase="done", released=True)
    live = _run("burning", phase="running", bills=True,
                box={"price_usd_h": 0.5})
    live.rent_started = now - 3600
    ST.save(live)
    env = O.call("cloud.state", {"limit": 1})
    ids = [r["run_id"] for r in env.data["runs"]]
    assert ids == ["burning"], "живий — завжди, навіть понад межу"
    row = env.data["runs"][0]
    assert row["phase_human"] == "читає" and row["needs_release"]
    assert row["spent_usd"] == pytest.approx(0.5, abs=0.01)
    assert env.data["live"] == 1 and env.data["total"] == 2
    assert any(w.code == "needs_release" for w in env.warnings)
    one = O.call("cloud.state", {"run_id": "old"}).data
    assert one["runs"][0]["run_id"] == "old" and one["live"] == 0
    assert not O.call("cloud.state", {"run_id": "нема"}).ok


def test_stop_and_fetch_name_the_run_or_refuse(space: Path, monkeypatch) -> None:  # noqa: F811
    assert "жодного заходу" in O.call("cloud.stop", {}).error
    _run("a", phase="running")
    _run("b", phase="running")
    assert "кілька" in O.call("cloud.stop", {}).error, "не «візьму перший»"
    stopped: list[tuple[str, bool]] = []
    monkeypatch.setattr(CTL, "stop", lambda st, force=False, on_line=None:
                        stopped.append((st.run_id, force)) or CTL.Stopped(ok=True, detached=False))
    env = O.call("cloud.stop", {"run_id": "b", "force": True})
    assert env.ok and stopped == [("b", True)]


def test_fetch_of_a_detached_run_is_refused(space: Path) -> None:  # noqa: F811
    _run("d", phase="running", supervisor="sess-1")
    env = O.call("cloud.fetch", {"run_id": "d"})
    assert not env.ok and "наглядач sess-1" in env.error


def test_stop_reports_a_killed_supervisor_as_a_live_machine(space: Path,  # noqa: F811
                                                            monkeypatch) -> None:
    _run("k", phase="running", supervisor="sess-2")
    monkeypatch.setattr(CTL, "stop", lambda st, force=False, on_line=None: CTL.Stopped(
        ok=True, detached=True, killed=True, machine="42"))
    env = O.call("cloud.stop", {"run_id": "k", "force": True})
    assert env.ok and any(w.code == "machine_alive" and "42" in w.text
                          for w in env.warnings)


# ── відчеплені заходи: перелік питає наглядачів ──────────────────────────────
_DONE = {"phase": "finished", "verdict": "ok", "human_action_required": False,
         "why": "2 справ прогнано повністю за $0.02", "budget": {"spent_usd": 0.02}}


def _ask(monkeypatch: pytest.MonkeyPatch, answer: Any) -> list[str]:
    from nyshporka.cloud import supervised as SUP

    asked: list[str] = []

    def fake(session: str, *, timeout: float | None = None) -> dict[str, Any]:
        asked.append(session)
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(SUP, "state_of_session", fake)
    return asked


def test_state_closes_detached_runs_the_supervisor_finished(space: Path,  # noqa: F811
                                                            monkeypatch) -> None:
    """🔴 Перелік закриває записи, чий наглядач уже доповів підсумок.

    Доти записи закривались лише запитом одного заходу чи повторним запуском
    справи, і 4336 завершених заходів стояли «читає» (22.10.2026).
    """
    for rid in ("a", "b"):
        _run(rid, phase="running", supervisor="htr-q-1", siblings=["a", "b"])
    asked = _ask(monkeypatch, _DONE)
    d = O.call("cloud.state", {}).data
    assert asked == ["htr-q-1"], "сесію питають раз на всі її справи"
    assert d["live"] == 0 and d["settled"] == 2
    assert {ST.load(r).phase for r in ("a", "b")} == {"done"}
    assert not ST.load("a").needs_release


def test_silent_supervisor_keeps_the_run_open(space: Path, monkeypatch) -> None:  # noqa: F811
    """Мовчання наглядача — не «завершено»: машина може працювати."""
    _run("a", phase="running", supervisor="htr-q-1")
    _ask(monkeypatch, {})
    d = O.call("cloud.state", {}).data
    assert d["live"] == 1 and ST.load("a").phase == "running"


def test_without_a_supervisor_program_the_list_says_so(space: Path,  # noqa: F811
                                                       monkeypatch) -> None:
    """Спитати нічим (у середовищі немає пакета оренди) — попередження, не тиша."""
    from nyshporka.cloud import supervised as SUP

    _run("a", phase="running", supervisor="htr-q-1")
    _ask(monkeypatch, SUP.SupervisorMissing("наглядача немає"))
    env = O.call("cloud.state", {})
    assert env.data["live"] == 1
    assert any(w["code"] == "supervisor_unreachable" for w in env.as_dict()["warnings"])


# ── 24.11.2026: закриття за віком і консольний перелік ──────────────────────
_OLD = time.time() - 80 * 3600


def test_old_run_of_a_silent_supervisor_is_closed_by_age(space: Path,  # noqa: F811
                                                         monkeypatch) -> None:
    """Наглядач мовчить, а захід старший за 72 год — завершений (слово дослідника
    03.11.2026). Вердикту не вигадуємо."""
    _run("old", phase="running", supervisor="htr-gone-1", started=_OLD)
    _run("young", phase="running", supervisor="htr-gone-2")
    _ask(monkeypatch, {})
    d = O.call("cloud.state", {}).data
    old, young = ST.load("old"), ST.load("young")
    assert old.phase == "done" and old.verdict == ""
    assert any(i["kind"] == "closed_by_age" for i in old.incidents)
    assert young.phase == "running"
    assert d["aged"] == 1 and d["live"] == 1


def test_supervisor_that_still_works_keeps_an_old_run_open(space: Path,  # noqa: F811
                                                           monkeypatch) -> None:
    """🔴 Черга на сотні справ законно йде понад три доби: відповідь «працюю»
    сильніша за вік."""
    _run("q236", phase="running", supervisor="htr-q236", started=_OLD)
    _ask(monkeypatch, {"phase": "running", "verdict": ""})
    O.call("cloud.state", {})
    assert ST.load("q236").phase == "running"


def test_nothing_is_closed_by_age_when_supervisor_cannot_be_asked(space: Path,  # noqa: F811
                                                                  monkeypatch) -> None:
    """Спитати нічим — мовчання наше, а не наглядача: за віком не закриваємо."""
    from nyshporka.cloud import supervised as SUP

    _run("old", phase="running", supervisor="htr-q-1", started=_OLD)
    _ask(monkeypatch, SUP.SupervisorMissing("наглядача немає"))
    O.call("cloud.state", {})
    assert ST.load("old").phase == "running"


def test_console_state_settles_before_listing(space: Path, monkeypatch) -> None:  # noqa: F811
    """🔴 24.11.2026: консольний `nysh cloud state` (і `--all`) наглядачів не
    питав, тож 2277 завершених заходів стояли «читає», а без аргументу команда
    відмовляла переліком «незавершених кілька»."""
    from typer.testing import CliRunner

    from nyshporka.cloud import cli as C

    for rid in ("a", "b"):
        _run(rid, phase="running", supervisor="htr-q-1", siblings=["a", "b"])
    _run("c", phase="running", supervisor="htr-q-2", started=_OLD)
    sessions = {"htr-q-1": _DONE, "htr-q-2": {}}
    asked: list[str] = []

    def fake(session: str, *, timeout: float | None = None) -> dict[str, Any]:
        asked.append(session)
        return sessions[session]

    from nyshporka.cloud import supervised as SUP

    monkeypatch.setattr(SUP, "state_of_session", fake)
    got = CliRunner().invoke(C.app, ["state", "--all"])
    assert got.exit_code == 0, got.output
    assert sorted(asked) == ["htr-q-1", "htr-q-2"]
    assert {ST.load(r).phase for r in ("a", "b", "c")} == {"done"}
    assert "закрито заходів: 2" in got.output and "1 за віком" in got.output
    assert ST.load("a").verdict == "ok"


def test_a_supervisor_that_times_out_is_not_silence(space: Path, monkeypatch) -> None:  # noqa: F811
    """🔴 Таймаут — не «стану немає»: живий наглядач на завантаженій машині
    відповідає повільно, а закритий запис `find_live` уже не бачить."""
    import subprocess

    _run("old", phase="running", supervisor="htr-slow", started=_OLD)
    _ask(monkeypatch, subprocess.TimeoutExpired(["gpurunner"], 20))
    O.call("cloud.state", {})
    assert ST.load("old").phase == "running"


def test_settling_keeps_the_text_store_fresh(space: Path, monkeypatch) -> None:  # noqa: F811
    """🔴 24.11.2026: підпис проєкту в меті прогону міняв штамп свіжості, і 852
    закриті записи дали 1224 «застарілі» прогони. Хто закриває — той і доганяє."""
    import json

    from nyshporka.cloud import supervised as SUP

    out = space / "reports" / "htr" / "spr-1"
    out.mkdir(parents=True)
    (out / "_htr_meta.json").write_text(json.dumps({"pages": {}}), encoding="utf-8")
    _run("a", phase="running", supervisor="htr-q-1", out_dir=str(out))
    _ask(monkeypatch, _DONE)
    got: list[list[Path]] = []
    monkeypatch.setattr(SUP, "_restore_freshness", lambda dirs: got.append(list(dirs)) or 1)
    O.call("cloud.state", {})
    assert got == [[out]]
    assert "project" in json.loads((out / "_htr_meta.json").read_text(encoding="utf-8"))


# ── живі заходи без перебору всієї історії ──────────────────────────────────
def test_live_skips_closed_records_by_index_but_never_hides_a_live_one(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """🔴 13 159 записів розбирались на кожен `cloud go`/`cloud state` (4 с).

    Індекс пропускає лише незмінені НЕживі записи; захід, який після закриття
    знову взяв машину (той самий `run_id` — справа й модель), живий одразу.
    """
    for i in range(5):
        _run(f"old{i}", phase="done", released=True)
    burning = _run("burning", phase="running", bills=True, box={"id": "b1"})
    assert [s.run_id for s in ST.live()] == ["burning"]

    loads: list[str] = []
    real = ST.load
    monkeypatch.setattr(ST, "load", lambda rid: loads.append(rid) or real(rid))
    assert [s.run_id for s in ST.live()] == ["burning"]
    assert sorted(loads) == ["burning"], "закриті й незмінені не розбираються вдруге"

    again = real("old3")
    assert again is not None
    again.phase, again.released, again.bills = "acquiring", False, True
    again.box = {"id": "b2"}
    ST.save(again)
    assert {s.run_id for s in ST.live()} == {"burning", "old3"}

    burning.released, burning.phase = True, "done"
    ST.save(burning)
    assert {s.run_id for s in ST.live()} == {"old3"}


def test_live_survives_a_broken_index(space: Path) -> None:  # noqa: F811
    _run("a", phase="done", released=True)
    _run("b", phase="running")
    ST.live()
    (ST.runs_dir() / ST.LIVE_INDEX).write_text("{не json", encoding="utf-8")
    assert [s.run_id for s in ST.live()] == ["b"]
    import json

    assert isinstance(json.loads((ST.runs_dir() / ST.LIVE_INDEX).read_text(encoding="utf-8")),
                      dict), "побитий індекс переписано цілим"


def test_state_of_one_run_does_not_read_the_others(space: Path,  # noqa: F811
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    for i in range(3):
        _run(f"x{i}", phase="done", released=True)
    loads: list[str] = []
    real = ST.load
    monkeypatch.setattr(ST, "load", lambda rid: loads.append(rid) or real(rid))
    one = O.call("cloud.state", {"run_id": "x1"}).data
    assert one["live"] == 0 and loads == ["x1"]
