"""🧰 Дії над текстом поверх стору: контекст, кроп, голоси, покриття, картка.

Усе на одній вигаданій справі з двома голосами, кадром і геометрією — щоб
кожна дія читала зі стору, а кроп різав саме той рядок, який назвали.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

runner = CliRunner()

LINES = ["Кто совершалъ", "Священникъ Петръ", "Іоаннъ Ивановъ Коваль-",
         "пономъ Гри", "горіемъ и зпа", "ломщикомъ", "Волошинымъ",
         "Священникъ Пе", "тръ Гончаръ", "скій съ діакономъ",
         "скій по невѣстѣ села", "Вербки крестьяне",
         "Іоаннъ Ефимовъ Лѣновый", "подпись свидѣтелей", "и поручителей"]
BOXES = [[400, 970, 760, 1050], [340, 1190, 810, 1260], [345, 1380, 1900, 1450],
         [345, 1500, 800, 1560], [340, 1580, 820, 1640], [343, 1660, 790, 1720],
         [348, 1770, 810, 1830], [345, 2110, 830, 2170], [353, 2200, 810, 2260],
         [348, 2270, 820, 2330], [848, 1490, 1840, 1550], [848, 1570, 1860, 1630],
         [853, 1640, 1870, 1700], [2005, 890, 2510, 950], [2020, 1010, 2450, 1070]]


@pytest.fixture
def space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from PIL import Image

    from nyshporka.core import workspace as W

    (tmp_path / "nyshporka.toml").write_text("[workspace]\nschema = 1\n", encoding="utf-8")
    W.reset()
    W.use(W.Workspace(root=tmp_path, name="тест", origin="test"))
    case_dir = tmp_path / "data" / "raw" / "проба" / "spr-1"
    case_dir.mkdir(parents=True)
    # кадр більший за геометрію (3000×4500 у рушія → 6000×9000 на диску)
    Image.new("RGB", (6000, 9000), "white").save(case_dir / "0004.jpg", quality=50)
    for run, model, second in (("проба", "pysar_cyr_v17.pt", False),
                               ("проба-diak_v4", "diak_cyr_v4.mlmodel", True)):
        d = tmp_path / "reports" / "htr" / run
        d.mkdir(parents=True)
        lines = list(LINES)
        if second:
            lines[2] = "Іоаннъ Ивановъ Ковач-"      # другий голос читає інакше
        (d / "0004.txt").write_text(chr(10).join(lines) + chr(10), encoding="utf-8")
        if not second:
            (d / "0004.lines.json").write_text(
                json.dumps({"size": [3000, 4500], "boxes": BOXES}), encoding="utf-8")
        (d / "_htr_meta.json").write_text(json.dumps({
            "model": model, "script": "cyrillic", "case_dir": str(case_dir),
            "pages": {"0004.jpg": {"lines": len(lines), "orient": 0}},
        }), encoding="utf-8")

    from nyshporka import htr_store as S

    monkeypatch.setattr(S, "case_base", lambda: tmp_path)
    monkeypatch.setattr(S, "htr_root", lambda: tmp_path / "reports" / "htr")
    S._CACHE.clear()
    S._RUNS_CACHE = None
    from nyshporka.search import store as ST

    list(ST.ensure_all(["проба", "проба-diak_v4"]))
    yield tmp_path
    W.reset()


def test_ctx_reads_the_page_with_both_voices_and_geometry(space: Path) -> None:
    from nyshporka.search import textops as T

    got = T.ctx("проба", "4", 3, window=1)
    assert not got.get("error"), got
    assert got["page"] == "0004.jpg" and got["lines_total"] == 15
    assert [v["voice"] for v in got["voices"]] == ["pysar", "diak"]
    assert got["aligned"]
    nos = [it["no"] for it in got["window"]]
    assert nos == [2, 3, 4]
    mid = got["window"][1]
    assert mid.get("mark") == "»" and mid["text"].endswith("Коваль-")
    assert mid["voices"]["diak"].endswith("Ковач-")
    # геометрія: за рядком 3 на аркуші йде 11, хоч у файлі він восьмий після
    assert got["geo_next"] == 11 and mid["geo_next"] == 11
    full = T.ctx("проба", "0004.jpg", None)
    assert len(full["window"]) == 15


def test_crop_cuts_the_named_line_with_its_geometric_successor(space: Path) -> None:
    from PIL import Image

    from nyshporka.search import textops as T

    out = space / "crop.png"
    got = T.crop("проба", "4", 3, out=out)
    assert not got.get("error"), got
    assert got["next"] == 11 and got["scale_k"] == 2.0
    with Image.open(out) as im:
        size = (im.width, im.height)
    # рамки 3 (345..1900 × 1380..1450) і 11 (848..1840 × 1490..1550) + pad 12, ×2
    assert got["box"] == [666, 2736, 3824, 3124]
    assert size == (3158, 388)
    assert got["text"].endswith("Коваль") and got["next_text"].startswith("скій")
    wide = T.crop("проба", "4", 1, with_next=False, wide=True, out=space / "w.png")
    assert wide["box"][0] == 0 and wide["box"][2] == 6000


def test_crop_does_not_glue_a_file_successor_that_stands_far_away(space: Path) -> None:
    from nyshporka.search import textops as T

    # рядок 1 (970..1050) і рядок 2 (1190..1260): щілина 140 при висоті 80 —
    # у кроп іде лише рамка рядка 1, а номер і текст сусіда лишаються для картки
    got = T.crop("проба", "4", 1, out=space / "far.png")
    assert not got.get("error"), got
    assert got["next"] == 2 and got["next_text"]
    assert got["joined"] == [1]
    assert got["box"] == [776, 1916, 1544, 2124]
    near = T.crop("проба", "4", 3, out=space / "near.png")
    assert near["joined"] == [3, 11]


def test_voices_marks_agreement_per_line(space: Path) -> None:
    from nyshporka.search import textops as T

    got = T.voices("проба", "0004", lines=(1, 4))
    assert not got.get("error"), got
    assert got["voices"] == ["pysar", "diak"] and got["aligned"]
    by_no = {it["no"]: it for it in got["lines"]}
    assert by_no[1]["agree"] and by_no[1]["sim"] == 100.0
    assert by_no[3]["sim"] is not None and by_no[3]["sim"] < 100
    assert got["agree"] + got["disagree"] == 4


def test_whatis_and_coverage_answer_without_a_registry(space: Path) -> None:
    from nyshporka.search import textops as T

    card = T.whatis("проба")
    assert [r["run"] for r in card["runs"]] == ["проба", "проба-diak_v4"]
    assert card["runs"][0]["in_store"] and card["runs"][0]["pages"] == 1
    words = dict(card["top_words"])
    assert "Вербки" in words or "Волошинымъ" in words
    cov = T.coverage("проба")
    # Реєстру справ у цьому просторі немає — але шлях модуля реєстру заморожений
    # на рівні імпорту, і сусідній тест міг лишити там свій. Тому перевіряється
    # форма відповіді, а не число: покриття відповідає, а не падає.
    assert isinstance(cov["cases"], list) and "total" in cov


def test_cli_ctx_and_crop_print_and_json(space: Path) -> None:
    from nyshporka.cli import app

    res = runner.invoke(app, ["text", "ctx", "проба", "4", "--line", "3", "--json"])
    assert res.exit_code == 0, res.output
    got = json.loads(res.output)
    assert got["ok"] and got["data"]["geo_next"] == 11
    res = runner.invoke(app, ["text", "ctx", "проба", "4", "--line", "3"])
    assert res.exit_code == 0, res.output
    assert "Коваль-" in res.output and "diak:" in res.output
    res = runner.invoke(app, ["text", "crop", "проба", "4", "3", "--out",
                              str(space / "c.png"), "--json"])
    assert res.exit_code == 0, res.output
    assert (space / "c.png").is_file()
    res = runner.invoke(app, ["text", "voices", "проба", "4", "--lines", "1-3", "--diff"])
    assert res.exit_code == 0, res.output
    assert "≠" in res.output


def test_find_prints_the_ledger_even_on_zero(space: Path) -> None:
    """🔴 Нуль без знаменника не є результатом: журнал друкується завжди."""
    from nyshporka.cli import app
    from nyshporka.search import textops as T

    got = T.find("Ковальскій", "проба", thresh=78, limit=10)
    assert not got.get("error"), got
    assert got["hits"], "фікстура беззмістовна: прізвище не знайшлось"
    led = got["ledger"]
    ids = {ch["id"]: ch for ch in led["channels"]}
    assert ids["surname"]["ran"] and ids["surname"]["hits"] >= 1
    # якорі: справа без ключа й років — канал мовчить, і причина названа
    assert not ids["anchor"]["ran"] and ids["anchor"]["why"]
    # прогін без ключа справи — область рівно один прогін, і журнал каже про один
    assert led["in_store"] == 1 and led["runs"] == 1
    assert led["voices"] == ["pysar"]

    zero = T.find("Шевченко", "проба", thresh=78, limit=10)
    assert not zero.get("error") and zero["hits"] == []
    assert zero["ledger"]["channels"][0]["hits"] == 0

    res = runner.invoke(app, ["text", "find", "Шевченко", "--case", "проба"])
    assert res.exit_code == 0, res.output
    assert "знаменник:" in res.output and "канали:" in res.output
    assert "не знайшлось" in res.output


def test_whole_stems_drop_fragments_of_a_split_surname() -> None:
    from nyshporka.search.store import whole_stems

    keep, dropped = whole_stems(["kovalskii", "koval-", "skii", "koval- skii", "kovalskogo"])
    assert keep == ["kovalskii", "kovalskogo"]
    assert set(dropped) == {"koval-", "skii", "koval- skii"}



@pytest.fixture
def case_space(space: Path) -> Path:
    """Той самий простір, але справа має ключ і бібліотеку — вердикти є куди класти."""
    import shutil

    from nyshporka import htr_store as S

    case_dir = space / "data" / "raw" / "dahmo_315" / "spr-8433"
    case_dir.mkdir(parents=True)
    shutil.copy(space / "data" / "raw" / "проба" / "spr-1" / "0004.jpg", case_dir / "0004.jpg")
    (case_dir / "_source.json").write_text(json.dumps({
        "shifra": "ДАХмО 315-1-8433", "repo": "DAHMO", "fond": "315",
        "opys": "1", "spr": "8433"}, ensure_ascii=False), encoding="utf-8")
    from nyshporka.library import build_library, write_library
    write_library(build_library())
    for run in ("проба", "проба-diak_v4"):
        mp = space / "reports" / "htr" / run / "_htr_meta.json"
        meta = json.loads(mp.read_text(encoding="utf-8"))
        meta["case_key"] = "DAHMO/315/8433"
        meta["case_dir"] = str(case_dir)
        mp.write_text(json.dumps(meta), encoding="utf-8")
    S._CACHE.clear()
    S._RUNS_CACHE = None
    from nyshporka.search import store as ST

    list(ST.ensure_all(["проба", "проба-diak_v4"]))
    return space


def test_sheet_renders_cards_with_crops_and_verdict_fields(case_space: Path) -> None:
    from nyshporka.search import textops as T

    out = case_space / "sheet.html"
    got = T.sheet("Ковальскій", "DAHMO/315/8433", limit=10, crops=5, out=out)
    assert not got.get("error"), got
    assert got["cards"] >= 1 and got["crops"] >= 1
    html_doc = out.read_text(encoding="utf-8")
    assert "data:image/jpeg;base64," in html_doc
    assert '<select><option value="">—</option>' in html_doc
    assert "наш рід" in html_doc and "не прізвище" in html_doc
    assert 'data-run="проба"' in html_doc and "2-й голос" in html_doc
    # вердикт «наш рід» ніде не проставлений наперед
    assert 'value="hit" selected' not in html_doc



def test_voice_page_missing_from_its_meta_takes_frame_from_base_run(
        case_space: Path) -> None:
    """Відгук №38: мета голосу неповна (пакет ДАЧО 679-1-101: 183 записи на 1117
    сторінок). Сторінка без запису бере ім'я кадру й скан у базового прогону,
    і гортач по голосу дає кроп, а не «кропу немає»."""
    from nyshporka import htr_store as S
    from nyshporka.search import store as ST
    from nyshporka.search import textops as T

    mp = case_space / "reports" / "htr" / "проба-diak_v4" / "_htr_meta.json"
    meta = json.loads(mp.read_text(encoding="utf-8"))
    meta["pages"] = {}
    mp.write_text(json.dumps(meta), encoding="utf-8")
    S._CACHE.clear()
    S._RUNS_CACHE = None
    assert S.voice_base("проба-diak_v4") == "проба"
    assert S.stem_pages("проба-diak_v4")["0004"] == "0004.jpg"
    got = S.resolve_scan_how("проба-diak_v4", "0004.jpg")
    assert got is not None and got[0].name == "0004.jpg"
    list(ST.ensure_all(["проба-diak_v4"], force=True))
    res = T.sheet("Ковальскій", "", limit=10, crops=5, out=case_space / "v.html",
                  run="проба-diak_v4")
    assert not res.get("error"), res
    assert res["cards"] >= 1 and res["crops"] >= 1

def test_sheet_folds_a_page_already_in_the_page_store(case_space: Path) -> None:
    """Аркуш, уже занесений оком із цим прізвищем, іде в «уже відоме» згорнутим
    і без кропу; `triage=False` повертає старий вигляд — усі картки підряд."""
    from nyshporka.pagestore import store as PS
    from nyshporka.pagestore.models import PageNote
    from nyshporka.search import textops as T

    ref = PS.resolve_case("DAHMO/315/8433")
    PS.annotate_pages(ref, [PageNote(scan="0004.jpg", page_type="mixed",
                                     surnames=["Ковальскій"], comment="бачили оком")])
    out = case_space / "sheet.html"
    got = T.sheet("Ковальскій", "DAHMO/315/8433", limit=10, crops=5, out=out)
    assert not got.get("error"), got
    assert got["triage"]["known"] == got["cards"] >= 1 and got["crops"] == 0
    html_doc = out.read_text(encoding="utf-8")
    assert '<details class="grp"><summary>уже відоме' in html_doc
    assert "аркуш уже у сховищі сторінок" in html_doc

    plain = T.sheet("Ковальскій", "DAHMO/315/8433", limit=10, crops=5, out=out,
                    triage=False)
    assert plain["triage"] == {} and plain["crops"] >= 1
    assert "<details" not in out.read_text(encoding="utf-8")


def test_sheet_cards_link_to_their_whole_page_in_the_app(case_space: Path) -> None:
    """🔴 Кроп не показує, чий це запис, — лише цілий аркуш. Скан у файл не
    вбудовується (сорок карток по ~1 МБ), тож картка веде в `nysh serve` на ту
    саму сторінку й той самий рядок. Номер у застосунку рахується з нуля."""
    import re
    from urllib.parse import parse_qs, unquote

    from nyshporka.search import textops as T

    out = case_space / "sheet.html"
    got = T.sheet("Ковальскій", "DAHMO/315/8433", limit=10, crops=0, out=out,
                  serve_port=9123)
    assert not got.get("error"), got
    html_doc = out.read_text(encoding="utf-8")
    cards = re.findall(r'<section class="card"[^>]*data-run="([^"]*)"\s*data-page="([^"]*)"'
                       r' data-line="(\d+)">.*?href="([^"]*)"', html_doc, flags=re.S)
    assert cards and len(cards) == got["cards"], "не кожна картка має посилання"
    for run, page, line, href in cards:
        href = href.replace("&amp;", "&")
        assert href.startswith("http://127.0.0.1:9123/#view?"), href
        q = parse_qs(href.split("?", 1)[1])
        assert unquote(q["run"][0]) == run and q["page"][0] == page
        assert int(q["line"][0]) == int(line) - 1 and q["full"] == ["1"]


def test_sheet_default_port_is_the_serve_port() -> None:
    from nyshporka.daemon.app import DEFAULT_PORT
    from nyshporka.search.textops import SERVE_PORT

    assert SERVE_PORT == DEFAULT_PORT


def test_verdicts_go_to_the_page_store_including_negatives(case_space: Path) -> None:
    from nyshporka.pagestore import store as PS
    from nyshporka.search import textops as T

    rows = [
        {"run": "проба", "page": "0004.jpg", "line_no": 3, "verdict": "hit",
         "surname": "Ковальскій", "note": "розворот", "source": "sheet"},
        {"run": "проба", "page": "0004.jpg", "line_no": 12, "verdict": "noise", "note": ""},
        {"run": "проба", "page": "0004.jpg", "line_no": 1, "verdict": "щось", "note": ""},
    ]
    f = case_space / "v.json"
    f.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    got = T.verdicts_import(f, "DAHMO/315/8433", q="Ковальскій")
    assert not got.get("error"), got
    assert got["imported"] == 2 and got["by_verdict"] == {"hit": 1, "noise": 1}
    assert len(got["bad"]) == 1
    st = PS.case_status(PS.resolve_case("DAHMO/315/8433"), scans=["0004.jpg"])
    page = st["scans"][0]
    assert page["noted"] and page["status"] == "partial" and page["surnames_n"] == 1
    # журнал вердиктів: гортач наступного разу покаже, що вже судили
    known = T.verdicts_load("DAHMO/315/8433")
    assert known["проба|0004.jpg|3"]["verdict"] == "hit"
    assert known["проба|0004.jpg|12"]["verdict"] == "noise"
    # повторний гортач підхоплює вердикт у картку
    out = case_space / "sheet2.html"
    T.sheet("Ковальскій", "DAHMO/315/8433", limit=10, crops=0, out=out)
    assert 'value="hit" selected' in out.read_text(encoding="utf-8")


def test_cli_sheet_and_verdicts(case_space: Path) -> None:
    from nyshporka.cli import app

    out = case_space / "s.html"
    res = runner.invoke(app, ["text", "sheet", "Ковальскій", "--case", "DAHMO/315/8433",
                              "--crops", "0", "--out", str(out), "--json"])
    assert res.exit_code == 0, res.output
    assert out.is_file()
    f = case_space / "v2.json"
    f.write_text(json.dumps([{"run": "проба", "page": "0004.jpg", "line_no": 3,
                              "verdict": "unreadable", "note": "", "surname": ""}]),
                 encoding="utf-8")
    res = runner.invoke(app, ["text", "verdicts", str(f), "--case", "DAHMO/315/8433"])
    assert res.exit_code == 0, res.output
    assert "занесено 1" in res.output



def test_grep_layers_reads_canon_opys_and_notes_without_the_run_tree(space: Path) -> None:
    from nyshporka.cli import app
    from nyshporka.search import textops as T

    (space / "data" / "canonical" / "persons").mkdir(parents=True)
    (space / "data" / "canonical" / "persons" / "P-koval.md").write_text(
        "---\nid: P-koval\n---\nІван Ковальскій, син Петра\n", encoding="utf-8")
    reg = space / "data" / "raw" / "dahmo_315" / "registry"
    reg.mkdir(parents=True)
    (reg / "archium.tsv").write_text("315-1-8433\tМетрична книга, с. Ковалівка, Ковальського приходу\n", encoding="utf-8")
    (space / "reports" / "research").mkdir(parents=True)
    (space / "reports" / "research" / "KOVAL.md").write_text(
        "# Ковальські\n\nГіпотеза про Ковальских закрита.\n", encoding="utf-8")
    # тека прогонів під reports/ — шар нотаток її не торкається
    (space / "reports" / "htr" / "чужа").mkdir(parents=True, exist_ok=True)
    (space / "reports" / "htr" / "чужа" / "note.md").write_text("Ковальскій у прогоні",
                                                                encoding="utf-8")
    got = T.grep_layers(r"Коваль", ["canon", "opys", "notes"], limit=50)
    layers = {h["layer"] for h in got["hits"]}
    assert layers == {"canon", "opys", "notes"}
    assert got["layers"]["notes"]["files"] == 1 and got["layers"]["canon"]["hits"] == 1
    assert not any("htr" in h["file"] for h in got["hits"])

    res = runner.invoke(app, ["text", "grep", "Коваль", "--where", "all", "--json"])
    assert res.exit_code == 0, res.output
    data = json.loads(res.output)["data"]
    assert data["layers"]["total"] == 4 and data["total"] >= 1
    res = runner.invoke(app, ["text", "grep", "Шевченко", "--where", "canon,notes"])
    assert res.exit_code == 0, res.output
    assert "не знайшлось" in res.output and "canon 1" in res.output



# ── правки за рецензіями 08.09 ───────────────────────────────────────────────
def test_literals_never_narrow_below_the_regex() -> None:
    """🔴 Найгірший клас: передфільтр відсіює рядок, який регекс мав би знайти."""
    from nyshporka.search.store import literals_of

    # група з альтернативою не дає жодного обов'язкового літерала
    assert literals_of(r"(Ков|Кав)аль") == ["аль"] or literals_of(r"(Ков|Кав)аль") is None
    assert literals_of(r"(?:Ковалевск|Ковальск)") is None
    # група з квантифікатором — теж необов'язкова
    assert literals_of(r"(Коваль)?инск") == ["инск"]
    assert literals_of(r"Ков(аль|ал)инск") == ["инск"]
    # звичайні гілки — як були
    assert literals_of(r"Дол[иіе]щ|Дал[иі]щ") == ["Дол", "Дал"]
    assert literals_of(r"Липовень?к") == ["Липовен"]


def test_grep_with_a_literal_too_short_after_norm_scans_everything(space: Path) -> None:
    from nyshporka.search import store as ST

    list(ST.ensure_all(["проба"]))
    got = ST.grep(r"ськ|Коваль", ["проба"])
    assert not got["prefiltered"] and got["literal_pages"] is None
    assert got["total"] >= 1


def test_whole_stems_never_drop_what_the_person_typed() -> None:
    from nyshporka.search.store import whole_stems

    keep, dropped = whole_stems(["anna", "gana", "ganna"], keep=["anna"])
    assert "anna" in keep and "ganna" in keep
    keep, dropped = whole_stems(["kovalskii", "alskii", "koval-"], keep=["kovalskii"])
    assert keep == ["kovalskii"] and set(dropped) == {"alskii", "koval-"}


def test_short_stems_get_single_grams_in_the_prefilter() -> None:
    from nyshporka.search.store import match_expr

    expr = match_expr(["kovalskii"])                     # область: голі триграми
    assert '"kov"' in expr and '("' not in expr
    wide = match_expr(["kovalskii"], wide=True)          # корпус: короткому — і грами
    assert '"kova"' in wide and '("' in wide
    long = match_expr(["kovalevskiego"], wide=True)
    assert '("' in long and '"koval"' not in long.replace('("', "")  # лише пари


def test_anchor_names_with_apostrophe_or_hyphen_survive() -> None:
    from nyshporka.search.anchors import _clean_anchor

    assert _clean_anchor("В'ячеслав", ()) == "В'ячеслав"
    assert _clean_anchor("Марія-Анна", ()) == "Марія-Анна"
    assert _clean_anchor("митроп.", ()) == ""
    assert _clean_anchor("Ковальскій", ("koval",)) == ""


def test_cloud_slot_dir_does_not_make_foreign_runs_siblings(space: Path) -> None:
    """Хмарний раннер перевикористовує `/tmp/htrcase/pages_dl_N` між справами.

    Однакова тимчасова тека в мети — не спільні кадри: картка справи не має
    підтягувати чужі книги, що читались у тому самому слоті (28.09.2026:
    під ДАХмО 315-1-10117 висіли опис ІР НБУВ і книга костелу).
    """
    from nyshporka import htr_store as S
    from nyshporka.search import textops as T

    slot = "/tmp/htrcase/pages_dl_11"
    for run, key in (("чужа-справа", "DAHMO/315/10117"), ("опис-бібліотеки", "")):
        d = space / "reports" / "htr" / run
        d.mkdir(parents=True)
        (d / "0001.txt").write_text("рядок\n", encoding="utf-8")
        (d / "_htr_meta.json").write_text(json.dumps({
            "model": "pysar_cyr_v17.pt", "script": "cyrillic", "case_dir": slot,
            "case_key": key, "pages": {"0001.jpg": {"lines": 1, "orient": 0}},
        }), encoding="utf-8")
    S._CACHE.clear()
    S._RUNS_CACHE = None

    assert S.frames_dir_key(slot) == ""
    names = [r["name"] for r in T.scope_runs("чужа-справа")["rows"]]
    assert names == ["чужа-справа"], names
    # а два голоси справи в просторі лишаються побратимами
    local = [r["name"] for r in T.scope_runs("проба")["rows"]]
    assert set(local) == {"проба", "проба-diak_v4"}, local


def test_crop_borrows_geometry_size_from_the_base_run(space: Path) -> None:
    """Голос Дяка без `.lines.json` ріже за рамками й розміром побратима."""
    from nyshporka.search import textops as T

    got = T.crop("проба-diak_v4", "4", 3, out=space / "d.png")
    assert not got.get("error"), got
    assert got["scale_k"] == 2.0 and got["next"] == 11


def test_verdicts_keep_page_type_and_require_a_human_for_surname_verdicts(case_space: Path) -> None:
    from nyshporka.pagestore import store as PS
    from nyshporka.pagestore.models import PageNote
    from nyshporka.search import textops as T

    ref = PS.resolve_case("DAHMO/315/8433")
    PS.annotate_pages(ref, [PageNote(scan="0004.jpg", page_type="birth", surnames=["Гончаръ"],
                                     status="partial", method="visual")])
    rows = [
        {"run": "проба", "page": "0004.jpg", "line_no": 3, "verdict": "hit",
         "surname": "Ковальскій", "note": "", "source": "sheet"},
        {"run": "проба", "page": "0004.jpg", "line_no": 7, "verdict": "other-surname",
         "surname": "", "note": "агент без гортача"},
        {"run": "проба", "page": "0004.jpg", "line_no": 12, "verdict": "noise", "note": ""},
    ]
    f = case_space / "v3.json"
    f.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    got = T.verdicts_import(f, "DAHMO/315/8433", q="Ковальскій")
    assert not got.get("error"), got
    assert got["imported"] == 2 and len(got["bad"]) == 1
    assert "виносить людина" in got["bad"][0]
    st = PS.case_status(ref, scans=["0004.jpg"])["scans"][0]
    assert st["page_type"] == "birth" and st["surnames_n"] == 2



# ── правки за другим раундом рецензій 08.09 ──────────────────────────────────
def test_literals_ignore_lookaround_comments_and_named_groups() -> None:
    from nyshporka.search.store import literals_of

    assert literals_of(r"(?!Ковалев)Ков\w+") == ["Ков"]
    assert literals_of(r"Ков(?#коментар)аль") in (["Ков"], ["аль"])
    assert literals_of(r"(?P<surname>Ковал)ь") == ["Ковал"] or literals_of(r"(?P<surname>Ковал)ь") == ["ь"] or literals_of(r"(?P<surname>Ковал)ь") is None
    assert literals_of(r"(?:Коваль)ск") == ["Коваль"]
    assert literals_of(r"Ков(?<!аль)ск") is None or "аль" not in (literals_of(r"Ков(?<!аль)ск") or [])


def test_grep_latin_literal_cut_inside_a_digraph_still_finds_the_line(space: Path) -> None:
    from nyshporka.search import store as ST

    run = space / "reports" / "htr" / "проба"
    (run / "0005.txt").write_text("Jan Kowalszczynski z zona\n", encoding="utf-8")
    meta = json.loads((run / "_htr_meta.json").read_text(encoding="utf-8"))
    meta["pages"]["0005.jpg"] = {"lines": 1}
    (run / "_htr_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    list(ST.ensure_all(["проба"]))
    got = ST.grep(r"Kowal[sś]zczynski", ["проба"])
    assert got["total"] == 1, got


def test_grep_does_not_count_a_stale_run_as_covered(space: Path) -> None:
    from nyshporka.search import store as ST

    list(ST.ensure_all(["проба"]))
    run = space / "reports" / "htr" / "проба"
    (run / "0006.txt").write_text("Новий Ковальскій\n", encoding="utf-8")
    meta = json.loads((run / "_htr_meta.json").read_text(encoding="utf-8"))
    meta["pages"]["0006.jpg"] = {"lines": 1}
    (run / "_htr_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    got = ST.grep(r"Коваль", ["проба"])
    assert got["runs"] == 0 and got["unindexed"] == 1


def test_crop_refuses_borrowed_frames_of_another_segmentation(space: Path) -> None:
    from nyshporka import htr_store as S
    from nyshporka.search import store as ST
    from nyshporka.search import textops as T

    d = space / "reports" / "htr" / "проба-skryba_v6"
    d.mkdir(parents=True)
    (d / "0004.txt").write_text("перший\nІоаннъ Ковальскій\nтретій\n", encoding="utf-8")
    meta = json.loads((space / "reports" / "htr" / "проба" / "_htr_meta.json").read_text(encoding="utf-8"))
    meta.update({"model": "skryba_f792_v6.mlmodel", "script": "latin",
                 "pages": {"0004.jpg": {"lines": 3, "orient": 0}}})
    (d / "_htr_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    S._RUNS_CACHE = None
    list(ST.ensure_all(["проба-skryba_v6"]))
    got = T.crop("проба-skryba_v6", "4", 2, out=space / "x.png")
    assert got.get("error") and "нарізку" in got["error"]


def test_verdict_lands_under_the_existing_page_key(case_space: Path) -> None:
    from nyshporka.pagestore import store as PS
    from nyshporka.pagestore.models import PageNote
    from nyshporka.search import textops as T

    ref = PS.resolve_case("DAHMO/315/8433")
    # Унікальне ім'я аркуша: шлях сховища заморожений на рівні імпорту, і сусідні
    # тести лишають там свої «0004».
    PS.annotate_pages(ref, [PageNote(scan="0077", page_type="birth", surnames=["Гончаръ"],
                                     status="full", method="visual")])
    f = case_space / "v4.json"
    f.write_text(json.dumps([{"run": "проба", "page": "0077.jpg", "line_no": 12,
                              "verdict": "noise", "note": ""}]), encoding="utf-8")
    got = T.verdicts_import(f, "DAHMO/315/8433")
    assert got["imported"] == 1
    pages = PS.load_case(ref).pages
    assert "0077" in pages and "0077.jpg" not in pages
    assert pages["0077"].page_type == "birth"


def test_runs_cache_sees_a_meta_edited_in_place(space: Path) -> None:
    from nyshporka import htr_store as S

    rows = S.list_cases()
    assert rows and rows[0]["case_key"] == ""
    mp = space / "reports" / "htr" / "проба" / "_htr_meta.json"
    meta = json.loads(mp.read_text(encoding="utf-8"))
    meta["case_key"] = "DAHMO/315/1"
    mp.write_text(json.dumps(meta), encoding="utf-8")   # на місці, без tmp+replace
    S._RUNS_CACHE = None
    rows = S.list_cases()
    assert rows[0]["case_key"] == "DAHMO/315/1"


def test_find_does_not_pull_profile_forms_for_a_lookalike_query(space: Path) -> None:
    from nyshporka.search import textops as T

    assert not T._query_is_profile("Шевченко")



# ── правки за третім раундом рецензій 08.09 ──────────────────────────────────
def test_find_page_tells_a_and_b_sides_of_a_spread_apart(space: Path) -> None:
    from nyshporka.search import store as ST
    from nyshporka.search import textops as T

    d = space / "reports" / "htr" / "розворот"
    d.mkdir(parents=True)
    (d / "0001a.txt").write_text("лівий аркуш\n", encoding="utf-8")
    (d / "0001b.txt").write_text("правий аркуш Ковальскій\n", encoding="utf-8")
    meta = json.loads((space / "reports" / "htr" / "проба" / "_htr_meta.json").read_text(encoding="utf-8"))
    meta["pages"] = {"0001a.jpg": {"lines": 1}, "0001b.jpg": {"lines": 1}}
    (d / "_htr_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    list(ST.ensure_all(["розворот"]))
    conn = ST.connect(readonly=True)
    try:
        assert T.find_page(conn, "розворот", "0001b") == "0001b.jpg"
        assert T.find_page(conn, "розворот", "1B.jpg") == "0001b.jpg"
        assert T.find_page(conn, "розворот", "1") == "0001a.jpg"
        assert T.find_page(conn, "розворот", "0001c") is None
    finally:
        conn.close()


def test_a_store_of_a_foreign_schema_answers_in_words_not_a_traceback(space: Path) -> None:
    import sqlite3

    from nyshporka.search import store as ST
    from nyshporka.search import textops as T

    list(ST.ensure_all(["проба"]))
    raw = sqlite3.connect(ST.path())
    raw.execute("update meta set value='1' where key='schema'")
    raw.commit()
    raw.close()
    assert ST.is_fresh("проба") is False
    for got in (T.ctx("проба", "4", line=3), T.voices("проба", "4"),
                T.crop("проба", "4", 3, out=space / "y.png")):
        assert got.get("error") and "схемою" in got["error"], got


def test_a_run_without_texts_is_not_counted_as_covered(space: Path) -> None:
    from nyshporka.search import store as ST

    d = space / "reports" / "htr" / "пусто"
    d.mkdir(parents=True)
    (d / "_htr_meta.json").write_text(json.dumps({"model": "pysar_cyr_v17.pt", "pages": {}}),
                                      encoding="utf-8")
    assert list(ST.ensure_all(["пусто"])) == []
    assert ST.is_fresh("пусто") is False
    got = ST.sweep(["kovalskii"], ["пусто", "проба"], thresh=78, build_budget=0)
    assert got["scanned"] == 1 and got["unindexed"] == 1


def test_profile_gate_accepts_a_spelling_that_carries_the_profile_substring(space: Path) -> None:
    from nyshporka.core import profile as P
    from nyshporka.search import textops as T

    (space / "config").mkdir(exist_ok=True)
    (space / "config" / "research_profile.yaml").write_text(
        "fallback: rid\nprofiles:\n  rid:\n    surname:\n      display: Ковальський\n"
        "      paradigm: adj_skyi\n      stems:\n        uk: Коваль\n"
        "      substrings:\n        - аваль\n", encoding="utf-8")
    P.reset()
    try:
        assert T._query_is_profile("Ковальскій")          # форма профілю
        assert T._query_is_profile("Кавальскій")          # описка з підрядком роду
        assert not T._query_is_profile("Ковалевський")    # сусідній рід без підрядка
        assert not T._query_is_profile("Шевченко")
    finally:
        P.reset()


def test_find_on_a_run_name_searches_and_reports_the_whole_case(case_space: Path) -> None:
    from nyshporka.search import textops as T

    got = T.find("Ковальскій", "проба", thresh=78, limit=10)
    assert not got.get("error"), got
    led = got["ledger"]
    assert led["runs"] == 2 and led["in_store"] == 2
    assert got["case_key"] == "DAHMO/315/1/8433"
    assert {h["name"] for h in got["hits"]} >= {"проба", "проба-diak_v4"}
    ids = {ch["id"]: ch for ch in led["channels"]}
    assert "selfcheck" in ids and "шифр" not in (ids["selfcheck"]["why"] or "")



def test_find_with_run_searches_only_that_voice(case_space: Path) -> None:
    """Відгук №40: `--run` — один голос, без побратимів; журнал це каже."""
    from nyshporka.search import textops as T

    got = T.find("Ковальскій", "", thresh=78, limit=10, run="проба-diak_v4")
    assert not got.get("error"), got
    assert got["ledger"]["runs"] == 1
    assert got["ledger"]["only_run"] == "проба-diak_v4"
    assert {h["name"] for h in got["hits"]} == {"проба-diak_v4"}
    # той самий голос у межах своєї справи — теж
    got = T.find("Ковальскій", "DAHMO/315/8433", limit=10, run="проба-diak_v4")
    assert got["ledger"]["runs"] == 1


def test_find_with_unknown_or_foreign_run_is_an_error(case_space: Path) -> None:
    from nyshporka.search import textops as T

    assert "немає" in T.find("Ковальскій", "", run="нема-такого")["error"]


def test_sheet_with_run_builds_cards_of_one_voice(case_space: Path) -> None:
    from nyshporka.search import textops as T

    got = T.sheet("Ковальскій", "", limit=10, crops=0, out=case_space / "one.html",
                  run="проба-diak_v4")
    assert not got.get("error"), got
    html = (case_space / "one.html").read_text(encoding="utf-8")
    assert "проба-diak_v4" in html

def test_sheet_shows_a_verdict_stored_under_the_page_store_key(case_space: Path) -> None:
    from nyshporka.pagestore import store as PS
    from nyshporka.pagestore.models import PageNote
    from nyshporka.search import textops as T

    ref = PS.resolve_case("DAHMO/315/8433")
    PS.annotate_pages(ref, [PageNote(scan="0004", page_type="birth", surnames=["Гончаръ"],
                                     status="full", method="visual")])
    h = T.find("Ковальскій", "DAHMO/315/8433", limit=10)["hits"][0]
    f = case_space / "v5.json"
    f.write_text(json.dumps([{"run": h["name"], "page": h["page"], "line_no": h["line_no"],
                              "verdict": "noise", "note": ""}]), encoding="utf-8")
    assert T.verdicts_import(f, "DAHMO/315/8433")["imported"] == 1
    out = case_space / "sheet2.html"
    got = T.sheet("Ковальскій", "DAHMO/315/8433", limit=10, crops=0, out=out)
    assert got["known_verdicts"] >= 1, got
    assert 'value="noise" selected' in out.read_text(encoding="utf-8")


def test_runs_list_sees_a_meta_edited_in_place_without_a_reset(space: Path) -> None:
    from nyshporka import htr_store as S

    rows = S.list_cases()
    assert rows and rows[0]["case_key"] == ""
    mp = space / "reports" / "htr" / "проба" / "_htr_meta.json"
    meta = json.loads(mp.read_text(encoding="utf-8"))
    meta["case_key"] = "DAHMO/315/2"
    mp.write_text(json.dumps(meta), encoding="utf-8")   # на місці, кеш процесу НЕ скинуто
    by = {r["name"]: r for r in S.list_cases()}
    assert by["проба"]["case_key"] == "DAHMO/315/2"


def test_new_library_redecorates_rows_without_rereading_metas(space: Path, monkeypatch) -> None:
    """Перезбірка бібліотеки не скидає кеш переліку: шифра й кадри в рядку
    оновлюються, а мету прогону вдруге не читають. Доти кожен `nysh case`
    коштував наступній команді перечитування всіх мет (10+ хв на 11 тис.)."""
    from nyshporka import htr_store as S
    from nyshporka import library as L

    monkeypatch.setattr(L, "describe_case", lambda _p: {"shifra": "ДАХмО 315-1-1", "frames": 5})
    monkeypatch.setattr(S, "_canon_stamp", lambda: ("lib-1", ""))
    S._RUNS_CACHE = None
    row = next(r for r in S.list_cases() if r["name"] == "проба")
    assert (row["shifra"], row["frames"]) == ("ДАХмО 315-1-1", 5)

    def no_meta(_name: str) -> None:
        raise AssertionError("мету перечитано, хоча змінилась лише бібліотека")

    monkeypatch.setattr(S, "load_meta", no_meta)
    monkeypatch.setattr(L, "describe_case", lambda _p: {"shifra": "ДАХмО 315-1-2", "frames": 7})
    monkeypatch.setattr(S, "_canon_stamp", lambda: ("lib-2", ""))
    S._RUNS_CACHE = None
    row = next(r for r in S.list_cases() if r["name"] == "проба")
    assert (row["shifra"], row["frames"]) == ("ДАХмО 315-1-2", 7)



# ── після живого пошуку 08.09: канон у selfcheck, серія як область, кроп ↑ ───
def test_selfcheck_counts_pages_cited_by_the_canon(case_space: Path) -> None:
    from nyshporka.pagestore.store import resolve_case
    from nyshporka.search import selfcheck as SC
    from nyshporka.search import textops as T

    ref = resolve_case("DAHMO/315/8433")
    canon = case_space / "data" / "canonical"
    (canon / "persons").mkdir(parents=True)
    (canon / "sources").mkdir(parents=True)
    (canon / "sources" / "S_TEST_KOVAL_CASE.md").write_text(
        "---\nid: S_TEST_KOVAL_CASE\ntype: archive\ntitle: 'ДАХмО 315-1-8433'\n"
        f"raw_path: {ref.path}/\n---\n\nДжерело.\n", encoding="utf-8")
    (canon / "persons" / "P-koval.md").write_text(
        "---\nid: P-koval\nnames:\n- form: Іван Ковальський\n  lang: uk\n  primary: true\n"
        "  given: Іван\n  surname: Ковальський\nsex: M\nfacts:\n- type: other\n"
        "  value: свідок\n  citations:\n  - source_id: S_TEST_KOVAL_CASE\n"
        "    page: стор. 3\n    confidence: direct\n    accessed: '2026-09-08'\n"
        "    note: ДАХмО 315-1-8433, скан 0004.jpg\n  status: confirmed\n"
        "media:\n- path: data/source/citations/dahmo/d8433_0004.jpg\n  type: document\n"
        "---\n\nСвідок.\n", encoding="utf-8")
    assert SC.canon_pages("Ковальскій", ref, 78) == {"0004"}
    got = T.find("Ковальскій", "DAHMO/315/8433", limit=10)
    sc = got["selfcheck"]
    assert sc["measured"] and sc["canon"] == 1 and sc["found"] == ["0004"], sc


def test_a_fond_or_opys_is_a_scope_too(case_space: Path) -> None:
    from nyshporka import htr_store as S
    from nyshporka.search import textops as T

    sc = S.runs_for_scope("315-1")
    assert sc["kind"] == "cases" and len(sc["rows"]) == 2 and sc["keys"] == ["DAHMO/315/1/8433"]
    assert len(S.runs_for_scope("ДАХмО 315-1")["rows"]) == 2
    with pytest.raises(ValueError):
        S.runs_for_scope("315-10")
    got = T.find("Ковальскій", "315-1", limit=10)
    assert not got.get("error") and got["hits"] and got["ledger"]["runs"] == 2


def test_series_keeps_to_the_archive_named_in_the_query() -> None:
    """🔴 Архів у запиті серії не губиться.

    13.09.2026 «IRNBUV/1» узяв метрику ДАЖО 1-74-42: звірявся лише хвіст із
    цифр, тож серія означала «будь-який фонд 1», а знаменник звучав як відповідь
    про фонд ІР НБУВ. Запит без архіву лишається ширшим, як і був.
    """
    from nyshporka import htr_store as S

    rows = [
        {"name": "a", "shifra": "ЦДІАК 1-1-5", "case_key": "CDIAK/1/5"},
        {"name": "b", "shifra": "ДАЖО 1-74-42", "case_key": "DAZHO/1-74/42"},
        {"name": "c", "shifra": "ЦДІАК 1-2-7", "case_key": ""},   # без ключа — архів із шифри
        {"name": "d", "shifra": "1-3-9", "case_key": ""},          # архів невідомий
    ]

    def names(want: str) -> list[str]:
        return [r["name"] for r in S._series_rows(rows, want)]

    assert names("CDIAK/1") == ["a", "c"]
    assert names("ЦДІАК 1") == ["a", "c"]
    assert names("ДАЖО 1-74") == ["b"]
    assert names("DAZHO/1") == ["b"]
    assert names("1") == ["a", "b", "c", "d"]            # без архіву — як було
    assert names("НЕВІДОМИЙ 1") == []                    # невідомий архів — не «будь-який»


def test_version_suffix_of_a_run_name_is_not_a_fond() -> None:
    """🔴 «…_v11» у імені прогону — версія моделі, а не фонд 11.

    08.12.2026 `text index --case film-004058959-logofet_ro_v11` (прогін, схований
    обліком власників, тож за точним іменем його не видно) розібрався як серія
    «11» без архіву й підставив 22 прогони ЦДІАК ф.11. Серія з роздільником
    («ЦДІАК 11», «11», «ф.315 оп.1») — як і була.
    """
    from nyshporka import htr_store as S

    rows = [
        {"name": "a", "shifra": "ЦДІАК 11-1-15", "case_key": "CDIAK/11/1/15"},
        {"name": "b", "shifra": "ЦДІАК 10-2-3", "case_key": "CDIAK/10/2/3"},
    ]

    def names(want: str) -> list[str]:
        return [r["name"] for r in S._series_rows(rows, want)]

    for run in ("film-004058959-logofet_ro_v11", "film-005598060-diak_v10",
                "op3-spr-214_f11", "anrm_134-op2-spr-119-diak_v10"):
        assert names(run) == [], run
        assert S._series_head(run) == ("", []), run
    assert names("ЦДІАК 11") == ["a"]
    assert names("11") == ["a"]
    assert names("10-2") == ["b"]


def test_series_with_archive_takes_cases_with_worded_shifra(case_space: Path) -> None:
    """🔴 Серія «архів + фонд + опис» береться за ключем справи, а не за хвостом шифри.

    06.10.2026 «ІА 630-1» відмовляла «не розпізнав справу» на 24 прочитаних
    справах: бібліотека пише їхню шифру «ІА ф.630 оп.1 спр.94», хвіст «спр.94»
    не влучав у серію, а до ключа черга не доходила. Справи реєстру опису без
    прогону називаються числом — у знаменник вони не входять.
    """
    from nyshporka import htr_store as S
    from nyshporka import ops as O
    from nyshporka.fonds import registry as R
    from nyshporka.library import build_library, write_library
    from nyshporka.search import textops as T

    d = case_space / "data" / "raw" / "dahmo_315"
    # паспорт — як у справ ІА: шифра словами, справа полем `sprava`
    (d / "spr-8433" / "_source.json").write_text(json.dumps({
        "shifra": "ДАХмО ф.315 оп.1 спр.8433", "fond": 315, "opys": 1,
        "sprava": "8433", "title": "Метричні книги, 1850", "years": "1850"},
        ensure_ascii=False), encoding="utf-8")
    write_library(build_library())
    (d / "f315_opys_merged.tsv").write_text(
        "opys\tspr_int\tspr_letter\ttitle\n1\t8433\t\t\n1\t8434\t\t\n2\t9\t\t\n",
        encoding="utf-8")
    R.invalidate()
    S._CACHE.clear()
    S._RUNS_CACHE = None
    S._canon_case_key.cache_clear()
    assert all(r["shifra"] == "ДАХмО ф.315 оп.1 спр.8433" for r in S.list_cases()), [r["shifra"] for r in S.list_cases()]

    for want in ("ДАХмО 315-1", "DAHMO 315-1", "ДАХмО/315/1"):
        sc = S.runs_for_scope(want)
        assert sc["kind"] == "cases" and len(sc["rows"]) == 2, (want, sc)
        assert sc["keys"] == ["DAHMO/315/1/8433"], want
        assert sc["series"]["listed"] == 2 and sc["series"]["read"] == 1, want
        assert sc["series"]["unread"] == ["DAHMO/315/1/8434"], want

    got = T.find("Ковальскій", "ДАХмО 315-1", limit=10)
    assert not got.get("error") and got["hits"], got.get("error")
    assert got["ledger"]["runs"] == 2 and len(got["ledger"]["cases"]) == 1
    assert got["ledger"]["series"]["unread"] == ["DAHMO/315/1/8434"]
    env = O.call("text.find", {"q": "Ковальскій", "case": "ДАХмО 315-1", "limit": 10})
    assert env.ok, env
    warn = [w for w in env.warnings if w.code == "series_unread"]
    assert warn and "не прочитано тут 1" in warn[0].text, [w.code for w in env.warnings]

    # Опис, у якому нічого не прочитано, — відмова про серію, а не про справу.
    with pytest.raises(ValueError, match="не прочитано жодної справи"):
        S.runs_for_scope("ДАХмО 315-2")


def test_series_without_archive_names_the_archives_it_spans() -> None:
    """Серія без архіву, що влучила в кілька архівів, — відмова з формами серії."""
    from nyshporka import htr_store as S

    rows = [{"name": "a", "shifra": "ЦДІАК 1-1-5", "case_key": "CDIAK/1/1/5"},
            {"name": "b", "shifra": "ДАЖО 1-1-42", "case_key": "DAZHO/1/1/42"}]
    with pytest.raises(ValueError, match="кілька архівів") as e:
        S._series_archive_check("1-1", rows)
    assert "«ЦДІАК 1-1»" in str(e.value) and "«ДАЖО 1-1»" in str(e.value)
    S._series_archive_check("ЦДІАК 1-1", rows)            # з архівом — питання нема
    S._series_archive_check("1-1", rows[:1])              # один архів — питання нема


def test_two_numbers_hint_names_the_series_form(space: Path) -> None:
    """«630-1» лишається відмовою, але підказка називає форму серії з архівом."""
    from nyshporka import htr_store as S

    with pytest.raises(ValueError, match="Два числа неоднозначні") as e:
        S.runs_for_scope("630-1")
    assert "«АРХІВ 630-1»" in str(e.value)


def test_crop_can_take_the_previous_line_for_a_hyphen_tail(space: Path) -> None:
    from nyshporka.search import textops as T

    got = T.crop("проба", "4", 3, with_prev=True, with_next=False, out=space / "p.png")
    assert not got.get("error"), got
    assert got["prev"] == 2 and got["prev_text"] and got["scale"] == 1.0


def test_sheet_says_when_it_cut_the_list(case_space: Path) -> None:
    from nyshporka import ops as O

    env = O.call("text.sheet", {"q": "Ковальскій", "case": "DAHMO/315/8433", "limit": 1,
                                "crops": 0, "out": str(case_space / "s1.html")})
    assert env.ok, env
    assert any(w.code == "cut" for w in env.warnings), [w.code for w in env.warnings]


def test_the_opys_ceiling_is_named_when_it_bites(space: Path,
                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    """Стеля обходу описів мусить називатись, а не мовчки різати вибірку.

    Мовчазне звуження читається як «не знайшлось»: нуль виходить про НАШ
    обхід, а виглядає як нуль про матеріал.
    """
    from nyshporka import ops as O
    from nyshporka.search import textops as T

    d = space / "data" / "derived" / "dahmo_opysy_ocr"
    d.mkdir(parents=True)
    for i in range(5):
        (d / f"{i}.txt").write_text("Ковальскій", encoding="utf-8")
    monkeypatch.setattr(T, "OPYS_FILE_CAP", 2)

    files, cuts = T.layer_files("opys")
    assert len(files) == 2 and cuts and "файлів 5" in cuts[0]

    env = O.call("text.grep", {"pattern": "Коваль", "where": "opys"})
    assert env.ok, env
    assert any(w.code == "layer_cut" for w in env.warnings), [w.code for w in env.warnings]


def test_dir_is_its_own_layer_and_a_missing_path_is_said_out_loud(space: Path) -> None:
    """`--dir` раніше домішувався до нотаток і для решти шарів МОВЧКИ зникав.

    Тепер у нього свій шар зі своїм знаменником, і кожна причина не прочитати
    щось називається: неіснуючий шлях давав рівно нуль без жодного слова.
    """
    from nyshporka import ops as O
    from nyshporka.search import textops as T

    outside = space.parent / "чужа-тека"
    outside.mkdir(exist_ok=True)
    (outside / "нотатка.md").write_text("Ковальскій згадується тут", encoding="utf-8")

    files, notes = T.dir_files([str(outside)])
    assert len(files) == 1 and not notes
    _, notes = T.dir_files([str(space / "нема-такого")])
    assert notes and "не існує" in notes[0]

    # шар канону — той, для якого тека раніше ігнорувалась мовчки
    got = T.grep_layers("Коваль", ["canon"], extra=[str(outside)])
    assert got["layers"]["dir"]["hits"] == 1

    env = O.call("text.grep", {"pattern": "Коваль", "where": "canon",
                               "extra": str(space / "нема-такого")})
    assert env.ok, env
    assert any(w.code == "layer_cut" for w in env.warnings), [w.code for w in env.warnings]


def test_a_crop_taken_by_the_registry_says_so(case_space: Path) -> None:
    """Кроп — приймач ока, і підміна аркуша тут коштує вердикту.

    🔴 Хмарний прогін пише в мету теку орендованого бокса. Після гасіння оренди
    шлях мертвий, кадр добирає резолвер за шифрою — і збіг ІМЕНІ файла ще не є
    збігом кадру. Раніше про це не було ні слова.
    """
    import json as _json

    from nyshporka import htr_store as S
    from nyshporka import ops as O

    mp = case_space / "reports" / "htr" / "проба" / "_htr_meta.json"
    meta = _json.loads(mp.read_text(encoding="utf-8"))
    meta["case_dir"] = "/tmp/htrcase/pages_dl_02"
    mp.write_text(_json.dumps(meta), encoding="utf-8")
    S._CACHE.clear()

    got = S.resolve_scan_how("проба", "0004.jpg")
    assert got is not None and got[2] == "registry"

    env = O.call("text.crop", {"case": "проба", "page": "4", "line": 3,
                               "out": str(case_space / "c.png")})
    assert env.ok, env
    assert any(w.code == "frame_by_registry" for w in env.warnings), \
        [w.code for w in env.warnings]


def test_frames_match_meta_refuses_a_run_whose_frames_are_gone(case_space: Path) -> None:
    """«Кадрів стільки ж» доказом не є — тому три перевірки, і кожна зі своєю
    причиною. Мовчазний False тут був би тим самим мовчазним звуженням."""
    import json as _json

    from nyshporka import htr_store as S

    ok_now, why = S.frames_match_meta("проба")
    assert ok_now, why

    mp = case_space / "reports" / "htr" / "проба" / "_htr_meta.json"
    meta = _json.loads(mp.read_text(encoding="utf-8"))
    meta["case_dir"] = "/tmp/htrcase/pages_dl_02"
    meta["case_key"] = ""
    mp.write_text(_json.dumps(meta), encoding="utf-8")
    S._CACHE.clear()
    S._RUNS_CACHE = None
    bad, why = S.frames_match_meta("проба")
    assert not bad and "кадрів немає" in why, why


def _twin(space: Path, run: str, case_dir: Path, key: str, model: str) -> None:
    d = space / "reports" / "htr" / run
    d.mkdir(parents=True)
    (d / "0001.txt").write_text("рядок\n", encoding="utf-8")
    (d / "_htr_meta.json").write_text(json.dumps({
        "model": model, "script": "cyrillic", "case_dir": str(case_dir),
        "case_key": key, "pages": {"0001.jpg": {"lines": 1, "orient": 0}},
    }), encoding="utf-8")


def test_teka_poza_koreniamy_spravy_tezh_spilni_kadry(space: Path, tmp_path: Path) -> None:
    """Зменшена копія для хмари й стейджинг лежать поза `data/raw`, але це теки
    ЦІЄЇ машини: Писар і Дяк там читали ті самі кадри. Вимога «лише під
    коренями» губила в'юверу другий голос у 59 тек живого простору."""
    from nyshporka import htr_store as S
    from nyshporka.search import textops as T

    copy = tmp_path / "derived" / "cloud" / "frames" / "spr-9"
    copy.mkdir(parents=True)
    _twin(space, "spr-9", copy, "DAHMO/315/9", "pysar_cyr_v17.pt")
    _twin(space, "spr-9-diak_v4", copy, "", "diak_cyr_v4.mlmodel")
    S._CACHE.clear()
    S._RUNS_CACHE = None

    assert S.frames_dir_key(copy) != ""
    names = {r["name"] for r in T.scope_runs("spr-9")["rows"]}
    assert names == {"spr-9", "spr-9-diak_v4"}, names


