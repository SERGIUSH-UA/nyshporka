"""🗃 Зв'язка («связка», «св.») у номері справи.

У ГААО ф.687 оп.1а номери справ починаються наново в кожній зв'язці: «8 св. 38»
і «8 св. 29» — різні книги. Без зв'язки в ключі вони злипались під одну шифру, а
сервер Супряги «38св48» не розбирав зовсім і відповідав 400 на заливці, хоча
пакування й ворота проходили (відгук порталу №37, 04.12.2026).

Канон: ключ `8sv38`, шифра `8св38`, частина FS `8sv38_2`. Форми з пробілами
приймають лише розбори цілого рядка: у прозі «св.» — це й «св. Миколая».
"""
from __future__ import annotations

import re

import pytest

from nyshporka import library as L
from nyshporka.cases import register
from nyshporka.core import casekey as ck


@pytest.mark.parametrize("raw, key", [
    ("38св48", "38sv48"),
    ("38СВ48", "38sv48"),
    ("8 св. 38", "8sv38"),
    ("8, св.038", "8sv38"),
    ("008sv38", "8sv38"),
    ("8а св. 38", "8asv38"),
    ("53св56_2", "53sv56_2"),
])
def test_every_spelling_of_a_bundle_folds_to_one_key(raw: str, key: str) -> None:
    assert ck.norm_part(raw) == key


@pytest.mark.parametrize("raw, key", [
    ("2а", "2a"), ("8433", "8433"), ("00114", "114"), ("7049ч", "7049ч"), ("5доп", "5dop"),
])
def test_numbers_without_a_bundle_stay_as_they_were(raw: str, key: str) -> None:
    assert ck.norm_part(raw) == key


@pytest.mark.parametrize("key, shown", [
    ("8sv38", "8св38"), ("8asv38", "8асв38"), ("53sv56_2", "53св56_2"), ("2a", "2а"),
])
def test_show_part_writes_the_bundle_as_the_archive_does(key: str, shown: str) -> None:
    assert ck.show_part(key) == shown


@pytest.mark.parametrize("typed", [
    "ДААстрО 687-1а-38св48",
    "ДААстрО 687-1а-38 св. 48",
    "ДААстрО ф.687 оп.1а св.48 д.38",
    "ДААстрО ф.687 оп.1а спр.38 св.48",
    "GAAO/687/1a/38sv48",
])
def test_an_address_with_a_bundle_round_trips(typed: str) -> None:
    """Кожна форма → той самий ключ → шифра для показу → назад той самий ключ."""
    a = L.parse_address(typed)
    assert a is not None and (a.fond, a.opys, a.spr) == ("687", "1a", "38sv48")
    shown = ck.show_shifra("ДААстрО", a.fond, a.opys, a.spr)
    assert shown == "ДААстрО 687-1а-38св48"
    b = L.parse_address(shown)
    assert b is not None and (b.fond, b.opys, b.spr) == (a.fond, a.opys, a.spr)


def test_a_saint_in_a_title_is_not_a_bundle() -> None:
    """«св. Миколая» після номера — назва, а не зв'язка; злите слово — не справа."""
    assert L.parse_address("ДАХмО 315-1-261 св. Миколая") is None
    found = re.findall(L._SHIFRA_RE, "тека ДАХмО 315-1-261 св. Миколая, 230-1-2а")
    assert [f[2] for f in found] == ["261", "2а"]
    assert ck.glued_word("261Справа")


def test_register_takes_a_spaced_bundle_only_where_it_ends_the_shifra() -> None:
    s = register.parse_shifra("ДААстрО 687-1а-8 св. 38")
    # Шифра їде в паспорт — злито, щоб розбір прози не взяв «8».
    assert s.spr == "8св38" and ck.norm_part(s.spr) == "8sv38"
    assert s.as_text().endswith("687-1а-8св38")
    # Далі текст — зв'язка це чи «св. 40 мучеників», з рядка не видно: відмова,
    # а не справа «8», що злила б книги різних зв'язок.
    with pytest.raises(register.RegisterError, match="злито"):
        register.parse_shifra("ДААстрО 687-1а-8 св. 38 Ревизские сказки")


def test_a_part_of_a_bundled_case_is_recognised_as_a_part() -> None:
    from nyshporka.share import publish

    m = publish._CHASTYNA_FS.match("53sv56_2")
    assert m and m.group(1) == "53sv56" and m.group(2) == "2"
    assert publish._CHASTYNA_FS.match("53св56_2")
