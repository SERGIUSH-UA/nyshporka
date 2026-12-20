"""Видавець довідника. Закритий ключ Ed25519 у PEM тримати поза репозиторієм."""
from __future__ import annotations

import argparse
from getpass import getpass
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from nyshporka.archives import release


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("key", nargs="?", type=Path, help="локальний PEM видавця")
    parser.add_argument("--windows", action="store_true", help="ключ видавця у Windows Credential Manager")
    parser.add_argument("--public", action="store_true", help="показати лише відкритий ключ для archives.pub")
    parser.add_argument("--source", type=Path, help="JSON із повним переліком доповнень")
    parser.add_argument("--out", type=Path, help="файл випуску, попередня версія зберігається поруч")
    args = parser.parse_args()
    if args.windows:
        if args.key:
            parser.error("Виберіть одне джерело ключа")
        from importlib import import_module

        vault = import_module("keyring.backends.Windows").WinVaultKeyring()
        raw = vault.get_password("Nyshporka.Archives.Ed25519", "publisher")
        if not raw:
            parser.error("Ключ видавця не знайдено")
        key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(raw))
    else:
        if not args.key:
            parser.error("Потрібен PEM або --windows")
        pem = args.key.read_bytes()
        password = getpass("Пароль ключа: ").encode() if b"ENCRYPTED" in pem else None
        loaded = serialization.load_pem_private_key(pem, password=password)
        if not isinstance(loaded, Ed25519PrivateKey):
            parser.error("Потрібен ключ Ed25519")
        key = loaded
    if args.public:
        print(key.public_key().public_bytes_raw().hex())
        return
    if not args.source or not args.out:
        parser.error("Потрібні --source і --out")
    if args.out.resolve() in (args.source.resolve(), release.PUBLIC_KEY.resolve()) or (
            args.key and args.out.resolve() == args.key.resolve()):
        parser.error("Вкажіть окремий вихідний файл")
    payload = args.source.read_bytes()
    blob = key.sign(payload).hex().encode("ascii") + b"\n" + payload
    result = release.install(blob, args.out)
    print(f"Випуск {result.number}, установ у доповненні {len(result.repositories)}")


if __name__ == "__main__":
    main()
