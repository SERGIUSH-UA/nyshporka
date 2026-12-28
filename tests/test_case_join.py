"""Справа на двох котушках: `nysh cases join`.

ДАЧкО 931-1-855 (17.10.2026): голова на плівці 007803765, хвіст — на
007803766. Стережеться порядок «голова → хвіст» за наскрізним номером в імені і
те, що зайвий виклик не кладе справу поверх чужих кадрів.
"""
from __future__ import annotations

import json as _json
import os
from pathlib import Path
from typing import Any

import pytest
from _cherha import drop_space, make_space

from nyshporka.cases import join as J
from nyshporka.cases import owners as OW


def _film(root: Path, name: str, n: int) -> Path:
    d = root / name
    d.mkdir()
    for i in range(1, n + 1):
        (d / f"{i:04d}.jpg").write_bytes(b"\xff\xd8" + name.encode() + bytes([i]) + b"\xff\xd9")
    return d


@pytest.fixture
def films(tmp_path: Path) -> tuple[Path, Path]:
    return _film(tmp_path, "007803765_x", 12), _film(tmp_path, "007803766_x", 6)


def test_join_keeps_head_then_tail(films: tuple[Path, Path], tmp_path: Path) -> None:
    head, tail = films
    got = J.join(tmp_path / "op1-spr-855",
                 [J.Piece(head, "0009.jpg", "0012.jpg"), J.Piece(tail, "0002.jpg", "0004.jpg")])
    names = sorted(p.name for p in (tmp_path / "op1-spr-855").glob("*.jpg"))
    assert names == ["0001_007803765_0009.jpg", "0002_007803765_0010.jpg",
                     "0003_007803765_0011.jpg", "0004_007803765_0012.jpg",
                     "0005_007803766_0002.jpg", "0006_007803766_0003.jpg",
                     "0007_007803766_0004.jpg"]
    assert got["frames"] == 7
    a = (tmp_path / "op1-spr-855" / "0005_007803766_0002.jpg").stat()
    b = (tail / "0002.jpg").stat()
    assert os.path.samestat(a, b)          # жорстке посилання, не копія
    again = J.join(tmp_path / "op1-spr-855",
                   [J.Piece(head, "0009.jpg", "0012.jpg"), J.Piece(tail, "0002.jpg", "0004.jpg")])
    assert again["made"] == 0               # повтор нічого не дублює


def test_join_head_dgs_greater_than_tail(tmp_path: Path) -> None:
    """DGS голови більший за DGS хвоста (007810475 → 007810474): порядок — за --part."""
    head = _film(tmp_path, "007810475_x", 12)
    tail = _film(tmp_path, "007810474_x", 6)
    dest = tmp_path / "op1-spr-889"
    got = J.join(dest, [J.Piece(head, "0009.jpg", "0012.jpg"), J.Piece(tail, "0002.jpg", "0004.jpg")])
    names = sorted(p.name for p in dest.glob("*.jpg"))
    assert [n.split("_", 1)[1] for n in names] == [
        "007810475_0009.jpg", "007810475_0010.jpg", "007810475_0011.jpg",
        "007810475_0012.jpg", "007810474_0002.jpg", "007810474_0003.jpg", "007810474_0004.jpg"]
    assert got["first"].startswith("0001_007810475") and got["last"].startswith("0007_007810474")
    # конвеєр читає теку сортуванням імен
    from nyshporka.share import align
    assert [p.name for p in align.frames_sorted(dest)] == names
    again = J.join(dest, [J.Piece(head, "0009.jpg", "0012.jpg"), J.Piece(tail, "0002.jpg", "0004.jpg")])
    assert again["made"] == 0


def test_join_legacy_folder_still_completes(films: tuple[Path, Path], tmp_path: Path) -> None:
    """Тека старого зразка `<плівка>_<кадр>` не стає «чужою»: доробляється в тому ж зразку."""
    head, tail = films
    dest = tmp_path / "old"
    dest.mkdir()
    os.link(head / "0009.jpg", dest / "007803765_0009.jpg")
    rows = J.plan(dest, [J.Piece(head, "0009.jpg", "0010.jpg"), J.Piece(tail, "0002.jpg", "0003.jpg")])
    assert [r["dst"] for r in rows] == ["007803765_0009.jpg", "007803765_0010.jpg",
                                         "007803766_0002.jpg", "007803766_0003.jpg"]


def test_join_single_piece_cuts_part_of_film(films: tuple[Path, Path], tmp_path: Path) -> None:
    head, _ = films
    got = J.join(tmp_path / "one", [J.Piece(head, "0009.jpg", "0011.jpg")])
    assert got["frames"] == 3 and got["first"] == "0001_007803765_0009.jpg"


def test_join_refuses_alien_frames(films: tuple[Path, Path], tmp_path: Path) -> None:
    head, tail = films
    d = tmp_path / "busy"
    d.mkdir()
    (d / "0001.jpg").write_bytes(b"\xff\xd8x\xff\xd9")
    with pytest.raises(J.JoinError, match="інші кадри"):
        J.plan(d, [J.Piece(head, "0009.jpg", "0012.jpg"), J.Piece(tail, "0002.jpg", "0004.jpg")])


def test_join_refuses_missing_file_and_no_pieces(films: tuple[Path, Path],
                                                    tmp_path: Path) -> None:
    head, tail = films
    with pytest.raises(J.JoinError, match="немає"):
        J.plan(tmp_path / "d", [J.Piece(head, "0009.jpg", "0099.jpg"),
                                J.Piece(tail, "0002.jpg", "0004.jpg")])
    with pytest.raises(J.JoinError, match="жодної"):
        J.plan(tmp_path / "d", [])


def test_parse_piece() -> None:
    p = J.parse_piece("data/raw/x/007803765_931=0821.jpg..0973.jpg")
    assert (p.src.name, p.first, p.last) == ("007803765_931", "0821.jpg", "0973.jpg")
    with pytest.raises(J.JoinError):
        J.parse_piece("0821.jpg..0973.jpg")


# ── прочитані плівки з кадрами в бакеті ─────────────────────────────────────
# ЦДІАК 127-1012-535 (29.10.2026): голова на плівці 007800124, хвіст — на
# 007800789; обидві прочитано трьома голосами, кадри лежать архівами R2.


@pytest.fixture
def space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    make_space(tmp_path, monkeypatch)
    yield tmp_path
    drop_space()


def _r2_film(space: Path, dgs: str, n: int, *, shifra: str, run: str) -> Path:
    """Плівка «лише прогнати»: у теці паспорт і маніфест, прогін і голос — у reports."""
    from nyshporka.cases import register as REG

    d = space / "data" / "raw" / "cdiak_127" / f"film-{dgs}"
    d.mkdir(parents=True)
    names = [f"{i:04d}.jpg" for i in range(1, n + 1)]
    (d / "_r2_frames.json").write_text(_json.dumps({
        "frames": [{"name": x, "size": 10, "w": 4, "h": 3, "sha256": dgs + x} for x in names],
        "parts": [{"key": f"cases/{dgs}/part-001.tar", "frames": names[:3], "bytes": 30},
                  {"key": f"cases/{dgs}/part-002.tar", "frames": names[3:], "bytes": 30}],
        "bucket": "test-bucket", "dgs": dgs}), encoding="utf-8")
    (d / "_fs_meta.json").write_text(_json.dumps({Path(x).stem: f"id-{dgs}-{x}" for x in names}),
                                     encoding="utf-8")
    REG.describe(d, shifra=shifra, dgs=dgs)
    for name, voice in ((run, False), (run + "-diak_v10", True)):
        out = space / "reports" / "htr" / name
        out.mkdir(parents=True)
        for x in names:
            (out / f"{Path(x).stem}.txt").write_text(f"{dgs} {x} {'дяк' if voice else 'писар'}\n",
                                                     encoding="utf-8")
            if not voice:
                (out / f"{Path(x).stem}.lines.json").write_text("{}", encoding="utf-8")
        (out / "_htr_meta.json").write_text(_json.dumps({
            "case_dir": str(d), "case_key": "", "frames_total": n,
            "model": "diak_cyr_v10.mlmodel" if voice else "pysar_x18_v1.pt",
            "done": n if voice else True, "stages_total": {"seg": 1.0},
            "failed": [names[-1]], "pages": {x: {"lines": 1} for x in names}}), encoding="utf-8")
    return d


