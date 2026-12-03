"""Розворот машинописного опису: різ за згином (`pages.zhyn`, `pages.rozrizaty`), таблиця з половин
(`vl_table.build`) і прогін, що зводить половини в одну сторінку (`hmara.vl_do_run`)."""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from nyshporka.opysy import hmara as H
from nyshporka.opysy import pages as PG
from nyshporka.opysy import vl_table as V

W, HH = 3000, 2400


def _storinka(a: np.ndarray, x0: int, x1: int) -> None:
    """Сторінка таблиці: рядки «тексту» (чорні штрихи) по всій ширині сторінки, з полями по 60 px."""
    for y in range(300, 2200, 60):
        a[y:y + 25, x0 + 60:x1 - 60:7] = 0


def _kadr(*, temna_smuha: bool, zhyn: int, tsyfry_v: int | None = None) -> Image.Image:
    a = np.full((HH, W), 235, dtype=np.uint8)
    _storinka(a, 0, zhyn)
    _storinka(a, zhyn, W)
    a[:, zhyn - 40:zhyn + 40] = 235  # просвіт між сторінками
    if temna_smuha:
        a[:, zhyn - 15:zhyn + 15] = 40
    if tsyfry_v is not None:
        # колонка № машинопису: лінії клітинки й рідкі номери на всю її ширину — найсвітліша в смузі,
        # але не просвіт
        a[:, tsyfry_v - 40:tsyfry_v + 40] = 235
        a[:, tsyfry_v - 40:tsyfry_v - 37] = 0
        a[:, tsyfry_v + 37:tsyfry_v + 40] = 0
        for y in range(300, 2200, 240):
            a[y:y + 30, tsyfry_v - 30:tsyfry_v + 30:7] = 0  # штрихи цифр
    return Image.fromarray(a, "L")


def test_zhyn_temna_smuha() -> None:
    assert abs(PG.zhyn(_kadr(temna_smuha=True, zhyn=1440)) - 1440) <= 15


def test_zhyn_prosvit_a_ne_ridka_kolonka_tsyfr() -> None:
    # рідка колонка цифр ближча до середини, ніж просвіт, — але різ іде просвітом
    x = PG.zhyn(_kadr(temna_smuha=False, zhyn=1380, tsyfry_v=1500))
    assert x is not None and 1380 - 60 < x < 1380 + 60  # у білому між сторінками (поля по 60 px)


def test_zhyn_ne_rozvorot_i_bez_prosvitu() -> None:
    assert PG.zhyn(Image.new("L", (1600, 2400), 235)) is None
    a = np.full((HH, W), 235, dtype=np.uint8)
    _storinka(a, 0, W)  # широка таблиця через увесь кадр
    assert PG.zhyn(Image.fromarray(a, "L")) is None


def test_rozrizaty(tmp_path: Path) -> None:
    vid = tmp_path / "druk"
    vid.mkdir()
    _kadr(temna_smuha=True, zhyn=1500).save(vid / "0002.jpg")
    Image.new("L", (1600, 2400), 235).save(vid / "0001.jpg")
    assert PG.rozvoroty(vid) is False  # один із двох — не більшість
    _kadr(temna_smuha=True, zhyn=1500).save(vid / "0003.jpg")
    assert PG.rozvoroty(vid) is True
    r = PG.rozrizaty(vid, tmp_path / "pol")
    assert r == {"rozvorotiv": 2, "tsilykh": 1, "bez_zhynu": []}
    imena = sorted(p.name for p in (tmp_path / "pol").glob("*.jpg"))
    assert imena == ["0001.jpg", "0002_0.jpg", "0002_1.jpg", "0003_0.jpg", "0003_1.jpg"]
    with Image.open(tmp_path / "pol" / "0002_0.jpg") as liva, Image.open(tmp_path / "pol" / "0002_1.jpg") as p:
        assert liva.height == p.height == HH and abs(liva.width - 1500) <= 15 and liva.width + p.width == W
    # повтор нічого не переробляє
    assert PG.rozrizaty(vid, tmp_path / "pol") == r


_MD = """<table><tr><td>1</td><td>2</td><td>3</td><td>4</td><td>5</td></tr>
<tr><td>{a}</td><td>Дело о межевании земли помещика Иванова</td><td>04 січня 1881р.</td><td>12 березня 1882р.</td><td>12</td></tr>
<tr><td>{b}</td><td>Дело о краже у мещанина Кондратюка в Балте</td><td>02 лютого 1883р.</td><td>30 травня 1884р.</td><td>7</td></tr>
</table>"""


