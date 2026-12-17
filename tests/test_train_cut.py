"""Нарізка кропів із прогону: полігон-фолбек, мета, автовідбір, голоси."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from nyshporka.core import workspace as W
from nyshporka.train import cut as C
from nyshporka.train import sets as S
from nyshporka.train import voices as V

PAGE_W, PAGE_H = 400, 300


def _page_image(dark_rows: list[tuple[int, int]]) -> Image.Image:
    im = Image.new("RGB", (PAGE_W, PAGE_H), "white")
    d = ImageDraw.Draw(im)
    for y0, y1 in dark_rows:
        d.rectangle((20, y0, PAGE_W - 20, y1), fill="black")
    return im


def _make_run(htr: Path, name: str, pages: dict[str, list[str]], *, geometry: bool = True,
              model: str = "pysar_cyr_v17.pt", chars_of: dict[str, int] | None = None) -> None:
    d = htr / name
    d.mkdir(parents=True)
    meta_pages = {}
    for pg, lines in pages.items():
        (d / f"{pg}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        boxes = [[20, 10 + i * 40, PAGE_W - 20, 40 + i * 40] for i in range(len(lines))]
        polys = [[[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]] for b in boxes]
        if geometry:
            (d / f"{pg}.lines.json").write_text(
                json.dumps({"size": [PAGE_W, PAGE_H], "boxes": boxes, "polys": polys}),
                encoding="utf-8")
        meta_pages[pg] = {"orient": 0, "lines": len(lines),
                          "chars": (chars_of or {}).get(pg, sum(len(x) for x in lines))}
    (d / "_htr_meta.json").write_text(json.dumps(
        {"pages": meta_pages, "model": model, "script": "cyrillic", "case_key": "T/1-2-3",
         "case_dir": ""}), encoding="utf-8")


@pytest.fixture
def space(tmp_path: Path) -> W.Workspace:
    (tmp_path / W.MARKER).write_text('[workspace]\nschema = 1\nname = "t"\npreset = "lab"\n',
                                     encoding="utf-8")
    ws = W.Workspace(root=tmp_path, name="t", origin="test", preset="lab")
    W.use(ws)
    htr = ws.htr_reports
    _make_run(htr, "r1", {"0001": ["а", "б", "в"], "0002": ["г", "д"]})
    _make_run(htr, "r1-diak", {"0001": ["А", "Б", "В"], "0002": ["Г", "Д"]},
              geometry=False, model="diak_cyr_v4.mlmodel")
    _make_run(htr, "r-bad", {"0001": ["x", "y"], "0002": ["z", "w"]}, geometry=False)
    yield ws
    W.reset()


def _images(run: str, page: str) -> Image.Image:
    n = 3 if page == "0001" else 2
    return _page_image([(10 + i * 40, 40 + i * 40) for i in range(n)])


def test_poly_cut_writes_one_crop_per_line_and_meta(space: W.Workspace) -> None:
    rep = C.make_set("r1", "demo", pages=["0001", "0002"], title="проба",
                     prefer_engine=False, ws=space, image_of=_images)
    assert rep.n_lines == 5 and not any(p.error for p in rep.pages)
    reg = S.registry(space)
    spec = reg.load("demo")
    assert spec.source_run == "r1" and spec.case == "T/1-2-3"
    assert [d.id for d in spec.drafts] == ["pysar_cyr_v17"]
    assert reg.crop_pages(spec) == {"0001": 3, "0002": 2}
    meta = reg.cut_meta(spec)
    assert meta["version"] == 3 and meta["pages"]["0001"]["crop_source"] == "poly"
    assert len(meta["pages"]["0001"]["boxes"]) == 3
    with Image.open(reg.crop_path(spec, "0001", 1)) as im:
        assert im.size == (PAGE_W - 40, 30)
        # полігон — маска: усередині рядок чорний, тобто кроп узято з того місця
        assert im.getpixel((im.width // 2, im.height // 2)) == (0, 0, 0)
    assert any("полігоном" in w for w in rep.warnings)


def test_recut_appends_pages_and_refuses_another_run(space: W.Workspace) -> None:
    C.make_set("r1", "demo", pages=["0001"], prefer_engine=False, ws=space, image_of=_images)
    C.make_set("r1", "demo", pages=["0002"], prefer_engine=False, ws=space, image_of=_images)
    reg = S.registry(space)
    assert set(reg.cut_meta(reg.load("demo"))["pages"]) == {"0001", "0002"}
    with pytest.raises(C.CutError, match="інший прогін"):
        C.make_set("r-bad", "demo", pages=["0001"], prefer_engine=False, ws=space,
                   image_of=_images)


def test_lift_is_refused_without_engine_and_never_cut_by_polygon(
        space: W.Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    """Запас угору — лише з кешу сегментації: `_lift_lines` раннера піднімає межу над
    базовою лінією, а полігон прогону її не має — кроп вийшов би не тим, що на читанні."""
    with pytest.raises(C.CutError, match="без --no-engine"):
        C.make_set("r1", "demo", pages=["0001"], prefer_engine=False, lift=0.15, ws=space,
                   image_of=_images)
    monkeypatch.setattr(C, "_engine_python", lambda: None)
    rep = C.make_set("r1", "demo", pages=["0001"], lift=0.15, ws=space, image_of=_images)
    assert rep.n_lines == 0 and "кешу сегментації" in rep.pages[0].error
    reg = S.registry(space)
    assert not any(reg.crops_of(reg.load("demo")).rglob("*.png"))


def _fake_guest_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, seen: dict,
                    ok: bool = True) -> None:
    def fake_guest(py, image, orient, seg_files, lines_json, out, enhanced="", lift=0.0):
        seen["lift"] = lift
        seen["seg"] = list(seg_files)
        if not ok:
            return {"ok": False, "why": "рамок 40 проти 39 у прогоні"}
        out.mkdir(parents=True, exist_ok=True)
        for i in range(3):
            Image.new("RGB", (50, 20), "white").save(out / f"line_{i:03d}.png")
        return {"ok": True, "n": 3, "size": [PAGE_W, PAGE_H]}

    monkeypatch.setattr(C, "_engine_python", lambda: tmp_path / "python.exe")
    monkeypatch.setattr(C, "_source_path", lambda run, key, w: tmp_path / "x.jpg")
    monkeypatch.setattr(C, "_guest_cut", fake_guest)


def _set_run_meta(space: W.Workspace, run: str, **fields) -> None:
    f = space.htr_reports / run / "_htr_meta.json"
    m = json.loads(f.read_text(encoding="utf-8"))
    m.update(fields)
    f.write_text(json.dumps(m), encoding="utf-8")


def test_guest_cuts_with_lift_and_page_records_it(
        space: W.Workspace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen: dict = {}
    _fake_guest_env(monkeypatch, tmp_path, seen)
    monkeypatch.setattr(C, "_seg_candidates", lambda d, stem, o: [tmp_path / "s.seg.json.gz"])
    rep = C.make_set("r1", "demo", pages=["0001"], lift=0.15, ws=space, image_of=_images)
    assert seen["lift"] == 0.15 and rep.n_lines == 3
    reg = S.registry(space)
    page = reg.cut_meta(reg.load("demo"))["pages"]["0001"]
    assert page["crop_source"] == "seg_cache" and page["lift"] == 0.15


def test_cloud_seg_cache_in_run_folder_goes_first(
        space: W.Workspace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Забір хмари кладе кеш сегментації під теку прогону — з нього прогін і читав."""
    seen: dict = {}
    _fake_guest_env(monkeypatch, tmp_path, seen)
    cache = space.htr_reports / "r1" / C.RUN_SEG_CACHE
    cache.mkdir(parents=True)
    (cache / "0001.o0.c400.seg.json.gz").write_bytes(b"")
    (cache / "0002.o0.c400.seg.json.gz").write_bytes(b"")   # чужа сторінка — не кандидат
    C.make_set("r1", "demo", pages=["0001"], ws=space, image_of=_images)
    assert [f.name for f in seen["seg"]] == ["0001.o0.c400.seg.json.gz"]


