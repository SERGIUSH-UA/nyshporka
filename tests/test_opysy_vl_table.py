"""Машинописний опис з виходу рушія друку (`nyshporka.opysy.vl_table`): сітка таблиці, справи за
вмістом клітинок, номери (підтвердження, літерна справа, новий розділ), смуга справи в рамці."""
from __future__ import annotations

import csv
import json
from pathlib import Path

from nyshporka.opysy import vl_table as V

_MD = """<table><tr><td>1</td><td>2</td><td>3</td><td>4</td><td>5</td></tr>
<tr><td>{a}</td><td>Дело о межевании земли помещика Иванова</td><td>04 січня 1881р.</td><td>12 березня 1882р.</td><td>12</td></tr>
<tr><td>{b}</td><td>Дело о краже у мещанина Кондратюка в Балте</td><td>02 лютого 1883р.</td><td>30 травня 1884р.</td><td>7</td></tr>
<tr><td>{c}</td><td>Список однодворцев селения Липовеньки</td><td>01 липня 1885р.</td><td>19 серпня 1885р.</td><td>3</td></tr>
</table>"""


def _opys(tmp: Path, nomery: list[tuple[str, str, str]]) -> Path:
    d = tmp / "vl"
    d.mkdir()
    for i, (a, b, c) in enumerate(nomery, start=1):
        (d / f"{i:04d}.md").write_text(_MD.format(a=a, b=b, c=c), encoding="utf-8")
        (d / f"{i:04d}.blocks.json").write_text(json.dumps(
            {"width": 1700, "blocks": [{"label": "table", "bbox": [100, 300, 1600, 2100]}]}),
            encoding="utf-8")
    return d


def _rows(p: Path) -> list[dict[str, str]]:
    return list(csv.DictReader(p.open(encoding="utf-8"), delimiter="\t"))


def test_spravy_nomery_i_smuhy(tmp_path: Path) -> None:
    d = _opys(tmp_path, [("10", "11", "12"), ("13", "13", "14")])
    res = V.build(d, tmp_path / "t.tsv", "1")
    rows = _rows(tmp_path / "t.tsv")
    assert res["cases"] == 6 and res["mistse_vl"] == 6
    # шапка з самих номерів колонок — не справа; номери підтверджені сусідами
    assert [r["no"] for r in rows] == ["10", "11", "12", "13", "13а", "14"]
    assert [bool(r["confirmed"]) for r in rows] == [True, True, True, True, False, True]
    assert rows[0]["title"].startswith("Дело о межевании") and rows[0]["year_from"] == "1881"
    assert rows[0]["folios"] == "12"
    # смуги — у рамці таблиці, по порядку, не перекриваються (крім запасу вгору)
    smuhy = [tuple(map(int, r["y"].split("-"))) for r in rows if r["page"] == "0001"]
    assert all(300 - V.ZAPAS <= a < b <= 2100 for a, b in smuhy)
    assert all(smuhy[i][1] <= smuhy[i + 1][0] + V.ZAPAS for i in range(len(smuhy) - 1))


def test_novyi_rozdil_z_odynytsi(tmp_path: Path) -> None:
    d = _opys(tmp_path, [("10", "11", "12"), ("1", "2", "3")])
    V.build(d, tmp_path / "t.tsv", "1")
    rows = _rows(tmp_path / "t.tsv")
    assert [r["no"] for r in rows] == ["10", "11", "12", "1", "2", "3"]
    assert all(r["confirmed"] == "neighbors" for r in rows)


def test_bez_ramky_tablytsi_vsia_storinka(tmp_path: Path) -> None:
    d = _opys(tmp_path, [("10", "11", "12")])
    (d / "0001.blocks.json").write_text(json.dumps({"blocks": []}), encoding="utf-8")
    res = V.build(d, tmp_path / "t.tsv", "1")
    assert res["bez_ramky"] == 3
    assert {r["y"] for r in _rows(tmp_path / "t.tsv")} == {f"0-{V.VYSOTA}"}


