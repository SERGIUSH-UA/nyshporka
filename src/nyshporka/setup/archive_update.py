"""Окремий публічний запит. Не використовує сесію, ключ або адресу облікового запису."""
from __future__ import annotations

import json
import os
import time
from typing import Any

from nyshporka.archives import release
from nyshporka.core.lock import WorkspaceLock
from nyshporka.sources.http import offline, proxy_url
from nyshporka.utils.atomic import write_json

URL = "https://api.nyshporka.online/v1/catalog/archives"


def status() -> dict[str, Any]:
    target = release.path()
    if target is None or os.environ.get(release.SERVER_FILE):
        return {}
    try:
        data = json.loads(target.with_name("archives-status.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def snapshot() -> dict[str, Any]:
    """Конфлікти належать простору. Не зберігати їх у спільному стані машини."""
    from nyshporka.archives import pack

    info = status()
    if info.get("number"):
        info["conflicts"] = list(pack.active().conflicts)
    return info


def due() -> bool:
    from nyshporka.setup.notices import EVERY_RELEASES, _due, settings

    return (not offline() and not os.environ.get(release.SERVER_FILE)
            and settings()["archives"] and release.PUBLIC_KEY.is_file()
            and _due(status().get("attempt"), EVERY_RELEASES))


def _fetch(tag: str, manual: bool) -> bytes | None:
    import httpx

    from nyshporka.setup.notices import settings

    headers = {"Accept": "application/octet-stream", "Accept-Encoding": "identity",
               "User-Agent": "Nyshporka-Archives"}
    if tag:
        headers["If-None-Match"] = tag
    with httpx.Client(proxy=proxy_url(), timeout=8, follow_redirects=False) as client:
        # Дозвіл могли відкликати, поки дзвіночок перевіряв інші джерела.
        if offline() or (not manual and not settings()["archives"]):
            raise ValueError("Перевірку вимкнено")
        with client.stream("GET", URL, headers=headers) as response:
            if response.status_code == 304 and tag:
                return None
            if response.status_code != 200 or response.headers.get("Content-Encoding", "identity") != "identity":
                raise ValueError("Сервер не надав довідник")
            body = bytearray()
            for part in response.iter_raw():
                if len(body) + len(part) > release.LIMIT:
                    raise ValueError("Завеликий довідник")
                body.extend(part)
            return bytes(body)


def update(*, manual: bool = False, check: bool = False) -> dict[str, Any]:
    """Без явного запиту людини потрібні згода й добова перерва між спробами."""
    from nyshporka.setup.notices import settings

    if offline() or os.environ.get(release.SERVER_FILE):
        raise ValueError("Мережеве оновлення довідника вимкнено")
    if not manual and not due():
        return status()
    target = release.path()
    if target is None or not release.PUBLIC_KEY.is_file():
        raise ValueError("Випуск довідника ще не налаштовано")
    # Дві консолі різних просторів і CLI користуються одним файлом машини.
    with WorkspaceLock(target.parent / "archives-update"):
        # Перший процес міг завершити перевірку до взяття замка.
        if not manual and not due():
            return status()
        release.public_key()
        info = status()
        state = target.with_name("archives-status.json")
        before = release.available(target, release.builtin_pack())
        tag = release.etag(before[1]) if before else ""
        if not check:
            info.update(attempt=time.time(), failed=True)
            write_json(state, info)
        blob = _fetch(tag, manual)
        if not manual and not settings()["archives"]:
            return info
        if blob is None:
            assert before is not None
            result = before[2]
        elif check:
            result = release.verify(blob)
            result.validate_against(release.builtin_pack())
            if before and before[1] != blob:
                result.follows(before[2])
        else:
            result = release.install(blob, target)
        info.update(checked=time.time(), failed=False, number=result.number,
                    published=result.published.isoformat())
        if not check:
            write_json(state, info)
        return info
