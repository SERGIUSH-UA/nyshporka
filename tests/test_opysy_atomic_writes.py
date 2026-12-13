"""Тека опису: паспорт і відбиток дочиту пишуться атомарно (рецензія 13.12.2026, B10).

Тека опису — платне читання й ручна нормалізація. Обрив посеред `write_text`
лишав обрізаний `opys.json` (тека «без паспорта»), а обрізаний `meta_sha.json`
читався без `try` або вів у `rmtree` теки дочиту з прочитаними кропами.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest


def _half_then_fail(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    real = Path.write_text

    def write_text(self: Path, data: str, *a, **kw):
        if self.name.startswith(name):
            real(self, data[: len(data) // 2], *a, **kw)
            raise OSError("диск переповнено")
        return real(self, data, *a, **kw)

    monkeypatch.setattr(Path, "write_text", write_text)


def _teka(tmp_path: Path) -> Path:
    d = tmp_path / "opys"
    d.mkdir()
    (d / "opys.json").write_text(json.dumps({
        "repo": "DAHMO", "fond": "315", "opys": "1", "form": "hand_ruled",
        "pdf": str(tmp_path / "x.pdf"), "pages": 3,
        "source": {"kind": "", "url": "", "page_link": "", "label": "x.pdf", "sha256": "ab"},
    }, ensure_ascii=False), encoding="utf-8")
    return d


def test_obryv_zapysu_ne_obrizaie_pasport(tmp_path: Path,
                                          monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka.opysy import workdir as W

    d = _teka(tmp_path)
    was = (d / "opys.json").read_text(encoding="utf-8")
    pas = W.load(d)
    _half_then_fail(monkeypatch, "opys.json")
    with pytest.raises(OSError):
        W._write_passport(d, {**pas, "title": "Опис справ " * 50})
    assert (d / "opys.json").read_text(encoding="utf-8") == was


def test_bytyi_pasport_nazyvaie_fail(tmp_path: Path) -> None:
    from nyshporka.opysy import workdir as W

    d = _teka(tmp_path)
    (d / "opys.json").write_text('{"repo": "DAHMO",', encoding="utf-8")
    with pytest.raises(W.WorkdirError, match=r"opys\.json"):
        W.load(d)


def test_bytyi_vidbytok_dochytu_ne_znosyt_teku(tmp_path: Path) -> None:
    from nyshporka import ops_opysy as O
    from nyshporka.opysy import dochyt as DC
    from nyshporka.opysy import workdir as W

    d = _teka(tmp_path)
    dd = W.dochyt_dir(d)
    (dd / DC.KROPY_OUT).mkdir(parents=True)
    (dd / DC.KROPY_OUT / "0001.txt").write_text("прочитано в хмарі", encoding="utf-8")
    (dd / DC.MAPA).write_text("{}", encoding="utf-8")
    (dd / "meta_sha.json").write_text('{"sha": "ab', encoding="utf-8")
    kroky, zbii, hm = O._dochyt(d, SimpleNamespace(script="cyrillic"))
    assert "meta_sha.json" in zbii and kroky == [] and hm is None
    assert "Не видаляйте" in zbii and '{"sha": ""}' in zbii
    assert (dd / DC.KROPY_OUT / "0001.txt").is_file()


def test_porozhnii_vidbytok_dochytu_ne_znosyt_prochytane(tmp_path: Path) -> None:
    """Повторна рецензія 13.12.2026: обрізаний до нуля `meta_sha.json`
    `read_json` вважає відсутнім, і дочит зносив теку разом із прочитаним."""
    from nyshporka import ops_opysy as O
    from nyshporka.opysy import dochyt as DC
    from nyshporka.opysy import workdir as W

    d = _teka(tmp_path)
    dd = W.dochyt_dir(d)
    (dd / DC.KROPY_OUT).mkdir(parents=True)
    (dd / DC.KROPY_OUT / "0001.txt").write_text("прочитано в хмарі", encoding="utf-8")
    (dd / DC.MAPA).write_text("{}", encoding="utf-8")
    (dd / "meta_sha.json").write_text("", encoding="utf-8")
    kroky, zbii, hm = O._dochyt(d, SimpleNamespace(script="cyrillic"))
    assert "meta_sha.json" in zbii and kroky == [] and hm is None
    assert (dd / DC.KROPY_OUT / "0001.txt").is_file()