# ── ЦДІАК ф.49 оп.2 (26.11.2026): машинопис 1950-х, одиниця літерою I, сторінки текстом ──


def test_odynytsia_literoiu_I_ne_hubyt_pershoi_tsyfry() -> None:
    assert V._nomer_vl("I304") == (1304, "")
    assert V._nomer_vl("I 53") == (153, "")
    assert V._nomer_vl("136a") == (136, "а")
    assert V.num("I 53") == 153


def test_to_zhe_z_rokom_okrema_sprava(tmp_path: Path) -> None:
    d = tmp_path / "vl"
    d.mkdir()
    (d / "0001.md").write_text(
        "<table><tr><td>2871</td><td>Акты на латинском языке за 1725-29гг. часть I.</td><td>78</td></tr>"
        "<tr><td>2872</td><td>To me - &quot; - - &quot; - за 1730г.</td><td>53</td></tr>"
        "<tr><td>2873</td><td>То же за 1730-1735гг.</td><td>166</td></tr>"
        "<tr><td>2874</td><td>1736г.</td><td>45</td></tr></table>", encoding="utf-8")
    V.build(d, tmp_path / "t.tsv", "2")
    rows = _rows(tmp_path / "t.tsv")
    assert [r["no"] for r in rows] == ["2871", "2872", "2873", "2874"]
    assert rows[2]["title"].startswith("То же")


def test_storinka_tekstom_bez_tablytsi() -> None:
    md = ("208\n\n1 2 3 4 5\n\n1785\n\nПисьма Боровского Потоцким за 1712, 1714 и 1715 гг.\n\n"
          "1786\n\nПисьма Браницких Потоцким за 1716 и 1789 гг.\n\n"
          "Cnucos pereii, npousnecnmop na ceiwk.\n\n"
          "1787 То же Броповчика Потоцким за 1731 и 1839 гг. 3\n\n"
          "Проект письма неустановленного лица о продаже леса в имении Потоцких.\n\n6\n\n20\n\n3\n")
    sides, prev = V.records(md, (5, [{"no": 0}]))
    assert prev == (5, [{"no": 0}])
    r = sides[0]
    # номер сторінки й стовпчик аркушів — не справи; латиниця рукописної вставки — геть
    assert [x["no"] for x in r] == [1785, 1786, 1787, None]
    assert r[1]["title"] == ["Письма Браницких Потоцким за 1716 и 1789 гг."]
    assert r[2]["title"] == ["То же Броповчика Потоцким за 1731 и 1839 гг."] and r[2]["folios"] == ["3"]
    assert r[3].get("lost_no") and r[3]["title"][0].startswith("Проект письма")


def test_storinka_tekstom_khvist_poperednoi() -> None:
    r = V.records("ского уезда Подольской губернии.\n\n## I44\n\nДело о разделе имения Литинцы.\n")[0][0]
    assert r[0].get("cont") and r[0]["title"] == ["ского уезда Подольской губернии."]
    assert r[1]["no"] == 144 and r[1]["title"] == ["Дело о разделе имения Литинцы."]


def test_storinka_tekstom_smuhy_v_ramtsi_tekstu(tmp_path: Path) -> None:
    d = tmp_path / "vl"
    d.mkdir()
    (d / "0001.md").write_text("785\n\nПисьма Боровского Потоцким за 1712 г.\n\n786\n\n"
                               "Письма Браницких Потоцким за 1716 г.\n\n787\n\nПисьма Брукль Потоцким за 1763 г.\n",
                               encoding="utf-8")
    (d / "0001.blocks.json").write_text(json.dumps({"blocks": [
        {"label": "number", "bbox": [1386, 100, 1474, 177]},
        {"label": "content", "bbox": [69, 229, 1310, 2250]}]}), encoding="utf-8")
    res = V.build(d, tmp_path / "t.tsv", "2")
    rows = _rows(tmp_path / "t.tsv")
    assert [r["no"] for r in rows] == ["785", "786", "787"] and res["mistse_vl"] == 3
    smuhy = [tuple(map(int, r["y"].split("-"))) for r in rows]
    # кожна справа — своя смуга в рамці тексту, а не вся сторінка
    assert len(set(smuhy)) == 3 and all(229 - V.ZAPAS <= a < b <= 2250 for a, b in smuhy)


