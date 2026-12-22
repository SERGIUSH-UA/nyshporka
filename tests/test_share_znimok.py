"""Знімок простору для пачки (`share/znimok.py`).

22.12.2026: заливка 572 справ ішла 1 год 51 хв, бо кожен воркер тримав і сам
перебудовував перелік усіх прогонів простору. Тепер його читають раз на пачку.
Тут стережеться дві речі: пакет зі знімка — той самий, що й без нього, і
застарілий знімок не пускає в пул того, що тим часом змінилось.
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
import test_case_owners as TO
from _cherha import drop_space, frames, make_space, write_run

from nyshporka.share import batch as B
from nyshporka.share import publish as PUB
from nyshporka.share import znimok as Z

KEY = "CDIAK/127/1013/5"
INSHA = "CDIAK/127/1013/6"


@pytest.fixture
def space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    make_space(tmp_path, monkeypatch)
    from nyshporka import htr_store
    from nyshporka.cases import owners

    owners.forget()
    monkeypatch.setattr(TO, "OW", owners)       # каркас кроку Б живе в тому файлі
    monkeypatch.setattr(TO, "S", htr_store)
    monkeypatch.setattr(B, "_NOVI", None)
    yield tmp_path
    owners.forget()
    drop_space()


@pytest.fixture
def dvi(space: Path) -> Path:
    """Дві справи: перша двома голосами, друга одним."""
    from nyshporka.cases import db
    from nyshporka.cases import register as REG

    for spr, holosy in (("5", ("pysar", "pysar-diak")), ("6", ("inshyi",))):
        d = frames(space, f"cdiak_127/op1013-spr-{spr}", 3)
        REG.describe(d, shifra=f"ЦДІАК 127-1013-{spr}", title="Метрична книга с. Проба",
                     year_from=1801, year_to=1802)
        for n in holosy:
            _prohin(space, n, d, f"CDIAK/127/1013/{spr}")
    db.rebuild(rescan=True)
    return space


def _prohin(space: Path, name: str, d: Path, key: str) -> Path:
    out = write_run(space / "reports/htr" / name, d, key=key)
    # своя модель на голос: два прогони однієї моделі — це проба й повніший
    meta = out / "_htr_meta.json"
    m = json.loads(meta.read_text(encoding="utf-8"))
    meta.write_text(json.dumps({**m, "model": f"{name}_v1.pt"}), encoding="utf-8")
    return out


def _meta(space: Path, name: str, **zminy: Any) -> None:
    p = space / "reports/htr" / name / "_htr_meta.json"
    m = json.loads(p.read_text(encoding="utf-8"))
    p.write_text(json.dumps({**m, **zminy}), encoding="utf-8")


def _vybir(scope: str, zn: Z.Znimok | None = None) -> dict[str, Any]:
    """Що пакувальник узяв би: прогони, пропущене, ключ і самі сторінки."""
    with Z.za_znimkom(zn):
        dirs, info = PUB.resolve_runs(scope)
    return {"runs": [d.name for d in dirs], "skipped": info["skipped_runs"],
            "key": info["key"], "kind": info["kind"],
            "pages": {d.name: sorted(p.name for p in d.glob("*.txt")) for d in dirs}}


# ── той самий пакет ──────────────────────────────────────────────────────────

def test_vybir_prohoniv_toi_samyi(dvi: Path) -> None:
    zn = Z.zniaty([KEY, "ЦДІАК 127-1013-6"])
    bez = _vybir(KEY)
    assert bez["runs"] == ["pysar", "pysar-diak"]
    assert _vybir(KEY, zn) == bez
    assert _vybir("ЦДІАК 127-1013-6", zn) == _vybir("ЦДІАК 127-1013-6")


def test_sprava_z_krokom_b_bez_skhovanykh_storinok(space: Path) -> None:
    """🔴 Частину сторінок читача сховав облік власників: зі знімка пакет мусить
    так само їхати без них, інакше той самий аркуш поїде двічі."""
    TO._krok_b(space)
    bez = _vybir(TO.K448)
    assert bez["pages"]["anrm_134_2_448"] == ["frame_0001.txt"]
    assert _vybir(TO.K448, Z.zniaty([TO.K448, KEY])) == bez


def test_vidmova_pereliku_ta_sama(dvi: Path) -> None:
    """Справа, якої перелік не розпізнав, відмовляє тим самим текстом."""
    for scope in ("нісенітниця", "CDIAK/127/1013/77"):
        with pytest.raises(PUB.PublishError) as bez:
            PUB.resolve_runs(scope)
        with Z.za_znimkom(Z.zniaty([scope])), pytest.raises(PUB.PublishError) as zi:
            PUB.resolve_runs(scope)
        assert str(zi.value) == str(bez.value)


# ── воркер не читає простору ─────────────────────────────────────────────────

def test_vorker_ne_chytaie_pereliku(dvi: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Уся економія — в цьому: жодного обходу прогонів і обліку власників за
    справу. Один непрямий виклик повернув би гігабайт у кожен воркер."""
    from nyshporka import htr_store as S
    from nyshporka.cases import owners as OW

    zn = Z.zniaty([KEY, INSHA])

    def _zaborona(name: str) -> Any:
        def _f(*a: Any, **kw: Any) -> Any:
            pytest.fail(f"воркер пачки покликав {name}")
        return _f

    for mod, name in ((S, "_scan_now"), (S, "_raw_rows"), (S, "_runs_cache_read"),
                      (OW, "index"), (OW, "_state")):
        monkeypatch.setattr(mod, name, _zaborona(name))
    for scope in (KEY, INSHA):
        row = B.odna({"case": scope, "frames": 3, B.DRY: True}, False, zn)
        assert row.get("kartka"), row
        assert "покликав" not in str(row.get("error"))


