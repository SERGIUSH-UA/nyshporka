"""Інваріант обліку власників: кожна пара (кадр котушки, родина голосу), що має
текст хоч у якомусь прогоні на диску, знаходиться в пошуку РІВНО ОДИН раз — і в
сторі, і в запасному індексі gzip.

Перевіряється на випадкових послідовностях операцій над двома плівками:
розкладка (і обірвана посередині), склейка шматка «-» з головою другої плівки,
обидва зняття, `rest_only`, перечитування прогону плівки й перейменування
прогону справи. Після кожного кроку — те, що зробить людина: `nysh text index`.
"""
from __future__ import annotations

import json
import random
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from _cherha import drop_space, frames, make_space

F1_DGS, F2_DGS = "007800124", "007800789"
MAP1 = [("530", "0001.jpg", "0003.jpg"), ("531", "0004.jpg", "0006.jpg"),
        ("-", "0007.jpg", "0008.jpg")]
JOIN_SHIFRA = "ЦДІАК 127-1012-532"


@pytest.fixture
def space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    make_space(tmp_path, monkeypatch)
    from nyshporka.cases import owners

    owners.forget()
    yield tmp_path
    owners.forget()
    drop_space()


def _run(space: Path, name: str, d: Path, names: list[str], model: str) -> None:
    out = space / "reports" / "htr" / name
    out.mkdir(parents=True)
    for n in names:
        (out / f"{Path(n).stem}.txt").write_text(f"{name} {n}\n", encoding="utf-8")
    (out / "_htr_meta.json").write_text(json.dumps({
        "case_dir": str(d), "case_key": "", "model": model, "done": True,
        "updated": "2026-12-01T00:00:00", "frames_total": len(names),
        "pages": {n: {"lines": 1} for n in names}}, ensure_ascii=False), encoding="utf-8")


def _films(space: Path) -> tuple[Path, Path]:
    from nyshporka.cases import db
    from nyshporka.cases import register as REG

    f1 = frames(space, f"cdiak_127/film-{F1_DGS}", 8)
    REG.describe(f1, shifra="ЦДІАК 127-1012-529", dgs=F1_DGS)
    f2 = frames(space, f"cdiak_127/film-{F2_DGS}", 4)
    REG.describe(f2, shifra="ЦДІАК 127-1012-538", dgs=F2_DGS)
    names1 = [f"{i:04d}.jpg" for i in range(1, 9)]
    _run(space, f"film-{F1_DGS}", f1, names1, "pysar_cyr_v31.pt")
    _run(space, f"film-{F1_DGS}-diak_v10", f1, names1, "pysar_cyr_v31.pt+diak_v10")
    _run(space, f"film-{F2_DGS}", f2, [f"{i:04d}.jpg" for i in range(1, 5)],
         "pysar_cyr_v31.pt")
    db.rebuild(rescan=True)
    return f1, f2


def _where(idx: Any, folder: str | None, page: str) -> tuple[Any, ...] | None:
    from nyshporka.cases import owners as OW

    if not folder:
        return None
    rec = idx.folders.get(folder) or {}
    if rec.get("kind") in (OW.KIND_CASE, OW.KIND_REELCASE):
        return OW.claim_of(idx, folder, page)
    return OW.to_reel(idx, folder, page)


def _check(space: Path) -> None:
    """Кожна (кадр, родина) з текстом на диску — рівно раз у сторі й у gzip."""
    from nyshporka import htr_store as S
    from nyshporka.cases import owners as OW
    from nyshporka.search import store as ST

    S._RUNS_CACHE = None
    S._META_MEMO.clear()
    OW.forget()
    idx = OW.index(fresh=True)
    rs = OW.runs(idx)
    stem2page: dict[str, dict[str, str]] = {}
    want: set[tuple[Any, ...]] = set()
    for name, info in rs.by_name.items():
        d = S._case_dir(name)
        assert d is not None
        pages = {Path(p).stem: p for p in (S.load_meta(name) or {}).get("pages") or {}}
        stem2page[name] = pages
        for t in d.glob("*.txt"):
            where = _where(idx, info.folder, pages.get(t.stem, t.stem + ".jpg"))
            assert where is not None, f"{name}/{t.name}: кадр без котушки"
            for fam in info.families:
                want.add((*where, fam))
    assert want, "на диску немає тексту — перевіряти нічого"

    conn = ST.connect(readonly=True)
    try:
        got = conn.execute("select r.run, p.stem, p.page from pages p "
                           "join runs r on r.id = p.run_id").fetchall()
    finally:
        conn.close()
    in_store: Counter[tuple[Any, ...]] = Counter()
    for run, _stem, page in got:
        info = rs.by_name.get(run)
        assert info is not None, f"у сторі прогін, якого немає на диску: {run}"
        where = _where(idx, info.folder, page)
        assert where is not None
        for fam in info.families:
            in_store[(*where, fam)] += 1
    twice = {k: v for k, v in in_store.items() if v > 1}
    assert not twice, f"стор: двічі {sorted(twice)[:5]}"
    assert set(in_store) == want, (f"стор: бракує {sorted(want - set(in_store))[:5]}, "
                                   f"зайве {sorted(set(in_store) - want)[:5]}")

    in_gz: Counter[tuple[Any, ...]] = Counter()
    for name, info in rs.by_name.items():
        for page in {p for p, *_ in S._case_index(name)}:
            where = _where(idx, info.folder, page)
            assert where is not None
            for fam in info.families:
                in_gz[(*where, fam)] += 1
    twice = {k: v for k, v in in_gz.items() if v > 1}
    assert not twice, f"gzip: двічі {sorted(twice)[:5]}"
    assert set(in_gz) == want