def test_storinka_tekstom_nomer_lantsiuzhkom_ne_rik(tmp_path: Path) -> None:
    d = tmp_path / "vl"
    d.mkdir()
    (d / "0001.md").write_text("1785\n\nПисьма Боровского Потоцким за 1712 г.\n\n1786\n\n"
                               "Письма Браницких Потоцким за 1716 г.\n\n1787\n\nПисьма Брукль Потоцким за 1763 г.\n",
                               encoding="utf-8")
    V.build(d, tmp_path / "t.tsv", "2")
    # перший номер сторінки без сусіда ще може бути роком над справою; наступні йдуть ланцюжком — номери
    assert [r["no"] for r in _rows(tmp_path / "t.tsv")][1:] == ["1786", "1787"]


def test_storinka_tekstom_zasvidchennia_ne_sprava() -> None:
    # лише засвідчувальний напис розділу (ДАХмО ф.17 оп.2, стор. 23) — справ немає
    md = ("В даний розділ опису внесено 20 (двадцять ) справ\n\n3 № по № 71 у тому числі:\n\n"
          "Заступник начальника Славутського міськарайонного управління юстиції\n\nСХВАЛЕНО\n")
    assert V.records(md)[0] == []
    # напис після справ закінчує сторінку
    md = ("1785\n\nПисьма Боровского Потоцким за 1712 г.\n\n1786\n\nПисьма Браницких Потоцким за 1716 г.\n\n"
          "Внесено на підставі акту 152 від 02.06.98 р. 116 справ.\n\nЗав. відділом Сухих\n")
    r = V.records(md)[0][0]
    assert [x["no"] for x in r] == [1785, 1786] and r[-1]["title"] == ["Письма Браницких Потоцким за 1716 г."]
    # підпис ЕК з числом над «СХВАЛЕНО» (ДАХмО ф.17 оп.2, стор. 41) — не справа
    assert V.records("Літерні номери - немає\n\nОпис склав :\n\n3\n\nСХВАЛЕНО\n\nПротокол ЕК\n")[0] == []


# ── ДАВіО ф.5 оп.3 (26.11.2026): форма № 4, перші колонки порожні, шапка з номерів колонок з вадами ──


def _td(*cells: str) -> str:
    return "<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"


def _forma4(shapka: list[str], start: int, n: int = 3) -> str:
    """Сторінка форми № 4: дві порожні колонки, номер справи в третій, назва, дата, аркуші."""
    rows = [_td(*shapka)]
    for k in range(start, start + n):
        rows.append(_td("", "", str(k), f"То же, Ивана Петровича Маньковского {k}", "", "2"))
    return "<table>" + "".join(rows) + "</table>"


def test_shapka_nomeriv_kolonok_z_vadamy_ne_hubyt_storinku() -> None:
    # VL склеїв дві клітинки, загубив номер порожньої колонки, домішав сусіднє число
    for shapka in (["1", "2", "3", "2\n4", "5", "6"], ["2", "3", "", "", "6", ""],
                   ["2", "3", "24", "", "6", ""], ["2", "3", "", "", "", ""]):
        sides, _ = V.records(_forma4(shapka, 12))
        assert [r["no"] for s in sides for r in s if r["no"] is not None] == [12, 13, 14], shapka


def test_shapka_z_troiky_pravyi_bik_rozvorotu_ne_tablytsia_z_nomeramy() -> None:
    # «3 4 5 6» — права сторінка розвороту без колонки №: назви не мають прилипнути до чужої справи
    md = "<table>" + _td("3", "4", "5", "6") + _td("Грамота митрополита о работе крестьян", "1805г.", "1", "") + "</table>"
    p = V._Tables()
    p.feed(md)
    assert V._nomery_kolonok(V.grid(p.tables[0])) is None


