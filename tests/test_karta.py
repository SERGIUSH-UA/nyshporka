"""Рушій карти (`nyshporka.karta`): книга → сучасні поселення.

Випадки — з заміру 19.10.2026 на бойових книгах і з заливки 28.10.2026: кожен
тест стереже пастку, на яку розбір уже раз наступив. Довідник — маленькі паки за
схемою клієнта. Ті самі випадки ганяє сервер Супряги через `app.heo`.
"""
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
import yaml

from nyshporka import karta as heo


def _ruchni(f: Path) -> list[dict[str, Any]]:
    return [dict(x) for x in (yaml.safe_load(f.read_text(encoding="utf-8")) or {})["sela"]]


# qid, uk, ru, kind, admin, top, lat, lng
POSELENNIA = [
    ("Q1", "Летичів", "Летичев", "смт", "Летичівський район", "Хмельницька область", 49.38, 27.62),
    ("Q2", "Васьківці", "Васьковцы", "село", "Срібнянський район",
     "Чернігівська область", 50.66, 32.68),
    ("Q3", "Михайлівка", "Михайловка", "село", "Летичівський район",
     "Хмельницька область", 49.40, 27.70),
    ("Q4", "Михайлівка", "Михайловка", "село", "Бахмутський район",
     "Донецька область", 48.60, 38.00),
    ("Q5", "Літин", "Литин", "смт", "Літинський район", "Вінницька область", 49.32, 28.08),
    ("Q6", "Пилява", "Пилява", "село", "Літинський район", "Вінницька область", 49.35, 28.15),
    ("Q7", "Пилява", "Пилява", "село", "Старосинявський район",
     "Хмельницька область", 49.70, 27.50),
    ("Q8", "Чемериси-Барські", "Чемерисы-Барские", "село", "Барський район",
     "Вінницька область", 49.02, 27.75),
    ("Q9", "Каплинці", "Каплинцы", "село", "Пирятинський район",
     "Полтавська область", 50.20, 32.40),
    ("Q10", "Пирятин", "Пирятин", "місто", "Пирятинський район",
     "Полтавська область", 50.24, 32.51),
    # Ямпіль і Ямпільський район є і на Поділлі, і на Сумщині
    ("Q11", "Ямпіль", "Ямполь", "смт", "Ямпільський район", "Вінницька область", 48.24, 28.28),
    ("Q12", "Ямпіль", "Ямполь", "смт", "Ямпільський район | Шосткинський район",
     "Сумська область", 51.95, 33.79),
    ("Q13", "Антонівка", "Антоновка", "село", "Томашпільський район",
     "Вінницька область", 48.53, 28.43),
    ("Q14", "Антонівка", "Антоновка", "село", "Ямпільський район | Шосткинський район",
     "Сумська область", 52.00, 33.59),
    # два Бобрики в межах колишнього Лебединського повіту; газетир знає свій
    ("Q15", "Лебедин", "Лебедин", "місто", "Лебединський район", "Сумська область", 50.59, 34.48),
    ("Q16", "Бобрик", "Бобрик", "село", "Недригайлівський район", "Сумська область",
     50.96, 34.14),
    ("Q17", "Лебединий Бобрик", "Лебединый Бобрик", "село", "Лебединський район",
     "Сумська область", 50.43, 34.35),
    # Ольгопіль нині село — повітове місто мусить знаходитись і серед сіл
    ("Q18", "Ольгопіль", "Ольгополь", "село", "Чечельницький район", "Вінницька область",
     48.20, 29.50),
    ("Q19", "Демівка", "Демовка", "село", "Чечельницький район", "Вінницька область",
     48.30, 29.30),
    # «янів» — усередині назви, а не корінь
    ("Q21", "Мар'янівка", "Марьяновка", "село", "Вінницький район", "Вінницька область",
     49.03, 29.05),
    ("Q20", "Демівка", "Демовка", "село", "Бродівський район", "Львівська область",
     50.00, 25.10),
    # «Липовецького» ріжеться на «Липове» + «цького»: село Липове далеко, місто — Липовець
    ("Q30", "Липовець", "Липовец", "місто", "Липовецький район", "Вінницька область",
     49.22, 29.06),
    ("Q31", "Липове", "Липовое", "село", "Шишацький район", "Полтавська область", 49.80, 34.10),
    ("Q32", "Іллінці", "Ильинцы", "місто", "Іллінецький район", "Вінницька область",
     49.10, 29.21),
    ("Q33", "Деражня", "Деражня", "місто", "Деражнянський район", "Хмельницька область",
     49.27, 27.43),
    # дві Здовбиці на Рівненщині — розводить лише сусід за описом
    ("Q34", "Здовбиця", "Здовбица", "село", "Здолбунівський район", "Рівненська область",
     50.50, 26.20),
    ("Q35", "Здовбиця", "Здовбица", "село", "Сарненський район", "Рівненська область",
     51.20, 26.70),
    # латинка FamilySearch: Таужне Балтського повіту, дві Кам'янки в тому ж повіті
    ("Q40", "Балта", "Балта", "місто", "Подільський район", "Одеська область", 47.94, 29.62),
    ("Q41", "Таужне", "Таужное", "село", "Подільський район", "Одеська область", 47.95, 30.20),
    ("Q42", "Кам'янка", "Каменка", "село", "Подільський район", "Одеська область", 47.90, 29.80),
    ("Q43", "Кам'янка", "Каменка", "село", "Гайсинський район", "Вінницька область",
     48.20, 29.30),
    ("Q44", "Гайсин", "Гайсин", "місто", "Гайсинський район", "Вінницька область", 48.81, 29.39),
    ("Q45", "Погребище", "Погребище", "місто", "Вінницький район", "Вінницька область",
     49.48, 29.27),
    # прикметник при установі: справжнє місто й однойменне село далеко (05.11.2026)
    ("Q50", "Новоград-Волинський", "Новоград-Волынский", "місто", "Звягельський район",
     "Житомирська область", 50.59, 27.62),
    ("Q51", "Волинка", "Волынка", "село", "Корюківський район", "Чернігівська область",
     51.52, 32.50),
    ("Q52", "Володимир", "Владимир", "місто", "Володимирський район", "Волинська область",
     50.85, 24.32),
    ("Q53", "Володимирка", "Владимировка", "село", "Хмільницький район",
     "Вінницька область", 49.55, 28.10),
    ("Q54", "Полонка", "Полонка", "село", "Луцький район", "Волинська область", 50.80, 25.40),
    ("Q55", "Полонне", "Полонное", "місто", "Шепетівський район", "Хмельницька область",
     50.12, 27.52),
    # «Будки Лебединського пов.» — газетир каже «Білопільського р-ну», а це Великі
    # Будки Вільшанської громади (05.11.2026)
    ("Q60", "Будки", "Будки", "село", "Білопільський район", "Сумська область", 51.23, 34.33),
    ("Q61", "Великі Будки", "Большие Будки", "село", "Недригайлівський район",
     "Сумська область", 50.87, 34.04),
    # «Білопільський район»: точна назва — село Кіровоградщини, центр — Білопілля
    ("Q62", "Білопіль", "Белополь", "село", "Кропивницький район",
     "Кіровоградська область", 48.44, 32.93),
    ("Q63", "Білопілля", "Белополье", "місто", "Сумський район", "Сумська область",
     51.15, 34.30),
    # Дніпровський повіт — центр Олешки, а не Дніпрорудне; степовий повіт ширший
    ("Q64", "Олешки", "Алешки", "місто", "Херсонський район", "Херсонська область",
     46.62, 32.72),
    ("Q65", "Дніпрорудне", "Днепрорудное", "місто", "Василівський район",
     "Запорізька область", 47.38, 34.98),
    ("Q66", "Горностаївка", "Горностаевка", "село", "Каховський район", "Херсонська область",
     46.97, 33.73),
    ("Q67", "Аккерман", "Аккерман", "місто", "Білгород-Дністровський район",
     "Одеська область", 46.19, 30.35),
    ("Q68", "Кубей", "Кубей", "село", "Болградський район", "Одеська область", 45.79, 28.75),
    # «Василівський район» у місцях книги ДАЗПО: Василів Хутір Харківщини — не центр,
    # коли є Мелітополь (06.11.2026)
    ("Q70", "Мелітополь", "Мелитополь", "місто", "Мелітопольський район",
     "Запорізька область", 46.85, 35.37),
    ("Q71", "Василів Хутір", "Васильев Хутор", "село", "Харківський район",
     "Харківська область", 49.83, 36.61),
    ("Q72", "Попівка", "Поповка", "село", "Харківський район", "Харківська область",
     49.86, 36.70),
    ("Q73", "Попівка", "Поповка", "село", "Конотопський район", "Сумська область",
     51.20, 33.10),
    # дві Слобідки Житомирщини: райони з тим самим початком «корост»
    ("Q74", "Слобідка", "Слободка", "село", "Коростишівський район", "Житомирська область",
     50.45, 28.89),
    ("Q75", "Слобідка", "Слободка", "село", "Малинський район | Коростенський район",
     "Житомирська область", 50.80, 29.18),
    # два Мостища Київщини в межах сусідства і третє на Козелеччині — лише воно
    # має картку газетира (02.12.2026)
    ("Q76", "Мостище", "Мостище", "село", "Фастівський район", "Київська область",
     50.29, 30.03),
    ("Q77", "Мостище", "Мостище", "село", "Бучанський район", "Київська область",
     50.58, 30.24),
    ("Q78", "Мостище", "Мостище", "село", "Чернігівський район", "Чернігівська область",
     50.77, 31.17),
    ("Q79", "Гореничі", "Горенычи", "село", "Бучанський район", "Київська область",
     50.47, 30.31),
    ("Q80", "Жуляни", "Жуляны", "село", "Бучанський район", "Київська область",
     50.40, 30.43),
]


