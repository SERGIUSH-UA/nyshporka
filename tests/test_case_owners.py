"""Власник кадру котушки (`cases.owners`): яке читання кадру живе в пошуку.

Аудит 07.12.2026: облік дублів був прапорцем на цілому прогоні плівки, а правда
посторінкова. Тут стережеться саме правило власника: читання справи живе
завжди, читання плівки — лише там, де справи цього кадру (цієї родини голосу)
немає; ідентичність котушки — з паспорта, MF↔DGS — лише декларацією.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest
from _cherha import drop_space, frames, make_space

OW: Any = None
S: Any = None


@pytest.fixture
def space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    make_space(tmp_path, monkeypatch)
    global OW, S
    from nyshporka import htr_store
    from nyshporka.cases import owners

    OW, S = owners, htr_store
    owners.forget()
    yield tmp_path
    owners.forget()
    drop_space()


def _side(d: Path, **kw: Any) -> None:
    (d / "_source.json").write_text(json.dumps(kw, ensure_ascii=False), encoding="utf-8")


def _run(space: Path, name: str, case_dir: Path, names: list[str], *,
         model: str = "pysar_cyr_v31.pt", key: str = "", updated: str = "2026-12-01") -> Path:
    out = space / "reports" / "htr" / name
    out.mkdir(parents=True, exist_ok=True)
    for n in names:
        (out / f"{Path(n).stem}.txt").write_text(f"{name} {n}\n", encoding="utf-8")
    (out / "_htr_meta.json").write_text(json.dumps({
        "case_dir": str(case_dir), "case_key": key, "model": model, "done": True,
        "updated": updated, "pages": {n: {"lines": 1} for n in names}},
        ensure_ascii=False), encoding="utf-8")
    return out


def _names(n: int) -> list[str]:
    return [f"{i:04d}.jpg" for i in range(1, n + 1)]


def _fresh() -> None:
    OW.touch("тест")
    S._RUNS_CACHE = None
    S._META_MEMO.clear()


@pytest.fixture
def plivka(space: Path) -> Path:
    """Плівка DGS 005601612 на 6 кадрів, прочитана Писарем і Дяком."""
    film = frames(space, "anrm_211/film-005601612", 6)
    _side(film, dgs="005601612", shifra="ANRM 211-3-film005601612",
          split_into=["ANRM/211/3/50"])
    _run(space, "film-005601612", film, _names(6))
    _run(space, "film-005601612-diak_v16", film, _names(6), model="pysar_cyr_v31.pt+diak_v16")
    return film


def _part(space: Path, film: Path, spr: str, first: str, last: str, *,
          read: list[str] | None = None, model: str = "pysar_cyr_v31.pt",
          own_dgs: bool = True) -> Path:
    d = frames(space, f"anrm_211/op3-spr-{spr}", 0)
    dgs = json.loads((film / "_source.json").read_text(encoding="utf-8")).get("dgs") or ""
    _side(d, shifra=f"ANRM 211-3-{spr}", **({"dgs": dgs} if own_dgs else {}),
          split_from={"dir": str(film.relative_to(space)).replace("\\", "/"),
                      "first": first, "last": last})
    if read is not None:
        _run(space, f"op3-spr-{spr}" + ("" if "+" not in model else "-" + model.rsplit("+", 1)[-1]),
             d, read, model=model, key=f"ANRM/211/3/{spr}")
    return d


def test_chastyna_zabyraie_lyshe_svoi_storinky_svoiei_rodyny(space: Path, plivka: Path) -> None:
    # 0001–0003 — справа 50 з прогоном Писаря; 0004–0005 — справа 51 без прогону; 0006 — «-»
    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=["0001.jpg", "0002.jpg"])
    _part(space, plivka, "51", "0004.jpg", "0005.jpg")
    _fresh()

    # Писар плівки: 0001–0002 забрала справа; 0003 справа не прочитала — живе
    assert OW.hidden("film-005601612") == {"0001", "0002"}
    # Дяка справа не має — уся плівка живе Дяком (неперенесений голос)
    assert OW.hidden("film-005601612-diak_v16") == frozenset()
    # читання справи живе завжди — його облік не чіпає
    assert OW.hidden("op3-spr-50") is None
    assert OW.live_pages("film-005601612") == {"0003", "0004", "0005", "0006"}
    assert OW.stamp_suffix("op3-spr-50") == ""
    assert OW.stamp_suffix("film-005601612").startswith("|o:")


@pytest.mark.parametrize(("model", "family"), [
    ("pysar_cyr_v31.pt", "pysar"),
    ("pysar_cyr_v31.pt+diak_v16", "diak"),
    ("pysar_cyr_v31.pt+logofet_ro_v11", "logofet"),
    ("pysar_cyr_v19.pt+skryba_pp_v3", "skryba"),
    ("skryba_pp_v5", "skryba"),
    ("regent_v6.safetensors", "regent"),
])
def test_rodyna_holosu_z_zhyvykh_imen_modelei(space: Path, model: str, family: str) -> None:
    # Складене ім'я — модель рядків основного прогону + голос: родина ОДНА, голосу.
    assert OW.families_of(model) == {family}


def test_skladenyi_holos_ne_khovaie_pysaria_plivky(space: Path) -> None:
    # Рецензія 07.12 (R1): новіший `pysar…+logofet` мав родини {pysar, logofet}
    # і за родиною pysar перемагав Писаря плівки — той ховався цілим.
    film = frames(space, "anrm_211/film-005605308", 4)
    _side(film, dgs="005605308", shifra="ANRM 211-5-film005605308", split_into=["ANRM/211/5/9"])
    _run(space, "film-005605308", film, _names(4), updated="2026-11-01")
    _run(space, "film-005605308-logofet_ro_v11", film, _names(4),
         model="pysar_cyr_v31.pt+logofet_ro_v11", updated="2026-12-05")
    _run(space, "film-005605308-diak_v16", film, _names(4),
         model="pysar_cyr_v31.pt+diak_v16", updated="2026-12-06")
    _part(space, film, "9", "0001.jpg", "0002.jpg", read=["0001.jpg", "0002.jpg"],
          model="pysar_cyr_v31.pt+diak_v16")
    _fresh()

    assert OW.hidden("film-005605308") == frozenset()
    assert OW.hidden("film-005605308-logofet_ro_v11") == frozenset()
    # Дяка справа несе на 0001–0002 — лише там Дяк плівки сховано
    assert OW.hidden("film-005605308-diak_v16") == {"0001", "0002"}


def test_nichoho_ne_skhovano_bez_sufiksa(space: Path, plivka: Path) -> None:
    # Плівка, з якої справи нічого не забрали: штамп той самий, що до обліку
    # власників, — прогін не застаріває в сторі даремно (рецензія 07.12, I7).
    _fresh()
    assert OW.hidden("film-005601612") == frozenset()
    assert OW.stamp_suffix("film-005601612") == ""
    assert OW.stamp_suffixes(["film-005601612"]) == {}
    from nyshporka.search import decode as D

    assert D.stamp_of("film-005601612") == D.stamp_base("film-005601612")


def test_poshuk_do_pereindeksatsii_bere_vchorashnii_tekst(space: Path, plivka: Path) -> None:
    # Власники змінились, стор ще не переписано: прогін плівки шукається своїм
    # учорашнім текстом (дубль), а не випадає з пошуку цілим (схована сторінка).
    from nyshporka.search import store as ST

    list(ST.ensure_all(["film-005601612", "film-005601612-diak_v16"]))
    _part(space, plivka, "50", "0001.jpg", "0002.jpg", read=["0001.jpg", "0002.jpg"])
    _fresh()
    assert OW.stamp_suffix("film-005601612")          # o-частина змінилась
    assert ST.stale_count(["film-005601612"]) == 1    # і стор це знає
    hits = ST.grep("film-005601612 0001", ["film-005601612"])["hits"]
    assert [h["name"] for h in hits] == ["film-005601612"]


def test_dosylka_z_toiu_samoiu_kotushkoiu_zabyraie_za_nomeramy(space: Path) -> None:
    film = frames(space, "anrm_134/film-005773800_cat1835", 6)
    _side(film, dgs="005773800", shifra="ANRM 134-2-film005773800", split_into=["ANRM/134/2/99"])
    _run(space, "film-005773800_cat1835", film, _names(6))
    d100 = space / "data/raw/anrm_134/film-005773800_d100"
    d100.mkdir(parents=True)
    for n in ("0003.jpg", "0004.jpg"):
        (d100 / n).write_bytes(b"x")
    _side(d100, dgs="005773800", film="005773800", shifra="ANRM 134-2-100", spr="100_film")
    _run(space, "film-005773800_d100", d100, ["0003.jpg", "0004.jpg"], key="ANRM/134/2/100")
    _fresh()

    assert OW.hidden("film-005773800_cat1835") == {"0003", "0004"}
    assert OW.hidden("film-005773800_d100") is None


def test_tretii_riven_i_skanoteka(space: Path) -> None:
    film = frames(space, "bess_early/anrm_3/film-005610505", 3)
    _side(film, dgs="005610505", split_into=["ANRM/3/1/1"])
    _run(space, "f3", film, _names(3))
    part = frames(space, "bess_early/anrm_3/op1-spr-1", 0)
    _side(part, shifra="ANRM 3-1-1",
          split_from={"dir": "data/raw/bess_early/anrm_3/film-005610505",
                      "first": "0001.jpg", "last": "0002.jpg"})
    _run(space, "op1-spr-1", part, ["0001.jpg", "0002.jpg"])
    # Тека Сканотеки ПТГ: `_split.json` — карта сканів, не журнал розбивки
    sk = frames(space, "skan/ptg_1", 2)
    (sk / "_split.json").write_text(json.dumps({
        "source": "https://metryki.genealodzy.pl", "frames": {"0001.jpg": ["1", "L"]}}),
        encoding="utf-8")
    _fresh()

    assert OW.hidden("f3") == {"0001", "0002"}
    idx = OW.index()
    rec = idx.folders.get(os.path.normcase(os.path.realpath(sk))) or {}
    assert "split_journal" not in rec and rec.get("kind", "") == ""


def test_teky_pid_pasportom_arkhivu_vydno(space: Path) -> None:
    # Рецензія 07.12 (B3): `data/raw/rgia_592/_source.json` робив теку архіву
    # листом обходу — 186 підтек (джерела розкладок і частини) індекс не бачив.
    arch = space / "data/raw/rgia_592"
    arch.mkdir(parents=True)
    _side(arch, source="rgia", title="РДІА ф.592")
    film = frames(space, "rgia_592/film-004417081", 4)
    _side(film, dgs="004417081", split_into=["RGIA/592/1/5"])
    _run(space, "rgia-film", film, _names(4), updated="2026-11-01")
    part = frames(space, "rgia_592/op1-spr-5", 0)
    _side(part, shifra="РДІА 592-1-5",
          split_from={"dir": "data/raw/rgia_592/film-004417081",
                      "first": "0001.jpg", "last": "0003.jpg"})
    _run(space, "rgia-op1-spr-5", part, ["0001.jpg", "0002.jpg", "0003.jpg"])
    meta = space / "reports/htr/rgia-film/_htr_meta.json"
    m = json.loads(meta.read_text(encoding="utf-8"))
    m["superseded"] = True        # позначка старої розкладки — до обліку власників
    meta.write_text(json.dumps(m), encoding="utf-8")
    _fresh()

    idx = OW.index()
    assert (idx.folders[os.path.normcase(os.path.realpath(film))]["kind"]) == OW.KIND_FILM
    # застарілий superseded такої плівки теж рахується й знімається `--sync`
    assert OW.health()["legacy_superseded"] == 1
    assert OW.sync()["superseded_stripped"] == 1
    assert OW.hidden("rgia-film") == {"0001", "0002", "0003"}


def test_junction_odna_teka_dvoma_shliakhamy(space: Path, tmp_path: Path) -> None:
    _winapi = pytest.importorskip("_winapi")
    real_root = tmp_path / "archive_T"
    film = real_root / "film-005601613"
    film.mkdir(parents=True)
    for n in _names(3):
        (film / n).write_bytes(b"x")
    _side(film, dgs="005601613", split_into=["ANRM/211/3/9"])
    link = space / "data/raw/anrm_211"
    link.parent.mkdir(parents=True, exist_ok=True)
    _winapi.CreateJunction(str(real_root), str(link))
    part = space / "data/raw/anrm_211b/op3-spr-9"
    part.mkdir(parents=True)
    _side(part, shifra="ANRM 211-3-9",
          split_from={"dir": "data/raw/anrm_211/film-005601613",
                      "first": "0001.jpg", "last": "0003.jpg"})
    # прогін плівки читав крізь junction, справа — справжнім шляхом хмари
    _run(space, "fj", link / "film-005601613", _names(3))
    _run(space, "op3-spr-9", part, ["0002.jpg"])
    _fresh()

    assert OW.hidden("fj") == {"0002"}


def test_mf_lyshe_z_deklaratsiieiu(space: Path) -> None:
    film = frames(space, "anrm_211/film-005610505", 4)
    _side(film, dgs="005610505", split_into=["ANRM/211/1/1"])
    _run(space, "dgs-run", film, _names(4), updated="2026-11-01")
    mf = space / "data/raw/anrm_211/fsfilm_2328638"
    mf.mkdir(parents=True)
    mf_names = [f"2328638_{i:04d}.jpg" for i in range(1, 5)]
    for n in mf_names:
        (mf / n).write_bytes(b"x")
    _side(mf, film="2328638")
    _run(space, "mf-run", mf, mf_names, updated="2026-12-05")
    _fresh()
    # без декларації MF — окрема котушка: обидва читання живі цілком
    assert OW.hidden("mf-run") is None
    assert OW.hidden("dgs-run") == frozenset()

    decl = space / "decl.json"
    decl.write_text(json.dumps({"mirrors": [
        {"mf": "2328638", "dgs": "005610505", "offset": 0, "from": 1, "to": 9999,
         "why": "OCR картки"}]}), encoding="utf-8")
    got = OW.declare(decl)
    assert got["added"] == 1
    S._RUNS_CACHE = None
    # дзеркало нижче за власну теку DGS, хоч і новіше
    assert OW.hidden("mf-run") == {f"2328638_{i:04d}" for i in range(1, 5)}
    assert OW.hidden("dgs-run") == frozenset()


def test_deklaratsiia_bez_pidstavy_vidmovliaie(space: Path) -> None:
    decl = space / "decl.json"
    decl.write_text(json.dumps({"mirrors": [{"mf": "2328638", "dgs": "5610505"}]}),
                    encoding="utf-8")
    with pytest.raises(OW.OwnersError, match="9 цифр"):
        OW.declare(decl)
    assert not OW.reels_path().exists()


def test_pokryttia_rivnia_spravy_lyshe_deklaratsiieiu(space: Path) -> None:
    film = frames(space, "anrm_134/film-005783051", 4)
    _side(film, dgs="005783051", split_into=["ANRM/134/2/447"])
    _run(space, "f51", film, _names(4))
    # прийнятий із пулу прогін справи без `case_dir`, кадри `frame_NNNN`
    pool = space / "reports/htr/anrm_134_2_448"
    pool.mkdir(parents=True)
    (pool / "frame_0001.txt").write_text("x\n", encoding="utf-8")
    (pool / "_htr_meta.json").write_text(json.dumps({
        "case_key": "ANRM/134/2/448", "model": "pysar_cyr_v31.pt",
        "pages": {"frame_0001.jpg": {}}, "shared": {"from": "колега"}}), encoding="utf-8")
    _fresh()
    assert OW.hidden("f51") == frozenset()
    decl = space / "d.json"
    decl.write_text(json.dumps({"coverage": [{"dgs": "005783051", "from": 2, "to": 3,
                                              "key": "ANRM/134/2/448", "why": "map.json"}]}),
                    encoding="utf-8")
    OW.declare(decl)
    S._RUNS_CACHE = None
    assert OW.hidden("f51") == {"0002", "0003"}


def _coverage(space: Path, model: str, prefer: str = "") -> None:
    """Плівка f51 (Писар v31) на 4 кадри; кадри 2–3 декларацією покриває прогін
    із пулу ключа ANRM/134/2/448 голосом `model`."""
    film = frames(space, "anrm_134/film-005783051", 4)
    _side(film, dgs="005783051", split_into=["ANRM/134/2/447"])
    _run(space, "f51", film, _names(4))
    pool = space / "reports/htr/anrm_134_2_448"
    pool.mkdir(parents=True)
    (pool / "frame_0001.txt").write_text("x\n", encoding="utf-8")
    (pool / "_htr_meta.json").write_text(json.dumps({
        "case_key": "ANRM/134/2/448", "model": model,
        "pages": {"frame_0001.jpg": {}}, "shared": {"from": "колега"}}), encoding="utf-8")
    entry = {"dgs": "005783051", "from": 2, "to": 3, "key": "ANRM/134/2/448", "why": "map.json"}
    if prefer:
        entry["prefer"] = prefer
    decl = space / "d.json"
    decl.write_text(json.dumps({"coverage": [entry]}), encoding="utf-8")
    OW.declare(decl)
    _fresh()


@pytest.mark.parametrize(("model", "prefer", "hidden"), [
    ("pysar_cyr_v31.pt", "", {"0002", "0003"}),       # та сама лінія, рівна версія
    ("pysar_cyr_v32.pt", "", {"0002", "0003"}),       # новіша
    ("pysar_cyr_v19.pt", "", set()),                  # старіша — живуть обидва
    ("pysar_x18_v1.pt", "", set()),                   # інша лінія родини (R2)
    ("pysar_cyr.pt", "", set()),                      # версію не розібрано (R3)
    ("pysar_cyr_v19.pt", "reader", {"0002", "0003"}),  # явний вибір читача
    ("pysar_x18_v1.pt", "reader", {"0002", "0003"}),
    ("pysar_cyr_v31.pt", "film", set()),              # явний вибір плівки
])
def test_pokryttia_khovaie_lyshe_tiiu_zh_liniiu_ne_starshu(
        space: Path, model: str, prefer: str, hidden: set[str]) -> None:
    """Крок А (рецензія 2): декларація `coverage` не закріплює старіше читання
    справи над новішим читанням плівки — лише та сама лінія й не старша версія
    або явний `prefer`."""
    _coverage(space, model, prefer)
    assert OW.hidden("f51") == hidden


def test_pokryttia_prefer_lyshe_reader_abo_film(space: Path) -> None:
    decl = space / "d.json"
    decl.write_text(json.dumps({"coverage": [{
        "dgs": "005783051", "from": 2, "to": 3, "key": "ANRM/134/2/448", "why": "map.json",
        "prefer": "case"}]}), encoding="utf-8")
    with pytest.raises(OW.OwnersError, match="prefer «case» — лише «reader» або «film»"):
        OW.declare(decl)


def _pool_448(space: Path, model: str) -> None:
    pool = space / "reports/htr/anrm_134_2_448"
    pool.mkdir(parents=True)
    (pool / "frame_0001.txt").write_text("x\n", encoding="utf-8")
    (pool / "_htr_meta.json").write_text(json.dumps({
        "case_key": "ANRM/134/2/448", "model": model,
        "pages": {"frame_0001.jpg": {}}, "shared": {"from": "колега"}}), encoding="utf-8")


def _declare_448(space: Path, prefer: str) -> None:
    entry = {"dgs": "005783051", "from": 2, "to": 3, "key": "ANRM/134/2/448", "why": "map.json"}
    if prefer:
        entry["prefer"] = prefer
    decl = space / "d.json"
    decl.write_text(json.dumps({"coverage": [entry]}), encoding="utf-8")
    OW.declare(decl)
    _fresh()


def test_prefer_reader_khovaie_lyshe_rodyny_chytacha(space: Path) -> None:
    """`prefer: "reader"` ховає лише родини, які читач має: читач — лише Писар
    (старий v19), тож Писар плівки в проміжку схований, а Логофет і Дяк плівки
    живі (рецензія 3, X9 / проба P1)."""
    film = frames(space, "anrm_134/film-005783051", 4)
    _side(film, dgs="005783051", split_into=["ANRM/134/2/447"])
    _run(space, "f51", film, _names(4))
    _run(space, "f51-logofet_ro_v11", film, _names(4), model="pysar_cyr_v31.pt+logofet_ro_v11")
    _run(space, "f51-diak_v16", film, _names(4), model="pysar_cyr_v31.pt+diak_v16")
    _pool_448(space, "pysar_cyr_v19.pt")
    _declare_448(space, "reader")
    assert OW.hidden("f51") == {"0002", "0003"}
    assert OW.hidden("f51-logofet_ro_v11") == frozenset()
    assert OW.hidden("f51-diak_v16") == frozenset()


@pytest.mark.parametrize(("superseded", "karta"), [(False, False), (True, False), (True, True)])
def test_audyt_chytach_z_deklaratsii_ye_chytachem(space: Path, superseded: bool,
                                                  karta: bool) -> None:
    """Кадр, схований декларацією `coverage`, де читач має цю родину, — `odyn`
    (лічильник `odyn_decl`), а не `zhodnoho_tekst_ye`; родина, якої читач не
    має, лишається за плівкою (рецензія 3, п. 5). Шифра проміжку на тих самих
    кадрах веде до того самого читача — він не рахується вдруге (`karta`)."""
    film = frames(space, "anrm_134/film-005783051", 4)
    _side(film, dgs="005783051", repo="ANRM", split_into=["ANRM/134/2/447"])
    if karta:
        (film / "_cards").mkdir()
        (film / "_cards" / "map.json").write_text(json.dumps([
            {"spr": "134-2-448", "first": "0002.jpg", "last": "0003.jpg"}]), encoding="utf-8")
    _run(space, "f51", film, _names(4))
    _run(space, "f51-diak_v16", film, _names(4), model="pysar_cyr_v31.pt+diak_v16")
    if superseded:
        _supersede(space, "f51")
    _pool_448(space, "pysar_cyr_v31.pt")
    if karta:                                   # повне читання проміжку з пулу
        pool = space / "reports/htr/anrm_134_2_448"
        (pool / "frame_0002.txt").write_text("x\n", encoding="utf-8")
        meta = json.loads((pool / "_htr_meta.json").read_text(encoding="utf-8"))
        meta["pages"]["frame_0002.jpg"] = {}
        (pool / "_htr_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    _declare_448(space, "")
    d = OW.audit()
    # Писар 2–3 — читач декларації; Дяк 1–4 — плівка; Писар 1, 4 — плівка,
    # якщо не superseded
    assert d["side"]["odyn_decl"] == 2
    assert d["classes"]["odyn"] == (8 if not superseded else 6)
    assert d["classes"]["zhodnoho_tekst_ye"] == (0 if not superseded else 2)
    assert d["classes"]["dva_plius"] == 0


def test_audyt_deklaratsiia_ne_druhyi_chytach_kadru_spravy(space: Path) -> None:
    """Кадр у проміжку декларації, який заявляє сторінка справи, має одного
    читача — справу; декларація другим читачем його не рахує (рецензія 3, п. 5)."""
    film = frames(space, "anrm_134/film-005783051", 4)
    _side(film, dgs="005783051", split_into=["ANRM/134/2/448"])
    _run(space, "f51", film, _names(4))
    part = frames(space, "anrm_134/op2-spr-448", 0)
    _side(part, shifra="ANRM 134-2-448", dgs="005783051",
          split_from={"dir": str(film.relative_to(space)).replace("\\", "/"),
                      "first": "0003.jpg", "last": "0003.jpg"})
    _run(space, "p448", part, ["0003.jpg"], key="ANRM/134/2/448")
    _pool_448(space, "pysar_cyr_v31.pt")
    _declare_448(space, "")
    assert OW.hidden("f51") == {"0002", "0003"}
    d = OW.audit()
    assert d["classes"]["dva_plius"] == 0
    assert d["side"]["odyn_decl"] == 1 and d["side"]["odyn_sprava"] == 1


def test_deklaratsiia_ne_bere_holosu_teky_na_tsii_kotushtsi(space: Path) -> None:
    """Частина розкладки НА ЦІЙ котушці під задекларованим ключем, прочитана
    Дяком (заявляє лише кадр 4), не додає Дяка в голоси декларації: читач із
    пулу має лише Писаря, тож Дяк плівки в проміжку 2–3 живий (рецензія 3, P3)."""
    film = frames(space, "anrm_134/film-005783051", 4)
    _side(film, dgs="005783051", split_into=["ANRM/134/2/448"])
    _run(space, "f51", film, _names(4))
    _run(space, "f51-diak_v16", film, _names(4), model="pysar_cyr_v31.pt+diak_v16")
    part = frames(space, "anrm_134/op2-spr-448", 0)
    _side(part, shifra="ANRM 134-2-448", dgs="005783051",
          split_from={"dir": str(film.relative_to(space)).replace("\\", "/"),
                      "first": "0004.jpg", "last": "0004.jpg"})
    _run(space, "p448-diak", part, ["0004.jpg"], model="pysar_cyr_v31.pt+diak_v16",
         key="ANRM/134/2/448")
    _pool_448(space, "pysar_cyr_v19.pt")
    _declare_448(space, "reader")
    assert OW.hidden("f51") == {"0002", "0003"}
    assert OW.hidden("f51-diak_v16") == {"0004"}


def test_kartky_ne_zhyvut_u_chytanni_plivky(space: Path, plivka: Path) -> None:
    cards = plivka / "_cards"
    cards.mkdir()
    rows = [{"name": "0004.jpg", "ru": "END ОБ ITEM", "en": "END OF ITEM"},
            {"name": "0005.jpg", "ru": "СКАЗКА 9", "en": ""}]
    (cards / "_ocr.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n",
                                      encoding="utf-8")
    (cards / "map.json").write_text(json.dumps([
        {"spr": "-", "first": "0001.jpg", "last": "0001.jpg"},
        {"spr": "211-3-50", "first": "0002.jpg", "last": "0006.jpg"}]), encoding="utf-8")
    _fresh()
    # 0004 — картка за OCR, 0001 — крайовий шматок «-» ≤ EDGE_CARDS_MAX; 0005 — сторінка
    assert OW.hidden("film-005601612") == {"0001", "0004"}


def test_pereimenuvannia_prohonu_ne_mіniaie_vlasnyka(space: Path, plivka: Path) -> None:
    from nyshporka.htr import rename as RN

    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=["0001.jpg", "0002.jpg"])
    _fresh()
    before = OW.hidden("film-005601612")
    RN.rename("op3-spr-50", "op3-spr-50-new") if hasattr(RN, "rename") else \
        (space / "reports/htr/op3-spr-50").rename(space / "reports/htr/op3-spr-50-new")
    S._RUNS_CACHE = None
    assert OW.hidden("film-005601612") == before == {"0001", "0002"}


def test_odne_chytannia_plivky_z_kilkokh_novishe_i_vlasna_teka(space: Path) -> None:
    a = frames(space, "anrm_134/film-005773136", 3)
    _side(a, dgs="005773136")
    b = frames(space, "anrm_134/film-005773136_cat1835", 3)
    _side(b, dgs="005773136")
    _run(space, "own", a, _names(2), updated="2026-01-01")
    _run(space, "cat", b, _names(3), updated="2026-12-01")
    _fresh()
    # власна тека DGS перемагає новішу іншу теку; кадр, якого в ній нема, — за іншою
    assert OW.hidden("own") == frozenset()
    assert OW.hidden("cat") == {"0001", "0002"}


def test_spysok_prohoniv_plivka_i_zhyvi_storinky(space: Path, plivka: Path) -> None:
    _part(space, plivka, "50", "0001.jpg", "0006.jpg", read=_names(6))
    _fresh()
    rows = {r["name"]: r for r in S.list_cases()}
    # Писаря плівки забрала справа цілком — у живому переліку його немає
    assert "film-005601612" not in rows
    # Дяка — ні: рядок плівки з живими сторінками, ключа справи не несе
    row = rows["film-005601612-diak_v16"]
    assert row["plivka"] and row["pages_live"] == 6 and row["pages_done"] == 6
    assert S.run_key(row) == ""
    allr = {r["name"]: r for r in S.list_cases(all_runs=True)}
    assert allr["film-005601612"]["pages_live"] == 0


def test_bulk_i_poshtuchno_toi_samyi_shtamp(space: Path, plivka: Path) -> None:
    from nyshporka.search import decode as D

    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=["0001.jpg"])
    _fresh()
    names = ["film-005601612", "film-005601612-diak_v16", "op3-spr-50"]
    one = {n: D.stamp_of(n) for n in names}
    OW.forget()
    many = D.stamps_of(names)
    assert one == many
    assert "|o:" in one["film-005601612"] and "|o:" not in one["op3-spr-50"]


# ── стор і запасний індекс ───────────────────────────────────────────────────
def _store_rows(run: str) -> tuple[set[str], int]:
    """(основи сторінок прогону в сторі, рядків FTS-сиріт у всьому сторі)."""
    from nyshporka.search import store as ST

    conn = ST.connect(readonly=True)
    try:
        rid = conn.execute("select id from runs where run=?", (run,)).fetchone()
        stems: set[str] = set()
        if rid:
            stems = {str(r[0]) for r in conn.execute(
                "select stem from pages where run_id=?", (rid[0],))}
        alive = {int(r[0]) for r in conn.execute("select id from pages")}
        orphans = sum(1 for (rowid,) in conn.execute("select rowid from fts")
                      if (int(rowid) >> ST.LINE_BITS) not in alive)
    finally:
        conn.close()
    return stems, orphans


def _drop_claim(part: Path) -> None:
    """Зняти заяву частини — як після зняття розбивки. Без `dgs` теж: тека з
    шифрою на тій самій котушці забирала б кадри й так («досилка»)."""
    side = part / "_source.json"
    meta = json.loads(side.read_text(encoding="utf-8"))
    meta.pop("split_from", None)
    meta.pop("dgs", None)
    side.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")


def _set_claim(part: Path, film: Path, first: str, last: str) -> None:
    side = part / "_source.json"
    meta = json.loads(side.read_text(encoding="utf-8"))
    meta["split_from"] = {"dir": str(film.relative_to(film.parents[3])).replace("\\", "/"),
                          "first": first, "last": last}
    side.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")


def test_pidmnozhyna_bez_syrit_fts_pry_povtornykh_id(space: Path, plivka: Path) -> None:
    """Перехід «усі сторінки → підмножина → усі» переписує прогін цілим: жодного
    рядка FTS, що вказує на сторінку, якої вже немає, — і тоді, коли SQLite
    віддає новим сторінкам ті самі id."""
    from nyshporka.search import store as ST

    list(ST.ensure_all(["film-005601612"], force=True))
    full, orphans = _store_rows("film-005601612")
    assert full == {f"{i:04d}" for i in range(1, 7)} and orphans == 0

    part = _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=["0001.jpg", "0002.jpg"])
    _fresh()
    list(ST.ensure_all(["film-005601612", "op3-spr-50"]))
    sub = {"0003", "0004", "0005", "0006"}
    assert _store_rows("film-005601612") == (sub, 0)
    assert ST.is_fresh("film-005601612")

    # заяву знято — сторінки повертаються; поставлено знову — знову підмножина
    for _ in range(2):
        _drop_claim(part)
        _fresh()
        list(ST.ensure_all(["film-005601612"]))
        assert _store_rows("film-005601612") == (full, 0)
        _set_claim(part, plivka, "0001.jpg", "0003.jpg")
        _fresh()
        list(ST.ensure_all(["film-005601612"]))
        assert _store_rows("film-005601612") == (sub, 0)


def test_use_v_pidmnozhynu_ne_restamp(space: Path, plivka: Path) -> None:
    """Мета й текст прогону плівки ті самі, змінились лише власники: це зміна
    тексту в сторі. Скорочення «змінилась лише мета» тут не сміє спрацювати."""
    from nyshporka.search import store as ST

    list(ST.ensure_all(["film-005601612"], force=True))
    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=["0001.jpg", "0002.jpg"])
    _fresh()
    assert not ST.is_fresh("film-005601612")
    assert ST.restamp_meta_only(["film-005601612"]) == 0
    assert not ST.is_fresh("film-005601612")
    assert ST.stale_count(["film-005601612"]) == 1

    list(ST.ensure_all(["film-005601612"]))
    assert _store_rows("film-005601612")[0] == {"0003", "0004", "0005", "0006"}
    assert ST.stale_count(["film-005601612"]) == 0


def test_gzip_fallback_bachyt_lyshe_zhyvi(space: Path, plivka: Path) -> None:
    from nyshporka.search import decode as D

    assert {p for p, *_ in S._case_index("film-005601612")} == set(_names(6))
    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=["0001.jpg", "0002.jpg"])
    _fresh()
    pages = {p for p, *_ in S._case_index("film-005601612")}
    assert pages == {"0003.jpg", "0004.jpg", "0005.jpg", "0006.jpg"}
    # Дяка справа не прочитала — він живий цілим
    assert {p for p, *_ in S._case_index("film-005601612-diak_v16")} == set(_names(6))
    # індекс gzip — під штампом з відбитком власників: учорашній файл не підхопиться
    assert "|o:" in D.stamp_of("film-005601612")


def test_zastarilyi_superseded_khovaie_tsilym_do_sync(space: Path, plivka: Path) -> None:
    """Позначка `superseded` старих розкладок ховає прогін цілим, доки
    `owners --sync` її не зніме (до декларацій дзеркал — без воскресіння)."""
    meta_p = space / "reports/htr/film-005601612/_htr_meta.json"
    meta = json.loads(meta_p.read_text(encoding="utf-8"))
    meta["superseded"] = {"by": ["x"], "why": "теку розкладено на справи"}
    meta_p.write_text(json.dumps(meta), encoding="utf-8")
    _fresh()
    assert OW.hidden("film-005601612") == {f"{i:04d}" for i in range(1, 7)}
    assert "film-005601612" not in {r["name"] for r in S.list_cases()}

    meta.pop("superseded")
    meta_p.write_text(json.dumps(meta), encoding="utf-8")
    S._RUNS_CACHE = None
    S._META_MEMO.clear()
    assert OW.hidden("film-005601612") == frozenset()


def test_vidbytok_pravyl_ne_zminyvsia() -> None:
    """🔴 Облік власників не чіпає правил розбору: відбиток той самий, що на
    main до нього (2f8dce24), — інакше `rules_stale` погнав би перебудову
    всього стору."""
    from nyshporka.search import store as ST

    assert ST.rules_hash() == "v4:23ca8fdb53b8f4f3"


# ── споживачі: плівка — не справа ────────────────────────────────────────────
def test_seriia_bachyt_kadry_poza_spravamy_ale_ne_pid_chuzhym_kliuchem(
        space: Path, plivka: Path) -> None:
    """Серія `--case` бачить сторінки плівки, яких не забрала жодна справа, —
    але ніколи під ключем справи, навіть коли мета плівки несе чужий ключ."""
    meta_p = space / "reports/htr/film-005601612/_htr_meta.json"
    meta = json.loads(meta_p.read_text(encoding="utf-8"))
    meta["case_key"] = "ANRM/211/3/50"        # стара мета: ключ першої справи
    meta_p.write_text(json.dumps(meta), encoding="utf-8")
    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=["0001.jpg", "0002.jpg"])
    _fresh()

    series = S.runs_for_scope("ANRM 211-3")
    names = {r["name"] for r in series["rows"]}
    assert "film-005601612" in names and "op3-spr-50" in names
    film = next(r for r in series["rows"] if r["name"] == "film-005601612")
    assert film["plivka"] and film["pages_live"] == 4
    assert S.run_key(film) == "" and S.proven_key(film) == ""
    assert series["keys"] == ["ANRM/211/3/50"]

    case = S.runs_for_scope("ANRM/211/3/50")
    assert {r["name"] for r in case["rows"]} == {"op3-spr-50"}


def test_viddacha_i_zbirka_ne_berut_plivku_za_spravu(space: Path, plivka: Path) -> None:
    from nyshporka.share import publish as PB

    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=["0001.jpg", "0002.jpg"])
    _fresh()
    with pytest.raises(PB.PublishError, match="плівки, не справа"):
        PB.resolve_runs("film-005601612")
    assert "film-005601612" in OW.film_runs()

    from nyshporka.cases import collect as CL

    names = {n for n, _m in CL._iter_htr_runs()}
    assert "op3-spr-50" in names and "film-005601612" not in names


def test_zahlushka_staroi_versii_promakh_keshu(space: Path, plivka: Path) -> None:
    """Заглушка `{"name", "superseded"}` старої версії (без `case_dir`) — промах
    кешу: рядок перечитується повним. Схема лишається 8, тож стара й нова версії
    не перебудовують кеш одна одній."""
    S.list_cases()
    p = S._runs_cache_path()
    data = json.loads(p.read_text(encoding="utf-8"))
    assert data["row_schema"] == S.ROW_SCHEMA == 8
    ent = data["entries"]["film-005601612"]
    ent["row"] = {"name": "film-005601612", "superseded": True}   # штамп і lib — справжні
    p.write_text(json.dumps(data), encoding="utf-8")
    S._RUNS_CACHE = None
    rows = {r["name"]: r for r in S.list_cases()}
    assert rows["film-005601612"]["pages_done"] == 6
    row = json.loads(p.read_text(encoding="utf-8"))["entries"]["film-005601612"]["row"]
    assert row["case_dir"] and row["superseded"] is False


def test_runs_cache_tmp_prybyraie_staryi_chuzhyi(space: Path, plivka: Path,
                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    S.list_cases()
    p = S._runs_cache_path()
    old = p.with_name("runs_cache.4242.tmp")
    young = p.with_name("runs_cache.4343.tmp")
    other = p.with_name("runs_cache_x.4242.tmp")
    for f in (old, young, other):
        f.write_text("{", encoding="utf-8")
    past = time.time() - S.RUNS_CACHE_TMP_MAX_AGE - 60
    os.utime(old, (past, past))
    os.utime(other, (past, past))
    S._runs_cache_write({}, "")
    assert not old.exists() and young.exists() and other.exists()
    # свій недописаний — прибирається при помилці запису
    mine = p.with_suffix(f".{os.getpid()}.tmp")

    def boom(self: Path, target: Any) -> None:
        raise OSError("диск зайнятий")

    monkeypatch.setattr(Path, "replace", boom)
    S._runs_cache_write({}, "")
    assert not mine.exists()


# ── операція ─────────────────────────────────────────────────────────────────
def test_audyt_klasy_i_sprava_sprava(space: Path, plivka: Path) -> None:
    from nyshporka import ops as O

    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=["0001.jpg", "0002.jpg"])
    # досилка тієї самої котушки з шифрою, яка читала 0002 і 0003
    extra = frames(space, "anrm_211/film-005601612_d51", 0)
    for n in ("0002.jpg", "0003.jpg"):
        (extra / n).write_bytes(b"x")
    _side(extra, dgs="005601612", shifra="ANRM 211-3-51")
    _run(space, "film-005601612_d51", extra, ["0002.jpg", "0003.jpg"], key="ANRM/211/3/51")
    _fresh()

    env = O.call("cases.owners", {"audit": True})
    assert env.ok, env.error
    d = env.data
    c = d["classes"]
    # Писар: 0001 справа · 0002 дві справи · 0003 досилка · 0004–0006 плівка
    # Дяк: 0001–0006 лише плівка (справи Дяка не читали)
    assert c["sprava_sprava"] == 1 and d["sprava_sprava_pairs"] == 1
    assert c["odyn"] == 5 + 6 and d["riven_spravy"] == 0
    assert d["side"]["odyn_sprava"] == 2
    assert c["dva_plius"] == 0 and c["zhodnoho_tekst_ye"] == 0
    pair = d["sprava_sprava"][0]
    assert pair["pages"] == 1 and len(pair["dirs"]) == 2
    assert set(pair["runs"]) == {"op3-spr-50", "film-005601612_d51"}
    assert d["store_mismatch"] == 0 or not d["store"]
    # червоний рядок `cases build` бачить пару з цього аудиту
    assert OW.health()["sprava_sprava_pairs"] == 1


@pytest.mark.parametrize("own_dgs", [True, False])
def test_chastyna_zvedena_v_bilshu_spravu_ne_dubliuie(space: Path, plivka: Path,
                                                      own_dgs: bool) -> None:
    # Рецензія 07.12 (B2): частину розкладки звели в більшу справу цілою —
    # дубль op3-spr-50 + op3-spr-530 на тих самих кадрах. Частина без власного
    # DGS (own_dgs=False): заява склейки йде крізь її split_from до плівки.
    p50 = _part(space, plivka, "50", "0001.jpg", "0003.jpg",
                read=["0001.jpg", "0002.jpg", "0003.jpg"], own_dgs=own_dgs)
    _part(space, plivka, "50", "0001.jpg", "0003.jpg",
          read=["0001.jpg", "0002.jpg", "0003.jpg"], model="pysar_cyr_v31.pt+diak_v16",
          own_dgs=own_dgs)
    dest = frames(space, "anrm_211/op3-spr-530", 0)
    joined = [f"{i:04d}_s50_{i:04d}.jpg" for i in (1, 2, 3)]
    for n in joined:
        (dest / n).write_bytes(b"x")
    _side(dest, shifra="ANRM 211-3-530",
          join_from=[{"dir": "data/raw/anrm_211/op3-spr-50", "film": "s50",
                      "first": "0001.jpg", "last": "0003.jpg"}])
    _run(space, "op3-spr-530", dest, joined[:2], key="ANRM/211/3/530")
    side = json.loads((p50 / "_source.json").read_text(encoding="utf-8"))
    side["joined_into"] = "ANRM/211/3/530"
    (p50 / "_source.json").write_text(json.dumps(side), encoding="utf-8")
    _fresh()

    # Писаря частини забрала склейка там, де несе кадр (0001–0002); 0003 — живе
    assert OW.hidden("op3-spr-50") == {"0001", "0002"}
    # Дяка склейка не несе — живий цілим (D9)
    assert OW.hidden("op3-spr-50-diak_v16") == frozenset()
    # плівка схована на всіх трьох: їх несе частина чи склейка
    assert OW.hidden("film-005601612") == {"0001", "0002", "0003"}
    assert OW.hidden("film-005601612-diak_v16") == {"0001", "0002", "0003"}
    # частина лишається справою: не `plivka`, ключ свій
    rows = {r["name"]: r for r in S.list_cases()}
    assert not rows["op3-spr-50"].get("plivka") and rows["op3-spr-50"]["pages_live"] == 1
    assert S.run_key(rows["op3-spr-50"]) == "ANRM/211/3/50"
    assert "op3-spr-50" in OW.touched_runs(dest)
    from nyshporka.search import store as ST

    list(ST.ensure_all([r["name"] for r in S.list_cases()]))
    assert _store_rows("op3-spr-50") == ({"0003"}, 0)


def test_chastyna_joined_into_a_skleika_vziala_kadry_z_plivky(space: Path,
                                                             plivka: Path) -> None:
    # Живий `anrm_3/op1-spr-295`: частина має `joined_into` K, а склейка під тим
    # самим ключем узяла ті самі кадри просто з плівки — `join_from` на частину
    # не вказує. Частина ховається там, де склейка несе кадр.
    _part(space, plivka, "295", "0001.jpg", "0003.jpg",
          read=["0001.jpg", "0002.jpg", "0003.jpg"])
    p = space / "data/raw/anrm_211/op3-spr-295"
    side = json.loads((p / "_source.json").read_text(encoding="utf-8"))
    side["joined_into"] = "ANRM/211/3/295"
    (p / "_source.json").write_text(json.dumps(side), encoding="utf-8")
    dest = frames(space, "anrm_211/op3-spr-295-joined", 0)
    joined = [f"{i:04d}_005601612_{i:04d}.jpg" for i in (1, 2, 3)]
    for n in joined:
        (dest / n).write_bytes(b"x")
    _side(dest, shifra="ANRM 211-3-295",
          join_from=[{"dir": "data/raw/anrm_211/film-005601612", "film": "005601612",
                      "first": "0001.jpg", "last": "0003.jpg"}])
    _run(space, "op3-spr-295-joined", dest, joined[:2], key="ANRM/211/3/295")
    _fresh()

    assert OW.hidden("op3-spr-295") == {"0001", "0002"}
    assert OW.hidden("op3-spr-295-joined") is None
    assert OW.hidden("film-005601612") == {"0001", "0002", "0003"}


def test_stara_skleika_bez_join_from_bere_kadry_svoiei_plivky(space: Path,
                                                             plivka: Path) -> None:
    """Аудит 08.12: склейка до 0.37.x (ANRM 205-1-4422 — 007785400 к.884–1007 +
    007785403 к.5–303) лишила лише журнал `_join.json`, а паспорт — з DGS першої
    плівки й без `join_from`. Хвіст `0004_005601613_0001` лягав на кадр 1 ПЕРШОЇ
    плівки: хибна пара з частиною op3-spr-50 і сховане чуже читання плівки."""
    _part(space, plivka, "50", "0001.jpg", "0002.jpg", read=["0001.jpg", "0002.jpg"])
    other = frames(space, "anrm_211/film-005601613", 3)
    _side(other, dgs="005601613", shifra="ANRM 211-3-film005601613",
          joined_parts=[{"key": "ANRM/211/3/77"}])
    _run(space, "film-005601613", other, _names(3))
    dest = frames(space, "anrm_211/op3-spr-77", 0)
    joined = ["0001_005601612_0004.jpg", "0002_005601612_0005.jpg",
              "0003_005601612_0006.jpg", "0004_005601613_0001.jpg", "0005_005601613_0002.jpg"]
    _side(dest, dgs="005601612", shifra="ANRM 211-3-77")       # без join_from
    (dest / "_join.json").write_text(json.dumps({"frames": 5, "pieces": [
        {"src": "data\\raw\\anrm_211\\film-005601612", "first": "0004.jpg",
         "last": "0006.jpg", "label": "005601612"},
        {"src": "data\\raw\\anrm_211\\film-005601613", "first": "0001.jpg",
         "last": "0002.jpg", "label": "005601613"}]}), encoding="utf-8")
    _run(space, "op3-spr-77", dest, joined, key="ANRM/211/3/77")
    _fresh()

    idx = OW.index()
    rec = idx.folders[OW.folder_of(str(dest), idx)]
    assert rec["kind"] == OW.KIND_CASE
    assert OW.claim_of(idx, OW.folder_of(str(dest), idx), joined[3]) == ("DGS:005601613", 1)
    # частина 50 і склейка — на різних кадрах: пари «справа + справа» немає
    assert OW.hidden("film-005601612") == {"0001", "0002", "0004", "0005", "0006"}
    assert OW.hidden("film-005601613") == {"0001", "0002"}
    from nyshporka import ops as O

    env = O.call("cases.owners", {"audit": True})
    assert env.ok, env.error
    assert env.data["classes"]["sprava_sprava"] == 0


def test_shyfra_zahlushka_tsiloi_plivky_tse_plivka(space: Path, plivka: Path) -> None:
    """Аудит 08.12: тека цілої плівки з шифрою-заглушкою (`…-film005601999`)
    жила досилкою поруч зі справами, розкладеними з іншої теки тієї самої
    котушки, — пара «справа + справа» замість читання плівки під справами."""
    _part(space, plivka, "50", "0001.jpg", "0002.jpg", read=["0001.jpg", "0002.jpg"])
    whole = frames(space, "bess_early/anrm_211/film-005601612", 6)
    _side(whole, dgs="005601612", shifra="ANRM 211-3-film005601612")
    _run(space, "be-film-005601612", whole, _names(6), model="pysar_cyr_v29.pt")
    # шифра-заглушка без сусідів на котушці — живе цілим, як і була
    lone = frames(space, "bess_early/anrm_211/film-005601699", 3)
    _side(lone, dgs="005601699", shifra="ANRM 211-3-film005601699")
    _run(space, "be-film-005601699", lone, _names(3))
    _fresh()

    idx = OW.index()
    assert idx.folders[OW.folder_of(str(whole), idx)]["kind"] == OW.KIND_FILM
    assert idx.folders[OW.folder_of(str(lone), idx)]["kind"] == ""
    assert OW.hidden("be-film-005601612") >= {"0001", "0002"}
    assert OW.hidden("be-film-005601699") is None
    from nyshporka import ops as O

    env = O.call("cases.owners", {"audit": True})
    assert env.ok, env.error
    assert env.data["classes"]["sprava_sprava"] == 0


def _dosylka(space: Path, spr: str, names: list[str], *, model: str = "pysar_cyr_v31.pt",
             run: str = "") -> Path:
    """Досилка котушки 005601612 з шифрою справи `spr` (тека поза розкладкою)."""
    d = frames(space, f"sektor/fuz-{spr}-{run or 'a'}", 0)
    for n in names:
        (d / n).write_bytes(b"x")
    _side(d, dgs="005601612", shifra=f"ANRM 211-3-{spr}")
    _run(space, run or f"sektor-{spr}", d, names, model=model, key=f"ANRM/211/3/{spr}")
    return d


def test_dvi_teky_odniiei_spravy_lyshaie_odne_chytannia(space: Path, plivka: Path) -> None:
    """Аудит 08.12: вирізка обходу (`sektor_fuz1831`) і частина розкладки тієї
    самої справи читають ті самі кадри тією самою лінією — у пошуку один текст.
    Рівні версії: лишається частина (заява), досилка поступається там, де
    частина не бідніша; кадр, якого частина не читала, живе в досилці."""
    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=["0001.jpg", "0002.jpg"])
    _dosylka(space, "50", ["0002.jpg", "0003.jpg"])
    _fresh()
    assert OW.hidden("sektor-50") == {"0002"}
    assert OW.hidden("op3-spr-50") == frozenset()
    from nyshporka import ops as O

    env = O.call("cases.owners", {"audit": True})
    assert env.ok, env.error
    assert env.data["classes"]["sprava_sprava"] == 0


def test_dvi_teky_odniiei_spravy_novisha_versiia_peremahaie(space: Path,
                                                           plivka: Path) -> None:
    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=["0001.jpg", "0002.jpg"])
    _dosylka(space, "50", ["0002.jpg"], model="pysar_cyr_v32.pt")
    for run in ("op3-spr-50", "sektor-50"):
        (space / f"reports/htr/{run}/0002.txt").write_text("Іоаннъ Петровъ", encoding="utf-8")
    _fresh()
    assert OW.hidden("op3-spr-50") == {"0002"}
    assert OW.hidden("sektor-50") == frozenset()


def test_dvi_teky_odniiei_spravy_zakhyst_i_bidnisha(space: Path, plivka: Path) -> None:
    """Не ховається: сторінка з записом сховища сторінок; сторінка, яку
    переможець покриває біднішим текстом; інша лінія моделі (голос)."""
    _part(space, plivka, "50", "0001.jpg", "0004.jpg",
          read=["0001.jpg", "0002.jpg", "0003.jpg"])
    _dosylka(space, "50", ["0002.jpg", "0003.jpg", "0004.jpg"])
    _dosylka(space, "50", ["0001.jpg"], model="pysar_cyr_v31.pt+diak_v16", run="sektor-50-diak_v16")
    # 0002 — запис сховища сторінок справи; 0003 частини — бідна
    pf = OW._pagestore_file("ANRM/211/3/50")
    pf.parent.mkdir(parents=True, exist_ok=True)
    pf.write_text(json.dumps({"key": "ANRM/211/3/50", "pages": {"0002.jpg": {}}}),
                  encoding="utf-8")
    (space / "reports/htr/sektor-50/0003.txt").write_text(
        "Іоаннъ Петровъ сынъ Василія крестьянина села Фузовки", encoding="utf-8")
    _fresh()
    assert OW.hidden("sektor-50") == frozenset()
    assert OW.hidden("sektor-50-diak_v16") == frozenset()


def test_rizni_spravy_na_odnomu_kadri_ne_khovaiutsia(space: Path, plivka: Path) -> None:
    """Різні ключі на тому самому кадрі — спір, чия сторінка: не ховається,
    лишається парою «справа + справа» аудиту."""
    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=["0001.jpg", "0002.jpg"])
    _dosylka(space, "51", ["0002.jpg"])
    _fresh()
    assert OW.hidden("sektor-51") is None
    assert OW.hidden("op3-spr-50") is None


def test_zaiava_kadru_lyshe_storinka_z_tekstom(space: Path, plivka: Path) -> None:
    """Рецензія 2, N3: прогін справи, що впав на сторінці, лишає її в меті без
    тексту — така сторінка не ховає непорожню сторінку плівки."""
    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=["0001.jpg", "0002.jpg", "0003.jpg"])
    run = space / "reports" / "htr" / "op3-spr-50"
    (run / "0002.txt").unlink()                            # тексту немає
    (run / "0003.txt").write_text("", encoding="utf-8")    # текст порожній
    _fresh()
    assert OW.hidden("film-005601612") == {"0001"}
    assert OW.hidden("film-005601612-diak_v16") == frozenset()


def test_drop_run_vidmovliaie(space: Path, plivka: Path) -> None:
    from nyshporka import ops as O

    _part(space, plivka, "50", "0001.jpg", "0006.jpg", read=_names(6))
    _fresh()
    # Дяк плівки живий цілим — справа Дяка не читала
    env = O.call("cases.owners", {"drop_run": "film-005601612-diak_v16"})
    assert not env.ok and "живих сторінок 6" in env.error
    # прогін справи так не знімається
    env = O.call("cases.owners", {"drop_run": "op3-spr-50"})
    assert not env.ok and "не читання плівки" in env.error
    # Писар плівки — усе несе справа: проба нічого не чіпає
    env = O.call("cases.owners", {"drop_run": "film-005601612", "dry_run": True})
    assert env.ok and env.data["dry_run"] and env.data["pages"] == 6
    assert (space / "reports/htr/film-005601612").is_dir()
    assert "не поверне" in env.data["warning"]


def test_drop_run_bez_chytannia_spravy_vidmovliaie(space: Path, plivka: Path) -> None:
    """Сторінка схована, бо її краще читає ІНША тека плівки, — це не читання
    справи: прибрати прогін не можна."""
    from nyshporka import ops as O

    other = frames(space, "anrm_211/005601612", 6)        # теж власна тека DGS, новіша
    _side(other, dgs="005601612")
    _run(space, "own-dgs", other, _names(6), updated="2026-12-06")
    _fresh()
    assert OW.live_pages("film-005601612") == frozenset()
    env = O.call("cases.owners", {"drop_run": "film-005601612"})
    assert not env.ok and "не мають читання справи" in env.error


@pytest.mark.parametrize(("model", "want"), [
    ("pysar_cyr_v31.pt", ("pysar_cyr", 31)),
    ("pysar_cyr_v31.pt+diak_v16", ("diak", 16)),
    ("diak_cyr_v6.safetensors", ("diak", 6)),
    ("skryba_f792_v6.mlmodel", ("skryba_f792", 6)),
    ("skryba_pp_v3.safetensors", ("skryba_pp", 3)),
    ("pysar_x18_v1.pt", ("pysar_x18", 1)),
    ("logofet_ro_v2.safetensors", ("logofet_ro", 2)),
    ("models/regent_v6.safetensors", ("regent", 6)),
    ("pysar_cyr.pt", ("pysar_cyr", None)),
    ("", ("?", None)),
])
def test_linia_i_versiia_holosu(model: str, want: tuple[str, int | None]) -> None:
    from nyshporka.cases import owners

    assert owners.voice_of(model) == want


def test_ne_starshyi_lyshe_v_mezhakh_linii() -> None:
    from nyshporka.cases import owners as OW

    assert OW.not_older(("pysar_cyr", 31), ("pysar_cyr", 31))         # рівна — не старший
    assert OW.not_older(("pysar_cyr", 32), ("pysar_cyr", 31))
    assert not OW.not_older(("pysar_cyr", 19), ("pysar_cyr", 31))
    assert not OW.not_older(("skryba_f792", 6), ("skryba_pp", 3))     # різні лінії
    assert not OW.not_older(("skryba_pp", 3), ("skryba_f792", 6))
    assert not OW.not_older(("pysar_cyr", None), ("pysar_cyr", 31))   # версію не розібрано
    assert not OW.not_older(("pysar_cyr", 31), ("pysar_cyr", None))


@pytest.mark.parametrize(("model", "ok"), [
    ("pysar_cyr_v19.pt", False),     # старіше читання справи проти новішого плівки
    ("pysar_x18_v1.pt", False),      # інша лінія тієї самої родини
    ("pysar_cyr.pt", False),         # версію не розібрано
    ("pysar_cyr_v31.pt", True),      # та сама версія
    ("pysar_cyr_v32.pt", True),      # новіша
])
def test_drop_run_lyshe_nad_tiieiu_zh_liniieiu_ne_starshoiu(space: Path, plivka: Path,
                                                             model: str, ok: bool) -> None:
    """Рецензія 2, N2: `--drop-run` стер би єдину копію новішого читання плівки,
    бо прогін справи старішого Писаря (чи іншої лінії) ховає її цілим."""
    from nyshporka import ops as O

    _part(space, plivka, "50", "0001.jpg", "0006.jpg", read=_names(6), model=model)
    _fresh()
    assert OW.hidden("film-005601612") == {f"{i:04d}" for i in range(1, 7)}
    env = O.call("cases.owners", {"drop_run": "film-005601612", "dry_run": True})
    if ok:
        assert env.ok and env.data["pages"] == 6, env.error
    else:
        assert not env.ok
        assert "6 сторінок «film-005601612» не мають читання справи з непорожнім текстом" \
            in env.error


def test_drop_run_porozhnia_storinka_spravy_ne_dokaz(space: Path, plivka: Path) -> None:
    from nyshporka import ops as O

    _part(space, plivka, "50", "0001.jpg", "0006.jpg", read=_names(6))
    (space / "reports/htr/op3-spr-50/0003.txt").write_text("", encoding="utf-8")
    _fresh()
    env = O.call("cases.owners", {"drop_run": "film-005601612", "dry_run": True})
    # порожня сторінка справи кадру не заявляє (N3): сторінка плівки жива
    assert not env.ok and "живих сторінок 1" in env.error and "«0003»" in env.error


def test_drop_run_deklaratsiia_pokryttia_ne_dokaz(space: Path) -> None:
    """Покриття з декларації `coverage` ховає плівку, але зняти її не дає:
    без зсуву кадрів не доведено, що читач має текст саме цих кадрів."""
    from nyshporka import ops as O

    film = frames(space, "anrm_134/film-005783051", 4)
    _side(film, dgs="005783051", split_into=["ANRM/134/2/447"])
    _run(space, "f51", film, _names(4))
    pool = space / "reports/htr/anrm_134_2_448"
    pool.mkdir(parents=True)
    for i in range(1, 5):
        (pool / f"frame_{i:04d}.txt").write_text("x\n", encoding="utf-8")
    (pool / "_htr_meta.json").write_text(json.dumps({
        "case_key": "ANRM/134/2/448", "model": "pysar_cyr_v31.pt",
        "pages": {f"frame_{i:04d}.jpg": {} for i in range(1, 5)},
        "shared": {"from": "колега"}}), encoding="utf-8")
    decl = space / "d.json"
    decl.write_text(json.dumps({"coverage": [{"dgs": "005783051", "from": 1, "to": 4,
                                              "key": "ANRM/134/2/448", "why": "map.json"}]}),
                    encoding="utf-8")
    OW.declare(decl)
    _fresh()
    assert OW.hidden("f51") == {f"{i:04d}" for i in range(1, 5)}
    env = O.call("cases.owners", {"drop_run": "f51", "dry_run": True})
    assert not env.ok and "Декларація покриття без зсуву доказом не є" in env.error


def test_sync_zdiimaie_superseded_i_perepysuie(space: Path, plivka: Path) -> None:
    from nyshporka import ops as O
    from nyshporka.search import store as ST

    list(ST.ensure_all(["film-005601612"], force=True))
    meta_p = space / "reports/htr/film-005601612/_htr_meta.json"
    meta = json.loads(meta_p.read_text(encoding="utf-8"))
    meta["superseded"] = {"by": ["x"]}
    meta_p.write_text(json.dumps(meta), encoding="utf-8")
    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=["0001.jpg", "0002.jpg"])
    _fresh()

    env = O.call("cases.owners", {"sync": True})
    assert not env.ok and "--all" in env.error
    assert O.call("cases.owners", {"audit": True}).ok
    assert OW.health()["audit"] == "fresh"
    env = O.call("cases.owners", {"sync": True, "all": True, "dry_run": True})
    assert env.ok and env.data["superseded_stripped"] == 1
    assert "superseded" in json.loads(meta_p.read_text(encoding="utf-8"))

    env = O.call("cases.owners", {"sync": True, "all": True})
    assert env.ok, env.error
    assert "superseded" not in json.loads(meta_p.read_text(encoding="utf-8"))
    assert _store_rows("film-005601612") == ({"0003", "0004", "0005", "0006"}, 0)
    # аудит, знятий до --sync, про інший стан: cases build має сказати «застарів»,
    # а не друкувати його класи (репетиція оновлення 0.52 → 0.53, 09.12)
    OW.forget()
    assert OW.health()["audit"] == "stale"
    assert O.call("cases.owners", {"audit": True}).data["store_mismatch"] == 0
    assert OW.health()["audit"] == "fresh"


def _supersede(space: Path, run: str) -> Path:
    p = space / "reports/htr" / run / "_htr_meta.json"
    meta = json.loads(p.read_text(encoding="utf-8"))
    meta["superseded"] = {"by": ["x"]}
    p.write_text(json.dumps(meta), encoding="utf-8")
    return p


@pytest.mark.parametrize("how", ["typovo", "deklaratsiia", "prapor", "zhyva"])
def test_sync_propuskaie_kotushku_z_chytachem_za_shyfroiu_promizhku(space: Path,
                                                                    how: str) -> None:
    """Захист `--sync` (рецензія 2, п. 5): шифра проміжку веде до читання справи
    з пулу, а декларації `coverage` немає — зняття `superseded` дало б дубль.
    Типово котушку пропущено й названо з числом кадрів; декларація чи прапор —
    знімається."""
    from nyshporka import ops as O

    film = frames(space, "anrm_211/film-005601700", 4)
    _side(film, dgs="005601700", shifra="ANRM 211-3-film005601700", repo="ANRM",
          split_into=["ANRM/211/3/62"])
    (film / "_cards").mkdir()
    (film / "_cards" / "map.json").write_text(json.dumps([
        {"spr": "211-3-60", "first": "0001.jpg", "last": "0003.jpg"},
        {"spr": "-", "first": "0004.jpg", "last": "0004.jpg"}]), encoding="utf-8")
    _run(space, "film-005601700", film, _names(4))
    # «zhyva»: прогін плівки без старої позначки — `--sync` нічого не знімає,
    # котушку не названо
    meta_p = (space / "reports/htr/film-005601700/_htr_meta.json" if how == "zhyva"
              else _supersede(space, "film-005601700"))
    _pool_run(space, "anrm_211_3_60", "ANRM/211/3/60", 2)        # будь-якої повноти
    if how == "deklaratsiia":
        decl = space / "d.json"
        decl.write_text(json.dumps({"coverage": [{
            "dgs": "005601700", "from": 1, "to": 3, "key": "ANRM/211/3/60",
            "why": "текст збігся"}]}), encoding="utf-8")
        OW.declare(decl)
    _fresh()
    args = {"sync": True, "all": True, **({"with_gap_readers": True} if how == "prapor" else {})}
    env = O.call("cases.owners", {**args, "dry_run": True})
    assert env.ok, env.error
    if how == "typovo":
        assert env.data["held_gap"] == [{"reel": "DGS:005601700", "key": "ANRM/211/3/60",
                                         "frames": 3, "readers": ["anrm_211_3_60"]}]
        assert env.data["held_gap_frames"] == 3
        assert env.data["superseded_stripped"] == 0
        assert any(w.code == "held_gap" and "3 кадрів" in w.text for w in env.warnings)
    else:
        assert env.data["held_gap"] == []
        assert env.data["superseded_stripped"] == (0 if how == "zhyva" else 1)
    env = O.call("cases.owners", args)
    assert env.ok, env.error
    assert ("superseded" in json.loads(meta_p.read_text(encoding="utf-8"))) == (how == "typovo")
    if how == "typovo":                      # утриманий прогін не переписано в стор
        assert env.data["film_runs"] == 0


def test_sync_json_povnyi_perelik_vyvid_desiat(space: Path) -> None:
    """`--sync --dry-run --json` віддає ПОВНИЙ перелік прогонів, з яких знімається
    позначка (`stripped`), і утриманих із причиною (`held`); звичайний вивід —
    10 прикладів і «ще N» (рецензія 3, п. 6)."""
    from typer.testing import CliRunner

    from nyshporka.cli import app

    for i in range(11):
        dgs = f"0056017{i:02d}"
        film = frames(space, f"anrm_211/film-{dgs}", 2)
        _side(film, dgs=dgs, repo="ANRM", split_into=[f"ANRM/211/3/{200 + i}"])
        _run(space, f"film-{dgs}", film, _names(2))
        _supersede(space, f"film-{dgs}")
        dgs = f"0056018{i:02d}"
        film = frames(space, f"anrm_211/film-{dgs}", 2)
        _side(film, dgs=dgs, repo="ANRM", split_into=[f"ANRM/211/3/{300 + i}"])
        (film / "_cards").mkdir()
        (film / "_cards" / "map.json").write_text(json.dumps([
            {"spr": f"211-3-{100 + i}", "first": "0001.jpg", "last": "0002.jpg"}]),
            encoding="utf-8")
        _run(space, f"film-{dgs}", film, _names(2))
        _supersede(space, f"film-{dgs}")
        _pool_run(space, f"anrm_211_3_{100 + i}", f"ANRM/211/3/{100 + i}", 2)
    _fresh()
    args = ["cases", "owners", "--sync", "--all", "--dry-run"]
    out = CliRunner().invoke(app, [*args, "--json"])
    assert out.exit_code == 0, out.output
    d = json.loads(out.output)["data"]
    assert d["stripped"] == [f"film-0056017{i:02d}" for i in range(11)]
    assert d["examples"] == d["stripped"][:10]
    assert sorted(h["run"] for h in d["held"]) == [f"film-0056018{i:02d}" for i in range(11)]
    assert {h["reason"] for h in d["held"]} == {"held_gap"}
    assert d["held"][0]["reels"] == ["DGS:005601800"]
    assert len(d["held_gap"]) == 11
    out = CliRunner().invoke(app, args)
    assert out.exit_code == 0, out.output
    text = " ".join(out.output.split())
    assert "film-005601709 … ще 1" in text and "film-005601710" not in text
    assert text.count("ANRM/211/3/1") == 10 and "ще утримано 1" in text


def test_sync_exclude_reel(space: Path) -> None:
    """`--exclude-reel` (можна повторювати): котушку не чіпає зовсім — ні
    зняття позначки, ні переписування; невідома котушка — відмова (рецензія 3,
    п. 7; 005782902 до рішення D8)."""
    from typer.testing import CliRunner

    from nyshporka import ops as O
    from nyshporka.cli import app

    metas = {}
    for dgs in ("005782902", "005782903", "005601700"):
        film = frames(space, f"anrm_134/film-{dgs}", 2)
        _side(film, dgs=dgs, split_into=[f"ANRM/134/2/{dgs[-3:]}"])
        _run(space, f"film-{dgs}", film, _names(2))
        metas[dgs] = _supersede(space, f"film-{dgs}")
    # дзеркало MF тієї самої котушки 005782902: його прогін стоїть і на ній
    mf = space / "data/raw/anrm_134/fsfilm_2328638"
    mf.mkdir(parents=True)
    for i in range(1, 3):
        (mf / f"2328638_{i:04d}.jpg").write_bytes(b"x")
    _side(mf, film="2328638")
    _run(space, "mf-run", mf, [f"2328638_{i:04d}.jpg" for i in range(1, 3)])
    metas["mf"] = _supersede(space, "mf-run")
    decl = space / "decl.json"
    decl.write_text(json.dumps({"mirrors": [
        {"mf": "2328638", "dgs": "005782902", "offset": 0, "from": 1, "to": 9999,
         "why": "OCR картки"}]}), encoding="utf-8")
    OW.declare(decl)
    _fresh()
    env = O.call("cases.owners", {"sync": True, "all": True, "dry_run": True,
                                  "exclude_reels": ["404040404"]})
    assert not env.ok and "--exclude-reel «404040404»" in env.error
    out = CliRunner().invoke(app, ["cases", "owners", "--sync", "--all", "--json",
                                   "--exclude-reel", "005782902", "--exclude-reel", "DGS:005782903"])
    assert out.exit_code == 0, out.output
    d = json.loads(out.output)["data"]
    assert d["excluded_reels"] == ["DGS:005782902", "DGS:005782903"]
    assert d["stripped"] == ["film-005601700"] and d["film_runs"] == 1
    assert d["reels"] == 2                       # 005601700 і MF 2328638
    assert {k: "superseded" in json.loads(m.read_text(encoding="utf-8"))
            for k, m in metas.items()} == {"005782902": True, "005782903": True,
                                           "005601700": False, "mf": True}


@pytest.mark.parametrize("z_pulom", [False, True])
def test_sync_ne_trymaie_chytach_z_inshoho_rolyka(space: Path, z_pulom: bool) -> None:
    """Читач за шифрою проміжку, чия тека стоїть лише на ІНШІЙ котушці
    (продовження справи на сусідній плівці), `--sync` не тримає; читач без
    записаного походження (пул) тримає й далі (рецензія 3, X16)."""
    from nyshporka import ops as O

    film = frames(space, "anrm_211/film-005601700", 4)
    _side(film, dgs="005601700", shifra="ANRM 211-3-film005601700", repo="ANRM",
          split_into=["ANRM/211/3/62"])
    (film / "_cards").mkdir()
    (film / "_cards" / "map.json").write_text(json.dumps([
        {"spr": "211-3-60", "first": "0001.jpg", "last": "0003.jpg"},
        {"spr": "-", "first": "0004.jpg", "last": "0004.jpg"}]), encoding="utf-8")
    _run(space, "film-005601700", film, _names(4))
    _supersede(space, "film-005601700")
    other = frames(space, "anrm_211/op3-spr-60", 3)
    _side(other, dgs="005601699", shifra="ANRM 211-3-60", repo="ANRM")
    _run(space, "op3-spr-60", other, _names(3), key="ANRM/211/3/60")
    if z_pulom:
        _pool_run(space, "anrm_211_3_60", "ANRM/211/3/60", 2)
    _fresh()
    env = O.call("cases.owners", {"sync": True, "all": True, "dry_run": True})
    assert env.ok, env.error
    if z_pulom:
        assert [g["readers"] for g in env.data["held_gap"]] == [["anrm_211_3_60"]]
        assert env.data["superseded_stripped"] == 0
    else:
        assert env.data["held_gap"] == []
        assert env.data["superseded_stripped"] == 1


@pytest.mark.parametrize("prapor", [False, True])
def test_sync_ne_voskreshuie_shmatok_spravy_chytanoi_deinde(space: Path, prapor: bool) -> None:
    """Тека-шматок «X (частина A)» зі старим `superseded`, а справу X цілою
    живо прочитано в іншій теці (інша зйомка): `--sync` шматка не воскрешає
    (`held_same_key`), лише з прапорцем."""
    from nyshporka import ops as O

    part = frames(space, "cdiak_127/127-1012-1071_a", 3)
    _side(part, shifra="ЦДІАК 127-1012-1071 (частина A)", split_into=["CDIAK/127/1012/1071"])
    _run(space, "127-1012-1071_a", part, _names(3))
    meta_p = _supersede(space, "127-1012-1071_a")
    whole = frames(space, "cdiak_127/127-1012-1071", 9)
    _side(whole, shifra="ЦДІАК 127-1012-1071", dgs="103747246")
    _run(space, "127-1012-1071", whole, _names(9), key="CDIAK/127/1012/1071")
    _fresh()
    args = {"sync": True, "all": True, **({"with_same_key": True} if prapor else {})}
    env = O.call("cases.owners", {**args, "dry_run": True})
    assert env.ok, env.error
    held = env.data["held_same_key"]
    if prapor:
        assert held == [] and env.data["superseded_stripped"] == 1
    else:
        assert [(h["run"], h["key"], h["frames"], h["readers"]) for h in held] == [
            ("127-1012-1071_a", "CDIAK/127/1012/1071", 3, ["127-1012-1071"])]
        assert env.data["held_same_key_frames"] == 3 and env.data["superseded_stripped"] == 0
        assert [w.text for w in env.warnings if w.code == "held_same_key"] == [
            f"{part} (127-1012-1071_a): 3 кадрів — під тим самим ключем CDIAK/127/1012/1071 є "
            "живе читання в іншій теці (127-1012-1071): та сама справа з іншої зйомки або "
            "інші сторінки під тим самим номером — звірити; пропущено (--with-same-key — обхід)"]
        assert env.data["held"] == [{"run": "127-1012-1071_a", "reason": "held_same_key",
                                     "key": "CDIAK/127/1012/1071", "readers": ["127-1012-1071"]}]
    # тривога `cases build`: утримане — довідкою, не «переходом», порада якого
    # нічого не зніме (12.12.2026: 52 утримані прогони кричали після кожного --sync)
    h = OW.health()
    assert (h["legacy_superseded"], h["legacy_held"], h["legacy_held_why"]) == (
        0, 1, {"held_same_key": 1})
    assert O.call("cases.owners", args).ok
    h = OW.health()
    assert (h["legacy_superseded"], h["legacy_held"]) == ((0, 0) if prapor else (0, 1))
    assert ("superseded" in json.loads(meta_p.read_text(encoding="utf-8"))) == (not prapor)


def test_sync_propuskaie_chastynu_bez_prohonu_chytanu_v_puli(space: Path, plivka: Path) -> None:
    """Частина розкладки без власного прогону, її справу прийнято з пулу
    (кадри `frame_NNNN`, шифри проміжку на плівці немає): `--sync` котушку
    пропускає — пари `coverage`, знайдені текстом (004922550 → ANRM/134/2/689)."""
    from nyshporka import ops as O

    meta_p = _supersede(space, "film-005601612")
    _supersede(space, "film-005601612-diak_v16")
    d = _part(space, plivka, "50", "0001.jpg", "0003.jpg")
    for n in _names(3):                                  # кадри частини — у її теці
        (d / n).write_bytes(b"x")
    _pool_run(space, "anrm_211_3_50", "ANRM/211/3/50", 3)
    _fresh()
    env = O.call("cases.owners", {"sync": True, "all": True})
    assert env.ok, env.error
    assert env.data["held_gap"] == [{"reel": "DGS:005601612", "key": "ANRM/211/3/50",
                                     "frames": 3, "readers": ["anrm_211_3_50"]}]
    assert "superseded" in json.loads(meta_p.read_text(encoding="utf-8"))


def test_sync_ne_trymaie_chastyn_tiiei_zh_kotushky(space: Path, plivka: Path) -> None:
    """Частина розкладки на тій самій котушці — не «справа деінде», навіть
    коли шифра плівки — та сама справа: плівку знімає як і раніше."""
    from nyshporka import ops as O

    _side(plivka, dgs="005601612", shifra="ANRM 211-3-50 (частина A)",
          split_into=["ANRM/211/3/50"])
    meta_p = _supersede(space, "film-005601612")
    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=_names(3))
    _fresh()
    env = O.call("cases.owners", {"sync": True, "all": True})
    assert env.ok and env.data["held_same_key"] == [] and env.data["held_gap"] == []
    assert "superseded" not in json.loads(meta_p.read_text(encoding="utf-8"))


def test_rozkladka_vidmovliaie_na_kadrakh_inshoi_spravy(space: Path) -> None:
    """Пара «справа + справа» не створюється мовчки: кадр уже читає досилка з
    шифрою — розкладка відмовляє, поки людина не назве його «-»."""
    from nyshporka.cases import split as SPL

    film = frames(space, "anrm_211/film-005601700", 4)
    _side(film, dgs="005601700", shifra="ANRM 211-3-10")
    _run(space, "film-005601700", film, _names(4))
    extra = space / "data/raw/anrm_211/film-005601700_d11"
    extra.mkdir(parents=True)
    (extra / "0003.jpg").write_bytes(b"x")
    _side(extra, dgs="005601700", shifra="ANRM 211-3-11")
    _run(space, "film-005601700_d11", extra, ["0003.jpg"], key="ANRM/211/3/11")
    _fresh()

    with pytest.raises(SPL.SplitError, match="читання іншої справи"):
        SPL.plan(film, [SPL.parse_part("10=0001.jpg..0002.jpg"),
                        SPL.parse_part("12=0003.jpg..0004.jpg")])
    # кадр досилки названо «поза справами» — розкладка можлива
    pl = SPL.plan(film, [SPL.parse_part("10=0001.jpg..0002.jpg"),
                         SPL.parse_part("-=0003.jpg..0003.jpg"),
                         SPL.parse_part("12=0004.jpg..0004.jpg")])
    assert [p.spr for p in pl.parts] == ["10", "-", "12"]


def test_rozkladka_toi_samoi_spravy_poperedzhaie(space: Path) -> None:
    """Тека справи з ТИМ САМИМ ключем (холдаут-кадри, вирізка тієї самої справи)
    — попередження, не відмова; частина розкладки чи інший ключ — відмова."""
    from nyshporka.cases import split as SPL

    film = frames(space, "anrm_211/film-005601700", 4)
    _side(film, dgs="005601700", shifra="ANRM 211-3-10")
    _run(space, "film-005601700", film, _names(4))
    extra = space / "data/raw/anrm_211/film-005601700_d12"
    extra.mkdir(parents=True)
    (extra / "0003.jpg").write_bytes(b"x")
    _side(extra, dgs="005601700", shifra="ANRM 211-3-12")
    _run(space, "film-005601700_d12", extra, ["0003.jpg"], key="ANRM/211/3/12")
    _fresh()

    pl = SPL.plan(film, [SPL.parse_part("10=0001.jpg..0002.jpg"),
                         SPL.parse_part("12=0003.jpg..0004.jpg")])
    assert [code for code, _t in pl.warnings].count("same_case_reading") == 1
    with pytest.raises(SPL.SplitError, match="читання іншої справи"):
        SPL.plan(film, [SPL.parse_part("10=0001.jpg..0003.jpg"),
                        SPL.parse_part("12=0004.jpg..0004.jpg")])


def test_kesh_skhovanoho_bachyt_kartky_bez_novykh_prohoniv(space: Path, plivka: Path) -> None:
    """Карта карток з'явилась (жодного нового прогону, мети ті самі) — сховане
    перераховується: тримається на відбитку котушки `_reel_fp` (проба P3)."""
    _fresh()
    assert OW.hidden("film-005601612") == frozenset()
    cards = plivka / "_cards"
    cards.mkdir()
    (cards / "map.json").write_text(json.dumps([
        {"spr": "-", "first": "0001.jpg", "last": "0002.jpg"},
        {"spr": "211-3-50", "first": "0003.jpg", "last": "0006.jpg"}]), encoding="utf-8")
    OW.touch("cards", folders=[plivka])
    assert OW.hidden("film-005601612") == {"0001", "0002"}


def test_kesh_skhovanoho_bachyt_novyi_prohin_spravy(space: Path, plivka: Path) -> None:
    """Частину розкладено без прогону; прогін справи з'явився пізніше без нової
    епохи — запис кешу звіряє набір залежностей (`_entry_fresh`, проба P4)."""
    d = _part(space, plivka, "50", "0001.jpg", "0003.jpg")
    _fresh()
    assert OW.hidden("film-005601612") == frozenset()
    _run(space, "op3-spr-50", d, ["0001.jpg", "0002.jpg"], key="ANRM/211/3/50")
    S._RUNS_CACHE = None
    S._META_MEMO.clear()
    OW.forget()
    assert OW.hidden("film-005601612") == {"0001", "0002"}


def test_verify_index_torkaie_epokhu_za_pasportom_poza_yadrom(space: Path,
                                                             plivka: Path) -> None:
    """Паспорт частини дописано поза ядром: `verify_index` (`cases build`) не лише
    бачить, а й торкає епоху — наступний процес бачить заяву (проба P5)."""
    d = frames(space, "anrm_211/op3-spr-50", 0)
    _side(d, shifra="ANRM 211-3-50")
    _run(space, "op3-spr-50", d, ["0001.jpg", "0002.jpg"], key="ANRM/211/3/50")
    _fresh()
    assert OW.hidden("film-005601612") == frozenset()
    _side(d, shifra="ANRM 211-3-50", dgs="005601612",
          split_from={"dir": "data/raw/anrm_211/film-005601612", "first": "0001.jpg",
                      "last": "0003.jpg"})
    OW.forget()
    assert len(OW.verify_index()) == 1
    OW.forget()
    assert OW.hidden("film-005601612") == {"0001", "0002"}


def test_rozkladka_obirvana_za_pasportom_chastyny_vydna(space: Path, plivka: Path,
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    """Обрив розкладки одразу за паспортом частини: епоху вже торкнуто, тож
    наступний процес бачить заяву частини (D3; мутація M18). Теку частини
    описано заздалегідь тією самою шифрою — `nysh case` епохи не торкає, і
    тримає лише дотик розкладки."""
    from nyshporka.cases import register as REG
    from nyshporka.cases import split as SPL

    REG.describe(frames(space, "anrm_211/op3-spr-50", 0), shifra="ANRM 211-3-50")
    _fresh()
    OW.index()                                       # індекс до розкладки — на диску

    def crash(*_a: object, **_k: object) -> None:
        raise RuntimeError("обрив")

    monkeypatch.setattr(SPL, "_fs_meta", crash)
    with pytest.raises(RuntimeError, match="обрив"):
        SPL.split(plivka, [SPL.parse_part("50=0001.jpg..0003.jpg"),
                           SPL.parse_part("51=0004.jpg..0006.jpg")], rebuild=False)
    # новий процес: пам'ять скинуто, епоху НЕ торкано (`_fresh` торкнув би)
    S._RUNS_CACHE = None
    S._META_MEMO.clear()
    OW.forget()
    part = plivka.parent / "op3-spr-50"
    rec = OW.index().folder(OW.folder_of(str(part), OW.index()) or "")
    assert rec is not None and rec["kind"] == OW.KIND_CASE


def test_skleika_obirvana_za_pasportom_vydna(space: Path, plivka: Path,
                                            monkeypatch: pytest.MonkeyPatch) -> None:
    """Обрив склейки одразу за паспортом справи (`join_from`): епоху вже
    торкнуто, наступний процес бачить заяву (D3; мутація M19). Теку описано
    заздалегідь тією самою шифрою — тримає лише дотик склейки."""
    from nyshporka.cases import join as J
    from nyshporka.cases import register as REG

    REG.describe(frames(space, "anrm_211/op3-spr-90", 0), shifra="ANRM 211-3-90",
                 one_case=True)
    _fresh()
    OW.index()

    def crash(*_a: object, **_k: object) -> None:
        raise RuntimeError("обрив")

    monkeypatch.setattr(J, "_carry_runs", crash)
    dest = plivka.parent / "op3-spr-90"
    with pytest.raises(RuntimeError, match="обрив"):
        J.join(dest, [J.Piece(plivka, "0002.jpg", "0004.jpg")], shifra="ANRM 211-3-90",
               rebuild=False)
    # новий процес: пам'ять скинуто, епоху НЕ торкано (`_fresh` торкнув би)
    S._RUNS_CACHE = None
    S._META_MEMO.clear()
    OW.forget()
    rec = OW.index().folder(OW.folder_of(str(dest), OW.index()) or "")
    assert rec is not None and rec["kind"] == OW.KIND_CASE


def test_nysh_case_torkaie_epokhu_lyshe_za_polem_kotushky(space: Path, plivka: Path) -> None:
    """`nysh case` міняє котушку чи заяви — нова епоха з журналом теки; назва — ні (I6)."""
    from nyshporka.cases import register as REG

    _fresh()
    t0 = OW._epoch_token()
    REG.describe(plivka, shifra="ANRM 211-3-film005601612", title="інша назва")
    assert OW._epoch_token() == t0                   # назва котушки не міняє
    d = frames(space, "anrm_211/op3-spr-77", 0)
    REG.describe(d, shifra="ANRM 211-3-77", dgs="005601612")
    assert OW._epoch_token() != t0
    assert str(d).lower().replace("\\", "/") in OW.dirty_path().read_text(
        encoding="utf-8").lower().replace("\\", "/")


def test_cases_build_bachyt_pasport_perepysanyi_poza_yadrom(space: Path, plivka: Path) -> None:
    """Паспорт, переписаний скриптом повз `nysh case`: індекс за журналом його
    не бачить, `health(verify=True)` (`cases build`) — бачить і торкає епоху."""
    _part(space, plivka, "50", "0001.jpg", "0002.jpg", read=["0001.jpg", "0002.jpg"])
    _fresh()
    assert OW.hidden("film-005601612") == {"0001", "0002"}
    side = plivka.parent / "op3-spr-50" / "_source.json"
    raw = json.loads(side.read_text(encoding="utf-8"))
    raw["split_from"]["last"] = "0003.jpg"
    side.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    os.utime(side, (time.time() + 5, time.time() + 5))
    got = OW.health(verify=True)
    assert got["folders_changed_outside"] == 1
    assert OW.hidden("film-005601612") == {"0001", "0002"}   # кадр 0003 не прочитано справою
    assert OW.claims_on(plivka, ["0003.jpg"])["0003.jpg"]   # але заява вже бачить 0003


def _pool_run(space: Path, name: str, key: str, n: int) -> None:
    """Прогін, прийнятий із пулу: ключ є, теки кадрів (`case_dir`) немає."""
    out = space / "reports" / "htr" / name
    out.mkdir(parents=True)
    for i in range(1, n + 1):
        (out / f"{i:04d}.txt").write_text("x\n", encoding="utf-8")
    (out / "_htr_meta.json").write_text(json.dumps({
        "case_key": key, "model": "pysar_cyr_v31.pt", "done": True, "updated": "2026-12-01",
        "pages": {f"{i:04d}.jpg": {"lines": 1} for i in range(1, n + 1)}}), encoding="utf-8")


def test_audyt_shyfra_promizhku_i_kadry_v_r2(space: Path) -> None:
    """Шифра проміжку з карти карток → ключ → читання справи з пулу
    (`riven_spravy`); ключ без повного читання — `inshe_chytannia`; кадри лише
    в маніфесті R2 — у `nema_tekstu`. Сховане від шифри проміжку не залежить."""
    film = frames(space, "anrm_211/film-005601700", 6)
    _side(film, dgs="005601700", shifra="ANRM 211-3-film005601700", repo="ANRM",
          split_into=["ANRM/211/3/62"])     # котушка, з якої вже розкладали
    (film / "_r2_frames.json").write_text(json.dumps({"frames": [
        {"name": f"{i:04d}.jpg"} for i in range(1, 9)]}), encoding="utf-8")
    (film / "_cards").mkdir()
    (film / "_cards" / "map.json").write_text(json.dumps([
        {"spr": "211-3-60", "first": "0001.jpg", "last": "0003.jpg"},
        {"spr": "211-3-61", "first": "0004.jpg", "last": "0005.jpg"},
        {"spr": "-", "first": "0006.jpg", "last": "0008.jpg"}]), encoding="utf-8")
    _run(space, "film-005601700", film, ["0001.jpg", "0002.jpg"])
    _pool_run(space, "anrm_211_3_60", "ANRM/211/3/60", 3)     # повне: 3 кадри проміжку
    _pool_run(space, "anrm_211_3_61", "ANRM/211/3/61", 1)     # неповне: 1 з 2
    _fresh()

    d = OW.audit()
    c = d["classes"]
    # 0001–0002: плівка + справа з пулу → dva_plius; 0003: лише справа → odyn, riven
    assert c["dva_plius"] == 2
    assert c["odyn"] == 1 and d["riven_spravy"] == 1
    # 0004–0005: шифра веде до неповного читання → inshe_chytannia
    assert c["inshe_chytannia"] == 2
    # 0006 (локальний) і 0007–0008 (лише R2) — нікому не належать і не читані
    assert c["nema_tekstu"] == 3
    assert OW.hidden("film-005601700") == frozenset()


@pytest.mark.parametrize(("reader", "riven", "nevidomo", "inshe"), [
    ("тека_іншої_котушки", 0, 0, 1),   # справа стоїть на сусідньому ролику (продовження)
    ("назви_іншого_dgs", 0, 0, 1),      # склейка частин інших плівок: DGS у назвах
    ("назви_цього_dgs", 1, 0, 0),       # назви сторінок несуть DGS цієї котушки
    ("пул_frame", 1, 1, 0),             # походження не записано — riven, окремим лічильником
])
def test_audyt_riven_lyshe_storinky_z_tsiiei_kotushky(
        space: Path, reader: str, riven: int, nevidomo: int, inshe: int) -> None:
    """Рецензія 2, N4: читання справи за шифрою проміжку — власник кадрів лише
    тоді, коли його сторінки з цієї котушки; «сторінок не менше, ніж кадрів
    проміжку» цього не доводить (005608573 → op11-spr-4, 005601627 → op3-spr-64)."""
    film = frames(space, "anrm_211/film-005601700", 3)
    _side(film, dgs="005601700", shifra="ANRM 211-3-film005601700", repo="ANRM",
          split_into=["ANRM/211/3/62"])
    (film / "_cards").mkdir()
    (film / "_cards" / "map.json").write_text(json.dumps([
        {"spr": "211-3-60", "first": "0001.jpg", "last": "0003.jpg"}]), encoding="utf-8")
    _run(space, "film-005601700", film, ["0001.jpg", "0002.jpg"])
    if reader == "тека_іншої_котушки":
        d = frames(space, "anrm_211/op3-spr-60", 3)
        _side(d, dgs="005601701", shifra="ANRM 211-3-60")
        _run(space, "op3-spr-60", d, _names(3), key="ANRM/211/3/60")
    else:
        names = {"назви_іншого_dgs": [f"{i:04d}_005601701_{i:04d}.jpg" for i in range(1, 4)],
                 "назви_цього_dgs": [f"{i:04d}_005601700_{i:04d}.jpg" for i in range(1, 4)],
                 "пул_frame": [f"frame_{i:04d}.jpg" for i in range(1, 4)]}[reader]
        out = space / "reports/htr/anrm_211_3_60"
        out.mkdir(parents=True)
        for n in names:
            (out / f"{Path(n).stem}.txt").write_text("x\n", encoding="utf-8")
        (out / "_htr_meta.json").write_text(json.dumps({
            "case_key": "ANRM/211/3/60", "model": "pysar_cyr_v31.pt", "done": True,
            "pages": {n: {"lines": 1} for n in names}}), encoding="utf-8")
    _fresh()
    d = OW.audit()
    assert d["riven_spravy"] == riven
    assert d["side"]["riven_nevidomo"] == nevidomo
    assert d["side"]["riven_inshyi_rolyk_prohony"] == (1 if inshe else 0)
    assert d["classes"]["inshe_chytannia"] == inshe          # 0003: лише шифра, читача немає
    # 0001–0002: плівка жива; читач цієї котушки додається поруч (dva_plius)
    assert d["classes"]["dva_plius"] == (2 if riven else 0)


@pytest.mark.parametrize(("model", "older"), [
    ("pysar_cyr_v29.pt", 3),     # та сама лінія, справа старша — клас
    ("pysar_cyr_v31.pt", 0),     # рівна версія
    ("pysar_x18_v1.pt", 0),      # інша лінія — порядку немає
    ("pysar_cyr.pt", 0),         # версію не розібрано
])
def test_audyt_sprava_starsha_za_plivku(space: Path, plivka: Path, model: str,
                                        older: int) -> None:
    """R4: справжня заява справи ховає плівку й тоді, коли справа читана
    старшою версією тієї самої лінії (поведінку не міняємо); аудит лічить такі
    сторінки плівки як `sprava_starsha` — лікування даними, не ядром."""
    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=_names(3), model=model)
    _fresh()
    assert OW.hidden("film-005601612") == {"0001", "0002", "0003"}
    d = OW.audit()
    st = dict(d["sprava_starsha"])
    pary = st.pop("pary")
    assert st == {"pages": older, "superseded": 0, "film_runs": 1 if older else 0}
    # попарно — для `cases refresh`: плівка → ключ справи, сторінки
    assert [(e["key"], e["frames"]) for e in pary] == ([("ANRM/211/3/50", older)] if older else [])


def test_audyt_sprava_starsha_i_zastarilyi_prohin(space: Path, plivka: Path) -> None:
    """Прогін плівки зі старою позначкою `superseded` теж лічиться (до `--sync`)."""
    _part(space, plivka, "50", "0001.jpg", "0002.jpg", read=_names(2), model="pysar_cyr_v29.pt")
    meta = space / "reports/htr/film-005601612/_htr_meta.json"
    raw = json.loads(meta.read_text(encoding="utf-8"))
    raw["superseded"] = True
    meta.write_text(json.dumps(raw), encoding="utf-8")
    _fresh()
    d = OW.audit()
    st = {k: v for k, v in d["sprava_starsha"].items() if k != "pary"}
    assert st == {"pages": 2, "superseded": 2, "film_runs": 1}


def test_audyt_sprava_starsha_lyshe_storinky_z_tekstom(space: Path, plivka: Path) -> None:
    """Лічаться лише сторінки плівки з непорожнім текстом; плівка без
    розібраної версії порядку не має."""
    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=_names(3), model="pysar_cyr_v29.pt")
    (space / "reports/htr/film-005601612/0002.txt").write_text("", encoding="utf-8")
    _fresh()
    assert OW.audit()["sprava_starsha"]["pages"] == 2
    meta = space / "reports/htr/film-005601612/_htr_meta.json"
    raw = json.loads(meta.read_text(encoding="utf-8"))
    raw["model"] = "pysar_cyr.pt"
    meta.write_text(json.dumps(raw), encoding="utf-8")
    _fresh()
    assert OW.audit()["sprava_starsha"]["pages"] == 0


def _tree(root: Path) -> dict[str, tuple[int, int]]:
    out: dict[str, tuple[int, int]] = {}
    for dirpath, _dirnames, filenames in os.walk(root):
        out[os.path.relpath(dirpath, root) + os.sep] = (0, 0)
        for n in filenames:
            p = os.path.join(dirpath, n)
            st = os.stat(p)
            out[os.path.relpath(p, root)] = (st.st_size, st.st_mtime_ns)
    return out


def test_audyt_cherez_cli_pyshe_lyshe_pidsumok(space: Path, plivka: Path) -> None:
    """`nysh cases owners --audit` справжнім CLI: стор відкрито лише на читання
    (`mode=ro`, без `immutable`), з даних простору з'являється чи змінюється
    лише `owners_audit.json`; SQLite може лишити `-wal`/`-shm` (рецензія 2, п. 9)."""
    from typer.testing import CliRunner

    from nyshporka.cli import app
    from nyshporka.search import store as ST

    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=_names(3))
    list(ST.ensure_all(["film-005601612", "op3-spr-50"], force=True))
    _fresh()
    OW.hidden("film-005601612")              # індекс і кеш сховного — на диску
    store = ST.path()
    assert store.is_file()
    assert not Path(f"{store}-wal").exists() and not Path(f"{store}-shm").exists()
    before = _tree(space)
    OW.forget()
    opened: list[str] = []
    real_connect = sqlite3.connect

    def spy(db: Any, *a: Any, **k: Any) -> Any:
        if ST.FILE in str(db):
            opened.append(str(db))
        return real_connect(db, *a, **k)

    def writable(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("аудит відкрив стор звичайним connect (mkdir, journal_mode=wal)")

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(sqlite3, "connect", spy)
        mp.setattr(ST, "connect", writable)
        out = CliRunner().invoke(app, ["cases", "owners", "--audit"])
    assert out.exit_code == 0, out.output
    assert "котушок 1" in out.output
    assert opened and all(x.endswith("?mode=ro") for x in opened), opened
    after = _tree(space)
    trail = {os.path.relpath(f"{store}{s}", space) for s in ("-wal", "-shm")}
    changed = sorted(k for k in set(before) | set(after)
                     if before.get(k) != after.get(k) and k not in trail)
    audit = os.path.relpath(OW._derived() / OW.AUDIT_NAME, space)
    assert changed == [audit]


def test_stor_lyshe_na_chytannia_koly_nym_khtos_pyshe(space: Path, plivka: Path) -> None:
    """Стор тримає інше з'єднання (є `-wal`/`-shm`): `connect_ro` — `mode=ro`
    без `immutable` (бачить і недописане в WAL), запис відмовлено."""
    from nyshporka.search import store as ST

    list(ST.ensure_all(["film-005601612"], force=True))
    holder = ST.connect()
    try:
        holder.execute("select count(*) from runs").fetchone()
        assert Path(f"{ST.path()}-wal").exists()
        files = set(os.listdir(ST.path().parent))
        opened: list[str] = []
        real_connect = sqlite3.connect

        def spy(db: Any, *a: Any, **k: Any) -> Any:
            opened.append(str(db))
            return real_connect(db, *a, **k)

        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(sqlite3, "connect", spy)
            conn = ST.connect_ro()
        try:
            assert conn.execute("select count(*) from runs").fetchone()[0] == 1
            with pytest.raises(sqlite3.OperationalError):
                conn.execute("delete from runs")
        finally:
            conn.close()
        assert opened and opened[0].endswith("?mode=ro")
        assert set(os.listdir(ST.path().parent)) == files
    finally:
        holder.close()


def test_audyt_vlasnyi_tekst_bez_zhyvoho_ne_inshe(space: Path) -> None:
    """Текст плівки є, живого читання немає (застарілий `superseded`), шифра
    проміжку веде до справи без читання — це `zhodnoho_tekst_ye`, не
    `inshe_chytannia`: клас каже «текст є, пошук його не бачить»."""
    film = frames(space, "anrm_211/film-005601700", 2)
    _side(film, dgs="005601700", shifra="ANRM 211-3-film005601700", repo="ANRM",
          split_into=["ANRM/211/3/62"])
    (film / "_cards").mkdir()
    (film / "_cards" / "map.json").write_text(json.dumps([
        {"spr": "211-3-61", "first": "0001.jpg", "last": "0002.jpg"}]), encoding="utf-8")
    out = _run(space, "film-005601700", film, ["0001.jpg", "0002.jpg"])
    meta = json.loads((out / "_htr_meta.json").read_text(encoding="utf-8"))
    meta["superseded"] = True
    (out / "_htr_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    _fresh()
    c = OW.audit()["classes"]
    assert c["zhodnoho_tekst_ye"] == 2 and c["inshe_chytannia"] == 0


def test_audyt_nichoho_ne_pyshe(space: Path, plivka: Path) -> None:
    """Аудит лише читає: ні індекс, ні кеш сховного, ні `runs_cache` (I3)."""
    from nyshporka import htr_store as S

    _part(space, plivka, "50", "0001.jpg", "0002.jpg", read=["0001.jpg"])
    _fresh()
    der = OW._derived()
    for f in (der / OW.INDEX_NAME, der / OW.LIVE_NAME, S._runs_cache_path()):
        f.unlink(missing_ok=True)
    S._RUNS_CACHE = None
    OW._INDEX = None
    d = OW.audit()
    assert d["film_runs"] == 2
    assert not (der / OW.INDEX_NAME).exists()
    assert not (der / OW.LIVE_NAME).exists()
    assert not S._runs_cache_path().exists()


def test_audyt_progin_bez_teky_z_kliuchem_zhurnalu(space: Path, plivka: Path) -> None:
    """Прогін, чия тека зникла, а ключ є в журналі розкладки, — у звіті (D8)."""
    gone = space / "data" / "raw" / "anrm_211" / "op3-spr-50-old"
    _run(space, "op3-spr-50-old", gone, ["0001.jpg"], key="ANRM/211/3/50")
    _fresh()
    d = OW.audit()
    assert d["journal_runs_orphaned_n"] == 1
    assert d["journal_runs_orphaned"][0]["run"] == "op3-spr-50-old"


def test_deklaratsiia_zniattia_bez_mezh_ne_padaie(space: Path) -> None:
    """Зняття покриття без `from`/`to` — зрозуміла відмова, не KeyError (D4)."""
    decl = space / "decl.json"
    decl.write_text(json.dumps({"coverage": [{"dgs": "005601612", "remove": True}]}),
                    encoding="utf-8")
    with pytest.raises(OW.OwnersError, match="неповний"):
        OW.declare(decl)


def test_bind_na_progin_plivky_poperedzhaie(space: Path, plivka: Path) -> None:
    """`cases bind` на прогін плівки — попередження: прив'язка не робить його справою (D7)."""
    from nyshporka import ops as O

    _part(space, plivka, "50", "0001.jpg", "0002.jpg", read=["0001.jpg"])
    _fresh()
    env = O.call("cases.bind", {"run": "film-005601612", "key": "ANRM/211/3/49",
                                "why": "тест", "force": True})
    assert env.ok, env.error
    assert "film_run" in [w.code for w in env.warnings]


