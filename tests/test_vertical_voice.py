"""↕ Голос письма боком: `<прогін>-vert` — ще прохід по сторінці, повернутій на 90°.

На бланках, де частину граф заповнено знизу вгору, сегментація рівної сторінки таких рядків не
дає зовсім: свідки, батьки померлого й дати до пошуку не потрапляли.
"""
from __future__ import annotations

import dataclasses
import json
import subprocess
import sys
import types
from pathlib import Path

import pytest
from PIL import Image

from nyshporka.htr import layout as HL
from nyshporka.htr import runner as R


def _res(*rows: tuple[str, list[int] | None], orient: int = 270) -> dict:
    return {"orient": orient, "lines": [t for t, _ in rows], "boxes": [b for _, b in rows],
            "polys": [[[b[0], b[1]], [b[2], b[3]], [b[0], b[3]]] if b else None for _, b in rows],
            "size": [900, 600]}


LINE = [10, 10, 310, 40]


def test_scraps_go_and_boxes_stay_with_their_lines() -> None:
    """🔴 Рядок, рамка й полігон — тими самими індексами: зсув тут був би тихим."""
    got = R.vertical_lines(_res(
        ("m", [0, 0, 300, 20]),                   # замало літер
        ("Vasile Popescu", LINE),
        ("Vârsta", [5, 5, 50, 50]),               # квадратний уламок
        ("1934", [0, 0, 300, 20]),                # самі цифри
        ("без рамки", None),
        ("Maria Ionescu", [20, 60, 420, 90])))
    assert got["lines"] == ["Vasile Popescu", "Maria Ionescu"]
    assert got["boxes"] == [LINE, [20, 60, 420, 90]]
    assert [p[0] for p in got["polys"]] == [[10, 10], [20, 60]]


def test_lines_without_boxes_are_a_failure_not_a_pass() -> None:
    with pytest.raises(RuntimeError, match="рамок 0"):
        R.vertical_lines({"orient": 270, "lines": ["Vasile Popescu"], "boxes": None})
    assert R.vertical_lines({"orient": 270, "lines": [], "boxes": None})["lines"] == []


@pytest.mark.parametrize(("base", "want"), [(0, 270), (90, 0), (180, 90), (270, 180)])
def test_the_turn_counts_from_the_page_angle(base: int, want: int) -> None:
    assert R.vertical_orient(base) == want


def test_a_page_is_written_failed_and_read_again(tmp_path: Path) -> None:
    v = tmp_path / "out-vert"
    v.mkdir()
    assert R.write_vert_page(v, "0001", _res(("Vasile Popescu", LINE))) == 1
    geo = HL.load_geometry(v, "0001") or {}
    assert geo["boxes"] == [LINE] and geo["orient"] == 270 and geo["size"] == [900, 600]
    # письма боком немає: текст порожній, рамок попереднього читання не лишилось
    assert R.write_vert_page(v, "0001", _res()) == 0
    assert (v / "0001.txt").read_text(encoding="utf-8") == "" and not HL.has_geometry(v, "0001")
    assert R.vert_page_done(v, "0001")
    # збій: повнота прогону не рветься, але готовою сторінка не є
    R.write_vert_failed(v, "0001", "RuntimeError: тест")
    assert not R.vert_page_done(v, "0001")
    out = tmp_path / "out"
    out.mkdir()
    (out / "0001.txt").write_text("текст\n", encoding="utf-8")
    assert R.missing_pages([tmp_path / "0001.jpg"], out, (v,)) == []
    R.write_vert_page(v, "0001", _res(("Vasile Popescu", LINE)))
    assert R.vert_page_done(v, "0001") and not (v / "0001.vertfail").exists()