def test_persha_neporozhnia_klitynka_i_rowspan() -> None:
    # номер справи — у третій колонці; другий рядок назви наслідує номер через rowspan і не рахується
    md = ("<table>" + _td("", "", "769", "Геодезическое описание земли с. Лю-", "", "6")
          + _td("", "", "", "пинец, находящейся в пользовании", "", "")
          + _td("", "", "770", "То же, Аполинария Людвиговича Орловского", "", "")
          + "</table>")
    p = V._Tables()
    p.feed(md)
    assert V._persha_chysla(V.grid(p.tables[0]))
    md2 = ('<table><tr><td rowspan="2">197</td><td>Метрична книга</td></tr>'
           "<tr><td>Чорноострівської церкви</td></tr>"
           '<tr><td rowspan="2">198</td><td>Метрична книга</td></tr>'
           "<tr><td>Фельштинської церкви</td></tr></table>")
    p2 = V._Tables()
    p2.feed(md2)
    assert V._persha_chysla(V.grid(p2.tables[0]))


def test_storinka_insha_shyryna_bez_shapky_ne_hubytsia(tmp_path: Path) -> None:
    # стор. 2 — 7 колонок із шапкою, стор. 3 — 6 колонок без шапки: розкладка попередньої не підходить,
    # але номери стоять першими в рядках — сторінка лишається (ДАВіО ф.5 оп.3, стор. 56→57)
    d = tmp_path / "vl"
    d.mkdir()
    (d / "0001.md").write_text(_forma4(["1", "2", "3", "4", "5", "6", "7"], 1), encoding="utf-8")
    rows = "".join(_td("", "", str(k), f"То же, Карла Ивановича Яблонского {k}", "") for k in (4, 5, 6))
    (d / "0002.md").write_text("<table>" + rows + "</table>", encoding="utf-8")
    V.build(d, tmp_path / "t.tsv", "3")
    assert [r["no"] for r in _rows(tmp_path / "t.tsv")] == ["1", "2", "3", "4", "5", "6"]


# ── ДАВіО ф.5/ф.7/ф.12 (26.11.2026): «To же», «5^5», засвідчувальний напис у таблиці ──


def _tablytsia(*ryadky: tuple[str, ...]) -> str:
    return "<table>" + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in ryadky) + "</table>"


def test_to_zhe_zmishanym_pysmom_nazva_a_ne_data(tmp_path: Path) -> None:
    d = tmp_path / "vl"
    d.mkdir()
    # над справами — рядок, чий номер VL зіпсував («3» замість 529): без «То же» справи 530–531 далеко
    # від нього за номером і зливались у його дати (стор. 49 ф.7 оп.2)
    (d / "0001.md").write_text(_tablytsia(
        ("3", "Геодезическое описание участка крестьянина с. Соколец за 1898 г.", "6"),
        ("530", "To же за 1898 г.", "6"), ("531", "То ме за 1899 г.", "6")), encoding="utf-8")
    V.build(d, tmp_path / "t.tsv", "2")
    rows = _rows(tmp_path / "t.tsv")
    assert [r["no"] for r in rows][1:] == ["530", "531"]
    assert rows[1]["title"].startswith("To же") and rows[2]["title"].startswith("То ме")


def test_nul_u_nomeri_yak_karet() -> None:
    sides, _ = V.records(_tablytsia(("504", "То же за 1896 г.", "6"), ("5^5", "Геодезическое описание земли", "6"),
                                    ("5 ^ 6", "То же за 1895 г.", "6")))
    assert [r["no"] for s in sides for r in s] == [504, 505, 506]


