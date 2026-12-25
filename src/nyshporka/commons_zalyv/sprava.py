"""📦 Справа на Commons: що можна віддати і що записати в паспорт після заливки.

Рішення дослідника 01.12.2026:

- віддає людина своїм обліковим записом Commons і лише за власною згодою в терміналі;
- лише **власна чи куплена зйомка**: у паспорті немає жодної адреси, звідки кадри взято.
  FamilySearch кадрів поширювати не дозволяє; сайт архіву чи Commons і так тримають копію;
- лише справа **не молодша за 75 років** (останній рік ≤ поточний − 75): у метриках і переписах
  — люди, чиї діти й онуки ще живуть.

До того ж: справа не позначена приватною (дані родини замовника), архів український (ліцензія
`{{PD-Ukraine}}`), шифра, роки й назва в паспорті є — вигадувати їх ніхто не буде.

Після заливки в паспорт лягають `commons_title` і `commons_url`: їх читає пакувальник Супряги
(`share.publish._refs_from_sidecar`), тож наступний `nysh share push` повезе посилання в пул.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from nyshporka.commons_zalyv import tekst as T
from nyshporka.commons_zalyv.api import ZalyvError

#: Скільки років має минути від останнього року справи.
DAVNIST = 75

#: Поля паспорта, які кажуть, що кадри взято з онлайн-джерела, а не знято чи куплено.
_ONLINE_POLIA = ("dgs", "fs_film", "film", "fsfiles_url", "base_url", "viewer_id", "viewer_url",
                 "babynyar_case", "fetched_from", "fetched_url", "fetched_ref", "source_url",
                 "duck_url", "commons_title", "commons_url", "purged_commons_verified",
                 "rendered_from", "dzherelo_url", "url", "links_fs")
#: `source` рядком: назва онлайн-джерела кадрів (завантажувач FamilySearch, `cases.acquire.write_meta`).
_ONLINE_SLOVA = re.compile(r"familysearch|commons|wikimedia|archium|babynyar|raduraksti|"
                           r"szukajwarchiwach|agad|сайт|онлайн|http", re.IGNORECASE)
#: Поля-довідки, а не джерело кадрів: скан ОПИСУ фонду, лист-замовлення архіву. 442-300-3
#: (замовна зйомка ЦДІАК) має `opys_scan` на Commons — це скан опису, кадри ж куплені.
_DOVIDKA = re.compile(r"^(opys|opis|inventory|order|letter|lyst)", re.IGNORECASE)
_URL = re.compile(r"(?:https?|ftp)://|www\.", re.IGNORECASE)
_ROK = re.compile(r"(?<!\d)(1[5-9]\d\d|20\d\d)(?!\d)")


class Vidmova(ZalyvError):
    """Цю справу на Commons не віддаємо; текст — чому."""


@dataclass(frozen=True)
class Sprava:
    teka: Path
    pasport: Path
    arkhiv: T.Arkhiv
    fond: str
    opys: str
    spr: str
    rik_vid: int
    rik_do: int
    nazva: str
    kadry: tuple[Path, ...] = field(default_factory=tuple)

    @property
    def shyfra(self) -> str:
        return f"{self.arkhiv.skor} {self.fond}-{self.opys}-{self.spr}"

    @property
    def nazva_failu(self) -> str:
        return T.nazva_spravy(self.arkhiv, self.fond, self.opys, self.spr, self.rik_vid,
                              self.rik_do, self.nazva)

    @property
    def roky(self) -> str:
        return T.roky_tekst(self.rik_vid, self.rik_do)

    @property
    def opys_tekst(self) -> str:
        return f"{self.shyfra}. {self.roky}. {self.nazva}"

    def storinka(self) -> str:
        return T.storinka(self.arkhiv, opys_tekst=self.opys_tekst, fond=self.fond,
                          opys=self.opys, spr=self.spr, rik_vid=self.rik_vid, rik_do=self.rik_do,
                          mova=T.mova(self.nazva))

    @property
    def baitiv(self) -> int:
        return sum(p.stat().st_size for p in self.kadry)


def _teky(teka: Path) -> list[Path]:
    """Де шукати паспорт: сама тека, для `…/pages` — і тека справи над нею, для теки справи — і
    її `pages/` (прийом купленої зйомки кладе `_source.json` туди: `nysh case …/pages`)."""
    if teka.name == "pages":
        return [teka, teka.parent]
    return [teka, teka / "pages"] if (teka / "pages").is_dir() else [teka]


def _pasport(teka: Path) -> tuple[Path, dict[str, Any], list[tuple[str, dict[str, Any]]]]:
    """`_source.json` (куди писати) і ВСІ файли паспорта — `_source.json` і `meta.json`.

    Купленій справі прийом зйомки пише обидва: шифру й роки — `nysh case` у
    `_source.json`, джерело й відбитки кадрів — у `meta.json`. Перевірка джерела мусить бачити
    обидва: адреса, що лежить лише в `meta.json`, теж робить кадри онлайн-копією."""
    from nyshporka.cases.register import SIDECAR

    vsi: list[tuple[str, dict[str, Any]]] = []
    holovnyi: Path | None = None
    for d in _teky(teka):
        for imia in (SIDECAR, "meta.json"):
            f = d / imia
            if not f.is_file():
                continue
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise Vidmova(f"паспорт {f} не читається: {exc}") from None
            if isinstance(data, dict):
                vsi.append((str(f), data))
                if imia == SIDECAR and holovnyi is None:
                    holovnyi = f
    if holovnyi is None:
        raise Vidmova(f"у теці {teka} немає паспорта справи ({SIDECAR}) — спершу `nysh case`")
    return holovnyi, dict(json.loads(holovnyi.read_text(encoding="utf-8"))), vsi


def _adresy(value: Any, shliakh: str = "") -> str:
    """Перша вебадреса в будь-якому рядковому значенні паспорта: `шлях = адреса`."""
    if isinstance(value, str):
        return f"{shliakh} = {value[:120]}" if _URL.search(value) else ""
    if isinstance(value, dict):
        items: Any = value.items()
    elif isinstance(value, list):
        items = ((f"[{i}]", v) for i, v in enumerate(value))
    else:
        return ""
    for k, v in items:
        if isinstance(k, str) and _DOVIDKA.search(k):
            continue
        got = _adresy(v, f"{shliakh}.{k}" if shliakh and not str(k).startswith("[") else
                      f"{shliakh}{k}")
        if got:
            return got
    return ""


def _online(teka: Path, fajly: list[tuple[str, dict[str, Any]]]) -> str:
    """Звідки кадри взято онлайн; порожньо — адреси немає (власна чи куплена зйомка).

    Будь-яка вебадреса в будь-якому полі обох файлів паспорта, поле з відомого переліку, `source`
    рядком із назвою онлайн-джерела («FamilySearch», «Wikimedia Commons»), посилання пакувальника.
    Зайва відмова тут дешевша за кадри FamilySearch на Commons."""
    from nyshporka.share.publish import _refs_from_sidecar

    for f, side in fajly:
        imia = Path(f).name
        for k in _ONLINE_POLIA:
            if side.get(k):
                return f"{imia}: {k} = {str(side[k])[:120]}"
        src = side.get("source")
        if isinstance(src, str) and _ONLINE_SLOVA.search(src):
            return f"{imia}: source = {src[:120]}"
        got = _adresy(side)
        if got:
            return f"{imia}: {got}"
    refs = _refs_from_sidecar(teka)
    if refs:
        r = refs[0]
        return f"{r.get('source')}: {r.get('ref')}"
    return ""


def _roky(side: dict[str, Any]) -> tuple[int, int] | None:
    roky: list[int] = []
    for k in ("year_from", "year_to"):
        try:
            if side.get(k) not in (None, ""):
                roky.append(int(side[k]))
        except (TypeError, ValueError):
            continue
    if not roky:
        roky = [int(m) for m in _ROK.findall(str(side.get("year") or side.get("years") or ""))]
    return (min(roky), max(roky)) if roky else None


def _kadry(teka: Path) -> tuple[Path, ...]:
    """Кадри теки, а коли їх немає — з підтеки `pages/` (так розкладає прийом купленої зйомки)."""
    from nyshporka.share.align import frames_sorted

    kadry = frames_sorted(teka)
    if not kadry and (teka / "pages").is_dir():
        kadry = frames_sorted(teka / "pages")
    return tuple(kadry)


def pereviryty(teka: Path, *, sohodni: datetime | None = None) -> Sprava:
    """Справа, яку можна віддати на Commons, — або `Vidmova` з причиною."""
    from nyshporka.cases import privacy
    from nyshporka.cases.register import RegisterError, parse_shifra
    from nyshporka.commons_zalyv.api import MAX_FILE

    teka = Path(teka)
    if not teka.is_dir():
        raise Vidmova(f"теки {teka} немає")
    pasport, side, fajly = _pasport(teka)
    if any(d.get(privacy.FIELD) for _, d in fajly):
        raise Vidmova("справу позначено приватною (private у паспорті) — на Commons вона не йде")
    dzherelo = _online(teka, fajly)
    if dzherelo:
        raise Vidmova("на Commons іде лише власна чи куплена зйомка, а кадри цієї справи "
                      f"взято з онлайн-джерела ({dzherelo})")
    shyfra = str(side.get("shifra") or "").strip()
    if not shyfra:
        raise Vidmova("у паспорті немає шифри — `nysh case <тека> --shifra …`")
    try:
        sh = parse_shifra(shyfra, stored=True)
    except RegisterError as exc:
        raise Vidmova(f"шифра «{shyfra}»: {exc}") from None
    if not sh.opys or sh.opys == "_":
        raise Vidmova(f"у шифрі «{shyfra}» невідомий опис — на Commons справа йде повною шифрою")
    arkhiv = T.arkhiv(sh.repo)
    roky = _roky(side)
    if roky is None:
        raise Vidmova("роки справи невідомі — `nysh case <тека> --from … --to …`")
    rik = (sohodni or datetime.now(UTC)).year
    if roky[1] > rik - DAVNIST:
        raise Vidmova(f"справа {roky[1]} року молодша за {DAVNIST} років (межа — {rik - DAVNIST}): "
                      "у ній можуть бути відомості про живих людей")
    nazva = str(side.get("title") or "").strip()
    if not nazva:
        raise Vidmova("у паспорті немає назви справи — `nysh case <тека> --title …`")
    kadry = _kadry(teka)
    if not kadry:
        raise Vidmova("кадрів у теці немає (знято з диска чи лежать у хмарі) — PDF збирати нема з чого")
    s = Sprava(teka=teka, pasport=pasport, arkhiv=arkhiv, fond=sh.fond, opys=sh.opys,
               spr=sh.spr, rik_vid=roky[0], rik_do=roky[1], nazva=nazva, kadry=kadry)
    if s.baitiv > MAX_FILE - (64 << 20):
        raise Vidmova(f"кадри справи важать {s.baitiv >> 30} ГБ, а Commons приймає файл до "
                      f"{MAX_FILE >> 30} ГБ — таку справу треба ділити на томи")
    return s


def zapysaty(s: Sprava, nazva: str, url: str, *, user: str, sha1: str, storinok: int) -> None:
    """Адреса Commons — у паспорт справи (поля, які читає пакувальник Супряги)."""
    from nyshporka.cases.register import _passport_changed
    from nyshporka.utils.atomic import atomic_write_text

    side = json.loads(s.pasport.read_text(encoding="utf-8"))
    side["commons_title"] = nazva
    side["commons_url"] = url
    side["commons_zalyto"] = {"koly": datetime.now(UTC).isoformat(timespec="seconds"),
                              "khto": user, "sha1": sha1, "storinok": storinok,
                              "zghoda": "людина в терміналі, nysh commons sprava"}
    atomic_write_text(s.pasport, json.dumps(side, ensure_ascii=False, indent=1), newline="\n")
    _passport_changed()
