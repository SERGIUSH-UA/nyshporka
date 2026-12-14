"""🔑 Особисті паки: ваги, які Супряга видає людині її власною копією.

Регент (руський канцелярський скоропис XVI–XVII ст.) не йде публічним паком:
його видає Супряга учасникам Горища з підтвердженою поштою й внеском від
150 000 сторінок, під особистою
ліцензією без права передачі (`LICENSE-MODELS.md`, розділ 1.4), і кожна копія
несе позначку свого одержувача. Тому в `packs.json` його немає, а перелік і
стан бере сервер: `GET /v1/vahy/osobysti`.

Відмінності від звичайного пака:
- **sha256 і розмір — з відповіді сервера**, а не з маніфесту: у кожної копії
  свій хеш. Після закачки вони лягають поруч у `<файл>.osobysta.json`, і за ним
  `verify` звіряє файл так само суворо, як пак із маніфесту.
- **Ключ Супряги їде лише на API** (`catalog._fetcher` → `may_send_key`). Байти
  качаються з підписаної адреси `cdn.` без ключа: підпис уже несе дозвіл.
- **Умови приймає людина** прапорцем `--pryimaiu-umovy`; сервер записує версію
  прийнятих умов у журнал копії.
"""
from __future__ import annotations

import contextlib
import json
from dataclasses import dataclass, fields
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

#: Поруч із вагами: що це за копія, чий хеш і які умови прийнято.
SIDECAR_SUFFIX = ".osobysta.json"
#: Стеля відповіді API (не ваг): перелік і видача — кілька КБ JSON.
API_TIMEOUT = 30.0


class PersonalError(RuntimeError):
    """Особистого пака не видали. Текст — людині; `reason` — машинна причина сервера."""

    def __init__(self, message: str, *, reason: str = "", status: int | None = None) -> None:
        super().__init__(message)
        self.reason = reason
        self.status = status


@dataclass(frozen=True)
class Personal:
    """Рядок переліку особистих паків — як його віддав сервер."""

    pak: str
    filename: str
    nazva: str = ""
    porih: int = 0
    storinok: int = 0
    dostupno: bool = False
    #: Чого бракує, коли `dostupno` хибне: машинна причина й текст людині — від сервера.
    prychyna: str = ""
    tekst: str = ""
    umovy: str = ""
    umovy_url: str = ""
    pryiniato: bool = False
    vydano: bool = False
    sha256: str | None = None
    rozmir: int | None = None
    zapusk: str = ""


@dataclass(frozen=True)
class Known:
    """Особистий пак, про який пакет знає без мережі: щоб `nysh models list` його показав."""

    pak: str
    filename: str
    label: str
    scope: str
    who: str
    launch: str


#: Перелік для екрана. Хто має право і чи є копія — вирішує сервер (`available`).
KNOWN: tuple[Known, ...] = (
    Known(pak="regent-v7", filename="regent_v7.safetensors", label="Регент v7",
          scope="руський канцелярський скоропис XVI–XVII ст.: гродські й замкові книги",
          who="учасникам Горища з підтвердженою поштою й внеском у Супрягу від 150 000 сторінок; "
              "особиста ліцензія без права передачі (LICENSE-MODELS.md, розділ 1.4)",
          launch="nysh read <справа> --model regent_v7.safetensors --script cyrillic"),
)


def _url(base: str, *tail: str) -> str:
    from nyshporka.share import catalog

    return "/".join([catalog.base_url(base), "vahy", "osobysti", *tail])


def _call(method: str, url: str, body: Any = None) -> dict[str, Any]:
    """Запит до API з ключем людини; відмова сервера — `PersonalError` з його текстом."""
    from nyshporka.share import catalog
    from nyshporka.share.upload import token
    from nyshporka.sources.http import HttpError

    if not token():
        raise PersonalError("особисті ваги видаються лише під'єднаній Нишпорці: "
                            "спершу `nysh share login`", reason="kliuch")
    if not catalog.may_send_key(url):
        raise PersonalError(f"{url}: ключ Супряги на цю адресу не їде — особисті ваги "
                            "видає лише сервер Супряги", reason="adresa")
    try:
        f = catalog._fetcher(url, timeout=API_TIMEOUT, accept_json=True)
        resp = f.post(url, json_body=body or {}) if method == "POST" else f.get(url)
    except HttpError as exc:
        machine: Any = {}
        with contextlib.suppress(ValueError):
            machine = json.loads(str(getattr(exc, "body", "") or "{}"))
        if not isinstance(machine, dict):
            machine = {}
        if exc.status == 401:
            raise PersonalError(catalog.KLIUCH_TEXT, reason="kliuch", status=401) from exc
        raise PersonalError(catalog.reason(exc), status=exc.status,
                            reason=str(machine.get("prychyna") or "")) from exc
    except catalog.PoolError as exc:
        raise PersonalError(str(exc)) from exc
    try:
        got = json.loads(resp.text)
    except ValueError as exc:
        raise PersonalError(f"{url}: сервер відповів не JSON") from exc
    if not isinstance(got, dict):
        raise PersonalError(f"{url}: сервер відповів не тим, чого чекали")
    return got


