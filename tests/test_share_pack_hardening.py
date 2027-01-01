"""Що їде в пакет: лише прочитання справи, без нотаток дослідження.

Вади, знайдені рев'ю 24.09.2026 на справжніх пакетах живого простору: у
пакет їхали вимірювальні й пробні прогони з нотатками з мети, а назва справи
несла робочі позначки паспорта. Плюс картка, яку задає людина чи агент.
"""
from __future__ import annotations

import json
import tarfile
from pathlib import Path
from typing import Any

import pytest
from _share import make_run

from nyshporka.share import bundle, opys

#: Кадрів у тестовій справі немає — пакування мусить про це сказати вголос.
BEZ_KADRIV = {"frames_unknown": "тестова справа без кадрів"}


@pytest.fixture
def space(tmp_path: Path) -> Any:
    from nyshporka.core import workspace as W

    W.use(W.Workspace(root=tmp_path / "ws", name="тест", origin="test"))
    yield tmp_path / "ws"
    W.reset()


def _root(space: Path) -> Path:
    d = space / "reports" / "htr"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _meta(d: Path, **extra: Any) -> None:
    p = d / bundle.META_NAME
    m = json.loads(p.read_text(encoding="utf-8"))
    m.update(extra)
    p.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")


def _keep_only(d: Path, names: list[str]) -> None:
    for f in d.glob("*.txt"):
        if f.name not in names:
            f.unlink()


# ── A2: які прогони — голоси пакета ─────────────────────────────────────────