# ── «змінилась лише мета» не має ковтати зміну власників (рецензія I5, мутація 2) ──
def _age(d: Path) -> None:
    """Файли прогону — на дві години старші: `_text_unchanged` тоді каже «текст
    той самий», і скорочення «лише мета» справді досяжне (у межах однієї секунди
    воно завжди хибне, і мутація його перевірки лишалась непоміченою)."""
    old = time.time() - 7200
    for f in d.iterdir():
        os.utime(f, (old, old))
    os.utime(d, (old, old))


def _store_stems(run: str) -> set[str]:
    from nyshporka.search import store as ST

    conn = ST.connect(readonly=True)
    try:
        return {str(r[0]) for r in conn.execute(
            "select p.stem from pages p join runs r on r.id = p.run_id where r.run=?", (run,))}
    finally:
        conn.close()


@pytest.fixture
def postarile(space: Path, plivka: Path) -> Path:
    """Прогони плівки в сторі, їхні файли старші за збірку; потім частина
    забирає 0001–0002 — змінились лише власники, текст прогону той самий."""
    from nyshporka.search import store as ST

    _fresh()
    for r in ("film-005601612", "film-005601612-diak_v16"):
        _age(space / "reports" / "htr" / r)
    list(ST.ensure_all(["film-005601612", "film-005601612-diak_v16"]))
    assert _store_stems("film-005601612") == {f"{i:04d}" for i in range(1, 7)}
    _part(space, plivka, "50", "0001.jpg", "0002.jpg", read=["0001.jpg", "0002.jpg"])
    _fresh()
    return plivka