def test_default_lift_is_the_one_the_run_read_with(
        space: W.Workspace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen: dict = {}
    _fake_guest_env(monkeypatch, tmp_path, seen)
    monkeypatch.setattr(C, "_seg_candidates", lambda d, stem, o: [tmp_path / "s.seg.json.gz"])
    _set_run_meta(space, "r1", pp_line_lift=0.1)
    C.make_set("r1", "demo", pages=["0001"], ws=space, image_of=_images)
    reg = S.registry(space)
    assert seen["lift"] == 0.1
    assert reg.cut_meta(reg.load("demo"))["pages"]["0001"]["lift"] == 0.1


def test_run_lift_not_reproduced_falls_back_to_polygon_loudly(
        space: W.Workspace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Запас прогону — не наказ: кеш не підійшов, то полігон без запасу, як до правила, але вголос."""
    seen: dict = {}
    _fake_guest_env(monkeypatch, tmp_path, seen, ok=False)
    monkeypatch.setattr(C, "_seg_candidates", lambda d, stem, o: [tmp_path / "s.seg.json.gz"])
    _set_run_meta(space, "r1", pp_line_lift=0.1)
    rep = C.make_set("r1", "demo", pages=["0001"], ws=space, image_of=_images)
    pg = rep.pages[0]
    assert not pg.error and pg.source == "poly" and pg.lift == 0.0
    assert "запас прогону 10% не відтворено" in pg.note
    assert any("без запасу 10%" in w for w in rep.warnings)


def test_run_lift_is_the_meta_field_or_nothing() -> None:
    assert C.run_lift({"pp_line_lift": 0.15, "model": "skryba_pp_v5.safetensors"}) == 0.15
    assert C.run_lift({"pp_line_lift": None, "model": "regent_v7.safetensors"}) == 0.0
    # прогін до поля: запас не вгадується — хмара могла читати Регента без нього
    assert C.run_lift({"model": "regent_v7.safetensors", "started": "2026-12-01T10:00:00"}) == 0.0
    assert C.run_lift({}) == 0.0


def test_regent_run_without_the_field_is_cut_flat_and_warned(space: W.Workspace) -> None:
    _set_run_meta(space, "r1", model="regent_v7.safetensors+skryba_pp_v4")
    rep = C.make_set("r1", "demo", pages=["0001"], prefer_engine=False, ws=space,
                     image_of=_images)
    assert rep.pages[0].lift == 0.0
    assert any("до поля pp_line_lift" in w for w in rep.warnings)
    _set_run_meta(space, "r1", pp_line_lift=None)
    rep = C.make_set("r1", "demo2", pages=["0001"], prefer_engine=False, ws=space,
                     image_of=_images)
    assert not any("до поля pp_line_lift" in w for w in rep.warnings)


def test_recut_refuses_another_lift(
        space: W.Workspace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen: dict = {}
    _fake_guest_env(monkeypatch, tmp_path, seen)
    monkeypatch.setattr(C, "_seg_candidates", lambda d, stem, o: [tmp_path / "s.seg.json.gz"])
    C.make_set("r1", "demo", pages=["0001"], ws=space, image_of=_images)
    with pytest.raises(C.CutError, match="одну геометрію"):
        C.make_set("r1", "demo", pages=["0002"], lift=0.15, ws=space, image_of=_images)
    reg = S.registry(space)
    assert reg.cut_meta(reg.load("demo"))["pages"]["0001"]["lift"] == 0.0


def test_polygon_pages_do_not_pin_the_lift(
        space: W.Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    """Полігон запасу не має взагалі — дорізати з кешу й запасом поруч з ним можна."""
    C.make_set("r1", "demo", pages=["0001"], prefer_engine=False, ws=space, image_of=_images)
    monkeypatch.setattr(C, "_engine_python", lambda: None)
    rep = C.make_set("r1", "demo", pages=["0002"], lift=0.15, ws=space, image_of=_images)
    assert "кешу сегментації" in rep.pages[0].error


def test_guest_command_carries_lift_only_when_set(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen: dict = {}

    class _Done:
        stdout = '{"ok": false, "why": "x"}'
        stderr = ""
        returncode = 3

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        return _Done()

    monkeypatch.setattr(C.subprocess, "run", fake_run)
    C._guest_cut(Path("py"), Path("i.jpg"), 0, [Path("s.gz")], Path("l.json"), tmp_path,
                 lift=0.15)
    assert seen["cmd"][seen["cmd"].index("--lift") + 1] == "0.15"
    C._guest_cut(Path("py"), Path("i.jpg"), 0, [Path("s.gz")], Path("l.json"), tmp_path)
    assert "--lift" not in seen["cmd"]


def _guest_module():
    import importlib.util

    f = Path(C.__file__).resolve().parent / "guest" / "cut_runner.py"
    spec = importlib.util.spec_from_file_location("cut_runner_t", f)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_guest_matches_run_boxes_with_empty_reads_dropped() -> None:
    """Раннер викидає рядок, прочитаний порожнім, разом із рамкою (ф.259 кадр 0237:
    46 кропів, 44 рамки) — гість бере кропи лише цих рамок, у тому самому порядку."""
    m = _guest_module()
    have = [[0, i * 10, 50, i * 10 + 8] for i in range(6)]
    assert m._match_boxes(have, have) == list(range(6))
    assert m._match_boxes(have, [have[0], have[2], have[5]]) == [0, 2, 5]
    assert m._match_boxes(have, [have[2], have[0]]) is None          # інший порядок
    assert m._match_boxes(have, [[0, 1, 50, 9]]) is None              # чужа рамка
    assert m._match_boxes(have, []) is None
    assert m._match_boxes(have[:2], have) is None


def test_recut_refuses_runless_set_with_crops(space: W.Workspace) -> None:
    """Перенесений набір (без прогону, кропи вже є) не дорізається з прогону:
    записаний прогін перемкнув би зображення наявних сторінок на чужі."""
    reg = S.registry(space)
    spec = S.SetSpec(name="legacy")
    reg.save(spec)
    (reg.crops_of(spec) / "0001").mkdir(parents=True)
    _page_image([]).save(reg.crops_of(spec) / "0001" / "line_000.png")
    with pytest.raises(C.CutError, match="не з прогону"):
        C.make_set("r1", "legacy", pages=["0001"], prefer_engine=False, ws=space,
                   image_of=_images)
    assert reg.load("legacy").source_run == ""


def test_missing_geometry_and_unknown_pages_are_named(space: W.Workspace) -> None:
    with pytest.raises(C.CutError, match="не має сторінок"):
        C.make_set("r1", "x", pages=["0009"], prefer_engine=False, ws=space, image_of=_images)
    rep = C.make_set("r-bad", "nogeo", pages=["0001"], prefer_engine=False, ws=space,
                     image_of=_images)
    assert rep.n_lines == 0 and "рамок" in rep.pages[0].error
    with pytest.raises(C.CutError):
        C.make_set("r1", "y", prefer_engine=False, ws=space, image_of=_images)


def test_size_mismatch_refuses_to_cut(space: W.Workspace) -> None:
    def small(run: str, page: str) -> Image.Image:
        return Image.new("RGB", (100, 100), "white")

    rep = C.make_set("r1", "sz", pages=["0001"], prefer_engine=False, ws=space, image_of=small)
    assert rep.pages[0].error and "не збігається" in rep.pages[0].error


def test_frame_in_another_scale_is_cut_in_run_coordinates(space: W.Workspace) -> None:
    """Рушій читав кадр, зведений до робочої висоти; на диску — оригінал ×2.

    Кроп мусить вийти з того самого місця й у розмірі рамки прогону: чорна
    смуга рядка всередині, а не біле поле поруч.
    """
    def big(run: str, page: str) -> Image.Image:
        return _images(run, page).resize((PAGE_W * 2, PAGE_H * 2), Image.Resampling.NEAREST)

    rep = C.make_set("r1", "x2", pages=["0001"], prefer_engine=False, ws=space, image_of=big)
    assert not rep.pages[0].error and rep.n_lines == 3
    reg = S.registry(space)
    spec = reg.load("x2")
    with Image.open(reg.crop_path(spec, "0001", 2)) as im:
        assert im.size == (PAGE_W - 40, 30)
        assert im.getpixel((im.width // 2, im.height // 2)) == (0, 0, 0)
    got = C.page_image("r1", reg.cut_meta(spec)["pages"]["0001"], "0001", big)
    assert got.size == (PAGE_W, PAGE_H)


def test_to_run_size_keeps_a_frame_of_other_proportions() -> None:
    im = Image.new("RGB", (PAGE_W * 2, PAGE_H * 2 + 40))
    assert C.to_run_size(im, [PAGE_W, PAGE_H]) is im
    assert C.to_run_size(im, None) is im
    assert C.to_run_size(Image.new("RGB", (PAGE_W * 3, PAGE_H * 3)),
                         [PAGE_W, PAGE_H]).size == (PAGE_W, PAGE_H)


def test_pick_pages_prefers_dense_body_and_skips_the_head() -> None:
    pages = {f"{i:04d}": {"lines": 40, "chars": 100 + i * 10} for i in range(1, 41)}
    pages["0003"] = {"lines": 5, "chars": 30}          # титулка — не кандидат
    meta = {"pages": pages}
    got = C.pick_pages(meta, 3)
    assert len(got) == 3 and "0003" not in got
    assert all(int(p) > C.SKIP_FIRST for p in got)
    assert C.pick_pages({"pages": {"0001": {"lines": 3, "chars": 9}}}, 2) == []


def test_voice_from_run_is_taken_only_when_aligned(space: W.Workspace) -> None:
    C.make_set("r1", "demo", pages=["0001", "0002"], prefer_engine=False, ws=space,
               image_of=_images)
    rep = V.add_from_run("demo", "r1-diak", ws=space)
    assert rep.voice == "diak" and rep.pages == 2 and rep.lines == 5
    reg = S.registry(space)
    spec = reg.load("demo")
    assert [d.id for d in spec.voices()] == ["pysar_cyr_v17", "diak"]
    assert reg.draft_lines(spec, spec.voices()[1], "0001") == ["А", "Б", "В"]
    with pytest.raises(V.VoiceError, match="не вирівняний"):
        V.add_from_run("demo", "r-bad", ws=space)
    with pytest.raises(V.VoiceError, match="зарезервоване"):
        V.add_from_run("demo", "r1-diak", voice_id="merge", ws=space)


def test_ops_cut_and_voices_round_trip(space: W.Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka import ops as O
    from nyshporka.htr import view as VW

    monkeypatch.setattr(VW, "_page_image", _images)
    env = O.call("train.cut", {"run": "r1", "name": "demo", "pages": "0001,0002",
                               "no_engine": True})
    assert env.ok and env.data["lines"] == 5
    assert any(n.op == "train.voices" for n in env.next)
    env = O.call("train.voices", {"name": "demo", "from_run": "r1-diak"})
    assert env.ok and env.data["voices"] == ["pysar_cyr_v17", "diak"]
    assert any(n.op == "train.export" for n in env.next)
    assert not O.call("train.voices", {"name": "demo"}).ok
    env = O.call("train.sets", {"name": "demo"})
    assert env.data["sets"][0]["n_crops"] == 5
    # явний запас доходить до нарізки: полігоном його не ріжуть
    assert not O.call("train.cut", {"run": "r1", "name": "demo2", "pages": "0001",
                                    "no_engine": True, "lift": 0.15}).ok


def test_cli_cut_passes_lift_only_when_given(monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    from nyshporka import ops as O
    from nyshporka.core.envelope import fail
    from nyshporka.train import cli as TC

    seen: list[dict] = []

    def fake_call(op, params):
        seen.append(dict(params))
        return fail("стоп")

    monkeypatch.setattr(O, "call", fake_call)
    CliRunner().invoke(TC.app, ["cut", "r1", "--name", "x", "--lift", "0.15", "--json"])
    CliRunner().invoke(TC.app, ["cut", "r1", "--name", "x", "--json"])
    assert [s["lift"] for s in seen] == [0.15, None]


# ── зображення сторінки набору без прогону ──────────────────────────────────
def test_page_image_runless_opens_src_clockwise(tmp_path: Path) -> None:
    """Набір, нарізаний з кадрів поза прогоном: кадр із `src`, кут за годинниковою.

    Стара нарізка крутила кадр ПРОТИ годинникової (`Image.ROTATE_90` для 90);
    у меті лабораторії той самий поворот записується як 270 за годинниковою.
    Рамки лежать у координатах повернутого кадру, тож збіг мусить бути
    побайтовий, а не «приблизно той самий розмір».
    """
    im = _page_image([(10, 40)])
    ImageDraw.Draw(im).rectangle((0, 0, 30, 30), fill=(255, 0, 0))
    src = tmp_path / "0001.png"
    im.save(src)
    got = C.page_image("", {"src": str(src), "orient": 270}, "0001",
                       lambda *_: pytest.fail("без прогону image_of не кличеться"))
    want = Image.open(src).convert("RGB").transpose(Image.Transpose.ROTATE_90)
    assert got.size == want.size == (PAGE_H, PAGE_W)
    assert got.tobytes() == want.tobytes()


def test_page_image_prefers_run_and_falls_back_to_image_of(tmp_path: Path) -> None:
    src = tmp_path / "0001.png"
    _page_image([]).save(src)
    calls: list[tuple[str, str]] = []

    def image_of(run: str, key: str) -> Image.Image:
        calls.append((run, key))
        return Image.new("RGB", (5, 5))

    C.page_image("r1", {"src": str(src), "key": "0001.JPG"}, "0001", image_of)
    C.page_image("", {"key": "0002.JPG"}, "0002", image_of)            # src немає
    C.page_image("", {"src": str(tmp_path / "nope.png")}, "0003", image_of)
    assert calls == [("r1", "0001.JPG"), ("", "0002.JPG"), ("", "0003")]


def test_voice_name_of_added_voice_run() -> None:
    from nyshporka.train import cut as C

    assert C.model_voice("pysar_cyr_v21.pt+skryba_pp_v3") == "skryba_pp_v3"
    assert C.model_voice("pysar_cyr_v21.pt") == "pysar_cyr_v21"
    assert C.model_voice("") == ""
