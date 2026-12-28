"""`share pack` називає голос, який не їде, бо його взято із Супряги (ДАСО 1191-4)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from _cherha import drop_space, make_space

from nyshporka.share import publish as P

CHUZHYI = "op4-spr-42-daso_007816937.s.x-007816937-00001-00893"


@pytest.fixture
def space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    make_space(tmp_path, monkeypatch)
    yield tmp_path
    drop_space()


def _prohin(space: Path, run: str, model: str) -> None:
    d = space / "reports" / "htr" / run
    d.mkdir(parents=True)
    (d / "_htr_meta.json").write_text(json.dumps({"model": model, "shared": {"from": "Хтось"}}),
                                      encoding="utf-8")


def test_druhyi_holos_iz_supriahy_nazvano(space: Path) -> None:
    _prohin(space, CHUZHYI, "pysar_cyr_v31.pt")
    got = P._holos_lyshyvsia([{"run": "op4-spr-42", "model": "pysar_cyr_v31.pt+diak_v16"}],
                             [{"run": CHUZHYI, "why": P._WHY_SHARED}])
    assert CHUZHYI in got and "автор" in got


@pytest.mark.parametrize(("modeli", "chuzha", "why"), [
    (["pysar_cyr_v33.pt", "diak_v16"], "pysar_cyr_v31.pt", P._WHY_SHARED),   # такий голос уже їде
    (["diak_v16"], "pysar_cyr_v31.pt", "прибрано явно (--skip-run)"),        # людина знає
])
def test_zaivoho_poperedzhennia_nemaie(space: Path, modeli: list[str], chuzha: str,
                                       why: str) -> None:
    _prohin(space, CHUZHYI, chuzha)
    voices = [{"run": f"r{i}", "model": m} for i, m in enumerate(modeli)]
    assert P._holos_lyshyvsia(voices, [{"run": CHUZHYI, "why": why}]) == ""


def test_chuzhyi_prohin_inshoi_spravy_nazvano_inshoiu_spravoiu(space: Path) -> None:
    """Сусід за початком імені — інша справа, а не голос цієї."""
    _prohin(space, CHUZHYI, "pysar_cyr_v31.pt")
    d = space / "reports" / "htr" / CHUZHYI
    f = d / "_htr_meta.json"
    f.write_text(json.dumps({**json.loads(f.read_text(encoding="utf-8")),
                             "case_key": "DASO/1191/4/43"}), encoding="utf-8")
    _, skipped = P.choose_voices([d], "DASO/1191/4/42")
    assert [x["why"] for x in skipped] == ["прогін іншої справи (DASO/1191/4/43)"]