@pytest.fixture
def two(space: Path) -> tuple[Path, Path]:
    from nyshporka.cases import db

    head = _r2_film(space, "007800124", 6, shifra="ЦДІАК 127-1012-529", run="film-007800124")
    tail = _r2_film(space, "007800789", 5, shifra="ЦДІАК 127-1012-538", run="film-007800789")
    db.rebuild(rescan=True)
    return head, tail


def _pieces(head: Path, tail: Path) -> list[J.Piece]:
    return [J.Piece(head, "0005.jpg", "0006.jpg"), J.Piece(tail, "0001.jpg", "0002.jpg")]


def test_r2_plivky_zvodiatsia_z_tekstom(space: Path, two: tuple[Path, Path]) -> None:
    from nyshporka.pagestore import store as PS
    from nyshporka.pagestore.models import PageNote

    head, tail = two
    PS.annotate_pages(PS.resolve_case("ЦДІАК 127-1012-538"),
                      [PageNote(scan="0002.jpg", page_type="birth", surnames=["Дідик"])])
    dest = space / "data" / "raw" / "cdiak_127" / "op1012-spr-535"

    got = J.join(dest, _pieces(head, tail), shifra="ЦДІАК 127-1012-535")

    want = ["0001_007800124_0005.jpg", "0002_007800124_0006.jpg",
            "0003_007800789_0001.jpg", "0004_007800789_0002.jpg"]
    assert not list(dest.glob("*.jpg")), "кадрів на диску не було"
    man = _json.loads((dest / "_r2_frames.json").read_text(encoding="utf-8"))
    assert [f["name"] for f in man["frames"]] == want and man["joined"] is True
    assert man["frames"][2]["src"] == {"film": "007800789", "name": "0001.jpg"}
    assert man["frames"][2]["sha256"] == "0078007890001.jpg"
    assert [(p["key"], p["names_in_archive"]) for p in man["parts"]] == [
        ("cases/007800124/part-002.tar", {want[0]: "0005.jpg", want[1]: "0006.jpg"}),
        ("cases/007800789/part-001.tar", {want[2]: "0001.jpg", want[3]: "0002.jpg"})]

    # прогін і голос справи — сторінки під новими іменами, мета справи
    assert got["key"] == "CDIAK/127/1012/535"
    assert got["runs"] == {"": "op1012-spr-535", "-diak_v10": "op1012-spr-535-diak_v10"}
    run = space / "reports" / "htr" / "op1012-spr-535"
    assert sorted(p.name for p in run.glob("0*")) == sorted(
        [Path(x).stem + s for x in want for s in (".txt", ".lines.json")])
    assert (run / "0003_007800789_0001.txt").read_text(encoding="utf-8") == "007800789 0001.jpg писар\n"
    meta = _json.loads((run / "_htr_meta.json").read_text(encoding="utf-8"))
    assert (meta["case_key"], meta["frames_total"], meta["done"]) == ("CDIAK/127/1012/535", 4, True)
    assert sorted(meta["pages"]) == want and meta["failed"] == ["0002_007800124_0006.jpg"]
    assert "stages_total" not in meta and [j["run"] for j in meta["join_from"]] == [
        "film-007800124", "film-007800789"]
    voice = _json.loads((space / "reports/htr/op1012-spr-535-diak_v10/_htr_meta.json").read_text(
        encoding="utf-8"))
    assert voice["done"] == 4, "у теці голосу `done` — число сторінок"

    # паспорт, ідентифікатори FS, нотатка сховища сторінок
    side = _json.loads((dest / "_source.json").read_text(encoding="utf-8"))
    assert side["shifra"] == "ЦДІАК 127-1012-535" and side["frames_remote"] is True
    assert side["r2_keys"] == ["cases/007800124/part-002.tar", "cases/007800789/part-001.tar"]
    assert [j["film"] for j in side["join_from"]] == ["007800124", "007800789"]
    fs = _json.loads((dest / "_fs_meta.json").read_text(encoding="utf-8"))
    assert fs["0004_007800789_0002"] == "id-007800789-0002.jpg"
    assert got["notes_moved"] == 1
    cf = PS.load_case(PS.resolve_case("ЦДІАК 127-1012-535"))
    assert list(cf.pages) == ["0004_007800789_0002.jpg"]
    assert cf.pages["0004_007800789_0002.jpg"].surnames == ["Дідик"]

    again = J.join(dest, _pieces(head, tail), shifra="ЦДІАК 127-1012-535")
    assert again["made"] == 0 and again["runs"] == got["runs"]


def test_chastyny_spravy_tsilymy_plivkamy_znimaiutsia(space: Path) -> None:
    """Частини однієї справи на окремих плівках («д. 502», «д. 502-2» каталогу FS)
    після збирання справами не лишаються: в Супрягу пішли б і частини, і ціла
    (29.10.2026: 12 частин ДАОО ф.37)."""
    from nyshporka import library as L
    from nyshporka.cases import db

    a = _r2_film(space, "005685657", 4, shifra="ЦДІАК 127-1012-502", run="film-005685657")
    b = _r2_film(space, "005685658", 3, shifra="ЦДІАК 127-1012-502_2", run="film-005685658")
    db.rebuild(rescan=True)
    dest = space / "data" / "raw" / "cdiak_127" / "op1012-spr-502"
    pieces = [J.Piece(a, "0001.jpg", "0004.jpg"), J.Piece(b, "0001.jpg", "0003.jpg")]

    got = J.join(dest, pieces, shifra="ЦДІАК 127-1012-502", rebuild=False)

    assert sorted(got["retired"]) == sorted([str(a), str(b)])
    for d, run in ((a, "film-005685657"), (b, "film-005685658")):
        side = _json.loads((d / "_source.json").read_text(encoding="utf-8"))
        assert side["joined_into"] == "CDIAK/127/1012/502"
        assert sorted(side["joined_runs"]) == [run, run + "-diak_v10"]
        meta = _json.loads((space / "reports/htr" / run / "_htr_meta.json").read_text(encoding="utf-8"))
        # мету не позначено; сторінки плівки забрала справа обома голосами
        assert "superseded" not in meta
        assert OW.live_pages(run) == frozenset() == OW.live_pages(run + "-diak_v10")
        assert L.split_into(str(d.relative_to(L.case_base())).replace("\\", "/")) == [
            "CDIAK/127/1012/502"]

    # повтор доробляє те саме: прогони частин — з паспорта, текст на місці
    again = J.join(dest, pieces, shifra="ЦДІАК 127-1012-502", rebuild=False)
    assert again["runs"] == got["runs"] and again["made"] == 0

    # шматок плівки (не вся тека) нічого не знімає: решта плівки — інші справи
    c = _r2_film(space, "005685700", 5, shifra="ЦДІАК 127-1012-510", run="film-005685700")
    got = J.join(space / "data" / "raw" / "cdiak_127" / "op1012-spr-511",
                 [J.Piece(c, "0004.jpg", "0005.jpg")], shifra="ЦДІАК 127-1012-511", rebuild=False)
    assert got["retired"] == [] and "joined_into" not in _json.loads(
        (c / "_source.json").read_text(encoding="utf-8"))


