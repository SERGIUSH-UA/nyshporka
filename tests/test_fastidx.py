"""⚡ Швидкий передфільтр (Tantivy): та сама відповідь, менше роботи, нуль — свіпом.

🔴 Головне твердження файлу — передфільтр лише звужує, ЩО оцінювати: бал рядка
виносить той самий `_match_unique`, тож знайдене швидким каналом рядок у рядок
збігається зі свіпом триграмами там, де обидва бачать сторінку. А «немає» по
області без свіпу триграмами не друкується.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("tantivy")


@pytest.fixture
def space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Простір із двома прогонами: рід є в «проба», у «чужий» — немає."""
    from nyshporka.core import workspace as W

    (tmp_path / "nyshporka.toml").write_text("[workspace]\nschema = 1\n", encoding="utf-8")
    W.reset()
    W.use(W.Workspace(root=tmp_path, name="тест", origin="test"))
    pages = {
        "проба": {"0001": "въ селѣ Вербівцахъ\nродился Иванъ Вербищинскій\n",
                  "0002": "Священникъ Петръ Р\nкрестилъ младенца\n",
                  "0003": "восприемникъ Павелъ Шевчукъ\n"},
        "чужий": {"0001": "Ковальскій Iосифъ\nи жена его Марія\n"},
    }
    for run, txts in pages.items():
        d = tmp_path / "reports" / "htr" / run
        d.mkdir(parents=True)
        for stem, text in txts.items():
            (d / f"{stem}.txt").write_text(text, encoding="utf-8")
        (d / "_htr_meta.json").write_text(json.dumps({
            "model": "pysar_cyr_v17.pt", "script": "cyrillic",
            "pages": {f"{s}.jpg": {"lines": 2} for s in txts}}), encoding="utf-8")
    from nyshporka import htr_store as S

    monkeypatch.setattr(S, "case_base", lambda: tmp_path)
    monkeypatch.setattr(S, "htr_root", lambda: tmp_path / "reports" / "htr")
    monkeypatch.delenv("NYSH_FAST", raising=False)
    S._CACHE.clear()
    S._RUNS_CACHE = None
    yield tmp_path
    W.reset()


def _build() -> dict:
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    assert list(ST.ensure_all(["проба", "чужий"])) == ["проба", "чужий"]
    conn = ST.connect()
    try:
        return FX.sync(conn)
    finally:
        conn.close()


def _lines(res: dict) -> dict[tuple[str, str, int], int]:
    return {(h["name"], h["page"], h["line_no"]): h["score"] for h in res["hits"]}


def test_the_fast_channel_answers_what_the_trigram_sweep_answers(space: Path) -> None:
    from nyshporka import htr_store as S
    from nyshporka.search import store as ST

    got = _build()
    assert got["added"] == 2 and got["lines"] > 0
    stem = S._norm("Вербищинскій")
    # Швидкий — першим: відповідь свіпу триграмами лягає в кеш, і швидкий канал
    # чесно бере її звідти, нічого не рахуючи (вона не гірша за його власну).
    fast = ST.sweep([stem], ["проба", "чужий"], fast=True)
    slow = ST.sweep([stem], ["проба", "чужий"], fast=False)
    assert _lines(slow), "перевірка беззмістовна: свіп нічого не знайшов"
    assert _lines(fast) == _lines(slow)
    assert fast["fast_runs"] == 2 and slow["fast_runs"] == 0


