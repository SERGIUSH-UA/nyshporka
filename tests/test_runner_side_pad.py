"""↔ Боковий запас кропів PP (`--pp-side-pad`) і напрямок справа наліво: Меламед.

Модель училась на кропах, продовжених убік, і в порядку письма справа наліво. Обидві
речі вмикає ім'я ваг, а не людина: без них вона читає інші смужки, ніж ті, на яких
натренована, і помітити це можна лише оком.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pytest

from nyshporka.htr import runner as R

TEXT = Path(R.__file__).read_text(encoding="utf-8")


@dataclass
class _Line:
    boundary: list
    baseline: list = field(default_factory=list)


@dataclass
class _Seg:
    lines: list


def _box(ln):
    xs, ys = [p[0] for p in ln.boundary], [p[1] for p in ln.boundary]
    return min(xs), min(ys), max(xs), max(ys)


def _row(x0: int, x1: int, y0: int = 100, y1: int = 140) -> _Line:
    return _Line([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], [(x0, y1 - 10), (x1, y1 - 10)])


def test_both_ends_grow_by_half_the_median_height():
    pytest.importorskip("shapely")
    seg = _Seg([_row(200, 500)])
    out = R._pad_lines(seg, 0.5, (1000, 400)).lines[0]
    assert _box(out) == (180, 100, 520, 140)          # 40 px заввишки → по 20 px з боків
    assert out.baseline[0] == (180, 130) and out.baseline[-1] == (520, 130)
    assert _box(seg.lines[0]) == (200, 100, 500, 140)  # вихідна сегментація не змінюється


def test_growth_stops_at_the_neighbour_of_the_same_height_and_at_the_page_edge():
    pytest.importorskip("shapely")
    seg = _Seg([_row(10, 300), _row(308, 600), _row(100, 900, 200, 240)])
    a, b, _ = R._pad_lines(seg, 0.5, (1000, 400)).lines
    assert _box(a) == (0, 100, 308, 140)
    assert _box(b)[0] == 300


def test_vertical_line_and_zero_pad_stay_as_they_were():
    pytest.importorskip("shapely")
    side = _Line([(50, 100), (80, 100), (80, 300), (50, 300)], [(65, 300), (65, 100)])
    seg = _Seg([side, _row(200, 500)])
    assert R._pad_lines(seg, 0.5, (1000, 400)).lines[0] is side
    assert R._pad_lines(seg, 0.0, (1000, 400)) is seg


def test_the_model_turns_the_pad_and_direction_on():
    assert R.pp_side_pad("T:/m/melamed_v1.safetensors") == 0.5
    assert R.pp_side_pad("Melamed_v2_e03.safetensors") == 0.5
    assert R.pp_side_pad("melamed_v1.safetensors", 0.0) == 0.0      # сказане явно сильніше
    assert R.pp_bidi("T:/m/melamed_v1.safetensors") == "R"
    for name in ("regent_v7.safetensors", "skryba_pp_v7.safetensors", "diak_cyr_v18.safetensors",
                 "pysar_cyr_v32.pt"):
        assert R.pp_side_pad(name) == 0.0 and R.pp_bidi(name) == ""


def test_runner_refuses_voices_that_would_read_foreign_crops():
    no = R.side_pad_voices_refusal
    assert no("pysar_cyr_v32.pt", ["diak_cyr_v18.safetensors"], 0.0) == ""
    assert no("melamed_v1.safetensors", [], 0.5) == ""
    assert "без --models" in no("melamed_v1.safetensors", ["skryba_pp_v7.safetensors"], 0.5)
    assert "--model melamed_v1" in no("pysar_cyr_v32.pt", ["m/melamed_v1.safetensors"], 0.0)


def test_pad_and_direction_are_in_run_meta_and_survive_shards_and_resume():
    assert '"pp_side_pad": PP_SIDE_PAD[0] or None' in TEXT
    assert '"pp_side_pad", "pp_bidi", "pp_raw_crops", "pp_min_width",' in TEXT                      # білий список шапки шардів
    i = TEXT.index("# 🔢 Дочитування прогону")
    near = TEXT[i:i + 3200]
    assert 'was_pad = float(resumed.get("pp_side_pad") or 0.0)' in near
    assert "PP_SIDE_PAD[0] = was_pad" in near


def test_geometry_in_the_output_stays_the_segmentation_one():
    """Рамки у виході — вихідні: за ними потім звіряють нарізку і ріжуть кроп для ока."""
    body = TEXT[TEXT.index("def _line_crops("):TEXT.index("#: 🔴 Поріг якоря 82")]
    assert body.count("crops.append(_side(w, cln) if w and pad > 0 else") == 2
    assert body.count("_add(ln, w[1] if w else None)") == 2


def test_script_is_hebrew():
    assert R.model_script("melamed_v1.safetensors", "ppocr") == "hebrew"


def test_plan_side_refuses_before_a_machine_is_hired(tmp_path, monkeypatch):
    from nyshporka.htr import run as RUN

    mel, reg = tmp_path / "melamed_v1.safetensors", tmp_path / "regent_v7.safetensors"
    mel.write_bytes(b"x")
    reg.write_bytes(b"x")
    monkeypatch.setattr(RUN, "model_dirs", lambda: [tmp_path])
    with pytest.raises(RUN.ReadError, match="голосом поруч не"):
        RUN.resolve_voices(["melamed_v1.safetensors"], main=reg)
    with pytest.raises(RUN.ReadError, match="голосів поруч не тримає"):
        RUN.resolve_voices(["regent_v7.safetensors"], main=mel)
    assert RUN.resolve_voices([], main=mel) == ()
    assert RUN.resolve_model("melamed_v1.safetensors") == (mel.resolve(), "hebrew")


def test_hebrew_hint_without_a_model_is_refused_not_guessed(tmp_path, monkeypatch):
    """Доти невідома підказка мовчки ставала здогадом, і читала кирилична пара."""
    src = Path(__import__("nyshporka.htr.run", fromlist=["x"]).__file__).read_text(encoding="utf-8")
    body = src[src.index("def plan("):]
    assert body.index('== "hebrew"') < body.index("guess = guess_script_full(case, script)")


def test_training_cut_refuses_a_run_read_with_side_pad(monkeypatch):
    from nyshporka.train import cut as C

    monkeypatch.setattr(C, "workspace", lambda: None)
    monkeypatch.setattr(C, "run_meta", lambda run, w: {"pp_side_pad": 0.5})
    with pytest.raises(C.CutError, match=r"боковим запасом 0\.5"):
        C.make_set("r1", "s1", pick=1)


def test_crops_are_raw_while_segmentation_is_enhanced(monkeypatch, tmp_path):
    """Посилений кадр іде в сегментацію (і в ключ кешу), сирий — у кропи; іншим моделям — як було."""
    from PIL import Image

    page = tmp_path / "0001.png"
    Image.new("RGB", (400, 300), (200, 200, 200)).save(page)
    seen: dict = {}

    class Seg:
        def segment(self, im, stem="", orient=0, enhanced=""):
            seen["seg"] = (im.getpixel((5, 5))[0], enhanced)
            return object()

    def crops(im, seg, lift=0.0, pad=0.0):
        seen["crop"] = im.getpixel((5, 5))[0]
        crops.boxes, crops.polys = [], []
        return []

    monkeypatch.setattr(R, "_line_crops", crops)
    monkeypatch.setattr(R, "enhance_image", lambda im, mode: Image.new("RGB", im.size, (9, 9, 9)))
    monkeypatch.setattr(R, "pp_read_crops", lambda rec, c: [])
    for raw, want in ((True, 200), (False, 9)):
        monkeypatch.setattr(R, "PP_RAW_CROPS", [raw])
        R.process_page(page, Seg(), ("net", None, 0), "cpu", 0.0, 0, engine="ppocr",
                       force_orient=0, enhance="clahesmooth")
        assert seen == {"seg": (9, "clahesmooth"), "crop": want}
    assert R.pp_raw_crops("melamed_v1.safetensors") and not R.pp_raw_crops("regent_v7.safetensors")


def test_min_width_is_by_model_and_counts_in_the_memory_budget():
    """Ширина входу — та, що в трені; пачка мусить рахувати пам'ять за нею, а не за рядком."""
    from PIL import Image

    assert R.pp_min_width("melamed_v1.safetensors") == 1600
    assert R.pp_min_width("melamed_v1.safetensors", 0) == 0
    assert R.pp_min_width("diak_cyr_v18.safetensors") == 0
    crops = [Image.new("RGB", (200, 96)) for _ in range(12)]
    order = list(range(12))
    assert [len(g) for g in R._pp_groups(crops, order, 96, 16000)] == [12]
    assert [len(g) for g in R._pp_groups(crops, order, 96, 16000, 1600)] == [10, 2]


def test_min_width_pads_the_network_input_and_keeps_line_length():
    torch = pytest.importorskip("torch")
    from nyshporka.htr.patches import pp_bucket

    seen = []

    class Net(torch.nn.Module):
        def forward(self, x, seq_lens=None):
            seen.append((tuple(x.shape), seq_lens.tolist() if seq_lens is not None else None))
            return x, seq_lens

    net = pp_bucket.enable_min_width(Net(), 1600)
    net(torch.zeros(2, 3, 96, 300), torch.tensor([300, 120]))
    net(torch.zeros(1, 3, 96, 300))
    net(torch.zeros(1, 3, 96, 2000), torch.tensor([2000]))
    assert seen == [((2, 3, 96, 1600), [300, 120]), ((1, 3, 96, 1600), [300]),
                    ((1, 3, 96, 2000), [2000])]
