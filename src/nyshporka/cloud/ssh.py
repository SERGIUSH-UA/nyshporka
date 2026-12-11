"""🔌 Машина, яку людина вже має, — по SSH.

Вбудований бекенд і єдиний, що працює без акаунтів, ключів API й згоди
провайдера: свій сервер, робоча станція в іншій кімнаті, вже орендований бокс.
Він нічого не орендує й нічого не гасить, тому `caps` порожній, а `release`
лише закриває з'єднання.

🔴 Прогін запускається відчеплено, і це не оптимізація. Читання справи триває
годинами, а SSH-сесія стільки не живе: обрив каналу вбив би роботу, яку вже
оплачено часом машини. Тому команда йде через `setsid nohup … &`, а Нишпорка
далі лише читає те, що процес пише на диск машини. Наслідок цінніший за сам
захист від обриву: `start` перестає бути очікуванням і стає дією, яку можна
повторити — саме на цьому тримається ідемпотентність усього заходу.

🔴 `pkill -f` за іменем раннера тут не з'явиться ніде. Патерн ловить і власну
оболонку, яка містить той самий рядок у своєму командному рядку: одного разу
так упало 15 шардів із 16, і разом із ними тихо помер вивантажувач
результатів. Зупинка — тільки за pid, записаним у стані заходу.
"""
from __future__ import annotations

import contextlib
import json
import re
import shlex
import shutil
import subprocess
import threading
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from nyshporka.cloud.base import (
    AuthError,
    Box,
    BoxNotReady,
    ChannelDropped,
    CloudError,
    Completed,
    Need,
)

#: Де простір тримає описи машин. Не в маркері `nyshporka.toml`: маркер описує
#: простір, а машини — це знаряддя, яких у того самого простору може бути
#: кілька, і міняються вони частіше.
HOSTS_FILE = "cloud.json"

#: Стандартна тека роботи на машині, якщо в описі не сказано інше.
DEFAULT_WORKDIR = "~/nysh-run"

#: Скільки чекати на з'єднання. Орендований бокс піднімається до хвилини;
#: довше чекати немає сенсу — це вже не «вантажиться», а «не пускає».
CONNECT_TIMEOUT = 30.0

#: Як часто нагадувати про себе, щоб NAT і провайдер не рвали тихий канал.
KEEPALIVE_SEC = 30

#: Від якого розміру файл їде системним `scp`, а не через SFTP paramiko.
#: Нижче цього виграш з'їдає запуск окремого процесу з власним рукостисканням;
#: вище — різниця вже в хвилинах, а на архіві кадрів — у годинах.
FAST_PATH_BYTES = 32 * 1024 * 1024

#: Шлях на машині, який можна дати `scp` без лапок (див. `SshSession._scp`).
_SCP_SAFE_RE = re.compile(r"^[\w@%+=,./-]+$")


class SshUnavailable(CloudError):
    """Немає `paramiko` — бекенд є, але працювати нічим."""

    def __init__(self) -> None:
        super().__init__(
            "для роботи по SSH потрібен `paramiko`: "
            "`pip install nyshporka[cloud]`. Без нього хмарний прогін "
            "недоступний, локальне читання (`nysh read`) працює як завжди.")


@dataclass(frozen=True)
class Host:
    """Записана машина.

    🔴 Тут лежить шлях до ключа, а не ключ і ніколи не пароль. Файл цей
    потрапляє в теку простору, яку люди кладуть у git і в хмарну синхронізацію;
    секрет, покладений сюди один раз, витікає назавжди й тихо.
    """

    name: str
    user: str
    host: str
    port: int = 22
    key: str = ""
    workdir: str = DEFAULT_WORKDIR
    python: str = "python3"
    #: Заявлене залізо — щоб показати план до з'єднання. Факт дає `cloud.probe`.
    cores: float = 0.0
    vram_gb: float = 0.0
    ram_gb: float = 0.0
    gpus: int = 1

    @property
    def target(self) -> str:
        return f"{self.user}@{self.host}:{self.port}"

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "user": self.user, "host": self.host,
                "port": self.port, "key": self.key, "workdir": self.workdir,
                "python": self.python, "cores": self.cores,
                "vram_gb": self.vram_gb, "ram_gb": self.ram_gb, "gpus": self.gpus}


_TARGET_RE = re.compile(
    r"^(?:(?P<user>[^@/\s]+)@)?(?P<host>[^@:/\s]+)(?::(?P<port>\d+))?$")


