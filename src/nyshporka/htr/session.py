"""Прочитати одну справу: запустити раннер, довести до кінця, порахувати повноту.

Одна функція на всіх, хто читає справу з цього процесу: `nysh read` і черга
справ. Доти тіло жило в команді, і кожен новий викликач мусив би його
переписати — саме так читання в застосунку й у терміналі розійшлись двома
паралельними шляхами.

🔴 Приймач повноти — диск, а не код повернення: при шардингу тиха втрата
сторінок дає rc=0 і порожній перелік збоїв.
"""
from __future__ import annotations

import contextlib
import queue
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from nyshporka.core.proctree import contain
from nyshporka.core.progress import Event, split

#: Як часто питати «чи не просили зупинитись», поки раннер мовчить.
STOP_POLL_SEC = 2.0
#: Скільки чекати на ввічливе завершення, перш ніж убити.
KILL_AFTER_SEC = 5.0
#: 🐕 Шард, що мовчить стільки, вважається завислим і гаситься. Найдовша
#: жива тиша — завантаження моделей і густа сторінка в стелі (хвилини), тож
#: поріг утричі вищий за неї. Прочитане лишається на диску, а пропуски
#: наступний запуск дочитує.
STALL_SEC = 900.0
#: Шард звітував `done`, а процес не вийшов: після цього йому лишається лише
#: повернути код, тож довге чекання — це вже зависання на виході.
EXIT_AFTER_DONE_SEC = 60.0

EventFn = Callable[[Event | None, str | None], None]
StopFn = Callable[[], bool]


@dataclass
class Pace:
    """Темп МАШИНИ за цей запуск — те, що можна порівнювати між людьми.

    🔴 Рядок раннера «… с/стор» — це один шард і разом із завантаженням
    моделей. При трьох шардах кожен пише своє, і жодне не є темпом машини, а
    на трьох аркушах зразка завантаження з'їдає половину. Тут — від початку
    першої сторінки до кінця останньої, усіма шардами разом.
    """

    shards: int = 1
    pages: int = 0
    lines: int = 0
    voices: int = 0
    hw: str = ""
    first_start: float = 0.0
    last_end: float = 0.0

    def page(self, ev: Event, now: float) -> None:
        """Одна прочитана сторінка (подія раннера з полем `lines`)."""
        if ev.phase != "htr" or "lines" not in ev.extra:
            return
        sec = float(ev.extra.get("sec") or 0.0)
        if not self.pages:
            self.first_start = now - sec
        self.pages += 1
        self.lines += int(ev.extra.get("lines") or 0)
        self.voices = int(ev.extra.get("voices") or self.voices)
        self.hw = str(ev.extra.get("hw") or self.hw)
        self.last_end = now

    @property
    def sec_per_page(self) -> float:
        return (self.last_end - self.first_start) / self.pages if self.pages else 0.0

    def line(self) -> str:
        if not self.pages:
            return ""
        return (f"темп: {self.sec_per_page:.1f} с/стор · {self.pages} стор · "
                f"{self.lines / self.pages:.0f} рядк/стор · голосів {self.voices or '?'} · "
                f"шардів {self.shards} · {self.hw or 'пристрій невідомий'}")


@dataclass(frozen=True)
class ReadResult:
    """Чим скінчилось читання — з диска, а не з коду повернення."""

    rc: int
    done: int          # сторінок із текстом у теці виходу
    frames: int        # кадрів у плані
    missing: int       # кадрів без тексту; 0 для часткового прогону
    partial: bool      # читали частину навмисно (--limit / --pages / --shard)
    stopped: bool      # зупинено на прохання, а не дочитано
    notes: tuple[str, ...] = ()
    pace: Pace | None = None

    @property
    def ok(self) -> bool:
        return self.rc == 0 and not self.missing and not self.stopped


