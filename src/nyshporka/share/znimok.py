"""📷 Знімок простору для пачки: які прогони в кожної справи — раз на пачку.

🔴 Щоб спакувати одну справу, треба знати всі прогони простору: котрі з них її,
котрі — читання плівки, чиї сторінки сховав облік власників. Доти це тримав
кожен воркер пачки — свою копію переліку на 57 тис. прогонів (понад 1 ГБ
пам'яті) — і кожен окремо перебудовував її, щойно поруч щось мінялось. Заливка
22.12.2026: 572 справи за 1 год 51 хв, з них 40 % часу обидва воркери стояли в
перебудові, а на шість воркерів не вистачило пам'яті.

Тут перелік читається один раз, в окремому процесі, який після цього
завершується (`batch._zniaty`), а воркер дістає лише відповіді про справи пачки.

🔴 Що лишається живим у воркері, а не зі знімка: ручні прив'язки (`cases bind`),
мети прогонів (чужий, замір, проба), позначка private, картка. Знімку пачки буває
година-дві, а це рішення людини про те, чого віддавати не можна: застигнувши, вони
пустили б у відкритий пул текст, який уже заборонили.

🔴 Знімок не вгадує, а каже, що застарів (`zastarilo`): з'явився новий прогін
справи, свій прогін став чужим, змінилась прив'язка, декларація плівки чи запис
справи в бібліотеці (виправлена шифра). Така справа не пакується зі старого —
пачка знімає простір ще раз (`batch.viddaty`).
Зміни, що справи не стосуються (сусідня сесія читає інший фонд), її не чіпають.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
from collections.abc import Iterable, Iterator
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: Хто ця тека прогону: (ключ справи з мети, тека кадрів).
Tozhsamist = tuple[str, str]
#: Області, які пакуються: справа або один прогін (`publish.resolve_runs`).
SPRAVA = ("case", "run")


@dataclass
class Znimok:
    """Відповіді переліку прогонів для справ пачки — і чим перевірити їхню свіжість."""

    #: область справи (`htr_store.runs_for_scope`) за тим, як її названо в пачці
    oblasti: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: справи, яких перелік не розпізнав: текст відмови
    vidmovy: dict[str, str] = field(default_factory=dict)
    #: прогони, що читають плівку (`owners.film_runs`)
    plivky: frozenset[str] = frozenset()
    #: прогін → скільки сторінок сховала таблиця `align` (`owners.replaced_bulk`)
    zamineno: dict[str, int] = field(default_factory=dict)
    #: ті самі прогони → основи схованих сторінок (`owners.hidden_bulk`)
    skhovano: dict[str, frozenset[str]] = field(default_factory=dict)
    #: усі теки прогонів на мить знімка: нове — те, чого тут немає
    imena: frozenset[str] = frozenset()
    #: свої прогони справ → ким вони були на мить знімка
    svoi: dict[str, Tozhsamist] = field(default_factory=dict)
    #: справа → ручні прив'язки, що її стосуються (`Pryviazky.spravy`)
    pryviazani: dict[str, frozenset[tuple[str, str]]] = field(default_factory=dict)
    #: ключ справи → відбиток декларацій плівок (`reels.json`), що її називають
    deklaratsii: dict[str, str] = field(default_factory=dict)
    #: штамп бібліотеки справ і карти переїзду ключів (`htr_store._canon_stamp`)
    biblioteka: tuple[str, str] = ("", "")
    #: ключ справи → відбиток її записів у бібліотеці (`Biblioteka.vidbytok`)
    zapysy: dict[str, str] = field(default_factory=dict)

    def oblast(self, scope: str) -> dict[str, Any] | None:
        """Область справи або `None` — справи у знімку немає. ValueError — той
        самий, яким відмовив би перелік."""
        if scope in self.vidmovy:
            raise ValueError(self.vidmovy[scope])
        got = self.oblasti.get(scope)
        # копія: пакувальник дописує в неї пропущені прогони
        return None if got is None else dict(got)

    def zastarilo(self, scope: str, novi: Novi) -> str:
        """Чому за цим знімком справу пакувати вже не можна; порожньо — можна."""
        from nyshporka.cases import owners as OW
        from nyshporka.core.scope import read_scope

        # Штамп прив'язок — першим: він же скидає кеш прив'язок цього процесу,
        # і далі їх читає відбір голосів (`publish.choose_voices`).
        OW._ovr_sig()
        got = self.oblasti.get(scope)
        if got is None or got.get("kind") not in SPRAVA:
            return ""                   # відмову скаже саме пакування
        with read_scope():
            return self._shcho_zminylos(scope, got, novi)

    def _shcho_zminylos(self, scope: str, got: dict[str, Any], novi: Novi) -> str:
        from nyshporka import htr_store as S

        key = str(got.get("key") or "")
        if key and (_deklaratsii({key}, _pokryttia()).get(key, "")
                    != self.deklaratsii.get(key, "")):
            return "змінилися декларації плівок цієї справи"
        moi = [str(r.get("name") or "") for r in got.get("rows") or []]
        for name in moi:
            teper = _tozhsamist(name)
            if teper is None:
                return f"прогону {name} вже немає"
            if teper != self.svoi.get(name):
                return f"прогін {name} тепер іншої справи чи теки"
        if S._canon_stamp() != self.biblioteka:
            why = self._inshyi_kliuch(scope, got)
            if why:
                return why
        if Pryviazky().spravy(key, moi) != self.pryviazani.get(scope, frozenset()):
            return "змінилися ручні прив'язки справи"
        teky = {S.frames_dir_key(self.svoi[n][1]) for n in moi if n in self.svoi} - {""}
        for name, (kliuch, teka) in novi.pislia(self.imena).items():
            if ((key and kliuch and S._canon_case_key(kliuch) == key)
                    or S.frames_dir_key(teka) in teky
                    or any(name.startswith(n + "-") for n in moi)):
                return f"з'явився новий прогін {name}"
        return ""

    def _inshyi_kliuch(self, scope: str, got: dict[str, Any]) -> str:
        """Бібліотека змінилась — чи зачепило це справу. Чию книгу читав прогін,
        каже не лише його мета, а й запис його теки: виправлена людиною шифра
        переводить прогони під інший ключ, не торкаючись мет.

        🔴 Питається саме ця справа: файл бібліотеки один на простір і міняється
        від роботи з будь-якою."""
        from nyshporka import htr_store as S
        from nyshporka.library import describe_case
        from nyshporka.pagestore.store import resolve_case

        key = str(got.get("key") or "")
        if key and Biblioteka().vidbytok(key) != self.zapysy.get(key, ""):
            return "змінився запис справи в бібліотеці"
        for r in got.get("rows") or []:
            teper = S._decorate({k: r.get(k) for k in ("case_dir", "case_key")}, describe_case)
            if teper["case_canon"] != str(r.get("case_canon") or ""):
                return f"прогін {r.get('name')} тепер справи {teper['case_canon'] or 'без ключа'}"
        if got.get("kind") == "case":
            try:
                teper_key = resolve_case(scope).key
            except ValueError as exc:
                return f"справу «{scope}» більше не розпізнано ({exc})"
            if teper_key != key:
                return f"«{scope}» тепер означає справу {teper_key}"
        return ""


class Novi:
    """Прогони, що з'явились після знімка, — одна пам'ять на процес-воркер.

    Корінь обходиться заново, лише коли змінився його час (з'явилась чи зникла
    тека), і читаються мети тільки нових тек, а не всього простору.
    """

    def __init__(self) -> None:
        self._korin: tuple[str, int] = ("", -1)
        self._imena: frozenset[str] = frozenset()
        self._hto: dict[str, Tozhsamist] = {}

    def pislia(self, buly: frozenset[str]) -> dict[str, Tozhsamist]:
        from nyshporka import htr_store as S

        root = S.htr_root()
        try:
            chas = os.stat(root).st_mtime_ns
        except OSError:
            return {}
        if self._korin != (str(root), chas):
            if self._korin[0] != str(root):
                self._hto = {}          # інший простір: ті самі імена — інші прогони
            self._imena = teky_prohoniv(root)
            self._korin = (str(root), chas)
        out: dict[str, Tozhsamist] = {}
        for name in self._imena - buly:
            if name not in self._hto:
                hto = _tozhsamist(name)
                if hto is None:
                    continue            # мети ще немає: спитати наступного разу
                self._hto[name] = hto
            out[name] = self._hto[name]
        return out


def teky_prohoniv(root: Path) -> frozenset[str]:
    """Імена тек під коренем прогонів — без `stat` на кожну."""
    try:
        with os.scandir(root) as it:
            return frozenset(e.name for e in it if e.is_dir())
    except OSError:
        return frozenset()


def _tozhsamist(name: str) -> Tozhsamist | None:
    """Чий прогін за його метою; `None` — мети немає чи вона не читається.

    Саме ці два поля, а не час мети: прогін, який дочитується просто зараз,
    міняє мету щосторінки, але справа його від цього інакшою не стає."""
    from nyshporka import htr_store as S
    from nyshporka.cloud.verify import META_NAME
    from nyshporka.utils.atomic import CorruptFileError, read_json

    try:
        # повз пам'ять `load_meta`: мета справи важить мегабайти, а потрібні
        # з неї два поля — воркер пачки не має їх накопичувати
        meta = read_json(S.htr_root() / name / META_NAME, default=None)
    except (CorruptFileError, OSError):
        return None
    if not isinstance(meta, dict) or not meta:
        return None
    return str(meta.get("case_key") or "").strip(), str(meta.get("case_dir") or "")


def _vidbytok(riadky: Iterable[str]) -> str:
    return hashlib.blake2b("\n".join(sorted(riadky)).encode("utf-8"), digest_size=8).hexdigest()


def _pokryttia() -> list[dict[str, Any]]:
    """Декларації покриття плівок (`reels.json`) на цю мить."""
    from nyshporka.cases import owners as OW

    return list(OW.load_reels()["coverage"])


def _deklaratsii(kliuchi: set[str], pokryttia: list[dict[str, Any]]) -> dict[str, str]:
    """Відбитки декларацій покриття за ключем справи. Чужі декларації справи не
    міняють, тож звіряються лише її записи."""
    out: dict[str, list[str]] = {}
    for c in pokryttia:
        key = str(c.get("key") or "")
        if key in kliuchi:
            out.setdefault(key, []).append(json.dumps(c, sort_keys=True, ensure_ascii=False))
    return {k: _vidbytok(v) for k, v in out.items()}


class Biblioteka:
    """Бібліотека справ і карта переїзду ключів на цю мить."""

    #: Від чого в записі залежить, чиї це прогони і що стоятиме в пакеті.
    POLIA = ("key", "path", "raw_path", "shifra", "title", "frames")

    def __init__(self) -> None:
        from nyshporka import htr_store as S
        from nyshporka.library import library_lookup

        # Штамп — до читання: зміниться файл між ними, і справу перевірять зайвий раз.
        self.shtamp = S._canon_stamp_now()
        self._zapysy = library_lookup().entries
        self._pereizdy = S._recorded_moves()

    def vidbytok(self, key: str) -> str:
        """Записи цієї справи й ключі, що переїхали в неї; порожньо — жодного."""
        svoi = [json.dumps([str(e.get(p) or "") for p in self.POLIA], ensure_ascii=False)
                for e in self._zapysy if e.get("key") == key]
        svoi += [f"{z} → {key}" for z, kudy in self._pereizdy.items() if kudy == key]
        return _vidbytok(svoi) if svoi else ""


class Pryviazky:
    """Ручні прив'язки прогонів (`cases bind`) на цю мить."""

    def __init__(self) -> None:
        from nyshporka import htr_store as S

        #: прогін → канонічний ключ; порожньо — людина зробила прогін нічиїм
        self.kudy = {n: S._canon_case_key(k or "") for n, k in S._bound_runs().items()}
        self.do_spravy: dict[str, set[str]] = {}
        for n, k in self.kudy.items():
            self.do_spravy.setdefault(k, set()).add(n)

    def spravy(self, key: str, prohony: Iterable[str]) -> frozenset[tuple[str, str]]:
        """Прив'язки, від яких залежить справа: і ті, що ведуть ДО неї, і ті, що
        стосуються її прогонів.

        🔴 Другі — окремо: прогін, який людина зробила нічиїм чи віддала іншій
        справі, під ключем цієї вже не значиться, а мета його й далі каже, що
        він її. Без них зняте рішенням людини поїхало б у пул."""
        svoi = {n for n in prohony if n in self.kudy}
        if key:
            svoi |= self.do_spravy.get(key, set())
        return frozenset((n, self.kudy[n]) for n in svoi)


