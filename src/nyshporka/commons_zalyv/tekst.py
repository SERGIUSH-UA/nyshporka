"""📝 Назва файла й сторінка опису на Commons — у звичаї, яким там уже лежать справи архівів.

Звичай звірено 01.12.2026 з файлами ботів масового імпорту (AHbot, SchlurcherBot):

    File:ДАЖО 178-51-0549. 1847. Метричні книги костелів Брацлавського деканату.pdf
    {{Information |description=… |date=1847 |source={{Archive Ukraine|ДАЖО|178|51|0549}}
                  |author=Державний архів Житомирської області}}
    {{PD-Ukraine}}

`{{Archive Ukraine}}` сам ставить категорію архіву й фонду, тож окремих категорій тут немає.
Наш власний читач Commons (`sources.commons.shifra_of_title`) мусить розібрати шифру з назви,
яку ми даємо, — інакше залите нами не знайшлося б нашим же пошуком.

🔴 Назва справи й роки — з паспорта, який людина заповнила; вигадувати їх тут нічого не
вигадує: без назви чи років справа не йде (`sprava.pereviryty`).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from nyshporka.commons_zalyv.api import ZalyvError

#: Стеля назви файла на Commons — 240 байтів UTF-8.
MAX_NAZVA_BAITIV = 240
LITSENZIIA = "{{PD-Ukraine}}"

_ZABORONENI = re.compile(r"[#<>\[\]|{}\x00-\x1f\x7f]")
_ZAMINA = re.compile(r"[:/\\]")
_PROBILY = re.compile(r"\s+")
#: Фонди з літерою: шаблон хоче кириличну велику (Р-6129, П-…, Н-…) — інакше не ставить категорію.
_LAT_KYR = str.maketrans({"R": "Р", "P": "П", "H": "Н", "N": "Н", "r": "Р", "p": "П", "n": "Н"})


@dataclass(frozen=True)
class Arkhiv:
    """Архів для Commons: скорочення в назвах файлів і повна назва для поля «автор»."""

    code: str
    skor: str
    nazva: str


def arkhiv(code: str) -> Arkhiv:
    """Український архів із довідника; іншим відмова: ліцензія `{{PD-Ukraine}}` лише для них."""
    from nyshporka.archives.pack import active

    pack = active()
    repo = pack.repositories.get(pack.canon_repo(code)) or \
        pack.repositories.get(pack.canon_repo(pack.resolve_code(code)))
    if repo is None:
        raise ZalyvError(f"архіву «{code}» немає в довіднику архівів")
    if repo.country != "UA":
        raise ZalyvError(f"{repo.label}: заливка на Commons — лише для українських архівів "
                         f"(ліцензія {LITSENZIIA}); для архіву країни «{repo.country or '?'}» "
                         f"ліцензію треба добирати окремо")
    kody = repo.codes.get("commons") or ()
    return Arkhiv(code=repo.code, skor=str(kody[0] if kody else repo.label),
                  nazva=repo.name or repo.label)


def chystyty(tekst: str) -> str:
    """Текст для назви файла: без символів, яких MediaWiki не приймає, без зайвих пробілів."""
    t = _ZAMINA.sub("-", _ZABORONENI.sub(" ", tekst or ""))
    return _PROBILY.sub(" ", t).strip(" .")


def _fond_dlia_shablonu(fond: str) -> str:
    m = re.fullmatch(r"([A-Za-zА-Яа-я]{1,2})-?(\d+.*)", fond.strip())
    return f"{m.group(1).translate(_LAT_KYR).upper()}-{m.group(2)}" if m else fond.strip()


def roky_tekst(rik_vid: int, rik_do: int) -> str:
    return str(rik_vid) if rik_vid == rik_do else f"{rik_vid}-{rik_do}"


def _obrizaty(golova: str, khvist: str, nazva: str) -> str:
    """`голова + назва + хвіст`, де назву обрізано так, щоб усе влізло в 240 байтів."""
    lishylos = MAX_NAZVA_BAITIV - len((golova + khvist).encode("utf-8"))
    if lishylos <= 0:
        raise ZalyvError("шифра й роки самі довші за стелю назви файла на Commons")
    b = nazva.encode("utf-8")
    if len(b) > lishylos:
        nazva = b[:lishylos - 3].decode("utf-8", errors="ignore").rstrip(" .,;-") + "…"
    return golova + nazva + khvist


def nazva_spravy(a: Arkhiv, fond: str, opys: str, spr: str, rik_vid: int, rik_do: int,
                 nazva: str) -> str:
    """`File:ДАЖО 178-51-549. 1847. Назва справи.pdf`."""
    golova = f"File:{chystyty(a.skor)} {chystyty(fond)}-{chystyty(opys)}-{chystyty(spr)}. " \
             f"{roky_tekst(rik_vid, rik_do)}. "
    n = chystyty(nazva)
    if not n:
        raise ZalyvError("назва справи порожня після чистки")
    return _obrizaty(golova, ".pdf", n)


def nazva_opysu(a: Arkhiv, fond: str, opys: str) -> str:
    """`File:ЦДІАК фонд 39 опис 1.pdf` — так названо описи, що на Commons уже лежать."""
    return f"File:{chystyty(a.skor)} фонд {chystyty(fond)} опис {chystyty(opys)}.pdf"


#: Сполуки російського правопису, неможливі в українському («Сведения», «Метрическая», «ревизские»).
_RU = re.compile(r"[ыэъёѣ]|ия|ие|(?:ая|ое|ые)\b", re.IGNORECASE)


def mova(nazva: str) -> str:
    """Мовний шаблон опису за назвою справи (без шифри): назви з описів бувають російською й
    польською. Помилка тут лише в мовній мітці, тож без певності — `uk`."""
    if re.search(r"[ąćęłńśźż]", nazva, re.IGNORECASE):
        return "pl"
    if not re.search(r"[а-яіїєґѣ]", nazva, re.IGNORECASE):
        return "la" if re.search(r"[a-z]", nazva, re.IGNORECASE) else "uk"
    if re.search(r"[іїєґ']", nazva, re.IGNORECASE) and not re.search(r"[ыэъё]", nazva, re.IGNORECASE):
        return "uk"
    return "ru" if _RU.search(nazva) else "uk"


def _nowiki(tekst: str) -> str:
    t = re.sub(r"</?nowiki\s*/?>", "", tekst or "", flags=re.IGNORECASE)
    return f"<nowiki>{t}</nowiki>"


def _param(tekst: str) -> str:
    """Значення параметра шаблону: без `|`, `{`, `}`, `[`, `]`, `=` і переносів."""
    return re.sub(r"[|{}\[\]=\n\r]", "", tekst or "").strip()


def _data(rik_vid: int | None, rik_do: int | None) -> str:
    if not rik_vid:
        return ""
    if not rik_do or rik_do == rik_vid:
        return str(rik_vid)
    return f"{{{{other date|between|{rik_vid}|{rik_do}}}}}"


def storinka(a: Arkhiv, *, opys_tekst: str, fond: str, opys: str, spr: str = "",
             rik_vid: int | None = None, rik_do: int | None = None, mova: str = "uk") -> str:
    """Вікітекст сторінки файла: `{{Information}}`, джерело `{{Archive Ukraine}}`, ліцензія.

    `mova` — мова назви справи (`mova()` від самої назви, без шифри: «ЦДІАК» дає «І» завжди)."""
    dzherelo = "|".join(_param(x) for x in (a.skor, _fond_dlia_shablonu(fond), opys, spr) if x)
    kod = mova if re.fullmatch(r"[a-z]{2,3}", mova or "") else "uk"
    return "\n".join([
        "=={{int:filedesc}}==",
        "{{Information",
        f"|description={{{{{kod}|1={_nowiki(opys_tekst)}}}}}",
        f"|date={_data(rik_vid, rik_do)}",
        f"|source={{{{Archive Ukraine|{dzherelo}}}}}",
        f"|author={_param(a.nazva)}",
        "|permission=",
        "|other versions=",
        "}}",
        "",
        "=={{int:license-header}}==",
        LITSENZIIA,
        "",
    ])
