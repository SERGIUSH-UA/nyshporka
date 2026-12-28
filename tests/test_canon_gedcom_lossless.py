"""🌱 Імпорт GEDCOM без мовчазних втрат (#45): кожен тег першого рівня або
перенесено, або пропущено з причиною у звіті.

Дерево з Ancestry на ~950 осіб губило 167 `FACT`, 21 `_MILT`, 13 `NATU`, місця в
109 `EVEN` і 151 `OCCU` та нотатки в ~850 подіях, а звіт мовчав. Дерево, що
виглядає повним, а повним не є, гірше за явно неповне: дослідник не шукає
того, що «вже є».
"""
from __future__ import annotations

import typing

from nyshporka.models.fact import Fact, FactType

#: R1 — нові типи, для яких `other` занадто розмите.
NEW_TYPES = ("immigration", "naturalization", "census", "confirmation", "probate", "will",
             "cremation", "engagement", "graduation", "retirement", "description", "title")


def test_new_fact_types_and_the_note_are_an_extension_of_the_model() -> None:
    known = set(typing.get_args(FactType))
    assert set(NEW_TYPES) <= known
    assert Fact(type="naturalization", note="Вік: 45").note == "Вік: 45"
    # R8: картка, засіяна старою версією, — без поля `note` — читається як і була.
    old = Fact.model_validate({"type": "birth", "status": "hypothesis"})
    assert old.note == ""


# ── імпорт ───────────────────────────────────────────────────────────────────
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402

from nyshporka.canon import check as C  # noqa: E402
from nyshporka.canon import gedcom as G  # noqa: E402
from nyshporka.core import workspace as W  # noqa: E402
from nyshporka.ids import family_id, person_id  # noqa: E402
from nyshporka.models import Family, Person  # noqa: E402
from nyshporka.storage.files import read_family, read_person  # noqa: E402

pytest.importorskip("ged4py")

# Усі теги з п. 1А issue #45: GEDCOM 5.5.1/7 і розширення Ancestry, плюс
# невідомий `_XYZ`, чутливе, службове й посилання на нотатку, якої немає.
# Ivan (I1) помер — не private; Maria (I2) — `DEAT Y`, теж не private; Онука
# (I3) — жива; I4 — без смерті, але `RESN confidential`.
ALL_TAGS = """0 HEAD
1 CHAR UTF-8
1 GEDC
2 VERS 5.5.1
0 @I1@ INDI
1 NAME Іван /Коваль/
1 SEX M
1 BIRT
2 DATE 1850
2 PLAC Село, Повіт, Губернія
1 CHRA
2 DATE 1870
1 DEAT
2 DATE 1910
2 CAUS тиф
2 AGE 60
1 BURI
2 DATE 1910
1 CREM
2 DATE 1910
1 IMMI
2 DATE 1880
2 PLAC New York, USA
2 NOTE Судно Kaiser, порт Гамбург
1 NATU
2 DATE 1890
1 EMIG
2 DATE 1879
1 CENS
2 DATE 1900
2 ADDR 12 Main st
3 CITY Chicago
1 CONF
1 FCOM
1 BARM
1 BASM
1 BLES
1 ADOP
1 ORDN
1 GRAD
2 DATE 1872
1 RETI
2 DATE 1905
1 PROB
2 DATE 1911
1 WILL
2 DATE 1909
1 DSCR високий
1 TITL пан
1 PROP хата
1 CAST міщанин
1 NCHI 3
1 NMR 1
1 OCCU коваль
2 CONC  і слюсар
2 PLAC Чикаго
1 EVEN
2 TYPE Прибуття
2 DATE 1880
2 PLAC New York, USA
2 NOTE @N1@
1 FACT блакитні
2 TYPE Колір очей
1 _MILT
2 DATE 1898
2 NOTE рядовий
2 SOUR @S1@
1 _MDCL астма
1 _FUN
2 DATE 1910
1 _DCAUSE тиф
1 _DEG бакалавр
1 _ELEC староста
1 _EMPLOY фабрика
1 _EXCM
1 _XYZ щось
2 TYPE Дивне
2 DATE 1890
1 IDNO 12345
1 SSN 123-45-6789
1 _MILTID 777
1 EMAIL скринька-коваля
1 PHON 555
1 ADDR вулиця Ринок, 1
1 _UID ABC
1 CHAN
2 DATE 1 JAN 2020
1 SOUR @S1@
1 RIN 101
1 FAMS @F1@
1 NOTE Нотатка особи
1 NOTE @N2@
1 NOTE @N9@
0 @I2@ INDI
1 NAME Марія /Коваль/
1 SEX F
1 BIRT
2 DATE 1855
1 DEAT Y
1 RESI
2 DATE весна 1897
1 FAMS @F1@
1 SSN 999
0 @I3@ INDI
1 NAME Онука /Коваль/
1 SEX F
1 BIRT
2 DATE 1990
1 SSN 111
0 @I4@ INDI
1 NAME Прихований /Коваль/
1 BIRT
2 DATE 1800
1 RESN confidential
0 @F1@ FAM
1 HUSB @I1@
1 WIFE @I2@
1 ENGA
2 DATE 1874
1 MARB
2 DATE 1875
1 MARR
2 DATE 1875
2 HUSB
3 AGE 25
2 WIFE
3 AGE 20
1 MARC
1 MARL
1 MARS
1 ANUL
1 DIVF
1 DIV
1 _SEPR
1 CENS
2 DATE 1900
1 RESI вулиця Ринок
1 EVEN
2 TYPE Переїзд
1 FACT
2 TYPE Віно
1 NCHI 3
1 NOTE Нотатка родини
1 _UID FAMUID
0 @N1@ NOTE Пасажирський список
1 CONT рядок 2
0 @N2@ NOTE Спільна нотатка
0 @S1@ SOUR
1 TITL Перепис
0 TRLR
"""


