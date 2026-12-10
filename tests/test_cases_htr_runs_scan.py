"""Перелік прогонів для реєстру: корінь `reports/htr` — одним переліком, у теки прогонів не заглядати.

10.12.2026: `glob("*/_htr_meta.json")` на Windows перелічував увесь вміст кожної з 51 тис. тек
прогонів (~16 млн записів, ~19 хв на збірку). Перелік кореня й пряме відкриття мети — ~2.6 хв.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from nyshporka.cases import collect as C


def _run(root: Path, name: str, meta: object | None, txt: int = 3) -> Path:
    d = root / name
    (d / "out").mkdir(parents=True)
    for i in range(txt):
        (d / f"{i:04d}.txt").write_text("x", encoding="utf-8")
    if meta is not None:
        (d / "_htr_meta.json").write_text(
            meta if isinstance(meta, str) else json.dumps(meta), encoding="utf-8")
    return d


def test_runs_listed_without_scanning_run_dirs(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "htr"
    _run(root, "b-run", {"pages": {}})
    _run(root, "a-run", {"pages": {}})
    _run(root, "no-meta", None)                        # тека без мети — не прогін
    _run(root, "old", {"pages": {}, "superseded": True})
    _run(root, "broken", "{не json")
    (root / "stray.txt").write_text("x", encoding="utf-8")   # файл у корені — не тека
    monkeypatch.setattr(C, "htr_root", lambda: root)
    scanned: list[str] = []
    real = os.scandir

    def spy(p):
        scanned.append(os.fspath(p))
        return real(p)

    monkeypatch.setattr(C.os, "scandir", spy)
    bad: list = []
    got = [n for n, _m in C._iter_htr_runs(bad)]
    assert got == ["a-run", "b-run"]                  # порядок — як у відсортованого glob
    mine = [Path(p) for p in scanned if Path(p).is_relative_to(root)]   # чужі шари (плівки) — не наша справа
    assert mine == [root]                             # жодна тека прогону не перелічувалась
    assert [Path(b["path"]).parent.name for b in bad] == ["broken"]


def test_missing_root_yields_nothing(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(C, "htr_root", lambda: tmp_path / "nope")
    assert list(C._iter_htr_runs([])) == []


# ── кеш підсумків мети: перечитується лише змінене ─────────────────────────────

def _cached(tmp_path: Path, monkeypatch) -> tuple[Path, list[str]]:
    root = tmp_path / "htr"
    monkeypatch.setattr(C, "htr_root", lambda: root)
    monkeypatch.setattr(C, "_meta_summary_path", lambda: tmp_path / "derived" / "sum.json")
    opened: list[str] = []
    real = Path.read_text

    def spy(self, *a, **k):
        if self.name == "_htr_meta.json":
            opened.append(self.parent.name)
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", spy)
    return root, opened


def _meta(model: str, pages: dict) -> dict:
    return {"case_dir": "data/raw/x", "case_key": "K 1-2-3", "model": model,
            "updated": "2026-12-10T10:00:00", "pages": pages}


def test_summary_carries_what_registry_needs(tmp_path: Path, monkeypatch) -> None:
    root, _ = _cached(tmp_path, monkeypatch)
    _run(root, "r1", _meta("pysar_cyr_v32.pt", {"1": {"chars": 10, "lines": 2},
                                                "2": {"chars": 0, "lines": 0}}))
    (name, s), = C._iter_htr_runs([])
    assert name == "r1"
    assert (s["case_dir"], s["case_key"], s["model"]) == ("data/raw/x", "K 1-2-3", "pysar_cyr_v32.pt")
    assert s["n_pages"] == 2 and s["vol"] == [10, 2, 1]
    assert "pages" not in s                            # посторінкового в підсумку немає
    assert C._engine_of(s) == "parseq"


def test_unchanged_meta_is_not_reopened(tmp_path: Path, monkeypatch) -> None:
    root, opened = _cached(tmp_path, monkeypatch)
    _run(root, "r1", _meta("diak_cyr_v6.safetensors", {"1": {"chars": 5, "lines": 1}}))
    _run(root, "r2", _meta("pysar_cyr_v32.pt", {"1": {"chars": 7, "lines": 1}}))
    first = list(C._iter_htr_runs([]))
    assert sorted(opened) == ["r1", "r2"]
    opened.clear()
    assert list(C._iter_htr_runs([])) == first       # той самий підсумок
    assert opened == []                                # з кешу, файли не відкривались


def test_changed_meta_is_reread(tmp_path: Path, monkeypatch) -> None:
    root, opened = _cached(tmp_path, monkeypatch)
    d = _run(root, "r1", _meta("pysar_cyr_v32.pt", {"1": {"chars": 5, "lines": 1}}))
    list(C._iter_htr_runs([]))
    opened.clear()
    (d / "_htr_meta.json").write_text(json.dumps(_meta("pysar_cyr_v32.pt", {
        "1": {"chars": 5, "lines": 1}, "2": {"chars": 9, "lines": 3}})), encoding="utf-8")
    (_n, s), = C._iter_htr_runs([])
    assert opened == ["r1"] and s["n_pages"] == 2 and s["vol"] == [14, 4, 0]


def test_broken_meta_is_reported_every_build(tmp_path: Path, monkeypatch) -> None:
    root, _ = _cached(tmp_path, monkeypatch)
    _run(root, "broken", "{не json")
    for _ in range(2):
        bad: list = []
        assert list(C._iter_htr_runs(bad)) == []
        assert [Path(b["path"]).parent.name for b in bad] == ["broken"]


def test_superseded_is_cached_and_skipped(tmp_path: Path, monkeypatch) -> None:
    root, opened = _cached(tmp_path, monkeypatch)
    _run(root, "old", {"pages": {"1": {}}, "superseded": True})
    assert list(C._iter_htr_runs([])) == []
    opened.clear()
    assert list(C._iter_htr_runs([])) == []
    assert opened == []


def test_foreign_cache_version_is_a_miss(tmp_path: Path, monkeypatch) -> None:
    root, opened = _cached(tmp_path, monkeypatch)
    _run(root, "r1", _meta("pysar_cyr_v32.pt", {"1": {"chars": 5, "lines": 1}}))
    list(C._iter_htr_runs([]))
    p = tmp_path / "derived" / "sum.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    data["v"] = C.META_SUMMARY_V + 1
    p.write_text(json.dumps(data), encoding="utf-8")
    opened.clear()
    list(C._iter_htr_runs([]))
    assert opened == ["r1"]


def test_vanished_run_drops_from_cache(tmp_path: Path, monkeypatch) -> None:
    import shutil

    root, _ = _cached(tmp_path, monkeypatch)
    _run(root, "r1", _meta("pysar_cyr_v32.pt", {}))
    gone = _run(root, "r2", _meta("pysar_cyr_v32.pt", {}))
    list(C._iter_htr_runs([]))
    shutil.rmtree(gone)
    list(C._iter_htr_runs([]))
    rows = json.loads((tmp_path / "derived" / "sum.json").read_text(encoding="utf-8"))["rows"]
    assert set(rows) == {"r1"}