def test_ensure_ne_shtampuie_zminu_vlasnykiv(postarile: Path) -> None:
    from nyshporka.search import store as ST

    list(ST.ensure_all(["film-005601612"]))
    assert _store_stems("film-005601612") == {"0003", "0004", "0005", "0006"}


def test_grep_ne_shtampuie_zminu_vlasnykiv(postarile: Path) -> None:
    from nyshporka.search import store as ST

    ST.grep("film-005601612", ["film-005601612"])
    assert ST.stale_count(["film-005601612"]) == 1


def test_meta_only_predykat_bachyt_vlasnykiv(postarile: Path) -> None:
    from nyshporka.search import store as ST

    conn = ST.connect(readonly=True)
    try:
        pred = ST.meta_only_check(conn)
        assert pred("film-005601612") is False
        # контроль: Дяка частина не читала — його власники ті самі, текст старший
        # за збірку, і скорочення «лише мета» для нього законне
        assert pred("film-005601612-diak_v16") is True
    finally:
        conn.close()


@pytest.mark.parametrize(("last", "want"), [
    ("0004.jpg", {"0001", "0002", "0003", "0004"}),   # ракорд — картки
    ("0005.jpg", set()),                              # 5 кадрів — може бути хвіст справи
])
def test_kraiovyi_shmatok_kartky_lyshe_do_chotyriokh(space: Path, plivka: Path, last: str,
                                                     want: set[str]) -> None:
    """Крайовий «-» карти ховається як картки лише до `EDGE_CARDS_MAX` (4) кадрів (D6)."""
    cards = plivka / "_cards"
    cards.mkdir()
    nxt = f"{int(last[:4]) + 1:04d}.jpg"
    (cards / "map.json").write_text(json.dumps([
        {"spr": "-", "first": "0001.jpg", "last": last},
        {"spr": "211-3-50", "first": nxt, "last": "0006.jpg"}]), encoding="utf-8")
    _fresh()
    assert OW.hidden("film-005601612") == want