@pytest.fixture
def space(tmp_path: Path) -> Path:
    (tmp_path / W.MARKER).write_text('[workspace]\nschema = 1\nname = "t"\n', encoding="utf-8")
    W.use(W.Workspace(root=tmp_path, name="t", origin="test"))
    return tmp_path


@pytest.fixture
def ged(tmp_path: Path) -> Path:
    p = tmp_path / "incoming" / "all.ged"
    p.parent.mkdir()
    p.write_text(ALL_TAGS, encoding="utf-8")
    return p


def _level1_tags(text: str) -> dict[str, int]:
    """Скільки разів кожен тег першого рівня трапляється в записах INDI і FAM."""
    out: dict[str, int] = {}
    inside = False
    for line in text.splitlines():
        parts = line.split(" ")
        if parts[0] == "0":
            inside = len(parts) > 2 and parts[2] in ("INDI", "FAM")
        elif parts[0] == "1" and inside:
            out[parts[1]] = out.get(parts[1], 0) + 1
    return out


def _canon(space: Path) -> tuple[dict[str, Person], Family]:
    canonical = space / "data" / "canonical"
    persons = {pid: read_person(canonical / "persons" / f"{pid}.md")
               for pid in (person_id(i) for i in range(1, 5))}
    return persons, read_family(canonical / "families" / f"{family_id(1)}.md")


def _one(p: Person | Family, kind: str, value_has: str = "") -> Fact:
    hits = [f for f in p.facts if f.type == kind and value_has in (f.value or "")]
    assert len(hits) == 1, (kind, value_has, [f.model_dump() for f in p.facts])
    return hits[0]


def test_no_first_level_tag_is_dropped_silently(space: Path, ged: Path) -> None:
    """Критерій 1: на кожне входження тегу — рядок звіту: факт, картка чи пропуск
    з причиною. Сума звіту дорівнює лічбі по файлу — тег за тегом."""
    rep = G.import_file(space, ged)
    expected = _level1_tags(ALL_TAGS)
    got = {tag: c.total for tag, c in rep.tags.items()}
    assert got == expected
    for tag, c in rep.tags.items():
        assert all(reason for reason in c.skipped), f"{tag}: пропуск без причини"


def test_even_and_occu_with_plac_get_a_place(space: Path, ged: Path) -> None:
    """Критерій 2: `_attr` не читав PLAC — заняття й події з TYPE були без місця."""
    G.import_file(space, ged)
    ivan = _canon(space)[0][person_id(1)]
    occu = _one(ivan, "occupation", "коваль")
    assert occu.place_id is not None
    assert occu.value == "коваль і слюсар", "CONC склеюється, а не обрізається"
    even = _one(ivan, "other", "Прибуття")
    assert even.place_id is not None and even.date is not None


def test_notes_go_to_the_fact_and_to_the_card_body(space: Path, ged: Path) -> None:
    """Критерій 3: NOTE під подією → `note` факту, NOTE запису → тіло картки,
    зокрема за посиланням `@N…@`; посилання в нікуди — у звіті, а не мовчки."""
    rep = G.import_file(space, ged)
    persons, fam = _canon(space)
    ivan = persons[person_id(1)]
    assert "Судно Kaiser" in _one(ivan, "immigration").note
    assert _one(ivan, "other", "Прибуття").note == "Пасажирський список\nрядок 2"
    assert _one(ivan, "military").note == "рядовий"
    assert "GEDCOM" in ivan.notes
    assert "Нотатка особи" in ivan.notes and "Спільна нотатка" in ivan.notes
    assert "Нотатка родини" in fam.notes
    assert "@N9@" in rep.broken_refs
    # `@N9@` нічого не дав картці: це пропуск із причиною, а не «у картку».
    assert rep.tags["NOTE"].card == 3 and sum(rep.tags["NOTE"].skipped.values()) == 1


def test_age_addr_and_unparsed_date_are_kept_in_the_note(space: Path, ged: Path) -> None:
    G.import_file(space, ged)
    persons, fam = _canon(space)
    ivan, maria = persons[person_id(1)], persons[person_id(2)]
    assert "60" in _one(ivan, "death").note
    census = _one(ivan, "census").note
    assert "12 Main st" in census and "Chicago" in census
    marriage = _one(fam, "marriage").note
    assert "25" in marriage and "20" in marriage
    # Дату, яку ged4py не розібрав, не викидаємо: її текст — у нотатці факту.
    resi = _one(maria, "residence")
    assert resi.date is None and "весна 1897" in resi.note


def test_cause_of_death_is_the_value_of_the_death(space: Path, ged: Path) -> None:
    """Критерій 4; `DEAT Y` — прапорець «подія була», а не значення."""
    G.import_file(space, ged)
    persons, _ = _canon(space)
    assert _one(persons[person_id(1)], "death").value == "тиф"
    assert _one(persons[person_id(2)], "death").value is None