def test_pachka_znimaie_prostir_raz(dvi: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    raziv: list[list[str]] = []
    spravzhnii = Z.zniaty
    monkeypatch.setattr(Z, "zniaty", lambda s: raziv.append(list(s)) or spravzhnii(s))
    items = [{"case": KEY, "frames": 3, B.DRY: True}, {"case": INSHA, "frames": 3, B.DRY: True}]
    for kw in ({"jobs": 1}, {"jobs": 2, "pool": lambda n: ThreadPoolExecutor(max_workers=n)}):
        raziv.clear()
        got = B.viddaty(items, **kw)
        assert raziv == [[KEY, INSHA]]
        assert [r["case"] for r in got["rows"]] == [KEY, INSHA]
        assert got["rows"][0]["kartka"]["runs"] == ["pysar", "pysar-diak"]
    # одна справа читає простір сама: заощаджувати нема на чому
    raziv.clear()
    B.viddaty(items[:1], jobs=2)
    assert raziv == []


# ── застарілий знімок ────────────────────────────────────────────────────────

def _bind(space: Path, run: str, key: str | None) -> None:
    from nyshporka.cases.resolve import overrides_path

    p = overrides_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    was = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    runs = {**(was.get("runs") or {}), run: {"key": key}}
    p.write_text(json.dumps({**was, "runs": runs}), encoding="utf-8")


def _novyi_holos(space: Path) -> None:
    _prohin(space, "pysar-tretii", space / "data/raw/cdiak_127/op1013-spr-5", "")


def _novyi_za_kliuchem(space: Path) -> None:
    _prohin(space, "zovsim_inshe_imia", space / "nemaie_takoi_teky", KEY)


def _novyi_za_tekoiu(space: Path) -> None:
    _prohin(space, "bez_kliucha", space / "data/raw/cdiak_127/op1013-spr-5", "")


def _svii_stav_chuzhym(space: Path) -> None:
    _meta(space, "pysar-diak", case_key=INSHA)


def _prohin_znyk(space: Path) -> None:
    (space / "reports/htr/pysar-diak/_htr_meta.json").unlink()


def _shyfra(space: Path, spr: str, nova: str) -> None:
    """Людина виправила шифру в паспорті, бібліотеку перебудовано (`nysh case`)."""
    from nyshporka import library as L
    from nyshporka.cases import register as REG

    REG.describe(space / f"data/raw/cdiak_127/op1013-spr-{spr}", shifra=nova)
    L._sidecar_case.cache_clear()
    L.write_library(L.build_library())


def _vypravleno_opys(space: Path) -> None:
    _shyfra(space, "5", "ЦДІАК 127-1014-5")


def _pokryttia(space: Path) -> None:
    from nyshporka.cases import owners as OW

    p = OW.reels_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"version": 1, "mirrors": [], "coverage": [
        {"key": KEY, "reel": "005601612", "from": 1, "to": 3}]}), encoding="utf-8")


ZMINY = [_novyi_holos, _novyi_za_kliuchem, _novyi_za_tekoiu, _svii_stav_chuzhym,
         _prohin_znyk, _vypravleno_opys, _pokryttia,
         lambda s: _bind(s, "pysar-diak", None), lambda s: _bind(s, "inshyi", KEY)]


