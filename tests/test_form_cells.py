"""📋 Читання бланка поклітинно: сітка за лініями, голос `-cells`, пошук і кроп.

Усе на вигаданому бланку, намальованому PIL: рамка з горизонталей і вертикалей
на світлому тлі. Ні справжніх кадрів, ні справжніх імен.
"""
from __future__ import annotations

import dataclasses
import json
import re
from itertools import pairwise
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from nyshporka.htr import layout as HL

W, H = 2400, 3200
ROW_YS = [400 + i * 200 for i in range(9)]            # 9 горизонталей → 8 рядків
COL_XS = [150, 700, 1300, 1800, 2250]                 # 5 вертикалей → 4 колонки + поля


#: Рядки таблиці, у клітинках яких «написано» (зиґзаґ темним), — решта порожні.
WRITTEN_ROWS = (0, 1, 2, 3)


def _scribble(d: ImageDraw.ImageDraw, x0: int, y0: int, x1: int, y1: int) -> None:
    """«Рукопис» у клітинці: зиґзаґ без довгих прямих — лінією бланка він не стане."""
    mid, amp = (y0 + y1) // 2, (y1 - y0) // 4
    pts = [(x, mid + (amp if k % 2 else -amp)) for k, x in enumerate(range(x0 + 30, x1 - 30, 18))]
    if len(pts) > 1:
        d.line(pts, fill=30, width=7)


def fake_form(*, skew: bool = False, written: tuple[int, ...] = WRITTEN_ROWS) -> Image.Image:
    im = Image.new("L", (W, H), 235)
    d = ImageDraw.Draw(im)
    for y in ROW_YS:
        d.line([(COL_XS[0], y), (COL_XS[-1], y)], fill=40, width=4)
    for x in COL_XS:
        d.line([(x, ROW_YS[0]), (x, ROW_YS[-1])], fill=40, width=4)
    for r in written:
        for x0, x1 in pairwise(COL_XS):
            _scribble(d, x0, ROW_YS[r], x1, ROW_YS[r + 1])
    return im.convert("RGB")


def book_page() -> Image.Image:
    """Книжкова сторінка: рядки «тексту» короткими рисками, жодної таблиці."""
    im = Image.new("L", (W, H), 235)
    d = ImageDraw.Draw(im)
    for k in range(40):
        y = 300 + k * 65
        for x in range(300, 2000, 90):
            d.line([(x, y), (x + 55, y + 3)], fill=60, width=5)
    return im.convert("RGB")


def test_grid_cells_count_and_positions() -> None:
    from nyshporka.htr import form_cells as FC

    g = FC.find_grid(fake_form())
    assert g.found and g.h_lines == len(ROW_YS)
    # 8 рядків × (ліве поле + 4 колонки + праве поле)
    assert len(g.cells) == 8 * 6
    first = g.cells[:6]
    xs = sorted({x for c in first for x in (c[0], c[2])})
    assert xs[0] == 0 and xs[-1] == W
    for want, got in zip(COL_XS, xs[1:-1], strict=True):
        assert abs(want - got) <= 3
    rows = sorted({(c[1], c[3]) for c in g.cells})
    assert len(rows) == 8
    for (y0, y1), (a, b) in zip(rows, pairwise(ROW_YS), strict=True):
        assert abs(y0 - a) <= 3 and abs(y1 - b) <= 3


def test_crop_boxes_pad_upward_and_stay_in_frame() -> None:
    from nyshporka.htr import form_cells as FC

    g = FC.find_grid(fake_form())
    cell, box = g.cells[1], g.crops[1]
    h = cell[3] - cell[1]
    assert box[1] == int(cell[1] - h * FC.PAD_UP)        # запас угору — на рукопис над лінією
    assert box[3] == int(cell[3] + h * FC.PAD_DOWN)
    assert all(0 <= b[0] < b[2] <= W and 0 <= b[1] < b[3] <= H for b in g.crops)


def test_a_skewed_form_is_levelled_and_still_found() -> None:
    """Нахил 2°: без вирівнювання горизонталі розсипаються й сітки немає."""
    from nyshporka.htr import form_cells as FC

    tilted = fake_form().rotate(2.0, resample=Image.Resampling.BILINEAR, fillcolor=(235, 235, 235))
    assert abs(FC.page_angle(tilted) - 2.0) <= 0.15
    g = FC.find_grid(tilted)
    assert g.found and len(g.crops) >= 40
    assert g.parts[0].angle != 0
    assert all(0 <= b[0] < b[2] <= W and 0 <= b[1] < b[3] <= H for b in g.crops)
    assert len(g.images(tilted)) == len(g.crops)