def test_ta_sama_teka_z_chuzhym_kliuchem_ne_pobratym(space: Path, tmp_path: Path) -> None:
    """Теку стейджингу буває перевикористано під іншу справу: спільна тека, але
    ключі справи суперечать — це не два голоси однієї книги."""
    from nyshporka import htr_store as S
    from nyshporka.search import textops as T

    stage = tmp_path / "stage" / "flat"
    stage.mkdir(parents=True)
    _twin(space, "a-315-8433", stage, "DAHMO/315/8433", "pysar_cyr_v17.pt")
    _twin(space, "b-196-712", stage, "DAHMO/196/712", "diak_cyr_v4.mlmodel")
    S._CACHE.clear()
    S._RUNS_CACHE = None

    assert not S.same_frames(stage, "DAHMO/315/8433", stage, "DAHMO/196/712")
    names = [r["name"] for r in T.scope_runs("a-315-8433")["rows"]]
    assert names == ["a-315-8433"], names


def test_teka_chuzhoho_boksu_ne_oznaka_a_prybranyi_stejdzhynh_oznaka(space: Path) -> None:
    """Хмарний слот і тека чужого Linux-боксу — не доказ спільних кадрів. А
    прибраний стейджинг цієї машини (шлях з літерою диска) — доказ: два голоси
    читали ті самі кадри й після того, як теку прибрали (28.09: 10 пар проти 2)."""
    from nyshporka import htr_store as S

    assert S.frames_dir_key("/tmp/htrcase/pages_dl_11") == ""
    assert S.frames_dir_key("/workspace/frames/spr-1") == ""
    assert S.frames_dir_key("D:/стейджинг/os946_stage") != ""
    assert S.same_frames("D:/стейджинг/x_stage", "", r"d:\стейджинг\x_stage", "CDIAK/224/946")
    assert not S.same_frames("D:/стейджинг/x_stage", "DAHMO/315/1", "D:/стейджинг/x_stage",
                             "CDIAK/224/946")


