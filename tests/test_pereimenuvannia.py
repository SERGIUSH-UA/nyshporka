"""Перейменування поселень за актами (`nyshporka.karta.pereimenuvannia`).

Тексти — уривки справжніх указів 1945–1946 років: кожен тест стереже форму
запису, на якій розбір уже раз помилився під час заміру 16.12.2026.
"""
from pathlib import Path

from nyshporka.geog.gazetteer import norm_name
from nyshporka.karta import pereimenuvannia as P

KYIVSKYI = ("Указ Президії ВР УРСР від 7.3.1946 «Про збереження історичних найменувань та "
            "уточнення … назв … Київської області»")
KYIV_TEKST = (
    "надалі іменувати: 1. Баришівський район Село Війтівці іменувати село Поділля і "
    "Війтовецьку сільську Раду — Подільська. Село Скопці іменувати село Веселинівка і "
    "Скопцівську сільську Раду — Веселинівська. 4. Бородянський район Село Ламбертів "
    "іменувати село Тальське і Ламбертівську сільську Раду — Тальська. Хутір Лернера, "
    "Мироцької сільської Ради, іменувати хутір Підмироцький. ")
IZMAIL = ("Указ Президії Верховної Ради УРСР від 14.11.1945 «Про збереження історичних "
          "найменувань та уточнення … назв … Ізмаїльської області»")
IZMAIL_TEKST = (
    "надалі іменувати: 1. Арцизький район Населені пункти Павлівської сільради — хутір "
    "Демір-Хаджі іменувати хутір Зелена Балка, хутір Кундук іменувати хутір Долинка. "
    "Село Новий Арциз іменувати село Вишняки і Новоарцизьку сільраду — Вишняківська. "
    "2. Болградський район Населені пункти Вайсальської сільради — село Вайсал іменувати "
    "село Василівка, село Новий Вайсал іменувати село Нововасилівка і Вайсальську "
    "сільраду — Василівська. ")


def _pary(tekst: str, akt: str) -> dict[str, dict[str, str]]:
    return {p["stara"]: p for p in P.rozibraty(tekst, akt)}


def test_rechennia_z_velykoi_i_raion() -> None:
    """«Село …» на початку речення — та сама пара, що й «село …» у переліку; район —
    останній заголовок перед парою."""
    pary = _pary(KYIV_TEKST, KYIVSKYI)
    assert pary["Скопці"]["nova"] == "Веселинівка"
    assert pary["Скопці"]["raion"] == "Баришівський"
    assert pary["Ламбертів"]["raion"] == "Бородянський"
    assert pary["Скопці"]["oblast"] == "Київська"
    assert pary["Скопці"]["typ"] == "село"


def test_khutir_z_silradoiu_mizh_nazvoiu_i_diieslovom() -> None:
    """«Хутір Лернера, Мироцької сільської Ради, іменувати хутір Підмироцький»."""
    p = _pary(KYIV_TEKST, KYIVSKYI)["Лернера"]
    assert (p["nova"], p["typ"]) == ("Підмироцький", "хутір")


def test_nazva_ne_perestupaie_rechennia_i_skladena_tsila() -> None:
    """Складені назви цілі, а нова не тягне за собою «і таку-то сільраду»."""
    pary = _pary(IZMAIL_TEKST, IZMAIL)
    assert pary["Демір-Хаджі"]["nova"] == "Зелена Балка"
    assert pary["Новий Арциз"]["nova"] == "Вишняки"
    assert pary["Новий Вайсал"]["nova"] == "Нововасилівка"
    assert pary["Вайсал"]["raion"] == "Болградський"
    assert pary["Вайсал"]["oblast"] == "Ізмаїльська"
    assert set(pary) == {"Демір-Хаджі", "Кундук", "Новий Арциз", "Вайсал", "Новий Вайсал"}


def test_utochnennia_pravopysu_ne_pereimenuvannia() -> None:
    pary = P.rozibraty("1. Старобільський район Хутір Ново-Попівка іменувати хутір "
                       "Новопопівка. Село Янівка іменувати село Іванівка. ", KYIVSKYI)
    assert [p["vyd"] for p in pary] == ["уточнення", "перейменування"]


def test_kilka_oblastei_u_zaholovku() -> None:
    """Акт на три області ділить текст розділами — область береться з розділу."""
    akt = ("Указ ПВР УРСР від 10.6.1946 «Про збереження … назв … Запорізької, Харківської "
           "та Чернігівської областей»")
    assert P.oblasti_aktu(akt) == ["Запорізька", "Харківська", "Чернігівська"]
    pary = _pary("Запорізька область 1. Оріхівський район Село Блюменталь іменувати село "
                 "Квіткове. Харківська область 1. Ізюмський район Хутір Шпеєр іменувати хутір "
                 "Зелений. ", akt)
    assert pary["Блюменталь"]["oblast"] == "Запорізька"
    assert pary["Шпеєр"]["oblast"] == "Харківська"


def _sela(*riady: tuple[str, str, str, str]) -> dict[str, list[dict[str, str]]]:
    out: dict[str, list[dict[str, str]]] = {}
    for qid, nazva, admin, top in riady:
        out.setdefault(norm_name(nazva), []).append(
            {"qid": qid, "name_uk": nazva, "admin": admin, "top": top})
    return out