PW = 1900                                             # сторінка розвороту


def spread() -> Image.Image:
    """Розворот: дві сторінки з власними таблицями й порожнім корінцем посередині."""
    page = fake_form().resize((PW, H))
    im = Image.new("RGB", (2 * PW + 200, H), (235, 235, 235))
    im.paste(page, (0, 0))
    im.paste(page.rotate(1.5, resample=Image.Resampling.BILINEAR, fillcolor=(235, 235, 235)),
             (PW + 200, 0))
    return im


def test_a_spread_is_split_at_the_gutter_and_each_page_levelled() -> None:
    from nyshporka.htr import form_cells as FC

    im = spread()
    parts = FC.split_spread(im)
    assert len(parts) == 2 and PW <= parts[0][1] <= PW + 200
    g = FC.find_grid(im)
    assert [p.angle == 0 for p in g.parts] == [True, False]
    assert {a[0] for a in g.addr} == {0, 1}
    # альбомний бланк на всю ширину кадру — не розворот: горизонталі перетинають середину
    wide = fake_form().resize((H, W))
    assert FC.split_spread(wide) == [(0, H)]


def test_a_tall_cell_is_addressed_but_not_read() -> None:
    """Графа книжкового бланка (висока клітинка з кількома рядками руки) у кропи не
    йде: її рядки краще читає звичайна сегментація. Адресу ж має сусідня клітинка."""
    from nyshporka.htr import form_cells as FC

    im = Image.new("L", (W, H), 235)
    d = ImageDraw.Draw(im)
    ys = [300, 450, 600, 2400, 2550]                  # третій рядок таблиці — високий
    for y in ys:
        d.line([(150, y), (2250, y)], fill=40, width=4)
    for x in (150, 1200, 2250):
        d.line([(x, ys[0]), (x, ys[-1])], fill=40, width=4)
    g = FC.find_grid(im.convert("RGB"))
    assert g.found
    rows = {a[1] for a in g.addr}
    assert 2 not in rows and {0, 1, 3} <= rows
    assert any(c[3] - c[1] > H * FC.MAX_CELL_H for c in g.cells)   # сама графа відома


def test_empty_and_book_pages_give_no_cells() -> None:
    from nyshporka.htr import form_cells as FC

    assert not FC.find_grid(Image.new("RGB", (W, H), "white")).found
    assert FC.find_grid(Image.new("RGB", (W, H), "white")).crops == []
    book = FC.find_grid(book_page())
    assert not book.found and book.crops == []


def _open_runs_window(ink, length: int, axis: int):
    """Еталон: відкриття ковзним вікном (так, як `_open_runs` рахувалось до 06.11.2026)."""
    import numpy as np

    a = np.moveaxis(ink.astype(np.int32), axis, 1)
    n = a.shape[1]
    if length <= 1:
        return ink.copy()
    if n < length:
        return np.zeros_like(ink)
    s = np.concatenate([np.zeros((a.shape[0], 1), np.int32), a.cumsum(1)], axis=1)
    starts = (s[:, length:] - s[:, :-length]) == length
    e = np.concatenate([np.zeros((a.shape[0], 1), np.int32),
                        starts.astype(np.int32).cumsum(1)], axis=1)
    x = np.arange(n)
    hi = np.minimum(x, n - length) + 1
    lo = np.maximum(x - length + 1, 0)
    return np.moveaxis(((e[:, hi] - e[:, lo]) > 0) & (a > 0), 1, axis)


@pytest.mark.parametrize("density", [0.2, 0.6, 0.95])
def test_open_runs_matches_the_sliding_window(density: float) -> None:
    """Відкриття через межі відрізків дає ту саму маску, що й ковзне вікно."""
    import numpy as np

    from nyshporka.htr import form_cells as FC

    rng = np.random.default_rng(17)
    ink = rng.random((61, 97)) < density
    ink[:, 0] = ink[:, -1] = True                       # відрізки, що впираються в край
    ink[0, :] = True
    for axis in (0, 1):
        for length in (1, 2, 3, 7, 60, 97, 98):
            got = FC._open_runs(ink, length, axis)
            want = _open_runs_window(ink, length, axis)
            assert got.dtype == bool and got.shape == ink.shape
            assert np.array_equal(got, want), (axis, length)


def test_tiny_image_does_not_crash() -> None:
    from nyshporka.htr import form_cells as FC

    assert not FC.find_grid(Image.new("RGB", (4, 4), "white")).found