def test_tags_map_to_their_types(space: Path, ged: Path) -> None:
    """Критерій 5 і решта таблиці R3."""
    rep = G.import_file(space, ged)
    persons, fam = _canon(space)
    ivan = persons[person_id(1)]
    for kind in ("military", "naturalization", "immigration", "census", "cremation",
                 "probate", "will", "graduation", "retirement", "confirmation",
                 "emigration", "burial"):
        _one(ivan, kind)
    assert _one(ivan, "description").value == "високий"
    assert _one(ivan, "title").value == "пан"
    assert len([f for f in ivan.facts if f.type == "baptism"]) == 1, "CHRA → хрещення"
    assert _one(ivan, "other", "Колір очей").value == "Колір очей: блакитні"
    assert _one(ivan, "other", "Medical").value == "Medical: астма"
    assert _one(ivan, "other", "Funeral").date is not None, "_FUN — не поховання"
    _one(fam, "engagement")
    _one(fam, "marriage")
    _one(fam, "divorce")
    assert _one(fam, "other", "Marriage banns").date is not None, "оголошення — не шлюб"
    _one(fam, "other", "Переїзд")
    assert (rep.tags["_MILT"].typed, rep.tags["FACT"].other) == (1, 2)


def test_unknown_tag_becomes_other_and_is_reported(space: Path, ged: Path) -> None:
    """Критерій 6: мітка — сам тег, `TYPE` її уточнює, а не заміняє."""
    rep = G.import_file(space, ged)
    xyz = _one(_canon(space)[0][person_id(1)], "other", "Дивне")
    assert xyz.value == "_XYZ (Дивне): щось" and xyz.date is not None
    assert rep.tags["_XYZ"].other == 1 and rep.tags["_XYZ"].unknown


def test_identifiers_are_not_imported_without_the_flag(space: Path, ged: Path) -> None:
    """Критерій 7: SSN, IDNO, контакти — лише з прапорцем і лише не-private."""
    rep = G.import_file(space, ged)
    for p in _canon(space)[0].values():
        text = " ".join(f"{f.value} {f.note}" for f in p.facts)
        for secret in ("123-45-6789", "999", "111", "12345", "777", "скринька-коваля", "555"):
            assert secret not in text, (p.id, secret)
    assert sum(rep.tags["SSN"].skipped.values()) == 3
    assert rep.sensitive_skipped == 8


def test_identifiers_with_the_flag_only_for_the_not_private(space: Path, ged: Path) -> None:
    rep = G.import_file(space, ged, G.Options(include_identifiers=True))
    persons, _ = _canon(space)
    assert _one(persons[person_id(2)], "other", "SSN").value == "SSN: 999"
    assert not [f for f in persons[person_id(3)].facts if "111" in (f.value or "")]
    assert rep.tags["SSN"].other == 2 and sum(rep.tags["SSN"].skipped.values()) == 1


def test_resn_confidential_makes_the_person_private(space: Path, ged: Path) -> None:
    G.import_file(space, ged)
    persons, _ = _canon(space)
    assert persons[person_id(4)].private
    assert not persons[person_id(1)].private and not persons[person_id(2)].private


def test_dry_run_reports_the_same_as_the_real_run(space: Path, ged: Path) -> None:
    dry = G.import_file(space, ged, dry_run=True).as_dict()
    real = G.import_file(space, ged).as_dict()
    for k in ("written",):
        dry.pop(k), real.pop(k)
    assert dry == real
    assert real["records_skipped"] == {"SOUR": 1}
    assert real["subtags_skipped"]["SOUR"] == 1


def test_canon_from_every_tag_passes_the_check(space: Path, ged: Path) -> None:
    """Критерій 8 з іншого боку: що б не принесло дерево, канон читається."""
    G.import_file(space, ged)
    report = C.check(space)
    assert report.ok, [i for i in report.issues if i.severity == "ERROR"]


# ── оп і командний рядок ─────────────────────────────────────────────────────
def test_the_op_takes_the_flag_and_warns_about_skipped_identifiers(space: Path, ged: Path) -> None:
    from nyshporka import ops as O

    env = O.call("canon.import", {"file": str(ged), "dry_run": True})
    assert env.ok and env.data["sensitive_skipped"] == 8
    assert env.data["tags"]["FACT"]["other"] == 2
    codes = {w.code for w in env.warnings}
    assert {"identifiers_skipped", "broken_refs", "dates_as_text"} <= codes
    env = O.call("canon.import", {"file": str(ged), "include_identifiers": True})
    assert env.ok and env.data["written"] and env.data["sensitive_skipped"] == 1


def test_the_cli_prints_what_went_where_by_tag(space: Path, ged: Path) -> None:
    """R6: і `--dry-run`, і справжній прогін друкують звіт по тегах."""
    from typer.testing import CliRunner

    from nyshporka.cli import app

    res = CliRunner().invoke(app, ["canon", "import", str(ged), "--dry-run"])
    assert res.exit_code == 0, res.output
    lines = {ln.split()[0]: ln for ln in res.output.splitlines() if ln.strip()}
    assert "FACT" in lines and "_XYZ" in lines and "SSN" in lines
    assert "--include-identifiers" in lines["SSN"]
    assert "невідомий" in lines["_XYZ"]
    res = CliRunner().invoke(app, ["canon", "import", str(ged), "--include-identifiers"])
    assert res.exit_code == 0, res.output
    assert "FACT" in res.output