def test_rozkladena_plivka_viddaie_tekst_z_zhurnalu(space: Path, two: tuple[Path, Path]) -> None:
    """Плівку вже розкладено, шматок справи лишився поза справами (`-`)."""
    from nyshporka.cases import split as SPL

    head, tail = two
    SPL.split(tail, [("-", "0001.jpg", "0002.jpg"), ("537", "0003.jpg", "0004.jpg"),
                     ("538", "0005.jpg", "0005.jpg")], rebuild=False)
    dest = space / "data" / "raw" / "cdiak_127" / "op1012-spr-535"

    got = J.join(dest, _pieces(head, tail), shifra="ЦДІАК 127-1012-535", rebuild=False)

    run = space / "reports" / "htr" / got["runs"][""]
    assert (run / "0004_007800789_0002.txt").read_text(encoding="utf-8") == "007800789 0002.jpg писар\n"


def test_prochytane_bez_shyfry_vidmovliaie(space: Path, two: tuple[Path, Path]) -> None:
    head, tail = two
    with pytest.raises(J.JoinError, match="--shifra"):
        J.join(space / "x", _pieces(head, tail))
    assert not (space / "x").exists(), "відмова до запису"


def test_zmishani_chastyny_vidmovliaiut(space: Path, two: tuple[Path, Path], tmp_path: Path) -> None:
    head, _ = two
    disk = _film(tmp_path, "007899999_x", 3)
    with pytest.raises(J.JoinError, match="змішано"):
        J.plan(tmp_path / "y", [J.Piece(head, "0005.jpg", "0006.jpg"),
                                J.Piece(disk, "0001.jpg", "0002.jpg")])


def test_zibrana_z_bakieta_khmara_ne_perechytuie(space: Path, two: tuple[Path, Path]) -> None:
    from nyshporka.cloud import go as G

    head, tail = two
    dest = space / "data" / "raw" / "cdiak_127" / "op1012-spr-535"
    J.join(dest, _pieces(head, tail), shifra="ЦДІАК 127-1012-535", rebuild=False)

    assert G.joined_remote(dest) is True
    assert G.joined_remote(head) is False


# ── плівка, що вся розійшлась по склейках ───────────────────────────────────
# ANRM 211-20 (04.11.2026): плівка 005613345 — кінець справи 16 (к.1–1011) і
# початок справи 17 (к.1012–1035). Жодна склейка не бере її цілою, і доти вона
# лишалась у бібліотеці «справою 211-20-16» поруч зі склеєною — пішла б у пул.


def _side(d: Path) -> dict:
    return _json.loads((d / "_source.json").read_text(encoding="utf-8"))


def _meta(space: Path, run: str) -> dict:
    return _json.loads((space / "reports/htr" / run / "_htr_meta.json").read_text(encoding="utf-8"))


def test_plivka_dvokh_skleiok_znimaietsia_pislia_druhoi(space: Path) -> None:
    from nyshporka import library as L
    from nyshporka.cases import db

    a = _r2_film(space, "005613344", 4, shifra="ANRM 211-20-15", run="film-005613344")
    b = _r2_film(space, "005613345", 6, shifra="ANRM 211-20-16", run="film-005613345")
    c = _r2_film(space, "005613346", 3, shifra="ANRM 211-20-17", run="film-005613346")
    db.rebuild(rescan=True)
    raw = space / "data" / "raw" / "cdiak_127"

    first = J.join(raw / "op20-spr-16", [J.Piece(a, "0001.jpg", "0004.jpg"),
                                         J.Piece(b, "0001.jpg", "0003.jpg")],
                   shifra="ANRM 211-20-16", rebuild=False)
    assert first["retired"] == [str(a)], "шматок b — ще не вся плівка"
    side = _side(b)
    assert "split_into" not in side and [p["key"] for p in side["joined_parts"]] == [
        "ANRM/211/20/16"]

    second = J.join(raw / "op20-spr-17", [J.Piece(b, "0004.jpg", "0006.jpg"),
                                          J.Piece(c, "0001.jpg", "0003.jpg")],
                    shifra="ANRM 211-20-17", rebuild=False)

    assert sorted(second["retired"]) == sorted([str(b), str(c)])
    side = _side(b)
    assert side["split_into"] == ["ANRM/211/20/16", "ANRM/211/20/17"]
    assert sorted(side["joined_runs"]) == ["film-005613345", "film-005613345-diak_v10"]
    assert L.split_into(str(b.relative_to(L.case_base())).replace("\\", "/")) == [
        "ANRM/211/20/16", "ANRM/211/20/17"]
    assert "superseded" not in _meta(space, "film-005613345")
    assert OW.live_pages("film-005613345") == frozenset()

    # повтор склейки бере прогони заміщеної плівки з паспорта й доробляє те саме
    again = J.join(raw / "op20-spr-17", [J.Piece(b, "0004.jpg", "0006.jpg"),
                                         J.Piece(c, "0001.jpg", "0003.jpg")],
                   shifra="ANRM 211-20-17", rebuild=False)
    assert again["runs"] == second["runs"] and again["made"] == 0


def test_chuzhyi_khvist_plivky_nazyvaietsia_poza_spravamy(space: Path) -> None:
    """ANRM 134-2-56: к.0871 плівки 005773174 — останній кадр справи 55, решта —
    голова справи 56. Справ у карті немає, тож `split` відмовляв («менше двох
    справ»), а плівка лишалась «справою 134-2-56»."""
    from nyshporka.cases import db
    from nyshporka.cases import split as SPL

    a = _r2_film(space, "005773174", 4, shifra="ANRM 134-2-56", run="film-005773174")
    b = _r2_film(space, "005773175", 3, shifra="ANRM 134-2-57", run="film-005773175")
    db.rebuild(rescan=True)
    J.join(space / "data" / "raw" / "cdiak_127" / "op2-spr-56",
           [J.Piece(a, "0002.jpg", "0004.jpg"), J.Piece(b, "0001.jpg", "0003.jpg")],
           shifra="ANRM 134-2-56", rebuild=False)
    assert "split_into" not in _side(a)

    assert SPL.rest_only(a, [("56", "0001.jpg", "0001.jpg")]) is None, "у карті справа"
    with pytest.raises(SPL.SplitError, match="не забрала жодна склейка"):
        SPL.rest_only(a, [("-", "0004.jpg", "0004.jpg")])   # к.0001 лишився нічиїм
    proba = SPL.rest_only(a, [("-", "0001.jpg", "0001.jpg")], dry_run=True)
    assert proba is not None and proba["dry_run"] and "split_into" not in _side(a)

    got = SPL.rest_only(a, [("-", "0001.jpg", "0001.jpg")])

    assert got is not None and got["split_into"] == ["ANRM/134/2/56"]
    assert (got["claimed"], got["outside"]) == (3, 1)
    assert _side(a)["split_into"] == ["ANRM/134/2/56"]
    # кадр «-» лишається живим у прогоні плівки, решту несе справа
    assert "superseded" not in _meta(space, "film-005773174")
    assert OW.live_pages("film-005773174") == {"0001"}


def test_kray_plivky_pidkazuie_mozhlyvyi_shmatok(space: Path) -> None:
    """Частина справи після `split` проходить ворота 75 % (знаменник — свої
    кадри): ANRM 211-20-22 — 280 кадрів кінця плівки з 614."""
    from nyshporka.cases import db
    from nyshporka.cases import split as SPL
    from nyshporka.share import kray

    f = _r2_film(space, "005613354", 6, shifra="ANRM 211-20-21", run="film-005613354")
    g = _r2_film(space, "005613355", 4, shifra="ANRM 211-20-23", run="film-005613355")
    db.rebuild(rescan=True)
    got = SPL.split(f, [("-", "0001.jpg", "0002.jpg"), ("21", "0003.jpg", "0004.jpg"),
                        ("22", "0005.jpg", "0006.jpg")], rebuild=False)
    dirs = {p["spr"]: space / p["dir"] for p in got["parts"] if p.get("dir")}

    assert kray.check(dirs["21"]) == []
    tail = kray.check(dirs["22"])
    assert [w["code"] for w in tail] == ["kray_plivky"] and "останнього кадру" in tail[0]["text"]

    # склейка, що починається з першого кадру плівки, — голова могла бути раніше
    dest = space / "data" / "raw" / "anrm_211" / "op20-spr-23"
    J.join(dest, [J.Piece(g, "0001.jpg", "0004.jpg")], shifra="ANRM 211-20-23", rebuild=False)
    both = kray.check(dest)
    assert [("першого" in w["text"], "останнього" in w["text"]) for w in both] == [
        (True, False), (False, True)]


