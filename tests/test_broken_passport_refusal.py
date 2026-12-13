"""Битий паспорт: хто за ним пише — відмовляє з назвою файла, хто лише читає — називає.

Рецензія 13.12.2026 (B1, B5, B14): читачі паспорта в розкладці, склейці, `nysh
case` і обліку власників на помилці давали `{}`, а наступний запис клав на місце
паспорта заглушку. Паспорт з однією зайвою комою (рука агента) після `cases split`
лишався з `split_into` і `split_at`: шифра, DGS і `private` зникали без сліду.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from _cherha import drop_space, frames, make_space

BROKEN = '{"shifra": "ANRM 211-1-film005601999", "dgs": "005601999", "private": true,}'


@pytest.fixture
def space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    make_space(tmp_path, monkeypatch)
    yield tmp_path
    drop_space()


def _broken(d: Path, name: str = "_source.json") -> Path:
    f = d / name
    f.write_text(BROKEN, encoding="utf-8")
    return f


def test_split_mark_old_ne_zatyraie_bytyi_pasport(space: Path) -> None:
    from nyshporka.cases import split as SPL

    d = frames(space, "anrm_211/film-005601999", 4)
    f = _broken(d)
    pl = SimpleNamespace(case_dir=d,
                         parts=[SimpleNamespace(key="ANRM/211/1/140", leftover=False)])
    with pytest.raises(SPL.SplitError, match=r"_source\.json"):
        SPL._mark_old(pl, space)
    assert f.read_text(encoding="utf-8") == BROKEN


def test_split_plan_vidmovliaie_do_pershoho_zapysu(space: Path) -> None:
    from nyshporka.cases import split as SPL

    d = frames(space, "anrm_211/film-005601999", 4)
    f = _broken(d)
    with pytest.raises(SPL.SplitError, match="не читається"):
        SPL.plan(d, [("140", "0001.jpg", "0002.jpg"), ("141", "0003.jpg", "0004.jpg")])
    assert f.read_text(encoding="utf-8") == BROKEN
    assert not (d / SPL.JOURNAL).exists()


def test_split_bytyi_meta_json_zavantazhuvacha_tezh_vidmova(space: Path) -> None:
    """Паспорт завантажувача — джерело походження частин (`_PROVENANCE`)."""
    from nyshporka.cases import split as SPL

    d = frames(space, "anrm_211/film-005601999", 4)
    (d / "_source.json").write_text(json.dumps({"shifra": "ANRM 211-1-140"}), encoding="utf-8")
    _broken(d, "meta.json")
    with pytest.raises(SPL.SplitError, match=r"meta\.json"):
        SPL.plan(d, [("140", "0001.jpg", "0002.jpg"), ("141", "0003.jpg", "0004.jpg")])


def test_join_retire_if_covered_ne_zatyraie(space: Path) -> None:
    from nyshporka.cases import join as J

    d = frames(space, "anrm_211/film-005601999", 2)
    f = _broken(d)
    with pytest.raises(J.JoinError, match=r"_source\.json"):
        J.retire_if_covered(d, ["0001.jpg", "0002.jpg"], [])
    assert f.read_text(encoding="utf-8") == BROKEN


def test_join_bytyi_pasport_chastyny_vidmova_do_kadriv(space: Path) -> None:
    from nyshporka.cases import join as J

    d = frames(space, "anrm_211/film-005601999", 2)
    f = _broken(d)
    dest = space / "data" / "raw" / "anrm_211" / "spr-140"
    with pytest.raises(J.JoinError, match="не читається"):
        J.join(dest, [J.Piece(src=d, first="0001.jpg", last="0002.jpg")],
               shifra="ANRM 211-1-140", rebuild=False)
    assert f.read_text(encoding="utf-8") == BROKEN
    assert not dest.exists()


def test_describe_ne_pyshe_poverkh_bytoho(space: Path) -> None:
    from nyshporka.cases import register as REG

    d = frames(space, "anrm_211/film-005601999", 2)
    f = _broken(d)
    with pytest.raises(REG.RegisterError, match=r"_source\.json") as exc:
        REG.describe(d, shifra="ANRM 211-1-140")
    assert "Полагодьте" in str(exc.value)
    assert f.read_text(encoding="utf-8") == BROKEN


def test_owners_declare_ne_zatyraie_bytyi_reels(space: Path) -> None:
    from nyshporka.cases import owners as OW

    reels = OW.reels_path()
    reels.parent.mkdir(parents=True, exist_ok=True)
    reels.write_text('{"mirrors": [{"mf": "2328638"},], "coverage": []}', encoding="utf-8")
    decl = space / "decl.json"
    decl.write_text(json.dumps({"mirrors": [
        {"mf": "2328638", "dgs": "005610505", "offset": 0, "from": 1, "to": 9999,
         "why": "OCR картки"}]}), encoding="utf-8")
    with pytest.raises(OW.OwnersError, match=r"reels\.json"):
        OW.declare(decl)
    assert "},]" in reels.read_text(encoding="utf-8")
    # читачі терплять, але називають файл
    assert OW.load_reels() == {"version": 1, "mirrors": [], "coverage": []}
    assert "reels.json" in OW.reels_problem()


def test_library_split_into_nazyvaie_bytyi_pasport(space: Path) -> None:
    """Розкладена плівка з битим паспортом знову «справа» — але реєстр це називає."""
    from nyshporka import library as L
    from nyshporka.cases import db

    d = frames(space, "anrm_211/film-005601999", 2)
    _broken(d)
    res = db.rebuild(rescan=True)
    bad = [u for u in res.get("unreadable") or []
           if u["path"].endswith("film-005601999/_source.json")]
    assert bad, res.get("unreadable")
    assert L.unreadable_passports()
    # полагоджено — рядок зникає з наступною збіркою
    (d / "_source.json").write_text(json.dumps({"shifra": "ANRM 211-1-140"}),
                                    encoding="utf-8")
    res = db.rebuild(rescan=True)
    assert not [u for u in res.get("unreadable") or []
                if u["path"].endswith("film-005601999/_source.json")]


def test_chain_nazyvaie_bytyi_pasport(space: Path) -> None:
    from nyshporka.cases import chain as C

    d = frames(space, "anrm_211/film-005601999", 2)
    _broken(d)
    got = C.judge(d)
    assert got.link == C.NO_PASSPORT
    assert "_source.json" in got.why and "не читається" in got.why
    assert "відсуньте" not in got.why


def test_pryvatnist_bytyi_pasport_zakryvaie(space: Path) -> None:
    """Позначку private не прочитати — справа не йде з машини (помилка в бік «закрито»)."""
    from nyshporka.cases import privacy

    d = frames(space, "anrm_211/film-005601999", 2)
    f = _broken(d)
    assert privacy.passport_of(d) == f
    why = privacy.refusal("ANRM/211/1/140", f, "віддача в Супрягу")
    assert "не читається" in why and "_source.json" in why and "не видаляйте" in why
    # цілий паспорт без позначки — відкрита, як і досі
    f.write_text(json.dumps({"shifra": "ANRM 211-1-140"}), encoding="utf-8")
    assert privacy.passport_of(d) is None


def test_join_bytyi_meta_json_u_tetsi_spravy_vidmova_do_kadriv(space: Path) -> None:
    from nyshporka.cases import join as J

    d = frames(space, "anrm_211/film-005601999", 2)
    dest = space / "data" / "raw" / "anrm_211" / "spr-140"
    dest.mkdir(parents=True)
    _broken(dest, "meta.json")
    with pytest.raises(J.JoinError, match=r"meta\.json"):
        J.join(dest, [J.Piece(src=d, first="0001.jpg", last="0002.jpg")],
               shifra="ANRM 211-1-140", rebuild=False)
    assert sorted(p.name for p in dest.iterdir()) == ["meta.json"]


def test_describe_ne_pyshe_cherez_spilnyi_tmp(space: Path) -> None:
    """Рецензія 13.12.2026, B7: tmp паспорта мав одне ім'я на всіх писарів.

    Залишок чужого запису на місці `_source.json.tmp` (тут — тека, яку не
    перезаписати) валив `nysh case`; tmp із pid його не перетинає."""
    from nyshporka.cases import register as REG

    d = frames(space, "anrm_211/film-005601999", 2)
    (d / "_source.json.tmp").mkdir()
    REG.describe(d, shifra="ANRM 211-1-140")
    assert json.loads((d / "_source.json").read_text(encoding="utf-8"))["shifra"]


@pytest.mark.parametrize("empty", ["", "  \n"])
def test_porozhnii_pasport_tse_nemaie_pasporta(space: Path, empty: str) -> None:
    """Повторна рецензія 13.12.2026: 0-байтовий паспорт (обрив старого запису,
    `New-Item`) читачі тлумачили по-різному — `nysh case` відмовляв «не
    видаляйте, втратите шифру» (а втрачати нічого), віддача вважала справу
    приватною, реєстр стояв неповним. Порожній = паспорта немає, як у `read_json`."""
    from nyshporka import library as L
    from nyshporka.cases import db, privacy
    from nyshporka.cases import register as REG

    d = frames(space, "anrm_211/film-005601999", 2)
    f = d / "_source.json"
    f.write_text(empty, encoding="utf-8")
    assert privacy.passport_of(d) is None
    assert privacy.unreadable_passport(d) is None
    assert REG.read_sidecar(d, strict=True) == {}
    res = db.rebuild(rescan=True)
    assert not [u for u in res.get("unreadable") or []
                if u["path"].endswith("film-005601999/_source.json")]
    assert not L.unreadable_passports()
    REG.describe(d, shifra="ANRM 211-1-140")
    assert json.loads(f.read_text(encoding="utf-8"))["shifra"] == "ANRM 211-1-140"