def test_health_ne_rakhuie_utrymanyi_superseded(space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """07.12.2026: 39 прогонів, утриманих `--sync` (`superseded`), сиділи в червоному
    рядку «стор не відповідає власникам» — пошук їх не бере, а `nysh text index`
    не переписує, тож рядок не знімався нічим. Рахується лише живий прогін."""
    from types import SimpleNamespace

    from nyshporka.search import decode as D
    from nyshporka.search import store as ST

    info = {"s": SimpleNamespace(superseded=True, folder="f"),
            "l": SimpleNamespace(superseded=False, folder="f")}
    monkeypatch.setattr(OW, "index", lambda **_: SimpleNamespace(sig="x"))
    monkeypatch.setattr(OW, "runs", lambda idx=None: SimpleNamespace(by_name=info))
    monkeypatch.setattr(OW, "_hidable", lambda idx, rs: (["l", "s"], []))
    monkeypatch.setattr(OW, "journal_runs_missing", lambda idx, rs: [])
    monkeypatch.setattr(OW, "_read_json", lambda p: {})
    monkeypatch.setattr(OW, "_reels_of", lambda idx, **_: ["DGS:1"])
    monkeypatch.setattr(OW, "_run_reels", lambda idx, f: {"DGS:1"})
    monkeypatch.setattr(OW, "_legacy_split",
                        lambda idx, rs, legacy, reels_of, reels, **_: (legacy, [], [], []))
    monkeypatch.setattr(ST, "exists", lambda: True)
    monkeypatch.setattr(ST, "connect", lambda **_: SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(ST, "stamps", lambda conn: {"s": "a|o:1", "l": "b|o:1"})
    monkeypatch.setattr(D, "stamps_of", lambda runs: {"s": "a|o:2", "l": "b|o:2"})
    got = OW.health()
    assert got["o_stale"] == 1 and got["o_stale_examples"] == ["l"]
    assert got["legacy_superseded"] == 1


def test_health_audyt_inshoi_epokhy_lyshe_koly_zminyvsia_nabir(space: Path, plivka: Path) -> None:
    """Блок 1 кроку Б: рядок «справа + справа» зникав, щойно епоха змінювалась
    (будь-яке торкання), хоч нічого не розв'язано. Тепер числа аудиту — доки
    той самий НАБІР прогонів плівок і заяв (`shape`); змінився набір — рядок
    «аудит про іншу епоху», а не мовчання."""
    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=["0001.jpg", "0002.jpg"])
    extra = frames(space, "anrm_211/film-005601612_d51", 0)
    for n in ("0002.jpg", "0003.jpg"):
        (extra / n).write_bytes(b"x")
    _side(extra, dgs="005601612", shifra="ANRM 211-3-51")
    _run(space, "film-005601612_d51", extra, ["0002.jpg", "0003.jpg"], key="ANRM/211/3/51")
    _fresh()
    OW.audit()
    h = OW.health()
    assert h["audit"] == "fresh" and h["sprava_sprava_pairs"] == 1
    assert h["dva_plius"] == 0 and h["zhodnoho_tekst_ye"] == 0
    # нова епоха без зміни набору (перейменування, `--sync`, чужа тека) — числа ті самі
    OW.touch("тест: нічого не змінилось", folders=[])
    assert OW.health()["audit"] == "fresh"
    assert OW.health()["sprava_sprava_pairs"] == 1
    # новий прогін (голос) на відомій теці плівки — щоденна подія, не нова епоха
    # аудиту (рецензія кроку Б, п. 4: імена прогонів не входять у відбиток)
    _run(space, "film-005601612_d51-diak_v16", extra, ["0002.jpg", "0003.jpg"],
         key="ANRM/211/3/51", model="pysar_cyr_v31.pt+diak_cyr_v16.safetensors")
    _fresh()
    assert OW.health()["audit"] == "fresh"
    # нова заява на кадри — аудит застарів, і про це сказано
    _part(space, plivka, "52", "0005.jpg", "0006.jpg", read=["0005.jpg"])
    _fresh()
    h = OW.health()
    assert h["audit"] == "stale" and h["sprava_sprava_pairs"] is None
    assert "dva_plius" not in h


def test_health_bez_audytu_z_plivkamy_kazhe(space: Path, plivka: Path) -> None:
    _part(space, plivka, "50", "0001.jpg", "0002.jpg", read=["0001.jpg"])
    _fresh()
    assert OW.health()["audit"] == "none"


def test_health_nova_para_shyfry_promizhku_bez_audytu(space: Path) -> None:
    """Пара (котушка, ключ), яку шифра проміжку веде до читання справи деінде,
    а декларації немає: аудит її бачив — тиша; нова (з'явився читач з пулу) —
    червоний рядок; задекларовано — знову тиша."""
    film = frames(space, "anrm_211/film-005601700", 4)
    _side(film, dgs="005601700", shifra="ANRM 211-3-film005601700", repo="ANRM",
          split_into=["ANRM/211/3/62"])
    (film / "_cards").mkdir()
    (film / "_cards" / "map.json").write_text(json.dumps([
        {"spr": "211-3-60", "first": "0001.jpg", "last": "0002.jpg"},
        {"spr": "211-3-61", "first": "0003.jpg", "last": "0004.jpg"}]), encoding="utf-8")
    _run(space, "film-005601700", film, _names(4))
    _pool_run(space, "anrm_211_3_60", "ANRM/211/3/60", 2)
    _fresh()
    OW.audit()
    h = OW.health()
    assert h["gap_new"] == 0
    _pool_run(space, "anrm_211_3_61", "ANRM/211/3/61", 2)
    _fresh()
    h = OW.health()
    assert h["gap_new"] == 1 and h["gap_new_examples"] == ["005601700 ↔ ANRM/211/3/61"]
    decl = space / "d.json"
    decl.write_text(json.dumps({"coverage": [{
        "dgs": "005601700", "from": 3, "to": 4, "key": "ANRM/211/3/61",
        "why": "текст збігся"}]}), encoding="utf-8")
    OW.declare(decl)
    _fresh()
    assert OW.health()["gap_new"] == 0


def test_print_owners_audyt_inshoi_epokhy(capsys: pytest.CaptureFixture[str]) -> None:
    from nyshporka.cases.cli import print_owners

    print_owners({"audit": "stale", "audit_at": "2026-12-07T18:00:00+0200",
                  "sprava_sprava_pairs": None, "gap_new": 2,
                  "gap_new_examples": ["005601700 ↔ ANRM/211/3/61"]})
    out = " ".join(capsys.readouterr().out.split())
    assert "аудит власників кадрів про іншу епоху" in out and "nysh cases owners --audit" in out
    assert "нові пари з іншої зйомки без декларації: 2" in out
    print_owners({"audit": "fresh", "sprava_sprava_pairs": 0, "dva_plius": 7,
                  "zhodnoho_tekst_ye": 3, "baseline_at": None})
    out = " ".join(capsys.readouterr().out.split())
    assert "іншу епоху" not in out
    assert "дублів (кадр, родина) 7, тексту без живого читання 3" in out
    assert "🔴" not in out and "--baseline" in out          # без бази — не червоний
    # база є, приросту немає — тиша; приріст — червоний
    print_owners({"audit": "fresh", "sprava_sprava_pairs": 0, "dva_plius": 7,
                  "zhodnoho_tekst_ye": 3, "baseline_at": "2026-12-08T10:00:00+0200",
                  "dva_plius_new": 0, "zhodnoho_new": 0})
    assert capsys.readouterr().out.strip() == ""
    print_owners({"audit": "fresh", "sprava_sprava_pairs": 0, "dva_plius": 9,
                  "zhodnoho_tekst_ye": 3, "baseline_at": "2026-12-08T10:00:00+0200",
                  "dva_plius_new": 2, "zhodnoho_new": 0})
    out = " ".join(capsys.readouterr().out.split())
    assert "🔴" in out and "+2 (усього 9)" in out


def test_health_baza_pryrist(space: Path) -> None:
    """Рецензія кроку Б, п. 4: база — рішення людини (`--audit --baseline`);
    далі `health` дає приріст класів понад неї, а не самі класи."""
    _krok_b(space, part=False, prefer="")          # 4 дублі (плівка + читач)
    d = OW.audit()
    assert d["classes"][OW.A_TWO] == 4
    h = OW.health()
    assert h["dva_plius"] == 4 and h["baseline_at"] is None
    OW.audit(baseline=True)
    h = OW.health()
    assert h["baseline_at"] and h["dva_plius_new"] == 0 and h["zhodnoho_new"] == 0
    with pytest.raises(OW.OwnersError, match="baseline"):
        OW.audit(reel="DGS:005783051", baseline=True)


def test_health_baza_sprava_starsha(space: Path, plivka: Path) -> None:
    """База приймає й пари «новіше читання плівки сховане під старшим читанням
    справи»: прийняті мовчать (13.12.2026: 14 пар, вирішених людиною, кричали
    червоним у кожному `cases build`), нова пара — червоний рядок про неї саму."""
    _part(space, plivka, "50", "0001.jpg", "0002.jpg", read=_names(2), model="pysar_cyr_v29.pt")
    _fresh()
    OW.audit()
    h = OW.health()
    assert h["sprava_starsha"] == 2 and "sprava_starsha_baza" not in h   # бази пар ще немає
    OW.audit(baseline=True)
    h = OW.health()
    assert (h["sprava_starsha"], h["sprava_starsha_pary"], h["sprava_starsha_baza"]) == (0, 0, 1)
    _part(space, plivka, "51", "0004.jpg", "0005.jpg", read=["0004.jpg", "0005.jpg"],
          model="pysar_cyr_v29.pt")
    _fresh()
    OW.audit()
    h = OW.health()
    assert (h["sprava_starsha"], h["sprava_starsha_pary"], h["sprava_starsha_baza"]) == (2, 1, 1)
    assert h["sprava_starsha_pryklady"] == ["ANRM/211/3/51 ← film-005601612"]


def test_print_owners_sprava_starsha_baza(capsys: pytest.CaptureFixture[str]) -> None:
    from nyshporka.cases.cli import print_owners

    print_owners({"audit": "fresh", "sprava_sprava_pairs": 0, "sprava_starsha": 0,
                  "sprava_starsha_baza": 14, "sprava_starsha_baza_at": "2026-12-13T20:00:00+0200"})
    out = " ".join(capsys.readouterr().out.split())
    assert "🔴" not in out and "14 пар прийнято базою (2026-12-13)" in out
    print_owners({"audit": "fresh", "sprava_sprava_pairs": 0, "sprava_starsha": 5,
                  "sprava_starsha_pary": 1, "sprava_starsha_pryklady": ["K ← film-1"],
                  "sprava_starsha_baza": 14, "sprava_starsha_baza_at": "2026-12-13T20:00:00+0200"})
    out = " ".join(capsys.readouterr().out.split())
    assert "🔴" in out and "понад базу (2026-12-13, прийнято 14 пар): 5 стор. у 1 парах" in out


# ── крок Б: таблиця `align`, частина під ключем справи, читач, якого можна ховати ──
K448 = "ANRM/134/2/448"


def _txt(space: Path, run: str, stem: str, words: int) -> None:
    (space / "reports/htr" / run / f"{stem}.txt").write_text(
        " ".join(["слово"] * words) + "\n", encoding="utf-8")


def _krok_b(space: Path, *, reader_model: str = "pysar_cyr_v19.pt", part: bool = True,
            film_words: int = 10, reader_words: int = 10, align: dict[str, str] | None = None,
            diak_reader: str = "", diak_part: str = "", prefer: str = "reader",
            lo: int = 1, hi: int = 4) -> Path:
    """Плівка 005783051 на 4 кадри (Писар v31); частина 448 к.1–4 під ключем
    справи — копія тексту плівки; читач із пулу `anrm_134_2_448` (без теки) —
    сторінки `frame_0001…0005`, кадр к.n ↔ `frame_000{n+1}`. Запис типово з
    `prefer: reader` (так стояли 29 пар до кроку Б); `prefer=""` — пара, під
    ключем якої вже жила частина."""
    film = frames(space, "anrm_134/film-005783051", 4)
    _side(film, dgs="005783051", shifra="ANRM 134-2-film005783051",
          split_into=[K448] if part else ["ANRM/134/2/447"])
    _run(space, "f51", film, _names(4))
    if diak_part:
        _run(space, "f51-diak", film, _names(4), model=f"pysar_cyr_v31.pt+{diak_part}")
    if part:
        p = frames(space, "anrm_134/op2-spr-448_f005783051", 0)
        _side(p, shifra="ANRM 134-2-448", dgs="005783051",
              split_from={"dir": "data/raw/anrm_134/film-005783051",
                          "first": "0001.jpg", "last": "0004.jpg"})
        _run(space, "p448", p, _names(4), key=K448)
        for n in range(1, 5):
            _txt(space, "p448", f"{n:04d}", film_words)
        if diak_part:
            _run(space, "p448-diak", p, _names(4), key=K448,
                 model=f"pysar_cyr_v31.pt+{diak_part}")
    pages = [f"frame_{i:04d}.jpg" for i in range(1, 6)]
    for name, model in (("anrm_134_2_448", reader_model),
                        *((("anrm_134_2_448-diak", f"x+{diak_reader}"),) if diak_reader else ())):
        out = space / "reports/htr" / name
        out.mkdir(parents=True)
        for pg in pages:
            _txt(space, name, Path(pg).stem, reader_words)
        (out / "_htr_meta.json").write_text(json.dumps({
            "case_key": K448, "model": model, "done": True, "updated": "2026-10-01",
            "pages": {pg: {"lines": 1} for pg in pages}}), encoding="utf-8")
    table = align if align is not None else {str(n): f"frame_{n + 1:04d}" for n in range(1, 5)}
    decl = space / "d.json"
    rec: dict[str, Any] = {"dgs": "005783051", "from": lo, "to": hi, "key": K448,
                           "reader": "anrm_134_2_448", "align": table, "why": "текст збігся"}
    if prefer:
        rec["prefer"] = prefer
    decl.write_text(json.dumps({"coverage": [rec]}), encoding="utf-8")
    OW.declare(decl)
    _fresh()
    return film


def test_krok_b_novisha_chastyna_khovaie_chytacha(space: Path) -> None:
    _krok_b(space)
    # плівку ховає частина (заява); читача — частина під ключем справи на к.1–4
    assert OW.hidden("f51") == {"0001", "0002", "0003", "0004"}
    assert OW.hidden("anrm_134_2_448") == {"frame_0002", "frame_0003", "frame_0004",
                                           "frame_0005"}
    assert OW.hidden("p448") == frozenset()
    # сторінка читача поза таблицею — жива
    assert OW.live_pages("anrm_134_2_448") == {"frame_0001"}
    assert OW.stamp_suffix("anrm_134_2_448").startswith("|o:")


ALL_P = {"0001", "0002", "0003", "0004"}
ALL_R = {"frame_0002", "frame_0003", "frame_0004", "frame_0005"}


@pytest.mark.parametrize(("prefer", "reader_model", "film_words", "reader_words", "hid_r",
                          "hid_p"), [
    ("reader", "pysar_cyr_v19.pt", 10, 10, ALL_R, set()),   # плівка новіша, не бідніша
    ("reader", "pysar_cyr_v19.pt", 9, 10, ALL_R, set()),    # 0,9 ≥ поріг 0,85
    ("reader", "pysar_cyr_v19.pt", 8, 10, set(), ALL_P),    # новіша, але бідніша — як до Б
    ("reader", "pysar_cyr_v31.pt", 10, 10, set(), ALL_P),   # рівні версії — як до Б
    ("reader", "pysar_cyr_v31.pt", 10, 8, set(), ALL_P),    # рівні, читач бідніший — як до Б
    ("reader", "pysar_cyr_v32.pt", 10, 10, set(), ALL_P),   # читач новіший
    ("reader", "pysar_cyr_v19.pt", 10, 0, ALL_R, set()),    # порожній читач — нічого не губиться
    ("reader", "pysar_cyr_v40.pt", 10, 0, set(), ALL_P),    # новіший порожній — як до Б
    ("reader", "pysar_cyr.pt", 10, 10, set(), set()),       # версію не розібрано
    ("reader", "pysar_x18_v1.pt", 10, 10, set(), set()),    # інша лінія тієї самої родини
    ("reader", "skryba_pp_v3", 10, 10, set(), set()),       # інша родина — недоторкана
    ("", "pysar_cyr_v19.pt", 10, 10, ALL_R, set()),         # без prefer: доведено — те саме
    ("", "pysar_cyr_v19.pt", 8, 10, set(), set()),          # без prefer: не доведено — обидві
    ("", "pysar_cyr_v31.pt", 10, 10, set(), set()),
    ("", "pysar_cyr_v32.pt", 10, 10, set(), set()),
])
def test_krok_b_pravylo_storinky(space: Path, prefer: str, reader_model: str, film_words: int,
                                 reader_words: int, hid_r: set[str], hid_p: set[str]) -> None:
    """П. 3 кроку Б: сторінку читача ховає лише частина під ключем справи тієї
    самої лінії, новішої версії й не бідніша (`NOT_POORER`). Інакше: запис з
    `prefer: reader` (до кроку Б тут жив лише читач) — ховається частина;
    без `prefer` (під ключем уже жила частина) — живуть обидві."""
    _krok_b(space, reader_model=reader_model, film_words=film_words, reader_words=reader_words,
            prefer=prefer)
    assert OW.hidden("anrm_134_2_448") == hid_r
    assert OW.hidden("p448") == hid_p
    assert OW.hidden("f51") == ALL_P            # плівку ховає заява частини, як завжди


@pytest.mark.parametrize("reader_model", ["pysar_cyr_v19.pt", "pysar_cyr_v31.pt"])
def test_krok_b_bez_chastyny_zhyvut_oboie(space: Path, reader_model: str) -> None:
    """Частини під ключем справи ще немає, запис без `prefer`: таблиця плівку
    НЕ ховає (як ховала б звичайна декларація читачем тієї самої лінії й не
    старшої версії, v31 = v31) і читача теж — живуть обидва (дубль, не втрата)."""
    _krok_b(space, part=False, prefer="", reader_model=reader_model)
    assert OW.hidden("f51") == frozenset()
    assert OW.hidden("anrm_134_2_448") == frozenset()


def test_krok_b_bez_chastyny_prefer_khovaie_plivku(space: Path) -> None:
    """Частини ще немає, запис з `prefer: reader` — плівку ховає читач, як
    стара декларація (видимість до `--add-part` така сама, як до кроку Б)."""
    _krok_b(space, part=False)
    assert OW.hidden("f51") == ALL_P
    assert OW.hidden("anrm_134_2_448") == frozenset()


def test_krok_b_chastyna_pid_inshym_kliuchem_ne_rakhuietsia(space: Path) -> None:
    """Текст плівки під ЧУЖИМ ключем (частина 447) читача не ховає: умова
    «під ключем справи»."""
    _krok_b(space, part=False)
    p = frames(space, "anrm_134/op2-spr-447", 0)
    _side(p, shifra="ANRM 134-2-447", dgs="005783051",
          split_from={"dir": "data/raw/anrm_134/film-005783051",
                      "first": "0001.jpg", "last": "0004.jpg"})
    _run(space, "p447", p, _names(4), key="ANRM/134/2/447")
    _fresh()
    assert OW.hidden("anrm_134_2_448") == frozenset()
    assert OW.hidden("p447") is None


def test_krok_b_zapys_skhovyshcha_storinok_ne_khovaietsia(space: Path) -> None:
    """Сторінка читача з записом сховища сторінок (вердикт, нотатка) не
    ховається — на цьому кадрі ховається частина; запис на сторінці частини
    ховати не дає її саму."""
    _krok_b(space)
    pf = OW._pagestore_file(K448)
    pf.parent.mkdir(parents=True, exist_ok=True)
    pf.write_text(json.dumps({"key": K448, "pages": {"frame_0003.jpg": {"scan": "frame_0003.jpg"}},
                              "records": [{"scans": ["0004.jpg"]}]}), encoding="utf-8")
    _fresh()
    # к.2 ↔ frame_0003 (запис): читача не сховано; частина не доведена — схована
    # (`prefer: reader`, як до кроку Б)
    # к.3 ↔ frame_0004: частина 0003 новіша — читача сховано
    # к.4: запис на сторінці частини 0004 — частина жива, читача frame_0005 сховано
    assert OW.hidden("anrm_134_2_448") == {"frame_0002", "frame_0004", "frame_0005"}
    assert OW.hidden("p448") == {"0002"}


def test_krok_b_linii_okremo(space: Path) -> None:
    """Дяк читача (v6) ховається Дяком частини (v16), Писар — Писарем."""
    _krok_b(space, diak_reader="diak_v6", diak_part="diak_v16")
    for st in ("0001", "0002", "0003", "0004"):
        _txt(space, "p448-diak", st, 10)
    _fresh()
    assert OW.hidden("anrm_134_2_448-diak") == ALL_R
    assert OW.hidden("anrm_134_2_448") == ALL_R
    assert OW.hidden("p448-diak") == frozenset()


def test_krok_b_nezistavlenyi_kadr_lyshaietsia_podviinym(space: Path) -> None:
    """Запис без `prefer`: кадри частини поза таблицею (к.2, к.4) живі поруч із
    читачем (його сторінку кадру не зіставлено) — аудит лічить їх дублями."""
    from nyshporka.search import store as ST

    _krok_b(space, align={"1": "frame_0002", "3": "frame_0004"}, prefer="")
    assert OW.hidden("anrm_134_2_448") == {"frame_0002", "frame_0004"}
    assert OW.hidden("p448") == frozenset()
    list(ST.ensure_all(["anrm_134_2_448", "p448", "f51"]))
    d = OW.audit()
    assert d["align"]["poza_tablytseiu"] == 2
    assert d["classes"][OW.A_TWO] == 2
    assert d["classes"][OW.A_POZA] == 0


def test_krok_b_poza_tablytseiu_khovaie_chastynu(space: Path) -> None:
    """Рецензія, п. 1: запис з `prefer: reader` — на кадрах проміжку поза
    таблицею (к.2, к.4) читач декларацією лишається, як до кроку Б, а сторінку
    частини сховано; аудит лічить ці кадри окремим класом, не `odyn`. Запис
    сховища на сторінці частини поза таблицею — частина жива (дубль)."""
    from nyshporka.search import store as ST

    _krok_b(space, align={"1": "frame_0002", "3": "frame_0004"})
    assert OW.hidden("p448") == {"0002", "0004"}
    assert OW.hidden("anrm_134_2_448") == {"frame_0002", "frame_0004"}
    list(ST.ensure_all(["anrm_134_2_448", "p448", "f51"]))
    d = OW.audit()
    assert d["classes"][OW.A_POZA] == 2
    assert d["classes"][OW.A_ODYN] == 2
    assert d["classes"][OW.A_TWO] == 0
    assert d["align"][OW.AL_OFF] == 2
    assert d["align"]["poza_tablytseiu"] == 0
    pf = OW._pagestore_file(K448)
    pf.parent.mkdir(parents=True, exist_ok=True)
    pf.write_text(json.dumps({"key": K448, "notes": [{"page": "0004.jpg", "text": "звірено"}]}),
                  encoding="utf-8")
    _fresh()
    assert OW.hidden("p448") == {"0002"}
    d = OW.audit()
    assert d["classes"][OW.A_POZA] == 1
    assert d["classes"][OW.A_TWO] == 1


def test_krok_b_poza_tablytseiu_lyshe_rodyny_chytacha(space: Path) -> None:
    """Поза таблицею частина ховається лише в родинах, які має читач (як стара
    декларація): голос Дяка частини, якого в читача немає, живе."""
    _krok_b(space, align={"1": "frame_0002"}, diak_part="diak_cyr_v16.safetensors")
    assert OW.hidden("p448") == {"0002", "0003", "0004"}
    assert OW.hidden("p448-diak") == frozenset()


@pytest.mark.parametrize(("entry", "msg"), [
    ({"align": {"1": "frame_0002", "2": "frame_0002"}}, "1:1"),
    ({"align": {"9": "frame_0002"}}, "поза проміжком"),
    ({"align": {"1": "frame_0002"}, "prefer": "film"}, "разом з align"),
    ({"align": {"1": "frame_0002"}, "reader": ""}, "align без reader"),
    ({"align": ["frame_0002"]}, "align мусить бути об'єктом"),
])
def test_krok_b_validate_align(space: Path, entry: dict[str, Any], msg: str) -> None:
    rec = {"dgs": "005783051", "from": 1, "to": 4, "key": K448, "reader": "anrm_134_2_448",
           "why": "текст", **entry}
    assert any(msg in e for e in OW.validate_reels({"coverage": [rec]}))
    decl = space / "d.json"
    decl.write_text(json.dumps({"coverage": [rec]}), encoding="utf-8")
    with pytest.raises(OW.OwnersError):
        OW.declare(decl)


def test_krok_b_1do1_cherez_dva_zapysy_odnogo_chytacha(space: Path) -> None:
    """Дві котушки одного читача (211-19-13 на 005610495 і 005610496): та сама
    сторінка читача в двох записах — відмова."""
    base = {"key": K448, "reader": "anrm_134_2_448", "why": "текст", "from": 1, "to": 4}
    errs = OW.validate_reels({"coverage": [
        {**base, "dgs": "005783051", "align": {"1": "frame_0002"}},
        {**base, "dgs": "005783052", "align": {"2": "frame_0002"}}]})
    assert any("1:1" in e for e in errs)


def test_krok_b_drop_run_chytacha_lyshe_z_dokazom(space: Path) -> None:
    """П. 4: читача знімає `--drop-run` лише тоді, коли КОЖНУ його сторінку
    сховала новіша не бідніша сторінка частини; частину — не знімає ніколи."""
    _krok_b(space)
    with pytest.raises(OW.OwnersError, match="живих сторінок 1"):
        OW.drop_run("anrm_134_2_448", dry_run=True)
    with pytest.raises(OW.OwnersError, match="не читання плівки"):
        OW.drop_run("p448", dry_run=True)
    # сторінку поза таблицею прибрано з читача — тепер усе доведено
    run = space / "reports" / "htr" / "anrm_134_2_448"
    os.remove(run / "frame_0001.txt")
    meta = json.loads((run / "_htr_meta.json").read_text(encoding="utf-8"))
    meta["pages"].pop("frame_0001.jpg")
    (run / "_htr_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    _fresh()
    got = OW.drop_run("anrm_134_2_448", dry_run=True)
    assert got["reader"] and got["pages"] == 4
    assert run.is_dir()
    OW.drop_run("anrm_134_2_448")
    assert not run.exists()


def test_krok_b_drop_run_chytacha_rivna_versiia_vidmovliaie(space: Path) -> None:
    _krok_b(space, reader_model="pysar_cyr_v31.pt")
    with pytest.raises(OW.OwnersError, match="живих сторінок"):
        OW.drop_run("anrm_134_2_448", dry_run=True)


def test_krok_b_touched_i_stor(space: Path) -> None:
    """Розкладка плівки торкає й читача (стор переписує його живими сторінками);
    у сторі читач лежить лише сторінкою поза таблицею."""
    from nyshporka.search import store as ST

    film = _krok_b(space)
    assert "anrm_134_2_448" in OW.touched_runs(film)
    list(ST.ensure_all(["anrm_134_2_448", "p448", "f51"]))
    got = OW._store_pages(["anrm_134_2_448", "p448", "f51"])
    assert got["anrm_134_2_448"] == {"frame_0001"}
    assert got["p448"] == ALL_P
    assert got.get("f51", set()) == set()


@pytest.mark.parametrize(("prefer", "reader_model", "reader_words", "two", "verdict"), [
    ("reader", "pysar_cyr_v19.pt", 10, 0, "chytach_skhovano"),
    ("reader", "pysar_cyr_v31.pt", 10, 0, "chastyna_skhovano"),
    ("reader", "pysar_cyr_v31.pt", 8, 0, "chastyna_skhovano"),
    ("", "pysar_cyr_v31.pt", 10, 4, "oba_zhyvi"),
    ("reader", "pysar_cyr.pt", 10, 4, "versiia_nevidoma"),
])
def test_krok_b_audyt(space: Path, prefer: str, reader_model: str, reader_words: int, two: int,
                      verdict: str) -> None:
    """П. 5: аудит бачить читача на кадрі таблиці; кожен (кадр, родина) у
    зіставленому проміжку — рівно одне живе читання, коли правило розвело;
    інакше — `dva_plius` (дубль лічиться, не губиться)."""
    from nyshporka.search import store as ST

    _krok_b(space, reader_model=reader_model, reader_words=reader_words, prefer=prefer)
    list(ST.ensure_all(["anrm_134_2_448", "p448", "f51"]))
    d = OW.audit()
    assert d["classes"][OW.A_TWO] == two
    assert d["classes"][OW.A_ODYN] == 4 - two
    assert d["classes"][OW.A_NONE] == 0
    assert d["classes"][OW.A_CASES] == 0
    assert d["align"]["frames"] == 4
    assert d["align"][verdict] == 4
    assert d["store_mismatch"] == 0


@pytest.mark.parametrize(("prefer", "two"), [("", 4), ("reader", 0)])
def test_krok_b_audyt_bez_chastyny(space: Path, prefer: str, two: int) -> None:
    """Таблиця є, частини під ключем ще немає: без `prefer` плівка й читач живі —
    дубль; з `prefer: reader` плівку ховає читач, як стара декларація."""
    _krok_b(space, part=False, prefer=prefer)
    d = OW.audit()
    assert d["classes"][OW.A_TWO] == two
    assert d["classes"][OW.A_ODYN] == 4 - two
    assert d["align"]["frames"] == 4
    assert d["align"][OW.AL_READER] == 0


def test_krok_b_kesh_bachyt_skhovyshche_storinok(space: Path) -> None:
    """Запис сховища сторінок з'явився після обчислення — кеш сховного не
    бреше: сторінка читача знову жива (залежність `file:`)."""
    _krok_b(space)
    assert "frame_0003" in OW.hidden("anrm_134_2_448")
    pf = OW._pagestore_file(K448)
    pf.parent.mkdir(parents=True, exist_ok=True)
    pf.write_text(json.dumps({"key": K448, "pages": {"frame_0003.jpg": {}}}), encoding="utf-8")
    OW.forget()
    assert "frame_0003" not in OW.hidden("anrm_134_2_448")


def test_krok_b_zapys_na_chastyni_pry_rivnii_versii(space: Path) -> None:
    """Версії рівні (читач лишається), а на сторінці частини є запис сховища
    сторінок — її не ховають: живуть обидві на цьому кадрі."""
    _krok_b(space, reader_model="pysar_cyr_v31.pt")
    pf = OW._pagestore_file(K448)
    pf.parent.mkdir(parents=True, exist_ok=True)
    pf.write_text(json.dumps({"key": K448, "notes": [{"page": "0002.jpg", "text": "звірено"}]}),
                  encoding="utf-8")
    _fresh()
    assert OW.hidden("p448") == {"0001", "0003", "0004"}
    assert OW.hidden("anrm_134_2_448") == frozenset()


def test_krok_b_obydvi_porozhni_ne_khovaiutsia(space: Path) -> None:
    """Читач новіший, обидві сторінки порожні, запис без `prefer` — ховати
    нічого: живуть обидві."""
    _krok_b(space, reader_model="pysar_cyr_v40.pt", film_words=0, reader_words=0, prefer="")
    assert OW.hidden("p448") == frozenset()
    assert OW.hidden("anrm_134_2_448") == frozenset()


def test_krok_b_1do1_zakhyst_povz_declare(space: Path) -> None:
    """`reels.json` поправлено рукою повз `declare`: сторінку читача віддано
    двом кадрам — обидва кадри з таблиці знято, нічого не ховається."""
    _krok_b(space, align={"1": "frame_0002", "2": "frame_0003"})
    path = OW.reels_path()
    data = json.loads(path.read_text(encoding="utf-8"))
    data["coverage"][0]["align"] = {"1": "frame_0002", "2": "frame_0002", "3": "frame_0004"}
    path.write_text(json.dumps(data), encoding="utf-8")
    _fresh()
    assert OW.hidden("anrm_134_2_448") == {"frame_0004"}


def test_krok_b_add_part_kladet_plivku_pid_kliuch(space: Path) -> None:
    """П. 2: `split.add_part` кладе текст плівки к.1–4 під ключ справи (без
    перерозкладки): частина ховає плівку, новіша частина — читача; нічого не
    стерто; `undo` знімає частину й повертає як було."""
    from nyshporka.cases import split as SPL

    film = _krok_b(space, part=False)
    for n in range(1, 5):
        _txt(space, "f51", f"{n:04d}", 10)
    _fresh()
    pl = SPL.add_plan(film, ("448", "0001.jpg", "0004.jpg"))
    assert pl.parts[0].key == K448 and pl.parts[0].runs == {"f51": pl.parts[0].runs["f51"]}
    got = SPL.add_part(film, ("448", "0001.jpg", "0004.jpg"), rebuild=False)
    _fresh()
    part_run = pl.parts[0].runs["f51"]
    assert got["added"] == K448
    assert OW.hidden("f51") == ALL_P
    assert OW.hidden("anrm_134_2_448") == ALL_R
    assert OW.hidden(part_run) == frozenset()
    assert (space / "reports/htr/f51/0001.txt").is_file()            # плівку не стерто
    side = json.loads((film / "_source.json").read_text(encoding="utf-8"))
    assert K448 in side["split_into"]
    with pytest.raises(SPL.SplitError, match="уже серед частин"):
        SPL.add_plan(film, ("448", "0001.jpg", "0004.jpg"))
    SPL.undo(film, rebuild=False)
    _fresh()
    assert not (space / "reports/htr" / part_run).exists()
    assert OW.hidden("anrm_134_2_448") == frozenset()
    # позначка, що була до доданої частини, повернулась
    assert json.loads((film / "_source.json").read_text(encoding="utf-8"))["split_into"] == [
        "ANRM/134/2/447"]


def test_krok_b_add_part_zainiata_kanonichna_teka(space: Path) -> None:
    """Канонічна тека справи — тека читача з іншої зйомки (junction `anrm_211`):
    частина лягає в `<тека>_f<dgs>`, прогін — під своїм іменем."""
    from nyshporka.cases import split as SPL

    film = _krok_b(space, part=False)
    other = frames(space, "anrm_134/op2-spr-448", 0)
    _side(other, shifra="ANRM 134-2-448")
    (other / "0001.jpg").write_bytes(b"inshyi kadr")
    _fresh()
    pl = SPL.add_plan(film, ("448", "0001.jpg", "0004.jpg"))
    assert pl.parts[0].dir is not None and pl.parts[0].dir.name == "op2-spr-448_f005783051"
    assert any(code == "dir_suffix" for code, _t in pl.warnings)


def test_krok_b_add_part_chuzhyi_kadr_vidmova(space: Path) -> None:
    """Кадри вже має читання ІНШОЇ справи — відмова (`refuse_overlap`)."""
    from nyshporka.cases import split as SPL

    film = _krok_b(space, part=False)
    p = frames(space, "anrm_134/op2-spr-447", 0)
    _side(p, shifra="ANRM 134-2-447", dgs="005783051",
          split_from={"dir": "data/raw/anrm_134/film-005783051",
                      "first": "0001.jpg", "last": "0002.jpg"})
    _run(space, "p447", p, _names(2), key="ANRM/134/2/447")
    _fresh()
    with pytest.raises(SPL.SplitError):
        SPL.add_plan(film, ("448", "0001.jpg", "0004.jpg"))



def test_krok_b_sync_vidpuskaie_tu_samu_spravu_z_align(space: Path) -> None:
    """`held_same_key`: прогін теки під ключем, який живо читано деінде,
    `--sync` утримує; таблиця `align` на цю пару (котушка, ключ) — звірку
    зроблено, прогін не утримується."""
    _krok_b(space)
    idx = OW.index(fresh=True)
    rs = OW.runs(idx)
    assert OW._same_key_held(idx, rs, ["p448"]) == []
    decl = space / "d.json"
    data = json.loads(decl.read_text(encoding="utf-8"))
    data["coverage"][0]["align"] = {}
    OW.reels_path().write_text(json.dumps(data), encoding="utf-8")
    _fresh()
    idx = OW.index(fresh=True)
    rs = OW.runs(idx)
    got = OW._same_key_held(idx, rs, ["p448"])
    assert [g["run"] for g in got] == ["p448"]
    assert got[0]["readers"] == ["anrm_134_2_448"]


def test_krok_b_znamennyk_i_paket(space: Path) -> None:
    """П. 6: знаменник пошуку справи (`unique_pages` з `runs_for_scope`) не
    падає від того, що читача частково замінила частина; пакет справи везе
    кожен аркуш лише раз (сховані сторінки читача — ні), а читач, замінений
    цілком, не їде."""
    from nyshporka import htr_store as S
    from nyshporka.share import publish as PUB

    _krok_b(space)
    S._RUNS_CACHE = None
    got = S.runs_for_scope(K448)
    rows = {r["name"]: r for r in got["rows"]}
    assert rows["anrm_134_2_448"]["pages_done"] == 1          # жива — frame_0001
    assert rows["anrm_134_2_448"]["pages_cover"] == 5         # + 4 замінені
    assert S.unique_pages(got["rows"]) == 5                   # як до кроку Б: 5 стор. читача
    dirs, _info = PUB.resolve_runs(K448)
    by = {d.name: d for d in dirs}
    assert {p.stem for p in by["anrm_134_2_448"].glob("*.txt")} == {"frame_0001"}
    assert {p.stem for p in by["p448"].glob("*.txt")} == ALL_P
    meta = json.loads((by["anrm_134_2_448"] / "_htr_meta.json").read_text(encoding="utf-8"))
    assert set(meta["pages"]) == {"frame_0001.jpg"}
    # оригінал читача не чіпали
    assert len(list((space / "reports/htr/anrm_134_2_448").glob("*.txt"))) == 5


def test_krok_b_paket_chytach_zaminenyi_tsilkom(space: Path) -> None:
    from nyshporka.share import publish as PUB

    _krok_b(space)
    run = space / "reports" / "htr" / "anrm_134_2_448"
    os.remove(run / "frame_0001.txt")
    meta = json.loads((run / "_htr_meta.json").read_text(encoding="utf-8"))
    meta["pages"].pop("frame_0001.jpg")
    (run / "_htr_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    _fresh()
    dirs, _info = PUB.resolve_runs(K448)
    names = {d.name for d in dirs}
    # повністю схований прогін уже в переліку справи не живе (`_mark_film`)
    assert "anrm_134_2_448" not in names
    assert "p448" in names


def test_krok_b_whatis_i_manifest(space: Path) -> None:
    """П. 6: картка справи (`text whatis`) бачить у сторі лише живі сторінки
    кожного прогону під ключем; маніфест пакета рахує сторінки декоду без
    схованих (читач 1 жива + частина 4 = Писар двох версій, максимум — 4)."""
    from nyshporka.search import store as ST
    from nyshporka.search import textops as TO
    from nyshporka.share import publish as PUB

    _krok_b(space)
    list(ST.ensure_all(["anrm_134_2_448", "p448", "f51"]))
    card = TO.whatis(K448)
    runs = {r["run"]: r for r in card["runs"]}
    assert runs["anrm_134_2_448"]["pages"] == 1
    assert runs["p448"]["pages"] == 4
    m, run_dirs, _frames, _details = PUB.build_manifest(K448)
    assert {d.name for d in run_dirs} == {"anrm_134_2_448", "p448"}
    assert m.decode["pages"] == 4


def test_krok_b_add_part_tsei_samyi_kliuch_vidmova(space: Path) -> None:
    """Кадри вже заявляє частина під тим самим ключем (прогін ще superseded):
    друга частина того самого тексту — відмова, порада `--sync`."""
    from nyshporka.cases import split as SPL

    film = _krok_b(space)
    meta_f = space / "reports/htr/p448/_htr_meta.json"
    m = json.loads(meta_f.read_text(encoding="utf-8"))
    m["superseded"] = True
    meta_f.write_text(json.dumps(m), encoding="utf-8")
    side = json.loads((film / "_source.json").read_text(encoding="utf-8"))
    side["split_into"] = ["ANRM/134/2/447"]
    (film / "_source.json").write_text(json.dumps(side), encoding="utf-8")
    _fresh()
    with pytest.raises(SPL.SplitError, match="тим самим ключем"):
        SPL.add_plan(film, ("448", "0001.jpg", "0004.jpg"))


def _starsha_chastyna(space: Path, *, old_model: str = "pysar_cyr_v29.pt",
                      join: bool = False) -> Path:
    """Плівка 005783051 (Писар v31, 4 кадри) і СТАРША частина тієї самої справи
    448 з іншої розкладки (`bess/…/op2-spr-448`, прогін `op2-spr-448`, v29)."""
    film = frames(space, "anrm_134/film-005783051", 4)
    _side(film, dgs="005783051", shifra="ANRM 134-2-film005783051")
    _run(space, "f51", film, _names(4))
    for n in range(1, 5):
        _txt(space, "f51", f"{n:04d}", 10)
    old = frames(space, "bess/anrm_134/op2-spr-448", 0)
    if join:
        names = [f"{i:04d}_005783051_{i:04d}.jpg" for i in range(1, 5)]
        for n in names:
            (old / n).write_bytes(b"x")
        _side(old, shifra="ANRM 134-2-448",
              join_from=[{"dir": "data/raw/anrm_134/film-005783051", "film": "005783051",
                          "first": "0001.jpg", "last": "0004.jpg"}])
    else:
        names = _names(4)
        _side(old, shifra="ANRM 134-2-448", dgs="005783051",
              split_from={"dir": "data/raw/anrm_134/film-005783051",
                          "first": "0001.jpg", "last": "0004.jpg"})
    _run(space, "op2-spr-448", old, names, key=K448, model=old_model, updated="2026-11-01")
    for n in names:
        _txt(space, "op2-spr-448", Path(n).stem, 10)
    _fresh()
    return film


def test_add_part_starsha_chastyna_postupaietsia(space: Path) -> None:
    """Варіант «А» (08.12): кадри справи вже заявляє частина СТАРШОЇ розкладки (v29),
    а плівка новіша (v31). Частина лягає під ключ справи прогоном з хвостом котушки
    (канонічне ім'я зайняте старшим читанням), змагання тек справи ховає старшу —
    в пошуку одне, новіше читання; нічого не стерто."""
    from nyshporka.cases import split as SPL

    film = _starsha_chastyna(space)
    pl = SPL.add_plan(film, ("448", "0001.jpg", "0004.jpg"))
    codes = {c for c, _t in pl.warnings}
    assert {"older_reading", "run_suffix"} <= codes
    new = pl.parts[0].runs["f51"]
    assert new == "op2-spr-448_f005783051" and pl.parts[0].dir is not None
    assert pl.parts[0].dir.name == "op2-spr-448_f005783051"
    SPL.add_part(film, ("448", "0001.jpg", "0004.jpg"), rebuild=False)
    _fresh()
    assert OW.hidden("op2-spr-448") == ALL_P
    assert not (OW.hidden(new) or set())
    assert OW.hidden("f51") == ALL_P
    assert (space / "reports/htr/op2-spr-448/0001.txt").is_file()


def test_add_part_starsha_vyrizka_obkhodu_khovaietsia(space: Path) -> None:
    """Вирізка обходу тієї самої справи (тека-котушка `sektor/…_d2-448`, v29, без
    заяви розкладки): частина лягає, змагання тек справи ховає вирізку."""
    from nyshporka.cases import split as SPL

    film = frames(space, "anrm_134/film-005783051", 4)
    _side(film, dgs="005783051", shifra="ANRM 134-2-film005783051")
    _run(space, "f51", film, _names(4))
    for n in range(1, 5):
        _txt(space, "f51", f"{n:04d}", 10)
    vyr = frames(space, "sektor/2233033_d2-448", 0)
    for n in ("0002.jpg", "0003.jpg"):
        (vyr / n).write_bytes(b"x")
    _side(vyr, shifra="ANRM 134-2-448", dgs="005783051")
    _run(space, "2233033_d2-448", vyr, ["0002.jpg", "0003.jpg"], key=K448,
         model="pysar_cyr_v29.pt", updated="2026-11-01")
    for n in ("0002", "0003"):
        _txt(space, "2233033_d2-448", n, 10)
    _fresh()
    pl = SPL.add_plan(film, ("448", "0001.jpg", "0004.jpg"))
    new = pl.parts[0].runs["f51"]
    SPL.add_part(film, ("448", "0001.jpg", "0004.jpg"), rebuild=False)
    _fresh()
    assert OW.hidden("2233033_d2-448") == {"0002", "0003"}
    assert not (OW.hidden(new) or set())


def test_add_part_osvizhuie_chastynu_tiiei_zh_plivky(space: Path) -> None:
    """Освіження (ф.205, 08.12): плівку розкладено на частини БЕЗ тексту, частину
    прочитано окремо (v28), пізніше плівку прочитано новішою (v31). Справа вже серед
    частин плівки, але її читання старше — нова тека `…_f<котушка>` лягає поряд,
    стара ховається змаганням; `--undo-part` знімає нову, ключ лишається в
    `split_into` (там стоїть стара частина)."""
    from nyshporka.cases import split as SPL

    film = frames(space, "anrm_134/film-005783051", 4)
    _side(film, dgs="005783051", shifra="ANRM 134-2-film005783051")
    _fresh()
    SPL.split(film, [("448", "0001.jpg", "0002.jpg"), ("447", "0003.jpg", "0004.jpg")],
              rebuild=False)
    old = space / "data/raw/anrm_134/op2-spr-448"
    assert old.is_dir()
    _run(space, "op2-spr-448", old, _names(2), key=K448, model="pysar_cyr_v28.pt",
         updated="2026-10-25")
    _run(space, "f51", film, _names(4))
    for run, k in (("op2-spr-448", 3), ("f51", 5)):
        for n in range(1, k):
            _txt(space, run, f"{n:04d}", 10)
    _fresh()
    assert OW.hidden("f51") == {"0001", "0002"}       # плівку ховає частина v28
    pl = SPL.add_plan(film, ("448", "0001.jpg", "0002.jpg"))
    new = pl.parts[0].runs["f51"]
    assert pl.parts[0].dir is not None and pl.parts[0].dir.name == "op2-spr-448_f005783051"
    SPL.add_part(film, ("448", "0001.jpg", "0002.jpg"), rebuild=False)
    _fresh()
    assert OW.hidden("op2-spr-448") == {"0001", "0002"}
    assert not (OW.hidden(new) or set())
    SPL.undo_part(film, K448, rebuild=False)
    _fresh()
    assert not (space / "reports/htr" / new).exists()
    assert not (OW.hidden("op2-spr-448") or set())
    side = json.loads((film / "_source.json").read_text(encoding="utf-8"))
    assert K448 in side["split_into"]


def test_add_part_tsia_sama_chastyna_bez_starshoho_vidmova(space: Path) -> None:
    """Справа серед частин, а читання частини НЕ старше (v31 = v31) — відмова, як була."""
    from nyshporka.cases import split as SPL

    film = frames(space, "anrm_134/film-005783051", 4)
    _side(film, dgs="005783051", shifra="ANRM 134-2-film005783051")
    _fresh()
    SPL.split(film, [("448", "0001.jpg", "0002.jpg"), ("447", "0003.jpg", "0004.jpg")],
              rebuild=False)
    _run(space, "op2-spr-448", space / "data/raw/anrm_134/op2-spr-448", _names(2), key=K448)
    _run(space, "f51", film, _names(4))
    _fresh()
    with pytest.raises(SPL.SplitError):
        SPL.add_plan(film, ("448", "0001.jpg", "0002.jpg"))


def test_add_part_druhe_osvizhennia_ne_v_teku_starshoho(space: Path) -> None:
    """Рецензія 08.12, п. 1: після доданої `…_f<котушка>` плівка дістає v32 —
    друге освіження не кладе прогін у теку першої доданої частини."""
    from nyshporka.cases import split as SPL

    film = _starsha_chastyna(space)
    SPL.add_part(film, ("448", "0001.jpg", "0004.jpg"), rebuild=False)
    _run(space, "f51b", film, _names(4), model="pysar_cyr_v32.pt")
    _fresh()
    with pytest.raises(SPL.SplitError, match="старшого читання"):
        SPL.add_plan(film, ("448", "0001.jpg", "0004.jpg"))


def test_add_part_osvizhennia_nese_lyshe_novishe(space: Path) -> None:
    """Рецензія 08.12, п. 4 і 2: додана частина канонічною текою (v31), плівка дістає
    v32 — освіження несе лише v32 (не друга копія v31) у `…_f<котушка>`; `--undo-part`
    з двома доданими частинами одного ключа знімає новішу."""
    from nyshporka.cases import split as SPL

    film = frames(space, "anrm_134/film-005783051", 4)
    _side(film, dgs="005783051", shifra="ANRM 134-2-film005783051")
    _run(space, "f51", film, _names(4))
    _fresh()
    SPL.add_part(film, ("448", "0001.jpg", "0004.jpg"), rebuild=False)
    first = space / "data/raw/anrm_134/op2-spr-448"
    assert first.is_dir()
    _run(space, "f51b", film, _names(4), model="pysar_cyr_v32.pt")
    _fresh()
    pl = SPL.add_plan(film, ("448", "0001.jpg", "0004.jpg"))
    assert set(pl.parts[0].runs) == {"f51b"}
    assert pl.parts[0].dir is not None and pl.parts[0].dir != first
    SPL.add_part(film, ("448", "0001.jpg", "0004.jpg"), rebuild=False)
    _fresh()
    new = pl.parts[0].runs["f51b"]
    assert not (OW.hidden(new) or set())
    assert OW.hidden("op2-spr-448") == ALL_P
    SPL.undo_part(film, K448, rebuild=False)
    _fresh()
    assert not (space / "reports/htr" / new).exists()
    assert (space / "reports/htr/op2-spr-448").is_dir() and first.is_dir()
    assert not (OW.hidden("op2-spr-448") or set())


@pytest.mark.parametrize("kliuch", ["", "ANRM/134/2/film005783051"])
def test_add_part_pretendent_inshyi_kliuch_vidmova(space: Path, kliuch: str) -> None:
    """Рецензія 08.12, п. 3: тека справи заявляє кадри, але її прогін без ключа —
    змагання тек справи його не побачить, отже додавати не можна."""
    from nyshporka.cases import split as SPL

    film = frames(space, "anrm_134/film-005783051", 4)
    _side(film, dgs="005783051", shifra="ANRM 134-2-film005783051")
    _run(space, "f51", film, _names(4))
    old = frames(space, "bess/anrm_134/op2-spr-448", 0)
    for n in _names(4):
        (old / n).write_bytes(b"x")
    _side(old, shifra="ANRM 134-2-448", dgs="005783051",
          split_from={"dir": "data/raw/anrm_134/film-005783051",
                      "first": "0001.jpg", "last": "0004.jpg"})
    _run(space, "op2-spr-448", old, _names(4), key=kliuch, model="pysar_cyr_v29.pt")
    _fresh()
    with pytest.raises(SPL.SplitError, match="змагання тек справи його не побачить"):
        SPL.add_plan(film, ("448", "0001.jpg", "0004.jpg"))


def test_refresh_osvizhuie_parу_z_audytu(space: Path) -> None:
    """`cases refresh` (08.12): аудит бачить новіше читання плівки, сховане під
    старшою частиною (`sprava_starsha`), план називає пару, застосування кладе
    частину поряд — після нього клас порожній, старе сховано, нове живе."""
    from nyshporka.cases import split as SPL

    _starsha_chastyna(space)
    aud = OW.audit()
    st = aud["sprava_starsha"]
    assert st["pages"] > 0 and [e["key"] for e in st["pary"]] == [K448]
    plan = SPL.refresh(dry_run=True)
    assert plan["ok"] == 1 and plan["rows"][0]["first"] == "0001.jpg"         and plan["rows"][0]["last"] == "0004.jpg"
    assert not (space / "reports/htr/op2-spr-448_f005783051").exists()   # план не пише
    got = SPL.refresh(dry_run=False)
    assert [d["key"] for d in got["done"]] == [K448]
    _fresh()
    assert OW.hidden("op2-spr-448") == ALL_P
    assert not (OW.hidden("op2-spr-448_f005783051") or set())
    assert OW.audit()["sprava_starsha"]["pages"] == 0
    again = SPL.refresh(dry_run=True)
    assert again["pairs"] == 0


def test_auto_refresh_pislia_indeksu_plivky(space: Path) -> None:
    """Автоматика (08.12): індекс прогону плівки сам освіжає частини її котушки;
    прогін не плівки — нічого не робить."""
    from nyshporka.ops_text import auto_refresh

    _starsha_chastyna(space)
    assert auto_refresh(["op2-spr-448"]) == {"reels": 0}
    got = auto_refresh(["f51"])
    assert got["done"] == [K448] and got["refused"] == 0
    _fresh()
    assert OW.hidden("op2-spr-448") == ALL_P
    assert auto_refresh(["f51"])["done"] == []           # повтор — нічого


def test_refresh_zhyvyi_kadr_mizh_shmatkamy_vidmova(space: Path) -> None:
    """Рецензія 08.12: склейка з двох шматків однієї плівки (1–2 і 5–6), кадри 3–4
    живі й нічиї. Частина 1..6 забрала б їх під ключ — `refresh` відмовляє, нічого
    не пише, плівка 3–4 лишається живою."""
    from nyshporka.cases import split as SPL

    film = frames(space, "anrm_134/film-005783051", 6)
    _side(film, dgs="005783051", shifra="ANRM 134-2-film005783051")
    _run(space, "f51", film, _names(6))
    for n in range(1, 7):
        _txt(space, "f51", f"{n:04d}", 10)
    old = frames(space, "anrm_134/op2-spr-448-joined", 0)
    names = ["0001_005783051_0001.jpg", "0002_005783051_0002.jpg",
             "0003_005783051_0005.jpg", "0004_005783051_0006.jpg"]
    for n in names:
        (old / n).write_bytes(b"x")
    _side(old, shifra="ANRM 134-2-448",
          join_from=[{"dir": "data/raw/anrm_134/film-005783051", "film": "005783051",
                      "first": "0001.jpg", "last": "0002.jpg"},
                     {"dir": "data/raw/anrm_134/film-005783051", "film": "005783051",
                      "first": "0005.jpg", "last": "0006.jpg"}])
    _run(space, "op2-spr-448-joined", old, names, key=K448, model="pysar_cyr_v29.pt",
         updated="2026-11-01")
    for n in names:
        _txt(space, "op2-spr-448-joined", Path(n).stem, 10)
    _fresh()
    assert OW.hidden("f51") == {"0001", "0002", "0005", "0006"}
    plan = SPL.refresh(dry_run=False)
    assert plan["ok"] == 0 and "живих кадрів" in plan["rows"][0]["error"]
    assert not plan.get("done")
    _fresh()
    assert OW.hidden("f51") == {"0001", "0002", "0005", "0006"}


def test_refresh_rivna_versiia_lyshaietsia_u_zvit(space: Path) -> None:
    """Рівна версія (той самий текст) — `refresh` не пише, пара у звіті з причиною."""
    from nyshporka.cases import split as SPL

    _starsha_chastyna(space, old_model="pysar_cyr_v31.pt")
    plan = SPL.refresh(dry_run=False)
    assert plan["ok"] == 0 and not plan.get("done")


def test_add_part_rivna_versiia_vidmova(space: Path) -> None:
    """Та сама версія — той самий текст двічі: відмова, як до варіанта «А»."""
    from nyshporka.cases import split as SPL

    film = _starsha_chastyna(space, old_model="pysar_cyr_v31.pt")
    with pytest.raises(SPL.SplitError, match="не старше за плівку"):
        SPL.add_plan(film, ("448", "0001.jpg", "0004.jpg"))


def test_add_part_starsha_skleika_khovaietsia_pokadrovo(space: Path) -> None:
    """Склейка 08.12: старша склейка (v29) з двох котушок; новіше читання є лише на
    одній (v31). Частина з цієї плівки лягає під ключ — склейку сховано на її
    кадрах, на кадрах другої котушки склейка жива; плівку сховано, нічого не стерто."""
    from nyshporka.cases import split as SPL

    film = frames(space, "anrm_134/film-005783051", 4)
    _side(film, dgs="005783051", shifra="ANRM 134-2-film005783051")
    _run(space, "f51", film, _names(4))
    other = frames(space, "anrm_134/film-005783052", 2)
    _side(other, dgs="005783052", shifra="ANRM 134-2-film005783052")
    old = frames(space, "anrm_134/op2-spr-448-joined", 0)
    names = [*(f"{i:04d}_005783051_{i:04d}.jpg" for i in range(1, 5)),
             *(f"{i + 4:04d}_005783052_{i:04d}.jpg" for i in range(1, 3))]
    for n in names:
        (old / n).write_bytes(b"x")
    _side(old, shifra="ANRM 134-2-448",
          join_from=[{"dir": "data/raw/anrm_134/film-005783051", "film": "005783051",
                      "first": "0001.jpg", "last": "0004.jpg"},
                     {"dir": "data/raw/anrm_134/film-005783052", "film": "005783052",
                      "first": "0001.jpg", "last": "0002.jpg"}])
    _run(space, "op2-spr-448-joined", old, names, key=K448, model="pysar_cyr_v29.pt",
         updated="2026-11-01")
    for n in [*_names(4)]:
        _txt(space, "f51", Path(n).stem, 10)
    for n in names:
        _txt(space, "op2-spr-448-joined", Path(n).stem, 10)
    _fresh()
    assert OW.hidden("f51") == ALL_P
    assert not (OW.hidden("op2-spr-448-joined") or set())
    plan = SPL.refresh(dry_run=True)
    assert plan["ok"] == 1 and plan["rows"][0]["key"] == K448
    SPL.refresh(dry_run=False)
    _fresh()
    new = [n for n in os.listdir(space / "reports/htr") if n.startswith("op2-spr-448_f") or
           n == "op2-spr-448"]
    assert new, os.listdir(space / "reports/htr")
    base = sorted(new)[0]
    assert not (OW.hidden(base) or set())
    gone = OW.hidden("op2-spr-448-joined") or set()
    assert gone == {Path(n).stem for n in names[:4]}          # лише кадри котушки 051
    assert OW.audit()["sprava_starsha"]["pages"] == 0
    assert (space / "reports/htr/op2-spr-448-joined").is_dir()


def test_krok_b_sync_pereindeksovuie_chytacha(space: Path) -> None:
    """Порядок міграції: стор уже має читача цілим, потім `--declare` таблиці
    `align` і частина — `--sync` переписує в сторі не лише плівку, а й читача
    (інакше в пошуку лишився б дубль до наступного `text index`)."""
    from nyshporka.search import store as ST

    _krok_b(space)
    decl = space / "d.json"
    data = json.loads(decl.read_text(encoding="utf-8"))
    bare = json.loads(json.dumps(data))
    bare["coverage"][0].pop("align")
    OW.reels_path().write_text(json.dumps(bare), encoding="utf-8")
    _fresh()
    list(ST.ensure_all(["anrm_134_2_448", "p448", "f51"]))
    assert OW._store_pages(["anrm_134_2_448"])["anrm_134_2_448"] == {
        f"frame_000{n}" for n in range(1, 6)}
    OW.reels_path().write_text(json.dumps(data), encoding="utf-8")
    _fresh()
    out = OW.sync()
    assert out["indexed"] >= 1
    got = OW._store_pages(["anrm_134_2_448", "p448"])
    assert got["anrm_134_2_448"] == {"frame_0001"}
    assert got["p448"] == ALL_P



def test_krok_b_superseded_chastyna_ne_khovaie_chytacha(space: Path) -> None:
    """Прогін частини з позначкою `superseded` (утриманий `--sync`) пошук не бере
    — отже й читача не замінює: читач живий цілим, поки позначку не знято."""
    _krok_b(space)
    meta_f = space / "reports/htr/p448/_htr_meta.json"
    m = json.loads(meta_f.read_text(encoding="utf-8"))
    m["superseded"] = True
    meta_f.write_text(json.dumps(m), encoding="utf-8")
    _fresh()
    assert OW.hidden("anrm_134_2_448") == frozenset()
    assert OW.live_pages("anrm_134_2_448") == {f"frame_000{n}" for n in range(1, 6)}
    # утримана частина — не частина запису: ні ролі (стор її не переписує), ні
    # «доказу» для --drop-run читача
    idx = OW.index(fresh=True)
    rs = OW.runs(idx)
    assert [OW._align_runs(r, idx, rs) for r in OW._align_recs(idx)] == [
        (["anrm_134_2_448"], [])]
    assert "p448" not in OW._align_roles(idx, rs)



def _rozkladena_plivka(space: Path) -> tuple[Path, Path, list[str]]:
    """Плівка 005783051 на 6 кадрів, розкладена: «-» к.1–4, справа 447 к.5–6;
    читач 448 з пулу й таблиця `align` к.1–4 (`prefer: reader`)."""
    from nyshporka.cases import split as SPL

    film = frames(space, "anrm_134/film-005783051", 6)
    _side(film, dgs="005783051", shifra="ANRM 134-2-film005783051")
    _run(space, "f51", film, _names(6))
    for n in range(1, 7):
        _txt(space, "f51", f"{n:04d}", 10)
    _fresh()
    SPL.split(film, [("-", "0001.jpg", "0004.jpg"), ("447", "0005.jpg", "0006.jpg")],
              rebuild=False)
    _fresh()
    j0 = json.loads((film / "_split.json").read_text(encoding="utf-8"))
    p0 = next(p for p in j0["parts"] if p.get("dir"))
    old_runs = list((p0.get("runs") or {}).values())
    out = space / "reports/htr/anrm_134_2_448"
    out.mkdir(parents=True)
    for i in range(1, 6):
        _txt(space, "anrm_134_2_448", f"frame_{i:04d}", 10)
    (out / "_htr_meta.json").write_text(json.dumps({
        "case_key": K448, "model": "pysar_cyr_v19.pt", "done": True, "updated": "2026-10-01",
        "pages": {f"frame_{i:04d}.jpg": {"lines": 1} for i in range(1, 6)}}), encoding="utf-8")
    decl = space / "d.json"
    decl.write_text(json.dumps({"coverage": [{
        "dgs": "005783051", "from": 1, "to": 4, "key": K448, "reader": "anrm_134_2_448",
        "prefer": "reader", "align": {str(n): f"frame_{n + 1:04d}" for n in range(1, 5)},
        "why": "t"}]}), encoding="utf-8")
    OW.declare(decl)
    _fresh()
    return film, space / p0["dir"], old_runs


def test_krok_b_undo_part_lyshe_dodana(space: Path) -> None:
    """Рецензія кроку Б, п. 5: `--undo-part` знімає ЛИШЕ додану частину — стара
    частина 447 (тека й прогін) лишається, решта «-», яку додана частина
    урізала, повертається, `split_into` — як був, стор знову має читача цілим.
    Повне `--undo` поруч зі старою розбивкою відмовляє."""
    from nyshporka.cases import split as SPL
    from nyshporka.search import store as ST

    film, old_dir, old_runs = _rozkladena_plivka(space)
    SPL.add_part(film, ("448", "0001.jpg", "0004.jpg"), rebuild=False)
    _fresh()
    j1 = json.loads((film / "_split.json").read_text(encoding="utf-8"))
    rest = [p for p in j1["parts"] if p.get("spr") == "-"]
    assert rest == []                                  # «-» к.1–4 цілком під частиною 448
    assert j1["parts"][-1]["key"] == K448 and j1["parts"][-1].get("added")
    assert OW.hidden("anrm_134_2_448") == {f"frame_000{n}" for n in range(2, 6)}
    list(ST.ensure_all(["anrm_134_2_448"]))
    assert OW._store_pages(["anrm_134_2_448"])["anrm_134_2_448"] == {"frame_0001"}
    with pytest.raises(SPL.SplitError, match="--undo-part"):
        SPL.undo(film, rebuild=False)
    with pytest.raises(SPL.SplitError, match="--undo-part"):
        SPL.undo_plan(film)
    got = SPL.undo_part(film, "448", rebuild=False)
    _fresh()
    assert got["undo_part"] == K448 and got["runs_removed"]
    assert old_dir.is_dir() and all((space / "reports/htr" / r).is_dir() for r in old_runs)
    j2 = json.loads((film / "_split.json").read_text(encoding="utf-8"))
    assert [(p["spr"], p["first"], p["last"]) for p in j2["parts"]] == [
        ("-", "0001.jpg", "0004.jpg"), ("447", "0005.jpg", "0006.jpg")]
    side = json.loads((film / "_source.json").read_text(encoding="utf-8"))
    assert side["split_into"] == ["ANRM/134/2/447"]
    assert OW.hidden("anrm_134_2_448") == frozenset()
    assert OW._store_pages(["anrm_134_2_448"])["anrm_134_2_448"] == {
        f"frame_000{n}" for n in range(1, 6)}
    # тепер повне зняття — знову можна
    SPL.undo(film, rebuild=False)
    assert not (film / "_split.json").exists()


def test_krok_b_undo_part_vidmova_chuzhoi(space: Path) -> None:
    """`--undo-part` старої (не доданої) частини не знімає."""
    from nyshporka.cases import split as SPL

    film, _old, _runs = _rozkladena_plivka(space)
    with pytest.raises(SPL.SplitError, match="доданої частини"):
        SPL.undo_part(film, "447", rebuild=False)


def test_krok_b_reshta_uriazuietsia_chastkovo() -> None:
    """Решта «-» к.1–6 і додана частина к.3–4: у журналі лишаються «-» к.1–2 і
    к.5–6, а сам запис «-» к.1–6 — у `rest_was` (для `--undo-part`)."""
    from nyshporka.cases import split as SPL

    names = [f"{i:04d}.jpg" for i in range(1, 7)]
    rest = {"spr": "-", "first": names[0], "last": names[5], "from": 1, "to": 6, "frames": 6,
            "dir": ""}
    other = {"spr": "447", "first": names[0], "last": names[0], "from": 1, "to": 1,
             "dir": "x/447"}
    p = SPL.Part(spr="448", first=names[2], last=names[3], names=names[2:4], pos=(3, 4))
    out, was, new = SPL._carve_rest([rest, other], p, names)
    assert was == [rest]
    assert [(e["from"], e["to"], e["first"], e["last"]) for e in new] == [
        (1, 2, "0001.jpg", "0002.jpg"), (5, 6, "0005.jpg", "0006.jpg")]
    assert other in out and rest not in out



def test_krok_b_paket_poza_tablytseiu_odyn_raz(space: Path) -> None:
    """Рецензія кроку Б, п. 9: кадри поза таблицею (к.2, к.4) пакет справи везе
    лише раз — сторінкою читача; сторінки частини там сховано й у пакет не
    йдуть. Кадри таблиці (к.1, к.3) — частиною (новіша), читача там немає."""
    from nyshporka import htr_store as S
    from nyshporka.share import publish as PUB

    _krok_b(space, align={"1": "frame_0002", "3": "frame_0004"})
    S._RUNS_CACHE = None
    dirs, _info = PUB.resolve_runs(K448)
    by = {d.name: d for d in dirs}
    assert {p.stem for p in by["p448"].glob("*.txt")} == {"0001", "0003"}
    assert {p.stem for p in by["anrm_134_2_448"].glob("*.txt")} == {
        "frame_0001", "frame_0003", "frame_0005"}
    meta = json.loads((by["p448"] / "_htr_meta.json").read_text(encoding="utf-8"))
    assert set(meta["pages"]) == {"0001.jpg", "0003.jpg"}



def test_krok_b_chytach_align_ne_dvichi_za_shyfroiu(space: Path) -> None:
    """Рецензія кроку Б, п. 3: на кадрі таблиці живе лише читач `align` (рівні
    версії — частину сховано); шифра проміжку (карта карток) веде до того самого
    ключа, де є ще одне повне читання з пулу. Читач `align` — уже читач кадру:
    шифра не додає другого, клас — `odyn`, не `dva_plius`."""
    from nyshporka.search import store as ST

    film = _krok_b(space, reader_model="pysar_cyr_v31.pt")
    side = json.loads((film / "_source.json").read_text(encoding="utf-8"))
    side["repo"] = "ANRM"
    (film / "_source.json").write_text(json.dumps(side), encoding="utf-8")
    (film / "_cards").mkdir()
    (film / "_cards" / "map.json").write_text(json.dumps([
        {"spr": "134-2-448", "first": "0001.jpg", "last": "0004.jpg"}]), encoding="utf-8")
    out = space / "reports/htr/a448pool"
    out.mkdir(parents=True)
    pages = [f"p{i:04d}.jpg" for i in range(1, 6)]
    for pg in pages:
        _txt(space, "a448pool", Path(pg).stem, 10)
    (out / "_htr_meta.json").write_text(json.dumps({
        "case_key": K448, "model": "pysar_cyr_v19.pt", "done": True, "updated": "2026-10-01",
        "pages": {pg: {"lines": 1} for pg in pages}}), encoding="utf-8")
    _fresh()
    assert OW.hidden("p448") == ALL_P
    list(ST.ensure_all(["anrm_134_2_448", "p448", "f51"]))
    d = OW.audit()
    assert d["align"][OW.AL_PART] == 4
    assert d["classes"][OW.A_TWO] == 0
    assert d["classes"][OW.A_ODYN] == 4



def test_krok_b_chastyna_poza_promizhkom_dubl_z_shyfroiu(space: Path) -> None:
    """Рецензія кроку Б, п. 1 (730 ключів): кадри частини поза проміжком запису
    (к.3–4; запис к.1–2), а шифра проміжку веде до того самого ключа з живим
    читачем — частина не «гасить» читача: це дубль, і аудит так і лічить."""
    from nyshporka.search import store as ST

    film = _krok_b(space, align={"1": "frame_0002", "2": "frame_0003"}, lo=1, hi=2)
    side = json.loads((film / "_source.json").read_text(encoding="utf-8"))
    side["repo"] = "ANRM"
    (film / "_source.json").write_text(json.dumps(side), encoding="utf-8")
    (film / "_cards").mkdir()
    (film / "_cards" / "map.json").write_text(json.dumps([
        {"spr": "134-2-448", "first": "0001.jpg", "last": "0004.jpg"}]), encoding="utf-8")
    _fresh()
    list(ST.ensure_all(["anrm_134_2_448", "p448", "f51"]))
    d = OW.audit()
    assert d["classes"][OW.A_TWO] == 2                # к.3, к.4: частина + читач
    assert d["classes"][OW.A_ODYN] == 2               # к.1, к.2: частина (читача сховано)



@pytest.mark.parametrize("reader_has_name", [False, True])
def test_krok_b_zapys_skhovyshcha_spilnoho_imeni_nalezhyt_chytachevi(
        space: Path, reader_has_name: bool) -> None:
    """Рецензія кроку Б, п. 2 (005783105 ↔ 134/2/745): запис сховища — за іменем
    сторінки під ключем справи. Коли читач має сторінку з тим самим ім'ям, що й
    частина («0002»), запис належить читачеві: частину він не захищає — вона
    ховається і на кадрі таблиці (к.2), і поза таблицею (к.4). Ім'я лише частини —
    її власний запис: тоді частина жива."""
    _krok_b(space, reader_model="pysar_cyr_v31.pt",
            align={"1": "frame_0002", "2": "frame_0003", "3": "frame_0004"})
    if reader_has_name:
        out = space / "reports/htr/anrm_134_2_448"
        meta = json.loads((out / "_htr_meta.json").read_text(encoding="utf-8"))
        for st in ("0002", "0004"):
            _txt(space, "anrm_134_2_448", st, 10)
            meta["pages"][f"{st}.jpg"] = {"lines": 1}
        (out / "_htr_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    pf = OW._pagestore_file(K448)
    pf.parent.mkdir(parents=True, exist_ok=True)
    pf.write_text(json.dumps({"key": K448, "pages": {}, "records": [
        {"scans": ["0002.jpg"]}, {"scans": ["0004.jpg"]}]}), encoding="utf-8")
    _fresh()
    if reader_has_name:
        assert OW.hidden("p448") == ALL_P
    else:
        assert OW.hidden("p448") == {"0001", "0003"}



def test_krok_b_undo_part_ne_rukhaie_notatky_chytacha(space: Path) -> None:
    """Проба живої міграції (005783105 ↔ 134/2/745): під ключем справи лежать
    нотатки сховища ЧИТАЧА з тими самими іменами, що й кадри частини. `--add-part`
    їх не чіпає, і `--undo-part` теж: після зняття вони там самі, під ключем
    плівки нічого не з'явилось."""
    from nyshporka.cases import split as SPL

    film, _old, _runs = _rozkladena_plivka(space)
    pf = OW._pagestore_file(K448)
    pf.parent.mkdir(parents=True, exist_ok=True)
    before = {"version": 1, "key": K448, "repo": "ANRM", "fond": "134", "opys": "2",
              "spr": "448", "shifra": "ANRM 134-2-448", "title": "", "path": "",
              "pages": {"0002.jpg": {"scan": "0002.jpg", "page_type": "revision",
                                     "surnames": [], "places": [], "years": [], "sheet": "",
                                     "status": "partial", "method": "visual", "comment": "",
                                     "agent": "", "noted": "2026-10-16"}},
              "records": []}
    pf.write_text(json.dumps(before), encoding="utf-8")
    SPL.add_part(film, ("448", "0001.jpg", "0004.jpg"), rebuild=False)
    _fresh()
    assert json.loads(pf.read_text(encoding="utf-8"))["pages"] == before["pages"]
    SPL.undo_part(film, "448", rebuild=False)
    _fresh()
    assert json.loads(pf.read_text(encoding="utf-8"))["pages"] == before["pages"]
    film_pf = OW._pagestore_file("ANRM/134/2/film005783051")
    assert not film_pf.is_file() or not json.loads(
        film_pf.read_text(encoding="utf-8")).get("pages")



def test_krok_b_undo_part_novyi_zhurnal_ne_rukhaie_notatky(space: Path) -> None:
    """Те саме, коли журнал завела сама додана частина (плівка не розкладена):
    `--undo-part` іде повним `undo` — нотатки читача під ключем справи лишаються."""
    from nyshporka.cases import split as SPL

    film = frames(space, "anrm_134/film-005783051", 4)
    _side(film, dgs="005783051", shifra="ANRM 134-2-film005783051")
    _run(space, "f51", film, _names(4))
    for n in range(1, 5):
        _txt(space, "f51", f"{n:04d}", 10)
    _fresh()
    pf = OW._pagestore_file(K448)
    pf.parent.mkdir(parents=True, exist_ok=True)
    pages = {"0002.jpg": {"scan": "0002.jpg", "page_type": "revision", "surnames": [],
                          "places": [], "years": [], "sheet": "", "status": "partial",
                          "method": "visual", "comment": "", "agent": "", "noted": "2026-10-16"}}
    pf.write_text(json.dumps({"version": 1, "key": K448, "repo": "ANRM", "fond": "134",
                              "opys": "2", "spr": "448", "shifra": "ANRM 134-2-448",
                              "title": "", "path": "", "pages": pages, "records": []}),
                  encoding="utf-8")
    SPL.add_part(film, ("448", "0001.jpg", "0004.jpg"), rebuild=False)
    _fresh()
    got = SPL.undo_part(film, "448", rebuild=False)
    _fresh()
    assert got["undo_part"] == K448
    assert not (film / "_split.json").exists()
    assert json.loads(pf.read_text(encoding="utf-8"))["pages"] == pages
    film_pf = OW._pagestore_file("ANRM/134/2/film005783051")
    assert not film_pf.is_file() or not json.loads(
        film_pf.read_text(encoding="utf-8")).get("pages")



def test_audyt_chytach_zaminenyi_na_inshii_numeratsii_kotushky(space: Path) -> None:
    """Аудит 08.12 (справи `op19-spr-*`, склеєні з мікрофільмів): читач кроку Б
    сам стоїть на котушці (склейка з іншої нумерації тієї самої плівки), його
    сторінки сховано, бо їх заміняє новіша частина під DGS. Кадр «іншої
    нумерації» — не «текст без живого читання»: текст живий під DGS."""
    _krok_b(space)
    film2 = frames(space, "anrm_134/film-005783999", 5)
    _side(film2, dgs="005783999", shifra="ANRM 134-2-film005783999")
    rd = frames(space, "anrm_134/op2-spr-448-mf", 0)
    _side(rd, shifra="ANRM 134-2-448",
          join_from=[{"dir": "data/raw/anrm_134/film-005783999", "film": "frame",
                      "first": "0001.jpg", "last": "0005.jpg"}])
    meta = space / "reports" / "htr" / "anrm_134_2_448" / "_htr_meta.json"
    m = json.loads(meta.read_text(encoding="utf-8"))
    m["case_dir"] = str(rd)
    meta.write_text(json.dumps(m), encoding="utf-8")
    _fresh()
    assert OW.hidden("anrm_134_2_448") == {"frame_0002", "frame_0003", "frame_0004",
                                           "frame_0005"}
    from nyshporka import ops as O

    env = O.call("cases.owners", {"audit": True, "reel": "005783999"})
    assert env.ok, env.error
    d = env.data
    assert d["classes"]["zhodnoho_tekst_ye"] == 0
    assert d["side"]["odyn_zamina"] == 4


def _povtor_bez_pererakhunku(names: list[str]) -> None:
    """Нова епоха без змін на цих котушках — записи з кешу: їхні залежності
    збігаються з `_deps_only` (інакше кожна епоха — кожен `cases build`, кожна
    розкладка — перераховує ці котушки)."""
    first = OW.hidden_bulk(names)
    OW.touch("тест")
    before = dict(OW.STATS)
    again = OW.hidden_bulk(names)
    assert again == first
    assert OW.STATS["compute_reel"] - before.get("compute_reel", 0) == 0


def test_kesh_spirnykh_sprav_i_kroku_b_ne_pererakhovuietsia(space: Path, plivka: Path) -> None:
    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=["0001.jpg", "0002.jpg"])
    _dosylka(space, "50", ["0002.jpg", "0003.jpg"])
    _fresh()
    _povtor_bez_pererakhunku(["film-005601612", "op3-spr-50", "sektor-50"])


def test_kesh_kroku_b_ne_pererakhovuietsia(space: Path) -> None:
    _krok_b(space)
    _povtor_bez_pererakhunku(["f51", "p448", "anrm_134_2_448"])


def test_kesh_kroku_b_z_inshym_prohonom_kliucha(space: Path) -> None:
    """🔴 Під ключем справи є ще прогін — не читач запису й не на цій котушці.
    Запис із `prefer: reader` бере його в залежності, а звірка кешу про нього не
    знала: запис був «застарілий» завжди (80 таких на живому, 22.12.2026)."""
    _krok_b(space)
    inshyi = frames(space, "anrm_134/op2-spr-448_inshi", 4)
    _run(space, "perepys_448", inshyi, _names(4), key=K448)
    _fresh()
    _povtor_bez_pererakhunku(["f51", "p448", "anrm_134_2_448"])


def test_kesh_kroku_b_skleiena_sprava_bez_kotushky(space: Path) -> None:
    """🔴 Частина запису `align` — справа, СКЛЕЄНА з плівки, без власного номера
    котушки. Сховане рахується лише за роллю, а звірка кешу чекала ще й котушку
    самої теки, якої запис не ніс: 23 такі прогони були «застарілі» завжди
    (замір 22.12.2026)."""
    film = _krok_b(space, part=False)
    _side(film, dgs="005783051", shifra="ANRM 134-2-film005783051", split_into=[K448])
    p = frames(space, "anrm_134/op2-spr-448", 0)
    _side(p, shifra="ANRM 134-2-448",
          join_from=[{"dir": "data/raw/anrm_134/film-005783051", "film": "005783051",
                      "first": "0001.jpg", "last": "0004.jpg"}])
    names = [f"{i:04d}_005783051_{i:04d}.jpg" for i in range(1, 5)]
    for n in names:
        (p / n).write_bytes(b"x")
    _run(space, "p448", p, names, key=K448)
    for n in names:
        _txt(space, "p448", Path(n).stem, 10)
    _fresh()
    assert OW.hidden("anrm_134_2_448") == ALL_R      # роль діє: частина новіша
    _povtor_bez_pererakhunku(["f51", "p448", "anrm_134_2_448"])


def test_storinka_z_kropom_kanonu_ne_khovaietsia(space: Path, plivka: Path) -> None:
    """Сторінка, з якої вирізано кроп канону (`evidence add --from`, картка на
    нього посилається), не ховається: пошук позначає рядок «уже в каноні»."""
    from nyshporka.core import workspace as W

    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=["0001.jpg", "0002.jpg"])
    _dosylka(space, "50", ["0002.jpg", "0003.jpg"])
    man = W.workspace().citations / "MANIFEST_citations.json"
    man.parent.mkdir(parents=True, exist_ok=True)
    man.write_text(json.dumps({"x.jpg": {
        "origin": {"case": "ANRM 211-3-50", "page": "0002.jpg", "line": 3},
        "cited_by": ["persons/test-osoba.md"]}}, ensure_ascii=False), encoding="utf-8")
    _fresh()
    assert OW.hidden("sektor-50") == frozenset()
    # кроп без картки (`cited_by` порожній) — ще не канон
    man.write_text(json.dumps({"x.jpg": {
        "origin": {"case": "ANRM 211-3-50", "page": "0002.jpg", "line": 3}}},
        ensure_ascii=False), encoding="utf-8")
    _fresh()
    assert OW.hidden("sektor-50") == {"0002"}


def test_krop_inshoi_spravy_ne_pererakhovuie_obliku(space: Path, plivka: Path) -> None:
    """🔴 Доказ, доданий у канон з іншої справи, запису цієї не старить: маніфест
    один на простір, і залежність від його часу перераховувала третину обліку
    (1351 запис із 3953 на живому, 22.12.2026). Кроп СВОЄЇ справи — старить."""
    from nyshporka.core import workspace as W

    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=["0001.jpg", "0002.jpg"])
    _dosylka(space, "50", ["0002.jpg", "0003.jpg"])
    _fresh()
    names = ["film-005601612", "op3-spr-50", "sektor-50"]
    OW.hidden_bulk(names)
    man = W.workspace().citations / "MANIFEST_citations.json"
    man.parent.mkdir(parents=True, exist_ok=True)

    chas = [1_700_000_000_000_000_000]

    def krop(case: str) -> int:
        man.write_text(json.dumps({f"{case}.jpg": {
            "origin": {"case": case, "page": "0002.jpg", "line": 3},
            "cited_by": ["persons/test-osoba.md"]}}, ensure_ascii=False), encoding="utf-8")
        # Обидва записи однакової довжини, а зміну файла видно за часом і розміром:
        # на швидкій Windows вони лягали в один відлік годинника (CI 22.12.2026).
        chas[0] += 1_000_000_000
        os.utime(man, ns=(chas[0], chas[0]))
        before = OW.STATS["compute_reel"]
        OW.hidden_bulk(names)
        return OW.STATS["compute_reel"] - before

    assert krop("ANRM 211-3-77") == 0
    assert krop("ANRM 211-3-50") > 0
    assert OW.hidden("sektor-50") == frozenset()


def test_pokhodzhennia_z_mikrofilma_ne_inshyi_rolyk(space: Path, plivka: Path) -> None:
    """Аудит 08.12: справа, склеєна з мікрофільма (MF, 7 цифр), для котушки DGS —
    походження невідоме, а не «інший ролик»: мікрофільм буває тією самою плівкою
    за давньою нумерацією FS. Справа з іншої DGS-котушки — «інший ролик», як було."""
    mf = frames(space, "anrm_211/fsfilm_2328630", 3)
    _side(mf, film="2328630")
    d = frames(space, "anrm_211/op19-spr-16", 0)
    _side(d, shifra="ANRM 211-19-16",
          join_from=[{"dir": "data/raw/anrm_211/fsfilm_2328630", "film": "2328630",
                      "first": "0001.jpg", "last": "0003.jpg"}])
    names = [f"{i:04d}_2328630_{i:04d}.jpg" for i in (1, 2, 3)]
    for n in names:
        (d / n).write_bytes(b"x")
    _run(space, "op19-spr-16", d, names, key="ANRM/211/19/16")
    other = frames(space, "anrm_211/film-005601613", 3)
    _side(other, dgs="005601613", shifra="ANRM 211-3-film005601613")
    d2 = frames(space, "anrm_211/op3-spr-90", 0)
    _side(d2, shifra="ANRM 211-3-90",
          join_from=[{"dir": "data/raw/anrm_211/film-005601613", "film": "005601613",
                      "first": "0001.jpg", "last": "0003.jpg"}])
    names2 = [f"{i:04d}_005601613_{i:04d}.jpg" for i in (1, 2, 3)]
    for n in names2:
        (d2 / n).write_bytes(b"x")
    _run(space, "op3-spr-90", d2, names2, key="ANRM/211/3/90")
    _fresh()
    idx = OW.index()
    rs = OW.runs(idx)
    assert OW._provenance(idx, rs, "op19-spr-16", "DGS:005601612") == OW.PROV_NEVIDOMO
    assert OW._provenance(idx, rs, "op3-spr-90", "DGS:005601612") == OW.PROV_INSHYI
    assert OW._provenance(idx, rs, "op19-spr-16", "MF:2328630") == OW.PROV_TSEI


def test_zahlushka_novisha_za_spravu_ne_khovaietsia(space: Path) -> None:
    """Аудит 08.12 (ДАЧвО 605: `film-110580211` Писар v31 проти справи
    `fs_110580211` v28): плівка-заглушка ховається під справою лише там, де
    читання справи тієї самої лінії не старше. Новіший текст не губиться."""
    whole = frames(space, "dachvo_605/film-110580211", 4)
    _side(whole, dgs="110580211", shifra="ДАЧвО 605-1-film110580211")
    _run(space, "film-110580211", whole, _names(4), model="pysar_cyr_v31.pt")
    _run(space, "film-110580211-diak_v16", whole, _names(4), model="pysar_cyr_v31.pt+diak_v16")
    case = frames(space, "dacho_khotyn/fs_110580211", 4)
    _side(case, dgs="110580211", shifra="ДАЧвО 605-1-120")
    _run(space, "fs_110580211", case, _names(4), model="pysar_cyr_v28.pt", key="DACHVO/605/1/120")
    _run(space, "fs_110580211-diak_v16", case, _names(2), model="pysar_cyr_v28.pt+diak_v16",
         key="DACHVO/605/1/120")
    _fresh()
    idx = OW.index()
    assert idx.folders[OW.folder_of(str(whole), idx)]["kind"] == OW.KIND_FILM
    # Писар: справа v28 старша за плівку v31 — плівка жива всюди
    assert OW.hidden("film-110580211") == frozenset()
    # Дяк: справа v16 = плівка v16 на 0001–0002 — там плівку сховано
    assert OW.hidden("film-110580211-diak_v16") == {"0001", "0002"}


def test_zahlushka_novisha_za_starshu_plivku_ne_khovaietsia(space: Path) -> None:
    """Рецензія 08.12, п. 1: ранг плівок версії не знає. Заглушка v31 поруч із
    плівкою-джерелом розкладки v28 ховалась під нею цілою — новіший текст зникав."""
    film = frames(space, "anrm_211/film-005601612", 4)
    _side(film, dgs="005601612", split_into=["ANRM/211/3/50"])
    _run(space, "film-005601612", film, _names(4), model="pysar_cyr_v28.pt", updated="2026-12-05")
    _part(space, film, "50", "0001.jpg", "0004.jpg", read=["0001.jpg", "0002.jpg"],
          model="pysar_cyr_v28.pt")
    stub = frames(space, "bess_early/anrm_211/film-005601612", 4)
    _side(stub, dgs="005601612", shifra="ANRM 211-3-film005601612")
    _run(space, "be-film-005601612", stub, _names(4), model="pysar_cyr_v31.pt",
         updated="2026-12-01")
    _fresh()
    assert not (OW.hidden("be-film-005601612") or set())


def test_zahlushka_storinka_zi_skhovyshcha_ne_khovaietsia(space: Path, plivka: Path) -> None:
    """Рецензія 08.12, п. 2: заглушка була досилкою й жила цілою; сторінка, про
    яку знає сховище сторінок її ключа, лишається живою й під справою."""
    _part(space, plivka, "50", "0001.jpg", "0002.jpg", read=["0001.jpg", "0002.jpg"])
    whole = frames(space, "bess_early/anrm_211/film-005601612", 4)
    _side(whole, dgs="005601612", shifra="ANRM 211-3-film005601612")
    _run(space, "be-film-005601612", whole, _names(4), model="pysar_cyr_v29.pt",
         key="ANRM/211/3/film005601612")
    _fresh()
    before = OW.hidden("be-film-005601612") or set()
    assert "0001" in before   # без запису — під справою
    pf = OW._pagestore_file("ANRM/211/3/film005601612")
    pf.parent.mkdir(parents=True, exist_ok=True)
    pf.write_text(json.dumps({"key": "ANRM/211/3/film005601612",
                              "pages": {"0001.jpg": {"surnames": ["Петров"]}}}), encoding="utf-8")
    _fresh()
    after = OW.hidden("be-film-005601612") or set()
    assert "0001" not in after and "0002" in after


def test_skleika_bez_shyfry_ne_bere_zaiavu_z_zhurnalu(space: Path, plivka: Path) -> None:
    """Рецензія 08.12, п. 4: сучасна склейка без шифри пише самий журнал — її
    тека не стає справою з заявою на кадри плівки (тільки стара склейка з шифрою)."""
    dest = frames(space, "anrm_211/zbirka", 0)
    (dest / "_join.json").write_text(json.dumps({"frames": 2, "pieces": [
        {"src": "data\\raw\\anrm_211\\film-005601612", "first": "0001.jpg",
         "last": "0002.jpg", "label": "005601612"}]}), encoding="utf-8")
    _run(space, "zbirka", dest, ["0001_005601612_0001.jpg", "0002_005601612_0002.jpg"])
    _fresh()
    idx = OW.index()
    assert not idx.folders[OW.folder_of(str(dest), idx)].get("join_from")
    assert not (OW.hidden("film-005601612") or set()) & {"0001", "0002"}


def test_spirna_sprava_rakhuie_zaminy(space: Path, plivka: Path) -> None:
    """Рецензія 08.12, п. 5: сторінка досилки, схована змаганням, — заміна (жива
    сторінка тієї самої лінії й ключа на тому самому кадрі), знаменник не падає."""
    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=["0001.jpg", "0002.jpg"])
    _dosylka(space, "50", ["0002.jpg", "0003.jpg"])
    _fresh()
    assert OW.hidden("sektor-50") == {"0002"}
    assert OW.replaced_bulk(["sektor-50"]) == {"sektor-50": 1}