# ── зняти склейку ────────────────────────────────────────────────────────────
# ANRM 195-1-50 (10.11.2026): голова на плівці 007787447 (к.911–1120, кінець —
# «CONTINUED ON»), а склейка взяла наступну плівку 007787448 цілою. Справі на
# ній належить лише пункт 1 (к.1–69), решта — ще 11 справ фонду 195.


def test_znyattia_skleiky_povertaie_chastyny(space: Path, two: tuple[Path, Path]) -> None:
    from nyshporka.cases import split as SPL
    from nyshporka.pagestore import store as PS
    from nyshporka.pagestore.models import PageNote

    head, tail = two
    PS.annotate_pages(PS.resolve_case("ЦДІАК 127-1012-538"),
                      [PageNote(scan="0002.jpg", page_type="birth", surnames=["Дідик"])])
    dest = space / "data" / "raw" / "cdiak_127" / "op1012-spr-535"
    wrong = [J.Piece(head, "0001.jpg", "0006.jpg"), J.Piece(tail, "0001.jpg", "0005.jpg")]
    got = J.join(dest, wrong, shifra="ЦДІАК 127-1012-535", rebuild=False)
    assert sorted(got["retired"]) == sorted([str(head), str(tail)])
    before = {d: _side(d) for d in (head, tail)}

    proba = J.undo_plan(dest)
    assert proba["dry_run"] and sorted(proba["runs_removed"]) == sorted(got["runs"].values())
    assert {d: _side(d) for d in (head, tail)} == before, "проба нічого не пише"
    assert (dest / J.JOURNAL).is_file()

    done = J.undo(dest, rebuild=False)

    assert sorted(done["runs_removed"]) == ["op1012-spr-535", "op1012-spr-535-diak_v10"]
    assert not (space / "reports/htr/op1012-spr-535").exists()
    assert not dest.exists(), "тека склейки прибрана цілком"
    for d, run in ((head, "film-007800124"), (tail, "film-007800789")):
        side = _side(d)
        assert "joined_into" not in side and "joined_runs" not in side
        assert "superseded" not in _meta(space, run)
        assert "superseded" not in _meta(space, run + "-diak_v10")
    assert done["notes_moved"] == 1
    cf = PS.load_case(PS.resolve_case("ЦДІАК 127-1012-538"))
    assert list(cf.pages) == ["0002.jpg"] and cf.pages["0002.jpg"].surnames == ["Дідик"]

    # тепер правильна склейка: з хвостової плівки — лише перший пункт
    right = J.join(dest, [J.Piece(head, "0001.jpg", "0006.jpg"),
                          J.Piece(tail, "0001.jpg", "0002.jpg")],
                   shifra="ЦДІАК 127-1012-535", rebuild=False)
    assert right["frames"] == 8 and right["retired"] == [str(head)]
    assert [p["key"] for p in _side(tail)["joined_parts"]] == ["CDIAK/127/1012/535"]
    # а решту хвостової плівки — на справи
    SPL.split(tail, [("-", "0001.jpg", "0002.jpg"), ("537", "0003.jpg", "0004.jpg"),
                     ("538", "0005.jpg", "0005.jpg")], rebuild=False)
    assert _side(tail)["split_into"]


def test_znyattia_druhoi_skleiky_vertaie_plivku_v_biblioteku(space: Path) -> None:
    """Плівку зняло покриття двома склейками (`retire_if_covered`); зняли другу —
    плівка знову справа, а перша склейка свій шматок тримає."""
    from nyshporka.cases import db

    a = _r2_film(space, "005613344", 4, shifra="ANRM 211-20-15", run="film-005613344")
    b = _r2_film(space, "005613345", 6, shifra="ANRM 211-20-16", run="film-005613345")
    c = _r2_film(space, "005613346", 3, shifra="ANRM 211-20-17", run="film-005613346")
    db.rebuild(rescan=True)
    raw = space / "data" / "raw" / "cdiak_127"
    J.join(raw / "op20-spr-16", [J.Piece(a, "0001.jpg", "0004.jpg"),
                                 J.Piece(b, "0001.jpg", "0003.jpg")],
           shifra="ANRM 211-20-16", rebuild=False)
    after_first = _side(b)
    J.join(raw / "op20-spr-17", [J.Piece(b, "0004.jpg", "0006.jpg"),
                                 J.Piece(c, "0001.jpg", "0003.jpg")],
           shifra="ANRM 211-20-17", rebuild=False)
    assert _side(b)["split_into"] == ["ANRM/211/20/16", "ANRM/211/20/17"]

    done = J.undo(raw / "op20-spr-17", rebuild=False)

    assert _side(b) == after_first
    assert "superseded" not in _meta(space, "film-005613345")
    assert "joined_into" not in _side(c) and "superseded" not in _meta(space, "film-005613346")
    assert sorted(done["runs_restored"]) == sorted(
        ["film-005613345", "film-005613345-diak_v10", "film-005613346",
         "film-005613346-diak_v10"])
    assert (raw / "op20-spr-16" / J.JOURNAL).is_file(), "перша склейка ціла"
    assert (space / "reports/htr/op20-spr-16").is_dir()


def test_znyattia_lyshaie_zminenyi_prohin(space: Path, two: tuple[Path, Path]) -> None:
    head, tail = two
    dest = space / "data" / "raw" / "cdiak_127" / "op1012-spr-535"
    got = J.join(dest, _pieces(head, tail), shifra="ЦДІАК 127-1012-535", rebuild=False)
    run = space / "reports" / "htr" / got["runs"][""]
    (run / "0001_007800124_0005.txt").write_text("вичитано оком\n", encoding="utf-8")

    done = J.undo(dest, rebuild=False)

    assert done["runs_removed"] == ["op1012-spr-535-diak_v10"]
    assert run.is_dir() and any("змінено після склейки" in k for k in done["kept"])


def test_znyattia_kadry_na_dysku_lyshaie_chuzhe(space: Path) -> None:
    """Кадри на диску: прибираються лише жорсткі посилання склейки, плівки цілі,
    а чужий файл у теці лишає теку з поясненням."""
    head, tail = _film(space, "007803765_x", 12), _film(space, "007803766_x", 6)
    dest = space / "op1-spr-855"
    J.join(dest, [J.Piece(head, "0009.jpg", "0012.jpg"), J.Piece(tail, "0002.jpg", "0004.jpg")])
    (dest / "0005_007803766_0002.jpg").unlink()
    (dest / "0005_007803766_0002.jpg").write_bytes(b"\xff\xd8 vlasnyi \xff\xd9")
    (dest / "notatka.txt").write_text("моє", encoding="utf-8")

    done = J.undo(dest, rebuild=False)

    assert sorted(p.name for p in dest.iterdir()) == ["0005_007803766_0002.jpg", "notatka.txt"]
    assert done["files_removed"] == 7, "6 посилань склейки + журнал"
    assert any("лишились файли не зі склейки" in k for k in done["kept"])
    assert len(list(head.glob("*.jpg"))) == 12 and len(list(tail.glob("*.jpg"))) == 6


