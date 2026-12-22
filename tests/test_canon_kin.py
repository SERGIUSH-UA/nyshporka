"""👪 Нерідні батьки (#43): мачуха, вітчим, опікуни, прийомні, усиновлювачі.

Тип зв'язку — у `Family.child_relations`, інші батьківські родини — у
`Person.other_parent_families`; читає їх лише `models.kin`. Родовідна лінія
(покоління, предки) за замовчуванням іде лише рідними. ID вигадані."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from nyshporka.canon import check as C
from nyshporka.core import workspace as W
from nyshporka.ids import family_id, person_id
from nyshporka.models import ChildRelation, Family, NameVariant, Person
from nyshporka.models import kin as K
from nyshporka.site import config as CFG
from nyshporka.site import public as PUB
from nyshporka.storage.files import read_family, read_person, write_entity
from nyshporka.storage.tree_graph import build_tree_graph

#: I4 — син: рідна родина F1 (у файлі другою), батько з мачухою F2 (першою),
#: опікуни F3. Мачуха I3 молодша за пасинка — рідній матері це була б помилка.
#: I7 — усиновлений опікунами (PEDI + подія ADOP), рідної родини не знаємо.
GED = """0 HEAD
1 SOUR Ancestry.com Family Trees
1 GEDC
2 VERS 5.5.1
1 CHAR UTF-8
0 @I1@ INDI
1 NAME Петро /Коваль/
1 SEX M
1 BIRT
2 DATE 1795
1 DEAT
2 DATE 1860
1 FAMS @F1@
1 FAMS @F2@
0 @I2@ INDI
1 NAME Ганна /Коваль/
1 SEX F
1 BIRT
2 DATE 1798
1 DEAT
2 DATE 1830
1 FAMS @F1@
0 @I3@ INDI
1 NAME Марія /Коваль/
1 SEX F
1 BIRT
2 DATE 1825
1 DEAT
2 DATE 1890
1 FAMS @F2@
0 @I4@ INDI
1 NAME Іван /Коваль/
1 SEX M
1 BIRT
2 DATE 1820
1 DEAT
2 DATE 1880
1 FAMC @F2@
1 FAMC @F1@
1 FAMC @F3@
0 @I5@ INDI
1 NAME Остап /Опікун/
1 SEX M
1 DEAT Y
1 FAMS @F3@
0 @I6@ INDI
1 NAME Олена /Опікун/
1 SEX F
1 DEAT Y
1 FAMS @F3@
0 @I7@ INDI
1 NAME Степан /Опікун/
1 SEX M
1 BIRT
2 DATE 1850
1 DEAT
2 DATE 1900
1 FAMC @F3@
2 PEDI adopted
1 ADOP
2 DATE 1855
2 FAMC @F3@
3 ADOP BOTH
0 @F1@ FAM
1 HUSB @I1@
1 WIFE @I2@
1 CHIL @I4@
0 @F2@ FAM
1 HUSB @I1@
1 WIFE @I3@
1 MARR
2 DATE 1845
1 CHIL @I4@
2 _FREL Natural
2 _MREL Step
0 @F3@ FAM
1 HUSB @I5@
1 WIFE @I6@
1 CHIL @I4@
2 _FREL Guardian
2 _MREL Guardian
1 CHIL @I7@
0 TRLR
"""


@pytest.fixture
def gspace(tmp_path: Path) -> Path:
    pytest.importorskip("ged4py")
    (tmp_path / W.MARKER).write_text('[workspace]\nschema = 1\nname = "t"\n', encoding="utf-8")
    W.use(W.Workspace(root=tmp_path, name="t", origin="test"))
    return tmp_path


def _import(root: Path, text: str = GED):  # type: ignore[no-untyped-def]
    from nyshporka.canon import gedcom as G

    path = root / "incoming" / "tree.ged"
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return G.import_file(root, path, G.Options())


def _person(root: Path, n: int) -> Person:
    return read_person(root / "data" / "canonical" / "persons" / f"{person_id(n)}.md")


def _family(root: Path, n: int) -> Family:
    return read_family(root / "data" / "canonical" / "families" / f"{family_id(n)}.md")


def test_import_keeps_every_parent_family_with_the_birth_one_as_primary(gspace: Path) -> None:
    rep = _import(gspace)
    son = _person(gspace, 4)
    assert son.parent_family == family_id(1), "рідна основною, хоч у файлі вона друга"
    assert son.other_parent_families == [family_id(2), family_id(3)]
    assert _family(gspace, 2).child_relations == {
        person_id(4): ChildRelation(father="birth", mother="step")}
    assert _family(gspace, 3).child_relations == {
        person_id(4): ChildRelation(father="guardian", mother="guardian"),
        person_id(7): ChildRelation(father="adopted", mother="adopted")}
    assert _family(gspace, 1).child_relations == {}
    assert rep.child_relations == {"мати: step": 1, "батько: guardian": 1, "мати: guardian": 1,
                                   "батько: adopted": 1, "мати: adopted": 1}
    assert rep.other_parent_families == 1
    assert rep.nonbirth_primary == 1, "усиновлений без рідної родини"
    assert "FAMC" not in rep.tags or not rep.tags["FAMC"].skipped


def test_adop_becomes_an_adoption_fact(gspace: Path) -> None:
    _import(gspace)
    adopted = _person(gspace, 7)
    assert [f.type for f in adopted.facts if f.type == "adoption"] == ["adoption"]
    assert adopted.parent_family == family_id(3) and adopted.other_parent_families == []


def test_adop_by_one_spouse_marks_only_that_side(gspace: Path) -> None:
    text = GED.replace("2 PEDI adopted\n", "").replace("3 ADOP BOTH", "3 ADOP HUSB")
    _import(gspace, text)
    assert _family(gspace, 3).child_relations[person_id(7)] == ChildRelation(
        father="adopted", mother="birth")


def test_a_second_family_without_a_type_is_unknown_not_birth(gspace: Path) -> None:
    text = GED.replace("2 _FREL Guardian\n2 _MREL Guardian\n", "")
    _import(gspace, text)
    assert _family(gspace, 3).child_relations[person_id(4)] == K.UNKNOWN


def test_pedi_and_frel_disagree_the_split_one_wins(gspace: Path) -> None:
    text = GED.replace("1 FAMC @F3@\n0 @I5@", "1 FAMC @F3@\n2 PEDI foster\n0 @I5@")
    rep = _import(gspace, text)
    assert rep.relation_conflicts == 1
    assert _family(gspace, 3).child_relations[person_id(4)].father == "guardian"


def test_gedcom7_pedi_other_with_a_phrase(gspace: Path) -> None:
    text = GED.replace("2 VERS 5.5.1\n1 CHAR UTF-8", "2 VERS 7.0").replace(
        "2 PEDI adopted\n", "2 PEDI OTHER\n3 PHRASE Step\n").replace("1 ADOP\n2 DATE 1855\n"
                                                                     "2 FAMC @F3@\n3 ADOP BOTH\n",
                                                                     "")
    _import(gspace, text)
    assert _family(gspace, 3).child_relations[person_id(7)] == ChildRelation(
        father="step", mother="step")


def test_the_imported_canon_checks_clean_of_one_sided_and_stepmother_age(gspace: Path) -> None:
    _import(gspace)
    report = C.check(gspace)
    assert report.ok, [i.text for i in report.issues if i.severity == "ERROR"]
    codes = [(i.code, i.where) for i in report.issues]
    assert not [c for c in codes if c[0] == "one_sided"]
    assert not [i for i in report.issues if i.code == "chronology" and person_id(3) in i.text
                and person_id(4) in i.text], "мачуху не міряють віком рідної матері"
    assert ("kin_primary", person_id(7)) in codes
    assert ("kin_fact", person_id(4)) in codes, "опіка без факту — довідка"
    assert ("kin_fact", person_id(7)) not in codes, "усиновлення з фактом — тихо"


#: Знеособлені зразки справжніх експортів: теги й їхній порядок — як у файлах
#: Ancestry і MyHeritage, імена, дати, місця й ID вигадані. MyHeritage — з BOM і
#: CRLF, як сам експорт (`.gitattributes`: `-text`).
SAMPLES = Path(__file__).parent / "fixtures" / "gedcom"


def _import_sample(root: Path, name: str):  # type: ignore[no-untyped-def]
    from nyshporka.canon import gedcom as G

    return G.import_file(root, SAMPLES / name, G.Options())


def test_ancestry_sample_writes_only_the_nonbirth_side_under_chil(gspace: Path) -> None:
    # Ancestry пише `_FREL`/`_MREL` малими, лише під `FAM.CHIL` і лише нерідний
    # бік: `_MREL step` без `_FREL`. Родина батька з мачухою у FAMC перша.
    rep = _import_sample(gspace, "ancestry-step-guardian.ged")
    ward = _person(gspace, 3)
    assert (ward.parent_family, ward.other_parent_families) == (family_id(1), [family_id(2)])
    assert _family(gspace, 2).child_relations == {
        person_id(3): ChildRelation(father="guardian", mother="guardian")}
    son = _person(gspace, 10)
    assert (son.parent_family, son.other_parent_families) == (family_id(4), [family_id(5)])
    assert _family(gspace, 5).child_relations == {
        person_id(10): ChildRelation(father="birth", mother="step")}, "без `_FREL` батько рідний"
    assert rep.child_relations == {"батько: guardian": 1, "мати: guardian": 1, "мати: step": 1}
    assert not rep.relation_values_unknown and not rep.nonbirth_primary
    report = C.check(gspace)
    assert report.ok, [i.text for i in report.issues if i.severity == "ERROR"]
    assert "one_sided" not in {i.code for i in report.issues}


def test_myheritage_sample_keeps_the_birth_family_primary(gspace: Path) -> None:
    _import_sample(gspace, "myheritage-adopted.ged")
    adoptee = _person(gspace, 1)
    assert (adoptee.parent_family, adoptee.other_parent_families) == (
        family_id(1), [family_id(3)])


def test_myheritage_sample_keeps_adoption_from_pedi_without_chil(gspace: Path) -> None:
    _import_sample(gspace, "myheritage-adopted.ged")
    adoptive = _family(gspace, 3)
    assert person_id(1) in adoptive.children
    assert adoptive.child_relations == {
        person_id(1): ChildRelation(father="adopted", mother="adopted")}
    assert "one_sided" not in {i.code for i in C.check(gspace).issues}


def _p(pid: str, sex: str = "M", pf: str | None = None, other: list[str] | None = None,
       born: int | None = None) -> Person:
    from nyshporka.models import Fact, GedDate

    facts = [Fact(type="birth", date=GedDate(value=str(born), precision="year"))] if born else []
    return Person(id=pid, names=[NameVariant(form=f"Тест {pid}", primary=True)], sex=sex,
                  parent_family=pf, other_parent_families=other or [], facts=facts)


def _write(root: Path, persons: list[Person], fams: list[Family]) -> None:
    (root / W.MARKER).write_text('[workspace]\nschema = 1\nname = "t"\n', encoding="utf-8")
    for p in persons:
        write_entity(root / "data" / "canonical" / "persons" / f"{p.id}.md", p)
    for f in fams:
        write_entity(root / "data" / "canonical" / "families" / f"{f.id}.md", f)


def _codes(root: Path) -> list[tuple[str, str, str]]:
    W.use(W.Workspace(root=root, name="t", origin="test"))
    return [(i.severity, i.code, i.where) for i in C.check(root).issues]


def test_check_errors_on_contradictions(tmp_path: Path) -> None:
    child = _p("I9003", pf="F9001", other=["F9001"])
    fam = Family(id="F9001", husband="I9001", children=["I9003"],
                 child_relations={"I9009": ChildRelation(mother="step")})
    _write(tmp_path, [_p("I9001"), child], [fam])
    codes = _codes(tmp_path)
    assert ("ERROR", "kin_conflict", "I9003") in codes, "і рідна, і нерідна"
    assert ("ERROR", "kin_conflict", "F9001") in codes, "тип для дитини, якої немає"


def test_check_warns_on_doubtful_shapes(tmp_path: Path) -> None:
    orphan = _p("I9004", other=["F9002"])
    stepson = _p("I9005", pf="F9003", other=["F9002"])
    lonely = Family(id="F9002", husband="I9001", children=["I9004", "I9005"],
                    child_relations={"I9005": ChildRelation(father="step")})
    birth = Family(id="F9003", children=["I9005"])
    husband = _p("I9001").model_copy(update={"spouse_families": ["F9002"]})
    _write(tmp_path, [husband, orphan, stepson], [lonely, birth])
    codes = _codes(tmp_path)
    assert ("WARN", "kin_no_primary", "I9004") in codes
    assert ("WARN", "kin_unknown", "F9002") in codes, "друга родина без типу"
    assert ("WARN", "kin_step", "F9002") in codes, "вітчим без рідної матері поруч"
    assert not [c for c in codes if c[1] == "one_sided"]


def _family_tree() -> tuple[list[Person], list[Family]]:
    persons = [_p("I9001", born=1790), _p("I9002", "F", born=1795), _p("I9003", "F", born=1800),
               _p("I9004", pf="F9001", other=["F9002"], born=1820), _p("I9005", born=1845,
                                                                       pf="F9003")]
    fams = [Family(id="F9001", husband="I9001", wife="I9002", children=["I9004"]),
            Family(id="F9002", husband="I9001", wife="I9003", children=["I9004"],
                   child_relations={"I9004": ChildRelation(mother="step")}),
            Family(id="F9003", husband="I9004", children=["I9005"])]
    return persons, fams


def test_lineage_goes_through_birth_parents_only_by_default() -> None:
    persons, fams = _family_tree()
    tree = build_tree_graph(persons, fams)
    n = {x["id"]: x for x in tree["nodes"]}
    assert n["I9004"]["ancestor_count"] == 2, "батько й рідна мати, без мачухи"
    assert n["I9005"]["ancestor_count"] == 3
    assert n["I9003"]["descendant_count"] == 0
    assert n["I9002"]["descendant_count"] == 2
    assert n["I9004"]["generation"] == 1
    assert sorted(n["I9004"]["parent_ids"]) == ["I9001", "I9002", "I9003"], "показ — усі"
    assert n["I9004"]["parent_family_id"] == "F9001"
    assert n["I9004"]["other_parent_family_ids"] == ["F9002"]
    assert "other_parent_family_ids" not in n["I9005"]
    rels = {(x["source"], x["target"], x["family_id"]): x.get("relation")
            for x in tree["links"] if x["type"] == "parent"}
    assert rels[("I9003", "I9004", "F9002")] == "step"
    assert rels[("I9001", "I9004", "F9002")] is None


def test_lineage_setting_widens_the_line() -> None:
    persons, fams = _family_tree()
    n = {x["id"]: x for x in build_tree_graph(persons, fams, frozenset({"birth", "step"}))["nodes"]}
    assert n["I9004"]["ancestor_count"] == 3


def test_lifespan_is_not_inferred_through_a_step_parent() -> None:
    from nyshporka.storage.reindex import _build_family_graph_index

    persons, fams = _family_tree()
    parents, children, _ = _build_family_graph_index(fams, persons)
    assert parents["I9004"] == {"I9001", "I9002"}
    assert "I9003" not in children


def test_a_living_step_parent_hides_the_undated_stepchild_and_back() -> None:
    cfg = CFG.SiteConfig()
    step = _p("I9011", born=1990)
    child = _p("I9012", pf="F9011", other=["F9012"])
    fams = [Family(id="F9011", children=["I9012"]),
            Family(id="F9012", husband="I9011", children=["I9012"],
                   child_relations={"I9012": ChildRelation(father="step")})]
    # Оцінка життя 1830 сама показала б дитину: ховає її лише живий вітчим.
    estimate = {"I9012": 1830}
    assert "I9012" not in PUB.hidden_ids([child], cfg, estimate, fams[:1])
    assert "I9012" in PUB.hidden_ids([step, child], cfg, estimate, fams)
    young = _p("I9022", born=1995, pf="F9021", other=["F9022"])
    stepfather = _p("I9021")
    fams2 = [Family(id="F9021", children=["I9022"]),
             Family(id="F9022", husband="I9021", children=["I9022"],
                    child_relations={"I9022": ChildRelation(father="step")})]
    assert "I9021" in PUB.hidden_ids([young, stepfather], cfg, None, fams2)


def test_lineage_in_site_config_is_read_by_the_index(gspace: Path) -> None:
    from nyshporka.storage.reindex import reindex

    _import(gspace)
    reindex(gspace)
    tree = gspace / "data" / "derived" / "tree.json"

    def count() -> int:
        nodes = json.loads(tree.read_text(encoding="utf-8"))["nodes"]
        return next(n["ancestor_count"] for n in nodes if n["id"] == person_id(4))

    assert count() == 2
    (gspace / "data" / "site").mkdir(parents=True, exist_ok=True)
    (gspace / CFG.CONFIG).write_text("lineage: [birth, step, guardian]\n", encoding="utf-8")
    reindex(gspace)
    assert count() == 5
    (gspace / CFG.CONFIG).write_text("lineage: [step]\n", encoding="utf-8")
    with pytest.raises(CFG.ConfigError, match="lineage"):
        CFG.load(gspace)


def test_the_site_labels_step_parents_and_stepchildren(gspace: Path) -> None:
    from nyshporka.site import build as B

    _import(gspace)
    docs = B.build(gspace, public=False, html=False).out / "docs" / "persons"
    son = (docs / f"{person_id(4)}.md").read_text(encoding="utf-8")
    assert "мачуха" in son and "опікун" in son and "опікунка" in son
    assert "Марія Коваль" in son, "мачуха — серед батьків"
    stepmother = (docs / f"{person_id(3)}.md").read_text(encoding="utf-8")
    assert "пасинок" in stepmother
    father = (docs / f"{person_id(1)}.md").read_text(encoding="utf-8")
    assert "пасинок" not in father, "рідному батькові син — не пасинок"


@pytest.mark.parametrize("kind", ["adoption", "guardianship"])
def test_a_childhood_event_does_not_age_an_undated_child_onto_the_public_site(kind: str) -> None:
    """Усиновлення 1930 року — дитина 1920-х: відступ «доросла роль» (−15) показав
    би її як народжену до 1915-го. Факт іншого типу того ж року — показує."""
    from nyshporka.models import Fact, GedDate

    cfg = CFG.SiteConfig()
    when = GedDate(value="1930", precision="year")
    child = _p("I9031").model_copy(update={"facts": [Fact(type=kind, date=when)]})
    adult = _p("I9032").model_copy(update={"facts": [Fact(type="occupation", date=when)]})
    hidden = PUB.hidden_ids([child, adult], cfg, None, [])
    assert "I9031" in hidden and "I9032" not in hidden


def test_a_childhood_event_does_not_feed_the_adult_lifespan_estimate() -> None:
    from nyshporka.models import Fact, GedDate
    from nyshporka.storage.reindex import _compute_own_lived

    p = _p("I9033").model_copy(update={"facts": [
        Fact(type="adoption", date=GedDate(value="1930", precision="year"))]})
    assert _compute_own_lived(p)["from"] != 1910


# ── брати й сестри: рідні, єдинокровні, зведені (R17) ────────────────────────


def _two_marriages() -> tuple[list[Person], list[Family]]:
    """I9001 має сина I9004 від I9002 (F9001) і доньку I9006 від I9003 (F9002), де I9004
    — пасинок. I9007 — донька I9003 від I9008 (F9004), у F9002 — падчерка I9001.
    I9009 — усиновлена у F9001. I9010 — син I9001 без записаної матері (F9005)."""
    persons = [
        _p("I9001", born=1790), _p("I9002", "F", born=1795), _p("I9003", "F", born=1800),
        _p("I9004", pf="F9001", other=["F9002"], born=1820),
        _p("I9005", "F", pf="F9001", born=1822),
        _p("I9006", "F", pf="F9002", born=1830),
        _p("I9007", "F", pf="F9004", other=["F9002"], born=1825),
        _p("I9008", born=1798), _p("I9009", "F", pf="F9001", born=1826),
        _p("I9010", pf="F9005", born=1812)]
    fams = [
        Family(id="F9001", husband="I9001", wife="I9002", children=["I9004", "I9005", "I9009"],
               child_relations={"I9009": ChildRelation(father="adopted", mother="adopted")}),
        Family(id="F9002", husband="I9001", wife="I9003", children=["I9004", "I9006", "I9007"],
               child_relations={"I9004": ChildRelation(mother="step"),
                                "I9007": ChildRelation(father="step")}),
        Family(id="F9004", husband="I9008", wife="I9003", children=["I9007"]),
        Family(id="F9005", husband="I9001", children=["I9010"])]
    return persons, fams


def test_siblings_are_told_apart_by_the_birth_parents_they_share() -> None:
    ix = K.SiblingIndex(*_two_marriages())

    def kinds(pid: str) -> dict[str, str]:
        return {s.id: s.kind for s in ix.of(pid)}

    assert kinds("I9004") == {
        "I9005": "full", "I9009": "other", "I9006": "half_father", "I9007": "step",
        # Матері I9010 не записано: рідний він чи єдинокровний, канон не знає.
        "I9010": "father"}
    assert kinds("I9006") == {"I9004": "half_father", "I9005": "half_father",
                              "I9007": "half_mother", "I9010": "father"}
    for pid in ("I9004", "I9005", "I9006", "I9007", "I9009", "I9010"):
        for sid, kind in kinds(pid).items():
            assert kinds(sid).get(pid) == kind, f"{pid} ↔ {sid}: споріднення взаємне"


def test_an_old_canon_keeps_its_siblings_and_its_tree() -> None:
    """Без нових полів і без другого шлюбу вузол дерева не дістає нічого нового."""
    persons = [_p("I9001"), _p("I9002", "F"), _p("I9003", pf="F9001"), _p("I9004", pf="F9001")]
    fams = [Family(id="F9001", husband="I9001", children=["I9003", "I9004"])]
    assert [s.kind for s in K.SiblingIndex(persons, fams).of("I9003")] == ["full"]
    assert all("sibling_rel" not in n for n in build_tree_graph(persons, fams)["nodes"])


def test_the_index_keeps_the_relation_of_every_parent_family(gspace: Path) -> None:
    import sqlite3

    from nyshporka.storage.reindex import reindex

    _import(gspace)
    reindex(gspace)
    con = sqlite3.connect(next((gspace / "data" / "derived").glob("*.sqlite")))
    try:
        rows = {(f, p): (a, b) for f, p, a, b in con.execute(
            "SELECT family_id, person_id, father_rel, mother_rel FROM family_children")}
    finally:
        con.close()
    assert rows == {
        (family_id(1), person_id(4)): ("birth", "birth"),
        (family_id(2), person_id(4)): ("birth", "step"),
        (family_id(3), person_id(4)): ("guardian", "guardian"),
        (family_id(3), person_id(7)): ("adopted", "adopted")}


def test_the_site_labels_half_and_step_siblings(tmp_path: Path) -> None:
    from nyshporka.site import build as B

    _write(tmp_path, *_two_marriages())
    W.use(W.Workspace(root=tmp_path, name="t", origin="test"))
    docs = B.build(tmp_path, public=False, html=False).out / "docs"
    son = (docs / "persons" / "I9004.md").read_text(encoding="utf-8")
    assert "єдинокровна сестра" in son and "зведена сестра" in son and "спільний батько" in son
    daughter = (docs / "persons" / "I9006.md").read_text(encoding="utf-8")
    assert "єдинокровний брат" in daughter and "єдиноутробна сестра" in daughter
    tree = json.loads((docs / "assets" / "tree.json").read_text(encoding="utf-8"))
    node = next(n for n in tree["nodes"] if n["id"] == "I9004")
    assert node["sibling_rel"]["I9006"] == "half_father" and "I9005" not in node["sibling_rel"]


def test_the_public_tree_does_not_say_who_of_the_hidden_is_adopted() -> None:
    from nyshporka.site import render as R

    persons, fams = _two_marriages()
    persons = [p.model_copy(update={"private": True}) if p.id == "I9009" else p for p in persons]
    raw = build_tree_graph(persons, fams)
    out = R._redact_tree_graph(raw, {"I9009"}, public=True)
    assert not [x for x in out["links"] if x["target"] == "I9009" and "relation" in x]
    nodes = {n["id"]: n for n in out["nodes"]}
    assert "sibling_rel" not in nodes["I9009"]
    assert "I9009" not in nodes["I9004"]["sibling_rel"]
    assert nodes["I9004"]["sibling_rel"]["I9006"] == "half_father", "видимих не чіпає"
    assert [x for x in out["links"] if x.get("relation") == "step"]


def test_the_public_page_of_a_parent_does_not_call_a_hidden_child_adopted() -> None:
    from nyshporka.site import render as R

    persons, fams = _two_marriages()
    by_id, fam_by_id = {p.id: p for p in persons}, {f.id: f for f in fams}
    card = R._card_factory(by_id, {"I9009"})
    father = by_id["I9001"].model_copy(update={"spouse_families": ["F9001", "F9002"]})
    kin = R._kin(father, fam_by_id, card, by_id, K.SiblingIndex(persons, fams))
    hidden = [c for f in kin["families"] for c in f["children"] if c["id"] is None]
    assert hidden and all("rel" not in c for c in hidden)
    sister = R._kin(by_id["I9005"], fam_by_id, card, by_id, K.SiblingIndex(persons, fams))
    assert all("rel" not in c for c in sister["siblings"] if c["id"] is None)


def test_a_possible_second_parent_family_is_checked_on_both_sides(tmp_path: Path) -> None:
    child = _p("I9003", pf="F9001").model_copy(
        update={"hypothetical_other_parent_families": ["F9002", "F9009"]})
    fams = [Family(id="F9001", husband="I9001", children=["I9003"]),
            Family(id="F9002", husband="I9002", hypothetical_children=["I9003"])]
    fathers = [_p(f"I900{n}").model_copy(update={"spouse_families": [f"F900{n}"]}) for n in (1, 2)]
    _write(tmp_path, [*fathers, child], fams)
    codes = _codes(tmp_path)
    assert ("ERROR", "missing_ref", "I9003") in codes, "родини F9009 немає"
    assert ("WARN", "kin_unknown", "F9002") in codes, "тип не записано"
    assert not [c for c in codes if c[1] == "one_sided"]
    assert K.relation(fams[1], "I9003", child) == K.UNKNOWN, "другої рідної родини не буває"
    assert "hypothetical_other_parent_families" not in (
        tmp_path / "data" / "canonical" / "persons" / "I9001.md").read_text(encoding="utf-8")


def test_sibling_labels_are_one_rule_on_the_page_and_in_the_tree() -> None:
    """Ключі підписів рахує і Python (сторінка), і JS (дерево): хай збігаються."""
    import shutil
    import subprocess

    from nyshporka.site import i18n as I18N
    from nyshporka.site.render import sibling_key

    node = shutil.which("node")
    if node is None:
        pytest.skip("node не встановлено")
    kinds = ["half_father", "half_mother", "father", "mother", "step", "other"]
    want = {f"{k}|{s}": sibling_key(k, s) for k in kinds for s in "MFU"}
    layout = (Path(__file__).resolve().parents[1]
              / "src/nyshporka/site/data/assets/js/tree/layout.js").as_uri()
    code = (f"import {{ siblingKey }} from {json.dumps(layout)};"
            f"const o = {{}}; for (const k of {json.dumps(kinds)}) for (const s of 'MFU')"
            f" o[`${{k}}|${{s}}`] = siblingKey(k, s); console.log(JSON.stringify(o));")
    run = subprocess.run([node, "--input-type=module", "-e", code],
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert json.loads(run.stdout) == want, run.stderr
    assert set(want.values()) <= set(I18N.S[I18N.DEFAULT])