# ── підписи типів фактів ─────────────────────────────────────────────────────
def test_every_fact_type_has_a_label_in_every_site_language() -> None:
    """R9: без підпису сайт показував би сирий тег («Naturalization» в
    українській збірці) — читач не знає, що це наш тип, а не текст запису."""
    from nyshporka.site.i18n import S

    for lang, strings in S.items():
        missing = [t for t in typing.get_args(FactType) if f"f.{t}" not in strings]
        assert not missing, (lang, missing)


def test_every_fact_type_has_a_label_in_every_dashboard_language() -> None:
    import re
    from pathlib import Path as _P

    import nyshporka.daemon as D

    folder = _P(D.__file__).parent / "static" / "core" / "strings"
    langs = sorted(folder.glob("*.js"))
    assert {js.stem for js in langs} == {"uk", "en", "pl", "ro", "fr", "de", "it", "es", "he", "ru"}
    for js in langs:
        text = js.read_text(encoding="utf-8")
        for prefix in ("fact", "canon.ft"):
            have = set(re.findall(rf"'{re.escape(prefix)}\.(\w+)'\s*:", text))
            missing = [t for t in typing.get_args(FactType) if t not in have]
            assert not missing, (js.name, prefix, missing)


def test_new_life_events_feed_the_timeline_and_the_lifespan() -> None:
    """Перепис чи натуралізація кажуть, що людина жила того року; спадкова
    справа — ні (буває через роки після смерті), тож її рік життя не подовжує."""
    from nyshporka.models import GedDate, NameVariant
    from nyshporka.storage import reindex as R

    p = Person(id=person_id(1), names=[NameVariant(form="Іван", primary=True)], facts=[
        Fact(type="census", date=GedDate(value="1897")),
        Fact(type="naturalization", date=GedDate(value="1905")),
        Fact(type="probate", date=GedDate(value="1930"))])
    assert R._life_fact_year_range(p.facts) == (1897, 1905)
    events = R._build_events([p], [])
    assert [e["label"] for e in events] == ["Натуралізація — Іван"]


def test_the_dashboard_card_shows_the_fact_note() -> None:
    """Картка канону в консолі показує `note` факту — інакше перенесене з
    GEDCOM (судно, адреса з перепису) видно лише у файлі."""
    import re
    from pathlib import Path as _P

    import nyshporka.daemon as D

    js = (_P(D.__file__).parent / "static" / "screens" / "canon.js").read_text(encoding="utf-8")
    facts = re.search(r"const facts = \(c\.facts \|\| \[\]\)\.map\(.*?\.join\(''\);", js, re.S)
    assert facts, "рядок фактів у картці не знайдено"
    assert "f.note" in facts.group(0) and "esc(f.note)" in facts.group(0)


# ── межові випадки з рецензії гілки ──────────────────────────────────────────
def _seed(space: Path, text: str, **opts: object) -> G.ImportReport:
    p = space / "incoming" / "edge.ged"
    p.parent.mkdir(exist_ok=True)
    # newline="": на Windows write_text перекладає \n у \r\n, і «\r\r\n» тесту MyHeritage ставав «\r\r\r\n»
    p.write_text(text, encoding="utf-8", newline="")
    return G.import_file(space, p, G.Options(**opts))  # type: ignore[arg-type]


def _read(space: Path, i: int) -> Person:
    return read_person(space / "data" / "canonical" / "persons" / f"{person_id(i)}.md")


_HEAD = "0 HEAD\n1 CHAR UTF-8\n1 GEDC\n2 VERS 5.5.1\n"


def test_identifiers_outside_the_fixed_list_are_still_identifiers(space: Path) -> None:
    """🔴 R7 називає клас («`_EMAIL` тощо»), а не перелік: `_SSN`, `EMAI`,
    `_PHONE` чи `FACT` з `TYPE SSN` живої людини не мусять опинитися в каноні."""
    rep = _seed(space, _HEAD + """0 @I1@ INDI
1 NAME Жива /Тестова/
1 BIRT
2 DATE 1985
1 _SSN 222-33-4444
1 EMAI скринька
1 _PHONE 555-0101
1 FACT 333-44-5555
2 TYPE Social Security Number
1 EVEN 444-55-6666
2 TYPE SSN
1 FACT блакитні
2 TYPE Колір очей
1 FACT 12 Main St, Springfield
2 TYPE Address
1 EVEN вул. Шевченка, 1
2 TYPE Адреса
1 _ADDR 5 Elm St
0 @I2@ INDI
1 NAME Покійний /Тестовий/
1 DEAT Y
1 FACT 777-88-9999
2 TYPE SSN
0 TRLR
""", include_identifiers=True)
    text = " ".join(f"{f.value} {f.note}" for f in _read(space, 1).facts)
    for secret in ("222-33", "скринька", "555-0101", "333-44", "444-55", "Main St",
                   "Шевченка", "Elm St"):
        assert secret not in text, secret
    assert "Колір очей: блакитні" in text, "звичайний FACT лишається фактом"
    assert rep.sensitive_skipped == 8
    assert _one(_read(space, 2), "other", "777").value == "SSN: 777-88-9999"


