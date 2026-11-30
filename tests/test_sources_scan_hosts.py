"""🌐 Відомі джерела сканів без власного модуля: адреса → зйомка → адреса.

Приклади — справжні адреси, звірені з сайтами 30.11.2026. Мережі тут немає:
модуль лише розбирає адреси, і так само його кличе сервер Супряги.
"""
from __future__ import annotations

import pytest

from nyshporka.core import scan_hosts as SH
from nyshporka.core import skanoteka
from nyshporka.share.publish import _ref_z_adresy

OH = "033784d5-a92a-4916-be45-669ec6eea4ba"
GD_FILE = "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms"
GD_FOLDER = "1DuXVWVYIeynAcvt9uxtkuleV6bs6e3T9"


@pytest.mark.parametrize("url, source, ref, canon", [
    (f"https://openheritage.online/uk/sources/{OH}", "openheritage", f"source:{OH}",
     f"https://openheritage.online/uk/sources/{OH}"),
    (f"https://openheritage.online/en/sources/{OH.upper()}/", "openheritage", f"source:{OH}",
     f"https://openheritage.online/uk/sources/{OH}"),
    (f"openheritage.online/sources/{OH}", "openheritage", f"source:{OH}",
     f"https://openheritage.online/uk/sources/{OH}"),
    (f"https://drive.google.com/file/d/{GD_FILE}/view?usp=sharing", "gdrive", f"file:{GD_FILE}",
     f"https://drive.google.com/file/d/{GD_FILE}/view"),
    (f"https://drive.google.com/file/u/0/d/{GD_FILE}/edit", "gdrive", f"file:{GD_FILE}",
     f"https://drive.google.com/file/d/{GD_FILE}/view"),
    (f"https://drive.google.com/uc?id={GD_FILE}&export=download", "gdrive", f"file:{GD_FILE}",
     f"https://drive.google.com/file/d/{GD_FILE}/view"),
    (f"https://drive.google.com/drive/u/1/folders/{GD_FOLDER}?usp=sharing", "gdrive",
     f"folder:{GD_FOLDER}", f"https://drive.google.com/drive/folders/{GD_FOLDER}"),
    (f"https://drive.google.com/open?id={GD_FOLDER}", "gdrive", f"item:{GD_FOLDER}",
     f"https://drive.google.com/open?id={GD_FOLDER}"),
    ("https://www.flickr.com/photos/alexander_volok/albums/72177720313564599", "flickr",
     "album:alexander_volok/72177720313564599",
     "https://www.flickr.com/photos/alexander_volok/albums/72177720313564599"),
    ("https://flickr.com/photos/152784923%40N05/sets/72177720313564599/page2", "flickr",
     "album:152784923@N05/72177720313564599",
     "https://www.flickr.com/photos/152784923@N05/albums/72177720313564599"),
    ("https://archive.org/details/img-20240602-113417/page/n5/mode/2up", "ia",
     "item:img-20240602-113417", "https://archive.org/details/img-20240602-113417"),
    ("https://archive.org/download/img-20240602-113417", "ia", "item:img-20240602-113417",
     "https://archive.org/details/img-20240602-113417"),
    ("https://data.matricula-online.eu/en/polen/breslau/hermsdorf/83_120_0_0_1/?pg=3",
     "matricula", "book:polen/breslau/hermsdorf/83_120_0_0_1",
     "https://data.matricula-online.eu/de/polen/breslau/hermsdorf/83_120_0_0_1/"),
    ("https://data.matricula-online.eu/de/oesterreich/st-poelten/abstetten/01%252C2%252C3-01/",
     "matricula", "book:oesterreich/st-poelten/abstetten/01,2,3-01",
     "https://data.matricula-online.eu/de/oesterreich/st-poelten/abstetten/01,2,3-01/"),
    ("https://www.epaveldas.lt/preview?id=1307%2F1%2F18", "epaveldas", "id:1307/1/18",
     "https://www.epaveldas.lt/preview?id=1307%2F1%2F18"),
    ("https://www.epaveldas.lt/preview?id=LVIA_669_1_191", "epaveldas", "id:LVIA_669_1_191",
     "https://www.epaveldas.lt/preview?id=LVIA_669_1_191"),
    ("https://www.epaveldas.lt/object/recordDescription/ARCH/1310/1/1", "epaveldas", "id:1310/1/1",
     "https://www.epaveldas.lt/preview?id=1310%2F1%2F1"),
    ("https://raduraksti.arhivi.lv/objects/1:4:10:2007:2008:7653", "raduraksti", "object:7653",
     "https://raduraksti.arhivi.lv/objects/1:7653"),
])
def test_adresa_zyomka_i_nazad(url: str, source: str, ref: str, canon: str) -> None:
    z = SH.from_url(url)
    assert z is not None and (z.source, z.ref, z.url) == (source, ref, canon)
    back = SH.from_ref(f"{source}:{ref}")
    assert back is not None and back.url == canon
    # Той самий шлях, що в `--link` і паспорті.
    assert _ref_z_adresy(url) == {"source": source, "ref": ref, "url": canon}


