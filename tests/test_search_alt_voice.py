"""Другий голос у хітах пошуку — лише з тієї самої нарізки рядків.

🔴 Рядок побратима береться за тим самим індексом. Доти це припускалось без
перевірки: сторінка, яку голос сегментував наново (інший кеш, окреме дочитування,
рятунок), має інше число рядків, і «другий голос» показував сусідній рядок як
читання того самого — гірше, ніж не показати нічого.
"""
from __future__ import annotations

from typing import Any

import pytest


def _setup(monkeypatch: pytest.MonkeyPatch, main: list[str], side: list[str]) -> None:
    from nyshporka import htr_store as S

    pages = {"писар": main, "дяк": side}
    monkeypatch.setattr(S, "line_window", lambda *_a, **_k: {"before": [], "after": []})
    monkeypatch.setattr(S, "voice_pair", lambda nm: "дяк" if nm == "писар" else None)
    monkeypatch.setattr(S, "read_page_text",
                        lambda nm, page: {"page": page, "lines": pages[nm]})


def _hit(idx: int) -> dict[str, Any]:
    return {"name": "писар", "page": "0001.jpg", "line_index": idx}


def test_same_cut_gives_the_second_voice(monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka import htr_store as S

    _setup(monkeypatch, ["а", "Ковальчукъ", "в"], ["а", "Ковалчук", "в"])
    hits = [_hit(1)]
    S._add_context(hits, side=1)
    assert hits[0]["alt"] == {"run": "дяк", "line": "Ковалчук"}


def test_another_cut_gives_no_second_voice(monkeypatch: pytest.MonkeyPatch) -> None:
    from nyshporka import htr_store as S

    # голос розрізав сторінку на рядок більше: індекс 1 у нього — інший рядок
    _setup(monkeypatch, ["а", "Ковальчукъ", "в"], ["а", "б", "Ковалчук", "в"])
    hits = [_hit(1)]
    S._add_context(hits, side=1)
    assert "alt" not in hits[0]