@pytest.mark.parametrize("zmina", ZMINY)
def test_zmina_prohoniv_spravy_zastariuie_znimok(dvi: Path, zmina: Any) -> None:
    zn = Z.zniaty([KEY, INSHA])
    novi = Z.Novi()
    assert zn.zastarilo(KEY, novi) == ""
    zmina(dvi)
    assert zn.zastarilo(KEY, novi)


@pytest.mark.parametrize("zmina", ZMINY)
def test_zmina_pid_chas_znimannia_ne_hubytsia(dvi: Path, monkeypatch: pytest.MonkeyPatch,
                                              zmina: Any) -> None:
    """🔴 Перелік великого простору читається майже хвилину. Зміна, що сталась між
    ним і кінцем знімка, не сміє потрапити в знімок як «так і було»: рядки
    прогонів уже старі, і справа поїхала б за ними."""
    from nyshporka import htr_store as S

    spravzhnii, bulo = S.runs_for_scope, []

    def _z_podiieiu(scope: Any) -> Any:
        got = spravzhnii(scope)
        if scope == INSHA and not bulo:
            bulo.append(1)
            zmina(dvi)
        return got

    monkeypatch.setattr(S, "runs_for_scope", _z_podiieiu)
    zn = Z.zniaty([KEY, INSHA])
    assert bulo and zn.zastarilo(KEY, Z.Novi())


def test_sprava_zminyla_arkhiv_u_kliuchi(space: Path) -> None:
    """🔴 Виправлений паспорт переводить прогони під інший ключ, не торкаючись їхніх
    мет: застаріли і справа, звідки вони пішли, і та, куди прийшли."""
    from nyshporka import library as L

    stara, nova = "MOM/655/1/1", "DAKRO/655/1/1"
    d = frames(space, "mom_655-1-1", 3)
    L.write_library(L.build_library())
    _prohin(space, "mom-pysar", d, stara)
    zn = Z.zniaty([stara, nova, KEY])
    assert [r["name"] for r in zn.oblasti[stara]["rows"]] == ["mom-pysar"]
    (d / "_source.json").write_text(json.dumps(
        {"shifra": "ДАКрО 655-1-1", "repo": "DAKRO"}, ensure_ascii=False), encoding="utf-8")
    L._sidecar_case.cache_clear()
    L.write_library(L.build_library())
    assert _vybir(nova)["runs"] == ["mom-pysar"]
    assert zn.zastarilo(stara, Z.Novi()) and zn.zastarilo(nova, Z.Novi())
    assert zn.zastarilo(KEY, Z.Novi()) == ""


def test_chuzhi_zminy_znimka_ne_zastariuiut(dvi: Path) -> None:
    """🔴 Сусідня сесія читає інший фонд, а свій прогін дописує сторінки — справа
    та сама. Інакше пачка знову стояла б, поки поруч щось міняється."""
    zn = Z.zniaty([KEY, INSHA])
    novi = Z.Novi()
    _prohin(dvi, "susid", frames(dvi, "cdiak_127/op1013-spr-9", 3), "CDIAK/127/1013/9")
    _meta(dvi, "pysar", updated="2026-12-22T01:00:00")
    _bind(dvi, "susid", "CDIAK/127/1013/9")
    _shyfra(dvi, "6", "ЦДІАК 127-1014-6")       # бібліотека змінилась, ця справа — ні
    assert zn.zastarilo(KEY, novi) == ""
    assert zn.zastarilo(INSHA, novi)


def test_teka_bez_mety_perepytuietsia(dvi: Path) -> None:
    """Тека прогону з'являється раніше за мету: спершу невідомо чия, потім — наша."""
    zn = Z.zniaty([KEY])
    novi = Z.Novi()
    (dvi / "reports/htr/zhodom").mkdir()
    assert zn.zastarilo(KEY, novi) == ""
    write_run(dvi / "reports/htr/zhodom", dvi / "data/raw/cdiak_127/op1013-spr-5", key=KEY)
    assert "zhodom" in zn.zastarilo(KEY, novi)