def test_a_closed_family_hides_its_spouses_and_their_media(space: Path) -> None:
    """`RESN` родини закриває подружжя, і фото весілля лягає в картку вже закритого.
    Контакти родини з живою дитиною не пишуться навіть із прапорцем."""
    rep = _seed(space, _HEAD + """0 @I1@ INDI
1 NAME Чоловік /Тестовий/
1 DEAT Y
1 FAMS @F1@
0 @I2@ INDI
1 NAME Дружина /Тестова/
1 DEAT Y
1 FAMS @F1@
0 @I3@ INDI
1 NAME Батько /Тестовий/
1 DEAT Y
1 FAMS @F2@
0 @I4@ INDI
1 NAME Дитина /Тестова/
1 BIRT
2 DATE 1990
1 FAMC @F2@
0 @F1@ FAM
1 HUSB @I1@
1 WIFE @I2@
1 RESN confidential
1 OBJE
2 FILE wedding.jpg
0 @F2@ FAM
1 HUSB @I3@
1 CHIL @I4@
1 PHON 555-0200
0 TRLR
""", include_identifiers=True)
    assert rep.tags["OBJE"].card == 1 and not rep.tags["OBJE"].skipped
    assert _read(space, 1).private and _read(space, 2).private
    assert [m.caption for m in _read(space, 1).media] == ["родина"]
    assert not _read(space, 2).media
    assert not _read(space, 3).private
    fam = read_family(space / "data" / "canonical" / "families" / f"{family_id(2)}.md")
    assert not [f for f in fam.facts if "555" in (f.value or "")]
    assert sum(rep.tags["PHON"].skipped.values()) == 1


def test_gedcom7_shared_notes_are_read(space: Path) -> None:
    """GEDCOM 7: спільна нотатка — запис `SNOTE`; `@VOID@` — явне «нічого»,
    а не посилання в нікуди."""
    rep = _seed(space, """0 HEAD
1 GEDC
2 VERS 7.0
0 @N1@ SNOTE Спільна сьома
0 @I1@ INDI
1 NAME Іван /Тестовий/
1 DEAT Y
1 SNOTE @N1@
1 FAMC @VOID@
1 RESI
2 SNOTE @N1@
0 TRLR
""")
    ivan = _read(space, 1)
    assert "Спільна сьома" in ivan.notes
    assert _one(ivan, "residence").note == "Спільна сьома"
    assert rep.broken_refs == [] and "SNOTE" not in rep.records_skipped


def test_address_parts_survive_and_are_not_reported_as_lost(space: Path) -> None:
    rep = _seed(space, _HEAD + """0 @I1@ INDI
1 NAME Іван /Тестовий/
1 DEAT Y
1 RESI
2 ADDR вул. Київська, 5
3 CITY Київ
3 CTRY Україна
1 ADDR 1 Main St
2 CITY Springfield
2 CTRY USA
0 TRLR
""", include_identifiers=True)
    ivan = _read(space, 1)
    assert "вул. Київська, 5, Київ, Україна" in _one(ivan, "residence").note
    assert _one(ivan, "other", "Main").value == "Address: 1 Main St, Springfield, USA"
    assert "CITY" not in rep.subtags_skipped and "CTRY" not in rep.subtags_skipped


def test_death_cause_record_keeps_its_note(space: Path) -> None:
    rep = _seed(space, _HEAD + """0 @I1@ INDI
1 NAME Іван /Тестовий/
1 DEAT
2 DATE 1900
1 _DCAUSE тиф
2 NOTE за метричною книгою
2 SOUR @S1@
0 TRLR
""")
    death = _one(_read(space, 1), "death")
    assert death.value == "тиф" and "за метричною книгою" in death.note
    assert rep.subtags_skipped == {"SOUR": 1}


def test_an_event_closed_in_the_tree_is_skipped_with_a_reason(space: Path) -> None:
    rep = _seed(space, _HEAD + """0 @I1@ INDI
1 NAME Іван /Тестовий/
1 DEAT Y
1 EVEN
2 TYPE Arrival
2 RESN confidential
2 NOTE приїхав із братом
0 TRLR
""")
    assert not [f for f in _read(space, 1).facts if f.type == "other"]
    assert rep.tags["EVEN"].other == 0 and sum(rep.tags["EVEN"].skipped.values()) == 1


def test_html_from_a_foreign_tree_becomes_plain_text(space: Path) -> None:
    """MyHeritage кладе в NOTE шматки HTML: на сайт вони йшли б як є, разом із
    `<script>` із чужого дерева. Текст лишається, розмітка — ні."""
    _seed(space, _HEAD + """0 @I1@ INDI
1 NAME Іван /Тестовий/
1 DEAT Y
1 NOTE <p>Перший абзац</p><p>Другий &amp; останній</p><script>x()</script>
1 RESI
2 NOTE <div class="x">Адреса з перепису<br>кв. 4
0 TRLR
""")
    ivan = _read(space, 1)
    assert "Перший абзац\n" in ivan.notes and "Другий & останній" in ivan.notes
    assert "<" not in ivan.notes
    assert _one(ivan, "residence").note == "Адреса з перепису\nкв. 4"


# ── друга рецензія PR #48 ────────────────────────────────────────────────────
def _md(text: str) -> str:
    """Як сайт роду побачить Markdown картки (без mkdocs, тим самим розбирачем)."""
    markdown = pytest.importorskip("markdown")
    return str(markdown.markdown(text, extensions=["md_in_html"]))