#: Ім'я користувача й адреса машини, які можна віддати системному `scp`.
#: 🔴 Аудит 29.09.2026: `scp` читає `user@host:шлях` як АРГУМЕНТ, і ім'я на
#: кшталт `-oProxyCommand=calc;` він сприймав як опцію — тобто запускав
#: локальну команду з файла машин, який люди кладуть у git і синхронізацію.
#: Тому перший символ — не дефіс, а решта — без оболонкових і опційних знаків.
_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")


def unsafe_endpoint(user: str, host: str) -> str | None:
    """Чому `user`/`host` не годяться в командний рядок; `None` — годяться."""
    if not _SAFE_NAME_RE.match(user or ""):
        return f"ім'я користувача «{user}» містить недопустимі знаки"
    if not _SAFE_NAME_RE.match(host or ""):
        return f"адреса «{host}» містить недопустимі знаки"
    return None


def parse_target(target: str) -> Host | None:
    """`user@host:port` → `Host`. `None` — не схоже на адресу."""
    m = _TARGET_RE.match(target.strip())
    if not m:
        return None
    host = m.group("host")
    if unsafe_endpoint(m.group("user") or "root", host):
        return None
    # 🔴 Відкидаємо те, що адресою не є, але під шаблон підходить: голе слово
    # без крапки — це майже завжди ім'я записаної машини, і мовчки поїхати за
    # ним у DNS означало б давати «не знайдено хост» замість «немає такої
    # машини в переліку».
    if "." not in host and host not in ("localhost",):
        return None
    return Host(name=target, user=m.group("user") or "root", host=host,
                port=int(m.group("port") or 22))


def hosts_path() -> Path:
    from nyshporka.core.workspace import workspace

    return workspace().hub_config / HOSTS_FILE


def load_hosts() -> list[Host]:
    """Записані машини простору. Немає файла — порожньо, це нормальний стан."""
    from nyshporka.core.workspace import WorkspaceError
    from nyshporka.utils.atomic import read_json

    try:
        raw = read_json(hosts_path(), default={})
    except WorkspaceError:
        return []
    rows = raw.get("hosts") if isinstance(raw, dict) else None
    if not isinstance(rows, list):
        return []
    out: list[Host] = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("host"):
            continue
        # Файл правлять руками й приносять із синхронізації — перевіряємо й тут,
        # а не лише в `hosts add` (аудит 29.09.2026). Рядок пропускаємо вголос:
        # мовчки — людина шукала б «зниклу» машину.
        why = unsafe_endpoint(str(row.get("user") or "root"), str(row["host"]))
        if why:
            import sys

            print(f"⚠ cloud.json: машину «{row.get('name') or row['host']}» "
                  f"пропущено — {why}", file=sys.stderr)
            continue
        out.append(Host(
            name=str(row.get("name") or row.get("host")),
            user=str(row.get("user") or "root"),
            host=str(row["host"]),
            port=int(row.get("port") or 22),
            key=str(row.get("key") or ""),
            workdir=str(row.get("workdir") or DEFAULT_WORKDIR),
            python=str(row.get("python") or "python3"),
            cores=float(row.get("cores") or 0.0),
            vram_gb=float(row.get("vram_gb") or 0.0),
            ram_gb=float(row.get("ram_gb") or 0.0),
            gpus=int(row.get("gpus") or 1)))
    return out


def save_hosts(rows: list[Host]) -> Path:
    """Записати перелік машин, не чіпаючи решти файла.

    🔴 Файл спільний: поруч із машинами в ньому лежать опис сховища й стеля
    автозапуску оренди. Запис самого лише `hosts` стирав би їх мовчки — і
    `hosts add` після `hosts storage` повертав би великі справи на повільний
    канал без жодного слова про це.
    """
    payload = [h.as_dict() for h in rows]
    return update_config(lambda data: data.__setitem__("hosts", payload))


def update_config(mutate: Callable[[dict[str, Any]], None]) -> Path:
    """Змінити `<простір>/config/cloud.json`: під замком, з перечитуванням.

    🔴 Файл спільний для кількох процесів: заходи різних справ ідуть одночасно
    з різних терміналів, і поки один дописує машину, інший міняє стелю
    автозапуску. Атомарна заміна сама цього не рятує — вона боронить від
    обірваного запису, а не від «прочитав старе, записав поверх чужого». Тому
    прочитати, змінити й записати — одна дія під файловим замком.
    """
    # Той самий портативний замок (msvcrt / flock), яким пакет уже боронить
    # спільний лічильник темпу запитів; другої реалізації поруч не заводимо.
    from nyshporka.core.xrate import _locked
    from nyshporka.utils.atomic import read_json, write_json

    path = hosts_path()
    with _locked(path.with_name(path.name + ".lock"), timeout=30.0):
        raw = read_json(path, default={})
        data = dict(raw) if isinstance(raw, dict) else {}
        mutate(data)
        return write_json(path, data)