def test_zasvidchennia_u_tablytsi_ne_sprava_i_ne_hubyt_storinku() -> None:
    # стор. 51 ф.7 оп.2: шапка — номер сторінки, 5 справ, 6 рядків напису
    md = _tablytsia(("47", "", "", "6"),
                    ("558", "Геодезическое описание земельного участка крестьянина с. Соколец", "", "6"),
                    ("559", "То же м. Немирова за 1903 г.", "", "4"), ("560", "То же за 1908 г.", "", "4"),
                    ("561", "То же д. Каролины за 1908 г.", "", "4"), ("562", "Недействующие описи 2,3", "", ""),
                    ("", "Дважды дописаны дела №№ : 397, 451, 520.", "", ""),
                    ("", "Под литером дела №№ : 15а, 194а, 420а.", "", ""),
                    ("", "В данную опись внесено 561 / пятьсот шестьдесят одно/ дело.", "", ""),
                    ("", "Опись усовершенствована арх. I кат.", "", ""), ("", "18.01.90", "", ""),
                    ("", "Дописано дело 562 /см.справку от", "24.10.90", ""))
    sides, _ = V.records(md, (7, [{"no": 0}]))
    spravy = [r for s in sides for r in s if r["no"] is not None]
    assert [r["no"] for r in spravy] == [47, 558, 559, 560, 561, 562]
    assert not any("Дважды" in " ".join(r["title"]) or "внесено" in " ".join(r["title"]) for s in sides for r in s)
    # російські й OCR-варіанти напису
    for t in ("Под питером дела и 340а - 389а", "Отсутствуют ед. хр. 287, 320-333", "Выбыли дела № 373, 592",
              "Опись перепечатана 03.02.90", "Пропущены №№ 393, 765", "В данную опась внесено 6 дел"):
        assert V._ZASVIDCHENNIA.match(t), t


# ── ДАВіО ф.200 оп.1 (26.11.2026): номери без першої цифри, назва на кілька рядків, «$ 721^{{2}} $» ──


def test_vtracheni_pershi_tsyfry_z_riadu(tmp_path: Path) -> None:
    # 384, далі VL читає «85…92» (втратив «3»), номер 393 в описі пропущено, далі 394–396
    ryadky = [("384", "Переписка с Подольским губернатором о дворянах", "5")]
    ryadky += [(str(n), f"Прошения польских дворян о свидетельствах {n}", "3") for n in range(85, 93)]
    ryadky += [("94", "Прошения польских дворян о свидетельствах 94", "3"),
               ("395", "Переписка о процентном сборе", "4"), ("396", "Ведомости о торговых ценах", "2")]
    d = tmp_path / "vl"
    d.mkdir()
    (d / "0001.md").write_text(_tablytsia(*ryadky), encoding="utf-8")
    V.build(d, tmp_path / "t.tsv", "1")
    rows = _rows(tmp_path / "t.tsv")
    assert [r["no"] for r in rows] == ["384", *[str(n) for n in range(385, 393)], "394", "395", "396"]
    # добудоване з ряду — не прочитане: без позначки «прочитано», якщо ланцюжок не підтвердив
    assert all(r["no_src"] == "seq" for r in rows[1:10])


def test_odna_tsyfra_ne_dobudovuietsia() -> None:
    recs = [{"_n": (59, ""), "_rozdil": 0}, {"_n": (0, ""), "_rozdil": 0}, {"_n": (62, ""), "_rozdil": 0}]
    V._pershi_tsyfry(recs)
    assert [r["_n"][0] for r in recs] == [59, 0, 62] and not any(r.get("_dobudovano") for r in recs)


def test_kolonka_nomeriv_nazva_na_kilka_ryadkiv() -> None:
    # кадр 81: номер у першій колонці лише в кожному четвертому рядку, решта — рядки назви
    md = _tablytsia(("$ 721^{{2}} $", "3", "Прошения дворян о выдаче им свиде-", "18 января"),
                    ("", "", "тельств о их дворянском происхожде-", "1897г."),
                    ("", "", "нии, количестве пахотной земли", "1898г."),
                    ("722", "", "Переписка с Подольским губернским", "28 января"),
                    ("", "", "распорядительным комитетом об отво-", "1897г."),
                    ("", "", "де земельных участков для стрельбища", "1897г."),
                    ("723", "", "Переписка с Подольским губернским", "7 апреля"))
    sides, _ = V.records(md)
    assert [r["no"] for s in sides for r in s if r["no"] is not None][:3] == [721, 722, 723]


