"""Розбивка збірної теки на справи: `nysh cases split`.

Звіт користувача (29.09.2026): тека `RGIA_592_25_926_929` несе кадри чотирьох
справ, а пакет бачив у ній справу 926. Розбивка робить із неї справжні справи
— і стережеться тут те, що при цьому може подвоїтись або осиротіти: кадри в
каталозі, сторінки в пошуку, прогони у віддачі, нотатки сховища сторінок.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from _cherha import drop_space, frames, make_space

from nyshporka.cases import owners as OW

SPL: Any = None
REG: Any = None
L: Any = None
S: Any = None

OLD = "rgia_592/RGIA_592_25_926_929"
RUN = "RGIA_592_25_926_929"
VOICE = RUN + "-diak_v4"
MAP = [("926", "0001.jpg", "0003.jpg"), ("927", "0004.jpg", "0005.jpg"),
       ("928", "0006.jpg", "0007.jpg"), ("-", "0008.jpg", "0008.jpg")]


@pytest.fixture
def space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    make_space(tmp_path, monkeypatch)
    global SPL, REG, L, S
    from nyshporka import htr_store
    from nyshporka import library as lib
    from nyshporka.cases import register, split

    SPL, REG, L, S = split, register, lib, htr_store
    yield tmp_path
    drop_space()


def _run(space: Path, name: str, d: Path, *, key: str, voice: bool = False) -> Path:
    out = space / "reports" / "htr" / name
    out.mkdir(parents=True)
    names = sorted(p.name for p in d.glob("*.jpg"))
    for n in names:
        (out / f"{Path(n).stem}.txt").write_text(f"текст кадру {n}\n", encoding="utf-8")
        if not voice:
            (out / f"{Path(n).stem}.lines.json").write_text("{}", encoding="utf-8")
    (out / "_htr_meta.json").write_text(json.dumps({
        "case_dir": f"data/raw/{OLD}", "case_key": key, "frames_total": len(names),
        "model": "pysar_cyr_v31.pt+diak_v16" if voice else "pysar_cyr_v31.pt",
        "engine": "kraken" if voice else "parseq", "script": "cyrillic",
        "done": len(names) if voice else True, "stages_total": {"seg": 99.0},
        "failed": ["0005.jpg"], "pages": {n: {"lines": 1} for n in names},
    }, ensure_ascii=False), encoding="utf-8")
    return out


@pytest.fixture
def zbirka(space: Path) -> Path:
    """Тека чотирьох справ із прогоном, другим голосом і нотатками сторінок."""
    from nyshporka.cases import db
    from nyshporka.pagestore import store as PS
    from nyshporka.pagestore.models import PageNote

    d = frames(space, OLD, 8)
    REG.describe(d, shifra="RGIA 592-25-926-929")
    _run(space, RUN, d, key="RGIA/592/25/926")
    _run(space, VOICE, d, key="RGIA/592/25/926", voice=True)
    db.rebuild(rescan=True)
    ref = PS.resolve_case("RGIA 592-25-926")
    PS.annotate_pages(ref, [
        PageNote(scan=f"{i:04d}.jpg", page_type="birth", surnames=[f"Прізвище{i}"])
        for i in (2, 4, 6, 8)])
    return d


def _keys() -> dict[str, dict[str, Any]]:
    return {e["key"]: e for e in L.load_library()}


def _runs() -> dict[str, dict[str, Any]]:
    S._RUNS_CACHE = None
    return {r["name"]: r for r in S.list_cases()}


def _cases() -> set[str]:
    """Живі прогони СПРАВ: рядок плівки (`plivka`) — не справа."""
    return {n for n, r in _runs().items() if not r.get("plivka")}


def _live(run: str) -> int:
    """Скільки сторінок прогону живе в переліку (0 — прогону в ньому немає)."""
    row = _runs().get(run)
    return int(row["pages_live"]) if row and row.get("plivka") else (
        int(row["pages_done"]) if row else 0)


def _store_pages() -> dict[str, int]:
    from nyshporka.search import store as ST

    conn = ST.connect(readonly=True)
    try:
        return {str(r[0]): int(r[1]) for r in conn.execute("select run, pages from runs")}
    finally:
        conn.close()


# ── проба ────────────────────────────────────────────────────────────────────

def test_proba_pokazuie_plan_i_nichoho_ne_pyshe(space: Path, zbirka: Path) -> None:
    from nyshporka import ops as O

    env = O.call("cases.split", {
        "case_dir": str(zbirka), "dry_run": True,
        "parts": ["926=0001.jpg..0003.jpg", "927=0004.jpg..0005.jpg",
                  "928=0006.jpg..0007.jpg", "-=0008.jpg..0008.jpg"]})

    assert env.ok, env.error
    parts = env.data["parts"]
    assert [(p["spr"], p["frames"], p["from"], p["to"]) for p in parts] == [
        ("926", 3, 1, 3), ("927", 2, 4, 5), ("928", 2, 6, 7), ("-", 1, 8, 8)]
    assert parts[1]["key"] == "RGIA/592/25/927" and parts[1]["shifra"] == "РДІА 592-25-927"
    assert parts[1]["dir"] == "data/raw/rgia_592/op25-spr-927"
    assert parts[1]["runs"] == {RUN: "op25-spr-927", VOICE: "op25-spr-927-diak_v4"}
    assert [p["notes"] for p in parts] == [1, 1, 1, 0]
    assert any(w.code == "references" for w in env.warnings)
    assert not (space / "data/raw/rgia_592/op25-spr-927").exists()
    assert not (zbirka / SPL.JOURNAL).exists()
    assert "superseded" not in json.loads(
        (space / "reports/htr" / RUN / "_htr_meta.json").read_text(encoding="utf-8"))


# ── розкласти ────────────────────────────────────────────────────────────────

def test_rozkladeno_kozhna_sprava_maie_svoie(space: Path, zbirka: Path) -> None:
    from nyshporka.cases import chain as C
    from nyshporka.cases import span as SP
    from nyshporka.pagestore import store as PS
    from nyshporka.share import suggest as SG

    got = SPL.split(zbirka, MAP)

    # кадри: жорсткі посилання під тими самими іменами, стара тека ціла
    p927 = space / "data/raw/rgia_592/op25-spr-927"
    assert sorted(f.name for f in p927.glob("*.jpg")) == ["0004.jpg", "0005.jpg"]
    assert os.path.samefile(p927 / "0004.jpg", zbirka / "0004.jpg")
    assert len(list(zbirka.glob("*.jpg"))) == 8
    assert not (space / "data/raw/rgia_592/spr--").exists(), "кадр поза справами став справою"

    # паспорт частини несе шифру й походження, без діапазону
    side = json.loads((p927 / "_source.json").read_text(encoding="utf-8"))
    assert side["shifra"] == "РДІА 592-25-927" and "spr_to" not in side
    assert side["split_from"] == {"dir": f"data/raw/{OLD}", "first": "0004.jpg",
                                  "last": "0005.jpg", "frames": 2, "from": 4, "to": 5}

    # каталог: три справи зі своїми кадрами; стара тека — ні запис, ні «другий ракурс»
    keys = _keys()
    kadry = {k: keys[k]["frames"] for k in ("RGIA/592/25/926", "RGIA/592/25/927", "RGIA/592/25/928")}
    assert kadry == {"RGIA/592/25/926": 3, "RGIA/592/25/927": 2, "RGIA/592/25/928": 2}
    assert keys["RGIA/592/25/926"]["path"] == "data/raw/rgia_592/op25-spr-926"
    assert not any(OLD in " ".join([e.get("path") or "", *(e.get("extra_paths") or [])])
                   for e in keys.values())
    assert C.judge(zbirka).link == C.SPLIT and SP.of_dir(zbirka) is None
    assert C.judge(p927).link not in C.BREAKS

    # прогони: у кожної справи — свій із голосом; прогін плівки — рядком
    # `plivka` лише з кадром «-» (0008), якого жодна справа не забрала
    runs = _runs()
    assert runs[RUN]["plivka"] and runs[RUN]["pages_live"] == 1
    assert runs[VOICE]["plivka"] and runs[VOICE]["pages_live"] == 1
    assert S.run_key(runs[RUN]) == "" and S.run_key(runs[VOICE]) == ""
    assert _cases() == {"op25-spr-926", "op25-spr-926-diak_v4", "op25-spr-927",
                        "op25-spr-927-diak_v4", "op25-spr-928", "op25-spr-928-diak_v4"}
    meta = json.loads((space / "reports/htr/op25-spr-927/_htr_meta.json").read_text(
        encoding="utf-8"))
    assert (meta["case_key"], meta["frames_total"], meta["done"]) == ("RGIA/592/25/927", 2, True)
    assert sorted(meta["pages"]) == ["0004.jpg", "0005.jpg"] and meta["failed"] == ["0005.jpg"]
    assert meta["case_dir"] == "data/raw/rgia_592/op25-spr-927"
    assert "stages_total" not in meta and meta["split_from"]["run"] == RUN
    assert sorted(p.name for p in (space / "reports/htr/op25-spr-927").glob("0*")) == [
        "0004.lines.json", "0004.txt", "0005.lines.json", "0005.txt"]
    voice = json.loads((space / "reports/htr/op25-spr-927-diak_v4/_htr_meta.json").read_text(
        encoding="utf-8"))
    assert voice["done"] == 2, "у теці голосу `done` — число сторінок"
    old = json.loads((space / "reports/htr" / RUN / "_htr_meta.json").read_text(
        encoding="utf-8"))
    # мета прогону плівки не позначається: живість — з паспортів частин
    assert "superseded" not in old
    assert OW.live_pages(RUN) == {"0008"} and OW.live_pages(VOICE) == {"0008"}

    # віддача: три справи, жодної «збірної»
    rows = {r["case_key"]: r["status"] for r in SG.nepodileni()}
    assert set(rows) == {"RGIA/592/25/926", "RGIA/592/25/927", "RGIA/592/25/928"}
    assert SG.ZBIRNA not in rows.values()
    # частина, позначена в паспорті неповною, «готовою» не стоїть
    pasport = space / "data/raw/rgia_592/op25-spr-927/_source.json"
    pasport.write_text(json.dumps({**json.loads(pasport.read_text(encoding="utf-8")),
                                   "incomplete": {"why": "решта на іншій плівці"}},
                                  ensure_ascii=False), encoding="utf-8")
    rows = {r["case_key"]: r for r in SG._nepodileni_now()}
    assert rows["RGIA/592/25/927"]["status"] == SG.NEPOVNA
    assert "іншій плівці" in rows["RGIA/592/25/927"]["chastyna"]
    assert rows["RGIA/592/25/926"]["status"] == SG.GOTOVA

    # сховище сторінок: нотатки — у файлах своїх справ
    def _notes(shifra: str) -> list[str]:
        cf = PS.load_case(PS.resolve_case(shifra))
        return sorted(cf.pages) if cf else []

    assert _notes("RGIA 592-25-926") == ["0002.jpg", "0008.jpg"]
    assert _notes("RGIA 592-25-927") == ["0004.jpg"]
    assert _notes("RGIA 592-25-928") == ["0006.jpg"]
    assert got["notes_moved"] == 2

    journal = json.loads((zbirka / SPL.JOURNAL).read_text(encoding="utf-8"))
    assert journal["state"] == "done"


def test_tekstovyi_stor_ne_daie_khit_dvichi(space: Path, zbirka: Path) -> None:
    from nyshporka.search import store as ST

    list(ST.ensure_all([RUN, VOICE], force=True))
    SPL.split(zbirka, MAP)

    # прогін плівки переписано цілим, лише кадром «-»; решту несуть справи
    pages = _store_pages()
    assert pages[RUN] == 1 and pages[VOICE] == 1
    assert pages["op25-spr-926"] == 3 and pages["op25-spr-927"] == 2
    assert pages["op25-spr-928"] == 2


def test_bez_perebudovy_kataloh_ne_chipaie_a_stor_onovliuie(
        space: Path, zbirka: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Пачка тек відкладає обхід диска, але пошук не сміє бачити старий прогін
    поруч із новими: стор оновлюється однаково."""
    from nyshporka.cases import db
    from nyshporka.search import store as ST

    calls: list[Any] = []
    monkeypatch.setattr(db, "rebuild", lambda *a, **k: calls.append(k))
    list(ST.ensure_all([RUN, VOICE], force=True))
    got = SPL.split(zbirka, MAP, rebuild=False)

    assert calls == []
    assert got["index"]["catalog"] is False
    assert any("nysh cases build" in n for n in got["index"]["notes"])
    pages = _store_pages()
    assert pages[RUN] == 1 and {"op25-spr-926", "op25-spr-928"} <= set(pages)


