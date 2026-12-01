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