def _pak(tmp: Path, imia: str, domen: str) -> sqlite3.Connection:
    from nyshporka.catalog import schema

    con = sqlite3.connect(tmp / imia)
    schema.apply(con, domen)
    con.executemany("INSERT INTO meta VALUES (?, ?)", [
        ("schema", str(schema.SCHEMA_VERSION)), ("domain", domen), ("pack_id", imia)])
    return con


@pytest.fixture
def dov(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> heo.Dovidnyk:
    from nyshporka.geog.gazetteer import norm_name

    con = _pak(tmp_path, "places-test.sqlite", "places")
    for qid, uk, ru, kind, admin, top, la, ln in POSELENNIA:
        con.execute(
            "INSERT INTO modern (qid, name_uk, name_ru, kind, admin, top, country, lat, lng, "
            "norm_uk, norm_ru, norm_alias, translit) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (qid, uk, ru, kind, admin, top, "UA", la, ln, norm_name(uk), norm_name(ru), "", ""))
    con.commit()
    con.close()
    con = _pak(tmp_path, "geog-test.sqlite", "geog")
    con.execute(
        "INSERT INTO places (card, village_uk, village_ru, uezd_gub, modern_place, norm_uk, "
        "norm_ru) VALUES (?,?,?,?,?,?,?)",
        ("k1", "Чемериси Волоські, с.", "Чемерисы Волоские, с.",
         "Могилівського пов. Подільської губ.", "Барського р-ну Вінницької обл.",
         "чемериси волоські", "чемерисы волоские"))
    for karta in (
            ("k2", "Дзигівка, с.", "Дзыговка, с.", "Ямпільського пов. Подільської губ.",
             "Ямпільського р-ну Вінницької обл.", "дзигівка", "дзыговка"),
            ("k3", "Бобрик, с.", "Бобрик, с.", "Лебединського пов. Харківської губ.",
             "Лебединського р-ну Сумської обл.", "бобрик", "бобрик"),
            # той самий «Кам'яне» — в іншому повіті: для Лебединського мовчати
            ("k5", "Янів, с.", "Янов, с.", "Вінницького пов. Подільської губ.",
             "Вінницького р-ну і обл.", "янів", "янов"),
            ("k4", "Кам'яне, с.", "Каменное, с.", "Балтського пов. Подільської губ.",
             "Савранського р-ну Одеської обл.", "камяне", "каменное"),
            ("k6", "Будки, с.", "Будки, с.", "Лебединського пов. Харківської губ.",
             "Білопільського р-ну Сумської обл.", "будки", "будки"),
            ("k7", "Мостище, с.", "Мостище, с.", "Козелецького пов. Чернігівської губ.",
             "Чернігівського р-ну і обл.", "мостище", "мостище")):
        con.execute(
            "INSERT INTO places (card, village_uk, village_ru, uezd_gub, modern_place, norm_uk, "
            "norm_ru) VALUES (?,?,?,?,?,?,?)", karta)
    con.commit()
    con.close()
    monkeypatch.setenv("NYSHPORKA_CATALOG", str(tmp_path))
    d = heo.dovidnyk(pamiat=False)
    assert d is not None
    return d


def _qid(tochky: list[heo.Tochka], rol: str = "tytul") -> list[str]:
    return sorted(t.qid for t in tochky if t.rol == rol)


def test_povit_ne_puskaie_odnoimennoho_z_inshoho_kraiu(dov: heo.Dovidnyk) -> None:
    # Справжніх Васьківців Летичівського повіту в паку немає, а єдині
    # однойменні — на Чернігівщині. Краще без точки, ніж чужа.
    t = heo.pryviazaty(dov, repo="CDIAK", place="", places=[],
                       title="Метрична книга церкви св. Миколая с. Васьківці Летичівського повіту")
    assert t == []


def test_povit_rozvodyt_odnoimenni(dov: heo.Dovidnyk) -> None:
    t = heo.pryviazaty(dov, repo="CDIAK", place="", places=[],
                       title="Метрична книга церкви с. Михайлівка Летичівського повіту")
    assert _qid(t) == ["Q3"] and t[0].pevnist == "vysoka"


def test_hubernia_ne_pokryttia(dov: heo.Dovidnyk) -> None:
    t = heo.pryviazaty(dov, repo="RGIA", title="РГІА, фонд 592, опис 25, справа 958",
                       place="Подільська губернія, Гайсинський повіт", places=[])
    assert t == []


def test_familysearch_latynkoiu(dov: heo.Dovidnyk) -> None:
    # «Litin» — повіт латинкою: він і розводить дві Пиляви.
    t = heo.pryviazaty(dov, repo="DAHMO", place="", places=[],
                       title="Церковні записи · Pylyava, Litin (каталог FamilySearch)")
    assert _qid(t) == ["Q6"]


def test_hazetyr_lovyt_pereimenuvannia(dov: heo.Dovidnyk) -> None:
    t = heo.pryviazaty(dov, repo="CDIAK", place="", places=[],
                       title="Метрична книга церкви с. Чемериси Волоські Могилівського повіту")
    assert _qid(t) == ["Q8"] and t[0].sposib == "hazetyr"


def test_zghadka_starym_pravopysom(dov: heo.Dovidnyk) -> None:
    t = heo.pryviazaty(dov, repo="DAPO", title="Метрична книга", place="",
                       places=["Каплинецъ"])
    assert _qid(t, "tekst") == ["Q9"] and _qid(t) == []


def test_nechitko_lyshe_v_poviti_i_z_nyzkoiu_pevnistiu(dov: heo.Dovidnyk) -> None:
    t = heo.pryviazaty(dov, repo="DACHO", place="", places=["Пиритин"],
                       title="Сповідна книга церкви села Каплинці Пирятинського повіту")
    tekst = [x for x in t if x.rol == "tekst"]
    assert [x.qid for x in tekst] == ["Q10"] and tekst[0].pevnist == "nyzka"
    # без повіту одна літера різниці — не доказ
    assert heo.pryviazaty(dov, repo="DACHO", title="", place="", places=["Пиритин"]) == []


def test_hazetyr_bere_korin_lyshe_z_pochatku_slova(dov: heo.Dovidnyk) -> None:
    t = heo.pryviazaty(dov, repo="DAHMO", place="", places=[],
                       title="Метрична книга костелу с. Янів Вінницького повіту")
    assert "Q21" not in _qid(t)


def test_perelik_vydavtsia_bez_mistsia_ide_v_nazvu(dov: heo.Dovidnyk) -> None:
    # збірна книга деканату: головного місця немає, парафії названо з повітом
    t = heo.pryviazaty(dov, repo="DAHMO", title="Метричні книги костелів деканату", place="",
                       places=["Каплинці, Пирятинський повіт, Полтавська губернія", "Каплинцы"])
    assert [(x.qid, x.rol) for x in t] == [("Q9", "tytul")]
    # з головним місцем той самий запис — лише згадка
    t = heo.pryviazaty(dov, repo="DAHMO", title="Метрична книга", place="Пирятин",
                       places=["Каплинці, Пирятинський повіт, Полтавська губернія"])
    assert ("Q9", "tekst") in [(x.qid, x.rol) for x in t]


def test_selo_z_nazvy_ne_dubliuietsia_zghadkoiu(dov: heo.Dovidnyk) -> None:
    t = heo.pryviazaty(dov, repo="DAPO", place="", places=["Каплинці", "Каплинцы"],
                       title="Метрична книга села Каплинці Пирятинського повіту")
    assert [(x.qid, x.rol) for x in t] == [("Q9", "tytul")]


def test_oblast_z_heometrii_a_ne_z_p131() -> None:
    # Ярмолинці: P131 Wikidata несе й колишню Вінницьку, а лежать вони на Хмельниччині.
    assert heo.oblast_tochky(49.19, 26.84, "Вінницька область | Хмельницька область") \
        == "Хмельницька область"
    assert heo.oblast_tochky(44.95, 34.10, "") == "Автономна Республіка Крим"
    assert heo.oblast_tochky(50.45, 30.52, "Київська область") == "Київ"
    # Контур Києва з Natural Earth захоплював Гостомель, Вишгород і Петропавлівську
    # Борщагівку; Жуляни й Пирогів — справді Київ (02.12.2026).
    for lat, lng in ((50.589, 30.258), (50.583, 30.485), (50.438, 30.344)):
        assert heo.oblast_tochky(lat, lng, "") == "Київська область"
    for lat, lng in ((50.393, 30.440), (50.354, 30.512)):
        assert heo.oblast_tochky(lat, lng, "") == "Київ"
    # Межа, спрощена до 1 км, віддавала Мшанець Старосинявщини Житомирщині.
    assert heo.oblast_tochky(49.7528, 27.7381, "") == "Хмельницька область"
    # у морі — перша з паку, а не порожньо
    assert heo.oblast_tochky(44.0, 33.0, "Одеська область | Миколаївська область") \
        == "Одеська область"


def test_ruchnyi_dovidnyk_lovyt_vady() -> None:
    vady = heo.pereviryty_ruchni([
        {"id": "Holiivka", "nazva": "Голіївка", "lat": 26.0, "lng": 50.0,
         "tochnist": "десь", "stan": "зникле", "dzherelo": ""},
        {"id": "a1b", "nazva": "Б", "lat": 50.0, "lng": 26.0, "tochnist": "точно",
         "stan": "злите", "dzherelo": "карта", "zlyte_z": "123"},
        {"id": "a1b", "nazva": "В", "lat": 50.0, "lng": 26.0, "tochnist": "точно",
         "stan": "злите", "dzherelo": "карта"},
    ])
    tekst = " ".join(vady)
    for slovo in ("id — латинка", "переплутані", "tochnist", "без джерела", "zlyte_z",
                  "повторюється"):
        assert slovo in tekst, slovo


def test_ruchne_selo_staie_tochkoiu_i_rozvodytsia_povitom(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dov: heo.Dovidnyk) -> None:
    yaml_ = tmp_path / "ruchni.yaml"
    # Ручна «Михайлівка» Летичівського повіту — поруч із паковою Q3 того ж повіту
    # і далекою Q4 на Донеччині; «Голіївки» в паку немає зовсім.
    yaml_.write_text(
        "sela:\n"
        "- {id: holiivka-test, nazva: Голіївка, inshi_nazvy: [Голиевка], lat: 49.45, lng: 27.60,\n"
        "   tochnist: приблизно, stan: зникле, povit: Летичівський, dzherelo: тест}\n",
        encoding="utf-8")
    d = heo.dovidnyk(ruchni=_ruchni(yaml_), pamiat=False)
    assert d is not None
    t = heo.pryviazaty(d, repo="CDIAK", place="", places=["Голиевки"],
                       title="Метрична книга церкви с. Голіївка Летичівського повіту")
    assert [(x.qid, x.rol, x.oblast) for x in t] == [("r:holiivka-test", "tytul",
                                                     "Хмельницька область")]


def test_povit_z_namesakom_raionu_v_inshii_oblasti(dov: heo.Dovidnyk) -> None:
    # Аудит 19.10: «Антонівка Ямпільського повіту» лягала на Сумщину, бо там
    # теж є Ямпіль і Ямпільський район. Губернію повіту знає газетир.
    t = heo.pryviazaty(dov, repo="CDIAK", place="", places=[],
                       title="Метрична книга церкви с. Антонівка Ямпільського повіту")
    assert _qid(t) == ["Q13"]


def test_hazetyr_peremahaie_vybir_sered_odnoimennykh(dov: heo.Dovidnyk) -> None:
    t = heo.pryviazaty(dov, repo="DASO", place="", places=[],
                       title="Метрична книга, Лебединський повіт, 1909 р. (Бобрик, Лебедин)")
    assert "Q17" in _qid(t) and "Q16" not in _qid(t)


def test_hazetyr_ne_rozvodyt_dvoznachne_daleko_vid_knyhy(dov: heo.Dovidnyk) -> None:
    # Обидва київські Мостища в межах сусідства від Гореничів і Жулян — двозначно.
    # Єдина картка газетира — козелецька, за 65 км від решти книги: краще без
    # точки, ніж чужа (ЦДІАК 127-1078-1958, 02.12.2026).
    t = heo.pryviazaty(dov, repo="CDIAK", place="", places=[],
                       title="Метрична книга церков с. Жуляни, с. Гореничі, св. Андрія "
                             "Первозванного с. Мостище")
    assert _qid(t) == ["Q79", "Q80"]
    # Без жодної іншої точки й області картка газетира розводить, як і досі.
    t = heo.pryviazaty(dov, repo="CDIAK", place="", places=[],
                       title="Сповідний розпис с. Мостище")
    assert _qid(t) == ["Q78"] and t[0].sposib == "hazetyr"


def test_hazetyr_inshoho_povitu_movchyt(dov: heo.Dovidnyk) -> None:
    kt = heo._kontekst(dov, "DASO", "Метрична книга, Лебединський повіт", "", [])
    assert heo._z_hazetyra(dov, "Кам'яне", kt) is None


def test_prykmetnyk_povitu_na_zkoho_ne_chastyna_nazvy() -> None:
    # «Білашів Острозького повіту»: «-зького» не розпізнавалось як повіт,
    # і село шукалось під назвою «Білашів Острозького».
    assert heo.z_nazvy("Метрична книга церкви с. Білашів Острозького повіту") == ["Білашів"]


def test_povitove_misto_na_ets(dov: heo.Dovidnyk) -> None:
    # 25.10.2026: «Липовецького» давало повітове місто Липове, і Іллінці за
    # 230 км від нього відкидались «поза повітом».
    kt = heo._kontekst(dov, "DAVIO", "м. Іллінці Липовецького пов. Київської губ.", "", [])
    assert [m["qid"] for m in kt.tsentry] == ["Q30"]
    t = heo.pryviazaty(dov, repo="DAVIO", place="", places=[],
                       title="Метрична книга, м. Іллінці Липовецького пов. Київської губ.")
    assert _qid(t) == ["Q32"]


def test_mistse_bez_khvosta_pereliku() -> None:
    # 95 книг ДАОО 914: назвою села бралось «Рені й села», а другою — «за користувачем».
    assert heo._varianty("Рені й села (за користувачем; FS місця не вказує)") == ["Рені"]
    assert heo._varianty("Мінжир (Mingir), Бессарабія") == ["Мінжир", "Mingir"]
    # головна назва з префіксом лишається: «м.» з малої — не привід її викинути
    assert heo._varianty("м-ко Іллінці, Липовецький пов., Київська губ.") == ["м-ко Іллінці"]


def test_druhe_selo_i_nazva_v_duzhkakh() -> None:
    assert heo.z_nazvy("Книга реєстрації актів по селах Лапинка і Довгалівка, 1924") \
        == ["Лапинка", "Довгалівка"]
    assert heo.z_nazvy("Метричні книги церков сіл Іванівка й Благовіщенка, 1915") \
        == ["Іванівка", "Благовіщенка"]
    assert "Шевченкове" in heo.z_nazvy("Метрична книга, с. Карамахмет (тепер Шевченкове), 1890")
    # присвята храму в дужках — не село
    assert heo.z_nazvy("Метрична книга м. Сокиряни (Успенська)") == ["Сокиряни"]


def test_mistse_prykmetnykom_pry_ustanovi(dov: heo.Dovidnyk) -> None:
    t = heo.pryviazaty(dov, repo="DAHMO", place="", places=[],
                       title="Метрична книга Деражнянського костелу")
    assert _qid(t) == ["Q33"] and t[0].pevnist == "nyzka"
    t = heo.pryviazaty(dov, repo="DAVIO", place="", places=[],
                       title="Метрична книга Іллінецького костелу")
    assert _qid(t) == ["Q32"]
    # присвята церкви — не місце: «Миколаївська церква» не Миколаїв
    assert heo.z_prykmetnyka("Метрична книга Миколаївської церкви") == []


def test_prykmetnyk_u_skladenii_nazvi(dov: heo.Dovidnyk) -> None:
    # 05.11.2026: регулярка брала лише «Волинського», і 28 книг Новоград-
    # Волинського костелу лягли в село Волинка Чернігівщини.
    title = "Метрична книга Новоград-Волинського костелу"
    assert [s for s, _ in heo.z_prykmetnyka(title)] == ["Новоград-Волинського"]
    assert _qid(heo.pryviazaty(dov, repo="DAZHO", place="", places=[], title=title)) == ["Q50"]
    # «-сько-» — два місця, кожне своє
    assert [s for s, _ in heo.z_prykmetnyka(
        "Книга декретів Гайсинсько-Ольгопільського повітового земського суду")] \
        == ["Гайсинсько", "Ольгопільського"]
    # хвіст з малої — одна назва, якої з прикметника не відновити
    assert heo.z_prykmetnyka("Метричні книги Чернецько-слободського костелу") == []


def test_prykmetnyk_odynak_poza_oblastiu_lyshe_misto(dov: heo.Dovidnyk) -> None:
    # Єдина в паку Волинка — село Чернігівщини: для справи ДАЖО не парафія.
    assert heo.pryviazaty(dov, repo="DAZHO", place="", places=[],
                          title="Метрична книга Волинського костелу") == []
    # Місто поза губернією архіву — так, консисторія сягала й туди (Тетіїв, Кодима).
    assert _qid(heo.pryviazaty(dov, repo="DAZHO", place="", places=[],
                               title="Метрична книга Гайсинського костелу")) == ["Q44"]
    # «Полонського» — Полонне, а не Полонка Волині.
    assert _qid(heo.pryviazaty(dov, repo="DAHMO", place="", places=[],
                               title="Метрична книга Полонського костелу")) == ["Q55"]


def test_dva_holovni_mistsia_cherez_krapku_z_komoiu(dov: heo.Dovidnyk) -> None:
    # 05.11.2026: місце «Березне; Казимирка» (ДАРО 171) цілим рядком не знаходилось.
    t = heo.pryviazaty(dov, repo="DAHMO", place="Літин; Деражня", places=["Літин; Деражня"],
                       title="Метричні книги костелів деканату, 1828")
    assert _qid(t) == ["Q33", "Q5"] and _qid(t, "tekst") == []
    # крапка з комою в описі — не перелік (ЦДІАК 127-1012: Озерна губила точку)
    opys = "с. Озерна (Єзерна) Васильківського пов. (до 1793 — округа; нині Білоцерківський р-н)"
    assert heo._perelik_mists(opys) == [opys]


def test_dovhyi_perelik_iz_seliv_iz_povitom_dilytsia() -> None:
    # 22.11.2026: одне «с. Мала Киріївка, Ольгопільський пов., Подільська губ.» (7 слів)
    # робило з переліку збірної книги один рядок — і села випадали з мапи.
    perelik = "с. Кам’янка; Кидрасівка; Киріївка Мала; с. Мала Киріївка, Ольгопільський пов., Подільська губ."
    assert len(heo._perelik_mists(perelik)) == 4
    dovhe = "Гайсинський і Ольгопільський повіти Подільської губернії разом із Балтським і Брацлавським; Липовець"
    assert heo._perelik_mists(dovhe) == [dovhe]


def test_prykmetnyk_formy_vypadne_i_an() -> None:
    # «Саксаганська сільрада» — Саксагань; «Верховенська волость» — Верховня.
    assert "Саксагань" in heo.z_prykmetnyka("Саксаганська сільрада: народження")[0][1]
    assert "Верховня" in heo.z_prykmetnyka(
        "Відомість перепису населення, Верховенська волость, 5 дільниця")[0][1]


def test_prykmetnyk_sud_u_misti(dov: heo.Dovidnyk) -> None:
    # Воєводство з тексту — це маєтки, а не суд: Володимирка Вінниччини в
    # ньому є, але гродський суд стояв у Володимирі.
    t = heo.pryviazaty(dov, repo="CDIAK", place="", places=[],
                       title="Володимирський гродський суд, запис про маєтки в Київському "
                             "воєводстві, 1635")
    assert _qid(t) == ["Q52"]


def test_odnoimenni_rozvodyt_seriia(dov: heo.Dovidnyk) -> None:
    title = "Метричні книги с. Здовбиця"
    assert heo.pryviazaty(dov, repo="DARO", title=title, place="", places=[]) == []
    # сусідня справа того самого опису лягла біля Здолбунова — береться ближча
    t = heo.pryviazaty(dov, repo="DARO", title=title, place="", places=[],
                       seriia=[{"lat": 50.55, "lng": 26.25}])
    assert _qid(t) == ["Q34"] and t[0].sposib == "seriia"


def test_povitove_misto_shcho_nyni_selo(dov: heo.Dovidnyk) -> None:
    kt = heo._kontekst(dov, "CDIAK", "Метрична книга с. Демівка Ольгопільського повіту", "", [])
    assert [m["qid"] for m in kt.tsentry] == ["Q18"]
    t = heo.pryviazaty(dov, repo="CDIAK", place="", places=[],
                       title="Метрична книга с. Демівка Ольгопільського повіту")
    assert _qid(t) == ["Q19"]


def test_mistse_ne_kraina_i_ne_povit() -> None:
    # « Бессарабія» з пробілом не ловилась `^бессарабія$` (13 книг ДАОО, 25.10.2026);
    # «Бендерський», «Харківський полк», «Королівська канцелярія» — теж не села.
    assert heo._varianty("Аккерманський повіт, Бессарабія, Румунія") == []
    assert heo._varianty("Бендерський") == []
    assert heo._varianty("Харківський полк") == []
    assert "Королівська канцелярія" not in heo._varianty("Королівська канцелярія, Варшава")
    assert heo._varianty("Болград і задунайські колонії Бессарабії") == ["Болград"]
    assert heo._varianty("Дракула (Ізмаїльщина)") == ["Дракула"]
    assert heo._varianty("Варшава / Краків / Львів") == []
    assert heo._chystyty("кол. Кирнички") == "кирнички"
    assert heo._varianty("передмістя Чернівців-Ленківці") == [
        "Чернівців-Ленківці", "Ленківці", "Чернівці"]
    assert heo.z_nazvy("Метрична книга. Літинський костьол, м. Літин Державний архів") \
        == ["Літин"]
    assert "Прилуцька" not in heo.z_nazvy("Метричні книги, м. Прилуки і Прилуцька протопопія")


def test_orudnyi_vidminok(dov: heo.Dovidnyk) -> None:
    # «благочиння з Клокушною, Окницею, Єдинцями» — орудний відмінок.
    assert {"Q6", "Q7"} <= set(heo._kandydaty(dov, "Пилявою"))
    assert "Q9" in heo._kandydaty(dov, "Каплинцями")


def test_nechitko_z_inshym_poriadkom_sliv(dov: heo.Dovidnyk) -> None:
    # «Мечетна Велика» Балтського повіту — у паку «Велика Мечетня».
    d = heo.Dovidnyk()
    for x in dov.vsi:
        d.dodaty(dict(x))
    d.dodaty({"qid": "Q90", "name_uk": "Велика Мечетня", "kind": "село", "top": "Вінницька область",
              "admin": "Літинський район", "country": "UA", "lat": 49.33, "lng": 28.10,
              "norm_uk": "велика мечетня", "norm_ru": "", "norm_alias": "", "translit": ""})
    t = heo.pryviazaty(d, repo="CDIAK", place="", places=[],
                       title="Метрична книга церкви с. Мечетна Велика Літинського повіту")
    assert _qid(t) == ["Q90"]


def test_ruchna_stara_nazva_lyahaie_na_selo_paku(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dov: heo.Dovidnyk) -> None:
    # Стара назва села, яке пак знає під сучасною: точка — та сама, що в паку,
    # а не друга поруч.
    yaml_ = tmp_path / "ruchni.yaml"
    yaml_.write_text(
        "sela:\n"
        "- {id: pylyava-stara, nazva: Старопилявка, qid: Q6, stan: перейменоване,\n"
        "   povit: Літинський, dzherelo: тест}\n", encoding="utf-8")
    d = heo.dovidnyk(ruchni=_ruchni(yaml_), pamiat=False)
    assert d is not None
    t = heo.pryviazaty(d, repo="CDIAK", place="", places=[],
                       title="Метрична книга церкви с. Старопилявка Літинського повіту")
    assert [(x.qid, x.rol) for x in t] == [("Q6", "tytul")]
    assert heo.pereviryty_ruchni([{"id": "abc", "nazva": "А", "qid": "6", "lat": 1,
                                   "stan": "злите", "dzherelo": "x"}]) == [
        "запис 1 (abc): qid — Q-ідентифікатор Wikidata",
        "запис 1 (abc): з qid координати беруться з паку — lat/lng зайві"]


def test_tsentr_povitu_ne_odnoimenne_selo_poza_kraiem(dov: heo.Dovidnyk) -> None:
    # 05.11.2026: «Білопільський район» брав за центр Білопіль Кіровоградщини, і
    # 33 книги ДАСО Р-7720 лишались без точки як «поза повітом».
    place = "Білопільський район, Сумська обл."
    kt = heo._kontekst(dov, "DASO", "Книга реєстрації актів про народження с. Будки", place,
                       [place])
    assert [m["qid"] for m in kt.tsentry] == ["Q63"]
    t = heo.pryviazaty(dov, repo="DASO", place=place, places=[place],
                       title="Книга реєстрації актів про народження с. Будки")
    assert _qid(t) == ["Q60"]


def test_tsentr_povitu_odnoimenni_poza_kraiem_vidpadaiut(dov: heo.Dovidnyk) -> None:
    # 06.11.2026: сучасний «Василівський район» у місцях книги ДАЗПО додавав до
    # Мелітополя однойменні Василеви по країні, і 18 книг дістали Попівку
    # Харківщини біля Василевого Хутора.
    title = "Метричні книги церков Мелітопольського повіту: Оріхів, Поповка"
    places = ["с. Дніпровка, Василівський район, Запорізька область", "Поповка"]
    kt = heo._kontekst(dov, "DAZPO", title, "", places)
    assert [m["qid"] for m in kt.tsentry] == ["Q70"]
    assert "Q72" not in _qid(heo.pryviazaty(dov, repo="DAZPO", place="", places=places,
                                            title=title))


def test_tsentr_povitu_z_ridnoiu_nazvoiu_i_stepova_mezha(dov: heo.Dovidnyk) -> None:
    # 05.11.2026: «Дніпровський повіт» брав за центр Дніпрорудне (центр — Олешки),
    # 30 книг ДАХеО лягали «поза повітом».
    title = "Метрична книга с. Горностаївка Дніпровського повіту Таврійської губ."
    kt = heo._kontekst(dov, "DAHEO", title, "", [])
    assert [m["qid"] for m in kt.tsentry] == ["Q64"]
    assert _qid(heo.pryviazaty(dov, repo="DAHEO", place="", places=[], title=title)) == ["Q66"]
    # Кубей — за ~130 км від Аккермана, а Аккерманський повіт сягав Болграда.
    t = heo.pryviazaty(dov, repo="DAOO", place="", places=[],
                       title="Метрична книга с. Кубей Аккерманського повіту")
    assert _qid(t) == ["Q68"]


def test_ruchnyi_zapys_sylnishyi_za_hazetyr(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dov: heo.Dovidnyk) -> None:
    # Картка газетира хибна в полі «нині»: 11 книг ДАСО 743-1 лягли в Будки
    # Білопільщини за 45 км від сусідів по книзі (05.11.2026).
    title = "Метрична книга, Лебединський повіт, 1877-1883 р. (Будки)"
    t = heo.pryviazaty(dov, repo="DASO", place="", places=[], title=title)
    assert _qid(t) == ["Q60"] and t[0].sposib == "hazetyr"
    yaml_ = tmp_path / "ruchni.yaml"
    yaml_.write_text(
        "sela:\n"
        "- {id: budky-test, nazva: Великі Будки, inshi_nazvy: [Будки], qid: Q61,\n"
        "   stan: перейменоване, povit: Лебединський, dzherelo: тест}\n", encoding="utf-8")
    d = heo.dovidnyk(ruchni=_ruchni(yaml_), pamiat=False)
    assert d is not None
    t = heo.pryviazaty(d, repo="DASO", place="", places=[], title=title)
    assert _qid(t) == ["Q61"] and t[0].sposib == "ruchnyi"
    # інший повіт — запис не його: Будки Сумського повіту газетир не має, пак — так
    t = heo.pryviazaty(d, repo="DASO", place="", places=[],
                       title="Метрична книга, Сумський повіт, 1880 р. (Будки)")
    assert "Q61" not in _qid(t)


def test_ruchne_selo_poza_ukrainoiu_prokhodyt_filtr_huberniieiu(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dov: heo.Dovidnyk) -> None:
    # Лопазна Мглинського повіту — нині Брянщина: області в паку немає, і книга
    # ДАЧО (область — Чернігівська) відкидала точку як «поза областю».
    yaml_ = tmp_path / "ruchni.yaml"
    yaml_.write_text(
        "sela:\n"
        "- {id: lopazna-test, nazva: Лопазна, lat: 53.03, lng: 32.63, tochnist: точно,\n"
        "   stan: існує, povit: Мглинський, huberniia: Чернігівська, dzherelo: тест}\n",
        encoding="utf-8")
    d = heo.dovidnyk(ruchni=_ruchni(yaml_), pamiat=False)
    assert d is not None
    t = heo.pryviazaty(d, repo="DACHO", place="", places=[],
                       title="Сповідна книга Архангело-Михайлівської церкви села Лопазна")
    assert [x.qid for x in t] == ["r:lopazna-test"]


def test_ruchne_misto_za_kordonom_maie_krai(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dov: heo.Dovidnyk) -> None:
    # Кельці (архів APK, 62 книги дворянської депутації Радомської губернії) —
    # поза контурами областей: край — з поля `krai`, а не порожній.
    yaml_ = tmp_path / "ruchni.yaml"
    yaml_.write_text(
        "sela:\n"
        "- {id: kieltsi-test, nazva: Кельці, inshi_nazvy: [Kielce, Кельцы], lat: 50.87,\n"
        "   lng: 20.63, tochnist: точно, stan: існує, krai: Польща, dzherelo: тест}\n",
        encoding="utf-8")
    assert heo.pereviryty_ruchni(_ruchni(yaml_)) == []
    d = heo.dovidnyk(ruchni=_ruchni(yaml_), pamiat=False)
    assert d is not None
    assert heo._ruchnyi_zapys(_ruchni(yaml_)[0])["country"] == "PL"
    assert heo.pereviryty_ruchni([{**_ruchni(yaml_)[0], "country": "Polska"}])
    t = heo.pryviazaty(d, repo="APK", place="Кельці, Радомська губернія", places=[],
                       title="Akta Deputacji Szlacheckiej Guberni Radomskiej")
    assert [(x.qid, x.rol, x.oblast) for x in t] == [("r:kieltsi-test", "tytul", "Польща")]
    assert heo.pereviryty_ruchni([{**_ruchni(yaml_)[0], "krai": " "}])


def test_dubl_wikidata_ne_robyt_selo_dvoznachnym() -> None:
    """Яланець Бершадського району — двічі в паку за 2 км, третій — за 77 км.

    Крок «до 60 км від повітового міста» лишає два записи того самого села, і
    це одне поселення, а не двозначність (28.10.2026).
    """
    def selo(qid: str, lat: float, lng: float, adm: str) -> dict[str, object]:
        return {"qid": qid, "name_uk": "Яланець", "lat": lat, "lng": lng,
                "adm": adm, "obl": "вінницька область"}

    tsentr = {"qid": "Q0", "name_uk": "Ольгопіль", "lat": 48.21, "lng": 29.50}
    c = {"a": selo("a", 48.30, 29.60, "бершадський район"),
         "b": selo("b", 48.31, 29.62, "бершадський район"),
         "c": selo("c", 48.40, 28.50, "томашпільський район")}
    kt = heo._Kontekst(obl=["вінниц"], povit=["ольгоп"], tsentry=[tsentr])
    d, sposib = heo._vybraty(c, kt)
    assert d is not None and d["qid"] in ("a", "b") and sposib == "povit"


@pytest.mark.parametrize("title, place", [
    ("Religious Records — taujna, Balta, Podolia", "Подільська губ."),
    ("", "taujna, Balta, Podolia, Russian Empire"),
])
def test_selo_fs_latynkoiu_v_poviti(dov: heo.Dovidnyk, title: str, place: str) -> None:
    """Обхід FS: село латинкою з повітом — поселення паку в межах повіту (28.10.2026)."""
    t = heo.pryviazaty(dov, repo="DAHMO", title=title, place=place, places=[place])
    assert _qid(t) == ["Q41"] and t[0].sposib.startswith("latynka")


def test_polska_nazva_v_duzhkakh(dov: heo.Dovidnyk) -> None:
    t = heo.pryviazaty(dov, repo="DAHMO", place="", places=[],
                       title="Метрична книга костелу (Pohrebyszcze): смерті")
    assert _qid(t) == ["Q45"] and t[0].sposib == "latynka" and t[0].pevnist == "vysoka"


def test_latynka_odnoimenni_i_chuzhyi_povit_bez_tochky(dov: heo.Dovidnyk) -> None:
    # дві Кам'янки в межах Балтського повіту — не вгадуємо
    assert heo.pryviazaty(dov, repo="DAHMO", place="", places=[],
                          title="Court Records — kamianka, Balta, Podolia") == []
    # Таужне за 113 км від Гайсина — не в Гайсинському повіті
    assert heo.pryviazaty(dov, repo="DAHMO", place="", places=[],
                          title="Court Records — taujna, Gaysin, Podolia") == []


def test_selo_liudyny_odne_z_odnoimennykh(dov: heo.Dovidnyk) -> None:
    """`share card --selo`: людина називає, яке з однойменних (28.10.2026)."""
    with pytest.raises(heo.KartaError, match=r"кілька однойменних.*Бахмутський.*Летичівський"):
        heo.znaity_selo("Михайлівка")
    assert heo.znaity_selo("Михайлівка, Летичівський р-н")["qid"] == "Q3"
    # без підказки — серед областей архіву справи
    assert heo.znaity_selo("Михайлівка", repo="DAHMO")["qid"] == "Q3"
    with pytest.raises(heo.KartaError, match="немає в довіднику"):
        heo.znaity_selo("Неіснуйківка")


def test_raion_moldovy_inshym_napysanniam(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Довідник пише «Сороцький район», люди — ще й «Сорокський», «Сорокский» (22.12.2026)."""
    from nyshporka.catalog import store
    from nyshporka.catalog.build import build_places

    monkeypatch.setenv("NYSHPORKA_CATALOG", str(tmp_path))
    store.invalidate()
    riad = {"name_uk": "Слобідка", "lat": 48.0, "lng": 28.5}
    dump = tmp_path / "p.json"
    dump.write_text(json.dumps([
        {**riad, "qid": "Q1", "country": "MD", "admin": "Сороцький район"},
        {**riad, "qid": "Q2", "country": "MD", "admin": "Оргіївський район"},
        {**riad, "qid": "Q3", "country": "UA", "admin": "Сорокський район", "lat": 50.0},
        {**riad, "qid": "Q4", "country": "UA", "admin": "Сороцький район", "lat": 51.0},
    ]), "utf-8")
    build_places(dump, tmp_path / "p.sqlite", pack_id="p", taken="2026-12-22")
    for tekst in ("Оргеєвський р-н", "Оргеевский район", "Оргіївський район"):
        assert heo.znaity_selo(f"Слобідка, {tekst}")["qid"] == "Q2"
    # Україні інших написань не додаємо: Q4 «Сорокським» не стає, Q3 лишається собою.
    with pytest.raises(heo.KartaError, match="кілька однойменних") as e:
        heo.znaity_selo("Слобідка, Сорокський р-н")
    assert str(e.value).count("Слобідка (") == 2
    store.invalidate()


@pytest.mark.parametrize("pidkazka, qid", [
    ("Коростишівський р-н", "Q74"),
    ("Коростишівський район", "Q74"),
    ("Коростенський район", "Q75"),
    ("Малинський р-н", "Q75"),
])
def test_selo_liudyny_raiony_z_odnym_pochatkom(dov: heo.Dovidnyk, pidkazka: str,
                                               qid: str) -> None:
    """«корост» — і Коростишівський, і Коростенський: підказка звужує довшим коренем.

    19.11.2026 `--selo "Слобідка, Коростишівський р-н"` відповідало «кілька
    однойменних» і радило той самий формат, тож Слобідку назвати було ніяк.
    """
    assert heo.znaity_selo(f"Слобідка, {pidkazka}")["qid"] == qid
    with pytest.raises(heo.KartaError, match="кілька однойменних"):
        heo.znaity_selo("Слобідка, Житомирська обл.")


def test_selo_liudyny_staie_pokryttiam(dov: heo.Dovidnyk) -> None:
    t = heo.pryviazaty(dov, repo="CDIAK", place="", places=[], selo_lyudyny="Q4",
                       title="Метрична книга церкви с. Михайлівка Летичівського повіту")
    tyt = [x for x in t if x.rol == "tytul"]
    assert [(x.qid, x.sposib, x.pevnist) for x in tyt] == [("Q4", "lyudyna", "vysoka")]
    # Явний ключ має перевагу навіть тоді, коли в довіднику його ще немає.
    t2 = heo.pryviazaty(dov, repo="CDIAK", place="", places=[], selo_lyudyny="Q999999",
                        title="Метрична книга церкви с. Михайлівка Летичівського повіту")
    assert t2 == []


def test_selo_v_kartsi_i_manifesti() -> None:
    from nyshporka.share import card as K

    pole = K.normalize(selo={"qid": "Q3", "nazva": "Михайлівка", "oblast": "Хмельницька"})
    assert pole["selo"]["qid"] == "Q3"
    assert K.normalize(selo="")["selo"] == ""
    with pytest.raises(K.CardError):
        K.normalize(selo={"qid": "3"})
    case = K.apply({"title": "x"}, pole)
    assert case["karta"] == {"qid": "Q3", "nazva": "Михайлівка", "dzherelo": "людина"}


def test_slovo_bahatoslivnoi_nazvy_latynkoiu_ne_tochka() -> None:
    """🔴 «Muszyna» (Польща) — не «Мушина Гребля» Полтавщини (відгук 12.11.2026).

    Колонка `translit` зшиває латинські форми пробілом, і рушій індексував її
    по слову: назва з двох слів знаходилась за кожним окремо. Архів поза
    Україною областю не звужує, тож єдиний збіг на всю країну виходив
    «однозначно, висока». Латинська форма — лише ціла назва.
    """
    from nyshporka.geog.gazetteer import norm_name

    d = heo.Dovidnyk()
    d.dodaty({"qid": "Q4309078", "name_uk": "Мушина Гребля", "name_ru": "Мушина Гребля",
              "name_pl": "", "name_en": "Mushyna Hreblia", "kind": "село",
              "admin": "Полтавський район", "top": "Полтавська область", "country": "UA",
              "lat": 49.8, "lng": 34.9, "norm_uk": norm_name("Мушина Гребля"),
              "norm_ru": norm_name("Мушина Гребля"), "norm_alias": "",
              "translit": "musina grebla musina hreblea mushina greblia"})
    for place in ("Muszyna", "Muszyna, powiat nowosądecki"):
        assert heo.pryviazaty(d, repo="ANKNS", title="Księga urodzeń, Muszyna 1882",
                              place=place, places=[place]) == []
    # Ціла назва латинкою знаходиться, як і раніше.
    assert heo._lat("Mushyna Hreblia") in d.trl and heo._lat("Мушина Гребля") in d.trl
    assert heo._lat("Muszyna") not in d.trl and heo._lat("Hreblia") not in d.trl


def _rushii(d: heo.Dovidnyk, repo: str, title: str, *places: str, place: str = "") -> list[str]:
    return _qid(heo.pryviazaty(d, repo=repo, title=title, place=place, places=list(places)))


def test_povit_siahaie_za_oblast_arkhivu(dov: heo.Dovidnyk) -> None:
    """Єдине в довіднику село в межах повіту — воно, хоч нині це інша область: Красний Колядин
    Роменського повіту рушій відкидав, бо архів сумський, а село на Чернігівщині."""
    assert _rushii(dov, "DAVIO", "Метрична книга с. Каплинці") == []
    assert _rushii(dov, "DAVIO", "Метрична книга с. Каплинці Пирятинського повіту") == ["Q9"]
    # Без повіту — лише край, куди сягала губернія архіву.
    assert _rushii(dov, "DASO", "Метрична книга с. Каплинці") == ["Q9"]


def test_u_pereliku_kozhne_selo_svoho_povitu(dov: heo.Dovidnyk) -> None:
    assert _rushii(dov, "CDIAK", "", "Летичів, Деражнянський пов.",
                   "Михайлівка, Деражнянський пов.", "Каплинці, Пирятинський пов."
                   ) == ["Q1", "Q3", "Q9"]


def test_susidni_sela_vazhat_bilshe_za_misto(dov: heo.Dovidnyk) -> None:
    """Дві Кам'янки в повіті: одна ближче до міста, друга — поруч із рештою сіл книги."""
    r = ["Кам'янка, Балтський пов.", "Ольгопіль", "Демівка", "Таужне"]
    t = heo.pryviazaty(dov, repo="CDIAK", title="", place="", places=r)
    assert "Q43" in _qid(t) and not {"Q42"} & {x.qid for x in t}


def test_misto_z_prykmetnykom_u_nazvi(dov: heo.Dovidnyk) -> None:
    """«Новоград-Волинський» — назва міста, а не прикметник без іменника."""
    assert heo._varianty("Новоград-Волинський, Новоград-Волинський пов.")
    assert _rushii(dov, "DAZHO", "Метрична книга, м. Новоград-Волинський") == ["Q50"]
    assert heo._varianty("Подільський") == []


def test_nazvano_mistom(dov: heo.Dovidnyk) -> None:
    from nyshporka.geog.gazetteer import norm_name

    dov.dodaty({"qid": "Q90", "name_uk": "Липовець", "name_ru": "Липовец", "name_pl": "",
                "name_en": "", "kind": "село", "admin": "Львівський район",
                "top": "Львівська область", "country": "UA", "lat": 49.9, "lng": 24.0,
                "norm_uk": norm_name("Липовець"), "norm_ru": norm_name("Липовец"),
                "norm_alias": "", "translit": ""})
    assert _rushii(dov, "CDIAK", "Метрична книга церкви м. Липовець") == ["Q30"]
    assert _rushii(dov, "CDIAK", "Метрична книга церкви с. Липовець") == []


@pytest.mark.parametrize(("odne", "druhe"), [
    ("Борзнянський", "Борзенський"), ("Гадяцький", "Гадячський"),
    ("Акерманський", "Аккерманський"), ("Оргіївський", "Оргеївський"),
    ("Новоушицький", "Ушицький")])
def test_povit_kilkoma_napysanniamy(odne: str, druhe: str) -> None:
    assert (heo._povity_tekstu(f"{odne} пов.")[0].osnova
            == heo._povity_tekstu(f"{druhe} пов.")[0].osnova)


def test_raion_mista_ne_krai() -> None:
    assert heo._povity_tekstu("Київ, Подільський район") == []
    assert [p.osnova for p in heo._povity_tekstu("с. Липове, Подільський район")] == ["подил"]


def test_polk_yak_povit(dov: heo.Dovidnyk) -> None:
    """«Переяславський полк» — край довкола міста, а «Азовський полк» — військова частина."""
    assert [p.osnova for p in heo._povity_tekstu("с. Липове Переяславського козацького полку")
            ] == [heo.osnova_povitu("переяслав")]
    assert heo._povity_tekstu("Азовський полк") == []
    # Межа в полку своя.
    kt = heo._kontekst(dov, "DAPO", "Пирятинський пов.", "", [])
    polk = heo._z_povitamy(dov, kt, [heo._Povit("пирятин", ("пирятин",), polk=150)])
    assert [t["km"] for t in polk.tsentry] == [150] and "km" not in kt.tsentry[0]
    # Назвали повіт — полк уже нічого не додає.
    assert [p.osnova for p in heo._povity_tekstu("Пирятинський пов., Лубенський полк")
            ] == [heo.osnova_povitu("пирятин")]


def test_litera_podvoiena_i_skladena_nazva(dov: heo.Dovidnyk) -> None:
    """Одна літера різниці без інших доказів — лише подвоєна («Каплиннці») або в складеній
    назві: «Донино-Кам'янка» — Долино-Кам'янка."""
    assert _rushii(dov, "DAPO", "Метрична книга с. Каплиннці Пирятинського повіту") == ["Q9"]
    assert _rushii(dov, "DAPO", "Метрична книга с. Каплунці Пирятинського повіту") == []


def test_raion_poselennia_inshoiu_osnovoiu() -> None:
    """«Приазовський район» у довіднику й у назві книги — та сама основа «приазив»."""
    d = {"adm": "приазовский район | мелитополский район"}
    assert heo.v_raioni(d, ["приазив"]) and heo.v_raioni(d, ["мелитопол"])
    assert not heo.v_raioni(d, ["бердян"])


@pytest.mark.parametrize(("u_knyzi", "u_dovidnyku", "odne"), [
    ("топорищи", "топорище", True), ("янушполя", "янушпил", True), ("ходакив", "ходаки", True),
    ("бичаля", "бичал", True), ("собятин", "бобятин", False), ("калинка", "калинивка", False)])
def test_te_same_slovo(u_knyzi: str, u_dovidnyku: str, odne: bool) -> None:
    assert (heo._osnova_nazvy(u_knyzi) == heo._osnova_nazvy(u_dovidnyku)) is odne


def test_dva_zapysy_toho_samoho_sela() -> None:
    """Чорнорудка в паку двічі за 400 метрів: завжди той запис, що знає свій район."""
    d = {"name_uk": "Чорнорудка", "kind": "село", "obl": "житомирська область", "country": "UA",
         "lat": 49.846, "lng": 29.061, "kl": {"чорнорудка"}}
    holyi = {**d, "qid": "Q34793655", "adm": "житомирска област"}
    povnyi = {**d, "qid": "Q4514142", "adm": "ружинский район", "lat": 49.842}
    kt = heo._Kontekst(obl=["житомир"])
    for pary in ((holyi, povnyi), (povnyi, holyi)):
        vybrane, _ = heo._vybraty({x["qid"]: x for x in pary}, kt)
        assert vybrane is povnyi


def test_yedyne_selo_v_shyrokii_mezhi_povitu() -> None:
    """Радомисльський повіт сягав Чорнобиля: єдине в довіднику село за 105 км — його."""
    rotychi = {"qid": "Q1", "name_uk": "Ротичі", "obl": "київська область", "adm": "",
               "country": "UA", "lat": 51.05, "lng": 30.38, "kl": {"ротичи"}}
    centr = {"qid": "okruh", "lat": 50.495, "lng": 29.233, "obl": "", "km": 130}
    kt = heo._Kontekst(obl=["житомир"], povit=["радомисл"], tsentry=[centr])
    assert heo._vybraty({"Q1": rotychi}, kt)[0] is rotychi
    assert heo._vybraty({"Q1": rotychi}, heo._Kontekst(
        obl=["житомир"], povit=["радомисл"], tsentry=[{**centr, "km": 100}]))[0] is None


def test_polk_skorocheno() -> None:
    """Опис ЦДІАК скорочує: «Стародубського п.» — полк, а «Глухівської сот. та п.» — ні."""
    def polk(t: str) -> list[str]:
        return [m[1] for m in heo.TYTUL_POLK.finditer(t) if m[1] in heo.POLKY]
    assert polk("Лист козака с. Вялки Бакланської сот. Стародубського п. Євдокима") == ["Стародуб"]
    assert polk("Подвірний перепис козаків, Полтавський полк, 1767") == ["Полтав"]
    assert polk("Метрична книга Полтавського пов.") == []


def test_hazetyr_selyshche_bez_raionu() -> None:
    """Картка: «Корнин, нині Попільнянського р-ну». У паку Корнин району не має, а Корнинське
    за чотири кілометри — має, і книги Корнина йшли туди."""
    d = {"country": "UA", "obl": "житомирська область", "top": "Житомирська область"}
    korninske = {**d, "qid": "Q1", "name_uk": "Корнинське", "kind": "селище", "lat": 50.0603,
                 "lng": 29.5108, "adm": "попильнянский район", "kl": {"корнинске"}}
    kornyn = {**d, "qid": "Q2", "name_uk": "Корнин", "kind": "населений пункт", "lat": 50.0953,
              "lng": 29.5358, "adm": "корнинска волост", "kl": {"корнин"}}
    dov = heo.Dovidnyk()
    dov.vsi += [korninske, kornyn]
    dov.idx["корнинске"]["Q1"], dov.idx["корнин"]["Q2"] = korninske, kornyn
    dov.haz["корнин"].append({"o": "житоми", "r": "попил", "povity": {"сквир"}})
    assert heo._z_hazetyra(dov, "Корнин", heo._Kontekst(obl=["житомир"])) is kornyn