def test_skleika_z_imenem_prohonu_ne_holos_teky(space: Path) -> None:
    """ANRM 88-1-2285 (10.11.2026): тека-шматок з прогоном `op1-spr-2285`; справу
    зібрано склейкою `op1-spr-2285-joined`, і розкладка теки взяла прогони склейки
    за свої голоси — заміщувала їх і різала на частини."""
    from nyshporka.cases import db
    from nyshporka.cases import split as SPL

    a = _r2_film(space, "007787419", 6, shifra="ANRM 88-1-2285", run="op1-spr-2285")
    db.rebuild(rescan=True)
    dest = space / "data" / "raw" / "anrm_88" / "op1-spr-2285-joined"
    got = J.join(dest, [J.Piece(a, "0001.jpg", "0004.jpg")], shifra="ANRM 88-1-2285", rebuild=False)
    joined = sorted(got["runs"].values())
    assert all(r.startswith("op1-spr-2285-") for r in joined), "склейка — сусід за префіксом"

    done = SPL.split(a, [("-", "0001.jpg", "0004.jpg"), ("ANRM 88-1-2286", "0005.jpg", "0006.jpg")],
                     rebuild=False)

    for r in joined:
        assert "superseded" not in _meta(space, r), f"{r} — не голос теки"
    made = {v for p in done["parts"] for v in (p.get("runs") or {}).values()}
    assert not any("joined" in r for r in made)
    assert sorted(_json.loads((a / SPL.JOURNAL).read_text(encoding="utf-8"))["runs"]) == [
        "op1-spr-2285", "op1-spr-2285-diak_v10"]


def test_znyattia_bez_skleiky_vidmovliaie(space: Path) -> None:
    with pytest.raises(J.JoinError, match="склейки в теці немає"):
        J.undo(space / "nema")


def test_operatsiia_undo_proba_nichoho_ne_pyshe(space: Path, two: tuple[Path, Path]) -> None:
    from nyshporka import ops as O

    head, tail = two
    dest = space / "data" / "raw" / "cdiak_127" / "op1012-spr-535"
    J.join(dest, _pieces(head, tail), shifra="ЦДІАК 127-1012-535", rebuild=False)

    env = O.call("cases.join", {"dest": str(dest), "undo": True, "dry_run": True})

    assert env.ok and env.data["dry_run"] is True
    assert (dest / J.JOURNAL).is_file()
    assert not O.call("cases.join", {"dest": str(dest)}).ok, "без частин і без --undo — відмова"


def _model(space: Path, run: str, model: str, **more: object) -> None:
    f = space / "reports" / "htr" / run / "_htr_meta.json"
    meta = _json.loads(f.read_text(encoding="utf-8"))
    meta.update({"model": model, **more})
    f.write_text(_json.dumps(meta, ensure_ascii=False), encoding="utf-8")


def _drop(space: Path, run: str) -> None:
    import shutil

    shutil.rmtree(space / "reports" / "htr" / run)


DEST = Path("data/raw/cdiak_127/op1012-spr-535")
SHIFRA = "ЦДІАК 127-1012-535"


def _swap_tail(space: Path) -> None:
    """У хвості основний за іменем — Дяк без рамок, Писар із рамками — побічний."""
    base, side = (space / "reports" / "htr" / r for r in ("film-007800789",
                                                           "film-007800789-diak_v10"))
    tmp = base.with_name("tmp")
    base.rename(tmp)
    side.rename(base)
    tmp.rename(side)