def commands(plan: Any, *, case_key: str = "", workers: int = 1, device: str = "",
             limit: int = 0, pages: str = "", shard: str = "", gpu_lock: str = "",
             gpu_sato: bool = True, seg_height: int = 0) -> tuple[list[list[str]], list[str]]:
    """Команди раннера для цього читання і застереження до них.

    Один процес — рівно та команда, яку `nysh read` збирав завжди. Кілька —
    через `Plan.shards`: шард, спільний лок і зняте з карти sato там
    народжуються разом.
    """
    if workers > 1 and not shard:
        cmds, notes = plan.shards(workers, device=device, case_key=case_key,
                                  limit=limit, pages=pages, seg_height=seg_height)
        return cmds, notes
    cmd = plan.command(case_key=case_key, limit=limit, pages=pages, shard=shard,
                       gpu_lock=gpu_lock or str(plan.gpu_lock or ""),
                       gpu_sato=gpu_sato, seg_height=seg_height)
    return [cmd], []


def read_case(plan: Any, *, case_key: str = "", workers: int = 1, device: str = "",
              limit: int = 0, pages: str = "", shard: str = "", gpu_lock: str = "",
              gpu_sato: bool = True, seg_height: int = 0,
              on_event: EventFn | None = None,
              should_stop: StopFn | None = None,
              project: str | None = None) -> ReadResult:
    """Запустити раннер(и) по справі й дочекатись кінця.

    `on_event(подія, рядок)` дістає кожен рядок виводу: подію прогресу або
    людський текст. `project` — хто замовив (запис черги); без нього —
    проєкт поточного простору. `should_stop()` питається раз на `STOP_POLL_SEC`; сказав
    «так» — діти гасяться, а прочитане лишається на диску, і наступний запуск
    у ту саму теку його пропустить.
    """
    from nyshporka.htr import runs as R
    from nyshporka.htr.run import count_frames

    cmds, notes = commands(plan, case_key=case_key, workers=workers, device=device,
                           limit=limit, pages=pages, shard=shard, gpu_lock=gpu_lock,
                           gpu_sato=gpu_sato, seg_height=seg_height)
    plan.out_dir.mkdir(parents=True, exist_ok=True)

    # Кілька процесів ділять ядра: без цього кожен бере під BLAS усі.
    from nyshporka.htr.env import foreign_env
    from nyshporka.htr.run import shard_env

    env = foreign_env(shard_env(len(cmds)) if len(cmds) > 1 else None)
    lines: queue.Queue[tuple[int, str | None]] = queue.Queue()
    procs: list[Any] = []
    trees: list[Any] = []
    pace = Pace(shards=len(cmds))
    stopped = False
    try:
        for k, cmd in enumerate(cmds):
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True,
                                    encoding="utf-8", errors="replace", bufsize=1,
                                    env=env)
            procs.append(proc)
            # Читання з нащадками — одне ціле: зупинка гасить усіх, а смерть
            # цього процесу (Ctrl+C, закритий термінал) не лишає сиріт на карті.
            trees.append(contain(int(proc.pid)))
            # ⚠ Реєструємо ДОЧІРНІЙ pid, а не свій: помирає першим саме він, і
            # по ньому ж видно, чи робота ще йде.
            R.register(proc.pid, case=plan.case_dir.name, case_dir=plan.case_dir,
                       case_key=case_key,
                       shard=shard or (f"{k + 1}/{len(cmds)}" if len(cmds) > 1 else ""))
            threading.Thread(target=_pump, args=(k, proc, lines), daemon=True).start()

        live = len(procs)
        heard = [time.monotonic()] * len(procs)
        done_at: list[float | None] = [None] * len(procs)
        gone = [False] * len(procs)
        # погашені вже після `done`: робота скінчена, їхній код — не збій
        finished: set[int] = set()
        while live:
            try:
                k, line = lines.get(timeout=STOP_POLL_SEC)
            except queue.Empty:
                k, line = -1, ""
            if line is None:
                live -= 1
                gone[k] = True
            elif line:
                heard[k] = time.monotonic()
                ev, human = split(line)
                if ev is not None:
                    pace.page(ev, time.monotonic())
                    if ev.phase == "done":
                        done_at[k] = time.monotonic()
                if on_event is not None:
                    on_event(ev, human)
            if not stopped and should_stop is not None and should_stop():
                stopped = True
                for proc, tree in zip(procs, trees, strict=False):
                    _terminate(proc, tree)
            if not stopped:
                finished |= _watchdog(procs, trees, heard, done_at, gone, on_event)
        rc = max((0 if k in finished else int(p.wait() or 0)
                  for k, p in enumerate(procs)), default=0)
    finally:
        # Знімається і при Ctrl+C: інакше справа лишалась би «зайнятою» до
        # перевірки живості.
        for proc in procs:
            R.drop(proc.pid)
        # ⚠ Закриття дескриптора гасить живих членів — і це те, що треба:
        # сюди приходять і по Ctrl+C, і по винятку, коли раннер ще читає.
        for tree in trees:
            if tree is not None:
                tree.close()

    # Читали з тимчасової теки — мета має вести на теку справи, а не в нікуди.
    from nyshporka.htr_store import relink_lasting, stamp_project

    with contextlib.suppress(Exception):
        relink_lasting(plan.out_dir, case_key)
    with contextlib.suppress(Exception):
        stamp_project(plan.out_dir, project)

    done = len(list(plan.out_dir.glob("*.txt")))
    # 🔴 «Усі кадри мають текст» дійсне лише для повного прогону. Частковий
    # прочитав менше навмисно, і рахувати різницю як утрату означало б лякати
    # червоним там, де все гаразд.
    partial = bool(limit or pages or shard)
    if rc == 0 and not partial and not stopped and getattr(plan, "form_open", False):
        # 📋 Про бланк ніхто не сказав, а прочитане його видало: дочитати клітинки
        # одразу, поки кадри й карта тут. Раннер читає лише їх, сторінок не повторює.
        got = _cells_after(plan)
        if got is not None:
            if on_event is not None:
                on_event(None, got.form_why)
            again = read_case(got, case_key=case_key, workers=workers, device=device,
                              gpu_lock=gpu_lock, gpu_sato=gpu_sato, seg_height=seg_height,
                              on_event=on_event, should_stop=should_stop, project=project)
            extra: tuple[str, ...] = () if on_event is not None else (got.form_why,)
            if again.rc and not again.stopped:
                # Сторінки прочитано; недочитаний додатковий голос не робить прогін збоєм
                extra += (f"⚠ клітинки дочитано не всі (код раннера {again.rc}) — повторити: "
                          f"nysh read <тека справи> --form-cells",)
                again = replace(again, rc=0)
            return replace(again, notes=(*notes, *extra, *again.notes), pace=pace)
    missing = 0 if partial else max(0, count_frames(plan.case_dir) - done)
    return ReadResult(rc=rc, done=done, frames=int(plan.frames), missing=missing,
                      partial=partial, stopped=stopped, notes=tuple(notes), pace=pace)