def test_a_zero_is_confirmed_by_the_trigram_sweep(space: Path,
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Передфільтр, що «нічого не знайшов», не має права сказати «немає»."""
    from nyshporka import htr_store as S
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    _build()
    monkeypatch.setattr(FX, "by_run", lambda *_a, **_k: {})
    stem = S._norm("Вербищинскій")
    res = ST.sweep([stem], ["проба", "чужий"], fast=True)
    assert _lines(res), "нуль передфільтра пройшов без свіпу триграмами"
    assert res["fast_runs"] == 0


def test_a_run_changed_after_the_index_goes_by_the_old_road(space: Path) -> None:
    """Індекс доганяє стор за штампами; прогін, якого він ще не знає, шукається
    свіпом — швидкий канал не бреше про те, чого не бачив."""
    from nyshporka import htr_store as S
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    _build()
    d = space / "reports" / "htr" / "чужий"
    (d / "0002.txt").write_text("свідокъ Iванъ Вербищинскій\n", encoding="utf-8")
    meta = json.loads((d / "_htr_meta.json").read_text(encoding="utf-8"))
    meta["pages"]["0002.jpg"] = {"lines": 1}
    (d / "_htr_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    S._CACHE.clear()
    S._RUNS_CACHE = None
    list(ST.ensure_all(["чужий"]))
    conn = ST.connect()
    try:
        assert FX.covered(conn, [r for (r,) in conn.execute("select id from runs")]) != []
        ids = dict(conn.execute("select run, id from runs").fetchall())
        assert ids["чужий"] not in FX.covered(conn, list(ids.values()))
    finally:
        conn.close()
    stem = S._norm("Вербищинскій")
    res = ST.sweep([stem], ["проба", "чужий"], fast=True)
    assert any(h["name"] == "чужий" for h in res["hits"])
    assert res["fast_runs"] == 1
    assert _build()["added"] == 1


def test_query_terms_follow_the_pilot_scheme() -> None:
    from nyshporka.search import fastidx as FX

    terms = FX.query_terms(["verbiscinskii"])
    assert ("c", "verbiscinskii", 2) in terms
    assert ("c", "erbiscinskii", 1) in terms and ("c", "biscinskii", 1) in terms
    assert ("x", "iiksnicsibrev", 2) in terms and ("y", "verbiscinskii", 2) in terms
    assert ("x", "iiksnicsib", 1) in terms and ("x", "iiksnicsibr", 1) in terms
    # Скорочені форми роду (скорочені форми) — через початок стему.
    assert ("c", "verbi", 1) in terms
    assert FX.query_terms(["sevcuk"]) == [("c", "sevcuk", 2), ("x", "kucves", 1),
                                         ("y", "sevcuk", 1)]


def test_query_terms_are_not_collapsed_by_prefix() -> None:
    """🔴 Префіксний режим Tantivy вужчий за модель «якийсь початок слова в межах
    d»: стем, що є початком іншого, НЕ покриває його (рецензія 20.10.2026 —
    `boliscikiego` бере `boliscinski`, але не `boliscinsk`). Тож прибираються лише
    повтори, і кожна форма роду йде в запит своїм термом."""
    from nyshporka.search import fastidx as FX

    stems = ["boliscinsk", "boliscinski", "boliscinskiego"]
    terms = FX.query_terms(stems)
    for s in stems:
        assert ("c", s, 2) in terms and ("y", s, 2) in terms
    assert len(terms) == len(set(terms))


def test_the_prefix_mode_of_tantivy_is_narrower_than_the_model(tmp_path: Path) -> None:
    """Сторож рішення вище: якщо колись Tantivy почне брати `boliscikiego` коротшим
    стемом, згортання можна буде повернути — а доти воно губить слова."""
    import tantivy

    sb = tantivy.SchemaBuilder()
    sb.add_text_field("c", stored=False, tokenizer_name="default", index_option="basic")
    idx = tantivy.Index(sb.build(), path=str(tmp_path))
    w = idx.writer(15_000_000, 1)
    w.add_document(tantivy.Document(c="boliscikiego"))
    w.commit()
    idx.reload()

    def hits(term: str) -> int:
        q = tantivy.Query.fuzzy_term_query(idx.schema, "c", term, distance=2,
                                           transposition_cost_one=True, prefix=True)
        return idx.searcher().search(q, limit=1, count=True).count or 0

    assert hits("boliscinski") == 1
    assert hits("boliscinsk") == 0


@pytest.mark.parametrize("word", [
    "Григорiймакiймелникъ",    # прізвище в КІНЦІ зліпленого слова — поле x
    "инанасаМелникаМи",        # посередині зліпленого слова — поле y
    "Хмелникъ",                # скалічений початок — x з обрізаним стемом
    "Мел=никъ",                # знак усередині слова (`=` Скриби) — не роздільник
    "Мел҃никъ",           # титло всередині слова — теж
])
def test_the_three_shapes_of_a_mangled_surname_are_found(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, word: str) -> None:
    """🔴 Заради цього в рядка три поля: префіксний автомат бачить лише початок
    терма, а прізвище в шумному декоді сидить у слові скрізь (заміри 20.10.2026)."""
    from nyshporka import htr_store as S
    from nyshporka.core import workspace as W
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    (tmp_path / "nyshporka.toml").write_text("[workspace]\nschema = 1\n", encoding="utf-8")
    W.reset()
    W.use(W.Workspace(root=tmp_path, name="тест", origin="test"))
    d = tmp_path / "reports" / "htr" / "проба"
    d.mkdir(parents=True)
    (d / "0001.txt").write_text(f"свідки були\n{word} зъ села\n", encoding="utf-8")
    (d / "_htr_meta.json").write_text(json.dumps({
        "model": "pysar_cyr_v17.pt", "pages": {"0001.jpg": {"lines": 2}}}), encoding="utf-8")
    monkeypatch.setattr(S, "case_base", lambda: tmp_path)
    monkeypatch.setattr(S, "htr_root", lambda: tmp_path / "reports" / "htr")
    S._CACHE.clear()
    S._RUNS_CACHE = None
    try:
        list(ST.ensure_all(["проба"]))
        conn = ST.connect()
        try:
            FX.sync(conn)
        finally:
            conn.close()
        stem = S._norm("Мельник")
        assert (FX.candidates([stem]) or [None])[0] is not None, f"не знайдено: {word}"
        assert [h["line_no"] for h in ST.sweep([stem], ["проба"], fast=True)["hits"]] == [2]
    finally:
        W.reset()


def test_an_index_of_another_schema_is_rebuilt_not_appended(space: Path) -> None:
    """Старий індекс (документ-сторінка, стан без `schema`) не доповнюється рядками:
    його сегменти іншої схеми, і запит до суміші бреше."""
    from nyshporka.search import fastidx as FX

    old = FX.path()
    old.mkdir(parents=True)
    (old / FX.STATE).write_text('{"1": "старий штамп"}', encoding="utf-8")
    (old / "сегмент.idx").write_text("чужа схема", encoding="utf-8")
    assert not FX.exists()
    assert _build()["added"] == 2
    assert not (old / "сегмент.idx").exists()
    assert FX.exists()


def test_a_folder_without_state_is_not_wiped(space: Path) -> None:
    """🔴 Тека без `runs.json` — найпевніше, перша збірка в іншому процесі, що ще
    не дійшла до коміту. Стерти її означало б вирвати теку з-під письменника."""
    from nyshporka.search import fastidx as FX

    d = FX.path()
    d.mkdir(parents=True)
    (d / "чужий.lock").write_text("пише інший процес", encoding="utf-8")
    _build()
    assert (d / "чужий.lock").exists()


def test_a_run_rebuilt_by_the_store_is_not_covered(space: Path) -> None:
    """Стор перебудовує прогін і за правилами склейки, не міняючи штампа мети:
    індекс такого прогону вже не свіжий (рецензія 20.10.2026). Ознака — новий
    `indexed_at`, який стор ставить на кожну збірку прогону."""
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    _build()
    conn = ST.connect()
    try:
        ids = [r for (r,) in conn.execute("select id from runs")]
        assert sorted(FX.covered(conn, ids)) == sorted(ids)
        conn.execute("update runs set indexed_at='2099-01-01T00:00:00.000001' where id=?",
                     (ids[0],))
        conn.commit()
        assert ids[0] not in FX.covered(conn, ids)
    finally:
        conn.close()


def test_accepting_the_rules_does_not_rebuild_the_fast_index(space: Path) -> None:
    """🔴 `text index --accept-rules` («правила не мінялись») писав новий відбиток
    на кожен прогін, а відбиток входив у позначку індексу: приймання правил
    коштувало перебудови всього індексу (25.10.2026: 16 тис. прогонів, 33 ГБ).
    Текст той самий — індекс не чіпається."""
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    _build()
    conn = ST.connect()
    try:
        ids = [r for (r,) in conn.execute("select id from runs")]
        conn.execute("update runs set rules='інше-правило'")
        conn.commit()
        assert sorted(FX.covered(conn, ids)) == sorted(ids)
        got = FX.sync(conn)
        assert got["added"] == 0 and got["lines"] == 0
    finally:
        conn.close()


def test_entries_with_the_rules_in_the_mark_stay_covered(space: Path) -> None:
    """Позначки 24–25.10.2026 (`at:<t>|<правила>`) — той самий текст."""
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    _build()
    conn = ST.connect()
    try:
        old = {int(r[0]): f"at:{r[1]}|{r[2] or ''}"
               for r in conn.execute("select id, indexed_at, rules from runs")}
        FX._save_state(old)
        assert sorted(FX.covered(conn, list(old))) == sorted(old)
        assert FX.sync(conn)["added"] == 0
        assert all("|" not in v for v in FX.state().values()), "позначки переведено"
    finally:
        conn.close()


def test_a_broken_index_falls_back_to_the_sweep(space: Path,
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    """Індекс лише прискорює: його збій не валить пошук, ті самі прогони йдуть свіпом —
    але лише з дозволу. Без нього пошук повертається з причиною (07.12.2026)."""
    from nyshporka import htr_store as S
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    _build()

    def broken(*_a, **_k):
        raise OSError("індекс побито")

    monkeypatch.setattr(FX, "by_run", broken)
    stem = S._norm("Вербищинскій")
    with pytest.raises(ST.SlowRefused) as got:
        ST.sweep([stem], ["проба", "чужий"], fast=True)
    assert got.value.reason == "unavailable" and "індекс побито" in str(got.value)
    assert "--sweep" in str(got.value)
    with ST.allow_slow():
        res = ST.sweep([stem], ["проба", "чужий"], fast=True)
    assert _lines(res) and res["fast_runs"] == 0


def test_a_too_broad_query_goes_by_the_sweep_before_collecting(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Короткий стем бере п'яту частину корпусу, і збір відповіді валив процес
    відмовою пам'яті в Rust (20.10.2026). Ширший за межу запит не збирається —
    ті самі рядки дає свіп, а серія не перераховує його на кожній справі."""
    from nyshporka import htr_store as S
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    _build()
    stem = S._norm("Вербищинскій")
    slow = ST.sweep([stem], ["проба", "чужий"], fast=False)
    conn = ST.connect()
    try:
        # Кеш свіпу віддав би відповідь, не питаючи індексу.
        conn.execute("delete from sweeps")
        conn.commit()
    finally:
        conn.close()
    FX._ANSWERS.clear()
    FX._BROAD.clear()
    monkeypatch.setattr(FX, "MAX_HITS", 0)
    collected: list[int] = []
    real_collect = FX._collect_part
    monkeypatch.setattr(FX, "_collect_part",
                        lambda *a: collected.append(1) or real_collect(*a))
    with pytest.raises(FX.TooBroad):
        FX.by_run([stem])
    assert not collected, "відповідь збиралась, хоч запит ширший за межу"
    counted: list[int] = []
    real_count = FX._count_part
    monkeypatch.setattr(FX, "_count_part", lambda *a: counted.append(1) or real_count(*a))
    with pytest.raises(FX.TooBroad):
        FX.by_run([stem])
    assert not counted, "заширокий запит перераховано вдруге"
    with pytest.raises(ST.SlowRefused) as refused:
        ST.sweep([stem], ["проба", "чужий"], fast=True)
    # Межа тут — сама стеля, тож пам'ять ні до чого: відмова «заширокий».
    assert refused.value.reason == "too_broad"
    with ST.allow_slow():
        res = ST.sweep([stem], ["проба", "чужий"], fast=True)
    assert _lines(slow), "перевірка беззмістовна: свіп нічого не знайшов"
    assert _lines(res) == _lines(slow) and res["fast_runs"] == 0
    FX._BROAD.clear()


def test_no_state_is_an_error_not_an_empty_answer(space: Path) -> None:
    """Порожня відповідь без стану лягла б у кеш як «тут нічого» — тож помилка."""
    from nyshporka.search import fastidx as FX

    with pytest.raises(OSError):
        FX.by_run(["verbiscinskii"])


def test_text_state_shows_an_index_that_fell_behind(space: Path) -> None:
    """🔴 Відставання індексу пошук не бреше, але й не показує: його каже `text.state`."""
    from nyshporka.ops_text import TextStateArgs, text_state
    from nyshporka.search import fastidx as FX

    _build()
    env = text_state(TextStateArgs())
    fast = env.data["fast"]
    assert {k: fast[k] for k in ("schema", "fresh", "runs", "covered", "behind")} == {
        "schema": FX.SCHEMA, "fresh": True, "runs": 2, "covered": 2, "behind": False}
    assert fast["segments"] >= 1 and fast["merge_pending_docs"] == 0
    assert "fast_behind" not in [w.code for w in env.warnings]
    # Перерваний догін: позначка прогону в стані вже не та, що в сторі.
    st = json.loads((FX.path() / FX.STATE).read_text(encoding="utf-8"))
    first = next(iter(st["runs"]))
    st["runs"][first] = "застаріла|позначка"
    (FX.path() / FX.STATE).write_text(json.dumps(st), encoding="utf-8")
    env = text_state(TextStateArgs())
    assert env.data["fast"]["covered"] == 1 and env.data["fast"]["behind"]
    assert "fast_behind" in [w.code for w in env.warnings]


def test_parallel_build_gives_the_same_index(space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Текст полів воркерами — ті самі кандидати, що й збірка в одному процесі."""
    import concurrent.futures as CF
    import shutil

    from nyshporka import htr_store as S
    from nyshporka.core import cpu
    from nyshporka.search import fastidx as FX

    stems = [S._norm("Вербищинскій"), S._norm("Шевчук")]
    _build()
    one = sorted(FX.candidates(stems))
    shutil.rmtree(FX.path())
    FX._ANSWERS.clear()
    pools: list[int] = []
    real = CF.ProcessPoolExecutor

    class Spy(real):  # type: ignore[misc, valid-type]
        def __init__(self, *a, **kw):
            pools.append(kw.get("max_workers") or 0)
            super().__init__(*a, **kw)

    monkeypatch.setattr(FX, "PARALLEL_PAGES", 0)
    monkeypatch.setattr(cpu, "usable_cores", lambda: 8)
    monkeypatch.setenv("NYSH_SWEEP_WORKERS", "2")
    monkeypatch.setattr(CF, "ProcessPoolExecutor", Spy)
    got = _build()
    assert pools == [2], "воркери не стартували — тест міряв би послідовний шлях"
    assert got["added"] == 2
    assert len(one) >= 2, "перевірка беззмістовна: замало кандидатів"
    assert sorted(FX.candidates(stems)) == one


def test_a_full_build_of_tens_of_thousands_of_runs_fits_the_sql_limit(space: Path) -> None:
    """Повна збірка питає стор про всі прогони разом: 40 тисяч ідентифікаторів не
    мають упертись у стелю параметрів SQLite («too many SQL variables»)."""
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    _build()
    conn = ST.connect(readonly=True)
    try:
        real = [r[0] for r in conn.execute("select id from runs order by id")]
        todo = real + list(range(1_000_000, 1_040_000))
        got = dict(FX._by_run(conn, todo, 2))
    finally:
        conn.close()
    assert len(got) == len(todo)
    assert all(got[rid] for rid in real), "справжні прогони мають дати поля"


def test_a_full_build_waits_for_a_merge_backlog_and_writes_on(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Злиття відстало — повна збірка чекає його й пише далі новим письменником:
    індекс той самий, що без чекання."""
    import shutil

    from nyshporka import htr_store as S
    from nyshporka.search import fastidx as FX

    stems = [S._norm("Вербищинскій"), S._norm("Шевчук"), S._norm("Ковальскій")]
    _build()
    plain = sorted(FX.candidates(stems))
    shutil.rmtree(FX.path())
    FX._ANSWERS.clear()
    opened: list[int] = []
    real = FX._open_writer

    def spy(threads, wait):
        opened.append(threads)
        return real(threads, wait)

    monkeypatch.setattr(FX, "_open_writer", spy)
    monkeypatch.setattr(FX, "COMMIT_EVERY", 1)
    monkeypatch.setattr(FX, "MERGE_BACKLOG_DOCS", -1)
    got = _build()
    assert len(opened) >= 2, "чекання злиття не спрацювало — тест міряв би звичайний шлях"
    assert got["added"] == 2 and not got["busy"]
    assert len(plain) >= 3, "перевірка беззмістовна: замало кандидатів"
    assert sorted(FX.candidates(stems)) == plain


def test_a_writer_taken_during_the_merge_wait_leaves_a_resumable_build(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Поки збірка чекала злиття, письменника взяв інший процес: зроблене
    збережено, відповідь каже `busy`, наступний догін доробляє решту."""
    from nyshporka import htr_store as S
    from nyshporka.search import fastidx as FX

    real = FX._open_writer
    calls: list[int] = []

    def once(threads, wait):
        # Перші два відкриття — зведення черги на старті й сам письменник
        # збірки; третє, після чекання злиття, уже «зайняте».
        calls.append(threads)
        return real(threads, wait) if len(calls) <= 2 else None

    monkeypatch.setattr(FX, "_open_writer", once)
    monkeypatch.setattr(FX, "COMMIT_EVERY", 1)
    monkeypatch.setattr(FX, "MERGE_BACKLOG_DOCS", -1)
    got = _build()
    assert got["busy"] and got["added"] == 1
    assert len(FX.state()) == 1
    monkeypatch.setattr(FX, "_open_writer", real)
    monkeypatch.setattr(FX, "MERGE_BACKLOG_DOCS", 10**12)
    again = _build()
    assert again["added"] == 1 and not again["busy"]
    assert len(FX.state()) == 2
    stems = [S._norm("Вербищинскій"), S._norm("Ковальскій")]
    assert len(FX.candidates(stems)) >= 2


def test_parallel_rerank_gives_the_same_rows(space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Дооцінка воркерами — ті самі рядки й бали, що в одному процесі."""
    import concurrent.futures as CF

    from nyshporka import htr_store as S
    from nyshporka.search import store as ST

    _build()
    stems = [S._norm("Вербищинскій"), S._norm("Шевчук")]
    pools: list[int] = []
    real = CF.ProcessPoolExecutor

    class Spy(real):  # type: ignore[misc, valid-type]
        def __init__(self, *a, **kw):
            pools.append(kw.get("max_workers") or 0)
            super().__init__(*a, **kw)

    conn = ST.connect(readonly=True)
    try:
        ids = [r for (r,) in conn.execute("select id from runs")]
        one = ST._sweep_fast(conn, stems, ids, 78)
        monkeypatch.setattr(ST, "FAST_PARALLEL_PAGES", 1)
        monkeypatch.setattr(ST, "FAST_CHUNK_PAGES", 1)
        monkeypatch.setenv("NYSH_SWEEP_WORKERS", "2")
        monkeypatch.setattr(CF, "ProcessPoolExecutor", Spy)
        many = ST._sweep_fast(conn, stems, ids, 78)
    finally:
        conn.close()
    assert pools == [2], "воркери не стартували — тест міряв би послідовний шлях"
    assert sum(len(v) for v in one.values()) >= 2, "перевірка беззмістовна: замало знайденого"
    assert {k: sorted(v) for k, v in one.items()} == {k: sorted(v) for k, v in many.items()}


def test_threaded_query_gives_the_same_candidates(space: Path,
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    """Терми частинами в потоках — та сама множина рядків, що одним запитом."""
    from nyshporka import htr_store as S
    from nyshporka.search import fastidx as FX

    _build()
    stems = [S._norm("Вербищинскій"), S._norm("Шевчук")]
    monkeypatch.setattr(FX, "QUERY_THREADS", 1)
    FX._ANSWERS.clear()
    one = FX.candidates(stems)
    monkeypatch.setattr(FX, "QUERY_THREADS", 4)
    FX._ANSWERS.clear()
    many = FX.candidates(stems)
    assert one and one == many


def test_a_stop_caches_nothing(space: Path) -> None:
    """«Стоп» посеред швидкого каналу: пошук каже, що спинений, і обірвана
    відповідь не лягає в кеш як повна (рецензія 20.10.2026)."""
    from nyshporka import htr_store as S
    from nyshporka.search import store as ST

    _build()
    stem = S._norm("Вербищинскій")
    res = ST.sweep([stem], ["проба", "чужий"], fast=True, cancel=lambda: True)
    assert res["cancelled"] is True
    conn = ST.connect(readonly=True)
    try:
        assert conn.execute("select count(*) from sweeps where key like ?",
                            ("%" + ST.FAST_KEY_SUFFIX + "%",)).fetchone()[0] == 0
    finally:
        conn.close()


def test_a_fast_zero_is_confirmed_even_beside_cached_hits(space: Path,
                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Хіти з кешу свіпу по ІНШОМУ прогону області не підтверджують нуля
    швидкого каналу: ці прогони однаково проходить свіп (рецензія 20.10.2026)."""
    from nyshporka import htr_store as S
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    d = space / "reports" / "htr" / "чужий"
    (d / "0002.txt").write_text("свідокъ Шевчукъ\n", encoding="utf-8")
    meta = json.loads((d / "_htr_meta.json").read_text(encoding="utf-8"))
    meta["pages"]["0002.jpg"] = {"lines": 1}
    (d / "_htr_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    S._CACHE.clear()
    S._RUNS_CACHE = None
    _build()
    stem = S._norm("Шевчук")
    assert ST.sweep([stem], ["чужий"], fast=False)["hits"], "кеш свіпу не наповнився"
    monkeypatch.setattr(FX, "by_run", lambda *_a, **_k: {})
    res = ST.sweep([stem], ["проба", "чужий"], fast=True)
    assert {h["name"] for h in res["hits"]} == {"проба", "чужий"}


def test_own_mapped_index_pages_count_as_free(monkeypatch: pytest.MonkeyPatch) -> None:
    """Сторінки індексу, відображені самим процесом, — не нестача пам'яті (08.12.2026).

    Windows: робочий набір 10 ГБ при 0,9 ГБ приватної — 9,1 ГБ це файли індексу,
    і межа збігів рахується так, ніби їх немає в пам'яті.
    """
    from types import SimpleNamespace

    import psutil

    from nyshporka.search import fastidx as FX

    gb = 1024 ** 3
    monkeypatch.setattr(psutil, "virtual_memory", lambda: SimpleNamespace(available=gb // 2))
    monkeypatch.setattr(psutil, "Process", lambda *_a: SimpleNamespace(
        memory_info=lambda: SimpleNamespace(wset=10 * gb, private=gb)))
    assert FX.free_memory() == gb // 2 + 9 * gb
    assert FX.max_hits() == min(FX.MAX_HITS, int((gb // 2 + 9 * gb) * FX.HIT_MEM_SHARE / FX.HIT_BYTES))
    # Linux: у memory_info немає `private` — `available` уже враховує кеш файлів.
    monkeypatch.setattr(psutil, "Process", lambda *_a: SimpleNamespace(
        memory_info=lambda: SimpleNamespace(rss=10 * gb, vms=12 * gb)))
    assert FX.free_memory() == gb // 2


def test_free_memory_lowers_the_hit_limit(space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Слабка машина: межу збігів знижує вільна пам'ять, і запит іде свіпом — ті самі рядки."""
    from types import SimpleNamespace

    import psutil

    from nyshporka import htr_store as S
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    _build()
    stem = S._norm("Вербищинскій")
    slow = ST.sweep([stem], ["проба", "чужий"], fast=False)
    monkeypatch.setattr(FX, "_own_mapped", lambda: 0)
    monkeypatch.setattr(psutil, "virtual_memory",
                        lambda: SimpleNamespace(available=10 ** 12))
    assert FX.max_hits() == FX.MAX_HITS                  # багато пам'яті — стеля
    monkeypatch.setattr(psutil, "virtual_memory",
                        lambda: SimpleNamespace(available=FX.HIT_BYTES))
    assert FX.max_hits() == 0                            # пам'яті ні на що
    conn = ST.connect()
    try:
        conn.execute("delete from sweeps")
        conn.commit()
    finally:
        conn.close()
    FX._ANSWERS.clear()
    FX._BROAD.clear()
    with pytest.raises(FX.TooBroad) as broad:
        FX.by_run([stem])
    assert broad.value.by_memory, "межу дала пам'ять, а не ширина запиту"
    # 🔴 Без дозволу — не мовчазний свіп, а відмова з причиною «пам'ять» і виходом.
    with pytest.raises(ST.SlowRefused) as refused:
        ST.sweep([stem], ["проба", "чужий"], fast=True)
    assert refused.value.reason == "memory"
    assert "пам'яті" in str(refused.value) and "--sweep" in str(refused.value)
    with ST.allow_slow():
        res = ST.sweep([stem], ["проба", "чужий"], fast=True)
    assert _lines(slow) and _lines(res) == _lines(slow) and res["fast_runs"] == 0
    # відмову дала пам'ять цього моменту — у кеш вона не лягає
    assert not FX._BROAD
    monkeypatch.setattr(psutil, "virtual_memory",
                        lambda: SimpleNamespace(available=10 ** 12))
    assert FX.by_run([stem])
    FX._BROAD.clear()


def test_answer_pairs_are_sorted_within_each_run(space: Path) -> None:
    """Збір іде без порядку поля (пам'ять) — порядок пар наводить `by_run`."""
    from nyshporka import htr_store as S
    from nyshporka.search import fastidx as FX

    _build()
    FX._ANSWERS.clear()
    got = FX.by_run([S._norm("Вербищинскій"), S._norm("Шевчук")])
    assert got and all(pairs == sorted(pairs) for pairs in got.values())


def test_a_meta_only_change_does_not_rebuild_the_fast_index(space: Path) -> None:
    """Стор оновлює штамп, коли змінилась лише мета; індекс — не перебудовує.

    🔴 Правка мет 9 361 прогону (23.10.2026) змушувала індекс перебудовувати їх
    усі — години й гігабайти пам'яті, — хоч текст той самий.
    """
    import os
    import time

    from nyshporka import htr_store as S
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    old = time.time() - 3600
    for f in (space / "reports" / "htr").rglob("*"):
        if f.is_file():
            os.utime(f, (old, old))
    _build()
    d = space / "reports" / "htr" / "чужий"
    meta = json.loads((d / "_htr_meta.json").read_text(encoding="utf-8"))
    meta["project"] = ""
    (d / "_htr_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    S._CACHE.clear()
    S._RUNS_CACHE = None
    got = _build()
    assert got["added"] == 0, "лише мета — індекс не перебудовано"
    conn = ST.connect()
    try:
        ids = [r for (r,) in conn.execute("select id from runs")]
        assert sorted(FX.covered(conn, ids)) == sorted(ids)
    finally:
        conn.close()


def test_entries_written_with_stamps_move_to_the_text_mark_without_a_rebuild(space: Path) -> None:
    """Індекс, зібраний до 0.37, ключував прогони штампом; збіг — той самий текст."""
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    _build()
    conn = ST.connect()
    try:
        legacy = {int(r[0]): f"{r[1]}|{r[2] or ''}"
                  for r in conn.execute("select id, stamp, rules from runs")}
        FX._save_state(legacy)
        assert sorted(FX.covered(conn, list(legacy))) == sorted(legacy), "давні записи — охоплені"
        got = FX.sync(conn)
        assert got["added"] == 0
        assert all(v.startswith("at:") for v in FX.state().values())
    finally:
        conn.close()


def test_a_scoped_sync_takes_only_the_named_runs(space: Path,
                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    """`text index --case X` доганяє швидкий індекс лише для X: доти він доганяв
    увесь корпус і чекав на злиття сегментів — хвилини на кожну справу
    (25.10.2026). Решта прогонів лишається неохопленою до повного догону."""
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    monkeypatch.setattr(FX, "CATCHUP_LINES", 0)
    assert list(ST.ensure_all(["проба", "чужий"])) == ["проба", "чужий"]
    conn = ST.connect()
    try:
        ids = {r: int(i) for i, r in conn.execute("select id, run from runs")}
        got = FX.sync(conn, only={ids["проба"]})
        assert got["added"] == 1
        assert FX.covered(conn, list(ids.values())) == [ids["проба"]]
        full = FX.sync(conn)
        assert full["added"] == 1, "повний догін бере те, що точковий лишив"
        assert sorted(FX.covered(conn, list(ids.values()))) == sorted(ids.values())
    finally:
        conn.close()


def test_text_index_for_a_case_does_not_touch_other_runs(space: Path,
                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka.ops_text import _fast_sync
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    monkeypatch.setattr(FX, "CATCHUP_LINES", 0)
    list(ST.ensure_all(["проба", "чужий"]))
    got = _fast_sync(True, ["чужий"])
    assert got["added"] == 1 and not got.get("error")
    conn = ST.connect()
    try:
        ids = {r: int(i) for i, r in conn.execute("select id, run from runs")}
        assert FX.covered(conn, list(ids.values())) == [ids["чужий"]]
    finally:
        conn.close()


# ── політика сегментів, замок письменника, догоняння ────────────────────────
def _more_runs(space: Path, n: int) -> list[str]:
    """Ще `n` малих прогонів у просторі (стор збирає їх звичайним шляхом)."""
    from nyshporka import htr_store as S
    from nyshporka.search import store as ST

    names = []
    for i in range(n):
        name = f"малий{i:02d}"
        d = space / "reports" / "htr" / name
        d.mkdir(parents=True)
        (d / "0001.txt").write_text(f"въ селѣ Вербівцахъ\nродился Иванъ {i} Вербищинскій\n",
                                    encoding="utf-8")
        (d / "_htr_meta.json").write_text(json.dumps({
            "model": "pysar_cyr_v17.pt", "script": "cyrillic",
            "pages": {"0001.jpg": {"lines": 2}}}), encoding="utf-8")
        names.append(name)
    S._CACHE.clear()
    S._RUNS_CACHE = None
    list(ST.ensure_all(names))
    return names


def _ids(conn, names: list[str]) -> dict[str, int]:
    return {r: int(i) for i, r in conn.execute("select id, run from runs") if r in names}


def test_point_syncs_keep_the_segment_count_bounded(space: Path,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Точковий догін без злиття: кожна справа — нові сегменти, і після сотень
    справ пошук ходить по тисячах (tantivy-py не вміє злити вибране, а типове
    злиття вмирає разом із письменником, якого кидають одразу після коміту)."""
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    monkeypatch.setattr(FX, "CATCHUP_LINES", 0)    # інакше перша справа забере всі
    names = _more_runs(space, 30)
    conn = ST.connect()
    try:
        ids = _ids(conn, names)
        worst = 0
        for rid in ids.values():
            assert not FX.sync(conn, only={rid})["busy"]
            worst = max(worst, len(FX.segment_docs()))
        assert worst < 2 * FX.MERGE_MIN_SEGMENTS, f"сегментів до {worst}: злиття не відбувається"
        assert sorted(FX.covered(conn, list(ids.values()))) == sorted(ids.values())
    finally:
        conn.close()


def _count_merge_waits(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Скільки разів письменники догону чекали злиття (`wait_merging_threads`).

    🔴 Купу сегментів тести не рахують: дрібні тестові сегменти Tantivy зливає за
    мілісекунди, і на повільній машині злиття встигає дописати `meta.json` ще до
    того, як письменника відпущено (CI 16–18.12.2026: 12 точкових догонів дали
    2 сегменти замість 12; відтворено затримкою 0,3 с перед `del w`). Поведінка
    коду — чекав він злиття чи ні — від цього не залежить."""
    from nyshporka.search import fastidx as FX

    waits = [0]
    real = FX._open_writer

    class Spy:
        def __init__(self, w: Any) -> None:
            self._w = w

        def wait_merging_threads(self) -> None:
            waits[0] += 1
            self._w.wait_merging_threads()

        def __getattr__(self, name: str) -> Any:
            return getattr(self._w, name)

    def spied(threads: int, wait: float) -> Any:
        w = real(threads, wait)
        return None if w is None else Spy(w)

    monkeypatch.setattr(FX, "_open_writer", spied)
    return waits


def test_without_the_merge_wait_the_writer_is_released_at_once(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Контроль до попереднього: з нульовою межею очікування точковий догін злиття
    не чекає — письменник відпускається одразу після коміту. 29 з 30 у CI 16.12.2026 —
    це пропущений догін (`busy`), тому догін тут не має бути зайнятим."""
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    monkeypatch.setattr(FX, "MERGE_WAIT_DOCS", -1)
    monkeypatch.setattr(FX, "CATCHUP_LINES", 0)
    names = _more_runs(space, 30)
    waits = _count_merge_waits(monkeypatch)
    conn = ST.connect()
    try:
        for rid in _ids(conn, names).values():
            assert not FX.sync(conn, only={rid})["busy"]
        assert waits[0] == 0
    finally:
        conn.close()


def test_merge_plan_matches_tantivy(tmp_path: Path) -> None:
    """Розрахунок злиття (`merge_plan`) збігається з тим, що робить Tantivy."""
    import tantivy

    from nyshporka.search import fastidx as FX

    d = tmp_path / "idx"
    d.mkdir()
    index = tantivy.Index(FX._schema(), path=str(d), reuse=True)
    index.register_tokenizer(FX.TOKENIZER, FX._analyzer())
    for rid, n in enumerate([30] * 9 + [12_000] * 3 + [500] * 2, 1):
        w = index.writer(15_000_000, 1)
        for i in range(n):
            w.add_document(tantivy.Document(pid=rid, ln=i, run=rid, c="слово", x="овол", y=""))
        w.commit()
        del w

    def segments() -> list[tuple[int, int]]:
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        return [(s["max_doc"], s["max_doc"] - ((s.get("deletes") or {}).get("num_deleted_docs") or 0))
                for s in meta["segments"]]

    before = segments()
    plan = FX.merge_plan(before)
    assert plan, "перевірка беззмістовна: нема що зливати"
    w = index.writer(15_000_000, 1)
    w.commit()
    w.wait_merging_threads()
    after = segments()
    merged = {x for g in plan for x in g}
    kept = [sg for sg in before if sg[1] not in merged]
    expect = sorted(kept + [(sum(g), sum(g)) for g in plan])
    assert sorted(after) == expect
    assert FX.merge_plan(after) == []


def test_merge_plan_leaves_giant_levels_to_the_full_sync() -> None:
    """Вісім сегментів по 6–10 млн — це години; 8 малих — секунди: ціна різна."""
    from nyshporka.search import fastidx as FX

    small = [(30, 30)] * 8
    giant = [(8_000_000, 8_000_000)] * 8
    assert FX.merge_cost(small) == 240 <= FX.MERGE_WAIT_DOCS
    assert FX.merge_cost(giant) == 64_000_000 > FX.MERGE_WAIT_DOCS
    # Сегмент понад межу не зливається нізащо; сім — ще не рівень.
    assert FX.merge_cost([(11_000_000, 11_000_000)] * 20) == 0
    assert FX.merge_cost(giant[:7]) == 0


def test_an_expensive_merge_is_not_awaited_and_is_named(space: Path,
                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    """Дорогу каскаду точковий догін не чекає й називає. Ціну задано тут: справжня
    купа тестових сегментів на повільній машині зливається сама (`_count_merge_waits`)."""
    from nyshporka.ops_text import TextIndexArgs, text_index
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    names = _more_runs(space, 3)
    monkeypatch.setattr(FX, "CATCHUP_LINES", 0)
    monkeypatch.setattr(FX, "merge_cost", lambda segments=None: FX.MERGE_WAIT_DOCS + 1)
    waits = _count_merge_waits(monkeypatch)
    conn = ST.connect()
    try:
        for rid in [i for n, i in _ids(conn, names).items() if n != names[-1]]:
            got = FX.sync(conn, only={rid})
            assert not got["busy"]
            assert got["merge_pending_docs"] == FX.MERGE_WAIT_DOCS + 1, "дорога каскада названа"
    finally:
        conn.close()
    env = text_index(TextIndexArgs(case=names[-1]))
    assert "fast_merge_due" in [w.code for w in env.warnings]
    assert env.data["fast"]["merge_pending_docs"] > 0
    assert waits[0] == 0


def test_the_full_sync_merges_even_when_there_is_nothing_to_add(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`text index --fast` на вже догнаному індексі мусить зливати: інакше
    чекаюче злиття ніхто ніколи не зробить. Чекаюче злиття задано ціною: справжня
    купа тестових сегментів на повільній машині зливається сама (`_count_merge_waits`)."""
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    names = _more_runs(space, 12)
    monkeypatch.setattr(FX, "MERGE_WAIT_DOCS", -1)
    monkeypatch.setattr(FX, "CATCHUP_LINES", 0)
    conn = ST.connect()
    try:
        for rid in _ids(conn, names).values():
            assert not FX.sync(conn, only={rid})["busy"]
        piled = len(FX.segment_docs())
        got = FX.sync(conn)
        assert got["added"] == len([r for r in conn.execute("select 1 from runs")]) - 12
        real_cost = FX.merge_cost
        monkeypatch.setattr(FX, "merge_cost", lambda segments=None: 1)
        waits = _count_merge_waits(monkeypatch)
        got = FX.sync(conn)
        assert got["added"] == 0
        assert got["merged"] is True and waits[0] == 1
        monkeypatch.setattr(FX, "merge_cost", real_cost)
        assert len(FX.segment_docs()) <= piled
        assert FX.segments_state()["merge_pending_docs"] == 0
    finally:
        conn.close()


def test_a_busy_writer_is_waited_for_a_while(space: Path,
                                             monkeypatch: pytest.MonkeyPatch) -> None:
    """Наглядачі хмари кличуть `text index --case` одночасно: чужий точковий
    догін триває секунди, і пропускати свою справу через нього — марно."""
    import threading
    import time

    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    monkeypatch.setattr(FX, "CATCHUP_LINES", 0)
    names = _more_runs(space, 2)
    conn = ST.connect()
    try:
        ids = _ids(conn, names)
        FX.sync(conn, only={ids[names[0]]})
        box = [FX._open(create=False).writer(15_000_000, 1)]
        assert FX.sync(conn, only={ids[names[1]]})["busy"] is True, "без очікування — busy"

        def free() -> None:
            time.sleep(1.0)
            box.clear()            # писаря відпущено: замок вільний

        t = threading.Thread(target=free)
        t.start()
        started = time.monotonic()
        got = FX.sync(conn, only={ids[names[1]]}, lock_wait=15)
        t.join()
        assert got["busy"] is False and got["added"] == 1
        assert time.monotonic() - started >= 0.9, "чекав, а не пройшов повз замок"
    finally:
        conn.close()


def test_a_run_missed_by_busy_is_caught_up_by_the_next_scoped_sync(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Справа, що отримала `busy`, догонялась лише власним повтором. Тепер
    наступний точковий догін ІНШОЇ справи бере й її (в межах `CATCHUP_LINES`)."""
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    default = FX.CATCHUP_LINES
    monkeypatch.setattr(FX, "CATCHUP_LINES", 0)
    names = _more_runs(space, 3)
    conn = ST.connect()
    try:
        ids = _ids(conn, names)
        a, b, c = (ids[n] for n in names)
        FX.sync(conn, only={a})
        holder = FX._open(create=False).writer(15_000_000, 1)
        assert FX.sync(conn, only={b})["busy"] is True       # b пропущено
        del holder
        assert b not in FX.covered(conn, [a, b, c])
        monkeypatch.setattr(FX, "CATCHUP_LINES", default)
        got = FX.sync(conn, only={c})
        assert got["catchup"] >= 1
        assert {b, c} <= set(FX.covered(conn, [a, b, c]))
    finally:
        conn.close()


def test_catchup_takes_the_small_leftovers_first_and_within_the_budget(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    names = _more_runs(space, 3)
    conn = ST.connect()
    try:
        ids = _ids(conn, names)
        sizes = {rid: n for rid, n in conn.execute("select id, lines from runs")}
        a, b, c = (ids[n] for n in names)
        conn.execute("update runs set lines=1000000 where id=?", (b,))
        conn.commit()
        monkeypatch.setattr(FX, "CATCHUP_LINES", sizes[c] + 1)
        got = FX.sync(conn, only={a})
        assert got["catchup"] == 1
        cov = set(FX.covered(conn, [a, b, c]))
        assert a in cov and c in cov and b not in cov, "великий хвіст не вписався в межу"
    finally:
        conn.close()


def test_a_scoped_sync_does_not_wipe_an_index_of_another_schema(space: Path) -> None:
    """🔴 Старий індекс точково не зноситься: індекс з однією справою виглядав би
    повним, а решту корпусу пошук мовчки брав би свіпом."""
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    names = _more_runs(space, 1)
    old = FX.path()
    old.mkdir(parents=True)
    (old / FX.STATE).write_text('{"schema": 1, "runs": {"1": "x"}}', encoding="utf-8")
    (old / "сегмент.idx").write_text("чужа схема", encoding="utf-8")
    conn = ST.connect()
    try:
        got = FX.sync(conn, only={_ids(conn, names)[names[0]]})
    finally:
        conn.close()
    assert got["schema_old"] and got["added"] == 0
    assert (old / "сегмент.idx").exists()


def test_a_small_scoped_sync_uses_one_writer_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    """Кожен потік письменника лишає свій сегмент: малій справі — один."""
    from nyshporka.search import fastidx as FX

    monkeypatch.setattr(FX, "_writer_threads", lambda: 8)
    assert FX._point_threads(5_000) == 1
    assert FX._point_threads(250_000) == 2
    assert FX._point_threads(50_000_000) == 8


def test_scoped_store_stats_count_only_the_named_runs(space: Path) -> None:
    from nyshporka.search import store as ST

    list(ST.ensure_all(["проба", "чужий"]))
    one = ST.stats(["проба"])
    both = ST.stats()
    assert (one["runs"], one["indexed"], one["stale"]) == (1, 1, 0)
    assert both["runs"] == 2
    assert one["pages"] == both["pages"], "розмір стору — цілого"


def test_text_index_for_a_case_never_optimizes_the_whole_store(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 `optimize` FTS зливає сегменти ВСЬОГО стору під замком на запис: на 52 ГБ
    `--rebuild --case X` висів годинами. Для названої справи його нема; без справи
    (повна збірка) — лишається."""
    from nyshporka.ops_text import TextIndexArgs, text_index
    from nyshporka.search import store as ST

    seen: list[object] = []
    real = ST.ensure_all
    monkeypatch.setattr(ST, "ensure_all",
                        lambda runs, **kw: seen.append(kw.get("optimize")) or real(runs, **kw))
    text_index(TextIndexArgs(case="проба", rebuild=True))
    text_index(TextIndexArgs(rebuild=True))
    assert seen == [False, None]


def _segment_files_outside_managed() -> list[str]:
    """Файли сегментів на диску, яких Tantivy не веде: їх не прибере жодне злиття."""
    from nyshporka.search import fastidx as FX

    d = FX.path()
    managed = set(json.loads((d / ".managed.json").read_text(encoding="utf-8")))
    return sorted(p.name for p in d.iterdir()
                  if len(p.name.split(".")[0]) == 32 and p.name not in managed)


def test_a_writer_that_waited_for_another_keeps_its_files_managed(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Tantivy читає перелік своїх файлів (`.managed.json`) лише при відкритті індексу
    і переписує його цілим з кожним новим файлом. Догін відкривав індекс, потім чекав
    чужого письменника, і після замка затирав у переліку чужий щойно записаний
    сегмент. Злитий згодом, той сегмент лишався на диску назавжди: 30.11.2026 так
    назбиралось 28 сегментів, 5,8 ГБ (знайдено 16.12)."""
    import threading
    import time

    import tantivy

    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    monkeypatch.setattr(FX, "CATCHUP_LINES", 0)
    names = _more_runs(space, 2)
    conn = ST.connect()
    try:
        ids = _ids(conn, names)
        FX.sync(conn, only={ids[names[0]]})
        taken = threading.Event()

        def other() -> None:
            # «Інший процес»: власний індекс і письменник; пише, поки догін чекає замка.
            w = FX._open(create=False).writer(15_000_000, 1)
            taken.set()
            time.sleep(1.0)
            w.add_document(tantivy.Document(pid=999_999, ln=1, run=999_999,
                                            c="чужий", x="йижуч", y="чужий"))
            w.commit()
            w.wait_merging_threads()        # письменника віддано: замок вільний

        t = threading.Thread(target=other)
        t.start()
        assert taken.wait(10)
        got = FX.sync(conn, only={ids[names[1]]}, lock_wait=15)
        t.join()
        assert got["busy"] is False and got["added"] == 1
        assert _segment_files_outside_managed() == []
    finally:
        conn.close()


def _marks_moving(monkeypatch: pytest.MonkeyPatch, *names: str) -> list[int]:
    """Відбитки названих файлів індексу міняються на кожному погляді; решта — справжні.
    Повертає лічильник відкриттів індексу."""
    import itertools

    from nyshporka.search import fastidx as FX

    tick = itertools.count()
    real_mark, real_open = FX._mark, FX._open
    opened: list[int] = []

    def mark(name: str):
        return (next(tick), 0, 0) if name in names else real_mark(name)

    def open_(create: bool):
        opened.append(1)
        return real_open(create)

    monkeypatch.setattr(FX, "_mark", mark)
    monkeypatch.setattr(FX, "_open", open_)
    return opened


def test_a_released_merge_rewriting_the_list_does_not_make_the_writer_busy(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Злиття письменника, відпущеного точковим догоном без чекання, переписує
    `.managed.json` уже без замка, поки не скінчиться. 0.55.1–0.55.2 на це
    перевідкривали індекс і віддавали `busy` (CI Windows 16.12.2026: 16 серій з 30):
    прогін наглядача пропадав до наступного догону. `meta.json` таке злиття не
    чіпає (CI 16.12.2026: 0 з 180 змін переліку) — тож змінений лише перелік означає
    «брати письменника». Письменник береться на першій же звірці, до будь-якого
    дедлайну, тож тест покриває й шлях наглядачів (CLI, `LOCK_WAIT_SEC`)."""
    from nyshporka.search import fastidx as FX

    _build()
    opened = _marks_moving(monkeypatch, FX.MANAGED)
    w = FX._open_writer(1, 0.0)
    try:
        assert w is not None
        assert len(opened) == 1, "перевідкриття на чуже злиття — лише марна ціна"
    finally:
        del w


def test_a_commit_between_open_and_lock_still_reopens(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Змінились і перелік, і `meta.json` — між відкриттям і замком закомітив чужий
    письменник, і перелік нашого індексу застарів: відкрити наново (без чекання —
    після кількох спроб `busy`)."""
    from nyshporka.search import fastidx as FX

    _build()
    opened = _marks_moving(monkeypatch, FX.MANAGED, "meta.json")
    assert FX._open_writer(1, 0.0) is None
    assert len(opened) >= 2


def _plant_orphans(n: int = 2) -> list[Path]:
    """Нічийні «файли сегментів»: немає ні в meta.json, ні в .managed.json."""
    from nyshporka.search import fastidx as FX

    out = []
    for i in range(n):
        for ext in ("idx", "term", "7.del"):
            f = FX.path() / f"{i:032x}.{ext}"
            f.write_bytes(b"x" * 100)
            out.append(f)
    return out


def _age_meta(seconds: float = 3600) -> None:
    import os
    import time

    from nyshporka.search import fastidx as FX

    old = time.time() - seconds
    os.utime(FX.path() / "meta.json", (old, old))


def test_a_full_sync_sweeps_segment_files_nobody_manages(space: Path) -> None:
    """🔴 Файли сегментів поза `.managed.json` і поза живими Tantivy не прибирає ніколи
    (30.11.2026 — 5,8 ГБ): повний догін знімає їх сам, а живі сегменти, перелік і
    службові файли лишаються, і пошук дає те саме."""
    from nyshporka import htr_store as S
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    _build()
    stems = [S._norm("Вербищинскій"), S._norm("Ковальскій")]
    before = sorted(FX.candidates(stems))
    keep = sorted(p.name for p in FX.path().iterdir())
    # Живий сегмент, що випав із переліку (так його губить гонка письменників), — не сміття.
    live = json.loads((FX.path() / "meta.json").read_text(encoding="utf-8"))["segments"]
    lost = live[0]["segment_id"].replace("-", "")
    managed = json.loads((FX.path() / ".managed.json").read_text(encoding="utf-8"))
    (FX.path() / ".managed.json").write_text(
        json.dumps([m for m in managed if not m.startswith(lost)]), encoding="utf-8")
    assert any(p.name.startswith(lost) for p in FX.path().iterdir())
    (FX.path() / "нотатка.txt").write_text("чуже", encoding="utf-8")
    planted = _plant_orphans()
    _age_meta()
    conn = ST.connect()
    try:
        got = FX.sync(conn)
    finally:
        conn.close()
    assert got["swept"] == {"files": len(planted), "bytes": 100 * len(planted)}
    assert not any(f.exists() for f in planted)
    assert sorted(p.name for p in FX.path().iterdir() if p.name != "нотатка.txt") == keep
    assert (FX.path() / "нотатка.txt").exists()
    FX._ANSWERS.clear()
    assert sorted(FX.candidates(stems)) == before


def test_a_point_sync_never_sweeps(space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Точковий догін кличуть наглядачі хмари після кожного забору: жодної зайвої роботи
    під замком — прибирає лише повний."""
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    monkeypatch.setattr(FX, "CATCHUP_LINES", 0)
    names = _more_runs(space, 2)
    conn = ST.connect()
    try:
        ids = _ids(conn, names)
        FX.sync(conn, only={ids[names[0]]})
        planted = _plant_orphans(1)
        _age_meta()
        got = FX.sync(conn, only={ids[names[1]]})
    finally:
        conn.close()
    assert "swept" not in got
    assert all(f.exists() for f in planted)


def test_a_freshly_changed_index_postpones_the_sweep(space: Path) -> None:
    """`meta.json` щойно мінявся — читач ще може відкривати сегмент, що тільки-но помер:
    прибирання не чекає, а відкладається до наступного повного догону."""
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    _build()
    planted = _plant_orphans(1)
    conn = ST.connect()
    try:
        got = FX.sync(conn)
    finally:
        conn.close()
    assert got["swept"] == {"files": 0, "bytes": 0, "postponed": 1}
    assert all(f.exists() for f in planted)


def test_the_sweep_keeps_to_its_time_budget(space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Замок письменника прибирання тримає не довше за `SWEEP_BUDGET_SEC`: решту знімає
    наступний повний догін."""
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    _build()
    planted = _plant_orphans(1)
    _age_meta()
    monkeypatch.setattr(FX, "SWEEP_BUDGET_SEC", -1.0)
    conn = ST.connect()
    try:
        got = FX.sync(conn)
        assert got["swept"] == {"files": 0, "bytes": 0, "left": len(planted)}
        assert all(f.exists() for f in planted)
        monkeypatch.setattr(FX, "SWEEP_BUDGET_SEC", 5.0)
        _age_meta()
        assert FX.sync(conn)["swept"]["files"] == len(planted)
    finally:
        conn.close()


def test_a_busy_writer_skips_the_sweep_without_waiting_long(space: Path) -> None:
    """Письменника тримає інший процес — прибирання пропускається, а не чекає його."""
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    _build()
    planted = _plant_orphans(1)
    _age_meta()
    holder = FX._open(create=False).writer(15_000_000, 1)
    conn = ST.connect()
    try:
        got = FX.sync(conn)
    finally:
        conn.close()
        del holder
    assert "swept" not in got
    assert all(f.exists() for f in planted)


def test_a_full_sync_rebuilds_a_real_index_of_another_schema(space: Path) -> None:
    """🔴 Справжній індекс старої схеми (з `meta.json`) повний догін зносить і збирає
    наново. 0.55.1 і 0.55.2 прибирали ДО цього й відкривали його поточною схемою:
    Tantivy кидав `ValueError` («the schema does not match»), і `text index --fast`
    старого індексу вже не перебудовував (16.12.2026). Підробка з одним файлом
    сегмента цього не бачила: без `meta.json` прибирання не починалось."""
    import tantivy

    from nyshporka.search import fastidx as FX

    d = FX.path()
    d.mkdir(parents=True)
    sb = tantivy.SchemaBuilder()
    sb.add_integer_field("run", stored=True, indexed=True)
    old = tantivy.Index(sb.build(), path=str(d), reuse=True)
    w = old.writer(15_000_000, 1)
    w.add_document(tantivy.Document(run=1))
    w.commit()
    w.wait_merging_threads()
    del w, old
    (d / FX.STATE).write_text(json.dumps({"schema": FX.SCHEMA - 1, "runs": {"1": "старий"}}),
                              encoding="utf-8")
    _age_meta()
    assert not FX.exists()
    got = _build()
    assert got["added"] == 2
    assert "sweep_error" not in got
    assert FX.exists()


def test_the_sweep_never_waits_for_the_writer(space: Path,
                                             monkeypatch: pytest.MonkeyPatch) -> None:
    """🔴 Прибирання бере замок однією спробою, скільки б не чекав сам догін: під час
    хмарного читання замок у точкового догону наглядачів, а там «не повинно бути
    довгого очікування» (дослідник, 16.12.2026). 0.55.1 чекав тут `LOCK_WAIT_SEC`
    з CLI, тож зайнятий замок подвоював чекання повного догону."""
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    _build()
    _plant_orphans(1)
    _age_meta()
    waits: list[float] = []
    real = FX._open_writer

    def spy(threads: int, wait: float):
        waits.append(wait)
        return real(threads, wait)

    monkeypatch.setattr(FX, "_open_writer", spy)
    conn = ST.connect()
    try:
        got = FX.sync(conn, lock_wait=FX.LOCK_WAIT_SEC)
    finally:
        conn.close()
    assert waits[0] == 0.0
    assert got["swept"]["files"] == 3


def test_a_failing_sweep_does_not_stop_the_sync(space: Path,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    """Прибирання — підстраховка: його збій іде у відповідь, а догін робиться."""
    from nyshporka.search import fastidx as FX

    def boom() -> None:
        raise OSError("диск зайнятий")

    monkeypatch.setattr(FX, "_sweep", boom)
    got = _build()
    assert got["added"] == 2
    assert got["sweep_error"] == "OSError: диск зайнятий"
    assert FX.exists()


def test_plain_text_index_sweeps_through_the_op(space: Path) -> None:
    """`nysh text index` без `--case` — це повний догін: прибирання доходить і через
    операцію (так написано в журналі змін і на сторінці оновлення 0.55.1)."""
    from nyshporka.ops_text import TextIndexArgs, text_index

    _build()
    planted = _plant_orphans(1)
    _age_meta()
    env = text_index(TextIndexArgs())
    assert env.data["fast"]["swept"]["files"] == 3
    assert not any(f.exists() for f in planted)


def test_a_failing_sweep_is_named_to_the_person(space: Path,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    """Збій прибирання догону не зупиняє, тож людині його називає попередження, а не тиша."""
    from nyshporka.ops_text import TextIndexArgs, text_index
    from nyshporka.search import fastidx as FX

    _build()

    def boom() -> None:
        raise OSError("диск зайнятий")

    monkeypatch.setattr(FX, "_sweep", boom)
    env = text_index(TextIndexArgs())
    assert env.data["fast"]["sweep_error"] == "OSError: диск зайнятий"
    assert "fast_sweep_failed" in [w.code for w in env.warnings]


def test_a_swap_clash_on_windows_is_retried_and_other_failures_are_not(
        space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Підміна `.managed.json` чужим злиттям — повтор; інша відмова й незмінна
    відмова в доступі доходять до людини."""
    from nyshporka.search import fastidx as FX
    from nyshporka.search import store as ST

    names = _more_runs(space, 1)
    conn = ST.connect()
    rid = _ids(conn, names)[names[0]]
    real, calls = FX._sync, [0]
    denied = "Failed to open file for write: 'IoError { kind: PermissionDenied }'"

    def failing(times: int, text: str):
        def fake(*a, **k):
            calls[0] += 1
            if calls[0] <= times:
                raise ValueError(text)
            return real(*a, **k)
        calls[0] = 0
        return fake

    monkeypatch.setattr(FX.time, "sleep", lambda s: None)
    try:
        monkeypatch.setattr(FX, "_sync", failing(2, denied))
        got = FX.sync(conn, only={rid})
        assert got["added"] == 1 and calls[0] == 3
        assert FX.covered(conn, [rid]) == [rid]
        monkeypatch.setattr(FX, "_sync", failing(99, denied))
        with pytest.raises(ValueError, match="PermissionDenied"):
            FX.sync(conn, only={rid})
        assert calls[0] == FX.SWAP_TRIES
        monkeypatch.setattr(FX, "_sync", failing(1, "schema mismatch"))
        with pytest.raises(ValueError, match="schema"):
            FX.sync(conn, only={rid})
        assert calls[0] == 1
    finally:
        conn.close()