def find_host(target: str) -> Host | None:
    """Машина за іменем із переліку, або розібрана адреса."""
    name = target.strip()
    if not name:
        return None
    for h in load_hosts():
        if h.name == name:
            return h
    return parse_target(name)


def _quiet_paramiko() -> None:
    """Прибрати трейсбеки paramiko зі stderr.

    Стук у sshd, який ще не піднявся (свіжий орендований бокс), paramiko пише у
    свій логер повним трейсбеком, а без обробників Python друкує його просто в
    stderr — людина бачить «Traceback» за цілком штатного очікування. Про повтори
    ми кажемо самі, словами.
    """
    import logging

    logging.getLogger("paramiko.transport").setLevel(logging.CRITICAL)


@contextlib.contextmanager
def _channel(what: str) -> Iterator[None]:
    """Обрив каналу посеред дії → `ChannelDropped`, а не сирий виняток транспорту.

    🔴 `EOFError`, `OSError` (зокрема `socket.timeout`) і `SSHException` paramiko
    кидає з будь-якого читання, щойно канал рветься. Сирими вони летіли повз
    лічильник відмов опитування (той рахує `CloudError`) просто в аварійний
    обробник заходу, і він ВБИВАВ здорову роботу на оплаченій машині через
    хвилинний обрив зв'язку.

    `FileNotFoundError` проходить як є: це відповідь машини («файла немає»), а
    не стан каналу, і `exists`/`listdir`/`read_text` на неї спираються.
    """
    try:
        yield
    except (CloudError, FileNotFoundError):
        raise
    except (EOFError, OSError) as exc:
        raise ChannelDropped(
            f"канал до машини обірвався ({what}): {type(exc).__name__}: {exc}") from exc
    except Exception as exc:
        # `SSHException` — без імпорту paramiko на рівні модуля: пакет
        # необов'язковий, а цей файл імпортується й без нього.
        if any(k.__name__ == "SSHException" for k in type(exc).__mro__):
            raise ChannelDropped(
                f"канал до машини обірвався ({what}): {type(exc).__name__}: {exc}") from exc
        raise


#: Рядок команди довший за стільки символів іде через stdin (див. `SshSession.run`).
#: Запас великий навмисно: обрізання бачили на 213, а найдовша з команд, що
#: пройшли, мала близько 190.
LONG_COMMAND = 120


