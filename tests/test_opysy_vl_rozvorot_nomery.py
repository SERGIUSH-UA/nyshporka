"""Номери справ машинописного опису, читаного половинами розвороту (ЦДІАК ф.1346 оп.1, ф.1379 оп.1,
03.12.2026): загублені перші цифри цілим рядом, ряди прочитаних номерів, які ланцюжок не перебиває,
сплутані 3 і 8, вигаданий рушієм рядок, номер і назва в одній клітинці."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from nyshporka.opysy import vl_table as V


def _tablytsia(*ryadky: tuple[str, ...]) -> str:
    return "<table>" + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in ryadky) + "</table>"


def _sprava(n: str, k: int) -> tuple[str, str, str, str]:
    return (n, f"Ордера казначею полка о записи в книгу прихода и расхода номер {k}", "1855 г.", "12")


def _build(tmp_path: Path, *storinky: list[tuple[str, ...]]) -> list[dict[str, str]]:
    d = tmp_path / "vl"
    d.mkdir()
    for i, ryadky in enumerate(storinky, 1):
        (d / f"{i:04d}.md").write_text(_tablytsia(*ryadky), encoding="utf-8")
    V.build(d, tmp_path / "t.tsv", "1")
    return list(csv.DictReader((tmp_path / "t.tsv").open(encoding="utf-8"), delimiter="\t"))


def test_riad_bez_pershykh_tsyfr_ne_vidkryvaie_rozdil(tmp_path: Path) -> None:
    # права половина розвороту: «1.–5.» після 90 і перед 96 — це 91–95, а не новий розділ з 1
    rows = _build(tmp_path,
                  [_sprava(f"{n}.", n) for n in range(80, 91)],
                  [_sprava(f"{n}.", n) for n in range(1, 6)] + [_sprava(f"{n}.", n) for n in range(96, 101)])
    assert [r["no"] for r in rows] == [str(n) for n in range(80, 101)]


def test_vtracheni_riady_mezha_nastupnym_prochytanym() -> None:
    recs = [{"_n": (n, "")} for n in (126, 127, 33, 34, 35, 36, 37, 38, 139, 140)]
    V._vtracheni_riady(recs)
    assert [r["_n"][0] for r in recs] == [126, 127, 133, 134, 135, 136, 137, 138, 139, 140]
    assert all(r.get("_dobudovano") for r in recs[2:8]) and not recs[0].get("_dobudovano")


def test_vtracheni_riady_odna_tsyfra_lyshe_riadom_vid_trokh() -> None:
    recs = [{"_n": (n, "")} for n in (89, 90, 1, 2, 93, 94)]
    V._vtracheni_riady(recs)
    assert [r["_n"][0] for r in recs] == [89, 90, 1, 2, 93, 94]


def test_riady_prochytanykh_ne_perebyvaie_lantsiuzhok() -> None:
    # 18 рядків між опорами 1 і 20: рушій загубив рядок справи 8 і додав зайвий рядок без номера після 15 —
    # рядків стільки ж, скільки номерів, лише випадково; прочитані ряди 1–7, 9–15, 16–20 лишаються
    nomery: list[Any] = [*range(1, 8), *range(9, 16), None, *range(16, 21)]
    recs: list[dict[str, Any]] = [{"_n": (n, ""), "no": "" if n is None else str(n)} for n in nomery]
    idx = list(range(len(recs)))
    V._zapovnyty(recs, idx, [(0, 1), (len(recs) - 1, 20)])
    assert [r["no"] for r in recs] == [str(n) if n else "" for n in nomery]


def test_riad_starykh_nomeriv_lantsiuzhok_vypravliaie() -> None:
    # ряд, що виходить за опори (старі номери 83… між 84 і 102), ланцюжок виправляє, як і досі
    nomery = [84, *range(83, 100), 102]
    recs: list[dict[str, Any]] = [{"_n": (n, ""), "no": str(n)} for n in nomery]
    V._zapovnyty(recs, list(range(len(recs))), [(0, 84), (len(recs) - 1, 102)])
    assert [int(r["no"]) for r in recs] == list(range(84, 103))


def _recs(*nomery: int) -> list[dict[str, Any]]:
    return [{"no": str(n), "no_src": "read", "confirmed": "neighbors"} for n in nomery]


def test_splutani_3_i_8() -> None:
    # «118» між 112 і 115 (114 рушій зліпив із сусідньою справою) — це 113
    recs = _recs(110, 111, 112, 118, 115, 116, 117, 118, 119)
    V._poza_poriadkom(recs, list(range(len(recs))))
    assert [r["no"] for r in recs] == ["110", "111", "112", 113, "115", "116", "117", "118", "119"]
    assert recs[3]["confirmed"] == ""


def test_vyhadanyi_riadok_znimaie_nomer() -> None:
    # «106.» між 95 і 97 — це 96; рядок «107.» рушій вигадав (повтор справи), і 107 далі вже є
    recs = _recs(93, 94, 95, 106, 107, *range(97, 109))
    V._poza_poriadkom(recs, list(range(len(recs))))
    assert [r["no"] for r in recs[:6]] == ["93", "94", "95", 96, "", "97"]
    assert [r["no"] for r in recs[5:]] == [str(n) for n in range(97, 109)]


def test_riad_splutanyi_tsilym() -> None:
    # «184–189» між 133 і 140 — 134–139: та сама цифра на тому самому місці в усьому ряді
    recs = _recs(*range(128, 134), *range(184, 190), *range(140, 150), *range(184, 190))
    V._poza_poriadkom(recs, list(range(len(recs))))
    assert [int(r["no"]) for r in recs[:22]] == list(range(128, 150))
    assert [r["no"] for r in recs[22:]] == [str(n) for n in range(184, 190)]


def test_dovhyi_riad_bez_odniiei_zaminy_lyshaietsia() -> None:
    # кадр, знятий двічі: ряд 1179–1185 повторено — жодна заміна цифри не кладе його між сусідами
    recs = _recs(*range(1170, 1179), *range(1179, 1186), *range(1179, 1190))
    pered = [r["no"] for r in recs]
    V._poza_poriadkom(recs, list(range(len(recs))))
    assert [r["no"] for r in recs] == pered


def test_odynokyi_poza_poriadkom_bez_povtoru_lyshaietsia() -> None:
    recs = _recs(10, 11, 12, 57, 13, 14)
    V._poza_poriadkom(recs, list(range(len(recs))))
    assert [r["no"] for r in recs] == ["10", "11", "12", "57", "13", "14"]


def test_nomer_i_nazva_v_odnii_klitintsi() -> None:
    row = [("127. Приказы главноуправляющего малороссийскими полками", True), ("1855 г.", True), ("12", True)]
    out = V._split(row, 0, len(row))
    assert out["no"] == 127 and out["title"] == ["Приказы главноуправляющего малороссийскими полками"]


def test_kolonka_nomera_livishe_za_shapku() -> None:
    # шапка показує № у другій колонці, а дані мають номер у першій, друга — порожня чи текст
    g = [[("x", True), ("№", True), ("Заголовок", True)],
         *[[(f"{n}.", True), ("Дело о казаках", True), ("12", True)] for n in range(1, 6)]]
    sides = [{"no": 1}]
    V._no_livishe(g, 1, sides)
    assert sides[0]["no"] == 0


def test_literna_zi_splutanoiu_tsyfroiu() -> None:
    # «189а» одразу за 139 — це 139а (машинопис плутає 3 і 8); «140а» за 140 лишається
    recs = [{"no": n, "no_src": "read", "confirmed": "neighbors"} for n in ("138", "139", "189а", "140", "140а")]
    V._literni_splutani(recs, list(range(len(recs))))
    assert [r["no"] for r in recs] == ["138", "139", "139а", "140", "140а"] and recs[2]["confirmed"] == ""


def test_zaholovok_rozdilu_ne_sprava() -> None:
    assert V._rozdil_zaholovok({"no": 1, "no_raw": "У1.", "title": ["ЛАБ 6 МАЛОРОССИЙСКОГО КОННОГО КАЗАЧЕГО ПОЛКА"],
                                "dates": [], "folios": []})
    # справа з номером 1 і звичайною назвою — справа
    assert not V._rozdil_zaholovok({"no": 1, "no_raw": "1.", "title": ["Приказы по полку за 1855 год"],
                                    "dates": ["1855 г."], "folios": ["12"]})
    assert not V._rozdil_zaholovok({"no": 1, "no_raw": "1.", "title": ["Приказы по полку"], "dates": [],
                                    "folios": []})


def test_rowspan_shapky_ne_robyt_spravy_shapkoiu(tmp_path: Path) -> None:
    # «Зазначки» шапки об'єднано вниз на три рядки справ: ці справи не шапка (ЦДІАК ф.1379 оп.1, кадр 26)
    md = ("<table><tr><td>Порядковий номер</td><td>Діловодний номер</td><td>Заголовок одиниці зберігання</td>"
          "<td>Дати початку і закінчення</td><td>Кількість аркушів</td><td rowspan=\"4\">Зазначки</td></tr>"
          + "".join(f"<tr><td>{n}.</td><td>Дело о приеме полком провиантских телег номер {n}</td>"
                    f"<td>29 октября 1855 г.</td><td>12</td></tr>" for n in (225, 226, 227))
          + "<tr><td>228.</td><td>Дело о приеме в полковое хозяйство котелков</td><td>18 октября 1855 г.</td>"
            "<td>10</td><td></td><td></td></tr></table>")
    d = tmp_path / "vl"
    d.mkdir()
    (d / "0001.md").write_text(md, encoding="utf-8")
    V.build(d, tmp_path / "t.tsv", "1")
    rows = list(csv.DictReader((tmp_path / "t.tsv").open(encoding="utf-8"), delimiter="\t"))
    assert [r["no"] for r in rows] == ["225", "226", "227", "228"]
