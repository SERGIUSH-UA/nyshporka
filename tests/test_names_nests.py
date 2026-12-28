"""Гнізда імен: латинські й галицькі форми, і те, що старі ключі не зсунулись.

🔴 `norm_given` — ключ зводу осіб і якорів. Нова форма в гнізді безпечна, а нове
гніздо, що відібрало форму в старого, мовчки перероблює канонічні ключі всіх
осіб: тож тут стережеться, що жодна форма не стоїть у двох гніздах і що
ключі відомих форм ті самі, що були до розширення.
"""
from __future__ import annotations

import pytest

from nyshporka.records import names as N
from nyshporka.utils.translit import normalize_archival as norm


def test_no_form_belongs_to_two_nests() -> None:
    seen: dict[str, str] = {}
    for key, variants in N._ALIASES.items():
        for form in {norm(key), *(norm(v) for v in variants)}:
            owner = seen.setdefault(form, norm(key))
            assert owner == norm(key), f"«{form}» у гніздах {owner} і {norm(key)}"


#: Ключі, зняті ДО розширення гнізд (norm_given відомих форм).
OLD_KEYS = {
    "Іоаннъ": "ivan", "Ѳеодоръ": "fedor", "Осип": "iosif", "Григорій": "grigorii",
    "Явдоха": "evdokia", "Михайло": "mihail", "Микола": "nikolai", "Степан": "stefan",
    "Тетяна": "tatana", "Настя": "anastasia", "Параска": "paraskeva", "Олексій": "aleksei",
    "Катерина": "ekaterina", "Петро": "petr", "Прокопій": "prokop", "Ілля": "ila",
    "Софія": "sofia", "Дмитро": "dmitrii",
}


@pytest.mark.parametrize(("form", "key"), sorted(OLD_KEYS.items()))
def test_old_canonical_keys_do_not_move(form: str, key: str) -> None:
    assert N.norm_given(form) == key


@pytest.mark.parametrize("latin", [
    "Georgius", "Gregorius", "Michael", "Michaël", "Joannes", "Nicolaus", "Stephanus",
    "Demetrius", "Basilius", "Petrus", "Theodorus", "Alexius", "Lucas", "Elias",
    "Procopius", "Parascevia", "Eudoxia", "Catharina", "Theodosia", "Sophia", "Tatianna",
])
def test_latin_forms_join_their_nest(latin: str) -> None:
    assert N.known_given(latin), latin
    assert N.norm_given(latin) != norm(latin)


@pytest.mark.parametrize(("a", "b"), [
    ("Юрко", "Georgius"), ("Юрій", "Jerzy"), ("Гринь", "Григорій"), ("Гриць", "Gregorius"),
    ("Michaël", "Михайло"), ("Параня", "Параскевія"), ("Феся", "Теодозія"),
    ("Кася", "Катерина"), ("Олекса", "Alexius"), ("Ілько", "Ілля"), ("Євдоха", "Eudoxia"),
    ("Матвій", "Matthaeus"), ("Матвій", "Mathaeus"), ("Матвей", "Matheus"),
    ("Пантелеймон", "Pantaleon"), ("Яким", "Joachimus"), ("Остап", "Eustachius"),
    ("Гнат", "Ignatius"), ("Сидір", "Isidorus"), ("Захар", "Zacharias"), ("Корній", "Cornelius"),
    ("Кирило", "Cyrillus"), ("Ярема", "Jeremias"), ("Хівря", "Febronia"), ("Розалія", "Rosalia"),
    ("Єва", "Ewa"),
])
def test_galician_and_latin_forms_are_one_name(a: str, b: str) -> None:
    assert N.norm_given(a) == N.norm_given(b)
    assert set(N.expand_given(a)) == set(N.expand_given(b))


def test_a_diaeresis_form_is_found_by_the_plain_one() -> None:
    assert N.norm_given("Michaël") == N.norm_given("Michael")


def test_the_three_letter_form_is_not_in_a_nest() -> None:
    """«Jur» коротший за поріг порівняння й лише додавав би шум у стеми."""
    assert not N.known_given("Jur")


@pytest.mark.parametrize(("a", "b"), [
    ("Моисей", "Мовша"), ("Моисей", "Мошко"), ("Мойсей", "Мойше"), ("Мошка", "Мовша"),
    ("Гирш", "Гершко"), ("Герш", "Гирш"), ("Исаак", "Ицхок"), ("Исаак", "Іцко"),
    ("Айзик", "Ицко"), ("Авраам", "Аврум"), ("Абрам", "Авраамъ"), ("Соломон", "Шлёма"),
    ("Шлойма", "Шлема"), ("Лейб", "Лейбуш"), ("Ревекка", "Рывка"),
])
def test_jewish_spellings_of_one_name(a: str, b: str) -> None:
    assert N.norm_given(a) == N.norm_given(b)
    assert set(N.expand_given(a)) == set(N.expand_given(b))


@pytest.mark.parametrize(("a", "b"), [
    ("Гершон", "Гирш"), ("Гершон", "Гершко"), ("Исаакий", "Исаак"), ("Лейб", "Лев"),
    ("Лейба", "Леон"), ("Шлема", "Моисей"), ("Гиля", "Гилель"), ("Гирш", "Григорий"),
    ("Гиля", "Илья"), ("Бася", "Берта"),
])
def test_different_names_stay_apart(a: str, b: str) -> None:
    assert N.norm_given(a) != N.norm_given(b)