# ── голос `-cells` у сторінці стору ──────────────────────────────────────────
@pytest.fixture
def space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from nyshporka import htr_store as S
    from nyshporka.core import workspace as W_

    (tmp_path / "nyshporka.toml").write_text("[workspace]\nschema = 1\n", encoding="utf-8")
    W_.reset()
    W_.use(W_.Workspace(root=tmp_path, name="тест", origin="test"))
    monkeypatch.setattr(S, "case_base", lambda: tmp_path)
    monkeypatch.setattr(S, "htr_root", lambda: tmp_path / "reports" / "htr")
    S._CACHE.clear()
    S._RUNS_CACHE = None
    yield tmp_path
    W_.reset()


def _make_case(space: Path) -> tuple[Path, Path]:
    case_dir = space / "data" / "raw" / "проба" / "spr-1"
    case_dir.mkdir(parents=True)
    fake_form().save(case_dir / "0001.jpg", quality=90)
    book_page().save(case_dir / "0002.jpg", quality=90)
    # основний прогін: мета з кутом повороту, текст і рамки
    base = space / "reports" / "htr" / "проба"
    base.mkdir(parents=True)
    (base / "0001.txt").write_text("основний рядок\n", encoding="utf-8")
    (base / "_htr_meta.json").write_text(json.dumps({
        "model": "pysar_cyr_v17.pt", "script": "cyrillic", "case_dir": str(case_dir),
        "case_key": "ТЕСТ 1-1-1",
        "pages": {"0001.jpg": {"lines": 1, "orient": 0},
                  "0002.jpg": {"lines": 1, "orient": 0}}}), encoding="utf-8")
    return case_dir, base


def _run_cells(case_dir: Path, base: Path) -> tuple[dict, Path]:
    from nyshporka.htr import cells_read as CR

    seen: list[int] = []

    def decode(crops):
        seen.append(len(crops))
        # впізнаваний «текст» у кожній клітинці: номер за порядком
        return [f"клітинка {n:03d}" for n in range(len(crops))]

    frames = sorted(case_dir.glob("*.jpg"))
    out = base.parent / f"{base.name}-cells"
    meta = CR.process(
        frames, out, decode, orient_of=CR.base_orient(base),
        want=CR.parse_ranges("", len(frames)), say=lambda _l: None,
        meta_args=dict(case_dir=case_dir, case_key="ТЕСТ 1-1-1",
                       model="pysar_cyr_v17.pt", engine="parseq", script="cyrillic",
                       device="cpu", base_run=base.name))
    # книжкову сторінку не читали; на бланку — лише записані клітинки (рядки 0–3 і,
    # може, ряд 4: запас кропа вгору захоплює низ запису над ним), порожні — ні
    assert len(seen) == 1 and 16 <= seen[0] <= 20, seen
    return meta, out


def test_cells_run_layout_and_meta(space: Path) -> None:
    case_dir, base = _make_case(space)
    meta, out = _run_cells(case_dir, base)
    assert out.name == "проба-cells"
    # сторінка з сіткою — файли є; книжкова — жодного файла, а не порожній
    assert (out / "0001.txt").is_file() and HL.has_geometry(out, "0001")
    assert not (out / "0002.txt").exists() and not HL.has_geometry(out, "0002")
    body = (out / "0001.txt").read_text(encoding="utf-8").splitlines()
    assert len(body) == 48                       # рядок на клітинку, і порожню теж
    for r in range(8):
        row = body[r * 6:(r + 1) * 6]            # поле · 4 графи · поле
        assert row[0] == "" and row[5] == "", (r, row)
        if r in WRITTEN_ROWS:
            assert all(row[1:5]), (r, row)
        elif r > max(WRITTEN_ROWS) + 1:
            assert not any(row), (r, row)
    geo = HL.load_geometry(out, "0001") or {}
    assert geo["size"] == [W, H] and len(geo["boxes"]) == 48
    disk = json.loads((out / "_htr_meta.json").read_text(encoding="utf-8"))
    assert disk == meta
    assert disk["case_key"] == "ТЕСТ 1-1-1" and disk["engine"] == "parseq"
    assert disk["case_dir"] == str(case_dir).replace("\\", "/")
    assert disk["model"] == "pysar_cyr_v17.pt+cells" and disk["voice"] == "cells"
    assert disk["cells_of"] == "проба"
    assert disk["form_cells"] == {"pages_with_grid": 1, "pages_without_grid": 1,
                                  "no_grid": ["0002.jpg"]}
    # адреса кожного кропа: сторінка, рядок таблиці, колонка, підрядок
    assert len(geo["cells"]) == 48 and geo["cells"][0] == [0, 0, 0]
    assert {tuple(c[:2]) for c in geo["cells"]} == {(0, r) for r in range(8)}
    assert list(disk["pages"]) == ["0001.jpg"] and disk["pages"]["0001.jpg"]["lines"] == 48


