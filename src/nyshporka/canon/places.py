"""🔑 Ключ поселення (`Place.qid`): кандидати з довідника й запис обраного (#51).

Довідник — пак `places` каталогу, без мережі. Назва сама нічого не доводить: Піщанок і
Слобідок в Україні десятки, а точка картки з чужого дерева буває точкою району. Тому
кандидатів показує `survey`, а обирає людина; без неї можна прийняти лише місце, чия
точка вже стоїть за `SURE_KM` від єдиного поселення з цією назвою.

Записується сам ключ, а точка — лише коли її в картці немає. Решта картки лишається байт
у байт, як і в `gedcom_ids.add_aliases`.
"""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

import yaml

from nyshporka import karta
from nyshporka.canon.check import Canon
from nyshporka.canon.gedcom_ids import front_bounds
from nyshporka.catalog.schema import KLIUCH_MISTSIA
from nyshporka.models import Place
from nyshporka.utils.atomic import atomic_write_bytes

#: Єдине поселення з цією назвою так близько до точки картки — те саме місце, км.
SURE_KM = 3.0
#: Однойменне далі від точки картки — інше село, км.
NEAR_KM = 40.0

#: Країна в ланцюгу картки → код. 🔴 І ті, яких довідник не має: без них Соликамськ у Росії
#: був би «назви немає», ніби його шукали й не знайшли.
_COUNTRY_NAMES = {
    "UA": "Україна Украина Ukraine Ukraina Ucraina", "MD": "Молдова Молдавия Moldova",
    "PL": "Польща Польша Poland Polska", "SK": "Словаччина Словакия Slovakia Slovensko",
    "RU": "Росія Россия Russia Rosja РФ", "BY": "Білорусь Беларусь Белоруссия Belarus Białoruś",
    "RO": "Румунія Румыния Romania România", "HU": "Угорщина Венгрия Hungary Magyarország",
    "DE": "Німеччина Германия Germany Deutschland", "AT": "Австрія Австрия Austria Österreich",
    "CZ": "Чехія Чехия Czechia", "LT": "Литва Lithuania Lietuva", "LV": "Латвія Латвия Latvia",
    "EE": "Естонія Эстония Estonia", "GE": "Грузія Грузия Georgia", "BG": "Болгарія Bulgaria",
    "KZ": "Казахстан Kazakhstan", "UZ": "Узбекистан Uzbekistan", "KG": "Киргизстан Kyrgyzstan",
    "TM": "Туркменістан Turkmenistan", "TJ": "Таджикистан Tajikistan", "AM": "Вірменія Armenia",
    "AZ": "Азербайджан Azerbaijan", "TR": "Туреччина Турция Turkey", "IL": "Ізраїль Israel",
    "FR": "Франція Франция France", "IT": "Італія Италия Italy", "ES": "Іспанія Spain",
    "GB": "Англія England", "US": "США USA", "CA": "Канада Canada",
    "BR": "Бразилія Бразилия Brazil", "AR": "Аргентина Argentina", "AU": "Австралія Australia"}
_COUNTRIES = {name.lower(): code for code, names in _COUNTRY_NAMES.items()
              for name in names.split()}

#: Стан місця без ключа. `sure` — можна прийняти без перегляду; `far` — однойменні є, але
#: всі далі за `NEAR_KM` від точки; `no_country` — місць цієї країни в довіднику немає, тож
#: це не «не знайдено». Поселення з цією назвою поруч із точкою картки вагоміше: у ланцюгу
#: буває й давня країна.
STATES = ("sure", "one", "many", "far", "missing", "no_country")


@dataclass
class Survey:
    total: int = 0
    linked: int = 0
    #: `False` — пака поселень немає зовсім, і кандидатів не шукано.
    pack: bool = True
    countries: list[str] = field(default_factory=list)
    states: Counter[str] = field(default_factory=Counter)
    rows: list[dict[str, Any]] = field(default_factory=list)


def _row(pl: Place, dov: karta.Dovidnyk, countries: list[str]) -> dict[str, Any]:
    country = next((code for a in pl.admin if (code := _COUNTRIES.get(a.strip().lower()))), "")
    # Коли точка є, однойменні розводить відстань, а не запис адміністративного ланцюга.
    found = karta.kandydaty_mistsia(dov, pl.forms(), adm=() if pl.coords else pl.admin,
                                    kraina=country)
    if pl.coords:
        km = {d["qid"]: karta.vidstan_km(d, *pl.coords) for d in found}
        found.sort(key=lambda d: km[d["qid"]])
        near = [d for d in found if km[d["qid"]] <= NEAR_KM]
        close = [d for d in near if km[d["qid"]] <= SURE_KM]
        state = ("sure" if len(close) == 1 else "far" if found and not near
                 else "one" if len(near) == 1 else "many" if near else "missing")
        found = near or found
    else:
        km = {}
        state = "one" if len(found) == 1 else "many" if found else "missing"
    if country and country not in countries and not (pl.coords and state in ("sure", "one", "many")):
        state = "no_country"
    return {"id": pl.id, "name": pl.name, "admin": pl.admin, "coords": pl.coords,
            "country": country, "state": state, "candidates": [{
                "qid": d["qid"], "name": karta.nazva_poselennia(d), "kind": d.get("kind") or "",
                "admin": d.get("admin") or "", "region": d.get("top") or "",
                "country": d["country"],
                "km": round(km[d["qid"]], 1) if km else None} for d in found]}