def test_bind_skydaie_kesh_zmahannia(space: Path, plivka: Path) -> None:
    """Рецензія 08.12, п. 3: `cases bind` міняє ключ без зміни мети й епохи —
    кеш змагання за ключем мусить це побачити."""
    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=["0001.jpg", "0002.jpg"])
    _dosylka(space, "50", ["0002.jpg", "0003.jpg"])
    _fresh()
    assert OW.hidden("sektor-50") == {"0002"}
    from nyshporka.cases import resolve as R

    R.bind_run("sektor-50", "ANRM/211/3/77", "проба", force=True)
    OW.forget()
    S._RUNS_CACHE = None
    S._META_MEMO.clear()
    stale = OW.hidden("sektor-50")
    OW.touch("тест")
    OW.forget()
    assert stale == OW.hidden("sektor-50")


def test_plivka_novisha_za_starshu_zahlushku_ne_khovaietsia(space: Path) -> None:
    """Дзеркало п. 1 рецензії 08.12: звичайна плівка v31 не ховається під старшою
    заглушкою v28, навіть коли ранг заглушки кращий."""
    film = frames(space, "anrm_211/film-005601612", 4)
    _side(film, dgs="005601612")
    _run(space, "film-005601612", film, _names(4), model="pysar_cyr_v31.pt", updated="2026-12-01")
    stub = frames(space, "bess_early/anrm_211/film-005601612", 4)
    _side(stub, dgs="005601612", shifra="ANRM 211-3-film005601612")
    _run(space, "be-film-005601612", stub, _names(4), model="pysar_cyr_v28.pt",
         updated="2026-12-05")
    _fresh()
    assert not (OW.hidden("film-005601612") or set())