def test_cells_voice_is_searchable_and_crop_hits_the_cell(space: Path) -> None:
    from nyshporka import htr_store as S
    from nyshporka.search import store as ST
    from nyshporka.search import textops as T

    case_dir, base = _make_case(space)
    _meta, out = _run_cells(case_dir, base)
    S._CACHE.clear()
    S._RUNS_CACHE = None
    list(ST.ensure_all(["проба", "проба-cells"]))

    names = {r["name"] for r in T.scope_runs("проба")["rows"]}
    assert names == {"проба", "проба-cells"}

    body = (out / "0001.txt").read_text(encoding="utf-8").splitlines()
    want = body[7]                                        # рядок 1, графа 1 — записана
    assert want
    hits = ST.grep(want, ["проба-cells"])
    assert hits, "голос -cells не знайдено текстовим пошуком"

    geo = HL.load_geometry(out, "0001") or {}
    crop = T.crop("проба-cells", "1", 8, with_next=False, pad=0, out=space / "c.png")
    assert not crop.get("error"), crop
    assert crop["text"] == want
    assert crop["box"] == geo["boxes"][7]                 # рядок 8 = восьма клітинка
    with Image.open(space / "c.png") as im:
        assert im.size == (crop["box"][2] - crop["box"][0], crop["box"][3] - crop["box"][1])


# ── план: прапорець людини або паспорт справи ────────────────────────────────
def test_the_passport_field_form_turns_cells_on(tmp_path: Path) -> None:
    from nyshporka.htr import run as RUN

    assert RUN.form_of_case(tmp_path) == ""
    assert RUN._form_choice(tmp_path, None) == (False, "")
    (tmp_path / "_source.json").write_text(json.dumps({"form": "zags_birth"}),
                                           encoding="utf-8")
    got = RUN._form_choice(tmp_path, None)
    assert got[0] and "zags_birth" in got[1]
    (tmp_path / "_source.json").write_text(json.dumps({"form": True}), encoding="utf-8")
    assert RUN.form_of_case(tmp_path) == "true"
    # слово людини важить більше за паспорт
    assert RUN._form_choice(tmp_path, False)[0] is False


