"""🗣 Як команда віддає відповідь — одним контрактом на всі гілки CLI.

🔴 Модуль існує тому, що друк конверта був скопійований, а не спільний. У
`cli.py` жило п'ять місць, які віддавали машині `env.data` замість
`env.as_dict()`, чотирнадцять дослівних копій «надрукувати помилку й вийти» і
дванадцять циклів друку попереджень у трьох різних форматуваннях. Розійтись
таким копіям нічого не заважало — і вони розійшлись: `warnings` дружні команди
друкували людині й не друкували машині, `stale` читалось в одному місці з
сорока дев'яти, `coverage` не друкувалось ніде, а `next` — узагалі ніде, крім
`nysh op --human`.

⚠ Окремий модуль, а не функція в `cli.py`, бо той самий контракт потрібен
підкомандам (`nysh registry` та іншим), а вони приєднуються до `cli.py` через
`add_typer` — імпорт назад дав би цикл.
"""
from __future__ import annotations

import re
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import typer
from rich.markup import escape

from nyshporka import brand

console = brand.console()

#: Керівні символи, яким не місце в друкованому тексті: C0 (крім переносу
#: рядка й табуляції), DEL і C1 — разом з ESC (`\x1b`) і CSI (`\x9b`).
_CONTROLS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def untrusted(value: Any) -> str:
    """Чужий текст для друку через rich: без керівних символів і з екранованою
    розміткою.

    🔴 `rich.markup.escape` екранує лише дужки розмітки, а ESC пропускає, і
    rich друкує його як є. Псевдонім чи нотатка з пакета незнайомця могли
    нести послідовності терміналу: стерти екран, перемалювати рядок вище,
    намалювати «ворота пройдено» поверх справжньої відмови (аудит
    29.09.2026). Одна функція на всі місця, де друкується чуже.
    """
    text = str(value if value is not None else "")
    return escape(_CONTROLS.sub("", text))


def _plain(text: Any) -> str:
    """Текст із конверта — це ДАНІ, а не розмітка.

    🔴 rich читає квадратні дужки як теги й мовчки викидає те, чого не знає.
    Саме в квадратних дужках у цьому застосунку живе найцінніше: «[нрзб]» у
    прочитанні, «Долищ[…]» в обрізаному прізвищі, «nyshporka[xlsx]» у пораді
    доставити пакет. Спіймано на пораді, з якої зникло рівно те слово, заради
    якого її писали, — і людина побачила команду, що ставить не той пакет.
    """
    return untrusted(text)


def answer(env: Any, as_json: bool = False) -> bool:
    """Єдиний вихід команди. `True` — відповідь уже віддано, тіло не потрібне.

    🔴 Конверт віддається цілим. Доти, доки дружні команди друкували
    `env.data`, машинний читач не бачив ні `warnings`, ні `stale`, ні
    `coverage`, ні `next` — тобто рівно того, заради чого конверт існує. У
    пошуку так гинуло `partial_index` («N прогонів поза пошуком: їхній текст ще
    не проіндексовано») — головний генератор хибного нуля, і саме `--json`
    радять агентові скіли.

    🔴 Помилка теж є відповіддю. Раніше кожна команда друкувала її
    rich-розміткою навіть у машинному режимі: агент діставав розмальований
    текст замість `{"ok": false, "error": ...}` і не мав із чого зрозуміти, що
    сталось, — а код повернення при цьому був той самий, що в решти відмов.
    """
    if as_json:
        console.print_json(data=env.as_dict())
        if not env.ok:
            raise typer.Exit(code=1)
        return True
    if not env.ok:
        console.print(f"[err]{_plain(env.error)}[/err]")
        # Попередження при відмові несуть причину частіше, ніж сам текст
        # помилки: «зріз застарів», «індексу немає», «секцію вимкнено».
        notes(env)
        raise typer.Exit(code=1)
    return False


def notes(env: Any, indent: str = "") -> None:
    """Хвіст відповіді людині: застарілість, попередження, покриття, «що далі».

    🔴 Порядок той самий, що в `Envelope.as_agent_text()`, і це не косметика:
    застарілість мусить стояти перед числами, яких вона стосується, інакше її
    читають уже після того, як повірили числу.
    """
    if env.stale is not None and env.stale.is_stale:
        why = "; ".join(env.stale.reasons)
        console.print(f"{indent}[warn]⚠ зріз застарів[/warn] [muted]({_plain(why)})[/muted]")
        if env.stale.fix:
            console.print(f"{indent}  [muted]полагодити: {_plain(env.stale.fix)}[/muted]")
    # 🔴 Тривога (`alert`) — не та сама сіра примітка: 04.11.2026 «319 прогонів поза
    # стором» стояло в одному сірому рядку з «не знайшлось», і нуль по 9 із 328
    # прогонів читався як нуль по серії. Тривоги — першими й червоним.
    warnings = sorted(env.warnings, key=lambda w: getattr(w, "level", "") != "alert")
    for w in warnings:
        if getattr(w, "level", "") == "alert":
            console.print(f"{indent}[err]🔴 {_plain(w.text)}[/err]")
        else:
            console.print(f"{indent}[warn]⚠[/warn] [muted]{_plain(w.text)}[/muted]")
    if env.coverage:
        seen = "; ".join(c.human() for c in env.coverage)
        console.print(f"{indent}[muted]🔎 шукали в: {_plain(seen)}[/muted]")
    for n in env.next:
        console.print(f"{indent}[accent]→ далі:[/accent] [muted]{_plain(n.human())}[/muted]")


#: Скільки пошук мовчить, перш ніж озватись, і як часто озивається далі, секунди.
WAIT_FIRST, WAIT_EVERY = 5.0, 30.0


@contextmanager
def waiting(what: str = "шукаю") -> Iterator[None]:
    """Довга команда каже в stderr, що вона жива й де саме.

    🔴 Канал поступу (`core.progress`) у командному рядку ні до чого не був під'єднаний:
    пошук по корпусу хвилинами не друкував нічого, і обірвана команда виглядала як
    порожня відповідь (відгук порталу 63, 29.12.2026). Лише stderr: у stdout — відповідь,
    її розбирають. Озивається таймер, а не сам поступ: перші хвилини операція може ще
    нічого не звітувати, а мовчати не можна й тоді.
    """
    from nyshporka.core import progress as P

    last: list[tuple[int, int, str]] = []
    done = threading.Event()
    start = time.monotonic()

    def tick(i: int, n: int, note: str) -> None:
        last[:] = [(i, n, note)]

    def speak() -> None:
        pause, tail = WAIT_FIRST, (" Відповідь буде наприкінці, разом зі знаменником; "
                                   "обірвана команда відповіді не дає, і це не нуль.")
        while not done.wait(pause):
            where = "".join(f" · {note or 'кроки'}: {i} із {n}" for i, n, note in last if n)
            try:
                print(f"⏳ {what} уже {time.monotonic() - start:.0f} с{where}.{tail}",
                      file=sys.stderr, flush=True)
            except (OSError, ValueError):
                return  # stderr закрито: пошукові це не вада
            pause, tail = WAIT_EVERY, ""

    voice = threading.Thread(target=speak, daemon=True, name="nysh-waiting")
    voice.start()
    try:
        with P.sink(tick):
            yield
    finally:
        done.set()
        voice.join(timeout=1.0)