def test_the_meta_carries_the_real_angle_and_the_failure(tmp_path: Path) -> None:
    out, v = tmp_path / "out", tmp_path / "out-vert"
    out.mkdir()
    v.mkdir()
    base = {"version": 1, "model": "skryba.safetensors", "case_key": "ТЕСТ/1/1/1",
            "script": "latin", "done": True, "failed": ["x"], "stages_total": {"ocr": 1},
            "pages": {"0001.jpg": {"orient": 0}, "0002.jpg": {"orient": 90},
                      "0003.jpg": {"orient": 0}}}
    (out / "_htr_meta.json").write_text(json.dumps(base), encoding="utf-8")
    R.write_vert_page(v, "0001", _res(("Vasile Popescu", LINE)))
    R.write_vert_page(v, "0002", _res(orient=0))
    R.write_vert_failed(v, "0003", "RuntimeError: тест")
    m = R.finish_vert(v, out, names={f"000{n}": f"000{n}.jpg" for n in (1, 2, 3)}, base=base)
    assert m == json.loads((v / "_htr_meta.json").read_text(encoding="utf-8"))
    assert {k: p["orient"] for k, p in m["pages"].items()} == {
        "0001.jpg": 270, "0002.jpg": 0, "0003.jpg": 270}
    assert m["model"] == "skryba.safetensors+vert" and m["voice"] == "vert"
    assert m["vertical_of"] == "out" and m["case_key"] == "ТЕСТ/1/1/1"
    assert m["failed"] == ["0003.jpg"] and "stages_total" not in m


# ── цілий прохід раннера, розпізнавання підмінене ────────────────────────────
class _Seg:
    """Сегментатор-заглушка: у цих тестах сторінку «читає» підмінений `process_page`."""

    def __init__(self, *a, **k) -> None:
        self.dir = None
        self.hits = self.misses = self.written = 0
        self.merged_lines = self.merged_pages = 0
        self.page_cap = 0
        self._model = None

    def ready(self, *a, **k) -> bool:
        return False


@pytest.fixture
def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """`run(*прапорці)` → (код, кути викликів за сторінкою, тека виходу)."""
    # torch у цьому проході потрібен лише сказати «карти немає»: ваг ніхто не вантажить
    torch = types.ModuleType("torch")
    torch.__version__ = "2.0"                                         # type: ignore[attr-defined]
    torch.cuda = types.SimpleNamespace(is_available=lambda: False)    # type: ignore[attr-defined]
    torch.backends = types.SimpleNamespace(mps=None)                  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "torch", torch)
    case, out = tmp_path / "case", tmp_path / "out"
    case.mkdir()
    for n in (1, 2):
        Image.new("RGB", (60, 40), "white").save(case / f"000{n}.jpg")
    model = tmp_path / "skryba_x.safetensors"
    model.write_bytes(b"0")
    calls: list[tuple[str, int, object]] = []
    broken: set[str] = set()

    def fake_page(src, seg, rec, device, *a, **k):
        orient = a[8]
        calls.append((src.stem, orient, rec))
        if orient == 270:
            if src.stem in broken:
                raise RuntimeError("тест")
            return {**_res(("Vasile Popescu", LINE), ("m", [0, 0, 5, 5])), "conf": 0.9,
                    "side": {"other": ["чуже"]}, "chars": 15, "detector": "forced270", "retried": False, "guarded": False}
        return {**_res(("рядок сторінки", LINE), orient=0), "conf": 0.9, "chars": 14,
                "detector": "forced0", "retried": False, "guarded": False,
                "side": {"other": ["другий голос"]}, "side_lost": {}}

    # патчі рушія не ставляться: кеш каже, що вони вже стоять (як на другій справі черги)
    whole = R._main_case
    monkeypatch.setattr(R, "_main_case", lambda a, cache=None: whole(a, {"patched": True}))
    seg = types.ModuleType("kraken.kraken")
    seg.SEGMENTATION_DEFAULT_MODEL = "blla"                           # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "kraken", types.ModuleType("kraken"))
    monkeypatch.setitem(sys.modules, "kraken.kraken", seg)
    monkeypatch.setattr(R, "install_stage_timers", lambda *a, **k: None)
    monkeypatch.setattr(R, "install_vram_stages", lambda *a, **k: None)
    monkeypatch.setattr(R, "Segmenter", _Seg)
    monkeypatch.setattr(R, "detect_engine", lambda p: "ppocr")
    monkeypatch.setattr(R, "load_pp", lambda p, *a, **k: (Path(p).stem, None, 1000))
    monkeypatch.setattr(R, "process_page", fake_page)

    def go(*flags: str) -> tuple[int, list, Path]:
        calls.clear()
        monkeypatch.setattr("sys.argv", ["runner.py", "--case-dir", str(case), "--out-dir",
                                         str(out), "--model", str(model), "--script", "latin",
                                         "--device", "cpu", "--no-seg-cache", "--allow-any-kraken", *flags])
        return R.main(), [(s, o) for s, o, _ in calls], out

    go.recs = lambda: {o: r for _, o, r in calls}   # type: ignore[attr-defined]
    go.broken = broken          # type: ignore[attr-defined]
    return go


