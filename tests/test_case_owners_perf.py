"""Ціна обліку власників на розкладку в пачці (рецензія 07.12, «Важливо 1»).

На живому кожна нова епоха коштувала 15 с обходу `data/raw` і 132 с повного
перерахунку сховного 2359 прогонів плівок — пачка зі 100 плівок ≈ 4 год. Тут
стережеться форма ціни, а не секунди: після розкладки однієї плівки серед
сотень тек індекс перечитує лише теки з журналу (`owners.dirty`), а сховане
рахується лише для котушки, що змінилась. Лічильники, а не годинник: час на
спільній машині тестів пливе.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from _cherha import drop_space, frames, make_space

N_FILMS = 120
N_CASES = 120


@pytest.fixture
def space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    make_space(tmp_path, monkeypatch)
    from nyshporka.cases import owners

    owners.forget()
    yield tmp_path
    owners.forget()
    drop_space()


def _dgs(i: int) -> str:
    return f"0078{i:05d}"


def _run(space: Path, name: str, d: Path, n: int) -> None:
    out = space / "reports" / "htr" / name
    out.mkdir(parents=True)
    names = [f"{i:04d}.jpg" for i in range(1, n + 1)]
    for p in names:
        (out / f"{Path(p).stem}.txt").write_text(f"{name} {p}\n", encoding="utf-8")
    (out / "_htr_meta.json").write_text(json.dumps({
        "case_dir": str(d), "case_key": "", "model": "pysar_cyr_v31.pt", "done": True,
        "updated": "2026-12-01T00:00:00", "frames_total": n,
        "pages": {p: {"lines": 1} for p in names}}, ensure_ascii=False), encoding="utf-8")


def _space(space: Path) -> list[Path]:
    from nyshporka.cases import db
    from nyshporka.cases import register as REG

    films = []
    for i in range(N_FILMS):
        f = frames(space, f"cdiak_127/film-{_dgs(i)}", 6)
        REG.describe(f, shifra=f"ЦДІАК 127-1012-{1000 + i}", dgs=_dgs(i))
        _run(space, f"film-{_dgs(i)}", f, 6)
        films.append(f)
        # давня частина на кадрі 0006: кожна плівка — уже плівка з прихованим
        old = frames(space, f"cdiak_127/op1014-spr-{i}", 0)
        REG.describe(old, shifra=f"ЦДІАК 127-1014-{i}")
        side = json.loads((old / "_source.json").read_text(encoding="utf-8"))
        side["split_from"] = {"dir": f"data/raw/cdiak_127/film-{_dgs(i)}",
                              "first": "0006.jpg", "last": "0006.jpg"}
        (old / "_source.json").write_text(json.dumps(side, ensure_ascii=False), encoding="utf-8")
        out = space / "reports" / "htr" / f"op1014-spr-{i}"
        out.mkdir(parents=True)
        (out / "0006.txt").write_text("x\n", encoding="utf-8")
        (out / "_htr_meta.json").write_text(json.dumps({
            "case_dir": str(old), "case_key": "", "model": "pysar_cyr_v31.pt", "done": True,
            "updated": "2026-12-01T00:00:00", "pages": {"0006.jpg": {"lines": 1}}}),
            encoding="utf-8")
    for i in range(N_CASES):
        c = frames(space, f"cdiak_127/op1013-spr-{i}", 2)
        REG.describe(c, shifra=f"ЦДІАК 127-1013-{i}")
    db.rebuild(rescan=True)
    return films


def _delta(before: dict[str, int], now: dict[str, int]) -> dict[str, int]:
    return {k: now[k] - before.get(k, 0) for k in now}


def test_rozkladka_v_pachtsi_ne_obkhodyt_usie(space: Path) -> None:
    from nyshporka.cases import owners as OW
    from nyshporka.cases import split as SPL

    films = _space(space)
    names = [f"film-{_dgs(i)}" for i in range(N_FILMS)]
    OW.touch("тест")                          # повний обхід — один раз
    warm = OW.hidden_bulk(names)
    assert len(warm) == N_FILMS and all(h == {"0006"} for h in warm.values())
    base = dict(OW.STATS)

    costs: list[dict[str, int]] = []
    for k in (3, 4, 5):
        before = dict(OW.STATS)
        SPL.split(films[k], [(str(2000 + k), "0001.jpg", "0004.jpg"),
                             ("-", "0005.jpg", "0006.jpg")], rebuild=False)
        got = OW.hidden_bulk(names)
        costs.append(_delta(before, OW.STATS))
        assert got[names[k]] == {"0001", "0002", "0003", "0004", "0006"}
    for c in costs:
        # жодного обходу `data/raw`: лише теки з журналу (частина й плівка)
        assert c["walk"] == 0, c
        assert c["folder_record"] <= 4, c
        # сховане — лише для котушки, що змінилась (та її перерахунок у дії)
        assert c["compute_reel"] <= 4, c
    assert _delta(base, OW.STATS)["walk"] == 0


def test_zhurnal_index_dorivniuie_obkhodu(space: Path) -> None:
    # Індекс із журналу змінених тек — той самий, що повний обхід.
    from nyshporka.cases import owners as OW
    from nyshporka.cases import split as SPL

    films = _space(space)
    OW.touch("тест")
    OW.index()
    SPL.split(films[7], [("3007", "0001.jpg", "0003.jpg"), ("-", "0004.jpg", "0006.jpg")],
              rebuild=False)
    inc = OW.index()
    full = OW.index(fresh=True)

    def core(idx: Any) -> dict[str, Any]:
        return {k: {f: v.get(f) for f in ("kind", "reel", "split_from", "split_into", "rank")}
                for k, v in idx.folders.items()}

    assert core(inc) == core(full)
    assert {k: v for k, v in inc.aliases.items()} == {k: v for k, v in full.aliases.items()}
