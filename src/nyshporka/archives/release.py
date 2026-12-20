"""Підписаний, накопичувальний перелік доповнень до вбудованих архівів.

Перший рядок — підпис Ed25519 у hex, решта — саме ті байти JSON,
які підписав видавець. Мережі під час читання довідника немає.
"""
from __future__ import annotations

import hashlib
import os
import re
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from nyshporka.archives import pack

LIMIT = 512 * 1024
PUBLIC_KEY = pack.BUILTIN.with_name("archives.pub")
SERVER_FILE = "NYSHPORKA_ARCHIVES_RELEASE"


class Entry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    country: str = Field(pattern=r"^[A-Z]{2}$")
    label: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=240)
    aliases: list[str] = Field(default_factory=list, max_length=32)


class Release(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    format: Literal["nyshporka-archives-1"]
    number: int = Field(gt=0)
    published: date
    repositories: dict[str, Entry]

    def validate_against(self, base: pack.ArchivesPack) -> None:
        """Випуск 1 додає установи. Коди й усі написання старих недоторканні."""
        owners = base.word_index()
        for code, row in self.repositories.items():
            if (not re.fullmatch(r"[A-Z][A-Z0-9]{1,23}", code)
                    or code in {"VYD", "PRYV", "LUBKM"} or code in base.repositories):
                raise ValueError(f"Конфлікт коду архіву {code}")
            if not row.name.isprintable() or not row.name.strip():
                raise ValueError("Порожня або некоректна назва архіву")
            for word in (code, row.label, *row.aliases):
                key = pack._norm_word(word)
                if (not key or not word.isprintable() or len(word) > 96
                        or base.resolve_code(word) or owners.setdefault(key, code) != code):
                    raise ValueError(f"Конфлікт написання архіву {code}")

    def follows(self, old: Release) -> None:
        if self.number <= old.number:
            raise ValueError("Застарілий номер випуску")
        for code, before in old.repositories.items():
            after = self.repositories.get(code)
            if (not after or before.country != after.country or before.label != after.label
                    or not set(before.aliases).issubset(after.aliases)):
                raise ValueError(f"Зникло або змінилося позначення архіву {code}")


def public_key() -> Any:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    return Ed25519PublicKey.from_public_bytes(bytes.fromhex(PUBLIC_KEY.read_text("ascii").strip()))


def verify(blob: bytes) -> Release:
    from cryptography.exceptions import InvalidSignature

    signature, _, payload = blob.partition(b"\n")
    if len(blob) > LIMIT or len(signature) != 128 or not payload:
        raise ValueError("Хибний формат випуску")
    try:
        public_key().verify(bytes.fromhex(signature.decode("ascii")), payload)
    except InvalidSignature as exc:
        raise ValueError("Хибний підпис довідника") from exc
    return Release.model_validate_json(payload)


def etag(blob: bytes) -> str:
    return '"' + hashlib.sha256(blob).hexdigest() + '"'


def path() -> Path | None:
    from nyshporka.core.workspace import _state_path

    if server := os.environ.get(SERVER_FILE):
        return Path(server)
    state = _state_path()
    return state.with_name("archives.signed") if state else None


def previous(p: Path) -> Path:
    return p.with_name(p.name + ".previous")


def read(p: Path) -> bytes:
    with p.open("rb") as f:
        return f.read(LIMIT + 1)


def available(p: Path, base: pack.ArchivesPack) -> tuple[Path, bytes, Release] | None:
    for source in (p, previous(p)):
        try:
            blob = read(source)
            release = verify(blob)
            release.validate_against(base)
            return source, blob, release
        except (OSError, ValueError, ImportError):
            continue
    return None


def published() -> tuple[bytes, str] | None:
    """Сервер віддає тільки явно налаштований публічний файл."""
    if not os.environ.get(SERVER_FILE):
        return None
    return _published(Path(os.environ[SERVER_FILE]), pack._pack_stamp_now())


@lru_cache(maxsize=2)
def _published(target: Path, stamp: tuple[tuple[Any, ...], ...]) -> tuple[bytes, str] | None:
    if current := available(target, builtin_pack()):
        return current[1], etag(current[1])
    return None


def builtin_pack() -> pack.ArchivesPack:
    """Спільна для всіх просторів основа перевірки підписаного файла."""
    return pack._build(pack._read(pack.BUILTIN), (pack.BUILTIN,))


def install(blob: bytes, target: Path) -> Release:
    from nyshporka.utils.atomic import atomic_write_bytes

    base = builtin_pack()
    new = verify(blob)
    new.validate_against(base)
    old = available(target, base)
    if old:
        source, before, release = old
        if before == blob:
            return release
        new.follows(release)
        if source == target:
            atomic_write_bytes(previous(target), before)
    atomic_write_bytes(target, blob)
    return new