def available(base: str = "") -> list[Personal]:
    """Особисті паки цієї людини і їхній стан (внесок, поріг, умови, чи видано)."""
    names = {f.name for f in fields(Personal)}
    rows = _call("GET", _url(base)).get("paky") or []
    return [Personal(**{k: v for k, v in r.items() if k in names})
            for r in rows if isinstance(r, dict) and r.get("pak") and r.get("filename")]


def path_of(filename: str) -> Path:
    """Туди ж, куди й паки моделей: `--model <файл>` знаходить їх у `model_dirs()`."""
    from nyshporka.setup import packs

    return packs.target_dir("model") / Path(filename).name


def sidecar_of(path: Path) -> Path:
    return path.with_name(path.name + SIDECAR_SUFFIX)


def read_sidecar(filename: str) -> dict[str, Any]:
    p = sidecar_of(path_of(filename))
    try:
        got = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def verify(filename: str, sha256: str = "") -> bool:
    """Файл на місці й саме той, що видав сервер (хеш і розмір із супровідного файла).

    `sha256` — хеш, який сервер називає зараз (з переліку); порожньо — вірити
    супровідному. Без супровідного файла копія не вважається цілою ніколи.
    """
    from nyshporka.setup import packs

    meta = read_sidecar(filename)
    want = str(meta.get("sha256") or "")
    size = int(meta.get("rozmir") or 0)
    if not want or not size or (sha256 and sha256 != want):
        return False
    pack = packs.Pack(id=str(meta.get("pak") or filename), kind="model", filename=filename,
                      sha256=want, size=size, release="osobysti")
    return packs.verify(pack)


def fetch(item: Personal, *, umovy: str, base: str = "",
          on_progress: Callable[..., None] | None = None) -> tuple[Path, dict[str, Any]]:
    """Взяти особисту копію: сервер ставить позначку й дає підписану адресу; качаємо й звіряємо.

    Повертає шлях і відповідь сервера (мітка копії, команда запуску).
    """
    from nyshporka.setup import packs
    from nyshporka.share import catalog

    got = _call("POST", _url(base, item.pak), {"umovy": umovy})
    url = str(got.get("url") or "")
    sha = str(got.get("sha256") or "")
    size = int(got.get("rozmir") or 0)
    filename = Path(str(got.get("filename") or item.filename)).name
    if not url or len(sha) != 64 or not size:
        raise PersonalError("сервер не назвав адресу, хеш чи розмір копії — качати без звірки не буду")
    # Підписана адреса веде на `cdn.` Супряги; чужий хост не приймається, навіть
    # якщо відповідь підмінено, — ключа він однаково не отримав би.
    if not catalog.trusted(url):
        raise PersonalError(f"сервер дав адресу поза Супрягою ({url.split('?', 1)[0]}) — не качаю")
    pack = packs.Pack(id=item.pak, kind="model", filename=filename, sha256=sha, size=size,
                      release="osobysti")
    dst = path_of(filename)
    if not packs.verify(pack):
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_suffix(dst.suffix + ".dl")
        try:
            packs._stream_to(pack, url, tmp, on_progress)
            digest = packs.sha256_of(tmp)
            if digest != sha:
                raise PersonalError(
                    f"{filename}: sha256 не збігся (очікували {sha[:12]}…, отримали "
                    f"{digest[:12]}…). Найімовірніше — обірвана закачка; спробуйте ще раз.")
            tmp.replace(dst)
        finally:
            tmp.unlink(missing_ok=True)
    meta = {"pak": item.pak, "filename": filename, "sha256": sha, "rozmir": size,
            "mitka": got.get("mitka") or "", "umovy": got.get("umovy") or umovy,
            "umovy_url": got.get("umovy_url") or item.umovy_url,
            "otrymano": datetime.now(UTC).isoformat(timespec="seconds"),
            "pro": "Особиста копія Супряги: передача заборонена, копія несе позначку одержувача."}
    sidecar_of(dst).write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return dst, got
