"""🩶 Залізне серце: подяка авторові справи, взятої з Супряги.

Людина взяла чужу прочитану справу, працює з нею в себе і щось знаходить —
сторінки порталу з кнопкою подяки перед нею немає. Тут — шлях звідси туди:
`GET /v1/hearts` (чи можна, кому, за що) і `POST /v1/hearts` (поставити одне).

🔴 **Усі межі тримає портал, а не цей файл**: чи брала людина справу своїм
ключем, чи не її вона, чи не дякували вже, скільки лишилось на добу. Клієнт
показує відповідь порталу й нічого не вирішує сам — інакше стара Нишпорка
відмовляла б за правилами, яких уже немає.

🔴 **Одна справа на виклик.** Подяки «за все взяте» тут немає й не має бути:
серце означає, що людина з цією справою працювала і їй це щось дало.
"""
from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlencode

#: Найдовше слово авторові; портал ріже на тій самій межі.
MAX_NOTE = 1000


class ThanksError(ValueError):
    """Чому серця не поставлено. `state` — код порталу, порожньо — відмова тут."""

    def __init__(self, text: str, state: str = "") -> None:
        super().__init__(text)
        self.state = state


def target(case: str) -> dict[str, str]:
    """Справа, як її знає портал: шифра, ключ і відбиток прийнятого тексту.

    Відбиток — із позначки прийому (`shared` у меті прогону): шифру в картці
    могли відтоді виправити, а текст лишився тим самим. Справи тут немає —
    назва їде як є, і чи є вона в Супрязі, скаже портал.
    """
    from nyshporka import htr_store as S
    from nyshporka.cloud.verify import read_meta

    want = (case or "").strip()
    if not want:
        raise ThanksError("назвіть справу, за яку дякуєте")
    try:
        sc = S.runs_for_scope(want)
        if sc["kind"] == "run" and sc.get("key"):
            sc = S.runs_for_scope(str(sc["key"]))
    except ValueError:
        return {"shifra": want}
    keys = {str(r.get("case_key") or "") for r in sc["rows"]} | {str(sc.get("key") or "")}
    marks = [m for m in (read_meta(S.htr_root() / str(r["name"])).get("shared")
                         for r in sc["rows"]) if isinstance(m, dict)]
    shifry = {str(m.get("shifra")) for m in marks if m.get("shifra")}
    if len(keys - {""}) > 1 and len(shifry) > 1:
        raise ThanksError(f"«{want}» — це кілька справ. Дякують за одну: назвіть її шифру")
    if not marks:
        return {"shifra": str(sc.get("shifra") or want)}
    # Кілька прийомів однієї справи — дякуємо за той текст, що взято останнім.
    last = max(marks, key=lambda m: str(m.get("at") or ""))
    return {k: v for k, v in {
        "shifra": str(last.get("shifra") or sc.get("shifra") or want),
        "key": str(sc.get("key") or ""),
        "text_sha256": str(last.get("content_sha256") or "")}.items() if v}


def _refusal(exc: BaseException) -> tuple[str, str]:
    """(код, слова) відмови з тіла відповіді; порожні — портал їх не дав."""
    try:
        detail = json.loads(str(getattr(exc.__cause__, "body", "") or "")).get("detail")
    except (ValueError, AttributeError):
        return "", ""
    if not isinstance(detail, dict):
        return "", ""
    return str(detail.get("state") or ""), str(detail.get("text") or "")


def _ask(method: str, query: dict[str, str], body: dict[str, Any] | None = None) -> dict[str, Any]:
    from nyshporka.share import upload

    try:
        tok, home = upload._tok_i_dim("")
        url = f"{home}/hearts" + (f"?{urlencode(query)}" if query else "")
        return upload._request(method, url, body=body, auth=tok)
    except upload.UploadError as exc:
        state, text = _refusal(exc)
        if exc.status == 404 and not state:
            raise ThanksError("портал ще не приймає залізних сердець; подякувати можна на "
                              "сторінці справи в Супрязі") from exc
        raise ThanksError(text or str(exc), state) from exc


def look(case: str, lang: str = "") -> dict[str, Any]:
    """Чи можна подякувати за справу, кому й за що. Нічого не ставить."""
    t = target(case)
    return {**_ask("GET", {**t, **({"lang": lang} if lang else {})}), "target": t}


def mine(lang: str = "") -> dict[str, Any]:
    """Скільки сердець лишилось на добу, поставлені й отримані."""
    return _ask("GET", {"lang": lang} if lang else {})


def give(case: str, reason: str, note: str = "", lang: str = "") -> dict[str, Any]:
    """Поставити залізне серце. Повтор на ту саму справу — `sent: false`, не помилка."""
    from nyshporka.share import journal

    t = target(case)
    got = _ask("POST", {}, {**t, "reason": reason, "note": note.strip(), "lang": lang})
    if got.get("sent"):
        journal.record(journal.THANKED, case_key=t.get("key", ""),
                       shifra=str(got.get("shifra") or t["shifra"]), reason=reason)
    return got