def test_pokazhchyk_sil_ne_tablytsia_nomeriv() -> None:
    # стор. 2 ф.7 оп.2: село — № опису — номери справ, без назв справ
    md = _tablytsia(("Байраковка, с.", "2", "14,30"), ("Березовка, с.", "", "4"),
                    ("Блидки, д.", "", "398-401, 403"), ("Боблов, с.", "", "7, 83, 89"))
    p = V._Tables()
    p.feed(md)
    assert not V._kolonka_nomeriv(V.grid(p.tables[0]))


# ── ланцюжок не перебиває правильно прочитане (ДАВіО ф.7 оп.2, ф.200 оп.1; ЦДІАК ф.49 оп.2; 26.11.2026) ──


def _opys_riadkiv(tmp: Path, nomery: list[str]) -> list[dict[str, str]]:
    d = tmp / "vl"
    d.mkdir()
    ryadky = [(n, f"Дело о межевании церковных земель с. Село{k} за 1853 г.", "3") for k, n in enumerate(nomery)]
    (d / "0001.md").write_text(_tablytsia(*ryadky), encoding="utf-8")
    V.build(d, tmp / "t.tsv", "1")
    return _rows(tmp / "t.tsv")


def test_samotnii_povtor_ne_opora(tmp_path: Path) -> None:
    # стор. 5 ф.7 оп.2: «3» прочитано вдруге між 5 і 7; далі три рядки без номера, і довший ряд 41…100 має
    # інший зсув «номер − рядок» — «3» лягала в нього опорою, і правильні 7…40 ставали 4…37
    nomery = ["1", "2", "3", "4", "5", "3", *[str(n) for n in range(7, 41)], "", "", "",
              *[str(n) for n in range(41, 101)]]
    rows = _opys_riadkiv(tmp_path, nomery)
    poruch = [(r["no_read"], r["no"]) for r in rows if r["no_read"].isdigit() and 7 <= int(r["no_read"]) <= 40]
    assert poruch and all(a == b for a, b in poruch)


def test_literna_cherez_defis() -> None:
    assert V._nomer_vl("45-а") == (45, "а")
    assert V._nomer_vl("169a") == (169, "а")


def test_literna_i_propushchenyi_nomer_ne_zsuvaiut_riad(tmp_path: Path) -> None:
    # ф.200 оп.1: після 45 — літерна «45-а», далі 46…69; номер 70 в описі пропущено, далі 71…80. Рядків між
    # опорами 45 і 71 стільки ж, скільки номерів, але прочитане між ними — правильне й не зсувається на +1
    nomery = [str(n) for n in range(30, 46)] + ["45-а"] + [str(n) for n in range(46, 70)] + \
             [str(n) for n in range(71, 81)]
    rows = _opys_riadkiv(tmp_path, nomery)
    poruch = {r["no_read"]: r["no"] for r in rows}
    assert poruch["45-а"] == "45а" and poruch["46"] == "46" and poruch["69"] == "69"


# ── ДАВіО ф.799 оп.1, ф.200 оп.1, ф.468 оп.2, ДАХмО ф.17 оп.2 (01.12.2026): заголовки років, номер сторінки,
# літерна справа без номера, дубль рядка, зсув колонки № ──


def _storinka(tmp: Path, *ryadky: tuple[str, ...]) -> list[dict[str, str]]:
    d = tmp / "vl"
    d.mkdir()
    (d / "0001.md").write_text(_tablytsia(*ryadky), encoding="utf-8")
    V.build(d, tmp / "t.tsv", "1")
    return _rows(tmp / "t.tsv")


