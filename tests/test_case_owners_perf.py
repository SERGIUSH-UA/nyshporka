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


# ── обірвана робота не починається з нуля (відгук 58) ────────────────────────

class _Obryv(BaseException):
    """Процес убито посеред роботи (тайм-аут того, хто запустив команду)."""


@pytest.fixture
def malyi(space: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    import sys

    from nyshporka.core import dovha

    monkeypatch.setattr(sys.modules[__name__], "N_FILMS", 8)
    monkeypatch.setattr(sys.modules[__name__], "N_CASES", 2)
    # зберігати після кожної порції, а не раз на 20 с
    monkeypatch.setattr(dovha, "ZBERIHAIE_S", 0.0)
    monkeypatch.setattr(dovha, "CHASTKA_ZAPYSU", 0)
    _space(space)
    return space


def _obirvaty(monkeypatch: pytest.MonkeyPatch, modul: Any, imia: str, na: int) -> list[str]:
    """Функція падає на `na`-му виклику; → перелік того, що вона встигла."""
    spravzhnia = getattr(modul, imia)
    zrobleno: list[str] = []

    def f(run: str, *a: Any, **kw: Any) -> Any:
        if len(zrobleno) == na:
            raise _Obryv
        zrobleno.append(run)
        return spravzhnia(run, *a, **kw)

    monkeypatch.setattr(modul, imia, f)
    return zrobleno


def test_obirvanyi_oblik_prodovzhuietsia(malyi: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka.cases import owners as OW

    names = [f"film-{_dgs(i)}" for i in range(N_FILMS)]
    etalon = OW.hidden_bulk(names)
    assert len(etalon) == N_FILMS
    live = OW._derived() / OW.LIVE_NAME
    live.unlink()
    OW.forget()
    with monkeypatch.context() as m:
        persha = _obirvaty(m, OW, "_hidden_full", 5)
        with pytest.raises(_Obryv):
            OW.hidden_bulk(names)
    lyshylos = json.loads(live.read_text(encoding="utf-8"))
    assert len(lyshylos["runs"]) >= 4
    # недороблене не видає себе за повне: наступний процес звіряє далі
    assert lyshylos["root"] == ""

    OW.forget()
    druha = _obirvaty(monkeypatch, OW, "_hidden_full", 10_000)
    assert OW.hidden_bulk(names) == etalon
    assert not set(druha) & set(lyshylos["runs"]), "пораховане рахується вдруге"
    assert len(persha) == 5
    assert json.loads(live.read_text(encoding="utf-8"))["root"] != ""


def test_obirvanyi_perelik_prohoniv_prodovzhuietsia(
        malyi: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka import htr_store as S

    etalon = sorted(r["name"] for r in S.raw_rows())
    S._runs_cache_path().unlink()
    monkeypatch.setattr(S, "_RUNS_CACHE", None)
    with monkeypatch.context() as m:
        _obirvaty(m, S, "load_meta", 6)
        with pytest.raises(_Obryv):
            S.raw_rows()
    monkeypatch.setattr(S, "_RUNS_CACHE", None)
    druha = _obirvaty(monkeypatch, S, "load_meta", 10_000)
    assert sorted(r["name"] for r in S.raw_rows()) == etalon
    assert len(druha) <= len(etalon) - 5


def test_dovha_robota_kazhe_pro_sebe(monkeypatch: pytest.MonkeyPatch,
                                     capsys: pytest.CaptureFixture[str]) -> None:
    import sys

    from nyshporka.core import dovha

    khid = dovha.Dovha("звіряю", 3, lambda: None)
    khid.krok()
    assert capsys.readouterr().err == ""                 # коротка робота мовчить
    monkeypatch.setattr(dovha, "MOVCHYT_S", 0.0)
    dovha.Dovha("звіряю", 3, lambda: None).krok()
    got = capsys.readouterr()
    assert "звіряю: 1 з 3" in got.err and "перервати можна" in got.err and got.out == ""
    dovha.Dovha("звіряю", 3, None).krok()
    assert "перервати" not in capsys.readouterr().err    # зберігати нікуди — не обіцяємо
    dovha.Dovha("обходжу", 0, None).krok()
    assert "обходжу: 1." in capsys.readouterr().err
    # вікно без консолі: рядок ходу не сміє зірвати саму роботу
    monkeypatch.setattr(sys, "stderr", None)
    dovha.Dovha("звіряю", 3, None).krok()


# ── взяти справу з пулу — без обліку всіх плівок (відгук 58) ─────────────────

@pytest.fixture
def pul(malyi: Path, monkeypatch: pytest.MonkeyPatch):
    """Простір із плівками й стором; облік плівок холодний, повного бути не має."""
    from nyshporka import htr_store as S
    from nyshporka import ops_share
    from nyshporka.cases import owners as OW
    from nyshporka.search import store as ST
    from nyshporka.share import accept as A
    from nyshporka.share import catalog as C

    list(ST.ensure_all(["film-" + _dgs(0)], optimize=False))
    assert ST.exists()
    (OW._derived() / OW.LIVE_NAME).unlink()
    OW.forget()
    vziato: list[str] = []

    def accept(url: str, **kw: Any) -> dict[str, Any]:
        """Прийом кладе прогін на диск — отже, міняє корінь прогонів."""
        vziato.append(url)
        name = f"pool-{url}"
        _run(malyi, name, malyi / "nema" / url, 2)
        meta = malyi / "reports" / "htr" / name / "_htr_meta.json"
        d = json.loads(meta.read_text(encoding="utf-8"))
        d |= {"case_key": f"CDIAK/127/1016/{url}", "case_dir": "", "shared": {"by": "хтось"}}
        meta.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        return {"case_key": d["case_key"], "pages": 2, "runs": [name]}

    def search(q: str, base: str = "", *, limit: int = 50, offset: int = 0) -> Any:
        fond, opys, spr = q.split()[-1].split("-")
        return [C.Row(shifra=q, repo="CDIAK", fond=fond, opys=opys, spr=spr, url=spr, sha256="",
                      pages="2", years="1900", models="pysar_cyr_v31.pt", segment="")], 1, 1

    spravzhnii, spravzhnii_perelik = OW._refresh, S.list_cases
    # 🔴 Записуємо, а не кидаємо: і облік, і стор помилку власників ковтають, тож
    # `assert` усередині підміни тест не завалив би.
    povne: list[str] = []

    def refresh(*a: Any, only: Any = None, **kw: Any) -> bool:
        if only is None:
            povne.append("облік усіх плівок")
        return spravzhnii(*a, only=only, **kw)

    def list_cases(**kw: Any) -> Any:
        povne.append("перелік усіх прогонів")
        return spravzhnii_perelik(**kw)

    monkeypatch.setattr(A, "accept", accept)
    monkeypatch.setattr(C, "search", search)
    monkeypatch.setattr(ops_share, "_geometry", lambda env, got, row: None)
    monkeypatch.setattr(ops_share, "_library_knows", lambda env, keys: None)
    monkeypatch.setattr(OW, "_refresh", refresh)
    monkeypatch.setattr(S, "list_cases", list_cases)

    def run(shyfra: str) -> tuple[Any, list[str]]:
        vziato.clear()
        env = ops_share.share_pull(ops_share.SharePullArgs(query=shyfra, take=True))
        assert povne == [], "повна робота заради однієї справи"
        return env, list(vziato)

    return run


def _u_stori(run: str) -> tuple[str, int] | None:
    from nyshporka.search import store as ST

    conn = ST.connect()
    try:
        row = conn.execute("select case_key, (select count(*) from pages p "
                           "where p.run_id=r.id) "
                           "from runs r where run=?", (run,)).fetchone()
    finally:
        conn.close()
    return (row[0], row[1]) if row else None


def test_vziaty_spravu_ne_rakhuie_plivok(pul: Any) -> None:
    env, vziato = pul("CDIAK 127-1016-5")
    assert env.ok and vziato == ["5"]
    assert not [w for w in env.warnings if "індекс" in str(w)], env.warnings
    assert _u_stori("pool-5") == ("CDIAK/127/1016/5", 2)
    # повторна спроба відповідає «вже є» — і теж без повного обліку
    env, vziato = pul("CDIAK 127-1016-5")
    assert not env.ok and vziato == [] and "pool-5" in str(env.error)


def _kliuch(space: Path, run: str, key: str) -> None:
    meta = space / "reports" / "htr" / run / "_htr_meta.json"
    d = json.loads(meta.read_text(encoding="utf-8")) | {"case_key": key}
    meta.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")


def test_svoia_sprava_ne_beretsia_plivka_ne_zavazhaie(malyi: Path, pul: Any) -> None:
    _kliuch(malyi, "op1014-spr-3", "CDIAK/127/1014/3")
    _kliuch(malyi, f"film-{_dgs(3)}", "CDIAK/127/1012/1003")
    env, vziato = pul("CDIAK 127-1014-3")
    assert not env.ok and vziato == [] and "op1014-spr-3" in str(env.error)
    # плівка несе ключ справи, але читання плівки — не прочитана справа
    env, vziato = pul("CDIAK 127-1012-1003")
    assert env.ok and vziato == ["1003"]


def test_robitnyk_indeksu_ne_pytaie_vlasnykiv(malyi: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Рамка `tochkovo` в інший процес не переходить: робітник, що спитав би про
    сховане, рахував би облік усіх плівок сам."""
    from nyshporka.cases import owners as OW
    from nyshporka.search import store as ST

    pytaly: list[int] = []
    monkeypatch.setattr(OW, "_state", lambda **kw: pytaly.append(1) or {})
    assert len(ST.parse_pages("film-" + _dgs(1), ["0001.txt", "0002.txt"])) == 2
    assert pytaly == []


def test_borh_povnoi_zvirky_lyshaietsia(pul: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Точкова рамка не видає себе за повну звірку: перше загальне питання рахує все."""
    from nyshporka.cases import owners as OW

    pul("CDIAK 127-1016-6")
    povni: list[int] = []
    tochkova = OW._refresh

    def refresh(*a: Any, only: Any = None, **kw: Any) -> bool:
        if only is None:
            povni.append(1)
            only = a[0].get("film")
        return tochkova(*a, only=only, **kw)

    monkeypatch.setattr(OW, "_refresh", refresh)
    names = [f"film-{_dgs(i)}" for i in range(N_FILMS)]
    assert all(h == {"0006"} for h in OW.hidden_bulk(names).values()) and povni == [1]
