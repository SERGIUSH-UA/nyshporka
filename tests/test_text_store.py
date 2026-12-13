"""🗄 Текстовий стор: свіп без втрат, регекс без сліпоти, склейка за колонкою.

🔴 Головне твердження файлу — стор не міняє відповіді пошуку там, де кандидат
має спільний підрядок зі стемом. Виграш у часі нічого не вартий, якщо при
цьому зник хоч один хіт, який давав повний перебір.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest
from typer.testing import CliRunner

runner = CliRunner()


@pytest.fixture
def space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Простір із одним прогоном на дві сторінки (та сама фікстура, що в індексу)."""
    from nyshporka.core import workspace as W

    (tmp_path / "nyshporka.toml").write_text("[workspace]\nschema = 1\n",
                                             encoding="utf-8")
    W.reset()
    W.use(W.Workspace(root=tmp_path, name="тест", origin="test"))

    run = tmp_path / "reports" / "htr" / "проба"
    run.mkdir(parents=True)
    (run / "0001.txt").write_text(
        "въ селѣ Липовенькомъ\nродился Иванъ\n", encoding="utf-8")
    (run / "0002.txt").write_text(
        "Липовень\nкомъ приходѣ\n", encoding="utf-8")
    (run / "_htr_meta.json").write_text(json.dumps({
        "model": "pysar_cyr_v17.pt", "script": "cyrillic",
        "pages": {"0001.jpg": {"lines": 2}, "0002.jpg": {"lines": 2}},
    }), encoding="utf-8")

    from nyshporka import htr_store as S

    monkeypatch.setattr(S, "case_base", lambda: tmp_path)
    monkeypatch.setattr(S, "htr_root", lambda: tmp_path / "reports" / "htr")
    S._CACHE.clear()
    S._RUNS_CACHE = None
    yield tmp_path
    W.reset()


def test_store_sweep_finds_what_the_gzip_index_finds(space: Path) -> None:
    """Той самий набір рядків і ті самі бали, що й у gzip-індексу."""
    from nyshporka import htr_store as S
    from nyshporka.search import decode as D
    from nyshporka.search import store as ST

    stem = S._norm("Липовеньке")
    assert list(ST.ensure_all(["проба"])) == ["проба"]
    mine = ST.sweep([stem], ["проба"], thresh=78)
    ref = D.sweep([stem], ["проба"], thresh=78, build_budget=1)
    key = {(h["page"], h["line_no"]): h["score"] for h in mine["hits"]}
    want = {(h["page"], h["line_no"]): h["score"] for h in ref["hits"]}
    assert key == want
    assert want, "перевірка беззмістовна: перебір нічого не знайшов"
    assert mine["backend"] == "store"
    assert mine["scanned"] == 1 and mine["unindexed"] == 0