def test_zaholovok_roku_ne_data_i_nomer_storinky_ne_sprava(tmp_path: Path) -> None:
    # ф.799 стор. 6: над шапкою номер сторінки «2» (і «б» замість «6»), далі «1810 год», а заголовок
    # «1797 год» між справами доклеювався до дат попередньої
    rows = _storinka(
        tmp_path,
        ("2", "3", "", "", "б"),
        ("", "", "1810 год", "", ""),
        ("34", "", "Дело о назначении на должность священника церкви села Медвежки", "16 ноября 1810 г.", "7"),
        ("", "", "I811 год", "", ""),
        ("35", "", "Дело о рукоположении в священники села Бугакова Осенского Андрея", "26 июля 1811 г.", "6"))
    assert [r["no"] for r in rows] == ["34", "35"]
    assert rows[0]["end"] == "16 ноября 1810 г." and rows[0]["year_to"] == "1810"


def test_literna_bez_nomera_ne_zlyvaietsia(tmp_path: Path) -> None:
    # ф.799 стор. 2: «5а» VL прочитав як «На», і книга з власними аркушами липла до назви №5
    rows = _storinka(
        tmp_path,
        ("4", "Дело о рукоположении в священники церкви м.Райгорода Трудницкого С.", "19 мая 1797 г.", "32"),
        ("5", "Дело о рукоположении в священники села Повального Рощаковского Федора", "5 августа 1797 г.", "12"),
        ("На", "Книга записи родившихся, бракосочетавшихся и умерших за", "1797 г.", "12"),
        ("6", "Указы консистории, журналы заседаний и рапорты благочинных священников", "17 марта 1798 г.", "12"))
    assert [r["no"] for r in rows] == ["4", "5", "5а", "6"]
    assert rows[1]["title"].endswith("Федора") and rows[2]["title"].startswith("Книга записи")


def test_prodovzhennia_nazvy_bez_arkushiv_ne_sprava(tmp_path: Path) -> None:
    rows = _storinka(
        tmp_path,
        ("7", "Дело о рукоположении в священники церкви м.Райгорода Трудницкого С.", "19 мая 1797 г.", "32"),
        ("", "Брацлавского уезда Подольской губернии и о прочем", "", ""),
        ("8", "Дело о рукоположении в священники села Повального Рощаковского Федора", "5 августа 1797 г.", "12"))
    assert [r["no"] for r in rows] == ["7", "8"] and "Брацлавского уезда" in rows[0]["title"]


def test_vstavka_mizh_n_i_n1_bez_nomera_i_riad_ne_zsuvaietsia(tmp_path: Path) -> None:
    # окрема справа між прочитаними 45 і 46, а далі в описі пропущено 70: ряд 46…80 не зсувається на +1, а справа
    # лишається без номера — між n і n+1 це буває і літерна, і зсув колонки № (ф.200, кадр 83)
    nazva = "Дело о межевании церковных земель с. Село{} за 1853 г."
    ryadky = [(str(n), nazva.format(n), "1853 г.", "3") for n in range(30, 46)]
    ryadky.append(("", "Переписка с губернским правлением об учреждении поземельного банка", "1853 г.", "48"))
    ryadky += [(str(n), nazva.format(n), "1853 г.", "3") for n in [*range(46, 70), *range(71, 81)]]
    rows = _storinka(tmp_path, *ryadky)
    poruch = {r["title"][:20]: r["no"] for r in rows}
    assert poruch["Переписка с губернск"] == ""
    assert all(r["no"] == r["no_read"] for r in rows if r["no_read"])


