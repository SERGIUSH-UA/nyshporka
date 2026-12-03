"""🔑 Обліковий запис Commons людини: ім'я ботпароля у файлі, сам пароль — у сховищі паролів ОС.

Так само, як ключ API нормалізації описів (`opysy.norm_api`): у файлах, `.env` і git пароля немає,
уводиться він лише прихованим уведенням у терміналі людини, аргументом не приймається.
Ботпароль, а не пароль акаунта: Special:BotPasswords дає окремий пароль лише з правом заливати,
і людина відкликає його одним кліком, не міняючи свого пароля.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: Служба в сховищі паролів ОС; ім'я запису — ім'я ботпароля («Акаунт@Бот»).
KEYRING_SERVICE = "nyshporka-commons"


class OblikError(RuntimeError):
    """Обліку немає або сховище паролів недоступне; текст — що зробити людині."""


@dataclass(frozen=True)
class Oblik:
    user: str
    password: str


def _fail() -> Path:
    from nyshporka.core.appdirs import data_dir

    d = data_dir() / "commons"
    d.mkdir(parents=True, exist_ok=True)
    return d / "oblik.json"


def _keyring() -> Any:
    import keyring

    return keyring


def imia() -> str:
    """Ім'я ботпароля, яким заходимо («Акаунт@Бот»); порожньо — обліку немає."""
    p = _fail()
    if not p.is_file():
        return ""
    try:
        return str(json.loads(p.read_text(encoding="utf-8")).get("user") or "")
    except (OSError, ValueError):
        return ""


def vziaty() -> Oblik:
    user = imia()
    if not user:
        raise OblikError("обліку Commons немає — людина заводить його сама у своєму терміналі: "
                         "`nysh commons login`")
    try:
        password = _keyring().get_password(KEYRING_SERVICE, user)
    except Exception as exc:
        raise OblikError(f"сховище паролів системи недоступне ({type(exc).__name__})") from None
    if not password:
        raise OblikError("ботпароля Commons у сховищі паролів немає — `nysh commons login`")
    return Oblik(user=user, password=str(password))


def zberehty(user: str, password: str) -> None:
    from nyshporka.utils.atomic import atomic_write_text

    user = user.strip()
    stare = imia()
    _keyring().set_password(KEYRING_SERVICE, user, password.strip())
    atomic_write_text(_fail(), json.dumps({"user": user}, ensure_ascii=False), newline="\n")
    if stare and stare != user:
        _vydalyty(stare)


def zabuty() -> str:
    """Прибрати облік; повертає ім'я, яке було (порожньо — не було)."""
    user = imia()
    if user:
        _vydalyty(user)
    _fail().unlink(missing_ok=True)
    return user


def _vydalyty(user: str) -> None:
    import contextlib

    with contextlib.suppress(Exception):
        _keyring().delete_password(KEYRING_SERVICE, user)
