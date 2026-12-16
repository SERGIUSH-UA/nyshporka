"""Стелі залежностей — `tools/steli.py`: за стелею вийшла версія → завдання червоніє."""
from __future__ import annotations

import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
try:
    import steli as ST
finally:
    sys.path.pop(0)


def test_steli_z_dependencies_i_extras():
    pp = {"project": {"dependencies": ["rich>=13", "selectolax>=0.3.21,<2"],
                      "optional-dependencies": {
                          "filtr": ["onnxruntime>=1.32,<2", "tokenizers >= 0.23, < 2"],
                          "fast": ["tantivy>=0.26.2,<0.28"],
                          "rent": ["gpuhire[vast,r2]>=0.12.0"],
                          "x": ["numpy<=2.5", "curl_cffi>=0.7,<1; sys_platform == 'win32'"]}}}
    assert ST.steli(pp) == {"selectolax": "2", "onnxruntime": "2", "tokenizers": "2",
                            "tantivy": "0.28", "curl-cffi": "1"}, "`<=` — не стеля"


def test_pozadu():
    assert ST.pozadu("1.0.0", "1") and ST.pozadu("2.0", "2") and ST.pozadu("0.28.0", "0.28")
    assert not ST.pozadu("1.99.3", "2") and not ST.pozadu("0.27.0", "0.28")
    assert ST.pozadu("2.0.0rc1", "2"), "передреліз за стелею — теж сигнал"


def test_main_chervonie_lyshe_za_steleiu(tmp_path: Path, capsys):
    pp = tmp_path / "pyproject.toml"
    pp.write_text('[project]\ndependencies = ["a>=1,<2", "b>=0.1,<0.5"]\n', encoding="utf-8")
    assert ST.main(fetch={"a": "1.9", "b": "0.4.9"}.__getitem__, pyproject=pp) == 0
    assert ST.main(fetch={"a": "2.0.1", "b": "0.4.9"}.__getitem__, pyproject=pp) == 1
    out = capsys.readouterr().out
    assert "::error::a 2.0.1" in out and "::error::b" not in out


def test_steli_proiektu_chytaiutsia():
    """Стелі, поставлені в pyproject цього пакета, скрипт бачить."""
    got = ST.steli(tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8")))
    assert {"tokenizers", "onnxruntime", "tantivy"} <= set(got)