def test_dubl_riadka_vl_vidkydaietsia(tmp_path: Path) -> None:
    # ДАХмО ф.17 оп.2, стор. 36: рядок повторено з іншим номером і літерою в назві — ланцюжок зсував на −1
    dubl = "Римо-католицька приходська церква м.Городок Кам'янецького повіту за 1913 р."
    rows = _storinka(
        tmp_path,
        ("104", "Римо-католицька приходська церква м.Городок Кам'янецького повіту за 1912 р.", "28 січня 1912", "135"),
        ("105", dubl, "02 січня 1913", "133"),
        ("113", dubl.replace("Кам'янецького", "Кам'янсцького"), "02 січня 1913", "133"),
        ("106", "Метрична книга про народження, шлюб, смерть за 1915 р.", "01 січня 1915", "125"))
    assert [r["no"] for r in rows] == ["104", "105", "106"]


def test_zsuv_kolonky_nomeriv_pid_zaholovkom_roku(tmp_path: Path) -> None:
    # ф.200 оп.1, кадр 39: біля «1862 год» — номер наступної справи й дати попередньої; далі номери на +1, а остання
    # справа сторінки без номера; наступна сторінка — знову правильно (339…)
    nazva = "Переписка с губернским правлением о сборе средств, справа {}"
    st1 = [(str(n), nazva.format(n), "5 января 1861 г.", "10") for n in range(320, 331)]
    st1 += [("331", "Циркуляры губернского управления и переписка с ним об уставах", "", ""),
            ("332", "1862 год", "26 декабря 1861 г. 17 декабря 1862 г.", "76")]
    st1 += [(str(n + 1), nazva.format(n), "2 января 1862 г.", "35") for n in range(332, 338)]
    st1 += [("", "Переписка с губернским управлением об учреждении поземельного банка", "16 января 1862 г.", "48")]
    st2 = [(str(n), nazva.format(n), "3 января 1863 г.", "9") for n in range(339, 350)]
    d = tmp_path / "vl"
    d.mkdir()
    (d / "0001.md").write_text(_tablytsia(*st1), encoding="utf-8")
    (d / "0002.md").write_text(_tablytsia(*st2), encoding="utf-8")
    V.build(d, tmp_path / "t.tsv", "1")
    za_nomerom = {r["no"]: r for r in _rows(tmp_path / "t.tsv")}
    assert za_nomerom["331"]["end"].startswith("26 декабря 1861")
    assert all(za_nomerom[str(n)]["title"].endswith(str(n)) for n in range(332, 338))
    assert za_nomerom["338"]["title"].startswith("Переписка с губернским управлением об учреждении")
    assert za_nomerom["339"]["title"].endswith("339")


def test_rik_poruch_zi_spravoiu_bez_nazvy_ne_zsuv(tmp_path: Path) -> None:
    # кадр 93: «824 | 1915 год | дати 824» — справжня справа, якій VL загубив назву; сторінка закінчується справою
    # з номером, тож зсуву немає і номери не чіпаються
    nazva = "Дело о реквизиции для военных нужд, справа {}"
    rows = _storinka(
        tmp_path, *[(str(n), nazva.format(n), "2 июля 1914 г.", "64") for n in range(820, 824)],
        ("824", "1915 год", "22 января 1915 г. 5 мая 1916 г.", "14"),
        *[(str(n), nazva.format(n), "6 февраля 1915 г.", "25") for n in range(825, 830)])
    assert [r["no"] for r in rows] == [str(n) for n in range(820, 830)]
    assert "22 января 1915" in rows[4]["title"] + rows[4]["end"]  # без назви дати стають назвою (`_porozhni`)


def test_to_ne_tse_to_zhe(tmp_path: Path) -> None:
    # ф.468 оп.2: «То не г.1» — «То же», а не старий номер; без назви справа 11 губилась
    rows = _storinka(
        tmp_path,
        ("10", "", "Дело по указу Вознесенского верховного суда о наложении запрещения", "", ""),
        ("11", "", "То не г.1", "", ""), ("", "", "1797год", "", ""),
        ("12", "", "Указ Вознесенского наместнического правления", "", ""))
    assert [r["no"] for r in rows] == ["10", "11", "12"] and rows[1]["title"].startswith("То не")