SELA = _sela(
    ("Q1", "Веселинівка", "Баришівський район | Переяславський повіт", "Київська область"),
    ("Q2", "Веселинівка", "Березівський район", "Одеська область"),
    ("Q3", "Василівка", "Болградський район", "Одеська область"),
    ("Q4", "Василівка", "Кілійський район", "Одеська область"),
    ("Q5", "Іванівка", "Чигиринський район", "Черкаська область"),
    ("Q6", "Квіткове", "Оріхівський район", "Запорізька область"),
    ("Q7", "Зелене", "Мелітопольський район", "Запорізька область"),
)


def _para(nova: str, raion: str, oblast: str) -> dict[str, str]:
    return {"stara": "Стара", "nova": nova, "raion": raion, "oblast": oblast}


def test_pryviazka_za_nazvoiu_oblastiu_i_raionom() -> None:
    assert P.pryviazaty(_para("Веселинівка", "Баришівський", "Київська"), SELA)[0] == "Q1"


def test_oblast_aktu_rozhortaietsia_v_nastupnytsi() -> None:
    """Ізмаїльської області немає — її села тепер в Одеській; черкаське село 1946
    року стояло в Київській."""
    assert P.pryviazaty(_para("Василівка", "Болградський", "Ізмаїльська"), SELA)[0] == "Q3"
    assert P.pryviazaty(_para("Іванівка", "Чигиринський", "Київська"), SELA)[0] == "Q5"


def test_bez_pidtverdzhennia_raionom_ne_beremo() -> None:
    """Єдине в області — ще не те саме: села з указу може не бути в довіднику."""
    qid, chomu = P.pryviazaty(_para("Квіткове", "Пологівський", "Запорізька"), SELA)
    assert (qid, chomu) == ("", "єдине в області, район не підтверджено")
    assert P.pryviazaty(_para("Зникле", "Оріхівський", "Запорізька"), SELA) == (
        "", "сучасної назви в області немає")
    assert P.pryviazaty(_para("Василівка", "Арцизький", "Ізмаїльська"), SELA)[1] == (
        "кілька в області, район не підтверджено")


def test_nabir_tsilyi() -> None:
    """Набір у пакеті: кожен рядок має акт, дату й адресу; відомі пари на місці."""
    usi = P.usi()
    assert len(usi) > 2000
    for p in usi:
        assert p.stara and p.nova and p.akt
        if p.vyd == "друга назва":      # каталог архіву: без дати й адреси, з карткою
            assert p.akt.startswith("ЦДІАК") and p.revid
            continue
        assert p.vyd in ("перейменування", "уточнення") and len(p.data) == 10
        assert p.url.startswith(("https://uk.wikisource.org/", "https://zakon.rada.gov.ua/"))
        assert p.drukovano
    # Ланцюжок із двох актів: Каракурт → Жовтневе (1945) → Каракурт (2016), одне поселення.
    karakurt = {(p.stara, p.nova, p.data[:4]): p.qid for p in P.za_nazvoiu("Каракурт")
                if p.raion == "Болградський"}
    assert karakurt[("Каракурт", "Жовтневе", "1945")] == karakurt[("Жовтневе", "Каракурт", "2016")]
    assert karakurt[("Жовтневе", "Каракурт", "2016")]
    # М'ястківка → Городківка, указ по Вінницькій області; qid — з паку поселень.
    miastkivka = [p for p in P.za_nazvoiu("Мястківка") if p.nova == "Городківка"]
    assert miastkivka and miastkivka[0].qid == "Q2064434"
    assert "Відомості" in miastkivka[0].drukovano
    assert any(p.stara == "М'ястківка" for p in P.za_qid("Q2064434"))
    # Рядки без сучасного поселення лишаються в наборі — це теж архівна довідка.
    assert sum(1 for p in usi if not p.qid) > 500


def test_chytannia_z_inshoho_faila(tmp_path: Path) -> None:
    f = tmp_path / "p.tsv"
    f.write_text("\t".join(P.POLIA) + "\n" + "\t".join(
        ["Скопці", "Веселинівка", "село", "Баришівський", "Київська", "1946-03-07",
         "перейменування", "Указ", "Відомості", "https://uk.wikisource.org/wiki/X", "1", "Q1"])
        + "\n", encoding="utf-8")
    assert [p.nova for p in P.za_nazvoiu("скопці", shliakh=f)] == ["Веселинівка"]
    assert P.za_qid("Q1", shliakh=f)[0].stara == "Скопці"
    assert P.usi(tmp_path / "nema.tsv") == ()



