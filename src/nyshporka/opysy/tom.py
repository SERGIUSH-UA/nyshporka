"""Том опису в Засіках: одне написання тому й відділення його від номера опису.

🔴 Одне місце на клієнта й сервер Супряги (`app.opysy`): Засіки розрізняють томи за текстом, і
«т.1» з одного боку та «т. 1» з іншого стали б двома томами одного опису.
"""
from __future__ import annotations

import re

#: Скільки знаків тому вміщає Супряга.
MAX_TOM = 32

SLOVO = r"том|tom|частина|часть|част|т|t|ч"
#: Том римськими — «т. II»; кириличні «І» й «Х» на вигляд ті самі.
RYMSKI = "IVXІХ"
#: Том, записаний людиною: «1», «т.1», «том 1», «ч. 2».
_TOM = re.compile(rf"^(?:(?P<vyd>{SLOVO})\s*\.?\s*)?(?:0*(?P<n>\d+)(?P<lit>[^\W\d_]?)"
                  rf"|(?<!\w)(?P<rym>[{RYMSKI}]+))$", re.I)
#: Том, НАЗВАНИЙ словом при номері опису: «7т1», «2-t4», «10 (т. 1)», «18 ч. 2». Тут здогаду
#: немає, на відміну від «7-1». Дві-три літери опису — лише з розділювачем («5доп т. 2»):
#: інакше «7част2» стало б описом «7час», том 2.
_TOM_SLOVOM = re.compile(
    r"^\s*(\d+(?:[^\W\d_]|[^\W\d_]{2,3}(?=[\s_./,(-]))??)[\s_./,(-]*"
    rf"({SLOVO})(?:[\s.]*(\d+)|[\s.]+([{RYMSKI}]+))\s*\)?\s*$", re.I)


class TomError(ValueError):
    """Том названо так, що його не записати."""


def _z_rymskykh(chyslo: str) -> int | None:
    """«II» → 2; не римське число («IIX», «IC») → None. Томів понад 39 не буває."""
    znak = chyslo.upper().translate(str.maketrans("ІХ", "IX"))
    m = re.fullmatch(r"(X{0,3})(IX|IV|V?I{0,3})", znak)
    if not m or not znak:
        return None
    return 10 * len(m[1]) + ({"IX": 9, "IV": 4}.get(m[2]) or 5 * m[2].count("V") + m[2].count("I"))


def zapys(tom: str) -> str:
    """Том одним написанням: «1», «т.01», «том I» → «т. 1», «ч 2» → «ч. 2»; інше — як написано."""
    t = " ".join(str(tom).split())
    if m := _TOM.match(t):
        n = _z_rymskykh(m["rym"]) if m["rym"] else f"{int(m['n'])}{m['lit']}"
        if n is not None:
            t = f"{'ч' if (m['vyd'] or '').lower().startswith('ч') else 'т'}. {n}"
    if len(t) > MAX_TOM:
        raise TomError(f"том «{t[:40]}…» задовгий: до {MAX_TOM} знаків")
    return t


def podilyty(opys: str, tom: str = "") -> tuple[str, str]:
    """Номер опису й том окремо: «7т1» → («7», «т. 1»). Том, названий двічі й по-різному, — відмова.

    «7-1» лишається номером, як написано: це може бути що завгодно, і людину перепитують."""
    opys, tom = str(opys).strip(), zapys(tom)
    m = _TOM_SLOVOM.match(opys)
    if m is None:
        return opys, tom
    nomer = int(m[3]) if m[3] else _z_rymskykh(m[4])
    if nomer is None:
        return opys, tom
    if tom and re.findall(r"\d+", tom) != [str(nomer)]:
        raise TomError(f"том названо двічі й по-різному: у номері опису «{opys[:40]}», "
                       f"а окремо «{tom}»")
    return m[1], tom or zapys(f"{m[2]} {nomer}")