def _files(d: Path) -> dict[str, bytes]:
    return {f.name: f.read_bytes() for f in sorted(d.iterdir())
            if f.is_file() and f.name.startswith("000")}


def test_without_the_flag_nothing_changes(run) -> None:
    rc, calls, out = run()
    assert rc == 0 and calls == [("0001", 0), ("0002", 0)]
    assert not out.with_name("out-vert").exists()


def test_the_flag_adds_a_voice_and_keeps_the_page(run) -> None:
    rc, calls, out = run("--vertical")
    assert rc == 0
    assert calls == [("0001", 0), ("0001", 270), ("0002", 0), ("0002", 270)]
    assert (out / "0001.txt").read_text(encoding="utf-8") == "рядок сторінки\n"
    v = out.with_name("out-vert")
    assert (v / "0001.txt").read_text(encoding="utf-8") == "Vasile Popescu\n"
    m = json.loads((v / "_htr_meta.json").read_text(encoding="utf-8"))
    assert m["done"] == 2 and m["pages"]["0002.jpg"]["orient"] == 270


def test_a_read_case_gets_only_the_voice(run) -> None:
    """Справу вже прочитано: сторінок не перечитує, повтор не робить нічого."""
    _, _, out = run()
    before = _files(out)
    rc, calls, _ = run("--vertical")
    assert rc == 0 and calls == [("0001", 270), ("0002", 270)]
    assert _files(out) == before
    assert run("--vertical")[1] == []


def test_a_failed_page_does_not_stop_the_case_and_is_retried(run) -> None:
    run.broken.add("0001")
    rc, _, out = run("--vertical")
    v = out.with_name("out-vert")
    assert rc == 0 and (v / "0002.txt").read_text(encoding="utf-8")
    assert json.loads((v / "_htr_meta.json").read_text(encoding="utf-8"))["failed"] == ["0001.jpg"]
    run.broken.clear()
    rc, calls, _ = run("--vertical")
    assert rc == 0 and calls == [("0001", 270)]
    assert json.loads((v / "_htr_meta.json").read_text(encoding="utf-8"))["failed"] == []


def test_other_voices_of_the_page_are_untouched(run, tmp_path: Path) -> None:
    """Боком читає лише основна модель: решта голосів сторінки лишається, якою була."""
    other = tmp_path / "other.safetensors"
    other.write_bytes(b"0")
    rc, calls, out = run("--vertical", "--models", str(other))
    assert rc == 0 and len(calls) == 4
    assert [t for t, _, _ in run.recs()[0][1]] == ["other"]
    assert run.recs()[270] == run.recs()[0][0] == ("skryba_x", None, 1000)
    side = out.with_name("out-other")
    assert (side / "0001.txt").read_text(encoding="utf-8") == "другий голос\n"
    assert not out.with_name("out-vert-other").exists()