def _vl(tmp: Path) -> Path:
    d = tmp / "vl"
    d.mkdir()
    for stem, (a, b) in {"0001": ("1", "2"), "0002_0": ("3", "4"), "0002_1": ("5", "6"),
                         "0003_0": ("7", "8"), "0003_1": ("9", "10")}.items():
        (d / f"{stem}.md").write_text(_MD.format(a=a, b=b), encoding="utf-8")
        (d / f"{stem}.txt").write_text(f"текст {stem}", encoding="utf-8")
        (d / f"{stem}.blocks.json").write_text(json.dumps(
            {"width": 1500, "blocks": [{"label": "table", "bbox": [50, 300, 1450, 2100]}]}), encoding="utf-8")
    return d


def test_tablytsia_z_polovyn(tmp_path: Path) -> None:
    res = V.build(_vl(tmp_path), tmp_path / "t.tsv", "1")
    rows = list(csv.DictReader((tmp_path / "t.tsv").open(encoding="utf-8"), delimiter="\t"))
    assert res["cases"] == 10 and res["pages"] == 5
    assert [r["no"] for r in rows] == [str(i) for i in range(1, 11)]
    assert [(r["page"], r["part"]) for r in rows] == [
        ("0001", "0"), ("0001", "0"), ("0002", "0"), ("0002", "0"), ("0002", "1"), ("0002", "1"),
        ("0003", "0"), ("0003", "0"), ("0003", "1"), ("0003", "1")]
    assert all(int(r["y"].split("-")[1]) <= 2100 for r in rows)


def test_read_rozvoroty_v_khmaru_polovynamy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Машинописний скан розворотами: у хмару йдуть половини, власною текою заходу (мітка `pol`); стан, що
    пам'ятає захід цілими розворотами, не вважається готовим."""
    from nyshporka import ops_opysy as OO
    from nyshporka.opysy import remote as R
    from nyshporka.opysy import tekst_shar as TS

    monkeypatch.setattr(R, "policy", lambda repo, fond, base="": {"open": True})
    monkeypatch.setattr(OO, "_orenda_ye", lambda: False)
    monkeypatch.setattr(TS, "storinky", lambda p: [TS.Storinka(900.0, 720.0, (), 0, 1.0)] * 2)
    teky: list[Path] = []

    def _go(args: list[str]) -> Any:
        teky.append(Path(args[0]))
        return 0, {"verdict": "detached", "run_id": "druk-1",
                   "out_dir": str(Path(args[args.index("--out-root") + 1]) / Path(args[0]).name)}, ""

    monkeypatch.setattr(H, "_cloud_go", _go)
    pdf = tmp_path / "opys.pdf"
    kadr = _kadr(temna_smuha=True, zhyn=1500)
    kadr.save(pdf, save_all=True, append_images=[kadr])
    d = tmp_path / "opys"
    url = "https://upload.wikimedia.org/wikipedia/commons/a/ab/Opys.pdf"
    assert OO.opysy_read(OO.ReadOpysArgs(dir=str(d), pdf=str(pdf), repo="ЦДІАК", fond="1346", opys="1",
                                         url=url, language="ru")).data.get("meta_potribni")
    assert OO.opysy_meta(OO.MetaArgs(dir=str(d), forma="typed", kolonky="nomer,nazva,pochatok,arkushi",
                                     sprav=10, dzherelo="останній номер", storinky="1-2")).ok
    H._zapysaty(d, "druk", {"run_id": "staryi", "zabrano": "2026-12-03T10:00:00Z", "kadriv": 2})
    env = OO.opysy_read(OO.ReadOpysArgs(dir=str(d), language="ru"))
    assert env.ok, env
    assert len(teky) == 1 and teky[0].name.endswith("-druk-pol"), teky
    assert sorted(p.name for p in teky[0].glob("*.jpg")) == ["0001_0.jpg", "0001_1.jpg", "0002_0.jpg", "0002_1.jpg"]
    assert H.stan(d)["druk"]["mitka"] == "pol" and not H.stan(d)["druk"].get("zabrano")


def test_vl_do_run_zvodyt_polovyny(tmp_path: Path) -> None:
    vl = _vl(tmp_path)
    druk = tmp_path / "druk"
    druk.mkdir()
    Image.new("L", (1600, 2400), 235).save(druk / "0001.jpg")
    for s in ("0002", "0003"):
        Image.new("L", (3000, 2400), 235).save(druk / f"{s}.jpg")
    run = tmp_path / "run"
    assert H.vl_do_run(vl, run, druk) == 3
    assert sorted(p.name for p in run.glob("*.txt")) == ["0001.txt", "0002.txt", "0003.txt"]
    assert (run / "0002.txt").read_text(encoding="utf-8") == "текст 0002_0\nтекст 0002_1"
    from nyshporka.htr.layout import load_geometry

    assert load_geometry(run, "0002")["size"] == [3000, 2400]
