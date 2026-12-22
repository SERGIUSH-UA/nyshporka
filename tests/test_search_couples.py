"""💍 Канал подружжя: чоловік і дружина з канону в одному записі.

🔴 Заради чого: прізвище розірване переносом чи скалічене, у каналі імен рядок
губиться серед тисяч, а двоє подружжя поруч — це чотири слова одразу.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

PROFILE = """\
fallback: rid
profiles:
  rid:
    surname: {display: Коваленко, paradigm: noun_ko, stems: {uk: Коваленк, ru_prereform: Коваленк}}
  sikorski:
    surname: {display: Сікорський, paradigm: adj_skyi, stems: {uk: Сікор}}
"""
L, R = 600, 1100


def _page(*lines: tuple[str, int]) -> list[tuple[str, tuple[int, int, int, int]]]:
    return [(t, (L, y, R, y + 60)) for t, y in lines]


PAGES = {
    # Прізвище розірване, по батькові матері — на наступному рядку, теж розірване.
    "0001": _page(("Крестьянинъ Тимоѳей Митрофановъ Ка", 100), ("доленко и жена его Ѳекла Хари", 170),
                  ("тонова, оба православнаго", 240)),
    # Обоє названі, але в різних записах.
    "0002": _page(("Крестьянинъ Тимоѳей Митрофановъ", 100), ("Священникъ Стефанъ", 170),
                  ("Крестьянинъ Іоаннъ Петровъ", 1500), ("жена его Ѳекла Харитонова", 1570)),
    # «Митрофанъ» тут — ім'я наступної людини, а не по батькові.
    "0003": _page(("Тимоѳей Ивановъ Митрофанъ Ильинъ", 100), ("жена его Ѳекла Харитонова", 170)),
}


@pytest.fixture
def space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from nyshporka import htr_store as S
    from nyshporka.core import profile as P
    from nyshporka.core import workspace as WS
    from nyshporka.search import store as ST

    (tmp_path / "nyshporka.toml").write_text("[workspace]\nschema = 1\n", encoding="utf-8")
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "research_profile.yaml").write_text(PROFILE, encoding="utf-8")
    WS.reset()
    WS.use(WS.Workspace(root=tmp_path, name="тест", origin="test"))
    P.reset()
    d = tmp_path / "reports" / "htr" / "метрика"
    d.mkdir(parents=True)
    for stem, lines in PAGES.items():
        (d / f"{stem}.txt").write_text("\n".join(t for t, _b in lines) + "\n", encoding="utf-8")
        (d / f"{stem}.lines.json").write_text(json.dumps(
            {"size": [2000, 2600], "boxes": [list(b) for _t, b in lines]}), encoding="utf-8")
    (d / "_htr_meta.json").write_text(json.dumps(
        {"model": "pysar_cyr_v19.pt", "script": "cyrillic",
         "pages": {f"{s}.jpg": {"lines": len(x), "orient": 0} for s, x in PAGES.items()}}),
        encoding="utf-8")
    monkeypatch.setattr(S, "case_base", lambda: tmp_path)
    monkeypatch.setattr(S, "htr_root", lambda: tmp_path / "reports" / "htr")
    S._CACHE.clear()
    S._RUNS_CACHE = None
    list(ST.ensure_all(["метрика"]))
    persons, families = (tmp_path / "data" / "canonical" / x for x in ("persons", "families"))
    persons.mkdir(parents=True)
    families.mkdir()
    for pid, given, sur, sex in (("I9001", "Тимофій Митрофанович", "Коваленко", "M"),
                                 ("I9002", "Фекла Харитонівна", "Коваленко", "F"),
                                 ("I9003", "Іван", "Коваленко", "M")):
        (persons / f"{pid}.md").write_text(
            f"---\nid: {pid}\nnames:\n- form: {given} {sur}\n  lang: uk\n  primary: true\n"
            f"  given: {given}\n  surname: {sur}\nsex: {sex}\nprivate: false\nfacts: []\n---\n",
            encoding="utf-8")
    for fid, he in (("F9001", "I9001"), ("F9002", "I9003")):
        (families / f"{fid}.md").write_text(
            f"---\nid: {fid}\nhusband: {he}\nwife: I9002\nchildren: []\nfacts:\n- type: marriage\n"
            f"  date:\n    value: '1870'\n    precision: year\n    qualifier: exact\n"
            f"    range_end: null\n  value: шлюб\n  citations: []\n  status: hypothesis\n---\n",
            encoding="utf-8")
    yield tmp_path
    P.reset()
    WS.reset()


def test_couples_come_from_canon_families(space: Path) -> None:
    from nyshporka.core import profile as P
    from nyshporka.search import couples as C

    got = C.from_canon(P.resolve("rid"))
    # F9002: у чоловіка немає по батькові — пари з чотирьох слів не складається.
    assert [(c.family, c.since) for c in got] == [("F9001", 1870)]
    assert got[0].fits(1876, 1885) and not got[0].fits(1840, 1860) and got[0].fits(None, None)
    # 🔴 Канон — рід простору: чужому профілеві він пар не дає.
    assert C.from_canon(P.resolve("sikorski")) == []


def test_only_the_record_naming_both_is_a_hit(space: Path) -> None:
    from nyshporka import htr_store as S

    got = S.search("Коваленко", name="метрика", thresh=80, family="rid", anchors=True)["couple"]
    assert got["couples"] == 1 and got["pages"] == 3
    assert [h["page"] for h in got["hits"]] == ["0001.jpg"], got["hits"]
    hit = got["hits"][0]
    assert (hit["family"], hit["line_no"], hit["she_line_no"]) == ("F9001", 1, 2)


def test_find_puts_the_channel_into_the_ledger(space: Path) -> None:
    from nyshporka.search import textops as T

    got = T.find("Коваленко", "метрика")
    chan = {c["id"]: c for c in got["ledger"]["channels"]}["couple"]
    assert chan["ran"] and chan["hits"] == 1 and got["couple"]["hits"][0]["family"] == "F9001"


def test_modern_patronymics_reach_the_old_spelling() -> None:
    """🔴 «Матвіївна» в картці й «Матвѣева» в книзі мають спільну основу."""
    from nyshporka.records.names import expand_patronymic, norm_patronymic, search_patronymic

    assert {norm_patronymic("Матвѣева"), norm_patronymic("Матѳеева")} <= set(
        expand_patronymic("Матвіївна"))
    assert norm_patronymic("Никитинъ") in expand_patronymic("Никитич")
    assert "akov" in expand_patronymic("Яківна")
    assert search_patronymic("Иванович") == norm_patronymic("Иванович")
    assert expand_patronymic("") == []
