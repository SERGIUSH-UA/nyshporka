"""Том опису в ключі справи (#85).

У томі 2 опису справи бувають знову від 1, і справа 5 тому 2 — інша книга, ніж
справа 5 тому 1. Доти обидві діставали ключ `…/18/5`, а запис тому в шифрі або
відмовляв, або губив том, або давав справу «т». Тут доводиться, що:

* том опису — суфікс номера опису (`18t2`), а наявні ключі не змінились;
* шифра з томом без позначки нумерації — відмова, а не вгадування;
* позначка `restart` / `continue` вирішує, чи йде том у ключ;
* шифра, яку не вписує людина (паспорт, пул, запит), не відмовляє: ключ у справи вже є.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from nyshporka import library as L
from nyshporka.cases import opys_numbering as ON
from nyshporka.cases.register import RegisterError, parse_shifra
from nyshporka.core import casekey as CK


@pytest.fixture
def marks(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    f = tmp_path / "config" / ON.FILE
    monkeypatch.setattr(ON, "path", lambda: f)
    return f


# ── ключ ─────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("raw", ["18т2", "18 т. 2", "18, т.2", "18ч2", "18 ч. 2", "18t2",
                                 "18т02", "18 том 2"])
def test_volume_forms_give_one_opys(raw: str) -> None:
    assert CK.norm_opys(raw) == "18t2"
    assert CK.show_opys(CK.norm_opys(raw)) == "18т2"


def test_volume_one_is_the_plain_opys() -> None:
    """Справи тому 1 уже лежать під `…/18/…`: явне «т. 1» веде туди ж."""
    assert CK.norm_opys("18т1") == "18"
    assert CK.with_opys_vol("18", "1") == "18"


def test_letter_opys_with_volume() -> None:
    assert CK.norm_opys("5доп т. 2") == "5dopt2"
    assert CK.show_opys("5dopt2") == "5допт2"
    assert CK.split_opys_vol("5dopt2") == ("5dop", "2")


@pytest.mark.parametrize("opys,want", [("1", "1"), ("1д", "1d"), ("5доп", "5dop"),
                                       ("30.4", "30.4"), ("_", "_")])
def test_existing_opys_forms_are_unchanged(opys: str, want: str) -> None:
    assert CK.norm_opys(opys) == CK.norm_part(opys) == want


def test_key_and_show() -> None:
    assert CK.make("DASO", "Р-7720", "18т2", "5") == "DASO/R-7720/18t2/5"
    assert CK.make("DASO", "Р-7720", "18", "5") == "DASO/R-7720/18/5"
    assert CK.parse("DASO/R-7720/18t2/5").opys == "18t2"
    assert CK.show_shifra("ДАСО", "R-7720", "18t2", "5") == "ДАСО Р-7720-18т2-5"


def test_every_comparison_of_opys_folds_the_volume() -> None:
    """Опис порівнюють у пулі, бібліотеці, реєстрі опису, сторі сторінок. Де його зводили
    функцією номера справи, том опису давав інший ключ, ніж на сервері."""
    import re

    import nyshporka

    root = Path(nyshporka.__file__).parent
    bad = re.compile(r"(_norm_spr|norm_part)\([^()\n]*(?:\([^()\n]*\))?[^()\n]*\bopys", re.IGNORECASE)
    found = [f"{f.relative_to(root)}:{n}" for f in root.rglob("*.py")
             for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1)
             if bad.search(line.split("#")[0]) and "def " not in line]
    assert not found, found


def test_case_number_is_not_touched() -> None:
    """Суфікс стосується опису: номер справи `18ч2` лишається, як був."""
    assert CK.norm_part("18ч2") == "18ч2"


# ── тека й адреса ────────────────────────────────────────────────────────────
@pytest.mark.parametrize("name,opys", [("op18т2-spr-5", "18t2"), ("op18t2-spr-5", "18t2"),
                                       ("op5допт2-spr-1", "5dopt2"), ("op18-spr-5", "18"),
                                       ("op2д-spr-355а", "2d"), ("op1дspr-406", "1d")])
def test_folder_name_carries_the_volume(name: str, opys: str) -> None:
    m = L._OP_PREFIX_RE.search(name)
    assert m and CK.norm_opys(m.group(1)) == opys


@pytest.mark.parametrize("text", ["ДАСО Р-7720-18т2-5", "ДАСО ф.Р-7720 оп.18 т.2 спр.5",
                                  "ДАСО ф. Р-7720, оп. 18, т. 2, спр. 5", "ДАСО ф.Р-7720 оп.18 ч.2 спр.5"])
def test_address_carries_the_volume(text: str) -> None:
    """Справу за адресою шукають усі команди й сервер: форми ті самі, що приймає `nysh case`."""
    from nyshporka.pagestore import resolve_case

    a = L.parse_address(text)
    assert a is not None and (a.opys, a.spr) == ("18t2", "5")
    ref = resolve_case(text)
    assert (ref.key, ref.shifra) == ("DASO/R-7720/18t2/5", "ДАСО Р-7720-18т2-5")


def test_volume_after_the_case_is_not_an_opys_volume() -> None:
    a = L.parse_address("ДАСО ф.Р-7720 оп.18 спр.5")
    assert a is not None and (a.opys, a.spr) == ("18", "5")
    b = L.parse_address("ДАСО ф.Р-7720 оп.18 спр.5 т.2")
    assert b is None or b.opys == "18"


# ── розбір шифри й позначка ──────────────────────────────────────────────────
WITH_VOL = ["ДАСО Р-7720-18т2-5", "ДАСО ф.Р-7720 оп.18 т.2 спр.5",
            "ДАСО ф. Р-7720 оп. 18, т. 2, спр. 5", "ДАСО ф.Р-7720 оп.18 ч.2 спр.5"]


@pytest.mark.parametrize("text", WITH_VOL)
def test_volume_without_a_mark_is_refused(marks: Path, text: str) -> None:
    with pytest.raises(RegisterError, match="nysh opys numbering"):
        parse_shifra(text, typed=True)


@pytest.mark.parametrize("text", WITH_VOL)
def test_restart_keeps_the_volume(marks: Path, text: str) -> None:
    ON.set_mode("DASO", "Р-7720", "18", "restart")
    sh = parse_shifra(text, typed=True)
    assert CK.make(sh.repo, sh.fond, sh.opys, sh.spr) == "DASO/R-7720/18t2/5"


@pytest.mark.parametrize("text", WITH_VOL)
def test_continue_drops_the_volume(marks: Path, text: str) -> None:
    ON.set_mode("DASO", "R-7720", "18", "continue")
    sh = parse_shifra(text, typed=True)
    assert CK.make(sh.repo, sh.fond, sh.opys, sh.spr) == "DASO/R-7720/18/5"


def test_restart_refuses_a_shifra_without_volume(marks: Path) -> None:
    ON.set_mode("DASO", "R-7720", "18", "restart")
    with pytest.raises(RegisterError, match="Вкажіть том"):
        parse_shifra("ДАСО Р-7720-18-5", typed=True)
    sh = parse_shifra("ДАСО ф.Р-7720 оп.18 т.1 спр.5", typed=True)
    assert CK.make(sh.repo, sh.fond, sh.opys, sh.spr) == "DASO/R-7720/18/5"


def test_written_shifra_never_refuses(marks: Path) -> None:
    """Справа тому 1, заведена до позначки, лишається своєю справою."""
    ON.set_mode("DASO", "R-7720", "18", "restart")
    sh = parse_shifra("ДАСО Р-7720-18-5")
    assert CK.make(sh.repo, sh.fond, sh.opys, sh.spr) == "DASO/R-7720/18/5"
    ON.set_mode("DASO", "R-7720", "18", "continue")
    sh = parse_shifra("ДАСО Р-7720-18т2-5")
    assert CK.make(sh.repo, sh.fond, sh.opys, sh.spr) == "DASO/R-7720/18t2/5"


def test_unmarked_opys_without_volume_is_as_before(marks: Path) -> None:
    sh = parse_shifra("ДАХмО 227-5dop-291", typed=True)
    assert (sh.opys, sh.spr) == ("5dop", "291")


def test_case_volume_after_the_case_is_unchanged(marks: Path) -> None:
    from nyshporka.cases.register import volume_of_shifra

    sh = parse_shifra("ДАСО Р-7720-18-5 т. 2", typed=True)
    assert (sh.opys, sh.spr, volume_of_shifra("ДАСО Р-7720-18-5 т. 2")) == ("18", "5", 2)


@pytest.mark.parametrize("text", ["ДАСО ф.Р-7720 оп.1 спр.18 ч.2",
                                  "ДАСО ф.Р-7720 оп.1 спр.18, ч. 2"])
def test_part_after_the_case_is_refused_not_dropped(marks: Path, text: str) -> None:
    with pytest.raises(RegisterError, match=r"стоїть «ч\.»"):
        parse_shifra(text, typed=True)


@pytest.mark.parametrize("text", [
    "ДАСО ф.Р-7720 оп.18 t.2 спр.5", "ДАСО ф.Р-7720 оп.18 vol.2 спр.5",
    "ДАСО ф.Р-7720 оп.18 т.II спр.5", "ДАСО Р-7720-18-т2-5"])
def test_half_parsed_volume_is_refused_not_made_a_case(marks: Path, text: str) -> None:
    """«т», «vol» чи «т2» справою не бувають: доти з них виходила справа, якої немає."""
    for typed in (True, False):
        with pytest.raises(RegisterError, match="Том опису пишіть"):
            parse_shifra(text, typed=typed)


def test_a_saved_shifra_is_not_typed_anew(marks: Path, tmp_path: Path) -> None:
    """Форма вікна надсилає шифру з кожною правкою назви: позначку нумерації вона не питає."""
    from nyshporka.cases.register import describe

    d = tmp_path / "sprava"
    d.mkdir()
    ON.set_mode("DASO", "R-7720", "18", "restart")
    describe(d, shifra="ДАСО Р-7720-18т2-5", typed=True)
    marks.unlink()
    got = describe(d, shifra="ДАСО Р-7720-18т2-5", title="Книга", typed=True)
    assert (got["opys"], got["title"]) == ("18т2", "Книга")
    with pytest.raises(RegisterError, match="nysh opys numbering"):
        describe(d, shifra="ДАСО Р-7720-18т3-5", typed=True)


def test_registry_key_with_a_volume() -> None:
    from nyshporka.fonds.registry import parse_key

    assert parse_key("DASO/R-7720/18t2/5") == ("DASO", "R-7720", "18т2", "5", "")


def test_marks_file_round_trip(marks: Path) -> None:
    ON.set_mode("DASO", "Р-7720", "18т2", "restart", note="у т. 2 справи з 1")
    ON.set_mode("DASO", "R-7720", "18", "continue")
    assert ON.mode("DASO", "R-7720", "18") == "continue"
    assert len(ON.load()) == 1
    with pytest.raises(ON.OpysNumberingError):
        ON.set_mode("DASO", "R-7720", "18", "maybe")


def test_broken_marks_file_names_itself(marks: Path) -> None:
    marks.parent.mkdir(parents=True)
    marks.write_text("opysy:\n  - {repo: DASO, fond: R-7720, opys: '18', numbering: so}\n",
                     encoding="utf-8")
    with pytest.raises(ON.OpysNumberingError, match=ON.FILE):
        ON.load()


# ── cases build ──────────────────────────────────────────────────────────────
def test_build_report(marks: Path) -> None:
    lines = ON.build_report(["DASO/R-7720/18t2/5", "DAHMO/315/1/8433"])
    assert len(lines) == 1 and "не позначено" in lines[0]
    ON.set_mode("DASO", "R-7720", "18", "restart")
    assert ON.build_report(["DASO/R-7720/18t2/5", "DASO/R-7720/18/5"]) == []


# ── пакет опису ──────────────────────────────────────────────────────────────
def test_manifest_reserves_numbering_but_does_not_send_it() -> None:
    from nyshporka.opysy import pack_dir as P
    from nyshporka.opysy.schema import Manifest

    assert Manifest.model_fields["numbering"].default == ""
    m = P.manifest(repo="DASO", fond="R-7720", opys="18", language="uk",
                   source={"kind": "archive_site", "url": "https://example.org"}, pages=1,
                   spread=False, engines=[], quality={}, tool="t", volume="т. 2",
                   numbering="restart")
    assert "numbering" not in m and m["volume"] == "т. 2"

    # 🔴 У готовому пакеті порожнього поля теж немає: Супряга зі старішою програмою
    # відмовляє маніфесту з полем, якого не знає, — а отже кожному опису.
    from nyshporka.opysy import bundle as B

    m["sources"][0]["sha256"] = "0" * 64
    m["quality"] = {"klass": "mid", "form": "hand_ruled"}
    assert "numbering" not in B.manifest_json(Manifest.model_validate(m))
    m["numbering"] = "restart"
    assert B.manifest_json(Manifest.model_validate(m))["numbering"] == "restart"


# ── хто не вписує шифру, того позначка не зупиняє ─────────────────────────────
def test_pool_query_with_a_volume_needs_no_mark(marks: Path) -> None:
    """Справу тому 2 віддав той, хто позначив опис; у того, хто бере її з пулу, позначки
    немає. Запит списку дає той самий ключ, що й картка."""
    from nyshporka.ops_share import _list_key
    from nyshporka.share.pool import quad_key

    want = quad_key("DASO", "R-7720", "18t2", "5")
    for text in ("ДАСО Р-7720-18т2-5", "ДАСО ф.Р-7720 оп.18 т.2 спр.5"):
        assert _list_key(text) == want
    assert _list_key("ДАСО Р-7720-18-5") != want


def test_part_word_in_a_written_shifra_is_read_as_before(marks: Path) -> None:
    sh = parse_shifra("ДАОО 37-3-214 ч.2")
    assert (sh.opys, sh.spr) == ("3", "214")


def test_describe_asks_only_the_person_who_types(marks: Path, tmp_path: Path) -> None:
    from nyshporka.cases.register import describe

    d = tmp_path / "case"
    d.mkdir()
    with pytest.raises(RegisterError, match="nysh opys numbering"):
        describe(d, shifra="ДАСО Р-7720-18т2-5", typed=True)
    assert not (d / "_source.json").exists()
    describe(d, shifra="ДАСО Р-7720-18т2-5")
    assert (d / "_source.json").is_file()


@pytest.mark.parametrize(("tom", "want"), [
    ("1", "т. 1"), ("т.01", "т. 1"), ("т. II", "т. 2"), ("том ІІ", "т. 2"), ("ч. ІV", "ч. 4"),
    ("1а", "т. 1а"), ("Томи 1–2", "Томи 1–2"), ("т. IIX", "т. IIX"), ("", "")])
def test_a_volume_has_one_spelling(tom: str, want: str) -> None:
    """«т. II», «т. 02» і «т. 2» — один том: інакше Засіки мають два описи замість одного."""
    from nyshporka.opysy.tom import zapys
    assert zapys(tom) == want and zapys(want) == want


def test_a_roman_volume_leaves_the_inventory_number() -> None:
    from nyshporka.opysy.tom import podilyty
    assert podilyty("18 т. II") == podilyty("18", "т. 2") == podilyty("18т2") == ("18", "т. 2")


@pytest.mark.parametrize("shifra", ["ДАСО Р-7720-18-том2-5", "ДАСО Р-7720-18-vol2-5",
                                    "ДАСО Р-7720-18-част2-5", "ДАСО Р-7720-18-т2-5"])
def test_a_volume_word_never_becomes_a_case(shifra: str) -> None:
    from nyshporka.cases.register import RegisterError, parse_shifra
    with pytest.raises(RegisterError, match="Том опису"):
        parse_shifra(shifra)