def test_a_reread_run_is_reindexed_by_stamp(space: Path) -> None:
    """Дочитану сторінку стор мусить бачити після наступного `ensure_all`."""
    from nyshporka import htr_store as S
    from nyshporka.search import store as ST

    stem = S._norm("Липовеньке")
    list(ST.ensure_all(["проба"]))
    assert ST.is_fresh("проба")
    run = space / "reports" / "htr" / "проба"
    (run / "0003.txt").write_text("село Липовеньке знову\n", encoding="utf-8")
    meta = json.loads((run / "_htr_meta.json").read_text(encoding="utf-8"))
    meta["pages"]["0003.jpg"] = {"lines": 1}
    (run / "_htr_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    assert not ST.is_fresh("проба")
    list(ST.ensure_all(["проба"]))
    got = ST.sweep([stem], ["проба"], thresh=78)
    assert any(h["page"] == "0003.jpg" for h in got["hits"])
    st = ST.stats()
    assert st["pages"] == 3 and st["indexed"] == 1


def test_point_reindex_does_not_merge_the_whole_store(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Злиття ВСІХ сегментів FTS на сторі в десятки ГБ — хвилини під
    write-lock. Розбивка теки чи прийом пакета переіндексовують кілька
    прогонів і без нього: 14.10.2026 кожна тека стояла ~3 хв і тримала замок."""
    from nyshporka.search import store as ST

    sql: list[str] = []
    real = ST.connect

    def _traced(*a, **k):
        c = real(*a, **k)
        c.set_trace_callback(sql.append)
        return c

    monkeypatch.setattr(ST, "connect", _traced)
    assert list(ST.ensure_all(["проба"], force=True, optimize=False)) == ["проба"]
    assert not any("optimize" in s for s in sql)
    assert ST.is_fresh("проба")

    sql.clear()
    list(ST.ensure_all(["проба"], force=True))
    assert any("optimize" in s for s in sql), "типова повна перебудова злиття не втратила"


def test_index_progress_counts_only_what_it_builds(space: Path) -> None:
    """🔴 Свіжі прогони в знаменнику поступу давали консолі оцінку «лишилось»
    годинами: темп міряли на справжній збірці, а множили на всі прогони."""
    import shutil

    from nyshporka.search import store as ST

    list(ST.ensure_all(["проба"]))
    shutil.copytree(space / "reports" / "htr" / "проба", space / "reports" / "htr" / "друга")
    seen: list[tuple[int, int, str]] = []
    got = list(ST.ensure_all(["проба", "друга"], progress=lambda i, n, r: seen.append((i, n, r))))
    assert sorted(got) == ["друга", "проба"], "свіжий прогін теж віддається викликачу"
    assert seen == [(1, 1, "друга")], f"поступ іде по свіжих: {seen}"


def test_grep_reads_cyrillic_as_written_and_carries_context(space: Path) -> None:
    """Регекс іде по сирому тексту, не по латинізованій нормі."""
    from nyshporka.search import store as ST

    list(ST.ensure_all(["проба"]))
    got = ST.grep(r"Липовень(комъ|ке|$)", ["проба"], context=1)
    pages = {(h["page"], h["line_no"]) for h in got["hits"]}
    assert ("0001.jpg", 1) in pages and ("0002.jpg", 1) in pages
    assert got["prefiltered"] and got["literals"] == ["Липовень"]
    first = next(h for h in got["hits"] if h["page"] == "0002.jpg")
    assert first["after"] == ["комъ приходѣ"]
    # Без літерала — повний прохід, і відповідь це каже.
    got = ST.grep(r"\d+", ["проба"])
    assert not got["prefiltered"] and got["total"] == 0


def test_literals_pick_the_longest_required_run_per_branch() -> None:
    from nyshporka.search.store import literals_of

    assert literals_of(r"Дол[иіе]щ|Дал[иі]щ") == ["Дол", "Дал"]
    assert literals_of(r"лищин|лищен|олищ") == ["лищин", "лищен", "олищ"]
    # Квантифікатор робить літеру необов'язковою — літерал коротшає на неї.
    assert literals_of(r"Липовень?к") == ["Липовен"]
    # Гілка без трьох літер поспіль — передфільтра немає.
    assert literals_of(r"\bсе\S+|Долищ") is None
    assert literals_of(r"[а-я]{4,}") is None


def test_successor_joins_a_surname_split_across_columns(space: Path) -> None:
    """Хвіст «Коваль-» у широкому рядку, голова «скій» під ним у правій колонці,
    а в файлі — за вісім рядків. Стор мусить склеїти їх за геометрією."""
    from nyshporka import htr_store as S
    from nyshporka.search import store as ST

    run = space / "reports" / "htr" / "проба"
    lines = ["Кто совершалъ", "Священникъ Петръ", "Іоаннъ Ивановъ Коваль-",
             "пономъ Гри", "горіемъ и зпа", "ломщикомъ", "Волошинымъ",
             "Священникъ Пе", "тръ Гончаръ", "скій съ діакономъ",
             "скій по невѣстѣ села", "Вербки крестьяне",
             "Іоаннъ Ефимовъ Лѣновый", "подпись свидѣтелей", "и поручителей"]
    # ліва колонка x0≈350, права x0≈850, крайня права x0≈2000; сторінка 3000
    boxes = [[400, 970, 760, 1050], [340, 1190, 810, 1260], [345, 1380, 1900, 1450],
             [345, 1500, 800, 1560], [340, 1580, 820, 1640], [343, 1660, 790, 1720],
             [348, 1770, 810, 1830], [345, 2110, 830, 2170], [353, 2200, 810, 2260],
             [348, 2270, 820, 2330], [848, 1490, 1840, 1550], [848, 1570, 1860, 1630],
             [853, 1640, 1870, 1700], [2005, 890, 2510, 950], [2020, 1010, 2450, 1070]]
    (run / "0004.txt").write_text(chr(10).join(lines) + chr(10), encoding="utf-8")
    (run / "0004.lines.json").write_text(json.dumps({"size": [3000, 4500],
                                                     "boxes": boxes}),
                                         encoding="utf-8")
    meta = json.loads((run / "_htr_meta.json").read_text(encoding="utf-8"))
    meta["pages"]["0004.jpg"] = {"lines": len(lines)}
    (run / "_htr_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    list(ST.ensure_all(["проба"]))

    conn = ST.connect(readonly=True)
    pid = ST._page_id(conn, "проба", "0004.jpg")
    assert pid is not None
    page_lines = ST._page_lines(conn, pid)
    # легкий запит рамок (канал запису) — ті самі рамки, що й у повних рядках
    assert ST._page_boxes(conn, pid) == {ln.no: ln.box for ln in page_lines if ln.box}
    assert len(ST._page_boxes(conn, pid)) == len(boxes)
    conn.close()
    assert ST.successors(page_lines).get(3) == 11
    stem = S._norm("Ковальскій")
    got = ST.sweep([stem], ["проба"], thresh=78)
    hit = next((h for h in got["hits"] if h["page"] == "0004.jpg"), None)
    assert hit is not None and hit["norm"] == stem
    assert hit["line_no"] in (3, 11)
    # звірка проходить і шляхом геометрії: наступники й склейка за колонкою
    assert ST.verify(["проба"], sample=0)["differ"] == []


def test_cli_grep_answers_with_denominator(space: Path) -> None:
    from nyshporka.cli import app
    from nyshporka.search import store as ST

    list(ST.ensure_all(["проба"]))
    res = runner.invoke(app, ["text", "grep", "Липовень", "--case", "проба", "--json"])
    assert res.exit_code == 0, res.output
    got = json.loads(res.output)
    assert got["ok"] and got["data"]["total"] == 2
    cov = got["data"]["coverage"]
    assert cov["runs"] == 1 and cov["prefiltered"] and cov["scope"] == "run"

    res = runner.invoke(app, ["text", "state", "--json"])
    assert res.exit_code == 0, res.output
    assert json.loads(res.output)["data"]["indexed"] == 1


def test_search_prefers_the_store_once_it_covers_the_scope(space: Path) -> None:
    from nyshporka import htr_store as S
    from nyshporka.search import store as ST

    list(ST.ensure_all(["проба"]))
    res = S.search("Липовеньке", name="проба", thresh=78, profile=False, given=False)
    assert res["backend"] == "store"
    assert res["hits"]


# ── правки за третім раундом рецензій 08.09 ──────────────────────────────────
def test_verbose_flag_disables_the_literal_prefilter() -> None:
    from nyshporka.search.store import literals_of

    assert literals_of(r"(?x) Ковал # коментар") is None
    assert literals_of(r"(?ix)Ковал  ь") is None
    assert literals_of(r"(?i)Коваль") == ["Коваль"]


def test_grep_latin_literal_cut_before_the_vowel_of_sch_still_finds_the_line(space: Path) -> None:
    from nyshporka.search import store as ST

    assert ST._literal_core("Kowalsch") == "Kowal"
    run = space / "reports" / "htr" / "проба"
    (run / "0007.txt").write_text("Jan Kowalschinski z zona\n", encoding="utf-8")
    meta = json.loads((run / "_htr_meta.json").read_text(encoding="utf-8"))
    meta["pages"]["0007.jpg"] = {"lines": 1}
    (run / "_htr_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    list(ST.ensure_all(["проба"]))
    got = ST.grep(r"Kowalsch", ["проба"])
    assert got["total"] == 1, got


# ── швидкість за третім раундом: кеш свіпів, передфільтр partial, правила ────
def test_sweep_caches_per_run_and_forgets_a_reread_run(space: Path) -> None:
    import shutil

    from nyshporka import htr_store as S
    from nyshporka.search import store as ST

    src = space / "reports" / "htr" / "проба"
    shutil.copytree(src, src.parent / "проба2")
    S._RUNS_CACHE = None
    stem = S._norm("Липовеньке")
    list(ST.ensure_all(["проба", "проба2"]))
    first = ST.sweep([stem], ["проба", "проба2"], thresh=78)
    assert first["hits"] and first["cached"] == 0 and first["computed"] == 2
    second = ST.sweep([stem], ["проба", "проба2"], thresh=78)
    assert second["cached"] == 2 and second["computed"] == 0
    assert sorted(map(str, second["hits"])) == sorted(map(str, first["hits"]))
    # інший поріг — інший ключ, кеш не підсовує чужу відповідь
    other = ST.sweep([stem], ["проба"], thresh=90)
    assert other["computed"] == 1
    # перечитаний прогін випадає з кешу лише сам
    (src / "0001.txt").write_text("знову Липовеньке" + chr(10), encoding="utf-8")
    meta = json.loads((src / "_htr_meta.json").read_text(encoding="utf-8"))
    meta["pages"]["0001.jpg"]["lines"] = 1
    (src / "_htr_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    list(ST.ensure_all(["проба"]))
    third = ST.sweep([stem], ["проба", "проба2"], thresh=78)
    assert third["cached"] == 1 and third["computed"] == 1
    assert any(h["name"] == "проба" and h["page"] == "0001.jpg" and h["line_no"] == 1
               for h in third["hits"])


def test_partial_prefilter_keeps_every_hit_of_the_plain_matcher() -> None:
    """Межа `_partial_bound` — необхідна умова, а не евристика: те саме, що
    `decode._matches`, до бала, включно зі склейками довшими за стем."""
    import random

    from nyshporka.search import decode as D
    from nyshporka.search import store as ST

    stems = ["kovalskii", "kovalskogo", "koval"]
    base = ["kovalskii", "kovalskiipetr", "ivankovalskii", "kovlskii", "kavalskago",
            "kovalskiiivanovsyn", "xkovalskiix", "ivanov", "svascennik", "kowalsky",
            "kovalevskii", "kovalskiykovalskiy", "oval", "kov", "kovals"]
    rng = random.Random(7)
    alphabet = "abcdefghijklmnopqrstuvwxyz"
    for _ in range(400):
        w = "".join(rng.choice(alphabet) for _ in range(rng.randint(3, 25)))
        base.append(w)
        base.append(w[:3] + "kovalsk" + w[3:])       # склейка зі стемом усередині
    for thresh in (78, 85, 92):
        a = ST._match_cdist(base, stems, thresh)
        b = D._matches(base, stems, thresh)
        assert a is not None and set(a) == set(b), (thresh, set(a) ^ set(b))
        assert all(round(a[j][0]) == round(b[j][0]) for j in a), thresh


def test_rules_fingerprint_is_versioned_and_can_be_accepted(space: Path) -> None:
    from nyshporka.cli import app
    from nyshporka.search import store as ST

    assert ST.rules_hash().startswith("v4:")
    list(ST.ensure_all(["проба"]))
    conn = ST.connect()
    conn.execute("update meta set value='старий' where key='rules'")
    conn.commit()
    conn.close()
    assert ST.stats()["rules_stale"] is True
    got = ST.sweep(["kovalskii"], ["проба"], thresh=78)
    assert got["rules_stale"] is True
    res = runner.invoke(app, ["text", "index", "--accept-rules"])
    assert res.exit_code == 0, res.output
    assert ST.stats()["rules_stale"] is False


def test_rules_fingerprint_reads_code_text_not_the_interpreter(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Відбиток правил — від тексту коду, а не від версії Python.

    `ast.dump` міняє вивід між мінорними версіями: той самий код під 3.12 і
    3.13 давав два відбитки, і стор 07.10.2026 показував «3346 прогонів
    зібрані ІНШИМ правилом склейки» при тотожних правилах. Тут: коментарі й
    порожні рядки відбитка не міняють, зміна коду — міняє, а підміна
    `ast.dump` (як інша версія інтерпретатора) — ні.
    """
    import ast
    import importlib.util

    from nyshporka.search import store as ST

    def load(name: str, src: str):
        f = tmp_path / f"{name}.py"
        f.write_text(src, encoding="utf-8")
        spec = importlib.util.spec_from_file_location(name, f)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.rule

    plain = load("r_plain", "def rule(x):\n    return x.strip() + '#'\n")
    noted = load("r_noted", "def rule(x):  # склейка\n\n    # нормалізація\n"
                            "    return x.strip() + '#'  # кінець\n")
    other = load("r_other", "def rule(x):\n    return x.strip() + '#!'\n")
    assert ST._code_text(plain) == ST._code_text(noted)
    assert ST._code_text(plain) != ST._code_text(other)

    before = ST.rules_hash.__wrapped__()
    monkeypatch.setattr(ast, "dump", lambda *a, **k: "інша версія Python")
    assert ST.rules_hash.__wrapped__() == before


def test_rules_fingerprint_sees_the_fold_tables(monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Зміна таблиці зведення літер міняє відбиток правил.

    12.11.2026 у фолд додали літери скоропису (ꙋ ѯ ѿ…): ключі пошуку стали
    іншими, а відбиток рахувався лише з тексту функцій і таблиць не бачив —
    стор лишився «свіжим» зі старими ключами. Кожна таблиця, з якої
    `normalize_archival` складає ключ, і вираз токенів мусять бути у відбитку.
    """
    import re

    from nyshporka import htr_store as S
    from nyshporka.search import store as ST
    from nyshporka.utils import translit as T

    before = ST.rules_hash.__wrapped__()
    with monkeypatch.context() as m:
        m.setattr(T, "_TAIL_ARCHIVAL_TRANS", {**T._TAIL_ARCHIVAL_TRANS, ord("ꙁ"): "z"})
        assert ST.rules_hash.__wrapped__() != before, "нова літера у фолді"
    with monkeypatch.context() as m:
        m.setattr(T, "_TAIL_ARCHIVAL_TRANS", {**T._TAIL_ARCHIVAL_TRANS, ord("ѯ"): "x"})
        assert ST.rules_hash.__wrapped__() != before, "інше значення літери"
    with monkeypatch.context() as m:
        m.setattr(T, "_PL_DIACRITICS", {**T._PL_DIACRITICS, ord("ő"): "o"})
        assert ST.rules_hash.__wrapped__() != before, "діакритика"
    with monkeypatch.context() as m:
        m.setattr(T, "_PL_DIGRAPHS", (*T._PL_DIGRAPHS, ("tsch", "c")))
        assert ST.rules_hash.__wrapped__() != before, "диграф"
    with monkeypatch.context() as m:
        m.setattr(S, "_TOKEN_RE", re.compile(S._TOKEN_RE.pattern.replace("—", "—=")))
        assert ST.rules_hash.__wrapped__() != before, "вираз токенів"
    assert ST.rules_hash.__wrapped__() == before


def test_parallel_parse_builds_the_same_store(space: Path, monkeypatch: pytest.MonkeyPatch
                                              ) -> None:
    """Розбір у процесах-робітниках дає той самий стор, що й в одному процесі."""
    import shutil

    from nyshporka import htr_store as S
    from nyshporka.search import store as ST

    src = S.htr_root() / "проба"
    names = ["проба"]
    for i in range(3):
        shutil.copytree(src, S.htr_root() / f"проба{i}")
        names.append(f"проба{i}")

    def dump() -> list[tuple]:
        conn = ST.connect(readonly=True)
        try:
            out: list[tuple] = []
            out += conn.execute("select id, run, stamp, pages, lines, geo, rules from runs "
                                "order by id").fetchall()
            out += conn.execute("select id, run_id, page, stem, nlines, geo, raw, cands, boxes "
                                "from pages order by id").fetchall()
            out += conn.execute("select rowid from fts where fts match 'lip' order by rowid"
                                ).fetchall()
            return out
        finally:
            conn.close()

    monkeypatch.setenv(ST.INDEX_WORKERS_ENV, "1")
    assert len(list(ST.ensure_all(names, force=True))) == len(names)
    serial = dump()
    ST.path().unlink()
    monkeypatch.setenv(ST.INDEX_WORKERS_ENV, "2")
    assert len(list(ST.ensure_all(names, force=True))) == len(names)
    assert dump() == serial
    # Свіжий стор робітників не запускає й нічого не переписує.
    assert len(list(ST.ensure_all(names))) == len(names)
    assert dump() == serial


def test_flat_expr_is_a_superset_of_the_phrase(space: Path) -> None:
    """Індекс без позицій: фраза розкладається на «і»-трійки й нічого не губить."""
    from nyshporka.search import store as ST

    assert ST._flat_expr('"kov"') == '"kov"'
    assert ST._flat_expr('"koval"') == '("kov" AND "ova" AND "val")'
    assert ST._flat_expr('("lipo" AND "kom") OR "| lip"') == \
        '(("lip" AND "ipo") AND "kom") OR ("| l" AND " li" AND "lip")'
    list(ST.ensure_all(["проба"]))
    conn = ST.connect(readonly=True)
    try:
        ids = dict(ST._run_ids(conn, ["проба"]))
        # Фраза довша за трійку — запит не падає й знаходить рядок зі словом.
        hit = list(ST._fts_rows(conn, '"lipovenkom"', list(ids.values())))
        tail = list(ST._fts_rows(conn, f'"lipoven {ST.MARK}"', list(ids.values())))
    finally:
        conn.close()
    assert hit and tail


def test_boxes_blob_round_trips(space: Path) -> None:
    from nyshporka.search import store as ST

    lines = [ST.Line(1, "а", (1, 2, 30, 40)), ST.Line(2, "б", None),
             ST.Line(7, "в", (5, 60, 700, 8000))]
    blob = ST._boxes_pack(lines, {1: 7})
    assert ST._boxes_unpack(blob) == {1: ((1, 2, 30, 40), 7), 7: ((5, 60, 700, 8000), None)}
    assert ST._boxes_pack([ST.Line(1, "а", None)], {}) is None
    assert ST._boxes_unpack(None) == {}


def test_full_index_drops_the_previous_schema_file(space: Path) -> None:
    """Повна збірка прибирає стор попередньої схеми; точкова — ні."""
    from nyshporka.cli import app
    from nyshporka.search import store as ST

    ST.path().parent.mkdir(parents=True, exist_ok=True)
    old = ST.path().parent / ST.LEGACY_FILE
    old.write_bytes(b"x" * 100)
    (ST.path().parent / f"{ST.LEGACY_FILE}-wal").write_bytes(b"y")
    res = runner.invoke(app, ["text", "index", "--case", "проба"])
    assert res.exit_code == 0, res.output
    assert old.is_file(), "точкова збірка старого стору не чіпає"
    res = runner.invoke(app, ["text", "state"])
    assert "попередньої схеми" in res.output
    res = runner.invoke(app, ["text", "index"])
    assert res.exit_code == 0, res.output
    assert not ST.legacy_files()
    assert ST.exists()


def test_plain_index_catches_up_after_a_fold_change(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Зміну таблиці фолду доганяє звичайна збірка, і стор після неї не «застарілий».

    Прогін, зібраний до зміни, одразу видно як зібраний іншим правилом; після
    `ensure_all` без прапорців ключі в індексі нові, а спільний відбиток стору
    збігається з чинним (доти він лишався старим і радив `--rebuild`).
    """
    from nyshporka import htr_store as S
    from nyshporka.search import store as ST
    from nyshporka.utils import translit as T

    list(ST.ensure_all(["проба"]))
    assert ST.stats()["rules_stale"] is False

    def count(tri: str) -> int:
        conn = ST.connect(readonly=True)
        try:
            return int(conn.execute("select count(*) from fts where fts match ?",
                                    (f'"{tri}"',)).fetchone()[0])
        finally:
            conn.close()

    assert count("sel") and not count("sil")          # «селѣ» → sele
    monkeypatch.setattr(T, "_TAIL_ARCHIVAL_TRANS",
                        {**T._TAIL_ARCHIVAL_TRANS, ord("е"): "i"})
    ST.rules_hash.cache_clear()
    S._norm.cache_clear()
    try:
        st = ST.stats()
        assert st["rules_stale"] is True and st["rules_other"] == 1
        assert list(ST.ensure_all(["проба"])) == ["проба"]
        st = ST.stats()
        assert st["rules_other"] == 0 and st["rules_stale"] is False
        assert count("sil") and not count("sel")
    finally:
        monkeypatch.undo()
        ST.rules_hash.cache_clear()
        S._norm.cache_clear()


def test_a_rebuild_killed_halfway_is_visible_run_by_run(space: Path) -> None:
    """🔴 Спільний відбиток правил бреше на користь свіжості.

    `ensure_all(force, reset_rules)` стирає єдиний рядок `meta.rules`, і перший
    же переіндексований прогін ставить туди НОВИЙ відбиток. Далі стор рапортує
    «правила збігаються», хоч решта прогонів ще тримає старих кандидатів.
    08.09.2026 перебудову на 6.8 ГБ убило браком пам'яті посеред, і
    `nysh text state` показав «1328 із 1328 · застаріло 0» на сторі, де 234
    прогони були зібрані іншим правилом склейки; знайшлось це лише прямою
    звіркою блобів. Тому відбиток стоїть НА КОЖНОМУ прогоні.
    """
    from nyshporka.cli import app
    from nyshporka.search import store as ST

    list(ST.ensure_all(["проба", "проба-diak_v4"]))
    assert ST.stats()["rules_other"] == 0

    conn = ST.connect()
    conn.execute("update runs set rules='правила до правки' where run='проба'")
    conn.commit()
    conn.close()

    st = ST.stats()
    # спільний відбиток мовчить — саме цим він і збрехав
    assert st["rules_stale"] is False
    assert st["rules_other"] == 1

    res = runner.invoke(app, ["text", "state"])
    assert res.exit_code == 0, res.output
    assert "іншим правилом склейки" in res.output

    # і доганяється звичайним `index`, без другої перебудови на 40 хвилин
    res = runner.invoke(app, ["text", "index"])
    assert res.exit_code == 0, res.output
    assert ST.stats()["rules_other"] == 0


def test_verify_catches_candidates_the_fingerprint_hides(space: Path) -> None:
    """🔴 Звірка блобів — приймач, якому відбиток не указ.

    Відбиток лише заявляє, яким кодом зібрано прогін. Тут він каже «чинне», а
    кандидати в блобі інші — `state` мовчить, `text index` такого прогону не
    перебудує, і знайти це може тільки перерахунок кандидатів.
    """
    import zlib

    from nyshporka.cli import app
    from nyshporka.search import store as ST

    list(ST.ensure_all(["проба"]))
    v = ST.verify()
    assert (v["runs_checked"], v["pages_checked"]) == (1, 2)
    assert v["differ"] == [] and v["fingerprint_only"] == []

    conn = ST.connect()
    conn.execute("update pages set cands=? where stem='0001'",
                 (zlib.compress(b"1\tlipovenkomrodilsia"),))
    conn.commit()
    conn.close()
    assert ST.stats()["rules_other"] == 0  # відбиток мовчить
    v = ST.verify()
    assert [(d["run"], d["rules_same"]) for d in v["differ"]] == [("проба", True)]
    assert v["differ"][0]["pages"] == [{"page": "0001.jpg", "what": ["cands"]}]

    res = runner.invoke(app, ["text", "state", "--verify"])
    assert res.exit_code == 1, res.output
    assert "проба" in res.output and "--rebuild" in res.output

    res = runner.invoke(app, ["text", "index", "--rebuild", "--case", "проба"])
    assert res.exit_code == 0, res.output
    assert ST.verify()["differ"] == []


def test_verify_tells_a_changed_fingerprint_from_changed_candidates(space: Path) -> None:
    """Інший відбиток при тотожних кандидатах — не привід для перебудови.

    Так виглядали 234 прогони 08.09.2026, чий відбиток нарізався по зсунутих
    рядках модуля, який правили посеред індексації.
    """
    from nyshporka.cli import app
    from nyshporka.search import store as ST

    list(ST.ensure_all(["проба"]))
    conn = ST.connect()
    conn.execute("update runs set rules='правила до правки' where run='проба'")
    conn.commit()
    conn.close()
    v = ST.verify()
    assert v["differ"] == [] and v["fingerprint_only"] == ["проба"]
    res = runner.invoke(app, ["text", "state", "--verify"])
    assert res.exit_code == 0, res.output
    assert "--accept-rules" in res.output


def test_verify_sample_takes_both_ends_and_the_middle() -> None:
    from nyshporka.search import store as ST

    assert ST._sample(list(range(10)), 3) == [0, 4, 9]
    assert ST._sample([7, 8], 3) == [7, 8]
    assert ST._sample(list(range(5)), 0) == [0, 1, 2, 3, 4]
    assert ST._sample(list(range(5)), 1) == [0]


def test_marker_moves_the_store_to_another_disk(tmp_path: Path) -> None:
    """`text_store` у маркері виносить стор із `data/derived`; без нього — як було."""
    from nyshporka.core import workspace as W
    from nyshporka.search import store as ST

    fast = tmp_path / "fast" / "store"
    marker = tmp_path / "nyshporka.toml"
    marker.write_text("[workspace]\nschema = 1\n", encoding="utf-8")
    try:
        W.reset()
        W.use(tmp_path)
        assert ST.path() == tmp_path / "data" / "derived" / ST.FILE
        marker.write_text(f'[workspace]\nschema = 1\ntext_store = "{fast.as_posix()}"\n',
                          encoding="utf-8")
        W.reset()
        W.use(tmp_path)
        assert ST.path() == fast / ST.FILE
        ST.connect().close()
        assert (fast / ST.FILE).is_file()
        assert not (tmp_path / "data" / "derived" / ST.FILE).exists()
    finally:
        W.reset()


def test_parallel_blocks_give_the_same_hits(space: Path,
                                            monkeypatch: pytest.MonkeyPatch) -> None:
    """Блоки в кількох процесах — ті самі хіти в тому самому порядку, і кеш
    кожного блока записаний."""
    import shutil

    from nyshporka import htr_store as S
    from nyshporka.search import store as ST

    second = space / "reports" / "htr" / "проба2"
    shutil.copytree(space / "reports" / "htr" / "проба", second)
    (second / "0001.txt").write_text("Липовенькій хуторъ\nЛиповецъ\n", encoding="utf-8")
    S._CACHE.clear()
    S._RUNS_CACHE = None
    runs = ["проба", "проба2"]
    assert sorted(ST.ensure_all(runs)) == runs
    monkeypatch.setattr(ST, "TRIGRAM_SCOPE_PAGES", 1)
    stem = S._norm("Липовеньке")

    def fresh() -> dict:
        conn = ST.connect()
        conn.execute("delete from sweeps")
        conn.commit()
        conn.close()
        return ST.sweep([stem], runs, thresh=70)

    monkeypatch.setenv(ST.SWEEP_WORKERS_ENV, "1")
    one = fresh()
    monkeypatch.setenv(ST.SWEEP_WORKERS_ENV, "2")
    calls: list[tuple[int, int, str]] = []
    conn = ST.connect()
    conn.execute("delete from sweeps")
    conn.commit()
    conn.close()
    par = ST.sweep([stem], runs, thresh=70, progress=lambda i, n, w: calls.append((i, n, w)))
    assert one["hits"] and par["hits"] == one["hits"]
    assert par["computed"] == 2 and ST.PHASE_SWEEP in {w for *_x, w in calls}
    again = ST.sweep([stem], runs, thresh=70)
    assert again["cached"] == 2 and again["hits"] == one["hits"]


def _hold_write(p: Path, secs: float, started: threading.Event) -> None:
    """Друга сесія: тримає замок на запис `secs` секунд і комітить."""
    import sqlite3
    import time

    c = sqlite3.connect(p, timeout=60)
    c.execute("begin immediate")
    c.execute("insert or replace into meta(key, value) values('probe', 'x')")
    started.set()
    time.sleep(secs)
    c.commit()
    c.close()


def test_index_waits_for_another_writer_instead_of_skipping(space: Path) -> None:
    """Прогін, який інша сесія тримала на запис, доганяється, а не пропускається.

    🔴 Причина пропусків: відкладена транзакція спершу читала, а писати пробувала
    після чужого коміту — SQLite відповідає «locked» одразу, без очікування.
    """
    import threading

    from nyshporka.search import store as ST

    ST.connect().close()
    started = threading.Event()
    t = threading.Thread(target=_hold_write, args=(ST.path(), 1.0, started))
    t.start()
    assert started.wait(5)
    built = list(ST.ensure_all(["проба"]))
    t.join()
    assert ST.LOCKED_SKIPPED == [] and built == ["проба"]
    assert ST.is_fresh("проба")


def test_run_indexed_by_another_session_is_not_rebuilt(space: Path,
                                                       monkeypatch: pytest.MonkeyPatch
                                                       ) -> None:
    """Прогін, який інший процес проіндексував, поки цей чекав замка, вдруге
    не збирається: запити на ту саму справу зливаються."""
    from nyshporka.search import store as ST

    assert list(ST.ensure_all(["проба"])) == ["проба"]
    # Знімок «до»: стор ще не знав прогону — так його бачив процес, що чекав.
    monkeypatch.setattr(ST, "stamps", lambda conn: {})
    calls: list[str] = []
    real = ST._delete_run
    monkeypatch.setattr(ST, "_delete_run", lambda c, rid: (calls.append("x"), real(c, rid)))
    assert list(ST.ensure_all(["проба"])) == ["проба"]
    assert calls == [], "свіжий під замком прогін перебудовано вдруге"


def test_long_lock_is_waited_out(space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Замок довший за очікування SQLite (`optimize`) — прогін дочікується."""
    import threading

    from nyshporka.search import store as ST

    ST.connect().close()
    monkeypatch.setattr(ST, "BUSY_TIMEOUT", 0.2)
    started = threading.Event()
    t = threading.Thread(target=_hold_write, args=(ST.path(), 1.5, started))
    t.start()
    assert started.wait(5)
    waits: list[str] = []
    built = list(ST.ensure_all(["проба"], progress=lambda i, n, w: waits.append(w)))
    t.join()
    assert built == ["проба"] and ST.LOCKED_SKIPPED == []
    assert ST.PHASE_WAIT in waits, "людина не бачила, що прогін чекає"


def test_lock_beyond_the_deadline_is_named_loudly(space: Path,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    """Понад `INDEX_WAIT_SEC` прогін не проіндексовано — і це гучне попередження."""
    import threading

    from nyshporka.ops_text import TextIndexArgs, text_index
    from nyshporka.search import store as ST

    ST.connect().close()
    monkeypatch.setattr(ST, "BUSY_TIMEOUT", 0.1)
    monkeypatch.setattr(ST, "INDEX_WAIT_SEC", 0.3)
    started = threading.Event()
    t = threading.Thread(target=_hold_write, args=(ST.path(), 3.0, started))
    t.start()
    assert started.wait(5)
    env = text_index(TextIndexArgs(case="проба"))
    t.join()
    assert ST.LOCKED_SKIPPED == ["проба"]
    w = [x for x in env.warnings if x.code == "locked_skipped"]
    assert w and w[0].level == "alert" and "НЕ проіндексовано" in w[0].text


def test_meta_only_change_restamps_without_reindexing(space: Path,
                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    """Позначка проєкту чи нова тека справи в меті — не привід перечитувати текст.

    🔴 Масова правка мет 22.10.2026 зробила «застарілими» 9 394 прогони з 16 079:
    штамп — час і розмір мети, а текст ніхто не міняв.
    """
    import os
    import time

    from nyshporka.search import store as ST

    run = space / "reports" / "htr" / "проба"
    old = time.time() - 3600
    for f in run.iterdir():
        os.utime(f, (old, old))
    list(ST.ensure_all(["проба"]))
    assert ST.is_fresh("проба")
    meta = json.loads((run / "_htr_meta.json").read_text(encoding="utf-8"))
    meta["project"] = ""
    meta["case_dir"] = "D:/архів/проба"
    (run / "_htr_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    assert not ST.is_fresh("проба")
    dropped: list[int] = []
    real = ST._delete_run
    monkeypatch.setattr(ST, "_delete_run", lambda c, i: (dropped.append(i), real(c, i)))
    list(ST.ensure_all(["проба"]))
    assert ST.is_fresh("проба") and dropped == [], "текст не перечитувався"
    conn = ST.connect(readonly=True)
    try:
        row = conn.execute("select case_dir, pages from runs where run='проба'").fetchone()
    finally:
        conn.close()
    assert tuple(row) == ("D:/архів/проба", 2), "поля з мети оновлено, сторінки ті самі"

    # Сторінку перечитано — новіший файл: тоді переіндексація.
    (run / "0002.txt").write_text("Липовеньке перечитано\n", encoding="utf-8")
    meta["updated"] = "x"
    (run / "_htr_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    list(ST.ensure_all(["проба"]))
    assert dropped, "змінений текст переіндексовано"


def _add_fold_page(space: Path) -> None:
    run = space / "reports" / "htr" / "проба"
    (run / "0003.txt").write_text(
        "сынъ Тимоѳей Петровъ\nщелкунъ Иванъ\nсвященникъ Петръ\n", encoding="utf-8")
    meta = json.loads((run / "_htr_meta.json").read_text(encoding="utf-8"))
    meta["pages"]["0003.jpg"] = {"lines": 3}
    (run / "_htr_meta.json").write_text(json.dumps(meta), encoding="utf-8")


def test_grep_fold_matches_normalized_line_and_shows_raw(space: Path) -> None:
    """--fold: «Тимофей Петров» знаходить «Тимоѳей Петровъ», без нього — ні."""
    from nyshporka.search import store as ST

    _add_fold_page(space)
    list(ST.ensure_all(["проба"]))
    plain = ST.grep("Тимофей Петров", ["проба"])
    assert plain["total"] == 0 and plain["literal_pages"], "норма бачить кандидата, сирий — ні"
    got = ST.grep("Тимофей Петров", ["проба"], fold=True, context=1)
    assert got["total"] == 1
    h = got["hits"][0]
    assert h["line"] == "сынъ Тимоѳей Петровъ", "у виводі сирий рядок"
    assert h["after"] == ["щелкунъ Иванъ"]
    # великі літери в регексі: норма знімає регістр
    assert ST.grep("ТИМОФЕЙ", ["проба"], fold=True, ignore_case=False)["total"] == 1


def test_grep_fold_keeps_classes_groups_and_quantifiers(space: Path) -> None:
    from nyshporka.search import store as ST

    _add_fold_page(space)
    list(ST.ensure_all(["проба"]))
    # клас і діапазон (ѳ→f у класі), група з альтернативою, ъ перед квантифікатором
    assert ST.grep("Тимо[фѳ]ей", ["проба"], fold=True)["total"] == 1
    assert ST.grep("(Тимофей|Іоаннъ) Петровъ?$", ["проба"], fold=True)["total"] == 1
    assert ST.grep(r"Петр[а-я]*\b", ["проба"], fold=True)["total"] == 2
    assert ST.grep(r"^щелк\w+ Иван", ["проба"], fold=True)["total"] == 1
    # щ → «sc»: квантифікатор не липне до однієї літери
    assert ST.grep(r"щ?елкун", ["проба"], fold=True)["total"] == 1
    # те, чого нема, не з'являється
    assert ST.grep("Тимофей Петров[ы]", ["проба"], fold=True)["total"] == 0
    assert ST.grep("Петров(", ["проба"], fold=True).get("error")


def test_fold_pattern_leaves_metacharacters_alone() -> None:
    import re

    from nyshporka.search.store import fold_pattern

    assert fold_pattern(r"\d+\s\bіван") == r"\d+\s\bivan"
    assert fold_pattern("(?:Тимоѳей|Петр)+") == "(?:timofei|petr)+"
    assert fold_pattern("а.*б{2}") == "a.*(?:b){2}"
    for pat in ["Липовень?к", "[^ъь]ка", "ъ+а", "(?P<n>иван)(?=ъ)"]:
        re.compile(fold_pattern(pat))


def test_cli_grep_fold_flag(space: Path) -> None:
    from nyshporka.cli import app
    from nyshporka.search import store as ST

    _add_fold_page(space)
    list(ST.ensure_all(["проба"]))
    res = runner.invoke(app, ["text", "grep", "Тимофей Петров", "--case", "проба", "--json"])
    got = json.loads(res.output)
    assert got["data"]["total"] == 0
    assert any(w["code"] == "literal_in_norm" and "--fold" in w["text"]
               for w in got["warnings"]), got["warnings"]
    res = runner.invoke(app, ["text", "grep", "Тимофей Петров", "--case", "проба",
                              "--fold", "--json"])
    got = json.loads(res.output)
    assert got["data"]["total"] == 1 and got["data"]["coverage"]["fold"] is True
    assert any(w["code"] == "folded" for w in got["warnings"])


def _automerge(conn) -> int:
    from nyshporka.search import store as ST

    return ST._fts_automerge(conn)


def test_dropping_a_run_hides_its_text_and_keeps_automerge(space: Path) -> None:
    """🔴 Прибирання прогону вимикає злиття сегментів FTS лише на час видалення
    (30.11.2026: ~10 с на сторінку на сторі 74 ГБ). Текст зниклого прогону не
    знаходиться, сусідній — знаходиться, налаштування FTS лишається як було."""
    import shutil

    from nyshporka import htr_store as S
    from nyshporka.search import store as ST

    src = space / "reports" / "htr" / "проба"
    shutil.copytree(src, src.parent / "проба2")
    S._RUNS_CACHE = None
    list(ST.ensure_all(["проба", "проба2"]))
    conn = ST.connect()
    try:
        conn.execute("insert into fts(fts, rank) values('automerge', 7)")
        conn.commit()
        rid = conn.execute("select id from runs where run='проба'").fetchone()[0]
        pids = [p for (p,) in conn.execute("select id from pages where run_id=?", (rid,))]
        ST._begin_write(conn, wait=0)
        ST._delete_run(conn, int(rid))
        assert _automerge(conn) == 7
        conn.commit()
        for pid in pids:
            lo, hi = pid << ST.LINE_BITS, ((pid + 1) << ST.LINE_BITS) - 1
            left = conn.execute("select count(*) from fts where rowid between ? and ?",
                                (lo, hi)).fetchone()[0]
            assert left == 0, "рядки FTS знятого прогону лишились"
        # відкат прибирання повертає і рядки, і налаштування
        rid2 = conn.execute("select id from runs where run='проба2'").fetchone()[0]
        ST._begin_write(conn, wait=0)
        ST._delete_run(conn, int(rid2))
        conn.rollback()
        assert _automerge(conn) == 7
        assert conn.execute("select count(*) from pages where run_id=?",
                            (rid2,)).fetchone()[0] == 2
    finally:
        conn.close()
    got = ST.grep("Липовень", ["проба", "проба2"])
    assert {h["name"] for h in got["hits"]} == {"проба2"}


def test_point_reindex_writes_without_merging_and_keeps_automerge(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """⏱ Точкова переіндексація (`optimize=False`: розкладка, склейка, прийом
    пакета) пише без поступового злиття FTS і скидає записане ще до повернення
    `automerge`: на сторі 75 ГБ злиття коштувало 6–69 с на прогін плівки, і
    `cases batch` на 252 прогонах ішов ~70 хв (09.12.2026). Звичайна збірка
    (`optimize` не задано) зливає як завжди. Налаштування стору не міняється."""
    from nyshporka.search import store as ST

    list(ST.ensure_all(["проба"]))
    conn = ST.connect()
    try:
        conn.execute("insert into fts(fts, rank) values('automerge', 7)")
        conn.commit()
    finally:
        conn.close()
    seen: list[str] = []
    real = ST.connect

    def traced(*a: object, **kw: object) -> object:
        c = real(*a, **kw)  # type: ignore[arg-type]
        c.set_trace_callback(seen.append)
        return c

    monkeypatch.setattr(ST, "connect", traced)

    def order() -> list[str]:
        marks = []
        for q in seen:
            if "values('automerge', 0)" in q:
                marks.append("off")
            elif "values('flush')" in q:
                marks.append("flush")
            elif "'automerge'" in q and "insert into fts" in q:
                marks.append("back")
            elif "insert into fts(rowid" in q.lower() and (not marks or marks[-1] != "ins"):
                marks.append("ins")
            elif q.strip().upper() == "COMMIT" and (not marks or marks[-1] != "commit"):
                marks.append("commit")
        return marks

    list(ST.ensure_all(["проба"], force=True, optimize=False))
    got = order()
    assert "off" in got and "ins" in got[got.index("off"):], got
    tail = got[got.index("ins", got.index("off")):]
    assert tail[:4] == ["ins", "flush", "back", "commit"], got
    c = real()
    try:
        ST._begin_write(c, wait=0)
        ST._delete_run(c, int(c.execute("select id from runs where run='проба'").fetchone()[0]))
        c.commit()
    finally:
        c.close()
    seen.clear()
    list(ST.ensure_all(["проба"]))
    plain = order()
    assert "ins" in plain and plain.count("off") <= 1, plain
    assert plain[plain.index("ins") - 1] != "off", "звичайна збірка мусить зливати"
    c = real(readonly=True)
    try:
        assert _automerge(c) == 7
    finally:
        c.close()
    assert ST.grep("Липовень", ["проба"])["total"] >= 1


def test_reindex_under_the_same_name_shows_only_the_new_text(space: Path) -> None:
    """Перечитаний прогін з тим самим іменем: старий текст зникає з пошуку."""
    from nyshporka.search import store as ST

    list(ST.ensure_all(["проба"]))
    run = space / "reports" / "htr" / "проба"
    (run / "0001.txt").write_text("въ селѣ Тимофеевкѣ\nродился Петръ\n", encoding="utf-8")
    (run / "0002.txt").write_text("Тимофеев\nкѣ приходѣ\n", encoding="utf-8")
    list(ST.ensure_all(["проба"], force=True))
    assert ST.grep("Липовень", ["проба"])["total"] == 0
    assert ST.grep("Тимофеев", ["проба"])["total"] >= 1
    conn = ST.connect(readonly=True)
    try:
        assert _automerge(conn) == ST.FTS_AUTOMERGE_DEFAULT
    finally:
        conn.close()


def test_rename_run_perenosyt_proghin_u_stori(space: Path) -> None:
    """Відгук №26: після `text rename-run` стор знає нове ім'я, а старого — ні."""
    from nyshporka import htr_store as S
    from nyshporka.htr import rename as RN
    from nyshporka.search import store as ST

    list(ST.ensure_all(["проба"]))
    conn = ST.connect(readonly=True)
    try:
        rid = conn.execute("select id from runs where run='проба'").fetchone()[0]
    finally:
        conn.close()
    S._RUNS_CACHE = None
    got = RN.rename("проба", "dazpo-проба")
    assert got["in_store"] == 1 and got["indexed"] == ["dazpo-проба"]
    conn = ST.connect(readonly=True)
    try:
        runs = {r[0]: r[1] for r in conn.execute("select run, id from runs")}
    finally:
        conn.close()
    assert runs == {"dazpo-проба": rid}, "той самий рядок: сторінки й слід пошуку лишаються"
    assert ST.is_fresh("dazpo-проба")


def test_full_index_prunes_rows_of_runs_whose_folder_is_gone(space: Path) -> None:
    """Відгук №39: тека прогону зникла — повна збірка прибирає його рядки й індекс
    декоду; сторінок у `stats` меншає, сусідній прогін лишається."""
    import shutil

    from nyshporka import htr_store as S
    from nyshporka import ops as O
    from nyshporka.search import decode as D
    from nyshporka.search import store as ST

    src = space / "reports" / "htr" / "проба"
    shutil.copytree(src, src.parent / "проба2")
    S._RUNS_CACHE = None
    list(ST.ensure_all(["проба", "проба2"]))
    D.build("проба2")
    assert any(f.name.startswith("проба2.") for f in D.index_dir().iterdir())
    assert ST.stats()["pages"] == 4
    shutil.rmtree(src.parent / "проба2")
    S._RUNS_CACHE = None
    S._CASE_DIR_MEMO.clear()
    assert ST.gone_runs() == ["проба2"]
    env = O.call("text.index", {})
    assert env.ok
    assert env.data["pruned_runs"] == 1
    assert env.data["pages"] == 2
    assert ST.gone_runs() == []
    assert not any(f.name.startswith("проба2.") for f in D.index_dir().iterdir())
    assert any(w.code == "pruned" for w in env.warnings)


def test_prune_refuses_mass_removal_without_flag(space: Path,
                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    """Зникла більшість прогонів (не той корінь, диск не змонтовано) — нічого не
    прибирається без `--prune`, лише тривога."""
    import shutil

    from nyshporka import htr_store as S
    from nyshporka.search import store as ST

    list(ST.ensure_all(["проба"]))
    monkeypatch.setattr(ST, "PRUNE_SAFE_MIN", 0)
    shutil.rmtree(space / "reports" / "htr" / "проба")
    (space / "reports" / "htr").mkdir(exist_ok=True)
    S._RUNS_CACHE = None
    S._CASE_DIR_MEMO.clear()
    got = ST.prune_gone()
    assert got["refused"] and got["pruned"] == 0
    assert ST.stats()["pages"] == 2
    got = ST.prune_gone(allow_mass=True)
    assert got["pruned"] == 1 and ST.stats()["pages"] == 0


def test_prune_refuses_when_runs_root_is_missing(space: Path) -> None:
    import shutil

    from nyshporka.search import store as ST

    list(ST.ensure_all(["проба"]))
    shutil.rmtree(space / "reports" / "htr")
    got = ST.prune_gone(allow_mass=True)
    assert got["refused"] and got["pruned"] == 0


def test_vacuum_shrinks_store_file_after_prune(space: Path) -> None:
    from nyshporka.search import store as ST

    list(ST.ensure_all(["проба"]))
    v = ST.vacuum()
    assert v["before"] > 0 and v["after"] > 0


def test_a_null_box_does_not_break_the_index(space: Path) -> None:
    """🔴 Рамка `null` у `.lines.json` — законна за схемою раннера (рядок без межі й
    базової лінії). Доти `_geometry_for` брав `b[:4]` у кожної, і `TypeError`
    обривав увесь `text index`: сторінка, решта прогону й решта корпусу лишались
    поза стором. Тепер рядок без рамки — просто рядок без геометрії."""
    from nyshporka import htr_store as S
    from nyshporka.search import store as ST

    run = space / "reports" / "htr" / "проба"
    (run / "0001.lines.json").write_text(json.dumps({
        "size": [3000, 4500], "boxes": [[100, 200, 900, 260], None]}), encoding="utf-8")
    (run / "0002.lines.json").write_text(json.dumps({
        "size": [3000, 4500], "boxes": [None, [1, 2]]}), encoding="utf-8")

    assert list(ST.ensure_all(["проба"])) == ["проба"]

    conn = ST.connect(readonly=True)
    pid = ST._page_id(conn, "проба", "0001.jpg")
    assert pid is not None
    assert ST._page_boxes(conn, pid) == {1: (100, 200, 900, 260)}
    # жодної цілої рамки — сторінка без геометрії, а не падіння
    pid2 = ST._page_id(conn, "проба", "0002.jpg")
    assert pid2 is not None and ST._page_boxes(conn, pid2) == {}
    conn.close()
    got = ST.sweep([S._norm("Липовеньке")], ["проба"], thresh=78)
    assert {h["page"] for h in got["hits"]} >= {"0001.jpg"}


def test_sweep_cache_does_not_outlive_a_rebuild_during_the_sweep(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Ключ кешу свіпів — `runs.id`, а SQLite видає звільнений найбільший id
    повторно. Прогін, перебудований іншою сесією, поки свіп рахував, отримував
    той самий id, і результат СТАРОГО тексту лягав у кеш нового — наступні
    пошуки знаходили рядки, яких у тексті вже немає."""
    from nyshporka import htr_store as S
    from nyshporka.search import store as ST

    run = space / "reports" / "htr" / "проба"
    stem = S._norm("Липовеньке")
    list(ST.ensure_all(["проба"]))
    real = ST._sweep_block

    def racing(conn, stems, block, thresh, **kw):
        got = real(conn, stems, block, thresh, **kw)
        # інша сесія перечитала справу, поки цей свіп рахував
        (run / "0001.txt").write_text("иное село\nродился Петръ\n", encoding="utf-8")
        (run / "0002.txt").write_text("приходъ\nКривое село\n", encoding="utf-8")
        meta = json.loads((run / "_htr_meta.json").read_text(encoding="utf-8"))
        meta["model"] = "pysar_cyr_v32.pt"
        (run / "_htr_meta.json").write_text(json.dumps(meta), encoding="utf-8")
        list(ST.ensure_all(["проба"]))
        return got

    monkeypatch.setattr(ST, "_sweep_block", racing)
    ST.sweep([stem], ["проба"], thresh=78)
    monkeypatch.undo()

    again = ST.sweep([stem], ["проба"], thresh=78)
    assert again["hits"] == [], "кеш старого тексту ліг на перебудований прогін"
    assert again["cached"] == 0


def test_schema_migration_drops_the_sweep_cache(space: Path) -> None:
    """Міграція схеми скидає й кеш свіпів: id прогонів нової збірки почнуться з
    одиниці, і старі рядки кешу лягли б на чужі прогони."""
    from nyshporka.search import store as ST

    list(ST.ensure_all(["проба"]))
    conn = ST.connect()
    conn.execute("insert or replace into sweeps(run_id, key, body) values(1, 'k', x'00')")
    conn.execute("update meta set value=? where key='schema'", (str(ST.SCHEMA - 1),))
    conn.commit()
    conn.close()
    conn = ST.connect(migrate=True)
    try:
        # Таблиця має бути (знесена й створена наново) і порожня: «drop без
        # create» лишав би кеш вічно промахуватись (повторна рецензія 13.12.2026).
        assert conn.execute("select count(*) from sweeps").fetchone()[0] == 0
    finally:
        conn.close()


def test_fast_channel_cache_obeys_the_build_mark(space: Path,
                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    """Кеш швидкого каналу пишеться за тим самим правилом: лише під збірку, що
    була на початку свіпу (Tantivy в тестовому середовищі може не стояти —
    сам канал підмінено)."""
    from nyshporka.search import store as ST

    list(ST.ensure_all(["проба"]))
    conn = ST.connect()
    try:
        rid = ST._run_ids(conn, ["проба"])["проба"]
        mark = ST._index_marks(conn, [rid])[rid]
        monkeypatch.setattr(ST, "_sweep_fast", lambda *_a, **_k: {rid: []})
        ST._sweep_fast_cached(conn, ["x"], [rid], 78, "k1", whole=False,
                              built={rid: "інша збірка"})
        ST._sweep_fast_cached(conn, ["x"], [rid], 78, "k2", whole=False,
                              built={rid: mark})
        keys = {k for (k,) in conn.execute("select key from sweeps where run_id=?", (rid,))}
    finally:
        conn.close()
    assert not any(k.startswith("k1") for k in keys)
    assert any(k.startswith("k2") for k in keys)


def test_grep_over_a_scope_with_nothing_fresh_does_not_comb_the_corpus(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Область, у якій жоден прогін не свіжий у сторі (справу ще не внесли),
    доти давала порожній перелік id, а порожній перелік FTS читав як «увесь
    стор»: регекс прочісував корпус, а на нулі — ще й удруге, щоб відкинути
    чуже. Тепер — нуль без жодного проходу й `unindexed` з причиною."""
    import shutil

    from nyshporka import htr_store as S
    from nyshporka.search import store as ST

    src = space / "reports" / "htr" / "проба"
    shutil.copytree(src, src.parent / "свіжа")
    S._RUNS_CACHE = None
    list(ST.ensure_all(["проба"]))      # «свіжа» в стор не внесена
    seen: list[object] = []
    real = ST._fts_rows

    def spy(conn, expr, run_ids, *a, **k):
        seen.append(list(run_ids))
        return real(conn, expr, run_ids, *a, **k)

    monkeypatch.setattr(ST, "_fts_rows", spy)
    got = ST.grep("Липовень", ["свіжа"])
    assert got["hits"] == [] and got["total"] == 0
    assert got["runs"] == 0 and got["unindexed"] == 1 and got["pages"] == 0
    assert [] not in seen, "порожня область пішла в FTS як увесь стор"
    # контроль: та сама справа в сторі знаходиться
    assert ST.grep("Липовень", ["проба"])["total"] >= 1


def test_meta_only_change_of_a_film_run_with_hidden_pages_is_not_a_reread(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Прогін плівки лягає в стор лише живими сторінками, а «змінилась лише
    мета» лічило ВСІ `.txt` теки. Сховане робило лічбу нерівною завжди, і будь-
    яка правка мети такого прогону йшла на повне перечитування (а регекс до того
    бачив його поза стором)."""
    import os
    import time

    from nyshporka.cases import owners as OW
    from nyshporka.search import store as ST

    hid = frozenset({"0002"})
    monkeypatch.setattr(OW, "hidden", lambda run: hid if run == "проба" else None)
    monkeypatch.setattr(OW, "hidden_bulk",
                        lambda names, stamps=None: {n: hid for n in names if n == "проба"})
    run = space / "reports" / "htr" / "проба"
    old = time.time() - 3600
    for f in run.iterdir():
        os.utime(f, (old, old))
    list(ST.ensure_all(["проба"]))
    assert ST.stats()["pages"] == 1, "сховане в стор не лягає"
    meta = json.loads((run / "_htr_meta.json").read_text(encoding="utf-8"))
    meta["project"] = "інший"
    (run / "_htr_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    assert not ST.is_fresh("проба")
    dropped: list[int] = []
    real = ST._delete_run
    monkeypatch.setattr(ST, "_delete_run", lambda c, i: (dropped.append(i), real(c, i)))
    list(ST.ensure_all(["проба"]))
    assert ST.is_fresh("проба") and dropped == [], "текст плівки перечитано даремно"


def test_gzip_index_build_does_not_delete_a_namesake_prefix_run(space: Path) -> None:
    """🔴 Збірка запасного індексу прибирала старі файли шаблоном `{run}.*`, а він
    захоплював і індекс прогону, чиє ім'я починається з `{run}.`: кожна збірка
    одного зносила індекс другого."""
    import shutil

    from nyshporka import htr_store as S
    from nyshporka.search import decode as D

    src = space / "reports" / "htr" / "проба"
    shutil.copytree(src, src.parent / "проба.lat")
    S._RUNS_CACHE = None
    D.build("проба.lat")
    sib = D.index_path("проба.lat", D.stamp_of("проба.lat"))
    assert sib.is_file()
    D.build("проба")
    (src / "0003.txt").write_text("нове\n", encoding="utf-8")
    meta = json.loads((src / "_htr_meta.json").read_text(encoding="utf-8"))
    meta["pages"]["0003.jpg"] = {"lines": 1}
    (src / "_htr_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    S._CACHE.clear()
    D.build("проба")                    # перебудова зі старим індексом поруч
    assert sib.is_file(), "індекс сусіднього прогону знесено"
    olds = [f for f in D.index_dir().glob("проба.*.idx.gz")
            if not f.name.startswith("проба.lat.")]
    assert len(olds) == 1, olds


def test_a_non_utf8_page_does_not_break_the_fallback_index(space: Path) -> None:
    """Стор читає `.txt` з `errors="replace"`, а запасний шлях — суворо: одна
    сторінка в cp1251 валила `decode.build` і показ сторінки винятком."""
    from nyshporka import htr_store as S
    from nyshporka.search import decode as D

    run = space / "reports" / "htr" / "проба"
    (run / "0002.txt").write_bytes("Липовенькомъ приходѣ\n".encode("cp1251", "replace"))
    S._CACHE.clear()
    assert D.build("проба") > 0
    assert S.read_page_text("проба", "0002.jpg") is not None