def test_kesh_zahlushky_z_kliuchem_ne_pererakhovuietsia(space: Path, plivka: Path) -> None:
    """Заглушка з ключем має залежності захисту (`_protected`): набір залежностей
    кешу мусить збігатися з `_deps_only`, інакше запис щоразу невалідний."""
    _part(space, plivka, "50", "0001.jpg", "0002.jpg", read=["0001.jpg", "0002.jpg"])
    whole = frames(space, "bess_early/anrm_211/film-005601612", 4)
    _side(whole, dgs="005601612", shifra="ANRM 211-3-film005601612")
    _run(space, "be-film-005601612", whole, _names(4), model="pysar_cyr_v29.pt",
         key="ANRM/211/3/film005601612")
    _fresh()
    _povtor_bez_pererakhunku(["be-film-005601612", "film-005601612", "op3-spr-50"])


def test_bind_z_inshoho_protsesu_ne_zapechatuie_staryi_kliuch(space: Path, plivka: Path) -> None:
    """Рецензія 08.12, коло 2, п. 1: довгий процес уже прочитав прив'язки, інший
    процес робить `cases bind`. Кеш прив'язок тримався за шлях — новий штамп
    `overrides.json` лягав на диск зі старим схованим."""
    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=["0001.jpg", "0002.jpg"])
    _dosylka(space, "50", ["0002.jpg", "0003.jpg"])
    _fresh()
    assert OW.hidden("sektor-50") == {"0002"}
    from nyshporka.cases import resolve as R

    R.run_binds()
    p = R.overrides_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    data.setdefault("runs", {})["sektor-50"] = {"key": "ANRM/211/3/77"}
    p.write_text(json.dumps(data), encoding="utf-8")   # «інший процес»
    OW.forget()
    S._RUNS_CACHE = None
    OW.hidden("sektor-50")                              # довгий процес
    R.load_overrides.cache_clear()                      # новий процес
    R._run_overrides.cache_clear()
    OW.forget()
    S._RUNS_CACHE = None
    S._META_MEMO.clear()
    new_proc = OW.hidden("sektor-50")
    OW.touch("тест")
    OW.forget()
    assert new_proc == OW.hidden("sektor-50")


