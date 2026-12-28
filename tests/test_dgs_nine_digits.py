"""DGS FamilySearch має бути 9-значним (із нулями попереду)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from nyshporka.cases import register as REG
from nyshporka.share import gates as G
from nyshporka.share.bundle import Manifest


def _manifest(refs: list[dict[str, str]]) -> Manifest:
    return Manifest(
        case={"shifra": "ДАСО R-7720-5-145", "repo": "DASO", "fond": "R-7720",
              "opys": "5", "spr": "145", "title": "Книга народжень"},
        refs=refs,
        frames={"total": 43, "listed": 43},
        decode={"pages": 43, "lines": 100, "chars": 2000, "blank_pages": 0,
                "voices": [{"run": "r", "engine": "parseq", "model": "pysar", "pages": 43, "lines": 100, "chars": 2000}]},
        license={"text": "CC-BY-NC-SA-4.0"},
    )


def test_register_rejects_short_dgs_with_padding_hint(tmp_path: Path) -> None:
    d = tmp_path / "case"
    d.mkdir()
    with pytest.raises(REG.RegisterError, match=r"007816443"):
        REG.describe(d, shifra="ДАСО R-7720-5-102", dgs="7816443")


def test_register_rejects_overlong_dgs(tmp_path: Path) -> None:
    d = tmp_path / "case"
    d.mkdir()
    with pytest.raises(REG.RegisterError, match=r"9-значний DGS"):
        REG.describe(d, shifra="ДАСО R-7720-5-102", dgs="1234567890")


def test_register_accepts_nine_digit_dgs_and_erase(tmp_path: Path) -> None:
    d = tmp_path / "case"
    d.mkdir()
    REG.describe(d, shifra="ДАСО R-7720-5-102", dgs="007816443")
    meta = json.loads((d / "_source.json").read_text(encoding="utf-8"))
    assert meta["dgs"] == "007816443"
    REG.describe(d, dgs="-")
    meta = json.loads((d / "_source.json").read_text(encoding="utf-8"))
    assert "dgs" not in meta


def test_gates_warns_on_short_dgs_without_blocking() -> None:
    v_bad = G.check(_manifest([{"source": "fs", "ref": "dgs:7812965"}]))
    assert v_bad.passed
    codes = dict(v_bad.warnings)
    assert "short_dgs" in codes and "007812965" in codes["short_dgs"]

    v_ok = G.check(_manifest([{"source": "fs", "ref": "dgs:007812965"}]))
    assert v_ok.passed
    assert "short_dgs" not in dict(v_ok.warnings)
