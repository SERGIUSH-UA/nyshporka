"""Фільтр мотлоху Дзеркала (`nysh share filtr`): запит, вікно, порядок файла — без ваг моделі."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from nyshporka.share import filtr as F


class _Stub:
    """Замість моделі: бал — кількість літер «а» у вікні (детерміновано, без ваг)."""

    def __init__(self) -> None:
        self.zapyty: list[str] = []
        self.vikna: list[str] = []

    def baly(self, zp: str, vikna: list[str]) -> list[float]:
        self.zapyty.append(zp)
        self.vikna += vikna
        return [float(v.count("а")) for v in vikna]


def _fayl(tmp_path: Path, items: list[dict], header: dict | None = None) -> Path:
    p = tmp_path / "groups.jsonl"
    rows = [{"header": header if header is not None else {"surname": "Гнатюк"}}, *items]
    p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return p


def _hrupa(gid: int, line: str, before: str = "", after: str = "") -> dict:
    return {"group_id": gid, "word": "Гнатюк", "example": {"line": line, "before": before,
                                                         "after": after}}


def test_zapyt_slovo_v_slovo_iak_u_navchanni():
    """🔴 Інший текст запиту — інші бали: шаблон той самий, що в навчанні моделі."""
    assert F.zapyt("Гнатюк", ["Гнатюк", "Гнатюка"]) == (
        "Запись о человеке с фамилией Гнатюк (Гнатюк, Гнатюка) — фамилия стоит как фамилия "
        "человека, а не имя, отчество, обрывок слова или название села")
    assert "(Гнатюк)" in F.zapyt("Гнатюк"), "без написань — саме прізвище"
    assert "(0, 1, 2, 3, 4, 5) —" in F.zapyt("Х", [str(i) for i in range(9)]), "написань — шість"


def test_vikno_dvi_formy_vydachi():
    kontekst = ["перший", "Сынъ Гнатюкъ", "третій", "четвертий"]
    assert F.vikno({"line": "Сынъ Гнатюкъ", "context": kontekst}) == "перший / Сынъ Гнатюкъ / третій"
    assert F.vikno({"line": "чуже", "context": ["а", "б", "в"]}) == "а / б / в", "немає — середина"
    assert F.vikno({"line": "рядок", "before": "до", "after": ""}) == "до / рядок"
    assert F.vikno(None) == "" and F.vikno({}) == ""


def test_hrupy_za_balom_nichoho_ne_vykynuto(tmp_path):
    src = _fayl(tmp_path, [_hrupa(1, "б"), _hrupa(2, "ааа"), _hrupa(3, ""), _hrupa(4, "а")])
    st = _Stub()
    got = F.rozibraty(src, tmp_path / "out.jsonl", filtr=st)  # type: ignore[arg-type]
    rows = [json.loads(x) for x in (tmp_path / "out.jsonl").read_text(encoding="utf-8").splitlines()]
    hdr, groups = rows[0]["header"], rows[1:]
    assert [g["group_id"] for g in groups] == [2, 4, 1, 3], "за балом, неоцінене — в кінці"
    assert groups[-1]["filtr"] is None
    assert got["elementiv"] == 4 and got["otsineno"] == 3 and got["porozhnikh_vikon"] == 1
    assert hdr["surname"] == "Гнатюк" and hdr["filtr"]["eksperymentalno"] is True
    assert st.vikna == ["б", "ааа", "а"], "порожнє вікно моделі не дається"
    assert st.zapyty == [F.zapyt("Гнатюк")], "прізвище — з шапки файла"


def test_kartky_riadky_za_balom(tmp_path):
    kartky = [{"book": {"shifra": "A"}, "lines": [{"line": "б", "group_ids": [1]}]},
              {"book": {"shifra": "B"}, "lines": [{"line": "а", "group_ids": [2]},
                                                  {"line": "аа", "group_ids": [3]}]}]
    src = _fayl(tmp_path, kartky)
    got = F.rozibraty(src, tmp_path / "o.jsonl", napysannia=["Гнатюк", "Гнатюка"],
                      filtr=_Stub())  # type: ignore[arg-type]
    rows = [json.loads(x) for x in (tmp_path / "o.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [k["book"]["shifra"] for k in rows[1:]] == ["B", "A"]
    assert [r["group_ids"][0] for r in rows[1]["lines"]] == [3, 2]
    assert rows[1]["filtr"] == 2.0 and got["vyd"] == "kartka"


def test_vidmovy_fayla(tmp_path):
    with pytest.raises(ValueError, match="view=groups"):
        F.rozibraty(_fayl(tmp_path, [{"x": 1}]), tmp_path / "o.jsonl", filtr=_Stub())  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="прізвища"):
        F.rozibraty(_fayl(tmp_path, [_hrupa(1, "а")], header={}), tmp_path / "o.jsonl",
                    filtr=_Stub())  # type: ignore[arg-type]


def test_op_bez_extra_kazhe_iak_postavyty(monkeypatch, tmp_path):
    from nyshporka import ops as O

    monkeypatch.setattr(F, "stan", lambda: {"extra": False, "vahy": False})
    env = O.call("share.filtr", {"fayl": str(tmp_path / "x.jsonl")})
    assert not env.ok and "filtr" in (env.error or "")


def test_op_ne_perepysuie_vyvantazhennia(monkeypatch, tmp_path):
    from nyshporka import ops as O

    monkeypatch.setattr(F, "stan", lambda: {"extra": True, "vahy": True})
    src = _fayl(tmp_path, [_hrupa(1, "а")])
    env = O.call("share.filtr", {"fayl": str(src), "do": str(src)})
    assert not env.ok and "вхідним" in (env.error or "")


_TOK_JSON = json.dumps({
    "version": "1.0", "truncation": None, "padding": None,
    "added_tokens": [{"id": 0, "content": "<pad>", "single_word": False, "lstrip": False,
                      "rstrip": False, "normalized": False, "special": True}],
    "normalizer": None, "pre_tokenizer": {"type": "WhitespaceSplit"}, "post_processor": None,
    "decoder": None,
    "model": {"type": "WordLevel", "vocab": {"<pad>": 0, "<unk>": 1, "а": 2, "б": 3},
              "unk_token": "<unk>"}})


def test_tokenizator_obrizaie_i_dopovniuie(monkeypatch):
    """`tokenizers` 1.0 прибрав `enable_truncation`/`enable_padding` (відгук із Горища 16.12.2026):
    на будь-якій версії пачка обрізана до `MAKS_TOKENIV` і доповнена `<pad>` праворуч."""
    tokenizers = pytest.importorskip("tokenizers")
    monkeypatch.setattr(F, "MAKS_TOKENIV", 4)
    tok = F.tokenizator(tokenizers.Tokenizer.from_str(_TOK_JSON))
    enc = tok.encode_batch([("а", "б б б б б"), ("а", "б")])
    assert [list(e.ids) for e in enc] == [[2, 3, 3, 3], [2, 3, 0, 0]]
    assert [list(e.attention_mask) for e in enc] == [[1, 1, 1, 1], [1, 1, 0, 0]]


def test_paky_filtra_ne_v_perelik_modelei_chytannia():
    """🔴 З `packs.json` рушій бере кандидатів на читання, а `models get` качає все, чого бракує."""
    from nyshporka.setup import packs

    ids = {p.id for p in packs.catalog()}
    assert not ids & {p.id for p in F.PAKY}
    assert all(p.sha256 and p.size and p.kind == F.KIND for p in F.PAKY)
