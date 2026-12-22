"""Опис 30.4 у Радомі не можна обертати на 304, 30 чи число з рухомою крапкою."""
from __future__ import annotations

import json
from pathlib import Path

import pytest


@pytest.fixture
def archives(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka.archives import pack

    extra = tmp_path / "archives.yaml"
    extra.write_text(
        "repositories:\n  APRAD: {label: APRad, country: PL}\n  NAC: {label: NAC, country: PL}\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(pack, "_overlay_paths", lambda: [extra])
    pack.reset()


@pytest.mark.parametrize("text", [
    "APRad 44-30.4-1187", "APRAD 44–30.4–1187", "APRad ф.44 оп.30.4 спр.1187",
])
def test_radom(archives: None, text: str) -> None:
    from nyshporka import library
    from nyshporka.cases.register import parse_shifra
    from nyshporka.cases.resolve import normalize_key
    from nyshporka.pagestore import resolve_case

    s = parse_shifra(text)
    assert (s.repo, s.fond, s.opys, s.spr) == ("APRAD", "44", "30.4", "1187")
    assert parse_shifra(s.as_text()) == s
    addr = library.parse_address(text)
    assert addr and addr.opys == "30.4"
    for raw in (text, s.as_text(), "APRAD/44/30.4/1187"):
        assert resolve_case(raw).key == "APRAD/44/30.4/1187"
        assert normalize_key(raw) == ("APRAD/44/30.4/1187", "")


@pytest.mark.parametrize("opys", ["30", "304", "30.4", "30.04", "30.40", "0.4"])
def test_distinct_keys(archives: None, opys: str) -> None:
    from nyshporka.pagestore import resolve_case

    assert resolve_case(f"APRad 44-{opys}-1187").key == f"APRAD/44/{opys}/1187"


@pytest.mark.parametrize("bad", ["30.", ".4", "30..4", "30.4.1", "30,4", "30x4"])
def test_bad_opys(archives: None, bad: str) -> None:
    from nyshporka import library
    from nyshporka.cases.register import RegisterError, parse_shifra

    text = f"APRad 44-{bad}-1187"
    assert library.parse_address(text) is None
    with pytest.raises(RegisterError):
        parse_shifra(text)


def test_sidecar_and_reference(archives: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka import library

    case = tmp_path / "radom"
    case.mkdir()
    (case / "_source.json").write_text(json.dumps({"shifra": "APRad 44-30.4-1187"}), encoding="utf-8")
    monkeypatch.setattr(library, "case_base", lambda: tmp_path)
    library._sidecar_case.cache_clear()
    try:
        found = library._sidecar_case("radom")
        assert found and found[1:] == ("44", "30.4", "1187")
    finally:
        library._sidecar_case.cache_clear()
    assert library._opys_from_ref("Фонд 44, Опис 30.4, Справа 1187") == "30.4"


@pytest.mark.parametrize("raw,key,wire", [
    ("APRad 44-30.4-1187", "APRAD/44/30.4/1187", "APRAD/44/30.4/1187"),
    ("NAC 2-_-1288", "NAC/2/_/1288", "NAC/2/_/1288"),
    ("ДАХмО 230-1-215", "DAHMO/230/1/215", "ДАХмО 230-1-215"),
    ("ЦДІАК 127-1012-1338", "CDIAK/127/1012/1338", "ЦДІАК 127-1012-1338"),
    ("ЦДІАК 127-1079-1338", "CDIAK/127/1079/1338", "ЦДІАК 127-1079-1338"),
])
def test_manifest(archives: None, raw: str, key: str, wire: str) -> None:
    from nyshporka.pagestore import resolve_case
    from nyshporka.share.publish import _case_block, _normalize_shifra

    block = _case_block({"key": key, "shifra": raw}, None)
    result = _normalize_shifra(block, key)
    assert result["shifra"] == wire
    assert result.get("shifra_pasport", wire) == raw
    assert resolve_case(wire).key == key
    assert _normalize_shifra(result, key) == result


def test_manifest_prefers_known_opys_in_passport(archives: None) -> None:
    from nyshporka.share.publish import _normalize_shifra

    key = "APRAD/44/30.4/1187"
    typed = "APRad 44-30.4-1187"
    assert _normalize_shifra({"shifra": typed}, "APRAD/44/304/1187") == {
        "shifra": key, "shifra_pasport": typed,
    }
    assert _normalize_shifra({}, key) == {"shifra": key}