class SshSession:
    """Транспорт по SSH. Створюється `SshBackend.connect`."""

    def __init__(self, client: Any, host: Host) -> None:
        self._client = client
        self._sftp: Any = None
        self._home = ""
        self.host = host
        #: Що транспорт хотів сказати тому, хто веде захід (відкат зі швидкого
        #: шляху тощо). Забирає й очищає викликач.
        self.notes: list[str] = []

    # ── шляхи ────────────────────────────────────────────────────────────────
    @property
    def home(self) -> str:
        """Домівка на машині. Питається один раз і запам'ятовується."""
        if not self._home:
            got = self.run("printf %s \"$HOME\"", timeout=CONNECT_TIMEOUT)
            self._home = (got.out.strip().splitlines() or [""])[-1] or "/root"
        return self._home

    def resolve(self, remote: str) -> str:
        """`~/nysh-run` → `/home/ivan/nysh-run`.

        🔴 Робиться тут, а не в командах. До оболонки шлях їде в лапках (інакше
        пробіл в імені теки розірвав би команду), а в лапках тильда не
        розкривається — і `mkdir -p '~/nysh-run'` створює теку з іменем `~`
        поруч із домівкою. Помилки при цьому немає: робота йде, файли
        пишуться, і виявляється це аж тоді, коли по них приходять руками.
        """
        path = remote.strip()
        if path == "~":
            return self.home
        if path.startswith("~/"):
            return f"{self.home.rstrip('/')}/{path[2:]}"
        return path

    # ── команди ──────────────────────────────────────────────────────────────
    def run(self, cmd: str, *, timeout: float | None = None,
            on_line: Callable[[str], None] | None = None) -> Completed:
        """Виконати й дочекатись. Рядки віддаються по ходу, а не в кінці.

        🔴 Довга команда їде на машину ФАЙЛОМ (SFTP) і виконується коротким
        `sh <файл>`. Перша справжня оренда (Vast, 19.09.2026): команда
        розпакування кадрів на 213 символів дійшла до `bash -c` БЕЗ ХВОСТА —
        «unexpected EOF while looking for matching `)'» — і не виконалась
        узагалі; усі коротші команди того ж заходу пройшли. Хто саме ріже рядок
        на шляху до контейнера, не встановлено, тож від довжини рядка `exec` ми
        просто не залежимо. Саме файлом, а не через stdin оболонки: закриття
        запису посеред сесії на тому ж шляху не перевірене, а SFTP і короткий
        `exec` на ньому вже відпрацювали.
        """
        longest = max((len(ln) for ln in cmd.splitlines()), default=0)
        wire = cmd
        out: list[str] = []
        with _channel("команда на машині"):
            if longest > LONG_COMMAND:
                script = f"/tmp/.nysh-{uuid.uuid4().hex[:12]}.sh"
                with self.sftp.open(script, "w") as fh:
                    fh.write(cmd if cmd.endswith("\n") else cmd + "\n")
                wire = f"sh {script}; nysh_rc=$?; rm -f {script}; exit $nysh_rc"
            _, stdout, stderr = self._client.exec_command(wire, timeout=timeout,
                                                          get_pty=False)
            # 🔴 stderr читається ОДНОЧАСНО зі stdout, а не після. Обидва потоки
            # ділять одне вікно каналу (типово 2 МБ), і paramiko поповнює його
            # лише тоді, коли дані ЧИТАЮТЬ: команда, яка написала в stderr понад
            # вікно, стає на записі, stdout не закривається ніколи — і ми висимо
            # на `readline`, доки не спрацює таймаут, а без нього — вічно.
            # Встановлення пакетів і `apt-get` пишуть у stderr саме стільки.
            err_box: list[bytes | BaseException] = []

            def drain() -> None:
                try:
                    err_box.append(bytes(stderr.read()))
                except BaseException as exc:      # віддамо основному потоку
                    err_box.append(exc)

            reader = threading.Thread(target=drain, daemon=True,
                                      name="nysh-ssh-stderr")
            reader.start()
            try:
                for raw in iter(stdout.readline, ""):
                    line = raw.rstrip("\r\n")
                    out.append(line)
                    if on_line is not None:
                        on_line(line)
                rc = int(stdout.channel.recv_exit_status())
            finally:
                # Зі стелею: потік-демон не має права тримати нас довше за саму
                # команду, хоч би що сталося з каналом.
                reader.join(timeout or 60.0)
            got = err_box[0] if err_box else b""
            if isinstance(got, BaseException):
                raise got
            err = got.decode("utf-8", "replace")
        return Completed(rc=rc, out="\n".join(out), err=err)

    def spawn(self, cmd: str, *, log: str, pidfile: str) -> int:
        """Пустити відчеплено і повернути pid.

        🔴 `setsid` обов'язковий: без нього процес лишається в групі сесії SSH
        і вмирає разом із нею — тобто рівно тоді, коли обірветься канал, заради
        переживання якого все це й робиться.
        """
        # 🔴 pid друкується з міткою і читається ЗА НЕЮ, а не як «усі цифри
        # виводу»: оболонка під sshd виконує `~/.bashrc` і motd, і будь-яка
        # цифра звідти («GPU 0: …») ставала префіксом pid — далі `alive()`
        # казав «мертвий», `adopt` не підхоплював, а `stop` бив чужий процес.
        wrapped = (f"setsid nohup sh -c {shlex.quote(cmd)} "
                   f"> {shlex.quote(log)} 2>&1 < /dev/null & "
                   f"echo $! > {shlex.quote(pidfile)}; echo nysh_pid=$!")
        got = self.run(wrapped, timeout=CONNECT_TIMEOUT)
        m = re.search(r"^nysh_pid=(\d+)\s*$", got.out, re.M)
        if m is None:
            raise CloudError(
                f"не вдалось запустити роботу на машині: rc={got.rc} "
                f"{got.err.strip() or got.out.strip()}")
        return int(m.group(1))

    def alive(self, pid: int) -> bool:
        """Чи живий той процес. Перевірка за pid, ніколи не за патерном."""
        if pid <= 0:
            return False
        got = self.run(f"kill -0 {int(pid)} 2>/dev/null && echo nysh_job=A "
                       f"|| echo nysh_job=D", timeout=CONNECT_TIMEOUT)
        # 🔴 «Мертвий» — лише ЯВНА відповідь машини. Доти мертвим вважалось усе,
        # що не скінчилось на «A», зокрема порожній вивід обірваного каналу
        # (rc=-1): нагляд читав це як «робота скінчилась», забирав 40% справи,
        # виносив `incomplete` і гасив машину, на якій читання йшло далі.
        m = re.search(r"^nysh_job=([AD])\s*$", got.out, re.M)
        if m is None:
            raise ChannelDropped(
                f"машина не відповіла, чи живий pid {pid} (rc={got.rc}): "
                f"{(got.err or got.out).strip()[-160:] or 'порожній вивід'}")
        return m.group(1) == "A"

    def kill(self, pid: int) -> None:
        """Зупинити роботу за pid — разом із групою, яку створив `setsid`."""
        if pid > 0:
            self.run(f"kill -TERM -{int(pid)} 2>/dev/null || kill -TERM {int(pid)}"
                     f" 2>/dev/null || true", timeout=CONNECT_TIMEOUT)

    # ── файли ────────────────────────────────────────────────────────────────
    @property
    def sftp(self) -> Any:
        if self._sftp is None:
            self._sftp = self._client.open_sftp()
            # ⚠ Без цього великий файл рветься на тихому каналі: качання йде
            # без жодного пакета в зворотний бік, і NAT вважає сесію мертвою.
            self._sftp.get_channel().settimeout(300.0)
        return self._sftp

    def _say(self, text: str) -> None:
        """Нотатка транспорту — для того, хто веде захід.

        Транспорт не знає ні про стан заходу, ні про консоль, тож складає
        сказане в `notes`; забирає їх викликач (`cloud.run`). Мовчазний відкат
        на повільний шлях виглядав би як «заливка чомусь іде годину».
        """
        self.notes.append(text)

    def _remote_size(self, remote: str) -> int:
        """Розмір файла НА МАШИНІ, або -1. Приймач передачі — він, не код виходу."""
        got = self.run(f"echo nysh_size=$(stat -c %s {shlex.quote(remote)} "
                       f"2>/dev/null)", timeout=CONNECT_TIMEOUT)
        m = re.search(r"^nysh_size=(\d+)\s*$", got.out, re.M)
        return int(m.group(1)) if m else -1

    def _scp(self, *, local: Path, remote: str, upload: bool, size: int) -> bool:
        """Передати файл системним `scp`. `False` — швидкого шляху не вийшло.

        🔴 Навіщо взагалі другий транспорт. SFTP у paramiko дає 0.4–0.45 МБ/с
        при домашньому аплінку 15 МБ/с (заміряно на заливці кадрів): вузьке
        місце — вікно й підтвердження самої бібліотеки, не канал. На своїй
        машині це терпіння, на орендованій — години оплаченого простою: бокс
        уже тарифікується, а кадри ще їдуть.

        🔴 `False` — не помилка, а «їдьмо звичайним шляхом»: немає `scp` у
        PATH, дивний шлях, відмова автентифікації, таймаут. Причина лягає в
        нотатки, файл їде через SFTP. Кидати тут виняток означало б, що
        зручність зламала захід, який без неї просто тривав би довше.
        """
        exe = shutil.which("scp")
        if exe is None:
            self._say("системного `scp` немає в PATH — файл їде через SFTP "
                      "(повільніше в рази; OpenSSH є у Windows 10+, Linux, macOS)")
            return False
        host = self.host
        # Шлях на машині їде до `scp` без лапок: старий протокол пропускає його
        # крізь оболонку, новий (SFTP усередині) — ні, і лапки, потрібні
        # одному, ламають інший. Тому швидкий шлях — лише для шляхів, яким
        # лапки не потрібні ні там, ні там; решта їде через SFTP.
        if not _SCP_SAFE_RE.match(remote) or ":" in host.host:
            self._say(f"шлях «{remote}» не годиться для `scp` без лапок — SFTP")
            return False
        # Опис машини міг прийти в обхід `load_hosts` (стан заходу, `box.meta`),
        # тож перевірка — ще й тут, перед самим командним рядком.
        bad = unsafe_endpoint(host.user, host.host)
        if bad:
            self._say(f"{bad} — `scp` не викликаємо, файл їде через SFTP")
            return False
        known = str(_known_hosts_path())
        cmd = [exe, "-q", "-P", str(host.port),
               # 🔴 Жодного запиту з клавіатури: `scp`, який питає пароль у
               # процесі без термінала, висить до таймауту мовчки.
               "-o", "BatchMode=yes",
               # Той самий файл відбитків і та сама політика, що в `connect`:
               # новий хост записується (орендований бокс щоразу новий), а
               # ЗМІНЕНИЙ ключ відомого хоста — відмова. Системний файл не
               # чіпаємо й тут.
               "-o", "UserKnownHostsFile=" + (f'"{known}"' if " " in known else known),
               "-o", "StrictHostKeyChecking=accept-new",
               "-o", f"ConnectTimeout={int(CONNECT_TIMEOUT)}",
               "-o", f"ServerAliveInterval={KEEPALIVE_SEC}",
               "-o", "ServerAliveCountMax=6"]
        if host.key:
            cmd += ["-i", str(Path(host.key).expanduser()),
                    "-o", "IdentitiesOnly=yes"]
        # 🔴 Локальний файл — відносним іменем від власної теки. `C:\…` для
        # `scp` виглядає як «хост C», і частина збірок саме так його й читає.
        there = f"{host.user}@{host.host}:{remote}"
        here = f"./{local.name}"
        # `--`: далі лише позиційні аргументи, навіть якщо щось почнеться з
        # дефіса (аудит 29.09.2026; `scp` і в Windows OpenSSH розбирає getopt).
        cmd += ["--"] + ([here, there] if upload else [there, here])
        # Стеля часу — від обсягу, із запасом на найповільніший прийнятний
        # канал (50 КБ/с): таймаут мусить ловити зависання, а не повільність.
        limit = 300.0 + size / 50_000.0
        try:
            done = subprocess.run(cmd, cwd=str(local.parent), capture_output=True,
                                  text=True, encoding="utf-8", errors="replace",
                                  timeout=limit, check=False,
                                  stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired) as exc:
            self._say(f"`scp` не спрацював ({type(exc).__name__}) — SFTP")
            return False
        if done.returncode != 0:
            why = (done.stderr or "").strip().splitlines()
            self._say(f"`scp` відмовив (rc={done.returncode}"
                      + (f": {why[-1][:160]}" if why else "") + ") — SFTP")
            return False
        return True

    def put(self, local: Path, remote: str) -> int:
        local = Path(local)
        self.mkdirs(str(Path(remote).parent).replace("\\", "/"))
        want = local.stat().st_size
        if want >= FAST_PATH_BYTES and self._scp(local=local, remote=remote,
                                                 upload=True, size=want):
            # 🔴 Приймач — розмір на машині, а не нульовий код `scp`: обірваний
            # канал лишає файл, який виглядає як покладений.
            got = self._remote_size(remote)
            if got == want:
                return got
            self._say(f"після `scp` на машині {got} байт замість {want} — "
                      f"перекладаємо через SFTP")
        with _channel(f"заливка {local.name}"):
            self.sftp.put(str(local), remote)
            # 🔴 Звіряємо розмір одразу. Обірвана заливка лишає файл, який
            # виглядає як покладений, і виявляється це вже на боксі — після
            # оренди, після встановлення рушія, тобто найдорожчим способом.
            got = int(self.sftp.stat(remote).st_size)
        if got != want:
            raise CloudError(
                f"файл доїхав неповним: {local.name} — {got} байт замість {want}")
        return got

    def get(self, remote: str, local: Path) -> int:
        local = Path(local)
        local.parent.mkdir(parents=True, exist_ok=True)
        # Качаємо у тимчасовий і перейменовуємо: обірване качання не має
        # виглядати як привезений результат.
        tmp = local.with_name(local.name + ".part")
        # Великий результат (тисячі текстів і логи одним архівом) — тим самим
        # швидким шляхом, що й заливка: машина тарифікується й тоді, коли з неї
        # забирають.
        want = self._remote_size(remote)
        if want >= FAST_PATH_BYTES and self._scp(local=tmp, remote=remote,
                                                 upload=False, size=want):
            if tmp.is_file() and tmp.stat().st_size == want:
                tmp.replace(local)
                return want
            self._say("після `scp` файл неповний — забираємо через SFTP")
        with _channel(f"забір {Path(remote).name}"):
            self.sftp.get(remote, str(tmp))
        tmp.replace(local)
        return local.stat().st_size

    def listdir(self, remote: str) -> list[str]:
        try:
            with _channel("перелік теки"):
                return list(self.sftp.listdir(remote))
        except FileNotFoundError:
            return []

    def exists(self, remote: str) -> bool:
        try:
            with _channel("перевірка файла"):
                self.sftp.stat(remote)
            return True
        except FileNotFoundError:
            return False

    def read_text(self, remote: str, *, limit: int = 1 << 20) -> str:
        """Прочитати невеликий файл машини (лог, стан, підсумок)."""
        try:
            with _channel("читання файла"), self.sftp.open(remote, "r") as fh:
                return bytes(fh.read(limit)).decode("utf-8", "replace")
        except FileNotFoundError:
            return ""

    def mkdirs(self, remote: str) -> None:
        self.run(f"mkdir -p {shlex.quote(remote)}", timeout=CONNECT_TIMEOUT)

    def close(self) -> None:
        try:
            if self._sftp is not None:
                self._sftp.close()
        finally:
            self._sftp = None
            self._client.close()


