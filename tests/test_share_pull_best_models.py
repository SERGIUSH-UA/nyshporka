"""Пакет із Супряги: найновіші бойові моделі, без них — попередні.

Та сама справа буває в пулі кількома пакетами. Доти серія брала найсвіжіший
за датою, а одна справа взагалі не приймалась («збігів 2»): прочитання
Писарем v17, викладене пізніше, витісняло прочитання v19.
"""
from __future__ import annotations

from typing import Any

import pytest

from nyshporka.share import catalog as C


def _row(shifra: str, url: str, models: str) -> C.Row:
    repo, rest = shifra.split()
    fond, opys, spr = rest.split("-")
    return C.Row(shifra=shifra, repo=repo, fond=fond, opys=opys, spr=spr,
                 url=url, sha256=url, pages="10", years="1900", models=models)


NEW = "pysar_cyr_v19.pt, diak_cyr_v6.safetensors"
OLD = "pysar_cyr_v17.pt, diak_cyr_v4.mlmodel"


NEWEST = "pysar_cyr_v28.pt, diak_cyr_v10.safetensors"
NEWEST5 = "pysar_cyr_v29.pt, diak_cyr_v12.safetensors"
NEWEST6 = "pysar_cyr_v31.pt, diak_cyr_v15.safetensors"
NEWEST7 = "pysar_cyr_v31.pt, diak_cyr_v16.safetensors"
NEWEST8 = "pysar_cyr_v32.pt, diak_cyr_v18.safetensors"
NEWEST9 = "pysar_cyr_v33.pt, diak_cyr_v19.safetensors"


def test_rang_za_pokolinniam_z_pakiv_vag() -> None:
    # покоління — з тегу релізу ваг: weights-v12 (v33/v19) > weights-v8 (v32/v18) > weights-v7 (лише Дяк v16) > weights-v6 (v31/v15) >
    # weights-v5 (v29/v12) > weights-v3 (v28/v10) > weights-v2 (v19/v6) > weights-v1 (v17/v4);
    # weights-v4 — лише спеціаліст Логофет
    assert C.model_rank(_row("RGIA 1-1-1", "u", NEWEST9)) == (2, 0, 0, 0, 0, 0, 0, 0)
    assert C.model_rank(_row("RGIA 1-1-1", "u", NEWEST8)) == (0, 2, 0, 0, 0, 0, 0, 0)
    assert C.model_rank(_row("RGIA 1-1-1", "u", NEWEST7)) == (0, 0, 1, 1, 0, 0, 0, 0)
    assert C.model_rank(_row("RGIA 1-1-1", "u", NEWEST6)) == (0, 0, 0, 2, 0, 0, 0, 0)
    assert C.model_rank(_row("RGIA 1-1-1", "u", NEWEST5)) == (0, 0, 0, 0, 2, 0, 0, 0)
    assert C.model_rank(_row("RGIA 1-1-1", "u", NEWEST)) == (0, 0, 0, 0, 0, 2, 0, 0)
    assert C.model_rank(_row("RGIA 1-1-1", "u", NEW)) == (0, 0, 0, 0, 0, 0, 2, 0)
    assert C.model_rank(_row("RGIA 1-1-1", "u", OLD)) == (0, 0, 0, 0, 0, 0, 0, 2)
    assert C.model_rank(_row("RGIA 1-1-1", "u", "pysar_cyr_v19.pt, diak_cyr_v4.mlmodel")) == (0, 0, 0, 0, 0, 0, 1, 1)
    # власна модель поза переліком паків не важить нічого
    assert C.model_rank(_row("RGIA 1-1-1", "u", "moia_model.pt")) == (0, 0, 0, 0, 0, 0, 0, 0)
    # шлях і регістр не заважають упізнати модель
    assert C.model_rank(_row("RGIA 1-1-1", "u", r"C:\m\PYSAR_CYR_V19.pt")) == (0, 0, 0, 0, 0, 0, 1, 0)


def test_vidlik_u_kozhnoho_pysma_svii() -> None:
    """Скриба вийшла окремим релізом, новішим за пару кирилиці: сама вона важить менше за
    пару, а третім голосом до пари — додає."""
    def r(m: str) -> tuple[int, ...]:
        return C.model_rank(_row("RGIA 1-1-1", "u", m))

    skryba = "skryba_pp_v7.safetensors"
    assert r(skryba)[0] == 1
    assert r(f"{NEWEST9}, {skryba}") > r(NEWEST9) > r(skryba)
    assert r(skryba) > r("skryba_pp_v3.safetensors") > r("skryba_f792_v6.mlmodel")


