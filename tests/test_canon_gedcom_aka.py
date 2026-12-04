"""🪪 Інше ім'я з дерева (#43, R15): Ancestry пише його `FACT` з `TYPE AKA`, FTM —
`_AKA`. Воно стає варіантом у `names`, а не фактом «Fact (AKA)»."""
from __future__ import annotations

from pathlib import Path

import pytest

from nyshporka.core import workspace as W
from nyshporka.ids import person_id
from nyshporka.storage.files import read_person

GED = """0 HEAD
1 GEDC
2 VERS 5.5.1
1 CHAR UTF-8
0 @I1@ INDI
1 NAME Іван /Коваль/
1 SEX M
1 DEAT Y
1 FACT Иван Ковалев
2 TYPE AKA
1 _AKA John /Koval/
1 FACT Коваль-старший
2 TYPE Прізвисько
0 TRLR
"""


def test_aka_becomes_a_name_variant(tmp_path: Path) -> None:
    pytest.importorskip("ged4py")
    from nyshporka.canon import gedcom as G

    (tmp_path / W.MARKER).write_text('[workspace]\nschema = 1\nname = "t"\n', encoding="utf-8")
    W.use(W.Workspace(root=tmp_path, name="t", origin="test"))
    path = tmp_path / "tree.ged"
    path.write_text(GED, encoding="utf-8")
    rep = G.import_file(tmp_path, path, G.Options())
    ivan = read_person(tmp_path / "data" / "canonical" / "persons" / f"{person_id(1)}.md")
    assert [(n.form, n.lang, n.primary) for n in ivan.names] == [
        ("Іван Коваль", "uk", True), ("Иван Ковалев", "ru", False), ("John Koval", "en", False)]
    assert [f.value for f in ivan.facts if f.type == "other"] == ["Прізвисько: Коваль-старший"],         "інший FACT лишається фактом"
    assert rep.tags["FACT"].card == 1 and rep.tags["_AKA"].card == 1