def _known_hosts_path() -> Path:
    """Файл відбитків машин, з якими застосунок уже знайомився.

    У профілі користувача, а не в просторі: простір кладуть у git і в хмарну
    синхронізацію, а відбитки — властивість цієї машини й цієї людини.
    """
    from platformdirs import user_config_dir

    return Path(user_config_dir("nyshporka", appauthor=False)) / "known_hosts"


def _append_policy(paramiko: Any, known: Path) -> Any:
    """Політика першого знайомства, яка ДОПИСУЄ рядок, а не переписує файл.

    🔴 Штатна `AutoAddPolicy` зберігає весь набір ключів зі своєї пам'яті поверх
    файла. Два заходи, що одночасно знайомляться з двома свіжими боксами,
    читають той самий файл, і той, хто пише другим, стирає відбиток першого:
    наступне з'єднання з першим боксом знову «перше знайомство» — тобто саме
    тоді, коли на боксі вже лежать скани, звірка відбитка мовчки вимикається.
    Один рядок у кінець під замком нічого чужого не зачіпає.
    """

    class AppendHostKey(paramiko.MissingHostKeyPolicy):  # type: ignore[misc]
        def missing_host_key(self, client: Any, hostname: str, key: Any) -> None:
            client._host_keys.add(hostname, key.get_name(), key)
            line = f"{hostname} {key.get_name()} {key.get_base64()}\n"
            try:
                from nyshporka.core.xrate import _locked

                with _locked(known.with_name(known.name + ".lock"), timeout=30.0), \
                        known.open("a", encoding="utf-8", newline="\n") as fh:
                    fh.write(line)
            except Exception as exc:
                # Не записали — з'єднання однаково довірене на цей сеанс; гірше
                # було б упустити орендовану машину через файл відбитків. Але
                # вголос (аудит 29.09.2026): мовчки наступне з'єднання знову
                # «перше знайомство», і підміну машини ніхто не помітить.
                import sys

                print(f"⚠ відбиток ключа {hostname} не записано у {known} "
                      f"({type(exc).__name__}: {exc}) — наступне з'єднання "
                      f"не зможе звірити, що це та сама машина",
                      file=sys.stderr)

    return AppendHostKey()