def test_dvi_ziomky(space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Старий паспорт без кадрів, другий прогін із іншою адресою та знаменником."""
    from types import SimpleNamespace

    from nyshporka import library
    from nyshporka.share import card, publish

    key = "DAHMO/315/1/8433"
    a, b = [space / "data/raw" / n for n in ("persha", "druha")]
    runs = []
    for n, d in enumerate((a, b), 3):
        d.mkdir(parents=True)
        side = {"shifra": "ДАХмО 315-1-8433", "fetched_from": "familysearch",
                "dgs": f"00700000{n}", "frames_got": n,
                "files": [{"sha256": f"{i:064x}"} for i in range(n)]}
        (d / "_source.json").write_text(json.dumps(side), encoding="utf-8")
        run = make_run(_root(space), d.name, pages=n, case_key=key)
        _meta(run, case_dir=str(d / "pages"))
        runs.append(run)
    row = {"key": key, "path": str(a), "extra_paths": [str(b)]}
    monkeypatch.setattr(library, "library_lookup", lambda: SimpleNamespace(entries=[row]))
    monkeypatch.setattr(card, "get", lambda k: {"frames": 999, "scans": {"url": "https://example.org"}})
    info = {"key": key, "rows": []}
    with pytest.raises(publish.PublishError, match="кілька зйомок"):
        publish.build_manifest(key, runs=(runs, info))
    for n, run in enumerate(runs, 3):
        m, *_ = publish.build_manifest(key, runs=([run], info))
        assert m.frames_total == n and m.pages == n and m.frames["set_sha256"]
        assert [r["ref"] for r in m.refs] == [f"dgs:00700000{n}"]
        assert not any("example.org" in x["url"] for x in m.links)
    assert not publish._frame_set(b, 3)
    _meta(runs[1], case_dir=str(space / "unregistered"))
    with pytest.raises(publish.PublishError, match="Перевірте"):
        publish.build_manifest(key, runs=([runs[1]], info))
    # Різні номери вказують і на дві частини однієї книги.
    (b / "_source.json").write_text(json.dumps({"dgs": "007000004", "split_from": {"from": 1}}))
    assert publish._shooting_home(key, runs) is None


def test_zamir_ne_ide(space: Path) -> None:
    from nyshporka.share.publish import choose_voices

    root = _root(space)
    main = make_run(root, "230-1-130", pages=5)
    zamir = make_run(root, "230-1-130-skryba_v6", pages=5, model="skryba_f792_v6.mlmodel")
    _meta(zamir, control_run=True, control_why="Прогін зроблено ЯК ВИМІР")
    got, skipped = choose_voices([main, zamir], "DAHMO/315/8433")
    assert got == [main]
    assert skipped[0]["run"] == zamir.name and "вимір" in skipped[0]["why"]


def test_proba_tiieyi_zh_modeli_ne_ide_a_chastyny_idut(space: Path) -> None:
    from nyshporka.share.publish import choose_voices

    root = _root(space)
    full = make_run(root, "a-full", pages=10, model="skryba.mlmodel")
    proba = make_run(root, "a-probe", pages=10, model="skryba.mlmodel")
    _keep_only(proba, ["0002.txt", "0003.txt"])
    part_b = make_run(root, "b-part", pages=10, model="pysar.pt")
    part_a = make_run(root, "a-part", pages=10, model="pysar.pt")
    _keep_only(part_a, [f"{i:04d}.txt" for i in range(1, 6)])
    _keep_only(part_b, [f"{i:04d}.txt" for i in range(6, 11)])

    got, skipped = choose_voices([full, proba, part_a, part_b], "DAHMO/315/8433")
    assert set(got) == {full, part_a, part_b}
    assert [s["run"] for s in skipped] == ["a-probe"]


def test_prohin_inshoi_spravy_i_chuzhyi_ne_idut(space: Path) -> None:
    from nyshporka.share.publish import choose_voices

    root = _root(space)
    main = make_run(root, "010241")
    other = make_run(root, "010241-01-00886", case_key="DAHMO/315/886")
    shared = make_run(root, "010241-diak")
    _meta(shared, shared={"from": "oksana"})
    got, skipped = choose_voices([main, other, shared], "DAHMO/315/8433")
    assert got == [main]
    assert {s["run"] for s in skipped} == {other.name, shared.name}


def test_skip_run_vid_liudyny(space: Path) -> None:
    from nyshporka.share.publish import choose_voices

    root = _root(space)
    a = make_run(root, "r1")
    b = make_run(root, "r2", model="diak.mlmodel")
    got, skipped = choose_voices([a, b], "", skip=["r2"])
    assert got == [a] and skipped[0]["run"] == "r2"


def test_meta_bilym_spyskom() -> None:
    raw = {"model": "m", "engine": "kraken", "case_dir_note": "з боксу", "_note": "x",
           "control_why": "вимір", "merged_from": ["a"], "rescued": {"1": "догін"},
           "orphan_note": "y", "case_key_note": "z",
           "pages": {"0001.jpg": {"lines": 2, "conf": 0.9, "rss_mb": 1677,
                                  "vram_peak_mb": 2376}}}
    got = bundle.clean_meta(raw)
    assert set(got) == {"model", "engine", "pages"}
    assert got["pages"]["0001.jpg"] == {"lines": 2, "conf": 0.9}


def test_znamennyk_chastyn_i_dvokh_modelei() -> None:
    """Частини однієї моделі — сумою сторінок, дві моделі — не подвоюються."""
    pa = {f"{i:04d}.txt": "рядок\n" for i in range(1, 6)}
    pb = {f"{i:04d}.txt": "рядок\n" for i in range(6, 11)}
    full = {f"{i:04d}.txt": "рядок\n" for i in range(1, 11)}
    got = bundle.tally({"a": pa, "b": pb, "d": full},
                       {"a": "pysar", "b": "pysar", "d": "diak"})
    assert got["pages"] == 10


def test_pakuvannia_nese_vidkynuti_prohony(space: Path, monkeypatch: Any) -> None:
    from nyshporka.share import publish as PUB

    root = _root(space)
    make_run(root, "spr-8433", pages=3)
    zamir = make_run(root, "spr-8433-skryba", pages=3, model="skryba.mlmodel")
    _meta(zamir, control_run=True)
    monkeypatch.setattr("nyshporka.htr_store.runs_for_scope", lambda scope: {
        "rows": [{"name": "spr-8433"}], "kind": "case", "key": "DAHMO/315/8433",
        "shifra": "ДАХмО 315-1-8433"})
    monkeypatch.setattr("nyshporka.cloud.verify.voice_dirs", lambda d: [zamir])

    got = PUB.pack("DAHMO/315/8433", geometry=False, extra=BEZ_KADRIV)
    assert got["runs"] == ["spr-8433"]
    assert got["skipped_runs"][0]["run"] == "spr-8433-skryba"
    with tarfile.open(got["path"]) as tar:
        assert not [n for n in tar.getnames() if "skryba" in n]
        meta = json.loads(tar.extractfile(f"runs/spr-8433/{bundle.META_NAME}").read())  # type: ignore[union-attr]
    assert "case_dir" not in meta


# ── A3: назва й жанр без нотаток ────────────────────────────────────────────

@pytest.mark.parametrize("raw, want", [
    ("Метрична книга Н+Ш+С (титулка звірена 2026-07-09)", "Метрична книга Н+Ш+С"),
    ("Метрична книга с. Вербівка, 1890-1891. FS-тег: Religious Death Records, verbivka.",
     "Метрична книга с. Вербівка, 1890-1891"),
    ("Судова справа, 1895-1896; FS-місце: Verbivka, Podolia.",
     "Судова справа, 1895-1896"),
    ("Позов про 120 руб. (звірено по сканах 2026-07-20)", "Позов про 120 руб."),
    ("Купча, на десяти півлистах. ⚠ У справі є документ від 1864 р.",
     "Купча, на десяти півлистах"),
    ("Справа **Петренка А.** про борг", "Справа Петренка А. про борг"),
    ("Переселення: наряд 1-ї черги 1929 р. по Вербівці",
     "Переселення: наряд 1-ї черги 1929 р. по Вербівці"),
])
def test_nazva_bez_notatok(raw: str, want: str) -> None:
    assert opys.title(raw, None) == want


def test_zhanr_pasporta_chystytsia() -> None:
    got = opys.sidecar_extras({"record_type": "Метрична книга Н+Ш+С (титулка звірена "
                                              "2026-07-09) — м. Слобідка"})
    assert "звірена" not in got["record_type"]


# ── H: картка від людини чи агента ──────────────────────────────────────────

def test_kartka_z_pakuvannia_zapamiatovuietsia(space: Path, monkeypatch: Any) -> None:
    from nyshporka.share import card as K
    from nyshporka.share import publish as PUB

    run = make_run(_root(space), "spr-8433")
    monkeypatch.setattr(PUB, "resolve_runs", lambda scope, **kw: (
        [run], {"key": "DAHMO/315/8433", "shifra": "ДАХмО 315-1-8433"}))
    fields = K.normalize(title="Сповідні розписи Слобідки", years="1795-1797",
                         places=["Слобідка"], doc_type="confession")

    got = PUB.pack("DAHMO/315/8433", geometry=False, card_fields=fields, extra=BEZ_KADRIV)
    case = got["manifest"]["case"]
    assert case["title"] == "Сповідні розписи Слобідки"
    assert case["years"] == [1795, 1797] and case["doc_type"] == "confession"

    again = PUB.pack("DAHMO/315/8433", geometry=False, extra=BEZ_KADRIV)
    assert again["manifest"]["case"]["title"] == "Сповідні розписи Слобідки", \
        "наступне пакування мусить узяти ту саму картку"


def test_kartka_dry_run_ne_pyshe(space: Path, monkeypatch: Any) -> None:
    from nyshporka.share import card as K
    from nyshporka.share import publish as PUB

    run = make_run(_root(space), "spr-8433")
    monkeypatch.setattr(PUB, "resolve_runs", lambda scope, **kw: (
        [run], {"key": "DAHMO/315/8433", "shifra": "ДАХмО 315-1-8433"}))
    PUB.pack("DAHMO/315/8433", dry_run=True, card_fields={"title": "Проба"})
    assert K.get("DAHMO/315/8433") == {}


@pytest.mark.parametrize("kw, match", [
    ({"years": "сімнадцяте"}, "роки"), ({"years": "1200"}, "межами"),
    ({"title": "x" * 400}, "довша"), ({"title": "Справа [[Осип]]"}, "дерева"),
    ({"doc_type": "невідоме"}, "невідомий"),
])
def test_kartka_perevirka(kw: dict[str, Any], match: str) -> None:
    from nyshporka.share import card as K

    with pytest.raises(K.CardError, match=match):
        K.normalize(**kw)


def test_zhanr_pidpysom_a_ne_kodom() -> None:
    from nyshporka.share import card as K

    if not K.genres():
        pytest.skip("довідника жанрів немає")
    assert K.normalize(doc_type="сповідні")["doc_type"] == "confession"


def test_kartka_operatsiieiu(space: Path) -> None:
    from nyshporka import ops as O

    env = O.call("share.card", {"case": "DAHMO/315/8433", "title": "Назва",
                                "place": ["Слобідка", "Вербівка"]})
    assert env.ok, env.error
    assert env.data["card"]["places"] == ["Слобідка", "Вербівка"]
    env = O.call("share.card", {"case": "DAHMO/315/8433", "title": ""})
    assert "title" not in env.data["card"]
    env = O.call("share.card", {"case": "DAHMO/315/8433", "clear": True})
    assert env.data["card"] == {}


@pytest.mark.parametrize("raw, want", [
    ("rymo_katolytska", "rymo_katolytska"), ("Римо-католицька", "rymo_katolytska"),
    (" цивільні  акти ", "tsyvilna"), ("-", "-"), ("", ""),
])
def test_konfesiia_kartky_kodom_chy_pidpysom(raw: str, want: str) -> None:
    from nyshporka.share import card as K

    assert K.normalize(konfesiia=raw) == {"konfesiia": want}


def test_konfesiia_kartky_nevidoma() -> None:
    from nyshporka.share import card as K

    with pytest.raises(K.CardError, match=r"невідома.*yudeiska"):
        K.normalize(konfesiia="католицька")


def test_konfesiia_kartky_ide_v_manifest(space: Path, monkeypatch: Any) -> None:
    """Автор каже конфесію — у маніфесті `case.denomination`, його читає каталог Супряги."""
    from nyshporka import ops as O
    from nyshporka.share import publish as PUB

    env = O.call("share.card", {"case": "DAHMO/315/8433", "konfesiia": "pravoslavna"})
    assert env.ok, env.error
    assert env.data["card"]["konfesiia"] == "pravoslavna"
    run = make_run(_root(space), "spr-8433")
    monkeypatch.setattr(PUB, "resolve_runs", lambda scope, **kw: (
        [run], {"key": "DAHMO/315/8433", "shifra": "ДАХмО 315-1-8433"}))
    got = PUB.pack("DAHMO/315/8433", geometry=False, extra=BEZ_KADRIV)
    assert got["manifest"]["case"]["denomination"] == "pravoslavna"
    env = O.call("share.card", {"case": "DAHMO/315/8433", "konfesiia": ""})
    assert "konfesiia" not in env.data["card"]
    got = PUB.pack("DAHMO/315/8433", geometry=False, extra=BEZ_KADRIV)
    assert "denomination" not in got["manifest"]["case"], "стерте не їде"


def test_tablytsia_z_chyslamy_pakuietsia(space: Path, monkeypatch: Any) -> None:
    """Козацький список 1739 року: числа окремими рядками, імена прочитано (25.12.2026).

    Сервер судить за маніфестом, тож обидва нові числа мусять доїхати в ньому.
    """
    from nyshporka.share import publish as PUB

    run = make_run(_root(space), "spr-8433")
    for f in run.glob("*.txt"):
        f.write_text("Ѳедоръ Ярошенка\n27\n1\n1\n2\n-\n1\n", encoding="utf-8")
    monkeypatch.setattr(PUB, "resolve_runs", lambda scope, **kw: (
        [run], {"key": "DAHMO/315/8433", "shifra": "ДАХмО 315-1-8433"}))
    got = PUB.pack("DAHMO/315/8433", geometry=False, extra=BEZ_KADRIV)
    d = got["manifest"]["decode"]
    assert d["chars"] / d["lines"] < 5
    assert d["text_chars"] / d["text_lines"] == len("Ѳедоръ Ярошенка")
    assert not got["gates"]["refusals"]


def test_kartka_nazyvaie_khto_trymaie_kadry(space: Path, monkeypatch: Any) -> None:
    """Текст, читаний із приватної колекції, мусить казати, куди йти по кадри.

    30.09.2026: у пулі лежали десятки справ, прочитаних із кадрів дослідника,
    яких немає ні в FamilySearch, ні в Commons, — і пакет цього не називав.
    """
    from nyshporka.share import card as K
    from nyshporka.share import publish as PUB

    run = make_run(_root(space), "spr-8433")
    monkeypatch.setattr(PUB, "resolve_runs", lambda scope, **kw: (
        [run], {"key": "DAHMO/315/8433", "shifra": "ДАХмО 315-1-8433"}))
    fields = K.normalize(scans="Колекція дослідника=https://example.org/kolektsiia")
    got = PUB.pack("DAHMO/315/8433", geometry=False, card_fields=fields, extra=BEZ_KADRIV,
                   links=[{"label": "ще", "url": "https://example.org/inshe"}])
    links = got["manifest"]["links"]
    assert links[0] == {"label": "Колекція дослідника",
                        "url": "https://example.org/kolektsiia", "role": "scans"}
    assert links[1]["url"] == "https://example.org/inshe"

    again = PUB.pack("DAHMO/315/8433", geometry=False, extra=BEZ_KADRIV)
    assert again["manifest"]["links"][0]["role"] == "scans", \
        "власник кадрів їде з кожним пакуванням, а не лише з тим, де його назвали"

    K.set_fields("DAHMO/315/8433", K.normalize(scans=""))
    assert "scans" not in K.get("DAHMO/315/8433")


@pytest.mark.parametrize("raw, want", [
    ("https://example.org/a?x=1", {"label": "", "url": "https://example.org/a?x=1"}),
    ("Підпис=https://example.org/a?x=1", {"label": "Підпис", "url": "https://example.org/a?x=1"}),
])
def test_kadry_kartky_rozbir(raw: str, want: dict[str, str]) -> None:
    from nyshporka.share import card as K

    assert K.normalize(scans=raw)["scans"] == want


def test_kadry_kartky_bez_adresy() -> None:
    from nyshporka.share import card as K

    with pytest.raises(K.CardError, match="посилання"):
        K.normalize(scans="колекція дослідника")


# ── Кадри, яких на диску немає ──────────────────────────────────────────────
# 28.09.2026 у пулі стояли 46 справ одного видавця з «кадрів не названо»: читав
# із PDF, зображень у теці немає, і знаменника не мав звідки взятися.

def _bez_kadriv(space: Path, monkeypatch: Any, library: int = 0) -> Any:
    from nyshporka.share import align
    from nyshporka.share import publish as PUB

    run = make_run(_root(space), "spr-2149", pages=4)
    monkeypatch.setattr(PUB, "resolve_runs", lambda scope, **kw: (
        [run], {"key": "DAZHO/1/2149", "shifra": "ДАЖО 1-77-2149"}))
    monkeypatch.setattr(align, "library_frames", lambda key: library)
    return PUB


def test_kartka_nazyvaie_kadry(space: Path, monkeypatch: Any) -> None:
    from nyshporka.share import card as K

    PUB = _bez_kadriv(space, monkeypatch)
    got = PUB.pack("DAZHO/1/2149", geometry=False, partial_why="лише Пряжів",
                   card_fields=K.normalize(frames=310))
    fr = got["manifest"]["frames"]
    assert fr["total"] == 310 and fr["on_disk"] == 0
    assert fr["listed"] == 0, "прив'язувати текст нема до чого — listed лишається нулем"
    assert not any(w["code"] == "frames_unknown" for w in got["gates"]["warnings"])
    assert K.get("DAZHO/1/2149")["frames"] == 310, "число запам'ятовується, як і назва"


def test_pdf_z_biblioteky_daie_znamennyk(space: Path, monkeypatch: Any) -> None:
    PUB = _bez_kadriv(space, monkeypatch, library=4)
    got = PUB.pack("DAZHO/1/2149", geometry=False, dry_run=True)
    assert got["manifest"]["frames"]["total"] == 4


def test_bez_chysla_poperedzhennia_kazhe_yak(space: Path, monkeypatch: Any) -> None:
    PUB = _bez_kadriv(space, monkeypatch)
    got = PUB.pack("DAZHO/1/2149", geometry=False, dry_run=True)
    tekst = next(w["text"] for w in got["gates"]["warnings"] if w["code"] == "frames_unknown")
    assert "--frames" in tekst, "попередження мусить казати, як виправити"


def test_kadry_kartky_mezhi() -> None:
    from nyshporka.share import card as K

    with pytest.raises(K.CardError, match="межами"):
        K.normalize(frames=-1)
    with pytest.raises(K.CardError, match="межами"):
        K.normalize(frames=K.MAX_FRAMES + 1)
    assert K.normalize(frames=0) == {"frames": ""}, "0 стирає поле"


# ── C14: застарілий geom-файл ────────────────────────────────────────────────

def test_bez_heometrii_staryi_geom_prybyraietsia(space: Path, monkeypatch: Any) -> None:
    from nyshporka.share import publish as PUB

    run = make_run(_root(space), "spr-8433", geometry=True)
    monkeypatch.setattr(PUB, "resolve_runs", lambda scope, **kw: (
        [run], {"key": "", "shifra": "ДАХмО 315-1-8433"}))
    z = PUB.pack("ДАХмО 315-1-8433", geometry=True, extra=BEZ_KADRIV)
    geom = Path(z["geom"]["path"])
    assert geom.is_file()
    PUB.pack("ДАХмО 315-1-8433", geometry=False, extra=BEZ_KADRIV)
    assert not geom.exists(), "рамки старого пакування поїхали б до нового тексту"


def test_chastyny_spravy_ne_perepysuiut_odna_odnu(space: Path, monkeypatch: Any) -> None:
    """🔴 Шифра в частин одна. Під спільним іменем файла внесок частини 1 привіз текст
    частини 2 (26.12.2026)."""
    from nyshporka.share import publish as PUB

    runs = {n: make_run(_root(space), n, pages=k) for k, n in enumerate(("spr-t1", "spr-t2"), 3)}

    def pack(scope: str, kind: str, **kw: Any) -> Path:
        dirs = [runs[scope]] if kind == "run" else list(runs.values())
        monkeypatch.setattr(PUB, "resolve_runs", lambda s, **k: (
            dirs, {"key": "", "shifra": "ДАХмО 315-1-8433", "kind": kind}))
        got = PUB.pack(scope, geometry=False, extra=BEZ_KADRIV, **kw)
        return Path(got["path"])

    t1, t2 = pack("spr-t1", "run"), pack("spr-t2", "run")
    assert t1 != t2 and [bundle.read_manifest(f).pages for f in (t1, t2)] == [3, 4]
    assert pack("spr-t1", "run") == t1, "повтор тієї самої частини — той самий файл"
    tsila = pack("ДАХмО 315-1-8433", "case")
    assert tsila.stem.endswith("8433"), "ім'я пакета цілої справи не міняється"
    assert t1.stem.startswith(tsila.stem + "_") and t2.stem.startswith(tsila.stem + "_")


def test_zaiavka_i_baity_z_odnoho_chytannia(space: Path, tmp_path: Path,
                                            monkeypatch: Any) -> None:
    """Файл переписано між заявкою й заливкою — їде те, що заявлено."""
    from _share import manifest_for

    from nyshporka.share import catalog, upload

    pershyi, druhyi = tmp_path / "p.nyshtext", tmp_path / "d.nyshtext"
    for f, kilk in ((pershyi, 3), (druhyi, 4)):
        run = make_run(_root(space), f"spr-{kilk}", pages=kilk)
        bundle.write(f, manifest_for([bundle.voice_of(run)], pages=kilk, frames=kilk), [run])
    zaiavleno: dict[str, Any] = {}
    zalyto: list[bytes] = []

    def _request(method: str, url: str, **kw: Any) -> dict[str, Any]:
        if "/contributions/" in url:
            return {"ready": True, "status": "nove"}
        zaiavleno.update(kw["body"])
        pershyi.write_bytes(druhyi.read_bytes())
        return {"contribution": 7, "upload": {"text": "https://r2.example/t.nyshtext"}}

    monkeypatch.setattr(catalog, "may_send_key", lambda home, explicit=False: True)
    monkeypatch.setattr(upload, "_request", _request)
    monkeypatch.setattr(upload, "_put", lambda url, blob: zalyto.append(blob))
    upload.publish(pershyi, base="https://nyshporka.online/v1", auth="k")
    zalytyi = tmp_path / "zalyte.nyshtext"
    zalytyi.write_bytes(zalyto[0])
    assert bundle.read_manifest(zalytyi).as_json() == zaiavleno
    assert zaiavleno["decode"]["pages"] == 3


def test_geom_inshoho_tekstu_ne_zalyvaietsia(space: Path, tmp_path: Path) -> None:
    from _share import manifest_for

    from nyshporka.share import upload

    run = make_run(_root(space), "spr-8433", geometry=True)
    text = tmp_path / "p.nyshtext"
    m = manifest_for([bundle.voice_of(run)])
    m.decode["content_sha256"] = "a" * 64
    bundle.write(text, m, [run])
    m.decode["content_sha256"] = "b" * 64
    bundle.write(bundle.geom_path(text), m, [run], patterns=bundle.PACKED_GEOM)
    assert not upload._geom_fresh(text, bundle.geom_path(text))


# ── Число кадрів при пакуванні ────────────────────────────────────────────────

def test_bez_chysla_kadriv_paket_ne_zbyraietsia(space: Path, monkeypatch: Any) -> None:
    """🔴 Ворота таке пускають із попередженням; той, хто пакує зараз, — ні.

    Отримувач пакета без числа кадрів не відрізнить прочитану справу від
    уривка (звіт користувача 29.09.2026). Відмова — на пакуванні, а не у
    воротах: ними судить і пул, а старі клієнти мусять заливати далі.
    """
    PUB = _bez_kadriv(space, monkeypatch)

    with pytest.raises(PUB.PublishError, match="--frames-unknown"):
        PUB.pack("DAZHO/1/2149", geometry=False)

    proba = PUB.pack("DAZHO/1/2149", geometry=False, dry_run=True)
    assert "--frames N" in proba["pack_refusals"][0]
    assert proba["gates"]["passed"] is True, "ворота не міняються"


def test_nevidome_chyslo_kadriv_nazvane_vholos(space: Path, monkeypatch: Any) -> None:
    PUB = _bez_kadriv(space, monkeypatch)

    got = PUB.pack("DAZHO/1/2149", geometry=False,
                   extra={"frames_unknown": "скани знищено, опису немає"})

    assert "pack_refusals" not in got
    assert got["manifest"]["extra"]["frames_unknown"] == "скани знищено, опису немає"
    assert Path(got["path"]).is_file()


def test_nazvane_chyslo_kadriv_znimaie_vidmovu(space: Path, monkeypatch: Any) -> None:
    from nyshporka.share import card as K

    PUB = _bez_kadriv(space, monkeypatch)
    got = PUB.pack("DAZHO/1/2149", geometry=False, partial_why="лише Пряжів",
                   card_fields=K.normalize(frames=310))

    assert "pack_refusals" not in got and Path(got["path"]).is_file()


# 04.10.2026: у теці справи лежав розділ однієї церкви (85 кадрів), а прогін ішов
# по всій книзі (282 сторінки) — у пул поїхало «85 кадрів» і покриття 330 %.

def _chastyna_kadriv(space: Path, monkeypatch: Any, na_dysku: int) -> Any:
    from nyshporka.share import align

    PUB = _bez_kadriv(space, monkeypatch)
    teka = space / "kadry-chastyny"
    teka.mkdir()
    for i in range(1, na_dysku + 1):
        (teka / f"{i:04d}.jpg").write_bytes(b"\xff\xd8")
    monkeypatch.setattr(align, "case_dir_for", lambda key: teka)
    return PUB


def test_kadriv_menshe_za_prochytane_ne_znamennyk(space: Path, monkeypatch: Any) -> None:
    PUB = _chastyna_kadriv(space, monkeypatch, na_dysku=2)

    proba = PUB.pack("DAZHO/1/2149", geometry=False, dry_run=True)

    fr = proba["manifest"]["frames"]
    assert fr["total"] == 0, "2 кадри при 4 сторінках — не знаменник"
    assert fr["listed"] == 2, "прив'язка тексту до наявних кадрів лишається"
    vidmova = proba["pack_refusals"][0]
    assert "лише 2 кадрів" in vidmova and "не менше 4" in vidmova
    with pytest.raises(PUB.PublishError, match="тека тримає частину справи"):
        PUB.pack("DAZHO/1/2149", geometry=False)


def test_chastyna_kadriv_i_chyslo_v_pasporti(space: Path, monkeypatch: Any) -> None:
    """Кадри в R2, у теці — забутий один: знаменник дає паспорт (28.10.2026, ф.196)."""
    import json

    PUB = _chastyna_kadriv(space, monkeypatch, na_dysku=1)
    (space / "kadry-chastyny" / "_source.json").write_text(
        json.dumps({"frames_got": 9, "frames_remote": True}), encoding="utf-8")

    proba = PUB.pack("DAZHO/1/2149", geometry=False, dry_run=True)

    fr = proba["manifest"]["frames"]
    assert fr["total"] == 9 and fr["listed"] == 1
    assert "pack_refusals" not in proba


# 29.10.2026: частина плівки після `cases split` має знаменником власні кадри, і
# шматок справи з кількох плівок FS ішов як повна справа (127-1012-2556: 72 кадри
# з 1354 арк.).

def _chastyna_plivky(space: Path, monkeypatch: Any, pasport: dict[str, Any]) -> Any:
    import json

    from nyshporka.share import align

    PUB = _chastyna_kadriv(space, monkeypatch, na_dysku=1)
    teka = space / "kadry-chastyny"
    (teka / "_source.json").write_text(json.dumps({"frames_got": 9, **pasport},
                                                  ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(align, "case_home_for", lambda key, opys="": teka)
    return PUB


def test_nepovna_v_pasporti_ne_pakuietsia_bez_partial(space: Path, monkeypatch: Any) -> None:
    PUB = _chastyna_plivky(space, monkeypatch, {"incomplete": {"why": "решта на плівці 004497909"}})

    proba = PUB.pack("DAZHO/1/2149", geometry=False, dry_run=True)
    assert any("004497909" in r and "--partial" in r for r in proba["pack_refusals"])
    with pytest.raises(PUB.PublishError, match="неповною"):
        PUB.pack("DAZHO/1/2149", geometry=False)

    got = PUB.pack("DAZHO/1/2149", geometry=False, partial_why="кадри 1–9 з плівки 004498062")
    assert "pack_refusals" not in got and Path(got["path"]).is_file()


@pytest.mark.parametrize("key, shifra, vidmova", [
    ("DAOO/37/3/502_2", "ДАОО 37-3-502_2", True),
    ("DAOO/37/3/487", "ДАОО 37-3-487_2", True),     # ключ теки плівки, шифра — частина
    ("DAOO/37/3/502", "ДАОО 37-3-502", False),
    ("DAHMO/227/5dop/291", "ДАХмО 227-5доп-291", False)])
def test_nomer_z_khvostom_chastyny_fs(key: str, shifra: str, vidmova: bool,
                                      monkeypatch: Any) -> None:
    """«д. 502-2» каталогу FamilySearch лягав у ключ справою `502_2`, і в
    Супрягу пішла друга частина справи як окрема справа (29.10.2026)."""
    from nyshporka.share import align
    from nyshporka.share import publish as PUB

    monkeypatch.setattr(align, "case_home_for", lambda key, opys="": None)
    monkeypatch.setattr(PUB.opys, "registry_row", lambda shifra: None)
    why = PUB.chastyna_spravy(key, shifra, 400)
    assert bool(why) is vidmova
    if vidmova:
        assert "cases join" in why and "--partial" in why


@pytest.mark.parametrize("arkushiv, vidmova", [("40", True), ("10", False), ("", False)])
def test_kadriv_menshe_za_arkushi_opysu_tse_chastyna(
        space: Path, monkeypatch: Any, arkushiv: str, vidmova: bool) -> None:
    PUB = _chastyna_plivky(space, monkeypatch, {})
    monkeypatch.setattr(PUB.opys, "registry_row", lambda shifra: {"folios": arkushiv})

    proba = PUB.pack("DAZHO/1/2149", geometry=False, dry_run=True)

    assert proba["manifest"]["frames"]["total"] == 9
    got = [r for r in proba.get("pack_refusals") or [] if "арк." in r]
    assert bool(got) is vidmova
    if vidmova:
        assert "9 кадрів" in got[0] and "40 арк." in got[0]


def test_znamennyk_spravy_bere_plivku_z_pasporta(space: Path, monkeypatch: Any) -> None:
    """Перелік «Віддати» і пакування — одне число: плівка з паспорта, не три кадри теки."""
    import json

    from nyshporka.share import align

    PUB = _chastyna_kadriv(space, monkeypatch, na_dysku=1)
    teka = space / "kadry-chastyny"
    (teka / "_source.json").write_text(json.dumps({"frames_got": 9}), encoding="utf-8")
    monkeypatch.setattr(align, "case_home_for", lambda key, opys="": teka)

    got = PUB.znamennyk_spravy("DAZHO/1/2149")
    assert got["total"] == 9 and got["source"] == "паспорт теки"


@pytest.mark.parametrize("nazvano, vidmova", [(310, False), (3, True)])
def test_nazvane_chyslo_menshe_za_prochytane_tezh_ne_beretsia(
        space: Path, monkeypatch: Any, nazvano: int, vidmova: bool) -> None:
    from nyshporka.share import card as K

    PUB = _chastyna_kadriv(space, monkeypatch, na_dysku=2)
    proba = PUB.pack("DAZHO/1/2149", geometry=False, dry_run=True,
                     card_fields=K.normalize(frames=nazvano))

    assert ("pack_refusals" in proba) is vidmova
    assert proba["manifest"]["frames"]["total"] == (0 if vidmova else nazvano)


def test_operatsiia_pakuvannia_nese_prychynu(space: Path, monkeypatch: Any) -> None:
    from nyshporka import ops as O

    _bez_kadriv(space, monkeypatch)
    vidmova = O.call("share.pack", {"case": "DAZHO/1/2149", "geometry": False})
    assert not vidmova.ok and "--frames" in str(vidmova.error)

    proba = O.call("share.pack", {"case": "DAZHO/1/2149", "geometry": False,
                                  "dry_run": True})
    assert any(w.code == "pack_refusal" for w in proba.warnings)

    ok = O.call("share.pack", {"case": "DAZHO/1/2149", "geometry": False,
                               "frames_unknown": "PDF без числа сторінок"})
    assert ok.ok, ok.error


# ── Одне число кадрів на картку, пакування й перелік неподіленого ─────────────

def test_kartka_pokazuie_chyslo_kadriv_odrazu(space: Path, monkeypatch: Any) -> None:
    """🔴 Про брак числа людина дізнається на картці, а не на відмові пакування."""
    from nyshporka import ops as O

    _bez_kadriv(space, monkeypatch)
    bez = O.call("share.card", {"case": "DAZHO/1/2149", "title": "Сповідні розписи"})
    assert bez.ok and bez.data["frames"]["total"] == 0
    assert any(w.code == "frames_unknown" for w in bez.warnings)

    z = O.call("share.card", {"case": "DAZHO/1/2149", "frames": 310})
    assert (z.data["frames"]["total"], z.data["frames"]["source"]) == (310, "картка")
    assert not any(w.code == "frames_unknown" for w in z.warnings)
    # Пул мусить відрізнити слово людини від лічби теки: лише воно знімає «Прогін частковий».
    from nyshporka.share import publish as PUB

    pak = PUB.pack("DAZHO/1/2149", geometry=False, partial_why="проба")
    frames = pak["manifest"]["frames"]
    assert (frames["total"], frames["total_src"]) == (310, "card")


def test_kartka_bere_chyslo_z_biblioteky(space: Path, monkeypatch: Any) -> None:
    """Число, яке пакування знайде саме, картка показує з назвою джерела."""
    from nyshporka import ops as O

    _bez_kadriv(space, monkeypatch, library=249)
    got = O.call("share.card", {"case": "DAZHO/1/2149"})
    assert (got.data["frames"]["total"], got.data["frames"]["source"]) == (249, "бібліотека")
    assert not got.warnings
    from nyshporka.share import publish as PUB

    pak = PUB.pack("DAZHO/1/2149", geometry=False, partial_why="проба")
    assert "total_src" not in pak["manifest"]["frames"]


def test_prychyna_z_kartky_diie_na_kozhne_pakuvannia(space: Path, monkeypatch: Any) -> None:
    """🔴 Названа один раз на картці — діє й на пакування пачкою, і на автовіддачу.

    Інакше `suggest --all` і автовіддача, які прапорця `--frames-unknown` не
    мають, відмовляли б по справі, про яку людина вже все сказала.
    """
    from nyshporka import ops as O
    from nyshporka.share import card as K

    PUB = _bez_kadriv(space, monkeypatch)
    got = O.call("share.card", {"case": "DAZHO/1/2149",
                                "frames_unknown": "скани знищено,  опису немає"})
    assert not any(w.code == "frames_unknown" for w in got.warnings)
    assert K.get("DAZHO/1/2149")["frames_unknown"] == "скани знищено, опису немає"

    pak = PUB.pack("DAZHO/1/2149", geometry=False)
    assert pak["manifest"]["extra"]["frames_unknown"] == "скани знищено, опису немає"

    O.call("share.card", {"case": "DAZHO/1/2149", "frames_unknown": ""})
    with pytest.raises(PUB.PublishError, match="--frames"):
        PUB.pack("DAZHO/1/2149", geometry=False)


def test_nazvane_chyslo_znimaie_prychynu_nevidomoho(space: Path, monkeypatch: Any) -> None:
    """Число цілої справи скасовує «кадрів не знаємо»: разом вони суперечать, і пул через
    стару причину лишав би примітку «Прогін частковий» (відгук 67)."""
    from nyshporka import ops as O
    from nyshporka.share import bundle
    from nyshporka.share import card as K

    _bez_kadriv(space, monkeypatch)
    O.call("share.card", {"case": "DAZHO/1/2149", "title": "Сповідні розписи",
                          "frames_unknown": "опису немає"})
    O.call("share.card", {"case": "DAZHO/1/2149", "frames": 310})
    assert not K.get("DAZHO/1/2149").get("frames_unknown")
    # Картка, збережена до 0.68.1, несе обидва поля: число сильніше.
    K.set_fields("DAZHO/1/2149", {"frames": 310, "frames_unknown": "опису немає"})

    env = O.call("share.pack", {"case": "DAZHO/1/2149", "geometry": False, "partial": "проба"})
    assert env.ok, env.error
    m = bundle.read_manifest(Path(env.data["path"]))
    assert (m.frames["total"], m.frames["total_src"]) == (310, "card")
    assert not m.extra.get("frames_unknown")


def test_prychyna_z_pakuvannia_zapamiatovuietsia(space: Path, monkeypatch: Any) -> None:
    from nyshporka import ops as O
    from nyshporka.share import card as K

    _bez_kadriv(space, monkeypatch)
    ok = O.call("share.pack", {"case": "DAZHO/1/2149", "geometry": False,
                               "frames_unknown": "PDF без числа сторінок"})
    assert ok.ok, ok.error
    assert K.get("DAZHO/1/2149")["frames_unknown"] == "PDF без числа сторінок"
    assert O.call("share.pack", {"case": "DAZHO/1/2149", "geometry": False}).ok


@pytest.mark.parametrize("rik_u_teksti, lyshaietsia", [(1851, True), (1833, False)])
def test_roky_fs_lyshe_z_pidtverdzhenniam_tekstom(
        space: Path, monkeypatch: Any, rik_u_teksti: int, lyshaietsia: bool) -> None:
    """Рік каталогу FS — роки справи, лише коли його повторює сам текст (28.10.2026)."""
    PUB = _chastyna_kadriv(space, monkeypatch, na_dysku=4)
    (space / "kadry-chastyny" / "_source.json").write_text(json.dumps(
        {"dgs": "118894554", "year_from": 1851, "year_to": 1851}), encoding="utf-8")
    run = _root(space) / "spr-2149"
    for i, f in enumerate(sorted(run.glob("*.txt"))):
        f.write_text(f"Метрична книга {rik_u_teksti} року, запис {i}\n", encoding="utf-8")

    proba = PUB.pack("DAZHO/1/2149", geometry=False, dry_run=True)

    case = proba["manifest"]["case"]
    assert (case.get("years") == [1851, 1851]) is lyshaietsia
    assert case["details"]["years_check"]["text_mode"] == rik_u_teksti


def test_roky_fs_pidtverdzhennia_pravyla() -> None:
    from collections import Counter

    assert opys.fs_roky_pidtverdzheno([1845, 1845], Counter({1845: 10, 1844: 3}))
    assert not opys.fs_roky_pidtverdzheno([1851, 1851], Counter({1833: 4, 1851: 2}))
    # «1800–1917» — межі серії каталогу, а не справа
    assert not opys.fs_roky_pidtverdzheno([1800, 1917], Counter({1802: 85}))
    # двох згадок замало, щоб текст щось підтверджував
    assert not opys.fs_roky_pidtverdzheno([1857, 1857], Counter({1857: 2}))
    assert opys.roky_z_fs({"dgs": "1"}) and not opys.roky_z_fs({"dgs": "1", "years_src": "опис"})


def test_karta_bez_kataloga_ne_zupyniaie_pakuvannia(space: Path, monkeypatch: Any) -> None:
    """Паку поселень немає — пакування йде, а людина бачить, що карту не перевірено."""
    from nyshporka import karta
    from nyshporka import ops as O

    _bez_kadriv(space, monkeypatch)
    monkeypatch.setattr(karta, "dovidnyk", lambda *a, **kw: None)
    env = O.call("share.pack", {"case": "DAZHO/1/2149", "dry_run": True,
                                "frames_unknown": "тест"})
    assert env.ok
    assert "karta_bez_kataloga" in [w.as_dict()["code"] for w in env.warnings]


@pytest.mark.parametrize("info, kod, slovo", [
    ({"tochky": [{"qid": "Q1", "nazva": "Таужне", "oblast": "Кіровоградська область",
                  "sposib": "latynka", "pevnist": "vysoka", "dzherelo": "x"}], "chomu": []},
     "karta", "Таужне"),
    ({"tochky": [], "chomu": [{"dzherelo": "с. Капітанка", "chomu": "dvoznachno",
                               "kandydaty": ["Капітанка (Голованівський район)",
                                             "Капітанка (Врадіївська громада)"]}]},
     "karta_bez_tochky", "Голованівський"),
])
def test_karta_u_probi_pakuvannia(space: Path, monkeypatch: Any, info: dict[str, Any],
                                  kod: str, slovo: str) -> None:
    from nyshporka import karta
    from nyshporka import ops as O

    _bez_kadriv(space, monkeypatch)
    monkeypatch.setattr(karta, "dlia_spravy", lambda *a, **kw: info)
    env = O.call("share.pack", {"case": "DAZHO/1/2149", "dry_run": True,
                                "frames_unknown": "тест"})
    w = {x.as_dict()["code"]: x.as_dict()["text"] for x in env.warnings}
    assert kod in w and slovo in w[kod]
    assert env.data["manifest"]["case"]["details"]["karta"] == info
