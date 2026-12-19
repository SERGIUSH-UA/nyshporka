"""Кеш сегментації під нижчою стелею: коли його можна взяти під вищу.

🔴 Навіщо (19.12.2026, сповідка ЦДІАК 127-1017-3, 1 читач + 2 сегментатори):
читач після 20 сторінок підняв стелю 200 → 275 рядків, а сегментатори вже
нарізали всю справу під 200. Стеля — в імені й ключі файла, тож заготовка стала
чужою, і читач різав с. 23–48 сам.

Правило: у kraken 7.1.1 `max_endpoints` стоїть лише в умові входу у фільтр, і
`Filtered …` пишеться при кожному вході. Запис із явним `ceiling_hit: false`
побітово той самий під будь-якою вищою стелею. Запис без прапорця, з
`ceiling_hit: true` чи з вищої стелі — не береться.
"""
from __future__ import annotations

import gzip
import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest

RUNNER = (Path(__file__).resolve().parent.parent
          / "src" / "nyshporka" / "htr" / "runner.py")


class _Ceiling:
    """Підміна `seg_ceiling`: стеля й точний слід фільтра."""

    def __init__(self, ceiling: int) -> None:
        self.c = ceiling
        self.hit = False

    def ceiling(self) -> int:
        return self.c

    def watching(self) -> bool:
        return True

    def take_filtered(self) -> bool:
        was, self.hit = self.hit, False
        return was


@pytest.fixture
def env(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("_runner_lower_ceiling", RUNNER)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    sc = _Ceiling(550)
    fake = types.ModuleType("seg_ceiling")
    for name in ("ceiling", "watching", "take_filtered"):
        setattr(fake, name, getattr(sc, name))
    monkeypatch.setitem(sys.modules, "seg_ceiling", fake)
    # нарізка — як є: тут перевіряється вибір запису, а не kraken
    monkeypatch.setattr(mod, "_seg_from_blob", lambda b: b)
    seg = mod.Segmenter("blla.mlmodel", "cpu", cache_dir=tmp_path / "seg",
                        key={"sato": "1,3", "max_endpoints": 550, "seg_height": 0})
    yield mod, seg, sc
    sys.modules.pop(spec.name, None)


def _put(mod, seg, sc, stem: str, ceiling: int, hit, enhanced: str = "",
         seg_body: str = "нарізка", **key_over) -> Path:
    """Покласти запис кешу так, як його поклав би прогін під `ceiling`."""
    keep = sc.c
    sc.c = ceiling
    try:
        f = seg._file(stem, 0)
        # базова стеля прогону теж у ключі — так, як її пише раннер
        key = {**seg._full_key(), "max_endpoints": ceiling, "enhanced": enhanced, **key_over}
    finally:
        sc.c = keep
    f.parent.mkdir(parents=True, exist_ok=True)
    blob = {"key": key, "seg": {"body": seg_body, "c": ceiling}}
    if hit is not None:
        blob["ceiling_hit"] = hit
    with gzip.open(f, "wt", encoding="utf-8") as fh:
        json.dump(blob, fh, ensure_ascii=False)
    return f


def test_lower_ceiling_without_filter_is_taken(env):
    mod, seg, sc = env
    _put(mod, seg, sc, "0001", 400, False)
    got = seg.load("0001", 0, "")
    assert got == {"body": "нарізка", "c": 400}
    assert seg.lower_hits == 1
    assert seg.ready("0001", 0)


@pytest.mark.parametrize("hit", [True, None])
def test_lower_ceiling_that_filtered_or_has_no_flag_is_foreign(env, hit):
    mod, seg, sc = env
    _put(mod, seg, sc, "0001", 400, hit)
    assert seg.load("0001", 0, "") is None
    assert not seg.ready("0001", 0)


def test_higher_ceiling_is_never_taken_for_a_lower_one(env):
    mod, seg, sc = env
    _put(mod, seg, sc, "0001", 800, False)
    assert seg.load("0001", 0, "") is None
    assert not seg.ready("0001", 0)


def test_other_cut_parameters_stay_foreign(env):
    mod, seg, sc = env
    _put(mod, seg, sc, "0001", 400, False, sato="2,4")
    assert seg.load("0001", 0, "") is None
    _put(mod, seg, sc, "0002", 400, False, enhanced="clahe")
    assert seg.load("0002", 0, "") is None


def test_the_highest_usable_lower_ceiling_wins(env):
    mod, seg, sc = env
    _put(mod, seg, sc, "0001", 400, False, seg_body="з 400")
    _put(mod, seg, sc, "0001", 500, True, seg_body="з 500, різала")
    _put(mod, seg, sc, "0001", 450, False, seg_body="з 450")
    assert seg.load("0001", 0, "")["body"] == "з 450"


def test_own_record_with_filter_entry_marks_the_page_for_precise_retry(env, monkeypatch):
    mod, seg, sc = env
    marks: list[bool] = []
    monkeypatch.setattr(sys.modules["seg_ceiling"], "mark_page_entered",
                        lambda: marks.append(True), raising=False)
    _put(mod, seg, sc, "0001", 550, True)
    _put(mod, seg, sc, "0002", 550, False)
    _put(mod, seg, sc, "0003", 400, False)     # з нижчої — входу не було за визначенням
    for stem in ("0001", "0002", "0003"):
        assert seg.load(stem, 0, "") is not None
    assert marks == [True]


def test_own_ceiling_record_comes_first(env):
    mod, seg, sc = env
    _put(mod, seg, sc, "0001", 400, False, seg_body="нижча")
    _put(mod, seg, sc, "0001", 550, True, seg_body="своя")
    assert seg.load("0001", 0, "")["body"] == "своя"
    assert seg.lower_hits == 0


def test_saved_record_says_whether_this_very_cut_filtered(env, monkeypatch):
    mod, seg, _sc = env
    monkeypatch.setattr(mod, "_seg_to_blob", lambda s: {"body": s})
    for stem, filtered in (("0001", False), ("0002", True)):
        seg._filtered = filtered
        seg.save(stem, 0, "", "нарізка")
        with gzip.open(seg._file(stem, 0), "rt", encoding="utf-8") as fh:
            assert json.load(fh)["ceiling_hit"] is filtered
    # без детектора прапорця немає — запис чужий для вищої стелі
    seg._filtered = None
    seg.save("0003", 0, "", "нарізка")
    with gzip.open(seg._file("0003", 0), "rt", encoding="utf-8") as fh:
        assert "ceiling_hit" not in json.load(fh)


def test_watcher_listens_to_the_logger_kraken_really_writes_to(monkeypatch):
    """🔴 У kraken 7.1.1 `vectorize_lines` пише `Filtered …` логером `kraken`
    (`kraken.lib.segmentation.logger`), а слухач сидів на
    `kraken.lib.segmentation` — і не чув нічого ніколи.

    Kraken тут — заглушка з тим самим логером, як у 7.1.1: у середовищі пакета
    kraken немає, а тест мусить стерегти ваду і в CI.
    """
    import logging

    kraken = types.ModuleType("kraken")
    lib = types.ModuleType("kraken.lib")
    kseg = types.ModuleType("kraken.lib.segmentation")
    kseg.logger = logging.getLogger("kraken")
    kseg.vectorize_lines = lambda *a, **k: []
    kraken.lib = lib
    lib.segmentation = kseg
    for name, mod in (("kraken", kraken), ("kraken.lib", lib),
                      ("kraken.lib.segmentation", kseg)):
        monkeypatch.setitem(sys.modules, name, mod)
    monkeypatch.delitem(sys.modules, "kraken.blla", raising=False)
    level, handlers = kseg.logger.level, list(kseg.logger.handlers)
    spec = importlib.util.spec_from_file_location(
        "_seg_ceiling_probe", RUNNER.parent / "patches" / "seg_ceiling.py")
    assert spec is not None and spec.loader is not None
    sc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sc)
    try:
        sc.install(400, verbose=False)
        assert sc.watching()
        assert not sc.take_filtered()
        kseg.logger.info("Filtered 0 endpoints from 3 skeleton components (412 -> 412 endpoints)")
        assert sc.take_filtered()
        assert not sc.take_filtered()
        # слід входу у фільтр типово не вмикає перепуск стелі: той — на рядках
        kseg.logger.info("Filtered 4 endpoints from 2 skeleton components")
        assert not sc.hit(150)
        assert sc.hit(198)
        # `--ceiling-retry-precise`: вхід у фільтр будь-де на сторінці —
        # перепуск, хоч би скільки рядків; `reset` перед сторінкою його знімає
        sc.set_precise(True)
        assert sc.hit(150)
        sc.take_filtered()            # слід для кешу знято — слід сторінки лишився
        assert sc.hit(150)
        sc.reset()
        assert not sc.hit(150)
        sc.mark_page_entered()        # нарізка з кешу з `ceiling_hit: true`
        assert sc.hit(150)
        sc.set_precise(False)
        assert not sc.hit(150)
    finally:
        kseg.logger.setLevel(level)
        kseg.logger.handlers[:] = handlers


