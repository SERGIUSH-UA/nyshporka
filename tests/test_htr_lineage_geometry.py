"""Звірка має бачити обидва види зсувів із PR #54 навіть за однакового тексту."""
from __future__ import annotations

import gzip
import json

import pytest

from nyshporka.htr.patches import kraken_lineage_verify as verify


@pytest.mark.parametrize(("frame", "cpu_x", "rocm_x", "path", "box_diff"), [
    ("p015", 1259, 1256, "seg/lines[0]/baseline[0][0]", 1),
    ("p120", 250, 257, "seg/regions/text[0]/boundary[0][0]", 0),
])
def test_geometry_shift_with_matching_text(tmp_path, frame, cpu_x, rocm_x, path, box_diff):
    # Зменшені приклади перевіряють звіт верифікатора. Реальні кадри потрібні
    # окремо для перевірки пристрою.
    for side, x in (("a", cpu_x), ("b", rocm_x)):
        cache = tmp_path / side / "seg"
        cache.mkdir(parents=True)
        run = tmp_path / side / "run"
        run.mkdir()
        line_x = x if box_diff else 100
        region_x = 200 if box_diff else x
        seg = {"lines": [{"baseline": [[line_x, 10]]}],
               "regions": {"text": [{"boundary": [[region_x, 0]]}]}}
        with gzip.open(cache / f"{frame}.seg.json.gz", "wt", encoding="utf-8") as fh:
            json.dump({"seg": seg}, fh)
        (run / f"{frame}.lines.json").write_text(json.dumps(seg["lines"]), encoding="utf-8")
        (run / f"{frame}.txt").write_text("рядок\n", encoding="utf-8")

    rc = verify.main(["--compare-only", "--py-a", "a", "--py-b", "b",
                      "--model", "model", "--frames", str(tmp_path), "--out", str(tmp_path)])
    report = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert rc == 1
    assert report["seg"]["diff"] == 1
    assert report["seg"]["diffs"][0]["why"] == f"{path}: {cpu_x} ≠ {rocm_x}"
    assert report["lines"]["diff"] == box_diff
    assert report["text"]["main"]["same"] == 1