def test_zahlushka_holos_bez_kliucha_zakhyshchenyi_za_shyfroiu(space: Path, plivka: Path) -> None:
    """Рецензія 08.12, коло 2, п. 2: голос заглушки без `case_key` у меті —
    захист за шифрою теки, як і в голосу з ключем."""
    _part(space, plivka, "50", "0001.jpg", "0002.jpg", read=["0001.jpg", "0002.jpg"])
    whole = frames(space, "bess_early/anrm_211/film-005601612", 4)
    _side(whole, dgs="005601612", shifra="ANRM 211-3-film005601612")
    _run(space, "be-film-005601612", whole, _names(4), model="pysar_cyr_v29.pt")
    _fresh()
    key = OW._stub_key(OW.runs().by_name["be-film-005601612"],
                       OW.index().folders[OW.folder_of(str(whole), OW.index())])
    assert key
    assert "0001" in (OW.hidden("be-film-005601612") or set())
    pf = OW._pagestore_file(key)
    pf.parent.mkdir(parents=True, exist_ok=True)
    pf.write_text(json.dumps({"key": key, "pages": {"0001.jpg": {"surnames": ["Петров"]}}}),
                  encoding="utf-8")
    _fresh()
    assert "0001" not in (OW.hidden("be-film-005601612") or set())


