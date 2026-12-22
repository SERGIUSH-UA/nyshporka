"""🇵🇱 Довідники місць інших країн: по одному паку на регіон, окремими релізами.

У типовий каталог вони не входять: усі 16 воєводств Польщі — це 30 МБ, а потрібні
одне-два. Виходять релізом `places-РРРР-ММ-ДД`, файл на регіон (`places-pl-06.sqlite`).
До 0.64.0 файл шукали на GitHub і ставили через `catalog install --from`.

🔴 **Найновіший файл — для кожного регіону свій.** Реліз не мусить нести всі регіони:
виправили три воєводства — вийде три файли. «Останній реліз» сховав би решту.

🔴 **Своя збірка не замінюється.** Файл, якого немає в жодному релізі, зібрала чи
виправила людина; `catalog update` його не чіпає.
"""
from __future__ import annotations

import hashlib
import re
import tempfile
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from nyshporka.catalog import remote, store

TAG = re.compile(r"^places-\d{4}-\d{2}-\d{2}$")
ASSET = re.compile(r"^places-([a-z]{2}(?:-[a-z0-9]+)+)\.sqlite$")
KRAINY = {"pl": "Польща", "sk": "Словаччина"}
#: Код TERYT → назва воєводства українською й польською.
REGIONY = {
    "pl-02": ("Нижньосілезьке", "dolnośląskie"),
    "pl-04": ("Куявсько-Поморське", "kujawsko-pomorskie"),
    "pl-06": ("Люблінське", "lubelskie"),
    "pl-08": ("Любуське", "lubuskie"),
    "pl-10": ("Лодзинське", "łódzkie"),
    "pl-12": ("Малопольське", "małopolskie"),
    "pl-14": ("Мазовецьке", "mazowieckie"),
    "pl-16": ("Опольське", "opolskie"),
    "pl-18": ("Підкарпатське", "podkarpackie"),
    "pl-20": ("Підляське", "podlaskie"),
    "pl-22": ("Поморське", "pomorskie"),
    "pl-24": ("Сілезьке", "śląskie"),
    "pl-26": ("Свентокшиське", "świętokrzyskie"),
    "pl-28": ("Вармінсько-Мазурське", "warmińsko-mazurskie"),
    "pl-30": ("Великопольське", "wielkopolskie"),
    "pl-32": ("Західнопоморське", "zachodniopomorskie"),
}
#: Підкарпаття до першого релізу `places-*` і до заміни файла в ньому 21.12.2026: у
#: релізах цих файлів уже немає, але це не своя збірка, і `catalog update` їх оновлює.
KOLYSHNI = frozenset({
    "60f683243e51393e260cae42f472298334524813db164c5f1f87df784f0180e0",
    "d20f0f64207ee9450b4057335e0dbd01d4cf637ebdab24e883a20f3fed42ad22",
})


@dataclass(frozen=True)
class Pak:
    """Опублікований довідник одного регіону."""

    key: str                          # «pl-06»
    release: remote.CatalogRelease    # найновіший файл цього регіону
    #: `` — не стоїть · `current` — стоїть цей · `old` — стоїть давніший із релізу ·
    #: `own` — стоїть файл, якого немає в жодному релізі.
    state: str = ""

    @property
    def nazva(self) -> str:
        uk, tut = REGIONY.get(self.key, ("", ""))
        return f"{uk} ({tut})" if uk else self.key


def _sha(p: Path) -> str:
    with p.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def installed() -> dict[str, Path]:
    """Регіон → файл, який стоїть у каталозі."""
    return {m[1]: p for p in sorted(store.catalog_dir().glob("places-*.sqlite"))
            if (m := ASSET.match(p.name))}


def available(*, get_json: Any = None) -> tuple[list[Pak], str]:
    """Усі опубліковані регіони й чи вони стоять. → (паки, чому не знаємо)."""
    found, why = remote.published(TAG, get_json=get_json)
    usi: dict[str, list[remote.CatalogRelease]] = {}
    for rel in sorted(found, key=lambda r: str(r["tag_name"]), reverse=True):
        for a in rel.get("assets") or []:
            name, digest = str(a.get("name") or ""), str(a.get("digest") or "")
            # Без sha256 файл не звірити, тож і не пропонуємо.
            if (m := ASSET.match(name)) and digest.startswith("sha256:"):
                usi.setdefault(m[1], []).append(remote.CatalogRelease(
                    tag=str(rel["tag_name"]), name=name,
                    url=str(a.get("browser_download_url") or ""),
                    size=int(a.get("size") or 0), sha256=digest.split(":", 1)[1]))
    if not usi:
        return [], why or "на GitHub немає жодного релізу places-*"
    tut = installed()
    out = []
    for key, zrizy in sorted(usi.items()):
        state = ""
        if key in tut:
            sha = _sha(tut[key])
            state = ("current" if sha == zrizy[0].sha256
                     else "old" if sha in KOLYSHNI or any(sha == z.sha256 for z in zrizy)
                     else "own")
        out.append(Pak(key, zrizy[0], state))
    return out, ""


def _prosto(s: str) -> str:
    """«Łódzkie» → «lodzkie»: воєводство пишуть і без діакритики."""
    s = unicodedata.normalize("NFKD", s.casefold().replace("ł", "l"))
    return re.sub(r"[^\w-]+", " ", "".join(c for c in s if not unicodedata.combining(c))).strip()


def vybraty(slova: Iterable[str], paky: list[Pak]) -> tuple[list[Pak], list[str]]:
    """Регіони за номером («06», «pl-06») чи назвою. → (паки, чого не впізнано)."""
    za = {p.key: p for p in paky}
    out: list[Pak] = []
    nevidomi: list[str] = []
    for slovo in slova:
        w = _prosto(re.sub(r"(?i)\b(воєводство|województwo|wojewodztwo|woj)\b\.?", "", slovo))
        nomer = [k for k in za if w in (k, k.split("-", 1)[1])]
        nazvy = {k: [_prosto(x) for x in REGIONY.get(k, ())] for k in za}
        hits = (nomer or [k for k, n in nazvy.items() if w in n]
                or [k for k, n in nazvy.items() if len(w) >= 4 and any(x.startswith(w) for x in n)])
        if len(hits) != 1:
            nevidomi.append(slovo)
        elif za[hits[0]] not in out:
            out.append(za[hits[0]])
    return out, nevidomi


def postavyty(paky: Iterable[Pak]) -> list[str]:
    """Скачати, звірити sha256 і поставити. → імена файлів.

    🔴 `origin` не чіпаємо: це позначка типового каталогу, і чуже ім'я в ній змусило
    б `nysh update` качати його щоразу.
    """
    done: list[str] = []
    for p in paky:
        with tempfile.TemporaryDirectory(prefix="nysh-places-") as tmp:
            done += [f.name for f in remote.install_from(remote.download(p.release, Path(tmp)))]
    return done
