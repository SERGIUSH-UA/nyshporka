"""🩶 Операція залізного серця: подяка авторові справи з Супряги.

Логіка — `share/thanks.py`, межі — на порталі. Тут конверт і два правила:

🔴 **Без `confirm` нічого не ставиться** — перегляд каже, кому дякують, за що
можна подякувати і скільки сердець лишилось.
🔴 **Серце ставить людина.** Агент може раз нагадати про подяку, коли справа
справді дала знахідку, але і згода, і «за що» — її слова, а не його висновок.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from nyshporka.core.envelope import Envelope, fail, ok
from nyshporka.core.ops import op
from nyshporka.share.thanks import MAX_NOTE


class ThanksArgs(BaseModel):
    case: str = Field(default="", description="справа, взята з Супряги, — одна; порожньо — "
                                              "ваші поставлені й отримані серця")
    reason: str = Field(default="", description="за що — код із `reasons` перегляду")
    note: str = Field(default="", max_length=MAX_NOTE,
                      description="слова авторові — за бажанням, словами людини; "
                                  "автор побачить їх після перевірки")
    lang: str = Field(default="", description="мова консолі")
    confirm: bool = Field(default=False, description="справді поставити; без нього — лише "
                                                     "перегляд")

    def only_shows(self) -> bool:
        return not self.confirm


@op("share.thanks", summary="Залізне серце: подякувати авторові справи, взятої з Супряги",
    args=ThanksArgs, mutates=True, section="htr", private=True, skill="pull-case",
    when="подякувати авторові взятої з Супряги справи, коли вона дала знахідку")
def share_thanks(a: ThanksArgs) -> Envelope:
    """Перегляд без `confirm`, серце з ним. Одна справа на виклик."""
    from nyshporka.share import thanks as T

    try:
        if not a.case.strip():
            if a.confirm:
                return fail("назвіть справу, за яку дякуєте")
            return ok({**T.mine(a.lang), "sent": False})
        if a.confirm:
            if not a.reason.strip():
                return fail("скажіть, за що дякуєте: коди — у перегляді без confirm")
            got: dict[str, Any] = T.give(a.case, a.reason.strip(), a.note, a.lang)
            env = ok(got)
            if not got.get("sent"):
                env.warn("vzhe", "за цю справу ви вже подякували залізним серцем")
            return env
        env = ok({**T.look(a.case, a.lang), "sent": False})
    except T.ThanksError as exc:
        return fail(str(exc))
    if env.data["state"] == "mozhna":
        env.warn("confirm", "це лише перегляд. Серце ставиться на слово людини: спитайте, чи "
                            "дякувати й за що саме (код із reasons), і тоді повторіть із "
                            "reason і confirm: true", level="agent")
    return env