def test_dva_zaminenykh_pokolinnia_ne_rivni() -> None:
    """10-17: з двома заміненими поколіннями (v17 → v19 → v28) прочитання v19 і v17
    рахувались рівними — серія могла взяти з пулу старіше."""
    assert C.model_rank(_row("RGIA 1-1-1", "u", NEW)) > C.model_rank(_row("RGIA 1-1-1", "u", OLD))
    assert C.model_rank(_row("RGIA 1-1-1", "u", NEWEST)) > C.model_rank(_row("RGIA 1-1-1", "u", NEW))
    assert C.model_rank(_row("RGIA 1-1-1", "u", NEWEST5)) > C.model_rank(_row("RGIA 1-1-1", "u", NEWEST))
    assert C.model_rank(_row("RGIA 1-1-1", "u", NEWEST6)) > C.model_rank(_row("RGIA 1-1-1", "u", NEWEST5))
    assert C.model_rank(_row("RGIA 1-1-1", "u", NEWEST7)) > C.model_rank(_row("RGIA 1-1-1", "u", NEWEST6))
    assert C.model_rank(_row("RGIA 1-1-1", "u", NEWEST8)) > C.model_rank(_row("RGIA 1-1-1", "u", NEWEST7))
    assert C.model_rank(_row("RGIA 1-1-1", "u", NEWEST9)) > C.model_rank(_row("RGIA 1-1-1", "u", NEWEST8))


def test_najnovishi_boiovi_a_bez_nykh_poperedni() -> None:
    rows = [_row("RGIA 1-1-1", "old_fresh", OLD),        # свіжіший, але старі ваги
            _row("RGIA 1-1-1", "new", NEW),
            _row("RGIA 1-1-2", "junk", "moia_model.pt"),
            _row("RGIA 1-1-2", "prev", OLD),
            _row("RGIA 1-1-3", "a_fresh", NEW),           # рівні — лишається свіжіший
            _row("RGIA 1-1-3", "b_older", NEW)]
    assert sorted(r.url for r in C.best_per_case(rows)) == ["a_fresh", "new", "prev"]


@pytest.fixture
def pull(monkeypatch: pytest.MonkeyPatch) -> Any:
    from nyshporka import ops_share
    from nyshporka.share import accept as A

    taken: list[str] = []

    def accept(url: str, sha256: str = "", force: bool = False,
               replace: bool = False) -> dict[str, Any]:
        taken.append(url)
        return {"case_key": url, "pages": 10, "runs": [f"run_{url}"]}

    monkeypatch.setattr(A, "accept", accept)
    monkeypatch.setattr(ops_share, "_index_taken", lambda env, runs: None)
    monkeypatch.setattr(ops_share, "_after_import", lambda env, got: env)

    def run(rows: list[C.Row], **kw: Any) -> tuple[Any, list[str]]:
        monkeypatch.setattr(C, "search", lambda q, base="", *, limit=50, offset=0:
                            (rows[offset:offset + limit], len(rows), 99))
        taken.clear()
        return ops_share.share_pull(ops_share.SharePullArgs(take=True, **kw)), taken

    return run


def test_odna_sprava_kilkoma_paketamy_bere_novishi_modeli(pull: Any) -> None:
    env, taken = pull([_row("RGIA 592-25-1", "old_fresh", OLD),
                       _row("RGIA 592-25-1", "new", NEW)], query="592-25-1")
    assert env.ok, env
    assert taken == ["new"]
    assert any("2 пакетами" in str(w) for w in env.warnings)


def test_rizni_spravy_lyshaiutsia_dvoznachnistiu(pull: Any) -> None:
    env, taken = pull([_row("RGIA 592-25-1", "a", NEW),
                       _row("RGIA 592-25-2", "b", NEW)], query="592-25")
    assert taken == []
    assert any("різних справ" in str(w) for w in env.warnings)


def test_seriia_bere_novishi_modeli_na_kozhnu_spravu(pull: Any) -> None:
    env, taken = pull([_row("RGIA 592-25-1", "old_fresh", OLD),
                       _row("RGIA 592-25-1", "new", NEW),
                       _row("RGIA 592-25-2", "only_old", OLD)],
                      repo="RGIA", fond="592")
    assert env.ok, env
    assert sorted(taken) == ["new", "only_old"]
