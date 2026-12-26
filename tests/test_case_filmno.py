"""Номер файла — не номер кадру плівки (`cases.filmno`).

26.12.2026: справа, розірвана між двома котушками, лежить двома теками, і файли
другої продовжують нумерацію першої: `0156.jpg` — кадр 1 наступної плівки.
`cases join` відмовив трьом таким справам через «перетин» із сусідньою справою,
якого не було. Тут стережеться правило цілком: облік власників, склейка, межі
справ за каталогом і повнота.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from _cherha import drop_space, make_space

from nyshporka.cases import filmno as FN

A, B = "007800124", "007800789"
J: Any = None
OW: Any = None


@pytest.fixture
def space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    make_space(tmp_path, monkeypatch)
    global J, OW
    from nyshporka.cases import join, owners

    J, OW = join, owners
    owners.forget()
    yield tmp_path
    owners.forget()
    drop_space()


def _n(a: int, b: int) -> list[str]:
    return [f"{i:04d}.jpg" for i in range(a, b + 1)]


def _json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _teka(space: Path, name: str, dgs: str, files: list[str], *, shifra: str = "",
          job: tuple[str, int] | None = None, run: str = "", **side: Any) -> Path:
    """Тека плівки з кадрами в бакеті; `job` — плівка й зсув завдання завантажувача."""
    from nyshporka.cases import register as REG

    d = space / "data" / "raw" / "dacho_999" / name
    d.mkdir(parents=True)
    (d / "_r2_frames.json").write_text(json.dumps({
        "frames": [{"name": x, "size": 10, "w": 4, "h": 3, "sha256": dgs + x} for x in files],
        "parts": [{"key": f"cases/{name}.tar", "frames": files, "bytes": 30}],
        "bucket": "test-bucket", "dgs": dgs}), encoding="utf-8")
    if job:
        (d / FN.JOB_FILE).write_text(json.dumps({"dgs": job[0], "seq_offset": job[1]}),
                                     encoding="utf-8")
    if shifra:
        REG.describe(d, shifra=shifra, dgs=dgs)
    else:
        (d / "_source.json").write_text(json.dumps({"dgs": dgs}), encoding="utf-8")
    if side:
        p = d / "_source.json"
        p.write_text(json.dumps({**_json(p), **side}, ensure_ascii=False), encoding="utf-8")
    if run:
        out = space / "reports" / "htr" / run
        out.mkdir(parents=True)
        for x in files:
            (out / f"{Path(x).stem}.txt").write_text(f"{run} {x}\n", encoding="utf-8")
        (out / "_htr_meta.json").write_text(json.dumps({
            "case_dir": str(d), "case_key": "", "frames_total": len(files), "done": True,
            "model": "pysar_cyr_v33.pt", "updated": "2026-12-26",
            "pages": {x: {"lines": 1} for x in files}}), encoding="utf-8")
    return d


def _fresh() -> None:
    from nyshporka import htr_store as S

    OW.touch("тест")
    S._RUNS_CACHE = None
    S._META_MEMO.clear()


@pytest.fixture
def dvi(space: Path) -> tuple[Path, Path, Path]:
    """Справа 21: плівка A кадри 5–6 і плівка B кадри 1–3 (файли 0003–0005).
    Поруч на плівці B — справа 22, кадри 4–5 під своїми номерами."""
    head = _teka(space, f"film-{A}-op1-spr-21", A, _n(5, 6), shifra="ДАЧО 999-1-21",
                 job=(A, 0), run="film-a-21")
    tail = _teka(space, f"film-{B}-op1-spr-21", B, _n(3, 5), shifra="ДАЧО 999-1-21",
                 job=(B, 2), run="film-b-21")
    sosid = _teka(space, "op1-spr-22", B, _n(4, 5), shifra="ДАЧО 999-1-22",
                  job=(B, 0), run="op1-spr-22")
    _fresh()
    return head, tail, sosid


def _pieces(head: Path, tail: Path) -> list[Any]:
    return [J.Piece(head, "0005.jpg", "0006.jpg"), J.Piece(tail, "0003.jpg", "0005.jpg")]


# ── правило ──────────────────────────────────────────────────────────────────
def test_zsuv_zi_zavdannia_i_pasporta(tmp_path: Path) -> None:
    assert FN.shift_of(tmp_path) is None
    (tmp_path / FN.JOB_FILE).write_text(json.dumps({"dgs": B, "seq_offset": 155}), encoding="utf-8")
    sh = FN.shift_of(tmp_path)
    assert sh == {"dgs": B, "offset": 155}
    assert (FN.film_no(156, sh), FN.film_no(155, sh), FN.film_no(None, sh)) == (1, None, None)
    # паспорт каже своє — він важить більше за завдання; нуль — «зсуву немає»
    (tmp_path / "_source.json").write_text(json.dumps({FN.FIELD: {"dgs": B, "offset": 0}}),
                                           encoding="utf-8")
    assert FN.shift_of(tmp_path) is None
    # уривок плівки, перелічений з меншого номера: зсув від'ємний
    assert FN.film_no(4, {"dgs": B, "offset": -529}) == 533


@pytest.mark.parametrize("job", [{"dgs": B, "seq_offset": 0}, {"dgs": B}, {"dgs": "", "seq_offset": 5},
                                 {"dgs": "2328630", "seq_offset": 5}, {"dgs": B, "seq_offset": "x"}])
def test_bez_zsuvu(tmp_path: Path, job: dict[str, Any]) -> None:
    (tmp_path / FN.JOB_FILE).write_text(json.dumps(job), encoding="utf-8")
    assert FN.shift_of(tmp_path) is None
    assert FN.film_no(37, None) == 37


# ── склейка ──────────────────────────────────────────────────────────────────
def test_skleika_zi_zsuvom_ne_peretynaie_susida(space: Path, dvi: tuple[Path, Path, Path]) -> None:
    head, tail, _sosid = dvi
    dest = space / "data" / "raw" / "dacho_999" / "op1-spr-21"
    got = J.join(dest, _pieces(head, tail), shifra="ДАЧО 999-1-21")

    # ім'я кадру несе кадр плівки, а не номер файла теки
    want = [f"0001_{A}_0005.jpg", f"0002_{A}_0006.jpg",
            f"0003_{B}_0001.jpg", f"0004_{B}_0002.jpg", f"0005_{B}_0003.jpg"]
    man = _json(dest / "_r2_frames.json")
    assert [f["name"] for f in man["frames"]] == want
    assert man["frames"][2]["src"] == {"film": B, "name": "0003.jpg"}
    assert man["parts"][1]["names_in_archive"][want[2]] == "0003.jpg"
    run = space / "reports" / "htr" / got["runs"][""]
    assert (run / f"0003_{B}_0001.txt").read_text(encoding="utf-8") == "film-b-21 0003.jpg\n"
    side = _json(dest / "_source.json")
    assert [j.get("offset") for j in side["join_from"]] == [None, 2]

    # кожен кадр справи заявляє саме той кадр котушки, з якого його взято
    idx = OW.index()
    real = OW._real(dest)
    src = [(head, x) for x in _n(5, 6)] + [(tail, x) for x in _n(3, 5)]
    assert [OW.claim_of(idx, real, x) for x in want] == \
        [OW.to_reel(idx, OW._real(d), x) for d, x in src]
    assert OW.claim_of(idx, real, want[2]) == (f"DGS:{B}", 1)
    # читання плівок сховано під справою, сусідня справа жива цілою
    assert OW.live_pages("film-a-21") == OW.live_pages("film-b-21") == frozenset()
    assert OW.hidden("op1-spr-22") is None

    again = J.join(dest, _pieces(head, tail), shifra="ДАЧО 999-1-21")
    assert again["made"] == 0 and again["runs"] == got["runs"]

    J.undo(dest)
    assert not dest.exists() and not run.exists()
    assert not OW.hidden("film-b-21")


def test_spravzhnii_peretyn_pid_inshymy_imenamy_vidmovliaie(space: Path) -> None:
    """Імена різні, кадри ті самі: 0003–0005 зі зсувом 2 — це кадри 1–3."""
    head = _teka(space, f"film-{A}-op1-spr-21", A, _n(5, 6), shifra="ДАЧО 999-1-21")
    tail = _teka(space, f"film-{B}-op1-spr-21", B, _n(3, 5), shifra="ДАЧО 999-1-21",
                 job=(B, 2), run="film-b-21")
    _teka(space, "op1-spr-20", B, _n(1, 2), shifra="ДАЧО 999-1-20", run="op1-spr-20")
    _fresh()
    with pytest.raises(J.JoinError, match="2 кадрів уже має читання іншої справи"):
        J.plan(space / "data" / "raw" / "dacho_999" / "op1-spr-21", _pieces(head, tail),
               shifra="ДАЧО 999-1-21")


def test_skleika_do_obliku_zsuvu_lyshaietsia_iak_bula(space: Path, monkeypatch: pytest.MonkeyPatch,
                                                      dvi: tuple[Path, Path, Path]) -> None:
    head, tail, _sosid = dvi
    dest = space / "data" / "raw" / "dacho_999" / "op1-spr-21"
    with monkeypatch.context() as m:
        m.setattr(J, "_shifted", lambda piece, first: ("", 0))
        was = J.join(dest, _pieces(head, tail), shifra="ДАЧО 999-1-21")
    assert was["last"] == f"0005_{B}_0005.jpg"

    again = J.join(dest, _pieces(head, tail), shifra="ДАЧО 999-1-21")
    assert again["made"] == 0 and again["last"] == was["last"]
    assert all("offset" not in j for j in _json(dest / "_source.json")["join_from"])
    # заява однаково йде на справжній кадр котушки: зсув знає тека плівки
    assert OW.claim_of(OW.index(), OW._real(dest), was["last"]) == (f"DGS:{B}", 3)


def test_doklenyi_khvist_distaie_kadr_plivky(space: Path, dvi: tuple[Path, Path, Path]) -> None:
    """У теці справи лежить сама голова (зсуву в ній немає) — це не «стара склейка»."""
    head, tail, _sosid = dvi
    dest = space / "data" / "raw" / "dacho_999" / "op1-spr-21"
    J.join(dest, _pieces(head, tail)[:1], shifra="ДАЧО 999-1-21")
    got = J.join(dest, _pieces(head, tail), shifra="ДАЧО 999-1-21")
    assert got["last"] == f"0005_{B}_0003.jpg"
    assert [j.get("offset") for j in _json(dest / "_source.json")["join_from"]] == [None, 2]


def test_teka_bez_zsuvu_iak_dosi(space: Path) -> None:
    head = _teka(space, f"film-{A}", A, _n(1, 6), shifra="ДАЧО 999-1-29", job=(A, 0))
    tail = _teka(space, f"film-{B}", B, _n(1, 5), shifra="ДАЧО 999-1-38")
    dest = space / "data" / "raw" / "dacho_999" / "op1-spr-35"
    J.join(dest, [J.Piece(head, "0005.jpg", "0006.jpg"), J.Piece(tail, "0001.jpg", "0002.jpg")],
           shifra="ДАЧО 999-1-35")
    assert [f["name"] for f in _json(dest / "_r2_frames.json")["frames"]] == [
        f"0001_{A}_0005.jpg", f"0002_{A}_0006.jpg", f"0003_{B}_0001.jpg", f"0004_{B}_0002.jpg"]
    assert all("offset" not in j for j in _json(dest / "_source.json")["join_from"])
    # відбитки котушок без зсуву — ті самі, що й були: нового ключа в них немає
    recs = OW.index().folders.values()
    assert recs and not any("shift" in r for r in recs)
    assert all("shift" not in OW._fields(r, OW._FP_FIELDS) for r in recs)


# ── дві плівки в одній теці ──────────────────────────────────────────────────
def _plivka(space: Path, dgs: str, n: int) -> str:
    _teka(space, f"film-{dgs}", dgs, _n(1, n), run=f"film-{dgs}",
          split_into=["DACHO/999/1/1"])
    return f"film-{dgs}"


def test_dvi_plivky_v_teci_khovaiut_kozhna_svoie(space: Path) -> None:
    """Файли 0001–0002 — плівка A з паспорта, 0003–0004 — плівка B зі зсувом 2."""
    a, b = _plivka(space, A, 5), _plivka(space, B, 5)
    _teka(space, "op1-spr-700", A, _n(1, 4), shifra="ДАЧО 999-1-700", job=(B, 2),
          run="op1-spr-700")
    _fresh()
    assert OW.hidden(a) == {"0001", "0002"}
    assert OW.hidden(b) == {"0001", "0002"}


def test_audyt_i_osvizhennia_bachat_obydvi_plivky_teky(space: Path,
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    """`--reel <тека>` і освіження після індексу беруть обидві котушки теки, а не паспортну."""
    from nyshporka import ops_text as OT
    from nyshporka.cases import split as SPL

    _plivka(space, A, 5)
    d = _teka(space, "film-dvi", A, _n(1, 4), job=(B, 2), run="film-dvi")
    _fresh()
    both = [f"DGS:{A}", f"DGS:{B}"]
    assert OW._reels_of(OW.index(), reel=str(d)) == both
    seen: list[str] = []
    monkeypatch.setattr(SPL, "refresh", lambda *, reel, dry_run: seen.append(reel) or {})
    assert OT.auto_refresh(["film-dvi"])["reels"] == 2
    assert seen == both


def test_faily_do_zsuvu_toi_samoi_plivky_nichoho_ne_zaiavliaiut(space: Path) -> None:
    """Паспорт теки назвав лише другу плівку: чиї файли 0001–0002, не записано."""
    b = _plivka(space, B, 5)
    _teka(space, "op1-spr-701", B, _n(1, 4), shifra="ДАЧО 999-1-701", job=(B, 2),
          run="op1-spr-701")
    _fresh()
    assert OW.hidden(b) == {"0001", "0002"}, "лише кадри файлів 0003–0004"
    real = OW._real(space / "data" / "raw" / "dacho_999" / "op1-spr-701")
    assert OW.to_reel(OW.index(), real, "0002.jpg") == ("DIR:" + real, "0002")


def test_zaiava_bez_prohonu_bachyt_obydvi_plivky(space: Path) -> None:
    """Склейка взяла з теки двох плівок файли 0002–0007: краї лежать на різних котушках."""
    _plivka(space, A, 5), _plivka(space, B, 7)
    dvoi = _teka(space, "film-dvi", A, _n(1, 8), job=(B, 2))
    J.join(space / "data" / "raw" / "dacho_999" / "op1-spr-702",
           [J.Piece(dvoi, "0002.jpg", "0007.jpg")], shifra="ДАЧО 999-1-702")
    raw = space / "data" / "raw" / "dacho_999"
    assert OW.claimed_names(raw / f"film-{A}", _n(1, 5)) == {"0002.jpg"}, "кадрів 3–5 плівки A тека не має"
    assert OW.claimed_names(raw / f"film-{B}", _n(1, 7)) == set(_n(1, 5))


def test_chastyna_rozkladky_uspadkovuie_zsuv(space: Path) -> None:
    from nyshporka.cases import split as SPL

    d = _teka(space, f"film-{B}-p58", B, _n(3, 6), shifra="ДАЧО 999-1-58", job=(B, 2))
    got = SPL.split(d, [("ДАЧО 999-1-58", "0003.jpg", "0004.jpg"),
                        ("ДАЧО 999-1-59", "0005.jpg", "0006.jpg")], rebuild=False)
    dirs = [Path(p["dir"]) for p in got["parts"] if p.get("shifra")]
    dirs = [p if p.is_absolute() else space / p for p in dirs]
    assert len(dirs) == 2
    assert all(_json(p / "_source.json")[FN.FIELD] == {"dgs": B, "offset": 2} for p in dirs)
    # плівки вже немає на диску — частина однаково знає свої кадри котушки
    assert FN.film_no(5, FN.shift_of(dirs[1])) == 3


# ── каталог FamilySearch лічить кадри плівки ─────────────────────────────────
def test_mezhi_spravy_za_katalohom_zi_zsuvom() -> None:
    from nyshporka.cases import cardread as CR

    cat = [{"ref": "999-1-21", "first": 1, "last": 300},
           {"ref": "999-1-22", "first": 301, "last": 800}]
    row = CR.Row(first="0156.jpg", last="0455.jpg", kind="case", spr=CR.UNKNOWN)
    CR.confirm_catalog([row], "ДАЧО", cat)
    assert row.spr == CR.UNKNOWN, "за номерами файлів межі не збігаються ні з чим"
    CR.confirm_catalog([row], "ДАЧО", cat, shift={"dgs": B, "offset": 155})
    assert (row.spr, row.confirmed) == ("ДАЧО 999-1-21", "catalog_bounds")

    # рядок з іншої плівки тієї самої теки каталог цієї плівки не називає
    alien = CR.Row(first="0001.jpg", last="0155.jpg", kind="case", spr=CR.UNKNOWN)
    CR.confirm_catalog([alien], "ДАЧО", cat[:1], shift={"dgs": B, "offset": 155})
    assert alien.spr == CR.UNKNOWN


def test_povnota_lichyt_kadry_plivky(monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka.search import povnota as PV
    from nyshporka.search import store as ST

    conn = sqlite3.connect(":memory:")
    conn.executescript("create table runs(id, case_dir); create table pages(run_id, stem);"
                       "insert into runs values (1, 'data/raw/dacho_999/film-b');")
    conn.executemany("insert into pages values (1, ?)", [(f"{i:04d}",) for i in range(156, 456)])
    monkeypatch.setattr(ST, "exists", lambda: True)
    monkeypatch.setattr(ST, "connect", lambda **kw: conn)
    g = {"dir": "data/raw/dacho_999/film-b", "first": 1, "last": 300,
         "shift": {"reel": f"DGS:{B}", "offset": 155}}
    assert PV._film_read([g]) == 300


def test_shyfra_promizhku_za_kadrom_plivky_a_ne_mistsem(space: Path) -> None:
    """Тека — шматок плівки з кадру 4: перша група каталогу (кадри 1–3) не її."""
    d = _teka(space, f"film-{B}-op1-spr-22", B, _n(4, 6), shifra="ДАЧО 999-1-22",
              repo="ДАЧО", catalog_groups=[{"ref": "999-1-21", "first": 1, "last": 3},
                                           {"ref": "999-1-22", "first": 4, "last": 5}])
    _fresh()
    keys = OW._gap_keys(OW.index(), OW._real(d), _n(4, 6))
    assert keys == {"0004.jpg": "DACHO/999/1/22", "0005.jpg": "DACHO/999/1/22"}