def test_each_segmentation_records_only_its_own_filter_trace(env, monkeypatch):
    """Слід фільтра скидається на старті КОЖНОЇ сегментації (кожен поворот,
    кожен перепуск), тож сторінка без входу у фільтр після сторінки з входом
    дістає `ceiling_hit: false`, а не успадкований true. Слід, що лишився від
    попереднього виклику поза сегментацією, теж не переходить."""
    mod, seg, sc = env
    monkeypatch.setattr(mod, "_seg_to_blob", lambda s: {"body": s})
    entered = {"0001": True, "0002": False, "0003": True, "0004": False}

    def fake_segment(im, model, device, autocast):
        if entered[im.stem]:
            sc.hit = True          # те, що зробив би слухач на `Filtered …`
        return im.stem

    blla = types.ModuleType("kraken.blla")
    blla.segment = fake_segment
    kraken = types.ModuleType("kraken")
    kraken.blla = blla
    monkeypatch.setitem(sys.modules, "kraken", kraken)
    monkeypatch.setitem(sys.modules, "kraken.blla", blla)
    monkeypatch.setattr(seg, "_net", lambda: types.SimpleNamespace(input=(1, 1, 1800, 0)))

    class _Im:
        def __init__(self, stem):
            self.stem, self.size = stem, (1000, 1400)

    for stem in ("0001", "0002", "0003"):
        seg.segment(_Im(stem), stem=stem)
    # слід поза сегментацією (напр. від попереднього проходу) — не її правда
    sc.hit = True
    seg.segment(_Im("0004"), stem="0004")
    for stem, want in entered.items():
        with gzip.open(seg._file(stem, 0), "rt", encoding="utf-8") as fh:
            assert json.load(fh)["ceiling_hit"] is want, stem