def test_the_queue_row_decides_for_its_case(run, tmp_path: Path) -> None:
    """Черга бокса — один процес на всі справи: рішення справи їде її рядком."""
    q = tmp_path / "q" / "queue.jsonl"
    q.parent.mkdir()
    row = {"case_dir": str(tmp_path / "case"), "index": 1}
    q.write_text("\n".join(json.dumps(r) for r in (
        {**row, "out_dir": str(tmp_path / "a"), "vertical": True},
        {**row, "out_dir": str(tmp_path / "b"), "index": 2}, {"end": True})) + "\n",
        encoding="utf-8")
    run("--queue", str(q))
    assert (tmp_path / "a-vert" / "0001.txt").exists()
    assert (tmp_path / "b" / "0001.txt").exists() and not (tmp_path / "b-vert").exists()


def test_ready_lines_have_no_vertical_pass(run) -> None:
    _, calls, out = run("--vertical", "--whole-line")
    assert calls and not any(o == 270 for _, o in calls) and not out.with_name("out-vert").exists()


def test_context_does_not_pair_lines_of_another_cut() -> None:
    """Рядок N голосу з власною нарізкою — інше місце сторінки, а не друге читання рядка N."""
    from nyshporka.search import textops as T

    rows = [{"name": n, "engine_ids": ["skryba"]} for n in ("спр-1", "спр-1-vert", "спр-1-cells")]
    rows.append({"name": "спр-1-diak_v16", "engine_ids": ["diak"]})
    labels = dict(T._voices_of(rows))
    assert labels == {"спр-1": "skryba", "спр-1-vert": "skryba·vert",
                      "спр-1-cells": "skryba·cells", "спр-1-diak_v16": "diak"}
    # реєстр віддав голос першим — основою сторінки він однаково не стає, поки не названий
    back = [rows[1], rows[0]]
    assert [r for r, _ in T._voices_of(back)] == ["спр-1", "спр-1-vert"]
    assert [r for r, _ in T._voices_of(back, named=True)] == ["спр-1-vert", "спр-1"]
    voices = [{"run": r} for r in labels]
    assert [v["run"] for v in T._same_cut(voices)] == ["спр-1", "спр-1-diak_v16"]
    assert [v["run"] for v in T._same_cut(voices[2:])] == ["спр-1-vert"]


# ── план і команда ───────────────────────────────────────────────────────────
def test_the_runner_command_carries_the_flag(tmp_path: Path) -> None:
    from nyshporka.htr.run import Plan

    p = Plan(case_dir=tmp_path, out_dir=tmp_path / "out", model=tmp_path / "m.pt",
             script="latin", frames=1, python=tmp_path / "py", runner=tmp_path / "r.py")
    assert "--vertical" not in p.command() and p.as_dict()["vertical"] is False
    q = dataclasses.replace(p, vertical=True)
    assert "--vertical" in q.command() and q.as_dict()["vertical"] is True


def test_a_neighbour_reading_the_voice_holds_the_page(tmp_path: Path) -> None:
    out, v = tmp_path / "out", tmp_path / "out-vert"
    v.mkdir()
    (out / R.CLAIMS_DIR).mkdir(parents=True)
    (out / "0001.txt").write_text("текст", encoding="utf-8")
    frame = tmp_path / "0001.jpg"
    neighbour = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"],
                                 stdin=subprocess.PIPE)
    try:
        assert R.claimable_missing([frame], out, (v,)) == ["0001.jpg"]
        (out / R.CLAIMS_DIR / "0001.vert.claim").write_text(f"{neighbour.pid} 1/2 x\n",
                                                           encoding="utf-8")
        assert R.claimable_missing([frame], out, (v,)) == []
    finally:
        neighbour.communicate()


def test_the_voice_hides_no_page_of_another_reader() -> None:
    """Родина голосу своя, як у клітинок: сторінок основного читання він не заступає."""
    from nyshporka.cases import owners as O

    assert O.families_of("skryba_pp_v7.safetensors+vert") == {"vert"}
    assert not O.families_of("skryba_pp_v7.safetensors") & {"vert"}