@pytest.mark.parametrize(("passport", "on"), [
    # акти радянських РАЦС: бланк із полями — клітинки самі
    ({"title": "Книга реєстрації актів цивільного стану про народження", "fond": "R-2521",
      "shifra": "ДАІФО R-2521-1-122", "doc_type": "акти цивільного стану",
      "year_from": 1940}, True),
    ({"title": "Акти запису громадянського стану с. Городківки за 1921-1924 роки",
      "fond": "R-6129", "shifra": "ДАВО Р-6129-24-5", "year_from": 1921}, True),
    ({"title": "Книга реєстрації актів про смерть Нікопольського міського ЗАГСу, 1921–1922",
      "shifra": "ДАДнО R-6508-15-3", "year_from": 1921}, True),
    ({"title": "Книга записей актов гражданского состояния", "year_from": 1932}, True),
    # метрики — ні: сітка є, але графа висока
    ({"title": "Метрична книга Покровської церкви (народження) с. Лоташеве",
      "shifra": "ДАЧКО 931-1-39", "year_from": 1864}, False),
    ({"title": "Метрическая книга записи актов гражданского состояния о рождении",
      "shifra": "ДАХмО 315-1-6739", "year_from": 1919}, False),
    ({"title": "Ревизская сказка", "fond": "R-1", "year_from": 1920}, False),
    # тип «метрична» ставить людина, і книзі актів із дорадянського фонду він не вада
    ({"title": "Книга записів ЗАГС про народження", "shifra": "ЦДІАК 127-1079-1",
      "doc_type": "метрична", "year_from": 1924}, True),
    # «реєстрація актів» без слів «цивільного стану» — акти лише в радянському фонді
    ({"title": "Книга реєстрації актів про народження", "shifra": "ДАПО Р-9126-27-6",
      "doc_type": "метрична", "year_from": 1938}, True),
    ({"title": "Книга реєстрації актів про народження, шлюб та смерть",
      "shifra": "ДАЧвО 1245-1-892", "year_from": 1894}, False),
    ({"title": "Книга реєстрації актів про народження, шлюб та смерть",
      "shifra": "ДАЧвО 1245-11-148", "year_from": 1923}, False),
    ({"title": "Книга реєстрації актів про народження", "shifra": "ДАПО Р-9126-27-6"},
     False),
    # року в паспорті немає — його каже назва (перший рік діапазону)
    ({"title": "ДАЧкО Р-5899-1-1000 Книга реєстрації актів про шлюб, смерть "
               "Вільшанський район (1924-1929).pdf", "shifra": "ДАЧкО Р-5899-1-1000"}, True),
    ({"title": "Книга реєстрації актів про смерть за 1926–1927 рр.", "fond": "R-5899"}, True),
    ({"title": "Книга реєстрації відновлених актів про народження, 1926", "fond": "R-5899"}, True),
    # номер справи чи фонду — не рік
    ({"title": "ДАЧкО Р-5899-1-1924 Книга реєстрації актів про смерть"}, False),
    ({"title": "Книга реєстрації актів про смерть, спр. 1924", "fond": "R-5899"}, False),
    ({"title": "Книга реєстрації актів про смерть, ф. 1924", "fond": "R-5899"}, False),
    # діапазон, що почався до 1919, — за першим роком
    ({"title": "Книга реєстрації актів про народження 1894 – 1924",
      "fond": "R-5899"}, False),
    # церковна книга 1894 року, рік лише в назві
    ({"title": "Книга реєстрації актів про народження, 1894 рік",
      "shifra": "ДАЧвО 1245-1-892"}, False),
    # та сама назва з нерадянського фонду — не доказ
    ({"title": "Книга реєстрації актів про народження (1924)",
      "shifra": "ДАЧвО 1245-11-148"}, False),
    # алфавітний покажчик — список, а не бланк
    ({"title": "Алфавітний журнал реєстрації актів про народження", "fond": "R-5899",
      "year_from": 1924}, False),
    ({"title": "Алфавит к книгам записей актов гражданского состояния", "fond": "R-5899",
      "year_from": 1924}, False),
    ({"title": "Покажчик актових записів про шлюб ЗАГСу", "fond": "R-5899",
      "year_from": 1930}, False),
    # опис і перелік книг — теж не бланки
    ({"title": "ДАІФО ф.Р-2521 оп.1 — опис книг РАЦС 1940–1949 (за районами й селами)"},
     False),
    ({"title": "Крижопільський РВ ДРАЦС — перелік книг актових записів 1941 та 1942–1945"},
     False),
    # а книга актів із покажчиком усередині — бланки
    ({"title": "Книга реєстрації актів про народження з алфавітом", "fond": "R-5899",
      "year_from": 1924}, True),
    ({"title": "Книга записів актів про шлюб та алфавітний покажчик ЗАГСу",
      "fond": "R-5899", "year_from": 1930}, True),
    ({"title": "Книга реєстрації актів про шлюб, 1924. Є алфавітний покажчик",
      "fond": "R-5899"}, True),
    # папери про реєстрацію, а не бланки
    ({"title": "Листування про реєстрацію актів цивільного стану, 1925", "fond": "R-5899"}, False),
    ({"title": "Циркуляри ЗАГС 1922 р.", "fond": "R-5899"}, False),
    # число аркушів, рік копії й номер фільму — не рік книги
    ({"title": "Книга реєстрації актів про шлюб (фільм 2086507), 1920 арк.", "fond": "R-5899"},
     False),
    ({"title": "Записи актів гродського суду, 1560 (копія 1925)", "fond": "250"}, False),
    ({"title": "Записи актів про смерть. Оцифровано 2019", "fond": "250"}, False),
    # книга латинкою з нерадянського фонду: опис не доводить бланка, каже текст
    ({"title": "Книга записей актов гражданского состояния", "script": "latin",
      "doc_type": "книга актів цивільного стану", "year_from": 1927}, False),
    ({"title": "Книга реєстрації актів громадянського стану", "script": "cyrillic",
      "year_from": 1921}, True),
    ({"title": "Книга реєстрації актів цивільного стану", "fond": "R-303",
      "script": "latin", "year_from": 1940}, True),
    # опис схожий, але людина сказала «не бланк»
    ({"title": "Книга реєстрації актів цивільного стану", "fond": "R-2521", "form": False},
     False),
    ({}, False),
])
def test_civil_acts_turn_cells_on_by_the_case_description(tmp_path: Path, passport: dict,
                                                          on: bool) -> None:
    from nyshporka.htr import run as RUN

    (tmp_path / "_source.json").write_text(json.dumps(passport, ensure_ascii=False),
                                           encoding="utf-8")
    got, why = RUN._form_choice(tmp_path, None)
    assert got is on, why
    assert RUN.cells_wanted(tmp_path) is on
    if on:
        assert why.startswith("автоматично:")
    # слово людини важить більше за опис
    assert RUN._form_choice(tmp_path, False) == (False, "")
    assert RUN._form_choice(tmp_path, True)[0] is True