#: Ключі церковних форм тих самих імен, зняті ДО появи єврейських гнізд.
@pytest.mark.parametrize(("form", "key"), [
    ("Моисей", "moisei"), ("Мойсей", "moisei"), ("Авраам", "avraam"),
    ("Исаак", "isaak"), ("Соломон", "solomon"), ("Григорій", "grigorii"),
])
def test_church_forms_keep_their_keys(form: str, key: str) -> None:
    assert N.norm_given(form) == key


@pytest.mark.parametrize(("patronymic", "father"), [
    ("Мошковичъ", "Мовша"), ("Гершковна", "Гирш"), ("Абрамовичъ", "Авраам"),
    ("Ицковичъ", "Исаак"), ("Шлемовъ", "Соломон"), ("Лейбовичъ", "Лейб"),
])
def test_jewish_patronymics_reach_the_fathers_nest(patronymic: str, father: str) -> None:
    stems = set(N.expand_patronymic(patronymic))
    assert stems & set(N.expand_patronymic(father + "овичъ")), stems


@pytest.mark.parametrize(("old", "new"), [
    ("Гиля", "Илья"), ("Гилель", "Ілля"), ("Бася", "Берта"), ("Гершко", "Григорій"),
])
def test_soviet_replacements_live_in_the_folk_layer_only(old: str, new: str) -> None:
    for a, b in ((old, new), (new, old)):
        seed = [norm(a)]
        assert norm(b) not in N.expand_stems(seed)[0]
        got, origin = N.expand_stems(seed, folk=True)
        assert N.norm_given(b) in {N.norm_given(x) for x in got}, (a, b, got)
        assert N.ORIGIN_FOLK in origin.values()


def _znaideno(imia: str, slova: list[str]) -> set[str]:
    """Слова, які берє сховище сторінок на запит іменем."""
    from nyshporka.pagestore.query import _score

    stems, origin = N.expand_stems([norm(imia)])
    return {w for w in slova if _score(norm(w), stems, origin)[0] >= 80}


@pytest.mark.parametrize(("imia", "svoi", "chuzhi"), [
    ("Гирш", ["Гершка", "Гершкомъ", "Герша", "Гиршъ"], ["Гершон", "Гершуненко", "Герус"]),
    ("Моисей", ["Мошка", "Мошку", "Мовшею", "Мошковъ"], ["Москаленко", "Московский", "Москва"]),
    ("Авраам", ["Абрама", "Абрамъ"], ["Абрамчук"]),
])
def test_short_nest_forms_are_whole_words(imia: str, svoi: list[str], chuzhi: list[str]) -> None:
    """🔴 Форма, яку додав довідник, збігається словом чи відмінком, а не початком прізвища:
    «Мошко» стоїть на початку «Московский», «Герш» — на початку «Гершон» (#71)."""
    assert _znaideno(imia, svoi + chuzhi) == set(svoi)


def test_decode_hits_drop_surnames_of_a_nest_form() -> None:
    """Те саме в пошуку по декоду — і лише для форм довідника, не для набраного людиною."""
    from nyshporka.search import decode as D

    def khity(imia: str) -> set[str]:
        stems, origin = N.expand_stems([norm(imia)])
        slova = [norm(w) for w in ("Мошка", "Московский", "Моисеевъ")]
        hits = [{"norm": slova[i], "stem": stems[si], "score": round(sc)}
                for i, (sc, si) in D._matches(slova, stems, 78).items()]
        return {h["norm"] for h in D.lyshe_imena(hits, stems, origin, 78)}

    assert norm("Московский") not in khity("Моисей")
    assert {norm("Мошка"), norm("Моисеевъ")} <= khity("Моисей")
    assert norm("Московский") in khity("Моско")


@pytest.mark.parametrize(("q", "slovo"), [
    ("Мошко", "Моисеевичъ"), ("Мошко", "Моисеемъ"), ("Мошко", "Мовшевой"), ("Мошко", "Моисея"),
    ("Моисей", "Мошкова"), ("Моисей", "Мошко-Лейба"), ("Моисей", "Шаргородскій Мошко"),
    ("Ицко", "Исаковичъ"), ("Ицко", "Ицхакъ"), ("Гирш", "Herszkowicz"), ("Исаак", "Абрамъ-Ицко"),
    ("Гирш", "Hersz"), ("Исаак", "Ицикъ"),
])
def test_short_forms_keep_patronymics_cases_and_compounds(q: str, slovo: str) -> None:
    from nyshporka.pagestore.query import _score
    stems, origin = N.expand_stems([norm(q)])
    assert _score(norm(slovo), stems, origin)[0] >= 78


@pytest.mark.parametrize(("q", "slovo"), [
    ("Моисей", "Московскій"), ("Моисей", "Мошковскій Иванъ"), ("Гершко", "Гиршберг"),
    ("Исаак", "Ицковскій"), ("Авраам", "Абрамовскій")])
def test_short_forms_do_not_bring_surnames(q: str, slovo: str) -> None:
    from nyshporka.pagestore.query import _score
    stems, origin = N.expand_stems([norm(q)])
    assert _score(norm(slovo), stems, origin)[0] < 78