def test_encoded_markup_does_not_come_back_as_live_html(space: Path) -> None:
    """🔴 `&lt;script&gt;` у нотатці чужого дерева: розкодування ПІСЛЯ вирізання
    тегів повертало живий `<script>` у тіло картки, а шаблон друкує його як є."""
    _seed(space, _HEAD + """0 @I1@ INDI
1 NAME Іван /Тестовий/
1 DEAT Y
1 NOTE &lt;script&gt;x()&lt;/script&gt;до &lt;svg onload=x()&gt; після
1 NOTE [джерело](javascript:alert(1))
1 RESI
2 NOTE &lt;img src=y onerror=x()&gt;кв. 4
0 TRLR
""")
    ivan = _read(space, 1)
    page = _md(ivan.notes)
    assert "<script" not in page and "<svg" not in page, page
    assert 'href="javascript' not in page, page
    assert "<img" not in _one(ivan, "residence").note


def test_angle_brackets_that_are_not_html_are_kept(space: Path) -> None:
    """Імпорт без втрат: «<son>», «<b. 1850>» чи «x < y > z» у нотатці — текст, а
    не тег: тег HTML — це назва, за якою пробіл, `/` або `>`, а не межа слова."""
    _seed(space, _HEAD + """0 @I1@ INDI
1 NAME Іван /Тестовий/
1 DEAT Y
1 RESI
2 NOTE John <son> b. 1850
1 CENS
2 NOTE Son of Mary <b. 1850> and <b>Ivan</b> <i.e. Jack>; see <p. 45>
1 EVEN
2 TYPE Прибуття
2 NOTE x < y and z > w
0 TRLR
""")
    ivan = _read(space, 1)
    assert _one(ivan, "residence").note == "John <son> b. 1850"
    assert _one(ivan, "census").note == "Son of Mary <b. 1850> and Ivan <i.e. Jack>; see <p. 45>"
    assert _one(ivan, "other", "Прибуття").note == "x < y and z > w"


def test_a_record_without_xref_is_imported(space: Path) -> None:
    """GEDCOM 7 дозволяє запис без `@xref@`, коли на нього ніхто не посилається.
    Таблиці будувались за `str(xref)`, а шукались за сирим `None` — KeyError."""
    rep = _seed(space, """0 HEAD
1 GEDC
2 VERS 7.0
0 INDI
1 NAME Без /Посилання/
1 DEAT Y
0 FAM
1 MARR
2 DATE 1900
0 TRLR
""")
    assert (rep.persons, rep.families) == (1, 1)
    assert _read(space, 1).names


def test_tax_lists_and_directories_are_events_not_identifiers(space: Path) -> None:
    """Податковий список і телефонна книга — свідчення проживання, не номер
    документа: «tax»/«phone» самі по собі ще не ідентифікатор."""
    rep = _seed(space, _HEAD + """0 @I1@ INDI
1 NAME Іван /Тестовий/
1 DEAT Y
1 EVEN
2 TYPE Tax List
2 DATE 1820
2 PLAC Село
1 FACT
2 TYPE Phone Directory
2 DATE 1950
1 FACT 12-345
2 TYPE Tax ID
0 TRLR
""")
    ivan = _read(space, 1)
    assert _one(ivan, "other", "Tax List").date is not None
    _one(ivan, "other", "Phone Directory")
    assert rep.sensitive_skipped == 1, "номер платника податків лишається чутливим"


def test_a_bare_line_break_in_an_event_note_does_not_abort_the_import(space: Path) -> None:
    """🔴 MyHeritage: голий перенос у `2 NOTE`. Латка ставила `2 CONC`, а під
    нотаткою другого рівня продовження — третього: ged4py падав на всьому файлі."""
    rep = _seed(space, _HEAD + """0 @I1@ INDI
1 NAME Іван /Тестовий/
1 DEAT Y
1 RESI
2 NOTE <div>рядок один
<b>рядок два</b></div>
2 DATE 1900
0 TRLR
""")
    resi = _one(_read(space, 1), "residence")
    assert resi.note == "рядок один\nрядок два", "з `CONC` рядки зливались в одне слово"
    assert resi.date is not None and rep.preprocess_fixes == 1


def test_a_residence_payload_is_an_address_in_the_note(space: Path) -> None:
    """🔴 `1 RESI вулиця Ринок, 5` — адреса. У `value` вона друкувалась би й у
    живого, бо сайт ховає лише `note`; тепер вона там, де й `ADDR` події."""
    _seed(space, _HEAD + """0 @I1@ INDI
1 NAME Жива /Тестова/
1 BIRT
2 DATE 1985
1 RESI вулиця Ринок, 5
2 DATE 2010
0 TRLR
""")
    resi = _one(_read(space, 1), "residence")
    assert resi.value is None and resi.note == "Адреса: вулиця Ринок, 5"


def test_a_tag_with_a_type_keeps_its_own_label(space: Path) -> None:
    """`ADOP` + `TYPE Legal` давало просто «Legal» — і в каноні не лишалось,
    що це було всиновлення, бо всі такі факти мають тип `other`. З #43
    усиновлення — свій тип `adoption`, а мітка `other` лишається іншим тегам."""
    _seed(space, _HEAD + """0 @I1@ INDI
1 NAME Іван /Тестовий/
1 DEAT Y
1 ADOP
2 TYPE Legal
2 DATE 1890
1 _ABC щось
2 TYPE Дивне
0 TRLR
""")
    ivan = _read(space, 1)
    assert _one(ivan, "adoption").value == "Legal"
    assert _one(ivan, "other", "_ABC").value == "_ABC (Дивне): щось"


