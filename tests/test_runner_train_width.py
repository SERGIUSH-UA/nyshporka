"""Поле трену PP-моделей: читання рахує стільки ж порожнього праворуч, скільки бачив трен.

Трен kraken доповнює кожен рядок до 2560 px, а блоки SE усереднюють ознаки разом із порожнім. До 23.12.2026
раннер поля не мав, і вузькі графи читались найгірше.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from nyshporka.htr import runner as R

TEXT = Path(R.__file__).read_text(encoding="utf-8")


def test_on_by_default_for_every_pp_model():
    assert R.PP_TRAIN_WIDTH == [2560]
    assert 'ap.add_argument("--pp-train-width", type=int, default=PP_TRAIN_WIDTH[0],' in TEXT
    assert "min_width" not in TEXT.replace('resumed.get("pp_min_width")', "").replace("`pp_min_width`", "")


def test_the_tail_counts_in_the_memory_budget():
    crops = [Image.new("RGB", (200, 96)) for _ in range(12)]
    order = list(range(12))
    assert [len(g) for g in R._pp_groups(crops, order, 96, 2000)] == [10, 2]
    assert [len(g) for g in R._pp_groups(crops, order, 96, 2000, 2560)] == [6, 6]          # 200 + 128 на рядок
    wide = [Image.new("RGB", (2600, 96)) for _ in range(4)]
    assert [len(g) for g in R._pp_groups(wide, [0, 1, 2, 3], 96, 5200, 2560)] == [2, 2]    # ширшим за трен хвоста нема


def test_tail_constant_is_the_patch_one():
    src = (Path(R.__file__).parent / "patches" / "pp_pole.py").read_text(encoding="utf-8")
    assert f"\nTAIL = {R.PP_POLE_TAIL}\n" in src


def test_run_keeps_the_width_it_was_started_with():
    """Половина книги без поля, половина з полем — дві різні читанки під одним прогоном."""
    near = TEXT[TEXT.index("# 🔢 Дочитування прогону"):][:4200]
    assert 'was_w = int(resumed.get("pp_train_width") or resumed.get("pp_min_width") or 0)' in near
    assert "PP_TRAIN_WIDTH[0] = was_w" in near and 'meta["pp_train_width"] = was_w or None' in near
    assert '"pp_raw_crops", "pp_train_width",' in TEXT                                     # шапка шардів
    assert TEXT.count('"pp_train_width": PP_TRAIN_WIDTH[0] or None,') == 2                 # прогін і побічні голоси


def test_the_batch_ceiling_is_in_the_run_meta():
    """Без нього два прогони, читані різними пачками, не відрізнити (ішью #60)."""
    assert TEXT.count('"pp_batch": max(1, int(args.pp_batch)),') == 2                      # прогін і побічні голоси
    assert '"pp_bucket", "pp_batch",' in TEXT                                              # шапка шардів


def test_the_width_is_reset_for_every_case_of_a_queue():
    head = TEXT[TEXT.index("# 🔢 Правило — на кожну справу з її аргументів"):TEXT.index("# 🔢 Дочитування прогону")]
    assert 'PP_TRAIN_WIDTH[0] = max(0, int(getattr(args, "pp_train_width", PP_TRAIN_WIDTH[0]) or 0))' in head


def test_reading_tells_the_loaded_model_the_width_of_this_case(monkeypatch):
    pytest.importorskip("torch")
    pytest.importorskip("kraken")

    class Net:
        input = (1, 3, 96, 0)
        nn = type("N", (), {"_nysh_pole": {"width": -1}})()

        def predict(self, im, segmentation):
            seen.append(self.nn._nysh_pole["width"])
            return [type("P", (), {"prediction": "а", "confidences": [1.0]})() for _ in segmentation.lines]

    seen: list = []
    cfg = type("C", (), {"batch_size": 1})()
    for w in (2560, 0):
        monkeypatch.setattr(R, "PP_TRAIN_WIDTH", [w])
        R.pp_read_crops((Net(), cfg, 1e9), [Image.new("RGB", (200, 96))])
    assert seen == [2560, 0]


@pytest.mark.parametrize("step", [32, 64])
@pytest.mark.parametrize("size", ["tiny", "small", "medium"])
def test_short_tail_equals_the_real_field(size, step):
    """Головне: середнє з коротким хвостом — те саме число, що зі справжнім полем 2560 px."""
    torch = pytest.importorskip("torch")
    bb = pytest.importorskip("kraken.lib.ppocr.backbone")
    import sys

    sys.path.insert(0, str(Path(R.__file__).parent / "patches"))
    import pp_pole

    torch.manual_seed(1)

    class Rec(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.backbone = bb.PPLCNetV4(size).eval()

        def forward(self, x, seq_lens=None):
            return self.backbone(x), seq_lens

    rec = Rec()
    with torch.no_grad():
        for m in rec.modules():
            if isinstance(m, torch.nn.BatchNorm2d):
                m.weight.fill_(1.0)                               # свіжа мережа обнуляє залишкові гілки: сусід далеко не діяв би
                m.running_mean.normal_(0, 0.3)
                m.bias.normal_(0, 0.3)
        x = torch.rand(2, 3, 96, 104) * 2 - 1
        x[1, :, :, 60:] = 0
        n = 104 // 8
        plain = rec(x)[0][..., :n]
        real = rec(torch.nn.functional.pad(x, (0, 2560 - 104)))[0][..., :n]
        pp_pole.enable_train_width(rec, step)
        assert torch.equal(rec(x)[0][..., :n], plain)             # ширини не задано — читає, як було
        rec._nysh_pole["width"] = 2560
        got, lens = rec(x)
        assert lens.tolist() == [104, 104]
        assert got.shape[-1] <= (104 + 128 + step) // 8
        off = lambda y: float((y - real).abs().max() / real.abs().max())  # noqa: E731
        assert off(got[..., :n]) < 1e-4
        assert off(plain) > 1e-2
        wide = torch.rand(1, 3, 96, 2600)
        assert rec(wide)[0].shape[-1] == 2600 // 8                # ширшому за трен нічого не додається


@pytest.mark.parametrize("size", ["tiny", "small", "medium"])
def test_the_middle_of_the_tail_does_not_see_the_line(size):
    """Довжина хвоста — з будови мережі: на яку відстань сусід ще впливає до останнього SE.

    На випадкових вагах закороткий хвіст дає похибку 1e-6, на навчених — 38 % помилок замість 17 %, тож
    перевіряється відстань, а не числа.
    """
    torch = pytest.importorskip("torch")
    bb = pytest.importorskip("kraken.lib.ppocr.backbone")
    torch.manual_seed(1)
    net = bb.PPLCNetV4(size).eval().double()
    seen: list = []
    for m in net.modules():
        if isinstance(m, bb.SELayer):
            m.forward = lambda x: (seen.append(x), x)[1]           # без усереднення: лишається тільки вплив згорток
        elif isinstance(m, torch.nn.BatchNorm2d):
            m.weight.data.fill_(1.0)
    x = torch.randn(1, 3, 96, 512, dtype=torch.float64)
    y = x.clone()
    y[..., 256:] += 1.0
    with torch.no_grad():
        net(x)
        net(y)
    half = len(seen) // 2
    step = 512 // seen[-1].shape[-1]
    reach = 0
    for a, b in zip(seen[:half], seen[half:], strict=True):
        changed = (a != b).any(dim=2).any(dim=1)[0].nonzero()
        reach = max(reach, 256 - int(changed.min()) * step)
    assert 0 < reach <= R.PP_POLE_TAIL // 2, reach
    if size == "medium":                                          # бойові моделі: коротший хвіст уже не годиться
        assert reach > 48