def test_vyrizka_z_nevirnoiu_numeratsiieiu_ne_zmahaietsia(space: Path, plivka: Path) -> None:
    """Рецензія 08.12, п. 6: тека `<плівка>_0020-0026` зі сторінками 0001–0003 —
    номер сторінки не номер кадру. Змагання за кадрами 1–3 сховало б інше село
    зведеної книги; така тека в змаганні не бере участі."""
    _part(space, plivka, "50", "0001.jpg", "0003.jpg", read=["0001.jpg", "0002.jpg", "0003.jpg"])
    d = frames(space, "sektor/005601612_0020-0026", 3)
    _side(d, dgs="005601612", shifra="ANRM 211-3-50")
    _run(space, "vyrizka-50", d, _names(3), model="pysar_cyr_v17.pt", key="ANRM/211/3/50")
    _fresh()
    assert not (OW.hidden("vyrizka-50") or set())


def test_mihratsiia_0530_porozhnii_prostir_bez_plivok(space: Path) -> None:
    # Простір без прогонів плівок: обидва кроки 0.53.0 — «ok», без обходу й без порад.
    from nyshporka import migrate as M

    assert M.run_check("store_owners_fresh", space).state == "ok"
    assert M.run_check("owners_transition", space).state == "ok"


def test_mihratsiia_0530_stor_i_perekhid(space: Path, plivka: Path) -> None:
    # Простір 0.52: стор проіндексовано до появи частини, аудиту не було, на плівці
    # стара позначка superseded. Перевірки кажуть «todo» з командою, після дій — «ok».
    from nyshporka import migrate as M
    from nyshporka.search import store as ST

    list(ST.ensure_all(["film-005601612", "film-005601612-diak_v16"]))
    _part(space, plivka, "50", "0001.jpg", "0002.jpg", read=["0001.jpg", "0002.jpg"])
    _fresh()
    got = M.run_check("store_owners_fresh", space)
    assert got.state == "todo" and "nysh text index" in got.detail
    list(ST.ensure_all(["film-005601612", "film-005601612-diak_v16", "op3-spr-50"]))
    _fresh()
    assert M.run_check("store_owners_fresh", space).state == "ok"

    got = M.run_check("owners_transition", space)
    assert got.state == "todo" and "--audit" in got.detail
    meta = space / "reports/htr/film-005601612/_htr_meta.json"
    m = json.loads(meta.read_text(encoding="utf-8"))
    m["superseded"] = True
    meta.write_text(json.dumps(m), encoding="utf-8")
    _fresh()
    OW.audit()
    got = M.run_check("owners_transition", space)
    assert got.state == "todo" and "--sync" in got.detail
    OW.sync()
    _fresh()
    assert M.run_check("owners_transition", space).state == "ok"


@pytest.mark.parametrize(("fn", "data"), [
    ("_source.json", {"shifra": "A 1-1-1", "dgs": "123456789", "split_into": 5}),
    ("_source.json", {"shifra": "A 1-1-1", "joined_parts": 5}),
    ("_join.json", {"pieces": [{"src": "a", "label": "b"}], "runs": ["r1"], "key": "k"}),
    ("_split.json", {"parts": "abc", "runs": "r"}),
    ("_split.json", {"parts": [{"spr": "1"}], "runs": 5}),
])
def test_pasport_netypovoi_formy_ne_vymykaie_oblik(space: Path, fn: str, data: dict) -> None:
    # Рецензія 09.12: один паспорт із переліком не тієї форми валив index(), а cases build і
    # пошук ковтали виняток — облік власників вимикався для всього простору.
    d = space / "data/raw/arch/dyvna"
    d.mkdir(parents=True)
    (d / fn).write_text(json.dumps(data), encoding="utf-8")
    OW.forget()
    OW.index(fresh=True)
    assert "error" not in OW.health()


def test_pomylka_obliku_vlasnykiv_drukuietsia(capsys: pytest.CaptureFixture[str]) -> None:
    from nyshporka.cases import cli as CC

    CC.print_owners({"error": "TypeError: зламано"})
    assert "облік власників кадрів не зібрався" in capsys.readouterr().out


def test_zhurnal_ne_dopysavsia_epokha_nova_i_obkhid_povnyi(space: Path, plivka: Path,
                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    # Рецензія 09.12: журнал змінених тек не дописався (файл саме замінює інший процес) —
    # епоха лишалась старою, і індекс вважав себе свіжим.
    _fresh()
    OW.index()
    t1 = OW._epoch_token()

    def boom(_folders: Any) -> None:
        raise PermissionError("тримає інший процес")

    monkeypatch.setattr(OW, "_mark_dirty", boom)
    _part(space, plivka, "50", "0001.jpg", "0002.jpg", read=["0001.jpg", "0002.jpg"])
    OW.touch("тест", folders=[space / "data/raw/anrm_211/op3-spr-50"])
    assert OW._epoch_token() != t1 and OW._epoch_full()
    monkeypatch.undo()
    OW.forget()
    idx = OW.index()                                  # повний обхід бачить нову теку
    assert any(r.get("split_from") for r in idx.folders.values())


def test_povnyi_obkhid_ne_hubytsia_pislia_nastupnoho_torkannia(
        space: Path, plivka: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Рецензія 13.12.2026, B11: позначку `full` в епосі переписувало наступне вдале
    # торкання іншої теки — індекс брав лише журнал і не бачив теки з невдалого запису.
    _fresh()
    OW.index()

    def boom(_folders: Any) -> None:
        raise PermissionError("тримає інший процес")

    monkeypatch.setattr(OW, "_mark_dirty", boom)
    _part(space, plivka, "50", "0001.jpg", "0002.jpg", read=["0001.jpg", "0002.jpg"])
    OW.touch("тест", folders=[space / "data/raw/anrm_211/op3-spr-50"])
    monkeypatch.undo()
    other = space / "data/raw/arch/insha"
    other.mkdir(parents=True)
    OW.touch("інший процес", folders=[other])        # вдале торкання — епоха без `full`
    assert not OW._epoch_full() and OW._full_pending()
    OW.forget()
    idx = OW.index()
    assert any(r.get("split_from") for r in idx.folders.values())
    assert not OW._full_pending(), "позначку знімає сам повний обхід"


def test_avtooszhennia_bez_zhorstkoho_posylannia_ne_lyshaie_zhurnalu(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Рецензія 09.12: кадри за junction на іншому томі — os.link падав ПІСЛЯ запису журналу
    # `adding`, і кожна наступна розбивка плівки відмовляла «незавершене додавання».
    from nyshporka.ops_text import auto_refresh

    film = _starsha_chastyna(space)
    journal = film / "_split.json"
    was = journal.read_text(encoding="utf-8") if journal.exists() else None

    def bad(*_a: Any, **_k: Any) -> None:
        raise OSError("cross-device")

    monkeypatch.setattr(os, "link", bad)
    got = auto_refresh(["f51"])
    assert got["refused"] == 1 and not got["done"]
    assert (journal.read_text(encoding="utf-8") if journal.exists() else None) == was
    monkeypatch.undo()
    assert auto_refresh(["f51"])["done"]


@pytest.mark.parametrize("vtrata", [False, True])
def test_zhurnal_obitsiaie_prybranyi_prohin_bez_vtraty_ne_chervonyi(
        space: Path, vtrata: bool) -> None:
    """12.12.2026: прогони 44 розкладених плівок прибрано (30.11), журнали їх
    обіцяли — червоний рядок `cases build` на 134 прогони, хоч кадри решти «-»
    були лише картками. Тривожить лише плівка, де кадр решти без читання."""
    film = frames(space, "anrm_211/film-005601612", 8)
    _side(film, dgs="005601612", shifra="ANRM 211-3-film005601612",
          split_into=["ANRM/211/3/50", "ANRM/211/3/51"])
    # 0001–0002 — картки біля краю; справа 50; «-» посередині (вада — без читання);
    # справа 51
    mid = ["0005.jpg"] if vtrata else []
    parts = [{"spr": "-", "first": "0001.jpg", "last": "0002.jpg"},
             {"spr": "50", "key": "ANRM/211/3/50", "first": "0003.jpg",
              "last": "0004.jpg" if vtrata else "0005.jpg", "dir": "data/raw/anrm_211/op3-spr-50"},
             *([{"spr": "-", "first": "0005.jpg", "last": "0005.jpg"}] if vtrata else []),
             {"spr": "51", "key": "ANRM/211/3/51", "first": "0006.jpg", "last": "0008.jpg",
              "dir": "data/raw/anrm_211/op3-spr-51"}]
    (film / "_split.json").write_text(json.dumps(
        {"state": "done", "runs": ["film-005601612"], "parts": parts}), encoding="utf-8")
    p50 = ["0003.jpg", "0004.jpg"] + ([] if vtrata else ["0005.jpg"])
    _part(space, film, "50", p50[0], p50[-1], read=p50)
    _part(space, film, "51", "0006.jpg", "0008.jpg", read=["0006.jpg", "0007.jpg", "0008.jpg"])
    _fresh()
    assert [m["run"] for m in OW.journal_runs_missing(OW.index(), OW.runs())] == ["film-005601612"]
    # до аудиту — червоний: невідомо, чи є втрата
    assert OW.health()["journal_runs_missing"] == 1
    got = OW.audit()
    assert list(got["journal_runs_missing_lossy"].values()) == [len(mid)]
    h = OW.health()
    assert (h["journal_runs_missing"], h["journal_runs_missing_quiet"]) == (
        (1, 0) if vtrata else (0, 1))


def test_porozhnii_kadr_i_pokalichena_kartka_ne_vtrata(tmp_path: Path) -> None:
    """12.12.2026: 8 плівок «втратили» по кадру — це картка «CONTINUED FROM
    ANOTHER ROLL», яку OCR прочитав «FRC)M» / «F ROM», і порожні аркуші."""
    cdir = tmp_path / "_cards"
    cdir.mkdir()
    rows = [{"name": "0005.jpg", "en": "CONTINUED FRC)M ANOTIHER ROLL oo", "ru": ""},
            {"name": "0006.jpg", "en": "CONTINUED ANOTHER ROI-L", "ru": ""},
            {"name": "0286.jpg", "en": "", "ru": ""},
            {"name": "0300.jpg", "en": "ДЕЛО 214", "ru": "ДЕЛО 214 ФОНД 211"}]
    (cdir / "_ocr.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    assert OW._blank_or_card(str(tmp_path)) == {"0005.jpg", "0006.jpg", "0286.jpg"}
    assert OW._blank_or_card(str(tmp_path / "nema")) == set()


def test_text_index_case_bere_tsilkom_skhovanyi_prohin(space: Path, plivka: Path) -> None:
    """12.12.2026: старі голоси справи (ДАЧвО 1245-1-802) сховались цілком під
    новішим читанням тієї самої справи в іншій теці — `text index --case` їх не
    бачив (живого переліку вони не мають), учорашній рядок стору лишався."""
    from nyshporka import htr_store
    from nyshporka.ops_text import _hidden_whole_of

    names = _names(6)
    _part(space, plivka, "50", "0001.jpg", "0006.jpg", read=names)
    nova = frames(space, "anrm_211/op3-spr-50_f005601612", 0)
    _side(nova, shifra="ANRM 211-3-50", dgs="005601612",
          split_from={"dir": str(plivka.relative_to(space)).replace("\\", "/"),
                      "first": "0001.jpg", "last": "0006.jpg"})
    _run(space, "op3-spr-50_f005601612", nova, names, model="pysar_cyr_v32.pt",
         key="ANRM/211/3/50")
    _fresh()
    assert OW.hidden("op3-spr-50") == {n[:4] for n in names}
    rows = htr_store.runs_for_scope("ANRM/211/3/50")["rows"]
    assert "op3-spr-50" not in {r["name"] for r in rows}
    assert _hidden_whole_of(rows, ["ANRM/211/3/50"]) == ["op3-spr-50"]
    # названий прямо — теж
    assert _hidden_whole_of([], ["op3-spr-50"]) == ["op3-spr-50"]


def test_text_index_case_zmishane_ne_gubyt_spravy(space: Path, plivka: Path,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    """Рецензія 12.12: `--case <справа> --case <цілком схований прогін>` — справа
    не випадає; описка поруч зі схованим прогоном — відмова, як була."""
    from nyshporka import ops_text as OT
    from nyshporka.search import store as ST

    names = _names(6)
    _part(space, plivka, "50", "0001.jpg", "0006.jpg", read=names)
    nova = frames(space, "anrm_211/op3-spr-50_f005601612", 0)
    _side(nova, shifra="ANRM 211-3-50", dgs="005601612",
          split_from={"dir": str(plivka.relative_to(space)).replace("\\", "/"),
                      "first": "0001.jpg", "last": "0006.jpg"})
    _run(space, "op3-spr-50_f005601612", nova, names, model="pysar_cyr_v32.pt",
         key="ANRM/211/3/50")
    _run(space, "op3-spr-51", frames(space, "anrm_211/op3-spr-51", 2), _names(2),
         key="ANRM/211/3/51")
    _fresh()
    seen: list[list[str]] = []
    monkeypatch.setattr(ST, "ensure_all", lambda runs, **_k: seen.append(list(runs)) or iter(()))
    monkeypatch.setattr(ST, "stats", lambda *_a, **_k: {"stale": 0, "runs": 0, "indexed": 0, "pages": 0, "bytes": 0})
    env = OT.text_index(OT.TextIndexArgs(case=["ANRM/211/3/51", "op3-spr-50"]))
    assert env.ok, env
    assert "op3-spr-51" in seen[-1] and "op3-spr-50" in seen[-1]
    bad = OT.text_index(OT.TextIndexArgs(case=["це-не-справа", "op3-spr-50"]))
    assert not bad.ok