def _load_key(path: Path) -> Any:
    """Ключ явним типом.

    🔴 Не `key_filename=`. Paramiko при ньому перебирає типи сам і спотикається
    на розборі DSA — виняток летить із парсера чужого формату, а виглядає як
    відмова автентифікації, тобто веде розслідування зовсім не туди.
    """
    import paramiko

    _quiet_paramiko()
    last: Exception | None = None
    for cls in (paramiko.Ed25519Key, paramiko.RSAKey, paramiko.ECDSAKey):
        try:
            return cls.from_private_key_file(str(path))
        except paramiko.PasswordRequiredException:
            # 🔴 Окремо від «не той тип»: ключ ЧИТАЄТЬСЯ, він просто
            # зашифрований парольною фразою. Сказати тут «не читається жодним
            # відомим типом» означає відправити людину шукати формат ключа
            # замість пароля — а захід іде без людини, і спитати фразу нікому.
            raise AuthError(
                f"ключ {path} захищений парольною фразою, а захід іде без "
                f"людини — спитати її нікому. Дайте ключ без фрази (`ssh-keygen "
                f"-p -f {path}` знімає її) або вкажіть інший: `nysh cloud hosts "
                f"add <ім'я> <user@host> --key <шлях>`.") from None
        except Exception as exc:      # не той тип — пробуємо наступний
            last = exc
    raise AuthError(f"ключ {path} не читається жодним відомим типом "
                    f"(ed25519/rsa/ecdsa): {last}")