def test_death_cause_record_lends_its_date_and_place_to_the_death(space: Path) -> None:
    rep = _seed(space, _HEAD + """0 @I1@ INDI
1 NAME Іван /Тестовий/
1 DEAT Y
1 _DCAUSE тиф
2 DATE 1900
2 PLAC Київ
0 TRLR
""")
    death = _one(_read(space, 1), "death")
    assert death.value == "тиф" and death.date is not None and death.place_id is not None
    assert rep.subtags_skipped == {}


def test_a_void_first_famc_does_not_hide_the_real_parents(space: Path) -> None:
    """`FAMC @VOID@` першим: батьківською родиною ставало «нічого», а справжня
    друга FAMC ішла у звіт як «друга батьківська родина»."""
    rep = _seed(space, """0 HEAD
1 GEDC
2 VERS 7.0
0 @I1@ INDI
1 NAME Син /Тестовий/
1 DEAT Y
1 FAMC @VOID@
1 FAMC @F1@
0 @F1@ FAM
1 CHIL @I1@
1 NAME Не поле родини
0 TRLR
""")
    assert _read(space, 1).parent_family == family_id(1)
    assert rep.tags["FAMC"].card == 1
    assert rep.tags["NAME"].card == 1 and sum(rep.tags["NAME"].skipped.values()) == 1


def test_gedcom7_is_recognised_by_gedc_not_by_the_program_version() -> None:
    """`HEAD.SOUR.VERS 7.x` — версія програми (Legacy 7, RootsMagic 7), а не
    GEDCOM 7: такий 5.5.1 без CHAR не можна читати як UTF-8."""
    legacy = b"0 HEAD\n1 SOUR Legacy\n2 VERS 7.5\n1 GEDC\n2 VERS 5.5.1\n0 TRLR\n"
    seven = b"0 HEAD\n1 SOUR X\n2 VERS 1.0\n1 GEDC\n2 VERS 7.0\n0 TRLR\n"
    assert G._gedcom7_encoding(legacy) is None
    assert G._gedcom7_encoding(seven) == "utf-8"
    assert G._gedcom7_encoding(seven.replace(b"\n", b"\r\n")) == "utf-8"


def test_trust_tree_confirms_events_only_with_a_date_or_a_place(space: Path) -> None:
    """Довідка `--trust-tree`: «факти з датою чи місцем — confirmed». Смерть
    лише з причиною — не дата й не місце; заняття — атрибут, як і було."""
    _seed(space, _HEAD + """0 @I1@ INDI
1 NAME Іван /Тестовий/
1 DEAT
2 CAUS тиф
1 OCCU коваль
0 TRLR
""", trust_tree=True)
    ivan = _read(space, 1)
    assert _one(ivan, "death").status == "hypothesis"
    assert _one(ivan, "occupation").status == "confirmed"



def test_the_text_of_a_death_survives_next_to_its_cause(space: Path) -> None:
    """`CAUS` стає значенням смерті, але власний текст `DEAT` — не причина: він
    лишається в нотатці факту, а не зникає."""
    _seed(space, _HEAD + """0 @I1@ INDI
1 NAME Іван /Тестовий/
1 DEAT Died at home
2 CAUS pneumonia
0 TRLR
""")
    death = _one(_read(space, 1), "death")
    assert death.value == "pneumonia" and "Died at home" in death.note


def test_a_trace_after_death_ends_privacy_as_a_death_does(space: Path) -> None:
    """Поховання, кремація, заповіт без запису смерті: `canon check` і відкритий
    сайт (`AFTER_DEATH`) уже вважають особу померлою — імпорт теж, а не ховає її
    як живу."""
    _seed(space, _HEAD + """0 @I1@ INDI
1 NAME Похований /Тестовий/
1 BURI
2 DATE 1900
0 @I2@ INDI
1 NAME Спалений /Тестовий/
1 CREM
2 DATE 1900
0 @I3@ INDI
1 NAME Спадкодавець /Тестовий/
1 PROB
2 DATE 1900
0 TRLR
""")
    assert [_read(space, i).private for i in (1, 2, 3)] == [False, False, False]


def test_myheritage_bare_and_blank_lines_in_texts_do_not_abort_the_import(space: Path) -> None:
    """🔴 MyHeritage: голі й порожні рядки в `TEXT` цитати і `\\r\\r\\n` у нотатці.
    Латка знала лише NOTE, минала порожні рядки й різала лише по `\\n`, а ged4py
    вважає кінцем рядка й `\\r`: файл не читався зовсім."""
    rep = _seed(space, _HEAD + "0 @I1@ INDI\n1 NAME Іван /Тестовий/\n1 DEAT Y\n"
                "1 BIRT\n2 DATE 1850\n2 SOUR @S1@\n3 DATA\n4 TEXT Birth: 1850\n"
                "Death: Russia\n\n\tBerlin\n"
                "1 NOTE перший абзац\r\r\nдругий абзац\n"
                "0 @S1@ SOUR\n1 TITL Дерево\n0 TRLR\n")
    ivan = _read(space, 1)
    assert rep.persons == 1 and _one(ivan, "birth").date is not None
    assert "перший абзац\n\nдругий абзац" in ivan.notes


