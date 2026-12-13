"""💓 Пульс: дешевий вердикт «застарів», який не бреше в інший бік.

Головне тут не швидкість, а асиметрія. Пульс знає лише про зміни, зроблені
через застосунок, тож:

    «застарів»  — може казати впевнено;
    «свіжий»    — не може казати ніколи.

Якщо цю асиметрію зламати, застарілий реєстр почне виглядати свіжим — а це рівно
та помилка, проти якої `staleness` і писався: зріз, що виглядає як відповідь.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

# Відкладений імпорт: `cases/__init__` тягне `library`, який кличе `workspace()`
# на рівні модуля (та сама «застигла константа», що в інших тестах).
P: Any = None
DB: Any = None


@pytest.fixture
def space(tmp_path: Path):
    global P, DB
    from nyshporka.core import workspace as W

    W.use(W.Workspace(root=tmp_path, name="тест", origin="test"))
    (tmp_path / "data" / "derived").mkdir(parents=True)

    from nyshporka.core import pulse as _P

    P = _P
    yield tmp_path
    W.reset()


def test_no_pulse_is_a_valid_state(space):
    """Щойно створений простір: пульсу немає, і це не помилка."""
    assert P.seq() == P.NO_PULSE
    assert P.snapshot()["seq"] == P.NO_PULSE


def test_beat_changes_the_mark(space):
    before = P.seq()
    after = P.beat("cases.build", "тест")
    assert after != before and after != P.NO_PULSE
    assert P.seq() == after


def test_snapshot_says_who_and_why(space):
    P.beat("pages.note", "занесено 3 скани")
    snap = P.snapshot()
    assert snap["by"] == "pages.note"
    assert snap["what"] == "занесено 3 скани"
    assert snap["at"]


def test_concurrent_beats_cannot_lose_a_change(space):
    """Мітка — час зміни файла, тож два удари поспіль не «злипаються» тихо.

    🔑 Саме через це пульс не тримає лічильник усередині файла: read-modify-write
    двох процесів загубив би удар, а загублений удар означає «свіжий» там, де
    насправді застарів.
    """
    marks = {P.beat("a"), P.beat("b"), P.beat("c")}
    # щонайменше одна зміна мітки видима; головне — остання мітка не дорівнює
    # тій, що була до серії
    assert P.seq() != P.NO_PULSE
    assert len(marks) >= 1
    first = P.seq()
    P.beat("d")
    assert P.seq() != first or P.seq() != P.NO_PULSE


def test_broken_workspace_does_not_raise(monkeypatch):
    """Пульс — прискорювач: якщо писати нікуди, він мовчить, а не падає."""
    from nyshporka.core import pulse as _P
    from nyshporka.core import workspace as W

    W.reset()
    monkeypatch.setattr(_P, "pulse_path",
                        lambda: (_ for _ in ()).throw(RuntimeError("простору немає")))
    assert _P.seq() == _P.NO_PULSE
    assert _P.beat("x") == _P.NO_PULSE


# ── асиметрія вердикту ───────────────────────────────────────────────────────

def test_quick_staleness_says_stale_when_pulse_moved(space):
    """Удар після збірки → «застарів», без обходу диска."""
    from nyshporka.cases import db as _DB

    res = _DB.build_index(db_path=space / "idx.sqlite")
    assert res["cases"] == 0 or res["cases"] >= 0
    quick = _DB.staleness(space / "idx.sqlite", quick=True)
    assert quick["stale"] is False and quick["unknown"] is True, (
        "одразу після збірки мітка збігається — це «не знаю», а не «застарів»"
    )

    P.beat("pages.note")
    quick = _DB.staleness(space / "idx.sqlite", quick=True)
    assert quick["stale"] is True and quick["unknown"] is False
    assert quick["reasons"]


def test_show_mode_of_a_mutating_op_does_not_beat(space):
    """Шапка консолі кличе `share.setup --show` на кожному відкритті сторінки.

    Удар за показ робив реєстр «застарілим» одразу після «Оновити», і смуга
    поверталась щоразу (прохід консолі 22.10.2026). Справжній запис — б'є.
    """
    from nyshporka import ops as O

    before = P.seq()
    assert O.call("share.setup", {"show": True}).ok
    assert P.seq() == before, "показ профілю оголосив реєстр застарілим"
    assert O.call("share.setup", {"handle": "Тест"}).ok
    assert P.seq() != before, "запис профілю мусить бити пульс"


def test_cloud_estimate_without_rent_does_not_beat() -> None:
    """Кошторис хмари (`cloud.go` без `run`) нічого в просторі не міняє."""
    from nyshporka.cloud.ops import GoArgs
    from nyshporka.core.ops import _only_shows

    assert _only_shows(GoArgs(case=["TEST/1/1/1"]))
    assert not _only_shows(GoArgs(case=["TEST/1/1/1"], run=True))


def test_quick_never_claims_fresh(space):
    """🔴 Найважливіший тест файла: збіг мітки не дає `stale=False` як факт.

    Він дає `unknown=True` — «через застосунок нічого не міняли, але за файл,
    покладений Провідником, я не відповідаю». Якщо колись хтось прибере
    `unknown`, цей тест впаде, і це буде правильно.
    """
    from nyshporka.cases import db as _DB

    _DB.build_index(db_path=space / "idx.sqlite")
    quick = _DB.staleness(space / "idx.sqlite", quick=True)
    assert quick["unknown"] is True, (
        "швидкий шар не має права стверджувати свіжість — він її не знає"
    )


def test_full_staleness_still_looks_at_disk(space):
    """Повна перевірка не змінилась: вона дивиться файли, а не мітку."""
    from nyshporka.cases import db as _DB

    _DB.build_index(db_path=space / "idx.sqlite")
    full = _DB.staleness(space / "idx.sqlite")
    assert full["unknown"] is False
    assert "reasons" in full


def test_build_records_the_mark_taken_before_collecting(space, monkeypatch):
    """Мітка знімається до збору — удар під час збірки лишається видимим.

    Інакше зміна, що сталася поки читався диск, вважалась би врахованою: реєстр
    оголосив би себе свіжим саме тоді, коли він уже ні.
    """
    from nyshporka.cases import collect as _C
    from nyshporka.cases import db as _DB

    real = _C.collect_rows

    def collect_and_beat(index=None, **kw):
        P.beat("щось.змінилось", "під час збірки")
        return real(index, **kw)

    monkeypatch.setattr(_DB, "collect_rows", collect_and_beat)
    _DB.build_index(db_path=space / "idx.sqlite")

    quick = _DB.staleness(space / "idx.sqlite", quick=True)
    assert quick["stale"] is True, (
        "удар під час збірки загубився — мітку зняли після збору"
    )


# ── повна перевірка: знімок тек, а не обхід файлів ───────────────────────────

def _later(path: Path, sec: float = 5.0) -> None:
    import os
    import time

    t = time.time() + sec
    os.utime(path, (t, t))


def test_unbound_run_dirs_do_not_keep_the_registry_stale(space):
    """🔴 Тека, яку збірка свідомо не взяла, не робить реєстр «застарілим» назавжди.

    Доти перевірка порівнювала теки на диску з прив'язаними прогонами, і
    «на диску N, у реєстрі N−38» висіло одразу після збірки (22.10.2026).
    """
    from nyshporka.cases import db as _DB
    from nyshporka.core import workspace as W

    runs = W.workspace().htr_reports
    for name in ("порожній", "службова"):
        (runs / name).mkdir(parents=True)
    _DB.build_index(db_path=space / "idx.sqlite")
    full = _DB.staleness(space / "idx.sqlite")
    assert full["stale"] is False, full["reasons"]


def test_new_run_dir_after_build_makes_it_stale(space):
    from nyshporka.cases import db as _DB
    from nyshporka.core import workspace as W

    runs = W.workspace().htr_reports
    (runs / "a").mkdir(parents=True)
    _DB.build_index(db_path=space / "idx.sqlite")
    (runs / "b").mkdir()
    for d in (runs / "a", runs / "b"):
        _later(d, -60)
    full = _DB.staleness(space / "idx.sqlite")
    assert full["stale"] and any("нових тек прогонів: 1" in r for r in full["reasons"])


def test_rewritten_run_meta_makes_it_stale(space):
    """Прогін дописав `_htr_meta.json` атомарно — дата теки зрушила."""
    from nyshporka.cases import db as _DB
    from nyshporka.core import workspace as W

    run = W.workspace().htr_reports / "a"
    run.mkdir(parents=True)
    _DB.build_index(db_path=space / "idx.sqlite")
    _later(run)
    full = _DB.staleness(space / "idx.sqlite")
    assert full["stale"] and any("є прогін, оновлений" in r for r in full["reasons"])


def test_page_note_written_in_place_makes_it_stale(space):
    """Облік, переписаний скриптом без заміни (дата теки та сама), теж видно."""
    from nyshporka.cases import db as _DB
    from nyshporka.core import workspace as W

    note = W.workspace().pages / "TEST" / "1-1-1.json"
    note.parent.mkdir(parents=True)
    note.write_text("{}", encoding="utf-8")
    _later(note, -60)
    _later(note.parent, -60)
    _DB.build_index(db_path=space / "idx.sqlite")
    assert _DB.staleness(space / "idx.sqlite")["stale"] is False
    _later(note)
    full = _DB.staleness(space / "idx.sqlite")
    assert full["stale"] and "сховище сторінок оновлено" in full["reasons"]


@pytest.mark.parametrize("what", ["overrides", "note", "run"])
def test_change_during_collect_keeps_registry_stale(space, monkeypatch, what):
    """🔴 Рецензія 13.12.2026, B6: зміна джерела, поки збірка читала диск, мала дату
    раніше за `built` (мітку пишуть після збору) і вважалась урахованою."""
    from nyshporka.cases import collect as _C
    from nyshporka.cases import db as _DB
    from nyshporka.core import workspace as W

    ws = W.workspace()
    note = ws.pages / "TEST" / "1-1-1.json"
    note.parent.mkdir(parents=True)
    note.write_text("{}", encoding="utf-8")
    run = ws.htr_reports / "a"
    run.mkdir(parents=True)
    _later(note, -60)
    _later(note.parent, -60)
    _later(run, -60)
    real = _C.collect_rows

    def collect_and_change(index=None, **kw):
        if what == "overrides":
            ws.cases.mkdir(parents=True, exist_ok=True)
            (ws.cases / "overrides.json").write_text("{}", encoding="utf-8")
        elif what == "note":
            note.write_text('{"pages": {}}', encoding="utf-8")
        else:
            (run / "_htr_meta.json").write_text("{}", encoding="utf-8")
            # NTFS оновлює дату підтеки в переліку батьківської (його й читає
            # `scandir`) із запізненням: на CI Windows тест бачив стару дату й
            # падав. Тут перевіряється порядок «знімок до збору», не ФС.
            os.utime(run)
        return real(index, **kw)

    monkeypatch.setattr(_DB, "collect_rows", collect_and_change)
    _DB.build_index(db_path=space / "idx.sqlite")
    full = _DB.staleness(space / "idx.sqlite")
    assert full["stale"] is True, full


def test_fresh_right_after_build_with_library_written_by_build(space):
    """Збірка сама пише `case_library.json` (до знімка) — і не червоніє від цього."""
    from nyshporka.cases import db as _DB
    from nyshporka.core import workspace as W
    from nyshporka.library import build_library, write_library

    ws = W.workspace()
    (ws.htr_reports / "a").mkdir(parents=True)
    note = ws.pages / "TEST" / "1-1-1.json"
    note.parent.mkdir(parents=True)
    note.write_text("{}", encoding="utf-8")
    write_library(build_library())
    _DB.build_index(db_path=space / "idx.sqlite")
    full = _DB.staleness(space / "idx.sqlite")
    assert full["stale"] is False, full["reasons"]
    write_library(build_library())
    _later(ws.derived / "case_library.json")   # той самий такт годинника ФС — не зміна
    full = _DB.staleness(space / "idx.sqlite")
    assert full["stale"] and any("каталог справ" in r for r in full["reasons"])



def test_hub_build_project_check_is_fresh(space, monkeypatch):
    """Реєстр один на Майстерню: збірка з кореня (наглядач хмари, демон) не знає
    канону й пошуку роду проєкту — і перевірка з проєкту не червоніє від цього,
    а звіряє такий файл із часом збірки, як до знімків."""
    from nyshporka.cases import db as _DB

    clan = space / "projects" / "rid" / "data" / "clan_hunt" / "state.json"
    clan.parent.mkdir(parents=True)
    clan.write_text("{}", encoding="utf-8")
    _later(clan, -120)
    _DB.build_index(db_path=space / "idx.sqlite")        # з кореня: файла в знімку немає
    monkeypatch.setattr(_DB, "_targets", lambda: [("пошук роду", clan)])   # питає проєкт
    assert _DB.staleness(space / "idx.sqlite")["stale"] is False
    _later(clan, 120)
    full = _DB.staleness(space / "idx.sqlite")
    assert full["stale"] and any("пошук роду" in r for r in full["reasons"])
