"""Довга робота, яку можуть обірвати: каже про себе й зберігає зроблене частинами.

Відгук порталу 58 (26.12.2026): `share pull "<шифра>" --take` мовчав 2, а потім 15 хвилин і
падав за тайм-аутом. Команда перераховувала облік сторінок плівок — на просторі з тисячами
плівок це десятки хвилин, — а писала його лише в самому кінці. Обірваний процес не лишав нічого, тож
кожна нова спроба починала з початку й теж не встигала.
"""
from __future__ import annotations

import contextlib
import sys
import time
from collections.abc import Callable

#: Коротку роботу не коментуємо: рядок на кожну команду — шум.
MOVCHYT_S = 5.0
KAZHE_S = 30.0
ZBERIHAIE_S = 20.0
#: Запис кешу на великому просторі сам триває секунди: на нього — не більше десятої частини часу.
CHASTKA_ZAPYSU = 10


class Dovha:
    """`krok()` — після кожної порції; `zberehty` мусить лишати кеш придатним, хоч і неповним.

    `None` — зберігати нікуди (рамка «лише читання»): тоді й обіцянки «перервати можна» немає.
    `usoho=0` — скільки всього, наперед невідомо.
    """

    def __init__(self, shcho: str, usoho: int, zberehty: Callable[[], None] | None) -> None:
        self.shcho, self.usoho, self.zberehty = shcho, usoho, zberehty
        self.zrobleno = 0
        t = time.monotonic()
        self._skazaty = t + MOVCHYT_S
        self._zapys = t + ZBERIHAIE_S

    def krok(self) -> None:
        self.zrobleno += 1
        t = time.monotonic()
        if t >= self._skazaty:
            self._skazaty = t + KAZHE_S
            mozhna = " Зроблене зберігається, перервати можна." if self.zberehty else ""
            skilky = f"{self.zrobleno} з {self.usoho}" if self.usoho else str(self.zrobleno)
            _stderr(f"… {self.shcho}: {skilky}.{mozhna}")
        if self.zberehty and t >= self._zapys and self.zrobleno < self.usoho:
            self.zberehty()
            kinets = time.monotonic()
            self._zapys = kinets + max(ZBERIHAIE_S, CHASTKA_ZAPYSU * (kinets - t))


def _stderr(text: str) -> None:
    """Рядок ходу — у stderr: stdout у `--json` читає програма.

    🔴 Рядок ходу не сміє зірвати саму роботу. У вікні без консолі `sys.stderr` — None,
    у пайпі він буває закритий, а облік плівок помилку ковтає й показав би сховані дублі.
    """
    out = sys.stderr
    if out is None:
        return
    enc = getattr(out, "encoding", None) or "utf-8"
    with contextlib.suppress(OSError, ValueError):
        out.write(text.encode(enc, "replace").decode(enc) + "\n")
        out.flush()