def test_the_passport_of_a_pages_subfolder_is_one_level_up(tmp_path: Path) -> None:
    """Кадри в `pages/` (так кладе `cases take`) — опис рівнем вище, і він рахується."""
    from nyshporka.htr import run as RUN

    (tmp_path / "_source.json").write_text(json.dumps(
        {"title": "Акти запису громадянського стану", "shifra": "ДАВО Р-6129-24-5"},
        ensure_ascii=False), encoding="utf-8")
    (tmp_path / "pages").mkdir()
    assert RUN.cells_wanted(tmp_path / "pages")


def test_empty_cells_are_not_given_to_the_engine() -> None:
    """Порожня клітинка рушію не йде: він не мовчить, а вигадує слово."""
    from nyshporka.htr import cells_read as CR
    from nyshporka.htr import form_cells as FC

    blank = FC.find_grid(fake_form(written=()))
    assert blank.found and len(blank.crops) == 48 and blank.written() == []
    g = FC.find_grid(fake_form())
    rows = {g.addr[k][1] for k in g.written()}
    assert set(WRITTEN_ROWS) <= rows <= set(WRITTEN_ROWS) | {max(WRITTEN_ROWS) + 1}
    assert all(g.addr[k][2] not in (0, 5) for k in g.written())     # поля бланка порожні

    seen: list[int] = []
    got = CR.read_page(fake_form(written=()), lambda crops: seen.append(len(crops)) or [])
    assert got is not None and seen == [] and got[0] == [""] * 48   # рушія не кликали
    assert len(got[1]["ink"]) == 48


def test_an_automatic_choice_warns_how_to_drop_it(tmp_path: Path) -> None:
    """Клітинки ввімкнув опис справи — план каже, чому, і як їх зняти; слово
    людини чи `form` у паспорті попередження не дають."""
    from nyshporka.htr import run as RUN
    from nyshporka.htr.run import Plan

    (tmp_path / "_source.json").write_text(json.dumps(
        {"title": "Книга реєстрації актів цивільного стану", "shifra": "ДАІФО R-2521-1-122"},
        ensure_ascii=False), encoding="utf-8")
    on, why = RUN._form_choice(tmp_path, None)
    base = Plan(case_dir=tmp_path, out_dir=tmp_path / "out", model=tmp_path / "m.pt",
                script="cyrillic", frames=1, python=tmp_path / "py", runner=tmp_path / "r.py")
    auto = dataclasses.replace(base, form_cells=on, form_why=why)
    assert auto.form_auto
    warn = auto.form_warning
    assert "ДАІФО R-2521-1-122" in warn and "--no-form-cells" in warn and '"form": false' in warn
    assert not warn.startswith("автоматично")
    d = auto.as_dict()
    assert d["form_auto"] is True and d["form_warning"] == warn
    for who in ("слово людини", "паспорт справи: form=true"):
        told = dataclasses.replace(base, form_cells=True, form_why=who)
        assert not told.form_auto and told.form_warning == ""
    assert base.form_warning == ""


def test_the_read_command_takes_no_form_cells(tmp_path: Path) -> None:
    """`nysh read --no-form-cells` — справжній прапорець, а не помилка розбору."""
    from typer.testing import CliRunner

    from nyshporka.cli import app

    got = CliRunner().invoke(app, ["read", "--help"])
    # На GitHub Actions Typer фарбує довідку завжди (`GITHUB_ACTIONS` читається при
    # імпорті), і стилі рвуть назву прапорця — звіряємо текст без ANSI.
    plain = re.sub(r"\x1b\[[0-9;]*m", "", got.output)
    assert got.exit_code == 0 and "--no-form-cells" in plain


def test_the_runner_command_carries_the_flag(tmp_path: Path) -> None:
    from nyshporka.htr.run import Plan

    p = Plan(case_dir=tmp_path, out_dir=tmp_path / "out", model=tmp_path / "m.pt",
             script="cyrillic", frames=1, python=tmp_path / "py", runner=tmp_path / "r.py")
    assert "--form-cells" not in p.command()
    assert "--form-cells" in dataclasses.replace(p, form_cells=True).command()