def survey(canon: Canon) -> Survey:
    """Місця без ключа з кандидатами. Знаменник — усі місця канону."""
    out = Survey(total=len(canon.places))
    out.linked = sum(pl.qid is not None for pl in canon.places.values())
    dov = karta.dovidnyk()
    if dov is None:
        out.pack = False
        return out
    out.countries = sorted({d["country"] for d in [*dov.vsi, *dov.za_vyborom.values()]})
    out.rows = [_row(pl, dov, out.countries) for pl in canon.places.values() if pl.qid is None]
    out.states = Counter(r["state"] for r in out.rows)
    return out


class LinkError(ValueError):
    """Прийняти не можна нічого: немає довідника або пару записано не так."""


@dataclass
class LinkReport:
    linked: list[dict[str, Any]] = field(default_factory=list)
    already: int = 0
    skipped: list[dict[str, str]] = field(default_factory=list)
    written: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {"linked": self.linked, "already": self.already, "skipped": self.skipped,
                "written": self.written}


def link(canon: Canon, pairs: list[tuple[str, str]], *, dry_run: bool = False) -> LinkReport:
    """Записати ключі місцям. Місце, яке не прийнято, — у `skipped` із причиною."""
    dov = karta.dovidnyk()
    if dov is None:
        raise LinkError("довідника поселень немає в каталозі — `nysh catalog update`")
    rep = LinkReport()
    writes: list[tuple[Any, bytes]] = []
    twice = {pid for pid, n in Counter(pid for pid, _ in dict.fromkeys(pairs)).items() if n > 1}
    for pid, key in dict.fromkeys(pairs):
        why, row, blob = _plan(canon, dov, pid, key, twice)
        if why:
            rep.skipped.append({"id": pid, "qid": key, "why": why})
        elif blob is None:
            rep.already += 1
        else:
            rep.linked.append(row)
            writes.append((canon.files[pid], blob))
    if not dry_run:
        for path, blob in writes:
            atomic_write_bytes(path, blob)
        rep.written = bool(writes)
    return rep


def _plan(canon: Canon, dov: karta.Dovidnyk, pid: str, key: str,
          twice: set[str]) -> tuple[str, dict[str, Any], bytes | None]:
    """(чому ні, що буде записано, новий вміст); без причини й вмісту — ключ уже стоїть."""
    pl = canon.places.get(pid)
    if pl is None:
        return "картки такого місця немає або вона не читається", {}, None
    if pid in twice:
        return "подано два різні ключі", {}, None
    if not KLIUCH_MISTSIA.fullmatch(key):
        return "це не ключ поселення: буває Q123 або p:pl-simc-0972192", {}, None
    town = karta.poselennia(dov, key)
    if town is None:
        return "такого ключа немає у встановлених довідниках місць", {}, None
    qid = str(town["qid"])
    if pl.qid == qid:
        return "", {}, None
    if pl.qid:
        return f"у картці вже інший ключ, {pl.qid}: виправте у файлі", {}, None
    # Поселення з іншою назвою беремо, але точку не звіреною: це або давня назва, якої в картці
    # немає, або ключ іншого села, записаний помилкою.
    same = qid in {str(d["qid"]) for d in karta.kandydaty_mistsia(dov, pl.forms())}
    fields: dict[str, Any] = {"qid": qid}
    if pl.coords is None:
        fields |= {"coords": [float(town["lat"]), float(town["lng"])],
                   "coords_source": f"wikidata:{qid}" if qid.startswith("Q") else qid,
                   # Поселення обрала людина, тож і точку його підтверджено.
                   **({"coords_checked": True} if same else {})}
    blob = set_fields(canon.files[pid].read_bytes(), fields)
    if blob is None:
        return "поля картки не розібрано — допишіть qid рукою", {}, None
    km = None if pl.coords is None else round(karta.vidstan_km(town, *pl.coords), 1)
    return "", {"id": pid, "name": pl.name, "qid": qid, "settlement": karta.nazva_poselennia(town),
                "admin": town.get("admin") or "", "region": town.get("top") or "",
                "coords_added": pl.coords is None, "km": km, "same_name": same}, blob


def set_fields(blob: bytes, fields: dict[str, Any]) -> bytes | None:
    """Записати прості поля шапки картки, не торкаючись решти байтів.

    `None` — картку записано так, що точково не вийшло: правити рукою."""
    text = blob.decode("utf-8")
    if (bounds := front_bounds(text)) is None:
        return None
    nl = "\r\n" if "\r\n" in text else "\n"
    start, end = bounds
    was = out = text[start:end]
    for name, value in fields.items():
        node = yaml.compose(out)
        if not isinstance(node, yaml.MappingNode) or node.flow_style:
            return None
        new = value if isinstance(value, str) else json.dumps(value)
        old = next((v for k, v in node.value if k.value == name), None)
        if old is None:
            out += f"{name}: {new}{nl}"
        elif isinstance(old, yaml.ScalarNode):
            out = (out[:old.start_mark.index].rstrip(" ") + f" {new}" + out[old.end_mark.index:])
        else:
            return None
    try:
        now = yaml.safe_load(out)
    except yaml.YAMLError:
        return None
    if now != {**yaml.safe_load(was), **fields}:
        return None
    return (text[:start] + out + text[end:]).encode("utf-8")