def _cells_after(plan: Any) -> Any | None:
    """План із клітинками, якщо щойно прочитане — бланки актів (`htr.form_text`)."""
    from nyshporka.htr.form_text import is_blank
    from nyshporka.htr.run import _passport

    try:
        got = is_blank(plan.out_dir, _passport(plan.case_dir))
    except Exception:       # підказка: прочитане вже на диску, і валити його нема за що
        return None
    if got is None:
        return None
    return replace(plan, form_cells=True, form_open=False, form_why=(
        f"📋 у прочитаному видно друковані бланки актів ({got[0]} з {got[1]} переглянутих "
        f"сторінок) — дочитую клітинки, голос {plan.out_dir.name}-cells. Не потрібні — "
        f"`--no-form-cells`"))


def _pump(k: int, proc: Any, lines: queue.Queue[tuple[int, str | None]]) -> None:
    """Рядки процесу `k` — у спільну чергу; `None` означає «цей скінчив»."""
    try:
        for line in proc.stdout:
            lines.put((k, line.rstrip()))
    finally:
        lines.put((k, None))


def _watchdog(procs: list[Any], trees: list[Any], heard: list[float],
              done_at: list[float | None], gone: list[bool],
              on_event: EventFn | None) -> set[int]:
    """Погасити шард, що завис: замовк на `STALL_SEC` або не вийшов після `done`.

    🔴 Без цього один завислий шард тримав `nysh read` вічно: процес живий,
    CPU і карта на нулі, а решта справи давно дочитана (відгук №3–4 з порталу,
    27.10.2026: ДАЧкО 833-1-*, -j 4 і -j 7, Windows). Гаситься лише він;
    сторінки, що не лягли, лишаються пропуском, і повтор їх дочитує.
    Повертає номери погашених уже після `done`.
    """
    now = time.monotonic()
    finished: set[int] = set()
    for k, proc in enumerate(procs):
        if gone[k] or proc.poll() is not None:
            continue
        done = done_at[k]
        if done is not None and now - done > EXIT_AFTER_DONE_SEC:
            why = f"дочитав, але не вийшов за {EXIT_AFTER_DONE_SEC:.0f} с"
            finished.add(k)
        elif done is None and now - heard[k] > STALL_SEC:
            why = f"мовчить {STALL_SEC / 60:.0f} хв"
        else:
            continue
        if on_event is not None:
            on_event(None, f"🐕 шард {k + 1}/{len(procs)} (pid {proc.pid}) {why} — "
                           f"гашу; непрочитане дочитає повторний запуск")
        _terminate(proc, trees[k])
        # щоб не гасити вдруге, поки його потік не дочитав закритий канал
        done_at[k] = None
        heard[k] = float("inf")
    return finished


