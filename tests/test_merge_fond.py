"""Злиття джерел опису в реєстр фонду — на синтетичному фонді.

🔴 Фонд ЦДІАК 999 вигаданий, і це навмисно: справжні реєстри лежать у
дослідницькому репозиторії, тож тест на них був би зеленим лише в того, у кого
той репозиторій під рукою. Кожна справа тут стоїть заради одних воріт і
названа в коментарі — прибрати «зайву» не можна, не прибравши перевірки.

Головний приймач — побайтова рівність трьох файлів золоту. Логічні тести нижче
пояснюють, що саме в тих байтах: коли золото зміниться, вони скажуть чому.
"""
from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path

import pytest

from nyshporka.fonds.collect.base import Target
from nyshporka.fonds.merge.run import MergeError, merge_fond
from nyshporka.fonds.merge.sources import COLUMNS, SOURCES, TEXT_ORDER, TITLE_RANK
from nyshporka.fonds.merge.titles import _fuse_fields
from nyshporka.fonds.registry import FIELDS

DATA = Path(__file__).parent / "data" / "merge_fond"
GOLD = DATA / "golden"


@pytest.fixture
def run(tmp_path: Path):
    """Злити фікстуру у свіжій копії. Повертає (результат, тека джерел, реєстр).

    🔴 Копія обов'язкова: `conflicts.tsv` водночас вхід і вихід, тож прогін «на
    місці» спожив би вердикти фікстури, і наступний тест побачив би вже інший
    вхід.
    """
    def _go(fond: str = "999", *, library: bool = True, dest: Path | None = None):
        d = dest or (tmp_path / "registry")
        if not d.exists():
            shutil.copytree(DATA / "registry", d)
        out = d.parent / f"f{fond}_opys_merged.tsv"
        lib = DATA / "case_library.json" if library else None
        res = merge_fond(Target(repo="CDIAK", fond=fond), dest=d, out=out, library=lib)
        return res, d, out
    return _go