def zniaty(spravy: Iterable[str]) -> Znimok:
    """Зняти простір для справ пачки: один перелік прогонів на всі."""
    from nyshporka import htr_store as S
    from nyshporka.cases import owners as OW
    from nyshporka.core.scope import read_scope

    zn = Znimok()
    # 🔴 Усе, чим знімок звіряється, — ДО переліку. Він читається десятки секунд, і
    # зміна, що сталась тим часом, виглядатиме новою: зайвий захід, а не справа,
    # яка мовчки поїхала за старими рядками.
    OW._ovr_sig()
    zn.imena = teky_prohoniv(S.htr_root())
    bib = Biblioteka()
    zn.biblioteka = bib.shtamp
    ruchni = Pryviazky()
    pokryttia = _pokryttia()
    with read_scope(), S.one_listing():
        for scope in dict.fromkeys(str(s or "").strip() for s in spravy):
            if not scope:
                continue
            try:
                zn.oblasti[scope] = S.runs_for_scope(scope)
            except ValueError as exc:
                zn.vidmovy[scope] = str(exc)
        try:
            zn.plivky = frozenset(OW.film_runs())
        except Exception:
            zn.plivky = frozenset()     # так само, як `choose_voices` без обліку
        zn.zamineno = OW.replaced_bulk(sorted(zn.imena))
        zn.skhovano = OW.hidden_bulk(sorted(zn.zamineno))
        kliuchi = {str(o.get("key") or "") for o in zn.oblasti.values()} - {""}
    zn.deklaratsii = _deklaratsii(kliuchi, pokryttia)
    zn.zapysy = {k: bib.vidbytok(k) for k in kliuchi}
    for scope, o in zn.oblasti.items():
        if o.get("kind") not in SPRAVA:
            continue                    # серія фонду — не справа, пакувальник відмовить
        rows = o.get("rows") or []
        zn.pryviazani[scope] = ruchni.spravy(str(o.get("key") or ""),
                                             [str(r.get("name") or "") for r in rows])
        for r in rows:
            # 🔴 З рядка, а не з мети наново: звірятись має те, за чим справу дібрано.
            zn.svoi[str(r.get("name") or "")] = (str(r.get("case_key") or "").strip(),
                                                 str(r.get("case_dir") or ""))
    return zn


_POTOCHNYI: ContextVar[Znimok | None] = ContextVar("share_znimok", default=None)


def potochnyi() -> Znimok | None:
    """Знімок, за яким зараз пакується справа; `None` — поза пачкою."""
    return _POTOCHNYI.get()


@contextlib.contextmanager
def za_znimkom(zn: Znimok | None) -> Iterator[None]:
    """Пакувати за цим знімком (`publish.resolve_runs`). ContextVar, а не змінна
    модуля: справи пачки йдуть і потоками одного процесу."""
    tok = _POTOCHNYI.set(zn)
    try:
        yield
    finally:
        _POTOCHNYI.reset(tok)