def test_runner_completeness_counts_a_page_without_grid_as_done(tmp_path: Path) -> None:
    """Сторінка без сітки тексту голосу не має — лише позначку; повнота не бреше."""
    from nyshporka.htr import cells_read as CR
    from nyshporka.htr import runner as RN

    out, cells = tmp_path / "out", tmp_path / "out-cells"
    out.mkdir()
    frames = [tmp_path / "0001.jpg", tmp_path / "0002.jpg", tmp_path / "0003.jpg"]
    for f in frames:
        (out / f"{f.stem}.txt").write_text("текст\n", encoding="utf-8")
    CR.write_page(cells, "0001", (["клітинка"], {"size": [1, 1], "boxes": [[0, 0, 1, 1]],
                                                  "cells": [[0, 0, 0]], "parts": []}))
    CR.write_page(cells, "0002", None)
    assert RN.missing_pages(frames, out, (cells,)) == ["0003.jpg"]
    CR.write_failed(cells, "0003", "RuntimeError: тест")
    assert RN.missing_pages(frames, out, (cells,)) == []
    assert RN.missing_pages(frames, out) == []                 # без клітинок — як було
    meta = CR.finish(cells, names={f.stem: f.name for f in frames}, case_dir=tmp_path,
                     case_key="", model="m.pt", engine="parseq", script="cyrillic",
                     device="cpu", base_run="out")
    assert list(meta["pages"]) == ["0001.jpg"]
    assert meta["form_cells"]["no_grid"] == ["0002.jpg"]
    assert meta["form_cells"]["failed"] == ["0003.jpg"]
    # позначка «сітки немає» зникає, коли сторінку перечитали з сіткою
    CR.write_page(cells, "0002", (["x"], {"size": [1, 1], "boxes": [[0, 0, 1, 1]],
                                          "cells": [[0, 0, 0]], "parts": []}))
    assert not (cells / "0002.nogrid").exists()


def test_a_page_whose_cells_a_neighbour_reads_is_not_missing(tmp_path: Path) -> None:
    """Два шарди: один виходить, поки другий дочитує клітинки сторінки. Проба 25.12.2026
    казала «неповно: без тексту» про сторінку, яку сусід саме читав."""
    import subprocess
    import sys

    from nyshporka.htr import runner as RN

    out, cells = tmp_path / "out", tmp_path / "out-cells"
    cells.mkdir()
    (out / RN.CLAIMS_DIR).mkdir(parents=True)
    frame = tmp_path / "0001.jpg"
    (out / "0001.txt").write_text("текст", encoding="utf-8")
    neighbour = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"],
                                 stdin=subprocess.PIPE)
    try:
        assert RN.claimable_missing([frame], out, (cells,)) == ["0001.jpg"]
        (out / RN.CLAIMS_DIR / "0001.cells.claim").write_text(f"{neighbour.pid} 1/2 x\n",
                                                              encoding="utf-8")
        assert RN.claimable_missing([frame], out, (cells,)) == []
    finally:
        neighbour.communicate()


def test_the_runner_recognises_a_blank_by_what_it_has_read(tmp_path: Path) -> None:
    from nyshporka.htr import runner as RN

    out = tmp_path / "out"
    out.mkdir()

    def pages(a: int, b: int, text: str) -> None:
        for i in range(a, b):
            (out / f"{i:04d}.txt").write_text(text, encoding="utf-8")

    pages(0, 8, "№ записи\nЗапись о рождении\n")
    assert RN.form_hint(out) is None, "посеред справи восьми сторінок замало"
    assert not (out / RN.FORM_HINT).exists()
    assert RN.form_hint(out, final=True) == {"hits": 8, "looked": 8}
    assert json.loads((out / RN.FORM_HINT).read_text(encoding="utf-8"))["hits"] == 8
    assert RN.form_hint(out, final=True) is None, "сказано один раз"
    assert not (out / RN.CELLS_ON).exists(), "без `auto` лише каже"
    (out / RN.FORM_HINT).unlink()
    assert RN.form_hint(out, final=True, auto=True) and (out / RN.CELLS_ON).is_file()
    (out / RN.FORM_HINT).unlink()
    pages(0, 20, "кто именно родились\n")
    assert RN.form_hint(out, final=True) is None, "книга з графами"


def test_parse_ranges() -> None:
    from nyshporka.htr import cells_read as CR

    assert CR.parse_ranges("", 3) == {1, 2, 3}
    assert CR.parse_ranges("1-2,5", 9) == {1, 2, 5}


# ── хмара: ті самі модулі на боксі, повнота голосу клітинок ──────────────────
def test_cloud_assets_carry_the_form_modules(tmp_path: Path) -> None:
    from nyshporka.cloud import supervised as SUP

    names = {arc for arc, _src in SUP.assets_inputs([])}
    assert {f"{SUP.ARC_SCRIPTS}/form_cells.py", f"{SUP.ARC_SCRIPTS}/cells_read.py"} <= names
    assert all(src.is_file() for arc, src in SUP.assets_inputs([]) if arc.endswith("cells.py")
               or arc.endswith("cells_read.py"))