def test_druha_rozbyvka_vidmovliaie(space: Path, zbirka: Path) -> None:
    SPL.split(zbirka, MAP)

    with pytest.raises(SPL.SplitError, match="вже розкладено"):
        SPL.split(zbirka, MAP)


# ── пачка ────────────────────────────────────────────────────────────────────

def _store_names() -> set[str]:
    from nyshporka.search import store as ST

    conn = ST.connect(readonly=True)
    try:
        return set(ST.runs_named(conn))
    finally:
        conn.close()


def _count_index_passes(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    from nyshporka.cases import db
    from nyshporka.search import store as ST

    calls = {"rebuild": 0, "ensure_all": 0, "drop": 0}
    real_rebuild, real_ensure, real_drop = db.rebuild, ST.ensure_all, SPL._drop_from_store

    def rebuild(*a: Any, **k: Any) -> Any:
        calls["rebuild"] += 1
        return real_rebuild(*a, **k)

    def ensure_all(*a: Any, **k: Any) -> Any:
        calls["ensure_all"] += 1
        return real_ensure(*a, **k)

    def drop(*a: Any, **k: Any) -> Any:
        calls["drop"] += 1
        return real_drop(*a, **k)

    monkeypatch.setattr(db, "rebuild", rebuild)
    monkeypatch.setattr(ST, "ensure_all", ensure_all)
    monkeypatch.setattr(SPL, "_drop_from_store", drop)
    return calls


def _druha_plivka(space: Path) -> tuple[Path, list[tuple[str, str, str]]]:
    rel = "rgia_592/RGIA_592_25_930_931"
    d = frames(space, rel, 4)
    REG.describe(d, shifra="RGIA 592-25-930-931")
    run = space / "reports" / "htr" / "RGIA_592_25_930_931"
    run.mkdir(parents=True)
    for n in sorted(p.name for p in d.glob("*.jpg")):
        (run / f"{Path(n).stem}.txt").write_text(f"друга плівка {n}\n", encoding="utf-8")
    (run / "_htr_meta.json").write_text(json.dumps({
        "case_dir": f"data/raw/{rel}", "case_key": "RGIA/592/25/930", "frames_total": 4,
        "model": "pysar_cyr_v31.pt", "script": "cyrillic", "done": True,
        "pages": {f"{i:04d}.jpg": {"lines": 1} for i in range(1, 5)}}), encoding="utf-8")
    S._RUNS_CACHE = None
    return d, [("930", "0001.jpg", "0002.jpg"), ("931", "0003.jpg", "0004.jpg")]


def test_pachka_kataloh_i_stor_odyn_raz_na_pachku(
        space: Path, zbirka: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """⏱ 30.11.2026: кожна плівка платила свою перебудову каталогу й свій прохід
    стору — ~3 хв на плівку. Пачка: два розклади — одна перебудова, одне
    прибирання, один `ensure_all`; результат той самий, що й по теці."""
    from nyshporka.search import store as ST

    druha, karta2 = _druha_plivka(space)
    list(ST.ensure_all([RUN, VOICE, "RGIA_592_25_930_931"], force=True))
    calls = _count_index_passes(monkeypatch)
    with SPL.batch() as kinets:
        one = SPL.split(zbirka, MAP)
        two = SPL.split(druha, karta2)
        assert calls == {"rebuild": 0, "ensure_all": 0, "drop": 0}
        assert SPL.BATCH_NOTE in one["index"]["notes"]

    assert calls == {"rebuild": 1, "ensure_all": 1, "drop": 1}
    # прогони плівок не прибираються, а переписуються лише живими сторінками
    assert kinets["catalog"] is True and kinets["dropped"] == 0
    pages = _store_pages()
    # друга плівка розійшлась по справах цілком — її рядка в сторі більше немає
    assert (pages[RUN], pages[VOICE]) == (1, 1) and "RGIA_592_25_930_931" not in pages
    assert {"op25-spr-926", "op25-spr-927-diak_v4", "op25-spr-930", "op25-spr-931"} <= set(pages)
    assert two["index"]["store"] == 0
    keys = _keys()
    assert "RGIA/592/25/931" in keys and "RGIA/592/25/927" in keys


def test_pachka_rozklad_i_zniattia_ostannia_dia_peremahaie(
        space: Path, zbirka: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Розклали й зняли в одній пачці — стор як до пачки: старі прогони є, нових нема."""
    from nyshporka.search import store as ST

    list(ST.ensure_all([RUN, VOICE], force=True))
    calls = _count_index_passes(monkeypatch)
    with SPL.batch():
        SPL.split(zbirka, MAP)
        SPL.undo(zbirka)

    assert calls["rebuild"] == 1 and calls["ensure_all"] == 1
    names = _store_names()
    assert {RUN, VOICE} <= names
    assert not any(n.startswith("op25-spr-") for n in names)


def test_pachka_pislia_vyniatku_vse_odno_onovliuie_oblik(
        space: Path, zbirka: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Зроблене до збою мусить потрапити в пошук: кінець пачки йде й після винятку."""
    from nyshporka.search import store as ST

    list(ST.ensure_all([RUN, VOICE], force=True))
    calls = _count_index_passes(monkeypatch)
    with pytest.raises(RuntimeError), SPL.batch():
        SPL.split(zbirka, MAP)
        raise RuntimeError("збій посеред пачки")

    assert calls["rebuild"] == 1 and calls["ensure_all"] == 1
    assert "op25-spr-926" in _store_names()


def test_operatsiia_pachky_z_faila(space: Path, zbirka: Path, tmp_path: Path,
                                   monkeypatch: pytest.MonkeyPatch) -> None:
    """`nysh cases batch`: кроки по черзі, хибний крок решти не зупиняє, облік — раз."""
    from nyshporka import ops as O
    from nyshporka.search import store as ST

    druha, _karta2 = _druha_plivka(space)
    list(ST.ensure_all([RUN, VOICE, "RGIA_592_25_930_931"], force=True))
    steps = tmp_path / "kroky.json"
    steps.write_text(json.dumps([
        {"op": "split", "case_dir": str(zbirka),
         "parts": [f"{w}={a}..{b}" for w, a, b in MAP]},
        {"op": "split", "case_dir": str(druha), "parts": ["930=0001.jpg..0009.jpg"]},
        {"op": "split", "case_dir": str(druha),
         "parts": ["930=0001.jpg..0002.jpg", "931=0003.jpg..0004.jpg"]},
    ]), encoding="utf-8")
    calls = _count_index_passes(monkeypatch)
    env = O.call("cases.batch", {"steps_file": str(steps)})

    assert not env.ok and env.data["done"] == 2 and env.data["failed"] == 1
    assert [s["ok"] for s in env.data["steps"]] == [True, False, True]
    assert any(w.code == "step" and "крок 2" in w.text for w in env.warnings)
    assert calls == {"rebuild": 1, "ensure_all": 1, "drop": 1}
    assert {"op25-spr-927", "op25-spr-931"} <= _store_names()


def test_operatsiia_pachky_vidmovliaie_na_nevidomyi_krok(space: Path, tmp_path: Path) -> None:
    from nyshporka import ops as O

    steps = tmp_path / "kroky.json"
    steps.write_text(json.dumps([{"op": "rm", "case_dir": "x"}]), encoding="utf-8")
    env = O.call("cases.batch", {"steps_file": str(steps)})
    assert not env.ok and "op" in (env.error or "")


# ── обрив ────────────────────────────────────────────────────────────────────

def test_obirvana_rozbyvka_dorobliaietsia_tiieiu_samoiu_kartoiu(
        space: Path, zbirka: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(pl: Any) -> int:
        raise OSError("диск зник")

    real = SPL._move_notes
    monkeypatch.setattr(SPL, "_move_notes", _boom)
    with pytest.raises(OSError):
        SPL.split(zbirka, MAP)
    assert json.loads((zbirka / SPL.JOURNAL).read_text(encoding="utf-8"))["state"] == "doing"
    assert RUN in _runs(), "старий прогін знято до того, як розбивку доведено до кінця"

    insha = [("926", "0001.jpg", "0004.jpg"), ("927", "0005.jpg", "0008.jpg")]
    with pytest.raises(SPL.SplitError, match="ІНШОЮ картою"):
        SPL.split(zbirka, insha)

    monkeypatch.setattr(SPL, "_move_notes", real)
    SPL.split(zbirka, MAP)

    assert json.loads((zbirka / SPL.JOURNAL).read_text(encoding="utf-8"))["state"] == "done"
    assert _live(RUN) == 1 and "op25-spr-928" in _cases()


def test_obryv_pislia_poznachky_ne_hubyt_prohoniv(
        space: Path, zbirka: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Обрив після того, як старий прогін позначено заміщеним: перелік
    прогонів його вже не показує, і доробка не сміє вирішити, що прогонів не
    було, — інакше `undo` не поверне позначок."""
    def _boom(pl: Any, **_kw: Any) -> dict[str, Any]:
        raise OSError("диск зник")

    real = SPL._reindex
    monkeypatch.setattr(SPL, "_reindex", _boom)
    with pytest.raises(OSError):
        SPL.split(zbirka, MAP)
    # паспорти й епоха вже на диску: плівка жива лише кадром «-»
    assert _live(RUN) == 1

    monkeypatch.setattr(SPL, "_reindex", real)
    SPL.split(zbirka, MAP)

    journal = json.loads((zbirka / SPL.JOURNAL).read_text(encoding="utf-8"))
    assert journal["runs"] == [RUN, VOICE]
    assert journal["parts"][1]["runs"] == {RUN: "op25-spr-927", VOICE: "op25-spr-927-diak_v4"}
    old = json.loads((space / "reports/htr" / RUN / "_htr_meta.json").read_text(
        encoding="utf-8"))
    # мета прогону плівки не позначається: живість — з паспортів частин
    assert "superseded" not in old
    assert OW.live_pages(RUN) == {"0008"} and OW.live_pages(VOICE) == {"0008"}
    SPL.undo(zbirka)
    assert set(_runs()) == {RUN, VOICE}


# ── зняти ────────────────────────────────────────────────────────────────────

def test_undo_bez_perebudovy_kataloh_ne_chipaie_a_stor_onovliuie(
        space: Path, zbirka: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 30.11.2026 `--undo --no-rebuild` усе одно перебудовував каталог
    (15–25 хв на плівку). Пачка знять — один `cases build` у кінці; стор
    оновлюється однаково."""
    from nyshporka import ops as O
    from nyshporka.cases import db
    from nyshporka.search import store as ST

    list(ST.ensure_all([RUN, VOICE], force=True))
    SPL.split(zbirka, MAP)
    calls: list[Any] = []
    monkeypatch.setattr(db, "rebuild", lambda *a, **k: calls.append(k))
    env = O.call("cases.split", {"case_dir": str(zbirka), "undo": True, "rebuild": False})

    assert env.ok, env
    assert calls == []
    assert any("nysh cases build" in n for n in env.data["notes"])
    conn = ST.connect(readonly=True)
    try:
        names = set(ST.runs_named(conn))
    finally:
        conn.close()
    assert {RUN, VOICE} <= names and "op25-spr-926" not in names


def test_undo_povertaie_yak_bulo(space: Path, zbirka: Path) -> None:
    from nyshporka.cases import chain as C
    from nyshporka.pagestore import store as PS

    SPL.split(zbirka, MAP)

    got = SPL.undo(zbirka)

    assert not got["kept"], got["kept"]
    assert sorted(got["runs_removed"]) == ["op25-spr-926", "op25-spr-926-diak_v4", "op25-spr-927",
                                           "op25-spr-927-diak_v4", "op25-spr-928", "op25-spr-928-diak_v4"]
    for spr in ("926", "927", "928"):
        assert not (space / f"data/raw/rgia_592/spr-{spr}").exists()
    assert len(list(zbirka.glob("*.jpg"))) == 8, "undo зачепив кадри старої теки"
    assert not (zbirka / SPL.JOURNAL).exists()
    side = json.loads((zbirka / "_source.json").read_text(encoding="utf-8"))
    assert "split_into" not in side and side["spr_to"] == "929"
    assert C.judge(zbirka).link == C.BUNDLE_FOLDER
    assert set(_runs()) == {RUN, VOICE}
    assert list(_keys()) == ["RGIA/592/25/926"]
    cf = PS.load_case(PS.resolve_case("RGIA 592-25-926"))
    assert sorted(cf.pages) == ["0002.jpg", "0004.jpg", "0006.jpg", "0008.jpg"]


def test_proba_zniattia_nichoho_ne_znimaie(space: Path, zbirka: Path) -> None:
    """🔴 04.11.2026 `nysh cases split <тека> --undo --dry-run` справді знімав
    розбивку: гілка `undo` в операції стояла раніше за `dry_run`."""
    from nyshporka import ops as O

    SPL.split(zbirka, MAP)

    env = O.call("cases.split", {"case_dir": str(zbirka), "undo": True, "dry_run": True})

    assert env.ok, env.error
    assert env.data["dry_run"] is True
    assert sorted(env.data["runs_removed"]) == [
        "op25-spr-926", "op25-spr-926-diak_v4", "op25-spr-927", "op25-spr-927-diak_v4",
        "op25-spr-928", "op25-spr-928-diak_v4"]
    assert (zbirka / SPL.JOURNAL).exists(), "проба зняла розбивку"
    for spr in ("926", "927", "928"):
        assert (space / f"data/raw/rgia_592/op25-spr-{spr}").is_dir()
        assert (space / f"reports/htr/op25-spr-{spr}").is_dir()
    side = json.loads((zbirka / "_source.json").read_text(encoding="utf-8"))
    assert side["split_into"] == ["RGIA/592/25/926", "RGIA/592/25/927", "RGIA/592/25/928"]

    got = O.call("cases.split", {"case_dir": str(zbirka), "undo": True})
    assert got.ok and not (zbirka / SPL.JOURNAL).exists()


def test_undo_ne_chipaie_zminenoho_pislia_rozbyvky(space: Path, zbirka: Path) -> None:
    SPL.split(zbirka, MAP)
    pravka = space / "reports/htr/op25-spr-927/0004.txt"
    pravka.write_text("виправлено оком\n", encoding="utf-8")
    chuzhe = space / "data/raw/rgia_592/op25-spr-928/notatka.txt"
    chuzhe.write_text("моє", encoding="utf-8")

    got = SPL.undo(zbirka)

    assert pravka.read_text(encoding="utf-8") == "виправлено оком\n"
    assert chuzhe.exists()
    assert len(got["kept"]) == 2 and "op25-spr-927" not in got["runs_removed"]


# ── відмови ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(("karta", "why"), [
    ([("926", "0001.jpg", "0003.jpg"), ("927", "0003.jpg", "0008.jpg")], "у дві частини"),
    ([("926", "0001.jpg", "0003.jpg"), ("927", "0005.jpg", "0008.jpg")], "не покриває 1 кадрів"),
    ([("926", "0001.jpg", "0003.jpg"), ("927", "0004.jpg", "0009.jpg")], "у теці немає"),
    ([("926", "0005.jpg", "0003.jpg"), ("927", "0006.jpg", "0008.jpg")], "стоїть після"),
    ([("926", "0001.jpg", "0008.jpg")], "менше двох справ"),
    ([("-", "0001.jpg", "0008.jpg")], "менше двох справ"),
    ([("-", "0001.jpg", "0003.jpg"), ("-", "0004.jpg", "0008.jpg")], "менше двох справ"),
    ([("926", "0001.jpg", "0003.jpg"), ("926", "0004.jpg", "0008.jpg")], "названо двічі"),
    ([], "карти немає"),
])
def test_vidmovy_karty(space: Path, zbirka: Path, karta: list[Any], why: str) -> None:
    with pytest.raises(SPL.SplitError, match=why):
        SPL.plan(zbirka, karta)
    assert not (zbirka / SPL.JOURNAL).exists()


def test_odna_sprava_i_shmatok_na_zvedennia(space: Path, zbirka: Path) -> None:
    """Плівка, де одна справа, а решта — початок справи з наступної плівки:
    розбивка дає одну справу, шматок лишається поза справами для `cases join`."""
    pl = SPL.plan(zbirka, [("926", "0001.jpg", "0003.jpg"), ("-", "0004.jpg", "0008.jpg")])

    assert [p.leftover for p in pl.parts] == [False, True]
    assert pl.parts[0].names == ["0001.jpg", "0002.jpg", "0003.jpg"]


def test_mezhu_kadru_ne_zsuvaie(space: Path, zbirka: Path) -> None:
    """«Від..до» включно: останній названий кадр — ще цієї справи."""
    pl = SPL.plan(zbirka, MAP)

    assert pl.parts[0].names == ["0001.jpg", "0002.jpg", "0003.jpg"]
    assert pl.parts[1].names[0] == "0004.jpg"


def test_chuzhu_teku_ne_zaimaie(space: Path, zbirka: Path) -> None:
    frames(space, "rgia_592/spr-927", 2)

    with pytest.raises(SPL.SplitError, match="уже існує й містить інше"):
        SPL.plan(zbirka, MAP)


def test_nomer_bez_shyfry_pasporta_vidmovliaie(space: Path) -> None:
    d = frames(space, "rgia_592/RGIA_592_25_10_11", 4)

    with pytest.raises(SPL.SplitError, match="Назвіть шифру повністю"):
        SPL.plan(d, [("10", "0001.jpg", "0002.jpg"), ("11", "0003.jpg", "0004.jpg")])
    pl = SPL.plan(d, [("РДІА 592-25-10", "0001.jpg", "0002.jpg"),
                      ("РДІА 592-25-11", "0003.jpg", "0004.jpg")])
    assert [p.key for p in pl.parts] == ["RGIA/592/25/10", "RGIA/592/25/11"]


def test_inshyi_tom_bez_copy_vidmovliaie(space: Path, zbirka: Path,
                                        monkeypatch: pytest.MonkeyPatch) -> None:
    def _no_link(src: Any, dst: Any) -> None:
        raise OSError(17, "Invalid cross-device link")

    monkeypatch.setattr(os, "link", _no_link)

    with pytest.raises(SPL.SplitError, match="--copy"):
        SPL.split(zbirka, MAP)
    SPL.undo(zbirka)

    SPL.split(zbirka, MAP, copy=True)
    kopiia = space / "data/raw/rgia_592/op25-spr-927/0004.jpg"
    assert kopiia.read_bytes() == (zbirka / "0004.jpg").read_bytes()
    assert not os.path.samefile(kopiia, zbirka / "0004.jpg")


def test_karta_z_faila(space: Path, zbirka: Path) -> None:
    f = space / "karta.json"
    f.write_text(json.dumps([{"spr": w, "first": a, "last": b} for w, a, b in MAP]),
                 encoding="utf-8")

    assert SPL.load_map(f) == MAP
    assert SPL.parse_part("926 = 0001.jpg .. 0003.jpg") == MAP[0]
    with pytest.raises(SPL.SplitError, match="чекаю"):
        SPL.parse_part("926:0001-0003")


@pytest.mark.skipif(os.name != "nt", reason="junction — лише Windows")
def test_kliuchi_teky_cherez_junction_i_rozkryti(tmp_path: Path) -> None:
    """Хмарний захід пише в мету розкритий шлях архівного диска, локальний — через
    junction (data/raw/…). Розбивка мусить знаходити прогони за обома."""
    import _winapi

    from nyshporka.cases.split import _dir_keys

    real = tmp_path / "archive" / "plivka"
    real.mkdir(parents=True)
    link = tmp_path / "raw" / "plivka"
    link.parent.mkdir()
    _winapi.CreateJunction(str(real), str(link))
    keys = _dir_keys(link)
    assert str(Path(os.path.abspath(link))) in keys
    assert str(real.resolve()) in keys


# ── кадри в бакеті ───────────────────────────────────────────────────────────

@pytest.fixture
def plivka_r2(space: Path) -> Path:
    """Та сама збірна тека, але кадри лежать архівами в бакеті: у теці лише маніфест.

    Так приходить плівка FamilySearch, узята «лише прогнати» (`fs get --to-cloud`):
    дві справи з восьми кадрів розкладено 29.10.2026 без жодного кадру на диску.
    """
    from nyshporka.cases import db

    d = frames(space, OLD, 8)
    REG.describe(d, shifra="RGIA 592-25-926-929")
    _run(space, RUN, d, key="RGIA/592/25/926")
    _run(space, VOICE, d, key="RGIA/592/25/926", voice=True)
    names = sorted(p.name for p in d.glob("*.jpg"))
    for p in d.glob("*.jpg"):
        p.unlink()
    (d / "_r2_frames.json").write_text(json.dumps({
        "frames": [{"name": n, "size": 10, "w": 4, "h": 3, "sha256": n} for n in names],
        "parts": [{"key": "cases/x/part-001.tar", "frames": names[:5], "bytes": 50},
                  {"key": "cases/x/part-002.tar", "frames": names[5:], "bytes": 30}],
        "bucket": "test-bucket", "dgs": "004471137"}, ensure_ascii=False), encoding="utf-8")
    db.rebuild(rescan=True)
    return d


def test_kadry_v_bakieti_rozkladaiutsia_maniestom(space: Path, plivka_r2: Path) -> None:
    got = SPL.split(plivka_r2, MAP)

    assert [p["frames"] for p in got["parts"]] == [3, 2, 2, 1]
    p927 = space / "data/raw/rgia_592/op25-spr-927"
    assert not list(p927.glob("*.jpg")), "кадрів на диску не було — і не мало з'явитись"
    man = json.loads((p927 / "_r2_frames.json").read_text(encoding="utf-8"))
    assert [f["name"] for f in man["frames"]] == ["0004.jpg", "0005.jpg"]
    assert man["parts"] == [{"key": "cases/x/part-001.tar", "frames": ["0004.jpg", "0005.jpg"],
                             "bytes": 50, "frames_in_archive": 5}]
    assert man["bucket"] == "test-bucket" and man["split_from"]["from"] == 4
    # справа з одного архіву бере лише його
    p928 = json.loads((space / "data/raw/rgia_592/op25-spr-928/_r2_frames.json").read_text(
        encoding="utf-8"))
    assert [x["key"] for x in p928["parts"]] == ["cases/x/part-002.tar"]
    side = json.loads((p927 / "_source.json").read_text(encoding="utf-8"))
    assert side["frames_remote"] is True and side["r2_keys"] == ["cases/x/part-001.tar"]
    assert side["split_from"]["frames"] == 2

    from nyshporka.cloud.verify import remote_frames

    keys = _keys()
    assert sorted(keys) == ["RGIA/592/25/926", "RGIA/592/25/927", "RGIA/592/25/928"]
    assert {k: len(remote_frames(space / keys[k]["path"])) for k in keys} == {
        "RGIA/592/25/926": 3, "RGIA/592/25/927": 2, "RGIA/592/25/928": 2}
    meta = json.loads((space / "reports/htr/op25-spr-927/_htr_meta.json").read_text(
        encoding="utf-8"))
    assert (meta["frames_total"], meta["done"]) == (2, True)

    SPL.undo(plivka_r2)
    assert not p927.exists()
    assert (plivka_r2 / "_r2_frames.json").is_file()
    assert set(_runs()) == {RUN, VOICE}


def test_kadry_v_bakieti_bez_vsikh_arkhiviv_vidmovliaie(space: Path, plivka_r2: Path) -> None:
    f = plivka_r2 / "_r2_frames.json"
    data = json.loads(f.read_text(encoding="utf-8"))
    data["parts"] = data["parts"][:1]
    f.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(SPL.SplitError, match="архіви маніфесту"):
        SPL.plan(plivka_r2, MAP)


def test_kadry_pid_krop_ne_zaminiaiut_maniestu(space: Path, plivka_r2: Path) -> None:
    """Кадр, докачаний під кроп кандидата, не робить теку «локальною»."""
    (plivka_r2 / "0004.jpg").write_bytes(b"jpg4")

    got = SPL.plan(plivka_r2, MAP)

    assert got.remote is not None and len(got.names) == 8
    assert [len(p.names) for p in got.parts] == [3, 2, 2, 1]