@pytest.fixture
def bare_space(tmp_path: Path):
    """Лише робочий простір — журналу вердиктів більше нічого не треба."""
    from nyshporka.core import workspace as W

    (tmp_path / "nyshporka.toml").write_text("[workspace]\nschema = 1\n", encoding="utf-8")
    W.reset()
    W.use(W.Workspace(root=tmp_path, name="тест", origin="test"))
    yield tmp_path
    W.reset()


def _verdict(v: str) -> dict[str, dict[str, str]]:
    return {"проба|0004.jpg|3": {"verdict": v, "note": "", "by": "тест"}}


@pytest.mark.parametrize("broken", ["corrupt", "unreadable"])
def test_a_broken_verdicts_journal_is_not_wiped(bare_space: Path, monkeypatch: pytest.MonkeyPatch,
                                                broken: str) -> None:
    """🔴 Аудит 29.09.2026: побитий чи зайнятий у мить читання журнал ставав `{}`,
    і вердикт однієї справи перезаписував вердикти ВСІХ. Тепер запис відмовляє,
    а файл лишається як був."""
    from nyshporka.search import textops as T
    from nyshporka.utils.atomic import CorruptFileError

    p = T._verdicts_path()
    if broken == "corrupt":
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text('{"DAHMO/315/1": {"a|b|1": {"verdict": "hit"}}, зіпсовано',
                     encoding="utf-8")
    else:
        T._verdicts_save("DAHMO/315/1", _verdict("hit"))
        real = Path.read_text

        def fake(self: Path, *a, **kw):  # type: ignore[no-untyped-def]
            if Path(self) == p:
                raise PermissionError(13, "зайнято іншим процесом", str(self))
            return real(self, *a, **kw)

        monkeypatch.setattr(Path, "read_text", fake)
    before = p.read_bytes()
    with pytest.raises(CorruptFileError):
        T._verdicts_save("DAHMO/315/2", _verdict("noise"))
    assert p.read_bytes() == before