def _rows(path: Path) -> dict[str, dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return {f"{r['opys']}-{r['spr_int']}{r['spr_letter']}": r
                for r in csv.DictReader(fh, delimiter="\t")}


# ── головний приймач ────────────────────────────────────────────────────────

def test_golden_bytes(run) -> None:
    """Три файли побайтово ті самі."""
    res, d, out = run()
    assert out.read_bytes() == (GOLD / "f999_opys_merged.tsv").read_bytes()
    for name in ("conflicts.tsv", "coverage.json", "unresolved_scans.tsv"):
        assert (d / name).read_bytes() == (GOLD / name).read_bytes(), name
    assert res.rows == 18


def test_idempotent(run, tmp_path: Path) -> None:
    """Друге злиття тих самих джерел дає той самий реєстр.

    ⚠ Не тавтологія: між прогонами `conflicts.tsv` переписується, а наступний
    прогін його читає — саме тут ламається перенос вердиктів.
    """
    d = tmp_path / "registry"
    run(dest=d)
    first = (d.parent / "f999_opys_merged.tsv").read_bytes()
    res2, _, out2 = run(dest=d)
    assert out2.read_bytes() == first
    assert res2.verdicts_kept == 1, "вердикт людини мусить пережити перезбірку"


def test_opys_letter_case_from_two_sources_is_one_case(tmp_path: Path) -> None:
    """🔴 Качка пише опис «1Д», Вікіджерела — «1д»: це та сама справа.

    Ключ брав опис як є, і в ДАХмО ф.227 879 справ лежали в реєстрі двічі
    (04.11.2026). Номер опису при цьому не чіпається: провідний нуль і «Л2»
    лишаються, як надруковано.
    """
    d = tmp_path / "registry"
    d.mkdir()
    (d / "duck.tsv").write_text(
        "opys\tspr_int\tspr_letter\ttitle\tyear_from\tyear_to\tfolios\tduck_id\tduck_url\t"
        "duck_online\tduck_copies\tduck_copy_url\n"
        "1Д\t129\t\tАлфавіт євреїв\t1837\t1837\t\td1\thttps://duck.example/1\t\t\t\n"
        "Л2\t5\t\tСправа опису Л2\t1840\t1840\t\td2\thttps://duck.example/2\t\t\t\n",
        encoding="utf-8")
    (d / "wikisource.tsv").write_text(
        "opys\tspr_raw\tspr_int\tspr_letter\ttitle\tyear_from\tyear_to\tfolios\t"
        "commons_file\tfs_film\tsrc\tspr_to\n"
        "1д\t129\t129\t\tАлфавіт євреїв, що отримали паспорти\t1837\t1837\t12\t\t\twiki\t\n",
        encoding="utf-8")
    out = tmp_path / "f227_opys_merged.tsv"
    merge_fond(Target(repo="DAHMO", fond="227"), dest=d, out=out, library=None)
    with out.open(encoding="utf-8", newline="") as fh:
        got = [(r["opys"], r["spr_int"]) for r in csv.DictReader(fh, delimiter="\t")]
    assert got.count(("1д", "129")) == 1 and ("1Д", "129") not in got, got
    assert ("Л2", "5") in got, "номер опису без цифри попереду лишається, як є"


# ── зшивачі: те, що розходиться мовчки ──────────────────────────────────────

def test_columns_known_to_reader() -> None:
    """Кожна колонка реєстру відома читалці.

    🔴 Ворота проти вади, яку двічі знаходили постфактум: злиття додає колонку,
    читалка про неї не знає й мовчки відкидає — на диску дані є, у застосунку
    їх немає.
    """
    assert set(COLUMNS) <= set(FIELDS), set(COLUMNS) - set(FIELDS)


def test_rank_matches_sources() -> None:
    """Перелік рангів дорівнює переліку рангових джерел."""
    assert set(TITLE_RANK) == {s.name for s in SOURCES if s.rank is not None}
    assert set(TEXT_ORDER) == set(TITLE_RANK)


def test_processing_order_is_not_the_rank_order() -> None:
    """Порядок обробки зафіксовано дослівно — він несе байти.

    🔴 І він не дорівнює порядку рангів: каталог (58) обробляється раніше за
    транскрипції (50, 55), бо ранг вирішує, чий заголовок виграє, а порядок —
    лише чиї роки й аркуші стануть «першим непорожнім» і в якій послідовності
    ляже черга розбіжностей. Звести їх «для порядку» означає переписати обидва
    файли-виходи.
    """
    assert TEXT_ORDER == ("fs", "ocr", "duck", "catagrafii", "babynyar",
                          "catalog", "ukrfamily", "legacy", "site", "wikisource",
                          "archium", "manual")


def test_golden_columns_are_the_declared_order() -> None:
    with (GOLD / "f999_opys_merged.tsv").open(encoding="utf-8", newline="") as fh:
        head = next(csv.reader(fh, delimiter="\t"))
    assert tuple(head) == COLUMNS


# ── ранг заголовка ──────────────────────────────────────────────────────────

def test_eye_beats_archive_listing(run) -> None:
    """Опис, прочитаний оком, переважує опис на сайті архіву (спр.12)."""
    r = _rows(run()[2])["1-12"]
    assert r["title_src"] == "manual"
    assert "приписних" in r["title"]


def test_weaker_title_survives_in_alt(run) -> None:
    """Слабший заголовок лишається слідом, а не зникає (спр.1)."""
    r = _rows(run()[2])["1-1"]
    assert r["title_src"] == "archium"
    assert "wikisource:Ревізька казка" in r["title_alt"]


def test_ocr_opys_brings_the_family_name_without_winning_the_title() -> None:
    """🔴 OCR опису — єдине джерело роду в «Дворянських справах» (ДАЖО ф.146:
    3193 справи). Заголовок покажчика сильніший за рангом, тож без окремої
    гілки прізвище лишалось би лише в `title_alt`."""
    from nyshporka.fonds.merge.sources import blank_row
    r = blank_row(("1", "1332", ""))
    _fuse_fields(r, {"surnames": "Вильчинских; Бильчинских"}, "ocr")
    _fuse_fields(r, {"surnames": "Вильчинских"}, "ocr")
    assert r["surnames"] == ["Вильчинских", "Бильчинских"]
    # інші джерела прізвищ через цю гілку не приносять
    r2 = blank_row(("1", "1333", ""))
    _fuse_fields(r2, {"surnames": "Вильчинских"}, "duck")
    assert r2["surnames"] == []


def test_eye_on_the_opys_overrides_years_folios_and_old_number() -> None:
    """🔴 ЦДІАК ф.2 (19.11.2026): Duck дав справі 73 роки 1634–1636, справі 181 —
    діапазон фонду 1640–1800, а машинопис опису каже 1773 і 1795. «Перше
    непорожнє» в порядку слабкі → сильні віддавало роки покажчику."""
    from nyshporka.fonds.merge.sources import blank_row
    r = blank_row(("1", "73", ""))
    _fuse_fields(r, {"year_from": "1634", "year_to": "1636"}, "duck")
    _fuse_fields(r, {"year_from": "1773", "year_to": "1773", "folios": "1084"}, "wikisource")
    _fuse_fields(r, {"year_from": "1773", "year_to": "1773", "folios": "1080",
                     "dv_no": "318"}, "manual")
    assert (r["year_from"], r["year_to"], r["years_src"]) == ("1773", "1773", "manual")
    assert (r["folios"], r["folios_src"], r["dv_no"]) == ("1080", "manual", "318")


def test_manual_without_years_keeps_what_others_gave() -> None:
    from nyshporka.fonds.merge.sources import blank_row
    r = blank_row(("1", "5", ""))
    _fuse_fields(r, {"year_from": "1801", "year_to": "1802", "folios": "40"}, "wikisource")
    _fuse_fields(r, {"title": "Справа"}, "manual")
    assert (r["year_from"], r["year_to"], r["years_src"]) == ("1801", "1802", "wikisource")
    assert (r["folios"], r["folios_src"]) == ("40", "wikisource")


def test_registry_only_source_still_names_the_case(run) -> None:
    """Справа, про яку знає лише покажчик, доходить із заголовком (спр.2)."""
    r = _rows(run()[2])["1-2"]
    assert r["title_src"] == "duck"
    assert r["duck_url"]


# ── 🕯 Бабин Яр ──────────────────────────────────────────────────────────────

def test_babynyar_scans_open_a_download_channel(run) -> None:
    """Справа з викладеними кадрами стає завантажуваною (спр.11).

    До цього джерела спр.11 не мала жодного каналу: ні скана на Commons, ні
    дзеркала, ні плівки — тобто лежала в черзі замовлення в архіві.
    """
    res, _, out = run()
    r = _rows(out)["1-11"]
    assert r["babynyar_scans"] == "250"
    assert res.channels["babynyar"] >= 1


def test_babynyar_address_without_scans_is_not_a_channel(run) -> None:
    """🔴 Адресу має КОЖЕН рядок опису, зокрема неоцифрований (спр.13).

    Рахувати канал по адресі означало б обіцяти завантаження там, де качати
    нема чого, — і справа зникла б із черги замовлення в архіві, тобто з
    єдиного місця, де її ще можна дістати.
    """
    res, _, out = run()
    r = _rows(out)["1-13"]
    assert r["babynyar_url"] and r["babynyar_scans"] == "0"
    assert "babynyar" in r["sources"]
    # Канал спр.11 порахувався, спр.13 — ні: обидві мають адресу.
    assert res.channels["babynyar"] == 1


def test_babynyar_does_not_outrank_the_archive_site(run) -> None:
    """Заголовок сайту архіву (65) сильніший за перенабраний (52) — спр.1."""
    r = _rows(run()[2])["1-1"]
    assert r["title_src"] == "archium"
    assert r["babynyar_case"] == "91001"


def test_babynyar_outranks_the_weaker_transcriptions() -> None:
    """🔴 Політика рангу — на зшивачі, а не на золоті.

    Ранг тут перевіряється окремо навмисно: щоб додати його гілку у фікстуру,
    довелось би завести в ній нову справу або новий конфлікт заголовків, а це
    зсовує п'ять чужих лічильників — і наступний читач золота вже не побачить,
    де зміна від цього джерела, а де від тих воріт.
    """
    assert TITLE_RANK["babynyar"] > TITLE_RANK["duck"]
    assert TITLE_RANK["babynyar"] > TITLE_RANK["ukrfamily"]
    assert TITLE_RANK["babynyar"] < TITLE_RANK["archium"]
    assert TITLE_RANK["babynyar"] < TITLE_RANK["manual"]


def test_years_src_names_both_sources() -> None:
    """Коли роки прийшли з різних джерел, поле називає обидва.

    ⚠ Наявні джерела дають діапазон цілком (47 020 рядків із 47 020), тож на
    сьогоднішніх даних ця гілка мовчить — вона тут, щоб перший же однорічний
    рядок не збрехав про походження другого року.
    """
    from nyshporka.fonds.merge.sources import blank_row

    r = blank_row(("1", "1", ""))
    _fuse_fields(r, {"year_from": "1801"}, "wikisource")
    assert r["years_src"] == "wikisource"
    _fuse_fields(r, {"year_to": "1810"}, "archium")
    assert r["years_src"] == "wikisource+archium"
    assert (r["year_from"], r["year_to"]) == ("1801", "1810")


def test_years_src_stays_single_when_one_source_gave_both() -> None:
    from nyshporka.fonds.merge.sources import blank_row

    r = blank_row(("1", "1", ""))
    _fuse_fields(r, {"year_from": "1801", "year_to": "1810"}, "wikisource")
    _fuse_fields(r, {"year_from": "1799", "year_to": "1802"}, "archium")
    assert r["years_src"] == "wikisource", "сильніше джерело років не перебиває"


def test_ukrainian_letter_index_is_a_letter() -> None:
    """«1280і» — літерна справа, а не сміття.

    🔴 Діапазон «а-я» не містить «і ї є ґ», тож такий номер не розбирався
    зовсім: рядок мовчки випадав, і в черзі завантаження на його місці не було
    нічого. Описи ДАХмО й ДАВіО набирали українською.
    ⚠ Замір 2026-08-23: на 27 839 наявних значеннях правка не міняє нічого —
    вона чекає на дані, а не лагодить сьогоднішні.
    """
    from nyshporka.fonds.merge.text import key_of

    assert key_of({"opys": "1", "spr": "1280і"}) == ("1", "1280", "і")
    assert key_of({"opys": "1", "spr": "84є"}) == ("1", "84", "є")
    assert key_of({"opys": "1", "spr": "24a"}) == ("1", "24", "а"), "латинка → шифр"
    assert key_of({"opys": "1", "spr": "без номера"}) is None


# ── черга розбіжностей ──────────────────────────────────────────────────────

def test_conflict_queue_is_about_a_different_village(run) -> None:
    """У чергу йде різне село, а не різні слова про те саме.

    🔴 Спр.16 має два несхожі описи однієї церкви («Свято-Покровська» проти
    «Покрови Пресвятої Богородиці») — і в черзі її бути не мусить: саме така
    пара дала 572 хибні позиції на ф.224, у яких тонули справжні.
    """
    res, d, _ = run()
    with (d / "conflicts.tsv").open(encoding="utf-8", newline="") as fh:
        q = list(csv.DictReader(fh, delimiter="\t"))
    assert res.conflicts == 1
    assert q[0]["spr"] == "1"
    assert not [r for r in q if r["spr"] == "16"]


def test_verdict_kept_note_without_verdict_dropped(run) -> None:
    """Вердикт людини переживає перезбірку — а сама нотатка ні.

    ⚠ Другий бік названо навмисно: без нього «полагодять» так, що переживати
    почне будь-який рядок, і черга ніколи не зменшиться.
    """
    _, d, _ = run()
    with (d / "conflicts.tsv").open(encoding="utf-8", newline="") as fh:
        q = list(csv.DictReader(fh, delimiter="\t"))
    kept = [r for r in q if r["verdict"]]
    assert len(kept) == 1 and kept[0]["note"] == "звірено зі сканом опису"
    assert not [r for r in q if r["spr"] == "3"], "нотатка без вердикту не переживає"


# ── скани ───────────────────────────────────────────────────────────────────

def test_volumes_add_up_variants_do_not(run) -> None:
    """Томи складаються, витяг однієї парафії — ні (спр.3 і спр.4).

    🔴 Складати варіанти означало б рахувати ті самі аркуші вдруге.
    """
    reg = _rows(run()[2])
    assert reg["1-3"]["commons_kind"] == "volumes"
    assert reg["1-3"]["commons_pages"] == "2300"          # 1200 + 1100
    assert reg["1-4"]["commons_kind"] == "variants"
    assert reg["1-4"]["commons_pages"] == "1500"          # не 1530


def test_truncated_mirror_flagged(run) -> None:
    """Дзеркало, що віддає менше за найбільший файл, позначене (спр.5)."""
    assert _rows(run()[2])["1-5"]["truncated_mirror"] == "1"


def test_scan_without_shifra_goes_to_its_own_file(run) -> None:
    """Скан, шифри якого немає в назві, не зникає мовчки."""
    res, d, _ = run()
    txt = (d / "unresolved_scans.tsv").read_text(encoding="utf-8")
    assert "Опис фонду без шифри.pdf" in txt
    assert any(b.kind == "no_shifra" for b in res.blind)


def test_cover_only_case_survives(run) -> None:
    """Справа, відома лише з обкладинки, доходить до реєстру (спр.6).

    🔴 Регресія: поля `truncated_mirror`/`on_disk` створювались у циклі
    дзеркала, тож джерела, що додають справи після нього, лишали рядок без них
    — і підсумки падали на фонді, де така справа є.
    """
    r = _rows(run()[2])["1-6"]
    assert r["cover_place"] == "Соснівка"
    assert r["on_disk"] == "" and r["truncated_mirror"] == ""


def test_empty_queue_removes_the_stale_blank(run, tmp_path: Path) -> None:
    """Розібрались усі скани — бланк ручного розбору прибирається.

    🔴 Досі файл лишався з минулої збірки й свідчив, що черга жива, коли
    розбирати вже нічого.
    """
    d = tmp_path / "registry"
    run(dest=d)
    blank = d / "unresolved_scans.tsv"
    assert blank.is_file()

    # прибираємо з джерела рівно той скан, шифри якого не було
    com = d / "commons.tsv"
    keep = [ln for ln in com.read_text(encoding="utf-8").splitlines()
            if "без шифри" not in ln]
    com.write_text("\n".join(keep) + "\n", encoding="utf-8", newline="")

    res, _, _ = run(dest=d)
    assert not blank.exists()
    assert not [b for b in res.blind if b.kind == "no_shifra"]


def test_hand_filled_blank_is_kept_and_named(run, tmp_path: Path) -> None:
    """Вписану руками шифру не знищуємо — але й не вдаємо, що черга жива.

    🔴 Це файл для заповнення руками: вписане в нього — єдина копія тієї
    роботи, тож прибирання «за розкладом» коштувало б саме її.
    """
    d = tmp_path / "registry"
    run(dest=d)
    blank = d / "unresolved_scans.tsv"
    rows = blank.read_text(encoding="utf-8").splitlines()
    rows[1] = rows[1].replace("\t\t\t", "\t1\t20\t", 1)   # людина вписала шифру
    blank.write_text("\n".join(rows) + "\n", encoding="utf-8", newline="")

    com = d / "commons.tsv"
    keep = [ln for ln in com.read_text(encoding="utf-8").splitlines()
            if "без шифри" not in ln]
    com.write_text("\n".join(keep) + "\n", encoding="utf-8", newline="")

    res, _, _ = run(dest=d)
    assert blank.is_file(), "ручний ввід не знищуємо"
    assert any("вписані руками" in n for n in res.notes)


def test_hand_filled_blank_survives_rebuild_with_live_queue(run, tmp_path: Path) -> None:
    """Черга жива, бланк переписується — вписане людиною переїжджає в новий.

    🔴 Рецензія 13.12.2026, B4: захищена була лише гілка «черга порожня», а
    збірка з непорожньою чергою переписувала бланк порожніми колонками.
    """
    d = tmp_path / "registry"
    run(dest=d)
    blank = d / "unresolved_scans.tsv"
    rows = blank.read_text(encoding="utf-8").splitlines()
    rows[1] = rows[1].replace("\t\t\t", "\t1\t20\tобкладинка", 1)
    blank.write_text("\n".join(rows) + "\n", encoding="utf-8", newline="")
    src, name = rows[1].split("\t")[:2]

    run(dest=d)
    with blank.open(encoding="utf-8", newline="") as fh:
        got = {(r["source"], r["file"]): r for r in csv.DictReader(fh, delimiter="\t")}
    assert (got[(src, name)]["opys"], got[(src, name)]["spr"], got[(src, name)]["why"]) == (
        "1", "20", "обкладинка")


def test_hand_filled_row_kept_when_scan_left_queue(tmp_path: Path) -> None:
    from nyshporka.fonds.merge import write as W

    p = tmp_path / "unresolved_scans.tsv"
    W.write_unresolved(p, [("archium", "a.jpg"), ("archium", "b.jpg")])
    rows = p.read_text(encoding="utf-8").splitlines()
    rows[1] = "archium\ta.jpg\t1\t140\t"
    p.write_text("\n".join(rows) + "\n", encoding="utf-8", newline="")
    W.write_unresolved(p, [("archium", "b.jpg"), ("archium", "c.jpg")])
    assert p.read_text(encoding="utf-8").splitlines() == [
        "source\tfile\topys\tspr\twhy", "archium\tb.jpg\t\t\t", "archium\tc.jpg\t\t\t",
        "archium\ta.jpg\t1\t140\t"]


# ── диск і канали ───────────────────────────────────────────────────────────

def test_disk_does_not_leak_from_another_fond(run) -> None:
    """Бібліотека містить спр.9 двох фондів — узятись має лише свій."""
    reg = _rows(run()[2])
    assert reg["1-9"]["on_disk"] == "data/raw/cdiak_999/999-1-9"


def test_disk_does_not_leak_from_another_archive(run) -> None:
    """Той самий номер фонду в чужому архіві не позначає справу наявною.

    🔴 Не теорія: у бібліотеці дослідника ф.904 є в трьох архівах, і одеська
    справа рахувалась вінницькою. Фільтр за самим номером фонду цього не
    розрізняє за побудовою.
    """
    reg = _rows(run()[2])
    assert reg["1-11"]["on_disk"] == "", "спр.11 лежить в ДАОО, не в цьому фонді"


def test_same_archive_under_two_codes_is_one_archive() -> None:
    """Другий код того самого архіву не втрачається.

    ⚠ Зворотний бік попереднього: строга звірка коду викинула б десять справ
    ДАВіО, записаних під альтернативним кодом, — і покриття фонду впало б без
    жодної зміни на диску.
    """
    from nyshporka.archives import active

    pack = active()
    assert pack.same_archive("DAVIO", "DAVO")
    assert pack.canon_repo("DAVO") == "DAVIO"
    assert not pack.same_archive("DAOO", "DAVO")
    assert pack.canon_repo("НЕВІДОМИЙ") == "НЕВІДОМИЙ"


def test_channels_are_mutually_exclusive(run) -> None:
    """Справа з чотирма каналами рахується в черзі рівно раз (спр.7)."""
    res, _, _ = run()
    ch = res.channels
    assert ch["disk"] + ch["free"] + ch["order"] == res.rows
    assert (ch["archium"] + ch["babynyar"] + ch["commons"] + ch["mirror"]
            + ch["film"]) == ch["free"]


def test_no_library_is_a_named_blindness(run) -> None:
    """Без бібліотеки «на диску» порожнє у всьому фонді — і це сказано вголос.

    🔴 Нуль без знаменника читається як «нічого не завантажено».
    """
    res, _, _ = run(library=False)
    assert any(b.kind == "no_library" for b in res.blind)


# ── покриття ────────────────────────────────────────────────────────────────

def test_no_bounds_no_coverage(run) -> None:
    """Меж описів ф.999 у паку немає — покриття не рахується, і це названо."""
    res, d, _ = run()
    assert res.denominator == ""
    assert any(b.kind == "no_denominator" for b in res.blind)
    cov = json.loads((d / "coverage.json").read_text(encoding="utf-8"))
    assert set(cov) == {"_total"}, "жодного опису без знаменника"


def test_bounds_from_pack_are_used(run) -> None:
    """Той самий вхід під фондом із відомими межами дає знаменник із паку.

    ⚠ Числа тут навмисно не золоті: вони живуть у `archives.yaml`, і прив'язка
    тесту до них зробила б кожне уточнення межі червоним.
    """
    res, _, _ = run("224")
    assert res.denominator == "pack:CDIAK/224"
    assert res.coverage["1"]["last_number"] > 0
    # 17 рядків в оп.1, але літерна серед них рахується окремо: номер 8а не
    # займає позиції 8 у знаменнику опису. Зате рядок-група «17-18» дає два
    # номери: 16 одиночних + 18 із групи = 17.
    assert res.coverage["1"]["present"] == 17
    assert res.coverage["1"]["letter_rows"] == 1        # спр.8а
    assert any(b.kind == "lower_estimate" for b in res.blind)


def test_case_group_row_covers_its_numbers(run) -> None:
    """Група справ одним рядком опису не робить опис дірявим (спр.17-18).

    🔴 Описи ІР НБУВ пишуть справи групами («29-35», аркуші на всю групу).
    Рядок лишається один, з ключем за першим номером, — а покриття без
    `spr_to` звітувало б решту номерів групи відсутніми, тобто прогалиною там,
    де опис повний.
    """
    res, _, out = run("224")
    r = _rows(out)["1-17"]
    assert r["spr_to"] == "18"
    assert "1-18" not in _rows(out), "група не розгортається в окремі рядки"
    assert 18 not in res.coverage["1"]["absent_sample"]


def test_group_end_not_above_start_is_ignored() -> None:
    """Кінець групи, не більший за початок, — сміття розбору, а не група."""
    from nyshporka.fonds.merge.sources import blank_row

    r = blank_row(("1", "20", ""))
    _fuse_fields(r, {"spr_to": "20"}, "wikisource")
    _fuse_fields(r, {"spr_to": "7"}, "wikisource")
    assert r["spr_to"] == ""


def test_opys_subset_is_refused(run, tmp_path: Path) -> None:
    """Злиття одного опису — помилка з поясненням, а не тиха згода."""
    d = tmp_path / "registry"
    shutil.copytree(DATA / "registry", d)
    with pytest.raises(MergeError, match="по фонду"):
        merge_fond(Target(repo="CDIAK", fond="999", opys=("1",)),
                   dest=d, out=d.parent / "x.tsv")


def test_dry_run_writes_nothing(tmp_path: Path) -> None:
    d = tmp_path / "registry"
    shutil.copytree(DATA / "registry", d)
    before = {p.name: p.read_bytes() for p in d.iterdir()}
    res = merge_fond(Target(repo="CDIAK", fond="999"), dest=d,
                     out=d.parent / "f999_opys_merged.tsv", dry_run=True)
    assert res.rows == 18
    assert not (d.parent / "f999_opys_merged.tsv").exists()
    assert {p.name: p.read_bytes() for p in d.iterdir()} == before


def test_empty_source_is_still_named(run) -> None:
    """Джерело, якого в теці немає, лишається в переліку з нулем.

    🔴 «Джерела не було» і «джерело дало нуль» — різні відповіді про фонд.
    """
    res, _, _ = run()
    names = dict(res.sources)
    assert set(names) == {s.name for s in SOURCES}
    assert names["covers"] == 1


def test_blank_saved_by_excel_keeps_hand_input(tmp_path: Path) -> None:
    """BOM на початку (Excel) — вписане людиною однаково переїжджає."""
    from nyshporka.fonds.merge import write as W

    p = tmp_path / "unresolved_scans.tsv"
    p.write_text("\ufeffsource\tfile\topys\tspr\twhy\narchium\ta.jpg\t1\t140\t\n",
                 encoding="utf-8", newline="")
    W.write_unresolved(p, [("archium", "a.jpg")])
    assert p.read_text(encoding="utf-8").splitlines()[1] == "archium\ta.jpg\t1\t140\t"


def test_blank_in_cp1251_is_refused_not_overwritten(tmp_path: Path) -> None:
    from nyshporka.fonds.merge import write as W
    from nyshporka.utils.atomic import CorruptFileError

    p = tmp_path / "unresolved_scans.tsv"
    raw = "source\tfile\topys\tspr\twhy\narchium\ta.jpg\t1\t140\tобкладинка\n".encode("cp1251")
    p.write_bytes(raw)
    with pytest.raises(CorruptFileError, match="UTF-8"):
        W.write_unresolved(p, [("archium", "a.jpg")])
    assert p.read_bytes() == raw


def test_blank_in_cp1251_refused_before_register_written(tmp_path: Path) -> None:
    """Повторна рецензія 13.12.2026: відмова на бланку приходила вже після
    переписаних реєстру, конфліктів і покриття. Тепер — до будь-якого запису."""
    d = tmp_path / "registry"
    shutil.copytree(DATA / "registry", d)
    raw = "source\tfile\topys\tspr\twhy\narchium\ta.jpg\t1\t140\tобкладинка\n".encode("cp1251")
    (d / "unresolved_scans.tsv").write_bytes(raw)
    before = {p.name: p.read_bytes() for p in d.iterdir()}
    out = d.parent / "f999_opys_merged.tsv"
    with pytest.raises(MergeError, match="UTF-8"):
        merge_fond(Target(repo="CDIAK", fond="999"), dest=d, out=out)
    assert not out.exists()
    assert {p.name: p.read_bytes() for p in d.iterdir()} == before