def _terminate(proc: Any, tree: Any = None) -> None:
    """Погасити раннер разом із його дітьми. Прочитані сторінки вже на диску.

    `tree` — Job Object процесу (`core.proctree`). Він іде ПІСЛЯ `kill_tree`:
    нащадок, народжений до `contain`, в об'єкт не потрапив, і погашений
    об'єктом корінь уже не видав би його через себе.
    """
    if proc.poll() is None:
        kill_tree(int(proc.pid))
    if tree is not None:
        tree.kill()
    if proc.poll() is not None:
        return
    try:
        proc.wait(timeout=KILL_AFTER_SEC)
    except subprocess.TimeoutExpired:
        proc.kill()


def kill_tree(pid: int, grace: float = KILL_AFTER_SEC) -> list[int]:
    """Погасити процес і ВСІХ його нащадків: попросити, зачекати, вбити.

    Повертає pid тих, хто пережив і прохання, і вбивство, — про них треба
    сказати людині, а не мовчати.

    🔴 Раннер читає не сам: його наглядач (`--supervise`) запускає робочий
    процес, а той тримає карту й пише в той самий канал виводу. `terminate()`
    гасив лише наглядача — робочий читав далі, канал не закривався, і
    «зупинити зараз» дочитувало справу до кінця (знайдено живим прогоном
    черги 30.09.2026: після зупинки прочитано ще 23 сторінки).

    🔴 Дерево знімається ДО першого вбивства, і корінь не можна гасити раніше
    за цю функцію: на Windows убитий батько не забирає дітей, а `psutil` уже не
    знайде їх через батька, якого немає (застосунок, 06.10.2026: «спинено», а
    прогін дочитав ще 15 сторінок).
    """
    import os

    try:
        import psutil
    except ImportError:
        psutil = None  # type: ignore[assignment]
    if psutil is not None:
        try:
            root = psutil.Process(pid)
            family = [*root.children(recursive=True), root]
        except psutil.Error:
            return []
        for p in family:
            with contextlib.suppress(psutil.Error):
                p.terminate()
        _gone, alive = psutil.wait_procs(family, timeout=grace)
        for p in alive:
            with contextlib.suppress(psutil.Error):
                p.kill()
        if not alive:
            return []
        _gone, alive = psutil.wait_procs(alive, timeout=grace)
        return [p.pid for p in alive]
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)],
                       capture_output=True, check=False)
        return []
    with contextlib.suppress(OSError):
        os.kill(pid, 9)
    return []