class SshBackend:
    """Машина, яка в людини вже є."""

    id = "ssh"
    label = "Своя машина по SSH"
    #: Порожньо: не орендує, не тарифікує, гасити нічого.
    caps: frozenset[str] = frozenset()

    def acquire(self, need: Need, *, target: str = "") -> Box:
        host = find_host(target)
        if host is None:
            known = ", ".join(h.name for h in load_hosts()) or "(жодної)"
            raise CloudError(
                f"не знаю машини «{target}». Записані: {known}. "
                f"Додати: `nysh cloud hosts add <ім'я> <user@host[:порт]>`, "
                f"або вкажіть адресу прямо.")
        return self._box(host)

    def connect(self, box: Box) -> SshSession:
        from nyshporka.sources.http import offline

        if offline():
            raise CloudError("мережу вимкнено (NYSHPORKA_NO_NETWORK) — до машини по SSH "
                             "не підключаємось")
        host = self._host_of(box)
        try:
            import paramiko
        except ImportError:
            raise SshUnavailable() from None

        client = paramiko.SSHClient()
        # 🔴 Відбиток машини ЗВІРЯЄТЬСЯ. Доти тут стояв голий `AutoAddPolicy`
        # без жодного `load_*_host_keys`, тобто `known_hosts` не читався ніколи
        # — ні системний, ні свій — і будь-хто на шляху міг підставити свій sshd:
        # він дістав би скани справи і віддав би власний `result.tar`.
        # Схема: довіра при першому знайомстві (новий хост записується у власний
        # файл застосунку, бо орендований бокс щоразу новий і питати людину про
        # нього — обряд без змісту), а ЗМІНЕНИЙ ключ відомого хоста — відмова.
        # Свій файл, а не `~/.ssh/known_hosts`: чужий файл не правимо.
        with contextlib.suppress(Exception):   # немає файла / нечитабельний
            client.load_system_host_keys()
        known = _known_hosts_path()
        try:
            known.parent.mkdir(parents=True, exist_ok=True)
            known.touch(exist_ok=True)
            client.load_host_keys(str(known))
        except OSError:                  # pragma: no cover — read-only профіль
            pass
        client.set_missing_host_key_policy(_append_policy(paramiko, known))
        kwargs: dict[str, Any] = {
            "hostname": host.host, "port": host.port, "username": host.user,
            "timeout": CONNECT_TIMEOUT, "banner_timeout": CONNECT_TIMEOUT,
            "auth_timeout": CONNECT_TIMEOUT}
        if host.key:
            kwargs["pkey"] = _load_key(Path(host.key).expanduser())
            kwargs["look_for_keys"] = False
            kwargs["allow_agent"] = False
        try:
            client.connect(**kwargs)
        except Exception as exc:
            name = type(exc).__name__
            if name == "BadHostKeyException":
                raise AuthError(
                    f"відбиток {host.target} НЕ ЗБІГАЄТЬСЯ із записаним — на "
                    f"шляху може стояти чужа машина. Якщо це ваш сервер після "
                    f"перевстановлення або бокс на тій самій адресі, приберіть "
                    f"рядок «{host.host}» з {known} і повторіть.") from exc
            if "Authentication" in name:
                raise AuthError(
                    f"{host.target} не прийняв ключ. Перевірте `key` в описі "
                    f"машини й доступ: `ssh {host.user}@{host.host}`") from exc
            raise BoxNotReady(
                f"{host.target} не відповідає ({name}: {exc})") from exc
        tr = client.get_transport()
        if tr is not None:
            tr.set_keepalive(KEEPALIVE_SEC)
        return SshSession(client, host)

    def release(self, box: Box, *, why: str = "") -> None:
        """Нічого не гасить — машина не наша.

        Мовчки й без помилки: `release` кличеться з `finally` на кожному шляху,
        і бекенд, який тут відмовляє, перетворював би звичайне завершення на
        збій.
        """
        return None

    def find(self, box_id: str) -> Box | None:
        host = find_host(box_id)
        return self._box(host) if host is not None else None

    # ── внутрішнє ────────────────────────────────────────────────────────────
    def _box(self, host: Host) -> Box:
        return Box(id=host.name, backend=self.id, label=host.target,
                   cores=host.cores, vram_gb=host.vram_gb, ram_gb=host.ram_gb,
                   gpus=host.gpus, price_usd_h=None,
                   meta={"host": json.loads(json.dumps(host.as_dict()))})

    def _host_of(self, box: Box) -> Host:
        raw = box.meta.get("host") if isinstance(box.meta, dict) else None
        if isinstance(raw, dict) and raw.get("host"):
            return Host(
                name=str(raw.get("name") or raw["host"]),
                user=str(raw.get("user") or "root"), host=str(raw["host"]),
                port=int(raw.get("port") or 22), key=str(raw.get("key") or ""),
                workdir=str(raw.get("workdir") or DEFAULT_WORKDIR),
                python=str(raw.get("python") or "python3"),
                cores=float(raw.get("cores") or 0.0),
                vram_gb=float(raw.get("vram_gb") or 0.0),
                ram_gb=float(raw.get("ram_gb") or 0.0),
                gpus=int(raw.get("gpus") or 1))
        # Стан заходу пережив зміну опису машини — беремо з переліку заново.
        host = find_host(box.id)
        if host is None:
            raise CloudError(f"машина «{box.id}» зникла з переліку — "
                             f"опис заходу є, а адреси немає")
        return host
