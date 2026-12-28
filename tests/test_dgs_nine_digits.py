"""DGS FamilySearch має бути 9-значним (із нулями попереду)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from nyshporka.cases import register as REG
from nyshporka.share import gates as G
from nyshporka.share import segment as SG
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


def test_share_part_checks_dgs_the_same_way(tmp_path: Path) -> None:
    d = tmp_path / "case"
    d.mkdir()
    REG.describe(d, shifra="ДАСО R-7720-5-102")
    with pytest.raises(SG.PartError, match=r"007816443"):
        SG.declare(d, dgs="7816443")
    side = json.loads((d / "_source.json").read_text(encoding="utf-8"))
    assert SG.PASSPORT_FIELD not in side, "відмова нічого не записала"
    SG.declare(d, dgs="007816443")
    # Записаний раніше короткий номер не заважає правити інші поля.
    side = json.loads((d / "_source.json").read_text(encoding="utf-8"))
    side[SG.PASSPORT_FIELD]["dgs"] = "2361072"
    (d / "_source.json").write_text(json.dumps(side, ensure_ascii=False), encoding="utf-8")
    SG.declare(d, folios="1-5")


@pytest.mark.parametrize(("dgs", "porada"), [("007816443", "--dgs 007816443"),
                                             ("2361072", "--film 2361072")])
def test_take_never_advises_a_dgs_that_would_be_refused(
        monkeypatch: pytest.MonkeyPatch, dgs: str, porada: str) -> None:
    from typer.testing import CliRunner

    from nyshporka.cases import cli
    from nyshporka.cases import take as T

    monkeypatch.setattr(T, "plan", lambda key, commons_file="": {
        "repo": "ANRM", "fond": "134", "opys": "2", "spr": "100", "conflict": "",
        "channel": "", "why": "", "mirror": "", "film": dgs, "dgs": dgs})
    out = " ".join(CliRunner().invoke(cli.app, ["take", "ANRM/134/2/100"]).output.split())
    assert porada in out
