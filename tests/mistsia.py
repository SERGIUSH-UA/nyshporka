"""Черга тестів на машині: скільки процесів дати прогону й коли пускати повний пак.

Кілька прогонів поруч ділять ті самі ядра й пам'ять: разом вони йдуть довше, ніж по
черзі, а на вичерпаній пам'яті система вбиває їх посеред роботи. Тому:

- повний пак — лише `pytest --reliz`; голий `pytest` каже, що запустити натомість;
- усі прогони ділять `MISTS` місць. Прогін бере стільки процесів, скільки вільно, і
  чекає, лише коли вільних немає;
- точковий прогін не піднімає шістьох процесів заради п'яти тестів.

🔴 Місця — одні на машину, а не на репозиторій: сусідні проєкти займають ті самі файли
в `~/.cache/pytest-mistsia`. Тека, кількість місць і замкнений байт мусять збігатися
в усіх (портал — `tests/vorota.py`), інакше черги розійдуться мовчки.

На CI (`CI` в оточенні) нічого з цього немає: там прогін на машині й так один.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path
from typing import IO

import pytest

#: Скільки процесів тестів витримує машина разом.
MISTS = 8
#: Скільки чекати місця. Довше — уже не черга, а щось зависло.
CHEKATY_S = 20 * 60
#: Процесів повному паку й точковому прогону.
PROTSESIV = 6
PROTSESIV_TOCHKOVO = 4
#: З меншим числом процесів повному паку краще дочекатись, ніж тягтись.
RELIZ_SHCHONAIMENSHE = 3
#: Скільки тестів окупають ще один процес: кожен — новий інтерпретатор з імпортами.
TESTIV_NA_PROTSES = 60

_mistsia: list[IO[str]] = []


def vpali(config: pytest.Config) -> set[str]:
    """Тести, які візьме `--lf`; порожньо — прапорця немає або pytest ганятиме все.

    Кеш читається з файла: `config.cache` pytest створює пізніше, ніж вирішується черга.
    """
    if not getattr(config.option, "lf", False):
        return set()
    fail = config.rootpath / config.getini("cache_dir") / "v/cache/lastfailed"
    try:
        zapysani = json.loads(fail.read_text("utf-8"))
    except (OSError, ValueError):
        return set()
    return {t for t in zapysani if (config.rootpath / t.split("::", 1)[0]).is_file()}


def povnyi(config: pytest.Config) -> bool:
    """Чи це весь пак: названо теку тестів (або нічого) і нічим її не звужено.

    🔴 Шляхи — вже розібрані (`config.args`), а не сирий рядок: значення опцій
    (`--deselect x.py::t`) сирий розбір брав за шляхи.
    """
    o = config.option
    if (getattr(o, "keyword", "") or getattr(o, "markexpr", "")
            or getattr(o, "collectonly", False) or vpali(config)):
        return False
    return not any("::" in a or a.endswith(".py") for a in config.args)


def _protsesiv(config: pytest.Config) -> int:
    """Скільки процесів варто підняти під `-n auto`."""
    if povnyi(config):
        return PROTSESIV
    if lyshe := vpali(config):
        return min(len(lyshe) // TESTIV_NA_PROTSES, len({t.split("::", 1)[0] for t in lyshe}),
                   PROTSESIV_TOCHKOVO)
    faily: set[Path] = set()
    testiv = 0
    for arg in config.args:
        shliakh = config.invocation_params.dir / arg.split("::", 1)[0]
        svoi = list(shliakh.rglob("test_*.py")) if shliakh.is_dir() else [shliakh]
        faily.update(svoi)
        if "::" in arg:
            testiv += 1
            continue
        testiv += sum(len(re.findall(r"^\s*(?:async )?def test_", f.read_text("utf-8"), re.M))
                      for f in svoi if f.is_file())
    # `--dist loadfile`: файл іде цілком на одному процесі, зайві стояли б без діла.
    return min(testiv // TESTIV_NA_PROTSES, len(faily), PROTSESIV_TOCHKOVO)


def _teka() -> Path:
    return Path.home() / ".cache" / "pytest-mistsia"


def _zamknuty(f: IO[str]) -> bool:
    """Замок ОС, а не позначка у файлі: убитий прогін звільняє його сам."""
    try:
        if sys.platform == "win32":
            import msvcrt

            # Байт далеко за текстом: замкнений байт Windows не дає й читати, а чий це
            # прогін, сусід дізнається саме з файла.
            f.seek(1 << 20)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def zainiaty(protsesiv: int, shchonaimenshe: int = 1) -> list[IO[str]]:
    """Зайняти місця під `protsesiv` процесів — або менше, якщо стільки не вільно.

    Коли немає місця й на `shchonaimenshe`, узяте вертається одразу: два прогони, що
    тримають по половині й чекають на решту, стояли б вічно.
    """
    teka = _teka()
    teka.mkdir(parents=True, exist_ok=True)
    kinets = time.monotonic() + CHEKATY_S
    skazano = False
    while True:
        vziato: list[IO[str]] = []
        zainiati: set[str] = set()
        for i in range(MISTS):
            if len(vziato) == protsesiv:
                break
            f = open(teka / str(i), "a+", encoding="utf-8")  # noqa: SIM115 — до кінця прогону
            if _zamknuty(f):
                vziato.append(f)
            else:
                f.close()
                zainiati.add((teka / str(i)).read_text("utf-8").strip())
        if len(vziato) >= shchonaimenshe:
            for f in vziato:
                f.seek(0)
                f.truncate()
                f.write(f"{Path.cwd()}, pid {os.getpid()}, з {time.strftime('%H:%M:%S')}")
                f.flush()
            return vziato
        for f in vziato:
            f.close()
        if not skazano:
            print("Тести інших сесій зайняли машину — чекаю місця:", *sorted(zainiati),
                  sep="\n  ", file=sys.stderr, flush=True)
            skazano = True
        if time.monotonic() > kinets:
            raise pytest.UsageError(
                f"за {CHEKATY_S // 60} хв місця не звільнились: " + "; ".join(sorted(zainiati)))
        time.sleep(1 + os.getpid() % 10 / 10)  # різний крок, щоб двоє не ходили в ногу


def bez_cherhy(config: pytest.Config) -> bool:
    """Воркер xdist, CI і запуски, що тестів не ганяють."""
    o = config.option
    return bool(hasattr(config, "workerinput") or os.environ.get("CI")
                or o.collectonly or o.help or o.version)


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--reliz", action="store_true", help="повний пак перед релізом чи деплоєм")


@pytest.hookimpl(tryfirst=True)
def pytest_cmdline_main(config: pytest.Config) -> None:
    """До xdist: він тут-таки вирішує, скільки процесів піднімати."""
    if bez_cherhy(config):
        return
    o = config.option
    pak = povnyi(config)
    if pak and not o.reliz:
        raise pytest.UsageError(
            "повний пак — лише перед релізом чи деплоєм: `pytest --reliz`.\n"
            "Щоб перевірити зміну, назвіть дотичні файли: `pytest tests/test_x.py "
            "tests/test_y.py` (або `-k слово`).")
    n = getattr(o, "numprocesses", None)  # xdist може й не стояти
    if n in ("auto", "logical"):
        n = 0 if o.usepdb else _protsesiv(config)
    _mistsia.extend(zainiaty(min(max(n or 0, 1), MISTS),
                             min(RELIZ_SHCHONAIMENSHE, n or 1) if pak else 1))
    if hasattr(o, "numprocesses"):
        o.numprocesses = len(_mistsia) if len(_mistsia) > 1 else 0


def zvilnyty() -> None:
    while _mistsia:
        _mistsia.pop().close()