POSTANOVA = (
    "ПОСТАНОВА Верховної Ради України Про перейменування окремих населених пунктів та районів "
    "(Відомості Верховної Ради (ВВР), 2016, № 9, ст.96) Відповідно до пункту 29 Верховна Рада "
    "України постановляє : 1. Перейменувати окремі населені пункти та райони: 1) у Вінницькій "
    "області: село Радянське Русавської сільської ради Ямпільського району на село Нечуївка; "
    "2) у Донецькій області: Артемівський район на Бахмутський район; місто Артемівськ на місто "
    "Бахмут; село Карла Маркса Піддубненської сільської ради Великоновосілківського району на "
    "село Мирне; селище міського типу Свердлове Пролетарської селищної ради Гірницької районної "
    "в місті Макіївка ради на селище міського типу Холодне; село Первомайське Бойківської "
    "селищної територіальної громади Кальміуського району (код КАТОТТГ UA14100010300095728) "
    "на село Кам’янувате. 2. Ця Постанова набирає чинності. Голова Верховної Ради України "
    "В.ГРОЙСМАН м. Київ 4 лютого 2016 року № 984-VIII Про перейменування Постанова Верховної "
    "Ради України від 04.02.2016 № 984-VIII Прийняття від 04.02.2016")


def test_postanova_rady() -> None:
    """Сільрада, громада, міський район і код КАТОТТГ між назвою й «на» назви не ламають;
    район без поселення («Артемівський район на …») — не пара."""
    pary = {p["stara"]: p for p in P.rozibraty_postanovu(POSTANOVA)}
    assert set(pary) == {"Радянське", "Артемівськ", "Карла Маркса", "Свердлове", "Первомайське"}
    assert (pary["Радянське"]["nova"], pary["Радянське"]["raion"],
            pary["Радянське"]["oblast"]) == ("Нечуївка", "Ямпільський", "Вінницька")
    assert pary["Карла Маркса"]["raion"] == "Великоновосілківський"
    assert pary["Карла Маркса"]["oblast"] == "Донецька"
    assert (pary["Свердлове"]["typ"], pary["Свердлове"]["nova"]) == ("смт", "Холодне")
    assert pary["Первомайське"]["nova"] == "Кам’янувате"
    shapka = P.shapka_postanovy(POSTANOVA)
    assert shapka["data"] == "2016-02-04" and "№ 984-VIII" in shapka["akt"]
    assert shapka["drukovano"] == "Відомості Верховної Ради України, 2016, № 9, ст.96"


def test_oblast_iz_samoho_riadka() -> None:
    p = P.rozibraty_postanovu("Перейменувати село Болгарка Бердянського району Запорізької "
                              "області на село Софіївка. Голова Верховної Ради України")[0]
    assert (p["raion"], p["oblast"], p["nova"]) == ("Бердянський", "Запорізька", "Софіївка")


def test_lantsiuzhok_lyshe_z_tym_samym_raionom() -> None:
    def r(stara: str, nova: str, raion: str, oblast: str, data: str, qid: str) -> dict[str, str]:
        return {"stara": stara, "nova": nova, "raion": raion, "oblast": oblast, "data": data,
                "vyd": "перейменування", "qid": qid}
    riadky = [r("Каракурт", "Жовтневе", "Болградський", "Ізмаїльська", "1945-11-14", ""),
              r("Тараклія", "Жовтневе", "Арцизький", "Ізмаїльська", "1945-11-14", ""),
              r("Жовтневе", "Каракурт", "Болградський", "Одеська", "2016-05-12", "Q9")]
    assert P.dobuduvaty_lantsiuzhky(riadky) == 1
    assert [x["qid"] for x in riadky] == ["Q9", "", "Q9"]


def test_druha_nazva_z_katalohu_arkhivu() -> None:
    p = P.druha_nazva_cdiak("Вірмени (Армяни), с.", "Кам'янець-Подільського р-ну Хмельницької обл.")
    assert p == {"stara": "Армяни", "nova": "Вірмени", "typ": "село", "vyd": "друга назва",
                 "raion": "Кам'янець-Подільський", "oblast": "Хмельницька"}
    # Варіант написання й пояснення в дужках — не друга назва.
    assert P.druha_nazva_cdiak("Бондурівка (Бондарівка), с.", "Немирівського р-ну Вінницької обл.") is None
    assert P.druha_nazva_cdiak("Бандурове (Старе і Нове), с.", "Гайсинського р-ну Вінницької обл.") is None
    assert P.druha_nazva_cdiak("Брилівка (Буркатівка), с.", "Ставищенський р-н Київської обл.")[
        "raion"] == "Ставищенський"



def test_operatsiia_geog_renamed() -> None:
    """Операція для агента: рядки з актом, покриття з межею набору, нуль із поясненням."""
    from nyshporka import ops as O

    env = O.call("geog.renamed", {"q": "Мястківка"})
    rows = env.data["renames"]
    assert any(r["nova"] == "Городківка" and r["qid"] == "Q2064434" and r["akt"] for r in rows)
    assert env.coverage and "1945" in env.coverage[0].scope
    env = O.call("geog.renamed", {"q": "Жовтневе", "oblast": "Ізмаїльськ"})
    assert env.data["renames"] and {r["oblast"] for r in env.data["renames"]} <= {
        "Ізмаїльська", "Одеська"}
    env = O.call("geog.renamed", {"q": "Немаєтакогосела"})
    assert env.data["renames"] == [] and any(w.code == "nothing_found" for w in env.warnings)
