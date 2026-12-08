"""✂ Повнота справи за розміром на FS (08.12.2026).

Пошук дяка с. Бранешти по ANRM 211-1 відповідав «не знайшлось» за 1827–1833, а
реєстр справ показував 211-1-43 «53 з 53»: знаменник брався з наших кадрів, і
вирізка сіл виглядала цілою справою (на FS — 816 кадрів на двох плівках).
"""
from __future__ import annotations

from typing import Any

import pytest

from nyshporka.search import povnota as PV

K43, K49, K36, K37, K38 = (f"ANRM/211/1/{n}" for n in (43, 49, 36, 37, 38))


def _space(monkeypatch: pytest.MonkeyPatch, *, rozmir: dict[str, Any],
           films: dict[str, int], by_key: dict[str, int], by_film: dict[str, int],
           registry: dict[str, tuple[int, str]] | None = None) -> None:
    monkeypatch.setattr(PV, "_rozmir", lambda: (rozmir, films))
    monkeypatch.setattr(PV, "_store_pages", lambda: (by_key, by_film))
    monkeypatch.setattr(PV, "_registry_want", lambda ks: dict(registry or {}))
    monkeypatch.setattr(PV, "_film_groups", lambda ks: {})


def _g(dgs: str, n: int) -> dict[str, Any]:
    return {"dgs": dgs, "frames": n}


@pytest.fixture
def bess(monkeypatch: pytest.MonkeyPatch) -> None:
    _space(monkeypatch,
           rozmir={K43: {"frames": 816, "groups": [_g("005598041", 353), _g("005598042", 463)]},
                   K49: {"frames": 1029, "groups": [_g("005598048", 1029)]},
                   K36: {"frames": 93, "groups": [_g("005598037", 93)]},
                   K37: {"frames": 330, "groups": [_g("005598037", 330)], "multi": True}},
           films={"005598037": 1080, "005598041": 1087, "005598042": 1091,
                  "005598048": 1074},
           # 43: вирізка 53 кадрів; плівку 042 прочитано частково (463 з 1091)
           by_key={K43: 53, K49: 61, K36: 74, K37: 235, K38: 695},
           by_film={"005598037": 1080, "005598042": 463})


def test_vyrizka_is_part(bess: None) -> None:
    pv = PV.povnota([K49])
    assert pv[K49]["state"] == "part"
    assert (pv[K49]["got"], pv[K49]["want"]) == (61, 1029)


def test_partial_film_gives_bounds_not_full(bess: None) -> None:
    """Плівку прочитано частково: прочитане — межами, а не цілою групою."""
    v = PV.povnota([K43])[K43]
    assert v["state"] == "part"            # навіть верхня межа 516 < 90 % від 816
    assert (v["got"], v["got_max"]) == (53, 516)
    assert PV.cell(v) == "✂ 53…516/816"


def test_whole_film_reads_whole_group(bess: None) -> None:
    v = PV.povnota([K36])[K36]
    assert v["state"] == "full" and v["got"] == 93
    assert PV.cell(v) == "93/93"


def test_multi_volume_never_full(bess: None) -> None:
    """Том частково в групі на кілька томів («37 (cont.)-39»): «цілком» не кажемо."""
    v = PV.povnota([K37])[K37]
    assert v["state"] == "unknown" and v["multi"]
    assert PV.cell(v).endswith("+")


def test_unknown_size_is_not_full(bess: None) -> None:
    v = PV.povnota([K38])[K38]
    assert v["state"] == "unknown" and v["want"] is None
    assert PV.cell(v) == "?"


def test_registry_size_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    _space(monkeypatch, rozmir={K49: {"frames": 1029, "groups": []}}, films={},
           by_key={K49: 61}, by_film={}, registry={K49: (64, "реєстр опису")})
    v = PV.povnota([K49])[K49]
    assert (v["want"], v["src"], v["state"]) == (64, "реєстр опису", "full")


def test_caller_number_only_without_store(monkeypatch: pytest.MonkeyPatch) -> None:
    """Реєстр приписує плівку справі за шифрою паспорта: його число не має
    додаватись до тієї самої плівки вдруге, тож стор важить більше."""
    _space(monkeypatch, rozmir={K49: {"frames": 1029, "groups": []}}, films={},
           by_key={K49: 61}, by_film={})
    assert PV.povnota([K49], {K49: 1029})[K49]["got"] == 61
    _space(monkeypatch, rozmir={K49: {"frames": 1029, "groups": []}}, films={},
           by_key={}, by_film={})
    assert PV.povnota([K49], {K49: 1029})[K49]["state"] == "full"


def test_note_only_with_vyrizky(bess: None) -> None:
    assert PV.note(PV.povnota([K36, K37, K38])) == ""
    msg = PV.note(PV.povnota([K36, K49, K43]), "ANRM 211-1")
    assert "вирізки в області (2)" in msg
    assert "ANRM/211/1/49 61/1029" in msg and "--vyrizky --case \"ANRM 211-1\"" in msg


def test_for_scope_takes_canonical_key(bess: None) -> None:
    """Рядок області несе ключ у формі шифри («ANRM 211-1-49»), канонічний — case_canon."""
    sc = {"kind": "cases", "keys": [K49],
          "rows": [{"case_key": "ANRM 211-1-49", "case_canon": K49, "pages_done": 61}]}
    assert PV.for_scope(sc)[K49]["state"] == "part"
    assert PV.for_scope({"kind": "all", "rows": []}) == {}


def test_multi_volume_ref() -> None:
    from nyshporka.search import film_rest as FR

    assert FR.multi_volume("Volume 211-1/37 (cont.)-39")
    assert FR.multi_volume("211-1-65-66_1835-1837")
    assert not FR.multi_volume("Volume 211-1-43")
    assert not FR.multi_volume("211-1/33 (cont.)")
    assert FR._ref_key("ANRM", "Volume 211-1-43") == FR._ref_key("ANRM", "211-1-43")
