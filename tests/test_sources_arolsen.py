"""🕯 Arolsen Archives: сесійний пошук, розбір рядків, гучні відмови.

Мережі тут немає. Двійник сервера відтворює поведінку, заміряну 07.12.2026:
запит будується одним викликом, лічильник і рядки беруться наступними в тій
самій сесії; без сесії сервер віддає лічильник усієї бази й порожній перелік.
Імена у двійнику вигадані.
"""
from __future__ import annotations

from typing import Any

import pytest

from nyshporka.sources.arolsen import (
    UNFILTERED_FLOOR,
    ArolsenSource,
    group_documents,
    image_url,
    iso_dob,
    parse_person,
)
from nyshporka.sources.base import SourceError


class _R:
    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code
        self.text = str(payload)

    def json(self) -> Any:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            import httpx

            raise httpx.HTTPStatusError(
                f"HTTP {self.status_code}", request=httpx.Request("POST", "x"),
                response=httpx.Response(self.status_code))


def _row(oid: int, last: str, first: str, dob: str = "", place: str = "",
         sig: str = "2.1.1.1 - Information of various kind") -> dict[str, Any]:
    return {"__type": "ITSPannel.classes.PersData", "ObjId": oid, "LastName": last,
            "FirstName": first, "PlaceBirth": place, "Dob": dob, "Year": None,
            "Signature": sig, "Father": "", "Mother": "", "Nationality": "",
            "Last_residence": "", "Last_residence_town": "", "Last_residence_country": ""}


ROWS = [_row(101, "KOWALCZUK", "Anna"),
        _row(101, "KOWALCZUK", "Anna", "03/14/1931", "Testowo/Probnow"),
        _row(102, "KOWALCZUK", "Iwan", "1924"),
        _row(103, "KOWALCZYK", "Jan", "03/12/1920", "Probno")]


class _Server:
    """Двійник ITS-WS: тримає запит за `uniqueId`, сторінки по 2 рядки."""

    def __init__(self, *, rows: list[dict[str, Any]] | None = None,
                 count: int | None = None, built: Any = True,
                 forget_session: bool = False) -> None:
        self.rows = ROWS if rows is None else rows
        self.count = count
        self.built = built
        self.forget = forget_session
        self.calls: list[str] = []
        self.query: dict[str, str] = {}

    def post(self, url: str, data: Any = None, json: Any = None) -> _R:
        method = url.rsplit("/", 1)[-1]
        self.calls.append(method)
        body = json or {}
        if method == "BuildQueryGlobalForAngular":
            if not self.forget:
                self.query[body["uniqueId"]] = body["strSearch"]
            return _R({"d": self.built})
        known = body.get("uniqueId") in self.query
        if method == "GetCount":
            if not known:
                return _R({"d": "43458172"})
            return _R({"d": str(self.count if self.count is not None else len(self.rows))})
        if method == "GetPersonList":
            if not known:
                return _R({"d": []})
            n = int(body["rowNum"])
            return _R({"d": self.rows[n:n + 2]})
        if method == "GetFileByObj":
            return _R({"d": [{"image": "https:\\\\collections-server.arolsen-archives.org/"
                                       "G/x/001.jpg"},
                             {"image": "https:\\\\collections-server.arolsen-archives.org/"
                                       "G/x/002.jpg"}]})
        return _R({"Message": "error"}, 500)


def test_dates_come_month_first_and_become_iso() -> None:
    assert iso_dob("03/14/1931") == "1931-03-14"
    assert iso_dob("1924") == "1924"
    assert iso_dob("") == ""
    assert iso_dob("14/03/1931") == "1931"        # неможливий місяць — лише рік


def test_image_urls_get_forward_slashes() -> None:
    assert image_url("https:\\\\h.org/G/a/001.jpg") == "https://h.org/G/a/001.jpg"
    assert image_url("") == ""


def test_rows_group_into_documents_richest_first() -> None:
    docs = group_documents([parse_person(r) for r in ROWS])
    assert [d[0].obj_id for d in docs] == ["101", "102", "103"]
    assert docs[0][0].dob == "1931-03-14" and docs[0][0].place == "Testowo/Probnow"


def test_row_without_obj_id_is_not_a_row() -> None:
    with pytest.raises(SourceError):
        parse_person({"LastName": "X"})


def test_search_walks_pages_in_one_session_and_shows_documents() -> None:
    srv = _Server()
    hits = ArolsenSource(client=srv).search("Kowalczuk", limit=10)
    assert [h.ref for h in hits] == ["doc:101", "doc:102", "doc:103"]
    first = hits[0]
    assert (first.title, first.years, first.place) == ("KOWALCZUK Anna", "1931-03-14",
                                                       "Testowo/Probnow")
    assert first.url.endswith("/en/document/101") and first.acquirable
    assert srv.calls.count("GetPersonList") == 2 and not hits.truncated


def test_shown_less_than_found_says_so() -> None:
    hits = ArolsenSource(client=_Server()).search("Kowalczuk", limit=1)
    assert len(hits) == 1 and "сервер знайшов 4" in hits.truncated


def test_lost_session_is_a_refusal_not_a_zero() -> None:
    """🔴 Без сесії сервер дає лічильник усієї бази — це не нуль і не перелік."""
    with pytest.raises(SourceError, match="не застосовано"):
        ArolsenSource(client=_Server(forget_session=True)).search("Kowalczuk")


def test_count_without_rows_is_a_refusal() -> None:
    with pytest.raises(SourceError, match="перелік порожній"):
        ArolsenSource(client=_Server(rows=[], count=7)).search("Kowalczuk")


def test_rejected_query_is_a_refusal() -> None:
    with pytest.raises(SourceError, match="не прийняв"):
        ArolsenSource(client=_Server(built=False)).search("Kowalczuk")


def test_honest_zero() -> None:
    assert list(ArolsenSource(client=_Server(rows=[], count=0)).search("Zzyx")) == []


def test_floor_is_far_above_any_real_query() -> None:
    assert UNFILTERED_FLOOR >= 1_000_000


def test_manifest_lists_document_frames() -> None:
    m = ArolsenSource(client=_Server()).manifest("doc:101")
    assert m.frames == 2
    assert m.meta["images"][0] == "https://collections-server.arolsen-archives.org/G/x/001.jpg"


def test_bad_document_address_is_refused() -> None:
    with pytest.raises(SourceError):
        ArolsenSource(client=_Server()).manifest("101x")


def test_is_explicit_only() -> None:
    assert ArolsenSource.explicit_only is True