def test_ancestry_dates_are_dates_not_text(space: Path) -> None:
    """Ancestry пише «Abt. 1850», «Bef. 12 Mar 1850», «12 April 1870»: розбирач
    GEDCOM їх не брав, і дата лягала текстом у нотатку. «28 June 1901» він брав,
    але від дати лишався рік."""
    rep = _seed(space, _HEAD + """0 @I1@ INDI
1 NAME Іван /Тестовий/
1 BIRT
2 DATE Abt. 1850
1 BAPM
2 DATE Bef. 12 Mar 1850
1 RESI
2 DATE 12 April 1870
1 OCCU коваль
2 DATE Bet. 1880 and 1890
1 EMIG
2 DATE After 1891
1 DEAT
2 DATE 28 June 1901
1 BURI
2 DATE весна 1901
0 TRLR
""")
    got = {f.type: f.date and (f.date.value, f.date.qualifier) for f in _read(space, 1).facts}
    assert got == {"birth": ("1850", "about"), "baptism": ("1850-03-12", "before"),
                   "residence": ("1870-04-12", "exact"), "occupation": ("1880", "between"),
                   "emigration": ("1891", "after"), "death": ("1901-06-28", "exact"),
                   "burial": None}
    assert rep.dates_as_text == 1, "«весна 1901» — справді текст"


def test_ancestry_tags_are_named_in_the_card_body(space: Path) -> None:
    """`_MTTAG @T1@` — посилання на мітку дерева Ancestry («Direct Ancestor»):
    факт `other` зі значенням «@T1@» нічого не казав, а назва лежить у записі."""
    rep = _seed(space, _HEAD + """0 @T1@ _MTTAG
1 NAME Direct Ancestor
0 @T2@ _MTTAG
1 NAME Never Married \n0 @I1@ INDI
1 NAME Іван /Тестовий/
1 DEAT Y
1 _MTTAG @T1@
1 _MTTAG @T2@
1 _MTTAG @T9@
0 TRLR
""")
    ivan = _read(space, 1)
    assert "Мітки Ancestry: Direct Ancestor, Never Married" in ivan.notes
    assert not [f for f in ivan.facts if "@T" in (f.value or "")]
    assert rep.tags["_MTTAG"].card == 2 and sum(rep.tags["_MTTAG"].skipped.values()) == 1
    assert "_MTTAG" not in rep.records_skipped


def test_a_web_link_keeps_its_title_and_address(space: Path) -> None:
    """Ancestry `_WLNK`: назва — у `TITL`, адреса — у `NOTE`. Назва йшла у звіт
    пропуском, а значенням факту був сам тег."""
    rep = _seed(space, _HEAD + """0 @I1@ INDI
1 NAME Іван /Тестовий/
1 DEAT Y
1 _WLNK
2 TITL Метрики парафії 1850-1873
2 NOTE https://example.org/m/1
0 TRLR
""")
    link = _one(_read(space, 1), "other", "Метрики")
    assert (link.value, link.note) == ("Web link: Метрики парафії 1850-1873",
                                       "https://example.org/m/1")
    assert not rep.tags["_WLNK"].unknown and "TITL" not in rep.subtags_skipped


def test_a_birth_after_or_between_years_does_not_prove_death(space: Path) -> None:
    """«Народився після 1900» живого не виключає, а «між 1900 і 1990» межа —
    верхня. Дати Ancestry («Aft. 1900») досі лягали текстом і лишали особу
    живою; розібрані, вони не мусять відкрити її сайтові."""
    _seed(space, _HEAD + """0 @I1@ INDI
1 NAME Після /Тестовий/
1 BIRT
2 DATE Aft. 1900
0 @I2@ INDI
1 NAME Між /Тестовий/
1 BIRT
2 DATE Bet. 1900 and 1990
0 @I3@ INDI
1 NAME Близько /Тестовий/
1 BIRT
2 DATE Abt. 1850
0 TRLR
""")
    assert [_read(space, i).private for i in (1, 2, 3)] == [True, True, False]


def test_a_month_the_parser_does_not_know_is_not_dropped(space: Path) -> None:
    """ged4py бере будь-яке слово за місяць: від «12 Juni 1900» лишався рік, і
    ніщо про це не казало. Німецькі місяці MyHeritage («5 März 1861») — місяці;
    незнайоме слово — текст у нотатці. `FROM`/`TO` без пари — теж дата."""
    rep = _seed(space, _HEAD + """0 @I1@ INDI
1 NAME Іван /Тестовий/
1 BIRT
2 DATE 12 Juni 1900
1 BAPM
2 DATE 5 März 1901
1 DEAT
2 DATE 12 Foo 1950
1 OCCU коваль
2 DATE FROM 1919
1 RESI
2 DATE TO 1930
0 TRLR
""")
    ivan = _read(space, 1)
    got = {f.type: f.date and (f.date.value, f.date.qualifier) for f in ivan.facts}
    assert got == {"birth": ("1900-06-12", "exact"), "baptism": ("1901-03-05", "exact"),
                   "death": None, "occupation": ("1919", "after"),
                   "residence": ("1930", "before")}
    assert "12 FOO 1950" in _one(ivan, "death").note.upper() and rep.dates_as_text == 1