def test_cloud_verify_counts_a_page_without_grid_as_done(tmp_path: Path) -> None:
    from nyshporka.cloud import verify as V

    out, cells, diak = tmp_path / "r", tmp_path / "r-cells", tmp_path / "r-diak_v10"
    for d in (out, cells, diak):
        d.mkdir()
    frames = [tmp_path / "0001.jpg", tmp_path / "0002.jpg"]
    for f in frames:
        (out / f"{f.stem}.txt").write_text("т", encoding="utf-8")
        (diak / f"{f.stem}.txt").write_text("т", encoding="utf-8")
    (cells / "0001.txt").write_text("к", encoding="utf-8")
    (cells / "0002.nogrid").write_text("", encoding="utf-8")
    assert V.missing_pages(frames, out, V.voice_dirs(out)) == []
    (diak / "0002.txt").unlink()
    (diak / "0002.nogrid").write_text("", encoding="utf-8")
    assert V.missing_pages(frames, out, V.voice_dirs(out)) == ["0002.jpg"]


@pytest.mark.parametrize("title", [
    "Книга реєстрації актів про народження за 1924 с. Піщанка",
    "Книга реєстрації актів про смерть за 1924 листопад-грудень",
    "Книга реєстрації актів про народження Копіювате 1924",
    "Книга реєстрації актів про шлюб. Звітний 1924 рік",
    "Книга реєстрації актів про народження, Наказне 1924"])
def test_village_and_month_after_the_year_do_not_hide_it(title: str) -> None:
    from nyshporka.htr.run import _is_index, _year_from
    assert _year_from({"title": title}) == 1924 and not _is_index({"title": title})


@pytest.mark.parametrize("title", ["Книга 5, 1924 с.", "Метрична книга, 1924 л.", "Копія 1924"])
def test_sheets_and_copies_are_not_the_year(title: str) -> None:
    from nyshporka.htr.run import _year_from
    assert _year_from({"title": title}) == 0


def _finish_in_a_process(out: str, k: int, n: int, gate: str) -> None:
    import time

    from nyshporka.htr import cells_read as CR

    d = Path(out)
    while not Path(gate).exists():
        time.sleep(0.005)
    for i in range(k, 40, n):
        CR.write_page(d, f"{i:04d}", (["а"], {"size": [9, 9], "boxes": [[0, 0, 9, 9]]}))
        CR.finish(d, model="м.pt", engine="parseq", script="cyrillic", device="cpu",
                  case_dir=d, case_key="ТЕСТ 1-1-1", base_run="проба")


def test_several_workers_write_one_voice_meta(tmp_path: Path) -> None:
    """🪤 #105: спільний `_htr_meta.json.tmp` — один шард забирав файл в іншого, і той падав."""
    import multiprocessing as mp

    out = tmp_path / "проба-cells"
    out.mkdir()
    gate = tmp_path / "gate"
    ctx = mp.get_context("spawn")
    ps = [ctx.Process(target=_finish_in_a_process, args=(str(out), k, 4, str(gate)))
          for k in range(4)]
    for p in ps:
        p.start()
    gate.touch()
    for p in ps:
        p.join(90)
    assert [p.exitcode for p in ps] == [0] * 4
    meta = json.loads((out / "_htr_meta.json").read_text(encoding="utf-8"))
    assert len(meta["pages"]) == 40
    assert not list(out.glob("*.tmp"))


def test_a_page_finished_while_the_meta_was_read_is_not_lost(tmp_path: Path, monkeypatch) -> None:
    """Сусід дописав сторінку, доки цей шард збирав мету: старіша мета поверх повної не лишається."""
    from nyshporka.htr import cells_read as CR

    args = dict(model="м.pt", engine="parseq", script="cyrillic", device="cpu",
                case_dir=tmp_path, case_key="", base_run="проба")
    page = (["а"], {"size": [9, 9], "boxes": [[0, 0, 9, 9]]})
    CR.write_page(tmp_path, "0001", page)
    real, calls = CR._meta_from_disk, []

    def slow(*a):
        got = real(*a)
        if not calls:
            CR.write_page(tmp_path, "0002", page)
        calls.append(1)
        return got

    monkeypatch.setattr(CR, "_meta_from_disk", slow)
    meta = CR.finish(tmp_path, **args)
    assert len(calls) == 2 and sorted(meta["pages"]) == ["0001.jpg", "0002.jpg"]
    assert json.loads((tmp_path / "_htr_meta.json").read_text(encoding="utf-8")) == meta