def _text(space: Path, run: str, stem: str) -> str:
    return (space / "reports" / "htr" / run / f"{stem}.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize("dyak_u_holovi", [False, True])
def test_join_refuses_mixed_voice_models(space: Path, two: tuple[Path, Path],
                                         dyak_u_holovi: bool) -> None:
    """ДАСО 1191-4-55 (28.12.2026): у першій частині основний прогін — Писар, у другій — Дяк,
    а Писаря немає. Дві моделі в один прогін не зливаються, і відмова нічого не лишає на диску.
    Дяк голови рамок не має: справа, зведена ним, лишилась би без вирізок."""
    from nyshporka.cases import db

    head, tail = two
    _drop(space, "film-007800789-diak_v10")
    _model(space, "film-007800789", "pysar_cyr_v31.pt+diak_v16")
    if not dyak_u_holovi:
        _drop(space, "film-007800124-diak_v10")
    db.rebuild(rescan=True)
    for run in (J.plan, J.join):
        with pytest.raises(J.JoinError, match="рамки рядків" if dyak_u_holovi
                           else "немає спільного прогону") as exc:
            run(space / DEST, _pieces(head, tail), shifra=SHIFRA)
        assert "pysar_x18_v1.pt" in str(exc.value) and "очитайте" in str(exc.value)
    assert not (space / DEST).exists(), "відмова — до першого запису"
    assert not (space / "reports" / "htr" / DEST.name).exists()


def test_proba_bez_shyfry_vidmovliaie_yak_i_zbyrannia(space: Path, two: tuple[Path, Path]) -> None:
    with pytest.raises(J.JoinError, match="--shifra"):
        J.plan(space / DEST, _pieces(*two))


def test_holosy_zvodiatsia_za_modelliu_a_ne_za_imenem(space: Path, two: tuple[Path, Path]) -> None:
    """У хвості Дяк — основний за іменем, Писар — побічний: пара шукається за моделлю."""
    _swap_tail(space)
    got = J.join(space / DEST, _pieces(*two), shifra=SHIFRA)
    assert got["voices_skipped"] == []
    base, voice = (_meta(space, got["runs"][k]) for k in ("", "-diak_v10"))
    assert [j["run"] for j in base["join_from"]] == ["film-007800124", "film-007800789-diak_v10"]
    assert [j["run"] for j in voice["join_from"]] == ["film-007800124-diak_v10", "film-007800789"]
    assert [j["model"] for j in base["join_from"]] == ["pysar_x18_v1.pt"] * 2
    assert (base["done"], voice["done"]) == (True, 4)
    assert "писар" in _text(space, got["runs"][""], "0003_007800789_0001")
    assert "дяк" in _text(space, got["runs"]["-diak_v10"], "0003_007800789_0001")


@pytest.mark.parametrize("navpaky", [False, True])
def test_spilnyi_holos_staie_osnovnym(space: Path, two: tuple[Path, Path], navpaky: bool) -> None:
    """Писар є в обох частинах, у хвості — побічним. Порядок частин не вирішує."""
    from nyshporka.cases import db

    _swap_tail(space)
    _drop(space, "film-007800124-diak_v10")
    db.rebuild(rescan=True)
    pieces = _pieces(*two)
    got = J.join(space / DEST, pieces[::-1] if navpaky else pieces, shifra=SHIFRA)
    assert got["runs"] == {"": DEST.name} and got["voices_skipped"] == ["film-007800789"]
    meta = _meta(space, DEST.name)
    assert meta["model"] == "pysar_x18_v1.pt" and meta["done"] is True


def _para(fam: dict[str, str], parts: list[list[str]], **kw: Any) -> tuple[Any, Any]:
    with pytest.MonkeyPatch.context() as m:
        m.setattr(J, "_run_meta", lambda run: {"model": fam[run]})
        return J._pair_voices(parts, **kw)


def test_holos_bez_pary_dali_ne_bere() -> None:
    """Частина без Писаря рве його голос назавжди: інакше прогін третьої плівки ставав на місце
    другої, і текст лягав на чужі кадри."""
    fam = {"a": "pysar_cyr_v31.pt", "b": "diak_v16", "c": "pysar_cyr_v31.pt",
           "c-p33": "pysar_cyr_v33.pt"}
    assert _para(fam, [["a"], ["b"], ["c", "c-p33"]]) == ({}, ["a", "b", "c", "c-p33"])


@pytest.mark.parametrize("mitka", ["cells", "vert"])
def test_klitynky_rizni_v_riznykh_chytachiv(mitka: str) -> None:
    """Клітинки бланка читає той самий читач, що й сторінку: Писареві з Дяковими не пара."""
    fam = {"a": "pysar_cyr_v31.pt", "a-d": "diak_v16", f"a-{mitka}": f"pysar_cyr_v31.pt+{mitka}",
           "b": "diak_v16", f"b-{mitka}": f"diak_v16+{mitka}"}
    parts = [["a", "a-d", f"a-{mitka}"], ["b", f"b-{mitka}"]]
    assert _para(fam, parts)[0] == {"": ["a-d", "b"]}


def test_osnovnyi_toi_v_koho_ramky() -> None:
    """Два спільні читачі: основним стає той, що дає справі рамки рядків, другий — побічним."""
    fam = {"a": "diak_v16", "a-p": "pysar_cyr_v33.pt", "b": "diak_v16", "b-p": "pysar_cyr_v33.pt"}
    got = _para(fam, [["a", "a-p"], ["b", "b-p"]], framed=lambda i, r: r in ("a", "a-p", "b-p"))
    assert got == ({"": ["a-p", "b-p"], "-diak_v16": ["a", "b"]}, [])


def test_vlasnyi_pobichnyi_holos_spravy_ne_spyniaie(space: Path, two: tuple[Path, Path]) -> None:
    """Людина дочитала зібрану справу Дяком сама: повтор його не чіпає й не відмовляє."""
    from nyshporka.cases import db

    for film in ("film-007800124", "film-007800789"):
        d = space / "reports" / "htr" / f"{film}-diak_v10"
        d.rename(d.with_name("_" + d.name))
    db.rebuild(rescan=True)
    J.join(space / DEST, _pieces(*two), shifra=SHIFRA)
    own = space / "reports" / "htr" / f"{DEST.name}-diak_v10"
    own.mkdir()
    (own / "_htr_meta.json").write_text(_json.dumps(
        {"case_dir": str(space / DEST), "model": "diak_v10", "pages": {}}), encoding="utf-8")
    for film in ("film-007800124", "film-007800789"):
        d = space / "reports" / "htr" / f"_{film}-diak_v10"
        d.rename(d.with_name(f"{film}-diak_v10"))
    db.rebuild(rescan=True)
    got = J.join(space / DEST, _pieces(*two), shifra=SHIFRA)
    assert got["runs"] == {"": DEST.name}
    assert got["voices_skipped"] == ["film-007800124-diak_v10", "film-007800789-diak_v10"]
    assert "join_from" not in _meta(space, own.name)


def test_zvedenyi_iz_chuzhoiu_chastynoiu_dlia_pryiomu_svii(space: Path,
                                                           two: tuple[Path, Path]) -> None:
    """`share import --force` заміняє лише раніше прийняте. Зведений прогін із власною
    частиною — своє, хоч інша частина і взята із Супряги."""
    from nyshporka.share import accept

    f = space / "reports" / "htr" / "film-007800789" / "_htr_meta.json"
    meta = _json.loads(f.read_text(encoding="utf-8"))
    f.write_text(_json.dumps({**meta, "shared": {"from": "Інша людина", "shifra": SHIFRA}}),
                 encoding="utf-8")
    J.join(space / DEST, _pieces(*two), shifra=SHIFRA)
    assert _meta(space, DEST.name)["shared"]
    assert accept._clashes(space / "reports" / "htr", [DEST.name]) == ([DEST.name], [])
    assert accept._clashes(space / "reports" / "htr", [f.parent.name]) == ([], [f.parent.name])


def test_dva_pysari_v_chastyni_beretsia_novishyi() -> None:
    fam = {"a": "pysar_cyr_v31.pt", "a-diak": "diak_v16",
           "b": "diak_v16", "b-p31": "pysar_cyr_v31.pt", "b-p33": "pysar_cyr_v33.pt",
           "inshyi": "pysar_cyr_v30.pt"}
    with pytest.MonkeyPatch.context() as m:
        m.setattr(J, "_run_meta", lambda run: {"model": fam[run]})
        assert J._pair_voices([["a", "a-diak"], ["b", "b-p31", "b-p33"]]) == (
            {"": ["a", "b-p33"], "-diak": ["a-diak", "b"]}, ["b-p31"])
        # прогін без спільного початку імені: і пара, і перелік «не зведено»
        assert J._pair_voices([["a"], ["b", "inshyi"]]) == ({"": ["a", "inshyi"]}, ["b"])


def test_nevidoma_model_ne_zvodyt_dvokh_chytachiv() -> None:
    fam = {"a": "", "b": "pysar_cyr_v31.pt", "c": "diak_v16", "d": "pysar_cyr_v33.pt"}
    with pytest.MonkeyPatch.context() as m:
        m.setattr(J, "_run_meta", lambda run: {"model": fam[run]})
        assert J._pair_voices([["a"], ["b"], ["c"]])[0] == {}
        assert J._pair_voices([["a"], ["b"], ["d"]])[0] == {"": ["a", "b", "d"]}


def test_rizni_versii_odniiei_modeli_zvodiatsia(space: Path, two: tuple[Path, Path]) -> None:
    """Плівки читано в різні місяці: Писар v31 і v33 — той самий голос, не привід відмовити."""
    head, tail = two
    _model(space, "film-007800124", "pysar_cyr_v31.pt")
    _model(space, "film-007800789", "pysar_cyr_v33.pt")
    dest = space / "data" / "raw" / "cdiak_127" / "op1012-spr-535"
    got = J.join(dest, _pieces(head, tail), shifra="ЦДІАК 127-1012-535")
    assert set(got["runs"]) == {"", "-diak_v10"} and got["voices_skipped"] == []


def _stara_zmishana(space: Path, two: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch,
                    *, z_modelliu: bool = False) -> None:
    """Склейка, як її робили до 0.67.0: голоси — за іменем, моделі в `join_from` не названо."""
    _swap_tail(space)
    with monkeypatch.context() as m:
        m.setattr(J, "_family_of", lambda model: "?")
        J.join(space / DEST, _pieces(*two), shifra=SHIFRA)
    for run in (DEST.name, DEST.name + "-diak_v10"):
        f = space / "reports" / "htr" / run / "_htr_meta.json"
        meta = _json.loads(f.read_text(encoding="utf-8"))
        for j in meta["join_from"]:
            if not z_modelliu:
                j.pop("model")
        f.write_text(_json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    assert "дяк" in _text(space, DEST.name, "0003_007800789_0001")


def test_stara_zmishana_skleika_prosyt_undo(space: Path, two: tuple[Path, Path],
                                            monkeypatch: pytest.MonkeyPatch) -> None:
    """Склейку, змішану до 0.67.0, повтор не «доробляє» поверх старого тексту."""
    _stara_zmishana(space, two, monkeypatch)
    for run in (J.plan, J.join):
        with pytest.raises(J.JoinError, match=r"змішано двох читачів.*--undo"):
            run(space / DEST, _pieces(*two), shifra=SHIFRA)
    J.undo(space / DEST)
    got = J.join(space / DEST, _pieces(*two), shifra=SHIFRA)
    assert "писар" in _text(space, got["runs"][""], "0003_007800789_0001")


def test_zmishana_z_pravkamy_pislia_undo_kazhe_shcho_robyty(
        space: Path, two: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    """Правлений прогін `--undo` лишає. Нове збирання не відсилає до `--undo`, якого вже нема."""
    import shutil

    _stara_zmishana(space, two, monkeypatch)
    run = space / "reports" / "htr" / DEST.name
    (run / "0003_007800789_0001.txt").write_text("правка\n", encoding="utf-8")
    assert any(DEST.name in x for x in J.undo(space / DEST)["kept"])
    with pytest.raises(J.JoinError, match="від знятої склейки") as exc:
        J.join(space / DEST, _pieces(*two), shifra=SHIFRA)
    assert "--undo" not in str(exc.value) and str(run) in str(exc.value)
    shutil.rmtree(run)
    assert J.join(space / DEST, _pieces(*two), shifra=SHIFRA)["runs"][""] == DEST.name


def test_pereimenovanyi_prohin_plivky_povtoru_ne_spyniaie(space: Path,
                                                          two: tuple[Path, Path]) -> None:
    """Те саме читання під іншим іменем — не інший читач."""
    from nyshporka.cases import db

    J.join(space / DEST, _pieces(*two), shifra=SHIFRA)
    for suf in ("", "-diak_v10"):
        d = space / "reports" / "htr" / f"film-007800789{suf}"
        d.rename(d.with_name(f"nova-007800789{suf}"))
    db.rebuild(rescan=True)
    again = J.join(space / DEST, _pieces(*two), shifra=SHIFRA)
    assert again["made"] == 0 and set(again["runs"]) == {"", "-diak_v10"}


def test_prybranyi_prohin_plivky_ne_psuie_zvedenoho(space: Path, two: tuple[Path, Path]) -> None:
    """Після `cases owners --drop-run` повтор не переписує мети зведеного прогону порожнім."""
    J.join(space / DEST, _pieces(*two), shifra=SHIFRA)
    before = _meta(space, DEST.name)
    journal = space / "data/raw/cdiak_127/film-007800789/_split.json"
    journal.write_text(_json.dumps({"runs": ["film-007800789", "film-007800789-diak_v10"]}),
                       encoding="utf-8")
    _drop(space, "film-007800789")
    with pytest.raises(J.JoinError, match="на диску вже немає"):
        J.join(space / DEST, _pieces(*two), shifra=SHIFRA)
    assert _meta(space, DEST.name) == before


def _teksty(space: Path) -> dict[str, str]:
    return {f.relative_to(space).as_posix(): f.read_text(encoding="utf-8")
            for f in (space / "reports" / "htr").glob(f"{DEST.name}*/*.txt")}


@pytest.mark.parametrize("persha", ["film-007800124", "film-007800789"])
def test_prybranyi_osnovnyi_ne_radyt_znimaty_skleiku(space: Path, two: tuple[Path, Path],
                                                     persha: str) -> None:
    """Основний прогін плівки прибрано (`--drop-run`), побічний лишився. Дяк стає спільним
    голосом, але єдиний текст Писаря — у справі: ні `--undo`, ні «приберіть теку» не радимо."""
    from nyshporka.cases import db

    J.join(space / DEST, _pieces(*two), shifra=SHIFRA)
    was = _teksty(space)
    _drop(space, persha)
    db.rebuild(rescan=True)
    for run in (J.plan, J.join):
        with pytest.raises(J.JoinError, match="на диску вже немає") as exc:
            run(space / DEST, _pieces(*two), shifra=SHIFRA)
        assert "--undo" not in str(exc.value) and "приберіть" not in str(exc.value)
    assert was and _teksty(space) == was
    # Хто все ж зняв склейку, тексту Писаря не втрачає — і порада й далі не веде до стирання.
    assert any(DEST.name in x for x in J.undo(space / DEST)["kept"])
    assert {k: v for k, v in was.items() if f"/{DEST.name}/" in k}.items() <= _teksty(space).items()
    with pytest.raises(J.JoinError, match=r"від знятої склейки.*не стираючи"):
        J.join(space / DEST, _pieces(*two), shifra=SHIFRA)


def test_zmishana_bez_dzherela_ne_radyt_undo(space: Path, two: tuple[Path, Path],
                                             monkeypatch: pytest.MonkeyPatch) -> None:
    """Стара змішана склейка, чиє джерело прибрано: зібрати знову нема з чого."""
    from nyshporka.cases import db

    _stara_zmishana(space, two, monkeypatch, z_modelliu=True)
    _drop(space, "film-007800789")
    db.rebuild(rescan=True)
    with pytest.raises(J.JoinError, match="змішано двох читачів") as exc:
        J.join(space / DEST, _pieces(*two), shifra=SHIFRA)
    assert "--undo" not in str(exc.value) and "наново" in str(exc.value)


def test_osnovnyi_z_pobichnykh_maie_oznaku_dochytano(space: Path, two: tuple[Path, Path]) -> None:
    """Голос, побічний у кожній частині, стає основним: `done` — «дочитано», а не число."""
    from nyshporka.cases import db

    _model(space, "film-007800789", "skryba_f792_v1.mlmodel")
    for film in ("film-007800124", "film-007800789"):
        for f in (space / "reports" / "htr" / film).glob("*"):
            if f.suffix == ".json" and f.name != "_htr_meta.json":
                (space / "reports" / "htr" / f"{film}-diak_v10" / f.name).write_bytes(f.read_bytes())
    db.rebuild(rescan=True)
    J.join(space / DEST, _pieces(*two), shifra=SHIFRA)
    assert _meta(space, DEST.name)["done"] is True


def test_pobichnyi_holos_shcho_vypav_undo_prybyraie(space: Path, two: tuple[Path, Path]) -> None:
    """Голос плівки прибрано — зведений лишається в журналі, і `--undo` його бачить."""
    from nyshporka.cases import db

    J.join(space / DEST, _pieces(*two), shifra=SHIFRA)
    _drop(space, "film-007800789-diak_v10")
    db.rebuild(rescan=True)
    J.join(space / DEST, _pieces(*two), shifra=SHIFRA)
    journal = _json.loads((space / DEST / J.JOURNAL).read_text(encoding="utf-8"))
    assert journal["runs"]["-diak_v10"] == DEST.name + "-diak_v10"


def test_chuzha_chastyna_robyt_chuzhym_zvedene(space: Path, two: tuple[Path, Path]) -> None:
    """Хвіст узято із Супряги — зведений прогін не їде назад під іменем того, хто збирав."""
    from nyshporka import htr_store as S

    head, tail = two
    _model(space, "film-007800789", "pysar_cyr_v31.pt",
           shared={"from": "Інша людина", "shifra": "ЦДІАК 127-1012-538", "page_stems": {"a": "b"}})
    dest = space / "data" / "raw" / "cdiak_127" / "op1012-spr-535"
    got = J.join(dest, _pieces(head, tail), shifra="ЦДІАК 127-1012-535")
    base, voice = (_meta(space, got["runs"][k]) for k in ("", "-diak_v10"))
    assert base["shared"] == {"from": "Інша людина", "shifra": "ЦДІАК 127-1012-538"}
    assert S.shared_of(voice) == ""


def test_osnovnyi_bez_modeli_i_ramok_ne_lamaie_zbyrannia(space: Path,
                                                         two: tuple[Path, Path]) -> None:
    """Основні прогони без моделі й рамок, спільний Дяк — із рамками: основним стає Дяк, а
    читання невідомою моделлю лишається в переліку. Імені «-?_vNone» на Windows не буває."""
    from nyshporka.cases import db

    for film in ("film-007800124", "film-007800789"):
        base, voice = (space / "reports" / "htr" / f"{film}{x}" for x in ("", "-diak_v10"))
        for f in base.glob("*.lines.json"):
            f.rename(voice / f.name)
        _model(space, film, "")
    db.rebuild(rescan=True)
    got = J.join(space / DEST, _pieces(*two), shifra=SHIFRA)
    assert got["runs"] == {"": DEST.name}
    assert got["voices_skipped"] == ["film-007800124", "film-007800789"]
    assert _meta(space, DEST.name)["model"] == "diak_cyr_v10.mlmodel"


def test_sutsilna_vychytka_povtoru_ne_spyniaie(space: Path, two: tuple[Path, Path]) -> None:
    """Людина виправила кожну сторінку: прогін і модель ті самі, тож це правки, а не інший текст."""
    J.join(space / DEST, _pieces(*two), shifra=SHIFRA)
    pages = sorted((space / "reports" / "htr" / DEST.name).glob("*.txt"))
    for f in pages:
        f.write_text("виправлено " + f.stem, encoding="utf-8")
    J.join(space / DEST, _pieces(*two), shifra=SHIFRA)
    assert all(f.read_text(encoding="utf-8") == "виправлено " + f.stem for f in pages)


def test_dochytanu_storinku_povtor_zapovniuie(space: Path, two: tuple[Path, Path]) -> None:
    """Сторінка справи порожня, а в плівці її вже дочитано."""
    J.join(space / DEST, _pieces(*two), shifra=SHIFRA)
    f = space / "reports" / "htr" / DEST.name / "0003_007800789_0001.txt"
    f.write_text("", encoding="utf-8")
    J.join(space / DEST, _pieces(*two), shifra=SHIFRA)
    assert "писар" in f.read_text(encoding="utf-8")


def test_chysta_stara_skleika_ne_zvetsia_zmishanoiu(space: Path, two: tuple[Path, Path]) -> None:
    """Склейка до 0.67.0 моделей не писала; плівку відтоді перечитав інший рушій під тим самим
    іменем. Справа чиста — «двох читачів» у ній немає."""
    from nyshporka.cases import db

    J.join(space / DEST, _pieces(*two), shifra=SHIFRA)
    f = space / "reports" / "htr" / DEST.name / "_htr_meta.json"
    meta = _json.loads(f.read_text(encoding="utf-8"))
    for j in meta["join_from"]:
        j.pop("model")
    f.write_text(_json.dumps(meta), encoding="utf-8")
    film = space / "reports" / "htr" / "film-007800789"
    for t in film.glob("*.txt"):
        t.write_text("інше читання " + t.stem, encoding="utf-8")
    _model(space, film.name, "skryba_pp_v5.safetensors")
    db.rebuild(rescan=True)
    with pytest.raises(J.JoinError) as exc:
        J.join(space / DEST, _pieces(*two), shifra=SHIFRA)
    assert "змішано" not in str(exc.value) and "лишається як є" in str(exc.value)


def test_undo_prybyraie_kadry_z_pidteky_pages(space: Path) -> None:
    """Кадри плівки в `<тека>/pages`: зняття склейки прибирає і їх, і прогін справи, а не лише
    журнал — інакше зібрати знову було б нема як."""
    from nyshporka.cases import db
    from nyshporka.cases import register as REG

    pieces = []
    for dgs, spr in (("007800124", "529"), ("007800789", "538")):
        d, run = space / "data/raw/cdiak_127" / f"film-{dgs}", space / "reports/htr" / f"film-{dgs}"
        (d / "pages").mkdir(parents=True)
        run.mkdir(parents=True)
        for i in (1, 2):
            (d / "pages" / f"{i:04d}.jpg").write_bytes(b"\xff\xd8" + dgs.encode() + bytes([i]))
            (run / f"{i:04d}.txt").write_text(f"{dgs} {i}", encoding="utf-8")
        REG.describe(d, shifra=f"ЦДІАК 127-1012-{spr}", dgs=dgs)
        (run / "_htr_meta.json").write_text(_json.dumps(
            {"case_dir": str(d / "pages"), "model": "pysar_cyr_v31.pt", "done": True,
             "pages": {"0001.jpg": {}, "0002.jpg": {}}}), encoding="utf-8")
        pieces.append(J.Piece(d, "0001.jpg", "0002.jpg"))
    db.rebuild(rescan=True)
    J.join(space / DEST, pieces, shifra=SHIFRA)
    got = J.undo(space / DEST)
    assert got["kept"] == [] and got["runs_removed"] == [DEST.name]
    assert not (space / DEST).exists() and len(list(space.rglob("film-*/pages/*.jpg"))) == 4
    assert J.join(space / DEST, pieces, shifra=SHIFRA)["runs"] == {"": DEST.name}


def test_inshyi_poriadok_bez_kadriv_storinok_ne_podvoiuie(space: Path, two: tuple[Path, Path]) -> None:
    """Кадри справи прибрали руками, а повтор назвав частини навпаки: кожна сторінка лягала в
    прогін удруге, під новим номером. Порядок пам'ятає журнал склейки, а не лише кадри."""
    parts = _pieces(*two)
    run = J.join(space / DEST, parts, shifra=SHIFRA)["runs"][""]
    pages = sorted(f.name for f in (space / "reports/htr" / run).glob("*.txt"))
    (space / DEST / "_r2_frames.json").unlink()
    was = _teksty(space)

    with pytest.raises(J.JoinError, match="частини в ній стоять інакше") as e:
        J.join(space / DEST, parts[::-1], shifra=SHIFRA)
    assert "--undo" in str(e.value)
    assert _teksty(space) == was

    J.join(space / DEST, parts, shifra=SHIFRA)      # той самий порядок доробляє справу
    assert sorted(f.name for f in (space / "reports/htr" / run).glob("*.txt")) == pages
    assert (space / DEST / "_r2_frames.json").is_file()


def test_pravlenyi_prohin_pislia_undo_ne_podvoiuietsia(space: Path, two: tuple[Path, Path]) -> None:
    """Правлений прогін переживає `--undo`. Зібрати справу навпаки — і він узяв би її сторінки
    вдруге: журналу вже немає, тож дивимось у сам прогін."""
    parts = _pieces(*two)
    run = J.join(space / DEST, parts, shifra=SHIFRA)["runs"][""]
    page = next(iter(sorted((space / "reports/htr" / run).glob("*.txt"))))
    page.write_text("виправлено рукою", encoding="utf-8")
    J.undo(space / DEST, rebuild=False)
    was = _teksty(space)
    with pytest.raises(J.JoinError, match="в іншому порядку") as e:
        J.join(space / DEST, parts[::-1], shifra=SHIFRA)
    assert "не стираючи" in str(e.value)
    assert _teksty(space) == was


@pytest.mark.parametrize("obydvi", [True, False], ids=["u_vsikh_chastynakh", "lyshe_v_odnii"])
def test_dochytanyi_pislia_skleiky_holos(space: Path, obydvi: bool) -> None:
    """Плівки ввійшли в справу цілими, а потім їх дочитали ще одним голосом. Є він у всіх
    частинах — повтор його бере; лише в одній — називає серед незведених."""
    import shutil

    from nyshporka.cases import db

    films = [_r2_film(space, d, 3, shifra=f"ЦДІАК 127-1012-{n}", run=f"film-{d}")
             for d, n in (("007800124", 501), ("007800789", 502))]
    parts = [J.Piece(f, "0001.jpg", "0003.jpg") for f in films]
    first = J.join(space / DEST, parts, shifra=SHIFRA)
    assert _side(films[0]).get("joined_into"), "плівка мала ввійти цілою"
    htr = space / "reports/htr"
    for f in films[:2 if obydvi else 1]:
        src = htr / f"film-{f.name[5:]}"
        shutil.copytree(src, htr / f"{src.name}-diak_v16")
        _model(space, f"{src.name}-diak_v16", "diak_cyr_v16.safetensors")
    db.rebuild(rescan=True)

    again = J.join(space / DEST, parts, shifra=SHIFRA)
    if obydvi:
        assert again["runs"]["-diak_v16"] == f"{first['runs']['']}-diak_v16"
        assert len(list((htr / again["runs"]["-diak_v16"]).glob("*.txt"))) == again["frames"] == 6
    else:
        assert set(again["runs"]) == set(first["runs"])
        assert f"film-{films[0].name[5:]}-diak_v16" in again["voices_skipped"]
