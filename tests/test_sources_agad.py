"""🇵🇱 AGAD: покажчик місцевостей, інвентар зеспола, іменні покажчики парафій.

Мережі тут немає: сторінки нижче — урізана розмітка сторінок AGAD (07.12.2026)
з вигаданими місцевостями й особами. Кодування — як у справжніх: покажчики без
`charset` у шапці в ISO-8859-2, інвентар у UTF-8.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from nyshporka.sources.agad import (
    AgadMetrykiSource,
    AgadOsobySource,
    decode,
    expand_units,
    fold,
    parse_inventory,
    parse_locality_index,
    parse_name_index_list,
    parse_name_table,
    split_person_query,
)
from nyshporka.sources.base import SourceError

LOCALITIES = """<html><head><meta charset="iso-8859-2"></head><body>
<a href="http://www.agad.gov.pl/inwentarze/KLwo301new.xml">301</a>
<a href="http://agad.gov.pl/inwentarze/ksGrec298.xml">298</a>
<table>
<tr><td>Nazwa miejscowości [nr zespołu]</td><td>Sygnatura</td></tr>
<tr><td>Probnów, par. [301]</td><td>3-5, 1655</td></tr>
<tr><td>Testówka, wś [301]</td><td>4, 1655, 1903</td></tr>
<tr><td>Testówka, wś [298]</td><td>77</td></tr>
<tr><td>Inna Wieś, wś [301]</td><td>9</td></tr>
</table></body></html>"""

INVENTORY_301 = """<html><head><title>301</title></head><body>
<p>Mikrofilm: 1 Sygn.: 4 Tytuł: Par. Probnów, dek. Testowy; Księga metrykalna urodzeń
dla miasta Probnów i wsi: Testówka Daty: 1777-1784 Opis: księga oprawna, s. 63
Dawna Sygn.: 1 Skan: galeria ze skanami: Język: łac. księga przekazana do AGAD w 1993 r.</p>
<p>Mikrofilm: 2 Sygn.: 1655 Tytuł: Par. Probnów; Księga metrykalna urodzeń dla wsi:
Testówka** Daty: 1868, 1872-1900 Opis: księga oprawna, s. 674 Dawna Sygn.: 523 Skan:
galeria ze skanami: Język: łac., pol. kopie; **Testówka - od 1912 r. samodzielna parafia</p>
<p>Sygn.: 1903 Tytuł: Par. Probnów; Księga metrykalna ślubów 1909 Daty: 1909, 1911
Opis: księga oprawna, s. 57 Język: łac. kopie</p>
</body></html>"""

NAME_LIST = """<html><body><ul>
<li>PROBNÓW (SP): <a href="http://www.agad.gov.pl/inwentarze/PRB_B.html">urodzenia</a>,
<a href="http://www.agad.gov.pl/inwentarze/PRB_D.html">zgony</a></li>
<li>INNA (AZ): <a href="http://www.agad.gov.pl/inwentarze/INN_B.html">urodzenia</a></li>
</ul></body></html>"""

BIRTHS = """<html><body><table><thead><tr>
<td>NAZWISKO</td><td>Imię</td><td>Data urodzenia</td><td>Płeć</td>
<td>Miejsce zamieszkania</td><td>Imię Matki</td><td>Nazwisko Matki</td>
<td>Księga dla miejscowości</td><td>Sygnatura/strona</td></tr></thead>
<tr><td>NOWAK</td><td>Piotr</td><td>01-Sie-1875</td><td>M</td><td>Testówka</td>
<td>Teodora</td><td>WIŚNIAK</td><td>Testówka</td><td>1655, s. 116, nr --</td></tr>
<tr><td>WIŚNIAK</td><td>Anna</td><td>08-Cze-1895</td><td>F</td><td>Testówka</td>
<td>Maria</td><td>KOS</td><td>Testówka</td><td>1655, s. 515, nr 98</td></tr>
<tr><td>KOS</td><td>Jan</td><td>02-Sty-1880</td><td>M</td><td>Probnów</td>
<td>Ewa</td><td>LIS</td><td>Probnów</td><td>1655, s. 200, nr 3</td></tr>
</table></body></html>"""

DEATHS = """<html><body><table><thead>
<tr><td>NAZWISKO</td><td>Imię</td><td>Data zgonu</td><td>Miejsce zgonu</td>
<td>Sygnatura/strona</td></tr></thead>
<tr><td>WIŚNIAKOWA</td><td>Zofia</td><td>26-Sty-1785</td><td>Probnów</td>
<td>10, s. 32, nr --</td></tr></table></body></html>"""


class _R:
    def __init__(self, content: bytes, status_code: int = 200) -> None:
        self.content = content
        self.status_code = status_code
        self.text = content.decode("utf-8", "replace")

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            import httpx

            raise httpx.HTTPStatusError(
                f"HTTP {self.status_code}", request=httpx.Request("GET", "x"),
                response=httpx.Response(self.status_code))


class _Site:
    def __init__(self) -> None:
        self.seen: list[str] = []
        self.pages = {
            "indemetr.html": LOCALITIES.encode("iso-8859-2"),
            "KLwo301new.xml": INVENTORY_301.encode("utf-8"),
            "indmet.html": NAME_LIST.encode("iso-8859-2"),
            "PRB_B.html": BIRTHS.encode("iso-8859-2"),
            "PRB_D.html": DEATHS.encode("iso-8859-2"),
        }

    def get(self, url: str) -> _R:
        self.seen.append(url)
        leaf = url.rsplit("/", 1)[-1]
        if leaf in self.pages:
            return _R(self.pages[leaf])
        return _R(b"not found", 404)


def test_fold_drops_polish_diacritics() -> None:
    assert fold("Łysa Wólka") == "lysa wolka"


def test_iso_8859_2_without_charset_keeps_s_acute() -> None:
    """🔴 cp1250 читає байт «ś» як «¶»: «wś» ставало «w¶»."""
    assert decode("wś".encode("iso-8859-2")) == "wś"


def test_unit_ranges_expand() -> None:
    assert expand_units("3-5, 1655") == ["3", "4", "5", "1655"]
    assert expand_units("") == []


def test_locality_index_rows_and_inventory_links() -> None:
    rows, links = parse_locality_index(LOCALITIES)
    assert [(r.name, r.zesp) for r in rows][:2] == [("Probnów, par.", "301"),
                                                     ("Testówka, wś", "301")]
    assert links["301"].startswith("https://") and links["298"].endswith("ksGrec298.xml")


def test_locality_index_without_rows_is_not_a_zero() -> None:
    with pytest.raises(SourceError):
        parse_locality_index("<html><table><tr><td>x</td></tr></table></html>")


def test_inventory_units_carry_years_and_notes() -> None:
    inv = parse_inventory(INVENTORY_301)
    assert inv["1655"].years == "1868, 1872-1900"
    assert "samodzielna parafia" in inv["1655"].notes and inv["1655"].scans
    assert inv["1903"].years == "1909, 1911" and not inv["1903"].scans


def test_metryki_search_lists_units_of_the_village(tmp_path: Path) -> None:
    site = _Site()
    hits = AgadMetrykiSource(tmp_path, client=site).search("Testowka")
    shifras = [h.shifra for h in hits]
    assert shifras == ["AGAD 301/4", "AGAD 301/1655", "AGAD 301/1903", "AGAD 298/77"]
    h1655 = hits[1]
    assert h1655.years == "1868, 1872-1900" and "od 1912" in h1655.note
    # Інвентар 298 недоступний (404) — одиниця лишається, з поміткою.
    assert "не розібрано" in hits[3].note
    # Кеш на диску простору: повторний пошук сторінок не тягне.
    n = len(site.seen)
    AgadMetrykiSource(tmp_path, client=site).search("Testówka")
    assert len(site.seen) == n + 1   # лише 298, якого в кеші немає


def test_cyrillic_query_is_refused_not_zeroed(tmp_path: Path) -> None:
    with pytest.raises(SourceError, match="польськими"):
        AgadMetrykiSource(tmp_path, client=_Site()).search("Тестівка")


def test_name_index_list_and_table() -> None:
    ps = parse_name_index_list(NAME_LIST)
    assert [(p.name, p.code, p.kinds) for p in ps] == [("PROBNÓW", "PRB", ("B", "D")),
                                                       ("INNA", "INN", ("B",))]
    head, rows = parse_name_table(BIRTHS)
    assert head[0] == "NAZWISKO" and len(rows) == 3


def test_person_query_needs_a_parish() -> None:
    assert split_person_query("Wiśniak @ Probnów") == ("Wiśniak", "Probnów")
    with pytest.raises(SourceError, match="парафіях"):
        split_person_query("Wiśniak")


def test_osoby_finds_surname_in_any_column(tmp_path: Path) -> None:
    hits = AgadOsobySource(tmp_path, client=_Site()).search("Wisniak @ Probnow")
    titles = [h.title for h in hits]
    # Мати дитини (графа матері), сама особа й удова з суфіксом «-owa».
    assert titles == ["NOWAK Piotr 01-Sie-1875", "WIŚNIAK Anna 08-Cze-1895",
                      "WIŚNIAKOWA Zofia 26-Sty-1785"]
    assert hits[0].years == "01-Sie-1875" and hits[0].place == "Testówka"
    assert hits[2].years == "26-Sty-1785" and hits[2].shifra == "AGAD 301/10, s. 32, nr --"


def test_unknown_parish_is_not_a_surname_zero(tmp_path: Path) -> None:
    with pytest.raises(SourceError, match="покажчика"):
        AgadOsobySource(tmp_path, client=_Site()).search("Wiśniak @ Nigdzie")