def test_verdicts_are_written_under_the_lock_with_a_private_tmp(
        bare_space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Фіксований `verdicts.tmp` два імпорти перетирали одне одному, а без лока
    другий губив записи першого."""
    import os

    from nyshporka.search import textops as T
    from nyshporka.utils import atomic as A

    seen: list[tuple[str, bool]] = []
    real = A._replace

    def spy(tmp: Path, path: Path) -> None:
        seen.append((tmp.name, path.with_name(path.name + ".lock").exists()))
        real(tmp, path)

    monkeypatch.setattr(A, "_replace", spy)
    T._verdicts_save("DAHMO/315/1", _verdict("hit"))
    T._verdicts_save("DAHMO/315/2", _verdict("noise"))
    assert seen == [(f"{T.VERDICTS_FILE}.{os.getpid()}.tmp", True)] * 2
    assert T.verdicts_load("DAHMO/315/1")["проба|0004.jpg|3"]["verdict"] == "hit"
    assert T.verdicts_load("DAHMO/315/2")["проба|0004.jpg|3"]["verdict"] == "noise"


# ── кроп зі справи-PDF: кадрів на диску немає ─────────────────────────────


def _pdf_case(root: Path, monkeypatch: pytest.MonkeyPatch, orient: int) -> str:
    """Прогін, кадри якого розгорнуто з PDF на орендованому боксі й не збережено.

    Рушій бачив кадр 1400×1000 (уже повернутий на `orient` проти годинникової)
    із чорною смугою в рамці рядка. У PDF ця сторінка лежить неповернутою, тож
    кроп мусить повернути рендер так само, як раннер, — інакше смуга опиниться
    деінде, а в кропі буде біле поле.
    """
    from PIL import Image

    from nyshporka.core import workspace as W

    (root / "nyshporka.toml").write_text("[workspace]\nschema = 1\n", encoding="utf-8")
    W.reset()
    W.use(W.Workspace(root=root, name="тест", origin="test"))
    seen = Image.new("RGB", (1400, 1000), "white")
    seen.paste((10, 10, 10), (200, 100, 600, 300))
    turn = {0: None, 90: Image.Transpose.ROTATE_270}[orient]   # назад до сторінки PDF
    page = seen.transpose(turn) if turn is not None else seen
    case = root / "data" / "raw" / "pdf-справа"
    case.mkdir(parents=True)
    Image.new("RGB", page.size, "white").save(case / "справа.pdf", save_all=True,
                                              append_images=[page])
    run = root / "reports" / "htr" / "pdfrun"
    run.mkdir(parents=True)
    (run / "0002.txt").write_text("смуга\n", encoding="utf-8")
    (run / "0002.lines.json").write_text(json.dumps(
        {"size": [1400, 1000], "boxes": [[200, 100, 600, 300]]}), encoding="utf-8")
    (run / "_htr_meta.json").write_text(json.dumps({
        "model": "pysar_cyr_v17.pt", "script": "cyrillic", "case_dir": str(case),
        "frames_total": 2, "pages": {"0002.jpg": {"lines": 1, "orient": orient}},
    }), encoding="utf-8")

    from nyshporka import htr_store as S
    from nyshporka.htr import view as V
    from nyshporka.search import store as ST

    monkeypatch.setattr(S, "case_base", lambda: root)
    monkeypatch.setattr(S, "htr_root", lambda: root / "reports" / "htr")
    monkeypatch.setattr(S, "_case_roots", lambda: [root / "data" / "raw"])
    S._CACHE.clear()
    S._RUNS_CACHE = None
    V._RENDER_CACHE.clear()
    list(ST.ensure_all(["pdfrun"]))
    return "pdfrun"


@pytest.mark.parametrize("orient", [0, 90])
def test_crop_renders_the_line_from_the_case_pdf(tmp_path: Path, monkeypatch, orient: int) -> None:
    """`text crop` для справи-PDF: та сама сторінка, що в `page.view`, і той самий поворот.

    Відгук стороннього користувача (жовтень 2026): кроп відповідав «кадру на
    цій машині немає», хоч `page.view` ту саму сторінку показував.
    """
    from PIL import Image, ImageStat

    from nyshporka.core import workspace as W
    from nyshporka.search import textops as T

    run = _pdf_case(tmp_path, monkeypatch, orient)
    try:
        got = T.crop(run, "2", 1, with_next=False, pad=0, out=tmp_path / "c.png")
        assert not got.get("error"), got
        assert got["frame_source"] == "pdf" and "справа.pdf · с.2" in got["frame"]
        assert got["scale_k"] == 1.0 and got["box"] == [200, 100, 600, 300]
        with Image.open(tmp_path / "c.png") as im:
            assert ImageStat.Stat(im.convert("L")).mean[0] < 40, "у кропі не смуга"

        # Перегляд повертає так само: смуга там, куди вказує рамка.
        from nyshporka.htr import view as V

        page = V._page_image(run, "0002.jpg")
        k = page.width / 1400
        band = page.crop(tuple(int(v * k) for v in (200, 100, 600, 300)))
        assert ImageStat.Stat(band.convert("L")).mean[0] < 40, "перегляд повернув не туди"
    finally:
        W.reset()


def test_crop_without_frame_or_pdf_names_the_reason(tmp_path: Path, monkeypatch) -> None:
    from nyshporka.core import workspace as W
    from nyshporka.search import textops as T

    run = _pdf_case(tmp_path, monkeypatch, 0)
    (tmp_path / "data" / "raw" / "pdf-справа" / "справа.pdf").unlink()
    try:
        got = T.crop(run, "2", 1, out=tmp_path / "c.png")
        assert "немає PDF" in got["error"], got
    finally:
        W.reset()


def test_view_turns_a_run_scan_like_the_runner(tmp_path: Path, monkeypatch) -> None:
    """Скан прогону на диску з `orient` 90: перегляд повертає ПРОТИ годинникової,
    як `runner.rotated`, і смуга стоїть там, куди вказує рамка рушія."""
    from PIL import Image, ImageStat

    from nyshporka.core import workspace as W
    from nyshporka.htr import view as V

    run = _pdf_case(tmp_path, monkeypatch, 90)
    case = tmp_path / "data" / "raw" / "pdf-справа"
    seen = Image.new("RGB", (1400, 1000), "white")
    seen.paste((10, 10, 10), (200, 100, 600, 300))
    seen.transpose(Image.Transpose.ROTATE_270).save(case / "0002.png")
    meta = json.loads((tmp_path / "reports" / "htr" / run / "_htr_meta.json").read_text("utf-8"))
    meta["pages"] = {"0002.png": meta["pages"]["0002.jpg"]}
    (tmp_path / "reports" / "htr" / run / "_htr_meta.json").write_text(json.dumps(meta), "utf-8")
    try:
        page = V._page_image(run, "0002.png")
        assert page.size == (1400, 1000)
        band = page.crop((200, 100, 600, 300))
        assert ImageStat.Stat(band.convert("L")).mean[0] < 40, "перегляд повернув не туди"
    finally:
        W.reset()

# ── нотатник справи в пошуку ────────────────────────────────────────────────
# 🔴 Головне тут — що НЕ змінюється. Око читало вибрані рядки, а не сторінку;
# якби його записи потрапили в знаменник чи в основний канал, справа «прочитана»
# трьома рядками давала б нуль, який читається як «людини немає».
NOTE_CASE = "DAHMO/315/8433"


def _note_read(text: str = "Іоаннъ Ивановъ Ковальскій") -> dict:
    from nyshporka.cli import app

    r = runner.invoke(app, ["note", "read", NOTE_CASE, "4", "--line", "3", "--text", text,
                            "--model", "claude-opus-5-5", "--json"])
    assert r.exit_code == 0, r.output
    return json.loads(r.stdout)["data"]


def test_read_takes_the_engine_reading_and_the_frame_box(case_space: Path) -> None:
    (n,) = _note_read()["notes"]
    assert n["page"] == "0004.jpg"
    assert n["line"] == {"run": "проба", "line_no": 3, "bbox": BOXES[2]}
    assert n["was"]["text"] == "Іоаннъ Ивановъ Коваль-"


def test_ctx_puts_the_reading_next_to_its_line(case_space: Path) -> None:
    from nyshporka.search import textops as T

    _note_read()
    got = T.ctx(NOTE_CASE, "4", 3, window=1)
    by_no = {it["no"]: it for it in got["window"]}
    assert [r["text"] for r in by_no[3]["notebook"]] == ["Іоаннъ Ивановъ Ковальскій"]
    assert "notebook" not in by_no[2] and "notebook" not in by_no[4]


def test_find_reports_the_notebook_as_its_own_channel_and_keeps_the_denominator(
        case_space: Path) -> None:
    from nyshporka.search import textops as T

    before = T.find("Ковальскій", NOTE_CASE, thresh=78, limit=10)
    _note_read()
    after = T.find("Ковальскій", NOTE_CASE, thresh=78, limit=10)

    chans = {c["id"]: c for c in after["ledger"]["channels"]}
    assert chans["notebook"]["ran"] and chans["notebook"]["hits"] == 1
    assert after["notebook"]["hits"][0]["was"] == "Іоаннъ Ивановъ Коваль-"
    for k in ("frames", "decoded", "runs", "in_store", "pages_scoped"):
        assert after["ledger"][k] == before["ledger"][k], k
    assert after["total"] == before["total"]
    assert after["hits"] == before["hits"], "око не голос: основний канал той самий"


def test_a_reading_with_another_name_is_not_a_hit(case_space: Path) -> None:
    from nyshporka.search import textops as T

    _note_read("Іоаннъ Ивановъ Шевчукъ")
    got = T.find("Ковальскій", NOTE_CASE, thresh=78, limit=10)
    chans = {c["id"]: c for c in got["ledger"]["channels"]}
    assert chans["notebook"]["ran"] and chans["notebook"]["hits"] == 0


def test_grep_reaches_the_page_store_and_the_notebook(case_space: Path) -> None:
    from nyshporka.search import textops as T

    _note_read()
    got = T.grep_layers("Ковальскій", ["pages"])
    assert got["layers"]["pages"]["hits"] >= 1
    assert got["hits"][0]["file"].startswith("data/pages/DAHMO/")


def test_crop_without_a_text_store_says_so_in_words(bare_space) -> None:
    """Вікно гіпотези показувало сирий `FileNotFoundError` зі шляхом до sqlite."""
    from nyshporka import ops as O

    env = O.call("text.crop", {"case": "TEST/1/1/1", "page": "4", "line": 3})

    assert not env.ok
    assert "прочитаного" in env.error and "FileNotFoundError" not in env.error


def test_crop_without_a_text_store_indexes_just_that_case(space: Path) -> None:
    """🔴 У свіжому просторі стору тексту немає, а пошук працює й без нього.

    Кроп відмовляв «зберіть стор: nysh text index», і з консолі доказ не клався
    ніколи (прохід новачка 23.10.2026). Тепер стор збирається на одну цю справу.
    """
    from nyshporka import ops as O
    from nyshporka.search import store as ST

    ST.path().unlink()
    assert not ST.exists()
    env = O.call("text.crop", {"case": "проба", "page": "4", "line": 3,
                               "out": str(space / "c.png")})
    assert env.ok, env.error
    assert ST.exists()


def test_one_candidate_is_rejected_from_the_console(case_space: Path) -> None:
    """🔴 Розбір умів лише «Наш → у канон»: відкинути кандидата було нічим.

    `text.verdict` кладе один вердикт у сховище сторінок; «інше прізвище» —
    вердикт про прізвище, тож лише з кнопки людини (`source: console`).
    """
    from nyshporka import ops as O
    from nyshporka.pagestore import store as PS

    agent = O.call("text.verdict", {"case": "проба", "run": "проба", "page": "0004.jpg",
                                    "line_no": 1, "verdict": "other-surname"})
    assert not agent.ok, "вердикт про прізвище без кнопки людини прийнято"
    env = O.call("text.verdict", {"case": "проба", "run": "проба", "page": "0004.jpg",
                                  "line_no": 3, "verdict": "noise", "q": "Коваль",
                                  "source": "console"})
    assert env.ok, env.error
    assert env.data["by_verdict"] == {"noise": 1}
    page = PS.load_case(PS.resolve_case(env.data["case_key"])).pages["0004.jpg"]
    assert "не прізвище" in page.comment and page.status == "partial"


def test_engine_frame_turns_an_upside_down_frame_like_the_cloud_copy(space: Path) -> None:
    """Кадр із міткою EXIF «догори ногами»: рушій бачив його повернутим (стискач
    хмари), тож і кроп ріже повернутий — інакше рамка лягає на протилежний кут."""
    from PIL import Image, ImageDraw

    from nyshporka.search import textops as T

    frame = space / "data" / "raw" / "проба" / "spr-1" / "0004.jpg"
    im = Image.new("RGB", (6000, 9000), "white")
    ImageDraw.Draw(im).rectangle([0, 0, 600, 900], fill="black")    # лівий верх пікселів
    tags = Image.Exif()
    tags[0x0112] = 3
    im.save(frame, "JPEG", quality=50, exif=tags)
    got = T.engine_frame("проба", "0004.jpg")
    g = got["image"].convert("L")
    assert g.getpixel((5990, 8990)) < 80, "темний кут мав перейти в правий низ"
    assert g.getpixel((10, 10)) > 200
    assert got["k"] == 2.0


@pytest.mark.parametrize("tag", [6, 8])
def test_engine_frame_turns_a_sideways_frame_like_the_cloud_copy(space: Path, tag: int) -> None:
    """Кадр із міткою «на боці» (5–8): з 08.12.2026 стискач хмари повертає його за
    міткою, і геометрія рушія книжкова — кроп ріже так само повернутий кадр. Сліпий
    поворот за годинниковою (запасний шлях кропа) давав мітці 8 аркуш догори
    ногами (ДАВіО ф.480)."""
    from PIL import Image, ImageDraw

    from nyshporka.search import textops as T
    from nyshporka.utils.exif import turn_by_tag

    frame = space / "data" / "raw" / "проба" / "spr-1" / "0004.jpg"
    page = Image.new("RGB", (6000, 9000), "white")
    ImageDraw.Draw(page).rectangle([0, 0, 600, 900], fill="black")  # лівий верх аркуша
    raw = turn_by_tag(page, {6: 8, 8: 6}[tag])                      # знято на боці
    tags = Image.Exif()
    tags[0x0112] = tag
    raw.save(frame, "JPEG", quality=50, exif=tags)
    got = T.engine_frame("проба", "0004.jpg")
    g = got["image"].convert("L")
    assert g.size == (6000, 9000)
    assert g.getpixel((10, 10)) < 80, "темний кут мав лишитись лівим верхом аркуша"
    assert g.getpixel((5990, 8990)) > 200
    assert got["k"] == 2.0


# ── кадр з іншим розширенням (відгук порталу №52) ────────────────────────────


def _phone_frames(space: Path, *, ext: str = ".jpeg", size: tuple[int, int] = (1800, 1400),
                  case_dir: str | None = None) -> Path:
    """Справа з фото: у меті прогону `0004.jpg` (стиснута копія для хмари), а в
    теці той самий кадр під іншим розширенням і в іншому розмірі."""
    from PIL import Image

    from nyshporka import htr_store as S

    folder = space / "data" / "raw" / "dahmo_315" / "spr-8433"
    (folder / "0004.jpg").unlink()
    frame = folder / f"0004{ext}"
    Image.new("RGB", size, "white").save(frame, format="PNG" if ext == ".png" else "JPEG")
    if case_dir is not None:
        mp = space / "reports" / "htr" / "проба" / "_htr_meta.json"
        meta = json.loads(mp.read_text(encoding="utf-8"))
        meta["case_dir"] = case_dir
        mp.write_text(json.dumps(meta), encoding="utf-8")
    S._CACHE.clear()
    S._RUNS_CACHE = None
    return frame


def _recorded(space: Path) -> tuple[int, int]:
    """Розмір, у якому кадр бачив рушій у фікстурі."""
    from nyshporka import htr_store as S

    size = S._recorded_size("проба", "0004.jpg")
    assert size, "фікстура без розміру в геометрії — тест нічого не звіряв би"
    return int(size[0]), int(size[1])


@pytest.mark.parametrize("ext", [".jpeg", ".JPG", ".png"])
@pytest.mark.parametrize("case_dir", [None, "/tmp/htrcase/pages_dl_02"])
def test_a_frame_with_another_extension_is_found_and_cropped(
        case_space: Path, ext: str, case_dir: str | None) -> None:
    """Стискання перед хмарою перейменовує `IMG.jpeg` на `IMG.jpg`: кропу не було
    на жодній сторінці, хоча кадри лежать у теці справи."""
    from nyshporka import htr_store as S
    from nyshporka import ops as O

    w, h = _recorded(case_space)
    frame = _phone_frames(case_space, ext=ext, size=(w * 2, h * 2), case_dir=case_dir)
    got = S.resolve_scan_how("проба", "0004.jpg")
    assert got is not None
    assert os.path.samefile(got[0], frame)
    assert got[2] == ("meta" if case_dir is None else "registry")
    env = O.call("text.crop", {"case": "проба", "page": "4", "line": 3,
                               "out": str(case_space / "c.png")})
    assert env.ok, env


def test_a_sideways_frame_is_still_the_same_sheet(case_space: Path) -> None:
    w, h = _recorded(case_space)
    _phone_frames(case_space, size=(h, w))
    from nyshporka import htr_store as S

    assert S.resolve_scan("проба", "0004.jpg") is not None


def test_a_frame_of_other_proportions_is_refused_with_the_reason(case_space: Path) -> None:
    """Однакова основа імені ще не доводить аркуша: чужий кадр гірший за жоден."""
    from nyshporka import htr_store as S
    from nyshporka.search import textops as T

    w, h = _recorded(case_space)
    _phone_frames(case_space, size=(w * 3, h))
    assert S.resolve_scan("проба", "0004.jpg") is None
    with pytest.raises(T.FrameError, match="пропорції"):
        T.engine_frame("проба", "0004.jpg")


def test_two_frames_with_one_stem_are_not_guessed(case_space: Path) -> None:
    from nyshporka import htr_store as S
    from nyshporka.htr import view as V

    size = _recorded(case_space)
    _phone_frames(case_space, ext=".jpeg", size=size)
    from PIL import Image

    Image.new("RGB", size, "white").save(
        case_space / "data" / "raw" / "dahmo_315" / "spr-8433" / "0004.png")
    assert S.resolve_scan("проба", "0004.jpg") is None
    with pytest.raises(V.ViewError, match="кілька кадрів"):
        V._page_image("проба", "0004.jpg")


def test_the_exact_name_wins_over_a_twin(case_space: Path) -> None:
    """Поруч із прочитаним `0004.jpg` лежить `0004.png` — кадр той, що в меті."""
    from PIL import Image

    from nyshporka import htr_store as S

    folder = case_space / "data" / "raw" / "dahmo_315" / "spr-8433"
    Image.new("RGB", (50, 50), "white").save(folder / "0004.png")
    got = S.resolve_scan("проба", "0004.jpg")
    assert got is not None and got[0].name == "0004.jpg"