@pytest.mark.parametrize("jobs", [1, 2])
def test_zastarila_sprava_ide_druhym_zakhodom(dvi: Path, monkeypatch: pytest.MonkeyPatch,
                                               jobs: int) -> None:
    """Голос, що з'явився після знімка, їде в пакеті, а не губиться мовчки."""
    spravzhnii = Z.zniaty
    raziv: list[list[str]] = []

    def _zniaty(spravy: Any) -> Z.Znimok:
        spravy = list(spravy)
        zn = spravzhnii(spravy)
        if not raziv:
            _novyi_holos(dvi)
        raziv.append(spravy)
        return zn

    monkeypatch.setattr(Z, "zniaty", _zniaty)
    items = [{"case": c, "frames": 3, B.DRY: True} for c in (KEY, INSHA)]
    got = B.viddaty(items, jobs=jobs, pool=lambda n: ThreadPoolExecutor(max_workers=n))
    assert raziv == [[KEY, INSHA], [KEY]]       # удруге — лише застаріла
    assert [r["case"] for r in got["rows"]] == [KEY, INSHA]
    assert got["rows"][0]["kartka"]["runs"] == ["pysar", "pysar-diak", "pysar-tretii"]


def test_sprava_shcho_miniaietsia_vves_chas_nazyvaie_prychynu(
        dvi: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Z.Znimok, "zastarilo",
                        lambda self, s, n: "з'явився новий прогін x" if s == KEY else "")
    items = [{"case": c, "frames": 3, B.DRY: True} for c in (KEY, INSHA)]
    got = B.viddaty(items, jobs=1)
    assert got["failed"][0] == KEY and "з'явився новий прогін x" in got["rows"][0]["error"]
    assert not got["not_started"]


def test_pryvatna_poznachka_diie_poseredyni_pachky(dvi: Path) -> None:
    """🔒 Позначку private читає сам воркер: поставлена після знімка — діє."""
    zn = Z.zniaty([KEY, INSHA])
    p = dvi / "data/raw/cdiak_127/op1013-spr-5/_source.json"
    side = json.loads(p.read_text(encoding="utf-8"))
    p.write_text(json.dumps({**side, "private": True}, ensure_ascii=False), encoding="utf-8")
    row = B.odna({"case": KEY, "frames": 3, B.DRY: True}, False, zn)
    assert not row["ok"] and row["refusal"] == B.PRIVATE


# ── справжні процеси ─────────────────────────────────────────────────────────

def test_spravzhni_protsesy(dvi: Path) -> None:
    """Знімок іде між процесами: окремий знімає, воркери пакують за ним."""
    items = [{"case": c, "frames": 3, B.DRY: True} for c in (KEY, INSHA)]
    khid: list[str] = []
    got = B.viddaty(items, jobs=2, say=khid.append)
    assert [r["kartka"]["runs"] for r in got["rows"]] == [["pysar", "pysar-diak"], ["inshyi"]]
    assert "один раз на пачку" in khid[0]


@pytest.mark.parametrize("nevdach", [1, 9])
def test_neprochytanyi_perelik_nazvano(dvi: Path, monkeypatch: pytest.MonkeyPatch,
                                       nevdach: int) -> None:
    """🔴 Без знімка кожен воркер читає весь простір сам — гігабайт на процес. Це не
    сміє статись мовчки: спершу ще одна спроба, далі — причина словами."""
    spravzhnii, sprob = Z.zniaty, []

    def _zniaty(spravy: Any) -> Z.Znimok:
        sprob.append(1)
        if len(sprob) <= nevdach:
            raise OSError("диск зайнятий")
        return spravzhnii(spravy)

    monkeypatch.setattr(Z, "zniaty", _zniaty)
    khid: list[str] = []
    items = [{"case": c, "frames": 3, B.DRY: True} for c in (KEY, INSHA)]
    got = B.viddaty(items, jobs=1, say=khid.append)
    assert len(sprob) == 2 and all(r.get("kartka") for r in got["rows"])
    if nevdach == 1:
        assert not got["bez_znimka"] and not any("диск зайнятий" in x for x in khid)
    else:
        assert "диск зайнятий" in got["bez_znimka"]
        assert any("диск зайнятий" in x for x in khid)


def test_ubytyi_protses_znimka_ne_vada_sprav(dvi: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from concurrent.futures.process import BrokenProcessPool

    def _vbyto(items: Any, *, okremo: bool) -> Any:
        raise BrokenProcessPool("процес пулу помер")

    monkeypatch.setattr(B, "_zniaty", _vbyto)
    got = B.viddaty([{"case": KEY}, {"case": INSHA}], jobs=2)
    assert got["summary"]["pool_broken"] == 2 and not got["not_started"]