def _index() -> None:
    from nyshporka import ops as O

    env = O.call("text.index", {})
    assert env.ok, env.error


class _State:
    def __init__(self, f1: Path, f2: Path, dest: Path) -> None:
        self.f1, self.f2, self.dest = f1, f2, dest
        self.split = ""          # "" · "doing" · "done"
        self.joined = False
        self.rest = False
        self.reread = 0
        self.part_runs: list[str] = []
        self.renamed = False


def _ops(st: _State) -> list[str]:
    out = ["reread"]
    if st.renamed:
        return out
    if st.split == "":
        out += ["split", "split_obryv"]
    if st.split == "doing":
        out.append("split")
    if st.split == "done" and not st.joined:
        out += ["undo_split", "join"]
    if st.joined:
        out.append("undo_join")
        if not st.rest:
            out.append("rest_only")
    if st.split == "done" and st.part_runs:
        out.append("rename")
    return out


def _do(op: str, st: _State, space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka.cases import join as J
    from nyshporka.cases import split as SPL

    if op == "split":
        got = SPL.split(st.f1, MAP1, rebuild=False)
        st.split = "done"
        st.part_runs = sorted({r for p in got.get("parts") or [] for r in
                               (p.get("runs") or {}).values()})
    elif op == "split_obryv":
        def _boom(*_a: Any, **_k: Any) -> dict[str, Any]:
            raise OSError("диск зник")

        monkeypatch.setattr(SPL, "_reindex", _boom)
        with pytest.raises(OSError):
            SPL.split(st.f1, MAP1, rebuild=False)
        monkeypatch.undo()
        st.split = "doing"
    elif op == "undo_split":
        SPL.undo(st.f1, rebuild=False)
        st.split, st.part_runs = "", []
    elif op == "join":
        J.join(st.dest, [J.Piece(st.f1, "0007.jpg", "0008.jpg"),
                         J.Piece(st.f2, "0001.jpg", "0002.jpg")],
               shifra=JOIN_SHIFRA, rebuild=False)
        st.joined = True
    elif op == "undo_join":
        J.undo(st.dest, rebuild=False)
        st.joined, st.rest = False, False
    elif op == "rest_only":
        got = SPL.rest_only(st.f2, [("-", "0003.jpg", "0004.jpg")])
        assert got is not None
        st.rest = True
    elif op == "reread":
        # Перечитано живе плівки: той самий прогін, новий текст і нова мета.
        # ⚠ Лише живі сторінки: перечитане під справою зняття розбивки чи
        # склейки сприйме як «змінено після» й залишить прогін справи (DEVIATIONS).
        from nyshporka.cases import owners as OW

        st.reread += 1
        name = f"film-{F1_DGS}"
        run = space / "reports" / "htr" / name
        live = OW.live_pages(name)
        for t in run.glob("*.txt"):
            if live is None or t.stem in live:
                t.write_text(f"перечитано {st.reread} {t.stem}\n", encoding="utf-8")
        meta = json.loads((run / "_htr_meta.json").read_text(encoding="utf-8"))
        meta["updated"] = f"2026-12-0{min(st.reread, 9)}T01:00:00"
        (run / "_htr_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    elif op == "rename":
        from nyshporka.htr import rename as RN

        base = min(st.part_runs, key=len)
        RN.rename(base, base + "-r")
        st.renamed = True
    else:  # pragma: no cover
        raise AssertionError(op)


@pytest.mark.parametrize("seed", range(8))
def test_kozhna_para_kadr_rodyna_rivno_raz(space: Path, seed: int,
                                            monkeypatch: pytest.MonkeyPatch) -> None:
    f1, f2 = _films(space)
    st = _State(f1, f2, space / "data" / "raw" / "cdiak_127" / "op1012-spr-532")
    _index()
    _check(space)
    rng = random.Random(seed)
    done: list[str] = []
    for _ in range(9):
        op = rng.choice(_ops(st))
        _do(op, st, space, monkeypatch)
        done.append(op)
        _index()
        try:
            _check(space)
        except AssertionError as exc:
            raise AssertionError(f"після {' → '.join(done)}: {exc}") from None


def test_povna_poslidovnist(space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Усі операції в одному ланцюжку — на випадок, коли жоден seed його не дав."""
    f1, f2 = _films(space)
    st = _State(f1, f2, space / "data" / "raw" / "cdiak_127" / "op1012-spr-532")
    seq = ["split_obryv", "split", "reread", "join", "rest_only", "reread", "undo_join",
           "join", "undo_join", "undo_split", "split", "rename"]
    done: list[str] = []
    for op in seq:
        assert op in _ops(st), (op, done)
        _do(op, st, space, monkeypatch)
        done.append(op)
        _index()
        try:
            _check(space)
        except AssertionError as exc:
            raise AssertionError(f"після {' → '.join(done)}: {exc}") from None