@pytest.mark.parametrize("url", [
    f"https://openheritage.online/uk/collections/{OH}",      # колекція — не зйомка
    "https://openheritage.online/uk/documents/a111adcf-f5be-4648-bc40-bd9ff799de7d",
    f"https://openheritage.online.evil.com/uk/sources/{OH}",
    "https://drive.google.com/drive/folders/short",
    "https://drive.google",
    "https://www.flickr.com/photos/alexander_volok/albums",   # перелік альбомів
    "https://www.flickr.com/photos/alexander_volok/collections/72157664845580797",
    "https://archive.org/search?query=x",
    "https://data.matricula-online.eu/de/polen/breslau/hermsdorf/",  # парафія
    "https://www.epaveldas.lt/collection/123",
    "https://www.epaveldas.lt/preview?id=../x",
    "https://raduraksti.arhivi.lv/collections/1:4",
    "javascript:alert(1)//archive.org/details/abcde",
    "https://u:p" + "@" + "archive.org/details/abcde",
    "",
])
def test_ne_zyomka(url: str) -> None:
    assert SH.from_url(url) is None


@pytest.mark.parametrize("ref", [
    "openheritage:source:../x", "openheritage:collection:" + OH, "gdrive:file:short",
    "flickr:album:alexander_volok/abc", "flickr:album:../x/1", "ia:item:a", "ia:item:../xxxxx",
    "matricula:book:a/b/c", "matricula:book:a/b/c/../x", "epaveldas:id:../x",
    "raduraksti:object:1:2", "nevidomo:x:1", "",
])
def test_ref_bez_adresy(ref: str) -> None:
    assert SH.from_ref(ref) is None


def test_teka_google_drive_ne_dovodyt_zyomky() -> None:
    assert SH.from_url(f"https://drive.google.com/drive/folders/{GD_FOLDER}").identity is False
    assert SH.from_url(f"https://drive.google.com/file/d/{GD_FILE}/view").identity is True
    assert "gdrive:folder" in SH.NOT_IDENTITY and "gdrive:item" in SH.NOT_IDENTITY


@pytest.mark.parametrize("url, imia", [
    ("https://upload.wikimedia.org/wikipedia/commons/6/69/%D0%94%D0%90%D0%96%D0%9E_%D1%84%D0%BE%D0%BD"
     "%D0%B4_1_%D0%BE%D0%BF%D0%B8%D1%81_38.pdf?utm_source=commons.wikimedia.org",
     "ДАЖО_фонд_1_опис_38.pdf"),
    # Мініатюра: останнім стоїть похідна картинка, назва — після тек хеша.
    ("https://upload.wikimedia.org/wikipedia/commons/thumb/6/69/X_38.pdf/page1-330px-X_38.pdf.jpg",
     "X_38.pdf"),
    ("https://thumb.wikimedia.org/wikipedia/commons/thumb/6/69/X_38.pdf/page1-330px-X_38.pdf.jpg",
     "X_38.pdf"),
])
def test_commons_priama_adresa(url: str, imia: str) -> None:
    assert SH.commons_name(url) == imia
    assert _ref_z_adresy(url) == {"source": "commons", "ref": f"file:{imia}", "url": url}


def test_commons_ne_z_inshoi_viky() -> None:
    assert SH.commons_name("https://upload.wikimedia.org/wikipedia/uk/6/69/X.jpg") is None


def test_metryki_ptg_iak_skanoteka() -> None:
    """metryki.genealodzy.pl — той самий рушій і номери, що Сканотека (звірено 30.11.2026)."""
    u = skanoteka.from_url("https://metryki.genealodzy.pl/id2174-sy1871-se")
    assert u is not None and u.ref == "unit:metryki/2174/1871"
    assert u.url == "https://metryki.genealodzy.pl/id2174-sy1871-se"
    assert skanoteka.from_ref("unit:metryki/2174/1871") == u
    q = skanoteka.from_url("https://metryki.genealodzy.pl/index.php?op=kt&id=2174&sy=1871")
    assert q == u
